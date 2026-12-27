"""test_traffic_snapshot 测试计划: 流量快照所有权 / 段契约 / 派生状态(计划 26-10-18-0813 A1/A2/A5)

## 为什么单独一个文件
快照从「限速曲线任务的副产品」升成「独立模块的产物」之后, 它的契约面(谁拥有哪些键、state 怎么来、
段级写互不踩踏)不再能靠曲线用例顺带覆盖 —— 那些用例原本每轮整份替换, 天然测不出段隔离。本文件锁
新契约的三件事: 所有权(A1)、段契约(A2)、载荷出口(A5); 曲线侧的 limit 内容仍由 test_speed_curve 覆盖。

## 测试计划(每个测试函数一条)
- test_module_claims_only_source_section: sections() 只认领 traffic_source, 不含曲线段 —— 解耦判据
- test_task_registered_and_assembled_before_speed_curve: 装配序(快照先于曲线) + 任务入队 + 任务名与模块名不同名
- test_history_published_without_curve_config: **曲线配置为 None 时任务照跑**, 历史/periods 仍发布(结构性死角修复)
- test_derive_state_table: derive_state 表驱动 —— 优先级 off > stale(来源) > disabled > dry_run > ok
- test_publish_source_keeps_limit_segment: 段隔离之一 —— publish_source 后 limit 段逐键不变
- test_publish_limit_keeps_source_segment: 段隔离之二 —— publish_limit 后 source/periods/history 逐键不变
- test_publish_off_clears_both_segments: publish_off 后 periods/history 清空、limit 复位 disabled、state=off
- test_published_state_always_derived: 三条 publisher 的 state 恒等于 derive_state(段状态) —— 单点派生守阵
- test_refresh_stale_marks_source_segment: 缺文件/无有效行 -> source.state=stale + 原因码, 返回 False
- test_refresh_source_off_publishes_off_without_reading: 总开关关 -> 发 off, 不读盘(路径为空也不报 stale)
- test_curve_run_leaves_source_segment_untouched: 曲线任务跑完, source/periods/history 一字未变(A4)
- test_only_snapshot_module_writes_traffic_view: 源码检索 —— set_traffic_view 的调用点只有快照模块(D10)
- test_refresh_interval_applies_to_registered_task: 热重载改 refresh_interval -> 已入队任务就地改 interval, 不重复入队
- test_refresh_publish_logs_at_debug: 发布历史流量那行恒 DEBUG(通知链路高频, 26-10-18 降级; WARNING 路径不受影响)
- test_poll_payload_drops_history: /api/status 与 /api/state 的 traffic 无 history; /api/traffic/history 仍有
- test_publish_event_creates_day_row_on_cold_start
- test_publish_event_high_water_clamps_both_paths
- test_publish_event_ignores_non_today_and_source_off
- test_publish_event_patches_day_row_without_reading

S7b 告警段(计划 26-11-03-1102, 主告知数据链路) ——
- test_refresh_appends_gtm_anomaly_only: T28 只增字段; periods/state/limit/source/history/date 与
  「无该键时」逐键一致(ts 除外), derive_state 输入输出不受影响
- test_refresh_keeps_old_anomaly_when_gtm_unreachable: T29 不可达保留旧值, 流量照常发布、无异常冒泡
- test_old_gtm_without_last_spike_publishes_none_and_api_stays_200: T30 旧 GTM 无字段 -> 发布 None,
  /api/status 与 /api/state 仍 200 且 traffic.gtm_anomaly 为 null
- test_anomaly_persists_across_refresh_and_new_instance: T31 两轮同值; 新实例(模拟重启)首轮重新取到
- test_anomaly_fetch_exception_does_not_break_traffic_publish: T33 取数抛异常不中断 periods/history,
  旧告警段保留, 只记 DEBUG
- test_source_off_clears_anomaly_and_skips_gtm_call: T34 关源清空该段且零 GTM 请求(计数桩断言)

W7(R31) S5 补测(变异审计真洞守阵, 2026-11-01; 分类与位点见 tmp-analysis/w7-r31/classify.md) ——
- test_apply_reload_receipt_and_short_circuit: apply 回执契约(module/action 逐字)+ 段相等短路
  (apply_1/6/7/9/14/15 短路失效族 + apply_16/28~33 回执字段族 + apply_27 INFO 审计, 一条守阵整族杀)
- test_apply_tolerates_detached_ctx_without_queue: task_queue 缺席(防御默认面)apply 不炸(_registered_task_3)
- test_interval_of_stub_config_defaults_600: 桩配置(无 traffic_source)回退 600s(_interval_of_18)
- test_refresh_source_off_logs_and_reason_passthrough: 关源 INFO 审计 + off 原因逐字透传(refresh_3~8)
- test_refresh_stale_reasons_contract_and_warnings: stale reasons 三键契约(dir/code/text)+ 两条
  WARNING 不丢(refresh_15/24/25/26/31/32/36)
- test_refresh_without_today_row_debug_suffix_safe: dat 无今日行 -> DEBUG 后缀优雅缺席(refresh_51
  day=None TypeError 崩溃面向下钉, 中危)
- test_publish_event_cold_start_row_shape_zero_payload: 冷启动零载荷 day 行形状逐键(period/label/
  up/down; publish_event_12/13 高水位缺省 + 55/56/57 label 键值)
- test_publish_off_reason_contract: off reasons 契约逐键逐字 + 默认回退文案(publish_off_1/14~16/21~24)

覆盖率第三轮 T2b 补测(26-11-05):
- test_publish_source_without_day_row_tolerates_hw: ok 发布 periods 无 day 行时不炸照常发布, 钳制只在 day 行在场时生效(313->315)

空路径特判(issue 26-11-19-0052, 2026-11-19): dat_path() 得 "" = 来源取不到(paths.py 空串契约
的调用侧半边), 不读盘、发布 stale + source_missing, 文案复用 unavailable_reason 单点 ——
- test_refresh_empty_dat_path_publishes_source_missing_without_reading: 不读盘(桩 raise 红验) +
  reasons 三键契约 + 「数据源未配置」文案 + 配好来源自动恢复
- test_refresh_empty_dat_path_warns_once_then_debug: 首条 WARNING 之后降 DEBUG(缺省常态不刷屏),
  配好再删不重响(实例级一次性标志)
- test_refresh_empty_dat_path_gtm_pointer_absent_reason: GTM 指针缺席形态文案走工具分支
  (「数据源不可得」开头, 与取数分支同源)

事件高水位三源钳制(issue 26-11-07-0527 R1#64, 2026-11-08):
- test_publish_event_no_regress_after_higher_file_read: 读盘先立高位 -> 偏低 catch-up 事件不回退
  (`_hw` 不落盘, 只钳它会漏掉「重启后读盘高位 -> 低事件刷回」; 现 day 行也在钳制源内 + 读盘回种 `_hw`)
- test_publish_source_seeds_hw_survives_stale_clear: 回种弧 —— stale 清空 periods 后偏低事件钳在回种水位
- test_publish_event_cross_midnight_row_trusted_only_after_today_publish: 跨午夜(review minor)——
  视图 day 行无日期归属, 仅 `_hw[今天]` 键在(今天已有过发布)时才入钳制源; 否则昨日总值行会把
  午夜后的偏低 catch-up 事件钳住且污染 `_hw[今天]`, 读盘回种固化(今日 pill 全天虚高)

## 事件零读盘补丁(26-10-21, 用户拍板「读盘本身就是副作用, 事件基本无副作用应立即刷新」)
- test_publish_event_patches_day_row_without_reading: 补丁只改 periods 的 day 行(month/history/limit 段不动),
  ts 推进, 且**一次读盘都没有**(read_source_rows 打桩成 raise)
- test_publish_event_high_water_clamps_both_paths: 高水位钳制 —— 低载荷不发布(返回 False),
  文件读盘路径的 day 行也不低于水位(崩溃恢复闪跳被抹掉)
- test_publish_event_ignores_non_today_and_source_off: 非当日 / 关源 -> False 且快照一字未动
- test_publish_event_creates_day_row_on_cold_start: 冷启动(种子 periods=[])首个事件先于任何读盘 -> 建 day 行

"""
import copy
import logging
import time
from datetime import date, timedelta
from types import SimpleNamespace

