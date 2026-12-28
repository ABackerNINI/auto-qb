"""宿主转发守护进程 S3a: 作业执行器核心(Windows Job Object 承载整棵进程树)。

职责(计划 §3.1 / §3.6 / §3.7 / D10 / D14 / D15):
 - cwd 切到请求 clone 目录, 调用该 clone 自己的 commands.cmd run <task> [args...]。
 - 环境: 清理相对路径类环境变量(Windows 每盘当前目录伪变量 =C:、PWD/OLDPWD/INIT_CWD、
   路径列表里的相对项、单路径类变量非绝对路径、值本身是相对路径的变量), 清掉旧 COMMANDS_HOST_*,
   注入 COMMANDS_HOST_JOB=<作业 id> 与 COMMANDS_HOST_SESSION=<会话标识>(第一层防递归标记),
   并固定注入 UV_FROZEN=1 且摘掉 UV_LOCKED(作业不继承调用方环境, 否则 uv 会按 daemon 侧索引配置重写 uv.lock;
   --frozen 只管不写; 更强的 --locked 在本机会因锁里记的索引与实际配置不一致而全挂, 故不用)。
 - 日志: stdout+stderr 合并落盘 logs/<作业 id>.log; 提供 tail_log 供失败附尾部。
 - 进程树: Windows 上 CreateProcessW 挂起启动 -> AssignProcessToJobObject -> 恢复;
   Job Object 设 JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, 主进程退出/超时/异常都清理整棵进程树。
 - 兜底硬超时: job_max_seconds(默认 7200s, 不可关闭) 与作业自带 timeout_seconds 取较小值,
   到期 TerminateJobObject 强杀整棵树, 结果标 timed_out。
 - 进程树归属查询: process_in_any_job(pid, created) 用 Job Object 进程 ID 列表 + 创建时间核对,
   供 daemon 侧递归/自锁兜底拒绝(D14)。
 - 非 Windows: 安全降级为 subprocess + 新进程组(start_new_session), 超时 killpg 杀整组;
   JobObject/进程树归属查询明确不可用(process_in_any_job 返回 False), 相关用例在 CI Linux 跳过。
"""
from __future__ import annotations

import math
import ntpath
import os
import posixpath
import re
import signal
import struct
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from host_protocol import HOST_MARKER_PREFIX, MAX_MARKER_VALUE_LEN
from host_state import is_within_root

IS_WINDOWS = sys.platform == "win32"
DEFAULT_JOB_MAX_SECONDS = 7200
JOB_MARKER_KEY = "COMMANDS_HOST_JOB"
SESSION_MARKER_KEY = "COMMANDS_HOST_SESSION"
RUNNER_JOB_KEY = "COMMANDS_RUNNER_JOB"  # 2a: 引擎通用 runner 作业内标记
RUNNER_ACTIVE_PREFIX = "COMMANDS_RUNNER_"  # 2a: 外层 runner 派发标记不进作业环境
FROZEN_LOCK_KEY = "UV_FROZEN"
LOCKED_LOCK_KEY = "UV_LOCKED"  # 与 UV_FROZEN 互斥, 作业里显式摘掉
TAIL_DEFAULT_LINES = 40
TAIL_MAX_BYTES = 256 * 1024

_PATH_LIST_VARS = frozenset({
    "PATH", "PYTHONPATH", "NODE_PATH", "CLASSPATH", "INCLUDE", "LIB", "LIBPATH",
    "CMAKE_PREFIX_PATH", "PKG_CONFIG_PATH", "LD_LIBRARY_PATH", "XDG_DATA_DIRS", "XDG_CONFIG_DIRS",
})
_SINGLE_PATH_VARS = frozenset({
    "PYTHONHOME", "PYTHONSTARTUP", "VIRTUAL_ENV", "CONDA_PREFIX",
    "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "TMPDIR",
    "GIT_DIR", "GIT_WORK_TREE", "UV_PROJECT_ENVIRONMENT", "UV_CACHE_DIR", "PIP_CACHE_DIR",
    "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME",
})
_DROP_ENV_VARS = frozenset({"PWD", "OLDPWD", "CD", "INIT_CWD"})
_WIN_DRIVE_REL_RE = re.compile(r"^[A-Za-z]:(?![\\/])")
# cmd.exe /d /s /c 解析命令行时的元字符/转义字符: 参数与 task 中出现即拒绝(F1/F21)。
_FORBIDDEN_CMD_CHARS = frozenset('"&|<>^%!\r\n\x00')
_CMD_PATH_FORBIDDEN = frozenset('"%\r\n\x00')

