"""通用工具函数: Windows Shell/资源管理器前台化 / 路径打开 / 长路径判定

R5 (计划 26-11-02-2342 §07) 拆分后保留 Windows 实现、tracker 脱敏域与全部公开名回填:
解析域迁至 utils_parse.py, 原子写/匹配/格式化域迁至 utils_paths.py, 从这里重导出。
`_bound_user32` / `_bound_kernel32` 与 tracker 脱敏域必须与本域同模块 ——
测试按 `utils.*` 打补丁(monkeypatch.setattr("auto_qb.infra.utils.urlparse", ...)), 拆开即失效。
"""
import base64
import ipaddress
import json
import math
import os
import shutil
import tempfile
import hashlib
from functools import lru_cache
import re
import secrets
import subprocess
import sys
import threading
import time
import logging
from dataclasses import dataclass
from datetime import time as dtime
from functools import wraps
from urllib.parse import quote, unquote, urlparse
from typing import Callable, List, Optional, Tuple

from .clock import SYSTEM_CLOCK
from .open_path_diag import arm_open_path_watchdog, cancel_open_path_watchdog

logger = logging.getLogger(__name__)

# ---- R5 拆分后的公开面回填: 原 utils 名继续可用, 调用方 import 路径不变 ----
from .utils_parse import (
    parse_hm,
    parse_time_range,
    time_in_range,
    time_within,
    is_loopback_host,
    parse_bool,
    convert_bool_in_dict,
    _parse_quantity,
    parse_time,
    parse_fsize,
    parse_speed,
    parse_hr_condition,
    is_windows,
    is_linux,
    is_mac,
    is_posix,
    add_long_path_prefix_for_win,
    parse_compare,
    compare,
)
from .utils_paths import (
    BACKUP_SUFFIX,
    TMP_SUFFIX,
    REPLACE_RETRY_ATTEMPTS,
    REPLACE_RETRY_DELAY_S,
    REGEX_PREFIX,
    IGNORE_CASE_SUFFIX,
    _replace_retry,
    atomic_write,
    MatchPattern,
    match_value,
    match_tag_patterns,
    _EPISODE_PLACEHOLDERS,
    auto_managed_tag_rules,
    is_auto_managed_tag,
    path_normalize,
    match_path_patterns,
    QB_INCOMPLETE_SUFFIX,
    qb_incomplete_twin_path,
    timer,
    is_manual_speed_limit,
    _SIZE_UNITS,
    _fmt_ladder,
    fmt_speed,
    fmt_size,
    replace_vars,
    is_group_short_key,
    group_key_fingerprint,
    decode_group_key,
)


def resolve_or_create_token(configured: str, path: str, *, what: str, logger: logging.Logger) -> str:
    """访问密钥确定口径单点(issue hr-token-persist-convention-dup): 显式配置优先;
    否则读已有文件; 无则随机生成并原子持久化(0600)。

    web.token 与 hr.token 共用这套纪律, 此前 hr/channel.resolve_token 与
    webui/server/common.ensure_web_token 两处逐字同 —— 改口径(权限/编码/日志措辞)
    必须记得两处的坑收成一处:
    - 原子写(atomic_write; issue 26-09-21-1347 / 26-10-01-2151): truncate 直写在写盘途中
      被杀会留下非空半截密钥被持久化, 持旧密钥的一侧 401(密钥静默漂移); atomic_write 的
      mkstemp 权限 0600 与原 os.open(..., 0o600) 等价; token 是纯 ASCII hex, utf-8 落盘与
      原 ascii 编码逐字节相同, 读取侧(ascii 读回)不变, 目录创建也由其内建;
    - 密钥内容**不进日志**: WARNING 以上会被 notify 处理器推到系统通知, 且落到日志文件后
      /api/log 可读回 —— 拿到密钥即等于拿到对应能力。INFO 只提示文件路径;
    - `what` 进日志措辞("WEB 访问" / "HR 取数通道"); logger 用调用方身份传入 —— 两侧守阵
      (test_web_token_not_printed_in_logs / test_generated_token_not_in_logs)按 logger 名
      钉死密钥不进日志, 迁移不得改掉 logger 身份。
    """
    if configured:
        return configured
    if os.path.exists(path):
        with open(path, "r", encoding="ascii") as f:
            token = f.read().strip()
        if token:
            return token
    token = secrets.token_hex(32)
    atomic_write(path, lambda f: f.write(token))
    logger.info(f"{what}密钥已生成: {path}(密钥内容只存该文件、不打印到日志, 需查看请打开它)")
    return token


def _hosts_of(urls) -> set:
    """URL 可迭代对象 -> 去重小写 hostname 集合(取不出 host 的条目跳过)

    host 收集口径单点(issue 26-10-11-0352-refactor-infra-utils-small-helper-dup):
    `extract_tracker_hostnames`(条目 dict 列表)与 `match_tracker_confs`(URL 串列表)
    原先各写一遍 `urlparse -> hostname -> lower -> set`, 改一处漏一处; 两者入参形态
    不同, 由调用方适配成 URL 串可迭代对象后共用本函数。
    """
    hosts = set()
    for url in urls:
        if not url:
            continue
        try:
            host = urlparse(url).hostname
            if host:
                hosts.add(host.lower())
        except Exception:
            continue
    return hosts


def extract_tracker_hostnames(trackers_info: list) -> set:
    """从 tracker 信息列表提取去重的 hostname 集合"""
    return _hosts_of(t.get("url") for t in trackers_info)


# sanitize_tracker_url 解析失败时的占位串(与成功返回值同形状: 一眼能看出"这里本该有个地址")
SANITIZE_FALLBACK = "<invalid-url>"


def _split_url(url) -> Optional[Tuple[str, str, str, str]]:
    """tracker URL 分解单点: (scheme, netloc, path, query); 取不出 host 一律 None

    sanitize / mask 两个脱敏函数共用的分解口径(issue 26-10-11-0352-refactor-infra-url-decompose-dup)
    —— 两者本就要求"同函数即比对一致", 口径分散两份必漂移:
    - 非字符串 / 空 / 无法解析 -> None(调用方各自落地 SANITIZE_FALLBACK, 绝不抛异常);
    - netloc 去 userinfo(`@` 之后; 无字面 `@` 时亦去 `%40` 编码 userinfo),
      scheme 与 netloc 一律小写;
    - 缺 scheme 时 urlparse 把 host 落进 path 首段, 取首段兜底为 netloc, 首段已消费
      不再进 path(分隔符 "/" 由 rest 补回, 与 mask 的 path 语义对齐);
    - 兜底后仍取不出 host -> None。
    """
    if not isinstance(url, str):
        return None
    raw = url.strip()
    if not raw:
        return None
    try:
        parts = urlparse(raw)
    except Exception:
        return None
    authority = parts.netloc or ""
    # 编码 userinfo(authority 含 %40 且无字面 @)同样属于凭据, 不能留原文;
    # 取末个 %40 之后作 host, 与字面 @ 的 rsplit 口径对齐(issue 26-12-30-1606 评审 F1)
    if "@" not in authority and "%40" in authority.lower():
        authority = authority.rsplit("%40", 1)[-1]
    netloc = authority.rsplit("@", 1)[-1]
    path = parts.path or ""
    if not netloc and path:
        first, _, rest = path.partition("/")
        first = first.rsplit("@", 1)[-1]
        if "%40" in first.lower():
            first = first.rsplit("%40", 1)[-1]
        netloc = first.split("?")[0]
        # 首段已被当作 host 消费掉, 不再重复进 path; 分隔符 "/" 由 rest 补回
        path = f"/{rest}" if rest else ""
    if not netloc:
        return None
    return parts.scheme.lower(), netloc.lower(), path, parts.query or ""


