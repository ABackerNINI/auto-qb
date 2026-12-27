"""kb 工位场景可复用本地 git 工作场景测试 + 三负例 (计划 26-12-01-2202 §04; 自包含改造 26-12-07-1946)。

所有动作都经真实命令引擎 (`commands run`) 落到 tmp_path 内的真实 git 仓库; 断言只读其输出与
落盘产物, 不用 Python 假实现替代命令行为。场景 4 与漏事件负例都走**只读检查面**
(`kb.state --check [<topic>] [--require-wrap]`): P4 先把该检查面做成真红, P5 再把它接进
提交闸门 —— 不靠裸 git commit 的 strict xfail 制造永不兑现的 XPASS 信号。

自包含: kb 包配置与项目绑定配置由 `fixtures/` 自带, 本文件不读宿主项目的任何 `.commands/`
或 `config/project.toml`。所以整套测试随 skill 目录搬走即可在别的项目里跑。

## 测试计划

- test_s1_plan_implement_commit_cascade_and_timeline: 计划→实施→提交; plan/task 双向关联、步骤级联、kb.wrap 事件、kb.active 时间流重建
- test_s2_issue_then_plan_adopts_placeholder: issue 出生自带 key=slug 独立占位 task; plan --issues 显式收编, 原占位退休 Dropped, 原 slug 仍能寻址到 plan task
- test_s3_issue_fix_without_plan_goes_done: issue→实施(无计划)→提交; 占位 verify 推到 Done, issue 自动级联
- test_s4_direct_fix_wrap_zero_write_and_prompt: 无 issue/计划直接修→提交; kb.wrap 无 task 只提示且零写入
- test_s4_no_task_check_is_red_for_gate: 场景 4 闸门部分; 无 task 时 kb.state --check <topic> 真红并指路 kb.new, P5 直接挂进闸门
- test_s5_out_of_scope_issue_hold_keeps_main_flow_done: 计划→实施→计划外 issue→提交; 新 task 标 hold: out-of-scope, 主 flow 仍 Done
- test_neg_tampered_machine_zone_rejected_by_check_and_writer: 负例一(参数化两形); 手改字段/校验和被 --check 与写路径双拒, 还原复绿
- test_neg_missing_event_readonly_check_is_red_until_wrap: 负例二; 漏 kb.wrap 时 --require-wrap 真红, 补记账后复绿且时间流可见
- test_neg_missing_task_wrap_zero_write: 负例三; 无 task YAML 时 kb.wrap 拒建档且零写入
- test_fixture_command_entry_is_showable: 引擎契约; 夹具自带的 kb 包能被 commands show 展开并解析到夹具内的 skill(替代原先读宿主 .commands/test/config.toml 的断言)
- test_find_engine_fails_fast_without_commands_skill: 缺引擎时 find_engine 抛 RuntimeError 并指路 PORTING, 不静默跳过
- test_find_engine_falls_back_to_user_skills: 用户级兜底正路径; .codebuddy/skills 候选也在探测面内
- test_fixture_domains_gate_task_topics: 夹具 [domains] 非空时 task 族 topic 必须命中其一, 不命中 rc=1
- test_p5_gate_no_archive_is_red: P5 闸门在真实 git 仓库里对无档案改动真红并指路 kb.new
- test_p5_gate_legacy_md_and_machine_events: P5 闸门对存量 .md 参与放行出清单, 对机器区新事件放行
- test_user_skill_roots_survives_missing_home: HOME 缺失时用户级 skills 根目录兜底仍可用
"""

from __future__ import annotations

import pathlib
import subprocess
from pathlib import Path

import pytest
import yaml

import conftest
from conftest import Workstation


def _text(proc: subprocess.CompletedProcess[str]) -> str:
    return f"{proc.stdout}\n{proc.stderr}".lower()


def _green(ws: Workstation) -> None:
    assert ws.cmd("kb.state", "--check").returncode == 0


