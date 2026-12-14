"""test_transfer_orchestrator 测试计划: 转移执行层编排器(状态门/跳检/验证/删源, 全 mock 不联网)

## 测试计划(每个测试函数一条)
- test_gate_blocks_download_pipeline_states: 7 个下载管线态逐条拦截 -> 跳过 + BLOCKED_STATE, 不发起添加不删源
- test_gate_blocks_missing_files: 源 missingFiles -> 跳过 + MISSING_FILES
- test_gate_blocks_unknown_state: 白名单外状态(moving/空)保守拦截 -> BLOCKED_STATE
- test_gate_allows_up_family: UP 家族 7 态全放行 -> 走到添加且删除源
- test_gate_allows_paused_dl_states: pausedDL/stoppedDL 放行(未完成走非跳检通路, skip_check=False)
- test_gate_allows_error_state_by_progress: error 态按完成度走通用规则(100% 放行)
- test_skip_check_degrades_incomplete: 未完成 + 跳检开 -> 降级 skip_check=False 且结果注明
- test_skip_check_kept_for_complete: progress==1.0 且跳检开 -> skip_check=True
- test_skip_check_disabled_always_false: 跳检关 -> 完成与否恒 skip_check=False 且无降级注明
- test_verify_success_on_hash_appearance: 第 N 轮才查到 + 正常态 -> 成功并删源(轮询生效, 期间有 sleep)
- test_verify_timeout_keeps_source: 目标恒查无 -> 验证超时失败, 源保留, sleep 按 poll_interval 节拍
- test_verify_failure_keeps_add_receipt_details: 验证失败回执保留 add 受理详情与降级注明
  (issue 26-11-07-0527 #21): 目标侧该种子已随 add 受理, 回执按 添加详情/验证失败/源已保留 全链拼装
- test_verify_target_error_state: 目标 error / missingFiles 态 -> TARGET_ERROR 失败, 源保留
- test_verify_unsupported_adapter: 适配器无 find_torrent 扩展点 -> VERIFY_UNSUPPORTED, 不删源
- test_duplicate_skips_and_keeps_source: 已存在(SKIPPED) -> 结果跳过 + DUPLICATE, 源保留
- test_delete_source_only_removes_task: 删源调用恒 delete_files=False(只删任务不删文件)
- test_keep_source_flag_skips_delete: 仅本次保留源种子 -> 不删源且原因注明
- test_delete_source_failure_keeps_success: 删源抛异常 -> 仍 SUCCESS 且带 SOURCE_DELETE_FAILED 码并注明
  "源删除失败, 源已保留", 不落 UNEXPECTED(issue 26-11-03-0824; D11 前端据此不把源未删行移出选择)
- test_path_map_first_rule_wins: 两条规则都命中前缀 -> 只第一条生效
- test_path_map_no_match_or_empty_passthrough: 空映射/无命中 -> 保存路径原样
- test_map_save_path_sep_norm_fwd_from_hits_backslash_sp: 正斜杠 from 对反斜杠 save_path
  命中(issue 26-11-01-0334)—— 归一空间比对, 原串前缀替换(to 原样不归一)
- test_map_save_path_sep_norm_bwd_from_hits_fwdslash_sp: 反斜杠 from 对正斜杠 save_path
  命中(双向同语义)
- test_map_save_path_sep_norm_miss_kept: 归一后仍非真前缀(内容不同)不命中 -> 原样
- test_map_save_path_sep_norm_exact_still_hits: 同形态精确匹配不回归
- test_map_save_path_sep_norm_first_rule_wins: 混分隔符两条规则都命中 -> 首条生效
- test_map_save_path_empty_from_or_sp_unchanged: 空 from 规则跳过 / 空 save_path 不动(既有行为不变)
- test_batch_continues_after_skipped_seed: [成功, 被门拦, 成功] -> 3 条结果顺序完整
- test_batch_unexpected_exception_does_not_interrupt: 单种子添加抛未预期异常 -> 本条失败其余照常
- test_after_state_paused_pauses_before_delete: after_state=paused -> 暂停目标且发生在删源之前
- test_after_state_paused_failure_noted: 暂停失败 -> 仍成功但原因注明
- test_after_state_keep_never_pauses: 默认 keep -> 不调用暂停
- test_export_failure_keeps_source: export 抛异常 -> EXPORT_FAILED, 不发起添加不删源
- test_source_read_failure: maindata 查无/查询故障 -> SOURCE_READ_FAILED, 不删源
- test_field_collection_respects_switches: 字段开关逐键生效(关的键不下发), save_path 锁死恒采集, infohash 探针在
- test_field_collection_maps_maindata_keys: 字段键 -> 源 maindata 键映射(ratio_limit/dl_limit 等)
- test_field_of_attr_record_value_and_none_default: 属性式记录(对象属性优先)取值; 属性值为 None 回落 default
- test_field_of_plain_object_returns_default: 既无属性也无 get 的裸对象 -> 返回 default(不炸)
- test_batch_prepare_failure_settles_entry_and_continues: 单种子准备阶段抛未预期异常 -> run_batch 兜底
  结算 UNEXPECTED, 源保留, 批次不中断
- test_ignored_fields_noted_in_reason: 目标降级忽略字段 -> 成功回执注明「目标不支持已忽略字段」
- test_field_collection_skips_missing_maindata_values: 开关开但源 maindata 值为 None/缺失 -> 该键不下发, 其余照常
- test_result_receipt_shape: to_receipt() = {hash, 状态(中文三态), 原因, status(英文三态), code(结果码/成功空)}; label 单点
- test_empty_hashes_skips_adapter: 空 hashes -> 空结果且不实例化适配器
- test_auth_failure_classified: 添加失败原因含"登录失败" -> AUTH_FAILED; 其余 -> ADD_FAILED

## 测试计划: S1 拆分面(计划 26-11-20-0127: produce_transfer_job / run_verify_job / run_batch 组合)
- test_produce_settles_source_read_failure: 生产段源查无 -> 已结算 FAILED/SOURCE_READ_FAILED(不产出作业)
- test_produce_settles_gate_blocked: 生产段门拦(下载管线态) -> 已结算 SKIPPED/BLOCKED_STATE
- test_produce_settles_export_failure: 生产段导出失败 -> 已结算 FAILED/EXPORT_FAILED
- test_produce_returns_verify_job_fields: 门过 -> 验证作业逐字段(hash/source_hash/plan/keep_source/after_state/notes)
- test_produce_job_dual_hash_split: 源 maindata hash 与入参 hash 不同 -> 作业双 hash 分置(回执键=入参/操作键=源)
- test_produce_runs_without_adapter: 生产段零适配器依赖(create_adapter 间谍工厂记录调用, 零命中; 误调即红)
- test_worker_success_leaves_delete_to_caller: worker 验证成功 -> SUCCESS 但不删源不碰 qb_api(after_state=keep 不暂停)
- test_worker_paused_pauses_target: after_state=paused 作业 -> worker 调暂停, 删源仍不在 worker 侧
- test_worker_pause_failure_noted: 暂停失败 -> 仍 SUCCESS 但注记「目标暂停失败」
- test_worker_keep_source_note_order: keep_source 作业注记字节序: add 受理 -> 忽略字段 -> 保留源种子 -> 暂停失败
- test_worker_duplicate_skips: add SKIPPED -> SKIPPED/DUPLICATE + 源已保留(worker 侧即终态)
- test_worker_add_failed_classified: add 失败 -> AUTH_FAILED/ADD_FAILED + 源已保留(分类单点沿用)
- test_worker_add_exception_settles_unexpected: add 抛异常 -> UNEXPECTED「目标添加调用异常」(worker 侧兜底)
- test_worker_verify_timeout_keeps_add_details: 验证超时 -> add 详情/降级注明/验证超时/源已保留 全链拼装
- test_worker_verify_target_error: 目标 error/missingFiles -> TARGET_ERROR(worker 侧即终态)
- test_worker_unsupported_adapter: 适配器无 find_torrent -> VERIFY_UNSUPPORTED(绝不无验证删源)
- test_worker_job_notes_flow_into_reason: job.notes 非空 -> 拼进 reason 首段(S2 注记面不被吞)
- test_run_batch_settled_path_skips_worker: run_batch 已结算种子不进 worker 侧(add/find 零调用)
- test_run_batch_job_path_deletes_with_job_source_hash: 作业路径 worker 成功后 run_batch 按 source_hash 删源(只删任务)
"""
from __future__ import annotations

