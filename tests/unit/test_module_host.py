"""内核地基守阵(plan kernel-module-refactor P0): ctx 服务同对象 / 委托面 / ModuleHost / EventBus

P0 是纯加法(契约 + 状态服务 + ctx 接线), 本文件锁住三件事:
1. ctx 是单一真相 —— manager 同名属性与 ctx 服务是**同一对象**(属性委托不得造出第二份真相);
2. 状态持久化迁 StateService 后, 旧调用面(load/save/flush/record)语义与接线位置原样;
3. ModuleHost / EventBus 骨架的编排语义(装配序 / 逆序停用 / 无条件 apply / 注册序分发 /
   总线级 suppress), P1 起模块挂入前先立规矩。

## 测试计划
- test_ctx_services_are_same_objects: ctx.store/api/config 与 manager 同名属性同对象; state 是服务的 data
- test_state_dict_identity_survives_reassignment: mgr.state 整体替换后 ctx.state.data 仍是同一对象, 基线重绑生效
- test_config_replace_via_delegation: 整对象替换 config 经委托落 ctx(热重载 L0 语义的接线前提)
- test_manager_state_delegate_roundtrip: record_execution/get_exec_record 经委托走 ctx.state(旧调用面不变)
- test_state_service_roundtrip_standalone: 服务独立构造: 空->写入->落盘->重读带 schema 版本章
- test_maybe_flush_via_service: 周期落盘到期触发/间隔内不重复/interval=0 关闭(语义与迁移前一致)
- test_maybe_flush_boundary_is_inclusive: 到期判断含边界 —— now == next_flush_at 必须落盘(>= 收紧成 > 即红)
- test_exec_history_prune_bounded_and_active_kept: 守阵(26-10-06-0028 A-03)——exec_history 日期淘汰+存量上限有界, 当日活跃键不被误清
- test_exec_history_overflow_prunes_oldest_ts_not_key_order: 守阵(变异审计 W1)——溢出淘汰按 ts 最旧(与键名/插入序无关), 当日记录即使 ts 最旧也不进候选
- test_exec_history_prune_defensive_defaults: 守阵(变异审计 W1, 低危防御面)——缺 date/ts 的记录不崩、按过期/最旧淘汰(永不淘汰也红)
- test_prune_day_keys_boundary_and_zero_keep: prune_day_keys 单点直接守阵 —— 恰在 cutoff 的条目保留(< 严格小于)/早于淘汰;
  keep_days=0(ops_mod skip_check_day 形态「只留当日」)当日保留、昨日淘汰
- test_module_host_register_order_and_dup_fail_fast: 注册保序; 无名/重名 fail-fast
- test_module_host_register_invokes_subscribe: 装配点回调 subscribe, 相位认领发生在注册时
- test_module_host_lifecycle_order: start_all/apply_all 装配序, stop_all 逆序
- test_module_host_loop_hooks_skipped_when_absent: loop hooks 有则按装配序调用, 无则跳过
- test_eventbus_registration_order_and_suppress: emit 按注册序同步分发; live 旗标抑制期零调用;
  解除后恢复; 请求位/live 旗标两字段协议(挂请求不吞相位, take 读走请求位, issue 26-10-01-0750)
- test_eventbus_subscriber_exception_aborts_phase_and_propagates: 订阅者异常契约(审计 M3):
  无逐订阅者隔离 —— 异常中断同相位剩余订阅者并原样上抛, 总线状态不损坏下轮照常
- test_loop_hook_exception_propagates_and_skips_rest: loop hooks 同口径 —— 某 hook 异常
  上抛且剩余模块 hook 跳过(三条线逐线验证)
- test_base_module_defaults_are_noops: BaseModule 基类默认 —— sections() 空元组 / start-stop 无操作
  (「只减样板, 不引入隐藏行为」; 基类若给 sections 默认非空会污染段认领守阵)
- test_state_service_save_failure_logs_and_swallows: save 落盘 OSError 记 ERROR 不外抛(状态写失败不打挂主循环)
- test_appcontext_fresh_service_slots_default_none: 守阵(W6 变异审计)—— fresh ctx 全部 12 个服务/句柄槽位默认 None
- test_base_module_apply_default_receipt_is_empty: 守阵(W6)—— BaseModule.apply 默认空回执 module=""
- test_register_global_tasks_no_queue_returns_zero: 守阵(W6)—— task_queue=None 未装配边缘返回 0
- test_register_global_tasks_wires_internal_task_fields: 守阵(W6)—— 全局任务接线: kind=internal/name/interval/handler 逐位透传
- test_register_global_tasks_idempotent_skips_named: 守阵(W6)—— 同名任务幂等跳过(黄金法则 1)
- test_register_global_tasks_logs_created_count: 守阵(W6)—— 创建全局任务 N 个 INFO 审计日志
- test_eventbus_fresh_bus_state_and_zero_subscriber_emit: 守阵(W6)—— fresh 总线请求位 False; 零订阅相位 emit 返回 0 不崩
- test_module_host_register_nameless_object_fail_fast: 守阵(W6)—— 无 name 属性模块注册 fail-fast
- test_run_task_line_and_micro_line_pass_flags_verbatim: 守阵(W6)—— task/micro 线 hook 按原值透传 force/dry_run, on_micro_line 按名探测
- test_next_micro_run_at_aggregates_and_skips_absent: 守阵(W6)—— 微步到期聚合: 过滤缺席/None, 取 min
"""
import json
import os
import tempfile

