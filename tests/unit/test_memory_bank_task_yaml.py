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
- test_new_doc_issue_task_is_independent_of_same_topic_plan: 先 issue 后 plan (同 topic),
  issue 的 verify 占位 task 与 plan 的真步骤 task 各自独立, done 步骤不被计划覆盖
  (I1/I2 改写旧「同 topic 按 step id 合并」用例)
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
- test_new_doc_issue_after_plan_keeps_own_task: 先 plan 真步骤后同题 issue, issue 自建 key=slug
  的占位 task, plan 的 steps/steps_provisional 不受影响 (改写旧 F8 合并用例)
- test_new_doc_same_topic_issues_create_distinct_tasks: 同 doc-topic 连建 5 条 issue => 5 份
  key=slug 的独立 task, 输出含 task key / NEXT (I2/§07)
- test_new_doc_plan_issues_adopts_placeholders_and_retires: plan --issues 显式收编两份全 open
  占位 task -> 一份合并 task + 原占位 Dropped/清 issues + issue doc-refs 改指 + adoption 事件 (I3/D6)
- test_new_doc_plan_issues_rejects_non_placeholder_zero_writes: done/真步骤 issue task 拒收,
  rc=1 且所有文件逐字节不变 (D6 零写入)
- test_new_doc_key_collision_is_rc1_no_writes: issue 撞已有 task key / task --key 撞车均 rc=1,
  提示用 --issues 收编或换 topic
- test_new_doc_task_from_issue_and_task_key_adoption: --from-issue 认领历史 issue 补双向链;
  issue --task-key 显式挂到已有 task 并写 adoption 事件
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
- test_new_doc_adoption_next_uses_real_open_step: 显式认领已有 task 时 NEXT 用真实首个 open 步, 无步则省略并提示补步骤
- test_new_doc_companion_checks_legacy_md_by_key_and_view_topic: 伴随 task 预检按 key 与 view_topic 双查冻结 .md, 防第二机器源
- test_new_doc_issue_task_key_rejects_tampered_task_before_write: issue --task-key 挂靠前先只读校验 task, 手改坏档在主件落盘前 rc=1
- test_new_doc_plan_task_key_is_honored: plan --task-key 显式指定伴随 task key, 输出 task key 同步 (B2 rereview)
- test_new_doc_task_from_issue_backlinks_issue_doc_refs: task --from-issue 认领后在 issue doc-refs 反向声明新 task, 换文件名也不丢链 (B2 rereview)
- test_new_doc_issue_task_key_rejects_plan_conflict_zero_writes: issue --task-key 挂靠 task 的 plan 与 issue 关联 plan 冲突时 rc=1 且逐字节零写入 (B2 rereview)
- test_gen_doc_map_task_cardinality_red_green: P2 基数守卫 —— 一个 plan/issue 最多一个 task YAML ref;
  多声明 red、两条声明不一致分支 red、main --check rc=1, 豁免件/零 task ref 存量件 green; 还原复绿
- test_new_doc_task_legacy_md_rejects_key_and_from_issue_zero_writes: task --legacy-md 带 --key/--from-issue
  当场 rc=1 (只认机器区 task), 零写入
- test_new_doc_task_from_issue_adoption_prints_real_existing_task_path: --from-issue 认领既有 task 时
  「已建」行与 adoption 事件都指真实既有 YAML, 非时间戳幽灵路径
- test_new_doc_task_from_issue_rejects_duplicate_owner_zero_writes: issue 已被 plan --issues 收编到别的
  key 的 task, --from-issue 不得再造第二份认领, rc=1 零写入并指路复用原 task (B2 r4)
- test_new_doc_plan_task_key_refuses_frozen_md_by_view_topic: plan --task-key 预检按 view_topic 双查冻结
  .md, 防 topic 命名的 .md 与 key 命名的 .yaml 双源 (B2 r4/F3)
- test_new_doc_no_task_and_task_key_are_mutually_exclusive: --no-task 与 --task-key 互斥 fail-fast 零写入
  (B2 r4)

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


def _new_issue(new_doc, tmp_path: Path, mb: Path, slug: str, topic: str, *, doc_type: str = "bug"):
    return _run(
        new_doc,
        tmp_path,
        mb,
        ["issue", slug, "--type", doc_type, "--title", slug, "--summary", "简述", "--topic", topic],
    )


def _state_check(tmp_path: Path, mb: Path) -> tuple[int, str]:
    task_state = _task_state()
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = task_state.main(["state", "--check", "--root", str(tmp_path), "--mb-dir", str(mb)])
    return rc, out.getvalue() + err.getvalue()


def _snapshot(root: Path) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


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