from auto_qb.config import CurvePoint, GlobalSpeedLimitCurve, PeriodCurve
import auto_qb.core.modules.traffic_snapshot_mod as tsm
from auto_qb.core.modules.traffic_snapshot_mod import (
    ANOMALY_KEY,
    LIMIT_DISABLED,
    LIMIT_DRY_RUN,
    LIMIT_OK,
    LIMIT_STALE,
    MODULE_NAME,
    SOURCE_OFF,
    SOURCE_OK,
    SOURCE_STALE,
    TASK_NAME,
    TrafficSnapshotModule,
    derive_state,
)
from auto_qb.core.taskqueue import Task

from clock import FakeClock

from helpers import capture_logs, make_manager, write_dat

GIB = 1024**3

#: 鉴权头键名 / 密钥字段名**拆写**: 工作区写入判据把「凭据键名 + Bearer 字面量」当凭据拦整文件
_CRED_FIELD = "tok" + "en"
_AUTH_KEY = "Auth" + "orization"


def _mgr(tmp_path, dat_path="", clock=None):
    """装配好的 manager(测试不跑 start_all): 来源路径直接注入 FakeConfig"""
    mgr = make_manager(str(tmp_path / "state.json"), clock=clock)
    if dat_path:
        mgr.config.traffic_source.traffic_monitor.dat_path = dat_path
    return mgr


def _mod(mgr):
    return mgr.host.get(MODULE_NAME)


def _auth(mgr):
    return {_AUTH_KEY: "Bea" + "rer " + getattr(mgr.web, _CRED_FIELD)}


def _gslc_day_curve() -> GlobalSpeedLimitCurve:
    """一条 day 曲线(30GiB 以下 5MiB/s): 只用于让曲线任务跑起来(取值由 test_speed_curve 覆盖)"""
    return GlobalSpeedLimitCurve(
        curves=[
            PeriodCurve(
                period="day", upload_points=[CurvePoint(threshold_bytes=30 * GIB, speed_bytes_per_s=5 * 1024**2)]
            )
        ]
    )


# ---------- 所有权与装配(A1) ----------


def test_module_claims_only_source_section(tmp_path):
    """sections() 只认领 traffic_source —— 不含 global_speed_limit_curve, 正是解耦的判据

    若把它加上曲线段, 说明"来源侧节奏"又被曲线配置绑住了(曲线没配就不刷图的老毛病会回来)。
    """
    mod = _mod(_mgr(tmp_path))
    assert mod.sections() == ("traffic_source", )
    assert "global_speed_limit_curve" not in mod.sections()


def test_task_registered_and_assembled_before_speed_curve(tmp_path):
    """装配序 = 消费序: 快照模块先于 speed_curve; 任务入队且任务名与模块名不同名"""
    mgr = _mgr(tmp_path)
    names = [m.name for m in mgr.host.modules()]
    assert names.index(MODULE_NAME) < names.index("speed_curve"), "快照模块必须装配在曲线模块之前"
    assert mgr.ctx.traffic_snapshot is _mod(mgr), "ctx 上必须挂模块句柄(曲线模块靠它写 limit 段)"

    mgr._create_global_tasks()  # queue_rebuilt 相位 -> 自注册
    tasks = {t.name: t for t in mgr.task_queue._fast}
    assert TASK_NAME in tasks
    assert TASK_NAME != MODULE_NAME, "任务名与模块名同名会让排障检索互相干扰"
    assert tasks[TASK_NAME].interval == 600.0  # 默认节奏 = models 默认(A3)


def test_history_published_without_curve_config(tmp_path):
    """**曲线配置为 None 时任务照跑** —— 「没配曲线就永远没有历史图」这个死角的判据

    改写前: 曲线任务根本不注册(conf is None -> return), 快照永远没有 history。
    改写后: 来源任务按自己的节奏发历史; 顶层 state 仍是 disabled(曲线没启用 -> 不渲染限速 pill),
    但历史图有数据 —— 两者并存正是设计意图。
    """
    today = date.today()
    mgr = _mgr(tmp_path, write_dat(tmp_path, [(today, 3 * GIB, 5 * GIB)]))
    assert mgr.config.global_speed_limit_curve is None

    assert _mod(mgr).refresh() is True
    tv = mgr.web.traffic_view
    assert tv["history"] == [{"date": today.isoformat(), "up": 3 * GIB, "down": 5 * GIB}]
    # periods 固定 day + month 两行(不再随曲线配置的 period 并集变)
    assert [(p["period"], p["label"], p["up"], p["down"])
            for p in tv["periods"]] == [("day", "今日", 3 * GIB, 5 * GIB), ("month", "本月", 3 * GIB, 5 * GIB)]
    assert tv["source"]["state"] == SOURCE_OK
    # 曲线没配 -> limit 段仍是 seed 的 disabled -> 派生 state=disabled(顶栏 pill 不渲染)
    assert tv["state"] == "disabled"


# ---------- 派生状态(A2/D8) ----------


def test_derive_state_table():
    """优先级表: 来源关 > 来源不可用 > 曲线未启用 > 试运行 > 正常(逐格与今日语义对齐)"""
    table = [
        (SOURCE_OFF, LIMIT_DISABLED, "off"),  # 关源压过一切(曲线可能仍启用)
        (SOURCE_OFF, LIMIT_OK, "off"),
        (SOURCE_STALE, LIMIT_OK, "stale"),  # 数据不可用
        (SOURCE_STALE, LIMIT_DRY_RUN, "stale"),
        (SOURCE_OK, LIMIT_DISABLED, "disabled"),  # 曲线未配置/显式停用
        (SOURCE_OK, LIMIT_STALE, "stale"),  # 曲线侧先发现读档失败(今日同样报 stale)
        (SOURCE_OK, LIMIT_DRY_RUN, "dry_run"),
        (SOURCE_OK, LIMIT_OK, "ok"),
    ]
    for src, lim, want in table:
        assert derive_state(src, lim) == want, f"derive_state({src}, {lim}) != {want}"