import pytest

from auto_qb.core.module import ApplyResult, BaseModule, EventBus, ModuleHost
from auto_qb.core.state import StateService
from auto_qb.infra import versioning
from helpers import make_manager
from helpers import capture_logs

STATE_V = versioning.CURRENT_VERSIONS["state"]

# ---------- ctx 同对象守阵(P0 指定守阵) ----------


def test_ctx_services_are_same_objects():
    """ctx.store/api/config 与 manager 同名属性必须是同一对象; state 是服务的 data dict"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        assert mgr.ctx.store is mgr.store, "ctx.store 与 manager.store 必须同对象(属性委托不得复制)"
        assert mgr.ctx.api is mgr.api, "ctx.api 与 manager.api 必须同对象"
        assert mgr.ctx.config is mgr.config, "ctx.config 与 manager.config 必须同对象"
        assert mgr.ctx.state.data is mgr.state, "manager.state 是 ctx.state 服务载荷本身(同一 dict)"
        assert mgr.ctx.state.state_file == mgr.state_file
        # P3 起任务队列与表现层门面也挂 ctx: 全局任务自注册与流量快照发布经 ctx 现取
        assert mgr.ctx.task_queue is mgr.task_queue, "ctx.task_queue 与 manager.task_queue 必须同对象"
        assert mgr.ctx.web is mgr.web, "ctx.web 与 manager.web 必须同对象"
        # P4 起 maintenance/ops 模块句柄也挂 ctx(分组打标经 ctx.maintenance, 危险操作经 ctx.ops)
        assert mgr.ctx.maintenance is mgr.host.get("maintenance")
        assert mgr.ctx.ops is mgr.host.get("ops")
        # 宿主与总线挂在内核侧, 指向同一 ctx; 装配清单随 P1-P5 逐段推进(rules 收官),
        # 追加段(plan 26-10-03-0946 P1): qb_traffic 流量采样器挂清单末尾
        # 26-10-18-0813 A1: traffic_snapshot 必须排在 speed_curve **之前**(曲线 start 期取该句柄)
        # 计划 26-10-18-1604 P1: relocate(整组迁移)挂清单末尾(P1 只认领段, 引擎随 P2 起)
        assert [m.name for m in mgr.host.modules()] == [
            "logging", "notify", "webui", "hr", "tracker", "traffic_snapshot", "speed_curve", "maintenance", "grouping",
            "ops", "rules", "qb_traffic", "relocate", "fuse"
        ]
        assert mgr.ctx.notify is mgr.host.get("notify"), "托盘经 ctx.notify 调公开方法(单一真相)"
        assert mgr.ctx.trackers is mgr.host.get("tracker"), "tracker 匹配经 ctx.trackers 服务(决策点 D3)"


def test_state_dict_identity_survives_reassignment():
    """mgr.state = {...} 整体替换后 ctx.state.data 仍是同一对象, 且字段基线重绑生效"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        new_state = {"exec_history": {"r:h": {"ts": 1.0}}}
        mgr.state = new_state
        assert mgr.ctx.state.data is new_state
        mgr.ctx.state.bind_field_snapshots(mgr.store)
        assert mgr.store.field_snapshots is new_state["field_snapshots"], "基线必须重绑到新 state 顶层键"


def test_config_replace_via_delegation():
    """整对象替换 config 经委托落 ctx(热重载 L0「替换 Config 对象」的接线前提)"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        from helpers import FakeConfig

        other = FakeConfig()
        mgr.config = other
        assert mgr.ctx.config is other and mgr.config is other


def test_manager_state_delegate_roundtrip():
    """record_execution/get_exec_record 经委托走 ctx.state —— 规则侧旧调用面(manager.*)不变"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        mgr.ctx.state.record_execution("example_rules.add_site_tag", "HASH1")
        rec = mgr.ctx.state.get_exec_record("example_rules.add_site_tag", "HASH1")
        assert rec is not None and "ts" in rec
        assert "example_rules.add_site_tag:HASH1" in mgr.state["exec_history"], "历史落在同一份 state dict 上"
        assert mgr.ctx.state.get_exec_record("nope", "nope") is None


# ---------- StateService(迁移自 RuleEngineMixin, 语义原样) ----------


