"""test.commands wrapper 的自测 —— 分发纯函数 + main 分支(子进程一律用替身, 不真跑 pytest)。

跑法: uv run pytest .commands -q --no-cov   (test.commands 的口径)

## 测试计划

- test_single_pkg: plan() 单包路径 → Plan(engine=False, pkgs=("kb",), root_files=())
- test_pkg_only_argv_is_nonempty: 只有包改动的单占位符 argv 也产出非空 Plan(不依赖双占位符同时在场)
- test_multi_pkgs_sorted_dedup: plan() 多包排序去重(doc, kb)
- test_engine_path_sets_engine_flag: .agents/skills/commands 引擎路径 → engine=True, 不混进包
- test_engine_only_argv_is_nonempty: 只有引擎改动的单占位符 argv 也产出非空 Plan(不依赖双占位符同时在场)
- test_root_file_is_global_not_pkg: .commands/conftest.py → 根级全局标志, 不产生伪包名 conftest.py
- test_root_test_guard_is_global: .commands/test_conftest_guard.py → 根级全局, 不产生伪包名
- test_future_root_file_is_global: 未来任何 .commands/<file> 无子目录 → 根级全局
- test_backslash_normalized_and_dedup: 反斜杠归一为正斜杠并去重
- test_bare_dash_filtered: 裸 `--` 分隔符被 plan() 过滤
- test_repo_root_file_is_not_a_pkg: 仓库根文件(README/scripts)不归为包也不归为全局
- test_combined_engine_pkg_root: 引擎+包+根级同时命中 → 三个标志都在
- test_combined_types_ignore_unrelated_paths: 单占位符 argv 同含引擎/包/根级与无关路径 → 三类分流且无关路径忽略
- test_zero_prints_hint_then_rc0: 0 项打可区分提示行(0 改动/跳过实跑)后 rc 0 且不起子进程
- test_single_pkg_scopes_pytest: 单包 → 同一条 pytest 目标收窄到该包, 带 -q/--no-cov/-n
- test_engine_runs_engine_tests: 引擎改动 → 只跑引擎测试目录 .agents/skills/commands
- test_engine_plus_pkgs_scopes_union: 引擎+包(无根级全局) → 同一条 pytest 拼引擎目录 + 受影响包并集
- test_root_global_runs_all_packages: 根级全局文件 → 跑全部包(.commands + 引擎整跑配方)
- test_combined_dispatch_runs_all_once: 全局与包/engine 同命中 → 合并跑全套, 只起一条子进程
- test_two_pkgs_runs_union: ≥2 包 → 同一条 pytest 跑受影响包并集(排序去重)
- test_fail_closed_rc_passthrough: pytest rc=5(收集空)原样透传, 不做成功兜底
- test_no_tmpdir_preset: 子进程不预设 TMPDIR(现行自举口径, 不回退 R:/ 前缀)
"""

from __future__ import annotations

import subprocess

import commands_scoped


class TestPlan:
    def test_single_pkg(self) -> None:
        assert commands_scoped.plan([".commands/kb/scripts/x.py"]) == (False, ("kb",), ())

    def test_pkg_only_argv_is_nonempty(self) -> None:
        # 单占位符 OR 只展开出包路径时, plan() 仍须产出非空 Plan
        p = commands_scoped.plan([".commands/kb/scripts/x.py"])
        assert p == commands_scoped.Plan(False, ("kb",), ())
        assert any((p.engine, p.pkgs, p.root_files))

    def test_multi_pkgs_sorted_dedup(self) -> None:
        assert commands_scoped.plan([".commands/doc/b.py", ".commands/kb/a.py", ".commands/kb/c.py"]) == (
            False, ("doc", "kb"), ()
        )

    def test_engine_path_sets_engine_flag(self) -> None:
        p = commands_scoped.plan([".agents/skills/commands/scripts/run.py"])
        assert p.engine is True and p.pkgs == () and p.root_files == ()

    def test_engine_only_argv_is_nonempty(self) -> None:
        # 单占位符 OR 只展开出引擎路径时, plan() 仍须产出非空 Plan
        p = commands_scoped.plan([".agents/skills/commands/scripts/run.py"])
        assert p == commands_scoped.Plan(True, (), ())
        assert any((p.engine, p.pkgs, p.root_files))

    def test_root_file_is_global_not_pkg(self) -> None:
        # 旧 plan() 把 .commands/conftest.py 误读成伪包名 "conftest.py" —— 现必须为根级全局
        p = commands_scoped.plan([".commands/conftest.py"])
        assert p.engine is False and p.pkgs == () and p.root_files == ("conftest.py",)
        assert "conftest.py" not in p.pkgs

    def test_root_test_guard_is_global(self) -> None:
        p = commands_scoped.plan([".commands/test_conftest_guard.py"])
        assert p.pkgs == () and p.root_files == ("test_conftest_guard.py",)

    def test_future_root_file_is_global(self) -> None:
        # 未来任何 .commands/<file> 无子目录都归全局, 不产生伪包名
        p = commands_scoped.plan([".commands/new_helper.py"])
        assert p.pkgs == () and p.root_files == ("new_helper.py",)

    def test_backslash_normalized_and_dedup(self) -> None:
        assert commands_scoped.plan([".commands\\kb\\a.py", ".commands/kb/b.py"]) == (False, ("kb",), ())

    def test_bare_dash_filtered(self) -> None:
        # 引擎 `_extra` 剥不剥前导 `--` 都可能留下它 —— plan() 一律过滤(REMAINDER 行为有版本差)
        assert commands_scoped.plan(["--", ".commands/kb/a.py"]) == (False, ("kb",), ())

    def test_repo_root_file_is_not_a_pkg(self) -> None:
        assert commands_scoped.plan(["README.md", "scripts/x.py"]) == (False, (), ())

    def test_combined_engine_pkg_root(self) -> None:
        p = commands_scoped.plan([
            ".agents/skills/commands/scripts/run.py",
            ".commands/kb/a.py",
            ".commands/conftest.py",
        ])
        assert p == (True, ("kb",), ("conftest.py",))

    def test_combined_types_ignore_unrelated_paths(self) -> None:
        # OR 占位符只喂包/引擎两棵树, 但 plan() 仍须忽略混入的无关路径(兜底口径)
        p = commands_scoped.plan([
            "memory-bank/x.md",
            ".commands/kb/scripts/x.py",
            ".agents/skills/commands/scripts/run.py",
            ".commands/conftest.py",
        ])
        assert p == (True, ("kb",), ("conftest.py",))


