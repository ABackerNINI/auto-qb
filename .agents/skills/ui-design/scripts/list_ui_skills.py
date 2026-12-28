#!/usr/bin/env python3
"""列出 .agents/ui-skills 下的 UI 设计专项技能(供 ui-design 入口技能检索)。

每行输出: ``name | 一行描述 | 相对仓库根路径``。``--grep`` 大小写不敏感,
联合匹配 name / description / path。frontmatter 缺失或损坏一律非零退出并在
stderr 汇总全部错误(fail-closed), 不静默跳过; 只扫顶层 ``*/SKILL.md``(非递归)。

脚本按自身路径向上定位仓库根(找 ``.agents/ui-skills``, 退而找 ``.git``),
任意 cwd 可跑; 不新增 ``--root`` CLI, 根定位逻辑抽成 :func:`find_repo_root`
与 :func:`collect` 便于进程内 tmp_path 测试。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SKILLS_DIR_REL = Path(".agents") / "ui-skills"
SKILL_FILE = "SKILL.md"


def find_repo_root(start: Path) -> Path:
    """从 ``start`` 向上找含 ``.agents/ui-skills`` 的目录; 找不到退到含 ``.git`` 的目录。"""
    cur = start.resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / SKILLS_DIR_REL).is_dir():
            return candidate
    for candidate in (cur, *cur.parents):
        if (candidate / ".git").exists():
            return candidate
    raise SystemExit(f"[STOP] 找不到仓库根(向上无 {SKILLS_DIR_REL} 也无 .git): {start}")


def _frontmatter_block(text: str) -> str | None:
    """取首个 ``---`` 与下一个 ``---`` 之间的 YAML 块; 缺闭合返回 None。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return "\n".join(lines[1:i])
    return None


def _one_line(text: object) -> str:
    return " ".join(str(text or "").split())


class _FrontmatterSyntaxError(ValueError):
    """frontmatter 不符合 stdlib 解析器支持的 YAML 子集。"""


_KEY_LINE = re.compile(r"^([A-Za-z0-9_-]+):(?:\s+(.*))?$")
_BLOCK_HEADER = re.compile(r"[|>](?:[+-]?[1-9]?|[1-9]?[+-]?)")


def _strip_inline_comment(line: str) -> str:
    """剥离引号外的 ``' #...'`` 行内注释; 引号内的 # 原样保留。"""
    quote = ""
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\" and quote == '"' and i + 1 < len(line):
                i += 2
                continue
            if ch == quote:
                if quote == "'" and i + 1 < len(line) and line[i + 1] == "'":
                    i += 2
                    continue
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i].rstrip()
        i += 1
    return line.rstrip()


def _block_scalar(body: list[str], style: str, chomp: str) -> str:
    """按 YAML chomp 口径收尾: clip 留一个换行, strip 全去, keep 保留尾部所有空行。"""
    core = list(body)
    trailing = 0
    while core and core[-1] == "":
        core.pop()
        trailing += 1
    if style == "|":
        text = "\n".join(core)
    else:
        parts: list[str] = []
        prev_blank = False
        for k, ln in enumerate(core):
            if ln == "":
                parts.append("\n")
                prev_blank = True
            elif k == 0 or prev_blank:
                parts.append(ln)
                prev_blank = False
            else:
                parts.append(" " + ln)
        text = "".join(parts)
    if text:
        if chomp == "keep":
            text += "\n" * (trailing + 1)
        elif chomp != "strip":
            text += "\n"
    return text


