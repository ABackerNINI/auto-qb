"""cpp 包配置守阵 —— 闸门 `test.commands` 要求改包必带自测(issue 26-11-01-0921, 方案 1)。

背景: test.commands(计划 26-11-01-0434 方案 C)对改动包跑 `pytest .commands/<包>`,
包内没有任何 test_*.py 时 pytest 收集为空 → 退出码 5 → 闸门 FAIL(fail-closed, 无豁免路径)。
本文件只静态核 config.toml、包装脚本与同源 src-cpp/tools 落点, 不跑任何 doctor/cmake/vcpkg 动作。

## 测试计划
- test_pack_name: config.toml 可解析且 [pack].name == "cpp"
- test_tasks_have_required_keys: 七条任务必备键(timeout/when + script 二选一)且无 run/script 双写
- test_scripts_exist_and_delegate_to_cpp_tools: script 指向存在的 .py 且调用 src-cpp/tools 同源脚本
- test_common_loads_build_tools: _common.py 注入 build 工具目录且同源脚本存在
"""

from __future__ import annotations

import tomllib
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]  # .commands/cpp/scripts/ → .commands/cpp/
SCRIPTS = PKG / "scripts"
ROOT = PKG.parents[1]  # → 仓库根
CPP_TOOLS = ROOT / "src-cpp" / "tools"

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


if __name__ == "__main__":
    unittest.main()
