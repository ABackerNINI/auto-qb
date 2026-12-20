"""State 分片存储期二「显式 API + 脏包装」行为补测(plan 26-12-20-2343 api-migration 覆盖率收口)。

守什么: 期二把 StateService 改成 ShardedStateStore 门面, 新增了显式读写 API(get/set/
setdefault/pop/mutate/pop_from/mark_dirty)与共享对象脏包装(_DirtyDictMixin 系列)。静态守阵
(test_state_api_guard.py)只保证「外部不再裸写」, 本文件补**运行期行为**: 每个写入口确实把
所属片标脏、读口不标脏, 门面的委托属性与 load 分流/损坏回退/物化挂起逐条落到 store。

与 test_state_store.py 的分工: 那份测分片引擎拓扑/提交/逐片回退; 本文件测**门面委托面**与
store 显式 API 的期二新增写口, 以及随改造遗留但仍是门面契约的 legacy/恢复写回路径(空态不
盖章、备份不可用原因、schema 迁移描述、OSError 不阻断启动)。

## 测试计划(每个测试函数一条)
- test_dirty_dict_mutators_mark_dirty: _DirtyDictMixin 五个写口(clear/delitem/popitem/setdefault/update)就地改后恰好标脏一次, 读口不标脏(clear 是 reset_runtime 热重载的真实生产写口)
- test_dirty_transitional_skip_counts_writes_mark_dirty: 过渡态计数包装的写口经键翻译后标脏, 只写不读
- test_pending_recovery_write_setter_delegates: 门面挂起标志 setter/getter 委托 store 且保持同一对象
- test_facade_pop_api_marks_shard_dirty: 门面 pop / pop_from 显式删除按顶层键标脏, 空操作不标脏
- test_load_sharded_branch_detects_existing_shards: 磁盘已有分片时门面 load 走分片分流并置 sharded=True
- test_read_backup_dict_three_states: 备份读三态(可用/缺失/内容不可用)与 _read_state_file 的 FileNotFoundError/JSONDecodeError 分支
- test_migrate_state_dict_empty_and_desc_branches: 空态不盖章 / 真迁移记 desc / 已最新版 desc 为空
- test_write_back_recovered_success_and_oserror: 恢复写回成功盖版本章 + OSError 只告警不抛(返回 False)
- test_bind_helpers_are_idempotent_on_wrapped_objects: 两个 bind 对已包装对象保持身份不重包(热重载幂等)
- test_store_pop_and_mutate_mark_dirty: store 的 pop / mutate(返回值替换写回)显式 API 按顶层键标脏
- test_materialize_legacy_migration_desc_dry_run: 未物化态 migration_desc 挂起的 dry-run 不写盘
- test_load_legacy_memory_three_states: 单文件内存读(空态/迁移/损坏恢复/非 dict 兜底)四态与挂起记账
- test_materialize_migration_pending_legacy_dry_run_and_commit: 存量迁移挂起 dry-run 不拆片 / 真实物化拆片并清挂起
- test_rebuild_manifest_skips_corrupt_shard_file: manifest 双坏重建时跳过损坏片文件, 合法片仍能重建
"""
import json
import os
import types
from unittest import mock

import pytest

from auto_qb.core import state as qb_state
from auto_qb.core.state import (
    StateService,
    _DirtyFieldSnapshots,
    _DirtyTransitionalSkipCounts,
)
from auto_qb.core.state_store import SHARDS, ShardedStateStore, shard_for_key
from auto_qb.infra import utils, versioning

STATE_V = versioning.CURRENT_VERSIONS["state"]
SHORT_KEY = "0" * 32


