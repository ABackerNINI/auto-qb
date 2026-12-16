"""flow 薄编排 + mod 组合装配门面守阵(方案一 P2, 批次E)

锁四件事:
(1) flow 按 forward/reverse 的 receipt 收敛编排顺序(effect_next/reverse_next/forward_stages
    与 RelocateFlow 五入口的转调/门先行), 纯函数零 IO;
(2) flow 源码 AST 零触盘调用, 依赖方向 flow->forward/reverse->model 单向
    (不 import units/exec/mod, 与 forward/reverse 互不回依);
(3) RelocateModule 由继承四 Mixin 改为组合装配门面: 无 Mixin 继承链, 实例/类两级
    委托保留全部方法可访问(对拍三测试直接调的私有方法逐名核实);
(4) forward 与 reverse 互不 import(双向, 不变量 8, 与既有守阵同口径加固)。

静态 AST 守阵一律按解析后的结构判定(函数名定位 / [lineno,end_lineno] 区间 / ast.unparse),
不硬编码行号。

## 测试计划(每个测试函数一条)

- test_effect_next_converges_by_receipt: EffectReceipt 三 stage 的收敛标签(move issued/link 有动作/penetrate 到位 => 继续; 空动作 => stop)+ 非法入参/未知 stage 抛错
- test_reverse_next_converges_by_receipt: ReverseReceipt 的收敛标签(未确认零动作/rollback 有删链/unlink 有清账 => 下一步; 空 => stop)+ 非法入参/未知 action 抛错 + 真实 reverse.rollback 原样回执(confirmed 默认 False)收敛 STOP 的根因复现
- test_forward_stages_order_and_receipt_stop: 注入 apply_fn 记录 stage 顺序, 按 EffectReceipt 收敛提前停(move 未下发 / link 空动作), 正常路径走完三 stage
- test_relocate_flow_five_entries_delegate: RelocateFlow 五入口(precheck/execute/cancel/reconcile/rollback)转调到宿主/反向边界, cancel 成本门未确认零动作(门先行), rollback 经 confirmed 两分支置位收敛(默认 STOP/放行 NEXT_UNLINK)
- test_flow_source_has_no_disk_io: flow 源码 AST 零触盘调用/零触盘面 import(open/os.remove/shutil/file_access/alias_fs/torrents_set_location 等)
- test_flow_dependency_direction_is_one_way: flow import forward/reverse 且不 import units/exec/mod; forward/reverse 不回依 flow 也不互不 import(单向 + 不变量 8)
- test_mod_facade_has_no_mixin_bases: RelocateModule 无 Mixin 继承链, __bases__ 仅 BaseModule, 但 isinstance/issubclass 契约与门面能力类在场
- test_mod_facade_all_referenced_methods_accessible: 三对拍测试引用的全部 mod._<name> 与四 Mixin 全方法在实例/类两级可访问, 实例方法 self 绑定门面(静态/类方法除外)
- test_mod_facade_class_attribute_monkeypatch_live: 源 Mixin 类属性/方法 monkeypatch 后经门面实例与类访问即时可见(descriptor 绑定语义不变), 普通实例方法 _spawn_daemon 打桩后经门面命中且 __self__ 为门面实例
"""
import ast
import inspect
import types
from pathlib import Path

import pytest

from auto_qb.core.modules import relocate_flow as flow
from auto_qb.core.modules import relocate_reverse as rr
from auto_qb.core.modules.relocate_exec import ExecMixin
from auto_qb.core.modules.relocate_foreign import ForeignMixin
from auto_qb.core.modules.relocate_forward import EffectReceipt
from auto_qb.core.modules.relocate_lifecycle import LifecycleMixin
from auto_qb.core.modules.relocate_mod import RelocateModule
from auto_qb.core.modules.relocate_plan import PlanMixin
from auto_qb.core.modules.relocate_reverse import ReverseReceipt
from auto_qb.core.module import BaseModule

ROOT = Path(__file__).resolve().parents[2]
MODULES = ROOT / "src" / "auto_qb" / "core" / "modules"
FLOW_SRC = MODULES / "relocate_flow.py"
UNIT_DIR = ROOT / "tests" / "unit"
MIXINS = (LifecycleMixin, PlanMixin, ExecMixin, ForeignMixin)


def _tree(path):
    return ast.parse(Path(path).read_text(encoding="utf-8"))


