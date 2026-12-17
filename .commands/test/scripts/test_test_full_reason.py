"""test_full_reason wrapper 的自测 —— --reason 解析纯函数 + main 分支(子进程一律替身, 不真跑 pytest)。

跑法: uv run pytest .commands/test/scripts/test_test_full_reason.py -q --no-cov -n 0

## 测试计划
- test_parse_reason_space_form: `--reason <text>` 抽出理由, pytest 参数为空
- test_parse_reason_equals_form: `--reason=<text>` 抽出理由(含等号只切第一段)
- test_parse_reason_keeps_extra_args: 其它参数(如 -k / 文件路径)原样透传
- test_parse_reason_missing_value: `--reason` 缺值 → None, 不吞后续参数
- test_parse_reason_empty_value: 空串理由 → None(由 main 统一拒跑)
- test_parse_reason_whitespace_value: 纯空白理由 → 原样返回空白串(是否拒跑由 main 的 strip 判定)
- test_parse_reason_strips_bare_separator: 前导 `--` 被剥掉(REMAINDER 版本差兜底)
- test_report_args_paths: 落盘旗标指向 `<reports>/junit.xml` 与 `<reports>/coverage.json`
- test_parse_junit_counts_and_duration: junit 多 testsuite 汇总 passed/skipped/failed/时长; 缺失文件与坏格式 → 全 None
- test_git_helper_degrades_to_none: _git 正常取值 / rc 非 0 / 抛 OSError 三条分支全落 None 且不抛
- test_clean_stale_removes_previous_artifacts: 跑前删上一轮 junit/coverage/last(含占用时打 WARN 继续跑), 防旧产物冒充本轮结果
- test_main_cleans_stale_before_running: main 的接线 —— 起 pytest 之前旧产物必须已被清掉(删掉接线即红)
- test_parse_coverage_totals: coverage.json 取 percent/statements/missed; 缺失/坏格式 → 全 None
- test_write_report_fields: 结构化报告字段齐全(ts/head/branch/platform/reason/rc/passed/skipped/failed/duration_s/coverage_percent/statements/missed)
- test_write_report_missing_artifacts: 落盘产物缺失时数值字段为 None, 仍写出 last.json
- test_main_rejects_without_reason: 无理由 → rc=1 + 用法, 且不起子进程
- test_main_rejects_whitespace_reason: 纯空白理由 → rc=1 + 用法, 且不起子进程
- test_main_runs_full_with_reason: 有理由 → 原 full 命令 + 落盘旗标被起, cwd=仓库根, 理由只打印不传给 pytest
- test_main_propagates_child_rc: 子进程非 0 → 原样上抛(报告仍记 rc)
- test_main_report_failure_keeps_rc: 写报告抛异常 → 只打 [WARN], rc 不变
- test_main_help_and_safety: --help / --safety 不打子进程, rc=0
- test_main_forwards_rest_args: --reason 之后的 rest 原样透传(排在落盘旗标之后)
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import test_full_reason as w
import test_selection as sel


def test_parse_reason_space_form() -> None:
    assert w.parse_reason(["--reason", "全量复核"]) == ("全量复核", [])


def test_parse_reason_equals_form() -> None:
    assert w.parse_reason(["--reason=a=b"]) == ("a=b", [])


def test_parse_reason_keeps_extra_args() -> None:
    assert w.parse_reason(["--reason", "x", "-k", "traffic",
                           "tests/unit/a.py"]) == ("x", ["-k", "traffic", "tests/unit/a.py"])


def test_parse_reason_missing_value() -> None:
    assert w.parse_reason(["--reason"]) == (None, [])
    # 缺值时不得吞掉紧随其后的参数(它可能是下一个 CLI 旗标)
    assert w.parse_reason(["--reason", "-k"]) == (None, ["-k"])


def test_parse_reason_empty_value() -> None:
    assert w.parse_reason(["--reason", ""]) == ("", [])
    assert w.parse_reason(["--reason="]) == ("", [])


def test_parse_reason_whitespace_value() -> None:
    assert w.parse_reason(["--reason", "   "]) == ("   ", [])
    assert w.parse_reason(["--reason=   "]) == ("   ", [])


def test_parse_reason_strips_bare_separator() -> None:
    assert w.parse_reason(["--", "--reason", "x", "--", "-q"]) == ("x", ["-q"])


def test_report_args_paths(tmp_path) -> None:
    args = w._report_args(tmp_path)
    assert f"--junitxml={tmp_path / 'junit.xml'}" in args
    assert f"--cov-report=json:{tmp_path / 'coverage.json'}" in args


def test_parse_junit_counts_and_duration(tmp_path) -> None:
    xml = tmp_path / "junit.xml"
    xml.write_text(
        '<?xml version="1.0"?><testsuites>'
        '<testsuite tests="5" failures="1" errors="0" skipped="1" time="1.5"/>'
        '<testsuite tests="3" failures="0" errors="1" skipped="0" time="0.5"/>'
        "</testsuites>",
        encoding="utf-8",
    )
    passed, skipped, failed, duration = w._parse_junit(xml)
    assert (passed, skipped, failed) == (5, 1, 2)  # 3+2 passed; 1 skipped; 1 failure + 1 error
    assert duration == 2.0
    # 缺失文件 → 全 None(不炸)
    assert w._parse_junit(tmp_path / "nope.xml") == (None, None, None, None)
    # 坏格式(截断) → 全 None(承诺: 解析成 None 仍写报告, 不能抛)
    broken = tmp_path / "broken.xml"
    broken.write_text("<testsuites><testsuite tests=", encoding="utf-8")
    assert w._parse_junit(broken) == (None, None, None, None)


def test_git_helper_degrades_to_none(monkeypatch) -> None:
    """_git 的三条真实分支: 正常取值 / rc 非 0 / 抛 OSError —— 全落 None 且不抛。"""
    class _Out:
        def __init__(self, rc, stdout):
            self.returncode = rc
            self.stdout = stdout

    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: _Out(0, "  abc123\n"))
    assert w._git(["rev-parse", "HEAD"]) == "abc123", "正常输出必须 strip 后返回"

    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: _Out(0, "   \n"))
    assert w._git(["rev-parse", "HEAD"]) is None, "空白输出按缺失处理(返回 None, 不是空串)"

    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: _Out(1, "fatal: not a git repo"))
    assert w._git(["rev-parse", "HEAD"]) is None, "rc 非 0 必须返回 None"

    def _boom(*a, **k):
        raise OSError("git 不在 PATH")

    monkeypatch.setattr(w.subprocess, "run", _boom)
    assert w._git(["rev-parse", "HEAD"]) is None, "git 缺失/超时不得把报告写挂"

    def _timeout(*a, **k):
        raise subprocess.TimeoutExpired(cmd=["git"], timeout=15)

    monkeypatch.setattr(w.subprocess, "run", _timeout)
    assert w._git(["rev-parse", "HEAD"]) is None, "TimeoutExpired(SubprocessError 臂)也必须落 None"


def test_clean_stale_removes_previous_artifacts(tmp_path, monkeypatch, capsys) -> None:
    """跑前删上一轮产物: pytest 没写出新文件时(rc=4/中断/--no-cov), 旧产物不得冒充本轮结果。"""
    for name in ("junit.xml", "coverage.json", "last.json"):
        (tmp_path / name).write_text("stale", encoding="utf-8")
    w._clean_stale(tmp_path)
    for name in ("junit.xml", "coverage.json", "last.json"):
        assert not (tmp_path / name).exists(), f"上一轮 {name} 必须被清掉"
    w._clean_stale(tmp_path)  # 文件不存在时跳过, 不抛

    # Windows 上文件被占用: OSError 分支只打 WARN 继续跑, 不能让 main 在起 pytest 前崩掉
    def _locked(self, *a, **k):
        raise PermissionError("file locked")

    monkeypatch.setattr(Path, "unlink", _locked)
    w._clean_stale(tmp_path)
    assert "[WARN]" in capsys.readouterr().err, "占用/权限错必须打 WARN 后继续, 不是 traceback"


def test_parse_coverage_totals(tmp_path) -> None:
    cov = tmp_path / "coverage.json"
    cov.write_text(
        json.dumps({"totals": {
            "percent_covered": 41.25,
            "num_statements": 100,
            "missing_lines": 7
        }}),
        encoding="utf-8",
    )
    assert w._parse_coverage(cov) == (41.25, 100, 7)
    # 缺失 / 坏格式 → 全 None
    assert w._parse_coverage(tmp_path / "nope.json") == (None, None, None)
    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    assert w._parse_coverage(bad) == (None, None, None)


def test_write_report_fields(tmp_path, monkeypatch) -> None:
    (tmp_path / "junit.xml").write_text(
        '<?xml version="1.0"?><testsuites><testsuite tests="4" failures="0" errors="0" skipped="1" time="2.5"/>'
        "</testsuites>",
        encoding="utf-8",
    )
    (tmp_path / "coverage.json").write_text(
        json.dumps({"totals": {
            "percent_covered": 41.25,
            "num_statements": 100,
            "missing_lines": 7
        }}),
        encoding="utf-8",
    )
    monkeypatch.setattr(w, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(w, "_git", lambda args: "abc123" if args[:2] == ["rev-parse", "HEAD"] else "feat/x")
    w._write_report("理由", 1)

    report = json.loads((tmp_path / "last.json").read_text(encoding="utf-8"))
    assert report["reason"] == "理由" and report["rc"] == 1
    assert report["head"] == "abc123" and report["branch"] == "feat/x"
    assert report["platform"]
    assert (report["passed"], report["skipped"], report["failed"]) == (3, 1, 0)
    assert report["duration_s"] == 2.5
    assert (report["coverage_percent"], report["statements"], report["missed"]) == (41.25, 100, 7)
    assert report["ts"]


def test_write_report_missing_artifacts(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(w, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(w, "_git", lambda args: None)
    w._write_report("x", 0)
    report = json.loads((tmp_path / "last.json").read_text(encoding="utf-8"))
    assert report["passed"] is None and report["coverage_percent"] is None
    assert report["head"] is None and report["branch"] is None


def test_main_cleans_stale_before_running(monkeypatch, tmp_path) -> None:
    """main 必须先清上一轮产物再起 pytest —— 删掉 _clean_stale 接线后这条会红。"""
    for name in ("junit.xml", "coverage.json"):
        (tmp_path / name).write_text("stale", encoding="utf-8")
    seen: dict[str, bool] = {}

    def fake_run(argv, **kwargs):
        # 起 pytest 的瞬间, 旧产物必须已经不在
        seen["junit_gone"] = not (tmp_path / "junit.xml").exists()
        seen["coverage_gone"] = not (tmp_path / "coverage.json").exists()
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(w.subprocess, "run", fake_run)
    monkeypatch.setattr(w, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(w, "_write_report", lambda reason, rc: None)
    assert w.main(["--reason", "x"]) == 0
    assert seen == {"junit_gone": True, "coverage_gone": True}, ("起 pytest 前必须清掉上一轮 junit/coverage, 否则旧产物会冒充本轮结果")


class _MainProbe:
    def __init__(self, monkeypatch, tmp_path, rc: int = 0, write_report_raises: bool = False):
        self.calls: list[tuple[list[str], dict]] = []
        self.reports: list[tuple[str, int]] = []
        self.rc = rc

        def fake_run(argv, **kwargs):
            self.calls.append((list(argv), kwargs))
            return subprocess.CompletedProcess(argv, self.rc)

        monkeypatch.setattr(w.subprocess, "run", fake_run)
        monkeypatch.setattr(w, "REPORTS_DIR", tmp_path)
        if write_report_raises:

            def boom(reason, rc):
                raise RuntimeError("disk full")

            monkeypatch.setattr(w, "_write_report", boom)
        else:
            monkeypatch.setattr(w, "_write_report", lambda reason, rc: self.reports.append((reason, rc)))


def test_main_rejects_without_reason(monkeypatch, tmp_path, capsys) -> None:
    probe = _MainProbe(monkeypatch, tmp_path)
    assert w.main([]) == 1
    assert probe.calls == [], "无理由时绝不能起 pytest"
    err = capsys.readouterr().err
    assert "用法" in err and "--reason" in err


def test_main_rejects_whitespace_reason(monkeypatch, tmp_path, capsys) -> None:
    """纯空白理由必须按「无理由」拒跑, 绝不能放行执行 pytest。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    assert w.main(["--reason", "   "]) == 1
    assert probe.calls == [], "纯空白理由时绝不能起 pytest"
    err = capsys.readouterr().err
    assert "用法" in err and "--reason" in err


