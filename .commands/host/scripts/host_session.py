"""宿主转发守护进程 S3a: host_session.ensure_token(root, session_id) -> str 衔接层。

由 commands 引擎 run.py 的 _host_ensure_token 通过 _host_load_module 动态加载调用:
 - 主路径: 按 harness 会话标识(MCP_VM_CONVERSATION_ID)幂等映射到 token, 持久化在 daemon
   数据目录 sessions/registry.json(跨进程锁 + 原子写)。
 - clone 内已有有效兜底 token 文件 <root>/.commands/host/session.token 时:
   若该 token 属于同根活跃会话则并入父会话(别名); 未登记则直接登记为本会话 token, 不轮换。
 - token 文件读 OSError 原样上抛(瞬时冲突不轮换有效 token); 内容损坏/校验失效则忽略并新建。
 - 会话绑定 canonical 仓库根(存在且含 .commands), 跨根 ensure 抛 StateError(root_mismatch)。
"""
from __future__ import annotations

from pathlib import Path

import host_ids
from host_ids import IdentifierError
from host_state import SessionStore, default_data_dir

SESSION_TOKEN_REL = Path(".commands") / "host" / "session.token"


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


def ensure_token(root, session_id: str, *, data_dir=None, now=None) -> str:
    """幂等取/建当前会话 token(展示形态); root 为仓库根, session_id 为 harness 会话标识。"""
    store = SessionStore(data_dir if data_dir is not None else default_data_dir())
    clone_token = read_clone_token(root)
    record = store.ensure_session(root, session_id, clone_token=clone_token, now=now)
    return str(record["token"])