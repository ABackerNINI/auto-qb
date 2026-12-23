"""test_memory_bank_task_state 测试计划: P1 工位状态机 (计划 26-12-01-2202 §01/§03/§04)。

守什么: task YAML 是唯一机器事实源 —— kb.step 原子写 step/events/checksum 并自动级联
plan/issue; kb.state --check 只读抓手改与级联漂移; 终态按词表域分口径 (task 只显式 Dropped,
plan/issue 保留 Superseded/Dropped)。全部进程内 import + 临时 memory-bank 夹具, 不起子进程
(项目测试纪律); 时间戳一律由实现侧 timekit 派生并冻结同一时刻, 断言不写死日期。

## 测试计划

- test_step_first_transition_cascades_to_in_progress: 首步离开 open → task/plan/issue 同翻 In Progress,
  events[] 形状与 checksum 自洽, issue 徽标/日志行同步, --check 绿
- test_step_all_done_automatic_done_with_evidence: 全 step done + 证据 → 三处自动 Done (无显式 close)
- test_step_blocked_and_hold_prevent_done: blocked 步骤与非空 hold 各挡一次自动 Done, 解除后自动 Done
- test_issue_task_without_plan_stays_open_until_first_step: issue 出生带 verify 占位 task 且保持 Open,
  首步后不再 Open (单占位步直接 Done), 无计划也走得通
- test_kb_status_task_yaml_dropped_allowed_and_others_rejected: task YAML 只许 kb.status 落 Dropped
  (写 bookkeeping 事件), Done/Open/In Progress/Superseded 全 rc=1 且零写入; Dropped 后 kb.step 拒绝
- test_kb_status_plan_issue_superseded_allowed: plan/issue HTML 五词表终态入口照旧 (meta/badge/日志),
  显式终态不参与级联对账, --check 绿
- test_kb_state_check_detects_hand_edit_and_malformed_state: 手改 step 不改 checksum 判红, 还原复绿;
  配平 checksum 的非法 step 词表也判红 (红绿双验)
- test_kb_state_check_detects_bad_events_and_missing_evidence: 坏事件字段 / 缺 done 证据 /
  status 与级联不一致三种漂移逐条判红
- test_bad_evidence_reason_state_and_transitions_rejected: 缺证据/缺理由/词表外状态/未知 topic 或
  步骤/非法迁移 done→open 全 rc=1, 无 traceback 且不落半文件
- test_idempotency_and_fix_rejected: 同状态重复与重复 hold 幂等不写盘/不追加事件; --fix 明确 P1 未实现
- test_new_commands_are_wired_into_kb_config: kb.step/kb.state 收录进 .commands/kb (run/when/note/timeout),
  kb.state --check 挂进 kb.check
- test_tampered_checksum_refused_by_all_writers: 手改 step 不更新 checksum 时 kb.step / kb.state --hold /
  kb.status Dropped 全部 rc=1 带 checksum/tamper 诊断, 文件逐字节不变; --check 同因判红
- test_hold_on_done_task_reopens_to_in_progress_then_done: 自动 Done 后可设 hold 回 In Progress、
  清除后回 Done (级联同步); Done 仍拒 kb.step, Dropped 仍拒一切写入
- test_kb_status_rejects_task_yaml_outside_mb_tasks: 绝对路径/.. 越界的 .yaml 在早分支被拒 rc=1,
  外部文件逐字节不变 (F1 边界)
- test_preflight_bad_issue_anchor_leaves_no_half_write: 缺徽标/缺 issue-status meta/日志节无 ul 但
  后节有 ul 三种情况均在写 task YAML 前判红, task 与 issue 逐字节不变 (F2/F5)
- test_linked_html_drift_detected_by_check: 手改关联 plan/issue 的 status meta (task checksum 不动)
  被 --check 的级联漂移分支判红, 还原复绿 (F4)
- test_event_problems_branches_all_red_and_restore_green: 配平 checksum 的未知 command/幽灵 step/
  坏 from-to/带 step 的 bookkeeping/坏时间五支各自 distinct 判红, 还原复绿 (F6)
- test_cli_edge_cases_hold_check_and_unblock: 无 topic --hold / 空理由 / --check <topic> 单专题 /
  blocked→open 解除四件轻量边界 (F7)
- test_linked_ref_out_of_bound_rejected_without_writes: plan/issues ref 指向 mb 外(绝对/..)HTML 时
  预检与 --check 均判越界 rc=1, task 与外部 HTML 逐字节不变 (F8)
- test_missing_associated_doc_rejected_without_writes: 关联 issue 被删或 ref 指向不存在路径时,
  kb.step 与 --check 同报「关联文档缺失」rc=1, 其余文件逐字节不变 (F9)
- test_cascade_skips_explicit_terminal_and_already_equal: plan/issue 显式 Superseded 或已等于目标时
  kb.step 仍更新 task, 但那些 HTML 逐字节不变 (F6)
- test_require_wrap_gate_flag_red_until_wrap: P4 闸门面 —— Done 任务缺 kb.wrap 时常规 --check 仍绿,
  --require-wrap 真红并指路 kb.wrap; 补记账后红绿双验复绿
- test_task_address_missing_path_falls_back_and_archive_wins: 允许根内不存在的路径形态地址按未命中
  续试, kb.wrap --archive 兜底命中并记账; 越界缺失路径仍 error
- test_task_address_kind_task_rejected_with_corrected_message: kind=task 当场 rc=error 且纠错文案
  只列 key/issue/plan, 不再把无实现的类型声称为合法
- test_task_address_ambiguity_still_fatal_with_candidates: 两份 task 同 key 仍 rc=1 且列全部候选,
  路径未命中降级不放松歧义零写入
- test_step_rejects_multiple_address_flags_without_writes: kb.step 同传 --key/--issue 由 argparse
  互斥当场 rc=2 带提示, task YAML 逐字节不变 (F3)
- test_state_hold_rejects_multiple_address_flags_without_writes: kb.state --hold 同传 --key/--issue
  同样互斥 rc=2 带提示, task YAML 逐字节不变 (F3)
- test_step_explicit_key_flag_hits_bound_task: --key 显式按 key 命中唯一 task, 步骤/事件写对任务
- test_step_task_yaml_path_address_hits_bound_task: task YAML 路径作位置参数命中自身, 步骤/事件可验证
- test_step_issue_slug_and_html_path_address_hits: issue slug 与 issues/*.html 路径两形态各自命中绑定 task
- test_step_plan_topic_and_html_path_address_hits: 异 key 下 plan topic/plan/reports 路径分别经 plan/path 层命中 (F1/F6)
- test_step_legacy_topic_alias_unique_hit_still_works: 异 key 且断 plan 链后裸 TOPIC 走 topic 层, 独立别名仍唯一命中 (F2)
- test_step_topic_alias_ambiguity_lists_all_candidates_zero_writes: 两份同 topic 别名按裸别名 rc=1, 候选列全且零写入 (F3)
- test_step_plan_ambiguity_lists_all_candidates_zero_writes: 两份 task 指向同一 plan, topic/路径均 rc=1 且零写入 (F4)
- test_state_explicit_flags_check_and_hold_target_only: --key/--issue(slug/路径)/--plan 的 --check 与 hold/clear 只落目标 (F5)
- test_step_live_task_outranks_dropped_placeholder_by_slug: live 压过 Dropped; 仅 Dropped 回退、跨 tier live 胜出 (F7)
- test_step_slug_ambiguity_lists_all_candidates_zero_writes: 两份 task 认领同一 issue 按 slug rc=1, 候选列全且零写入
- test_wrap_key_issue_plan_addresses_all_bookkeep: kb.wrap 三形态先按 kind 命中目标再记账, 诱饵零写入 (F8)
- test_multi_issue_requires_plan_or_adoption_gate: 多 issue 无 plan 且无 adoption 判红, 退休/改派事件不算认领, 两种正向 adoption 与恢复 plan 各复绿
- test_dropped_task_skips_multi_issue_and_backref_gates: Dropped task 即使留着 plan + 多列 issue 且 issue 未回指, --check 与单专题同绿 (闸门 1/2)
- test_dropped_task_skips_plan_issue_subset_gate: 闸门 3 非 Dropped 因 plan 多列未绑定 issue 判红, Dropped 后全量/单专题复绿
- test_dropped_task_skips_reverse_backref_gate: 反向断链非 Dropped 判红, Dropped 后 --check 与 --check <topic> 同绿
- test_bound_issue_must_backref_task_in_check_one: task.issues[] 的 issue 抹掉 task 回指后 --check 与 --check <topic> 同红, 还原复绿
- test_issue_backref_problems_catches_cross_file_gate: issue 单方面认领 task 时跨文件反向闸门判红 (单专题也报), 断开认领复绿
- test_plan_issue_refs_subset_gate: plan 列了未进 issues[] 的 issue 判红(回指与否同红), 补回 issues[] 复绿
- test_plan_issue_refs_subset_gate_ignores_backref: 闸门 3 红绿双验 —— 已绑定即放行(不看回指), 未绑定即使未回指也判红且指路 --issues
- test_step_zero_value_hidden_by_default_show_zero_restores: 命令成功静默 —— kb.step 默认隐藏零值行但保留 NEXT:, --show-zero 恢复明细
- test_flip_status_zero_hidden_conditions_and_show_zero: kb.status 全零值行默认隐藏、【条件】照旧; 非 0 条件计数仍打印; --show-zero 恢复
- test_bump_doc_zero_hidden_optional_and_show_zero: kb.bump 两条零值行(含【判断】无)默认隐藏, 【可选】照旧; --show-zero 恢复
- test_step_define_registers_step_and_cascades_done: --define 一次登记即 done → task 自动 Done + plan 级联 Done,
  事件形态 from=open → to=done 过 --check; 无旗标未知步 rc=1 且逐字节不变 (计划 26-12-12-0713)
- test_step_define_validation_red_faces: --define 的 done 缺 evidence / blocked 缺 reason / 词表外 state 全 rc=1 零写盘
- test_step_define_idempotent_and_existing_step_ignores_flag: 同 id 同状态重复登记幂等不写盘;
  已存在步骤带 --define 走既有迁移校验 (done 终态重开仍拒, 旗标不绕过词表)
- test_step_define_blocked_green_path_and_terminal_rejects: --define blocked 绿路径(reason 必填照旧, In Progress 级联)
  与终态拒登记(Done 后 --define 补步 rc=1, 旗标不豁免终态闸)
"""

from __future__ import annotations

import io
import re
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import yaml

from kb_test_support import (
    SKILL_SCRIPTS,
    _bump_doc,
    _flip_status,
    _new_doc,
    _p2_fixture,
    _task_state,
    _timekit,
    _wrap,
)

if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

import task_address  # noqa: E402
import task_yaml  # noqa: E402
from _common import ISSUE_FILE_RE, html_meta  # noqa: E402

TOPIC = "state-machine-smoke"
ROOT_KEY = "--root"
MB_KEY = "--mb-dir"


def _build(tmp_path: Path, monkeypatch, topic: str = TOPIC):
    """plan + issue 同 topic 的 P0 夹具, 冻结 timekit 时钟, 返回 (mb, task path, plan, issue)。"""
    tk = _timekit()
    frozen = tk.now()
    monkeypatch.setattr(tk, "now", lambda: frozen)
    new_doc = _new_doc()
    base = [ROOT_KEY, str(tmp_path), MB_KEY]
    mb = _p2_fixture(tmp_path)
    assert new_doc.main([*base, str(mb), "plan", "--title", "状态机冒烟", "--topic", topic, "--steps", "scan,verify"]) == 0
    assert new_doc.main(
        [
            *base,
            str(mb), "issue", "issue-" + topic, "--type", "bug", "--title", "冒烟问题", "--summary", "s", "--topic", topic,
            "--task-key", "state-machine-smoke"
        ]
    ) == 0
    task = task_yaml.find_for_topic(mb, topic)
    assert task is not None, "P0 必须原子建同 topic task YAML"
    plan = next((mb / "plans").glob(f"*-plan-{topic}.html"))
    issue = next((mb / "issues").glob(f"*-bug-issue-{topic}.html"))
    return mb, task, plan, issue, frozen


