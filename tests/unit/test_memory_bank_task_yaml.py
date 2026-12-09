"""test_memory_bank_task_yaml 测试计划: P0 机器区 task YAML (计划 26-12-01-2202)。

守什么: 新建计划/issue 必须原子留下可机检的 task 机器档案, 旧 .md 档案冻结可读。
schema / 步骤合并 / checksum 的单点在 memory-bank skill 的 `scripts/task_yaml.py`,
建件在 `new_doc.py`, 认领链双向校验在 `gen_doc_map.py`; 全部进程内 import, 不起子进程
(项目测试纪律)。时间戳一律由实现侧 timekit 派生, 断言不写死日期。

## 测试计划

- test_task_yaml_key_required_nonempty_and_derived: P0/I1 key 为独立身份字段; 缺省从 topic
  派生, 显式空/空白/缺字段 fail-fast; key 进 checksum; merge 不得静默改身份
- test_task_yaml_backfilled_key_document_validates: 存量 YAML 走 API 回填 key=topic 后重算
  checksum, read/verify 全绿, 手改 key 必红
- test_task_key_uniqueness_is_global_via_state_check: I6 全局唯一性由 kb.state --check 跨全库
  判红(不在 _check_one); 不重复时复绿
- test_task_yaml_schema_roundtrip_and_checksum: 十个字段齐; write/read 往返一致;
  verify_checksum 对正常件为真、对手改 step 为假; 非法状态(非 _common.TASK_STATUSES)、
  blocked 缺 reason、未知字段全 fail-fast (红绿双验: 证明绿不是恒绿)
- test_new_doc_plan_creates_task_yaml_with_steps: `kb.new plan --steps` 原子建同 topic
  task YAML(plan 字段回指计划, steps 按给定 id、provisional false), 计划 doc-refs 正向声明;
  gen_doc_map 主键/词表/认领链三检全绿
- test_new_doc_plan_merges_existing_issue_task_preserving_done_state: 先 issue 后 plan
  (同 topic 复用 task): verify 占位步骤已 done 时不被覆盖, 新步骤按 id 追加且不重复,
  steps_provisional 从 true 落 false, checksum 仍自洽
- test_new_doc_plan_no_task_writes_explicit_waiver: `--no-task "理由"` 不建 task 但把理由
  写进计划 meta doc-task-waiver 并打印显式说明; 空理由/与 --steps 同给全拒 (不静默跳过)
- test_new_doc_issue_creates_companion_task_and_bidirectional_refs: issue 出生即建 task
  (单个 verify 占位, steps_provisional true), issue 正向 doc-refs 指向 task, task 的
  issues 字段反向声明 issue; 删掉反向声明认领链判红、还原复绿
- test_new_doc_task_defaults_to_yaml_and_legacy_md_flag: `kb.new task` 默认新建 .yaml
  零 SLOT + 「机械 0」; `--legacy-md` 仍走冻结的 .md 模板; 双格式按 topic 查重,
  旧 .md 存在时不得再建同 slug .yaml
- test_gen_doc_map_reads_task_yaml_dual_format: 同一专题的存量 .md 与新 .yaml 双格式
  同时出现在 collect(); 双向认领链读入 task YAML 的 plan/issues 字段
- test_new_doc_issue_merges_existing_plan_task_preserving_real_steps: 先 plan 真步骤后同题 issue,
  steps_provisional 单调不翻回 true, 真步骤不被占位覆盖 (F8)
- test_task_yaml_merge_plan_uses_full_equality: merge 的 plan 字段按全等更新, 子串/超串不得被误判为已存在而漏更新 (F6)
- test_new_doc_refs_rejection_leaves_no_companion_task: --refs 非法在伴随 task 落盘前拒, 不留孤儿 (F1)
- test_new_doc_issue_backlinks_task_into_waived_plan: 后发 issue 声明 waived 计划时反向补 task 链 (F2/F4)
- test_new_doc_companion_refuses_legacy_md_topic: 同题冻结 .md 拒绝造第二机器源, 显式豁免仍可 (F3)
- test_gen_doc_map_bad_task_yaml_is_rc1_not_traceback: 坏 YAML 在 --check 报 rc=1 问题行不栈崩 (F7)
- test_new_doc_second_same_topic_plan_refuses_rebind: 同 topic 第二份 plan 不得重绑伴随 task,
  主件与 task 都零写入, 避免单向认领链 (F12)
- test_new_doc_rejects_yaml_refs_target: --refs 指向 task YAML 当场拒, 不把 **Refs:** 写坏机器档案 (F13)
- test_new_doc_family_flag_guards_fail_fast: --steps/--no-task/--legacy-md/.yaml task --refs 的跨族门禁
  逐条 rc=1 且不落件 (F14)
- test_new_doc_steps_reject_bad_ids_and_dedupe: 非法 step id 拒, 重复 id 按序去重落地 (F15)
- test_gen_doc_map_task_cardinality_red_green: P2 基数守卫 —— 一个 plan/issue 最多一个 task YAML ref;
  多声明 red、两条声明不一致分支 red、main --check rc=1, 豁免件/零 task ref 存量件 green; 还原复绿

P0 评审回归 (F1-F15): --refs 拒绝不留孤儿 task (F1); 后发 issue 对 waived 计划补回
task 反向声明 (F2/F4); 冻结 .md 同题拒绝造第二机器源 (F3); --no-task 空串与缺省分治 (F5);
plan 字段按全等更新, 子串/超串都不误判 (F6); 坏 YAML 与 bad_task 词表不栈崩 (F7);
先 plan 后 issue 的 steps_provisional 单调不翻回 (F8); unknown 字段 fail-fast (F9);
豁免理由含引号/尖括号时 meta 转义且解析值不变 (F10); plan 全等合并回归 (F11);
同 topic 第二 plan 不重绑 task (F12); --refs 拒 YAML 目标 (F13); 跨族参数门禁 (F14);
step id 校验与去重 (F15)
"""