_CREATE_SUSPENDED = 0x00000004
_CREATE_NO_WINDOW = 0x08000000
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_STARTF_USESTDHANDLES = 0x00000100
_HANDLE_FLAG_INHERIT = 0x00000001
_JOB_OBJECT_BASIC_PROCESS_ID_LIST = 3
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_WAIT_OBJECT_0 = 0x00000000
_WAIT_TIMEOUT = 0x00000102
_ERROR_MORE_DATA = 234

_SPAWN_LOCK = threading.Lock()

if IS_WINDOWS:
    import ctypes
    import _winapi
    import msvcrt
    from ctypes import wintypes

    _ULONG_PTR = ctypes.c_size_t
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", _ULONG_PTR),
            ("MaximumWorkingSetSize", _ULONG_PTR),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", _ULONG_PTR),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", _ULONG_PTR),
            ("JobMemoryLimit", _ULONG_PTR),
            ("PeakProcessMemoryUsed", _ULONG_PTR),
            ("PeakJobMemoryUsed", _ULONG_PTR),
        ]

    _k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    _k32.SetInformationJobObject.restype = wintypes.BOOL
    _k32.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    _k32.QueryInformationJobObject.restype = wintypes.BOOL
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.AssignProcessToJobObject.restype = wintypes.BOOL
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.TerminateJobObject.restype = wintypes.BOOL
    _k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.TerminateProcess.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.ResumeThread.argtypes = [wintypes.HANDLE]
    _k32.ResumeThread.restype = wintypes.DWORD
    _k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _k32.WaitForSingleObject.restype = wintypes.DWORD
    _k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _k32.GetExitCodeProcess.restype = wintypes.BOOL
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.GetProcessTimes.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(_FILETIME), ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME), ctypes.POINTER(_FILETIME),
    ]
    _k32.GetProcessTimes.restype = wintypes.BOOL
    _k32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
    _k32.SetHandleInformation.restype = wintypes.BOOL
    _k32.GetSystemDirectoryW.argtypes = [wintypes.LPWSTR, wintypes.UINT]
    _k32.GetSystemDirectoryW.restype = wintypes.UINT


def _win_error_text() -> str:
    """当前线程 last-error 的文本描述; 非 Windows/不可用时降级为错误码文本(便于测试打桩)。"""
    try:
        code = ctypes.get_last_error()
    except Exception:  # noqa: BLE001
        code = 0
    try:
        return str(ctypes.WinError(code))
    except Exception:  # noqa: BLE001
        return f"WinError {code}"


