#!/usr/bin/env python3
"""项目级技能目录检索: ``skills.list`` / ``skills.show`` (计划 26-12-27-0233, 拍板 D1-D9)。

小浣熊(Box-Agent 桌面端)没有项目级技能源, 看不到 ``.agents/skills/``; 本脚本把其它 harness 的
「目录 → 按需正文」两段式补到命令面:

- ``list``: 每行 ``name | description | 相对仓库根路径`` (description 空白折叠成一行, **不截断**);
  ``--grep`` 大小写不敏感, 联合匹配 name / description / path。
- ``show``: 先按 frontmatter ``name``、再按目录名精确匹配; 输出 ``# Skill: <name>`` +
  ``**Skill Root Directory:** <绝对目录>`` + 原样 ``SKILL.md`` 全文 (对齐小浣熊内置技能提示格式)。

只读、独立: 只扫 ``.agents/skills/*/SKILL.md`` 顶层 (跳过点前缀目录), 不读
``.agents/skills/.config/sync.toml``、不碰 ``scripts/sync_agent_skills.py``、不写全局目录。

fail-closed: frontmatter 缺失/坏/缺 name/description 为空 → 收集全部错误, stderr 汇总, rc=2;
``show`` 找不到或重名 → rc=2 并给近似候选 / 全部同名条目, 不猜。

脚本按自身路径向上定位仓库根 (找 ``.agents/skills``, 退而找 ``.git``), 任意 cwd 可跑;
根定位与 collect 抽成函数, 便于进程内 tmp_path 测试。
"""

from __future__ import annotations

import argparse
import difflib
import sys
from pathlib import Path

import yaml

SKILLS_DIR_REL = Path(".agents") / "skills"
SKILL_FILE = "SKILL.md"
# 提示格式与小浣熊内置技能一致 (D7)
HEADER_NAME = "# Skill: {name}"
HEADER_ROOT = "**Skill Root Directory:** {root}"


def find_repo_root(start: Path) -> Path:
    """从 ``start`` 向上找含 ``.agents/skills`` 的目录; 找不到退到含 ``.git`` 的目录。"""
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
    """空白折叠成一行; 竖线换全角 ｜, 保证 ``name | description | path`` 三段切得开。"""
    return " ".join(str(text or "").split()).replace("|", "｜")


def _parse_frontmatter(rel: str, text: str) -> tuple[str, str] | str:
    """解析一个 ``SKILL.md`` 的 frontmatter: 返回 ``(name, description)`` 或错误串。"""
    block = _frontmatter_block(text)
    if block is None:
        return f"{rel}: 缺少 --- 包裹的 YAML frontmatter"
    try:
        fm = yaml.safe_load(block)
    except yaml.YAMLError as exc:
        first = str(exc).splitlines()[0] if str(exc) else "YAML 解析失败"
        return f"{rel}: frontmatter YAML 解析失败: {first}"
    if not isinstance(fm, dict):
        return f"{rel}: frontmatter 不是 YAML 映射"
    name = str(fm.get("name") or "").strip()
    desc = _one_line(fm.get("description"))
    if not name:
        return f"{rel}: frontmatter 缺 name"
    if not desc:
        return f"{rel}: frontmatter description 为空"
    return name, desc


def _skill_dirs(skills_dir: Path) -> list[Path]:
    """顶层技能目录: 直接子目录, 跳过点前缀 (如 ``.config``); 不递归。"""
    return sorted(p for p in skills_dir.iterdir() if p.is_dir() and not p.name.startswith("."))


def collect(root: Path) -> tuple[list[dict[str, str]], list[str]]:
    """扫描 ``root/.agents/skills/*/SKILL.md`` 顶层, 返回 (条目, 错误列表)。

    条目键: ``name`` / ``description`` / ``path`` (相对路径) / ``dir`` (绝对目录) / ``dirname``。
    不按 name 去重 —— 重名由 ``show`` 判 rc=2, ``list`` 如实列两行。只扫一层 (非递归):
    嵌套在某个技能目录内部的子技能不列入 (与 ui-design.list 同口径)。
    """
    skills_dir = root / SKILLS_DIR_REL
    entries: list[dict[str, str]] = []
    errors: list[str] = []
    if not skills_dir.is_dir():
        errors.append(f"技能目录不存在: {skills_dir}")
        return entries, errors

    for skill_dir in _skill_dirs(skills_dir):
        skill_md = skill_dir / SKILL_FILE
        rel = skill_md.relative_to(root).as_posix()
        if not skill_md.is_file():
            errors.append(f"{rel}: 缺少 {SKILL_FILE}")
            continue
        text = skill_md.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
        parsed = _parse_frontmatter(rel, text)
        if isinstance(parsed, str):
            errors.append(parsed)
            continue
        name, desc = parsed
        entries.append(
            {
                "name": name,
                "description": desc,
                "path": rel,
                "dir": str(skill_dir.resolve()),
                "dirname": skill_dir.name,
            }
        )

    entries.sort(key=lambda e: (e["name"], e["path"]))
    return entries, errors