from __future__ import annotations

import html
import io
import re
import sys
from contextlib import redirect_stderr, redirect_stdout
from datetime import timedelta
from pathlib import Path

from kb_test_support import SKILL_SCRIPTS, _gen_doc_map, _new_doc, _p2_fixture, _task_state

if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

import task_yaml  # noqa: E402
from _common import TASK_STATUSES, html_set_refs  # noqa: E402


def _run(mod, root: Path, mb: Path, argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(["--root", str(root), "--mb-dir", str(mb), *argv])
    return rc, out.getvalue(), err.getvalue()


def _chain_is_green(docmap, root: Path, mb: Path) -> None:
    items = docmap.collect(mb)
    assert docmap.check_topics(items) == 0
    assert docmap.check_topic_key_shape(items) == 0
    assert docmap.check_status_vocabulary(items) == 0
    assert docmap.check_claim_chain(items, root, mb) == []


def test_task_yaml_schema_roundtrip_and_checksum(tmp_path: Path) -> None:
    """十字段齐; 校验和只认机器区, 手改必红; 状态词表 reuse _common.TASK_STATUSES。"""
    doc = task_yaml.new_document(
        "docs-schema", issues=["memory-bank/issues/x.html"], steps=task_yaml.make_steps(["verify"])
    )
    assert tuple(doc) == task_yaml.SCHEMA_FIELDS, f"schema 单点是 SCHEMA_FIELDS: {tuple(doc)}"
    assert doc["status"] in TASK_STATUSES
    path = tmp_path / "26-12-01-docs-schema.yaml"
    task_yaml.write(path, doc)
    loaded = task_yaml.read(path)
    assert loaded == doc, "write/read 往返必须无损"
    assert task_yaml.verify_checksum(loaded), "新建件校验和必须自洽"

    tampered = dict(loaded)
    tampered["steps"] = [{**loaded["steps"][0], "state": "done", "evidence": "x"}]
    assert not task_yaml.verify_checksum(tampered), "手改 step 不改 checksum 必须红"

    bad = dict(doc)
    bad["status"] = "Doing"
    try:
        task_yaml.document(bad)
    except ValueError as exc:
        assert "TASK_STATUSES" in str(exc) or "status" in str(exc)
    else:
        raise AssertionError("词表外 archive status 必须 fail-fast")

    bad_step = dict(doc)
    bad_step["steps"] = [{"id": "verify", "state": "blocked", "evidence": "", "updated": ""}]
    try:
        task_yaml.document(bad_step)
    except ValueError as exc:
        assert "reason" in str(exc)
    else:
        raise AssertionError("blocked 缺 reason 必须 fail-fast")

    # F9: docstring 承诺「SCHEMA_FIELDS 之外的键全 fail-fast」—— 这里钉住 unknown 分支,
    # 否则该承诺只是纸面 (红绿双验的「红」面)。
    bad_unknown = dict(doc)
    bad_unknown["surprise_field"] = "x"
    try:
        task_yaml.document(bad_unknown)
    except ValueError as exc:
        assert "unknown field" in str(exc)
    else:
        raise AssertionError("SCHEMA_FIELDS 之外的键必须 fail-fast")


def test_task_yaml_key_required_nonempty_and_derived() -> None:
    """P0/I1: key 是 task 身份; 缺省从 topic 派生, 显式空值/缺字段 fail-fast。"""
    derived = task_yaml.new_document("docs-key-derived")
    assert derived["key"] == "docs-key-derived", "老调用点不传 key 时派生 topic, 但落地字段非空"
    explicit = task_yaml.new_document("docs-key-explicit", key="chosen-key")
    assert explicit["key"] == "chosen-key"
    assert task_yaml.compute_checksum(derived) != task_yaml.compute_checksum(explicit), "key 必须进 checksum"

    for label, key in (("缺失", None), ("空串", ""), ("纯空白", "   ")):
        bad = dict(derived)
        if key is None:
            del bad["key"]
        else:
            bad["key"] = key
        try:
            task_yaml.document(bad)
        except ValueError as exc:
            assert "key" in str(exc), f"{label} key 必须报 key 字段: {exc}"
        else:
            raise AssertionError(f"{label} key 必须 fail-fast")

    assert task_yaml.merge(derived, key=derived["key"]) == derived, "同 key 合并幂等"
    try:
        task_yaml.merge(derived, key="other-key")
    except ValueError as exc:
        assert "key mismatch" in str(exc)
    else:
        raise AssertionError("merge 不得静默改写 task 身份")


def test_task_yaml_backfilled_key_document_validates(tmp_path: Path) -> None:
    """§08 回填形态: 旧文档无 key -> 走 API 补 key=topic 并重算 checksum。"""
    legacy = task_yaml.new_document("docs-backfilled", steps=task_yaml.make_steps(["verify"]))
    del legacy["key"]
    legacy["checksum"] = ""
    legacy["key"] = legacy["topic"]
    path = tmp_path / "26-12-09-0000-docs-backfilled.yaml"
    task_yaml.write(path, legacy)
    loaded = task_yaml.read(path)
    assert loaded["key"] == "docs-backfilled"
    assert task_yaml.verify_checksum(loaded), "回填必须重算 checksum"
    tampered = dict(loaded)
    tampered["key"] = "different-key"
    assert not task_yaml.verify_checksum(tampered), "手改 key 不改 checksum 必红"


def test_task_key_uniqueness_is_global_via_state_check(tmp_path: Path) -> None:
    """I6: 跨全库 key 唯一性由 kb.state --check 判红, 单件体检不负责。"""
    mb = _p2_fixture(tmp_path)
    task_state = _task_state()

    def check() -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = task_state.main(["state", "--check", "--root", str(tmp_path), "--mb-dir", str(mb)])
        return rc, out.getvalue() + err.getvalue()

    first = mb / "tasks" / "26-12-09-0000-topic-a.yaml"
    second = mb / "tasks" / "26-12-09-0001-topic-b.yaml"
    task_yaml.write(first, task_yaml.new_document("topic-a", key="shared-key"))
    task_yaml.write(second, task_yaml.new_document("topic-b", key="shared-key"))
    rc, output = check()
    assert rc == 1 and "key 重复" in output, f"全局重复 key 必须判红: {output}"
    assert "topic-a.yaml" in output and "topic-b.yaml" in output, "重复诊断须列全两份路径"

    task_yaml.write(second, task_yaml.new_document("topic-b", key="unique-key"))
    rc, output = check()
    assert rc == 0, f"改回唯一 key 后必须复绿: {output}"


def test_new_doc_plan_creates_task_yaml_with_steps(tmp_path: Path) -> None:
    """plan 默认原子建 task; --steps 定义步骤; doc-refs 双向闭环机检绿。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)
    rc, out, err = _run(
        new_doc, tmp_path, mb, ["plan", "--title", "P0 计划", "--topic", "docs-p0-steps", "--steps", "scan,verify"]
    )
    assert rc == 0, err
    assert "机械 0" in out

    task_path = next((mb / "tasks").glob("*-docs-p0-steps.yaml"))
    data = task_yaml.read(task_path)
    assert [step["id"] for step in data["steps"]] == ["scan", "verify"]
    assert all(step["state"] == "open" for step in data["steps"])
    assert data["steps_provisional"] is False
    assert data["plan"].endswith("-plan-docs-p0-steps.html")
    assert task_yaml.verify_checksum(data)

    plan_path = next((mb / "plans").glob("*-plan-docs-p0-steps.html"))
    plan_rel = f"memory-bank/plans/{plan_path.name}"
    task_rel = f"memory-bank/tasks/{task_path.name}"
    assert task_rel in docmap._refs_of(plan_path), "计划必须正向声明 task"
    assert plan_rel in task_yaml.refs_of(data), "task 必须反向声明计划"
    _chain_is_green(docmap, tmp_path, mb)


def test_new_doc_plan_merges_existing_issue_task_preserving_done_state(tmp_path: Path) -> None:
    """issue 先建 placeholder; plan 后建按 id 合并, 已 done 步骤的 state/evidence/updated 零触碰。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)
    assert _run(
        new_doc,
        tmp_path,
        mb,
        ["issue", "p0-merge", "--type", "docs", "--title", "问题", "--summary", "简述", "--topic", "docs-p0-merge"],
    )[0] == 0
    task_path = next((mb / "tasks").glob("*-docs-p0-merge.yaml"))
    done = task_yaml.read(task_path)
    done["steps"][0].update({"state": "done", "evidence": "verified"})
    task_yaml.write(task_path, done)
    before = task_yaml.read(task_path)["steps"][0]

    rc, _, err = _run(
        new_doc, tmp_path, mb,
        ["plan", "--title", "计划", "--topic", "docs-p0-merge", "--steps", "verify,scan,implement"]
    )
    assert rc == 0, err
    merged = task_yaml.read(task_path)
    assert [step["id"] for step in merged["steps"]] == ["verify", "scan", "implement"], "按 id 幂等合并, 不重复 verify"
    assert merged["steps"][0] == before, "已 done 步骤不得被计划新定义覆盖"
    assert [step["state"] for step in merged["steps"][1:]] == ["open", "open"]
    assert merged["steps_provisional"] is False, "计划定义真步骤后 provisional 单调落 false"
    assert task_yaml.verify_checksum(merged), "合并后必须重算 checksum"
    assert len(list((mb / "tasks").glob("*-docs-p0-merge.yaml"))) == 1, "同 topic 只留一个机器源"
    _chain_is_green(docmap, tmp_path, mb)