from dataclasses import replace
from typing import Dict, List, Optional

import pytest

import auto_qb.transfer.orchestrator as orchestrator_module
from auto_qb.config import TRANSFER_FIELD_KEYS, TransferPathMapEntry, TransferTargetConfig
from auto_qb.transfer.adapters import AddResult
from auto_qb.transfer.orchestrator import (
    TorrentTransferResult,
    TransferOutcomeCode,
    TransferOrchestrator,
    TransferStatus,
    TransferVerifyJob,
    _field_of,
    map_save_path,
)

HASH_A = "a" * 40
HASH_B = "b" * 40
HASH_C = "c" * 40
EXPORT_BYTES = b"torrent-bytes"

# ---------- 替身(不联网) ----------


def _make_target(**overrides) -> TransferTargetConfig:
    values = dict(
        name="目标A",
        type="qb",
        base_url="http://127.0.0.1:8081",
        username="user",
        password="pass",
        enabled=True,
    )
    values.update(overrides)
    return TransferTargetConfig(**values)


def _source_record(hash_: str = HASH_A, state: str = "stalledUP", progress: float = 1.0, **extra) -> Dict[str, object]:
    record: Dict[str, object] = {
        "hash": hash_,
        "state": state,
        "progress": progress,
        "save_path": "D:/data/Torrents",
        "category": "tv",
        "tags": ["zE01", "grp"],
        "ratio_limit": 2.0,
        "seeding_time_limit": 0,
        "up_limit": -1,
        "dl_limit": -1,
        "super_seeding": False,
    }
    record.update(extra)
    return record


class _FakeQbApi:
    """主 qB QbApi 替身: 只实现 orchestrator 消费的三个方法(读源/导出/删源)"""
    def __init__(
        self,
        torrents: Optional[Dict[str, Dict[str, object]]] = None,
        export_error=None,
        info_error=None,
        delete_error=None,
    ):
        self.torrents = dict(torrents or {})
        self.export_error = export_error
        self.info_error = info_error
        self.delete_error = delete_error
        self.deletions: List[tuple] = []  # (torrent_hashes, delete_files)

    def torrents_info(self, torrent_hashes=None, **kwargs):
        if self.info_error is not None:
            raise self.info_error
        record = self.torrents.get(str(torrent_hashes).lower())
        return [record] if record is not None else []

    def torrents_export(self, torrent_hash, **kwargs):
        if self.export_error is not None:
            raise self.export_error
        return EXPORT_BYTES

    def torrents_delete(self, torrent_hashes=None, delete_files=False, **kwargs):
        self.deletions.append((torrent_hashes, delete_files))
        if self.delete_error is not None:
            raise self.delete_error


class _FakeAdapter:
    """目标适配器替身: 脚本化 add 结果 / find_torrent 出现序列 / 暂停成败"""
    def __init__(
        self,
        add_results: Optional[List] = None,
        find_sequence: Optional[List] = None,
        pause_ok: bool = True,
        add_error: Optional[Exception] = None,
        with_find: bool = True,
    ):
        self.add_calls: List[Dict[str, object]] = []
        self.pause_calls: List[str] = []
        self.find_calls: List[str] = []
        self._add_results = list(add_results or [])
        self._add_error = add_error
        self._find_sequence = list(find_sequence) if find_sequence is not None else None
        self._pause_ok = pause_ok
        if with_find:
            self.find_torrent = self._find_torrent  # 无该属性 = 不支持验证(VERIFY_UNSUPPORTED 用例)

    def capabilities(self) -> set:
        return set(TRANSFER_FIELD_KEYS)

    def add_torrent(self, data: bytes, fields: Dict[str, object], skip_check: bool) -> AddResult:
        self.add_calls.append({"data": data, "fields": dict(fields), "skip_check": skip_check})
        if self._add_error is not None:
            raise self._add_error
        if self._add_results:
            return self._add_results.pop(0)
        return AddResult.added("目标已受理", infohash=str(fields.get("infohash", "")))

    def _find_torrent(self, infohash: str):
        self.find_calls.append(infohash)
        if self._find_sequence is None:
            return {"hash": infohash, "state": "stoppedUP"}
        if not self._find_sequence:
            return None
        return self._find_sequence.pop(0)

    def pause_torrent(self, infohash: str) -> bool:
        self.pause_calls.append(infohash)
        return self._pause_ok


