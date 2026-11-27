"""traffic_seam_s1b_support: S1b 对账等价电池支撑件(计划 26-11-26-2333 §04 S1, INV-3 判据面)

两部分:
- fixture 装载: 槽流 dict(tests/unit/fixtures/traffic_seam_s1b_fixtures.json, 生成单点
  gen_traffic_seam_s1b.py) -> V4Slot(折叠参照与 GET 装配两侧共用同一输入);
- 事件折叠参照 fold_reference: 前端 F1 公式的 Python 复刻(S1a 交接口径, notes
  memory-bank/reports/attachments/s1a-notes-26-11-27.md 第 6 节)—— 独立小函数, 不 import
  装配实现(traffic_group_assembly / traffic_group_cache 一概不引), 折叠结构(桶键
  floor(ts / W)、桶值 Sigma delta x 1000 / Sigma 覆盖毫秒、脊柱/活尾二分、tail_open)
  全部独立推导; 差分与摊配判据复用 traffic_grid 生产原语(_bucket_delta /
  _seam_spread_delta, 事件源 traffic_sample_events 同款 —— 判据单点不造第二套,
  参照独立性针对装配结构, 不针对生产两侧已共用的判定原语)。

参照口径(S1a notes 第 6 节):
- 输入 = 同一批 V4Slot 槽流 + 响应窗 [t0, t1) + si + 分组口径 k(= GET meta.stride;
  生产流: 前端先 GET 拿 meta.stride 再折叠事件, 电池同序 —— 先装配后折叠); 桶宽
  W = k x si(meta.interval_s 同源积)。
- 事件派生 = 每消费观测槽一个差分真值点(值 = round(delta x 1000 / 覆盖毫秒), 差分链
  三层口径/覆盖分母/停机洞判据同事件源差分点口径); k=1 逐样本直通(每样本恒一点,
  抖动不合并), k>1 按桶键 floor(ts / W) 折叠(桶值 = Sigma delta x 1000 / Sigma 覆盖
  毫秒, t = 桶末样本 ts)。
- 摊配份额 = 对已派发点的追溯改写(F2 修正帧语义): 收口时各 z 游程项按累计覆盖份额
  拿到 share, 落其样本自身所属组(k>1 = 桶键, k=1 = 样本自身), 收口样本拿余额;
  apply_shares=False 时份额只记录不落值(现行事件流 INV-2 静默吸收形态), 电池据以
  断言「改写幅度只影响值不改形状」。
- 窗成员规则同 GET: 样本 ts in [t0, t1) 才归属组(ts < t0 窗外前缀只作差分基线, 其
  自身差分与摊配份额无组可入弃入, 同 GET g=None 面); ts >= t1 不消费; 差分链消费
  下界 null_lo = t0 - si - 回看界(同式独立推导, 不调 group_null_lo)。
- tail_open: k>1 且有组点且无尾随空值标记(mark t 大于活尾组点 t 的显式空值点使列尾
  是空值点而非活尾组点, 同 GET points[-1] 身份判定)。空值点本身不入折叠列(事件流
  如实静默), 标记判定为 tail_open 与 marked 断连面独立复刻(真空 = 对跨接不住声称
  覆盖; n 槽 floor 折叠 + last_was_null 去重; 判定门 [null_lo, t1), 发射门 [t0, t1))。
"""
import math
from dataclasses import dataclass
from typing import Optional

from auto_qb.core.traffic_grid import (
    _V4_SEAM_LOOKBACK_S,
    _V4_SEAM_NULL_S,
    _V4_VACUUM_EPS_S,
    _seam_spread_delta,
)
from auto_qb.core.traffic_store import V4Slot


@dataclass(frozen=True)
class FoldReferenceResult:
    """事件折叠参照结果(前端显示列二分契约面): spine = 脊柱点列(tuple of
    {"t","dl","up"}, 升序, 真值点; k>1 时 = 全列去活尾, k=1 时 = 逐样本列去末点);
    live_tail = 活尾组点(列末真值点; 无组点窗 None); tail_open = live_tail 是否折叠
    中的进行中桶点(k>1 桶折叠在途; k=1 直通窗恒 False, 尾随空值标记居末时 False);
    corrections = 摊配追溯改写记录(tuple of {"t","dir","share"}: 改写目标点的最终
    t / 方向 / 份额字节数, F2 修正帧「同 t 异值」语义 —— apply_shares=False 时记录
    照常, 落值被禁, 供电池断言改写幅度只影响值不改形状)。"""

    spine: tuple
    live_tail: Optional[dict]
    tail_open: bool
    corrections: tuple


