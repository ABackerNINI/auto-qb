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
"""

from __future__ import annotations

import importlib.util
import tomllib
import unittest
from pathlib import Path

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
            self.assertIn(".main(sys.argv[1:])", text, f"{tid} 没有把参数透传给同源脚本")
            self.assertTrue((TOOL_SCRIPTS / f"{module}.py").is_file(), f"同源脚本不存在: {module}.py")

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