def sanitize_tracker_url(url) -> str:
    """把 tracker URL 脱敏成"主地址": 只留 scheme://host[:port], 丢弃 path / query / fragment

    设计取舍(issue 26-09-21-1408): 私站 announce URL 的凭据参数**名不统一** —— passkey 只是最常见
    的一种, 实际还有 authkey / token / key / uid / secret 等任意命名, 按参数名黑名单剥离必然漏网
    (漏一个名字就等于漏一个站)。所以这里**不猜参数名**, 直接把 path 与 query 整段丢掉:
    排查只需要"哪个站"的信息(主地址已足够), 而任何形态、任何命名的凭据都在被丢弃的那一段里。

    URL 分解(去 userinfo / 缺 scheme 首段兜底 / 失败哨兵)与 `mask_tracker_url` 共用 `_split_url`
    单点(issue 26-10-11-0352-refactor-infra-url-decompose-dup) —— 两侧口径漂移即比对失真。
    入参异常(空 / 非字符串 / 无法解析)一律返回 SANITIZE_FALLBACK, **绝不抛异常** —— 调用方都在
    日志路径上, 脱敏失败不该把业务动作(qB 写操作)打断。
    """
    parts = _split_url(url)
    if parts is None:
        return SANITIZE_FALLBACK
    scheme, netloc, _path, _query = parts
    return f"{scheme}://{netloc}" if scheme else netloc


# 虚拟 tracker 条目前缀(DHT/PeX/LSD 与 qB 内部 "**" 标记): 非真实站点, 没有可脱敏的凭据,
# mask 原样透传。单点定义(计划 26-10-07-0055 S1): webui/views.py 引用本常量, 消双源字面量。
VIRTUAL_TRACKER_PREFIXES = ("**", "[DHT]", "[PeX]", "[LSD]")

# path 末段高熵判定(R5): >=16 位连续字母数字/下划线/连字符(首字符须为字母数字)视为可能藏凭据
_HIGH_ENTROPY_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{15,}$")


def _hash16(value: str) -> str:
    """R7 的 hash16: sha256 前 16 位 hex, 确定性不加盐(加盐则两次拉取值不同, 唯一性失效)"""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def mask_tracker_url(url) -> str:
    """tracker URL 展示脱敏(方案 B, R1-R8): 保留结构与参数名, 所有"值"一律 hash

    与 sanitize_tracker_url(只留主地址, 排查用)不同, mask 的目标是**把 url 当内容标识用**:
    参数名/path 端点名可见(诊断价值), 凭据值不可见; 同 host 不同 path、同 path 不同凭据值
    的 mask 互异(R8, hash 保值差异) —— 删除定位才能拿 mask 比对原文(计划 26-10-07-0055)。

    - R1 虚拟条目("**"/"[DHT]"/"[PeX]"/"[LSD]" 开头, 含裸形态)原样透传: 在函数内挡掉,
      不依赖调用方过滤(sanitize 会把裸 "[DHT]" 小写破坏前缀识别, mask 不能踩同一个坑)。
    - R2 非字符串/空/解析不出 host -> SANITIZE_FALLBACK, 绝不抛异常(同 sanitize 口径:
      两侧同函数 => 比对一致; 多条不可解析 => 命中多条 => error 不猜)。
    - R3/R4 分解口径与 sanitize 共用 `_split_url` 单点(issue 26-10-11-0352-refactor-infra-url-decompose-dup):
      scheme 保留并小写; 缺 scheme 时从 path 首段兜底取 host(首段已消费, 不再进 path);
      netloc 去 userinfo(@ 之后, 无字面 @ 时亦去 %40 编码段), host 小写, 端口保留;
      原始 URL 带 userinfo 时以 `***@` 占位保留其存在性(issue 26-12-30-1606 /
      parity B5, 对齐 C++ 掩码口径, 不泄露任何凭据字节; 占位本身对已掩 URL 幂等)。
    - R5 path 保留; 末段 >=16 位高熵(可能藏 path 凭据)整段替换为 hash16, 其余原样; fragment 丢弃。
    - R6 query 按 & 拆段, 有 = 的段改写为 名=hash16(原值)——值取原文子串, 不做百分号解码;
      裸名参数原样; 段序不变。铁律: **不按参数名挑**, 所有值一律 hash(同 sanitize 的动机:
      passkey/authkey/token/uid/secret 任意私站命名同权, 黑名单必漏)。
    """
    if not isinstance(url, str):
        return SANITIZE_FALLBACK
    # R1: 原样透传(在 strip 之前判, 裸 "[DHT]" 才不会被后续路径破坏)
    if url.startswith(VIRTUAL_TRACKER_PREFIXES):
        return url
    # R3/R4: 分解(去 userinfo / 缺 scheme 首段兜底 / 失败哨兵)与 sanitize 共用 _split_url
    parts = _split_url(url)
    if parts is None:
        return SANITIZE_FALLBACK
    scheme, netloc, path, query = parts
    # R5: 末段高熵整段换 hash(端点名 announce/announce.php 不命中, 保留诊断价值)
    if path:
        head, _, last = path.rpartition("/")
        if _HIGH_ENTROPY_SEGMENT_RE.match(last):
            path = f"{head}/{_hash16(last)}"
    # R6: query 全值 hash(不按参数名挑), 裸名参数原样, 段序不变
    if query:
        segments = []
        for seg in query.split("&"):
            name, eq, value = seg.partition("=")
            segments.append(f"{name}={_hash16(value)}" if eq else seg)
        query = "&".join(segments)
    # 原始 URL 有 userinfo(字面 @ 或 %40 编码)时保留 "***@" 占位(C++
    # state_redaction / mask_search_url 同口径), 凭据原文一律不落盘; 对已掩 URL
    # 再 mask 仍得 "***@" (幂等)。
    userinfo_prefix = ""
    if scheme:
        try:
            authority = urlparse(url.strip()).netloc.lower()
            if "@" in authority or "%40" in authority:
                userinfo_prefix = "***@"
        except Exception:  # noqa: BLE001 - 与 R2 一致: 解析异常绝不抛
            userinfo_prefix = ""
    host_part = f"{scheme}://{userinfo_prefix}{netloc}" if scheme else netloc
    return host_part + path + (f"?{query}" if query else "")


def mask_tracker_entry(entry: dict) -> dict:
    """tracker 条目脱敏(R9): 只改 url 字段, 其余字段(status/msg/num_peers 等)原样不动

    条目缺 url 或命中 R1(虚拟条目)原样返回(同一对象, 不做无谓拷贝)。
    """
    url = entry.get("url") if isinstance(entry, dict) else None
    if not isinstance(url, str) or not url or url.startswith(VIRTUAL_TRACKER_PREFIXES):
        return entry
    return {**entry, "url": mask_tracker_url(url)}


def mask_magnet_tracker_urls(magnet_uri: str) -> str:
    """magnet URI 的 tr= 参数值过 tracker URL 同款 mask(泄敏域之三, issue 26-11-08-0043)

    magnet_uri 由 qB 从种子 tracker 集生成, tr= 值是 percent-encoded 的完整 announce URL
    (私站含 passkey), 与 tracker 字段同泄敏面(先例: qbmanager debug 导出
    _mask_debug_torrent_dict 26-11-07-0527 R1#10; 本函数由该处下沉, 现为
    torrents/record.py apply_delta 入库单点共用)。先 unquote 还原再过 mask_tracker_url
    (对 encoded 串 mask 取不出 host, 只会整串降级), 掩码值重新 percent-encode 拼回
    (保持 magnet 形态)。非 magnet URI / 解析异常 / 无 query 原样返回, 绝不抛异常
    (同 infra.utils mask 口径: 脱敏失败不打断入库)。空值不掩(同 tracker 口径: mask 会
    把 "" 抬成占位串); 确定性: unquote/mask/quote 均逐值确定, 同原文掩出同值 ——
    apply_delta 掩后比较不产生假变化(同 tracker R7)。
    """
    try:
        parts = urlparse(magnet_uri)
    except Exception:
        return magnet_uri
    if parts.scheme != "magnet" or not parts.query:
        return magnet_uri
    masked = []
    for seg in parts.query.split("&"):
        name, eq, value = seg.partition("=")
        if name == "tr" and eq and value:
            masked.append(f"tr={quote(mask_tracker_url(unquote(value)), safe='')}")
        else:
            masked.append(seg)
    return f"magnet:?{'&'.join(masked)}"


