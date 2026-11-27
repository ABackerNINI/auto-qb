"""qB 口径流量图三 GET 端点的读侧共享装配(plan 26-10-03-0946 方案C P4, §08; v3 翻转
plan 26-10-04-1957 S3b, §05.2-§05.4)

三端点(global / torrent / group)的公共口径收在这里, 各域 router 在 build_router 时自建
一个实例(一域恰一端点, last-good 快照按 window 分键互不串扰):

- 响应形状三域一致: {"points": [...], "totals": [...], "meta": {...}}(§08); points/totals
  为窗口栅格上「桶值 | null」定长数组, meta = window/interval_s/sample_interval_s/source/
  stale + server_started_at(P4, plan 26-10-15-0829: 本进程出生时刻, 前端据此区分重启缝与
  停机洞; sample_interval_s = 生效采样间隔, plan 26-11-14-1313 F6 只增键 —— 与 interval_s
  分离的显示口径: raw 段桶宽经采样整倍加宽后可与采样间隔不等(26-11-15-1104 F1 后可为半秒值),
  agg 段窗二者恒不同)。
  interval_s = 桶宽: raw 段窗 = 组距标称 k x 采样间隔(schema=2), 3d/7d/30d = 3600, 6mo/1y = 86400
  (本地日界), all = 标称月长(真实月长按行间隔, 点位真值在 points[].t, 前端按真值落点)。
- 未启用(qb_traffic 缺省 None / enabled=false / data_dir 为空防御)或无数据 -> 空态
  (points/totals 空数组 + meta), 与 /api/traffic/history 未启用空数组分支同构。
- window 查询参数仅认 WINDOW_NAMES(13 档, D4), 其余 400(客户端错误不 500)。
- 读盘 v4(plan 26-10-04-1957 R2 换代立, 只读 qb-traffic-v4/ 新目录): raw 段窗(1m-24h)经
  V4DayCache.read_window 按窗口日期集合只读涉及天文件(读起点 = 样本分组装配的消费下界
  t0 - 采样间隔 - 回看界, 窗首种子 D3 与接缝锚回看给足 —— 26-11-18-0037 阶段 1 T1b;
  24h 窗常态 3 个/t0 相位近日界边角至多 4 个), 槽流 -> core.traffic_group_assembly
  样本分组装配(§03 契约: points 每点带 t 的样本分组点列, 缺口 = 显式空值点; meta
  schema=2/stride=k; 26-11-27 S1a F3: k>1 组键 = 时间桶锚, 输出形状 = 脊柱点列 +
  活尾组点(末个真值点, 进行中桶真实均值) —— 组界与窗位置无关, 滑动窗对账已闭合桶点
  逐位不动(INV-3 对账零形状改写; 响应 payload 形状不变, 前端 S2 折叠以 meta.stride x
  sample_interval_s 同式桶宽消费)), 经 core.traffic_group_cache.V4SeriesGroupCache 分组点列缓存
  (T1c-1: 天游标只展新增槽 + 逐样本前缀和, 重复请求 O(组数) 现推组界 —— 旧挂钟桶面
  (F1 桶宽/F2 归桶/F3 持有/F4-2 V4SeriesBucketCache 桶值缓存)已随 T1c-2 退役删除);
  agg 段窗(3d/7d/30d/6mo/1y/all)经 V4DayCache.read_agg 单文件读取
  (mtime/size 键控缓存), 行按 kind 直映栅格桶(3d+ 组图由 M×31 -> M×1 次文件读取;
  dl_avg 已是真均值, 不做差分变换; agg 段行直映本就毫秒级, 不设桶值缓存面)。
- 活尾合流(S6 验收追加, 2026-10-05): raw 段窗在磁盘块之外合流采样模块活尾快照
  (未落盘 buffer 记录 + 开放游程, handler 每轮整体替换引用)—— 图面尾部随采样节拍实时,
  不等 flush_interval 落盘; 槽 ts 镜像保证下按 ts 精确去重(traffic_group_cache
  _tail_slots: 保留严格更晚后缀 —— 复原在调用方 v4_live_tail_slots, 去重在缓存锁内),
  快照与 flush 竞态不重不漏; 活尾槽带绝对 totals, 差分链跨盘/尾接缝自然延续。
  持有链端延伸(F4, 计划 26-11-14-1313)已随挂钟桶面退役(26-11-18-0037 D2, T1c-2 删
  v4_live_tail_slots 的 now/max_gap_s 形参面 —— 复原即纯槽序), 新契约尾组恒真值无克隆:
  尾点 = 最新真实样本, 每 tick 随样本更新; 停滞/断连不造点(诚实)。agg 段窗(3d+)活尾
  合流不动 —— pending_agg 开放桶部分行已有自己的合成段。
  agg 段窗(3d+)的活尾合流(S7 验收追加, 2026-10-14): 同一快照的 pending_agg 未封口
  部分行(开放小时/当日/当月)按 epoch 与磁盘封口行合流(v4_merge_agg 口径, 与写侧
  _agg_merge_prev 同判据)—— 补「图尾停在最后一个封口桶」的真空(用户报「3 天及以上
  视图只显示到 14 日 0 点, 实际已到 1 点」); month 段(all)的数据面铺格因此计入活尾
  当月行, 组端点逐成员合流且空态判据计入活尾。
- 读取失败(Windows 竞态等瞬态 OSError)不以空态冒充「无数据」: 回退上一份成功响应并标
  meta.stale=true(§08「最坏返回上一秒快照 + stale」), 无历史快照才回本次现算结果。
  last-good 每端点每 window 仅存一份、每次成功现算后覆盖 —— 这是竞态兜底快照, 不是聚合
  缓存(组聚合仍每请求现算, §04.3)。
- 组端点(§04.1 -> §05.4 v3): key 收当前指纹 base64url(同 /api/groups/{key} 通道, 畸形
  400), 成员集 = 查询时刻 store.groups[指纹键]; 聚合口径在 core.traffic_grid 纯函数层
  (API 层现算不做聚合缓存); 「借 global 判 null」退役 —— 桶 null 由成员自身观测面裁决
  (任一成员 r/z 观测即程序存活真值); 指纹解析不到成员 / 组从未产过流量(全部成员无块无
  agg 行, v4_earliest_row_ts 全 None)-> 空态。
"""
from typing import Optional

