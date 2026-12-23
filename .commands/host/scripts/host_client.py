"""宿主转发守护进程 S3b: 客户端提交入口 host_client.submit(request, *, wait_seconds, detach)。

由 commands 引擎 run.py 的 _host_submit_request 动态加载调用(S2 约定契约):
 - 请求 dict 原样保留 S1 字段, 仅追加最小扩展字段 wait_seconds / detach 后经命名管道发给 daemon。
 - daemon 离线(管道不可用)时: 先短暂重连(排除服务端实例切换间隙), 仍不可用则自动
   `schtasks /run /tn CommandsHostForward` 尝试拉起一次并在限定时间内重试连接; 仍失败抛
   HostClientError(code="pipe_unavailable"), 文案附 host.install 与日志位置指引, 绝不静默回退。
 - 其它协议错误(管道属主不匹配/响应非法/非 Windows)原样保留短码上抛, 不触发拉起。
"""
from __future__ import annotations

import math
import os
import subprocess
import sys
import time
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"

CONNECT_ATTEMPTS = 2          # 首次连接尝试次数(覆盖服务端并发 accept 的实例切换间隙)
CONNECT_RETRY_DELAY = 0.05    # 首次重试间隔秒
START_WAIT_SECONDS = 15.0     # schtasks /run 拉起后等待守护进程就绪的上限秒
START_POLL_SECONDS = 0.2      # 拉起后轮询连接间隔秒
SCHTASKS_TIMEOUT_SECONDS = 10.0

_MODULE_CACHE: dict[str, object] = {}
_DIR = Path(__file__).resolve().parent


