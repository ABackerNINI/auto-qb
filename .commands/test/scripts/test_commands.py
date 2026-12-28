"""test.commands wrapper 的自测 —— 分发纯函数 + main 分支(子进程一律用替身, 不真跑 pytest)。

跑法: uv run pytest .commands -q --no-cov   (test.commands 的口径)

## 测试计划

- test_single_pkg: plan() 单包路径 → Plan(engine=False, skills=(), pkgs=("kb",), root_files=())
- test_pkg_only_argv_is_nonempty: 只有包改动的单占位符 argv 也产出非空 Plan(不依赖双占位符同时在场)
- test_multi_pkgs_sorted_dedup: plan() 多包排序去重(doc, kb)
- test_engine_path_sets_engine_flag: .agents/skills/commands 引擎路径 → engine=True 且 skills=("commands",), 不混进包
- test_engine_only_argv_is_nonempty: 只有引擎改动的单占位符 argv 也产出非空 Plan(不依赖双占位符同时在场)
- test_skill_path_sets_skill: .agents/skills/<skill>/** → skills 收录该 skill, 不误判 engine/包
- test_skill_root_file_ignored: .agents/skills/<file> 根级文件不算 skill 命中
- test_skill_hidden_dir_ignored: .agents/skills/.config/** 隐藏目录不算 skill 命中
- test_ui_skills_ignored: .agents/ui-skills/** 第三方语料不算 skill 命中
- test_multi_skills_sorted_dedup: 多 skill 排序去重, 与包/引擎互不混淆
- test_skill_backslash_normalized: skill 路径反斜杠归一为正斜杠
- test_root_file_is_global_not_pkg: .commands/conftest.py → 根级全局标志, 不产生伪包名 conftest.py
- test_root_test_guard_is_global: .commands/test_conftest_guard.py → 根级全局, 不产生伪包名
- test_future_root_file_is_global: 未来任何 .commands/<file> 无子目录 → 根级全局
- test_backslash_normalized_and_dedup: 反斜杠归一为正斜杠并去重
- test_bare_dash_filtered: 裸 `--` 分隔符被 plan() 过滤
- test_repo_root_file_is_not_a_pkg: 仓库根文件(README/scripts)不归为包也不归为全局
- test_combined_engine_pkg_root: 引擎+包+根级同时命中 → 三个标志都在
- test_combined_types_ignore_unrelated_paths: 单占位符 argv 同含引擎/skill/包/根级与无关路径 → 各分流且无关路径忽略
- test_zero_prints_hint_then_rc0: 0 项打可区分提示行(0 改动/跳过实跑)后 rc 0 且不起子进程
- test_single_pkg_scopes_pytest: 单包 → 同一条 pytest 目标收窄到该包, 带 -q/--no-cov/-n
- test_engine_runs_engine_tests: 引擎改动 → 只跑引擎 tests/ 目录, 带 skill 口径与 ws 排除
- test_engine_plus_pkgs_scopes_union: 引擎+包(无根级文件) → 两条 pytest 分别跑引擎 tests/ 与受影响包并集
- test_skill_without_tests_is_legal_skip: skill 无 tests/ 目录 → 打合法跳过提示后 rc 0 且不起子进程
- test_skill_with_tests_runs_workscenarios_flags: skill 有 tests/ → 用 -o addopts=/-n 0/--no-cov 并排除 ws 套件
- test_skill_plus_pkgs_runs_split: skill+包 → skill 与包各起一条 pytest, 各自用对应口径
- test_skill_empty_collection_rc5_fail_closed: skill tests/ 收集空 rc=5 原样透传判 FAIL
- test_root_global_runs_all_packages_and_skills: 根级全局文件 → 跑全部包 + 全部 skill tests/(两条 pytest)
- test_combined_dispatch_runs_all_split: 全局与包/skill/engine 同命中 → skill 与包各起一条 pytest
- test_two_pkgs_runs_union: ≥2 包 → 同一条 pytest 跑受影响包并集(排序去重)
- test_full_flag_runs_full_surface: --all → 各 skill tests/ + 三个自持包分两条跑, 排除 ws 套件, rc 透传
- test_fail_closed_rc_passthrough: pytest rc=5(收集空)原样透传, 不做成功兜底
- test_no_tmpdir_preset: 子进程 env 的 TMPDIR/TEMP/TMP 指向 pytest.main lane(含 auto-qb-tests 标记), 不回退 R:/ 前缀
- test_pytest_main_lane_wired: test.perf / test.workscenarios 经 _test_lanes.py exec --lane pytest.main, test.commands 走同 lane
- test_pytest_env_inherited_bootstrap_reuse: 继承本仓 pytest.main lane 时幂等复用、不 acquire/release
- test_run_split_releases_lock_on_subprocess_exception: 子进程抛异常时 finally 仍释放 lane 锁
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

import commands_scoped


class TestPlan:
    def test_single_pkg(self) -> None:
        assert commands_scoped.plan([".commands/kb/scripts/x.py"]) == (False, (), ("kb",), ())

    def test_pkg_only_argv_is_nonempty(self) -> None:
        # 单占位符 OR 只展开出包路径时, plan() 仍须产出非空 Plan
        p = commands_scoped.plan([".commands/kb/scripts/x.py"])
        assert p == commands_scoped.Plan(False, (), ("kb",), ())
        assert any((p.engine, p.skills, p.pkgs, p.root_files))

    def test_multi_pkgs_sorted_dedup(self) -> None:
        assert commands_scoped.plan([".commands/doc/b.py", ".commands/kb/a.py", ".commands/kb/c.py"]) == (
            False, (), ("doc", "kb"), ()
        )

    def test_engine_path_sets_engine_flag(self) -> None:
        p = commands_scoped.plan([".agents/skills/commands/scripts/run.py"])
        assert p == (True, ("commands",), (), ())

    def test_engine_only_argv_is_nonempty(self) -> None:
        # 单占位符 OR 只展开出引擎路径时, plan() 仍须产出非空 Plan
        p = commands_scoped.plan([".agents/skills/commands/scripts/run.py"])
        assert p == commands_scoped.Plan(True, ("commands",), (), ())
        assert any((p.engine, p.skills, p.pkgs, p.root_files))

    def test_skill_path_sets_skill(self) -> None:
        p = commands_scoped.plan([".agents/skills/memory-bank/scripts/gen_kb_index.py"])
        assert p == (False, ("memory-bank",), (), ())

    def test_skill_root_file_ignored(self) -> None:
        assert commands_scoped.plan([".agents/skills/README.md", ".agents/skills/foo.toml"]) == (
            False, (), (), ()
        )

    def test_skill_hidden_dir_ignored(self) -> None:
        assert commands_scoped.plan([".agents/skills/.config/sync.toml"]) == (False, (), (), ())

    def test_ui_skills_ignored(self) -> None:
        assert commands_scoped.plan([".agents/ui-skills/create-agentsmd/SKILL.md"]) == (
            False, (), (), ()
        )

    def test_multi_skills_sorted_dedup(self) -> None:
        p = commands_scoped.plan([
            ".agents/skills/release/scripts/release_step.py",
            ".agents/skills/memory-bank/tests/test_a.py",
            ".agents/skills/release/SKILL.md",
            ".commands/test/config.toml",
        ])
        assert p == (False, ("memory-bank", "release"), ("test",), ())

    def test_skill_backslash_normalized(self) -> None:
        assert commands_scoped.plan([".agents\\skills\\release\\tests\\test_x.py"]) == (
            False, ("release",), (), ()
        )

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
        assert commands_scoped.plan([".commands\\kb\\a.py", ".commands/kb/b.py"]) == (False, (), ("kb",), ())

    def test_bare_dash_filtered(self) -> None:
        # 引擎 `_extra` 剥不剥前导 `--` 都可能留下它 —— plan() 一律过滤(REMAINDER 行为有版本差)
        assert commands_scoped.plan(["--", ".commands/kb/a.py"]) == (False, (), ("kb",), ())

    def test_repo_root_file_is_not_a_pkg(self) -> None:
        assert commands_scoped.plan(["README.md", "scripts/x.py"]) == (False, (), (), ())

    def test_combined_engine_pkg_root(self) -> None:
        p = commands_scoped.plan([
            ".agents/skills/commands/scripts/run.py",
            ".commands/kb/a.py",
            ".commands/conftest.py",
        ])
        assert p == (True, ("commands",), ("kb",), ("conftest.py",))

    def test_combined_types_ignore_unrelated_paths(self) -> None:
        # OR 占位符只喂包/skill 两棵树, 但 plan() 仍须忽略混入的无关路径(兜底口径)
        p = commands_scoped.plan([
            "memory-bank/x.md",
            ".commands/kb/scripts/x.py",
            ".agents/skills/commands/scripts/run.py",
            ".agents/skills/memory-bank/scripts/gen_kb_index.py",
            ".agents/ui-skills/foo/SKILL.md",
            ".commands/conftest.py",
        ])
        assert p == (True, ("commands", "memory-bank"), ("kb",), ("conftest.py",))


class TestMain:
    @staticmethod
    def _fake_run(monkeypatch, calls, rc=0):
        def fake_run(argv, **kw):
            calls.append(list(argv))
            calls.append(dict(kw))
            return subprocess.CompletedProcess(argv, rc)

        def reject_real_base():
            raise AssertionError("单测不许探测真实 tmp 根或抢真实 pytest.main lane")

        # _pytest_env() 会真调 lanes.acquire('pytest.main'): 单测里打桩到假 lane,
        # 不抢真内核锁、不整删真实 pytest.main 目录(与并行测试互撞)。
        fake_lane = Path("R:/Temp/auto-qb-tests/auto-qb-wbai-c1-faketest/pytest.main")
        monkeypatch.setattr(commands_scoped.lanes, "_pick_root", reject_real_base)
        monkeypatch.setattr(commands_scoped.lanes, "acquire", lambda lane: fake_lane)
        monkeypatch.setattr(commands_scoped.lanes, "release", lambda: None)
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
        assert ".agents/skills/commands/tests" in argv
        assert "-o" in argv and "addopts=" in argv and "-n" in argv and "0" in argv
        assert commands_scoped.WS_IGNORE in argv
        assert not any(a.startswith(".commands/") for a in argv)

    def test_engine_plus_pkgs_scopes_union(self, monkeypatch) -> None:
        """引擎+包(无根级文件)必须分成两条 pytest, 避免两棵树的 conftest.py 同名冲突。"""
        calls: list = []
        self._fake_run(monkeypatch, calls)
        assert commands_scoped.main([
            ".agents/skills/commands/scripts/run.py", ".commands/kb/a.py", ".commands/doc/b.py"
        ]) == 0
        cmds = [c for c in calls if isinstance(c, list)]
        assert len(cmds) == 2
        assert cmds[0][3:] == [".agents/skills/commands/tests", *commands_scoped.SKILL_PYTEST_TAIL]
        assert cmds[1][3:] == [".commands/doc", ".commands/kb", *commands_scoped.PKG_PYTEST_TAIL]
        assert ".commands" not in cmds[1]  # 未升级成全跑

    def test_skill_without_tests_is_legal_skip(self, monkeypatch, capsys) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls)
        assert commands_scoped.main([".agents/skills/no-tests-skill/SKILL.md"]) == 0
        assert calls == []
        out = capsys.readouterr().out
        assert "无 tests/ 目录" in out and "合法跳过" in out

    def test_skill_with_tests_runs_workscenarios_flags(self, monkeypatch) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls)
        assert commands_scoped.main([".agents/skills/memory-bank/scripts/gen_kb_index.py"]) == 0
        argv = calls[0]
        assert argv[3:4] == [".agents/skills/memory-bank/tests"]
        for flag in ("-q", "-o", "addopts=", "-n", "0", "--no-cov", commands_scoped.WS_IGNORE):
            assert flag in argv
        assert not any(".commands" in a for a in argv)

    def test_skill_plus_pkgs_runs_split(self, monkeypatch) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls)
        assert commands_scoped.main([
            ".agents/skills/release/SKILL.md", ".commands/kb/a.py", ".commands/doc/b.py"
        ]) == 0
        cmds = [c for c in calls if isinstance(c, list)]
        assert len(cmds) == 2
        assert cmds[0][3:4] == [".agents/skills/release/tests"]
        assert "addopts=" in cmds[0] and commands_scoped.WS_IGNORE in cmds[0]
        assert cmds[1][3:5] == [".commands/doc", ".commands/kb"]
        assert "addopts=" not in cmds[1]

    def test_skill_empty_collection_rc5_fail_closed(self, monkeypatch) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls, rc=5)
        assert commands_scoped.main([".agents/skills/release/SKILL.md"]) == 5

    def test_root_global_runs_all_packages_and_skills(self, monkeypatch) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls)
        assert commands_scoped.main([".commands/conftest.py"]) == 0
        cmds = [c for c in calls if isinstance(c, list)]
        assert len(cmds) == 2
        assert cmds[0][:3] == ["uv", "run", "pytest"]
        assert ".agents/skills/commands/tests" in cmds[0]
        assert ".agents/skills/memory-bank/tests" in cmds[0]
        assert cmds[1][3:4] == [".commands"]
        # 根级文件本身不作为 pytest 目标(不产生伪包名)
        assert ".commands/conftest.py" not in cmds[1]

    def test_combined_dispatch_runs_all_split(self, monkeypatch) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls)
        assert commands_scoped.main([
            ".commands/conftest.py", ".commands/kb/a.py", ".agents/skills/commands/scripts/run.py"
        ]) == 0
        cmds = [c for c in calls if isinstance(c, list)]
        assert len(cmds) == 2
        assert ".agents/skills/commands/tests" in cmds[0] and ".commands" not in cmds[0]
        assert cmds[1][3:4] == [".commands"]

    def test_two_pkgs_runs_union(self, monkeypatch) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls)
        commands_scoped.main([".commands/kb/a.py", ".commands/doc/b.py"])
        argv = [c for c in calls if isinstance(c, list)][0]
        assert argv[:3] == ["uv", "run", "pytest"]
        assert argv[3:5] == [".commands/doc", ".commands/kb"]  # plan() 排序去重后的目标顺序
        assert "-q" in argv and "--no-cov" in argv and "-n" in argv

    def test_full_flag_runs_full_surface(self, monkeypatch) -> None:
        calls: list = []
        self._fake_run(monkeypatch, calls, rc=5)
        assert commands_scoped.main(["--", "--all"]) == 5
        cmds = [c for c in calls if isinstance(c, list)]
        assert len(cmds) == 2
        assert cmds[0][:3] == ["uv", "run", "pytest"]
        assert set(commands_scoped.all_skill_targets()) <= set(cmds[0])
        assert ".agents/skills/commands/tests" in cmds[0]
        assert commands_scoped.WS_IGNORE in cmds[0] and "addopts=" in cmds[0]
        assert set(commands_scoped.SELF_CONTAINED_PKGS) <= set(cmds[1][3:])

    def test_fail_closed_rc_passthrough(self, monkeypatch) -> None:
        # 收集空 rc=5 必须原样透传让闸门 FAIL(issue 26-11-01-0921), 不做成功兜底
        calls: list = []
        self._fake_run(monkeypatch, calls, rc=5)
        assert commands_scoped.main([".commands/kb/a.py"]) == 5

    def test_no_tmpdir_preset(self, monkeypatch) -> None:
        """计划 26-12-29-0020 D11: .commands 与 skill tests 不加载 tests/conftest.py,
        故由 wrapper 经 _test_lanes 把 TMPDIR/TEMP/TMP 指到 pytest.main lane。"""
        calls: list = []
        self._fake_run(monkeypatch, calls)
        commands_scoped.main([".commands/kb/a.py"])
        kw = [c for c in calls if isinstance(c, dict)][0]
        env = kw["env"]
        for key in ("TMPDIR", "TEMP", "TMP"):
            assert env[key].endswith("pytest.main"), (key, env[key])
            assert "auto-qb-tests" in env[key].replace("\\", "/"), (key, env[key])
        assert not env["TMPDIR"].startswith("R:/"), "旧 R:/ 前缀不回退"

    def test_pytest_env_inherited_bootstrap_reuse(self, monkeypatch, tmp_path) -> None:
        """继承本仓 pytest.main lane(xdist worker / exec 重入)→ 幂等复用 env, 不抢锁也不释放。"""
        lane_dir = tmp_path / commands_scoped.lanes.BOOTSTRAP_MARK / commands_scoped.lanes.clone_dir_name(
            commands_scoped.lanes._repo_root()
        ) / commands_scoped.LANE
        lane_dir.mkdir(parents=True)
        monkeypatch.setenv("TMPDIR", str(lane_dir))
        monkeypatch.setattr(
            commands_scoped.lanes, "acquire", lambda *_a, **_kw: pytest.fail("幂等复用不得 acquire")
        )
        monkeypatch.setattr(
            commands_scoped.lanes, "release", lambda: pytest.fail("幂等复用不得 release")
        )
        env, owned = commands_scoped._pytest_env()
        assert owned is None
        assert env["TMPDIR"] == env["TEMP"] == env["TMP"] == str(lane_dir)
        assert env["COVERAGE_FILE"] == str(lane_dir / "cov")

    def test_run_split_releases_lock_on_subprocess_exception(self, monkeypatch) -> None:
        """_run_split 子进程异常路径: finally 必须释放本次 acquire 的 lane 锁。"""
        released: list[int] = []
        fake_lane = Path("R:/Temp/auto-qb-tests/auto-qb-wbai-c1-faketest/pytest.main")
        monkeypatch.delenv("TMPDIR", raising=False)
        monkeypatch.setattr(commands_scoped.lanes, "acquire", lambda _lane: fake_lane)
        monkeypatch.setattr(commands_scoped.lanes, "release", lambda: released.append(1))

        def boom(*_a, **_kw):
            raise RuntimeError("subprocess failed")

        monkeypatch.setattr(commands_scoped.subprocess, "run", boom)
        with pytest.raises(RuntimeError, match="subprocess failed"):
            commands_scoped._run_split([".commands/kb"], [])
        assert released == [1]


def test_pytest_main_lane_wired() -> None:
    """计划 26-12-29-0020 D11: test.commands / test.workscenarios / test.perf 均落 pytest.main。"""
    import tomllib

    cfg = tomllib.loads((commands_scoped.REPO_ROOT / ".commands" / "test" / "config.toml").read_text(encoding="utf-8"))
    for tid in ("test.workscenarios", "test.perf"):
        run = cfg["tasks"][tid]["run"][0]
        assert "scripts/_test_lanes.py exec --lane pytest.main --" in run, (tid, run)
    assert (commands_scoped.REPO_ROOT / "scripts" / "_test_lanes.py").is_file()
    assert commands_scoped.LANE == "pytest.main"