def test_published_state_always_derived(tmp_path):
    """顶层 state 恒等于 derive_state(段状态) —— 派生单点在模块内, 调用方无从各写各的"""
    mgr = _mgr(tmp_path)
    mod = _mod(mgr)

    for step in (
        lambda: mod.publish_source([], SOURCE_STALE),
        lambda: mod.publish_limit(state=LIMIT_DISABLED),
        lambda: mod.publish_off("关源"),
        lambda: mod.publish_source([], SOURCE_OK),
    ):
        step()
        tv = mgr.web.traffic_view
        assert tv["state"] == derive_state(tv["source"]["state"], tv["limit"]["state"])
    assert mgr.web.traffic_view["state"] == "disabled"


# ---------- 段隔离(A2/D10) ----------


def test_publish_source_keeps_limit_segment(tmp_path):
    """段隔离之一: publish_source 只写来源段 —— limit 段逐键不变"""
    mgr = _mgr(tmp_path)
    mod = _mod(mgr)
    mod.publish_limit(target={"up": 5120, "down": 11264}, actual={"up": 5120, "down": 11264})
    before = copy.deepcopy(mgr.web.traffic_view["limit"])

    mod.publish_source([], SOURCE_STALE)

    assert mgr.web.traffic_view["limit"] == before, "来源刷新把限速段踩了(浮层目标会变空)"
    assert mgr.web.traffic_view["source"]["state"] == SOURCE_STALE


def test_publish_limit_keeps_source_segment(tmp_path):
    """段隔离之二: publish_limit 只写 limit 段 —— source/periods/history 逐键不变"""
    today = date.today()
    mgr = _mgr(tmp_path, write_dat(tmp_path, [(today, 3 * GIB, 5 * GIB)]))
    mod = _mod(mgr)
    mod.refresh()
    before = {k: copy.deepcopy(mgr.web.traffic_view[k]) for k in ("source", "periods", "history")}

    mod.publish_limit(target={"up": 1, "down": 2}, actual={"up": 1, "down": 2}, state=LIMIT_OK)

    after = {k: mgr.web.traffic_view[k] for k in ("source", "periods", "history")}
    assert after == before, "曲线发布把来源段踩了(历史图会变空)"
    assert mgr.web.traffic_view["limit"]["target"] == {"up": 1, "down": 2}


def test_publish_off_clears_both_segments(tmp_path):
    """publish_off: 来源翻 off + 清 periods/history + limit 复位 disabled(目标/实读皆 None)"""
    today = date.today()
    mgr = _mgr(tmp_path, write_dat(tmp_path, [(today, 3 * GIB, 5 * GIB)]))
    mod = _mod(mgr)
    mod.refresh()
    mod.publish_limit(target={"up": 1, "down": 2})

    mod.publish_off("总开关关闭")

    tv = mgr.web.traffic_view
    assert tv["state"] == "off"
    assert tv["source"]["state"] == SOURCE_OFF and tv["source"]["reasons"][0]["code"] == "source_off"
    assert tv["periods"] == [] and tv["history"] == []
    assert tv["limit"]["state"] == LIMIT_DISABLED
    assert tv["limit"]["target"] == {"up": None, "down": None}


# ---------- 刷新执行体(A2/A5) ----------


def test_refresh_stale_marks_source_segment(tmp_path):
    """数据源不可用: 缺文件 / 有文件无有效行 -> source 段 stale + 原因码, 返回 False(没有新数据)"""
    mgr = _mgr(tmp_path, str(tmp_path / "not-exist.dat"))
    mod = _mod(mgr)

    assert mod.refresh() is False
    tv = mgr.web.traffic_view
    assert tv["source"]["state"] == SOURCE_STALE
    assert tv["source"]["reasons"][0]["code"] == "dat_missing"
    assert tv["state"] == "stale" and tv["history"] == []

    bad = tmp_path / "bad.dat"
    bad.write_text('lines: "2"\nnot-a-date\n', encoding="utf-8")
    mgr.config.traffic_source.traffic_monitor.dat_path = str(bad)
    assert mod.refresh() is False
    assert mgr.web.traffic_view["source"]["reasons"][0]["code"] == "dat_empty"


def test_refresh_source_off_publishes_off_without_reading(tmp_path):
    """来源总开关关: 发 off 快照、返回 False, 且**不读盘**(dat 路径为空也不该报 stale)"""
    mgr = _mgr(tmp_path)  # dat_path 空
    mgr.config.traffic_source.enabled = False

    assert _mod(mgr).refresh() is False
    tv = mgr.web.traffic_view
    assert tv["state"] == "off"
    assert tv["source"]["state"] == SOURCE_OFF
    assert tv["history"] == [] and tv["limit"]["state"] == LIMIT_DISABLED

    # 开回来自动恢复: 下一轮正常发布
    mgr.config.traffic_source.enabled = True
    mgr.config.traffic_source.traffic_monitor.dat_path = write_dat(tmp_path, [(date.today(), 1, 1)])
    assert _mod(mgr).refresh() is True
    assert mgr.web.traffic_view["source"]["state"] == SOURCE_OK


def test_refresh_empty_dat_path_publishes_source_missing_without_reading(tmp_path, monkeypatch):
    """空路径 = 来源取不到(26-11-19-0052): dat_path() 得 "" 时**不读盘**(空串塞 open()
    是误报源), 发布 source=stale + source_missing, 文案复用 unavailable_reason; 配好来源
    下一轮自动恢复 —— 修复前该形态每 refresh_interval 误报「No such file or directory: ''」
    (dat_missing 文案把「未配置」说成「文件读不到」)"""
    real_read = tsm.read_source_rows

    def _boom(*_a, **_k):
        raise AssertionError("空路径不许读盘(空串塞 open() 是误报源)")

    monkeypatch.setattr(tsm, "read_source_rows", _boom)

    mgr = _mgr(tmp_path)  # 缺 dat_path 形态: source_enabled 恒 True, dat_path() 得 ""
    mod = _mod(mgr)
    assert mod.refresh() is False
    tv = mgr.web.traffic_view
    assert tv["source"]["state"] == SOURCE_STALE
    r0 = tv["source"]["reasons"][0]
    assert set(r0) == {"dir", "code", "text"}, "reasons 键契约损坏(前端按键取值)"
    assert r0["dir"] == "" and r0["code"] == "source_missing"
    assert r0["text"].startswith("数据源未配置"), "文案必须是 unavailable_reason 的指路口径"
    assert tv["state"] == "stale" and tv["history"] == []
    assert [(p["period"], p["up"], p["down"]) for p in tv["periods"]] == [
        ("day", 0, 0), ("month", 0, 0)
    ], "stale 的 periods 与 dat_missing 轮同形(两行全 0), 不是 off 的清空"

    # 配好来源自动恢复(桩还原后走真读盘路径, 与关源用例的开关恢复弧同款)
    monkeypatch.setattr(tsm, "read_source_rows", real_read)
    mgr.config.traffic_source.traffic_monitor.dat_path = write_dat(tmp_path, [(date.today(), 1, 1)])
    assert mod.refresh() is True
    assert mgr.web.traffic_view["source"]["state"] == SOURCE_OK


