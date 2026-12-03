"""增量同步层测试(qB /api/v2/sync/maindata rid 语义 + TorrentRecord.apply_delta)

背景: 主循环原先每 tick 全量拉 torrents/info, 导致 qB 端反复序列化全部种子(CPU 上涨)。
改为走 /api/v2/sync/maindata 的 rid 增量: 只含**变化种子**的**变化字段**, 未变化种子
完全不出现在响应中, 删除种子单列 torrents_removed。

实现(单一数据所有者, 无中间投影视图):
  src/auto_qb/torrents.py  TorrentRecord(快照 slot + _raw 兜底) / TorrentStore.apply_sync
  src/auto_qb/qbapi.py     QbApi.sync_maindata 透传
  src/auto_qb/qbmanager.py _refresh_torrents / _validate_torrent_schema

## 测试计划(每个测试函数一条)
- test_apply_delta_only_touches_patch_fields: 增量只处理 patch 内字段, 未提及字段保持
- test_apply_delta_returns_changed_fields: 返回变化字段名集合(非视图字段/视图字段/升格字段)
- test_apply_delta_quantizes_view_field: seeding_time 秒级递增不计入变化(量化)
- test_apply_delta_object_source: 非 Mapping 源(测试替身)按必需字段收集
- test_apply_delta_promoted_readd_fields_to_slots: 升格字段写 slot, _raw 保持空
- test_apply_delta_unknown_fields_to_raw: 未声明字段(qB 新版本)落 _raw, 属性兜底(前向兼容)
- test_record_required_fields_always_present: 必需字段全为 slot 恒存在; 未知属性仍抛 AttributeError
- test_apply_delta_extension_fields: 扩展字段(可选快照字段)更新生效并计入变化集
- test_apply_delta_masks_magnet_uri_tr_values: 入库泄敏单点之二(issue 26-11-08-0043)——magnet_uri 的 tr= 落槽即掩/重复喂同原文不产生假变化/无 tr= 原样
- test_record_defaults_are_qb_sentinels: 未提供字段保持 qB 哨兵默认值(老版本兼容)
- test_record_to_dict_merges_raw: to_dict 快照全字段 + _raw 合并
- test_record_state_enum_cached_and_invalidated: state_enum 有缓存, state 变化后失效
- test_own_writes_evicted_on_state_sync: 自有写登记在同步应用到该 hash 新 state 时逐出(A 系 S2)
- test_own_writes_ttl_bounded: own_writes 永不逐出时 TTL 兜底丢弃(判据恢复 False, 防饿死)(A 系 S2 D2)
- test_own_writes_group_judgement: deferral 判据含组维度(同组任一成员命中即让位)(A 系 S2)
- test_own_writes_not_persisted: own_writes 纯内存不落盘(state.json 顶层无相关键)(A 系 S2 静态)
- test_no_synthetic_state_write_site: 静态(A 系 S3 S1 + 26-10-21-2323 S1 扩容): **全库**(src/auto_qb/**)无合成 state 写点; AST 扫描三条形态 + 两文件白名单(带理由)
- test_state_write_scanner_detects_synthetic_writes: 红验(26-10-21-2323 S1): 三种合成写形态各自可检出; docstring 里的同形文本不假红
- test_value_layer_truth_only_via_sync: 值层(A 系 S3 V1): 动作后快照逐字不变, 下一轮同步落替身真值(含非四值枚举)
- test_state_domain_not_flattened: 值域(A 系 S3 V2): 快照可持有 queued*/forced*/checking*/moving/missingFiles(未被压平)
- test_store_apply_sync_full_update_first_round: 首轮全量 -> added 全部 + need_validate + 样本
- test_validate_sample_includes_hash_for_sync_response: sync 值内不含 hash -> 样本需补齐(真机 bug 回归)
- test_store_apply_sync_delta_only_changed: 增量轮只应用变化记录(其余对象身份保留)
- test_store_apply_sync_no_change_is_noop: 无变化轮零成本(不重建 by_hash)
- test_store_apply_sync_delta_add_and_remove: 增量新增/删除
- test_store_last_added_removed_full_first_round: S1 首轮全量后 last_added=全体
- test_store_last_added_removed_match_return_on_delta: S1 增量轮属性与返回值一致
- test_store_last_added_removed_empty_on_zero_change: S1 零变化轮属性为空(不留上一轮残值)
- test_store_last_added_removed_cleared_by_reset_sync: S1 reset_sync 后属性为空
- test_store_pending_added_diff_startup_baseline_round: S2a(计划 26-11-20-0434)启动基线轮
  last_added=全体但游标为空(存量不算新增, 基线轮整体不计)
- test_store_pending_added_diff_first_seen_after_baseline: S2a 基线后各拍 first-seen 原始集
  逐拍累积(增量/全量轮同口径; 未过 tracker 匹配门, 侦测地基语义)
- test_store_pending_added_diff_accumulates_on_zero_change: S2a 建基, 26-11-22-1714 F2
  断言翻转 —— 零变化轮累积保留不抹账(旧「清空不留残值」即拍频漏接结构根因)
- test_store_pending_added_diff_vanish_reappear_counts: S2a 种子消失后重新出现 = 重新
  first-seen, 计入游标(消失轮无新增, 累积保留不抹账)
- test_store_pending_added_diff_reset_sync_and_reconnect_full: S2a reset_sync 清空游标;
  重连后全量轮存量种子不重报、断连期间新到的种子计入(记录跨断连存活)
- test_store_pending_added_diff_accumulates_across_rounds: F2(计划 26-11-22-1714)多拍累积
  —— 消费节拍落后于同步节拍时, 多轮 first-seen 在游标里并集累积, 事件不丢
- test_store_pending_added_diff_take_drains_and_resets: F2 take_added_diff 消费即排空 ——
  返回累积并清空; 再取为空(幂等无重复交付); 排空后新拍从零重新累积
- test_store_pending_added_diff_disconnect_clears_pending: F2 断连清空 —— 未消费累积随
  reset_sync 丢弃(断连期间无新拍不留旧值), 重连后从零起算
- test_store_pending_added_diff_reconnect_baseline_not_counted: F2 重连基线语义 —— 重连
  全量轮整库快照不灌游标(存量不重报), 只计断连期间真新到
- test_store_pending_added_diff_tick_misalignment_no_miss: F2 拍频错位模拟 —— 两个
  sync-only 轮夹一个消费 tick, 先后两轮事件经一次 take 全量取走(旧覆盖式漏接面)
- test_store_apply_sync_full_prunes_context_missing: rid 失效全量 -> 未出现者视为删除
- test_store_remove_then_restore_pending: remove_torrent 登记待报删除 / restore_torrent 撤销
- test_store_apply_sync_fallback_when_endpoint_unavailable: 无 sync 端点 -> 降级 + 告警一次
- test_store_apply_sync_unknown_error_resets_rid: 未知异常 rid 归零后上抛
- test_store_reset_sync: 清同步态并强制下轮全量
- test_store_update_state_snapshot_from_by_hash: 状态快照由 by_hash 派生(缓存枚举)
- test_manager_refresh_uses_incremental_sync: 主循环走 sync 且 store 正确
- test_manager_refresh_validate_gate: 仅全量轮做版本兼容校验
- test_manager_delta_state_change_detected: 状态变化可被 store 观测(state_changed/快照)
- test_manager_no_change_round_is_cheap: 无变化轮变化集为空
- test_manager_conflict_recheck_incremental: 冲突检查只重算脏组(登记->消费复位)
- test_manager_refresh_fallback_client: 旧版 qB 替身(无 sync 端点)整轮可用
- test_store_apply_sync_captures_server_state_full_and_delta: server_state 全量/增量都捕获(合并为新 dict 后原子替换引用)
- test_store_apply_sync_server_state_partial_delta_keeps_previous: 增量轮部分 server_state 与上轮合并(缺键保留旧值, FIX-04a)
- test_store_apply_sync_server_state_first_round_partial: 首次响应即部分 server_state -> 仅含所给键
- test_store_apply_sync_server_state_missing_keeps_previous: 响应缺失 server_state 时保留旧值
- test_store_apply_sync_fallback_clears_server_state: 降级全量置 None(前端空态)
- test_store_apply_sync_server_state_after_fallback_merges_from_empty: 降级置 None 后恢复 sync -> 从零合并(旧键不残留)
- test_apply_delta_quantizes_eta_time_active_last_activity: 新量化字段(分钟桶); 负数哨兵不量化
- test_store_rate_keys_absent_rounds_warn_once: 速率键连续无读数(从未上报) -> 恰一次 WARNING(P3; 合并行为不变)
- test_store_rate_keys_full_snapshot_missing_warns_keeps_merged: 全量轮快照缺速率键 -> 告警且合并保留旧值
- test_store_rate_keys_pure_seeding_no_warning: 回归: 纯做种 dl_info_speed 恒 0 长期缺席不告警(值未变非陈旧)
- test_store_rate_keys_missing_server_state_after_seen_no_warning: 回归: 已收键+增量轮整包缺 server_state 不告警
- test_store_rate_keys_streak_resets_on_report_then_warns_again: 恢复上报复位; 新无读数段重新计数再告警
- test_store_rate_key_threshold_frozen: 阈值常量钉值(调整须显式改断言)
- test_store_reset_sync_clears_rate_freshness: reset_sync 清新鲜度追踪
"""
import ast
import hashlib
import io
import logging
import os
import re
import tempfile
import time
import tokenize
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

