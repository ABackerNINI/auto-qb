"""memory-bank skill 配置外置加载器的直接单测(`[caps]` / `[links]`)。

脚本本体单拷时预算表与扫描目录从 `<skill>/config/project.toml` 读; 出厂一致、文件缺失、
节缺失/形态不对、坏值类型、坏 TOML 五条口径必须逐项钉住(禁静默降级, 坏 TOML fail-fast)。
顺带钉住 `_kb_checker()` 在单拷场景下能找到本 skill 的 `check_kb_structure.py`。

## 测试计划

- test_load_caps_factory_config: 出厂配置 `[caps]` 与在库 config/project.toml 一致且零提示(skill/read_budget 与内置默认逐字一致, hard_caps 按自限 5100 覆盖)
- test_load_caps_custom_values: 合法自定义 `[caps]` 三表按值加载, 零提示
- test_load_caps_missing_file: 配置文件缺失 -> 三表回落内置默认 + 一行「缺失/回落」提示
- test_load_caps_section_missing_or_wrong_shape: `[caps]` 缺失或非表 -> 三表回落默认 + 提示行
- test_load_caps_bad_value_types_fall_back_per_key: bool / 非正数 / 非 str 键逐键回落默认并各给一条带键名的提示, 不污染同节其它合法键
- test_load_caps_bad_toml_fails_fast: 坏 TOML 直接抛 TOMLDecodeError, 不回落默认
- test_load_link_dirs_factory_config: 出厂配置 `[links]` 与内置默认扫描目录一致, 零提示
- test_load_link_dirs_custom_values: 合法自定义 `[links]` 按值加载成元组, 零提示
- test_load_link_dirs_missing_config: 配置文件缺失 -> 回落默认扫描目录 + 提示行
- test_load_link_dirs_section_or_value_shape: `[links]` 非表 / 键非数组 / 数组含非 str 逐键回落并给提示行
- test_load_link_dirs_bad_toml_fails_fast: 坏 TOML 直接抛 TOMLDecodeError, 不回落默认
- test_kb_checker_finds_own_skill_in_single_copy: `_kb_checker()` 首个候选定位到本 skill 的 check_kb_structure.py(单拷可用)
"""

from __future__ import annotations

import importlib.util
import sys
import tomllib
from pathlib import Path

import pytest

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_DIR / "scripts"


def _load_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    assert spec and spec.loader, f"缺少 {SCRIPTS / filename}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # @dataclass 在 exec_module 时会反查 sys.modules[__name__]
    spec.loader.exec_module(module)
    return module


caps_mod = _load_module("mb_check_context_caps", "check_context_caps.py")
links_mod = _load_module("mb_check_doc_links", "check_doc_links.py")
common_mod = sys.modules["_common"]