def test_new_doc_issue_merges_existing_plan_task_preserving_real_steps(tmp_path: Path) -> None:
    """F8: 先 plan (真步骤, provisional false) 后同 topic issue, 不得被 verify 占位翻回 true。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["plan", "--title", "先行计划", "--topic", "docs-plan-first", "--steps", "scan,implement"],
    )
    assert rc == 0, err
    task_path = next((mb / "tasks").glob("*-docs-plan-first.yaml"))
    before = task_yaml.read(task_path)
    assert before["steps_provisional"] is False

    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["issue", "plan-first", "--type", "bug", "--title", "后发问题", "--summary", "简述", "--topic", "docs-plan-first"],
    )
    assert rc == 0, err
    merged = task_yaml.read(task_path)
    assert [s["id"] for s in merged["steps"]] == ["scan", "implement", "verify"]
    assert all(s["state"] == "open" for s in merged["steps"])
    assert merged["steps"][:2] == before["steps"], "真步骤的 state/evidence/updated 不被占位覆盖"
    assert merged["steps_provisional"] is False, "provisional 单调: False 不得被后来的 issue 翻回 True"
    assert task_yaml.verify_checksum(merged)
    assert len(list((mb / "tasks").glob("*-docs-plan-first.yaml"))) == 1
    _chain_is_green(docmap, tmp_path, mb)


def test_task_yaml_merge_plan_uses_full_equality() -> None:
    """F6: plan 字段是单值, 新旧不同就全量更新; 子串命中不得冒充相等。"""
    short = "memory-bank/plans/kb"
    long = "memory-bank/plans/kb-workstation.html"
    doc = task_yaml.new_document("docs-plan-equality", plan=short, steps=task_yaml.make_steps(["verify"]))

    grown = task_yaml.merge(doc, plan=long)
    assert grown["plan"] == long, "旧值是新值子串时必须更新 (否则 in 误判已存在)"
    assert task_yaml.verify_checksum(grown)

    shrunk = task_yaml.merge(grown, plan=short)
    assert shrunk["plan"] == short, "新值是旧值子串时也必须更新 (否则 in 误判已存在)"
    assert task_yaml.verify_checksum(shrunk)


def test_new_doc_plan_no_task_writes_explicit_waiver(tmp_path: Path) -> None:
    """显式豁免进 meta 并打印; 空理由与互斥参数 fail-fast。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    # F10: 理由含双引号/尖括号/& —— meta content 必须 quote=True 转义, 解析后值不变。
    reason = 'fix "quoted" <tag> & more'
    rc, out, err = _run(
        new_doc, tmp_path, mb, ["plan", "--title", "纯文档", "--topic", "docs-waived", "--no-task", reason]
    )
    assert rc == 0, err
    assert "doc-task-waiver" in out, "不得静默跳过, 必须打印豁免说明"
    assert not list((mb / "tasks").glob("*-docs-waived.yaml"))
    plan_path = next((mb / "plans").glob("*-plan-docs-waived.html"))
    plan_text = plan_path.read_text(encoding="utf-8")
    escaped = html.escape(reason, quote=True)
    assert f'name="doc-task-waiver" content="{escaped}"' in plan_text, "引号/尖括号/& 必须转义进 meta content"
    meta = re.search(r'<meta name="doc-task-waiver" content="([^"]*)">', plan_text)
    assert meta is not None and html.unescape(meta.group(1)) == reason, "转义后解析值必须不变"

    rc, _, err = _run(new_doc, tmp_path, mb, ["plan", "--title", "空理由", "--topic", "docs-bad", "--no-task", "   "])
    assert rc == 1 and "非空理由" in err
    # F5: 显式空串与未给两态分明 —— 不能因空串是假值就静默当「未豁免」放过去。
    rc, _, err = _run(new_doc, tmp_path, mb, ["plan", "--title", "空串", "--topic", "docs-bad3", "--no-task", ""])
    assert rc == 1 and "非空理由" in err
    assert not list((mb / "plans").glob("*-plan-docs-bad3.html")), "空串豁免不得落主件"
    rc, _, err = _run(
        new_doc, tmp_path, mb, ["plan", "--title", "冲突", "--topic", "docs-bad2", "--no-task", "x", "--steps", "a"]
    )
    assert rc == 1 and "互斥" in err
    # 豁免件无认领链出边: check_claim_chain 的 fail-closed 空库分支不适用这里。