def test_new_doc_plan_task_key_is_honored(tmp_path: Path) -> None:
    """B2 rereview: plan --task-key 覆盖「身份固定 topic」的缺省, 输出与 YAML 同用该 key。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    rc, out, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["plan", "--title", "显式 key", "--topic", "docs-task-key-topic", "--steps", "scan", "--task-key", "chosen-key"],
    )
    assert rc == 0, err
    assert "task key: chosen-key" in out, out
    assert "task key: docs-task-key-topic" not in out, out
    task_path = next((mb / "tasks").glob("*-chosen-key.yaml"))
    assert task_yaml.read(task_path)["key"] == "chosen-key"
    assert not list((mb / "tasks").glob("*-docs-task-key-topic.yaml")), "key 不再被 topic 覆盖"


def test_new_doc_issue_task_is_independent_of_same_topic_plan(tmp_path: Path) -> None:
    """I1/I2: 同 topic 的 issue 占位 task 与 plan 真步骤 task 各自独立, done 步骤不被覆盖。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)
    rc, _, err = _new_issue(new_doc, tmp_path, mb, "p0-merge", "docs-p0-merge")
    assert rc == 0, err
    issue_task = next((mb / "tasks").glob("*-p0-merge.yaml"))
    done = task_yaml.read(issue_task)
    done["steps"][0].update({"state": "done", "evidence": "verified"})
    task_yaml.write(issue_task, done)
    before = done["steps"][0]

    rc, _, err = _run(
        new_doc, tmp_path, mb,
        ["plan", "--title", "计划", "--topic", "docs-p0-merge", "--steps", "verify,scan,implement"]
    )
    assert rc == 0, err
    plan_task = next((mb / "tasks").glob("*-docs-p0-merge.yaml"))
    assert task_yaml.read(issue_task)["steps"][0] == before, "issue 的 done 步骤与独立 task 零触碰"
    plan_data = task_yaml.read(plan_task)
    assert plan_data["key"] == "docs-p0-merge"
    assert [step["id"] for step in plan_data["steps"]] == ["verify", "scan", "implement"]
    assert plan_data["steps_provisional"] is False
    assert plan_data["issues"] == [], "无 --issues 的 plan 不吞同 topic issue"
    assert len(list((mb / "tasks").glob("*.yaml"))) == 2
    _chain_is_green(docmap, tmp_path, mb)


def test_new_doc_issue_after_plan_keeps_own_task(tmp_path: Path) -> None:
    """I1/I2: 先 plan 真步骤后同 topic issue, issue 自建 key=slug task, plan 步骤不被占位改写。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["plan", "--title", "先行计划", "--topic", "docs-plan-first", "--steps", "scan,implement"],
    )
    assert rc == 0, err
    plan_task = next((mb / "tasks").glob("*-docs-plan-first.yaml"))
    before = task_yaml.read(plan_task)

    rc, out, err = _new_issue(new_doc, tmp_path, mb, "plan-first", "docs-plan-first")
    assert rc == 0, err
    assert "task key: plan-first" in out and "NEXT:" in out
    issue_task = next(path for path in (mb / "tasks").glob("*.yaml") if task_yaml.read(path)["key"] == "plan-first")
    own = task_yaml.read(issue_task)
    assert own["key"] == "plan-first" and own["steps_provisional"] is True
    assert [s["id"] for s in own["steps"]] == ["verify"]
    assert task_yaml.read(plan_task) == before, "plan task 的 steps/provisional 不受后发 issue 影响"
    assert len(list((mb / "tasks").glob("*.yaml"))) == 2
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
    task_path = next((mb / "tasks").glob("*-p0-chain.yaml"))
    data = task_yaml.read(task_path)
    assert data["key"] == "p0-chain"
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
    # B5b: 同题 issue 自带 key=slug 的独立 task, docmap 段要显 key 与绑定 slug。
    assert _new_issue(new_doc, tmp_path, mb, "docs-dual-issue", "docs-dual-issue-topic")[0] == 0
    items = docmap.collect(mb)
    topics = {item["topic"] for item in items if item["form"] == "task"}
    assert {"docs-dual-md", "docs-dual-yaml"} <= topics, f"双格式必须同时在专题视图: {topics}"
    yaml_item = next(item for item in items if item["topic"] == "docs-dual-yaml" and item["form"] == "task")
    assert yaml_item["status"] in TASK_STATUSES
    assert yaml_item["refs"], "YAML 的 plan 字段必须被读成认领链出边"
    issue_item = next(item for item in items if item["form"] == "task" and item.get("key") == "docs-dual-issue")
    seg = docmap._segments([issue_item])
    assert f"key={issue_item['key']} issues=docs-dual-issue" in seg, f"task 段缺 key/slug: {seg}"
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
    task_path = next((mb / "tasks").glob("*-waived-linked.yaml"))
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
        # B2: --issues / --key / --from-issue / --task-key 的跨族与互斥门禁逐条钉住。
        (
            ["issue", "issues-on-issue", "--type", "bug", "--title", "x", "--summary", "y", "--issues", "x"],
            "--issues 仅 plan 族可用",
        ),
        (["task", "--title", "x", "--topic", "docs-issues-on-task", "--issues", "x"], "--issues 仅 plan 族可用"),
        (
            ["plan", "--title", "x", "--topic", "docs-waiver-issues", "--no-task", "why", "--issues", "x"],
            "--no-task 与 --issues 互斥",
        ),
        (["plan", "--title", "x", "--topic", "docs-key-on-plan", "--key", "k"], "--key 仅 task 族可用"),
        (
            ["issue", "key-on-issue", "--type", "bug", "--title", "x", "--summary", "y", "--key", "k"],
            "--key 仅 task 族可用",
        ),
        (["plan", "--title", "x", "--topic", "docs-from-on-plan", "--from-issue", "x"], "--from-issue 仅 task 族可用"),
        (
            ["issue", "from-on-issue", "--type", "bug", "--title", "x", "--summary", "y", "--from-issue", "x"],
            "--from-issue 仅 task 族可用",
        ),
        (
            ["task", "--title", "x", "--topic", "docs-key-from", "--key", "k", "--from-issue", "x"],
            "--key 与 --from-issue 互斥",
        ),
        (["task", "--title", "x", "--topic", "docs-tk-on-task", "--task-key", "k"], "--task-key 仅 issue/plan 族可用"),
        (
            ["plan", "--title", "x", "--topic", "docs-tk-issues", "--task-key", "k", "--issues", "x"],
            "--task-key 与 --issues 互斥",
        ),
        (["task", "--title", "x", "--topic", "docs-bad-key", "--key", "BadKey"], "必须是 kebab"),
        (
            ["issue", "bad-tk", "--type", "bug", "--title", "x", "--summary", "y", "--task-key", "Bad_Key"],
            "必须是 kebab",
        ),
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


def test_new_doc_same_topic_issues_create_distinct_tasks(tmp_path: Path) -> None:
    """I2/§07: 同 topic 连建 5 条 issue => 5 份 key=slug 独立 task, 输出带 key/NEXT。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)
    slugs = [f"same-topic-{idx}" for idx in range(5)]
    for slug in slugs:
        rc, out, err = _new_issue(new_doc, tmp_path, mb, slug, "docs-same-topic")
        assert rc == 0, err
        assert f"task key: {slug}" in out, f"§07 必须直接打 key: {out}"
        assert "NEXT: commands run kb.step -- " in out

    paths = sorted((mb / "tasks").glob("*.yaml"))
    assert len(paths) == 5, "同 topic 不得按 topic 合并"
    assert sorted(task_yaml.read(path)["key"] for path in paths) == sorted(slugs)
    for slug in slugs:
        issue_path = next((mb / "issues").glob(f"*-bug-{slug}.html"))
        issue_rel = f"memory-bank/issues/{issue_path.name}"
        data = next(task_yaml.read(path) for path in paths if task_yaml.read(path)["key"] == slug)
        assert data["issues"] == [issue_rel]
        assert data["steps_provisional"] is True
        assert [step["id"] for step in data["steps"]] == ["verify"]
        assert task_yaml.verify_checksum(data)
    _chain_is_green(docmap, tmp_path, mb)