class HostClientError(RuntimeError):
    """客户端提交链路明确失败; code 为机器可读短码。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _sibling_module(name: str):
    """优先复用 run.py 已动态加载的同目录模块(同一对象, 便于测试打桩/共享常量), 否则按路径加载。"""
    path = (_DIR / f"{name}.py").resolve()
    key = str(path)
    cached = _MODULE_CACHE.get(key)
    if cached is not None:
        return cached
    for mod in list(sys.modules.values()):
        filename = getattr(mod, "__file__", None)
        if not isinstance(filename, str) or not filename:
            continue
        try:
            if str(Path(filename).resolve()) == key:
                _MODULE_CACHE[key] = mod
                return mod
        except OSError:
            continue
    import importlib.util

    mod_name = f"_host_client_sibling_{name}_{abs(hash(key))}"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise HostClientError("host_package_missing", f"缺少宿主转发包脚本: {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(mod_name, mod)
    spec.loader.exec_module(mod)
    _MODULE_CACHE[key] = mod
    return mod


def _protocol():
    return _sibling_module("host_protocol")


def _validate_wait_seconds(proto, wait_seconds) -> float:
    if isinstance(wait_seconds, bool) or not isinstance(wait_seconds, (int, float)):
        raise HostClientError("bad_request", f"wait_seconds 非法: {wait_seconds!r}")
    try:
        value = float(wait_seconds)
    except (OverflowError, ValueError):
        raise HostClientError("bad_request", f"wait_seconds 非法(超出数值范围): {type(wait_seconds).__name__}") from None
    if not math.isfinite(value) or value < 0 or value > float(proto.MAX_WAIT_SECONDS):
        raise HostClientError("bad_request", f"wait_seconds 必须是 0..{int(proto.MAX_WAIT_SECONDS)} 的有限数值")
    return value


def _offline_message(proto, detail: str) -> str:
    return (
        f"无法连接宿主守护进程管道 {proto.default_pipe_name()}: {detail}。"
        f"请执行 `{proto.HOST_INSTALL_HINT}` 安装并启动守护进程; 日志位置: {proto.HOST_LOG_HINT}"
    )


def _schtasks_exe() -> str | None:
    """可信 schtasks.exe 绝对路径: 只信 GetSystemDirectoryW 返回的系统目录拼接并校验 isfile。

    拿不到系统目录或文件不存在直接返回 None, 绝不回退硬编码盘符或 PATH 裸名
    (防非 C 盘系统/同名恶意可执行文件劫持自动拉起)。
    """
    if not IS_WINDOWS:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetSystemDirectoryW.argtypes = [wintypes.LPWSTR, wintypes.UINT]
        k32.GetSystemDirectoryW.restype = wintypes.UINT
        size = 260
        while True:
            buf = ctypes.create_unicode_buffer(size)
            n = int(k32.GetSystemDirectoryW(buf, size))
            if n == 0:
                return None
            if n < size:
                sys_dir = buf.value
                break
            size = n + 1
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(sys_dir, str) or not sys_dir or not os.path.isabs(sys_dir):
        return None
    candidate = os.path.normpath(os.path.join(sys_dir, "schtasks.exe"))
    if not os.path.isabs(candidate) or not os.path.isfile(candidate):
        return None
    return candidate


def _try_start_task(task_name: str) -> bool:
    """尝试 `schtasks /run /tn <task_name>` 拉起守护进程一次; 成功(rc=0)返回 True。"""
    if not IS_WINDOWS:
        return False
    exe = _schtasks_exe()
    if exe is None:
        return False
    try:
        completed = subprocess.run(
            [exe, "/run", "/tn", task_name],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=SCHTASKS_TIMEOUT_SECONDS,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


def _roundtrip_with_retry(proto, payload: dict, attempts: int, delay: float, *, on_connect=None) -> dict:
    kwargs = {"on_connect": on_connect} if on_connect is not None else {}
    last = None
    for index in range(max(1, attempts)):
        try:
            return proto.pipe_roundtrip(proto.default_pipe_name(), payload, **kwargs)
        except proto.ProtocolError as exc:
            if exc.code != "pipe_unavailable":
                raise
            last = exc
            if index + 1 < attempts and delay > 0:
                time.sleep(delay)
    raise last


def _roundtrip_until(proto, payload: dict, wait_seconds: float, poll: float, *, on_connect=None) -> dict:
    kwargs = {"on_connect": on_connect} if on_connect is not None else {}
    deadline = time.monotonic() + max(0.0, float(wait_seconds))
    while True:
        try:
            return proto.pipe_roundtrip(proto.default_pipe_name(), payload, **kwargs)
        except proto.ProtocolError as exc:
            if exc.code != "pipe_unavailable":
                raise
            if time.monotonic() >= deadline:
                raise
            if poll > 0:
                time.sleep(poll)


def _send_payload(proto, payload: dict, *, allow_start: bool = True, on_connect=None) -> dict:
    """发送一帧并返回响应: 首次重连 + 离线 schtasks 拉起一次 + 错误码映射(submit/control 共用)。"""
    kwargs = {"on_connect": on_connect} if on_connect is not None else {}
    try:
        return _roundtrip_with_retry(proto, payload, CONNECT_ATTEMPTS, CONNECT_RETRY_DELAY, **kwargs)
    except OSError as exc:
        raise HostClientError("io_error", f"与宿主守护进程通信失败: {type(exc).__name__}: {exc}") from exc
    except proto.ProtocolError as exc:
        if exc.code != "pipe_unavailable":
            raise HostClientError(exc.code, str(exc)) from exc
        offline = exc

    if not allow_start:
        raise HostClientError("pipe_unavailable", _offline_message(proto, f"守护进程未运行({offline})")) from offline
    # daemon 离线: 自动 schtasks /run 拉起一次再重试; 仍失败给出明确错误与指引(绝不静默回退)
    task_name = str(proto.SCHEDULED_TASK_NAME)
    if _try_start_task(task_name):
        try:
            return _roundtrip_until(proto, payload, START_WAIT_SECONDS, START_POLL_SECONDS, **kwargs)
        except OSError as exc:
            raise HostClientError("io_error", f"与宿主守护进程通信失败: {type(exc).__name__}: {exc}") from exc
        except proto.ProtocolError as exc:
            if exc.code != "pipe_unavailable":
                raise HostClientError(exc.code, str(exc)) from exc
            raise HostClientError(
                "pipe_unavailable",
                _offline_message(proto, f"已执行 schtasks /run 拉起计划任务 {task_name}, 但 {START_WAIT_SECONDS:.0f}s 内守护进程仍未就绪"),
            ) from exc
    raise HostClientError(
        "pipe_unavailable",
        _offline_message(proto, f"自动拉起计划任务 {task_name} 失败({offline})"),
    ) from offline


def submit(request: dict, *, wait_seconds: float, detach: bool) -> dict:
    """提交请求并返回 daemon 响应 dict(异常一律 HostClientError, 带机器可读 code)。"""
    if not isinstance(request, dict):
        raise HostClientError("bad_request", f"request 必须是 dict, 收到 {type(request).__name__}")
    if not isinstance(detach, bool):
        raise HostClientError("bad_request", f"detach 必须是布尔值: {detach!r}")
    proto = _protocol()
    wait = _validate_wait_seconds(proto, wait_seconds)
    payload = dict(request)
    payload["wait_seconds"] = wait
    payload["detach"] = detach
    return _send_payload(proto, payload)


def control(op: str, *, allow_start: bool = True, on_connect=None, **fields) -> dict:
    """S4 控制面请求(status/queue/job.*/session.*): 同一管道/重连/拉起/错误映射。

    先按协议校验构造/校验请求帧(非法字段本地即报 HostClientError bad_request), 再发送。
    allow_start=False 时 daemon 离线不尝试 schtasks 拉起(供可本地降级的会话管理命令使用)。
    """
    if not isinstance(op, str) or not op:
        raise HostClientError("bad_request", f"op 非法: {op!r}")
    if not isinstance(allow_start, bool):
        raise HostClientError("bad_request", f"allow_start 必须是布尔值: {allow_start!r}")
    proto = _protocol()
    try:
        request = proto.HostControlRequest(op=op, **fields)
        parsed = proto.parse_control_request(request.to_dict())
    except proto.ProtocolError as exc:
        raise HostClientError(exc.code, str(exc)) from exc
    except TypeError as exc:
        raise HostClientError("bad_request", f"控制请求字段非法: {exc}") from exc
    kwargs = {"on_connect": on_connect} if on_connect is not None else {}
    return _send_payload(proto, parsed.to_dict(), allow_start=allow_start, **kwargs)