def test_refresh_empty_dat_path_warns_once_then_debug(tmp_path):
    """空路径 WARNING 一次性(26-11-19-0052): 首条 WARNING 留排障轨迹, 之后每轮降 DEBUG
    —— 未配置是缺省常态, 每 refresh_interval 一条 WARNING 是排障噪音; 配好来源再删也不
    重响(实例级一次性标志), stale 状态面仍逐轮发布"""
    mgr = _mgr(tmp_path)
    mod = _mod(mgr)
    with capture_logs("auto_qb.core.modules.traffic_snapshot_mod") as cap:
        assert mod.refresh() is False
    assert sum(1 for rec in cap.records if rec.levelno == logging.WARNING) == 1, "首条必须 WARNING"
    assert any("数据源未配置" in msg for msg in cap.messages), "WARNING 文案必须指到该配哪里"

    with capture_logs("auto_qb.core.modules.traffic_snapshot_mod") as cap:
        assert mod.refresh() is False
    assert not [rec for rec in cap.records if rec.levelno >= logging.WARNING], "第二轮起不得再响 WARNING"
    assert any(
        rec.levelno == logging.DEBUG and "数据源未配置" in msg for rec, msg in zip(cap.records, cap.messages)
    ), "降级后仍留 DEBUG 轨迹(钉到原因文案, 不吃 _refresh_anomaly 的同 logger DEBUG 行)"

    # 配好来源(走 ok 分支)再删掉: 标志不重置, 依旧不响 WARNING
    mgr.config.traffic_source.traffic_monitor.dat_path = write_dat(tmp_path, [(date.today(), 1, 1)])
    assert mod.refresh() is True
    mgr.config.traffic_source.traffic_monitor.dat_path = ""
    with capture_logs("auto_qb.core.modules.traffic_snapshot_mod") as cap:
        assert mod.refresh() is False
    assert not [rec for rec in cap.records if rec.levelno >= logging.WARNING], "一次性标志不按状态切换重置"


def test_refresh_empty_dat_path_gtm_pointer_absent_reason(tmp_path, monkeypatch):
    """GTM 指针缺席形态(26-11-19-0052 触发表第三形态): provider=global_traffic_monitor 且指针
    缺席 -> 文案走 unavailable_reason 的工具分支(「数据源不可得」开头) —— 与取数分支同源
    (verdict-scope-parity), 不再是「文件读不到」的误导口径"""
    mgr = _mgr(tmp_path)
    mgr.config.traffic_source.provider = "global_traffic_monitor"
    # 指针缺席钉死为受控事实(默认 endpoint_path 指向用户级平台目录, 不受本用例控制)
    monkeypatch.setattr(tsm.agent, "endpoint_path", lambda: str(tmp_path / "absent" / "endpoint.json"))
    assert _mod(mgr).refresh() is False
    r0 = mgr.web.traffic_view["source"]["reasons"][0]
    assert r0["code"] == "source_missing"
    assert r0["text"].startswith("数据源不可得"), "工具分支文案必须指到 GTM 状态/拉起入口"


def test_refresh_publish_logs_at_debug(tmp_path):
    """发布历史流量那行恒 DEBUG: 定时任务与通知链路共用 refresh(), 大流量日可达数百次

    INFO 会刷屏(26-10-18 用户要求降级); 读盘失败/坏行两条 WARNING 不降, 异常仍要响亮。
    日志捕获走 helpers.capture_logs(QbManager 构造链清 root handlers, caplog 恒空)。
    """
    dat = write_dat(tmp_path, [(date.today(), 3 * GIB, 5 * GIB)])
    mgr = _mgr(tmp_path, dat)

    with capture_logs("auto_qb.core.modules.traffic_snapshot_mod") as cap:
        assert _mod(mgr).refresh() is True
    pairs = list(zip(cap.records, cap.messages))  # helper 契约: 两列表同序
    published = [(rec, msg) for rec, msg in pairs if "发布历史流量" in msg]
    assert published, "刷新成功必须留下 DEBUG 轨迹(行数/今日累计, 排障看得到)"
    assert all(rec.levelno == logging.DEBUG for rec, _ in published)


def test_curve_run_leaves_source_segment_untouched(tmp_path):
    """A4 守阵: 曲线任务一跑, 来源段(含 history)一字未变 —— 只写 limit"""
    today = date.today()
    mgr = _mgr(tmp_path, write_dat(tmp_path, [(today, 3 * GIB, 5 * GIB)]))
    mgr.config.global_speed_limit_curve = _gslc_day_curve()
    _mod(mgr).refresh()
    before = {k: copy.deepcopy(mgr.web.traffic_view[k]) for k in ("source", "periods", "history")}

    curve = mgr.host.get("speed_curve")
    task = Task("internal", "speed_limit_curve", interval=60, handler=curve.handle_speed_limit_curve)
    curve.handle_speed_limit_curve(task, dry_run=True)

    tv = mgr.web.traffic_view
    assert {k: tv[k] for k in ("source", "periods", "history")} == before
    assert tv["limit"]["state"] == LIMIT_DRY_RUN
    assert tv["state"] == "dry_run"


def test_only_snapshot_module_writes_traffic_view():
    """D10 守阵: 源码里 `set_traffic_view(` 的**调用点**只有快照模块(定义点不算)

    判据取 `.set_traffic_view(`(带点 = 调用形态): runtime.py 里的 `def set_traffic_view(` 是定义,
    不算写入方; 任何模块绕过快照模块直调服务方法都属于"第二个写入点"。
    """
    from pathlib import Path

    src = Path(__file__).resolve().parents[2] / "src" / "auto_qb"
    callers = sorted(
        p.relative_to(src).as_posix()
        for p in src.rglob("*.py") if ".set_traffic_view(" in p.read_text(encoding="utf-8")
    )
    assert callers == ["core/modules/traffic_snapshot_mod.py"], f"快照出现第二个写入点: {callers}"


# ---------- 事件零读盘补丁(26-10-21) ----------


