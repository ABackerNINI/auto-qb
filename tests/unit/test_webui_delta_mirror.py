"""test_webui_delta_mirror 测试计划: WebUI 增量同步镜子测试(plan 26-10-07-0414 S5)

镜子不变量(§02 总纲): 任意操作序列下「从 rid0 逐轮吃 delta 合并(B 通道)」≡「每轮全量快照
(A 通道)」。A 通道 = 每轮 ensure_state(rid=0) 拿全量四数组; B 通道 = S4 前端合并
(polling.js applyStateRows)的 Python 复刻 —— delta 轮行级 upsert(叠加/追加, plan
26-12-05-0050 §04 S3)+ removed 剔除, full 轮(payload.full 非 False, 含未协商形状)清空重放
(R6); 行内容 JSON 深拷贝
落袋(前端持有自有副本的语义)。每轮断言 B ≡ A: 按行键集合 + 行内容逐字段, 不比数组顺序
(S4 顺序安全事实)。S4b/D10 起 singles 边界载荷只回 hash 引用, A/B 两侧都按同拍 torrents
反查物化出独立拷贝后比较(不变量 12), 组内 members 与未归组 singles 两份派生拷贝同列。

## 测试计划(每个测试函数一条; S5a = M1-M5 + 无键 dirty 源, S5b = M6-M9 + fuzz)
- test_m1_same_torrent_two_beats_unconfirmed_middle: M1(避坑#1, #24845 形态键级回归) —— 同一种子
  连续两拍变化、中间响应未被确认(门控跳拍): 两代键集都进窗口, B 合并后行内容 = 两拍叠加的
  最新真值 ≡ A(R1 值回放不取陈旧代)
- test_m2_two_clients_reduce_own_window: M2(避坑#2) —— rid1 与 rid5 两个客户端各自归约各自的
  窗口, 各自合并结果都 ≡ A(时间线全局一份, 多客户端不互踩退化全量)
- test_m3_quantum_boundary_beat_invisible: M3(避坑#4) —— last_activity 在 _VIEW_QUANTUM(60s)
  桶内跳动: apply_delta 量化判定不记变化 -> 不置脏不落代(对照: 跨桶跳动正常产生增量代, 行
  内容为量化值); 活跃速度字段(dlspeed)不量化属预期真脏, 不在本用例范围
- test_m4_same_tick_add_remove_and_pending_removed_overlap: M4(避坑#7) —— 待报删除(_pending_removed)
  与增量 removed 重叠去重, 响应恰一次; 同一 hash 同拍 patch+removed 时 patch 赢(26-10-11-2045
  防御), 行保留按 upsert 下发(修复前经 R5 交叉抵消成「谁也没说」, store 行被 pop 而镜像保持旧态)
- test_m5_hr_revision_wave_yields_full: M5(02 笔记 2.5.3) —— HR revision 波次只触全量重建做差,
  落代 full 恒 False + 字段级补丁(delta/removed 恒在); 下一拍 revision 未再变 -> 恢复行级增量
- test_unkeyed_command_source_yields_full: 无键 dirty 源(R11 缺口, S3 观察) —— 命令自写字段
  (update_torrent_fields)/reset_runtime(索引保留, 计划 26-11-03-2223 D1=B) 只置 view_changed
  无行键, 走全量重建逐字段做差后落代仍 full=False + 稀疏补丁(修复前为「空键集且 full=False」,
  delta 客户端漏变更); 另以真实 _leave_group 解散组覆盖 row_key_unresolvable(不靠清空索引伪造);
  对照: store 驱动常规轮不受影响照常行级增量
- test_m6_restart_ver_seeding_old_rid_full: M6 —— 进程重启 ver 时间播种(runtime.py:137-138,
  不回落): 时间线/累积器归零, 旧客户端 rid 窗外 -> 全量(R10); 对照: 重启后新一轮增量照常
- test_m7_window_slide_out_and_rid_ahead_full: M7 —— 窗口滑出(窗口常量+1 代未消费, maxlen
  把客户端所在代挤出; S6/D21 常量 300)与 rid>ver(时钟倒挂)都退化全量(R3/R10), 全量重放补齐后 ≡ A
- test_s6_switch_back_within_window_delta_then_slide_out_full: S6/D11 验收 —— 两个视图各持
  自己游标交替请求仍在窗口内走增量(逐拍断言 full=false 且响应无全量数组), 滑出 300 代窗口后
  两视图都回全量(full=true 且无 delta/removed)
- test_m8_show_view_delta_enabled_matrix: M8(S9b 改写) —— show 视图已启用增量(S9 前恒 full 的
  启用矩阵翻开): 归约命中(delta.shows 回剧行字段级稀疏补丁 + 连带 groups/singles/torrents 成员索引桶,
  P-02 二期后索引源 = singles ∪ torrents), B ≡ A;
  缺省(四数组)/未知 view 值仍恒全量(无视图上下文可裁剪, 保守默认)
- test_m9_gate_skipped_rounds_end_to_end: M9 —— 门控跳拍累积(R4)端到端镜子版: 三拍中后两拍
  未被消费, 键集并入下一代不丢; 恢复消费后一轮增量拿齐全部三拍变化, B ≡ A
- test_s1_drain_replay_unchanged_rows_not_resent: S1 排空回放守阵(plan 26-12-05-0050 §02 排空回放
  实验 / §04 S1) —— 按生产节拍「qB 补丁 -> 同步线 flush -> 客户端取走 -> 任务线 flush」回放 5
  轮: 无新应用轮那一拍 delta_fields 残值不得再并入下一代; 种子各配独立组键与可解析剧名,
  torrent/group/show 三客户端每轮 delta 恰只含本轮变化行, 未变化行重发为零; 任务线 flush 后
  三桶 _delta_pending 全空(门被窄化到只挡 torrent 桶即红)
- test_s1_identity_gate_same_hash_same_field_two_beats: S1 身份门方向守阵(F2) —— 同一 hash 连续
  两拍只改 dlspeed(字段名集相同、delta_fields 内容相等但对象换代): 第二拍必须仍落代且 delta
  含 H1 第二拍值, B ≡ A; 门若从 is 改成 == 则第二拍被静默漏排(本用例转红)
- test_m10_member_migration_rows_follow_key_change: M10(S9b 边界1) —— 成员 name 改名 -> 剧键迁移:
  多成员剧的旧剧行**重建**为减员内容(直剔会漏行)+ 新剧行 upsert; 单成员剧旧剧行 removed +
  新剧行 upsert; 每轮 B ≡ A
- test_m11_season_gaps_recomputed_whole_season: M11(S9b 边界2) —— 同剧某集变化 -> 该 (剧,季)
  covered/gaps 整季重算: 补齐缺集清空 gaps, 成员删除(组键可解析, 行级 removed -> 剧行重建)
  缺集重现; 每轮 B ≡ A
- test_m12_show_name_mode_rescanned_locally: M12(S9b 边界3) —— 同剧成员标题变化 -> 展示名(众数)
  按当前成员集局部重扫: 新成员加入使频次反超时展示名翻转, 整行 upsert 携带新 name; B ≡ A
- test_fuzz_random_operation_sequence: fuzz —— 固定种子(random.Random(20261007))随机操作序列
  N=220 轮, 操作池覆盖 增/删/改(量化边界+真脏字段)/同拍增删/独成员组删除(S6 补: 组行重建
  为空转 removed)/门控跳拍/命令无键源/HR 波次, torrent/group/show 三客户端每轮断言 B ≡ A;
  P-02 二期(hash 引用式, 26-11-11-0630 S1b)起每轮追加组行 hash 形状不变量(group/show 两
  视图): members 为 hash 字符串数组且逐个可由已积累成员索引(singles ∪ torrents)解析 ——
  memberByHash 拼装前置, count 与 members 同长
- test_fuzz_monster_group_member_jitter_hash_shape: monster-group 显式 fuzz(26-11-11-0630
  §04 S1 验收) —— 单组 200 成员 + 3 成员小组多轮真脏抖动: delta 轮组行带字段级稀疏补丁 +
  hash 串成员数组(count/聚合和随抖动现算, 同轮 delta.torrents 只背被抖成员, 其余成员 hash
  经已积累索引解析), 未进代的组行由成员 hash 反查重物化; 多脏组 + 无键命令源折叠走全量重建
  做差(full 仍 False)形状同款, 成员 hash 逐个可在同一响应 torrents 平铺数组解析
- test_s3_sparse_patch_overlay_and_derived_members: S3 前端合并缝(plan 26-12-05-0050 §04 S3)
  —— DeltaClient 叠加语义(稀疏补丁未带来的键继承旧行, 整行到来逐项等价)+ 每轮 Mirror
  members 派生拷贝比较; 含成员补丁不带组行补丁的合成注入: B 派生拷贝与当拍成员行逐字段一致
- test_s3_js_materialization_coupled_to_python_mirror: JS 物化守阵 —— 把真跑 polling.js 得到的
  vm.groups[].members 与 DeltaClient 缓存的派生拷贝状态逐轮比对; 前端漏掉 _materializeGroupRows
  / _rematerializeGroupRows 时转红(镜子 B ≡ A 单靠 Python helper 现算是假绿, 由本用例兜底)
- test_s3_real_payload_js_rows_coupled_to_python_mirror: 真实 /api/state 字段级载荷 -> polling.js 探针
  —— 逐轮比较 JS 全量行状态(torrents/singles 物化行/groups 非成员字段/shows.list)与 A 快照,
  不只 members; 字段补丁叠加/剔除/重物化任一处出错即转红
- test_s4b_singles_hash_ref_derived_copy_mirror: S4b/D10 边界守阵 —— 全量拍 singles 是 hash
  数组、增量拍 delta.singles 是 hash 数组; 未归组种子补丁只走 torrents 桶, Mirror 的
  singles 派生拷贝随补丁重物化后与 A 全量物化值逐字段相等, JS 实跑同步比对
- test_s4b_flat_only_field_patch_rematerializes_derived_singles: F1 修后守阵 —— 平铺专属字段
  (total_size/content_path, 只在 _seed_view 不在 _member_view)变化只落 delta.torrents、
  不落 delta.singles, 镜子 derived_singles 仍按 member_hashes 命中既有 hash 重物化(与
  polling.js singlesRemat 判据对齐); B ≡ A 且 JS 实跑产物同值, 重物化条件回退成
  「仅 singles_add/rm」即红
- test_s7_torrent_view_single_hash_seam_across_group_delete: S7a 接缝守阵 —— view=torrent 的全量/
  增量都带 singles hash 引用; H 归组 -> 删除 -> 再增一路, 服务端 removed.singles /
  delta.singles 与 A 全量物化一致, 镜子 derived_singles 与真跑 polling.js 的 this.singles
  同拍剔除/补回, 派生拷贝仍从 torrents 经 memberByHash 物化
- test_s7_unrecognized_delta_seam_closed_in_js_and_mirror: S7b 接缝闭合守阵 —— 服务端整份
  delta.unrecognized 到 polling.js 与 DeltaClient 都被消费, JS/镜子同拍与 A 全量列表一致;
  删掉任一侧消费即红
- test_s7_show_page_unrecognized_delta_matches_server_full: 原 xfail 翻转后的正式守阵 —— show 页
  增量后未识别列表与服务端全量逐项一致, 不再有 strict xfail 提醒
### S4c 无净变化不发布(plan 26-12-05-0050 §04 / D9)
- test_s4c_noop_round_mirror_stays_equivalent: 非展示字段变化轮零发布 —— Mirror.publish 回 None 而非上一代条目; 两客户端 rid 不前进、B 不消费空代仍 ≡ A; 零发布响应连同真变化代喂 polling.js 真 refresh 探针, 逐轮比 JS 行状态/lastRid 与 A 快照及 Python DeltaClient(前端零轮误复用旧代/误前进 rid 即红)
"""
import itertools
import json
import os
import random
import shutil
import subprocess
import time
from types import SimpleNamespace

import pytest

from auto_qb.core.qbapi import QbApi
from auto_qb.infra.clock import SYSTEM_CLOCK
from auto_qb.infra.utils import group_key_fingerprint
from auto_qb.torrents import REQUIRED_TORRENT_FIELDS, TorrentStore
from auto_qb.webui import WebUIRuntime
from auto_qb.webui.runtime_common import _DELTA_TIMELINE_MAX
from auto_qb.webui.views import WebviewMixin

from helpers import FakeClient, FakeTorrent

from webui_helpers import STATIC_ROOT, bundle_file, make_store

# ---------- 替身与驱动(范式同 test_webui_delta/test_sync) ----------


class _ViewHost(WebviewMixin):
    """views 构建器真跑的最小宿主(纯读 store/web, 见 test_webui_delta 同款)"""
    def __init__(self, store):
        self.store = store
        self.web = None  # _delta_runtime 里回填
        self.client = None
        self._clock = SYSTEM_CLOCK  # refresh_tracker_health 的取时点(views 走宿主 _clock, D8)

    def wake(self):  # _build_shows_view 的 post_command 路径兜底(本文件用例不会触发)
        pass


def _make_named_store(spec: dict, state: str = "stalledUP") -> TorrentStore:
    """真实 TorrentStore 装库(自定义命名版, M10-M12 同剧多成员/异写标题用), 清快照口径同
    webui_helpers.make_store"""
    client = FakeClient()
    for h, name in spec.items():
        client.torrents[h] = FakeTorrent(hash=h, name=name, state=state)
    store = TorrentStore(client)
    store.apply_sync(QbApi(client, store))
    store.last_added = []
    store.last_removed = []
    store.delta_fields = {}
    store.consume_view_changed()
    return store


def _delta_runtime(store) -> WebUIRuntime:
    host = _ViewHost(store)
    rt = WebUIRuntime(host)
    host.web = rt
    rt.touch()  # Web 活跃: 门控放行(is_active 依赖 last_seen 心跳)
    return rt