def test_main_runs_full_with_reason(monkeypatch, tmp_path, capsys) -> None:
    probe = _MainProbe(monkeypatch, tmp_path)
    assert w.main(["--reason", "改了流量聚合, 全量复核"]) == 0
    assert len(probe.calls) == 1
    argv, kwargs = probe.calls[0]
    assert argv == [*w.PYTEST_CMD, *w._report_args(tmp_path)], "理由不得透传, 落盘旗标必须排在 rest 之前"
    assert kwargs["cwd"] == str(w.REPO_ROOT)
    assert "全量复核" in capsys.readouterr().out
    assert probe.reports == [("改了流量聚合, 全量复核", 0)], "跑完必须落一次报告"


def test_main_forwards_rest_args(monkeypatch, tmp_path) -> None:
    """--reason 之后的 rest 必须原样透传给 pytest, 排在落盘旗标之后。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    assert w.main(["--reason", "x", "-k", "traffic"]) == 0
    assert len(probe.calls) == 1
    argv, _kwargs = probe.calls[0]
    assert argv == [*w.PYTEST_CMD, *w._report_args(tmp_path), "-k", "traffic"]


def test_main_propagates_child_rc(monkeypatch, tmp_path) -> None:
    probe = _MainProbe(monkeypatch, tmp_path, rc=7)
    assert w.main(["--reason", "x"]) == 7
    assert probe.reports == [("x", 7)], "非 0 rc 也要落报告(记录真实 rc)"


def test_main_report_failure_keeps_rc(monkeypatch, tmp_path, capsys) -> None:
    """报告写失败不得影响 rc —— 只打一行 [WARN]。"""
    probe = _MainProbe(monkeypatch, tmp_path, rc=3, write_report_raises=True)
    assert w.main(["--reason", "x"]) == 3
    assert len(probe.calls) == 1
    assert "[WARN]" in capsys.readouterr().err


def test_main_help_and_safety(monkeypatch, tmp_path, capsys) -> None:
    probe = _MainProbe(monkeypatch, tmp_path)
    assert w.main(["--help"]) == 0
    assert w.main(["--safety"]) == 0
    assert probe.calls == []
    assert "--reason" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# S4 选择消费接线 (计划 26-12-17-0154)
# --------------------------------------------------------------------------- #
def _selective_decision() -> dict:
    return {
        "mode": "selective", "reason": "footprint-window",
        "selected": ["tests/unit/test_a.py", "tests/unit/test_b.py"],
        "skipped": ["tests/unit/test_c.py"], "skipped_count": 1,
        "changed": ["src/auto_qb/x.py"], "directive": "",
    }


def _forced_decision() -> dict:
    return {
        "mode": "full", "reason": "force", "selected": [], "skipped": [],
        "skipped_count": 0, "changed": [], "directive": "",
    }


def test_parse_selection_args_flags() -> None:
    opts, rest = w.parse_selection_args(
        ["--select", "--force", "--changed-file", "src/a.py",
         "--changed-file=src/b.py", "--no-select", "-k", "traffic"]
    )
    assert opts == {
        "select": True, "force": True, "no_select": True,
        "changed": ["src/a.py", "src/b.py"],
    }, "选择旗标必须被抽走"
    assert rest == ["-k", "traffic"], "非选择旗标原样留给 pytest"


def test_main_selective_feeds_file_list_and_no_cov(monkeypatch, tmp_path, capsys) -> None:
    """--select + 选择化决策 -> pytest 收文件清单(非 tests)+--no-cov + 响亮声明。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    monkeypatch.setattr(w, "compute_decision", lambda opts: _selective_decision())
    assert w.main(["--select", "--reason", "x"]) == 0
    assert len(probe.calls) == 1
    argv, _ = probe.calls[0]
    assert "tests" not in argv, "选择化轮不得把 tests 目录整体喂给 pytest"
    assert "tests/unit/test_a.py" in argv and "tests/unit/test_b.py" in argv
    assert "--no-cov" in argv, "窄收集面必须关覆盖率闸, 否则假红"
    out = capsys.readouterr().out
    assert "选择化子集跑" in out and "跳过 1 文件" in out
    assert "不落切片" in out and "不当基线" in out