class TestMain:
    @staticmethod
    def _fake_run(monkeypatch, calls, rc=0):
        def fake_run(argv, **kw):
            calls.append(list(argv))
            calls.append(dict(kw))
            return subprocess.CompletedProcess(argv, rc)

        monkeypatch.setattr(commands_scoped.subprocess, "run", fake_run)

    def test_zero_prints_hint_then_rc0(self, monkeypatch, capsys) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls)
        assert commands_scoped.main([]) == 0
        assert calls == []
        out = capsys.readouterr().out
        assert "0 改动" in out and "跳过实跑" in out

    def test_single_pkg_scopes_pytest(self, monkeypatch) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls)
        assert commands_scoped.main(["--", ".commands/kb/scripts/test_x.py"]) == 0
        argv = calls[0]
        assert argv[:3] == ["uv", "run", "pytest"]
        assert commands_scoped.ENGINE_DIR not in argv
        assert ".commands/kb" in argv
        assert "--no-cov" in argv and "-n" in argv

    def test_engine_runs_engine_tests(self, monkeypatch) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls)
        assert commands_scoped.main([".agents/skills/commands/scripts/run.py"]) == 0
        argv = calls[0]
        assert argv[:3] == ["uv", "run", "pytest"]
        assert ".agents/skills/commands" in argv
        assert not any(a.startswith(".commands/") for a in argv)

    def test_engine_plus_pkgs_scopes_union(self, monkeypatch) -> None:
        """引擎+包(无根级文件)是 wrapper 合并后独有的拼接分支, 必须钉住, 不能被误判成全跑。"""
        calls: list = []
        self._fake_run(monkeypatch, calls)
        assert commands_scoped.main([
            ".agents/skills/commands/scripts/run.py", ".commands/kb/a.py", ".commands/doc/b.py"
        ]) == 0
        assert len([c for c in calls if isinstance(c, list)]) == 1  # 一条 pytest, 不是分两条
        argv = [c for c in calls if isinstance(c, list)][0]
        assert argv[3:6] == [commands_scoped.ENGINE_DIR, ".commands/doc", ".commands/kb"]
        assert ".commands" not in argv  # 未升级成全跑
        assert ".commands/conftest.py" not in argv  # 未产生伪根级目标

    def test_root_global_runs_all_packages(self, monkeypatch) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls)
        assert commands_scoped.main([".commands/conftest.py"]) == 0
        argv = calls[0]
        assert argv[:3] == ["uv", "run", "pytest"]
        assert ".commands" in argv and ".agents/skills/commands" in argv
        # 根级文件本身不作为 pytest 目标(不产生伪包名)
        assert ".commands/conftest.py" not in argv

    def test_combined_dispatch_runs_all_once(self, monkeypatch) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls)
        assert commands_scoped.main([
            ".commands/conftest.py", ".commands/kb/a.py", ".agents/skills/commands/scripts/run.py"
        ]) == 0
        assert len([c for c in calls if isinstance(c, list)]) == 1  # 只起一条子进程
        argv = [c for c in calls if isinstance(c, list)][0]
        assert ".commands" in argv and ".agents/skills/commands" in argv

    def test_two_pkgs_runs_union(self, monkeypatch) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls)
        commands_scoped.main([".commands/kb/a.py", ".commands/doc/b.py"])
        argv = [c for c in calls if isinstance(c, list)][0]
        assert argv[:3] == ["uv", "run", "pytest"]
        assert argv[3:5] == [".commands/doc", ".commands/kb"]  # plan() 排序去重后的目标顺序
        assert "-q" in argv and "--no-cov" in argv and "-n" in argv

    def test_fail_closed_rc_passthrough(self, monkeypatch) -> None:
        # 收集空 rc=5 必须原样透传让闸门 FAIL(issue 26-11-01-0921), 不做成功兜底
        calls: list = []
        self._fake_run(monkeypatch, calls, rc=5)
        assert commands_scoped.main([".commands/kb/a.py"]) == 5

    def test_no_tmpdir_preset(self, monkeypatch) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls)
        commands_scoped.main([".commands/kb/a.py"])
        kw = [c for c in calls if isinstance(c, dict)][0]
        assert "env" not in kw or "TMPDIR" not in kw.get("env", {})