# display_host 的折叠锚:「可达等价回环」= 解析归一后等于 127.0.0.1 或 ::1 —— IPv6 全写法
# (0:0:...:1)与 dotted-tail(::0.0.0.1)等价形态由解析归一自动覆盖, IPv4-mapped
# (::ffff:127.0.0.1)先经 ipv4_mapped 解包再比。127.0.0.2 等其余回环不在内: 绑定它们时
# localhost(127.0.0.1/::1)拒连, 展示成 localhost 是误导。
_DISPLAY_FOLD_ADDRS = (ipaddress.ip_address("127.0.0.1"), ipaddress.ip_address("::1"))


def display_host(host) -> str:
    """给用户看的地址: 可达等价回环折成 localhost 展示, 其余(含 127.0.0.2 等其余回环)原样

    只改**展示**, 不动监听面(绑定仍用配置里的原值)。唯一消费点是 webui lifecycle 的
    「WEB UI 已启动: http://<host>:<port>」可连接地址提示 —— 折成 localhost 后浏览器落在
    127.0.0.1/::1, 只有绑定本身就是 127.0.0.1/::1(或字面 localhost)时才与原地址**可达等价**;
    origin 统一的动机(2026-09-25 实测: 浏览器把 127.0.0.1 与 localhost 视作两个 origin,
    localStorage 列偏好/登录态各存一份, 127.0.0.1 那份更易被清掉)只对可达等价成立。
    web.host=127.0.0.2 这类其余回环绑定下 localhost 拒连, 折叠是误导 -> 原样展示。

    判定: 字面 localhost(大小写不敏感)或解析归一后 == 127.0.0.1 / ::1(锚见
    _DISPLAY_FOLD_ADDRS); 解析失败(主机名等)原样返回。口径与 is_loopback_host(127/8
    全量回环, config 校验与 hr 配对门用)刻意不同 —— 那里判「是不是回环」, 这里判
    「折成 localhost 后还连不连得上」。

    - 入参异常(空 / 非字符串)原样返回: 调用方都在日志路径上, 不该因为取不到值就炸。
    """
    if not isinstance(host, str):
        return host
    raw = host.strip()
    if raw.lower() == "localhost":
        return "localhost"
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        return raw
    if addr.version == 6 and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return "localhost" if addr in _DISPLAY_FOLD_ADDRS else raw


def match_tracker_confs(trackers: dict, urls: list):
    """按 hostname 精确匹配 tracker 配置(含子域名), 返回所有匹配的 TrackerConfig"""
    # host 收集口径与 extract_tracker_hostnames 共用 _hosts_of(issue 26-10-11-0352-refactor-infra-utils-small-helper-dup)
    hosts = _hosts_of(urls)
    result = []
    for conf in trackers.values():
        for domain in conf.domains:
            domain = str(domain).lower()
            if any(host == domain or host.endswith("." + domain) for host in hosts):
                result.append(conf)
                break
    return result


# Windows MAX_PATH: 不含结尾 NUL 的最大字符数 —— 超过它, 裸路径在未开长路径支持的机器上
# 一律失败(`isdir` 给假 / `scandir` 抛 WinError 3), 必须走 `\\?\` 前缀或 Shell PIDL 路线。
WIN_MAX_PATH = 260

# CoInitializeEx 的单元模型与成功返回值(Windows Shell PIDL 路线用; S_OK 与 S_FALSE 均需配对 CoUninitialize)
_COINIT_APARTMENTTHREADED = 0x2
_COINIT_OK = (0, 1)

# ShellExecuteEx 的 fMask / nShow(`_win_shell_enter` 进入目录用):
# SEE_MASK_INVOKEIDLIST(shellapi.h = 0x0C)**已含** SEE_MASK_IDLIST(0x04) —— 置前者即可传 PIDL
# 而非字符串, 这正是长路径可用的前提。
_SEE_MASK_INVOKEIDLIST = 0x0000000C
_SW_SHOWNORMAL = 1


def _exists_dir(path: str) -> bool:
    """目录判定(Windows 长路径经 `\\\\?\\` 前缀; 非 Windows 是空操作 —— 见 add_long_path_prefix_for_win)"""
    return os.path.isdir(add_long_path_prefix_for_win(path))


def _exists_file(path: str) -> bool:
    """文件判定(同上, 长路径必须加前缀, 否则超长文件恒判不存在)"""
    return os.path.isfile(add_long_path_prefix_for_win(path))


def _win_shell_with_pidl(path: str, use) -> bool:
    """Windows 专用: 把 `path` 解析成 Shell 命名空间 PIDL 后交 `use(pidl, shell32, ctypes) -> bool`。

    **支持 >MAX_PATH 的长路径**。两种打开语义(`_win_shell_open` 在父目录定位选中 /
    `_win_shell_enter` 打开进入目录)共用本段的全部约束与 plumbing(反斜杠归一 / 剥 `\\\\?\\`
    前缀 / COM 初始化配对 / PIDL 释放), 只有最后那次 Shell 调用不同 —— 收一份在这里,
    免得两份副本各自漂移。

    为何另起一条路线: `os.startfile` 与 `explorer /select,` 都是**字符串路径**入口, 实测对
    314 字符裸路径分别抛 `FileNotFoundError(WinError 2)` 与**静默打开"桌面"**(误导性失败);
    加 `\\\\?\\` 前缀也不行 —— ShellExecute 系不吃该前缀(实测 `SHParseDisplayName` 对它返回
    `0x80070057 E_INVALIDARG`)。PIDL 路线绕开字符串: `SHParseDisplayName(裸路径)` -> 具体动作。

    实测约束(勿改):
    - `SHParseDisplayName` **只认反斜杠**, 正斜杠与 `\\\\?\\` 前缀都判 E_INVALIDARG;
    - WebUI 同步端点跑在 uvicorn/anyio 的线程池 worker 里, 而 Python 线程默认**不初始化 COM**
      —— 实测 worker 里不初始化时本调用返回 `0x800401F0 CO_E_NOTINITIALIZED` ⇒ 每次都得配一次
      `CoInitializeEx`(`S_OK`/`S_FALSE` 均需配对 `CoUninitialize`; `RPC_E_CHANGED_MODE`
      表示已被别处以 MTA 初始化, 不配对卸载, 此时若 Shell 调用失败由调用方降级兜住)。

    返回 True = 已交给 Shell; False = 本路线不可用, 调用方降级。**绝不抛错**。

    跨平台: 只在 `is_windows()` 为真时进入, 且 ctypes **惰性取用** —— `ctypes.windll` 在
    Linux/macOS 上不存在, 顶层引用会让 CI 直接 ImportError(见 testing/file-conventions.md)。
    """
    if not is_windows():
        return False
    try:
        import ctypes
        from ctypes import wintypes

        shell32 = ctypes.windll.shell32
        ole32 = ctypes.windll.ole32
    except (ImportError, AttributeError, OSError):
        return False

    shell32.SHParseDisplayName.argtypes = [
        wintypes.LPCWSTR, ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p), wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD)
    ]
    shell32.SHParseDisplayName.restype = ctypes.c_long
    shell32.ILFree.argtypes = [ctypes.c_void_p]
    # ole32 的 COM 初始化/卸载同样要绑: 第一参数是 LPVOID(指针宽度), 不绑会踩与
    # `_win_user32` 同一类 x64 传参问题(实测教训见该处 docstring)
    _win_bind(getattr(ole32, "CoInitializeEx", None), [ctypes.c_void_p, wintypes.DWORD], ctypes.c_long)
    _win_bind(getattr(ole32, "CoUninitialize", None), [], None)

    target = os.path.normpath(path).replace("/", "\\")
    if target.startswith("\\\\?\\"):  # 前缀与 PIDL 路线互斥, 传进去必 E_INVALIDARG
        target = target[4:]

    try:
        hr = ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
    except (AttributeError, OSError):
        return False
    pidl = ctypes.c_void_p()
    try:
        sfgao = wintypes.DWORD()
        if shell32.SHParseDisplayName(target, None, ctypes.byref(pidl), 0, ctypes.byref(sfgao)) != 0:
            logger.debug(f"Shell PIDL 解析失败, 退回字符串路线: {path}")
            return False
        try:
            ok = bool(use(pidl, shell32, ctypes))
        except (AttributeError, OSError) as e:  # pragma: no cover - 防御: Shell 异常不该逃逸
            logger.debug(f"Shell PIDL 路线异常, 退回字符串路线: {path} ({e})")
            return False
        if not ok:
            logger.debug(f"Shell PIDL 打开失败, 退回字符串路线: {path}")
        return ok
    finally:
        if pidl:
            shell32.ILFree(pidl)
        if hr in _COINIT_OK:
            ole32.CoUninitialize()


