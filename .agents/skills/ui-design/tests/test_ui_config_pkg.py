"""ui-design 配置守阵 + list_ui_skills.py 行为测试(计划 26-12-15-1432 entry-skill/list-cmd)。

守什么:
1. commands.toml 可解析、[pack].name == "ui-config"、when 非空;
2. ui-design.list 任务必备键(run/timeout/when/note), run 含 <pack-dir> 与 <args>,
   且引用的 list_ui_skills.py 经引擎 find_skill_dir 展开后真实存在;
3. list_ui_skills.py 行为: 扫 .agents/ui-skills/*/SKILL.md 顶层、name 与目录名一致、
   --grep 大小写不敏感联合匹配、坏 frontmatter fail-closed 非零退出、--help rc=0。
   行为用例全部用 tmp_path 合成技能树(不钉宿主 .agents/ui-skills 的数量与名单)。

跑法: uv run pytest .agents/skills/ui-design/tests -q --no-cov -n 0 -o addopts=

## 测试计划
- test_pack_name_and_when: [pack].name 逐字 ui-config 且 when 非空
- test_list_task_keys_and_run_placeholders: ui-design.list 必备键齐全且 run 含占位符
- test_list_script_exists: run 引用的 list_ui_skills.py 经 skill-dir 展开后存在
- test_collect_lists_top_level_skills: 合成技能树顶层条目齐全、字段完整、路径形态正确
- test_name_matches_directory: 每条 name 与其所在目录名一致
- test_render_default_lines: 无 grep 输出与技能条数相等, 每行三段
- test_grep_theme_exactly_one: --grep 大小写不敏感恰命中 theme-factory 一行
- test_grep_union_and_empty: grep 联合匹配 name/desc/path; 无命中返回空表
- test_bad_frontmatter_collect_errors: 坏/缺 frontmatter 收集为错误而非静默跳过
- test_main_bad_frontmatter_returns_2: main 遇错误 rc=2 且 stderr 给 [STOP]
- test_help_exits_zero: --help 正常退出 0
- test_frontmatter_quoted_flow_scalar: 单/双引号流标量内冒号不截断 (2e stdlib 解析)
- test_frontmatter_multiline_description_variants: 字面 |-/折叠 >- 多行 description 折叠一行 (2e)
- test_frontmatter_missing_fields_red_green: 缺 name / description 为空判红, 好件判绿 (2e)
- test_frontmatter_subset_table: 表驱动正例 —— 引号外行内注释、空值键缩进列表/映射跳过、
                                 |/|+/|2 块标量 chomp 与显式缩进、字面 #(F9/F15)
- test_frontmatter_subset_negative_table: 表驱动负例 —— 不闭合引号、孤立缩进、流式集合、坏块头(F9/F15)
- test_frontmatter_collect_comment_and_empty_key_boundaries: collect 端到端红绿: 合法注释/空值键/
                                 块标量判绿, 不闭合引号与孤立缩进判红(F9/F15)
"""

from __future__ import annotations

import importlib.util
import sys
import tomllib
import unittest
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[1]  # .agents/skills/ui-design/tests/ -> .agents/skills/ui-design/
ROOT = PKG.parents[2]  # -> 仓库根(或空目录单拷时的临时根)

# 引擎 _config.py 提供 find_skill_dir(占位符展开单点), 就地加载复用, 不抄候选表。
_ENGINE_SPEC = importlib.util.spec_from_file_location(
    "_commands_engine_config_uiconfig",
    PKG.parent / "commands" / "scripts" / "_config.py",
)
assert _ENGINE_SPEC is not None and _ENGINE_SPEC.loader is not None, "引擎 _config.py 不在了"
ENGINE = importlib.util.module_from_spec(_ENGINE_SPEC)
sys.modules[_ENGINE_SPEC.name] = ENGINE  # 先注册再 exec: future-annotations + dataclass 模块
_ENGINE_SPEC.loader.exec_module(ENGINE)