def _parse_yaml_subset(block: str) -> dict[str, str] | None:
    """stdlib 解析 frontmatter 的 YAML 子集: 顶层标量与 ``|`` / ``>`` 块标量。

    支持: 无引号/单引号/双引号流标量(引号内冒号不误切)、引号外行内注释、
    ``|``/``>`` 块标量(含 ``-``/``+`` 裁剪、显式缩进与字面 ``#``)、空值键下的缩进列表(跳过)。
    不支持流式集合/锚点/多行引号续行 —— 抛 ``_FrontmatterSyntaxError`` 交调用方 fail-closed。
    整块没有顶层 ``key:`` 行时返回 None(不是映射)。
    """
    raw_lines = block.splitlines()
    if not any(_KEY_LINE.match(_strip_inline_comment(ln)) for ln in raw_lines):
        return None
    out: dict[str, str] = {}
    i = 0
    while i < len(raw_lines):
        raw = _strip_inline_comment(raw_lines[i])
        if not raw.strip() or raw.lstrip().startswith("#"):
            i += 1
            continue
        if raw[0].isspace():
            raise _FrontmatterSyntaxError("缩进行没有所属顶层键")
        m = _KEY_LINE.match(raw)
        if not m:
            raise _FrontmatterSyntaxError(f"无法解析的 frontmatter 行: {raw[:60]}")
        key, val = m.group(1), (m.group(2) or "").strip()
        i += 1
        if val and val[0] in ("|", ">"):
            header = val
            if not _BLOCK_HEADER.fullmatch(header):
                raise _FrontmatterSyntaxError(f"块标量头非法: {header}")
            style = header[0]
            chomp = "strip" if "-" in header else ("keep" if "+" in header else "clip")
            digit = re.search(r"[1-9]", header)
            indent = int(digit.group()) if digit else None
            body: list[str] = []
            while i < len(raw_lines):
                ln = raw_lines[i]
                if not ln.strip():
                    body.append("")
                    i += 1
                    continue
                cur = len(ln) - len(ln.lstrip(" "))
                if indent is None:
                    if cur == 0:
                        break
                    indent = cur
                if cur < indent:
                    break
                body.append(ln[indent:])
                i += 1
            out[key] = _block_scalar(body, style, chomp)
            continue
        if val.startswith(("[", "{")):
            raise _FrontmatterSyntaxError(f"不支持流式 YAML 集合: {val[:60]}")
        if val and val[0] in ("'", '"'):
            quote = val[0]
            if len(val) < 2 or not val.endswith(quote):
                raise _FrontmatterSyntaxError(f"引号不闭合: {val[:60]}")
            inner = val[1:-1]
            inner = re.sub(r'\\(["\\])', r"\1", inner) if quote == '"' else inner.replace("''", "'")
            out[key] = inner
            continue
        out[key] = val
        if not val:
            # 空值键下的缩进列表/映射(如 triggers: # 注释)不参与 name/description, 整段跳过
            while i < len(raw_lines):
                probe = raw_lines[i]
                if not probe.strip() or probe[0].isspace():
                    i += 1
                else:
                    break
    return out


def collect(root: Path) -> tuple[list[dict[str, str]], list[str]]:
    """扫描 ``root/.agents/ui-skills/*/SKILL.md`` 顶层, 返回 (条目, 错误列表)。

    只扫一层(非递归): 嵌套在某个技能目录内部的子技能不列入。错误逐条收集,
    不因为一个坏文件中断整批扫描(fail-closed 体现在调用方据 errors 非零退出)。
    """
    skills_dir = root / SKILLS_DIR_REL
    entries: list[dict[str, str]] = []
    errors: list[str] = []
    if not skills_dir.is_dir():
        errors.append(f"技能目录不存在: {skills_dir}")
        return entries, errors

    for skill_dir in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
        skill_md = skill_dir / SKILL_FILE
        rel = skill_md.relative_to(root).as_posix()
        if not skill_md.is_file():
            errors.append(f"{rel}: 缺少 {SKILL_FILE}")
            continue
        text = skill_md.read_text(encoding="utf-8", errors="replace")
        block = _frontmatter_block(text)
        if block is None:
            errors.append(f"{rel}: 缺少 --- 包裹的 YAML frontmatter")
            continue
        try:
            fm = _parse_yaml_subset(block)
        except _FrontmatterSyntaxError as exc:
            errors.append(f"{rel}: frontmatter YAML 解析失败: {exc}")
            continue
        if not isinstance(fm, dict):
            errors.append(f"{rel}: frontmatter 不是 YAML 映射")
            continue
        name = str(fm.get("name") or "").strip()
        desc = _one_line(fm.get("description"))
        if not name:
            errors.append(f"{rel}: frontmatter 缺 name")
            continue
        if not desc:
            errors.append(f"{rel}: frontmatter description 为空")
            continue
        entries.append({"name": name, "description": desc, "path": rel})

    # 按 name 去重(同名保留首个)并排序, 保证输出稳定。
    deduped: dict[str, dict[str, str]] = {}
    for entry in entries:
        deduped.setdefault(entry["name"], entry)
    return sorted(deduped.values(), key=lambda e: e["name"]), errors


def render(entries: list[dict[str, str]], grep: str = "") -> list[str]:
    """按 ``--grep`` 联合过滤后渲染成 ``name | desc | path`` 行。"""
    keyword = (grep or "").strip().lower()
    lines: list[str] = []
    for entry in entries:
        haystack = f"{entry['name']} {entry['description']} {entry['path']}".lower()
        if keyword and keyword not in haystack:
            continue
        lines.append(f"{entry['name']} | {entry['description']} | {entry['path']}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="列出 .agents/ui-skills 下的 UI 设计专项技能")
    parser.add_argument(
        "--grep",
        default="",
        help="大小写不敏感, 联合匹配技能名 / 描述 / 相对路径",
    )
    args = parser.parse_args(argv)

    root = find_repo_root(Path(__file__).resolve().parent)
    entries, errors = collect(root)
    if errors:
        for err in errors:
            print(f"[STOP] {err}", file=sys.stderr)
        print(f"共 {len(errors)} 个技能 frontmatter 有问题, 已拒绝列出", file=sys.stderr)
        return 2

    for line in render(entries, args.grep):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
