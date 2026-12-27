"""TrafficSnapshotModule: 流量快照的所有者(计划 26-10-18-0813 A1/A2; 拍板 D3/D8/D9/D10)

**为什么要有这个模块**: 快照原先由限速曲线任务独家发布 —— 曲线没配, 任务根本不注册, 历史流量图
就永远是空的(结构性死角); 而且同一个方法里既算历史/累计(来源职责)又算目标/实际限速(曲线职责),
两条刷新路径(定时整份替换 / 事件浅拷贝覆写)语义还各说各话。本模块把**来源侧**拿过来:

- 拥有 `ts` / `date` / `source` / `periods` / `history` 五键, 由自注册任务按
  `traffic_source.refresh_interval`(与曲线 `interval` 解绑)周期刷新;
- **事件零读盘补丁**(26-10-21, 用户拍板「读盘本身就是副作用, 要尽量减少读盘」): gtm 阈值
  事件自带当日权威累计, `publish_event` 只改 periods 的 day 行、一次读盘都没有 —— 文件
  读盘全部收拢在 refresh_interval 一个闸门(定时 / 切源 / 兜底)。day 行带**每日高水位
  钳制**: 崩溃恢复时首个 catch-up 事件可能偏低(state.json 比 dat 旧), 钳制抹掉这个
  闪跳, 按日清零; 钳制源 = max(事件, `_hw`, 当前 day 行)且读盘 ok 分支把当日值回种进
  `_hw`(issue R1#64: `_hw` 不落盘, 只钳它会漏掉「读盘先立高位 -> 偏低事件刷回」;
  当前行仅在 `_hw[今天]` 键在 = 今天已有过发布时才入钳制源 —— 跨午夜未刷新时它是昨日总值);
- 曲线的 `limit` 段经 `publish_limit()` 写入 —— 段级契约代替整体替换: 谁写哪一段写进 API,
  而不是靠"两个任务别同时发"的约定;
- 顶层 `state` 是**派生值**: 一律 `derive_state(source.state, limit.state)`, 没有第二个真相源。

段隔离(D10): 三个 publisher 内部都是「读旧快照 -> 只改自己那段 -> 一次 set_traffic_view」,
所以来源刷新不会把限速浮层的目标值清空, 曲线一轮也不会把历史图清空。

边界: 本模块只读流量文件 + 发布内存快照, **不碰 qB**(不读不写全局限速, 那是曲线模块的事);
事件路径(publish_event)连文件都不读 —— 读盘是成本, 全部收拢在 refresh_interval 闸门。
"""
import logging
from datetime import date
from typing import TYPE_CHECKING, Any, Iterable, List, Optional, Sequence, Tuple

from ...infra.clock import SYSTEM_CLOCK, Clock
from .. import curves
from ..module import AppContext, ApplyResult, BaseModule, PhaseEvent, PhaseRegistry
from ..taskqueue import REQUEUE, Task
from ..traffic_source import agent
from ..traffic_source import paths as traffic_paths

if TYPE_CHECKING:
    from ...config import Config
from ..traffic_source import reader as source_reader
from ..traffic_source.reader import CODE_SOURCE_MISSING

logger = logging.getLogger(__name__)


def read_source_rows(dat_path: str):
    """模块级读取单点(测试可 patch): 返回 DayRow 列表(兼容旧三元组桩)"""
    return source_reader.read_source_series(dat_path)


MODULE_NAME = "traffic_snapshot"

#: 任务名刻意与模块名不同名(沿用 speed_curve -> speed_limit_curve 的既有做法): 模块名是装配面,
#: 任务名是队列面; 同名会让"找模块"与"找任务"的排障检索互相干扰。
TASK_NAME = "traffic_snapshot_refresh"

#: 快照 periods 的**固定**两行(A2): 唯一消费点是 `period == "day"`(顶栏「今日流量」pill),
#: month 供口径对照。曲线侧要的 ND 累计仍由曲线模块自己 `curves.aggregate` 算, 不进快照 ——
#: 快照的 periods 不再是"各曲线 period 的并集", 所以曲线增删不改变快照形状。
PERIODS: Tuple[Tuple[str, str], ...] = (("day", "今日"), ("month", "本月"))

