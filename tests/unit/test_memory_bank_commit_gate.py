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
- test_gate_wiring_uses_commands_task_id_and_aggregate_shard: 闸门走 kb.gate task id, 配置标 shard=false, 清单钉死 --from-git(超长清单不能回退 <changed:*>)
- test_from_git_merges_changed_extra_from_env_file: 合流复跑补集经环境变量文件并入 --from-git 清单(去重保序), 越界/符号链接/坏编码 fail-open
- test_from_git_collects_rename_new_path_dedups_and_injects_head: --from-git 取 rename 新路径/去重/注入 HEAD 查表, 失败与混参 fail-closed
- test_from_git_merges_extra_in_main_and_skips_deleted: main 级补集合并与已删除件过滤, ls-tree 失败回落原判据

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
    # 清单来源钉死 --from-git: 全库改名这类提交若回退 <changed:*>, 1793 路径展开 15 万字符
    # 会撞 cmd.exe 8191 上限让硬闸门 STOP/失效 —— 两种形态都认等于把真值放掉。
    task_id = "python <skill-dir:commands>/scripts/run.py run kb.gate -- --from-git"
    block = flow.split('run   = ["' + task_id + '"]', 1)
    assert len(block) == 2, "闸门必须走 commands task id + --from-git, 不在 toml 抄脚本命令"
    assert "shard = false" in block[1].split("[[gates]]", 1)[0], "聚合语义闸门不可分片"


def test_from_git_merges_changed_extra_from_env_file(tmp_path: Path) -> None:
    """合流复跑补集: 远端 rebase 合入文件不产生本地 diff, 须经补集文件并入闸门清单。

    git status 看不到它们; 若漏掉, 合流后第二轮闸门(唯一能扫到的一轮)形同虚设。
    """
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    extra = git_dir / "kb_gate_changed_extra"
    extra.write_text("memory-bank/tasks/a.yaml\nmemory-bank/plans/b.html\n", encoding="utf-8")
    env = {gate.CHANGED_EXTRA_ENV: str(extra)}
    assert gate._read_changed_extra(tmp_path,
                                    env) == ["memory-bank/tasks/a.yaml", "memory-bank/plans/b.html"], "补集路径逐条读入且保序"
    assert gate._read_changed_extra(tmp_path, {}) == [], "未设环境变量 => 首轮闸门不注入补集"
    assert gate._read_changed_extra(tmp_path, {gate.CHANGED_EXTRA_ENV: str(git_dir / "missing")
                                              }) == [], ("补集文件读不到时 fail-open 为空表, 不打断首轮闸门")
    # 越界路径 / 符号链接 / 坏编码 / 超大文件都不许注入
    outside = tmp_path.parent / "outside-extra"
    outside.write_text("memory-bank/tasks/x.md\n", encoding="utf-8")
    assert gate._read_changed_extra(tmp_path,
                                    {gate.CHANGED_EXTRA_ENV: str(outside)}) == [], ("只认 root/.git 内的补集文件, 拒绝仓库外任意路径")
    link = git_dir / "linked-extra"
    try:
        link.symlink_to(outside)
        assert gate._read_changed_extra(tmp_path, {gate.CHANGED_EXTRA_ENV: str(link)}) == [], ("符号链接不认, 防绕界读")
    except OSError:  # 平台不支持符号链接时跳过该分支
        pass
    extra.write_bytes(b"\xff\xfe\x00bad")
    assert gate._read_changed_extra(tmp_path, env) == ["\ufffd\ufffd\x00bad"], "坏字节 replace 解码不抛异常"
    extra.write_text("x" * (gate.CHANGED_EXTRA_MAX_BYTES + 1), encoding="utf-8")
    assert gate._read_changed_extra(tmp_path, env) == [], "超字节上限的补集文件整份拒绝, 不拖垮闸门"


