"""traffic_sample_events 拆分件: 流量步进 SSE 事件源(plan 26-11-18-0037 阶段 2, §03 传输面表(2);
修正帧重发 plan 26-11-26-2333 §03 F2, INV-3「对账只补精度不改形状」)

事件源 = 采样 handler 每轮(主循环线程)随活尾快照发布点派发 per-scope 增量: 本 tick 新样本
差分点 + 摊配修正点, batch = {系列键: 点列 [{t, dl, up}...]}(升序: 修正点在前新点在末),
hub 按 scope 折成单帧多点 {seq, scope, points:[...]}(points 形态与新 GET 契约一致, §03 契约
表(1)); 全局 scope 每 tick 恰 1 帧(qB 在线且有字段时), 稳态几十字节。seq 每 scope 单调
递增(hub 侧)—— 修正点随新点同帧派发, 不占额外帧不跳号(F2: seq 连续守阵)。

层级方向(依赖倒置): 本模块不 import webui —— 发布经 ctx.web 上注入的 hub 对象鸭型方法
(publish_traffic_batch / traffic_stream_active, 与活尾快照 set_traffic_view 同款发布形态:
core 调用注入对象的服务方法, 不反向依赖表现层)。hub 缺席(web 未启用/替身缺方法)= 修正
帧不派发(链状态机/派发值台账照常演进 —— 修正合成的前向基准面), 其余零副作用(黄金法则
2: 保守默认)。

每 tick 派发语义(§03 传输面表(2) + 任务契约):
- 每系列每 tick 恰一个新观测(r / z / n 三型; 捕获点见 _ev_capture_obs 的调用面), r/z 产
  一个差分真值点, n(null/断连)不产数据点 —— 显式空值点由 GET 读侧 _slot_null_marks 承载,
  事件流如实静默(断连分支无新样本 -> 不推数据点), 恢复后 seq 续上(帧只在有真值点时派发)。
- 载荷 points 是 per-tick 样本粒度真值 —— 对计划 §03(2) k>1「尾组更新点+组闭合时新组点」
  措辞的**有意偏离**(增量语义: 漂移由 GET 对账校准); 前端不按 stride 折组 —— 事件样本点
  直显为尾点, 组粒度归位 = 30s 对账 GET + seq 断档重拉; meta.stride 供前端修正帧落点
  provenance 门消费(F2 轮3: k>1 列修正点只准改写尾缓冲同位点), 前端不按 stride 折组
  —— 本模块不做 stride/k 分组(与读侧 V4SeriesGroupCache 的窗内分组正交)。
- 修正帧(F2, INV-3): 摊配是对已派发点的追溯改写, 改写必须经事件流重发(同 t 异值),
  不允许「只在 GET 里变」—— 收口摊配(任意型步进观测收口)的逐槽份额经链双向游程项面
  (_EvDirRun.items)对齐到已派发槽位, 修正点 {t: 槽位 ts, dl/up: 份额速率} 与收口点同帧
  发射(升序单帧多点); 项面截断于 _EV_CORRECTION_SLOT_CAP(溢出槽不重发, 由 30s 对账
  校准 —— F2 前现行为, 有界载荷)。
- 聚合(scope Σ)不在本模块: batch = {系列键: 点} 交 hub, global/torrent scope 直取,
  group scope 由 hub 按 _group_merge_points 口径现查 store.groups 合并(成员集 = 派发
  时刻成员, 与 GET 读侧同口径; R3: 载荷 = scope 聚合显示点, 绝不 per-torrent 逐成员推)。

差分点口径(与 GET 读侧一致性论证, 判据/摊配复用同一原语不造第二套):
- 差分链 = 相邻**观测**槽(r 与 z 都是观测; n 槽不推进链 —— 与读侧 fold 的 prev_slot
  语义逐字同构), 台阶判据复用 traffic_grid._bucket_delta(三层同判单点: 计数器回落 ->
  None, 绝不产负增量; 与采样器 _delta 同判据的读侧同名原语)。
- 覆盖分母 = min(距上一观测实测间隔, 生效采样间隔) —— 读侧 fold 的 cov = min(dur, 声称
  覆盖)同形(声称覆盖 ≈ si, 漂移由写侧 dt 链吸收; 断连后的首观测对跨含 null 段, 分母
  取声称间隔与 fold 同判)。
- 值 = round(delta * 1000 / 覆盖毫秒)(读侧组值公式同式); delta None(重置)-> broke(有观测
  缝或断连标记)则两向 None、无缝链则 0(fold 立点 c=0 的 broke 判据同形: unobs > 0 或
  marked -> 断链未知不造 0 值孤点); 观测缝超停机洞阈值(_V4_SEAM_NULL_S)-> 两向 None。
- 摊配判定/份额复用 traffic_grid._seam_spread_delta 原样提取件(调用形态与读侧折叠
  feed 逐字同构): 等值游程被步进观测收口时(r 型或 z 型 —— 读侧 per-direction run 对
  任意型步进槽收口, 见 _ev_process_obs), 空闲期字节按覆盖份额摊回游程槽 —— 事件流取
  收口样本的**自身份额**(与 GET 该样本现值一致), 摊回游程槽的份额是对已派发点的追溯
  改写, 经修正帧重发(F2: 逐槽修正点与收口点同帧)。
  摊配项面经 **事件摊配链**(_ev_z_chain, 见 _EvChain / _ev_process_obs)重建: 双向独立
  游程(读侧 fold 的 dl_run/up_run 镜像), 游程项 = 等值槽逐槽项(键 = 槽位 ts, 覆盖 =
  派发时覆盖)—— **r 型等值槽同样入项**(is_zero=False 破坏 all_z, 与读侧 all(z) 同判:
  「下载活跃期 up 等值槽」污染面不摊配), 锚 = 游程立点槽 ts, 跨封口段(00:00 硬切 /
  保险闸 / 换型进 n 后回 z)持续 —— 收口摊配的 span/cov 因此覆盖**整段游程**(与读侧
  fold 跨封口边界连续的 run 同分母)。溢出槽覆盖累计进 prefix 经虚拟首项(键 None, 份额
  弃入)计入合计不再入桶, 截断不改份额数学。锚龄超读侧回看界(_V4_SEAM_LOOKBACK_S, 与
  装配消费下界 group_null_lo 同源 —— 超界游程读侧在窗内重立锚, 分母不可复现)回退单段
  合成项(游程起点前一个引导间隔 —— 写侧 dt 链定约「相邻游程之间的一次采样间隔并入后
  一游程 dt」): 份额无槽位身份不入修正帧(见「已知有界偏差」)。

已知有界偏差(全部落在 D9 对账机制的设计容差内, 不另造状态机):
- 游程项面截断(_EV_CORRECTION_SLOT_CAP): 溢出槽的摊配份额计入合计(份额数学逐位不变)
  但不重发修正点 —— 超界槽已超出前端可落地区(列尾未对账区 + k=1 短窗逐样本列), 显示
  面由 30s 对账 GET 校准(F2 前全量不重发的现行为, 只对最新槽位收窄);
- 游程 > 24h(_V4_SEAM_LOOKBACK_S): 事件收口走单段合成项回退(份额无槽位身份, 无修正
  帧), 读侧装配在消费下界 group_null_lo 内重立锚 —— 两源分母不可复现(读侧分母随请求窗
  变化), 收口值/份额均有界差, GET 对账校准; 回看界内的游程两源同锚同项面, 逐位等价由
  电池钉住;
- 空闲期主循环停顿(样本缝 > 停机洞阈值且无 n 观测)时事件出 None 而读侧活尾槽把游程
  跨缝均摊(分母被缝拉大不出洞)—— 两源值型分歧, GET 对账校准;
- 真空标记面(读侧 slot 声称覆盖接不住链终 -> marked 摊配触发)事件侧不镜像: 事件无写侧
  dt 链, 以 min(对跨, si) 为覆盖的 unobs 推断会把常规漂移误判成缝(读侧 dt 链已吸收漂移
  不出缝)—— 事件 marked 只取 n 型换型面(与读侧 n 槽标记同判), 漂移链的触发差异 ≤ si
  量级, 对账面吸收(清洁链 unobs=0 两源同判, 逐位等价由电池钉住);
- 漂移链(样本缝非整节拍)下游程槽覆盖 = 派发时覆盖(min(对跨, si)), 与读侧槽位覆盖
  min(对跨, 声称 dt)同式 —— 声称 dt 与 si 的写侧漂移差 ≤ si, 份额/收口值差异同量级,
  对账面吸收(清洁链逐位等价由电池钉住);
- 事件点 t = 写侧槽位 ts(S4-4, plan 26-11-26-2333 §02: r 观测取 _append_record 推进后的
  dt 链游标, 与读侧槽位/GET 装配同源同值 —— 漂移下两源 t 逐位对齐, 前端对账按 t 归并
  零 dropped; 取代旧「实测样本 ts」口径的 S2-4 两源基准差), z/n 观测(开放游程)无独立
  槽位身份(游程槽 = 封口形态的 (锚, last_seen] 均摊, 末槽 = last_seen 实测), t = 实测
  样本 ts —— 游程槽随样本均摊重分布, 中间槽与实测 ts 有界差 ≤ si 量级, 前端合并两源以
  GET 对账校准(跨天封口的次段均摊把游标锚留在前日链终, 段内偏差可达段跨度, 同口径)。

线程模型(黄金法则 5): 捕获点(_ev_capture_obs)与派发点(_publish_traffic_events)全部在
采样调用链 = 主循环线程; _ev_tick_obs / _ev_prev_obs / _ev_z_chain(双向游程状态机)仅该线程
读写, 无锁; hub 的订阅表由 hub 自身锁保护(Web 线程 subscribe/unsubscribe), 派发侧只经
其方法调用。修正帧发射不引入任何新线程/新锁 —— 摊配与重发都在既有采样调用链单点内
(单一写线程假设原样保持)。
"""
import logging
from collections import deque
from typing import Optional

