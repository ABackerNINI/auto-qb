"""State 分片存储期三「四 flush 面 + 危险动作屏障」语义验收(plan 26-12-20-2343 D10/D11)。

守什么: 期二把写点迁到显式 API 后, 落盘时机仍散在周期/退出/危险动作三处。本文件钉住
D10 的四面语义 —— 周期 maybe_flush 只写脏片且「非脏 + 破间隔」为 no-op; flush_dirty
默认守间隔闸、ignore_interval=True 强制; flush_all 优雅退出全量 + fsync; barrier 在
删种与 relocate 下发 setLocation 两个不可逆动作前先落盘, 不因周期未到丢凭据。

与 test_state_store.py / test_state_api_behavior.py 的分工: 那两份测分片引擎拓扑与显式
API 标脏; 本文件测**落盘时机与顺序**(manifest generation 是否推进、哪几片换了新版本、
屏障与 qB 动作的先后)。测试桩的落盘计数通过 manifest 版本面观察, 不依赖 mock 私有 I/O。

## 测试计划(每个测试函数一条)
- test_maybe_flush_noop_when_clean_and_due: 分片态无脏片 + 破间隔 -> manifest 与分片文件一字不动, 到期点仍顺延
- test_maybe_flush_dirty_writes_only_dirty_shard: 只有被标脏的那片换 v2 文件, 其余片仍指向 v1
- test_flush_dirty_interval_gate_and_force: 默认守间隔闸未到期 no-op, ignore_interval=True 立即提交脏片(假钟构造期注入)
- test_flush_dirty_gate_shares_clock_with_next_flush_at: 守闸与 next_flush_at 同源 —— 推假钟到点才写, 未到不写
- test_flush_all_rewrites_every_shard: 全量面把 5 片与 manifest 全部换代(优雅退出的落盘口径)
- test_skip_delete_barrier_precedes_torrents_delete: 删种前 misc 片屏障先落盘再下发 torrents_delete, 凭据不因周期未到丢失
- test_relocate_barrier_precedes_set_location: 下发 setLocation 前 relocate 片屏障先落盘(相位切换的不可逆点)
- test_relocate_barrier_tolerates_barrierless_state: 轻量测试桩无 barrier 时跳过不阻断(与 _load_jobs 同款容错)
- test_graceful_exit_wires_flush_all: 静态守阵 —— qbmanager finally 走 flush_all 而非直接 save
"""
import json
import os
import types
from pathlib import Path

from clock import FakeClock
from helpers import FakeClient, FakeConfig, pin_disk_usage, relocate_env
from ops_support import make_mgr, seed_paused

from auto_qb.core.modules.ops_common import SKIP_PHASE_DELETING, SkipJob
from auto_qb.core.state import StateService
from auto_qb.core.state_store import SHARDS


def _sharded_service(tmp_path, clock=None):
    """直建分片态服务(不经 legacy 物化): 5 片 v1 + manifest, 内存态与盘面同内容

    clock 非空时构造期注入(clock.py D8 制), 使守闸钟面与调用方同源, 无需改私有 _clock。
    """
    state_file = str(tmp_path / "state.json")
    svc = StateService(state_file) if clock is None else StateService(state_file, clock=clock)
    svc.data = {
        "exec_history": {
            "r:h": {
                "ts": 1.0,
                "date": "2026-12-21",
                "hour": 0
            }
        },
        "rule_traces": {
            "r:h": [{
                "ts": 1.0,
                "date": "2026-12-21"
            }]
        },
        "relocate": {
            "jobs": {}
        },
        "field_snapshots": {
            "HA": {
                "category": "x"
            }
        },
        "speed_limit_curve": {
            "2026-12-21": 100
        },
        "skip_check_backup": {
            "HA": {
                "path": "backup.torrent"
            }
        },
    }
    svc._store.commit_memory_to_shards()
    return svc


def _manifest(svc):
    with open(svc._store.manifest_path, encoding="utf-8") as f:
        return json.load(f)