#: 告警段键(计划 26-11-03-1102 S7b): **可选键**, 只有发布过才在; 对象或 None(可达但无异常)
#: —— 不参与 derive_state, 缺失即「无异常」(前端据此不渲染常驻横幅)
ANOMALY_KEY = "gtm_anomaly"

# 段状态取值(契约面; 前端逐批迁移到细分字段, 顶层 state 恒为 derive 结果)
SOURCE_OK, SOURCE_STALE, SOURCE_OFF = "ok", "stale", "off"
LIMIT_OK, LIMIT_DRY_RUN, LIMIT_DISABLED, LIMIT_STALE = "ok", "dry_run", "disabled", "stale"


def derive_state(source_state: str, limit_state: str) -> str:
    """两个段状态 -> 顶层 state(单点纯函数, D8)

    优先级逐格与今日语义对齐(今日只有一个 state, 三处前端消费点按它分流):

    | 今日的发布者与形态                          | 新契约                       | 派生值     |
    |--------------------------------------------|------------------------------|------------|
    | 来源总开关关(曲线任务发 off)                | source=off                   | off        |
    | dat 缺失/无有效行(曲线任务发 stale)         | source=stale                 | stale      |
    | 曲线未配置 / enabled=false                  | limit=disabled               | disabled   |
    | dry_run                                     | limit=dry_run                | dry_run    |
    | 正常轮                                      | 两者皆 ok                    | ok         |

    顺序即优先级: 来源关 > 数据不可用(来源段或限速段) > 曲线未启用 > 试运行 > 正常。

    **为什么 limit=stale 也算 stale**(计划表里只列了来源段): 今日「读档失败 -> stale」的判定方
    是曲线任务, 解耦后两个模块读同一份 dat、各自都能先发现不可用 —— 谁先命中都得报 stale,
    否则会出现「曲线已判定读档失败、顶层 state 仍是 ok」的窗口(限速浮层显示"正常"却没有目标值)。
    这一格是与今日语义对齐, 不是新增状态。
    """
    if source_state == SOURCE_OFF:
        return SOURCE_OFF
    if source_state == SOURCE_STALE or limit_state == LIMIT_STALE:
        return SOURCE_STALE
    if limit_state == LIMIT_DISABLED:
        return LIMIT_DISABLED
    if limit_state == LIMIT_DRY_RUN:
        return LIMIT_DRY_RUN
    return "ok"


def _source_state_of(view: dict) -> str:
    """旧快照的来源态; 段缺失按 ok(「该段没有异议」) —— 不臆造关闭/不可用(保守默认的另一面:
    段缺失是"还没发布过", 不是"来源关了")"""
    return str(((view.get("source") or {}).get("state")) or SOURCE_OK)


def _limit_state_of(view: dict) -> str:
    """旧快照的限速态; 段缺失按 ok(同 _source_state_of 口径)"""
    return str(((view.get("limit") or {}).get("state")) or LIMIT_OK)


def _as_day_rows(rows: Sequence[Any]) -> List[curves.DayRow]:
    """兼容 legacy 三元组与 gtm-c++ DayRow 两种行形态"""
    out = []
    for r in rows:
        if isinstance(r, curves.DayRow):
            out.append(r)
        else:
            out.append(curves.DayRow(date=r[0], total_up=r[1], total_down=r[2]))
    return out


