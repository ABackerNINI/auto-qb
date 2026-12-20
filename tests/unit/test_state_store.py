"""test_state_store 测试计划: 分片状态存储引擎(plan 26-12-20-2343 期一 · store-module + migration-recovery)

覆盖 ShardedStateStore 的分片拓扑 / manifest 提交 / 版本门闩 / 逐片回退 / manifest 回退与重建 /
孤儿清理 / 一次性迁移逐键对拍 / 迁移崩溃注入后旧 manifest 自愈 / 旧版本文件不被改写 /
脏判定保守策略 / 恢复挂起→物化 keep_backup=False。

## 测试计划(每个测试函数一条)
- test_shard_mapping_empty_keys_to_misc: 顶层键->分片映射(D7); 空键/unknown 键归 misc, schema_version 不入片
- test_split_merge_roundtrip: split_into_shards + merge_shards 逐键还原(含 TransitionalSkipCounts 子键)
- test_load_from_migrated_shards: migrate_legacy 后 load 返回整份状态(5 片齐备)
- test_load_version_gate_future_fails_fast: manifest 超前版本 fail-fast(SchemaVersionError), 不按损坏处理
- test_load_version_gate_old_version_migrates: 旧版本经迁移链补齐后再对拍(版本门闩复用 v1→v5)
- test_load_shard_corrupt_falls_back_to_bak_isolated: 单片损坏只退该片 .bak, 其余片不受牵连
- test_load_manifest_corrupt_falls_back_to_bak: manifest 损坏退 manifest.bak
- test_load_manifest_both_bad_rebuilds_by_scan: manifest 与 .bak 双坏 -> 扫描重建(按 v1 重放迁移链)
- test_cleanup_orphans_removes_unreferenced_shards_and_tmp: 孤儿片/tmp 清理, .bak 与在引片不碰
- test_migrate_legacy_key_by_key_equivalence: 存量单文件一次性迁移逐键对拍一致(形状保真合成实例, 全 11 顶层键/大体积 rule_traces+relocate/TransitionalSkipCounts 键面, CI 恒定执行)
- test_migrate_legacy_real_instance_copy_equivalence: 真实实例只读副本迁移前后逐键对拍( Z:/R/state.json 可达才跑, 可选附加非唯一覆盖)
- test_manifest_corrupt_heals_on_save_without_dirty_shards: manifest 损坏退 .bak 恢复后无脏片时 save 仍重写 manifest 并清挂起(healed 无条件写回通道, F1)
- test_migrate_legacy_manifest_missing_with_preshard_refuses_remigration: manifest 损坏但 .pre-shard 存在时拒绝重迁, 5 片不被空 legacy 覆写(F2 数据丢失守卫)
- test_migrate_legacy_crash_injection_old_manifest_self_heals: 迁移中途崩溃注入(部分片落盘)后旧 manifest 自愈, 不留混合态
- test_migrate_legacy_renames_old_file_preserves_it: 旧文件改名 .pre-shard 只读留档, 后续 save 不改写旧文件
- test_migrate_legacy_idempotent: 重复迁移幂等(第二次 no-op, 不重复改名/落盘, .pre-shard 归档逐字对拍不变)
- test_dirty_tracking_only_writes_dirty_shards: 显式标记 ∪ 内容指纹比对只写脏片, generation 递增
- test_save_no_dirty_is_noop: 无脏片 save 不推进 generation / 不重写 manifest(无恢复挂起时)
- test_pending_recovery_writeback_keep_backup_false: 恢复挂起期 save 以 keep_backup=False 自愈, 各片 .bak 不被损坏现场覆盖
- test_transitional_missing_skips_in_misc: transitional_missing_skips 归 misc, 迁移不丢该键
- test_load_empty_store_returns_empty: 无 manifest/无片首启 -> 空态, 记账字段复位
- test_manifest_missing_shard_entry_starts_empty: manifest 缺某片条目 -> 该片空态, 其余照常
- test_valid_manifest_rejects_malformed: manifest 结构校验拒绝各种畸形形状(版本/gen/片元数据)
- test_read_backup_and_shard_backup_unavailable_reasons: 备份读取不可用原因两态(missing/corrupt)
- test_load_shard_backup_unavailable_starts_empty: 坏片且无备份 -> 该片空态 + ERROR 留痕, pending 挂起
- test_mark_dirty_and_mark_all_dirty: 显式脏标记(含非法片 fail-fast)与全片标记
- test_save_with_explicit_data: save(data=...) 显式载荷落盘
- test_materialize_migration_dry_run_and_normal: 物化 dry-run 不写盘 / 正常路径恢复写回 + schema 迁移落盘(磁盘内容/版本章/挂起清空断言)
- test_cleanup_orphans_os_error_nonfatal: 目录不可列 / 单个删除失败只告警不抛
- test_migrate_legacy_corrupt_legacy_recovery: 存量主文件损坏退 .bak / 备份也坏走空态
- test_migrate_legacy_manifest_exists_but_legacy_file_present: 已有 manifest 且旧文件仍在 -> 补做改名(no-op 迁移)
- test_rename_legacy_os_error_nonfatal: 旧文件改名失败只告警不抛
- test_scan_shard_versions_os_error_nonfatal: 分片目录不可列 -> 重建跳过该片
- test_copy_backup_os_error_nonfatal: .bak 复制失败只告警不抛(源不存在早退)
- test_migrate_legacy_nondict_payload_guard: _load_legacy_file 返回非 dict 时兜底空态(防御分支)
"""
import json
import os
import shutil
from unittest import mock