def test_state_service_roundtrip_standalone():
    """服务不依赖 manager 可独立构造: 写入->落盘->重读; 载荷带 schema 版本章"""
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "state.json")
        svc = StateService(path)
        assert svc.load() == {}, "首启静默返回空"
        svc.data["exec_history"] = {"r:h": {"ts": 1.0}}
        svc.save()
        raw = json.loads(open(path, encoding="utf-8").read())
        assert raw["schema_version"] == STATE_V, "落盘载荷必须盖 schema_version 章"
        svc2 = StateService(path)
        assert svc2.load() == {"exec_history": {"r:h": {"ts": 1.0}}, "schema_version": STATE_V}


def test_maybe_flush_via_service():
    """周期落盘语义原样: 到期触发并推进到期点 / 间隔内不重复 / interval=0 关闭"""
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "state.json")
        svc = StateService(path)
        svc.data["k"] = 1
        svc.maybe_flush(100.0, 30.0)  # 到期点初始为 0 -> 首调即落盘
        assert os.path.exists(path)
        assert svc.next_flush_at == 130.0
        os.remove(path)
        svc.maybe_flush(120.0, 30.0)  # 间隔内: 不重复落盘
        assert not os.path.exists(path)
        svc.maybe_flush(100.0, 0)  # interval=0: 关闭(旧行为逃生口)
        assert not os.path.exists(path)


def test_maybe_flush_boundary_is_inclusive():
    """周期落盘到期判断含边界: now == next_flush_at 必须落盘

    变异面: `now >= self.next_flush_at` 收紧成 `>` —— 恰好在到期点那一轮会漏写一次,
    状态丢失窗口被拉长一个间隔, 本条即其红线。
    """
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "state.json")
        svc = StateService(path)
        svc.data["k"] = 1
        svc.next_flush_at = 100.0
        svc.maybe_flush(100.0, 30.0)  # now == 到期点: 必须落盘(含边界)
        assert os.path.exists(path), "now == next_flush_at 必须落盘(边界含入)"
        assert svc.next_flush_at == 130.0


def test_exec_history_prune_bounded_and_active_kept():
    """守阵(26-10-06-0028 A-03): exec_history 键面有界 + 活跃键不被误清

    - 日期淘汰: 早于保留期(_EXEC_HISTORY_KEEP_DAYS 天)的记录被清; 当日记录(同日窗口
      daily/hourly 的去重依据)永不清 —— 同日窗口语义靠 state_file 去重不受影响。
    - 存量上限: 超上限时只淘汰最旧的**非当日**记录, 当日记录即便 ts 最旧也保留。
    """
    from datetime import datetime, timedelta

    from auto_qb.core import state as state_mod

    with tempfile.TemporaryDirectory() as td:
        svc = StateService(os.path.join(td, "state.json"))
        today = datetime.now().date()
        expired = (today - timedelta(days=state_mod._EXEC_HISTORY_KEEP_DAYS + 1)).isoformat()
        recent = (today - timedelta(days=1)).isoformat()
        svc.data["exec_history"] = {
            "r_old:H": {
                "ts": 0.0,
                "date": expired,
                "hour": 0
            },
            "r_recent:H": {
                "ts": 1.0,
                "date": recent,
                "hour": 0
            },
            "r_today:H": {
                "ts": 2.0,
                "date": today.isoformat(),
                "hour": 0
            },
        }
        svc.record_execution("r_today", "H2")
        hist = svc.data["exec_history"]
        assert "r_old:H" not in hist, "超保留期记录被淘汰(键面不无界增长)"
        assert "r_recent:H" in hist and "r_today:H" in hist and "r_today:H2" in hist

        # 存量上限: 塞满当日记录 + 一条昨日记录, 昨日先淘汰, 当日全保留
        svc.data["exec_history"] = {
            f"r{i}:H": {
                "ts": float(i),
                "date": today.isoformat(),
                "hour": 0
            }
            for i in range(state_mod._EXEC_HISTORY_MAX_ENTRIES)
        }
        svc.data["exec_history"]["r_y:H"] = {"ts": -1.0, "date": recent, "hour": 0}
        svc.record_execution("x", "y")
        hist = svc.data["exec_history"]
        assert "r_y:H" not in hist, "超上限先淘汰最旧的非当日记录"
        assert len(hist) == state_mod._EXEC_HISTORY_MAX_ENTRIES + 1, "当日记录全保留(活跃键不被误清)"