def test_new_doc_issue_creates_companion_task_and_bidirectional_refs(tmp_path: Path) -> None:
    """issue 出生即建 task; 认领链双向; 删反向声明判红、还原复绿。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)
    rc, out, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["issue", "p0-chain", "--type", "bug", "--title", "缺陷", "--summary", "待查", "--topic", "docs-p0-chain"],
    )
    assert rc == 0, err
    assert "已建" in out
    task_path = next((mb / "tasks").glob("*-docs-p0-chain.yaml"))
    data = task_yaml.read(task_path)
    assert [step["id"] for step in data["steps"]] == ["verify"]
    assert data["steps_provisional"] is True
    issue_path = next((mb / "issues").glob("*-bug-p0-chain.html"))
    issue_rel = f"memory-bank/issues/{issue_path.name}"
    assert issue_rel in data["issues"]
    assert f"memory-bank/tasks/{task_path.name}" in docmap._refs_of(issue_path)
    assert issue_rel in task_yaml.refs_of(data)
    _chain_is_green(docmap, tmp_path, mb)

    # 红绿双验: 人工删掉 task 的 issues 反向声明 -> 认领链单向必须红
    broken = dict(data)
    broken["issues"] = []
    task_yaml.write(task_path, broken)
    problems = docmap.check_claim_chain(docmap.collect(mb), tmp_path, mb)
    assert any("反向声明" in p for p in problems), f"单向链必须判红: {problems}"
    task_yaml.write(task_path, data)
    assert docmap.check_claim_chain(docmap.collect(mb), tmp_path, mb) == [], "还原后必须复绿"


def test_new_doc_task_defaults_to_yaml_and_legacy_md_flag(tmp_path: Path) -> None:
    """新档案默认 YAML (零 SLOT); --legacy-md 走冻结模板; 双格式按 topic 查重。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    rc, out, err = _run(new_doc, tmp_path, mb, ["task", "--title", "新机器档案", "--topic", "docs-yaml-default"])
    assert rc == 0, err
    assert "机械 0" in out
    path = next((mb / "tasks").glob("*-docs-yaml-default.yaml"))
    data = task_yaml.read(path)
    assert data["topic"] == "docs-yaml-default"
    assert data["steps"] == [] and data["events"] == []
    assert task_yaml.verify_checksum(data)

    rc, _, err = _run(new_doc, tmp_path, mb, ["task", "--legacy-md", "--title", "存量格式", "--topic", "docs-legacy-md"])
    assert rc == 0, err
    legacy = next((mb / "tasks").glob("*-docs-legacy-md.md"))
    assert "**Status:**" in legacy.read_text(encoding="utf-8"), "旧模板冻结可读"

    rc, _, err = _run(new_doc, tmp_path, mb, ["task", "--title", "撞名", "--topic", "docs-legacy-md"])
    assert rc == 1 and "同专题档案已存在" in err, "旧 .md 存在时不得再建同 slug .yaml"


