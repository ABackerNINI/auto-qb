"""宿主转发守护进程 S3a: 会话/作业持久化(原子写 + 跨进程锁)。

数据目录默认 %LOCALAPPDATA%\\commands-host(可用环境变量 COMMANDS_HOST_DATA_DIR 覆盖):
  sessions/registry.json  会话与 token 登记表(单文件, 跨进程文件锁 + 原子替换)
  jobs/<JOBKEY>.json      作业记录(每作业一文件, 原子替换)
  logs/                   作业日志目录(执行器写入, 本模块只提供路径)

会话语义(计划 §3.2 / D5 / D6):
 - token 即会话句柄: 构造/校验顺序(格式 -> 校验位 -> 登记表)复用 host_ids.validate_token;
   登记表只收活跃会话的 token(紧凑 14 位键), 有效 token 绝不轮换。
 - ensure 幂等: 同一会话标识重复 ensure 返回同一 token(只刷新 last_used_at);
   携带同 clone 有效兜底 token 时并入其所属会话(别名), 不拆会话不换 token。
 - 会话绑定 canonical 仓库根(存在且含 .commands): 同会话标识跨根 ensure 拒绝(root_mismatch)。
 - 空闲 TTL 默认 7 天: 过期/已结束会话的 token 立即失效(unregistered), 再次 ensure 才新建。
 - 写入一律临时文件 + fsync + os.replace; 注册表读改写全程持跨进程锁(msvcrt/fcntl)。

作业语义(计划 §3.3 / §3.6 / D10):
 - 作业 id 复用 host_ids(7 随机 + Damm 校验), 记录集中存数据目录 jobs/, 不散落各 clone。
 - 状态: queued -> running -> done | failed | timed_out | cancelled; 重启后未完成(非终态)标 interrupted,
   不自动重放(JobStore.mark_unfinished_interrupted)。
"""
from __future__ import annotations

import errno
import json
import math
import os
import re
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import host_ids
from host_ids import IdentifierError

DATA_DIR_ENV = "COMMANDS_HOST_DATA_DIR"
DEFAULT_IDLE_TTL_SECONDS = 7 * 24 * 3600
DEFAULT_JOB_MAX_SECONDS = 7200
DEFAULT_CONCURRENCY = 1
REGISTRY_VERSION = 1
JOB_RECORD_VERSION = 1
TERMINAL_STATUSES = frozenset({"done", "failed", "timed_out", "interrupted", "cancelled"})
_LOCK_TIMEOUT_SECONDS = 60.0
_MAX_SESSION_ID_LEN = 256
_TOKEN_TEXT_RE = re.compile(
    r"\bdh(?:[-\s]?[0-9a-z]{2,6}(?:[-\s][0-9a-z]{2,6}){1,4}|-?[0-9a-z]{14})\b",
    re.IGNORECASE,
)
_COMPACT_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])[0-9A-HJKMNP-TV-Z]{14}(?![A-Za-z0-9])")
_TOKEN_MASK = "[token]"


def redact_credentials(text) -> str:
    """过滤文本中形似 token 的凭据片段(展示形态/紧凑形态), 防止凭据进入错误消息/作业记录。"""
    if not isinstance(text, str) or not text:
        return text if isinstance(text, str) else ""
    text = _TOKEN_TEXT_RE.sub(_TOKEN_MASK, text)
    return _COMPACT_TOKEN_RE.sub(_TOKEN_MASK, text)