import pytest

from qbittorrentapi import TorrentState

from auto_qb.core.qbapi import QbApi
from auto_qb.torrents import REQUIRED_TORRENT_FIELDS, TorrentRecord, TorrentStore, missing_torrent_fields
from auto_qb.torrents.store import _RATE_FRESH_WARN_ROUNDS

from helpers import FakeClient, FakeTorrent, make_manager
from helpers import capture_logs


class _NoSyncClient(FakeClient):
    """无 sync 端点的客户端替身(模拟旧版 qB): 调用 sync_maindata 抛 AttributeError"""
    def sync_maindata(self, rid=0, **kw):
        raise AttributeError("'Client' object has no attribute 'sync_maindata'")


def _api(client: FakeClient, store: TorrentStore = None) -> QbApi:
    """构造与给定 store 绑定的 Facade(默认新建 store)"""
    return QbApi(client, store if store is not None else TorrentStore())


def _full_fields(hash: str, **over) -> dict:
    """合成 qB 全量响应里的单条种子字段(全部必需字段)"""
    d = {f: 0 for f in REQUIRED_TORRENT_FIELDS}
    d.update(
        {
            "hash": hash,
            "name": "T",
            "save_path": r"R:\D",
            "state": "stalledUP",
            "tags": "",
            "category": "",
            "content_path": r"R:\D\T",
        }
    )
    d.update(over)
    return d


# ---------- TorrentRecord.apply_delta ----------


def test_apply_delta_only_touches_patch_fields():
    """增量: 只处理 patch 中的字段, 未提及字段原样保留(成本 ∝ patch 字段数)"""
    rec = TorrentRecord(hash="H1", name="Old", upspeed=1, seeding_time=100)
    changed = rec.apply_delta({"upspeed": 7})

    assert rec.upspeed == 7
    assert rec.name == "Old" and rec.seeding_time == 100  # 未提及 -> 不动
    assert changed == {"upspeed"}


def test_apply_delta_returns_changed_fields():
    """返回变化字段名集合: 非视图字段值不同即计入, 相同值不计入"""
    rec = TorrentRecord(hash="H1", state="stalledUP", downloaded=0, category="")
    assert rec.apply_delta({"state": "stalledUP", "downloaded": 0}) == frozenset()  # 值相同
    assert rec.apply_delta({"downloaded": 5, "category": "X"}) == {"downloaded", "category"}
    rec2 = TorrentRecord(hash="H2")
    # None 视为"未提供"(与历史 update_from 一致), hash 是主键
    assert rec2.apply_delta({"hash": "H2", "name": None, "upspeed": 3}) == {"upspeed"}
    # 升格字段(原 RE_ADD_FIELDS)现在是快照 slot: 变化计入变化集(非视图字段, 不影响视图)
    assert rec2.apply_delta({"ratio_limit": 1.5}) == {"ratio_limit"}
    assert rec2.ratio_limit == 1.5


def test_apply_delta_quantizes_view_field():
    """seeding_time 秒级递增不计入变化(按分钟量化), 跨分钟边界才计入"""
    rec = TorrentRecord(hash="H1", seeding_time=3600)
    assert rec.apply_delta({"seeding_time": 3619}) == frozenset()
    assert rec.seeding_time == 3619  # 值仍写入, 仅"变化集"不含它(避免视图每轮重建)
    assert rec.apply_delta({"seeding_time": 3660}) == {"seeding_time"}


def test_apply_delta_object_source():
    """非 Mapping 源(测试替身): 按 REQUIRED_TORRENT_FIELDS 收集属性"""
    rec = TorrentRecord(hash="H9")
    changed = rec.apply_delta(FakeTorrent(hash="H9", name="N9", state="pausedUP", upspeed=42))

    assert rec.name == "N9" and rec.upspeed == 42
    assert rec.state_enum is TorrentState("pausedUP")
    assert {"name", "upspeed", "state"} <= changed
    # FakeTorrent 的可选字段默认 None -> 视为"未提供"(与历史 update_from 一致), 不入 _raw
    # 升格后必需字段全部为 slot(带默认值), 鸭子对象恒通过版本校验
    assert missing_torrent_fields(rec) == []


def test_apply_delta_promoted_readd_fields_to_slots():
    """升格字段(原 RE_ADD_FIELDS)写 slot 而非 _raw; 无未知字段时 _raw 保持未初始化"""
    rec = TorrentRecord(hash="H1")
    rec.apply_delta(_full_fields("H1", seq_dl=True, ratio_limit=1.5, share_limit_action="Remove"))

    assert rec.seq_dl is True and rec.ratio_limit == 1.5
    assert rec.share_limit_action == "Remove"
    assert rec._raw is None  # 升格后必需字段不落 _raw
    assert missing_torrent_fields(rec) == []


def test_apply_delta_unknown_fields_to_raw():
    """未声明字段(qB 新版本前向兼容)落 _raw, 属性/hasattr 兜底 —— 数据不丢"""
    rec = TorrentRecord(hash="H1")
    rec.apply_delta({"hash": "H1", "some_future_field": 42, "another": "x"})

    assert rec._raw == {"some_future_field": 42, "another": "x"}
    assert rec.some_future_field == 42 and rec.another == "x"
    assert "some_future_field" not in missing_torrent_fields(rec)  # 不影响必需字段校验


def test_record_required_fields_always_present():
    """必需字段(快照+重加)全部为 slot: 恒存在(升格后不再 AttributeError), 版本校验恒通过;
    真正未知的属性仍抛 AttributeError(与 qB AttrDict 语义一致)"""
    rec = TorrentRecord(hash="H1")
    assert rec.ratio_limit == -2.0  # qB 哨兵: -2 = 使用全局默认
    assert rec.share_limit_action == "Default"
    assert missing_torrent_fields(rec) == []
    with pytest.raises(AttributeError):
        _ = rec.not_a_real_field


def test_apply_delta_extension_fields():
    """扩展字段(可选快照字段)增量更新生效, 变化计入变化集(非视图字段); None 仍视为未提供"""
    rec = TorrentRecord(hash="H1")
    changed = rec.apply_delta({"hash": "H1", "eta": 120, "num_seeds": 3, "magnet_uri": "magnet:?xt=urn:btih:X"})

    assert rec.eta == 120 and rec.num_seeds == 3 and rec.magnet_uri == "magnet:?xt=urn:btih:X"
    assert changed == {"eta", "num_seeds", "magnet_uri"}
    assert rec.apply_delta({"eta": None}) == frozenset()  # None = 未提供
    assert rec.eta == 120


