"""full_wrapper wrapper 的自测 —— --reason 解析纯函数 + main 分支(子进程一律替身, 不真跑 pytest)。

跑法: uv run pytest .commands/test/scripts/test_full_wrapper.py -q --no-cov -n 0

## 测试计划
- test_parse_reason_space_form: `--reason <text>` 抽出理由, pytest 参数为空
- test_parse_reason_equals_form: `--reason=<text>` 抽出理由(含等号只切第一段)
- test_parse_reason_keeps_extra_args: 其它参数(如 -k / 文件路径)原样透传
- test_parse_reason_missing_value: `--reason` 缺值 → None, 不吞后续参数
- test_parse_reason_empty_value: 空串理由 → None(遗留参数, 不再拒跑)
- test_parse_reason_whitespace_value: 纯空白理由 → 原样返回空白串(遗留参数, 不再拒跑)
- test_parse_reason_strips_bare_separator: 前导 `--` 被剥掉(REMAINDER 版本差兜底)
- test_report_args_paths: 落盘旗标指向 `<reports>/junit.xml` 与 `<reports>/coverage.json`
- test_parse_junit_counts_and_duration: junit 多 testsuite 汇总 passed/skipped/failed/时长; 缺失文件与坏格式 → 全 None
- test_git_helper_degrades_to_none: _git 正常取值 / rc 非 0 / 抛 OSError 三条分支全落 None 且不抛
- test_clean_stale_removes_previous_artifacts: 跑前删上一轮 junit/coverage/last(含占用时打 WARN 继续跑), 防旧产物冒充本轮结果
- test_main_cleans_stale_before_running: main 的接线 —— 起 pytest 之前旧产物必须已被清掉(删掉接线即红)
- test_parse_coverage_totals: coverage.json 取 percent/statements/missed; 缺失/坏格式 → 全 None
- test_write_report_fields: 结构化报告字段齐全(ts/head/branch/platform/reason/rc/passed/skipped/failed/duration_s/coverage_percent/statements/missed/mode/drop_baseline_slice)
- test_write_report_missing_artifacts: 落盘产物缺失时数值字段为 None, 仍写出 last.json
- test_main_runs_without_reason: 无参直接跑原 full 命令 + 落盘旗标, cwd=仓库根, last.json reason=机器决策来源
- test_main_legacy_reason_ignored: 遗留 --reason 不被拒跑也不透传给 pytest, last.json reason 仍取机器决策
- test_main_propagates_child_rc: 子进程非 0 → 原样上抛(报告仍记 rc)
- test_main_report_failure_keeps_rc: 写报告抛异常 → 只打 [WARN], rc 不变
- test_main_help_and_safety: --help / --safety 不打子进程, rc=0
- test_main_forwards_rest_args: pytest 参数原样透传(排在落盘旗标之后)

## S5 / S6 接线 (计划 26-12-17-0154)
- test_write_report_carries_selection_mode: 报告持久化 mode / drop_baseline_slice, 旧报告缺省按全量
- test_map_guard_fails_closed: S6 D13.1 损坏 / schema 不符 / 条目过少的映射 fail-closed 全跑
- test_main_forwards_guard_warning: main 把 map guard 的告警传给 compute_decision
- test_collector_merge_maps_pytest_gate: S6 D13.2 撞车裁决纯函数自动 pytest 覆盖(复用 collector)
- test_selector_self_test_runs_in_pytest: S6 D13.3 钉 7+extra+bonus 检查真被 pytest gate 调用
- test_bare_pytest_never_selects: S6 D13.4 裸 pytest 配置面无 --select / 环境变量

## 命令层凭据接线 (issue 26-12-21-0427 架构重做)
- test_main_full_green_marks_credential: 全量绿后按当前树记账(调用 mark(ok=True))
- test_main_full_red_clears_credential: 全量红后记账 ok=False(清凭据)
- test_main_reuse_skips_pytest_and_report: 绿凭据命中 → 不起 pytest / 不写真跑报告 / 不记账, 只补 reused 信号
- test_main_selective_round_skips_cache: 选择化轮不读写凭据(窄覆盖面不能当全量结论)
- test_main_collect_round_marks_credential: 采集轮参与缓存(全量收集面 + 覆盖率)
- test_main_no_gate_reuse_forces_run: --no-gate-reuse 透传 force=True 且不泄漏给 pytest
- test_main_force_env_forces_run: COMMANDS_NO_GATE_REUSE=1 透传 force=True(调度层旗标桥)
- test_main_reuse_writes_reused_signal: 复用轮保留上一轮数字并写 reused=True
- test_write_report_marks_real_run: 真跑报告写 reused=False
- test_main_narrowed_pytest_args_skip_cache: 带 -k 等收窄参数 → 不读写凭据
- test_main_drop_flag_alone_skips_cache: full + drop_baseline_slice=True → 不读写凭据
- test_main_selective_without_drop_flag_skips_cache: selective + drop=False → 不读写凭据
- test_main_mark_failure_only_warns: 记账抛异常 → 只打 [WARN], rc 不变
- test_main_post_run_tree_change_does_not_mark_green: 跑后树变 → 打 WARN 且不写绿凭据
- test_cache_surface_covers_repo_wide_py_guards: 全库 rglob('*.py') 守卫的依赖面全部落在 CACHE_SURFACE 内, src-cpp 下新增 py 必换指纹 (issue 26-12-27-0823)

## 26-12-22-0138 s2 自动采集闭环 (D2 / D5 / D8 / D11)
- test_main_full_auto_collect_refreshes_map_and_prints_guidance: full+auto_collect 成功后自调 collector 并打印引导行
- test_main_full_collector_failure_loud_fails: collector 失败整轮 rc≠0、报红、不写映射、base 不前移
- test_main_no_auto_collect_on_selective_or_poka_yoke_full: selective 与裸 full 不触发采集
- test_main_explicit_no_auto_collect_full_skips: auto_collect=False 的 full 不触发采集
- test_main_full_systemexit_from_collector_loud_fails: collector 抛 SystemExit 也报红 rc=1 (D5)
- test_main_full_auto_collect_skipped_when_pytest_fails: pytest 失败轮不刷新映射/前移 base (rc==0 守卫)
- test_collector_auto_collect_map_pytest_gate: auto_collect_map/write_map_atomic 的 pytest 门面覆盖(base 前移/他平台保留/_guidance/原子写/空 cov fail-closed)
- test_auto_collect_prunes_stale_entry_so_selective_recovers: 本轮聚合未命中的当前平台旧条目被剪除, 不再以陈旧 ts 把选择化升级 full; 未映射测试按 no-footprint-fail-closed 强制纳入 (issue 26-12-31-0801 回归)
- test_run_auto_collect_prunes_only_on_unrestricted_round: 收窄 full 轮(pytest_rest 非空)传 prune_unrefreshed=False 不剪除未运行条目, 整轮才剪除
- test_run_auto_collect_uses_clone_lane_dir: discover_cov 收到本仓 <base>/<slug>-<hash8>/<lane>(默认 pytest.full, 或生效 AQ_TEST_LANE / 显式 --aq-lane), 非共享 base (F1 回归 + 计划 26-12-29-0020 D10)
- test_main_defaults_to_pytest_full_lane_env: 无 AQ_TEST_LANE 与显式 --aq-lane 时子进程 env 设 pytest.full, 已有 lane 值则保留
- test_effective_full_lane_validates_lane: _effective_full_lane 对 env/CLI lane 做 rc=4 形态校验防 '../' 越界(评审 r2 F15)

## 26-12-22-0138 s3 去掉 --reason 必填 (D7)
- test_main_runs_without_reason: 无参直接执行, last.json reason 自动填机器决策来源
- test_main_legacy_reason_ignored: 遗留 --reason 兼容但不作门槛, 不进 pytest, 不覆盖机器 reason
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import full_wrapper as w
import test_selection as sel
import collect_test_selection_map as collector

# autouse 隔离会替换 gate_cache.fingerprint; 本模块末尾的指纹面守阵要调真实算法, 先留原件。
_REAL_FINGERPRINT = w.gate_cache.fingerprint


@pytest.fixture(autouse=True)
def _isolate_gate_reuse(monkeypatch):
    """本模块所有接线测试都不碰真实凭据(仓库里可能有绿凭据会让 main 直接短路)。

    缓存语义由 tests/unit/test_command_cache.py 与下面显式覆盖替身的接线测试各自覆盖。
    """
    monkeypatch.setattr(w.gate_cache, "resolve",
                        lambda *a, **k: (False, "测试隔离: 不复用"))
    monkeypatch.setattr(w.gate_cache, "mark", lambda *a, **k: None)
    monkeypatch.setattr(w.gate_cache, "fingerprint", lambda *a, **k: "test-fp")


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
    # S5: 默认按全量轮口径 —— 旧报告无字段时消费端也按此处理
    assert report["mode"] is None and report["drop_baseline_slice"] is False


def test_write_report_carries_selection_mode(tmp_path, monkeypatch) -> None:
    """S5: 选择化轮的 mode / drop_baseline_slice 必须落进报告, 提交链据此不落切片。"""
    monkeypatch.setattr(w, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(w, "_git", lambda args: None)
    w._write_report("selective", 0, mode="selective", drop_baseline_slice=True)
    report = json.loads((tmp_path / "last.json").read_text(encoding="utf-8"))
    assert report["mode"] == "selective" and report["drop_baseline_slice"] is True
    w._write_report("collect", 0, mode="collect")
    report = json.loads((tmp_path / "last.json").read_text(encoding="utf-8"))
    assert report["mode"] == "collect" and report["drop_baseline_slice"] is False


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
    monkeypatch.setattr(w, "_write_report", lambda reason, rc, **kwargs: None)
    assert w.main([]) == 0
    assert seen == {"junit_gone": True, "coverage_gone": True}, ("起 pytest 前必须清掉上一轮 junit/coverage, 否则旧产物会冒充本轮结果")


class _MainProbe:
    def __init__(self, monkeypatch, tmp_path, rc: int = 0, write_report_raises: bool = False):
        self.calls: list[tuple[list[str], dict]] = []
        self.reports: list[tuple[str, int]] = []
        self.report_kwargs: list[dict] = []
        self.rc = rc

        def fake_run(argv, **kwargs):
            self.calls.append((list(argv), kwargs))
            return subprocess.CompletedProcess(argv, self.rc)

        monkeypatch.setattr(w.subprocess, "run", fake_run)
        monkeypatch.setattr(w, "REPORTS_DIR", tmp_path)
        # 探针默认隔离真实凭据缓存(不复用也不记账); 凭据专项用例各自 monkeypatch 覆盖。
        monkeypatch.setattr(w.gate_cache, "resolve", lambda *a, **k: (False, "探针不复用凭据"))
        monkeypatch.setattr(w.gate_cache, "mark", lambda *a, **k: None)
        if write_report_raises:

            def boom(reason, rc, **kwargs):
                raise RuntimeError("disk full")

            monkeypatch.setattr(w, "_write_report", boom)
        else:
            def capture(reason, rc, **kwargs):
                self.reports.append((reason, rc))
                self.report_kwargs.append(dict(kwargs))

            monkeypatch.setattr(w, "_write_report", capture)


def test_main_runs_without_reason(monkeypatch, tmp_path, capsys) -> None:
    """D7: 无参直接执行原 full 命令, last.json reason 自动填机器决策来源。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    assert w.main([]) == 0
    assert len(probe.calls) == 1
    argv, kwargs = probe.calls[0]
    assert argv == [*w.PYTEST_CMD, *w._report_args(tmp_path)], "落盘旗标必须排在 rest 之前"
    assert kwargs["cwd"] == str(w.REPO_ROOT)
    assert "selection-not-enabled" in capsys.readouterr().out
    assert probe.reports == [("selection-not-enabled", 0)], "reason 必须是机器决策来源"


