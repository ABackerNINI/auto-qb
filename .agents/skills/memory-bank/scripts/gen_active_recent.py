"""kb.active 现算滚动视图 (P2, 计划 26-12-01-2202 I6 / D24; 26-12-06-1535 紧凑化) —— 零写入的近期变更时间流。

不再建 active-context 实体切片: 存量切片冻结只读, 新状态只从机器区事实现算。每次命令扫三处,
**每个来源文件只出一行** (取该文件最新活动; 步骤细节直接读档案):
    task YAML       : `events[]` + 当前 `status` 收拢成一行, 时间取保留记录自带时间; 摘要优先取
                      `plan:` / `issues:` 指向 HTML 的 `<p class="lede">` 原文, 无关联取最新事件 detail。
    plan/issue HTML : 状态时间戳 (`doc-updated` / `issue-stamp` meta, issue 取状态变更日志末行);
                      摘要取 `<p class="lede">` 原文。
    冻结存量切片    : `<mb>/active-context/YY-MM-DD-HHMM-<slug>.md` 的 `> 最后活动:` / `> 摘要:`
                      (缺最后活动回退创建时间; 存在但格式坏 → --check 报红)。

用法 (从仓库根; `<skill-dir>` = 加载 memory-bank skill 时它实际所在的目录):
    python <skill-dir>/scripts/gen_active_recent.py                   默认按 4000 字符预算取最近 K 行
    python <skill-dir>/scripts/gen_active_recent.py --check           只校验存量切片结构 (闸门 / 守卫用)
    python <skill-dir>/scripts/gen_active_recent.py --stale-days 14   改陈旧阈值

设计约束 (想加回写盘前先重读):

1. **任何模式零写入** —— 没有 `_recent.md`; 展示预算只影响屏幕, 不建/不抬切片。缓存会过期:
   一个看着可读、实际是上次运行快照的文件, 比「没跑脚本」更危险 (后者一眼看得出)。
2. **默认 4000 unicode 字符硬上限** —— 解码后 `len()` 口径, 含页脚严格守; 从最旧行丢起, 至少留 1 行。
   字段间用 `\\t` 单分隔, 不补定宽空格; 总数 / 显示数 / 省略数进一行页脚不丢事实。无条数/全量逃生口。
3. **存量切片只读** —— 文件名前缀仍是 `YY-MM-DD-HHMM` (定宽保证字典序 == 时间序); 老切片按 slug 复用
   阅读即可, 不因本命令产生第二个写点。
4. **active-context 不含长青职能** —— 定案口径 / 下一步 / 待走查 / 归档各有归属 (根 AGENTS.md ·
   conventions/ · pitfalls/ · architecture/ · projectbrief.md · tasks/), 这里只承载会话滚动状态。
"""

from __future__ import annotations

import argparse
import html
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import task_yaml  # noqa: E402  (机器区事件/状态读面单点)
import timekit  # noqa: E402  (时间戳格式单点)
from _common import (  # noqa: E402
    ISSUE_FILE_RE,
    LAST_ACTIVE_RE,
    SLICE_DIR,
    SLICE_FILE_RE,
    STALE_DAYS_VOLATILE,
    SUMMARY_RE,
    TITLE_RE,
    find_root,
    gen_cmd,
    html_meta,
    rel_posix,
    resolve_mb_dir,
)

# 会话切片属 volatile 层 —— 陈旧阈值 = 会话级 (`_common.STALE_DAYS_VOLATILE`)。
# 其它层的阈值 (reference 90 天 / plan·report 不审) 由 nav_data.py 消费同名单点。
DEFAULT_STALE_DAYS = STALE_DAYS_VOLATILE

# 默认字符硬上限: 解码后 `len()` (不是 UTF-8 字节), 含页脚严格守; 从最旧行丢起, 至少留 1 行。
# 不再提供全量/条数逃生口 —— 要看步骤细节直接读档案文件。kb.active 不再报任何债务。
DEFAULT_CHAR_BUDGET = 4000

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
_LED_RE = re.compile(r"<p\s+class=[\"']lede[\"'][^>]*>(.*?)</p>", re.DOTALL | re.IGNORECASE)
_PURE_STATUS_RE = re.compile(
    r"^(?:当前状态|状态\s+[\w\u4e00-\u9fff]+(?:\s+[\w\u4e00-\u9fff]+)*(?:\s*→\s*[\w\u4e00-\u9fff]+(?:\s+[\w\u4e00-\u9fff]+)*)*)$"
)