def test_main_forced_full_bypasses_selection(monkeypatch, tmp_path, capsys) -> None:
    """--force 决策 -> 跑整个 tests、无 --no-cov、无选择化声明。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    monkeypatch.setattr(w, "compute_decision", lambda opts: _forced_decision())
    assert w.main(["--select", "--force", "--reason", "x"]) == 0
    argv, _ = probe.calls[0]
    assert "tests" in argv and "--no-cov" not in argv
    out = capsys.readouterr().out
    assert "选择化子集跑" not in out, "全量轮不得响亮声明为选择化"


def test_main_bare_wrapper_never_selects(monkeypatch, tmp_path) -> None:
    """poka-yoke: 裸跑本包装(无 --select) 绝不调用选择器, 恒全量。"""
    probe = _MainProbe(monkeypatch, tmp_path)

    def boom(opts):
        raise AssertionError("无 --select 不得调用 compute_decision")

    monkeypatch.setattr(w, "compute_decision", boom)
    assert w.main(["--reason", "x"]) == 0
    argv, _ = probe.calls[0]
    assert "tests" in argv and "--no-cov" not in argv


def test_main_passes_changed_override_and_select(monkeypatch, tmp_path) -> None:
    """--select 与 --changed-file 必须传入 compute_decision(试跑/确定性用)。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    seen: dict = {}

    def capture(opts):
        seen.update(opts)
        return _forced_decision()

    monkeypatch.setattr(w, "compute_decision", capture)
    assert w.main(["--select", "--reason", "x", "--changed-file", "src/a.py"]) == 0
    assert seen.get("select") is True
    assert seen.get("changed") == ["src/a.py"]
    assert probe.calls, "试跑仍需起 pytest"


