"""test_relocate_never_started 测试计划: 未开始种子整组移动误拦修复(计划 26-12-01-0425 S1-S5)

验收判据(plan §04 S1-S5):
- S1: progress==0 且全量声明文件(原名 + .!qB 孪生)stat miss 才判未开始; 完成但缺文件仍走
  GATE_SOURCE_MISSING(E2.2); 不采用 fastresume 判据(P1 实测排除)。
- S2: 全未开始组(含单成员)即时原生 setLocation, 零 job/零闸门/零延后队列; 混合组只把
  其余成员交 evaluate_group_unit/_start_job, 未开始成员不进 job.hashes。
- S3: 成功终态(direct / PHASE_DONE)补发延后 setLocation, 清单进 state_file, 重启续跑,
  重复零副作用; 其余搬迁失败不提前挪动延后成员。
- S4: accepted/pending 回执语义 + started 分型, 三入口共用 relocate_execute 拆桶。
- S5: 纯函数与执行链守阵; 真机 RM04 风格用例不引入新外部状态, 留主 agent 验收。

## 测试计划(每个测试函数一条)
- test_never_started_of_pure_table: 纯判据表 —— progress 非 0 / 空声明 / 部分在盘 /
  .!qB 态 / 不可判定 / 全量缺失六态
- test_never_started_single_member_native_move_immediate: 单成员+未开始即时原生改目录,
  零 job 账 / 零闸门 / 零延后 / 零 move_stalled 路径
- test_never_started_native_move_idempotent_when_store_stale: qB 现场已到 dst 但产品快照
  仍留 src 时复投 skip, 零重复 setLocation(RM04-39 真机耐久轮实测缺口)
- test_never_started_all_members_native_move_immediate: 全未开始多成员组同样即时执行
- test_mixed_group_defers_never_started_out_of_job: 混合组只把其余成员交建账,
  未开始成员不进 job.hashes、挂 plan.deferred、回执 accepted
- test_completed_but_missing_still_blocked_source_missing: E2.2 对照 —— 完成但源侧全 miss
  仍 GATE_SOURCE_MISSING, 不摘组不建账
- test_never_started_unknown_progress_falls_back_to_source_missing: r2 F11 / r3 F16 ——
  progress 不可判定表(None/空串/坏值/缺失)不借默认 0.0 判未开始, 保守回落 GATE_SOURCE_MISSING
- test_deferred_flush_on_direct_done_and_receipt_supplement: direct 成功终态补发延后
  setLocation, T4 两段回执出 started 补发条目
- test_deferred_pending_survives_restart_and_flushes_once: 待执行清单随 state_file 跨轮
  恢复且重复调用零副作用
- test_failed_remaining_keeps_deferred_pending: 其余搬迁失败 => 延后成员不提前挪动
- test_chain_gate_exempts_deferred_member: 删链门成员豁免集合 = hashes ∪ 待执行清单,
  防止 job 自锁 REASON_CHAIN_DEPS
- test_receipt_summary_counts_accepted_without_started: 回执 accepted 桶独立计数,
  不冒充 started
- test_three_entry_paths_share_split: 单发 Web / 批量 Web / 规则 move_to 三入口都经
  relocate_execute, accepted 语义不误报失败
- test_accepted_not_emitted_when_downstream_gate_blocks: 下游闸门阻断建账时不发
  accepted 空头承诺(评审 F1)
- test_never_started_native_move_dry_run_no_write: 即时原生改目录 dry-run 零写 API
- test_never_started_native_move_failure_retryable: setLocation 失败回 blocked 不建账,
  可原样重试成功
- test_live_at_dst_fallback_when_client_unreadable: 现场读抛错/空/缺字段一律保守回落,
  仍照常下发
- test_flush_deferred_live_at_dst_skips_stale_store: 延后清单也用 qB 现场双读,
  快照滞后不重复下发(评审 F2)
- test_flush_deferred_failure_keeps_pending_then_retries: 延后下发失败留账不补发,
  恢复后只补发一次
- test_deferred_reported_dedup_suppresses_repeat_receipt: 已报 hash 再进清单不重复补发
- test_recover_deferred_runs_from_task_line: DONE 账经正常 tick 自动续跑延后清单
- test_mixed_group_multiple_deferred_members: 混合组两枚未开始成员完整入清单/
  accepted 汇总/终态逐个补发
"""
import copy
import os

import types

from dataclasses import replace

import pytest