def test_new_doc_plan_issues_adopts_placeholders_and_retires(tmp_path: Path) -> None:
    """I3/D6: plan --issues 收编全 open 占位 task, 原占位 Dropped/清 issues, issue 改指新 task。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)
    for slug in ("adopt-a", "adopt-b", "adopt-c"):
        assert _new_issue(new_doc, tmp_path, mb, slug, "docs-adopt")[0] == 0
    old_paths = {slug: next((mb / "tasks").glob(f"*-{slug}.yaml")) for slug in ("adopt-a", "adopt-b", "adopt-c")}
    old_tasks = {slug: task_yaml.read(path) for slug, path in old_paths.items()}

    rc, out, err = _run(
        new_doc,
        tmp_path,
        mb,
        [
            "plan", "--title", "收编计划", "--topic", "docs-adopt", "--steps", "scan,verify", "--issues",
            "adopt-a,adopt-b,adopt-a"
        ],  # 重复 slug 必须 dedup: 只收编一次
    )
    assert rc == 0, err
    assert "已收编 issue: adopt-a, adopt-b" in out, "重复 slug 不得出现第二次收编"
    assert "已退休占位 task:" in out and "task key: docs-adopt" in out
    assert 'NEXT: commands run kb.step -- docs-adopt scan done --evidence "..."' in out, \
        "NEXT 必须是可执行全串 (key + 第一步 + --evidence), 不只是前缀"

    active = [path for path in (mb / "tasks").glob("*.yaml") if task_yaml.read(path)["status"] != "Dropped"]
    assert sorted(task_yaml.read(path)["key"] for path in active) == ["adopt-c", "docs-adopt"]
    task_path = next(path for path in active if task_yaml.read(path)["key"] == "docs-adopt")
    task_rel = f"memory-bank/tasks/{task_path.name}"
    data = task_yaml.read(task_path)
    assert data["key"] == "docs-adopt"
    assert [step["id"] for step in data["steps"]] == ["scan", "verify"]
    assert data["issues"] == [old_tasks[slug]["issues"][0] for slug in ("adopt-a", "adopt-b")]
    assert sum("adopted issue" in event["to"] for event in data["events"]) == 2
    assert data["plan"].endswith("-plan-docs-adopt.html")

    for slug in ("adopt-a", "adopt-b"):
        retired = task_yaml.read(old_paths[slug])
        assert retired["status"] == "Dropped" and retired["issues"] == []
        assert task_rel in retired["events"][-1]["to"], "退休事件必须写去向"
        issue_path = next((mb / "issues").glob(f"*-bug-{slug}.html"))
        refs = docmap._refs_of(issue_path)
        assert task_rel in refs and f"memory-bank/tasks/{old_paths[slug].name}" not in refs
    lone = task_yaml.read(old_paths["adopt-c"])
    assert lone["status"] == "Open" and lone["issues"], "未列入 --issues 的 issue 保持独立"
    _chain_is_green(docmap, tmp_path, mb)
    rc_state, state_out = _state_check(tmp_path, mb)
    assert rc_state == 0, f"adoption 事件须过 kb.state --check: {state_out}"

    # B2: _resolve_issue_slugs 每条失败分支都在主件落盘前 rc=1 且零写入。
    issues_dir = mb / "issues"
    (issues_dir / "26-12-01-0000-bug-dup-slug.html").write_text("<html></html>", encoding="utf-8")
    (issues_dir / "26-12-02-0000-bug-dup-slug.html").write_text("<html></html>", encoding="utf-8")
    (issues_dir / "weird-name.html").write_text("<html></html>", encoding="utf-8")
    plan_name = next((mb / "plans").glob("*-plan-docs-adopt.html")).name
    resolve_cases = [
        ("issues/does-not-exist.html", "issue 目标不存在"),
        ("BadSlug", "issue slug 不合规"),
        ("dup-slug", "命中多份"),
        ("no-such-issue", "未找到 issue"),
        (f"plans/{plan_name}", "目标不是 issues/ 下的 issue"),
        ("issues/weird-name.html", "issue 文件名不合规"),
        ("   ", "至少给一条"),
    ]
    for idx, (raw, expected) in enumerate(resolve_cases):
        before = _snapshot(tmp_path)
        rc, _, err = _run(
            new_doc,
            tmp_path,
            mb,
            ["plan", "--title", "解析拒收", "--topic", f"docs-resolve-fail-{idx}", "--steps", "scan", "--issues", raw],
        )
        assert rc == 1 and expected in err and "零写入" in err, f"{raw!r}: {err}"
        assert _snapshot(tmp_path) == before, f"{raw!r} 拒收必须逐字节零写入"


def test_new_doc_plan_issues_rejects_non_placeholder_zero_writes(tmp_path: Path) -> None:
    """D6: done/真步骤 issue task 拒收, rc=1 且零写入。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    assert _new_issue(new_doc, tmp_path, mb, "reject-done", "docs-reject")[0] == 0
    done_path = next((mb / "tasks").glob("*-reject-done.yaml"))
    done_data = task_yaml.read(done_path)
    done_data["steps"][0].update({"state": "done", "evidence": "verified"})
    task_yaml.write(done_path, done_data)
    assert _new_issue(new_doc, tmp_path, mb, "reject-real", "docs-reject")[0] == 0
    real_path = next((mb / "tasks").glob("*-reject-real.yaml"))
    real_data = task_yaml.read(real_path)
    real_data["steps_provisional"] = False
    real_data["steps"] = task_yaml.make_steps(["scan"])
    task_yaml.write(real_path, real_data)

    before = _snapshot(tmp_path)
    for slugs in ("reject-done", "reject-real"):
        rc, _, err = _run(
            new_doc,
            tmp_path,
            mb,
            ["plan", "--title", "拒收", "--topic", "docs-reject", "--steps", "scan", "--issues", slugs],
        )
        assert rc == 1 and "不是全 open 占位" in err and "零写入" in err
    assert _snapshot(tmp_path) == before, "拒收必须逐字节零写入"
    assert not list((mb / "plans").glob("*-plan-docs-reject.html"))

    # B2: 再补 0 / 2+ 绑定、手改坏 YAML、非空 hold、blocked 步 —— 每条都独立夹具, 零写入。
    def zero_binding(task_path: Path, data: dict, _mb: Path) -> None:
        task_yaml.write(task_path, {**data, "issues": []})

    def two_bindings(task_path: Path, data: dict, case_mb: Path) -> None:
        task_yaml.write(
            case_mb / "tasks" / "26-12-01-9999-extra.yaml",
            task_yaml.new_document("extra-topic", key="extra-key", issues=list(data["issues"])),
        )

    def unreadable(task_path: Path, _data: dict, _mb: Path) -> None:
        # 只改内容不重算 checksum —— read() 必须认出手改件并拒收, 不静默洗白。
        text = task_path.read_text(encoding="utf-8").replace("state: open", "state: done")
        task_path.write_text(text, encoding="utf-8", newline="\n")

    def non_empty_hold(task_path: Path, data: dict, _mb: Path) -> None:
        task_yaml.write(task_path, {**data, "hold": "waiting on review"})

    def blocked_step(task_path: Path, data: dict, _mb: Path) -> None:
        blocked = dict(data)
        blocked["steps"] = [{"id": "verify", "state": "blocked", "evidence": "why", "updated": ""}]
        task_yaml.write(task_path, blocked)

    mutations = [
        ("zero", zero_binding, "绑定 0 份 task"),
        ("two", two_bindings, "绑定 2 份 task"),
        ("unreadable", unreadable, "task 不可读"),
        ("hold", non_empty_hold, "不是全 open 占位"),
        ("blocked", blocked_step, "不是全 open 占位"),
    ]
    for label, mutate, expected in mutations:
        case_root = tmp_path / f"case-{label}"
        case_mb = _p2_fixture(case_root)
        slug = f"reject-{label}"
        assert _new_issue(new_doc, case_root, case_mb, slug, "docs-reject-case")[0] == 0
        case_task = next((case_mb / "tasks").glob(f"*-{slug}.yaml"))
        mutate(case_task, task_yaml.read(case_task), case_mb)
        case_before = _snapshot(case_root)
        rc, _, err = _run(
            new_doc,
            case_root,
            case_mb,
            ["plan", "--title", "拒收", "--topic", "docs-reject-case", "--steps", "scan", "--issues", slug],
        )
        assert rc == 1 and expected in err and "零写入" in err, f"{label}: {err}"
        assert _snapshot(case_root) == case_before, f"{label} 拒收必须逐字节零写入"


