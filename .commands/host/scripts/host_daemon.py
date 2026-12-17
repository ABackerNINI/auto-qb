"""宿主转发守护进程 S1 骨架: 单实例命名互斥体 + 仅当前用户 ACL 的命名管道 + 帧处理骨架。

S1 只交付基建(不执行任何命令、不建队列):
 - SingleInstance: 命名互斥体单实例守卫(非 Windows 降级为临时目录 flock, 供 Linux CI 测试)。
 - user_only_sddl / current_user_sid / _create_pipe_handle: 命名管道 DACL 只给当前用户 GA。
 - HostDaemon: serve() 先抢互斥体, 再逐连接读一帧 -> parse_request -> handler -> 回一帧;
   handler 由后续阶段(S3 队列执行器)注入, 默认桩只回 not_implemented。
"""
from __future__ import annotations

import ctypes
import getpass
import os
import re
import sys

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
MUTEX_NAME_TEMPLATE = r"Local\doubao-host-{user}"
_ERROR_ALREADY_EXISTS = 183
_ERROR_PIPE_CONNECTED = 535
_SID_RE = re.compile(r"S-1-\d+(?:-\d+)+", re.ASCII)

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
    _k32.CreateNamedPipeW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(_SECURITY_ATTRIBUTES),
    ]
    _k32.CreateNamedPipeW.restype = wintypes.HANDLE
    _k32.ConnectNamedPipe.argtypes = [wintypes.HANDLE, wintypes.LPVOID]
    _k32.ConnectNamedPipe.restype = wintypes.BOOL
    _k32.FlushFileBuffers.argtypes = [wintypes.HANDLE]
    _k32.FlushFileBuffers.restype = wintypes.BOOL
    _k32.LocalFree.argtypes = [wintypes.LPVOID]
    _k32.LocalFree.restype = wintypes.LPVOID
    _adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.LPVOID), ctypes.POINTER(wintypes.DWORD),
    ]
    _adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL


def default_mutex_name(user: str | None = None) -> str:
    return MUTEX_NAME_TEMPLATE.format(user=user or getpass.getuser())


def user_only_sddl(sid: str) -> str:
    """只允许单个用户 SID 拥有 GENERIC_ALL 的保护 DACL; 其它任何主体无访问权。"""
    if not isinstance(sid, str) or _SID_RE.fullmatch(sid) is None:
        raise ValueError(f"SID 非法: {sid!r}")
    return f"D:P(A;;GA;;;{sid})"


def _create_pipe_handle(pipe_name: str):
    """创建带 仅当前用户 DACL 的命名管道实例, 返回原生 HANDLE(尚未 ConnectNamedPipe)。"""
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
            0x00080003,  # PIPE_ACCESS_DUPLEX | FILE_FLAG_FIRST_PIPE_INSTANCE(防同名管道抢占)
            0x00000000,  # PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT
            255,         # PIPE_UNLIMITED_INSTANCES
            65536,
            65536,
            0,
            ctypes.byref(sa),
        )
        if not handle or handle == ctypes.c_void_p(-1).value:
            err = ctypes.get_last_error()
            raise OSError(
                f"创建命名管道失败(同名管道已存在或被抢占, FIRST_PIPE_INSTANCE): {pipe_name}: {ctypes.WinError(err)}"
            )
        return handle
    finally:
        _k32.LocalFree(psd)


def _accept_pipe(pipe_name: str):
    """建一个管道实例并阻塞等待一个客户端连接; 返回可读写文件对象。"""
    handle = _create_pipe_handle(pipe_name)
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
    """S1 守护进程骨架; handler(request) -> response dict 由后续阶段注入。"""

    def __init__(self, *, pipe_name: str | None = None, mutex_name: str | None = None, handler=None):
        self.pipe_name = pipe_name or default_pipe_name()
        self.mutex_name = mutex_name or default_mutex_name()
        self.handler = handler or self._stub_handler
        self._guard = SingleInstance(self.mutex_name)
        self._served = 0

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

    def serve(self, max_connections: int | None = None) -> int:
        """抢单实例守卫后循环收连接; max_connections 给测试/排障用(缺省不限)。"""
        if not self._guard.acquire():
            raise AlreadyRunningError(f"守护进程已在运行(互斥体 {self.mutex_name})")
        try:
            while max_connections is None or self._served < max_connections:
                conn = _accept_pipe(self.pipe_name)
                with conn:
                    self.handle_connection(conn, self.handler)
                    try:
                        conn.flush()
                    except OSError:
                        pass
                self._served += 1
        finally:
            self._guard.release()
        return self._served


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="宿主转发守护进程(S1 骨架)")
    parser.add_argument("--pipe-name", default=None)
    parser.add_argument("--mutex-name", default=None)
    parser.add_argument("--once", action="store_true", help="只服务一个连接后退出(测试/排障)")
    ns = parser.parse_args(argv)
    daemon = HostDaemon(pipe_name=ns.pipe_name, mutex_name=ns.mutex_name)
    try:
        daemon.serve(max_connections=1 if ns.once else None)
    except AlreadyRunningError as exc:
        print(f"[STOP] {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())