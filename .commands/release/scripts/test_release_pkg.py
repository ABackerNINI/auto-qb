"""release 包配置守阵 —— 闸门 `test.pkg.scoped` 要求改包必带自测(env 先例, 26-11-01-0921)。

test.pkg.scoped 对改动包跑 `pytest .commands/<包>`, 包内零 test_*.py 时收集为空 →
退出码 5 → 闸门 FAIL(fail-closed)。本文件是 release 包的最小守阵: 不跑任何任务动作
(不 bump / 不 merge / 不建页), 只静态核 config.toml 结构、task 引用的脚本存在、
项目事实参数(远端/分支/仓库名)、以及两条拍板口径的机械面版本(build 必须 --wheel,
bump-my-version 配置 commit/tag=false)。

## 测试计划
- ConfigTomlTest     config.toml 可解析 + [pack].name == "release" + 任务必备键 + <args> 占位纪律(when+note 双扫)
- TaskSetTest        唯一族任务 release.step(family=true) + doc 指针存在 + 步骤表七步齐全 + prefix/timeout 逐字钉死旧七条 + 族 timeout=1800 且覆盖最长步 + steps.md 七节 when/note 与步骤表逐字同源
- DispatcherTest     release_step 入口直驱(子进程/repo_root 全桩): 无子命令 rc=2 / 未知步骤 rc=2 列可用步骤 / --list-steps 只读七步 / 正常子命令 argv 原样透传(含 <args> 空格); run_step 的 argv/cwd/timeout 构造 + 超时整树杀(taskkill /F /T /PID) + 启动失败 + 非零 rc 透传
- ScriptRefsTest     步骤表每条 prefix 引用的 skill 脚本文件真实存在
- FlagConsistencyTest 步骤表 prefix 手写旗标 ⊆ 对应脚本 argparse 的 add_argument 集合(改旗标即红)
- BuildTaskTest      步骤表 build 步用 `uv build --wheel`(源根构建)而非全量 uv build(sdist 两段式丢 git 上下文)
- BumpWiringTest     pyproject [tool.bumpversion] commit/tag 均 false + [tool.hatch.build.hooks.custom] 接线在位
- TagMessageTest     tag_release.tag_message 附注取值 (批9b 外置): --message 恒胜 / prefix 拼接 /
                     空前缀回落通用 release <tag> 且置 fallback 旗 (调用方必打 WARN)
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import re
import shlex
import subprocess
import tomllib
import unittest
from pathlib import Path
from unittest import mock

PKG = Path(__file__).resolve().parents[1]  # .commands/release/scripts/ → .commands/release/
ROOT = PKG.parents[1]  # → 仓库根


def _load_script(rel: str):
    """进程内按路径加载包内脚本 (TagMessageTest / 步骤表用; 不走包导入, 免引擎耦合)。"""
    spec = importlib.util.spec_from_file_location(rel.replace("/", "_")[:-3], ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tag_release = _load_script(".agents/skills/release/scripts/tag_release.py")
step_mod = _load_script(".commands/release/scripts/release_step.py")
STEP_NAMES = step_mod.STEP_NAMES

#: 旧七条 release.* 任务的 run 原文(去掉引擎在 <args> 处追加的部分)。步骤表 prefix
#: 必须逐字等于它们 —— 这是计划硬要求: 改 prefix 等价于改旧命令契约, 当轮即红。
OLD_PREFIXES = {
    "suggest":
        "uv run python .agents/skills/release/scripts/suggest_bump.py --repo .",
    "bump":
        "uv run python .agents/skills/release/scripts/apply_bump.py --repo . --kind",
    "build":
        "uv build --wheel",
    "merge":
        "uv run python .agents/skills/release/scripts/ff_merge.py --repo . --to-branch master --remote",
    "ci-gate":
        "uv run python .agents/skills/release/scripts/ci_gate.py --gh-repo ABackerNINI/auto-qb",
    "tag":
        "uv run python .agents/skills/release/scripts/tag_release.py --repo . --remotes gitee,github --tag-note-prefix auto-qb",
    "page":
        "uv run python .agents/skills/release/scripts/release_page.py --gitee-repo ABacker/auto-qb --github-repo ABackerNINI/auto-qb",
}
#: 旧七条任务块各自的 timeout(秒), 逐字钉死。
OLD_TIMEOUTS = {
    "suggest": 120,
    "bump": 300,
    "build": 300,
    "merge": 300,
    "ci-gate": 1800,
    "tag": 600,
    "page": 300,
}


def _steps() -> dict:
    return step_mod.STEPS


def _load_cfg() -> dict:
    return tomllib.loads((PKG / "config.toml").read_text(encoding="utf-8"))


def _pyproject() -> dict:
    with (ROOT / "pyproject.toml").open("rb") as fh:
        return tomllib.load(fh)


def _argparse_flags(script_rel: str) -> set[str]:
    """扫被引脚本源码的 add_argument("--x") 旗标集(静态正则, 不 import 不执行)。"""
    src = (ROOT / script_rel).read_text(encoding="utf-8")
    return set(re.findall(r'add_argument\(\s*"(--[\w\-]+)"', src))


@contextlib.contextmanager
def _captured():
    """收分派脚本的 stdout/stderr(不碰真子进程)。"""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        yield out, err


class _FakePopen:
    """只实现 run_step 用到的 pid / wait / returncode; wait 结果可编排成异常。"""
    def __init__(self, argv, *, cwd=None, wait_results=(0, )):
        self.argv = list(argv)
        self.cwd = cwd
        self.pid = 424242
        self.wait_calls: list[float | None] = []
        self.returncode = 0
        self._results = list(wait_results)
        self._i = 0

    def wait(self, timeout=None):
        self.wait_calls.append(timeout)
        result = self._results[min(self._i, len(self._results) - 1)]
        self._i += 1
        if isinstance(result, BaseException):
            raise result
        self.returncode = result
        return result


def _steps_doc_sections() -> dict[str, dict[str, str]]:
    """解析 steps.md 的七个 `## <步骤>` 小节, 取「何时用 / 注意」原文。"""
    text = (PKG / "references/steps.md").read_text(encoding="utf-8")
    sections: dict[str, dict[str, str]] = {}
    current: str | None = None
    for line in text.splitlines():
        heading = re.match(r"^##\s+(\S+)\s*$", line)
        if heading:
            current = heading.group(1)
            sections[current] = {}
            continue
        if current is None:
            continue
        field = re.match(r"^-\s*(何时用|注意)：(.*)$", line)
        if field:
            sections[current][field.group(1)] = field.group(2)
    return sections


class ConfigTomlTest(unittest.TestCase):
    def setUp(self):
        self.cfg = _load_cfg()

    def test_pack_name(self):
        self.assertEqual(self.cfg["pack"]["name"], "release")

    def test_tasks_have_required_keys(self):
        tasks = self.cfg["tasks"]
        self.assertTrue(tasks, "tasks 段为空")
        for tid, spec in tasks.items():
            for key in ("run", "timeout", "when"):
                self.assertIn(key, spec, f"{tid} 缺 {key}")
            self.assertIsInstance(spec["run"], list, f"{tid}.run 应是命令列表")
            for cmd in spec["run"]:
                self.assertIsInstance(cmd, str, f"{tid}.run 元素应是命令串(引擎语义: 元素=整条 shell 命令)")

    def test_args_taking_tasks_have_placeholder(self):
        # when+note 任一声明的"追加参数"的 task 必须带 <args> 占位符(R2-F1-8: 只扫 note 会漏 when 侧)。
        for tid, spec in self.cfg["tasks"].items():
            declared = spec.get("note", "") + spec.get("when", "")
            needs_args = ("agent 追加" in declared) or ("<args>" in declared)
            has_placeholder = any("<args>" in cmd for cmd in spec["run"])
            if needs_args:
                self.assertTrue(has_placeholder, f"{tid} when/note 声明追加参数但 run 缺 <args> 占位符")


class TaskSetTest(unittest.TestCase):
    def test_single_family_task(self):
        # 七条并列任务收成一条族命令: 删/改名/多塞并列任务都要红。
        self.assertEqual(set(_load_cfg()["tasks"]), {"release.step"})
        self.assertIs(
            _load_cfg()["tasks"]["release.step"].get("family"), True, "release.step 必须 family=true(子命令写在 -- 之后第一位)"
        )

    def test_doc_pointer_exists(self):
        spec = _load_cfg()["tasks"]["release.step"]
        self.assertEqual(spec.get("doc"), "references/steps.md")
        self.assertTrue((PKG / spec["doc"]).is_file(), "doc 指针指向的 steps.md 不存在")

    def test_steps_doc_when_note_match_step_table_verbatim(self):
        # 深读指针不只是"文件在": steps.md 七节的「何时用/注意」必须与 STEPS 的 when/note 同源。
        # markdown 的代码跨度反引号是排版符号, 两侧一并剥掉后逐字比对; 另钉住两处反引号本身不漂。
        doc = _steps_doc_sections()
        self.assertEqual(set(doc), set(STEP_NAMES), "steps.md 的 ## 小节必须与步骤表七步一一对应")
        for name in STEP_NAMES:
            self.assertEqual(set(doc[name]), {"何时用", "注意"}, f"{name} 小节缺「何时用/注意」")
            self.assertEqual(
                doc[name]["何时用"].replace("`", ""),
                _steps()[name]["when"].replace("`", ""), f"{name} 的「何时用」与步骤表 when 不同源"
            )
            self.assertEqual(
                doc[name]["注意"].replace("`", ""),
                _steps()[name]["note"].replace("`", ""), f"{name} 的「注意」与步骤表 note 不同源"
            )
        self.assertIn("`<args>`", doc["suggest"]["注意"], "suggest note 的 <args> 代码跨度标记不能漂")
        self.assertIn("`uv build`", doc["build"]["注意"], "build note 的 uv build 代码跨度标记不能漂")

    def test_family_timeout_covers_longest_step(self):
        timeout = _load_cfg()["tasks"]["release.step"]["timeout"]
        self.assertEqual(timeout, 1800, "族命令整体 timeout 必须钉 1800")
        self.assertGreaterEqual(timeout, max(OLD_TIMEOUTS.values()), "族 timeout 必须覆盖最长步 ci-gate(1800), 否则整族先于最长步被杀")

    def test_step_table_has_seven_steps(self):
        self.assertEqual(set(_steps()), set(OLD_PREFIXES), "步骤表必须恰好含旧七步")

    def test_step_prefixes_match_old_commands_verbatim(self):
        # 步骤表由本测试钉住: prefix / timeout 与旧七条 release.* 逐字一致是计划硬要求。
        for name, prefix in OLD_PREFIXES.items():
            self.assertEqual(_steps()[name]["prefix"], prefix, f"{name} prefix 与旧命令不逐字一致")
        for name, timeout in OLD_TIMEOUTS.items():
            self.assertEqual(_steps()[name]["timeout"], timeout, f"{name} timeout 与旧任务块不一致")

    def test_project_facts_pinned(self):
        # 项目事实值改动即红: 发布分支/主线远端/双 gh-repo/tag 双远端(现落在步骤表 prefix 上)。
        p = _steps()
        self.assertTrue(p["merge"]["prefix"].endswith("--remote"), "merge 远端必须是末位二跑位")
        self.assertIn("--to-branch master", p["merge"]["prefix"])
        self.assertIn("--gh-repo ABackerNINI/auto-qb", p["ci-gate"]["prefix"])
        self.assertIn("--remotes gitee,github", p["tag"]["prefix"])
        self.assertIn(
            "--tag-note-prefix auto-qb", p["tag"]["prefix"],
            "tag 附注前缀是项目事实 (批9b 外置到 config.toml run 行, 现迁步骤表 prefix), 缺了脚本回落通用附注"
        )
        self.assertIn("--gitee-repo ABacker/auto-qb", p["page"]["prefix"])
        self.assertIn("--github-repo ABackerNINI/auto-qb", p["page"]["prefix"])


class DispatcherTest(unittest.TestCase):
    """直驱 release_step.main / run_step 的入口; 子进程与 repo_root 全桩, 零发版副作用。"""
    def _main(self, argv: list[str]):
        with _captured() as (out, err):
            rc = step_mod.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def _run(self, step: str, args: list[str]):
        with _captured() as (out, err):
            rc = step_mod.run_step(step, args)
        return rc, out.getvalue(), err.getvalue()

    def test_no_subcommand_rejected(self):
        rc, out, err = self._main([])
        self.assertNotEqual(rc, 0, "无子命令必须拒收")
        self.assertEqual(rc, 2)
        self.assertIn("缺子命令", err)
        for name in STEP_NAMES:
            self.assertIn(name, err, "缺子命令的报错必须列出可用步骤")

    def test_unknown_step_rejected_with_available_steps(self):
        rc, out, err = self._main(["no-such-step", "--json"])
        self.assertEqual(rc, 2)
        self.assertIn("no-such-step", err)
        self.assertIn("可用步骤", err)
        for name in STEP_NAMES:
            self.assertIn(name, err)

    def test_list_steps_is_read_only(self):
        with mock.patch.object(step_mod.subprocess, "Popen") as popen, \
             mock.patch.object(step_mod, "run_step") as run:
            rc, out, err = self._main(["--list-steps"])
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        lines = [line for line in out.splitlines() if re.match(r"^\S+ \| timeout=\d+ \| ", line)]
        self.assertEqual(len(lines), len(STEP_NAMES), "--list-steps 必须只列七步")
        for name in STEP_NAMES:
            self.assertIn(name, out)
        popen.assert_not_called()
        run.assert_not_called()

    def test_normal_subcommand_passes_args_verbatim(self):
        proc = _FakePopen([])
        extra = ["--wheel-target", "a b", "--flag=x", "<args>"]
        with mock.patch.object(step_mod.subprocess, "Popen", return_value=proc) as popen, \
             mock.patch.object(step_mod, "repo_root", return_value=ROOT):
            rc, out, err = self._main(["build", *extra])
        self.assertEqual(rc, 0)
        expected = shlex.split(_steps()["build"]["prefix"]) + extra
        popen.assert_called_once_with(expected, cwd=ROOT)
        self.assertEqual(proc.wait_calls, [_steps()["build"]["timeout"]])
        self.assertIn("build", out)
        self.assertEqual(err, "")

    def test_run_step_constructs_argv_cwd_timeout(self):
        proc = _FakePopen([])
        root = ROOT / "fake-root"
        with mock.patch.object(step_mod.subprocess, "Popen", return_value=proc) as popen, \
             mock.patch.object(step_mod, "repo_root", return_value=root):
            rc, out, err = self._run("suggest", ["--json"])
        self.assertEqual(rc, 0)
        popen.assert_called_once_with(shlex.split(_steps()["suggest"]["prefix"]) + ["--json"], cwd=root)
        self.assertEqual(proc.wait_calls, [_steps()["suggest"]["timeout"]])

    def test_run_step_timeout_kills_whole_tree(self):
        timeout = _steps()["ci-gate"]["timeout"]
        proc = _FakePopen([], wait_results=(subprocess.TimeoutExpired("uv", timeout), 9))
        with mock.patch.object(step_mod.subprocess, "Popen", return_value=proc), \
             mock.patch.object(step_mod.subprocess, "run") as kill_run, \
             mock.patch.object(step_mod, "repo_root", return_value=ROOT):
            rc, out, err = self._run("ci-gate", [])
        self.assertEqual(rc, 1)
        self.assertIn(f"超时({timeout}s)", out)
        kill_run.assert_called_once_with(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=15
        )
        self.assertEqual(proc.wait_calls, [timeout, 5], "整树杀后必须再 wait 收尸")

    def test_run_step_start_failure_returns_one(self):
        with mock.patch.object(step_mod.subprocess, "Popen", side_effect=OSError("no uv")), \
             mock.patch.object(step_mod, "repo_root", return_value=ROOT):
            rc, out, err = self._run("build", [])
        self.assertEqual(rc, 1)
        self.assertIn("无法启动", out)
        self.assertIn("no uv", out)

    def test_run_step_nonzero_rc_passthrough(self):
        proc = _FakePopen([], wait_results=(7, ))
        with mock.patch.object(step_mod.subprocess, "Popen", return_value=proc), \
             mock.patch.object(step_mod, "repo_root", return_value=ROOT):
            rc, out, err = self._run("tag", ["--tag", "v1.2.3"])
        self.assertEqual(rc, 7)
        self.assertIn("rc=7", out)


class ScriptRefsTest(unittest.TestCase):
    def test_referenced_scripts_exist(self):
        self.assertTrue((ROOT / ".commands/release/scripts/release_step.py").is_file(), "分派脚本缺失")
        for name, spec in _steps().items():
            cmd = spec["prefix"]
            for m in re.finditer(r"\.agents/skills/[\w\-/]+\.py", cmd):
                path = ROOT / m.group(0)
                self.assertTrue(path.is_file(), f"{name} 引用的脚本不存在: {m.group(0)}")


class FlagConsistencyTest(unittest.TestCase):
    def test_config_flags_subset_of_argparse(self):
        # 步骤表 prefix 手写旗标必须落在脚本 argparse 集合内(R2-F3-5): 旗标改名/拼错当轮红, 不等发版当场炸。
        for name, spec in _steps().items():
            cmd = spec["prefix"]
            m = re.search(r"\.agents/skills/release/scripts/([\w\-]+\.py)", cmd)
            if not m:
                continue
            flags = _argparse_flags(f".agents/skills/release/scripts/{m.group(1)}")
            for flag in re.findall(r"(--[\w\-]+)", cmd):
                self.assertIn(flag, flags, f"{name} 的旗标 {flag} 不在 {m.group(1)} 的 argparse 集合内")


class BuildTaskTest(unittest.TestCase):
    def test_build_uses_wheel_only(self):
        joined = _steps()["build"]["prefix"]
        self.assertIn("--wheel", joined, "build 步必须带 --wheel(源根构建保住 git 上下文)")
        self.assertNotRegex(joined, r"uv build(?! --wheel)", "build 步禁用全量 uv build(sdist 两段式丢 BUILD_ID)")


class BumpWiringTest(unittest.TestCase):
    def test_bumpversion_gates_off(self):
        bump = _pyproject()["tool"]["bumpversion"]
        self.assertIs(bump["commit"], False, "自动 commit 会绕开 ship.commit 闸门")
        self.assertIs(bump["tag"], False, "自动 tag 会绕开 release.step -- tag 的 ls-remote 核验")

    def test_custom_build_hook_wired(self):
        # BUILD_ID 侧车接线被移除时构建静默丢溯源 —— 钉死钩子段存在(R2-F3-4)。
        hatch = _pyproject()["tool"]["hatch"]
        self.assertIn("custom", hatch.get("build", {}).get("hooks", {}), "[tool.hatch.build.hooks.custom] 缺失")


class TagMessageTest(unittest.TestCase):
    """tag_release.tag_message 附注取值 (计划 26-11-17-0010 S11 批9b 外置): 项目词前缀从脚本
    常量外置到 config.toml run 行 (--tag-note-prefix); 取值纯函数钉死三分支。"""
    def test_explicit_message_wins(self):
        self.assertEqual(tag_release.tag_message("custom note", "any-prefix", "v1.2.3"), ("custom note", False))
        self.assertEqual(tag_release.tag_message("custom note", "", "v1.2.3"), ("custom note", False))

    def test_prefix_joins_tag(self):
        self.assertEqual(tag_release.tag_message(None, "myproj", "v1.2.3"), ("myproj v1.2.3", False))

    def test_empty_prefix_falls_back_generic(self):
        msg, fallback = tag_release.tag_message(None, "", "v1.2.3")
        self.assertEqual((msg, fallback), ("release v1.2.3", True), "空前缀回落通用附注且置 fallback 旗 (调用方必打 WARN)")
        self.assertNotIn("auto-qb", msg, "通用回落零项目词 —— 项目词属于配置不属于代码")


if __name__ == "__main__":
    unittest.main()