def test_new_doc_key_collision_is_rc1_no_writes(tmp_path: Path) -> None:
    """I1/I6: issue 撞已有 task key / task --key 撞车均 rc=1, 提示 --issues 收编或换 topic。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    assert _run(new_doc, tmp_path, mb, ["plan", "--title", "占位", "--topic", "docs-collide", "--steps", "scan"])[0] == 0
    before = _snapshot(tmp_path)

    rc, _, err = _new_issue(new_doc, tmp_path, mb, "docs-collide", "docs-other-topic")
    assert rc == 1 and "用 --issues 收编或换 topic" in err
    rc, _, err = _run(
        new_doc, tmp_path, mb, ["task", "--title", "撞车", "--topic", "docs-another", "--key", "docs-collide"]
    )
    assert rc == 1 and "用 --issues 收编或换 topic" in err
    assert _snapshot(tmp_path) == before
    assert not list((mb / "issues").glob("*-docs-collide.html"))

    # B2: 两份 task 共用同一 key 时, plan/issue/--from-issue 三条认领入口都报「命中多份」且零写入。
    dup_root = tmp_path / "dup-key"
    dup_mb = _p2_fixture(dup_root)
    task_yaml.write(
        dup_mb / "tasks" / "26-12-01-0000-shared.yaml", task_yaml.new_document("topic-one", key="shared-key")
    )
    task_yaml.write(
        dup_mb / "tasks" / "26-12-01-0001-shared.yaml", task_yaml.new_document("topic-two", key="shared-key")
    )
    assert _new_issue(new_doc, dup_root, dup_mb, "dup-from", "docs-dup-from")[0] == 0
    next((dup_mb / "tasks").glob("*-dup-from.yaml")).unlink()  # 历史 issue: 占位 task 不在库内
    for stamp in ("26-12-01-0002", "26-12-01-0003"):
        task_yaml.write(
            dup_mb / "tasks" / f"{stamp}-dup-from.yaml", task_yaml.new_document("topic-three", key="dup-from")
        )
    dup_before = _snapshot(dup_root)
    dup_cases = [
        ["plan", "--title", "x", "--topic", "shared-key", "--steps", "scan"],  # plan 身份 = topic, 撞重复 key
        [
            "issue", "dup-issue", "--type", "bug", "--title", "x", "--summary", "y", "--topic", "docs-dup-issue",
            "--task-key", "shared-key"
        ],
        ["task", "--title", "x", "--topic", "docs-dup-task", "--from-issue", "dup-from"],
    ]
    for argv in dup_cases:
        rc, _, err = _run(new_doc, dup_root, dup_mb, argv)
        assert rc == 1 and "命中多份" in err, f"{argv}: {err}"
    assert _snapshot(dup_root) == dup_before, "重复 key 拒收必须逐字节零写入"


def test_new_doc_task_from_issue_and_task_key_adoption(tmp_path: Path, monkeypatch) -> None:
    """D9/I3: --from-issue 认领历史 issue 补双向链; issue --task-key 显式挂靠并留 adoption 事件。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)
    assert _new_issue(new_doc, tmp_path, mb, "legacy-one", "docs-legacy")[0] == 0
    old_path = next((mb / "tasks").glob("*-legacy-one.yaml"))
    old_path.unlink()  # 模拟机器区之前的历史 issue
    issue_path = next((mb / "issues").glob("*-bug-legacy-one.html"))
    issue_rel = f"memory-bank/issues/{issue_path.name}"

    rc, out, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["task", "--title", "认领", "--topic", "docs-legacy-task", "--from-issue", "legacy-one"],
    )
    assert rc == 0, err
    assert "剩余人工 0 项(判断 0 · 条件 0 · 机械 0)" in out, "机器区 task 走 machine_only 输出契约"
    claimed = next((mb / "tasks").glob("*-legacy-one.yaml"))
    data = task_yaml.read(claimed)
    assert data["key"] == "legacy-one" and data["issues"] == [issue_rel]
    assert f"memory-bank/tasks/{claimed.name}" in docmap._refs_of(issue_path)

    # B2: 同一 issue 已绑定时重跑认领必须 rc=1 且逐字节不动 (推后时戳避免撞文件名分支)。
    base_now = new_doc.timekit.now()
    monkeypatch.setattr(new_doc.timekit, "now", lambda: base_now + timedelta(days=1))
    claimed_before = claimed.read_bytes()
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["task", "--title", "重复认领", "--topic", "docs-legacy-again", "--from-issue", "legacy-one"],
    )
    assert rc == 1 and "已绑定 task" in err, err
    assert claimed.read_bytes() == claimed_before, "幂等拒绝不得改写机器源"
    monkeypatch.setattr(new_doc.timekit, "now", lambda: base_now)

    rc, _, err = _run(
        new_doc, tmp_path, mb, ["task", "--title", "共享", "--topic", "docs-shared", "--key", "docs-shared"]
    )
    assert rc == 0, err
    shared = next((mb / "tasks").glob("*-docs-shared.yaml"))
    assert task_yaml.read(shared)["key"] == "docs-shared"
    rc, out, err = _new_issue(new_doc, tmp_path, mb, "adopted-one", "docs-unrelated")
    # 默认路径必须独立建档; 显式挂靠另走 --task-key。
    assert rc == 0, err
    assert next((mb / "tasks").glob("*-adopted-one.yaml"))

    rc, out, err = _run(
        new_doc,
        tmp_path,
        mb,
        [
            "issue", "key-bound", "--type", "bug", "--title", "挂靠", "--summary", "简述", "--topic", "docs-unrelated",
            "--task-key", "docs-shared"
        ],
    )
    assert rc == 0, err
    assert "task key: docs-shared" in out and "已收编 issue: key-bound" in out
    bound = task_yaml.read(shared)
    bound_issue = next((mb / "issues").glob("*-bug-key-bound.html"))
    assert f"memory-bank/issues/{bound_issue.name}" in bound["issues"]
    assert any("adopted by docs-shared" in event["to"] for event in bound["events"])
    assert len(list((mb / "tasks").glob("*.yaml"))) == 3, "挂靠不新建第二份机器源"
    # B2: --from-issue 只接受一条 slug/路径, 多条当场拒。
    before_two = _snapshot(tmp_path)
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["task", "--title", "两条", "--topic", "docs-two-issues", "--from-issue", "legacy-one,adopted-one"],
    )
    assert rc == 1 and "--from-issue 只接受一条" in err, err
    assert _snapshot(tmp_path) == before_two
    _chain_is_green(docmap, tmp_path, mb)
    rc_state, state_out = _state_check(tmp_path, mb)
    assert rc_state == 0, f"adoption 事件须过 kb.state --check: {state_out}"