def _win_shell_open(path: str) -> bool:
    """Windows 专用: 经 Shell PIDL **在父目录中定位选中**该条目(支持 >MAX_PATH 长路径)。

    `SHOpenFolderAndSelectItems`: 实测(2026-09-30, Win11)传**目录** pidl 与传**文件** pidl
    行为一致 —— **都是打开父窗口并选中该条目**(旧注释"传目录 pidl = 打开该目录"与实测不符,
    见 `_win_reuse_title_candidates`)。所以本函数只服务"单文件种子定位选中"这一种语义;
    "打开**进入**某个目录"是另一件事, 走 `_win_shell_enter`。
    """
    def _reveal(pidl, shell32, ctypes):
        from ctypes import wintypes

        shell32.SHOpenFolderAndSelectItems.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, wintypes.DWORD]
        shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long
        return shell32.SHOpenFolderAndSelectItems(pidl, 0, None, 0) == 0

    return _win_shell_with_pidl(path, _reveal)


def _win_shell_enter(path: str) -> bool:
    """Windows 专用: 经 Shell PIDL **打开进入**目录(显示其中内容), 支持 >MAX_PATH 长路径。

    与 `_win_shell_open` 的分工(2026-10-11 用户诉求: 目标是文件夹时**直接进入**): 后者是
    "在父目录里高亮该条目", 本函数才是"进入该目录"—— 与字符串路线的 `os.startfile(目录)`
    同语义, 但绕开 MAX_PATH 限制: 经 `ShellExecuteExW` 在该目录的 PIDL 上执行 `open` 默认动作
    (`fMask=SEE_MASK_INVOKEIDLIST`, 已含 SEE_MASK_IDLIST ⇒ 用 PIDL 而不是字符串)。

    返回 True = 已交给 Shell; False = 本路线不可用, 调用方降级(普通长度路径靠字符串路线仍能进入)。
    """
    def _enter(pidl, shell32, ctypes):
        from ctypes import wintypes

        class _SHELLEXECUTEINFOW(ctypes.Structure):
            """shellapi.h 的 SHELLEXECUTEINFOW(x64 自然对齐后 112 字节, 字段序即 ABI)"""
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("fMask", wintypes.DWORD),
                ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR),
                ("lpFile", wintypes.LPCWSTR),
                ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR),
                ("nShow", ctypes.c_int),
                ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p),
                ("lpClass", wintypes.LPCWSTR),
                ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD),
                ("hIcon", wintypes.HANDLE),
                ("hProcess", wintypes.HANDLE),
            ]

        fn = getattr(shell32, "ShellExecuteExW", None)
        if fn is None:  # pragma: no cover - 防御: 极少见的无该导出
            return False
        _win_bind(fn, [ctypes.POINTER(_SHELLEXECUTEINFOW)], wintypes.BOOL)
        info = _SHELLEXECUTEINFOW()
        info.cbSize = ctypes.sizeof(info)
        info.fMask = _SEE_MASK_INVOKEIDLIST
        info.lpVerb = "open"
        info.lpIDList = pidl.value
        info.nShow = _SW_SHOWNORMAL
        return bool(fn(ctypes.byref(info)))

    return _win_shell_with_pidl(path, _enter)


def _win_external_enter(path: str) -> None:
    """Windows 专用: 由**外部 explorer.exe** 进入目录, 不等待子进程, 失败一律上抛。

    360 MenuEx.dll 一类 Shell 扩展会以 in-process COM 加载进调用进程: 旧的
    `_win_shell_enter` 用 ShellExecuteExW + lpIDList(IContextMenu), 扩展自身 c0000005
    直接带走 python.exe。改为 `Popen(["explorer.exe", path])` 后扩展只可能崩在子进程;
    explorer 常把请求转发给已运行实例后立即退出, 所以不 wait/join、不按子进程存活判成功,
    Popen 不抛错即成功。Popen 抛错不降级, 由 `open_path_isolated` 的既有异常通道写失败回执。

    长路径: 本轮不改语义 —— 与 `_win_string_open` 相同的上溯策略(先剥 `\\\\?\\` 前缀,
    再退到长度 < WIN_MAX_PATH 的祖先); 目标机对 >MAX_PATH 的支持由计划内真机清单待验。
    """
    cand = os.path.normpath(path)
    if cand.startswith("\\\\?\\UNC\\"):
        cand = "\\\\" + cand[8:]
    elif cand.startswith("\\\\?\\"):
        cand = cand[4:]
    while len(cand) >= WIN_MAX_PATH and os.path.dirname(cand) != cand:
        cand = os.path.dirname(cand)
    subprocess.Popen(["explorer.exe", cand])  # noqa: S603  固定可执行名 + 单参数路径


def _win_string_open(path: str, select: bool) -> None:
    """Windows 字符串路线(`os.startfile` / `explorer /select,`) —— PIDL 不可用时的兜底。

    超长路径上两者都不可靠(`os.startfile` 抛 `FileNotFoundError` 即使目录确实存在;
    `explorer /select,` **静默打开"桌面"**) ⇒ 先上溯到长度 < `WIN_MAX_PATH` 的祖先再打开,
    让用户至少落到正确分支的某层目录; 其它失败保持原样抛出, 不掩盖既有错误语义。

    `cand` 经上溯后必 < MAX_PATH ⇒ 这里的判定**无需前缀**, 裸路径即可。
    """
    cand = os.path.normpath(path)
    while len(cand) >= WIN_MAX_PATH and os.path.dirname(cand) != cand:
        cand = os.path.dirname(cand)
    if select and os.path.isfile(cand):
        subprocess.run(["explorer", "/select,", cand], check=False)
    else:
        os.startfile(cand)  # noqa: S606  仅 Windows 存在