def test_main_legacy_reason_ignored(monkeypatch, tmp_path, capsys) -> None:
    """D7: 遗留 --reason 兼容解析, 不拒跑、不透传 pytest、不覆盖机器 reason。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    assert w.main(["--reason", "改了流量聚合, 全量复核"]) == 0
    assert len(probe.calls) == 1
    argv, _ = probe.calls[0]
    assert argv == [*w.PYTEST_CMD, *w._report_args(tmp_path)], "遗留 reason 不得透传给 pytest"
    assert probe.reports == [("selection-not-enabled", 0)], "机器 reason 优先于遗留 --reason"


def test_main_forwards_rest_args(monkeypatch, tmp_path) -> None:
    """pytest 参数原样透传, 排在落盘旗标之后。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    assert w.main(["-k", "traffic"]) == 0
    assert len(probe.calls) == 1
    argv, _kwargs = probe.calls[0]
    assert argv == [*w.PYTEST_CMD, *w._report_args(tmp_path), "-k", "traffic"]


def test_main_propagates_child_rc(monkeypatch, tmp_path) -> None:
    probe = _MainProbe(monkeypatch, tmp_path, rc=7)
    assert w.main([]) == 7
    assert probe.reports == [("selection-not-enabled", 7)], "非 0 rc 也要落报告(记录真实 rc)"


def test_main_report_failure_keeps_rc(monkeypatch, tmp_path, capsys) -> None:
    """报告写失败不得影响 rc —— 只打一行 [WARN]。"""
    probe = _MainProbe(monkeypatch, tmp_path, rc=3, write_report_raises=True)
    assert w.main([]) == 3
    assert len(probe.calls) == 1
    assert "[WARN]" in capsys.readouterr().err


def test_main_help_and_safety(monkeypatch, tmp_path, capsys) -> None:
    probe = _MainProbe(monkeypatch, tmp_path)
    assert w.main(["--help"]) == 0
    assert w.main(["--safety"]) == 0
    assert probe.calls == []
    assert "--select" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# S4 选择消费接线 (计划 26-12-17-0154)
# --------------------------------------------------------------------------- #
def _selective_decision() -> dict:
    return {
        "mode": "selective", "reason": "footprint-window",
        "selected": ["tests/unit/test_a.py", "tests/unit/test_b.py"],
        "skipped": ["tests/unit/test_c.py"], "skipped_count": 1,
        "changed": ["src/auto_qb/x.py"], "directive": "",
        "drop_baseline_slice": True,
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
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: _selective_decision())
    assert w.main(["--select"]) == 0
    assert len(probe.calls) == 1
    argv, _ = probe.calls[0]
    assert "tests" not in argv, "选择化轮不得把 tests 目录整体喂给 pytest"
    assert "tests/unit/test_a.py" in argv and "tests/unit/test_b.py" in argv
    assert "--no-cov" in argv, "窄收集面必须关覆盖率闸, 否则假红"
    out = capsys.readouterr().out
    assert "选择化子集跑" in out and "跳过 1 文件" in out
    assert "不落切片" in out and "不当基线" in out