def test_apply_delta_masks_magnet_uri_tr_values():
    """入库泄敏单点之二(issue 26-11-08-0043): magnet_uri 的 tr= 值落槽即掩, 原文不进快照

    - tr= 内嵌 announce URL(私站含 passkey): 槽内只有 tr= 掩码值, passkey 原文不可见,
      非 tr= 参数(xt/dn)原样
    - 掩码放在相等比较之前(R7 同款): 同一原文重复 apply_delta 不产生假变化(变化集为空)
    - 无 tr= / 空 / 非 magnet 值原样透传(掩码口径不碰无凭据面)
    """
    rec = TorrentRecord(hash="H1")
    raw = "magnet:?xt=urn:btih:H1&dn=T1&tr=https%3A%2F%2Fpt.example.com%2Fannounce%3Fpasskey%3Dabc"
    changed = rec.apply_delta({"hash": "H1", "magnet_uri": raw})
    assert changed == {"magnet_uri"}
    # 回退必红(掩码分支整体删掉这条就红): 落槽值必须 != 原文, 且 tr= 值 unquote 后
    # 等于掩码期望(passkey 值 = sha256 前 16 位, 测试侧独立重算, 不同源 mask 函数)
    assert rec.magnet_uri != raw, "原文不得原样落槽"
    tr_unquoted = unquote(rec.magnet_uri.split("&tr=", 1)[1])
    assert tr_unquoted == "https://pt.example.com/announce?passkey=" + hashlib.sha256(b"abc").hexdigest()[:16]
    assert rec.magnet_uri.startswith("magnet:?xt=urn:btih:H1&dn=T1&tr="), "非 tr= 参数原样"
    assert rec.to_dict()["magnet_uri"] == rec.magnet_uri, "详情响应面与槽位同值(单点掩码即全覆盖)"
    # 重复喂同一原文: 掩后确定性一致, 不产生假变化
    assert rec.apply_delta({"hash": "H1", "magnet_uri": raw}) == frozenset()
    # 无 tr= 的 magnet 原样透传
    rec2 = TorrentRecord(hash="H2")
    rec2.apply_delta({"hash": "H2", "magnet_uri": "magnet:?xt=urn:btih:H2"})
    assert rec2.magnet_uri == "magnet:?xt=urn:btih:H2"


def test_record_defaults_are_qb_sentinels():
    """未提供扩展字段时保持 qB 哨兵默认值(老版本 qB / 端点差异不炸)"""
    rec = TorrentRecord(hash="H1")
    assert rec.eta == 8640000  # 无 ETA
    assert rec.completion_on == -1 and rec.seen_complete == -1 and rec.last_activity == -1
    assert rec.max_ratio == -1.0 and rec.max_seeding_time == -1 and rec.max_inactive_seeding_time == -1
    assert rec.magnet_uri == "" and rec.private is False and rec.popularity == 0.0
    assert rec.tracker == "" and rec.trackers_count == 0 and rec.priority == 0


def test_record_to_dict_merges_raw():
    """to_dict: 快照全字段(含扩展) + _raw 未知字段合并; 惰性缓存槽/tracker_conf 不出现"""
    rec = TorrentRecord(hash="H1")
    rec.apply_delta(_full_fields("H1", eta=60, num_leechs=2, popularity=0.5))
    rec.apply_delta({"hash": "H1", "some_future_field": 1})

    d = rec.to_dict()
    assert d["hash"] == "H1" and d["eta"] == 60 and d["num_leechs"] == 2 and d["popularity"] == 0.5
    assert d["some_future_field"] == 1
    assert "_tags_set" not in d and "_raw" not in d and "tracker_conf" not in d
    assert set(REQUIRED_TORRENT_FIELDS) <= set(d)


def test_record_state_enum_cached_and_invalidated():
    """state_enum 有缓存(每轮多次读取零构造); state 变化后失效重算"""
    rec = TorrentRecord(hash="H1", state="stalledUP")
    first = rec.state_enum
    assert rec.state_enum is first  # 缓存命中
    rec.apply_delta({"state": "pausedUP"})
    assert rec.state_enum is TorrentState("pausedUP")
    assert rec.state_enum.is_stopped


# ---------- TorrentStore.apply_sync(rid 增量) ----------


def test_store_apply_sync_full_update_first_round():
    """首轮 rid=0 -> full_update: added 为全部, need_validate 真, 样本为原始字段映射"""
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1", state="stalledUP")
    store = TorrentStore(client)

    added, removed = store.apply_sync(_api(client, store))

    assert added == ["H1"] and removed == []
    assert store.rid == 1
    assert store.need_validate is True
    assert store.using_fallback is False
    assert isinstance(store.validate_sample, dict)  # qB 原始字段映射
    assert missing_torrent_fields(store.validate_sample) == []  # 全量响应字段齐全


def test_validate_sample_includes_hash_for_sync_response():
    """回归(真机 2026-09-13): qB sync 响应的 hash 是 torrents 字典**键**, 值内不含 hash

    校验样本需把键补回样本的 `hash` 字段, 否则 `missing_torrent_fields` 会报缺 'hash'
    → `_validate_torrent_schema` 抛 QbCompatError 导致程序启动即退出。
    这里用"值内确实没有 hash"的客户端替身(与真机一致)直接断言样本完整。
    """
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1", state="stalledUP")
    store = TorrentStore(client)

    store.apply_sync(_api(client, store))

    assert "hash" not in client.sync_maindata(rid=0)["torrents"]["H1"]  # 替身值内确实无 hash(真机形状)
    assert store.validate_sample["hash"] == "H1"  # 已补齐
    assert missing_torrent_fields(store.validate_sample) == []
    assert not store.by_hash["H1"]._raw  # 补齐不影响实际字段; 升格后 _raw 仅存未知字段(此处为空/未初始化)
    assert store.by_hash["H1"].hash == "H1"


def test_store_apply_sync_delta_only_changed():
    """增量轮只应用变化记录: 未变化记录对象身份保留, delta_fields 只有变化种子"""
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1", upspeed=0)
    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2", upspeed=0)
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)
    rec1, rec2 = store.get("H1"), store.get("H2")

    client.torrents["H1"].upspeed = 7
    added, removed = store.apply_sync(api)

    assert (added, removed) == ([], [])
    assert store.get("H1") is rec1 and store.get("H2") is rec2  # 对象跨轮保留(惰性缓存存活)
    assert store.get("H1").upspeed == 7
    assert store.get("H2").name == "T2"  # 未变化字段来自基线
    assert set(store.delta_fields) == {"H1"}
    assert store.need_validate is False


def test_store_apply_sync_no_change_is_noop():
    """无变化轮零成本: 不重建 by_hash, 变化集为空(静止种子库每 tick 近乎免费)"""
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)
    by_hash_before = store.by_hash

    added, removed = store.apply_sync(api)

    assert (added, removed) == ([], [])
    assert store.by_hash is by_hash_before  # 未重建/未拷贝
    assert store.delta_fields == {} and store.state_changed == []


def test_store_apply_sync_delta_add_and_remove():
    """增量轮新增(基线缺失 -> 全量字段)与删除(torrents_removed)"""
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)

    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2", state="downloading")
    added, removed = store.apply_sync(api)
    assert added == ["H2"] and removed == []
    assert store.get("H2").name == "T2"

    del client.torrents["H1"]
    added, removed = store.apply_sync(api)
    assert added == [] and removed == ["H1"]
    assert store.get("H1") is None and store.get("H2") is not None


def test_store_last_added_removed_full_first_round():
    """S1(plan 26-10-07-0414): 首轮全量后 last_added=全体种子, last_removed 为空(与返回值一致)"""
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2")
    store = TorrentStore(client)

    added, removed = store.apply_sync(_api(client, store))

    assert store.last_added == added and set(store.last_added) == {"H1", "H2"}
    assert store.last_removed == removed == []


def test_store_last_added_removed_match_return_on_delta():
    """S1(plan 26-10-07-0414): 增量轮 last_added/last_removed 与 _apply 返回值一致"""
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)

    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2")
    added, removed = store.apply_sync(api)
    assert store.last_added == added == ["H2"]
    assert store.last_removed == removed == []

    del client.torrents["H1"]
    added, removed = store.apply_sync(api)
    assert store.last_added == added == []
    assert store.last_removed == removed == ["H1"]


def test_store_last_added_removed_empty_on_zero_change():
    """S1(plan 26-10-07-0414): 零变化轮属性为空, 不留上一轮残值(赋值点在零变化早退之前的公共路径)"""
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)

    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2")
    store.apply_sync(api)
    assert store.last_added == ["H2"]  # 前置: 属性确为上一轮残值
    added, removed = store.apply_sync(api)  # 零变化轮(零成本早退)

    assert (added, removed) == ([], [])
    assert store.last_added == [] and store.last_removed == []


