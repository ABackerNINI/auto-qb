"""宿主转发守护进程: 单实例命名互斥体 + 仅当前用户 ACL 的命名管道 + 并发连接接入。

S1 交付基建; S3b 接入真实 HostService(host_service.py: 会话/队列/执行器)并支持并发连接:
 - SingleInstance: 命名互斥体单实例守卫(非 Windows 降级为临时目录 flock, 供 Linux CI 测试)。
 - user_only_sddl / current_user_sid / _create_pipe_handle: 命名管道 DACL 只给当前用户 GA。
 - HostDaemon: serve() 先抢互斥体, 触发 on_start 钩子(真实服务在此把未完成作业标 interrupted),
   再并发收连接: 每条连接独立线程 读一帧 -> parse_request -> handler -> 回一帧, 长作业等待期间
   仍可接入新提交/递归拒绝; 连接线程在 serve 退出前 join, 保证 --once 也能写完响应。
 - 资源边界: 并发连接数封顶(超限交给短命拒绝线程回 server_busy, 不阻塞 accept)、连接读帧/写响应超时
   (read_timeout/write_timeout, 写超时取消阻塞写并关闭释放槽位)、handler 处理超时(request_timeout,
   wait_seconds>0 时按 wait+grace 放宽); 监听实例创建对致命 winerror 或重试超上限直接抛错由 main 打
   [STOP] 返回 2, 瞬时错误指数退避且限频日志; accept OSError 记日志短退避重试而不终止 serve。
 - 管道名不断档: 接受连接后立即(在 conn 仍打开时)补充下一个监听实例, 始终至少有一个自建实例存在。
 - handler 由调用方注入(S3b 的 main 默认注入 HostService.handle); 默认桩只回 not_implemented。
"""
from __future__ import annotations

import ctypes
import getpass
import math
import os
import re
import sys
import threading
import time

from host_protocol import (
    HostRequest,
    ProtocolError,
    current_user_sid,
    default_pipe_name,
    error_response,
    parse_request,
    read_frame,
    write_frame,
)

IS_WINDOWS = sys.platform == "win32"
MUTEX_NAME_TEMPLATE = r"Local\commands-host-{user}"
_ERROR_ALREADY_EXISTS = 183
_ERROR_PIPE_CONNECTED = 535
_ERROR_BROKEN_PIPE = 109
_ERROR_NO_DATA = 232
_ERROR_PIPE_NOT_CONNECTED = 233
_SID_RE = re.compile(r"S-1-\d+(?:-\d+)+", re.ASCII)
DEFAULT_MAX_CONCURRENT_CONNECTIONS = 32
DEFAULT_READ_TIMEOUT_SECONDS = 30.0
DEFAULT_WRITE_TIMEOUT_SECONDS = 30.0
DEFAULT_REQUEST_TIMEOUT_SECONDS = 300.0
REQUEST_TIMEOUT_GRACE_SECONDS = 60.0
BUSY_DRAIN_TIMEOUT_SECONDS = 0.5
MAX_BUSY_REJECT_THREADS = 32
ACCEPT_RETRY_DELAY_SECONDS = 0.2
ACCEPT_RETRY_MAX_DELAY_SECONDS = 5.0
ACCEPT_RETRY_MAX_ATTEMPTS = 3
ACCEPT_LOG_EVERY = 5
_FATAL_PIPE_WINERRORS = frozenset({5, 87, 123})  # ACCESS_DENIED / INVALID_PARAMETER / INVALID_NAME

