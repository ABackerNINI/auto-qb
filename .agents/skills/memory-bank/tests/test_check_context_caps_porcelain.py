"""check_context_caps porcelain 改动集解析单测 (自 tests/unit/test_legacy_review4_scripts.py 迁入)。

`git status --porcelain` 的 rename 行(`R  old -> new`)必须按状态位分流、以 " -> " 拆开,
新旧两侧路径都进改动集; changed_files() 走 `git -c core.quotePath=false status --porcelain`。
进程内加载 skill 的 scripts/check_context_caps.py, 不碰宿主仓库。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

from kb_test_support import SKILL_SCRIPTS

_SPEC = importlib.util.spec_from_file_location("check_context_caps", SKILL_SCRIPTS / "check_context_caps.py")
mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mod)


def test_porcelain_rename_paths_both_sides_in_changed_set():
    """rename 行(`R  old -> new`)拆开、两侧路径都入改动集; `RM`(暂存改名+工作区又改)同款。"""
    text = (
        "R  AGENTS.md -> docs/AGENTS.md\n"
        "RM README.md -> memory-bank/README.md\n"
        " M scripts/check_context_caps.py\n"
    )
    paths = mod.porcelain_paths(text)
    assert "AGENTS.md" in paths, f"rename 旧路径必须在改动集: {sorted(paths)}"
    assert "docs/AGENTS.md" in paths, f"rename 新路径必须在改动集: {sorted(paths)}"
    assert "README.md" in paths and "memory-bank/README.md" in paths, f"RM 行同样两侧入集: {sorted(paths)}"
    assert "scripts/check_context_caps.py" in paths, "普通 M 行不受影响"
    assert not any(" -> " in p for p in paths), f"改动集里不得残留整串 rename 行: {sorted(paths)}"


def test_porcelain_scored_rename_still_parsed():
    """带评分形态 `R90 old -> new`(常规 porcelain v1 不出评分, 防御性兼容)同样两侧入集。"""
    for line in ("R90 AGENTS.md -> docs/AGENTS.md\n", "R100 AGENTS.md -> docs/AGENTS.md\n"):
        paths = mod.porcelain_paths(line)
        assert paths == {"AGENTS.md", "docs/AGENTS.md"}, f"{line!r} 两侧路径都必须入集: {sorted(paths)}"


def test_porcelain_plain_rows_unchanged():
    """普通 M / MM / A / D / ?? / !! 行为不回归; 首行行首空格不被吃(整段 strip 的旧漏检钉住)。"""
    text = (
        " M AGENTS.md\n"
        "M  src/auto_qb/cli.py\n"
        "MM src/auto_qb/config.py\n"
        "A  docs/new.md\n"
        "D  docs/old.md\n"
        "?? scripts/scratch.py\n"
        "!! ignored.log\n"
    )
    assert mod.porcelain_paths(text) == {
        "AGENTS.md",  # 行首空格必须保住路径起点: 整段 strip 的错位解析会得到 "GENTS.md"
        "src/auto_qb/cli.py",
        "src/auto_qb/config.py",
        "docs/new.md",
        "docs/old.md",
        "scripts/scratch.py",
        "ignored.log",
    }


def test_porcelain_modified_path_with_arrow_not_split():
    """非 rename 行(状态位无 R/C)即使路径里含 " -> " 也整串保留 -- 分流按状态位, 不按 " -> "。"""
    text = " M a -> b.md\n?? weird -> name.md\nA  x -> y.md\n"
    assert mod.porcelain_paths(text) == {"a -> b.md", "weird -> name.md", "x -> y.md"}


def test_porcelain_blank_and_short_lines_ignored():
    """空文本 / 空行 / 纯空白行返回空集, 不产伪路径。"""
    assert mod.porcelain_paths("") == set()
    assert mod.porcelain_paths("\n\n") == set()
    assert mod.porcelain_paths("   \n\t\n") == set()


def test_porcelain_paths_red_on_whole_string_regression():
    """**红验**: 旧实现(整行 line[3:] 整串塞入)下 rename 两侧路径都不在集合里。

    把旧实现逐字内联重放, 断言它确实骗过「两侧路径入集」这一判据 -- 证明上面的
    rename 用例不是恒绿: 生产实现一旦回潮成整串塞入, 本文件的 rename 用例立刻全红。
    """
    text = "R  AGENTS.md -> docs/AGENTS.md\n"
    old_impl = {line[3:].strip() for line in text.splitlines() if line.strip()}  # 旧实现逐字重放
    new_impl = mod.porcelain_paths(text)
    # 新实现: 两侧都入集
    assert "AGENTS.md" in new_impl and "docs/AGENTS.md" in new_impl
    # 旧实现: 两侧都不在, 只塞进整串 -- 这就是回潮时的红面
    assert old_impl == {"AGENTS.md -> docs/AGENTS.md"}
    assert "AGENTS.md" not in old_impl and "docs/AGENTS.md" not in old_impl


# ------------------------------------------- issue 26-11-07-1216: quotePath 引号路径漏检
def test_changed_files_disables_quote_path(monkeypatch):
    """issue 26-11-07-1216: changed_files() 必须走 `git -c core.quotePath=false status --porcelain`。

    非 ASCII 路径在 git 默认 core.quotePath=true 下按 C 风格八进制转义输出(`R  "\\346..." ->
    ...`), 转义串对不上真实路径, 「改动命中」判定静默漏检 -- 与改动前整串入集同结果, 无回归。
    修法是单点改 git 调用(解析侧不 unquote, 复刻 C 转义规则易漂移), 所以:
    wire 面 -- monkeypatched subprocess 钉死命令行逐字形态(回潮成旧形态立刻红);
    机制红验 -- 默认配置下 git 真实输出的转义形态穿过解析面, 真实路径不在集合。

    不真弹 git: sidefx 台账把 POPEN 记越界, 白名单不放行 git -- subprocess 全程 monkeypatch。
    """
    calls = []

    def _recording_run(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(mod.subprocess, "run", _recording_run)
    mod.changed_files()
    assert calls == [["git", "-c", "core.quotePath=false", "status", "--porcelain"]], \
        f"命令行必须逐字带 -c core.quotePath=false: {calls}"

    # 机制红验: git 默认配置(core.quotePath=true)下, `git mv docs/旧文档.md docs/新位置.md`
    # 的 rename 行真实输出形态(八进制转义照实构造) -- 穿过解析面后两侧真实路径都不在集合,
    # 这就是「改动命中」判定静默漏检的机制面; 命令行回潮丢 -c 时 changed_files 就产出这种文本
    escaped_text = (
        'R  "docs/\\346\\227\\247\\346\\226\\207\\346\\241\\243.md" -> "docs/\\346\\226\\260\\344\\275\\215\\347\\275\\256.md"\n'
    )
    parsed = mod.porcelain_paths(escaped_text)
    assert parsed and all(("\\" in p or '"' in p) for p in parsed), \
        f"转义形态穿过解析面必须残留转义串(证明判据不是恒绿): {sorted(parsed)}"
    assert "docs/旧文档.md" not in parsed and "docs/新位置.md" not in parsed, \
        f"quotePath 未关时真实路径静默漏检(与 issue 自述一致): {sorted(parsed)}"