def test_s1_plan_implement_commit_cascade_and_timeline(ws: Workstation) -> None:
    out = ws.cmd("kb.new", "plan", "--title", "P4 场景一计划", "--topic", "ws-flow", "--steps", "scan,verify").stdout
    assert "伴随 task YAML" in out
    task = ws.task_path("ws-flow")
    plan = ws.plan_path("ws-flow")
    data = ws.task_data("ws-flow")
    assert data["plan"] == f"memory-bank/plans/{plan.name}"
    assert f"memory-bank/tasks/{task.name}" in plan.read_text(encoding="utf-8")
    assert data["status"] == "Open"
    assert [step["id"] for step in data["steps"]] == ["scan", "verify"]
    assert ws.plan_meta("ws-flow", "doc-status") == "Open"

    ws.cmd("kb.step", "ws-flow", "scan", "done", "--evidence", "扫描完成")
    data = ws.task_data("ws-flow")
    assert data["status"] == "In Progress"
    assert ws.plan_meta("ws-flow", "doc-status") == "In Progress"

    ws.cmd("kb.step", "ws-flow", "verify", "done", "--evidence", "复核完成")
    data = ws.task_data("ws-flow")
    assert data["status"] == "Done"
    assert ws.plan_meta("ws-flow", "doc-status") == "Done"
    assert data["events"][0]["command"] == "kb.step"
    assert data["events"][-1]["to"] == "done"
    # kb.active 每文件一行, task 行的摘要 = 最后一条事件; 此时最后一条是 kb.step verify
    assert "kb.step verify: open → done" in ws.timeline()

    ws.cmd("kb.wrap", "--topic", "ws-flow", "--did", "场景一收尾记账")
    data = ws.task_data("ws-flow")
    assert data["events"][-1]["command"] == "kb.wrap"
    assert data["events"][-1]["to"] == "场景一收尾记账"
    assert not list((ws.mb / "active-context").iterdir()), "kb.wrap 不建/不抬切片"

    sha = ws.commit("s1-flow")
    tracked = ws.git("show", "--pretty=", "--name-only", sha).stdout.splitlines()
    assert f"memory-bank/tasks/{task.name}" in tracked
    assert f"memory-bank/plans/{plan.name}" in tracked

    _green(ws)
    timeline = ws.timeline()
    assert "kb.wrap: 场景一收尾记账" in timeline
    assert "ws-flow · 状态 Done" in timeline


def test_s2_issue_then_plan_adopts_placeholder(ws: Workstation) -> None:
    # issue 出生自带独立 task: key=slug, issues 指向自己, 单步 verify 占位 (不与同 topic 计划合并)。
    ws.cmd(
        "kb.new", "issue", "bug-reuse", "--type", "bug", "--title", "复用场景问题", "--summary", "s", "--topic", "reuse-topic"
    )
    placeholder = ws.task_data("bug-reuse")
    issue_rel = ws.issue_path("bug-reuse").relative_to(ws.repo).as_posix()
    assert placeholder["key"] == "bug-reuse"
    assert placeholder["issues"] == [issue_rel]
    assert placeholder["steps_provisional"] is True
    assert [step["id"] for step in placeholder["steps"]] == ["verify"]
    assert placeholder["status"] == "Open"

    # plan --issues 显式收编: 输出报收编 / 退休 / task key / NEXT。
    out = ws.cmd(
        "kb.new", "plan", "--title", "复用计划", "--topic", "reuse-topic", "--steps", "scan,verify", "--issues", "bug-reuse"
    ).stdout
    assert "已收编 issue" in out and "bug-reuse" in out
    assert "已退休占位 task" in out and "task key: reuse-topic" in out and "NEXT:" in out

    # 收编后: 新 plan task key=reuse-topic, issues 指向 bug-reuse; 原占位 Dropped + issues 清空 + adopted by。
    data = ws.task_data("reuse-topic")
    assert data["key"] == "reuse-topic"
    assert data["issues"] == [issue_rel]
    assert [step["id"] for step in data["steps"]] == ["scan", "verify"]
    assert data["steps_provisional"] is False
    assert data["plan"] == f"memory-bank/plans/{ws.plan_path('reuse-topic').name}"
    old = ws.task_data("bug-reuse")
    assert old["status"] == "Dropped" and old["issues"] == []
    assert any("adopted by reuse-topic" in event["to"] for event in old["events"])

    # 原 slug 仍能寻址到 plan task (级联走显式绑定): verify 落在 plan task 上, issue 跟着翻进度。
    ws.cmd("kb.step", "bug-reuse", "verify", "done", "--evidence", "复核完成")
    data = ws.task_data("reuse-topic")
    assert data["steps"][1]["state"] == "done" and data["steps"][1]["evidence"] == "复核完成"
    assert any(event["command"] == "kb.step" and event["step"] == "verify" for event in data["events"])
    assert data["status"] == "In Progress"
    assert ws.issue_meta("bug-reuse", "issue-status") == "In Progress"
    assert ws.task_data("bug-reuse")["status"] == "Dropped", "占位退休后不得被原 slug 写入复活"

    ws.cmd("kb.wrap", "--topic", "reuse-topic", "--did", "场景二收尾")
    ws.commit("s2-adopt")
    _green(ws)