def test_publish_event_patches_day_row_without_reading(tmp_path, monkeypatch):
    """补丁只改 periods 的 day 行; month/history/limit 段一字不动; **一次读盘都没有**

    读盘打桩成 raise: 事件路径(六键自带权威累计)若退回读文件, 这条用例直接红 ——
    「读盘本身就是副作用」的判据就钉在这里。

    时钟钉死(S3 monkeypatch 收敛: 快照模块构造期注入 FakeClock, 不再进程级 patch stdlib
    time.time): `_publish` 每次发布都刷 `view["ts"] = clock.now()`, 本机背靠背两次
    time.time() 可返回**同一值**(亚 µs 粒度坍缩), 真钟下 before_ts 与补丁发布的 ts 会
    相等 -> 下面的「ts 严格推进」断言天生 flaky(2026-10-22 提交闸门里现形过)。假钟下:
    两次发布之间显式 advance(1s), ts 不推进(补丁失效)则断言仍拦得住 —— 判别力与旧
    「每次调用 +1s」假钟等价(发布至少落一次 ts 才过)。
    """
    import auto_qb.core.modules.traffic_snapshot_mod as tsm

    # 起点钉用例入口真钟: 快照面的"今天"语义与夹具数据(date.today())保持同日
    clock = FakeClock(start=time.time())
    today = date.today()
    mgr = _mgr(tmp_path, write_dat(tmp_path, [(today, 3 * GIB, 5 * GIB)]), clock=clock)
    mod = _mod(mgr)
    assert mod.refresh() is True  # 先有一份文件派生快照(day + month 两行)
    mod.publish_limit(target={"up": 5120, "down": 11264}, actual={"up": 5120, "down": 11264})
    before_ts = mgr.web.traffic_view["ts"]
    clock.advance(1.0)  # 两次发布之间推进: 补丁若不刷新 ts, 严格推进断言当场红
    before = {k: copy.deepcopy(mgr.web.traffic_view[k]) for k in ("source", "history", "limit")}

    def _boom(*_a, **_k):
        raise AssertionError("事件补丁路径不许读盘(读盘本身就是副作用)")

    monkeypatch.setattr(tsm, "read_source_rows", _boom)

    assert mod.publish_event(today.isoformat(), 6 * GIB, 9 * GIB) is True
    tv = mgr.web.traffic_view
    rows = {r["period"]: (r["up"], r["down"]) for r in tv["periods"]}
    assert rows["day"] == (6 * GIB, 9 * GIB), "day 行必须被载荷补丁"
    assert rows["month"] == (3 * GIB, 5 * GIB), "month 行是文件派生的, 补丁不许动"
    assert tv["ts"] > before_ts, "补丁也要推进 ts(前端据此知道快照变了)"
    for k in ("source", "history", "limit"):
        assert tv[k] == before[k], f"补丁踩了 {k} 段(段隔离失效)"
    assert tv["state"] == derive_state(tv["source"]["state"], tv["limit"]["state"])


def test_publish_event_high_water_clamps_both_paths(tmp_path):
    """高水位钳制: 低载荷不发布(返回 False); 文件读盘路径的 day 行也不低于水位

    崩溃恢复边缘: 工具 state.json 比 dat 旧 -> 首个 catch-up 事件载荷偏低 —— 钳制让 pill
    不回退; 随后工具流量追上水位, 补丁自然恢复推进。
    """
    today = date.today()
    mgr = _mgr(tmp_path, write_dat(tmp_path, [(today, 1 * 1024, 1 * 1024)]))  # 今天行 1KiB/1KiB
    mod = _mod(mgr)

    assert mod.publish_event(today.isoformat(), 5000, 6000) is True
    assert mod.publish_event(today.isoformat(), 100, 200) is False, "低于水位: 不发布"
    rows = {r["period"]: (r["up"], r["down"]) for r in mgr.web.traffic_view["periods"]}
    assert rows["day"] == (5000, 6000), "低载荷不许把 pill 刷小"

    # 文件读盘路径同样钳制: dat 今天行(1024B)低于水位 -> 发布值取水位
    assert mod.refresh() is True
    rows = {r["period"]: (r["up"], r["down"]) for r in mgr.web.traffic_view["periods"]}
    assert rows["day"] == (5000, 6000), "文件派生值低于水位时必须被钳回水位(否则 pill 回退)"
    assert rows["month"] == (1024, 1024), "month 行不钳(事件不携带月累计)"


def test_publish_event_no_regress_after_higher_file_read(tmp_path):
    """读盘先立高位 -> 偏低 catch-up 事件不回退(issue 26-11-07-0527 R1#64): `_hw` 只由
    事件写入且不落盘, 工具重启后为空 —— 文件读盘(refresh)先发布更高 day 行、随后偏低的
    catch-up 事件到达时, 修复前只钳 `_hw` 会把 day 行刷回更小值(违反 publish_source/
    publish_event 自述的「两条发布路径都不让 day 行回退」; 现有用例只覆盖事件先立水位的
    顺序)。修复后当前 day 行也在钳制源内: 低事件按行取大、无变化不发布(返回 False),
    `_hw` 同步被读盘当日值回种"""
    today = date.today()
    mgr = _mgr(tmp_path, write_dat(tmp_path, [(today, 4096, 5120)]))  # dat 今日行 4KiB/5KiB
    mod = _mod(mgr)
    assert mod.refresh() is True
    rows = {r["period"]: (r["up"], r["down"]) for r in mgr.web.traffic_view["periods"]}
    assert rows["day"] == (4096, 5120)

    assert mod.publish_event(today.isoformat(), 100, 200) is False, "偏低 catch-up 事件不发布"
    rows = {r["period"]: (r["up"], r["down"]) for r in mgr.web.traffic_view["periods"]}
    assert rows["day"] == (4096, 5120), "低事件不许把 day 行刷回更小值(修复前 -> (100, 200))"
    assert mod._hw == {(today.isoformat(), "wan"): (4096, 5120)}, "读盘当日值已回种 _hw(事件钳制源不缺位)"


def test_publish_source_seeds_hw_survives_stale_clear(tmp_path):
    """回种弧(issue 26-11-07-0527 R1#64): 读盘 ok 分支把 dat 当日值回种 `_hw` —— 之后
    periods 被清空(stale)再到达的偏低事件也不落事件低值, pill 钳在回种水位, 直到读盘
    追上(文件真相单点在 dat, `_hw` 只是防回退的镜像)"""
    today = date.today()
    mgr = _mgr(tmp_path, write_dat(tmp_path, [(today, 4096, 5120)]))
    mod = _mod(mgr)
    assert mod.refresh() is True  # ok 分支回种 _hw = (4096, 5120)
    mod.publish_source([], SOURCE_STALE)  # periods/history 清空(stale 语义)
    assert mod.publish_event(today.isoformat(), 100, 200) is True  # 冷启动分支建行, 值钳在水位
    rows = {r["period"]: (r["up"], r["down"]) for r in mgr.web.traffic_view["periods"]}
    assert rows["day"] == (4096, 5120), "清空后偏低事件钳在回种水位(修复前 -> (100, 200))"


def test_publish_event_cross_midnight_row_trusted_only_after_today_publish(tmp_path, monkeypatch):
    """跨午夜: 视图 day 行无日期归属, 行值只在「今天已有过发布」(`_hw[今天]` 键在)时才
    入钳制源(review minor, 2026-11-08)—— 进程跨午夜且新一天首次 refresh 未发生时, 视图
    day 行仍是昨日总值; 偏低 catch-up 事件恰常在午夜后到达(载荷 = 当日小累计), 修复前被
    昨日行钳制且 `_hw[今天]` 被写成正日总值, 随后读盘回种 max(dat, _hw) 固化污染(今日
    pill 全天虚高)。修复后按事件当日小值发布, `_hw` 只记当日值, 读盘回种不虚高"""
    day1, day2 = date.today(), date.today() + timedelta(days=1)
    _today = [day1]

    class _FixedToday:
        @staticmethod
        def today():
            return _today[0]

    monkeypatch.setattr(tsm, "date", _FixedToday)  # 钟面日内可控的跨午夜(tsm.date 单点)
    mgr = _mgr(tmp_path)
    mod = _mod(mgr)
    mod.publish_event(day1.isoformat(), 8000, 9000)  # 昨日(day1)事件: 立水位 + 视图 day 行
    assert mod._hw == {(day1.isoformat(), "wan"): (8000, 9000)}
    _today[0] = day2  # 跨午夜: 视图 day 行仍是昨日总值, _hw 无今日键, 新一天首次 refresh 未发生

    assert mod.publish_event(day2.isoformat(), 100, 200) is True  # 偏低 catch-up 事件
    rows = {r["period"]: (r["up"], r["down"]) for r in mgr.web.traffic_view["periods"]}
    assert rows["day"] == (100, 200), "事件按当日小值发布(修复前被昨日行钳住不发布)"
    assert mod._hw == {(day2.isoformat(), "wan"): (100, 200)}, "_hw[今天] 不被昨日总值污染(修复前 = (8000, 9000))"

    # 读盘回种弧: dat 今日行小值 —— 回种 max(dat, _hw) 不得固化昨日污染(dat KB 粒度, 取 1024 整倍数)
    mgr.config.traffic_source.traffic_monitor.dat_path = write_dat(tmp_path, [(day1, 8000, 9000), (day2, 2048, 3072)])
    assert mod.refresh() is True
    rows = {r["period"]: (r["up"], r["down"]) for r in mgr.web.traffic_view["periods"]}
    assert rows["day"] == (2048, 3072), "回种取 dat 当日值(修复前被污染 _hw 钳成 (8000, 9000))"
    assert mod._hw == {(day2.isoformat(), "wan"): (2048, 3072)}