# Explorer 文件夹主窗口的窗口类名 —— open_path 前后快照差集 = 本次新弹出的窗口
_EXPLORER_WND_CLASS = "CabinetWClass"
# 新弹出的 Explorer 窗口从创建到可被 EnumWindows 枚举到的等待上限与轮询步长。
# 上限必须够长: Shell 是走 DCOM 把请求交给已在跑的 explorer.exe 慢慢建窗, 冷启动 / 杀软
# 扫描 / 大量 Shell 扩展时实测可达数秒(旧实现的 2s 上限正是"仍有概率不置前"的根因之一);
# 太长则多占一个 daemon 线程。
_EXPLORER_FG_TIMEOUT = 5.0
_EXPLORER_FG_POLL = 0.1
# 窗口找到后强推前台的重试次数与间隔: 单次 SetForegroundWindow 会被前台锁随机拒绝,
# 重试能把命中率拉满; 次数必须封顶 —— 它只是锦上添花, 不该让后台线程执念太久。
_EXPLORER_FG_RETRY = 4
_EXPLORER_FG_RETRY_GAP = 0.12


def _win_bind(fn, argtypes, restype) -> bool:
    """给一个 windll 函数对象绑签名; 该导出不存在(老系统)时返回 False —— 绑不动不致命"""
    try:
        fn.argtypes = argtypes
        fn.restype = restype
        return True
    except (AttributeError, OSError, TypeError):
        return False


def _WIN_USER32_SIGNATURES():
    """user32 各 API 的 (名字, argtypes, restype) 清单 —— x64 上**必须**逐个绑死, 理由见 `_win_user32`"""
    import ctypes
    from ctypes import wintypes

    HWND, BOOL, UINT, DWORD = wintypes.HWND, wintypes.BOOL, wintypes.UINT, wintypes.DWORD
    INT, LPWSTR, LPARAM = ctypes.c_int, wintypes.LPWSTR, wintypes.LPARAM
    PDWORD, ENUMPROC = ctypes.POINTER(DWORD), ctypes.WINFUNCTYPE(BOOL, HWND, LPARAM)
    return (
        ("IsWindow", [HWND], BOOL),
        ("IsIconic", [HWND], BOOL),
        ("IsWindowVisible", [HWND], BOOL),
        ("GetForegroundWindow", [], HWND),
        ("SetForegroundWindow", [HWND], BOOL),
        ("BringWindowToTop", [HWND], BOOL),
        ("SwitchToThisWindow", [HWND, BOOL], None),  # 非公开导出, 老系统可能没有
        # keybd_event 第4参 dwExtraInfo 是 ULONG_PTR(指针宽度) —— 必须按指针宽度绑, 传 None 即 NULL
        ("keybd_event", [wintypes.BYTE, wintypes.BYTE, DWORD, ctypes.c_void_p], None),
        ("ShowWindow", [HWND, INT], BOOL),
        ("SetWindowPos", [HWND, HWND, INT, INT, INT, INT, UINT], BOOL),
        ("GetWindowThreadProcessId", [HWND, PDWORD], DWORD),
        ("AttachThreadInput", [DWORD, DWORD, BOOL], BOOL),
        ("GetClassNameW", [HWND, LPWSTR, INT], INT),
        ("GetWindowTextW", [HWND, LPWSTR, INT], INT),
        ("EnumWindows", [ENUMPROC, LPARAM], BOOL),
    )


_bound_user32 = None
_bound_kernel32 = None


def _win_dll(name: str, sigs_of):
    """按 DLL 名惰性取句柄 + 逐个绑签名(骨架单点, issue 26-10-11-0352-refactor-infra-win-dll-lazy-bind-dup)

    `_win_user32` / `_win_kernel32`(及将来的新 DLL)共用「取句柄 -> 逐个 `_win_bind`
    绑 argtypes/restype」流程, 只差 DLL 名与签名清单。取不到返回 None; is_windows
    早退与缓存由调用方(`_win_*` getter)负责 —— 签名必须绑死的理由见 `_win_user32`。

    WARN: `sigs_of` 是签名清单的**工厂(可调用)**, 不是现成元组 —— 别"顺手"改成直接传
    `_WIN_USER32_SIGNATURES()`: 签名表构造会碰 `ctypes.WINFUNCTYPE`(POSIX 上不存在),
    写成实参就在**进入本函数之前**求值, 于是"`ctypes.windll` 取不到 -> 返回 None"这层
    安全网被绕过, POSIX 上直接抛 `AttributeError`(2026-10-13 Linux CI 4 条红即此;
    见 kb.pit show patching-windows-linux-ci-linux-ci-4)。传工厂把构造推到 windll 探测**成功之后**。
    """
    try:
        import ctypes

        dll = getattr(ctypes.windll, name)
    except (ImportError, AttributeError, OSError):
        return None
    for fn_name, argtypes, restype in sigs_of():
        _win_bind(getattr(dll, fn_name, None), argtypes, restype)
    return dll


def _WIN_KERNEL32_SIGNATURES():
    """kernel32 各 API 的 (名字, argtypes, restype) 清单 —— 同 _WIN_USER32_SIGNATURES 口径"""
    from ctypes import wintypes

    return (("GetCurrentThreadId", [], wintypes.DWORD), )


def _win_user32():
    """user32 句柄(惰性取用 + **逐个绑签名** + 拿不到返回 None)

    WARN: 签名必须绑死 —— 2026-09-30 实测(同一窗口、同一时刻, 唯一变量是有没有 argtypes):
      未绑 -> `SetWindowPos(hwnd, HWND_TOPMOST, ...)` **ret=0**, Z 序纹丝不动, 且
      `GetLastError()` 仍为 0(典型的"静默无效"); 绑了 -> ret=1, 窗口立刻抬到顶层。
    根因: 不绑 argtypes 时 ctypes 把所有参数按 **32 位 int** 传, 而 `HWND` 与"可插图句柄"
    (`HWND_TOPMOST = (HWND)-1`) 是**指针宽度**的 —— x64 寄存器高 32 位留着上一个调用的
    残留值, 于是 -1 被当成真实窗口句柄、目标 hwnd 被当成无效句柄。凡**取 HWND 参数**的调用
    (`GetClassNameW` / `GetWindowTextW` / `SetForegroundWindow` …) 都吃同一套随机概率:
    窗口类名查不到、标题取空、焦点抢不上 —— 这才是"**有概率**不弹到顶层"的真根因,
    与前台锁、与 Z 序手段都无关(旧单测注入的是假 user32, 永远测不出这一类 x64 ABI 问题)。
    POSIX 上 `ctypes.windll` 不存在, 顶层引用会让 CI ImportError(见 testing/file-conventions.md)
    —— 返回 None 让调用方早退, 而不是靠"恰好抛了异常"决定行为。
    测试可 monkeypatch 本函数注入假 user32(理由同 `_WIN_USER32_SIGNATURES` 的存在: 真调
    shell API 会把开发机窗口摆弄乱)。

    WARN: is_windows 早退必须在缓存判定**之前**: 非 Windows 上即便留有陈旧缓存也先返回 None
    (守阵 test_win_user32_kernel32_non_windows_none 不重置 `_bound_*`, 靠该顺序保证)。
    """
    global _bound_user32
    if not is_windows():
        return None
    if _bound_user32 is not None:
        return _bound_user32
    _bound_user32 = _win_dll("user32", _WIN_USER32_SIGNATURES)
    return _bound_user32


def _win_kernel32():
    """kernel32 句柄(同 `_win_user32`: 惰性 + 绑签名; 目前只需 `GetCurrentThreadId`)"""
    global _bound_kernel32
    if not is_windows():
        return None
    if _bound_kernel32 is not None:
        return _bound_kernel32
    _bound_kernel32 = _win_dll("kernel32", _WIN_KERNEL32_SIGNATURES)
    return _bound_kernel32