if IS_WINDOWS:
    import msvcrt
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _adv = ctypes.WinDLL("advapi32", use_last_error=True)

    class _SECURITY_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("nLength", wintypes.DWORD),
            ("lpSecurityDescriptor", wintypes.LPVOID),
            ("bInheritHandle", wintypes.BOOL),
        ]

    _k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.CreateMutexW.restype = wintypes.HANDLE
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenThread.restype = wintypes.HANDLE
    _k32.CancelSynchronousIo.argtypes = [wintypes.HANDLE]
    _k32.CancelSynchronousIo.restype = wintypes.BOOL
    _k32.CreateNamedPipeW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(_SECURITY_ATTRIBUTES),
    ]
    _k32.CreateNamedPipeW.restype = wintypes.HANDLE
    _k32.ConnectNamedPipe.argtypes = [wintypes.HANDLE, wintypes.LPVOID]
    _k32.ConnectNamedPipe.restype = wintypes.BOOL
    _k32.FlushFileBuffers.argtypes = [wintypes.HANDLE]
    _k32.FlushFileBuffers.restype = wintypes.BOOL
    _k32.PeekNamedPipe.argtypes = [
        wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID,
        ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
    ]
    _k32.PeekNamedPipe.restype = wintypes.BOOL
    _k32.LocalFree.argtypes = [wintypes.LPVOID]
    _k32.LocalFree.restype = wintypes.LPVOID
    _adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.LPVOID), ctypes.POINTER(wintypes.DWORD),
    ]
    _adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL


def _winerror_text(err: int) -> str:
    if IS_WINDOWS:
        try:
            return str(ctypes.WinError(err))
        except Exception:  # noqa: BLE001
            pass
    return f"winerror={err}"


def _make_pipe_oserror(winerr: int, message: str) -> OSError:
    exc = OSError(message)
    exc.errno = winerr
    try:
        exc.winerror = winerr
    except Exception:  # noqa: BLE001
        pass
    return exc


def _pipe_stream_handle(raw) -> int:
    if not IS_WINDOWS:
        raise OSError("命名管道仅支持 Windows")
    return msvcrt.get_osfhandle(raw.fileno())


def _peek_pipe_available(handle) -> tuple[int | None, int]:
    """PeekNamedPipe 包装: 返回 (可读字节数, 0) 或 (None, winerror)。"""
    if not IS_WINDOWS:
        raise OSError("命名管道仅支持 Windows")
    avail = wintypes.DWORD(0)
    if not _k32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(avail), None):
        return None, ctypes.get_last_error()
    return int(avail.value), 0


class _TimeoutPipeStream:
    """连接读写超时包装: 读用 PeekNamedPipe 轮询数据就绪; 写用受总时限保护的线程并超时中止。"""

    def __init__(self, raw, read_timeout: float, write_timeout: float | None = None):
        self._raw = raw
        self._read_timeout = float(read_timeout)
        self._write_timeout = float(write_timeout if write_timeout is not None else read_timeout)
        self._write_deadline: float | None = None

    def read(self, n: int = -1) -> bytes:
        if n is None or n <= 0:
            return self._raw.read(n)
        handle = _pipe_stream_handle(self._raw)
        deadline = time.monotonic() + self._read_timeout
        while True:
            available, err = _peek_pipe_available(handle)
            if available is None:
                if err in (_ERROR_BROKEN_PIPE, _ERROR_NO_DATA, _ERROR_PIPE_NOT_CONNECTED):
                    return b""  # 对端已关闭
                raise OSError(err, _winerror_text(err))
            if available >= n:
                return self._raw.read(n)
            if time.monotonic() >= deadline:
                raise ProtocolError("read_timeout", f"读取请求帧超时({self._read_timeout:g}s 内未收到完整数据)")
            time.sleep(0.01)

    def write(self, data):
        now = time.monotonic()
        if self._write_deadline is None:
            self._write_deadline = now + self._write_timeout
        remaining = self._write_deadline - now
        if remaining <= 0:
            self._abort_write(None)
            raise OSError(f"写响应帧超时({self._write_timeout:g}s)")
        box: dict = {}

        def do_write() -> None:
            try:
                box["n"] = self._raw.write(data)
            except BaseException as exc:  # noqa: BLE001
                box["exc"] = exc

        worker = threading.Thread(target=do_write, daemon=True, name="host-pipe-write")
        worker.start()
        worker.join(remaining)
        if worker.is_alive():
            self._abort_write(worker)
            raise OSError(f"写响应帧超时({self._write_timeout:g}s)")
        if "exc" in box:
            raise box["exc"]
        return int(box.get("n", 0) or 0)

    def _abort_write(self, worker) -> None:
        """超时中止阻塞中的 WriteFile: CancelSynchronousIo 取消写线程, 再关闭连接释放槽位。"""
        if worker is not None and IS_WINDOWS:
            try:
                tid = getattr(worker, "native_id", None)
                if tid:
                    handle = _k32.OpenThread(0x0001, False, tid)  # THREAD_TERMINATE
                    if handle:
                        try:
                            _k32.CancelSynchronousIo(handle)
                        finally:
                            _k32.CloseHandle(handle)
            except Exception:  # noqa: BLE001
                pass
        try:
            self._raw.close()
        except Exception:  # noqa: BLE001
            pass
        if worker is not None:
            worker.join(0.2)

    def flush(self):
        self._write_deadline = None  # 一帧写完重置, 下一帧重新计时
        return self._raw.flush()

    def close(self):
        return self._raw.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self._raw.close()
        except Exception:  # noqa: BLE001
            pass
        return False