def test_main_selective_empty_short_circuits(monkeypatch, tmp_path, capsys) -> None:
    # F5: empty selective list -> honest message + rc=0, no pytest, no report.
    probe = _MainProbe(monkeypatch, tmp_path)
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: {
        "mode": "selective", "reason": "footprint-window",
        "selected": [], "skipped": ["tests/unit/test_c.py"],
        "skipped_count": 1, "changed": [], "directive": "",
        "drop_baseline_slice": True,
    })
    assert w.main(["--select"]) == 0
    assert probe.calls == [], "empty selective must not launch pytest"
    out = capsys.readouterr().out
    assert "无测试需跑" in out and "跳过执行" in out


def test_main_forced_full_bypasses_selection(monkeypatch, tmp_path, capsys) -> None:
    """--force 决策 -> 跑整个 tests、无 --no-cov、无选择化声明。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: _forced_decision())
    assert w.main(["--select", "--force"]) == 0
    argv, _ = probe.calls[0]
    assert "tests" in argv and "--no-cov" not in argv
    out = capsys.readouterr().out
    assert "选择化子集跑" not in out, "全量轮不得响亮声明为选择化"


def test_main_bare_wrapper_never_selects(monkeypatch, tmp_path) -> None:
    """poka-yoke: 裸跑本包装(无 --select) 绝不调用选择器, 恒全量。"""
    probe = _MainProbe(monkeypatch, tmp_path)

    def boom(opts, **kwargs):
        raise AssertionError("无 --select 不得调用 compute_decision")

    monkeypatch.setattr(w, "compute_decision", boom)
    assert w.main([]) == 0
    assert w.main(["--select", "--no-select"]) == 0  # --no-select 压过 --select, 仍不进选择器
    argv, _ = probe.calls[0]
    assert "tests" in argv and "--no-cov" not in argv


def test_main_passes_changed_override_and_select(monkeypatch, tmp_path) -> None:
    """--select 与 --changed-file 必须传入 compute_decision(试跑/确定性用)。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    seen: dict = {}

    def capture(opts, **kwargs):
        seen.update(opts)
        return _forced_decision()

    monkeypatch.setattr(w, "compute_decision", capture)
    assert w.main(["--select", "--changed-file", "src/a.py"]) == 0
    assert seen.get("select") is True
    assert seen.get("changed") == ["src/a.py"]
    assert probe.calls, "试跑仍需起 pytest"


def test_main_forwards_mode_and_drop_flag_to_report(monkeypatch, tmp_path) -> None:
    """S5 wiring: main writes decision mode/drop_baseline_slice into _write_report.

    Selective -> mode=selective, drop=True; full/collect -> drop=False.
    """
    probe = _MainProbe(monkeypatch, tmp_path)
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: _selective_decision())
    assert w.main(["--select"]) == 0
    assert probe.report_kwargs[-1] == {"mode": "selective", "drop_baseline_slice": True, "reused": False}

    assert w.main([]) == 0  # bare wrapper -> full
    assert probe.report_kwargs[-1] == {"mode": "full", "drop_baseline_slice": False, "reused": False}

    full = {"mode": "full", "reason": "stale-collection", "selected": [], "skipped": [],
            "skipped_count": 0, "changed": [], "directive": "",
            "auto_collect": True, "drop_baseline_slice": False}
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: full)
    monkeypatch.setattr(w, "run_auto_collect", lambda *args: {"base_commit": "head1234567890",
                                                            "test_files": 265})
    assert w.main(["--select"]) == 0
    assert probe.report_kwargs[-1] == {"mode": "full", "drop_baseline_slice": False, "reused": False}

# --------------------------------------------------------------------------- #
# 26-12-22-0138 s2: full 自动采集闭环接线 (D2 / D5 / D8 / D11)
# --------------------------------------------------------------------------- #
def _full_decision(auto_collect: bool = True) -> dict:
    return {
        "mode": "full", "reason": "stale-collection", "selected": [], "skipped": [],
        "skipped_count": 0, "changed": [], "directive": "",
        "auto_collect": auto_collect, "drop_baseline_slice": False,
    }


def test_main_full_auto_collect_refreshes_map_and_prints_guidance(monkeypatch, tmp_path, capsys) -> None:
    """D2/D8: full+auto_collect 在 pytest 成功后调 collector, 打印引导行, rc=0。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: _full_decision(True))
    seen: list[bool] = []

    def fake_collect(*args):
        seen.append(True)
        return {"base_commit": "head1234567890abcdef", "test_files": 265}

    monkeypatch.setattr(w, "run_auto_collect", fake_collect)
    assert w.main(["--select"]) == 0
    assert seen == [True], "pytest 成功后必须自动触发一次采集"
    assert "--cov-context=test" in probe.calls[0][0], "full+auto_collect 必须带 contexts 供采集"
    out = capsys.readouterr().out
    assert "全量采集轮" in out and "[自动采集并前移 base]" in out, "决策声明须与 auto_collect 一致"
    assert "自动采集完成" in out and "test-selection-map.json" in out
    assert "随正常提交入库" in out and "不要手工编辑或回退" in out
    assert probe.reports == [("stale-collection", 0)]


def test_main_full_collector_failure_loud_fails(monkeypatch, tmp_path, capsys) -> None:
    """D5: pytest 成功但 collector 失败 -> 整轮 rc≠0、报红、不写映射、base 不前移。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: _full_decision(True))

    def boom(*args):
        raise RuntimeError("cov db unreadable")

    monkeypatch.setattr(w, "run_auto_collect", boom)
    marks: list[bool] = []
    monkeypatch.setattr(w.gate_cache, "mark", lambda _root, ok, **k: marks.append(ok))
    assert w.main(["--select"]) == 1, "collector 失败必须整轮判失败"
    err = capsys.readouterr().err
    assert "自动采集失败" in err and "base 未前移" in err
    assert probe.reports == [("stale-collection", 1)], "报告必须记下真实失败 rc"
    assert marks == [False], "采集失败必须清凭据(ok=False), 下轮才自愈真跑"