def _run(
    monkeypatch,
    qb_api: _FakeQbApi,
    target: TransferTargetConfig,
    hashes,
    keep_source=False,
    adapter=None,
    sleeps=None
):
    """构造编排器 + 注入替身 adapter, 跑一批; sleeps 列表收集验证轮询的 sleep 节拍"""
    fake_adapter = adapter if adapter is not None else _FakeAdapter()
    monkeypatch.setattr(orchestrator_module, "create_adapter", lambda target: fake_adapter)
    orchestrator = TransferOrchestrator(
        qb_api,
        sleep=(lambda s: sleeps.append(s)) if sleeps is not None else (lambda s: None),
        verify_timeout=1.0,
        poll_interval=0.25,
    )
    results = orchestrator.run_batch(target, hashes, keep_source=keep_source)
    return results, fake_adapter


def _full_torrent(h: str = HASH_A, **extra) -> Dict[str, object]:
    return _source_record(hash_=h, **extra)


def _added_with_found(find_state: str = "stoppedUP") -> tuple:
    """默认可成功的一批: qb 有源记录 + adapter 默认 ADDED + 目标立即查得正常态"""
    return _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}
                     ), _FakeAdapter(find_sequence=[{
                         "hash": HASH_A,
                         "state": find_state
                     }])


def _produce_stage(qb_api, target=None, hash_: str = HASH_A, keep_source: bool = False):
    """生产段直跑(不建/不碰适配器, 不 monkeypatch create_adapter): 返回 (orchestrator, qb替身, stage)"""
    orch = TransferOrchestrator(
        qb_api,
        sleep=lambda s: None,
        verify_timeout=1.0,
        poll_interval=0.25,
    )
    tgt = target if target is not None else _make_target()
    stage = orch.produce_transfer_job(tgt, hash_, keep_source=keep_source)
    return orch, qb_api, stage


# ---------- 状态门矩阵 ----------


@pytest.mark.parametrize(
    "state", ["metaDL", "downloading", "stalledDL", "queuedDL", "checkingDL", "allocating", "forcedDL"]
)
def test_gate_blocks_download_pipeline_states(monkeypatch, state):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(state=state)})
    results, adapter = _run(monkeypatch, qb, _make_target(), [HASH_A])
    assert len(results) == 1
    result = results[0]
    assert result.status is TransferStatus.SKIPPED
    assert result.code is TransferOutcomeCode.BLOCKED_STATE
    assert state in result.reason
    assert adapter.add_calls == []  # 不发起添加
    assert qb.deletions == []  # 不碰源


def test_gate_blocks_missing_files(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(state="missingFiles")})
    results, adapter = _run(monkeypatch, qb, _make_target(), [HASH_A])
    assert results[0].status is TransferStatus.SKIPPED
    assert results[0].code is TransferOutcomeCode.MISSING_FILES
    assert adapter.add_calls == [] and qb.deletions == []


@pytest.mark.parametrize("state", ["moving", ""])
def test_gate_blocks_unknown_state(monkeypatch, state):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(state=state)})
    results, adapter = _run(monkeypatch, qb, _make_target(), [HASH_A])
    assert results[0].status is TransferStatus.SKIPPED
    assert results[0].code is TransferOutcomeCode.BLOCKED_STATE
    assert adapter.add_calls == []


@pytest.mark.parametrize(
    "state", ["uploading", "stalledUP", "pausedUP", "stoppedUP", "queuedUP", "forcedUP", "checkingUP"]
)
def test_gate_allows_up_family(monkeypatch, state):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(state=state)})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.SUCCESS
    assert len(adapter.add_calls) == 1
    assert qb.deletions == [(HASH_A, False)]


@pytest.mark.parametrize("state", ["pausedDL", "stoppedDL"])
def test_gate_allows_paused_dl_states(monkeypatch, state):
    # 未完成但暂停: 放行, 且因未完成被降级为校验添加(D8)
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(state=state, progress=0.5)})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.SUCCESS
    assert adapter.add_calls[0]["skip_check"] is False
    assert "未完成, 已自动改为校验添加" in results[0].reason


def test_gate_allows_error_state_by_progress(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(state="error", progress=1.0)})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.SUCCESS
    assert len(adapter.add_calls) == 1


# ---------- 跳检决策 ----------


def test_skip_check_degrades_incomplete(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(progress=0.5)})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert adapter.add_calls[0]["skip_check"] is False
    assert "未完成, 已自动改为校验添加" in results[0].reason


def test_skip_check_kept_for_complete(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(progress=1.0)})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert adapter.add_calls[0]["skip_check"] is True
    assert "未完成" not in results[0].reason


@pytest.mark.parametrize("progress", [1.0, 0.5])
def test_skip_check_disabled_always_false(monkeypatch, progress):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(progress=progress)})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    results, _ = _run(monkeypatch, qb, _make_target(skip_check=False), [HASH_A], adapter=adapter)
    assert adapter.add_calls[0]["skip_check"] is False
    assert "未完成" not in results[0].reason


# ---------- 验证轮询三态 ----------


def test_verify_success_on_hash_appearance(monkeypatch):
    # 前 3 轮查无, 第 4 轮出现且正常态 -> 成功并删源; 期间按 poll_interval 节拍 sleep
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(find_sequence=[None, None, None, {"hash": HASH_A, "state": "stoppedUP"}], )
    sleeps: List[float] = []
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter, sleeps=sleeps)
    assert results[0].status is TransferStatus.SUCCESS
    assert qb.deletions == [(HASH_A, False)]
    assert sleeps == [0.25] * 3


def test_verify_timeout_keeps_source(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(find_sequence=[])  # 恒查无
    sleeps: List[float] = []
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter, sleeps=sleeps)
    assert results[0].status is TransferStatus.FAILED
    assert results[0].code is TransferOutcomeCode.VERIFY_TIMEOUT
    assert "超时" in results[0].reason and "源已保留" in results[0].reason
    assert qb.deletions == []  # 源保留
    # verify_timeout=1.0 / poll_interval=0.25 -> 恰 4 拍后判超时(不真等)
    assert sleeps == [0.25] * 4