def _beat(store, hash_: str, **fields):
    """真机节拍的一拍: 改 qB 侧种子字段 -> 增量 sync 一轮(store._apply 真跑推导 delta_fields)"""
    tor = store.client.torrents[hash_]
    for k, v in fields.items():
        setattr(tor, k, v)
    return store.apply_sync(QbApi(store.client, store))


# ---------- 双通道断言器 ----------

_ROW_KEYS = {"torrents": "hash", "singles": "hash", "groups": "key", "shows": "key"}

# 每个视图的增量/全量响应实际携带的数组键(与服务端 VIEW_ARRAYS 同款裁剪;
# P-02 二期后 group/show 连带 torrents: 组行 members 已改 hash 引用, memberByHash
# 索引源 = singles ∪ torrents)
_VIEW_ARRAYS = {
    # S7a: 种子页也收 singles hash 引用, 否则归组/删除代无 removed.singles 可消费。
    "torrent": ("torrents", "singles"),
    "group": ("groups", "singles", "torrents"),
    "show": ("shows", "groups", "singles", "torrents"),
}


def _json_copy(row):
    return json.loads(json.dumps(row, ensure_ascii=False))


def _hash_of_ref(ref) -> str | None:
    """singles 引用归一: S4b 载荷是字符串 hash, 兼容带 hash 的行对象。"""
    if isinstance(ref, str):
        return ref
    if isinstance(ref, dict) and isinstance(ref.get("hash"), str):
        return ref["hash"]
    return None


def _derive_singles(rows_by_bucket: dict, payload: dict | None = None) -> dict:
    """polling.js _materializeSingles 同口径: hash 引用从同拍 torrents 反查, 产出独立拷贝。

    A 侧全量载荷的 singles 是 hash 数组; B 侧 DeltaClient.rows["singles"] 已是物化行字典。
    索引源优先本轮载荷 torrents, 再本地累计 torrents, 最后兼容对象形 singles 行; 缺项留
    {"hash": h} 占位, 不把字符串当行对象比较。
    """
    # A 侧传进来的是全量载荷(数组面), B 侧传进来的是 DeltaClient.rows(字典面); 按键面自判。
    if payload is None and isinstance(rows_by_bucket.get("torrents"), list):
        payload = rows_by_bucket
    idx = {}
    if payload is not None:
        torrent_rows = payload.get("torrents") or []
        single_refs = payload.get("singles") or []
    else:
        torrent_rows = list((rows_by_bucket.get("torrents") or {}).values())
        single_refs = []
    for row in torrent_rows:
        if isinstance(row, dict) and row.get("hash"):
            idx.setdefault(row["hash"], row)
    for ref in single_refs:
        if isinstance(ref, dict) and ref.get("hash"):
            idx.setdefault(ref["hash"], ref)
    if payload is not None:
        hashes = []
        for ref in single_refs:
            h = _hash_of_ref(ref)
            if h and h not in hashes:
                hashes.append(h)
    else:
        hashes = list((rows_by_bucket.get("singles") or {}).keys())
    return {h: _json_copy(idx[h]) if h in idx else {"hash": h} for h in hashes}


def _js_member_index(rows_by_bucket: dict, payload: dict | None = None) -> dict:
    """polling.js _memberIndexBuild 同口径: 载荷 torrents 优先(S4b 后载荷 singles 是 hash
    引用数组, put 跳过字符串, 明细从 torrents 取), 本地累积行兜底, 同 hash 先到先得
    (idx.has 判重) —— 与「B 侧派生缓存」配对, 不从服务端 hash 行现算。"""
    idx = {}

    def put(row):
        h = row.get("hash") if isinstance(row, dict) else None
        if h and h not in idx:
            idx[h] = row

    for row in (payload or {}).get("torrents") or []:
        put(row)
    for row in (payload or {}).get("singles") or []:
        put(row)
    for row in (rows_by_bucket.get("torrents") or {}).values():
        put(row)
    for row in (rows_by_bucket.get("singles") or {}).values():
        put(row)
    return idx


def _group_hashes(row):
    """组行 members 归一成 hash 串列表: 字符串形(服务端原样)与已物化对象形(带 hash)都收,
    形状异常返回 None(与 _materializeGroupRows / _rematerializeGroupRows 的跳过分支一致)。"""
    ms = row.get("members") if isinstance(row, dict) else None
    if not isinstance(ms, list) or not ms:
        return None
    if isinstance(ms[0], str):
        return list(ms) if all(isinstance(m, str) for m in ms) else None
    if isinstance(ms[0], dict) and isinstance(ms[0].get("hash"), str):
        hs = [m.get("hash") if isinstance(m, dict) else None for m in ms]
        return hs if all(isinstance(h, str) for h in hs) else None
    return None


def _derive_group_members(rows_by_bucket: dict, keys, idx: dict) -> dict:
    """按 polling.js 物化口径算指定组键的派生拷贝: 命中索引取成员行浅拷贝, 缺项留 hash 串。"""
    out = {}
    for key in keys:
        row = (rows_by_bucket.get("groups") or {}).get(key)
        if row is None:
            continue
        hashes = _group_hashes(row)
        if hashes is None:
            continue
        out[key] = [_json_copy(idx[h]) if h in idx else h for h in hashes]
    return out


class DeltaClient:
    """B 通道消费端: S4 前端合并(polling.js applyStateRows)的 Python 复刻

    - full 轮(payload.full 非 False, 含未协商旧形状): 清空重放(R6), 只吃载荷里存在的
      数组键(前端「键不存在必须保留原引用」纪律 -> 镜子侧不动对应桶); shows 桶是
      {list, unrecognized} 形状 —— list 行级重放, unrecognized 整体替换(S4 同款);
    - delta 轮(full===False): 行级 upsert(叠加/追加, plan 26-12-05-0050 §04 S3)+ removed
      剔除; 稀疏补丁未带来的键继承旧行, 整行到来逐项等价替换; shows 桶行键 = 剧键字符串;
      unrecognized 增量轮按「出现即赋值」整体替换(与 polling.js delta 分支逐字一致:
      d.unrecognized 出现即整份替换, 缺失保留旧值); S7b 接缝闭合, 见
      test_s7_unrecognized_delta_seam_closed_in_js_and_mirror;
    - 行内容 JSON 深拷贝(前端持有自有副本, 不与服务端行对象别名), rid 随响应推进;
    - S4b/D10: singles 边界载荷是 hash 引用数组, rows["singles"] 存反查 torrents 后的
      **独立拷贝**; derived_singles 缓存随 delta.torrents 中命中已归 singles 的 hash 重物化;
    - derived_members = 与 polling.js 同口径的**缓存**派生拷贝状态: full 物化载荷组行,
      delta 只重物化「组行进代 / 成员 hash 命中 / 新组」的 touched 组, 绝不每轮从服务端
      hash 行现算(否则前端漏掉物化调用也恒绿, 见 F2/F7)。JS 实跑产物由
      test_s3_js_materialization_coupled_to_python_mirror 逐轮与之比对。
    """
    def __init__(self, view: str):
        self.view = view  # "torrent" | "group" | "show"(S9b 起 show 已启用)
        self.rid = 0
        self.rows = {"torrents": {}, "singles": {}, "groups": {}, "shows": {}}
        self.unrecognized: list = []
        self.derived_members: dict = {}
        self.single_hashes: set = set()  # S4b: 载荷 singles hash 引用的当前集合
        self.derived_singles: dict = {}  # hash -> 从 torrents 反查的独立拷贝

    def apply(self, payload: dict) -> dict:
        if payload.get("full") is not False:
            for bucket in _ROW_KEYS:
                if bucket not in payload:
                    continue
                if bucket == "shows":  # {list, unrecognized} 形状: 全量整表替换(R6)
                    self.rows["shows"] = {r["key"]: _json_copy(r) for r in payload["shows"]["list"]}
                    self.unrecognized = list(payload["shows"]["unrecognized"])
                    continue
                if bucket == "singles":  # S4b: hash 引用数组, 明细从同拍 torrents 物化
                    self.single_hashes = {h for h in (_hash_of_ref(ref) for ref in payload[bucket]) if h}
                    continue
                self.rows[bucket] = {r[_ROW_KEYS[bucket]]: _json_copy(r) for r in payload[bucket]}
            if "singles" in payload:
                self.derived_singles = _derive_singles(self.rows, payload)
                self.rows["singles"] = dict(self.derived_singles)
            if "groups" in payload:
                # full 分支: polling.js 对载荷组行就地 _materializeGroupRows(索引载荷优先)
                self.derived_members = _derive_group_members(
                    self.rows, list(self.rows["groups"]), _js_member_index(self.rows, payload)
                )
            self.rid = payload["rid"]
            return payload
        d = payload.get("delta") or {}
        r = payload.get("removed") or {}
        if "unrecognized" in d:
            # D22/S7b: 服务端整份随增量带上, polling.js 出现即整体替换; 镜子同口径消费。
            self.unrecognized = list(d["unrecognized"])
        singles_add = {h for h in (_hash_of_ref(ref) for ref in d.get("singles") or []) if h}
        singles_rm = {h for h in (_hash_of_ref(ref) for ref in r.get("singles") or []) if h}
        for bucket in _ROW_KEYS:
            ups = d.get(bucket) or []
            rms = r.get(bucket) or []
            if bucket == "singles":
                # S4b: 只改 hash 集合, 明细行由 torrents 桶补丁承载; upsert 优先于 removed。
                if not singles_add and not singles_rm:
                    continue
                self.single_hashes.difference_update(singles_rm)
                self.single_hashes.update(singles_add)
                continue
            if not ups and not rms:
                continue
            keyf = _ROW_KEYS[bucket]
            for row in ups:
                k = row[keyf]
                old = self.rows[bucket].get(k)
                merged = dict(old) if old is not None else {}
                merged.update(_json_copy(row))  # 「出现即赋值」: 未带来的键继承旧行
                self.rows[bucket][k] = merged
            for k in rms:
                self.rows[bucket].pop(k, None)
        # delta 分支的 touched 组行: 与 polling.js 同判据(upMap/rmSet/memberHashes/新组),
        # 索引在 torrents/singles 桶合并之后构建, 只刷新命中组, 未命中组沿用上一代缓存。
        member_hashes = set()
        for row in d.get("torrents") or []:
            if isinstance(row, dict) and row.get("hash"):
                member_hashes.add(row["hash"])
        for h in r.get("torrents") or []:
            member_hashes.add(h)
        member_hashes.update(singles_add)
        member_hashes.update(singles_rm)
        # S4b 不变量 12: 未归组种子补丁到达时, 若该 hash 在 singles 集合中, 同步重物化派生拷贝。
        # 判据与 polling.js:562-563 对齐 —— singlesRemat = singlesAdd ∪ (memberHashes ∩ 既有
        # singles hash)。平铺专属字段(comment/private)只落 delta.torrents、不落 delta.singles,
        # 仍须重物化; 只按 singles_add/rm 开门会与 JS 分叉(F1 评审修复)。
        if singles_add or singles_rm or (member_hashes & set(self.derived_singles)):
            for h in singles_rm - singles_add:
                self.derived_singles.pop(h, None)
            # 交集取剔除后的缓存: removed.singles 与 removed.torrents 同拍到达时, 已删 hash
            # 不能被 torrents 成员补丁集合重新带回派生拷贝(upsert 优先只在 d.singles 成立)。
            touched_singles = singles_add | (member_hashes & set(self.derived_singles))
            for h in touched_singles:
                src = self.rows["torrents"].get(h)
                self.derived_singles[h] = _json_copy(src) if src is not None else {"hash": h}
            self.rows["singles"] = dict(self.derived_singles)
        if "groups" in d or "groups" in r or member_hashes:
            up_keys = {row["key"] for row in d.get("groups") or []}
            rm_keys = set(r.get("groups") or [])
            touched = []
            for key, row in self.rows["groups"].items():
                if key in up_keys:
                    touched.append(key)
                elif key in rm_keys:
                    continue
                elif member_hashes:
                    hashes = _group_hashes(row)
                    if hashes and any(h in member_hashes for h in hashes):
                        touched.append(key)
            for row in d.get("groups") or []:
                if row["key"] not in self.rows["groups"]:
                    touched.append(row["key"])
            for key in rm_keys:
                self.derived_members.pop(key, None)
            self.derived_members.update(_derive_group_members(self.rows, touched, _js_member_index(self.rows)))
        self.rid = payload["rid"]
        return payload


def _assert_rows(merged: dict, expect_rows: list, keyf: str, ctx: str) -> None:
    """镜子断言: 行键集合相等 + 行内容逐字段相等(不比数组顺序)"""
    expect = {r[keyf]: r for r in expect_rows}
    assert set(merged) == set(expect), (f"{ctx}: 行键集合不等\n  B(增量合并) = {sorted(merged)}\n  A(全量快照) = {sorted(expect)}")
    for k, row in expect.items():
        assert merged[k] == row, f"{ctx}: 行 {k} 内容不等\n  B = {merged[k]}\n  A = {row}"


def _assert_group_members_hash_index(client: DeltaClient, ctx: str) -> None:
    """组行 hash 形状不变量(P-02 二期 hash 引用式, 计划 26-11-11-0630 §04 S1 验收)

    组行 members 必须是 **hash 字符串数组**(成员明细 dict 不再随组行回传), 且每个 hash 都能
    从成员索引解析到行。索引源 = singles ∪ torrents 两桶已积累行键的并集 —— 即前端
    memberByHash 的拼装源: 全量轮客户端状态就是该响应载荷(同一响应内可解析), delta 轮 =
    跨响应已积累状态 ∪ 本轮增量(前端拼索引的真实语义)。count 与 members 同长(同一 recs
    派生, 聚合字段与 hash 数组同源自洽)。
    """
    index = set(client.rows["singles"]) | set(client.rows["torrents"])
    for key, row in client.rows["groups"].items():
        members = row["members"]
        assert isinstance(members, list) and all(isinstance(h, str) for h in members
                                                ), (f"{ctx}: 组行 {key} members 不是 hash 字符串数组: {members!r}")
        assert row["count"] == len(members), (f"{ctx}: 组行 {key} count={row['count']} != members 长度 {len(members)}")
        missing = sorted(h for h in members if h not in index)
        assert not missing, (f"{ctx}: 组行 {key} 成员 hash 在成员索引(singles ∪ torrents)解析不到: {missing}")