class StateError(RuntimeError):
    """持久化/会话状态失败。code 为机器可读短码, str(exc) 可直接给用户。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def require_positive_number(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} 必须是正数: {value!r}")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} 必须是有限正数: {value!r}")
    return number


def _require_now(now) -> float:
    if now is None:
        return time.time()
    if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(float(now)):
        raise ValueError(f"now 非法: {now!r}")
    return float(now)


def default_data_dir(environ=None) -> Path:
    """daemon 数据目录: COMMANDS_HOST_DATA_DIR 覆盖 > %LOCALAPPDATA%\\commands-host / ~/.local/share/commands-host。"""
    env = os.environ if environ is None else environ
    override = str(env.get(DATA_DIR_ENV, "") or "").strip()
    if override:
        return Path(override)
    if sys.platform == "win32":
        local = str(env.get("LOCALAPPDATA", "") or "").strip()
        if local:
            return Path(local) / "commands-host"
        return Path.home() / "AppData" / "Local" / "commands-host"
    xdg = str(env.get("XDG_DATA_HOME", "") or "").strip()
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / "commands-host"


# ------------------------------------------------------------------ 原子写 / 读


_WINDOWS_DACL_READY = False
_WINDOWS_DACL_SDDL: str | None = None


def _windows_file_dacl_api():
    """惰性初始化 Windows 仅当前用户 FA 的保护性 DACL 所需 API(缓存当前用户 SID 的 SDDL)。"""
    global _WINDOWS_DACL_READY, _WINDOWS_DACL_SDDL
    if _WINDOWS_DACL_READY:
        return _WINDOWS_DACL_SDDL
    if sys.platform != "win32":
        _WINDOWS_DACL_READY = True
        _WINDOWS_DACL_SDDL = None
        return None
    import ctypes
    from ctypes import wintypes

    import host_protocol

    sid = host_protocol.current_user_sid()
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    convert = advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    convert.restype = wintypes.BOOL
    get_dacl = advapi32.GetSecurityDescriptorDacl
    get_dacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL), ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL)]
    get_dacl.restype = wintypes.BOOL
    set_named = advapi32.SetNamedSecurityInfoW
    set_named.argtypes = [
        wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
    ]
    set_named.restype = wintypes.DWORD
    local_free = kernel32.LocalFree
    local_free.argtypes = [ctypes.c_void_p]
    local_free.restype = ctypes.c_void_p
    _WINDOWS_DACL_SDDL = (advapi32, convert, get_dacl, set_named, local_free, f"D:P(A;;FA;;;{sid})")
    _WINDOWS_DACL_READY = True
    return _WINDOWS_DACL_SDDL


def _restrict_windows_dacl(path) -> None:
    """Windows: 文件(临时文件, 替换后即目标)设置仅当前用户完全访问的保护性 DACL(禁继承)。"""
    import ctypes
    from ctypes import wintypes

    api = _windows_file_dacl_api()
    if api is None:
        return
    advapi32, convert, get_dacl, set_named, local_free, sddl = api
    p_sd = ctypes.c_void_p()
    if not convert(sddl, 1, ctypes.byref(p_sd), None):
        raise StateError("acl_failed", f"构造文件 DACL 失败: WinError {ctypes.get_last_error()}")
    try:
        present = wintypes.BOOL()
        defaulted = wintypes.BOOL()
        p_dacl = ctypes.c_void_p()
        if not get_dacl(p_sd, ctypes.byref(present), ctypes.byref(p_dacl), ctypes.byref(defaulted)):
            raise StateError("acl_failed", f"读取文件 DACL 失败: WinError {ctypes.get_last_error()}")
        # DACL_SECURITY_INFORMATION(0x4) | PROTECTED_DACL_SECURITY_INFORMATION(0x80000000)
        result = set_named(os.fspath(path), 1, 0x80000004, None, None, p_dacl, None)
        if result != 0:
            raise StateError("acl_failed", f"设置文件保护性 DACL 失败: WinError {result}")
    finally:
        local_free(p_sd)


def atomic_write_bytes(path, data: bytes, *, before_replace=None) -> None:
    """同目录临时文件 + fsync + os.replace; 失败清理临时文件, 不留半截目标文件。

    POSIX 临时文件权限 0600; Windows 替换前对临时文件设置仅当前用户 FA 的保护性 DACL。
    before_replace 若提供, 在 os.replace 之前以临时文件路径调用(用于替换前加固 ACL, 消除 TOCTOU)。
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if sys.platform == "win32":
            _restrict_windows_dacl(tmp)
        if before_replace is not None:
            before_replace(tmp)
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def atomic_write_json(path, obj) -> None:
    """dict -> UTF-8 JSON 原子落盘; 编码失败(不可序列化/孤立代理项)抛 StateError。"""
    try:
        raw = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise StateError("encode_failed", f"JSON 编码失败: {exc}") from exc
    atomic_write_bytes(path, raw + b"\n")