def render(entries: list[dict[str, str]], grep: str = "") -> list[str]:
    """按 ``--grep`` 联合过滤后渲染成 ``name | description | path`` 行。"""
    keyword = (grep or "").strip().lower()
    lines: list[str] = []
    for entry in entries:
        haystack = f"{entry['name']} {entry['description']} {entry['path']}".lower()
        if keyword and keyword not in haystack:
            continue
        lines.append(f"{entry['name']} | {entry['description']} | {entry['path']}")
    return lines


def find_skill(entries: list[dict[str, str]], query: str) -> tuple[dict[str, str] | None, list[dict[str, str]]]:
    """先按 frontmatter ``name`` 精确匹配; 零命中再按目录名精确匹配。

    返回 ``(唯一命中 | None, 全部命中)``: 唯一命中才返回条目; 多命中 (重名) 交给调用方报 rc=2。
    """
    q = query.strip()
    hits = [e for e in entries if e["name"] == q]
    if not hits:
        hits = [e for e in entries if e["dirname"] == q]
    if len(hits) == 1:
        return hits[0], hits
    return None, hits


def _near_candidates(entries: list[dict[str, str]], query: str, limit: int = 5) -> list[str]:
    """近似候选: 大小写不敏感子串 (双向) + difflib 近似名, 同时看 name 与目录名。"""
    q = query.strip().lower()
    if not q:
        return []
    pool: list[str] = []
    for entry in entries:
        for value in (entry["name"], entry["dirname"]):
            if value not in pool:
                pool.append(value)
    hits: list[str] = [v for v in pool if q in v.lower() or v.lower() in q]
    lower_map = {v.lower(): v for v in pool}
    for near in difflib.get_close_matches(q, list(lower_map), n=limit, cutoff=0.5):
        value = lower_map[near]
        if value not in hits:
            hits.append(value)
    return hits[:limit]


def _related_errors(errors: list[str], query: str) -> list[str]:
    """错误串以相对路径开头 (``.../<目录名>/SKILL.md: ...``); 过滤出目录名等于查询的那些。"""
    q = query.strip()
    if not q:
        return []
    out: list[str] = []
    for err in errors:
        head = err.split(":", 1)[0]
        if f"/{q}/" in head:
            out.append(err)
    return out


def _cmd_list(root: Path, grep: str) -> int:
    entries, errors = collect(root)
    if errors:
        for err in errors:
            print(f"[STOP] {err}", file=sys.stderr)
        print(f"共 {len(errors)} 个技能 frontmatter 有问题, 已拒绝列出", file=sys.stderr)
        return 2
    for line in render(entries, grep):
        print(line)
    return 0


def _cmd_show(root: Path, query: str) -> int:
    entries, errors = collect(root)
    if not query.strip():
        print("[STOP] skills.show 需要一个技能名 (frontmatter name 或目录名)", file=sys.stderr)
        return 2
    entry, hits = find_skill(entries, query)
    if entry is not None:
        text = (Path(entry["dir"]) / SKILL_FILE).read_bytes().decode("utf-8", errors="replace")
        out = f"{HEADER_NAME.format(name=entry['name'])}\n{HEADER_ROOT.format(root=entry['dir'])}\n\n{text}"
        if not out.endswith("\n"):
            out += "\n"
        sys.stdout.write(out)
        return 0

    if len(hits) > 1:
        print(f"[STOP] 技能名重复, 不自动选: {query.strip()}", file=sys.stderr)
        for hit in hits:
            print(f"[STOP]   {hit['path']} (目录名 {hit['dirname']})", file=sys.stderr)
        print("[STOP] 要哪一条就按目录名查: commands run skills.show -- <目录名>", file=sys.stderr)
        return 2

    print(f"[STOP] 找不到技能: {query.strip()}", file=sys.stderr)
    for err in _related_errors(errors, query):
        print(f"[STOP] 该目录有条目损坏: {err}", file=sys.stderr)
    cands = _near_candidates(entries, query)
    if cands:
        print(f"[STOP] 近似候选: {' / '.join(cands)}", file=sys.stderr)
    else:
        print(f"[STOP] 无近似候选; 共 {len(entries)} 个可查技能, 先 commands run skills.list 看全部", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="skills", description="项目级技能目录检索: 列 .agents/skills 清单 / 按名读 SKILL.md 全文")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_list = sub.add_parser("list", help="列出 .agents/skills 顶层技能: name | description | 相对路径")
    p_list.add_argument("--grep", default="", help="大小写不敏感, 联合匹配技能名 / 描述 / 相对路径")
    p_show = sub.add_parser("show", help="按 frontmatter name 或目录名精确匹配, 输出标题 + 技能目录 + 原样 SKILL.md 全文")
    p_show.add_argument("name", help="技能名 (frontmatter name 或目录名)")
    args = parser.parse_args(argv)

    root = find_repo_root(Path(__file__).resolve().parent)
    if args.cmd == "list":
        return _cmd_list(root, args.grep)
    return _cmd_show(root, args.name)


if __name__ == "__main__":
    raise SystemExit(main())