def _assert_derived_singles(client: DeltaClient, snapshot: dict, ctx: str) -> None:
    """S4b 派生拷贝的 B ≡ A 比较: B 取 DeltaClient 缓存, A 由全量快照的 hash 引用物化。"""
    exp = _derive_singles(snapshot)
    got = client.derived_singles
    assert set(got) == set(exp), (f"{ctx}: singles hash 集合不等\n  B = {sorted(got)}\n  A = {sorted(exp)}")
    for h, row in exp.items():
        assert got[h] == row, f"{ctx}: singles[{h}] 派生拷贝不等\n  B = {got[h]}\n  A = {row}"
    assert client.rows["singles"] == got, f"{ctx}: rows[singles] 与派生缓存分叉"


def _derived_members(rows_by_bucket: dict) -> dict:
    """前端组行 members 派生拷贝的 Python 复刻(plan 26-12-05-0050 不变量 12)。

    组行 members 在服务端仍是 hash 串; 前端 applyStateRows 把它们物化成成员行浅拷贝
    (source = singles ∪ torrents, 载荷优先)。这里按同一口径现算, 不污染 Mirror 保存的
    服务端形状行(既有 hash 形状守阵仍沿用 _assert_group_members_hash_index)。
    """
    index = {}
    for bucket in ("torrents", "singles"):
        for h, row in (rows_by_bucket.get(bucket) or {}).items():
            index.setdefault(h, row)  # JS 索引先到先得: 同 hash 重复时 torrents 优先
    out = {}
    for key, row in (rows_by_bucket.get("groups") or {}).items():
        out[key] = [_json_copy(index[h]) if h in index else h for h in (row.get("members") or [])]
    return out


def _rows_dict(payload: dict) -> dict:
    """把全量载荷的数组面转成按行键索引的字典(与 DeltaClient.rows 同形)。

    S4b: singles 是 hash 引用数组, 先从同拍 torrents 物化成独立拷贝, 再参与成员索引比较。
    """
    out = {
        bucket: {
            row[_ROW_KEYS[bucket]]: row
            for row in payload.get(bucket) or []
        }
        for bucket in ("torrents", "groups") if bucket in payload
    }
    if "singles" in payload:
        out["singles"] = _derive_singles(payload)
    return out


def _assert_derived_members(client: DeltaClient, expect_rows: dict, ctx: str) -> None:
    """成员行派生拷贝的 B ≡ A 比较: 按组键集合 + 逐成员字段, 不比数组顺序。

    B 侧取 DeltaClient 逐轮维护的缓存派生状态(同 polling.js 物化口径), 不再从服务端 hash
    行现算 —— 后者 B/A 同源恒绿, 是假绿守阵。A 侧仍由全量快照现算期望值。
    """
    got = client.derived_members
    exp = _derived_members(expect_rows)
    assert set(got) == set(exp), (f"{ctx}: 组键集合不等\n  B = {sorted(got)}\n  A = {sorted(exp)}")
    for key in exp:
        assert got[key] == exp[key], (f"{ctx}: 组 {key} members 派生拷贝不等\n  B = {got[key]}\n  A = {exp[key]}")


class Mirror:
    """双通道断言器: 同一操作序列喂两条消费路径, 每轮断言 B ≡ A

    publish() = 生产侧一拍(不模拟消费 —— 消费由 sync 的 ensure_state 完成并放行下一版;
    「中间响应未被确认」形态由用例显式构造: 连续 publish 而中间无 sync 即门控跳拍)。
    S4c: 局部路径差分全空且无增删时零发布, 返回 None 而不是上一代条目 —— 调用方若照旧
    拿末条目当本代, 会把跳代伪装成真发布而假绿。
    """
    def __init__(self, store: TorrentStore, rt: WebUIRuntime):
        self.store = store
        self.rt = rt

    def publish(self, force: bool = False):
        ver_before = self.rt.group_view_ver
        self.rt.flush_views(force=force)
        if self.rt.group_view_ver == ver_before:
            return None
        return self.rt._delta_timeline[-1]

    def snapshot(self) -> dict:
        """A 通道: 全量快照(rid=0 恒全量; 顺带完成消费侧节拍)"""
        return self.rt.ensure_state(0)

    def sync(self, *clients: DeltaClient) -> dict:
        """一轮完整断言: A 快照 + B 逐客户端按自身 rid 拿增量合并 + B ≡ A

        clients 为空时只做 A 快照(维持生产节拍、不步进任何 B 客户端)。
        比较面按客户端视图裁剪(_VIEW_ARRAYS); show 客户端每轮都比 unrecognized(S7b 起
        polling.js 与镜子都已消费 delta.unrecognized); 含组桶的视图另比 members 派生拷贝,
        singles 桶比从 torrents 反查的独立拷贝(plan 26-12-05-0050 §04 S3/S4b/S7a / 不变量 12)。
        """
        a = self.snapshot()
        resps = []
        for c in clients:
            resps.append(c.apply(self.rt.ensure_state(c.rid, c.view)))
            for arr in _VIEW_ARRAYS[c.view]:
                if arr == "shows":
                    _assert_rows(c.rows["shows"], a["shows"]["list"], "key", "show视图/shows")
                    assert c.unrecognized == a["shows"]["unrecognized"], (
                        f"show视图/unrecognized 不等\n  B = {c.unrecognized}\n  A = {a['shows']['unrecognized']}"
                    )
                elif arr == "singles":
                    _assert_derived_singles(c, a, f"{c.view}视图/singles派生拷贝")
                else:
                    _assert_rows(c.rows[arr], a[arr], _ROW_KEYS[arr], f"{c.view}视图/{arr}")
            if "groups" in _VIEW_ARRAYS[c.view]:
                _assert_derived_members(c, _rows_dict(a), f"{c.view}视图/members派生拷贝")
        return {"full": a, "resps": resps}


def _mirror(hashes=("H1", "H2")):
    """装库 + 基线代发布 + 双 B 客户端基线全量, 回 (store, rt, mirror, torrent客户端, group客户端)"""
    store = make_store(*hashes)
    rt = _delta_runtime(store)
    m = Mirror(store, rt)
    ct, cg = DeltaClient("torrent"), DeltaClient("group")
    rt.mark_dirty()
    m.publish()
    m.sync(ct, cg)
    return store, rt, m, ct, cg


# ---------- M1: 同一种子连续两拍变化、中间响应未被确认(避坑#1) ----------


def test_m1_same_torrent_two_beats_unconfirmed_middle():
    store, rt, m, ct, cg = _mirror(("H1", "H2"))
    # 拍1: H1 速度变化, 发布成 gen2 —— 未被任何客户端取走
    _beat(store, "H1", dlspeed=1024)
    e2 = m.publish()
    assert e2["full"] is False and set(e2["upsert"]["torrent"]) == {"H1"}
    # 拍2: 同一种子 state 变化 —— 上一版未确认, 门控跳拍不落代, 键集并入下一代(R4)
    _beat(store, "H1", state="pausedUP")
    m.publish()
    assert len(rt._delta_timeline) == 2  # 基线 + gen2: 跳拍未产生新代
    assert rt.group_view_dirty is True
    # 客户端此刻才来: ensure_state 触发落代 gen3, 窗口 (rid1, gen3] 含两代键集
    out = m.sync(ct, cg)
    assert len(rt._delta_timeline) == 3
    resp = out["resps"][0]
    assert resp["full"] is False
    assert [r["hash"] for r in resp["delta"]["torrents"]] == ["H1"]
    # 行内容 = 两拍叠加后的最新真值(R1 现取当前视图, 不取陈旧代值 —— #24845 键级回归点)
    assert resp["delta"]["torrents"][0]["dlspeed"] == 1024
    assert resp["delta"]["torrents"][0]["state"] == "pausedUP"


# ---------- M2: 两个不同 rid 的客户端各自拿增量(避坑#2) ----------


def test_m2_two_clients_reduce_own_window():
    store, rt, m, ct, cg = _mirror(("H1", "H2", "H3"))
    c5 = DeltaClient("torrent")  # gen5 才入场的第二客户端
    # gen2..gen5: 每拍不同种子变化; 期间只有 A 通道消费(维持生产节拍), ct/c5 缺席不步进
    for i, h in enumerate(("H1", "H2", "H3", "H1"), start=2):
        _beat(store, h, dlspeed=100 * i)
        m.publish()
        if i == 5:
            m.sync(c5)  # rid5 客户端入场: rid0 -> 全量重放, 此后持 gen5
        else:
            m.sync()  # 仅 A 快照
    assert ct.rid != c5.rid  # 前置: 两客户端各持不同 rid
    # gen6: H2 再变 -> 两客户端各自归约各自窗口, 合并结果都 ≡ A(时间线全局一份不互踩)
    _beat(store, "H2", dlspeed=999)
    m.publish()
    out = m.sync(ct, cg, c5)
    r1, r5 = out["resps"][0], out["resps"][2]
    assert r1["full"] is False and r5["full"] is False  # 各自归约命中, 都没退化全量
    assert {r["hash"] for r in r1["delta"]["torrents"]} == {"H1", "H2", "H3"}  # ct 窗口 = gen2..gen6 全程
    assert [r["hash"] for r in r5["delta"]["torrents"]] == ["H2"]  # c5 窗口 = gen6 一代
    assert r1["delta"]["torrents"][0]["dlspeed"] == 500  # ct 合并出 H1 的最新值(gen5 拍)
    h2_r1 = next(r for r in r1["delta"]["torrents"] if r["hash"] == "H2")
    assert h2_r1["dlspeed"] == r5["delta"]["torrents"][0]["dlspeed"] == 999


# ---------- M3: 量化边界值不产生增量(避坑#4) ----------


def test_m3_quantum_boundary_beat_invisible():
    store, rt, m, ct, cg = _mirror(("H1", ))
    # 真机 qB 每轮都报 last_activity(秒级递增); FakeClient 替身的 sync 载荷只含
    # REQUIRED_TORRENT_FIELDS(扩展字段不上线), 故按 qB 增量 patch 形态直喂 _apply ——
    # apply_delta 的量化判定(R9, view_field_value 单点)与真机同径
    # 基线拍: last_activity -1(从未) -> 960(量化桶 960)
    store._apply({"H1": {"last_activity": 960}}, [], full=False)
    m.publish()
    out = m.sync(ct, cg)
    assert out["resps"][0]["delta"]["torrents"][0]["last_activity"] == 960
    # 本体: 桶内跳动(+30, 仍落在 960 桶) -> apply_delta 量化判定不记变化 -> 不置脏不落代
    ver_before = rt.group_view_ver
    n_before = len(rt._delta_timeline)
    store._apply({"H1": {"last_activity": 990}}, [], full=False)
    m.publish()
    assert rt.group_view_ver == ver_before  # 不产生新代
    assert len(rt._delta_timeline) == n_before
    assert store.delta_fields == {}  # 变化集为空(量化吸收)
    m.sync(ct, cg)  # 零回传; B ≡ A 依旧
    # 对照: 跨桶跳动(960 -> 1021, 量化 1020) -> 正常产生增量代, 行内容为量化值
    store._apply({"H1": {"last_activity": 1021}}, [], full=False)
    m.publish()
    out = m.sync(ct, cg)
    resp = out["resps"][0]
    assert resp["full"] is False
    assert resp["delta"]["torrents"][0]["last_activity"] == 1020


# ---------- M4: 同拍一增一删 + 待报删除与增量 removed 重叠(避坑#7) ----------