def test_exec_history_overflow_prunes_oldest_ts_not_key_order():
    """守阵(变异审计 W1): 溢出淘汰按 ts 最旧 —— 与键名字典序、dict 插入序双重解耦; 当日记录不进候选

    既有守阵(test_exec_history_prune_bounded_and_active_kept)的溢出候选只有一条非当日记录,
    「按 ts 排序」与「按键名/插入序取」分不出 —— 本条把 ts 序、键名序、插入序三者互相错开:

    - ts 序与键名序相反(ts 最旧者键名最大) + ts 序与插入序相反(ts 最旧者插入最后):
      排序键被删/换常数/换错键 -> 键名序或插入序的 ts 较新者被误删, 断言红。
    - 当日记录 ts 全场最旧: 日期过滤 get("date") 被换 None/错键 -> 当日混进候选且恰被删, 断言红。
    """
    from datetime import datetime, timedelta

    from auto_qb.core import state as state_mod

    with tempfile.TemporaryDirectory() as td:
        svc = StateService(os.path.join(td, "state.json"))
        today = datetime.now().date()
        yesterday = (today - timedelta(days=1)).isoformat()
        hist = {
            "a_newer:H": {
                "ts": 200.0,
                "date": yesterday,
                "hour": 0
            },  # 键名最小 + 插入最先 + ts 较新
        }
        hist.update(
            {
                f"r{i}:H": {
                    "ts": float(i) + 1.0,
                    "date": today.isoformat(),
                    "hour": 0
                }
                for i in range(state_mod._EXEC_HISTORY_MAX_ENTRIES - 2)
            }
        )
        hist["t0:H"] = {"ts": 0.0, "date": today.isoformat(), "hour": 0}  # 当日且 ts 全场最旧
        hist["z_oldest:H"] = {"ts": 100.0, "date": yesterday, "hour": 0}  # 键名最大 + 插入最后 + ts 最旧
        svc.data["exec_history"] = hist  # 共 2001 条 -> 溢出 1
        svc.record_execution("x", "y")
        hist = svc.data["exec_history"]
        assert "z_oldest:H" not in hist, "淘汰的是 ts 最旧的非当日记录"
        assert "a_newer:H" in hist, "ts 较新者不因键名/插入序靠前被误删"
        assert "t0:H" in hist, "当日记录即使 ts 全场最旧也不进溢出候选(活跃键不误清)"
        assert len(hist) == state_mod._EXEC_HISTORY_MAX_ENTRIES + 1


def test_exec_history_prune_defensive_defaults():
    """守阵(变异审计 W1, 低危防御面): 缺 date / 缺 ts 的记录(仅损坏/手改 state 可达)—— 清理不崩且不滞留

    行为契约(非实现细节): 键面清理对缺字段记录必须 fail-soft —— date 缺失按「已过期」淘汰,
    ts 缺失按「最旧」淘汰; 换成 None 是 TypeError 崩 record_execution, 换成 "XXXX" 是永不淘汰,
    两者都破坏「exec_history 键面有界」的不变量(模块头 _EXEC_HISTORY_* 常量注释)。
    """
    from datetime import datetime, timedelta

    from auto_qb.core import state as state_mod

    with tempfile.TemporaryDirectory() as td:
        svc = StateService(os.path.join(td, "state.json"))
        svc.data["exec_history"] = {"bad:H": {"ts": 1.0, "hour": 0}}  # 缺 date
        svc.record_execution("r", "h")  # 不得抛
        hist = svc.data["exec_history"]
        assert "bad:H" not in hist, "缺 date 记录按过期淘汰(不崩, 也不永不淘汰)"
        assert "r:h" in hist

        today = datetime.now().date()
        yesterday = (today - timedelta(days=1)).isoformat()
        svc2 = StateService(os.path.join(td, "s2.json"))
        hist2 = {
            f"r{i}:H": {
                "ts": float(i) + 1.0,
                "date": today.isoformat(),
                "hour": 0
            }
            for i in range(state_mod._EXEC_HISTORY_MAX_ENTRIES - 1)
        }
        hist2["has_ts:H"] = {"ts": 100.0, "date": yesterday, "hour": 0}
        hist2["nots:H"] = {"date": yesterday, "hour": 0}  # 缺 ts 的非当日记录
        svc2.data["exec_history"] = hist2  # 共 2001 条 -> 溢出 1
        svc2.record_execution("x", "y")  # 不得抛(缺 ts 记录参与排序)
        hist2 = svc2.data["exec_history"]
        assert "nots:H" not in hist2, "缺 ts 记录按 ts=0(最旧)淘汰, 不是排序崩溃"
        assert "has_ts:H" in hist2, "淘汰只落在缺 ts 者, 不殃及 ts 较新的候选"