# --------------------------------------------------------------------------- #
# S4 selector gate + real-decision / config wiring (F4, F5, F7, F8)
# --------------------------------------------------------------------------- #
def test_selector_self_test_runs_in_pytest() -> None:
    # F4/F5: the 7 required selector checks must run under test.pkg, not only
    # via the manual --self-test CLI. sel.self_test() also asserts the registry
    # count == 7 (F5), so deleting a required check turns this gate red.
    sel.self_test()


def test_compute_decision_delegates_to_real_selector(monkeypatch, tmp_path) -> None:
    # F7: run the REAL compute_decision against a temp map (no canned decision)
    # and assert it delegates to sel.decide with the expected mode.
    tf = "tests/unit/test_real_route.py"
    p = tmp_path / tf
    p.parent.mkdir(parents=True)
    p.write_text("body", encoding="utf-8")
    digest = hashlib.sha256(b"body").hexdigest()
    entry = {
        "platform_footprints": {sel.current_platform(): ["src/real.py"]},
        "platform_ts": {sel.current_platform(): "2999-01-01T00:00:00Z"},
        "base_commit": "base",
        "test_file_hash": digest,
    }
    map_data = {"schema_version": sel.SCHEMA_VERSION, "test_files": {tf: entry}}
    map_path = tmp_path / "map.json"
    map_path.write_text(json.dumps(map_data), encoding="utf-8")
    monkeypatch.setattr(w, "MAP_PATH", map_path)
    monkeypatch.setattr(w, "REPO_ROOT", tmp_path)
    monkeypatch.setenv(sel.ENV_ENABLE, "0")  # isolate compute_decision's env write

    calls: dict = {}
    real_decide = w.sel.decide

    def spy(*args, **kwargs):
        calls["kwargs"] = kwargs
        return real_decide(*args, **kwargs)

    monkeypatch.setattr(w.sel, "decide", spy)
    opts = {"select": True, "force": False, "changed": ["src/real.py"], "no_select": False}
    decision = w.compute_decision(opts)
    assert calls, "compute_decision must delegate to sel.decide"
    assert decision["mode"] == "selective", decision
    assert tf in decision["selected"]
    assert calls["kwargs"]["enabled"] is True
    assert calls["kwargs"]["force"] is False
    assert calls["kwargs"]["changed_override"] == ["src/real.py"]


def test_config_toml_select_flag_is_wired() -> None:
    # F8: both run lines carry --select, and the flag is parsed by the wrapper.
    cfg = (Path(w.REPO_ROOT) / ".commands" / "test" / "config.toml").read_text(encoding="utf-8")

    def run_line(task: str) -> str:
        marker = '[tasks."' + task + '"]'
        start = cfg.index(marker)
        end = cfg.find("[tasks.", start + len(marker))
        section = cfg[start:end if end != -1 else len(cfg)]
        for line in section.splitlines():
            if line.strip().startswith("run"):
                return line
        raise AssertionError("missing run line for " + task)

    for task in ("test.full", "test.quick"):
        line = run_line(task)
        assert "--select" in line, task + " run line must pass --select: " + line
        opts, _rest = w.parse_selection_args(["--select"])
        assert opts["select"] is True