def _run(mod, tmp_path: Path, mb: Path, argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        # task_state 用子命令, --root/--mb-dir 定义在子解析器上, 必须跟在子命令之后
        rc = mod.main([*argv, ROOT_KEY, str(tmp_path), MB_KEY, str(mb)])
    return rc, out.getvalue(), err.getvalue()


def _run_step(tmp_path: Path, mb: Path, topic: str, step: str, state: str, *extra: str) -> tuple[int, str, str]:
    return _run(_task_state(), tmp_path, mb, ["step", topic, step, state, *extra])


def _run_state(tmp_path: Path, mb: Path, *argv: str) -> tuple[int, str, str]:
    return _run(_task_state(), tmp_path, mb, ["state", *argv])


def _run_mutex(tmp_path: Path, mb: Path, argv: list[str]) -> tuple[int, str, str]:
    """argparse 互斥冲突会 SystemExit(2); 捕获成 (rc, out, err) 以复用上面 _run 的断言风格。"""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = _task_state().main([*argv, ROOT_KEY, str(tmp_path), MB_KEY, str(mb)])
        except SystemExit as exc:
            rc = exc.code
    return rc, out.getvalue(), err.getvalue()


def _write_raw(path: Path, data: dict) -> None:
    """绕过 writer 落一份'配平 checksum 的坏数据' —— 专供 --check 的红面。"""
    payload = dict(data)
    payload["checksum"] = task_yaml.compute_checksum(data)
    path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True, default_flow_style=False, width=1000),
        encoding="utf-8",
        newline="\n",
    )


def _rekey(task: Path, key: str) -> None:
    """显式改 task key 并同步 checksum —— merge 拒改 key, 这里只造测试夹具。"""
    data = dict(task_yaml.read(task))
    data["key"] = key
    _write_raw(task, data)


def _add_issue(tmp_path: Path, mb: Path, topic: str, slug: str) -> Path:
    """给同 topic 的 task 再收编一份 issue (沿用 kb.new 的双向补链, 不手搓 meta)。"""
    task = task_yaml.find_for_topic(mb, topic)
    assert task is not None
    key = task_yaml.read(task)["key"]
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = _new_doc().main(
            [
                ROOT_KEY,
                str(tmp_path),
                MB_KEY,
                str(mb),
                "issue",
                slug,
                "--type",
                "bug",
                "--title",
                slug,
                "--summary",
                "s",
                "--topic",
                topic,
                "--task-key",
                key,
            ]
        )
    assert rc == 0, err.getvalue()
    return next((mb / "issues").glob(f"*-bug-{slug}.html"))


def test_step_first_transition_cascades_to_in_progress(tmp_path: Path, monkeypatch) -> None:
    mb, task, plan, issue, frozen = _build(tmp_path, monkeypatch)
    ts = _task_state()
    assert task_yaml.read(task)["status"] == "Open"
    assert html_meta(plan.read_text(encoding="utf-8"), "doc-status") == "Open"
    assert html_meta(issue.read_text(encoding="utf-8"), "issue-status") == "Open"

    rc, out, err = _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "扫完")
    assert rc == 0, err
    data = task_yaml.read(task)
    assert data["status"] == "In Progress"
    assert data["steps"][0]["state"] == "done" and data["steps"][0]["evidence"] == "扫完"
    assert data["steps"][0]["updated"] == frozen.strftime(_timekit().TIME_FMT)
    assert data["events"][0]["command"] == "kb.status"
    assert data["events"][-1] == {
        "time": frozen.strftime(_timekit().TIME_FMT),
        "command": "kb.step",
        "step": "scan",
        "from": "open",
        "to": "done"
    }
    assert task_yaml.verify_checksum(data)
    assert html_meta(plan.read_text(encoding="utf-8"), "doc-status") == "In Progress"
    itext = issue.read_text(encoding="utf-8")
    assert html_meta(itext, "issue-status") == "In Progress"
    assert '<span class="badge">In Progress</span>' in itext
    assert f"<li>{frozen.strftime('%Y-%m-%d')} — 状态 Open → In Progress（kb.step）</li>" in itext, \
        "机器级联的状态日志必须记真实命令 kb.step, 不能误记成 kb.status"
    assert "NEXT:" in out, "零值行默认隐藏, 但 NEXT 行动项必须可见"
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 0, err


def test_step_all_done_automatic_done_with_evidence(tmp_path: Path, monkeypatch) -> None:
    mb, task, plan, issue, _ = _build(tmp_path, monkeypatch)
    assert _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e1")[0] == 0
    rc, _, err = _run_step(tmp_path, mb, TOPIC, "verify", "done", "--evidence", "e2")
    assert rc == 0, err
    assert task_yaml.read(task)["status"] == "Done"
    assert html_meta(plan.read_text(encoding="utf-8"), "doc-status") == "Done"
    itext = issue.read_text(encoding="utf-8")
    assert html_meta(itext, "issue-status") == "Done"
    assert '<span class="badge">Done</span>' in itext
    assert len(task_yaml.read(task)["events"]) == 3
    assert _run_state(tmp_path, mb, "--check")[0] == 0


def test_step_blocked_and_hold_prevent_done(tmp_path: Path, monkeypatch) -> None:
    mb, task, plan, issue, _ = _build(tmp_path, monkeypatch)
    # blocked 挡住自动 Done
    rc, _, err = _run_step(tmp_path, mb, TOPIC, "scan", "blocked", "--reason", "等外部输入")
    assert rc == 0, err
    data = task_yaml.read(task)
    assert data["status"] == "In Progress" and data["steps"][0]["evidence"] == "等外部输入"
    assert _run_step(tmp_path, mb, TOPIC, "verify", "done", "--evidence", "v")[0] == 0
    assert task_yaml.read(task)["status"] == "In Progress", "blocked 步骤存在时不得自动 Done"
    rc, _, err = _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "补上了")
    assert rc == 0, err
    assert task_yaml.read(task)["status"] == "Done"

    # hold 挡住自动 Done (且 hold 单独不认领: 无步骤离开 open 时仍 Open)
    hold_root = tmp_path / "hold-case"
    mb2, task2, _, _, _ = _build(hold_root, monkeypatch, "hold-topic")
    assert _run_state(hold_root, mb2, "hold-topic", "--hold", "out-of-scope")[0] == 0
    assert task_yaml.read(task2)["status"] == "Open", "hold 单独不认领工作"
    for step in ("scan", "verify"):
        assert _run_step(hold_root, mb2, "hold-topic", step, "done", "--evidence", "e")[0] == 0
    assert task_yaml.read(task2)["status"] == "In Progress", "hold 非空时不得自动 Done"
    rc, _, err = _run_state(hold_root, mb2, "hold-topic", "--clear-hold")
    assert rc == 0, err
    assert task_yaml.read(task2)["status"] == "Done"


def test_issue_task_without_plan_stays_open_until_first_step(tmp_path: Path, monkeypatch) -> None:
    tk = _timekit()
    frozen = tk.now()
    monkeypatch.setattr(tk, "now", lambda: frozen)
    mb = _p2_fixture(tmp_path)
    new_doc = _new_doc()
    assert new_doc.main(
        [
            ROOT_KEY,
            str(tmp_path), MB_KEY,
            str(mb), "issue", "solo-issue", "--type", "bug", "--title", "t", "--summary", "s"
        ]
    ) == 0
    task = task_yaml.find_for_topic(mb, "solo-issue")
    issue = next((mb / "issues").glob("*-bug-solo-issue.html"))
    assert task is not None
    assert task_yaml.read(task)["status"] == "Open"
    assert html_meta(issue.read_text(encoding="utf-8"), "issue-status") == "Open"
    # 单 verify 占位步: 首步即全部完成 → 自动 Done (无计划也能走完)
    rc, _, err = _run_step(tmp_path, mb, "solo-issue", "verify", "done", "--evidence", "已验证")
    assert rc == 0, err
    assert task_yaml.read(task)["status"] == "Done"
    assert html_meta(issue.read_text(encoding="utf-8"), "issue-status") == "Done"


def test_kb_status_task_yaml_dropped_allowed_and_others_rejected(tmp_path: Path, monkeypatch) -> None:
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    flip = _flip_status()
    target = f"memory-bank/tasks/{task.name}"
    before = task.read_text(encoding="utf-8")
    for to, hint in (
        ("Open", "kb.step"),
        ("In Progress", "kb.step"),
        ("Done", "kb.step"),
        ("Superseded", "4 词表"),
        ("Closed", "不在 task 4 词表"),
    ):
        rc, _, err = _run(flip, tmp_path, mb, [target, to])
        assert rc == 1 and hint in err, f"{to} 必须 rc=1 且有指路: {err}"
        assert task.read_text(encoding="utf-8") == before, "拒绝分支不得落半文件"
    rc, out, err = _run(flip, tmp_path, mb, [target, "Dropped"])
    assert rc == 0, err
    assert "剩余人工 0 项" not in out, "零值行默认隐藏(显式 --show-zero 才恢复)"
    data = task_yaml.read(task)
    assert data["status"] == "Dropped"
    assert data["events"][-1]["command"] == "kb.status" and data["events"][-1]["to"] == "Dropped"
    assert task_yaml.verify_checksum(data)
    rc_idem, out_idem, _ = _run(flip, tmp_path, mb, [target, "Dropped"])
    assert rc_idem == 0 and "幂等" in out_idem, "同状态幂等"
    assert "剩余人工 0 项" not in out_idem, "幂等成功路径也隐藏零值行"
    assert len(task_yaml.read(task)["events"]) == len(data["events"]), "幂等不追加事件"
    rc, _, err = _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")
    assert rc == 1 and "Dropped" in err, err
    assert _run_state(tmp_path, mb, "--check")[0] == 0, "显式 Dropped 不参与级联对账"


def test_kb_status_plan_issue_superseded_allowed(tmp_path: Path, monkeypatch) -> None:
    mb, _, plan, issue, frozen = _build(tmp_path, monkeypatch)
    flip = _flip_status()
    rc, _, err = _run(flip, tmp_path, mb, [f"memory-bank/plans/{plan.name}", "Superseded"])
    assert rc == 0, err
    assert html_meta(plan.read_text(encoding="utf-8"), "doc-status") == "Superseded"
    rc, _, err = _run(flip, tmp_path, mb, [f"memory-bank/issues/{issue.name}", "Superseded"])
    assert rc == 0, err
    itext = issue.read_text(encoding="utf-8")
    assert html_meta(itext, "issue-status") == "Superseded"
    assert '<span class="badge">Superseded</span>' in itext
    assert f"<li>{frozen.strftime('%Y-%m-%d')} — 状态 Open → Superseded（kb.status）</li>" in itext
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 0, f"显式终态应被 --check 跳过, 不判级联漂移: {err}"


def test_kb_state_check_detects_hand_edit_and_malformed_state(tmp_path: Path, monkeypatch) -> None:
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    assert _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")[0] == 0
    good = task.read_text(encoding="utf-8")
    assert _run_state(tmp_path, mb, "--check")[0] == 0
    data = task_yaml.read(task)
    tampered = dict(data)
    tampered["steps"] = [{**s, "state": "done", "evidence": "手改"} if s["id"] == "verify" else s for s in data["steps"]]
    # 手改 = 只改机器字段、不动 checksum (这正是 --check 要抓的形态)
    task.write_text(
        yaml.safe_dump(tampered, sort_keys=False, allow_unicode=True, default_flow_style=False, width=1000),
        encoding="utf-8",
        newline="\n",
    )
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "checksum" in err, err
    task.write_text(good, encoding="utf-8", newline="\n")
    assert _run_state(tmp_path, mb, "--check")[0] == 0, "还原后必须复绿"
    bad_state = dict(data)
    bad_state["steps"] = [{**s, "state": "doing"} if s["id"] == "verify" else s for s in data["steps"]]
    _write_raw(task, bad_state)
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and ("schema" in err or "step state" in err), err