# 时间流表头与渲染开销: 每行在 wrapper 里带 2 个前导空格 + 换行, 另留状态行余量。
TIMELINE_HEADER = "时间\t来源\t文件\t状态\t摘要"
_WRAPPER_RESERVE = 40
_LINE_OVERHEAD = 3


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


def collect(slice_dir: Path, root: Path) -> tuple[list[dict], list[str]]:
    """扫切片目录 → (按最后活动倒序的行, 问题清单)。

    **问题的判据是"结构坏了"**: 命名不合定宽前缀 / 三行头缺失 —— 它们守的是可解析性, 坏了就
    没有"下一次读"了。

    **kb.active 不报债务**(2026-12-06 用户定调): 旧的切片尺寸 / 条数告警已移除 —— 时间流改为
    零写入现算后, 存量切片冻结只读、不再蒸馏, "蒸馏到 N 条"的提示无从执行。切片尺寸自此无
    机检债务行(`doc.caps` 的候选面不含 `active-context/`, 它是另一条独立链)。这里唯一的限制
    是展示侧的 `DEFAULT_CHAR_BUDGET` 字符预算(截取, 不丢事实)。
    """
    rows: list[dict] = []
    problems: list[str] = []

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
    return rows, problems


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


def _html_lede(text: str) -> str:
    """HTML 的 `<p class="lede">` 可见文本 (剥标签/注释/反转义 + 折行成空格); 没有则空串。

    先删 HTML 注释(未填 SLOT 的模板提示不能当摘要), 再把内部换行/制表折叠成单空格 —— 渲染层
    按 `\\t` 拼一行 TSV, 摘要里残留换行会把一条记录拆成多行。
    """
    clean = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    match = _LED_RE.search(clean)
    if not match:
        return ""
    plain = " ".join(html.unescape(_TAG_RE.sub("", match.group(1))).split())
    # 未填 SLOT 的模板 lede 删注释后只剩提示词(如「本篇只回答:」), 不是原文 —— 回退到 topic/status。
    if not plain or re.fullmatch(r"(?:本篇只回答|只回答)\s*[:：]?", plain):
        return ""
    return plain


def _strip_leading_slug(text: str, slug: str) -> str:
    """只删与文件列重复的开头 slug + 紧跟的 ` · `; 文档正文里的其它 ` · ` 原样保留。"""
    if not slug:
        return text
    prefix = f"{slug} · "
    return text[len(prefix):] if text.startswith(prefix) else text


def _is_pure_status(text: str) -> bool:
    """恰好是纯状态词才算零增量 (如 `当前状态` / `状态 Open`); 带实质描述的行不剔。"""
    return bool(_PURE_STATUS_RE.fullmatch(text.strip()))


def _lede_from_refs(root: Path, refs: list[str]) -> str:
    """按 task YAML 的 plan / issues 声明找关联 HTML 的 lede; 路径越界或缺失就跳过。"""
    for ref in refs:
        if not ref:
            continue
        path = Path(ref)
        if not path.is_absolute():
            path = root / path
        try:
            resolved = path.resolve()
            resolved.relative_to(root.resolve())
        except (ValueError, OSError):
            continue
        if not resolved.is_file():
            continue
        lede = _html_lede(resolved.read_text(encoding="utf-8", errors="replace"))
        if lede:
            return lede
    return ""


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
    """plan/issue HTML: 状态时间戳 + lede 原文 → 一条时间流记录 (只读, 每文件一行)。"""
    text = path.read_text(encoding="utf-8")
    status = html_meta(text, "doc-status" if form == "plan" else "issue-status") or ""
    topic = html_meta(text, "doc-topic") or path.stem
    stamp = html_meta(text, "doc-updated") or ""
    when = parse_stamp(stamp)
    fallback = f"状态 {status}"
    if form == "issue":
        issue_when = parse_stamp(html_meta(text, "issue-stamp") or "")
        if issue_when is not None:
            when = issue_when  # 坏的 issue-stamp 不得抹掉已解析的 doc-updated
        logs = _issue_log_rows(text)
        if logs:
            log_when, transition = logs[-1]
            if log_when and (when is None or log_when > when):
                when = log_when
            fallback = f"状态 {transition}"
    if when is None:
        when = parse_created(path.name)
    if when is None:
        return None
    lede = _html_lede(text)
    return {
        "time": when,
        "kind": form,
        "ref": rel_posix(path, root),
        "status": status,
        "text": lede or f"{topic} · {fallback}",
        "slug": topic,
        # 无 lede 时 topic 是唯一实质信息: 剥掉 slug 会留下纯状态词被 render 过滤, 整条来源消失。
        "keep_slug": not lede,
    }