def test_main_no_auto_collect_on_selective_or_poka_yoke_full(monkeypatch, tmp_path) -> None:
    """D11: selective 与 selection-not-enabled 裸 full 都不得触发采集。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    called: list[bool] = []

    def boom(*args):
        called.append(True)
        raise AssertionError("selective / poka-yoke full 不得触发 collector")

    monkeypatch.setattr(w, "run_auto_collect", boom)
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: _selective_decision())
    assert w.main(["--select"]) == 0
    assert w.main([]) == 0  # bare wrapper -> selection-not-enabled full
    assert called == []
    assert probe.calls


def test_main_explicit_no_auto_collect_full_skips(monkeypatch, tmp_path) -> None:
    """auto_collect=False 的 full 决策不触发采集。"""
    _MainProbe(monkeypatch, tmp_path)
    called: list[bool] = []

    def boom(*args):
        called.append(True)
        raise AssertionError("auto_collect=False 不得触发 collector")

    monkeypatch.setattr(w, "run_auto_collect", boom)
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: _full_decision(False))
    assert w.main(["--select"]) == 0
    assert called == []


def test_main_full_systemexit_from_collector_loud_fails(monkeypatch, tmp_path, capsys) -> None:
    """D5: _pick_root()/discover_cov() 的 SystemExit 也必须被捕成报红, 不裸崩。"""
    _MainProbe(monkeypatch, tmp_path)
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: _full_decision(True))

    def boom(*args):
        raise SystemExit("no 'cov' found under instance root")

    monkeypatch.setattr(w, "run_auto_collect", boom)
    assert w.main(["--select"]) == 1
    err = capsys.readouterr().err
    assert "自动采集失败" in err and "base 未前移" in err and "下一轮 full" in err


def test_main_full_auto_collect_skipped_when_pytest_fails(monkeypatch, tmp_path) -> None:
    """D2/D5: full+auto_collect=True 但 pytest 失败(rc≠0) 时绝不刷新映射/前移 base。"""
    probe = _MainProbe(monkeypatch, tmp_path, rc=7)
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: _full_decision(True))
    called: list[object] = []

    def boom(*args):
        called.append(True)
        raise AssertionError("pytest 失败轮不得触发 collector")

    monkeypatch.setattr(w, "run_auto_collect", boom)
    assert w.main(["--select"]) == 7
    assert called == []
    assert probe.reports == [("stale-collection", 7)]


def test_run_auto_collect_uses_clone_lane_dir(monkeypatch, tmp_path) -> None:
    """F1 + 计划 26-12-29-0020 D10: discover_cov 必须收到本仓
    `<base>/<slug>-<hash8>/<lane>`(默认 pytest.full, 或生效 AQ_TEST_LANE / 显式 --aq-lane),
    不再使用旧 `_requested_dir_name` / `--aq-tmp-dir`。"""
    import _test_lanes as lanes

    fake_bootstrap = SimpleNamespace(
        _pick_root=lambda: tmp_path / "base",
        AQ_TEST_LANE_ENV="AQ_TEST_LANE",
        _requested_lane=lambda argv: next(
            (a.split("=", 1)[1] if a.startswith("--aq-lane=") else
             argv[i + 1] if a == "--aq-lane" and i + 1 < len(argv) else None
             for i, a in enumerate(argv) if a == "--aq-lane" or a.startswith("--aq-lane=")), None
        ),
    )
    monkeypatch.setitem(sys.modules, "_tmp_bootstrap", fake_bootstrap)
    monkeypatch.delenv("AQ_TEST_LANE", raising=False)
    base = tmp_path / "base" / lanes.clone_dir_name(w.REPO_ROOT)
    seen: list[str] = []
    monkeypatch.setattr(collector, "discover_cov", lambda root: seen.append(root) or "cov.db")
    monkeypatch.setattr(collector, "auto_collect_map",
                        lambda db, repo, mp, **kw: ({"test_files": {}}, {"base_commit": "head"}))
    monkeypatch.setattr(collector, "write_map_atomic", lambda mp, data: None)
    monkeypatch.setattr(w, "_git", lambda args: "head")
    w.run_auto_collect([])
    assert seen == [str(base / "pytest.full")], seen
    w.run_auto_collect(["--aq-tmp-dir=deadbeef.diag"])
    assert seen[-1] == str(base / "pytest.full"), "旧 --aq-tmp-dir 已退役, 不得影响 lane"
    monkeypatch.setenv("AQ_TEST_LANE", "pytest.gate.2-0")
    w.run_auto_collect([])
    assert seen[-1] == str(base / "pytest.gate.2-0"), seen
    w.run_auto_collect(["--aq-lane=pytest.dbg.one"])
    assert seen[-1] == str(base / "pytest.dbg.one"), "显式 --aq-lane 优先于 env"


def test_run_auto_collect_prunes_only_on_unrestricted_round(monkeypatch, tmp_path) -> None:
    """F1 修复: 收窄 full 轮(pytest_rest 非空)传 prune_unrefreshed=False, 整轮才剪除。"""
    fake_bootstrap = SimpleNamespace(
        _pick_root=lambda: tmp_path / "base",
        AQ_TEST_LANE_ENV="AQ_TEST_LANE",
        _requested_lane=lambda argv: None,
    )
    monkeypatch.setitem(sys.modules, "_tmp_bootstrap", fake_bootstrap)
    monkeypatch.delenv("AQ_TEST_LANE", raising=False)
    seen: list[bool] = []

    def fake_auto(db, repo, mp, **kw):
        seen.append(kw["prune_unrefreshed"])
        return {"test_files": {}}, {"base_commit": "head"}

    monkeypatch.setattr(collector, "discover_cov", lambda root: "cov.db")
    monkeypatch.setattr(collector, "auto_collect_map", fake_auto)
    monkeypatch.setattr(collector, "write_map_atomic", lambda mp, data: None)
    monkeypatch.setattr(w, "_git", lambda args: "head")
    w.run_auto_collect([])
    w.run_auto_collect(["-k", "foo"])
    assert seen == [True, False], seen


def test_main_defaults_to_pytest_full_lane_env(monkeypatch, tmp_path) -> None:
    """计划 26-12-29-0020 D10: 默认落 pytest.full; 已有 AQ_TEST_LANE / --aq-lane 时保留生效 lane。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    monkeypatch.delenv("AQ_TEST_LANE", raising=False)
    assert w.main([]) == 0
    assert probe.calls[0][1]["env"]["AQ_TEST_LANE"] == "pytest.full"
    monkeypatch.setenv("AQ_TEST_LANE", "pytest.gate.2-0")
    assert w.main([]) == 0
    assert probe.calls[1][1]["env"]["AQ_TEST_LANE"] == "pytest.gate.2-0"
    assert w.main(["--aq-lane=pytest.dbg.one"]) == 0
    assert probe.calls[2][1]["env"]["AQ_TEST_LANE"] == "pytest.dbg.one"
    assert probe.calls[2][0][-1] == "--aq-lane=pytest.dbg.one"


def test_effective_full_lane_validates_lane(monkeypatch) -> None:
    """评审 r2 F15: _effective_full_lane 拼 cov 路径前须经 lanes.validate_lane rc=4 防 '../' 越界。"""
    monkeypatch.delenv("AQ_TEST_LANE", raising=False)
    assert w._effective_full_lane([]) == "pytest.full"
    monkeypatch.setenv("AQ_TEST_LANE", "../../other")
    with pytest.raises(SystemExit) as caught:
        w._effective_full_lane([])
    assert caught.value.code == 4
    with pytest.raises(SystemExit) as caught_cli:
        w._effective_full_lane(["--aq-lane=bad/../lane"])
    assert caught_cli.value.code == 4


