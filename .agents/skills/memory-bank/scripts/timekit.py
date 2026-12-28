#!/usr/bin/env python3
"""时间单点 (UTC+8 钉死) + 知识库日期守卫 —— memory-bank 的一切日期只有一个来源。

背景: `conventions/doc-forms.md` 与 `webui.md` 早写着「时间戳用命令取当前值」, 但那条命令
从来不存在 —— 日期实际全是 agent 按会话上下文手敲的, 未来时间与错体例由此而来。本脚本把
「取时」落成一条真命令 (`commands run kb.time`), 并把「值」变成可机检的判据。

时区实现: `datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None)` ——
**naive UTC+8 墙钟**: 与全库现有 naive 解析 (`gen_active_recent` 等) 一致, 不引入 aware/naive
混算; 与机器本地时区无关 (TZ 无关性由测试钉住)。

用法 (从仓库根; `<skill-dir>` = 加载 memory-bank skill 时它实际所在的目录):
    python <skill-dir>/scripts/timekit.py           三行全打 (date / time / stamp)
    python <skill-dir>/scripts/timekit.py date      YYYY-MM-DD (Added / Updated / 正文日期)
    python <skill-dir>/scripts/timekit.py time      YYYY-MM-DD HH:MM (最后活动 / 正文时刻)
    python <skill-dir>/scripts/timekit.py stamp     YY-MM-DD-HHMM (文件名前缀)
    python <skill-dir>/scripts/timekit.py check     日期守卫, 有违规退出码 1
    python <skill-dir>/scripts/timekit.py --check --files <路径...>  日期守卫只查传入文件 (提交闸门增量; 无 --files 仍全量)
    python <skill-dir>/scripts/timekit.py --safety  冒烟探针 (回答「无参跑我是否即真动作」)

守卫三层 (严宽有别, 见计划 plans/26-09-30-0931):
    文件名   全部制品（tasks 档案 / 切片 / HTML / 附件）统一 `YY-MM-DD-HHMM` —— 合法时间 + 不晚于当前
    元数据   Added / Updated / 最后活动 / doc-added / doc-updated —— 合法 + 非未来;
             「最后活动」必须严格 `YYYY-MM-DD HH:MM`
    正文     全部 .md / .html 的日期 token —— 非规范变体 (斜杠 / 不补零 / 中文 / 紧凑 8 位 /
             ISO-T) 判违规; 规范 token **不查未来** (正文可合法引用未来日程)
豁免: md 跳过围栏代码块与行内代码; html 跳过 code/pre/script/style 与 URL 串;
      行内 `<!-- time:allow -->` 标记豁免整行 (机器数据样例用)。
**过去日期的错值兜不住** (无真值可比), 靠流程 (只从本脚本取) 规避。
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import find_root, rel_posix, resolve_mb_dir  # noqa: E402

# --------------------------------------------------------------------------- 时间单点

# UTC+8 固定偏移。**不读机器时区** —— 换个时区的机器跑, 输出必须仍是 +08 墙钟。
TZ_OFFSET = timedelta(hours=8)


def now() -> datetime:
    """当前 UTC+8 **naive** 墙钟 (无 tzinfo)。全库一切日期都从它派生。"""
    return datetime.now(timezone(TZ_OFFSET)).replace(tzinfo=None)


DATE_FMT = "%Y-%m-%d"
TIME_FMT = "%Y-%m-%d %H:%M"
STAMP_FMT = "%y-%m-%d-%H%M"

# --------------------------------------------------------------------------- 守卫: 常量

ALLOW_MARK = "<!-- time:allow -->"

# 文件名前缀: 全部制品统一 4 位到分 `YY-MM-DD-HHMM-` (D1/D2; 26-12-03 用户拍板)
TASK_PREFIX_RE = re.compile(r"^(\d{2})-(\d{2})-(\d{2})-(\d{2})(\d{2})-")
STAMP_PREFIX_RE = TASK_PREFIX_RE  # 同精度: 不再有 date-only 档案族
# date-only 旧名判据: 命中即判红, 不允许「不匹配前缀就放行」静默漏检 (26-12-03)
DATE_ONLY_PREFIX_RE = re.compile(r"^\d{2}-\d{2}-\d{2}-")

# 元数据字段
META_FIELD_RE = re.compile(r"^\*\*(Added|Updated):\*\*\s*(\S.*?)\s*$", re.MULTILINE)
LAST_ACTIVE_LINE_RE = re.compile(r"^>\s*最后活动:\s*(\S.*?)\s*$", re.MULTILINE)
LAST_ACTIVE_STRICT_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2})$")

# HTML meta: <meta name="doc-added" content="YY-MM-DD-HHMM">
META_TAG_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
NAME_ATTR_RE = re.compile(r'\bname="([^"]*)"', re.IGNORECASE)
CONTENT_ATTR_RE = re.compile(r'\bcontent="([^"]*)"', re.IGNORECASE)
DOC_META_FIELDS = ("doc-added", "doc-updated")
DOC_META_VALUE_RE = re.compile(r"^(\d{2})-(\d{2})-(\d{2})-(\d{2})(\d{2})$")

# 正文非规范变体 (规范 token = `YYYY-MM-DD` 与 `YYYY-MM-DD HH:MM`, 不在此列)
BODY_BAD_PATTERNS = (
    # 紧凑 8 位: 边界排除路径/标识符里的数字 (`audit-20260921/`、`git-backup-20260922-2343`
    # 这类不是日期 token, 是目录名) —— 只在真正独立出现时才判违规。
    (
        "紧凑 8 位日期",
        re.compile(r"(?<![0-9A-Za-z_\-/.])(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?![0-9A-Za-z_\-/.])"),
        "改用 `YYYY-MM-DD`"
    ),
    ("ISO-T 分隔", re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}T\d{2}:\d{2}"), "改用 `YYYY-MM-DD HH:MM`"),
    ("斜杠日期", re.compile(r"(?<!\d)\d{4}/\d{1,2}/\d{1,2}(?!\d)"), "改用 `YYYY-MM-DD`"),
    ("中文日期", re.compile(r"(?<!\d)\d{4}年\d{1,2}月\d{1,2}日"), "改用 `YYYY-MM-DD`"),
)
# 不补零: `YYYY-M-D` / `YYYY-MM-D` 等 (至少一段为 1 位); `…` 负向排除挡住索引摘要截断
NON_PADDED_RE = re.compile(r"(?<!\d)\d{4}-(\d{1,2})-(\d{1,2})(?![\d…])")

URL_RE = re.compile(r"https?://\S+")
MD_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
HTML_BLOCK_TAGS = ("code", "pre", "script", "style")

# 需要做文件名日期校验的目录 → 前缀形态
TASK_DIR = "tasks"
# pitfalls 纳入递归扫描面: 坑档主件不带时间戳(豁免), 但其 `<类>/attachments/` 附件按 D2 统一到分。
STAMP_DIRS = ("active-context", "testing/baselines", "plans", "reports", "issues", "pitfalls")

# `<changed:memory-bank/**>` 会把本次改动里各类文件(图片 / 数据 / 无后缀)都带进来 ——
# 三层守卫只消费文本载体, 传入清单先按后缀收窄 (2026-11-09 计划 §04 S1)。
TEXT_SUFFIXES = (".md", ".html", ".htm")
ANY_DIGIT_RE = re.compile(r"\d")  # 正文行预筛: 一个数字都没有的行不可能命中任何日期 token

# 文件名前缀判定的「目录 → 正则」单点: 全量(按目录 iterdir)与增量(按传入文件反查父目录)
# 共用同一张表与同一个判定函数, 判据不因收窄而分叉。
DIR_RX = ((TASK_DIR, TASK_PREFIX_RE), ) + tuple((d, STAMP_PREFIX_RE) for d in STAMP_DIRS)
RX_BY_DIR = dict(DIR_RX)

# --------------------------------------------------------------------------- 解析工具


def parse_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_stamp(yy: int, mm: int, dd: int, hh: int, mi: int) -> datetime | None:
    try:
        return datetime(2000 + yy, mm, dd, hh, mi)
    except ValueError:
        return None


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8", errors="replace")


def _html_strip_blocks(text: str) -> str:
    """把 code/pre/script/style 块内容清空但**保留换行数** (行号不漂)。"""
    for tag in HTML_BLOCK_TAGS:
        text = re.sub(
            rf"<{tag}\b.*?</{tag}>",
            lambda m: "\n" * m.group(0).count("\n"),
            text,
            flags=re.IGNORECASE | re.DOTALL,
        )
    return text


def _md_body_lines(text: str) -> list[tuple[int, str]]:
    """md 正文行 (行号, 去掉围栏代码块与行内代码后的文本)。"""
    out: list[tuple[int, str]] = []
    in_fence = False
    for i, line in enumerate(text.split("\n"), 1):
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            out.append((i, ""))
            continue
        out.append((i, "" if in_fence else MD_INLINE_CODE_RE.sub("", line)))
    return out


def _html_body_lines(text: str) -> list[tuple[int, str]]:
    return list(enumerate(_html_strip_blocks(text).split("\n"), 1))


def _scan_body_line(line: str) -> list[tuple[str, str]]:
    """一行正文里的非规范日期 token → [(类型, 修复提示)]。"""
    # 所有日期判据都要求数字; 无数字行直接跳过 (实测可跳约 53.1% 的正文行, 计划 §02)。
    if ALLOW_MARK in line or not ANY_DIGIT_RE.search(line):
        return []
    clean = URL_RE.sub("", line)
    hits: list[tuple[str, str]] = []
    for kind, rx, hint in BODY_BAD_PATTERNS:
        for m in rx.finditer(clean):
            hits.append((kind, f"{m.group(0)} —— {hint}"))
    for m in NON_PADDED_RE.finditer(clean):
        if len(m.group(1)) == 1 or len(m.group(2)) == 1:
            hits.append(("不补零日期", f"{m.group(0)} —— 改用 `YYYY-MM-DD` (月/日补零)"))
    return hits


# --------------------------------------------------------------------------- 扫描面


def resolve_paths(root: Path, mb: Path, files: list[str] | None) -> list[Path] | None:
    """CLI `--files` 清单 → 待检查的绝对 Path 列表; None = 全量 (无参兼容 kb.check / 手工)。

    - 缺省 / 空参 → None: 保守兜底成全量 (计划 §01「改动面拿不准宁可全量跑」)。
    - 传入但过滤后为空 → []: 增量零对象 (各类非文本改动全被摘掉是常态, **不是**全量)。
    - 路径是仓库根相对 POSIX (`<changed:>` 展开口径); 绝对路径也认。
    - 已删除 / 不存在 / 非文本后缀一律跳过 —— 脚本内按后缀过滤, 不自查 git (改动清单单点在预检)。
    """
    if not files:
        return None
    out: set[Path] = set()
    for raw in files:
        rel = raw.replace("\\", "/").strip()
        if not rel:
            continue
        cand = Path(rel)
        path = cand if cand.is_absolute() else root / cand
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        out.add(path.resolve())
    return sorted(out)


def _iter_text_files(mb: Path, paths: list[Path] | None) -> list[Path]:
    """统一遍历面: None = 全库一次 rglob (两轮合一), list = 只走传入清单。"""
    if paths is not None:
        return paths
    return sorted(p for p in mb.rglob("*") if p.is_file() and p.suffix.lower() in TEXT_SUFFIXES)


# --------------------------------------------------------------------------- 三层守卫(单文件判定同源)


def _rx_for_dir(rel_dir: str):
    """受管目录（含其 attachments/ 子目录）→ 前缀正则；非受管目录返回 None。"""
    for directory, rx in DIR_RX:
        if rel_dir == directory or rel_dir.startswith(directory + "/"):
            return rx
    return None


def _skip_underscore(path: Path, mb: Path) -> bool:
    """全量与增量共用的 `_` 前缀跳过判据: 文件名或相对 mb 的任一层目录带 `_` 前缀即跳过。

    F-23: 增量原先只判 `path.name.startswith("_")`, 漏掉 `_` 前缀目录里的传入文件, 与全量
    递归剪枝不一致 —— 两条路径统一走本函数, 收窄不放松也不加深。
    """
    if path.name.startswith("_"):
        return True
    try:
        return any(part.startswith("_") for part in path.relative_to(mb).parts)
    except ValueError:
        return False


def check_filenames(root: Path, mb: Path, paths: list[Path] | None = None) -> list[str]:
    """文件名层: 全部制品统一 `YY-MM-DD-HHMM`（合法时间 + 不晚于当前）。

    paths=None 全量: 按 DIR_RX 各目录**递归**遍历（含 attachments/ 子目录, 26-12-03 补）；
    增量只遍历传入清单、按父目录反查正则。两条路径共用 `_skip_underscore`、`_rx_for_dir`
    与 `_filename_problems`, 跳过判据逐字一致。
    """
    problems: list[str] = []
    today = now().date()
    moment = now()
    if paths is None:
        for rel_dir, rx in DIR_RX:
            directory = mb / rel_dir
            if not directory.is_dir():
                continue
            for path in sorted(directory.rglob("*")):
                if path.is_dir() or _skip_underscore(path, mb):
                    continue
                problems.extend(_filename_problems(path, rx, root, today, moment))
    else:
        for path in paths:
            if _skip_underscore(path, mb):
                continue
            try:
                rel_dir = path.parent.relative_to(mb).as_posix()
            except ValueError:
                continue
            rx = _rx_for_dir(rel_dir)
            if rx is not None:
                problems.extend(_filename_problems(path, rx, root, today, moment))
    return problems


def _filename_problems(path: Path, rx, root: Path, today: date, moment: datetime) -> list[str]:
    """文件名层单文件: 命中 HHMM 前缀才校验值; **date-only 旧名显式判红**。全量/增量共用。"""
    m = rx.match(path.name)
    rel = rel_posix(path, root)
    if not m:
        # 26-12-03: 旧 date-only 名不再「不匹配就放行」—— 制品名必须 4 位到分。
        if DATE_ONLY_PREFIX_RE.match(path.name):
            return [f"{rel}: 文件名时间戳必须是 `YY-MM-DD-HHMM` (4 位到分), 现为 date-only —— "
                    "取时走 `commands run kb.time stamp`"]
        return []  # 无日期前缀的命名由别的守卫管
    dt = parse_stamp(*(int(g) for g in m.groups()))
    if dt is None:
        return [f"{rel}: 文件名时间戳不是合法时间"]
    if dt > moment:
        return [f"{rel}: 文件名时间戳在未来 ({dt:%Y-%m-%d %H:%M}) —— 取时走 `commands run kb.time`"]
    return []


def _check_meta_value(value: str, today: date) -> str | None:
    """Added / Updated 值: 以 `YYYY-MM-DD` 起头, 可跟 ` HH:MM` 或 ` (附注)`。返回错误提示或 None。"""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(.*)$", value)
    if not m:
        return "日期必须以 `YYYY-MM-DD` 起头"
    d = parse_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if d is None:
        return "不是合法日期"
    if d > today:
        return f"日期在未来 ({d.isoformat()})"
    rest = m.group(4)
    if rest == "" or rest.startswith(" ("):
        return None
    tm = re.match(r"^\s(\d{2}):(\d{2})(?:\D.*)?$", rest)
    if tm and int(tm.group(1)) <= 23 and int(tm.group(2)) <= 59:
        return None
    return "后缀非规范 (应为 ` HH:MM` 或 ` (附注)`), 时刻取 `commands run kb.time`"


def _meta_problems(rel: str, suffix: str, text: str, today: date, moment: datetime) -> list[str]:
    """元数据层单文件: Added / Updated / 最后活动 / doc-added / doc-updated (原文判据搬入)。"""
    problems: list[str] = []

    for m in META_FIELD_RE.finditer(text):
        lineno = text[:m.start()].count("\n") + 1
        err = _check_meta_value(m.group(2), today)
        if err:
            problems.append(f"{rel}:{lineno}: `**{m.group(1)}:**` {err}")

    for m in LAST_ACTIVE_LINE_RE.finditer(text):
        lineno = text[:m.start()].count("\n") + 1
        value = m.group(1)
        sm = LAST_ACTIVE_STRICT_RE.match(value)
        if not sm:
            problems.append(
                f"{rel}:{lineno}: `最后活动` 必须是严格 `YYYY-MM-DD HH:MM`, 现为 `{value}` "
                "—— 取时走 `commands run kb.time`"
            )
            continue
        dt = parse_stamp(
            int(sm.group(1)) - 2000, int(sm.group(2)), int(sm.group(3)), int(sm.group(4)), int(sm.group(5))
        )
        if dt is None:
            problems.append(f"{rel}:{lineno}: `最后活动` 不是合法时间 (`{value}`)")
        elif dt > moment:
            problems.append(f"{rel}:{lineno}: `最后活动` 在未来 ({value}) —— 取时走 `commands run kb.time`")

    if suffix in (".html", ".htm"):
        for tag in META_TAG_RE.finditer(text):
            name_m = NAME_ATTR_RE.search(tag.group(0))
            if not name_m or name_m.group(1) not in DOC_META_FIELDS:
                continue
            content_m = CONTENT_ATTR_RE.search(tag.group(0))
            value = content_m.group(1) if content_m else ""
            lineno = text[:tag.start()].count("\n") + 1
            vm = DOC_META_VALUE_RE.match(value)
            if not vm:
                problems.append(
                    f"{rel}:{lineno}: `<meta name=\"{name_m.group(1)}\">` 必须是 `YY-MM-DD-HHMM`, "
                    f"现为 `{value}` —— 取时走 `commands run kb.time`"
                )
                continue
            dt = parse_stamp(*(int(g) for g in vm.groups()))
            if dt is None:
                problems.append(f"{rel}:{lineno}: `<meta name=\"{name_m.group(1)}\">` 不是合法时间 (`{value}`)")
            elif dt > moment:
                problems.append(
                    f"{rel}:{lineno}: `<meta name=\"{name_m.group(1)}\">` 在未来 ({value}) "
                    "—— 取时走 `commands run kb.time`"
                )
    return problems


def _body_problems(rel: str, suffix: str, text: str) -> list[str]:
    """正文层单文件: 非规范日期变体 (规范 token 不查未来; 代码上下文由 *body_lines 遮蔽)。"""
    if suffix == ".md":
        lines = _md_body_lines(text)
    elif suffix in (".html", ".htm"):
        lines = _html_body_lines(text)
    else:
        return []
    problems: list[str] = []
    for lineno, line in lines:
        if not line:
            continue
        for kind, detail in _scan_body_line(line):
            problems.append(f"{rel}:{lineno}: 正文日期体例 —— {kind}: {detail}")
    return problems


def check_metadata(root: Path, mb: Path, paths: list[Path] | None = None) -> list[str]:
    """元数据层单独入口 (日常编排走 collect_violations 的合并遍历); 可收窄到传入文件。"""
    today = now().date()
    moment = now()
    problems: list[str] = []
    for path in _iter_text_files(mb, paths):
        problems.extend(_meta_problems(rel_posix(path, root), path.suffix.lower(), _read(path), today, moment))
    return problems


def check_body(root: Path, mb: Path, paths: list[Path] | None = None) -> list[str]:
    """正文层单独入口 (日常编排走 collect_violations 的合并遍历); 可收窄到传入文件。"""
    problems: list[str] = []
    for path in _iter_text_files(mb, paths):
        problems.extend(_body_problems(rel_posix(path, root), path.suffix.lower(), _read(path)))
    return problems


def collect_violations(root: Path, mb: Path, files: list[str] | None = None) -> list[str]:
    """三层守卫合并 (顺序: 文件名 → 元数据 → 正文, 与无参逐字一致)。

    files=None 全量 (kb.check / 手工); 增量只扫传入清单。元数据 + 正文在**一次遍历**里完成:
    两轮 rglob 合一、每文件只读一次 —— 输出仍按「全部元数据行 → 全部正文行」分组, 保序不变
    (2026-11-09 计划 §02 附带算法优化, 合计约 -0.8s)。
    """
    paths = resolve_paths(root, mb, files)
    problems = check_filenames(root, mb, paths)
    today = now().date()
    moment = now()
    meta_problems: list[str] = []
    body_problems: list[str] = []
    for path in _iter_text_files(mb, paths):
        rel = rel_posix(path, root)
        suffix = path.suffix.lower()
        text = _read(path)
        meta_problems.extend(_meta_problems(rel, suffix, text, today, moment))
        body_problems.extend(_body_problems(rel, suffix, text))
    return problems + meta_problems + body_problems


# --------------------------------------------------------------------------- CLI


def _utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _three_lines(moment: datetime) -> str:
    return (
        f"date:  {moment.strftime(DATE_FMT)}\n"
        f"time:  {moment.strftime(TIME_FMT)}\n"
        f"stamp: {moment.strftime(STAMP_FMT)}"
    )


def main(argv: list[str] | None = None) -> int:
    _utf8_stdout()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "command", nargs="?", choices=("date", "time", "stamp", "check"), help="date / time / stamp / check; 省略则三行全打"
    )
    parser.add_argument("--check", action="store_true", help="日期守卫 (等价于 `check`)")
    parser.add_argument(
        "--files",
        nargs="*",
        metavar="PATH",
        help="日期守卫只查传入文件 (仓库根相对 POSIX; 提交闸门经 <changed:memory-bank/**> 展开) "
        "—— 缺省 / 空参仍全量 (兼容 kb.check 与手工全量调用)"
    )
    parser.add_argument("--safety", action="store_true", help="回答「无参跑我是否即真动作」(冒烟过滤用)")
    parser.add_argument("--quiet", action="store_true", help="只打印违规行")
    parser.add_argument("--root", help="仓库根 (默认向上找 .git)")
    parser.add_argument("--mb-dir", help="memory-bank 目录 (默认 <root>/memory-bank)")
    args = parser.parse_args(argv)

    # ! 必须在任何动作之前: 冒烟闸门用 `--safety` 探活。本脚本无参 = 只打印, 属 read-only-default,
    #   所以它会**留在**冒烟名单里, 随后被 `<脚本> --help` 跑一次 (argparse 天然支持)。
    if args.safety:
        print("read-only-default")
        return 0

    moment = now()
    if args.command == "date":
        print(moment.strftime(DATE_FMT))
        return 0
    if args.command == "time":
        print(moment.strftime(TIME_FMT))
        return 0
    if args.command == "stamp":
        print(moment.strftime(STAMP_FMT))
        return 0

    if args.check or args.command == "check":
        root = Path(args.root).resolve() if args.root else find_root()
        mb = resolve_mb_dir(root, args.mb_dir)
        if not mb.is_dir():
            sys.stderr.write(f"memory-bank 目录不存在: {mb}\n")
            return 2
        problems = collect_violations(root, mb, args.files)
        for p in problems:
            print(p)
        if problems:
            sys.stderr.write(
                f"\n日期守卫: {len(problems)} 项违规 —— 取时一律 `commands run kb.time`; "
                "确有需要豁免的机器数据用行内 `<!-- time:allow -->`。\n"
            )
            return 1
        if not args.quiet:
            print("日期守卫: 无违规。")
        return 0

    print(_three_lines(moment))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