from ...core.traffic_grid import (
    _V4_SEAM_LOOKBACK_S,
    _V4_SEAM_NULL_S,
    _seam_spread_delta,
)
from .traffic_sample_common import GLOBAL_SERIES_KEY, _TORRENT_KEY_PREFIX

logger = logging.getLogger("auto_qb.core.modules.traffic_sample_mod")

#: 修正帧槽位跟踪上限(个, plan 26-11-26-2333 §03 F2): 游程项表截断于本值, 溢出项覆盖
#: 累计进 _EvDirRun.prefix_cov(份额数学经虚拟首项守恒, 截断只收窄修正发射面)。
#: 依据: 修正点可落地面 = 前端列尾未对账区(GET 对账 30s 节拍 ≈ 20-40 槽)与 k=1 短窗
#: 逐样本列(1m/5m ≈ 40-200 槽 @si=1.5s); 256 覆盖两者并留裕量, 单帧修正载荷有界
#:(≤ 256 点), 超界槽不重发由 30s 对账校准(F2 前全量不重发的现行为)。模块常量非配置键。
_EV_CORRECTION_SLOT_CAP = 256


class _EvDirRun:
    """单方向事件游程(读侧 fold per-direction run 的镜像, F2 修正帧发射目标面)。

    value = 游程值(该向最近 totals); anchor_ts = 立点槽 ts; items = 等值槽项 (ts,
    cov_ms) 升序 deque(截断于 _EV_CORRECTION_SLOT_CAP, 溢出项覆盖累计进 prefix_cov);
    all_z = 项面 z 形签名(滚动单调: 任一非 z 项即 False 且游程代内不复位 —— 与读侧
    all(z) 同判, r 型等值槽入项即污染; 截断不回滚污染旗, 与读侧全量项面一致)。生命周期
    与读侧 run 同构: 立点(链首/停机洞/计数器重置)清项重锚, 等值槽入项, 步进槽收口摊配
    后重立。主循环线程独占(随 _ev_z_chain 表), 无锁(黄金法则 5)。"""

    __slots__ = ("value", "anchor_ts", "items", "prefix_cov", "all_z")

    def __init__(self) -> None:
        self.value = None
        self.anchor_ts = 0.0
        self.items: deque = deque()
        self.prefix_cov = 0
        self.all_z = True

    def reset(self, value, ts: float) -> None:
        """立点(链首/停机洞/计数器重置/收口重立): 值与锚换代, 项面清空(读侧
        run[0..3] = cur, s.ts, [], 0 同判)。"""
        self.value = value
        self.anchor_ts = ts
        self.items.clear()
        self.prefix_cov = 0
        self.all_z = True

    def push_item(self, ts: float, cov_ms: int, is_zero: bool) -> None:
        """等值槽入项(溢出截断: 最老项覆盖转入 prefix_cov —— 覆盖合计守恒, 份额数学与
        全量项面逐位一致, 仅超界项不再收修正点)。is_zero = 该槽是否 z 型观测(r 型等值
        槽同样入项 —— 污染 all_z, 与读侧 run_list.append((g, cov, is_z, ts)) 同判)。"""
        if not is_zero:
            self.all_z = False
        if len(self.items) >= _EV_CORRECTION_SLOT_CAP:
            self.prefix_cov += self.items.popleft()[1]
        self.items.append((ts, cov_ms))


