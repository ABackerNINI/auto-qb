#!/usr/bin/env python3
"""`kb.status` —— 翻转文档状态 (计划 memory-bank/plans/26-10-17-0527 P2, §03; issue 分支 W4 收编,
计划 26-11-07-0549 D5)。

一次逻辑动作 = 一条命令: 取时 (timekit 单点) / 载体探测 / 词表校验 (单点 import) /
改状态行 / 自动抬 doc-updated 或 Updated, 全部派生; 终态提醒内嵌在输出里
(Done → 同专题切片迁出 / Summary 收口 / issue 修法·理由·指向), 不必另开一次编辑。

载体与词表 (单点: `_common.DOC_KIND_*` / `DOC_KIND_STATUSES`):
- 计划 / 报告 (`plans|reports/*.html`): `doc-status` 5 词表, 翻转抬 `doc-updated` (stamp)
- 任务档案 (`tasks/*.md`): `**Status:**` 4 词表, 翻转抬 `**Updated:**` (日期)
- task 机器档案 (`tasks/*.yaml`, P1 计划 26-12-01-2202): 4 词表但**只允许显式落 `Dropped`** ——
  进度态 (Open / In Progress / Done) 由 `kb.step` 写 + 自动级联; `Superseded` 不属于 task 词表,
  请翻 plan/issue HTML。翻转先清 `issues[]` 并写退休/去向事件、再写状态翻转, 一次落盘
  (`--adopted-by` 给去向), 重算 checksum, 幂等不追加。
- issue (`issues/*.html`): `issue-status` 5 词表 (与 doc-* 制品同一单点 `DOC_STATUSES`) ——
  状态徽标 + issue-status meta **两处一次改** (徽标锚 = check_status_drift.BADGE_RE, tier B
  机检的同一份正则, 漏改任一处当轮判红) + 「状态变更日志」节追加一行
- 会话切片 (`active-context/*.md`): **无状态** —— 拒绝并指路迁出流程 (切片走 kb.wrap)

幂等与 fail-fast (黄金法则): 同状态翻转 = 幂等无改动 (不追加日志行、不抬时间戳);
词表外值 / 载体不认识 / 缺徽标或 meta / 缺「状态变更日志」节一律 rc=1 拒绝, 且校验全部
先于写盘 (不落半文件 —— 徽标/meta 只改其一正是 tier B 要抓的病态)。
(2026-11-08 重构 W3: 翻转后重建索引的步骤已退役 —— 改面四族的 `_index.md` 随低价值层
移除, kb.status 不再重建任何索引, 见 `_common.rebuild_index` 的收口注记。)
末尾输出契约 (§5.4): 「【条件】」行动项照旧打印; 计数行「剩余人工 N 项(判断 0 · 条件 b · 机械 0)」
在 b=0 (全零值)时默认隐藏, b 非 0 时照旧; `--show-zero` 恢复全零值行(只加明细, 不改 rc/写盘语义)。

用法 (从仓库根; `<skill-dir>` = 加载 memory-bank skill 时它实际所在的目录):
    python <skill-dir>/scripts/flip_status.py <path> <to>
    python <skill-dir>/scripts/flip_status.py --root <dir> --mb-dir <dir> <path> <to>
退出码: 0 成功 / 1 拒绝或校验失败 (原因与下一步打在输出里)
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import task_yaml  # noqa: E402  (task YAML schema/checksum 单点, P1 终态入口)
import timekit  # noqa: E402  (时间单点: UTC+8 naive 墙钟, 与 kb.time 同源)
from check_status_drift import BADGE_RE  # noqa: E402  (徽标锚单点: 写侧与 tier B 读侧同一份正则)
from _common import (  # noqa: E402
    DOC_KIND_CN,
    DOC_KIND_ISSUE,
    DOC_KIND_PLAN,
    DOC_KIND_SLICE,
    DOC_KIND_STATUSES,
    DOC_KIND_TASK,
    SLICE_DIR,
    SLICE_FILE_RE,
    TASK_STATUSES,
    TERMINAL_DOC_STATUSES,
    detect_doc_kind,
    find_root,
    html_meta,
    md_field,
    rel_posix,
    resolve_doc_path,
    resolve_mb_dir,
    set_html_meta,
    set_md_field,
    sync_body_meta,
)

# 终态的子集 (两个词表的并集口径: 5 词表的完结态; 档案 4 词表的完结态 = Done/Dropped,
# 不在 TERMINAL_DOC_STATUSES 里的 "Superseded" 是制品专属, 对档案无意义)
TASK_TERMINAL = frozenset({"Done", "Dropped"})

# task YAML 显式终态唯一入口 (P1, 计划 26-12-01-2202 §01 I3): 进度态一律由 kb.step/自动级联写,
# 这里只接受 Dropped; 五个进度/终态词各有明确指路。
TASK_YAML_PROGRESS_POINTER = {
    "Open":
        "任务启动由 `commands run kb.step -- <topic> <step-id> done|blocked ...` 驱动",
    "In Progress":
        "进度由 kb.step 自动级联, 不要手动翻",
    "Done":
        "步骤全 done + 证据 + 无 hold 时由 kb.step 自动 Done; 请用 `commands run kb.step -- <topic> <step-id> done --evidence '...'` 补齐步骤, 不要手动翻; 建档时未定义步骤(steps 为空)的 task 加 `--define` 旗标登记收口步 (计划 26-12-12-0713)",
    "Superseded":
        "Superseded 不属于 task 4 词表 —— 请翻 plan/issue HTML (`kb.status <html> Superseded`)",
}


def _flip_task_yaml(path: Path, to: str, moment, root: Path, adopted_by: str = "", show_zero: bool = False) -> int:
    """task YAML 终态入口: 只接受 Dropped; 退休事件先于状态翻转, 一次写落盘。"""
    try:
        data = task_yaml.read(path)
    except ValueError as exc:
        return _fail(f"{rel_posix(path, root)}: task YAML 不可读/不合 schema: {exc}")
    if to not in TASK_STATUSES:
        if to == "Superseded":
            return _fail(TASK_YAML_PROGRESS_POINTER[to])
        return _fail(f"状态 {to!r} 不在 task 4 词表 ({' / '.join(TASK_STATUSES)}) —— "
                     "task YAML 只允许显式落 Dropped")
    if to != "Dropped":
        return _fail(f"task YAML 不能手动翻 {to}: {TASK_YAML_PROGRESS_POINTER[to]}")
    current = data["status"]
    if current == "Dropped":
        print("状态已是 Dropped —— 幂等, 无改动 (不写盘、不追加事件)")
        print()
        _print_remaining(0, show_zero=show_zero)
        return 0
    new_data = dict(data)
    new_data["status"] = "Dropped"
    retired_issues = list(data["issues"])
    new_data["issues"] = []  # I4: 退休 task 不再认领任何 issue, 避免状态级联误翻
    stamp = moment.strftime(timekit.TIME_FMT)
    events = list(data["events"])
    # P2: 先写"清空 issues[] / 认领去向"事件, 再写状态翻转事件; 两者同一次 write() 落盘,
    # 失败不落半文件. --adopted-by 由 P3 迁移/显式退休传入去向 (新 task key 或路径).
    if retired_issues or adopted_by:
        detail = f"retired; issues[] cleared ({', '.join(retired_issues) or '-'})"
        if adopted_by:
            detail += f"; adopted by {adopted_by}"
        events.append(
            {
                "time": stamp,
                "command": "kb.status",
                "step": "",
                "from": ", ".join(retired_issues),
                "to": detail,
            }
        )
    events.append({
        "time": stamp,
        "command": "kb.status",
        "step": "",
        "from": current,
        "to": "Dropped",
    })
    new_data["events"] = events
    try:
        task_yaml.write(path, new_data)
    except ValueError as exc:
        return _fail(f"{rel_posix(path, root)}: 写入前校验失败(未落盘): {exc}")
    print(f"已翻转 {rel_posix(path, root)}: task status {current} → Dropped (bookkeeping 事件 + checksum 同落)")
    print()
    _print_remaining(0, show_zero=show_zero)
    return 0


def _fail(msg: str) -> int:
    sys.stderr.write(f"[STOP] {msg}\n")
    return 1


def _utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _same_topic_slices(mb: Path, topic: str) -> list[Path]:
    """同专题切片 (文件名 `<stamp>-<topic>.md`; endswith 精确匹配, 不误伤更长 slug)。"""
    if not topic:
        return []
    return sorted(p for p in (mb / SLICE_DIR).glob(f"*-{topic}.md") if SLICE_FILE_RE.match(p.name))


def _flip_plan(path: Path, to: str, moment, root: Path, mb: Path) -> tuple[int, list[str], bool]:
    """计划/报告: doc-status 翻转 + 抬 doc-updated (stamp)。返回 (rc, 条件提醒, 是否有改动)。"""
    text = path.read_text(encoding="utf-8")
    current = html_meta(text, "doc-status")
    if current is None:
        return _fail(f"{rel_posix(path, root)}: 缺 `doc-status` meta —— 先补上再翻转"), [], False
    if current == to:
        return 0, [], False  # 幂等: 不抬时间戳 (main 统一打印)
    text = set_html_meta(text, "doc-status", to)
    text = set_html_meta(text, "doc-updated", moment.strftime("%y-%m-%d-%H%M"))
    text = sync_body_meta(text, "doc-status", to)
    text = sync_body_meta(text, "doc-updated", moment.strftime("%y-%m-%d-%H%M"))
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"已翻转 {rel_posix(path, root)}: doc-status {current} → {to} (doc-updated 已抬)")

    hints: list[str] = []
    if to in TERMINAL_DOC_STATUSES:
        topic = html_meta(text, "doc-topic") or ""
        slices = _same_topic_slices(mb, topic)
        if slices:
            names = ", ".join(rel_posix(p, root) for p in slices)
            hints.append(
                f"同专题切片 {len(slices)} 份 ({names}) —— 专题已完结, 蒸馏/迁出 active-context "
                "(只住活切片): 有结论的迁 testing/baselines/ 或专题目录, 无结论的直接删"
            )
        else:
            hints.append(f"无同专题切片可迁出 (doc-topic={topic!r}); 如另有手工切片, 收尾统一走 kb.wrap")
    return 0, hints, True


def _flip_task(path: Path, to: str, moment, root: Path) -> tuple[int, list[str], bool]:
    """任务档案: **Status:** 翻转 + 抬 **Updated:** (日期)。返回 (rc, 条件提醒, 是否有改动)。"""
    text = path.read_text(encoding="utf-8")
    current = md_field(text, "Status")
    if current is None:
        return _fail(f"{rel_posix(path, root)}: 头部区缺 `**Status:**` 行 —— 先补上再翻转"), [], False
    if current == to:
        return 0, [], False  # 幂等
    text = set_md_field(text, "Status", to)
    text = set_md_field(text, "Updated", moment.strftime("%Y-%m-%d"))
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"已翻转 {rel_posix(path, root)}: Status {current} → {to} (**Updated:** 已抬)")

    hints: list[str] = []
    if to in TASK_TERMINAL:
        summary = md_field(text, "Summary") or ""
        hints.append(f"Summary 收口 (裁定 A1: 首次追加进度时精修, 可选不计步): 当前 = 「{summary}」; "
                     "完结时精修成一句结论 —— 空/糙的摘要比待提交更伤续作")
    return 0, hints, True


# issue 终态提醒 (W4): 与计划/档案的终态提醒同一输出面 (【条件】行), 措辞钉住收尾动作。
# Done 对齐标准档模板的「修复后补充」小节 (实际修法/验证方式/测试数字); Dropped/Superseded
# 的理由与指向补在状态变更日志 (行内或再追加一行), 机械行只记翻转本身。
ISSUE_TERMINAL_HINTS = {
    "Done": "补「实际修法 / 验证方式」到正文 (标准档写「修复后补充」小节) —— 日志行只记了状态翻转,"
            " 怎么修的、验证数字是多少要落在正文",
    "Dropped": "在状态变更日志补写明放弃理由 (为何不修 / 不再修)",
    "Superseded": "在状态变更日志补写明指向 (被哪件收编 / 替代)",
}

# 「状态变更日志」节标题锚 (模板 light §04 / standard §07 与存量件同款 `<h2>…状态变更日志</h2>`;
# 形态同 bump_doc.CHANGELOG_H2_RE 的 `变更记录` 锚)。TOC 里的同文名链接不匹配 —— 只认 h2。
ISSUE_LOG_H2_RE = re.compile(r"<h2[^>]*>(?:(?!</h2>).)*状态变更日志(?:(?!</h2>).)*</h2>", re.DOTALL)
NEXT_H2_RE = re.compile(r"<h2\b")


def _append_issue_log(text: str, current: str, to: str, date: str, source: str = "kb.status") -> str | None:
    """「状态变更日志」节的 ul 末尾追加一行 `<li>YYYY-MM-DD — 状态 A → B（<source>）</li>`。

    `source` 默认 `kb.status` (既有调用方零改动); 机器级联传入真实命令 (`kb.step` /
    `kb.state --hold`), 不把自动写入误记成手工翻转。

    节按标题锚定位, 追加行缩进对齐节内已有 li; **节或 ul 缺失返回 None** (调用方 fail-fast ——
    不猜位置硬塞, 同 kb.bump 对无变更记录段的纪律); 只追加, 已有行零触碰。
    """
    m = ISSUE_LOG_H2_RE.search(text)
    if not m:
        return None
    nxt = NEXT_H2_RE.search(text, m.end())
    sec_end = nxt.start() if nxt else len(text)
    section = text[m.end():sec_end]
    ul = re.search(r"<ul>.*?</ul>", section, re.DOTALL)
    if not ul:
        return None
    body = ul.group(0)
    ind = re.search(r"\n([ \t]*)<li>", body)
    pad = ind.group(1) if ind else "  "  # 空 ul 缩退 2 空格
    row = f"{pad}<li>{date} — 状态 {current} → {to}（{source}）</li>"
    inner = body[4:-5].rstrip()  # 剥 <ul>/</ul> 与尾白, 闭合形态保持
    new_ul = f"<ul>{inner}\n{row}\n</ul>"
    new_section = section[:ul.start()] + new_ul + section[ul.end():]
    return text[:m.end()] + new_section + text[sec_end:]


def issue_log_ready(text: str) -> bool:
    """Dry run of `_append_issue_log` — preflight uses the exact same anchors as the write.

    Bounded at the next `<h2>` by `_append_issue_log`, so a `<ul>` in a *later*
    section cannot make preflight pass and then fail `_flip_issue` after the
    machine zone has already been written.
    """
    return _append_issue_log(text, "preflight", "preflight", "1970-01-01") is not None


def _flip_issue(path: Path, to: str, moment, root: Path, *, source: str = "kb.status") -> tuple[int, list[str], bool]:
    """issue: 状态徽标 + issue-status meta 两处一次改 + 状态变更日志追加一行 (W4, 计划 26-11-07-0549 D5)。

    返回 (rc, 条件提醒, 是否有改动)。三处锚 (meta / 徽标 / 日志节) **全部先验后写**: 徽标锚 =
    check_status_drift.BADGE_RE (tier B 机检的同一份正则 —— 写侧漏改任一处, tier B 当轮判红);
    日志节按标题锚定位, 缺节不硬塞 (同 kb.bump 对无变更记录段的纪律)。不抬时间戳 —— issue 无
    doc-updated 机制, 留痕就是日志行本身。`source` 写入日志行的来源括注 (机器级联传真实命令)。
    """
    text = path.read_text(encoding="utf-8")
    current = html_meta(text, "issue-status")
    if current is None:
        return _fail(f"{rel_posix(path, root)}: 缺 `issue-status` meta —— 先补上再翻转"), [], False
    if current == to:
        return 0, [], False  # 幂等: 不追加日志行 (main 统一打印)
    badge = BADGE_RE.search(text)
    if badge is None:
        return _fail(
            f"{rel_posix(path, root)}: 状态徽标缺失 (封面「状态」项无 `<span class=\"badge\">`) —— "
            "issue 翻转必须徽标与 meta 两处一致 (check_status_drift tier B 机检), 不做只改一半的翻转; "
            "先补徽标再翻"
        ), [], False
    dated = _append_issue_log(text, current, to, moment.strftime("%Y-%m-%d"), source)
    if dated is None:
        return _fail(
            f"{rel_posix(path, root)}: 无「状态变更日志」节 (或节内无 ul) —— 翻转不硬塞: "
            "补一节 `<h2>状态变更日志</h2>` + `<ul>` 后再翻, 或直改徽标与 issue-status meta"
        ), [], False
    # 两处改 + 日志行, 全是内存串操作、写盘在最后 (任一锚缺失都已在上面 fail-fast, 不落半文件):
    # 徽标替换用原文上的位置锚 (BADGE_RE 组 1 的文本 span), 必须最先做; meta 走正则替换; 日志行
    # 按节锚追加 —— 徽标/meta 的改动不影响日志节定位, 追加在改后的文本上重算一次即可。
    text = text[:badge.start(1)] + to + text[badge.end(1):]
    text = set_html_meta(text, "issue-status", to)
    dated = _append_issue_log(text, current, to, moment.strftime("%Y-%m-%d"), source)
    path.write_text(dated, encoding="utf-8", newline="\n")
    print(f"已翻转 {rel_posix(path, root)}: issue-status {current} → {to} (徽标 + meta 两处一致, "
          "状态变更日志已追加一行)")

    hints: list[str] = []
    if to in TERMINAL_DOC_STATUSES:
        hints.append(f"issue 翻 {to}: {ISSUE_TERMINAL_HINTS[to]}")
    return 0, hints, True


def _print_remaining(condition_count: int, show_zero: bool = False) -> None:
    """§5.4 输出契约: 【条件】行动项永远打印; 计数行仅非 0 或显式 --show-zero 时打印 (命令成功静默)。"""
    if show_zero or condition_count:
        print(f"剩余人工 0 项(判断 0 · 条件 {condition_count} · 机械 0)")
    if condition_count:
        print("【条件】终态提醒见上 (切片迁出 / Summary 收口 / issue 修法·理由·指向) "
              "—— 做与不做都不拦提交, 但做完更干净")


def main(argv: list[str] | None = None) -> int:
    _utf8_stdout()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", help="文档路径 (绝对 / 仓库根相对 / memory-bank 相对, 三种都认)")
    parser.add_argument("to", help="目标状态 (计划/报告/issue 5 词表; 档案 4 词表; 单点 import 校验)")
    parser.add_argument(
        "--adopted-by",
        default="",
        help="task YAML 退休时写入去向事件 (新 task key/路径; 仅 Dropped 分支生效)",
    )
    parser.add_argument("--show-zero", action="store_true", help="打印全零值计数行(默认隐藏; 非 0 条件计数与【条件】照旧)")
    parser.add_argument("--root", help="仓库根 (默认向上找 .git)")
    parser.add_argument("--mb-dir", help="memory-bank 目录 (默认 <root>/memory-bank)")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve() if args.root else find_root()
    mb = resolve_mb_dir(root, args.mb_dir)

    path = resolve_doc_path(args.path, root, mb)
    if not path.is_file():
        return _fail(f"文件不存在: {rel_posix(path, root)} —— 路径三形态 (绝对/仓库根相对/mb 相对) 都不命中")

    moment = timekit.now()
    # P1: task YAML 走 4 词表的 Dropped-only 终态入口; 进度态一律 kb.step/自动级联。
    # 安全: 必须先钉住在 <mb>/tasks 直属层 —— 否则 `..`/绝对路径可让这里改写外部 YAML,
    # 绕过 detect_doc_kind 的 memory-bank 边界 (与所有其它载体的边界纪律一致)。
    if path.suffix == ".yaml":
        try:
            rel_task = path.resolve().relative_to((mb / "tasks").resolve()).as_posix()
        except ValueError:
            return _fail(
                f"拒绝改写 task YAML: {rel_posix(path, root)} 不在 memory-bank/tasks/ 内 "
                "(绝对路径或 `..` 越界); 只接受 memory-bank/tasks 直属下的 .yaml"
            )
        if "/" in rel_task or rel_task.startswith("_"):
            return _fail(f"拒绝改写 task YAML: {rel_posix(path, root)} 不在 memory-bank/tasks 直属层")
        return _flip_task_yaml(
            path, args.to, moment, root, adopted_by=(args.adopted_by or "").strip(), show_zero=args.show_zero
        )

    kind = detect_doc_kind(path, mb)
    if kind == DOC_KIND_SLICE:
        return _fail(
            "会话切片无状态可翻 (拍板: 切片统一由 kb.wrap 收尾处理) —— "
            '续作抬最后活动/追加 R 行走 commands run kb.wrap --topic <slug> --did ".."; '
            "专题完结的切片蒸馏/迁出, 不是改状态"
        )
    if kind not in DOC_KIND_STATUSES:
        return _fail(
            f"载体不在改面范围: {rel_posix(path, root)} "
            f"(只认 plans|reports/tasks/active-context/issues 四类; 当前识别为 {DOC_KIND_CN.get(kind, kind) or '未知'})"
        )

    # --- 词表校验 (fail-fast: 之后假定状态合法; 词表纪律的活体校验在 gen_doc_map --check)
    statuses = DOC_KIND_STATUSES[kind]
    if args.to not in statuses:
        return _fail(
            f"状态 {args.to!r} 不在 {DOC_KIND_CN[kind]}词表 ({' / '.join(statuses)}) —— "
            "单点 import, 别凭记忆写 (词表纪律的活体校验在 gen_doc_map --check)"
        )

    if kind == DOC_KIND_PLAN:
        rc, hints, changed = _flip_plan(path, args.to, moment, root, mb)
    elif kind == DOC_KIND_ISSUE:
        rc, hints, changed = _flip_issue(path, args.to, moment, root)
    else:  # DOC_KIND_TASK
        rc, hints, changed = _flip_task(path, args.to, moment, root)
    if rc != 0:
        return rc
    if not changed:
        print(f"状态已是 {args.to} —— 幂等, 无改动 (不抬时间戳、不追加日志行)")
        print()
        _print_remaining(0, show_zero=args.show_zero)
        return 0

    # (2026-11-08 重构 W3: 翻转后重建索引的步骤已退役 —— 改面四族的 `_index.md` 随低价值层
    # 移除 (D4/D5), kb.status 不再重建任何索引, 也不会重新生已删索引。)

    print()
    _print_remaining(len(hints), show_zero=args.show_zero)
    for hint in hints:
        print(f"【条件】{hint}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
