"""test_memory_bank_commit_gate 测试计划: P5 只读提交闸门 (计划 26-12-01-2202 §04 / D15-D20)。

进程内 import 新闸门模块, 临时 memory-bank 夹具 + 注入的 HEAD 事件读取器 —— 不起子进程,
不碰真实仓库, 红绿与零写入都逐字节可验。时间从实现侧 timekit 派生, 断言不写死日期。

## 测试计划

- test_no_archive_commit_is_red_and_points_to_kb_new: 代码改动无关联档案 -> rc=1 指路 kb.new, 零写入
- test_machine_zone_without_new_event_is_red: 改了机器区但本次无新事件 -> rc=1 指路补记账, 零写入
- test_machine_zone_with_new_event_is_green: 本次有 kb.step/kb.wrap 新事件 -> rc=0 且报事件数, 零写入
- test_done_without_wrap_reuses_require_wrap_check: Done 缺 kb.wrap 即使有新事件仍红(P4 检查面复用)
- test_legacy_md_participation_is_green_with_inventory: 存量 .md 参与 -> 放行并出清单, 存量件零改动
- test_inventory_counts_drift_and_samples_paths: 只读清单给总数/漂移数/抽样路径, --all 展开
- test_gate_wiring_uses_commands_task_id_and_aggregate_shard: 闸门走 kb.gate task id, 配置标 shard=false
- test_new_md_cannot_impersonate_frozen_legacy: 新建 tasks/*.md 不算存量, 不能绕开无档案硬拦
- test_unreadable_head_baseline_fails_closed: HEAD 事件基线读不到时不能把旧事件算本次, 判红
- test_new_task_yaml_with_zero_events_is_green: 新建 task 档案本身即本次机器产物, 不误拦首步前建档
- test_safety_probe_is_exact_not_argv_membership: --safety 仅精确探针短路, 位置参数同名不绕过闸门
- test_head_existence_failure_is_tri_state_none: HEAD 存在性读失败是三态 None, 不当新档
- test_head_events_fail_closed_when_path_exists_but_show_fails: 路径存在但内容读失败不返回空基线
- test_head_existence_unreadable_fails_closed: 闸门在存在性不可读时判红
- test_hand_edited_yaml_error_hides_absolute_path: 手改 YAML 诊断只给相对路径与类别
- test_inventory_all_expands_every_drift_path: --all 展开全部漂移路径且无截断提示
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from kb_test_support import ROOT, SKILL_SCRIPTS, _p2_fixture, _timekit

if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

import task_yaml  # noqa: E402
import timekit  # noqa: E402

import check_commit_gate as gate  # noqa: E402

TOPIC = "gate-topic"


def _snap(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _task(tmp_path: Path, *, done: bool = False, wrap: bool = True) -> tuple[Path, Path, Path]:
    """机器 YAML + 空 HEAD 事件基线; done=True 给一份 Done 任务, wrap=False 漏 kb.wrap。"""
    root = tmp_path
    mb = _p2_fixture(root)
    tk = _timekit()
    now = tk.now().strftime(timekit.TIME_FMT)
    steps = [{"id": "verify", "state": "done" if done else "open", "evidence": "e" if done else "", "updated": now}]
    events = []
    if done:
        events.append({
            "time": now,
            "command": "kb.step",
            "step": "verify",
            "from": "open",
            "to": "done",
        })
    if wrap:
        events.append({"time": now, "command": "kb.wrap", "step": "", "from": "", "to": "收尾"})
    doc = task_yaml.new_document(
        TOPIC,
        steps=steps,
        events=events,
        status="Done" if done else "Open",
        moment=tk.now(),
    )
    path = mb / "tasks" / "26-12-02-memory-bank-gate-topic.yaml"
    task_yaml.write(path, doc)
    return root, mb, path


def _head_same_as_file(root: Path, rel: str):
    """模拟 HEAD 已含当前全部事件(本次没有新增记账)。"""
    path = root / rel
    keys = gate._event_keys(task_yaml.read(path))
    return lambda _root, _rel: keys


def _head_empty(_root: Path, _rel: str):
    return []


def _head_unreadable(_root: Path, _rel: str):
    return None


def _head_has_file_true(_root: Path, _rel: str) -> bool:
    return True


def _head_has_file_false(_root: Path, _rel: str) -> bool:
    return False


def _head_has_file_none(_root: Path, _rel: str):
    return None


def _legacy(mb: Path, *, all_done: bool, name: str = "26-10-31-memory-bank-legacy.md") -> Path:
    rows = "| 1 | 旧工位 | Done(2026-10-31) |" if all_done else "| 1 | 旧工位 | In Progress |"
    path = mb / "tasks" / name
    path.write_text(
        "# 存量档案\n\n**Status:** In Progress\n\n## 子任务状态表\n\n"
        "| 步 | 内容 | 状态 |\n|---|---|---|\n" + rows + "\n\n## 进度日志\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


def test_no_archive_commit_is_red_and_points_to_kb_new(tmp_path: Path, capsys) -> None:
    root = _p2_fixture(tmp_path).parent
    code = root / "src" / "fix.py"
    code.parent.mkdir()
    code.write_text("x = 1\n", encoding="utf-8")
    before = _snap(root)
    rc = gate.check(
        root, root / "memory-bank", ["src/fix.py"], head_reader=_head_empty, head_has_file=_head_has_file_false
    )
    err = capsys.readouterr().err
    assert rc == 1 and "kb.new" in err and "未关联" in err
    assert _snap(root) == before, "闸门只读, 失败也不落任何文件"


def test_machine_zone_without_new_event_is_red(tmp_path: Path, capsys) -> None:
    root, mb, path = _task(tmp_path)
    before = _snap(root)
    rel = path.relative_to(root).as_posix()
    rc = gate.check(root, mb, [rel], head_reader=_head_same_as_file(root, rel), head_has_file=_head_has_file_true)
    err = capsys.readouterr().err
    assert rc == 1 and "kb.wrap" in err and "kb.step" in err
    assert "没有新增已知记账事件" in err
    assert _snap(root) == before


def test_machine_zone_with_new_event_is_green(tmp_path: Path, capsys) -> None:
    root, mb, path = _task(tmp_path)
    before = _snap(root)
    rc = gate.check(
        root, mb, [path.relative_to(root).as_posix()], head_reader=_head_empty, head_has_file=_head_has_file_false
    )
    out = capsys.readouterr().out
    assert rc == 0 and "本次新增事件" in out
    assert _snap(root) == before


def test_done_without_wrap_reuses_require_wrap_check(tmp_path: Path, capsys) -> None:
    root, mb, path = _task(tmp_path, done=True, wrap=False)
    before = _snap(root)
    rc = gate.check(
        root, mb, [path.relative_to(root).as_posix()], head_reader=_head_empty, head_has_file=_head_has_file_false
    )
    err = capsys.readouterr().err
    assert rc == 1 and "kb.wrap" in err, "P4 --require-wrap 检查面被闸门复用"
    assert _snap(root) == before


def test_legacy_md_participation_is_green_with_inventory(tmp_path: Path, capsys) -> None:
    root = _p2_fixture(tmp_path).parent
    mb = root / "memory-bank"
    path = _legacy(mb, all_done=True)
    before = _snap(root)
    rc = gate.check(
        root, mb, [path.relative_to(root).as_posix()], head_reader=_head_empty, head_has_file=_head_has_file_true
    )
    out = capsys.readouterr().out
    assert rc == 0 and "存量清单" in out and "不批量改" in out
    assert "子任务全 Done 仍 In Progress: 1" in out
    assert _snap(root) == before, "存量档案只读, 不批量迁移/不写"


def test_inventory_counts_drift_and_samples_paths(tmp_path: Path, capsys) -> None:
    root = _p2_fixture(tmp_path).parent
    mb = root / "memory-bank"
    drift = _legacy(mb, all_done=True)
    _legacy(mb, all_done=False, name="26-11-01-memory-bank-other.md")
    assert gate.main(["inventory", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert ".md 档案 2 份" in out and "仍 In Progress 1 份" in out
    assert drift.relative_to(root).as_posix() in out, "抽样路径可读"


def test_gate_wiring_uses_commands_task_id_and_aggregate_shard() -> None:
    kb_cfg = (ROOT / ".commands" / "kb" / "config.toml").read_text(encoding="utf-8")
    assert '[tasks."kb.gate"]' in kb_cfg and '[tasks."kb.legacy"]' in kb_cfg
    assert "check_commit_gate.py check <args>" in kb_cfg
    flow = (ROOT / ".commands" / "my-commit-flow" / ".my-commit-flow.toml").read_text(encoding="utf-8")
    block = flow.split("run   = [\"python <skill-dir:commands>/scripts/run.py run kb.gate -- <changed:*>\"]", 1)
    assert len(block) == 2, "闸门必须走 commands task id, 不在 toml 抄脚本命令"
    assert "shard = false" in block[1].split("[[gates]]", 1)[0], "聚合语义闸门不可分片"


def test_new_md_cannot_impersonate_frozen_legacy(tmp_path: Path, capsys) -> None:
    """新建的 tasks/*.md 不是冻结存量, 不得用它绕开无档案硬拦。"""
    root = _p2_fixture(tmp_path).parent
    mb = root / "memory-bank"
    junk = _legacy(mb, all_done=True, name="26-12-02-memory-bank-junk.md")
    code = root / "src" / "fix.py"
    code.parent.mkdir()
    code.write_text("x = 1\n", encoding="utf-8")
    before = _snap(root)
    rc = gate.check(
        root,
        mb, ["src/fix.py", junk.relative_to(root).as_posix()],
        head_reader=_head_empty,
        head_has_file=_head_has_file_false
    )
    err = capsys.readouterr().err
    assert rc == 1 and "未关联" in err and "kb.new" in err
    assert _snap(root) == before


def test_unreadable_head_baseline_fails_closed(tmp_path: Path, capsys) -> None:
    """HEAD 事件读不到时不能把旧事件算本次: fail-closed 判红。"""
    root, mb, path = _task(tmp_path)
    before = _snap(root)
    rc = gate.check(
        root, mb, [path.relative_to(root).as_posix()], head_reader=_head_unreadable, head_has_file=_head_has_file_true
    )
    err = capsys.readouterr().err
    assert rc == 1 and "无法证明事件属于本次" in err
    assert _snap(root) == before


def test_new_task_yaml_with_zero_events_is_green(tmp_path: Path, capsys) -> None:
    """kb.new 建档尚未 kb.step: 新 task 档案本身就是本次机器产物, 不误拦。"""
    root = tmp_path
    mb = _p2_fixture(root)
    now = _timekit().now().strftime(timekit.TIME_FMT)
    steps = [{"id": "verify", "state": "open", "evidence": "", "updated": now}]
    path = mb / "tasks" / "26-12-02-memory-bank-new-only.yaml"
    task_yaml.write(path, task_yaml.new_document("new-only", steps=steps, moment=_timekit().now()))
    before = _snap(root)
    rc = gate.check(
        root, mb, [path.relative_to(root).as_posix()], head_reader=_head_empty, head_has_file=_head_has_file_false
    )
    out = capsys.readouterr().out
    assert rc == 0 and "新建 task 档案即本次机器产物" in out, out
    assert _snap(root) == before


def test_safety_probe_is_exact_not_argv_membership(tmp_path: Path, capsys) -> None:
    """--safety 只对裸探针生效; 位置参数里的同名文件不得绕过真闸门。"""
    assert gate.main(["--safety"]) == 0
    assert capsys.readouterr().out.strip() == "read-only-default"
    with pytest.raises(SystemExit) as exc:
        gate.main(["check", "--safety", "src/--safety", "--root", str(tmp_path)])
    assert exc.value.code == 2


def test_head_existence_failure_is_tri_state_none(monkeypatch, tmp_path: Path) -> None:
    """HEAD 可读但 ls-tree 异常 -> None; 只有成功且输出为空才明确判「无此路径」。"""
    state = {"rc": 128, "found": False}

    def fake_run(argv, **_kwargs):
        if argv[:2] == ["git", "rev-parse"]:
            return SimpleNamespace(returncode=0, stdout="")
        assert argv[:2] == ["git", "ls-tree"]
        if state["rc"] != 0:
            return SimpleNamespace(returncode=state["rc"], stdout="")
        rel = argv[-1]
        return SimpleNamespace(returncode=0, stdout=f"{rel}\0" if state["found"] else "")

    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    rel = "memory-bank/tasks/gate-topic.yaml"
    assert gate._git_head_has_file(tmp_path, rel) is None
    state.update(rc=0, found=False)
    assert gate._git_head_has_file(tmp_path, rel) is False
    state["found"] = True
    assert gate._git_head_has_file(tmp_path, rel) is True


def test_head_events_fail_closed_when_path_exists_but_show_fails(monkeypatch, tmp_path: Path) -> None:
    """路径已确认存在却读不出 HEAD 内容时返回 None, 不能伪装成新档空基线。"""
    monkeypatch.setattr(gate, "_git_head_has_file", lambda _root, _rel: True)

    def fake_run(argv, **_kwargs):
        assert argv[:2] == ["git", "show"]
        return SimpleNamespace(returncode=1, stdout="")

    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    assert gate._git_head_events(tmp_path, "memory-bank/tasks/gate-topic.yaml") is None


def test_head_existence_unreadable_fails_closed(tmp_path: Path, capsys) -> None:
    root, mb, path = _task(tmp_path)
    before = _snap(root)
    rc = gate.check(
        root,
        mb,
        [path.relative_to(root).as_posix()],
        head_reader=_head_empty,
        head_has_file=_head_has_file_none,
    )
    err = capsys.readouterr().err
    assert rc == 1 and "存在性不可读" in err and "fail-closed" in err
    assert _snap(root) == before


def test_hand_edited_yaml_error_hides_absolute_path(tmp_path: Path, capsys) -> None:
    """手改 YAML 的诊断只给相对路径 + 类别, 不把异常里的绝对路径泄进 CI 日志。"""
    root, mb, path = _task(tmp_path)
    original_checksum = task_yaml.read(path)["checksum"]
    text = path.read_text(encoding="utf-8")
    assert original_checksum in text
    path.write_text(text.replace(original_checksum, "bad-checksum", 1), encoding="utf-8", newline="\n")
    before = _snap(root)
    rc = gate.check(
        root,
        mb,
        [path.relative_to(root).as_posix()],
        head_reader=_head_empty,
        head_has_file=_head_has_file_true,
    )
    err = capsys.readouterr().err
    assert rc == 1 and "checksum 不匹配" in err
    assert str(root) not in err and str(path) not in err
    assert _snap(root) == before


def test_inventory_all_expands_every_drift_path(tmp_path: Path, capsys) -> None:
    """--all 分支展开超过抽样上限的全部漂移路径, 且不再打印截断提示。"""
    root = _p2_fixture(tmp_path).parent
    mb = root / "memory-bank"
    drift = [
        _legacy(mb, all_done=True, name=f"26-11-{i:02d}-memory-bank-drift.md")
        for i in range(gate.INVENTORY_SAMPLE + 2)
    ]
    assert gate.main(["inventory", "--all", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    for path in drift:
        assert path.relative_to(root).as_posix() in out
    assert "其余" not in out