from auto_qb.core.modules import relocate_units as ru
from auto_qb.core.modules.relocate_mod import RelocateModule
from auto_qb.rules.actions.transfer import MoveToAction

from helpers import FakeTorrent, _fake_file, make_ctx, pin_disk_usage, relocate_env, seed_store
from relocate_exec_support import _facts_mod, _job, _rec, _simulate_moved


def _remove_source_files(content):
    """把源侧声明文件全部删掉(模拟从未落盘; 无 fastresume 判据参与)"""
    for name in os.listdir(content):
        p = os.path.join(content, name)
        if os.path.isfile(p):
            os.remove(p)


def _solo_env(tmp_path, monkeypatch, progress=0.0):
    """单成员组 + 源侧文件全 miss 的底座(_buckets 直接指定单记录, 绕开分组键漂移)"""
    mgr, client, src, dst, content, files = relocate_env(tmp_path, progress=progress, state="pausedDL")
    _remove_source_files(content)
    mod = mgr.host.get("relocate")
    rec = mgr.store.by_hash["HA"]
    monkeypatch.setattr(mod, "_buckets", lambda req: ([], [[rec]]))
    return mgr, client, mod, src, dst, content, files, rec


def _mixed_env(tmp_path, monkeypatch, receipt_cmd_id=""):
    """混合组底座: HA 完成且文件在盘, HB progress=0 且另存路径无文件

    两条记录经 _buckets 替身强制并成一组(真分组按物理内容根会拆开, 本用例只验执行链
    的摘组/延后语义); mover 取 HA, 其余闸门面与真实 happy-path 一致。
    """
    mgr, client, src, dst, content, files = relocate_env(tmp_path)
    mod = mgr.host.get("relocate")
    never_src = os.path.join(str(tmp_path), "never-src")
    os.makedirs(never_src, exist_ok=True)
    hb = mgr.store.by_hash["HB"]
    hb.save_path = never_src  # 声明文件同 Show/e00.mkv, 但这条种子自己的源盘上全 miss
    hb.progress = 0.0
    hb.state = "pausedDL"
    monkeypatch.setattr(mod, "_buckets", lambda req: ([], [[mgr.store.by_hash["HA"], hb]]))
    items = mod.relocate_execute(["HA", "HB"], dst, origin="web", receipt_cmd_id=receipt_cmd_id)
    return mgr, client, mod, src, dst, content, files, hb, items


def test_never_started_of_pure_table():
    """纯判据六态: 只看 progress + 三态收集结果, 不读 fastresume、不触盘"""
    names = ["a.mkv", "sub/b.mkv"]
    assert ru.never_started_of(0, names, names) is True
    assert ru.never_started_of(0.0, names, names) is True
    assert ru.never_started_of(0.5, names, names) is False
    assert ru.never_started_of(1, names, names) is False  # E2.2: 完成但全 miss 不判未开始
    assert ru.never_started_of(0, (), ()) is False
    assert ru.never_started_of(0, names, ["a.mkv"]) is False  # 部分文件在盘
    assert ru.never_started_of(0, names, names, (), ["sub/b.mkv.!qB"]) is False
    assert ru.never_started_of(0, names, names, ["a.mkv"]) is False
    assert ru.never_started_of(None, names, names) is False


def test_never_started_single_member_native_move_immediate(tmp_path, monkeypatch):
    """单成员+未开始: 秒级原生改目录, 零 job 账、零闸门、零延后、零补发"""
    mgr, client, mod, _src, dst, content, files, rec = _solo_env(tmp_path, monkeypatch)
    items = mod.relocate_execute([rec.hash], dst, origin="web")
    assert len(items) == 1 and items[0]["cls"] == "started", items
    assert "未开始种子: 原生改目录(无搬迁)" in items[0]["notes"][0]
    assert client.limit_location_hashes_calls == [("set_location", ["HA"])], client.limit_location_hashes_calls
    assert mod.jobs_view() == [], mod.jobs_view()  # 零 job 账
    assert not mod._probe_receipt_outbox  # 零两段回执补发
    assert all("源文件缺失" not in n for n in items[0]["notes"])
    assert not any(r["gate"] == "source_missing" for it in items for r in it.get("reasons") or [])