def test_store_last_added_removed_cleared_by_reset_sync():
    """S1(plan 26-10-07-0414): reset_sync 同步清空 last_added/last_removed(重连/热重载不残留旧清单)"""
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    store.apply_sync(_api(client, store))
    assert store.last_added == ["H1"]

    store.reset_sync()
    assert store.last_added == [] and store.last_removed == []


def test_store_pending_added_diff_startup_baseline_round():
    """S2a(计划 26-11-20-0434): 启动基线轮 —— 首个成功应用轮建立的初始快照整体不进游标

    last_added 保持既有契约(首轮=全体, WebUI 脏行推导依赖); pending_added_diff 为空
    (存量是基线不是"新到", 启动首轮全量兜底由时机触发方负责)。基线轮整体不计是游标的
    常量分叉点(F2 累积口径: 基线轮恒 frozenset())。
    """
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2")
    store = TorrentStore(client)

    added, _removed = store.apply_sync(_api(client, store))

    assert set(added) == {"H1", "H2"} and set(store.last_added) == {"H1", "H2"}
    assert store.pending_added_diff == frozenset()


def test_store_pending_added_diff_first_seen_after_baseline():
    """S2a(计划 26-11-20-0434): 基线后各拍 first-seen 原始集逐拍累积进游标

    增量轮与全量轮(rid 失效)同口径累积; 这是同步层原始差集 —— 在 qbmanager 的 tracker
    匹配门之前现算, 未匹配 tracker 配置的种子同样进入(侦测地基, 消费方 relocate_foreign
    每拍 take 消费即排空)。
    """
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)  # 基线轮

    # 增量轮: 新到 H2/H3 -> 游标 = 两者 first-seen 集
    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2")
    client.torrents["H3"] = FakeTorrent(hash="H3", name="T3")
    added, _removed = store.apply_sync(api)
    assert added == ["H2", "H3"]
    assert store.pending_added_diff == frozenset({"H2", "H3"})

    # 全量轮(rid 失效): 存量不重报, 新到的 H4 并集累积 —— 全量兜底与逐拍差集互补不重叠
    store.rid = 999
    client.torrents["H4"] = FakeTorrent(hash="H4", name="T4")
    added, _removed = store.apply_sync(api)
    assert added == ["H4"]
    assert store.pending_added_diff == frozenset({"H2", "H3", "H4"})


def test_store_pending_added_diff_accumulates_on_zero_change():
    """S2a(计划 26-11-20-0434)建基, 26-11-22-1714 F2 断言翻转: 零变化轮(零成本早退)
    累积保留、不抹账 —— 旧「不留上一拍残值」每拍覆盖正是拍频错位漏接的结构根因
    """
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)

    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2")
    store.apply_sync(api)
    assert store.pending_added_diff == frozenset({"H2"})  # 前置: 未消费累积
    store.apply_sync(api)  # 零变化轮

    assert store.pending_added_diff == frozenset({"H2"})  # F2: 累积保留, 不抹账


def test_store_pending_added_diff_vanish_reappear_counts():
    """S2a(计划 26-11-20-0434): 种子消失后重新出现 = 重新 first-seen, 计入游标

    (IYUU 侧删了重加、或用户删后重加的形态: 对侦测方都是"这一拍新到的种子"。)
    消失轮非零变化轮(有删除走公共路径): 无新增则游标原样保留(F2 累积口径, 不抹账)。
    """
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)  # 基线轮(H1 入基线)

    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2")
    store.apply_sync(api)
    assert store.pending_added_diff == frozenset({"H2"})  # 前置: 未消费累积

    del client.torrents["H1"]
    added, _removed = store.apply_sync(api)
    assert added == [] and store.pending_added_diff == frozenset({"H2"})  # 消失不进游标, 累积保留

    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    added, _removed = store.apply_sync(api)
    assert added == ["H1"] and store.pending_added_diff == frozenset({"H1", "H2"})  # 重现 = 新到


def test_store_pending_added_diff_reset_sync_and_reconnect_full():
    """S2a(计划 26-11-20-0434): reset_sync 清空游标; 重连后全量轮存量不重报、断连期新到计入

    重连(client.setter -> reset_sync)只失效 rid, by_hash 记录跨断连存活 —— 重连全量轮
    只有断连期间真新到的 hash 并入游标, 存量种子不重报(否则重连即全库误报"新到")。
    """
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)  # 基线轮

    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2")
    store.apply_sync(api)
    assert store.pending_added_diff == frozenset({"H2"})  # 前置: 未消费累积

    # 模拟断连重连: 换客户端 -> reset_sync; 断连期间 qB 侧新到 H3
    store.reset_sync()
    assert store.pending_added_diff == frozenset() and store.last_added == []
    client.torrents["H3"] = FakeTorrent(hash="H3", name="T3")

    added, _removed = store.apply_sync(api)  # rid=0 -> 全量轮
    assert store.need_validate is True
    assert added == ["H3"]
    assert store.pending_added_diff == frozenset({"H3"})  # H1 存量不重报, 只有 H3 计入


def test_store_pending_added_diff_accumulates_across_rounds():
    """F2(计划 26-11-22-1714): 多拍累积 —— 消费节拍落后时多轮 first-seen 并集累积不丢

    旧覆盖式窗口只在「每拍读」消费节奏下成立; 消费节拍(2S tick)落后于同步节拍(1.5s)
    时覆盖式每拍抹账漏接约 1/4 的单事件 —— D3 改累积游标的直接动因。
    """
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)  # 基线轮

    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2")
    store.apply_sync(api)
    assert store.pending_added_diff == frozenset({"H2"})
    client.torrents["H3"] = FakeTorrent(hash="H3", name="T3")
    store.apply_sync(api)
    assert store.pending_added_diff == frozenset({"H2", "H3"})
    client.torrents["H4"] = FakeTorrent(hash="H4", name="T4")
    store.apply_sync(api)
    assert store.pending_added_diff == frozenset({"H2", "H3", "H4"})  # 三拍并集, 无抹账


def test_store_pending_added_diff_take_drains_and_resets():
    """F2(计划 26-11-22-1714): take_added_diff 消费即排空 —— 返回累积并清空, 排空后重新累积"""
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)  # 基线轮

    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2")
    client.torrents["H3"] = FakeTorrent(hash="H3", name="T3")
    store.apply_sync(api)
    assert store.pending_added_diff == frozenset({"H2", "H3"})

    taken = store.take_added_diff()  # 消费即排空
    assert taken == frozenset({"H2", "H3"})
    assert store.pending_added_diff == frozenset()  # 排空
    assert store.take_added_diff() == frozenset()  # 再取为空(幂等, 无重复交付)

    client.torrents["H4"] = FakeTorrent(hash="H4", name="T4")
    store.apply_sync(api)
    assert store.pending_added_diff == frozenset({"H4"})  # 排空后从零重新累积


def test_store_pending_added_diff_disconnect_clears_pending():
    """F2(计划 26-11-22-1714): 断连清空 —— 未消费累积随 reset_sync 丢弃, 重连从零起算

    断连期间无新拍也无消费节拍, 留旧值只会把断连前的累积错标成断连后的"新到"
    (重连全量轮按真快照重算); 丢弃属 D13 接受的漏消费边界(时机兜底自愈)。
    """
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)  # 基线轮

    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2")
    store.apply_sync(api)
    client.torrents["H3"] = FakeTorrent(hash="H3", name="T3")
    store.apply_sync(api)
    assert store.pending_added_diff == frozenset({"H2", "H3"})  # 未消费的两拍累积

    store.reset_sync()  # 断连: 未消费累积一并清空
    assert store.pending_added_diff == frozenset()

    client.torrents["H4"] = FakeTorrent(hash="H4", name="T4")
    added, _removed = store.apply_sync(api)  # 重连全量轮
    assert added == ["H4"]
    assert store.pending_added_diff == frozenset({"H4"})  # 从零起算, 只计真新到


def test_store_pending_added_diff_reconnect_baseline_not_counted():
    """F2(计划 26-11-22-1714): 重连基线语义保留 —— 重连全量轮整库快照不灌游标

    by_hash 跨断连存活, 重连全量轮的快照主体是存量而非新到; 游标只并入本轮真
    first-seen(断连期间新到的), 与启动基线轮「存量不进差集」同一保守口径。
    """
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)  # 基线轮: H1/H2 入基线

    store.reset_sync()  # 断连重连(存量在 by_hash 存活)
    added, _removed = store.apply_sync(api)  # 重连全量轮: 无新到
    assert added == []
    assert store.pending_added_diff == frozenset()  # 整库快照(H1/H2)不灌游标

    client.torrents["H3"] = FakeTorrent(hash="H3", name="T3")
    store.apply_sync(api)
    assert store.pending_added_diff == frozenset({"H3"})  # 只有断连后真新到计入