def test_verify_failure_keeps_add_receipt_details(monkeypatch):
    """验证失败回执保留 add 受理详情与降级注明(issue 26-11-07-0527 #21)

    目标侧该种子已随 add 受理落地: 回执若只报"验证超时...源已保留", 用户无从知道
    目标侧已有该种子(重试虽安全落 DUPLICATE 跳过, 信息面仍误导)。reason 须按
    添加受理详情 -> 降级注明 -> 验证失败 -> 源已保留 全链拼装, 不丢前置段。
    """
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(progress=0.5)})  # 未完成 -> 降级校验添加
    adapter = _FakeAdapter(
        add_results=[AddResult.added("目标已受理(成功 1 / 失败 0 / 待定 0)")],
        find_sequence=[],  # 恒查无 -> 验证超时
    )
    results, _ = _run(monkeypatch, qb, _make_target(skip_check=True), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.FAILED
    assert results[0].code is TransferOutcomeCode.VERIFY_TIMEOUT
    assert "目标已受理(成功 1 / 失败 0 / 待定 0)" in results[0].reason  # add 受理详情保留
    assert "未完成, 已自动改为校验添加" in results[0].reason  # 降级注明保留
    assert "验证超时" in results[0].reason  # 验证失败原因仍在
    assert "源已保留" in results[0].reason
    assert qb.deletions == []  # 源保留


@pytest.mark.parametrize("state", ["error", "missingFiles"])
def test_verify_target_error_state(monkeypatch, state):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": state}])
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.FAILED
    assert results[0].code is TransferOutcomeCode.TARGET_ERROR
    assert state in results[0].reason
    assert qb.deletions == []


def test_verify_unsupported_adapter(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(with_find=False)  # 无 find_torrent 扩展点
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.FAILED
    assert results[0].code is TransferOutcomeCode.VERIFY_UNSUPPORTED
    assert qb.deletions == []  # 绝不无验证删源


# ---------- 已存在 / 删源语义 ----------


def test_duplicate_skips_and_keeps_source(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(add_results=[AddResult.skipped("目标已存在(响应: Fails.)")])
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.SKIPPED
    assert results[0].code is TransferOutcomeCode.DUPLICATE
    assert "源已保留" in results[0].reason
    assert qb.deletions == []


def test_delete_source_only_removes_task(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.SUCCESS
    # 不变量: 只删任务, delete_files 恒 False
    assert qb.deletions == [(HASH_A, False)]


def test_keep_source_flag_skips_delete(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], keep_source=True, adapter=adapter)
    assert results[0].status is TransferStatus.SUCCESS
    assert "保留源种子" in results[0].reason
    assert qb.deletions == []


def test_delete_source_failure_keeps_success(monkeypatch):
    """删源抛异常: 目标侧已验证成功, 整条仍 SUCCESS 并注明源已保留, 不落 UNEXPECTED(issue 26-11-03-0824)"""
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}, delete_error=RuntimeError("connection reset"))
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.SUCCESS
    # 成功不翻盘成 FAILED/UNEXPECTED, 但带独立码让前端区分「源未删」(D11 prune 闸)
    assert results[0].code is TransferOutcomeCode.SOURCE_DELETE_FAILED
    assert "源删除失败" in results[0].reason
    assert "源已保留" in results[0].reason
    assert qb.deletions == [(HASH_A, False)]  # 删源调用确已发起(delete_files 恒 False)


# ---------- 路径映射 ----------


def test_path_map_first_rule_wins(monkeypatch):
    rules = (
        TransferPathMapEntry(src="D:/data", dst="E:/seed"),
        TransferPathMapEntry(src="D:/data/Torrents", dst="F:/other"),
    )
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    results, _ = _run(monkeypatch, qb, _make_target(path_map=rules), [HASH_A], adapter=adapter)
    assert adapter.add_calls[0]["fields"]["save_path"] == "E:/seed/Torrents"


@pytest.mark.parametrize(
    "rules",
    [
        (),  # 空映射 = 原样
        (TransferPathMapEntry(src="X:/elsewhere", dst="Y:"), ),  # 无命中 = 原样
    ],
)
def test_path_map_no_match_or_empty_passthrough(monkeypatch, rules):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    _run(monkeypatch, qb, _make_target(path_map=rules), [HASH_A], adapter=adapter)
    assert adapter.add_calls[0]["fields"]["save_path"] == "D:/data/Torrents"


# ---------- 路径映射: 分隔符归一比对(issue 26-11-01-0334, 纯函数直测) ----------


def test_map_save_path_sep_norm_fwd_from_hits_backslash_sp():
    """正斜杠 from 对反斜杠 save_path 命中: 归一空间比对, 原串前缀替换(to 原样不归一)"""
    got = map_save_path(r"D:\data\seeds\tr-map", [TransferPathMapEntry(src="D:/data/seeds", dst="X:/alias")])
    assert got == "X:/alias" + r"\tr-map"


def test_map_save_path_sep_norm_bwd_from_hits_fwdslash_sp():
    """反斜杠 from 对正斜杠 save_path 命中(双向同语义)"""
    got = map_save_path("D:/data/seeds/tr-map", [TransferPathMapEntry(src=r"D:\data\seeds", dst=r"X:\alias")])
    assert got == r"X:\alias/tr-map"


def test_map_save_path_sep_norm_miss_kept():
    """归一后仍非真前缀(内容不同)不命中 -> 原样"""
    rules = [TransferPathMapEntry(src="D:/data/other", dst="X:/alias")]
    assert map_save_path(r"D:\data\seeds\tr-map", rules) == r"D:\data\seeds\tr-map"
    # 归一不能把"真前缀"放宽成任意重叠: seeds != seedx
    assert map_save_path("D:/data/seedx/tr-map", [TransferPathMapEntry(src=r"D:\data\seeds", dst="X:/alias")]) \
        == "D:/data/seedx/tr-map"


def test_map_save_path_sep_norm_exact_still_hits():
    """同形态精确匹配不回归(修复前后同行为)"""
    assert map_save_path("D:/data/seeds/tr-map", [TransferPathMapEntry(src="D:/data/seeds", dst="X:/alias")]) \
        == "X:/alias/tr-map"
    assert map_save_path(r"D:\data\seeds\tr-map", [TransferPathMapEntry(src=r"D:\data\seeds", dst=r"X:\alias")]) \
        == r"X:\alias\tr-map"


def test_map_save_path_sep_norm_first_rule_wins():
    """混分隔符两条规则都命中 -> 首条生效(有序语义不变)"""
    rules = (
        TransferPathMapEntry(src=r"D:\data", dst="Y:/first"),
        TransferPathMapEntry(src="D:/data/seeds", dst="Z:/second"),
    )
    assert map_save_path("D:/data/seeds/tr-map", rules) == "Y:/first/seeds/tr-map"


def test_map_save_path_empty_from_or_sp_unchanged():
    """空 from 规则跳过 / 空 save_path 不动(既有边界行为不变)"""
    assert map_save_path("D:/a", [TransferPathMapEntry(src="", dst="X:")]) == "D:/a"
    assert map_save_path("", [TransferPathMapEntry(src="D:/a", dst="X:")]) == ""


# ---------- 批次行为(D6) ----------


def test_batch_continues_after_skipped_seed(monkeypatch):
    qb = _FakeQbApi(
        torrents={
            HASH_A.lower(): _full_torrent(HASH_A),
            HASH_B.lower(): _full_torrent(HASH_B, state="downloading"),  # 门拦
            HASH_C.lower(): _full_torrent(HASH_C),
        }
    )
    adapter = _FakeAdapter(
        find_sequence=[{
            "hash": HASH_A,
            "state": "stoppedUP"
        }, None, {
            "hash": HASH_C,
            "state": "stoppedUP"
        }]
    )
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A, HASH_B, HASH_C], adapter=adapter)
    assert [r.hash for r in results] == [HASH_A, HASH_B, HASH_C]
    assert [r.status for r in results] == [TransferStatus.SUCCESS, TransferStatus.SKIPPED, TransferStatus.SUCCESS]
    assert qb.deletions == [(HASH_A, False), (HASH_C, False)]