def test_never_started_native_move_idempotent_when_store_stale(tmp_path, monkeypatch):
    """qB 现场已到位但产品快照滞后: 复投 skip, 零重复 setLocation(RM04-39 耐久轮缺口)"""
    mgr, client, mod, _src, dst, content, files, rec = _solo_env(tmp_path, monkeypatch)
    first = mod.relocate_execute([rec.hash], dst, origin="web")
    assert first[0]["cls"] == "started", first
    assert len(client.limit_location_hashes_calls) == 1, client.limit_location_hashes_calls
    # 模拟 qB 已改 save_path、产品 store 还停在旧快照(真机实测 1 拍滞后):
    # 单测桩里 store 与 client.torrents 原是同一对象, 必须换副本才造得出滞后。
    live = copy.copy(rec)
    live.save_path = dst
    client.torrents[rec.hash] = live
    assert str(rec.save_path).replace("\\", "/").rstrip("/") != str(dst).replace("\\", "/").rstrip("/")
    again = mod.relocate_execute([rec.hash], dst, origin="web")
    assert again[0]["cls"] == "skip", again
    assert "未重复改目录" in " ".join(again[0]["notes"]), again
    assert len(client.limit_location_hashes_calls) == 1, client.limit_location_hashes_calls
    assert mod.jobs_view() == [], mod.jobs_view()


def test_never_started_all_members_native_move_immediate(tmp_path, monkeypatch):
    """全未开始多成员: 同一条原生 setLocation 带全组 hash, 仍零 job 账"""
    mgr, client, src, dst, content, files = relocate_env(tmp_path, progress=0.0, state="pausedDL")
    _remove_source_files(content)
    mod = mgr.host.get("relocate")
    items = mod.relocate_execute(["HA", "HB"], dst)
    assert len(items) == 1 and items[0]["cls"] == "started", items
    assert set(items[0]["hashes"]) == {"HA", "HB"}
    assert client.limit_location_hashes_calls == [("set_location", ["HA", "HB"])]
    assert mod.jobs_view() == []


def test_mixed_group_defers_never_started_out_of_job(tmp_path, monkeypatch):
    """混合组: 未开始成员不进 job.hashes, 只落 plan.deferred 与 accepted 回执"""
    mgr, client, mod, _src, dst, _content, _files, hb, items = _mixed_env(tmp_path, monkeypatch)
    assert len(items) == 2, items
    assert items[0]["cls"] == "accepted" and items[0]["hashes"] == ["HB"], items[0]
    assert "已受理/待执行" in items[0]["notes"][0]
    assert items[1]["cls"] == "started" and items[1]["hashes"] == ["HA"], items[1]
    assert client.limit_location_hashes_calls == [("set_location", ["HA"])], client.limit_location_hashes_calls
    jobs = mod.jobs_view()
    assert len(jobs) == 1 and jobs[0]["hashes"] == ["HA"], jobs
    assert jobs[0]["plan"]["deferred"] == [{"hash": "HB", "target": dst, "src": hb.save_path}], jobs[0]["plan"]
    assert "源文件缺失" not in " ".join(items[0]["notes"])


