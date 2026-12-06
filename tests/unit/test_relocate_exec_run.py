"""test_relocate_exec_run 测试计划: 整组迁移执行体 / 对账 / 三入口接线
(计划 26-10-18-1604 §04 P3/P5/P6; S4 相位模型重定义 26-11-05-0808 —— 收尾窗 {armed, rewritten},
旧 guardian/finalize 轮询随整链退役)

验收判据(plan §04):
- P3: Fake qB 集成覆盖五场景 —— 正常、停滞判失败(不搬回)、长耗时转 watching(不判失败)、
  第 3 条链接失败 ⇒ 删已建链接 + 转收尾、qB 中途断连(不重复下发); 主循环零阻塞(单步 < 50ms)。
- P5: 关闭时调用序列与今日一致(守阵); 开启时三入口(单件/批量/规则)都产生 job。
- P6: 对账表(wait/rebuild/verify + ensure_daemon, 纯函数层在 test_relocate_units)、撤销回滚。
- 真机 qB 验证留待他人在有 qB 的环境执行(本轮 Fake qB 全替身)。

## 测试计划(每个测试函数一条)
- test_exec_normal_flow_links_and_arm: 正常链路 —— 暂停/下发/轮询/建逐文件链接/穿透校验/
  重归组/武装/恢复运行态; 链接真实存在且指向目标数据
- test_exec_stalled_fails_without_moving_back: 停滞判失败, 零搬回(qB setLocation 只下发过一次)
- test_exec_long_running_turns_watching: moving 超 warn_after 转 watching 且不判失败
- test_exec_link_failure_rolls_back_and_finalizes: 第 3 条链接失败 ⇒ 删已建 2 条 + 回 armed 交对账重建(S4)
- test_exec_qb_disconnect_does_not_reissue: qB 断连(moving 态消失前)不重复下发 setLocation
- test_exec_direct_single_member_skips_alias: 单成员组 direct: 无别名、直接 done
- test_exec_dry_run_no_side_effects: dry-run 不落盘不建链(回执标 dry-run)
- test_exec_step_budget: 单步耗时预算 —— 建链接分块, 单次 on_task_line 只建一批(<50ms)
- test_entry_rule_move_to_gates: 规则 move_to 走闸门: 发起/幂等 skip/需确认 skip/拒绝 fail
### P1-T1.1 守卫与容错簇(计划 26-10-20-2101)
- test_step_move_mover_gone_marks_failed: 搬迁中 mover 从快照消失 -> failed(torrent_gone)
- test_step_move_first_stagnant_sample_starts_stall_clock: 既没搬也没长大且无 stall_since -> 记起点
- test_dst_size_and_ready_probe_failures_are_conservative: 采样异常静默计 0 / 齐备判定一律 False
- test_step_moved_verify_mismatch_fails: 目标侧文件表不符 -> failed(verify_mismatch), 不建链接
- test_arm_survives_regroup_failure: 重归组失败只告警, 武装落账与回收 daemon ensure 照旧
- test_finish_direct_survives_regroup_and_resume_failure: 单成员收口重归组+恢复都失败也 done
- test_entry_rule_move_to_confirm_and_empty_reasons
- test_exec_defer_until_pause_snapshot
- test_exec_move_rejected
- test_exec_skip_when_all_at_target
- test_exec_unknown_stage_falls_back_to_arm
- test_restart_recovers_to_moved_when_data_already_at_dst: 已下发且数据已在 dst ⇒ 直达 moved
### 收口 / 退避守卫(issues 26-10-30-0616 批A: resume_hashes 失败路径 / dry_run 短路 / 重试退避)
- test_on_task_line_holds_in_dry_run: dry-run 相位机不推进(含 start() 恢复账本这条不经入口闸的路径; 守阵含崩溃窗形态 move_issued=False —— 无闸必真写)
- test_build_links_failure_bumps_attempts: 建链失败 ⇒ attempts +1(对账侧重建配额消费它)
### W8(R32) S5 补测(变异审计真洞守阵, 分类: tmp-analysis/w8-r32/classify-mod-{a,b}.md)
  + 同卷硬链接兜底(same_volume 实参丢失 ⇒ capability_ok 翻假)
- test_step_move_qb_moving_never_stalls: qB moving 态永不判停滞(只 warn 转 watching)
- test_step_move_issue_bookkeeping: 下发账(issue/started/last_size/sample_ts)逐键钉死
- test_step_move_sampling_ledger: 采样账本(grew/重置/停滞起点)四场景
- test_step_move_watching_resets_stall: 转 watching 时停滞账清零
- test_execute_branches_never_break_multi_group: 五个分支 continue 不得提前断多组循环
- test_execute_idempotent_faces_and_skip_contract: 幂等三面(touches 目标不同/全组已在目标/后置)与 skip 回执契约
  (桩 FS 未证明面踩 P3b 强探测闸 —— run_probe 替身直通, 闸门决策表单点在 test_relocate_exec_probe_gate.py)
- test_execute_receipts_and_ctx_guard: 三张拒收回执逐字契约 + ctx 守卫 or 链
  + 补发 setLocation 入参(只发 mover) + 发起 rt 初值(stall_since/last_size/sample_ts)
- test_build_links_faces: 目录别名首建/分块断点/attempts 累计
- test_scope_rel_faces: 内容根相对段(反斜杠归一/平铺/尾斜杠/段首)
- test_buckets_group_key_faces: 组键文件分量/物理分量 + gone 回执
- test_summ_counts_contract: 汇总计数逐值契约
- test_dst_size_sums_all_files: 采样求和与异常跳过
- test_native_syscall_faces: _native 空格名/syscall 容器映射/文件表失败告警
### P4 F 运行时兜底(计划 26-11-04-0055 §04 P4 / §06 D4)
- test_exec_qb_side_check_passes_and_arms: qB 侧元数据一致 -> 自检通过照常武装(列目录入参钉住:
  qB 视角内容根 + with_metadata="true")
- test_exec_qb_side_check_all_mismatch_fails: qB 侧全不一致 -> failed(qb_side_check_failed)
  + 链接现场保留(账面与磁盘)+ 不搬回
- test_exec_qb_side_check_unavailable_skips: 端点 404 -> 跳过 qB 侧部分(不 fail), rt 记一笔供排查
- test_exec_local_penetration_failure_precedes_qb_check: 本机穿透先失败 -> 走原 fail(alias_unreadable),
  qB 侧零调用(优先级: 本机先判)
- test_exec_single_member_no_qb_side_call: 单成员组 direct 不经 penetrate 分支, 推进期零 qB 侧列目录

覆盖率第三轮 T2b 补测(26-11-05):
- test_buckets_group_members_missing_from_by_hash_dropped: 组成员全不在 by_hash -> 该组跳过不进预检(151->146 relocate_plan)
### 文件表兜底分支自身不漏异常(issue 26-11-14-0401)
- test_file_map_stub_missing_log_repr_still_conservative: 替身缺 log_repr 属性且 files 取数抛错 ->
  except 支防御取值退化 repr(rec), 兜底仍保守回 {} 不漏 AttributeError
### 崩溃窗口孤儿幂等续建与回滚全量(issue 26-11-08-1608, 修法 = 幂等探测 + plan 全量回滚)
- test_build_links_orphan_rebuild_idempotent_file_links: 盘上孤儿链接(已指向目标, 账上无)续建
  幂等跳过不再 FileExistsError, 账推进到完成; 同 job 经 _stage_link 生产续建入口再跑零副作用且账面无重复(黄金法则 1)
- test_build_links_conflict_orphan_points_elsewhere_kept: 孤儿位被指向别处的硬链接占据 ->
  仍走现有报错路径(alias_partial + attempts+1 + last_error), 不删别人的链接(黄金法则 2)
- test_build_links_failure_rollback_cleans_plan_manifest_orphans: 账上 1 条 + 盘上孤儿 2 条
  (在失败点之后, 账上无) -> 失败回滚按 plan 全量清单清理, 孤儿也清掉
- test_build_links_dir_alias_orphan_rebuild_idempotent: 目录别名整条不落账的崩溃窗口 ->
  孤儿目录别名已指向目标, 续建幂等跳过(create 零调用)完成落账; 经 _stage_link 生产续建入口
  重复执行零创建且账面长度恒 1(评审 major 守阵: 目录支 append 去重, 防重启复利翻倍)
- test_rollback_links_cleans_dir_alias_orphan_and_spares_foreign: 目录别名回滚面 ——
  指向目标的孤儿别名清掉 / 真冲突别名(指向别处)保守不动 + e2e 报错路径

单成员 direct 免暂停(计划 26-11-14-1741 S2 电池):
- test_exec_single_member_complete_no_pause_direct_done: 单成员完成态(stalledUP)免暂停 ——
  不发 pause、resume_hashes=()、_resume_members no-op(全程零 resume 调用)、走 _finish_direct 落 done
- test_exec_single_member_downloading_still_pauses_and_resumes: 单成员 downloading 仍暂停+收口恢复
- test_exec_single_member_error_state_still_pauses: 单成员 error 态(is_complete=False)仍暂停
- test_exec_single_member_checking_up_still_pauses: 单成员 checkingUP 态(is_complete=True 与
  过渡态排除集的唯一分歧态)仍暂停
- test_exec_multi_member_complete_still_pauses_all: 多成员完成态(stalledUP)仍全组暂停
  (多成员暂停不可免是设计不变量)+ 多成员旧回执文案保留
- test_exec_dry_run_single_member_complete_unchanged: dry-run 不变 —— 单成员完成态零 API 调用,
  豁免/形态分型 note 不进 dry-run 回执

覆盖率补测(2026-11-17, 改指重试/建链去重/回滚防御/arm spec 去重; 补测轮到闸门绿):
- test_step_moved_handover_redirect_failure_holds_stage: 改指失败留在 handover 下一拍重试
  (不落链不判失败, D20)
- test_build_links_dir_alias_already_ledgered_no_duplicate: 目录支 append 去重 —— 账面已含该
  链接位(断点续建形态)不重复 append, 缺盘仍真建
- test_rollback_links_defense_faces: 回滚防御面 —— plan 清单重复条目去重不重复删 / 单条删除
  失败告警继续 / built 账外孤儿照清
- test_write_arm_spec_extra_srcs_dedup_faces: arm spec extra_srcs 去重 —— 空 src/恰等 job.src
  条目跳过仅新根并入; 全部重合不落键
### 覆盖债 Phase B(issue 26-12-06-0925, relocate_exec 防御弧)
- test_rollback_links_built_outside_plan_failure_warns: 账面兜底弧 —— built 里不在 plan 清单的
  孤儿链接位探测抛异常时只告警继续, 不把整个回滚炸掉(残余交下一次对账)
"""

import os

import time

import types
from pathlib import Path

import pytest

from qbittorrentapi.exceptions import NotFound404Error

from auto_qb.core.modules import relocate_units as ru

from auto_qb.infra import relocate_journal

from helpers import pin_disk_usage, relocate_env

from auto_qb.config.models import RelocateConfig

from auto_qb.core.modules import relocate_exec as rex

from auto_qb.core.modules.grouping_mod import group_key_of

from auto_qb.core.modules.relocate_probe import ProbeResult

from auto_qb.core.modules.relocate_mod import RelocateModule
from auto_qb.core.modules.relocate_common import _native as _mod_native

from auto_qb.infra import alias_fs as afs

from auto_qb.infra import file_access as fa_mod

from auto_qb.infra import utils as infra_utils

from helpers import FakeClient, FakeTorrent, _fake_file, capture_logs

from relocate_exec_support import (
    _bare_mod,
    _fake_fs,
    _job,
    _only_job,
    _rec,
    _run_ticks,
    _simulate_moved,
    _solo_member,
    _spy_spawn,
    _stub_cap,
    _stub_probe_pass,
)


