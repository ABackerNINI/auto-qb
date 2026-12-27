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
- test_batch_file_is_authoritative_when_promised: 合流复跑轮本批清单文件: 没设环境变量=没递清单; 设了必须整份读到, 越界/符号链接/超大/坏编码/非法路径一律抛错
- test_from_git_batch_file_unreadable_fails_closed_in_main: 清单文件读不到 rc=2 且不进入判定(空清单会放行, 不能当空继续)
- test_from_git_batch_all_missing_fails_closed_in_main: 承诺了非空清单却一条都不在工作区 rc=2, 不按「无改动」放行
- test_from_git_batch_partially_missing_fails_closed_in_main: 清单一部分不在工作区同样 rc=2(残缺清单 = 少判本批), 缺得多只抽样点名
- test_from_git_status_rows_unparseable_fails_closed_in_main: git status 行解析不出路径/对不上工作区 rc=2, 不当「无改动」放行
- test_from_git_dangling_symlink_only_is_red_not_clean: 只有悬空符号链接的批次判红并点名 —— 放行只留给 status 一行都没报的真·无改动
- test_gate_script_pins_utf8_on_git_output: 闸门内 git 输出显式 UTF-8 解码(裸 text=True 会把中文路径解坏而漏判)
- test_from_git_collects_rename_new_path_dedups_and_injects_head: --from-git 取 rename 新路径/去重/注入基线查表, 失败与混参 fail-closed
- test_from_git_merges_batch_in_main_and_skips_deleted: main 级清单文件合并与已删除件过滤, ls-tree 失败回落原判据
- test_from_git_clean_tree_passes_with_explicit_line: git 确认无改动 -> 放行并明示「无可判对象」
- test_from_git_delete_only_is_red_with_count: 有改动但全是删除 -> 判红并指明删除件数, 不误报「未关联」
- test_positional_empty_list_is_red_as_missing: 位置参数零个文件 -> 判红指路(多半是漏传)
- test_gate_base_pin_rules: 基线钉子只认「40 位哈希且本仓读得到」, 否则回落 HEAD; git 超时/起不来也回落
- test_pinned_base_fail_closed_messages_name_the_baseline: 钉了基线的 fail-closed 文案点名基线短哈希, 不写死 HEAD
- test_rerun_contract_pinned_base_restores_first_round_verdict: 树已净 + 清单文件 + 钉基线 => 本批追加的事件算本次新增(与首轮同一结论); 不钉基线 => 假红
- test_rerun_contract_new_archive_needs_pinned_base: 同契约的新档路: 钉基线才算新档(零事件放行), 不钉 => 被当成存量且零事件判红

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

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from kb_test_support import SKILL_ROOT, ROOT, SKILL_SCRIPTS, _p2_fixture, _timekit

import ast

_TEXT_SUBPROCESS_FUNCS = {"run", "check_output", "check_call", "Popen"}
_TEXT_SUBPROCESS_REQUIRED = {"encoding": "utf-8", "errors": "replace"}


def check_text_subprocess(path: Path, source: str) -> list[str]:
    """文本模式子进程必须显式 encoding='utf-8' + errors='replace' (口径同项目守卫)。"""
    out: list[str] = []
    rel = path.name
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else "")
        if name not in _TEXT_SUBPROCESS_FUNCS:
            continue
        kws = {kw.arg: kw.value for kw in node.keywords if kw.arg}
        modes = [kws[k] for k in ("text", "universal_newlines") if k in kws]
        if not any(isinstance(m, ast.Constant) and m.value is True for m in modes):
            continue
        missing = [key for key in _TEXT_SUBPROCESS_REQUIRED if key not in kws]
        if missing:
            out.append(f"{rel}:{node.lineno}: text=True 缺 {'/'.join(missing)}")
            continue
        for key, want in _TEXT_SUBPROCESS_REQUIRED.items():
            got = kws[key]
            if not (isinstance(got, ast.Constant) and got.value == want):
                out.append(f"{rel}:{node.lineno}: text=True 的 {key} 不是字面量 {want!r}")
    return out


if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

import task_yaml  # noqa: E402
import timekit  # noqa: E402

import check_commit_gate as gate  # noqa: E402

TOPIC = "gate-topic"