def test_store_pending_added_diff_tick_misalignment_no_miss():
    """F2(计划 26-11-22-1714): 拍频错位模拟 —— 两个 sync-only 轮夹一个消费 tick, 事件不丢

    生产节拍: 同步 1.5s/拍 vs 侦测消费 2S tick/拍 —— 两次同步只对应一次消费。旧覆盖式
    在第二轮抹掉第一轮事件(漏接); 累积游标下一次 take 取走两轮并集。
    """
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)  # 基线轮

    # sync-only 轮 1: H2 到达, 本拍无消费
    client.torrents["H2"] = FakeTorrent(hash="H2", name="T2")
    store.apply_sync(api)
    assert store.pending_added_diff == frozenset({"H2"})
    # sync-only 轮 2: H3 到达, 仍无消费(旧语义此处 H2 被抹 —— 结构根因)
    client.torrents["H3"] = FakeTorrent(hash="H3", name="T3")
    store.apply_sync(api)
    assert store.pending_added_diff == frozenset({"H2", "H3"})
    # 消费 tick: 一次 take 全量取走, 两轮事件零丢失
    assert store.take_added_diff() == frozenset({"H2", "H3"})
    assert store.pending_added_diff == frozenset()


def test_store_apply_sync_full_prunes_context_missing():
    """rid 失效 -> full_update: 响应未出现的旧种子视为删除(幽灵条目不残留)"""
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)
    store.by_hash["GHOST"] = TorrentRecord(hash="GHOST")  # 模拟本地与服务端失同步

    store.rid = 999  # 与服务端 rid 不匹配 -> full_update
    added, removed = store.apply_sync(api)

    assert store.need_validate is True
    assert "GHOST" in removed and store.get("GHOST") is None
    assert set(store.by_hash) == {"H1"}
    assert added == []


def test_store_remove_then_restore_pending():
    """remove_torrent 登记待报删除(供分组清理/事件); restore_torrent 撤销登记(跳检重加)"""
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)

    rec = store.get("H1")
    store.remove_torrent("H1")
    assert store.get("H1") is None
    added, removed = store.apply_sync(api)  # qB 已无该种子 -> 双路去重后只报一次
    assert removed == ["H1"] and added == []

    store.restore_torrent(rec)  # 跳检重加: 撤销待报登记
    added, removed = store.apply_sync(api)
    assert added == [] and removed == []


def test_store_reset_sync():
    """reset_sync: 清同步态与变化集(重连/热重载后旧 rid 失效)"""
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)
    store.apply_sync(_api(client, store))
    assert store.rid != 0

    store.reset_sync()
    assert store.rid == 0
    assert store.need_validate is True
    assert store.validate_sample is None
    assert store.delta_fields == {} and store.state_changed == [] and store.dirty_groups == set()


def test_store_update_state_snapshot_from_by_hash():
    """状态快照由 by_hash 派生(缓存枚举); !只反映**同步应用结果** —— 自有写方法不改 state

    A 系 26-10-13-0540 S1 起 `update_torrent_fields` 无 `state=` 形参(合成回写整段删除):
    自家停/起的 state 只经下一轮真实 delta 进快照。本守阵钉住两侧契约:
    1. 同步落地 -> 快照跟随; 2. 客户端侧照常翻暂停轴 -> 同轮快照**不动**, 须等下一轮同步。
    """
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", state="stalledUP")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)

    store.update_state_snapshot()
    assert store.state_snapshot["H1"].is_uploading

    # 自有停种: 客户端真值翻为暂停(替身 P3), 但快照无回写 -> 同轮不动
    client.torrents_stop(["H1"])
    store.update_state_snapshot()
    assert store.state_snapshot["H1"].is_uploading, "A 系: 自有动作不在同轮进快照"

    # 下一轮同步: 真值进快照
    store.apply_sync(api)
    store.update_state_snapshot()
    assert store.state_snapshot["H1"].is_stopped, "下一轮同步落真值"


# ---------- 自有写登记 own_writes(A 系 26-10-13-0540 S2: deferral 判据源) ----------


def test_own_writes_evicted_on_state_sync():
    """守阵(A 系 S2): 自有写登记在「同步应用到该 hash 新 state」时逐出 —— deferral 解除路径 1

    红验: 去掉 _apply 里 `if "state" in changed` 分支的 own_writes.pop -> 状态回流后登记残留, 断言红。
    """
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", state="stalledDL")
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)

    store.note_own_write("H1")
    assert store.own_write_pending("H1") is True, "登记后判据为真"

    store.apply_sync(api)  # 状态未变 -> 不逐出(保守: 仍视为未回流)
    assert store.own_write_pending("H1") is True, "状态未变不应逐出"

    client.torrents["H1"].state = "pausedDL"
    store.apply_sync(api)  # 状态真变化 -> 应用即逐出
    assert "H1" not in store.own_writes, "应用到新 state 应逐出登记"
    assert store.own_write_pending("H1") is False


def test_own_writes_ttl_bounded():
    """守阵(A 系 S2 D2): own_writes 永不逐出时由 TTL 兜底丢弃(判据恢复 False) —— 防任务饿死

    红验: 去掉 own_write_pending 里的 `_evict_expired_own_writes()` 调用 -> 超期登记永不清,
    判据恒真, `own_write_pending("H1") is False` 断言红。
    """
    store = TorrentStore()
    store.note_own_write("H1")
    assert store.own_write_pending("H1") is True
    # 模拟「命令下发后 qB 永不回流该 hash 的新 state」-> 登记超期未逐出
    store.own_writes["H1"] = time.monotonic() - 999.0
    assert store.own_write_pending("H1") is False, "TTL 兜底应丢弃超期登记(不依赖 qB 前进)"
    assert "H1" not in store.own_writes


def test_own_writes_group_judgement():
    """守阵(A 系 S2): deferral 判据含**组维度** —— 同组任一成员在 own_writes 即让位

    组级闸门(G6 / 决策链 1)读的是「组内状态」, 故同组任一成员刚被自有停/起时, 该组判定
    同样建立在陈旧快照上。红验: 去掉 own_write_pending 的组分支 -> `HC` 断言红。
    """
    store = TorrentStore()
    store.refresh([FakeTorrent(hash="HD"), FakeTorrent(hash="HC"), FakeTorrent(hash="HX")])
    store.groups["K"] = ["HD", "HC"]
    store.member_to_key["HD"] = "K"
    store.member_to_key["HC"] = "K"

    store.note_own_write("HD")
    assert store.own_write_pending("HD") is True, "自身命中"
    assert store.own_write_pending("HC") is True, "同组成员 -> 组级判定命中"
    assert store.own_write_pending("HX") is False, "非同组不受影响"
    assert store.own_write_pending("HNONE") is False, "未归组不受影响"


def test_own_writes_not_persisted():
    """守阵(A 系 S2 静态): own_writes 纯内存态, 不落盘(state.json 顶层无相关键)

    红验: 把 own_writes 绑进 state.data(如 StateService 收编) -> 断言红。
    """
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        mgr.store.note_own_write("H1")
        assert mgr.store.own_writes, "内存态已登记"
        assert "own_writes" not in mgr.state, "纯内存态不得进 state.json 落盘载荷"


# 白名单: 允许出现 `.state =` 的非种子记录赋值点(每条必须带理由, 空理由即红)
_STATE_WRITE_WHITELIST = {
    "src/auto_qb/core/qbmanager.py": "ctx.state / self.state —— 状态服务句柄, 不是种子记录",
    "src/auto_qb/core/taskqueue.py": "Task.state —— 任务状态机(PENDING/RUNNING)",
}

# `apply_delta` 是同步的应用入口, 只允许出现在「记录类自身」与「同步应用点」两个文件:
# 历史漏网正是 ops_mod 的 `tor.apply_delta(live[0])`(issue 26-10-21-2232 的实例),
# 它绕过了 .state= 三条判据, 只有按「调用点白名单」才能拦住。
_APPLY_DELTA_ALLOWED = {
    "src/auto_qb/torrents/store.py": "同步应用点(_apply)",
    "src/auto_qb/torrents/record.py": "记录类自身(定义 + from_torrent)",
}