def test_collector_auto_collect_map_pytest_gate(tmp_path) -> None:
    """D2/D5/D6/D8: auto_collect_map + write_map_atomic 在 pytest 门面下的直接覆盖。"""
    import sqlite3

    adir = tmp_path
    adb = adir / "cov"
    con = sqlite3.connect(str(adb))
    con.execute("CREATE TABLE context (id INTEGER PRIMARY KEY, context TEXT)")
    con.execute("CREATE TABLE file (id INTEGER PRIMARY KEY, path TEXT)")
    con.execute("CREATE TABLE arc (context_id INTEGER, file_id INTEGER, fromno INTEGER, tono INTEGER)")
    con.execute("INSERT INTO context VALUES (1, 'tests/unit/test_a.py::test_x|run')")
    con.execute("INSERT INTO file VALUES (1, ?)", (str(adir / "src" / "a.py"),))
    con.execute("INSERT INTO arc VALUES (1, 1, 1, 2)")
    con.commit()
    con.close()
    (adir / "src").mkdir(exist_ok=True)
    (adir / "src" / "a.py").write_text("a = 1\n", encoding="utf-8")
    (adir / "tests" / "unit").mkdir(parents=True, exist_ok=True)
    (adir / "tests" / "unit" / "test_a.py").write_text("def test_x(): pass\n", encoding="utf-8")
    amap = adir / "map.json"
    prev = {"schema_version": collector.SCHEMA_VERSION, "test_files": {
        "tests/unit/test_z.py": {
            "platform_footprints": {"linux": ["src/z.py"]},
            "platform_ts": {"linux": "2026-01-01T00:00:00Z"},
            "base_commit": "oldbase",
            "test_file_hash": "z",
        },
    }}
    amap.write_text(json.dumps(prev, indent=2), encoding="utf-8")
    merged, stats = collector.auto_collect_map(
        str(adb), str(adir), str(amap), platform="win32",
        ts="2026-12-22T00:00:00Z", base_commit="headnew", min_agg_entries=1,
    )
    assert stats["mode"] == "auto" and stats["base_commit"] == "headnew"
    assert merged[collector.GUIDANCE_KEY] == collector.GUIDANCE_TEXT
    a = merged["test_files"]["tests/unit/test_a.py"]
    z = merged["test_files"]["tests/unit/test_z.py"]
    assert a["base_commit"] == "headnew", "refreshed platform base must advance"
    assert z["platform_footprints"] == {"linux": ["src/z.py"]}, "other platform preserved"
    assert z["base_commit"] == "oldbase", "untouched platform base must stay old"
    collector.write_map_atomic(str(amap), merged)
    assert list(adir.glob(".test-selection-map.*.tmp")) == []
    assert json.loads(amap.read_text(encoding="utf-8"))[collector.GUIDANCE_KEY] == collector.GUIDANCE_TEXT
    # hollow coverage DB must fail closed without touching the map
    empty_db = adir / "cov_empty"
    con = sqlite3.connect(str(empty_db))
    con.execute("CREATE TABLE context (id INTEGER PRIMARY KEY, context TEXT)")
    con.execute("CREATE TABLE file (id INTEGER PRIMARY KEY, path TEXT)")
    con.execute("CREATE TABLE arc (context_id INTEGER, file_id INTEGER, fromno INTEGER, tono INTEGER)")
    con.commit()
    con.close()
    before = amap.read_text(encoding="utf-8")
    with pytest.raises(RuntimeError, match="too few"):
        collector.auto_collect_map(str(empty_db), str(adir), str(amap),
                                   platform="win32", base_commit="headnew2",
                                   min_agg_entries=1)
    assert amap.read_text(encoding="utf-8") == before, "map must stay intact on fail-closed"


def test_auto_collect_prunes_stale_entry_so_selective_recovers(tmp_path) -> None:
    """issue 26-12-31-0801 回归: full 轮未产出 per-test context 的旧条目被剪除,
    不再以陈旧 win32 ts 把每轮选择化升级 full; 该测试按未映射 fail-closed 强制纳入。"""
    import sqlite3
    from datetime import datetime, timezone

    repo = tmp_path
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("a = 1\n", encoding="utf-8")
    (repo / "tests" / "unit").mkdir(parents=True)
    fresh_tf = "tests/unit/test_a.py"
    stale_tf = "tests/unit/test_stale.py"
    (repo / fresh_tf).write_text("def test_x(): pass\n", encoding="utf-8")
    stale_body = "def test_zero_arc(): pass\n"
    (repo / stale_tf).write_text(stale_body, encoding="utf-8")

    db = repo / "cov"
    con = sqlite3.connect(str(db))
    con.execute("CREATE TABLE context (id INTEGER PRIMARY KEY, context TEXT)")
    con.execute("CREATE TABLE file (id INTEGER PRIMARY KEY, path TEXT)")
    con.execute("CREATE TABLE arc (context_id INTEGER, file_id INTEGER, fromno INTEGER, tono INTEGER)")
    con.execute("INSERT INTO context VALUES (1, ?)", (fresh_tf + "::test_x|run",))
    con.execute("INSERT INTO file VALUES (1, ?)", (str(repo / "src" / "a.py"),))
    con.execute("INSERT INTO arc VALUES (1, 1, 1, 2)")
    con.commit()
    con.close()

    map_path = repo / "map.json"
    prev = {"schema_version": collector.SCHEMA_VERSION, "test_files": {
        stale_tf: {
            "platform_footprints": {"win32": ["src/a.py"]},
            "platform_ts": {"win32": "2026-12-01T00:00:00Z"},
            "base_commit": "oldbase",
            "test_file_hash": hashlib.sha256(stale_body.encode()).hexdigest(),
        },
    }}
    map_path.write_text(json.dumps(prev), encoding="utf-8")
    merged, stats = collector.auto_collect_map(
        str(db), str(repo), str(map_path), platform="win32",
        ts="2026-12-31T00:00:00Z", base_commit="headnew", min_agg_entries=1,
    )
    assert stats["pruned_unrefreshed"] == [stale_tf], stats
    assert stale_tf not in merged["test_files"], merged["test_files"]

    d = sel.decide(
        merged, str(repo), enabled=True, platform="win32",
        now=datetime(2026, 12, 31, 0, 1, tzinfo=timezone.utc),
        changed_override=["src/a.py"], universe=[fresh_tf, stale_tf],
        rate_threshold=1.01,
    )
    assert d["mode"] == "selective", d
    assert d["reason"] == "footprint-window", d
    assert d["reasons"].get(stale_tf) == ["no-footprint-fail-closed"], d["reasons"]
    assert fresh_tf in d["selected"] and stale_tf in d["selected"], d["selected"]