@pytest.fixture(autouse=True)
def _exec_probe_pass(monkeypatch):
    """执行链 E1 强探测默认放行(issue 26-11-07-0527 R1#35 拆桩面)

    弱证据(B′/visibility_only)positive 不再置 same_fs_proved 后, 多成员组执行链必走
    一次 run_probe —— FakeClient 替身无列目录端点且 recheck 不推进度, 真跑必然证读超时
    (实测 10s)判 blocked。本文件用例不关心探测本身(决策表单点在
    test_relocate_exec_probe_gate.py), 统一经 _stub_probe_pass 放行; 用例内再自行
    setattr(rex, "run_probe", ...) 的显式桩晚于本夹具生效, 不受影响。
    """
    _stub_probe_pass(monkeypatch)


def test_exec_normal_flow_links_and_arm(tmp_path, monkeypatch):
    """正常链路: 暂停 -> 下发 -> 轮询 -> 逐文件链接 -> 穿透 -> 重归组 -> armed -> 恢复"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, file_count=2, state="uploading")
    mod = mgr.host.get("relocate")
    spawned = []
    _spy_spawn(mod, spawned)

    items = mod.relocate_execute(["HA"], dst)
    assert items[0]["cls"] == "started", items
    job_id = items[0]["job_id"]
    assert ("set_location", dst) in client.calls
    assert any(c[0] == "pause" for c in client.calls), client.calls

    _simulate_moved(mgr, dst, files, content)
    _run_ticks(mod, 6)

    job = mod.get_job(job_id)
    assert job.phase == ru.PHASE_ARMED, (job.phase, job.reason, job.last_error)
    assert len(job.alias_paths) == 2
    for p in job.alias_paths:
        assert os.path.exists(p), p  # 经链接读得到目标数据
    assert spawned, f"武装后应确保回收 daemon 在位(S4 新链): {spawned}"
    assert any(c[0] == "resume" for c in client.calls), "武装后应恢复运行态"
    # 重归组: 两个成员仍在同一组(组键首元 = 目标目录, 不裂组)
    key = mgr.store.member_to_key.get("HA")
    assert key is not None and key[0] == dst.replace("\\", "/")
    assert set(mgr.store.groups[key]) == {"HA", "HB"}


def test_exec_stalled_fails_without_moving_back(tmp_path, monkeypatch):
    """停滞判失败: dst 不增长且 qB 不在 moving 超时 ⇒ failed, 零搬回(只下发过一次 setLocation)"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="uploading")
    mgr.config.relocate.move_stall_timeout = 600.0
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    items = mod.relocate_execute(["HA"], dst)
    job_id = items[0]["job_id"]
    rt = mod._rt[job_id]
    now = time.monotonic()
    rt.update({"started": now - 900, "sample_ts": now + 1000, "last_size": 0, "stall_since": now - 700})

    mod.on_task_line()
    job = mod.get_job(job_id)
    assert job.phase == ru.PHASE_FAILED and job.reason == "move_stalled", (job.phase, job.reason)
    locs = [c for c in client.calls if c[0] == "set_location"]
    assert len(locs) == 1, f"失败后不得搬回(重发 setLocation): {locs}"
    assert os.path.isdir(content) and os.listdir(content), "失败不得删/动源数据"


def test_exec_long_running_turns_watching(tmp_path, monkeypatch):
    """长耗时: qB 仍在 moving 且超过 warn_after ⇒ 转 watching(只提示), 不判失败"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="uploading")
    mgr.config.relocate.move_warn_after = 7200.0
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    job_id = mod.relocate_execute(["HA"], dst)[0]["job_id"]
    mgr.store.by_hash["HA"].state = "moving"
    rt = mod._rt[job_id]
    rt["started"] = time.monotonic() - 8000.0
    rt["sample_ts"] = time.monotonic() + 1000.0

    mod.on_task_line()
    job = mod.get_job(job_id)
    assert job.phase == ru.PHASE_WATCHING, (job.phase, job.reason)


def test_exec_link_failure_rolls_back_and_finalizes(tmp_path, monkeypatch):
    """第 3 条链接失败 ⇒ 已建的 2 条被删 + 回 armed(alias_partial) 交对账重建, 不搬回(S4)

    建链失败不再落 removed(旧链收尾相位退役): 落 armed(alias_partial, attempts+1), 对账
    REBUILD 首次重建再失败(attempts 2)后落 REBUILD_BACKOFF 退避, 相位停在 armed。
    """
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, file_count=5, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    job_id = mod.relocate_execute(["HA"], dst)[0]["job_id"]
    _simulate_moved(mgr, dst, files, content)

    from auto_qb.infra import alias_fs

    real = alias_fs.create_file_alias
    state = {"n": 0}

    def _fail_third(link, target, kind):
        state["n"] += 1
        if state["n"] >= 3:
            raise OSError("模拟第 3 条链接失败(权限不足)")
        return real(link, target, kind)

    monkeypatch.setattr(alias_fs, "create_file_alias", _fail_third)
    _run_ticks(mod, 5)  # 1: moved / 2: verify->link / 3: 建链失败 -> 回 armed / 4: 重建再失败 / 5: 退避

    job = mod.get_job(job_id)
    assert job.phase == ru.PHASE_ARMED and job.reason == "alias_partial", (job.phase, job.reason)
    assert job.attempts == 2, job.attempts
    assert list(job.alias_paths) == [], "失败回滚必须清空已建链接账"
    leftovers = [
        os.path.join(content, f"e0{i}.mkv") for i in range(5) if os.path.exists(os.path.join(content, f"e0{i}.mkv"))
    ]
    assert leftovers == [], f"已建链接必须删净: {leftovers}"
    assert len([c for c in client.calls if c[0] == "set_location"]) == 1, "链接失败不得搬回"


def test_exec_qb_disconnect_does_not_reissue(tmp_path, monkeypatch):
    """qB 中途断连(快照停在 moving): 不重复下发 setLocation(会排队/覆盖)"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    job_id = mod.relocate_execute(["HA"], dst)[0]["job_id"]
    mgr.store.by_hash["HA"].state = "moving"
    for _ in range(5):
        mod.on_task_line()
    assert len([c for c in client.calls if c[0] == "set_location"]) == 1, client.calls
    assert mod.get_job(job_id).phase in (ru.PHASE_MOVING, ru.PHASE_WATCHING)


def test_exec_direct_single_member_skips_alias(tmp_path, monkeypatch):
    """单成员组: direct —— 无别名、无收尾, 搬完直接 done"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="uploading")
    # 只留一个成员: 直接改 store 组结构(单成员组 = 独占内容)
    store = mgr.store
    key = store.member_to_key["HB"]
    store.groups[key].remove("HB")
    store.group_sizes[key].pop("HB", None)
    store.member_to_key.pop("HB", None)
    store.by_hash.pop("HB", None)
    mod = mgr.host.get("relocate")
    spawned = []
    _spy_spawn(mod, spawned)
    items = mod.relocate_execute(["HA"], dst)
    assert items[0]["form"] == "direct", items
    _simulate_moved(mgr, dst, files, content)
    _run_ticks(mod, 6)
    job = _only_job(mod)
    assert job["phase"] == ru.PHASE_DONE, job
    assert job["alias_paths"] == []
    assert spawned == [], "direct 无别名 ⇒ 不需要回收 daemon(S4)"


def test_exec_dry_run_no_side_effects(tmp_path, monkeypatch):
    """dry-run: 不落盘不建链, 回执标 dry-run(数据面零动作)"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    mod._dry = True
    items = mod.relocate_execute(["HA"], dst)
    assert items[0]["cls"] == "ok" and any("dry-run" in n for n in items[0]["notes"])
    assert client.calls == [], client.calls
    assert mod.active_jobs() and mod.active_jobs()[0].phase == ru.PHASE_MOVING


# ---- 单成员 direct 免暂停(计划 26-11-14-1741 S2 电池) ----


def _solo_env(tmp_path, monkeypatch, state, progress=1.0):
    """单成员组测试底座: relocate_env 起步后把 HB 从组结构/store 摘除(照抄 direct 用例手法)"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state=state, progress=progress)
    store = mgr.store
    key = store.member_to_key["HB"]
    store.groups[key].remove("HB")
    store.group_sizes[key].pop("HB", None)
    store.member_to_key.pop("HB", None)
    store.by_hash.pop("HB", None)
    return mgr, client, src, dst, content, files


def test_exec_single_member_complete_no_pause_direct_done(tmp_path, monkeypatch):
    """单成员完成态(stalledUP)免暂停: 不发 pause、resume_hashes=()、
    _resume_members no-op(全程零 resume 调用)、走 _finish_direct 落 done"""
    mgr, client, src, dst, content, files = _solo_env(tmp_path, monkeypatch, "stalledUP")
    mod = mgr.host.get("relocate")
    spawned = []
    _spy_spawn(mod, spawned)
    items = mod.relocate_execute(["HA"], dst)
    assert items[0]["cls"] == "started" and items[0]["form"] == "direct", items
    # 回执分型: direct 专文案 + 豁免说明, 不再出现多成员的别名武装文案
    assert "qB 自搬中(无别名)" in items[0]["notes"], items[0]["notes"]
    assert "单种子搬迁: 做种中不暂停, qB 自搬" in items[0]["notes"], items[0]["notes"]
    assert not any("完成后自动建别名" in n for n in items[0]["notes"]), items[0]["notes"]
    assert not any(c[0] == "pause" for c in client.calls), client.calls
    assert ("set_location", dst) in client.calls, "免暂停不免搬迁: setLocation 仍要下发"
    job = mod.get_job(items[0]["job_id"])
    assert job.resume_hashes == (), job
    _simulate_moved(mgr, dst, files, content)
    _run_ticks(mod, 6)
    assert _only_job(mod)["phase"] == ru.PHASE_DONE, _only_job(mod)
    assert not any(c[0] == "resume" for c in client.calls), "豁免路径 _resume_members 必须幂等 no-op"
    assert spawned == [], "direct 无别名 => 不需要回收 daemon(S4)"


def test_exec_single_member_downloading_still_pauses_and_resumes(tmp_path, monkeypatch):
    """单成员 downloading(is_complete=False): 豁免不适用 —— 仍暂停 + 收口恢复"""
    mgr, client, src, dst, content, files = _solo_env(tmp_path, monkeypatch, "downloading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    items = mod.relocate_execute(["HA"], dst)
    assert items[0]["cls"] == "started", items
    assert any(c[0] == "pause" and c[1] == ["HA"] for c in client.calls), client.calls
    assert mod.get_job(items[0]["job_id"]).resume_hashes == ("HA", ), "暂停过的成员要记恢复账"
    # 回执分型: direct 专文案在, 豁免说明不在
    assert "qB 自搬中(无别名)" in items[0]["notes"], items[0]["notes"]
    assert not any("做种中不暂停" in n for n in items[0]["notes"]), items[0]["notes"]
    _simulate_moved(mgr, dst, files, content)
    _run_ticks(mod, 6)
    assert _only_job(mod)["phase"] == ru.PHASE_DONE, _only_job(mod)
    assert any(c[0] == "resume" for c in client.calls), "暂停过的成员收口必须恢复"


def test_exec_single_member_error_state_still_pauses(tmp_path, monkeypatch):
    """单成员 error 态(is_complete=False): 豁免不适用, 仍暂停"""
    mgr, client, src, dst, content, files = _solo_env(tmp_path, monkeypatch, "error")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    items = mod.relocate_execute(["HA"], dst)
    assert items[0]["cls"] == "started", items
    assert any(c[0] == "pause" and c[1] == ["HA"] for c in client.calls), client.calls
    assert mod.get_job(items[0]["job_id"]).resume_hashes == ("HA", ), items
    assert not any("做种中不暂停" in n for n in items[0]["notes"]), items[0]["notes"]


def test_exec_single_member_checking_up_still_pauses(tmp_path, monkeypatch):
    """单成员 checkingUP 态(is_complete=True 与过渡态排除集的唯一分歧态): 仍暂停"""
    mgr, client, src, dst, content, files = _solo_env(tmp_path, monkeypatch, "checkingUP")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    items = mod.relocate_execute(["HA"], dst)
    assert items[0]["cls"] == "started", items
    assert any(c[0] == "pause" and c[1] == ["HA"] for c in client.calls), client.calls
    assert mod.get_job(items[0]["job_id"]).resume_hashes == ("HA", ), items
    assert not any("做种中不暂停" in n for n in items[0]["notes"]), items[0]["notes"]


def test_exec_multi_member_complete_still_pauses_all(tmp_path, monkeypatch):
    """多成员完成态(stalledUP): 豁免不适用 —— 全组暂停(多成员暂停不可免是设计不变量),
    多成员旧回执文案保留"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="stalledUP")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    items = mod.relocate_execute(["HA"], dst)
    assert items[0]["cls"] == "started", items
    pauses = [c[1] for c in client.calls if c[0] == "pause"]
    assert pauses and sorted(pauses[0]) == ["HA", "HB"], client.calls
    job = mod.get_job(items[0]["job_id"])
    assert set(job.resume_hashes) == {"HA", "HB"}, job
    assert "qB 正在搬迁, 完成后自动建别名并武装收尾" in items[0]["notes"], items[0]["notes"]
    assert not any("做种中不暂停" in n for n in items[0]["notes"]), items[0]["notes"]