# 被测脚本(技能目录内)。
_LIST_SCRIPT = PKG / "scripts" / "list_ui_skills.py"
_LIST_SPEC = importlib.util.spec_from_file_location("ui_design_list_ui_skills", _LIST_SCRIPT)
assert _LIST_SPEC is not None and _LIST_SPEC.loader is not None, "list_ui_skills.py 不在了"
LIST_MOD = importlib.util.module_from_spec(_LIST_SPEC)
sys.modules[_LIST_SPEC.name] = LIST_MOD
_LIST_SPEC.loader.exec_module(LIST_MOD)


def _load_cfg() -> dict:
    return tomllib.loads((PKG / "commands.toml").read_text(encoding="utf-8"))


def _make_skills(root: Path) -> None:
    """合成 .agents/ui-skills 技能树(3 个顶层 + 1 个嵌套非顶层)。"""
    skills = root / ".agents" / "ui-skills"
    for name, desc in (
        ("theme-factory", "主题工厂 配色与字体主题"),
        ("frontend-design", "前端设计 组件与版式"),
        ("frontend-page-design", "页面设计 落地页与仪表盘"),
    ):
        d = skills / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n# {name}\n", encoding="utf-8")
    nested = skills / "theme-factory" / "nested-skill"
    nested.mkdir(parents=True)
    (nested / "SKILL.md").write_text("---\nname: nested-skill\ndescription: 嵌套不列\n---\n", encoding="utf-8")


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
        self.assertIn("<pack-dir>", joined)
        self.assertIn("<args>", joined)
        self.assertIn("list_ui_skills.py", joined)
        self.assertIn("<python>", joined)


class ScriptRefTest(unittest.TestCase):
    def test_list_script_exists(self):
        found = ENGINE.find_skill_dir("ui-design", ROOT)
        self.assertIsNotNone(found, "find_skill_dir 定位不到 ui-design")
        script = found / "scripts" / "list_ui_skills.py"
        self.assertTrue(script.is_file(), f"引用脚本不存在: {script}")


def test_collect_lists_top_level_skills(tmp_path):
    _make_skills(tmp_path)
    entries, errors = LIST_MOD.collect(tmp_path)
    assert errors == [], errors
    assert [e["name"] for e in entries] == ["frontend-design", "frontend-page-design", "theme-factory"]
    for entry in entries:
        assert entry["description"].strip(), f"{entry['name']} 描述为空"
        assert "\n" not in entry["description"], f"{entry['name']} 描述未压成一行"
        assert entry["path"] == f".agents/ui-skills/{entry['name']}/SKILL.md"
    assert "nested-skill" not in {e["name"] for e in entries}, "只扫顶层, 嵌套技能不列入"


def test_name_matches_directory(tmp_path):
    _make_skills(tmp_path)
    entries, errors = LIST_MOD.collect(tmp_path)
    assert errors == []
    for entry in entries:
        assert entry["name"] == Path(entry["path"]).parent.name


def test_render_default_lines(tmp_path):
    _make_skills(tmp_path)
    entries, errors = LIST_MOD.collect(tmp_path)
    assert errors == []
    lines = LIST_MOD.render(entries)
    assert len(lines) == 3
    for line in lines:
        assert line.count(" | ") == 2, f"每行应是三段(name | desc | path): {line!r}"


def test_grep_theme_exactly_one(tmp_path):
    _make_skills(tmp_path)
    entries, _ = LIST_MOD.collect(tmp_path)
    for keyword in ("theme", "THEME", "Theme"):
        lines = LIST_MOD.render(entries, keyword)
        assert len(lines) == 1, f"grep {keyword!r} 应恰 1 行, 实际 {lines}"
        assert lines[0].startswith("theme-factory |"), lines[0]