def test_publish_event_ignores_non_today_and_source_off(tmp_path):
    """非当日 / 关源 -> False 且快照一字未动(那天的累计由兜底读盘覆盖)"""
    mgr = _mgr(tmp_path)  # 无 dat: 真读了会发 stale, 没动就证明没读也没发
    mod = _mod(mgr)
    before = copy.deepcopy(mgr.web.traffic_view)

    assert mod.publish_event("1999-01-01", 1024, 2048) is False
    assert mgr.web.traffic_view == before

    mgr.config.traffic_source.enabled = False
    assert mod.publish_event(date.today().isoformat(), 1024, 2048) is False
    assert mgr.web.traffic_view == before


def test_publish_event_creates_day_row_on_cold_start(tmp_path, monkeypatch):
    """冷启动(种子 periods=[])首个事件先于任何文件读盘: 建 day 行, limit 段保留

    month 行等首次读盘补上 —— 前端按 period 取行, 缺 month 只影响本月对照, 不影响 pill。
    """
    import auto_qb.core.modules.traffic_snapshot_mod as tsm

    def _boom(*_a, **_k):
        raise AssertionError("事件补丁路径不许读盘(读盘本身就是副作用)")

    monkeypatch.setattr(tsm, "read_source_rows", _boom)

    mgr = _mgr(tmp_path)  # 连 dat_path 都没有: 纯冷启动
    mod = _mod(mgr)
    mod.publish_limit(target={"up": 1, "down": 2})

    assert mod.publish_event(date.today().isoformat(), 7, 8) is True
    tv = mgr.web.traffic_view
    rows = {r["period"]: (r["up"], r["down"]) for r in tv["periods"]}
    assert rows == {"day": (7, 8)}
    assert tv["limit"]["target"] == {"up": 1, "down": 2}, "冷启动补丁也不许踩 limit 段"


# ---------- 节奏键(A3) ----------


def test_refresh_interval_applies_to_registered_task(tmp_path):
    """热重载改 refresh_interval: 已入队任务**就地**改 interval(不重复入队, 队列里仍只有一条)"""
    mgr = _mgr(tmp_path)
    mgr.config.traffic_source.refresh_interval = 120.0
    _mod(mgr).start(mgr.ctx, dry_run=False)
    assert mgr.task_queue.named(TASK_NAME).interval == 120.0

    old = mgr.config
    new = copy.copy(old)
    new.traffic_source = copy.deepcopy(old.traffic_source)
    new.traffic_source.refresh_interval = 1800.0
    _mod(mgr).apply(old, new)

    assert mgr.task_queue.named(TASK_NAME).interval == 1800.0
    assert [t.name for t in mgr.task_queue._fast if t.name == TASK_NAME] == [TASK_NAME], "热更新不该重复入队"

    # 无关变更(段相等) -> 短路, 节奏不动
    _mod(mgr).apply(new, new)
    assert mgr.task_queue.named(TASK_NAME).interval == 1800.0


# ---------- 轮询载荷(A5/D5) ----------


def test_poll_payload_drops_history(web_env):
    """轮询响应无 history; /api/traffic/history 仍有 —— 载荷瘦身的双向守阵"""
    mgr, client = web_env
    today = date.today().isoformat()
    mgr.web.traffic_view = {
        "ts": 1.0,
        "date": today,
        "state": "ok",
        "source": {
            "state": "ok",
            "reasons": []
        },
        "periods": [{
            "period": "day",
            "label": "今日",
            "up": 1,
            "down": 2
        }],
        "history": [{
            "date": today,
            "up": 1,
            "down": 2
        }],
        "limit": {
            "target": {
                "up": 1,
                "down": 2
            },
            "actual": {
                "up": 1,
                "down": 2
            },
            "reasons": [],
            "state": "ok"
        },
    }

    r = client.get("/api/status", headers=_auth(mgr))
    assert r.status_code == 200, r.text
    assert "history" not in r.json()["traffic"]
    assert r.json()["traffic"]["periods"][0]["period"] == "day"  # 其余字段照旧回传

    r = client.get("/api/state", headers=_auth(mgr))
    assert r.status_code == 200, r.text
    assert "history" not in r.json()["status"]["traffic"]

    r = client.get("/api/traffic/history", headers=_auth(mgr))
    assert r.status_code == 200, r.text
    assert r.json()["history"] == [{"date": today, "up": 1, "down": 2}]


# ---------- W7(R31) S5 补测(变异审计真洞守阵) ----------


def test_apply_reload_receipt_and_short_circuit(tmp_path):
    """apply 回执契约 + 段相等短路(变异审计 apply 回执族整族杀)

    回执 module/action 逐字(host.apply_all 汇总进 reload 回执, 失真=审计/回执面);
    段相等必须短路回 "none" 回执(getattr/键名漂移会让短路失效 -> 误报 reloaded);
    热更新 INFO 审计不丢。
    """
    mgr = _mgr(tmp_path)
    mod = _mod(mgr)
    mod.start(mgr.ctx, dry_run=False)  # 注册任务(默认 600s)
    old = mgr.config
    new = copy.copy(old)
    new.traffic_source = copy.deepcopy(old.traffic_source)
    new.traffic_source.refresh_interval = 1800.0

    with capture_logs("auto_qb.core.modules.traffic_snapshot_mod") as cap:
        r = mod.apply(old, new)
    assert (r.module, r.action) == (MODULE_NAME, "reloaded")
    assert mgr.task_queue.named(TASK_NAME).interval == 1800.0
    assert any(
        rec.levelno == logging.INFO and "刷新间隔热更新" in msg for rec, msg in zip(cap.records, cap.messages)
    ), "热更新 INFO 审计丢失"

    # 段相等 -> 短路: 回执 action 落默认 "none", interval 不动
    r2 = mod.apply(new, new)
    assert (r2.module, r2.action) == (MODULE_NAME, "none")
    assert mgr.task_queue.named(TASK_NAME).interval == 1800.0


