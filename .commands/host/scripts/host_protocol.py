"""宿主转发守护进程 S1: 命名管道 JSON 帧协议 + 结构化请求校验。

帧格式: 4 字节大端无符号长度 + 该长度内的 UTF-8 JSON 对象(单帧上限 1 MiB)。
请求字段: v / token / cwd / task / args / caller_pid / caller_created / host_marker。
 - token / cwd / task / caller_pid / caller_created 为必填; args 缺省 [], host_marker 缺省 {}, v 缺省 1。
 - cwd 必须是规范化绝对 Windows 路径(无 ".."、无冗余分隔符/尾点/尾空格, 等于 ntpath.normpath 结果)。
 - caller_pid + caller_created 为调用方进程标识(PID + 创建时间), 供 daemon 侧比对 Job Object 进程树。
 - host_marker 为调用方环境里 COMMANDS_HOST_* 标记的快照; daemon 只判是否非空, 不信任其内容;
   键 <= 128 字符、值 <= 1024 字符、序列化后总大小 <= MAX_MARKER_BYTES, 收集端与校验端共用常量。
 - S3 最小扩展(可选, 不改变 S1 兼容): wait_seconds(>=0 有限数值, 客户端等待时间块秒数, 缺省 0)
   与 detach(bool, 缺省 False: 提交后立即返回不等时间块)。老请求不带这两个字段照旧可解析。
 - S4 控制面扩展(可选, 不改变 S1/S3 兼容): 带 `op` 字段(缺省 submit)的非转发控制请求,
   复用同一命名管道/帧格式; 支持 op = status / queue / job.{list,status,log,cancel} /
   session.{ensure,list,end}, 解析为 HostControlRequest, 由 HostService.handle 路由。
"""
from __future__ import annotations

import getpass
import hashlib
import json
import math
import ntpath
import os
import re
import struct
import sys
from dataclasses import dataclass, field
from pathlib import PureWindowsPath

PROTOCOL_VERSION = 1
RUNTIME_VERSION = "1.0.0"  # S5: 运行时版本标识(安装/升级/状态共用单点)


@dataclass(frozen=True)
class HostVersion:
    """宿主版本契约: 6 套版本标识的单一权威源。

    - protocol_version / runtime_version 是权威输入(取自上面两个常量);
    - manifest_schema / payload_schema / marker_schema 全部由 protocol_version 派生,
      host_install 的 MANIFEST_SCHEMA/PAYLOAD_SCHEMA 与 version.json 的 schema 字段不再独立硬编码;
    - task_signature(spec) 固化任务签名的唯一算法, 与权威源同处一地, spec 由任务定义派生;
    - source_digest 的口径由 marker_schema 绑定(见 host_install.build_source_manifest /
      read_version_marker)。
    对外符号名与取值语义不变(=1、=1、"1.0.0"), 不改协议语义。
    """

    protocol_version: int
    runtime_version: str

    @property
    def manifest_schema(self) -> int:
        """安装/manifest 层 schema(= 协议版本)。"""
        return self.protocol_version

    @property
    def payload_schema(self) -> int:
        """提权载荷 schema(= 协议版本)。"""
        return self.protocol_version

    @property
    def marker_schema(self) -> int:
        """version.json 的 schema 字段(= manifest schema)。"""
        return self.manifest_schema

    @staticmethod
    def task_signature(spec: dict) -> str:
        """任务签名唯一算法: sha256(canonical_json(spec)), spec 为签名前的任务字段集。"""
        canonical = json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


HOST_VERSION = HostVersion(PROTOCOL_VERSION, RUNTIME_VERSION)

MAX_FRAME_BYTES = 1024 * 1024
MAX_MARKER_KEY_LEN = 128
MAX_MARKER_VALUE_LEN = 1024
MAX_MARKER_BYTES = 64 * 1024
MAX_WAIT_SECONDS = 24 * 3600.0
HOST_MARKER_PREFIX = "COMMANDS_HOST_"
PIPE_NAME_TEMPLATE = r"\\.\pipe\commands-host-{user}"
SCHEDULED_TASK_NAME = "CommandsHostForward"  # 计划任务名(S5 安装与 host_client 离线拉起共用单点)
HOST_INSTALL_HINT = "commands run host.install"
HOST_LOG_HINT = r"%LOCALAPPDATA%\commands-host\logs"