def read_json(path) -> dict | None:
    """读 JSON 对象; 文件不存在返回 None, 内容损坏/非对象抛 StateError(corrupt_*)。"""
    target = Path(path)
    try:
        raw = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError as exc:
        raise StateError("corrupt_json", f"{target} 不是合法 UTF-8: {exc}") from exc
    except OSError as exc:
        raise StateError("read_failed", f"读取 {target} 失败: {exc}") from exc
    try:
        obj = json.loads(raw)
    except ValueError as exc:
        raise StateError("corrupt_json", f"{target} 不是合法 JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise StateError("corrupt_json", f"{target} 顶层必须是 JSON 对象")
    return obj


# ------------------------------------------------------------------ 跨进程文件锁


class FileLock:
    """跨进程排他锁 + 同进程线程互斥: Windows msvcrt 字节锁(非阻塞重试) / POSIX fcntl.flock。"""

    def __init__(self, path, timeout: float = _LOCK_TIMEOUT_SECONDS):
        self.path = Path(path)
        self.timeout = require_positive_number(timeout, "timeout")
        self._mutex = threading.RLock()
        self._fd: int | None = None

    def acquire(self) -> None:
        self._mutex.acquire()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(self.path), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                if sys.platform == "win32":
                    import msvcrt

                    deadline = time.monotonic() + self.timeout
                    while True:
                        os.lseek(fd, 0, os.SEEK_SET)
                        try:
                            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                            break
                        except OSError:
                            if time.monotonic() >= deadline:
                                raise StateError("lock_timeout", f"等待文件锁超时: {self.path}")
                            time.sleep(0.01)
                    # 首字节必须在拿到字节锁之后再落: 两个进程首次打开同一空锁文件时, 持锁前写字节会
                    # 撞到他方持有的字节锁(WinError 33)抛裸 PermissionError; 持锁后字节 0 归本进程,
                    # 此时写入不会再与他方冲突。写失败归为 typed StateError, 不把裸 OSError 抛出去。
                    os.lseek(fd, 0, os.SEEK_SET)
                    if os.fstat(fd).st_size == 0:
                        try:
                            os.write(fd, b"\0")
                        except OSError as exc:
                            raise StateError("lock_init_failed", f"初始化锁文件失败: {self.path}") from exc
                else:
                    import fcntl

                    deadline = time.monotonic() + self.timeout
                    while True:
                        try:
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except OSError as exc:
                            if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                                raise
                            if time.monotonic() >= deadline:
                                raise StateError("lock_timeout", f"等待文件锁超时: {self.path}") from exc
                            time.sleep(0.01)
            except BaseException:
                os.close(fd)
                raise
            self._fd = fd
        except BaseException:
            self._mutex.release()
            raise

    def release(self) -> None:
        fd, self._fd = self._fd, None
        try:
            if fd is not None:
                if sys.platform == "win32":
                    import msvcrt

                    try:
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    finally:
                        os.close(fd)
                else:
                    import fcntl

                    try:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    finally:
                        os.close(fd)
        finally:
            self._mutex.release()

    @contextmanager
    def locked(self):
        self.acquire()
        try:
            yield
        finally:
            self.release()


# ------------------------------------------------------------------ 路径/会话根


def canonical_repo_root(root) -> str:
    """解析并校验 canonical 仓库根: 必须存在、是目录且含 .commands 子目录。"""
    if not isinstance(root, (str, os.PathLike)):
        raise StateError("bad_root", f"仓库根非法: 需要路径, 收到 {type(root).__name__}")
    raw = os.fspath(root)
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw or "\r" in raw or "\n" in raw:
        raise StateError("bad_root", f"仓库根非法: {raw!r}")
    path = Path(raw)
    if not path.is_dir():
        raise StateError("bad_root", f"仓库根不存在或不是目录: {raw}")
    resolved = os.path.realpath(os.path.abspath(raw))
    if not os.path.isdir(os.path.join(resolved, ".commands")):
        raise StateError("bad_root", f"仓库根缺少 .commands 目录: {resolved}")
    return os.path.normpath(resolved)


def root_key(root) -> str:
    """仓库根比较键: 规范化后按平台大小写规则折叠(Windows 不区分大小写)。"""
    if root is None:
        return ""
    text = os.fspath(root) if isinstance(root, os.PathLike) else str(root)
    text = text.strip()
    if not text:
        return ""
    return os.path.normcase(os.path.normpath(text))


def is_within_root(root, path) -> bool:
    """path 规范化后是否位于 root 内(含 root 本身或其子目录); 用于同根子目录归一放行。"""
    try:
        root_norm = os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(root))))
        path_norm = os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(path))))
        return os.path.commonpath([root_norm, path_norm]) == root_norm
    except (OSError, ValueError, TypeError):
        return False