@pytest.fixture(autouse=True)
def _no_inherited_gate_channel(monkeypatch) -> None:
    """清掉可能从外层 ship.commit 合流复跑轮继承来的两条闸门通道变量。

    本文件会在 ship.commit 的复跑轮里当闸门真跑(test.full) —— 那时进程环境里带着**真实仓库**的清单文件
    路径与基线哈希。闸门设了清单变量就必须读到、读不到即 fail-closed: 不清的话临时目录里每条 --from-git
    用例都以「清单读不到」判红, 且只在分叉提交的复跑轮冒头。
    """
    monkeypatch.delenv(gate.BATCH_FILE_ENV, raising=False)
    monkeypatch.delenv(gate.GATE_BASE_ENV, raising=False)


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


class _Proc:
    def __init__(self, rc: int, out: str) -> None:
        self.returncode, self.stdout, self.stderr = rc, out, ""


def _git_ok(argv, **_kwargs) -> _Proc:
    """git 全部成功且无输出(干净树 / 空基线)的替身。"""
    return _Proc(0, "")


def test_batch_file_is_authoritative_when_promised(tmp_path: Path, monkeypatch) -> None:
    """合流复跑轮的本批清单: 没设环境变量 = 调用方没递清单; 设了就必须整份读到, 读不到抛错。

    不能 fail-open(issue 26-12-12-1310): 空清单在「git 确认无改动」时放行, 读不到被当成空就等于
    复跑轮不判本批。
    """
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    batch = git_dir / "kb_gate_batch"
    batch.write_text("memory-bank/tasks/a.yaml\nmemory-bank/plans/b.html\n", encoding="utf-8")
    env = {gate.BATCH_FILE_ENV: str(batch)}
    assert gate._read_batch_file(tmp_path, env) == ["memory-bank/tasks/a.yaml", "memory-bank/plans/b.html"], "清单逐条读入且保序"
    assert gate._read_batch_file(tmp_path, {}) == [], "未设环境变量 => 调用方没递清单"
    relative = {gate.BATCH_FILE_ENV: str(Path(".git") / "kb_gate_batch")}
    assert gate._read_batch_file(tmp_path,
                                 relative) == ["memory-bank/tasks/a.yaml", "memory-bank/plans/b.html"], "相对路径按仓库根解"
    batch.write_text("\n\n", encoding="utf-8")
    assert gate._read_batch_file(tmp_path, env) == [], "清单文件为空 = 本批确实没有可判文件"

    def refused(env_override: dict, why: str) -> None:
        with pytest.raises(gate.BatchFileError) as excinfo:
            gate._read_batch_file(tmp_path, env_override)
        assert why in str(excinfo.value), "拒绝原因要指名是哪一条不合规"

    refused({gate.BATCH_FILE_ENV: str(git_dir / "missing")}, "清单文件不存在或不是普通文件")
    refused({gate.BATCH_FILE_ENV: str(tmp_path / "kb_gate_batch")}, "清单文件不在本仓 .git 目录内")  # 仓库根下也不行
    outside = tmp_path.parent / "outside-batch"
    outside.write_text("memory-bank/tasks/x.md\n", encoding="utf-8")
    refused({gate.BATCH_FILE_ENV: str(outside)}, "清单文件不在本仓 .git 目录内")
    link = git_dir / "linked-batch"
    try:
        link.symlink_to(outside)
        refused({gate.BATCH_FILE_ENV: str(link)}, "不在本仓 .git 目录内")  # 符号链接按解析后的真实位置判
    except OSError:  # 平台不支持符号链接时跳过该分支
        pass
    monkeypatch.setattr(gate, "BATCH_FILE_MAX_BYTES", 16)
    batch.write_text("memory-bank/tasks/a.yaml\n", encoding="utf-8")
    read_calls: list[Path] = []
    real_read_bytes = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: read_calls.append(self) or real_read_bytes(self))
    refused(env, "清单文件超过字节上限")
    assert read_calls == [], "超大清单先看大小再拒, 不整份读进内存"
    monkeypatch.setattr(Path, "read_bytes", real_read_bytes)
    monkeypatch.setattr(gate, "BATCH_FILE_MAX_LINES", 2)
    batch.write_text("a\nb\nc\n", encoding="utf-8")
    refused(env, "清单文件超过行数上限")
    batch.write_bytes(b"a\x00b")
    refused(env, "清单文件含 NUL 字节")
    batch.write_bytes(b"\xff\xfebad")
    refused(env, "清单文件不是 UTF-8")
    for bad in (
        b"/etc/passwd\n",
        b"C:/x\n",
        b"C:\\x\n",
        b"\\\\srv\\share\\x\n",
        b"../x\n",
        b"..\\x\n",
        b"C:x\n",
    ):
        batch.write_bytes(bad)
        refused(env, "不是仓库相对路径")  # 绝对路径 / 盘符相对 / UNC / 上跳
    batch.write_bytes(b"../SECRET-TOKEN\n")
    with pytest.raises(gate.BatchFileError) as excinfo:
        gate._read_batch_file(tmp_path, env)
    assert "SECRET-TOKEN" not in str(excinfo.value), "拒绝信息只报行号, 不回显清单内容"


