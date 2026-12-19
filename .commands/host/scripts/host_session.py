"""宿主转发守护进程 S3a: host_session.ensure_token(root, session_id) -> str 衔接层。

由 commands 引擎 run.py 的 _host_ensure_token 通过 _host_load_module 动态加载调用:
 - 主路径: 按 harness 会话标识幂等映射到 token, 持久化在 daemon 数据目录
   sessions/registry.json(跨进程锁 + 原子写)。标识来源按 SESSION_ID_ENVS 优先级取第一个非空值:
   MCP_VM_CONVERSATION_ID(DoubaoWork harness 实测注入, 名字来自其 MCP VM 层, 属 vendor 约定而非公开契约)
   → CODEBUDDY_SESSION_ID(WorkBuddy harness)。
   两个 harness 各自注入其一, 语义同为当前会话 id; 都不存在时返回空串走 clone token 兜底。
 - clone 内已有有效兜底 token 文件 <root>/.commands/host/session.token 时:
   若该 token 属于同根活跃会话则并入父会话(别名); 未登记则直接登记为本会话 token, 不轮换。
 - token 文件读 OSError 原样上抛(瞬时冲突不轮换有效 token); 内容损坏/校验失效则忽略并新建。
 - 会话绑定 canonical 仓库根(存在且含 .commands), 跨根 ensure 抛 StateError(root_mismatch)。
"""
from __future__ import annotations

import hashlib
import os
import sys
import time
from pathlib import Path

import host_ids
import host_state
from host_ids import IdentifierError
from host_state import FileLock, SessionStore, StateError, default_data_dir

SESSION_TOKEN_REL = Path(".commands") / "host" / "session.token"
# harness 会话标识候选, 按优先级取第一个非空值; 各 harness 只注入其一。
# MCP_VM_CONVERSATION_ID 与 commands 引擎 run.py 的 HOST_SESSION_ENVS 首选同值(DoubaoWork vendor 约定)。
SESSION_ID_ENVS = ("MCP_VM_CONVERSATION_ID", "CODEBUDDY_SESSION_ID")
SESSION_ID_ENV = SESSION_ID_ENVS[0]  # 兼容别名: 历史调用方/测试引用首选变量名


def read_clone_token(root) -> str | None:
    """读 clone 兜底 token 文件并校验; 不存在/内容无效返回 None; OSError 原样上抛。"""
    path = Path(root) / SESSION_TOKEN_REL
    try:
        if not path.is_file():
            return None
        raw = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except UnicodeDecodeError:
        return None  # 文件内容损坏(非 UTF-8): 按无效 token 忽略并新建
    try:
        return str(host_ids.validate_token(raw))
    except IdentifierError:
        return None


def ensure_token(root, session_id: str, *, data_dir=None, now=None, clone_token=None) -> str:
    """幂等取/建当前会话 token(展示形态); root 为仓库根, session_id 为 harness 会话标识。

    clone_token 为 None 时读 clone 内兜底 token 文件作为首选复用凭据; 显式传入则用传入值。
    """
    store = SessionStore(data_dir if data_dir is not None else default_data_dir())
    preferred = read_clone_token(root) if clone_token is None else clone_token
    record = store.ensure_session(root, session_id, clone_token=preferred, now=now)
    return str(record["token"])


def current_session_id(environ=None) -> str:
    """当前 harness 会话标识: 按 SESSION_ID_ENVS 优先级取第一个非空值; 全缺失返回空串。

    DoubaoWork harness 注入 MCP_VM_CONVERSATION_ID(vendor 约定), WorkBuddy 注入 CODEBUDDY_SESSION_ID, 两者语义相同;
    同时存在时以 DoubaoWork 为首选(保持既有行为), 空串值跳过。
    """
    env = os.environ if environ is None else environ
    for key in SESSION_ID_ENVS:
        value = str(env.get(key, "") or "").strip()
        if value:
            return value
    return ""


def _restrict_token_file(path: Path) -> None:
    """建出空临时文件后、写明文前收紧权限: Windows 保护性 DACL(仅当前用户) / POSIX 0600。"""
    if sys.platform == "win32":
        host_state._restrict_windows_dacl(path)
    else:
        os.chmod(path, 0o600)


def _write_clone_token_secure(path: Path, token: str) -> None:
    """安全写 clone token 文件: 独占建空临时文件 -> 先限权 -> 再写 token 明文 -> 原子替换。

    与 commands 引擎 run.py 的 _host_token_file_ensure 同序: 创建到限权之间不落可读凭据。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{time.time_ns()}")
    fd = -1
    try:
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
        fd = os.open(str(tmp), flags, 0o600)
        _restrict_token_file(tmp)
        data = memoryview((token + "\n").encode("utf-8"))
        while data:
            written = os.write(fd, data)
            if not written:
                raise OSError("写入 token 文件未推进")
            data = data[written:]
        os.close(fd)
        fd = -1
        os.replace(tmp, path)
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def ensure_clone_token_file(root, *, data_dir=None, now=None) -> str:
    """兜底 token 文件 <root>/.commands/host/session.token: 读有效值或新建并登记到同根会话。

    新建走「独占建临时文件 -> 先限权(DACL/0600) -> 再写明文 -> 原子替换」; 以数据目录下的
    跨进程锁串行化, 并发调用不会各写一个 token 互相覆盖; 已登记同根 token 不轮换;
    文件里的有效 token 若已登记到其它 clone 根(token_conflict), 轮换新 token 覆盖并重新登记。
    """
    root_path = Path(root)
    store = SessionStore(data_dir if data_dir is not None else default_data_dir())
    canon_key = os.path.normcase(str(root_path.resolve()))
    lock_name = "clone-token-" + hashlib.sha256(canon_key.encode("utf-8")).hexdigest()[:16] + ".lock"
    lock = FileLock(store.dir / lock_name)
    with lock.locked():
        existing = read_clone_token(root)
        if existing is not None:
            try:
                record = store.register_token(existing, root, now=now)
                return str(record["token"])
            except StateError as exc:
                if getattr(exc, "code", None) != "token_conflict":
                    raise
                # 已登记到其它 clone 根: 不复用旧 token, 轮换新 token 覆盖本 clone 文件并登记
        token = str(host_ids.new_token())
        path = root_path / SESSION_TOKEN_REL
        _write_clone_token_secure(path, token)
        record = store.register_token(token, root, now=now)
        return str(record["token"])


def ensure_current_session(root, *, session_id: str | None = None, data_dir=None, now=None) -> dict:
    """当前调用面会话记录(含 id/token/root): 有会话标识走幂等映射, 无标识走 clone token 文件并登记。"""
    sid = current_session_id() if session_id is None else str(session_id or "").strip()
    store = SessionStore(data_dir if data_dir is not None else default_data_dir())
    if sid:
        clone_token = read_clone_token(root)
        return store.ensure_session(root, sid, clone_token=clone_token, now=now)
    token = ensure_clone_token_file(root, data_dir=data_dir, now=now)
    return store.resolve_token(token, now=now, touch=True)