class _EvChain:
    """事件摊配链(F2): 双向独立游程(_EvDirRun)—— 读侧 fold 的 dl_run/up_run 镜像,
    摊配触发/项面/份额分配逐方向对齐; 修正点 t = 游程项槽位 ts(同 t 异值重发)。
    marked = n 型换型标记存活面(读侧 n 槽置位、下一观测槽消费复位同判)。
    ledger = 系列派发值台账({ts: [dl, up]} —— 该槽当前已派发/已修正真值, 评审轮3#1):
    两向台阶不同拍收口时, 后波修正点的前向分量取台账值(先波修正份额或收口点派发余额
    —— 修正目标槽的当前真值可能来自任一面), 保证任意拍序下修正点各向分量 == 事件侧该
    槽当前真值(无擦除; 清洁链域与 GET 逐位一致 —— n 段封口面的写侧 dt 漂移差 ≤si 量级
    由对账承载, 见「已知有界偏差」); 台账无条件入账(非活跃面照记 —— 缺位即订阅沿前槽
    位 [0,0] 误合成, 评审轮4); 每槽至多一向一次份额贡献(槽 ts 单调, 一游程代至多一项),
    台账单点即全量; 截断于 _EV_CORRECTION_SLOT_CAP x 2(淘汰最老 ts)。"""

    __slots__ = ("dl", "up", "marked", "ledger")

    def __init__(self) -> None:
        self.dl = _EvDirRun()
        self.up = _EvDirRun()
        self.marked = False
        self.ledger: dict = {}