def _state_write_sites(source: str) -> list:
    """扫描一段源码里的「合成 state 写点」-> [(行号, 形态)]

    用 AST 而非正则: 正则会把 docstring 里的 `source.state="stale"` 当成写点(实测
    traffic_source/reader.py 就有一例), 也会漏掉多目标/换行的赋值。三条形态与 A 系 S1 守阵一一对应:
      1. `.state = ...`(属性赋值, 合成回写必然是给记录 state 赋值);
      2. `setattr(obj, "state", ...)`(等价的间接赋值);
      3. `update_torrent_fields(..., state=...)`(该形参已删, 残留即回写通道复活)。
    判据 4(调用点): `apply_delta(...)` 只允许出现在 store.py / record.py —— 历史漏网形态
    `tor.apply_delta(live[0])` 绕过前三条, 只有按调用点白名单才拦得住。
    """
    hits = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Attribute) and target.attr == "state":
                    hits.append((node.lineno, ast.unparse(target)))
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "setattr" and len(node.args) >= 2:
                name = node.args[1]
                if isinstance(name, ast.Constant) and name.value == "state":
                    hits.append((node.lineno, "setattr(..., 'state', ...)"))
            is_utf = (isinstance(func, ast.Attribute) and func.attr == "update_torrent_fields"
                     ) or (isinstance(func, ast.Name) and func.id == "update_torrent_fields")
            if is_utf and any(kw.arg == "state" for kw in node.keywords):
                hits.append((node.lineno, "update_torrent_fields(state=...)"))
    return hits


def _apply_delta_calls(source: str) -> list:
    """扫描 `apply_delta(...)` 调用 -> [(行号, 形态)]; 调用点白名单见 _APPLY_DELTA_ALLOWED"""
    hits = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (isinstance(func, ast.Attribute) and
            func.attr == "apply_delta") or (isinstance(func, ast.Name) and func.id == "apply_delta"):
            hits.append((node.lineno, ast.unparse(func)))
    return hits