def _imports(tree):
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            out.add(node.module or "")
        elif isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
    return out


# ---------------------------------------------------------------- receipt 收敛


def test_effect_next_converges_by_receipt():
    """EffectReceipt 三 stage 收敛: 有动作继续 / 空动作停 / 非法入参与未知 stage 抛错。"""
    assert flow.effect_next(EffectReceipt(stage="move", issued=True)) == flow.NEXT_LINK
    assert flow.effect_next(EffectReceipt(stage="move", issued=False)) == flow.STOP
    assert flow.effect_next(EffectReceipt(stage="move")) == flow.STOP  # dry-run 未下发
    assert flow.effect_next(EffectReceipt(stage="link", links_created=("/a", ))) == flow.NEXT_PENETRATE
    assert flow.effect_next(EffectReceipt(stage="link", links_skipped=("/a", ))) == flow.NEXT_PENETRATE
    assert flow.effect_next(EffectReceipt(stage="link")) == flow.STOP
    assert flow.effect_next(EffectReceipt(stage="penetrate", penetrated=True)) == flow.NEXT_VERIFY
    assert flow.effect_next(EffectReceipt(stage="penetrate", penetrated=False)) == flow.STOP
    assert flow.effect_next(EffectReceipt(stage="penetrate")) == flow.STOP
    with pytest.raises(TypeError):
        flow.effect_next({"stage": "move", "issued": True})
    with pytest.raises(ValueError):
        flow.effect_next(EffectReceipt(stage="unknown"))


def test_reverse_next_converges_by_receipt():
    """ReverseReceipt 收敛: 未确认零动作 / rollback 有删链 / unlink 有清账; 非法入参抛错。"""
    assert flow.reverse_next(ReverseReceipt(action="rollback", links_removed=2, confirmed=True)) == flow.NEXT_UNLINK
    assert flow.reverse_next(ReverseReceipt(action="rollback", links_removed=0, confirmed=True)) == flow.STOP
    assert flow.reverse_next(ReverseReceipt(action="unlink", purged=("j1", ), confirmed=True)) == flow.NEXT_DONE
    assert flow.reverse_next(ReverseReceipt(action="unlink", purged=(), confirmed=True)) == flow.STOP
    assert flow.reverse_next(ReverseReceipt(action="rollback", links_removed=2, confirmed=False)) == flow.STOP
    with pytest.raises(TypeError):
        flow.reverse_next({"action": "unlink"})
    with pytest.raises(ValueError):
        flow.reverse_next(ReverseReceipt(action="unknown", confirmed=True))
    # 根因复现: 真实 reverse.rollback 是零成本回滚动作核, 只记 links_removed,
    # 不裁决成本门也不置 confirmed(默认 False) —— 即使删了链, 原样喂 reverse_next 仍 STOP。
    class _Afs:
        def alias_kind_of(self, path):
            return "file"

        def alias_points_to(self, path, target):
            return True

        def remove_alias(self, path):
            pass

    job = types.SimpleNamespace(plan={"form": "file_links"}, src="/src", dst="/dst")
    real = rr.rollback(
        job,
        (),
        scope_rel_of=lambda job: "",
        plan_files_of=lambda job: (("a.mkv", 1), ),
        native_of=lambda base, rel: f"{base}/{rel}",
        afs=_Afs(),
    )
    assert real.action == "rollback" and real.links_removed == 1 and real.confirmed is False
    assert flow.reverse_next(real) == flow.STOP, "未置 confirmed 的真实回滚回执必须收敛 STOP"