def test_gen_doc_map_reads_task_yaml_dual_format(tmp_path: Path) -> None:
    """存量 .md 与机器区 .yaml 同时可扫; YAML 的 plan/issues 字段进认领链读面。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)
    assert _run(new_doc, tmp_path, mb, ["task", "--legacy-md", "--title", "旧档案", "--topic", "docs-dual-md"])[0] == 0
    assert _run(new_doc, tmp_path, mb,
                ["plan", "--title", "双格式计划", "--topic", "docs-dual-yaml", "--steps", "verify"])[0] == 0
    items = docmap.collect(mb)
    topics = {item["topic"] for item in items if item["form"] == "task"}
    assert {"docs-dual-md", "docs-dual-yaml"} <= topics, f"双格式必须同时在专题视图: {topics}"
    yaml_item = next(item for item in items if item["topic"] == "docs-dual-yaml" and item["form"] == "task")
    assert yaml_item["status"] in TASK_STATUSES
    assert yaml_item["refs"], "YAML 的 plan 字段必须被读成认领链出边"
    _chain_is_green(docmap, tmp_path, mb)


def test_new_doc_refs_rejection_leaves_no_companion_task(tmp_path: Path) -> None:
    """F1: --refs 非法在伴随 task 落盘之前 fail-fast, 不留孤儿/被改写的机器源。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        [
            "plan", "--title", "坏引用", "--topic", "docs-bad-refs", "--steps", "scan", "--refs",
            "plans/does-not-exist.html"
        ],
    )
    assert rc == 1 and "refs 目标不存在" in err
    assert not list((mb / "tasks").glob("*-docs-bad-refs.yaml")), "拒绝运行不得写伴随 task"
    assert not list((mb / "plans").glob("*-plan-docs-bad-refs.html")), "拒绝运行不得写主件"

    # 已有 task 被并的场景: 非法 refs 不得改写它。
    assert _run(new_doc, tmp_path, mb,
                ["plan", "--title", "好引用", "--topic", "docs-keep-task", "--steps", "scan"])[0] == 0
    task_path = next((mb / "tasks").glob("*-docs-keep-task.yaml"))
    before = task_path.read_text(encoding="utf-8")
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        [
            "plan", "--title", "坏引用", "--topic", "docs-keep-task", "--steps", "later", "--refs",
            "plans/does-not-exist.html"
        ],
    )
    # 同题主件已存在 → 主件撞名先拒; 无论如何伴随 task 不得被改写。
    assert rc == 1 and task_path.read_text(encoding="utf-8") == before