def _win_explorer_hwnds() -> set:
    """当前所有 Explorer 文件夹窗口的 HWND 集合(EnumWindows 按类名过滤)。

    只读窗口枚举, 不产生任何系统副作用; 任何失败返回空集, 绝不抛错 —— 快照失败时调用方
    跳过置前, 行为退化为修复前。句柄一律经 `_win_user32()` 拿(签名已绑: 未绑时
    `GetClassNameW` 会 sporadically 返回垃圾, 差集快照跟着随机失灵 —— 见该处实测)。
    """
    user32 = _win_user32()
    if user32 is None:
        return set()
    try:
        import ctypes
        from ctypes import wintypes

        hwnds = set()
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _on_window(hwnd, _lparam):
            buf = ctypes.create_unicode_buffer(32)
            if user32.GetClassNameW(hwnd, buf, 32) and buf.value == _EXPLORER_WND_CLASS:
                hwnds.add(hwnd)
            return True

        proc = enum_proc(_on_window)  # 局部引用防回调被 GC
        user32.EnumWindows(proc, 0)
        return hwnds
    except (ImportError, AttributeError, OSError):
        return set()


def _win_topmost_once(hwnd) -> None:
    """把窗口压到**所有非 topmost 窗口之上**(TOPMOST 挂一下立刻摘, 即经典开关式提升)。

    为何必须有这一层: `SetForegroundWindow` 受 Windows 前台锁约束 —— 后台进程(WebUI 的
    uvicorn 线程池 / 托盘线程)没拿到前台权限时它会被**静默拒绝**, 新开的资源管理器因此留在
    浏览器后面(用户报的"不弹出至顶层")。而 Z 序调整不受前台锁约束: `SetWindowPos` 配
    `SWP_NOACTIVATE`(不抢焦点, 只动顺序)后台进程调用也必定被受理 —— "看得见"这一层单独
    兜住, 与"抢得到焦点"解耦。抬完立刻摘掉 topmost, 避免它长期钉在所有窗口之上。
    """
    user32 = _win_user32()
    if user32 is None:
        return
    try:
        HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
        SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0001, 0x0002, 0x0010, 0x0040
        flags = SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_SHOWWINDOW
        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
        user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
    except (AttributeError, OSError):
        pass


def _win_switch_to_this_window(hwnd) -> bool:
    """兜底硬切: `user32.SwitchToThisWindow`(Win95 起在 user32 里导出, Win11 仍在)

    它绕的是前台锁本身( shell 内部切窗口就走这条路), 因此比 AttachThreadInput 那套更硬;
    代价是非公开接口 —— 取不到就 False, 绝不因为少了它影响前面各层的成果。
    """
    user32 = _win_user32()
    if user32 is None:
        return False
    try:
        user32.SwitchToThisWindow(hwnd, True)
        return True
    except (AttributeError, OSError):
        return False


def _win_alt_unlock_foreground(hwnd) -> bool:
    """合成一次裸 ALT 按下-抬起解锁前台锁后重试 SetForegroundWindow; 返回是否真的拿到前台。

    为何需要这一层(2026-11-19 用户报障"焦点没有落到文件管理器"真机取证): 前台是 Electron/
    Chrome 系窗口(浏览器 / ZCode 本体)时, **AttachThreadInput 即使成功(ret=1)也借不到权限**
    —— 随后的 SetForegroundWindow 依旧被前台锁拒绝(ret=0), 4 次重试全灭; 表现为窗口已抬到
    顶层但键盘焦点留在原前台应用, 方向键进不了文件列表。经典解锁手段是合成一次裸 ALT 键击:
    系统把"刚发生过输入事件"记在调用进程头上, 前台锁随之放行 —— 2026-11-19 真机复测
    (schtasks 起的冷后台进程, 前台=ZCode/Electron): 借权限路线 SetForegroundWindow ret=0,
    合成 ALT 后 ret=1 且稳定持住前台。
    键击本身落在**当时的焦点窗口**上, 裸 ALT 不构成组合键, 绝大多数应用忽略之, 副作用一次性;
    且只在前面"不合成输入"的手段失败后才走到这里。失败静默返回 False 交给硬切兜底 —— 置前
    仍属锦上添花, 绝不影响打开本体。
    """
    user32 = _win_user32()
    if user32 is None:
        return False
    try:
        VK_MENU, KEYEVENTF_KEYUP = 0x12, 0x0002
        user32.keybd_event(VK_MENU, 0, 0, None)
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, None)
        user32.SetForegroundWindow(hwnd)
        return user32.GetForegroundWindow() == hwnd
    except (AttributeError, OSError):
        return False


def _win_force_foreground(hwnd) -> bool:
    """把窗口抬到顶层并争取前台焦点; 返回它是否**真的**成了前台窗口。

    四层升级, 每层独立失败静默、互不为前置条件(见 `_win_topmost_once` 的为何必须):
      1. **Z 序**(必定受理): TOPMOST -> NOTOPMOST 提升 —— 用户看到的"不弹到顶层"由这层解决;
      2. **焦点**(可能被拒): AttachThreadInput 借前台线程的权限 -> SetForegroundWindow -> 拆开;
      3. **ALT 解锁**(可能被拒): 合成一次裸 ALT 键击放行前台锁 -> 重试 SetForegroundWindow
         —— Electron/Chrome 系前台窗口下借权限路线失效(实测 ret=1 借到、取焦仍 ret=0),
         见 `_win_alt_unlock_foreground`;
      4. **硬切**(兜底): 仍没拿到焦点才试 `SwitchToThisWindow`。
    窗口不可见 / 最小化的先还原、先显示 —— 被别的手段藏起来的窗口拿到焦点也看不见。
    各层跑完仍没焦点也**不算失败**: 它已经压在所有普通窗口之上, 用户点一下即可 —— 重试由
    调用方按 `_EXPLORER_FG_RETRY` 封顶地做, 这里不做无限执念。
    """
    user32 = _win_user32()
    kernel32 = _win_kernel32()
    if user32 is None or kernel32 is None:
        return False
    try:
        SW_SHOW, SW_RESTORE = 5, 9
        if not user32.IsWindow(hwnd):
            return False
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        elif not user32.IsWindowVisible(hwnd):
            user32.ShowWindow(hwnd, SW_SHOW)
        _win_topmost_once(hwnd)
        fg = user32.GetForegroundWindow()
        cur = kernel32.GetCurrentThreadId()
        fg_thread = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = bool(fg) and fg_thread != cur and user32.AttachThreadInput(cur, fg_thread, True)
        try:
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(cur, fg_thread, False)
        if user32.GetForegroundWindow() == hwnd:
            return True
        if _win_alt_unlock_foreground(hwnd):
            return True
        _win_switch_to_this_window(hwnd)
        user32.BringWindowToTop(hwnd)
        return user32.GetForegroundWindow() == hwnd
    except (AttributeError, OSError):
        return False


def _win_reuse_title_candidates(target: str) -> set:
    """复用已有窗口场景下, 目标所在 Explorer 窗口可能的标题名集合。

    实测(2026-09-30, Win11): `SHOpenFolderAndSelectItems` 传目录/文件 pidl 都是**打开父窗口
    并选中目标**(目录也一样 —— 上面"传目录 pidl = 打开该目录"的旧描述与实测不符) —— 所以
    复用窗口的标题可能是父目录名(本次导航落点), 也可能是目标名(窗口本来就开着该目录)。
    盘根两候选都为空, 调用方据此跳过兜底。
    """
    t = os.path.normpath(target)
    names = {os.path.basename(t)}
    parent = os.path.dirname(t)
    if parent and parent != t:
        names.add(os.path.basename(parent))
    return {n for n in names if n}