# ------------------------------------------------------------------ 会话存储


class SessionStore:
    """会话/token 登记表(sessions/registry.json), 跨进程锁保护, 全部落盘原子替换。"""

    def __init__(self, data_dir=None, *, idle_ttl=DEFAULT_IDLE_TTL_SECONDS):
        self.data_dir = Path(data_dir) if data_dir is not None else default_data_dir()
        self.idle_ttl = require_positive_number(idle_ttl, "idle_ttl")
        self.dir = self.data_dir / "sessions"
        self.registry_path = self.dir / "registry.json"
        self._lock = FileLock(self.dir / "registry.lock")

    # ---- 内部工具(调用方需已持锁)

    @staticmethod
    def _empty_registry() -> dict:
        return {"version": REGISTRY_VERSION, "sessions": {}, "tokens": {}, "aliases": {}}

    def _load(self) -> dict:
        data = read_json(self.registry_path)
        if data is None:
            return self._empty_registry()
        version = data.get("version")
        if version != REGISTRY_VERSION:
            raise StateError("corrupt_registry", f"会话登记表版本不支持: {version!r}(期望 {REGISTRY_VERSION})")
        sessions = data.get("sessions")
        tokens = data.get("tokens")
        aliases = data.get("aliases", {})
        if not isinstance(sessions, dict) or not isinstance(tokens, dict) or not isinstance(aliases, dict):
            raise StateError("corrupt_registry", "会话登记表结构损坏(sessions/tokens/aliases 必须是对象)")
        data["aliases"] = aliases
        return data

    def _save(self, registry: dict) -> None:
        atomic_write_json(self.registry_path, registry)

    @staticmethod
    def _validate_session_id(session_id) -> str:
        if not isinstance(session_id, str):
            raise StateError("bad_session_id", f"会话标识非法: 需要字符串, 收到 {type(session_id).__name__}")
        sid = session_id.strip()
        if not sid or len(sid) > _MAX_SESSION_ID_LEN:
            raise StateError("bad_session_id", f"会话标识非法: 长度须在 1..{_MAX_SESSION_ID_LEN} 之间")
        if any(ch in sid for ch in "\x00\r\n"):
            raise StateError("bad_session_id", "会话标识不能含 NUL 或换行")
        return sid

    @staticmethod
    def _resolve_alias(registry: dict, sid: str) -> str:
        seen = set()
        current = sid
        while current in registry["aliases"] and current not in seen:
            seen.add(current)
            current = registry["aliases"][current]
        return current

    @staticmethod
    def _token_index(registry: dict, display_token: str) -> str | None:
        try:
            return host_ids.token_key(display_token)
        except IdentifierError:
            return None

    def _drop_token(self, registry: dict, record: dict) -> None:
        key = self._token_index(registry, str(record.get("token") or ""))
        if key is not None and registry["tokens"].get(key) == record.get("id"):
            registry["tokens"].pop(key, None)
            return
        # 兜底: token 文本损坏或映射到别名时按值清理
        for tok_key, owner in list(registry["tokens"].items()):
            if self._resolve_alias(registry, str(owner)) == self._resolve_alias(registry, str(record.get("id"))):
                registry["tokens"].pop(tok_key, None)

    def _expire_all(self, registry: dict, now: float) -> int:
        expired = 0
        for sid, record in registry["sessions"].items():
            if not isinstance(record, dict) or record.get("ended_at") is not None:
                continue
            last = record.get("last_used_at", record.get("created_at", 0.0))
            try:
                last_f = float(last)
            except (TypeError, ValueError):
                last_f = 0.0
            if now - last_f > self.idle_ttl:
                record["ended_at"] = now
                record["end_reason"] = "idle_ttl"
                self._drop_token(registry, record)
                expired += 1
        return expired

    def _new_token(self, registry: dict, preferred: str | None = None) -> str:
        if preferred:
            try:
                display = host_ids.validate_token(preferred)
            except IdentifierError:
                display = None
            if display is not None and host_ids.token_key(display) not in registry["tokens"]:
                return display
        for _ in range(32):
            candidate = host_ids.new_token()
            if host_ids.token_key(candidate) not in registry["tokens"]:
                return candidate
        raise StateError("token_exhausted", "无法生成未登记的 token")

    def _create_record(self, registry: dict, sid: str, canon_root: str, now: float, preferred: str | None) -> dict:
        token = self._new_token(registry, preferred)
        return {
            "id": sid,
            "token": token,
            "root": canon_root,
            "created_at": now,
            "last_used_at": now,
            "ended_at": None,
            "end_reason": None,
        }

    @staticmethod
    def _token_owner_active(registry: dict, token_display: str) -> tuple[str | None, dict | None]:
        key = host_ids.token_key(token_display)
        owner_sid = registry["tokens"].get(key)
        if not owner_sid:
            return None, None
        primary = SessionStore._resolve_alias(registry, owner_sid)
        record = registry["sessions"].get(primary)
        if not isinstance(record, dict) or record.get("ended_at") is not None:
            return None, None
        return primary, record

    # ---- 公开 API

    def ensure_session(self, root, session_id, *, clone_token: str | None = None, now=None) -> dict:
        """幂等取/建会话: 同标识复用有效 token; 同 clone token 并入父会话; 跨根拒绝。"""
        sid = self._validate_session_id(session_id)
        canon_root = canonical_repo_root(root)
        now_f = _require_now(now)
        if clone_token is not None and not isinstance(clone_token, str):
            raise StateError("bad_token", "clone_token 必须是字符串或 None")
        with self._lock.locked():
            registry = self._load()
            changed = self._expire_all(registry, now_f) > 0
            primary = self._resolve_alias(registry, sid)
            record = registry["sessions"].get(primary)

            if isinstance(record, dict) and record.get("ended_at") is None:
                stored_root = str(record.get("root") or "")
                if root_key(stored_root) != root_key(canon_root):
                    if changed:
                        self._save(registry)
                    raise StateError(
                        "root_mismatch",
                        f"当前会话已绑定 clone {stored_root}; 跨根请求被拒: {canon_root}",
                    )
                try:
                    display = host_ids.validate_token(str(record.get("token") or ""))
                    if host_ids.token_key(display) not in registry["tokens"]:
                        raise IdentifierError("unregistered", "token 未登记")
                except IdentifierError:
                    # 有效 token 绝不轮换; 仅登记表里的 token 本身损坏/脱登记时重建
                    self._drop_token(registry, record)
                    record["token"] = self._new_token(registry, clone_token)
                    record["last_used_at"] = now_f
                    registry["tokens"][host_ids.token_key(record["token"])] = primary
                    changed = True
                else:
                    record["token"] = display
                    record["last_used_at"] = now_f
                    changed = True
                if changed:
                    self._save(registry)
                return dict(record)

            # 没有活跃会话(新建 / 原会话已结束或过期): 先看 clone 兜底 token 能否并入/登记
            preferred: str | None = None
            if clone_token:
                try:
                    clone_display = host_ids.validate_token(clone_token)
                except IdentifierError:
                    clone_display = None
                if clone_display is not None:
                    owner_primary, owner_record = self._token_owner_active(registry, clone_display)
                    if owner_record is not None:
                        if root_key(str(owner_record.get("root") or "")) == root_key(canon_root):
                            # 同 clone token -> 并入父会话(别名), 不拆会话不换 token
                            owner_record["last_used_at"] = now_f
                            if sid != owner_primary:
                                registry["aliases"][sid] = owner_primary
                            self._save(registry)
                            return dict(owner_record)
                        # 已绑定其它根的会话 token: 不跨根复用, 新建 token
                    else:
                        preferred = clone_display

            if primary != sid:
                registry["aliases"].pop(sid, None)  # 旧别名指向已结束会话: 新会话直接挂回 sid
            if isinstance(record, dict):
                self._drop_token(registry, record)
            new_record = self._create_record(registry, sid, canon_root, now_f, preferred)
            registry["sessions"][sid] = new_record
            registry["tokens"][host_ids.token_key(new_record["token"])] = sid
            self._save(registry)
            return dict(new_record)

    def ensure_token(self, root, session_id, *, clone_token: str | None = None, now=None) -> str:
        """ensure_session 的 token 便捷入口(返回展示形态 token)。"""
        return str(self.ensure_session(root, session_id, clone_token=clone_token, now=now)["token"])

    def register_token(self, token: str, root, session_id: str | None = None, *, now=None) -> dict:
        """登记一个已构造好的有效 token 并绑定仓库根; 同根同 token 幂等, 跨根/跨会话冲突报错。"""
        if not isinstance(token, str):
            raise StateError("bad_token", f"token 非法: 需要字符串, 收到 {type(token).__name__}")
        display = host_ids.validate_token(token)  # 格式 -> 校验位(顺序与校验口径统一由 host_ids 保证)
        canon_root = canonical_repo_root(root)
        now_f = _require_now(now)
        sid = (
            self._validate_session_id(session_id)
            if session_id is not None
            else f"token:{host_ids.token_key(display)}"
        )
        with self._lock.locked():
            registry = self._load()
            changed = self._expire_all(registry, now_f) > 0
            key = host_ids.token_key(display)
            owner_primary, owner_record = self._token_owner_active(registry, display)
            if owner_record is not None:
                if root_key(str(owner_record.get("root") or "")) != root_key(canon_root):
                    if changed:
                        self._save(registry)
                    raise StateError(
                        "token_conflict",
                        f"token 已登记到其它 clone: {owner_record.get('root')}(请求根 {canon_root})",
                    )
                if sid != owner_primary:
                    mapped = self._resolve_alias(registry, sid)
                    if mapped != owner_primary:
                        existing = registry["sessions"].get(mapped)
                        if isinstance(existing, dict) and existing.get("ended_at") is None:
                            if changed:
                                self._save(registry)
                            raise StateError("session_conflict", f"会话标识已归属另一活跃会话: {sid}")
                owner_record["last_used_at"] = now_f
                if sid != owner_primary:
                    registry["aliases"][sid] = owner_primary
                self._save(registry)
                return dict(owner_record)

            primary = self._resolve_alias(registry, sid)
            existing = registry["sessions"].get(primary)
            if isinstance(existing, dict) and existing.get("ended_at") is None:
                try:
                    same = host_ids.token_key(str(existing.get("token") or "")) == key
                except IdentifierError:
                    same = False
                if not same:
                    if changed:
                        self._save(registry)
                    raise StateError("session_conflict", f"会话 {sid} 已登记另一个 token")
                if root_key(str(existing.get("root") or "")) != root_key(canon_root):
                    if changed:
                        self._save(registry)
                    raise StateError("root_mismatch", f"当前会话已绑定 clone {existing.get('root')}; 跨根请求被拒: {canon_root}")
                existing["last_used_at"] = now_f
                self._save(registry)
                return dict(existing)

            if primary != sid:
                registry["aliases"].pop(sid, None)
            record = self._create_record(registry, sid, canon_root, now_f, display)
            registry["sessions"][sid] = record
            registry["tokens"][key] = sid
            self._save(registry)
            return dict(record)

    def resolve_token(self, raw_token: str, *, now=None, touch: bool = True) -> dict:
        """校验 token 并返回其活跃会话: 顺序固定 格式 -> 校验位 -> 登记表, 失败抛 IdentifierError。"""
        display = host_ids.validate_token(raw_token)  # 格式 / 校验位
        now_f = _require_now(now)
        with self._lock.locked():
            registry = self._load()
            changed = self._expire_all(registry, now_f) > 0
            key = host_ids.token_key(display)
            owner_sid = registry["tokens"].get(key)
            if not owner_sid:
                if changed:
                    self._save(registry)
                raise IdentifierError("unregistered", "token 未登记")
            primary = self._resolve_alias(registry, str(owner_sid))
            record = registry["sessions"].get(primary)
            if not isinstance(record, dict) or record.get("ended_at") is not None:
                registry["tokens"].pop(key, None)
                self._save(registry)
                raise IdentifierError("unregistered", "token 未登记")
            if touch:
                record["last_used_at"] = now_f
                changed = True
            if changed:
                self._save(registry)
            return dict(record)

    def end_session(self, session_id: str, *, now=None, reason: str = "ended") -> bool:
        """结束会话并吊销其 token; 返回是否真正结束了活跃会话。"""
        sid = self._validate_session_id(session_id)
        now_f = _require_now(now)
        with self._lock.locked():
            registry = self._load()
            changed = self._expire_all(registry, now_f) > 0
            primary = self._resolve_alias(registry, sid)
            record = registry["sessions"].get(primary)
            ended = False
            if isinstance(record, dict) and record.get("ended_at") is None:
                record["ended_at"] = now_f
                record["end_reason"] = reason
                self._drop_token(registry, record)
                ended = True
                changed = True
            if changed:
                self._save(registry)
            return ended

    def cleanup_expired(self, *, now=None) -> int:
        """清理空闲超 TTL 的会话(吊销 token 并标 ended); 返回本次清理数量。"""
        now_f = _require_now(now)
        with self._lock.locked():
            registry = self._load()
            count = self._expire_all(registry, now_f)
            if count:
                self._save(registry)
            return count

    def list_sessions(self, *, now=None, include_ended: bool = False) -> list[dict]:
        """列出会话(默认只含活跃, 按 created_at 排序); 顺带执行空闲 TTL 清理。"""
        now_f = _require_now(now)
        with self._lock.locked():
            registry = self._load()
            changed = self._expire_all(registry, now_f) > 0
            if changed:
                self._save(registry)
            items = [
                dict(rec)
                for rec in registry["sessions"].values()
                if isinstance(rec, dict) and (include_ended or rec.get("ended_at") is None)
            ]
        items.sort(key=lambda rec: (float(rec.get("created_at") or 0.0), str(rec.get("id") or "")))
        return items

    @staticmethod
    def session_allows_cwd(session: dict, cwd) -> bool:
        """会话根绑定校验: cwd 须位于会话绑定的 canonical 仓库根内(含根与子目录)。"""
        if not isinstance(session, dict) or not session.get("root"):
            return False
        return is_within_root(str(session["root"]), cwd)