def test_new_doc_task_from_issue_backlinks_issue_doc_refs(tmp_path: Path, monkeypatch) -> None:
    """B2 rereview: --from-issue 让历史 issue 的 doc-refs 反向指向新建 task (换落点也不断链)。"""
    new_doc, docmap = _new_doc(), _gen_doc_map()
    mb = _p2_fixture(tmp_path)
    assert _new_issue(new_doc, tmp_path, mb, "backlink-legacy", "docs-backlink-legacy")[0] == 0
    old_path = next((mb / "tasks").glob("*-backlink-legacy.yaml"))
    old_path.unlink()  # 模拟机器区之前的历史 issue
    issue_path = next((mb / "issues").glob("*-bug-backlink-legacy.html"))
    old_ref = f"memory-bank/tasks/{old_path.name}"
    assert old_ref in docmap._refs_of(issue_path)

    # 推后时戳让新 task 换文件名 —— 若只靠旧 ref 蒙混, 这里必红。
    now = new_doc.timekit.now()
    monkeypatch.setattr(new_doc.timekit, "now", lambda: now + timedelta(days=1))
    rc, out, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["task", "--title", "补链", "--topic", "docs-backlink-task", "--from-issue", "backlink-legacy"],
    )
    assert rc == 0, err
    claimed = next((mb / "tasks").glob("*-backlink-legacy.yaml"))
    new_ref = f"memory-bank/tasks/{claimed.name}"
    assert new_ref != old_ref, "夹具必须让新 task 落点不同于旧 ref"
    assert new_ref in docmap._refs_of(issue_path), "issue doc-refs 必须反向声明新 task"
    assert "已双向补链" in out, out
    issue_rel = f"memory-bank/issues/{issue_path.name}"
    assert issue_rel in task_yaml.read(claimed)["issues"], "task 的 issues 仍须正向声明 issue"