def _ev_slot_cov_ms(cov_close_s: float) -> int:
    """覆盖秒 -> 覆盖毫秒换算单点: 派发点 cov_close_ms 与链槽位跟踪 cov 同式同源(漂移即
    修正点速率分母与摊配份额权重失准)—— 两处必须共用本单点。"""
    return int(round(cov_close_s * 1000))


def _ev_share_recorder(rec: dict):
    """_seam_spread_delta 的份额记录回调工厂(F2 修正帧): 份额按槽位 ts 归集(双向累计),
    收口两向算毕统一折成修正点。share 0 不记录(与 noop 面同 —— 无值变化不占载荷);
    键 = 项面槽位 ts(见 _ev_series_point 匹配路径的 items 构造); None 键 = 已裁前缀虚拟
    首项(溢出截断面)—— 份额弃入(与读侧冷算 g=None 项 bucket_add 弃入同判), 只借其
    acc 推进位(函数内 acc 随 target 推进, 与记录无关)。"""
    def _add(key, d, share) -> None:
        if share and key is not None:
            e = rec.get(key)
            if e is None:
                rec[key] = e = [0, 0]
            e[d] += share

    return _add


def _ev_noop_share(_key, _d, _share) -> None:
    """_seam_spread_delta 的份额入桶回调(单段锚回退路径): 回退面份额无槽位身份(合成项
    覆盖整段), 修正帧无同 t 落点 —— 只取返回值(收口样本自身份额), 份额落地为空操作,
    显示面由 GET 对账校准(「已知有界偏差」首条)。"""


