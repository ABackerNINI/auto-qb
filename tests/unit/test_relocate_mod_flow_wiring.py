"""F3 装配可达守阵: mod 持 RelocateFlow 受控访问点, 公开路径零变更(选项A)

批次F3 按用户拍板的选项A「装配可达」: 在 RelocateModule.__init__ 注入
self._flow = RelocateFlow(self) 作为受控访问点, 公开 relocate_execute / precheck /
cancel / reconcile / rollback 一行不动(编排决定权仍在原链, flow 仍是旁路)。本文件守三件事:

(1) 门面实例的 _flow 可达且 host 就是门面自身(同一实例, 惰性转调能回落);
(2) mod._flow 五入口经门面 __getattr__ 回落到 Exec/Plan 既有方法(类级打桩断言转调,
    self 绑定门面, 零真实副作用), execute 最终调到门面的 relocate_execute 一次;
(3) 门面类访问公开入口仍逐字是原 Mixin 的函数对象(经 _FacadeMeta 委托), 未被 flow 包裹 ——
    配合 F1 parallel gold-master 守零行为变更。

## 测试计划(每个测试函数一条)

- test_mod_flow_wiring_reachable: RelocateModule() 的 _flow 是 RelocateFlow 实例且 _host is mod(同一实例)
- test_mod_flow_five_entries_delegate: mod._flow 五入口(precheck/execute/cancel/reconcile/rollback)经门面 __getattr__ 委托转调且 self 绑定门面(类级打桩零副作用), execute 命中门面 relocate_execute 一次, cancel 成本门先行(未确认零动作)
- test_mod_public_paths_unchanged: 门面类访问 relocate_execute/relocate_cancel/_startup_reconcile_tick/relocate_precheck 仍逐字是原 Mixin 函数对象(经元类委托), 未被 flow 包裹
"""
from auto_qb.core.modules import relocate_flow as flow
from auto_qb.core.modules.relocate_exec import ExecMixin
from auto_qb.core.modules.relocate_flow import RelocateFlow
from auto_qb.core.modules.relocate_mod import RelocateModule
from auto_qb.core.modules.relocate_plan import PlanMixin
from auto_qb.core.modules.relocate_reverse import ReverseReceipt


def test_mod_flow_wiring_reachable():
    """门面实例的 _flow 是 RelocateFlow 且 host 就是门面自身(同一实例)。"""
    mod = RelocateModule()
    assert isinstance(mod._flow, RelocateFlow)
    assert mod._flow._host is mod


def test_mod_flow_five_entries_delegate(monkeypatch):
    """mod._flow 五入口经门面 __getattr__ 回落到 Exec/Plan 既有方法(类级打桩, 零真实副作用)。

    stub 记录 self 以证明委托绑定到门面实例; execute 最终调到门面的 relocate_execute 一次;
    cancel 成本门未确认零动作(门先于宿主撤销); rollback 经调用方 confirmed 置位收敛。
    """
    mod = RelocateModule()
    f = mod._flow
    assert f._host is mod

    calls = []

    def _precheck(self, hashes, location):
        calls.append(("precheck", self, list(hashes), location))
        return "pre"

    def _execute(self, hashes, location, *, confirm, origin, receipt_cmd_id):
        calls.append(("execute", self, list(hashes), location, confirm, origin, receipt_cmd_id))
        return "exec"

    def _cancel(self, job_id, cost_confirmed):
        calls.append(("cancel", self, job_id, cost_confirmed))
        return "cancelled"

    def _reconcile(self):
        calls.append(("reconcile", self))
        return "reconciled"

    # 门面本身不定义这些入口, 由 __getattr__ 委托 Mixin; 类级打桩使委托链与 self 绑定同受验证
    monkeypatch.setattr(PlanMixin, "relocate_precheck", _precheck)
    monkeypatch.setattr(ExecMixin, "relocate_execute", _execute)
    monkeypatch.setattr(ExecMixin, "relocate_cancel", _cancel)
    monkeypatch.setattr(ExecMixin, "_startup_reconcile_tick", _reconcile)

    # 反向边界用假实现钉住成本门与回滚动作核, 不触真实 reverse
    class _Reverse:
        @staticmethod
        def cost_confirm_gate(cost_confirmed):
            return None if cost_confirmed else {"cls": "confirm"}

        @staticmethod
        def rollback(job, built, **deps):
            return ReverseReceipt(action="rollback", links_removed=1)

    f._reverse = _Reverse

    assert f.precheck(["h"], "/dst") == "pre"
    assert ("precheck", mod, ["h"], "/dst") in calls, "precheck 须经门面委托且 self 绑定门面"

    assert f.execute(["h"], "/dst", confirm=True, origin="web", receipt_cmd_id="c1") == "exec"
    assert ("execute", mod, ["h"], "/dst", True, "web", "c1") in calls, "execute 须命中门面 relocate_execute"
    assert sum(1 for c in calls if c[0] == "execute") == 1, "execute 只调到门面一次"

    assert f.reconcile() == "reconciled"
    assert ("reconcile", mod) in calls

    # cancel 成本门未确认: 零动作(门先于宿主撤销)
    assert f.cancel("j1") == {"cls": "confirm"}
    assert ("cancel", mod, "j1", True) not in calls
    assert f.cancel("j1", cost_confirmed=True) == "cancelled"
    assert ("cancel", mod, "j1", True) in calls

    # rollback: 调用方确认后置位回执, 有删链 => NEXT_UNLINK(反向边界假实现, 零触盘)
    receipt, nxt = f.rollback(None, (), confirmed=True)
    assert receipt.confirmed is True and nxt == flow.NEXT_UNLINK


def test_mod_public_paths_unchanged():
    """门面类访问公开入口仍逐字是原 Mixin 函数对象(经 _FacadeMeta 委托), 未被 flow 包裹。"""
    assert RelocateModule.relocate_execute is ExecMixin.relocate_execute
    assert RelocateModule.relocate_cancel is ExecMixin.relocate_cancel
    assert RelocateModule._startup_reconcile_tick is ExecMixin._startup_reconcile_tick
    assert RelocateModule.relocate_precheck is PlanMixin.relocate_precheck
