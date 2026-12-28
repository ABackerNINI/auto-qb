"""命令层凭据缓存(issue 26-12-21-0427 架构重做)。

每个闸门命令**自己**做缓存: 手动跑 `commands run <task>` 与闸门跑同一条命令, 走同一套
身份 + 指纹 + 凭据读写, 因此任意一侧真跑绿后另一侧都能复用。调度层(my-commit-flow)只负责
执行, 既不判复用也不记账 —— 缓存逻辑不留在调度层是本模块存在的唯一理由。

设计约束:
- **命令身份单点**: `command_id` 由命令自己声明(如 `test.full`), 不读闸门配置、不看
  `--reason` 这类说明参数 —— 手动与闸门跑同一条命令必须得到同一个身份。
- **声明面**: 命令自己传 `surface`(fnmatch glob 列表, `*` 跨 `/`)。路径并集 = HEAD tree
  + index + untracked, 再按 surface 过滤; 已删除路径落 `<missing>`, 所以删除也能改指纹。
  直接读工作区文件算 sha256(不走临时 git index), 避免和调度层的 index 语义耦合。
- **共享输入**: 版本快照(sys.version + pytest 版本) + env 白名单(TMPDIR/_COV_MEASURING/CI)
  + 调用方 `extra` 稳定串。改了缓存算法或命令声明面必须让 `extra` 变化, 使旧凭据失效。
- **fail-closed**: 任一输入不可读 / git 调用失败 → 指纹 None → 真跑; 缓存损坏当空;
  指纹算不出 / 跑后树与判定时不同 → 不写绿凭据; 跑红清本命令条目。
- **不刷新时间戳**: 复用不延长 TTL, TTL 3 小时从最后一次真跑算起。

凭据文件沿用 `.git/gate-reuse-cache.json`, 但条目键改为命令身份(不再是闸门 note/run/match),
旧闸门身份条目读不到 → 自然失效, 不需要手工迁移。

守阵: tests/unit/test_command_cache.py。
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

CACHE_REL = ".git/gate-reuse-cache.json"
TTL_SECONDS = 3 * 3600  # 从最后一次真跑算起
ENV_KEYS = ("TMPDIR", "_COV_MEASURING", "CI")
FORCE_ENV = "COMMANDS_NO_GATE_REUSE"  # 调度层 --no-gate-reuse 透传给命令的桥(只传旗标, 不判缓存)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _git_capture(root: Path, args: list[str]) -> subprocess.CompletedProcess | None:
    """git 调用: 失败 / 超时 / 异常一律 None(fail-closed), 不抛、不静默重试。"""
    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=off", *args],
            cwd=str(root), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc if proc.returncode == 0 else None


def _version_snapshot() -> str:
    try:
        import pytest  # noqa: PLC0415

        pytest_ver = str(pytest.__version__)
    except Exception:  # noqa: BLE001 - 缺 pytest 落标记, 不硬失败
        pytest_ver = "unavailable"
    return f"python={sys.version}|pytest={pytest_ver}"


def _env_snapshot() -> str:
    return "|".join(f"{key}={os.environ.get(key, '<unset>')}" for key in ENV_KEYS)


def _match(path: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def _surface_digest(root: Path, patterns: tuple[str, ...]) -> str | None:
    """声明面当前工作区内容摘要; 任一 git 调用失败 -> None。"""
    head = _git_capture(root, ["ls-tree", "-r", "--name-only", "HEAD"])
    staged = _git_capture(root, ["ls-files"])
    others = _git_capture(root, ["ls-files", "--others", "--exclude-standard"])
    if head is None or staged is None or others is None:
        return None

    paths: set[str] = set()
    for proc in (head, staged, others):
        for line in proc.stdout.splitlines():
            if line and _match(line, patterns):
                paths.add(line)

    parts: list[str] = []
    for path in sorted(paths):
        target = root / path
        if not target.is_file():
            parts.append(f"{path}=<missing>")
            continue
        try:
            data = target.read_bytes()
        except OSError:
            return None
        parts.append(f"{path}={hashlib.sha256(data).hexdigest()}")
    return _digest("\n".join(parts))


def fingerprint(
    root: Path,
    *,
    command_id: str,
    surface: tuple[str, ...] | list[str],
    extra: dict[str, str] | None = None,
) -> str | None:
    """(命令身份 + 声明面 + 共享输入)的 sha256 hex; 任一输入不可读 -> None。"""
    if not command_id or not surface:
        return None
    digest = _surface_digest(root, tuple(str(p) for p in surface))
    if digest is None:
        return None
    parts = [
        f"command={command_id}",
        f"surface={digest}",
        f"version={_version_snapshot()}",
        f"env={_env_snapshot()}",
    ]
    if extra:
        parts.extend(f"extra:{key}={value}" for key, value in sorted(extra.items()))
    return _digest("\n".join(parts))


def load_cache(root: Path) -> dict[str, dict]:
    """读凭据文件; 损坏 / 不可读 -> {} (fail-closed)。"""
    path = Path(root) / CACHE_REL
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_cache(root: Path, cache: dict) -> None:
    """写凭据文件; 不可写 -> 静默跳过(下次必真跑)。"""
    path = Path(root) / CACHE_REL
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            json.dump(cache, fh, ensure_ascii=True, sort_keys=True)
    except OSError:
        pass


def _key(command_id: str) -> str:
    return _digest(f"command={command_id}")


def _format_time(value: object) -> str:
    try:
        return datetime.fromtimestamp(float(value)).strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, ValueError, TypeError, OverflowError):
        return "未知时刻"


def resolve(
    root: Path,
    *,
    command_id: str,
    fp: str | None,
    force: bool = False,
    now: float | None = None,
) -> tuple[bool, str]:
    """(是否复用, 原因串); 任何异常/不可判定 -> (False, 原因) 一律真跑。"""
    stamp = time.time() if now is None else float(now)
    if force:
        return False, f"强制真跑(--no-gate-reuse / {FORCE_ENV}): 跳过凭据判定, 时刻 {_format_time(stamp)}"
    if fp is None:
        return False, f"不可判定(fail-closed): 指纹计算失败, 真跑, 时刻 {_format_time(stamp)}"
    entry = load_cache(root).get(_key(command_id))
    if not isinstance(entry, dict):
        return False, f"未复用: 无凭据条目(指纹 {fp[:8]}), 真跑, 时刻 {_format_time(stamp)}"
    ran_at = entry.get("ran_at")
    try:
        age = stamp - float(ran_at)
    except (TypeError, ValueError):
        age = float("inf")
    when = _format_time(ran_at)
    if entry.get("fingerprint") != fp:
        old = str(entry.get("fingerprint"))[:8]
        return False, f"未复用: 指纹不同(当前 {fp[:8]} / 凭据 {old}), 真跑于 {when}, 时刻 {_format_time(stamp)}"
    if age > TTL_SECONDS:
        return False, f"未复用: 凭据过期({int(age)}s > {TTL_SECONDS}s), 指纹 {fp[:8]}, 真跑于 {when}"
    if entry.get("result") != "green":
        return False, f"未复用: 上次非绿, 指纹 {fp[:8]}, 真跑于 {when}"
    return True, (
        f"命令复用「{command_id}」: 指纹 {fp[:8]}, 真跑于 {when} —— "
        f"同指纹 + TTL {int(age)}s/{TTL_SECONDS}s + 上次绿, 判定时刻 {_format_time(stamp)}"
    )


def mark(
    root: Path,
    *,
    command_id: str,
    fp: str | None,
    ok: bool,
    expected_fp: str | None = None,
    now: float | None = None,
) -> None:
    """真跑后记账: 绿写凭据(须跑后树 == 判定时树), 红清本命令条目。"""
    stamp = time.time() if now is None else float(now)
    cache = load_cache(root)
    key = _key(command_id)
    if not ok:
        cache.pop(key, None)
        save_cache(root, cache)
        return
    if fp is None or expected_fp is None or fp != expected_fp:
        # 无法证明跑后树就是被测树 —— 只真跑, 不写绿凭据
        return
    cache[key] = {"fingerprint": fp, "ran_at": stamp, "result": "green"}
    save_cache(root, cache)