# --------------------------------------------------------------------------- #
# S4 selector gate + real-decision / config wiring (F4, F5, F7, F8)
# --------------------------------------------------------------------------- #
def test_compute_decision_delegates_to_real_selector(monkeypatch, tmp_path) -> None:
    # F7: run the REAL compute_decision against a temp map (no canned decision)
    # and assert it delegates to sel.decide with the expected mode.
    tf = "tests/unit/test_real_route.py"
    idle = "tests/unit/test_idle.py"
    p = tmp_path / tf
    p.parent.mkdir(parents=True)
    p.write_text("body", encoding="utf-8")
    (tmp_path / idle).write_text("idle", encoding="utf-8")
    digest = hashlib.sha256(b"body").hexdigest()
    entry = {
        "platform_footprints": {sel.current_platform(): ["src/real.py"]},
        "platform_ts": {sel.current_platform(): "2999-01-01T00:00:00Z"},
        "base_commit": "base",
        "test_file_hash": digest,
    }
    idle_entry = {
        "platform_footprints": {sel.current_platform(): ["src/idle.py"]},
        "platform_ts": {sel.current_platform(): "2999-01-01T00:00:00Z"},
        "base_commit": "base",
        "test_file_hash": hashlib.sha256(b"idle").hexdigest(),
    }
    # Two mapped universe files; only 1/2 = 0.5 selected -> below the D4 0.60
    # degeneration threshold so this test exercises the selective route.
    map_data = {"schema_version": sel.SCHEMA_VERSION, "test_files": {tf: entry, idle: idle_entry}}
    map_path = tmp_path / "map.json"
    map_path.write_text(json.dumps(map_data), encoding="utf-8")
    monkeypatch.setattr(w, "MAP_PATH", map_path)
    monkeypatch.setattr(w, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(w, "map_guard_warning", lambda: None)  # guard 单独测, 这里只验委托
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
    # F8: test.full run line carries --select, and the flag is parsed by the wrapper.
    # 26-12-22-0138 D6: test.quick disabled/removed.
    cfg = (Path(w.REPO_ROOT) / ".commands" / "test" / "config.toml").read_text(encoding="utf-8")
    assert '[tasks."test.quick"]' not in cfg, "test.quick 必须已禁用删除"

    def run_line(task: str) -> str:
        marker = '[tasks."' + task + '"]'
        start = cfg.index(marker)
        end = cfg.find("[tasks.", start + len(marker))
        section = cfg[start:end if end != -1 else len(cfg)]
        for line in section.splitlines():
            if "=" in line and line.split("=", 1)[0].strip() == "run":
                return line
        raise AssertionError("missing run line for " + task)

    line = run_line("test.full")
    assert "--select" in line, "test.full run line must pass --select: " + line
    opts, _rest = w.parse_selection_args(["--select"])
    assert opts["select"] is True


# --------------------------------------------------------------------------- #
# S6 guards (D13.1 / D13.2 / D13.3 / D13.4)
# --------------------------------------------------------------------------- #
def test_map_guard_fails_closed(tmp_path, monkeypatch) -> None:
    """D13.1: reuse collector.validate_map; corrupt / schema / undersized -> warning -> FULL run."""
    tf = "tests/unit/test_guard.py"
    p = tmp_path / tf
    p.parent.mkdir(parents=True)
    p.write_text("body", encoding="utf-8")
    digest = hashlib.sha256(b"body").hexdigest()
    good = {
        "schema_version": collector.SCHEMA_VERSION,
        "test_files": {tf: {
            "platform_footprints": {"win32": ["src/a.py"]},
            "platform_ts": {"win32": "2999-01-01T00:00:00Z"},
            "base_commit": "b", "test_file_hash": digest,
        }},
    }
    mp = tmp_path / "map.json"
    monkeypatch_threshold = 1  # 1-entry synthetic map stands in for the real 265-entry artifact
    old_threshold = collector.MIN_MAP_ENTRIES
    collector.MIN_MAP_ENTRIES = monkeypatch_threshold
    try:
        mp.write_text(json.dumps(good), encoding="utf-8")
        assert w.map_guard_warning(mp, tmp_path) is None  # valid map -> no warning
        mp.write_text("{not json", encoding="utf-8")
        assert w.map_guard_warning(mp, tmp_path)  # corrupt -> reject
        mp.write_text(json.dumps({"schema_version": 999, "test_files": {}}), encoding="utf-8")
        assert w.map_guard_warning(mp, tmp_path)  # schema mismatch -> reject
        # F1: per-test hash drift is NOT a guard failure (sel.decide owns it)
        drifted = json.loads(json.dumps(good))
        drifted["test_files"][tf]["test_file_hash"] = "0" * 64
        mp.write_text(json.dumps(drifted), encoding="utf-8")
        assert w.map_guard_warning(mp, tmp_path) is None
        with pytest.raises(SystemExit):
            collector.validate_map(str(mp), str(tmp_path))  # --check path keeps full hash check
        d = sel.decide(drifted, str(tmp_path), enabled=True, changed_override=[], universe=set())
        assert d["mode"] == "selective" and tf in d["selected"]
        assert "hash-mismatch" in d["reasons"][tf]
    finally:
        collector.MIN_MAP_ENTRIES = old_threshold
    mp.write_text(json.dumps(good), encoding="utf-8")
    assert w.map_guard_warning(mp, tmp_path)  # undersized (real threshold) -> reject
    # guard resolves MAP_PATH / REPO_ROOT at call time (not bound at def time)
    patched_map = tmp_path / "patched.json"
    patched_map.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(w, "MAP_PATH", patched_map)
    monkeypatch.setattr(w, "REPO_ROOT", tmp_path)
    assert w.map_guard_warning()
    # the warning really fails closed to a full run (never silently selects)
    decision = sel.decide(good, str(tmp_path), enabled=True, map_warning="map schema guard: bad")
    assert decision["mode"] == "full" and decision["drop_baseline_slice"] is False


def test_main_forwards_guard_warning(monkeypatch, tmp_path) -> None:
    """D13.1 wiring: main passes the guard warning into compute_decision on a selective round."""
    probe = _MainProbe(monkeypatch, tmp_path)
    seen: dict = {}
    monkeypatch.setattr(w, "map_guard_warning", lambda: "map schema guard: bad")

    def capture(opts, **kwargs):
        seen["extra_warning"] = kwargs.get("extra_warning")
        return _forced_decision()

    monkeypatch.setattr(w, "compute_decision", capture)
    assert w.main(["--select"]) == 0
    assert probe.calls and seen["extra_warning"] == "map schema guard: bad"


def test_collector_merge_maps_pytest_gate(tmp_path) -> None:
    """D13.2: collision arbitration pure functions are covered by automated pytest."""
    def mk(fp, ts, base="o", digest="h"):
        return {"platform_footprints": fp, "platform_ts": ts,
                "base_commit": base, "test_file_hash": digest}

    old = {"schema_version": collector.SCHEMA_VERSION, "test_files": {
        "only_old.py": mk({"linux": ["src/z.py"]}, {"linux": "2026-01-01T00:00:00Z"}, "o", "h0"),
        "both.py": mk({"win32": ["src/b.py", "src/c.py"], "linux": ["src/l.py"]},
                      {"win32": "2026-03-01T00:00:00Z", "linux": "2026-01-01T00:00:00Z"},
                      "z-new", "new-h"),
    }}
    new = {"schema_version": collector.SCHEMA_VERSION, "test_files": {
        "only_new.py": mk({"win32": ["src/n.py"]}, {"win32": "2026-02-01T00:00:00Z"}, "n", "h1"),
        "both.py": mk({"win32": ["src/a.py", "src/b.py"]}, {"win32": "2026-01-01T00:00:00Z"},
                      "a-old", "old-h"),
    }}
    merged = collector.merge_maps(old, new)
    files = merged["test_files"]
    # one-sided take
    assert files["only_old.py"]["platform_footprints"] == {"linux": ["src/z.py"]}
    assert files["only_new.py"]["platform_footprints"] == {"win32": ["src/n.py"]}
    both = files["both.py"]
    # both-different footprints -> union by platform tag
    assert both["platform_footprints"]["win32"] == ["src/a.py", "src/b.py", "src/c.py"]
    assert both["platform_footprints"]["linux"] == ["src/l.py"]  # other-platform preservation
    assert both["platform_ts"]["win32"] == "2026-03-01T00:00:00Z"  # ts = max
    assert both["base_commit"] == "a-old"  # older collection -> larger window
    assert both["test_file_hash"] == "new-h"  # hash conflict -> newer timestamp wins
    # corrupt / schema-mismatch sides -> load_map fails closed, merge stays safe
    bad = tmp_path / "bad.json"
    for text in ("{not json", json.dumps({"schema_version": 2, "test_files": {}})):
        bad.write_text(text, encoding="utf-8")
        data, warning = collector.load_map(str(bad))
        assert warning and not data["test_files"]
        assert collector.merge_maps(data, new)["test_files"] == new["test_files"]


def test_selector_self_test_runs_in_pytest(monkeypatch) -> None:
    """D13.3: the 7 required checks + extras + bonus must actually execute under pytest.

    Extends the existing gate with spies (no duplicate checks): sel.self_test() still
    asserts the registry count == 7, so deleting a check turns this gate red.
    """
    called: list[str] = []

    def spy(name, fn):
        def run():
            called.append(name)
            return fn()
        return run

    monkeypatch.setattr(sel, "REQUIRED_CHECKS", [(n, spy(n, f)) for n, f in sel.REQUIRED_CHECKS])
    monkeypatch.setattr(sel, "EXTRA_CHECKS", [("extra:" + n, spy("extra:" + n, f)) for n, f in sel.EXTRA_CHECKS])
    monkeypatch.setattr(sel, "_check_bonus", spy("bonus", sel._check_bonus))
    sel.self_test()
    expected = [n for n, _ in sel.REQUIRED_CHECKS] + [n for n, _ in sel.EXTRA_CHECKS] + ["bonus"]
    assert called == expected, "every registered selector check must be invoked by the pytest gate"


def test_bare_pytest_never_selects() -> None:
    """D13.4: no pyproject addopts / conftest / CI file enables selection; bare pytest unchanged."""
    root = Path(w.REPO_ROOT)
    needles = ("--select", "--no-select", sel.ENV_ENABLE)
    skip_dirs = {".venv", ".git", "node_modules", "__pycache__"}
    surfaces = [root / name for name in ("pyproject.toml", "pytest.ini", "tox.ini", "setup.cfg")]
    surfaces += [
        p for p in root.rglob("conftest.py")
        if not any(part in skip_dirs for part in p.relative_to(root).parts)
    ]
    surfaces += sorted((root / ".github" / "workflows").glob("*.yml"))
    surfaces += sorted(root.glob(".gitlab-ci.yml"))
    checked = 0
    seen_conftest = 0
    for path in surfaces:
        if not path.is_file():
            continue
        checked += 1
        seen_conftest += path.name == "conftest.py"
        text = path.read_text(encoding="utf-8", errors="replace")
        for needle in needles:
            assert needle not in text, path.as_posix() + " must not enable selection: " + needle
    assert checked >= 2, "pytest config/conftest/CI surfaces must really be scanned"
    assert seen_conftest >= 3, "all nested conftest.py files (incl. .commands/ and tests/real/) must be scanned"


# --------------------------------------------------------------------------- #
# 闸门凭据接线 (issue 26-12-21-0427)
# --------------------------------------------------------------------------- #
def test_main_full_green_marks_credential(monkeypatch, tmp_path) -> None:
    """全量绿 → 记账 ok=True; 替身只收调用, 不碰真实缓存。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    marks: list[bool] = []
    monkeypatch.setattr(w.gate_cache, "mark", lambda _root, ok, **k: marks.append(ok))
    assert w.main(["--reason", "x"]) == 0
    assert len(probe.calls) == 1, "无凭据必须真跑"
    assert marks == [True]


def test_main_full_red_clears_credential(monkeypatch, tmp_path) -> None:
    """全量红 → 记账 ok=False(清该闸门凭据), rc 原样上抛。"""
    probe = _MainProbe(monkeypatch, tmp_path, rc=1)
    marks: list[bool] = []
    monkeypatch.setattr(w.gate_cache, "mark", lambda _root, ok, **k: marks.append(ok))
    assert w.main(["--reason", "x"]) == 1
    assert marks == [False]


def test_main_reuse_skips_pytest_and_report(monkeypatch, tmp_path, capsys) -> None:
    """绿凭据命中 → 不启 pytest / 不写 last.json / 不记账; 打印可审计原因。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    marks: list[bool] = []
    monkeypatch.setattr(w.gate_cache, "resolve",
                        lambda *_a, **_k: (True, "闸门复用: 指纹 abc12345, 真跑于 00:00"))
    monkeypatch.setattr(w.gate_cache, "mark", lambda _root, ok, **k: marks.append(ok))
    assert w.main(["--reason", "x"]) == 0
    assert probe.calls == [] and probe.reports == [] and marks == []
    assert "闸门复用: 指纹 abc12345" in capsys.readouterr().out


def test_main_selective_round_skips_cache(monkeypatch, tmp_path) -> None:
    """选择化轮结果不是全量结论 —— 凭据判定与记账都不许发生。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    seen: list[str] = []

    def resolve(*_a, **_k):
        seen.append("resolve")
        return False, "不应被调用"

    def mark(*_a, **_k):
        seen.append("mark")

    monkeypatch.setattr(w.gate_cache, "resolve", resolve)
    monkeypatch.setattr(w.gate_cache, "mark", mark)
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: _selective_decision())
    assert w.main(["--select", "--reason", "x"]) == 0
    assert probe.calls, "选择化轮仍须起 pytest"
    assert seen == [], "选择化轮不得读写凭据"


def test_main_collect_round_marks_credential(monkeypatch, tmp_path) -> None:
    """两态化后 full+auto_collect 轮是全量收集面 + 覆盖率, 参与凭据记账。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    marks: list[bool] = []
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: _full_decision(True))
    monkeypatch.setattr(w, "run_auto_collect",
                        lambda *args: {"base_commit": "head1234567890", "test_files": 265})
    monkeypatch.setattr(w.gate_cache, "mark", lambda _root, ok, **k: marks.append(ok))
    assert w.main(["--select"]) == 0
    assert probe.calls and marks == [True]


