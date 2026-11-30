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
- test_main_rejects_without_reason: 无理由 → rc=1 + 用法, 且不起子进程
- test_main_rejects_whitespace_reason: 纯空白理由 → rc=1 + 用法, 且不起子进程
- test_main_runs_full_with_reason: 有理由 → 原 full 命令(pytest tests -q)被起, cwd=仓库根, 理由只打印不传给 pytest
- test_main_propagates_child_rc: 子进程非 0 → 原样上抛
- test_main_help_and_safety: --help / --safety 不打子进程, rc=0
- test_main_forwards_rest_args: main(["--reason","x","-k","traffic"]) 子进程 argv == [*PYTEST_CMD, "-k","traffic"](替身断言 rest 透传不丢)
"""

from __future__ import annotations

import subprocess

import test_full_reason as w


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


class _MainProbe:
    def __init__(self, monkeypatch, rc: int = 0):
        self.calls: list[tuple[list[str], dict]] = []
        self.rc = rc

        def fake_run(argv, **kwargs):
            self.calls.append((list(argv), kwargs))
            return subprocess.CompletedProcess(argv, self.rc)

        monkeypatch.setattr(w.subprocess, "run", fake_run)


def test_main_rejects_without_reason(monkeypatch, capsys) -> None:
    probe = _MainProbe(monkeypatch)
    assert w.main([]) == 1
    assert probe.calls == [], "无理由时绝不能起 pytest"
    err = capsys.readouterr().err
    assert "用法" in err and "--reason" in err


def test_main_rejects_whitespace_reason(monkeypatch, capsys) -> None:
    """纯空白理由必须按「无理由」拒跑, 绝不能放行执行 pytest。"""
    probe = _MainProbe(monkeypatch)
    assert w.main(["--reason", "   "]) == 1
    assert probe.calls == [], "纯空白理由时绝不能起 pytest"
    err = capsys.readouterr().err
    assert "用法" in err and "--reason" in err


def test_main_runs_full_with_reason(monkeypatch, capsys) -> None:
    probe = _MainProbe(monkeypatch)
    assert w.main(["--reason", "改了流量聚合, 全量复核"]) == 0
    assert len(probe.calls) == 1
    argv, kwargs = probe.calls[0]
    assert argv == w.PYTEST_CMD, "理由不得透传给 pytest, 只执行原 full 命令"
    assert kwargs["cwd"] == str(w.REPO_ROOT)
    assert "全量复核" in capsys.readouterr().out


def test_main_forwards_rest_args(monkeypatch) -> None:
    """--reason 之后的 rest 必须原样透传给 pytest, 不被理由解析吞掉。"""
    probe = _MainProbe(monkeypatch)
    assert w.main(["--reason", "x", "-k", "traffic"]) == 0
    assert len(probe.calls) == 1
    argv, _kwargs = probe.calls[0]
    assert argv == [*w.PYTEST_CMD, "-k", "traffic"]


def test_main_propagates_child_rc(monkeypatch) -> None:
    probe = _MainProbe(monkeypatch, rc=7)
    assert w.main(["--reason", "x"]) == 7


def test_main_help_and_safety(monkeypatch, capsys) -> None:
    probe = _MainProbe(monkeypatch)
    assert w.main(["--help"]) == 0
    assert w.main(["--safety"]) == 0
    assert probe.calls == []
    assert "--reason" in capsys.readouterr().out