def test_grep_union_and_empty(tmp_path):
    _make_skills(tmp_path)
    entries, _ = LIST_MOD.collect(tmp_path)
    frontend = LIST_MOD.render(entries, "frontend")
    names = {line.split(" | ", 1)[0] for line in frontend}
    assert names == {"frontend-design", "frontend-page-design"}, names
    # 联合匹配 path: 关键词只在路径段(目录名)出现也命中
    path_hit = LIST_MOD.render(entries, "theme-factory")
    assert len(path_hit) == 1 and path_hit[0].startswith("theme-factory |")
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


# ---------------------------------------------------------------- 2e stdlib frontmatter 三类用例


def _write_ui_skill(root: Path, name: str, body: str) -> None:
    d = root / ".agents" / "ui-skills" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(body, encoding="utf-8", newline="\n")


def test_frontmatter_quoted_flow_scalar(tmp_path):
    """单/双引号流标量: 引号内冒号不误切; 嵌套列表键不干扰 name/description 解析。"""
    _write_ui_skill(tmp_path, "quoted-double", '---\nname: "quoted:name"\ndescription: "甲: 乙"\n---\n正文\n')
    _write_ui_skill(
        tmp_path,
        "quoted-single",
        "---\nname: 'quoted-single'\ndescription: 'USE FOR: 甲, DO NOT USE FOR: 乙'\n"
        'triggers:\n  - "html"\n  - "网页"\n---\n正文\n',
    )
    entries, errors = LIST_MOD.collect(tmp_path)
    assert errors == [], errors
    by_name = {e["name"]: e["description"] for e in entries}
    assert by_name == {
        "quoted:name": "甲: 乙",
        "quoted-single": "USE FOR: 甲, DO NOT USE FOR: 乙",
    }


def test_frontmatter_multiline_description_variants(tmp_path):
    """多行 description: 字面块标量 |-/折叠块标量 >- 与空行分段都折叠成一行。"""
    _write_ui_skill(tmp_path, "literal", "---\nname: literal\ndescription: |-\n  第一行: 甲\n  第二行\n---\n正文\n")
    _write_ui_skill(tmp_path, "folded", "---\nname: folded\ndescription: >-\n  第一行\n  第二行\n\n  第三段\n---\n正文\n")
    entries, errors = LIST_MOD.collect(tmp_path)
    assert errors == [], errors
    by_name = {e["name"]: e["description"] for e in entries}
    assert by_name["literal"] == "第一行: 甲 第二行"
    assert by_name["folded"] == "第一行 第二行 第三段"


def test_frontmatter_missing_fields_red_green(tmp_path):
    """缺字段判红: 缺 name / description 为空逐条收集; 同批好件判绿不受拖累。"""
    _write_ui_skill(tmp_path, "no-name", "---\ndescription: 只有描述\n---\n正文\n")
    _write_ui_skill(tmp_path, "empty-desc", "---\nname: empty-desc\ndescription: ''\n---\n正文\n")
    _write_ui_skill(tmp_path, "good", "---\nname: good\ndescription: 正常技能\n---\n正文\n")
    entries, errors = LIST_MOD.collect(tmp_path)
    assert [e["name"] for e in entries] == ["good"]
    assert len(errors) == 2
    assert any("frontmatter 缺 name" in e for e in errors)
    assert any("frontmatter description 为空" in e for e in errors)


# ---------------------------------------------------------------- F9/F15 frontmatter 边界与负例(与 skills.py 同源)