# ------------------------------------------------------------------ 作业存储


class JobStore:
    """作业记录存储(jobs/<JOBKEY>.json): 每作业独立文件原子写; daemon 单实例为唯一写者。"""

    def __init__(self, data_dir=None):
        self.data_dir = Path(data_dir) if data_dir is not None else default_data_dir()
        self.dir = self.data_dir / "jobs"
        self.logs_dir = self.data_dir / "logs"
        self._lock = threading.RLock()

    def _path_for_display(self, display_id: str) -> Path:
        return self.dir / f"{host_ids.job_key(display_id)}.json"

    def _write(self, record: dict) -> None:
        error = record.get("error")
        if isinstance(error, str):
            record = dict(record)
            record["error"] = redact_credentials(error)
        atomic_write_json(self._path_for_display(str(record["id"])), record)

    def create_job(
        self,
        *,
        session_id: str,
        root: str,
        cwd: str,
        task: str,
        args=(),
        now=None,
        timeout_seconds=None,
        job_max_seconds=None,
        job_id: str | None = None,
        extra: dict | None = None,
    ) -> dict:
        """新建 queued 作业记录并原子落盘; job_id 缺省随机生成(Damm 校验)。"""
        for name, value in (("session_id", session_id), ("root", root), ("cwd", cwd), ("task", task)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} 必须是非空字符串")
            if any(ch in value for ch in "\x00\r\n"):
                raise ValueError(f"{name} 不能含 NUL 或换行")
        if isinstance(args, (str, bytes)) or not isinstance(args, (list, tuple)):
            raise ValueError("args 必须是字符串列表")
        arg_list = list(args)
        for arg in arg_list:
            if not isinstance(arg, str):
                raise ValueError("args 必须全部是字符串")
            if any(ch in arg for ch in "\x00\r\n"):
                raise ValueError("args 不能含 NUL 或换行")
        if timeout_seconds is not None:
            timeout_seconds = require_positive_number(timeout_seconds, "timeout_seconds")
        if job_max_seconds is not None:
            job_max_seconds = require_positive_number(job_max_seconds, "job_max_seconds")
        created = _require_now(now)
        with self._lock:
            self.dir.mkdir(parents=True, exist_ok=True)
            if job_id is not None:
                display = host_ids.validate_job_id(job_id)
                path = self._path_for_display(display)
                if path.exists():
                    raise StateError("job_exists", f"作业 id 已存在: {display}")
            else:
                display = None
                for _ in range(32):
                    candidate = host_ids.new_job_id()
                    if not self._path_for_display(candidate).exists():
                        display = candidate
                        break
                if display is None:
                    raise StateError("job_id_exhausted", "无法生成未占用的作业 id")
            record = {
                "version": JOB_RECORD_VERSION,
                "id": display,
                "session_id": session_id,
                "root": root,
                "cwd": cwd,
                "task": task,
                "args": arg_list,
                "status": "queued",
                "created_at": created,
                "queued_at": created,
                "started_at": None,
                "finished_at": None,
                "elapsed": None,
                "rc": None,
                "timed_out": False,
                "log_path": None,
                "timeout_seconds": timeout_seconds,
                "job_max_seconds": job_max_seconds,
                "pid": None,
                "error": None,
            }
            if extra:
                for key, value in extra.items():
                    if key not in record:
                        record[key] = value
            self._write(record)
            return dict(record)

    def get_job(self, job_id: str) -> dict | None:
        """按作业 id(宽松归一 + Damm 校验)读记录; 不存在返回 None, 非法 id 抛 IdentifierError。"""
        display = host_ids.validate_job_id(job_id)
        with self._lock:
            data = read_json(self._path_for_display(display))
        if data is None:
            return None
        if data.get("id") != display:
            raise StateError("corrupt_job", f"作业文件 id 与文件名不符: {data.get('id')!r} != {display}")
        return data

    def require_job(self, job_id: str) -> dict:
        record = self.get_job(job_id)
        if record is None:
            raise StateError("job_not_found", f"作业不存在: {job_id}")
        return record

    def update_job(self, job_id: str, **fields) -> dict:
        """原子读改写单个作业记录(不允许改 id/version); 返回更新后的记录副本。"""
        if "id" in fields or "version" in fields:
            raise ValueError("不能修改作业的 id/version")
        if isinstance(fields.get("error"), str):
            fields = dict(fields)
            fields["error"] = redact_credentials(fields["error"])
        with self._lock:
            record = self.require_job(job_id)
            record.update(fields)
            self._write(record)
            return dict(record)

    def list_jobs(self) -> list[dict]:
        """列出全部作业记录, 按 created_at / id 升序; 只认 *.json(忽略临时文件)。"""
        with self._lock:
            if not self.dir.is_dir():
                return []
            records = []
            for path in sorted(self.dir.glob("*.json")):
                if path.name.startswith("."):
                    continue
                data = read_json(path)
                if data is None:
                    continue
                if not isinstance(data.get("id"), str):
                    raise StateError("corrupt_job", f"作业记录缺少 id: {path}")
                records.append(data)
        records.sort(key=lambda rec: (float(rec.get("created_at") or 0.0), str(rec.get("id") or "")))
        return records

    def mark_unfinished_interrupted(self, *, now=None) -> list[str]:
        """daemon 重启恢复: 把所有非终态作业(queued/running/...)标 interrupted, 不重放; 返回受影响 id。"""
        finished = _require_now(now)
        affected: list[str] = []
        with self._lock:
            for record in self.list_jobs():
                if record.get("status") in TERMINAL_STATUSES:
                    continue
                started = record.get("started_at")
                elapsed = None
                if isinstance(started, (int, float)) and not isinstance(started, bool):
                    elapsed = max(0.0, finished - float(started))
                record["status"] = "interrupted"
                record["finished_at"] = finished
                record["elapsed"] = elapsed
                record["timed_out"] = False
                record["error"] = "daemon_restart"
                self._write(record)
                affected.append(str(record["id"]))
        return affected