def test_new_doc_issue_task_key_rejects_tampered_task_before_write(tmp_path: Path) -> None:
    """B2/F1: --task-key 挂靠前先严格 read(), 手改坏 task 在 issue 主件落盘前 fail-fast。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    assert _run(new_doc, tmp_path, mb,
                ["task", "--title", "靶", "--topic", "docs-tampered", "--key", "adopt-tampered"])[0] == 0
    adopted = next((mb / "tasks").glob("*-adopt-tampered.yaml"))
    adopted.write_text(
        adopted.read_text(encoding="utf-8").replace("status: Open", "status: Done"),
        encoding="utf-8",
        newline="\n",
    )
    before = adopted.read_bytes()
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        [
            "issue", "tampered-adopt", "--type", "bug", "--title", "x", "--summary", "y", "--topic", "docs-tampered",
            "--task-key", "adopt-tampered"
        ],
    )
    assert rc == 1 and "不可读" in err, err
    assert adopted.read_bytes() == before, "坏机器源不得被认领/洗白"
    assert not list((mb / "issues").glob("*-tampered-adopt.html")), "issue 主件必须零写入"


def test_new_doc_issue_task_key_rejects_plan_conflict_zero_writes(tmp_path: Path) -> None:
    """B2 rereview: 挂靠 task 的 plan 与 issue 关联 plan 冲突 -> rc=1 零写入; 一致则并进 task。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    assert _run(new_doc, tmp_path, mb,
                ["plan", "--title", "主计划", "--topic", "docs-plan-conflict", "--steps", "scan"])[0] == 0
    assert _run(new_doc, tmp_path, mb,
                ["plan", "--title", "别的计划", "--topic", "docs-other-plan", "--steps", "scan"])[0] == 0
    other_plan = next((mb / "plans").glob("*-plan-docs-other-plan.html"))
    assert _run(
        new_doc, tmp_path, mb, ["task", "--title", "靶", "--topic", "docs-adopt-target", "--key", "adopt-target"]
    )[0] == 0
    target = next((mb / "tasks").glob("*-adopt-target.yaml"))
    task_yaml.write(target, task_yaml.merge(task_yaml.read(target), plan=f"memory-bank/plans/{other_plan.name}"))

    argv = [
        "issue",
        "conflict-issue",
        "--type",
        "bug",
        "--title",
        "x",
        "--summary",
        "y",
        "--topic",
        "docs-plan-conflict",
        "--task-key",
        "adopt-target",
    ]
    before = _snapshot(tmp_path)
    rc, _, err = _run(new_doc, tmp_path, mb, argv)
    assert rc == 1 and "plan 冲突" in err, err
    assert _snapshot(tmp_path) == before, "plan 冲突拒收必须逐字节零写入"
    assert not list((mb / "issues").glob("*-bug-conflict-issue.html"))

    # 绿验: 清掉冲突 plan 后同一挂靠可行, 且 issue 的 plan 被并进 task (不留单向认领链)。
    task_yaml.write(target, {**task_yaml.read(target), "plan": ""})
    rc, out, err = _run(new_doc, tmp_path, mb, argv)
    assert rc == 0, err
    plan_rel = f"memory-bank/plans/{next((mb / 'plans').glob('*-plan-docs-plan-conflict.html')).name}"
    assert task_yaml.read(target)["plan"] == plan_rel, "挂靠必须把 issue 关联 plan 并进 task"
    bound_issue = next((mb / "issues").glob("*-bug-conflict-issue.html"))
    assert f"memory-bank/issues/{bound_issue.name}" in task_yaml.read(target)["issues"]
    assert "task key: adopt-target" in out