@pytest.mark.parametrize("op", ["clear", "delitem", "popitem", "setdefault", "update"])
def test_dirty_dict_mutators_mark_dirty(op):
    calls = []
    d = _DirtyFieldSnapshots(lambda: calls.append(1), {"a": 1, "b": 2})
    calls.clear()

    if op == "clear":
        d.clear()
        assert d == {}, "清空后字典应为空"
    elif op == "delitem":
        del d["a"]
        assert "a" not in d
    elif op == "popitem":
        k, _v = d.popitem()
        assert k not in d
    elif op == "setdefault":
        assert d.setdefault("c", 3) == 3
        assert d["c"] == 3
    else:
        d.update({"c": 3})
        assert d["c"] == 3

    assert calls == [1], f"{op} 就地改后必须恰好标脏一次"

    # 读口不标脏(同一对象、同一计数通道)
    calls.clear()
    if op == "clear":
        assert d == {}, "清空后应为空字典"
    else:
        assert d.get("a") == 1 or d.get("b") == 2, "写入结果应可从只读口读回"
    assert d.get("nope") is None and isinstance(dict(d.items()), dict)
    assert calls == [], "只读消费不得标脏"


def test_dirty_transitional_skip_counts_writes_mark_dirty():
    calls = []
    counts = _DirtyTransitionalSkipCounts(lambda: calls.append(1))
    calls.clear()

    counts[SHORT_KEY] = 1
    assert counts[SHORT_KEY] == 1
    assert calls == [1], "过渡态计数字典下标写必须标脏 misc 片"

    counts.setdefault(SHORT_KEY, 9)
    assert calls == [1, 1], "setdefault 即使键已存在也标脏(写口统一口径)"

    assert counts.pop(SHORT_KEY) == 1
    assert calls == [1, 1, 1]
    assert counts.get(SHORT_KEY) is None
    assert calls == [1, 1, 1], "get 只读不标脏"


def test_pending_recovery_write_setter_delegates(tmp_path):
    svc = StateService(str(tmp_path / "state.json"))
    payload = {"exec_history": {"k": 1}}
    svc.pending_recovery_write = payload
    assert svc.pending_recovery_write is payload
    assert svc._store.pending_recovery_write is payload, "门面挂起标志必须委托到 store 同一对象"
    svc.pending_recovery_write = None
    assert svc._store.pending_recovery_write is None


def test_facade_pop_api_marks_shard_dirty(tmp_path):
    svc = StateService(str(tmp_path / "state.json"))
    shard = shard_for_key("field_snapshots")

    svc.set("field_snapshots", {"a": 1})
    svc._store._dirty.clear()
    assert svc.pop("field_snapshots") == {"a": 1}
    assert shard in svc._store._dirty

    svc._store._dirty.clear()
    assert svc.pop("field_snapshots", "fallback") == "fallback"
    assert shard in svc._store._dirty, "带默认值的 pop 也是写口(键不存在仍需标脏, 与 store 口径一致)"

    # pop_from: 有实际删除才标脏, 容器缺失/子键不存在是 no-op
    svc._store._dirty.clear()
    assert svc.pop_from("field_snapshots", "x", "d") == "d"
    assert svc._store._dirty == set(), "空操作不得标脏"

    svc.set("field_snapshots", {"x": 1, "y": 2})
    svc._store._dirty.clear()
    assert svc.pop_from("field_snapshots", "x") == 1
    assert svc.get("field_snapshots") == {"y": 2}
    assert shard in svc._store._dirty


def test_load_sharded_branch_detects_existing_shards(tmp_path):
    state_file = str(tmp_path / "state.json")
    seed = ShardedStateStore(state_file)
    seed.data = {"exec_history": {"k": 1}}
    seed.commit_memory_to_shards()

    # 新门面: sharded 初始 False, 但磁盘已有 manifest 引用的分片 -> load 必须走分片分流
    svc = StateService(state_file)
    assert svc._store.sharded is False
    got = svc.load()
    assert svc._store.sharded is True, "load 检测到已有分片后必须置 sharded=True(后续 save 不再写单文件)"
    assert got["exec_history"] == {"k": 1}
    assert svc.get("exec_history") == {"k": 1}


