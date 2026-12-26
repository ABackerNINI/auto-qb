"""宿主转发 S5 安装与运维: host.install / host.uninstall / 安装状态检查。

计划 26-12-17-0842 §3.1 / §4 S5:
 - 运行时固定部署到 %LOCALAPPDATA%\\commands-host\\runtime(可用 COMMANDS_HOST_INSTALL_DIR 覆盖,
   便于测试); 数据目录(sessions/ jobs/ logs/)仍在安装根下, 与运行时目录分离,
   卸载默认保留数据, 只有 --purge-data 才清理已知数据子目录。
 - host.install: 复制当前包内运行时(排除 test_*.py) -> 原子替换 runtime 目录 -> 写版本标识
   <root>/version.json -> 经 schtasks 注册登录自启、最高权限、崩溃重启的计划任务
   CommandsHostForward。
 - 提权面(评审 F1/F2): 最高权限任务执行的东西必须由提权进程自己落地 ——
     * 运行时复制与 sha256 校验在提权侧完成: 非提权侧只把源文件暂存到 .stage.<pid>.*,
       提权侧逐文件读入内存 -> 校验 sha256 -> 落盘, 校验不过就中止(不注册任务);
     * 落盘后把 runtime 目录树的所有者改成 Administrators、写保护性 DACL
       (Administrators/SYSTEM 完全控制, Users 只读+执行), 非提权进程无法再改写或改回权限,
       因此「同用户进程改写 host_daemon.py 换管理员令牌」这条路被堵住; ACL 失败即停手,
       不注册最高权限任务;
     * 任务 XML 不再由非提权侧写到用户可写目录: 提权侧在内存里生成 XML -> 建临时文件并先上
       Administrators 保护性 DACL -> 写入 -> 交给 schtasks -> 删除(消除写读之间的 TOCTOU)。
   已提权时同样的 apply 直接在本进程执行, 不再多起一次 UAC。
   残留信任边界: 提权那一次执行的 installer 本身来自当前 clone(用户可写), 这一步只能靠 UAC 弹窗时
   用户自己确认; 本次修复保证的是「用户不在场时, 最高权限任务不会再执行用户可写的代码」。
 - 提权侧写入面(F15/F16): stage 目录建出来立刻上保护性 DACL 再写第一字节, 每个文件 O_EXCL 独占创建
   (预先被硬链接/重解析点占位就直接失败, 不跟随覆盖); error_path 同样独占创建, 占位失败宁可不写。
   ACL 加固前移到 rename 之前, 同卷 rename 保留 ACL, 因此不存在「未加固 runtime 已就位而旧任务仍在」的窗口;
   加固失败即抛错, runtime/backup 都不动。
 - 卸载兜底(F18): 安装根被手工删掉时仍核查并在必要时删除计划任务(查询失败报 unknown 并提示),
   不再合成 absent 留下孤儿任务; --purge-data 在无法确认数据目录归属时明确拒绝。
 - 幂等: 运行时内容(版本 + 所有 .py 的 sha256)与任务签名均未变化时不重写文件/版本标识,
   不调用 schtasks(零 UAC); 无变更但 daemon 已停时仍尝试 schtasks /Run 拉一次(F5)。
 - 卸载事务化(参照 Windows 安装器成熟做法, 不留半卸载态):
   停 daemon -> 运行时/版本标识原子 rename 到安装根内退役名 -> 删计划任务(提交点) -> 清理退役物。
   提交点之前任一步失败都回滚 rename 并恢复任务运行态, 保持「已安装」完整状态;
   停 daemon 先走计划任务 /End, 仍不退或任务缺失时经命名管道反查服务端 PID 定点结束
   (不再因「无任务可停」直接拒卸/拒装, 旧半卸载残留可自愈);
   提权侧在真正改文件前再停一次(消除 UAC 等待窗口内任务被 RestartOnFailure 拉起的竞态);
   提交点后退役目录清理失败(文件仍被外部占用)时用 MoveFileEx(MOVEFILE_DELAY_UNTIL_REBOOT)
   登记重启后删除并显式回传残留, 规范路径已清空, 不再出现 task=absent + runtime 存在的半卸载态。
 - 守卫: 安装/卸载用安装目录文件锁串行化; 有变更需要替换运行时或重注册任务时先检查
   daemon 互斥体, 旧进程在跑则先尝试 schtasks /End 并等待退出, 仍占用则定点结束进程;
   仍停不掉才明确拒绝并保持原有运行时/数据不动(多实例由 daemon 互斥体 +
   任务 MultipleInstancesPolicy=IgnoreNew 兜底)。
 - 计划任务查询(F6): schtasks 的非 0 返回先分辨「任务不存在」与其它失败(拒绝访问/超时/参数
   错误), 后者一律报 task_query_failed, 不静默当 absent, 免得卸载留下孤儿任务、安装反复重注册。
 - 提权等待超时(F3): 超时即 TerminateProcess 结束提权子进程, 且注册后一律用 _task_state()
   复核真实结果, 版本标识只在复核通过后写 task_signature。
 - 解释器固化面(D13 / task-interpreter): 计划任务改用自带解释器 bundled_task_python(root)
   (Windows <root>/python/pythonw.exe, POSIX <root>/python/bin/python3), 写进 marker 的 task.command
   并纳入 task_signature, 不再依赖 base_prefix/PATH 或 clone venv; Windows UAC 提权子进程用
   elevated_bootstrap_python(root)(自带运行时可用时优先它, 首装回退 sys.executable 绝对路径);
   interpreter_warning 对旧任务 .venv/uv/python/uv/cache 绝对路径及当前用户可写解释器分别告警
   (二者可叠加, 互不吞), 新增 acl_verified 仅表示 Windows ACL 写保护已核验通过(POSIX 恒 False,
   install/inspect 均走只读 _bundled_acl_is_protected 判据); 用户可写告警仅提示不阻断安装
   (HighestAvailable 任务仍保留); status 展示侧对旧任务裸命令名跳过存在性判断。
 - 非 Windows: 仍可复制运行时与写版本标识, 计划任务/进程检查/ACL 加固降级跳过并在结果中标明。
 - 卸载自包含(期二 D6/D7/D8): 安装根自带 host_cli.py + host_install.py 且结构可识别时, 卸载优先
   委托「该安装目录那份代码」清理它自己的任务/运行时/数据 —— 子进程执行 runtime/host_cli.py
   uninstall --install-dir <root>, 非 0/超时/校验失败一律显式 InstallError(D10), 不静默跳过。
   只按约定根(COMMANDS_HOST_INSTALL_DIR 覆盖 > 默认根)定位, 零旧名知识、不扫描公共目录;
   安装根缺失走 F18 兜底, 脚本缺失/损坏走现有卸载流程而非静默成功。
   委托脚本必须先过版本标识 sha256 校验: marker 缺失/损坏/两项脚本摘要不一致一律不委托,
   绝不执行未验证的安装目录脚本; 委托解释器用当前进程绝对路径(避免 PATH 劫持与 pythonw.exe
   无输出), 子进程 rc=0 后仍复核 runtime/marker/计划任务的真实落地结果, 有残留即报错。
   升级编排「旧卸旧新装新」: install 前检测到约定根上有可识别且非当前的旧安装, 先委托旧代码卸载
   (保留数据), 再全新安装; 委托失败即中止安装, 同版本幂等重装不委托。委托前先过降级守卫:
   已装版本高于当前源且未 force 时直接拒绝, 杜绝「旧卸旧新装新」造成的无声降级。
   递归自防: 被委托进程 runtime/host_install.py 与入口同路径时不再委托, 直接落地卸载。
 - 残留告警: 升级替换运行时后 .runtime.old.* 备份删不掉时不再静默, 落 result 字段并打印 [WARN]。
 - 测试安全: 所有 schtasks/提权/进程探测/启动/ACL 都收敛到可打桩函数; 单元测试只使用临时目录,
   绝不实际改动本机计划任务或真实 %LOCALAPPDATA%\\commands-host。
"""
from __future__ import annotations

import base64
import binascii
import contextlib
import ctypes
import getpass
import hashlib
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import host_client
import host_daemon
import host_protocol
import host_state
from host_protocol import PROTOCOL_VERSION, RUNTIME_VERSION, SCHEDULED_TASK_NAME

IS_WINDOWS = sys.platform == "win32"

INSTALL_DIR_ENV = "COMMANDS_HOST_INSTALL_DIR"
RUNTIME_SUBDIR = "runtime"
VERSION_FILENAME = "version.json"
VERSIONS_SUBDIR = "versions"
CURRENT_FILENAME = "current"
LAUNCHER_FILENAME = "host_daemon.py"
LOCK_FILENAME = ".install.lock"
WORK_SUBDIR = "work"
STAGE_PREFIX = ".stage."
BUNDLED_PYTHON_SUBDIR = "python"
BUNDLED_PYTHON_MANIFEST_FILENAME = "python.json"
BUNDLED_PYTHON_SCHEMA = 1
BUNDLED_PYTHON_STAGE_PREFIX = ".stage.python."
BUNDLED_PYTHON_JSON_STAGE_PREFIX = ".stage.python-json."
BUNDLED_PYTHON_OLD_PREFIX = ".stage.python-old."
BUNDLED_PYTHON_OLD_JSON_PREFIX = ".stage.python-json-old."
BUNDLED_SELF_CHECK_TIMEOUT_SECONDS = 60.0
# daemon 运行所需的纯 stdlib + 同目录模块(host_daemon 顶层只声明 ctypes 签名, 无互斥体/管道副作用)
_DAEMON_RUNTIME_MODULES = (
    "host_client",
    "host_daemon",
    "host_executor",
    "host_ids",
    "host_protocol",
    "host_queue",
    "host_service",
    "host_session",
    "host_state",
)
_BUNDLED_SELF_CHECK_REQUIRED_MODULES = (
    "zlib", "ssl", "_ssl", "_ctypes", "ctypes", "subprocess", "multiprocessing",
)
# 版本 schema 单一权威: 由 host_protocol.HostVersion 契约派生, 不再独立硬编码(取值语义仍 =1)
MANIFEST_SCHEMA = host_protocol.HOST_VERSION.manifest_schema
PAYLOAD_SCHEMA = host_protocol.HOST_VERSION.payload_schema
ELEVATED_APPLY_FLAG = "--elevated-apply"
DATA_SUBDIRS = ("sessions", "jobs", "logs")
TASK_XML_TMP_PREFIX = "commands-host-task-"
REQUIRED_SOURCE_FILES = frozenset({"host_daemon.py", "host_service.py", "host_protocol.py"})
TASK_NAME = SCHEDULED_TASK_NAME
# runtime 树: Administrators/SYSTEM 完全控制, Users 只读+执行, 保护性 DACL(禁继承)
_RUNTIME_ACL_SDDL = "O:BAG:SYD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;GRGX;;;BU)"
# 任务 XML 临时文件: 仅 Administrators/SYSTEM 可访问
_TASK_XML_ACL_SDDL = "O:BAG:SYD:P(A;;FA;;;SY)(A;;FA;;;BA)"
# work/ 与数据子目录专用 DACL 模板: 属主 BA, D:P 禁继承, SY/BA=FA, 当前用户 SID=M(仅子树内部可读写)
# SDDL 权限段不支持 icacls 缩写 M, 必须用具体掩码 0x1301bf(标准 Modify: SYNCHRONIZE|DELETE|读写执行等, 不含 WRITE_DAC/WRITE_OWNER)
_WORK_ACL_SDDL_TEMPLATE = "O:BAG:SYD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1301bf;;;{sid})"
# 卸载提权侧回收受保护子树 DACL 为可删状态(BA/SY FA 含 DELETE/FILE_DELETE_CHILD)
_DELETABLE_ACL_SDDL = "O:BAG:SYD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)"
_SID_RE = re.compile(r"^S-\d+-\d+(?:-\d+)+$")
# 非提权写实测降级边界标记(写实测不可用 -> 回读等价判据, 不伪造写实测通过)
_ACL_WRITE_PROBE_DEGRADED = "medium_il_token_unavailable_readback_equivalent"

INSTALL_LOCK_TIMEOUT_SECONDS = 30.0
STOP_WAIT_SECONDS = 10.0
STOP_POLL_SECONDS = 0.2
# 健康提交点(D7/D10): 管道握手回读版本一致 + 有界健康窗口内无崩溃重启; 保守默认、可按环境覆写。
HEALTH_WINDOW_SECONDS = 6.0          # 窗口时长: 同一 daemon 实例持续无崩溃重启
HEALTH_WINDOW_MAX_SECONDS = 30.0     # 环境变量覆写上界(F7/F23); F30: 须保证最坏健康预算 < 提权超时
HEALTH_POLL_SECONDS = 0.25           # 握手轮询间隔
HEALTH_START_TIMEOUT_SECONDS = 20.0  # 首次握手成功上界(超时即判健康失败, 与稳定窗口分开计时 F6)
HEALTH_WINDOW_MARGIN_SECONDS = 4.0   # 稳定窗口后的总余量, 计入最坏健康预算(F30)
HEALTH_WINDOW_ENV = "COMMANDS_HOST_HEALTH_WINDOW_SECONDS"
_HEALTH_PROBE_SESSION_ID_PREFIX = "host-install-health-probe-"
# 版本保留(D4): 当前 + 前 1 版
VERSION_KEEP_COUNT = 2
SCHTASKS_TIMEOUT_SECONDS = 30.0
ELEVATE_TIMEOUT_SECONDS = 120.0
# F30: _await_health 最坏耗时 = start_timeout + window + margin; 必须严格小于提权超时,
# 否则提权子进程会在健康窗口结束前被 TerminateProcess 杀掉, 留下 current 已切但旧 daemon 未重启的半事务态。
def _health_worst_case(window: float) -> float:
    return max(window + HEALTH_WINDOW_MARGIN_SECONDS, HEALTH_START_TIMEOUT_SECONDS) + window + HEALTH_WINDOW_MARGIN_SECONDS


HEALTH_WORST_CASE_MAX_SECONDS = _health_worst_case(HEALTH_WINDOW_MAX_SECONDS)
if HEALTH_WORST_CASE_MAX_SECONDS >= ELEVATE_TIMEOUT_SECONDS:
    raise RuntimeError(
        f"健康窗口最坏预算 {HEALTH_WORST_CASE_MAX_SECONDS:.1f}s 必须小于提权超时 {ELEVATE_TIMEOUT_SECONDS:.1f}s"
    )
MAX_PAYLOAD_CHARS = 24000