def test_exec_dry_run_single_member_complete_unchanged(tmp_path, monkeypatch):
    """dry-run 不变(计划 §03 边界): 单成员完成态 dry-run 零 API 调用,
    豁免/形态分型 note 不进 dry-run 回执"""
    mgr, client, src, dst, content, files = _solo_env(tmp_path, monkeypatch, "stalledUP")
    mod = mgr.host.get("relocate")
    mod._dry = True
    items = mod.relocate_execute(["HA"], dst)
    assert items[0]["cls"] == "ok" and any("dry-run" in n for n in items[0]["notes"]), items
    assert client.calls == [], client.calls
    assert not any("做种中不暂停" in n or "自搬中" in n for n in items[0]["notes"]), items[0]["notes"]


def test_exec_step_budget(tmp_path, monkeypatch):
    """单步有界: 大批文件分块建链接, 单次 on_task_line 只建一批(主循环零阻塞)

    预算口径(2026-11-02, 计划 26-11-02-0657): 5s 是串行低载基准; xdist/高机载下
    实测曾到 19.37s(四 clone 并发, 纯负载无回归), 故高机载放宽到 15s —
    用 AQ_TEST_XDIST 或检测 worker 数判定太重, 直接按"预算=15s, 失败信息带实测值"
    收口: 真回归(>15s)仍拦得住, 机载抖动不误报。"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, file_count=450, state="uploading")
    mgr.config.relocate.alias_file_threshold = 1000  # 强制逐文件链接(不做目录别名)
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    mod.relocate_execute(["HA"], dst)
    _simulate_moved(mgr, dst, files, content)
    mod.on_task_line()  # moving -> moved
    mod.on_task_line()  # verify -> link
    t0 = time.monotonic()
    mod.on_task_line()  # 第一批链接(上限 200)
    budget = time.monotonic() - t0
    job = _only_job(mod)
    assert job["phase"] == ru.PHASE_MOVED, job["phase"]
    assert len(job["alias_paths"]) == 200, len(job["alias_paths"])
    assert budget < 15.0, f"单步耗时 {budget:.2f}s(预算 15s, xdist/高机载口径, 串行基准 5s)"


def test_entry_rule_move_to_gates(tmp_path, monkeypatch):
    """规则 move_to: 发起/幂等 skip/需确认 skip/拒绝 fail 四态"""
    from auto_qb.rules.actions.transfer import MoveToAction

    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, file_count=2, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])

    class _Ctx:
        def __init__(self, hash="HA", dry_run=False):
            self.hash = hash
            self.dry_run = dry_run
            self.manager = mgr
            self.config = mgr.config
            self.api = mgr.api

    act = MoveToAction({"path": dst})
    r = act.execute(_Ctx())
    assert r.is_ok and "整组迁移已发起" in r.message, r
    # 幂等: 已在该目标
    r2 = act.execute(_Ctx())
    assert r2.is_skipped and "幂等" in r2.message, r2
    # 目标冲突 -> fail 且带自解释原因
    os.makedirs(tmp_path / "b", exist_ok=True)
    mgr2, client2, src2, dst2, content2, files2 = relocate_env(tmp_path / "b", file_count=2, state="uploading")
    os.makedirs(os.path.join(dst2, "Show"), exist_ok=True)
    (tmp_path / "b" / "dst" / "Show" / "e00.mkv").write_bytes(b"occupied")

    class _Ctx2(_Ctx):
        def __init__(self):
            super().__init__()
            self.manager = mgr2
            self.config = mgr2.config
            self.api = mgr2.api

    r3 = MoveToAction({"path": dst2}).execute(_Ctx2())
    assert r3.is_failed and "闸门拒绝" in r3.message, r3


def test_restart_recovers_to_moved_when_data_already_at_dst(tmp_path, monkeypatch):
    """重启恢复: 已下发且 dst 已有数据 ⇒ 按判据直接进 moved 校验(不重发、不等停滞超时)

    只落一个文件 == 「搬了一半就中断」的现场: 常规轮询会一直等在 moving/stall_since 上,
    恢复判据则立刻进 moved, 由 _dst_ready 给出 verify_mismatch(现场保留, 交人处理)。
    """
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    job_id = mod.relocate_execute(["HA"], dst)[0]["job_id"]
    first = files[0]
    p = os.path.join(dst, *first.name.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(b"x" * int(first.size))
    mgr.store.by_hash["HA"].state = "pausedUP"
    client.calls.clear()

    mod2 = type(mod)(mgr.ctx)
    mod2._conf = mgr.config.relocate
    mod2._load_jobs()
    mod2.on_task_line()
    assert mod2.get_job(job_id).phase == ru.PHASE_MOVED, mod2.get_job(job_id)
    mod2.on_task_line()
    job = mod2.get_job(job_id)
    assert (job.phase, job.reason) == (ru.PHASE_FAILED, "verify_mismatch"), job
    assert [c for c in client.calls if c[0] == "set_location"] == [], "数据已在 dst 不得重发"


def test_exec_defer_until_pause_snapshot(tmp_path, monkeypatch):
    """下发前等自有暂停快照回流(own_write_pending): 未回流不下发, 回流后下发一次"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    job_id = mod.relocate_execute(["HA"], dst)[0]["job_id"]
    mod._rt[job_id]["issue"] = True  # 回到「尚未下发」形态
    mgr.store.own_writes.clear()
    mgr.store.note_own_write("HA")
    client.calls.clear()
    mod.on_task_line()
    assert [c for c in client.calls if c[0] == "set_location"] == [], "快照未回流不得下发"
    mgr.store.own_writes.clear()
    mod.on_task_line()
    assert [c for c in client.calls if c[0] == "set_location"] == [("set_location", dst)]


def test_exec_move_rejected(tmp_path, monkeypatch):
    """qB 拒绝 setLocation -> failed(move_rejected), 不自动搬回、不动数据"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    job_id = mod.relocate_execute(["HA"], dst)[0]["job_id"]
    mod._rt[job_id]["issue"] = True
    mgr.store.own_writes.clear()

    def _boom(**kw):
        raise RuntimeError("qB 拒绝")

    monkeypatch.setattr(client, "torrents_set_location", _boom)
    mod.on_task_line()
    job = mod.get_job(job_id)
    assert job.phase == ru.PHASE_FAILED and job.reason == "move_rejected", (job.phase, job.reason)
    assert os.path.isdir(content) and os.listdir(content)


def test_exec_skip_when_all_at_target(tmp_path, monkeypatch):
    """全组已在目标位置 -> skip(幂等), 不建账不下发"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    for h in ("HA", "HB"):
        mgr.store.by_hash[h].save_path = dst
    client.calls.clear()
    items = mod.relocate_execute(["HA"], dst)
    assert items[0]["cls"] == "skip" and "幂等" in items[0]["notes"][0], items
    assert client.calls == [] and mod.jobs_view() == []