def test_m4_same_tick_add_remove_and_pending_removed_overlap():
    # H2/H4 归组须在基线发布**前**登记(基线后手工改归组本身就是无键重建, B 通道无从观测)
    store = make_store("H1", "H2", "H4")
    store.member_to_key["H2"] = ("R:\\D", )
    store.member_to_key["H4"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H2", "H4"]
    rt = _delta_runtime(store)
    m = Mirror(store, rt)
    ct, cg = DeltaClient("torrent"), DeltaClient("group")
    rt.mark_dirty()
    m.publish()
    m.sync(ct, cg)
    # a) 待报删除与增量 removed 重叠: 本程序自删登记 _pending_removed, 下一轮 qB 增量响应
    #    也列出 torrents_removed —— 两路清单并集去重, 响应恰一次
    store.remove_torrent("H2")
    store.client.torrents.pop("H2")
    store.apply_sync(QbApi(store.client, store))
    entry = m.publish()
    assert entry["full"] is False
    assert entry["removed"]["torrent"] == {"H2"} and set(entry["upsert"]["group"]) == {("R:\\D", )}
    out = m.sync(ct, cg)
    resp = out["resps"][0]
    assert resp["removed"]["torrents"] == ["H2"]  # 重叠不双报
    assert resp["delta"]["torrents"] == []
    # b) 同一 hash 同拍一增一删(H3 自删登记在前, 同拍 qB 又报一增一删)+ 组键预置可解析
    #    -> patch 赢(26-10-11-2045 防御): 有 patch 即代表该轮它存在, 行保留并按 upsert 下发
    #    (修复前 store 行被 pop 而镜像保持旧态, 靠 R5 抵消把矛盾掩在响应层)
    store.member_to_key["H3"] = ("R:\\D", )  # 组键可解析(组仍在), 不触发 R11 full
    h3 = FakeTorrent(hash="H3", name="Show.H3.S01E01.720p.x264-GRP")
    patch = {f: getattr(h3, f) for f in REQUIRED_TORRENT_FIELDS if hasattr(h3, f)}
    store._pending_removed.add("H3")
    added, removed = store._apply({"H3": patch}, ["H3"], full=False)
    assert added == ["H3"] and removed == []  # patch 赢: 行保留, 不自相矛盾地报删除
    assert store._pending_removed == set()  # 对齐时序: 报过即清
    entry = m.publish()
    assert "H3" in entry["upsert"]["torrent"] and "H3" not in entry["removed"]["torrent"]
    out = m.sync(ct, cg)
    resp = out["resps"][0]
    assert resp["full"] is False
    assert [r["hash"] for r in resp["delta"]["torrents"]] == ["H3"]
    assert resp["removed"]["torrents"] == []


# ---------- M5: HR revision 波次 -> full(02 笔记 2.5.3) ----------


def test_m5_hr_revision_wave_yields_full():
    store, rt, m, ct, cg = _mirror(("H1", ))
    rt._host.hr = SimpleNamespace(revision=7)  # 重建基线仍为 None -> 下一拍判不等
    rt.mark_dirty()
    m.publish()
    # S4a/D19: HR 波次仍触全量重建以捕获无键变化, 但时间线不再 full, 客户端照常吃增量
    assert rt._delta_timeline[-1]["full"] is False
    out = m.sync(ct, cg)
    for resp in out["resps"]:
        assert resp["full"] is False and "delta" in resp and "removed" in resp
    # 波次回落: revision 未再变(基线已随重建前移)-> 下一拍恢复行级增量
    _beat(store, "H1", dlspeed=500)
    m.publish()
    out = m.sync(ct, cg)
    resp = out["resps"][0]
    assert resp["full"] is False
    assert [r["hash"] for r in resp["delta"]["torrents"]] == ["H1"]
    assert resp["delta"]["torrents"][0]["dlspeed"] == 500


# ---------- 无键 dirty 源(R11 缺口, S3 观察) ----------


def test_unkeyed_command_source_yields_full():
    # a) 命令自写字段: QbApi Facade -> store.update_torrent_fields 原地写 category, 只置
    #    view_changed, 无 last_added/last_removed/delta_fields —— 修复前落代为「空键集且
    #    full=False」, delta 客户端漏变更(命令轮真值要等下轮 qB 增量才可见)
    #    !A 系 26-10-13-0540 S1: state 不再由写方法回写(只由同步驱动), 无键命令源改以 category 承载
    store, rt, m, ct, cg = _mirror(("H1", "H2"))
    store.update_torrent_fields("H1", category="cs")
    assert not store.last_added and not store.last_removed and not store.delta_fields  # 前置: 无键
    m.publish(force=True)  # 命令驱动轮: force 绕过门控(P0-5)
    # S4a/D19: 无键命令源走全量重建 + 逐字段做差, 真值随字段级补丁进增量
    assert rt._delta_timeline[-1]["full"] is False
    out = m.sync(ct, cg)
    resp = out["resps"][0]
    assert resp["full"] is False
    patch = next(r for r in resp["delta"]["torrents"] if r["hash"] == "H1")
    assert patch["category"] == "cs"  # 补丁值现取自已发布行
    assert ct.rows["torrents"]["H1"]["category"] == "cs"
    # 对照(别误伤): store 驱动的常规轮照常行级增量, 不被误降 full
    _beat(store, "H2", dlspeed=700)
    m.publish()
    out = m.sync(ct, cg)
    assert rt._delta_timeline[-1]["full"] is False
    assert [r["hash"] for r in out["resps"][0]["delta"]["torrents"]] == ["H2"]

    # b) reset_runtime: 分组索引**保留**(决策钉死, 计划 26-11-03-2223 D1=B) + 置 view_changed,
    #    同样无键 —— 纯命令源仍必须 full(索引保留不改变该判定); 索引未清 => 组行原样,
    #    full 重放后 B ≡ A。旧用例「reset 清索引 -> 组行消失 + 成员回 singles」随 D1 退役。
    store2 = make_store("H1", "H2")
    store2.member_to_key["H1"] = ("R:\\D", )
    store2.groups[("R:\\D", )] = ["H1"]
    store2.group_sizes[("R:\\D", )] = {"H1": {"movie.mkv": 100}}
    groups_ref, member_ref, sizes_ref = store2.groups, store2.member_to_key, store2.group_sizes
    rt2 = _delta_runtime(store2)
    m2 = Mirror(store2, rt2)
    ct2, cg2 = DeltaClient("torrent"), DeltaClient("group")
    rt2.mark_dirty()
    m2.publish()
    m2.sync(ct2, cg2)  # 基线含组行
    store2.reset_runtime()
    assert store2.groups is groups_ref and store2.member_to_key is member_ref  # 前置: 索引未清
    assert store2.groups == {("R:\\D", ): ["H1"]} and store2.member_to_key == {"H1": ("R:\\D", )}
    assert store2.group_sizes is sizes_ref
    m2.publish(force=True)
    assert rt2._delta_timeline[-1]["full"] is False  # 无键命令源: 全量重建 + 字段级做差
    m2.sync(ct2, cg2)  # 新语义: 索引保留后 B ≡ A, 组行原样保留

    # c) row_key_unresolvable 真实路径(不靠清空索引): 组内最后成员被删 + grouping 的
    #    _leave_group 解散该组(生产 removed_scan 相位同款操作) —— 删除清单里的 hash 查不到
    #    组键(与「从未归组」不可区分) -> 本代必须 full, 增量归约无法表达「组行消失 + 成员回 singles」
    from auto_qb.core.modules.grouping_mod import GroupingModule

    store3 = make_store("H1", "H2")
    store3.member_to_key["H1"] = ("R:\\D", )
    store3.groups[("R:\\D", )] = ["H1"]
    store3.group_sizes[("R:\\D", )] = {"H1": {"movie.mkv": 100}}
    rt3 = _delta_runtime(store3)
    m3 = Mirror(store3, rt3)
    ct3, cg3 = DeltaClient("torrent"), DeltaClient("group")
    rt3.mark_dirty()
    m3.publish()
    m3.sync(ct3, cg3)  # 基线含组行
    assert cg3.rows["groups"], "基线应含组行"
    store3.refresh([store3.client.torrents["H2"]])  # 真实删除: H1 从 qB 全集消失
    GroupingModule._leave_group(SimpleNamespace(_ctx=SimpleNamespace(store=store3)), "H1")
    assert ("R:\\D", ) not in store3.groups and "H1" not in store3.member_to_key  # 前置: 组行真实消失
    with rt3.view_lock:
        rt3._drain_delta_locked(store3)
    assert "row_key_unresolvable" in rt3._pending_full_reasons  # 覆盖路径本身
    m3.publish(force=True)
    assert rt3._delta_timeline[-1]["full"] is False
    out3 = m3.sync(ct3, cg3)  # B ≡ A: 组行消失由 removed 表达
    assert {group_key_fingerprint(("R:\\D", ))} <= set(out3["resps"][1]["removed"]["groups"])
    assert not cg3.rows["groups"]


# ---------- M6: 重启 ver 播种 -> 旧 rid 窗外 full ----------


def test_m6_restart_ver_seeding_old_rid_full():
    store = make_store("H1", "H2")
    rt = _delta_runtime(store)
    m = Mirror(store, rt)
    ct, cg = DeltaClient("torrent"), DeltaClient("group")
    rt.mark_dirty()
    m.publish()
    m.sync(ct, cg)
    _beat(store, "H1", dlspeed=100)
    m.publish()
    m.sync(ct, cg)  # 旧进程两代, 旧客户端持 gen2
    old_rid = ct.rid
    # 重启: 全新运行时, ver 以进程启动时间播种(构造期注入前移的假钟, 保证旧 rid 必然窗外);
    # 真实重启 store 同样全新 —— 此处清掉 S1「最近一轮」残值模拟「首轮全量 sync 前无快照」
    future = int(time.time()) + 100
    host = rt._host
    rt2 = WebUIRuntime(host, clock=SimpleNamespace(now=lambda: float(future), monotonic=lambda: float(future)))
    host.web = rt2  # 构建器 note_cross_keys 接线切到新运行时
    rt2.touch()
    store.last_added = []
    store.last_removed = []
    store.delta_fields = {}
    assert len(rt2._delta_timeline) == 0  # 时间线归零(进程重启)
    assert rt2._delta_pending["upsert"]["torrent"] == set()  # 累积器归零
    m2 = Mirror(store, rt2)
    rt2.mark_dirty()
    e1 = m2.publish()
    assert e1["ver"] == future + 1 and e1["ver"] > old_rid  # 时间播种不回落, 旧 rid 必然窗外
    # 旧客户端按旧 rid 拿增量 -> 窗外退化全量(R10), 全量重放后 ≡ A
    out = m2.sync(ct, cg)
    for resp in out["resps"]:
        assert resp["full"] is True and "delta" not in resp and "removed" not in resp
    assert set(ct.rows["torrents"]) == {r["hash"] for r in out["full"]["torrents"]}
    assert set(cg.rows["groups"]) == {r["key"] for r in out["full"]["groups"]}
    # 对照: 重启后新一轮变化, 旧客户端照常行级增量(rid 已追平新 ver)
    _beat(store, "H2", dlspeed=200)
    m2.publish()
    out = m2.sync(ct, cg)
    assert out["resps"][0]["full"] is False
    assert [r["hash"] for r in out["resps"][0]["delta"]["torrents"]] == ["H2"]


# ---------- M7: 窗口滑出 / rid>ver -> full ----------


def test_m7_window_slide_out_and_rid_ahead_full():
    store, rt, m, ct, cg = _mirror(("H1", "H2"))
    # 窗口常量+1 代未被 ct/cg 消费: maxlen 把客户端所在代挤出时间线(S6/D21 常量 300)
    for i in range(_DELTA_TIMELINE_MAX + 1):
        _beat(store, "H1", dlspeed=100 + i)
        m.publish()
        m.sync()  # 仅 A 快照消费(维持生产节拍), ct/cg 缺席
    assert len(rt._delta_timeline) == _DELTA_TIMELINE_MAX
    assert rt._delta_timeline[0]["ver"] > ct.rid  # 前置: 客户端 rid 已窗外
    out = m.sync(ct, cg)  # 窗口滑出 -> 全量(R10), 重放补齐后 ≡ A
    for resp in out["resps"]:
        assert resp["full"] is True and "delta" not in resp and "removed" not in resp
    assert set(ct.rows["torrents"]) == {"H1", "H2"}
    # rid > ver(时钟倒挂): 直接持未来 rid 请求 -> 全量(R3 数值区间比较)
    ahead = rt.ensure_state(rt.group_view_ver + 5, "torrent")
    assert ahead["full"] is True and "torrents" in ahead
    assert "delta" not in ahead and "removed" not in ahead


# ---------- S6/D11: 分视图游标 —— 窗口内切回走增量, 窗外全量 ----------


def test_s6_switch_back_within_window_delta_then_slide_out_full():
    """两视图各持自己的 rid: 窗口内切回仍拿增量(响应无全量数组); 滑出 300 代窗口才全量。"""
    store, rt, m, ct, cg = _mirror(("H1", "H2"))
    # 两客户端都在基线代停留, 中间 3 代只由 A 快照维持生产节拍(模拟人在另一个视图)。
    for i in range(3):
        _beat(store, "H1", dlspeed=100 + i)
        m.publish()
        m.sync()
    for c in (ct, cg):  # 切回每个视图: 各自带自己的游标请求, 都在窗口内 -> 增量
        resp = rt.ensure_state(c.rid, c.view)
        assert resp["full"] is False and "delta" in resp
        for arr in ("torrents", "groups", "singles", "shows"):
            assert arr not in resp, "窗口内切回旧视图不得回全量数组"
        c.apply(resp)
    m.sync(ct, cg)  # B ≡ A 仍成立(两视图各自游标互不串台)
    # 滑出窗口: 两客户端都不消费满一窗, 旧游标被 maxlen 挤出 -> 全量。
    for i in range(_DELTA_TIMELINE_MAX):
        _beat(store, "H1", dlspeed=200 + i)  # 每拍真变化, 免被 S4c 零发布吞掉
        m.publish()
        m.sync()
    assert rt._delta_timeline[0]["ver"] > ct.rid > 0
    out = m.sync(ct, cg)
    for resp in out["resps"]:
        assert resp["full"] is True and "delta" not in resp and "removed" not in resp


# ---------- M8: show 视图增量启用(S9b 翻开启用矩阵; S5 期本用例断言恒 full) ----------


def test_m8_show_view_delta_enabled_matrix():
    """M8(S9b 改写) —— show 视图已启用增量: 归约命中(delta.shows 回剧行整行 + 连带
    groups/singles/torrents 成员索引桶), B ≡ A 由 sync 断言; 缺省(四数组)/未知值恒全量(保守默认)"""
    store, rt, m, ct, cg = _mirror(("H1", "H2"))
    cs = DeltaClient("show")
    m.sync(cs)  # show 客户端基线全量(带成员索引)
    _beat(store, "H1", dlspeed=100)
    m.publish()  # 窗口内有带键集的代
    out = m.sync(ct, cg, cs)
    resp = out["resps"][2]
    assert resp["full"] is False
    assert len(resp["delta"]["shows"]) == 1
    key_h1 = resp["delta"]["shows"][0]["key"]
    assert "seasons" in resp["delta"]["shows"][0]  # 字段级补丁只带变化字段
    assert cs.rows["shows"][key_h1]["member_count"] == 1
    assert cs.rows["shows"][key_h1]["seasons"][0]["episodes"][0]["members"] == ["H1"]
    assert resp["removed"]["shows"] == []
    # 启用矩阵保守面: 缺省(四数组)与未知 view 值不归约(无视图上下文可裁剪)
    rid = rt.group_view_ver - 1
    for view in (None, "nope"):
        state = rt.ensure_state(rid, view)
        assert state["full"] is True
        assert "delta" not in state and "removed" not in state


# ---------- M9: 门控跳拍累积(端到端镜子版, R4) ----------


def test_m9_gate_skipped_rounds_end_to_end():
    store, rt, m, ct, cg = _mirror(("H1", "H2"))
    # 三拍连续变化: 只有第一拍落代(gen2), 后两拍因「上一版未被取走」被门控跳过
    _beat(store, "H1", dlspeed=100)
    e2 = m.publish()
    assert set(e2["upsert"]["torrent"]) == {"H1"}
    _beat(store, "H2", state="pausedUP")
    m.publish()
    _beat(store, "H1", upspeed=50)
    m.publish()
    assert len(rt._delta_timeline) == 2  # 跳拍未产生新代
    assert rt._delta_pending["upsert"]["torrent"] == {"H1", "H2"}  # 键集暂存累积器
    # 恢复消费: ensure_state 触发落代, 累积键集并入下一代不丢(R4)
    out = m.sync(ct, cg)
    assert len(rt._delta_timeline) == 3
    resp = out["resps"][0]
    assert resp["full"] is False
    assert {r["hash"] for r in resp["delta"]["torrents"]} == {"H1", "H2"}
    row = next(r for r in resp["delta"]["torrents"] if r["hash"] == "H1")
    assert row["dlspeed"] == 100 and row["upspeed"] == 50  # 三拍变化一轮拿齐
    row2 = next(r for r in resp["delta"]["torrents"] if r["hash"] == "H2")
    assert row2["state"] == "pausedUP"


# ---------- S1: 排空回放守阵(plan 26-12-05-0050 §02 排空回放 / §04 S1) ----------


def test_s1_drain_replay_unchanged_rows_not_resent():
    """按生产节拍回放 5 轮, 钉死未变化行重发为零(torrent/group/show 三桶)。

    plan §02 原始实验「5 轮里 4 行未变化的行被重发」的测试化: store.delta_fields 是
    「最近一轮」快照(_apply 覆盖、不排空); 任务线 flush 没有新应用轮, 排空段若仍重读该
    残值并入 _delta_pending, 下一同步线轮的 delta 就会带上上一轮的未变化行。同步线 1.5s、
    任务线 2.0s 的节拍下多数轮次都会中。本守阵逐轮走真实 store/_apply/flush/归约, 三桶
    同拍断言 —— 门被窄化到只挡 torrent 桶时同样转红。
    """
    # 每条 hash 独立成组/独立剧: 未变化的组行、剧行一旦重发即可被逐轮精确捕获
    names = {
        "H1": "Show.Alpha.S01E01.1080p-GRP",
        "H2": "Show.Beta.S01E01.1080p-GRP",
        "H3": "Show.Gamma.S01E01.1080p-GRP",
        "H4": "Show.Delta.S01E01.1080p-GRP",
        "H5": "Show.Epsilon.S01E01.1080p-GRP",
    }
    store = _make_named_store(names)
    for h in names:
        key = (f"R:\\{h}", )
        store.member_to_key[h] = key
        store.groups[key] = [h]
    rt = _delta_runtime(store)
    m = Mirror(store, rt)
    ct, cg, cs = DeltaClient("torrent"), DeltaClient("group"), DeltaClient("show")
    rt.mark_dirty()
    m.publish()
    m.sync(ct, cg, cs)  # 基线: 三客户端持 gen1 全量, 从此每轮只看增量
    base_rid = ct.rid

    changed = (
        ("H1", "show alpha"),
        ("H2", "show beta"),
        ("H3", "show gamma"),
        ("H4", "show delta"),
        ("H5", "show epsilon"),
    )
    for i, (h, show_key) in enumerate(changed):
        key = (f"R:\\{h}", )
        # 同步线: qB 补丁 -> _apply(rounds_applied 前进) -> flush 落代
        _beat(store, h, dlspeed=100 + i)
        entry = m.publish()
        assert entry["full"] is False
        assert {
            b: set(entry["upsert"][b])
            for b in ("torrent", "group", "show")
        } == {
            "torrent": {h},
            "group": {key},
            "show": {show_key}
        }, f"第 {i + 1} 轮时间线条目含未变化键: {entry['upsert']}"
        # 三客户端取走: 本代 delta 恰只含本轮变化行, 上一轮未变化行不得重发
        resp_t, resp_g, resp_s = m.sync(ct, cg, cs)["resps"]
        assert resp_t["full"] is False
        assert [r["hash"] for r in resp_t["delta"]["torrents"]] == [
            h
        ], f"第 {i + 1} 轮 torrent 客户端收到未变化行重发: {[r['hash'] for r in resp_t['delta']['torrents']]}"
        assert resp_g["full"] is False
        assert {r["key"]
                for r in resp_g["delta"]["groups"]} == {
                    group_key_fingerprint(key)
                }, (f"第 {i + 1} 轮 group 客户端收到未变化行重发: {[r['key'] for r in resp_g['delta']['groups']]}")
        assert resp_s["full"] is False
        assert {r["key"]
                for r in resp_s["delta"]["shows"]} == {
                    show_key
                }, (f"第 {i + 1} 轮 show 客户端收到未变化行重发: {[r['key'] for r in resp_s['delta']['shows']]}")
        # 任务线: 无新 _apply 轮(rounds_applied 未前进) -> delta_fields 残值不得并入下一代,
        # 也不得产生新代; 下一轮同步线落代才不带上一轮的未变化行。
        gen_before = len(rt._delta_timeline)
        m.publish()
        assert len(rt._delta_timeline) == gen_before, "任务线无新应用轮不得落代"
        for bucket in ("torrent", "group", "show"):
            assert rt._delta_pending["upsert"][bucket] == set(
            ), (f"第 {i + 1} 轮任务线把 delta_fields 残值并入 {bucket} 桶: "
                f"{rt._delta_pending['upsert'][bucket]}")
            assert rt._delta_pending["removed"][bucket] == set(
            ), (f"第 {i + 1} 轮任务线把 delta_fields 残值并入 {bucket} 桶 removed: "
                f"{rt._delta_pending['removed'][bucket]}")

    # 5 轮走完: 三客户端 rid 恰前进 5 代(基线 + 5 轮变更, 任务线跳拍不产代), 全程无未变化行重发
    assert ct.rid == base_rid + 5
    assert cg.rid == ct.rid and cs.rid == ct.rid
    assert len(rt._delta_timeline) == 6


# ---------- S1 身份门方向(F2): 内容相同、对象换代的两拍不得漏排 ----------


def test_s1_identity_gate_same_hash_same_field_two_beats():
    """F2 —— delta_fields 只记字段名集, 同 hash 同字段连续两拍内容相等但对象换代。

    排空门必须按对象身份判定换代: 窄化成内容相等时第二拍真变化被静默漏排(该代 delta 空、
    B 停留旧值), fuzz 非确定性命中; 本用例确定性钉死这个方向。
    """
    store = make_store("H1")
    rt = _delta_runtime(store)
    m = Mirror(store, rt)
    ct = DeltaClient("torrent")
    rt.mark_dirty()
    m.publish()
    m.sync(ct)  # 基线

    _beat(store, "H1", dlspeed=100)
    e2 = m.publish()
    assert e2["full"] is False and set(e2["upsert"]["torrent"]) == {"H1"}
    out = m.sync(ct)
    resp = out["resps"][0]
    assert resp["full"] is False
    assert [r["hash"] for r in resp["delta"]["torrents"]] == ["H1"]
    assert resp["delta"]["torrents"][0]["dlspeed"] == 100

    # 同一 hash 同一字段名第二拍: 值变了, delta_fields 内容却相同(字段名集), 只有对象身份不同
    _beat(store, "H1", dlspeed=200)
    e3 = m.publish()
    assert e3["full"] is False and set(e3["upsert"]["torrent"]) == {"H1"}
    out = m.sync(ct)
    resp = out["resps"][0]
    assert resp["full"] is False
    assert [r["hash"] for r in resp["delta"]["torrents"]] == ["H1"]
    assert resp["delta"]["torrents"][0]["dlspeed"] == 200
    assert ct.rows["torrents"]["H1"]["dlspeed"] == 200  # B 已吃第二拍, m.sync 的 B ≡ A 亦覆盖


# ---------- M10: 成员迁移端到端(S9b 正确性边界 1) ----------


def test_m10_member_migration_rows_follow_key_change():
    """M10 —— 成员 name 改名 -> 剧键迁移: 多成员剧的旧剧行**重建**为减员内容(S8 暂存候选
    两侧都作重建候选, 直剔会漏行)+ 新剧行 upsert; 单成员剧旧剧行 removed + 新剧行 upsert;
    迁移暂存随落代消费清空(S8 -> S9b 交接); 每轮 B ≡ A(shows/groups/singles/unrecognized)"""
    store = _make_named_store(
        {
            "H1": "Show.Alpha.S01E01.1080p-GRP",
            "H2": "Show.Alpha.S02E01.1080p-GRP",
            "H3": "Show.Beta.S01E01.1080p-GRP",
        }
    )
    rt = _delta_runtime(store)
    m = Mirror(store, rt)
    cs = DeltaClient("show")
    rt.mark_dirty()
    m.publish()
    m.sync(cs)
    # a) 多成员剧的成员迁走(alpha 余 H2): 旧剧行重建为减员内容, 不整行消失
    _beat(store, "H1", name="Show.Gamma.S01E01.1080p-GRP")
    m.publish()
    out = m.sync(cs)
    resp = out["resps"][0]
    assert resp["full"] is False
    assert {r["key"] for r in resp["delta"]["shows"]} == {"show alpha", "show gamma"}
    assert resp["removed"]["shows"] == []
    alpha = next(r for r in resp["delta"]["shows"] if r["key"] == "show alpha")
    assert alpha["member_count"] == 1  # 减员后重建(直剔实现此处已漏行)
    # b) 单成员剧的成员迁走(beta 清空): 旧剧行 removed + 新剧行 upsert(行止由重算定)
    _beat(store, "H3", name="Show.Delta.S01E01.1080p-GRP")
    m.publish()
    out = m.sync(cs)
    resp = out["resps"][0]
    assert resp["full"] is False
    assert {r["key"] for r in resp["delta"]["shows"]} == {"show delta"}
    assert resp["removed"]["shows"] == ["show beta"]
    # c) 迁移暂存随落代消费清空, 不留残值(S8 暂存 -> S9b 并入 show 桶的生命周期)
    assert rt._pending_show_migrations == {"upsert": set(), "removed": set()}


# ---------- M11: 季级 gaps 整季重算(S9b 正确性边界 2) ----------


def test_m11_season_gaps_recomputed_whole_season():
    """M11 —— 同剧某集变化 -> 该 (剧,季) covered/gaps 整季重算: 补齐缺集清空 gaps;
    成员删除(组键预置可解析 -> 行级 removed -> 剧行重建)缺集重现; 每轮 B ≡ A"""
    store = _make_named_store({
        "H1": "Show.Gap.S01E01.1080p",
        "H2": "Show.Gap.S01E03.1080p",
    })
    # H1/H2 预归组: 删除拍组键可解析(组仍有 H1/H2 余员), 行级 removed 走局部重聚合
    store.member_to_key["H1"] = ("R:\\D", )
    store.member_to_key["H2"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H1", "H2"]
    rt = _delta_runtime(store)
    m = Mirror(store, rt)
    cs = DeltaClient("show")
    rt.mark_dirty()
    m.publish()
    m.sync(cs)
    (row, ) = m.snapshot()["shows"]["list"]
    assert row["seasons"][0]["gaps"] == [2]  # covered={1,3} -> 缺 E2
    # 补齐 E2(入库即归组): 剧行整行重建, 整季重算 gaps 清空
    store.client.torrents["H3"] = FakeTorrent(hash="H3", name="Show.Gap.S01E02.1080p", state="stalledUP")
    store.member_to_key["H3"] = ("R:\\D", )
    store.groups[("R:\\D", )].append("H3")
    store.apply_sync(QbApi(store.client, store))
    m.publish()
    out = m.sync(cs)
    (row, ) = out["full"]["shows"]["list"]
    assert row["seasons"][0]["gaps"] == []  # covered={1,2,3} 整季重算
    # 删掉 E2(组键可解析): 行级 removed -> 剧行重建, 缺集重现
    store.client.torrents.pop("H3")
    store.apply_sync(QbApi(store.client, store))
    m.publish()
    out = m.sync(cs)
    (row, ) = out["full"]["shows"]["list"]
    assert row["seasons"][0]["gaps"] == [2]


# ---------- M12: 剧名频次局部重扫(S9b 正确性边界 3) ----------


def test_m12_show_name_mode_rescanned_locally():
    """M12 —— 同剧成员标题变化 -> 展示名(众数)按**当前成员集**局部重扫: 新成员加入使
    频次反超时展示名翻转, 行级 upsert 整行携带新 name(R8); 每轮 B ≡ A"""
    store = _make_named_store(
        {
            "H1": "Show.Name.S01E01.1080p-GRP",  # title "Show Name" x2
            "H2": "Show.Name.S01E02.1080p-GRP",
            "H3": "SHOW NAME S01E03.1080p-GRP",  # title "SHOW NAME" x1(同剧异写)
        }
    )
    rt = _delta_runtime(store)
    m = Mirror(store, rt)
    cs = DeltaClient("show")
    rt.mark_dirty()
    m.publish()
    m.sync(cs)
    (row, ) = m.snapshot()["shows"]["list"]
    assert row["name"] == "Show Name"  # 频次 2:1
    # 加入两颗 "SHOW NAME" 成员: 频次 3:2 -> 展示名翻转(局部重扫 = 该剧行整行重建)
    for h, ep in (("H4", "4"), ("H5", "5")):
        store.client.torrents[h] = FakeTorrent(hash=h, name=f"SHOW NAME S01E{ep}.1080p-GRP", state="stalledUP")
    store.apply_sync(QbApi(store.client, store))
    m.publish()
    out = m.sync(cs)
    (row, ) = out["full"]["shows"]["list"]
    assert row["name"] == "SHOW NAME"  # 众数重扫: 3:2 反超
    resp = out["resps"][0]
    assert {r["key"] for r in resp["delta"]["shows"]} == {"show name"}
    assert resp["delta"]["shows"][0]["name"] == "SHOW NAME"


# ---------- fuzz: 固定种子随机操作序列 ----------


@pytest.mark.slow  # 已注册标记(perf/slow 由 test.quick 排除): CI 抖动可单独剔除或按族重跑
def test_fuzz_random_operation_sequence():
    """固定种子(random.Random(20261007))随机操作序列 N=220 轮, 每轮断言 B ≡ A

    操作池覆盖 M1-M9 全部形态: 真脏字段/量化字段(含桶内不可见跳动)、增/删(含待报删除
    重叠)/同拍一增一删、独成员组删除(S6 补: 组条目未清理 -> 组行重建为空转 removed)、
    命令无键源(R11 full)、HR 波次、门控跳拍(随机 1-3 拍不消费)。
    S9b 起 show 客户端入阵: 增/删/改都推导剧键 -> 局部重聚合产物与全量快照等价被随机
    序列持续验证(成员增删 -> 剧行重建/全删转 removed 均在操作池射程内)。
    跑一次全绿为准, 不追求极限压测。
    """
    rng = random.Random(20261007)
    store = make_store("H1", "H2", "H3")
    rt = _delta_runtime(store)
    m = Mirror(store, rt)
    ct, cg, cs = DeltaClient("torrent"), DeltaClient("group"), DeltaClient("show")
    rt.mark_dirty()
    m.publish()
    m.sync(ct, cg)
    add_counter = itertools.count(100)
    states = ["stalledUP", "pausedUP", "downloading", "uploading", "stoppedUP"]

    def rand_hash():
        return rng.choice(sorted(store.client.torrents))

    def op_field():  # 真脏字段(qB 增量路径)
        h = rand_hash()
        f = rng.choice(["dlspeed", "upspeed", "seeding_time", "tags", "state"])
        v = {
            "dlspeed": rng.randint(0, 10**7),
            "upspeed": rng.randint(0, 10**7),
            "seeding_time": rng.randint(0, 10**6),
            "tags": ",".join(rng.sample(["a", "b", "c"], rng.randint(0, 2))),
            "state": rng.choice(states),
        }[f]
        _beat(store, h, **{f: v})

    def op_jitter():  # 量化字段(扩展字段不上线, 按 qB patch 形态直喂 _apply; 桶内跳动常不可见)
        h = rand_hash()
        f = rng.choice(["last_activity", "eta", "seeding_time", "time_active"])
        cur = max(0, getattr(store.by_hash[h], f))
        new = cur + rng.choice([rng.randint(0, 59), 60 + rng.randint(0, 59)])
        store._apply({h: {f: new}}, [], full=False)

    def op_add():
        h = f"H{next(add_counter)}"
        store.client.torrents[h] = FakeTorrent(hash=h, name=f"Show.{h}.S01E01.720p.x264-GRP", state=rng.choice(states))
        if rng.random() < 0.5:  # 入库即归组: added 的组键在排空点可推导
            key = (f"R:\\G{rng.randint(1, 3)}", )
            store.member_to_key[h] = key
            store.groups.setdefault(key, []).append(h)
        store.apply_sync(QbApi(store.client, store))

    def op_remove():
        hs = sorted(store.client.torrents)
        if len(hs) <= 1:
            return
        h = rng.choice(hs)
        store.client.torrents.pop(h)
        if rng.random() < 0.5:  # 自删登记在前: 待报删除与增量 removed 重叠
            store.remove_torrent(h)
        store.apply_sync(QbApi(store.client, store))

    def op_solo_group_remove():  # 独成员组删除(组条目未清理桩态): 组行重建为空 -> 转 removed
        solo = sorted(h for h, k in store.member_to_key.items() if store.groups.get(k) == [h] and h in store.by_hash)
        if not solo:
            return
        h = rng.choice(solo)
        store.client.torrents.pop(h)
        store.apply_sync(QbApi(store.client, store))

    def op_same_tick():  # 同拍一增一删(M4b 形态; 组键解析与否随机 -> 归约/防御 full 两路都过)
        h = f"H{next(add_counter)}"
        if rng.random() < 0.5:
            store.member_to_key[h] = (f"R:\\G{rng.randint(1, 3)}", )
        tor = FakeTorrent(hash=h, name=f"Show.{h}.S01E01.720p.x264-GRP")
        patch = {f: getattr(tor, f) for f in REQUIRED_TORRENT_FIELDS if hasattr(tor, f)}
        if rng.random() < 0.5:
            store._pending_removed.add(h)
        store._apply({h: patch}, [h], full=False)

    def op_unkeyed():  # 命令无键源 -> 本代 full(R11)
        # !A 系 26-10-13-0540 S1: state 不再由写方法回写 -> 该分支改以 save_path(同为视图字段/无键)
        h = rand_hash()
        pick = rng.random()
        if pick < 0.4:
            store.update_torrent_fields(h, save_path=f"R:\\P{rng.randint(0, 3)}")
        elif pick < 0.7:
            store.update_torrent_fields(h, tags_add=rng.sample(["x", "y", "z"], rng.randint(1, 2)))
        else:
            store.update_torrent_fields(h, category=f"cat{rng.randint(0, 2)}")

    def op_hr():  # HR revision 波次 -> 本代 full(R11)
        hr = getattr(rt._host, "hr", None)
        if hr is None:
            rt._host.hr = SimpleNamespace(revision=1)
        else:
            hr.revision += 1

    ops = [op_field] * 3 + [op_jitter] * 2 + [op_add] * 2 + [
        op_remove, op_solo_group_remove, op_same_tick, op_unkeyed, op_hr
    ]
    for _ in range(220):
        rng.choice(ops)()
        for _ in range(rng.randint(0, 2)):  # 门控跳拍: 未消费的发布(无变化轮则不落代)
            m.publish()
        m.publish()
        m.sync(ct, cg, cs)  # 每轮断言 B ≡ A(三视图客户端)
        # P-02 二期(hash 引用式): 每轮追加组行 hash 形状不变量(group/show 两视图;
        # torrent 视图响应无 groups 桶, 客户端恒空不入阵)
        _assert_group_members_hash_index(cg, f"fuzz@ver{cg.rid}/group视图")
        _assert_group_members_hash_index(cs, f"fuzz@ver{cs.rid}/show视图")
    assert len(rt._delta_timeline) <= _DELTA_TIMELINE_MAX  # 时间线上限守卫(读常量, 防再漂移)
    assert store.client.torrents  # 增删随机游走后库非空(操作池自检)


# ---------- fuzz: monster-group 显式用例(P-02 二期 S1 验收, 单组大成员量) ----------


@pytest.mark.slow  # 已注册标记: monster-group 抖动 fuzz 体量大, 与随机 fuzz 同族可剔除
def test_fuzz_monster_group_member_jitter_hash_shape():
    """monster-group 显式 fuzz(计划 26-11-11-0630 §04 S1): 单组 200 成员 + 3 成员小组

    多轮成员真脏抖动 -> delta 轮组行 = 聚合字段 + hash 数组(整行 upsert): members 为 hash
    字符串数组且与 count 同长、集合 = 当前成员全集(recs 序), 聚合和随抖动现算; 同轮
    delta.torrents 只背被抖成员的行, 其余成员 hash 经客户端已积累索引解析(delta 轮不背
    全组成员明细的契约面)。多脏组 + 无键命令源折叠落全量代(R11)时形状同款, 且成员 hash
    逐个可在同一响应 torrents 平铺数组解析(全量轮自洽)。B ≡ A 由 sync 断言(比较面已含
    torrents 桶)。
    """
    rng = random.Random(20261112)
    monster = tuple(f"M{i:03d}" for i in range(200))
    small = ("S1", "S2", "S3")
    store = make_store(*monster, *small)
    k_monster, k_small = ("R:\\MONSTER", ), ("R:\\SMALL", )
    for h in monster:
        store.member_to_key[h] = k_monster
    store.groups[k_monster] = list(monster)
    for h in small:
        store.member_to_key[h] = k_small
    store.groups[k_small] = list(small)
    rt = _delta_runtime(store)
    m = Mirror(store, rt)
    cg, cs = DeltaClient("group"), DeltaClient("show")
    rt.mark_dirty()
    m.publish()
    m.sync(cg, cs)  # 基线全量: monster 组行 members = 200 个 hash 引用
    assert len(cg.rows["groups"]) == 2
    assert cg.rows["groups"][group_key_fingerprint(k_monster)]["members"] == list(monster)

    # a) 多轮成员抖动: 每轮抖 monster 组内 3-8 个成员的真脏字段 -> 组行整行 upsert。
    #    抖动拍**逐拍发布**(生产节拍 = 一拍一同步, delta_fields 是「最近一轮」快照:
    #    连拍不发布则只有末拍键集可见) —— 首拍落代、余拍被门控跳拍暂存(R4), 恢复消费后
    #    一轮增量按窗口归并拿齐全部抖动成员(M9 同款)
    states = ["stalledUP", "pausedUP", "downloading", "uploading"]
    for _ in range(6):
        jitter = rng.sample(monster, rng.randint(3, 8))
        for h in jitter:
            _beat(store, h, dlspeed=rng.randint(0, 10**7), state=rng.choice(states))
            m.publish()
        out = m.sync(cg, cs)
        resp = out["resps"][0]
        assert resp["full"] is False
        (grow, ) = resp["delta"]["groups"]  # 恰 monster 组一行(小组未动)
        assert grow["key"] == group_key_fingerprint(k_monster)
        # 字段级补丁只带变化的聚合字段; members 未变则由客户端沿用旧行(hash 引用数组)
        assert cg.rows["groups"][grow["key"]]["members"] == list(monster)
        assert cg.rows["groups"][grow["key"]]["count"] == 200
        # 聚合字段随抖动现算(补丁值现取自已发布行): dlspeed = 全组求和
        assert grow["dlspeed"] == sum(store.by_hash[h].dlspeed for h in monster)
        # 同轮 delta.torrents 只背被抖成员, 其余成员 hash 靠已积累索引(memberByHash 拼装面)
        assert {r["hash"] for r in resp["delta"]["torrents"]} == set(jitter)
        _assert_group_members_hash_index(cg, "monster/delta轮")
        _assert_group_members_hash_index(cs, "monster/delta轮/show视图")

    # b) 多脏组折叠落全量代(R11 无键命令源): 两脏组键集逐拍发布、未消费的被门控暂存
    #    (keyed 轮不与命令源同窗 —— 同窗有新 _apply 轮即 keyed=True 不折全量), 末拍纯
    #    命令源在无新 _apply 轮的窗口折叠落全量 —— 全量重放组行形状同款
    for h in rng.sample(monster, 5):
        _beat(store, h, dlspeed=rng.randint(0, 10**7))
        m.publish()
    _beat(store, "S1", state="pausedUP")  # 小组同拍置脏: 多脏组
    m.publish()
    store.update_torrent_fields("S2", category="cs")  # 无键命令源 -> 全量重建 + 字段做差
    m.publish(force=True)
    assert rt._delta_timeline[-1]["full"] is False
    out = m.sync(cg, cs)
    resp = out["resps"][0]
    assert resp["full"] is False
    flat = set(cg.rows["torrents"])  # 客户端跨响应积累的完整行(补丁叠加后)
    rows = cg.rows["groups"]
    assert set(rows) == {group_key_fingerprint(k_monster), group_key_fingerprint(k_small)}
    for key, members in ((k_monster, monster), (k_small, small)):
        row = rows[group_key_fingerprint(key)]
        assert isinstance(row["members"], list) and all(isinstance(h, str) for h in row["members"])
        assert row["members"] == list(members)
        assert row["count"] == len(row["members"])
        assert set(row["members"]) <= flat
        assert row["dlspeed"] == sum(store.by_hash[h].dlspeed for h in members)
    _assert_group_members_hash_index(cg, "monster/full轮")
    _assert_group_members_hash_index(cs, "monster/full轮/show视图")


def test_s3_sparse_patch_overlay_and_derived_members():
    """S3 前端合并缝的镜子同步: 叠加语义 + members 派生拷贝入比较面。

    服务端此刻仍是整行协议 => 整行拍逐项等价; 另以合成稀疏补丁验证「成员补丁不带组行
    补丁」时未带来的键继承旧行, 派生拷贝与当拍成员行逐字段一致。
    """
    c = DeltaClient("group")
    c.apply(
        {
            "rid": 1,
            "full": True,
            "groups": [{
                "key": "g1",
                "count": 2,
                "members": ["H1", "H2"]
            }],
            "torrents":
                [
                    {
                        "hash": "H1",
                        "name": "旧1",
                        "upspeed": 5,
                        "uploaded": 100
                    },
                    {
                        "hash": "H2",
                        "name": "旧2",
                        "upspeed": 6,
                        "uploaded": 200
                    },
                ],
            "singles": [],
            "shows": {
                "list": [],
                "unrecognized": []
            },
        }
    )
    # 整行拍: 逐字段等价于替换
    c.apply(
        {
            "rid": 2,
            "full": False,
            "delta": {
                "torrents": [{
                    "hash": "H1",
                    "name": "整行1",
                    "upspeed": 5,
                    "uploaded": 100
                }]
            },
            "removed": {}
        }
    )
    assert c.rows["torrents"]["H1"] == {"hash": "H1", "name": "整行1", "upspeed": 5, "uploaded": 100}

    # 稀疏成员补丁(无组行补丁): 未带来的键继承旧行, 派生拷贝按当拍成员行重算
    c.apply({"rid": 3, "full": False, "delta": {"torrents": [{"hash": "H1", "name": "新1"}]}, "removed": {}})
    assert c.rows["torrents"]["H1"] == {"hash": "H1", "name": "新1", "upspeed": 5, "uploaded": 100}
    derived = c.derived_members  # 缓存状态(非每轮现算): 与 polling.js 同口径
    expected_member = {"hash": "H1", "name": "新1", "upspeed": 5, "uploaded": 100}
    assert derived["g1"][0] == expected_member
    assert derived["g1"][1] == {"hash": "H2", "name": "旧2", "upspeed": 6, "uploaded": 200}
    expect_rows = {
        "groups": {
            "g1": {
                "key": "g1",
                "count": 2,
                "members": ["H1", "H2"]
            }
        },
        "torrents": {
            "H1": expected_member,
            "H2": {
                "hash": "H2",
                "name": "旧2",
                "upspeed": 6,
                "uploaded": 200
            }
        },
        "singles": {},
    }
    _assert_derived_members(c, expect_rows, "S3/成员补丁不带组行补丁")


# ---------- JS 物化守阵: JS 实际 members 与 Python 派生缓存逐轮比对(F2/F7) ----------

_NODE_MATERIALIZE_PROBE = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));   // polling.js(applyStateRows + 物化助手)
eval(fs.readFileSync(process.argv[2], "utf8"));   // commands.js 域聚合(与 S3 node 电池同口径)
const P = window.AQB_POLL.methods;
const vm = Object.assign({}, P, {
  torrents: [], singles: [], groups: [],
  shows: { list: [], unrecognized: [] },
  pendingOps: {}, truthSnapshot: null,
});
const payloads = JSON.parse(process.argv[3]);
const rounds = [];
for (const p of payloads) {
  vm.applyStateRows(p);
  rounds.push(vm.groups.map((g) => ({ key: g.key, members: JSON.parse(JSON.stringify(g.members)) })));
}
console.log(JSON.stringify(rounds));
"""


def _js_materialized_rounds(payloads: list) -> list:
    """真跑 polling.js 逐轮导出 vm.groups[].members —— 前端摘掉物化调用即在此现形。"""
    node = shutil.which("node")
    assert node, "node is required for the JS materialization guard"
    proc = subprocess.run(
        [
            node, "-e", _NODE_MATERIALIZE_PROBE,
            os.path.join(STATIC_ROOT, "shared", "polling.js"),
            bundle_file("commands.js"),
            json.dumps(payloads, ensure_ascii=False)
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert proc.returncode == 0, "JS materialization probe crashed: {}".format((proc.stderr or "").strip()[:800])
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_s3_js_materialization_coupled_to_python_mirror():
    """把 JS 实际跑出的 members 纳入 B ≡ A 比较面: full 物化 / delta 成员补丁重物化 /
    组行 upsert 重物化 / 未命中组沿用上一代 / 移除保留 hash 串, 逐轮与 DeltaClient 的缓存
    派生状态比对。Mirror 单靠 Python helper 现算两侧是假绿(F7), 本用例是真耦合守阵。
    """
    payloads = [
        {
            "rid": 1,
            "full": True,
            "groups":
                [
                    {
                        "key": "g1",
                        "count": 2,
                        "members": ["H1", "H2"]
                    },
                    {
                        "key": "g3",
                        "count": 2,
                        "members": ["H1", "H3"]
                    },  # H1 同属两组
                ],
            "torrents":
                [
                    {
                        "hash": "H1",
                        "name": "旧1",
                        "upspeed": 5
                    },
                    {
                        "hash": "H2",
                        "name": "旧2",
                        "upspeed": 6
                    },
                    {
                        "hash": "H3",
                        "name": "旧3",
                        "upspeed": 7
                    },
                ],
            "singles": [],
        },
        {
            "rid": 2,
            "full": False,
            "delta": {
                "torrents": [{
                    "hash": "H1",
                    "name": "新1"
                }]
            },
            "removed": {}
        },
        {
            "rid": 3,
            "full": False,
            "delta": {
                "groups": [{
                    "key": "g1",
                    "name": "仅改名"
                }]
            },
            "removed": {}
        },
        {
            "rid": 4,
            "full": False,
            "delta": {
                "torrents": [{
                    "hash": "H3",
                    "name": "新3"
                }]
            },
            "removed": {}
        },
        {
            "rid": 5,
            "full": False,
            "delta": {},
            "removed": {
                "torrents": ["H2"]
            }
        },
    ]
    c = DeltaClient("group")
    py_rounds = []
    for payload in payloads:
        c.apply(payload)
        py_rounds.append(_json_copy(c.derived_members))  # 快照: 后续轮就地 update 不改历史
    js_rounds = _js_materialized_rounds(payloads)
    assert len(js_rounds) == len(py_rounds)
    for i, (js, py) in enumerate(zip(js_rounds, py_rounds)):
        got = {row["key"]: row["members"] for row in js}
        assert got == py, "第 {} 拍 JS 实际 members 与 Python 派生缓存不等\n  JS = {}\n  Py = {}".format(i + 1, got, py)


# ---------- F2: 真实 /api/state 字段级载荷 -> polling.js 全量行状态 vs A 快照 ----------

_FAKE_H3 = "Show.H3.S01E01.720p.x264-GRP"


def _run_js_payload_probe(probe: str, payloads: list) -> list:
    """通用 node 探针: 把真实 ensure_state 载荷序列喂给 polling.js, 回逐轮导出的 VM 状态。"""
    node = shutil.which("node")
    assert node, "node is required for the JS payload guard"
    proc = subprocess.run(
        [
            node, "-e", probe,
            os.path.join(STATIC_ROOT, "shared", "polling.js"),
            bundle_file("commands.js"),
            json.dumps(payloads, ensure_ascii=False)
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert proc.returncode == 0, "JS payload probe crashed: {}".format((proc.stderr or "").strip()[:800])
    return json.loads(proc.stdout.strip().splitlines()[-1])


_NODE_STATE_ROWS_PROBE = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));   // polling.js(applyStateRows + 物化助手)
eval(fs.readFileSync(process.argv[2], "utf8"));   // commands.js 域聚合(同 S3 node 电池口径)
const P = window.AQB_POLL.methods;
const vm = Object.assign({}, P, {
  torrents: [], singles: [], groups: [],
  shows: { list: [], unrecognized: [] },
  pendingOps: {}, truthSnapshot: null,
});
const payloads = JSON.parse(process.argv[3]);
const rounds = [];
for (const p of payloads) {
  vm.applyStateRows(p);
  rounds.push({
    torrents: JSON.parse(JSON.stringify(vm.torrents)),
    singles: JSON.parse(JSON.stringify(vm.singles)),
    groups: JSON.parse(JSON.stringify(vm.groups)),
    shows: JSON.parse(JSON.stringify(vm.shows)),
  });
}
console.log(JSON.stringify(rounds));
"""