def test_kb_state_check_detects_bad_events_and_missing_evidence(tmp_path: Path, monkeypatch) -> None:
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    assert _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")[0] == 0
    good = task_yaml.read(task)
    bad_event = dict(good)
    bad_event["events"] = [{k: v for k, v in good["events"][0].items() if k != "from"}]
    _write_raw(task, bad_event)
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "事件字段" in err, err
    no_evidence = dict(good)
    no_evidence["steps"] = [{**s, "evidence": ""} if s["id"] == "scan" else s for s in good["steps"]]
    _write_raw(task, no_evidence)
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "缺证据" in err, err
    wrong_status = dict(good)
    wrong_status["status"] = "Open"
    _write_raw(task, wrong_status)
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "级联期望" in err, err


def test_bad_evidence_reason_state_and_transitions_rejected(tmp_path: Path, monkeypatch) -> None:
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    before = task.read_text(encoding="utf-8")
    cases = [
        (["step", TOPIC, "scan", "done"], "evidence"),
        (["step", TOPIC, "scan", "blocked"], "reason"),
        (["step", TOPIC, "scan", "doing", "--evidence", "e"], "词表"),
        (["step", "no-such-topic", "scan", "done", "--evidence", "e"], "找不到"),
        (["step", TOPIC, "no-such-step", "done", "--evidence", "e"], "无步骤"),
    ]
    for argv, hint in cases:
        rc, _, err = _run(_task_state(), tmp_path, mb, argv)
        assert rc == 1 and hint in err and "Traceback" not in err, f"{argv}: {err}"
        assert task.read_text(encoding="utf-8") == before, "拒绝分支不得落半文件"
    assert _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")[0] == 0
    rc, _, err = _run_step(tmp_path, mb, TOPIC, "scan", "open")
    assert rc == 1 and "非法迁移" in err, err
    assert len(task_yaml.read(task)["events"]) == 2


def test_idempotency_and_fix_rejected(tmp_path: Path, monkeypatch) -> None:
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    assert _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")[0] == 0
    first = task.read_text(encoding="utf-8")
    rc, out, _ = _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")
    assert rc == 0 and "幂等" in out
    assert task.read_text(encoding="utf-8") == first
    assert len(task_yaml.read(task)["events"]) == 2
    assert _run_state(tmp_path, mb, TOPIC, "--hold", "x")[0] == 0
    held = task.read_text(encoding="utf-8")
    rc, out, _ = _run_state(tmp_path, mb, TOPIC, "--hold", "x")
    assert rc == 0 and "幂等" in out and task.read_text(encoding="utf-8") == held
    rc, _, err = _run_state(tmp_path, mb, "--fix")
    assert rc == 1 and "未实现" in err and "迁移期" in err, err
    assert task.read_text(encoding="utf-8") == held


def test_new_commands_are_wired_into_kb_config() -> None:
    cfg = (Path(__file__).resolve().parents[2] / ".commands" / "kb" / "config.toml").read_text(encoding="utf-8")
    for task_id in ("kb.step", "kb.state"):
        body = re.search(r'^\[tasks\."%s"\]\n(.*?)(?=^\[|\Z)' % re.escape(task_id), cfg, re.S | re.M)
        assert body, f"{task_id} 未收录进 .commands/kb"
        assert "task_state.py" in body.group(1)
        for key in ("run", "when", "note", "timeout"):
            assert re.search(r'^%s\s*=' % key, body.group(1), re.M), f"{task_id} 缺 {key}"
    check = re.search(r'^\[tasks\."kb\.check"\]\n(.*?)(?=^\[|\Z)', cfg, re.S | re.M)
    assert check and "task_state.py state --check" in check.group(1), "kb.state --check 未挂进 kb.check"


def test_tampered_checksum_refused_by_all_writers(tmp_path: Path, monkeypatch) -> None:
    """共享 read() 必须拦手改: 三条写路径都 rc=1 带 checksum/tamper 诊断, 文件逐字节不变。"""
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    assert _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")[0] == 0
    good = task_yaml.read(task)
    hand_edited = dict(good)
    hand_edited["steps"] = [
        {
            **s, "state": "done",
            "evidence": "手改"
        } if s["id"] == "verify" else s for s in good["steps"]
    ]
    # 只改 step, 不碰 checksum —— 任何写路径若照旧重算 checksum 就是在洗白手改
    task.write_text(
        yaml.safe_dump(hand_edited, sort_keys=False, allow_unicode=True, default_flow_style=False, width=1000),
        encoding="utf-8",
        newline="\n",
    )
    tampered_bytes = task.read_bytes()
    flip = _flip_status()
    attempts = (
        (lambda: _run_step(tmp_path, mb, TOPIC, "verify", "done", "--evidence", "e"), "kb.step"),
        (lambda: _run_state(tmp_path, mb, TOPIC, "--hold", "parked"), "kb.state --hold"),
        (lambda: _run(flip, tmp_path, mb, [f"memory-bank/tasks/{task.name}", "Dropped"]), "kb.status Dropped"),
    )
    for run, name in attempts:
        rc, _, err = run()
        assert rc == 1, f"{name} 必须拒绝手改件: {err}"
        assert "checksum" in err and "tamper" in err, f"{name} 缺 checksum/tamper 诊断: {err}"
        assert task.read_bytes() == tampered_bytes, f"{name} 不得改写手改件(哪怕一字节)"
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "checksum" in err, f"--check 必须同因判红: {err}"


def test_hold_on_done_task_reopens_to_in_progress_then_done(tmp_path: Path, monkeypatch) -> None:
    """自动 Done 后 hold 仍可设/清: 设=In Progress, 清=回 Done; kb.step 与 Dropped 门禁不放松。"""
    mb, task, plan, issue, frozen = _build(tmp_path, monkeypatch)
    for step in ("scan", "verify"):
        assert _run_step(tmp_path, mb, TOPIC, step, "done", "--evidence", "e")[0] == 0
    assert task_yaml.read(task)["status"] == "Done"
    # 步骤写入仍被 Done 拒绝
    before = task.read_text(encoding="utf-8")
    rc, _, err = _run_step(tmp_path, mb, TOPIC, "scan", "blocked", "--reason", "x")
    assert rc == 1 and "Done" in err, err
    assert task.read_text(encoding="utf-8") == before

    # Done → hold → In Progress (task + plan + issue)
    rc, _, err = _run_state(tmp_path, mb, TOPIC, "--hold", "parked")
    assert rc == 0, err
    data = task_yaml.read(task)
    assert data["status"] == "In Progress" and data["hold"] == "parked"
    assert data["events"][-1]["command"] == "kb.state --hold"
    assert html_meta(plan.read_text(encoding="utf-8"), "doc-status") == "In Progress"
    itext = issue.read_text(encoding="utf-8")
    assert html_meta(itext, "issue-status") == "In Progress"
    assert f"<li>{frozen.strftime('%Y-%m-%d')} — 状态 Done → In Progress（kb.state --hold）</li>" in itext
    assert _run_state(tmp_path, mb, "--check")[0] == 0

    # 清除 → 自动回 Done
    rc, _, err = _run_state(tmp_path, mb, TOPIC, "--clear-hold")
    assert rc == 0, err
    assert task_yaml.read(task)["status"] == "Done"
    assert html_meta(plan.read_text(encoding="utf-8"), "doc-status") == "Done"
    itext = issue.read_text(encoding="utf-8")
    assert html_meta(itext, "issue-status") == "Done"
    assert f"<li>{frozen.strftime('%Y-%m-%d')} — 状态 In Progress → Done（kb.state --clear-hold）</li>" in itext
    assert _run_state(tmp_path, mb, "--check")[0] == 0

    # Dropped 仍拒绝一切 hold 写入
    flip = _flip_status()
    assert _run(flip, tmp_path, mb, [f"memory-bank/tasks/{task.name}", "Dropped"])[0] == 0
    dropped = task.read_bytes()
    rc, _, err = _run_state(tmp_path, mb, TOPIC, "--hold", "x")
    assert rc == 1 and "Dropped" in err, err
    assert task.read_bytes() == dropped


def test_kb_status_rejects_task_yaml_outside_mb_tasks(tmp_path: Path, monkeypatch) -> None:
    """F1: task-YAML 早分支必须钉在 <mb>/tasks, 外部/越界路径 rc=1 且不改写文件。"""
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    flip = _flip_status()
    valid = task_yaml.read(task)
    outside = mb / "outside.yaml"  # 在 mb 内但不在 tasks 下
    task_yaml.write(outside, valid)
    absolute = tmp_path / "absolute-outside.yaml"  # 完全在 mb 外
    task_yaml.write(absolute, valid)
    nested_dir = mb / "tasks" / "sub"
    nested_dir.mkdir()
    nested = nested_dir / "x.yaml"  # 在 tasks 子目录, 不是直属层
    task_yaml.write(nested, valid)
    aux = mb / "tasks" / "_aux.yaml"  # 生成物/辅助件前缀
    task_yaml.write(aux, valid)
    cases = (
        (str(outside), outside, "memory-bank/tasks"),
        (str(absolute), absolute, "memory-bank/tasks"),
        ("memory-bank/tasks/../outside.yaml", outside, "memory-bank/tasks"),
        ("memory-bank/tasks/sub/x.yaml", nested, "直属层"),
        ("memory-bank/tasks/_aux.yaml", aux, "直属层"),
    )
    for raw, target, marker in cases:
        before = target.read_bytes()
        rc, _, err = _run(flip, tmp_path, mb, [raw, "Dropped"])
        assert rc == 1 and marker in err, f"{raw}: {err}"
        assert target.read_bytes() == before, "越界/非直属层件不得被改写"


def test_preflight_bad_issue_anchor_leaves_no_half_write(tmp_path: Path, monkeypatch) -> None:
    """F2/F5: 关联 issue 的三种坏锚在 task YAML 落盘之前判红, 两件都逐字节不变。"""
    mb, task, _, issue, _ = _build(tmp_path, monkeypatch)
    flip_mod = _flip_status()
    original_issue = issue.read_bytes()
    original_task = task.read_bytes()
    itext = original_issue.decode("utf-8")

    # 日志节无 ul, 但**后面的 h2 里有 ul** —— 旧预检扫到 EOF 会假绿, 写 task 后才在 _flip_issue 崩
    m = flip_mod.ISSUE_LOG_H2_RE.search(itext)
    assert m, "夹具必须有状态变更日志节"
    nxt = flip_mod.NEXT_H2_RE.search(itext, m.end())
    sec_end = nxt.start() if nxt else len(itext)
    section = itext[m.end():sec_end]
    ul = re.search(r"<ul>.*?</ul>", section, re.DOTALL)
    assert ul, "夹具节内必须有 ul"
    moved = itext[:m.end()] + section[:ul.start()] + section[ul.end():] + itext[sec_end:]
    moved += "\n<h2>其他节</h2>\n<ul><li>后面的 ul</li></ul>\n"
    cases = (
        (itext.replace('<span class="badge">Open</span>', "<span>Open</span>"), "状态徽标"),
        (itext.replace('<meta name="issue-status" content="Open">', ""), "issue-status"),
        (moved, "节/ul"),
    )
    for broken, hint in cases:
        issue.write_bytes(broken.encode("utf-8"))
        rc, _, err = _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")
        assert rc == 1 and hint in err, f"{hint}: {err}"
        assert task.read_bytes() == original_task, "预检判红时 task YAML 不得落盘"
        assert issue.read_bytes() == broken.encode("utf-8"), "预检判红时 issue 不得被改写"
    issue.write_bytes(original_issue)
    assert _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")[0] == 0, "还原后复绿"


def test_linked_html_drift_detected_by_check(tmp_path: Path, monkeypatch) -> None:
    """F4: 手改关联 HTML 的 status meta (task checksum 完好) 也必须被 --check 的级联分支判红。"""
    mb, _, plan, issue, _ = _build(tmp_path, monkeypatch)
    assert _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")[0] == 0
    assert _run_state(tmp_path, mb, "--check")[0] == 0
    cases = (
        (
            plan, "doc-status", '<meta name="doc-status" content="In Progress">',
            '<meta name="doc-status" content="Open">'
        ),
        (
            issue, "issue-status", '<meta name="issue-status" content="In Progress">',
            '<meta name="issue-status" content="Open">'
        ),
    )
    for path, meta_name, old, new in cases:
        original = path.read_bytes()
        assert old in original.decode("utf-8"), f"夹具缺 {meta_name} 的 In Progress meta"
        path.write_bytes(original.replace(old.encode("utf-8"), new.encode("utf-8")))
        rc, _, err = _run_state(tmp_path, mb, "--check")
        assert rc == 1 and "级联期望" in err and path.name in err, f"{meta_name}: {err}"
        path.write_bytes(original)
        rc, _, err = _run_state(tmp_path, mb, "--check")
        assert rc == 0, f"还原后必须复绿: {err}"


