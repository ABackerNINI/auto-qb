"""test_webui_delta_delta 测试计划: WebUI 增量时间线(plan 26-10-07-0414 S2/S3)

被测面: WebUIRuntime 的时间线落代(_fold_delta_pending_locked, S4a 起只记键 + 字段名)/
store 增量排空与脏行键推导(_drain_delta_locked)/原 R11 重建理由集合(不再降 full, D19)/
views._build_group_view 的构建期交叉键回传(S2); ensure_state 单形状 full 标志恒在(D17)与
_reduce_delta 按代回放取净效应(D20); 剧键等价映射与迁移候选暂存(S8); S9a 单剧可调用等价;
S9b show 视图解锁(时间线 show 桶推导/局部重聚合/show 归约)。

## 测试计划(每个测试函数一条)
- test_timeline_appends_per_publish_and_truncates: 时间线落代/截断 —— 每次发布恰追加一条目(ver 与 group_view_ver 对齐, 本仓 ver 单调), 条目形状 = ver/full/upsert/removed/unrecognized_changed 五键, upsert 桶为 {行键: 字段名集}; 窗口常量 300 代(S6/D21), MAX+5 次发布后按 maxlen 截断(最旧 5 条被挤掉)
- test_same_tick_upsert_removed_cancel: 交叉抵消(R5) —— 同拍同视图 upsert/removed 同键落代前两清(H3 同拍增删净零), 异键照常保留; show 桶在本用例键源(不在剧键映射)下恒空
- test_group_key_migration_old_removed_new_upsert: 组键迁移待办(P7) —— 重键(旧键解散+新键接替)不再标 full(D19): 全量重建后逐字段做差, 旧键 removed + 新键补丁, 视图无孤儿行且新行建出
- test_gate_skipped_round_keys_survive_to_next_gen: 门控跳拍累积(R4) —— 上一版未被取走时 flush 只排空累积不落代, 键集(含组键)并入下一代条目不丢
- test_full_downgrade_sources_matrix: 原降级源矩阵(D19) —— config_reload/hr_revision/shows_pending/cross_group 只触发全量重建, 落代 full 恒 False 且理由随代清空; 进程重启 = ver 时间播种 + 时间线/累积器为空, 旧客户端 rid 窗外或 rid>ver 才全量
- test_all_rebuild_reasons_stay_field_level: 11 个重建源逐一注入(D19 验收) —— 原 full 降级理由全部只触全量重建做差, 落代 full 恒 False、时间线仍字段名集、归约仍回字段补丁(S7a 起 torrent 视图 delta 桶含 torrents+singles)
- test_full_reason_registration_points_present: D19 登记点静态守阵 —— 11 个 full 降级理由逐一定位源码 modname.qualname, inspect.getsource 断言理由字面量仍在登记调用中, 防只换合成入口 reason 字符串的假覆盖
- test_full_reason_real_paths_enter_pending_set: D19 登记路径行为守阵 —— 不经 mark_dirty 合成入口的真路径(_drain_delta_locked 组键迁移/removed hash 查不到组键、mark_shows_pending 归位、flush_views hr_revision 波次)确实把 reason 写进 _pending_full_reasons; cross_group/show_unrecognized 由静态守阵覆盖
- test_group_removed_key_unresolvable_full: 组行 removed 键推导(D19) —— removed hash 组键查得到且组仍在 -> 组键进 upsert; 组已解散 -> 组键进 removed; 查不到(与"从未归组"不可区分) -> 本代只触全量重建, 落代仍字段级
- test_error_reason_refresh_row_level_upsert: 错误原因预取按行级归约(S2 补丁, 源标签 "tracker_error_refresh") —— 走真 refresh_tracker_health 改写 tracker_error_msg, 仅原因刷新、store 零增量 -> 受影响行进 torrent/group 桶 upsert 且该代不 full; 门控跳拍键集暂存不丢(R4); 无变化轮不登记
- test_site_alert_refresh_row_level_upsert: 站点健康(site_alert)变化按行级归约(计划 26-10-19-2007 S2) —— 疑似态不改展示值不登记; 满窗转亮 -> 行进 torrent 桶、组键进 group 桶、该代不 full, 平铺行带 site_alert/site_alert_msg
- test_full_flag_always_present: D17 验收 —— full 标志恒在: 零回传 full=false, 增量轮 full=false + delta/removed, 窗外/未来 rid 与缺省视图 full=true + 完整行数组; 历史「无 full 键」形状守阵删除
- test_reduce_delta_full_branch_matrix: 归约判定全分支(S3/D17) —— rid==ver 零回传只回 rid/updated/full=false; rid 缺省/0/-1、rid>ver、窗外(maxlen 截断挤掉客户端所在代) -> full=true(不含 delta/removed); 启用矩阵: 缺省/未知值恒全量, view=show 走正常归约
- test_reduce_delta_upsert_removed_normal: 正常归约(S4a/S4b/S7a) —— torrent 视图 delta.torrents 回 {hash: 变化字段} 稀疏补丁、delta.singles/removed.singles 回未归组 hash 引用; group 视图 delta.groups 回组补丁(短号键)/delta.singles 只收未归组 hash 引用数组/removed.groups 回组短号; 值从当前已发布行现取(R1)
- test_reduce_delta_cross_gen_removed_yields_to_upsert: D20 跨代净效应 —— 先删后加: removed 让位于 upsert, 回 delta 不回 removed; 先加后删: 抵消后该键不在当前视图 -> 按 removed 发出, 不退化 full; 两向都带 torrent 视图的 removed.singles 净效应(S7a)
- test_reduce_payload_json_native_and_key_exclusivity: JSON 原生守阵(S3 DoD + S9b 扩 show) —— 三个已启用视图的增量载荷全字段递归断言 JSON 原生类型 + json.dumps 无错(端点 JSONResponse 直出同款); 增量响应不含全量四数组键、全量响应不含 delta/removed 键(逐一断言)
- test_s8_rename_migration_stages_candidates: S8 改名迁移 —— hash 剧键变化(name 改写经真增量轮) -> 暂存产出旧键 removed + 新键 upsert 候选且映射更新为新键; S9b 落代段暂存两侧并入 show 桶重建候选后清空, 旧键重算无成员转 removed/新键 upsert; 变体: 改名进未识别区 -> 折叠面变化标记随字段级代带上
- test_s8_removed_hash_cleans_mapping: S8 删除清理 —— 种子删除 -> 映射条目清除; 候选只由键变化产出(删除不记候选, S8 口径单点)
- test_s9b_reduce_show_view_normal: S9b show 视图归约(S4b 改写) —— delta.shows 回 {剧键: 变化字段} 稀疏补丁/removed.shows 回剧键; show 视图连带 groups/singles(hash 引用数组)/torrents 桶(索引源 = singles ∪ torrents); 纯 show 键代照常归约不退化 full
### T2a 覆盖率第三轮: 登记口与归约防御弧
- test_error_reason_ungrouped_hash_skips_group_bucket: 错误原因登记的非组员 hash 只进 torrent 桶(组键判空跳过); 原因无展示净变化 -> S4c 零发布(版本/时间线/数组均不动, 脏复位且暂存清空)
- test_reduce_delta_show_upsert_missing_row_yields_full: 跨代 show 残留(D20 净效应为 upsert 但当前视图无行) -> 按 removed.shows 发出, 不退化 full
- test_reduce_delta_ungrouped_upsert_missing_from_singles_yields_full: 组员变更代里成员映射与 singles 视图失配(竞态残留) -> 净效应按 removed.singles/torrents 发出, 不退化 full
### S4c 无净变化不发布(plan 26-12-05-0050 §04 / D9)
- test_s4c_non_display_beat_zero_publish: 仅非展示字段(completed)变化轮零发布 —— 不升版本/不推 ver/不落时间线/旧四视图数组原样, pending_ver 门控不被改写, 脏标记与累积键复位; 下一真变化首拍即落代并推 ver
- test_s4c_repeated_noop_rounds_not_dirty_dead: 零→真→零→真交替 —— 第二次零发布时 version/timeline/四数组引用/pending_ver 均保持真变化代原样且脏复位, 末轮真变化仍只推一代(早退伪造成首代限定即红)
- test_s4c_full_reason_commits_all_four_view_arrays: 全量理由(HR 波次)与 torrent/group/singles/show 行变化同拍 —— 快照四旧引用, 发布后逐一断言 group/singles/flat/shows 全换新引用且载荷/快照含新值, 归约补丁取自新已发布行(漏提交任一数组即红)
### Phase C 覆盖率补测(issue 26-12-06-0925, runtime_views 防御弧)
- test_summary_has_net_change_unrecognized_flag_only: 未识别折叠面单独变化即判有净变化(空差分桶 + unrecognized_changed=True)
- test_publish_locked_cross_key_change_registers_cross_group_reason: 手置跨组键基线后键集变化 -> 登记 cross_group 全量重建理由
- test_s4c_no_net_change_early_return_advances_hr_baseline_only_when_stable: 零发布早退的 HR 基线分支 —— revision 稳定照常前移; 早退判定点 revision 已动则保留旧基线留给下一拍补重建
- test_reduce_delta_patch_rows_missing_row_emits_removed: 归约补丁行在当前索引已消失(竞态) -> 按 removed 发出, 不退化 full
- test_reduce_delta_singles_hash_missing_from_index_emits_removed: singles 桶 hash 不在当前 singles 索引 -> 转 removed.singles
- test_reduce_delta_key_field_in_upsert_names_is_not_patched: 不变量破: 字段名集混入键字段 -> 键字段只写一次, 不入补丁值循环
- test_reduce_delta_view_key_set_drives_bucket_emission: 手置 VIEW_ARRAYS 键集只含 shows -> 归约严格按视图键集裁剪, 不回 torrents/singles 桶

### S4a 删除守阵清单(D17/D19/D20/D22; 与新增替代用例一一对应)
- 已删除 test_ensure_state_no_negotiation_byte_compatible —— 旧断言: 响应键集恰 rid/updated(+VIEW_ARRAYS 裁剪数组)、
  无 full/delta/removed 键、无 delta=1 协商参数; 删除理由: D17 单形状 full 恒在, 历史「无协商字节兼容」
  形状退役。替代: test_full_flag_always_present(零回传 full=false / 全量 full=true 且不含 delta/removed) +
  test_reduce_payload_json_native_and_key_exclusivity(增量/全量键互斥)。
- test_full_downgrade_sources_matrix 旧 full 断言 —— 旧断言: config_reload/hr_revision/shows_pending/
  cross_group 各自 `entry["full"] is True`、理由与累积器一并清空; 删除理由: D19 full 降级阶梯退役, 四源
  只触全量重建逐字段做差。替代: 同名用例 `entry["full"] is False` + `_pending_full_reasons == set()`。
- test_group_key_migration_old_removed_new_upsert 旧 full 断言 —— 旧断言: `entry["full"] is True`
  (组键迁移必须走 full)、upsert/removed 为键集合; 删除理由: D19 重键改走全量重建做差。替代: 同名用例
  `entry["full"] is False` + 旧键 removed / 新键字段补丁。
- test_group_removed_key_unresolvable_full 旧 full 断言 —— 旧断言: removed hash 查不到组键 `entry["full"] is True`
  且键集清空; 删除理由: 同上, 不可解析键只登记重建信号。替代: 同名用例 `entry["full"] is False` + 空补丁。
- test_reduce_delta_full_branch_matrix 旧协商断言 —— 旧断言: 窗内 full 源/缺省 rid 时「协商客户端标 full=true」;
  删除理由: D17 协商参数退役。替代: 同名用例全量分支 `state["full"] is True` 且不含 delta/removed。
- test_reduce_delta_upsert_removed_normal / test_s9b_reduce_show_view_normal 旧整行断言 —— 旧断言:
  `delta.torrents` 回平铺整行、`delta.shows` 回剧行整行、R1 引用恒等(`is gv[enc]`); 删除理由: S4a 稀疏
  补丁, 值现取已发布行(R1)但对象是新 dict。替代: 两同名用例按字段名集逐项断言 + `==` 值比较。
- test_s8_rename_migration_stages_candidates 旧 full 断言 —— 旧断言: 折叠面变化 `entry["full"] is True`;
  删除理由: D22 未识别列表整份随增量带上。替代: 同名用例 `entry["full"] is False` +
  `entry["unrecognized_changed"] is True` + `delta["unrecognized"]`。
- test_reduce_delta_cross_gen_removed_yields_to_upsert / test_reduce_delta_show_upsert_missing_row_yields_full /
  test_reduce_delta_ungrouped_upsert_missing_from_singles_yields_full 旧防御性 full 断言 —— 旧断言:
  缺行/竞态残留时「防御性转全量」; 删除理由: D20 按代回放净效应已可表达 removed。替代: 三同名用例改为
  `full=False` + removed 桶断言。
"""

