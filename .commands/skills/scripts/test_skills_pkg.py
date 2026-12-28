"""skills 包守阵 + skills.list / skills.show 行为测试(计划 26-12-27-0233)。

守什么:
1. config.toml 可解析、[pack].name == "skills" 且 tier=2; skills.list / skills.show 必备键
   (script/args/tier=2/when≤80 字符/note 带分类)、无 family;
2. 自持合成 20 条: 扫出顶层 20 条、三段行、description 不截断、--grep 大小写不敏感 (2d 去本仓真实列表依赖);
3. tmp 根: 点前缀目录跳过 / 不递归 / 不读 sync.toml 排除表 / description 折叠一行 /
   frontmatter 坏→收集全部错误→main rc=2 / show 按 name 或目录名 / 找不到或重名 rc=2 带候选 / 原文逐字一致。

跑法: uv run pytest .commands/skills -q --no-cov -n 8 (test.commands 口径)

## 测试计划
- test_pack_name_tier_and_when: [pack].name 逐字 skills、tier 为 2、when 非空
- test_tasks_keys_script_args_tier: 两条任务 script/args/tier=2/when≤80/note 含信息类、无 family
- test_script_file_exists: scripts/skills.py 存在
- test_collect_synthetic_20: 合成 .agents/skills 顶层 20 条且 errors 为空、字段齐全
- test_render_synthetic_20_lines: 无 grep 20 行每行三段; 最长 description 不截断(合成 769 字符)
- test_grep_synthetic_subset: --grep 测试 恰 3 条; 大小写不敏感; 无命中空表
- test_dot_dir_nested_and_sync_toml_ignored: 点前缀目录跳过、嵌套不递归、sync.toml 排除表不影响
- test_description_folded_one_line_not_truncated: 多行 description 折叠一行且 300 字不截断
- test_bad_frontmatter_collect_errors: 缺闭合/坏 YAML/缺 name/description 空 逐条收集, 好文件不拖垮
- test_missing_skills_dir_errors: 无 .agents/skills 时报目录不存在
- test_main_list_bad_frontmatter_returns_2: main list 遇错 rc=2 且 stderr [STOP] 汇总
- test_main_list_ok_and_grep: tmp 根 main list rc=0 两行; --grep 过滤 1 行
- test_show_by_frontmatter_name: main show 按 name 命中, 头两行 + 空行 + 原样全文
- test_show_by_dirname_fallback: 按目录名兜底命中, 标题用 frontmatter name
- test_show_unknown_rc2_candidates: 找不到 rc=2 列近似候选; 无候选说明总数
- test_show_duplicate_rc2: 重名 rc=2 列两条路径; 按目录名仍可单查
- test_show_related_broken_dir_rc2: 目录 frontmatter 坏时按目录名查 rc=2 提示损坏
- test_show_matches_source: 合成根 show 与 SKILL.md 原文逐字一致
- test_help_exits_zero: --help rc=0 且列 list/show 子命令
- test_bom_and_pipe_sanitized: BOM 开头的 SKILL.md 照常解析; description 的 | 换全角 ｜ 保三段
- test_find_repo_root_walks_up: 向上命中 .agents/skills / 只有 .git 回退 / 皆无 SystemExit
- test_grep_matches_path_channel: --grep 仅靠相对路径也能命中
- test_show_frontmatter_name_beats_dirname: name 与目录名冲突时 frontmatter name 优先
- test_show_adds_trailing_newline: 原文不以换行结尾时 show 输出补一个换行
- test_frontmatter_quoted_flow_scalar: 单/双引号流标量内冒号与竖线不截断 (2e stdlib 解析)
- test_frontmatter_multiline_description_variants: 字面 |-/折叠 >- 多行 description 折叠一行 (2e)
- test_frontmatter_missing_fields_red_green: 缺 name / description 为空判红, 好件判绿 (2e)
- test_frontmatter_subset_table: 表驱动正例 —— 引号外行内注释、空值键缩进列表/映射跳过、
                                 |/|+/|2 块标量 chomp 与显式缩进、字面 #(F8/F15)
- test_frontmatter_subset_negative_table: 表驱动负例 —— 不闭合引号、孤立缩进、流式集合、坏块头(F8/F15)
- test_frontmatter_collect_comment_and_empty_key_boundaries: collect 端到端红绿: 合法注释/空值键/
                                 块标量判绿, 不闭合引号与孤立缩进判红(F8/F15)
"""