def test_forward_stages_order_and_receipt_stop():
    """注入 apply_fn 记录 stage 顺序, 按 EffectReceipt 收敛提前停; 正常路径走完三 stage。"""
    seen = []

    def apply_ok(plan, facts, *, stage, **kw):
        seen.append(stage)
        if stage == "move":
            return EffectReceipt(stage="move", issued=True)
        if stage == "link":
            return EffectReceipt(stage="link", links_created=("/a", ))
        return EffectReceipt(stage="penetrate", penetrated=True)

    receipts = flow.forward_stages({}, None, stages=("move", "link", "penetrate"), apply_fn=apply_ok)
    assert seen == ["move", "link", "penetrate"]
    assert [r.stage for r in receipts] == ["move", "link", "penetrate"]

    seen.clear()

    def apply_stop_move(plan, facts, *, stage, **kw):
        seen.append(stage)
        return EffectReceipt(stage="move", issued=False)  # dry-run: 收敛到 STOP

    receipts = flow.forward_stages({}, None, stages=("move", "link", "penetrate"), apply_fn=apply_stop_move)
    assert seen == ["move"] and len(receipts) == 1

    seen.clear()

    def apply_stop_link(plan, facts, *, stage, **kw):
        seen.append(stage)
        if stage == "move":
            return EffectReceipt(stage="move", issued=True)
        return EffectReceipt(stage="link")  # 空动作: 收敛到 STOP

    receipts = flow.forward_stages({}, None, stages=("move", "link", "penetrate"), apply_fn=apply_stop_link)
    assert seen == ["move", "link"] and len(receipts) == 2
    with pytest.raises(ValueError):
        flow.forward_stages({}, None, stages=("bogus", ), apply_fn=apply_ok)


# ---------------------------------------------------------------- 门面五入口


def test_relocate_flow_five_entries_delegate():
    """RelocateFlow 五入口转调宿主/反向边界; cancel 成本门未确认零动作(门先行于宿主调用)。"""
    calls = []

    class Host:
        def relocate_precheck(self, hashes, location):
            calls.append(("precheck", hashes, location))
            return "pre"

        def relocate_execute(self, hashes, location, *, confirm, origin, receipt_cmd_id):
            calls.append(("execute", hashes, location, confirm, origin, receipt_cmd_id))
            return "exec"

        def relocate_cancel(self, job_id, cost_confirmed):
            calls.append(("cancel", job_id, cost_confirmed))
            return "cancelled"

        def _startup_reconcile_tick(self):
            calls.append(("reconcile", ))
            return "reconciled"

    class Reverse:
        @staticmethod
        def cost_confirm_gate(cost_confirmed):
            return None if cost_confirmed else {"cls": "confirm"}

        @staticmethod
        def rollback(job, built, **deps):
            # 真实形态: 零成本回滚动作核只记 links_removed, 不置 confirmed(默认 False)
            return ReverseReceipt(action="rollback", links_removed=1)

    class Forward:
        @staticmethod
        def apply(plan, facts, *, stage, **kw):
            return EffectReceipt(stage=stage, issued=True, links_created=("x", ), penetrated=True)

    f = flow.RelocateFlow(Host(), forward=Forward, reverse=Reverse)
    assert f.precheck(["h"], "/dst") == "pre"
    assert f.execute(["h"], "/dst", confirm=True, origin="web", receipt_cmd_id="c1") == "exec"
    assert f.reconcile() == "reconciled"
    assert f.cancel("j1") == {"cls": "confirm"}  # 门未确认: 零动作
    assert ("cancel", "j1", True) not in calls, "门必须先于宿主撤销"
    assert f.cancel("j1", cost_confirmed=True) == "cancelled"
    assert ("cancel", "j1", True) in calls
    # rollback 默认未确认: 回执保持动作核原样(confirmed False), 收敛 STOP
    receipt, nxt = f.rollback(None, (), scope_rel_of=None, plan_files_of=None, native_of=None)
    assert receipt.action == "rollback" and receipt.confirmed is False and nxt == flow.STOP
    # 成本门放行后调用方传 confirmed=True: 本层只置位回执再收敛, 有删链 => NEXT_UNLINK
    receipt, nxt = f.rollback(None, (), confirmed=True, scope_rel_of=None, plan_files_of=None, native_of=None)
    assert receipt.confirmed is True and nxt == flow.NEXT_UNLINK
    receipts = f.apply_forward({}, None, stages=("move", "link", "penetrate"), client=object())
    assert [r.stage for r in receipts] == ["move", "link", "penetrate"]


# ---------------------------------------------------------------- 结构守阵


def test_flow_source_has_no_disk_io():
    """flow 源码 AST 零触盘调用/零触盘面 import。"""
    tree = _tree(FLOW_SRC)
    banned_imports = ("file_access", "alias_fs", "relocate_journal", "shutil")
    for mod in _imports(tree):
        assert not any(b in mod for b in banned_imports), mod
    banned_calls = {
        "remove",
        "rmdir",
        "makedirs",
        "unlink",
        "write_text",
        "write_bytes",
        "open",
        "torrents_set_location",
        "create_dir_alias",
        "create_file_alias",
        "remove_alias",
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute):
            assert func.attr not in banned_calls, (func.attr, node.lineno)
        elif isinstance(func, ast.Name):
            assert func.id not in banned_calls, (func.id, node.lineno)