# S4c 零发布守阵: 真跑 polling.js 的 refresh 处理沿(updated 门控 -> applyStateRows -> lastRid 采纳),
# 不另写 JS 复刻门控 —— 把零轮 {rid, updated:false, full:false} 与紧随真变化代一起喂进去,
# 逐轮导出 lastRid/applyStateRows 调用次数/行状态, 与 A 快照及 Python DeltaClient 比对。
# 外部依赖(api/_versionSelfHeal/快照/乐观值/调度)全部替身, 只留产品真逻辑。
_NODE_S4C_REFRESH_PROBE = r"""
const fs = require("fs");
global.window = {};
global.performance = { now: () => 0 };
eval(fs.readFileSync(process.argv[1], "utf8"));   // polling.js(真实 updated 门控 + applyStateRows)
eval(fs.readFileSync(process.argv[2], "utf8"));   // commands.js
const P = window.AQB_POLL.methods;
const payloads = JSON.parse(process.argv[3]);
let idx = 0;
const vm = Object.assign({}, P, {
  torrents: [], singles: [], groups: [],
  shows: { list: [], unrecognized: [] },
  lastRid: null, viewMode: "group", selectedCount: 0,
  status: null, pollFails: 0, serviceDown: false,
  _refreshInFlight: false, _refreshQueued: false,
});
vm.api = async () => payloads[idx++];
vm._versionSelfHeal = () => false;
vm._altOverrideReconcile = () => {};
vm._snapshotTruth = () => {};
vm._expirePending = () => {};
vm.reapplyPending = () => {};
vm._maybeSearchRefresh = () => {};
vm.scheduleNext = () => {};
let applied = 0;
const origApply = vm.applyStateRows;
vm.applyStateRows = function (p) { applied++; return origApply.call(this, p); };
const rounds = [];
(async () => {
  for (let i = 0; i < payloads.length; i++) {
    const before = applied;
    await vm._refreshOnce();
    rounds.push({
      applied: applied - before,
      lastRid: vm.lastRid,
      torrents: JSON.parse(JSON.stringify(vm.torrents)),
      singles: JSON.parse(JSON.stringify(vm.singles)),
      groups: JSON.parse(JSON.stringify(vm.groups)),
      shows: JSON.parse(JSON.stringify(vm.shows)),
    });
  }
  console.log(JSON.stringify(rounds));
})().catch((e) => { console.error(e && e.stack || String(e)); process.exit(1); });
"""