from fastapi import HTTPException

from ...core import traffic_grid as tg
from ...core.traffic_group_assembly import group_null_lo
from ...core.traffic_group_cache import V4SeriesGroupCache
from ...core.traffic_limits import LimitsCache, limits_events_for_window
from ...core.traffic_store import (
    GLOBAL_KEY,
    TORRENT_KEY_PREFIX,
    V4DayCache,
    v4_series_dir,
)
from ...core.traffic_store_codec import v4_live_tail_slots
from ...infra.clock import SYSTEM_CLOCK
from .common import group_key_param

#: window 查询参数合法值(§08 + plan 26-10-04-1957 §05.3/D4: 1m-24h 与 qB 速度图窗口对齐
#: + 3d/7d/30d 消费 agg hour 行 + 6mo/1y 消费 day 行 + all 消费 month 行, 共 13 档;
#: 90d 拍板延后不上); 其余一律 400
WINDOW_NAMES = ("1m", "5m", "30m", "3h", "6h", "12h", "24h", "3d", "7d", "30d", "6mo", "1y", "all")

#: 本进程出生时刻(P4 接缝标记锚点, plan 26-10-15-0829): 取模块首次导入时刻 ≈ 进程启动后
#: webui 装配期 —— host.start_all 内 webui 模块建 app 时经 routes 导入本模块, 恒先于主循环
#: 首拍的第一个采样入账; web 段热重载会重建 router(重新构造本类)但**不重新导入**本模块,
#: 时刻不随热重载漂移 —— 锚点必须钉在进程级而非 router 实例级(web 热重载不重启采样链,
#: 不构成数据接缝)。语义 = 「当前服务进程何时开始」: 前端把「数据链末点早于右沿且本时刻
#: 落在尾部未观测区」的尾区读成重启缝(「数据接缝中」)而非停机洞(判据单点在
#: static/shared/qb_traffic_chart.js _qbSeamHint, node 单测钉住)。模块常量非配置键
#: (与 P2 seam 常量同族, 无 validate_config 面)。
_SERVER_STARTED_AT = SYSTEM_CLOCK.now()  # 模块导入期叶子取时走单点(挂钟语义, 接缝锚点)


def parse_window(window: str) -> str:
    """window 查询参数校验: 仅 WINDOW_NAMES, 其余 400(非法值 4xx, §08 验收判据)"""
    if window not in WINDOW_NAMES:
        raise HTTPException(status_code=400, detail="window 须为 " + "|".join(WINDOW_NAMES))
    return window