import pytest

from auto_qb.core.state_store import (
    SHARDS,
    ShardedStateStore,
    merge_shards,
    shard_for_key,
    split_into_shards,
)
from auto_qb.infra import utils, versioning
from auto_qb.infra.errors import SchemaVersionError

STATE_V = versioning.CURRENT_VERSIONS["state"]
REAL_INSTANCE = "Z:/R/state.json"


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _top_keys_equal(a, b):
    """逐键对拍: 忽略 schema_version(权威在 manifest, 片内不携带)"""
    ka = {k: v for k, v in a.items() if k != "schema_version"}
    kb = {k: v for k, v in b.items() if k != "schema_version"}
    return ka == kb


def _make_synthetic_realistic_state():
    """代码构造的「形状保真」合成 state: 让真实实例逐键对拍在 CI 恒定执行, 不提交真机数据。

    覆盖全部 11 个顶层键 + TransitionalSkipCounts 内部存储形态(32 位小写 hex 组短号 -> int
    计数, 见 torrents/store.py::TransitionalSkipCounts / utils_paths.group_key_fingerprint)
    + 大体积 rule_traces / relocate.jobs / field_snapshots, 逼近真实 222KB state.json 形状。
    全部代码生成、不落盘真机快照(数字留在取证处)。
    """
    h40 = lambda i: f"{i:040x}"  # 种子 hash 形态: 40 位小写 hex
    h32 = lambda i: f"{i:032x}"  # 组短号形态: 32 位小写 hex
    return {
        "schema_version": STATE_V,
        "exec_history": {
            f"rule{i % 7}:{h40(i)}": {
                "ts": 1700000000.0 + i,
                "verdict": "skip"
            }
            for i in range(150)
        },
        "rule_traces":
            {
                f"rule{i % 7}:{h40(i)}":
                    [
                        {
                            "verdict": "skip",
                            "ts": 1700000000.0 + i,
                            "hash": h40(i + 10000)
                        },
                        {
                            "verdict": "pass",
                            "ts": 1700000001.0 + i,
                            "hash": h40(i + 20000)
                        },
                    ]
                for i in range(150)
            },
        "relocate":
            {
                "jobs":
                    {
                        h40(i + 30000): {
                            "pos": i,
                            "cat": f"cat{i % 5}",
                            "name": f"torrent-{i}.bin",
                            "size": 1000 + i
                        }
                        for i in range(120)
                    },
                "foreign":
                    {
                        "notified":
                            {
                                h40(i + 40000): {
                                    "kind": "A" if i % 2 else "B",
                                    "ts": 1700000000.0 + i
                                }
                                for i in range(40)
                            }
                    },
            },
        "field_snapshots": {
            h40(i + 50000): {
                "size": 1000 + i,
                "mtime": 1700000000.0 + i
            }
            for i in range(200)
        },
        "recheck_fails": {
            h40(i + 60000): i
            for i in range(50)
        },
        "auto_categories": {
            f"cat{i}": [h40(i * 10 + j + 70000) for j in range(5)]
            for i in range(30)
        },
        "reannounce_ts": {
            h40(i + 80000): 1700000000.0 + i
            for i in range(100)
        },
        "speed_limit_curve": {
            f"2026-{(i % 12) + 1:02d}-{(i % 28) + 1:02d}": [i, i + 1, i + 2]
            for i in range(90)
        },
        "skip_check_day": {
            h40(i + 90000): f"2026-{(i % 12) + 1:02d}-{(i % 28) + 1:02d}"
            for i in range(200)
        },
        "skip_check_backup": {
            h40(i + 100000): {
                "ts": 1700000000.0 + i
            }
            for i in range(80)
        },
        "transitional_missing_skips": {
            h32(i): i % 5
            for i in range(40)
        },
    }


def test_shard_mapping_empty_keys_to_misc():
    """顶层键->分片映射(D7); 空键/unknown 键归 misc, schema_version 不入片"""
    assert shard_for_key("exec_history") == "rules"
    assert shard_for_key("rule_traces") == "rules"
    assert shard_for_key("relocate") == "relocate"
    assert shard_for_key("speed_limit_curve") == "curve"
    assert shard_for_key("field_snapshots") == "torrents"
    assert shard_for_key("transitional_missing_skips") == "misc"
    assert shard_for_key("new_future_key") == "misc"
    data = {"exec_history": {}, "schema_version": STATE_V, "brand_new": 1, "empty": {}}
    shards = split_into_shards(data)
    assert "schema_version" not in json.dumps(shards, ensure_ascii=False)
    assert "brand_new" in shards["misc"] and "empty" in shards["misc"]
    assert "exec_history" in shards["rules"]


def test_split_merge_roundtrip():
    """split_into_shards + merge_shards 逐键还原(含 TransitionalSkipCounts 子键)"""
    data = {
        "schema_version": STATE_V,
        "exec_history": {
            "r:h": {
                "ts": 1.0
            }
        },
        "rule_traces": {
            "r:h": [{
                "verdict": "x"
            }]
        },
        "relocate": {
            "jobs": {
                "j1": {
                    "pos": 3
                }
            }
        },
        "field_snapshots": {
            "abc": {
                "size": 1
            }
        },
        "recheck_fails": {
            "h": 2
        },
        "auto_categories": {
            "cat": ["h"]
        },
        "speed_limit_curve": {
            "2026-01-01": [1, 2]
        },
        "skip_check_day": {
            "h": "2026-01-01"
        },
        "transitional_missing_skips": {
            "a" * 32: 2
        },
    }
    shards = split_into_shards(data)
    merged = merge_shards(shards)
    assert _top_keys_equal(merged, data)