def test_new_doc_issue_backlinks_task_into_waived_plan(tmp_path: Path) -> None:
    """F2/F4: 后发 issue 声明 waived 计划时, 该计划必须反向声明伴随 task, 认领链双向闭环。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)
    assert _run(
        new_doc, tmp_path, mb, ["plan", "--title", "豁免计划", "--topic", "docs-waived-linked", "--no-task", "prose only"]
    )[0] == 0
    assert not list((mb / "tasks").glob("*-docs-waived-linked.yaml"))

    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        [
            "issue", "waived-linked", "--type", "bug", "--title", "补链问题", "--summary", "简述", "--topic",
            "docs-waived-linked"
        ],
    )
    assert rc == 0, err
    task_path = next((mb / "tasks").glob("*-docs-waived-linked.yaml"))
    task_rel = f"memory-bank/tasks/{task_path.name}"
    plan_path = next((mb / "plans").glob("*-plan-docs-waived-linked.html"))
    assert task_rel in docmap._refs_of(plan_path), "waived 计划必须反向声明后发 task"
    data = task_yaml.read(task_path)
    assert data["plan"].endswith("-plan-docs-waived-linked.html")
    _chain_is_green(docmap, tmp_path, mb)


def test_new_doc_companion_refuses_legacy_md_topic(tmp_path: Path) -> None:
    """F3: 同 topic 已有冻结 .md 档案时, 建 plan 不得再造第二个机器源。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    assert _run(new_doc, tmp_path, mb, ["task", "--legacy-md", "--title", "冻结档案", "--topic", "docs-frozen-md"])[0] == 0
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["plan", "--title", "撞冻结题", "--topic", "docs-frozen-md", "--steps", "scan"],
    )
    assert rc == 1 and "第二个机器源" in err
    assert not list((mb / "tasks").glob("*-docs-frozen-md.yaml"))
    # 显式豁免仍可建计划 (不触碰冻结档案)。
    assert _run(
        new_doc, tmp_path, mb, ["plan", "--title", "豁免", "--topic", "docs-frozen-md", "--no-task", "legacy owned"]
    )[0] == 0