def _win_match_reused_explorer(hwnds: set, before: set, names: set):
    """在**打开前就存在**的 Explorer 窗口里按标题找本次导航落点(HWND / 找不到 None)

    只在这些窗口里找: 差集(新窗口)优先, 复用场景根本没有新窗口; Win11 标题带
    " - 文件资源管理器" 类本地化后缀, 用 `名字 + " - "` 前缀匹配绕开语言差异。
    """
    for h in sorted(hwnds):
        if h not in before:
            continue
        title = _win_window_text(h)
        if any(title == n or title.startswith(n + " - ") for n in names):
            return h
    return None


def _win_wait_explorer(before: set, target: str, deadline=None):
    """等本次打开的资源管理器窗口出现并返回 HWND(超时 None)

    两条策略**每轮都试**(命中就停): 1. 快照差集 = 本次新建的 Explorer 窗口(最常见);
    2. 按标题在旧窗口里找 = Explorer **复用已有窗口/标签页**导航, 不新建窗口 —— 这是上一轮
    修复的主要漏网点: 旧实现把2当"新窗口等不到"的兜底放在 2s 超时之后才做一次, 慢于 2s 的
    复用导航整个漏掉, 表现为"有概率不置前"。
    两条都不中有两种可能: Shell 还在慢慢建窗(继续轮询到 `_EXPLORER_FG_TIMEOUT`), 或本次
    打开压根没出窗口(PIDL/字符串路线都失败) —— 两者都静默处理, 返回 None 让调用方跳过置前。

    `deadline` 是单调秒绝对时刻: open_path_isolated 传入以把「等待 + 重试」整体压在
    fg_timeout 内; None 时沿用模块级 `_EXPLORER_FG_TIMEOUT`, 原同步 open_path 行为不变。
    """
    before = set(before)
    names = _win_reuse_title_candidates(target)
    # 等待预算只做时长测量: 单调钟语义走取时单点(S2 时钟注入收编); sleep 节拍不属取时, 原样保留
    deadline = SYSTEM_CLOCK.monotonic() + _EXPLORER_FG_TIMEOUT if deadline is None else deadline
    while True:
        hwnds = _win_explorer_hwnds()
        new = sorted(hwnds - before)
        if new:
            return new[0]  # 一般只有一个; 多个时任一都属本次打开
        if names:
            reused = _win_match_reused_explorer(hwnds, before, names)
            if reused is not None:
                return reused
        remaining = deadline - SYSTEM_CLOCK.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(_EXPLORER_FG_POLL, remaining))  # 不越过 deadline(隔离入口的 5s 总预算)


def _win_foreground_new_explorer(before: set, target: str, deadline=None) -> bool:
    """找到本次打开的资源管理器窗口并把它抬到顶层; 返回是否成功拿到前台焦点。

    只解决"用户看得见"(Z 序): 焦点靠 `_win_force_foreground` 尽力争取, 争不到也**不再有任何
    后果** —— 窗口已压在所有普通窗口之上, 用户点一下即可。失败一律静默(debug 留痕),
    绝不影响打开本体 —— 置前是锦上添花。

    `deadline`(单调秒绝对时刻)由隔离入口传入时, 等待与重试共用一个预算(不越过 fg_timeout);
    四层置前链路 `_win_force_foreground` 逐层照跑、失败静默语义不变。
    """
    # deadline=None 时保持两参数调用形态(既有测试/托盘调用点按此签名打桩)。
    hwnd = _win_wait_explorer(before, target) if deadline is None else _win_wait_explorer(before, target, deadline)
    if hwnd is None:
        logger.debug(f"打开目标文件夹: 未定位到本次的资源管理器窗口, 跳过置前 | {target}")
        return False
    for i in range(_EXPLORER_FG_RETRY):
        if deadline is not None and SYSTEM_CLOCK.monotonic() >= deadline:
            logger.debug(f"打开目标文件夹: 置前重试超出总时限, 停止 | hwnd={hwnd} {target}")
            break
        if _win_force_foreground(hwnd):
            return True
        gap = _EXPLORER_FG_RETRY_GAP * (i + 1)  # 渐进间隔: 等 Shell 建窗动画落地再争取焦点
        if deadline is None:
            time.sleep(gap)
        else:
            remaining = deadline - SYSTEM_CLOCK.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(gap, remaining))
    logger.debug(f"打开目标文件夹: 窗口已抬到顶层但未取得前台焦点(前台锁) | hwnd={hwnd} {target}")
    return False


def _win_window_text(hwnd) -> str:
    """窗口标题文本(GetWindowTextW); 失败返回空串, 绝不抛错(仅置前兜底匹配用)"""
    user32 = _win_user32()
    if user32 is None:
        return ""
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        return buf.value
    except (AttributeError, OSError):
        return ""


def _win_foreground_explorer_async(before: set, target: str, deadline=None) -> None:
    """后台线程执行 `_win_foreground_new_explorer`(不阻塞调用线程, daemon 随进程退场)。

    open_path 的调用方是 WebUI 端点 / 托盘菜单 —— 找窗口最多轮询 `_EXPLORER_FG_TIMEOUT`,
    不能挂住它们。隔离入口传入 `deadline` 时等待+重试共用这一预算; None 时给后台函数只传
    两个位置参数, 保持原同步 open_path 的调用形态不变。
    """
    t0 = SYSTEM_CLOCK.monotonic()
    logger.debug(f"打开目标文件夹: 置前 daemon 启动 | hwnd快照={len(before)} {target}")
    kwargs = {"deadline": deadline} if deadline is not None else {}
    threading.Thread(
        target=_win_foreground_new_explorer,
        args=(before, target),
        kwargs=kwargs,
        name="open-path-foreground",
        daemon=True,
    ).start()
    logger.debug(f"打开目标文件夹: 置前 daemon 已启动(耗时 {SYSTEM_CLOCK.monotonic() - t0:.3f}s) | {target}")


def open_path(path: str, select: bool = False) -> None:
    """用系统默认方式打开文件/目录(跨平台: Windows 资源管理器 / macOS open / Linux xdg-open)

    R10-10: `select=True` 表示"打开所在文件夹并**定位选中**该文件"(单文件种子: 用户要在
    文件夹里看到那一个文件, 而不是被丢进一个装了上百个种子的目录):
    - Windows: Shell PIDL 传**文件** pidl -> 资源管理器打开父目录并高亮选中该文件
      (长路径唯一可行; 见 `_win_shell_open`);
    - macOS: `open -R <file>`(Reveal in Finder);
    - Linux: 无通用"选中"语义(依赖具体文件管理器), 退化为打开父目录 —— 明确比静默丢弃好。
    目标不是已存在文件(或平台不支持)时退化为普通打开该路径, 不抛错(动作类工具的容错优先)。

    `select=False` + **目录** = "打开**进入**该目录"(显示其中内容) —— 目录里有多条内容条目,
    在父目录里高亮目录本身对用户无用(2026-10-11 用户诉求):
    - Windows: 外部进程 `explorer.exe <dir>` 进入(`_win_external_enter`, `Popen` 不等待)。
      进程内不再用 `_win_shell_enter`(`ShellExecuteExW` + lpIDList / IContextMenu), Popen
      失败也不降级回 `_win_shell_open` / `_win_string_open`; 失败经 `open_path_isolated`
      既有回执通道报给 WEBUI(同步 `open_path` 则直接上抛);
    - macOS/Linux: `open <dir>` / `xdg-open <dir>` 本就是进入语义(分支逐字未变)。

    长路径(>MAX_PATH, Windows): 进入目录沿用字符串路线的上溯策略(剥 `\\\\?\\` 前缀后退到
    MAX_PATH 以内的祖先), 目标机能否由 explorer 直接进入超长目录由真机清单待验; **定位选中**
    仍走 Shell PIDL; 目录判定一律经 `_exists_dir`(带前缀)。
    macOS/Linux 无 260 限制(PATH_MAX 1024 / 4096), 分支**逐字保持改动前行为**。

    !`_win_shell_open` 只在 `is_windows()` 分支内调用 —— 它在 POSIX 上是空转, 而测试期副作用
    记账器把该入口整体计入 LAUNCH(放行清单为空), 无谓调用会变成假阳性。

    弹出置前: Shell 打开的资源管理器窗口对**后台进程调用方**(托盘 / uvicorn 线程池)有概率
    留在浏览器后面(不弹到顶层) —— 打开前快照 Explorer 窗口集合, 打开后后台线程找本次窗口
    抬到顶层(见 `_win_foreground_new_explorer`; 置前属锦上添花, 任何失败静默, 不影响打开本体)。
    """
    _open_path(path, select)