def _real_payload_rounds(rt, client, drives):
    """基线 + 若干真实生产拍: 每拍驱动生产 -> 客户端按自身 rid 拿 /api/state -> B 合并 -> A 全量快照。"""
    payloads, snapshots = [], []
    for drive in [None] + list(drives):
        if drive is not None:
            drive()
        payload = rt.ensure_state(client.rid, client.view)
        payloads.append(payload)
        client.apply(payload)
        snapshots.append(rt.ensure_state(0, client.view))
    return payloads, snapshots


def _assert_js_rows_equal_a(js_rounds, snapshots, view):
    """逐轮比 JS 全量行状态与 A 快照(不只 members): 字段补丁叠加/剔除/重物化任一处出错即转红。"""
    assert len(js_rounds) == len(snapshots)
    for i, (js, a) in enumerate(zip(js_rounds, snapshots)):
        ctx = "第{}拍/{}视图".format(i + 1, view)
        for bucket in _VIEW_ARRAYS[view]:
            if bucket == "shows":
                got = {r["key"]: r for r in js["shows"]["list"]}
                exp = {r["key"]: r for r in a["shows"]["list"]}
                assert got == exp, "{}/shows.list 行状态不等\n  JS = {}\n  A = {}".format(ctx, got, exp)
                continue
            keyf = _ROW_KEYS[bucket]
            got = {r[keyf]: r for r in js[bucket]}
            # S4b: a["singles"] 是 hash 引用数组, 期望值必须先经 torrents 物化。
            exp = _derive_singles(a) if bucket == "singles" else {r[keyf]: r for r in a[bucket]}
            if bucket == "groups":
                assert set(got) == set(exp), "{}/groups 行键不等\n  JS = {}\n  A = {}".format(ctx, sorted(got), sorted(exp))
                for k in exp:
                    g_js = {kk: vv for kk, vv in got[k].items() if kk != "members"}
                    g_a = {kk: vv for kk, vv in exp[k].items() if kk != "members"}
                    assert g_js == g_a, "{}/groups[{}] 非成员字段不等\n  JS = {}\n  A = {}".format(ctx, k, g_js, g_a)
                got = {key: row["members"] for key, row in got.items()}
                exp = _derived_members(_rows_dict(a))
                assert got == exp, "{}/groups.members 派生拷贝不等\n  JS = {}\n  A = {}".format(ctx, got, exp)
            elif bucket == "singles":
                exp = _derive_singles(a)
                assert got == exp, "{}/singles 派生拷贝不等\n  JS = {}\n  A = {}".format(ctx, got, exp)
            else:
                assert got == exp, "{}/{} 行状态不等\n  JS = {}\n  A = {}".format(ctx, bucket, got, exp)


