"""relocate_flow: 薄编排层(方案一 P2, 批次E)

收口 relocate 三个流程编排入口(execution / cancel / startup_reconcile)到一处装配面:
本模块只决定**顺序**与**按回执收敛**, 不触盘、不裁决、不造清单 ——
正向动作核与 EffectReceipt 在 relocate_forward, 反向动作核与 ReverseReceipt 在
relocate_reverse, 事实在 relocate_facts, 判据在 relocate_judge / relocate_units。

依赖方向(硬约束, AST 守阵钉死):
    flow -> forward/reverse -> model
    flow 可引用 facts/judge(方向 flow->facts->judge->model 允许), 但**不 import**
    units/exec/mod; 也不 import file_access/alias_fs/relocate_journal 等触盘面,
    本模块自身零 IO 调用。

与目标的差距(如实记): 本仓 exec 的编排入口强依赖实例状态与跨 tick 相位机,
完全 receipt 驱动的重写属后续 cutover。本批次按 branch by abstraction 先立薄编排
边界: 高层 API 以装配/注入形态提供(宿主能力经构造持有, 动作核经参数注入),
现有调用路径零改动, 不重写三个流程叶的方法体。
"""
from dataclasses import replace
from typing import Any, Callable, Iterable, Optional, Sequence, Tuple

from .relocate_forward import EffectReceipt
from .relocate_reverse import ReverseReceipt, cost_confirm_gate

__all__ = [
    "STOP",
    "NEXT_LINK",
    "NEXT_PENETRATE",
    "NEXT_VERIFY",
    "NEXT_UNLINK",
    "NEXT_DONE",
    "RelocateFlow",
    "cancel_gate",
    "effect_next",
    "forward_stages",
    "reverse_next",
]

# 收敛下一步的语义标签(纯标签, 不与 state 相位/判据词表耦合)
STOP = "stop"
NEXT_LINK = "link"
NEXT_PENETRATE = "penetrate"
NEXT_VERIFY = "verify"
NEXT_UNLINK = "unlink"
NEXT_DONE = "done"

_VALID_STAGES = frozenset({"move", "link", "penetrate"})

# ---------------------------------------------------------------- 回执收敛(纯函数, 不触盘)


def effect_next(receipt: EffectReceipt) -> str:
    """EffectReceipt -> 下一步标签(正向编排收敛点; 只读回执, 不触盘不裁决)。

    语义逐字取自 exec 的正向顺序:
    - stage=move: issued=True 表示 setLocation 已下发(Job 已可建) => 下一步建链;
      issued=False(dry-run/空 hash) => 幂等跳过, 收敛到 STOP。
    - stage=link: 有新建或幂等跳过的链接 => 继续穿透确认; 两者皆空 => STOP。
    - stage=penetrate: penetrated=True => 进校验; False => STOP(交调用方走重建链)。
    """
    if not isinstance(receipt, EffectReceipt):
        raise TypeError("effect_next 只接受 EffectReceipt")
    stage = receipt.stage
    if stage == "move":
        return NEXT_LINK if receipt.issued else STOP
    if stage == "link":
        return NEXT_PENETRATE if (receipt.links_created or receipt.links_skipped) else STOP
    if stage == "penetrate":
        return NEXT_VERIFY if receipt.penetrated is True else STOP
    raise ValueError(f"未知 forward stage: {stage}")


def reverse_next(receipt: ReverseReceipt) -> str:
    """ReverseReceipt -> 下一步标签(反向编排收敛点; 只读回执, 不触盘不裁决)。

    - confirmed=False: 成本门未放行, 只回确认面, 零动作 => STOP。
    - action=rollback: 有删链则继续整链清账(NEXT_UNLINK); 无删链 => STOP。
    - action=unlink: purged 非空表示账已清 => NEXT_DONE; 空 => STOP(守卫缓行)。
    """
    if not isinstance(receipt, ReverseReceipt):
        raise TypeError("reverse_next 只接受 ReverseReceipt")
    if not receipt.confirmed:
        return STOP
    if receipt.action == "rollback":
        return NEXT_UNLINK if receipt.links_removed > 0 else STOP
    if receipt.action == "unlink":
        return NEXT_DONE if receipt.purged else STOP
    raise ValueError(f"未知 reverse action: {receipt.action}")


# ---------------------------------------------------------------- 薄编排驱动(只定顺序)


def forward_stages(
    plan: Any, facts: Any, *, stages: Sequence[str], apply_fn: Callable[..., EffectReceipt], **kwargs: Any
) -> Tuple[EffectReceipt, ...]:
    """按 stage 顺序驱动正向动作核, 每步依 EffectReceipt 收敛是否继续。

    薄: 只决定顺序与按回执收敛; 动作核(触盘 / setLocation)全在 apply_fn(forward.apply),
    是否到位由调用方/judge 决定。stage 序列由调用方给, 本函数不造清单不裁决。
    """
    receipts = []
    for stage in stages:
        if stage not in _VALID_STAGES:
            raise ValueError(f"未知 forward stage: {stage}")
        receipt = apply_fn(plan, facts, stage=stage, **kwargs)
        receipts.append(receipt)
        nxt = effect_next(receipt)
        if nxt in (STOP, NEXT_VERIFY):
            break
    return tuple(receipts)