def _caliber_bundle(rows: Sequence[curves.DayRow], today: date, caliber: str) -> dict:
    """三量 + 口径 + 可用性 + 缺口计数快照段(plan 26-12-20-2238 §03 D11/D27)"""
    by_day = {r.date: r for r in rows}
    today_row = by_day.get(today)
    day_agg = curves.aggregate_series(rows, "day", caliber, today, caliber=caliber)
    month_agg = curves.aggregate_series(rows, "month", caliber, today, caliber=caliber)
    wan_available = any(r.wan_up is not None and r.wan_down is not None for r in rows)
    series = []
    for r in rows:
        agg = curves.aggregate_series([r], "day", caliber, r.date, caliber=caliber)
        series.append(
            {
                "date": r.date.isoformat(),
                "up": agg.up,
                "down": agg.down,
                "total_up": r.total_up,
                "total_down": r.total_down,
                "wan_up": r.wan_up,
                "wan_down": r.wan_down,
                "lan_up": r.lan_up,
                "lan_down": r.lan_down,
                "gap_count": r.gap_count,
                "gap_seconds": r.gap_seconds,
                "imported": r.imported,
                "wan_unavailable": r.wan_unavailable,
            }
        )
    return {
        "caliber": caliber,
        "wan_available": wan_available,
        "fallback": bool(day_agg.fallback or month_agg.fallback),
        "gap_count": int(today_row.gap_count) if today_row else 0,
        "gap_seconds": float(today_row.gap_seconds) if today_row else 0.0,
        "today":
            {
                "total_up": today_row.total_up if today_row else None,
                "total_down": today_row.total_down if today_row else None,
                "wan_up": today_row.wan_up if today_row else None,
                "wan_down": today_row.wan_down if today_row else None,
                "lan_up": today_row.lan_up if today_row else None,
                "lan_down": today_row.lan_down if today_row else None,
                "caliber": day_agg.family,
                "fallback": bool(day_agg.fallback),
                "available": bool(day_agg.available),
            },
        "series": series,
    }


def _history_rows(rows: Sequence[Any], caliber: str = "wan", today: date | None = None) -> List[dict]:
    """dat/tsv 行 -> 历史流量快照行(按日升序): Web 端经 /api/traffic/history 读取

    历史行**不进轮询响应**(A5: /api/status·/api/state 用 public_traffic_view 摘掉), 几百行
    每轮回传是纯浪费; 弹层打开/快照 ts 变化时走专用端点。
    """
    out = []
    for r in _as_day_rows(rows):
        agg = curves.aggregate_series([r], "day", caliber, r.date, caliber=caliber)
        out.append({
            "date": r.date.isoformat(),
            "up": int(agg.up or 0),
            "down": int(agg.down or 0),
        })
    return out


def _project_caliber(rows: Sequence[curves.DayRow], caliber: str) -> List[curves.DayRow]:
    """口径=total 时把总量投到 wan 列, 兼容既有 _period_rows(rows, today) 两参契约"""
    if caliber != "total":
        return list(rows)
    from dataclasses import replace
    return [replace(r, wan_up=r.total_up, wan_down=r.total_down) for r in rows]


def _period_rows(rows: Sequence[Any], today: date, caliber: str = "wan") -> List[dict]:
    """来源侧固定发布 day + month 两行(按口径, 单位: 字节)"""
    rich = _as_day_rows(rows)
    out: List[dict] = []
    for period, label in PERIODS:
        agg = curves.aggregate_series(rich, period, caliber, today, caliber=caliber)
        out.append({"period": period, "label": label, "up": int(agg.up or 0), "down": int(agg.down or 0)})
    return out


def _limit_segment(
    target: Optional[dict] = None,
    actual: Optional[dict] = None,
    reasons: Iterable[dict] = (),
    state: str = LIMIT_OK
) -> dict:
    """limit 段形状单点(方向键恒存在, 缺失方向为 None = 该方向不管理)"""
    return {
        "target": dict(target or {
            "up": None,
            "down": None
        }),
        "actual": dict(actual or {
            "up": None,
            "down": None
        }),
        "reasons": list(reasons),
        "state": state,
    }