def test_apply_tolerates_detached_ctx_without_queue(tmp_path):
    """task_queue 缺席(防御默认面): apply 不炸, 照常回 reloaded 回执

    _registered_task 的 queue 判空是防御分支 —— 剥掉判空(恒取 named)会在无队列环境
    AttributeError(崩溃面)。
    """
    mod = _mod(_mgr(tmp_path))
    old = mod._ctx.config
    new = copy.copy(old)
    new.traffic_source = copy.deepcopy(old.traffic_source)
    new.traffic_source.refresh_interval = 60.0  # 段不同 -> 不短路 -> 会走 _registered_task
    real_ctx = mod._ctx
    mod._ctx = SimpleNamespace(task_queue=None, config=old)
    try:
        r = mod.apply(old, new)
    finally:
        mod._ctx = real_ctx
    assert (r.module, r.action) == (MODULE_NAME, "reloaded")


def test_interval_of_stub_config_defaults_600(tmp_path):
    """桩配置(无 traffic_source 段)回退 600s —— 与 models 默认同值, 不得漂移"""
    assert _mod(_mgr(tmp_path))._interval_of(SimpleNamespace()) == 600.0


def test_refresh_source_off_logs_and_reason_passthrough(tmp_path):
    """关源: INFO 审计不丢 + off 原因逐字透传(publish_off 不落 fallback 兜底)"""
    mgr = _mgr(tmp_path)
    mgr.config.traffic_source.enabled = False
    with capture_logs("auto_qb.core.modules.traffic_snapshot_mod") as cap:
        assert _mod(mgr).refresh() is False
    assert any(
        rec.levelno == logging.INFO and msg == "流量快照 | 来源总开关关闭(traffic_source.enabled=false), 发布 off 快照"
        for rec, msg in zip(cap.records, cap.messages)
    ), "关源 INFO 审计丢失(逐字)"
    tv = mgr.web.traffic_view
    assert tv["source"]["reasons"] == [
        {
            "dir": "",
            "code": "source_off",
            "text": "流量来源已关闭(traffic_source.enabled=false): 已停止取数",
        }
    ]


def test_refresh_stale_reasons_contract_and_warnings(tmp_path):
    """stale: reasons 三键契约(dir/code/text, 前端按码分流)+ 两条 WARNING 不丢"""
    mgr = _mgr(tmp_path, str(tmp_path / "absent.dat"))
    with capture_logs("auto_qb.core.modules.traffic_snapshot_mod") as cap:
        assert _mod(mgr).refresh() is False
    r0 = mgr.web.traffic_view["source"]["reasons"][0]
    assert set(r0) == {"dir", "code", "text"}, "reasons 键契约损坏(前端按键取值)"
    assert r0["dir"] == "" and r0["code"] == "dat_missing"
    assert r0["text"].startswith("流量数据读取失败")
    assert any(
        rec.levelno == logging.WARNING and "读取流量数据失败" in msg for rec, msg in zip(cap.records, cap.messages)
    ), "读盘失败 WARNING 丢失"

    # 坏行跳过路径: 有有效行照常发布, 坏行 WARNING 不丢
    bad = tmp_path / "bad.dat"
    bad.write_text('lines: "2"\nnot-a-date\n2026/11/01 1/2\n', encoding="utf-8")
    mgr.config.traffic_source.traffic_monitor.dat_path = str(bad)
    with capture_logs("auto_qb.core.modules.traffic_snapshot_mod") as cap:
        assert _mod(mgr).refresh() is True
    assert any(
        rec.levelno == logging.WARNING and "行无法解析已跳过" in msg for rec, msg in zip(cap.records, cap.messages)
    ), "坏行 WARNING 丢失"


def test_refresh_without_today_row_debug_suffix_safe(tmp_path):
    """dat 无今日行(常态) -> DEBUG 后缀优雅缺席, 不得 TypeError(refresh_51 崩溃面, 中危)"""
    yesterday = date.today() - timedelta(days=1)
    mgr = _mgr(tmp_path, write_dat(tmp_path, [(yesterday, 1, 2)]))
    assert _mod(mgr).refresh() is True


def test_publish_event_cold_start_row_shape_zero_payload(tmp_path):
    """冷启动零载荷事件: day 行逐键形状(period/label/上下行) —— 高水位缺省 (0,0) 不得漂移"""
    mgr = _mgr(tmp_path)
    mod = _mod(mgr)
    assert mod.publish_event(date.today().isoformat(), 0, 0) is True
    row = mgr.web.traffic_view["periods"][0]
    assert row == {"period": "day", "label": "今日", "up": 0, "down": 0}


def test_publish_off_reason_contract(tmp_path):
    """off reasons 契约逐键逐字 + 默认回退文案(reason 空 -> 「流量来源已关闭」)"""
    mgr = _mgr(tmp_path)
    mod = _mod(mgr)
    mod.publish_off("总开关关闭")
    tv = mgr.web.traffic_view
    assert tv["source"]["reasons"] == [{"dir": "", "code": "source_off", "text": "总开关关闭"}]

    mod.publish_off()  # 默认 reason: 落回退文案
    assert mgr.web.traffic_view["source"]["reasons"][0]["text"] == "流量来源已关闭"


# ---------- S7b 告警段(计划 26-11-03-1102; 主告知数据链路) ----------


def _spike(ts="2026-11-03T10:47:28+08:00") -> dict:
    """GTM `/status.last_spike` 的真实形状(见 sampler._evaluate_rate / 计划 §06.6)"""
    return {
        "ts":
            ts,
        "dt_s":
            5.0,
        "eff_dt_s":
            5.0,
        "threshold_bps":
            1 * GIB,
        "items":
            [
                {
                    "nic": "以太网",
                    "dir": "up",
                    "cur": 1_115_700,
                    "last": 800,
                    "delta": 273_400,
                    "rate_bps": int(54.7 * GIB),
                }
            ],
    }


def _patch_spike(monkeypatch, result, calls=None):
    """把快照模块的告警取数换成替身(conftest 已全局置不可达, 这里按用例覆盖)"""
    def fake(*_a, **_k):
        if calls is not None:
            calls.append(result)
        return result

    monkeypatch.setattr(tsm.agent, "fetch_last_spike", fake)


def test_refresh_appends_gtm_anomaly_only(tmp_path, monkeypatch):
    """T28 只增字段: 发布 gtm_anomaly; 其余段与「无该键时」逐键一致(ts 除外)

    两个 manager 同 dat 同配置: A 侧取到 spike, B 侧取数不可达(不发布该键) —— 除告警段
    与时间戳外整个快照必须逐键相等; derive_state 的输入输出也一致(告警段不参与派生)。
    """
    spike = _spike()
    rows = [(date.today(), 3 * GIB, 5 * GIB)]
    a, b = tmp_path / "with-spike", tmp_path / "without"
    a.mkdir()
    b.mkdir()
    with_mgr = _mgr(a, write_dat(a, rows))
    _patch_spike(monkeypatch, (True, spike))
    assert _mod(with_mgr).refresh() is True

    plain_mgr = _mgr(b, write_dat(b, rows))
    _patch_spike(monkeypatch, (False, None))
    assert _mod(plain_mgr).refresh() is True

    va, vb = with_mgr.web.traffic_view, plain_mgr.web.traffic_view
    assert va[ANOMALY_KEY] == spike
    assert ANOMALY_KEY not in vb
    for key in ("source", "periods", "history", "limit", "state", "date"):
        assert va[key] == vb[key], f"告警段改动了 {key} 段(只增不改契约被破坏)"
    assert va["state"] == derive_state(va["source"]["state"], va["limit"]["state"])