def test_main_no_gate_reuse_forces_run(monkeypatch, tmp_path) -> None:
    """--no-gate-reuse → force=True 传给判定层, 且旗标不透传 pytest。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    seen: dict = {}

    def resolve(*_a, **kwargs):
        seen.update(kwargs)
        return False, "强制真跑"

    monkeypatch.setattr(w.gate_cache, "resolve", resolve)
    assert w.main(["--reason", "x", "--no-gate-reuse"]) == 0
    assert seen.get("force") is True
    assert probe.calls and "--no-gate-reuse" not in probe.calls[0][0]


def test_main_narrowed_pytest_args_skip_cache(monkeypatch, tmp_path) -> None:
    """带 -k/-m/文件路径等收窄参数 → 禁用缓存: 既不复用全量凭据, 也不写窄跑绿结果。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    seen: list[str] = []

    def resolve(*_a, **_k):
        seen.append("resolve")
        return False, "不应被调用"

    def mark(*_a, **_k):
        seen.append("mark")

    monkeypatch.setattr(w.gate_cache, "resolve", resolve)
    monkeypatch.setattr(w.gate_cache, "mark", mark)
    assert w.main(["--reason", "x", "-k", "traffic"]) == 0
    assert probe.calls and "-k" in probe.calls[0][0]
    assert seen == [], "窄化参数轮不得读写凭据"