def test_s3_issue_fix_without_plan_goes_done(ws: Workstation) -> None:
    ws.cmd("kb.new", "issue", "solo-fix", "--type", "bug", "--title", "直接修复问题", "--summary", "s")
    data = ws.task_data("solo-fix")
    assert data["steps_provisional"] is True
    assert [step["id"] for step in data["steps"]] == ["verify"]
    assert data["status"] == "Open"

    ws.cmd("kb.step", "solo-fix", "verify", "done", "--evidence", "已修复并验证")
    data = ws.task_data("solo-fix")
    assert data["status"] == "Done"
    assert ws.issue_meta("solo-fix", "issue-status") == "Done"
    assert not list((ws.mb / "plans").glob("*.html")), "无计划场景不应凭空造计划"

    ws.cmd("kb.wrap", "--topic", "solo-fix", "--did", "场景三收尾")
    ws.commit("s3-solo")
    _green(ws)


def test_s4_direct_fix_wrap_zero_write_and_prompt(ws: Workstation) -> None:
    before = ws.snapshot()
    assert ws.git("status", "--porcelain").stdout == ""
    head = ws.git("rev-parse", "HEAD").stdout.strip()
    ws.commit("s4-direct")
    assert ws.git("rev-parse", "HEAD").stdout.strip() != head, "P4 闸门未接线: 直改提交当前会成功"

    out = ws.cmd("kb.wrap", "--topic", "ghost-topic", "--did", "直接修无建档").stdout
    assert "未找到" in out and "零写入" in out and "kb.new" in out
    assert ws.snapshot() == before, "kb.wrap 无 task 时零写入"
    assert not ws.task_paths("ghost-topic")
    assert "kb.wrap" not in ws.timeline()
    _green(ws)


def test_s4_no_task_check_is_red_for_gate(ws: Workstation) -> None:
    """场景 4 的闸门面: P4 先把检查面做真红, P5 只负责把它接进 ship.commit。"""
    ws.touch_change("s4-no-task")
    result = ws.cmd("kb.state", "ghost-topic", "--check", expect=None)
    assert result.returncode == 1, "无 task YAML 的改动必须被只读检查面拦下"
    assert "task" in _text(result) and "kb.new" in _text(result), "诊断要指路先建 task"
    assert not ws.task_paths("ghost-topic")
    assert ws.git("status", "--porcelain").stdout.strip(), "改动仍在盘上, 检查只读不写"


def test_s5_out_of_scope_issue_hold_keeps_main_flow_done(ws: Workstation) -> None:
    ws.cmd("kb.new", "plan", "--title", "P4 场景五主线", "--topic", "main-flow", "--steps", "code,verify")
    ws.cmd("kb.step", "main-flow", "code", "done", "--evidence", "主线代码完成")
    main_events_before = ws.task_data("main-flow")["events"]

    ws.cmd(
        "kb.new", "issue", "out-of-scope", "--type", "bug", "--title", "计划外问题", "--summary", "s", "--topic",
        "side-issue"
    )
    ws.cmd("kb.state", "out-of-scope", "--hold", "out-of-scope")
    side = ws.task_data("out-of-scope")
    assert side["hold"] == "out-of-scope"
    assert side["status"] == "Open", "hold 单独不认领工作"
    assert any(event["command"] == "kb.state --hold" and event["to"] == "out-of-scope" for event in side["events"])
    assert ws.issue_meta("out-of-scope", "issue-status") == "Open"

    ws.cmd("kb.step", "main-flow", "verify", "done", "--evidence", "主线复核完成")
    main = ws.task_data("main-flow")
    assert main["status"] == "Done" and main["hold"] == ""
    assert ws.plan_meta("main-flow", "doc-status") == "Done"
    assert main["events"][:len(main_events_before)] == main_events_before, "范围外 issue 不得混进主 flow 事件"
    assert ws.task_data("out-of-scope")["status"] == "Open", "主线完成不得误翻范围外 issue"

    ws.commit("s5-main")
    _green(ws)