def _issue_slugs(refs: list[str]) -> list[str]:
    """issue 引用路径 → 裸 slug (时间-类型-<slug>.html); 不合命名的 ref 跳过, 不猜身份。"""
    slugs = []
    for ref in refs:
        match = ISSUE_FILE_RE.match(Path(str(ref)).name)
        if match:
            slugs.append(match.group("slug"))
    return slugs


def _task_binding_prefix(data: dict) -> str:
    """task 行身份前缀: `key=<key> issues=<slug1>,<slug2>` —— 与 doc-topic 视图分组互不决定。

    `read_lenient` 的 key 是原值: 手改 YAML 可塞进 \\t/\\n。摘要走 TSV 单分隔, 先按与详情字段
    同口径把空白折成单空格, 免得一条记录被拆成多行/多列 (与 `_html_lede` 的清洗口径一致)。
    """
    key = " ".join(str(data.get("key") or "").split())
    return f"key={key} issues={','.join(_issue_slugs(data['issues']))}"


def collect_timeline(mb: Path, root: Path, slice_dir: Path, slice_rows: list[dict] | None = None) -> list[dict]:
    """现算近期变更时间流: **每来源文件一行**, 取该文件最新活动 (不逐事件刷屏)。

    纯读: 只读入不出写, `slice_rows` 复用 `collect()` 的结果, 不重复扫冻结切片。task 摘要优先取
    关联 HTML 的 lede 原文, 无关联取最新 event detail; 纯状态词不进流。时间不可解析的条目跳过,
    排序按时间倒序, 同刻按路径/摘要定序。
    """
    events: list[dict] = []
    for path in sorted((mb / "tasks").glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        data = task_yaml.read_lenient(path)  # 坏 YAML 不崩只读视图; 严格校验在 kb.state --check
        ref = rel_posix(path, root)
        label = data["topic"] or path.stem
        binding = _task_binding_prefix(data)  # 身份/绑定进摘要, 不新增列 (表头钉死 5 列)
        best: dict | None = None
        latest_detail = ""
        for event in data["events"]:
            when = parse_stamp(str(event.get("time", "")))
            if when is None:
                continue
            # 字段归一化: 多行 YAML / 带制表符的 --did 不得把一条记录拆成多行 TSV。
            command, step = (" ".join(str(event.get(k, "")).split()) for k in ("command", "step"))
            frm, to = (" ".join(str(event.get(k, "")).split()) for k in ("from", "to"))
            detail = f"{command} {step}: {frm} → {to}" if step else f"{command}: {to or frm}"
            if _is_pure_status(_strip_leading_slug(detail, label)):
                continue
            candidate = {
                "time": when,
                "kind": "task",
                "ref": ref,
                "status": data["status"],
                "text": f"{binding} {detail}",
                "slug": label
            }
            if best is None or candidate["time"] >= best["time"]:
                best = candidate
                latest_detail = detail  # 与 best 同步: events 乱序时不让行时间与摘要错配

        refs = [str(data.get("plan") or ""), *(str(x) for x in (data.get("issues") or []))]
        summary = _lede_from_refs(root, refs) or latest_detail
        status = data["status"]
        if status and summary and not _is_pure_status(_strip_leading_slug(summary, label)):
            when = best["time"] if best is not None else _task_stamp(path.name)
            if when is not None:
                candidate = {
                    "time": when,
                    "kind": "task",
                    "ref": ref,
                    "status": status,
                    "text": f"{binding} {summary}",
                    "slug": label,
                }
                if best is None or candidate["time"] >= best["time"]:
                    best = candidate
        if best is not None:
            events.append(best)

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
                    "slug": row["slug"],
                }
            )
    events.sort(key=lambda e: (e["time"], e["ref"], e["text"]), reverse=True)
    return events