def default_mutex_name(user: str | None = None) -> str:
    return MUTEX_NAME_TEMPLATE.format(user=user or getpass.getuser())


def user_only_sddl(sid: str) -> str:
    """只允许单个用户 SID 拥有 GENERIC_ALL 的保护 DACL; 其它任何主体无访问权。

    owner/group 必须显式写成该用户 SID: 不写时对象属主取创建进程令牌的默认属主,
    而计划任务跑在 HighestAvailable(High IL) 下默认属主是 BUILTIN\\Administrators(S-1-5-32-544),
    客户端「管道属主 == 当前用户」的防伪造校验会判 pipe_owner_mismatch(S6 实机实测)。
    """
    if not isinstance(sid, str) or _SID_RE.fullmatch(sid) is None:
        raise ValueError(f"SID 非法: {sid!r}")
    return f"O:{sid}G:{sid}D:P(A;;GA;;;{sid})"


def _create_pipe_handle(pipe_name: str, *, first_instance: bool = True):
    """创建带 仅当前用户 DACL 的命名管道实例, 返回原生 HANDLE(尚未 ConnectNamedPipe)。

    first_instance=True(缺省) 时带 FILE_FLAG_FIRST_PIPE_INSTANCE 防同名管道抢占(S1 语义);
    并发服务端在首个实例成功后创建后续实例时传 False, 允许多实例同时监听以并发接入连接。
    """
    if not IS_WINDOWS:
        raise OSError("命名管道服务端仅支持 Windows")
    psd = wintypes.LPVOID()
    sddl = user_only_sddl(current_user_sid())
    if not _adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(psd), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        sa = _SECURITY_ATTRIBUTES(ctypes.sizeof(_SECURITY_ATTRIBUTES), psd, False)
        handle = _k32.CreateNamedPipeW(
            pipe_name,
            0x00000003 | (0x00080000 if first_instance else 0),  # PIPE_ACCESS_DUPLEX [+ FILE_FLAG_FIRST_PIPE_INSTANCE]
            0x00000000,  # PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT
            255,         # PIPE_UNLIMITED_INSTANCES
            65536,
            65536,
            0,
            ctypes.byref(sa),
        )
        if not handle or handle == ctypes.c_void_p(-1).value:
            err = ctypes.get_last_error()
            raise _make_pipe_oserror(
                err,
                f"创建命名管道失败(同名管道已存在或被抢占, FIRST_PIPE_INSTANCE={first_instance}): {pipe_name}: {ctypes.WinError(err)}",
            )
        return handle
    finally:
        _k32.LocalFree(psd)