def test_load_from_migrated_shards(tmp_path):
    """migrate_legacy 后 load 返回整份状态(5 片齐备)"""
    state_file = str(tmp_path / "state.json")
    data = {"exec_history": {"r:h": {"ts": 1.0}}, "relocate": {"jobs": {}}, "schema_version": STATE_V}
    _write_json(state_file, data)
    store = ShardedStateStore(state_file)
    assert store.migrate_legacy() is True
    got = store.load()
    assert _top_keys_equal(got, data)
    assert got["schema_version"] == STATE_V


def test_load_version_gate_future_fails_fast(tmp_path):
    """manifest 超前版本 fail-fast(SchemaVersionError), 不按损坏处理"""
    state_file = str(tmp_path / "state.json")
    store = ShardedStateStore(state_file)
    os.makedirs(store.shard_dir, exist_ok=True)
    manifest = {
        "schema_version": STATE_V + 1,
        "generation": 1,
        "shards": {
            n: {
                "file": f"{n}.v1.json",
                "fingerprint": "x"
            }
            for n in SHARDS
        },
    }
    # 指纹随便写, 但片内容合法; 版本门闩在读片之前就从 manifest 取版本, 这里让片合法
    from auto_qb.core.state_store import _fingerprint

    for n in SHARDS:
        _write_json(os.path.join(store.shard_dir, f"{n}.v1.json"), {})
        manifest["shards"][n]["fingerprint"] = _fingerprint({})
    _write_json(store.manifest_path, manifest)
    with pytest.raises(SchemaVersionError):
        store.load()


def test_load_version_gate_old_version_migrates(tmp_path):
    """旧版本经迁移链补齐后再对拍(版本门闩复用 v1→v5)"""
    state_file = str(tmp_path / "state.json")
    # v1: 缺 field_snapshots(由 v2→v3 补), 内含 upload_snapshots(由 v1→v2 清)
    legacy = {"exec_history": {}, "upload_snapshots": {"h": 1}, "schema_version": 1}
    _write_json(state_file, legacy)
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    got = store.load()
    assert "upload_snapshots" not in got
    assert "field_snapshots" in got
    assert got["schema_version"] == STATE_V


def test_load_shard_corrupt_falls_back_to_bak_isolated(tmp_path):
    """单片损坏只退该片 .bak, 其余片不受牵连"""
    state_file = str(tmp_path / "state.json")
    data = {
        "exec_history": {
            "r:h": {
                "ts": 1.0
            }
        },
        "relocate": {
            "jobs": {
                "j1": 1
            }
        },
        "schema_version": STATE_V,
    }
    _write_json(state_file, data)
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    # 制造一次提交拿到 .bak(改 exec_history)
    store.data = {**data, "exec_history": {"r:h": {"ts": 2.0}}}
    store.save()
    assert os.path.exists(store._shard_backup_path("rules")), "提交应保留 rules 片 .bak"
    good_rules = _read_json(store._shard_backup_path("rules"))
    # 损坏当前 rules 片
    cur = _read_json(store.manifest_path)["shards"]["rules"]["file"]
    _write_json(os.path.join(store.shard_dir, cur), {"broken": True})  # 指纹不符 -> 回退
    fresh = ShardedStateStore(state_file)
    got = fresh.load()
    assert got["exec_history"] == good_rules["exec_history"], "坏片应退该片 .bak"
    assert got["relocate"] == data["relocate"], "其余片不受牵连"
    assert fresh.pending_recovery_write is not None, "恢复写回挂起"


def test_load_manifest_corrupt_falls_back_to_bak(tmp_path):
    """manifest 损坏退 manifest.bak"""
    state_file = str(tmp_path / "state.json")
    data = {"exec_history": {"r:h": {"ts": 1.0}}, "schema_version": STATE_V}
    _write_json(state_file, data)
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    store.data = {**data, "exec_history": {"r:h": {"ts": 2.0}}}
    store.save()
    assert os.path.exists(store.manifest_backup_path), "提交应保留 manifest.bak"
    good_manifest = _read_json(store.manifest_backup_path)
    with open(store.manifest_path, "w", encoding="utf-8") as f:
        f.write("{not json")
    fresh = ShardedStateStore(state_file)
    got = fresh.load()
    assert got["exec_history"] == {"r:h": {"ts": 1.0}}, "退 manifest.bak 拿到第一版内容"
    # 恢复写回挂起: 损坏的 manifest 现场原样保留(load 未持锁不写盘)
    with open(store.manifest_path, encoding="utf-8") as f:
        assert f.read() == "{not json", "尚未写回, 损坏现场保留"
    assert good_manifest["generation"] == 1
    assert fresh.pending_recovery_write is not None


def test_load_manifest_both_bad_rebuilds_by_scan(tmp_path):
    """manifest 与 .bak 双坏 -> 扫描重建(按 v1 重放迁移链)"""
    state_file = str(tmp_path / "state.json")
    data = {"exec_history": {"r:h": {"ts": 1.0}}, "relocate": {"jobs": {}}, "schema_version": STATE_V}
    _write_json(state_file, data)
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    with open(store.manifest_path, "w", encoding="utf-8") as f:
        f.write("{broken")
    with open(store.manifest_backup_path, "w", encoding="utf-8") as f:
        f.write("{broken")
    fresh = ShardedStateStore(state_file)
    got = fresh.load()
    # 重建按 v1 重放迁移链: v2→v3 补 field_snapshots 空表(幂等, 语义正确)
    assert got["exec_history"] == data["exec_history"], "双坏时扫描重建应拿到全部片内容"
    assert got["relocate"] == data["relocate"]
    assert "field_snapshots" in got, "重建按 v1 重放迁移链补齐 field_snapshots"
    assert fresh._generation == 2, "重建 generation 取最高片版本+1"