def test_completed_but_missing_still_blocked_source_missing(tmp_path, monkeypatch):
    """E2.2 对照: progress=1 + 全量 stat miss 不摘组, 仍 GATE_SOURCE_MISSING 硬拦"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path)
    _remove_source_files(content)
    mod = mgr.host.get("relocate")
    items = mod.relocate_execute(["HA"], dst)
    assert items[0]["cls"] == "blocked", items
    assert items[0]["reasons"][0]["gate"] == ru.GATE_SOURCE_MISSING, items[0]
    assert client.limit_location_hashes_calls == []
    assert mod.jobs_view() == []


def test_never_started_unknown_progress_falls_back_to_source_missing(tmp_path, monkeypatch):
    """r2 F11 / r3 F16: progress 不可判定表(None/空串/坏值/缺失)一律不判未开始"""
    pin_disk_usage(monkeypatch)
    mgr, client, mod, _src, dst, _content, _files, rec = _solo_env(tmp_path, monkeypatch)
    for value in (None, "", "abc", "missing"):
        if value == "missing":
            if hasattr(rec, "progress"):
                delattr(rec, "progress")
        else:
            rec.progress = value
        items = mod.relocate_execute([rec.hash], dst, origin="web")
        assert items[0]["cls"] == "blocked", (value, items)
        assert any(r["gate"] == ru.GATE_SOURCE_MISSING for r in items[0]["reasons"]), (value, items[0])
        assert client.limit_location_hashes_calls == [], value
        assert mod.jobs_view() == [], value
        rec.progress = 0.0  # 复位供下一格复用同一底座


def test_deferred_flush_on_direct_done_and_receipt_supplement(tmp_path, monkeypatch):
    """direct 成功终态补发延后 setLocation + T4 两段回执 started 补发"""
    pin_disk_usage(monkeypatch)
    mgr, client, mod, src, dst, content, files, hb, items = _mixed_env(tmp_path, monkeypatch, receipt_cmd_id="c-mixed")
    job = mod.get_job(items[1]["job_id"])
    assert ru.deferred_hashes_of(job.plan) == frozenset({"HB"})
    _simulate_moved(mgr, dst, files, content, mover="HA")
    for _ in range(6):
        mod.on_task_line()
    done = mod.get_job(job.job_id)
    assert done.phase == ru.PHASE_DONE and done.reason == "direct", done
    assert ("set_location", ["HB"]) in client.limit_location_hashes_calls, client.limit_location_hashes_calls
    assert not ru.deferred_entries_of(done.plan), done.plan
    out = mod.probe_receipts_take()
    assert len(out) == 1 and out[0]["cmd_id"] == "c-mixed", out
    assert out[0]["merge"] is True, "延后补发必须走增量合并(r3 F15), 否则同 cmd_id 多组互相覆盖"
    assert out[0]["items"][0]["cls"] == "started" and out[0]["items"][0]["hashes"] == ["HB"], out


def test_deferred_pending_survives_restart_and_flushes_once(tmp_path, monkeypatch):
    """待执行清单在 state_file, 新模块 _load_jobs 续跑; 二次恢复零重复下发"""
    pin_disk_usage(monkeypatch)
    mgr, client, mod, src, dst, content, files, hb, items = _mixed_env(tmp_path, monkeypatch)
    job = mod.get_job(items[1]["job_id"])
    # 模拟「其余搬迁已成功终态、延后下发前重启」: 直接落 done, 清单留在 plan 上
    mod._set_job(replace(job, phase=ru.PHASE_DONE, reason=ru.REASON_FINALIZED))
    stored = mod._ctx.state.data["relocate"]["jobs"][job.job_id]["plan"]["deferred"]
    assert stored == [{"hash": "HB", "target": dst, "src": hb.save_path}], stored
    mod2 = RelocateModule()
    mod2._ctx = mod._ctx
    assert mod2._load_jobs() >= 1
    mod2._recover_deferred()
    assert ("set_location", ["HB"]) in client.limit_location_hashes_calls, client.limit_location_hashes_calls
    assert not ru.deferred_entries_of(mod2.get_job(job.job_id).plan)
    calls = len(client.limit_location_hashes_calls)
    mod2._recover_deferred()
    assert len(client.limit_location_hashes_calls) == calls  # 幂等: 重复续跑零副作用


def test_failed_remaining_keeps_deferred_pending(tmp_path, monkeypatch):
    """其余搬迁失败: 延后成员留在清单, 不提前下发(无部分成功部分失败)"""
    pin_disk_usage(monkeypatch)
    mgr, client, mod, src, dst, content, files, hb, items = _mixed_env(tmp_path, monkeypatch)
    job = mod.get_job(items[1]["job_id"])
    mod._fail(job, "verify_mismatch", "目标侧不符")
    mod.on_task_line()  # _recover_deferred 扫到 failed 账也不会推进
    assert ("set_location", ["HB"]) not in client.limit_location_hashes_calls
    assert ru.deferred_hashes_of(mod.get_job(job.job_id).plan) == frozenset({"HB"})


def test_chain_gate_exempts_deferred_member():
    """删链门豁免集合 hashes ∪ 待执行: 未开始成员留旧根不再把 job 卡 REASON_CHAIN_DEPS"""
    mod = _facts_mod()
    src, dst = "R:/src", "R:/dst"
    mod._ctx.store.by_hash["HB"] = _rec("HB", save_path=src, progress=0)
    common = dict(job_id="j1", hashes=("HA", ), src=src, dst=dst, scope=src, alias_kind="dir")
    control = _job(**common, plan={})
    assert mod._chain_gate_deps(control)  # 对照组: 不在成员集合里 => 组外依赖
    union = _job(**common, plan={"deferred": [{"hash": "HB", "target": dst, "src": src}]})
    assert mod._chain_gate_deps(union) == []


def test_receipt_summary_counts_accepted_without_started(tmp_path, monkeypatch):
    """回执: accepted 独立成桶, 不计 started; 首条原因不被 source_missing 误导"""
    mgr, _client, _src, dst, _content, _files = relocate_env(tmp_path)
    items = [
        {
            "cls": "accepted",
            "hashes": ["HB"],
            "target": dst,
            "reasons": [],
            "notes": ["未开始种子: 已受理/待执行"],
        },
        {
            "cls": "started",
            "hashes": ["HA"],
            "target": dst,
            "reasons": [],
            "notes": ["未开始种子: 原生改目录(无搬迁)"],
        },
    ]
    mgr._relocate_receipt("c-summary", items, "测试回执")
    rec = mgr.web.results["c-summary"]
    assert rec["status"] == "ok", rec
    assert rec["truth"]["summary"]["accepted"] == 1
    assert rec["truth"]["summary"]["started"] == 1
    assert rec["truth"]["summary"]["blocked"] == 0


class _AcceptedStub:
    """relocate_execute 替身: 回 accepted item, 记录三入口调用参数"""
    def __init__(self):
        self.calls = []

    def relocate_execute(self, hashes, path="", location="", confirm=False, origin="unknown", receipt_cmd_id=""):
        target = str(location or path)
        self.calls.append((list(hashes), target, origin, receipt_cmd_id))
        return [
            {
                "cls": "accepted",
                "hashes": list(hashes),
                "target": target,
                "reasons": [],
                "notes": ["未开始种子: 已受理/待执行"],
            }
        ]


def test_three_entry_paths_share_split(tmp_path, monkeypatch):
    """三入口共享拆桶结果: Web 单发/批量出 accepted 回执, 规则 move_to 不误报闸门拒绝"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, data_dir=False)
    stub = _AcceptedStub()
    mgr.ctx.relocate = stub
    mgr.web.commands.put(("set_torrent_location", {"hash": "HA", "location": dst, "cmd_id": "c-single"}))
    mgr.web.commands.put(
        ("bulk_torrents", {
            "hashes": ["HB"],
            "action": "location",
            "location": dst,
            "cmd_id": "c-bulk"
        })
    )
    mgr.web.consume_commands()
    assert [c[2] for c in stub.calls] == ["web", "web"], stub.calls
    assert mgr.web.results["c-single"]["truth"]["summary"]["accepted"] == 1
    assert mgr.web.results["c-bulk"]["truth"]["summary"]["accepted"] == 1
    # 规则路径: 无交互、无两段回执, accepted 按已受理成功返回(不误报失败)
    tor = mgr.store.by_hash["HA"]
    ctx = make_ctx(mgr, tor, client)
    ctx.config.relocate.enabled = True
    mod_ctx = mgr.ctx
    mod_ctx.relocate = stub
    result = MoveToAction({"path": dst}).execute(ctx)
    assert result.is_ok and "已受理/待执行" in result.message, result
    assert stub.calls[-1][2] == "rule"


