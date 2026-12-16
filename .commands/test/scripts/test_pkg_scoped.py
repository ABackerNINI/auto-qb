"""test.pkg.scoped wrapper 的自测 —— 归并纯函数 + main 分支(子进程一律用替身, 不真跑 pytest)。

跑法: uv run pytest .commands -q --no-cov   (test.pkg 的口径)

## 测试计划

- test_single_pkg: plan() 单包路径归并为 ["kb"]
- test_multi_pkgs_sorted_dedup: plan() 多包归并排序去重(doc, kb)
- test_engine_path_is_not_a_pkg: .agents/skills/commands 引擎路径不归并为 .commands 包
- test_full_flag: --full 旗标置 True 且仍归并同条 .commands 包
- test_backslash_normalized_and_dedup: 反斜杠路径归一为正斜杠并去重
- test_bare_dash_filtered: 裸 `--` 分隔符被 plan() 过滤
- test_root_file_is_not_a_pkg: 仓库根文件(README/scripts)不归并为包
- test_zero_pkg_prints_hint_then_rc0: 0 包打可区分提示行(0 包/跳过实跑)后 rc 0 且不起子进程
- test_single_pkg_scopes_pytest: 单包 → 同一条 pytest 目标收窄到该包, 带 -q/--no-cov/-n
- test_full_delegates_to_test_pkg: --full → 转调 run.py run test.pkg(引擎必整跑, 语义不变)
- test_two_pkgs_runs_union: ≥2 包 → 同一条 pytest 跑受影响包并集(两目标都在 argv), 不再转调 test.pkg
"""

from __future__ import annotations

import subprocess

import pkg_scoped


class TestPlan:
    def test_single_pkg(self) -> None:
        assert pkg_scoped.plan([".commands/kb/scripts/x.py"]) == (False, ["kb"])

    def test_multi_pkgs_sorted_dedup(self) -> None:
        assert pkg_scoped.plan([".commands/doc/b.py", ".commands/kb/a.py", ".commands/kb/c.py"]) == (
            False,
            ["doc", "kb"],
        )

    def test_engine_path_is_not_a_pkg(self) -> None:
        assert pkg_scoped.plan([".agents/skills/commands/scripts/run.py"]) == (False, [])

    def test_full_flag(self) -> None:
        assert pkg_scoped.plan(["--full", ".commands/kb/a.py"]) == (True, ["kb"])

    def test_backslash_normalized_and_dedup(self) -> None:
        assert pkg_scoped.plan([".commands\\kb\\a.py", ".commands/kb/b.py"]) == (False, ["kb"])

    def test_bare_dash_filtered(self) -> None:
        # 引擎 `_extra` 剥不剥前导 `--` 都可能留下它 —— plan() 一律过滤(REMAINDER 行为有版本差)
        assert pkg_scoped.plan(["--", ".commands/kb/a.py"]) == (False, ["kb"])

    def test_root_file_is_not_a_pkg(self) -> None:
        assert pkg_scoped.plan(["README.md", "scripts/x.py"]) == (False, [])


class TestMain:
    @staticmethod
    def _fake_run(monkeypatch, calls):
        def fake_run(argv, **kw):
            calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 0)

        monkeypatch.setattr(pkg_scoped.subprocess, "run", fake_run)

    def test_zero_pkg_prints_hint_then_rc0(self, monkeypatch, capsys) -> None:
        # issue 26-11-17-2339: 零包兜底必须打可区分提示行, 不再静默 rc 0
        calls: list[list[str]] = []
        self._fake_run(monkeypatch, calls)
        assert pkg_scoped.main([]) == 0
        assert calls == []
        out = capsys.readouterr().out
        assert "0 包" in out and "跳过实跑" in out

    def test_single_pkg_scopes_pytest(self, monkeypatch) -> None:
        calls: list[list[str]] = []
        self._fake_run(monkeypatch, calls)
        assert pkg_scoped.main(["--", ".commands/kb/scripts/test_x.py"]) == 0
        assert len(calls) == 1
        argv = calls[0]
        assert argv[:3] == ["uv", "run", "pytest"]
        assert ".commands/kb" in argv
        assert "--no-cov" in argv and "-n" in argv

    def test_full_delegates_to_test_pkg(self, monkeypatch) -> None:
        calls: list[list[str]] = []
        self._fake_run(monkeypatch, calls)
        assert pkg_scoped.main(["--full", ".agents/skills/commands/scripts/run.py"]) == 0
        assert calls[0][-2:] == ["run", "test.pkg"]

    def test_two_pkgs_runs_union(self, monkeypatch) -> None:
        # 2026-12-17 D4 调整: ≥2 包不再保守转调 test.pkg 整跑, 改为同一条 pytest 跑受影响包并集
        calls: list[list[str]] = []
        self._fake_run(monkeypatch, calls)
        pkg_scoped.main([".commands/kb/a.py", ".commands/doc/b.py"])
        assert len(calls) == 1
        argv = calls[0]
        # 直接调 pytest(不是转调 run.py run test.pkg)
        assert argv[:3] == ["uv", "run", "pytest"]
        assert ".commands/doc" in argv and ".commands/kb" in argv
        assert argv[3:5] == [".commands/doc", ".commands/kb"]  # plan() 排序去重后的目标顺序
        assert "-q" in argv and "--no-cov" in argv and "-n" in argv
        assert "test.pkg" not in argv
        assert argv[-2:] != ["run", "test.pkg"]