def test_event_problems_branches_all_red_and_restore_green(tmp_path: Path, monkeypatch) -> None:
    """F6: 五条事件校验分支各有 distinct 诊断, 配平 checksum 也不能蒙混过关。"""
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    assert _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")[0] == 0
    good = task_yaml.read(task)
    event = good["events"][-1]

    def mutated(kind: str) -> dict:
        data = dict(good)
        if kind == "unknown":
            data["events"] = [{**event, "command": "mystery"}]
        elif kind == "ghost-step":
            data["events"] = [{**event, "step": "ghost"}]
        elif kind == "bad-from-to":
            data["events"] = [{**event, "from": "doing"}]
        elif kind == "bookkeeping-step":
            data["events"] = [{**event, "command": "kb.state --hold", "step": "scan", "from": "", "to": "x"}]
        elif kind == "bad-time":
            data["events"] = [{**event, "time": "not-a-time"}]
        return data

    diagnostics = {
        "unknown": "未知 command",
        "ghost-step": "不在当前步骤表",
        "bad-from-to": "step 事件 from/to",
        "bookkeeping-step": "bookkeeping 事件, step 必须留空",
        "bad-time": "不合 timekit 格式",
    }
    for kind, expected in diagnostics.items():
        _write_raw(task, mutated(kind))
        rc, _, err = _run_state(tmp_path, mb, "--check")
        assert rc == 1 and expected in err, f"{kind}: {err}"
        assert all(other not in err for k, other in diagnostics.items() if k != kind), f"{kind} 诊断不独立: {err}"
        _write_raw(task, good)
        assert _run_state(tmp_path, mb, "--check")[0] == 0, f"{kind} 还原后必须复绿"


def test_cli_edge_cases_hold_check_and_unblock(tmp_path: Path, monkeypatch) -> None:
    """F7: 无 topic --hold / 空理由 / --check <topic> / blocked→open 四件轻量边界。"""
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    rc, _, err = _run_state(tmp_path, mb, "--hold", "x")
    assert rc == 1 and "必须给 topic" in err, err
    rc, _, err = _run_state(tmp_path, mb, "--hold", "")  # 空串也是写操作, 不能回落成只读 check
    assert rc == 1 and "必须给 topic" in err, err
    rc, _, err = _run_state(tmp_path, mb, TOPIC, "--hold", "")
    assert rc == 1 and "理由不能为空" in err, err
    rc, _, err = _run_state(tmp_path, mb, "--check", TOPIC)
    assert rc == 0, f"单专题 --check 绿: {err}"
    rc, _, err = _run_state(tmp_path, mb, "--check", "no-such-topic")
    assert rc == 1 and "找不到" in err, err
    good = task_yaml.read(task)
    stale = dict(good)
    stale["steps"] = [{**s, "evidence": "手改"} if s["id"] == "verify" else s for s in good["steps"]]
    task.write_text(
        yaml.safe_dump(stale, sort_keys=False, allow_unicode=True, default_flow_style=False, width=1000),
        encoding="utf-8",
        newline="\n",
    )
    rc, _, err = _run_state(tmp_path, mb, "--check", TOPIC)
    assert rc == 1 and "checksum" in err, err
    task.write_text(
        yaml.safe_dump(good, sort_keys=False, allow_unicode=True, default_flow_style=False, width=1000),
        encoding="utf-8",
        newline="\n",
    )

    # blocked → open (解除): 证据清空、事件留痕、状态回 Open
    assert _run_step(tmp_path, mb, TOPIC, "scan", "blocked", "--reason", "等")[0] == 0
    assert task_yaml.read(task)["status"] == "In Progress"
    rc, _, err = _run_step(tmp_path, mb, TOPIC, "scan", "open")
    assert rc == 0, err
    data = task_yaml.read(task)
    scan = next(s for s in data["steps"] if s["id"] == "scan")
    assert scan["state"] == "open" and scan["evidence"] == ""
    assert data["events"][-1]["from"] == "blocked" and data["events"][-1]["to"] == "open"
    assert data["status"] == "Open" and _run_state(tmp_path, mb, "--check")[0] == 0

    # F1/F5: 裸 topic 走只读 check, 不得把已有 hold 静默清掉
    assert _run_state(tmp_path, mb, TOPIC, "--hold", "parked")[0] == 0
    held = task.read_bytes()
    rc, out, err = _run_state(tmp_path, mb, TOPIC)
    assert rc == 0 and "kb.state --check OK" in out, f"裸 topic 应只读体检: {err}"
    assert task.read_bytes() == held, "裸 topic 不得改写 task YAML"
    assert task_yaml.read(task)["hold"] == "parked", "已有 hold 必须存活"


def test_cascade_skips_explicit_terminal_and_already_equal(tmp_path: Path, monkeypatch) -> None:
    """F6: 显式终态/已等于目标的关联 HTML 不参与级联, 但 task YAML 照常更新。"""
    flip = _flip_status()
    # 1) plan + issue 显式 Superseded —— 预检跳过锚校验, 级联跳过写盘
    root1 = tmp_path / "terminal"
    mb1, task1, plan1, issue1, _ = _build(root1, monkeypatch, "terminal-topic")
    assert _run(flip, root1, mb1, [f"memory-bank/plans/{plan1.name}", "Superseded"])[0] == 0
    assert _run(flip, root1, mb1, [f"memory-bank/issues/{issue1.name}", "Superseded"])[0] == 0
    plan_before, issue_before = plan1.read_bytes(), issue1.read_bytes()
    rc, _, err = _run_step(root1, mb1, "terminal-topic", "scan", "done", "--evidence", "e")
    assert rc == 0, err
    assert task_yaml.read(task1)["status"] == "In Progress", "task 仍须记账/级联自己的状态"
    assert plan1.read_bytes() == plan_before and issue1.read_bytes() == issue_before, "显式终态 HTML 不得被改写"

    # 2) plan 已等于目标 In Progress —— 幂等跳过, 字节不变
    root2 = tmp_path / "equal"
    mb2, task2, plan2, _, _ = _build(root2, monkeypatch, "equal-topic")
    plan2.write_text(
        plan2.read_text(
            encoding="utf-8"
        ).replace('<meta name="doc-status" content="Open">', '<meta name="doc-status" content="In Progress">'),
        encoding="utf-8",
        newline="\n",
    )
    before = plan2.read_bytes()
    rc, _, err = _run_step(root2, mb2, "equal-topic", "scan", "done", "--evidence", "e")
    assert rc == 0, err
    assert task_yaml.read(task2)["status"] == "In Progress"
    assert plan2.read_bytes() == before, "已等于目标的 HTML 不得被改写"


def test_linked_ref_out_of_bound_rejected_without_writes(tmp_path: Path, monkeypatch) -> None:
    """F8/F4: 越界 ref (绝对路径 / .. / 错目录 / 错扩展 / 子目录) 写盘前判红, 文件逐字节不变。"""
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    stub = '<html><head><meta name="doc-status" content="Open"></head><body>x</body></html>\n'
    evil_dir = tmp_path / "evil" / "plans"
    evil_dir.mkdir(parents=True)
    evil = evil_dir / "evil.html"
    evil.write_text(stub, encoding="utf-8", newline="\n")
    cases: list[tuple[str, Path]] = [
        (str(evil), evil),
        ("memory-bank/../evil/plans/evil.html", evil),
    ]
    # 在 mb 内但不在 plans/reports/issues 直属层且非 .html —— 覆盖 _link_target 的每条 in-bounds 拒绝分支
    for rel in ("tasks/x.html", "plans/x.txt", "plans/sub/x.html", "other/x.html"):
        target = mb / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(stub, encoding="utf-8", newline="\n")
        cases.append((f"memory-bank/{rel}", target))
    good = task_yaml.read(task)
    for ref, target in cases:
        oob = dict(good)
        oob["plan"] = ref
        _write_raw(task, oob)
        task_before, target_before = task.read_bytes(), target.read_bytes()
        rc, _, err = _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")
        assert rc == 1 and "越界" in err, f"{ref}: {err}"
        assert task.read_bytes() == task_before, "越界 ref 判红时 task YAML 不得落盘"
        assert target.read_bytes() == target_before, "越界 ref 不得改写目标 HTML"
        rc, _, err = _run_state(tmp_path, mb, "--check")
        assert rc == 1 and "越界" in err, f"{ref}: --check 应判红: {err}"


def test_missing_associated_doc_rejected_without_writes(tmp_path: Path, monkeypatch) -> None:
    """F9: 关联 issue 被删或 ref 指向不存在路径时, 写路径与 --check 同报「关联文档缺失」。"""
    mb, task, plan, issue, _ = _build(tmp_path, monkeypatch)
    task_before, plan_before, issue_before = task.read_bytes(), plan.read_bytes(), issue.read_bytes()

    issue.unlink()
    rc, _, err = _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")
    assert rc == 1 and "关联文档缺失" in err, err
    assert task.read_bytes() == task_before and plan.read_bytes() == plan_before, "不得落半文件"
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "关联文档缺失" in err, err
    issue.write_bytes(issue_before)

    good = task_yaml.read(task)
    ghost = dict(good)
    ghost["issues"] = ["memory-bank/issues/26-12-02-0058-bug-no-such.html"]
    _write_raw(task, ghost)
    ghost_before = task.read_bytes()
    rc, _, err = _run_step(tmp_path, mb, TOPIC, "scan", "done", "--evidence", "e")
    assert rc == 1 and "关联文档缺失" in err, err
    assert task.read_bytes() == ghost_before and plan.read_bytes() == plan_before
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "关联文档缺失" in err, err


def test_require_wrap_gate_flag_red_until_wrap(tmp_path: Path, monkeypatch) -> None:
    """P4/P5 闸门面: 漏 kb.wrap 的 Done 任务在 --require-wrap 下真红, 补记账后复绿。"""
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    for step in ("scan", "verify"):
        rc, _, err = _run_step(tmp_path, mb, TOPIC, step, "done", "--evidence", "完成证据")
        assert rc == 0, err
    assert task_yaml.read(task)["status"] == "Done"
    assert _run_state(tmp_path, mb, "--check")[0] == 0, "P1 常规体检语义不变(仍绿)"

    rc, _, err = _run_state(tmp_path, mb, "--check", "--require-wrap")
    assert rc == 1 and "kb.wrap" in err, f"闸门面必须对漏记账判红并指路: {err}"

    wrap = _wrap()
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        assert wrap.main(["--root", str(tmp_path), "--mb-dir", str(mb), "--topic", TOPIC, "--did", "补记账"]) == 0
    rc, _, err = _run_state(tmp_path, mb, "--check", "--require-wrap")
    assert rc == 0, f"补记账后红绿双验复绿: {err}"


def test_task_address_missing_path_falls_back_and_archive_wins(tmp_path: Path, monkeypatch) -> None:
    """路径形态主寻址不存在时只算未命中, kb.wrap 的 --archive 兜底照常命中并记账。"""
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    primary = f"memory-bank/tasks/26-12-09-0000-no-such-{TOPIC}.yaml"
    assert task_address.resolve_address(tmp_path, mb, primary).state == "none"
    first = task_address.resolve_first(tmp_path, mb, (primary, TOPIC))
    assert first.state == "ok" and first.path == task, f"未命中主地址必须续试兜底: {first}"

    # 越界缺失路径不因兜底放宽: 仍是 error (安全边界保留)
    outside = tmp_path.parent / f"no-such-{TOPIC}.yaml"
    oob = task_address.resolve_address(tmp_path, mb, str(outside))
    assert oob.state == "error" and "越界" in oob.error, oob

    wrap = _wrap()
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = wrap.main(
            ["--root",
             str(tmp_path), "--mb-dir",
             str(mb), "--topic", primary, "--archive", TOPIC, "--did", "路径兜底"]
        )
    assert rc == 0 and "已追加 kb.wrap" in out.getvalue(), \
        f"--archive 兜底对路径式主寻址必须生效: {err.getvalue() or out.getvalue()}"
    assert task_yaml.read(task)["events"][-1]["to"] == "路径兜底"