def test_prune_day_keys_boundary_and_zero_keep():
    """prune_day_keys 单点直接守阵(三种调用形态共用的淘汰口径, prune 前间接覆盖只走过 exec_history 形态)

    - 边界含入: 恰在 cutoff(today - keep_days)当天的条目保留 —— 淘汰判据是严格小于;
    - keep_days=0: 「只留当日」特例(ops_mod skip_check_day 形态, date_of 取值本身), 当日保留、昨日淘汰。
    """
    from datetime import datetime, timedelta

    from auto_qb.core.state import prune_day_keys

    today = datetime.now().date()
    cutoff = (today - timedelta(days=7)).isoformat()
    d = {
        "too_old": (today - timedelta(days=8)).isoformat(),
        "at_cutoff": cutoff,
        "today": today.isoformat(),
    }
    prune_day_keys(d, today, 7, lambda k, v: v)
    assert set(d) == {"at_cutoff", "today"}, "早于 cutoff 的淘汰, 恰在 cutoff 当天的保留(严格小于)"

    d2 = {"yesterday": (today - timedelta(days=1)).isoformat(), "today": today.isoformat()}
    prune_day_keys(d2, today, 0, lambda k, v: v)
    assert set(d2) == {"today"}, "keep_days=0 = 只留当日(skip_check_day 形态)"


# ---------- ModuleHost 骨架 ----------


class _Recorder(BaseModule):
    """记录生命周期调用序的假模块(守阵用, 不含业务)"""
    def __init__(self, name, log, apply_action="none"):
        self.name = name
        self._log = log
        self._apply_action = apply_action
        self.subscribed = None
        self.sync_forced = None
        self.task_forced = None

    def sections(self):
        return (self.name, )

    def start(self, ctx, dry_run):
        self._log.append(f"start:{self.name}:{dry_run}")

    def stop(self):
        self._log.append(f"stop:{self.name}")

    def apply(self, old, new):
        self._log.append(f"apply:{self.name}")
        return ApplyResult(self.name, self._apply_action)

    def subscribe(self, phases):
        self.subscribed = phases
        self._log.append(f"subscribe:{self.name}")


def _host_with(log, names):
    ctx_events = EventBus()
    host = ModuleHost(object(), ctx_events)  # ctx 在宿主编排测试里不被消费
    mods = [_Recorder(n, log) for n in names]
    for m in mods:
        host.register(m)
    return host, mods, ctx_events


def test_module_host_register_order_and_dup_fail_fast():
    """注册保序(装配序 = 相位内消费序 = 生命周期序); 无名 / 重名 fail-fast"""
    log = []
    host, mods, _ = _host_with(log, ["a", "b", "c"])
    assert [m.name for m in host.modules()] == ["a", "b", "c"]
    assert host.get("b") is mods[1] and host.get("zzz") is None
    with pytest.raises(ValueError):
        host.register(_Recorder("b", log))
    anon = _Recorder("", log)
    with pytest.raises(ValueError):
        host.register(anon)


def test_module_host_register_invokes_subscribe():
    """装配点即相位认领点: register 回调 subscribe 并传入同一条事件总线"""
    log = []
    host, mods, bus = _host_with(log, ["a"])
    assert mods[0].subscribed is bus, "subscribe 拿到的必须是宿主那条 EventBus"


def test_module_host_lifecycle_order():
    """start/apply 按装配序, stop 按装配逆序; apply 无条件逐个调用(统一挂载口语义)"""
    log = []
    host, _, _ = _host_with(log, ["a", "b"])
    host.start_all(dry_run=False)
    host.apply_all(object(), object())
    host.stop_all()
    assert log == [
        "subscribe:a", "subscribe:b", "start:a:False", "start:b:False", "apply:a", "apply:b", "stop:b", "stop:a"
    ]


def test_module_host_loop_hooks_skipped_when_absent():
    """loop hooks: 有则按装配序调用并聚合返回值, 无则跳过(BaseModule 不默认提供)"""
    log = []

    class WithHooks(BaseModule):
        name = "hooked"

        def __init__(self):
            self.outer = log

        def on_command_line(self):
            self.outer.append("cmd:hooked")
            return True

        def on_sync_line(self, force, site_provisional=False):
            self.outer.append(f"sync:hooked:{force}")

    plain = _Recorder("plain", log)
    host = ModuleHost(object(), EventBus())
    host.register(plain)
    host.register(WithHooks())
    assert host.run_command_line() is True, "任一模块改了 qB 状态 -> True"
    host.run_sync_line(force=True)
    host.run_task_line(force=False)
    assert log == [
        "subscribe:plain",
        "cmd:hooked",
        "sync:hooked:True",
    ], "plain 无 hooks 必须被跳过; task hook 缺失不报错"


# ---------- EventBus 骨架 ----------