def _ev_process_obs(
    chain: _EvChain,
    kind: str,
    ts: float,
    dl_total: int,
    up_total: int,
    pre: Optional[tuple],
    si: float,
    closed: Optional[tuple],
    corrections: Optional[list],
) -> Optional[dict]:
    """单观测处理(链状态机单点, 读侧 fold per-direction 游程的镜像 —— 立点/等值入项/
    步进收口摊配三态与 traffic_group_assembly 槽循环逐字同构)

    chain = 该系列摊配链(双向游程状态机, 本函数原地推进); kind = "r"|"z"; pre = 上一
    r/z 观测 (ts, dl_total, up_total)(None = 进程链首, 只用于对跨); closed = 本观测封口
    的写侧游程快照或 None(只用于 marked 面); corrections = 修正点收集列表(活跃面传非
    None —— 收口摊配份额折成修正点 {t: 槽位 ts, dl, up, abs} 升序追加; None = 非活跃面:
    照常算点/摊配/记账(派发值台账 = 修正合成的前向基准, 缺席即订阅沿前槽位 [0,0] 误合
    成 —— 评审轮4), 只是不收集修正点不派发 —— 订阅面零**派发**开销)。

    返回 {t, dl, up}(值形态与 GET 契约一致: int | None)。
    """
    pre_ts = pre[0] if pre is not None else None
    elapsed = (ts - pre_ts) if pre_ts is not None else 0.0
    cov_close_s = min(elapsed, si) if elapsed > 0 else 0.0
    cov_close_ms = _ev_slot_cov_ms(cov_close_s)
    hole = pre_ts is not None and (elapsed - cov_close_s) > _V4_SEAM_NULL_S
    # marked: n 型换型标记存活面(链状态机持有, n 观测置位 / 本观测消费复位 —— 与读侧
    # n 槽标记同判; 真空标记面不镜像, 见模块 docstring「已知有界偏差」)
    marked = chain.marked
    chain.marked = False
    # broke = fold 立点 c=0 形态的 broke 判据(unobs > 0 或 marked)
    broke = marked or (pre_ts is not None and elapsed > cov_close_s)
    rec: dict = {}
    sink = _ev_share_recorder(rec)  # 份额记录无条件(非活跃面只入台账不发修正, 评审轮4)
    cov_by_ts: dict = {}
    dl_v = up_v = None
    for d, cur, run in ((0, dl_total, chain.dl), (1, up_total, chain.up)):
        if run.value is None or hole or cur < run.value:
            # 立点(链首 / 停机洞 / 计数器重置): 读侧 run 重立同判 —— delta None 不入账,
            # 项面清空重锚; 槽自身值 = None if broke else 0(fold 立点 c=0 非 broke -> 0 线)
            run.reset(cur, ts)
            v = None if broke else 0
        elif cur == run.value:
            # 等值槽: 入项(r 型同入 —— is_zero=False 污染 all_z, 与读侧同判), 无摊配
            run.push_item(ts, cov_close_ms, kind == "z")
            v = 0
        else:
            # 步进收口(任意型观测): 摊配 + 修正帧 + 游程重立
            v = _ev_close_run(
                run,
                d,
                cur,
                ts,
                pre_ts,
                si,
                closed,
                cov_close_ms,
                marked,
                broke,
                sink,
                cov_by_ts,
            )
        if d == 0:
            dl_v = v
        else:
            up_v = v
    if rec:
        # 修正帧(F2): 逐槽份额 -> 修正点(同 t 异值)。dl/up = 本波分量(本 tick 收口向的
        # 份额速率, 未收口向 0 —— 组 scope 按 Σ 波增量合成); "abs" = 双向绝对真值
        #[dl_abs, up_abs](torrent/global 直取面组装: 未收口向取台账 —— 两向台阶不同拍
        # 收口时后波携先波已改写份额, 前端绝对值改写不互相擦除, 评审轮3#1)。值 =
        # round(份额 x 1000 / 槽位覆盖)(与 GET 该槽现值同式 —— k=1 逐位一致); abs 与
        # 台账前值同值 = 无变化不占载荷(幂等面)。升序追加, 收口点由调用方追加在末。
        for slot_ts in sorted(rec):
            cov = cov_by_ts.get(slot_ts)
            if not cov:
                continue  # 防御: 份额槽不在项面(不可达 —— 项键即槽位 ts)
            dl_share, up_share = rec[slot_ts]
            dl_wave = int(round(dl_share * 1000 / cov))
            up_wave = int(round(up_share * 1000 / cov))
            prior = chain.ledger.get(slot_ts, [0, 0])
            dl_abs = dl_wave if dl_wave else prior[0]
            up_abs = up_wave if up_wave else prior[1]
            if dl_abs != prior[0] or up_abs != prior[1]:
                chain.ledger[slot_ts] = [dl_abs, up_abs]
                if len(chain.ledger) > _EV_CORRECTION_SLOT_CAP * 2:
                    del chain.ledger[next(iter(chain.ledger))]
                if corrections is not None:
                    corrections.append({"t": slot_ts, "dl": dl_wave, "up": up_wave, "abs": [dl_abs, up_abs]})
    return {"t": ts, "dl": dl_v, "up": up_v}