def test_s3_real_payload_js_rows_coupled_to_python_mirror():
    """真实 /api/state 字段级载荷喂 polling.js, 逐轮比 JS 全量行状态与 A 快照(不只 members)

    group 视图覆盖 成员字段补丁/未归组行补丁/新增/删除/HR 波次(全量重建做差仍回字段级);
    show 视图覆盖 剧行字段补丁 + 连带成员索引桶。字段补丁叠加、removed 剔除、组行重物化
    任一处出错即转红 —— 镜子 B ≡ A 单靠 Python helper 现算是假绿, 本用例真耦合前端。
    """
    store = make_store("H1", "H2")
    store.member_to_key["H1"] = ("R:\\D", )
    store.groups[("R:\\D", )] = ["H1"]
    store.group_sizes[("R:\\D", )] = {"H1": {"movie.mkv": 100}}
    rt = _delta_runtime(store)
    cg = DeltaClient("group")

    def beat_grouped():
        _beat(store, "H1", dlspeed=111)
        rt.mark_dirty()
        rt.flush_views()

    def beat_ungrouped():
        _beat(store, "H2", upspeed=222)
        rt.mark_dirty()
        rt.flush_views()

    def add_row():
        store.client.torrents["H3"] = FakeTorrent(hash="H3", name=_FAKE_H3, state="stalledUP")
        store.apply_sync(QbApi(store.client, store))
        rt.mark_dirty()
        rt.flush_views()

    def remove_row():
        store.client.torrents.pop("H2")
        store.apply_sync(QbApi(store.client, store))
        rt.mark_dirty()
        rt.flush_views()

    def hr_wave():
        rt._host.hr = SimpleNamespace(revision=7)
        rt.mark_dirty()
        rt.flush_views()

    drives = [beat_grouped, beat_ungrouped, add_row, remove_row, hr_wave]
    payloads, snapshots = _real_payload_rounds(rt, cg, drives)
    _assert_js_rows_equal_a(_run_js_payload_probe(_NODE_STATE_ROWS_PROBE, payloads), snapshots, "group")

    # show 视图: 本序列不改 name, 不触发 unrecognized 接缝(该接缝由 S6/S7 守阵单独覆盖)
    store2 = make_store("H1", "H2")
    rt2 = _delta_runtime(store2)
    cs = DeltaClient("show")

    def beat_show1():
        _beat(store2, "H1", dlspeed=333)
        rt2.mark_dirty()
        rt2.flush_views()

    def beat_show2():
        _beat(store2, "H2", dlspeed=444)
        rt2.mark_dirty()
        rt2.flush_views()

    payloads2, snapshots2 = _real_payload_rounds(rt2, cs, [beat_show1, beat_show2])
    _assert_js_rows_equal_a(_run_js_payload_probe(_NODE_STATE_ROWS_PROBE, payloads2), snapshots2, "show")