class _OpenPathShellTimeout(Exception):
    """Shell 段已过硬时限: 隔离入口内部用它在关键点停步, 不抛给上层调用方。"""


def _check_shell_deadline(deadline) -> None:
    """关键点检查 Shell 段预算; deadline=None(同步 open_path)时零开销、行为不变。"""
    if deadline is not None and SYSTEM_CLOCK.monotonic() >= deadline:
        raise _OpenPathShellTimeout("Shell 段超时")


def _open_path(path, select, *, shell_deadline=None, fg_timeout=None):
    """与 open_path 同链路的内部执行体; 仅隔离入口注入 Shell/置前硬时限, 默认行为逐字不变。"""
    _check_shell_deadline(shell_deadline)
    if is_windows():
        t0 = SYSTEM_CLOCK.monotonic()
        logger.debug(f"打开目标文件夹: Shell 段进入 | select={select} path={path}")
        _check_shell_deadline(shell_deadline)
        before = _win_explorer_hwnds()
        try:
            _check_shell_deadline(shell_deadline)
            if select and _exists_file(path):
                t_step = SYSTEM_CLOCK.monotonic()
                logger.debug(f"打开目标文件夹: 调用 _win_shell_open(SHParseDisplayName+SHOpenFolderAndSelectItems) | {path}")
                _check_shell_deadline(shell_deadline)
                if _win_shell_open(path):  # 文件 pidl -> 打开父目录并选中该文件
                    logger.debug(f"打开目标文件夹: _win_shell_open 成功(耗时 {SYSTEM_CLOCK.monotonic() - t_step:.3f}s) | {path}")
                    return
                logger.debug(f"打开目标文件夹: _win_shell_open 失败(耗时 {SYSTEM_CLOCK.monotonic() - t_step:.3f}s) | {path}")
                t_step = SYSTEM_CLOCK.monotonic()
                _check_shell_deadline(shell_deadline)
                _win_string_open(path, select=True)  # subprocess.run(explorer /select,)
                logger.debug(f"打开目标文件夹: _win_string_open 返回(耗时 {SYSTEM_CLOCK.monotonic() - t_step:.3f}s) | {path}")
                return
            _check_shell_deadline(shell_deadline)
            if _exists_dir(path):
                # 目录 = **进入**该目录: 交外部 explorer.exe, Shell 扩展只可能崩在子进程。
                # Popen 成功立即返回, 不降级到任何进程内 Shell / os.startfile; 失败上抛由
                # open_path_isolated 既有异常通道写回执。
                t_step = SYSTEM_CLOCK.monotonic()
                logger.debug(f"打开目标文件夹: 调用 _win_external_enter(Popen explorer.exe) | {path}")
                _check_shell_deadline(shell_deadline)
                _win_external_enter(path)
                logger.debug(f"打开目标文件夹: _win_external_enter 返回(耗时 {SYSTEM_CLOCK.monotonic() - t_step:.3f}s) | {path}")
                return
            t_step = SYSTEM_CLOCK.monotonic()
            _check_shell_deadline(shell_deadline)
            _win_string_open(path, select=False)  # os.startfile / explorer
            logger.debug(f"打开目标文件夹: _win_string_open 返回(耗时 {SYSTEM_CLOCK.monotonic() - t_step:.3f}s) | {path}")
            return
        finally:
            logger.debug(f"打开目标文件夹: Shell 段退出(耗时 {SYSTEM_CLOCK.monotonic() - t0:.3f}s) | {path}")
            # 超时未开成不做无谓置前; 正常路径维持原来的两参数调用形态(同步 open_path 行为不变)。
            if shell_deadline is None or SYSTEM_CLOCK.monotonic() < shell_deadline:
                if fg_timeout is None:
                    _win_foreground_explorer_async(before, path)
                else:
                    _win_foreground_explorer_async(before, path, SYSTEM_CLOCK.monotonic() + fg_timeout)
    # ---- macOS / Linux: 以下与改动前逐字一致(仅多零开销的 deadline 检查) ----
    if select and os.path.isfile(path):
        if is_mac():
            _check_shell_deadline(shell_deadline)
            subprocess.run(["open", "-R", path], check=False)
            return
        path = os.path.dirname(path)  # Linux: 退化到父目录
    _check_shell_deadline(shell_deadline)
    if is_mac():
        subprocess.run(["open", path], check=False)
    else:
        subprocess.run(["xdg-open", path], check=False)


def open_path_isolated(
    path: str,
    select: bool = False,
    *,
    shell_timeout: float = 8.0,
    fg_timeout: float = 5.0,
    on_done=None,
) -> None:
    """在 daemon 线程执行 open_path 的完整 Shell + 置前链路, 主线程立即返回。

    批次2(WEB 端点)对接契约: `on_done(result)` 是完成回调, result 恒为 dict ——
    成功 `{"ok": True, "truth": {"opened": <path>, "select": <bool>}}`;
    失败 `{"ok": False, "error": <中文错误信息>}`。回调最多触发一次, 由上层据此 set_result。

    硬超时: Shell 段总时限 `shell_timeout` 秒(默认 8), 置前段总时限 `fg_timeout` 秒(默认 5,
    沿用 `_EXPLORER_FG_TIMEOUT`/轮询步长/4 次重试, 等待与重试共用同一 deadline 不超支)。
    ctypes/Shell 调用无法被 Python 超时中断, 也不靠杀线程实现: 超时由独立 daemon 计时线程
    回调失败, 工作线程在关键点检查 deadline 后自然结束(卡在 Shell 内的线程 daemon 随进程退场)。
    调用方不 join 这两个线程。

    S0.1 看门狗: 入口处 arm, 工作线程完成/异常时 cancel(generation 守卫防误 cancel 别的 arm)。
    """
    done = threading.Event()
    lock = threading.Lock()
    fired = False

    def _finish(result):
        nonlocal fired
        with lock:
            if fired:
                return
            fired = True
        done.set()
        if on_done is not None:
            try:
                on_done(result)
            except Exception:
                logger.debug("打开目标文件夹: on_done 回调异常(不影响打开链路)", exc_info=True)

    def _timeout_guard():
        if done.wait(max(shell_timeout, 0.0)):
            return
        _finish({"ok": False, "error": f"打开目标文件夹超时: Shell 段超过 {shell_timeout:g} 秒"})

    token = arm_open_path_watchdog()

    def _run():
        try:
            deadline = SYSTEM_CLOCK.monotonic() + shell_timeout
            _open_path(path, select, shell_deadline=deadline, fg_timeout=fg_timeout)
            _finish({"ok": True, "truth": {"opened": path, "select": bool(select)}})
        except _OpenPathShellTimeout:
            _finish({"ok": False, "error": f"打开目标文件夹超时: Shell 段超过 {shell_timeout:g} 秒"})
        except Exception as exc:
            _finish({"ok": False, "error": f"打开目标文件夹失败: {exc}"})
        finally:
            cancel_open_path_watchdog(token)

    threading.Thread(target=_run, name="open-path-isolated", daemon=True).start()
    threading.Thread(target=_timeout_guard, name="open-path-isolated-timeout", daemon=True).start()
