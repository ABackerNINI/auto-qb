"""全局流量监视器联动单点(计划 26-10-17-0339 S16): 探测 -> 保障可达(缺席拉起) -> 状态.

发现层的唯一事实源是工具写在**用户级平台目录**的指针 endpoint.json(D6):

- `probe()` 读指针 -> 用指针里的 host/port/token_path 发 `GET /status` 探活, 200 才算在跑
  (D7); **残留指针**(文件在但探活失败)不算就绪、不阻止拉起; pid 仅作展示。指针是整机
  共享的用户级文件, 发送前过安全闸(issue 26-11-07-0527): host 限 localhost/回环字面量
  (parse_pointer 把守 —— 工具侧 fail-fast 只允许回环绑定), token_path 必须钉在指针自报
  data_dir 内(probe/fetch_last_spike 把守) —— 校验失败视为未就绪, 不读密钥不发请求。
- `ensure_running()` 缺席时按 D10 解析启动目标(tool_exe 优先, 否则 tool_dir / 仓库内默认目录
  里的 D19 启动器)并 detached 执行 —— **零参数**(自启意图写死在启动器里, D13); 拉起失败按
  D14 **固定 30s 退避**重试; 探活成功即直接订阅(别的实例已拉起也不重复拉)。
- `status()` 供设置页状态区读五态(plan §05), 并只读附带让位/被拒注记(D7: 工具侧
  书写/清除, auto-qb 不读不写记录);
- `run_claim()` 有界前台执行安装内 claim 启动器(D4/D5: 人工易主唯一通道) ——
  「谁是正主」的判定与书写全沉工具侧, auto-qb 只编排执行与转述结论。

「启动工具」是可注入的**模块级单点** `launch_tool` —— tests/sidefx.py 的 POPEN 白名单只放行
`node` 与临时 wrapper, 测试一律注入假动作(`monkeypatch.setattr(agent, "launch_tool", fake)`),
生产走真 Popen(Windows `CREATE_NO_WINDOW` / POSIX 新会话)。

HTTP 与密钥读取复用 `webui.tool_client` 的单点(`call_tool` / `read_token`): 工具控制面契约只在
那里定义一次; 函数内延迟 import 规避与 tool_client 的循环依赖(它要 import 本模块用订阅编排)。
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from ...infra.clock import SYSTEM_CLOCK
from ...infra.utils import is_windows

logger = logging.getLogger(__name__)

#: 指针目录叶名与文件名(D6): 与工具侧 gtm.storage 的常量同源 —— **镜像而非 import**
#: (工具是独立包/venv, auto-qb 不 import 它); 改这里必须同步 ../tools/global-traffic-monitor。
POINTER_DIR_NAME = "global-traffic-monitor"
ENDPOINT_FILE_NAME = "endpoint.json"

#: gtm-c++ 指针与工具常量(plan 26-12-20-2238 §03 D20/D23): 镜像 C++ 侧
#: tools/global-traffic-monitor-cpp/src/orchestrator/paths.cpp 与 bin/win-x64/manifest.json
CPP_POINTER_DIR_NAME = "global-traffic-monitor-cpp"
CPP_EXE_NAME = "global-traffic-monitor-cpp.exe"

#: 指针格式版本(plan §05): 读到未知值只告警不猜字段(D6) —— 不改写、不臆断
ENDPOINT_SCHEMA = 1

#: 正主注册镜像常量(计划 26-10-20-1316 §03): 与工具侧 gtm.identity 同源 —— 镜像而非 import
#: (D7/D8: auto-qb 零记录读写; 实际只消费 deferred.json(只读展示)与 claim 启动器(定位执行),
#:  其余常量钉住契约完整性, 由 test_pointer_constants_mirror_tool_side 同址核对)
PRIMARY_FILE_NAME = "primary.json"
DEFERRED_FILE_NAME = "deferred.json"
DEFERRED_SCHEMA = 1
ID_FILE_NAME = "tool-id"
CLAIM_LAUNCHER_WINDOWS = "claim.cmd"
CLAIM_LAUNCHER_POSIX = "claim.sh"

#: 工具根目录的仓库内默认位置(D10 2): tool_dir 留空时的兜底(源码态)
_DEFAULT_TOOL_DIR_PARTS = ("tools", "global-traffic-monitor")
#: gtm-c++ 仓库内默认目录(源码态)
_CPP_DEFAULT_TOOL_DIR_PARTS = ("tools", "global-traffic-monitor-cpp")

#: 启动器文件名(D19): 工具侧唯一知道「怎么起」的地方; Windows 用 .cmd, 其余用 .sh
_LAUNCHER_WINDOWS = "launch.cmd"
_LAUNCHER_POSIX = "launch.sh"

#: 单次 `GET /status` 探活的请求超时(秒): 本机回环, 正常亚毫秒级; 给足余量但不无限等
PROBE_TIMEOUT_S = 10.0

#: 最近异常取数(`fetch_last_spike`)的专用超时(秒, 26-11-03 review): 比探活短 —— 该调用
#: 在主循环线程的流量快照 refresh() 里同步执行, 且语义是「允许失败、失败即静默保留旧段」
#: 的横幅数据源, 不值得为主循环停顿付出 10s 级代价; 探活(可能触发拉起判据)才需要大余量
SPIKE_TIMEOUT_S = 3.0

#: claim 有界前台执行的超时(秒, 计划 §03): 跑安装内 claim 启动器(试锁+改写记录+清
#: 注记), 正常亚秒级; 给足余量但不无限等 —— UI 线程不能被 claim 卡死
CLAIM_TIMEOUT_S = 30.0

#: 拉起后等探活的窗口(秒, plan §05 默认): 首次引导 120s(含 uv 装依赖) / 常态 10s
FIRST_BOOT_WINDOW_S = 120.0
STEADY_WINDOW_S = 10.0

#: 拉起失败退避(秒, D14): **固定值**不做指数增长 —— 工具起不来多半是配置问题, 不是抖动
RELAUNCH_BACKOFF_S = 30.0

#: 指针安全闸拒绝告警的最小间隔(秒; 节流, 照 traffic_store._BAD_LINE_WARN_GAP_S 先例):
#: probe 是订阅线程未就绪态 ~3s 一轮的常驻调用, 被改写的指针是持续态, 不节流等于刷屏
_SEND_REJECT_WARN_GAP_S = 3600.0

#: 拒绝告警节流表(键 = "host:<host>"(host 闸)或 "<base_url>|<token_path>"(归属闸)
#: -> 上次 WARNING 时刻): 只增不清, 与 traffic_store._bad_line_warn_ts 同款取舍
#: (最坏重复告警一次, 无害)
_send_reject_warn_ts: dict = {}


def _platform_data_home() -> str:
    """用户级数据根目录(平台惯例)单点: 镜像 gtm.storage._platform_data_home()(D6)

    Windows %LOCALAPPDATA% / macOS ~/Library/Application Support / Linux $XDG_DATA_HOME
    或 ~/.local/share。平台判定走 infra.utils 单点, 与工具侧口径一致。
    """
    if is_windows():
        return os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    return os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")


def pointer_dir() -> str:
    """发现指针所在的用户级平台目录(D6): 整机共享一处(多 auto-qb 实例发现同一工具)"""
    return os.path.join(_platform_data_home(), POINTER_DIR_NAME)


def endpoint_path() -> str:
    """发现指针 endpoint.json 的绝对路径(D6); 测试按需 monkeypatch 本函数重定向"""
    return os.path.join(pointer_dir(), ENDPOINT_FILE_NAME)


def cpp_pointer_dir() -> str:
    """gtm-c++ 发现指针所在的用户级目录(%LOCALAPPDATA%/global-traffic-monitor-cpp/)"""
    return os.path.join(_platform_data_home(), CPP_POINTER_DIR_NAME)


def cpp_endpoint_path() -> str:
    """gtm-c++ 发现指针 endpoint.json 的绝对路径; 测试按需 monkeypatch 本函数重定向"""
    return os.path.join(cpp_pointer_dir(), ENDPOINT_FILE_NAME)


def default_tool_dir(cpp: bool = False) -> str:
    """仓库内工具默认安装目录(D10 2): tool_dir 留空时的兜底(源码态 <仓库根>/tools/...)"""
    parts = _CPP_DEFAULT_TOOL_DIR_PARTS if cpp else _DEFAULT_TOOL_DIR_PARTS
    return str(Path(__file__).resolve().parents[4].joinpath(*parts))


@dataclass(frozen=True)
class ToolEndpoint:
    """指针解析出的工具控制面端点(D6/§05): 密钥与端口全部来自这里"""
    base_url: str
    token_path: str
    data_dir: str = ""
    version: str = ""
    pid: int = 0
    autostart_registered: bool = False
    # 启动期自启注册的失败原因(issue 26-10-17-1455): 指针可选字段, 缺省/旧指针 -> None
    autostart_error: Optional[str] = None


@dataclass(frozen=True)
class LaunchTarget:
    """D10 解析出的拉起目标: 可执行文件(tool_exe)或工具侧启动器脚本(D19)"""
    path: str
    is_exe: bool
    label: str


def read_pointer(path: Optional[str] = None) -> Optional[dict]:
    """读指针载荷; 指针缺失 -> None, 读/解析失败只告警并当缺席"""
    target = path or endpoint_path()
    try:
        with open(target, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        logger.warning(f"读取全局流量监视器指针失败({target}): {e}")
        return None


def _host_is_local(host: str) -> bool:
    """host 是否落回环允许面(issue 26-11-07-0527 R1#65; 双面评审收窄: 删 is_private 分支)

    指针是整机共享的用户级文件, 任何本机进程都能改写; host 不设白名单等于把本地密钥
    文件内容当凭据发往任意主机。工具侧 gtm/config.py 的 _check_http_host fail-fast 强制
    回环绑定(127.0.0.0/8 / ::1 / localhost) —— 合法指针的 host 只能是回环/localhost 字面量,
    允许面因此收窄为回环单点; is_private 会放行可路由出公网的隧道形态(6to4/Teredo/NAT64,
    实测 64:ff9b::8.8.8.8 的 is_private=False), 对合法形态毫无增量。非字面量主机名一律
    拒绝 —— 指针只该写地址字面量, 需域名解析才能判定的 host 本身不可信(解析结果可被
    指向公网, 且解析是探活路径上的新副作用)。

    IPv4-mapped 显式解包后判 is_loopback: 解包委托 CPython 3.12.0 起已在源码(项目解释器
    3.13.15 实测 mapped 回环 is_loopback=True), 显式解包让判定不随解释器版本漂移。
    """
    h = host.strip()
    if h.startswith("[") and h.endswith("]"):
        h = h[1:-1]  # base_url 形态的 IPv6 字面量
    if h.lower() == "localhost":
        return True
    try:
        addr = ipaddress.ip_address(h)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped  # mapped 回环按内嵌 IPv4 判, 不随版本漂移
    return addr.is_loopback


def _token_path_confined(token_path: str, data_dir: str) -> bool:
    """token_path 是否钉在指针自报的 data_dir 内(issue 26-11-07-0527 R1#65)

    工具侧恒把密钥写在其数据目录内(server.py: token_path = abspath(data_dir)/monitor.token,
    指针的 data_dir 字段与它同源), 故以指针 data_dir 为锚做 realpath 前缀判断 —— ..
    与 symlink 逃逸在解析后现形, normcase 抹平 Windows 大小写/斜杠差异。工具恒写
    abspath, 相对路径与 data_dir 缺失不在合法形态里, 一律判失败(保守默认, 法则 2)。

    残余面明示(双面评审 4): 锚(data_dir)与被检路径(token_path)同出一指针 —— 指针
    **全字段改写**(两者同被改)不设防, 本闸只把「任意本地路径」收窄为「自报数据目录内」;
    跨出本机的外发面由 host 允许面兜底(parse_pointer 回环单点, 改写后的指针最多发往
    本机回环)。
    """
    if not token_path or not data_dir or not os.path.isabs(token_path):
        return False
    real = os.path.normcase(os.path.realpath(token_path))
    base = os.path.normcase(os.path.realpath(data_dir))
    try:
        inside = os.path.commonpath([real, base]) == base
    except ValueError:  # 异盘(Windows C:/D:)等无公共祖先
        return False
    return inside and real != base  # 密钥是 data_dir 里的文件, 恰为目录本身不合法


def _warn_reject_once(key: str, message: str) -> None:
    """拒绝类告警节流单点(照 traffic_store._BAD_LINE_WARN_GAP_S 先例): 同键间隔内首条
    WARNING、其余降 DEBUG —— probe 是订阅线程未就绪态 ~3s 一轮的常驻调用, 被改写的
    指针是持续态, 不节流等于刷屏(host 闸与 token_path 闸共用同款节流)。
    """
    now = SYSTEM_CLOCK.monotonic()  # 叶子函数: 走取时单点(D8), 照 traffic_store._warn_bad_lines 先例
    last = _send_reject_warn_ts.get(key)
    if last is None or now - last >= _SEND_REJECT_WARN_GAP_S:
        _send_reject_warn_ts[key] = now
        logger.warning(message)
    else:
        logger.debug(message)


def _send_allowed(ep: ToolEndpoint) -> bool:
    """HTTP 发送前的密钥归属闸(issue 26-11-07-0527 R1#65): probe / fetch_last_spike 专用

    指针被本机其它进程改写后, token_path 可指向任意本地可读文件 —— 不设闸等于把该
    文件内容作为 Bearer 凭据发往指针里的 host(跨出本机的文件外发面)。token_path 归属
    校验失败 -> 节流 WARNING + False, 调用方按「指针缺席」处理: 不读密钥不发请求
    (host 允许面在 parse_pointer 把守 —— 那里拿的是原始字段, 无需反向拆 base_url;
    本闸只管需要路径推理的归属面)。归属锚的残余面(全字段改写不设防)见
    _token_path_confined docstring —— 外发面由回环允许面兜底。
    """
    if _token_path_confined(ep.token_path, ep.data_dir):
        return True
    _warn_reject_once(
        f"{ep.base_url}|{ep.token_path}",
        f"全局流量监视器指针 token_path 不在 data_dir 内"
        f"(token_path={ep.token_path!r}, data_dir={ep.data_dir!r}): 拒绝发送, 视为未就绪",
    )
    return False


def parse_pointer(payload: Any) -> Optional[ToolEndpoint]:
    """指针载荷 -> 端点; schema 未知或关键字段缺失 -> None(只告警, 不猜字段, D6)

    host 允许面(issue 26-11-07-0527 R1#65; 双面评审收窄为回环单点): 非 localhost/回环的
    host 视同缺关键字段 —— 指针被改写后不得把密钥发往非回环主机; 校验失败与缺字段同款
    = 视为未就绪(WARNING, 照 _warn_reject_once 节流 —— parse_pointer 随订阅线程 ~3s
    一轮, 持续改写态不节流会刷屏)。
    """
    if not isinstance(payload, dict):
        return None
    schema = payload.get("schema")
    if schema != ENDPOINT_SCHEMA:
        logger.warning(f"全局流量监视器指针 schema 非预期(读到 {schema!r}, 期望 {ENDPOINT_SCHEMA}): "
                       "不猜字段, 视为未就绪")
        return None
    host = str(payload.get("host") or "").strip()
    try:
        port = int(payload.get("port") or 0)
    except (TypeError, ValueError):
        port = 0
    token_path = str(payload.get("token_path") or "").strip()
    if not host or port <= 0 or not token_path:
        logger.warning(f"全局流量监视器指针缺关键字段(host/port/token_path): {payload}")
        return None
    if not _host_is_local(host):
        _warn_reject_once(
            f"host:{host}",
            f"全局流量监视器指针 host 不在允许面(localhost/回环): {host!r} —— 不猜字段, 视为未就绪",
        )
        return None
    try:
        pid = int(payload.get("pid") or 0)
    except (TypeError, ValueError):
        pid = 0
    return ToolEndpoint(
        base_url=f"http://{host}:{port}",
        token_path=token_path,
        data_dir=str(payload.get("data_dir") or ""),
        version=str(payload.get("version") or ""),
        pid=pid,
        autostart_registered=bool(payload.get("autostart_registered")),
        autostart_error=(str(payload["autostart_error"]) if payload.get("autostart_error") else None),
    )


def discover(path: Optional[str] = None) -> Optional[ToolEndpoint]:
    """只读指针(不探活) -> 端点或 None"""
    return parse_pointer(read_pointer(path))


def discover_cpp() -> Optional[ToolEndpoint]:
    """只读 gtm-c++ 指针(不探活) -> 端点或 None"""
    return discover(cpp_endpoint_path())


def _probe_endpoint(ep: Optional[ToolEndpoint], timeout: float) -> Optional[ToolEndpoint]:
    """探活单点: 密钥归属闸 + GET /status 200(issue 26-11-07-0527)"""
    if ep is None or not _send_allowed(ep):
        return None
    # 延迟 import: tool_client 顶层要 import 本模块(订阅编排), 顶层互引会成环
    from ...webui.tool_client import ToolUnreachable, call_tool, read_token
    token = read_token(ep.token_path)
    if not token:
        logger.debug(f"全局流量监视器密钥尚未就绪({ep.token_path}): 视为未在跑")
        return None
    try:
        code, _resp = call_tool(ep.base_url, "/status", "GET", token, None, timeout)
    except ToolUnreachable:
        return None
    return ep if code == 200 else None


def probe(timeout: float = PROBE_TIMEOUT_S) -> Optional[ToolEndpoint]:
    """读指针 + 探活(D7): 可达(200) -> 端点, 否则 None(残留指针不算就绪)"""
    return _probe_endpoint(discover(), timeout)


def probe_cpp(timeout: float = PROBE_TIMEOUT_S) -> Optional[ToolEndpoint]:
    """gtm-c++ 指针 + 探活(复用 parse_pointer/_send_allowed/call_tool 全链路)"""
    return _probe_endpoint(discover(cpp_endpoint_path()), timeout)


def fetch_last_spike(timeout: float = SPIKE_TIMEOUT_S) -> tuple[bool, Optional[dict]]:
    """只读取工具最近一轮越界记录(计划 26-11-03-1102 S7b): (可达, last_spike)

    复用既有发现/鉴权/HTTP 单点(discover / read_token / call_tool), 只发一次 `GET /status`;
    **不拉起进程、不订阅、不写任何状态**(纯读, 供流量快照把告警段带给前端)。

    失败矩阵一律 `(False, None)`(绝不抛异常 —— 调用方据此保留旧段, 主界面不受牵连):
    指针缺失 / 密钥归属闸拒绝(token_path 越界, issue 26-11-07-0527)/ 密钥缺失 / 连接失败 /
    响应非 JSON / 非 200 / 响应非对象。
    旧工具无 `last_spike` 键或载荷非对象 -> `(True, None)`(可达但无异常, 发布 None 清空段)。
    """
    ep = discover()
    if ep is None:
        logger.debug("全局流量监视器指针缺失: 取不到最近异常(保留上次快照段)")
        return False, None
    if not _send_allowed(ep):
        return False, None
    # 延迟 import(与 probe 同因): tool_client 顶层 import 本模块, 顶层互引会成环
    from ...webui.tool_client import ToolUnreachable, call_tool, read_token
    token = read_token(ep.token_path)
    if not token:
        logger.debug(f"全局流量监视器密钥尚未就绪({ep.token_path}): 取不到最近异常")
        return False, None
    try:
        code, resp = call_tool(ep.base_url, "/status", "GET", token, None, timeout)
    except ToolUnreachable as e:
        logger.debug(f"全局流量监视器不可达, 取不到最近异常: {e}")
        return False, None
    if code != 200 or not isinstance(resp, dict):
        logger.debug(f"全局流量监视器 /status 非预期(status={code}, type={type(resp).__name__}): 取不到最近异常")
        return False, None
    spike = resp.get("last_spike")
    return True, (spike if isinstance(spike, dict) else None)


def _is_cpp_provider(conf: Any) -> bool:
    """配置是否指向 gtm-c++ 来源(plan 26-12-20-2238 D4/D20)

    兼容完整 Config / 完整 traffic_source 段(订阅器与路由的现行入参) / dict 形态,
    与 `resolve_launch_target` 同口径 —— 只看 provider, 不假定入参一定是顶层 Config。
    """
    ts = getattr(conf, "traffic_source", conf)
    provider = ts.get("provider") if isinstance(ts, dict) else getattr(ts, "provider", "")
    return str(provider or "").strip() == "global_traffic_monitor_cpp"


def resolve_launch_target(conf: Any, cpp: bool = False) -> Optional[LaunchTarget]:
    """D10 拉起解析顺序 -> 目标或 None(未安装)

    1. `tool_exe` 非空且存在 -> 直接执行该可执行文件(显式覆盖 / 编译态逃生门);
    2. 否则 `tool_dir`(空 = 仓库内默认目录)里的 D19 启动器;
    3. 两者都找不到 -> None(UI 报「未安装」并引导写 tool_exe)。

    gtm-c++ 是 Windows-only(D3): 非 Windows 上该来源值合法但按未安装降级, 不拉起任何进程。
    auto-qb **不拼 uv、不认识入口名与子命令** —— 那些全部沉在工具侧启动器里(D19)。
    """
    if cpp and not is_windows():
        return None
    # 兼容三种入参形态: 完整 Config / 完整 traffic_source 段(订阅器与路由的现行入参) /
    # 旧全局流量监视器子段(存量单测与直调方)。按 cpp 取对应子块, 都不是就退回 conf 本身。
    ts = getattr(conf, "traffic_source", conf)
    sub = getattr(ts, "global_traffic_monitor_cpp" if cpp else "global_traffic_monitor", None)
    source = sub if sub is not None else conf
    exe = str(getattr(source, "tool_exe", "") or "").strip()
    if exe:
        exe = os.path.abspath(os.path.expanduser(exe))
        if os.path.isfile(exe):
            return LaunchTarget(exe, True, "tool_exe 指定的可执行文件")
    tool_dir = str(getattr(source, "tool_dir", "") or "").strip() or default_tool_dir(cpp)
    launcher = os.path.join(os.path.expanduser(tool_dir), _LAUNCHER_WINDOWS if is_windows() else _LAUNCHER_POSIX)
    if os.path.isfile(launcher):
        return LaunchTarget(launcher, False, f"工具侧启动器({os.path.basename(launcher)})")
    return None


def launch_tool(target: LaunchTarget) -> None:
    """执行拉起目标(detached, 零参数) —— 模块级可注入单点(测试替换本函数)

    D19: Windows `cmd.exe /c <启动器>` / POSIX `/bin/sh <启动器>`; `tool_exe` 直接执行。
    就绪判据是探活(D7), 不看退出码(detached 拿不到); 自启意图恒定, 故不传任何参数(D13)。

    窗口形态(26-10-17-1737 S5/D7): Windows 用 `CREATE_NO_WINDOW` 而**不是**
    `DETACHED_PROCESS` —— 后者让 console 子进程(cmd.exe / python.exe)自己去
    `AllocConsole`, 于是弹一个可见黑框; 前者给子进程一个**无窗口**的控制台, 既不闪窗,
    又不与 auto-qb 共享控制台(关掉 auto-qb 不会被连带带走)。两者互斥, 不能叠加。
    """
    if target.is_exe:
        args = [target.path]
    elif is_windows():
        args = ["cmd.exe", "/c", target.path]
    else:
        args = ["/bin/sh", target.path]
    kwargs = {
        "cwd": os.path.dirname(target.path) or None,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if is_windows():
        # CREATE_NO_WINDOW: console 子进程跑在不可见控制台上(闪窗的对症解法); 别换回
        # DETACHED_PROCESS —— 它不做窗口抑制, 反而让子进程重建可见控制台。
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(args, **kwargs)


@dataclass(frozen=True)
class ClaimTarget:
    """D4 解析出的 claim 入口: 安装内第二启动器 claim.cmd / claim.sh(零参数, 人工易主)"""

    path: str
    label: str


@dataclass(frozen=True)
class ClaimResult:
    """D5 claim 有界前台执行结果: 退出码 + 人读输出(UI 原样展示, auto-qb 不解释只转述)"""

    ok: bool
    exit_code: int
    output: str


def resolve_claim_target(conf: Any) -> Optional[ClaimTarget]:
    """D4 claim 入口解析: 安装内第二启动器 claim.cmd / claim.sh(人工易主唯一通道)

    与 resolve_launch_target 同族(D10 解析顺序): tool_exe 显式优先(编译态, claim
    启动器与 exe 同目录, 其内容退化为调同目录 exe 的 claim 子命令) -> tool_dir /
    仓库内默认目录; 都找不到 -> None(旧安装缺 claim 入口, 按钮照显, 点击时提示升级)。

    auto-qb **不拼 uv、不认识子命令** —— 「怎么重登记」全部沉在工具侧启动器里(D19 同族)。
    """
    candidates = []
    exe = str(getattr(conf, "tool_exe", "") or "").strip()
    if exe:
        exe_abs = os.path.abspath(os.path.expanduser(exe))
        if os.path.isfile(exe_abs):
            candidates.append(os.path.dirname(exe_abs))
    tool_dir = str(getattr(conf, "tool_dir", "") or "").strip()
    candidates.append(os.path.expanduser(tool_dir) if tool_dir else default_tool_dir())
    name = CLAIM_LAUNCHER_WINDOWS if is_windows() else CLAIM_LAUNCHER_POSIX
    for base in candidates:
        launcher = os.path.join(base, name)
        if os.path.isfile(launcher):
            return ClaimTarget(path=launcher, label=f"claim 启动器({name})")
    return None


def _run_foreground(args: list, *, cwd: Optional[str], timeout: float) -> subprocess.CompletedProcess:
    """有界前台执行单点(可注入, 测试替换本函数): 合并捕获 stdout/stderr, 超时即杀

    与 launch_tool 的分工: 拉起是 detached(不看退出码), claim 是**有界前台**(要拿
    退出码与人读输出) —— 同一个执行纪律(cwd/窗口形态)两种等待语义。
    """
    return subprocess.run(
        args,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        close_fds=True,
    )


def run_claim(target: ClaimTarget, *, timeout: float = CLAIM_TIMEOUT_S) -> ClaimResult:
    """D5: 有界前台执行 claim 启动器(零参数) —— 退出码 0 = 已重登记, 非 0 = 被拒绝

    Windows `cmd.exe /c <启动器>` / POSIX `/bin/sh <启动器>`(与 launch_tool 同族执行
    形态); 启动器起不来 / 超时 -> ok=False 且原因进 output —— 「没重登记成功」同样是
    要让人看见的结论, 不静默(拒绝原因由工具侧人话输出, 本层原样转述)。
    """
    args = ["cmd.exe", "/c", target.path] if is_windows() else ["/bin/sh", target.path]
    try:
        proc = _run_foreground(args, cwd=os.path.dirname(target.path) or None, timeout=timeout)
    except subprocess.TimeoutExpired:
        return ClaimResult(ok=False, exit_code=-1, output=f"重登记超时({timeout:g}s 未结束): 可重试; 若反复超时请检查安装目录")
    except OSError as e:
        return ClaimResult(ok=False, exit_code=-1, output=f"claim 启动器执行失败: {e}")
    return ClaimResult(ok=proc.returncode == 0, exit_code=proc.returncode, output=(proc.stdout or "").strip())


def deferred_note_path() -> str:
    """让位/被拒注记路径(指针目录/deferred.json); 测试按需 monkeypatch 本函数重定向"""
    return os.path.join(pointer_dir(), DEFERRED_FILE_NAME)


def read_deferred_note() -> Optional[dict]:
    """只读注记(D7): 工具侧书写/清除, auto-qb 只据此展示「为什么没有工具在跑」

    缺失/损坏/schema 未知 -> None(只告警, 不猜字段, 与指针同族纪律)。注记是可见性
    便利: 读不到不影响任何联动行为(ensure_running 的判定全在探活与工具侧)。
    """
    path = deferred_note_path()
    try:
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        logger.warning(f"读取全局流量监视器让位注记失败({path}): {e}")
        return None
    if not isinstance(payload, dict):
        logger.warning(f"让位注记格式非法(顶层非对象, {path}): 按无注记处理")
        return None
    schema = payload.get("schema")
    if schema != DEFERRED_SCHEMA:
        logger.warning(f"让位注记 schema 非预期(读到 {schema!r}, 期望 {DEFERRED_SCHEMA}, {path}): 不猜字段, 按无注记处理")
        return None
    return payload


class TrafficSourceAgent:
    """探测 -> 保障可达 -> 状态(plan §05 五态)

    状态归属: `ensure_running()` 只在**订阅线程**里被调用(单写者); `status()` 只读、可由 UI
    线程随时调用 —— 读到的可能是上一轮的事实(探活是权威判据, 过期一瞬无妨)。
    """
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._pending_until = 0.0  # 已拉起等探活的截止时刻(0 = 不在等)
        self._pending_window = 0.0  # 本次等待窗口(秒), 失败文案用
        self._retry_after = 0.0  # 拉起失败退避截止
        self._fail_reason = ""  # 最近一次拉起失败原因(空 = 无)
        self._launched_once = False  # 本进程是否拉起过(定首次引导 120s / 常态 10s)
        self._last_error = ""  # 日志节流记忆(同一原因只 WARNING 一次)

    # ---------------- 订阅线程侧 ----------------

    def ensure_running(self, conf: Any, *, enabled: bool = True) -> Optional[ToolEndpoint]:
        """保障可达: 可达 -> 端点; 不可达 -> 按 D10/D14 拉起并返回 None(下轮再探)

        探活成功即返回(含「别的实例已拉起」—— D14: 不重复拉、不通信, 直接订阅)。

        `enabled=False`(总开关关闭, S1/D1 26-10-17-1737): 直接返回 None —— 不探活不拉起。
        默认 True 保旧调用方语义; 闸门语义是「只有显式 False 才停」, 与 paths.source_enabled
        恒等判据同族(`is not False`)。
        """
        if enabled is False:  # 只有显式 False 才停(与 paths.source_enabled 的 `is not False` 同族恒等判据)
            return None
        now = self._clock()
        cpp = _is_cpp_provider(conf)
        ep = probe_cpp(PROBE_TIMEOUT_S) if cpp else probe(PROBE_TIMEOUT_S)
        if ep is not None:
            self._pending_until = 0.0
            self._clear_error()
            return ep
        if now < self._pending_until:  # 已拉起, 探活窗口内 -> 继续等
            return None
        if self._pending_until:  # 窗口耗尽仍不可达 -> 记拉起失败并退避(D14 固定 30s)
            self._pending_until = 0.0
            self._fail_reason = f"拉起后 {self._pending_window:g}s 内未探活成功"
            self._retry_after = now + RELAUNCH_BACKOFF_S
            self._note_error(f"{self._fail_reason}({RELAUNCH_BACKOFF_S:g}s 后重试)")
            return None
        if now < self._retry_after:  # 退避中
            return None
        target = resolve_launch_target(conf, cpp=True) if cpp else resolve_launch_target(conf)
        if target is None:
            self._fail_reason = "未安装: 工具目录与可执行文件都解析不到"
            self._retry_after = now + RELAUNCH_BACKOFF_S
            self._note_error(f"{self._fail_reason}(请在设置页指定 tool_exe)")
            return None
        window = STEADY_WINDOW_S if self._launched_once else FIRST_BOOT_WINDOW_S
        try:
            launch_tool(target)
        except OSError as e:
            self._fail_reason = f"拉起失败: {e}"
            self._retry_after = now + RELAUNCH_BACKOFF_S
            self._note_error(f"{self._fail_reason}({target.label}, {RELAUNCH_BACKOFF_S:g}s 后重试)")
            return None
        self._launched_once = True
        self._pending_until = now + window
        self._pending_window = window
        self._fail_reason = ""
        self._clear_error()
        logger.info(f"已拉起全局流量监视器({target.label}): 等探活(窗口 {window:g}s)")
        return None

    # ---------------- UI 侧(只读) ----------------

    def request_relaunch(self) -> None:
        """手动「立即拉起/重试」: 清失败记忆与退避, 下轮 ensure_running 立刻重新拉起

        !只能在**订阅线程**里被调用(单写者, 与 ensure_running 同) —— 设置页按钮经
        `TrafficMonitorSubscriber.request_relaunch` 置一个跨线程布尔标志, 订阅线程读到后调本方法,
        agent 内部状态(退避/失败原因/等待窗口)因此仍只在单一写线程里被改。
        """
        self._pending_until = 0.0
        self._retry_after = 0.0
        self._fail_reason = ""

    def status(self, conf: Any) -> dict:
        """状态区五态(plan §05): ready / launching / launch_failed / not_running / not_installed"""
        cpp = _is_cpp_provider(conf)
        ep = probe_cpp(PROBE_TIMEOUT_S) if cpp else probe(PROBE_TIMEOUT_S)
        now = self._clock()
        base = {
            "endpoint": ep,
            "version": ep.version if ep else "",
            "pid": ep.pid if ep else 0,
            "data_dir": ep.data_dir if ep else "",
            "autostart_registered": ep.autostart_registered if ep else False,
            "autostart_error": ep.autostart_error if ep else None,
            "error": "",
            "retry_s": 0.0,
            # 让位/被拒注记(D7): 工具侧书写, auto-qb 只读展示 —— 解释「为什么没工具在跑」
            "claim_note": read_deferred_note(),
        }
        if ep is not None:
            return {**base, "state": "ready"}
        if (resolve_launch_target(conf, cpp=True) if cpp else resolve_launch_target(conf)) is None:
            err = self._fail_reason
            if cpp and not is_windows():
                err = "gtm-c++ 仅支持 Windows x64; 当前平台按未安装降级"
            return {**base, "state": "not_installed", "error": err}
        if now < self._pending_until:
            return {**base, "state": "launching", "retry_s": self._pending_until - now}
        if self._fail_reason and now < self._retry_after:
            return {**base, "state": "launch_failed", "error": self._fail_reason, "retry_s": self._retry_after - now}
        return {**base, "state": "not_running"}

    # ---------------- 日志节流(同一原因只说明白一次) ----------------

    def _note_error(self, msg: str) -> None:
        """失败: 同一原因首次 WARNING, 之后同因降 DEBUG(工具没起是常态, 逐轮 WARNING 会刷屏)"""
        if msg != self._last_error:
            self._last_error = msg
            logger.warning(f"全局流量监视器联动: {msg}")
        else:
            logger.debug(f"全局流量监视器联动: {msg}")

    def _clear_error(self) -> None:
        """成功: 清失败记忆; 从失败中恢复时补一条 INFO(失败不静默消失)"""
        if self._last_error:
            logger.info(f"全局流量监视器联动已恢复(先前: {self._last_error})")
            self._last_error = ""