import inspect

import json

import time

from collections import deque

from types import SimpleNamespace

from unittest import mock

from auto_qb.core import tvshows

from auto_qb.core.qbapi import QbApi

from auto_qb.infra.utils import group_key_fingerprint

from auto_qb.webui import WebUIRuntime

from auto_qb.webui.runtime_common import _DELTA_TIMELINE_MAX

from auto_qb.webui.runtime_views import _new_delta_summary, _summary_has_net_change

from auto_qb.webui.views import WebviewMixin

from helpers import FakeTorrent, FakeTracker

from webui_helpers import make_store

from webui_delta_support import (
    _S8_NAME,
    _ViewHost,
    _beat,
    _delta_runtime,
    _publish,
    _s8_baseline,
)


def test_timeline_appends_per_publish_and_truncates():
    """每次发布恰追加一条目 + maxlen=窗口常量截断(plan S2 验收 DoD 第 1 条, S6/D21 放宽到 300)"""
    store = make_store("H1")
    rt = _delta_runtime(store)
    base = rt.group_view_ver
    assert _DELTA_TIMELINE_MAX == 300  # D21 窗口上限守阵(不再 40)
    assert rt._delta_timeline.maxlen == _DELTA_TIMELINE_MAX
    assert len(rt._delta_timeline) == 0  # 尚未发布: 时间线为空
    total = _DELTA_TIMELINE_MAX + 5
    for i in range(1, total + 1):  # 窗口 +5 次发布(无 store 增量 -> 空键集条目)
        rt.mark_dirty()
        entry = _publish(rt)
        assert len(rt._delta_timeline) == min(i, _DELTA_TIMELINE_MAX)
        assert entry["ver"] == rt.group_view_ver == base + i  # 本仓 ver 单调(qB 为循环, 不回绕)
        assert entry["full"] is False
    # 条目形状(plan S2 数据结构)
    entry = rt._delta_timeline[-1]
    assert set(entry.keys()) == {"ver", "full", "upsert", "removed", "unrecognized_changed"}
    assert set(entry["upsert"]) == {"torrent", "group", "show", "singles"}
    assert set(entry["removed"]) == {"torrent", "group", "show", "singles"}
    assert all(v == {} for v in entry["upsert"].values())
    assert all(v == set() for v in entry["removed"].values())
    # 环满截断: 最旧 5 条(base+1..base+5)已被挤掉
    vers = [e["ver"] for e in rt._delta_timeline]
    assert vers[0] == base + 6 and vers[-1] == base + total


