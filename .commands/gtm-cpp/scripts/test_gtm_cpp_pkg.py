"""gtm-cpp 包配置守阵 -- 闸门 `test.commands` 要求改包必带自测(issue 26-11-01-0921, 方案 1)。

背景: test.commands 对改动包跑 `pytest .commands/<包>`, 包内没有任何 test_*.py 时收集为空 → 退出码 5 →
闸门 FAIL(fail-closed, 无豁免路径)。本文件核 config.toml 与包装脚本是否指向
tools/global-traffic-monitor-cpp/scripts 里的同源脚本, 并把每个包装脚本真导入一遍(不跑构建)。

## 测试计划
- test_pack_name: config.toml 可解析, [pack].name == "gtm-cpp" 且 tier 2 / confirmed
- test_tasks_have_required_keys: 四条任务齐全有序, 必备键(when/note/timeout + script)齐, 不 run/script 双写
- test_test_task_passes_the_test_flag: gtm-cpp.test 固定带 args ["--test"]
- test_scripts_exist_and_delegate_to_tool_scripts: script 存在, 导入的同源模块在工具目录里
- test_wrappers_import: 三个包装脚本真导入一遍, 都暴露 main()
- test_test_task_uses_gtm_unit_lane: gtm-cpp.test 经 _test_lanes.py exec --lane gtm.unit 拿锁/设临时根
- test_gtm_build_lane_reentry_and_build_bypass: --test 在 lane 内直调/外转发, 非 --test 构建不走 lane
"""

from __future__ import annotations

import importlib.util
import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

PKG = Path(__file__).resolve().parents[1]  # .commands/gtm-cpp/scripts/ -> .commands/gtm-cpp/
SCRIPTS = PKG / "scripts"
ROOT = PKG.parents[1]  # -> 仓库根
TOOL_SCRIPTS = ROOT / "tools" / "global-traffic-monitor-cpp" / "scripts"

EXPECTED_TASKS = ("gtm-cpp.build", "gtm-cpp.test", "gtm-cpp.package", "gtm-cpp.check")
WRAPPER_SCRIPTS = {
    "gtm-cpp.build": ("gtm_build.py", "build"),
    "gtm-cpp.test": ("gtm_build.py", "build"),
    "gtm-cpp.package": ("gtm_package.py", "package"),
    "gtm-cpp.check": ("gtm_check.py", "check_binaries"),
}


def _load_cfg() -> dict:
    return tomllib.loads((PKG / "config.toml").read_text(encoding="utf-8"))


class ConfigTomlTest(unittest.TestCase):
    def setUp(self):
        self.cfg = _load_cfg()

    def test_pack_name(self):
        pack = self.cfg["pack"]
        self.assertEqual(pack["name"], "gtm-cpp")
        self.assertEqual(pack["tier"], 2)
        self.assertIs(pack["confirmed"], True)

    def test_tasks_have_required_keys(self):
        tasks = self.cfg["tasks"]
        self.assertEqual(tuple(tasks), EXPECTED_TASKS, "gtm-cpp 任务面漂移")
        for tid, spec in tasks.items():
            for key in ("timeout", "when", "note", "script"):
                self.assertIn(key, spec, f"{tid} 缺 {key}")
            self.assertNotIn("run", spec, f"{tid} 不该同时有 run 与 script(引擎停手)")
            self.assertNotIn("silent_success", spec, f"{tid} 不是 pytest 类, 不该静默成功")

    def test_test_task_passes_the_test_flag(self):
        self.assertEqual(self.cfg["tasks"]["gtm-cpp.test"].get("args"), ["--test"])
        for tid in ("gtm-cpp.build", "gtm-cpp.package", "gtm-cpp.check"):
            self.assertNotIn("args", self.cfg["tasks"][tid], f"{tid} 不该带固定参数")