def test_maybe_flush_noop_when_clean_and_due(tmp_path):
    """非脏 + 破间隔 = no-op: 不重写 manifest, 不产生新版本片, 到期点照常顺延(D10)"""
    svc = _sharded_service(tmp_path)
    before = _manifest(svc)
    svc.next_flush_at = 0.0
    svc.maybe_flush(1000.0, 30.0)

    assert _manifest(svc) == before, "无脏片时到期不得推进 generation/重写 manifest"
    assert not [n for n in os.listdir(svc._store.shard_dir) if n.endswith(".v2.json")], "非脏不得产生新版本片"
    assert svc.next_flush_at == 1030.0, "no-op 也要顺延到期点(守间隔语义不变)"


def test_maybe_flush_dirty_writes_only_dirty_shard(tmp_path):
    """周期落盘只写脏片: misc 换 v2, 其余四片仍指向 v1(写放大与脏片数成正比)"""
    svc = _sharded_service(tmp_path)
    before = _manifest(svc)
    svc.set("skip_check_backup", {"HA": {"path": "new.torrent"}})  # misc 片脏
    svc.next_flush_at = 0.0
    svc.maybe_flush(1000.0, 30.0)
    after = _manifest(svc)

    assert after["generation"] == before["generation"] + 1
    changed = {n for n in SHARDS if after["shards"][n]["file"] != before["shards"][n]["file"]}
    assert changed == {"misc"}, f"只应写 misc 片, 实际换了 {changed}"
    for name in SHARDS:
        assert os.path.exists(os.path.join(svc._store.shard_dir, after["shards"][name]["file"]))


def test_flush_dirty_interval_gate_and_force(tmp_path):
    """显式脏片面: 默认守间隔闸未到期不写; ignore_interval=True 绕过闸立即提交"""
    clock = FakeClock(start=1000.0)
    svc = _sharded_service(tmp_path, clock=clock)  # 构造期注入假钟, 不改私有 _clock
    svc.next_flush_at = clock.now() + 100.0  # 到期点由同一假钟设定(1100.0), 与守闸同源
    svc.set("relocate", {"jobs": {"j": {"phase": "moving"}}})
    before = _manifest(svc)

    svc.flush_dirty()
    assert _manifest(svc) == before, "未到期时显式 flush_dirty 也守闸"

    svc.flush_dirty(ignore_interval=True)
    after = _manifest(svc)
    assert after["generation"] == before["generation"] + 1
    assert after["shards"]["relocate"]["file"] != before["shards"]["relocate"]["file"]


def test_flush_dirty_gate_shares_clock_with_next_flush_at(tmp_path):
    """守闸同源: 推假钟到 next_flush_at 才写 —— 证明 flush_dirty 读的是注入钟而非真钟"""
    clock = FakeClock(start=1000.0)
    svc = _sharded_service(tmp_path, clock=clock)
    svc.next_flush_at = clock.now() + 30.0  # 到期点由注入假钟设定(1030.0)
    svc.set("relocate", {"jobs": {"j": {"phase": "moving"}}})
    before = _manifest(svc)

    svc.flush_dirty()
    assert _manifest(svc) == before, "假钟未到到期点: 守闸不写(真钟此刻已远超 1030, 若不同源必误写)"

    clock.advance(30.0)  # 假钟推到 1030.0 = 到期点
    assert clock.now() == svc.next_flush_at
    svc.flush_dirty()
    after = _manifest(svc)
    assert after["generation"] == before["generation"] + 1, "假钟到点后守闸放行, 提交脏片"
    assert after["shards"]["relocate"]["file"] != before["shards"]["relocate"]["file"]


def test_flush_all_rewrites_every_shard(tmp_path):
    """全量面: 5 片与 manifest 全部换代, 不留未提交面(优雅退出/人工触发的口径)"""
    svc = _sharded_service(tmp_path)
    before = _manifest(svc)
    svc.flush_all()
    after = _manifest(svc)

    assert after["generation"] == before["generation"] + 1
    for name in SHARDS:
        assert after["shards"][name]["file"] != before["shards"][name]["file"], f"{name} 片未全量重写"
        assert os.path.exists(os.path.join(svc._store.shard_dir, after["shards"][name]["file"]))