def test_eventbus_registration_order_and_suppress():
    """emit 按注册序同步分发并返回触发数; 抑制期零调用, 解除后恢复"""
    bus = EventBus()
    seen = []
    bus.on("transitions", lambda e: seen.append(("first", e.phase, e.payload)))
    bus.on("transitions", lambda e: seen.append(("second", e.phase, e.payload)))
    bus.on("full_round", lambda e: seen.append(("other", e.phase, e.payload)))
    n = bus.emit("transitions", {"h": "abc"})
    assert n == 2 and [s[0] for s in seen] == ["first", "second"], "同相位按注册序同步分发"
    assert seen[0][2] == {"h": "abc"} and seen[1][1] == "transitions"
    bus.set_suppressed(True)
    assert bus.suppressed and bus.emit("transitions") == 0, "抑制期: added 重放保护, 零调用"
    assert len(seen) == 2
    bus.set_suppressed(False)
    assert bus.emit("transitions", {}) == 2, "解除后恢复分发"
    # 请求位/live 旗标两字段协议(issue 26-10-01-0750): 挂请求不吞相位, take 读走的是请求位
    bus.request_suppression()
    assert bus.replay_requested and not bus.suppressed, "挂请求不置 live 旗标"
    assert bus.emit("transitions", {}) == 2, "请求位挂起期间相位照常分发(连续重建的 queue_rebuilt 不被吞)"
    assert bus.take_suppressed() and not bus.replay_requested, "take 读走请求位"
    assert not bus.take_suppressed(), "请求位读走即清除(一轮只消费一次)"


# ---------- 订阅者异常契约(审计 M3: 明文契约的守阵面) ----------


def test_eventbus_subscriber_exception_aborts_phase_and_propagates():
    """订阅者异常契约(审计 M3): 总线无逐订阅者隔离 —— 异常中断同相位剩余订阅者并原样上抛

    「模块异常 = 牺牲本轮剩余管线, 由主循环兜底」是明文契约(conventions/modules.md
    「订阅者异常约定」): emit 不吞异常, 内核刷新轮当轮就此中断; 改「单订阅者隔离 +
    记错不中断」属行为变更须单独拍板, 本守阵即其红线。
    """
    bus = EventBus()
    seen = []

    def boom(_event):
        raise RuntimeError("订阅者炸了")

    bus.on("transitions", lambda e: seen.append("first"))
    bus.on("transitions", boom)
    bus.on("transitions", lambda e: seen.append("third"))
    bus.on("full_round", lambda e: seen.append("later-phase"))
    with pytest.raises(RuntimeError, match="订阅者炸了"):
        bus.emit("transitions")
    assert seen == ["first"], "异常订阅者之后的同相位剩余订阅者不得被调用"
    bus.emit("full_round")  # 主循环兜底后的下一轮: 总线自身状态不损坏, 其余相位照常分发
    assert seen == ["first", "later-phase"], "异常不损坏总线状态, 下一轮分发照常"


def test_loop_hook_exception_propagates_and_skips_rest():
    """loop hooks 异常契约(审计 M3, 与总线同口径): 某 hook 抛异常上抛且剩余模块 hook 跳过

    三条线(on_command_line/on_sync_line/on_task_line)逐线验证 —— 宿主三个分发循环
    是三份独立代码, 契约必须逐线锁住; 任一条改成「隔离吞错」即红。
    """
    log = []

    class Boom(BaseModule):
        name = "boom"

        def on_command_line(self):
            raise RuntimeError("hook 炸了")

        def on_sync_line(self, force, site_provisional=False):
            raise RuntimeError("hook 炸了")

        def on_task_line(self, force):
            raise RuntimeError("hook 炸了")

    class Ok(BaseModule):
        name = "ok"

        def __init__(self):
            self.outer = log

        def on_command_line(self):
            self.outer.append("cmd:ok")

        def on_sync_line(self, force, site_provisional=False):
            self.outer.append(f"sync:ok:{force}")

        def on_task_line(self, force):
            self.outer.append(f"task:ok:{force}")

    host = ModuleHost(object(), EventBus())
    host.register(Boom())  # 装配序在前: Ok 是「同线剩余模块」
    host.register(Ok())
    with pytest.raises(RuntimeError, match="hook 炸了"):
        host.run_command_line()
    with pytest.raises(RuntimeError, match="hook 炸了"):
        host.run_sync_line(force=False)
    with pytest.raises(RuntimeError, match="hook 炸了"):
        host.run_task_line(force=False)
    assert log == [], "异常 hook 之后的剩余模块 hooks 不得被调用(三条线同口径)"


def test_base_module_defaults_are_noops():
    """BaseModule 基类默认: sections() 空元组 / start-stop 无操作

    「只减样板, 不引入隐藏行为」是基类的立身之本 —— 基类若给 sections 返回非空,
    段认领完备守阵(claimed_sections)会被无端污染; start/stop 若非 no-op, 未覆写的子类
    会在装配/停用时被当成有实际动作的模块。
    """
    from auto_qb.core.module import BaseModule

    m = BaseModule()
    assert m.name == ""
    assert m.sections() == (), "基类不认领任何配置段"
    assert m.start(None, False) is None
    assert m.stop() is None