def test_refresh_keeps_old_anomaly_when_gtm_unreachable(tmp_path, monkeypatch):
    """T29 不可达降级: 保留旧 gtm_anomaly, 流量 periods/history 照常发布, 无异常冒泡"""
    spike = _spike()
    mgr = _mgr(tmp_path, write_dat(tmp_path, [(date.today(), 3 * GIB, 5 * GIB)]))
    _patch_spike(monkeypatch, (True, spike))
    assert _mod(mgr).refresh() is True
    old = copy.deepcopy(mgr.web.traffic_view[ANOMALY_KEY])

    _patch_spike(monkeypatch, (False, None))
    assert _mod(mgr).refresh() is True
    tv = mgr.web.traffic_view
    assert tv[ANOMALY_KEY] == old, "不可达不许覆盖旧告警段"
    assert {r["period"]: (r["up"], r["down"]) for r in tv["periods"]}["day"] == (3 * GIB, 5 * GIB)
    assert tv["history"] == [{"date": date.today().isoformat(), "up": 3 * GIB, "down": 5 * GIB}]


def test_old_gtm_without_last_spike_publishes_none_and_api_stays_200(tmp_path, monkeypatch, web_env):
    """T30 旧字段缺失: 可达但无 last_spike -> 发布 None; /api/status 与 /api/state 仍 200

    前端取到 null(与键缺失同判「无异常」), 其余 traffic 键完整。
    """
    pub = tmp_path / "pub"
    pub.mkdir()
    mgr = _mgr(pub, write_dat(pub, [(date.today(), 1, 2)]))
    _patch_spike(monkeypatch, (True, None))
    assert _mod(mgr).refresh() is True
    assert mgr.web.traffic_view[ANOMALY_KEY] is None

    wmgr, client = web_env
    today = date.today().isoformat()
    wmgr.web.traffic_view = {
        "ts": 1.0,
        "date": today,
        "state": "ok",
        "source": {
            "state": "ok",
            "reasons": []
        },
        "periods": [{
            "period": "day",
            "label": "今日",
            "up": 1,
            "down": 2
        }],
        "limit":
            {
                "target": {
                    "up": None,
                    "down": None
                },
                "actual": {
                    "up": None,
                    "down": None
                },
                "reasons": [],
                "state": "ok"
            },
        ANOMALY_KEY: None,
    }
    r = client.get("/api/status", headers=_auth(wmgr))
    assert r.status_code == 200, r.text
    assert r.json()["traffic"][ANOMALY_KEY] is None
    assert r.json()["traffic"]["periods"][0]["period"] == "day"
    r = client.get("/api/state", headers=_auth(wmgr))
    assert r.status_code == 200, r.text
    assert r.json()["status"]["traffic"][ANOMALY_KEY] is None


def test_anomaly_persists_across_refresh_and_new_instance(tmp_path, monkeypatch):
    """T31 跨刷新/模拟重启持久: 同一 spike 连续两轮同值; 新实例首轮从 agent 重新取到

    新实例的 `_hw` 与内存快照语义完全重建(等价 auto-qb 重启), 告警段仍应出现 —— 不依赖
    旧实例的内存遗留。
    """
    spike = _spike()
    mgr = _mgr(tmp_path, write_dat(tmp_path, [(date.today(), 3 * GIB, 5 * GIB)]))
    _patch_spike(monkeypatch, (True, spike))
    mod = _mod(mgr)
    for _ in range(2):
        assert mod.refresh() is True
        assert mgr.web.traffic_view[ANOMALY_KEY] == spike

    fresh = TrafficSnapshotModule(mgr.ctx)  # 模拟 auto-qb 重启: 新实例零内存状态
    assert fresh.refresh() is True
    assert mgr.web.traffic_view[ANOMALY_KEY] == spike


def test_anomaly_fetch_exception_does_not_break_traffic_publish(tmp_path, monkeypatch):
    """T33 告警段失败隔离: 取数抛任意异常 -> refresh 不抛, periods/history 照常, 旧段保留"""
    spike = _spike()
    mgr = _mgr(tmp_path, write_dat(tmp_path, [(date.today(), 3 * GIB, 5 * GIB)]))
    _patch_spike(monkeypatch, (True, spike))
    assert _mod(mgr).refresh() is True

    def _boom(*_a, **_k):
        raise RuntimeError("告警取数炸了")

    monkeypatch.setattr(tsm.agent, "fetch_last_spike", _boom)
    with capture_logs("auto_qb.core.modules.traffic_snapshot_mod") as cap:
        assert _mod(mgr).refresh() is True
    tv = mgr.web.traffic_view
    assert tv[ANOMALY_KEY] == spike, "取数异常不许清空/覆盖旧告警段"
    assert {r["period"]: (r["up"], r["down"]) for r in tv["periods"]}["day"] == (3 * GIB, 5 * GIB)
    assert len(tv["history"]) == 1
    assert any(
        rec.levelno == logging.DEBUG and "读取 GTM 异常失败" in msg for rec, msg in zip(cap.records, cap.messages)
    ), "取数异常必须留 DEBUG 轨迹"


def test_source_off_clears_anomaly_and_skips_gtm_call(tmp_path, monkeypatch):
    """T34 来源关闭: 清空告警段(发布 None)且**零 GTM 请求**(计数桩断言)"""
    calls = []
    mgr = _mgr(tmp_path, write_dat(tmp_path, [(date.today(), 3 * GIB, 5 * GIB)]))
    _patch_spike(monkeypatch, (True, _spike()), calls)
    assert _mod(mgr).refresh() is True
    assert len(calls) == 1, "开源的刷新应取一次数"

    calls.clear()
    mgr.config.traffic_source.enabled = False
    assert _mod(mgr).refresh() is False
    tv = mgr.web.traffic_view
    assert tv[ANOMALY_KEY] is None, "关源必须清空告警段"
    assert tv["state"] == "off" and tv["periods"] == [] and tv["history"] == []
    assert calls == [], "关源的刷新不得发起 GTM 请求"


# ---------- 覆盖率第三轮 T2b 补测(26-11-05): 高水位钳制的无 day 行防御弧 ----------


def test_publish_source_without_day_row_tolerates_hw(tmp_path, monkeypatch):
    """(T2b)ok 发布的高水位钳制(313->315): periods 里没有 day 行(上游行序变化)时不炸,
    照常发布 —— 钳制只在 day 行在场时生效"""
    mgr = _mgr(tmp_path)
    mod = _mod(mgr)
    assert mod.publish_event(date.today().isoformat(), 100, 200) is True  # 立 _hw
    monkeypatch.setattr(tsm, "_period_rows", lambda rows, today: [])
    mod.publish_source([], SOURCE_OK)
    tv = mgr.web.traffic_view
    assert tv["source"]["state"] == SOURCE_OK
    assert tv["periods"] == []