def test_flow_dependency_direction_is_one_way():
    """flow import forward/reverse 且不 import units/exec/mod; forward/reverse 不回依 flow, 也不互不 import。"""
    mods = _imports(_tree(FLOW_SRC))
    assert "relocate_forward" in mods and "relocate_reverse" in mods, mods
    for banned in ("relocate_units", "relocate_exec", "relocate_mod"):
        assert not any(banned in m for m in mods), (banned, mods)
    # 单向: forward/reverse 都不 import flow; 双向互不 import(不变量 8)
    for name in ("relocate_forward", "relocate_reverse"):
        sub = _imports(_tree(MODULES / f"{name}.py"))
        assert not any("relocate_flow" in m for m in sub), name
    assert not any("relocate_reverse" in m for m in _imports(_tree(MODULES / "relocate_forward.py")))
    assert not any("relocate_forward" in m for m in _imports(_tree(MODULES / "relocate_reverse.py")))


# ---------------------------------------------------------------- mod 门面


def test_mod_facade_has_no_mixin_bases():
    """RelocateModule 无 Mixin 继承链, __bases__ 仅 BaseModule, 门面能力类在场。"""
    assert RelocateModule.__bases__ == (BaseModule, ), RelocateModule.__bases__
    assert issubclass(RelocateModule, BaseModule)
    for mixin in MIXINS:
        assert not issubclass(RelocateModule, mixin), mixin.__name__
    assert RelocateModule._CAPABILITY_PROVIDERS == MIXINS


def test_mod_facade_all_referenced_methods_accessible():
    """三对拍测试引用的全部 mod._<name> 与四 Mixin 全方法在实例/类两级可访问, 实例方法 self 绑定门面。"""
    names = set()
    for path in (
        UNIT_DIR / "test_relocate_exec_jobs.py",
        UNIT_DIR / "test_relocate_exec_misc.py",
        UNIT_DIR / "test_relocate_startup_reconcile.py",
    ):
        tree = _tree(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                if node.value.id == "mod" and node.attr.startswith("_"):
                    names.add(node.attr)
    assert len(names) >= 30, f"对拍测试引用名异常少({len(names)}), 守阵可能空转"
    mod = RelocateModule()
    for name in sorted(names):
        assert hasattr(mod, name), f"实例缺方法 {name}"
    for mixin in MIXINS:
        for name, raw in mixin.__dict__.items():
            if name.startswith("__"):
                continue
            if not (inspect.isfunction(raw) or isinstance(raw, (staticmethod, classmethod))):
                continue
            assert hasattr(mod, name), f"实例缺 Mixin 方法 {name}"
            assert hasattr(RelocateModule, name), f"类缺 Mixin 方法 {name}"
            bound = getattr(mod, name)
            if isinstance(raw, staticmethod):  # 静态方法解包后不绑定实例
                continue
            assert getattr(bound, "__self__", None) is mod, name


def test_mod_facade_class_attribute_monkeypatch_live(monkeypatch):
    """源 Mixin 类属性/方法 monkeypatch 后经门面实例与类访问即时可见(descriptor 绑定语义不变)。"""
    mod = RelocateModule()
    assert mod._probe_inline is ExecMixin._probe_inline
    monkeypatch.setattr(ExecMixin, "_probe_inline", True)
    assert mod._probe_inline is True and RelocateModule._probe_inline is True
    monkeypatch.setattr(ExecMixin, "_alias_live", staticmethod(lambda p: "patched"))
    assert RelocateModule._alias_live("/x") == "patched"
    assert mod._alias_live("/x") == "patched"

    # F4: 普通实例方法打桩(签名 self, data_dir, host, port), 经门面命中且 __self__ 绑定回门面
    def _stub_spawn(self, data_dir, host, port):
        return ("stub", data_dir, host, port)

    monkeypatch.setattr(ExecMixin, "_spawn_daemon", _stub_spawn)
    bound = mod._spawn_daemon
    assert getattr(bound, "__self__", None) is mod
    assert bound("/d", "127.0.0.1", 8080) == ("stub", "/d", "127.0.0.1", 8080), "桩不触盘"