def test_main_drop_flag_alone_skips_cache(monkeypatch, tmp_path) -> None:
    """full 模式但 drop_baseline_slice=True → 不读写凭据(两个守卫各自独立)。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    seen: list[str] = []

    def resolve(*_a, **_k):
        seen.append("resolve")
        return False, "不应被调用"

    def mark(*_a, **_k):
        seen.append("mark")

    monkeypatch.setattr(w.gate_cache, "resolve", resolve)
    monkeypatch.setattr(w.gate_cache, "mark", mark)
    decision = {"mode": "full", "reason": "x", "selected": [], "skipped": [],
                "skipped_count": 0, "changed": [], "directive": "", "drop_baseline_slice": True}
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: decision)
    assert w.main(["--select", "--reason", "x"]) == 0
    assert probe.calls and seen == []


def test_main_selective_without_drop_flag_skips_cache(monkeypatch, tmp_path) -> None:
    """selective 模式但 drop_baseline_slice=False → 不读写凭据(两个守卫各自独立)。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    seen: list[str] = []

    def resolve(*_a, **_k):
        seen.append("resolve")
        return False, "不应被调用"

    def mark(*_a, **_k):
        seen.append("mark")

    monkeypatch.setattr(w.gate_cache, "resolve", resolve)
    monkeypatch.setattr(w.gate_cache, "mark", mark)
    decision = _selective_decision()
    decision["drop_baseline_slice"] = False
    monkeypatch.setattr(w, "compute_decision", lambda opts, **kwargs: decision)
    assert w.main(["--select", "--reason", "x"]) == 0
    assert probe.calls and seen == []



def test_main_force_env_forces_run(monkeypatch, tmp_path) -> None:
    """调度层旗标经 COMMANDS_NO_GATE_REUSE=1 透传 → force=True, 旗标不泄漏给 pytest。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    seen: dict = {}

    def resolve(*_a, **kwargs):
        seen.update(kwargs)
        return False, "强制真跑"

    monkeypatch.setattr(w.gate_cache, "resolve", resolve)
    monkeypatch.setenv(w.gate_cache.FORCE_ENV, "1")
    assert w.main(["--reason", "x"]) == 0
    assert seen.get("force") is True
    assert probe.calls and "--no-gate-reuse" not in probe.calls[0][0]


def test_main_reuse_writes_reused_signal(monkeypatch, tmp_path) -> None:
    """复用轮保留上一轮真跑数字, 只补 reused=True / reuse_reason 供提交链判切片。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    previous = {"passed": 100, "coverage_percent": 99.5, "reused": False, "rc": 0}
    (tmp_path / "last.json").write_text(json.dumps(previous), encoding="utf-8")
    monkeypatch.setattr(w.gate_cache, "resolve",
                        lambda *_a, **_k: (True, "命令复用「test.full」: 指纹 abc12345"))
    assert w.main(["--reason", "x"]) == 0
    assert probe.calls == [] and probe.reports == []
    data = json.loads((tmp_path / "last.json").read_text(encoding="utf-8"))
    assert data["reused"] is True and data["passed"] == 100
    assert "abc12345" in data["reuse_reason"]


def test_write_report_marks_real_run(monkeypatch, tmp_path) -> None:
    """真跑报告显式写 reused=False —— 提交链据此与复用轮区分。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    assert w.main(["--reason", "x"]) == 0
    assert probe.report_kwargs and probe.report_kwargs[0]["reused"] is False


def test_main_mark_failure_only_warns(monkeypatch, tmp_path, capsys) -> None:
    """凭据记账抛异常 → 只打 [WARN], rc 不受影响(fail-closed: 记账是副产物)。"""
    probe = _MainProbe(monkeypatch, tmp_path)

    def boom(*_a, **_k):
        raise RuntimeError("磁盘满")

    monkeypatch.setattr(w.gate_cache, "mark", boom)
    assert w.main(["--reason", "x"]) == 0
    assert probe.calls
    err = capsys.readouterr().err
    assert "[WARN]" in err and "记账失败" in err


def test_main_post_run_tree_change_does_not_mark_green(monkeypatch, tmp_path, capsys) -> None:
    """跑后树与判定时不同 → 打 WARN, 且把不一致的指纹交给 mark(拒绝写绿凭据)。"""
    probe = _MainProbe(monkeypatch, tmp_path)
    fps = iter(["fp-before", "fp-after"])
    seen: list[dict] = []
    monkeypatch.setattr(w.gate_cache, "fingerprint", lambda *a, **k: next(fps))
    monkeypatch.setattr(w.gate_cache, "mark", lambda *a, **k: seen.append(k))
    assert w.main(["--reason", "x"]) == 0
    assert probe.calls
    assert seen and seen[0].get("expected_fp") == "fp-before"
    assert seen[0].get("fp") == "fp-after"
    assert "[WARN]" in capsys.readouterr().err


def test_cache_surface_covers_repo_wide_py_guards(tmp_path) -> None:
    """issue 26-12-27-0823: 全库 rglob('*.py') 守卫读得到任意目录的 py, 指纹面必须全覆盖。"""
    # 1) 真实仓库: git 可见的每一个 .py 都落在 CACHE_SURFACE 内(与 _surface_digest 同口径)
    procs = [
        w.gate_cache._git_capture(w.REPO_ROOT, ["ls-tree", "-r", "--name-only", "HEAD"]),
        w.gate_cache._git_capture(w.REPO_ROOT, ["ls-files"]),
        w.gate_cache._git_capture(w.REPO_ROOT, ["ls-files", "--others", "--exclude-standard"]),
    ]
    assert all(procs), "git 必须可读, 守阵不作假绿"
    py_paths = sorted({line for proc in procs for line in proc.stdout.splitlines()
                       if line.endswith(".py")})
    assert py_paths, "真实仓库必须有 py 文件供扫描"
    assert any(p.startswith("src-cpp/") for p in py_paths), "回归前提: 仓库确有 src-cpp/ 下 py"
    missed = [p for p in py_paths
              if not any(fnmatch.fnmatchcase(p, s) for s in w.CACHE_SURFACE)]
    assert not missed, f"这些 py 不在指纹面内, 全库扫描守卫会被复用凭据掩盖: {missed[:10]}"

    # 2) 端到端: 在合成 git 仓的 src-cpp/tools/ 下新增 py, 真实指纹必须改变
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("a = 1\n", encoding="utf-8")
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    for args in (["git", "init", "-b", "main"], ["git", "add", "-A"], ["git", "commit", "-m", "base"]):
        assert subprocess.run(args, cwd=str(repo), capture_output=True, env=env).returncode == 0

    def fp() -> str | None:
        return _REAL_FINGERPRINT(repo, command_id=w.CACHE_COMMAND_ID,
                                 surface=w.CACHE_SURFACE, extra=w.CACHE_EXTRA)

    before = fp()
    assert before is not None
    added = repo / "src-cpp" / "tools" / "webui_snapshot_fixtures.py"
    added.parent.mkdir(parents=True)
    added.write_text("def fixture_helper():\n    return 0\n", encoding="utf-8")
    assert fp() != before, "src-cpp 下新增 py 必须换指纹, 否则凭据掩盖全库扫描守卫"