def test_accepted_not_emitted_when_downstream_gate_blocks(tmp_path, monkeypatch):
    """评审 F1: 下游闸门阻断建账时不发 accepted 空头承诺"""
    mgr, client, _src, dst, _content, _files = relocate_env(tmp_path)
    mod = mgr.host.get("relocate")
    never_src = os.path.join(str(tmp_path), "never-src")
    os.makedirs(never_src, exist_ok=True)
    hb = mgr.store.by_hash["HB"]
    hb.save_path = never_src
    hb.progress = 0.0
    hb.state = "pausedDL"
    live = client.torrents["HB"]
    live.save_path = never_src
    live.progress = 0.0
    monkeypatch.setattr(mod, "_buckets", lambda req: ([], [[mgr.store.by_hash["HA"], hb]]))
    monkeypatch.setattr(
        mod, "_deployment_gate", lambda client, hashes: {
            "cls": "blocked",
            "hashes": list(hashes),
            "reasons": [{
                "gate": "bt_backup",
                "text": "blocked by test"
            }],
        }
    )
    items = mod.relocate_execute(["HA", "HB"], dst, origin="web")
    assert all(it.get("cls") != "accepted" for it in items), items
    assert any(it.get("cls") == "blocked" for it in items), items
    assert mod.jobs_view() == [], mod.jobs_view()


