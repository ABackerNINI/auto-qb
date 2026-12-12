#!/usr/bin/env python3
"""`kb.step` / `kb.state` —— task YAML 机器区的状态机写入与只读校验 (P1, 计划 26-12-01-2202 §01/§03/§04)。

一次逻辑动作 = 一条命令: 取时(timekit 单点) / 找 topic 的唯一 task YAML / 校验 step 词表与迁移 /
写 step.updated + events[] + checksum / 级联 plan + issues HTML, 全部派生; agent 不手改机器区,
也不手动翻进度状态。

- `kb.step <address> <step-id> <state>` (`address` = task key/path, issue slug/path,
  plan topic/path 或旧 topic; 也可用 `--key/--issue/--plan` 显式给): `state` = open/done/blocked; `done` 必带 `--evidence`,
  `blocked` 必带 `--reason`(存进该 step 的 evidence)。同状态重复 = 幂等空操作(不写盘/不追加事件)。
  已知迁移: open→done/blocked, blocked→open/done; done 为步骤终态, 重开走显式迁移(本批不提供)。
  建档时未定义步骤(计划 `26-12-12-0713`): 带 `--define` 旗标可对现有 task **显式登记新步骤**
  (id 任意、state 词表同源、done/blocked 必填约束照旧), 走同一套 events+checksum+级联;
  无旗标对未知步骤保持 rc=1 (fail-fast, 拼错 id 不静默建档)。
- `kb.state --hold "<理由>"` / `kb.state --clear-hold`: 只改 hold, 写自己的 bookkeeping 事件
  (`step` 留空, `from`/`to` 记 hold 旧值/新值), 重算 checksum; 与 `kb.step` 同一套级联。
  hold 必须配 topic (`kb.state <topic> --hold ...`)。**自动 Done 的任务仍可设/清 hold** —— 工作
  形式完成但有意挂起时, 设 hold 重算为 In Progress, 清掉后自动回 Done; `kb.step` 仍不得写 Done
  任务, `Dropped` 任务拒绝一切写入。
- `kb.state --check [<topic>] [--require-wrap]`: 只读校验 checksum / 事件形态 / step 词表 /
  终态证据 / 状态与级联一致性(含关联 HTML) / task key 全局唯一 / 多 issue 的显式绑定
  (plan 或 kb.status adoption) / issue 与 task 的 doc-refs 双向回指 / plan 所列 issue 必须是
  本 task 已绑定且回指本 task 的 issue, 不写任何文件。`--require-wrap` (P4) 额外要求
  `Done` 的 task 必须有 `kb.wrap` 收尾事件 —— 漏记账从只读绿变成红, P5 提交闸门可直接挂接。
  已知记账命令 = `kb.step` / `kb.status` / `kb.state --hold|--clear-hold` / `kb.wrap`;
  `kb.wrap` 是 P2 加的零写面命令(只追加 bookkeeping 事件)。
- `kb.state --fix`: **P1 明确未实现**(仅迁移期才允许), 一律 rc=1, 绝不悄悄把手改 "洗白"。

命令成功静默(计划 26-12-10-1112 §04 第 3 步): `kb.step` 的零值断言行「剩余人工 0 项(判断 0 · 条件 0 · 机械 0)」
默认不打印, `NEXT:` 行动项照旧; 传 `--show-zero` 恢复该零值行(只加明细, 不改 rc/写盘语义)。

级联只遍历 task 的 `plan` + `issues[]` 显式绑定 (task_yaml.refs_of), 从不按 topic 分组。
级联与 HTML 写入复用 `flip_status._flip_plan` / `_flip_issue`(它们内部只用 `_common` 的
meta/badge/日志锚与 timekit 派生的时间戳), 本文件不建第二套状态实现。关联 ref 先过共享的
路径边界守卫: 必须落在 memory-bank 内且直属 plans/reports/issues, 越界/缺失在写盘前判红
(checksum 不是安全边界)。终态按词表域分口径:
task YAML 只经 `kb.status` 显式落 `Dropped`, plan/issue HTML 的 `Dropped`/`Superseded`
仍走 `kb.status`; 进度态由机器级联, 不手动翻。

退出码: 0 成功 / 1 拒绝或校验失败 (原因与下一步打在 stderr, 无 traceback、无半文件)。
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import task_address  # noqa: E402  (制品寻址单点: key/path/issue/plan/旧 topic + 歧义菜单)
import task_yaml  # noqa: E402  (机器区 schema / checksum / 派生状态单点)
import timekit  # noqa: E402  (时间单点: UTC+8 naive 墙钟)
from check_status_drift import BADGE_RE  # noqa: E402  (issue 徽标锚: 写侧读侧同一份)
from flip_status import (  # noqa: E402  (HTML 状态翻转单点, 不造第二套)
    _flip_issue, _flip_plan, issue_log_ready,
)
from _common import (  # noqa: E402
    DOC_KIND_ISSUE,
    DOC_KIND_PLAN,
    ISSUE_FILE_RE,
    find_root,
    html_meta,
    rel_posix,
    resolve_doc_path,
    resolve_mb_dir,
    split_refs,
)

STEP_TRANSITIONS = {
    "open": ("done", "blocked"),
    "blocked": ("open", "done"),
    "done": (),  # 步骤终态; 重开属于显式迁移, P1 不提供
}
HOLD_EVENTS = frozenset({"kb.state --hold", "kb.state --clear-hold"})
KNOWN_EVENT_COMMANDS = frozenset({"kb.step", "kb.status", "kb.wrap"}) | HOLD_EVENTS
EXPLICIT_HTML_TERMINALS = frozenset({"Dropped", "Superseded"})


def _fail(msg: str) -> int:
    sys.stderr.write(f"[STOP] {msg}\n")
    return 1


def _utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _locations(args) -> tuple[Path, Path]:
    root = Path(args.root).resolve() if args.root else find_root()
    return root, resolve_mb_dir(root, args.mb_dir)


def _task_for_topic(root: Path, mb: Path, address: str, *, kind: str = "") -> tuple[Path | None, dict | None, str]:
    """Thin wrapper over the shared resolver; legacy topic is a unique-hit alias only."""
    result = task_address.resolve_address(root, mb, address, kind=kind)
    if result.state != "ok":
        return None, None, result.error
    return result.path, result.data, ""


def _address_of(args) -> tuple[str, str]:
    """CLI 地址: 显式 --key/--issue/--plan 优先, 否则位置参数是地址 (旧 topic 照旧)。"""
    for flag, kind in (("key", "key"), ("issue", "issue"), ("plan", "plan")):
        value = getattr(args, flag, "")
        if value:
            return value, kind
    return (args.topic or ""), ""


def _reject_terminal(data: dict, topic: str, *, allow_done: bool = False) -> str:
    """Dropped 拒绝一切写入; 自动 Done 只接受 hold (步骤写入仍拒)。

    `allow_done=True` 仅供 `kb.state --hold/--clear-hold`: hold 的用途正是「工作已形式完成但
    有意挂起」, 设上后由 progress_status 重算为 In Progress, 清掉后自动回到 Done。
    """
    status = data["status"]
    if status == "Dropped":
        return f"topic {topic!r} 的 task 已显式 Dropped (终态) —— 不再接收 kb.step / kb.state --hold"
    if status == "Done" and not allow_done:
        return (f"topic {topic!r} 的 task 已自动 Done (终态) —— 步骤/证据已齐; "
                "如需重开步骤走显式迁移(本批未提供), 不要直接改机器区")
    return ""


def _link_target(ref: str, root: Path, mb: Path) -> tuple[Path | None, str, str, str]:
    """Resolve one claim-chain ref to a cascade target inside the memory bank.

    Shared boundary guard (F8): the resolved path must be under `mb.resolve()`,
    and a cascade target must be **directly** under `mb/plans`, `mb/reports` or
    `mb/issues`. An absolute or `..`-escaping ref is rejected here — checksum is
    not a security boundary, so this check does not depend on it.
    """
    path = resolve_doc_path(ref, root, mb)
    try:
        rel = path.resolve().relative_to(mb.resolve()).as_posix()
    except ValueError:
        return None, "", "", f"关联文档越界: {ref} → {path} 不在 memory-bank 内, 拒绝级联写入"
    parent, sep, tail = rel.partition("/")
    if not sep or "/" in tail or not tail.endswith(".html"):
        return None, "", "", (f"关联文档越界: {ref} → {rel} 不是 memory-bank/(plans|reports|issues) 直属 .html, 拒绝级联写入")
    if parent in ("plans", "reports"):
        return path, DOC_KIND_PLAN, "doc-status", ""
    if parent == "issues":
        return path, DOC_KIND_ISSUE, "issue-status", ""
    return None, "", "", f"关联文档越界: {ref} → {rel} 不在 plans/reports/issues 下, 拒绝级联写入"


def _linked_docs(data: dict, root: Path, mb: Path) -> list[tuple[str, Path | None, str, str, str]]:
    """[(ref, path, kind, meta 名, 越界诊断)] —— 只取 task 的 plan/issues 指向的 HTML。"""
    out = []
    for ref in task_yaml.refs_of(data):
        path, kind, meta_name, problem = _link_target(ref, root, mb)
        out.append((ref, path, kind, meta_name, problem))
    return out


def _link_problems(links: list[tuple[str, Path | None, str, str, str]]) -> list[str]:
    """级联前的只读预检: 关联的 plan/issue 必须在界内且有可改的状态锚 (显式终态除外)。"""
    problems: list[str] = []
    for ref, path, kind, meta_name, problem in links:
        if problem:
            problems.append(problem)
            continue
        if not path.is_file():
            problems.append(f"关联文档缺失: {ref} —— 先补回关联件或更新 task 的 plan/issues 字段")
            continue
        text = path.read_text(encoding="utf-8")
        current = html_meta(text, meta_name)
        if current is None:
            problems.append(f"{ref}: 缺 `{meta_name}` meta, 无法级联")
            continue
        if current in EXPLICIT_HTML_TERMINALS:
            continue  # 显式终态: kb.status 写入, 机器级联不覆盖
        if kind == DOC_KIND_ISSUE:
            if BADGE_RE.search(text) is None:
                problems.append(f"{ref}: 缺状态徽标 (check_status_drift.BADGE_RE), 无法级联")
            # 复用写侧的同一份锚做 dry run: -section 内的 ul, 不会误收下一个 h2 的 ul
            if not issue_log_ready(text):
                problems.append(f"{ref}: 缺「状态变更日志」节/ul(节内), 无法级联")
    return problems


def _cascade(data: dict, root: Path, mb: Path, moment, source: str) -> tuple[int, list[str]]:
    """把 task 的派生状态写到关联的 plan/issue HTML (复用 flip_status, 幂等)。"""
    target = data["status"]
    changed: list[str] = []
    for ref, path, kind, meta_name, problem in _linked_docs(data, root, mb):
        # 预检已在写 task YAML 之前拒绝越界/缺失; 这里只做防御性跳过, 绝不越界写盘
        if problem or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        current = html_meta(text, meta_name)
        if current in EXPLICIT_HTML_TERMINALS or current == target:
            continue
        if kind == DOC_KIND_PLAN:
            rc, _, did = _flip_plan(path, target, moment, root, mb)
        else:
            rc, _, did = _flip_issue(path, target, moment, root, source=source)
        if rc != 0:
            return rc, changed
        if did:
            changed.append(ref)
    return 0, changed


def _write_and_cascade(path: Path, data: dict, root: Path, mb: Path, moment, source: str) -> tuple[int, list[str]]:
    """预检通过才一次写 task YAML (step/events/status/checksum 同落), 再级联 HTML。"""
    links = _linked_docs(data, root, mb)
    problems = _link_problems(links)
    if problems:
        for problem in problems:
            sys.stderr.write(f"[STOP] {problem}\n")
        return 1, []
    try:
        task_yaml.write(path, data)
    except ValueError as exc:
        return _fail(f"task YAML 写入前校验失败(未落盘): {exc}"), []
    rc, changed = _cascade(data, root, mb, moment, source)
    return rc, changed


def do_step(args) -> int:
    _utf8_stdout()
    root, mb = _locations(args)
    address, kind = _address_of(args)
    if not address:
        return _fail(
            "必须给寻址: task key/path、issue slug/path、plan topic/path 或旧 topic "
            "(`commands run kb.step -- <key> <step-id> done --evidence '...'`)"
        )
    args.topic = address
    path, data, err = _task_for_topic(root, mb, address, kind=kind)
    if err:
        return _fail(err)
    assert data is not None and path is not None
    terminal = _reject_terminal(data, args.topic)
    if terminal:
        return _fail(terminal)

    step = next((s for s in data["steps"] if s["id"] == args.step_id), None)
    defining = step is None and getattr(args, "define", False)
    if step is None and not defining:
        known = ", ".join(s["id"] for s in data["steps"]) or "(空)"
        return _fail(
            f"topic {args.topic!r} 无步骤 {args.step_id!r} —— 现有步骤: {known}; "
            "确需登记新步骤用 --define 显式旗标 (计划 26-12-12-0713, 拼错 id 不静默建档)"
        )

    to = args.state
    if to not in task_yaml.STEP_STATES:
        return _fail(f"步骤状态 {to!r} 不在词表 ({' / '.join(task_yaml.STEP_STATES)}) —— "
                     "kb.step 只认 open/done/blocked")
    if to == "done" and not (args.evidence or "").strip():
        return _fail("done 必须带 --evidence '完成证据' —— 无证据的 done 不写盘")
    if to == "blocked" and not (args.reason or "").strip():
        return _fail("blocked 必须带 --reason '阻塞原因' —— 原因会存进该 step 的 evidence")

    if step is not None:
        frm = step["state"]
        if frm == to:
            print(f"步骤 {args.topic}/{args.step_id} 已是 {to} —— 幂等, 无改动 (不写盘、不追加事件)")
            return 0
        if to not in STEP_TRANSITIONS.get(frm, ()):
            allowed = " / ".join(STEP_TRANSITIONS.get(frm, ())) or "无(终态)"
            return _fail(
                f"非法迁移 {args.topic}/{args.step_id}: {frm} → {to} —— {frm} 只允许: {allowed}; "
                "重开已完成步骤属显式迁移(本批未提供)"
            )

    moment = timekit.now()
    stamp = moment.strftime(timekit.TIME_FMT)
    evidence = (args.evidence or "").strip() if to == "done" else (args.reason or "").strip() if to == "blocked" else ""
    if step is None:
        # --define 登记路径: 新步骤一次落位到目标 state; 事件 from 取词表内语义起点 open
        # (_event_problems 要求 kb.step 事件的 from/to 都在 STEP_STATES, 不引入空串新形态)
        frm = "open"
        steps = [dict(item) for item in data["steps"]]
        steps.append({"id": args.step_id, "state": to, "evidence": evidence, "updated": stamp})
    else:
        steps = []
        for item in data["steps"]:
            if item["id"] == args.step_id:
                steps.append({"id": item["id"], "state": to, "evidence": evidence, "updated": stamp})
            else:
                steps.append(dict(item))
    new_data = dict(data)
    new_data["steps"] = steps
    new_data["events"] = [
        *data["events"],
        {
            "time": stamp,
            "command": "kb.step",
            "step": args.step_id,
            "from": frm,
            "to": to
        },
    ]
    new_data["status"] = task_yaml.progress_status(new_data)

    rc, changed = _write_and_cascade(path, new_data, root, mb, moment, "kb.step")
    if rc != 0:
        return rc
    if step is None:
        head = f"已登记 {data['key']}/{args.step_id}: 登记即 {to}"
    else:
        head = f"已记账 {data['key']}/{args.step_id}: {frm} → {to}"
    print(f"{head} (events+checksum 同落, task status={new_data['status']}; 级联 {len(changed)} 份关联文档)")
    if getattr(args, "show_zero", False):
        print("剩余人工 0 项(判断 0 · 条件 0 · 机械 0)")
    print(f"NEXT: commands run kb.wrap --topic {data['key']} --did '一句话说清本轮做了什么'")
    return 0


def do_state(args) -> int:
    _utf8_stdout()
    if args.fix:
        return _fail(
            "--fix 在 P1 未实现(仅迁移期专用) —— 拒绝就地洗白手改: "
            "请把机器区恢复为事件可解释的状态后重跑 `commands run kb.state -- --check`; "
            "确需迁移请另开迁移批次, 不由本命令静默重写 checksum"
        )

    root, mb = _locations(args)
    address, kind = _address_of(args)
    if address:
        args.topic = address
    # 只有显式 --hold(即便是空串)/--clear-hold 才是写操作; 裸地址和无参都走只读 _check,
    # 否则 args.hold=None 会被当成 "" 静默清掉已有 hold (F1/F2)。
    mutation = args.hold is not None or args.clear_hold
    if args.check or not mutation:
        return _check(root, mb, args.topic, args.require_wrap, kind=kind)

    if not args.topic:
        return _fail("设置/清除 hold 必须给 topic: `commands run kb.state -- <topic> --hold '理由'`")
    if args.hold is not None and args.clear_hold:
        return _fail("--hold 与 --clear-hold 互斥")

    path, data, err = _task_for_topic(root, mb, args.topic, kind=kind)
    if err:
        return _fail(err)
    assert data is not None and path is not None
    terminal = _reject_terminal(data, args.topic, allow_done=True)
    if terminal:
        return _fail(terminal)

    new_hold = "" if args.clear_hold else (args.hold or "").strip()
    if args.hold is not None and not new_hold and not args.clear_hold:
        return _fail("--hold 的理由不能为空 —— 清除请显式用 --clear-hold")
    old_hold = data["hold"]
    if old_hold == new_hold:
        print(f"topic {args.topic!r} 的 hold 已是 {new_hold!r} —— 幂等, 无改动")
        return 0

    moment = timekit.now()
    command = "kb.state --clear-hold" if args.clear_hold else "kb.state --hold"
    new_data = dict(data)
    new_data["hold"] = new_hold
    new_data["events"] = [
        *data["events"],
        {
            "time": moment.strftime(timekit.TIME_FMT),
            "command": command,
            "step": "",
            "from": old_hold,
            "to": new_hold,
        },
    ]
    new_data["status"] = task_yaml.progress_status(new_data)

    rc, changed = _write_and_cascade(path, new_data, root, mb, moment, command)
    if rc != 0:
        return rc
    print(
        f"已记账 {command}: topic {args.topic!r} hold {old_hold!r} → {new_hold!r} "
        f"(bookkeeping 事件+checksum 同落, task status={new_data['status']}; 级联 {len(changed)} 份关联文档)"
    )
    return 0


def _raw_event_problems(raw: dict | None) -> list[str]:
    """看原文的事件键面 —— `read()` 会 normalize 缺字段成空串, 手改删键必须在这里抓。"""
    if not isinstance(raw, dict):
        return []
    events = raw.get("events")
    if events is None:
        return []
    if not isinstance(events, list):
        return ["events 必须是列表"]
    problems: list[str] = []
    for no, event in enumerate(events):
        if not isinstance(event, dict):
            problems.append(f"events[{no}]: 事件必须是映射")
            continue
        missing = [key for key in task_yaml.EVENT_FIELDS if key not in event]
        extra = [key for key in event if key not in task_yaml.EVENT_FIELDS]
        if missing or extra:
            problems.append(f"events[{no}]: 事件字段不全/多余 (缺={missing}, 多={extra})")
    return problems


def _event_problems(data: dict) -> list[str]:
    """事件形态: 字段齐、时间可解析、command 已知、step/from/to 语义与命令匹配。"""
    problems: list[str] = []
    step_ids = {step["id"] for step in data["steps"]}
    for no, event in enumerate(data["events"], 1):
        where = f"events[{no - 1}]"
        if not isinstance(event, dict):
            problems.append(f"{where}: 事件必须是映射")
            continue
        missing = [key for key in task_yaml.EVENT_FIELDS if key not in event]
        extra = [key for key in event if key not in task_yaml.EVENT_FIELDS]
        if missing or extra:
            problems.append(f"{where}: 事件字段不全/多余 (缺={missing}, 多={extra})")
            continue
        vals = {key: str(event[key]) for key in task_yaml.EVENT_FIELDS}
        try:
            datetime.strptime(vals["time"], timekit.TIME_FMT)
        except ValueError:
            problems.append(f"{where}: 时间 {vals['time']!r} 不合 timekit 格式 {timekit.TIME_FMT}")
        command = vals["command"]
        if command not in KNOWN_EVENT_COMMANDS:
            problems.append(f"{where}: 未知 command {command!r}")
        elif command == "kb.step":
            if vals["step"] not in step_ids:
                problems.append(f"{where}: step {vals['step']!r} 不在当前步骤表 (事件与步骤不一致)")
            if vals["from"] not in task_yaml.STEP_STATES or vals["to"] not in task_yaml.STEP_STATES:
                problems.append(f"{where}: step 事件 from/to 必须是 open/done/blocked")
        elif vals["step"]:
            problems.append(f"{where}: {command} 是 bookkeeping 事件, step 必须留空")
    return problems


def _has_adoption_event(data: dict, task_rel: str = "") -> bool:
    """多 issue 无 plan 时的合法豁免: kb.status 事件明确记过**本 task** 的认领。

    只接受 new_doc.py 写出的正向形态 `adopted by <key> (<path>)` /
    `adopted issue <slug> by <key> (<path>)`。退休/改派事件里的 `retired ... adopted by`
    (flip_status.py:117) 与 `Dropped; adopted by ...` (new_doc.py:1213) 是旧 task 的去向
    记账, 不能当成本 task 被认领 (F1/F5)。
    """
    key = str(data.get("key", ""))
    for event in data["events"]:
        if str(event.get("command", "")) != "kb.status":
            continue
        to = str(event.get("to", ""))
        if "retired" in to or "Dropped" in to:
            continue
        if to.startswith("adopted by "):
            owner, sep, tail = to[len("adopted by "):].partition(" (")
            path = tail[:-1] if sep and tail.endswith(")") else ""
            if owner == key or (task_rel and path == task_rel):
                return True
            continue
        if to.startswith("adopted issue ") and " by " in to:
            owner = to.split(" by ", 1)[1].split(" (", 1)[0]
            if owner == key:
                return True
    return False


def _doc_refs_of(path: Path, root: Path, mb: Path) -> set[Path]:
    """HTML 的 doc-refs → 归一化绝对路径集合 (root 相对 / mb 相对两种写法同义)。"""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return set()
    return {resolve_doc_path(ref, root, mb).resolve() for ref in split_refs(html_meta(text, "doc-refs") or "")}


def _check_one(path: Path, root: Path, mb: Path, require_wrap: bool = False) -> list[str]:
    """单份 task YAML 的只读体检; 返回问题行(空 = 绿)。"""
    problems: list[str] = []
    try:
        data = task_yaml.read(path)
    except ValueError as exc:
        return [f"{rel_posix(path, root)}: 不可读/不合 schema: {exc}"]
    label = rel_posix(path, root)
    if not task_yaml.verify_checksum(data):
        problems.append(f"{label}: checksum 不匹配 —— 机器区被手改, 请恢复或走迁移(不可用 --fix 洗白)")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        problems.append(f"{label}: 原文不可解析: {exc}")
        raw = None
    problems.extend(f"{label}: {p}" for p in _raw_event_problems(raw))
    problems.extend(f"{label}: {p}" for p in _event_problems(data))
    for step in data["steps"]:
        if step["state"] in ("done", "blocked") and not step["evidence"]:
            problems.append(f"{label}: step {step['id']!r} 为 {step['state']} 但缺证据/理由")
    if require_wrap and data["status"] == "Done" and not any(
        str(event.get("command", "")) == "kb.wrap" for event in data["events"]
    ):
        problems.append(
            f"{label}: Done 任务缺 kb.wrap 收尾事件 —— "
            "先 `commands run kb.wrap --topic <topic> --did '一句话'` 补记账 (P4/P5 闸门面)"
        )
    task_path = path.resolve()
    # Dropped 是显式终态: issues[] 由 I4/kb.status 管, 新加的绑定闸门 (1)/(2) 与闸门 (3)、
    # _issue_backref_problems 同口径一并豁免, 不因历史遗留绑定判红 (F2/F4)。
    if data["status"] != "Dropped":
        # P4 绑定闸门 (1): 多 issue 必须有显式 plan 或 kb.status adoption 事件兜底。
        if len(data["issues"]) > 1 and not data["plan"].strip() and not _has_adoption_event(data, label):
            problems.append(
                f"{label}: 多个绑定 issue ({len(data['issues'])}) 却无 plan 且无 kb.status adoption 事件 —— "
                "补 plan 或显式认领记账, 不要靠隐含 topic 分组"
            )
        # P4 绑定闸门 (2): task.issues[] 里的 issue 必须回指本 task (越界/缺失由 _link_problems 报, 这里不重复)。
        for ref in data["issues"]:
            issue_path, _, _, problem = _link_target(ref, root, mb)
            if problem or issue_path is None or not issue_path.is_file():
                continue
            if task_path not in _doc_refs_of(issue_path, root, mb):
                problems.append(
                    f"{label}: 绑定 issue 未回指本 task: {ref} 的 doc-refs 缺 {label} —— "
                    "issue 与 task 的认领链必须双向一致"
                )
    # P4 绑定闸门 (3): plan 列的合规 issue(文件存在) 必须属于 issues[] —— 不看 issue 是否回指本 task
    # (计划 26-12-07-0456 §P4/失败模式: 建 plan 忘 --issues 而 plan refs 单方面认领 issue 必须判红)。
    # 历史件豁免只保留「路径不存在/解析失败」这一支: 那种 issue 没有可核对的机器事实源, 跳过。
    if data["plan"].strip() and data["status"] != "Dropped":
        plan_path, _, _, problem = _link_target(data["plan"], root, mb)
        if not problem and plan_path is not None and plan_path.is_file():
            bound = {resolve_doc_path(ref, root, mb).resolve() for ref in data["issues"]}
            extra: list[str] = []
            for ref in split_refs(html_meta(plan_path.read_text(encoding="utf-8"), "doc-refs") or ""):
                if not ISSUE_FILE_RE.match(Path(ref).name):
                    continue
                issue_path, _, _, issue_problem = _link_target(ref, root, mb)
                if issue_problem or issue_path is None or not issue_path.is_file():
                    continue  # 无机器源的历史件豁免: 解析失败/文件不存在无从核对绑定
                if issue_path.resolve() not in bound:
                    extra.append(ref)
            if extra:
                problems.append(
                    f"{label}: plan doc-refs 多列未绑定 issue: {', '.join(extra)} —— "
                    "这些 issue 未进 task 的 issues[], 建 plan 时漏了 --issues 请显式认领"
                )
    expected = task_yaml.progress_status(data)
    if data["status"] not in (expected, "Dropped"):
        problems.append(
            f"{label}: status={data['status']!r} 与级联期望 {expected!r} 不一致 —— "
            "进度请用 kb.step / 自动级联, 终态 Dropped 走 kb.status"
        )
    if data["status"] == "Dropped":
        return problems  # 显式终态: 关联文档由各自 kb.status 管, 不参与级联对账
    for ref, linked, kind, meta_name, problem in _linked_docs(data, root, mb):
        if problem:
            problems.append(f"{label}: {problem}")
            continue
        if not linked.is_file():
            problems.append(f"{label}: 关联文档缺失: {ref}")
            continue
        current = html_meta(linked.read_text(encoding="utf-8"), meta_name)
        if current in EXPLICIT_HTML_TERMINALS:
            continue
        if current != expected:
            problems.append(
                f"{label}: {ref} 的 {meta_name}={current!r} 与级联期望 {expected!r} 不一致 —— "
                "关联文档进度由 kb.step 自动级联, 不要手动翻"
            )
    return problems


def _key_problems(mb: Path, root: Path) -> list[str]:
    """Global key uniqueness across every task YAML (I1/I6); never in `_check_one`.

    Uses the lenient reader so an unreadable/tampered file still contributes its
    stored key; empty keys are left to `_check_one` (schema) to report.
    """
    tasks = mb / "tasks"
    paths = sorted(p for p in tasks.glob("*.yaml") if not p.name.startswith("_")) if tasks.is_dir() else []
    owners: dict[str, list[Path]] = {}
    for path in paths:
        key = task_yaml.read_lenient(path).get("key", "")
        if key:
            owners.setdefault(key, []).append(path)
    problems: list[str] = []
    for key, group in sorted(owners.items()):
        if len(group) > 1:
            labels = ", ".join(rel_posix(p, root) for p in group)
            problems.append(f"task key 重复 {key!r}: {labels} —— 每个 task 必须全局唯一")
    return problems


def _issue_backref_problems(mb: Path, root: Path) -> list[str]:
    """P4 绑定闸门 (2) 反向: issue 认领的 task 必须在 issues[] 里回指本 issue (跨文件扫)。

    只认界内且真实存在的 mb/tasks/*.yaml; 越界/缺失交给既有链路校验, 这里不重复记账。
    用 lenient reader 避免把 tampered checksum 的二次诊断混进绑定闸门。
    """
    problems: list[str] = []
    issues = mb / "issues"
    paths = sorted(p for p in issues.glob("*.html") if not p.name.startswith("_")) if issues.is_dir() else []
    for issue in paths:
        try:
            refs = split_refs(html_meta(issue.read_text(encoding="utf-8"), "doc-refs") or "")
        except OSError:
            continue
        for ref in refs:
            task_path = resolve_doc_path(ref, root, mb).resolve()
            try:
                rel = task_path.relative_to(mb.resolve()).as_posix()
            except ValueError:
                continue
            parent, sep, tail = rel.partition("/")
            if not (sep and "/" not in tail and parent == "tasks" and tail.endswith(".yaml")):
                continue
            if tail.startswith("_") or not task_path.is_file():
                continue
            try:
                data = task_yaml.read_lenient(task_path)
            except (OSError, ValueError):
                continue
            if data.get("status") == "Dropped":
                continue  # 显式退休: issues[] 按 I4 清空, 旧 doc-refs 由 kb.status 单独管
            bound = {resolve_doc_path(r, root, mb).resolve() for r in data["issues"]}
            if issue.resolve() not in bound:
                problems.append(
                    f"{rel_posix(issue, root)}: 绑定 issue 未回指本 task 的反向断链 —— "
                    f"本件 doc-refs 认领 {rel}, 但该 task 的 issues[] 未列本件"
                )
    return problems


def _check(root: Path, mb: Path, topic: str | None, require_wrap: bool = False, *, kind: str = "") -> int:
    if topic:
        path, _, err = _task_for_topic(root, mb, topic, kind=kind)
        if err:
            return _fail(err)
        assert path is not None
        paths = [path]
    else:
        tasks = mb / "tasks"
        paths = sorted(p for p in tasks.glob("*.yaml") if not p.name.startswith("_")) if tasks.is_dir() else []
    problems: list[str] = []
    for path in paths:
        problems.extend(_check_one(path, root, mb, require_wrap))
    problems.extend(_key_problems(mb, root))
    problems.extend(_issue_backref_problems(mb, root))
    if problems:
        sys.stderr.write(f"[STOP] kb.state --check 判红 ({len(problems)} 条):\n")
        for problem in problems:
            sys.stderr.write(f"  {problem}\n")
        return 1
    print(f"kb.state --check OK: {len(paths)} 份 task YAML (checksum/事件/证据/级联全自洽, 只读未写盘)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    address_help = (
        "寻址 (按制品): task key / task YAML 路径 / issue slug 或 .html 路径 / "
        "plan topic 或 .html 路径 / 旧 task.topic (唯一命中才生效); 歧义列候选且零写入"
    )
    p_step = sub.add_parser("step", help="kb.step: 写步骤状态 + events + checksum + 级联")
    p_step.add_argument("topic", nargs="?", help=address_help)
    step_addr = p_step.add_mutually_exclusive_group()
    step_addr.add_argument("--key", help="显式按 task key 寻址")
    step_addr.add_argument("--issue", help="显式按 issue slug/路径寻址 (读 doc-refs)")
    step_addr.add_argument("--plan", help="显式按 plan topic/路径寻址 (读 task.plan)")
    p_step.add_argument("step_id", metavar="step-id")
    p_step.add_argument("state", help="open / done / blocked")
    p_step.add_argument("--evidence", help="done 必填: 完成证据")
    p_step.add_argument("--reason", help="blocked 必填: 阻塞原因(存进 step.evidence)")
    p_step.add_argument(
        "--define",
        action="store_true",
        help="显式登记新步骤: 目标步骤不存在时按 state 登记(仍受 evidence/reason 必填约束); "
        "漏旗标对未知步骤保持 rc=1; 终态(Done/Dropped)任务拒登记"
    )
    p_step.add_argument("--show-zero", action="store_true", help="打印零值断言行「剩余人工 0 项」(默认隐藏, NEXT 照旧)")
    p_step.add_argument("--root")
    p_step.add_argument("--mb-dir")

    p_state = sub.add_parser("state", help="kb.state: --check / --hold / --clear-hold / --fix(未实现)")
    p_state.add_argument("topic", nargs="?", help=address_help)
    state_addr = p_state.add_mutually_exclusive_group()
    state_addr.add_argument("--key", help="显式按 task key 寻址")
    state_addr.add_argument("--issue", help="显式按 issue slug/路径寻址 (读 doc-refs)")
    state_addr.add_argument("--plan", help="显式按 plan topic/路径寻址 (读 task.plan)")
    mode = p_state.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="只读校验 (可挂 kb.check)")
    mode.add_argument("--fix", action="store_true", help="P1 未实现, 一律 rc=1")
    mode.add_argument("--hold", help="设置 hold 理由 (需给 topic)")
    mode.add_argument("--clear-hold", action="store_true", help="清除 hold (需给 topic)")
    p_state.add_argument("--require-wrap", action="store_true", help="只读体检加验 Done 任务有 kb.wrap 事件 (P4/P5 闸门面)")
    p_state.add_argument("--root")
    p_state.add_argument("--mb-dir")

    args = parser.parse_args(argv)
    return do_step(args) if args.command == "step" else do_state(args)


if __name__ == "__main__":
    raise SystemExit(main())