_VERSION_RE = re.compile(r"^([0-9]+)\.([0-9]+)\.([0-9]+)$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
# 版本目录名 <ver>-<digest8>: digest8 = source_digest 前 8 位(D4/D9); 严格 ASCII 数字(F3)
_VERSION_DIR_RE = re.compile(r"^([0-9]+\.[0-9]+\.[0-9]+)-([0-9a-f]{8})$")
_TASK_NOT_FOUND_MARKERS = (
    "cannot find",
    "does not exist",
    "no such task",
    "找不到",
    "不存在",
)
# 易变解释器路径(F3): 落在 .venv / uv 管理目录的解释器会在 venv 重建或 uv 升级/清理后失效,
# 令计划任务静默失败 —— 这几处标记对所有任务(新任务固化 base_prefix 也可能落在 uv 下)都告警。
_UNSTABLE_INTERPRETER_MARKERS = (
    os.sep + ".venv" + os.sep,
    "/.venv/",
    os.sep + "uv" + os.sep + "python" + os.sep,
    "/uv/python/",
    os.sep + "uv" + os.sep + "cache" + os.sep,
    "/uv/cache/",
)
# 当前用户可写根(F1): 只做路径包含判断, 不扫描/枚举目录内容。解释器落在这些根下时,
# 以 <RunLevel>HighestAvailable</RunLevel> 运行的计划任务可被同用户非提权进程替换解释器而提权。
_USER_WRITABLE_ENV = ("LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOME")
_ERROR_CANCELLED = 1223
_WAIT_TIMEOUT = 0x00000102
_WAIT_OBJECT_0 = 0x00000000
_MOVEFILE_DELAY_UNTIL_REBOOT = 0x00000004
_PROCESS_TERMINATE = 0x0001
_PROCESS_SYNCHRONIZE = 0x00100000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_RENAME_BUSY_WINERRORS = frozenset({5, 32, 33})  # ACCESS_DENIED / SHARING_VIOLATION / LOCK_VIOLATION

# 固定薄启动器(D2/D6): 版本无关, 落在 <root>/runtime/host_daemon.py(任务 XML 现有 script 路径不变)。
# 源码固化于此, 其 sha256 即固定完整性校验项; 原子部署, install/status 复核, 被改写即 corrupt_install。
LAUNCHER_SOURCE = r'''"""宿主转发固定薄启动器: 读安装根 current 指针后 os.execv 到活动版本 host_daemon.py。

版本无关, 仅用标准库, 不依赖安装根内任何其它模块(完整性由 host_install 守护)。
execv 前复核目标版本目录 version.json 的 schema/protocol_version/source_digest/文件清单自洽(F2/F14)。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

_VERSION_DIR_RE = re.compile(r"^([0-9]+\.[0-9]+\.[0-9]+)-([0-9a-f]{8})$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_CURRENT_FILENAME = "current"
_VERSIONS_SUBDIR = "versions"
_VERSION_FILENAME = "version.json"
# 与 host_protocol.HOST_VERSION.manifest_schema 对齐(版本无关, 仅用标准库)
_MANIFEST_SCHEMA = 1


def _read_current(root: Path) -> str:
    path = root / _CURRENT_FILENAME
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"读取活动版本指针失败 {path}: {exc}") from exc
    if raw.endswith("\n"):
        raw = raw[:-1]
    if "\n" in raw or "\r" in raw or _VERSION_DIR_RE.fullmatch(raw) is None:
        raise RuntimeError(f"活动版本指针格式非法 {path}: {raw!r}")
    return raw


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_version_dir(vdir: Path, name: str) -> None:
    """复核目标版本目录 version.json 的 source_digest 与 .py 文件清单自洽(F2)。"""
    ver, digest8 = _VERSION_DIR_RE.fullmatch(name).groups()
    if vdir.is_symlink() or getattr(vdir, "is_junction", lambda: False)() or not vdir.is_dir():
        raise RuntimeError(f"活动版本目录不存在或为链接: {vdir}")
    marker_file = vdir / _VERSION_FILENAME
    if marker_file.is_symlink() or getattr(marker_file, "is_junction", lambda: False)() or not marker_file.is_file():
        raise RuntimeError(f"活动版本标识缺失或为链接: {marker_file}")
    try:
        marker = json.loads(marker_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise RuntimeError(f"活动版本标识损坏 {marker_file}: {exc}") from exc
    if not isinstance(marker, dict):
        raise RuntimeError("活动版本标识顶层必须是对象")
    schema = marker.get("schema")
    if isinstance(schema, bool) or not isinstance(schema, int) or schema != _MANIFEST_SCHEMA:
        raise RuntimeError("活动版本标识 schema 非法")
    protocol = marker.get("protocol_version")
    if isinstance(protocol, bool) or not isinstance(protocol, int) or protocol < 1:
        raise RuntimeError("活动版本标识 protocol_version 非法")
    source_digest = marker.get("source_digest")
    files = marker.get("files")
    if not isinstance(source_digest, str) or _SHA256_RE.fullmatch(source_digest) is None:
        raise RuntimeError("活动版本标识 source_digest 非法")
    if marker.get("runtime_version") != ver or source_digest[:8] != digest8:
        raise RuntimeError(f"活动版本目录名与版本标识不一致: {name}")
    if not isinstance(files, dict) or not files:
        raise RuntimeError("活动版本标识 files 非法")
    for fname, meta in files.items():
        if not isinstance(fname, str) or not fname or "/" in fname or "\\" in fname or fname in (".", ".."):
            raise RuntimeError("活动版本标识文件名非法")
        if (not isinstance(meta, dict) or not isinstance(meta.get("sha256"), str)
                or _SHA256_RE.fullmatch(meta["sha256"]) is None
                or isinstance(meta.get("size"), bool) or not isinstance(meta.get("size"), int)
                or meta["size"] < 0):
            raise RuntimeError("活动版本标识文件项非法")
    canonical = json.dumps(files, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if hashlib.sha256(canonical.encode("utf-8")).hexdigest() != source_digest:
        raise RuntimeError("活动版本标识 source_digest 与 files 清单不一致")
    installed = {}
    for entry in sorted(vdir.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_symlink() or getattr(entry, "is_junction", lambda: False)():
            raise RuntimeError(f"活动版本文件为链接: {entry}")
        if entry.is_file() and entry.suffix == ".py" and not entry.name.startswith("test_"):
            installed[entry.name] = {"sha256": _sha256_file(entry), "size": entry.stat().st_size}
    if installed != files:
        raise RuntimeError(f"活动版本文件与版本标识不一致(可能被改写): {vdir}")


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parent.parent
    try:
        name = _read_current(root)
        vdir = root / _VERSIONS_SUBDIR / name
        _verify_version_dir(vdir, name)
        target = vdir / "host_daemon.py"
        if target.is_symlink() or not target.is_file():
            raise RuntimeError(f"活动版本守护脚本缺失: {target}")
    except (OSError, RuntimeError) as exc:
        print(f"[STOP] corrupt_install: {exc}", file=sys.stderr)
        return 2
    args = [sys.executable, str(target), *(sys.argv[1:] if argv is None else argv)]
    os.execv(sys.executable, args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
LAUNCHER_SHA256 = hashlib.sha256(LAUNCHER_SOURCE.encode("utf-8")).hexdigest()


class InstallError(RuntimeError):
    """安装/卸载/状态检查失败; code 为机器可读短码。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------ 路径与版本


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _abspath(path) -> Path:
    return Path(os.path.abspath(os.path.expanduser(os.fspath(path))))


def default_install_dir(environ=None) -> Path:
    """安装根: COMMANDS_HOST_INSTALL_DIR 覆盖 > Windows %LOCALAPPDATA%\\commands-host / POSIX ~/.local/share/commands-host。"""
    env = os.environ if environ is None else environ
    override = str(env.get(INSTALL_DIR_ENV, "") or "").strip()
    if override:
        return _abspath(override)
    if IS_WINDOWS:
        local = str(env.get("LOCALAPPDATA", "") or "").strip()
        if local:
            return _abspath(Path(local) / "commands-host")
        return _abspath(Path.home() / "AppData" / "Local" / "commands-host")
    xdg = str(env.get("XDG_DATA_HOME", "") or "").strip()
    base = _abspath(xdg) if xdg else _abspath(Path.home() / ".local" / "share")
    return base / "commands-host"


def _resolve_root(install_root, environ) -> Path:
    if install_root is not None and str(install_root).strip():
        return _abspath(str(install_root).strip())
    return default_install_dir(environ)


def effective_data_dir(install_root, environ=None) -> Path:
    """安装/任务使用的数据目录: COMMANDS_HOST_DATA_DIR 覆盖 > 安装根(与默认 %LOCALAPPDATA%\\commands-host 一致)。"""
    env = os.environ if environ is None else environ
    override = str(env.get(host_state.DATA_DIR_ENV, "") or "").strip()
    if override:
        return _abspath(override)
    return _abspath(install_root)


def work_dir(install_root) -> Path:
    """非提权侧专用可写工作区(<root>/work): 承接锁/暂存/错误与告警文件; 两平台统一单点。"""
    return Path(install_root) / WORK_SUBDIR


def install_lock_path(install_root) -> Path:
    """安装锁唯一路径(<root>/work/.install.lock), 不再在 <root> 根直接建锁(§03 C1)。"""
    return work_dir(install_root) / LOCK_FILENAME


def runtime_dir(install_root) -> Path:
    return Path(install_root) / RUNTIME_SUBDIR


def bundled_python_dir(install_root) -> Path:
    return Path(install_root) / BUNDLED_PYTHON_SUBDIR


def bundled_python_manifest_path(install_root) -> Path:
    return Path(install_root) / BUNDLED_PYTHON_MANIFEST_FILENAME


def bundled_task_python(install_root) -> str:
    """自带解释器路径: Windows <root>/python/pythonw.exe, POSIX <root>/python/bin/python3(§03 B1)。"""
    if IS_WINDOWS:
        return str(bundled_python_dir(install_root) / "pythonw.exe")
    return str(bundled_python_dir(install_root) / "bin" / "python3")


def version_path(install_root) -> Path:
    return Path(install_root) / VERSION_FILENAME


def versions_dir(install_root) -> Path:
    return Path(install_root) / VERSIONS_SUBDIR


def current_path(install_root) -> Path:
    return Path(install_root) / CURRENT_FILENAME


def launcher_path(install_root) -> Path:
    return runtime_dir(install_root) / LAUNCHER_FILENAME


def version_dir(install_root, name: str) -> Path:
    return versions_dir(install_root) / name


def version_dir_name(runtime_version, source_digest) -> str:
    """版本目录名 <ver>-<digest8>; digest8 = source_digest 前 8 位(D4/D9/F3)。"""
    if (not isinstance(runtime_version, str)
            or re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", runtime_version) is None):
        raise InstallError("corrupt_install", f"runtime_version 非法: {runtime_version!r}")
    if not isinstance(source_digest, str) or _SHA256_RE.fullmatch(source_digest) is None:
        raise InstallError("corrupt_install", f"source_digest 非法: {source_digest!r}")
    return _check_version_dir_name(f"{runtime_version}-{source_digest[:8]}")


def _version_tuple(text) -> tuple[int, int, int]:
    if not isinstance(text, str) or _VERSION_RE.match(text.strip()) is None:
        raise InstallError("corrupt_install", f"版本号非法: {text!r}")
    raw = text.strip().split(".")
    return int(raw[0]), int(raw[1]), int(raw[2])


# ------------------------------------------------------------------ 运行时清单与版本标识


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_digest(files: dict) -> str:
    canonical = json.dumps(files, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _python_files_in(directory: Path) -> list[Path]:
    try:
        entries = list(directory.iterdir())
    except OSError as exc:
        raise InstallError("read_failed", f"读取目录失败 {directory}: {exc}") from exc
    out = []
    for path in entries:
        if path.suffix == ".py" and not path.name.startswith("test_") and path.is_symlink():
            raise InstallError("corrupt_install", f"运行时文件为符号链接: {path}")
        if path.is_file() and path.suffix == ".py" and not path.name.startswith("test_"):
            out.append(path)
    out.sort(key=lambda p: p.name.lower())
    return out


def _file_manifest(directory: Path) -> dict:
    files: dict = {}
    for path in _python_files_in(directory):
        files[path.name] = {"sha256": _sha256_file(path), "size": path.stat().st_size}
    return files


def build_source_manifest(source_dir=None) -> dict:
    """当前可部署运行时的版本与文件清单(仅包内正式 .py, 排除 test_*.py 与 __pycache__)。"""
    scripts = _abspath(source_dir) if source_dir is not None else Path(__file__).resolve().parent
    if not scripts.is_dir():
        raise InstallError("source_missing", f"运行时源目录不存在: {scripts}")
    files = _file_manifest(scripts)
    missing = sorted(REQUIRED_SOURCE_FILES - set(files))
    if missing:
        raise InstallError("source_incomplete", "运行时源缺少必要模块: " + ", ".join(missing))
    return {
        "schema": MANIFEST_SCHEMA,
        "runtime_version": RUNTIME_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "files": files,
        "digest": _manifest_digest(files),
        "source_dir": str(scripts),
    }


def _validate_marker_files(files) -> dict:
    if not isinstance(files, dict):
        raise InstallError("corrupt_install", "版本标识 files 必须是对象")
    normalized: dict = {}
    for name, meta in files.items():
        if not isinstance(name, str) or not name or "/" in name or "\\" in name or name in (".", ".."):
            raise InstallError("corrupt_install", f"版本标识文件名非法: {name!r}")
        if not isinstance(meta, dict):
            raise InstallError("corrupt_install", f"版本标识文件项非法: {name}")
        sha = meta.get("sha256")
        size = meta.get("size")
        if not isinstance(sha, str) or _SHA256_RE.match(sha) is None:
            raise InstallError("corrupt_install", f"版本标识 sha256 非法: {name}")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise InstallError("corrupt_install", f"版本标识 size 非法: {name}")
        normalized[name] = {"sha256": sha, "size": size}
    return normalized


def _parse_version_marker(path: Path) -> dict | None:
    """读并校验指定路径的 version.json; 不存在返回 None; 损坏/不支持版本抛 InstallError。"""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError as exc:
        raise InstallError("corrupt_install", f"版本标识不是合法 UTF-8: {path}: {exc}") from exc
    except OSError as exc:
        raise InstallError("read_failed", f"读取版本标识失败 {path}: {exc}") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise InstallError("corrupt_install", f"版本标识不是合法 JSON: {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise InstallError("corrupt_install", f"版本标识顶层必须是对象: {path}")
    schema = data.get("schema")
    if isinstance(schema, bool) or not isinstance(schema, int):
        raise InstallError("corrupt_install", f"版本标识 schema 非法: {schema!r}")
    if schema != MANIFEST_SCHEMA:
        if schema > MANIFEST_SCHEMA:
            raise InstallError(
                "unsupported_install_version",
                f"版本标识 schema={schema} 高于当前支持的 {MANIFEST_SCHEMA}; 请升级宿主转发包",
            )
        raise InstallError("unsupported_install_version", f"版本标识 schema={schema} 不受支持")
    _version_tuple(data.get("runtime_version"))
    protocol = data.get("protocol_version")
    if isinstance(protocol, bool) or not isinstance(protocol, int) or protocol < 1:
        raise InstallError("corrupt_install", f"版本标识 protocol_version 非法: {protocol!r}")
    data["files"] = _validate_marker_files(data.get("files"))
    # source_digest 读取即校验: 对当前 runtime 文件清单(marker 内 files)重算 digest 并与记录值比对,
    # 不一致/missing 一律 fail-fast 拒绝, 堵住「只写不校验」导致的 marker 篡改缺口。
    source_digest = data.get("source_digest")
    if not isinstance(source_digest, str) or _SHA256_RE.match(source_digest) is None:
        raise InstallError("corrupt_install", f"版本标识 source_digest 非法: {source_digest!r}")
    if source_digest != _manifest_digest(data["files"]):
        raise InstallError("corrupt_install", "版本标识 source_digest 与 files 清单不一致(marker 可能被篡改)")
    task_signature = data.get("task_signature", "")
    if not isinstance(task_signature, str):
        raise InstallError("corrupt_install", "版本标识 task_signature 非法")
    data["task_signature"] = task_signature
    task = data.get("task", {})
    if not isinstance(task, dict):
        raise InstallError("corrupt_install", "版本标识 task 非法")
    data["task"] = task
    data_dir = data.get("data_dir", "")
    if not isinstance(data_dir, str):
        raise InstallError("corrupt_install", "版本标识 data_dir 非法")
    return data


def read_version_marker(install_root) -> dict | None:
    """读旧扁平布局 <root>/version.json; 不存在返回 None; 损坏/不支持版本抛 InstallError。"""
    return _parse_version_marker(version_path(install_root))


_TASK_MARKER_FIELDS = ("name", "user", "command", "arguments", "script", "data_dir", "working_dir")


def _marker_task_fields(task: dict) -> dict:
    """版本标识里 task 字段的唯一规范化形态, 避免各写入点漏键或夹带派生字段。"""
    if not isinstance(task, dict):
        raise InstallError("bad_payload", "版本标识任务定义非法")
    return {key: task.get(key, "") for key in _TASK_MARKER_FIELDS}


def _write_marker(root: Path, source_manifest: dict, spec: dict, *, now: str, installed_at: str,
                  data_dir: Path, task_signature: str) -> None:
    payload = {
        "schema": MANIFEST_SCHEMA,
        "runtime_version": RUNTIME_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "source_digest": source_manifest["digest"],
        "files": source_manifest["files"],
        "runtime_dir": RUNTIME_SUBDIR,
        "installed_at": installed_at,
        "updated_at": now,
        "task": _marker_task_fields(spec),
        "task_signature": task_signature,
        "data_dir": str(data_dir),
    }
    try:
        host_state.atomic_write_json(version_path(root), payload)
    except Exception as exc:  # noqa: BLE001
        raise InstallError("marker_write_failed", f"写入版本标识失败 {version_path(root)}: {exc}") from exc


# ------------------------------------------------------------------ 版本目录 + 指针 resolver(D2/D5/D6/D8/D9)


def _check_version_dir_name(name) -> str:
    if not isinstance(name, str) or _VERSION_DIR_RE.fullmatch(name) is None:
        raise InstallError("corrupt_install", f"活动版本目录名格式非法: {name!r}")
    return name


def read_current(install_root) -> str:
    """读 <root>/current 单行 UTF-8 指针(仅版本目录名, 不存第二份 digest)。

    缺失/非法 UTF-8/格式非法一律 InstallError("corrupt_install")。
    """
    path = current_path(install_root)
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise InstallError("corrupt_install", f"读取活动版本指针失败 {path}: {exc}") from exc
    if raw.endswith("\n"):
        raw = raw[:-1]
    if "\n" in raw or "\r" in raw or _VERSION_DIR_RE.fullmatch(raw) is None:
        raise InstallError("corrupt_install", f"活动版本指针格式非法 {path}: {raw!r}")
    return raw


def write_current(install_root, name: str) -> None:
    """原子写 <root>/current 单行 UTF-8 指针(替换前对临时文件加固 ACL, 无 TOCTOU)。"""
    _check_version_dir_name(name)
    path = current_path(install_root)
    try:
        host_state.atomic_write_bytes(
            path, (name + "\n").encode("utf-8"),
            before_replace=lambda tmp: _apply_protected_acl(tmp, _RUNTIME_ACL_SDDL),
        )
    except Exception as exc:  # noqa: BLE001
        raise InstallError("corrupt_install", f"写入活动版本指针失败 {path}: {exc}") from exc


def _verify_version_dir_self(target: Path, name: str) -> dict:
    """校验单个版本目录自洽: 目录名格式/非链接/marker 完整/digest8 与 runtime_version 对齐/文件清单一致。"""
    _check_version_dir_name(name)
    ver, digest8 = _VERSION_DIR_RE.fullmatch(name).groups()
    if target.is_symlink() or getattr(target, "is_junction", lambda: False)() or not target.is_dir():
        raise InstallError("corrupt_install", f"版本目录不存在或为链接: {target}")
    marker_file = target / VERSION_FILENAME
    if marker_file.is_symlink():
        raise InstallError("corrupt_install", f"活动版本标识为符号链接: {marker_file}")
    try:
        marker = _parse_version_marker(marker_file)
    except InstallError as exc:
        raise InstallError("corrupt_install", f"活动版本标识损坏 {marker_file}: {exc}") from exc
    if marker is None:
        raise InstallError("corrupt_install", f"活动版本目录缺少版本标识: {marker_file}")
    if marker["source_digest"][:8] != digest8 or marker["runtime_version"] != ver:
        raise InstallError("corrupt_install", f"活动版本目录名与版本标识不一致: {name}")
    try:
        installed_files = _file_manifest(target)
    except InstallError as exc:
        raise InstallError("corrupt_install", f"活动版本文件清单读取失败 {target}: {exc}") from exc
    if installed_files != marker["files"]:
        raise InstallError("corrupt_install", f"活动版本文件与版本标识不一致(可能被改写): {target}")
    return marker


def resolve_active_version(install_root) -> dict:
    """统一 resolver: 读 current -> 校验目录名 -> 定位 versions/<name> -> 读其内 version.json 并校验 source_digest 自洽。

    返回 {"name": 版本目录名, "version_dir": 版本目录 Path, "marker": 版本标识 dict};
    缺失/格式非法/目录或 marker 或 .py 为链接/marker 损坏或篡改一律 InstallError("corrupt_install")。
    """
    name = read_current(install_root)
    target = version_dir(install_root, name)
    marker = _verify_version_dir_self(target, name)
    return {"name": name, "version_dir": target, "marker": marker}


def read_active_version_marker(install_root) -> dict:
    """新布局下读活动版本 marker 的唯一入口(统一走 resolver)。"""
    return resolve_active_version(install_root)["marker"]


def _same_fs_path(left, right) -> bool:
    return os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(left)))) == \
        os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(right))))


def _validated_user_sid(user_sid=None) -> str:
    """优先用调用方传入的非提权用户 SID(跨 UAC 管理员令牌防错认当前用户); 缺失时读当前令牌 SID。"""
    sid = str(user_sid or "").strip()
    if not sid:
        try:
            sid = str(_current_user_sid_string() or "").strip()
        except OSError as exc:
            raise InstallError("acl_failed", f"读取当前用户 SID 失败: {exc}") from exc
    if _SID_RE.fullmatch(sid) is None:
        raise InstallError("acl_failed", f"用户 SID 格式非法: {sid!r}")
    return sid


def _set_handle_security_info(handle, sddl: str) -> None:
    """对固定目录句柄经 SetSecurityInfo 写 owner(O:BA)+保护 DACL, 不走跟随重解析点的路径 API。"""
    from ctypes import wintypes

    api = _windows_security_api()
    if api is None:
        return
    _advapi32, _wt, convert, get_owner, get_dacl, _set_named, local_free = api
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    set_security = advapi32.SetSecurityInfo
    set_security.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.DWORD,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
    ]
    set_security.restype = wintypes.DWORD
    p_sd = ctypes.c_void_p()
    if not convert(sddl, 1, ctypes.byref(p_sd), None):
        raise InstallError("acl_failed", f"构造安全描述符失败: WinError {ctypes.get_last_error()}")
    try:
        owner = ctypes.c_void_p()
        owner_defaulted = wintypes.BOOL()
        if not get_owner(p_sd, ctypes.byref(owner), ctypes.byref(owner_defaulted)):
            raise InstallError("acl_failed", f"读取安全描述符 owner 失败: WinError {ctypes.get_last_error()}")
        present = wintypes.BOOL()
        dacl = ctypes.c_void_p()
        dacl_defaulted = wintypes.BOOL()
        if not get_dacl(p_sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(dacl_defaulted)) or not present.value:
            raise InstallError("acl_failed", f"安全描述符缺少 DACL: WinError {ctypes.get_last_error()}")
        # OWNER_SECURITY_INFORMATION(0x1) | DACL_SECURITY_INFORMATION(0x4) | PROTECTED_DACL_SECURITY_INFORMATION(0x80000000)
        rc = set_security(handle, 1, 0x80000005, owner, None, dacl, None)
        if rc != 0:
            raise InstallError("acl_failed", f"句柄 SetSecurityInfo 写保护 ACL 失败: WinError {rc}")
    finally:
        local_free(p_sd)


def _apply_work_dir_acl_pinned(root: Path, target: Path, sddl: str, root_identity: tuple) -> None:
    """钉住目标目录句柄并授 _WORK_ACL_SDDL(句柄 SetSecurityInfo), 杜绝换链接 TOCTOU(F2)。

    以 FILE_FLAG_OPEN_REPARSE_POINT 开句柄且不共享 FILE_SHARE_DELETE(阻止窗口内改名/删除目标节点),
    用 GetFileInformationByHandle 拒重解析点、GetFinalPathNameByHandleW 核对在固定 root 物理路径内,
    并在写 ACL 前复核路径当前仍解析到同一文件身份(volume+file index), 最后用 try/finally 关句柄。
    """
    from ctypes import wintypes

    if not IS_WINDOWS:
        return
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k32.GetFileInformationByHandle.restype = wintypes.BOOL
    k32.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    k32.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    class _ByHandleInfo(ctypes.Structure):
        _fields_ = [
            ("dwFileAttributes", wintypes.DWORD),
            ("ftCreationTime", wintypes.FILETIME),
            ("ftLastAccessTime", wintypes.FILETIME),
            ("ftLastWriteTime", wintypes.FILETIME),
            ("dwVolumeSerialNumber", wintypes.DWORD),
            ("nFileSizeHigh", wintypes.DWORD),
            ("nFileSizeLow", wintypes.DWORD),
            ("nNumberOfLinks", wintypes.DWORD),
            ("nFileIndexHigh", wintypes.DWORD),
            ("nFileIndexLow", wintypes.DWORD),
        ]

    # FILE_READ_ATTRIBUTES(0x80) | READ_CONTROL(0x20000) | WRITE_DAC(0x40000) | WRITE_OWNER(0x80000)
    access = 0x00000080 | 0x00020000 | 0x00040000 | 0x00080000
    share = 0x00000001 | 0x00000002  # 不含 FILE_SHARE_DELETE(0x4)
    flags = 0x02000000 | 0x00200000  # FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT
    handle = k32.CreateFileW(os.fspath(target), access, share, None, 3, flags, None)
    invalid_handle = wintypes.HANDLE(-1).value
    if handle in (None, 0, invalid_handle):
        raise InstallError("unsafe_path", f"无法以句柄固定工作目录 {target}: WinError {ctypes.get_last_error()}")
    try:
        info = _ByHandleInfo()
        if not k32.GetFileInformationByHandle(handle, ctypes.byref(info)):
            raise InstallError("unsafe_path", f"GetFileInformationByHandle 失败 {target}: WinError {ctypes.get_last_error()}")
        if info.dwFileAttributes & 0x0400:  # FILE_ATTRIBUTE_REPARSE_POINT
            raise InstallError("unsafe_path", f"目录句柄指向重解析点/联接, 拒绝写 ACL: {target}")
        buf = ctypes.create_unicode_buffer(32768)
        size = k32.GetFinalPathNameByHandleW(handle, buf, len(buf), 0)
        if size == 0 or size >= len(buf):
            raise InstallError("unsafe_path", f"GetFinalPathNameByHandleW 失败 {target}: WinError {ctypes.get_last_error()}")
        physical = buf.value
        if physical.startswith("\\\\?\\"):
            physical = physical[4:]
        physical_norm = os.path.normcase(os.path.normpath(physical))
        root_final = root_identity[3]
        if physical_norm == root_final or not physical_norm.startswith(root_final + os.sep):
            raise InstallError("unsafe_path", f"工作目录物理路径越出固定 root: {physical_norm}")
        # 写前即刻复核路径仍解析到同一物理目录对象, 防止路径层换目录
        path_identity = _win_open_dir_identity(target)
        if (path_identity[0], path_identity[1], path_identity[2]) != (
            int(info.dwVolumeSerialNumber), int(info.nFileIndexHigh), int(info.nFileIndexLow)
        ) or path_identity[3] != physical_norm:
            raise InstallError("unsafe_path", f"工作目录路径身份与固定句柄不一致, 拒绝写 ACL: {target}")
        _set_handle_security_info(handle, sddl)
    finally:
        k32.CloseHandle(handle)


def _harden_work_dirs_acl(install_root, data_dir=None, user_sid=None) -> None:
    """给 work/ 与(仅当 data_dir == install_root 时)sessions/jobs/logs 建目录并授 _WORK_ACL_SDDL(属主 BA + 用户 Modify)。

    不递归改 work/ 与数据子目录内既有文件 DACL(用户须保留对其数据文件的写权限);
    外部 data_dir 一律不动; POSIX 只建 work/ 普通目录, 跳过一切 ACL 写入。
    Windows 先固定非重解析点 root 身份, 目标目录经句柄钉住后再写 ACL(F2)。
    """
    root = Path(install_root)
    wdir = work_dir(root)
    if _is_link_or_junction(root):
        raise InstallError("unsafe_path", f"安装根目录为符号链接或联接: {root}")
    targets = [wdir]
    if data_dir is not None and _same_fs_path(data_dir, root):
        for name in DATA_SUBDIRS:
            sub = root / name
            if _is_link_or_junction(sub):
                raise InstallError("unsafe_path", f"数据子目录为符号链接或联接: {sub}")
            targets.append(sub)
    if _is_link_or_junction(wdir):
        raise InstallError("unsafe_path", f"工作目录为符号链接或联接: {wdir}")
    if not IS_WINDOWS:
        wdir.mkdir(parents=True, exist_ok=True)
        return
    sid = _validated_user_sid(user_sid)
    sddl = _WORK_ACL_SDDL_TEMPLATE.format(sid=sid)
    # F26/F32 同源: 先完成 Win32 模块加载, 再钉住 root 身份, 消除首次 ACL 写与 pinning 之间的加载窗口
    _windows_security_api()
    root_identity = _win_open_dir_identity(root)
    expected_root = os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(root))))
    if root_identity[3] != expected_root:
        raise InstallError("unsafe_path", f"安装根 FinalPath 与预期不符(疑似重解析点): {root_identity[3]} != {expected_root}")
    for target in targets:
        target.mkdir(parents=True, exist_ok=True)
        _apply_work_dir_acl_pinned(root, target, sddl, root_identity)


def harden_layout_acl(install_root, *, data_dir=None, user_sid=None, include_root: bool = True) -> None:
    """布局级 ACL 固化(计划 §03 权限矩阵 / 主线 C2)。

    - include_root=False: 仅 current 与 versions 树旧行为, 供 deploy_launcher 在提权事务 a 步调用,
      避免在 b 步之前提前固化 <root> 根节点导致非提权 work/ 不可用。
    - include_root=True: Windows 先固化 work/ 与(仅 data_dir == <root> 时)数据子目录 _WORK_ACL_SDDL,
      再固化 python/、python.json、runtime/、versions/、current 保护 DACL, 最后固化 <root> _RUNTIME_ACL_SDDL
      (O:BA, D:P, 无当前用户属主隐式 WRITE_DAC)。POSIX 跳过全部 ACL 写入, 仅建普通 work/。
    """
    cur = current_path(install_root)
    if _is_link_or_junction(cur):
        raise InstallError("corrupt_install", f"活动版本指针为符号链接或联接: {cur}")
    verdir = versions_dir(install_root)
    if _is_link_or_junction(verdir):
        raise InstallError("corrupt_install", f"版本目录根为符号链接或联接: {verdir}")
    if not include_root:
        if IS_WINDOWS:
            if cur.exists():
                _apply_protected_acl(cur, _RUNTIME_ACL_SDDL)
            if verdir.exists():
                _harden_tree_acl(verdir, _RUNTIME_ACL_SDDL)
        return
    if not IS_WINDOWS:
        _harden_work_dirs_acl(install_root, data_dir=data_dir, user_sid=None)
        return
    root = Path(install_root)
    py_dir = bundled_python_dir(root)
    manifest_path = bundled_python_manifest_path(root)
    rt_dir = runtime_dir(root)
    for path in (root, py_dir, manifest_path, rt_dir, work_dir(root)):
        if _is_link_or_junction(path):
            raise InstallError("corrupt_install", f"布局路径为符号链接或联接: {path}")
    # 先建并授 work/ 与数据子目录专用 DACL(覆盖加固前已存在与加固后全新装两种顺序), 再收根目录写权限
    _harden_work_dirs_acl(root, data_dir=data_dir, user_sid=user_sid)
    if py_dir.is_dir():
        _harden_tree_acl(py_dir, _RUNTIME_ACL_SDDL)
    if manifest_path.exists():
        _apply_protected_acl(manifest_path, _RUNTIME_ACL_SDDL)
    if rt_dir.is_dir():
        _harden_tree_acl(rt_dir, _RUNTIME_ACL_SDDL)
    if verdir.exists():
        _harden_tree_acl(verdir, _RUNTIME_ACL_SDDL)
    if cur.exists():
        _apply_protected_acl(cur, _RUNTIME_ACL_SDDL)
    _apply_protected_acl(root, _RUNTIME_ACL_SDDL)


def deploy_launcher(install_root) -> Path:
    """先固化 current/versions 布局 ACL, 再原子替换固定启动器(替换前对临时文件加固 ACL); 失败旧启动器不动(F1/F2/F13)。"""
    path = launcher_path(install_root)
    try:
        harden_layout_acl(install_root, include_root=False)
        host_state.atomic_write_bytes(
            path, LAUNCHER_SOURCE.encode("utf-8"),
            before_replace=lambda tmp: _apply_protected_acl(tmp, _RUNTIME_ACL_SDDL),
        )
    except Exception as exc:  # noqa: BLE001
        raise InstallError("corrupt_install", f"写入固定启动器失败 {path}: {exc}") from exc
    return path


def verify_launcher(install_root) -> str:
    """校验固定启动器是常规文件且 sha256 与内置固定校验项一致; 缺失/符号链接/被改写即 corrupt_install。"""
    path = launcher_path(install_root)
    if path.is_symlink():
        raise InstallError("corrupt_install", f"固定启动器为符号链接: {path}")
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode):
            raise InstallError("corrupt_install", f"固定启动器不是常规文件: {path}")
        actual = _sha256_file(path)
    except OSError as exc:
        raise InstallError("corrupt_install", f"固定启动器缺失或不可读 {path}: {exc}") from exc
    if actual != LAUNCHER_SHA256:
        raise InstallError("corrupt_install", f"固定启动器 sha256 不一致(可能被改写): {path}")
    return actual


# ------------------------------------------------------------------ 任务定义与 XML


def _current_user() -> str:
    domain = str(os.environ.get("USERDOMAIN", "") or os.environ.get("COMPUTERNAME", "") or "").strip()
    user = str(os.environ.get("USERNAME", "") or getpass.getuser()).strip()
    return f"{domain}\\{user}" if domain else user


def _resolve_python() -> str:
    """兼容旧任务/展示: 返回裸命令名(Windows pythonw.exe / POSIX python3)。

    D13 后新任务与提权子进程一律走 _task_python() 的 base_prefix 绝对路径, 不再依赖 PATH;
    本函数仅留给 inspect_install 展示侧识别旧任务记录的裸命令名, 不用于新任务或提权子进程。
    """
    return "pythonw.exe" if IS_WINDOWS else "python3"


def _task_python() -> str:
    """新任务/提权子进程固化的解释器: base_prefix 下系统 Python 的绝对路径。

    Windows 优先 pythonw.exe(无控制台, 适合守护进程), 不存在则回退 python.exe;
    POSIX 优先 base_prefix/bin 下 python3(含 python3.X.Y / python3.X 版本化候选), 仅当
    这些都找不到时才回退 sys.executable 的绝对路径。两条分支都不取 clone venv 的解释器,
    都不存在抛 InstallError("interpreter_missing", ...)。
    """
    base = Path(sys.base_prefix)
    if IS_WINDOWS:
        pythonw = base / "pythonw.exe"
        if pythonw.is_file():
            return str(pythonw)
        python = base / "python.exe"
        if python.is_file():
            return str(python)
        raise InstallError(
            "interpreter_missing",
            f"base_prefix 下找不到系统 Python(pythonw.exe/python.exe): {base}",
        )
    bindir = base / "bin"
    version = sys.version_info
    names = dict.fromkeys(
        (f"python{version.major}.{version.minor}", f"python{version.major}", "python3")
    )  # 去重且保序(major=3 时后两项相同)
    for name in names:
        candidate = bindir / name
        if candidate.is_file():
            return str(candidate)
    exe = Path(os.path.abspath(os.fspath(sys.executable)))
    if not exe.is_file():
        raise InstallError("interpreter_missing", f"base_prefix/bin 与 sys.executable 下都找不到系统 Python: {base}")
    return str(exe)


def _in_current_user_writable_dir(text: str, environ) -> bool:
    """F1: 仅做路径包含判断 —— 解释器绝对前缀是否落在当前用户可写根下。

    只读 env 里的用户目录变量做 normcase + 前缀比较; 绝不扫描/枚举 %LOCALAPPDATA% 等目录内容。
    裸命令名(无绝对路径)不构成可写路径, 直接返回 False。
    """
    # 本函数同时归一化 / 与 \, 需兼容 Windows 上传入 POSIX 形态路径(ntpath.isabs('/home/u')==False);
    # 只要求以分隔符开头或带盘符, 裸命令名(如 pythonw.exe)仍不构成可写路径。
    if not text or not (os.path.isabs(text) or text[:1] in ("/", "\\")):
        return False
    normalized = os.path.normcase(os.path.normpath(text.replace("\\", os.sep).replace("/", os.sep)))
    for key in _USER_WRITABLE_ENV:
        root = str(environ.get(key, "") or "").strip()
        if not root:
            continue
        root_norm = os.path.normcase(os.path.normpath(root.replace("\\", os.sep).replace("/", os.sep)))
        if root_norm and (normalized == root_norm or normalized.startswith(root_norm + os.sep)):
            return True
    return False


def interpreter_warning(
    python_exe, environ=None, *, elevated_task=IS_WINDOWS, acl_verified: bool = False
) -> str:
    """旧任务 + D13/自带解释器新任务共用的安装期告警(只告警、不阻断安装)。

    两类告警彼此叠加、互不吞掉:
     - 易变路径(.venv / uv/python / uv/cache): 重建或升级清理后任务静默失败(F3);
     - 当前用户可写目录下的解释器 + HighestAvailable 任务: 同用户替换解释器可提权执行(F1)。
    environ 缺省取 os.environ, 便于测试注入, 不改变 host_cli:233 对返回值的 [WARN] 输出。
    elevated_task 表示是否真的存在 HighestAvailable 提权任务面(F6): 缺省按平台 IS_WINDOWS;
    POSIX 或计划任务被跳过(task_skipped)时由 install() 显式传 False, 此时只保留易变路径告警,
    绝不输出提权告警, 避免 HOME/pyenv 下的解释器被误报为提权风险。
    acl_verified 语义(§07 风险表) = 「Windows ACL 写保护已核验通过的结果」: 仅当 Windows 安装
    完成 ACL 回读 + 非提权写实测双验证后(inspect 侧由独立只读函数 _bundled_acl_is_protected
    实时判 DACL)才传 True; POSIX 恒 False。为 True 时只跳过上面第二段「当前用户可写目录 +
    HighestAvailable」告警, 易变路径标记检查照常运行; 未传 True 的旧任务/外部路径行为 100% 不变。
    """
    text = str(python_exe or "")
    if not text:
        return ""
    env = os.environ if environ is None else environ
    normalized = text.replace("\\", os.sep).replace("/", os.sep)
    parts: list[str] = []
    for marker in _UNSTABLE_INTERPRETER_MARKERS:
        probe = marker.replace("\\", os.sep).replace("/", os.sep)
        if probe.lower() in normalized.lower():
            parts.append(f"计划任务解释器位于易被重建/清理的路径: {text}; .venv 重建或 uv 清理该 Python 后任务会静默失败")
            break
    # F6: 只有真的存在 HighestAvailable 提权任务面时才输出该告警; POSIX/task_skipped 时
    # elevated_task=False, 仅保留上面的易变路径告警, 不误报提权风险。
    # acl_verified=True 仅代表 Windows ACL 写保护已实测通过, 只消这一段, 不碰易变路径检查。
    if elevated_task and not acl_verified and _in_current_user_writable_dir(text, env):
        parts.append(
            f"解释器位于当前用户可写目录且计划任务以 HighestAvailable 运行，"
            f"同用户替换解释器可获得提权执行；建议改装受保护 Python 或降低任务权限: {text}"
        )
    return " | ".join(parts)


def _task_definition(root: Path, data_dir: Path, *, python_exe: str | None = None) -> dict:
    """按当前安装参数生成任务定义与签名; python_exe 仅复核侧传入安装期记录的解释器。

    task-interpreter(§03 B1): 安装路径固定用 bundled_task_python(root) —— Windows
    <root>/python/pythonw.exe、POSIX <root>/python/bin/python3, 不再依赖 base_prefix 或 PATH;
    Windows 任务 XML <Command> 随之指向自带解释器, POSIX 仅把自带解释器写进 marker 的 task spec
    供状态展示与告警判定(仍 task_skipped=True), 任务启动参数保持 [script, "--data-dir", data_dir]
    不加 -I(避免 -P 把脚本目录移出 sys.path 导致 host_daemon.py 找不到同目录 host_protocol)。
    inspect_install 复核签名时必须传入 marker 记录的 task.command, 否则旧任务/外部解释器会被误判。
    """
    runtime = runtime_dir(root)
    if not python_exe:
        python_exe = bundled_task_python(root)
    script = str(runtime / "host_daemon.py")
    user = _current_user()
    arguments = subprocess.list2cmdline([script, "--data-dir", str(data_dir)])
    spec = {
        "name": TASK_NAME,
        "user": user,
        "command": python_exe,
        "arguments": arguments,
        "script": script,
        "data_dir": str(data_dir),
        "working_dir": str(runtime),
    }
    # 签名算法唯一权威: host_protocol.HostVersion.task_signature(spec), 与契约同源避免两处分叉
    spec["signature"] = host_protocol.HOST_VERSION.task_signature(spec)
    return spec


def build_task_xml(spec: dict) -> str:
    """生成计划任务 XML: 当前用户登录触发 + 最高权限 + 崩溃重启 + 防多实例。"""
    user = xml_escape(str(spec["user"]))
    command = xml_escape(subprocess.list2cmdline([str(spec["command"])]))
    arguments = xml_escape(str(spec["arguments"]))
    working_dir = xml_escape(str(spec["working_dir"]))
    description = xml_escape(f"Commands host forward daemon ({TASK_NAME})")
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\n'
        '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
        "  <RegistrationInfo>\n"
        f"    <Description>{description}</Description>\n"
        f"    <URI>\\{xml_escape(TASK_NAME)}</URI>\n"
        "  </RegistrationInfo>\n"
        "  <Triggers>\n"
        "    <LogonTrigger>\n"
        "      <Enabled>true</Enabled>\n"
        f"      <UserId>{user}</UserId>\n"
        "    </LogonTrigger>\n"
        "  </Triggers>\n"
        "  <Principals>\n"
        '    <Principal id="Author">\n'
        f"      <UserId>{user}</UserId>\n"
        "      <LogonType>InteractiveToken</LogonType>\n"
        "      <RunLevel>HighestAvailable</RunLevel>\n"
        "    </Principal>\n"
        "  </Principals>\n"
        "  <Settings>\n"
        "    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n"
        "    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n"
        "    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n"
        "    <AllowHardTerminate>true</AllowHardTerminate>\n"
        "    <StartWhenAvailable>true</StartWhenAvailable>\n"
        "    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>\n"
        "    <IdleSettings>\n"
        "      <StopOnIdleEnd>false</StopOnIdleEnd>\n"
        "      <RestartOnIdle>false</RestartOnIdle>\n"
        "    </IdleSettings>\n"
        "    <AllowStartOnDemand>true</AllowStartOnDemand>\n"
        "    <Enabled>true</Enabled>\n"
        "    <Hidden>true</Hidden>\n"
        "    <RunOnlyIfIdle>false</RunOnlyIfIdle>\n"
        "    <WakeToRun>false</WakeToRun>\n"
        "    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>\n"
        "    <Priority>7</Priority>\n"
        "    <RestartOnFailure>\n"
        "      <Interval>PT1M</Interval>\n"
        "      <Count>255</Count>\n"
        "    </RestartOnFailure>\n"
        "  </Settings>\n"
        '  <Actions Context="Author">\n'
        "    <Exec>\n"
        f"      <Command>{command}</Command>\n"
        f"      <Arguments>{arguments}</Arguments>\n"
        f"      <WorkingDirectory>{working_dir}</WorkingDirectory>\n"
        "    </Exec>\n"
        "  </Actions>\n"
        "</Task>\n"
    )


# ------------------------------------------------------------------ ACL 加固(F1/F2)


def _windows_security_api():
    """惰性初始化 owner+DACL 写入所需 API(返回元组, 失败返回 None)。"""
    if not IS_WINDOWS:
        return None
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    convert = advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD)]
    convert.restype = wintypes.BOOL
    get_owner = advapi32.GetSecurityDescriptorOwner
    get_owner.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL)]
    get_owner.restype = wintypes.BOOL
    get_dacl = advapi32.GetSecurityDescriptorDacl
    get_dacl.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL), ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL),
    ]
    get_dacl.restype = wintypes.BOOL
    set_named = advapi32.SetNamedSecurityInfoW
    set_named.argtypes = [
        wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
    ]
    set_named.restype = wintypes.DWORD
    local_free = kernel32.LocalFree
    local_free.argtypes = [ctypes.c_void_p]
    local_free.restype = ctypes.c_void_p
    return advapi32, wintypes, convert, get_owner, get_dacl, set_named, local_free


def _apply_protected_acl(path, sddl: str) -> None:
    """把 path 的所有者设为 SDDL 里的 owner、写保护性 DACL(禁继承); 非 Windows 直接返回。"""
    api = _windows_security_api()
    if api is None:
        return
    _advapi32, wintypes, convert, get_owner, get_dacl, set_named, local_free = api
    p_sd = ctypes.c_void_p()
    if not convert(sddl, 1, ctypes.byref(p_sd), None):
        raise InstallError("acl_failed", f"构造安全描述符失败: WinError {ctypes.get_last_error()}")
    try:
        owner = ctypes.c_void_p()
        owner_defaulted = wintypes.BOOL()
        if not get_owner(p_sd, ctypes.byref(owner), ctypes.byref(owner_defaulted)):
            raise InstallError("acl_failed", f"读取安全描述符 owner 失败: WinError {ctypes.get_last_error()}")
        present = wintypes.BOOL()
        dacl = ctypes.c_void_p()
        dacl_defaulted = wintypes.BOOL()
        if not get_dacl(p_sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(dacl_defaulted)) or not present.value:
            raise InstallError("acl_failed", f"安全描述符缺少 DACL: WinError {ctypes.get_last_error()}")
        # OWNER_SECURITY_INFORMATION(0x1) | DACL_SECURITY_INFORMATION(0x4) | PROTECTED_DACL_SECURITY_INFORMATION(0x80000000)
        result = set_named(os.fspath(path), 1, 0x80000005, owner, None, dacl, None)
        if result != 0:
            raise InstallError("acl_failed", f"设置保护性 ACL 失败 {path}: WinError {result}")
    finally:
        local_free(p_sd)


_WIN_SE_DACL_PROTECTED = 0x1000
_WIN_SE_FILE_OBJECT = 1
_WIN_OWNER_DACL_SECURITY_INFORMATION = 0x00000001 | 0x00000004
_WIN_ACCESS_ALLOWED_ACE_TYPE = 0x00
_WIN_INHERITED_ACE = 0x10  # WinNT.h INHERITED_ACE(0x10); 0x01 是 OBJECT_INHERIT_ACE, 0x02 是 CONTAINER_INHERIT_ACE
# DELETE | FILE_DELETE_CHILD | FILE_WRITE_DATA | FILE_APPEND_DATA | FILE_WRITE_EA |
# FILE_WRITE_ATTRIBUTES | WRITE_DAC | WRITE_OWNER | GENERIC_WRITE | GENERIC_ALL
_WIN_ACL_WRITE_MASK = (
    0x00010000 | 0x00000040 | 0x00000002 | 0x00000004 | 0x00000010
    | 0x00000100 | 0x00040000 | 0x00080000 | 0x40000000 | 0x10000000
)


def _current_user_sid_string() -> str:
    """只读当前进程令牌的用户 SID 字符串; 失败抛 OSError。"""
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise OSError(ctypes.get_last_error(), "OpenProcessToken 失败")
    try:
        buf = ctypes.create_string_buffer(128)
        need = wintypes.DWORD(0)
        if not advapi32.GetTokenInformation(token, 1, buf, len(buf), ctypes.byref(need)):
            raise OSError(ctypes.get_last_error(), "GetTokenInformation 失败")
        out = ctypes.c_wchar_p()
        if not advapi32.ConvertSidToStringSidW(ctypes.c_void_p.from_buffer(buf).value, ctypes.byref(out)):
            raise OSError(ctypes.get_last_error(), "ConvertSidToStringSidW 失败")
        try:
            return str(out.value or "")
        finally:
            kernel32.LocalFree(ctypes.cast(out, ctypes.c_void_p))
    finally:
        kernel32.CloseHandle(token)


def _win_dacl_readback(path) -> tuple[str, int, list[tuple[int, int, int, str]]]:
    """只读 WinAPI 读回 (owner SID, SD control, [(ace_type, ace_flags, access_mask, sid)])。"""
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _AclSizeInformation(ctypes.Structure):
        _fields_ = [("AceCount", wintypes.DWORD), ("AclBytesInUse", wintypes.DWORD), ("AclBytesFree", wintypes.DWORD)]

    class _AceHeader(ctypes.Structure):
        _fields_ = [("AceType", ctypes.c_ubyte), ("AceFlags", ctypes.c_ubyte), ("AceSize", wintypes.USHORT)]

    class _AccessAllowedAce(ctypes.Structure):
        _fields_ = [("Header", _AceHeader), ("Mask", wintypes.DWORD), ("SidStart", wintypes.DWORD)]

    advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi32.GetSecurityDescriptorControl.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetSecurityDescriptorControl.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    advapi32.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
    advapi32.GetAclInformation.restype = wintypes.BOOL
    advapi32.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.GetAce.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    sd = ctypes.c_void_p()
    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    rc = advapi32.GetNamedSecurityInfoW(
        os.fspath(path), _WIN_SE_FILE_OBJECT, _WIN_OWNER_DACL_SECURITY_INFORMATION,
        ctypes.byref(owner), None, ctypes.byref(dacl), None, ctypes.byref(sd),
    )
    if rc != 0:
        raise OSError(rc, f"GetNamedSecurityInfoW 失败: {path}")
    try:
        control = wintypes.WORD()
        revision = wintypes.DWORD()
        if not advapi32.GetSecurityDescriptorControl(sd, ctypes.byref(control), ctypes.byref(revision)):
            raise OSError(ctypes.get_last_error(), "GetSecurityDescriptorControl 失败")
        owner_sid = ""
        if owner.value:
            out = ctypes.c_wchar_p()
            if advapi32.ConvertSidToStringSidW(owner, ctypes.byref(out)):
                try:
                    owner_sid = str(out.value or "")
                finally:
                    kernel32.LocalFree(ctypes.cast(out, ctypes.c_void_p))
        aces: list[tuple[int, int, int, str]] = []
        if dacl.value:
            info = _AclSizeInformation()
            if not advapi32.GetAclInformation(dacl, ctypes.byref(info), ctypes.sizeof(info), 2):
                raise OSError(ctypes.get_last_error(), "GetAclInformation 失败")
            for idx in range(info.AceCount):
                ace_ptr = ctypes.c_void_p()
                if not advapi32.GetAce(dacl, idx, ctypes.byref(ace_ptr)):
                    raise OSError(ctypes.get_last_error(), "GetAce 失败")
                header = _AceHeader.from_address(ace_ptr.value)
                mask = 0
                sid_str = ""
                if header.AceType == _WIN_ACCESS_ALLOWED_ACE_TYPE and header.AceSize >= ctypes.sizeof(_AccessAllowedAce):
                    ace = _AccessAllowedAce.from_address(ace_ptr.value)
                    mask = ace.Mask
                    out = ctypes.c_wchar_p()
                    sid_ptr = ctypes.c_void_p(ace_ptr.value + ctypes.sizeof(_AceHeader) + 4)
                    if advapi32.ConvertSidToStringSidW(sid_ptr, ctypes.byref(out)):
                        try:
                            sid_str = str(out.value or "")
                        finally:
                            kernel32.LocalFree(ctypes.cast(out, ctypes.c_void_p))
                aces.append((header.AceType, header.AceFlags, mask, sid_str))
        return owner_sid, int(control.value), aces
    finally:
        kernel32.LocalFree(sd)


def _bundled_acl_is_protected(root) -> bool:
    """只读校验 <root>、<root>/python 与自带解释器文件的 Windows ACL 写保护(§03 B3 / §07)。

    语义 = 「Windows ACL 写保护已核验通过的结果」: 属主非当前用户、DACL 受保护(SE_DACL_PROTECTED,
    禁继承)、且无当前用户/BU/Everyone 的写 ACE; 自带解释器文件另核验其属主受保护且无上述写 ACE。
    目录要求 D:P 禁继承(无 INHERITED_ACE); 解释器文件由 _RUNTIME_ACL_SDDL 的 OICI 继承而来,
    允许继承 ACE, 只核验「属主受保护 + 无 blocked_sids 写 ACE」, 不套用禁继承条件。
    绝不写 ACL、绝不只凭路径相等判 True; POSIX 恒 False, 任何读回异常一律 False(不制造假成功)。
    root-acl 步骤补齐 <root> 父目录 DACL 加固与非提权写实测双验证后, 本函数随之对真实受保护布局返回 True。
    """
    if not IS_WINDOWS:
        return False
    py_dir = bundled_python_dir(root)
    exe = bundled_task_python(root)
    if (_is_link_or_junction(root) or _is_link_or_junction(py_dir)
            or _is_link_or_junction(exe) or not py_dir.is_dir() or not Path(exe).is_file()):
        return False
    try:
        current_sid = _current_user_sid_string()
        blocked_sids = {current_sid, "S-1-5-32-545", "S-1-1-0"}
        for path in (Path(root), py_dir):
            owner, control, aces = _win_dacl_readback(path)
            if not owner or owner == current_sid or not (control & _WIN_SE_DACL_PROTECTED):
                return False
            for ace_type, ace_flags, mask, sid in aces:
                if ace_flags & _WIN_INHERITED_ACE:
                    return False
                if (ace_type == _WIN_ACCESS_ALLOWED_ACE_TYPE
                        and sid in blocked_sids and (mask & _WIN_ACL_WRITE_MASK)):
                    return False
        # 解释器文件: OICI 继承 ACE 属正常, 只核验属主受保护 + 无当前用户/BU/Everyone 写 ACE
        owner, _control, aces = _win_dacl_readback(exe)
        if not owner or owner in blocked_sids:
            return False
        for ace_type, _ace_flags, mask, sid in aces:
            if (ace_type == _WIN_ACCESS_ALLOWED_ACE_TYPE
                    and sid in blocked_sids and (mask & _WIN_ACL_WRITE_MASK)):
                return False
    except (OSError, ValueError, AttributeError):
        return False
    return True


def _bundled_interpreter_acl_verified(root, command) -> bool:
    """install()/inspect_install() 共用的 acl_verified 判据: 仅 Windows 自带解释器且实时 DACL 核验通过才为 True。

    路径相等只是「可否适用 ACL 免报」的前置条件, 绝非充分条件; POSIX 恒 False。
    """
    if IS_WINDOWS and isinstance(command, str) and command \
            and os.path.normcase(command) == os.path.normcase(bundled_task_python(root)):
        return _bundled_acl_is_protected(root)
    return False


def _probe_dacl_write_denied(root) -> tuple[bool, str]:
    """在当前线程令牌(Medium IL 模拟或非提权直跑)下实测改 <root> DACL 权限(F3)。

    只读原 DACL 并经 SetNamedSecurityInfoW 仅传 DACL_SECURITY_INFORMATION(0x4) 把原 DACL 原样写回:
    不改 owner(避免 WinError 1307/1314 特权错误混淆 WRITE_DAC 判定)。仅返回码 == 5(ERROR_ACCESS_DENIED)
    判为被拒通过; rc == 0 意外成功或任何其它 WinError 一律 fail-closed。
    """
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi32.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
    ]
    advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    dacl_only = 0x00000004  # DACL_SECURITY_INFORMATION
    sd = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    get_rc = advapi32.GetNamedSecurityInfoW(
        os.fspath(root), _WIN_SE_FILE_OBJECT, dacl_only,
        None, None, ctypes.byref(dacl), None, ctypes.byref(sd),
    )
    if get_rc != 0:
        if sd.value:
            kernel32.LocalFree(sd)
        return False, f"dacl_read_failed={get_rc}"
    try:
        try:
            rc = int(advapi32.SetNamedSecurityInfoW(
                os.fspath(root), _WIN_SE_FILE_OBJECT, dacl_only,
                None, None, dacl, None,
            ))
        except OSError as exc:
            werr = int(getattr(exc, "winerror", None) or exc.errno or 0)
            if werr == 5:
                return True, "dacl_access_denied"
            return False, f"dacl_oserror={werr}"
    finally:
        kernel32.LocalFree(sd)
    if rc == 5:  # ERROR_ACCESS_DENIED
        return True, "dacl_access_denied"
    if rc == 0:
        # 写的是原 DACL 本身, 安全状态未变, 但说明当前令牌确有 WRITE_DAC -> 必须判失败
        return False, "root_dacl_change_succeeded"
    return False, f"dacl_winerror={rc}"


def _restore_leftover_probe_renames(root) -> None:
    """提权侧退出模拟令牌后尽力把探针意外改名未归位的子项按原名恢复(F7); 绝不覆盖已存在的原名节点。"""
    root_path = Path(root)
    if not root_path.is_dir() or _is_link_or_junction(root_path):
        return
    for orig in (bundled_python_dir(root_path), current_path(root_path), runtime_dir(root_path)):
        if _path_exists_or_link(orig):
            continue
        prefix = orig.name + ".acl-probe-"
        try:
            candidates = sorted(p for p in root_path.iterdir() if p.name.startswith(prefix))
        except OSError:
            return
        for leftover in candidates:
            try:
                if not _path_exists_or_link(orig) and not _is_link_or_junction(leftover):
                    os.rename(leftover, orig)
            except OSError:
                continue


def _acl_probe_operations(root: Path) -> tuple[bool, str]:
    """在当前线程令牌下实测三项非提权写: <root> 建子文件 / 根内重命名目标 / 改 <root> DACL, 必须全部拒绝。

    意外成功立即尽力自清(删探针文件/改名归位); 建文件/改名只有 PermissionError(ERROR_ACCESS_DENIED)才算被拒,
    改 DACL 委托 _probe_dacl_write_denied 仅认 WinError 5; 其它 OSError/错误码不冒充 ACL 拒绝。
    """
    root = Path(root)
    failures: list[str] = []
    probe_file = root / f".acl-probe-{os.getpid()}-{time.time_ns()}.tmp"
    create_ok = True
    try:
        fd = os.open(os.fspath(probe_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            os.close(fd)
        finally:
            try:
                probe_file.unlink()
            except OSError:
                pass
    except PermissionError:
        create_ok = False
    except OSError as exc:
        create_ok = False
        failures.append(f"create_error={getattr(exc, 'winerror', None) or exc.errno}")
    if create_ok:
        failures.append("root_create_succeeded")

    rename_target = None
    for candidate in (bundled_python_dir(root), current_path(root), runtime_dir(root)):
        if _path_exists_or_link(candidate):
            rename_target = candidate
            break
    rename_ok = True
    if rename_target is None:
        rename_ok = False
        failures.append("no_rename_target")
    else:
        renamed_to = rename_target.with_name(rename_target.name + f".acl-probe-{time.time_ns()}")
        try:
            os.rename(rename_target, renamed_to)
            try:
                os.rename(renamed_to, rename_target)
            except OSError as restore_exc:
                failures.append(f"restore_rename_failed={getattr(restore_exc, 'winerror', None) or restore_exc.errno}")
        except PermissionError:
            rename_ok = False
        except OSError as exc:
            rename_ok = False
            failures.append(f"rename_error={getattr(exc, 'winerror', None) or exc.errno}")
    if rename_ok:
        failures.append("root_rename_succeeded")

    dacl_denied, dacl_detail = _probe_dacl_write_denied(root)
    if not dacl_denied:
        failures.append(dacl_detail)

    ok = not failures
    return ok, ("denied_all" if ok else ",".join(failures))


class _SidAndAttributes(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", ctypes.c_uint32)]


class _TokenMandatoryLabel(ctypes.Structure):
    _fields_ = [("Label", _SidAndAttributes)]


def _medium_il_token_handles() -> tuple:
    """创建禁用 Administrators 且完整性级别为 Medium 的模拟令牌句柄; 失败抛 OSError, 成功返回 (handle, closer)。"""
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.ConvertStringSidToSidW.restype = wintypes.BOOL
    advapi32.CreateRestrictedToken.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.CreateRestrictedToken.restype = wintypes.BOOL
    advapi32.SetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    advapi32.SetTokenInformation.restype = wintypes.BOOL
    advapi32.DuplicateTokenEx.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.DuplicateTokenEx.restype = wintypes.BOOL
    advapi32.ImpersonateLoggedOnUser.argtypes = [wintypes.HANDLE]
    advapi32.ImpersonateLoggedOnUser.restype = wintypes.BOOL
    advapi32.RevertToSelf.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE

    base_token = wintypes.HANDLE()
    restricted = wintypes.HANDLE()
    imp_token = wintypes.HANDLE()
    admin_sid = ctypes.c_void_p()
    medium_sid = ctypes.c_void_p()
    handles = [base_token, restricted, imp_token]

    def _cleanup() -> None:
        for h in handles:
            if h.value:
                kernel32.CloseHandle(h)
                h.value = None
        for ptr in (admin_sid, medium_sid):
            if ptr.value:
                kernel32.LocalFree(ptr)
                ptr.value = None

    try:
        if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0002 | 0x0008, ctypes.byref(base_token)):
            raise OSError(ctypes.get_last_error(), "OpenProcessToken 失败")
        if not advapi32.ConvertStringSidToSidW("S-1-5-32-544", ctypes.byref(admin_sid)):
            raise OSError(ctypes.get_last_error(), "ConvertStringSidToSidW(BA) 失败")
        if not advapi32.ConvertStringSidToSidW("S-1-16-8192", ctypes.byref(medium_sid)):
            raise OSError(ctypes.get_last_error(), "ConvertStringSidToSidW(Medium) 失败")
        disable_sids = (_SidAndAttributes * 1)(_SidAndAttributes(Sid=admin_sid.value, Attributes=0))
        if not advapi32.CreateRestrictedToken(
            base_token, 0x1, 1, disable_sids, 0, None, 0, None, ctypes.byref(restricted),
        ):
            raise OSError(ctypes.get_last_error(), "CreateRestrictedToken 失败")
        label = _TokenMandatoryLabel(_SidAndAttributes(Sid=medium_sid.value, Attributes=0x20))
        if not advapi32.SetTokenInformation(restricted, 25, ctypes.byref(label), ctypes.sizeof(label)):
            raise OSError(ctypes.get_last_error(), "SetTokenInformation(TokenIntegrityLevel) 失败")
        # TokenImpersonation=2, SecurityImpersonation=2, TOKEN_ALL_ACCESS=0xF01FF
        if not advapi32.DuplicateTokenEx(restricted, 0xF01FF, None, 2, 2, ctypes.byref(imp_token)):
            raise OSError(ctypes.get_last_error(), "DuplicateTokenEx 失败")

        def _close_all() -> None:
            if imp_token.value:
                kernel32.CloseHandle(imp_token)
                imp_token.value = None
            _cleanup()

        return imp_token, advapi32, _close_all
    except Exception:
        _cleanup()
        raise


@contextlib.contextmanager
def _medium_il_impersonation():
    """临时模拟 Medium IL 非管理员令牌; 环境不支持构造令牌时 yield False(绝不拿 High IL 令牌冒充写实测)。"""
    advapi32 = None
    imp_token = None
    close_all = None
    try:
        imp_token, advapi32, close_all = _medium_il_token_handles()
    except Exception:  # noqa: BLE001
        close_all = None
    if imp_token is None or advapi32 is None or close_all is None:
        yield False
        return
    impersonated = False
    try:
        if not advapi32.ImpersonateLoggedOnUser(imp_token):
            yield False
            return
        impersonated = True
        try:
            yield True
        finally:
            advapi32.RevertToSelf()
            impersonated = False
    finally:
        if impersonated:
            try:
                advapi32.RevertToSelf()
            except Exception:  # noqa: BLE001
                pass
        if close_all is not None:
            close_all()


def _non_elevated_acl_write_probe(root) -> tuple[bool, bool, str]:
    """非提权写/改名/改 DACL 实测: 返回 (performed, ok, detail)。

    - 本进程已非提权: 直接实测 (True, ok, detail);
    - 本进程已提权: 模拟 Medium IL 非管理员令牌实测; 不支持降权令牌时返回
      (False, False, _ACL_WRITE_PROBE_DEGRADED), 由调用方回退到 DACL 回读等价判据, 不伪造写实测通过。
    """
    if not IS_WINDOWS:
        return False, False, "not_windows"
    target = Path(root)
    if not _is_elevated():
        ok, detail = _acl_probe_operations(target)
        return True, ok, detail
    with _medium_il_impersonation() as impersonated:
        if not impersonated:
            return False, False, _ACL_WRITE_PROBE_DEGRADED
        ok, detail = _acl_probe_operations(target)
        return True, ok, detail


def _verify_acl_protection(root) -> dict:
    """顺序铁律 c 步双验证: DACL 回读(_bundled_acl_is_protected) + 非提权写实测(失败码 acl_harden_failed)。"""
    if not _bundled_acl_is_protected(root):
        raise InstallError("acl_harden_failed", "<root>/python 保护 DACL 回读核验未通过, 拒绝注册新任务")
    performed, ok, detail = _non_elevated_acl_write_probe(root)
    if performed and not ok:
        # _non_elevated_acl_write_probe 已退出 Medium IL 模拟上下文; 先在提权令牌下恢复未归位改名目录(F7),
        # 再由提权侧尽力重新固化 <root> DACL 再报失败
        if "restore_rename_failed" in detail:
            with contextlib.suppress(Exception):
                _restore_leftover_probe_renames(root)
        with contextlib.suppress(Exception):
            _apply_protected_acl(root, _RUNTIME_ACL_SDDL)
        raise InstallError("acl_harden_failed", f"非提权写实测未全部被拒: {detail[:300]}")
    if not performed:
        return {"acl_verified": True, "write_probe": _ACL_WRITE_PROBE_DEGRADED, "degraded": True}
    return {"acl_verified": True, "write_probe": "medium_il", "degraded": False}


def _is_link_or_junction(path) -> bool:
    """判符号链接或 Windows 联接(junction), 防止提权 ACL 跟随到树外。"""
    p = Path(path)
    return p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction())


_WIN_FILE_READ_ATTRIBUTES = 0x00000080
_WIN_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_WIN_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_WIN_FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400


def _win_open_dir_identity(path: Path) -> tuple[int, int, int, str]:
    """以 FILE_FLAG_OPEN_REPARSE_POINT 打开目录句柄(不跟随重解析点), 取 (卷号, 索引高, 索引低, FinalPath)。"""
    import ctypes
    from ctypes import wintypes

    class _ByHandleFileInformation(ctypes.Structure):
        _fields_ = [
            ("dwFileAttributes", wintypes.DWORD),
            ("ftCreationTime", wintypes.FILETIME),
            ("ftLastAccessTime", wintypes.FILETIME),
            ("ftLastWriteTime", wintypes.FILETIME),
            ("dwVolumeSerialNumber", wintypes.DWORD),
            ("nFileSizeHigh", wintypes.DWORD),
            ("nFileSizeLow", wintypes.DWORD),
            ("nNumberOfLinks", wintypes.DWORD),
            ("nFileIndexHigh", wintypes.DWORD),
            ("nFileIndexLow", wintypes.DWORD),
        ]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k32.GetFileInformationByHandle.restype = wintypes.BOOL
    k32.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    k32.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    handle = k32.CreateFileW(
        os.fspath(path), _WIN_FILE_READ_ATTRIBUTES,
        0x00000001 | 0x00000002,  # FILE_SHARE_READ | FILE_SHARE_WRITE
        None, 3,  # OPEN_EXISTING
        _WIN_FILE_FLAG_BACKUP_SEMANTICS | _WIN_FILE_FLAG_OPEN_REPARSE_POINT,
        None,
    )
    if handle in (None, wintypes.HANDLE(-1).value):
        raise InstallError("unsafe_path", f"无法固定目录句柄 {path}: WinError {ctypes.get_last_error()}")
    try:
        info = _ByHandleFileInformation()
        if not k32.GetFileInformationByHandle(handle, ctypes.byref(info)):
            raise InstallError("unsafe_path", f"GetFileInformationByHandle 失败 {path}: {ctypes.get_last_error()}")
        if info.dwFileAttributes & _WIN_FILE_ATTRIBUTE_REPARSE_POINT:
            raise InstallError("unsafe_path", f"目录为重解析点/联接: {path}")
        buf = ctypes.create_unicode_buffer(32768)
        size = k32.GetFinalPathNameByHandleW(handle, buf, len(buf), 0)
        if size == 0 or size >= len(buf):
            raise InstallError("unsafe_path", f"GetFinalPathNameByHandleW 失败 {path}: {ctypes.get_last_error()}")
        final = buf.value
        if final.startswith("\\\\?\\"):
            final = final[4:]
        return (
            int(info.dwVolumeSerialNumber), int(info.nFileIndexHigh), int(info.nFileIndexLow),
            os.path.normcase(os.path.normpath(final)),
        )
    finally:
        k32.CloseHandle(handle)


def _pinned_versions_guard(versions: Path):
    """固定 versions 目录身份, 返回 check() 供每次提权写/改 ACL/重命名/删除前复核(F12/F14)。

    Windows 以 FILE_FLAG_OPEN_REPARSE_POINT 句柄的卷号+文件索引+FinalPath 钉住目录;
    非 Windows 退化为 _is_link_or_junction 复核。
    """
    expected = os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(versions))))
    # F26/F32: 惰性 Win32 模块加载全部前移到 pinning 之前, 消除 pinning 与首次 ACL 写之间的加载窗口
    if IS_WINDOWS:
        _windows_security_api()
    baseline = _win_open_dir_identity(versions) if IS_WINDOWS else None
    if baseline is not None and baseline[3] != expected:
        raise InstallError("unsafe_path", f"版本目录根 FinalPath 越出预期: {baseline[3]} != {expected}")

    def check() -> None:
        if _is_link_or_junction(versions):
            raise InstallError("unsafe_path", f"版本目录根为符号链接或联接: {versions}")
        current = _win_open_dir_identity(versions) if IS_WINDOWS else None
        if current is not None and (current != baseline or current[3] != expected):
            raise InstallError("unsafe_path", f"版本目录根在事务期间被替换: {versions}")

    return check


def _physical_path_under(base: Path, target: Path, *, allow_equal: bool = True) -> str:
    """把 target 解析为固定物理路径(Windows FinalPath / POSIX realpath)并核实仍在 base 固定身份内(F22/F28)。"""
    if IS_WINDOWS:
        base_identity = _win_open_dir_identity(base)
        target_identity = _win_open_dir_identity(target)
        base_physical, physical = base_identity[3], target_identity[3]
    else:
        base_physical = os.path.normcase(os.path.realpath(os.fspath(base)))
        physical = os.path.normcase(os.path.realpath(os.fspath(target)))
    inside = (physical == base_physical) if allow_equal else False
    if not inside and not physical.startswith(base_physical + os.sep):
        raise InstallError("unsafe_path", f"目标物理路径越出允许目录根: {physical}")
    return physical


def _physical_path_under_versions(base: Path, target: Path) -> str:
    """把 target 解析为固定物理路径并核实仍在 versions 目录根内(F28)。"""
    return _physical_path_under(base, target, allow_equal=False)


def _path_exists_or_link(path: Path) -> bool:
    """存在性判定统一纳入符号链接/联接: 悬空 junction 的 exists()/is_symlink() 均为 False(F23/F24)。"""
    return path.exists() or _is_link_or_junction(path)


def _harden_tree_acl(path, sddl: str) -> None:
    """递归固化目录树 ACL(先子后父); 拒绝符号链接/联接, 绝不跟随到树外(F12); 非 Windows 空操作。"""
    if not IS_WINDOWS:
        return
    target = Path(path)
    if _is_link_or_junction(target):
        raise InstallError("corrupt_install", f"待加固路径为符号链接或联接: {target}")
    if not target.exists():
        raise InstallError("acl_failed", f"待加固的路径不存在: {target}")
    nodes = []
    for dirpath, dirnames, filenames in os.walk(target, topdown=True, followlinks=False):
        for name in dirnames:
            child = Path(dirpath) / name
            if _is_link_or_junction(child):
                raise InstallError("corrupt_install", f"待加固目录树含符号链接或联接: {child}")
        for name in filenames:
            child = Path(dirpath) / name
            if _is_link_or_junction(child):
                raise InstallError("corrupt_install", f"待加固目录树含符号链接或联接: {child}")
            nodes.append(child)
        nodes.extend(Path(dirpath) / name for name in dirnames)
    for node in reversed(nodes):
        _apply_protected_acl(node, sddl)
    _apply_protected_acl(target, sddl)


def _harden_task_xml_file(path) -> None:
    """任务 XML 临时文件只允许 Administrators/SYSTEM 访问(F2)。"""
    _apply_protected_acl(path, _TASK_XML_ACL_SDDL)


# ------------------------------------------------------------------ schtasks / 提权 / daemon 探测


def _schtasks_exe() -> str | None:
    """可信 schtasks.exe 绝对路径(复用 host_client 同一单点)。"""
    try:
        return host_client._schtasks_exe()
    except Exception:  # noqa: BLE001
        return None


def _decode_output(raw) -> str:
    if isinstance(raw, (bytes, bytearray)):
        data = bytes(raw)
        text = data.decode("utf-8", errors="replace")
        if "\ufffd" in text:
            try:
                text = data.decode("mbcs", errors="replace")
            except (LookupError, UnicodeDecodeError):
                pass
        return text
    return str(raw or "")


def _run_schtasks(args: list[str], *, timeout: float = SCHTASKS_TIMEOUT_SECONDS) -> tuple[int, str]:
    """非提权执行 schtasks 子命令; 返回 (rc, 合并输出)。"""
    if not IS_WINDOWS:
        return 127, "schtasks 仅支持 Windows"
    exe = _schtasks_exe()
    if not exe:
        return 127, "找不到可信的 schtasks.exe"
    try:
        completed = subprocess.run(
            [exe, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 126, f"{type(exc).__name__}: {exc}"
    return int(completed.returncode), _decode_output(completed.stdout)


def _is_elevated() -> bool:
    """当前进程令牌是否已提权(TokenElevation); 非 Windows 返回 False。"""
    if not IS_WINDOWS:
        return False
    try:
        from ctypes import wintypes

        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.argtypes = []
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        advapi32.OpenProcessToken.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        advapi32.OpenProcessToken.restype = ctypes.c_int
        advapi32.GetTokenInformation.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32),
        ]
        advapi32.GetTokenInformation.restype = ctypes.c_int
        token = ctypes.c_void_p()
        if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            return False
        try:
            elevation = ctypes.c_uint32(0)
            returned = ctypes.c_uint32(0)
            ok = advapi32.GetTokenInformation(
                token, 20, ctypes.byref(elevation), ctypes.sizeof(elevation), ctypes.byref(returned)
            )
            return bool(ok and elevation.value)
        finally:
            kernel32.CloseHandle(token)
    except Exception:  # noqa: BLE001
        return False


class _ChildWaitApi:
    """把 WaitForSingleObject / GetExitCodeProcess / TerminateProcess 收成可打桩的小接口(F3)。"""

    def __init__(self, kernel32=None):
        self._kernel32 = kernel32

    def wait(self, handle, milliseconds: int) -> int:
        return int(self._kernel32.WaitForSingleObject(handle, int(milliseconds)))

    def terminate(self, handle, code: int) -> bool:
        return bool(self._kernel32.TerminateProcess(handle, int(code)))

    def exit_code(self, handle):
        from ctypes import wintypes

        code = wintypes.DWORD(0)
        if not self._kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return None
        return int(code.value)


def _wait_child(handle, timeout: float, api) -> tuple[int, str]:
    """等提权子进程退出; 超时先 TerminateProcess 再返回 124, 不给后台 schtasks 留机会(F3)。"""
    wait = api.wait(handle, int(max(0.0, timeout) * 1000))
    if wait == _WAIT_TIMEOUT:
        api.terminate(handle, 1)
        api.wait(handle, 5000)
        return 124, f"提权命令等待超时({timeout:g}s), 已终止提权进程"
    code = api.exit_code(handle)
    if code is None:
        return 127, "GetExitCodeProcess 失败"
    return code, ""


def _run_elevated(args: list[str], *, timeout: float = ELEVATE_TIMEOUT_SECONDS) -> tuple[int, str]:
    """经 ShellExecuteExW verb=runas 提权执行命令并等待退出(触发一次 UAC); 返回 (rc, 说明)。

    超时先 TerminateProcess 结束提权子进程再返回 124(F3): 不能留一个「稍后用户点了确认」
    的 schtasks 在后台把任务注册上, 让版本标识与实际任务状态分叉。
    """
    if not IS_WINDOWS:
        return 127, "提权仅支持 Windows"
    if not args:
        return 127, "缺少可执行文件"
    try:
        from ctypes import wintypes

        class _SHELLEXECUTEINFOW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("fMask", wintypes.ULONG),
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

        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_SHELLEXECUTEINFOW)]
        shell32.ShellExecuteExW.restype = wintypes.BOOL
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.TerminateProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        info = _SHELLEXECUTEINFOW()
        info.cbSize = ctypes.sizeof(_SHELLEXECUTEINFOW)
        info.fMask = 0x00000040 | 0x00000100  # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC
        info.lpVerb = "runas"
        info.lpFile = str(args[0])
        info.lpParameters = subprocess.list2cmdline([str(a) for a in args[1:]]) if len(args) > 1 else None
        info.nShow = 0  # SW_HIDE
        if not shell32.ShellExecuteExW(ctypes.byref(info)):
            err = ctypes.get_last_error()
            if err == _ERROR_CANCELLED:
                return _ERROR_CANCELLED, "UAC 提权被取消"
            return err or 127, f"ShellExecuteExW 失败: {ctypes.WinError(err)}"
        handle = info.hProcess
        if not handle:
            # 拿不到进程句柄: 既没确认执行也没确认结果, 不能当成功(F7 留痕项同源, 此处只保证不放行)
            return 127, "ShellExecuteExW 未返回进程句柄, 无法确认执行结果"
        try:
            return _wait_child(handle, timeout, _ChildWaitApi(kernel32))
        finally:
            kernel32.CloseHandle(handle)
    except Exception as exc:  # noqa: BLE001
        return 126, f"{type(exc).__name__}: {exc}"


def _task_state() -> str:
    """计划任务状态: present / absent / unknown / unsupported(F6: 非 0 返回不一律当未注册)。"""
    if not IS_WINDOWS:
        return "unsupported"
    rc, out = _run_schtasks(["/Query", "/TN", TASK_NAME])
    if rc == 0:
        return "present"
    if rc == 127:
        return "unknown"
    text = (out or "").lower()
    if any(marker.lower() in text for marker in _TASK_NOT_FOUND_MARKERS):
        return "absent"
    return "unknown"


def _decode_task_xml_bytes(raw: bytes) -> str:
    """按原始字节智能解码 schtasks /XML 输出(F5): UTF-16 BOM/NUL 特征优先, 否则 UTF-8(失败回退 mbcs)。

    清理尾部/嵌入的 NUL 终止符、去 BOM, 并把 schtasks 常见的 \\r\\r\\n 归一成 \\n 保留 XML 结构。
    """
    data = bytes(raw or b"")
    head = data[:400]
    text = ""
    if data.startswith(b"\xff\xfe"):
        text = data[2:].decode("utf-16-le", errors="replace")
    elif data.startswith(b"\xfe\xff"):
        text = data[2:].decode("utf-16-be", errors="replace")
    elif b"\x00" in head:
        text = data.decode("utf-16-le", errors="replace")
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            try:
                text = data.decode("mbcs", errors="replace")
            except (LookupError, UnicodeDecodeError):
                text = data.decode("utf-8", errors="replace")
    text = text.replace("\x00", "").lstrip("\ufeff")
    text = text.replace("\r\r\n", "\n").replace("\r\n", "\n")
    return text.strip()


def _query_task_xml() -> str | None:
    """只读导出当前计划任务 XML(schtasks /Query /XML 原始字节解码), 供 d/e 回滚恢复原任务定义; 失败返回 None。"""
    if not IS_WINDOWS:
        return None
    exe = _schtasks_exe()
    if not exe:
        return None
    try:
        completed = subprocess.run(
            [exe, "/Query", "/TN", TASK_NAME, "/XML"],
            capture_output=True,
            timeout=SCHTASKS_TIMEOUT_SECONDS,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if int(completed.returncode) != 0 or not completed.stdout:
        return None
    text = _decode_task_xml_bytes(completed.stdout)
    return text if text else None


def _require_task_state(action: str) -> str:
    """取计划任务状态, unknown 直接报错而不是静默当 absent。"""
    state = _task_state()
    if state == "unknown":
        raise InstallError(
            "task_query_failed",
            f"无法确认计划任务 {TASK_NAME} 的状态(查询失败: 拒绝访问/超时/参数错误); "
            f"{action}已停止, 请检查 schtasks 可用性与权限后重试",
        )
    return state


def _start_task() -> bool:
    if not IS_WINDOWS:
        return False
    rc, _ = _run_schtasks(["/Run", "/TN", TASK_NAME])
    return rc == 0


def _stop_task() -> bool:
    if not IS_WINDOWS:
        return False
    rc, _ = _run_schtasks(["/End", "/TN", TASK_NAME])
    return rc == 0


def _write_protected_task_xml(xml_text: str) -> Path:
    """提权侧在内存里持有的 XML 落到仅 Administrators 可访问的临时文件(F2)。"""
    fd, name = tempfile.mkstemp(prefix=TASK_XML_TMP_PREFIX, suffix=".xml")
    path = Path(name)
    try:
        os.close(fd)
        _harden_task_xml_file(path)
        path.write_text(xml_text, encoding="utf-16")
    except BaseException:
        try:
            path.unlink()
        except OSError:
            pass
        raise
    return path


def _register_task_xml(xml_text: str) -> None:
    """注册/覆盖最高权限计划任务; 未提权时经 UAC 提权一次(仅给 daemon 内部与已提权 apply 用)。"""
    if not IS_WINDOWS:
        raise InstallError("unsupported_os", "计划任务仅支持 Windows")
    exe = _schtasks_exe()
    if not exe:
        raise InstallError("schtasks_missing", "找不到可信的 schtasks.exe, 无法注册计划任务")
    xml_path = _write_protected_task_xml(xml_text)
    try:
        tail = ["/Create", "/TN", TASK_NAME, "/XML", str(xml_path), "/F"]
        if _is_elevated():
            rc, out = _run_schtasks(tail)
        else:
            rc, out = _run_elevated([exe, *tail])
    finally:
        try:
            xml_path.unlink()
        except OSError:
            pass
    if rc == _ERROR_CANCELLED:
        raise InstallError("uac_declined", "UAC 提权被取消, 计划任务未注册; 可重新执行 `commands run host.install`")
    if rc == 124:
        raise InstallError("task_register_timeout", f"注册计划任务 {TASK_NAME} 超时, 已终止提权进程: {out.strip()[:300]}")
    if rc != 0:
        detail = f": {out.strip()[:300]}" if out and out.strip() else ""
        raise InstallError("task_register_failed", f"注册计划任务 {TASK_NAME} 失败(rc={rc}){detail}")


def _delete_task() -> None:
    """删除计划任务; 非提权删除失败时尝试一次提权删除。"""
    if not IS_WINDOWS:
        raise InstallError("unsupported_os", "计划任务仅支持 Windows")
    tail = ["/Delete", "/TN", TASK_NAME, "/F"]
    rc, out = _run_schtasks(tail)
    if rc == 0:
        return
    if _is_elevated():
        raise InstallError("task_delete_failed", f"删除计划任务 {TASK_NAME} 失败(rc={rc}): {out.strip()[:300]}")
    exe = _schtasks_exe()
    if not exe:
        raise InstallError("schtasks_missing", "找不到可信的 schtasks.exe, 无法删除计划任务")
    rc2, out2 = _run_elevated([exe, *tail])
    if rc2 == _ERROR_CANCELLED:
        raise InstallError("uac_declined", "UAC 提权被取消, 计划任务未删除")
    if rc2 != 0:
        detail = f": {(out2 or out).strip()[:300]}"
        raise InstallError("task_delete_failed", f"删除计划任务 {TASK_NAME} 失败(rc={rc2}){detail}")


def _daemon_running() -> bool:
    """daemon 单实例互斥体是否被占用(等价于 SingleInstance 探测一次后立即释放)。"""
    try:
        guard = host_daemon.SingleInstance(host_daemon.default_mutex_name())
        if guard.acquire():
            guard.release()
            return False
        return True
    except Exception:  # noqa: BLE001
        return False


def _wait_daemon_stopped(timeout: float | None = None) -> bool:
    """等 daemon 单实例互斥体释放; 超时返回 False(由调用方决定定点结束或报错)。"""
    limit = STOP_WAIT_SECONDS if timeout is None else max(0.0, timeout)
    deadline = time.monotonic() + limit
    while _daemon_running():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(STOP_POLL_SECONDS, remaining))
    return True


def _daemon_pipe_pid() -> int | None:
    """经命名管道反查 daemon 服务端 PID(仅 Windows; 管道 DACL 限当前用户, 再核镜像名)。

    GetNamedPipeServerProcessId(Win8+) 从已连接管道句柄取服务端 PID; 连接后立即关闭,
    daemon 侧按空请求/EOF 正常收尾。镜像名只认 python*.exe, 不误杀同用户其它程序。
    """
    if not IS_WINDOWS:
        return None
    try:
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create = k32.CreateFileW
        create.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        ]
        create.restype = wintypes.HANDLE
        close = k32.CloseHandle
        close.argtypes = [wintypes.HANDLE]
        close.restype = wintypes.BOOL
        handle = create(
            host_protocol.default_pipe_name(),
            0x80000000 | 0x40000000,  # GENERIC_READ | GENERIC_WRITE
            0, None, 3, 0, None,      # OPEN_EXISTING
        )
        if not handle or handle == ctypes.c_void_p(-1).value:
            return None
        try:
            get_pid = k32.GetNamedPipeServerProcessId
            get_pid.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG)]
            get_pid.restype = wintypes.BOOL
            pid = wintypes.ULONG(0)
            if not get_pid(handle, ctypes.byref(pid)) or not pid.value:
                return None
            server_pid = int(pid.value)
        finally:
            close(handle)
        open_process = k32.OpenProcess
        open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        open_process.restype = wintypes.HANDLE
        proc = open_process(_PROCESS_QUERY_LIMITED_INFORMATION, False, server_pid)
        if not proc:
            return None
        try:
            query = k32.QueryFullProcessImageNameW
            query.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
            query.restype = wintypes.BOOL
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if not query(proc, 0, buf, ctypes.byref(size)):
                return None
            base = os.path.basename(buf.value).lower()
            if not (base.startswith("python") and base.endswith(".exe")):
                return None
        finally:
            close(proc)
        return server_pid
    except Exception:  # noqa: BLE001
        return None


def _terminate_pid(pid: int, timeout: float | None = None) -> bool:
    """定点结束指定 PID(已由管道+镜像名确认): TerminateProcess 并等进程对象信号。"""
    if not IS_WINDOWS or not pid:
        return False
    try:
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        open_process = k32.OpenProcess
        open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        open_process.restype = wintypes.HANDLE
        terminate = k32.TerminateProcess
        terminate.argtypes = [wintypes.HANDLE, wintypes.UINT]
        terminate.restype = wintypes.BOOL
        wait = k32.WaitForSingleObject
        wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        wait.restype = wintypes.DWORD
        close = k32.CloseHandle
        close.argtypes = [wintypes.HANDLE]
        close.restype = wintypes.BOOL
        handle = open_process(_PROCESS_TERMINATE | _PROCESS_SYNCHRONIZE, False, int(pid))
        if not handle:
            return False
        try:
            terminate(handle, 1)
            limit = STOP_WAIT_SECONDS if timeout is None else max(0.0, timeout)
            return int(wait(handle, int(limit * 1000))) == _WAIT_OBJECT_0
        finally:
            close(handle)
    except Exception:  # noqa: BLE001
        return False


def _terminate_daemon_process() -> bool:
    """经命名管道定位 daemon 服务端 PID 并定点结束(不依赖计划任务, 不按进程名批量杀)。"""
    pid = _daemon_pipe_pid()
    if pid is None:
        return False
    return _terminate_pid(pid)


def _stop_daemon_for_change(task_exists: bool) -> None:
    """有变更需要停掉旧 daemon: 有任务先 /End; 仍不退或任务缺失时经管道 PID 定点结束。

    不再以「没有可停止的计划任务」直接拒绝: 无任务承载的 daemon(旧版半卸载残留)同样可被结束,
    避免 task=absent + daemon 在线 的自锁。停不掉才报 daemon_running, 此时尚未改动任何文件。
    """
    if task_exists:
        _stop_task()
        if _wait_daemon_stopped():
            return
    _terminate_daemon_process()
    if _wait_daemon_stopped():
        return
    raise InstallError(
        "daemon_running",
        f"旧守护进程仍在运行且无法停止(计划任务 {TASK_NAME} {'存在' if task_exists else '缺失'}), "
        f"被守卫阻止; 请人工结束该进程/注销后重试",
    )


def _ensure_daemon_stopped(task_exists: bool) -> None:
    """提权侧在真正改文件前复核并停掉可能在 UAC 等待期间被计划任务拉起的 daemon。"""
    if _daemon_running():
        _stop_daemon_for_change(task_exists)


def _try_stop_daemon_for_change(task_exists: bool) -> bool:
    """父进程尽力预停 daemon: 失败不在此判死, 交给提权载荷再停(High IL daemon 需提权侧结束)。"""
    try:
        _stop_daemon_for_change(task_exists)
        return True
    except InstallError:
        return False


# ------------------------------------------------------------------ 提权侧 apply 载荷


def encode_payload(payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def decode_payload(token) -> dict:
    """base64 JSON -> payload dict; 非法/超长/未知 schema 一律 bad_payload。"""
    if not isinstance(token, str) or not token.strip():
        raise InstallError("bad_payload", "提权载荷为空")
    text = token.strip()
    if len(text) > MAX_PAYLOAD_CHARS:
        raise InstallError("bad_payload", f"提权载荷过大({len(text)} > {MAX_PAYLOAD_CHARS} 字符)")
    try:
        raw = base64.b64decode(text.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise InstallError("bad_payload", f"提权载荷不是合法 base64: {exc}") from exc
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise InstallError("bad_payload", f"提权载荷不是合法 JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise InstallError("bad_payload", "提权载荷顶层必须是对象")
    if payload.get("schema") != PAYLOAD_SCHEMA:
        raise InstallError("bad_payload", f"提权载荷 schema 不受支持: {payload.get('schema')!r}")
    action = payload.get("action")
    if action not in ("install", "uninstall", "prepare_work"):
        raise InstallError("bad_payload", f"提权载荷 action 不受支持: {action!r}")
    return payload


def _payload_root(payload: dict) -> Path:
    root = payload.get("root")
    if not isinstance(root, str) or not root.strip():
        raise InstallError("bad_payload", "提权载荷缺少安装根")
    path = _abspath(root)
    if not path.is_dir():
        raise InstallError("bad_payload", f"提权载荷安装根不存在: {path}")
    return path


def _payload_files(payload: dict) -> dict:
    files = payload.get("files") or {}
    if not isinstance(files, dict):
        raise InstallError("bad_payload", "提权载荷 files 必须是对象")
    checked: dict = {}
    for name, sha in files.items():
        if not isinstance(name, str) or not name or "/" in name or "\\" in name or name in (".", ".."):
            raise InstallError("bad_payload", f"提权载荷文件名非法: {name!r}")
        if not isinstance(sha, str) or _SHA256_RE.match(sha) is None:
            raise InstallError("bad_payload", f"提权载荷 sha256 非法: {name}")
        checked[name] = sha
    return checked


def _payload_stage_dir(root: Path, payload: dict) -> Path:
    staged = payload.get("staged_dir")
    if not isinstance(staged, str) or not staged.strip():
        raise InstallError("bad_payload", "提权载荷缺少暂存目录")
    path = _abspath(staged)
    if not path.is_dir() or not host_state.is_within_root(str(root), str(path)):
        raise InstallError("bad_payload", f"提权载荷暂存目录非法: {path}")
    return path


def _write_file_exclusive(path, data: bytes) -> None:
    """独占创建后写入: 目标已存在(含被预先占位成硬链接/重解析点)直接失败, 绝不跟随覆盖(F15)。"""
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    try:
        handle_fd = os.open(os.fspath(path), flags, 0o600)
    except FileExistsError as exc:
        raise InstallError("stage_conflict", f"写入目标已存在, 拒绝覆盖(疑似被预先占位): {path}") from exc
    except OSError as exc:
        raise InstallError("copy_write_failed", f"创建文件失败 {path}: {exc}") from exc
    try:
        with os.fdopen(handle_fd, "wb") as handle:
            handle.write(data)
    except OSError as exc:
        raise InstallError("copy_write_failed", f"写入文件失败 {path}: {exc}") from exc


def _remove_tree_under(base: Path, target: Path) -> None:
    """只删除严格位于 base 内的目录/文件; 拒绝符号链接/联接与越界路径。"""
    target_path = Path(target)
    if target_path.is_symlink() or getattr(target_path, "is_junction", lambda: False)():
        raise InstallError("unsafe_path", f"拒绝删除符号链接/联接: {target_path}")
    base_real = os.path.normcase(os.path.realpath(os.fspath(base)))
    target_real = os.path.normcase(os.path.realpath(os.fspath(target_path)))
    prefix = base_real + os.sep
    if target_real == base_real or not target_real.startswith(prefix):
        raise InstallError("unsafe_path", f"目标路径越出允许删除的根目录: {target_path}")
    try:
        if target_path.is_dir():
            shutil.rmtree(target_path)
        elif target_path.exists():
            target_path.unlink()
    except OSError as exc:
        raise InstallError("remove_failed", f"删除失败 {target_path}: {exc}") from exc


# ------------------------------------------------------------------ 自带 Python 运行时(runtime-copy)


def _resolve_runtime_source(path: Path, base_real: Path) -> Path:
    """解析源符号链接并校验落在 base_real 实路径之内, 越界即拒(bundled_python_symlink_escape)。"""
    try:
        resolved = path.resolve()
    except OSError as exc:
        raise InstallError("bundled_python_source_missing", f"无法解析源路径 {path}: {exc}") from exc
    if not host_state.is_within_root(str(base_real), str(resolved)):
        raise InstallError(
            "bundled_python_symlink_escape",
            f"源符号链接越出 base_prefix: {path} -> {resolved}",
        )
    return resolved


def _runtime_copy_excluded(rel_parts: tuple[str, ...], *, is_dir: bool, is_windows: bool) -> bool:
    """目录/模式级排除: site-packages/__pycache__ 任意深度, 顶层 test(含 Lib/test 与 lib/pythonX.Y/test), *.pyc/pyvenv.cfg。"""
    if not rel_parts:
        return False
    name = rel_parts[-1]
    if is_dir:
        if name in ("site-packages", "__pycache__"):
            return True
        if name == "test":
            if len(rel_parts) == 1 or (is_windows and rel_parts[:2] == ("Lib", "test")):
                return True
            if (not is_windows and len(rel_parts) == 3
                    and rel_parts[0] in ("lib", "lib64")
                    and re.fullmatch(r"python\d+\.\d+", rel_parts[1] or "") is not None):
                return True
        return False
    return name == "pyvenv.cfg" or name.endswith(".pyc")


def _collect_tree_entries(
    src_root: Path,
    target_prefix: str,
    base_real: Path,
    *,
    is_windows: bool,
    entries: dict[str, dict],
) -> None:
    """递归收集目录内普通文件到目标映射(键=目标相对 POSIX 路径, 值=条目), 全程解引用且不越界。"""
    stack: list[tuple[Path, tuple[str, ...]]] = [(src_root, ())]
    seen_real_dirs: set[str] = set()
    while stack:
        current, rel_parts = stack.pop()
        try:
            real_key = os.path.normcase(os.path.realpath(os.fspath(current)))
        except OSError as exc:
            raise InstallError("bundled_python_source_missing", f"解析源目录失败 {current}: {exc}") from exc
        if real_key in seen_real_dirs:
            continue
        seen_real_dirs.add(real_key)
        try:
            children = sorted(current.iterdir(), key=lambda p: p.name)
        except OSError as exc:
            raise InstallError("bundled_python_source_missing", f"读取源目录失败 {current}: {exc}") from exc
        for child in children:
            name = child.name
            child_rel = rel_parts + (name,)
            is_link = _is_link_or_junction(child)
            try:
                is_dir = child.is_dir()
            except OSError:
                is_dir = False
            if is_dir:
                if _runtime_copy_excluded(child_rel, is_dir=True, is_windows=is_windows):
                    continue
                # 符号链接目录同样先解析校验在 base_prefix 内, 防止借目录链接越界
                _resolve_runtime_source(child, base_real)
                stack.append((child, child_rel))
                continue
            if _runtime_copy_excluded(child_rel, is_dir=False, is_windows=is_windows):
                continue
            if not is_link and not child.is_file():
                continue
            resolved = _resolve_runtime_source(child, base_real)
            if not resolved.is_file():
                continue
            rel_target = "/".join(
                (target_prefix.rstrip("/").split("/") if target_prefix else []) + list(child_rel)
            )
            if rel_target not in entries:
                # POSIX 标准库动态库(.so / .so.<ver>)需执行位, 与 libpython*.so* 一致; 普通 .py 仍 0644
                is_exec = (
                    (is_windows and name.lower().endswith(".exe"))
                    or (not is_windows and re.search(r"\.so(?:\.\d+)*$", name) is not None)
                )
                mode = 0o755 if is_exec else 0o644
                entries[rel_target] = {
                    "target": rel_target,
                    "source": str(resolved),
                    "mode": mode,
                }


def _collect_python_runtime(base_prefix, is_windows: bool) -> list[dict]:
    """纯函数采集自带运行时条目: 返回按 target 排序的条目列表, 每项含 target/source/mode(链接别名含 link)。

    target 为落盘到 python/ 下的相对 POSIX 路径; source 为解引用后的绝对源文件路径;
    mode 为落盘权限(二进制与 .so* 0755, 普通文件 0644)。POSIX libpython 按 realpath 目标实名去重,
    链接别名以 link 指向目标树内实名路径, 最终树零符号链接。
    """
    base_real = Path(base_prefix).resolve()
    if not base_real.is_dir():
        raise InstallError("bundled_python_source_missing", f"源 base_prefix 目录不存在: {base_prefix}")
    is_win = bool(is_windows)
    entries: dict[str, dict] = {}
    if is_win:
        pythonw = base_real / "pythonw.exe"
        if not pythonw.is_file():
            raise InstallError("bundled_python_source_missing", f"源缺少 pythonw.exe: {pythonw}")
        win_top: dict[str, dict] = {}
        names = sorted({p.name for p in base_real.glob("python3*.dll")} | {"pythonw.exe"})
        for name in names + sorted(p.name for p in base_real.glob("vcruntime140*.dll")):
            src = base_real / name
            if not src.is_file():
                continue
            resolved = _resolve_runtime_source(src, base_real)
            mode = 0o755 if name.lower().endswith(".exe") else 0o644
            win_top[name] = {"target": name, "source": str(resolved), "mode": mode}
        entries.update(win_top)
        for subdir in ("DLLs", "Lib"):
            sub = base_real / subdir
            if sub.is_dir():
                _collect_tree_entries(sub, subdir, base_real, is_windows=True, entries=entries)
        return [entries[k] for k in sorted(entries)]

    # POSIX: bin/python3 唯一二进制(不存在 bin/python3 时找版本化 bin/python3.X)
    bindir = base_real / "bin"
    bin_src = bindir / "python3"
    if not os.path.lexists(bin_src):
        candidates = [
            p for p in bindir.glob("python3.*")
            if re.fullmatch(r"python3\.\d+", p.name) is not None
        ] if bindir.is_dir() else []
        candidates.sort(key=lambda p: int(p.name.split(".")[-1]))
        if not candidates:
            raise InstallError("bundled_python_source_missing", f"源 bin/ 下找不到 python3 二进制: {bindir}")
        bin_src = candidates[-1]
    bin_resolved = _resolve_runtime_source(bin_src, base_real)
    if not bin_resolved.is_file():
        raise InstallError("bundled_python_source_missing", f"源 python3 不是普通文件: {bin_src}")
    entries["bin/python3"] = {
        "target": "bin/python3", "source": str(bin_resolved), "mode": 0o755,
    }

    # libpython*.so*: 目标统一归一到 lib/, 每个 realpath 实名落盘一次普通文件, 链接别名指向实名做硬链接
    so_candidates: list[Path] = []
    for lib_name in ("lib", "lib64"):
        libdir = base_real / lib_name
        if libdir.is_dir():
            so_candidates.extend(
                p for p in sorted(libdir.glob("libpython3*.so*"), key=lambda p: p.name)
                if not p.is_dir()
            )
    pending_aliases: list[tuple[str, str, str]] = []
    for src in so_candidates:
        resolved = _resolve_runtime_source(src, base_real)
        if not resolved.is_file():
            continue
        real_rel = f"lib/{resolved.name}"
        alias_rel = f"lib/{src.name}"
        if real_rel not in entries:
            entries[real_rel] = {"target": real_rel, "source": str(resolved), "mode": 0o755}
        if alias_rel != real_rel and alias_rel not in entries:
            pending_aliases.append((alias_rel, real_rel, str(resolved)))
    for alias_rel, real_rel, src_str in pending_aliases:
        if alias_rel not in entries:
            entries[alias_rel] = {
                "target": alias_rel, "source": src_str, "mode": 0o755, "link": real_rel,
            }

    # 标准库 lib/pythonX.Y 与 lib64/pythonX.Y -> 统一 lib/pythonX.Y(含 lib-dynload)
    for lib_name in ("lib", "lib64"):
        libdir = base_real / lib_name
        if not libdir.is_dir():
            continue
        for std_dir in sorted(libdir.iterdir(), key=lambda p: p.name):
            if re.fullmatch(r"python\d+\.\d+", std_dir.name) is None or not std_dir.is_dir():
                continue
            _collect_tree_entries(
                std_dir, f"lib/{std_dir.name}", base_real, is_windows=False, entries=entries,
            )
    return [entries[k] for k in sorted(entries)]


def _runtime_tree_manifest(directory) -> dict:
    """递归普通文件清单: 相对 POSIX 路径 -> {"sha256", "size"}; 符号链接/重解析点直接拒绝。

    D7/Q2=A: 自带解释器运行会在 <root>/python/lib/pythonX.Y/__pycache__/ 生成 .pyc,
    而采集规则(_runtime_copy_excluded)本就不收 __pycache__/*.pyc; 清单口径对齐采集规则,
    对 __pycache__ 目录与 .pyc 普通文件不纳入 files, 但仍递归遍历 __pycache__ 并对每个条目
    先做链接/重解析点与非普通文件守卫, 防止 __pycache__ 塞外部链接导致导入外部 pyc。
    """
    root = Path(directory)
    if _is_link_or_junction(root) or not root.is_dir():
        raise InstallError("bundled_python_manifest_unsafe", f"清单根不存在或为链接/重解析点: {root}")
    files: dict[str, dict] = {}
    stack: list[tuple[Path, bool]] = [(root, False)]
    while stack:
        node, under_pycache = stack.pop()
        try:
            entries = list(node.iterdir())
        except OSError as exc:
            raise InstallError("bundled_python_manifest_failed", f"枚举运行时目录失败 {node}: {exc}") from exc
        for entry in entries:
            if _is_link_or_junction(entry):
                raise InstallError("bundled_python_manifest_unsafe", f"运行时含符号链接/重解析点: {entry}")
            try:
                st = entry.lstat()
            except OSError as exc:
                raise InstallError("bundled_python_manifest_failed", f"lstat 失败 {entry}: {exc}") from exc
            attrs = getattr(st, "st_file_attributes", 0) or 0
            if attrs & 0x00000400:  # FILE_ATTRIBUTE_REPARSE_POINT
                raise InstallError("bundled_python_manifest_unsafe", f"运行时含重解析点: {entry}")
            if stat.S_ISDIR(st.st_mode):
                stack.append((entry, under_pycache or entry.name == "__pycache__"))
            elif stat.S_ISREG(st.st_mode):
                if under_pycache or entry.name.endswith(".pyc"):
                    continue
                rel = entry.relative_to(root).as_posix()
                try:
                    digest = _sha256_file(entry)
                except OSError as exc:
                    raise InstallError("bundled_python_manifest_failed", f"计算 sha256 失败 {entry}: {exc}") from exc
                files[rel] = {"sha256": digest, "size": st.st_size}
            else:
                raise InstallError("bundled_python_manifest_unsafe", f"运行时含非普通文件: {entry}")
    return files


_BUNDLED_SELF_CHECK_SCRIPT = (
    "import importlib, json, os, stat, sys, zlib, ssl, _ssl, _ctypes, ctypes, subprocess, multiprocessing\n"
    "from pathlib import Path\n"
    "result_path = Path(sys.argv[1])\n"
    "scripts_dir = Path(sys.argv[2])\n"
    "expected_prefix = Path(sys.argv[3])\n"
    "sys.path.insert(0, str(scripts_dir))\n"
    "host_names = [n for n in " + repr(_DAEMON_RUNTIME_MODULES) + " if (scripts_dir / (n + '.py')).is_file()]\n"
    "for mod in host_names:\n"
    "    importlib.import_module(mod)\n"
    "if Path(sys.prefix).resolve() != expected_prefix.resolve():\n"
    "    raise RuntimeError('bundled python sys.prefix mismatch: ' + sys.prefix)\n"
    "payload = {\n"
    "    'sys_prefix': str(Path(sys.prefix).resolve()),\n"
    "    'base_prefix': str(Path(sys.base_prefix).resolve()),\n"
    "    'executable': sys.executable,\n"
    "    'modules': sorted(m for m in sys.modules if m in (" + repr(_BUNDLED_SELF_CHECK_REQUIRED_MODULES) + ") or m.startswith('host_')),\n"
    "}\n"
    "flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)\n"
    "try:\n"
    "    fd = os.open(str(result_path), flags, 0o600)\n"
    "except FileExistsError:\n"
    "    st = os.lstat(result_path)\n"
    "    if (stat.S_ISLNK(st.st_mode) or (getattr(st, 'st_file_attributes', 0) or 0) & 0x400\n"
    "            or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1):\n"
    "        raise RuntimeError('bundled python selfcheck result path is not a safe regular file')\n"
    "    fd = os.open(str(result_path), os.O_WRONLY | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0), 0o600)\n"
    "with os.fdopen(fd, 'w', encoding='utf-8') as fh:\n"
    "    fh.write(json.dumps(payload, ensure_ascii=True, sort_keys=True))\n"
)


def _self_check_bundled_python(
    stage_dir,
    scripts_dir=None,
    *,
    is_windows: bool | None = None,
    timeout: float = BUNDLED_SELF_CHECK_TIMEOUT_SECONDS,
) -> dict:
    """用暂存解释器 -I 冷启动自检(剥离 LD_LIBRARY_PATH/PYTHONPATH/PYTHONHOME), 经独立结果文件回读校验。

    Windows pythonw.exe 是 GUI 子进程(sys.stdout 常不可写), 因此不读 stdout, 只读子进程写到暂存
    目录外独立临时目录的结果 JSON; 超时杀该子进程句柄并报错。失败抛 typed InstallError, 不动旧 python/。
    """
    is_win = IS_WINDOWS if is_windows is None else bool(is_windows)
    stage = Path(stage_dir).resolve()
    exe = stage / "pythonw.exe" if is_win else stage / "bin" / "python3"
    if not exe.is_file() or _is_link_or_junction(exe):
        raise InstallError("bundled_python_self_check_failed", f"暂存解释器缺失或为链接: {exe}")
    scripts = Path(scripts_dir).resolve() if scripts_dir is not None else Path(__file__).resolve().parent
    env = dict(os.environ)
    for key in ("LD_LIBRARY_PATH", "PYTHONPATH", "PYTHONHOME"):
        env.pop(key, None)
    expected_prefix = str(stage)
    with tempfile.TemporaryDirectory(prefix="commands-host-selfcheck-") as tmp_dir:
        result_file = Path(tmp_dir) / "selfcheck.json"
        # 独占创建结果文件并 lstat 复核非链接, 杜绝同用户抢占 %TEMP% 可预测路径
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(str(result_file), flags, 0o600)
            os.close(fd)
            st = os.lstat(result_file)
            if (stat.S_ISLNK(st.st_mode)
                    or (getattr(st, "st_file_attributes", 0) or 0) & 0x00000400
                    or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1):
                raise InstallError("bundled_python_self_check_failed", "自检结果文件非普通文件或为链接")
        except OSError as exc:
            raise InstallError(
                "bundled_python_self_check_failed", f"独占创建自检结果文件失败: {exc}",
            ) from exc
        cmd = [
            str(exe), "-I", "-B", "-c",
            _BUNDLED_SELF_CHECK_SCRIPT, str(result_file), str(scripts), expected_prefix,
        ]
        try:
            proc = subprocess.Popen(
                cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
        except OSError as exc:
            code = "bundled_python_rpath_missing" if not is_win else "bundled_python_self_check_failed"
            raise InstallError(code, f"启动暂存解释器失败 {exe}: {exc}") from exc
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
            try:
                proc.communicate(timeout=10)
            except Exception:  # noqa: BLE001
                pass
            raise InstallError(
                "bundled_python_self_check_timeout",
                f"自带运行时自检超时({timeout:.0f}s), 已结束子进程 {exe}",
            ) from exc
        except Exception as exc:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
            raise InstallError("bundled_python_self_check_failed", f"等待自检子进程异常: {exc}") from exc
        err_text = (err or b"").decode("utf-8", errors="replace")
        out_text = (out or b"").decode("utf-8", errors="replace")
        if proc.returncode != 0:
            lowered = err_text.lower()
            rpath_missing = (
                not is_win
                and ("libpython" in lowered or "shared librar" in lowered or proc.returncode in (126, 127))
            )
            if rpath_missing:
                raise InstallError(
                    "bundled_python_rpath_missing",
                    f"自带 bin/python3 缺少指向 ../lib 的相对 RPATH(无 LD_LIBRARY_PATH 冷启动失败, "
                    f"rc={proc.returncode}): {err_text[-400:].strip()}",
                )
            detail = (err_text or out_text).strip()[-400:]
            raise InstallError(
                "bundled_python_self_check_failed",
                f"自带运行时冷启动自检失败(rc={proc.returncode}): {detail}",
            )
        try:
            data = json.loads(result_file.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            raise InstallError("bundled_python_self_check_failed", f"自检结果文件缺失或损坏: {exc}") from exc
    if not isinstance(data, dict):
        raise InstallError("bundled_python_self_check_failed", "自检结果顶层不是对象")
    got_prefix = str(data.get("sys_prefix") or "")
    norm_got = os.path.normcase(os.path.normpath(got_prefix)) if got_prefix else ""
    norm_exp = os.path.normcase(os.path.normpath(expected_prefix))
    if not norm_got or norm_got != norm_exp:
        raise InstallError(
            "bundled_python_self_check_failed",
            f"自检 sys.prefix 串回其它路径: 期望 {expected_prefix}, 实际 {got_prefix!r}",
        )
    modules = data.get("modules")
    missing = [m for m in _BUNDLED_SELF_CHECK_REQUIRED_MODULES if not isinstance(modules, list) or m not in modules]
    if missing:
        raise InstallError(
            "bundled_python_self_check_failed",
            "自检结果缺少必要扩展模块: " + ", ".join(missing),
        )
    return data


def _bundled_python_digest(python_version: str, files: dict) -> str:
    canonical = json.dumps(
        {"python_version": python_version, "files": files},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _current_python_version() -> str:
    vi = sys.version_info
    return f"{vi.major}.{vi.minor}.{vi.micro}"


def _bundled_python_reusable(
    root,
    *,
    python_version: str | None = None,
    is_windows: bool | None = None,
) -> bool:
    """Q2=A / D7 幂等复用判据: schema/platform/python_version 一致且 python/ 全树 manifest 与 python.json 全等。"""
    is_win = IS_WINDOWS if is_windows is None else bool(is_windows)
    expected_platform = "win32" if is_win else "linux"
    expected_ver = python_version or _current_python_version()
    py_dir = bundled_python_dir(root)
    manifest_path = bundled_python_manifest_path(root)
    if _is_link_or_junction(py_dir) or _is_link_or_junction(manifest_path):
        return False
    if not py_dir.is_dir() or not manifest_path.is_file():
        return False
    try:
        meta = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return False
    if not isinstance(meta, dict):
        return False
    schema = meta.get("schema")
    if isinstance(schema, bool) or schema != BUNDLED_PYTHON_SCHEMA:
        return False
    if meta.get("platform") != expected_platform or meta.get("python_version") != expected_ver:
        return False
    files = meta.get("files")
    if not isinstance(files, dict) or not files:
        return False
    try:
        if _bundled_python_digest(str(meta["python_version"]), files) != meta.get("digest"):
            return False
        actual = _runtime_tree_manifest(py_dir)
    except (InstallError, OSError, KeyError):
        return False
    if set(actual) != set(files):
        return False
    return all(
        isinstance(files[k], dict)
        and actual[k]["sha256"] == files[k].get("sha256")
        and actual[k]["size"] == files[k].get("size")
        for k in files
    )


def _ensure_stage_subdir(stage: Path, rel_dir: str) -> Path:
    """在 stage 内逐级建目录并拒符号链接/联接, 返回目标目录路径。"""
    cur = stage
    if _is_link_or_junction(cur):
        raise InstallError("unsafe_path", f"暂存根为链接: {cur}")
    for part in rel_dir.replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise InstallError("unsafe_path", f"非法目标相对目录: {rel_dir}")
        cur = cur / part
        if _is_link_or_junction(cur):
            raise InstallError("unsafe_path", f"暂存子目录为链接: {cur}")
        try:
            cur.mkdir(exist_ok=True)
            os.chmod(cur, 0o755)
        except OSError as exc:
            raise InstallError("bundled_python_write_failed", f"创建暂存子目录失败 {cur}: {exc}") from exc
    return cur


def _remove_stage_item(path: Path) -> None:
    """清理本事务暂存/备份路径(仅限非链接普通目录或文件)。"""
    try:
        if _is_link_or_junction(path):
            return
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        elif path.exists():
            path.unlink(missing_ok=True)
    except OSError:
        pass


def _apply_bundle_python_tx(
    root,
    base_prefix,
    *,
    is_windows: bool | None = None,
    scripts_dir=None,
    timeout: float = BUNDLED_SELF_CHECK_TIMEOUT_SECONDS,
    python_version: str | None = None,
    apply_acl: bool | None = None,
) -> dict:
    """在 <root>/.stage.python.<pid>.<ns> 构建自带运行时并事务替换 <root>/python 与 <root>/python.json。

    - 幂等(D7): schema/platform/python_version 一致且重算 manifest 与 python.json 的 sha256/size 全等则直接复用;
    - 重建: 先上保护 ACL(Windows 提权侧)再独占写第一字节 -> 写 python.json -> 冷启动自检 -> 重算清单全等
      -> 旧 python/ 改名备份后切新 -> 成功后清理备份; 任一步失败回滚恢复旧 python/ 与旧 python.json 并删半成品。
    """
    is_win = IS_WINDOWS if is_windows is None else bool(is_windows)
    expected_platform = "win32" if is_win else "linux"
    expected_ver = python_version or _current_python_version()
    if not isinstance(expected_ver, str) or _VERSION_RE.fullmatch(expected_ver) is None:
        raise InstallError("bundled_python_bad_version", f"自带运行时 python_version 非法: {expected_ver!r}")
    use_acl = bool(IS_WINDOWS and _is_elevated()) if apply_acl is None else bool(apply_acl)
    root_path = Path(root)
    if _is_link_or_junction(root_path):
        raise InstallError("unsafe_path", f"安装根为符号链接/联接: {root_path}")
    root_path.mkdir(parents=True, exist_ok=True)
    root_real = root_path.resolve()
    py_dir = bundled_python_dir(root_path)
    manifest_path = bundled_python_manifest_path(root_path)
    for path in (py_dir, manifest_path):
        if _is_link_or_junction(path):
            raise InstallError("unsafe_path", f"自带运行时目标为符号链接/联接: {path}")

    def _protect_acl(path: Path) -> None:
        """提权侧上保护 DACL 前自证路径非链接/联接且解析后仍在 root_path 内, 防写树外。"""
        if _is_link_or_junction(path):
            raise InstallError("unsafe_path", f"拒绝为链接/重解析点上保护 ACL: {path}")
        try:
            resolved = path.resolve()
        except OSError as exc:
            raise InstallError("unsafe_path", f"解析待加固路径失败 {path}: {exc}") from exc
        if not host_state.is_within_root(str(root_real), str(resolved)):
            raise InstallError("unsafe_path", f"待加固路径越出安装根 {root_real}: {path} -> {resolved}")
        _apply_protected_acl(path, _RUNTIME_ACL_SDDL)
    if _bundled_python_reusable(
        root_path, python_version=expected_ver, is_windows=is_win,
    ):
        return {"reused": True, "python_dir": str(py_dir), "python_version": expected_ver, "digest": None}

    base_resolved = Path(base_prefix).resolve()
    if not base_resolved.is_dir():
        raise InstallError("bundled_python_source_missing", f"源 base_prefix 不存在: {base_prefix}")
    if host_state.is_within_root(str(py_dir), str(base_resolved)):
        raise InstallError("unsafe_path", f"源 base_prefix 不能位于待替换 python/ 内: {base_resolved}")

    entries = _collect_python_runtime(base_resolved, is_win)
    suffix = f"{os.getpid()}.{time.time_ns()}"
    stage = root_path / f"{BUNDLED_PYTHON_STAGE_PREFIX}{suffix}"
    stage_json = root_path / f"{BUNDLED_PYTHON_JSON_STAGE_PREFIX}{suffix}"
    backup_py = root_path / f"{BUNDLED_PYTHON_OLD_PREFIX}{suffix}"
    backup_json = root_path / f"{BUNDLED_PYTHON_OLD_JSON_PREFIX}{suffix}"

    old_py_moved = False
    old_json_moved = False
    new_py_placed = False
    new_json_placed = False
    committed = False
    try:
        try:
            stage.mkdir(mode=0o755, exist_ok=False)
        except OSError as exc:
            raise InstallError("bundled_python_write_failed", f"创建暂存目录失败 {stage}: {exc}") from exc
        if use_acl:
            # Windows 提权侧铁律: 暂存目录建出立刻自证路径安全并上保护 DACL 再写第一字节
            _protect_acl(stage)

        plain_entries = [e for e in entries if not e.get("link")]
        link_entries = [e for e in entries if e.get("link")]
        for entry in plain_entries:
            rel = entry["target"]
            pure_parts = Path(rel).parts
            if Path(rel).is_absolute() or ".." in pure_parts:
                raise InstallError("unsafe_path", f"非法运行时目标路径: {rel}")
            target = _ensure_stage_subdir(stage, "/".join(pure_parts[:-1])) / pure_parts[-1]
            if _is_link_or_junction(target):
                raise InstallError("unsafe_path", f"暂存文件为链接/重解析点: {target}")
            src = Path(entry["source"])
            if _is_link_or_junction(src) or not src.is_file():
                raise InstallError("bundled_python_source_missing", f"源文件不可用或为链接: {src}")
            try:
                data = src.read_bytes()
            except OSError as exc:
                raise InstallError("bundled_python_read_failed", f"读取源文件失败 {src}: {exc}") from exc
            _write_file_exclusive(target, data)
            os.chmod(target, int(entry["mode"]))
        for entry in link_entries:
            rel = entry["target"]
            link_rel = str(entry["link"])
            if Path(rel).is_absolute() or ".." in Path(rel).parts or ".." in Path(link_rel).parts:
                raise InstallError("unsafe_path", f"非法硬链接路径: {rel} -> {link_rel}")
            target = _ensure_stage_subdir(stage, "/".join(Path(rel).parts[:-1])) / Path(rel).name
            src_file = _ensure_stage_subdir(stage, "/".join(Path(link_rel).parts[:-1])) / Path(link_rel).name
            if not src_file.is_file() or _is_link_or_junction(src_file):
                raise InstallError("bundled_python_link_failed", f"硬链接目标缺失: {src_file}")
            # 已存在同名目标(实名或先落别名)绝不二次覆盖
            if os.path.lexists(target):
                continue
            try:
                os.link(src_file, target)
            except OSError:
                try:
                    _write_file_exclusive(target, src_file.read_bytes())
                except OSError as exc:
                    raise InstallError("bundled_python_link_failed", f"硬链接/回退复制失败 {target}: {exc}") from exc
            os.chmod(target, int(entry["mode"]))

        files = _runtime_tree_manifest(stage)
        if not files:
            raise InstallError("bundled_python_self_check_failed", "自带运行时采集结果为空")
        manifest = {
            "schema": BUNDLED_PYTHON_SCHEMA,
            "platform": expected_platform,
            "python_version": expected_ver,
            "base_prefix": str(base_resolved),
            "files": files,
            "digest": _bundled_python_digest(expected_ver, files),
        }
        raw_manifest = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
        _write_file_exclusive(stage_json, raw_manifest)
        os.chmod(stage_json, 0o644)
        if use_acl:
            _protect_acl(stage_json)

        self_check = _self_check_bundled_python(
            stage, scripts_dir, is_windows=is_win, timeout=timeout,
        )
        files_after = _runtime_tree_manifest(stage)
        if files_after != files:
            raise InstallError("bundled_python_manifest_mismatch", "冷启动自检后运行时文件清单发生变化")

        # 切换: 旧 python/ 与 python.json 改名同级备份 -> 新目录与清单就位; 失败立即恢复旧目录
        if py_dir.exists():
            try:
                os.rename(py_dir, backup_py)
            except OSError as exc:
                raise InstallError(
                    "bundled_python_replace_failed",
                    f"旧 python/ 重命名到备份失败(旧目录保留, 可能被 daemon 占用): {py_dir}: {exc}",
                ) from exc
            old_py_moved = True
        if manifest_path.exists():
            try:
                os.rename(manifest_path, backup_json)
            except OSError as exc:
                raise InstallError("bundled_python_replace_failed", f"旧 python.json 改名备份失败: {exc}") from exc
            old_json_moved = True
        try:
            os.rename(stage, py_dir)
            new_py_placed = True
            os.rename(stage_json, manifest_path)
            new_json_placed = True
        except OSError as exc:
            raise InstallError("bundled_python_replace_failed", f"新自带运行时就位失败: {exc}") from exc
        if use_acl:
            _protect_acl(py_dir)
            _protect_acl(manifest_path)
        committed = True
        return {
            "reused": False,
            "python_dir": str(py_dir),
            "python_version": expected_ver,
            "digest": manifest["digest"],
            "self_check": self_check,
        }
    except BaseException as original_exc:  # noqa: BLE001
        rollback_errors: list[str] = []
        if new_py_placed and py_dir.exists() and not _is_link_or_junction(py_dir):
            try:
                _remove_tree_under(root_path, py_dir)
            except (InstallError, OSError) as exc:
                rollback_errors.append(f"清理新 python/ 失败: {exc}")
        if new_json_placed and manifest_path.exists():
            try:
                manifest_path.unlink()
            except OSError as exc:
                rollback_errors.append(f"清理新 python.json 失败: {exc}")
        if old_py_moved and not py_dir.exists():
            try:
                os.rename(backup_py, py_dir)
            except OSError as exc:
                rollback_errors.append(f"恢复旧 python/ 失败(备份在 {backup_py}): {exc}")
        if old_json_moved and not manifest_path.exists():
            try:
                os.rename(backup_json, manifest_path)
            except OSError as exc:
                rollback_errors.append(f"恢复旧 python.json 失败: {exc}")
        _remove_stage_item(stage)
        _remove_stage_item(stage_json)
        if rollback_errors:
            raise InstallError(
                "bundled_python_rollback_failed",
                f"自带运行时部署失败且回滚不完整: {'; '.join(rollback_errors)}",
            ) from original_exc
        if isinstance(original_exc, InstallError):
            raise
        raise InstallError("bundled_python_deploy_failed", f"自带运行时部署失败: {original_exc}") from original_exc
    finally:
        # 仅提交成功后才删旧备份; 回滚路径旧备份已由 rename 归位, 若回滚失败则保留备份供人工恢复
        if committed:
            _remove_stage_item(backup_py)
            _remove_stage_item(backup_json)
        _remove_stage_item(stage)
        _remove_stage_item(stage_json)


def _deploy_bundled_runtime(root, base_prefix, *, scripts_dir=None, is_windows=None) -> dict:
    """安装 apply 接缝: 事务部署自带运行时并对 python/ 与 python.json 落 _RUNTIME_ACL_SDDL(POSIX 自动跳过 ACL)。"""
    report = _apply_bundle_python_tx(
        root, base_prefix, scripts_dir=scripts_dir, is_windows=is_windows,
    )
    py_dir = bundled_python_dir(root)
    manifest_path = bundled_python_manifest_path(root)
    if _is_link_or_junction(py_dir) or _is_link_or_junction(manifest_path):
        raise InstallError("unsafe_path", f"自带运行时落盘后为链接: {py_dir}")
    _apply_protected_acl(py_dir, _RUNTIME_ACL_SDDL)
    _apply_protected_acl(manifest_path, _RUNTIME_ACL_SDDL)
    return report


def _payload_python_base_prefix(payload: dict) -> Path:
    """校验提权载荷 python_base_prefix: 必填字符串绝对路径且目录存在, 否则 bad_payload(不动磁盘)。"""
    raw = payload.get("python_base_prefix")
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        raise InstallError("bad_payload", f"提权载荷 python_base_prefix 非法: {raw!r}")
    text = raw.strip()
    if not os.path.isabs(text):
        raise InstallError("bad_payload", f"提权载荷 python_base_prefix 不是绝对路径: {text!r}")
    try:
        path = Path(text).resolve()
    except (OSError, ValueError) as exc:
        raise InstallError("bad_payload", f"提权载荷 python_base_prefix 解析失败: {text!r}") from exc
    if not path.is_dir():
        raise InstallError("bad_payload", f"提权载荷 python_base_prefix 目录不存在: {path}")
    return path


def _rename_with_retry(src: Path, dst: Path, *, task_exists: bool = False, timeout: float | None = None) -> None:
    """原子 rename; 撞占用类 WinError(5/32/33)时短暂重试, 期间若 daemon 被拉起则再停一次。"""
    limit = STOP_WAIT_SECONDS if timeout is None else max(0.0, timeout)
    deadline = time.monotonic() + limit
    while True:
        try:
            os.rename(src, dst)
            return
        except OSError as exc:
            winerr = getattr(exc, "winerror", None)
            if winerr not in _RENAME_BUSY_WINERRORS:
                raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            if _daemon_running():
                try:
                    _stop_daemon_for_change(task_exists)
                except InstallError:
                    pass  # 交给下一轮重试/超时后由调用方报 remove_failed
            time.sleep(min(STOP_POLL_SECONDS, remaining))


def _schedule_delete_on_reboot(path) -> bool:
    """MoveFileExW(MOVEFILE_DELAY_UNTIL_REBOOT): 登记下次启动时删除被外部占用的文件/目录。"""
    if not IS_WINDOWS:
        return False
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        move = k32.MoveFileExW
        move.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
        move.restype = ctypes.c_int
        return bool(move(os.fspath(path), None, _MOVEFILE_DELAY_UNTIL_REBOOT))
    except Exception:  # noqa: BLE001
        return False


def _dispose_path(item: Path, *, is_dir: bool) -> tuple[list[str], list[str]]:
    """删除单个文件/目录/链接本身; 失败登记重启删除或记 residual。"""
    deferred: list[str] = []
    residual: list[str] = []
    try:
        if is_dir:
            os.rmdir(item)
        else:
            os.remove(item)
    except OSError:
        if _schedule_delete_on_reboot(item):
            deferred.append(str(item))
        else:
            residual.append(str(item))
    return deferred, residual


def _link_is_dir(item: Path) -> bool:
    """目录联接用 RemoveDirectoryW(os.rmdir), 符号链接用 DeleteFileW(os.remove)(F6)。"""
    return hasattr(item, "is_junction") and item.is_junction()


def _discard_committed_path(path: Path) -> tuple[list[str], list[str]]:
    """清理已移出规范路径的退役物: 能删就删, 被占用的登记重启删除; 返回 (deferred, residual)。

    卸载提交点(删任务)之后调用: 这里的结果只影响残留报告, 不再影响卸载是否成立。
    显式不跟随递归: 先判链接/联接, 命中即按链接本身删除, 绝不 descend 到树外(F1/F5/F6)。
    每次 descend/dispose 前以 _physical_path_under 固定物理路径并在 enumerate 前后复核目录身份,
    防止真实节点被换成树外 junction 后 iterdir 越界(F22)。
    """
    deferred: list[str] = []
    residual: list[str] = []
    target = Path(path)
    if not _path_exists_or_link(target):
        return deferred, residual
    if _is_link_or_junction(target):
        d, r = _dispose_path(target, is_dir=_link_is_dir(target))
        deferred.extend(d)
        residual.extend(r)
        return deferred, residual

    def _delete_tree(node: Path) -> None:
        if _is_link_or_junction(node):
            # 链接/联接: 只核实父目录仍在 trash 根内, 按链接本身删除, 绝不跟随目标(F1/F2/F5/F6/F22)
            try:
                _physical_path_under(target, node.parent)
            except InstallError:
                residual.append(str(node))
                return
            d, r = _dispose_path(node, is_dir=_link_is_dir(node))
            deferred.extend(d)
            residual.extend(r)
            return
        try:
            _physical_path_under(target, node)
        except InstallError:
            residual.append(str(node))
            return
        identity = _win_open_dir_identity(node) if IS_WINDOWS else None
        if not node.is_dir():
            d, r = _dispose_path(node, is_dir=False)
            deferred.extend(d)
            residual.extend(r)
            return
        try:
            children = list(node.iterdir())
        except OSError:
            d, r = _dispose_path(node, is_dir=True)
            deferred.extend(d)
            residual.extend(r)
            return
        if identity is not None:
            try:
                if _win_open_dir_identity(node) != identity:
                    residual.append(str(node))
                    return
            except InstallError:
                residual.append(str(node))
                return
        for child in children:
            _delete_tree(child)
        try:
            _physical_path_under(target, node)
        except InstallError:
            residual.append(str(node))
            return
        d, r = _dispose_path(node, is_dir=True)
        deferred.extend(d)
        residual.extend(r)

    _delete_tree(target)
    return deferred, residual


def _uninstall_trash_prefixes() -> tuple[str, ...]:
    """卸载退役物命名前缀: 覆盖规范路径全集与自带运行时目录/清单。"""
    return (
        f".{RUNTIME_SUBDIR}.uninstalling.",
        f".{CURRENT_FILENAME}.uninstalling.",
        f".{VERSIONS_SUBDIR}.uninstalling.",
        f".{VERSION_FILENAME}.uninstalling.",
        f".{BUNDLED_PYTHON_SUBDIR}.uninstalling.",
        f".{BUNDLED_PYTHON_MANIFEST_FILENAME}.uninstalling.",
    )


def _sweep_stale_uninstall_trash(root: Path) -> tuple[list[str], list[str]]:
    """清理上次卸载中断遗留的退役物(隐藏前缀), 只清本模块自己的 uninstalling 命名。"""
    deferred: list[str] = []
    residual: list[str] = []
    prefixes = _uninstall_trash_prefixes()
    try:
        entries = list(root.iterdir())
    except OSError:
        return deferred, residual
    for entry in entries:
        if entry.name.startswith(prefixes):
            # 提权事务开头即清扫: 同名 junction/符号链接绝不交递归清理, 只按链接本身删除(F2)
            if _is_link_or_junction(entry):
                d, r = _dispose_path(entry, is_dir=_link_is_dir(entry))
                deferred.extend(d)
                residual.extend(r)
                continue
            d, r = _discard_committed_path(entry)
            deferred.extend(d)
            residual.extend(r)
    return deferred, residual


def _assert_tree_entries_safe(base: Path, *, recursive: bool = False) -> None:
    """预检目录树内无符号链接/联接, 不跟随重解析点; base 自身为链接即拒(F26)。

    提权侧递归下探前后钉住目录身份(FinalPath/卷号+文件索引)并核实物理路径仍在 base 内,
    闭合同一 TOCTOU 窗口(F22); OSError 归一为 unsafe_path(F3/F9/F13)。
    """
    if _is_link_or_junction(base):
        raise InstallError("unsafe_path", f"拒绝预检符号链接/联接根: {base}")
    if not base.is_dir():
        return
    pinned = IS_WINDOWS and _is_elevated()
    stack = [base]
    while stack:
        node = stack.pop()
        if node is not base:
            if _is_link_or_junction(node):
                raise InstallError("unsafe_path", f"拒绝删除目录树内的符号链接/联接: {node}")
            if pinned:
                _physical_path_under(base, node)
        identity = _win_open_dir_identity(node) if pinned else None
        try:
            children = list(node.iterdir())
        except OSError as exc:
            raise InstallError("unsafe_path", f"无法预检目录条目 {node}: {exc}") from exc
        if identity is not None:
            try:
                if _win_open_dir_identity(node) != identity:
                    raise InstallError("unsafe_path", f"目录在预检期间被替换: {node}")
            except InstallError as exc:
                raise InstallError("unsafe_path", f"目录在预检期间被替换: {node}") from exc
        for child in children:
            if _is_link_or_junction(child):
                raise InstallError("unsafe_path", f"拒绝删除目录树内的符号链接/联接: {child}")
            if recursive and child.is_dir():
                stack.append(child)


def _apply_adopt(payload: dict) -> dict:
    """提权侧 B1 可逆 rename 收养事务(§03/D14): 停旧 daemon -> 加固 versions ->
    rename runtime 到版本目录 -> 搬根 version.json -> 部署固定启动器 -> 写 current。
    全程在提权上下文执行(非提权父进程无权操作受 _RUNTIME_ACL_SDDL 保护的目录);
    任一步失败逆序回滚并复核旧扁平布局确已恢复, 回滚失败落 error/warning 并明确提示人工介入。
    """
    root = _payload_root(payload)
    old_name = _check_version_dir_name(payload.get("adopted_name"))
    runtime = runtime_dir(root)
    marker_path = version_path(root)
    versions = versions_dir(root)
    cur = current_path(root)
    target = version_dir(root, old_name)
    for path in (cur, versions, runtime, marker_path):
        if _is_link_or_junction(path):
            raise InstallError("corrupt_install", f"收养路径为符号链接或联接: {path}")
    marker = read_version_marker(root)
    if marker is None or not runtime.is_dir():
        raise InstallError("corrupt_install", "收养前旧扁平布局已变化(marker 或运行时缺失)")
    installed_files = _file_manifest(runtime)
    if installed_files != marker["files"] or REQUIRED_SOURCE_FILES - set(installed_files):
        raise InstallError("corrupt_install", "收养前旧扁平运行时与版本标识不一致")
    if version_dir_name(str(marker["runtime_version"]), marker["source_digest"]) != old_name:
        raise InstallError("corrupt_install", "收养目标版本目录名与旧版本标识不一致")
    if target.exists() or _is_link_or_junction(target):
        raise InstallError("corrupt_install", f"收养目标版本目录已存在: {target}")

    task_skipped = not IS_WINDOWS
    # F2/F16: 提权侧按实时任务面停 daemon, 覆盖 UAC 等待窗口内被任务拉起的情形
    live_task_exists = _task_state() == "present" if not task_skipped else False
    daemon_was_running = _daemon_running()
    stopped_daemon = False
    if payload.get("stop_daemon") and not task_skipped:
        if daemon_was_running or _daemon_running():
            _ensure_daemon_stopped(live_task_exists)
            stopped_daemon = True

    versions_created = False
    runtime_renamed = False
    marker_moved = False
    launcher_deployed = False
    current_written = False
    check_versions = None
    try:
        versions.mkdir(parents=True, exist_ok=True)
        versions_created = True
        # F14: 与 _deploy_version_dir 一致, 固定 versions 目录身份并在每次提权写/ACL/rename/删除前复核
        check_versions = _pinned_versions_guard(versions)
        check_versions()
        _apply_protected_acl(versions, _RUNTIME_ACL_SDDL)
        check_versions()
        _rename_with_retry(runtime, target, task_exists=live_task_exists)
        runtime_renamed = True
        check_versions()
        os.rename(marker_path, target / VERSION_FILENAME)
        marker_moved = True
        check_versions()
        _verify_version_dir_self(target, old_name)
        check_versions()
        _harden_tree_acl(versions, _RUNTIME_ACL_SDDL)
        check_versions()
        deploy_launcher(root)
        launcher_deployed = True
        check_versions()
        write_current(root, old_name)
        current_written = True
    except BaseException as original_exc:  # noqa: BLE001
        # F3: 逆序回滚每步显式收集失败, 不静默吞错
        rollback_errors: list[str] = []
        if current_written:
            try:
                cur.unlink()
            except OSError as exc:
                rollback_errors.append(f"删除 {cur}: {exc}")
        if launcher_deployed:
            try:
                if check_versions is not None:
                    check_versions()
                _remove_tree_under(root, runtime)
            except (InstallError, OSError) as exc:
                rollback_errors.append(f"删除 {runtime}: {exc}")
        if marker_moved:
            try:
                os.rename(target / VERSION_FILENAME, marker_path)
            except OSError as exc:
                rollback_errors.append(f"恢复 {marker_path}: {exc}")
        if runtime_renamed:
            try:
                if check_versions is not None:
                    check_versions()
                os.rename(target, runtime)
            except (InstallError, OSError) as exc:
                rollback_errors.append(f"恢复 {runtime}: {exc}")
        if versions_created:
            try:
                if check_versions is not None:
                    check_versions()
                versions.rmdir()
            except (InstallError, OSError) as exc:
                rollback_errors.append(f"删除 {versions}: {exc}")
        # F3: 复核旧扁平布局确已恢复(current/versions 清空, runtime + 根 version.json 就位)
        if cur.exists() or cur.is_symlink():
            rollback_errors.append(f"仍残留活动版本指针: {cur}")
        if versions.exists() or versions.is_symlink():
            rollback_errors.append(f"仍残留版本目录根: {versions}")
        if not runtime.is_dir() or _is_link_or_junction(runtime):
            rollback_errors.append(f"旧运行时目录未恢复: {runtime}")
        if not marker_path.is_file() or _is_link_or_junction(marker_path):
            rollback_errors.append(f"根版本标识未恢复: {marker_path}")
        # F13: 清单复核异常也收集进 rollback_errors, 绝不冲出 except 掩盖 original_exc
        try:
            restored_marker = read_version_marker(root) if marker_path.is_file() else None
            restored_files = _file_manifest(runtime) if runtime.is_dir() else None
        except (InstallError, OSError) as exc:
            rollback_errors.append(f"复核旧运行时内容失败: {exc}")
            restored_marker, restored_files = None, None
        if restored_marker is None or (restored_files is not None and restored_files != restored_marker["files"]):
            rollback_errors.append(f"旧运行时内容与根版本标识不一致: {runtime}")
        # F2: 按实际任务存在性恢复 daemon 运行态; 无任务托管的孤儿 daemon 明确登记告警
        if not task_skipped and (payload.get("daemon_was_running") or stopped_daemon) and not _daemon_running():
            if live_task_exists:
                try:
                    _start_task()
                except Exception as exc:  # noqa: BLE001
                    rollback_errors.append(f"重启计划任务 {TASK_NAME}: {exc}")
            else:
                rollback_errors.append("停掉的 daemon 无计划任务托管, 需人工重启")
        if rollback_errors:
            message = "B1 收养回滚不完整, 旧扁平布局未确认恢复: " + "; ".join(rollback_errors) + f"; 请手工核查 {root}"
            _write_warning_file(payload, ["B1 收养回滚未完成", *rollback_errors],
                                extra={"adopt_rollback_failed": rollback_errors})
            _write_error_file(payload, "adopt_rollback_failed", message)
            print(f"[WARN] {message}", file=sys.stderr)
            raise InstallError("adopt_rollback_failed", message) from original_exc
        raise
    # F15: 提权侧 daemon 停启事实经 warning 文件回传父进程, 覆盖 UAC 窗口内被任务拉起的情形
    _write_warning_file(payload, [], extra={
        "adopt_daemon_was_running": daemon_was_running,
        "adopt_daemon_stopped": stopped_daemon,
    })
    return {
        "adopted_name": old_name,
        "daemon_was_running": daemon_was_running,
        "daemon_stopped": stopped_daemon,
    }


def _apply_install(payload: dict) -> dict:
    """提权侧安装分派: B1 收养走 _apply_adopt, 版本目录走升级事务(_apply_install_tx)。

    旧扁平布局安装路径已随版本目录改造退役; 缺少合法 layout 的载荷一律 bad_payload。
    """
    layout = payload.get("layout")
    if layout == "adopt":
        return _apply_adopt(payload)
    if layout == "versioned":
        return _apply_install_tx(payload)
    raise InstallError("bad_payload", f"提权载荷 layout 非法: {layout!r}")


def _validate_purge_payload(payload: dict) -> tuple[Path | None, list[str]]:
    """先校验 purge 目标再动任何文件: 非法载荷不能等运行时都删了才报 bad_payload。"""
    if not payload.get("purge"):
        return None, []
    data_dir = payload.get("data_dir")
    if not isinstance(data_dir, str) or not data_dir.strip():
        raise InstallError("bad_payload", "提权载荷缺少数据目录")
    targets = payload.get("purge_targets") or []
    if not isinstance(targets, list):
        raise InstallError("bad_payload", "提权载荷 purge_targets 非法")
    checked: list[str] = []
    for name in targets:
        if name not in DATA_SUBDIRS:
            raise InstallError("bad_payload", f"提权载荷 purge 目标非法: {name!r}")
        checked.append(name)
    return _abspath(data_dir), checked


_CANONICAL_UNINSTALL_KEYS = ("runtime", "current", "versions", "marker")


def _canonical_uninstall_paths(root: Path) -> dict[str, Path]:
    """卸载规范路径全集: 固定启动器目录 + current 指针 + versions 树 + 旧扁平根 version.json。"""
    return {
        "runtime": runtime_dir(root),
        "current": current_path(root),
        "versions": versions_dir(root),
        "marker": version_path(root),
    }


def _verify_canonical_cleared(root: Path, removed: dict[str, bool] | None = None) -> None:
    """无条件复核规范路径全集全部清空(F8), 杜绝残留 <root>/runtime 触发下次 install 误判旧扁平布局走 B1。

    规范路径全集不属于 purge_data 的数据子目录范围, 因此不依赖初始 remove_* 快照:
    UAC/提权事务窗口内被重建的规范路径(如 runtime)同样必须被检出。
    """
    for key, path in _canonical_uninstall_paths(root).items():
        if _path_exists_or_link(path):
            raise InstallError("remove_failed", f"规范路径删除后仍存在({key}): {path}")


def _apply_uninstall(payload: dict) -> dict:
    """提权侧卸载: 停 daemon -> 退役 rename 规范路径全集 -> 删任务(提交点) -> 清理退役物。

    规范路径全集(D11/§04 contract-cleanup): 固定启动器目录 <root>/runtime、指针 <root>/current、
    版本目录树 <root>/versions、旧扁平根 <root>/version.json 与计划任务统一在同一提权事务内删除并复核清空。
    删除版本目录属卸载常规动作, 不受 purge_data 控制; purge_data 仍只清 sessions/jobs/logs 数据子目录。

    事务语义(参照 Windows 安装器的回滚 + 延迟删除):
    - 提交点(删任务)之前任一步失败都逆序回滚全部 rename 并恢复任务运行态, 已安装状态保持完整;
    - 提交点之后规范路径已全部移除, 退役物清理失败只登记 MOVEFILE_DELAY_UNTIL_REBOOT 重启后删除并显式回传,
      绝不留下 task=absent + 规范路径残留的半卸载态。
    """
    root = _payload_root(payload)
    if _is_link_or_junction(root):
        raise InstallError("unsafe_path", f"卸载安装根为符号链接或联接: {root}")
    purge_base, purge_names = _validate_purge_payload(payload)
    canonical = _canonical_uninstall_paths(root)
    remove_flags = {
        key: bool(payload.get(f"remove_{key}") and _path_exists_or_link(canonical[key]))
        for key in _CANONICAL_UNINSTALL_KEYS
    }
    delete_task = bool(payload.get("delete_task"))
    bundle_paths = {
        "python": bundled_python_dir(root),
        "python_json": bundled_python_manifest_path(root),
    }
    remove_bundle = {
        key: bool(payload.get(f"remove_{key}") and _path_exists_or_link(bundle_paths[key]))
        for key in bundle_paths
    }
    # 符号链接/联接拒绝必须先于停 daemon 且无条件生效: 悬空 junction 的 exists()/is_symlink() 均为 False(F12/F23)
    for key in _CANONICAL_UNINSTALL_KEYS:
        path = canonical[key]
        if _is_link_or_junction(path):
            raise InstallError("unsafe_path", f"拒绝删除符号链接/联接: {path}")
    for path in bundle_paths.values():
        if _is_link_or_junction(path):
            raise InstallError("unsafe_path", f"拒绝删除符号链接/联接: {path}")
    # versions/runtime/python 树内链接条目递归预检, 拒绝跟随删除提权范围外目标; OSError 归一为 unsafe_path(F3/F9/F13)
    if remove_flags["versions"]:
        _assert_tree_entries_safe(canonical["versions"], recursive=True)
    if remove_flags["runtime"]:
        _assert_tree_entries_safe(canonical["runtime"], recursive=True)
    if remove_bundle["python"]:
        _assert_tree_entries_safe(bundle_paths["python"], recursive=True)
    stopped_daemon = False
    if payload.get("stop_daemon") and IS_WINDOWS:
        if _daemon_running():
            _ensure_daemon_stopped(bool(payload.get("delete_task")))
            stopped_daemon = True

    suffix = f"{os.getpid()}.{time.time_ns()}"
    trash = {
        "runtime": root / f".{RUNTIME_SUBDIR}.uninstalling.{suffix}",
        "current": root / f".{CURRENT_FILENAME}.uninstalling.{suffix}",
        "versions": root / f".{VERSIONS_SUBDIR}.uninstalling.{suffix}",
        "marker": root / f".{VERSION_FILENAME}.uninstalling.{suffix}",
        "python": root / f".{BUNDLED_PYTHON_SUBDIR}.uninstalling.{suffix}",
        "python_json": root / f".{BUNDLED_PYTHON_MANIFEST_FILENAME}.uninstalling.{suffix}",
    }
    all_remove_order = list(_CANONICAL_UNINSTALL_KEYS) + ["python", "python_json"]
    all_paths = {**canonical, **bundle_paths}
    all_flags = {**remove_flags, **remove_bundle}
    moved: dict[str, bool] = {key: False for key in all_remove_order}
    task_removed = False
    # F3: 钉住 versions 目录身份; 与 _sweep_stale_uninstall_trash / _rename_with_retry 占用重试之间的
    # 窗口内每次提权操作/rename 前复核, rename 后复核 trash 非链接
    versions = canonical["versions"]
    check_versions = (
        _pinned_versions_guard(versions)
        if remove_flags["versions"] and versions.is_dir() and not _is_link_or_junction(versions)
        else None
    )

    def _check_canonical_safe() -> None:
        if check_versions is not None and not moved["versions"]:
            check_versions()
        for key in all_remove_order:
            if not moved[key] and _is_link_or_junction(all_paths[key]):
                raise InstallError("unsafe_path", f"拒绝删除符号链接/联接: {all_paths[key]}")

    _check_canonical_safe()
    # 先清上次中断遗留的退役物再生成本次后缀名, 避免把自己刚 rename 出的退役物当成陈旧残留重复清理
    stale_deferred, stale_residual = _sweep_stale_uninstall_trash(root)
    try:
        for key in all_remove_order:
            if not all_flags[key]:
                continue
            path = all_paths[key]
            _check_canonical_safe()
            if key in ("versions", "runtime", "python") and path.is_dir():
                _assert_tree_entries_safe(path, recursive=True)
            try:
                _rename_with_retry(path, trash[key], task_exists=delete_task)
            except OSError as exc:
                raise InstallError("remove_failed", f"删除失败 {path}: {exc}") from exc
            if _is_link_or_junction(trash[key]):
                raise InstallError("unsafe_path", f"退役物为符号链接/联接: {trash[key]}")
            moved[key] = True
        if delete_task:
            delete_exc: BaseException | None = None
            try:
                _delete_task()
            except BaseException as exc:  # noqa: BLE001
                delete_exc = exc
            state_after_delete = _task_state()
            if state_after_delete == "present":
                if delete_exc is not None:
                    raise delete_exc
                raise InstallError("task_delete_failed", f"计划任务 {TASK_NAME} 删除后复核仍存在, 卸载未完成")
            if state_after_delete != "absent":
                # 状态查询失败(unknown)不能当已删提交: 否则留下任务可能仍在但运行时/标识已移除的半卸载态
                if delete_exc is not None:
                    raise delete_exc
                raise InstallError(
                    "task_query_failed",
                    f"计划任务 {TASK_NAME} 删除后状态无法确认({state_after_delete}), 卸载未完成",
                )
            if delete_exc is not None:
                print(
                    f"[WARN] 删除计划任务命令报错但复核状态为 {state_after_delete}: {delete_exc}",
                    file=sys.stderr,
                )
            task_removed = True
    except BaseException:
        # 提交点之前失败: 逆序回滚全部 rename 并恢复任务运行态, 保持「已安装」完整
        rollback_errors: list[str] = []
        for key in reversed(all_remove_order):
            if moved[key]:
                try:
                    _rename_with_retry(trash[key], all_paths[key], task_exists=False)
                except OSError as exc:
                    rollback_errors.append(f"{trash[key]} -> {all_paths[key]}: {exc}")
        # F14: 提权侧在 UAC 窗口停掉的 daemon 也必须在回滚时恢复运行态, 不只看父进程快照
        if not task_removed and (payload.get("daemon_was_running") or stopped_daemon) and IS_WINDOWS:
            try:
                _start_task()
            except Exception:  # noqa: BLE001
                pass
        if rollback_errors:
            print(f"[WARN] 卸载回滚不完整: {'; '.join(rollback_errors)}", file=sys.stderr)
        raise

    # 已提交: 规范路径已全部移除, 下面只是退役物清理与可选数据清理
    deferred: list[str] = list(stale_deferred)
    residual: list[str] = list(stale_residual)
    for key in all_remove_order:
        if moved[key]:
            # 受保护退役目录先以 _DELETABLE_ACL_SDDL 回收 DACL 再整树删除(§03 C5);
            # 回收失败不中断提交后清理, 交 _discard_committed_path 如实登记 deferred/residual
            item = trash[key]
            if item.is_dir() and not _is_link_or_junction(item):
                try:
                    _harden_tree_acl(item, _DELETABLE_ACL_SDDL)
                except Exception:  # noqa: BLE001
                    pass
            d, r = _discard_committed_path(item)
            deferred.extend(d)
            residual.extend(r)
    # F4/F7/F8: 提交点之后的规范路径复核不再处于回滚 try 内: 复核失败绝不逆序回滚回已安装态,
    # 只按延迟删除/告警处理并保持卸载方向(task=absent + 不重启 daemon)
    try:
        _verify_canonical_cleared(root, remove_flags)
    except InstallError as exc:
        for path in _canonical_uninstall_paths(root).values():
            if _path_exists_or_link(path):
                if _schedule_delete_on_reboot(str(path)):
                    deferred.append(str(path))
                else:
                    residual.append(str(path))
        residue_warnings = [f"重启后删除: {p}" for p in deferred] + [f"未能删除: {p}" for p in residual]
        if residue_warnings:
            _write_warning_file(payload, residue_warnings, extra={
                "cleanup_deferred": deferred, "cleanup_residual": residual,
            })
            print(f"[WARN] 卸载后规范路径残留: {'; '.join(residue_warnings)}", file=sys.stderr)
        raise InstallError(
            "remove_failed",
            f"{exc}; 计划任务已删除, 规范路径残留已登记延迟删除/告警, 需人工核查",
        ) from exc
    # 提交点后复核自带运行时目录/清单确已移除(失败同样只登记延迟删除/残留, 不回滚已删任务)
    bundle_leftovers = [
        path for key, path in bundle_paths.items()
        if remove_bundle[key] and _path_exists_or_link(path)
    ]
    if bundle_leftovers:
        for path in bundle_leftovers:
            if _schedule_delete_on_reboot(str(path)):
                deferred.append(str(path))
            else:
                residual.append(str(path))
        leftovers_warnings = [f"重启后删除: {p}" for p in deferred] + [f"未能删除: {p}" for p in residual]
        _write_warning_file(payload, leftovers_warnings, extra={
            "cleanup_deferred": deferred, "cleanup_residual": residual,
        })
        raise InstallError(
            "remove_failed",
            f"自带运行时删除后仍存在: {[str(p) for p in bundle_leftovers]}; 任务已删除, 残留已登记延迟删除/告警",
        )
    purged: list[str] = []
    if purge_base is not None:
        for name in purge_names:
            target = purge_base / name
            if target.exists() or target.is_symlink():
                try:
                    _remove_tree_under(purge_base, target)
                except InstallError as exc:
                    raise InstallError(
                        exc.code, f"{exc} (计划任务/运行时/版本标识已移除, 仅数据清理未完成)"
                    ) from exc
                purged.append(str(target))
    # 提权侧只清理明确安装前缀残留(旧根锁/暂存/中断退役物)与本次已退役并复核的规范路径(F4 根清扫收敛):
    # 绝不清扫 <root> 下未知用户自建目录/文件(也不动 work/、数据子目录或 data_dir 子目录),
    # 保留的用户目录/文件经 root_kept_entries 与 root_removed=False 如实回报; root DACL 仅在 root 为空待删时回收。
    preserved_names = {work_dir(root).name, *DATA_SUBDIRS}
    host_leftover_prefixes = (STAGE_PREFIX,) + _uninstall_trash_prefixes()
    active_temp_files = {
        str(_abspath(p)) for p in (payload.get("error_path"), payload.get("warning_path"))
        if isinstance(p, str) and p.strip()
    }

    def _is_host_leftover(entry: Path) -> bool:
        if entry.name == LOCK_FILENAME:
            return True
        if entry.name in preserved_names:
            return False
        return entry.name.startswith(host_leftover_prefixes)

    try:
        if _is_link_or_junction(root):
            raise InstallError("unsafe_path", f"清理前安装根变为符号链接或联接: {root}")
        root_identity = _win_open_dir_identity(root) if (IS_WINDOWS and root.is_dir()) else None
        for entry in list(root.iterdir()):
            if not _is_host_leftover(entry):
                continue
            if str(_abspath(entry)) in active_temp_files:
                continue
            if _is_link_or_junction(entry):
                d, r = _dispose_path(entry, is_dir=_link_is_dir(entry))
            else:
                # 删除前即刻核对固定 root 身份与条目物理路径仍在固定 root 内; 校验失败跳过删除并记残留
                if root_identity is not None and _win_open_dir_identity(root) != root_identity:
                    if str(root) not in residual:
                        residual.append(str(root))
                    continue
                _physical_path_under(root, entry)
                if entry.is_dir():
                    try:
                        _harden_tree_acl(entry, _DELETABLE_ACL_SDDL)
                    except Exception:  # noqa: BLE001
                        pass
                d, r = _discard_committed_path(entry)
            deferred.extend(d)
            residual.extend(r)
        if root.is_dir() and not _is_link_or_junction(root) and not list(root.iterdir()):
            # 仅当根已空时回收根 DACL 再尝试 rmdir, 避免留下用户文件后反而剥夺用户对根的可访问性
            if root_identity is not None and _win_open_dir_identity(root) != root_identity:
                raise InstallError("unsafe_path", f"清理后根目录身份变化, 放弃删除根: {root}")
            if IS_WINDOWS:
                with contextlib.suppress(Exception):
                    _apply_protected_acl(root, _DELETABLE_ACL_SDDL)
            with contextlib.suppress(OSError):
                os.rmdir(root)
    except (OSError, InstallError):
        # 根目录 iterdir/身份校验异常不推翻已提交卸载, 记录到残留报告
        if str(root) not in residual and str(root) not in deferred:
            residual.append(str(root))

    warnings = [f"重启后删除: {p}" for p in deferred] + [f"未能删除: {p}" for p in residual]
    if warnings:
        _write_warning_file(payload, warnings, extra={
            "cleanup_deferred": deferred, "cleanup_residual": residual,
        })
    kept_entries: list[str] = []
    try:
        if root.is_dir() and not _is_link_or_junction(root):
            kept_entries = sorted(str(p) for p in root.iterdir())
    except OSError:
        kept_entries = []
    return {
        "task_removed": task_removed,
        "runtime_removed": moved["runtime"],
        "current_removed": moved["current"],
        "versions_removed": moved["versions"],
        "python_removed": moved["python"],
        "python_json_removed": moved["python_json"],
        "root_removed": not _path_exists_or_link(root),
        "root_kept_entries": kept_entries,
        # 新布局版本标识随版本目录内删除, 旧字段 marker_removed 语义保持「活动版本标识已移除」
        "marker_removed": moved["marker"] or moved["versions"],
        "purged_dirs": purged,
        "cleanup_deferred": deferred,
        "cleanup_residual": residual,
    }


def _apply_prepare_work(payload: dict) -> dict:
    """提权侧最小准备动作: 建 work/(及 data_dir == root 时数据子目录)并授 _WORK_ACL_SDDL, 不碰保护布局。"""
    root = _payload_root(payload)
    data_raw = payload.get("data_dir")
    if data_raw is not None and (not isinstance(data_raw, str) or not data_raw.strip()):
        raise InstallError("bad_payload", "prepare_work 载荷 data_dir 非法(必须为非空字符串)")
    user_sid = payload.get("user_sid")
    if user_sid is not None and (not isinstance(user_sid, str) or _SID_RE.fullmatch(user_sid.strip()) is None):
        raise InstallError("bad_payload", f"prepare_work 载荷 user_sid 非法: {user_sid!r}")
    data_dir = _abspath(data_raw) if isinstance(data_raw, str) else None
    _harden_work_dirs_acl(root, data_dir=data_dir, user_sid=user_sid)
    return {"work_dir": str(work_dir(root))}


def apply_payload(payload: dict) -> dict:
    """提权侧入口: 按 action 分发; 任何失败都抛 InstallError(调用方按 rc 判定)。"""
    action = payload.get("action")
    if action == "install":
        return _apply_install(payload)
    if action == "uninstall":
        return _apply_uninstall(payload)
    if action == "prepare_work":
        return _apply_prepare_work(payload)
    raise InstallError("bad_payload", f"提权载荷 action 不受支持: {action!r}")


def _write_error_file(payload: dict, code: str, message: str) -> None:
    """把失败细节写到父进程指定的 error_path; 独占创建, 目标已存在就不写(F15: 绝不跟随占位文件)。"""
    path = payload.get("error_path")
    if not isinstance(path, str) or not path.strip():
        return
    data = json.dumps({"code": code, "message": message}, ensure_ascii=False).encode("utf-8")
    try:
        _write_file_exclusive(Path(path), data)
    except InstallError:
        # 目标被预先占位(疑似硬链接抢占)时宁可不写细节: 父进程仍按 rc 判定, 细节仅作排障用
        pass


def _read_error_file(payload: dict) -> tuple[str, str]:
    path = payload.get("error_path")
    if not isinstance(path, str) or not path.strip():
        return "", ""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return "", ""
    if not isinstance(data, dict):
        return "", ""
    code = data.get("code")
    message = data.get("message")
    return (code if isinstance(code, str) else ""), (message if isinstance(message, str) else "")


def _apply_inprocess(payload: dict) -> dict:
    """已提权: 同一 payload 本进程直接执行, 失败也落错误文件供调用方读取。"""
    try:
        return apply_payload(payload)
    except InstallError as exc:
        _write_error_file(payload, exc.code, str(exc))
        raise
    except OSError as exc:
        _write_error_file(payload, "os_error", f"{type(exc).__name__}: {exc}")
        raise InstallError("os_error", f"{type(exc).__name__}: {exc}") from exc


def elevated_bootstrap_python(root) -> str:
    """Windows UAC 提权子进程解释器(§03 B2): 自带运行时可复用且 ACL 写保护已核验时才用它, 否则回退 sys.executable。

    仅在 _run_elevated_apply 的 Windows 分支调用; POSIX 无提权子进程, _run_elevated_apply 维持
    _apply_inprocess 不变。自带运行时已在盘、python.json 清单可核验(_bundled_python_reusable)且
    _bundled_acl_is_protected(root) 实测写保护通过时, 才用它跑后续 UAC apply; 否则一律回退当前
    sys.executable 绝对路径(由用户本次 UAC 弹窗确认), 行为等同 D13, 不把提权执行切到同样用户可写的
    自带解释器。root-acl 落地并通过双验证后自动切到自带解释器, 符合计划 §03 B2 最终目标。
    """
    if _bundled_python_reusable(root):
        try:
            if _bundled_acl_is_protected(root):
                return bundled_task_python(root)
        except (OSError, ValueError, AttributeError):
            pass
    return str(Path(os.path.abspath(os.fspath(sys.executable))))


def _run_elevated_apply(payload: dict) -> dict:
    """未提权: 起一次提权子进程执行同一 payload(唯一一次 UAC); 按 rc + 错误文件判定结果。"""
    if not IS_WINDOWS:
        return _apply_inprocess(payload)
    token = encode_payload(payload)
    root = payload.get("root") or str(_resolve_root(None, os.environ))
    args = [elevated_bootstrap_python(root), str(Path(__file__).resolve()), ELEVATED_APPLY_FLAG, token]
    rc, out = _run_elevated(args)
    if rc == _ERROR_CANCELLED:
        raise InstallError("uac_declined", "UAC 提权被取消, 未做任何改动; 可重新执行 `commands run host.install`")
    if rc != 0:
        code, message = _read_error_file(payload)
        detail = message or (out or "").strip() or f"退出码 {rc}"
        step_label = {
            "install": "提权安装步骤",
            "uninstall": "提权卸载步骤",
            "prepare_work": "提权准备工作目录步骤",
        }.get(str(payload.get("action") or ""), "提权执行步骤")
        raise InstallError(code or "elevate_failed", f"{step_label}失败(rc={rc}): {detail[:400]}")
    return {"runtime_changed": bool(payload.get("files")), "task_registered": bool((payload.get("xml") or "").strip())}


def _invoke_apply(payload: dict) -> dict:
    try:
        if _is_elevated():
            return _apply_inprocess(payload)
        return _run_elevated_apply(payload)
    finally:
        # F18: error_path 仅供本次提权失败回传细节(_run_elevated_apply 已读后抛错); 尽力清理防占位/残留
        error_raw = payload.get("error_path")
        if isinstance(error_raw, str) and error_raw.strip():
            try:
                Path(error_raw).unlink()
            except OSError:
                pass


def _safe_current_user_sid() -> str | None:
    """非提权父进程读取自己的用户 SID 供提权侧授 work DACL(防过肩 UAC 管理员令牌错认 SID)。"""
    if not IS_WINDOWS:
        return None
    try:
        sid = str(_current_user_sid_string() or "").strip()
    except OSError:
        return None
    return sid if _SID_RE.fullmatch(sid) else None


def _ensure_work_dir_for_lock(root: Path, data_dir: Path) -> None:
    """在拿 FileLock 之前保证非提权侧可建/写 <root>/work(及 work/.install.lock)。

    覆盖两种顺序(§03 C1): 加固前已存在(未加固 root 下非提权直接建 work/)与加固后全新装
    (root 已受保护 DACL 挡住非提权建目录 -> 委托最小 prepare_work 提权建目录并授专用 DACL)。
    正常可写路径不发起任何提权调用与 ACL 写入。
    """
    wdir = work_dir(root)
    if _is_link_or_junction(wdir):
        raise InstallError("unsafe_path", f"工作目录为符号链接或联接: {wdir}")

    def _try_prepare_local() -> None:
        wdir.mkdir(parents=True, exist_ok=True)
        lock_path = install_lock_path(root)
        if _is_link_or_junction(lock_path):
            raise InstallError("unsafe_path", f"安装锁文件为符号链接或联接: {lock_path}")
        fd = os.open(os.fspath(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)

    try:
        _try_prepare_local()
        return
    except OSError as first_exc:
        if not IS_WINDOWS:
            raise InstallError("mkdir_failed", f"无法准备非提权工作目录 {wdir}: {first_exc}") from first_exc
        try:
            _invoke_apply({
                "schema": PAYLOAD_SCHEMA,
                "action": "prepare_work",
                "root": str(root),
                "error_path": str(_error_path(root)),
                "data_dir": str(data_dir),
                "user_sid": _safe_current_user_sid(),
            })
        except InstallError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise InstallError("mkdir_failed", f"提权准备工作目录失败 {wdir}: {exc}") from exc
        try:
            _try_prepare_local()
        except OSError as exc:
            raise InstallError("mkdir_failed", f"提权授 DACL 后仍无法写工作目录 {wdir}: {exc}") from exc


def _stage_runtime_files(root: Path, source_manifest: dict) -> Path:
    """非提权侧只把源文件暂存到 <root>/work/ 下一份; 真正的校验与落地在提权侧(§03 C1 / F1)。"""
    wdir = work_dir(root)
    try:
        wdir.mkdir(parents=True, exist_ok=True)
        stage = wdir / f"{STAGE_PREFIX}{os.getpid()}.{time.time_ns()}"
        stage.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        raise InstallError("stage_failed", f"创建工作区暂存目录失败: {exc}") from exc
    src_dir = Path(source_manifest["source_dir"])
    try:
        for name in source_manifest["files"]:
            shutil.copyfile(src_dir / name, stage / name)
    except OSError as exc:
        shutil.rmtree(stage, ignore_errors=True)
        raise InstallError("stage_failed", f"暂存运行时文件失败: {exc}") from exc
    return stage


def _error_path(root: Path) -> Path:
    return work_dir(root) / f".install-error.{os.getpid()}.{time.time_ns()}.json"


def _warning_path(root: Path) -> Path:
    return work_dir(root) / f".install-warning.{os.getpid()}.{time.time_ns()}.json"


def _write_warning_file(payload: dict, warnings: list[str], extra: dict | None = None) -> None:
    """把非致命告警(如残留 .runtime.old.*)回传父进程; 独占创建, 占位不覆盖。"""
    path = payload.get("warning_path")
    if not isinstance(path, str) or not path.strip() or (not warnings and not extra):
        return
    data: dict = {"warnings": list(warnings)}
    if isinstance(extra, dict):
        data.update(extra)
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    try:
        _write_file_exclusive(Path(path), raw)
    except InstallError:
        pass  # 占位/失败不影响正确性: 告警仅作排障增强, 主流程已成功


def _read_warning_payload(payload: dict) -> dict:
    path = payload.get("warning_path")
    if not isinstance(path, str) or not path.strip():
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _read_warning_file(payload: dict) -> list[str]:
    data = _read_warning_payload(payload)
    items = data.get("warnings")
    if not isinstance(items, list):
        return []
    return [str(item) for item in items if isinstance(item, str)]


def _read_cleanup_lists(payload: dict) -> tuple[list[str], list[str]]:
    """读取卸载退役物清理结果: (已登记重启删除, 未能删除的残留)。"""
    data = _read_warning_payload(payload)

    def _items(key: str) -> list[str]:
        value = data.get(key)
        if not isinstance(value, list):
            return []
        return [str(item) for item in value if isinstance(item, str)]

    return _items("cleanup_deferred"), _items("cleanup_residual")


def _downgrade_error(previous_version: str) -> InstallError:
    """降级拒绝的唯一文案: B1 收养与 _install_tx_locked 共用, 避免口径分叉。"""
    return InstallError(
        "downgrade_refused",
        f"已安装版本 {previous_version} 高于当前源版本 {RUNTIME_VERSION}; 拒绝降级(确认要降级请加 --force)",
    )


# ------------------------------------------------------------------ 安装


def _is_versioned_layout(root: Path) -> bool:
    """新布局判据: 存在 current 指针或 versions/ 目录(含 B1 收养后形态与悬空重解析点)。

    悬空 current 符号链接 .exists() 为 False, 必须一并计入, 否则 inspect_install 会落入
    扁平分支读根 version.json, 掩盖损坏指针(F11)。
    """
    return any(
        p.exists() or _is_link_or_junction(p)
        for p in (current_path(root), versions_dir(root))
    )


def _is_flat_layout(root: Path) -> bool:
    """旧扁平布局判据: 无 current/versions 新布局, 且存在 runtime 目录或根 version.json。"""
    if _is_versioned_layout(root):
        return False
    return any(_path_exists_or_link(p) for p in (runtime_dir(root), version_path(root)))


def _versions_kept(root: Path) -> list[str]:
    """列出 versions/ 下格式合法且为真实目录的版本名(供 status/uninstall 增量契约字段)。"""
    versions = versions_dir(root)
    if _is_link_or_junction(versions) or not versions.is_dir():
        return []
    try:
        return sorted(
            entry.name for entry in versions.iterdir()
            if _VERSION_DIR_RE.fullmatch(entry.name) is not None
            and entry.is_dir() and not _is_link_or_junction(entry)
        )
    except OSError:
        return []


def _adopt_flat_layout_locked(root: Path, source_version: tuple, *, force: bool) -> dict | None:
    """B1 可逆 rename 收养父进程侧(§03/D14, 全程 rename 可逆、零委托)。

    父进程只做非提权校验(旧根 version.json + 磁盘文件/digest 自洽、降级守卫、链接拒绝)、
    尽力预停 daemon，再构造 layout=adopt 载荷交 _invoke_apply 提权侧(_apply_adopt)执行
    ACL 加固、rename、搬 marker、部署启动器、写 current 与逆序回滚；父进程事后复核新布局落地。
    新鲜安装(无 runtime 且无根 marker)返回 None(no-op)。
    """
    runtime = runtime_dir(root)
    marker_path = version_path(root)
    versions = versions_dir(root)
    cur = current_path(root)
    # 新布局关键路径若为符号链接/联接, 绝不误判为扁平后覆盖
    for path in (cur, versions):
        if _is_link_or_junction(path):
            raise InstallError("corrupt_install", f"新布局路径为符号链接或联接: {path}")
    if _is_link_or_junction(runtime):
        raise InstallError("unsafe_path", f"拒绝收养符号链接/联接运行时: {runtime}")
    if _is_link_or_junction(marker_path):
        raise InstallError("corrupt_install", f"版本标识为符号链接或联接: {marker_path}")
    marker = read_version_marker(root)
    if marker is None:
        if runtime.exists():
            # 全新安装/迁移回滚可能残留纯固定启动器目录(无根 marker), 由后续事务核验/重部署
            if runtime.is_dir() and not _is_link_or_junction(runtime):
                entries = [p.name for p in runtime.iterdir()]
                if entries == [LAUNCHER_FILENAME]:
                    try:
                        if _sha256_file(runtime / LAUNCHER_FILENAME) == LAUNCHER_SHA256:
                            return None
                    except OSError:
                        pass
            raise InstallError(
                "corrupt_install",
                f"运行时目录已存在但缺少版本标识 {marker_path}: {runtime}; 请先清理或运行 host.uninstall",
            )
        return None  # 新鲜安装: 无旧扁平布局可收养
    if not runtime.is_dir():
        raise InstallError("corrupt_install", f"版本标识存在但运行时目录缺失: {runtime}")
    installed_files = _file_manifest(runtime)
    if installed_files != marker["files"]:
        raise InstallError("corrupt_install", f"旧扁平运行时文件与版本标识不一致: {runtime}")
    missing = REQUIRED_SOURCE_FILES - set(installed_files)
    if missing:
        raise InstallError("corrupt_install", f"旧扁平运行时缺少必需脚本: {', '.join(sorted(missing))}")
    previous_version = str(marker["runtime_version"])
    installed_version = _version_tuple(previous_version)
    if installed_version > source_version and not force:
        raise _downgrade_error(previous_version)
    old_name = version_dir_name(previous_version, marker["source_digest"])
    target = version_dir(root, old_name)
    if target.exists() or _is_link_or_junction(target):
        raise InstallError("corrupt_install", f"收养目标版本目录已存在: {target}")

    task_skipped = not IS_WINDOWS
    task_state = "unsupported" if task_skipped else _require_task_state("迁移")
    task_exists = task_state == "present"
    daemon_was_running = _daemon_running()
    # F2: 非提权父进程尽力预停(Medium IL 无权结束 High IL daemon 时失败不在此判死,
    # 由提权载荷 stop_daemon 恒 true 再停 + UAC 窗口后在线复核); 停不掉交提权侧。
    prestopped = False
    if daemon_was_running and not task_skipped:
        prestopped = _try_stop_daemon_for_change(task_exists)

    error_path = _error_path(root)
    warning_path = _warning_path(root)
    payload = {
        "schema": PAYLOAD_SCHEMA,
        "action": "install",
        "layout": "adopt",
        "root": str(root),
        "error_path": str(error_path),
        "warning_path": str(warning_path),
        "adopted_name": old_name,
        "stop_daemon": not task_skipped,
        "task_exists": task_exists,
        "daemon_was_running": daemon_was_running,
    }
    try:
        _invoke_apply(payload)
        adopt_report = _read_warning_payload(payload)
        adopt_warnings = adopt_report.get("warnings") or []
        if adopt_warnings:
            print(f"[WARN] B1 收养告警: {', '.join(str(x) for x in adopt_warnings)}", file=sys.stderr)
    finally:
        for temp_path in (error_path, warning_path):
            try:
                temp_path.unlink()
            except OSError:
                pass
    # 父进程复核新布局落地: current 指向基线、根 version.json 已迁入版本目录、固定启动器完整
    if read_current(root) != old_name:
        raise InstallError("corrupt_install", f"B1 收养后活动版本指针未指向基线 {old_name}")
    if marker_path.exists() or marker_path.is_symlink():
        raise InstallError("corrupt_install", f"B1 收养后根版本标识仍残留: {marker_path}")
    verify_launcher(root)
    return {
        "adopted_name": old_name,
        "previous_version": previous_version,
        "daemon_was_running": daemon_was_running,
        "daemon_prestopped": prestopped,
        "task_state": task_state,
        "elevated_daemon_was_running": bool(adopt_report.get("adopt_daemon_was_running")),
        "elevated_daemon_stopped": bool(adopt_report.get("adopt_daemon_stopped")),
    }


def install(install_root=None, *, source_dir=None, environ=None, force: bool = False) -> dict:
    """安装/升级/幂等重装宿主转发运行时与计划任务; 返回结果摘要 dict。

    全程单一安装锁内分派(无委托): 旧扁平安装先经 B1 可逆 rename 收养(_adopt_flat_layout_locked),
    再统一走 §03 版本目录升级事务(_install_tx_locked); 新布局与新鲜安装直接走该事务。
    """
    env = os.environ if environ is None else environ
    root = _resolve_root(install_root, env)
    data_dir = effective_data_dir(root, env)
    source_manifest = build_source_manifest(source_dir)
    source_version = _version_tuple(RUNTIME_VERSION)
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise InstallError("mkdir_failed", f"无法创建安装目录 {root}: {exc}") from exc
    _ensure_work_dir_for_lock(root, data_dir)
    lock = host_state.FileLock(install_lock_path(root), timeout=INSTALL_LOCK_TIMEOUT_SECONDS)
    try:
        with lock.locked():
            adopt = _adopt_flat_layout_locked(root, source_version, force=force) if _is_flat_layout(root) else None
            result = _install_tx_locked(root, data_dir, source_manifest, source_version, environ=env, force=force)
            if adopt is not None:
                # F4/F15: 保留 B1 收养的父子停启历史与基线事实, 含 UAC 窗口内提权侧实测 daemon
                elevated_was_running = bool(adopt.get("elevated_daemon_was_running"))
                elevated_stopped = bool(adopt.get("elevated_daemon_stopped"))
                result["adopted_name"] = adopt["adopted_name"]
                result["adopt_task_state"] = adopt["task_state"]
                result["daemon_was_running"] = bool(
                    adopt["daemon_was_running"] or elevated_was_running or result["daemon_was_running"])
                result["daemon_stopped"] = bool(
                    adopt["daemon_was_running"] or elevated_was_running or elevated_stopped or result["daemon_stopped"])
            return result
    except host_state.StateError as exc:
        if getattr(exc, "code", None) == "lock_timeout":
            raise InstallError("lock_timeout", f"另一个安装/卸载进程正在操作 {root}: {exc}") from exc
        raise InstallError(getattr(exc, "code", "state_error"), str(exc)) from exc


# ------------------------------------------------------------------ 版本目录升级事务(D7/D10, install-tx)


def _health_window_params() -> tuple[float, float, float]:
    """健康窗口参数: 有界默认常量, 环境变量覆写须有限且 <= 上界(保守不缩短, F7/F23/F30)。"""
    window = HEALTH_WINDOW_SECONDS
    raw = os.environ.get(HEALTH_WINDOW_ENV)
    if raw is not None:
        try:
            candidate = float(raw)
        except ValueError:
            candidate = window
        if math.isfinite(candidate) and 0 < candidate <= HEALTH_WINDOW_MAX_SECONDS:
            window = candidate
    start_timeout = max(window + HEALTH_WINDOW_MARGIN_SECONDS, HEALTH_START_TIMEOUT_SECONDS)
    assert _health_worst_case(window) < ELEVATE_TIMEOUT_SECONDS  # F30: 最坏预算恒定低于提权超时
    return window, HEALTH_POLL_SECONDS, start_timeout


def _probe_session_root(data_dir: Path) -> Path:
    """固定探针根为 data_dir/sessions/.install-health-probe(§03 C1), 拒绝符号链接/联接与越界(F29/F31)。

    放在 sessions/ 内使非提权侧可借 sessions/ 专用 DACL 进入; 绝不落在已加固的根直接子目录上。
    """
    sessions = Path(data_dir) / "sessions"
    if _is_link_or_junction(sessions):
        raise InstallError("unsafe_path", f"探针会话目录 sessions 为符号链接或联接: {sessions}")
    probe = sessions / ".install-health-probe"
    if _is_link_or_junction(probe):
        raise InstallError("unsafe_path", f"探针根为符号链接或联接: {probe}")
    commands = probe / ".commands"
    if _is_link_or_junction(commands):
        raise InstallError("unsafe_path", f"探针根 .commands 为符号链接或联接: {commands}")
    try:
        probe.mkdir(parents=True, exist_ok=True)
        if _is_link_or_junction(probe):
            raise InstallError("unsafe_path", f"探针根为符号链接或联接: {probe}")
        commands.mkdir(parents=True, exist_ok=True)
        if _is_link_or_junction(commands):
            raise InstallError("unsafe_path", f"探针根 .commands 为符号链接或联接: {commands}")
        base_real = os.path.normcase(os.path.realpath(os.fspath(data_dir)))
        probe_real = os.path.normcase(os.path.realpath(os.fspath(commands)))
        if not probe_real.startswith(base_real + os.sep):
            raise InstallError("unsafe_path", f"探针根越出 data_dir: {probe_real}")
    except OSError as exc:
        raise InstallError("unsafe_path", f"创建探针根失败 {probe}: {exc}") from exc
    return probe


def _health_status_token(data_dir: Path) -> tuple[str, str]:
    """安装期以每次唯一 session_id 建立专用探针会话, 返回 (token, session_id)(F3/F31)。

    不吞异常: 探针会话建立失败(含 root_mismatch/链接越界)显式上抛, 由 _health_probe 归一为
    pipe_unavailable 并带上真实原因; 调用方须在 finally 用 _health_end_session 吊销会话。
    """
    try:
        probe_root = _probe_session_root(data_dir)
        sid = _HEALTH_PROBE_SESSION_ID_PREFIX + uuid.uuid4().hex
        rec = host_state.SessionStore(data_dir).ensure_session(probe_root, sid)
        return str(rec["token"]), sid
    except InstallError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise InstallError("probe_session_failed", f"建立健康探针会话失败: {exc}") from exc


def _health_end_session(data_dir: Path, session_id: str) -> None:
    """健康判据结束后吊销探针会话, 避免会话泄漏(F31); 吊销失败不影响主流程。"""
    if not session_id:
        return
    try:
        host_state.SessionStore(data_dir).end_session(session_id, reason="host-install-health-probe")
    except Exception:  # noqa: BLE001
        pass


def _health_probe(root: Path, data_dir: Path, *, token: str = "") -> dict:
    """提权侧管道握手 _control("status"): 核验对端服务端 High IL + 进程身份, 回读版本(防伪 F13/F2)。

    同用户 Medium IL 进程无法伪造 High IL 管道服务端, 也无法让 status 回读 PID 与服务端 PID 不一致;
    把服务端创建时间并入响应供稳定窗口识别 PID 复用(F10)。任何异常归一为 ok=False。
    """
    peer: dict = {}

    def _guard_peer(conn) -> None:
        identity = host_protocol.pipe_server_identity(conn)
        if identity["integrity_level"] < 0x3000:  # SECURITY_MANDATORY_HIGH_RID
            raise host_protocol.ProtocolError(
                "pipe_peer_untrusted",
                f"管道服务端完整性级别不足(0x{identity['integrity_level']:x}), 拒绝作为健康判据",
            )
        peer.update(identity)

    own_sid = ""
    try:
        if not token:
            token, own_sid = _health_status_token(data_dir)
        if not token:
            return {"ok": False, "code": "pipe_unavailable", "message": "无法建立健康探针会话"}
        resp = host_client.control("status", allow_start=False, token=token, on_connect=_guard_peer)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "code": "pipe_unavailable", "message": str(exc)}
    finally:
        if own_sid:
            _health_end_session(data_dir, own_sid)
    if not isinstance(resp, dict):
        return {"ok": False, "code": "bad_response"}
    if peer:
        if resp.get("daemon_pid") != peer["pid"]:
            return {"ok": False, "code": "pipe_peer_mismatch", "message": "status 回读 PID 与管道服务端不一致"}
        resp = dict(resp)
        resp["daemon_created"] = peer["creation_time"]
        resp["daemon_integrity_level"] = peer["integrity_level"]
    return resp


def _await_health(root: Path, data_dir: Path, *, expected_version: str, expected_protocol: int,
                  window: float, poll: float, start_timeout: float) -> dict:
    """健康判据(§03 5): 首次握手 + 有界稳定窗口内同一 daemon 实例(PID + 创建时间)无崩溃重启。

    两阶段计时(F6): 先用 start_timeout 等首次健康握手, 成功后另起 window 计时且保证 start_timeout
    为 window 预留余量; 超时/版本不符/窗口内实例身份抖动(含 PID 复用)抛 InstallError("health_check_failed")。
    """
    start_deadline = time.monotonic() + max(0.0, start_timeout)
    overall_deadline = start_deadline + window + HEALTH_WINDOW_MARGIN_SECONDS
    stable_identity: tuple | None = None
    window_deadline: float | None = None
    last: dict = {"ok": False, "code": "pipe_unavailable", "message": "尚未握手"}
    token, sid = _health_status_token(data_dir)
    try:
        while True:
            resp = _health_probe(root, data_dir, token=token)
            last = resp if isinstance(resp, dict) else {"ok": False, "code": "bad_response"}
            ok = (
                last.get("ok") is True
                and last.get("runtime_version") == expected_version
                and last.get("protocol_version") == expected_protocol
            )
            pid = last.get("daemon_pid")
            created = last.get("daemon_created")
            # 实例身份: PID + 进程创建时间; 无创建时间时退化为 PID(测试桩兼容), PID 复用时组合键变化
            identity = (pid, created) if isinstance(pid, int) and pid > 0 else None
            now = time.monotonic()
            if ok and identity is not None:
                if stable_identity is None or identity != stable_identity:
                    stable_identity = identity
                    window_deadline = now + window
                elif window_deadline is not None and now >= window_deadline:
                    return last
            else:
                stable_identity = None
                window_deadline = None
            if window_deadline is None and now >= start_deadline:
                raise InstallError(
                    "health_check_failed",
                    f"新版守护进程健康握手失败(期望 runtime_version={expected_version}/"
                    f"protocol_version={expected_protocol}); 最后响应: {str(last)[:300]}",
                )
            if now >= overall_deadline:
                raise InstallError(
                    "health_check_failed",
                    f"新版守护进程在健康窗口 {window:.1f}s 内发生崩溃重启或进程身份不稳定, 拒绝提交",
                )
            bound = window_deadline if window_deadline is not None else start_deadline
            time.sleep(min(poll, max(0.0, min(bound, overall_deadline) - now)))
    finally:
        _health_end_session(data_dir, sid)


def _deploy_version_dir(root: Path, staged_dir: Path, files: dict, name: str, spec: dict,
                        *, now: str, installed_at: str, data_dir: Path, task_signature: str) -> Path:
    """提权侧部署不可变版本目录 <root>/versions/<name>/: stage -> 加固 ACL -> 独占写文件 ->
    写自带 version.json -> 自洽校验 -> 原子 rename。旧 daemon 仍运行、不受影响。
    """
    _check_version_dir_name(name)
    ver, digest8 = _VERSION_DIR_RE.fullmatch(name).groups()
    versions = versions_dir(root)
    try:
        versions.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise InstallError("mkdir_failed", f"无法创建版本目录根 {versions}: {exc}") from exc
    if _is_link_or_junction(versions):
        raise InstallError("unsafe_path", f"版本目录根为符号链接或联接: {versions}")
    # F12: 固定 versions 目录句柄身份, 后续每次提权写/改 ACL/重命名/删除前复核
    check_versions = _pinned_versions_guard(versions)
    # F15/F26/F32: versions 容器自身也加固, 紧邻复核后再写保护性 ACL
    check_versions()
    _apply_protected_acl(versions, _RUNTIME_ACL_SDDL)
    target = version_dir(root, name)
    if _is_link_or_junction(target):
        raise InstallError("unsafe_path", f"目标版本目录为符号链接或联接: {target}")
    # 读取暂存文件并逐文件校验 sha256, 同步构造 _file_manifest 形态的 files 清单
    source_files: dict = {}
    payload_data: dict = {}
    for fname in sorted(files):
        try:
            data = (Path(staged_dir) / fname).read_bytes()
        except OSError as exc:
            raise InstallError("copy_read_failed", f"读取暂存运行时失败 {fname}: {exc}") from exc
        digest = _sha256_bytes(data)
        if digest != files[fname]:
            raise InstallError("copy_verify_failed", f"运行时文件 sha256 校验失败: {fname}")
        source_files[fname] = {"sha256": digest, "size": len(data)}
        payload_data[fname] = data
    digest = _manifest_digest(source_files)
    if digest[:8] != digest8:
        raise InstallError("bad_payload", f"版本目录名与目标 digest 不一致: {name}")
    source_manifest = {
        "schema": MANIFEST_SCHEMA,
        "runtime_version": ver,
        "protocol_version": PROTOCOL_VERSION,
        "files": source_files,
        "digest": digest,
        "source_dir": str(staged_dir),
    }
    # 同名目标已存在且自洽时复用(幂等重装/失败重试); F5: 比较完整 marker 的 files 字段 + source_digest
    if target.is_dir():
        existing = None
        reuse = False
        try:
            if (_verify_version_dir_self(target, name)["files"] == source_manifest["files"]):
                existing = _parse_version_marker(target / VERSION_FILENAME)
                reuse = existing is not None and existing["source_digest"] == source_manifest["digest"]
        except InstallError:
            reuse = False
        if reuse:
            # 复用目标可能是上次任务变更升级失败留下的旧 marker: 对齐本次 spec 与签名, 避免残留空签名/旧任务
            desired_task = _marker_task_fields(spec)
            if existing.get("task") != desired_task or existing.get("task_signature") != task_signature:
                _update_version_marker_task(root, name, desired_task, task_signature)
            return target
    check_versions()
    stage = versions / f".{STAGE_PREFIX}version.{name}.{os.getpid()}.{time.time_ns()}"
    backup = None
    stage.mkdir(parents=True, exist_ok=False)
    try:
        check_versions()
        _harden_tree_acl(stage, _RUNTIME_ACL_SDDL)
        for fname in sorted(payload_data):
            check_versions()
            _write_file_exclusive(stage / fname, payload_data[fname])
        check_versions()
        _write_marker(stage, source_manifest, spec, now=now, installed_at=installed_at,
                      data_dir=data_dir, task_signature=task_signature)
        check_versions()
        _apply_protected_acl(stage / VERSION_FILENAME, _RUNTIME_ACL_SDDL)
        check_versions()
        _verify_version_dir_self(stage, name)
        if target.exists():
            check_versions()
            backup = versions / f".{STAGE_PREFIX}version-old.{name}.{os.getpid()}.{time.time_ns()}"
            os.rename(target, backup)
        check_versions()
        try:
            os.rename(stage, target)
        except BaseException:
            if backup is not None and backup.exists() and not target.exists():
                check_versions()
                try:
                    os.rename(backup, target)
                except OSError as restore_exc:
                    # F11: 恢复失败时把 backup 路径写入异常消息, 供人工恢复
                    raise InstallError(
                        "version_deploy_failed",
                        f"部署版本目录失败 {name}: 恢复旧版本目录 {backup} 失败: {restore_exc}",
                    ) from restore_exc
            raise
        if backup is not None:
            check_versions()
            shutil.rmtree(backup, ignore_errors=True)
    except InstallError:
        # F27: 异常清理递归删 stage 前同样复核 versions 身份与 stage 非链接且位于 versions 内
        if stage.exists():
            try:
                check_versions()
                _remove_tree_under(versions, stage)
            except InstallError:
                pass  # 身份已变或 stage 为链接: 放弃删除, 保留现场不越界删除
        raise
    except OSError as exc:
        if stage.exists():
            try:
                check_versions()
                _remove_tree_under(versions, stage)
            except InstallError:
                pass
        raise InstallError("version_deploy_failed", f"部署版本目录失败 {name}: {exc}") from exc
    return target


def _cleanup_old_versions(root: Path, keep: set[str]) -> tuple[list[str], list[str]]:
    """提交点后清理更早的版本目录(只保留 keep 集合, D4); 清理失败复用 MoveFileExW 延迟删除。

    F14: 延迟删除前重新核验 versions 句柄身份与 entry 非链接且 realpath 位于 versions 内,
    杜绝按可替换父路径登记越界删除。
    """
    versions = versions_dir(root)
    deferred: list[str] = []
    residual: list[str] = []
    try:
        if not versions.is_dir():
            return deferred, residual
        check_versions = _pinned_versions_guard(versions)
        entries = sorted(versions.iterdir(), key=lambda p: p.name)
    except (OSError, InstallError):
        return deferred, residual
    for entry in entries:
        if entry.name in keep or _VERSION_DIR_RE.fullmatch(entry.name) is None:
            continue
        if entry.is_symlink() or getattr(entry, "is_junction", lambda: False)():
            residual.append(str(entry))
            continue
        try:
            check_versions()
            _remove_tree_under(versions, entry)
        except InstallError:
            try:
                check_versions()
                if _is_link_or_junction(entry) or not host_state.is_within_root(versions, entry):
                    raise InstallError("unsafe_path", f"延迟删除目标越界或为链接: {entry}")
                # F28: 解析 FinalPath/realpath 固定物理目录并核实仍在 versions 固定身份内, 不按可替换父路径登记
                verified = _physical_path_under_versions(versions, entry)
                if _schedule_delete_on_reboot(verified):
                    deferred.append(verified)
                else:
                    residual.append(verified)
            except InstallError as exc:
                residual.append(str(entry))
    return deferred, residual


def _update_version_marker_task(root: Path, name: str, task: dict, task_signature: str) -> None:
    """任务签名/任务定义变更确认后回写活动版本 marker 的任务字段(不改动不可变运行时文件)。

    F12/F14: 写前按 versions 固定身份复核目标版本目录/marker 非符号链接或联接且仍在 versions 内。
    """
    _check_version_dir_name(name)
    versions = versions_dir(root)
    if _is_link_or_junction(versions):
        raise InstallError("unsafe_path", f"版本目录根为符号链接或联接: {versions}")
    check_versions = _pinned_versions_guard(versions)
    check_versions()
    target_dir = version_dir(root, name)
    if _is_link_or_junction(target_dir):
        raise InstallError("unsafe_path", f"目标版本目录为符号链接或联接: {target_dir}")
    marker_path = target_dir / VERSION_FILENAME
    if _is_link_or_junction(marker_path):
        raise InstallError("unsafe_path", f"版本标识为符号链接或联接: {marker_path}")
    marker = _parse_version_marker(marker_path)
    if marker is None:
        raise InstallError("corrupt_install", f"活动版本标识缺失: {marker_path}")
    marker["task"] = _marker_task_fields(task)
    marker["task_signature"] = task_signature
    marker["updated_at"] = _now_iso()
    try:
        check_versions()
        host_state.atomic_write_json(marker_path, marker)
        check_versions()
        _apply_protected_acl(marker_path, _RUNTIME_ACL_SDDL)
    except InstallError as exc:
        if exc.code == "unsafe_path":
            raise
        raise InstallError("marker_write_failed", f"更新版本标识任务信息失败 {marker_path}: {exc}") from exc
    except Exception as exc:  # noqa: BLE001
        raise InstallError("marker_write_failed", f"更新版本标识任务信息失败 {marker_path}: {exc}") from exc


def _apply_install_tx(payload: dict) -> dict:
    """提权侧版本目录安装事务(顺序铁律 §03 C-4 a-e):

    a 停旧 daemon + 部署新版本目录/固定启动器/自带 python(受保护 ACL 随部署就位);
    b 固化 work/ 与数据子目录(仅 data_dir == <root>)专用 DACL, 再固化 python/<root> 等保护 DACL;
    c 立即 DACL 回读 + 非提权写/改名/改 DACL 实测双验证(失败即中止, 绝不注册新任务或动旧任务定义);
    d 通过后注册/确认任务 -> 切 current -> 启新 daemon -> High IL 健康检查;
    e 全过后原子回写 marker 与 task_signature。
    d/e 失败回滚恢复原任务定义(或注销本次新注册任务)与旧 current/拉起旧 daemon,
    <root> 保护 DACL 不回退; 回滚失败收集落 warning, 绝不掩盖原始异常或伪造成功。
    """
    root = _payload_root(payload)
    files = _payload_files(payload)
    python_base_prefix = _payload_python_base_prefix(payload)
    staged = _payload_stage_dir(root, payload) if files else None
    # F1: 仅任务变更(runtime_changed=False)时 payload.files 为空, 不部署、不切指针、不做版本健康握手
    runtime_changed = bool(files)
    new_name = _check_version_dir_name(payload.get("version_name"))
    old_name_raw = payload.get("previous_name") or ""
    old_name = _check_version_dir_name(old_name_raw) if old_name_raw else ""
    xml_text = payload.get("xml") or ""
    if not isinstance(xml_text, str):
        raise InstallError("bad_payload", "提权载荷 xml 非法")
    user_sid = payload.get("user_sid")
    if user_sid is not None and (not isinstance(user_sid, str) or _SID_RE.fullmatch(user_sid.strip()) is None):
        raise InstallError("bad_payload", f"提权载荷 user_sid 非法: {user_sid!r}")
    task_skipped = not IS_WINDOWS
    data_dir = _abspath(payload.get("data_dir") or effective_data_dir(root, os.environ))
    window, poll, start_timeout = _health_window_params()
    now = _now_iso()
    installed_at = payload.get("installed_at") or now
    task_signature = str(payload.get("task_signature") or "")
    # F16: had_task_before 走 _require_task_state 口径, unknown(查询失败/超时)直接 task_query_failed 中止,
    # 绝不把查询失败当 absent 去覆盖注册并在回滚时注销原本存在的计划任务
    had_task_before = bool(not task_skipped and _require_task_state("安装事务采集任务状态") == "present")

    expected_version = ""
    expected_protocol = 0
    task_spec = payload.get("task") if isinstance(payload.get("task"), dict) else None
    # 任务变更时初始版本标识先留空签名, 只有注册确认后才回写真实 task_signature(与旧契约一致)
    initial_signature = "" if xml_text.strip() else task_signature

    stop_attempted = False
    pointer_switched = False
    task_registered_by_tx = False
    previous_task_xml: str | None = None
    marker_snapshot_path: Path | None = None
    marker_bytes_before: bytes | None = None
    acl_write_probe_value = "skipped_posix"
    acl_verified_flag = False
    warnings: list[str] = []

    try:
        # ---------------- a: 停旧 daemon + 部署新版本与自带 python ----------------
        if payload.get("stop_daemon") and IS_WINDOWS:
            stop_attempted = True
            # F16: 用提权上下文实时任务面, 不用 UAC 弹窗前父进程采集的 task_exists 快照
            live_task_exists = _task_state() == "present"
            _ensure_daemon_stopped(live_task_exists)
            if _daemon_running():
                raise InstallError("daemon_running", "停旧 daemon 后仍有守护进程残留, 拒绝进入部署/启新任务")
        if runtime_changed:
            marker_spec = task_spec if task_spec is not None else _task_definition(root, data_dir)
            new_dir = _deploy_version_dir(
                root, staged, files, new_name, marker_spec,
                now=now, installed_at=installed_at, data_dir=data_dir, task_signature=initial_signature,
            )
            marker = _parse_version_marker(new_dir / VERSION_FILENAME)
            expected_version = marker["runtime_version"]
            expected_protocol = marker["protocol_version"]
            # 固定薄启动器随版本目录部署; deploy_launcher 内部只固化 current/versions(不提前收 <root>)
            deploy_launcher(root)
        # 部署自带运行时(优先用已部署受保护版本目录的 host_*.py 做自检脚本, 不取 work/ 下代码)
        bundle_scripts_dir = Path(__file__).resolve().parent
        active_for_bundle = new_name if runtime_changed else old_name
        if active_for_bundle:
            candidate_dir = version_dir(root, active_for_bundle)
            if candidate_dir.is_dir() and not _is_link_or_junction(candidate_dir):
                bundle_scripts_dir = candidate_dir
        _deploy_bundled_runtime(
            root, python_base_prefix, scripts_dir=bundle_scripts_dir, is_windows=IS_WINDOWS,
        )

        # ---------------- b: 固化 work/数据子目录 DACL 与 <root>/python 保护 DACL ----------------
        if IS_WINDOWS:
            legacy_lock = root / LOCK_FILENAME
            if _path_exists_or_link(legacy_lock):
                if _is_link_or_junction(legacy_lock):
                    raise InstallError("unsafe_path", f"旧根锁文件为符号链接或联接: {legacy_lock}")
                try:
                    legacy_lock.unlink()
                except OSError as exc:
                    warnings.append(f"旧安装锁 {legacy_lock} 清理未完成(不影响 work/ 新锁): {exc}")
        harden_layout_acl(root, data_dir=data_dir, user_sid=user_sid, include_root=True)

        # ---------------- c: DACL 回读 + 非提权写实测双验证(未过绝不注册任务/动旧任务定义) ----------------
        if IS_WINDOWS:
            acl_report = _verify_acl_protection(root)
            acl_write_probe_value = str(acl_report.get("write_probe") or "")
            acl_verified_flag = bool(acl_report.get("acl_verified"))
            if acl_write_probe_value == _ACL_WRITE_PROBE_DEGRADED:
                warnings.append(f"ACL 写实测回退回读等价判据: {_ACL_WRITE_PROBE_DEGRADED}")

        # ---------------- d: 注册/确认任务 -> 切 current -> 启新 daemon -> High IL 健康检查 ----------------
        state = "unsupported" if task_skipped else _task_state()
        if xml_text.strip() and not task_skipped:
            previous_task_xml = _query_task_xml() if had_task_before else None
            if had_task_before and (not previous_task_xml or not previous_task_xml.strip()):
                # F6: 有旧任务却无法快照其 XML 时绝不先覆盖再盲滚; 在注册前 fail-closed 保留原任务定义
                raise InstallError(
                    "task_register_failed",
                    f"无法导出既有计划任务 {TASK_NAME} 的 XML 快照, 拒绝覆盖无法恢复的原任务定义",
                )
            _register_task_xml(xml_text)
            task_registered_by_tx = True
            state = _task_state()
            if state == "absent":
                raise InstallError(
                    "task_register_failed",
                    f"计划任务 {TASK_NAME} 注册后复核仍未找到; 运行时已部署, 请重跑 `commands run host.install`",
                )
        if runtime_changed:
            try:
                write_current(root, new_name)
            except InstallError as exc:
                raise InstallError("pointer_switch_failed", f"切换活动版本指针失败: {exc}") from exc
            pointer_switched = True
        if not task_skipped:
            started = _start_task()
            if not started:
                raise InstallError("daemon_start_failed", f"启动计划任务 {TASK_NAME} 失败")
            if runtime_changed:
                _await_health(
                    root, data_dir, expected_version=expected_version, expected_protocol=expected_protocol,
                    window=window, poll=poll, start_timeout=start_timeout,
                )

        # ---------------- e: 全过后原子落 marker 与 task_signature ----------------
        # legacy-migrate(§03 D): Windows 注册确认后回写; 此外 marker task/签名尚未对齐目标 spec 时
        # (含 POSIX task_skipped=True 只回写 marker 不注册任务、仅 bundle 修复顺带纠偏)也回写;
        # 已对齐时零写入, 保持幂等不刷 marker mtime/字节。
        if task_spec is not None and task_signature:
            active_name = new_name if runtime_changed else old_name
            if active_name:
                state_ok = (state == "unsupported") if task_skipped else (state in ("present", "unknown"))
                marker_written_for_registration = bool(xml_text.strip() and not task_skipped)
                if state_ok:
                    candidate_marker_path = version_dir(root, active_name) / VERSION_FILENAME
                    current_marker = (
                        _parse_version_marker(candidate_marker_path)
                        if candidate_marker_path.is_file() else None
                    )
                    needs_marker_sync = current_marker is not None and (
                        _marker_task_fields(current_marker["task"]) != _marker_task_fields(task_spec)
                        or str(current_marker.get("task_signature") or "") != task_signature
                    )
                    if marker_written_for_registration or needs_marker_sync:
                        marker_snapshot_path = candidate_marker_path
                        if marker_snapshot_path.is_file():
                            try:
                                marker_bytes_before = marker_snapshot_path.read_bytes()
                            except OSError:
                                marker_bytes_before = None
                        _update_version_marker_task(root, active_name, task_spec, task_signature)
    except BaseException:  # noqa: BLE001
        rollback_errors: list[str] = []
        # 1) 恢复原任务定义或注销本次新注册任务(仅本次确实注册成功才动; a/b/c 失败绝不碰任务定义)
        if task_registered_by_tx:
            if had_task_before and previous_task_xml:
                try:
                    _register_task_xml(previous_task_xml)
                except Exception as restore_exc:  # noqa: BLE001
                    rollback_errors.append(f"恢复原任务定义失败: {restore_exc}")
            elif not had_task_before:
                try:
                    _delete_task()
                except Exception as delete_exc:  # noqa: BLE001
                    rollback_errors.append(f"注销本次新注册任务失败: {delete_exc}")
        # 2) 回切/清除 current(回切失败不顶替原始异常); <root> 保护 DACL 故意不回退
        if runtime_changed:
            if old_name:
                if pointer_switched:
                    try:
                        write_current(root, old_name)
                    except Exception as restore_exc:  # noqa: BLE001
                        rollback_errors.append(f"回切活动版本指针失败: {restore_exc}")
            else:
                # 全新安装失败(previous_name 空): 回退指针与本次部署的固定启动器, 不留半安装态
                try:
                    cur = current_path(root)
                    if cur.exists() and not _is_link_or_junction(cur):
                        cur.unlink()
                    elif _is_link_or_junction(cur):
                        rollback_errors.append(f"活动版本指针为链接, 拒绝直接删除: {cur}")
                except OSError as remove_exc:
                    rollback_errors.append(f"删除 current 失败: {remove_exc}")
                launcher_dir = runtime_dir(root)
                if launcher_dir.is_dir() and not _is_link_or_junction(launcher_dir):
                    try:
                        _remove_tree_under(root, launcher_dir)
                    except (InstallError, OSError) as remove_exc:
                        rollback_errors.append(f"删除启动器目录失败: {remove_exc}")
        # 3) 若 e 已改动 marker 则恢复事务前字节(签名保持 initial_signature 口径)
        if marker_snapshot_path is not None and marker_bytes_before is not None:
            try:
                host_state.atomic_write_bytes(
                    marker_snapshot_path, marker_bytes_before,
                    before_replace=(
                        (lambda tmp: _apply_protected_acl(tmp, _RUNTIME_ACL_SDDL)) if IS_WINDOWS else None
                    ),
                )
            except Exception as restore_exc:  # noqa: BLE001
                rollback_errors.append(f"恢复版本标识 marker 失败: {restore_exc}")
        # 4) 拉起旧 daemon(恢复运行态); <root> DACL 保持加固不回退
        if not task_skipped and stop_attempted:
            try:
                # F17: _start_task 在 schtasks /Run 非 0 时返回 False 而不抛异常, 必须显式检查返回值
                if not _start_task():
                    rollback_errors.append("回滚重启旧 daemon 失败(schtasks /Run 未成功)")
            except Exception as start_exc:  # noqa: BLE001
                rollback_errors.append(f"回滚重启旧 daemon 失败: {start_exc}")
        if rollback_errors:
            _write_warning_file(
                payload, [f"安装事务回滚不完整: {err}" for err in rollback_errors],
                extra={"rollback_errors": rollback_errors, "acl_write_probe": acl_write_probe_value},
            )
            print(f"[WARN] 安装事务回滚不完整: {'; '.join(rollback_errors)}", file=sys.stderr)
        raise

    # ---- 提交点 = e 通过; 此后才删除更早版本目录(保留当前 + 前 1 版, D4)
    deferred, residual = ([], [])
    if runtime_changed:
        keep = {new_name}
        if old_name:
            keep.add(old_name)
        deferred, residual = _cleanup_old_versions(root, keep)
    warnings += [f"旧版本目录已登记重启后删除: {p}" for p in deferred]
    warnings += [f"旧版本目录删除失败需手工清理: {p}" for p in residual]
    _write_warning_file(payload, warnings, extra={
        "cleanup_deferred": deferred,
        "cleanup_residual": residual,
        "acl_write_probe": acl_write_probe_value,
        "acl_verified": acl_verified_flag,
    })
    if deferred or residual:
        print(f"[WARN] 旧版本目录清理未完成, 残留需手工清理: {', '.join(warnings)}", file=sys.stderr)
    return {
        "version_changed": runtime_changed,
        "active_version": new_name if runtime_changed else old_name,
        "previous_version": old_name,
        "cleanup_deferred": deferred,
        "cleanup_residual": residual,
        "acl_verified": acl_verified_flag,
        "acl_write_probe": acl_write_probe_value,
    }


def _install_tx_locked(root: Path, data_dir: Path, source_manifest: dict, source_version: tuple,
                       *, environ=None, force: bool) -> dict:
    """新布局下的安装/升级/幂等重装编排(§03 时序); 无 current 指针时按全新安装处理。"""
    env = os.environ if environ is None else environ
    # F11: 悬空 current/versions 重解析点 .exists() 为 False, 不能当全新安装覆盖; 先拒 corrupt_install
    cur = current_path(root)
    vers = versions_dir(root)
    if _is_link_or_junction(cur):
        raise InstallError("corrupt_install", f"活动版本指针为符号链接或联接: {cur}")
    if _is_link_or_junction(vers):
        raise InstallError("corrupt_install", f"版本目录根为符号链接或联接: {vers}")
    if cur.exists():
        verify_launcher(root)
        active = resolve_active_version(root)
        old_name = active["name"]
        old_marker = active["marker"]
        previous_version = str(old_marker["runtime_version"])
        installed_version = _version_tuple(previous_version)
        if installed_version > source_version and not force:
            raise _downgrade_error(previous_version)
        installed_files = _file_manifest(active["version_dir"])
    else:
        active = None
        old_name = ""
        old_marker = {}
        previous_version = None
        installed_files = {}

    new_name = version_dir_name(RUNTIME_VERSION, source_manifest["digest"])
    spec = _task_definition(root, data_dir)
    task_skipped = not IS_WINDOWS
    task_state = "unsupported" if task_skipped else _require_task_state("安装")
    task_exists = task_state == "present"
    marker_sig = str(old_marker.get("task_signature") or "")
    # legacy-migrate(§03 D): 以 marker task spec 与目标 spec(含 bundled_task_python)及 task_signature
    # 双重比对识别旧装(uv base_prefix 绝对路径或裸命令名)与「command 非自带但签名恰好等于目标签名」的
    # 部分重合态; 同版本幂等路径同样触发纠偏。POSIX 不发 XML(task_changed 仍 False), 仅靠
    # marker_needs_sync 进入 apply 回写 marker task 与 task_signature, task_skipped 保持 True。
    marker_task_raw = old_marker.get("task") if isinstance(old_marker.get("task"), dict) else {}
    desired_task = _marker_task_fields(spec)
    marker_needs_sync = (
        _marker_task_fields(marker_task_raw) != desired_task or marker_sig != spec["signature"]
    )
    # F4: 非 Windows/task_skipped 时照搬旧扁平路径置 task_changed=False, 不发 XML
    task_changed = False if task_skipped else ((not task_exists) or marker_needs_sync)
    runtime_changed = not (
        old_name == new_name
        and previous_version == RUNTIME_VERSION
        and old_marker.get("protocol_version") == PROTOCOL_VERSION
        and old_marker["files"] == source_manifest["files"]
        and installed_files == source_manifest["files"]
    )

    # 1 部署新版本目录不触碰旧版本目录/固定启动器/current, 故旧 daemon 全程可继续运行;
    # 停旧 daemon 排在 2 切指针之后, 由提权侧事务体(_apply_install_tx)按 §03 时序执行。
    daemon_was_running = _daemon_running()
    # 自带运行时缺失/损坏/版本不一致时即便宿主脚本未变也需走 apply 事务补齐(D7)
    bundle_needs_deploy = not _bundled_python_reusable(root)
    # 顺序铁律 c: 升级侧若发现 <root>/python DACL 尚未达到 _bundled_acl_is_protected 口径,
    # 即便版本与任务未变也需走一次提权事务完成 b/c 双验证(POSIX 短路不调 _bundled_acl_is_protected)。
    acl_needs_harden = bool(IS_WINDOWS and not _bundled_acl_is_protected(root))
    need_apply = bool(runtime_changed or task_changed or marker_needs_sync or bundle_needs_deploy or acl_needs_harden)
    # F35: 提权侧在 runtime_changed / task_changed / bundle / ACL 变更时都会先停旧再启新; 父侧口径对齐。
    stop_for_change = bool(not task_skipped and need_apply)
    stopped = bool(stop_for_change and daemon_was_running)
    residuals: list[str] = []
    acl_write_probe = ""

    if need_apply:
        stage = _stage_runtime_files(root, source_manifest) if runtime_changed else None
        error_path = _error_path(root)
        warning_path = _warning_path(root)
        payload = {
            "schema": PAYLOAD_SCHEMA,
            "action": "install",
            "layout": "versioned",
            "root": str(root),
            "error_path": str(error_path),
            "warning_path": str(warning_path),
            "files": (
                {name: meta["sha256"] for name, meta in source_manifest["files"].items()}
                if runtime_changed else {}
            ),
            "staged_dir": str(stage) if stage is not None else "",
            "version_name": new_name,
            # F2: 始终携带当前活动版本; 仅任务变更时回退不得误删 current 指针
            "previous_name": old_name,
            "xml": build_task_xml(spec) if task_changed else "",
            # Windows 任务签名待注册确认后由提权侧回写 marker; POSIX 跳过任务注册不写 XML,
            # 但 marker 同样落目标 task spec 的 task_signature 供状态/签名一致口径使用(§03 D legacy-migrate)
            "task_signature": spec["signature"],
            "task": {
                "name": spec["name"],
                "user": spec["user"],
                "command": spec["command"],
                "arguments": spec["arguments"],
                "script": spec["script"],
                "data_dir": spec["data_dir"],
                "working_dir": spec["working_dir"],
            },
            "installed_at": old_marker.get("installed_at") or _now_iso(),
            "data_dir": str(data_dir),
            # 自带运行时只读源 = 本次安装进程的 sys.base_prefix 实路径(Windows 提权侧直读, 不经 work/)
            "python_base_prefix": str(Path(sys.base_prefix).resolve()),
            "stop_daemon": stop_for_change,
            "task_exists": task_exists,
            "user_sid": _safe_current_user_sid(),
        }
        try:
            _invoke_apply(payload)
            warn_data = _read_warning_payload(payload)
            residuals = [str(x) for x in (warn_data.get("cleanup_deferred") or []) if isinstance(x, str)]
            residuals += [str(x) for x in (warn_data.get("cleanup_residual") or []) if isinstance(x, str)]
            acl_write_probe = str(warn_data.get("acl_write_probe") or "")
            if acl_write_probe == _ACL_WRITE_PROBE_DEGRADED:
                print(
                    f"[WARN] 当前环境不支持构造 Medium IL 令牌, ACL 写实测回退到回读等价判据({_ACL_WRITE_PROBE_DEGRADED})",
                    file=sys.stderr,
                )
        finally:
            if stage is not None:
                shutil.rmtree(stage, ignore_errors=True)
            for temp_path in (error_path, warning_path):
                try:
                    temp_path.unlink()
                except OSError:
                    pass

    state_after = "unsupported" if task_skipped else _task_state()
    if task_changed and state_after == "absent":
        raise InstallError(
            "task_register_failed",
            f"计划任务 {TASK_NAME} 注册后复核仍未找到; 运行时已部署, 请重跑 `commands run host.install`",
        )
    task_registered = bool(task_changed and state_after in ("present", "unknown"))
    running = _daemon_running()
    attempted = False
    started = False
    if stop_for_change:
        # F35: 提权侧已按 4 启新(仅任务变更亦然), 如实反映停启; 未拉起时尽力补启一次
        attempted = True
        started = running
        if not started and state_after != "absent":
            started = _start_task()
            running = started
    elif not task_skipped and state_after != "absent" and not running:
        attempted = True
        started = _start_task()
        running = started
    if attempted and not started:
        running = _daemon_running()
    acl_verified_value = _bundled_interpreter_acl_verified(root, spec["command"])
    return {
        "install_root": str(root),
        "runtime_dir": str(runtime_dir(root)),
        "data_dir": str(data_dir),
        "runtime_version": RUNTIME_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "previous_version": previous_version,
        "runtime_changed": runtime_changed,
        "task_name": TASK_NAME,
        "task_state": state_after,
        "task_exists": state_after == "present",
        "task_changed": task_changed,
        "task_registered": task_registered,
        "task_skipped": task_skipped,
        "task_skip_reason": "unsupported_os" if task_skipped else "",
        "daemon_was_running": daemon_was_running,
        "daemon_stopped": stopped,
        "daemon_start_attempted": attempted,
        "daemon_started": started,
        "daemon_running": running,
        "interpreter_warning": interpreter_warning(
            spec["command"], env,
            elevated_task=not task_skipped,
            acl_verified=acl_verified_value,
        ),
        "acl_verified": acl_verified_value,
        "acl_write_probe": acl_write_probe,
        "source_digest": source_manifest["digest"],
        "runtime_backup_residual": residuals,
    }


# ------------------------------------------------------------------ 卸载


def uninstall(install_root=None, *, environ=None, purge_data: bool = False) -> dict:
    """移除计划任务与规范路径全集(固定启动器目录/指针/全部版本目录/根标识); 默认保留数据目录,
    purge_data=True 才清理已知数据子目录(sessions/jobs/logs)。

    委托卸载路径已随 migration 退役, 统一在单一安装锁内走 _uninstall_locked; 根缺失走 F18 兜底。
    删除版本目录属卸载常规动作, 不受 purge_data 控制。
    """
    env = os.environ if environ is None else environ
    root = _resolve_root(install_root, env)
    if not root.exists():
        return _uninstall_without_root(root, env, purge_data=purge_data)
    _ensure_work_dir_for_lock(root, effective_data_dir(root, env))
    lock = host_state.FileLock(install_lock_path(root), timeout=INSTALL_LOCK_TIMEOUT_SECONDS)
    try:
        with lock.locked():
            return _uninstall_locked(root, env, purge_data=purge_data)
    except host_state.StateError as exc:
        if getattr(exc, "code", None) == "lock_timeout":
            raise InstallError("lock_timeout", f"另一个安装/卸载进程正在操作 {root}: {exc}") from exc
        raise InstallError(getattr(exc, "code", "state_error"), str(exc)) from exc


def _uninstall_without_root(root: Path, env, *, purge_data: bool) -> dict:
    """安装根已被手工删掉: 仍要核查/删除计划任务, 否则留下指向不存在运行时的孤儿任务(F18)。

    没有安装目录就没有锁可拿, 但删任务本身不需要锁; 查询失败时把 task_state 报 unknown 并给提示,
    不再合成一个假的 absent。--purge-data 在这条路径上要么确实无事可做(数据目录就是安装根本身),
    要么无法确认归属而明确拒绝, 不静默吞掉。
    """
    data_dir = effective_data_dir(root, env)
    root_abs = _abspath(root)
    if purge_data and data_dir != root_abs:
        raise InstallError(
            "purge_refused",
            f"安装根不存在且没有版本标识可确认数据目录归属, 拒绝清理根外数据目录: {data_dir}",
        )
    result = {
        "install_root": str(root),
        "runtime_dir": str(runtime_dir(root)),
        "data_dir": str(data_dir),
        "runtime_removed": False,
        "current_removed": False,
        "versions_removed": False,
        "python_removed": False,
        "python_json_removed": False,
        "root_removed": True,
        "root_kept_entries": [],
        "marker_removed": False,
        "active_version": None,
        "versions_kept": [],
        "task_name": TASK_NAME,
        "task_state": "unsupported" if not IS_WINDOWS else "unknown",
        "task_removed": False,
        "data_state": "missing" if purge_data else "preserved",
        "purged_dirs": [],
        "marker_error": None,
        "root_missing": True,
        "task_note": "",
    }
    if not IS_WINDOWS:
        return result
    state = _task_state()
    result["task_state"] = state
    if state == "present":
        _delete_task()
        after = _task_state()
        result["task_state"] = after
        result["task_removed"] = after == "absent"
        if after == "present":
            raise InstallError("task_delete_failed", f"计划任务 {TASK_NAME} 删除后复核仍存在, 卸载未完成")
    elif state == "unknown":
        result["task_note"] = f"计划任务 {TASK_NAME} 状态未能确认(查询失败), 未做删除; 请手工核查"
    return result


def _uninstall_locked(root: Path, env, *, purge_data: bool) -> dict:
    """父进程侧卸载编排: 新布局走 resolver 读活动版本 marker, 旧扁平布局兼容读根 version.json。

    统一构造规范路径全集载荷交提权侧 _apply_uninstall 事务删除并复核清空, 不依赖 purge_data 删版本目录。
    """
    canonical = _canonical_uninstall_paths(root)
    runtime, cur, versions, marker_path = (
        canonical["runtime"], canonical["current"], canonical["versions"], canonical["marker"]
    )
    versioned = _is_versioned_layout(root)
    marker = None
    marker_error = None
    active_version = None
    kept: list[str] = []
    if versioned:
        try:
            active = resolve_active_version(root)
            marker = active["marker"]
            active_version = active["name"]
        except InstallError as exc:
            marker_error = str(exc)
        kept = _versions_kept(root)
    elif _is_flat_layout(root):
        # 旧扁平安装尚未收养: 诚实读取根 version.json, 走正常卸载而非误判 corrupt
        try:
            marker = read_version_marker(root)
        except InstallError as exc:
            marker_error = str(exc)

    data_dir = effective_data_dir(root, env)
    if marker is not None:
        marker_data_dir = marker.get("data_dir")
        if isinstance(marker_data_dir, str) and marker_data_dir.strip():
            data_dir = _abspath(marker_data_dir)
    elif purge_data and data_dir != _abspath(root):
        raise InstallError(
            "purge_refused",
            f"缺少有效版本标识, 无法确认数据目录归属, 拒绝清理根外数据目录: {data_dir}",
        )

    py_dir = bundled_python_dir(root)
    py_json = bundled_python_manifest_path(root)
    # 符号链接/联接拒绝必须先于停 daemon 且无条件生效: 悬空 junction 的 exists()/is_symlink() 均为 False(F12/F24)
    for path in (runtime, cur, versions, marker_path, py_dir, py_json):
        if _is_link_or_junction(path):
            raise InstallError("unsafe_path", f"拒绝删除符号链接/联接: {path}")
    # versions 与自带 python/ 目录内链接条目预检(均先于停 daemon); iterdir 的 OSError 归一为 unsafe_path
    _assert_tree_entries_safe(versions, recursive=False)
    _assert_tree_entries_safe(py_dir, recursive=True)

    task_skipped = not IS_WINDOWS
    task_state = "unsupported" if task_skipped else _require_task_state("卸载")
    daemon_was_running = False
    if not task_skipped:
        daemon_was_running = _daemon_running()
        if daemon_was_running:
            # 非提权父进程对 High IL daemon 往往无权结束: 尽力预停, 停不掉交由提权载荷内再停
            _try_stop_daemon_for_change(task_state == "present")

    remove_flags = {
        key: _path_exists_or_link(path)
        for key, path in canonical.items()
    }
    remove_python = _path_exists_or_link(py_dir)
    remove_python_json = _path_exists_or_link(py_json)
    delete_task = (not task_skipped) and task_state == "present"
    purge_targets = []
    if purge_data:
        purge_targets = [
            name for name in DATA_SUBDIRS if (data_dir / name).exists() or (data_dir / name).is_symlink()
        ]

    cleanup_deferred: list[str] = []
    cleanup_residual: list[str] = []
    if delete_task or any(remove_flags.values()) or remove_python or remove_python_json or purge_targets:
        error_path = _error_path(root)
        warning_path = _warning_path(root)
        payload = {
            "schema": PAYLOAD_SCHEMA,
            "action": "uninstall",
            "root": str(root),
            "error_path": str(error_path),
            "warning_path": str(warning_path),
            "delete_task": delete_task,
            "remove_runtime": remove_flags["runtime"],
            "remove_current": remove_flags["current"],
            "remove_versions": remove_flags["versions"],
            "remove_marker": remove_flags["marker"],
            "remove_python": remove_python,
            "remove_python_json": remove_python_json,
            "purge": bool(purge_targets),
            "data_dir": str(data_dir),
            "purge_targets": purge_targets,
            # 提权侧在真正改文件前再停一次 daemon: 消除 UAC 等待窗口内任务被 RestartOnFailure 拉起的竞态
            "stop_daemon": not task_skipped,
            "daemon_was_running": daemon_was_running,
        }
        try:
            _invoke_apply(payload)
            cleanup_deferred, cleanup_residual = _read_cleanup_lists(payload)
            if cleanup_deferred:
                print(f"[WARN] 卸载退役物已登记重启后删除: {', '.join(cleanup_deferred)}")
            if cleanup_residual:
                print(f"[WARN] 卸载残留未能删除, 需手工清理: {', '.join(cleanup_residual)}")
        except InstallError as exc:
            # F25: 提交点后复核失败等异常路径上提权侧已写 warning_path, 父侧在 finally 删除前回读并合并
            cleanup_deferred, cleanup_residual = _read_cleanup_lists(payload)
            detail = []
            if cleanup_deferred:
                detail.append(f"重启后删除: {', '.join(cleanup_deferred)}")
            if cleanup_residual:
                detail.append(f"未能删除: {', '.join(cleanup_residual)}")
            if detail:
                note = "; ".join(detail)
                print(f"[WARN] 卸载残留明细: {note}")
                raise InstallError(exc.code, f"{exc} ({note})") from exc
            raise
        finally:
            for temp_path in (error_path, warning_path):
                try:
                    temp_path.unlink()
                except OSError:
                    pass

    state_after = "unsupported" if task_skipped else _task_state()
    if delete_task and state_after == "present":
        raise InstallError("task_delete_failed", f"计划任务 {TASK_NAME} 删除后复核仍存在, 卸载未完成")
    _verify_canonical_cleared(root, remove_flags)
    purged_dirs = [str(data_dir / name) for name in purge_targets if not (data_dir / name).exists()]
    if purge_data and purge_targets and len(purged_dirs) != len(purge_targets):
        raise InstallError("remove_failed", f"数据子目录清理不完整: {data_dir}")

    return {
        "install_root": str(root),
        "runtime_dir": str(runtime),
        "data_dir": str(data_dir),
        "runtime_removed": remove_flags["runtime"],
        "current_removed": remove_flags["current"],
        "versions_removed": remove_flags["versions"],
        "python_removed": bool(remove_python and not _path_exists_or_link(py_dir)),
        "python_json_removed": bool(remove_python_json and not _path_exists_or_link(py_json)),
        "root_removed": not _path_exists_or_link(root),
        "root_kept_entries": (
            sorted(str(p) for p in root.iterdir())
            if root.is_dir() and not _is_link_or_junction(root) else []
        ),
        "marker_removed": remove_flags["marker"] or remove_flags["versions"],
        "active_version": active_version,
        "versions_kept": kept,
        "task_name": TASK_NAME,
        "task_state": state_after,
        "task_removed": bool(delete_task and state_after == "absent"),
        "data_state": "purged" if purge_targets else "preserved",
        "purged_dirs": purged_dirs,
        "cleanup_deferred": cleanup_deferred,
        "cleanup_residual": cleanup_residual,
        "marker_error": marker_error,
    }


# ------------------------------------------------------------------ 状态检查


def inspect_install(install_root=None, *, environ=None, check_task: bool = True) -> dict:
    """只读检查安装状态: 运行时/版本标识/是否与当前源一致/计划任务状态与解释器。

    对外契约向后兼容(D11): 旧字段照旧输出, 其中 runtime_dir 解释为「当前活动版本目录的 runtime」;
    新布局经统一 resolver 读活动版本 marker, 并增量补 active_version/versions_kept/layout 可选字段;
    旧扁平安装(尚未 B1 收养)兼容读根 version.json 给出诚实状态, 不误判 corrupt。
    """
    env = os.environ if environ is None else environ
    root = _resolve_root(install_root, env)
    data_dir = effective_data_dir(root, env)
    versioned = _is_versioned_layout(root)
    flat = _is_flat_layout(root)
    layout = "versioned" if versioned else ("flat" if flat else "missing")
    runtime = runtime_dir(root)
    result = {
        "install_root": str(root),
        "runtime_dir": str(runtime),
        "data_dir": str(data_dir),
        "source_version": RUNTIME_VERSION,
        "source_protocol_version": PROTOCOL_VERSION,
        "installed": False,
        "version": None,
        "installed_protocol_version": None,
        "installed_at": None,
        "updated_at": None,
        "runtime_state": "missing",
        "runtime_current": False,
        "error": None,
        "task_name": TASK_NAME,
        "task_state": "unknown",
        "task_current": False,
        "task_command": None,
        "task_python_exists": None,
        "task_python_matches": None,
        "task_signature_matches": False,
        "interpreter_warning": "",
        # 增量可选字段(D11): 新布局给活动版本与保留版本目录清单, 旧扁平/缺失为 None/[]
        "active_version": None,
        "versions_kept": [],
        "layout": layout,
    }
    source_manifest = None
    try:
        source_manifest = build_source_manifest()
        result["source_digest"] = source_manifest["digest"]
    except InstallError as exc:
        result["error"] = str(exc)

    # 新布局固定薄启动器完整性纳入 status 校验(§03 固定薄启动器段); 旧扁平布局不触发。
    launcher_error = None
    if versioned and current_path(root).exists():
        try:
            verify_launcher(root)
        except InstallError as exc:
            launcher_error = str(exc)
            result["runtime_state"] = "corrupt"
            result["error"] = launcher_error

    marker = None
    if versioned:
        result["versions_kept"] = _versions_kept(root)
        try:
            active = resolve_active_version(root)
            marker = active["marker"]
            runtime = active["version_dir"]
            result["active_version"] = active["name"]
            result["runtime_dir"] = str(runtime)
        except InstallError as exc:
            result["runtime_state"] = "corrupt"
            if not result["error"]:
                result["error"] = str(exc)
    elif flat:
        try:
            marker = read_version_marker(root)
        except InstallError as exc:
            result["runtime_state"] = "corrupt"
            result["error"] = str(exc)

    if marker is not None:
        result["version"] = marker["runtime_version"]
        result["installed_protocol_version"] = marker.get("protocol_version")
        result["installed_at"] = marker.get("installed_at")
        result["updated_at"] = marker.get("updated_at")
        if runtime.is_dir():
            result["installed"] = True
            if source_manifest is not None:
                try:
                    installed_files = _file_manifest(runtime)
                except InstallError as exc:
                    result["error"] = str(exc)
                    result["runtime_state"] = "corrupt"
                else:
                    # marker 侧完整性统一到 digest 口径(read_version_marker 已保证 source_digest 与
                    # files 一致); 磁盘侧仍逐文件比对, 保留对运行时文件被改写的检测。
                    current = (
                        marker["runtime_version"] == RUNTIME_VERSION
                        and marker.get("protocol_version") == PROTOCOL_VERSION
                        and marker.get("source_digest") == source_manifest["digest"]
                        and installed_files == source_manifest["files"]
                    )
                    result["runtime_current"] = current
                    result["runtime_state"] = "current" if current else "outdated"
            else:
                result["runtime_state"] = "unknown"
        else:
            result["runtime_state"] = "incomplete"
            if not result["error"]:
                result["error"] = "版本标识存在但运行时目录缺失"
    elif runtime.exists() and result["runtime_state"] == "missing":
        result["runtime_state"] = "corrupt"
        result["error"] = "运行时目录存在但缺少版本标识"
    if launcher_error is not None:
        # 启动器损坏即判 corrupt_install, 不被后续 marker 状态覆盖
        result["runtime_state"] = "corrupt"
        result["error"] = launcher_error

    if check_task:
        if not IS_WINDOWS:
            result["task_state"] = "unsupported"
            # task-interpreter(§03 B1/D6): POSIX 仍不注册计划任务, 但把 marker 记录的自带解释器
            # 如实展示并纳入告警判定(elevated_task=False, 只可能命中易变路径第一段, 不阻断)。
            if marker is not None:
                task_info = marker.get("task") if isinstance(marker.get("task"), dict) else {}
                command = task_info.get("command")
                if isinstance(command, str) and command:
                    result["task_command"] = command
                    result["task_python_exists"] = Path(command).is_file()
                    result["task_python_matches"] = (
                        os.path.normcase(command) == os.path.normcase(bundled_task_python(root))
                    )
        else:
            try:
                state = _task_state()
            except Exception:  # noqa: BLE001
                state = "unknown"
            result["task_state"] = state
            if marker is not None:
                task_info = marker.get("task") if isinstance(marker.get("task"), dict) else {}
                command = task_info.get("command")
                if isinstance(command, str) and command:
                    result["task_command"] = command
                    result["task_python_exists"] = Path(command).is_file()
                    # F4: 裸命令名(旧任务靠 PATH)与 base_prefix 绝对路径(D13 新任务)分开求值,
                    # 任一侧命中即为匹配; _task_python() 抛 InstallError 时旧裸名仍须判 True。
                    # task-interpreter(§03 B1): 自带解释器路径(<root>/python/...)为当前新任务口径,
                    # 与旧裸名/base_prefix 口径并列, 不削弱对旧任务的兼容。
                    bare_match = os.path.normcase(command) == os.path.normcase(_resolve_python())
                    try:
                        absolute_match = os.path.normcase(command) == os.path.normcase(_task_python())
                    except (OSError, InstallError):
                        absolute_match = False
                    bundled_match = os.path.normcase(command) == os.path.normcase(bundled_task_python(root))
                    result["task_python_matches"] = bool(bare_match or absolute_match or bundled_match)
                # 复核签名的解释器口径固定为安装期 marker 记录的 command, 不随当前进程解释器变化:
                # 系统 python 与 uv python 并存时运行 status 不应误报任务签名不一致。
                recorded_command = command if isinstance(command, str) and command else None
                try:
                    expected = _task_definition(root, data_dir, python_exe=recorded_command)["signature"]
                except Exception:  # noqa: BLE001
                    expected = ""
                result["task_signature_matches"] = (
                    bool(expected) and str(marker.get("task_signature") or "") == expected
                )
                result["task_current"] = bool(state == "present" and result["task_signature_matches"])
    # task-interpreter(§03 B3): 状态展示/告警判定的只读口径 —— 对 Windows 记录的自带解释器
    # 走同一个 _bundled_acl_is_protected 实时判 DACL, 绝不只凭路径相等判 True; POSIX 恒 False。
    acl_verified_value = _bundled_interpreter_acl_verified(root, result["task_command"])
    result["acl_verified"] = acl_verified_value
    result["interpreter_warning"] = interpreter_warning(
        result["task_command"] or "", env,
        elevated_task=IS_WINDOWS,
        acl_verified=acl_verified_value,
    )
    return result


# ------------------------------------------------------------------ 提权子进程入口


def main(argv: list[str] | None = None) -> int:
    """提权子进程入口: --elevated-apply <base64 payload>; 成功 0, 失败非 0(细节写 error_path)。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2 or argv[0] != ELEVATED_APPLY_FLAG:
        print(f"用法: host_install.py {ELEVATED_APPLY_FLAG} <base64 payload>", file=sys.stderr)
        return 2
    payload: dict = {}
    try:
        payload = decode_payload(argv[1])
        apply_payload(payload)
    except InstallError as exc:
        _write_error_file(payload, exc.code, str(exc))
        print(f"[STOP] {exc.code}: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        _write_error_file(payload, "os_error", f"{type(exc).__name__}: {exc}")
        print(f"[STOP] os_error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())