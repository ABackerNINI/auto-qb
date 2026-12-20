"""闸门凭据复用的共享包装(计划 26-12-01-0327 P3): gate.py 与 commit.py 同用这一套逻辑。

只做三件事: 判定复用 → 摘除可复用的闸门 → 真跑后逐闸门记账。失败语义完全交回原
`run_gates`(failures/manual/ran 一字不改), 复用条目只进 `reuse_lines` 供输出契约使用。

设计约束:
- **两入口共用**: gate.py / commit.py 都 import 本模块, 不在各自文件里重写判定/记账。
- **fail-closed**: `resolve_reuse` 返回 False 或抛异常 → 闸门真跑; 任何缓存异常都不跳过闸门。
- **指纹重算**: `resolve_reuse` 内部已算过一次指纹(用于复用判定), 这里在**真跑之后**对同一
  闸门再算一次用于 `mark_result` —— 关键顺序(issue 26-12-21-0427): 会改文件的闸门(dev.fmt)
  已在 `run_gates` 的池前串行段跑完, 此时的工作区是格式化后的树, 记下的凭据与实际跑测试的树
  一致。若沿用跑前的指纹, 格式化一改文件, 凭据就对不上, 下次提交 test.full 白跑一遍约 190 秒。
  重复成本可接受(每闸门一次临时 index + write-tree), 换来的是调用方只传 hits/ctx 就能记账,
  不必知道 fp 的存在; `resolve_reuse` 保持纯函数不返回 fp。
- **runner 注入**: `runner` 默认 `_pipeline.run_gates`; 两入口传入自己模块命名空间里的
  `run_gates`, 这样测试里 monkeypatch `gate.run_gates` / `commit.run_gates` 仍然生效
  (两处守阵套件都靠这个替身隔离真实闸门)。
- **auto=false 闸门**: 不参与复用 —— `run_gates` 对它们只产出 manual 提示不执行命令,
  复用掉会丢提示; 也不记账绿凭据(没有真跑结果可凭证)。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _gate_cache  # noqa: E402
from _pipeline import run_gates as _default_runner  # noqa: E402


def _note(gate: dict) -> str:
    return str(gate.get("note", "(无 note)"))


def run_gates_with_reuse(
    hits: list[dict],
    ctx: dict,
    *,
    force: bool,
    emit=print,
    runner=None,
) -> tuple[list[tuple], list[str], int, list[str]]:
    """带凭据复用的闸门执行: (failures, manual, ran, reuse_lines)。

    `force=True` 对应 `--no-gate-reuse`: 全闸门强制真跑并把新结果写回缓存。
    `emit` 只在判定层异常时打一行 fail-closed 提示(默认 print); 复用/执行结果本身不在这里打印,
    由调用方按各自的输出契约组装(gate 明细区 / commit 成功结果行)。
    """
    root = ctx["root"]
    changed = ctx["changed"]
    now = time.time()
    do_run = runner if runner is not None else _default_runner

    todo: list[dict] = []
    pending: list[dict] = []  # 真跑闸门; 指纹在 do_run 之后才算(见下方记账段)
    reuse_lines: list[str] = []

    for gate in hits:
        # manual 闸门必须留给 run_gates 产 manual 提示 —— 复用掉会让提示静默消失。
        if gate.get("auto") is not True:
            todo.append(gate)
            continue
        try:
            can_reuse, _entry, reason = _gate_cache.resolve_reuse(root, gate, changed, now, force)
        except Exception as exc:  # noqa: BLE001 —— 判定异常绝不跳过闸门(fail-closed)
            can_reuse = False
            reason = f"凭据判定异常({exc}), fail-closed 真跑"
            emit(f"WARN: 闸门「{_note(gate)}」{reason}")
        if can_reuse:
            reuse_lines.append(f"  - 闸门复用「{_note(gate)}」: {reason}")
            continue
        todo.append(gate)
        pending.append(gate)

    failures: list[tuple] = []
    manual: list[str] = []
    ran = 0
    if todo:
        failures, manual, ran = do_run(todo, ctx)

    # 逐闸门记账: failures 的 note == gate.note(_pipeline.run_gates 的契约)。按 note 集合判,
    # 同名闸门共用一次红即都按红清凭据(保守侧, 宁可下次真跑也不误复用)。
    # 指纹在这里(do_run 之后)才算: writes 闸门已在池前串行跑完, 工作区可能是格式化后的树 ——
    # 记下的凭据必须对应「实际被测试的那棵树」, 不能是进池前的旧树(issue 26-12-21-0427)。
    failed_notes = {f[0] for f in failures}
    for gate in pending:
        try:
            fp = _gate_cache.gate_fingerprint(root, gate, changed, now)
        except Exception:  # noqa: BLE001 —— 指纹取不到就按 fp=None 记账(不写缓存)
            fp = None
        try:
            _gate_cache.mark_result(root, gate, fp, _note(gate) not in failed_notes, now)
        except Exception as exc:  # noqa: BLE001 —— 记账失败不影响闸门结论本身
            emit(f"WARN: 闸门「{_note(gate)}」凭据记账失败({exc})")
    return failures, manual, ran, reuse_lines