class TrafficSnapshotModule(BaseModule):
    """traffic_snapshot 模块: 来源段所有者 + 段级发布 API"""

    name = MODULE_NAME

    def __init__(self, ctx: AppContext, clock: Optional[Clock] = None) -> None:
        self._ctx = ctx
        # 取时注入(D8): 视图 ts 时间戳用挂钟; 缺省单点经模块属性现取(测试可换假钟)
        self._clock = SYSTEM_CLOCK if clock is None else clock
        #: 每日事件补丁高水位(26-10-21): day -> (已发布最大 up, 已发布最大 down)。
        #: 事件路径零读盘, 但崩溃恢复时工具内存可能低于 dat 已有值(state.json 比 dat 旧),
        #: 首个 catch-up 事件载荷会偏低 —— 钳制让 pill 不回退, 按日清零只留今天的键。
        #: 读盘 ok 分支把 dat 当日值回种进这里(issue R1#64: 只由事件写入时, 重启后
        #: `_hw` 空/偏低, 挡不住「读盘先立高位 -> 偏低 catch-up 事件刷回」)。
        self._hw: dict = {}
        #: 空路径 WARNING 一次性标志(26-11-19-0052): 来源未配置是**缺省常态**而非异常, 首条
        #: WARNING 留排障轨迹, 之后降 DEBUG 防每 refresh_interval 刷屏; 内存态, 重启后重响
        #: 一条(重启后的第一条恰好是排障最有用的时刻)
        self._source_missing_warned = False

    def sections(self) -> tuple[str, ...]:
        """**只**消费来源段 —— 不声明 `global_speed_limit_curve` 正是解耦的判据(A1 守阵):
        曲线关掉/没配, 本模块照跑; 若哪天有人给它加上曲线段, 说明职责又被混回去了。
        """
        return ("traffic_source", )

    # ---------- 生命周期 ----------

    def start(self, ctx: AppContext, dry_run: bool) -> None:
        """任务自注册: dry_run 不影响注册(dry_run 只影响曲线写不写 qB, 本模块不碰 qB)。
        **无配置门槛** —— 这正是"没配曲线也能看历史图"的落点: 任务照跑, 历史照发。
        """
        self._register_global_task(ctx)

    def subscribe(self, phases: PhaseRegistry) -> None:
        phases.on("queue_rebuilt", self._on_queue_rebuilt)

    def _on_queue_rebuilt(self, event: PhaseEvent) -> None:
        """L2 热重载整体重建队列后重新入队(新 interval; 已在队列则幂等跳过)"""
        self._register_global_task(self._ctx)

    def apply(self, old: "Config", new: "Config") -> ApplyResult:
        """热重载: 来源段一变就同步节奏(已在队列的任务**就地**改 interval, 不重复入队)

        为什么就地改而不是重新注册: 队列是按 next_run 排序的堆, 新增/删除任务要维护堆序;
        而 interval 只被 `_requeue` 在**下一轮收尾**读 —— 就地改只影响下一次排期, 零结构变更。
        当前这一轮的到期时刻保持原值(最多等一个旧间隔), 之后按新间隔走。
        """
        if getattr(old, "traffic_source", None) == getattr(new, "traffic_source", None):
            return ApplyResult(self.name)  # 段相等短路(热重载统一挂载口语义)
        task = self._registered_task()
        if task is not None:
            task.interval = max(1.0, float(self._interval_of(new)))
            logger.info(f"流量快照 | 刷新间隔热更新为 {task.interval:.0f}s")
        return ApplyResult(self.name, "reloaded")

    def _register_global_task(self, ctx: AppContext) -> None:
        """任务自注册(骨架走 BaseModule.register_global_tasks 单点); 已入队则幂等跳过"""
        self.register_global_tasks(ctx, [(TASK_NAME, self.handle_traffic_snapshot, self._interval_of(ctx.config))])

    def _registered_task(self) -> Optional[Task]:
        queue = self._ctx.task_queue
        return queue.named(TASK_NAME) if queue is not None else None

    @staticmethod
    def _interval_of(config: Any) -> float:
        """来源侧刷新节奏(A3): 缺键(桩配置/老调用方)回退 600s, 与 models 默认同值"""
        ts = getattr(config, "traffic_source", None)
        return float(getattr(ts, "refresh_interval", None) or 600.0)

    # ---------- 全局任务执行体 ----------

    def handle_traffic_snapshot(self, task: Task, dry_run: bool) -> bool:
        """全局任务执行体: 读来源 -> 发布来源段; 恒 REQUEUE(周期任务, 数据不可用也不停表)"""
        self.refresh()
        return REQUEUE

    def refresh(self) -> bool:
        """读一次来源并发布来源段 -> 是否发布了**新数据**(命令回执与日志据此区分"已刷新/跳过")

        这是「来源刷新」的**唯一执行路径**(A5/D11): 定时任务与 `refresh_traffic` 命令(工具事件
        通知 / 配置切源)都走这里, 不各写一份读盘逻辑。

        三种结局:
        - 来源总开关关 -> 发布 off 快照(不读盘), 返回 False(没有新数据);
        - 数据源不可用(路径取不到/缺文件/无有效行) -> 发布 source=stale(清 periods/history), 返回 False;
        - 正常 -> 发布 source=ok + history/periods, 返回 True。
        """
        if not traffic_paths.source_enabled(self._ctx.config):
            logger.info("流量快照 | 来源总开关关闭(traffic_source.enabled=false), 发布 off 快照")
            self.publish_off("流量来源已关闭(traffic_source.enabled=false): 已停止取数")
            return False
        # 告警段先取(失败即返回, 不覆盖旧段), 随后照常读 dat —— 取数异常不得中断流量发布
        self._refresh_anomaly()
        dat_path = traffic_paths.dat_path(self._ctx.config)
        if not dat_path:
            # 空路径 = 来源取不到(paths.dat_path 空串契约的调用侧半边, issue 26-11-19-0052):
            # 不读盘 —— 空串塞 open() 会误报「No such file or directory: ''」, 把「未配置/工具
            # 缺席」说成「文件读不到」。发布 stale + source_missing, 人读文案复用
            # unavailable_reason 单点(覆盖「未配置/GTM 指针缺席」两形态; 关源已在入口提前
            # return)。WARNING 只响一次: 缺省常态每 refresh_interval 一条是排障噪音。
            reason = traffic_paths.unavailable_reason(self._ctx.config)
            if self._source_missing_warned:
                logger.debug(f"流量快照 | {reason}")
            else:
                self._source_missing_warned = True
                logger.warning(f"流量快照 | {reason}")
            self.publish_source([], SOURCE_STALE, [{"dir": "", "code": CODE_SOURCE_MISSING, "text": reason}])
            return False
        caliber = traffic_paths.caliber(self._ctx.config)
        rows, bad, fail = read_source_rows(dat_path)
        if fail is not None:
            logger.warning(f"流量快照 | {fail['log']}")
            self.publish_source(
                [], SOURCE_STALE, [{
                    "dir": "",
                    "code": fail["code"],
                    "text": fail["text"]
                }], caliber=caliber
            )
            return False
        if bad:
            logger.warning(f"流量快照 | 流量数据 {bad} 行无法解析已跳过({dat_path})")
        self.publish_source(rows, SOURCE_OK, caliber=caliber)
        today = date.today().isoformat()
        rich_rows = _as_day_rows(rows)
        day = next((r for r in rich_rows if r.date.isoformat() == today), None)
        # DEBUG: 定时任务与通知链路共用 refresh(), 大流量日通知刷新可达数百次 —— INFO 会刷屏
        # (26-10-18 用户要求降级); 读盘失败/坏行两条 WARNING 不降, 异常仍要响亮。
        logger.debug(f"流量快照 | 发布历史流量: {len(rows)} 行" + (f", 今日 上传 {day.total_up}B/下载 {day.total_down}B" if day else ""))
        return True

    def _refresh_anomaly(self) -> None:
        """取一次 GTM 最近异常并发布告警段(计划 26-11-03-1102 S7b)

        只有**取数成功**才发布: `spike=None` 也发布(可达但无异常/旧工具无字段 -> 清空段);
        不可达/取数抛异常一律**不发布**, 保留上次值 —— 边界 try/except 隔离告警取数,
        失败只记 DEBUG, 绝不断流量的 periods/history 发布(T29/T33)。
        """
        try:
            reachable, spike = agent.fetch_last_spike()
        except Exception as e:  # 告警段失败隔离: 任何取数异常都不得中断流量刷新
            logger.debug(f"流量快照 | 读取 GTM 异常失败, 保留上次告警段: {e}")
            return
        if not reachable:
            logger.debug("流量快照 | 全局流量监视器不可达, 保留上次异常段")
            return
        self.publish_anomaly(spike)

    def publish_event(
        self,
        day: str,
        up: Optional[int],
        down: Optional[int],
        *,
        wan_up: Optional[int] = None,
        wan_down: Optional[int] = None,
        lan_up: Optional[int] = None,
        lan_down: Optional[int] = None,
        wan_available: Optional[bool] = None,
        gap_count: int = 0,
    ) -> bool:
        """事件载荷补丁(26-10-21): **零读盘**, 只把当日累计写进 periods 的 day 行

        gtm 阈值事件六键自带当日权威累计(up_bytes/down_bytes; 工具推送前已强制落盘, dat 与
        事件值一致) —— 顶栏「今日流量」pill 的数据源就是 periods 的 day 行, 补丁不需要读
        dat: 文件读盘全部收拢在 refresh_interval 闸门(用户拍板「读盘本身就是副作用, 要尽量
        减少读盘」), 事件路径一次读盘都没有、零额外网络调用(事件本身那次 HTTP 之外)。

        高水位钳制: 取 max(载荷, `_hw[day]`, 当前 periods day 行) 后发布并记回 `_hw` ——
        崩溃恢复时工具内存可能低于 dat 已有值, 首个 catch-up 事件载荷会偏低, 钳制抹掉这个
        闪跳; 当前 day 行也在钳制源内(issue R1#64): `_hw` 只由事件写入且不落盘, 文件读盘
        先发布更高 day 行、随后偏低的 catch-up 事件到达(重启后 `_hw` 为空或更低)时, 只钳
        `_hw` 会把 day 行刷回更小值。但行值只在**今天已有过发布**时才可信(`_hw[今天]` 键在
        才纳入钳制源): 视图 day 行无日期归属, 跨午夜未刷新时它仍是昨日总值。按日清零(只保留
        今天的键)。文件读盘路径(`publish_source` 的 ok 分支)同样不低于该水位并回种当日值,
        两条发布路径都不让 day 行回退。

        返回是否**发布了新值**(命令回执与日志据此区分"已补丁/未变化")。非当日 / 关源 ->
        False(端点通常已拦; 执行期竞态兜底, 那天的累计由兜底读盘覆盖)。
        """
        today = date.today().isoformat()
        if day != today or not traffic_paths.source_enabled(self._ctx.config):
            return False
        view = dict(self._ctx.web.traffic_view or {})
        periods = [dict(row) for row in (view.get("periods") or [])]
        caliber_view = dict(view.get("caliber") or {})
        row = next((r for r in periods if r.get("period") == "day"), None)
        # 生效口径必须在取 `_hw`、写 periods day 行之前定好(评审 E F2/F19): gtm-c++ 事件的
        # up/down 是总量, 只有配置口径=wan 且事件带 wan_up/wan_down 非 None 时 pill 与高水位
        # 才用公网值; 否则用总量, 配置 wan 但公网不可用(缺 wan 值)时保留 fallback=True。
        # 既有 gtm 六键事件(无 wan 字段)走总量分支, 行为完全不变。
        caliber = traffic_paths.caliber(self._ctx.config)
        # 高水位按 (day, caliber) 分桶: 当天先 total 后切 wan 时总量水位不得钳住公网事件值
        # (评审 E r2 F19); `self._hw = {key: ...}` 保持按日/口径清零。
        hw_key = (today, caliber)
        hw_up, hw_down = self._hw.get(hw_key, (0, 0))
        if row is not None and hw_key in self._hw:
            # 行值只在「今天已有过发布」时可信: 视图 day 行无日期归属, 进程跨午夜且新一天
            # 首次 refresh 未发生时它仍是昨日总值 —— 此时偏低 catch-up 事件(恰常在午夜后
            # 到达, 载荷 = 当日小累计)若被它钳制, 会按昨日总值发布且 `_hw[今天]` 被写成正
            # 日总值, 读盘回种 max(dat, _hw) 再固化污染(今日 pill 全天虚高)。两条发布路径
            # 各自写 `_hw[今天, 口径]` 键, 键在即今天/该口径有过发布。
            hw_up = max(hw_up, int(row.get("up") or 0))
            hw_down = max(hw_down, int(row.get("down") or 0))
        use_wan = caliber == "wan" and wan_up is not None and wan_down is not None
        eff_up, eff_down = (int(wan_up), int(wan_down)) if use_wan else (int(up), int(down))
        new_up, new_down = max(eff_up, hw_up), max(eff_down, hw_down)
        self._hw = {hw_key: (new_up, new_down)}
        if row is None:
            # 冷启动后首个事件先于任何文件读盘: 建 day 行(month 行等首次读盘补上,
            # 前端按 period 取行, 缺 month 不渲染本月对照, 不影响 pill)
            periods.insert(0, {"period": "day", "label": "今日", "up": new_up, "down": new_down})
            changed = True
        else:
            changed = (row.get("up"), row.get("down")) != (new_up, new_down)
            row["up"], row["down"] = new_up, new_down
        has_cpp_fields = any(
            v is not None for v in (wan_up, wan_down, lan_up, lan_down, wan_available)
        ) or gap_count > 0
        if caliber_view and has_cpp_fields:
            old_caliber = dict(caliber_view)
            caliber_view["gap_count"] = int(gap_count)
            if wan_available is not None:
                caliber_view["wan_available"] = bool(wan_available)
            today_bundle = dict(caliber_view.get("today") or {})
            old_today = dict(today_bundle)
            today_bundle["caliber"] = caliber
            # 三量段与事件载荷同步: 总量取 up/down, 公网/内网取对应列(有才补丁)
            if up is not None:
                today_bundle["total_up"] = up
            if down is not None:
                today_bundle["total_down"] = down
            if wan_up is not None:
                today_bundle["wan_up"] = wan_up
            if wan_down is not None:
                today_bundle["wan_down"] = wan_down
            if lan_up is not None:
                today_bundle["lan_up"] = lan_up
            if lan_down is not None:
                today_bundle["lan_down"] = lan_down
            if use_wan:
                caliber_view["fallback"] = False
                today_bundle["fallback"] = False
            today_bundle["available"] = True
            caliber_view["today"] = today_bundle
            if caliber_view != old_caliber or today_bundle != old_today:
                changed = True
        if not changed:
            return False
        self._publish(periods=periods, caliber=caliber_view or None)
        logger.debug(f"流量快照 | 事件补丁今日流量({today}): 上传 {new_up}B/下载 {new_down}B(零读盘)")
        return True

    # ---------- 段级发布 API(D10: 全模块唯一改动 traffic_view 的入口) ----------

    def publish_source(
        self,
        rows: Sequence[Any],
        state: str = SOURCE_OK,
        reasons: Iterable[dict] = (),
        caliber: str = "wan",
    ) -> None:
        """写来源段: ts / date / source / periods / history —— **保留旧 limit 段**

        rows 是 dat 的按日行(不是快照行): periods 与 history 由同一份行派生, 两者不会漂移。
        state 只允许 ok / stale(off 走 publish_off): 来源关闭时 periods/history 必须一起清空。

        26-10-21 起 ok 分支的 day 行带**高水位钳制**: 不低于 `_hw[今天]`(事件补丁记的最大值)
        —— 崩溃恢复后工具内存可能低于 dat 已有值, 文件读盘不许把 pill 刷回更小的数; 两条发布
        路径(本方法 / publish_event)都不让 day 行回退。同时把钳制结果**回种进 `_hw`**(issue
        R1#64): dat 的当日值是文件真相, `_hw` 不落盘, 回种让事件路径的钳制源在重启后(_hw 空
        或偏低)不缺位。stale/off 分支不钳: 清空/归零是它们的语义。
        """
        today = date.today()
        rich = _as_day_rows(rows)
        periods = _period_rows(_project_caliber(rich, caliber), today)
        caliber_bundle = _caliber_bundle(rich, today, caliber) if state == SOURCE_OK else None
        if state == SOURCE_OK:
            row = next((r for r in periods if r["period"] == "day"), None)
            if row is not None:
                hw_key = (today.isoformat(), caliber)
                hw = self._hw.get(hw_key, (0, 0))
                clamped = (max(row["up"], hw[0]), max(row["down"], hw[1]))
                row["up"], row["down"] = clamped
                self._hw = {hw_key: clamped}  # 回种 + 按日/口径清零(与 publish_event 同款)
        self._publish(
            source={
                "state": state,
                "reasons": list(reasons)
            },
            periods=periods,
            history=_history_rows(rich, caliber, today),
            caliber=caliber_bundle,
        )

    def publish_anomaly(self, spike: Optional[dict]) -> None:
        """写告警段(只改 `ANOMALY_KEY`, 段级合并) —— **不动** source/periods/history/limit

        spike 为 GTM `/status.last_spike` 的对象或 None(可达但无异常/旧工具无字段)。
        告警段不参与 derive_state: 顶层 state、pill、限速浮层与历史弹层语义零改动。
        """
        self._publish(**{ANOMALY_KEY: spike})

    def publish_limit(
        self,
        target: Optional[dict] = None,
        actual: Optional[dict] = None,
        reasons: Iterable[dict] = (),
        state: str = LIMIT_OK,
    ) -> None:
        """写 limit 段(曲线模块的唯一入口) —— **不动** source / periods / history

        单位契约不变: target/actual 为 KiB/s(0 = 不限速, None = 该方向不管理)。
        """
        self._publish(limit=_limit_segment(target, actual, reasons, state))

    def publish_off(self, reason: str = "") -> None:
        """来源关闭: source 翻 off、清 periods/history、limit 复位 disabled、清告警段

        limit 的 target/actual 一并归 None: 来源关了就没有"命中目标"可言, 与今日 off 快照
        逐字段一致(限速浮层此时不列任何受管方向)。告警段同时清空(发布 None): 关源后
        **不发 GTM 请求**, 前端据 None/缺失不渲染常驻横幅(T34)。
        """
        self._publish(
            source={
                "state": SOURCE_OFF,
                "reasons": [{
                    "dir": "",
                    "code": "source_off",
                    "text": reason or "流量来源已关闭",
                }],
            },
            periods=[],
            history=[],
            caliber=None,
            limit=_limit_segment(state=LIMIT_DISABLED),
            **{ANOMALY_KEY: None},
        )

    # ---------- 内部 ----------

    def _publish(self, **segments: Any) -> None:
        """段级写的唯一执行点: 读旧快照 -> 合并自有键 -> 派生 state -> 一次 set_traffic_view

        - 引用整体替换(Web 线程只读单引用, 无锁即自洽; 与 runtime.set_traffic_view 同一契约);
        - 顶层 state **不接受外部入参**, 一律 derive_state(段状态) —— 派生的单点在这里, 调用方
          想改状态只能改段(D8 防"第二真相源");
        - ts/date 两条发布路径都刷新(与今日"每轮整份替换"的 ts 语义等价): 前端监听 ts 变化
          重拉历史弹层, 行为不变。
        """
        view = dict(self._ctx.web.traffic_view or {})
        view.update(segments)
        view["ts"] = self._clock.now()
        view["date"] = date.today().isoformat()
        view["state"] = derive_state(_source_state_of(view), _limit_state_of(view))
        self._ctx.web.set_traffic_view(view)


__all__ = [
    "MODULE_NAME",
    "TASK_NAME",
    "PERIODS",
    "ANOMALY_KEY",
    "TrafficSnapshotModule",
    "derive_state",
    "LIMIT_DISABLED",
    "LIMIT_DRY_RUN",
    "LIMIT_OK",
    "LIMIT_STALE",
    "SOURCE_OFF",
    "SOURCE_OK",
    "SOURCE_STALE",
]