from __future__ import annotations

import importlib.util
import sys
import tomllib
import unittest
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[1]  # .commands/skills/scripts/ -> .commands/skills/
ROOT = PKG.parents[1]  # -> 仓库根

_SPEC = importlib.util.spec_from_file_location("skills_pkg_skills", PKG / "scripts" / "skills.py")
assert _SPEC is not None and _SPEC.loader is not None, "scripts/skills.py 不在了"
MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = MOD
_SPEC.loader.exec_module(MOD)

SYNTHETIC_NAMES = [f"synth-{i:02d}" for i in range(20)]


def _load_cfg() -> dict:
    return tomllib.loads((PKG / "config.toml").read_text(encoding="utf-8"))


def _write_skill(skills_dir: Path, dirname: str, body: str) -> Path:
    d = skills_dir / dirname
    d.mkdir(parents=True, exist_ok=True)
    md = d / "SKILL.md"
    md.write_text(body, encoding="utf-8", newline="\n")
    return md


def _good(name: str, desc: str = "示例描述") -> str:
    return f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n\n正文一行\n"


class ConfigTomlTest(unittest.TestCase):
    def test_pack_name_tier_and_when(self):
        cfg = _load_cfg()
        self.assertEqual(cfg["pack"]["name"], "skills")
        self.assertEqual(cfg["pack"]["tier"], 2)
        self.assertTrue(str(cfg["pack"].get("when", "")).strip(), "pack.when 为空")

    def test_tasks_keys_script_args_tier(self):
        cfg = _load_cfg()
        tasks = cfg.get("tasks", {})
        self.assertEqual(set(tasks), {"skills.list", "skills.show"})
        for tid, sub in (("skills.list", "list"), ("skills.show", "show")):
            task = tasks[tid]
            self.assertEqual(task.get("script"), "skills.py", f"{tid} script")
            self.assertEqual(task.get("args"), [sub], f"{tid} args")
            self.assertEqual(task.get("timeout"), 60, f"{tid} timeout")
            self.assertEqual(task.get("tier"), 2, f"{tid} tier")
            self.assertNotIn("family", task, f"{tid} 不应是族命令")
            when = str(task.get("when", "")).strip()
            self.assertTrue(when, f"{tid} when 为空")
            self.assertLessEqual(len(when), 80, f"{tid} when 超过 80 字符: {len(when)}")
            self.assertIn("信息类", str(task.get("note", "")), f"{tid} note 缺成功静默分类")

    def test_script_file_exists(self):
        self.assertTrue((PKG / "scripts" / "skills.py").is_file())
        self.assertTrue((PKG / "README.md").is_file())


def _seed_synthetic_20(tmp_path, descriptions=None):
    skills = tmp_path / ".agents" / "skills"
    for i, name in enumerate(SYNTHETIC_NAMES):
        desc = (descriptions or {}).get(name, f"合成技能 {i:02d} 描述")
        _write_skill(skills, name, _good(name, desc))
    return skills


def test_collect_synthetic_20(tmp_path):
    skills = _seed_synthetic_20(tmp_path)
    entries, errors = MOD.collect(tmp_path)
    assert errors == [], errors
    assert len(entries) == 20, f"应恰为顶层 20 个技能, 实际 {len(entries)}"
    assert [e["name"] for e in entries] == SYNTHETIC_NAMES
    for entry in entries:
        assert entry["description"].strip(), f"{entry['name']} 描述为空"
        assert "\n" not in entry["description"], f"{entry['name']} 描述未压成一行"
        assert entry["path"] == f".agents/skills/{entry['dirname']}/SKILL.md"
        assert Path(entry["dir"]).is_dir()