@pytest.mark.parametrize("mode", ["field", "checksum"])
def test_neg_tampered_machine_zone_rejected_by_check_and_writer(ws: Workstation, mode: str) -> None:
    ws.cmd("kb.new", "plan", "--title", "手改负例", "--topic", "tamper-topic", "--steps", "scan")
    path = ws.task_path("tamper-topic")
    original = path.read_bytes()
    doc = yaml.safe_load(original.decode("utf-8"))
    if mode == "field":
        doc["steps"][0]["state"] = "done"
    else:
        doc["checksum"] = "0" * 64
    tampered = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, default_flow_style=False,
                              width=1000).encode("utf-8")
    path.write_bytes(tampered)

    check = ws.cmd("kb.state", "--check", expect=None)
    assert check.returncode == 1 and "checksum" in _text(check)
    step = ws.cmd("kb.step", "tamper-topic", "scan", "done", "--evidence", "e", expect=None)
    assert step.returncode == 1 and "checksum" in _text(step)
    assert path.read_bytes() == tampered, "写路径拒绝后不落半文件"

    path.write_bytes(original)
    # 还原后只读体检复绿(红绿双验)
    _green(ws)


def test_neg_missing_event_readonly_check_is_red_until_wrap(ws: Workstation) -> None:
    ws.cmd("kb.new", "plan", "--title", "漏事件负例", "--topic", "missing-ev", "--steps", "scan,verify")
    ws.cmd("kb.step", "missing-ev", "scan", "done", "--evidence", "e1")
    ws.cmd("kb.step", "missing-ev", "verify", "done", "--evidence", "e2")
    data = ws.task_data("missing-ev")
    assert data["status"] == "Done"
    assert all(event["command"] != "kb.wrap" for event in data["events"])
    assert "kb.wrap" not in ws.timeline(), "只读时间流应暴露缺 bookkeeping 事件"

    # 负例真红: 常规 --check 仍绿(不改 P1 语义), 闸门面 --require-wrap 必须判红。
    _green(ws)
    red = ws.cmd("kb.state", "--check", "--require-wrap", expect=None)
    assert red.returncode == 1 and "kb.wrap" in _text(red), "Done 缺 kb.wrap 必须在闸门面判红"

    ws.cmd("kb.wrap", "--topic", "missing-ev", "--did", "补记账")
    assert any(event["command"] == "kb.wrap" for event in ws.task_data("missing-ev")["events"])
    assert "kb.wrap: 补记账" in ws.timeline()
    assert ws.cmd("kb.state", "--check", "--require-wrap").returncode == 0, "补记账后复绿(红绿双验)"


def test_neg_missing_task_wrap_zero_write(ws: Workstation) -> None:
    before = ws.snapshot()
    clean = ws.git("status", "--porcelain").stdout
    out = ws.cmd("kb.wrap", "--topic", "never-created", "--did", "无建档收尾").stdout
    assert "未找到" in out and "零写入" in out
    assert ws.snapshot() == before
    assert ws.git("status", "--porcelain").stdout == clean
    assert not list((ws.mb / "active-context").iterdir())
    assert not list((ws.mb / "tasks").glob("*.yaml"))


def test_fixture_command_entry_is_showable(ws: Workstation) -> None:
    """引擎契约(可移植): 夹具自带的 kb 包能被 show 展开, 且占位符解析到夹具内的 skill。

    替代原先「本仓 .commands/test/config.toml 里注册了 test.workscenarios」的断言 —— 那是宿主
    项目的事实, 拷到别的项目必红; 本仓入口注册改由 tests/unit/test_workscenarios_entry.py 守。
    """
    out = ws.show("kb.step").stdout.replace("\\", "/").lower()
    assert "task_state.py" in out, out
    assert str(ws.repo).replace("\\", "/").lower() in out, "占位符应解析到夹具内的 skill, 不是宿主项目的"


def test_find_engine_fails_fast_without_commands_skill(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """缺引擎必须响亮失败并指路 PORTING —— 静默 skip 会把「没装引擎」伪装成「没测试」。"""
    monkeypatch.setattr(conftest, "SKILL_ROOT", tmp_path / "empty" / "memory-bank")
    monkeypatch.setattr(conftest, "user_skill_roots", lambda: [])
    with pytest.raises(RuntimeError) as err:
        conftest.find_engine()
    message = str(err.value)
    assert "references/PORTING.md" in message and "commands" in message


def test_find_engine_falls_back_to_user_skills(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """用户级兜底的正路径: `.codebuddy/skills` 也必须在探测面内, 否则会误报「缺引擎」。"""
    home = tmp_path / "home"
    engine = home / ".codebuddy" / "skills" / "commands" / "scripts" / "run.py"
    engine.parent.mkdir(parents=True)
    engine.write_text("", encoding="utf-8")
    monkeypatch.setattr(conftest, "SKILL_ROOT", tmp_path / "empty" / "memory-bank")
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: home))

    assert conftest.user_skill_roots() == [
        home / ".workbuddy-ai" / "skills",
        home / ".codebuddy" / "skills",
    ]
    assert conftest.find_engine() == engine


