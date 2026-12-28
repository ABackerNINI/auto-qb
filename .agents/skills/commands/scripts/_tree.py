"""分级视图: 一次列出全部包与命令 —— 一级照常, 二级折成每包一行 id 索引(计划 26-12-06-2359 D3)。

沿革: 最早是"一级只出包 + 常显命令, 靠分层防臃肿"; 2026-09-29 改平铺, 理由是**每下钻一次 = 多一轮
引擎调用**, 而当时全树实测才 ~30 行, 平铺没有成本。到 2026-12 它已涨到 102 条 / 119 行, 这个前提不再
成立 —— 于是按 tier 分两级: 默认视图一级照常(带"何时用"), 二级每个包折成一行「二级 N 条: id …」;
`list --all` 或 `list <包路径>`(聚焦某子树)时全部展开成平铺的样子。

平铺的初衷不变: 一次 `list` 仍然看得到全部 id(二级以索引行的形式), 不逼调用方为了"知道有没有"而下钻;
隐藏不等于删除 —— 二级的 run / show 照常。

* = pin 标记(高频命令记号), 只能标在一级上(二级带 pin 在加载期 STOP); 仅作视觉锚点, 没有"浮到父级"行为。
"""

from __future__ import annotations

import sys
import unicodedata
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)  # 允许 `python scripts/run.py` 直接跑
_SAVED_PATH = list(sys.path)
if _HERE not in _SAVED_PATH:
    sys.path.insert(0, _HERE)
try:
    from _config import TIER1, ConfigError, Pack, Task, Tree  # noqa: E402
finally:
    sys.path[:] = _SAVED_PATH  # F-13: 临时插入, 导入结束即恢复

W_ID = 30
W_INDEX = 110  # 二级索引行按显示宽度折行的上限(中文占两列) —— 再宽在终端与会话捕获窗口里都会被硬折
STAR = "* "  # pin: 高频命令记号


def resolve(tree: Tree, path: str) -> Pack | None:
    """按 `a/b/c` 形式的路径在树里定位包; 找不到返回 None。"""
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    packs = tree.packs
    node: Pack | None = None
    for i, part in enumerate(parts):
        node = packs.get(part)
        if node is None:
            return None
        packs = node.subs
    return node


def render(tree: Tree, path: str | None = None, show_all: bool = False) -> str:
    """渲染命令清单。`path` 为空 = 全树; 给定 = 只看该子树(同样递归铺开)。

    `show_all` = 全展开开关: 默认(False)且看全树时二级折成索引行; 开关打开或给了 `path` 时,
    二级逐条展开成平铺的样子(聚焦某包的人就是要看这个包的全部命令)。
    """
    expand = show_all or bool(path)
    if not path:
        owner, subs = None, tree.packs
    else:
        owner = resolve(tree, path)
        if owner is None:
            raise ConfigError(f"[STOP] 找不到包: {path}(用 list 看有哪些包)")
        subs = owner.subs
    lines = [_pad("包 / 命令", W_ID + 2) + "何时用", "─" * 78]
    lines += _level(owner, subs, 0, expand)
    lines.append("")
    lines.append("聚焦某包: list <包>   ·   展开二级: list --all   ·   看单条: show <id>")
    return "\n".join(lines)


def _level(owner: Pack | None, subs: dict[str, Pack], indent: int, expand: bool) -> list[str]:
    """递归铺开: 本级命令在前, 子包(连带它们的子树)随后, 缩进体现从属。"""
    lines: list[str] = []
    if owner is not None:
        tasks = sorted(owner.tasks.values(), key=lambda t: t.id)
        shown = tasks if expand else [t for t in tasks if t.tier == TIER1]  # 折叠时只铺一级
        for task in shown:
            lines.append(_task_line(task, indent))
        folded = [] if expand else [t for t in tasks if t.tier != TIER1]  # 折叠时二级进索引行
        if folded:
            lines += _tier2_lines(folded, indent)
        if not tasks:
            lines.append(f"{' ' * indent}(本层没有命令 —— 在下级子包里)")
    for sub in subs.values():
        if not sub.enabled:
            continue
        lines.append(_pack_line(sub, indent))
        lines += _level(sub, sub.subs, indent + 2, expand)
    return lines


def _pad(text: str, width: int) -> str:
    """按**显示宽度**补齐（CJK 占两列, 否则中文行的列会错位）。"""
    wide = sum(1 for ch in text if unicodedata.east_asian_width(ch) in "WF")
    return text + " " * max(1, width - len(text) - wide)


def _width(text: str) -> int:
    """显示宽度: 东亚全宽 / 宽字符占两列, 其余占一列。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _task_line(task: Task, indent: int) -> str:
    # 只出 id 与"何时用" —— 命令本体与 note 留给 show, 否则列表会随命令数一起膨胀
    mark = STAR if task.pin else "  "
    return f"{' ' * indent}{mark}{_pad(task.id, W_ID)}{task.when}"


def _tier2_lines(tasks: list[Task], indent: int) -> list[str]:
    """二级索引: 一个包折成「二级 N 条: id id …」, 超过 W_INDEX 显示列就折行。

    id 之间只留空格、不带"何时用"(细节 `show <id>` 看) —— 这一行回答的是"有没有、叫什么",
    所以每个 id 都必须完整出现, 绝不为凑宽度截断。续行缩进到首行第一个 id 的列, 一眼能接上。
    """
    head = f"{' ' * indent}二级 {len(tasks)} 条: "
    pad = " " * _width(head)
    lines: list[str] = []
    cur, used = head, _width(head)
    for task in tasks:
        piece = task.id
        if used > _width(head) and used + 1 + _width(piece) > W_INDEX:
            lines.append(cur)
            cur, used = pad, _width(pad)
        elif used > _width(head):
            cur += " "
            used += 1
        cur += piece
        used += _width(piece)
    lines.append(cur)
    return lines


def _pack_line(pack: Pack, indent: int) -> str:
    return f"{' ' * indent}{_pad(pack.name + '/', W_ID + 2)}{pack.when}"