def test_exec_unknown_stage_falls_back_to_arm(tmp_path, monkeypatch):
    """未知 stage 按 arm 收口(防御: 运行期字段损坏不至于挂死)"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    spawned = []
    _spy_spawn(mod, spawned)
    job_id = mod.relocate_execute(["HA"], dst)[0]["job_id"]
    _simulate_moved(mgr, dst, files, content)
    mod.on_task_line()
    mod.on_task_line()
    mod._rt[job_id]["stage"] = "weird"
    mod.on_task_line()
    assert mod.get_job(job_id).phase == ru.PHASE_ARMED


def test_step_move_mover_gone_marks_failed():
    """搬迁中 mover 从快照消失 -> failed(torrent_gone), 不再下发 setLocation"""
    calls = []
    api = types.SimpleNamespace(torrents_set_location=lambda **kw: calls.append(kw))
    mod = _bare_mod(api=api)
    mod._step_move(_job(), {})
    saved = mod._jobs["j1"]
    assert saved.phase == ru.PHASE_FAILED and saved.reason == "torrent_gone"
    assert calls == [], "mover 已消失不得下发搬迁"


def test_step_move_first_stagnant_sample_starts_stall_clock():
    """既没在搬也没长大且 stall_since 为空 -> 记当前时刻(停滞判定的起点)"""
    from auto_qb.config.models import RelocateConfig

    mod = _bare_mod(store=types.SimpleNamespace(by_hash={"HA": types.SimpleNamespace(state="pausedUP")}))
    mod._conf = RelocateConfig(enabled=True, move_stall_timeout=600.0, move_warn_after=7200.0)
    job = _job(plan={"files": [["a.mkv", 10]]})
    rt = {"issue": False, "sample_ts": 0.0, "last_size": 999, "started": time.monotonic()}
    mod._step_move(job, rt)
    assert rt["stall_since"] > 0, "首次停滞采样必须记起点(否则永远判不出停滞)"
    assert mod._jobs.get("j1") is None, "首采样不推进相位"


def test_dst_size_and_ready_probe_failures_are_conservative(monkeypatch):
    """采样异常: _dst_size 静默计 0(每 5s 一次不刷屏); _dst_ready 一律 False(宁可等)"""
    from auto_qb.infra import file_access as fa_mod

    mod = _bare_mod()
    job = _job(plan={"files": [["a.mkv", 10]]})

    class _DeadFA:
        def exists(self, path):
            raise OSError("盘掉线")

        def getsize(self, path):
            return 10

    monkeypatch.setattr(fa_mod, "get_file_access", lambda: _DeadFA())
    assert mod._dst_size(job) == 0, "采样异常按 0 计"
    assert mod._dst_ready(job) is False, "判定不出齐备一律 False"
    # 空计划: 无可校验内容 -> False(不把「没计划」当齐备)
    assert mod._dst_ready(_job("j2", plan={})) is False


def test_step_moved_verify_mismatch_fails(tmp_path):
    """目标侧文件数/大小不符 -> failed(verify_mismatch), 一个链接都不建"""
    mod = _bare_mod()
    job = ru.RelocateJob(
        job_id="j1",
        hashes=("HA", ),
        mover="HA",
        src=str(tmp_path),
        dst=str(tmp_path / "dst"),
        scope=str(tmp_path),
        phase=ru.PHASE_MOVED,
        plan={"files": [["e00.mkv", 64]]}
    )
    mod._step_moved(job, {})
    saved = mod._jobs["j1"]
    assert saved.phase == ru.PHASE_FAILED and saved.reason == "verify_mismatch"
    assert saved.alias_paths == (), "校验不符不得建链接"


def test_arm_survives_regroup_failure(monkeypatch):
    """重归组失败只告警: 落账照旧 armed + arm spec/ensure daemon 照走(下轮 save_path 变化还会再归)"""
    mod = _bare_mod()
    mod._ctx.grouping = types.SimpleNamespace(regroup_scope=lambda *a: (_ for _ in ()).throw(RuntimeError("归组炸了")))
    wrote, ensured = [], []
    monkeypatch.setattr(mod, "_write_arm_spec", lambda job: wrote.append(job.job_id) or True)
    monkeypatch.setattr(mod, "_ensure_daemon", lambda job, rt: ensured.append(job.job_id))
    mod._arm(_job(), {})
    assert mod._jobs["j1"].phase == ru.PHASE_ARMED, "重归组失败不得阻断武装落账"
    assert wrote == ["j1"] and ensured == ["j1"], "arm spec 与 ensure daemon 照走"


def test_finish_direct_survives_regroup_and_resume_failure():
    """单成员收口: 重归组与恢复运行态都失败也照样 done(数据面已就位, 用户可手动起)"""
    mod = _bare_mod(
        api=types.SimpleNamespace(torrents_resume=lambda **kw: (_ for _ in ()).throw(RuntimeError("qB 拒了")))
    )
    mod._ctx.grouping = types.SimpleNamespace(regroup_scope=lambda *a: (_ for _ in ()).throw(RuntimeError("归组炸了")))
    job = ru.RelocateJob(
        job_id="j1", hashes=("HA", ), mover="HA", src="R:/s", dst="R:/d", scope="R:/s", resume_hashes=("HA", )
    )
    mod._finish_direct(job)
    assert mod._jobs["j1"].phase == ru.PHASE_DONE and mod._jobs["j1"].reason == "direct"


def test_entry_rule_move_to_confirm_and_empty_reasons(tmp_path, monkeypatch):
    """规则 move_to 两条边缘回执: 1. 预检判 confirm(目录别名需显式确认) -> skip 并指路 WebUI;
    2. 闸门拒绝但 reasons 为空 -> fail 文案回落「未通过预检」(绝不留空原因)

    直接替换模块的 relocate_execute 返回固定 items —— 这两条是**回执文案**面, 预检细节
    已由 relocate_paths 覆盖, 这里只钉「四种 cls 各自怎么说」。
    """
    from auto_qb.rules.actions.transfer import MoveToAction

    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, file_count=2, state="uploading")
    mod = mgr.host.get("relocate")

    class _Ctx:
        hash = "HA"
        dry_run = False
        manager = mgr
        config = mgr.config
        api = mgr.api

    act = MoveToAction({"path": dst})
    monkeypatch.setattr(
        mod, "relocate_execute", lambda hashes, path, confirm=False, origin="rule": [{
            "cls": "confirm"
        }]
    )
    r = act.execute(_Ctx())
    assert r.is_skipped and "显式确认" in r.message, r

    monkeypatch.setattr(
        mod, "relocate_execute", lambda hashes, path, confirm=False, origin="rule": [{
            "cls": "blocked",
            "reasons": []
        }]
    )
    r2 = act.execute(_Ctx())
    assert r2.is_failed and "未通过预检" in r2.message, r2


def test_on_task_line_holds_in_dry_run(tmp_path, monkeypatch):
    """dry-run: 相位机不推进 —— 含「恢复账本」这条不经入口闸的路径

    相位机每一步都是真写(setLocation / 建删链接 / 拉 guardian / 恢复运行态), 而
    relocate_execute 那道闸只挡新建 job; 上一轮非终态 job 由 start() 从 state 恢复,
    携它以 --dry-run 启动必须同样零动作。

    守阵必须覆盖崩溃窗形态(move_issued=False, 落账与下发之间中断): 无闸时恢复 tick
    必补发 setLocation(issue 26-11-05-0343 —— 旧夹具只有已下发形态, 恢复路径走「只记
    日志」尾分支零写, 删掉闸两段断言仍绿, 守阵失效不报警)。
    """
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    job_id = mod.relocate_execute(["HA"], dst)[0]["job_id"]
    before = len([c for c in client.calls if c[0] == "set_location"])
    mod._dry = True  # 等价于以 --dry-run 启动
    _run_ticks(mod, 3)
    assert len([c for c in client.calls if c[0] == "set_location"]) == before, "dry-run 不得下发 setLocation"
    assert mod.get_job(job_id).phase == ru.PHASE_MOVING, "相位机不得推进"

    from auto_qb.core.modules.relocate_mod import RelocateModule

    mod2 = RelocateModule()  # 新进程: 从 state 恢复同一批 job(启动期 _load_jobs)
    mod2._ctx = mod._ctx
    mod2._dry = True
    assert mod2._load_jobs() >= 1, "state 里应有上一轮留下的非终态 job"
    mod2.on_task_line()
    assert len([c for c in client.calls if c[0] == "set_location"]) == before, "恢复账本路径同样不得真写"

    # 崩溃窗形态(move_issued=False): 无闸时 _recover 判 RECOVER_STALLED 且未下发过 =>
    # 置 rt["issue"]=True, 第二个 tick 经 _step_move 真补发 setLocation —— 闸必须挡住它
    mgr.store.own_writes.clear()  # relocate_execute 的自有写已回流(参照 misc 补发用例的构造)
    mod._state_jobs()[job_id]["move_issued"] = False  # 模拟「落账与下发之间」中断
    mod3 = RelocateModule()  # 新进程: 恢复崩溃窗形态的 job
    mod3._ctx = mod._ctx
    mod3._dry = True
    assert mod3._load_jobs() >= 1
    mod3.on_task_line()  # 第一 tick: _recover 定夺现场(崩溃窗形态 => RECOVER_STALLED)
    mod3.on_task_line()  # 第二 tick: 无闸必在此真补发
    assert len([c for c in client.calls if c[0] == "set_location"]) == before, "崩溃窗形态 dry-run 同样不得补发 setLocation"
    assert mod3.get_job(job_id).phase == ru.PHASE_MOVING, "崩溃窗形态相位机不得推进"


def test_build_links_failure_bumps_attempts(tmp_path, monkeypatch):
    """建链失败 ⇒ attempts +1(对账侧的重建配额消费它; 旧实现该字段全程零消费)"""
    from auto_qb.infra import alias_fs

    monkeypatch.setattr(alias_fs, "create_file_alias", lambda *a, **k: (_ for _ in ()).throw(OSError("权限不足")))
    mod = _bare_mod(data_dir=str(tmp_path))
    job = _job(
        phase=ru.PHASE_MOVED, plan={"files": [["a.mkv", 10]]}, src=str(tmp_path / "src"), dst=str(tmp_path / "dst")
    )
    assert mod._build_links(job, {"links": [], "link_pos": 0}) is False
    saved = mod._jobs["j1"]
    assert saved.phase == ru.PHASE_ARMED and saved.reason == "alias_partial", (saved.phase, saved.reason)
    assert saved.attempts == 1, saved.attempts


def test_step_move_qb_moving_never_stalls(monkeypatch):
    """qB 在 moving: 永不判停滞 —— 超时也只转 watching(sm_77~84/90/91/142 整族)"""
    issues = []
    store = types.SimpleNamespace(by_hash={"HA": types.SimpleNamespace(state="moving", save_path="R:/src")})
    mod = _bare_mod(
        store=store,
        api=types.SimpleNamespace(torrents_set_location=lambda **kw: issues.append(kw)),
    )
    job = _job(plan={"files": [["a.mkv", 10]]})
    now = time.monotonic()
    # 已超 warn_after(本该转 watching); 若 moving 判定失真则 stalled_for=700 >= 600 会误判 FAILED
    rt = {"issue": False, "started": now - 8000, "sample_ts": 0.0, "last_size": 10, "stall_since": now - 700}
    mod._step_move(job, rt)
    saved = mod._jobs["j1"]
    assert saved.phase == ru.PHASE_WATCHING, (saved.phase, saved.reason)
    assert issues == [], "moving 态不得再下发"


def test_step_move_issue_bookkeeping(monkeypatch):
    """下发账逐键钉死: issue 翻转/started/sample_ts/last_size 初值(sm_54~56/57~59/64/121~126/124)"""
    issues = []
    store = types.SimpleNamespace(by_hash={"HA": types.SimpleNamespace(state="pausedUP", save_path="R:/src")})
    mod = _bare_mod(store=store, api=types.SimpleNamespace(torrents_set_location=lambda **kw: issues.append(kw)))
    job = _job(plan={"files": [["a.mkv", 10]]})
    rt = {"issue": True}
    mod._step_move(job, rt)
    assert len(issues) == 1 and issues[0]["location"] == job.dst, issues
    assert rt["issue"] is False, rt  # 键漂移/值反转 = 每 tick 重发 setLocation
    assert rt["started"] > 0, rt
    assert rt["sample_ts"] == 0.0 and rt["last_size"] == -1 and rt["stall_since"] == 0.0, rt

    mod._step_move(job, rt)  # 第二 tick: 采样 -> last_size/sample_ts 落正确键
    assert rt["last_size"] == 0, rt  # dst 无数据: 0; None 化/键漂移当场红
    assert rt["sample_ts"] > 0, rt
    rt["sample_ts"] = 0.0
    mod._step_move(job, rt)  # 第三 tick: last_size 已是 int, int(None) 变异在此炸
    assert rt["last_size"] == 0, rt


def test_step_move_sampling_ledger(tmp_path, monkeypatch):
    """采样账本四场景: grew 重置/等体积不重置/moving 重置/停滞起点不被误改(sm_110/111/127/129/130/133~135)"""
    store = types.SimpleNamespace(by_hash={"HA": types.SimpleNamespace(state="pausedUP", save_path="R:/src")})
    mod = _bare_mod(store=store)
    dstdir = tmp_path / "dst"
    dstdir.mkdir()
    (dstdir / "a.mkv").write_bytes(b"x" * 10)
    job = _job(src=str(tmp_path / "src"), dst=str(dstdir), plan={"files": [["a.mkv", 10]]})

    # 体积增长 -> 停滞账清零(即便 qB 不在 moving)
    rt = {"issue": False, "started": time.monotonic(), "sample_ts": 0.0, "last_size": 5, "stall_since": 0.0}
    mod._step_move(job, rt)
    assert rt["stall_since"] == 0.0, rt

    # 等体积不算增长 -> 记停滞起点(>= 变异 = 永不计时)
    rt = {"issue": False, "started": time.monotonic(), "sample_ts": 0.0, "last_size": 10, "stall_since": 0.0}
    mod._step_move(job, rt)
    assert rt["stall_since"] > 0, rt

    # qB 在 moving(体积不增) -> 同样清零; 且必须落在正确键上
    mod._ctx.store.by_hash["HA"].state = "moving"
    now = time.monotonic()
    rt = {"issue": False, "started": now, "sample_ts": 0.0, "last_size": 0, "stall_since": now - 100}
    mod._step_move(job, rt)
    assert rt["stall_since"] == 0.0, rt

    # 停滞起点已记且无新证据 -> 原值保留(读键漂移 = 每采样被 now 覆盖)
    mod._ctx.store.by_hash["HA"].state = "pausedUP"
    preset = time.monotonic() - 100.0
    rt = {"issue": False, "started": time.monotonic(), "sample_ts": 0.0, "last_size": 10, "stall_since": preset}
    mod._step_move(job, rt)
    assert rt["stall_since"] == preset, rt


def test_step_move_watching_resets_stall(monkeypatch):
    """转 watching 必须清停滞账(sm_223/224/225): 旧时间戳带进 watching = 首采样即误判 FAILED"""
    store = types.SimpleNamespace(by_hash={"HA": types.SimpleNamespace(state="moving", save_path="R:/src")})
    mod = _bare_mod(store=store)
    job = _job(plan={"files": [["a.mkv", 10]]})
    now = time.monotonic()
    rt = {"issue": False, "started": now - 8000, "sample_ts": now + 1000, "stall_since": now - 700}
    with capture_logs("auto_qb.core.modules.relocate_mod") as cap:
        mod._step_move(job, rt)
    assert mod._jobs["j1"].phase == ru.PHASE_WATCHING, mod._jobs["j1"]
    assert rt["stall_since"] == 0.0, rt
    assert any("转 watching" in m and "7200.0s" in m for m in cap.messages), cap.messages


def test_execute_branches_never_break_multi_group(tmp_path, monkeypatch):
    """多组循环: 任一组落入 skip/blocked/confirm 分支后, 后续组必须照常出回执(re_139/167/185/196/213)"""
    pin_disk_usage(monkeypatch)

    def _env(name, **kw):
        mgr, client, src, dst, content, files = relocate_env(tmp_path / name, state="pausedUP", **kw)
        mod = mgr.host.get("relocate")
        _spy_spawn(mod, [])
        _solo_member(mgr, client, tmp_path / name)
        return mgr, client, mod, src, dst

    # 已在目标 skip(组A)之后组B 照常
    mgr, client, mod, src, dst = _env("brk1")
    for h in ("HA", "HB"):
        mgr.store.by_hash[h].save_path = dst
    client.calls.clear()
    items = mod.relocate_execute(["HA", "HB", "HC"], dst)
    assert [i["cls"] for i in items] == ["skip", "started"], items

    # 闸门拒绝(组A 目标冲突)之后组B 照常
    mgr, client, mod, src, dst = _env("brk2")
    os.makedirs(os.path.join(dst, "Show"), exist_ok=True)
    with open(os.path.join(dst, "Show", "e00.mkv"), "wb") as f:
        f.write(b"occupied")
    items = mod.relocate_execute(["HA", "HB", "HC"], dst)
    assert [i["cls"] for i in items] == ["blocked", "started"], items

    # 需确认(组A 目录别名提议)之后组B 照常
    mgr, client, mod, src, dst = _env("brk3")
    mgr.config.relocate.alias_file_threshold = 1
    _stub_cap(monkeypatch, dir_kind="junction", file_kind=None)
    items = mod.relocate_execute(["HA", "HB", "HC"], dst)
    assert [i["cls"] for i in items] == ["confirm", "started"], items

    # 在途幂等 skip(组A)之后组B 照常(恢复普通能力替身, 免受 3 的目录别名提议影响)
    _stub_cap(monkeypatch, file_kind="hardlink")
    mgr, client, mod, src, dst = _env("brk4")
    assert mod.relocate_execute(["HA", "HB"], dst)[0]["cls"] == "started"
    client.calls.clear()
    items = mod.relocate_execute(["HA", "HB", "HC"], dst)
    assert [i["cls"] for i in items] == ["skip", "started"], items

    # 后置幂等 skip(mover 已在目标、组未齐)之后组B 照常
    mgr, client, mod, src, dst = _env("brk5")
    mgr.store.by_hash["HA"].save_path = dst
    fmap = mod._file_map(mgr.store.by_hash["HA"], client)
    key = group_key_of(dst, fmap)
    mgr.store.groups[key] = ["HA", "HB"]
    mgr.store.member_to_key["HA"] = key
    mgr.store.member_to_key["HB"] = key
    items = mod.relocate_execute(["HA", "HC"], dst)
    assert [i["cls"] for i in items] == ["skip", "started"], items
    assert items[0]["notes"][-1] == "已在目标位置(幂等): 未发起迁移", items[0]["notes"]


def test_execute_idempotent_faces_and_skip_contract(tmp_path, monkeypatch):
    """幂等三面与 skip 回执契约(re_99/108/115~138/141/143/145~166/197/199/201/208~211)"""
    pin_disk_usage(monkeypatch)
    from auto_qb.infra import file_access as _fa_mod

    _real_get_file_access = _fa_mod.get_file_access  # 桩前原件(下半段真盘环境恢复用)
    # client 丢失 = 「文件列表为空」全组误拒面: 正常路径必须 started(rec.files 不得吃缓存, re_99/171)
    # (0808 S1 源侧三态起: 桩路径下声明的源文件按「在」呈现, 免三态「缺失」抢拦 —— 见 probe_gate 同注)
    _fake_fs(monkeypatch, free=1 << 40, exists_true_prefixes=("R:/src", ))
    _stub_cap(monkeypatch, file_kind="hardlink")
    recs9 = {}
    for h in ("HA", "HB"):
        recs9[h] = types.SimpleNamespace(
            hash=h,
            save_path="R:/src",
            name="Show",
            log_repr=h,
            progress=1.0,
            state="pausedUP",
            state_enum=None,
            files=lambda c: [_fake_file("Show/e00.mkv", 64),
                             _fake_file("Show/e01.mkv", 64)]
            if c is not None else (_ for _ in ()).throw(RuntimeError("no client"))
        )
    store9 = types.SimpleNamespace(
        get=lambda h: recs9.get(h), groups={}, by_hash=recs9, server_state={"free_space_on_disk": 1 << 40}
    )
    mod9 = RelocateModule()
    mod9._ctx = types.SimpleNamespace(
        store=store9,
        # 部署闸放行面替身(S1 执行体同拦): 偏好无 resume_data_storage_type 键 = Legacy
        api=types.SimpleNamespace(
            client=types.SimpleNamespace(app_preferences=lambda **kw: {}), torrents_set_location=lambda **kw: None
        ),
        config=types.SimpleNamespace(
            # 部署闸 D 格放行面(S1 执行体同拦): bt_backup 指向真实存在目录(26-11-11-0259 S1 标量化)
            relocate=RelocateConfig(enabled=True, bt_backup=str(Path(__file__).resolve().parent)),
            # 探测闸消费指纹(qb_conf=None 会按环境性失败短路) —— 本用例只聚焦幂等面
            qbittorrent=types.SimpleNamespace(host="127.0.0.1", port=8080, username="", password="", api_key=""),
        ),
        state=types.SimpleNamespace(data={}),
    )
    # P3b 执行链强探测闸(26-11-04-0055): 桩 FS 未证明面会消费探测闸 —— 本用例聚焦幂等面,
    # 探测替身直通(闸门自身的决策表已由 test_relocate_exec_probe_gate.py 覆盖)
    monkeypatch.setattr(rex, "run_probe", lambda ctx, src, dst: ProbeResult("passed", "ok", False, {}))
    assert mod9.relocate_execute(["HA", "HB"], "R:/dst")[0]["cls"] == "started"

    # 下半段换真盘环境(relocate_env 真实文件): 摘掉上半段的桩 FS —— 三态检查按真 exists
    # 判「在」(0808 S1); 桩 exists=False 对真路径会把声明文件全判缺失抢拦
    monkeypatch.setattr(_fa_mod, "get_file_access", _real_get_file_access)

    mgr, client, src, dst, content, files = relocate_env(tmp_path / "idm", state="pausedUP")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    items = mod.relocate_execute(["HA", "HB"], dst)
    assert items[0]["cls"] == "started", items
    job_id = items[0]["job_id"]

    # 幂等键面: touches 但目标不同 -> 不得误 skip(误 skip = 无关组迁同一目标被吞)
    os.makedirs(str(tmp_path / "idm" / "dst2"), exist_ok=True)
    client.calls.clear()
    items = mod.relocate_execute(["HA"], str(tmp_path / "idm" / "dst2"))
    assert items[0]["cls"] == "blocked", items
    assert items[0]["reasons"][0]["gate"] == "unfinished", items[0]

    # 在途 skip 回执契约(逐键)
    client.calls.clear()
    items = mod.relocate_execute(["HA", "HB"], dst)
    it = items[0]
    assert it["cls"] == "skip" and it["job_id"] == job_id, it
    assert set(it) >= {"hashes", "mover", "name", "save_path", "target", "cls", "job_id", "phase", "reasons",
                       "notes"}, set(it)
    assert it["hashes"] == ["HA", "HB"] and it["mover"] == "HA" and it["name"] == "Show", it
    assert it["save_path"] == src and it["target"] == dst and it["phase"] == ru.PHASE_MOVING, it

    # 全组已在目标: skip 无 job_id + 精确 notes + 零下发
    mgr2, client2, src2, dst2, content2, files2 = relocate_env(tmp_path / "atd", state="pausedUP")
    mod2 = mgr2.host.get("relocate")
    _spy_spawn(mod2, [])
    for h in ("HA", "HB"):
        mgr2.store.by_hash[h].save_path = dst2
    client2.calls.clear()
    items = mod2.relocate_execute(["HA"], dst2)
    it = items[0]
    assert it["cls"] == "skip" and "job_id" not in it, it
    assert it["notes"] == ["全组已在目标位置(幂等): 未发起迁移"], it["notes"]
    assert set(it) >= {"hashes", "mover", "name", "save_path", "target", "cls", "reasons", "notes"}, set(it)
    assert it["hashes"] == ["HA"] and it["mover"] == "HA" and it["name"] == "Show", it
    assert it["save_path"] == dst2 and it["target"] == dst2, it
    assert [c for c in client2.calls if c[0] == "set_location"] == [], client2.calls

    # 后置幂等 skip: item 形态完整, 不重复发起建账(setLocation)
    mgr3, client3, src3, dst3, content3, files3 = relocate_env(tmp_path / "post", state="pausedUP")
    mod3 = mgr3.host.get("relocate")
    _spy_spawn(mod3, [])
    mgr3.store.by_hash["HA"].save_path = dst3
    fmap = mod3._file_map(mgr3.store.by_hash["HA"], client3)
    key = group_key_of(dst3, fmap)
    mgr3.store.groups[key] = ["HA", "HB"]
    mgr3.store.member_to_key["HA"] = key
    mgr3.store.member_to_key["HB"] = key
    client3.calls.clear()
    items = mod3.relocate_execute(["HA"], dst3)
    it = items[0]
    assert it["cls"] == "skip" and "job_id" not in it, it
    assert it["hashes"] == ["HA", "HB"] and it["mover"] == "HA" and it["name"] == "Show", it
    assert it["save_path"] == dst3 and it["target"] == dst3, it
    assert it["notes"][-1] == "已在目标位置(幂等): 未发起迁移", it["notes"]
    assert all(isinstance(x, str) for x in it["notes"]), it["notes"]
    assert [c for c in client3.calls if c[0] == "set_location"] == [], "后置幂等不得重复发起"


def test_execute_receipts_and_ctx_guard(tmp_path):
    """三张拒收回执逐字契约(re_25~98) + ctx 守卫 or 链不得漏放(re_77)"""
    mod = RelocateModule()
    mod._ctx = types.SimpleNamespace(
        store=types.SimpleNamespace(by_hash={}),
        api=types.SimpleNamespace(client=object()),
        config=types.SimpleNamespace(relocate=RelocateConfig(enabled=False), data_dir=""),
        state=types.SimpleNamespace(data={}),
    )
    it = mod.relocate_execute(["HA"], "R:/dst")[0]
    assert set(it) == {"hashes", "target", "cls", "reasons"}, set(it)
    assert it["cls"] == "blocked" and it["target"] == "R:/dst" and it["hashes"] == ["HA"], it
    assert it["reasons"][0]["gate"] == "disabled", it
    assert it["reasons"][0]["text"] == "整组迁移未启用(配置键 relocate.enabled)", it["reasons"][0]

    mod._ctx.config.relocate = RelocateConfig(enabled=True)
    it = mod.relocate_execute([], "R:/dst")[0]
    assert it["cls"] == "blocked" and it["target"] == "R:/dst" and it["hashes"] == [], it
    assert it["reasons"][0]["gate"] == "param" and it["reasons"][0]["text"] == "未提供任何 hash", it
    it = mod.relocate_execute(["HA"], "  ")[0]
    assert it["cls"] == "blocked" and it["target"] == "" and it["hashes"] == ["HA"], it
    assert it["reasons"][0]["gate"] == "param" and it["reasons"][0]["text"] == "未提供目标位置(location 不能为空)", it

    # store 缺失: 守卫链必须仍挡(首个 or and 化 = AttributeError 崩溃面) + unavailable 回执逐字
    mod._ctx.store = None
    it = mod.relocate_execute(["HA"], "R:/dst")[0]
    assert it["cls"] == "blocked" and it["target"] == "R:/dst", it
    assert it["reasons"][0]["gate"] == "unavailable", it
    assert it["reasons"][0]["text"] == "模块上下文或 qB 客户端不可用", it["reasons"][0]


def test_build_links_faces(tmp_path, monkeypatch):
    """建链面: 目录别名首建(bl_32)/分块断点(bl_93 + bl_50~53)/attempts 累计(bl_114)"""
    dir_calls = []
    monkeypatch.setattr(afs, "create_dir_alias", lambda link, target, kind: dir_calls.append((link, target, kind)))
    mod = _bare_mod()
    job = _job("j1", phase=ru.PHASE_MOVED, plan={"form": ru.FORM_DIR_ALIAS, "link_kind": "junction", "files": []})
    rt = {"links": [], "link_pos": 0}
    assert mod._build_links(job, rt) is True, "目录别名首建: 链接不存在是常态, 不得当异常回滚"
    assert dir_calls == [(job.src, job.dst, "junction")], dir_calls
    assert rt["links"] == [job.src], rt

    # 逐文件分块: >200 首批必须 False 落账断点; 续建从 link_pos 起
    file_calls = []
    monkeypatch.setattr(afs, "create_file_alias", lambda link, target, kind: file_calls.append(link))
    src = str(tmp_path / "src")
    dst = str(tmp_path / "dst")
    os.makedirs(src, exist_ok=True)
    os.makedirs(dst, exist_ok=True)
    files = [["f%03d.mkv" % i, 10] for i in range(250)]
    job2 = _job(
        "j2",
        phase=ru.PHASE_MOVED,
        src=src,
        dst=dst,
        plan={
            "form": ru.FORM_FILE_LINKS,
            "link_kind": "hardlink",
            "files": files
        }
    )
    rt2 = {"links": [], "link_pos": 0}
    assert mod._build_links(job2, rt2) is False, "首批 200 条即转 penetrate = 分块迁移误杀"
    assert len(file_calls) == 200 and rt2["link_pos"] == 200, (len(file_calls), rt2)
    assert mod._build_links(job2, rt2) is True
    assert len(file_calls) == 250 and rt2["link_pos"] == 250, (len(file_calls), rt2)

    # 建链失败: attempts 在非零基础上累计(归零化 = 重建配额永不耗尽)
    def _boom(link, target, kind):
        raise OSError("权限不足")

    monkeypatch.setattr(afs, "create_file_alias", _boom)
    job3 = _job(
        "j3",
        phase=ru.PHASE_MOVED,
        src=src,
        dst=dst,
        attempts=2,
        plan={
            "form": ru.FORM_FILE_LINKS,
            "link_kind": "hardlink",
            "files": [["a.mkv", 10]]
        }
    )
    assert mod._build_links(job3, {"links": [], "link_pos": 0}) is False
    saved = mod._jobs["j3"]
    assert saved.attempts == 3 and saved.reason == "alias_partial", (saved.attempts, saved.reason)


def _make_dir_alias_or_skip(link, target):
    """真建一条目录别名(Windows junction 免特权 / POSIX 目录 symlink); 建不出则 skip

    环境能力缺失不是代码缺陷(同 test_alias_fs 的准入判据): 只 catch 异常不够, 必须
    复核 alias_kind_of(重定向层可能"假成功", file-conventions.md)。
    """
    kind = afs.KIND_JUNCTION if infra_utils.is_windows() else afs.KIND_SYMLINK
    try:
        afs.create_dir_alias(str(link), str(target), kind)
    except (OSError, NotImplementedError) as e:
        pytest.skip(f"本环境建不出目录别名({kind}): {e}")
    if afs.alias_kind_of(str(link)) is None:
        pytest.skip("目录别名建成但识别不出(宿主重定向层假成功)")
    return kind


def test_build_links_orphan_rebuild_idempotent_file_links(tmp_path, monkeypatch):
    """崩溃窗口孤儿续建(issue 26-11-08-1608): 盘上孤儿链接(已指向目标, 账上无)幂等跳过
    不再 FileExistsError, 账推进到完成; 同 job 再跑一遍(ACT_REBUILD 重复执行)零副作用(黄金法则 1)"""
    mod = _bare_mod(data_dir=str(tmp_path / "data"))
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    rels = ["Show/e%02d.mkv" % i for i in range(4)]
    for rel in rels:
        p = dst / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 64)
    # 崩溃窗口孤儿: e00 建成指向 dst 但账未落(alias_paths 空)
    orphan = src / "Show" / "e00.mkv"
    orphan.parent.mkdir(parents=True, exist_ok=True)
    afs.create_file_alias(str(orphan), str(dst / "Show" / "e00.mkv"), afs.KIND_HARDLINK)
    job = _job(
        phase=ru.PHASE_MOVED,
        src=str(src),
        dst=str(dst),
        plan={
            "form": ru.FORM_FILE_LINKS,
            "link_kind": "hardlink",
            "files": [[r, 64] for r in rels]
        },
    )
    created = []
    real = afs.create_file_alias

    def _rec(link, target, kind):
        created.append(link)
        return real(link, target, kind)

    monkeypatch.setattr(afs, "create_file_alias", _rec)
    rt = {"links": [], "link_pos": 0}
    assert mod._build_links(job, rt) is True
    assert created == [str(src / "Show" / f"e{i:02d}.mkv") for i in range(1, 4)], "孤儿 e00 必须跳过不重建"
    assert rt["link_pos"] == 4, rt
    assert len(mod.get_job("j1").alias_paths) == 4, mod.get_job("j1").alias_paths

    # 重复执行走生产续建入口(_stage_link 以账面进 rt, 评审 minor 守阵): 全部已指向目标
    # => 零创建零副作用, 账面无重复
    created.clear()
    saved = mod.get_job("j1")
    rt2 = {}
    mod._stage_link(saved, rt2)
    assert rt2["link_pos"] == 4 and len(rt2["links"]) == 4, rt2
    assert mod._build_links(saved, rt2) is True
    assert created == [], "重复执行不得有副作用(黄金法则 1)"
    assert len(mod.get_job("j1").alias_paths) == 4, mod.get_job("j1").alias_paths
    assert len(set(mod.get_job("j1").alias_paths)) == 4, "账面不得出现重复条目"


def test_build_links_conflict_orphan_points_elsewhere_kept(tmp_path):
    """真冲突(保守默认): 链接位被指向别处的硬链接占据 -> 仍走现有报错路径(alias_partial +
    attempts+1 + 账清空), 不静默覆盖、回滚不删别人的链接(黄金法则 2)"""
    mod = _bare_mod(data_dir=str(tmp_path / "data"))
    src, dst = tmp_path / "src", tmp_path / "dst"
    (dst / "Show").mkdir(parents=True)
    (dst / "Show" / "e00.mkv").write_bytes(b"x" * 64)
    link = src / "Show" / "e00.mkv"
    link.parent.mkdir(parents=True)
    decoy = tmp_path / "decoy.mkv"
    decoy.write_bytes(b"other data")
    os.link(str(decoy), str(link))  # 孤儿: 真硬链接但指向别处(nlink>1 => HARDLINK, 不指目标)
    job = _job(
        phase=ru.PHASE_MOVED,
        src=str(src),
        dst=str(dst),
        plan={
            "form": ru.FORM_FILE_LINKS,
            "link_kind": "hardlink",
            "files": [["Show/e00.mkv", 64]]
        },
    )
    assert mod._build_links(job, {"links": [], "link_pos": 0}) is False
    saved = mod.get_job("j1")
    assert saved.phase == ru.PHASE_ARMED and saved.reason == "alias_partial", (saved.phase, saved.reason)
    assert saved.attempts == 1 and list(saved.alias_paths) == [], (saved.attempts, saved.alias_paths)
    assert saved.last_error, "失败必须留 last_error(现有报错路径)"
    # 冲突孤儿原样保留: 还在、仍指向 decoy(不是本 job 的链接, 保守默认不删)
    assert afs.alias_kind_of(str(link)) == afs.KIND_HARDLINK
    assert afs.alias_points_to(str(link), str(decoy)), "回滚不得动指向别处的链接"
    assert not afs.alias_points_to(str(link), str(dst / "Show" / "e00.mkv"))


def test_build_links_failure_rollback_cleans_plan_manifest_orphans(tmp_path, monkeypatch):
    """回滚全量(issue 26-11-08-1608): 账上 1 条 + 盘上 2 条孤儿(在失败点之后, 账上无) ->
    失败回滚按 plan 全量清单清理, 孤儿也清掉(旧实现只删 built, 孤儿残留后每轮 ACT_REBUILD 撞车)"""
    mod = _bare_mod(data_dir=str(tmp_path / "data"))
    src, dst = tmp_path / "src", tmp_path / "dst"
    rels = ["Show/e%02d.mkv" % i for i in range(5)]
    for rel in rels:
        p = dst / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 64)
    # 账面: e00 已落账; 崩溃窗口孤儿: e02/e03 已建成指向 dst 但账上无
    ledger = src / "Show" / "e00.mkv"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    afs.create_file_alias(str(ledger), str(dst / "Show" / "e00.mkv"), afs.KIND_HARDLINK)
    for i in (2, 3):
        afs.create_file_alias(
            str(src / "Show" / f"e{i:02d}.mkv"), str(dst / "Show" / f"e{i:02d}.mkv"), afs.KIND_HARDLINK
        )
    job = _job(
        phase=ru.PHASE_MOVED,
        src=str(src),
        dst=str(dst),
        alias_paths=(str(ledger), ),
        plan={
            "form": ru.FORM_FILE_LINKS,
            "link_kind": "hardlink",
            "files": [[r, 64] for r in rels]
        },
    )
    monkeypatch.setattr(afs, "create_file_alias", lambda *a, **k: (_ for _ in ()).throw(OSError("权限不足")))
    # 断点续建形态(_stage_link 断点): link_pos=1(账面 1 条), 首 chunk 的 e01 处即失败
    rt = {"links": [str(ledger)], "link_pos": 1}
    assert mod._build_links(job, rt) is False
    saved = mod.get_job("j1")
    assert saved.phase == ru.PHASE_ARMED and saved.reason == "alias_partial" and saved.attempts == 1
    # plan 全量清单清干净: 5 个链接位一个链接都不剩(账面 e00 + 孤儿 e02/e03 全清)
    for rel in rels:
        assert afs.alias_kind_of(str(src / rel)) is None, rel


def test_build_links_dir_alias_orphan_rebuild_idempotent(tmp_path, monkeypatch):
    """目录别名整条不落账的崩溃窗口(issue 26-11-08-1608): 孤儿目录别名已指向目标 ->
    续建幂等跳过(create 零调用)完成落账; 重复执行零副作用(黄金法则 1)"""
    mod = _bare_mod(data_dir=str(tmp_path / "data"))
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    dst_show = dst / "Show"
    dst_show.mkdir(parents=True)
    (dst_show / "e00.mkv").write_bytes(b"x" * 64)
    link = src / "Show"
    kind = _make_dir_alias_or_skip(link, dst_show)  # 崩溃窗口孤儿: 别名已建成, 账未落
    job = _job(
        phase=ru.PHASE_MOVED,
        src=str(src),
        dst=str(dst),
        scope=str(link),
        plan={
            "form": ru.FORM_DIR_ALIAS,
            "link_kind": kind,
            "files": []
        },
    )
    dir_calls = []
    monkeypatch.setattr(afs, "create_dir_alias", lambda *a, **k: dir_calls.append(a))
    assert mod._build_links(job, {"links": [], "link_pos": 0}) is True
    assert dir_calls == [], "孤儿目录别名已指向目标: 必须跳过不重建"
    assert mod.get_job("j1").alias_paths == (str(link), ), mod.get_job("j1").alias_paths
    # 重复执行走生产续建入口(评审 major/minor 守阵): _stage_link 以账面进 rt 后再建链,
    # 幂等跳过不得 append 重复条目 —— 最终落账后 _arm 前崩溃的重启即此形态, 盲 append
    # 会让 alias_paths 翻倍且每次重启复利
    saved = mod.get_job("j1")
    rt2 = {}
    mod._stage_link(saved, rt2)
    assert rt2["links"] == [str(link)] and rt2["link_pos"] == 1, rt2
    assert mod._build_links(saved, rt2) is True
    assert dir_calls == [], "重复执行仍零创建"
    assert mod.get_job("j1").alias_paths == (str(link), ), "重复执行账面长度恒 1(黄金法则 1)"


def test_rollback_links_cleans_dir_alias_orphan_and_spares_foreign(tmp_path):
    """目录别名回滚面(issue 26-11-08-1608): 指向目标的孤儿别名(账上无)回滚清掉;
    真冲突别名(指向别处)e2e 走现有报错路径且回滚保守不动"""
    mod = _bare_mod(data_dir=str(tmp_path / "data"))
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    # 面1: 孤儿目录别名指向本 job 目标 -> 回滚清掉
    dst_show = dst / "Show"
    dst_show.mkdir()
    (dst_show / "e00.mkv").write_bytes(b"x" * 64)
    orphan = src / "Show"
    kind = _make_dir_alias_or_skip(orphan, dst_show)
    job = _job(
        phase=ru.PHASE_MOVED,
        src=str(src),
        dst=str(dst),
        scope=str(orphan),
        plan={
            "form": ru.FORM_DIR_ALIAS,
            "link_kind": kind,
            "files": []
        },
    )
    assert mod._rollback_links(job, []) == 1
    assert afs.alias_kind_of(str(orphan)) is None, "指向目标的孤儿别名必须清掉"
    # 面2: 真冲突别名指向别处 -> 回滚保守不动
    decoy = dst / "Other"
    decoy.mkdir()
    (decoy / "f.mkv").write_bytes(b"x" * 8)
    foreign = src / "Show"
    kind2 = _make_dir_alias_or_skip(foreign, decoy)
    assert mod._rollback_links(job, []) == 0
    assert afs.alias_kind_of(str(foreign)) is not None and afs.alias_points_to(str(foreign), str(decoy))
    # 面3: e2e —— 真冲突别名让 _build_links 走现有报错路径(幂等探测不误跳过), 回滚后别名仍在
    job2 = _job(
        "j2",
        phase=ru.PHASE_MOVED,
        src=str(src),
        dst=str(dst),
        scope=str(foreign),
        plan={
            "form": ru.FORM_DIR_ALIAS,
            "link_kind": kind2,
            "files": []
        },
    )
    assert mod._build_links(job2, {"links": [], "link_pos": 0}) is False
    saved = mod.get_job("j2")
    assert saved.phase == ru.PHASE_ARMED and saved.reason == "alias_partial" and saved.attempts == 1
    assert afs.alias_kind_of(str(foreign)) is not None, "真冲突别名不删(保守默认)"


def test_scope_rel_faces():
    """内容根相对段: 反斜杠归一(sc_8/9/18/19)/平铺(sc_29)/尾斜杠(sc_2/10/12/20)/段首不误剥(sc_25)"""
    mod = RelocateModule()
    assert mod._scope_rel(_job(src="R:/auto/src", scope="R:/auto/src/Show")) == "Show"
    assert mod._scope_rel(_job(src="R:\\auto\\src", scope="R:\\auto\\src\\Show")) == "Show"
    assert mod._scope_rel(_job(src="R:/s", scope="R:/s")) == ""
    assert mod._scope_rel(_job(src="R:/s/", scope="R:/s/sub")) == "sub"
    assert mod._scope_rel(_job(src="R:/s", scope="R:/s/xDir")) == "xDir"
    assert mod._scope_rel(_job(src="R:/s", scope="R:/s/sub/")) == "sub"  # 尾斜杠: rstrip(None) 只剥空白(sc_12)
    assert mod._scope_rel(_job(src="R:/s", scope="R:/s/ShowX")) == "ShowX"  # X 结尾不得被字符集误剥(sc_20)
    assert mod._scope_rel(_job(src="R:/s/ShowX", scope="R:/s/ShowX/sub")) == "sub"  # sc_10
    assert mod._scope_rel(_job(src="R:/s", scope="R:/s/Xdir")) == "Xdir"  # 段首 X 不误剥(sc_25)


def test_buckets_group_key_faces(tmp_path, monkeypatch):
    """组键两分量: 文件表(bk_3/4/6/30)与物理位置(bk_33/45/47) + gone 回执(bk_23~25)"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="pausedUP")
    mod = mgr.host.get("relocate")

    # 文件表分量: 同 save_path 不同文件表 -> 不同组(client 丢失 = 全塌成一组;
    # rec.files 必须对 None client 真抛 —— FakeTorrent 惰性缓存会让 client=None 变异不可区分, bk_3/4/6/30)
    recs1 = {}
    for h, rel in (("HA", "ShowA/a.mkv"), ("HC", "ShowB/b.mkv")):
        recs1[h] = types.SimpleNamespace(
            hash=h,
            save_path=src,
            log_repr=h,
            files=lambda c, _r=rel: [_fake_file(_r, 64)]
            if c is not None else (_ for _ in ()).throw(RuntimeError("no client"))
        )
    store1 = types.SimpleNamespace(get=lambda h: recs1.get(h), groups={}, by_hash=recs1)
    mod1 = _bare_mod(store=store1, api=types.SimpleNamespace(client=object()))
    gone, groups = mod1._buckets(["HA", "HC"])
    assert not gone and len(groups) == 2, (gone, groups)

    # 物理分量: 已迁 mover(save_path=dst)与仍在源的同组并成一组(登记表解析)
    job = ru.RelocateJob(
        job_id="jr-t",
        hashes=("HA", ),
        mover="HA",
        src=src,
        dst=dst,
        scope=content,
        alias_kind="dir",
        plan={"form": ru.FORM_DIR_ALIAS}
    )
    mod.register_job(job)
    mgr.store.by_hash["HA"].save_path = dst
    gone, groups = mod._buckets(["HA", "HB"])
    assert len(groups) == 1 and {r.hash for r in groups[0]} == {"HA", "HB"}, groups

    gone, _g = mod._buckets(["NOPE"])
    assert gone and gone[0]["cls"] == "blocked" and gone[0]["reasons"][0]["gate"] == "gone", gone
    assert gone[0]["reasons"][0]["text"] == "种子已不在客户端", gone[0]