def test_task_address_kind_task_rejected_with_corrected_message(tmp_path: Path, monkeypatch) -> None:
    """kind 声明与行为对齐: 无实现的 task 不再列为合法类型, 调用方当场拿到纠错文案。"""
    mb, _, _, _, _ = _build(tmp_path, monkeypatch)
    result = task_address.resolve_address(tmp_path, mb, TOPIC, kind="task")
    assert result.state == "error"
    assert "未知寻址类型 'task'" in result.error, result.error
    assert "只认 key / issue / plan" in result.error, "纠错文案不得再广告 task"
    assert task_address.KINDS == ("key", "issue", "plan")


def test_task_address_ambiguity_still_fatal_with_candidates(tmp_path: Path, monkeypatch) -> None:
    """两份 task 同 key 仍 rc=1 且候选全列出 —— 缺失路径降级不影响歧义零写入。"""
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    key = task_yaml.read(task)["key"]
    dup = mb / "tasks" / "26-12-09-0001-dup-key.yaml"
    task_yaml.write(dup, task_yaml.new_document("dup-key-topic", key=key))
    before = task.read_bytes(), dup.read_bytes()

    rc, _, err = _run(_task_state(), tmp_path, mb, ["step", key, "scan", "done", "--evidence", "e"])
    assert rc == 1 and "命中多份" in err, err
    assert key in err and task.name in err and dup.name in err, f"歧义菜单必须列全候选: {err}"
    assert task.read_bytes() == before[0] and dup.read_bytes() == before[1], "歧义判红不得落半文件"


def test_step_rejects_multiple_address_flags_without_writes(tmp_path: Path, monkeypatch) -> None:
    """F3: kb.step 同时传 --key/--issue 由 argparse 互斥当场 rc=2, task YAML 零写入。"""
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    key = task_yaml.read(task)["key"]
    before = task.read_bytes()
    rc, _, err = _run_mutex(
        tmp_path, mb, ["step", "--key", key, "--issue", key, TOPIC, "scan", "done", "--evidence", "e"]
    )
    assert rc != 0 and "not allowed with argument" in err, f"互斥提示缺失(rc={rc}): {err}"
    assert "--key" in err and "--issue" in err, f"互斥双方都应出现在诊断里: {err}"
    assert task.read_bytes() == before, "互斥判红必须零写入"


def test_state_hold_rejects_multiple_address_flags_without_writes(tmp_path: Path, monkeypatch) -> None:
    """F3: kb.state --hold 同时传 --key/--issue 同样由 argparse 互斥当场 rc=2, 零写入。"""
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    key = task_yaml.read(task)["key"]
    before = task.read_bytes()
    rc, _, err = _run_mutex(tmp_path, mb, ["state", "--key", key, "--issue", key, "--hold", "parked"])
    assert rc != 0 and "not allowed with argument" in err, f"互斥提示缺失(rc={rc}): {err}"
    assert task.read_bytes() == before, "互斥判红必须零写入"


def test_step_explicit_key_flag_hits_bound_task(tmp_path: Path, monkeypatch) -> None:
    """--key 显式按身份寻址: 只命中绑定 task, 步骤与事件落在它身上。"""
    mb, task, _, _, frozen = _build(tmp_path, monkeypatch)
    key = task_yaml.read(task)["key"]
    result = task_address.resolve_address(tmp_path, mb, key, kind="key")
    assert result.state == "ok" and result.path == task and result.source == "key", result
    rc, _, err = _run(_task_state(), tmp_path, mb, ["step", "--key", key, "scan", "done", "--evidence", "e"])
    assert rc == 0, err
    data = task_yaml.read(task)
    assert data["status"] == "In Progress"
    assert data["steps"][0]["state"] == "done" and data["steps"][0]["evidence"] == "e"
    assert data["events"][-1] == {
        "time": frozen.strftime(_timekit().TIME_FMT),
        "command": "kb.step",
        "step": "scan",
        "from": "open",
        "to": "done",
    }


def test_step_task_yaml_path_address_hits_bound_task(tmp_path: Path, monkeypatch) -> None:
    """task YAML 路径作位置参数: path 层直接命中, 不借 key/topic 别名。"""
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    address = f"memory-bank/tasks/{task.name}"
    result = task_address.resolve_address(tmp_path, mb, address)
    assert result.state == "ok" and result.path == task and result.source == "path", result
    rc, _, err = _run(_task_state(), tmp_path, mb, ["step", address, "scan", "done", "--evidence", "path-e"])
    assert rc == 0, err
    data = task_yaml.read(task)
    assert data["steps"][0]["state"] == "done" and data["steps"][0]["evidence"] == "path-e"
    assert data["events"][-1]["command"] == "kb.step" and data["events"][-1]["to"] == "done"


def test_step_issue_slug_and_html_path_address_hits(tmp_path: Path, monkeypatch) -> None:
    """issue slug 与 issues/*.html 路径两形态各自命中绑定 task (独立夹具)。"""
    cases = (
        (tmp_path / "slug", lambda issue: ISSUE_FILE_RE.match(issue.name).group("slug")),
        (tmp_path / "path", lambda issue: f"memory-bank/issues/{issue.name}"),
    )
    for root, address_of in cases:
        mb, task, _, issue, _ = _build(root, monkeypatch)
        address = address_of(issue)
        result = task_address.resolve_address(root, mb, address)
        assert result.state == "ok" and result.path == task, f"{address}: {result}"
        rc, _, err = _run(
            _task_state(), root, mb, ["step", "--issue", address, "scan", "done", "--evidence", "issue-e"]
        )
        assert rc == 0, err
        data = task_yaml.read(task)
        assert data["steps"][0]["state"] == "done" and data["steps"][0]["evidence"] == "issue-e"
        assert data["events"][-1]["command"] == "kb.step" and data["events"][-1]["to"] == "done"