def _accept_pipe(pipe_name: str | None = None, *, first_instance: bool = True, handle=None):
    """在一个已建 handle(或新建管道实例)上阻塞等待客户端连接; 返回可读写文件对象。

    失败时关闭 handle 并抛 OSError(由 serve 记日志退避重试); 成功时 handle 所有权移交返回的文件对象。
    """
    if handle is None:
        handle = _create_pipe_handle(pipe_name, first_instance=first_instance)
    try:
        if not _k32.ConnectNamedPipe(handle, None):
            err = ctypes.get_last_error()
            if err != _ERROR_PIPE_CONNECTED:
                raise ctypes.WinError(err)
        fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
    except Exception:
        _k32.CloseHandle(handle)
        raise
    try:
        return os.fdopen(fd, "r+b", buffering=0)
    except Exception:
        os.close(fd)
        raise


class SingleInstance:
    """单实例守卫: Windows 命名互斥体; 非 Windows 用临时目录 flock 兜底(测试/CI)。"""

    def __init__(self, name: str):
        self.name = name
        self._handle = None
        self._fd = None

    @property
    def owned(self) -> bool:
        return self._handle is not None or self._fd is not None

    def acquire(self) -> bool:
        if self.owned:
            return True
        if IS_WINDOWS:
            handle = _k32.CreateMutexW(None, False, self.name)
            err = ctypes.get_last_error()
            if not handle:
                raise ctypes.WinError(err)
            if err == _ERROR_ALREADY_EXISTS:
                _k32.CloseHandle(handle)
                return False
            self._handle = handle
            return True
        import fcntl
        import tempfile
        safe = "".join(c if c.isalnum() else "_" for c in self.name)
        path = os.path.join(tempfile.gettempdir(), f"{safe}.lock")
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        if self._handle is not None:
            _k32.CloseHandle(self._handle)
            self._handle = None
        if self._fd is not None:
            import fcntl
            fd, self._fd = self._fd, None
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)


class AlreadyRunningError(RuntimeError):
    """同一互斥体已被另一个 daemon 持有。"""