def _write_toml(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


# --------------------------------------------------------------------------- [caps] _load_caps


def test_load_caps_factory_config():
    hard, skills, budget, hints = caps_mod._load_caps()
    assert hints == []
    with caps_mod.CONFIG_PATH.open("rb") as fh:
        cfg = tomllib.load(fh)["caps"]
    assert hard == cfg["hard_caps"]
    assert skills == cfg["skill_caps"]
    assert budget == cfg["read_budget_caps"]
    assert hard == caps_mod.HARD_CAPS
    assert skills == caps_mod.DEFAULT_SKILL_CAPS
    assert budget == caps_mod.DEFAULT_READ_BUDGET_CAPS


def test_load_caps_custom_values(tmp_path):
    path = _write_toml(
        tmp_path / "project.toml",
        '[caps.hard_caps]\n"AGENTS.md" = 42\n'
        '[caps.skill_caps]\n".agents/skills/demo/SKILL.md" = 123\n'
        '[caps.read_budget_caps]\n"README.md" = 99\n',
    )
    hard, skills, budget, hints = caps_mod._load_caps(path)
    assert hard == {"AGENTS.md": 42}
    assert skills == {".agents/skills/demo/SKILL.md": 123}
    assert budget == {"README.md": 99}
    assert hints == []


def test_load_caps_missing_file(tmp_path):
    path = tmp_path / "missing.toml"
    hard, skills, budget, hints = caps_mod._load_caps(path)
    assert hard == caps_mod.DEFAULT_HARD_CAPS
    assert skills == caps_mod.DEFAULT_SKILL_CAPS
    assert budget == caps_mod.DEFAULT_READ_BUDGET_CAPS
    assert len(hints) == 1 and "缺失" in hints[0] and "回落内置默认预算表" in hints[0]
    assert str(path) in hints[0]


@pytest.mark.parametrize("body", ["[other]\nfoo = 1\n", 'caps = "not-a-table"\n'])
def test_load_caps_section_missing_or_wrong_shape(tmp_path, body):
    path = _write_toml(tmp_path / "project.toml", body)
    hard, skills, budget, hints = caps_mod._load_caps(path)
    assert hard == caps_mod.DEFAULT_HARD_CAPS
    assert skills == caps_mod.DEFAULT_SKILL_CAPS
    assert budget == caps_mod.DEFAULT_READ_BUDGET_CAPS
    assert len(hints) == 1 and "[caps] 缺失/形态不对" in hints[0]


def test_load_caps_bad_value_types_fall_back_per_key(tmp_path):
    path = _write_toml(
        tmp_path / "project.toml",
        '[caps.hard_caps]\n"AGENTS.md" = true\n'
        '[caps.skill_caps]\n"a" = 0\n"b" = -5\n"c" = "12"\n1 = 10\n'
        '[caps.read_budget_caps]\n"README.md" = 1.5\n',
    )
    hard, skills, budget, hints = caps_mod._load_caps(path)
    assert hard == caps_mod.DEFAULT_HARD_CAPS
    assert skills == caps_mod.DEFAULT_SKILL_CAPS
    assert budget == caps_mod.DEFAULT_READ_BUDGET_CAPS
    assert len(hints) == 3, hints
    assert any("[caps] hard_caps" in h for h in hints)
    assert any("[caps] skill_caps" in h for h in hints)
    assert any("[caps] read_budget_caps" in h for h in hints)


def test_load_caps_bad_toml_fails_fast(tmp_path):
    path = _write_toml(tmp_path / "bad.toml", "[caps\nfoo = \n")
    with pytest.raises(tomllib.TOMLDecodeError):
        caps_mod._load_caps(path)


# --------------------------------------------------------------------------- [links] _load_link_dirs


def test_load_link_dirs_factory_config():
    scan, extra, hints = links_mod._load_link_dirs()
    assert scan == links_mod.DEFAULT_SCAN_DIRS
    assert extra == links_mod.DEFAULT_EXTRA_DIRS
    assert hints == []


def test_load_link_dirs_custom_values(tmp_path, monkeypatch):
    path = _write_toml(tmp_path / "project.toml", '[links]\nscan_dirs = ["a", "b"]\nextra_dirs = ["c"]\n')
    monkeypatch.setattr(common_mod, "PROJECT_CONFIG", path)
    scan, extra, hints = links_mod._load_link_dirs()
    assert scan == ("a", "b")
    assert extra == ("c", )
    assert hints == []


def test_load_link_dirs_missing_config(tmp_path, monkeypatch):
    monkeypatch.setattr(common_mod, "PROJECT_CONFIG", tmp_path / "missing.toml")
    scan, extra, hints = links_mod._load_link_dirs()
    assert scan == links_mod.DEFAULT_SCAN_DIRS
    assert extra == links_mod.DEFAULT_EXTRA_DIRS
    assert len(hints) == 1 and "[links] 缺失/形态不对" in hints[0]


@pytest.mark.parametrize(
    "cfg",
    [
        {
            "links": "not-a-table"
        },
        {
            "links": {
                "scan_dirs": ["ok", 7],
                "extra_dirs": "docs"
            }
        },
    ],
)
def test_load_link_dirs_section_or_value_shape(monkeypatch, cfg):
    monkeypatch.setattr(links_mod, "load_project_config", lambda: cfg)
    scan, extra, hints = links_mod._load_link_dirs()
    assert scan == links_mod.DEFAULT_SCAN_DIRS
    assert extra == links_mod.DEFAULT_EXTRA_DIRS
    assert hints
    assert all("[links]" in h for h in hints)


def test_load_link_dirs_bad_toml_fails_fast(tmp_path, monkeypatch):
    path = _write_toml(tmp_path / "bad.toml", "[links\nscan_dirs = \n")
    monkeypatch.setattr(common_mod, "PROJECT_CONFIG", path)
    with pytest.raises(tomllib.TOMLDecodeError):
        links_mod._load_link_dirs()


# --------------------------------------------------------------------------- F4 回归


def test_kb_checker_finds_own_skill_in_single_copy():
    checker = caps_mod._kb_checker()
    assert checker is not None, "单拷场景下应找到本 skill 的 check_kb_structure.py"
    assert Path(checker.__file__).resolve() == SCRIPTS / "check_kb_structure.py"
