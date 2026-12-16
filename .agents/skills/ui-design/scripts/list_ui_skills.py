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
import sys
from pathlib import Path

import yaml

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
            fm = yaml.safe_load(block)
        except yaml.YAMLError as exc:
            first = str(exc).splitlines()[0] if str(exc) else "YAML 解析失败"
            errors.append(f"{rel}: frontmatter YAML 解析失败: {first}")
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