class ScriptRefTest(unittest.TestCase):
    def test_scripts_exist_and_delegate_to_tool_scripts(self):
        cfg = _load_cfg()
        for tid, spec in cfg["tasks"].items():
            name, module = WRAPPER_SCRIPTS[tid]
            self.assertEqual(spec["script"], name, f"{tid} 的 script 变了")
            wrapper = SCRIPTS / name
            self.assertTrue(wrapper.is_file(), f"{tid} 脚本不存在: {wrapper}")
            text = wrapper.read_text(encoding="utf-8")
            self.assertIn(f"import {module}", text, f"{tid} 未导入同源模块 {module}")
            self.assertIn('"global-traffic-monitor-cpp"', text, f"{tid} 未指向工具目录")
            self.assertIn(f"{module}.main(", text, f"{tid} 没有把参数透传给同源脚本")
            self.assertTrue((TOOL_SCRIPTS / f"{module}.py").is_file(), f"同源脚本不存在: {module}.py")

    def test_test_task_uses_gtm_unit_lane(self):
        text = (SCRIPTS / "gtm_build.py").read_text(encoding="utf-8")
        assert '"--test" in args' in text
        assert "scripts/_test_lanes.py" in text
        assert "exec --lane gtm.unit --" in text
        assert 'LANE = "gtm.unit"' in text

    def test_gtm_build_lane_reentry_and_build_bypass(self):
        """gtm_build.main 行为: --test 在 lane 内幂等直调、外面经 exec 转发; 非 --test 构建绝不进 lane。"""
        spec = importlib.util.spec_from_file_location("aqb_gtm_build_lane_wrap", SCRIPTS / "gtm_build.py")
        assert spec and spec.loader
        wrapper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wrapper)
        import sys
        sys.path.insert(0, str(ROOT / "scripts"))
        import _test_lanes as lanes

        # 非 --test: 无论 TMPDIR 为何都直调 build.main, 不进 lane
        with mock.patch.dict(os.environ, {"TMPDIR": "C:\\Windows\\Temp"}), \
             mock.patch.object(wrapper.build, "main", return_value=11) as direct, \
             mock.patch.object(wrapper.subprocess, "call", return_value=99) as call:
            self.assertEqual(wrapper.main(["--preset", "windows-msvc"]), 11)
            direct.assert_called_once_with(["--preset", "windows-msvc"])
            call.assert_not_called()

        # --test 在 lane 外: 经 _test_lanes.py exec --lane gtm.unit 转发
        with mock.patch.dict(os.environ, {"TMPDIR": "C:\\Windows\\Temp"}), \
             mock.patch.object(wrapper.build, "main", return_value=11) as direct, \
             mock.patch.object(wrapper.subprocess, "call", return_value=23) as call:
            self.assertEqual(wrapper.main(["--test"]), 23)
            direct.assert_not_called()
            fwd = call.call_args.args[0]
            self.assertIn("scripts/_test_lanes.py", fwd[1].replace("\\", "/"))
            self.assertEqual(fwd[2:6], ["exec", "--lane", wrapper.LANE, "--"])
            self.assertEqual(fwd[-1], "--test")

        # --test 已在目标 lane 内: 幂等直调, 不重复起 exec
        with tempfile.TemporaryDirectory(prefix="aqb_gtm_lane_") as td:
            lane_dir = Path(td) / "auto-qb-tests" / lanes.clone_dir_name(wrapper.ROOT) / wrapper.LANE
            lane_dir.mkdir(parents=True, exist_ok=True)
            with mock.patch.dict(os.environ, {"TMPDIR": str(lane_dir)}), \
                 mock.patch.object(wrapper.build, "main", return_value=13) as direct, \
                 mock.patch.object(wrapper.subprocess, "call", return_value=99) as call:
                self.assertEqual(wrapper.main(["--test"]), 13)
                direct.assert_called_once_with(["--test"])
                call.assert_not_called()

    def test_wrappers_import(self):
        for tid, (name, module) in WRAPPER_SCRIPTS.items():
            with self.subTest(task=tid):
                unique = f"aqb_gtm_cpp_wrapper_{tid.replace('-', '_').replace('.', '_')}"
                spec = importlib.util.spec_from_file_location(unique, SCRIPTS / name)
                assert spec and spec.loader
                wrapper = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(wrapper)
                self.assertTrue(callable(getattr(getattr(wrapper, module, None), "main", None)),
                                f"{tid}: 导入的 {module} 没有 main()")


if __name__ == "__main__":
    unittest.main()
