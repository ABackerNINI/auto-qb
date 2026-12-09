"""task 显式绑定五条 agent 路径场景测试 (计划 26-12-10-task-binding)。

与 test_workscenarios.py 同口径: 动作全走真实 `commands run`, 断言只读输出与落盘产物。
负例的零写入一律用 ws.snapshot() 逐字节对账, 不用「文件不存在」之类的弱断言。

## 测试计划

- test_batch_issues_same_topic_keep_independent_tasks: 同 doc-topic 多条 issue 得独立 task, 单条 step 不串改
- test_plan_issues_adoption_and_rejects_non_placeholder: plan --issues 收编正路径与非全 open 占位 rc=1 零写入负例
- test_from_issue_claims_historical_issue: 历史 issue 无 task 时 --from-issue 认领并双向补链
- test_ambiguous_topic_zero_write_then_explicit_key: 裸 topic 歧义 rc=1 列候选且零写入, 显式 key 可写
- test_issue_fix_without_plan_goes_done: 无计划直接修; issue 出生自带独立占位 task, verify 推 Done 级联 issue, 不凭空建 plan task
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from conftest import Workstation


def _text(proc: subprocess.CompletedProcess[str]) -> str:
    return f"{proc.stdout}\n{proc.stderr}".lower()


def _clear_doc_refs(path: Path) -> None:
    """模拟历史 issue: 只清 doc-refs meta, 不碰其它头部/正文。"""
    text = path.read_text(encoding="utf-8")
    cleared = re.sub(r'(<meta name="doc-refs" content=")[^"]*(")', r"\1\2", text)
    path.write_text(cleared, encoding="utf-8", newline="\n")


def test_batch_issues_same_topic_keep_independent_tasks(ws: Workstation) -> None:
    slugs = ["batch-a", "batch-b", "batch-c"]
    for slug in slugs:
        ws.cmd(
            "kb.new", "issue", slug, "--type", "bug", "--title", f"批量问题 {slug}",
            "--summary", "s", "--topic", "batch-topic",
        )
        data = ws.task_data(slug)
        issue_rel = ws.issue_path(slug).relative_to(ws.repo).as_posix()
        assert data["key"] == slug
        assert data["issues"] == [issue_rel]
        assert data["steps_provisional"] is True
        assert [step["id"] for step in data["steps"]] == ["verify"]
        assert data["status"] == "Open"
        task_rel = ws.task_path(slug).relative_to(ws.repo).as_posix()
        assert task_rel in (ws.issue_meta(slug, "doc-refs") or ""), "issue 必须回指自己的 task"

    assert len({ws.task_path(slug) for slug in slugs}) == 3, "三条 issue 不得合并成一份 task"
    timeline = ws.timeline()
    for slug in slugs:
        assert f"key={slug}" in timeline, "kb.active 必须逐条列出独立 task key"

    ws.cmd("kb.step", slugs[0], "verify", "done", "--evidence", "只翻第一条")
    flipped = ws.task_data(slugs[0])
    assert flipped["status"] == "Done" and flipped["steps"][0]["state"] == "done"
    assert ws.issue_meta(slugs[0], "issue-status") == "Done"
    assert ws.cmd("kb.state", slugs[0], "--check").returncode == 0, "被翻的 task 单独体检应绿"
    for slug in slugs[1:]:
        other = ws.task_data(slug)
        assert other["status"] == "Open" and other["steps"][0]["state"] == "open"
        assert ws.issue_meta(slug, "issue-status") == "Open", "级联不得跨 task 串改"
    assert ws.cmd("kb.state", "--check").returncode == 0


def test_plan_issues_adoption_and_rejects_non_placeholder(ws: Workstation) -> None:
    slug, topic = "adopt-one", "adopt-topic"
    ws.cmd("kb.new", "issue", slug, "--type", "bug", "--title", "待收编问题", "--summary", "s", "--topic", topic)
    issue_rel = ws.issue_path(slug).relative_to(ws.repo).as_posix()

    out = ws.cmd(
        "kb.new", "plan", "--title", "收编计划", "--topic", topic,
        "--steps", "scan,verify", "--issues", slug,
    ).stdout
    assert "已收编 issue" in out and "已退休占位 task" in out
    assert f"task key: {topic}" in out and "NEXT:" in out

    assert len(ws.task_paths(topic)) == 1, "收编后同 topic 只能留一份 plan task"
    data = ws.task_data(topic)
    assert data["key"] == topic and data["issues"] == [issue_rel]
    assert data["plan"] == f"memory-bank/plans/{ws.plan_path(topic).name}"
    assert [step["id"] for step in data["steps"]] == ["scan", "verify"]
    assert data["steps_provisional"] is False
    old = ws.task_data(slug)
    assert old["status"] == "Dropped" and old["issues"] == []
    assert any(f"adopted by {topic}" in event["to"] for event in old["events"])
    task_rel = ws.task_path(topic).relative_to(ws.repo).as_posix()
    assert task_rel in (ws.issue_meta(slug, "doc-refs") or ""), "issue 改指新 task"
    assert issue_rel in ws.plan_path(topic).read_text(encoding="utf-8"), "计划也要列出被收编 issue"

    ws.cmd("kb.step", slug, "verify", "done", "--evidence", "复核完成")
    data = ws.task_data(topic)
    assert data["steps"][1]["state"] == "done" and data["status"] == "In Progress"
    assert ws.issue_meta(slug, "issue-status") == "In Progress"
    assert ws.task_data(slug)["status"] == "Dropped", "原 slug 寻址不得复活退休占位"
    assert ws.cmd("kb.state", slug, "--check").returncode == 0, "裸 slug 应解析到收编后的 plan task"

    reject_slug, reject_topic = "adopt-reject", "adopt-reject-topic"
    ws.cmd(
        "kb.new", "issue", reject_slug, "--type", "bug", "--title", "拒绝收编",
        "--summary", "s", "--topic", reject_topic,
    )
    ws.cmd("kb.step", reject_slug, "verify", "done", "--evidence", "占位已推进")
    before = ws.snapshot()
    bad = ws.cmd(
        "kb.new", "plan", "--title", "应拒绝", "--topic", reject_topic,
        "--steps", "scan,verify", "--issues", reject_slug, expect=None,
    )
    assert bad.returncode == 1
    assert "不是全 open 占位" in _text(bad) and "零写入" in _text(bad)
    assert ws.snapshot() == before, "预检拒绝必须逐字节零写入"
    assert not ws.task_paths(reject_topic), "拒绝时不得留下 plan task"
    assert not list((ws.mb / "plans").glob(f"*-plan-{reject_topic}.html")), "拒绝时不得留下 plan HTML"
    assert ws.issue_meta(reject_slug, "issue-status") == "Done", "被拒 issue 保持原推进态"


def test_from_issue_claims_historical_issue(ws: Workstation) -> None:
    slug = "hist-claim"
    ws.cmd("kb.new", "issue", slug, "--type", "bug", "--title", "历史问题", "--summary", "s")
    issue = ws.issue_path(slug)
    ws.task_path(slug).unlink()
    _clear_doc_refs(issue)
    assert ws.issue_meta(slug, "doc-refs") == ""
    assert not ws.task_paths(slug), "历史 issue 模拟: 伴随 task 已移除"
    assert ws.issue_meta(slug, "issue-status") == "Open", "历史 issue 本体状态不受伴随 task 删除影响"

    out = ws.cmd("kb.new", "task", "test-claim", "--from-issue", slug, "--title", "认领历史问题").stdout
    assert "已建" in out and f"task key: {slug}" in out
    data = ws.task_data(slug)
    assert data["key"] == slug and data["topic"] == "test-claim"
    assert data["issues"] == [issue.relative_to(ws.repo).as_posix()]
    assert [step["id"] for step in data["steps"]] == ["verify"]
    assert data["steps_provisional"] is False, "认领建的是真 task, 不是 issue 占位"
    task_rel = ws.task_path(slug).relative_to(ws.repo).as_posix()
    assert task_rel in (ws.issue_meta(slug, "doc-refs") or ""), "issue 的 doc-refs 必须回指新 task"
    assert ws.cmd("kb.state", "--check").returncode == 0
    assert ws.cmd("kb.state", slug, "--check").returncode == 0, "裸 slug 应寻址到认领出的 task"
    assert ws.issue_meta(slug, "issue-status") == "Open", "认领本身不推进 issue 状态"


def test_ambiguous_topic_zero_write_then_explicit_key(ws: Workstation) -> None:
    keys = ["ambig-alpha", "ambig-beta"]
    for key in keys:
        ws.cmd("kb.new", "task", "test-ambig", "--key", key, "--title", f"歧义候选 {key}")
        ws.cmd(
            "kb.new", "issue", f"{key}-issue", "--type", "bug", "--title", f"绑定 {key}",
            "--summary", "s", "--topic", "test-ambig", "--task-key", key,
        )
        assert f"{key}-issue" in ws.task_data(key)["issues"][0], "候选 task 必须显式绑定 issue"

    assert len({ws.task_path(key) for key in keys}) == 2, "两条候选必须是不同 task"
    before = ws.snapshot()
    bad = ws.cmd("kb.step", "test-ambig", "verify", "done", "--evidence", "歧义应拒", expect=None)
    assert bad.returncode == 1
    text = _text(bad)
    assert "命中多份 task" in text and "零写入" in text
    for key in keys:
        assert f"key={key}" in text and f"issues={key}-issue" in text
    assert "status=open" in text and "next:" in text
    assert ws.snapshot() == before, "歧义解析器只读, 不得落半文件"

    ws.cmd("kb.state", "--key", keys[0], "--hold", "显式 key 解析可用")
    claimed = ws.task_data(keys[0])
    assert claimed["hold"] == "显式 key 解析可用"
    assert claimed["status"] == "Open", "空步骤 task 的 hold 只记账, 不改进度"
    assert any(event["command"] == "kb.state --hold" for event in claimed["events"])
    assert ws.issue_meta(f"{keys[0]}-issue", "issue-status") == "Open", "显式寻址与级联口径一致"
    assert ws.cmd("kb.state", "--check").returncode == 0
    assert ws.cmd("kb.state", "--key", keys[1], "--check").returncode == 0, "另一候选不受写入影响"


def test_issue_fix_without_plan_goes_done(ws: Workstation) -> None:
    # 与 test_workscenarios.py 的 s3 同口径: issue 出生自带独立占位 task(key=slug, issues 自指), 全程无计划。
    slug = "solo-fix"
    ws.cmd("kb.new", "issue", slug, "--type", "bug", "--title", "直接修复问题", "--summary", "s")
    data = ws.task_data(slug)
    issue_rel = ws.issue_path(slug).relative_to(ws.repo).as_posix()
    assert data["key"] == slug
    assert data["issues"] == [issue_rel], "无计划场景的占位 task 也应显式自指到出生 issue"
    assert data["steps_provisional"] is True
    assert [step["id"] for step in data["steps"]] == ["verify"]
    assert data["status"] == "Open"
    assert ws.issue_meta(slug, "issue-status") == "Open"

    # 裸 slug 直接寻址占位 task, verify 推进到 Done 并级联 issue 进度。
    ws.cmd("kb.step", slug, "verify", "done", "--evidence", "已修复并验证")
    data = ws.task_data(slug)
    assert data["status"] == "Done"
    assert data["steps"][0]["state"] == "done"
    assert data["steps"][0]["evidence"] == "已修复并验证"
    assert any(event["command"] == "kb.step" and event["step"] == "verify" for event in data["events"])
    assert ws.issue_meta(slug, "issue-status") == "Done", "占位 task Done 后 issue 进度级联"

    # 无计划直接修: 不凭空造计划, 也不在占位之外多出 plan task。
    assert not list((ws.mb / "plans").glob("*.html")), "无计划场景不应凭空造计划"
    tasks = list((ws.mb / "tasks").glob("*.yaml"))
    assert len(tasks) == 1 and tasks[0] == ws.task_path(slug), "只有 slug 占位 task, 不得多出 plan task"
    assert ws.cmd("kb.state", "--check").returncode == 0
    assert ws.cmd("kb.state", slug, "--check").returncode == 0, "裸 slug 应寻址到占位 task"
