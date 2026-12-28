"""my-commit-flow 自持性守卫 (2d / D21 / §07 R-5)。

守什么: 自持包自带 config.toml 与 scripts/; 生产代码只把**本包** scripts 目录插进 sys.path,
不通过 sys.path/importlib 隐式加载其它单元或根 scripts/ 的模块 (允许的外部依赖由本包配置声明)。

## 测试计划
- test_package_manifest_self_contained       config.toml [pack].name 与目录同名, scripts/ 存在且非空
- test_no_external_sys_path_or_importlib     生产代码无外单元 sys.path 注入与 importlib 路径加载
- test_self_containment_red_green_synthetic  合成外单元 sys.path / importlib 样本判红, 本包真码与干净样本判绿
"""
from __future__ import annotations

import ast
import re
import tomllib
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve()
_PKG = _HERE.parents[1]
_SCRIPTS = _PKG / "scripts"
_UNIT = "my-commit-flow"


def _source_files(synthetic: dict[str, str] | None = None) -> dict[str, str]:
    files = {
        p.name: p.read_text(encoding="utf-8") for p in sorted(_SCRIPTS.glob("*.py"))
        if not p.name.startswith("test_") and p.name != "conftest.py"
    }
    if synthetic:
        files.update(synthetic)
    return files


def _violations(synthetic: dict[str, str] | None = None) -> list[str]:
    bad: list[str] = []
    other_unit = re.compile(r"\.(?:commands|agents/skills)/[A-Za-z0-9_-]+/(?:scripts|config)/")
    for name, text in sorted(_source_files(synthetic).items()):
        for lineno, raw in enumerate(text.splitlines(), 1):
            if raw.lstrip().startswith("#"):
                continue
            if ("sys.path.insert" in raw or "sys.path.append" in raw) and not any(
                tok in raw for tok in ("__file__", "_DIR", "scripts_dir")
            ):
                bad.append(f"{name}:{lineno}: sys.path 注入指向本包之外")
            if "spec_from_file_location" in raw and other_unit.search(raw):
                bad.append(f"{name}:{lineno}: importlib 加载其它单元模块")
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            bad.append(f"{name}: 语法错误 {exc}")
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in ("insert", "append") and isinstance(node.func.value, ast.Attribute):
                    if node.func.value.attr == "path" and isinstance(node.func.value.value, ast.Name):
                        if node.func.value.value.id == "sys" and node.args:
                            arg = ast.unparse(node.args[-1])
                            if not any(tok in arg for tok in ("__file__", "_DIR", "scripts_dir")):
                                bad.append(f"{name}:{getattr(node, 'lineno', 0)}: sys.path 注入外目录 {arg}")
    return bad


class SelfContainedGuardTest(unittest.TestCase):
    def test_package_manifest_self_contained(self):
        cfg = _PKG / "config.toml"
        self.assertTrue(cfg.is_file(), f"缺 {cfg}")
        data = tomllib.loads(cfg.read_text(encoding="utf-8"))
        self.assertEqual(data["pack"]["name"], _UNIT)
        self.assertTrue((_SCRIPTS / "sync.py").is_file())
        self.assertTrue((_SCRIPTS / "commit.py").is_file())

    def test_no_external_sys_path_or_importlib(self):
        bad = _violations()
        self.assertEqual(bad, [], "\n".join(bad))

    def test_self_containment_red_green_synthetic(self):
        samples = {
            "bad_sys_path": "import sys\nsys.path.insert(0, 'C:/repo/scripts')\n",
            "bad_importlib": (
                "import importlib.util\n"
                "importlib.util.spec_from_file_location('x', 'C:/repo/.agents/skills/memory-bank/scripts/_common.py')\n"
            ),
        }
        for label, snippet in samples.items():
            bad = _violations({"synth_self.py": snippet})
            self.assertTrue(any("synth_self.py" in item for item in bad), f"合成 {label} 应判红")
        self.assertEqual(_violations({"synth_self.py": "X = 1\n"}), [])