def test_render_synthetic_20_lines(tmp_path):
    _seed_synthetic_20(tmp_path, {SYNTHETIC_NAMES[7]: "长描述" + "字" * 766})
    entries, _ = MOD.collect(tmp_path)
    lines = MOD.render(entries)
    assert len(lines) == 20
    for line in lines:
        assert line.count(" | ") == 2, f"每行应是三段(name | desc | path): {line!r}"
    longest = max(len(e["description"]) for e in entries)
    assert longest == 769, f"最长 description 应保持全量(不截断), 实际 {longest}"


def test_grep_synthetic_subset(tmp_path):
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "alpha", _good("alpha", "测试用技能 alpha"))
    _write_skill(skills, "beta", _good("beta", "测试用技能 beta"))
    _write_skill(skills, "gamma", _good("gamma", "测试用技能 gamma"))
    _write_skill(skills, "grilling", _good("grilling", "GRILLING 决策技能"))
    entries, _ = MOD.collect(tmp_path)
    got = {line.split(" | ", 1)[0] for line in MOD.render(entries, "测试")}
    assert got == {"alpha", "beta", "gamma"}, got
    upper = {line.split(" | ", 1)[0] for line in MOD.render(entries, "GRILLING")}
    assert upper == {"grilling"}, upper
    assert MOD.render(entries, "zzz-no-such-keyword") == []


def test_dot_dir_nested_and_sync_toml_ignored(tmp_path):
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "alpha", _good("alpha"))
    # 点前缀目录: 没有 SKILL.md 也不该报错(跳过), 且 sync.toml 的排除表不影响扫描
    cfg_dir = skills / ".config"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "sync.toml").write_text('[exclude]\nnames = ["alpha"]\n', encoding="utf-8")
    # 嵌套子技能目录: 只扫一层, 不递归
    nested = skills / "alpha" / "nested"
    nested.mkdir(parents=True)
    (nested / "SKILL.md").write_text(_good("nested-skill"), encoding="utf-8")

    entries, errors = MOD.collect(tmp_path)
    assert errors == [], errors
    assert [e["name"] for e in entries] == ["alpha"]


def test_description_folded_one_line_not_truncated(tmp_path):
    skills = tmp_path / ".agents" / "skills"
    long_desc = "长" * 300
    body = f"---\nname: fold-me\ndescription: >\n  第一行\n  第二行\n\n  第三段 {long_desc}\n---\n正文\n"
    _write_skill(skills, "fold-me", body)
    entries, errors = MOD.collect(tmp_path)
    assert errors == []
    desc = entries[0]["description"]
    assert "\n" not in desc
    assert desc.startswith("第一行 第二行 第三段 长")
    assert desc.endswith(long_desc) and len(desc) >= 300
    line = MOD.render(entries)[0]
    assert line == f"fold-me | {desc} | .agents/skills/fold-me/SKILL.md"


def test_bom_and_pipe_sanitized(tmp_path):
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "bom-pipe", "\ufeff---\nname: bom-pipe\ndescription: 左 | 右\n---\n正文\n")
    entries, errors = MOD.collect(tmp_path)
    assert errors == []
    assert (entries[0]["name"], entries[0]["description"]) == ("bom-pipe", "左 ｜ 右")
    assert MOD.render(entries)[0].count(" | ") == 2