def test_user_skill_roots_survives_missing_home(monkeypatch: pytest.MonkeyPatch) -> None:
    """无 HOME 的容器环境: 用户级候选退化为空表, 不许把异常抛出去。"""
    def boom(cls: type) -> Path:
        raise RuntimeError("no home")

    monkeypatch.setattr(pathlib.Path, "home", classmethod(boom))
    assert conftest.user_skill_roots() == []


def test_fixture_domains_gate_task_topics(ws: Workstation) -> None:
    """夹具 [domains] 非空时, task 族 topic 必须命中其一; 不命中 rc=1(注释语义有行为覆盖)。"""
    ws.cmd("kb.new", "task", "test-domain-hit", "--title", "领域命中", "--summary", "s")
    assert ws.task_path("test-domain-hit").is_file()

    miss = ws.cmd("kb.new", "task", "zzz-domain-miss", "--title", "领域未命中", "--summary", "s", expect=None)
    assert miss.returncode == 1, miss.stdout
    assert "领域" in _text(miss), "rc=1 必须来自领域枚举校验, 不能是别的拒绝原因"
    assert not ws.task_paths("zzz-domain-miss")

    # 空 values 走宽容回落: 跳过领域校验, task 照样建得出来
    (ws.repo / ".agents" / "skills" / "memory-bank" / "config" / "project.toml"
    ).write_text("[domains]\nvalues = []\n\n[siblings]\ntasks_dirs = []\n", encoding="utf-8", newline="\n")
    loose = ws.cmd("kb.new", "task", "zzz-domain-loose", "--title", "空枚举放行", "--summary", "s", expect=None)
    assert loose.returncode == 0, loose.stdout
    assert "[KB-CONFIG]" in loose.stdout, f"空枚举应打跳过提示, 实际输出:\n{loose.stdout}"
    assert ws.task_path("zzz-domain-loose").is_file()


def test_p5_gate_no_archive_is_red(ws: Workstation) -> None:
    """P5 闸门: 真仓里只改代码、无关联档案 -> rc=1 并指路 kb.new。"""
    changed = ws.touch_change("gate-no-archive")
    rel = changed.relative_to(ws.repo).as_posix()
    before = ws.snapshot()
    result = ws.cmd("kb.gate", rel, expect=None)
    assert result.returncode == 1 and "kb.new" in _text(result)
    assert ws.snapshot() == before, "闸门只读, 红也不写盘"


def test_p5_gate_legacy_md_and_machine_events(ws: Workstation) -> None:
    """P5 闸门两条放行: 存量 .md 档案出清单; 机器区本次有事件绿。"""
    legacy = ws.mb / "tasks" / "26-10-31-memory-bank-legacy.md"
    legacy.write_text(
        "# 存量档案\n\n**Status:** In Progress\n\n## 子任务状态表\n\n"
        "| 步 | 内容 | 状态 |\n|---|---|---|\n| 1 | 旧工位 | Done(2026-10-31) |\n",
        encoding="utf-8",
        newline="\n",
    )
    rel = legacy.relative_to(ws.repo).as_posix()
    # 真正的「存量」= HEAD 里已冻结; 先提交基线, 再在工作树改动它作为本次参与件。
    ws.git("add", rel)
    ws.git("commit", "-q", "-m", "chore: seed frozen legacy archive")
    with legacy.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write("\n## 进度日志\n\n本次只读核对\n")
    out = ws.cmd("kb.gate", rel).stdout
    assert "存量清单" in out and "不批量改" in out and "仍 In Progress: 1" in out
    assert "**Status:** In Progress" in legacy.read_text(encoding="utf-8")

    ws.cmd("kb.new", "plan", "--title", "P5 闸门计划", "--topic", "gate-flow", "--steps", "scan")
    ws.cmd("kb.step", "gate-flow", "scan", "done", "--evidence", "已扫描")
    ws.cmd("kb.wrap", "--topic", "gate-flow", "--did", "闸门收尾")
    paths = [
        p.relative_to(ws.repo).as_posix()
        for p in [ws.task_path("gate-flow"),
                  ws.plan_path("gate-flow"),
                  ws.touch_change("gate-green")]
    ]
    green = ws.cmd("kb.gate", *paths, expect=None)
    assert green.returncode == 0, f"{green.stdout}\n{green.stderr}"
    assert "机器档案 1 份" in green.stdout and "本次新增事件" in green.stdout
