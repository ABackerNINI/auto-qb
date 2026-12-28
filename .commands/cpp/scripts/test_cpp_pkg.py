"""cpp 包配置守阵 —— 闸门 `test.commands` 要求改包必带自测(issue 26-11-01-0921, 方案 1)。

背景: test.commands(计划 26-11-01-0434 方案 C)对改动包跑 `pytest .commands/<包>`,
包内没有任何 test_*.py 时 pytest 收集为空 → 退出码 5 → 闸门 FAIL(fail-closed, 无豁免路径)。
本文件静态核 config.toml、包装脚本与同源 src-cpp/tools 落点; 透传用例对 doctor/subprocess 打桩, 不跑任何真实 doctor/cmake/vcpkg 动作。

## 测试计划
- test_pack_name: config.toml 可解析且 [pack].name == "cpp"
- test_tasks_have_required_keys: 七条任务必备键(timeout/when + script 二选一)且无 run/script 双写
- test_scripts_exist_and_delegate_to_cpp_tools: script 指向存在的 .py 且调用 src-cpp/tools 同源脚本
- test_common_loads_build_tools: _common.py 注入 build 工具目录且同源脚本存在
- test_passthrough_options_without_leading_separator: 引擎吃掉前导 `--` 后首个透传参数即为选项也能拆分并原样转发
- test_own_options_before_passthrough: 自有选项(含 = 形态)在分隔符前正常解析, 透传部分不丢
- test_own_options_and_passthrough_without_separator: 自有选项后紧跟外来选项时后者及其后续全部进透传
- test_passthrough_scripts_use_shared_splitter: 有透传需求的五个 cpp 脚本都走 shared splitter
- test_abbreviated_own_option: argparse allow_abbrev 无歧义缩写仍按自有选项解析
- test_value_option_does_not_swallow_separator: 带值自有选项不吞 `--` 或外来选项, 缺值由 argparse 报错
- test_extra_separators_beyond_engine_limit_preserved: 引擎最多吃两层 `--`, 再多的分隔符原样透传
- test_cmake_arg_and_passthrough_mix: configure 的 --cmake-arg 与透传参数可混用
- test_real_main_forward_leading_options: build/test/accept 的 main() 通过 mock 验证前导选项真到下游命令
- test_cpp_test_uses_cpp_unit_lane: cpp.test 经 _test_lanes.py exec --lane cpp.unit 拿锁/设临时根并透传参数
- test_cpp_test_reentry_direct_call_and_exec_forward: cpp_test.main 目标 lane 内幂等直调、外面经 exec 转发
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

PKG = Path(__file__).resolve().parents[1]  # .commands/cpp/scripts/ → .commands/cpp/
SCRIPTS = PKG / "scripts"
ROOT = PKG.parents[1]  # → 仓库根
CPP_TOOLS = ROOT / "src-cpp" / "tools"
sys.path.insert(0, str(CPP_TOOLS / "build"))
import cli  # noqa: E402

EXPECTED_TASKS = (
    "cpp.doctor", "cpp.configure", "cpp.build", "cpp.test",
    "cpp.verify", "cpp.package", "cpp.accept",
)

DIRECT_MODULES = {
    "cpp.doctor": "doctor",
    "cpp.configure": "configure",
    "cpp.build": "build",
    "cpp.test": "test",
    "cpp.verify": "verify",
}


def _load_cfg() -> dict:
    return tomllib.loads((PKG / "config.toml").read_text(encoding="utf-8"))


class ConfigTomlTest(unittest.TestCase):
    def setUp(self):
        self.cfg = _load_cfg()

    def test_pack_name(self):
        self.assertEqual(self.cfg["pack"]["name"], "cpp")

    def test_tasks_have_required_keys(self):
        tasks = self.cfg["tasks"]
        self.assertEqual(tuple(tasks), EXPECTED_TASKS, "cpp 任务面漂移")
        for tid, spec in tasks.items():
            for key in ("timeout", "when"):
                self.assertIn(key, spec, f"{tid} 缺 {key}")
            has_run = "run" in spec
            has_script = "script" in spec
            self.assertTrue(has_run or has_script, f"{tid} 既无 run 也无 script")
            self.assertFalse(has_run and has_script, f"{tid} 同时有 run 与 script(引擎停手)")
            if has_run:
                self.assertIsInstance(spec["run"], list, f"{tid}.run 应是命令列表")
                self.assertTrue(spec["run"], f"{tid}.run 为空")


class ScriptRefTest(unittest.TestCase):
    def test_scripts_exist_and_delegate_to_cpp_tools(self):
        cfg = _load_cfg()
        total = 0
        for tid, spec in cfg["tasks"].items():
            name = spec.get("script")
            if not name:
                continue
            total += 1
            script = SCRIPTS / name
            self.assertTrue(script.is_file(), f"{tid} 脚本不存在: {script}")
            text = script.read_text(encoding="utf-8")
            if tid in DIRECT_MODULES:
                self.assertIn(f"import {DIRECT_MODULES[tid]}", text,
                              f"{tid} 未调用 src-cpp/tools/build 同源模块")
            else:
                self.assertIn("from _common import", text, f"{tid} 未复用 _common.py 环境注入")
            self.assertIn("src-cpp", text.replace("\\", "/"), f"{tid} 未指向 src-cpp 同源实现")
        self.assertEqual(total, len(EXPECTED_TASKS), "script 型任务抽取数量不符, 守阵可能空转")

    def test_cpp_test_uses_cpp_unit_lane(self):
        text = (SCRIPTS / "cpp_test.py").read_text(encoding="utf-8")
        assert 'LANE = "cpp.unit"' in text
        assert "scripts/_test_lanes.py" in text
        assert "exec --lane cpp.unit --" in text
        assert "test.main(args)" in text
        assert "*args" in text

    def test_cpp_test_reentry_direct_call_and_exec_forward(self):
        """cpp_test.main 行为: 目标 lane 内幂等直调下游 main + 透传 argv, 外面经 _test_lanes.py exec 转发。"""
        spec = importlib.util.spec_from_file_location("aqb_cpp_test_lane_wrap", SCRIPTS / "cpp_test.py")
        assert spec and spec.loader
        wrapper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wrapper)
        sys.path.insert(0, str(ROOT / "scripts"))
        import _test_lanes as lanes
        argv = ["-R", "invariants"]
        with tempfile.TemporaryDirectory(prefix="aqb_cpp_lane_") as td:
            lane_dir = Path(td) / "auto-qb-tests" / lanes.clone_dir_name(wrapper.ROOT) / wrapper.LANE
            lane_dir.mkdir(parents=True, exist_ok=True)
            with mock.patch.dict(os.environ, {"TMPDIR": str(lane_dir)}), \
                 mock.patch.object(wrapper.test, "main", return_value=17) as direct, \
                 mock.patch.object(wrapper.subprocess, "call", return_value=23) as call:
                self.assertEqual(wrapper.main(argv), 17)
                direct.assert_called_once_with(argv)
                call.assert_not_called()
        with mock.patch.dict(os.environ, {"TMPDIR": "C:\\Windows\\Temp"}), \
             mock.patch.object(wrapper.test, "main", return_value=17) as direct, \
             mock.patch.object(wrapper.subprocess, "call", return_value=23) as call:
            self.assertEqual(wrapper.main(argv), 23)
            direct.assert_not_called()
            fwd = call.call_args.args[0]
            self.assertIn("scripts/_test_lanes.py", fwd[1].replace("\\", "/"))
            self.assertEqual(fwd[2:6], ["exec", "--lane", wrapper.LANE, "--"])
            self.assertEqual(fwd[-2:], argv)

    def test_common_loads_build_tools(self):
        text = (SCRIPTS / "_common.py").read_text(encoding="utf-8")
        self.assertIn('"tools"', text)
        self.assertIn('"build"', text)
        self.assertIn("import doctor", text)
        self.assertIn("import configure", text)
        self.assertTrue((CPP_TOOLS / "build" / "doctor.py").is_file())
        self.assertTrue((CPP_TOOLS / "build" / "configure.py").is_file())
        self.assertTrue((CPP_TOOLS / "package.py").is_file())
        self.assertTrue((CPP_TOOLS / "acceptance" / "run.py").is_file())


class PassthroughTest(unittest.TestCase):
    def setUp(self):
        parser = argparse.ArgumentParser()
        parser.add_argument("--preset", default="windows-msvc")
        parser.add_argument("--parallel", type=int, default=2)
        parser.add_argument("--offline", action="store_true")
        self.parser = parser

    def test_passthrough_options_without_leading_separator(self):
        cases = (
            (["--target", "auto_qb_webui"], ["--target", "auto_qb_webui"]),
            (["--", "--target", "auto_qb_webui"], ["--target", "auto_qb_webui"]),
            (["-R", "invariants"], ["-R", "invariants"]),
            (["--", "-R", "invariants"], ["-R", "invariants"]),
            (["--", "--", "--target", "auto_qb_webui"], ["--target", "auto_qb_webui"]),
            (["--seeds", "10"], ["--seeds", "10"]),
        )
        for argv, expected in cases:
            with self.subTest(argv=argv):
                args, extra = cli.parse_with_passthrough(self.parser, argv)
                self.assertEqual(extra, expected)
                self.assertEqual(args.preset, "windows-msvc")
                self.assertEqual(args.parallel, 2)

    def test_own_options_before_passthrough(self):
        args, extra = cli.parse_with_passthrough(
            self.parser,
            ["--preset=linux-release", "--parallel", "4", "--offline", "--", "--target", "foo"],
        )
        self.assertEqual(args.preset, "linux-release")
        self.assertEqual(args.parallel, 4)
        self.assertTrue(args.offline)
        self.assertEqual(extra, ["--target", "foo"])

    def test_own_options_and_passthrough_without_separator(self):
        args, extra = cli.parse_with_passthrough(
            self.parser,
            ["--parallel", "8", "-R", "invariants", "--parallel", "9"],
        )
        self.assertEqual(args.parallel, 8)
        self.assertEqual(extra, ["-R", "invariants", "--parallel", "9"])

    def test_passthrough_scripts_use_shared_splitter(self):
        for name in ("build.py", "test.py", "configure.py"):
            text = (CPP_TOOLS / "build" / name).read_text(encoding="utf-8")
            self.assertIn("cli.parse_with_passthrough", text, f"{name} 未走共用透传拆分")
        for name in ("cpp_accept.py", "cpp_package.py"):
            text = (SCRIPTS / name).read_text(encoding="utf-8")
            self.assertIn("args, extra = parse_with_passthrough", text, f"{name} 未走共用透传拆分")

    def test_abbreviated_own_option(self):
        args, extra = cli.parse_with_passthrough(self.parser, ["--par", "4", "--target", "foo"])
        self.assertEqual(args.parallel, 4)
        self.assertEqual(extra, ["--target", "foo"])

    def test_value_option_does_not_swallow_separator(self):
        for argv in (["--preset", "--", "--target", "foo"], ["--preset", "-R", "invariants"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                cli.parse_with_passthrough(self.parser, argv)

    def test_extra_separators_beyond_engine_limit_preserved(self):
        _, extra = cli.parse_with_passthrough(self.parser, ["--", "--", "--", "--", "--target", "foo"])
        self.assertEqual(extra, ["--", "--target", "foo"])

    def test_cmake_arg_and_passthrough_mix(self):
        parser = argparse.ArgumentParser()
        parser.add_argument("--preset", default="windows-msvc")
        parser.add_argument("--cmake-arg", action="append", default=[])
        args, extra = cli.parse_with_passthrough(parser, ["--cmake-arg=-DFOO=1", "--", "-DBAR=2"])
        self.assertEqual(args.cmake_arg, ["-DFOO=1"])
        self.assertEqual(extra, ["-DBAR=2"])

    def test_real_main_forward_leading_options(self):
        import build
        import cpp_accept
        import test as cpp_test

        env = {"cmake": "cmake", "ninja": "ninja", "installed_bin": "bin", "os": "linux"}
        with tempfile.TemporaryDirectory() as tmp:
            env_dir = Path(tmp) / "build" / "windows-msvc"
            env_dir.mkdir(parents=True)
            (env_dir / "env.json").write_text(json.dumps(env), encoding="utf-8")
            with (
                mock.patch.object(build, "CPP_DIR", Path(tmp)),
                mock.patch.object(build.doctor, "main", return_value=0),
                mock.patch.object(build.doctor, "default_preset", return_value="windows-msvc"),
                mock.patch.object(build.configure, "injected_env", return_value={"PATH": ""}),
                mock.patch.object(cpp_test, "CPP_DIR", Path(tmp)),
                mock.patch.object(cpp_test.doctor, "main", return_value=0),
                mock.patch.object(cpp_test.doctor, "default_preset", return_value="windows-msvc"),
                mock.patch.object(cpp_test.configure, "injected_env", return_value={"PATH": ""}),
                mock.patch("subprocess.run") as run_proc,
            ):
                run_proc.return_value.returncode = 0
                self.assertEqual(build.main(["--target", "auto_qb_webui"]), 0)
                self.assertEqual(run_proc.call_args.args[0][-2:], ["--target", "auto_qb_webui"])
                self.assertEqual(cpp_test.main(["-R", "invariants"]), 0)
                self.assertEqual(run_proc.call_args.args[0][-2:], ["-R", "invariants"])
            with (
                mock.patch.object(cpp_accept, "ensure_env", return_value=env),
                mock.patch.object(cpp_accept, "child_env", return_value={}),
                mock.patch.object(cpp_accept, "run", return_value=0) as run_accept,
            ):
                self.assertEqual(cpp_accept.main(["--seeds", "10"]), 0)
                self.assertEqual(run_accept.call_args.args[0][-2:], ["--seeds", "10"])


if __name__ == "__main__":
    unittest.main()
