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
- test_pitfall_classes_factory_config_matches_builtin: 出厂 `[pitfalls]` 与内置 7 类/scope 一致, 三处读者同源零提示
- test_pitfall_classes_synthetic_config_all_readers: F-04 合成 `project.toml` 换类目后 _common/FAMILIES/pitfall_store/pitfall_find/pitfall_index/pitfall_tags 全按新类目
- test_pitfall_classes_missing_falls_back_seven_with_hint: F-04 `[pitfalls]` 缺失 -> 回落内置 7 类并打印提示行
- test_pitfall_classes_bad_shape_falls_back_with_hint: `[pitfalls]` 非表/classes 形态不对 -> 回落 7 类并打印提示行
- test_pitfall_classes_bad_toml_fails_fast: 坏 TOML 直接抛 TOMLDecodeError, 不回落默认
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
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


# --------------------------------------------------------------------------- F-04 坑档类目单一读者

# 在合成 skill 副本内 import 各读者, 真读该副本的 config/project.toml, 不做模块 reload 污染。
_CLASS_PROBE = r"""
import json, sqlite3, sys
sys.path.insert(0, sys.argv[1])
import _common
import pitfall_store as ps
import pitfall_find as pf
import pitfall_index as pi
import pitfall_tags as pt
conn = sqlite3.connect(":memory:")
conn.execute("CREATE TABLE entries (id TEXT PRIMARY KEY, class_name TEXT NOT NULL, "
             "title TEXT NOT NULL, recurrence INTEGER NOT NULL, has_guard INTEGER NOT NULL, "
             "tags_json TEXT NOT NULL)")
stats = pi.build_stats(conn)
alpha = ps.LoadedEntry("alpha/x.yaml", "x", "alpha", {"id": "x", "class": "alpha"})
old = ps.LoadedEntry("git/x.yaml", "x", "git", {"id": "x", "class": "git"})
print(json.dumps({
    "common": list(_common.PITFALL_CLASSES),
    "families": list(_common.FAMILIES["pitfall"].subdir_values),
    "store": list(ps.CLASSES),
    "tags": list(pt.CLASSES),
    "scopes": pf.CLASS_SCOPES,
    "overview": pf.class_overview(stats),
    "stats_classes": list(stats["classes"]),
    "accept_alpha": not any("class must be one of" in p for p in ps.check_entry(alpha)),
    "reject_old": any("class must be one of" in p for p in ps.check_entry(old)),
}, ensure_ascii=False))
"""


def _probe_pitfall_classes(tmp_path: Path, toml_text: str | None):
    skill = tmp_path / "skill"
    shutil.copytree(SCRIPTS, skill / "scripts", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (skill / "config").mkdir(parents=True)
    if toml_text is not None:
        (skill / "config" / "project.toml").write_text(toml_text, encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-c", _CLASS_PROBE, str(skill / "scripts")],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _probe_data(proc) -> dict:
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_pitfall_classes_factory_config_matches_builtin():
    classes, scopes, hints = common_mod.load_pitfall_classes()
    assert hints == []
    assert classes == common_mod.DEFAULT_PITFALL_CLASSES == ("backend", "docs", "git", "kb", "ops", "testing", "web-ui")
    assert scopes == common_mod.DEFAULT_CLASS_SCOPES
    assert common_mod.PITFALL_CLASSES == classes
    assert common_mod.CLASS_SCOPES == scopes
    assert common_mod.FAMILIES["pitfall"].subdir_values is common_mod.PITFALL_CLASSES
    import pitfall_find as pf
    import pitfall_store as ps
    assert ps.CLASSES == classes
    assert pf.CLASS_SCOPES == scopes
    assert pf.class_overview({"classes": {}, "total": 0}).startswith("kb.find: 7 类，条目合计 0:")


def test_pitfall_classes_synthetic_config_all_readers(tmp_path):
    cfg = ('[pitfalls]\nclasses = ["alpha", "beta"]\n'
           '[pitfalls.scopes]\nalpha = "合成类 A"\n')
    proc = _probe_pitfall_classes(tmp_path, cfg)
    data = _probe_data(proc)
    assert proc.stderr == "", proc.stderr
    for key in ("common", "families", "store", "tags", "stats_classes"):
        assert data[key] == ["alpha", "beta"], (key, data[key])
    assert data["scopes"] == {"alpha": "合成类 A"}
    assert data["overview"].startswith("kb.find: 2 类，条目合计 0:")
    assert "alpha" in data["overview"] and "合成类 A" in data["overview"]
    assert data["accept_alpha"] and data["reject_old"]


@pytest.mark.parametrize("cfg", [None, "[other]\nfoo = 1\n", '[pitfalls]\nscopes = {git = "x"}\n'])
def test_pitfall_classes_missing_falls_back_seven_with_hint(tmp_path, cfg):
    proc = _probe_pitfall_classes(tmp_path, cfg)
    data = _probe_data(proc)
    for key in ("common", "families", "store", "tags", "stats_classes"):
        assert data[key] == list(common_mod.DEFAULT_PITFALL_CLASSES), (key, data[key])
    assert data["scopes"] == common_mod.DEFAULT_CLASS_SCOPES
    assert "提示" in proc.stderr and "回落" in proc.stderr and "7 类" in proc.stderr, proc.stderr


@pytest.mark.parametrize(
    "cfg",
    [
        'pitfalls = "not-a-table"\n',
        '[pitfalls]\nclasses = "alpha"\n',
        '[pitfalls]\nclasses = ["alpha", 7]\n',
        '[pitfalls]\nclasses = []\n',
    ],
)
def test_pitfall_classes_bad_shape_falls_back_with_hint(tmp_path, cfg):
    proc = _probe_pitfall_classes(tmp_path, cfg)
    data = _probe_data(proc)
    for key in ("common", "families", "store", "tags", "stats_classes"):
        assert data[key] == list(common_mod.DEFAULT_PITFALL_CLASSES), (key, data[key])
    assert "提示" in proc.stderr and "[pitfalls]" in proc.stderr, proc.stderr


def test_pitfall_classes_bad_toml_fails_fast(tmp_path):
    proc = _probe_pitfall_classes(tmp_path, "[pitfalls\nclasses = \n")
    assert proc.returncode != 0, proc.stdout
    assert "TOMLDecodeError" in proc.stderr