def test_summ_counts_contract():
    """汇总计数逐值契约(su_4/7/10/11/20/33/34 + 键名/缺省族)"""
    assert RelocateModule._summ([{"cls": "ok"}, {"cls": "ok"}, {"cls": "confirm"}, {"cls": "blocked"}, {}]) == \
        "ok 2 / confirm 1 / blocked 2"
    assert RelocateModule._summ([{"cls": "ok"}]) == "ok 1 / confirm 0 / blocked 0"
    assert RelocateModule._summ([{}]) == "ok 0 / confirm 0 / blocked 1"


def test_dst_size_sums_all_files(monkeypatch):
    """采样: 多文件求和(ds_12) + 单件异常只跳过不断后续(ds_20)"""
    mod = _bare_mod()
    job = _job(plan={"files": [["a.mkv", 10], ["b.mkv", 20]]})
    _fake_fs(monkeypatch, exists=True, sizes={"a.mkv": 10, "b.mkv": 20})
    assert mod._dst_size(job) == 30, mod._dst_size(job)
    _fake_fs(monkeypatch, exists=True, sizes={"a.mkv": 10, "b.mkv": 20}, boom_sizes=("a.mkv", ))
    assert mod._dst_size(job) == 20, "采样异常只跳过当件"


def test_native_syscall_faces(monkeypatch):
    """_native 空格名(nt_2)/syscall 容器映射(sl_1/2/3)/文件表失败告警(flm_3)"""
    assert _mod_native("R:/src", "Show/a b/c.mkv") == os.path.join("R:/src", "Show", "a b", "c.mkv")

    class _FA:
        def map_to_container(self, path):
            return "/mnt/qb" + path if "R:/x" in path else None

    monkeypatch.setattr(fa_mod, "get_file_access", lambda: _FA())
    mod = RelocateModule()
    mod._ctx = types.SimpleNamespace(config=types.SimpleNamespace(data_dir=""))
    assert mod._syscall("R:/x/a.mkv") == "/mnt/qbR:/x/a.mkv", mod._syscall("R:/x/a.mkv")

    with capture_logs("auto_qb.core.modules.relocate_mod") as cap:
        assert RelocateModule._file_map(types.SimpleNamespace(files=None, log_repr="HZ"), object()) == {}
    assert any("读取文件列表失败" in m for m in cap.messages), cap.messages