def test_gen_doc_map_bad_task_yaml_is_rc1_not_traceback(tmp_path: Path, monkeypatch) -> None:
    """F7: 手改坏 task YAML 在 --check 里是清晰 rc=1 问题行, 不是 traceback。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)
    assert _run(new_doc, tmp_path, mb, ["plan", "--title", "绿底", "--topic", "docs-bad-yaml", "--steps", "scan"])[0] == 0
    bad_path = next((mb / "tasks").glob("*-docs-bad-yaml.yaml"))
    # 词表外 status: read() 抛 ValueError, read_lenient 仍让状态词表分支可见。
    bad_path.write_text(
        "topic: docs-bad-yaml\nplan: ''\nissues: []\nstatus: Doing\n"
        "steps_provisional: false\nsteps: []\nevents: []\nhold: ''\nchecksum: stale\n",
        encoding="utf-8",
        newline="\n",
    )

    problems: list[str] = []
    items = docmap.collect(mb, problems)
    assert any("task YAML 校验失败" in p for p in problems)
    assert any(i["link"].endswith(".yaml") and i["status"] == "Doing" for i in items), "宽松读入保留坏 status"
    monkeypatch.setattr(sys, "argv", ["gen_doc_map.py", "--root", str(tmp_path), "--mb-dir", str(mb), "--check"])
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = docmap.main()
    assert rc == 1
    assert "task YAML 校验失败" in err.getvalue()
    assert "Traceback" not in err.getvalue(), "闸门只报清晰问题行, 不崩栈"


def test_new_doc_second_same_topic_plan_refuses_rebind(tmp_path: Path, monkeypatch) -> None:
    """F12: 同 topic 第二份 plan 不得把共享 task 的 plan 绑定改掉, 拒绝在主件落盘之前发生。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    first = new_doc.timekit.now()
    monkeypatch.setattr(new_doc.timekit, "now", lambda: first)
    rc, _, err = _run(
        new_doc, tmp_path, mb, ["plan", "--title", "首份计划", "--topic", "docs-two-plans", "--steps", "scan"]
    )
    assert rc == 0, err
    task_path = next((mb / "tasks").glob("*-docs-two-plans.yaml"))
    before = task_path.read_text(encoding="utf-8")
    plans_before = list((mb / "plans").glob("*-plan-docs-two-plans.html"))

    monkeypatch.setattr(new_doc.timekit, "now", lambda: first + timedelta(days=1))
    rc, _, err = _run(
        new_doc, tmp_path, mb, ["plan", "--title", "第二份计划", "--topic", "docs-two-plans", "--steps", "verify"]
    )
    assert rc == 1 and "已绑定另一个计划" in err
    assert task_path.read_text(encoding="utf-8") == before, "拒绝运行不得改写伴随 task"
    assert list((mb / "plans").glob("*-plan-docs-two-plans.html")) == plans_before, "拒绝运行不得落第二份主件"


def test_new_doc_rejects_yaml_refs_target(tmp_path: Path) -> None:
    """F13: --refs 指向 task YAML 当场拒, 不能把 md 的 **Refs:** 行写进机器档案。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    rc, _, err = _run(new_doc, tmp_path, mb, ["task", "--title", "链靶", "--topic", "docs-yaml-ref-target"])
    assert rc == 0, err
    target = next((mb / "tasks").glob("*-docs-yaml-ref-target.yaml"))
    before = target.read_text(encoding="utf-8")

    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        [
            "plan",
            "--title",
            "坏链",
            "--topic",
            "docs-yaml-ref-source",
            "--steps",
            "scan",
            "--refs",
            f"memory-bank/tasks/{target.name}",
        ],
    )
    assert rc == 1 and "refs 目标不能是 task YAML" in err
    assert target.read_text(encoding="utf-8") == before, "YAML 靶档案不得被写入 **Refs:**"
    assert not list((mb / "plans").glob("*-plan-docs-yaml-ref-source.html"))


def test_new_doc_family_flag_guards_fail_fast(tmp_path: Path) -> None:
    """F14: 跨族参数门禁逐条 rc=1 且不落件; --no-task 显式空串另有专项用例。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    cases = [
        (
            ["issue", "steps-on-issue", "--type", "bug", "--title", "x", "--summary", "y", "--steps",
             "scan"], "--steps 仅 plan 族可用"
        ),
        (["task", "--title", "x", "--topic", "docs-steps-on-task", "--steps", "scan"], "--steps 仅 plan 族可用"),
        (
            ["issue", "waiver-on-issue", "--type", "bug", "--title", "x", "--summary", "y", "--no-task",
             "x"], "--no-task 仅 plan 族可用"
        ),
        (["task", "--title", "x", "--topic", "docs-waiver-on-task", "--no-task", "x"], "--no-task 仅 plan 族可用"),
        (["plan", "--title", "x", "--topic", "docs-legacy-on-plan", "--legacy-md"], "--legacy-md 仅 task 族可用"),
    ]
    for argv, expected in cases:
        rc, _, err = _run(new_doc, tmp_path, mb, argv)
        assert rc == 1 and expected in err, f"{argv}: {err}"

    rc, _, err = _run(new_doc, tmp_path, mb, ["task", "--legacy-md", "--title", "链靶", "--topic", "docs-ref-target"])
    assert rc == 0, err
    target = next((mb / "tasks").glob("*-docs-ref-target.md"))
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["task", "--title", "x", "--topic", "docs-refs-on-yaml-task", "--refs", f"memory-bank/tasks/{target.name}"],
    )
    assert rc == 1 and "--refs 不适用于 .yaml task 档案" in err
    assert not list((mb / "tasks").glob("*-docs-refs-on-yaml-task.yaml"))