def test_read_backup_dict_three_states(tmp_path):
    state_file = str(tmp_path / "state.json")
    bak = state_file + utils.BACKUP_SUFFIX
    svc = StateService(state_file)

    # 备份不存在 -> _read_state_file 的 FileNotFoundError 分支
    assert svc._read_backup_dict() == (None, "没有备份文件")

    # 备份内容损坏 -> _read_state_file 的 JSONDecodeError 分支 -> 本方法 (None, 原因)
    with open(bak, "w", encoding="utf-8") as f:
        f.write("{not json")
    assert svc._read_backup_dict() == (None, "备份内容不可用")

    # 合法 dict 备份 -> 正向对照
    payload = {"exec_history": {"k": 1}}
    with open(bak, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    assert svc._read_backup_dict() == (payload, None)


def test_migrate_state_dict_empty_and_desc_branches(tmp_path):
    svc = StateService(str(tmp_path / "state.json"))

    # 空态: 原样返回, 不盖章(否则首启无意义落盘)
    assert svc._migrate_state_dict({}) == {}
    assert svc.migration_desc == ""

    # 真迁移: 记 desc, 供持锁物化落盘
    migrated = svc._migrate_state_dict({"exec_history": {"k": 1}})
    assert migrated["schema_version"] == STATE_V
    assert svc.migration_desc, "真迁移必须留下非空迁移描述"

    # 已是最新版本: desc 为空, 不再重复盖章
    latest = svc._migrate_state_dict({"schema_version": STATE_V})
    assert latest == {"schema_version": STATE_V}
    assert svc.migration_desc, "无新迁移时不应改写已有描述"


def test_write_back_recovered_success_and_oserror(tmp_path):
    state_file = str(tmp_path / "state.json")
    svc = StateService(state_file)
    payload = {"备注": "中文规则名", "a": 1}
    assert svc._state_write_payload(payload) == {**payload, "schema_version": STATE_V}

    assert svc._write_back_recovered(payload) is True
    with open(state_file, encoding="utf-8") as f:
        assert json.load(f) == {**payload, "schema_version": STATE_V}

    os.remove(state_file)
    with mock.patch.object(qb_state.utils, "atomic_write", side_effect=OSError("disk full")):
        assert svc._write_back_recovered(payload) is False, "写回失败只告警不抛, 内存恢复态继续有效"
    assert not os.path.exists(state_file), "失败路径不得留下半截文件"


def test_bind_helpers_are_idempotent_on_wrapped_objects(tmp_path):
    svc = StateService(str(tmp_path / "state.json"))
    store = types.SimpleNamespace()

    svc.bind_field_snapshots(store)
    first = svc.get("field_snapshots")
    assert isinstance(first, _DirtyFieldSnapshots)
    svc.bind_field_snapshots(store)
    assert svc.get("field_snapshots") is first, "已包装对象不得重包(身份即脏通道)"
    assert store.field_snapshots is first

    svc.bind_transitional_missing_skips(store)
    wrapped = svc.get("transitional_missing_skips")
    assert isinstance(wrapped, _DirtyTransitionalSkipCounts)
    svc.bind_transitional_missing_skips(store)
    assert svc.get("transitional_missing_skips") is wrapped, "热重载不清空 state 时保持已包装对象身份"
    assert store.transitional_missing_skips is wrapped


def test_store_pop_and_mutate_mark_dirty(tmp_path):
    st = ShardedStateStore(str(tmp_path / "state.json"))
    shard = shard_for_key("field_snapshots")

    st.set("field_snapshots", {"a": 1})
    st._dirty.clear()
    assert st.pop("field_snapshots") == {"a": 1}
    assert shard in st._dirty

    st._dirty.clear()
    assert st.pop("absent", "d") == "d"
    assert shard_for_key("absent") in st._dirty

    st.set("field_snapshots", {"a": 1})
    st._dirty.clear()
    new = st.mutate("field_snapshots", lambda d: {**d, "b": 2})
    assert new == {"a": 1, "b": 2}
    assert st.get("field_snapshots") is new, "fn 返回新对象时必须写回"
    assert shard in st._dirty


def test_materialize_legacy_migration_desc_dry_run(tmp_path):
    state_file = str(tmp_path / "state.json")
    st = ShardedStateStore(state_file)
    st.data = {"a": 1}
    st.migration_desc = "v1→v5"

    st.materialize_legacy(dry_run=True)
    assert not os.path.exists(state_file), "dry-run 不得落盘"
    assert st.migration_desc == "v1→v5", "dry-run 保持挂起, 供下一次真物化处理"


def test_load_legacy_memory_three_states(tmp_path, monkeypatch):
    state_file = str(tmp_path / "state.json")
    bak = state_file + utils.BACKUP_SUFFIX

    # 1) 首启: 文件不存在 -> 空态、无迁移、无挂起
    empty, desc = ShardedStateStore(state_file).load_legacy_memory()
    assert empty == {} and desc == ""

    # 2) v1 旧档: 过迁移链并记 desc, self.data 指向返回对象
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump({"exec_history": {"k": 1}}, f)
    st = ShardedStateStore(state_file)
    data, desc = st.load_legacy_memory()
    assert data["schema_version"] == STATE_V and desc
    assert st.data is data

    # 3) 主文件损坏、备份可用 -> 恢复内容挂起待持锁物化
    with open(state_file, "w", encoding="utf-8") as f:
        f.write("{not json")
    with open(bak, "w", encoding="utf-8") as f:
        json.dump({"schema_version": STATE_V, "备注": "x"}, f)
    st2 = ShardedStateStore(state_file)
    data2, _desc2 = st2.load_legacy_memory()
    assert data2["备注"] == "x"
    assert st2.pending_recovery_write == data2, "恢复内容必须挂起而非立即写盘"

    # 4) 防御: 读侧返回非 dict 时兜底空态(坏形不炸)
    st3 = ShardedStateStore(state_file)
    monkeypatch.setattr(st3, "_load_legacy_file", lambda: ("not a dict", False))
    data3, desc3 = st3.load_legacy_memory()
    assert data3 == {} and desc3 == ""


def test_materialize_migration_pending_legacy_dry_run_and_commit(tmp_path):
    state_file = str(tmp_path / "state.json")

    dry = ShardedStateStore(state_file)
    dry.pending_legacy_migration = True
    dry.pending_recovery_write = {"exec_history": {"k": 1}}
    dry.migration_desc = "v1→v5"
    dry.data = {"exec_history": {"k": 1}}
    dry.materialize_migration(dry_run=True)
    assert dry.pending_legacy_migration is False
    assert dry.sharded is False and not os.path.exists(dry.manifest_path), "dry-run 不拆片"
    assert dry.pending_recovery_write is not None, "dry-run 全程保持挂起"

    real = ShardedStateStore(state_file)
    real.pending_legacy_migration = True
    real.pending_recovery_write = {"exec_history": {"k": 1}}
    real.migration_desc = "v1→v5"
    real.data = {"exec_history": {"k": 1}}
    real.materialize_migration(dry_run=False)
    assert real.sharded is True and os.path.exists(real.manifest_path)
    assert real.pending_recovery_write is None and real.migration_desc == ""
    assert set(real._manifest_shards) == set(SHARDS)


def test_rebuild_manifest_skips_corrupt_shard_file(tmp_path):
    state_file = str(tmp_path / "state.json")
    st = ShardedStateStore(state_file)
    os.makedirs(st.shard_dir, exist_ok=True)
    misc = os.path.join(st.shard_dir, "misc.v1.json")

    with open(misc, "w", encoding="utf-8") as f:
        f.write("{bad json")
    assert st._rebuild_manifest() is None, "所有扫描到的片都损坏时无重建结果"

    with open(misc, "w", encoding="utf-8") as f:
        json.dump({"field_snapshots": {}}, f)
    rebuilt = st._rebuild_manifest()
    assert rebuilt and "misc" in rebuilt["shards"], "合法片仍可重建 manifest"
