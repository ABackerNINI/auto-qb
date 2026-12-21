"""真机状态断言公共件: 分片/单文件双读 + manifest/generation 探针。

State 分片重构后, 运行期真相在 <state_file>.d/manifest.json + 分片里, 旧 state.json
只在存量迁移时改名成 <state_file>.pre-shard 留档, 之后不再改写。真机用例不该再看
state.json 的 mtime/存在性 —— 这里提供与 tests/unit/helpers.py::read_persisted_state
同口径的「双读」: 有 manifest 走 ShardedStateStore.load(), 否则读存量单文件。

文件形状断言(优雅退出/干跑/恢复/孤儿清理)则显式查 manifest / 分片目录 / .pre-shard,
避免把「状态真相」和「落盘拓扑」混成一个断言。

落盘真相断言走 read_state(..., strict=True): 先过 verify_shards(片名齐 + 逐片可解析 +
指纹与 manifest 一致), 不满足返回 None —— 不让 ShardedStateStore.load() 的损坏回退
(退 .bak / 空片) 把坏片掩盖成假绿。
"""
from __future__ import annotations

import json
from pathlib import Path

from auto_qb.core.state_store import (
    MANIFEST_FILE,
    PRE_SHARD_SUFFIX,
    SHARDS,
    ShardedStateStore,
    _fingerprint,
    shard_dir_for,
)


def state_file(case: Path) -> Path:
    return Path(case) / "data" / "state.json"


def pre_shard_file(case: Path) -> Path:
    return Path(str(state_file(case)) + PRE_SHARD_SUFFIX)


def shard_dir(case: Path) -> Path:
    return Path(shard_dir_for(str(state_file(case))))


def manifest_path(case: Path) -> Path:
    return shard_dir(case) / MANIFEST_FILE


def read_manifest(case: Path) -> dict:
    """读 manifest; 不存在/损坏时返回 {} (调用方自己决定红法)。"""
    path = manifest_path(case)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def manifest_generation(case: Path) -> int:
    gen = read_manifest(case).get("generation", 0)
    return gen if isinstance(gen, int) and not isinstance(gen, bool) else 0


def manifest_mtime(case: Path) -> float:
    path = manifest_path(case)
    return path.stat().st_mtime if path.is_file() else 0.0


def referenced_shards(case: Path) -> list[Path]:
    """manifest 当前引用的分片绝对路径(按 manifest 声明, 不靠 glob 猜)。"""
    base = shard_dir(case)
    return [
        base / str(entry["file"])
        for entry in read_manifest(case).get("shards", {}).values() if isinstance(entry, dict) and entry.get("file")
    ]


def referenced_shard_map(case: Path) -> dict[str, Path]:
    """按片名取 manifest 当前引用的分片路径: {片名: 绝对路径}。"""
    base = shard_dir(case)
    out: dict[str, Path] = {}
    for name, entry in read_manifest(case).get("shards", {}).items():
        if isinstance(entry, dict) and entry.get("file"):
            out[str(name)] = base / str(entry["file"])
    return out


def referenced_shard(case: Path, shard_name: str) -> Path | None:
    """按片名取 manifest 当前引用的那一片(如 misc / rules)。"""
    for path in referenced_shards(case):
        if path.name.startswith(f"{shard_name}."):
            return path
    return None


def shard_backup(case: Path, shard_name: str) -> Path:
    return shard_dir(case) / f"{shard_name}.bak"


def verify_shards(case: Path) -> list[str]:
    """按 manifest 严格校验当前分片: 返回问题清单(空 = 片名齐、逐片可解析、指纹与 manifest 一致)。

    ShardedStateStore.load() 对损坏/指纹不符的片会静默回退 .bak 或空片, 返回的是「可恢复后的
    状态」而非盘上当前真相; 断言落盘真相前先过这里, 免得坏片被旧备份/空片掩盖成假绿。
    """
    manifest = read_manifest(case)
    entries = manifest.get("shards")
    if not isinstance(entries, dict):
        return [f"manifest 缺 shards: {manifest}"]
    problems: list[str] = []
    names = set(entries)
    missing = set(SHARDS) - names
    extra = names - set(SHARDS)
    if missing:
        problems.append(f"manifest 缺片名: {sorted(missing)}")
    if extra:
        problems.append(f"manifest 多余片名: {sorted(extra)}")
    base = shard_dir(case)
    for name, entry in entries.items():
        if not isinstance(entry, dict) or not entry.get("file"):
            problems.append(f"分片 {name} manifest 条目非法: {entry}")
            continue
        path = base / str(entry["file"])
        if not path.is_file():
            problems.append(f"分片 {name} 文件缺失: {path.name}")
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeDecodeError) as e:
            problems.append(f"分片 {name} 不可解析: {e}")
            continue
        if not isinstance(data, dict):
            problems.append(f"分片 {name} 不是 JSON 对象")
            continue
        actual = _fingerprint(data)
        if actual != entry.get("fingerprint"):
            problems.append(f"分片 {name} 指纹与 manifest 不符({actual[:8]} != {str(entry.get('fingerprint'))[:8]})")
    return problems


def read_state(case: Path, *, strict: bool = False) -> dict | None:
    """读落盘状态真相: 有 manifest 走分片, 否则读 legacy 单文件; 都没有返回 None。

    strict=True 时先过 verify_shards(片名齐 + 逐片可解析 + 指纹匹配), 不满足返回 None ——
    不触发 ShardedStateStore.load() 的损坏回退, 断言落盘真相的调用方应显式开严格读。
    """
    sf = state_file(case)
    if manifest_path(case).is_file():
        if strict and verify_shards(case):
            return None
        return ShardedStateStore(str(sf)).load()
    if sf.is_file():
        try:
            data = json.loads(sf.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None
    return None
