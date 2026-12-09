#!/usr/bin/env python3
"""`kb.wrap` —— 收尾的机器区记账 (P2, 计划 26-12-01-2202 §01 I5 / D24)。

P2 起**不再建/抬 active-context 切片, 也不改存量 `.md` 档案**: 存量切片与档案冻结只读,
active 视图由 `kb.active` 每次现算 (见 `gen_active_recent.py`)。收尾只在机器区留一条
`kb.wrap` bookkeeping 事件: 走 `task_yaml.append_event` 单点, events + checksum 同落,
`kb.state --check` 认得该命令。无对应 task YAML 时只给建档提示, 一个字都不写。

- 记账: 按制品寻址 (`--topic`/`--key`/`--issue`/`--plan` 四选一; 给了 `--archive` 时它兼作兜底地址) → 唯一 task YAML → 追加事件
  (task key / task YAML 路径 / issue slug 或 .html 路径 / plan topic 或 .html 路径 / 旧 topic 唯一命中; 歧义列候选且零写入)
  (`step` 留空, `to` 记本轮 `--did`); 同 did 连续调用幂等, 不重复记账。
- 清单: 末尾输出剩余收尾清单 (基线? 新坑? 债务转告?) —— 收尾知识内嵌, 不必重读 DoD。
- 状态漂移: 尾部跑 check_status_drift 打印 D 清单 (空打「无」) —— 只提示不拦截, wrap
  退出码不因此改变; 硬拦档 (A/B/异常) 非空时附一行 kb.status 提示。

用法 (从仓库根; `<skill-dir>` = 加载 memory-bank skill 时它实际所在的目录):
    python <skill-dir>/scripts/wrap_session.py --topic <key|issue-slug|plan-topic|旧topic> --did "一句话说清本轮做了什么"
    python <skill-dir>/scripts/wrap_session.py --key <task-key> --did ..
    python <skill-dir>/scripts/wrap_session.py --issue <slug|issues/*.html> --did ..
    python <skill-dir>/scripts/wrap_session.py --plan <topic|plans/*.html> --did ..
    python <skill-dir>/scripts/wrap_session.py --topic <旧topic> --archive <兜底地址> --did ..
    python <skill-dir>/scripts/wrap_session.py --root <dir> --mb-dir <dir> --topic .. --did ..
退出码: 0 成功 (含「无 task YAML, 提示后零写入」) / 1 参数或校验失败 (原因与下一步打在输出里)
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import task_address  # noqa: E402  (制品寻址单点: key/path/issue/plan/旧 topic + 歧义菜单)
import task_yaml  # noqa: E402  (机器区记账单点: append_event / write / checksum)
import timekit  # noqa: E402  (时间单点: UTC+8 naive 墙钟, 与 kb.time 同源)
from _common import find_root, rel_posix, resolve_mb_dir  # noqa: E402

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _fail(msg: str) -> int:
    sys.stderr.write(f"[STOP] {msg}\n")
    return 1


def _utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _find_task(root: Path, mb: Path, addresses, *, kind: str = "") -> tuple[Path | None, dict | None, str]:
    """Thin wrapper over the shared resolver; not-found -> (None, None, '') hint path."""
    result = task_address.resolve_first(root, mb, addresses, kind=kind)
    if result.state in ("ambiguous", "error"):
        return None, None, result.error
    if result.state == "none":
        return None, None, ""
    return result.path, result.data, ""


def _looks_like_path(address: str) -> bool:
    return "/" in address or "\\" in address or address.endswith((".yaml", ".html"))


def main(argv: list[str] | None = None) -> int:
    _utf8_stdout()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    address_help = (
        "寻址 (按制品): task key / task YAML 路径 / issue slug 或 .html 路径 / plan topic 或 .html 路径 / "
        "旧 topic (唯一命中才生效); 与 --key/--issue/--plan 四选一; 歧义列候选且零写入"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--topic", help=address_help)
    group.add_argument("--key", help="显式按 task key 寻址")
    group.add_argument("--issue", help="显式按 issue slug/路径寻址 (读 doc-refs)")
    group.add_argument("--plan", help="显式按 plan topic/路径寻址 (读 task.plan)")
    parser.add_argument("--archive", help="兼容旧调用的 topic 兜底键 (P2 起不改存量 .md 档案)")
    parser.add_argument("--did", required=True, help="一句话: 本轮做了什么 (bookkeeping 事件的 to 值)")
    parser.add_argument("--root", help="仓库根 (默认向上找 .git)")
    parser.add_argument("--mb-dir", help="memory-bank 目录 (默认 <root>/memory-bank)")
    args = parser.parse_args(argv)

    address, kind = next(
        ((value, flag) for flag, value in (("key", args.key), ("issue", args.issue), ("plan", args.plan)) if value),
        (args.topic, ""),
    )
    for flag, value in (("--topic/--key/--issue/--plan", address), ("--archive", args.archive)):
        if value is not None and not _looks_like_path(value) and not SLUG_RE.match(value):
            return _fail(f"{flag} 必须是 kebab (小写英文数字 + 短横线) 或制品路径: {value!r}")
    did = args.did.strip()
    if not did:
        return _fail("--did 必须是非空摘要 —— 空摘要不留 bookkeeping 事件")

    root = Path(args.root).resolve() if args.root else find_root()
    mb = resolve_mb_dir(root, args.mb_dir)
    path, data, err = _find_task(root, mb, (address, ), kind=kind)
    if err:
        return _fail(err)
    # --archive 是旧调用的兜底 topic, 不继承 --key/--issue/--plan 的显式类型.
    if (path is None or data is None) and args.archive is not None:
        path, data, err = _find_task(root, mb, (args.archive, ))
        if err:
            return _fail(err)
    if path is None or data is None:
        print(
            f"[提示] 未找到寻址 {address!r} 的 task YAML —— 本命令只做机器区记账, "
            "不建/不改 active-context 切片与存量 .md 档案; 先 `commands run kb.new -- plan|issue|task ...` "
            "建件后重跑 (本次零写入)"
        )
    else:
        last = data["events"][-1] if data["events"] else {}
        if last.get("command") == "kb.wrap" and not last.get("step") and last.get("to") == did:
            print(f"kb.wrap 事件已记过 {did!r} —— 幂等, 无改动 (不写盘)")
        else:
            try:
                updated = task_yaml.append_event(data, "kb.wrap", timekit.now(), to=did)
                task_yaml.write(path, updated)
            except (OSError, ValueError) as exc:
                return _fail(f"kb.wrap 记账失败(未落盘): {exc}")
            print(f"已追加 kb.wrap bookkeeping 事件 {rel_posix(path, root)} "
                  f"(events+checksum 同落; 零切片/零存量档案写入)")

    print()
    print("剩余人工 1 项(判断 0 · 条件 1 · 机械 0)")
    print(
        "【条件】涉码轮 → commands run test.full -- --reason \"涉码轮全量复核\", 数字誊写新基线切片 (裁定 A4; "
        "WARN:档案/切片正文一律「全绿(见 kb.baseline)」不抄数字 —— 判据族 B 只拦新增); "
        "踩到新坑 → 写 pitfalls/<类>/<主题>.md; cap 债务转告用户另开会话清理"
    )
    print("【可选】切片摘要/档案 Summary 精编 (复杂会话, 不计步)")

    # --- 状态漂移扫描 (清单只提示, 不拦截: 不改变 wrap 的退出码与结果)
    import check_status_drift  # noqa: PLC0415  (同进程 import)

    gate_b, anomalies, gate_d = check_status_drift.collect_tiers(mb)
    print()
    print("状态漂移扫描 (check_status_drift; 只提示, 不拦截):")
    for label, rows in (("D 清单: 完成断言", gate_d), ):
        if not rows:
            print(f"  [{label}] 无")
            continue
        print(f"  [{label}] {len(rows)} 条 (--verbose 展开详情)")
    if gate_b or anomalies:
        print("状态漂移硬拦非空, 先 commands run kb.status 处理(部分完成翻 In Progress)再收尾")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