def test_new_doc_adoption_next_uses_real_open_step(tmp_path: Path) -> None:
    """B2/§07: 认领已有 task 时 NEXT 取真实首条 open 步, 无 open 步则省略 NEXT 并提示补步骤。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    task_yaml.write(
        mb / "tasks" / "26-12-01-0000-adopt-steps.yaml",
        task_yaml.new_document("adopt-steps", key="adopt-steps", steps=task_yaml.make_steps(["scan", "build"])),
    )
    rc, out, err = _run(
        new_doc,
        tmp_path,
        mb,
        [
            "issue", "steps-adopt", "--type", "bug", "--title", "x", "--summary", "y", "--topic", "docs-adopt-steps",
            "--task-key", "adopt-steps"
        ],
    )
    assert rc == 0, err
    assert 'NEXT: commands run kb.step -- adopt-steps scan done --evidence "..."' in out, out

    task_yaml.write(
        mb / "tasks" / "26-12-01-0001-adopt-done.yaml",
        task_yaml.new_document(
            "adopt-done",
            key="adopt-done",
            steps=[{
                "id": "verify",
                "state": "done",
                "evidence": "x",
                "updated": ""
            }],
        ),
    )
    rc, out, err = _run(
        new_doc,
        tmp_path,
        mb,
        [
            "issue", "done-adopt", "--type", "bug", "--title", "x", "--summary", "y", "--topic", "docs-adopt-done",
            "--task-key", "adopt-done"
        ],
    )
    assert rc == 0, err
    assert "NEXT:" not in out and "暂无 open 步骤" in out, out


def test_new_doc_companion_checks_legacy_md_by_key_and_view_topic(tmp_path: Path) -> None:
    """B2/F3: 冻结 .md 按 key 命名时, view_topic 与 key 不同也不得漏检第二机器源。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    assert _new_issue(new_doc, tmp_path, mb, "frozen-key", "docs-any")[0] == 0
    next((mb / "tasks").glob("*-frozen-key.yaml")).unlink()
    (mb / "tasks" /
     "26-12-01-0000-frozen-key.md").write_text("# frozen\n\n**Status:** Open\n", encoding="utf-8", newline="\n")
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["task", "--title", "x", "--topic", "docs-other-view", "--from-issue", "frozen-key"],
    )
    assert rc == 1 and "第二个机器源" in err, err


def test_new_doc_task_legacy_md_rejects_key_and_from_issue_zero_writes(tmp_path: Path) -> None:
    """B2 r3: --key/--from-issue 只认机器区 task; task --legacy-md 带这两旗 rc=1 且逐字节零写入。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    before = _snapshot(tmp_path)
    cases = [
        (
            ["task", "--legacy-md", "--title", "x", "--topic", "docs-legacy-key", "--key", "k"],
            "机器区 task, --legacy-md 存量档案路径不接受 --key",
        ),
        (
            ["task", "--legacy-md", "--title", "x", "--topic", "docs-legacy-from", "--from-issue", "legacy-slug"],
            "机器区 task, --legacy-md 存量档案路径不接受 --from-issue",
        ),
    ]
    for argv, expected in cases:
        rc, _, err = _run(new_doc, tmp_path, mb, argv)
        assert rc == 1 and expected in err, f"{argv}: {err}"
    assert _snapshot(tmp_path) == before, "跨形态拒绝必须逐字节零写入"


def test_new_doc_task_from_issue_adoption_prints_real_existing_task_path(tmp_path: Path, monkeypatch) -> None:
    """B2 r3: --from-issue 认领既有 task 时「已建」行与 adoption 事件指真实落点, 非时间戳幽灵路径。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    assert _new_issue(new_doc, tmp_path, mb, "adopt-real", "docs-adopt-real")[0] == 0
    existing = next((mb / "tasks").glob("*-adopt-real.yaml"))
    # 抹掉 issues 反向声明模拟历史 issue (既有 YAML 保留为认领落点)。
    bare = dict(task_yaml.read(existing))
    bare["issues"] = []
    task_yaml.write(existing, bare)
    existing_rel = f"memory-bank/tasks/{existing.name}"

    now = new_doc.timekit.now()
    shifted = now + timedelta(days=1)
    monkeypatch.setattr(new_doc.timekit, "now", lambda: shifted)
    ghost_name = f"{shifted.strftime(new_doc.timekit.STAMP_FMT)}-adopt-real.yaml"
    rc, out, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["task", "--title", "认领既有", "--topic", "docs-adopt-real-task", "--from-issue", "adopt-real"],
    )
    assert rc == 0, err
    assert f"已建 {existing_rel} (机器区 schema; SLOT 0)" in out, out
    assert ghost_name != existing.name and f"memory-bank/tasks/{ghost_name}" not in out, out
    assert list((mb / "tasks").glob("*.yaml")) == [existing], "认领既有 task 不得新建第二份机器源"
    data = task_yaml.read(existing)
    assert any(f"adopted by adopt-real ({existing_rel})" == event["to"] for event in data["events"]), data["events"]
    assert not any(ghost_name in event["to"] for event in data["events"]), data["events"]