_TASK_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./\-]{0,199}$")
SUBMIT_OP = "submit"
CONTROL_OPS = frozenset({
    "status",
    "queue",
    "job.list",
    "job.status",
    "job.log",
    "job.cancel",
    "session.ensure",
    "session.list",
    "session.end",
})
_CONTROL_ALLOWED = {
    "status": frozenset({"token"}),
    "queue": frozenset({"token"}),
    "job.list": frozenset({"token"}),
    "job.status": frozenset({"token", "job", "last"}),
    "job.log": frozenset({"token", "job", "last", "offset"}),
    "job.cancel": frozenset({"token", "job", "last"}),
    "session.ensure": frozenset({"root", "session_id", "clone_token"}),
    "session.list": frozenset({"include_ended"}),
    "session.end": frozenset({"session_id", "token"}),
}
MAX_CONTROL_JOB_LEN = 128
MAX_CONTROL_OFFSET = 1 << 40
_REQUEST_KEYS = {
    "v", "op", "token", "cwd", "task", "args", "caller_pid", "caller_created", "host_marker",
    "wait_seconds", "detach",
}


class ProtocolError(ValueError):
    """协议/请求校验失败。code 为机器可读短码, str(exc) 可直接回给调用方。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def default_pipe_name(user: str | None = None) -> str:
    """命名管道路径: \\\\.\\pipe\\commands-host-<用户名>(ACL 由 daemon 侧限当前用户)。"""
    return PIPE_NAME_TEMPLATE.format(user=user or getpass.getuser())


@dataclass(frozen=True)
class HostRequest:
    token: str
    cwd: str
    task: str
    caller_pid: int
    caller_created: int
    args: tuple[str, ...] = ()
    host_marker: dict[str, str] = field(default_factory=dict)
    version: int = PROTOCOL_VERSION
    wait_seconds: float = 0.0
    detach: bool = False

    @property
    def has_host_marker(self) -> bool:
        """宿主标记非空 => 请求来自 daemon 已启动的作业内部(daemon 侧据此当场拒绝)。"""
        return bool(self.host_marker)

    def to_dict(self) -> dict:
        out = {
            "v": self.version,
            "token": self.token,
            "cwd": self.cwd,
            "task": self.task,
            "args": list(self.args),
            "caller_pid": self.caller_pid,
            "caller_created": self.caller_created,
            "host_marker": dict(self.host_marker),
        }
        # S1 兼容: 扩展字段仅在非默认值时出现, 老请求/老断言字段集不变
        if self.wait_seconds:
            out["wait_seconds"] = float(self.wait_seconds)
        if self.detach:
            out["detach"] = True
        return out


@dataclass(frozen=True)
class HostControlRequest:
    """S4 控制面请求(非转发): op 指定操作, 其余字段按 op 语义取用。"""

    op: str
    version: int = PROTOCOL_VERSION
    token: str = ""
    job: str = ""
    last: bool = False
    offset: int = 0
    root: str = ""
    session_id: str = ""
    clone_token: str = ""
    include_ended: bool = False

    def to_dict(self) -> dict:
        """原样输出非默认值字段(仅省略 False/0/空串), 不把非法真值强制成合法布尔绕过校验。"""
        out = {"v": self.version, "op": self.op}
        if self.token != "":
            out["token"] = self.token
        if self.job != "":
            out["job"] = self.job
        if self.last is not False:
            out["last"] = self.last
        if not (type(self.offset) is int and self.offset == 0):
            out["offset"] = self.offset
        if self.root != "":
            out["root"] = self.root
        if self.session_id != "":
            out["session_id"] = self.session_id
        if self.clone_token != "":
            out["clone_token"] = self.clone_token
        if self.include_ended is not False:
            out["include_ended"] = self.include_ended
        return out


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_line_str(value: object, what: str, max_len: int, *, required: bool = True) -> str:
    if not required and (value is None or value == ""):
        return ""
    if not isinstance(value, str) or not value or len(value) > max_len or any(c in value for c in "\x00\r\n"):
        raise ProtocolError("bad_request", f"{what} 必须是非空单行字符串(<= {max_len} 字符)")
    return value


def parse_control_request(obj: object) -> HostControlRequest:
    """dict -> HostControlRequest; 校验 op 与对应字段, 不合法抛 ProtocolError(bad_request)。"""
    if not isinstance(obj, dict):
        raise ProtocolError("bad_request", "请求帧顶层必须是 JSON 对象")
    version = obj.get("v", PROTOCOL_VERSION)
    if not _is_int(version):
        raise ProtocolError("bad_request", f"v 必须是整数: {version!r}")
    if version != PROTOCOL_VERSION:
        raise ProtocolError("unsupported_version", f"不支持的协议版本: {version}(当前 {PROTOCOL_VERSION})")
    op = obj.get("op")
    if not isinstance(op, str) or op not in CONTROL_OPS:
        raise ProtocolError("bad_request", f"不支持的 op: {op!r}(允许: {', '.join(sorted(CONTROL_OPS))})")
    unknown = sorted(set(obj) - {"v", "op"} - _CONTROL_ALLOWED[op])
    if unknown:
        raise ProtocolError("bad_request", f"{op} 请求含未知字段: {', '.join(unknown)}")

    token = ""
    job = ""
    last = False
    offset = 0
    root = ""
    session_id = ""
    clone_token = ""
    include_ended = False

    if op in ("status", "queue") or op.startswith("job."):
        token = _require_line_str(obj.get("token"), "token", 64)
    if op in ("job.status", "job.log", "job.cancel"):
        last = obj.get("last", False)
        if not isinstance(last, bool):
            raise ProtocolError("bad_request", "last 必须是布尔值")
        raw_job = obj.get("job", "")
        if raw_job is None:
            raw_job = ""
        if not isinstance(raw_job, str) or len(raw_job) > MAX_CONTROL_JOB_LEN or any(c in raw_job for c in "\x00\r\n"):
            raise ProtocolError("bad_request", f"job 必须是单行字符串(<= {MAX_CONTROL_JOB_LEN} 字符)")
        job = raw_job.strip()
        if last and job:
            raise ProtocolError("bad_request", "job 与 last 只能二选一")
        if not last and not job:
            raise ProtocolError("bad_request", "job 或 last 必填")
    if op == "job.log":
        offset = obj.get("offset", 0)
        if not _is_int(offset) or offset < 0 or offset > MAX_CONTROL_OFFSET:
            raise ProtocolError("bad_request", f"offset 必须是 0..{MAX_CONTROL_OFFSET} 的整数")
    if op == "session.ensure":
        root = _require_line_str(obj.get("root"), "root", 32767)
        session_id = _require_line_str(obj.get("session_id"), "session_id", 256)
        clone_token = _require_line_str(obj.get("clone_token"), "clone_token", 64, required=False)
    if op == "session.list":
        include_ended = obj.get("include_ended", False)
        if not isinstance(include_ended, bool):
            raise ProtocolError("bad_request", "include_ended 必须是布尔值")
    if op == "session.end":
        token = _require_line_str(obj.get("token"), "token", 64)
        session_id = _require_line_str(obj.get("session_id"), "session_id", 256, required=False)

    return HostControlRequest(
        op=op,
        version=version,
        token=token,
        job=job,
        last=last,
        offset=offset,
        root=root,
        session_id=session_id,
        clone_token=clone_token,
        include_ended=include_ended,
    )


def parse_request(obj: object) -> HostRequest | HostControlRequest:
    """dict -> HostRequest(转发) 或 HostControlRequest(op 非 submit); 不合法抛 ProtocolError。"""
    if isinstance(obj, dict) and "op" in obj and obj.get("op") != SUBMIT_OP:
        return parse_control_request(obj)
    return _parse_submit_request(obj)


def _parse_submit_request(obj: object) -> HostRequest:
    """dict -> HostRequest; 任一项不合法抛 ProtocolError(bad_request / unsupported_version)。"""
    if not isinstance(obj, dict):
        raise ProtocolError("bad_request", "请求帧顶层必须是 JSON 对象")
    version = obj.get("v", PROTOCOL_VERSION)
    if not _is_int(version):
        raise ProtocolError("bad_request", f"v 必须是整数: {version!r}")
    if version != PROTOCOL_VERSION:
        raise ProtocolError("unsupported_version", f"不支持的协议版本: {version}(当前 {PROTOCOL_VERSION})")
    op = obj.get("op", SUBMIT_OP)
    if op != SUBMIT_OP:
        raise ProtocolError("bad_request", f"op 非法: {op!r}")
    unknown = sorted(set(obj) - _REQUEST_KEYS)
    if unknown:
        raise ProtocolError("bad_request", f"请求含未知字段: {', '.join(unknown)}")

    token = obj.get("token")
    if not isinstance(token, str) or not token or len(token) > 64 or any(c in token for c in "\x00\r\n"):
        raise ProtocolError("bad_request", "token 必须是非空单行字符串(<= 64 字符)")

    cwd = obj.get("cwd")
    if not isinstance(cwd, str) or not cwd or len(cwd) > 32767:
        raise ProtocolError("bad_request", "cwd 必须是非空路径字符串")
    if any(c in cwd for c in "\x00\r\n"):
        raise ProtocolError("bad_request", "cwd 不能含 NUL 或换行")
    if not PureWindowsPath(cwd).is_absolute():
        raise ProtocolError("bad_request", f"cwd 必须是规范化绝对路径: {cwd!r}")
    cwd_parts = PureWindowsPath(cwd).parts
    if ".." in cwd_parts:
        raise ProtocolError("bad_request", f"cwd 不能含 '..' 段: {cwd!r}")
    if any(part != part.rstrip(". ") for part in cwd_parts) or cwd != ntpath.normpath(cwd):
        raise ProtocolError("bad_request", f"cwd 必须是规范化绝对路径(无冗余分隔符/尾点/尾空格): {cwd!r}")

    task = obj.get("task")
    if not isinstance(task, str) or not _TASK_RE.match(task):
        raise ProtocolError("bad_request", f"task 非法: {task!r}(只允许字母数字与 _ . / -)")

    args = obj.get("args", [])
    if not isinstance(args, list) or len(args) > 256 or not all(isinstance(a, str) for a in args):
        raise ProtocolError("bad_request", "args 必须是字符串数组(最多 256 项)")
    if any("\x00" in a or len(a) > 32768 for a in args):
        raise ProtocolError("bad_request", "args 单项不能含 NUL 且长度 <= 32768")

    pid = obj.get("caller_pid")
    if not _is_int(pid) or not (0 < pid <= 0xFFFFFFFF):
        raise ProtocolError("bad_request", f"caller_pid 非法: {pid!r}")
    created = obj.get("caller_created")
    if not _is_int(created) or not (0 <= created <= 0xFFFFFFFFFFFFFFFF):
        raise ProtocolError("bad_request", f"caller_created 非法: {created!r}")

    marker = obj.get("host_marker", {})
    if not isinstance(marker, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and k and len(k) <= MAX_MARKER_KEY_LEN
        and len(v) <= MAX_MARKER_VALUE_LEN
        for k, v in marker.items()
    ):
        raise ProtocolError(
            "bad_request",
            f"host_marker 必须是 字符串->字符串 的对象(键 <= {MAX_MARKER_KEY_LEN}, 值 <= {MAX_MARKER_VALUE_LEN})",
        )
    try:
        marker_size = len(json.dumps(marker, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise ProtocolError("bad_request", f"host_marker 含非法 Unicode 字符(孤立代理项): {exc}") from exc
    if marker_size > MAX_MARKER_BYTES:
        raise ProtocolError("bad_request", f"host_marker 序列化后超过 {MAX_MARKER_BYTES} 字节")

    wait_raw = obj.get("wait_seconds", 0.0)
    if isinstance(wait_raw, bool) or not isinstance(wait_raw, (int, float)):
        raise ProtocolError("bad_request", f"wait_seconds 必须是 0..{int(MAX_WAIT_SECONDS)} 的有限数值")
    try:
        wait_value = float(wait_raw)
    except (OverflowError, ValueError):
        # 超大整数(如 10**400) float() 抛 OverflowError: 统一转 ProtocolError, 不让异常穿出契约
        raise ProtocolError("bad_request", f"wait_seconds 必须是 0..{int(MAX_WAIT_SECONDS)} 的有限数值") from None
    if not math.isfinite(wait_value) or wait_value < 0 or wait_value > MAX_WAIT_SECONDS:
        raise ProtocolError("bad_request", f"wait_seconds 必须是 0..{int(MAX_WAIT_SECONDS)} 的有限数值")
    detach = obj.get("detach", False)
    if not isinstance(detach, bool):
        raise ProtocolError("bad_request", "detach 必须是布尔值")

    return HostRequest(
        token=token,
        cwd=cwd,
        task=task,
        args=tuple(args),
        caller_pid=pid,
        caller_created=created,
        host_marker=dict(marker),
        version=version,
        wait_seconds=wait_value,
        detach=detach,
    )


def collect_host_markers(environ=None) -> dict[str, str]:
    """抓取当前进程环境里的宿主标记(COMMANDS_HOST_*), 供请求帧附带。

    与 parse_request 同口径: 键超长/空键跳过, 值截断到 MAX_MARKER_VALUE_LEN, 总量封顶
    MAX_MARKER_BYTES(按排序键累计), 保证收集结果不会把本该合法的请求拖成 bad_request。
    """
    env = os.environ if environ is None else environ
    out: dict[str, str] = {}
    budget = MAX_MARKER_BYTES
    for key in sorted(env):
        if not key.startswith(HOST_MARKER_PREFIX) or not (0 < len(key) <= MAX_MARKER_KEY_LEN):
            continue
        value = str(env[key])[:MAX_MARKER_VALUE_LEN]
        cost = len(json.dumps({key: value}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        if cost > budget:
            break
        out[key] = value
        budget -= cost
    return out


def ok_response(message: str = "", **extra) -> dict:
    resp = {"v": PROTOCOL_VERSION, "ok": True, "code": "ok", "message": message}
    resp.update(extra)
    return resp


def error_response(code: str, message: str, **extra) -> dict:
    resp = {"v": PROTOCOL_VERSION, "ok": False, "code": code, "message": message}
    resp.update(extra)
    return resp


# ------------------------------------------------------------------ 帧编解码


def encode_frame(obj: dict) -> bytes:
    if not isinstance(obj, dict):
        raise ProtocolError("bad_request", "帧顶层必须是 JSON 对象")
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_FRAME_BYTES:
        raise ProtocolError("frame_too_large", f"帧长度 {len(raw)} 超过上限 {MAX_FRAME_BYTES}")
    return struct.pack(">I", len(raw)) + raw


def _read_exact(stream, size: int) -> bytes:
    chunks = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _write_all(stream, data: bytes) -> None:
    view = memoryview(data)
    while view:
        sent = stream.write(view)
        if not sent:
            raise ProtocolError("write_failed", "写入流未推进")
        view = view[sent:]


def read_frame(stream) -> dict | None:
    """读一帧; 对端在帧边界 EOF 返回 None; 截断/超限/非 JSON 对象抛 ProtocolError。"""
    head = _read_exact(stream, 4)
    if not head:
        return None
    if len(head) < 4:
        raise ProtocolError("truncated_frame", "帧头不足 4 字节")
    (size,) = struct.unpack(">I", head)
    if size == 0:
        raise ProtocolError("bad_json", "空帧")
    if size > MAX_FRAME_BYTES:
        raise ProtocolError("frame_too_large", f"帧长度 {size} 超过上限 {MAX_FRAME_BYTES}")
    raw = _read_exact(stream, size)
    if len(raw) < size:
        raise ProtocolError("truncated_frame", f"帧体截断: 期望 {size} 字节, 实收 {len(raw)}")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ProtocolError("bad_json", f"帧不是合法 UTF-8 JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise ProtocolError("bad_json", "帧顶层必须是 JSON 对象")
    return obj


def write_frame(stream, obj: dict) -> None:
    _write_all(stream, encode_frame(obj))
    flush = getattr(stream, "flush", None)
    if flush is not None:
        flush()


def current_user_sid() -> str:
    """当前进程令牌的用户 SID 字符串(如 S-1-5-21-...)。仅 Windows。"""
    if sys.platform != "win32":
        raise OSError("当前用户 SID 仅在 Windows 可用")
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.LocalFree.argtypes = [wintypes.LPVOID]
    k32.LocalFree.restype = wintypes.LPVOID
    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.OpenProcessToken.restype = wintypes.BOOL
    adv.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    adv.GetTokenInformation.restype = wintypes.BOOL
    adv.ConvertSidToStringSidW.argtypes = [wintypes.LPVOID, ctypes.POINTER(wintypes.LPWSTR)]
    adv.ConvertSidToStringSidW.restype = wintypes.BOOL
    h_token = wintypes.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008, ctypes.byref(h_token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = wintypes.DWORD(0)
        adv.GetTokenInformation(h_token, 1, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        if not adv.GetTokenInformation(h_token, 1, buf, size, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        sid_ptr = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        text = wintypes.LPWSTR()
        if not adv.ConvertSidToStringSidW(sid_ptr, ctypes.byref(text)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return text.value
        finally:
            k32.LocalFree(text)
    finally:
        k32.CloseHandle(h_token)


def pipe_owner_sid(conn) -> str:
    """已连接命名管道句柄的对象属主 SID(Windows); 客户端据此识别伪造管道。"""
    if sys.platform != "win32":
        raise OSError("管道属主查询仅支持 Windows")
    import ctypes
    import msvcrt
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32.LocalFree.argtypes = [wintypes.LPVOID]
    k32.LocalFree.restype = wintypes.LPVOID
    adv.GetSecurityInfo.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    adv.GetSecurityInfo.restype = wintypes.DWORD
    adv.ConvertSidToStringSidW.argtypes = [wintypes.LPVOID, ctypes.POINTER(wintypes.LPWSTR)]
    adv.ConvertSidToStringSidW.restype = wintypes.BOOL
    handle = msvcrt.get_osfhandle(conn.fileno())
    owner = ctypes.c_void_p()
    sd = ctypes.c_void_p()
    err = adv.GetSecurityInfo(handle, 6, 1, ctypes.byref(owner), None, None, None, ctypes.byref(sd))
    if err:
        raise ProtocolError("pipe_owner_check_failed", f"GetSecurityInfo 失败: {err}")
    try:
        text = wintypes.LPWSTR()
        if not adv.ConvertSidToStringSidW(owner, ctypes.byref(text)):
            raise ProtocolError("pipe_owner_check_failed", f"ConvertSidToStringSidW 失败: {ctypes.get_last_error()}")
        try:
            return text.value
        finally:
            k32.LocalFree(text)
    finally:
        k32.LocalFree(sd)


def pipe_server_identity(conn) -> dict:
    """已连接命名管道服务端的进程身份(PID + 创建时间 + 完整性级别 RID, 仅 Windows)。

    供安装期高权限健康探测核验对端确为提权 daemon, 防同用户 Medium IL 进程抢占管道伪造 status;
    不修改管道帧格式。任何 Win32 失败归一为 ProtocolError("pipe_peer_check_failed")。
    """
    if sys.platform != "win32":
        raise OSError("管道服务端身份查询仅支持 Windows")
    import ctypes
    import msvcrt
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32.GetNamedPipeServerProcessId.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetNamedPipeServerProcessId.restype = wintypes.BOOL
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.GetProcessTimes.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME),
    ]
    k32.GetProcessTimes.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.OpenProcessToken.restype = wintypes.BOOL
    adv.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    adv.GetTokenInformation.restype = wintypes.BOOL
    adv.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
    # Win32 GetSidSubAuthorityCount 返回 PUCHAR(指向count字节的指针), 不是字节值本身;
    # 误声明为 c_ubyte 会把指针低字节当成 count 导致 GetSidSubAuthority 越界访问违规。
    adv.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
    adv.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    adv.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)

    handle = msvcrt.get_osfhandle(conn.fileno())
    pid = wintypes.DWORD()
    if not k32.GetNamedPipeServerProcessId(handle, ctypes.byref(pid)):
        raise ProtocolError("pipe_peer_check_failed", f"GetNamedPipeServerProcessId 失败: {ctypes.get_last_error()}")
    h_proc = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h_proc:
        raise ProtocolError("pipe_peer_check_failed", f"OpenProcess 失败: {ctypes.get_last_error()}")
    try:
        created = wintypes.FILETIME()
        # GetProcessTimes 的 4 个 out 参数须全部提供可写缓冲区: 真 Windows 上给 NULL 会触发
        # access violation writing 0x0(即便文档标为 optional), 不能用 None 省略。
        exit_time, kernel_time, user_time = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not k32.GetProcessTimes(
            h_proc, ctypes.byref(created), ctypes.byref(exit_time),
            ctypes.byref(kernel_time), ctypes.byref(user_time),
        ):
            raise ProtocolError("pipe_peer_check_failed", f"GetProcessTimes 失败: {ctypes.get_last_error()}")
        creation_time = (created.dwHighDateTime << 32) | created.dwLowDateTime
        h_token = wintypes.HANDLE()
        if not adv.OpenProcessToken(h_proc, 0x0008, ctypes.byref(h_token)):
            raise ProtocolError("pipe_peer_check_failed", f"OpenProcessToken 失败: {ctypes.get_last_error()}")
        try:
            size = wintypes.DWORD(0)
            adv.GetTokenInformation(h_token, 25, None, 0, ctypes.byref(size))  # TokenIntegrityLevel
            buf = ctypes.create_string_buffer(size.value)
            if not adv.GetTokenInformation(h_token, 25, buf, size, ctypes.byref(size)):
                raise ProtocolError("pipe_peer_check_failed", f"GetTokenInformation 失败: {ctypes.get_last_error()}")
            sid_ptr = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
            count_ptr = adv.GetSidSubAuthorityCount(sid_ptr)
            if not count_ptr:
                raise ProtocolError("pipe_peer_check_failed", "GetSidSubAuthorityCount 返回空指针")
            count = int(count_ptr[0])
            if count < 1:
                raise ProtocolError("pipe_peer_check_failed", "完整性级别 SID 缺少子权威")
            sub_ptr = adv.GetSidSubAuthority(sid_ptr, count - 1)
            if not sub_ptr:
                raise ProtocolError("pipe_peer_check_failed", "GetSidSubAuthority 返回空指针")
            integrity_level = int(sub_ptr[0])
        finally:
            k32.CloseHandle(h_token)
    finally:
        k32.CloseHandle(h_proc)
    return {"pid": int(pid.value), "creation_time": int(creation_time), "integrity_level": integrity_level}


def pipe_roundtrip(pipe_name: str, obj: dict, *, on_connect=None) -> dict:
    """客户端: 连命名管道, 校验对端属主为当前用户后收发一帧(仅 Windows)。

    on_connect(conn) 可选回调在属主校验通过、发帧之前执行, 供安装期核验服务端进程身份/完整性;
    不改变帧格式, 返回响应 dict。
    """
    if sys.platform != "win32":
        raise ProtocolError("unsupported_os", "命名管道客户端仅支持 Windows")
    try:
        conn = open(pipe_name, "r+b", buffering=0)
    except OSError as exc:
        raise ProtocolError("pipe_unavailable", f"无法连接守护进程管道 {pipe_name}: {exc}") from exc
    with conn:
        expected = current_user_sid()
        actual = pipe_owner_sid(conn)
        if actual != expected:
            raise ProtocolError("pipe_owner_mismatch", f"管道属主 SID 不匹配: {actual} != {expected}")
        if on_connect is not None:
            on_connect(conn)
        write_frame(conn, obj)
        resp = read_frame(conn)
    if resp is None:
        raise ProtocolError("empty_response", "守护进程关闭连接, 未返回响应帧")
    return resp