def test_from_git_batch_file_unreadable_fails_closed_in_main(tmp_path: Path, monkeypatch, capsys) -> None:
    """设了清单文件却读不到: rc=2 且不进入判定 —— 不能把读不到当成空清单放行。"""
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    monkeypatch.setenv(gate.BATCH_FILE_ENV, str(git_dir / "missing"))
    monkeypatch.setattr(gate.subprocess, "run", _git_ok)
    judged = []
    monkeypatch.setattr(gate, "check", lambda *a, **kw: judged.append(1) or 0)
    assert gate.main(["check", "--from-git", "--root", str(tmp_path)]) == 2
    assert "本批清单文件读不到" in capsys.readouterr().err
    assert judged == [], "清单读不到时不得进入判定(空清单会被放行)"


def test_from_git_batch_all_missing_fails_closed_in_main(tmp_path: Path, monkeypatch, capsys) -> None:
    """承诺了非空清单却一条都不在工作区: 不是「无改动」, 是清单与树对不上 —— rc=2, 不按空清单放行。"""
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (git_dir / "kb_gate_batch").write_text("memory-bank/tasks/gone.yaml\n", encoding="utf-8")
    monkeypatch.setenv(gate.BATCH_FILE_ENV, str(git_dir / "kb_gate_batch"))
    monkeypatch.setattr(gate.subprocess, "run", _git_ok)
    judged = []
    monkeypatch.setattr(gate, "check", lambda *a, **kw: judged.append(1) or 0)
    assert gate.main(["check", "--from-git", "--root", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert "本批清单 1/1 条不在工作区(memory-bank/tasks/gone.yaml)" in err
    assert judged == [], "清单与树对不上时不得进入判定(空清单会被放行)"


def test_from_git_batch_partially_missing_fails_closed_in_main(tmp_path: Path, monkeypatch, capsys) -> None:
    """清单里只有一部分不在工作区(合流时被远端改名/删除)同样 rc=2: 带着残缺清单往下判 = 少判本批文件。
    缺得多了只抽样点名并给总数。"""
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (tmp_path / "memory-bank").mkdir()
    (tmp_path / "memory-bank" / "live.yaml").write_text("x", encoding="utf-8")
    gone = [f"memory-bank/plans/gone-{index}.html" for index in range(7)]
    batch = git_dir / "kb_gate_batch"
    batch.write_text("memory-bank/live.yaml\n" + "\n".join(gone) + "\n", encoding="utf-8")
    monkeypatch.setenv(gate.BATCH_FILE_ENV, str(batch))
    monkeypatch.setattr(gate.subprocess, "run", _git_ok)
    judged = []
    monkeypatch.setattr(gate, "check", lambda *a, **kw: judged.append(1) or 0)
    assert gate.main(["check", "--from-git", "--root", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert "本批清单 7/8 条不在工作区(memory-bank/plans/gone-0.html" in err and "等 7 条" in err, err
    assert "gone-5.html" not in err, "抽样只点名前 5 条"
    assert judged == [], "残缺清单不得进入判定"


def test_from_git_status_rows_unparseable_fails_closed_in_main(tmp_path: Path, monkeypatch, capsys) -> None:
    """git status 有行解析不出路径、或路径对不上工作区: rc=2 —— 当成「无改动」放行等于不判本批。

    对不上工作区的典型: 非 UTF-8 宿主上中文路径被按 locale 解坏, 盘上找不到那个路径。
    """
    judged = []
    monkeypatch.setattr(gate, "check", lambda *a, **kw: judged.append(1) or 0)
    for status in (" M memory-bank/tasks/\ufffd\ufffd.yaml\n", "M \n"):
        monkeypatch.setattr(gate.subprocess, "run", lambda argv, status=status, **kw: _Proc(0, status))
        assert gate.main(["check", "--from-git", "--root", str(tmp_path)]) == 2, status
        assert "git status 有 1/1 行解析不出路径或对不上工作区" in capsys.readouterr().err
    assert judged == []


def test_from_git_dangling_symlink_only_is_red_not_clean(tmp_path: Path, monkeypatch, capsys) -> None:
    """只有悬空符号链接的批次: 它不入检查面, 但 git 有改动 —— 判红并点名。

    放行只留给 status 一行都没报的真·无改动: 把它报成「git 无改动」等于这种批次不经任何记账就能提交。
    """
    dangling = tmp_path / "dangling"
    try:
        dangling.symlink_to(tmp_path / "nowhere")
    except OSError:
        pytest.skip("平台不支持符号链接, 造不出悬空链接形态")
    monkeypatch.setattr(gate.subprocess, "run", lambda argv, **kw: _Proc(0, "?? dangling\n"))
    assert gate.main(["check", "--from-git", "--root", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert "本批只有 1 个悬空符号链接" in captured.err, captured.err
    assert "无可判对象" not in captured.out
    # 删除件与悬空链接混在一批: 两种都点名
    monkeypatch.setattr(gate.subprocess, "run", lambda argv, **kw: _Proc(0, "?? dangling\n D a.txt\n"))
    assert gate.main(["check", "--from-git", "--root", str(tmp_path)]) == 1
    assert "本批只有 1 个删除件 与 1 个悬空符号链接" in capsys.readouterr().err


def test_gate_script_pins_utf8_on_git_output(tmp_path: Path, monkeypatch) -> None:
    """闸门内 git 输出一律按 UTF-8 解码: git 输出的是 UTF-8 路径, 裸 text=True 交给 locale 猜 —— 中文
    Windows 宿主上中文路径被解坏, 对不上盘就被漏判(kb.pit show console-encoding-python-utf-8-text-true-locale)。"""
    source = Path(gate.__file__).resolve().read_text(encoding="utf-8")
    assert check_text_subprocess(Path(gate.__file__).resolve(), source) == [], "闸门脚本的文本子进程必须显式 utf-8 + replace"
    seen: dict[str, object] = {}
    monkeypatch.setattr(gate.subprocess, "run", lambda argv, **kw: seen.update(kw) or _Proc(0, ""))
    gate._git("status", cwd=tmp_path)
    assert seen["encoding"] == "utf-8" and seen["errors"] == "replace", "单点 _git 的解码口径"


def test_from_git_clean_tree_passes_with_explicit_line(tmp_path: Path, monkeypatch, capsys) -> None:
    """git 确认无改动(干净树上手跑): 放行并明示「无可判对象」, 不再报「未关联任何 task, 先去建档」。"""
    monkeypatch.setattr(gate.subprocess, "run", _git_ok)
    assert gate.main(["check", "--from-git", "--root", str(tmp_path)]) == 0
    captured = capsys.readouterr()
    assert "本次改动 0 个文件" in captured.out and "无可判对象" in captured.out
    assert "未关联" not in captured.err


def test_from_git_delete_only_is_red_with_count(tmp_path: Path, monkeypatch, capsys) -> None:
    """有改动但全是删除: 判红(纯删除批次同样要有记账事件), 文案指明删除件数, 不误报「未关联」。"""
    monkeypatch.setattr(
        gate.subprocess,
        "run",
        lambda argv, **kw: _Proc(0, " D a.txt\nD  memory-bank/tasks/old.yaml\n"),  # 未暂存删除 + 已暂存删除
    )
    assert gate.main(["check", "--from-git", "--root", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "本批只有 2 个删除件" in err and "未关联" not in err and "kb.step" in err


def test_positional_empty_list_is_red_as_missing(tmp_path: Path, monkeypatch, capsys) -> None:
    """位置参数模式零个文件 = 调用方没给清单(多半漏传): 判红并指路, 不当成「无改动」放行。"""
    assert gate.main(["check", "--root", str(tmp_path)]) == 1
    assert "未给改动清单" in capsys.readouterr().err


def test_gate_base_pin_rules(monkeypatch, tmp_path: Path) -> None:
    """基线钉子只认「40 位哈希且本仓读得到」: 没设 / 非法值 / 对象读不到 => 回落 HEAD。"""
    readable = {"ok": True}

    def fake_run(argv, **_kwargs):
        return SimpleNamespace(returncode=0 if readable["ok"] else 128, stdout="")

    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    sha = "0123456789abcdef0123456789abcdef01234567"
    assert gate._gate_base(tmp_path, {}) == "HEAD", "没设 => HEAD"
    assert gate._gate_base(tmp_path, {gate.GATE_BASE_ENV: "HEAD"}) == "HEAD"
    assert gate._gate_base(tmp_path, {gate.GATE_BASE_ENV: "--upload-pack=evil"}) == "HEAD", "非法值不进 git argv"
    assert gate._gate_base(tmp_path, {gate.GATE_BASE_ENV: sha[:8]}) == "HEAD"
    assert gate._gate_base(tmp_path, {gate.GATE_BASE_ENV: sha}) == sha
    readable["ok"] = False
    assert gate._gate_base(tmp_path, {gate.GATE_BASE_ENV: sha}) == "HEAD", "对象在本仓读不到 => 回落 HEAD"

    def git_hangs(argv, **_kwargs):
        raise subprocess.TimeoutExpired(argv, 20)

    monkeypatch.setattr(gate.subprocess, "run", git_hangs)
    assert gate._gate_base(tmp_path, {gate.GATE_BASE_ENV: sha}) == "HEAD", "git 超时 => 回落 HEAD, 不抛"
    monkeypatch.setattr(gate.subprocess, "run", lambda argv, **kw: (_ for _ in ()).throw(OSError("git 不在")))
    assert gate._gate_base(tmp_path, {gate.GATE_BASE_ENV: sha}) == "HEAD", "git 起不来 => 回落 HEAD, 不抛"


def test_pinned_base_fail_closed_messages_name_the_baseline(tmp_path: Path, capsys) -> None:
    """钉了基线时的 fail-closed 文案点名那条基线(短哈希), 不再写死 HEAD —— 否则排障的人会去查错的提交。"""
    sha = "0123456789abcdef0123456789abcdef01234567"
    root, mb, path = _task(tmp_path)
    rel = path.relative_to(root).as_posix()
    rc = gate.check(root, mb, [rel], head_reader=_head_unreadable, head_has_file=_head_has_file_true, base=sha)
    err = capsys.readouterr().err
    assert rc == 1 and f"{rel}: 基线 {sha[:8]} 事件基线不可读" in err and "不要用本闸门放行" in err, err
    rc = gate.check(root, mb, [rel], head_reader=_head_empty, head_has_file=_head_has_file_none, base=sha)
    err = capsys.readouterr().err
    assert rc == 1 and f"{rel}: 基线 {sha[:8]} 档案存在性不可读" in err and "不要用本闸门放行" in err, err
    assert "HEAD 档案存在性不可读" not in err, "钉了基线就不该再说是 HEAD 读不到"


def test_rerun_contract_pinned_base_restores_first_round_verdict(tmp_path: Path, monkeypatch, capsys) -> None:
    """合流复跑轮的契约(issue 26-12-12-1310): 树已净 + 清单来自清单文件 + 基线钉在提交前 HEAD。

    HEAD 已含本批提交: 拿 HEAD 当基线, 本批追加的事件不算新增、本批新建的档案成了「存量且零事件」,
    两种都是首轮绿、复跑红的假红; 钉回提交前 HEAD => 与首轮同一结论。
    """
    sha = "0123456789abcdef0123456789abcdef01234567"
    root, mb, path = _task(tmp_path)  # 现状: 档案里已有本批追加的 kb.wrap 事件
    rel = path.relative_to(root).as_posix()
    current = path.read_text(encoding="utf-8")
    before = tmp_path / "before.yaml"
    task_yaml.write(
        before, task_yaml.new_document(TOPIC, steps=task_yaml.make_steps(["verify"]), moment=_timekit().now())
    )
    baseline = before.read_text(encoding="utf-8")  # 提交前 HEAD 里的同一份档案: 还没有那条事件
    git_dir = root / ".git"
    git_dir.mkdir()
    (git_dir / "kb_gate_batch").write_text(rel + "\n", encoding="utf-8")
    monkeypatch.setenv(gate.BATCH_FILE_ENV, str(git_dir / "kb_gate_batch"))

    def fake_run(argv, **_kwargs):
        if "status" in argv:
            return _Proc(0, "")  # 提交之后树已净, git status 看不到本批文件
        if "ls-tree" in argv:
            return _Proc(0, f"{rel}\0")
        if "show" in argv:
            return _Proc(0, baseline if argv[2].startswith(sha) else current)
        return _Proc(0, "")  # rev-parse --verify

    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    monkeypatch.setenv(gate.GATE_BASE_ENV, sha)
    assert gate.main(["check", "--from-git", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "本次新增事件 1 份" in out and f"基线 {sha[:8]}" in out, out
    monkeypatch.delenv(gate.GATE_BASE_ENV)
    assert gate.main(["check", "--from-git", "--root", str(root)]) == 1
    assert "没有新增已知记账事件" in capsys.readouterr().err, "不钉基线 = 复跑轮的假红"


def test_rerun_contract_new_archive_needs_pinned_base(tmp_path: Path, monkeypatch, capsys) -> None:
    """同契约的新档那条路: 基线里没有这份档案才算新档(零事件放行)。提交后 HEAD 已有它 —— 不钉基线,
    它就成了「存量且零事件」而判红。"""
    sha = "0123456789abcdef0123456789abcdef01234567"
    root, mb, path = _task(tmp_path)
    task_yaml.write(  # 本批刚建的档案: 还没走首步, 零事件
        path, task_yaml.new_document(TOPIC, steps=task_yaml.make_steps(["verify"]), moment=_timekit().now())
    )
    rel = path.relative_to(root).as_posix()
    git_dir = root / ".git"
    git_dir.mkdir()
    (git_dir / "kb_gate_batch").write_text(rel + "\n", encoding="utf-8")
    monkeypatch.setenv(gate.BATCH_FILE_ENV, str(git_dir / "kb_gate_batch"))

    def fake_run(argv, **_kwargs):
        if "status" in argv:
            return _Proc(0, "")  # 提交之后树已净
        if "ls-tree" in argv:
            return _Proc(0, "" if sha in argv else f"{rel}\0")  # 提交前 HEAD 里还没有这份档案
        if "show" in argv:
            return _Proc(0, path.read_text(encoding="utf-8"))
        return _Proc(0, "")  # rev-parse --verify

    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    monkeypatch.setenv(gate.GATE_BASE_ENV, sha)
    assert gate.main(["check", "--from-git", "--root", str(root)]) == 0
    assert "新建 task 档案即本次机器产物" in capsys.readouterr().out
    monkeypatch.delenv(gate.GATE_BASE_ENV)
    assert gate.main(["check", "--from-git", "--root", str(root)]) == 1, "不钉基线: 新档被当成存量且零事件"
    assert "没有新增已知记账事件" in capsys.readouterr().err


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

    def fake_check(root, mb, files, *, head_has_file=None, head_reader=None, base="HEAD"):
        seen_check["files"] = files
        seen_check["head_has_file"] = head_has_file
        return 0

    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    monkeypatch.setattr(gate, "check", fake_check)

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


def test_from_git_merges_batch_in_main_and_skips_deleted(tmp_path: Path, monkeypatch) -> None:
    """main 级: 清单文件真并入 check、与 status 重叠去重、已删除件不进清单、ls-tree 失败回落。"""
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (tmp_path / "memory-bank").mkdir()
    live = tmp_path / "memory-bank" / "live.yaml"
    live.write_text("x", encoding="utf-8")
    batch = git_dir / "kb_gate_batch"
    batch.write_text(
        "memory-bank/live.yaml\nmemory-bank/only-batch.yaml\n",
        encoding="utf-8",
    )  # 第一条与 status 重叠(去重), 第二条仅清单文件有且真在盘
    only_batch = tmp_path / "memory-bank" / "only-batch.yaml"
    only_batch.write_text("x", encoding="utf-8")
    monkeypatch.setenv(gate.BATCH_FILE_ENV, str(batch))

    class _Proc:
        def __init__(self, rc: int, out: str) -> None:
            self.returncode, self.stdout, self.stderr = rc, out, ""

    def fake_run(argv, **kwargs):
        if "status" in argv:
            return _Proc(
                0,
                " M memory-bank/live.yaml\n"
                " D memory-bank/deleted.yaml\n"
                " D memory-bank/gone.yaml\n",  # 已删除件一律不入清单(status 报的删除也不入)
            )
        return _Proc(0, "memory-bank/live.yaml\0")

    seen: dict[str, object] = {}
    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    monkeypatch.setattr(
        gate,
        "check",
        lambda root, mb, files, *, head_has_file=None, head_reader=None, base="HEAD":
        (seen.update(files=files, head_has_file=head_has_file) or 0),
    )
    assert gate.main(["check", "--from-git", "--root", str(tmp_path)]) == 0
    # 仅清单文件有的路径必须进来 —— 删掉 main 的合并循环, 这条断言立即变红(不再假绿)
    assert seen["files"] == ["memory-bank/live.yaml", "memory-bank/only-batch.yaml"], seen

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
    monkeypatch.setattr(gate, "_git_head_has_file", lambda _root, _rel, _base="HEAD": True)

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
