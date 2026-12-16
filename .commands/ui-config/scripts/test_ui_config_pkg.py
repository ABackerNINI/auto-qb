"""ui-config 包守阵 + ui-design.list 行为测试(计划 26-12-15-1432 entry-skill/list-cmd)。

守什么:
1. config.toml 可解析、[pack].name == "ui-config"、when 非空;
2. ui-design.list 任务必备键(run/timeout/when/note), run 含 <skill-dir:ui-design> 与 <args>,
   且引用的 list_ui_skills.py 经引擎 find_skill_dir 展开后真实存在;
3. list_ui_skills.py 行为: 真实仓库扫出顶层 8 个技能、--grep theme 恰 1 行、
   坏 frontmatter fail-closed 非零退出、--help rc=0。

跑法: uv run pytest .commands/ui-config -q --no-cov -n 8 (test.pkg.scoped 口径)

## 测试计划
- test_pack_name_and_when: [pack].name 逐字 ui-config 且 when 非空
- test_list_task_keys_and_run_placeholders: ui-design.list 必备键齐全且 run 含占位符
- test_list_script_exists: run 引用的 list_ui_skills.py 经 skill-dir 展开后存在
- test_collect_real_eight: 真实 .agents/ui-skills 顶层恰 8 个技能且字段完整
- test_render_default_eight_lines: 无 grep 输出恰 8 行, 每行三段
- test_grep_theme_exactly_one: --grep theme 大小写不敏感恰命中 theme-factory 一行
- test_grep_union_and_empty: grep 联合匹配 name/desc/path; 无命中返回空表
- test_bad_frontmatter_collect_errors: 坏/缺 frontmatter 收集为错误而非静默跳过
- test_main_bad_frontmatter_returns_2: main 遇错误 rc=2 且 stderr 给 [STOP]
- test_help_exits_zero: --help 正常退出 0
"""

from __future__ import annotations

import importlib.util
import sys
import tomllib
import unittest
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[1]  # .commands/ui-config/scripts/ -> .commands/ui-config/
ROOT = PKG.parents[1]  # -> 仓库根

# 引擎 _config.py 提供 find_skill_dir(占位符展开单点), 就地加载复用, 不抄候选表。
_ENGINE_SPEC = importlib.util.spec_from_file_location(
    "_commands_engine_config_uiconfig",
    ROOT / ".agents" / "skills" / "commands" / "scripts" / "_config.py",
)
assert _ENGINE_SPEC is not None and _ENGINE_SPEC.loader is not None, "引擎 _config.py 不在了"
ENGINE = importlib.util.module_from_spec(_ENGINE_SPEC)
sys.modules[_ENGINE_SPEC.name] = ENGINE  # 先注册再 exec: future-annotations + dataclass 模块
_ENGINE_SPEC.loader.exec_module(ENGINE)

# 被测脚本(技能目录内, 非包 scripts/)。
_LIST_SCRIPT = ROOT / ".agents" / "skills" / "ui-design" / "scripts" / "list_ui_skills.py"
_LIST_SPEC = importlib.util.spec_from_file_location("ui_design_list_ui_skills", _LIST_SCRIPT)
assert _LIST_SPEC is not None and _LIST_SPEC.loader is not None, "list_ui_skills.py 不在了"
LIST_MOD = importlib.util.module_from_spec(_LIST_SPEC)
sys.modules[_LIST_SPEC.name] = LIST_MOD
_LIST_SPEC.loader.exec_module(LIST_MOD)

EXPECTED_SKILLS = {
    "aesthetic-preset-library",
    "autoclaw-design-capability",
    "delivery-artifact",
    "frontend-design",
    "frontend-page-design",
    "infinite-canvas-output",
    "theme-factory",
    "web-design-reviewer",
}


def _load_cfg() -> dict:
    return tomllib.loads((PKG / "config.toml").read_text(encoding="utf-8"))


