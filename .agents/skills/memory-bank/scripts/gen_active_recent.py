"""kb.active 现算滚动视图 (P2, 计划 26-12-01-2202 I6 / D24) —— 零写入的近期变更时间流。

不再建 active-context 实体切片: 存量切片冻结只读, 新状态只从机器区事实现算。每次命令扫三处:
    task YAML       : `events[]` 每条一条记录 + 当前 `status` 一条 (**Done 一样入流**, 新 bug 常
                      从刚关闭的改动里发现); 无事件时用文件名日期作为当前状态的排序键。
    plan/issue HTML : 状态时间戳 (`doc-updated` / `issue-stamp` meta, issue 取状态变更日志末行)。
    冻结存量切片    : `<mb>/active-context/YY-MM-DD-HHMM-<slug>.md` 的 `> 最后活动:` / `> 摘要:`
                      (缺最后活动回退创建时间; 存在但格式坏 → --check 报红)。

用法 (从仓库根; `<skill-dir>` = 加载 memory-bank skill 时它实际所在的目录):
    python <skill-dir>/scripts/gen_active_recent.py                   默认按字节预算取最近 K 条
    python <skill-dir>/scripts/gen_active_recent.py -n 5 / --all      改条数 / 全量 (只放宽展示, **不落盘**)
    python <skill-dir>/scripts/gen_active_recent.py --check           只校验存量切片结构 (闸门 / 守卫用)
    python <skill-dir>/scripts/gen_active_recent.py --stale-days 14   改陈旧阈值

设计约束 (想加回写盘前先重读):

1. **任何模式零写入** —— 没有 `_recent.md`, `--all` / `-n` 只改展示, 不建/不抬切片。缓存会过期:
   一个看着可读、实际是上次运行快照的文件, 比「没跑脚本」更危险 (后者一眼看得出)。
2. **默认按字节预算取最近 K 条** —— 全量输出曾撞 AI 工具壳 30,000 字节内联上限, 落盘预览乱码
   (kb.pit show console-encoding-python-utf-8-text-true-locale)。预算内取时间流前缀, 总数 / 省略数 / Done 数进页脚不丢事实。
3. **存量切片只读** —— 文件名前缀仍是 `YY-MM-DD-HHMM` (定宽保证字典序 == 时间序); 老切片按 slug 复用
   阅读即可, 不因本命令产生第二个写点。
4. **active-context 不含长青职能** —— 定案口径 / 下一步 / 待走查 / 归档各有归属 (根 AGENTS.md ·
   conventions/ · pitfalls/ · architecture/ · projectbrief.md · tasks/), 这里只承载会话滚动状态。
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import task_yaml  # noqa: E402  (机器区事件/状态读面单点)
import timekit  # noqa: E402  (时间戳格式单点)
from _common import (  # noqa: E402
    LAST_ACTIVE_RE,
    SLICE_COUNT_LIMIT,
    SLICE_COUNT_TARGET,
    SLICE_COUNT_TARGET_MIN,
    SLICE_DIR,
    SLICE_FILE_RE,
    STALE_DAYS_VOLATILE,
    SUMMARY_RE,
    TITLE_RE,
    cap_of,
    find_root,
    gen_cmd,
    html_meta,
    rel_posix,
    resolve_mb_dir,
)

# 会话切片属 volatile 层 —— 陈旧阈值 = 会话级 (`_common.STALE_DAYS_VOLATILE`)。
# 其它层的阈值 (reference 90 天 / plan·report 不审) 由 nav_data.py 消费同名单点。
DEFAULT_STALE_DAYS = STALE_DAYS_VOLATILE

# 默认字节预算 (按 UTF-8 编码后计): AI 工具壳 (ZCode Bash) 内联上限 30,000 字节, 超限全量落盘 +
# 只回 2,000 字符预览, 截断点切进多字节字符时预览整段乱码 (kb.pit show console-encoding-python-utf-8-text-true-locale
# 2026-10-02 变体, 实测 kb.active 51KB 中招)。预算留 ~1/3 余量给 stderr 债务清单与增长;
# 要全量走 --all (接受落盘, 读 *-stdout.log 即原文)。
DEFAULT_BYTE_BUDGET = 20000

# 文件名前缀 `YY-MM-DD-HHMM` → 创建时间
_CREATED_RE = re.compile(r"^(\d{2})-(\d{2})-(\d{2})-(\d{2})(\d{2})")

# 文件内「最后活动」字段的值 `YYYY-MM-DD HH:MM`
_ACTIVE_FMT = "%Y-%m-%d %H:%M"

# HTML 状态戳 / 机器区事件时间的解析格式 (都用 timekit 的单点格式, 不另造口径)。
_STAMP_FORMATS = ("%y-%m-%d-%H%M", timekit.TIME_FMT, "%Y-%m-%d", "%y-%m-%d")
# task 档案文件名前缀 `YY-MM-DD-HHMM-<topic>.yaml` (26-12-03 D2 起统一到分);
# 兼容残留的 date-only 旧名 (HHMM 组缺失 → 时分回落 00:00), 排序键不再丢精度。
_TASK_DATE_RE = re.compile(r"^(\d{2})-(\d{2})-(\d{2})(?:-(\d{2})(\d{2}))?")
# issue 状态变更日志是自由文本 li: `YYYY-MM-DD [HH:MM] — <任意描述>，状态 <strong>A → B</strong>...`
# 先按 li 取时间 + 正文, 再剥 HTML 标签, 最后按「状态 ... → ...」取多词状态 (In Progress → Done)。
_ISSUE_LOG_LI_RE = re.compile(r"<li>\s*(\d{4}-\d{2}-\d{2})(?:\s+(\d{2}:\d{2}))?\s*[—–-]\s*(.*?)\s*</li>", re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_STATUS_ARROW_RE = re.compile(r"状态\s*([^→\n]+?)\s*→\s*([^。；;，,（(\n]+)")


def _utf8_stdout() -> None:
    """Windows 控制台可能是 GBK, 打中文/符号会崩 —— CLI 入口统一 UTF-8 兜底。"""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def parse_created(name: str) -> datetime | None:
    """文件名前缀 → 创建时间; 不合命名约定返回 None。"""
    m = _CREATED_RE.match(name)
    if not m:
        return None
    yy, mm, dd, hh, mi = (int(x) for x in m.groups())
    try:
        return datetime(2000 + yy, mm, dd, hh, mi)
    except ValueError:
        return None


def parse_last_active(text: str) -> tuple[datetime | None, bool]:
    """文件内 `> 最后活动:` 字段 → `(时间, 是否「存在但格式坏」)`。

    - 行缺失 → `(None, False)` —— 按设计回退创建时间, 不算问题。
    - 行存在但格式坏 → `(None, True)` —— 2026-10-06 起在 `--check` **报红**(不再静默回退成创建时间):
      坏值被吞掉, 排序与「待归档」标记就跟着漂, 而守卫永远不响(旧实现在这里静默 `return None`)。
    """
    m = LAST_ACTIVE_RE.search(text)
    if not m:
        return None, False
    try:
        return datetime.strptime(m.group(1).strip(), _ACTIVE_FMT), False
    except ValueError:
        return None, True


def collect(slice_dir: Path, root: Path) -> tuple[list[dict], list[str], list[str]]:
    """扫切片目录 → (按最后活动倒序的行, 问题清单, 债务清单)。

    **问题的判据是"结构坏了"**: 命名不合定宽前缀 / 三行头缺失 —— 它们守的是可解析性, 坏了就
    没有"下一次读"了。

    **债务的判据只是"该蒸馏了"**(2026-09-30 债务制, 计划 26-09-30-2112): 单个切片超 cap 与
    切片总数达到 `SLICE_COUNT_LIMIT`, 违反后读起来更贵、但事实源完好 —— 报进 `warns`, 提交不拦,
    由 `doc.caps` / `kb.active` 现算输出并转告用户, 清理另开会话。提示文案带处置目标区间
    `SLICE_COUNT_TARGET_MIN`~`SLICE_COUNT_TARGET`(一次降到该区间内, 免得刚清完又立刻触顶或清太狠丢近期上下文)。旧口径是判红, 实测后果是在会话最贵的时刻
    (满载历史) 逼出一轮蒸馏返工, 而阈值原就是按 ~5 片/日校准的估计值。
    """
    rows: list[dict] = []
    problems: list[str] = []
    warns: list[str] = []

    for path in sorted(slice_dir.glob("*.md")):
        if path.name.startswith("_"):
            continue
        rel = path.relative_to(root).as_posix()

        if not SLICE_FILE_RE.match(path.name):
            problems.append(f"{rel}: 文件名不合 `YY-MM-DD-HHMM-<slug>.md` 约定 (定宽前缀保证字典序 == 时间序)")
            continue

        text = path.read_bytes().decode("utf-8")
        created = parse_created(path.name)
        if created is None:  # 正则已保证可解析, 这里只挡 2026-02-31 这类非法日期
            problems.append(f"{rel}: 文件名里的日期不是合法日期")
            continue

        title = TITLE_RE.search(text)
        summary = SUMMARY_RE.search(text)
        if not title:
            problems.append(f"{rel}: 缺三行头元数据中的 `# 标题`")
        if not summary:
            problems.append(f"{rel}: 缺三行头元数据中的 `> 摘要:`")

        cap = cap_of(rel)
        if len(text) > cap:
            warns.append(
                f"{rel}: {len(text)} 字符 > 切片 cap {cap} —— **债务**: 不拦提交; 本会话不修, "
                "转告用户另开会话清理(清理口径: 蒸馏进任务档案, 不是调 cap)"
            )

        last, bad_last = parse_last_active(text)
        if bad_last:
            problems.append(f"{rel}: 「最后活动」存在但格式坏 (须严格 `YYYY-MM-DD HH:MM`) —— 取时走 `commands run kb.time time`")
        last = last or created
        slug = path.name[len(_CREATED_RE.match(path.name).group(0)) + 1:-len(".md")]
        rows.append(
            {
                "rel": rel,
                "slug": slug,
                "created": created,
                "last": last,
                "summary": summary.group(1) if summary else "",
            }
        )

    rows.sort(key=lambda r: r["last"], reverse=True)

    if len(rows) >= SLICE_COUNT_LIMIT:
        warns.append(
            f"切片数 {len(rows)} 条 >= 上限 {SLICE_COUNT_LIMIT} 条 —— **债务**: 只告警, 不拦提交/收尾; "
            f"处置目标 = 蒸馏到 {SLICE_COUNT_TARGET_MIN}<=目标<={SLICE_COUNT_TARGET} (一次降到位, 否则刚处理完又立刻超限或清太狠丢近期上下文); "
            "把 14 天未动的切片蒸馏进任务档案后删除, 不足下限时停止删除"
        )
    return rows, problems, warns


def parse_stamp(value: str) -> datetime | None:
    """状态戳 → datetime: `YY-MM-DD-HHMM` / `YYYY-MM-DD HH:MM` / 日期精度; 坏值返回 None。"""
    value = (value or "").strip()
    if not value:
        return None
    for fmt in _STAMP_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def _task_stamp(name: str) -> datetime | None:
    """task 档案名 `YY-MM-DD-HHMM-<topic>` → 到分时间戳 (无事件时的排序键); 旧 date-only 名回落 00:00。"""
    m = _TASK_DATE_RE.match(name)
    if not m:
        return None
    try:
        return datetime(
            2000 + int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4) or 0), int(m.group(5) or 0)
        )
    except ValueError:
        return None


def _issue_log_rows(text: str) -> list[tuple[datetime | None, str]]:
    """issue 状态变更日志 → `(时间, 完整状态迁移)` 列表 (按文件出现顺序)。

    真实日志行是自由文本: 日期后可带 `HH:MM`, 分隔符后有任意描述, 迁移文本常在 `<strong>` 里。
    剥标签后再取箭头两侧, 避免 `(\\S+)` 把 `In Progress` 截成单词, 也避免描述里的 `状态` 误入。
    """
    rows: list[tuple[datetime | None, str]] = []
    for match in _ISSUE_LOG_LI_RE.finditer(text):
        date, hhmm, body = match.groups()
        cleaned = _TAG_RE.sub("", body).strip()
        arrow = _STATUS_ARROW_RE.search(cleaned)
        if not arrow:
            continue
        old, new = (part.strip() for part in arrow.groups())
        transition = f"{old} → {new}".strip(" →") if old else new
        when = parse_stamp(f"{date} {hhmm}" if hhmm else date)
        rows.append((when, transition))
    return rows


def _html_status_row(path: Path, root: Path, form: str) -> dict | None:
    """plan/issue HTML 的当前状态 + 最近状态时间戳 → 一条时间流记录 (只读)。"""
    text = path.read_text(encoding="utf-8")
    status = html_meta(text, "doc-status" if form == "plan" else "issue-status") or ""
    topic = html_meta(text, "doc-topic") or path.stem
    stamp = html_meta(text, "doc-updated") or ""
    when = parse_stamp(stamp)
    note = f"状态 {status}"
    if form == "issue":
        issue_when = parse_stamp(html_meta(text, "issue-stamp") or "")
        if issue_when is not None:
            when = issue_when  # 坏的 issue-stamp 不得抹掉已解析的 doc-updated
        logs = _issue_log_rows(text)
        if logs:
            log_when, transition = logs[-1]
            if log_when and (when is None or log_when > when):
                when = log_when
            note = f"状态 {transition}"
    if when is None:
        when = parse_created(path.name)
    if when is None:
        return None
    return {
        "time": when,
        "kind": form,
        "ref": rel_posix(path, root),
        "status": status,
        "text": f"{topic} · {note}",
    }


def collect_timeline(mb: Path, root: Path, slice_dir: Path, slice_rows: list[dict] | None = None) -> list[dict]:
    """现算近期变更时间流: task YAML 事件 + 当前状态 (含 Done) / HTML 状态戳 / 冻结切片。

    纯读: 只读入不出写, `slice_rows` 复用 `collect()` 的结果, 不重复扫冻结切片。时间不可解析的条目
    跳过 (不猜时间), 状态行无事件时回退文件名日期。排序按时间倒序, 同刻按路径/摘要定序。
    """
    events: list[dict] = []
    for path in sorted((mb / "tasks").glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        data = task_yaml.read_lenient(path)  # 坏 YAML 不崩只读视图; 严格校验在 kb.state --check
        ref = rel_posix(path, root)
        label = data["topic"] or path.stem
        last: datetime | None = None
        for event in data["events"]:
            when = parse_stamp(str(event.get("time", "")))
            if when is None:
                continue
            last = when if last is None or when > last else last
            command = str(event.get("command", ""))
            step = str(event.get("step", ""))
            frm, to = str(event.get("from", "")), str(event.get("to", ""))
            detail = f"{command} {step}: {frm} → {to}" if step else f"{command}: {to or frm}"
            events.append({"time": when, "kind": "task", "ref": ref, "status": "", "text": f"{label} · {detail}"})
        status = data["status"]
        if status:
            when = last or _task_stamp(path.name)
            if when is not None:
                events.append({"time": when, "kind": "task", "ref": ref, "status": status, "text": f"{label} · 当前状态"})

    for sub, form in (("plans", "plan"), ("issues", "issue")):
        directory = mb / sub
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.html")):
            if path.name.startswith("_"):
                continue
            row = _html_status_row(path, root, form)
            if row is not None:
                events.append(row)

    if slice_rows is not None:
        for row in slice_rows:
            events.append(
                {
                    "time": row["last"],
                    "kind": "slice",
                    "ref": row["rel"],
                    "status": "",
                    "text": row["summary"],
                }
            )
    events.sort(key=lambda e: (e["time"], e["ref"], e["text"]), reverse=True)
    return events


def _pad(text: str, width: int) -> str:
    """按终端**显示宽度**补空格 —— CJK 占两列, 直接用 ljust 会让表头歪掉。"""
    shown = sum(2 if ord(c) > 0x2E80 else 1 for c in text)
    return text + " " * max(0, width - shown)


def render(
    rows: list[dict], stale_days: int, now: datetime, limit: int | None = None, byte_budget: int | None = None
) -> str:
    """渲染表格; 截取优先级 byte_budget > limit > 不截 (调用方三选一, 见 main)。

    **截的是展示不是事实**: rows 按最后活动倒序, 截取取的是前缀 (最近侧), 页脚保留总数 /
    待归档数 / 省略数 —— 「创建早但仍在推进」的切片靠排序键必然留在显示侧。
    """
    # 不截断 slug —— 截断会丢信息, 且 slug 长度本来就有界; 宽度按全量算, 截取前后列宽稳定
    width = max((len(r["slug"]) for r in rows), default=10)

    def row_line(r: dict) -> str:
        stale = (now - r["last"]).days
        mark = f"  [陈旧 {stale} 天 → 待归档]" if stale > stale_days else ""
        return (
            _pad(f"{r['created']:%y-%m-%d %H:%M}", 17) + _pad(f"{r['last']:%y-%m-%d %H:%M}", 17) +
            _pad(r["slug"], width + 2) + r["summary"] + mark
        )

    if byte_budget is not None:
        shown: list[dict] = []
        used = 0
        for r in rows:
            size = len(row_line(r).encode("utf-8")) + 1  # +1 换行
            if shown and used + size > byte_budget:
                break
            shown.append(r)
            used += size
    else:
        shown = rows if limit is None else rows[:limit]

    lines = [_pad("创建", 17) + _pad("最后活动", 17) + _pad("切片 slug", width + 2) + "摘要", ""]
    lines.extend(row_line(r) for r in shown)
    stale_n = sum(1 for r in rows if (now - r["last"]).days > stale_days)
    omitted = len(rows) - len(shown)
    lines.append("")
    total = f"共 {len(rows)} 个切片 · {stale_n} 个待归档 (阈值 {stale_days} 天未动)"
    if omitted:
        basis = f" (字节预算 {byte_budget})" if byte_budget is not None else ""
        total += f" · 显示最近 {len(shown)} 条{basis}, 省略 {omitted} 条 (--all / -n N 看更旧)"
    lines.append(total)
    lines.append("长青焦点不在这里 —— 「下一步」看 想法.md + plans/ Open, 定案口径看根 AGENTS.md / conventions/ / pitfalls/")
    return "\n".join(lines)


def render_timeline(
    events: list[dict],
    stale_days: int,
    now: datetime,
    limit: int | None = None,
    byte_budget: int | None = None
) -> str:
    """时间流渲染: 截取优先级 byte_budget > limit > 不截; 页脚保留总数 / Done 数 / 省略数。"""
    width = max((len(e["ref"]) for e in events), default=10)

    def event_line(e: dict) -> str:
        # 陈旧阈值只属 volatile 的冻结切片; task/plan/issue 是机器区事实, 不标「待归档」。
        stale = (now - e["time"]).days
        mark = f"  [陈旧 {stale} 天 → 待归档]" if e["kind"] == "slice" and stale > stale_days else ""
        return (
            _pad(f"{e['time']:%y-%m-%d %H:%M}", 17) + _pad(e["kind"], 8) + _pad(e["ref"], width + 2) +
            _pad(e["status"], 13) + e["text"] + mark
        )

    if byte_budget is not None:
        shown: list[dict] = []
        used = 0
        for e in events:
            size = len(event_line(e).encode("utf-8")) + 1
            if shown and used + size > byte_budget:
                break
            shown.append(e)
            used += size
    else:
        shown = events if limit is None else events[:limit]

    lines = [_pad("时间", 17) + _pad("来源", 8) + _pad("专题/文件", width + 2) + _pad("状态", 13) + "摘要", ""]
    lines.extend(event_line(e) for e in shown)
    done_n = sum(1 for e in events if e["status"] == "Done")
    omitted = len(events) - len(shown)
    footer = f"共 {len(events)} 条变更 · 其中 Done {done_n} 条 (含当前状态与事件)"
    if omitted:
        basis = f" (字节预算 {byte_budget})" if byte_budget is not None else ""
        footer += f" · 显示最近 {len(shown)} 条{basis}, 省略 {omitted} 条 (--all / -n N 看更旧)"
    lines += ["", footer, "零写入现算视图 —— 事件来自 task YAML / plan·issue HTML / 冻结的 active-context 切片"]
    return "\n".join(lines)


def main() -> int:
    _utf8_stdout()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="只校验, 不打印摘要 (闸门与守卫用)")
    parser.add_argument("-n", type=int, default=None, help="列最近 N 条 (默认按字节预算截取, 保证内联可读; 零写入)")
    parser.add_argument("--all", action="store_true", help="全量输出 (只放宽展示, 不落盘; 排障用)")
    parser.add_argument("--stale-days", type=int, default=DEFAULT_STALE_DAYS, help=f"陈旧阈值, 默认 {DEFAULT_STALE_DAYS} 天")
    parser.add_argument("--root", help="仓库根 (默认向上找 .git)")
    parser.add_argument("--mb-dir", help="memory-bank 目录 (默认 <root>/memory-bank)")
    args = parser.parse_args()

    root = Path(args.root).resolve() if args.root else find_root()
    mb = resolve_mb_dir(root, args.mb_dir)
    slice_dir = mb / SLICE_DIR

    if not slice_dir.is_dir():
        # 无切片目录 —— 不是错误: --check 无结构可校验; 默认视图照常从机器区现算时间流。
        rows, problems, warns = [], [], []
        if args.check:
            sys.stderr.write(f"尚无 {slice_dir.name}/ 目录 (还没有冻结切片), 结构校验跳过\n")
            return 0
    else:
        rows, problems, warns = collect(slice_dir, root)

    if args.check:
        for p in problems:
            sys.stderr.write(f"{p}\n")
        if problems:
            sys.stderr.write(f"请修正后重跑 {gen_cmd(root, 'gen_active_recent.py')}\n")
            return 1
        for w in warns:
            sys.stderr.write(f"[债务] {w}\n")
        if warns:
            sys.stderr.write(f"cap 债务 {len(warns)} 项 —— 不拦提交; 本会话不修, 转告用户另开会话清理。\n")
        return 0

    events = collect_timeline(mb, root, slice_dir, slice_rows=rows)
    if args.all:
        print(render_timeline(events, args.stale_days, datetime.now()))
    elif args.n is not None:
        print(render_timeline(events, args.stale_days, datetime.now(), limit=max(1, args.n)))
    else:
        print(render_timeline(events, args.stale_days, datetime.now(), byte_budget=DEFAULT_BYTE_BUDGET))
    for p in problems:
        sys.stderr.write(f"[warn] {p}\n")
    for w in warns:
        sys.stderr.write(f"[债务] {w}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