def test_bad_frontmatter_collect_errors(tmp_path):
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "no-close", "---\nname: no-close\ndescription: 缺闭合\n")
    _write_skill(skills, "bad-yaml", "---\nname: bad-yaml\ndescription: [unclosed flow\n---\n")
    _write_skill(skills, "no-name", "---\ndescription: 有描述没名字\n---\n")
    _write_skill(skills, "empty-desc", "---\nname: empty-desc\ndescription: ''\n---\n")
    _write_skill(skills, "no-frontmatter", "# 只有正文\n")
    _write_skill(skills, "list-fm", "---\n- a\n- b\n---\n")
    _write_skill(skills, "scalar-fm", "---\njust-a-scalar\n---\n")
    _write_skill(skills, "empty-fm", "---\n---\n")
    _write_skill(skills, "good-one", _good("good-one"))
    bare = skills / "no-skill-md"
    bare.mkdir(parents=True)

    entries, errors = MOD.collect(tmp_path)
    assert [e["name"] for e in entries] == ["good-one"], "坏文件不应拖垮好文件"
    joined = "\n".join(errors)
    for needle in ("no-close", "bad-yaml", "no-name", "empty-desc", "no-frontmatter", "no-skill-md", "list-fm"):
        assert needle in joined, f"错误汇总缺 {needle}: {errors}"
    assert "缺少 --- 包裹的 YAML frontmatter" in joined
    assert "frontmatter YAML 解析失败" in joined
    assert "frontmatter 不是 YAML 映射" in joined and joined.count("不是 YAML 映射") == 3
    assert "frontmatter 缺 name" in joined
    assert "frontmatter description 为空" in joined
    assert "缺少 SKILL.md" in joined
    assert len(errors) == 9


def test_missing_skills_dir_errors(tmp_path):
    entries, errors = MOD.collect(tmp_path)
    assert entries == []
    assert len(errors) == 1 and "技能目录不存在" in errors[0]


def test_find_repo_root_walks_up(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / ".agents" / "skills").mkdir(parents=True)
    deep = repo / "a" / "b"
    deep.mkdir(parents=True)
    assert MOD.find_repo_root(deep) == repo.resolve()
    git_only = tmp_path / "git-only"
    (git_only / ".git").mkdir(parents=True)
    (git_only / "sub").mkdir()
    # 宿主用户目录真有 ~/.agents/skills(本机实测), 退 .git 与找不到的分支须换探头名隔离
    monkeypatch.setattr(MOD, "SKILLS_DIR_REL", Path(".agents") / "zz-no-such-skills")
    assert MOD.find_repo_root(git_only / "sub") == git_only.resolve()
    bare = tmp_path / "bare" / "x"
    bare.mkdir(parents=True)
    with pytest.raises(SystemExit) as exc:
        MOD.find_repo_root(bare)
    assert "[STOP]" in str(exc.value)


def test_main_list_bad_frontmatter_returns_2(tmp_path, monkeypatch, capsys):
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "bad-a", "---\nname: bad-a\n")
    _write_skill(skills, "bad-b", "---\ndescription: 没名字\n---\n")
    _write_skill(skills, "good-one", _good("good-one"))
    monkeypatch.setattr(MOD, "find_repo_root", lambda start: tmp_path)
    rc = MOD.main(["list"])
    assert rc == 2
    captured = capsys.readouterr()
    assert captured.out == "", "有错时不列任何条目"
    assert "[STOP]" in captured.err and "bad-a" in captured.err and "bad-b" in captured.err
    assert "已拒绝列出" in captured.err