class ConfigTomlTest(unittest.TestCase):
    def test_pack_name_and_when(self):
        cfg = _load_cfg()
        self.assertEqual(cfg["pack"]["name"], "ui-config")
        self.assertTrue(str(cfg["pack"].get("when", "")).strip(), "pack.when 为空")

    def test_list_task_keys_and_run_placeholders(self):
        cfg = _load_cfg()
        tasks = cfg.get("tasks", {})
        self.assertIn("ui-design.list", tasks, "缺 ui-design.list 任务")
        task = tasks["ui-design.list"]
        for key in ("run", "timeout", "when", "note"):
            self.assertIn(key, task, f"ui-design.list 缺 {key}")
        run = task["run"]
        self.assertIsInstance(run, list, "run 应是命令列表")
        self.assertTrue(run, "run 为空")
        joined = " ".join(run)
        self.assertIn("<skill-dir:ui-design>", joined)
        self.assertIn("<args>", joined)
        self.assertIn("list_ui_skills.py", joined)
        self.assertIn("uv run python", joined)


class ScriptRefTest(unittest.TestCase):
    def test_list_script_exists(self):
        found = ENGINE.find_skill_dir("ui-design", ROOT)
        self.assertIsNotNone(found, "find_skill_dir 定位不到 ui-design")
        script = found / "scripts" / "list_ui_skills.py"
        self.assertTrue(script.is_file(), f"引用脚本不存在: {script}")


def test_collect_real_eight():
    entries, errors = LIST_MOD.collect(ROOT)
    assert errors == [], errors
    assert len(entries) == 8, f"应恰为顶层 8 个技能, 实际 {len(entries)}"
    assert {e["name"] for e in entries} == EXPECTED_SKILLS
    for entry in entries:
        assert entry["description"].strip(), f"{entry['name']} 描述为空"
        assert "\n" not in entry["description"], f"{entry['name']} 描述未压成一行"
        assert entry["path"].startswith(".agents/ui-skills/")
        assert entry["path"].endswith("/SKILL.md")


def test_render_default_eight_lines():
    entries, errors = LIST_MOD.collect(ROOT)
    assert errors == []
    lines = LIST_MOD.render(entries)
    assert len(lines) == 8
    for line in lines:
        assert line.count(" | ") == 2, f"每行应是三段(name | desc | path): {line!r}"


def test_grep_theme_exactly_one():
    entries, _ = LIST_MOD.collect(ROOT)
    for keyword in ("theme", "THEME", "Theme"):
        lines = LIST_MOD.render(entries, keyword)
        assert len(lines) == 1, f"grep {keyword!r} 应恰 1 行, 实际 {lines}"
        assert lines[0].startswith("theme-factory |"), lines[0]


def test_grep_union_and_empty():
    entries, _ = LIST_MOD.collect(ROOT)
    frontend = LIST_MOD.render(entries, "frontend")
    names = {line.split(" | ", 1)[0] for line in frontend}
    assert names == {"frontend-design", "frontend-page-design"}, names
    assert LIST_MOD.render(entries, "zzz-no-such-keyword") == []


def test_bad_frontmatter_collect_errors(tmp_path):
    skills = tmp_path / ".agents" / "ui-skills"
    bad = skills / "bad-no-close"
    bad.mkdir(parents=True)
    (bad / "SKILL.md").write_text("---\nname: bad-no-close\ndescription: 缺闭合\n", encoding="utf-8")
    malformed = skills / "bad-yaml"
    malformed.mkdir(parents=True)
    (malformed / "SKILL.md").write_text("---\nname: bad-yaml\ndescription: [unclosed flow\n---\n", encoding="utf-8")
    good = skills / "good-one"
    good.mkdir(parents=True)
    (good / "SKILL.md").write_text("---\nname: good-one\ndescription: 正常技能\n---\n", encoding="utf-8")
    entries, errors = LIST_MOD.collect(tmp_path)
    assert len(entries) == 1 and entries[0]["name"] == "good-one", "坏文件不应拖垮好文件"
    joined = "\n".join(errors)
    assert "bad-no-close" in joined and "bad-yaml" in joined
    assert len(errors) >= 2


def test_main_bad_frontmatter_returns_2(tmp_path, monkeypatch, capsys):
    skills = tmp_path / ".agents" / "ui-skills"
    bad = skills / "bad-no-close"
    bad.mkdir(parents=True)
    (bad / "SKILL.md").write_text("---\nname: bad-no-close\ndescription: x\n", encoding="utf-8")
    monkeypatch.setattr(LIST_MOD, "find_repo_root", lambda start: tmp_path)
    rc = LIST_MOD.main([])
    assert rc == 2
    err = capsys.readouterr().err
    assert "[STOP]" in err and "bad-no-close" in err


def test_help_exits_zero(capsys):
    with pytest.raises(SystemExit) as exc:
        LIST_MOD.main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "--grep" in out