def test_new_doc_steps_reject_bad_ids_and_dedupe(tmp_path: Path) -> None:
    """F15: 非法 step id fail-fast; 重复 id 去重且按首次出现顺序落地。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["plan", "--title", "坏步骤", "--topic", "docs-step-bad", "--steps", "BadId,ok_id"],
    )
    assert rc == 1 and "只接受英文小写" in err
    assert not list((mb / "tasks").glob("*-docs-step-bad.yaml"))

    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["plan", "--title", "去重", "--topic", "docs-step-dedupe", "--steps", "scan,scan,verify"],
    )
    assert rc == 0, err
    task_path = next((mb / "tasks").glob("*-docs-step-dedupe.yaml"))
    assert [step["id"] for step in task_yaml.read(task_path)["steps"]] == ["scan", "verify"]


def test_gen_doc_map_task_cardinality_red_green(tmp_path: Path, monkeypatch) -> None:
    """P2 基数守卫红绿双验: 多 task ref / 两条声明不一致分支 / main --check rc=1; 还原复绿。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)

    def problems() -> list[str]:
        return docmap.check_task_cardinality(docmap.collect(mb), tmp_path, mb)

    def main_rc() -> tuple[int, str]:
        monkeypatch.setattr(sys, "argv", ["gen_doc_map.py", "--root", str(tmp_path), "--mb-dir", str(mb), "--check"])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = docmap.main()
        return rc, out.getvalue() + err.getvalue()

    assert _run(new_doc, tmp_path, mb,
                ["plan", "--title", "基数计划", "--topic", "docs-cardinality", "--steps", "scan"])[0] == 0
    task_path = next((mb / "tasks").glob("*-docs-cardinality.yaml"))
    original_data = task_yaml.read(task_path)
    plan_path = next((mb / "plans").glob("*-plan-docs-cardinality.html"))
    assert problems() == [], f"一 plan 一 task 必须绿: {problems()}"

    # 显式豁免的计划零 task ref: 不算缺声明 (存量 .md ref 同样不在基数面内)。
    assert _run(
        new_doc, tmp_path, mb,
        ["plan", "--title", "豁免", "--topic", "docs-cardinality-waived", "--no-task", "prose only"]
    )[0] == 0
    waived_plan = next((mb / "plans").glob("*-plan-docs-cardinality-waived.html"))
    assert "doc-task-waiver" in waived_plan.read_text(encoding="utf-8")
    assert problems() == [], f"豁免件零 task ref 必须绿: {problems()}"

    # 红面 1: 给同一 plan 再声明一份 task YAML —— 一个 topic 恰一机器源。
    assert _run(new_doc, tmp_path, mb, ["task", "--title", "额外 task", "--topic", "docs-cardinality-extra"])[0] == 0
    extra = next((mb / "tasks").glob("*-docs-cardinality-extra.yaml"))
    original = plan_path.read_text(encoding="utf-8")
    plan_path.write_text(html_set_refs(original, f"memory-bank/tasks/{extra.name}"), encoding="utf-8", newline="\n")
    red = problems()
    assert any("最多声明一个 task YAML" in p for p in red), f"多 task ref 必须判红: {red}"
    plan_path.write_text(original, encoding="utf-8", newline="\n")
    assert problems() == [], f"还原后必须复绿: {problems()}"

    # 红面 2: task YAML 的 plan 回指被抹掉 —— 与 plan 声明不一致 (反向检查)。
    data = dict(original_data)
    data["plan"] = ""
    task_yaml.write(task_path, data)
    red = problems()
    assert any("未回指本件" in p for p in red), f"YAML 声明不一致必须判红: {red}"
    task_yaml.write(task_path, original_data)

    # 红面 3: task 声明了豁免计划, 但该计划没有声明任何 task YAML (declared_task is None 分支)。
    data = dict(original_data)
    data["plan"] = f"memory-bank/plans/{waived_plan.name}"
    task_yaml.write(task_path, data)
    red = problems()
    assert any("未声明本 task" in p for p in red), f"零声明计划必须判红: {red}"

    # 红面 4: task 声明的计划绑定到另一个 task (declared_task != task_rel 分支)。
    assert _run(
        new_doc, tmp_path, mb, ["plan", "--title", "另一计划", "--topic", "docs-cardinality-two", "--steps", "scan"]
    )[0] == 0
    plan2 = next((mb / "plans").glob("*-plan-docs-cardinality-two.html"))
    data = dict(original_data)
    data["plan"] = f"memory-bank/plans/{plan2.name}"
    task_yaml.write(task_path, data)
    red = problems()
    assert any("基数冲突" in p for p in red), f"跨 task 声明必须判红: {red}"

    # main --check 必须把基数问题升到 rc=1 (不能只活在函数层)。
    rc, output = main_rc()
    assert rc == 1 and "机器区认领链基数不闭环" in output, f"--check 必须判红: {output}"

    # 还原: 函数层与 CLI 层同时复绿。
    task_yaml.write(task_path, original_data)
    assert problems() == [], f"还原后必须复绿: {problems()}"
    rc, output = main_rc()
    assert rc == 0 and "机器区基数 OK" in output, f"--check 还原后必须复绿: {output}"