def _ev_close_run(
    run: _EvDirRun,
    d: int,
    cur: int,
    ts: float,
    pre_ts: Optional[float],
    si: float,
    closed: Optional[tuple],
    cov_close_ms: int,
    marked: bool,
    broke: bool,
    sink,
    cov_by_ts: dict,
) -> Optional[int]:
    """步进收口(读侧 fold 步进分支镜像): 摊配判定 + 份额分配(链在回看界内 = 逐槽项面
    + 修正帧; 锚龄超界 = 单段合成项回退, 份额无槽位身份) -> 返回本槽差分值 -> 游程重立。

    - 匹配路径项面 = 游程逐槽项 + 已裁前缀虚拟首项(键 None, 份额弃入 —— 读侧冷算
      g=None 项 bucket_add 弃入同判; 仅 run_prefix 入参的写法会把被裁项份额质量错落到
      首保留项组, traffic_group_cache 评审 #6 同款结论);
    - 回退路径 = 旧单段锚形(z 型收口: 游程起点前一个引导间隔; 其余: span=实测对跨,
      cov=收口覆盖, 空项面)—— 超界游程读侧在窗内重立锚分母不可复现, 有界差由对账吸收。
    """
    step = cur - run.value
    if run.anchor_ts >= ts - _V4_SEAM_LOOKBACK_S:
        anchor_ts = run.anchor_ts
        span_ms = int(round((ts - anchor_ts) * 1000))
        # 项面 z 形签名 = run.all_z(滚动污染旗 ≡ 读侧全量项面 all(z) —— r 型等值槽入项
        # 即 False 且游程代内不复位; 逐项传旗而非 True, 否则无前缀时污染面漏检)
        items = ([(None, run.prefix_cov, run.all_z, 0.0)] if run.prefix_cov else []) + [
            (slot_ts, cov, run.all_z, slot_ts) for slot_ts, cov in run.items
        ]
        cov_ms = run.prefix_cov + sum(cov for _, cov in run.items) + cov_close_ms
        for slot_ts, cov in run.items:
            cov_by_ts[slot_ts] = cov
        share_sink = sink
    elif closed is not None and closed[0] == "z":
        # 超界回退(旧单段锚形): 合成项覆盖整段写侧 z 游程(+引导间隔), 份额无槽位身份
        anchor = closed[1] - si
        span_ms = int(round((ts - anchor) * 1000))
        z_cov_ms = int(round((closed[2] - anchor) * 1000))
        items = [(0, z_cov_ms, True, 0.0)] if z_cov_ms > 0 else []
        cov_ms = z_cov_ms + cov_close_ms
        share_sink = _ev_noop_share
    else:
        # 超界回退(缺省面): span = 实测对跨, cov = 收口覆盖, 空项面按覆盖缩放
        span_ms = int(round(((ts - pre_ts) if pre_ts is not None else 0.0) * 1000))
        items = []
        cov_ms = cov_close_ms
        share_sink = _ev_noop_share
    delta = _seam_spread_delta(d, step, span_ms, cov_ms, cov_close_ms, si, marked, items, 0, share_sink)
    run.reset(cur, ts)
    return _ev_fix_value(delta, cov_close_ms, broke)