class ExecutionError(RuntimeError):
    """作业执行前置校验/启动失败。code 为机器可读短码。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _require_positive(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} 必须是正数: {value!r}")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} 必须是有限正数: {value!r}")
    return number


# ------------------------------------------------------------------ 命令构造


def build_argv(cwd, task: str, args=()) -> list[str]:
    """非 Windows 降级命令: /bin/sh <cwd>/commands.cmd run <task> [args...]。"""
    script = _require_commands_cmd(cwd)
    task = _require_task(task)
    args = _require_args(args)
    if not IS_WINDOWS and not os.path.exists("/bin/sh"):
        raise ExecutionError("unsupported_os", "非 Windows 平台缺少 /bin/sh, 执行器不可用")
    return ["/bin/sh", str(script), "run", task, *args]


def _require_commands_cmd(cwd) -> Path:
    script = Path(cwd) / "commands.cmd"
    if not script.is_file():
        raise ExecutionError("missing_commands_cmd", f"clone 缺少 commands.cmd: {script}")
    return script


def _check_token_chars(value: str, what: str, code: str) -> None:
    for ch in value:
        if ch in _FORBIDDEN_CMD_CHARS or ord(ch) < 0x20 or ord(ch) == 0x7F:
            raise ExecutionError(code, f"{what} 含被拒绝的字符: {ch!r}")


def _require_task(task) -> str:
    if not isinstance(task, str) or not task.strip():
        raise ExecutionError("bad_task", f"作业 task 非法: {task!r}")
    _check_token_chars(task, "作业 task", "bad_task")
    return task


def _require_args(args) -> list[str]:
    if isinstance(args, (str, bytes)) or not isinstance(args, (list, tuple)):
        raise ExecutionError("bad_args", "作业 args 必须是字符串列表")
    result = []
    for arg in args:
        if not isinstance(arg, str):
            raise ExecutionError("bad_args", f"作业 args 含非法项: {arg!r}")
        _check_token_chars(arg, "作业 args", "bad_args")
        result.append(arg)
    return result


def _cmd_quote_arg(text: str) -> str:
    """cmd.exe /d /s /c 参数引用: 拒绝 cmd 元字符与换行; 双引号包裹并对尾部反斜杠翻倍。

    cmd 不识别反斜杠转义, 只按双引号切换引号态; 内嵌双引号/元字符在 _require_args 与这里双重拒绝。
    """
    if not isinstance(text, str):
        raise ExecutionError("bad_args", f"参数必须是字符串: {text!r}")
    _check_token_chars(text, "参数", "bad_args")
    if text == "":
        return '""'
    trailing = len(text) - len(text.rstrip("\\"))
    return '"' + text + ("\\" * trailing) + '"'


_FIXED_CMD_EXE_FALLBACK = r"C:\Windows\System32\cmd.exe"


def _trusted_cmd_exe() -> str:
    """可信 cmd.exe 的绝对路径: 系统目录 API > 固定 System32 绝对路径, 均校验 isfile; 不可得抛异常。

    不信任 COMSPEC/SystemRoot 环境变量, 也绝不返回裸相对名交给 CreateProcess/PATH 搜索。
    非 Windows 仅用于命令构造单测(不实际启动), 返回固定绝对路径常量而非相对名。
    """
    if not IS_WINDOWS:
        return _FIXED_CMD_EXE_FALLBACK
    candidates: list[str] = []
    try:
        size = 260
        while True:
            buf = ctypes.create_unicode_buffer(size)
            n = int(_k32.GetSystemDirectoryW(buf, size))
            if n == 0:
                break
            if n < size:
                sys_dir = buf.value
                if sys_dir:
                    candidates.append(os.path.join(sys_dir, "cmd.exe"))
                break
            size = n + 1
    except Exception:  # noqa: BLE001
        pass
    candidates.append(_FIXED_CMD_EXE_FALLBACK)
    for candidate in candidates:
        if not isinstance(candidate, str) or not os.path.isabs(candidate):
            continue
        norm = os.path.normpath(candidate)
        if os.path.isfile(norm):
            return norm
    raise ExecutionError(
        "cmd_unavailable",
        "找不到可信的 cmd.exe 绝对路径(系统目录 API 与固定 System32 路径均不可用)",
    )


def build_windows_command(cwd, task: str, args=()) -> tuple[str, str]:
    """Windows 命令: (可信 cmd.exe 路径, 完整命令行) -> cmd.exe /d /s /c ""<cwd>\\commands.cmd" "run" "task" ..."。"""
    script = _require_commands_cmd(cwd)
    task = _require_task(task)
    args = _require_args(args)
    if any(ch in str(script) for ch in _CMD_PATH_FORBIDDEN):
        raise ExecutionError("bad_cwd", f"commands.cmd 路径含 cmd 不接受字符: {script}")
    comspec = _trusted_cmd_exe()
    parts = [_cmd_quote_arg(part) for part in ("run", task, *args)]
    inner = f'""{script}" {" ".join(parts)}"'
    cmdline = f"{subprocess.list2cmdline([comspec])} /d /s /c {inner}"
    return comspec, cmdline


# ------------------------------------------------------------------ 环境清理 / 标记注入


def _is_abs_path(value: str) -> bool:
    text = value.strip()
    if not text:
        return False
    if IS_WINDOWS:
        if not ntpath.isabs(text):
            return False
        drive, _ = ntpath.splitdrive(text)
        return bool(drive)  # 拒绝无盘符的根相对路径(如 \foo)
    return posixpath.isabs(text)


def looks_like_relative_path(value) -> bool:
    """值形态是否像相对路径: ./ ../ .\\ ..\\、Windows 驱动器相对(C:foo)、根相对(\\foo)、
    或含路径分隔符且非绝对路径(排除 URL 与 - 开关)。"""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text:
        return False
    if text in (".", ".."):
        return True
    if text.startswith(("./", "../", ".\\", "..\\")):
        return True
    if IS_WINDOWS and _WIN_DRIVE_REL_RE.match(text):
        return True
    if IS_WINDOWS and text.startswith("\\") and not text.startswith("\\\\"):
        return True
    if ("/" in text or "\\" in text) and "://" not in text and not _is_abs_path(text):
        if not text.startswith("-"):
            return True
    return False


def sanitize_environment(base_env=None, *, job_id: str, session_id: str | None = None) -> dict[str, str]:
    """清理相对路径类环境变量并注入本作业 COMMANDS_HOST_* 标记(详见模块 docstring)。"""
    if (
        not isinstance(job_id, str)
        or not job_id
        or len(job_id) > MAX_MARKER_VALUE_LEN
        or any(ch in job_id for ch in "\x00\r\n")
    ):
        raise ExecutionError("bad_marker", f"job_id 标记非法(长度 {len(job_id) if isinstance(job_id, str) else 0})")
    source = os.environ if base_env is None else base_env
    result: dict[str, str] = {}
    for key, value in source.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        if not key or "=" in key or "\x00" in key or "\x00" in value:
            continue
        if key.startswith("="):
            continue  # Windows 每盘当前目录伪变量(=C: 等): 不能把调用方 cwd 带进子进程
        upper = key.upper()
        if upper in _DROP_ENV_VARS:
            continue
        if upper.startswith(HOST_MARKER_PREFIX) or upper.startswith(RUNNER_ACTIVE_PREFIX):
            continue  # 清掉已有宿主/runner 标记, 统一注入本作业的
        if upper in _PATH_LIST_VARS:
            entries = []
            for entry in value.split(os.pathsep):
                stripped = entry.strip()
                if not stripped:
                    continue
                if looks_like_relative_path(stripped) or not _is_abs_path(stripped):
                    continue
                entries.append(stripped)
            if entries:
                result[key] = os.pathsep.join(entries)
            continue
        if upper in _SINGLE_PATH_VARS:
            if _is_abs_path(value):
                result[key] = value
            continue
        if looks_like_relative_path(value):
            continue
        result[key] = value
    result[JOB_MARKER_KEY] = job_id
    result[RUNNER_JOB_KEY] = job_id  # 引擎见到通用作业标记即本地直跑, 不二次派发 runner
    if session_id is not None and str(session_id) != "":
        sid = str(session_id)
        if len(sid) > MAX_MARKER_VALUE_LEN or any(ch in sid for ch in "\x00\r\n"):
            raise ExecutionError("bad_marker", f"session_id 标记非法(长度 {len(sid)})")
        result[SESSION_MARKER_KEY] = sid
    # 作业不继承调用方环境, uv 会按 daemon 侧的索引配置(如 UV_INDEX_URL 指向镜像)重写 uv.lock,
    # 把工作树弄脏(2026-12-18 S6 实机实测: 一次 uv run 就改写 864 行 source/sdist 为 mirrors.aliyun)。
    # 用 --frozen 语义(只保证不写锁); 不用更强的 --locked, 因为它会校验锁的索引配置, 本机 uv 配了
    # 镜像而锁里记的是 pypi.org, --locked 会让每个作业都直接报错。锁新鲜度需要人工核时跑 uv lock --check。
    # UV_FROZEN 与 UV_LOCKED 互斥(同给 uv 直接报错), 故先摘掉 base_env 里的 UV_LOCKED。
    result.pop(LOCKED_LOCK_KEY, None)
    result[FROZEN_LOCK_KEY] = "1"
    return result


# ------------------------------------------------------------------ Windows Job Object


def process_creation_time(pid: int) -> int | None:
    """进程创建时间(FILETIME ticks, 与请求 caller_created 同口径); 取不到返回 None。仅 Windows。"""
    if not IS_WINDOWS:
        return None
    try:
        handle = _k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    except (TypeError, ValueError):
        return None
    if not handle:
        return None
    try:
        times = [_FILETIME() for _ in range(4)]
        if not _k32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            return None
        return (int(times[0].dwHighDateTime) << 32) | int(times[0].dwLowDateTime)
    finally:
        _k32.CloseHandle(handle)


class JobObject:
    """Windows Job Object 包装: KILL_ON_JOB_CLOSE, 承载整棵进程树, 可查进程 ID 列表/强杀。"""

    def __init__(self):
        if not IS_WINDOWS:
            raise OSError("Windows Job Object 仅支持 Windows")
        handle = _k32.CreateJobObjectW(None, None)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not _k32.SetInformationJobObject(
            handle, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info),
        ):
            err = ctypes.get_last_error()
            _k32.CloseHandle(handle)
            raise ctypes.WinError(err)
        self._handle = handle

    @property
    def handle(self):
        return self._handle

    def assign(self, process_handle) -> None:
        if not self._handle:
            raise OSError("Job Object 已关闭")
        if not _k32.AssignProcessToJobObject(self._handle, process_handle):
            raise ctypes.WinError(ctypes.get_last_error())

    def terminate(self, exit_code: int = 1) -> None:
        if not self._handle:
            return
        if not _k32.TerminateJobObject(self._handle, int(exit_code) & 0xFFFFFFFF):
            raise ctypes.WinError(ctypes.get_last_error())

    def process_ids(self) -> list[int]:
        """Job 内当前存活进程 PID 列表(JobObjectBasicProcessIdList, ERROR_MORE_DATA 自动扩容)。"""
        if not self._handle:
            return []
        size = 4096
        ptr_size = ctypes.sizeof(ctypes.c_void_p)
        pid_fmt = "Q" if ptr_size == 8 else "I"
        for _ in range(5):
            buf = ctypes.create_string_buffer(size)
            ret_len = wintypes.DWORD(0)
            ok = _k32.QueryInformationJobObject(
                self._handle, _JOB_OBJECT_BASIC_PROCESS_ID_LIST, buf, size, ctypes.byref(ret_len),
            )
            err = ctypes.get_last_error()
            if not ok:
                if err == _ERROR_MORE_DATA:
                    size = max(size * 2, int(ret_len.value) + 64)
                    continue
                raise ctypes.WinError(err)
            _assigned, count = struct.unpack_from("II", buf.raw, 0)
            offset = 8  # 两个 DWORD 后按 ULONG_PTR 对齐(32/64 位均为 8 字节偏移)
            pids = [struct.unpack_from(pid_fmt, buf.raw, offset + i * ptr_size)[0] for i in range(count)]
            return [int(pid) for pid in pids]
        raise OSError("QueryInformationJobObject 进程列表缓冲区反复不足")

    def contains_pid(self, pid: int) -> bool:
        return int(pid) in self.process_ids()

    def close(self) -> None:
        handle, self._handle = self._handle, None
        if handle:
            _k32.CloseHandle(handle)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()


def _set_inheritable(handle, inheritable: bool) -> None:
    if not IS_WINDOWS:
        raise OSError("句柄继承标志仅 Windows 可用")
    flags = _HANDLE_FLAG_INHERIT if inheritable else 0
    if not _k32.SetHandleInformation(wintypes.HANDLE(handle), _HANDLE_FLAG_INHERIT, flags):
        raise ctypes.WinError(ctypes.get_last_error())


def _terminate_process(process_handle) -> None:
    if not IS_WINDOWS or not process_handle:
        return
    _k32.TerminateProcess(process_handle, 1)


def _get_exit_code(process_handle) -> int:
    code = wintypes.DWORD(0)
    if not _k32.GetExitCodeProcess(process_handle, ctypes.byref(code)):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(code.value)


def _spawn_windows(application: str, cmdline: str, cwd: str, env: dict, stdin_handle: int, output_handle: int):
    """挂起启动子进程(CREATE_NO_WINDOW), 返回 (hProcess, hThread, pid)。

    用标准库 _winapi.CreateProcess 构建环境块(正确处理 Unicode 环境值);
    仅在本进程 _SPAWN_LOCK 内临时打开 stdin/stdout/stderr 句柄的继承位, 启动后立即复位,
    避免并发作业互相继承对方的日志句柄。
    """
    if not IS_WINDOWS:
        raise OSError("Windows 进程启动仅支持 Windows")
    with _SPAWN_LOCK:
        _set_inheritable(stdin_handle, True)
        _set_inheritable(output_handle, True)
        try:
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= _STARTF_USESTDHANDLES
            startup.hStdInput = stdin_handle
            startup.hStdOutput = output_handle
            startup.hStdError = output_handle
            flags = _CREATE_SUSPENDED | _CREATE_NO_WINDOW | _CREATE_NEW_PROCESS_GROUP
            h_process, h_thread, pid, _tid = _winapi.CreateProcess(
                application, cmdline, None, None, True, flags, env, str(cwd), startup,
            )
        finally:
            for handle in (stdin_handle, output_handle):
                try:
                    _set_inheritable(handle, False)
                except OSError:
                    pass
    return int(h_process), int(h_thread), int(pid)


# ------------------------------------------------------------------ 执行器


@dataclass
class _ActiveJob:
    job_id: str
    job: JobObject | None
    pid: int
    created: int
    cancel_requested: threading.Event = field(default_factory=threading.Event)
    proc: subprocess.Popen | None = None  # POSIX: 用于强杀前确认进程未被 wait 回收, 防 PID 复用误杀


def _kill_group(pgid: int, *, raise_on_error: bool = False) -> None:
    """向进程组发 SIGKILL; 默认吞错误(超时/清理路径), cancel 路径置 raise_on_error 让失败可传播。"""
    try:
        os.killpg(int(pgid), getattr(signal, "SIGKILL", signal.SIGTERM))
    except (ProcessLookupError, PermissionError, OSError):
        if raise_on_error:
            raise


def tail_log(log_path, max_lines: int = TAIL_DEFAULT_LINES, max_bytes: int = TAIL_MAX_BYTES) -> str:
    """读日志尾部(默认最多 40 行 / 截近 256KiB), 用于失败响应附尾部。"""
    try:
        path = Path(log_path)
        size = path.stat().st_size
        with path.open("rb") as handle:
            if size > max_bytes:
                handle.seek(size - max_bytes)
                text = handle.read().decode("utf-8", errors="replace")
                newline = text.find("\n")
                if newline >= 0:
                    text = text[newline + 1:]
            else:
                text = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    lines = text.splitlines()
    if max_lines > 0 and len(lines) > max_lines:
        lines = lines[-max_lines:]
    return "\n".join(lines)


class JobExecutor:
    """作业执行器: 单作业单 Job Object(非 Windows 降级进程组), 日志落盘, 硬超时强杀整棵树。"""

    def __init__(self, logs_dir, *, job_max_seconds: float = DEFAULT_JOB_MAX_SECONDS, base_env=None):
        self.logs_dir = Path(logs_dir)
        self.job_max_seconds = _require_positive(job_max_seconds, "job_max_seconds")
        if base_env is not None and not isinstance(base_env, dict):
            raise ValueError("base_env 必须是 dict 或 None")
        self._base_env = base_env
        self._active_lock = threading.Lock()
        self._active: dict[str, _ActiveJob] = {}

    # ---- 归属查询(daemon 递归/自锁兜底)

    def process_in_any_job(self, pid: int, created: int = 0) -> bool:
        """调用方进程是否属于任一在跑作业的进程树: Job Object PID 列表 + 创建时间核对。

        Windows 上 PID 在 Job 的存活进程列表里再核对创建时间(防 PID 复用); 创建时间取不到时 fail-closed。
        非 Windows 无线程树隔离语义, 固定返回 False(安全降级)。
        """
        if not IS_WINDOWS:
            return False
        try:
            pid_i = int(pid)
            created_i = int(created or 0)
        except (TypeError, ValueError):
            return False
        if pid_i <= 0:
            return False
        if created_i <= 0:
            return False  # 不允许仅凭 PID 命中(D14): 必须带创建时间核对, 防 PID 复用
        with self._active_lock:
            snapshot = list(self._active.values())
        for active in snapshot:
            job = active.job
            if job is None:
                continue
            try:
                pids = job.process_ids()
            except (OSError, ValueError):
                continue  # 作业刚结束/句柄已关闭的竞态: 跳过
            if pid_i not in pids:
                continue
            if created_i <= 0:
                return False
            actual = process_creation_time(pid_i)
            if actual is None or actual == created_i:
                return True  # 取不到创建时间时 fail-closed, 宁可误拒不可放过自锁
        return False

    # ---- 外部强杀(host.job cancel 对运行中作业)

    def cancel_job(self, job_id: str) -> bool:
        """强杀指定运行中作业的整棵进程树并打 cancel 标记; 无活跃句柄返回 False。

        仅由 cancel 线程调用: 打标记 + 触发强杀, 绝不直接写终态; 终态由作业线程在
        run_job 识别标记后统一返回 cancelled, 再由 JobQueue._finish_locked 落盘。
        标记先于强杀置位, 保证作业线程 Wait 返回时必已可见; 强杀抛错则回退标记并上抛,
        让上层报明确错误、状态由作业线程兜底收敛。
        """
        key = str(job_id)
        with self._active_lock:
            active = self._active.get(key)
            if active is None:
                return False  # F4 僵死态(无句柄)或已自然结束: 本轮不强改状态
            active.cancel_requested.set()
            try:
                if IS_WINDOWS:
                    if active.job is None:
                        raise ExecutionError("cancel_unavailable", "作业缺少 Job Object 句柄, 无法强杀")
                    active.job.terminate(1)
                else:
                    # POSIX: proc.wait 在 _active_lock 外回收进程, 故强杀前用 proc.poll() 确认
                    # 主进程尚未被回收(否则 pid 可能已复用), 已回收则清标记视为无活跃句柄返回 False,
                    # 残留子孙交由 _execute_posix 的 finally 清理; 其余强杀失败须传播避免虚报成功。
                    proc = active.proc
                    if proc is not None and proc.poll() is not None:
                        active.cancel_requested.clear()
                        return False
                    try:
                        _kill_group(active.pid, raise_on_error=True)
                    except ProcessLookupError:
                        # poll 与 killpg 之间进程恰好退出: 视为已结束, 不虚报 cancel_failed
                        active.cancel_requested.clear()
                        return False
            except Exception:
                active.cancel_requested.clear()
                raise
        return True

    # ---- 执行入口

    def run_job(self, job: dict, *, timeout_seconds=None) -> dict:
        """执行一个作业记录, 返回 {status, rc, elapsed, timed_out, log_path, error, pid}。

        前置校验失败(非法 cwd/缺 commands.cmd/参数非法)抛 ExecutionError; 运行结果用返回值表达。
        """
        if not isinstance(job, dict):
            raise ExecutionError("bad_job", "job 必须是 dict")
        cwd_raw = job.get("cwd")
        if not isinstance(cwd_raw, str) or not cwd_raw.strip() or any(ch in cwd_raw for ch in "\x00\r\n"):
            raise ExecutionError("bad_cwd", f"作业 cwd 非法: {cwd_raw!r}")
        if not os.path.isabs(cwd_raw):
            raise ExecutionError("bad_cwd", f"作业 cwd 必须是绝对路径: {cwd_raw!r}")
        if not IS_WINDOWS and ("\\" in cwd_raw) and ("/" not in cwd_raw):
            raise ExecutionError("bad_cwd", f"非 Windows 平台无法执行 Windows 路径作业: {cwd_raw}")
        cwd_real = os.path.realpath(os.path.abspath(cwd_raw))
        cwd = Path(cwd_real)
        if not cwd.is_dir():
            raise ExecutionError("bad_cwd", f"作业 cwd 不存在或不是目录: {cwd_raw}")
        task = _require_task(job.get("task"))
        raw_args = job.get("args")
        args = _require_args([] if raw_args is None else raw_args)
        root_raw = job.get("root")
        if (
            not isinstance(root_raw, str)
            or not root_raw.strip()
            or any(ch in root_raw for ch in "\x00\r\n")
            or not os.path.isabs(root_raw)
        ):
            raise ExecutionError("bad_root", f"作业 root 非法(须为绝对路径): {root_raw!r}")
        root_real = os.path.realpath(os.path.abspath(root_raw))
        if not os.path.isdir(root_real) or not os.path.isdir(os.path.join(root_real, ".commands")):
            raise ExecutionError("bad_root", f"作业 root 不存在或缺少 .commands 目录: {root_raw}")
        if not is_within_root(root_real, cwd_real):
            raise ExecutionError("bad_cwd", f"作业 cwd 越出作业仓库根: {cwd_raw} 不在 {root_real} 内")
        try:
            script = _require_commands_cmd(cwd)
            script_real = os.path.realpath(script)
            if not is_within_root(root_real, script_real):
                raise ExecutionError("bad_commands_cmd", f"commands.cmd 越出作业仓库根: {script}")
        except OSError as exc:
            raise ExecutionError("bad_cwd", f"无法解析作业命令路径: {exc}") from exc
        if timeout_seconds is not None:
            timeout_seconds = _require_positive(timeout_seconds, "timeout_seconds")
        effective_timeout = (
            self.job_max_seconds if timeout_seconds is None else min(float(timeout_seconds), self.job_max_seconds)
        )
        job_id = str(job.get("id") or "").strip() or "unknown"
        log_name = re.sub(r"[^A-Za-z0-9_.\-]", "_", job_id) or "unknown"
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        log_path = self.logs_dir / f"{log_name}.log"
        env = sanitize_environment(
            self._base_env if self._base_env is not None else dict(os.environ),
            job_id=job_id,
            session_id=job.get("session_id"),
        )
        # 统一用 realpath 后的 cwd(已校验在 root 内)执行, 避免符号链接/.. 逃逸
        if IS_WINDOWS:
            return self._execute_windows(
                job_id, cwd, task, args, env, log_path, effective_timeout,
            )
        return self._execute_posix(job_id, cwd, task, args, env, log_path, effective_timeout)

    def _execute_windows(self, job_id, cwd, task, args, env, log_path, effective_timeout) -> dict:
        application, cmdline = build_windows_command(cwd, task, args)
        started = time.monotonic()
        job_obj = None
        h_process = 0
        h_thread = 0
        pid = 0
        log_file = None
        null_file = None
        cancel_requested = threading.Event()
        try:
            log_file = open(log_path, "wb")
            null_file = open(os.devnull, "rb", buffering=0)
            log_handle = msvcrt.get_osfhandle(log_file.fileno())
            null_handle = msvcrt.get_osfhandle(null_file.fileno())
            job_obj = JobObject()
            try:
                h_process, h_thread, pid = _spawn_windows(
                    application, cmdline, str(cwd), env, null_handle, log_handle,
                )
            except OSError as exc:
                raise ExecutionError("spawn_failed", f"启动作业进程失败: {exc}") from exc
            try:
                job_obj.assign(h_process)
            except OSError as exc:
                raise ExecutionError("job_assign_failed", f"进程加入 Job Object 失败: {exc}") from exc
            created = process_creation_time(pid) or 0
            with self._active_lock:
                self._active[job_id] = _ActiveJob(
                    job_id=job_id, job=job_obj, pid=pid, created=created, cancel_requested=cancel_requested,
                )
            if _k32.ResumeThread(h_thread) == 0xFFFFFFFF:
                raise ExecutionError("resume_failed", f"ResumeThread 失败: {_win_error_text()}")
            _k32.CloseHandle(h_thread)
            h_thread = 0
            timed_out = False
            deadline = started + effective_timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    wait_ms = 0
                else:
                    wait_ms = min(int(remaining * 1000.0) + 1, 0x7FFFFFFF)
                result = _k32.WaitForSingleObject(h_process, wait_ms)
                if result == _WAIT_OBJECT_0:
                    break
                if result == _WAIT_TIMEOUT:
                    if time.monotonic() >= deadline:
                        timed_out = True
                        try:
                            job_obj.terminate(1)
                        except OSError:
                            pass
                        _k32.WaitForSingleObject(h_process, 5000)
                        break
                    continue
                raise ExecutionError("wait_failed", f"WaitForSingleObject 失败: {_win_error_text()}")
            rc = _get_exit_code(h_process)
            try:
                if job_obj.process_ids():
                    job_obj.terminate(1)  # 主进程已退出: 清掉 Job 内残留子孙, 不泄漏进程树
            except OSError:
                pass
            elapsed = time.monotonic() - started
            if cancel_requested.is_set():
                status, error, timed_out = "cancelled", "cancelled while running", False
            elif timed_out:
                status, error = "timed_out", None
            else:
                status, error = ("done" if rc == 0 else "failed"), None
            return {
                "status": status,
                "rc": rc,
                "elapsed": elapsed,
                "timed_out": timed_out,
                "log_path": str(log_path),
                "error": error,
                "pid": pid,
            }
        finally:
            with self._active_lock:
                self._active.pop(job_id, None)
            if h_thread:
                _terminate_process(h_process)
                _k32.CloseHandle(h_thread)
                h_thread = 0
            if h_process:
                _k32.CloseHandle(h_process)
            if job_obj is not None:
                job_obj.close()  # KILL_ON_JOB_CLOSE: 异常路径也确保整棵进程树被清掉
            if log_file is not None:
                log_file.close()
            if null_file is not None:
                null_file.close()

    def _execute_posix(self, job_id, cwd, task, args, env, log_path, effective_timeout) -> dict:
        argv = build_argv(cwd, task, args)
        started = time.monotonic()
        timed_out = False
        wait_abandoned = False
        cancel_requested = threading.Event()
        with open(log_path, "wb") as log_file:
            try:
                proc = subprocess.Popen(
                    argv,
                    cwd=str(cwd),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            except OSError as exc:
                raise ExecutionError("spawn_failed", f"启动作业进程失败: {exc}") from exc
            with self._active_lock:
                self._active[job_id] = _ActiveJob(
                    job_id=job_id, job=None, pid=proc.pid, created=0, cancel_requested=cancel_requested, proc=proc,
                )
            try:
                try:
                    rc = proc.wait(timeout=effective_timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    _kill_group(proc.pid)
                    try:
                        rc = proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        try:
                            proc.kill()
                        except OSError:
                            pass
                        try:
                            rc = proc.wait(timeout=5)  # 有限等待: 进程不可回收时不再永久阻塞执行线程
                        except subprocess.TimeoutExpired:
                            rc = None
                            wait_abandoned = True
            finally:
                # 摘除 _active 后清进程组内残留子孙; cancel_job 强杀前另用 proc.poll() 核对
                # 主进程是否已被回收, 避免对已回收/复用的 pid 发 killpg。
                with self._active_lock:
                    self._active.pop(job_id, None)
                _kill_group(proc.pid)  # 清理进程组内残留子孙
        elapsed = time.monotonic() - started
        if cancel_requested.is_set():
            status, error, timed_out = "cancelled", "cancelled while running", False
        else:
            status = "timed_out" if timed_out else ("done" if rc == 0 else "failed")
            error = "wait_timeout_after_kill" if wait_abandoned else None
        return {
            "status": status,
            "rc": -1 if rc is None else int(rc),
            "elapsed": elapsed,
            "timed_out": timed_out,
            "log_path": str(log_path),
            "error": error,
            "pid": proc.pid,
        }