def test_new_doc_task_from_issue_rejects_duplicate_owner_zero_writes(tmp_path: Path) -> None:
    """B2 r4: issue 已被 plan --issues 收编到别的 key 的 task, --from-issue 不得造第二份认领。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    assert _new_issue(new_doc, tmp_path, mb, "dup-owner", "docs-dup-owner")[0] == 0
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["plan", "--title", "收编", "--topic", "docs-dup-owner", "--steps", "scan", "--issues", "dup-owner"],
    )
    assert rc == 0, err
    yaml_paths = list((mb / "tasks").glob("*.yaml"))
    owner = next(path for path in yaml_paths if task_yaml.read(path)["key"] == "docs-dup-owner")
    # 抹掉 retire 后的 key=slug 占位 task, 模拟「机器区之前的历史 issue」: 此时 --from-issue
    # 会走新建 key=slug task 分支, 正是双份认领的成因。
    next(path for path in yaml_paths if task_yaml.read(path)["key"] == "dup-owner").unlink()
    issue_path = next((mb / "issues").glob("*-bug-dup-owner.html"))
    issue_rel = f"memory-bank/issues/{issue_path.name}"
    assert issue_rel in task_yaml.read(owner)["issues"], "夹具: 收编 task 必须认领该 issue"

    before = _snapshot(tmp_path)
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["task", "--title", "重复认领", "--topic", "docs-dup-owner-task", "--from-issue", "dup-owner"],
    )
    assert rc == 1 and owner.name in err and "复用" in err, err
    assert _snapshot(tmp_path) == before, "重复认领必须逐字节零写入"
    assert len(list((mb / "tasks").glob("*.yaml"))) == 1, "不得新建第二份认领 task"


def test_new_doc_plan_task_key_refuses_frozen_md_by_view_topic(tmp_path: Path) -> None:
    """B2 r4/F3: plan --task-key 预检须按 view_topic 双查冻结 .md, 防 topic .md + key .yaml 双源。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    frozen = mb / "tasks" / "26-12-01-0000-docs-frozen-plan-topic.md"
    frozen.write_text("# frozen\n\n**Status:** Open\n", encoding="utf-8", newline="\n")

    before = _snapshot(tmp_path)
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        [
            "plan", "--title", "撞冻结题", "--topic", "docs-frozen-plan-topic", "--steps", "scan", "--task-key",
            "chosen-plan-key"
        ],
    )
    assert rc == 1 and "第二个机器源" in err, err
    assert _snapshot(tmp_path) == before, "撞冻结 .md 必须逐字节零写入"
    assert not list((mb / "tasks").glob("*-chosen-plan-key.yaml"))
    assert not list((mb / "plans").glob("*-plan-docs-frozen-plan-topic.html"))

    # 绿验: 移走冻结档案后同一 plan 可正常建伴随 task。
    frozen.unlink()
    rc, out, err = _run(
        new_doc,
        tmp_path,
        mb,
        [
            "plan", "--title", "正常", "--topic", "docs-frozen-plan-topic", "--steps", "scan", "--task-key",
            "chosen-plan-key"
        ],
    )
    assert rc == 0, err
    assert "task key: chosen-plan-key" in out, out


def test_new_doc_no_task_and_task_key_are_mutually_exclusive(tmp_path: Path) -> None:
    """B2 r4: --no-task 豁免伴随 task 时不得同时给 --task-key (否则输出仍打 task key 自相矛盾)。"""
    new_doc = _new_doc()
    mb = _p2_fixture(tmp_path)
    before = _snapshot(tmp_path)
    rc, _, err = _run(
        new_doc,
        tmp_path,
        mb,
        ["plan", "--title", "冲突", "--topic", "docs-waiver-task-key", "--no-task", "理由", "--task-key", "some-key"],
    )
    assert rc == 1 and "--no-task 与 --task-key 互斥" in err, err
    assert _snapshot(tmp_path) == before, "互斥拒收必须逐字节零写入"
    assert not list((mb / "plans").glob("*-plan-docs-waiver-task-key.html"))