def test_main_list_ok_and_grep(tmp_path, monkeypatch, capsys):
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "alpha", _good("alpha", "甲描述"))
    _write_skill(skills, "beta", _good("beta", "乙描述含关键字"))
    monkeypatch.setattr(MOD, "find_repo_root", lambda start: tmp_path)

    assert MOD.main(["list"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        "alpha | 甲描述 | .agents/skills/alpha/SKILL.md",
        "beta | 乙描述含关键字 | .agents/skills/beta/SKILL.md",
    ]

    assert MOD.main(["list", "--grep", "关键字"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == ["beta | 乙描述含关键字 | .agents/skills/beta/SKILL.md"]

    assert MOD.main(["list", "--grep", "ALPHA"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == ["alpha | 甲描述 | .agents/skills/alpha/SKILL.md"]


def test_grep_matches_path_channel(tmp_path):
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "path-only-dir", _good("gamma", "无关描述"))
    entries, errors = MOD.collect(tmp_path)
    assert errors == []
    assert MOD.render(entries, "path-only") == ["gamma | 无关描述 | .agents/skills/path-only-dir/SKILL.md"]


def test_show_by_frontmatter_name(tmp_path, monkeypatch, capsys):
    skills = tmp_path / ".agents" / "skills"
    raw = _good("alpha", "甲描述")
    _write_skill(skills, "alpha", raw)
    monkeypatch.setattr(MOD, "find_repo_root", lambda start: tmp_path)

    assert MOD.main(["show", "alpha"]) == 0
    out = capsys.readouterr().out
    expected = (
        "# Skill: alpha\n"
        f"**Skill Root Directory:** {(skills / 'alpha').resolve()}\n"
        "\n"
        f"{raw}"
    )
    assert out == expected


def test_show_by_dirname_fallback(tmp_path, monkeypatch, capsys):
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "beta-dir", _good("beta-skill", "乙描述"))
    monkeypatch.setattr(MOD, "find_repo_root", lambda start: tmp_path)

    assert MOD.main(["show", "beta-dir"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Skill: beta-skill\n**Skill Root Directory:** ")
    assert f"{(skills / 'beta-dir').resolve()}\n" in out


def test_show_frontmatter_name_beats_dirname(tmp_path, monkeypatch, capsys):
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "dup-dir", _good("alpha"))
    _write_skill(skills, "alpha", _good("beta"))
    monkeypatch.setattr(MOD, "find_repo_root", lambda start: tmp_path)
    assert MOD.main(["show", "alpha"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Skill: alpha\n")
    assert str((skills / "dup-dir").resolve()) in out


def test_show_unknown_rc2_candidates(tmp_path, monkeypatch, capsys):
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "alpha", _good("alpha"))
    _write_skill(skills, "beta", _good("beta"))
    monkeypatch.setattr(MOD, "find_repo_root", lambda start: tmp_path)

    rc = MOD.main(["show", "alp"])
    assert rc == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "找不到技能: alp" in captured.err
    assert "近似候选" in captured.err and "alpha" in captured.err

    rc = MOD.main(["show", "zzzz-nothing"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "找不到技能: zzzz-nothing" in err
    assert "无近似候选" in err and "共 2 个可查技能" in err

    assert MOD.main(["show", "alpho"]) == 2
    assert "近似候选" in capsys.readouterr().err
    assert MOD.main(["show", "alpha-extra"]) == 2
    assert "近似候选: alpha" in capsys.readouterr().err
    for blank in ("", "  "):
        assert MOD.main(["show", blank]) == 2
        cap = capsys.readouterr()
        assert cap.out == "" and "需要一个技能名" in cap.err


def test_show_duplicate_rc2(tmp_path, monkeypatch, capsys):
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "dup-a", _good("dup"))
    _write_skill(skills, "dup-b", _good("dup"))
    monkeypatch.setattr(MOD, "find_repo_root", lambda start: tmp_path)

    rc = MOD.main(["show", "dup"])
    assert rc == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "技能名重复" in captured.err
    assert ".agents/skills/dup-a/SKILL.md" in captured.err
    assert ".agents/skills/dup-b/SKILL.md" in captured.err

    # 重名时按目录名仍可单查
    rc = MOD.main(["show", "dup-b"])
    assert rc == 0
    out = capsys.readouterr().out
    assert out.startswith("# Skill: dup\n")
    assert f"{(skills / 'dup-b').resolve()}" in out


def test_show_related_broken_dir_rc2(tmp_path, monkeypatch, capsys):
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "broken", "---\nname: broken\ndescription: 缺闭合\n")
    _write_skill(skills, "broken-extra", "---\nname: broken-extra\n")
    _write_skill(skills, "good-one", _good("good-one"))
    monkeypatch.setattr(MOD, "find_repo_root", lambda start: tmp_path)

    assert MOD.main(["show", "broken"]) == 2
    err = capsys.readouterr().err
    assert "找不到技能: broken" in err
    assert "该目录有条目损坏" in err and "broken" in err
    assert "broken-extra" not in err


def test_show_adds_trailing_newline(tmp_path, monkeypatch, capsys):
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "no-eol", "---\nname: no-eol\ndescription: 无尾换行\n---\n正文")
    monkeypatch.setattr(MOD, "find_repo_root", lambda start: tmp_path)
    assert MOD.main(["show", "no-eol"]) == 0
    out = capsys.readouterr().out
    assert out.endswith("\n") and not out.endswith("\n\n")


def test_show_matches_source(tmp_path, monkeypatch, capsys):
    skills = tmp_path / ".agents" / "skills"
    for name in ("alpha", "beta"):
        _write_skill(skills, name, _good(name, f"{name} 原文描述"))
    monkeypatch.setattr(MOD, "find_repo_root", lambda start: tmp_path)
    for name in ("alpha", "beta"):
        assert MOD.main(["show", name]) == 0
        out = capsys.readouterr().out
        raw = (skills / name / "SKILL.md").read_bytes().decode("utf-8")
        expected = (
            f"# Skill: {name}\n"
            f"**Skill Root Directory:** {(skills / name).resolve()}\n"
            "\n"
            f"{raw}"
        )
        if not expected.endswith("\n"):
            expected += "\n"
        assert out == expected, f"{name} show 输出与 SKILL.md 原文不一致"


def test_help_exits_zero(capsys):
    with pytest.raises(SystemExit) as exc:
        MOD.main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "list" in out and "show" in out


# ---------------------------------------------------------------- 2e stdlib frontmatter 三类用例


def test_frontmatter_quoted_flow_scalar(tmp_path):
    """单/双引号流标量: 引号内冒号与竖线不误切; 去引号后按三段行输出。"""
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "quoted-double", '---\nname: "quoted:name"\ndescription: "甲: 乙 | 丙"\n---\n正文\n')
    _write_skill(skills, "quoted-single", "---\nname: 'quoted-single'\ndescription: 'USE FOR: 甲, DO NOT USE FOR: 乙'\n---\n正文\n")
    entries, errors = MOD.collect(tmp_path)
    assert errors == [], errors
    by_name = {e["name"]: e["description"] for e in entries}
    assert by_name == {
        "quoted:name": "甲: 乙 ｜ 丙",
        "quoted-single": "USE FOR: 甲, DO NOT USE FOR: 乙",
    }


def test_frontmatter_multiline_description_variants(tmp_path):
    """多行 description: 字面块标量 |-/折叠块标量 >- 与空行分段都折叠成一行、不截断。"""
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "literal", "---\nname: literal\ndescription: |-\n  第一行: 甲\n  第二行 | 乙\n---\n正文\n")
    _write_skill(skills, "folded", "---\nname: folded\ndescription: >-\n  第一行\n  第二行\n\n  第三段\n---\n正文\n")
    entries, errors = MOD.collect(tmp_path)
    assert errors == [], errors
    by_name = {e["name"]: e["description"] for e in entries}
    assert by_name["literal"] == "第一行: 甲 第二行 ｜ 乙"
    assert by_name["folded"] == "第一行 第二行 第三段"


def test_frontmatter_missing_fields_red_green(tmp_path):
    """缺字段判红: 缺 name / description 为空逐条收集; 同批好件判绿不受拖累。"""
    skills = tmp_path / ".agents" / "skills"
    _write_skill(skills, "no-name", "---\ndescription: 只有描述\n---\n正文\n")
    _write_skill(skills, "empty-desc", "---\nname: empty-desc\ndescription: ''\n---\n正文\n")
    _write_skill(skills, "good", _good("good"))
    entries, errors = MOD.collect(tmp_path)
    assert [e["name"] for e in entries] == ["good"]
    assert len(errors) == 2
    assert any("frontmatter 缺 name" in e for e in errors)
    assert any("frontmatter description 为空" in e for e in errors)


# ---------------------------------------------------------------- F8/F15 frontmatter 边界与负例


FRONTMATTER_GOOD_CASES = [
    ("inline_comment_plain", "name: demo # note\ndescription: 说明 # 尾注\n",
     {"name": "demo", "description": "说明"}),
    ("inline_comment_quoted", 'name: "a # b" # note\ndescription: \'x # y\' # note\n',
     {"name": "a # b", "description": "x # y"}),
    ("inline_comment_hash_no_space", "name: a#b\n", {"name": "a#b"}),
    ("empty_key_comment_indented_list",
     "triggers: # note\n  - a\n  - b\nname: demo\ndescription: 说明\n",
     {"triggers": "", "name": "demo", "description": "说明"}),
    ("empty_key_indented_map", "meta:\n  # nested comment\n  k: v\nname: demo\n",
     {"meta": "", "name": "demo"}),
    ("block_clip", "description: |\n  第一行\n  第二行\nname: demo\n",
     {"description": "第一行\n第二行\n", "name": "demo"}),
    ("block_strip", "description: |-\n  第一行\n  第二行\nname: demo\n",
     {"description": "第一行\n第二行", "name": "demo"}),
    ("block_keep", "description: |+\n  第一行\n\nname: demo\n",
     {"description": "第一行\n\n", "name": "demo"}),
    ("block_explicit_indent", "description: |2\n    两格缩进\n  一行\nname: demo\n",
     {"description": "  两格缩进\n一行\n", "name": "demo"}),
    ("block_literal_hash", "description: |-\n  保留 # 字面\nname: demo\n",
     {"description": "保留 # 字面", "name": "demo"}),
    ("block_header_comment", "description: | # 注释\n  第一行\nname: demo\n",
     {"description": "第一行\n", "name": "demo"}),
    ("folded_keep", "description: >+\n  第一行\n  第二行\n\nname: demo\n",
     {"description": "第一行 第二行\n\n", "name": "demo"}),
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
    assert MOD._parse_yaml_subset(block) == want, label


@pytest.mark.parametrize("label,block", FRONTMATTER_BAD_CASES, ids=[c[0] for c in FRONTMATTER_BAD_CASES])
def test_frontmatter_subset_negative_table(label, block):
    """表驱动负例: 不闭合引号、孤立缩进、流式集合与坏块标量头一律 fail-closed。"""
    with pytest.raises(MOD._FrontmatterSyntaxError):
        MOD._parse_yaml_subset(block)


def test_frontmatter_collect_comment_and_empty_key_boundaries(tmp_path):
    """collect 端到端红绿: 合法注释/空值键/块标量判绿, 不闭合引号与孤立缩进判红。"""
    skills = tmp_path / ".agents" / "skills"
    _write_skill(
        skills, "commented",
        "---\nname: commented # 名称注释\ndescription: \"甲: 乙\" # 描述注释\n"
        "triggers: # 空值键注释\n  - a\n  - b\n---\n正文\n",
    )
    _write_skill(skills, "block", "---\nname: block\ndescription: |+\n  首行\n\n---\n正文\n")
    _write_skill(skills, "bad-quote", '---\nname: "unclosed\ndescription: x\n---\n正文\n')
    _write_skill(skills, "bad-indent", "---\nname: bad-indent\n  - orphan\ndescription: x\n---\n正文\n")
    entries, errors = MOD.collect(tmp_path)
    assert {e["name"]: e["description"] for e in entries} == {
        "commented": "甲: 乙",
        "block": "首行",
    }, errors
    assert len(errors) == 2, errors
    assert any("引号不闭合" in e for e in errors)
    assert any("缩进行没有所属顶层键" in e for e in errors)