def test_batch_prepare_failure_settles_entry_and_continues(monkeypatch):
    # 准备阶段(非添加调用)抛未预期异常 -> run_batch 的单种子兜底, 源保留, 批次继续
    qb = _FakeQbApi(
        torrents={
            HASH_A.lower(): _full_torrent(HASH_A, progress="abc"),  # float("abc") 未预期 ValueError
            HASH_B.lower(): _full_torrent(HASH_B),
        }
    )
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_B, "state": "stoppedUP"}])
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A, HASH_B], adapter=adapter)
    assert [r.status for r in results] == [TransferStatus.FAILED, TransferStatus.SUCCESS]
    assert results[0].code is TransferOutcomeCode.UNEXPECTED
    assert "未预期异常" in results[0].reason
    assert len(adapter.add_calls) == 1  # 异常条目没走到添加
    assert qb.deletions == [(HASH_B, False)]  # 异常条目源保留


def test_batch_unexpected_exception_does_not_interrupt(monkeypatch):
    qb = _FakeQbApi(
        torrents={
            HASH_A.lower(): _full_torrent(HASH_A),
            HASH_B.lower(): _full_torrent(HASH_B),
            HASH_C.lower(): _full_torrent(HASH_C)
        }
    )
    adapter = _FakeAdapter(
        add_results=[AddResult.added("ok")],
        find_sequence=[{
            "hash": HASH_A,
            "state": "stoppedUP"
        }, None, {
            "hash": HASH_C,
            "state": "stoppedUP"
        }],
        add_error=None,
    )
    # 第二条 add 抛未预期异常 -> 本条失败, 第三条照常
    original_add = adapter.add_torrent

    def flaky_add(data, fields, skip_check):
        if fields.get("infohash") == HASH_B:
            raise RuntimeError("boom")
        return original_add(data, fields, skip_check)

    adapter.add_torrent = flaky_add
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A, HASH_B, HASH_C], adapter=adapter)
    assert [r.status for r in results] == [TransferStatus.SUCCESS, TransferStatus.FAILED, TransferStatus.SUCCESS]
    assert results[1].code is TransferOutcomeCode.UNEXPECTED
    assert qb.deletions == [(HASH_A, False), (HASH_C, False)]  # 失败条目源保留


# ---------- after_state(D9) ----------


def test_after_state_paused_pauses_before_delete(monkeypatch):
    events: List[str] = []
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})

    original_delete = qb.torrents_delete

    def noting_delete(torrent_hashes=None, delete_files=False, **kwargs):
        events.append("delete")
        original_delete(torrent_hashes=torrent_hashes, delete_files=delete_files, **kwargs)

    qb.torrents_delete = noting_delete

    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    original_pause = adapter.pause_torrent

    def noting_pause(infohash):
        events.append("pause")
        return original_pause(infohash)

    adapter.pause_torrent = noting_pause
    results, _ = _run(monkeypatch, qb, _make_target(after_state="paused"), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.SUCCESS
    assert adapter.pause_calls == [HASH_A]
    assert events == ["pause", "delete"]  # 验证成功后、删源前


def test_after_state_paused_failure_noted(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}], pause_ok=False)
    results, _ = _run(monkeypatch, qb, _make_target(after_state="paused"), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.SUCCESS  # 暂停失败不回滚已成功的转移
    assert "暂停失败" in results[0].reason
    assert qb.deletions == [(HASH_A, False)]


def test_after_state_keep_never_pauses(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.SUCCESS
    assert adapter.pause_calls == []


# ---------- 源读取 / 导出失败 ----------


def test_export_failure_keeps_source(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}, export_error=RuntimeError("export boom"))
    results, adapter = _run(monkeypatch, qb, _make_target(), [HASH_A])
    assert results[0].status is TransferStatus.FAILED
    assert results[0].code is TransferOutcomeCode.EXPORT_FAILED
    assert adapter.add_calls == [] and qb.deletions == []


def test_source_read_failure(monkeypatch):
    qb = _FakeQbApi(torrents={})  # 查无此 hash
    results, adapter = _run(monkeypatch, qb, _make_target(), [HASH_A])
    assert results[0].status is TransferStatus.FAILED
    assert results[0].code is TransferOutcomeCode.SOURCE_READ_FAILED
    assert adapter.add_calls == [] and qb.deletions == []

    qb_error = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}, info_error=RuntimeError("net down"))
    results_error, _ = _run(monkeypatch, qb_error, _make_target(), [HASH_A])
    assert results_error[0].code is TransferOutcomeCode.SOURCE_READ_FAILED


