"""ui-design 索引脚本的输出契约守卫 (计划 26-12-15-1432 D11)。

被测: .agents/skills/ui-design/scripts/list_ui_skills.py —— 扫 .agents/ui-skills/*/SKILL.md 顶层,
输出 ``name | 一行描述 | 相对路径``; --grep 大小写不敏感联合匹配 name/description/path;
frontmatter 坏/缺一律非静默(收集为 errors, main 返回 2)。进程内 import 调 collect/render/main,
不起子进程。

## 测试计划
- test_lists_all_eight_ui_skills: 真实仓库扫出顶层 8 个技能, 8 条不漏且字段完整
- test_name_matches_directory: 每条 name 与其所在目录名一致
- test_grep_hit_and_miss: --grep 大小写不敏感命中(theme 恰 1 行 / frontend 2 行), 无命中为空
- test_bad_frontmatter_not_silent: 坏/缺 frontmatter 收集为错误且 main 返回 2 并在 stderr 给 [STOP]
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = ROOT / ".agents" / "ui-skills"
_SCRIPT = ROOT / ".agents" / "skills" / "ui-design" / "scripts" / "list_ui_skills.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("ui_design_list_ui_skills_guard", _SCRIPT)
    assert spec is not None and spec.loader is not None, f"找不到被测脚本: {_SCRIPT}"
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


MOD = _load_module()


def test_lists_all_eight_ui_skills():
    entries, errors = MOD.collect(ROOT)
    assert errors == [], errors
    dirs = sorted(p.name for p in SKILLS_DIR.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())
    assert len(dirs) == 8, f"顶层技能目录应恰 8 个, 实际 {dirs}"
    assert [e["name"] for e in entries] == dirs
    for entry in entries:
        assert entry["description"].strip(), f"{entry['name']} 描述为空"
        assert "\n" not in entry["description"], f"{entry['name']} 描述未压成一行"
        assert entry["path"] == f".agents/ui-skills/{entry['name']}/SKILL.md"
    assert len(MOD.render(entries)) == 8


def test_name_matches_directory():
    entries, errors = MOD.collect(ROOT)
    assert errors == []
    for entry in entries:
        assert entry["name"] == Path(entry["path"]).parent.name


def test_grep_hit_and_miss():
    entries, _ = MOD.collect(ROOT)
    for keyword in ("theme", "THEME"):
        lines = MOD.render(entries, keyword)
        assert len(lines) == 1, f"grep {keyword!r} 应恰 1 行, 实际 {lines}"
        assert lines[0].startswith("theme-factory |")
    frontend = {line.split(" | ", 1)[0] for line in MOD.render(entries, "frontend")}
    assert frontend == {"frontend-design", "frontend-page-design"}, frontend
    assert MOD.render(entries, "zzz-no-such-keyword") == []


def test_bad_frontmatter_not_silent(tmp_path, monkeypatch, capsys):
    skills = tmp_path / ".agents" / "ui-skills"
    bad = skills / "bad-no-close"
    bad.mkdir(parents=True)
    (bad / "SKILL.md").write_text("---\nname: bad-no-close\ndescription: x\n", encoding="utf-8")
    good = skills / "good-one"
    good.mkdir(parents=True)
    (good / "SKILL.md").write_text("---\nname: good-one\ndescription: 正常技能\n---\n", encoding="utf-8")

    entries, errors = MOD.collect(tmp_path)
    assert [e["name"] for e in entries] == ["good-one"], "坏文件不应拖垮好文件"
    assert any("bad-no-close" in err for err in errors), errors

    monkeypatch.setattr(MOD, "find_repo_root", lambda start: tmp_path)
    assert MOD.main([]) == 2
    err = capsys.readouterr().err
    assert "[STOP]" in err and "bad-no-close" in err