def test_never_started_native_move_dry_run_no_write(tmp_path, monkeypatch):
    """即时原生改目录 dry-run: 零写 API, 回执 ok + 明确 note"""
    mgr, client, mod, _src, dst, _content, _files, rec = _solo_env(tmp_path, monkeypatch)
    monkeypatch.setattr(mod, "_dry_run", lambda: True)
    items = mod.relocate_execute([rec.hash], dst, origin="web")
    assert items[0]["cls"] == "ok", items
    assert "dry-run: 未下发 setLocation" in " ".join(items[0]["notes"]), items
    assert client.limit_location_hashes_calls == [], client.limit_location_hashes_calls


def test_never_started_native_move_failure_retryable(tmp_path, monkeypatch):
    """setLocation 失败回 blocked 不建账, 原样重试成功"""
    mgr, client, mod, _src, dst, _content, _files, rec = _solo_env(tmp_path, monkeypatch)
    original = client.torrents_set_location
    state = {"fail": True}

    def flaky(**kw):
        if state["fail"]:
            state["fail"] = False
            raise RuntimeError("boom")
        return original(**kw)

    monkeypatch.setattr(client, "torrents_set_location", flaky)
    first = mod.relocate_execute([rec.hash], dst, origin="web")
    assert first[0]["cls"] == "blocked", first
    assert first[0]["reasons"][0]["gate"] == "set_location_failed", first
    assert mod.jobs_view() == [], mod.jobs_view()
    second = mod.relocate_execute([rec.hash], dst, origin="web")
    assert second[0]["cls"] == "started", second
    assert mod.jobs_view() == [], mod.jobs_view()


def test_live_at_dst_fallback_when_client_unreadable():
    """现场读抛错/空/缺字段一律保守回落, 仍照常下发 setLocation(评审 F6)"""
    mod = _facts_mod()
    rec = FakeTorrent(hash="HA", save_path="R:/src")
    bad = [
        lambda: (_ for _ in ()).throw(RuntimeError("boom")),
        lambda: [],
        lambda: [{}],
        lambda: [types.SimpleNamespace(hash="HA")],
    ]
    for make_infos in bad:
        calls = []
        client = types.SimpleNamespace(
            torrents_info=lambda **kw: make_infos(),
            torrents_set_location=lambda **kw: calls.append(kw),
        )
        item = mod._native_move_item([rec], "R:/dst", client)
        assert item["cls"] == "started", item
        assert len(calls) == 1, calls


def test_flush_deferred_live_at_dst_skips_stale_store(tmp_path, monkeypatch):
    """延后清单也用 qB 现场双读: 快照滞后不重复下发(评审 F2)"""
    pin_disk_usage(monkeypatch)
    mgr, client, mod, _src, dst, _content, _files, _hb, items = _mixed_env(
        tmp_path, monkeypatch, receipt_cmd_id="c-live"
    )
    job = mod.get_job(items[1]["job_id"])
    mod._set_job(replace(job, phase=ru.PHASE_DONE, reason=ru.REASON_FINALIZED))
    job = mod.get_job(job.job_id)
    before = len(client.limit_location_hashes_calls)
    live = copy.copy(mgr.store.by_hash["HB"])
    live.save_path = dst
    client.torrents["HB"] = live
    assert mod._flush_deferred(job) == 0
    assert ("set_location", ["HB"]) not in client.limit_location_hashes_calls[before:]
    assert not ru.deferred_entries_of(mod.get_job(job.job_id).plan)
    assert mod.probe_receipts_take() == []


def test_flush_deferred_failure_keeps_pending_then_retries(tmp_path, monkeypatch):
    """延后下发失败留账不补发, 恢复后只补发一次(评审 F7)"""
    pin_disk_usage(monkeypatch)
    mgr, client, mod, _src, dst, _content, _files, _hb, items = _mixed_env(
        tmp_path, monkeypatch, receipt_cmd_id="c-flush"
    )
    job = mod.get_job(items[1]["job_id"])
    mod._set_job(replace(job, phase=ru.PHASE_DONE, reason=ru.REASON_FINALIZED))
    original = client.torrents_set_location
    state = {"fail": True}

    def flaky(**kw):
        if state["fail"]:
            state["fail"] = False
            raise RuntimeError("boom")
        return original(**kw)

    monkeypatch.setattr(client, "torrents_set_location", flaky)
    assert mod._flush_deferred(mod.get_job(job.job_id)) == 0
    assert ru.deferred_hashes_of(mod.get_job(job.job_id).plan) == frozenset({"HB"})
    assert mod.probe_receipts_take() == []
    state["fail"] = False
    assert mod._flush_deferred(mod.get_job(job.job_id)) == 1
    out = mod.probe_receipts_take()
    assert len(out) == 1 and out[0]["items"][0]["hashes"] == ["HB"], out