class HostDaemon:
    """守护进程主体: 并发接入命名管道连接; handler(request) -> response dict 可注入。"""

    def __init__(
        self,
        *,
        pipe_name: str | None = None,
        mutex_name: str | None = None,
        handler=None,
        on_start=None,
        max_concurrent_connections: int = DEFAULT_MAX_CONCURRENT_CONNECTIONS,
        read_timeout_seconds: float = DEFAULT_READ_TIMEOUT_SECONDS,
        write_timeout_seconds: float = DEFAULT_WRITE_TIMEOUT_SECONDS,
        request_timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    ):
        if on_start is not None and not callable(on_start):
            raise ValueError("on_start 必须可调用")
        if isinstance(max_concurrent_connections, bool) or not isinstance(max_concurrent_connections, int) or max_concurrent_connections < 1:
            raise ValueError("max_concurrent_connections 必须是正整数")
        for label, value in (
            ("read_timeout_seconds", read_timeout_seconds),
            ("write_timeout_seconds", write_timeout_seconds),
            ("request_timeout_seconds", request_timeout_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or float(value) <= 0:
                raise ValueError(f"{label} 必须是正的有限数值")
        self.pipe_name = pipe_name or default_pipe_name()
        self.mutex_name = mutex_name or default_mutex_name()
        self.max_concurrent_connections = max_concurrent_connections
        self.read_timeout_seconds = float(read_timeout_seconds)
        self.write_timeout_seconds = float(write_timeout_seconds)
        self.request_timeout_seconds = float(request_timeout_seconds)
        self._raw_handler = handler or self._stub_handler
        self.handler = self._make_timed_handler(self._raw_handler)
        self.on_start = on_start
        self._guard = SingleInstance(self.mutex_name)
        self._served = 0

    @staticmethod
    def _effective_request_timeout(floor: float, wait_seconds) -> float:
        """请求处理超时(F17): wait_seconds<=0 用 floor; wait_seconds>0 一律 max(floor, wait+grace)。"""
        if isinstance(wait_seconds, bool):
            return float(floor)
        try:
            wait = float(wait_seconds)
        except (TypeError, ValueError, OverflowError):
            return float(floor)
        if not math.isfinite(wait) or wait <= 0:
            return float(floor)
        return max(float(floor), wait + REQUEST_TIMEOUT_GRACE_SECONDS)

    def _make_timed_handler(self, handler):
        """给 handler 加处理超时(F1/F17): 请求处理线程 join 超时即回 request_timeout, 不无限占连接线程。"""
        floor = self.request_timeout_seconds

        def timed(request: HostRequest) -> dict:
            timeout = self._effective_request_timeout(floor, getattr(request, "wait_seconds", 0.0))
            box: dict = {}

            def invoke() -> None:
                try:
                    box["resp"] = handler(request)
                except Exception as exc:  # noqa: BLE001
                    box["exc"] = exc

            worker = threading.Thread(target=invoke, daemon=True, name="host-handler")
            worker.start()
            worker.join(timeout)
            if worker.is_alive():
                return error_response("request_timeout", f"请求处理超过 {timeout:g}s 未返回")
            if "exc" in box:
                raise box["exc"]
            return box.get("resp")

        return timed

    @property
    def served_count(self) -> int:
        return self._served

    @staticmethod
    def _stub_handler(request: HostRequest) -> dict:
        return error_response("not_implemented", "daemon skeleton (S1): 转发执行尚未实现")

    @staticmethod
    def handle_connection(conn, handler) -> dict:
        """一条连接: 读一帧 -> 校验请求 -> handler -> 回一帧; 协议错误回错误帧不抛。"""
        try:
            raw = read_frame(conn)
            if raw is None:
                return error_response("empty_request", "连接未发送请求帧")
            request = parse_request(raw)
        except ProtocolError as exc:
            resp = error_response(exc.code, str(exc))
        except ValueError as exc:
            resp = error_response("bad_request", f"请求非法: {exc}")
        except OSError as exc:
            return error_response("io_error", f"读取请求帧失败: {exc}")
        else:
            try:
                resp = handler(request)
            except Exception as exc:  # handler 缺陷不能拖垮守护进程
                resp = error_response("internal_error", f"handler 异常: {type(exc).__name__}: {exc}")
            if not isinstance(resp, dict):
                resp = error_response("internal_error", "handler 返回的不是响应对象")
        try:
            write_frame(conn, resp)
        except OSError:
            pass
        except (TypeError, ValueError, RecursionError) as exc:
            # handler 响应含不可 JSON 序列化对象等: 回 internal_error 保活, 不让异常穿出 serve
            fallback = error_response("internal_error", f"响应帧无法编码: {type(exc).__name__}: {exc}")
            try:
                write_frame(conn, fallback)
            except (OSError, TypeError, ValueError, RecursionError):
                pass
            return fallback
        return resp

    def _wrap_pipe_stream(self, conn, *, timeout_cap: float | None = None):
        if not IS_WINDOWS:
            return conn
        read_timeout = self.read_timeout_seconds if timeout_cap is None else min(self.read_timeout_seconds, timeout_cap)
        write_timeout = self.write_timeout_seconds if timeout_cap is None else min(self.write_timeout_seconds, timeout_cap)
        return _TimeoutPipeStream(conn, read_timeout, write_timeout)

    def _serve_connection(self, conn) -> None:
        """单连接工作线程: 读帧/handler/写帧后关闭连接; 异常不拖垮 accept 主循环。"""
        stream = self._wrap_pipe_stream(conn)
        try:
            with stream:
                self.handle_connection(stream, self.handler)
                try:
                    stream.flush()
                except (OSError, ValueError):
                    pass
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _log_accept_error(exc, *, failures: int = 1, retry_in: float | None = None) -> None:
        """F18: 退避重试时限频记录日志(首次与每 ACCEPT_LOG_EVERY 次各打一条)。"""
        if failures != 1 and failures % ACCEPT_LOG_EVERY != 0:
            return
        detail = "接受连接失败(将重试)" if retry_in is not None else "接受连接失败"
        if retry_in is not None:
            detail += f", {retry_in:.2f}s 后重试"
        if failures > 1:
            detail += f", 连续第 {failures} 次"
        try:
            print(f"[WARN] {detail}: {exc}", file=sys.stderr)
        except Exception:  # noqa: BLE001
            pass

    def _close_listener_handle(self, handle) -> None:
        if IS_WINDOWS and handle is not None:
            try:
                _k32.CloseHandle(handle)
            except Exception:  # noqa: BLE001
                pass

    def _create_listener(self, *, first_instance: bool):
        """F18: 建监听实例; 致命错误或重试超过上限直接抛 OSError(由 main 打 [STOP] 返回 2), 瞬时限频指数退避。"""
        if not IS_WINDOWS:
            return _create_pipe_handle(self.pipe_name, first_instance=first_instance)
        failures = 0
        while True:
            try:
                return _create_pipe_handle(self.pipe_name, first_instance=first_instance)
            except OSError as exc:
                failures += 1
                winerr = getattr(exc, "winerror", None)
                if winerr is None:
                    winerr = getattr(exc, "errno", None)
                fatal = winerr in _FATAL_PIPE_WINERRORS
                if fatal or failures > ACCEPT_RETRY_MAX_ATTEMPTS:
                    raise OSError(
                        f"创建命名管道监听实例失败(first_instance={first_instance}, 尝试 {failures} 次, winerror={winerr}): {exc}"
                    ) from exc
                delay = min(ACCEPT_RETRY_MAX_DELAY_SECONDS, ACCEPT_RETRY_DELAY_SECONDS * (2 ** (failures - 1)))
                self._log_accept_error(exc, failures=failures, retry_in=delay)
                time.sleep(delay)

    def _serve_busy(self, conn) -> None:
        """短命拒绝线程(F19): 带总时限尽量排空请求帧后回 server_busy 并关闭, 不阻塞 accept 主循环。"""
        stream = self._wrap_pipe_stream(conn, timeout_cap=BUSY_DRAIN_TIMEOUT_SECONDS)
        try:
            with stream:
                try:
                    read_frame(stream)
                except (ProtocolError, OSError, ValueError):
                    pass
                try:
                    write_frame(stream, error_response("server_busy", f"并发连接数已达上限 {self.max_concurrent_connections}"))
                except (OSError, TypeError, ValueError):
                    pass
        except Exception:  # noqa: BLE001
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    def _dispatch_busy(self, conn, busy_threads: list) -> None:
        """F19: 在独立短命线程回 server_busy, accept 主循环立即继续。"""
        busy_threads[:] = [t for t in busy_threads if t.is_alive()]
        if len(busy_threads) < MAX_BUSY_REJECT_THREADS:
            worker = threading.Thread(target=self._serve_busy, args=(conn,), daemon=True, name="host-busy")
            worker.start()
            busy_threads.append(worker)
            return
        # 拒绝线程也达上限: 直接写小帧(响应远小于管道缓冲, 不会阻塞)并关闭
        try:
            with conn:
                write_frame(conn, error_response("server_busy", f"并发连接数已达上限 {self.max_concurrent_connections}"))
        except (OSError, TypeError, ValueError):
            pass

    def serve(self, max_connections: int | None = None) -> int:
        """抢单实例守卫后循环并发收连接; max_connections 给测试/排障用(缺省不限)。

        每条连接交给独立线程处理, 因此某个请求在等待长作业时, 其它连接仍能被接受并处理
        (新提交/递归拒绝不被队头阻塞); accept 循环结束后 join 所有连接线程再释放互斥体。
        """
        if not self._guard.acquire():
            raise AlreadyRunningError(f"守护进程已在运行(互斥体 {self.mutex_name})")
        threads: list = []
        busy_threads: list = []
        listener = None
        try:
            if self.on_start is not None:
                self.on_start()
            first = True
            while max_connections is None or self._served < max_connections:
                if listener is None:
                    listener = self._create_listener(first_instance=first)
                    first = False
                try:
                    conn = _accept_pipe(self.pipe_name, handle=listener)
                except OSError as exc:
                    listener = None  # _accept_pipe 失败时已关闭 handle
                    self._log_accept_error(exc, failures=1)
                    time.sleep(ACCEPT_RETRY_DELAY_SECONDS)
                    continue
                listener = None  # 句柄所有权已移交 conn
                # F3: conn 仍打开时立即补充下一个监听实例, 管道名全程至少有一个自建实例存在
                try:
                    next_listener = self._create_listener(first_instance=False)
                except Exception:
                    try:
                        conn.close()
                    except Exception:  # noqa: BLE001
                        pass
                    raise
                self._served += 1
                threads = [t for t in threads if t.is_alive()]
                if len(threads) >= self.max_concurrent_connections:
                    self._dispatch_busy(conn, busy_threads)
                    listener = next_listener
                    continue
                thread = threading.Thread(target=self._serve_connection, args=(conn,), daemon=True)
                thread.start()
                threads.append(thread)
                listener = next_listener
            for thread in threads:
                thread.join()
            for worker in busy_threads:
                if worker.is_alive():
                    worker.join()
        finally:
            self._close_listener_handle(listener)
            self._guard.release()
        return self._served


def main(argv: list[str] | None = None) -> int:
    import argparse

    from host_service import HostService
    from host_state import DEFAULT_CONCURRENCY, DEFAULT_JOB_MAX_SECONDS

    parser = argparse.ArgumentParser(description="宿主转发守护进程")
    parser.add_argument("--pipe-name", default=None)
    parser.add_argument("--mutex-name", default=None)
    parser.add_argument("--data-dir", default=None, help="数据目录(缺省 %%LOCALAPPDATA%%\\commands-host 或 COMMANDS_HOST_DATA_DIR)")
    parser.add_argument("--job-max-seconds", type=float, default=None, help="兜底硬超时秒数(默认 7200, 不可关闭)")
    parser.add_argument("--concurrency", type=int, default=None, help="全局并发槽位(默认 1)")
    parser.add_argument("--stub", action="store_true", help="使用 S1 骨架桩 handler(测试/排障, 不接队列)")
    parser.add_argument("--once", action="store_true", help="只服务一个连接后退出(测试/排障)")
    ns = parser.parse_args(argv)

    service = None
    if ns.stub:
        daemon = HostDaemon(pipe_name=ns.pipe_name, mutex_name=ns.mutex_name)
    else:
        try:
            service = HostService(
                data_dir=ns.data_dir,
                concurrency=DEFAULT_CONCURRENCY if ns.concurrency is None else ns.concurrency,
                job_max_seconds=DEFAULT_JOB_MAX_SECONDS if ns.job_max_seconds is None else ns.job_max_seconds,
            )
        except ValueError as exc:
            print(f"[STOP] 守护进程配置非法: {exc}", file=sys.stderr)
            return 2
        daemon = HostDaemon(
            pipe_name=ns.pipe_name,
            mutex_name=ns.mutex_name,
            handler=service.handle,
            on_start=service.startup,
        )
    try:
        daemon.serve(max_connections=1 if ns.once else None)
    except AlreadyRunningError as exc:
        print(f"[STOP] {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"[STOP] {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 0
    finally:
        if service is not None:
            service.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())