def _group_merge_points(member_pts: list, member_tots: list) -> tuple:
    """成员分组点列 -> 组点列/组 totals(E6 组图 Σ 现算, 26-11-18-0037 阶段 1 T1b)

    成员同 tick 采样 -> 逐成员分组点列同构, Σ 按 t 合并(t 并集升序; 同构成员即逐位对齐;
    窗中段入组的部分数据面成员按其自有 t 落并集 —— 每成员字节都落组, 守恒不丢)。口径
    逐条对账旧面 tg.group_*(成员观测面裁决承袭):
    - null 裁决 = group_null_mask 同判: 该 t 任一成员有真值点(totals 非 None)即非 null;
      全员无真值点(无点 / 显式空值点 / 全 None 真值点)-> 组空值点 {t, dl: None, up: None}
      + totals None(旧 v4_grid_obs 剔 null 点同判);
    - 速率 Σ = group_rate_points 同判: 成员已知向求和(未知向按 0 计), 有成员观测而全成员
      该向皆未知 -> 该向 None(断链未知不画 0 值孤点, issue 26-10-16-0954 语义承袭);
    - totals Σ != group_totals_points: 其输入是绝对快照、函数内做相邻桶差分; 新成员
      totals 已是装配内「逐样本先差分再求和」的组粒度增量(跨缺口字节承袭在成员自己的
      点列里), 再差分即字节双扣 —— 组 totals = 逐成员逐向求和(缺失/重置向按 0 计,
      group_totals_points 的缺失贡献 0 口径), Sigma(组 totals) = Sigma(成员 totals)
      恒等(E6 字节守恒对账锚)。
    """
    idxs = []  # 逐成员 t -> 点下标(升序遍历后写胜出: 同刻发射序空值点在前、真值点在后,
    # 后写恒取真值点 —— 成员自身同刻「空值标记 + 真值点」并存的病理面以真值裁决)
    ts_all = set()
    for pts in member_pts:
        idx = {}
        for i, p in enumerate(pts):
            idx[p["t"]] = i
            ts_all.add(p["t"])
        idxs.append(idx)
    out_pts: list = []
    out_tots: list = []
    for t in sorted(ts_all):
        has_obs = False
        dl = up = 0
        dl_known = up_known = False
        tot_dl = tot_up = 0
        for pts, tots, idx in zip(member_pts, member_tots, idxs):
            i = idx.get(t)
            if i is None:
                continue  # 该成员此 t 无点(无行成员): 按 0 计, 不设观测
            p = pts[i]
            tot = tots[i]
            if tot is None:
                continue  # 显式空值点(缺口): 无观测(旧 v4_grid_obs 剔 null 点同判)
            if p["dl"] is None and p["up"] is None and tot["dl"] is None and tot["up"] is None:
                continue  # 全 None 真值点(无差分无快照): 旧 v4_grid_obs 剔除同判
            has_obs = True
            if p["dl"] is not None:
                dl += p["dl"]
                dl_known = True
            if p["up"] is not None:
                up += p["up"]
                up_known = True
            if tot["dl"] is not None:
                tot_dl += tot["dl"]
            if tot["up"] is not None:
                tot_up += tot["up"]
        if not has_obs:
            out_pts.append({"t": t, "dl": None, "up": None})
            out_tots.append(None)
        else:
            out_pts.append({"t": t, "dl": dl if dl_known else None, "up": up if up_known else None})
            out_tots.append({"t": t, "dl": tot_dl, "up": tot_up})
    return out_pts, out_tots


