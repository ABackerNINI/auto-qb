"""my-commit-flow 纯净度守卫 (2d, 计划 26-12-28-0236 §04)。

守什么: 本单元生产代码不得含项目词、不得引用其它单元的代码路径与 task id、第三方 import
不得超出本单元 config/purity.toml 的声明。项目词清单与通用单元清单**单点在 commands 引擎
config/project.toml [purity]**, 本守卫只读它 + 本单元声明, 不复制词表 (D9 / R-5)。

## 测试计划
- test_production_code_is_pure         真码扫描零违规: 项目词 / 外单元路径 / 外单元 task id / 越界第三方 import
- test_purity_guard_red_green_synthetic 合成含项目词 / 外单元路径 / 外单元 task id / 未声明第三方 import 样本逐类判红, 干净样本判绿
"""
from __future__ import annotations

import ast
import re
import sys
import tomllib
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve()
_UNIT = "my-commit-flow"
_UNIT_ROOT = _HERE.parents[1]
_SCRIPTS = _UNIT_ROOT / "scripts"
_REPO_ROOT = _HERE.parents[3]


def _purity_source() -> Path:
    """项目词与单元清单单点: commands 引擎 config/project.toml。"""
    for base in (_REPO_ROOT, *_REPO_ROOT.parents):
        for cand in (base / ".agents" / "skills" / "commands" / "config" / "project.toml",
                     base / "commands" / "config" / "project.toml"):
            if cand.is_file():
                return cand
    raise AssertionError("找不到 commands 引擎 config/project.toml [purity]")


def _purity_config() -> dict:
    data = tomllib.loads(_purity_source().read_text(encoding="utf-8"))
    assert "purity" in data, "commands 引擎 config/project.toml 缺 [purity]"
    return data["purity"]


def _own_declaration() -> dict:
    path = _UNIT_ROOT / "config" / "purity.toml"
    assert path.is_file(), f"本单元缺 {path}"
    return tomllib.loads(path.read_text(encoding="utf-8")).get("purity", {})


def _violations(synthetic: dict[str, str] | None = None) -> list[str]:
    purity = _purity_config()
    decl = _own_declaration()
    units = purity["units"]
    assert _UNIT in units, f"[purity.units] 缺本单元 {_UNIT!r}"
    others = {k: v for k, v in units.items() if k != _UNIT}
    ci_words = [str(w).lower() for w in purity.get("project_words", [])]
    cs_words = [str(w) for w in purity.get("project_words_exact", [])]
    exempt = [str(s) for s in decl.get("literal_exempt", [])]
    other_paths = [
        re.compile(re.escape(v["dir"]) + r"/(?:scripts|config|references)/")
        for v in others.values()
    ]
    other_tasks = [
        re.compile(re.escape(v["task_prefix"]) + r"\.(?!(?:cmd|toml|py|md|jsonl|yaml|yml|sh|bat|exe|txt|html|js|css|json)$)[A-Za-z0-9_-]+")
        for v in others.values() if v.get("task_prefix")
    ]
    std = set(sys.stdlib_module_names)
    own_modules = {
        p.stem for p in _SCRIPTS.glob("*.py")
        if not p.name.startswith("test_") and p.name != "conftest.py"
    }
    declared = {str(x) for x in decl.get("third_party", [])}
    files = {
        p.name: p.read_text(encoding="utf-8") for p in _SCRIPTS.glob("*.py")
        if not p.name.startswith("test_") and p.name != "conftest.py"
    }
    if synthetic:
        files.update(synthetic)

    bad: list[str] = []
    for name, text in sorted(files.items()):
        for lineno, raw in enumerate(text.splitlines(), 1):
            if raw.lstrip().startswith("#") or any(ex in raw for ex in exempt):
                continue
            if "kb.pit show" in raw:  # 计划 4a: 源仓出处指针, 移植后仅作出处
                continue
            low = raw.lower()
            for word in ci_words:
                if word in low:
                    bad.append(f"{name}:{lineno}: 含项目词 {word!r}")
            for word in cs_words:
                if word in raw:
                    bad.append(f"{name}:{lineno}: 含项目词 {word!r}")
            for pat in other_paths:
                if pat.search(raw):
                    bad.append(f"{name}:{lineno}: 含外单元路径 {pat.pattern!r}")
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            bad.append(f"{name}: 语法错误 {exc}")
            continue
        for node in ast.walk(tree):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                mods = [node.module.split(".")[0]]
            for mod in mods:
                if mod in std or mod in own_modules or mod in declared or mod == "__future__":
                    continue
                bad.append(f"{name}:{getattr(node, 'lineno', 0)}: 第三方 import {mod!r} 不在 config/purity.toml 声明")
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value.strip()
                for pat in other_tasks:
                    if pat.fullmatch(val):
                        bad.append(f"{name}:{getattr(node, 'lineno', 0)}: 字符串常量引用外单元 task id {val!r}")
    return bad


class PurityGuardTest(unittest.TestCase):
    def test_production_code_is_pure(self):
        bad = _violations()
        self.assertEqual(bad, [], "\n".join(bad))

    def test_purity_guard_red_green_synthetic(self):
        purity = _purity_config()
        other = next(v for k, v in purity["units"].items() if k != _UNIT)
        word = purity["project_words"][0]
        samples = {
            "project_word": f'PROBE = "{word}-literal"\n',
            "other_unit_path": f'PROBE = "{other["dir"]}/scripts/probe.py"\n',
        }
        if other.get("task_prefix"):
            samples["other_task_id"] = f'PROBE = "{other["task_prefix"]}.probe"\n'
        samples["undeclared_import"] = "import undeclared_probe_pkg_2d\n"
        for label, snippet in samples.items():
            bad = _violations({"synth_probe.py": snippet})
            self.assertTrue(
                any("synth_probe.py" in item for item in bad),
                f"合成 {label} 应判红: {snippet.strip()!r}",
            )
        # 干净合成样本判绿 —— 守卫不是恒红
        self.assertEqual(_violations({"synth_probe.py": "PROBE = 1\n"}), [])