FRONTMATTER_GOOD_CASES = [
    ("inline_comment_plain", "name: demo # note\ndescription: 说明 # 尾注\n", {
        "name": "demo",
        "description": "说明"
    }),
    (
        "inline_comment_quoted", 'name: "a # b" # note\ndescription: \'x # y\' # note\n', {
            "name": "a # b",
            "description": "x # y"
        }
    ),
    ("inline_comment_hash_no_space", "name: a#b\n", {
        "name": "a#b"
    }),
    (
        "empty_key_comment_indented_list", "triggers: # note\n  - a\n  - b\nname: demo\ndescription: 说明\n", {
            "triggers": "",
            "name": "demo",
            "description": "说明"
        }
    ),
    ("empty_key_indented_map", "meta:\n  # nested comment\n  k: v\nname: demo\n", {
        "meta": "",
        "name": "demo"
    }),
    ("block_clip", "description: |\n  第一行\n  第二行\nname: demo\n", {
        "description": "第一行\n第二行\n",
        "name": "demo"
    }),
    ("block_strip", "description: |-\n  第一行\n  第二行\nname: demo\n", {
        "description": "第一行\n第二行",
        "name": "demo"
    }),
    ("block_keep", "description: |+\n  第一行\n\nname: demo\n", {
        "description": "第一行\n\n",
        "name": "demo"
    }),
    (
        "block_explicit_indent", "description: |2\n    两格缩进\n  一行\nname: demo\n", {
            "description": "  两格缩进\n一行\n",
            "name": "demo"
        }
    ),
    ("block_literal_hash", "description: |-\n  保留 # 字面\nname: demo\n", {
        "description": "保留 # 字面",
        "name": "demo"
    }),
    ("block_header_comment", "description: | # 注释\n  第一行\nname: demo\n", {
        "description": "第一行\n",
        "name": "demo"
    }),
    ("folded_keep", "description: >+\n  第一行\n  第二行\n\nname: demo\n", {
        "description": "第一行 第二行\n\n",
        "name": "demo"
    }),
]

FRONTMATTER_BAD_CASES = [
    ("unclosed_double_quote", 'name: "demo\ndescription: x\n'),
    ("unclosed_single_quote", "name: 'demo\ndescription: x\n"),
    ("orphan_indent", "name: demo\n  - stray\ndescription: x\n"),
    ("flow_collection", "name: demo\ntags: [a, b]\n"),
    ("bad_block_header", "description: |bad\n  x\n"),
]


@pytest.mark.parametrize("label,block,want", FRONTMATTER_GOOD_CASES, ids=[c[0] for c in FRONTMATTER_GOOD_CASES])
def test_frontmatter_subset_table(label, block, want):
    """表驱动正例: 引号外行内注释、空值键缩进跳过、块标量 chomp / 显式缩进 / 字面 #。"""
    assert LIST_MOD._parse_yaml_subset(block) == want, label


@pytest.mark.parametrize("label,block", FRONTMATTER_BAD_CASES, ids=[c[0] for c in FRONTMATTER_BAD_CASES])
def test_frontmatter_subset_negative_table(label, block):
    """表驱动负例: 不闭合引号、孤立缩进、流式集合与坏块标量头一律 fail-closed。"""
    with pytest.raises(LIST_MOD._FrontmatterSyntaxError):
        LIST_MOD._parse_yaml_subset(block)


def test_frontmatter_collect_comment_and_empty_key_boundaries(tmp_path):
    """collect 端到端红绿: 合法注释/空值键/块标量判绿, 不闭合引号与孤立缩进判红。"""
    _write_ui_skill(
        tmp_path,
        "commented",
        "---\nname: commented # 名称注释\ndescription: \"甲: 乙\" # 描述注释\n"
        "triggers: # 空值键注释\n  - a\n  - b\n---\n正文\n",
    )
    _write_ui_skill(tmp_path, "block", "---\nname: block\ndescription: |+\n  首行\n\n---\n正文\n")
    _write_ui_skill(tmp_path, "bad-quote", '---\nname: "unclosed\ndescription: x\n---\n正文\n')
    _write_ui_skill(tmp_path, "bad-indent", "---\nname: bad-indent\n  - orphan\ndescription: x\n---\n正文\n")
    entries, errors = LIST_MOD.collect(tmp_path)
    assert {
        e["name"]: e["description"]
        for e in entries
    } == {
        "commented": "甲: 乙",
        "block": "首行",
    }, errors
    assert len(errors) == 2, errors
    assert any("引号不闭合" in e for e in errors)
    assert any("缩进行没有所属顶层键" in e for e in errors)