def test_file_map_stub_missing_log_repr_still_conservative():
    """issue 26-11-14-0401: 替身缺 log_repr 属性时 except 支自身不再漏 AttributeError, 兜底仍保守回 {}"""
    stub = types.SimpleNamespace(files=None)  # files 调用即 TypeError 进 except; 无 log_repr 属性
    with capture_logs("auto_qb.core.modules.relocate_mod") as cap:
        assert RelocateModule._file_map(stub, object()) == {}
    assert any("读取文件列表失败" in m for m in cap.messages), cap.messages


# ---------- P4 F 运行时兜底(计划 26-11-04-0055 §04 P4 / §06 D4) ----------


def _stub_dir_content(client, holder, calls):
    """app_get_directory_content 替身: 回 holder[0] 预制条目并记录 (directory_path, with_metadata)"""
    def _list(directory_path=None, with_metadata=None, **kw):
        calls.append((directory_path, with_metadata))
        return list(holder[0])

    client.app_get_directory_content = _list


def _entries_from(dirpath, size_delta=0):
    """本机目录 -> qB 列目录条目形状(name/size/last_modification_date/type; 元数据取真实 stat)"""
    out = []
    for e in os.scandir(str(dirpath)):
        if e.is_dir():
            continue
        st = e.stat()
        out.append(
            {
                "name": e.name,
                "size": int(st.st_size) + size_delta,
                "last_modification_date": int(st.st_mtime),
                "type": "File",
            }
        )
    return out