def _timeline_footer(total: int, shown: int, budget: int) -> str:
    """页脚恒一行: 总数 / 显示数 / 省略数 / 字符上限。"""
    return f"共{total}条·显示最近{shown}条·省略{total - shown}条·字符上限{budget}"


def render_timeline(events: list[dict], stale_days: int, now: datetime, char_budget: int = DEFAULT_CHAR_BUDGET) -> str:
    """紧凑时间流: `\\t` 分隔、每来源文件一行、4000 字符含页脚硬截断 (从最旧行丢, 至少留 1 行)。

    渲染层只删自己拼出的开头 slug 和纯状态词; 文档正文里的 ` · ` / ` → ` 原样保留。
    """
    lines: list[str] = []
    ordered = sorted(events, key=lambda e: (e["time"], str(e.get("ref", "")), str(e.get("text", ""))), reverse=True)
    for event in ordered:
        raw_text = str(event["text"])
        slug = str(event.get("slug") or Path(event["ref"]).stem)
        # 无 lede 的 plan/issue 兜底行靠 topic 提供实质信息, 剥掉会成纯状态词被下面的过滤吞掉。
        text = raw_text if event.get("keep_slug") else _strip_leading_slug(raw_text, slug)
        if _is_pure_status(text):
            continue
        stale = (now - event["time"]).days
        mark = f" [陈旧{stale}天]" if event["kind"] == "slice" and stale > stale_days else ""
        lines.append(
            "\t".join(
                (
                    f"{event['time']:%y-%m-%d %H:%M}",
                    event["kind"],
                    Path(event["ref"]).name,
                    event["status"],
                    text + mark,
                )
            )
        )

    total = len(lines)
    effective = max(1, char_budget - _WRAPPER_RESERVE)
    header_cost = len(TIMELINE_HEADER) + _LINE_OVERHEAD
    for shown in range(total, 0, -1):
        footer = _timeline_footer(total, shown, char_budget)
        cost = header_cost + len(footer) + _LINE_OVERHEAD + sum(len(line) + _LINE_OVERHEAD for line in lines[:shown])
        if cost <= effective:
            return "\n".join([TIMELINE_HEADER, *lines[:shown], footer])

    footer = _timeline_footer(total, 1 if total else 0, char_budget)
    if not total:
        return "\n".join([TIMELINE_HEADER, footer])
    # 单行仍超预算: 保住 1 行, 截该行尾部 (含页脚在内总长仍不越界)。
    avail = effective - header_cost - len(footer) - 2 * _LINE_OVERHEAD
    line = lines[0]
    if avail <= 0:
        line = "…"
    elif len(line) > avail:
        line = line[:avail - 1] + "…"
    return "\n".join([TIMELINE_HEADER, line, footer])


def main() -> int:
    _utf8_stdout()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="只校验, 不打印摘要 (闸门与守卫用)")
    parser.add_argument("--stale-days", type=int, default=DEFAULT_STALE_DAYS, help=f"陈旧阈值, 默认 {DEFAULT_STALE_DAYS} 天")
    parser.add_argument("--root", help="仓库根 (默认向上找 .git)")
    parser.add_argument("--mb-dir", help="memory-bank 目录 (默认 <root>/memory-bank)")
    args = parser.parse_args()

    root = Path(args.root).resolve() if args.root else find_root()
    mb = resolve_mb_dir(root, args.mb_dir)
    slice_dir = mb / SLICE_DIR

    if not slice_dir.is_dir():
        # 无切片目录 —— 不是错误: --check 无结构可校验; 默认视图照常从机器区现算时间流。
        rows, problems = [], []
        if args.check:
            sys.stderr.write(f"尚无 {slice_dir.name}/ 目录 (还没有冻结切片), 结构校验跳过\n")
            return 0
    else:
        rows, problems = collect(slice_dir, root)

    if args.check:
        for p in problems:
            sys.stderr.write(f"{p}\n")
        if problems:
            sys.stderr.write(f"请修正后重跑 {gen_cmd(root, 'gen_active_recent.py')}\n")
            return 1
        return 0

    events = collect_timeline(mb, root, slice_dir, slice_rows=rows)
    print(render_timeline(events, args.stale_days, datetime.now()))
    for p in problems:
        sys.stderr.write(f"[warn] {p}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
