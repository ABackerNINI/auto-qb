"""test.quick 选择消费接线守阵(计划 26-12-17-0154 S4)。

随 test.pkg 跑; 纯函数 + main 替身, 不真跑 pytest。
"""

from __future__ import annotations

import hashlib
import json
import subprocess

import test_quick_reason as q
import test_full_reason as full


def test_build_command_selective_feeds_files_and_no_cov() -> None:
    d = {"mode": "selective", "selected": ["tests/unit/test_a.py"],
         "skipped_count": 2, "directive": ""}
    argv = q.build_command(d, ["-k", "traffic"])
    assert "tests" not in argv
    assert "tests/unit/test_a.py" in argv
    assert "--no-cov" in argv
    assert argv[-2:] == ["-k", "traffic"]
    for flag in q.QUICK_BASE:
        assert flag in argv, "原 quick 配方必须保留"


def test_build_command_collect_upgrades_to_contexts() -> None:
    d = {"mode": "collect", "selected": [], "directive": "run collector"}
    argv = q.build_command(d, [])
    assert "tests" in argv
    assert "--cov-context=test" in argv, "7 天超期必须升级采集轮"
    assert "--no-cov" not in argv, "采集轮不能关覆盖率"


def test_build_command_full_keeps_old_recipe() -> None:
    argv = q.build_command({"mode": "full", "selected": [], "directive": ""}, [])
    assert argv[:5] == ["uv", "run", "pytest", "tests", "--no-cov"]
    assert "--dist=worksteal" in argv and "-n" in argv


def test_main_bare_never_selects(monkeypatch, capsys) -> None:
    def boom(opts):
        raise AssertionError("无 --select 不得调用选择器")

    monkeypatch.setattr(full, "compute_decision", boom)
    seen = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = list(argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(q.subprocess, "run", fake_run)
    assert q.main([]) == 0
    assert "tests" in seen["argv"] and "--no-cov" in seen["argv"]
    assert "选择化子集跑" not in capsys.readouterr().out


def test_main_selective_wiring(monkeypatch, capsys) -> None:
    monkeypatch.setattr(full, "compute_decision", lambda opts: {
        "mode": "selective", "selected": ["tests/unit/test_z.py"],
        "skipped_count": 4, "changed": [], "directive": "",
    })
    seen = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = list(argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(q.subprocess, "run", fake_run)
    assert q.main(["--select", "-k", "traffic"]) == 0
    assert "tests/unit/test_z.py" in seen["argv"]
    assert "--no-cov" in seen["argv"]
    out = capsys.readouterr().out
    assert "选择化子集跑" in out and "跳过 4 文件" in out


def test_main_selective_empty_short_circuits(monkeypatch, capsys) -> None:
    # F5: empty selective list -> honest message + rc=0, never feed pytest an
    # empty target (which would silently fall back to the whole tests dir).
    monkeypatch.setattr(full, "compute_decision", lambda opts: {
        "mode": "selective", "selected": [], "skipped_count": 3,
        "changed": [], "directive": "",
    })
    called = []

    def fake_run(argv, **kwargs):
        called.append(list(argv))
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(q.subprocess, "run", fake_run)
    assert q.main(["--select"]) == 0
    assert called == [], "empty selective must not launch pytest"
    out = capsys.readouterr().out
    assert "无测试需跑" in out and "跳过执行" in out


def test_build_command_collect_keeps_real_machine_out() -> None:
    # F4: a collection round admits slow/perf contexts but must keep
    # real_machine deselected (D4), keep -n 8, and NEVER wipe pyproject addopts.
    argv = q.build_command({"mode": "collect", "selected": [], "directive": ""}, [])
    assert "--cov-context=test" in argv
    assert "--cov=src" in argv, "collect round must keep a real coverage source"
    assert "--cov-branch" in argv, "collect round keeps branch coverage too"
    assert "-m" in argv and "not real_machine" in argv, (
        "collect round must keep real_machine deselected (D4 isolation)"
    )
    assert "not real_machine and not slow and not perf" not in argv, (
        "collect round drops QUICK_BASE's slow/perf filter so their contexts "
        "reach the coverage DB"
    )
    assert "-n" in argv and "8" in argv, "collect round must keep -n 8 parallelism"
    assert "-o" not in argv and "addopts=" not in argv, (
        "collect round must NOT use -o addopts=: that wipes the real_machine "
        "filter and -n 8 from pyproject"
    )
    assert "--dist=worksteal" not in argv, "collect round must not reuse the quick recipe flags"


def test_main_select_force_runs_full_recipe(monkeypatch, capsys) -> None:
    # F11: --select --force goes through compute_decision (full decision) and
    # runs the normal FULL quick recipe (whole tests, --no-cov, QUICK_BASE).
    monkeypatch.setattr(full, "compute_decision", lambda opts: {
        "mode": "full", "reason": "force", "selected": [], "skipped": [],
        "skipped_count": 0, "changed": [], "directive": "",
    })
    seen = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = list(argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(q.subprocess, "run", fake_run)
    assert q.main(["--select", "--force"]) == 0
    argv = seen["argv"]
    assert "tests" in argv and "--no-cov" in argv
    for flag in q.QUICK_BASE:
        assert flag in argv, "forced full run must keep the old quick recipe"
    assert "选择化子集跑" not in capsys.readouterr().out


def test_main_no_select_overrides_select(monkeypatch, capsys) -> None:
    # F11: --no-select wins over --select -> selector never consulted, full run.
    def boom(opts):
        raise AssertionError("--no-select 必须压过 --select, 不得调用选择器")

    monkeypatch.setattr(full, "compute_decision", boom)
    seen = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = list(argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(q.subprocess, "run", fake_run)
    assert q.main(["--select", "--no-select"]) == 0
    argv = seen["argv"]
    assert "tests" in argv and "--no-cov" in argv
    assert "选择化子集跑" not in capsys.readouterr().out


def test_main_select_corrupt_or_undersized_map_forces_full(monkeypatch, tmp_path, capsys) -> None:
    """S6 D13.1 wiring: quick's real compute_decision applies map guard by default.

    A corrupt or undersized tracked map must fail closed to a FULL quick run
    (whole tests + old recipe), never silently select.
    """
    tf = "tests/unit/test_guard.py"
    p = tmp_path / tf
    p.parent.mkdir(parents=True)
    p.write_text("body", encoding="utf-8")
    good_entry = {
        "platform_footprints": {"win32": ["src/a.py"]},
        "platform_ts": {"win32": "2999-01-01T00:00:00Z"},
        "base_commit": "b",
        "test_file_hash": hashlib.sha256(b"body").hexdigest(),
    }
    undersized = json.dumps({"schema_version": 1, "test_files": {tf: good_entry}})
    map_path = tmp_path / "map.json"
    monkeypatch.setattr(full, "MAP_PATH", map_path)
    monkeypatch.setattr(full, "REPO_ROOT", tmp_path)
    monkeypatch.setenv(full.sel.ENV_ENABLE, "0")
    seen: dict = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = list(argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(q.subprocess, "run", fake_run)
    for text in ("{not json", undersized):
        map_path.write_text(text, encoding="utf-8")
        seen.clear()
        assert q.main(["--select"]) == 0
        argv = seen["argv"]
        assert "tests" in argv and "--no-cov" in argv
        for flag in q.QUICK_BASE:
            assert flag in argv
        assert "选择化子集跑" not in capsys.readouterr().out