def slots_from_fixture(slot_dicts) -> tuple:
    """fixture 槽 dict -> V4Slot 元组(两侧共用同一输入; obs = [dl_rate, up_rate,
    dl_total, up_total] | None, None = n 槽)"""
    return tuple(
        V4Slot(
            ts=float(d["ts"]),
            dt_s=float(d["dt_s"]),
            obs=tuple(d["obs"]) if d["obs"] is not None else None,
            is_zero=bool(d["is_zero"]),
        ) for d in slot_dicts
    )


def fold_reference(
    slots, t0: float, t1: float, si: float, stride: int, apply_shares: bool = True
) -> FoldReferenceResult:
    """事件折叠参照(前端 F1 公式 Python 复刻, S1b 等价电池参照侧; 纯函数无时钟)

    slots = V4Slot 升序槽流(与 GET 装配同一批输入); [t0, t1) = 响应窗; si = 采样间隔;
    stride = 分组口径 k(GET meta.stride, 调用方先装配后折叠); apply_shares = 摊配份额
    是否落值(False = 只记录 corrections 不落值, 现行事件流静默吸收形态)。

    单遍折叠: 逐槽标记判定(独立复刻契约语义) -> 观测槽差分链(_bucket_delta 三层口径
    经 _seam_spread_delta 的调用面复刻: 立点/等值游程/台阶摊配) -> 组累加(k=1 键 =
    窗内样本序号, k>1 键 = floor(ts / W)) -> 脊柱 + 活尾二分发射。
    """
    if not isinstance(stride, int) or isinstance(stride, bool) or stride < 1:
        raise ValueError(f"非法 stride(须正整数): {stride!r}")
    t0, t1, si = float(t0), float(t1), float(si)
    if not (math.isfinite(t0) and math.isfinite(t1) and math.isfinite(si)) or t1 <= t0 or si <= 0:
        raise ValueError(f"窗口/采样间隔非法: t0={t0!r} t1={t1!r} si={si!r}")
    null_lo = t0 - si - _V4_SEAM_LOOKBACK_S  # 差分链消费下界(同式独立推导, 不调装配单点)
    W = stride * si  # 桶宽 = meta.interval_s 同源积(k=1 时仅占位, 逐样本直通不用桶键)
    k_gt1 = stride > 1
    # 组累加器: [dl_sum, dl_cov_ms, up_sum, up_cov_ms, broke, end_ts](end_ts = 组末样本 ts)
    accs: dict = {}
    dl_run = [None, 0.0, [], 0]  # 逐向游程: [游程值, 锚点 ts, 等值游程项, 前缀覆盖毫秒(全量路径恒 0)]
    up_run = [None, 0.0, [], 0]
    prev_slot: Optional[tuple] = None  # 上一已消费观测槽 (ts, dl_total, up_total) —— 差分链
    prev_chain_end: Optional[float] = None
    last_was_null = False
    marked = False
    n_win = 0  # 窗内样本序号(k=1 组键)
    marks: list = []  # 发射面显式空值标记 t 升序(tail_open 尾随判定用; 空值点本身不入折叠列)
    corrections: list = []  # 摊配追溯改写记录 (组键, 方向, 份额) —— 发射期解析为最终点 t

    def bucket_add(key, d, share) -> None:
        """摊配份额入组(对已派发点的追溯改写): key None = 窗外游程项, 无组可入弃入
        (同 GET bucket_add None 面); apply_shares=False 时只记录不落值(INV-2 静默吸收
        形态)。记录与落值分离 —— _seam_spread_delta 的返回值(收口样本余额)不依赖
        回调, 两种形态的收口值恒同。"""
        if key is None:
            return
        corrections.append((key, d, share))
        if apply_shares:
            e = accs[key]
            if d == 0:
                e[0] += share
            else:
                e[2] += share

    for s in slots:
        # 标记判定(独立复刻, 判定门 [null_lo, t1) / 发射门 [t0, t1) / 同秒 t 去重):
        # 真空 = 本槽声称覆盖接不住链终值 -> t = int(prev_chain_end)
        if prev_chain_end is not None and s.ts - s.dt_s > prev_chain_end + _V4_VACUUM_EPS_S:
            mt = int(prev_chain_end)
            if null_lo <= mt < t1:
                marked = True
                if mt >= t0 and (not marks or marks[-1] < mt):
                    marks.append(mt)
        # n 槽: floor 折叠一点 + last_was_null 去重(观测槽复位)
        if s.obs is None:
            if null_lo <= math.floor(s.ts) < t1 and not last_was_null:
                mt = math.floor(s.ts)
                marked = True
                if mt >= t0 and (not marks or marks[-1] < mt):
                    marks.append(mt)
            last_was_null = True
        else:
            last_was_null = False
        prev_chain_end = s.ts  # 全槽推进(真空判定基准不丢, 同 GET 面)
        o = s.obs
        if o is None:
            continue  # n 槽: 标记判定已做, 无差分无样本
        if s.ts < null_lo or s.ts >= t1:
            continue  # 差分链回看界之外 / 窗尾之后的槽不消费(标记不复位, 同 GET 面)
        dur_ms = 0 if prev_slot is None else int(round((s.ts - prev_slot[0]) * 1000))
        # 未观测秒 = 对跨 - 声称覆盖(dt_s): 块内链式推进恒 0, 断口为正值
        unobs_ms = 0 if prev_slot is None else dur_ms - int(round(s.dt_s * 1000))
        # 覆盖时长(分母/摊配份额权重)= min(对跨, 声称覆盖): 缝秒不进分母
        cov_ms_pair = dur_ms - max(0, unobs_ms)
        hole = unobs_ms > _V4_SEAM_NULL_S * 1000
        broke = unobs_ms > 0 or marked
        if s.ts >= t0:
            # 组键: k=1 逐样本直通(键 = 窗内序号, 抖动不合并); k>1 = 时间桶
            # floor(ts / W)(前端 Math.floor 同式, IEEE 754 double 逐位一致 —— 独立
            # 推导不调装配 group_bucket, 等价电池以逐位一致证明同式)
            g = n_win if not k_gt1 else math.floor(s.ts / W)
            e = accs.get(g)
            if e is None:
                e = accs[g] = [0, 0, 0, 0, broke, s.ts]
            else:
                e[4] = e[4] or broke  # 断链旗跨同组后继槽存活
                if s.ts >= e[5]:
                    e[5] = s.ts
            n_win += 1
        else:
            g = None  # 窗外前缀: 只作差分基线, 不产组点(窗首种子语义)
        for d, cur, run in ((0, o[2], dl_run), (1, o[3], up_run)):
            # 差分对逐向处理(端点归属: delta 记本槽所在组; 等值游程项 pending, 收口摊配)
            if run[0] is None or hole or cur < run[0]:
                # 游程立点: 基线缺失 / 停机洞(> 停机洞阈值) / 计数器重置 -> delta None
                run[0], run[1], run[2], run[3] = cur, s.ts, [], 0
                delta = None
            elif cur == run[0]:
                run[2].append((g, cov_ms_pair, s.is_zero, s.ts))  # 等值游程项入列
                delta = 0
            else:
                step = cur - run[0]
                span_ms = int(round((s.ts - run[1]) * 1000))
                cov_ms = run[3] + sum(dd for _, dd, _, _ in run[2]) + cov_ms_pair
                delta = _seam_spread_delta(d, step, span_ms, cov_ms, dur_ms, s.dt_s, marked, run[2], run[3], bucket_add)
                run[0], run[1], run[2], run[3] = cur, s.ts, [], 0
            if delta is not None and cov_ms_pair > 0 and g is not None:
                # 速率面入组(端点归属): 覆盖 0 不归因不造分母; delta None(立点)不入账
                if d == 0:
                    e[0] += delta
                    e[1] += cov_ms_pair
                else:
                    e[2] += delta
                    e[3] += cov_ms_pair
        prev_slot = (s.ts, o[2], o[3])
        marked = False  # 断连面随观测槽消费复位(未消费槽不复位, 同 GET 面)
    points = []
    for g in sorted(accs):
        e = accs[g]
        dl = int(round(e[0] * 1000 / e[1])) if e[1] > 0 else (None if e[4] else 0)
        up = int(round(e[2] * 1000 / e[3])) if e[3] > 0 else (None if e[4] else 0)
        points.append({"t": e[5], "dl": dl, "up": up})
    live_tail_t = accs[max(accs)][5] if accs else None
    # tail_open: k>1 且有组点且无尾随空值标记(mark t > live_tail_t 的空值点居列末 ->
    # 列尾是空值点非活尾组点; mark t == live_tail_t 时空值点在前同序, 组点仍居末 -> True)
    tail_open = bool(k_gt1 and accs and all(mt <= live_tail_t for mt in marks))
    return FoldReferenceResult(
        spine=tuple(points[:-1]) if points else (),
        live_tail=points[-1] if points else None,
        tail_open=tail_open,
        corrections=tuple(
            {
                "t": accs[k][5],
                "dir": "dl" if d == 0 else "up",
                "share": share
            } for k, d, share in corrections
        ),
    )
