"""闸门凭据模块(计划 26-12-01-0327 P2): 按闸门粒度内容指纹的复用判定与缓存读写。

纯函数式: 所有入口接受 root: Path, 不依赖 cwd / import 时常量; 任一输入不可读 ->
指纹 None / 缓存空 dict / 静默跳过(fail-closed, 下次必真跑)。复用不刷新时间戳,
TTL 3 小时, 跑红清凭据; 写/清由调用方(P3 gate/commit 接线)负责, 本模块只读写缓存文件。

口径(评审 F1/F2, 计划 D6):
- 面 hash = 该闸门 match 命中的当前工作区文件内容(临时 GIT_INDEX_FILE: read-tree --empty
  + add -A -- <match 命中且当前存在的文件> + write-tree, 不碰真实 index) + run 命令串
  + 共享输入。路径并集 = HEAD tree + index + untracked + changed, 全部经 _pipeline.hit
  过滤; 纳入 HEAD 路径是为了让「删除 match 面文件」也能改变 tree hash(删除侧靠缺席体现)。
  空 index 起步是关键: 带入完整 HEAD 会让非 match 面文件(如 README)随 HEAD 漂进 quick 指纹。
- 共享输入 = 版本快照(sys.version + pytest 版本) + env 白名单(TMPDIR/_COV_MEASURING/CI)
  + 测试配置白名单(pyproject.toml/conftest.py/uv.lock/.commands/test/**)
  + 闸门定义与引擎(.my-commit-flow.toml/.commands/my-commit-flow/**)。
  改 run/match 或 hit()/gate.py 必须使凭据失效(F1)。
- run 含 <changed:> / <each:> 占位符的闸门直接不启用复用(F2 简化路径): 这类闸门结果
  依赖 changed 面, 同内容不同 changed 集合不可复用, gate_fingerprint 返回 None。
- match 含空串 "" 哨兵的闸门不复用(评审留痕 / skill 链接同步等「每次提交都命中」闸门):
  这类闸门按 _pipeline.gates_for 设计每次提交都命中, 结果依赖 git 历史 / 远端状态, 非纯内容
  函数; _match_tree 对空 match 得恒空树 → 指纹恒定, HEAD 前进后仍会复用旧绿凭据、静默跳过
  本该每次真跑的闸门。gate_fingerprint 同 <changed:> 返回 None。
- 共享输入文件缺失用 <missing> 标记纳入(稳定状态, 之后创建即变); 存在但读异常 -> None。
  版本快照取值失败只落 unavailable 标记, 不硬失败(自洽且稳定)。

守阵: test_gate_cache.py(17 条真 git 场景, 复用 test_commit.py 的 run_capture 范式)。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _pipeline import hit, run_capture  # noqa: E402

CACHE_REL = ".git/gate-reuse-cache.json"
TTL_SECONDS = 3 * 3600  # D8: 凭据 TTL 3 小时, 从最后一次真跑算起

ENV_KEYS = ("TMPDIR", "_COV_MEASURING", "CI")
SHARED_FILES = ("pyproject.toml", "conftest.py", "uv.lock", ".my-commit-flow.toml")
SHARED_TREES = (".commands/test", ".commands/my-commit-flow")


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _as_str_list(value: object) -> str:
    """把 gate 的 run/match 字段稳定串化(list / 裸串都接受)。"""
    if isinstance(value, (list, tuple)):
        return " | ".join(str(x) for x in value)
    return str(value)


def _git_capture(root: Path, args: list[str], env: dict | None = None) -> subprocess.CompletedProcess | None:
    """git 调用: 失败 / 超时 / 异常一律 None(fail-closed), 不抛、不静默重试。"""
    try:
        proc = run_capture(["git", *args], cwd=root, env=env)
    except OSError:
        return None
    return proc if proc.returncode == 0 else None


def _version_snapshot() -> str:
    """版本快照: 同一进程稳定; pytest 缺失只落标记, 不硬失败(见模块 docstring)。"""
    try:
        import pytest  # noqa: PLC0415

        pytest_ver = str(pytest.__version__)
    except Exception:
        pytest_ver = "unavailable"
    return f"python={sys.version}|pytest={pytest_ver}"


def _env_snapshot() -> str:
    return "|".join(f"{key}={os.environ.get(key, '<unset>')}" for key in ENV_KEYS)


def _read_hash(root: Path, rel: str) -> str:
    """读工作区当前内容并 hash; 缺失落 <missing> 标记, 其余 OSError 冒泡(fail-closed)。"""
    try:
        data = (root / rel).read_bytes()
    except FileNotFoundError:
        return f"{rel}=<missing>"
    return f"{rel}={hashlib.sha256(data).hexdigest()}"


def _shared_inputs_digest(root: Path) -> str | None:
    """测试配置 + 闸门定义/引擎的工作区当前内容摘要; 不可读返回 None。"""
    parts: list[str] = []
    try:
        for rel in SHARED_FILES:
            parts.append(_read_hash(root, rel))
        for tree in SHARED_TREES:
            base = root / tree
            if not base.exists():
                parts.append(f"{tree}/=<missing>")
                continue
            files = sorted(
                p for p in base.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
            )
            for path in files:
                parts.append(_read_hash(root, path.relative_to(root).as_posix()))
    except OSError:
        return None
    return _digest("\n".join(parts))


def _match_tree(root: Path, gate: dict, changed: list[str]) -> str | None:
    """match 命中面的当前工作区 tree hash(临时 index, 不碰真实 index); 失败 None。

    路径经 pathspec-from-file(NUL 分隔)喂给 git add, 不走 argv —— match 面可能命中数千文件,
    拼 argv 会撞 Windows 命令行长度上限(同 _pipeline 的命令行守卫), 失败即 fail-closed。
    """
    patterns = gate.get("match", [])
    quiet = ["-c", "core.quotepath=off"]  # 非 ASCII 路径不转成带引号的八进制串
    head = _git_capture(root, [*quiet, "ls-tree", "-r", "--name-only", "HEAD"])
    staged = _git_capture(root, [*quiet, "ls-files"])
    others = _git_capture(root, [*quiet, "ls-files", "--others", "--exclude-standard"])
    if head is None or staged is None or others is None:
        return None

    paths: set[str] = set()
    for proc in (head, staged, others):
        for line in proc.stdout.splitlines():
            if line and hit([line], patterns):
                paths.add(line)
    for path in changed:
        if path and hit([path], patterns):
            paths.add(path)

    # 只把**当前工作区仍存在**的 match 面文件写进临时 index —— read-tree --empty 起步,
    # 不带入 HEAD 里非 match 面的文件(否则纯文档改动会随 HEAD 漂进 quick 指纹, 违反 D6)。
    # 已删除的路径自然缺席, tree 随之变化(覆盖 git rm / git mv 的删除侧)。
    present = sorted(p for p in paths if (root / p).is_file())
    idx = psfile = ""
    try:
        fd, idx = tempfile.mkstemp(prefix="gate-cache-", suffix=".idx")
        os.close(fd)
        fd2, psfile = tempfile.mkstemp(prefix="gate-cache-", suffix=".paths")
        os.close(fd2)
    except OSError:
        for path in (idx, psfile):
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass
        return None
    env = os.environ.copy()
    env["GIT_INDEX_FILE"] = idx
    try:
        if _git_capture(root, ["read-tree", "--empty"], env) is None:
            return None
        if present:
            try:
                with open(psfile, "wb") as fh:
                    for path in present:
                        fh.write(f":(literal){path}".encode("utf-8") + b"\0")
            except OSError:
                return None
            add_args = ["add", "-A", f"--pathspec-from-file={psfile}", "--pathspec-file-nul"]
            if _git_capture(root, add_args, env) is None:
                return None
        tree = _git_capture(root, ["write-tree"], env)
        if tree is None:
            return None
        return tree.stdout.strip() or None
    finally:
        for path in (idx, psfile):
            try:
                os.unlink(path)
            except OSError:
                pass


def gate_fingerprint(
    root: Path,
    gate: dict,
    changed: list[str],
    now: float | None = None,
) -> str | None:
    """单闸门面 hash(sha256 hex); 任一输入不可读 / changed 驱动 / 空串哨兵闸门 -> None。

    `now` 仅为签名对称保留, 不进指纹 —— 指纹只依赖内容 + 命令 + 配置 + 环境,
    否则时间戳变化会自己把凭据打死, 复用无从谈起。
    """
    del now  # 签名保留, 刻意不参与 hash
    run_str = _as_str_list(gate.get("run", []))
    if "<changed:" in run_str or "<each:" in run_str:
        return None  # F2: changed 驱动闸门不启用复用, 不进缓存
    # match 含空串哨兵 = gates_for 口径下每次提交都命中, 结果依赖 git 历史/远端,
    # 非纯内容函数; 空 match 面得恒空树 → 指纹恒定 → HEAD 前进后误复用旧绿凭据。
    if "" in gate.get("match", []):
        return None
    tree = _match_tree(root, gate, changed)
    if tree is None:
        return None
    shared = _shared_inputs_digest(root)
    if shared is None:
        return None
    blob = "\n".join((
        f"tree={tree}",
        f"run={run_str}",
        f"version={_version_snapshot()}",
        f"env={_env_snapshot()}",
        f"shared={shared}",
    ))
    return _digest(blob)


def load_cache(root: Path) -> dict[str, dict]:
    """读 .git/gate-reuse-cache.json; 损坏 / 不可读 -> {} (fail-closed)。"""
    path = Path(root) / CACHE_REL
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_cache(root: Path, cache: dict) -> None:
    """写 .git/gate-reuse-cache.json; 不可写 -> 静默跳过(下次必真跑)。"""
    path = Path(root) / CACHE_REL
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            json.dump(cache, fh, ensure_ascii=True, sort_keys=True)
    except OSError:
        pass


def _gate_key(gate: dict) -> str:
    """闸门身份 = note + run + match 的稳定串; note 重名也被 run/match 区分开。"""
    raw = "\x1f".join((
        str(gate.get("note", "")),
        _as_str_list(gate.get("run", [])),
        _as_str_list(gate.get("match", [])),
    ))
    return _digest(raw)


def _format_time(value: object) -> str:
    try:
        return datetime.datetime.fromtimestamp(float(value)).strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, ValueError, TypeError, OverflowError):
        return "未知时刻"


def resolve_reuse(
    root: Path,
    gate: dict,
    changed: list[str],
    now: float,
    force: bool = False,
) -> tuple[bool, dict | None, str]:
    """判定是否复用: (是否复用, 凭据条目或 None, 含指纹摘要/真跑时刻的原因串)。

    纯函数, 不改 cache(写/清由调用方做); 复用不刷新时间戳。
    """
    stamp = _format_time(now)
    if force:
        return False, None, f"强制真跑(--no-gate-reuse): 跳过凭据判定, 时刻 {stamp}"
    fp = gate_fingerprint(root, gate, changed, now)
    if fp is None:
        return False, None, f"不可判定(fail-closed): 指纹计算失败, 真跑, 时刻 {stamp}"
    entry = load_cache(root).get(_gate_key(gate))
    if not isinstance(entry, dict):
        return False, None, f"未复用: 无凭据条目(指纹 {fp[:8]}), 真跑, 时刻 {stamp}"
    ran_at = entry.get("ran_at")
    try:
        age = now - float(ran_at)
    except (TypeError, ValueError):
        age = float("inf")
    when = _format_time(ran_at)
    if entry.get("fingerprint") != fp:
        old = str(entry.get("fingerprint"))[:8]
        return False, entry, f"未复用: 指纹不同(当前 {fp[:8]} / 凭据 {old}), 真跑于 {when}, 时刻 {stamp}"
    if age > TTL_SECONDS:
        return False, entry, f"未复用: 凭据过期({int(age)}s > {TTL_SECONDS}s), 指纹 {fp[:8]}, 真跑于 {when}"
    if entry.get("result") != "green":
        return False, entry, f"未复用: 上次非绿, 指纹 {fp[:8]}, 真跑于 {when}"
    return True, entry, (
        f"闸门复用: 指纹 {fp[:8]}, 真跑于 {when} —— "
        f"同指纹 + TTL {int(age)}s/{TTL_SECONDS}s + 上次绿, 判定时刻 {stamp}"
    )


def mark_result(root: Path, gate: dict, fp: str | None, ok: bool, now: float) -> None:
    """真跑后记账: 绿覆写凭据, 红删该闸门条目; fp=None 的 fail-closed 闸门不进缓存。"""
    if fp is None:
        return
    cache = load_cache(root)
    key = _gate_key(gate)
    if ok:
        cache[key] = {"fingerprint": fp, "ran_at": now, "result": "green"}
    else:
        cache.pop(key, None)
    save_cache(root, cache)