def test_exec_qb_side_check_passes_and_arms(tmp_path, monkeypatch):
    """qB 侧自检通过: 元数据一致 -> 照常武装; 列目录入参钉住(qB 视角内容根 + with_metadata="true")"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, file_count=2, state="uploading")
    mod = mgr.host.get("relocate")
    spawned = []
    _spy_spawn(mod, spawned)
    holder = [[]]  # 预检期条目为空: D 不可判定 -> B′ 元数据 size 相等 -> proved(既有降级链)
    calls = []
    _stub_dir_content(client, holder, calls)
    job_id = mod.relocate_execute(["HA"], dst)[0]["job_id"]
    _simulate_moved(mgr, dst, files, content)
    calls.clear()
    holder[0] = _entries_from(os.path.join(dst, "Show"))  # qB 经链接读到 dst 数据的形态
    _run_ticks(mod, 6)
    job = mod.get_job(job_id)
    assert job.phase == ru.PHASE_ARMED, (job.phase, job.reason, job.last_error)
    assert any(
        os.path.normpath(str(p)) == os.path.normpath(content) and w == "true" for p, w in calls
    ), f"推进期应以 qB 视角内容根 + with_metadata='true' 列目录: {calls}"


def test_exec_qb_side_check_all_mismatch_fails(tmp_path, monkeypatch):
    """qB 侧全不一致 -> failed(qb_side_check_failed): 链接现场保留(账面+磁盘), 不搬回"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, file_count=2, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    holder = [[]]
    _stub_dir_content(client, holder, [])
    job_id = mod.relocate_execute(["HA"], dst)[0]["job_id"]
    _simulate_moved(mgr, dst, files, content)
    holder[0] = _entries_from(os.path.join(dst, "Show"), size_delta=1)  # qB 未跟随链接的形态
    _run_ticks(mod, 6)
    job = mod.get_job(job_id)
    assert (job.phase, job.reason) == (ru.PHASE_FAILED, "qb_side_check_failed"), (job.phase, job.reason)
    assert "链接可能未被 qB 跟随" in job.last_error, job.last_error
    assert len(job.alias_paths) == 2, "失败不得清链接账(保留现场)"
    for p in job.alias_paths:
        assert os.path.exists(p), f"链接现场必须真实保留: {p}"
    assert len([c for c in client.calls if c[0] == "set_location"]) == 1, "失败不得搬回(重发 setLocation)"