# ---------- 字段采集 ----------


def test_field_collection_respects_switches(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    fields_off = {key: (key in ("save_path", "category")) for key in TRANSFER_FIELD_KEYS}
    _run(monkeypatch, qb, _make_target(fields=fields_off), [HASH_A], adapter=adapter)
    sent = adapter.add_calls[0]["fields"]
    assert sent["save_path"] == "D:/data/Torrents"  # 锁死恒采集
    assert sent["category"] == "tv"
    assert "tags" not in sent and "share_ratio_limit" not in sent
    assert "seeding_time_limit" not in sent and "up_limit" not in sent
    assert "down_limit" not in sent and "super_seeding" not in sent
    assert sent["infohash"] == HASH_A  # 探针键恒在


def test_field_collection_maps_maindata_keys(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    all_on = {key: True for key in TRANSFER_FIELD_KEYS}  # 模板默认关超级做种, 映射用例全开
    _run(monkeypatch, qb, _make_target(fields=all_on), [HASH_A], adapter=adapter)
    sent = adapter.add_calls[0]["fields"]
    assert sent["tags"] == ["zE01", "grp"]
    assert sent["share_ratio_limit"] == 2.0  # <- maindata ratio_limit
    assert sent["seeding_time_limit"] == 0
    assert sent["up_limit"] == -1
    assert sent["down_limit"] == -1  # <- maindata dl_limit
    assert sent["super_seeding"] is False


# ---------- 字段读取纯函数(_field_of) ----------


class _AttrRecord:
    """属性式记录替身(qbittorrent-api TorrentDictionary / store TorrentRecord 的属性侧形态)"""
    def __init__(self, **attrs):
        for k, v in attrs.items():
            setattr(self, k, v)


def test_field_of_attr_record_value_and_none_default():
    rec = _AttrRecord(category="tv", tags=None)
    assert _field_of(rec, "category") == "tv"  # 对象属性优先且非 None -> 直接取值
    assert _field_of(rec, "tags", ["x"]) == ["x"]  # 属性值为 None -> 回落 default


def test_field_of_plain_object_returns_default():
    class _Bare:
        pass

    assert _field_of(_Bare(), "category", "fallback") == "fallback"  # 无属性无 get -> default
    assert _field_of(_Bare(), "category") is None


def test_ignored_fields_noted_in_reason(monkeypatch):
    # 目标 capabilities 不含而被降级忽略的字段 -> 回执注明(与添加原因按序拼接)
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()})
    adapter = _FakeAdapter(add_results=[AddResult.added("目标已受理", ignored_fields=("tags", "category"))])
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.SUCCESS
    assert "目标已受理" in results[0].reason
    assert "目标不支持已忽略字段: tags, category" in results[0].reason
    assert qb.deletions == [(HASH_A, False)]


def test_field_collection_skips_missing_maindata_values(monkeypatch):
    # 开关全开但源 maindata 值为 None / 键缺失 -> 该键不下发, 其余键照常
    rec = _full_torrent(HASH_A, ratio_limit=None)
    rec.pop("up_limit")
    qb = _FakeQbApi(torrents={HASH_A.lower(): rec})
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    all_on = {key: True for key in TRANSFER_FIELD_KEYS}
    _run(monkeypatch, qb, _make_target(fields=all_on), [HASH_A], adapter=adapter)
    sent = adapter.add_calls[0]["fields"]
    assert "share_ratio_limit" not in sent  # ratio_limit=None -> 不下发
    assert "up_limit" not in sent  # 键缺失 -> 不下发
    assert sent["category"] == "tv" and sent["tags"] == ["zE01", "grp"]  # 其余照常


# ---------- 结果结构 / 杂项 ----------


def test_result_receipt_shape():
    ok = TorrentTransferResult(HASH_A, TransferStatus.SUCCESS, "目标已受理")
    skip = TorrentTransferResult(HASH_B, TransferStatus.SKIPPED, "目标已存在", TransferOutcomeCode.DUPLICATE)
    fail = TorrentTransferResult(HASH_C, TransferStatus.FAILED, "验证超时", TransferOutcomeCode.VERIFY_TIMEOUT)
    assert ok.to_receipt() == {
        "hash": HASH_A,
        "状态": "成功",
        "原因": "目标已受理",
        "status": "success",
        "code": "",
        "reason": "目标已受理",
    }
    assert skip.to_receipt() == {
        "hash": HASH_B,
        "状态": "跳过",
        "原因": "目标已存在",
        "status": "skipped",
        "code": "duplicate",
        "reason": "目标已存在",
    }
    fail_receipt = fail.to_receipt()
    assert fail_receipt == {
        "hash": HASH_C,
        "状态": "失败",
        "原因": "验证超时",
        "status": "failed",
        "code": "verify_timeout",
        "reason": "验证超时",
    }
    # 机器 reason 与中文「原因」同值, 且携带真实原因文本(前端只读 reason)
    assert fail_receipt["reason"] == fail_receipt["原因"] == "验证超时"
    assert [s.label for s in TransferStatus] == ["成功", "跳过", "失败"]


def test_empty_hashes_skips_adapter(monkeypatch):
    qb = _FakeQbApi()
    factory_calls: List[str] = []

    def spying_factory(target):
        factory_calls.append(target.name)
        return _FakeAdapter()

    monkeypatch.setattr(orchestrator_module, "create_adapter", spying_factory)
    orchestrator = TransferOrchestrator(qb, sleep=lambda s: None, verify_timeout=1.0, poll_interval=0.25)
    results = orchestrator.run_batch(_make_target(), [])
    assert results == []
    assert factory_calls == []  # 空批次连适配器都不实例化