def _ev_fix_value(delta: Optional[int], cov_close_ms: int, broke: bool) -> Optional[int]:
    """收口/立点槽自身值定影: delta None(重置/断链) -> broke 则 None 否则 0(读侧立点
    c=0 非 broke -> 0 线同判); 覆盖 0(同刻病理面)= 不归因 -> 0; 其余 = 份额余额速率
    (round(delta x 1000 / 覆盖毫秒), 与 GET 同式)。"""
    if delta is None:
        return None if broke else 0
    if cov_close_ms <= 0:
        return 0
    return int(round(delta * 1000 / cov_close_ms))


class _SampleEventsMixin:
    """流量步进事件源 mixin(挂 TrafficSampleModule; 主循环线程独占, 无锁)"""

    # ---------- 观测捕获(采样调用链内的单点) ----------

    def _ev_capture_obs(self, key: str, kind: str, ts: float, dl_total, up_total, closed: Optional[tuple]) -> None:
        """捕获本 tick 该系列的新观测(每系列每 tick 恰一个; 派发点整体消费清空)。
        n 型捕获只为占位(n 不产数据点不推进观测链), 恒被派发点跳过。"""
        self._ev_tick_obs[key] = (kind, ts, dl_total, up_total, closed)

    def _ev_capture_zn(self, key: str, kind: str, ts: float, dl_total, up_total) -> None:
        """_advance_run 出口的 z/n 观测捕获(薄封装: n 型无观测无 totals, 显式置 None)。"""
        if kind == "z":
            self._ev_capture_obs(key, "z", ts, dl_total, up_total, None)
        else:
            self._ev_capture_obs(key, "n", ts, None, None, None)

    # ---------- 派发(采样 handler 收尾, 与 _publish_live_tail 同点) ----------
    # (!事件摊配链生命周期说明: _ev_note_z_open 已随 F2 逐向镜像重设计退役 —— 链在
    #  _publish_traffic_events 的首个 r/z 观测惰性建立, 游程立点/等值入项/步进收口全部
    #  在 _ev_process_obs 链状态机内演进, 不再依赖写侧 z 游程开启登记。)

    def _publish_traffic_events(self) -> None:
        """per-scope 增量派发(主循环线程): 本 tick 捕获的观测 -> 系列点列 batch(差分点
        + 摊配修正点, 升序单帧多点) -> hub.publish_traffic_batch(hub 侧按订阅 scope 扇出:
        global/torrent 直取, group 驻留组值+份额合成绝对修正值, 见 runtime_stream)。

        - 无捕获(该 tick 无任何观测 —— 防御面, 全局恒采常态不发生)直接返回;
        - hub 缺席(ctx.web None / 替身无方法)或无订阅者: 照常算点/摊配/记账(派发值台账
          = 修正合成的前向基准, 评审轮4 —— 零**派发**开销, 非零计算), 只不派发 + 链连续
          性: 订阅者中途加入时 prev_obs 与游程状态/台账已在位, 首帧即真值, 修正帧照常;
        - n 型观测: 置链 marked 标记(读侧 n 槽标记同判)后跳过(无数据点, 断连语义);
          r/z 型推进 prev_obs 并交链状态机(_ev_process_obs), 活跃时算点+收修正帧。
        派发异常不上抛(事件是加速手段, 丢失退化 GET 轮询, 与 notify 同纪律)。"""
        obs, self._ev_tick_obs = self._ev_tick_obs, {}
        if not obs:
            return
        hub = getattr(self._ctx, "web", None)
        active = (
            hub is not None and callable(getattr(hub, "publish_traffic_batch", None)) and
            callable(getattr(hub, "traffic_stream_active", None)) and hub.traffic_stream_active()
        )
        si = self._effective_interval or 1.0
        batch: dict = {}
        prev = self._ev_prev_obs
        for key, (kind, ts, dl_total, up_total, closed) in obs.items():
            chain = self._ev_z_chain.get(key)
            if chain is None:
                chain = self._ev_z_chain[key] = _EvChain()  # 首观测惰性建立(双向游程立点态)
            if kind == "n":
                # null/断连观测: 无数据点, 置 marked 标记(下一 r/z 观测消费 —— 读侧 n 槽
                # 置位同判), 观测链/游程状态机不动(读侧 n 槽不入 run 循环同判)
                chain.marked = True
                continue
            pre = prev.get(key)
            prev[key] = (ts, dl_total, up_total)  # 观测链推进(r/z 同; 链首/重置形态由点函数判)
            corrections = [] if active else None
            try:
                point = _ev_process_obs(chain, kind, ts, dl_total, up_total, pre, si, closed, corrections)
            except Exception:  # 单系列点计算异常不阻断其余系列(事件面非数据面)
                logger.exception(f"流量事件 | {key} 步进点计算失败, 本 tick 该系列缺帧")
            else:
                # 派发值台账无条件入账(含 None 分量; 非活跃面照记 —— 订阅沿之前的槽位
                # 真值基准, 缺位即 [0,0] 误合成擦掉 GET 另一向真值, 评审轮4): 修正点 abs
                # 合成的前向基准面(收口点派发余额等非修正面真值; None 分量原样透传 —— 半
                # None 槽可达为另一向收口的修正目标, abs 携 None 发为空值改写, 良性)
                chain.ledger[ts] = [point["dl"], point["up"]]
                if len(chain.ledger) > _EV_CORRECTION_SLOT_CAP * 2:
                    del chain.ledger[next(iter(chain.ledger))]
                if active:
                    # batch 值 = 点列(升序): 修正点在前新点在末(F2 单帧多点), 无修正 = 单点
                    pts = corrections if corrections else []
                    pts.append(point)
                    batch[key] = pts
        self._ev_prune_stale_keys()
        if not batch:
            return
        try:
            hub.publish_traffic_batch(batch)
        except Exception:
            logger.exception("流量事件 | 步进事件派发失败(丢失退化 GET 轮询)")

    def _ev_prune_stale_keys(self) -> None:
        """内存卫生(评审 #2-3): 当前采样面之外的系列键差集清除 _ev_prev_obs/_ev_z_chain
        —— 种子删除/qB 移除后其观测游标与摊配链随种子 churn 单点回收(否则随种子删除
        单调无界增长)。判定面 = 当前 by_hash 种子集(全局恒在): 断连期 by_hash 不变,
        链照常保留(恢复后收口摊配续上); 种子淘汰/删种即清。主循环线程单点, 无锁。"""
        by_hash = getattr(self._ctx.store, "by_hash", None)
        if by_hash is None:
            return
        alive = {GLOBAL_SERIES_KEY}
        alive.update(_TORRENT_KEY_PREFIX + rec.hash for rec in by_hash.values())
        for table in (self._ev_prev_obs, self._ev_z_chain):
            for key in [k for k in table if k not in alive]:
                del table[key]