def test_same_tick_upsert_removed_cancel():
    """同拍同视图 upsert/removed 交叉抵消(R5): 落代前分视图两清, 不给客户端又删又发同一行

    removed hash 须带组键(否则按 R11 直接本代 full, 走不到抵消段) —— 用例 5 专测该分支。
    """
    store = make_store("H1")
    store.member_to_key["H3"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H3"]
    store.member_to_key["H4"] = ("R:\\E", )
    store.groups[("R:\\E", )] = ["H4"]
    rt = _delta_runtime(store)
    store.by_hash["H2"] = FakeTorrent(hash="H2", name="Show.H2.S01E01.720p.x264-GRP", state="stalledUP")
    store.last_added = ["H2", "H3"]
    store.last_removed = ["H3", "H4"]  # H3 同拍增删 -> 净零; H4 组仍 -> 组行 upsert
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["full"] is False
    assert set(entry["upsert"]["torrent"]) == {"H2"}
    assert entry["removed"]["torrent"] == {"H4"}
    assert entry["upsert"]["group"] == {}  # 桩态组条目无成员行, 重建后无组行净变化
    assert entry["removed"]["group"] == set()
    # H2 真入库后可解析剧名 -> show 补丁; H3/H4 无行不产剧补丁
    assert set(entry["upsert"]["show"]) == {"show h2"} and entry["removed"]["show"] == set()


def test_gate_skipped_round_keys_survive_to_next_gen():
    """门控跳拍键集累积进下一代不丢(R4): 「上一版没被取走不重建」语义原样保留"""
    store = make_store("H1")
    store.member_to_key["H2"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H2"]
    rt = _delta_runtime(store)
    rt.pending_ver = 999  # 模拟上一版未被任何 /api/state 取走
    store.by_hash["H2"] = FakeTorrent(hash="H2", name="Show.H2.S01E01.720p.x264-GRP", state="stalledUP")
    store.by_hash["H1"].dlspeed += 11
    store.last_added = ["H2"]
    store.delta_fields = {"H1": frozenset({"dlspeed", "upspeed"})}
    rt.mark_dirty()
    rt.flush_views()  # 门控拦截: 不落代
    assert len(rt._delta_timeline) == 0
    assert rt.group_view_dirty is True
    # 排空照常: 键集已并入累积器(hash 直用 torrent 桶, member_to_key 映射 group 桶)
    assert rt._delta_pending["upsert"]["torrent"] == {"H1", "H2"}
    assert rt._delta_pending["upsert"]["group"] == {("R:\\D", )}
    # 下一拍客户端取走 -> 落代, 累积键集并入本代条目不丢
    entry = _publish(rt)
    assert len(rt._delta_timeline) == 1
    assert entry["ver"] == rt.group_view_ver
    assert set(entry["upsert"]["torrent"]) == {"H1", "H2"}
    assert set(entry["upsert"]["group"]) == {("R:\\D", )}


def test_group_key_migration_old_removed_new_upsert():
    """P7 回归(D19): 组键迁移(旧键解散/新键接替)走全量重建逐字段做差, 视图无孤儿行

    save_path 变化(迁移动线)或武装重归组(scope 覆盖整 save_path)会让组键**更换**:
    _leave_group/_assign_to_group 把旧键与新键登记进 store.group_key_migrations。
    S4a 起排空段只把迁移登记为重建信号(不再产生 full 代): 全量重跑与旧视图做差,
    旧键进 removed、新键进字段补丁, 落代 full 恒 False。本用例只给迁移待办、
    零 delta_fields(纯重键轮)。
    """
    store = make_store("H1", "H2")
    K1 = ("R:/Download/Testing", ("Show/e00.mkv", ))
    K2 = ("H:/Download/Testing-relocated", ("Show/e00.mkv", ))
    store.groups[K1] = ["H1", "H2"]
    store.group_sizes[K1] = {"H1": {"Show/e00.mkv": 100}, "H2": {"Show/e00.mkv": 100}}
    store.member_to_key["H1"] = K1
    store.member_to_key["H2"] = K1
    rt = _delta_runtime(store)
    entry = _publish(rt)  # 基线代: 全量路径建出 K1 行
    assert any(r["key"] == group_key_fingerprint(K1) for r in rt.group_view), rt.group_view
    # 重键: K1 解散, 双成员落 K2; 归组路径登记双向待办(零 delta_fields)
    store.groups.pop(K1)
    store.group_sizes.pop(K1)
    store.groups[K2] = ["H1", "H2"]
    store.group_sizes[K2] = {"H1": {"Show/e00.mkv": 100}, "H2": {"Show/e00.mkv": 100}}
    store.member_to_key["H1"] = K2
    store.member_to_key["H2"] = K2
    store.group_key_migrations.update({K1, K2})
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["full"] is False, "D19: 组键迁移不再降 full, 旧键 removed + 新键补丁"
    assert K1 in entry["removed"]["group"]  # 时间线内部键为内存元组, 载荷时才换短号
    assert set(entry["upsert"]["group"]) == {K2}
    assert store.group_key_migrations == set(), "迁移待办取出即清(单消费点)"
    keys = {r["key"] for r in rt.group_view}
    assert group_key_fingerprint(K1) not in keys, "旧键行必须消失(无孤儿行)"
    assert group_key_fingerprint(K2) in keys, "新键行必须建出"
    # 下一拍照常字段级增量(重建理由随落代清空)
    store.by_hash["H1"].dlspeed += 29
    store.delta_fields = {"H1": frozenset({"dlspeed"})}
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["full"] is False and set(entry["upsert"]["group"]) == {K2}, entry


def test_full_downgrade_sources_matrix():
    """原降级源矩阵(D19): 只触全量重建, 落代 full 恒 False, 理由随代清空"""
    # a) 配置热重载(module.py apply -> mark_dirty(full=True, reason="config_reload"))
    rt = _delta_runtime(make_store("H1"))
    rt._delta_pending["upsert"]["torrent"].add("HX")  # 预置累积键: 随代清空
    rt.mark_dirty(full=True, reason="config_reload")
    entry = _publish(rt)
    assert entry["full"] is False and entry["ver"] == rt.group_view_ver
    assert rt._delta_pending["upsert"]["torrent"] == set()
    assert rt._pending_full_reasons == set()  # 理由随落代清空

    # b) HR revision(flush_views 判定点): 基线不等触重建, 基线前移下一拍不再重建
    store = make_store("H1")
    rt = _delta_runtime(store)
    rt._host.hr = SimpleNamespace(revision=7)
    rt.mark_dirty()
    assert _publish(rt)["full"] is False
    rt.mark_dirty()
    assert _publish(rt)["full"] is False

    # c) shows_pending 归位(True->False 转换拍; 非转换拍不登记)
    rt = _delta_runtime(make_store("H1"))
    rt.shows_pending = True
    rt.mark_shows_pending(False)  # 模拟 views._trigger_shows_rebuild_if_pending 归位
    rt.mark_dirty()
    assert _publish(rt)["full"] is False
    rt.mark_shows_pending(False)  # 已归位: False->False 无转换
    rt.mark_dirty()
    assert _publish(rt)["full"] is False

    # d) 跨组交叉标记增删(走真 _build_group_view 的构建期回传): 首代立基线, 增删即重建
    store = make_store("H1")
    rt = _delta_runtime(store)
    store.cross_group_conflict_warned = {(("R:\\A", ), ("R:\\B", ))}
    rt.mark_dirty()
    assert _publish(rt)["full"] is False  # 首代只立基线(时间线此前为空, 客户端本就窗外)
    store.cross_group_conflict_warned = {(("R:\\A", ), ("R:\\B", )), (("R:\\C", ), ("R:\\D", ))}
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["full"] is False  # D19: 键集增也不降 full, 由做差记补丁
    assert entry["upsert"]["torrent"] == {} and entry["removed"]["torrent"] == set()

    # e) 进程重启: ver 以进程启动时间播种(runtime 构造), 时间线/累积器归零 —— 旧客户端
    #    的 rid 小于新 ver 即窗外、大于新 ver 即 rid>ver, 两者都退化全量(R10), 无需显式标记
    store = make_store("H1")
    rt = _delta_runtime(store)
    for _ in range(3):
        rt.mark_dirty()
        _publish(rt)
    floor = int(time.time())
    rt2 = WebUIRuntime(rt._host)  # 全新运行时 = 进程重启的进程内观察面
    assert len(rt2._delta_timeline) == 0
    assert rt2._delta_pending["upsert"]["torrent"] == set()
    assert rt2.group_view_ver >= floor  # 时间播种不回落到旧客户端已持有的值之前


def test_full_reason_registration_points_present():
    """D19 登记点守阵: 11 个 full 降级理由仍由各自的生产登记函数写入 _pending_full_reasons

    每个理由给出源码级定位(modname.qualname)。任一登记点被删/改名/理由串改写 -> inspect
    断言转红 —— 杜绝只在合成入口换 reason 字符串却没走真实登记点的假覆盖。
    test_all_rebuild_reasons_stay_field_level 只验字段级行为, 本用例专验登记点仍在。
    """
    import importlib

    sites = {
        "config_reload": (("auto_qb.webui.module", "WebUIModule.apply"), ),
        "group_key_migration": (("auto_qb.webui.runtime_views", "ViewsMixin._drain_delta_locked"), ),
        "row_key_unresolvable": (("auto_qb.webui.runtime_views", "ViewsMixin._drain_delta_locked"), ),
        "unkeyed_command_source": (("auto_qb.webui.runtime_views", "ViewsMixin.flush_views"), ),
        "hr_revision":
            (
                ("auto_qb.webui.runtime_views", "ViewsMixin.flush_views"),
                ("auto_qb.webui.runtime_views", "ViewsMixin._publish_locked")
            ),
        "provisional_completion": (("auto_qb.webui.runtime_views", "ViewsMixin.flush_views"), ),
        "cross_group": (("auto_qb.webui.runtime_views", "ViewsMixin._publish_locked"), ),
        "show_unrecognized": (("auto_qb.webui.runtime_views", "ViewsMixin._publish_locked"), ),
        "shows_pending": (("auto_qb.webui.runtime_views", "ViewsMixin.mark_shows_pending"), ),
        "relocate_jobs": (("auto_qb.core.modules.relocate_mod", "RelocateModule._publish_snapshot"), ),
        "relocate_foreign": (("auto_qb.core.modules.relocate_foreign", "ForeignMixin._foreign_publish_view"), ),
    }
    for reason, points in sites.items():
        for modname, qualname in points:
            obj = importlib.import_module(modname)
            for part in qualname.split("."):
                obj = getattr(obj, part)
            src = inspect.getsource(obj)
            literal = '"{}"'.format(reason)
            assert literal in src, f"{reason}: {modname}.{qualname} 登记点已删/改名"
            assert ("reason=" + literal) in src or (".add(" + literal +
                                                    ")") in src, (f"{reason}: {modname}.{qualname} 含字面量但已不在登记调用中")


def test_full_reason_real_paths_enter_pending_set():
    """D19 行为守阵: 不经 mark_dirty 合成入口的真实登记路径确实把 reason 写进集合

    门控(pending_ver=999)或直接在 view_lock 内调排空段, 让理由停在可观察态;
    _publish_locked 内的 cross_group/show_unrecognized 不可外部观察, 由静态守阵覆盖。
    """
    # a) _drain_delta_locked: 组键迁移待办消费
    store = make_store("H1")
    rt = _delta_runtime(store)
    _publish(rt)
    store.group_key_migrations = {("R:\\D", )}
    with rt.view_lock:
        rt._drain_delta_locked(store)
    assert "group_key_migration" in rt._pending_full_reasons
    assert store.group_key_migrations == set()

    # b) _drain_delta_locked: removed hash 查不到组键
    store = make_store("H1")
    store.client.torrents["HG"] = FakeTorrent(hash="HG", name="Show.HG.S01E01.720p.x264-GRP", state="stalledUP")
    rt = _delta_runtime(store)
    _publish(rt)
    store.last_removed = ["HG"]  # 新列表对象: 排空幂等身份门放行
    with rt.view_lock:
        rt._drain_delta_locked(store)
    assert "row_key_unresolvable" in rt._pending_full_reasons

    # c) mark_shows_pending: True->False 归位转换拍
    rt = _delta_runtime(make_store("H1"))
    rt.mark_shows_pending(True)
    rt.mark_shows_pending(False)
    assert "shows_pending" in rt._pending_full_reasons

    # d) flush_views: HR revision 波次
    store = make_store("H1")
    rt = _delta_runtime(store)
    rt._host.hr = SimpleNamespace(revision=7)
    rt.mark_dirty()
    rt.pending_ver = 999  # 门控挡住落代, 理由停在可观察态
    rt.flush_views()
    assert "hr_revision" in rt._pending_full_reasons


def test_all_rebuild_reasons_stay_field_level():
    """D19 字段级行为: 11 个 full 降级源逐一注入 —— 全部只触全量重建做差, 落代 full 恒 False

    每轮先制造真实 dlspeed 变化(保证有字段可差), 再注入一个理由; 时间线仍记字段名集,
    ensure_state 归约仍回稀疏补丁。11 个理由的真实生产登记点由
    test_full_reason_registration_points_present(静态)与 test_full_reason_real_paths_enter_pending_set
    (行为)守住, 本用例只检验「任一理由都不会退化为 full 代」这一共同后置条件。
    """
    reasons = (
        "config_reload",  # module.py apply
        "group_key_migration",  # _drain_delta_locked
        "row_key_unresolvable",  # _drain_delta_locked
        "unkeyed_command_source",  # flush_views 纯命令源
        "hr_revision",  # flush_views / _publish_locked
        "provisional_completion",  # flush_views 临时态结算
        "cross_group",  # _publish_locked 构建期键集增删
        "show_unrecognized",  # _publish_locked 折叠面变化
        "shows_pending",  # mark_shows_pending 归位
        "relocate_jobs",  # relocate_mod 搬迁
        "relocate_foreign",  # relocate_foreign 异站搬迁
    )
    for reason in reasons:
        store = make_store("H1")
        rt = _delta_runtime(store)
        _publish(rt)  # 基线代: 有当前视图可比较
        rid = rt.group_view_ver
        _beat(store, "H1", dlspeed=321)
        rt.mark_dirty(full=True, reason=reason)
        entry = _publish(rt)
        assert entry["full"] is False, reason
        assert set(entry) == {"ver", "full", "upsert", "removed", "unrecognized_changed"}, reason
        assert set(entry["upsert"]["torrent"]) == {"H1"}, reason
        assert entry["upsert"]["torrent"]["H1"] == {"dlspeed"}, reason
        assert rt._pending_full_reasons == set(), reason  # 理由随落代消费
        state = rt.ensure_state(rid, "torrent")
        assert state["full"] is False, reason
        assert set(state["delta"]) == {"torrents", "singles"}, reason  # S7a: 种子页连带 singles hash 引用
        assert [p.get("dlspeed") for p in state["delta"]["torrents"]] == [321], reason


def test_group_removed_key_unresolvable_full():
    """组行 removed 键推导(D19): 查得到/查不到都只触重建, 落代 full 恒 False"""
    store = make_store("H1")
    store.member_to_key["HG"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["HG"]
    rt = _delta_runtime(store)
    rt.mark_dirty()
    _publish(rt)  # 基线代: 钉住 H1 已发布形态, 后续只看真正变化
    # 对照: removed hash 组键查得到且组仍在 -> 组行内容变了(upsert)
    store.last_removed = ["HG"]
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["full"] is False
    assert entry["removed"]["torrent"] == {"HG"}
    # 组条目只有已灭成员 -> 全量重建不产空组行, 无孤儿补丁
    assert entry["upsert"]["group"] == {} and entry["removed"]["group"] == set()
    # 组键查得到但组已解散 -> 同样不产组行(无旧行可删)
    store.member_to_key["HX"] = ("R:\\E", )  # groups 无 ("R:\\E",) = 已解散
    store.last_removed = ["HX"]
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["full"] is False
    assert entry["removed"]["group"] == {("R:\\E", )}  # 内部键仍为元组
    # 本体: removed hash 查不到组键 -> 只登记重建信号, 不再降 full(D19)
    rt._delta_pending["upsert"]["torrent"].add("HY")
    store.last_removed = ["H404"]
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["full"] is False
    assert entry["removed"]["torrent"] == set() and entry["upsert"]["torrent"] == {}
    assert rt._pending_full_reasons == set()  # 理由随落代清空
    assert rt._delta_pending["upsert"]["torrent"] == set()


def test_error_reason_refresh_row_level_upsert():
    """错误原因预取按行级归约(S2 补丁, 源标签 "tracker_error_refresh"): 改写的行(hash)在
    改写点可得 -> 不走 full 降级, delta 客户端本代即拿到 error_reason 新值

    走真 refresh_tracker_health(错误态种子 + FakeClient.trackers_map 报错条目);
    任务线真实时序 = 预取 -> flush_views(排空) -> 发布(落代)。
    """
    store = make_store("H1", state="error")
    store.member_to_key["H1"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H1"]
    rt = _delta_runtime(store)
    host = rt._host
    host.client = store.client
    host.client.trackers_map["H1"] = [
        {
            "url": "https://tracker.example.net/announce.php",
            "status": 4,
            "msg": "torrent not registered"
        },
    ]
    rt.mark_dirty()
    _publish(rt)  # 基线代: 先发布一版, 之后仅错误原因变化
    # 仅错误原因刷新的一拍: store 零增量(无 added/removed/delta_fields)
    host.refresh_tracker_health()
    assert store.by_hash["H1"].tracker_error_msg == "torrent not registered"
    assert not store.last_added and not store.last_removed and not store.delta_fields
    assert rt._pending_error_hashes == {"H1"}  # 行键已在改写点登记, 等落代消费
    # 门控跳拍: 暂存键集不丢(R4, fold 是唯一消费点)
    rt.pending_ver = 999
    rt.flush_views()
    assert rt._pending_error_hashes == {"H1"}
    # 门控放行 -> 落代: 受影响行进 torrent 桶, 组行 members 的 error_reason 随成员变化 -> 组键一并 upsert
    entry = _publish(rt)
    assert entry["full"] is False
    assert set(entry["upsert"]["torrent"]) == {"H1"}
    assert "error_reason" in entry["upsert"]["torrent"]["H1"]
    # P-02 二期后组行 members 只是 hash 引用, 成员错误字段不进组行 -> 组行无净变化无补丁
    assert entry["upsert"]["group"] == {}
    assert rt._pending_error_hashes == set()  # 暂存随落代清空
    # 无变化轮不登记(TTL 内不重取): 下一条目键集为空
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["full"] is False
    assert entry["upsert"]["torrent"] == {} and entry["upsert"]["group"] == {}


def test_site_alert_refresh_row_level_upsert():
    """站点健康(site_alert)变化按行级归约: 与 error_reason 共用同一登记口, 本代即到 delta 客户端

    计划 26-10-19-2007 S2 验收 3/4: 字段变化进 torrent 桶、组成员变化进 group 桶、不降级 full。
    """
    store = make_store("H1")
    store.member_to_key["H1"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H1"]
    rt = _delta_runtime(store)
    host = rt._host
    host.client = store.client
    rec = store.by_hash["H1"]
    rec.tracker = "https://tracker.hhanclub.net/announce.php"
    rec.tracker_conf = FakeTracker("HHan")
    host.client.trackers_map["H1"] = [{"url": "https://tracker.hhanclub.net/announce.php", "status": 4, "msg": "连接被拒"}]
    rt.mark_dirty()
    _publish(rt)  # 基线代(此时 site_alert 为空)

    # 首次观测: 只置疑似, 图标不亮 -> 无行级变化, 不登记
    host.refresh_tracker_health()
    assert rec.tracker_suspect_since > 0 and rec.tracker_health_msg == ""
    assert rt._pending_error_hashes == set(), "疑似态不改展示值, 不登记"

    # 满窗复查仍报错 -> 亮: 行级登记 + 本代不 full
    rec.tracker_health_ts = time.time() - 31
    rec.tracker_suspect_since = time.time() - 31
    host.refresh_tracker_health()
    assert rec.tracker_health_msg == "连接被拒"
    assert rt._pending_error_hashes == {"H1"}
    entry = _publish(rt)
    assert entry["full"] is False
    assert set(entry["upsert"]["torrent"]) == {"H1"}
    assert entry["upsert"]["group"] == {}, "hash 引用式组行不随成员 site_alert 变化"
    row = next(r for r in rt.flat_view if r["hash"] == "H1")
    assert row["site_alert"] == "tracker_error" and row["site_alert_msg"] == "连接被拒"


def _baseline_rid(store_hashes=("H1", )) -> tuple:
    """装库 + 基线代发布, 回 (store, runtime, 客户端所持 rid)"""
    store = make_store(*store_hashes)
    rt = _delta_runtime(store)
    rt.mark_dirty()
    _publish(rt)  # 基线代(空键集条目): 客户端在此版本上持全量
    return store, rt, rt.group_view_ver


def _advance_gen(store, rt) -> dict:
    """驱动一个带键集的增量代(H1 速度字段真变化 + delta_fields), 回本代条目"""
    rec = store.by_hash["H1"]
    rec.dlspeed = getattr(rec, "dlspeed", 0) + 7
    store.delta_fields = {"H1": frozenset({"dlspeed"})}
    rt.mark_dirty()
    return _publish(rt)


def test_full_flag_always_present():
    """D17 验收: full 标志恒在 —— 零回传/增量 false, 首拍/无视图上下文 true"""
    store, rt, rid = _baseline_rid(("H1", "H2"))
    _advance_gen(store, rt)  # 窗口完美匹配 -> 字段级增量
    state = rt.ensure_state(rid, "torrent")
    assert set(state.keys()) == {"rid", "updated", "full", "delta", "removed"}
    assert state["full"] is False and state["updated"] is True and state["rid"] == rt.group_view_ver
    assert {r["hash"] for r in state["delta"]["torrents"]} == {"H1"}
    # view=group: groups + singles + torrents 连带裁剪(P-02 二期: memberByHash 索引须 torrents)
    state = rt.ensure_state(rid, "group")
    assert set(state.keys()) == {"rid", "updated", "full", "delta", "removed"}
    assert state["full"] is False
    # view 缺省: 无视图上下文 -> 全量四数组, full 仍恒在
    state = rt.ensure_state(rid)
    assert set(state.keys()) == {"rid", "updated", "full", "groups", "singles", "shows", "torrents"}
    assert state["full"] is True and state["torrents"] == rt.flat_view
    # rid==ver 零回传也带 full=false
    assert rt.ensure_state(rt.group_view_ver, "torrent") == {"rid": rt.group_view_ver, "updated": False, "full": False}


def test_reduce_delta_full_branch_matrix():
    """归约判定全分支(S3, R3/R10): 该 full 的分支一个不少, 零回传语义保留"""
    # a) rid==ver 零回传: 带不带 delta 都只回 rid/updated(plan S3 保留 :828 语义)
    store, rt, rid = _baseline_rid()
    assert rt.ensure_state(rid, "torrent") == {"rid": rid, "updated": False, "full": False}
    assert rt.ensure_state(rid, "torrent") == {"rid": rid, "updated": False, "full": False}

    # b) rid 缺省/0/-1 -> 全量(协商客户端标 full=true, 不含 delta/removed)
    store, rt, _ = _baseline_rid()
    _advance_gen(store, rt)
    for bad in (None, 0, -1):
        state = rt.ensure_state(bad, "torrent")
        assert state["full"] is True and "torrents" in state
        assert "delta" not in state and "removed" not in state

    # c) rid > ver(时钟倒挂) -> 全量
    state = rt.ensure_state(rt.group_view_ver + 1, "torrent")
    assert state["full"] is True and "torrents" in state

    # d) rid 窗外: 时间线 maxlen=窗口常量(300)把客户端所在代挤出 -> 全量(R10 窗口滑出)
    store, rt, first = _baseline_rid()
    for _ in range(_DELTA_TIMELINE_MAX):  # 再落满窗口: 首代(客户端所持)被 maxlen 挤出
        rt.mark_dirty()
        _publish(rt)
    assert rt._delta_timeline[0]["ver"] > first  # 前置: 客户端 rid 确已窗外
    state = rt.ensure_state(first, "torrent")
    assert state["full"] is True and "torrents" in state

    # e) 窗内原 full 降级源(D19): 不再阻断归约, 后续字段变化照常可归约
    store, rt, rid = _baseline_rid()
    rt.mark_dirty(full=True, reason="config_reload")
    assert _publish(rt)["full"] is False
    _advance_gen(store, rt)
    state = rt.ensure_state(rid, "torrent")
    assert state["full"] is False and "delta" in state

    # f) 启用矩阵(S9b 翻开): view=show 已启用走正常归约(delta.shows + 连带 groups/singles);
    #    缺省(四数组)/未知值仍恒全量(无视图上下文可裁剪, 保守默认)
    store, rt, rid = _baseline_rid()
    _advance_gen(store, rt)
    state = rt.ensure_state(rid, "show")
    assert state["full"] is False and "delta" in state
    assert set(state["delta"]["singles"]) == {"H1"}  # S4b: 连带成员索引桶只回 hash
    for view in (None, "nope"):
        state = rt.ensure_state(rid, view)
        assert state["full"] is True
        assert "delta" not in state and "removed" not in state


def test_reduce_delta_upsert_removed_normal():
    """正常归约(S4a): 稀疏补丁只带变化字段, 值现取自当前已发布行(R1), removed 回标识符列表"""
    # torrent 视图: delta.torrents 回 {hash, 变化字段}, 无删除时 removed 为空列表
    store, rt, rid = _baseline_rid(("H1", "H2"))
    _advance_gen(store, rt)  # H1 速度变化 -> torrent 桶 upsert {H1: {dlspeed}}
    state = rt.ensure_state(rid, "torrent")
    assert state["full"] is False and state["rid"] == rt.group_view_ver
    assert state["delta"] == {
        "torrents": [{
            "hash": "H1",
            "dlspeed": rt.flat_view[0]["dlspeed"]
        }],
        "singles": ["H1"],  # S7a: 未归组变化随种子页增量下发 hash 引用
    }
    assert state["removed"] == {"torrents": [], "singles": []}

    # group 视图: 组行 upsert 回整行(键 = group_key_fingerprint), singles 桶只收未归组 hash
    store = make_store("H1", "H2")
    store.member_to_key["H1"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H1"]  # H1 归组, H2 未归组
    rt = _delta_runtime(store)
    rt.mark_dirty()
    rid = _publish(rt)["ver"]
    store.by_hash["H1"].dlspeed += 19
    store.by_hash["H2"].upspeed += 23
    store.delta_fields = {"H1": frozenset({"dlspeed"}), "H2": frozenset({"upspeed"})}
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["full"] is False
    state = rt.ensure_state(rid, "group")
    assert state["full"] is False
    gv = {r["key"]: r for r in rt.group_view}
    enc = group_key_fingerprint(("R:\\D", ))
    assert [r["key"] for r in state["delta"]["groups"]] == [enc]
    assert "dlspeed" in state["delta"]["groups"][0]
    assert state["delta"]["groups"][0]["dlspeed"] == gv[enc]["dlspeed"]  # 值现取已发布行
    assert state["delta"]["singles"] == ["H2"]  # S4b: 归组行不进 singles 桶, 只回 hash
    assert any(r["hash"] == "H2" and "upspeed" in r for r in state["delta"]["torrents"])  # 字段细节由 torrents 桶承载
    assert state["removed"] == {"groups": [], "singles": [], "torrents": []}

    # 组解散代(组内唯一成员被删, 组随之消失): removed.groups 回组短号(group_key_fingerprint 字符串)
    # (与视图行键同标识), removed.singles 回 hash
    store = make_store("H1")
    store.member_to_key["H1"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H1"]
    rt = _delta_runtime(store)
    rt.mark_dirty()
    rid = _publish(rt)["ver"]
    store.groups.pop(("R:\\D", ))  # 解散: 组键查得到但 groups 无 -> 组行 removed(S2 同款分流)
    store.by_hash.pop("H1")  # 成员删除是解散的因: 行从 store 与全部视图消失
    store.last_removed = ["H1"]
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["full"] is False and entry["removed"]["group"] == {("R:\\D", )}
    state = rt.ensure_state(rid, "group")
    assert state["full"] is False
    assert state["delta"] == {"groups": [], "singles": [], "torrents": []}
    assert state["removed"] == {
        "groups": [group_key_fingerprint(("R:\\D", ))],
        "singles": [],  # H1 原已归组, singles 视图从无该行 -> 无需保守多删(D20)
        "torrents": ["H1"],
    }

    # 空键集代(纯 mark_dirty 的命令驱动重建, 视图内容未变): 归约命中但桶全空 ——
    # delta/removed 恒在、可为空(协议定案)
    store, rt, rid = _baseline_rid(("H1", ))
    rt.mark_dirty()
    _publish(rt)
    state = rt.ensure_state(rid, "torrent")
    assert state["full"] is False
    assert state["delta"] == {"torrents": [], "singles": []}
    assert state["removed"] == {"torrents": [], "singles": []}


def test_reduce_delta_cross_gen_removed_yields_to_upsert():
    """D20 按代回放: 先删后增 -> 整行补丁; 先增后删 -> 移除, 不再防御性 full"""
    # 先删后加: removed 让位于后续 upsert -> 回 delta 行, 不回 removed
    store, rt, rid = _baseline_rid(("H1", "H2"))
    store.member_to_key["H2"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H2"]  # H2 归组: 删除代组键可解析, 不触发 R11 full
    store.by_hash.pop("H2")
    store.last_added, store.last_removed = [], ["H2"]  # S1「最近一轮」: 每代显式双写防残值
    rt.mark_dirty()
    e1 = _publish(rt)  # 代+1: removed {H2}
    assert e1["full"] is False
    store.by_hash["H2"] = FakeTorrent(hash="H2", name="Show.H2.S01E01.720p.x264-GRP", state="stalledUP")
    store.last_added, store.last_removed = ["H2"], []
    rt.mark_dirty()
    e2 = _publish(rt)  # 代+2: upsert {H2}
    assert e2["full"] is False
    state = rt.ensure_state(rid, "torrent")
    assert state["full"] is False
    assert [r["hash"] for r in state["delta"]["torrents"]] == ["H2"]
    assert state["removed"] == {"torrents": [], "singles": ["H2"]}  # H2 原本未归组, 归组后 singles 移除

    # 先加后删(反向): 按代回放后移除标记胜出 -> removed, 增量照常可归约(D20)
    store, rt, rid = _baseline_rid(("H1", ))
    store.member_to_key["H2"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H2"]
    store.by_hash["H2"] = FakeTorrent(hash="H2", name="Show.H2.S01E01.720p.x264-GRP", state="stalledUP")
    store.last_added, store.last_removed = ["H2"], []
    rt.mark_dirty()
    e1 = _publish(rt)  # 代+1: upsert {H2}
    assert e1["full"] is False
    store.by_hash.pop("H2")
    store.last_added, store.last_removed = [], ["H2"]
    rt.mark_dirty()
    e2 = _publish(rt)  # 代+2: removed {H2}(组仍在 -> 键可解析)
    assert e2["full"] is False
    state = rt.ensure_state(rid, "torrent")
    assert state["full"] is False and "delta" in state
    assert state["delta"]["torrents"] == []
    assert state["removed"] == {"torrents": ["H2"], "singles": []}  # H2 加入时已归组, 从未进 singles


def _assert_json_native(obj, path="root"):
    """递归断言 JSON 原生类型(str/int/float/bool/None/dict/list) —— 端点 JSONResponse
    直出跳过 jsonable_encoder(state.py fail-fast), 非原生类型会直接 500"""
    if obj is None or isinstance(obj, (str, bool, int, float)):
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert isinstance(k, str), f"{path}: 键非 str: {k!r}"
            _assert_json_native(v, f"{path}.{k}")
        return
    if isinstance(obj, list):
        for i, v in enumerate(obj):
            _assert_json_native(v, f"{path}[{i}]")
        return
    raise AssertionError(f"{path}: 非 JSON 原生类型 {type(obj).__name__}")


def test_reduce_payload_json_native_and_key_exclusivity():
    """JSON 原生守阵 + 键互斥(S3 DoD): 增量载荷全字段可 json.dumps; 增量不含四数组键,
    全量不含 delta/removed 键(逐一断言, R10)"""
    store = make_store("H1", "H2")
    store.member_to_key["H1"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H1"]
    rt = _delta_runtime(store)
    rt.mark_dirty()
    rid = _publish(rt)["ver"]
    # 增量代: 组行 + 未归组行 + 新增行, 载荷覆盖 groups/singles/torrents 三桶
    store.by_hash["H3"] = FakeTorrent(hash="H3", name="Show.H3.S01E01.720p.x264-GRP", state="stalledUP")
    store.by_hash["H1"].dlspeed += 13
    store.by_hash["H2"].upspeed += 17
    store.last_added = ["H3"]
    store.delta_fields = {"H1": frozenset({"dlspeed"}), "H2": frozenset({"upspeed"})}
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["full"] is False
    # S9b: 三个已启用视图(torrent/group/show)的增量载荷全部过守阵
    for view in ("torrent", "group", "show"):
        state = rt.ensure_state(rid, view)
        assert state["full"] is False
        for k in ("groups", "singles", "shows", "torrents"):  # 增量响应不含全量四数组键
            assert k not in state, f"增量响应混入全量数组键 {k}"
        _assert_json_native(state)
        json.dumps(state, ensure_ascii=False)  # 端点 JSONResponse 直出同款序列化, 不得抛
    # 桶内容 sanity: torrent 桶 = H1/H2/H3 全量并集, group 桶 = 组行, singles 桶 = 未归组 H2/H3,
    # show 桶 = 三部剧各行(S9b 解锁面, 每颗种子独立成剧)
    state = rt.ensure_state(rid, "group")
    assert set(state["delta"]["singles"]) == {"H2", "H3"}  # S4b: hash 引用数组
    assert [r["key"] for r in state["delta"]["groups"]] == [group_key_fingerprint(("R:\\D", ))]
    tstate = rt.ensure_state(rid, "torrent")
    assert {r["hash"] for r in tstate["delta"]["torrents"]} == {"H1", "H2", "H3"}
    sstate = rt.ensure_state(rid, "show")
    assert {r["key"]
            for r in sstate["delta"]["shows"]} == {
                tvshows.parse_release(_S8_NAME.format(h)).key
                for h in ("H1", "H2", "H3")
            }
    # 全量分支: full=true 且不含 delta/removed(单形状, D17)
    for view in ("torrent", "group", "show", None):
        full_state = rt.ensure_state(0, view)
        assert full_state["full"] is True
        for k in ("delta", "removed"):
            assert k not in full_state, f"全量响应混入 {k} 键"
        _assert_json_native(full_state)
        json.dumps(full_state, ensure_ascii=False)


def test_s8_rename_migration_stages_candidates():
    """S8 改名迁移: hash 剧键变化(name 改写经真增量轮) -> 暂存产出旧键 removed + 新键 upsert
    候选, 映射随新键更新; S9b 落代段两侧并入 show 桶重建候选后清空 —— 旧键重算无成员转
    removed、新键 upsert(「重聚合按当前库态定行止」)。

    走真增量轮(_beat 改 name -> delta_fields 带 name -> 排空段现算新剧键, 与 _build_shows_view
    同款 parse_release 口径); 暂存只在门控跳拍(不落代)的排空后观察, 落代即被 S9b 消费清空。
    """
    store, rt, keys = _s8_baseline("H1")
    assert rt._pending_show_migrations == {"upsert": set(), "removed": set()}
    # name 改写 -> 剧键变化: 旧剧行 removed + 新剧行 upsert 候选(暂存可读), 映射更新为新键
    new_name = "Renamed.Show.S02E03.1080p.x264-GRP"
    new_key = tvshows.parse_release(new_name).key
    assert new_key != keys["H1"]
    _beat(store, "H1", name=new_name)
    rt.mark_dirty()
    rt.pending_ver = 999  # 门控跳拍: 只排空累积不落代, 暂存停在可观察态
    rt.flush_views()
    assert rt._show_member_keys == {"H1": new_key}
    assert rt._pending_show_migrations == {"upsert": {new_key}, "removed": {keys["H1"]}}
    assert rt._delta_pending["upsert"]["show"] == {new_key}  # 排空段已按新剧键推导
    # 落代: 暂存两侧并入 show 桶重建候选后清空; 旧键重算无成员(H1 已迁走)-> 行消失转
    # removed, 新键 upsert —— 部分路径走通(S9b 「旧剧行 removed + 新剧行 upsert」端到端)
    entry = _publish(rt)
    assert rt._pending_show_migrations == {"upsert": set(), "removed": set()}
    assert entry["full"] is False
    assert set(entry["upsert"]["show"]) == {new_key}
    assert entry["removed"]["show"] == {keys["H1"]}
    assert [r["key"] for r in rt.shows_view["list"]] == [new_key]  # 旧剧行已从视图剔除

    # 变体: 改名进未识别区(解析不出剧键) -> 折叠面变化检测(R11)本代 full, 全量重建
    # 后 H1 落未识别折叠区、旧剧键行消失; 暂存仅旧键一侧(新剧行不存在)且随落代清空
    rt._pending_show_migrations = {"upsert": set(), "removed": set()}  # 子场景隔离
    rid = rt.group_view_ver
    _beat(store, "H1", name="1080p.x264")
    assert tvshows.parse_release("1080p.x264").key == ""  # 前置: 新名解析不出剧键
    rt.mark_dirty()
    rt.pending_ver = 999
    rt.flush_views()
    assert rt._show_member_keys == {}  # 映射条目清除
    assert rt._pending_show_migrations == {"upsert": set(), "removed": {new_key}}
    entry = _publish(rt)
    assert rt._pending_show_migrations == {"upsert": set(), "removed": set()}
    assert entry["full"] is False  # D19: 折叠面变化只触重建, 整份列表随增量带上(D22)
    assert entry["unrecognized_changed"] is True
    out = rt.ensure_state(rid, "show")
    assert out["full"] is False and out["delta"]["unrecognized"] == ["H1"]
    assert rt.shows_view == {"list": [], "unrecognized": ["H1"]}


def test_s8_removed_hash_cleans_mapping():
    """S8 删除清理: 种子删除 -> 映射条目清除; 候选只由键变化产出(删除不记候选, S8 口径)"""
    store, rt, keys = _s8_baseline("H1", "H2")
    store.client.torrents.pop("H2")
    store.apply_sync(QbApi(store.client, store))
    rt.mark_dirty()
    entry = _publish(rt)
    # 未归组删除组键不可归约 -> 只触全量重建(D19), 本代仍字段级增量
    assert entry["full"] is False
    assert rt._show_member_keys == {"H1": keys["H1"]}
    assert rt._pending_show_migrations == {"upsert": set(), "removed": set()}


def test_s9b_reduce_show_view_normal():
    """S9b show 视图归约(S4a 字段级): delta.shows 回 {key, 变化字段} 稀疏补丁,
    removed.shows 回剧键; show 视图连带 groups/singles/torrents 桶; 剧行消失回 removed.shows"""
    # a) 正常归约: 剧行补丁 + 连带 singles 桶, 值现取自当前已发布行(R1)
    store, rt, rid = _baseline_rid(("H1", "H2"))
    _advance_gen(store, rt)  # H1 速度变化 -> torrent {H1} + show {show h1}
    state = rt.ensure_state(rid, "show")
    assert state["full"] is False and state["rid"] == rt.group_view_ver
    key_h1 = tvshows.parse_release("Show.H1.S01E01.720p.x264-GRP").key
    assert [r["key"] for r in state["delta"]["shows"]] == [key_h1]
    assert "seasons" in state["delta"]["shows"][0]  # 字段级补丁
    assert state["delta"]["shows"][0]["seasons"] == next(r for r in rt.shows_view["list"]
                                                         if r["key"] == key_h1)["seasons"]  # 值现取已发布行(R1)
    assert set(state["delta"]["singles"]) == {"H1"}  # S4b: 成员索引桶只回 hash
    assert state["delta"]["groups"] == []
    assert state["removed"] == {"shows": [], "groups": [], "singles": [], "torrents": []}
    # b) 跨代窗口并集: 第二拍 H2 变化 -> 两代 show 键一轮拿齐
    rid2 = state["rid"]
    store.by_hash["H2"].dlspeed += 31
    store.delta_fields = {"H2": frozenset({"dlspeed"})}
    rt.mark_dirty()
    _publish(rt)
    state = rt.ensure_state(rid, "show")
    assert state["full"] is False
    assert {r["key"]
            for r in state["delta"]["shows"]} == {key_h1,
                                                  tvshows.parse_release("Show.H2.S01E01.720p.x264-GRP").key}
    # c) 剧行消失: 单成员剧成员删除(组键预置可解析) -> removed.shows 回剧键
    store = make_store("H1")
    store.member_to_key["H1"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H1"]
    rt = _delta_runtime(store)
    rt.mark_dirty()
    rid = _publish(rt)["ver"]
    store.groups.pop(("R:\\D", ))  # 解散: 组键查得到但 groups 无 -> 组行 removed(S2 同款分流)
    store.by_hash.pop("H1")
    store.last_removed = ["H1"]
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["full"] is False
    assert entry["removed"]["show"] == {key_h1}  # 重算无成员 -> 行消失转 removed
    state = rt.ensure_state(rid, "show")
    assert state["full"] is False
    assert state["delta"]["shows"] == [] and state["removed"]["shows"] == [key_h1]
    assert state["removed"]["groups"] == [group_key_fingerprint(("R:\\D", ))]  # 连带桶照常
    assert state["removed"]["singles"] == []  # 归组行从未进 singles, 无需多删


def test_error_reason_ungrouped_hash_skips_group_bucket():
    """错误原因登记的 hash 不在任何组(成员映射查无) -> 只进 torrent 桶, 组键推导判空跳过"""
    store = make_store("H1")
    rt = _delta_runtime(store)
    rt.mark_dirty()
    _publish(rt)  # 基线代: 全量路径(映射回填; H1 未归组)
    assert rt._host.store.member_to_key.get("H1") is None  # 前置: 非组员
    rt.note_error_reason_hashes(["H1"])
    rt.mark_dirty()
    ver_before = rt.group_view_ver
    n_before = len(rt._delta_timeline)
    old_flat, old_groups = rt.flat_view, rt.group_view
    _publish(rt)
    # S4c: 错误原因无展示净变化(字段级做差全空), 本代零发布 —— 不升版本/不落代/不换数组
    assert rt.group_view_ver == ver_before and len(rt._delta_timeline) == n_before
    assert rt.flat_view is old_flat and rt.group_view is old_groups
    assert rt.group_view_dirty is False  # 脏复位, 下一轮真变化照常发布
    assert rt._pending_error_hashes == set()


def test_reduce_delta_show_upsert_missing_row_yields_full():
    """跨代 show 迁移(D20): gen1 旧剧键补丁, gen2 旧键 removed + 新键补丁 —— 按代回放
    净效应为新剧行, 旧键不残留, 不再因「缺行」退化全量"""
    store, rt, keys = _s8_baseline("H1")
    rid = rt.group_view_ver
    _beat(store, "H1", dlspeed=512)
    rt.mark_dirty()
    e1 = _publish(rt)
    assert e1["full"] is False and set(e1["upsert"]["show"]) == {keys["H1"]}
    new_name = "Renamed.Show.S02E03.1080p.x264-GRP"
    new_key = tvshows.parse_release(new_name).key
    assert new_key != keys["H1"]
    _beat(store, "H1", name=new_name)
    rt.mark_dirty()
    e2 = _publish(rt)
    assert e2["full"] is False
    assert set(e2["upsert"]["show"]) == {new_key} and e2["removed"]["show"] == {keys["H1"]}
    state = rt.ensure_state(rid, "show")
    assert state["full"] is False
    assert [r["key"] for r in state["delta"]["shows"]] == [new_key]
    assert state["removed"]["shows"] == [keys["H1"]]


def test_reduce_delta_ungrouped_upsert_missing_from_singles_yields_full():
    """归组行无 singles 补丁(D20): 成员映射与 singles 视图失配时归约仍走增量, 不为缺行降 full"""
    store = make_store("H1")
    store.member_to_key["H1"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H1"]
    rt = _delta_runtime(store)
    rt.mark_dirty()
    _publish(rt)  # 基线代: H1 归组(singles 无 H1 行)
    rid = rt.group_view_ver
    _beat(store, "H1", dlspeed=512)
    rt.mark_dirty()
    e1 = _publish(rt)
    assert e1["full"] is False and set(e1["upsert"]["torrent"]) == {"H1"}
    store.member_to_key.pop("H1")  # 竞态残留: 归约读映射时 H1 已被摘, 视图还是旧的
    state = rt.ensure_state(rid, "group")
    assert state["full"] is False
    assert state["delta"]["singles"] == []  # 归组行不产 singles 补丁


# ---------- S4c: 无净变化不发布(plan 26-12-05-0050 §04 / D9) ----------


def test_s4c_non_display_beat_zero_publish():
    """仅非展示字段变化(completed)的轮次零发布: 不升版本/不推 ver/不落时间线/旧数组原样,
    脏标记与累积键复位不脏死, pending_ver 门控不被零发布改写; 下一轮真变化照常发布。"""
    store = make_store("H1", "H2")
    rt = _delta_runtime(store)
    rt.mark_dirty()
    _publish(rt)  # 基线代
    ver0 = rt.group_view_ver
    n0 = len(rt._delta_timeline)
    entry0 = rt._delta_timeline[-1]
    views0 = (rt.group_view, rt.flat_view, rt.singles_view, rt.shows_view)

    # completed 在 _VIEW_EXCLUDED_FIELDS: 经真 _apply 换代进 delta_fields(重建候选), 但四视图
    # 重建后逐字段相等 -> summary 四桶全空、无增删、未识别未变。
    _beat(store, "H1", completed=12345)
    assert "completed" in store.delta_fields.get("H1", frozenset())
    rt.mark_dirty()
    rt.pending_ver = 777  # 上一版未取走: 零发布不得写 pending_ver(门控保持)
    # force 绕过「已取走」门控, 但 _publish 助手会先清 pending_ver —— 直调 flush 保留前置
    with mock.patch.object(rt, "notify") as spy:
        rt.flush_views(force=True)
    # 零**视图发布**, 不是零 notify: flush 入口每拍必推一条 beat 活信号, 但本轮早退不推 ver。
    assert spy.call_count == 1 and spy.call_args[0] == ("beat", {"ver": rt.group_view_ver})
    assert rt.group_view_ver == ver0 and len(rt._delta_timeline) == n0
    assert rt._delta_timeline[-1] is entry0
    assert rt.group_view is views0[0] and rt.flat_view is views0[1]
    assert rt.singles_view is views0[2] and rt.shows_view is views0[3]
    assert rt.pending_ver == 777
    assert rt.group_view_dirty is False and not rt._pending_full_reasons
    assert not any(rt._delta_pending["upsert"].values())
    assert not any(rt._delta_pending["removed"].values())

    # 不脏死: 下一拍真展示字段变化正常落代, 数组换发, ver 推进
    rt.pending_ver = None
    _beat(store, "H1", dlspeed=2048)
    rt.mark_dirty()
    with mock.patch.object(rt, "notify") as spy:
        entry = _publish(rt)
    assert entry is not entry0 and entry["ver"] == ver0 + 1
    assert set(entry["upsert"]["torrent"]) == {"H1"}
    # 真发布: flush 入口 beat + 本代 ver 各一条(顺序与载荷都钉住)
    assert spy.call_count == 2
    assert [c[0] for c in spy.call_args_list] == [("beat", {"ver": ver0}), ("ver", {"ver": ver0 + 1})]
    assert rt.flat_view is not views0[1]


def test_s4c_repeated_noop_rounds_not_dirty_dead():
    """零→真→零→真交替: 真变化之后的零发布仍走早退, version/timeline/四数组引用/pending_ver
    保持真变化代原样且脏复位; 末轮真变化仍只推一代。早退若被伪造成首代限定即红。"""
    store = make_store("H1", "H2")
    rt = _delta_runtime(store)
    rt.mark_dirty()
    _publish(rt)
    ver0 = rt.group_view_ver
    n0 = len(rt._delta_timeline)

    # 第一段零发布: 非展示字段(completed)变化, 四数组/版本/时间线均不动
    _beat(store, "H1", completed=100)
    rt.mark_dirty()
    _publish(rt)
    assert rt.group_view_ver == ver0 and len(rt._delta_timeline) == n0
    assert rt.group_view_dirty is False

    # 真变化代: 展示字段(state)变化, 恰推一代; 钉住本代全部可观察状态
    _beat(store, "H2", state="pausedUP")
    rt.mark_dirty()
    entry_true = _publish(rt)
    ver_true = entry_true["ver"]
    n_true = len(rt._delta_timeline)
    views_true = (rt.group_view, rt.singles_view, rt.flat_view, rt.shows_view)
    assert ver_true == ver0 + 1 and n_true == n0 + 1
    assert set(entry_true["upsert"]["torrent"]) == {"H2"}
    assert rt._delta_timeline[-1] is entry_true

    # 第二段零发布(真变化之后的零轮): 模拟上一版未被取走以观察 pending_ver 门控不被改写
    rt.pending_ver = ver_true
    _beat(store, "H1", completed=200)
    rt.mark_dirty()
    with mock.patch.object(rt, "notify") as spy:
        rt.flush_views(force=True)  # 绕过「已取走」门控, 但仍须走零发布早退
    # 零视图发布仍推一条 beat 活信号, 不推 ver —— 原意是「零发布」非「零 notify」
    assert spy.call_count == 1 and spy.call_args[0] == ("beat", {"ver": ver_true})
    assert rt.group_view_ver == ver_true and len(rt._delta_timeline) == n_true
    assert rt._delta_timeline[-1] is entry_true
    assert rt.group_view is views_true[0] and rt.singles_view is views_true[1]
    assert rt.flat_view is views_true[2] and rt.shows_view is views_true[3]
    assert rt.pending_ver == ver_true  # 零发布不写门控
    assert rt.group_view_dirty is False
    assert not any(rt._delta_pending["upsert"].values())
    assert not any(rt._delta_pending["removed"].values())

    # 末轮真变化: 仍只推一代, 不把中间零轮计成版本
    _beat(store, "H2", state="stalledUP")
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["ver"] == ver_true + 1 and len(rt._delta_timeline) == n_true + 1
    assert set(entry["upsert"]["torrent"]) == {"H2"}
    assert "state" in entry["upsert"]["torrent"]["H2"]


def test_s4c_full_reason_commits_all_four_view_arrays():
    """全量理由(HR 波次)与 torrent/group/singles/show 行变化同拍: 快照四旧数组引用,
    发布后逐一断言 group/singles/flat/shows 全换新引用且载荷/快照含新值, 归约补丁取自
    新已发布行 —— 删掉 _publish_locked 任一数组提交行, 本用例即转红。"""
    store = make_store("H1", "H2")
    K = ("R:\\D", )
    store.member_to_key["H1"] = K
    store.groups[K] = ["H1"]
    rt = _delta_runtime(store)
    rt.mark_dirty()
    _publish(rt)  # 基线代: 全量路径建出四视图(组行 + 未归组 H2)
    rid = rt.group_view_ver
    views0 = (rt.group_view, rt.singles_view, rt.flat_view, rt.shows_view)
    key_group = group_key_fingerprint(K)
    show_h1 = tvshows.parse_release(_S8_NAME.format("H1")).key

    # 同拍四路变化: H1(组内)与 H2(未归组)速度变化 + H3 新种子(落 singles/flat/show);
    # 再注入 HR revision 波次 -> partial 为假, 走全量理由路径集中提交四数组。
    store.client.torrents["H3"] = FakeTorrent(hash="H3", name=_S8_NAME.format("H3"), state="stalledUP")
    store.client.torrents["H1"].dlspeed = 311
    store.client.torrents["H2"].dlspeed = 577
    store.apply_sync(QbApi(store.client, store))
    rt._host.hr = SimpleNamespace(revision=7)
    rt.mark_dirty()
    entry = _publish(rt)
    assert entry["full"] is False and entry["ver"] == rid + 1

    # 四个引用整体换新(任一提交行缺失即红)
    assert rt.group_view is not views0[0]
    assert rt.singles_view is not views0[1]
    assert rt.flat_view is not views0[2]
    assert rt.shows_view is not views0[3]

    # 新已发布行含新值
    gv = {r["key"]: r for r in rt.group_view}
    sv = {r["hash"]: r for r in rt.singles_view}
    fv = {r["hash"]: r for r in rt.flat_view}
    ss = {r["key"]: r for r in rt.shows_view["list"]}
    assert gv[key_group]["dlspeed"] == 311
    assert "H3" in sv and sv["H2"]["dlspeed"] == 577
    assert fv["H1"]["dlspeed"] == 311 and fv["H2"]["dlspeed"] == 577 and "H3" in fv
    assert ss[show_h1]["seasons"][0]["episodes"][0]["dlspeed"] == 311

    # 全量快照含新值(四数组各自对应视图的真实载荷面)
    full_group = rt.ensure_state(0, "group")
    assert full_group["full"] is True
    assert {r["key"]: r for r in full_group["groups"]} == gv
    assert set(full_group["singles"]) == {"H2", "H3"}
    assert {r["hash"]: r for r in full_group["torrents"]} == fv
    full_show = rt.ensure_state(0, "show")
    assert {r["key"]: r for r in full_show["shows"]["list"]} == ss
    full_flat = rt.ensure_state(0, "torrent")
    assert {r["hash"]: r for r in full_flat["torrents"]} == fv

    # 归约补丁值取自新已发布行(行索引随四数组一起重建, 漏提交则补丁取旧值/缺行)
    d_group = rt.ensure_state(rid, "group")
    assert d_group["full"] is False
    assert [r for r in d_group["delta"]["groups"] if r["key"] == key_group][0]["dlspeed"] == gv[key_group]["dlspeed"]
    assert set(d_group["delta"]["singles"]) == {"H2", "H3"}
    d_flat = rt.ensure_state(rid, "torrent")
    assert d_flat["full"] is False
    d_h1 = [r for r in d_flat["delta"]["torrents"] if r["hash"] == "H1"]
    assert len(d_h1) == 1 and d_h1[0]["dlspeed"] == fv["H1"]["dlspeed"] == 311
    d_show = rt.ensure_state(rid, "show")
    assert d_show["full"] is False
    d_sh = [r for r in d_show["delta"]["shows"] if r["key"] == show_h1]
    assert len(d_sh) == 1 and d_sh[0]["seasons"][0]["episodes"][0]["dlspeed"] == ss[show_h1]["seasons"][0]["episodes"][
        0]["dlspeed"]


# ---------- Phase C: runtime_views 防御弧(issue 26-12-06-0925) ----------


def test_summary_has_net_change_unrecognized_flag_only():
    """未识别折叠面单独变化即判有净变化: 四桶差分全空仍返回 True([26,27])"""
    summary = _new_delta_summary()
    assert _summary_has_net_change(summary) is False
    summary["unrecognized_changed"] = True
    assert _summary_has_net_change(summary) is True


def test_publish_locked_cross_key_change_registers_cross_group_reason():
    """手置跨组键基线后键集变化: 登记 cross_group 全量重建理由([395,396])

    _cross_keys_prev 是构建期基线位, 该防御判断要求基线非 None; 手置上一代基线后
    改动 store.cross_group_conflict_warned, 经 spy 在 _publish_full_diff_locked 入口
    观察理由集合(落代后理由照常清空)。
    """
    store = make_store("H1")
    rt = _delta_runtime(store)
    rt.mark_dirty()
    _publish(rt)  # 基线代
    rt._cross_keys_prev = frozenset()  # 手置上一代键集基线
    store.cross_group_conflict_warned = {(("R:\\A", ), ("R:\\B", ))}
    rt.mark_dirty()
    orig_full = rt._publish_full_diff_locked
    seen = []

    def spy():
        seen.append(set(rt._pending_full_reasons))
        return orig_full()

    rt._publish_full_diff_locked = spy
    _publish(rt)
    assert seen and "cross_group" in seen[0]
    assert rt._pending_full_reasons == set()  # 理由随落代清空


class _LateWaveHr:
    """确定性替身: 前两次读 revision 等于旧基线(flush 判定 + 分叉判定), 第三次读(零发布
    早退的基线判定点)发布新判定 —— 模拟构建期间跨线程 HR 波次"""
    def __init__(self, revision):
        self._revision = revision
        self._reads = 0

    @property
    def revision(self):
        self._reads += 1
        return self._revision if self._reads <= 2 else self._revision + 1


def test_s4c_no_net_change_early_return_advances_hr_baseline_only_when_stable():
    """零发布早退的 HR 基线分支([453,455] [455,456] [455,457]): revision 稳定照常前移,
    早退判定点 revision 已动则保留旧基线, 下一拍波次判定补一次全量重建"""
    store = make_store("H1")
    rt = _delta_runtime(store)
    rt._host.hr = SimpleNamespace(revision=7)
    rt.mark_dirty()
    _publish(rt)
    assert rt._hr_rev_at_build == 7
    ver0, n0 = rt.group_view_ver, len(rt._delta_timeline)

    # a) revision 未变: 零发布仍前移 HR 基线(防波次脏死)
    _beat(store, "H1", completed=100)
    rt.mark_dirty()
    _publish(rt)  # 清「已取走」门控后驱动零发布早退
    assert rt.group_view_ver == ver0 and len(rt._delta_timeline) == n0
    assert rt._hr_rev_at_build == 7

    # b) 早退判定点 revision 又动: 基线保留旧值, 本代仍零发布
    rt._host.hr = _LateWaveHr(7)
    _beat(store, "H1", completed=200)
    rt.mark_dirty()
    _publish(rt)
    assert rt.group_view_ver == ver0 and len(rt._delta_timeline) == n0
    assert rt._hr_rev_at_build == 7, "构建期间波次已动: 零发布早退也不得前移基线"

    # c) 下一拍波次判定见新值: 全量重建补上, 基线前移后不循环
    rt._host.hr = SimpleNamespace(revision=8)
    rt.mark_dirty()
    _publish(rt)
    assert rt._hr_rev_at_build == 8


def test_reduce_delta_patch_rows_missing_row_emits_removed():
    """补丁行在当前索引已消失(发布后竞态剔除): patch_rows 按 removed 发出([921,923]), 不退化 full"""
    store, rt, rid = _baseline_rid(("H1", ))
    _advance_gen(store, rt)
    rt._row_index["torrents"].pop("H1")  # 手置竞态残留: 行已不在当前视图
    state = rt.ensure_state(rid, "torrent")
    assert state["full"] is False
    assert state["delta"]["torrents"] == []
    assert state["removed"]["torrents"] == ["H1"]


def test_reduce_delta_singles_hash_missing_from_index_emits_removed():
    """singles 桶 hash 不在当前 singles 索引 -> 转 removed.singles([950,953]), 不退化 full"""
    store, rt, rid = _baseline_rid(("H1", ))
    _advance_gen(store, rt)
    rt._row_index["singles"].pop("H1")  # 手置竞态残留
    state = rt.ensure_state(rid, "torrent")
    assert state["full"] is False
    assert "H1" not in state["delta"]["singles"]
    assert state["removed"]["singles"] == ["H1"]


def test_reduce_delta_key_field_in_upsert_names_is_not_patched():
    """不变量破: 时间线字段名集混入键字段 -> 键字段只写一次, 不进补丁值循环([927,926])"""
    store, rt, rid = _baseline_rid(("H1", ))
    _advance_gen(store, rt)
    rt._delta_timeline[-1]["upsert"]["torrent"]["H1"].add("hash")  # 手置脏字段名集
    state = rt.ensure_state(rid, "torrent")
    assert state["full"] is False
    patch = state["delta"]["torrents"][0]
    assert patch["hash"] == "H1" and "dlspeed" in patch


def test_reduce_delta_view_key_set_drives_bucket_emission(monkeypatch):
    """手置 VIEW_ARRAYS 键集只含 shows: 归约严格按视图键集裁剪([937,940] [944,956]),
    不回 torrents/singles 桶"""
    import auto_qb.webui.views as views_mod

    store, rt, rid = _baseline_rid(("H1", ))
    _advance_gen(store, rt)
    monkeypatch.setattr(views_mod, "VIEW_ARRAYS", {"torrent": ("shows", )})
    state = rt.ensure_state(rid, "torrent")
    assert state["full"] is False
    assert set(state["delta"]) == {"shows"}
    assert set(state["removed"]) == {"shows"}