def test_step_plan_topic_and_html_path_address_hits(tmp_path: Path, monkeypatch) -> None:
    """异 key 夹具: plan topic 经 plan 层, plans/reports 路径经 path 层 (F1/F6)。"""
    cases = (
        (tmp_path / "topic", None, "plan"),
        (tmp_path / "path", "plans", "path"),
        (tmp_path / "report", "reports", "path"),
    )
    for root, path_form, source in cases:
        mb, task, plan, _, _ = _build(root, monkeypatch)
        _rekey(task, "plan-bound-key")
        if path_form == "reports":
            report = mb / "reports" / plan.name.replace("-plan-", "-report-")
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(plan.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
            data = dict(task_yaml.read(task))
            data["plan"] = f"memory-bank/reports/{report.name}"
            _write_raw(task, data)
            address = f"memory-bank/reports/{report.name}"
        else:
            address = TOPIC if path_form is None else f"memory-bank/plans/{plan.name}"
        result = task_address.resolve_address(root, mb, address, kind="plan")
        assert result.state == "ok" and result.path == task and result.source == source, result
        rc, _, err = _run(_task_state(), root, mb, ["step", "--plan", address, "scan", "done", "--evidence", "plan-e"])
        assert rc == 0, err
        data = task_yaml.read(task)
        assert data["steps"][0]["state"] == "done" and data["steps"][0]["evidence"] == "plan-e"
        assert data["events"][-1]["command"] == "kb.step" and data["events"][-1]["to"] == "done"


def test_step_legacy_topic_alias_unique_hit_still_works(tmp_path: Path, monkeypatch) -> None:
    """异 key 且断 plan 链后裸 TOPIC 走 topic 层, 独立别名仍唯一命中 (F2)。"""
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    _rekey(task, "legacy-key")
    data = dict(task_yaml.read(task))
    data["plan"] = ""
    _write_raw(task, data)
    result = task_address.resolve_address(tmp_path, mb, TOPIC)
    assert result.state == "ok" and result.path == task and result.source == "topic", result
    rc, _, err = _run(_task_state(), tmp_path, mb, ["step", TOPIC, "scan", "done", "--evidence", "legacy"])
    assert rc == 0, err
    assert task_yaml.read(task)["steps"][0]["state"] == "done"

    alias = "legacy-topic-alias"
    data = dict(task_yaml.read(task))
    data["topic"] = alias
    _write_raw(task, data)
    result = task_address.resolve_address(tmp_path, mb, alias)
    assert result.state == "ok" and result.path == task and result.source == "topic", result
    rc, _, err = _run(_task_state(), tmp_path, mb, ["step", alias, "verify", "done", "--evidence", "alias-e"])
    assert rc == 0, err
    data = task_yaml.read(task)
    assert data["steps"][1]["state"] == "done" and data["events"][-1]["command"] == "kb.step"
    assert data["status"] == "Done"


def test_step_topic_alias_ambiguity_lists_all_candidates_zero_writes(tmp_path: Path, monkeypatch) -> None:
    """F3: 两份 task topic 同为别名(非 TOPIC)时裸别名 rc=1, 候选列全且零写入。"""
    mb, task, _, _, frozen = _build(tmp_path, monkeypatch)
    alias = "ambiguous-topic-alias"
    data = dict(task_yaml.read(task))
    data["topic"] = alias
    _write_raw(task, data)
    dup = mb / "tasks" / "26-12-09-0007-dup-topic.yaml"
    task_yaml.write(dup, task_yaml.new_document(alias, key="dup-topic-key", moment=frozen))
    before = task.read_bytes(), dup.read_bytes()
    rc, _, err = _run(_task_state(), tmp_path, mb, ["step", alias, "scan", "done", "--evidence", "e"])
    assert rc == 1 and "命中多份" in err, err
    assert task.name in err and dup.name in err and "dup-topic-key" in err, f"候选菜单必须列全: {err}"
    assert task.read_bytes() == before[0] and dup.read_bytes() == before[1], "歧义判红必须零写入"


def test_step_plan_ambiguity_lists_all_candidates_zero_writes(tmp_path: Path, monkeypatch) -> None:
    """F4: 两份 task 指向同一 plan, plan topic 与路径均 rc=1 且零写入。"""
    mb, task, plan, _, frozen = _build(tmp_path, monkeypatch)
    dup = mb / "tasks" / "26-12-09-0008-dup-plan.yaml"
    task_yaml.write(
        dup,
        task_yaml.new_document(
            "dup-plan-view", key="dup-plan-key", plan=f"memory-bank/plans/{plan.name}", moment=frozen
        ),
    )
    before = task.read_bytes(), dup.read_bytes()
    for address in (TOPIC, f"memory-bank/plans/{plan.name}"):
        result = task_address.resolve_address(tmp_path, mb, address, kind="plan")
        assert result.state == "ambiguous", result
        rc, _, err = _run(_task_state(), tmp_path, mb, ["step", "--plan", address, "scan", "done", "--evidence", "e"])
        assert rc == 1 and "命中多份" in err, err
        assert task.name in err and dup.name in err, f"候选菜单必须列全: {err}"
    assert task.read_bytes() == before[0] and dup.read_bytes() == before[1], "歧义判红必须零写入"


def test_state_explicit_flags_check_and_hold_target_only(tmp_path: Path, monkeypatch) -> None:
    """F5: --key/--issue(slug/路径)/--plan 的 --check 与 hold/clear 只认目标 task。"""
    mb, task, _, issue, frozen = _build(tmp_path, monkeypatch)
    _rekey(task, "state-plan-bound-key")  # key 与 plan topic 脱钩: --plan 必须靠 plan 层命中
    key = task_yaml.read(task)["key"]
    slug = ISSUE_FILE_RE.match(issue.name).group("slug")
    decoy = mb / "tasks" / "26-12-09-0009-state-decoy.yaml"
    # 诱饵抢占更高优先的 key 层(TOPIC=plan topic); 若 --plan 的 kind 丢失成 auto, 会先撞到损坏诱饵
    task_yaml.write(decoy, task_yaml.new_document("state-decoy-view", key=TOPIC, moment=frozen))
    bad = task_yaml.read(decoy)["checksum"]
    decoy.write_text(
        decoy.read_text(encoding="utf-8").replace(f"checksum: {bad}", "checksum: tampered", 1),
        encoding="utf-8",
        newline="\n",
    )  # 只损坏诱饵 checksum, key 仍为 TOPIC: 误寻址 --check 必红
    assert yaml.safe_load(decoy.read_text(encoding="utf-8"))["key"] == TOPIC, "诱饵 key 必须保持 TOPIC 以抢占 key 层"
    before = decoy.read_bytes()
    cases = (
        ("--key", key),
        ("--issue", slug),
        ("--issue", f"memory-bank/issues/{issue.name}"),
        ("--plan", TOPIC),
    )
    for idx, (flag, address) in enumerate(cases):
        if flag == "--plan":
            resolved = task_address.resolve_address(tmp_path, mb, address, kind="plan")
            assert resolved.state == "ok" and resolved.path == task and resolved.source == "plan", resolved
        rc, _, err = _run_state(tmp_path, mb, flag, address, "--check")
        assert rc == 0, (flag, address, err)
        hold = f"hold-{flag}-{idx}"
        rc, _, err = _run_state(tmp_path, mb, flag, address, "--hold", hold)
        assert rc == 0, (flag, address, err)
        data = task_yaml.read(task)
        assert data["hold"] == hold and data["events"][-1]["command"] == "kb.state --hold", data
        rc, _, err = _run_state(tmp_path, mb, flag, address, "--clear-hold")
        assert rc == 0, (flag, address, err)
        data = task_yaml.read(task)
        assert data["hold"] == "" and data["events"][-1]["command"] == "kb.state --clear-hold", data
        assert decoy.read_bytes() == before, "显式寻址不得写错任务"


def test_step_live_task_outranks_dropped_placeholder_by_slug(tmp_path: Path, monkeypatch) -> None:
    """同 issue slug: live task 压过 Dropped 占位命中, 占位文件逐字节不变。"""
    mb, task, _, issue, frozen = _build(tmp_path, monkeypatch)
    slug = ISSUE_FILE_RE.match(issue.name).group("slug")
    issue_ref = f"memory-bank/issues/{issue.name}"
    dropped = mb / "tasks" / "26-12-09-0002-dropped-placeholder.yaml"
    task_yaml.write(
        dropped,
        task_yaml.new_document(slug, key="dropped-placeholder", issues=[issue_ref], status="Dropped", moment=frozen),
    )
    itext = issue.read_text(encoding="utf-8")
    refs = html_meta(itext, "doc-refs") or ""
    itext = itext.replace(f'content="{refs}"', f'content="memory-bank/tasks/{dropped.name}, {refs}"')
    issue.write_text(itext, encoding="utf-8", newline="\n")
    before = dropped.read_bytes()

    result = task_address.resolve_address(tmp_path, mb, slug)
    assert result.state == "ok" and result.path == task, f"live 必须压过 Dropped 占位: {result}"
    rc, _, err = _run(_task_state(), tmp_path, mb, ["step", slug, "scan", "done", "--evidence", "live-e"])
    assert rc == 0, err
    data = task_yaml.read(task)
    assert data["steps"][0]["state"] == "done" and data["steps"][0]["evidence"] == "live-e"
    assert data["events"][-1]["command"] == "kb.step" and data["events"][-1]["to"] == "done"
    assert dropped.read_bytes() == before and task_yaml.read(dropped)["status"] == "Dropped"

    # 仅留 Dropped task: prefer_live=False 回退仍解析到该 Dropped (F7)
    solo_root = tmp_path / "dropped-only"
    solo_mb, _, _, solo_issue, _ = _build(solo_root, monkeypatch, "dropped-only-topic")
    solo_slug = ISSUE_FILE_RE.match(solo_issue.name).group("slug")
    solo_task = task_address.resolve_address(solo_root, solo_mb, solo_slug).path  # issue 实际认领的 task
    assert solo_task is not None
    solo_data = dict(task_yaml.read(solo_task))
    solo_data["status"] = "Dropped"
    _write_raw(solo_task, solo_data)
    result = task_address.resolve_address(solo_root, solo_mb, solo_slug)
    assert result.state == "ok" and result.path == solo_task and result.source == "issue", result

    # 跨 tier: key 层 Dropped、issue 层 live, prefer_live=True 必须选 live (F7)
    cross_root = tmp_path / "cross-tier"
    cross_mb, _, _, cross_issue, cross_frozen = _build(cross_root, monkeypatch, "cross-tier-topic")
    cross_slug = ISSUE_FILE_RE.match(cross_issue.name).group("slug")
    cross_task = task_address.resolve_address(cross_root, cross_mb, cross_slug).path  # issue 认领的 live task
    assert cross_task is not None
    task_yaml.write(
        cross_mb / "tasks" / "26-12-09-0010-dropped-key.yaml",
        task_yaml.new_document("dropped-key-view", key=cross_slug, status="Dropped", moment=cross_frozen),
    )
    result = task_address.resolve_address(cross_root, cross_mb, cross_slug)
    assert result.state == "ok" and result.path == cross_task and result.source == "issue", result


def test_step_slug_ambiguity_lists_all_candidates_zero_writes(tmp_path: Path, monkeypatch) -> None:
    """两份 task 认领同一 issue: 按 slug rc=1, 候选列全且两份 task 零写入。"""
    mb, task, _, issue, frozen = _build(tmp_path, monkeypatch)
    slug = ISSUE_FILE_RE.match(issue.name).group("slug")
    issue_ref = f"memory-bank/issues/{issue.name}"
    dup = mb / "tasks" / "26-12-09-0003-dup-issue.yaml"
    task_yaml.write(
        dup, task_yaml.new_document("dup-issue-view", key="dup-issue-key", issues=[issue_ref], moment=frozen)
    )
    itext = issue.read_text(encoding="utf-8")
    refs = html_meta(itext, "doc-refs") or ""
    itext = itext.replace(f'content="{refs}"', f'content="memory-bank/tasks/{dup.name}, {refs}"')
    issue.write_text(itext, encoding="utf-8", newline="\n")
    before = task.read_bytes(), dup.read_bytes()

    rc, _, err = _run(_task_state(), tmp_path, mb, ["step", slug, "scan", "done", "--evidence", "e"])
    assert rc == 1 and "命中多份" in err, err
    assert task.name in err and dup.name in err and "dup-issue-key" in err, f"候选菜单必须列全: {err}"
    assert task.read_bytes() == before[0] and dup.read_bytes() == before[1], "歧义判红必须零写入"


def test_wrap_key_issue_plan_addresses_all_bookkeep(tmp_path: Path, monkeypatch) -> None:
    """F8: kb.wrap 三形态先按 kind 命中目标, 再记账; 诱饵逐字节不变。"""
    mb, task, plan, issue, frozen = _build(tmp_path, monkeypatch)
    _rekey(task, "wrap-plan-bound-key")  # key 与 plan topic 脱钩: --plan 必须靠 plan 层命中
    key = task_yaml.read(task)["key"]
    slug = ISSUE_FILE_RE.match(issue.name).group("slug")
    plan_topic = html_meta(plan.read_text(encoding="utf-8"), "doc-topic") or TOPIC
    decoy = mb / "tasks" / "26-12-09-0011-wrap-decoy.yaml"
    # 诱饵故意占住更高优先的 key 层(= plan_topic); 若 kind 丢失成 auto/key 回退, 必命中诱饵并被逐字节断言判红
    task_yaml.write(decoy, task_yaml.new_document("wrap-decoy-view", key=plan_topic, moment=frozen))
    assert task_yaml.read(decoy)["key"] == plan_topic, "诱饵 key 必须等于 plan topic, 用于挡 auto/key 回退"
    decoy_before = decoy.read_bytes()
    wrap = _wrap()
    cases = (
        ("--key", key, "key", "显式 key 记账"),
        ("--issue", slug, "issue", "issue slug 记账"),
        ("--plan", plan_topic, "plan", "plan topic 记账"),
    )
    for flag, address, kind, did in cases:
        resolved = task_address.resolve_address(tmp_path, mb, address, kind=kind)
        assert resolved.state == "ok" and resolved.path == task and resolved.source == kind, resolved
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = wrap.main(["--root", str(tmp_path), "--mb-dir", str(mb), flag, address, "--did", did])
        assert rc == 0, err.getvalue()
        assert "已追加 kb.wrap" in out.getvalue(), out.getvalue()
        data = task_yaml.read(task)
        assert data["events"][-1]["command"] == "kb.wrap" and not data["events"][-1]["step"], data["events"][-1]
        assert data["events"][-1]["to"] == did
    assert decoy.read_bytes() == decoy_before, "kb.wrap 不得写错任务"


def test_multi_issue_requires_plan_or_adoption_gate(tmp_path: Path, monkeypatch) -> None:
    """P4 闸门 1: 多 issue 既无 plan 又无 adoption 判红; 退休去向不算认领, 两种正向形态与 plan 复绿。"""
    mb, task, _, _, frozen = _build(tmp_path, monkeypatch)
    _add_issue(tmp_path, mb, TOPIC, f"issue-{TOPIC}-extra")
    good = task_yaml.read(task)
    assert len(good["issues"]) > 1 and good["plan"].strip()
    assert _run_state(tmp_path, mb, "--check")[0] == 0, "双 issue 夹具本底必须绿"

    bad = dict(good)
    bad["plan"] = ""
    bad["events"] = []  # kb.new 自带的 adoption 事件也清掉, 造纯手改的红面
    _write_raw(task, bad)
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "多个绑定 issue" in err and "adoption" in err, err

    stamp = frozen.strftime(_timekit().TIME_FMT)
    # F1/F5: 退休/改派事件里也有 "adopted by <key>", 那是旧 task 的去向, 不能冒充当本 task 认领
    retired = dict(bad)
    retired["events"] = [
        {
            "time": stamp,
            "command": "kb.status",
            "step": "",
            "from": ", ".join(good["issues"]),
            "to": f"retired; issues[] cleared ({', '.join(good['issues'])}); adopted by {good['key']}",
        },
        {
            "time": stamp,
            "command": "kb.status",
            "step": "",
            "from": good["status"],
            "to": f"Dropped; adopted by {good['key']} (memory-bank/tasks/{task.name})",
        },
    ]
    _write_raw(task, retired)
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "多个绑定 issue" in err, f"退休/改派去向不得放行: {err}"

    # 正向形态 1: adopted by <key> (<path>)
    adopted = dict(bad)
    adopted["events"] = [
        {
            "time": stamp,
            "command": "kb.status",
            "step": "",
            "from": "",
            "to": f"adopted by {good['key']} (memory-bank/tasks/{task.name})",
        }
    ]
    _write_raw(task, adopted)
    assert _run_state(tmp_path, mb, "--check")[0] == 0, f"adoption 事件应放行: {err}"

    # F5: 正向形态 2: adopted issue <slug> by <key> (<path>)
    slug = ISSUE_FILE_RE.match(Path(good["issues"][0]).name).group("slug")
    adopted_issue = dict(bad)
    adopted_issue["events"] = [
        {
            "time": stamp,
            "command": "kb.status",
            "step": "",
            "from": good["key"],
            "to": f"adopted issue {slug} by {good['key']} (memory-bank/plans/adopt-{slug}.html)",
        }
    ]
    _write_raw(task, adopted_issue)
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 0, f"adopted issue ... by <key> 应放行: {err}"

    _write_raw(task, good)
    assert _run_state(tmp_path, mb, "--check")[0] == 0, "恢复 plan 复绿"


def test_dropped_task_skips_multi_issue_and_backref_gates(tmp_path: Path, monkeypatch) -> None:
    """F2/F4: Dropped 终态豁免闸门 1/2 —— 留着 plan + 多列 issue 且 issue 抹掉回指, --check 与单专题同绿 (闸门 3/反向断链见下面两条)。"""
    mb, task, _, _, frozen = _build(tmp_path, monkeypatch)
    extra = _add_issue(tmp_path, mb, TOPIC, f"issue-{TOPIC}-dropped-extra")
    good = task_yaml.read(task)
    assert len(good["issues"]) > 1 and good["plan"].strip()

    text = extra.read_text(encoding="utf-8")
    refs = html_meta(text, "doc-refs") or ""
    assert f"memory-bank/tasks/{task.name}" in refs
    extra.write_text(text.replace(f'content="{refs}"', 'content=""', 1), encoding="utf-8", newline="\n")
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "绑定 issue 未回指本 task" in err, f"非 Dropped 时闸门 2 必须真红: {err}"

    dropped = dict(good)
    dropped["status"] = "Dropped"
    dropped["events"] = [
        *good["events"],
        {
            "time": frozen.strftime(_timekit().TIME_FMT),
            "command": "kb.status",
            "step": "",
            "from": good["status"],
            "to": "Dropped",
        },
    ]
    _write_raw(task, dropped)
    assert task_yaml.verify_checksum(task_yaml.read(task)), "测试夹具必须配平 checksum"
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 0, f"Dropped 应豁免闸门 1/2: {err}"
    rc, _, err = _run_state(tmp_path, mb, "--check", TOPIC)
    assert rc == 0, f"单专题 --check 同样豁免: {err}"


def test_dropped_task_skips_plan_issue_subset_gate(tmp_path: Path, monkeypatch) -> None:
    """F4 红面补齐: 闸门 3 非 Dropped 因 plan 多列未绑定 issue 判红, Dropped 后全量/单专题复绿。"""
    mb, task, plan, _, frozen = _build(tmp_path, monkeypatch)
    extra = _add_issue(tmp_path, mb, TOPIC, f"issue-{TOPIC}-plan-dropped")
    good = task_yaml.read(task)
    extra_ref = f"memory-bank/issues/{extra.name}"
    plan_refs = html_meta(plan.read_text(encoding="utf-8"), "doc-refs") or ""
    assert extra_ref in plan_refs and extra_ref in good["issues"], "夹具需 plan/issue/task 三方已对齐"
    assert _run_state(tmp_path, mb, "--check")[0] == 0, "本底必须绿"

    # 移出 issues[] 但保留 issue 回指 + plan 列单 -> 闸门 3 的红面 (issue 已回指本 task)。
    bad = dict(good)
    bad["issues"] = [ref for ref in good["issues"] if ref != extra_ref]
    _write_raw(task, bad)
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "plan doc-refs 多列未绑定 issue" in err and extra.name in err, err
    rc, _, err = _run_state(tmp_path, mb, "--check", TOPIC)
    assert rc == 1 and "plan doc-refs 多列未绑定 issue" in err, f"单专题也必须触到闸门 3: {err}"

    # 同一份坏绑定置 Dropped: 闸门 3 的 `and status != "Dropped"` 必须放行。
    dropped = dict(bad)
    dropped["status"] = "Dropped"
    dropped["events"] = [
        *bad["events"],
        {
            "time": frozen.strftime(_timekit().TIME_FMT),
            "command": "kb.status",
            "step": "",
            "from": bad["status"],
            "to": "Dropped",
        },
    ]
    _write_raw(task, dropped)
    assert task_yaml.verify_checksum(task_yaml.read(task)), "Dropped 夹具 checksum 必须配平"
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 0, f"Dropped 应豁免闸门 3 (全量): {err}"
    rc, _, err = _run_state(tmp_path, mb, "--check", TOPIC)
    assert rc == 0, f"Dropped 应豁免闸门 3 (单专题): {err}"


def test_dropped_task_skips_reverse_backref_gate(tmp_path: Path, monkeypatch) -> None:
    """F4 红面补齐: 反向断链非 Dropped 判红, Dropped 后 --check 与 --check <topic> 同绿。"""
    mb, task, _, _, frozen = _build(tmp_path, monkeypatch)
    assert _run_state(tmp_path, mb, "--check")[0] == 0, "本底必须绿"
    foreign_root = tmp_path / "foreign"
    _, _, _, foreign_issue, _ = _build(foreign_root, monkeypatch, "foreign-topic")
    source = foreign_issue.read_text(encoding="utf-8")
    old_refs = html_meta(source, "doc-refs") or ""
    assert old_refs, "异根 issue 必须自带 doc-refs 才能改指"
    stray = mb / "issues" / foreign_issue.name
    target_ref = f"memory-bank/tasks/{task.name}"
    stray.write_text(
        source.replace(f'content="{old_refs}"', f'content="{target_ref}"', 1), encoding="utf-8", newline="\n"
    )

    # issue 单方面认领 task, task.issues[] 未列它 -> _issue_backref_problems 的反向断链红面。
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "反向断链" in err and stray.name in err, err
    rc, _, err = _run_state(tmp_path, mb, "--check", TOPIC)
    assert rc == 1 and "反向断链" in err, f"单专题也须扫跨文件反向闸门: {err}"

    # 同一份单向认领, task 置 Dropped -> 反向扫描跳过 (task_state.py:598)。
    good = task_yaml.read(task)
    dropped = dict(good)
    dropped["status"] = "Dropped"
    dropped["events"] = [
        *good["events"],
        {
            "time": frozen.strftime(_timekit().TIME_FMT),
            "command": "kb.status",
            "step": "",
            "from": good["status"],
            "to": "Dropped",
        },
    ]
    _write_raw(task, dropped)
    assert task_yaml.verify_checksum(task_yaml.read(task)), "Dropped 夹具 checksum 必须配平"
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 0, f"Dropped 应豁免反向断链 (全量): {err}"
    rc, _, err = _run_state(tmp_path, mb, "--check", TOPIC)
    assert rc == 0, f"Dropped 应豁免反向断链 (单专题): {err}"


def test_bound_issue_must_backref_task_in_check_one(tmp_path: Path, monkeypatch) -> None:
    """P4 闸门 2 正向: task.issues[] 的 issue 抹掉回指, 全量/单专题 --check 同红。"""
    mb, task, _, issue, _ = _build(tmp_path, monkeypatch)
    assert _run_state(tmp_path, mb, "--check")[0] == 0
    before = issue.read_bytes()
    text = before.decode("utf-8")
    refs = html_meta(text, "doc-refs") or ""
    assert refs and f"memory-bank/tasks/{task.name}" in refs, f"夹具缺 task 回指: {refs}"
    broken = text.replace(f'content="{refs}"', 'content=""', 1)
    assert broken != text
    issue.write_text(broken, encoding="utf-8", newline="\n")

    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "绑定 issue 未回指本 task" in err and issue.name in err, err
    rc, _, err = _run_state(tmp_path, mb, "--check", TOPIC)
    assert rc == 1 and "绑定 issue 未回指本 task" in err, f"单专题也必须抓正向断链: {err}"
    issue.write_bytes(before)
    assert _run_state(tmp_path, mb, "--check")[0] == 0, "还原 issue doc-refs 复绿"


def test_issue_backref_problems_catches_cross_file_gate(tmp_path: Path, monkeypatch) -> None:
    """P4 闸门 2 反向: issue 单方面认领 task 时跨文件判红, --check <topic> 也不漏。"""
    mb, task, _, _, _ = _build(tmp_path, monkeypatch)
    assert _run_state(tmp_path, mb, "--check")[0] == 0
    foreign_root = tmp_path / "foreign"
    _, _, _, foreign_issue, _ = _build(foreign_root, monkeypatch, "foreign-topic")
    source = foreign_issue.read_text(encoding="utf-8")
    old_refs = html_meta(source, "doc-refs") or ""
    assert old_refs, "异根 issue 必须自带 doc-refs 才能改指"
    stray = mb / "issues" / foreign_issue.name
    target_ref = f"memory-bank/tasks/{task.name}"
    stray.write_text(
        source.replace(f'content="{old_refs}"', f'content="{target_ref}"', 1), encoding="utf-8", newline="\n"
    )

    rc, _, err = _run_state(tmp_path, mb, "--check", TOPIC)
    assert rc == 1 and "绑定 issue 未回指本 task 的反向断链" in err and stray.name in err, err
    stray.write_text(source.replace(f'content="{old_refs}"', 'content=""', 1), encoding="utf-8", newline="\n")
    assert _run_state(tmp_path, mb, "--check")[0] == 0, "断开无主认领后复绿"


def test_plan_issue_refs_subset_gate(tmp_path: Path, monkeypatch) -> None:
    """P4 闸门 3: plan 列了没进 issues[] 的 issue 判红(回指与否同红), 补回绑定复绿。"""
    mb, task, plan, _, _ = _build(tmp_path, monkeypatch)
    extra = _add_issue(tmp_path, mb, TOPIC, f"issue-{TOPIC}-plan-extra")
    good = task_yaml.read(task)
    extra_ref = f"memory-bank/issues/{extra.name}"
    plan_refs = html_meta(plan.read_text(encoding="utf-8"), "doc-refs") or ""
    assert extra_ref in plan_refs and extra_ref in good["issues"], "夹具需 plan/issue/task 三方已对齐"
    assert _run_state(tmp_path, mb, "--check")[0] == 0

    bad = dict(good)
    bad["issues"] = [ref for ref in good["issues"] if ref != extra_ref]
    _write_raw(task, bad)
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "plan doc-refs 多列未绑定 issue" in err and extra.name in err, err

    # F3 红面: plan 单方面列的 issue 即使**没有**回指本 task 也必须判红 ——
    # 这正是计划点名的「建 plan 忘 --issues」失败模式 (issue 仍指原占位 task, 新 plan task 未绑定)。
    extra_before = extra.read_bytes()
    text = extra_before.decode("utf-8")
    refs = html_meta(text, "doc-refs") or ""
    assert f"memory-bank/tasks/{task.name}" in refs
    extra.write_text(text.replace(f'content="{refs}"', 'content=""', 1), encoding="utf-8", newline="\n")
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "plan doc-refs 多列未绑定 issue" in err and "--issues" in err, err
    extra.write_bytes(extra_before)

    _write_raw(task, good)
    assert _run_state(tmp_path, mb, "--check")[0] == 0, "补回 issues[] 复绿"


def test_plan_issue_refs_subset_gate_ignores_backref(tmp_path: Path, monkeypatch) -> None:
    """P4 闸门 3 红绿双验: 已绑定即放行(回指与否不管), 未绑定即使未回指也判红并指路 --issues。"""
    mb, task, plan, _, _ = _build(tmp_path, monkeypatch)
    extra = _add_issue(tmp_path, mb, TOPIC, f"issue-{TOPIC}-subset-nobackref")
    good = task_yaml.read(task)
    extra_ref = f"memory-bank/issues/{extra.name}"
    assert extra_ref in (html_meta(plan.read_text(encoding="utf-8"), "doc-refs") or "")
    assert extra_ref in good["issues"], "夹具需 plan/issue/task 三方已对齐"
    assert _run_state(tmp_path, mb, "--check")[0] == 0, "本底绿: plan refs 是 issues[] 子集且双向回指"

    # 绿面: issue 已进 issues[] 却抹掉回指 —— 闸门 3 不得因缺回指判红 (闸门 2 另管这条断链)。
    before = extra.read_bytes()
    text = before.decode("utf-8")
    refs = html_meta(text, "doc-refs") or ""
    assert f"memory-bank/tasks/{task.name}" in refs
    extra.write_text(text.replace(f'content="{refs}"', 'content=""', 1), encoding="utf-8", newline="\n")
    problems = _task_state()._check_one(task, tmp_path, mb)
    assert not any("plan doc-refs 多列未绑定 issue" in p for p in problems), f"已绑定即放行闸门 3: {problems}"
    assert any("绑定 issue 未回指本 task" in p for p in problems), "夹具须确实处于缺回指态 (由闸门 2 抓)"

    # 红面: 同一条未回指 issue 从 issues[] 移出 -> 闸门 3 必红且指路 --issues (全量/单专题同红)。
    bad = dict(good)
    bad["issues"] = [ref for ref in good["issues"] if ref != extra_ref]
    _write_raw(task, bad)
    rc, _, err = _run_state(tmp_path, mb, "--check")
    assert rc == 1 and "plan doc-refs 多列未绑定 issue" in err and "--issues" in err and extra.name in err, err
    rc, _, err = _run_state(tmp_path, mb, "--check", TOPIC)
    assert rc == 1 and "plan doc-refs 多列未绑定 issue" in err and "--issues" in err, f"单专题也必须红: {err}"

    extra.write_bytes(before)
    _write_raw(task, good)
    assert _run_state(tmp_path, mb, "--check")[0] == 0, "还原复绿"


# ------------------------------------------------ 命令成功静默 (计划 26-12-10-1112 §04 第 3 步)


def test_step_zero_value_hidden_by_default_show_zero_restores(tmp_path: Path, monkeypatch) -> None:
    """kb.step 可证伪判据: 默认零值行消失但 NEXT: 行动项必须仍在; 显式 --show-zero 恢复明细。"""
    _build(tmp_path, monkeypatch, "silent-step-topic")
    rc, out, err = _run_step(tmp_path, tmp_path / "memory-bank", "silent-step-topic", "scan", "done", "--evidence", "e")
    assert rc == 0, err
    assert "NEXT:" in out and "已记账" in out
    assert "剩余人工 0 项" not in out, "零值断言默认不上屏"

    mb = tmp_path / "memory-bank"
    rc2, out2, err2 = _run_step(tmp_path, mb, "silent-step-topic", "verify", "done", "--evidence", "e2", "--show-zero")
    assert rc2 == 0, err2
    assert "剩余人工 0 项(判断 0 · 条件 0 · 机械 0)" in out2, "--show-zero 恢复零值行"
    assert "NEXT:" in out2, "明细开关不得吞掉 NEXT"


def test_flip_status_zero_hidden_conditions_and_show_zero(tmp_path: Path, monkeypatch) -> None:
    """kb.status 可证伪判据: 全零值行默认隐藏; 【条件】与非 0 条件计数照旧; --show-zero 恢复明细。"""
    mb, _, plan, issue, _ = _build(tmp_path, monkeypatch, "silent-flip-topic")
    flip = _flip_status()
    plan_path = f"memory-bank/plans/{plan.name}"
    issue_path = f"memory-bank/issues/{issue.name}"

    rc, out, err = _run(flip, tmp_path, mb, [plan_path, "In Progress"])
    assert rc == 0, err
    assert "doc-status Open → In Progress" in out
    assert "剩余人工" not in out, "条件 0 的零值行默认隐藏"

    rc2, out2, err2 = _run(flip, tmp_path, mb, [plan_path, "Done"])
    assert rc2 == 0, err2
    assert "条件 1" in out2 and "【条件】" in out2, "非 0 条件计数与行动项必须可见"
    assert "剩余人工 0 项(判断 0 · 条件 1 · 机械 0)" in out2

    rc3, out3, err3 = _run(flip, tmp_path, mb, [issue_path, "In Progress", "--show-zero"])
    assert rc3 == 0, err3
    assert "剩余人工 0 项(判断 0 · 条件 0 · 机械 0)" in out3, "--show-zero 恢复全零值行"


def test_bump_doc_zero_hidden_optional_and_show_zero(tmp_path: Path, monkeypatch) -> None:
    """kb.bump 可证伪判据: 【判断】无 + 零值行默认隐藏, 【可选】必须保留; --show-zero 两条都恢复。"""
    mb, _, plan, _, _ = _build(tmp_path, monkeypatch, "silent-bump-topic")
    bump = _bump_doc()
    plan_path = f"memory-bank/plans/{plan.name}"

    rc, out, err = _run(bump, tmp_path, mb, [plan_path, "--note", "静默冒烟"])
    assert rc == 0, err
    assert "R1" in out and "【可选】" in out, "真实结果与可选行动项照旧"
    assert "剩余人工 0 项" not in out and "【判断】无" not in out, "两条零值行默认隐藏"

    rc2, out2, err2 = _run(bump, tmp_path, mb, [plan_path, "--note", "再改", "--show-zero"])
    assert rc2 == 0, err2
    assert "剩余人工 0 项(判断 0 · 条件 0 · 机械 0)" in out2 and "【判断】无" in out2
    assert "【可选】" in out2, "明细开关不得吞掉【可选】"


# -------------------------------------- kb.step --define 显式登记步骤 (计划 26-12-12-0713)


def _build_stepless(tmp_path: Path, monkeypatch, topic: str = TOPIC):
    """无步骤 task 夹具: task steps 为空 —— 状态机对这类 task 无合法 Done 通道 (26-12-12-0713 漏洞面)。

    kb.new plan 自 26-12-12-1538 起 --steps 必填, 不再产出空 steps; 夹具改走机器区 API
    建后清空 steps (write 重算 checksum), 精确复现存量空步骤 task 面, 供 --define 专项测试。
    """
    tk = _timekit()
    frozen = tk.now()
    monkeypatch.setattr(tk, "now", lambda: frozen)
    new_doc = _new_doc()
    base = [ROOT_KEY, str(tmp_path), MB_KEY]
    mb = _p2_fixture(tmp_path)
    assert new_doc.main([*base, str(mb), "plan", "--title", "无步骤冒烟", "--topic", topic, "--steps", "verify"]) == 0
    task = task_yaml.find_for_topic(mb, topic)
    assert task is not None, "P0 必须原子建同 topic task YAML"
    stepless = task_yaml.read(task)
    stepless["steps"] = []
    task_yaml.write(task, stepless)  # write() 内 document() 重算 checksum, kb.state --check 保持绿
    assert task_yaml.read(task)["steps"] == [], "夹具必须是无步骤 task"
    plan = next((mb / "plans").glob(f"*-plan-{topic}.html"))
    return mb, task, plan


def test_step_define_registers_step_and_cascades_done(tmp_path: Path, monkeypatch) -> None:
    """--define 一次登记即 done → task 自动 Done + plan 级联 Done; 无旗标未知步 rc=1 且逐字节不变。"""
    mb, task, plan = _build_stepless(tmp_path, monkeypatch)
    raw_before = task.read_bytes()

    # 红面: 无 --define 对未知步骤 rc=1, task 逐字节不变
    rc, out, err = _run_step(tmp_path, mb, TOPIC, "close", "done", "--evidence", "收口证据")
    assert rc == 1 and "无步骤" in err and "--define" in err, err
    assert task.read_bytes() == raw_before, "拒绝面必须零写盘"

    # 绿面: 带 --define 一次登记即 done → task 自动 Done, plan doc-status 级联 Done
    rc, out, err = _run_step(tmp_path, mb, TOPIC, "close", "done", "--evidence", "收口证据", "--define")
    assert rc == 0, err
    assert "已登记" in out and "status=Done" in out, out
    data = task_yaml.read(task)
    assert data["status"] == "Done"
    assert [(s["id"], s["state"], s["evidence"]) for s in data["steps"]] == [("close", "done", "收口证据")]
    last = data["events"][-1]
    assert last["command"] == "kb.step" and last["step"] == "close"
    assert last["from"] == "open" and last["to"] == "done", "登记事件 from 取词表内语义起点"
    assert html_meta(plan.read_text(encoding="utf-8"), "doc-status") == "Done", "plan 必须被级联"
    rc2, _, err2 = _run_state(tmp_path, mb, "--check", TOPIC)
    assert rc2 == 0, f"登记后 --check 必须绿: {err2}"


def test_step_define_validation_red_faces(tmp_path: Path, monkeypatch) -> None:
    """--define 不放松必填与词表: done 缺 evidence / blocked 缺 reason / 词表外 state 全 rc=1 零写盘。"""
    mb, task, plan = _build_stepless(tmp_path, monkeypatch)
    raw_before = task.read_bytes()

    rc, _, err = _run_step(tmp_path, mb, TOPIC, "close", "done", "--define")
    assert rc == 1 and "evidence" in err, err
    rc, _, err = _run_step(tmp_path, mb, TOPIC, "close", "blocked", "--define")
    assert rc == 1 and "reason" in err, err
    rc, _, err = _run_step(tmp_path, mb, TOPIC, "close", "dropped", "--define")
    assert rc == 1 and "词表" in err, err

    assert task.read_bytes() == raw_before, "三个红面都不得写盘"
    assert html_meta(plan.read_text(encoding="utf-8"), "doc-status") == "Open"


def test_step_define_blocked_green_path_and_terminal_rejects(tmp_path: Path, monkeypatch) -> None:
    """F3 两个组合面: --define blocked 绿路径(reason 必填照旧, task In Progress); --define 对终态任务拒登记。"""
    mb, task, plan = _build_stepless(tmp_path, monkeypatch)
    # blocked 绿路径: --define + --reason 登记即 blocked, task In Progress
    rc, out, err = _run_step(tmp_path, mb, TOPIC, "gate", "blocked", "--reason", "等上游", "--define")
    assert rc == 0, err
    data = task_yaml.read(task)
    assert data["status"] == "In Progress"
    assert [(s["id"], s["state"], s["evidence"]) for s in data["steps"]] == [("gate", "blocked", "等上游")]
    assert html_meta(plan.read_text(encoding="utf-8"), "doc-status") == "In Progress", "plan 被级联"

    # 清掉 blocked 步再登记 done → task Done; 之后 --define 拒登记(终态拒一切写入, 旗标不豁免)
    assert _run_step(tmp_path, mb, TOPIC, "gate", "done", "--evidence", "解除")[0] == 0
    rc2, _, err2 = _run_step(tmp_path, mb, TOPIC, "extra", "done", "--evidence", "补步", "--define")
    # 终态拒登记: task Done 后 --define 补步 rc=1, 旗标不豁免终态闸
    raw_before_terminal = task.read_bytes()
    rc2, _, err2 = _run_step(tmp_path, mb, TOPIC, "extra", "done", "--evidence", "补步", "--define")
    assert rc2 == 1 and "已自动 Done (终态)" in err2, err2
    assert task.read_bytes() == raw_before_terminal, "终态拒绝零写盘"
    rc3, _, err3 = _run_state(tmp_path, mb, "--check", TOPIC)
    assert rc3 == 0, f"blocked→done 后 --check 必须绿: {err3}"


def test_step_define_idempotent_and_existing_step_ignores_flag(tmp_path: Path, monkeypatch) -> None:
    """同 id 同状态重复登记幂等不写盘; 已存在步骤带 --define 走既有迁移校验, 旗标不绕过词表。

    注: 登记唯一 done 步会立即级联 Done, 而 Done 任务拒绝一切写入 (_reject_terminal,
    既有正确行为) —— 所以幂等与非法迁移面必须在 task 保持 In Progress 时验:
    先登记一个 open 步压住状态, 再对 done 步重复登记/非法重开。
    """
    mb, task, _ = _build_stepless(tmp_path, monkeypatch)
    # 先登记一个 open 步: 全 open 步不触发首步离开(task 仍 Open), 后续写入不被终态拒
    assert _run_step(tmp_path, mb, TOPIC, "gate", "open", "--define")[0] == 0
    # 登记第二个步为 done: 首步离开 open → In Progress, 全部未完不到 Done
    assert _run_step(tmp_path, mb, TOPIC, "close", "done", "--evidence", "第一次", "--define")[0] == 0
    data1 = task_yaml.read(task)
    assert data1["status"] == "In Progress"

    # 同 id 同状态重复登记 = 既有幂等路径, 不写盘不追加事件
    rc, out, err = _run_step(tmp_path, mb, TOPIC, "close", "done", "--evidence", "第二次", "--define")
    assert rc == 0 and "幂等" in out, out
    assert task_yaml.read(task) == data1, "同状态重复登记不得追加事件"

    # done 是步骤终态: 带旗标重开仍走既有非法迁移拒绝 (旗标不绕过词表)
    rc, _, err = _run_step(tmp_path, mb, TOPIC, "close", "open", "--define")
    assert rc == 1 and "非法迁移" in err, err
    assert task_yaml.read(task) == data1

    rc2, _, err2 = _run_state(tmp_path, mb, "--check", TOPIC)
    assert rc2 == 0, f"多步登记后 --check 必须绿: {err2}"