def test_deferred_reported_dedup_suppresses_repeat_receipt(tmp_path, monkeypatch):
    """已报 hash 再进清单不重复补发(评审 F8)"""
    pin_disk_usage(monkeypatch)
    mgr, client, mod, _src, dst, _content, _files, _hb, items = _mixed_env(
        tmp_path, monkeypatch, receipt_cmd_id="c-dedup"
    )
    job = mod.get_job(items[1]["job_id"])
    plan = dict(job.plan or {})
    plan["deferred_reported"] = ["HB"]
    mod._set_job(replace(job, plan=plan))
    job = mod.get_job(job.job_id)
    assert mod._flush_deferred(job) == 1
    assert not ru.deferred_entries_of(mod.get_job(job.job_id).plan)
    assert mod.probe_receipts_take() == []


def test_recover_deferred_runs_from_task_line(tmp_path, monkeypatch):
    """DONE 账经正常 tick 自动续跑延后清单(评审 F9)"""
    pin_disk_usage(monkeypatch)
    mgr, client, mod, _src, dst, _content, _files, _hb, items = _mixed_env(tmp_path, monkeypatch)
    job = mod.get_job(items[1]["job_id"])
    mod._set_job(replace(job, phase=ru.PHASE_DONE, reason=ru.REASON_FINALIZED))
    before = len(client.limit_location_hashes_calls)
    mod.on_task_line()
    assert ("set_location", ["HB"]) in client.limit_location_hashes_calls[before:]
    assert not ru.deferred_entries_of(mod.get_job(job.job_id).plan)


def test_mixed_group_multiple_deferred_members(tmp_path, monkeypatch):
    """混合组两枚未开始成员完整入清单/accepted 汇总/终态逐个补发(评审 F10)"""
    pin_disk_usage(monkeypatch)
    mgr, client, _src, dst, _content, files = relocate_env(tmp_path)
    mod = mgr.host.get("relocate")
    ha = mgr.store.by_hash["HA"]
    hb = mgr.store.by_hash["HB"]
    never_b = os.path.join(str(tmp_path), "never-b")
    never_c = os.path.join(str(tmp_path), "never-c")
    os.makedirs(never_b, exist_ok=True)
    os.makedirs(never_c, exist_ok=True)
    hb.save_path = never_b
    hb.progress = 0.0
    hb.state = "pausedDL"
    live_b = client.torrents["HB"]
    live_b.save_path = never_b
    live_b.progress = 0.0
    hc = FakeTorrent(hash="HC", name="Show", save_path=never_c, progress=0.0, state="pausedDL")
    client.files_map["HC"] = list(files)
    client.torrents["HC"] = hc
    seed_store(mgr, [ha, hb, hc])  # 整体替换语义: 必须全量灌, 不能只追加 HC
    monkeypatch.setattr(mod, "_buckets", lambda req: ([], [[ha, hb, hc]]))
    items = mod.relocate_execute(["HA", "HB", "HC"], dst, origin="web", receipt_cmd_id="c-multi")
    accepted = [it for it in items if it.get("cls") == "accepted"]
    assert len(accepted) == 1 and set(accepted[0]["hashes"]) == {"HB", "HC"}, items
    started = [it for it in items if it.get("cls") == "started"]
    assert len(started) == 1 and started[0]["hashes"] == ["HA"], items
    job = mod.get_job(started[0]["job_id"])
    assert set(ru.deferred_hashes_of(job.plan)) == {"HB", "HC"}, job.plan
    mod._set_job(replace(job, phase=ru.PHASE_DONE, reason="direct"))
    job = mod.get_job(job.job_id)
    assert mod._flush_deferred(job) == 2
    out = mod.probe_receipts_take()
    assert len(out) == 1 and len(out[0]["items"]) == 2, out
    assert out[0]["merge"] is True, "多成员延后补发同样必须标记增量合并(r3 F15)"
    # 逐条精确断言: 一条明细只含自身 hash(新锚点 F1/F2: 集合断言漏掉重复明细)
    assert [it["hashes"] for it in out[0]["items"]] == [["HB"], ["HC"]], out
    assert all(len(it["hashes"]) == 1 for it in out[0]["items"]), out