def test_exec_qb_side_check_unavailable_skips(tmp_path, monkeypatch):
    """端点 404 -> 跳过 qB 侧部分(行为与改造前一致): 不 fail 照常武装, rt 记一笔供排查"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, file_count=2, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])

    def _boom(directory_path=None, with_metadata=None, **kw):
        raise NotFound404Error

    client.app_get_directory_content = _boom
    job_id = mod.relocate_execute(["HA"], dst)[0]["job_id"]
    _simulate_moved(mgr, dst, files, content)
    _run_ticks(mod, 6)
    job = mod.get_job(job_id)
    assert job.phase == ru.PHASE_ARMED, (job.phase, job.reason, job.last_error)
    assert "skipped" in str(mod._rt.get(job_id, {}).get("qb_side_check", "")), mod._rt.get(job_id)


def test_exec_local_penetration_failure_precedes_qb_check(tmp_path, monkeypatch):
    """本机穿透先失败 -> 仍走原 fail(alias_unreadable), qB 侧零调用(优先级: 本机先判)"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, file_count=2, state="uploading")
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    holder = [[]]
    calls = []
    _stub_dir_content(client, holder, calls)
    job_id = mod.relocate_execute(["HA"], dst)[0]["job_id"]
    _simulate_moved(mgr, dst, files, content)
    calls.clear()
    monkeypatch.setattr(mod, "_penetration_ok", lambda job: False)  # 本机穿透失败
    _run_ticks(mod, 6)
    job = mod.get_job(job_id)
    assert (job.phase, job.reason) == (ru.PHASE_FAILED, "alias_unreadable"), (job.phase, job.reason)
    assert calls == [], f"本机穿透失败时不得再发 qB 侧自检: {calls}"


def test_exec_single_member_no_qb_side_call(tmp_path, monkeypatch):
    """单成员组 direct: 不经 penetrate 分支 —— 推进期零 qB 侧列目录调用, 照常 done"""
    pin_disk_usage(monkeypatch)
    mgr, client, src, dst, content, files = relocate_env(tmp_path, state="uploading")
    store = mgr.store
    key = store.member_to_key["HB"]
    store.groups[key].remove("HB")
    store.group_sizes[key].pop("HB", None)
    store.member_to_key.pop("HB", None)
    store.by_hash.pop("HB", None)
    mod = mgr.host.get("relocate")
    _spy_spawn(mod, [])
    calls = []
    _stub_dir_content(client, [[]], calls)
    items = mod.relocate_execute(["HA"], dst)
    assert items[0]["form"] == "direct", items
    calls.clear()  # 预检面的 path_evidence 不在本断言范围; 这里钉的是推进期零自检
    _simulate_moved(mgr, dst, files, content)
    _run_ticks(mod, 6)
    job = _only_job(mod)
    assert job["phase"] == ru.PHASE_DONE, job
    assert calls == [], f"单成员组不得做 qB 侧自检: {calls}"


# ---------- 覆盖率第三轮 T2b 补测(26-11-05): 组成员与登记表脱节 ----------


def test_buckets_group_members_missing_from_by_hash_dropped():
    """(T2b)组 key 有桶但成员全不在 store.by_hash(登记表与快照脱节) -> records 空,
    该组跳过不进预检(151->146); 登记齐全的对照形态照常产出组"""
    recs = {
        "HA":
            types.SimpleNamespace(
                hash="HA",
                save_path="R:/src",
                log_repr="HA",
                files=lambda c: [_fake_file("Show/a.mkv", 64)],
            )
    }
    store_gap = types.SimpleNamespace(get=lambda h: recs.get(h), groups={}, by_hash={})
    mod1 = _bare_mod(store=store_gap, api=types.SimpleNamespace(client=object()))
    gone, groups = mod1._buckets(["HA"])
    assert gone == [] and groups == [], (gone, groups)

    store_ok = types.SimpleNamespace(get=lambda h: recs.get(h), groups={}, by_hash=recs)
    mod2 = _bare_mod(store=store_ok, api=types.SimpleNamespace(client=object()))
    gone2, groups2 = mod2._buckets(["HA"])
    assert gone2 == [] and len(groups2) == 1 and groups2[0][0].hash == "HA", (gone2, groups2)


# ---------- 覆盖率补测(2026-11-17, 改指重试/建链去重/回滚防御/arm spec 去重): 行为有意义面 ----------


def test_step_moved_handover_redirect_failure_holds_stage(tmp_path, monkeypatch):
    """改指失败留在 handover 下一拍重试(D20): retarget 抛错 -> 不落链不判失败,
    stage 保持 handover(284->286 面)"""
    mod = _bare_mod(data_dir=str(tmp_path / "data"))
    entry = {
        "job_id": "K",
        "src": "R:/src",
        "scope": "R:/src",
        "alias_kind": "file",
        "alias_paths": ["R:/src/a.bin"],
        "link_kind": "",
    }
    job = _job("J", phase=ru.PHASE_MOVED, src="R:/dstB", dst="R:/dstC", plan={"inherited": [entry]})

    def _boom(link, target, kind=None):
        raise OSError("占用")

    monkeypatch.setattr(afs, "retarget_alias", _boom)
    rt = {"stage": "handover"}
    mod._step_moved(job, rt)
    assert rt.get("stage") == "handover", "改指失败: 留在 handover 下一拍重试"
    assert "link_pos" not in rt, "不落链(不进 link stage)"


def test_build_links_dir_alias_already_ledgered_no_duplicate(tmp_path, monkeypatch):
    """目录支 append 去重: 账面已含该链接位(重启续建形态) -> 建成后不重复 append(362 面)"""
    dir_calls = []
    monkeypatch.setattr(afs, "create_dir_alias", lambda link, target, kind: dir_calls.append(link))
    mod = _bare_mod()
    job = _job("j1", phase=ru.PHASE_MOVED, plan={"form": ru.FORM_DIR_ALIAS, "link_kind": "junction", "files": []})
    rt = {"links": [job.src], "link_pos": 0}  # 账面已含(断点续建形态)
    assert mod._build_links(job, rt) is True
    assert dir_calls == [job.src], "链接位缺盘仍真建(孤儿续建)"
    assert rt["links"] == [job.src], "账面去重: 不翻倍"


def test_rollback_links_defense_faces(tmp_path, monkeypatch):
    """回滚防御面: plan 清单重复条目去重(不重复删)/ 单条删除失败告警继续(不炸)/
    built 账外条目(崩溃窗孤儿)照清 + 账外条目删除失败也告警继续"""
    mod = _bare_mod(data_dir=str(tmp_path / "data"))
    src, dst = tmp_path / "src", tmp_path / "dst"
    for rel in ("Show/a.mkv", "Show/b.mkv"):
        p = dst / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 64)
        lp = src / rel
        lp.parent.mkdir(parents=True, exist_ok=True)
        afs.create_file_alias(str(lp), str(p), afs.KIND_HARDLINK)
    job = _job(
        "j1",
        phase=ru.PHASE_MOVED,
        src=str(src),
        dst=str(dst),
        plan={
            "form": ru.FORM_FILE_LINKS,
            "link_kind": "hardlink",
            "files": [["Show/a.mkv", 64], ["Show/a.mkv", 64], ["Show/b.mkv", 64]]  # a 重复
        },
    )
    # 形态一: 重复条目去重, 各删一次
    removed = mod._rollback_links(job, ())
    assert removed == 2, f"重复条目去重: {removed}"
    # 形态二: 重建链接位 + 盘上孤儿(账外); plan 清单内的 b.mkv 删除失败 -> 告警继续不炸
    for rel in ("Show/a.mkv", "Show/b.mkv"):
        afs.create_file_alias(str(src / rel), str(dst / rel), afs.KIND_HARDLINK)
    orphan = src / "Show" / "c.mkv"
    (dst / "Show" / "c.mkv").parent.mkdir(parents=True, exist_ok=True)
    (dst / "Show" / "c.mkv").write_bytes(b"x" * 64)
    orphan.parent.mkdir(parents=True, exist_ok=True)
    afs.create_file_alias(str(orphan), str(dst / "Show" / "c.mkv"), afs.KIND_HARDLINK)
    real_remove = afs.remove_alias

    def _flaky(link, *a, **k):
        if link.endswith("b.mkv"):
            raise OSError("权限")
        return real_remove(link, *a, **k)

    monkeypatch.setattr(afs, "remove_alias", _flaky)
    with capture_logs() as cap:
        removed2 = mod._rollback_links(job, (str(orphan), ))
    assert removed2 == 2, f"失败单条不计, 其余照删: {removed2}"
    assert any("回滚删链接失败" in x.getMessage() for x in cap.records), "单条失败告警继续"
    # 形态三: built 账外孤儿(不失败)照清(442-447 面)
    monkeypatch.setattr(afs, "remove_alias", real_remove)
    if os.path.exists(str(orphan)):
        os.remove(str(orphan))  # 残链撤走后重建
    afs.create_file_alias(str(orphan), str(dst / "Show" / "c.mkv"), afs.KIND_HARDLINK)
    # 形态二失败的 b.mkv 残余仍在(下一次对账面), 本拍 = b.mkv + 账外孤儿 c.mkv 两条
    assert mod._rollback_links(job, (str(orphan), )) == 2, "残余 + 账外孤儿一并清"


def test_write_arm_spec_extra_srcs_dedup_faces(tmp_path):
    """arm spec extra_srcs 去重: 空 src 条目与 src 恰等 job.src 的条目跳过, 仅新根并入;
    全部重合 -> 不落 extra_srcs 键"""
    data_dir = str(tmp_path / "data")
    mod = _bare_mod(data_dir=data_dir)
    job = _job(
        "j1",
        phase=ru.PHASE_MOVING,
        src="R:/src",
        dst="R:/dst",
        plan={
            "form":
                ru.FORM_DIR_ALIAS,
            "link_kind":
                "junction",
            "files": [],
            "inherited":
                [
                    {
                        "job_id": "k0",
                        "src": "",
                        "scope": "",
                        "alias_kind": "dir",
                        "alias_paths": []
                    },
                    {
                        "job_id": "k1",
                        "src": "R:/src",
                        "scope": "R:/src",
                        "alias_kind": "dir",
                        "alias_paths": []
                    },
                    {
                        "job_id": "k2",
                        "src": "R:/other",
                        "scope": "R:/other",
                        "alias_kind": "dir",
                        "alias_paths": []
                    },
                ],
        },
    )
    assert mod._write_arm_spec(job) is True
    spec = relocate_journal.read_spec(data_dir, "j1")
    assert spec["extra_srcs"] == ["R:/other"], "空/自根条目跳过, 新根并入"
    # 对照: 全部条目 src 与 job.src 重合 -> 无 extra_srcs 键
    job2 = _job(
        "j2",
        phase=ru.PHASE_MOVING,
        src="R:/src",
        dst="R:/dst",
        plan={
            "form": ru.FORM_DIR_ALIAS,
            "link_kind": "junction",
            "files": [],
            "inherited": [{
                "job_id": "k3",
                "src": "R:/src",
                "scope": "R:/src",
                "alias_kind": "dir",
                "alias_paths": []
            }],
        },
    )
    assert mod._write_arm_spec(job2) is True
    spec2 = relocate_journal.read_spec(data_dir, "j2")
    assert "extra_srcs" not in spec2, "无新根不落键"


def test_rollback_links_built_outside_plan_failure_warns(tmp_path, monkeypatch):
    """账面兜底弧: built 里不在 plan 清单上的孤儿链接位探测抛异常 -> 单条告警继续,
    不把整个回滚炸掉(残余交下一次对账/重建)"""
    mod = _bare_mod(data_dir=str(tmp_path / "data"))
    job = _job(
        "j1",
        phase=ru.PHASE_MOVED,
        src="R:/src",
        dst="R:/dst",
        plan={
            "form": ru.FORM_FILE_LINKS,
            "files": [["Show/a.mkv", 64]]
        },
    )
    orphan = "R:/src/Show/z.mkv"

    def _boom(p):
        if str(p) == orphan:
            raise OSError("权限")
        return None

    monkeypatch.setattr(afs, "alias_kind_of", _boom)
    with capture_logs("auto_qb.core.modules.relocate_mod") as cap:
        assert mod._rollback_links(job, (orphan, )) == 0
    assert any("回滚删链接失败" in m and orphan in m for m in cap.messages), cap.messages
    # 对照: 账外条目已不是别名 -> 跳过并回到循环, 零删零告警
    monkeypatch.setattr(afs, "alias_kind_of", lambda p: None)
    with capture_logs("auto_qb.core.modules.relocate_mod") as cap2:
        assert mod._rollback_links(job, (orphan, )) == 0
    assert not [m for m in cap2.messages if "回滚删链接失败" in m], cap2.messages