def test_auth_failure_classified(monkeypatch):
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(), HASH_B.lower(): _full_torrent(HASH_B)})
    adapter = _FakeAdapter(add_results=[AddResult.failed("目标登录失败(检查用户名/密码)"), AddResult.failed("目标拒绝添加(响应: Fails.)")], )
    results, _ = _run(monkeypatch, qb, _make_target(), [HASH_A, HASH_B], adapter=adapter)
    assert results[0].code is TransferOutcomeCode.AUTH_FAILED
    assert results[1].code is TransferOutcomeCode.ADD_FAILED
    assert all(r.status is TransferStatus.FAILED for r in results)
    assert qb.deletions == []


# ---------- S1 拆分: 生产段 produce_transfer_job(读源 -> 门 -> 导出 -> 准备) ----------


def test_produce_settles_source_read_failure():
    """源查无 -> 已结算 FAILED/SOURCE_READ_FAILED(不产出验证作业)"""
    orch, _, stage = _produce_stage(_FakeQbApi())  # 空 torrents
    assert isinstance(stage, TorrentTransferResult)
    assert (stage.status, stage.code) == (TransferStatus.FAILED, TransferOutcomeCode.SOURCE_READ_FAILED)


def test_produce_settles_gate_blocked():
    """门拦(下载管线态) -> 已结算 SKIPPED/BLOCKED_STATE(无需验证)"""
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(state="downloading")})
    orch, _, stage = _produce_stage(qb)
    assert isinstance(stage, TorrentTransferResult)
    assert stage.status is TransferStatus.SKIPPED
    assert stage.code is TransferOutcomeCode.BLOCKED_STATE
    assert "downloading" in stage.reason


def test_produce_settles_export_failure():
    """导出失败 -> 已结算 FAILED/EXPORT_FAILED(不产出验证作业)"""
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}, export_error=RuntimeError("boom"))
    orch, _, stage = _produce_stage(qb)
    assert isinstance(stage, TorrentTransferResult)
    assert (stage.status, stage.code) == (TransferStatus.FAILED, TransferOutcomeCode.EXPORT_FAILED)


def test_produce_returns_verify_job_fields():
    """门过 -> 验证作业逐字段(hash/source_hash/plan/keep_source/after_state/notes)"""
    target = _make_target(after_state="paused")
    orch, _, stage = _produce_stage(
        _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}), target=target, keep_source=True
    )
    assert isinstance(stage, TransferVerifyJob)
    assert stage.hash == HASH_A  # 回执键 = 入参
    assert stage.source_hash == HASH_A  # 操作键 = 源 maindata hash
    assert stage.plan.data == EXPORT_BYTES
    assert stage.plan.fields["infohash"] == HASH_A
    assert stage.plan.fields["save_path"] == "D:/data/Torrents"
    assert stage.plan.skip_check is True  # progress=1.0 且目标跳检开
    assert stage.plan.degraded_note == ""
    assert stage.keep_source is True
    assert stage.after_state == "paused"
    assert stage.notes == ""  # S1 生产段恒空串(S2 跨批次注记面预留)


def test_produce_job_dual_hash_split():
    """源 maindata hash 与入参 hash 不同 -> 作业双 hash 分置(回执键=入参, 操作键=源 hash)"""
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(HASH_B)})  # 记录内 hash = HASH_B
    orch, _, stage = _produce_stage(qb, hash_=HASH_A)
    assert isinstance(stage, TransferVerifyJob)
    assert stage.hash == HASH_A
    assert stage.source_hash == HASH_B


def test_produce_runs_without_adapter(monkeypatch):
    """生产段零适配器依赖: create_adapter 间谍工厂零命中(qb 目标的适配器构造是惰性的,
    「不 monkeypatch 直跑」无判别力 —— 守卫必须让误调真失败)"""
    factory_calls: List[str] = []

    def spying_factory(target):
        factory_calls.append(target.name)
        return _FakeAdapter()

    monkeypatch.setattr(orchestrator_module, "create_adapter", spying_factory)
    orch, _, stage = _produce_stage(_FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}))
    assert isinstance(stage, TransferVerifyJob)
    assert factory_calls == []  # 生产段不建目标适配器(误调即红)


# ---------- S1 拆分: worker 侧 run_verify_job(add -> 验证 -> 暂停) ----------


def test_worker_success_leaves_delete_to_caller():
    """验证成功 -> SUCCESS 但不删源不暂停(删源与注记补拼由调用方在主循环侧执行)"""
    orch, qb, job = _produce_stage(_FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}))
    assert isinstance(job, TransferVerifyJob)
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    result = orch.run_verify_job(adapter, job)
    assert result.status is TransferStatus.SUCCESS
    assert result.code is None
    assert result.hash == job.hash
    assert result.reason == "目标已受理"  # 删源注记不在 worker 侧出现
    assert qb.deletions == []  # worker 侧不碰主循环 qb_api
    assert adapter.add_calls[0]["data"] == EXPORT_BYTES
    assert adapter.pause_calls == []  # after_state=keep 默认不暂停


def test_worker_paused_pauses_target():
    """after_state=paused 作业 -> worker 调暂停; 删源仍不在 worker 侧"""
    orch, qb, job = _produce_stage(
        _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}), target=_make_target(after_state="paused")
    )
    assert isinstance(job, TransferVerifyJob)
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    result = orch.run_verify_job(adapter, job)
    assert result.status is TransferStatus.SUCCESS
    assert adapter.pause_calls == [HASH_A]
    assert qb.deletions == []


def test_worker_pause_failure_noted():
    """暂停失败 -> 仍 SUCCESS 但注记「目标暂停失败」(不回滚已成功的转移)"""
    orch, _, job = _produce_stage(
        _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}), target=_make_target(after_state="paused")
    )
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}], pause_ok=False)
    result = orch.run_verify_job(adapter, job)
    assert result.status is TransferStatus.SUCCESS
    assert "目标暂停失败(after_state=paused 未生效)" in result.reason


def test_worker_keep_source_note_order():
    """keep_source 作业注记字节序: add 受理 -> 忽略字段 -> 按勾选保留源种子 -> 暂停失败"""
    orch, _, job = _produce_stage(
        _FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}),
        target=_make_target(after_state="paused"),
        keep_source=True
    )
    adapter = _FakeAdapter(
        add_results=[AddResult.added("目标已受理", ignored_fields=("tags", ))],
        find_sequence=[{
            "hash": HASH_A,
            "state": "stoppedUP"
        }],
        pause_ok=False,
    )
    result = orch.run_verify_job(adapter, job)
    assert result.status is TransferStatus.SUCCESS
    assert result.reason == ("目标已受理; 目标不支持已忽略字段: tags; 按勾选保留源种子; 目标暂停失败(after_state=paused 未生效)")