def cancel_gate(cost_confirmed: bool, *, gate_fn: Callable[..., Optional[dict]] = cost_confirm_gate) -> Optional[dict]:
    """删链门编排: 成本先行门未确认只回确认面(零动作), 确认返回 None 放行。

    顺序与文案逐字沿用 exec.relocate_cancel 的 cost_confirmed 门; 本层只转调 reverse
    的成本门, 不删链不落账。gate_fn 注入便于单测钉住「门先行于一切反向动作」。
    """
    return gate_fn(cost_confirmed)


# ---------------------------------------------------------------- 装配门面(持有宿主 + 动作核)


class RelocateFlow:
    """thin orchestration facade: 持有三个流程叶的宿主与 forward/reverse 动作核引用。

    对外五个入口(生命周期 / 预检 / 执行 / 回滚 / 删链门)+ 两个 receipt 驱动方法。
    门面自身无业务逻辑: 入口只转调宿主的既有方法或反向边界高层入口; 三个流程叶的
    方法体留在 lifecycle/exec/plan 原位, 本类不复制不重写。
    """
    def __init__(self, host: Any, *, forward: Any = None, reverse: Any = None) -> None:
        self._host = host
        # 动作核延迟解析(调用期从模块取, monkeypatch 面零改动); 缺省为真实边界模块
        self._forward = forward
        self._reverse = reverse

    def _fw(self) -> Any:
        if self._forward is not None:
            return self._forward
        from . import relocate_forward as forward_mod

        return forward_mod

    def _rv(self) -> Any:
        if self._reverse is not None:
            return self._reverse
        from . import relocate_reverse as reverse_mod

        return reverse_mod

    # ---- 五个编排入口(薄转调, 顺序/判定在叶内, 本层不重写) ----

    def precheck(self, hashes: Iterable[str], location: str) -> Any:
        """预检入口: 收口 plan.relocate_precheck(只读, 零副作用)。"""
        return self._host.relocate_precheck(hashes, location)

    def execute(
        self,
        hashes: Iterable[str],
        location: str = "",
        confirm: bool = False,
        origin: str = "unknown",
        receipt_cmd_id: str = "",
    ) -> Any:
        """执行入口: 收口 exec.relocate_execute 的 buckets/facts/judge/probe/start 顺序。"""
        return self._host.relocate_execute(
            hashes, location, confirm=confirm, origin=origin, receipt_cmd_id=receipt_cmd_id
        )

    def cancel(self, job_id: str, cost_confirmed: bool = False) -> Any:
        """撤销入口: 删链门先行(reverse.cost_confirm_gate, 零动作), 放行后交 exec.relocate_cancel。"""
        gate = cancel_gate(cost_confirmed, gate_fn=self._rv().cost_confirm_gate)
        if gate is not None:
            return gate
        return self._host.relocate_cancel(job_id, True)

    def reconcile(self) -> Any:
        """生命周期入口: 收口 exec._startup_reconcile_tick(由 lifecycle.on_task_line 驱动)。"""
        return self._host._startup_reconcile_tick()

    def rollback(self,
                 job: Any,
                 built: Iterable[str],
                 *,
                 confirmed: bool = False,
                 **deps: Any) -> Tuple[ReverseReceipt, str]:
        """回滚入口: 反向边界 rollback 回执 + 收敛下一步(本层不触盘、不裁决成本门)。

        confirmed = 成本门是否放行, 由调用方判定并传入(本层只据以置位回执、不裁决):
        - 默认 False 保守: 回执保持反向动作核原样(reverse.rollback 产出的回执 confirmed
          恒 False), 交 reverse_next 收敛到 STOP —— 未确认零动作;
        - 调用方确认后传 True: 本层以 replace 只把回执 confirmed 置位, 再交 reverse_next
          收敛, 使 rollback 有删链时 NEXT_UNLINK / unlink 有清账时 NEXT_DONE 可达。
        反向模块 reverse 仍是零成本回滚动作核, 不裁决、不置 confirmed。
        """
        receipt = self._rv().rollback(job, built, **deps)
        if confirmed:
            receipt = replace(receipt, confirmed=True)
        return receipt, reverse_next(receipt)

    # ---- 两个 receipt 驱动方法(只收敛顺序, 动作核注入) ----

    def apply_forward(
        self, plan: Any, facts: Any, *, stages: Sequence[str] = ("move", "link", "penetrate"), **kwargs: Any
    ) -> Tuple[EffectReceipt, ...]:
        """按 stage 顺序驱动 forward.apply, 依 EffectReceipt 收敛; 协作者显式注入。"""
        return forward_stages(plan, facts, stages=stages, apply_fn=self._fw().apply, **kwargs)