def test_skip_delete_barrier_precedes_torrents_delete(tmp_path):
    """删种前屏障: 周期远未到也先把 skip_check_backup 凭据落盘, 顺序为 barrier -> delete"""
    mgr = make_mgr(FakeConfig())
    client = FakeClient()
    mgr.client = client
    tor = seed_paused(mgr, client, hash="HA")
    state = mgr.ctx.state
    state.set("skip_check_backup", {"HA": {"path": "backup.torrent"}})
    state.next_flush_at = 1e12  # 周期远未到: 只有屏障能救凭据

    order = []
    real_barrier = state.barrier

    def spy_barrier(shard):
        order.append(("barrier", shard))
        real_barrier(shard)

    state.barrier = spy_barrier
    client.torrents_delete = lambda **kw: order.append(("delete", kw["torrent_hashes"]))

    job = SkipJob(hash="HA", tor=tor, source="rule", auto_start=False, has_reference=True, phase=SKIP_PHASE_DELETING)
    mgr.ctx.ops._skip_step_delete(job)

    assert order == [("barrier", "misc"), ("delete", "HA")], f"屏障必须先于删种: {order}"
    with open(state.state_file, encoding="utf-8") as f:
        persisted = json.load(f)
    assert persisted["skip_check_backup"]["HA"]["path"] == "backup.torrent", "删种前凭据必须已落盘"


def test_relocate_barrier_precedes_set_location(tmp_path, monkeypatch):
    """相位切换屏障: 下发 setLocation 前 relocate 片先落盘(强杀跳过 finally 的兜底)"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="pausedUP")
    mod = mgr.host.get("relocate")
    state = mgr.ctx.state
    state.next_flush_at = 1e12

    order = []
    real_barrier = state.barrier

    def spy_barrier(shard):
        order.append(("barrier", shard))
        real_barrier(shard)

    state.barrier = spy_barrier
    real_set_location = client.torrents_set_location

    def spy_set_location(**kw):
        order.append(("set_location", kw["location"]))
        return real_set_location(**kw)

    monkeypatch.setattr(client, "torrents_set_location", spy_set_location)

    recs = [mgr.store.by_hash["HA"]]
    item = mod._start_job(
        recs, dst, mod._group_facts(recs, dst, client), {
            "cls": "ok",
            "notes": [],
            "reasons": []
        }, client
    )

    assert item["cls"] == "started", item
    assert order[0] == ("barrier", "relocate"), f"下发 setLocation 前必须先落盘: {order}"
    assert ("set_location", dst) in order, order
    assert order.index(("barrier", "relocate")) < order.index(("set_location", dst))


def test_relocate_barrier_tolerates_barrierless_state(tmp_path, monkeypatch):
    """轻量测试桩的 state 无 barrier 时跳过, 不阻断 setLocation(与 _load_jobs 同款容错)"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="pausedUP")
    mgr.ctx.state = types.SimpleNamespace(data={})
    mod = mgr.host.get("relocate")
    recs = [mgr.store.by_hash["HA"]]
    item = mod._start_job(
        recs, dst, mod._group_facts(recs, dst, client), {
            "cls": "ok",
            "notes": [],
            "reasons": []
        }, client
    )
    assert item["cls"] == "started", item


def test_graceful_exit_wires_flush_all():
    """静态守阵: 优雅退出 finally 走 flush_all, 不再直接 save(D10 全量 + fsync)"""
    root = Path(__file__).resolve().parents[2]
    src = (root / "src" / "auto_qb" / "core" / "qbmanager.py").read_text(encoding="utf-8")
    finally_block = src.split("        finally:", 1)[1]
    assert "self.ctx.state.flush_all()" in finally_block, "优雅退出必须走全量落盘面"
    assert "self.ctx.state.save()" not in finally_block, "退出路径不得再直接 save"