def test_state_service_save_failure_logs_and_swallows(monkeypatch):
    """save 落盘 OSError: 记 ERROR 不外抛(状态写失败不打挂主循环, 下次 flush 再试)

    变异面: 去掉 except OSError -> 磁盘满/权限错直接把主循环 tick 打挂(状态是辅助面,
    正确性在内存与 qB 侧; 一次写失败必须降级为可查的日志而不是停机)。
    """
    import logging

    from auto_qb.core import state as state_mod

    with tempfile.TemporaryDirectory() as td:
        svc = StateService(os.path.join(td, "state.json"))
        svc.data["k"] = 1
        monkeypatch.setattr(state_mod.utils, "atomic_write", lambda *a, **k: (_ for _ in ()).throw(OSError("磁盘满")))
        seen = []
        handler = logging.Handler()
        handler.emit = lambda rec: seen.append(rec)
        state_mod.logger.addHandler(handler)
        try:
            svc.save()  # 不得外抛
        finally:
            state_mod.logger.removeHandler(handler)
        assert any("保存状态文件失败" in r.getMessage() for r in seen), seen
        assert svc.data == {"k": 1}, "内存状态不得因落盘失败被清"


# ---------- W6(R30) 变异审计守阵: module.py 真洞补测 ----------


def test_appcontext_fresh_service_slots_default_none():
    """守阵(变异审计 W6, 极低危): fresh ctx 的全部服务/句柄槽位默认必须是 None(不是 "")

    AppContext 12 个槽位(store/api/state/notify/web/task_queue/trackers/maintenance/ops/
    traffic_snapshot/relocate/grouping)默认 None -> "" 同构变异: 生产路径 QbManager.__init__
    立即挂入覆盖全部槽位, 仅 fresh-ctx 契约断言可区分 —— 本条即该契约的红线。
    """
    from auto_qb.core.module import AppContext

    ctx = AppContext(object())
    for slot in (
        "store",
        "api",
        "state",
        "notify",
        "web",
        "task_queue",
        "trackers",
        "maintenance",
        "ops",
        "traffic_snapshot",
        "relocate",
        "grouping",
    ):
        assert getattr(ctx, slot) is None, f"fresh ctx 的 ctx.{slot} 默认必须是 None"


def test_base_module_apply_default_receipt_is_empty():
    """守阵(变异审计 W6, 极低危): BaseModule.apply 默认空回执 module=""

    默认回执的 module 字段是 self.name(基类 "") —— 换 None 即回执契约被破。
    """
    receipt = BaseModule().apply(object(), object())
    assert receipt == ApplyResult(module="", action="none", detail=""), "默认回执: module='', action='none'"


def test_register_global_tasks_no_queue_returns_zero():
    """守阵(变异审计 W6, 极低危): ctx.task_queue=None(未装配边缘)返回 0 且不入队"""
    from types import SimpleNamespace

    queue = _RecordingQueue()
    ctx = SimpleNamespace(task_queue=None)
    assert BaseModule().register_global_tasks(ctx, [("x", lambda: None, 1.0)]) == 0
    assert queue.added == []


def test_register_global_tasks_wires_internal_task_fields():
    """守阵(变异审计 W6, 中危): 全局任务接线逐位透传 kind=internal / name / interval / handler

    register_global_tasks 是 speed_curve / maintenance 共用的注册单点: kind 换名 ->
    has_named 去重失配(重复注册堆积双份周期任务); interval/handler 丢失 -> 任务静默失效
    或从分钟级变每秒发车。本条把 Task 四要素全部钉住。
    """
    from types import SimpleNamespace

    queue = _RecordingQueue()
    ctx = SimpleNamespace(task_queue=queue)
    h1, h2 = lambda: None, lambda: None  # noqa: E731
    n = BaseModule().register_global_tasks(ctx, [("curve_tick", h1, 300.0), ("maint_tick", h2, 60.0)])
    assert n == 2
    assert queue.has_named_queries == ["curve_tick", "maint_tick"], "幂等判据必须按任务名查询"
    assert [t.kind for t in queue.added] == ["internal", "internal"], "全局任务 kind 必须是 internal(去重判据)"
    assert [t.name for t in queue.added] == ["curve_tick", "maint_tick"]
    assert [t.interval for t in queue.added] == [300.0, 60.0], "interval 必须按 spec 透传(丢参变每秒发车)"
    assert queue.added[0].handler is h1 and queue.added[1].handler is h2, "handler 必须按 spec 透传"


def test_register_global_tasks_idempotent_skips_named():
    """守阵(变异审计 W6, 中危): 已在队列的同名任务幂等跳过(黄金法则 1)"""
    from types import SimpleNamespace

    queue = _RecordingQueue()
    queue.named.add("curve_tick")
    ctx = SimpleNamespace(task_queue=queue)
    n = BaseModule().register_global_tasks(ctx, [("curve_tick", lambda: None, 300.0)])
    assert n == 0, "同名任务已存在 -> 不重复入队"
    assert queue.added == []


