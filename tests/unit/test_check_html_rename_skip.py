"""check_html R100 纯重命名跳过纯函数单测 (只测字符串解析, 不跑 git、不依赖 vnu)。

背景: 提交闸门在 ship.commit 暂存之前跑, 提交前 `git restore --staged .` 后新路径在工作区是
未跟踪文件, 纯 rename 会把第三方语料 HTML 首次推进 v.Nu 增量面。R100 = git 判定新旧 blob 逐字
相同(内容零变化、仅路径平移), 这类新路径不应被当作本次新增而重判存量 error。本文件只钉
parse_r100_renamed_paths 的判定; git 取数(隔离临时索引)与 v.Nu 执行不在单测范围。

## 测试计划

- test_parse_r100_renamed_paths_excludes_r100_new_path: R100 行的末列新路径进入排除集(取新侧而非旧侧)
- test_parse_r100_renamed_paths_keeps_r090_modified_rename: R090 带修改的重命名不排除
- test_parse_r100_renamed_paths_keeps_add_and_modify: A/M 单路径状态不排除
- test_parse_r100_renamed_paths_empty_input: 空串与纯空白返回空集
- test_parse_r100_renamed_paths_mixed_statuses: 混合片段只收 R100 新路径, C100/D 不收
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_SCRIPTS = REPO_ROOT / ".agents" / "skills" / "memory-bank" / "scripts"
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

import check_html  # noqa: E402


def test_parse_r100_renamed_paths_excludes_r100_new_path() -> None:
    text = "R100\t.agents/skills/old/a.html\t.agents/ui-skills/new/a.html\n"
    assert check_html.parse_r100_renamed_paths(text) == {".agents/ui-skills/new/a.html"}


def test_parse_r100_renamed_paths_keeps_r090_modified_rename() -> None:
    text = "R090\told/b.html\tnew/b.html\n"
    assert check_html.parse_r100_renamed_paths(text) == set()


def test_parse_r100_renamed_paths_keeps_add_and_modify() -> None:
    text = "A\tnew/c.html\nM\td.html\n"
    assert check_html.parse_r100_renamed_paths(text) == set()


def test_parse_r100_renamed_paths_empty_input() -> None:
    assert check_html.parse_r100_renamed_paths("") == set()
    assert check_html.parse_r100_renamed_paths("   \n\t\n") == set()


def test_parse_r100_renamed_paths_mixed_statuses() -> None:
    text = "\n".join(
        [
            "R100\told/a.html\tnew/a.html",
            "R090\told/b.html\tnew/b.html",
            "A\tnew/c.html",
            "M\td.html",
            "D\told/e.html",
            "C100\told/f.html\tnew/f.html",
        ]
    )
    assert check_html.parse_r100_renamed_paths(text) == {"new/a.html"}