class QbTrafficChartApi:
    """单域流量图端点的读侧装配(每域 router 一实例; 无锁 —— 只读 + 原子替换读语义)"""
    def __init__(self, manager) -> None:
        self._manager = manager
        # 构造期预建(路径纯计算): 惰性建无锁在 Web 线程池并发首访同一端点时会双构造、其一
        # 被引用覆盖丢弃(仅损失一份解析缓存, 但契约依赖实现时序; issue 26-10-06-0028
        # chore-lazy-init-double-construct)。data_dir 为 R 级重启闸字段(热重载拒绝项), 改动
        # 即整体重启重建 router —— 预建无快照失效面。
        # data_dir 缺字段(测试替身 config)时落空串 = 未启用防御语义, 用法仍由 _feature_on 兜底
        self._v4cache = V4DayCache(getattr(manager.config, "data_dir", ""))
        self._last_good: dict = {}  # window 名 -> 最近一次成功现算的响应(竞态兜底, 非聚合缓存)
        # 分组点列缓存(26-11-18-0037 阶段 1 T1c-1, §03): raw 段窗样本分组装配的增量
        # 游标缓存(天游标只展新增槽 + 逐样本前缀和, 温态 O(组数) 现推组界, 与冷算逐位
        # 等价)—— 26-11-15-1104 F4-2 桶值缓存(V4SeriesBucketCache)的改造转世, 旧类
        # 本体已随 T1c-2 挂钟桶面退役删除。实例随本装配体每域一份 —— 实例身份即隔离
        # 边界(qB 多实例不同 data_dir 不同实例)
        self._bucketcache = V4SeriesGroupCache()
        # 限速历史读侧缓存(plan 26-10-12-0535 D3″): 构造期预建(同 issue 26-10-06-0028 时序
        # 契约); data_dir 缺字段时落空串 = 未启用防御语义(read_day 恒空)
        self._limitscache = LimitsCache(getattr(manager.config, "data_dir", ""))

    # ---------- 基础件 ----------

    @property
    def v4cache(self) -> V4DayCache:
        """v4 读侧缓存(天文件按天解析缓存 + agg.dat 解析缓存; 构造期预建, 只读引用)"""
        return self._v4cache

    @property
    def bucketcache(self) -> V4SeriesGroupCache:
        """分组点列缓存(T1c-1, 26-11-18-0037 §03; 构造期预建, 只读引用)"""
        return self._bucketcache

    @property
    def limitscache(self) -> LimitsCache:
        """限速历史读侧缓存(plan 26-10-12-0535 D3″; 构造期预建, 只读引用)"""
        return self._limitscache

    def _limits_list(self, grid: tg.WindowGrid) -> list:
        """窗口 -> 限速历史事件序列(D3″, 三作用域同源 26-10-08 拍板): 全局限速一份,
        global/torrent/group 三个 payload 共用 —— 分组/单种不另读文件。无记录/读失败 =
        [](事件缺口诚实缺线, 不冒充空态也不 500 —— limits 是注解面非数据面, 缺失前端
        只是不画线)。"""
        try:
            return limits_events_for_window(self._limitscache, grid.t0, grid.t1)
        except Exception:
            return []

    def _conf(self):
        return self._manager.config.qb_traffic

    def _feature_on(self) -> bool:
        """功能启用判定: qb_traffic 缺省(None)/enabled=false/data_dir 为空(防御, 对齐采样器)都算未启用"""
        conf = self._conf()
        return conf is not None and bool(conf.enabled) and bool(self._manager.config.data_dir)

    def _sample_interval(self) -> float:
        """生效采样间隔(秒, D10 单点): qb_traffic 段存在取 multiplier * main_tick(与采样器
        同调, raw 段桶宽与 meta.sample_interval_s 同源), 未启用空态兜底 DEFAULT_SAMPLE_INTERVAL_S
        (D11 保留 30s)。main_tick 的 getattr/or 防御只兜「config 对象缺属性」的替身形 ——
        生产 config 经 validate_config(main_tick >= 0.5, multiplier >= 1)恒正值; 异常 0 值
        不会被这里静默吞掉, build_grid 对非正 si fail-fast raise(黄金法则 4)。"""
        conf = self._conf()
        if conf is not None:
            return tg.effective_sample_interval(
                conf.sample_interval_multiplier,
                getattr(self._manager.config, "main_tick", 0.0) or 0.0
            )
        return tg.DEFAULT_SAMPLE_INTERVAL_S

    def _grid(self, window: str) -> tg.WindowGrid:
        """当前时刻的时间栅格; raw 段窗(1m-24h)= 窗界载体(26-11-18-0037 T1c-2: 挂钟桶面
        退役, buckets 恒空, t1 浮点挂钟; 未启用/缺省兜底 si 30s),
        hour 段窗(3d/7d/30d)恒 3600s, day 段窗(6mo/1y)= 本地日界 86400s;
        month 段窗(all)栅格由数据面定, 此处只出空 buckets 兜底形(空态 meta 用)。
        26-11-18-0037 T1b: raw 段桶宽不再进 meta(组端点契约下 meta.interval_s 转组距
        标称 k x si)—— raw 路径只取本栅格的窗界(t0/t1, 限速事件取数界 + 装配窗)与
        window 名, 桶面仅 agg 段窗继续消费。"""
        sample = self._sample_interval()
        if tg.WINDOW_SPECS[window][1] == "month":
            return tg.build_month_grid((), SYSTEM_CLOCK.now())  # 请求处理叶子走取时单点(挂钟)
        return tg.build_grid(window, SYSTEM_CLOCK.now(), sample)

    def _meta(self, grid: tg.WindowGrid, stale: bool, stride: Optional[int] = None) -> dict:
        """meta 装配单点(全部出口——正常/空态/组空态——都经此, P4 新键只增不改: 旧前端忽略
        未知键, 降级 last-good 分支按键展开同样携带)。sample_interval_s = 生效采样间隔
        (plan 26-11-14-1313 F6 后端半, P4 响应契约键, 非 validate_config 面)。
        span_s = 窗口时长(grid.t1 - grid.t0, 整值归一 int 沿桶宽惯例): 名义窗左缘锚,
        前端 SSE 步进列头部修剪单点消费(2026-11-21, 详 _qbTrimStaleHead) —— WINDOW_SPECS
        的窗长语义经栅格单点下发, 前端不复制窗名->秒映射(漂移面零增量)。
        raw 段窗(26-11-18-0037 §03 meta 契约, D6): stride 非 None 时 = 样本分组契约响应
        —— 六键全保留, 新增 schema=2 与 stride=k, interval_s 语义转组距标称 = k x 采样
        间隔(整值归一 int, 沿桶宽惯例); stride=None(agg 段窗/未启用空态)= 旧形,
        interval_s = grid.interval(agg 段窗一个字不动, D4)。"""
        si = self._sample_interval()
        span = grid.t1 - grid.t0
        if float(span).is_integer():
            span = int(span)
        meta = {
            "window": grid.name,
            "interval_s": grid.interval,
            # span_s = 窗口时长(t1 - t0, 名义窗左缘锚; 26-11-21 前端 SSE 步进列头部修剪
            # _qbTrimStaleHead 消费 —— 显示列左缘 = 尾t - span_s, 两笔对账 GET 之间随尾点
            # 推进同步前移, 根除「只增尾不剪头 -> auto x range 跨度增长 -> 整列 x 向压缩」;
            # month 段窗(all)= 数据面跨度, 前端 schema=2 门天然不消费(旧契约无 schema 键)。
            # F 系只增键先例: 旧前端忽略未知键, last-good 分支按键展开同样携带(P4 口径)。
            "span_s": span,
            "sample_interval_s": si,
            "source": "qb",
            "stale": stale,
            "server_started_at": _SERVER_STARTED_AT,
        }
        if stride is not None:
            interval = stride * si
            if float(interval).is_integer():
                interval = int(interval)
            meta["schema"] = 2
            meta["stride"] = stride
            meta["interval_s"] = interval
        return meta

    def _live_tail(self, key: str):
        """采样模块活尾快照(S6 验收追加): 未落盘 buffer 记录 + 开放游程的当轮冻结副本,
        raw 段窗合流使图面尾部随采样节拍实时(不等 flush_interval)。模块宿主缺位(manager
        替身 / 功能未启用 / 模块未注册)返回 None —— 活尾纯增益, 缺席即退回纯磁盘读路径。"""
        host = getattr(self._manager, "host", None)
        get = getattr(host, "get", None) if host is not None else None
        mod = get("qb_traffic") if callable(get) else None
        if mod is None:
            return None
        return getattr(mod, "live_tail", {}).get(key)

    def _live_agg_rows(self, key: str, kind: str) -> tuple:
        """活尾快照的未封口聚合部分行(S7, 2026-10-14; 按段 kind "hour"/"day"/"month"
        过滤): 采样模块每轮随活尾发布的开放桶部分行(开放小时/当日/当月), agg 段窗读侧
        按 epoch 与磁盘封口行合流补图尾真空。无快照/无该型行 = ()。"""
        tail = self._live_tail(key)
        if tail is None:
            return ()
        return tuple(r for r in getattr(tail, "pending_agg", ()) or () if r.kind == kind)

    def _assemble_series_raw(self, key: str, grid: tg.WindowGrid, sample: float):
        """raw 段窗单系列装配(26-11-18-0037 阶段 1 T1b/T1c-1): 天文件窗(读起点 = 装配
        消费下界 t0 - si - 回看界, 给足窗首种子 D3 与接缝锚回看 —— 新装配的种子逻辑
        内建, 窗外前缀只作差分基线不产组点)+ 活尾快照纯槽复原(无持有延伸)按 ts 去重
        并入磁盘链尾 -> 分组点列缓存(core.traffic_group_cache, 冷态全量装配入缓存 /
        温态增量推进, 与冷算逐位等价)。返回 (GroupAssemblyResult, blocks, tail_slots)
        —— blocks/tail_slots 供组端点空态判据(v4_earliest_row_ts 承袭)复用。OSError
        不在本方法内捕(调用方降级处置, §08)。读窗起点 = 装配消费下界单点
        group_null_lo(t0, si)(评审 #3: 不在端点侧重 derive t0 - si - 回看界 —— 三处
        消费面[装配内部/缓存 null_lo/本读窗起点]同源引用, 重 derive 漂移无 fail-fast)。"""
        read_lo = group_null_lo(grid.t0, sample)
        days = self.v4cache.read_window(key, read_lo, grid.t1)
        tail = self._live_tail(key)
        # 活尾纯槽复原(持有延伸形参面已随 T1c-2 退役, 复原即纯槽序): 复原在调用方
        # (本方法), 与磁盘链的 ts 去重在缓存锁内(基准 = 磁盘链末槽)
        raw_tail = v4_live_tail_slots(tail) if tail is not None else ()
        return self._bucketcache.series_result(key, days, grid, raw_tail, sample)

    def _empty(self, window: str) -> dict:
        """空态(§08): 未启用/无数据 —— points/totals 空数组 + meta(raw 段窗 = 样本分组
        契约形: schema=2 + stride=1(无装配面, k 兜底 1)+ interval_s = 采样间隔组距标称;
        未启用空态先例: /api/traffic/history 的 state=disabled + history=[]); limits 同样
        恒在(未启用 = 记录器同门关闭, 无文件恒 [], 契约形状三域一致)"""
        grid = self._grid(window)
        return {
            "points": [],
            "totals": [],
            "limits": [],
            "meta": self._meta(grid, stale=False, stride=1 if grid.segment == "raw" else None),
        }

    def _respond(
        self,
        grid: tg.WindowGrid,
        points: list,
        totals: list,
        degraded: bool,
        stride: Optional[int] = None,
        over_budget: bool = False
    ) -> dict:
        """装配响应 + last-good 兜底(§08): 读取竞态降级时回上一份成功快照标 stale=true

        - degraded 且有 last-good -> 回 last-good(数据最多旧一个请求周期, 前端按 stale
          提示), 不覆盖缓存; limits 同步回 last-good 的(同源快照, 避免限速段与数据
          各自来自不同时刻的两份拼接);
        - degraded 且无 last-good -> 回本次现算(可能残缺/空), stale=true;
        - 无任何观测 -> 空态(无数据, §08)—— 判据两形态分列(26-11-18-0037 评审 #2,
          「共用同判」不真): agg 定长数组 =「全桶 null」; 样本分组点列 = 空数组(窗内
          无任何槽/标记 —— 无数据而非断连)。新契约下全窗断连(n 游程覆盖窗)产显式
          空值点、走非空分支而非空态(§03/E3: 前端停流/断连徽标依赖显式空值点),
          分组点列元素恒为字典、null 由显式空值点承载;
        - 仅成功响应入 last-good(降级响应绝不覆盖上一份好快照);
        - limits 字段(plan 26-10-12-0535 D3″)三作用域同源附加 —— 空态/全 null 响应同样
          携带(数据真空 ≠ 限速未知, 记录起点在窗口内时图面仍可出限速段)。
        stride = raw 段窗分组口径 k(26-11-18-0037 §03 meta 契约: schema=2 + stride=k +
        interval_s 组距标称); agg 段窗不传 = meta 旧六键形(D4: agg 段窗零改动)。
        over_budget = 装配超预算如实标注(§03 分组口径: 缺口标记数 >= MAX_RAW_POINTS
        时预算数学不可达, 按 k 上限交付; 26-11-18-0037 评审 #1 接线 —— 之前两端点
        raw 调用面整体丢弃, 前端永不可见): 仅真值时 meta 携带 over_budget=true
        (D6 meta 只增不改 —— 缺省形无该键, 旧前端/降级 last-good 分支无感; last-good
        快照的 meta 已含该键, 降级回放自然承袭)。
        """
        limits = self._limits_list(grid)
        if degraded:
            good = self._last_good.get(grid.name)
            if good is not None:
                return {
                    "points": good["points"],
                    "totals": good["totals"],
                    "limits": good["limits"],
                    "meta": {
                        **good["meta"], "stale": True
                    },
                }
        meta = self._meta(grid, stale=degraded, stride=stride)
        if over_budget:
            meta["over_budget"] = True
        if not any(p is not None for p in points):
            payload = {
                "points": [],
                "totals": [],
                "limits": limits,
                "meta": meta,
            }
        else:
            payload = {
                "points": points,
                "totals": totals,
                "limits": limits,
                "meta": meta,
            }
        if not degraded:
            self._last_good[grid.name] = payload
        return payload

    # ---------- 三端点(§08; v4 读侧 §05.2-§05.4) ----------

    def payload_global(self, window: str) -> dict:
        """GET /api/traffic/qb/global: 全局系列(qb-traffic-v4/global/ 天文件 + agg.dat)"""
        parse_window(window)
        if not self._feature_on():
            return self._empty(window)
        return self._payload_series(GLOBAL_KEY, window)

    def payload_torrent(self, hash_text: str, window: str) -> dict:
        """GET /api/traffic/qb/torrent/{hash}: 单种系列(torrents/<hash>/; 非活跃期无行 = 断线)"""
        parse_window(window)
        try:
            v4_series_dir(self._manager.config.data_dir, TORRENT_KEY_PREFIX + hash_text)
        except ValueError:
            raise HTTPException(status_code=400, detail="种子哈希非法") from None
        if not self._feature_on():
            return self._empty(window)
        return self._payload_series(TORRENT_KEY_PREFIX + hash_text, window)

    def payload_group(self, key_text: str, window: str) -> dict:
        """GET /api/traffic/qb/group/{key}: 组系列读侧现算(§04.1; 组不落盘, Σ 成员观测面)

        key 与成员集解析同 /api/groups/{key} 通道(短号反查 -> store.groups 查表); 聚合口径
        (成员求和 / 逐成员差分 / null 由成员观测面裁决)全部在纯函数层: raw 段窗 =
        成员逐一过样本分组装配(26-11-18-0037 阶段 1 T1b, 同 tick 采样逐成员点列同构)
        -> _group_merge_points 按 t 合并 Σ 现算(E6); agg 段窗 = 成员 agg 行合流 -> 旧
        tg.group_* 三函数(成员观测面裁决承袭); 不再读全局系列(「借 global 判 null」
        退役, §05.1/§05.4)。
        """
        parse_window(window)
        key = group_key_param(key_text, self._manager)  # 格式错 400 / 查不到 404(同 /api/groups/{key} 通道)
        if not self._feature_on():
            return self._empty(window)
        members = self._manager.store.groups.get(key)
        if not members:
            return self._empty(window)  # 指纹解析不到成员(组不存在/已无成员)-> 空态(§08)
        seg = tg.WINDOW_SPECS[window][1]
        degraded = False
        if seg == "raw":
            grid = self._grid(window)
            sample = self._sample_interval()
            member_res = []
            member_blocks = []
            member_has_tail = []
            # 成员循环一律先取 tuple 快照再迭代(读侧快照纪律, 同 fs.py api_open_path /
            # hr.py mark_local_present, issue 26-10-06-0028 E-01): 本方法在 Web 线程执行,
            # 主循环 grouping_mod._leave_group 会对同一活列表原地 members.remove(hash),
            # 直接迭代遇删除会索引左移跳过一个成员(raw/agg 两段成员循环同规)
            for h in tuple(members):
                res = None
                blocks = ()
                tail_slots = ()
                try:
                    res, blocks, tail_slots = self._assemble_series_raw(TORRENT_KEY_PREFIX + h, grid, sample)
                except OSError:
                    degraded = True  # 读取竞态: 该成员按空观测面计, degraded 走 last-good 兜底
                member_res.append(res)
                member_blocks.append(blocks)
                member_has_tail.append(bool(tail_slots))
            if all(
                tg.v4_earliest_row_ts(blocks, None) is None and not has_tail
                for blocks, has_tail in zip(member_blocks, member_has_tail)
            ):
                # 组从未产过流量(无任何成员块且无成员活尾)-> 空态(§08; v4_earliest_row_ts
                # 判据承袭); 降级时如实标 stale; limits 仍同源附加(数据真空 ≠ 限速未知,
                # 记录起点在窗口内时限速段照给)
                return {
                    "points": [],
                    "totals": [],
                    "limits": self._limits_list(grid),
                    "meta": self._meta(grid, stale=degraded, stride=1),
                }
            # 组 Σ 现算(E6): 降级成员按空点列计(旧 member_obs={} 同构); meta.stride =
            # 成员装配 k 的最大值(同窗同 si 下 k_init 同源, 同构成员恒同 k; 部分数据面
            # 成员 k 更小 —— 取最大 = 窗内最全成员口径); over_budget = 成员或(任一成员
            # 超预算即组标注, 26-11-18-0037 评审 #1 —— 成员循环解构面此前整体丢弃)
            points, totals = _group_merge_points(
                [r.points if r is not None else () for r in member_res],
                [r.totals if r is not None else () for r in member_res],
            )
            stride = max(r.stride if r is not None else 1 for r in member_res)
            over_budget = any(r.over_budget for r in member_res if r is not None)
            return self._respond(grid, points, totals, degraded=degraded, stride=stride, over_budget=over_budget)
        else:
            aggs = []
            live_tails = []
            for h in tuple(members):  # 同上: 读侧快照迭代(主循环 _leave_group 原地 remove)
                try:
                    aggs.append(self.v4cache.read_agg(TORRENT_KEY_PREFIX + h))
                except OSError:
                    degraded = True
                    aggs.append(None)
                live_tails.append(self._live_tail(TORRENT_KEY_PREFIX + h))

            def _rows(a):
                if a is None:
                    return ()
                return a.hours if seg == "hour" else a.days if seg == "day" else a.months

            def _live_rows(t):
                # S7: 成员活尾未封口部分行(按段 kind)—— 与磁盘封口行按 epoch 合流
                if t is None:
                    return ()
                return tuple(r for r in getattr(t, "pending_agg", ()) or () if r.kind == seg)

            if all(
                (a is None or not (a.hours or a.days or a.months)) and not _live_rows(t)
                for a, t in zip(aggs, live_tails)
            ):
                # 组从未产过流量(成员无任何 agg 行且无活尾部分行)-> 空态(§08; v2 not p.zruns
                # 判据的 v3 平移); limits 同源附加(同上)
                return {
                    "points": [],
                    "totals": [],
                    "limits": self._limits_list(self._grid(window)),
                    "meta": self._meta(self._grid(window), stale=degraded)
                }
            if seg == "month":
                # all 视图栅格由成员月行数据面的并集定(首末自然月逐月铺格, 缺失月 = null);
                # S7: 活尾当月部分行并入铺格面(否则当前月桶不在栅格内被合流丢弃)
                epochs = [r.epoch for a in aggs if a is not None for r in a.months]
                epochs += [r.epoch for t in live_tails for r in _live_rows(t)]
                grid = tg.build_month_grid(epochs, SYSTEM_CLOCK.now()) if epochs else self._grid(window)
            else:
                grid = self._grid(window)
            member_obs = [tg.v4_agg_obs_live(_rows(a), _live_rows(t), grid) for a, t in zip(aggs, live_tails)]
        mask = tg.group_null_mask(member_obs, grid)
        points = tg.group_rate_points(member_obs, grid, mask)
        totals = tg.group_totals_points(member_obs, grid, mask)
        return self._respond(grid, points, totals, degraded=degraded)

    # ---------- 单系列装配(raw / agg 两段合流, §05.3) ----------

    def _payload_series(self, key: str, window: str) -> dict:
        """global/torrent 共用单系列装配: raw 段窗 = 天文件 + 活尾槽 -> 样本分组装配
        (26-11-18-0037 阶段 1 T1b 冷算直连, 窗首种子 D3 由装配消费下界内建)-> 样本分组
        点列直出(§03 契约); agg 段窗 =
        agg 行直映栅格(all 的栅格由月行数据面定; dl_avg 已是真均值, 不做差分变换) +
        活尾未封口部分行按 epoch 合流(S7, v4_agg_obs_live —— 补 3d+ 图尾真空)。
        OSError(读取竞态)-> degraded, 回退 last-good / 空态标 stale(§08), 不以空态冒充无数据。"""
        seg = tg.WINDOW_SPECS[window][1]
        if seg == "raw":
            grid = self._grid(window)
            try:
                res, _blocks, _tail_slots = self._assemble_series_raw(key, grid, self._sample_interval())
                # over_budget 随 GroupAssemblyResult 一并接线(26-11-18-0037 评审 #1:
                # 单系列解构面此前整体丢弃该字段, §03「标注超预算」半边未落 meta)
                points, totals, stride = list(res.points), list(res.totals), res.stride
                over_budget = res.over_budget
                degraded = False
            except OSError:
                points, totals, stride, over_budget, degraded = [], [], 1, False, True
            return self._respond(grid, points, totals, degraded=degraded, stride=stride, over_budget=over_budget)
        grid = None if seg == "month" else self._grid(window)
        try:
            agg = self.v4cache.read_agg(key)
            rows = agg.hours if seg == "hour" else agg.days if seg == "day" else agg.months
            # S7(2026-10-14): 活尾未封口部分行(开放小时/当日/当月)—— agg.dat 只有封口行,
            # 不合流则 3d+ 视图图尾停在最后一个封口桶(用户报「真空: 只显示到 14 日 0 点」)
            live_rows = self._live_agg_rows(key, seg)
            if seg == "month":
                # all 视图数据面铺格计入活尾当月行(否则当前月桶不在栅格内, 合流被窗外过滤丢弃)
                epochs = [r.epoch for r in rows] + [r.epoch for r in live_rows]
                grid = tg.build_month_grid(epochs, SYSTEM_CLOCK.now()) if epochs else self._grid(window)
            obs = tg.v4_agg_obs_live(rows, live_rows, grid)
            degraded = False
        except OSError:
            obs, degraded = {}, True
            if grid is None:
                grid = self._grid(window)
        return self._respond(grid, tg.rate_points(obs, grid), tg.series_totals_points(obs, grid), degraded=degraded)