def test_from_git_collects_rename_new_path_dedups_and_injects_head(tmp_path: Path, monkeypatch, capsys) -> None:
    """--from-git 三处新逻辑都要锁: rename 取新路径 / 去重 / HEAD 查表一次性注入。"""
    calls: list[list[str]] = []
    seen_check: dict[str, object] = {}
    # --from-git 现在与 ctx["changed"]=present 同口径过滤已删除件 —— 夹具须落真文件
    for rel in ("memory-bank/tasks/new.md", "memory-bank/plans/x.html"):
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("x", encoding="utf-8")

    class _Proc:
        def __init__(self, rc: int, out: str) -> None:
            self.returncode, self.stdout, self.stderr = rc, out, ""

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        if "status" in argv:
            return _Proc(
                0,
                "R  memory-bank/tasks/old.md -> memory-bank/tasks/new.md\n"
                " M memory-bank/tasks/new.md\n"
                "?? memory-bank/plans/x.html\n",
            )
        return _Proc(0, "memory-bank/tasks/new.md\0memory-bank/tasks/old.md\0")

    def fake_check(root, mb, files, *, head_has_file=None, head_reader=None):
        seen_check["files"] = files
        seen_check["head_has_file"] = head_has_file
        return 0

    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    monkeypatch.setattr(gate, "check", fake_check)
    monkeypatch.delenv(gate.CHANGED_EXTRA_ENV, raising=False)

    rc = gate.main(["check", "--from-git", "--root", str(tmp_path)])
    assert rc == 0, capsys.readouterr()
    assert seen_check["files"] == ["memory-bank/tasks/new.md", "memory-bank/plans/x.html"], "rename 取新路径, 同一新路径的重复行去重"
    head = seen_check["head_has_file"]
    assert callable(head) and head(None, "memory-bank/tasks/new.md") is True
    assert head(None, "memory-bank/tasks/old.md") is True
    assert head(None, "memory-bank/tasks/absent.md") is False, "HEAD 路径集合一次性注入, 不逐文件调 git"
    assert sum(1 for c in calls if "ls-tree" in c) == 1, "HEAD 只取一次"

    # 与位置参数互斥 / status 读失败都要 fail-closed
    assert gate.main(["check", "--from-git", "a.md", "--root", str(tmp_path)]) == 2
    monkeypatch.setattr(
        gate.subprocess,
        "run",
        lambda argv, **kw: _Proc(1, ""),
    )
    assert gate.main(["check", "--from-git", "--root", str(tmp_path)]) == 2


def test_from_git_merges_extra_in_main_and_skips_deleted(tmp_path: Path, monkeypatch) -> None:
    """main 级: 补集真并入 check、与 status 重叠去重、已删除件不进清单、ls-tree 失败回落。"""
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (tmp_path / "memory-bank").mkdir()
    live = tmp_path / "memory-bank" / "live.yaml"
    live.write_text("x", encoding="utf-8")
    extra = git_dir / "kb_gate_changed_extra"
    extra.write_text(
        "memory-bank/live.yaml\nmemory-bank/deleted.yaml\nmemory-bank/only-extra.yaml\n",
        encoding="utf-8",
    )  # 第一条与 status 重叠(去重), 第二条已删(过滤), 第三条仅补集有且真在盘
    only_extra = tmp_path / "memory-bank" / "only-extra.yaml"
    only_extra.write_text("x", encoding="utf-8")
    monkeypatch.setenv(gate.CHANGED_EXTRA_ENV, str(extra))

    class _Proc:
        def __init__(self, rc: int, out: str) -> None:
            self.returncode, self.stdout, self.stderr = rc, out, ""

    def fake_run(argv, **kwargs):
        if "status" in argv:
            return _Proc(
                0,
                " M memory-bank/live.yaml\n"
                " D memory-bank/deleted.yaml\n"
                " D memory-bank/extra.yaml\n",  # extra 这条在补集里但工作树已删 -> 两条都不得入
            )
        return _Proc(0, "memory-bank/live.yaml\0")

    seen: dict[str, object] = {}
    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    monkeypatch.setattr(
        gate,
        "check",
        lambda root, mb, files, *, head_has_file=None, head_reader=None:
        (seen.update(files=files, head_has_file=head_has_file) or 0),
    )
    assert gate.main(["check", "--from-git", "--root", str(tmp_path)]) == 0
    # 仅补集有的路径必须进来 —— 删掉 main 的合并循环, 这条断言立即变红(不再假绿)
    assert seen["files"] == ["memory-bank/live.yaml", "memory-bank/only-extra.yaml"], seen

    # ls-tree 读失败 => 不注入查表闭包, 走 check 原 fail-closed 判据
    def fake_run_ls_fail(argv, **kwargs):
        if "status" in argv:
            return _Proc(0, " M memory-bank/live.yaml\n")
        return _Proc(1, "")

    monkeypatch.setattr(gate.subprocess, "run", fake_run_ls_fail)
    assert gate.main(["check", "--from-git", "--root", str(tmp_path)]) == 0
    assert seen["head_has_file"] is None, "HEAD 集合读失败时不得注入空集合(那会把存量件全判新档)"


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