# ---------- S4b: singles hash 引用 + 派生拷贝镜子 ----------


def test_s4b_singles_hash_ref_derived_copy_mirror():
    """S4b/D10: 全量与增量 singles 都是 hash 引用; 未归组补丁只走 torrents 桶。

    Mirror 的 singles 派生拷贝在补丁到达后按 hash 反查 torrents 重物化, B ≡ A;
    同一载荷序列喂 polling.js 再比一次 JS 产物, 防 Python helper 单侧假绿。
    """
    store = make_store("H1", "H2")
    rt = _delta_runtime(store)
    cg = DeltaClient("group")
    m = Mirror(store, rt)
    rt.mark_dirty()
    m.publish()
    m.sync(cg)
    full = rt.ensure_state(0, "group")
    assert full["singles"] == ["H1", "H2"] and all(isinstance(h, str) for h in full["singles"])

    _beat(store, "H2", dlspeed=654)
    rt.mark_dirty()
    rt.flush_views()
    out = m.sync(cg)
    delta = out["resps"][0]
    assert delta["full"] is False
    assert set(delta["delta"]["singles"]) == {"H2"}
    assert all(isinstance(h, str) for h in delta["delta"]["singles"])
    assert any(r["hash"] == "H2" and r["dlspeed"] == 654 for r in delta["delta"]["torrents"])
    assert cg.derived_singles["H2"]["dlspeed"] == 654

    # 同一序列在真前端跑一遍: JS 物化拷贝与 A 全量物化值逐字段一致。
    store2 = make_store("H1", "H2")
    rt2 = _delta_runtime(store2)
    cg2 = DeltaClient("group")

    def beat_ungrouped():
        _beat(store2, "H2", dlspeed=654)
        rt2.mark_dirty()
        rt2.flush_views()

    payloads, snapshots = _real_payload_rounds(rt2, cg2, [beat_ungrouped])
    js_rounds = _run_js_payload_probe(_NODE_STATE_ROWS_PROBE, payloads)
    _assert_js_rows_equal_a(js_rounds, snapshots, "group")


def test_s4b_flat_only_field_patch_rematerializes_derived_singles():
    """F1 修后守阵: 平铺专属字段变化只走 torrents 桶, 派生 singles 仍须按 hash 重物化。

    total_size/content_path 只在 _seed_view(平铺 torrents 数组)里, 不在 _member_view(singles)
    里 —— 这一拍 delta.singles 为空, 只有 delta.torrents 带 H2 新值。comment/private 虽同为
    平铺专属字段, 但属扩展字段、FakeClient.sync_maindata 只回 REQUIRED_TORRENT_FIELDS, 增量轨
    走不到, 故用 required 段的平铺专属字段钉同一缝。polling.js:562-563 的 singlesRemat 对任意
    命中 d.torrents 的旧 singles hash 重物化, 镜子 B 必须同口径, 否则 B ≡ A 误红且该路径
    不被耦合。重物化条件回退成「仅 singles_add/rm」即红。
    """
    store = make_store("H1", "H2")
    rt = _delta_runtime(store)
    cg = DeltaClient("group")
    m = Mirror(store, rt)
    rt.mark_dirty()
    m.publish()
    m.sync(cg)

    _beat(store, "H2", total_size=999, content_path="/flat/only/2026")
    rt.mark_dirty()
    rt.flush_views()
    out = m.sync(cg)  # 内含 _assert_derived_singles: 旧条件下 B 留旧值即红
    delta = out["resps"][0]
    assert delta["full"] is False
    assert not delta["delta"].get("singles"), "平铺专属字段不应产生 delta.singles"
    assert not delta["removed"].get("singles")
    patched = [r for r in delta["delta"]["torrents"] if r["hash"] == "H2"]
    assert len(patched) == 1, delta
    assert patched[0]["total_size"] == 999 and patched[0]["content_path"] == "/flat/only/2026"
    assert cg.derived_singles["H2"]["total_size"] == 999
    assert cg.derived_singles["H2"]["content_path"] == "/flat/only/2026"

    # 同一序列喂真前端: JS 产物与 A 全量物化值逐字段一致(防 Python helper 单侧假绿)。
    store2 = make_store("H1", "H2")
    rt2 = _delta_runtime(store2)
    cg2 = DeltaClient("group")

    def beat_flat_only():
        _beat(store2, "H2", total_size=999, content_path="/flat/only/2026")
        rt2.mark_dirty()
        rt2.flush_views()

    payloads, snapshots = _real_payload_rounds(rt2, cg2, [beat_flat_only])
    assert not payloads[1]["delta"].get("singles")
    js_rounds = _run_js_payload_probe(_NODE_STATE_ROWS_PROBE, payloads)
    _assert_js_rows_equal_a(js_rounds, snapshots, "group")


# ---------- S7a: view=torrent 的 singles 派生拷贝接缝 ----------


def test_s7_torrent_view_single_hash_seam_across_group_delete():
    """S7a 接缝守阵: 种子页的增量也带 singles hash 引用, H 归组/删除不再留陈旧派生行。

    客户端先从 group 全量拿到 H 的 singles 行, 再停在 torrent 页逐拍收增量:
    归组代 removed.singles=[H]、解组代 delta.singles=[H]、删除代 removed.singles=[H]
    都由 polling.js 与 DeltaClient 消费, 与 A 全量物化一致(不变量 12: 明细仍从
    torrents 经 memberByHash 物化, 服务端只发 hash 引用)。
    """
    store, rt, m, ct, cg = _mirror(("H", ))
    key = ("R:\\D", )
    full_torrent = rt.ensure_state(0, "torrent")
    assert full_torrent["full"] is True and full_torrent["singles"] == ["H"]
    js_base = rt.ensure_state(0, "group")
    assert js_base["singles"] == ["H"]  # JS 起点: 别页留下的未归组行
    payloads = []

    def beat(mutate):
        mutate()
        rt.mark_dirty()
        rt.flush_views()
        out = m.sync(ct)  # 内含 B≡A: torrent 行 + singles 派生拷贝
        resp = out["resps"][0]
        assert resp["full"] is False
        payloads.append(resp)
        js_rounds = _run_js_payload_probe(_NODE_STATE_ROWS_PROBE, [js_base] + payloads)
        _assert_js_rows_equal_a([js_rounds[-1]], [out["full"]], "torrent")
        return resp, out

    def group_h():
        store.member_to_key["H"] = key
        store.groups[key] = ["H"]
        store.group_key_migrations = {key}
        store.delta_fields = {"H": frozenset({"category"})}

    resp, out = beat(group_h)
    assert resp["removed"]["singles"] == ["H"]
    assert "H" not in resp["delta"].get("singles", [])
    assert set(ct.derived_singles) == set(_derive_singles(out["full"]))

    def ungroup_h():
        store.groups.pop(key, None)
        store.member_to_key.pop("H", None)
        store.group_key_migrations = {key}
        store.delta_fields = {"H": frozenset({"category"})}

    resp, out = beat(ungroup_h)
    assert resp["delta"].get("singles") == ["H"]
    assert resp["removed"].get("singles") == []
    assert set(ct.derived_singles) == {"H"}

    def delete_h():
        store.by_hash.pop("H")
        store.last_removed = ["H"]
        store.delta_fields = {}

    resp, out = beat(delete_h)
    assert resp["removed"]["torrents"] == ["H"]
    assert resp["removed"]["singles"] == ["H"]
    assert set(ct.derived_singles) == set()


# ---------- S7b: D22 未识别列表前端消费接缝(已闭合) ----------

_NODE_SHOW_SEAM_PROBE = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));   // polling.js
eval(fs.readFileSync(process.argv[2], "utf8"));   // commands.js
const P = window.AQB_POLL.methods;
const vm = Object.assign({}, P, {
  torrents: [], singles: [], groups: [],
  shows: { list: [], unrecognized: [] },
  pendingOps: {}, truthSnapshot: null,
});
const payloads = JSON.parse(process.argv[3]);
const rounds = [];
for (const p of payloads) {
  vm.applyStateRows(p);
  rounds.push(JSON.parse(JSON.stringify(vm.shows.unrecognized)));
}
console.log(JSON.stringify(rounds));
"""


def _unrecognized_seam_payloads():
    """真实折叠面变化: 基线全量 + name 改噪音后的 show 增量; 回 (full, delta, A 未识别列表)。"""
    store = make_store("H1")
    rt = _delta_runtime(store)
    full = rt.ensure_state(0, "show")
    rid = full["rid"]
    _beat(store, "H1", name="1080p.x264")
    rt.mark_dirty()
    rt.flush_views()
    delta = rt.ensure_state(rid, "show")
    assert delta["full"] is False
    assert delta["delta"]["unrecognized"] == ["H1"]
    a_unrec = rt.ensure_state(0)["shows"]["unrecognized"]
    assert a_unrec == ["H1"]
    return full, delta, a_unrec


def test_s7_unrecognized_delta_seam_closed_in_js_and_mirror():
    """S7b 接缝闭合守阵: 服务端整份 delta.unrecognized 同时被 polling.js 与 DeltaClient 消费。

    任一侧漏消费即红: 镜子停在旧列表或 JS 停在旧列表都与 A 全量不一致。
    """
    full, delta, a_unrec = _unrecognized_seam_payloads()
    cs = DeltaClient("show")
    cs.apply(full)
    assert cs.unrecognized == []
    cs.apply(delta)
    assert cs.unrecognized == a_unrec
    js_rounds = _run_js_payload_probe(_NODE_SHOW_SEAM_PROBE, [full, delta])
    assert js_rounds == [[], a_unrec], "polling.js delta 分支须整份替换 unrecognized"
    assert js_rounds[-1] == cs.unrecognized


def test_s7_show_page_unrecognized_delta_matches_server_full():
    """原 strict xfail 翻转后的正式守阵: show 页增量后未识别列表与服务端全量逐项一致。"""
    full, delta, a_unrec = _unrecognized_seam_payloads()
    js_rounds = _run_js_payload_probe(_NODE_SHOW_SEAM_PROBE, [full, delta])
    assert js_rounds[-1] == a_unrec
    assert delta["delta"]["unrecognized"] == a_unrec


# ---------- S4c: 无净变化不发布的镜子语义(plan 26-12-05-0050 §04 / D9) ----------


def test_s4c_noop_round_mirror_stays_equivalent():
    """只有非展示字段变化的轮次零发布: Mirror.publish 回 None(不拿上一代条目冒充本代),
    两客户端 rid 不前进、B 通道不消费空代仍 ≡ A 全量快照; 紧随真变化照常增量落代。
    零发布响应连同真变化代喂 polling.js 真 refresh 探针: 逐轮比 JS 行状态/lastRid/applied
    与 A 快照及 Python DeltaClient —— 前端零轮误走 applyStateRows/误采纳 rid 即红。"""
    store, rt, m, ct, cg = _mirror(("H1", "H2"))
    rid = rt.group_view_ver
    cjs = DeltaClient("group")  # 新客户端 rid=0: 首拍必全量
    payloads, snapshots = [], []

    def collect():
        payload = rt.ensure_state(cjs.rid, cjs.view)
        payloads.append(payload)
        snapshots.append(rt.ensure_state(0, cjs.view))
        return payload

    # 基线全量拍
    base = collect()
    assert base["full"] is True and base["updated"] is True
    cjs.apply(base)

    _beat(store, "H1", completed=4242)
    rt.mark_dirty()
    assert m.publish() is None
    assert rt.group_view_ver == rid
    zero = collect()
    assert zero == {"rid": rid, "updated": False, "full": False}
    cjs.apply(zero)
    out = m.sync(ct, cg)
    assert out["resps"][0]["updated"] is False
    assert ct.rid == rid and cg.rid == rid
    _beat(store, "H1", dlspeed=999)
    rt.mark_dirty()
    entry = m.publish()
    assert entry is not None and set(entry["upsert"]["torrent"]) == {"H1"}
    true_payload = collect()
    assert true_payload["full"] is False and true_payload["updated"] is True
    cjs.apply(true_payload)
    out = m.sync(ct, cg)
    assert out["resps"][0]["full"] is False

    # 真跑前端: 三段载荷过 polling.js 的 refresh 处理沿, 逐轮钉住零轮不应用/不推进 rid。
    js_rounds = _run_js_payload_probe(_NODE_S4C_REFRESH_PROBE, payloads)
    assert len(js_rounds) == len(payloads)
    replay = DeltaClient("group")
    for i, (p, js, a) in enumerate(zip(payloads, js_rounds, snapshots)):
        replay.apply(p)
        assert js["lastRid"] == replay.rid == a["rid"] == p[
            "rid"], "第{}拍 rid 分叉\n  JS = {}\n  Py = {}\n  A = {}".format(i + 1, js["lastRid"], replay.rid, a["rid"])
        assert js["applied"] == (0 if p["updated"] is False else
                                 1), "第{}拍 applyStateRows 调用数不对: {}".format(i + 1, js["applied"])
    _assert_js_rows_equal_a(js_rounds, snapshots, "group")