def test_no_synthetic_state_write_site():
    """守阵(A 系 S3 S1 静态 + 26-10-21-2323 S1 扩容): **全库**无合成 state 写点

    扫描面从 qbapi.py / store.py 扩到 src/auto_qb/**: A 系计划的验收口径写的是「全库」, 旧守阵
    只扫两个文件 —— ops_mod.py 里的直查回写因此漏网两天(issue 26-10-21-2232)。
    白名单只放非种子记录的 `.state` 赋值点, 每条必须带理由且文件必须存在(死条目即红)。
    """
    root = Path(__file__).resolve().parents[2]
    offenders = {}
    for path in sorted((root / "src/auto_qb").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel in _STATE_WRITE_WHITELIST:
            continue
        source = path.read_text(encoding="utf-8")
        sites = _state_write_sites(source)
        if rel not in _APPLY_DELTA_ALLOWED:
            sites = sites + [(ln, f"{what}()") for ln, what in _apply_delta_calls(source)]
        if sites:
            offenders[rel] = sites
    assert not offenders, f"合成 state 写点(全库扫描): {offenders}"
    for rel, reason in list(_STATE_WRITE_WHITELIST.items()) + list(_APPLY_DELTA_ALLOWED.items()):
        assert reason.strip(), f"白名单条目必须带理由: {rel}"
        assert (root / rel).exists(), f"白名单条目已失效(文件不存在): {rel}"


def test_state_write_scanner_detects_synthetic_writes():
    """红验(26-10-21-2323 S1): 三种合成写形态各自可检出 —— 守阵的能力不靠「恰好没有」

    反向: docstring/注释里的同形文本不算写点(纯正则方案会在 traffic_source/reader.py 假红)。
    """
    samples = {
        "attr": "def f(rec, v):\n    rec.state = v\n",
        "setattr": "def f(rec, v):\n    setattr(rec, 'state', v)\n",
        "update_torrent_fields": "def f(store, h, v):\n    store.update_torrent_fields(h, state=v)\n",
    }
    for name, src in samples.items():
        assert _state_write_sites(src), f"{name} 形态未被检出"
    # 判据 4: apply_delta 调用(历史漏网形态 —— 它绕过了前三条)
    assert _apply_delta_calls("def f(tor, live):\n    tor.apply_delta(live[0])\n"), "apply_delta 调用未被检出"
    assert not _state_write_sites('def f(x):\n    """说明: 落 x.state="stale" 标记"""\n'), "docstring 同形文本不应命中"


def test_value_layer_truth_only_via_sync():
    """守阵(A 系 S3 V1 值层): 停/起动作后快照 state 逐字不变; 下一轮同步后 == 替身真值(含非四值枚举)

    红验: 残留任一一处合成写回(如还原 _sync_paused_state) -> 「动作后快照逐字不变」红。
    """
    client = FakeClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", state="stalledDL", progress=0.5)
    store = TorrentStore(client)
    api = _api(client, store)
    store.apply_sync(api)
    before = store.by_hash["H1"].state
    assert before == "stalledDL", "前置: 同步落入真值"

    api.torrents_stop("H1")
    assert client.torrents["H1"].state == "pausedDL", "替身侧真值已翻(模拟 qB 缓存前进)"
    assert store.by_hash["H1"].state == before, "动作后快照逐字不变(无合成回写)"
    assert store.by_hash["H1"].state_enum.is_stopped is False, "同 tick 读到的是旧值(不新鲜, 已知代价)"

    store.apply_sync(api)
    assert store.by_hash["H1"].state == "pausedDL", "下一轮同步落真值"
    assert store.by_hash["H1"].state_enum.is_stopped is True

    # 真值为非四值枚举时同样原样落(合成回写只写得出四值, 会压平)
    client.torrents["H1"].state = "checkingUP"
    store.apply_sync(api)
    assert store.by_hash["H1"].state == "checkingUP", "非四值真值应原样落"
    assert store.by_hash["H1"].state_enum.is_checking is True


def test_state_domain_not_flattened():
    """守阵(A 系 S3 V2 值域): 快照可持有 queued*/forced*/checking*/moving/missingFiles

    原合成回写只能写出 pausedUP/pausedDL/stalledUP/stalledDL 四值 —— 四值之外的 qB 细分态
    一旦被回写覆盖即永久丢失(R1 值域压平)。A 系下 state 只由同步驱动 ⇒ 全值域可持有。
    红验: 注入四值压平逻辑(把非四值 state 归到最接近的四值) -> 断言红。
    """
    for s in ("queuedUP", "queuedDL", "forcedUP", "forcedDL", "checkingDL", "moving", "missingFiles"):
        client = FakeClient()
        client.torrents["H1"] = FakeTorrent(hash="H1", state=s)
        store = TorrentStore(client)
        store.apply_sync(_api(client, store))
        rec = store.by_hash["H1"]
        assert rec.state == s, f"真值应原样持有: {rec.state} != {s}"
        assert rec.state_enum is not TorrentState.UNKNOWN, f"{s} 应可解析(未被压平为未知态)"


# ---------- 降级与异常 ----------


def _capture_logger(name: str):
    """把指定模块 logger 输出捕获到 StringIO(避免 root handler 干扰)"""
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    lg = logging.getLogger(name)
    saved = (lg.level, list(lg.handlers), lg.propagate)
    lg.setLevel(logging.INFO)
    lg.handlers = [handler]
    lg.propagate = False
    return stream, lambda: (
        lg.setLevel(saved[0]), setattr(lg, "handlers", saved[1]), setattr(lg, "propagate", saved[2])
    )


def test_store_apply_sync_fallback_when_endpoint_unavailable():
    """sync 端点不可用(旧版 qB) -> 降级全量 torrents_info, 告警仅一次"""
    client = _NoSyncClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore(client)

    stream, restore = _capture_logger("auto_qb.torrents")
    try:
        added, removed = store.apply_sync(_api(client, store))
        assert added == ["H1"] and removed == []
        assert store.using_fallback is True
        assert store.need_validate is True
        assert store.rid == 0  # 降级路径保持 rid 归零
        # 样本保持旧语义: 首个非 dict 的原始种子对象(测试注入的 plain dict 不作样本)
        assert store.validate_sample is client.torrents["H1"]
        store.apply_sync(_api(client, store))  # 第二次降级不再重复告警
        assert stream.getvalue().count("降级") == 1
    finally:
        restore()


def test_store_apply_sync_unknown_error_resets_rid():
    """非"端点缺失"异常(网络等) -> rid 归零后原样上抛(由调用方兜底)"""
    class _BoomClient(FakeClient):
        def sync_maindata(self, rid=0, **kw):
            raise RuntimeError("network down")

    store = TorrentStore()
    store.rid = 42
    with pytest.raises(RuntimeError):
        store.apply_sync(_api(_BoomClient(), store))
    assert store.rid == 0  # 下轮强制全量


# ---------- QbManager 接线 ----------


def test_manager_refresh_uses_incremental_sync():
    """主循环刷新走 sync_maindata(增量); 第二轮无变化仍保持 store 正确"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        client = FakeClient()
        mgr.client = client
        client.torrents["H1"] = FakeTorrent(hash="H1", name="T1", state="stalledUP")

        mgr._refresh_torrents()
        assert client.sync_calls == 1
        rec = mgr.store.get("H1")
        assert rec is not None and rec.name == "T1"

        mgr._refresh_torrents()
        assert client.sync_calls == 2
        assert mgr.store.get("H1") is rec  # 记录对象跨轮保留


def test_manager_refresh_validate_gate():
    """版本兼容校验仅在全量轮放行(增量轮响应只含变化字段, 校验会误报)"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        client = FakeClient()
        mgr.client = client
        client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")

        mgr._refresh_torrents()
        assert mgr.store.need_validate is True  # 首轮全量
        assert mgr._schema_validated is True

        mgr._refresh_torrents()
        assert mgr.store.need_validate is False  # 增量轮不校验


def test_manager_delta_state_change_detected():
    """增量轮的状态变化可被 store 观测(state_changed 快照 + 状态快照更新)"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        client = FakeClient()
        mgr.client = client
        client.torrents["H1"] = FakeTorrent(hash="H1", name="T1", state="stalledUP")
        mgr._refresh_torrents()
        assert mgr.store.state_snapshot["H1"].is_uploading

        client.torrents["H1"].state = "pausedUP"  # 只改 state
        mgr._refresh_torrents()

        rec = mgr.store.get("H1")
        assert rec is not None and rec.state == "pausedUP"
        assert rec.state_enum.is_stopped
        assert [h for h, _ in mgr.store.state_changed] == ["H1"]  # 供分组/事件分派按变化集筛选
        assert mgr.store.state_snapshot["H1"].is_stopped


def test_manager_no_change_round_is_cheap():
    """无变化轮: 变化集为空(下游按变化集驱动的扫描全部早退)"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        client = FakeClient()
        mgr.client = client
        client.torrents["H1"] = FakeTorrent(hash="H1", name="T1", state="stalledUP")
        mgr._refresh_torrents()

        mgr._refresh_torrents()
        assert mgr.store.delta_fields == {}
        assert mgr.store.state_changed == []


def test_manager_conflict_recheck_incremental():
    """冲突检查只重算脏组: 无变化轮不登记(不扫描), 相关变化轮登记并在检查时消费复位"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        mgr.config.grouping.enabled = True
        client = FakeClient()
        mgr.client = client
        client.files_map["H1"] = [SimpleNamespace(name="a.mkv", size=100)]
        client.torrents["H1"] = FakeTorrent(hash="H1", state="stalledUP", save_path=r"R:\D")
        mgr._refresh_torrents()
        assert mgr.store.member_to_key["H1"] is not None  # 已归组

        mgr._refresh_torrents()  # 无变化轮: _check_download_conflicts 早退并清空
        assert mgr.store.dirty_groups == set()

        client.torrents["H1"].state = "downloading"  # 冲突相关字段变化
        mgr._refresh_torrents()
        assert mgr.store.dirty_groups == set()  # 已在检查时取出并复位


def test_manager_refresh_fallback_client():
    """无 sync 端点的客户端替身: 主循环整轮仍可用(降级全量)"""
    with tempfile.TemporaryDirectory() as td:
        mgr = make_manager(os.path.join(td, "state.json"))
        client = _NoSyncClient()
        mgr.client = client
        client.torrents["H1"] = FakeTorrent(hash="H1", name="T1", state="stalledUP")

        mgr._refresh_torrents()
        assert mgr.store.using_fallback is True
        assert mgr.store.get("H1") is not None
        assert mgr._schema_validated is True


# ---------- server_state 捕获(WEB /api/stats 数据源) ----------


def test_store_apply_sync_captures_server_state_full_and_delta():
    """server_state 捕获: 全量/增量响应都更新(合并为新 dict 后原子替换引用, Web 线程只读)"""
    client = FakeClient()
    store = TorrentStore()
    api = _api(client, store)
    client.server_state = {"dl_info_speed": 100, "dht_nodes": 3}
    store.apply_sync(api)
    assert store.server_state == {"dl_info_speed": 100, "dht_nodes": 3}
    # 增量轮(无种子变化)也带 server_state -> 更新
    client.server_state = {"dl_info_speed": 200, "dht_nodes": 5}
    store.apply_sync(api)
    assert store.server_state == {"dl_info_speed": 200, "dht_nodes": 5}


def test_store_apply_sync_server_state_partial_delta_keeps_previous():
    """增量轮 server_state 只带部分键 -> 与上一轮旧值合并, 未提及字段保留(FIX-04a)

    真机观察: 增量轮(rid>0)响应的 server_state 可能只含部分键, 整包替换会把上一轮的
    alltime_ul 等字段整批丢掉 -> /api/stats 统计窗口除累计流量外全部空值。
    """
    client = FakeClient()
    store = TorrentStore()
    api = _api(client, store)
    client.server_state = {"dl_info_speed": 100, "alltime_dl": 1000, "alltime_ul": 2000, "dht_nodes": 3}
    store.apply_sync(api)  # 全量轮: 键集完整
    assert store.server_state["alltime_ul"] == 2000

    client.server_state = {"alltime_ul": 2500}  # 增量轮: 只带部分键(缺 alltime_dl/dht_nodes)
    store.apply_sync(api)
    assert store.server_state == {"dl_info_speed": 100, "alltime_dl": 1000, "alltime_ul": 2500, "dht_nodes": 3}


def test_store_apply_sync_server_state_first_round_partial():
    """首次响应即只带部分 server_state(无旧值可合并) -> 结果仅含所给键"""
    client = FakeClient()
    store = TorrentStore()
    client.server_state = {"alltime_ul": 42}
    store.apply_sync(_api(client, store))
    assert store.server_state == {"alltime_ul": 42}


def test_store_apply_sync_server_state_missing_keeps_previous():
    """响应缺失 server_state(老版本/异常替身): 保留上次已知值, 不误清"""
    client = FakeClient()
    store = TorrentStore()
    api = _api(client, store)
    client.server_state = {"dht_nodes": 7}
    store.apply_sync(api)
    client.server_state = None  # 下一轮响应不再附带
    store.apply_sync(api)
    assert store.server_state == {"dht_nodes": 7}


# ---------- 速率键新鲜度追踪(plan 26-10-15-0829 P3; 26-10-16 per-key 语义修订) ----------
#
# 判据(qB sync/maindata 增量轮逐键 diff, src/webui/api/synccontroller.cpp):
#   已收到过的键在增量轮缺席 = 值未变 = 合并旧值即当前值 -> 不计无读数;
#   全量轮快照缺速率键 / 该键从未收到过 -> 无读数, 连续 N 轮告警一次(恢复前节流)。


def _force_full_round(store: TorrentStore) -> None:
    """制造下一轮全量(rid 归零): qB 重启 / 本侧未知异常后的形态"""
    store.rid = 0


def test_store_rate_keys_absent_rounds_warn_once():
    """速率键连续 N 轮无读数(从未上报) -> 恰一次 WARNING; 合并语义不受影响"""
    client = FakeClient()
    store = TorrentStore()
    api = _api(client, store)
    client.server_state = {"alltime_ul": 100}  # 首轮全量即无速率键: 全量快照缺键
    store.apply_sync(api)
    with capture_logs("auto_qb.torrents.store", level=logging.WARNING) as cap:
        for _ in range(_RATE_FRESH_WARN_ROUNDS + 2):  # 增量轮继续无速率键: 从未收到 -> 无读数
            client.server_state = {"alltime_ul": 200}
            store.apply_sync(api)
    warns = [r.getMessage() for r in cap.records if "速率键" in r.getMessage()]
    assert len(warns) == 1, warns
    assert f"连续 {_RATE_FRESH_WARN_ROUNDS} 轮" in warns[0]  # 首次告警 = 达到阈值的当轮
    assert "从未上报 dl_info_speed,up_info_speed" in warns[0]
    assert "dl=None" in warns[0] and "up=None" in warns[0]  # 从未收到: 合并读数为空
    assert store._rate_absent_streak == 6  # 1(全量缺键)+5(增量从未收到); 节流后继续计数


def test_store_rate_keys_full_snapshot_missing_warns_keeps_merged():
    """全量轮快照缺速率键(rid 反复失效形态) -> 计数告警; 合并仍保留旧值(FIX-04a)"""
    client = FakeClient()
    store = TorrentStore()
    api = _api(client, store)
    client.server_state = {"dl_info_speed": 100, "up_info_speed": 50, "dht_nodes": 3}
    store.apply_sync(api)  # 全量轮: 键集完整(基线)
    with capture_logs("auto_qb.torrents.store", level=logging.WARNING) as cap:
        for _ in range(_RATE_FRESH_WARN_ROUNDS):  # 连续全量轮缺速率键(每次 rid 归零)
            _force_full_round(store)
            client.server_state = {"alltime_ul": 2500}
            store.apply_sync(api)
    assert store.server_state["dl_info_speed"] == 100  # 合并行为不变: 缺席保留旧值
    assert store.server_state["up_info_speed"] == 50
    warns = [r.getMessage() for r in cap.records if "速率键" in r.getMessage()]
    assert len(warns) == 1, warns
    assert "全量快照缺 dl_info_speed,up_info_speed" in warns[0]
    assert "dl=100" in warns[0] and "up=50" in warns[0]  # 告警携带当前合并读数


def test_store_rate_keys_pure_seeding_no_warning():
    """回归(误报根因): 纯做种稳态 dl_info_speed 恒 0 长期缺席 -> 不告警(值未变非陈旧)

    26-10-15 P3 原判据「两键同现」下, 每进程启动后第 3 个增量轮必误报一条;
    per-key 语义: dl 键已收过(值 0), 增量轮缺席 = 值未变, up 键随变化持续上报。
    """
    client = FakeClient()
    store = TorrentStore()
    api = _api(client, store)
    client.server_state = {"dl_info_speed": 0, "up_info_speed": 538951, "dht_nodes": 3}
    store.apply_sync(api)  # 启动全量轮: 两键齐报(基线)
    with capture_logs("auto_qb.torrents.store", level=logging.WARNING) as cap:
        for i in range(12):  # 增量轮: 仅 up 变化上报, dl 恒 0 全程缺席
            client.server_state = {"up_info_speed": 500000 + i * 1000}
            store.apply_sync(api)
    assert not [r for r in cap.records if "速率键" in r.getMessage()]
    assert store._rate_absent_streak == 0
    assert store.server_state["dl_info_speed"] == 0  # 合并读数保持真值


def test_store_rate_keys_missing_server_state_after_seen_no_warning():
    """回归: 已收过的键 + 增量轮整包缺 server_state(两键值均未变) -> 不告警; 合并保留旧值"""
    client = FakeClient()
    store = TorrentStore()
    api = _api(client, store)
    client.server_state = {"dl_info_speed": 100, "up_info_speed": 50}
    store.apply_sync(api)
    with capture_logs("auto_qb.torrents.store", level=logging.WARNING) as cap:
        for _ in range(_RATE_FRESH_WARN_ROUNDS * 2):
            client.server_state = None  # 无任何键变化: qB 整键缺席 server_state
            store.apply_sync(api)
    assert not [r for r in cap.records if "速率键" in r.getMessage()]
    assert store._rate_absent_streak == 0
    assert store.server_state == {"dl_info_speed": 100, "up_info_speed": 50}


def test_store_rate_keys_streak_resets_on_report_then_warns_again():
    """未达阈值时键恢复上报 -> 计数复位; 新一段无读数(全量缺键)重新计数再告警一次"""
    client = FakeClient()
    store = TorrentStore()
    api = _api(client, store)
    client.server_state = {"alltime_ul": 100}  # 首轮全量即缺速率键: 无读数 1 轮(未达阈值)
    store.apply_sync(api)
    with capture_logs("auto_qb.torrents.store", level=logging.WARNING) as cap:
        client.server_state = {"dl_info_speed": 100, "up_info_speed": 50}  # 恢复上报
        _force_full_round(store)
        store.apply_sync(api)
        assert store._rate_absent_streak == 0  # 恢复轮复位计数(无读数段不跨恢复残留)
        assert store._rate_stale_warned is False
        for _ in range(_RATE_FRESH_WARN_ROUNDS):  # 新一段全量缺键达阈值
            _force_full_round(store)
            client.server_state = {"alltime_ul": 200}
            store.apply_sync(api)
    warns = [r.getMessage() for r in cap.records if "速率键" in r.getMessage()]
    assert len(warns) == 1, warns  # 第二段只告警一次
    assert store.server_state["dl_info_speed"] == 100  # 恢复轮的合并读数已被看见


def test_store_rate_key_threshold_frozen():
    """阈值常量钉值(test_v4_seam_constants_frozen 同族): 调整须显式改本断言并重审节流面"""
    assert _RATE_FRESH_WARN_ROUNDS == 3


def test_store_reset_sync_clears_rate_freshness():
    """reset_sync 清新鲜度追踪(重连后下轮全量, 无读数段不跨重连残留)"""
    client = FakeClient()
    store = TorrentStore()
    api = _api(client, store)
    client.server_state = {"alltime_ul": 1}  # 首轮全量缺速率键: 无读数
    store.apply_sync(api)
    client.server_state = {"alltime_ul": 2}  # 增量轮仍无速率键: 从未收到 -> 无读数
    store.apply_sync(api)
    assert store._rate_absent_streak == 2  # 前置: 两轮无读数已计数
    store.reset_sync()
    assert store._rate_absent_streak == 0
    assert store._rate_stale_warned is False


def test_store_apply_sync_fallback_clears_server_state():
    """降级全量(torrents_info)无 server_state 可言 -> 置 None(前端空态渲染)"""
    client = _NoSyncClient()
    client.torrents["H1"] = FakeTorrent(hash="H1", name="T1")
    store = TorrentStore()
    store.server_state = {"stale": True}
    store.apply_sync(_api(client, store))
    assert store.server_state is None


def test_store_apply_sync_server_state_after_fallback_merges_from_empty():
    """降级全量置 None 后恢复 sync: 合并基线从零开始, 降级前的旧键不残留"""
    client = FakeClient()
    store = TorrentStore()
    api = _api(client, store)
    client.server_state = {"alltime_dl": 1, "alltime_ul": 2}
    store.apply_sync(api)

    store.apply_sync(_api(_NoSyncClient(), store))  # 降级一轮: server_state 置 None
    assert store.server_state is None

    client.server_state = {"alltime_ul": 3}  # 恢复轮(rid=0 -> 全量)只回部分键
    store.apply_sync(api)
    assert store.server_state == {"alltime_ul": 3}  # 降级前的 alltime_dl 不残留


def test_apply_delta_quantizes_eta_time_active_last_activity():
    """eta/time_active/last_activity 按分钟量化(与展示精度一致); 负数哨兵(-1)不量化"""
    rec = TorrentRecord(hash="H1")
    # 同一分钟桶内: 不计入变化(避免活跃种子每轮置脏)
    assert rec.apply_delta({"eta": 8640030, "time_active": 30, "last_activity": -1}) == frozenset()
    # 跨桶: 计入变化
    assert rec.apply_delta({"eta": 8640060, "time_active": 120}) == {"eta", "time_active"}
    assert rec.eta == 8640060 and rec.time_active == 120
    # 负数哨兵: 保持 -1(从未)原值, 不被地板除破坏
    assert rec.last_activity == -1
    assert rec.apply_delta({"last_activity": 1700000030}) == {"last_activity"}
    assert rec.last_activity == 1700000030