def test_cleanup_orphans_removes_unreferenced_shards_and_tmp(tmp_path):
    """孤儿片/tmp 清理, .bak 与在引片不碰"""
    state_file = str(tmp_path / "state.json")
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    # 造孤儿片(gen7 不被 manifest 引用)与孤儿 tmp
    orphan = os.path.join(store.shard_dir, "rules.v999.json")
    _write_json(orphan, {"orphan": True})
    tmp = os.path.join(store.shard_dir, "relocate.v1.json.abc123.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("half")
    # 造 .bak 与在引片, 确保不被删
    rules_bak = store._shard_backup_path("rules")
    _write_json(rules_bak, {"bak": True})
    cur = _read_json(store.manifest_path)["shards"]["relocate"]["file"]
    store.cleanup_orphans()
    assert not os.path.exists(orphan), "孤儿片应删"
    assert not os.path.exists(tmp), "孤儿 tmp 应删"
    assert os.path.exists(rules_bak), ".bak 不碰"
    assert os.path.exists(os.path.join(store.shard_dir, cur)), "在引片不碰"


def test_migrate_legacy_key_by_key_equivalence(tmp_path):
    """存量单文件一次性迁移逐键对拍一致(形状保真合成实例: 全 11 键/大体积/TransitionalSkipCounts, CI 恒定执行)"""
    state_file = str(tmp_path / "state.json")
    data = _make_synthetic_realistic_state()
    _write_json(state_file, data)
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    got = store.load()
    assert _top_keys_equal(got, data), "迁移前后逐键对拍一致(形状保真合成实例)"
    # 大体积/TransitionalSkipCounts 形状确实进入了对拍(不是被简化的普通 dict)
    assert len(data["rule_traces"]) >= 100 and len(data["relocate"]["jobs"]) >= 100
    assert all(len(k) == 32 for k in data["transitional_missing_skips"]), "组短号键面"


@pytest.mark.skipif(  # owner: impl-phase1
    not os.path.exists(REAL_INSTANCE), reason="真实实例 Z:/R/state.json 不可达"
)
def test_migrate_legacy_real_instance_copy_equivalence(tmp_path):
    """真实实例只读副本迁移前后逐键对拍(Z:/R/state.json 可达才跑, 不改原文件)"""
    before_sig = os.stat(REAL_INSTANCE).st_size, os.stat(REAL_INSTANCE).st_mtime_ns
    original = _read_json(REAL_INSTANCE)
    copy = str(tmp_path / "state.json")
    shutil.copy2(REAL_INSTANCE, copy)
    store = ShardedStateStore(copy)
    assert store.migrate_legacy() is True
    got = store.load()
    assert _top_keys_equal(got, original), "真实实例迁移前后逐键对拍一致"
    after_sig = os.stat(REAL_INSTANCE).st_size, os.stat(REAL_INSTANCE).st_mtime_ns
    assert before_sig == after_sig, "原真实实例只读对拍, 大小/修改时间不得变化"


def test_manifest_corrupt_heals_on_save_without_dirty_shards(tmp_path):
    """manifest 损坏退 .bak 恢复后各片未变(无脏片)时, save 仍重写 manifest 并清挂起(F1)

    对齐 core/state.py::_write_back_recovered: 恢复写回不依赖脏片判定 —— healed 时无条件写回,
    否则盘上损坏的 manifest 永不写回、pending_recovery_write 永不清。
    """
    state_file = str(tmp_path / "state.json")
    data = {"schema_version": STATE_V, "exec_history": {"r:h": {"ts": 1.0}}, "relocate": {"jobs": {}}}
    _write_json(state_file, data)
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    # 造一份好 manifest.bak, 再把 manifest 损坏(各片不变 -> 恢复后无脏片)
    _write_json(store.manifest_backup_path, _read_json(store.manifest_path))
    good_manifest_bak = _read_json(store.manifest_backup_path)
    with open(store.manifest_path, "w", encoding="utf-8") as f:
        f.write("{not json")
    fresh = ShardedStateStore(state_file)
    got = fresh.load()
    assert fresh.pending_recovery_write is not None, "前置: manifest 恢复触发挂起"
    assert _top_keys_equal(got, data), "退 .bak 拿到完整状态"
    assert not fresh._detect_changed_shards(split_into_shards(fresh.data)), "前置: 各片未变 -> 无脏片"
    with open(store.manifest_path, encoding="utf-8") as f:
        assert f.read() == "{not json", "前置: load 未持锁不写盘, 损坏现场保留"
    # healed 时 save 不依赖脏片判定: 重写 manifest 并清挂起
    fresh.save()
    healed = _read_json(store.manifest_path)
    assert healed["schema_version"] == STATE_V, "损坏的 manifest 已写回为合法版本"
    assert healed["generation"] >= 1
    assert fresh.pending_recovery_write is None, "恢复写回成功即清挂起"
    assert _read_json(store.manifest_backup_path) == good_manifest_bak, "manifest.bak 保持不动(损坏现场不盖好备份)"
    # 重新加载稳定: 不再挂起、数据不变
    again = ShardedStateStore(state_file)
    assert _top_keys_equal(again.load(), data)
    assert again.pending_recovery_write is None, "写回后重载不再挂起"


def test_migrate_legacy_manifest_missing_with_preshard_refuses_remigration(tmp_path):
    """manifest 损坏但 .pre-shard 存在时拒绝重迁, 5 片不被空 legacy 覆写(F2 数据丢失守卫)"""
    state_file = str(tmp_path / "state.json")
    data = {"schema_version": STATE_V, "exec_history": {"r:h": {"ts": 1.0}}, "relocate": {"jobs": {"j": {"pos": 1}}}}
    _write_json(state_file, data)
    store = ShardedStateStore(state_file)
    assert store.migrate_legacy() is True
    archive = state_file + ".pre-shard"
    assert os.path.exists(archive), "前置: 单文件已改名 .pre-shard 归档"
    before_manifest = _read_json(store.manifest_path)
    before_shards = {
        name: _read_json(os.path.join(store.shard_dir, entry["file"]))
        for name, entry in before_manifest["shards"].items()
    }
    # 制造险情: manifest 损坏, 且 state.json 已改名(legacy 为空)
    with open(store.manifest_path, "w", encoding="utf-8") as f:
        f.write("{not json")
    assert not os.path.exists(state_file), "前置: legacy 为空"
    archive_bytes = open(archive, "rb").read()
    again = ShardedStateStore(state_file)
    assert again.migrate_legacy() is False, "归档在 -> 视为已迁移, 拒绝重迁"
    # 关键: 5 片逐片未被 {} 覆写(不重跑空 legacy 全量迁移)
    for name, entry in before_manifest["shards"].items():
        assert _read_json(os.path.join(store.shard_dir, entry["file"])) == before_shards[name], f"{name} 片未被清空"
    assert open(archive, "rb").read() == archive_bytes, ".pre-shard 归档未被改写"
    with open(store.manifest_path, encoding="utf-8") as f:
        assert f.read() == "{not json", "migrate_legacy 幂等短路不碰损坏 manifest(留给 load 自愈)"
    # load 经扫描重建仍能拿到完整状态
    got = ShardedStateStore(state_file).load()
    assert got["exec_history"] == data["exec_history"], "load 自愈重建后关键数据完好"
    assert got["relocate"] == data["relocate"]


def test_migrate_legacy_crash_injection_old_manifest_self_heals(tmp_path):
    """迁移中途崩溃注入(部分片落盘)后旧 manifest 自愈, 不留混合态"""
    state_file = str(tmp_path / "state.json")
    data = {"schema_version": STATE_V, "exec_history": {"r:h": {"ts": 1.0}}, "relocate": {"jobs": {}}}
    _write_json(state_file, data)
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    good_manifest = _read_json(store.manifest_path)
    # 模拟崩溃: 只写 rules 新版本(v2), 未替换 manifest -> 旧 manifest 仍指向 v1
    from auto_qb.core.state_store import _fingerprint

    _write_json(os.path.join(store.shard_dir, "rules.v2.json"), {"exec_history": {"crash": True}})
    fresh = ShardedStateStore(state_file)
    got = fresh.load()
    assert got["exec_history"] == data["exec_history"], "旧 manifest 指向完整旧片, 不拼接半套新状态"
    assert _top_keys_equal(got, data)
    fresh.cleanup_orphans()
    assert not os.path.exists(os.path.join(store.shard_dir, "rules.v2.json")), "孤儿新片启动清理"
    assert _read_json(store.manifest_path) == good_manifest, "旧 manifest 未被改动"


def test_migrate_legacy_renames_old_file_preserves_it(tmp_path):
    """旧文件改名 .pre-shard 只读留档, 后续 save 不改写旧文件"""
    state_file = str(tmp_path / "state.json")
    data = {"schema_version": STATE_V, "exec_history": {"r:h": {"ts": 1.0}}}
    _write_json(state_file, data)
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    archive = state_file + ".pre-shard"
    assert not os.path.exists(state_file), "旧单文件已改名"
    assert os.path.exists(archive), "旧文件只读留档"
    archived = _read_json(archive)
    # 后续提交只写分片, 不动归档
    store.data = {"schema_version": STATE_V, "exec_history": {"r:h": {"ts": 2.0}}}
    store.save()
    assert _read_json(archive) == archived, "旧版本文件不被改写"
    assert not os.path.exists(state_file), "不双写回单文件"


def test_migrate_legacy_idempotent(tmp_path):
    """重复迁移幂等(第二次 no-op, 不重复改名/落盘, .pre-shard 归档逐字对拍不变)"""
    state_file = str(tmp_path / "state.json")
    _write_json(state_file, {"schema_version": STATE_V, "exec_history": {}})
    store = ShardedStateStore(state_file)
    assert store.migrate_legacy() is True
    store.load()
    first_manifest = _read_json(store.manifest_path)
    archive = state_file + ".pre-shard"
    with open(archive, "rb") as f:
        archive_bytes_before = f.read()
    again = ShardedStateStore(state_file)
    assert again.migrate_legacy() is False, "第二次迁移 no-op"
    assert _read_json(store.manifest_path) == first_manifest, "manifest 不被重写"
    assert not os.path.exists(state_file), "归档不会被重新生成单文件"
    with open(archive, "rb") as f:
        assert f.read() == archive_bytes_before, "重复迁移不改写 .pre-shard 归档(逐字对拍)"


def test_dirty_tracking_only_writes_dirty_shards(tmp_path):
    """显式标记 ∪ 内容指纹比对只写脏片, generation 递增"""
    state_file = str(tmp_path / "state.json")
    data = {"schema_version": STATE_V, "exec_history": {}, "relocate": {}, "speed_limit_curve": {}}
    _write_json(state_file, data)
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    g1 = _read_json(store.manifest_path)["generation"]
    # 只改 rules 片(内容比对捕获)
    store.data = {**data, "exec_history": {"r:h": {"ts": 9.0}}}
    store.save()
    man2 = _read_json(store.manifest_path)
    assert man2["generation"] == g1 + 1
    assert man2["shards"]["rules"]["file"].endswith(".v2.json")
    assert man2["shards"]["relocate"]["file"].endswith(".v1.json"), "未改片仍指向旧版本"
    # 显式标记 curve 片(不靠内容变化)
    store.mark_dirty("curve")
    store.save()
    man3 = _read_json(store.manifest_path)
    assert man3["generation"] == g1 + 2
    assert man3["shards"]["curve"]["file"].endswith(".v3.json")


def test_save_no_dirty_is_noop(tmp_path):
    """无脏片 save 不推进 generation / 不重写 manifest"""
    state_file = str(tmp_path / "state.json")
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    before = _read_json(store.manifest_path)
    store.save()
    assert _read_json(store.manifest_path) == before


def test_pending_recovery_writeback_keep_backup_false(tmp_path):
    """恢复挂起期 save 以 keep_backup=False 自愈, 各片 .bak 不被损坏现场覆盖"""
    state_file = str(tmp_path / "state.json")
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    # 两版提交拿到 .bak
    store.data = {"schema_version": STATE_V, "exec_history": {"r:h": {"ts": 1.0}}}
    store.save()
    store.data = {"schema_version": STATE_V, "exec_history": {"r:h": {"ts": 2.0}}}
    store.save()
    good_bak = _read_json(store._shard_backup_path("rules"))
    good_manifest_bak = _read_json(store.manifest_backup_path)
    # 制造坏片 + 触发 pending
    cur = _read_json(store.manifest_path)["shards"]["rules"]["file"]
    _write_json(os.path.join(store.shard_dir, cur), {"broken": True})
    fresh = ShardedStateStore(state_file)
    fresh.load()
    assert fresh.pending_recovery_write is not None, "前置: 恢复挂起"
    # 挂起期 save: 自愈落盘, 但不动 .bak(损坏现场不盖好备份)
    fresh.data = {"schema_version": STATE_V, "exec_history": {"healed": 1}}
    fresh.save()
    assert _read_json(store._shard_backup_path("rules")) == good_bak, "片 .bak 不被损坏现场覆盖"
    assert _read_json(store.manifest_backup_path) == good_manifest_bak, "manifest.bak 不被覆盖"
    assert fresh.pending_recovery_write is None, "落盘成功即清挂起"


def test_transitional_missing_skips_in_misc(tmp_path):
    """transitional_missing_skips 归 misc, 迁移不丢该键"""
    state_file = str(tmp_path / "state.json")
    data = {"schema_version": STATE_V, "transitional_missing_skips": {"a" * 32: 5}}
    _write_json(state_file, data)
    store = ShardedStateStore(state_file)
    shards = split_into_shards(data)
    assert "transitional_missing_skips" in shards["misc"]
    store.migrate_legacy()
    got = store.load()
    assert got["transitional_missing_skips"] == data["transitional_missing_skips"]


def test_load_empty_store_returns_empty(tmp_path):
    """无 manifest/无片首启 -> 空态, 记账字段复位"""
    state_file = str(tmp_path / "state.json")
    store = ShardedStateStore(state_file)
    store.data = {"stale": 1}
    store._dirty.add("rules")
    got = store.load()
    assert got == {}
    assert store.data == {}
    assert store._generation == 0
    assert store._manifest_shards == {}
    assert store._committed_fingerprints == {}
    assert not store._dirty
    assert store.pending_recovery_write is None


def test_manifest_missing_shard_entry_starts_empty(tmp_path):
    """manifest 缺某片条目 -> 该片空态, 其余照常"""
    state_file = str(tmp_path / "state.json")
    _write_json(state_file, {"schema_version": STATE_V, "exec_history": {"r:h": {"ts": 1.0}}})
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    man = _read_json(store.manifest_path)
    man["shards"].pop("rules")
    _write_json(store.manifest_path, man)
    fresh = ShardedStateStore(state_file)
    got = fresh.load()
    assert "exec_history" not in got, "缺 rules 片条目 -> 该片空态"
    assert got["schema_version"] == STATE_V


def test_valid_manifest_rejects_malformed():
    """manifest 结构校验拒绝各种畸形形状(版本/gen/片元数据)"""
    store = ShardedStateStore("x.json")
    good = {"schema_version": 1, "generation": 0, "shards": {}}
    assert store._valid_manifest(good) is True
    bad = [
        None,
        [],
        {
            "schema_version": True,
            "generation": 0,
            "shards": {}
        },
        {
            "schema_version": 0,
            "generation": 0,
            "shards": {}
        },
        {
            "schema_version": 1,
            "generation": True,
            "shards": {}
        },
        {
            "schema_version": 1,
            "generation": -1,
            "shards": {}
        },
        {
            "schema_version": 1,
            "generation": 0,
            "shards": []
        },
        {
            "schema_version": 1,
            "generation": 0,
            "shards": {
                "rules": "bad"
            }
        },
        {
            "schema_version": 1,
            "generation": 0,
            "shards": {
                "rules": {
                    "file": "x"
                }
            }
        },
    ]
    for shape in bad:
        assert store._valid_manifest(shape) is False, shape


def test_read_backup_and_shard_backup_unavailable_reasons(tmp_path):
    """备份读取不可用原因两态(missing/corrupt)"""
    store = ShardedStateStore(str(tmp_path / "state.json"))
    assert store._read_manifest_backup() == (None, "没有 manifest 备份")
    _write_json(store.manifest_backup_path, ["not dict"])
    assert store._read_manifest_backup() == (None, "manifest 备份内容不可用")
    assert store._read_shard_backup("rules") == (None, "没有分片备份")
    _write_json(store._shard_backup_path("rules"), ["bad"])
    assert store._read_shard_backup("rules") == (None, "分片备份内容不可用")
    assert store._read_legacy_backup() == (None, "没有存量状态备份")
    _write_json(store.state_file + utils.BACKUP_SUFFIX, ["bad"])
    assert store._read_legacy_backup() == (None, "存量状态备份内容不可用")


def test_load_shard_backup_unavailable_starts_empty(tmp_path):
    """坏片且无备份 -> 该片空态 + ERROR 留痕, pending 挂起"""
    state_file = str(tmp_path / "state.json")
    _write_json(state_file, {"schema_version": STATE_V, "exec_history": {"r:h": {"ts": 1.0}}})
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    cur = _read_json(store.manifest_path)["shards"]["rules"]["file"]
    _write_json(os.path.join(store.shard_dir, cur), {"broken": True})
    fresh = ShardedStateStore(state_file)
    with mock.patch("auto_qb.core.state_store._error") as m_err:
        got = fresh.load()
    assert "exec_history" not in got, "坏片无备份 -> 该片空"
    assert m_err.called, "ERROR 留痕"
    assert fresh.pending_recovery_write is not None, "仍挂起恢复写回"


def test_mark_dirty_and_mark_all_dirty(tmp_path):
    """显式脏标记(含非法片 fail-fast)与全片标记"""
    store = ShardedStateStore(str(tmp_path / "state.json"))
    store.mark_dirty("rules")
    store.mark_dirty("rules")
    assert store._dirty == {"rules"}
    with pytest.raises(ValueError):
        store.mark_dirty("unknown")
    store.mark_all_dirty()
    assert store._dirty == set(SHARDS)


def test_save_with_explicit_data(tmp_path):
    """save(data=...) 显式载荷落盘"""
    state_file = str(tmp_path / "state.json")
    _write_json(state_file, {"schema_version": STATE_V, "exec_history": {}})
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    store.save({"schema_version": STATE_V, "exec_history": {"r:h": {"ts": 5.0}}})
    assert store.load()["exec_history"] == {"r:h": {"ts": 5.0}}


def test_materialize_migration_dry_run_and_normal(tmp_path):
    """物化 dry-run 不写盘 / 正常路径恢复写回 + schema 迁移落盘(磁盘内容/版本章/挂起清空断言)"""
    from auto_qb.core.state_store import _fingerprint

    # ---- A. 恢复写回挂起: dry-run 不写盘, normal 落盘清挂起 ----
    state_file = str(tmp_path / "state.json")
    _write_json(state_file, {"schema_version": STATE_V, "exec_history": {"r:h": {"ts": 1.0}}})
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    cur = _read_json(store.manifest_path)["shards"]["rules"]["file"]
    _write_json(os.path.join(store.shard_dir, cur), {"broken": True})
    fresh = ShardedStateStore(state_file)
    fresh.load()
    assert fresh.pending_recovery_write is not None
    before_a = _read_json(store.manifest_path)
    fresh.materialize_migration(dry_run=True)
    assert fresh.pending_recovery_write is not None, "dry-run 不写盘, 挂起保持"
    assert _read_json(store.manifest_path) == before_a, "dry-run 未改盘面"
    fresh.materialize_migration(dry_run=False)
    assert fresh.pending_recovery_write is None, "正常路径写回清挂起"
    after_a = _read_json(store.manifest_path)
    assert after_a["generation"] == before_a["generation"] + 1, "恢复写回推进 generation"
    assert after_a["schema_version"] == STATE_V, "写回盖最新版本章"

    # ---- B. schema 迁移物化: 旧版 v1 分片, dry-run 不写盘, normal 落盘迁移结果 ----
    sf2 = str(tmp_path / "old.json")
    old = ShardedStateStore(sf2)
    os.makedirs(old.shard_dir, exist_ok=True)
    v1_rules = {"exec_history": {"r:h": {"ts": 1.0}}, "upload_snapshots": {"h": 1}}  # v1→v2 清该键
    v1_shards = {name: {} for name in SHARDS}
    v1_shards["rules"] = v1_rules
    entries = {}
    for name in SHARDS:
        fname = f"{name}.v1.json"
        _write_json(os.path.join(old.shard_dir, fname), v1_shards[name])
        entries[name] = {"file": fname, "fingerprint": _fingerprint(v1_shards[name])}
    _write_json(old.manifest_path, {"schema_version": 1, "generation": 1, "shards": entries})

    got = old.load()
    assert old.migration_desc == "v1→v5", "前置: load 产生迁移挂起"
    assert "upload_snapshots" not in got and "field_snapshots" in got, "内存已迁移"
    before_b = _read_json(old.manifest_path)
    assert before_b["schema_version"] == 1, "盘上仍是旧版 v1"

    old.materialize_migration(dry_run=True)
    assert _read_json(old.manifest_path) == before_b, "dry-run 不写盘"
    assert old.migration_desc, "dry-run 后迁移描述保持(进程随后退出)"

    old.materialize_migration(dry_run=False)
    after_b = _read_json(old.manifest_path)
    assert after_b["schema_version"] == STATE_V, "迁移结果落盘盖最新版本章"
    assert after_b["generation"] == before_b["generation"] + 1, "generation 递增"
    rules_on_disk = _read_json(os.path.join(old.shard_dir, after_b["shards"]["rules"]["file"]))
    assert "upload_snapshots" not in rules_on_disk, "迁移结果确已落盘(旧键已清)"
    torrents_on_disk = _read_json(os.path.join(old.shard_dir, after_b["shards"]["torrents"]["file"]))
    assert "field_snapshots" in torrents_on_disk, "迁移补键确已落盘"
    # 重新加载: 盘上已是迁移后内容, 不再产生迁移描述
    reloaded = ShardedStateStore(sf2)
    got2 = reloaded.load()
    assert "upload_snapshots" not in got2 and "field_snapshots" in got2
    assert reloaded.migration_desc == "", "二次加载无迁移挂起"


def test_cleanup_orphans_os_error_nonfatal(tmp_path):
    """目录不可列 / 单个删除失败只告警不抛"""
    state_file = str(tmp_path / "state.json")
    _write_json(state_file, {"schema_version": STATE_V, "exec_history": {}})
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    store.load()
    with mock.patch("os.listdir", side_effect=OSError("denied")):
        store.cleanup_orphans()
    orphan = os.path.join(store.shard_dir, "rules.v999.json")
    _write_json(orphan, {"orphan": True})
    with mock.patch("os.remove", side_effect=OSError("locked")):
        store.cleanup_orphans()
    assert os.path.exists(orphan)


def test_migrate_legacy_corrupt_legacy_recovery(tmp_path):
    """存量主文件损坏退 .bak / 备份也坏走空态"""
    state_file = str(tmp_path / "state.json")
    with open(state_file, "w", encoding="utf-8") as f:
        f.write("{not json")
    _write_json(state_file + utils.BACKUP_SUFFIX, {"schema_version": STATE_V, "exec_history": {"r:h": {"ts": 1.0}}})
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    assert store.load()["exec_history"] == {"r:h": {"ts": 1.0}}, "退 .bak 恢复"
    sf2 = str(tmp_path / "state2.json")
    with open(sf2, "w", encoding="utf-8") as f:
        f.write("{not json")
    with open(sf2 + utils.BACKUP_SUFFIX, "w", encoding="utf-8") as f:
        f.write("{bad")
    store2 = ShardedStateStore(sf2)
    store2.migrate_legacy()
    # schema_version 权威在 manifest(D8), 空态 load 也带版本章但不带任何数据键
    assert {k: v for k, v in store2.load().items() if k != "schema_version"} == {}, "备份也坏 -> 空数据态"


def test_migrate_legacy_manifest_exists_but_legacy_file_present(tmp_path):
    """已有 manifest 且旧文件仍在 -> 补做改名(no-op 迁移)"""
    state_file = str(tmp_path / "state.json")
    _write_json(state_file, {"schema_version": STATE_V, "exec_history": {}})
    store = ShardedStateStore(state_file)
    store.migrate_legacy()
    _write_json(state_file, {"schema_version": STATE_V, "exec_history": {}})
    again = ShardedStateStore(state_file)
    assert again.migrate_legacy() is False, "已有 manifest -> no-op"
    assert not os.path.exists(state_file), "补做改名"


def test_rename_legacy_os_error_nonfatal(tmp_path):
    """旧文件改名失败只告警不抛"""
    state_file = str(tmp_path / "state.json")
    _write_json(state_file, {"schema_version": STATE_V, "exec_history": {}})
    store = ShardedStateStore(state_file)
    with mock.patch("os.replace", side_effect=OSError("locked")):
        store._rename_legacy()
    assert os.path.exists(state_file), "改名失败现场保留"


def test_scan_shard_versions_os_error_nonfatal(tmp_path):
    """分片目录不可列 -> 重建跳过该片"""
    store = ShardedStateStore(str(tmp_path / "state.json"))
    with mock.patch("os.listdir", side_effect=OSError("denied")):
        assert store._scan_shard_versions("rules") == []
    assert store._rebuild_manifest() is None, "目录不可列 -> 无片可重建"


def test_copy_backup_os_error_nonfatal(tmp_path):
    """.bak 复制失败只告警不抛"""
    src = str(tmp_path / "src.json")
    dst = str(tmp_path / "dst.bak")
    _write_json(src, {"k": 1})
    with mock.patch("shutil.copy2", side_effect=OSError("denied")):
        ShardedStateStore._copy_backup(src, dst)
    # 源不存在 -> 早退(不复制)
    ShardedStateStore._copy_backup(str(tmp_path / "missing.json"), dst)
    assert not os.path.exists(dst)


def test_migrate_legacy_nondict_payload_guard(tmp_path):
    """_load_legacy_file 返回非 dict 时兜底空态(防御分支)"""
    state_file = str(tmp_path / "state.json")
    store = ShardedStateStore(state_file)
    with mock.patch.object(store, "_load_legacy_file", return_value=(["bad"], False)):
        store.migrate_legacy()
    assert store.load()["schema_version"] == STATE_V