def test_worker_duplicate_skips():
    """add SKIPPED(已存在) -> SKIPPED/DUPLICATE + 源已保留(worker 侧即终态)"""
    orch, qb, job = _produce_stage(_FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}))
    adapter = _FakeAdapter(add_results=[AddResult.skipped("目标已存在(响应: Fails.)")])
    result = orch.run_verify_job(adapter, job)
    assert (result.status, result.code) == (TransferStatus.SKIPPED, TransferOutcomeCode.DUPLICATE)
    assert result.reason == "目标已存在(响应: Fails.); 源已保留"
    assert qb.deletions == []


def test_worker_add_failed_classified():
    """add 失败 -> AUTH_FAILED/ADD_FAILED + 源已保留(失败分类单点沿用)"""
    orch, _, job = _produce_stage(_FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}))
    adapter = _FakeAdapter(add_results=[AddResult.failed("目标登录失败(检查用户名/密码)")])
    result = orch.run_verify_job(adapter, job)
    assert (result.status, result.code) == (TransferStatus.FAILED, TransferOutcomeCode.AUTH_FAILED)
    assert result.reason == "目标登录失败(检查用户名/密码); 源已保留"

    orch_b, _, job_b = _produce_stage(_FakeQbApi(torrents={HASH_B.lower(): _full_torrent(HASH_B)}), hash_=HASH_B)
    adapter_b = _FakeAdapter(add_results=[AddResult.failed("目标拒绝添加(响应: Fails.)")])
    result_b = orch_b.run_verify_job(adapter_b, job_b)
    assert result_b.code is TransferOutcomeCode.ADD_FAILED


def test_worker_add_exception_settles_unexpected():
    """add 调用抛未预期异常 -> UNEXPECTED「目标添加调用异常」(worker 侧兜底, 不外抛)"""
    orch, _, job = _produce_stage(_FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}))
    adapter = _FakeAdapter(add_error=RuntimeError("boom"))
    result = orch.run_verify_job(adapter, job)
    assert (result.status, result.code) == (TransferStatus.FAILED, TransferOutcomeCode.UNEXPECTED)
    assert result.reason == "目标添加调用异常(boom)"


def test_worker_verify_timeout_keeps_add_details():
    """验证超时 -> 失败回执全链拼装: add 受理详情 -> 降级注明 -> 验证超时 -> 源已保留"""
    orch, qb, job = _produce_stage(
        _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(HASH_A, progress=0.5)}),
        target=_make_target(skip_check=True),
    )
    adapter = _FakeAdapter(
        add_results=[AddResult.added("目标已受理(成功 1 / 失败 0 / 待定 0)")],
        find_sequence=[],  # 恒查无 -> 验证超时
    )
    result = orch.run_verify_job(adapter, job)
    assert (result.status, result.code) == (TransferStatus.FAILED, TransferOutcomeCode.VERIFY_TIMEOUT)
    assert result.reason == ("目标已受理(成功 1 / 失败 0 / 待定 0); 未完成, 已自动改为校验添加; 验证超时(1s 内目标未出现该种子); 源已保留")
    assert qb.deletions == []


@pytest.mark.parametrize("state", ["error", "missingFiles"])
def test_worker_verify_target_error(state):
    """目标 error/missingFiles 态 -> TARGET_ERROR(worker 侧即终态, 源保留)"""
    orch, _, job = _produce_stage(_FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}))
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": state}])
    result = orch.run_verify_job(adapter, job)
    assert (result.status, result.code) == (TransferStatus.FAILED, TransferOutcomeCode.TARGET_ERROR)
    assert state in result.reason


def test_worker_unsupported_adapter():
    """适配器无 find_torrent 扩展点 -> VERIFY_UNSUPPORTED(绝不无验证删源)"""
    orch, _, job = _produce_stage(_FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}))
    adapter = _FakeAdapter(with_find=False)
    result = orch.run_verify_job(adapter, job)
    assert (result.status, result.code) == (TransferStatus.FAILED, TransferOutcomeCode.VERIFY_UNSUPPORTED)


def test_worker_job_notes_flow_into_reason():
    """job.notes 非空 -> 拼进回执 reason 首段(S2 跨批次注记面不被吞; S1 生产段恒空串)"""
    orch, _, job = _produce_stage(_FakeQbApi(torrents={HASH_A.lower(): _full_torrent()}))
    job_with_notes = replace(job, notes="已由其它批次转移")
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_A, "state": "stoppedUP"}])
    result = orch.run_verify_job(adapter, job_with_notes)
    assert result.status is TransferStatus.SUCCESS
    assert result.reason == "已由其它批次转移; 目标已受理"


# ---------- S1 拆分: run_batch 组合(生产段 + worker 侧顺序执行的参考实现) ----------


def test_run_batch_settled_path_skips_worker(monkeypatch):
    """已结算种子(门拦)不进 worker 侧: add/find 零调用, 结果直接入列"""
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(HASH_A, state="downloading")})
    adapter = _FakeAdapter()
    results, adapter = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.SKIPPED
    assert adapter.add_calls == [] and adapter.find_calls == []
    assert qb.deletions == []


def test_run_batch_job_path_deletes_with_job_source_hash(monkeypatch):
    """作业路径: worker 验证成功后 run_batch 按作业 source_hash 删源(只删任务)"""
    qb = _FakeQbApi(torrents={HASH_A.lower(): _full_torrent(HASH_B)})  # 源 maindata hash = HASH_B
    adapter = _FakeAdapter(find_sequence=[{"hash": HASH_B, "state": "stoppedUP"}])
    results, adapter = _run(monkeypatch, qb, _make_target(), [HASH_A], adapter=adapter)
    assert results[0].status is TransferStatus.SUCCESS
    assert adapter.find_calls == [HASH_B]  # 验证轮询用作业的 source_hash
    assert qb.deletions == [(HASH_B, False)]  # 删源也用 source_hash, delete_files 恒 False