def test_register_global_tasks_logs_created_count():
    """守阵(变异审计 W6, 低危): 入队后记「创建全局任务 N 个」INFO 审计日志(名单丢真即红)"""
    import logging
    from types import SimpleNamespace

    with capture_logs("auto_qb.core.module", level=logging.INFO) as cap:
        ctx = SimpleNamespace(task_queue=_RecordingQueue())
        BaseModule().register_global_tasks(
            ctx, [("curve_tick", lambda: None, 300.0), ("maint_tick", lambda: None, 60.0)]
        )
        assert any("创建全局任务 2 个" in r.getMessage() for r in cap.records), cap.text


def test_eventbus_fresh_bus_state_and_zero_subscriber_emit():
    """守阵(变异审计 W6, 低危): fresh 总线请求位/旗标为 False; 零订阅相位 emit 返回 0 不崩

    - fresh _replay_requested=True -> qbmanager 首轮即消费请求位, 首轮 added 相位被误抑制;
    - 零订阅相位 emit 的缺省 () -> None: tuple(None) TypeError(防御默认面)。
    """
    bus = EventBus()
    assert bus.replay_requested is False, "fresh 总线不得自带抑制请求位"
    assert bus.suppressed is False
    assert bus.emit("no_subscribers_phase") == 0, "零订阅相位: 无订阅者可调, 返回 0 且不得崩"


def test_module_host_register_nameless_object_fail_fast():
    """守阵(变异审计 W6, 低危): 无 name 属性的模块注册必须 fail-fast(getattr 缺省 "" 不可放行)"""
    log = []
    host, _, _ = _host_with(log, ["a"])
    with pytest.raises(ValueError):
        host.register(object())  # 无 name 属性: 缺省 "" -> `if not name` 必须拦下


def test_run_task_line_and_micro_line_pass_flags_verbatim():
    """守阵(变异审计 W6): task/micro 线 hook 按原值透传 force/dry_run; on_micro_line 按名探测

    - run_task_line 的 hook(None): force=True(强制刷新)传成 falsy, 表现层强制预取失效;
    - run_micro_line 的 getattr 探测名被改写 -> 微步线 hook 全部失联(ops 跳检相位机停摆);
    - run_micro_line 的 hook(None): dry_run=True(只观察)传成 falsy, 跳检相位机可能真发 qB 写。
    """
    log = []

    class TaskHook(BaseModule):
        name = "task_hook"

        def __init__(self):
            self.args = []

        def on_task_line(self, force):
            self.args.append(force)

    class MicroHook(BaseModule):
        name = "micro_hook"

        def __init__(self):
            self.args = []

        def on_micro_line(self, dry_run):
            self.args.append(dry_run)

    task_hook, micro_hook = TaskHook(), MicroHook()
    host = ModuleHost(object(), EventBus())
    host.register(_Recorder("plain", log))
    host.register(task_hook)
    host.register(micro_hook)
    host.run_task_line(force=True)
    assert task_hook.args == [True] and task_hook.args[0] is True, "force 必须原值透传"
    host.run_micro_line(dry_run=True)
    assert micro_hook.args == [True] and micro_hook.args[0] is True, "dry_run 必须原值透传且 hook 按名被调到"


def test_next_micro_run_at_aggregates_and_skips_absent():
    """守阵(变异审计 W6, 中危): 微步到期聚合 —— 缺方法模块跳过, None 过滤, 取 min

    next_micro_run_at 全家族变异(hasattr 恒 False / 探测名改写 / 过滤行失效 / is None 反转 /
    min(None)): 任一态都表现为「恒 None(微步饿死)」或「TypeError 崩溃」, 本条以混合模块
    组合一次钉死。
    """
    due_early, due_late, due_none = _DueModule("d1", 3.0), _DueModule("d2", 1.0), _DueModule("d3", None)
    host = ModuleHost(object(), EventBus())
    host.register(_Recorder("plain", []))  # 无 next_micro_run_at 属性: 必须被跳过
    host.register(due_early)
    host.register(due_none)
    host.register(due_late)
    assert host.next_micro_run_at() == 1.0, "取全部到期值的 min; 缺席模块与 None 报值不参与"


class _DueModule(BaseModule):
    """固定报到期时刻的假模块(next_micro_run_at 守阵用)"""
    def __init__(self, name, value):
        self.name = name
        self.value = value

    def next_micro_run_at(self):
        return self.value


class _RecordingQueue:
    """记录 has_named 查询与 add_tasks 收货的假队列(register_global_tasks 守阵用)"""
    def __init__(self):
        self.named = set()
        self.added = []
        self.has_named_queries = []

    def has_named(self, name):
        self.has_named_queries.append(name)
        return name in self.named

    def add_tasks(self, tasks):
        self.added.extend(tasks)
        self.named.update(t.name for t in tasks)
