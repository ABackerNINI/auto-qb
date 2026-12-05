"""TorrentStore: 主索引 + 增量同步态 + 分组索引 + 全局标签/分类缓存 + 确定性字段写后同步"""
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any, Dict, FrozenSet, List, Optional, Set, Tuple, Union

import logging

from qbittorrentapi import NotFound404Error, TorrentDictionary

from ..infra.clock import SYSTEM_CLOCK, Clock
from ..infra.utils import decode_group_key, group_key_fingerprint, is_group_short_key
from .record import TorrentRecord
from .view import _VIEW_FIELD_SET

if TYPE_CHECKING:  # 仅用于类型标注, 避免与 qbapi 形成运行期循环导入
    from ..core.qbapi import QbApi

logger = logging.getLogger(__name__)

# qB 不支持 sync/maindata(旧版本 / 测试替身缺方法)时的降级信号; 其它异常(网络等)照常上抛
_SYNC_UNAVAILABLE = (AttributeError, NotFound404Error)

# 自有写登记(own_writes)的 TTL 兜底(秒): 登记超过该时长仍未被同步逐出则丢弃。
# 取值须 > qB 服务端状态节流上限(BitTorrent/Session/RefreshInterval 默认 1.5s)的数倍,
# 给「命令下发 -> qB 缓存前进 -> 本侧同步应用 -> 逐出」这条正常链路留足余量;
# 同时它给 deferral 的**有界性**提供不依赖 qB 的独立下限(见 own_write_pending)。
_OWN_WRITE_TTL = 10.0

# 速率键新鲜度告警阈值(plan 26-10-15-0829 P3; 26-10-16 判据修订为 per-key 语义,
# 模块常量非配置键): server_state 的速率键(dl_info_speed/up_info_speed, 流量采样
# z 判据与 Web 统计窗的读数源)连续 N 轮**无读数**时记 WARNING。判据依据 qB
# sync/maindata 增量轮的逐键 diff 语义(src/webui/api/synccontroller.cpp: 标量键
# 仅值变化时才出现在响应里): 已收到过的键在增量轮缺席 = 值未变 = 合并保留的旧值
# 就是当前值(语义正确, 不计); 只有「全量轮快照缺键」与「该键从未收到过」两类才是
# 真正的无读数(合并保留的旧值/空值无锚可查)。本告警只做观测, 不改变任何合并行为。
# 节流: 同一段无读数期恢复前只告警一次(对齐 traffic_sample_mod._agg_warned 封口
# 失败节流先例); 恢复上报(全量轮键集完整/任一速率键随增量上报)即复位, 再次无读数
# 重新计数。
_RATE_FRESH_WARN_ROUNDS = 3
# 上述判据服务的两个速率键(per-key 判据的枚举单点)
_RATE_KEYS = ("dl_info_speed", "up_info_speed")

# 「期望落地」有界追平(issue 26-10-30-0626 候选 A) —— 三个参数的取值依据:
#   · 间隔 80ms: qB 的 add 是四跳异步管线(ioThread 文件搜索 -> 主线程续体 -> libtorrent
#     网络线程 -> 排队告警, src/base/bittorrent/sessionimpl.cpp:3113-3171), 实测 6~40ms
#     才进 session; 80ms 已越过尾部, 再密只是白问 qB。
#   · 3 次: 首次补刷新 + 3 次追平 = 一条 add 命令最多多 3 次 sync/maindata, 总时长
#     ~240ms, 远小于常规节拍 1.5s。
#   · TTL 3s: 兜底。追平只在同步线可达时才有意义 —— 断连/暂停期间不得让主循环的
#     next_sync_at 停在过去时刻(那会退化成无 sleep 空转, 判据见 qbmanager 主循环
#     26-10-02-0728/0442 两处注释)。
_EXPECT_RETRY_INTERVAL = 0.08
_EXPECT_MAX_RETRIES = 3
_EXPECT_TTL = 3.0
# 追平到期时刻被问到时的最小回值(秒): 保证调用方拿到的永远是**未来**时刻,
# 即便本轮同步没跑成(断连), 也只按这个粒度空转, 不会算出 0 超时。
_EXPECT_MIN_ASK = 0.01


class TransitionalSkipCounts(dict):
    """过渡态容忍计数字典: 运行期以组 key(元组)透明读写, 内部存储 = 持久化键面(组短号)

    持久化(issue 26-11-07-0527 条目4, 黄金法则 3): 计数随 state.json 顶层键
    transitional_missing_skips 落盘, 重启延续 —— 否则重启落在 qB 改名窗口附近后计数清零,
    真实缺失组要多容忍最多 TRANSITIONAL_SKIP_LIMIT 次触发才被暂停+打 MISSING。绑定点在
    StateService.bind_transitional_missing_skips: state 载荷与 store 字段是**同一个**本类
    对象(原地改即落盘内容, 与 field_snapshots 同款)。

    键面: JSON dict 键必须是字符串而组 key 是 (save_path, 文件元组) 元组, 故内部存储统一
    用 group_key_fingerprint 短号 —— 与组行 key / 五个组级入口同一键空间(边界由元组现算),
    不可解码。get/[]/pop/in/setdefault 透明接收元组组key并即时翻译, 调用方(grouping_mod)
    无感知; 已是短号的字符串键原样保留, 旧编码串键解码后译为短号(加载迁移同口径)。
    keys()/items() 直通内部存储 —— 那是落盘内容的真值; json 落盘直接序列化内部存储,
    无需转换钩子。
    """
    @staticmethod
    def _k(key: Any) -> str:
        if is_group_short_key(key):
            return key
        if isinstance(key, str):
            try:
                return group_key_fingerprint(decode_group_key(key))
            except (ValueError, TypeError, LookupError):
                return group_key_fingerprint((key, ()))
        return group_key_fingerprint(key)

    def __setitem__(self, key: Any, value: int) -> None:
        super().__setitem__(self._k(key), value)

    def __getitem__(self, key: Any) -> int:
        return super().__getitem__(self._k(key))

    def __contains__(self, key: object) -> bool:
        return super().__contains__(self._k(key))

    def get(self, key: Any, default: Any = None) -> Any:
        return super().get(self._k(key), default)

    def pop(self, key: Any, *args: Any) -> Any:
        return super().pop(self._k(key), *args)

    def setdefault(self, key: Any, default: Any = None) -> Any:
        return super().setdefault(self._k(key), default)


class TorrentStore:
    """种子信息数据层: 主索引 + 增量同步 + 惰性缓存 + 分组索引 + 全局标签/分类缓存

    增量同步态(qB /api/v2/sync/maindata rid 语义, 见 apply_sync):
      - rid: 上次响应 ID(0 = 下轮需全量); need_validate: 本轮是否全量(校验闸门);
      - using_fallback: 已降级全量(旧版 qB, 告警去重); validate_sample: 全量轮校验样本;
      - 速率键新鲜度(P3): _rate_absent_streak/_rate_stale_warned —— 速率键连续无读数轮数
        与节流告警记忆(纯内存, per-key 语义, 见 _track_rate_key_freshness)。
    期望落地(issue 26-10-30-0626, 纯内存): _expect_pending/_expect_due_at/_expect_retries ——
      命令线 add 受理后登记的回执 hash, 主循环据此把同步节拍提前做有界追平(见 expect_hashes)。
    分组相关结构(供 GroupingModule 直接读写, 保持增量语义):
      - groups:        key=(save_path, 排序文件路径元组) -> [hash...]
      - group_sizes:   key -> {hash: {规范化相对路径: 大小}}
      - member_to_key: hash -> 组 key(O(1) 定位)
      - group_key_migrations: 组键迁移待办(旧/新键双向登记, WebUI 增量排空消费, P7)
      - state_snapshot: hash -> 上一轮 state_enum(上传转暂停检测)
      - download_conflict_warned: (组key, 冲突类型) 去重集合
      - transitional_missing_skips: 组key -> 连续「.!qB 过渡态」命中次数(持久化, 见 __init__)
    本轮变化集(供主循环把 O(N) 扫描降为 O(变化数)):
      - delta_fields:  {hash: 变化字段名集合} 本轮发生变化的种子
      - state_changed: [(hash, fetch 时 state_enum)] state 字段变化的种子
      - dirty_groups:  需重算下载冲突的组 key(字段变化/成员增删/归组变化时登记)
      - last_added/last_removed: 本轮新增/删除种子清单快照(「最近一轮」语义, 供
        WebUI flush_views 脏行推导; 只读不排空, 每轮 _apply 覆盖)
      - pending_added_diff: 新增 hash 差集累积游标(不含启动基线快照, 计划 26-11-20-0434
        S2a 建基; 26-11-22-1714 F2 改「自上次消费以来累积 + 消费即排空」—— 语义与消费
        口径见字段注释与 take_added_diff)
    参考种子集合(仅内存): verified_references
    全局缓存: all_tags() / all_categories()(写操作后 invalidate)
    """
    def __init__(self, client: Any = None, clock: Optional[Clock] = None) -> None:
        self.client: Any = client
        # 取时注入(D8): 缺省系统时钟单点(经构造期现取: 测试可换假钟, S3 收敛为显式注入)。
        # 挂钟侧(expect 调度时刻 / state_since)与主循环 now 同侧相减; 单调侧(own_writes TTL)纯内存时长。
        self._clock = SYSTEM_CLOCK if clock is None else clock
        # HR 判定桥(QbManager 注入 `HrRuntime` 门面): 新记录构建/变更时挂到 record 上,
        # 供 HR 四个消费点现算三态(计划 §9)。门面对象**稳定**(热重载不换), 故已挂过的
        # 记录不必重挂 —— 未变化的记录也不会被本类碰到。None ⇒ 全部走本地字段逻辑。
        self.hr_link: Any = None
        # 主索引: hash -> TorrentRecord(每轮原子替换引用, 记录对象跨 tick 保留)
        self.by_hash: Dict[str, TorrentRecord] = {}
        # 本程序自身发起删除、待下轮上报的 hash(remove_torrent 登记 / restore_torrent 撤销)
        self._pending_removed: Set[str] = set()
        # 跳检窗口抑制登记(ops 相位机建 job 时加入 / 终态结算时移除): 窗口内 qB 上报的
        # torrents_removed 不算删除 —— 记录不摘、不进 last_removed、不触发分组删除链路
        # (计划 26-10-21-1857 §6; 跳检随后会以 skip_checking 重加同一 hash)
        self.skipping_hashes: Set[str] = set()
        # 期望落地登记(issue 26-10-30-0626 候选 A, 纯内存): 命令线 add 受理后把回执里的
        # added_torrent_ids 登记进来, 主循环按 expect_due_at() 提前一次同步, 直到全部进
        # 快照或用尽次数。语义 = 「这批 hash 应该很快就出现在快照里, 但现在还没有」。
        self._expect_pending: Set[str] = set()
        self._expect_due_at: float = 0.0
        self._expect_deadline: float = 0.0
        self._expect_retries: int = 0
        # 增量同步态
        self.rid: int = 0
        self.need_validate: bool = True
        self.using_fallback: bool = False
        self.validate_sample: Optional[Any] = None
        # 同步纪元计数(计划 26-11-20-0434 T2/S2): 每次 reset_sync +1 的单调计数器, 消费方
        # (relocate_foreign 侦测面)跨拍比对即得「qB 重连/热重载换客户端发生过」信号 ——
        # 重连首轮全量兜底扫描的触发源。rid 不堪此任: apply_sync 的同步异常路径也把 rid
        # 归零(「下轮强制全量」语义), 非「重连」专属; 本计数器单点在 reset_sync(生产唯一
        # 调用方 = client setter, 即重连/换客户端), __init__ 不计(启动基线由「闸门激活
        # 首轮」时机负责)。
        self.sync_epoch: int = 0
        # 速率键新鲜度追踪(P3, 纯内存): 连续未上报轮数 + 本段缺席期是否已告警(节流);
        # 见 _track_rate_key_freshness, reset_sync 随同步态一并复位
        self._rate_absent_streak: int = 0
        self._rate_stale_warned: bool = False
        # qB 全局状态(sync/maindata 响应的 server_state: 会话/累计流量/DHT 节点等)
        # 每轮合并为新 dict 后原子替换引用(增量轮部分键不丢旧值), 供 Web /api/stats 透出;
        # 降级全量路径置 None(前端空态)
        self.server_state: Optional[dict] = None
        # 本轮变化集
        self.delta_fields: Dict[str, FrozenSet[str]] = {}
        self.state_changed: List[Tuple[str, Any]] = []
        # 当前 state 的起始时刻 {hash: time.time()}: 仅在「上报的 state 变了」或「首见」时更新,
        # 供闸门文案给出「已进行多久」(G7 点名 blocker 时带时长; 纯展示, 不参与任何判定)
        self.state_since: Dict[str, float] = {}
        # 字段变化检测(计划 26-09-27-1438):
        # watch_fields:   监听字段并集(规则 watch_fields ∪ maintenance on_change 的 tags), 空 = 检测关闭
        # field_snapshots: 跨轮基线 {hash: {字段: 值}}, 持久化于 state.field_snapshots ——
        #                  update_field_snapshots **原地更新**(与 state 是同一对象, 原地改即落盘内容);
        #                  绑定点在 RuleEngineMixin._bind_field_snapshots
        # field_changed:  本轮净变化 [(hash, 变化字段集)](qB 增量 ∩ 监听字段后与基线对比确认;
        #                  首见/无基线/自写抑制的不进), 事件分派(_dispatch_events)按轮消费
        # external_tag_changes: tags 外部变化待重检登记(maintenance on_change 模式消费)
        # self_caused_fields: 本程序自身写后的待确认登记 {hash: {field: 期望值(归一化)}} ——
        # qB 增量报告该字段且**上报值与期望一致**时按自写处理(不触发/不打重检标记)并消费登记,
        # 防自喂环; 上报值不一致 = 写入后被外部覆盖, 按外部变化放行(计划 §04 细则 5 的保守口径
        # 仅用于"值无法区分"的场景, 值可比对时以值为准, 避免吞掉同字段的后续外部变化)
        self.watch_fields: FrozenSet[str] = frozenset()
        self.field_snapshots: Dict[str, Dict[str, Any]] = {}
        self.field_changed: List[Tuple[str, FrozenSet[str]]] = []
        # 本轮新增/删除种子清单快照(plan 26-10-07-0414 S1): _apply 每轮覆盖(「最近一轮」语义),
        # 供 WebUI flush_views 做脏行推导; 消费方只读不排空, 下轮 _apply 直接覆盖
        self.last_added: List[str] = []
        self.last_removed: List[str] = []
        # 新增 hash 差集累积游标(计划 26-11-20-0434 S2a 建基; 26-11-22-1714 F2 改累积游标 +
        # 消费即排空, relocate 外部旧路径种子侦测地基): 同步层**原始** first-seen 差集 —— 在
        # qbmanager _refresh_torrents 的 tracker 匹配门(未匹配 tracker 配置的种子被 continue
        # 跳过、进不了 matched_added)之前现算, 未匹配 tracker 的新种子同样在内。口径(单点见
        # _apply 赋值区):
        #   - 「新增」= 本拍进入快照且上一拍快照没有该 hash(first-seen);
        #   - 启动基线不算: 进程首个成功应用轮(rounds_applied 0->1)建立的初始快照整体不进差集
        #     —— 那批是存量而非"新到", 启动首轮全量兜底扫描由时机触发方(relocate 侦测等)负责;
        #   - qB 断连重连: reset_sync 只失效 rid 不清 by_hash, 记录跨断连存活, 重连后的全量轮
        #     只有断连期间真新到的 hash 进差集(存量种子不重报); reset_sync 本身把差集清空
        #     (断连期间无新拍, 累积游标不留旧值);
        #   - 种子消失后重新出现 = 重新 first-seen, 计入;
        #   - 零变化轮/早退轮累积保留, 不抹账(拍首不再清空 —— 26-11-22-1714 结构根因修复:
        #     旧「每拍覆盖重算」在拍频错位下漏接约 1/4 的单事件)。
        # 生命周期: 「自上次消费以来累积」语义 —— 轮末 pending | added 并集累积, 消费方
        # take_added_diff 消费即排空(返回并清空); 不可变(frozenset)防误改, 现算与排空都在
        # 主循环单写线程(黄金法则 5, 无新线程)。
        self.pending_added_diff: FrozenSet[str] = frozenset()
        self.external_tag_changes: Set[str] = set()
        self.self_caused_fields: Dict[str, Dict[str, Any]] = {}
        # 需重算下载冲突的组 key: 变化字段/成员增删/归组/自有停种打标时登记,
        # 由 GroupingModule._check_download_conflicts 取出并复位(跨轮累积, 不随 _apply 清空)
        self.dirty_groups: Set[Any] = set()
        # 轮次基线: >0 表示快照由主循环轮次驱动(变化集可用), 冲突检查走增量;
        # 直接驱动(_apply 未跑过, 如白盒测试)时为 0, 冲突检查退回全量扫描以保证正确
        self.rounds_applied: int = 0
        # 分组结构
        self.groups: Dict[Any, List[str]] = {}
        self.group_sizes: Dict[Any, Dict[str, Dict[str, int]]] = {}
        self.member_to_key: Dict[str, Any] = {}
        self.state_snapshot: Dict[str, Any] = {}
        # 自有写登记(A 系 26-10-13-0540 S2): hash -> 登记时刻(monotonic)。**纯内存、不落盘**
        # (与 state_snapshot 同级, state.json 无相关键)。语义 = 「本程序刚下发过停/起/暂停/恢复,
        # qB 缓存尚未回流, 快照对暂停轴仍陈旧」—— 校验类决策(跳检闸门/决策链/D-1 队列闸门)据此
        # 延迟到下一 tick, 收回 G4/G6 的「陈旧-放行 ⇒ 脏数据洗白」窗口。三处清理:
        # 1. 同步应用到该 hash 新 state 时逐出; 2. 种子删除时清理; 3. TTL 兜底(_OWN_WRITE_TTL)。
        self.own_writes: Dict[str, float] = {}
        self.download_conflict_warned: Set[Tuple[Any, str]] = set()
        # 跨组文件交叉检测的去重集合(plan 26-10-04-0107 S3): (组key_a, 组key_b) 规范序组对 ——
        # 软信号不落盘(纯内存, 重启即失忆, 方向是「更早恢复检测」, 保守); 热重载不清,
        # 理由见 reset_runtime 注释。
        self.cross_group_conflict_warned: Set[Tuple[Any, Any]] = set()
        # 缺文件扫描的过渡态容忍计数(持久化于 state.json 顶层键 transitional_missing_skips,
        # 绑定见 StateService.bind_transitional_missing_skips): 组key -> 连续「原名缺失但 .!qB
        # 孪生存在」命中次数(issue 26-09-21-0219 / plan 26-09-22-2038)。重启延续(条目4, 黄金
        # 法则 3 跨轮次状态进 state_file): 否则重启落在改名窗口附近后计数清零, 真实缺失组要多
        # 容忍最多 TRANSITIONAL_SKIP_LIMIT 次触发才被兜底。跨轮存活, 不随每轮变化集清空(与
        # _missing_scanned_keys 的轮清不同); 热重载 reset_runtime 仍归零(与重启口径一致);
        # 组空解散同步清理见 GroupingModule._leave_group(条目3)。键面形态见 TransitionalSkipCounts。
        self.transitional_missing_skips: TransitionalSkipCounts = TransitionalSkipCounts()
        # 内存参考种子集合(仅内存, 重启后重新积累): full-checking 校验通过的种子, 可作为同组参考
        self.verified_references: Set[str] = set()
        # 第三方文件级链接/硬链接组标记(D11 三层之第三层): 识别但**不并组**(组键形态表达不了
        # 任意目标), 供界面标注与迁移闸门拒迁。纯内存, 归组时重算。
        self.third_party_link_groups: Set[Any] = set()
        # 组键迁移待办(P7 真机验收补): 成员被 re-key(_leave_group 移出旧键 /
        # _assign_to_group 落入新键)时**双向登记**旧键与新键。WebUI 的增量排空
        # (_drain_delta_locked)据此把「旧键不在 groups -> removed / 在 -> upsert」——
        # 否则 save_path 变化(迁移动线)或武装重归组(scope 覆盖整 save_path)导致组键
        # 更换时, 旧键行会滞留在已发布视图里成孤儿行(增量协议无其它路径能剔除它:
        # delta_fields 只能查到新键, dirty_groups 又被冲突检查先消费)。纯内存、不落盘,
        # 唯一消费点 = 排空段(与 added/removed 同口径, 取出即清)。
        self.group_key_migrations: Set[Any] = set()
        # 全局标签/分类缓存
        self._all_tags_cache: Optional[set] = None
        self._all_categories_cache: Optional[dict] = None
        # Web 分组视图需重建标记: 视图相关字段(_VIEW_FIELDS)或组成员变化时置真,
        # 主循环每 tick 消费(consume_view_changed), 无变化则不重建(惰性真正生效)
        self.view_changed: bool = True

    # ---------- 期望落地(命令写入 -> 快照可见 之间的有界追平) ----------

    def expect_hashes(self, hashes: Iterable[str]) -> None:
        """登记「这批 hash 应该很快出现在快照里, 但现在还没有」(issue 26-10-30-0626 候选 A)

        为什么需要: qB 的 `POST /torrents/add` 返回 200 只代表**受理**, torrent 还要过四跳
        异步管线才进 session(src/base/bittorrent/sessionimpl.cpp:3113-3171: ioThread 文件
        搜索 -> 主线程续体 -> libtorrent 网络线程 -> 排队告警), 实测 6~40ms。而命令后那次
        补刷新距 add 返回只有 0.5~0.8ms, 必然落在管线中间 —— 一次同步只能拿到这一批里
        已经建好的那几个, 剩下的要等下一个同步节拍(1.5s)。登记后主循环按
        `expect_due_at()` 提前再问一次, 直到全部进快照或用尽次数。

        只登记**当前快照里还没有**的 hash(已存在的不必追); 空集合直接返回, 常态零开销。
        由命令线在 add 回执处调用(主循环线程), 因此不需要锁 —— 与 `skipping_hashes`
        等纯内存登记同线程口径。
        """
        want = {str(h) for h in hashes if h}
        want = {h for h in want if h not in self.by_hash}  # 已在快照里的不必追
        if not want:
            return
        now = self._clock.now()  # 与主循环调度 now 同侧: 挂钟语义走注入钟(S2 时钟注入收编)
        self._expect_pending |= want
        self._expect_retries = 0
        self._expect_deadline = now + _EXPECT_TTL
        self._expect_due_at = now + _EXPECT_RETRY_INTERVAL

    def expect_due_at(self) -> float:
        """下一次追平同步的建议时刻(0.0 = 无待办); 主循环据此把同步节拍提前

        返回值恒为**未来**时刻(`_EXPECT_MIN_ASK` 兜底): 即便本轮同步没跑成(断连), 调用方
        也不会算出 0 超时而空转。TTL 到期即作废 —— 追平是锦上添花, 绝不能拖住主循环。
        """
        if not self._expect_pending:
            return 0.0
        now = self._clock.now()  # 挂钟语义走注入钟(S2 时钟注入收编)
        if now >= self._expect_deadline:
            self._clear_expect()
            return 0.0
        return max(self._expect_due_at, now + _EXPECT_MIN_ASK)

    def clear_expect(self) -> None:
        """放弃追平(同步线不可达时由主循环调用; 也用于热重载重置)

        断连/暂停期间不跑同步, 追平无从兑现 —— 留着只会让下一次恢复后的第一拍多问一次,
        收益为零而语义含糊(那批 hash 早该由全量轮覆盖)。"""
        self._clear_expect()

    def _clear_expect(self) -> None:
        self._expect_pending.clear()
        self._expect_retries = 0
        self._expect_due_at = 0.0
        self._expect_deadline = 0.0

    def _settle_expect(self) -> None:
        """同步应用后结算(每轮 `_apply` 末尾调用): 已进快照的出局, 仍有缺则排下一次追平

        次数用尽或超过 TTL 即放弃 —— 剩下的交给常规同步节拍, 不无限重试(与「补刷新整批
        只补一次」的既有 P0-5 口径一致: 追平是**有界**补问, 不是轮询)。
        """
        if not self._expect_pending:
            return
        # 只遍历待办集合(≤ 一批的种子数), 不复制 by_hash —— 大库上这条路径要跑 4 次
        self._expect_pending = {h for h in self._expect_pending if h not in self.by_hash}
        if not self._expect_pending:
            self._clear_expect()
            return
        if self._expect_retries >= _EXPECT_MAX_RETRIES or self._clock.now() >= self._expect_deadline:
            logger.debug(
                "期望落地追平放弃: 仍缺 %d 个(%s), 交给常规同步节拍",
                len(self._expect_pending),
                ",".join(sorted(self._expect_pending))[:64],
            )
            self._clear_expect()
            return
        self._expect_retries += 1
        self._expect_due_at = self._clock.now() + _EXPECT_RETRY_INTERVAL

    # ---------- 快照(增量同步) ----------

    def apply_sync(self, api: "QbApi") -> Tuple[List[str], List[str]]:
        """主循环入口: 从 qB 增量同步一轮并应用, 返回 (added, removed)

        /api/v2/sync/maindata 语义(见 src/webui/api/synccontroller.cpp):
          - full_update=true(首轮 / rid 失效) -> 响应含**全部种子全量字段**;
          - rid 一致 -> 只含**变化种子**的**变化字段**(未变化种子不出现),
            删除的种子列在 torrents_removed。
        端点不可用(旧版 qB / 测试替身缺方法)时降级为全量 torrents_info(一次性告警);
        其它异常 rid 归零后原样上抛(由调用方兜底, 不掩盖断连/鉴权问题)。
        速率键(dl_info_speed/up_info_speed)连续 N 轮无读数 -> WARNING 一次(P3 新鲜度
        可观测, 见 _track_rate_key_freshness; 增量轮已收键缺席=值未变不计, 不改变合并语义)。
        """
        try:
            md = api.sync_maindata(rid=self.rid)
        except _SYNC_UNAVAILABLE as e:
            if not self.using_fallback:
                logger.warning(f"qB 不支持 sync/maindata, 降级为全量 torrents_info: {e}")
                self.using_fallback = True
            self.rid = 0
            self.need_validate = True
            tors = api.torrents_info()
            # 样本保持旧时序语义: 首个非 dict 的真实种子对象(测试注入的 plain dict 不作样本)
            self.validate_sample = next((t for t in tors if not isinstance(t, dict)), None)
            self.server_state = None  # 降级路径无 server_state 可言(下轮 sync 恢复后重取)
            return self.refresh(tors)
        except Exception:
            self.rid = 0  # 未知异常: 下轮强制全量
            raise
        self.using_fallback = False
        self.rid = int(md.get("rid", 0) or 0)
        full = bool(md.get("full_update"))
        self.need_validate = full
        # 全局状态捕获: qB sync 响应带 server_state(全量轮必带; 增量轮仅在有键变化时带,
        # 无变化则整键缺席); 响应缺失时保留上次已知值(不误清)。合并语义(FIX-04a): 增量轮
        # (rid>0)qB 只带**变化键**(逐键 diff), 与上一轮旧值合并避免丢字段; 全量轮键集完整,
        # 合并结果与整包替换一致(server_state 键集在 qB 侧稳定、无"键被移除"语义, 不引入
        # 陈旧键)。每轮生成新 dict 原子替换引用, Web 线程只读。
        if "server_state" in md:
            ss = md["server_state"]
            self.server_state = {**(self.server_state or {}), **dict(ss)} if isinstance(ss, Mapping) else ss
        # 速率键新鲜度追踪(P3, per-key 语义): 挂在合并时刻之后 —— 「键缺席」这一事实只在
        # 本处可观测(合并完成后「未变化键缺席」与「收到了同值」不可区分), 且需合并态判别
        # 「已收过(缺席=未变)」与「从未收到(缺席=无读数)」; 早于 _apply(早退轮也计数)
        self._track_rate_key_freshness(md, full=full)
        patches = md.get("torrents") or {}
        # 校验样本: 仅全量轮提供。注意 qB sync 响应的 **hash 是 torrents 字典的键**, 值内不含
        # hash(与 torrents/info 的数组元素不同) -> 校验前需补齐, 否则必报缺 'hash' 字段
        if full and patches:
            h0, p0 = next(iter(patches.items()))
            self.validate_sample = {**p0, "hash": h0} if isinstance(p0, Mapping) else p0
        else:
            self.validate_sample = None
        return self._apply(patches, list(md.get("torrents_removed") or []), full=full)

    def _track_rate_key_freshness(self, md: Mapping, *, full: bool) -> None:
        """速率键新鲜度追踪(P3; 26-10-16 判据修订为 per-key 语义, 只读观测不改合并)

        qB /api/v2/sync/maindata 增量轮是**逐键 diff**(src/webui/api/synccontroller.cpp:
        标量键仅值发生变化时才出现在响应里), 据此:
          - **已收到过**的键在增量轮缺席 = 值未变 = 合并保留的旧值就是当前值(语义正确,
            非陈旧) —— 不计无读数;
          - 全量轮(full_update=true)快照应含全部 server_state 键(apply_sync 合并块的
            不变式), 缺速率键 = 真正的新鲜度不可观测: 合并会把上一段旧值(qB 重启场景
            甚至是上一个会话的读数)继续喂给消费方(流量采样 z 判据 / Web 统计窗)且无锚可查;
          - 从未收到过的键(合并态里没有)缺席 = 无读数(不是"未变"), 计。
        连续 N(_RATE_FRESH_WARN_ROUNDS)轮无读数 -> WARNING 一次, 携带当前合并读数。
        节流: 同一段无读数期恢复前只告警一次(对齐 traffic_sample_mod._agg_warned 先例),
        恢复上报(全量轮键集完整 / 任一速率键随增量上报)即复位, 再次无读数重新计数。
        背景: 原判据「两键同现才算新鲜」在纯做种(qB dl_info_speed 恒 0, 增量轮该键永远
        缺席)下每进程启动必误报一条; 且 26-10-15 事故已实锤 WebUI 速率字段只报 payload
        口径(alltime 计数含协议握手字节), 「速率恒 0 但累计在涨」是设计使然而非陈旧。
        """
        ss = md.get("server_state")
        reported = {k for k in _RATE_KEYS if isinstance(ss, Mapping) and k in ss}
        merged = self.server_state if isinstance(self.server_state, Mapping) else {}
        # 无读数两类: 全量快照缺键(合并块不变式被破坏) / 该键从未收到(缺席不是"未变").
        # 注意调用点在合并之后: k in merged 且 k not in reported <=> 上一轮合并态里已有(已收过)
        absent = [k for k in _RATE_KEYS if k not in reported and (full or k not in merged)]
        if not absent:
            self._rate_absent_streak = 0
            self._rate_stale_warned = False
            return
        self._rate_absent_streak += 1
        if self._rate_absent_streak < _RATE_FRESH_WARN_ROUNDS or self._rate_stale_warned:
            return
        self._rate_stale_warned = True
        never = [k for k in absent if k not in merged]
        why = []
        if full:
            why.append(f"全量快照缺 {','.join(absent)}")
        if never:
            why.append(f"从未上报 {','.join(never)}")
        logger.warning(
            f"速率键已连续 {self._rate_absent_streak} 轮未上报({'; '.join(why)}, "
            f"合并保留旧值: dl={merged.get('dl_info_speed')!r} up={merged.get('up_info_speed')!r}) | "
            f"增量轮逐键 diff 下已收键缺席=值未变(不计陈旧), 上述情形读数无锚可查可能陈旧; 恢复上报前不重复本告警"
        )

    def refresh(self, tors: List[TorrentDictionary]) -> Tuple[List[str], List[str]]:
        """全量刷新入口(测试/降级路径): 以给定种子列表为全集, 返回 (added, removed)

        已存在记录对象原地更新(惰性缓存跨 tick 存活), 首轮全部视为新增。
        """
        patches: Dict[str, Any] = {}
        for t in tors:
            h = t.get("hash") if isinstance(t, Mapping) else getattr(t, "hash", None)
            if h:
                patches[h] = t
        return self._apply(patches, [], full=True)

    def reset_sync(self) -> None:
        """重置增量同步态(重连 / 热重载后旧 rid 失效, 下轮强制全量重建); 速率键新鲜度追踪一并复位"""
        self.rid = 0
        self.need_validate = True
        self.using_fallback = False
        self.validate_sample = None
        self.sync_epoch += 1  # 同步纪元(计划 26-11-20-0434 T2/S2): 重连/换客户端信号, 消费方跨拍比对
        self._rate_absent_streak = 0
        self._rate_stale_warned = False
        self.delta_fields = {}
        self.state_changed = []
        self.dirty_groups = set()
        self.last_added = []
        self.last_removed = []
        self.pending_added_diff = frozenset()  # 断连清空: 期间无新拍, 累积游标不留旧值(重连全量轮只计真新到)

    # 影响下载冲突判定的字段(分组 n_dl/n_done 的判定依据)
    _CONFLICT_FIELDS = frozenset(("state", "amount_left", "tags"))

    def _apply(self, patches: Dict[str, Any], removed: List[str], *, full: bool) -> Tuple[List[str], List[str]]:
        """核心: 把 patches 应用到快照(原子替换 by_hash, Web 线程只读安全), 返回 (added, removed)

        full=True: patches 为全集, 未出现者视为删除;
        full=False(增量): patches 只含变化种子, 其余记录原样保留, 删除以 removed(torrents_removed)为准。
        本轮无任何变化且无待报删除时提前返回 —— 静止种子库的每 tick 成本趋近于 0。
        """
        pending = self._pending_removed
        # 启动基线判据(计划 26-11-20-0434 S2a): 落库前 rounds_applied == 0 当且仅当本轮是
        # 本进程首个成功应用轮 —— 该轮建立的初始快照是存量基线, 不进 pending_added_diff
        # (生产上首轮恒为全量: apply_sync 首调 rid=0 必得 full_update, 降级路径 refresh 亦
        # full=True; 但判据不依赖 full, 以"首个应用轮"为准, 语义见 __init__ 字段注释)。
        baseline_round = self.rounds_applied == 0
        self.rounds_applied += 1
        # 本轮新增/删除清单快照(plan 26-10-07-0414 S1): 先清空再走公共路径, 零变化早退轮
        # 保持为空、不留上一轮残值; 正常路径在下方赋回区覆盖为本轮清单。
        # pending_added_diff 不在此清空(26-11-22-1714 F2): 零变化轮/早退轮累积保留 ——
        # 拍首抹账正是拍频错位漏接的结构根因, 已删; 排空只在消费方 take_added_diff。
        self.last_added = []
        self.last_removed = []
        # 增量轮无变化且无待报删除 -> 零成本早退; 全量轮即使 patches 为空也必须走完(需检测删除)
        if not full and not patches and not removed and not pending:
            self.delta_fields = {}
            self.state_changed = []
            self.field_changed = []
            # 零变化轮也要结算: 期望集合可能已被更早的轮次满足, 不结算就会多追一次
            self._settle_expect()
            return [], []
        prev = self.by_hash
        by_hash = {} if full else dict(prev)  # 全量重建 / 增量: C 级浅拷贝, 未变化记录原样保留
        now_ts = self._clock.now()  # state_since 的同一时刻基准(纯展示用, 不参与判定); 挂钟语义走注入钟
        added: List[str] = []
        # 跳检窗口内的 hash 不算删除(ops 相位机登记): 记录保留, 由下一轮上报原地校正
        # 本轮 patches 已含的 hash 同样不算删除(26-10-11-2045 防御): _apply 先写 patches
        # 后按 removed pop, 两通道同轮命中同 hash 时刚写进的行会被删掉 —— 有 patch 即代表
        # 该轮它存在(qB 5.2.3 真机实测 2026-11-05: 两通道从不同轮命中同 hash, 此行为兜底)
        changes = [h for h in removed if h not in self.skipping_hashes and h not in patches]
        view_changed = False
        delta_fields: Dict[str, FrozenSet[str]] = {}
        state_changed: List[Tuple[str, Any]] = []
        field_changed: List[Tuple[str, FrozenSet[str]]] = []
        member_to_key = self.member_to_key
        hr_link = self.hr_link
        for h, src in patches.items():
            rec = prev.get(h)
            if rec is None:
                rec = TorrentRecord.from_torrent(src, hash=h)
                added.append(h)
                self.state_since[h] = now_ts  # 首见: 时长从这一轮起算
                # 新增种子也过登记点: 有持久化基线(重启场景)时与基线对比 -> 停机期的外部变化
                # 在重启后首轮补捕(计划 §04 细则 4); 无基线(真首见/升级首启)只落基线不触发。
                # changed 传监听字段全集 ∪ tags: 与基线的差集才是真实变化, 不是"全变"。
                net = self._register_field_changes(h, rec, self.watch_fields | {"tags"})
                if net:
                    field_changed.append((h, net))
            else:
                changed = rec.apply_delta(src)
                if changed:
                    delta_fields[h] = changed
                    if not _VIEW_FIELD_SET.isdisjoint(changed):
                        view_changed = True
                    if "state" in changed:
                        state_changed.append((h, rec.state_enum))
                        self.state_since[h] = now_ts  # 状态换了: 时长重新起算(闸门文案用)
                        # 自有写逐出(S2): 该 hash 的新 state 已从 qB 回流应用 -> deferral 目的达成
                        self.own_writes.pop(h, None)
                    if not self._CONFLICT_FIELDS.isdisjoint(changed):
                        key = member_to_key.get(h)
                        if key is not None:
                            self.dirty_groups.add(key)
                    net = self._register_field_changes(h, rec, changed)
                    if net:
                        field_changed.append((h, net))
            if hr_link is not None and rec.hr_link is not hr_link:
                rec.hr_link = hr_link  # 只在需要时赋值: 反复过磅的静止种子不做无谓写
            by_hash[h] = rec
        if full:
            # 全量: by_hash 由本轮响应重建, 旧快照中未出现者即已删除
            # (跳检窗口内的 hash 豁免: 它正在"删了马上加回来"的窗口里, 见 skipping_hashes)
            for h in list(self.skipping_hashes):
                if h not in by_hash and h in prev:
                    by_hash[h] = prev[h]  # 窗口内记录保留(全量轮会把缺席者当删除)
            changes.extend(h for h in prev if h not in patches and h not in self.skipping_hashes)
        else:
            for h in changes:
                by_hash.pop(h, None)
        # 本程序自身发起的删除(remove_torrent): qB 增量响应不一定会再列出, 由待报集合补齐
        changes.extend(h for h in pending if h not in by_hash)
        pending.clear()
        if changes:
            changes = list(dict.fromkeys(changes))
        # 被删除成员的原组需重算冲突(member_to_key 在下游取消归组前仍可定位)
        for h in changes:
            key = member_to_key.get(h)
            if key is not None:
                self.dirty_groups.add(key)
            # 已删种子的字段变化残留登记一并清掉(重加的同 hash 由后续轮重新检测)
            self.external_tag_changes.discard(h)
            self.self_caused_fields.pop(h, None)
            self.own_writes.pop(h, None)  # 自有写登记同样清掉: 种子已删, deferral 不再有意义
            self.state_since.pop(h, None)  # 记录已不在: 状态时长无意义(重加时按首见重新起算)
        self.by_hash = by_hash
        self.delta_fields = delta_fields
        self.state_changed = state_changed
        self.field_changed = field_changed
        self.last_added = added
        self.last_removed = changes
        # 新增差集累积游标(计划 26-11-20-0434 S2a 建基, 26-11-22-1714 F2 改累积): 基线轮
        # (启动首个应用轮)整体不计(恒 frozenset()); 其余轮 = 上次消费以来的累积 ∪ 本拍
        # first-seen 原始 hash 集(未过 tracker 匹配门)—— 零变化轮早退不经过此处, 累积自然
        # 保留; 断连由 reset_sync 清空, 重连全量轮只计真新到(存量不重报, 重连基线语义保留);
        # 消费方 take_added_diff 返回并清空(消费即排空, 唯一消费方 = relocate_foreign 侦测面)
        self.pending_added_diff = (frozenset() if baseline_round else self.pending_added_diff | frozenset(added))
        if view_changed or added or changes:
            self.view_changed = True
        self._settle_expect()
        return added, changes

    def consume_view_changed(self) -> bool:
        """读取并复位"分组视图需重建"标记(主循环每 tick 消费一次)"""
        changed = self.view_changed
        self.view_changed = False
        return changed

    def take_added_diff(self) -> FrozenSet[str]:
        """取走新增差集累积游标(消费即排空): 返回自上次消费以来的累积并清空

        唯一消费方 = relocate_foreign 侦测面(每拍一次, 全仓已核实, 计划 26-11-22-1714 F2);
        与 consume_view_changed 同款「读后即复位」语义 —— 排空发生在主循环单写线程内
        (黄金法则 5), 不引入并发面; 返回 frozenset 不可变, 消费方改不动余账。
        """
        pending = self.pending_added_diff
        self.pending_added_diff = frozenset()
        return pending

    def get(self, hash: str) -> Optional[TorrentRecord]:
        return self.by_hash.get(hash)

    def __contains__(self, hash: str) -> bool:
        return hash in self.by_hash

    def __len__(self) -> int:
        return len(self.by_hash)

    def all(self) -> List[TorrentRecord]:
        return list(self.by_hash.values())

    def hashes(self) -> List[str]:
        return list(self.by_hash)

    def state_age(self, hash: str) -> Optional[float]:
        """该 hash 当前 state 已持续秒数(基于本地观测到的最后一次 state 变化); 未知 -> None

        只服务闸门文案(「已进行 N 分钟」), 不参与任何判定: 时刻取自本进程观测到的上报变化,
        重启后从首见重新起算 —— 宁可少报时长, 不编造时长。
        """
        ts = self.state_since.get(hash)
        return None if ts is None else max(0.0, self._clock.now() - ts)  # 与登记同侧: 挂钟语义走注入钟

    def update_state_snapshot(self) -> None:
        """本轮结束前更新状态快照(hash -> state_enum)

        直接取本轮 by_hash 的状态(record.state_enum 有缓存, 与 qB 版本无关)。!本快照只记
        **同步应用结果**(A 系 26-10-13-0540 S1 起): 自有动作不再当场改写快照, 故自家停/起的
        状态变化与外部变更一样, 只能经下一轮真实 delta 出现在 `state_changed` 里、进而被
        转移检测与状态事件看见 —— 这正是「源无关发射」的实现方式; 原「自有动作经 QbApi
        同步过的状态同样计入, 故下轮不会被误判为外部状态变化」整句前提已消失。
        """
        self.state_snapshot = {h: r.state_enum for h, r in self.by_hash.items()}

    # ---------- 自有写登记(A 系 26-10-13-0540 S2: deferral 的判据来源) ----------

    def note_own_write(self, torrent_hashes: Union[str, List[str], None]) -> None:
        """登记自有停/起(QbApi 四入口在 raw client 调用成功后调用)

        hash -> 当前时刻(monotonic); 同 hash 连续自写刷新时刻(判据只需「是否自写」布尔 + TTL)。
        纯内存、不落盘; 有界性由「同步应用到新 state 时逐出」+「TTL 兜底」双保险给出。
        """
        hashes = [torrent_hashes] if isinstance(torrent_hashes, str) else list(torrent_hashes or [])
        now = self._clock.monotonic()  # 纯内存 TTL 登记时长: 单调钟语义走注入钟(S2 时钟注入收编)
        for h in hashes:
            self.own_writes[h] = now

    def own_write_pending(self, hash: str, group: bool = True) -> bool:
        """自有写未回流判据(S2 deferral / S3 幂等共用同一容器, 禁双轨)

        `group=True`(默认, deferral 用): 目标 hash **或其所在组任一成员** ∈ own_writes ⇒ 本轮不出决策。
        组维度是必需的 —— 校验类闸门(G6/决策链 1/跳检 G6)读的是「组内是否有活跃下载成员」,
        故同组任一成员刚被自有停/起时, 该组相关判定同样建立在陈旧快照上。

        `group=False`(幂等门用, S3 可选件 A2): 只判**该 hash 自己**是否刚被下发过停/起。
        幂等只关心同一 hash 的重复下发, 把同组成员的登记也算进来会误伤「组内不同成员各自起停」。
        两种语义共用同一登记/清理单点(`note_own_write` / 同步逐出 / TTL), 故不存在双轨。

        顺带惰性做 TTL 过期清理: 见 _evict_expired_own_writes(不依赖 qB 前进的有界下限)。
        """
        self._evict_expired_own_writes()
        if hash in self.own_writes:
            return True
        if not group:
            return False
        key = self.member_to_key.get(hash)
        if key is None:
            return False
        return any(m in self.own_writes for m in self.groups.get(key, ()))

    def _evict_expired_own_writes(self) -> None:
        """TTL 兜底: 登记超过 _OWN_WRITE_TTL 仍未逐出 ⇒ 丢弃 + warning(可观测)

        必要件: 若命令在 qB 侧实际未生效(种子已删 / qB 拒收 / 状态本就没变), 该 hash 的登记
        永不逐出 ⇒ 相关任务无限重排(活锁/饿死)。TTL 是这条链路的下限保证, 也是「deferral
        有界」不依赖「qB 缓存一定会前进」的独立依据。
        """
        if not self.own_writes:
            return
        now = self._clock.monotonic()  # TTL 时长测量: 单调钟语义走注入钟(S2 时钟注入收编)
        for h in [h for h, t in self.own_writes.items() if now - t > _OWN_WRITE_TTL]:
            logger.warning(f"自有写登记超时(TTL {_OWN_WRITE_TTL:g}s)未逐出, 丢弃: {h[:8]} | "
                           f"相关校验决策恢复执行(命令在 qB 侧可能未生效/状态未变)")
            del self.own_writes[h]

    def update_field_snapshots(self) -> None:
        """轮末刷新字段变化基线(与 update_state_snapshot 并列, 仅主循环线程调用)

        只存监听字段的当前值: 监听集合为空时清空基线(无规则监听 -> 零持久化开销);
        已删种子的基线一并清掉。!原地更新 —— field_snapshots 与 state["field_snapshots"]
        是同一对象(见 _bind_field_snapshots), 原地改即等于改落盘内容; 不得整体换引用。
        """
        watch = self.watch_fields
        if not watch:
            if self.field_snapshots:
                self.field_snapshots.clear()
            return
        snap = self.field_snapshots
        for h in [h for h in snap if h not in self.by_hash]:
            del snap[h]
        for h, rec in self.by_hash.items():
            snap[h] = {f: self._watch_value(rec, f) for f in watch}

    # ---------- 字段变化检测(计划 26-09-27-1438) ----------

    @staticmethod
    def _watch_value(rec: Any, field: str) -> Any:
        """监听字段的归一化当前值(基线与实时对比共用同一口径)

        tags 排序后比较(qB API 返回顺序不保证, 顺序噪声不触发); category 原样(空即 "")。
        """
        if field == "tags":
            return sorted(rec.tags_set)
        return rec.category or ""

    def set_watch_fields(self, fields: Iterable[str]) -> None:
        """注入监听字段并集(由 load_rules 从规则 watch_fields ∪ maintenance on_change 推导)

        空 = 检测关闭: 不建基线、零对比开销(黄金法则: 无消费不付费)。
        """
        self.watch_fields = frozenset(f for f in fields if f)

    def _register_field_changes(self, h: str, rec: Any, changed: FrozenSet[str]) -> FrozenSet[str]:
        """qB 增量报告字段变化后的登记点(新增种子也走这里: 有持久化基线时补捕停机期变化)

        返回与持久化基线对比后的**净变化**监听字段集(空 = 无事件候选); 入队 field_changed
        由 _apply 统一完成。
        1. 自写确认消费: 报告字段若在本程序自身写后登记过(self_caused_fields)且**上报值与
           登记的期望值一致** -> 按自写处理(不打外部重检标记、不进事件候选)并消费登记;
           上报值不一致 = 写入后被外部覆盖 -> 按外部变化放行。登记一律在报告时消费, 不残留。
           (计划 §04 细则 5 的"同轮叠加保守按自写"仅适用于值无法区分的场景; 值可比对时以
           值为准, 避免吞掉同字段的后续外部变化。)
        2. tags 外部变化 -> external_tag_changes 登记(maintenance on_change 重检依据)。
        3. 监听字段 ∩ 变化 -> 与持久化基线对比出**净变化**
          (全量 refresh 降级路径同此判据: 与快照对比, 禁止按"全变"处理 —— 计划 §05)。
        """
        caused = self.self_caused_fields.get(h)
        confirmed: Set[str] = set()
        if caused:
            for f in changed:
                if f not in caused:
                    continue
                if self._watch_value(rec, f) == caused[f]:
                    confirmed.add(f)  # 上报值与自写期望一致: 按自写处理
                del caused[f]  # 登记已被报告消费(无论结论)
            if not caused:
                del self.self_caused_fields[h]
        if "tags" in changed and "tags" not in confirmed:
            # 仅当基线已存在才登记(真首见走添加路径强制维护, 无需标记; 重启全量轮基线在,
            # 停机期/未知状态统一按待重检处理 -> 首轮全量收敛)
            if self.field_snapshots.get(h) is not None:
                self.external_tag_changes.add(h)
        watch = self.watch_fields & changed
        if not watch:
            return frozenset()
        snap = self.field_snapshots.get(h)
        if snap is None:
            return frozenset()  # 首见/无基线: 只待 update_field_snapshots 落基线, 不触发(对齐 state 先例)
        net = {
            f
            for f in watch if f in snap and self._watch_value(rec, f) != snap[f]  # f 不在 snap = 新增监听字段, 无基线不触发
        }
        net -= confirmed
        return frozenset(net)

    # ---------- 分组查询接口 ----------

    def group_members(self, hash: str) -> List[str]:
        """种子所属组全部成员 hash; 未归组 -> [自身] 单种子"""
        key = self.member_to_key.get(hash)
        if key is None:
            return [hash]
        return list(self.groups.get(key, [hash]))

    def group_key(self, hash: str) -> Optional[Any]:
        """种子所属组 key; 未归组 -> None"""
        return self.member_to_key.get(hash)

    def group_has_downloading(self, hash: str) -> bool:
        """组内是否存在活跃下载种子: 存在 -> 整组未完成, 不进行任何校验(包括跳检)

        判定语义单点(plan 26-10-05-0314 S1a, 自 GroupingModule._group_has_downloading
        原样上移: 规则侧决策链 1 与后续 WEB 跳检组级闸门共用同一真相, 防两处谓词漂移)。
        口径: is_downloading 且非停止且非校验 —— 不看 amount_left(与下载冲突检查的
        下载中谓词是两口径, 勿擅自合并); 幽灵成员(组表有快照无)跳过;
        hash 未归组 -> 仅判自身, hash 不在库 -> False。
        """
        by_hash = self.by_hash
        for h in self.group_members(hash):
            if h not in by_hash:
                continue
            state_enum = by_hash[h].state_enum
            if state_enum.is_downloading and not state_enum.is_stopped and not state_enum.is_checking:
                return True
        return False

    # ---------- 全局标签/分类缓存 ----------

    def all_tags(self) -> set:
        """客户端全部标签定义(惰性缓存; 异常向上传播, 调用方处理)"""
        if self._all_tags_cache is None:
            if self.client is None:
                raise RuntimeError("TorrentStore 未绑定 client")
            self._all_tags_cache = set(self.client.torrents_tags() or [])
        return set(self._all_tags_cache)

    def all_categories(self) -> dict:
        """客户端全部分类定义(惰性缓存; 异常向上传播, 调用方处理)"""
        if self._all_categories_cache is None:
            if self.client is None:
                raise RuntimeError("TorrentStore 未绑定 client")
            self._all_categories_cache = dict(self.client.torrents_categories() or {})
        return self._all_categories_cache

    def invalidate_tags(self) -> None:
        """标签写操作后调用, 使全局标签缓存失效"""
        self._all_tags_cache = None

    def invalidate_categories(self) -> None:
        """分类写操作后调用, 使全局分类缓存失效"""
        self._all_categories_cache = None

    def tag_usage(self) -> Dict[str, int]:
        """从快照聚合标签使用情况 {tag: 使用该标签的种子数}

        替代 _handle_delete_tags_if_has_no_torrents 的 torrents.info(tag=) 逐个查询。
        """
        usage: Dict[str, int] = {}
        for rec in self.by_hash.values():
            for tag in rec.tags_set:
                usage[tag] = usage.get(tag, 0) + 1
        return usage

    # ---------- 写操作同步(供 QbApi Facade调用) ----------

    def reset_runtime(self) -> None:
        """热重载配置后的运行态重置: 清缓存/状态快照/校验记录;
        种子记录保留(tracker_conf 置空, 由下一轮全量 refresh 重匹配)

        分组索引(groups / group_sizes / member_to_key)**有意保留**(决策钉死, 计划 26-11-03-2223
        D1=B): 分组键的三个输入 —— save_path、种子文件表、物理解析结果 —— 都不在 L2 重建判据
        的变更面(_rebuild_needed 只看 rules / interval / delete_tags / 全局限速曲线 / tracker
        绑定), 重建后记录与文件表缓存也都还在, 重算只能得到同一批键: 属纯浪费, 还会把全部组
        标脏、触发跨组全量展开。未来若 L2 判据触及 save_path / 文件表 / 物理解析, 必须改走上游
        的重建路径(本计划 §03 的 C/A 方案), 不能只放开本方法的 clear。
        """
        self.group_key_migrations.clear()  # 组键迁移待办是增量排空的一次性登记, 热重载后由全量重建覆盖(P7)
        self.state_snapshot.clear()
        self.verified_references.clear()
        self.own_writes.clear()  # 自有写登记不跨热重载残留(S2; 纯内存态, 与 state_snapshot 同级)
        self.clear_expect()  # 追平待办不跨热重载: 下一轮是全量, 该出现的自然会出现
        self.state_since.clear()  # 状态时长随状态快照一并重置(下一轮全量 refresh 重新起算)
        self.transitional_missing_skips.clear()  # 过渡态容忍计数归零: 热重载与重启同口径(计数已持久化, 清空随下次落盘生效)
        # download_conflict_warned / cross_group_conflict_warned 有意不清(决策钉死, 防"顺手补 clear"):
        # 两个去重集合的组 key 均为纯函数派生(grouping_mod.group_key_of 单一事实源), 热重载保留
        # 分组索引后同数据派生同 key, 旧条目语义仍成立; 过期条目由每轮扫描的消除循环兜底丢弃。
        self.invalidate_tags()
        self.invalidate_categories()
        self.view_changed = True  # 热重载后 tracker_conf 置空/外部变更登记, 全量重匹配可能改组级展示字段
        # 热重载全量重建: tracker 配置可能已变 -> 全部种子登记 tags 待重检
        # (maintenance on_change 模式据此实现"首轮全量收敛", 两个模式行为一致 —— 计划 §07)
        self.external_tag_changes |= set(self.by_hash)
        for rec in self.by_hash.values():
            rec.tracker_conf = None

    def update_torrent_fields(
        self,
        torrent_hashes: Union[str, List[str]],
        *,
        tags_add: Optional[List[str]] = None,
        tags_remove: Optional[List[str]] = None,
        category: Optional[str] = None,
        up_limit: Optional[int] = None,
        dl_limit: Optional[int] = None,
        save_path: Optional[str] = None,
    ) -> None:
        """写操作后同步快照字段(单 hash 或 hash 列表)

        由 QbApi Facade调用: 调用客户端 API 后立即更新内存快照, 保证同 tick 内
        后续读取(如 tag_usage / 分类判断 / 限速幂等)读到最新值; 下轮 refresh 校准。
        tags_add/tags_remove 合并式更新并失效 _tags_set。
        tags/category 的**实际变化**同步登记 self_caused_fields(计划 26-09-27-1438):
        下轮 qB 增量报告同字段变化时保守按自写处理 —— 事件不自触发、maintenance on_change
        不打重检标记(防自喂环, 单点收口在本方法)。

        !**不含 `state`**(A 系 26-10-13-0540 S1): state 是唯一由 qB 同步权威驱动的字段,
        不再由写方法合成回写 —— 自有停/起/暂停/恢复的 state 变化靠下一轮真实 delta 被看见
        (`_apply` 的 `state_changed`/`dirty_groups`/`view_changed` 三条通路天然覆盖)。
        快照语义收敛为「严格 = 最近一次同步的应用结果」。口径见坑档
        `kb.pit show concurrency-qbapi-store-state`「QbApi 写方法必须同步 store」的 state 特例。
        """
        hashes = [torrent_hashes] if isinstance(torrent_hashes, str) else list(torrent_hashes or [])
        tags_changed = tags_add is not None or tags_remove is not None
        # save_path/tags/category/限速(up_limit/dl_limit)均为视图展示字段(组级共同标签/分类列;
        # 限速列 WebUI 种子列表渲染, view.py 派生口径未排除二者): 写操作后视图需重建。
        # 置脏只能发生在本写路径: 命令写后 qB 增量回流同值被 apply_delta 的 cur==v 短路,
        # 漏置 = 已发布视图的限速列无限期显示旧值(issue 26-11-07-0527 #4)。
        touches_view = (
            save_path is not None or tags_changed or category is not None or up_limit is not None or
            dl_limit is not None
        )
        if touches_view:
            self.view_changed = True
        for h in hashes:
            torrent = self.by_hash.get(h)
            if torrent is None:
                continue
            if tags_changed:
                # 自有打标会改变组内冲突判定, 登记组级脏标记(下轮 qB 增量不会重报同样值)
                key = self.member_to_key.get(h)
                if key is not None:
                    self.dirty_groups.add(key)
            if tags_add is not None:
                current = set(torrent.tags_set)
                merged = current | set(tags_add)
                if merged != current:  # 幂等写不加标签: 不登记自写(qB 也不会报告变化, 登记必成残留)
                    torrent.tags = ",".join(sorted(merged))
                    torrent._tags_set = None
                    self.self_caused_fields.setdefault(h, {})["tags"] = sorted(torrent.tags_set)
            if tags_remove is not None:
                current = set(torrent.tags_set)
                remain = current - set(tags_remove)
                if remain != current:
                    torrent.tags = ",".join(sorted(remain))
                    torrent._tags_set = None
                    self.self_caused_fields.setdefault(h, {})["tags"] = sorted(torrent.tags_set)
            if category is not None:
                if torrent.category != category:  # 同值写不登记(同上)
                    torrent.category = category
                    self.self_caused_fields.setdefault(h, {})["category"] = category
            if up_limit is not None:
                torrent.up_limit = up_limit
            if dl_limit is not None:
                torrent.dl_limit = dl_limit
            if save_path is not None:
                torrent.save_path = save_path

    def apply_tag_removal(self, tags: List[str]) -> None:
        """torrents_delete_tags 后从所有记录移除已删除标签(定义删除 = 所有种子移除)"""
        tags = set(tags or [])
        if not tags:
            return
        for torrent in self.by_hash.values():
            cur = torrent.tags_set
            removed = cur & tags
            if removed:
                torrent.tags = ",".join(sorted(cur - removed))
                torrent._tags_set = None
                self.view_changed = True  # 组级共同标签列随标签定义删除而变化
                key = self.member_to_key.get(torrent.hash)
                if key is not None:
                    self.dirty_groups.add(key)

    def remove_torrent(self, hash: str) -> None:
        """种子删除后立即从快照移除, 并登记待报 removed(供下轮 added/removed 语义)"""
        if self.by_hash.pop(hash, None) is not None:
            self._pending_removed.add(hash)
            self.own_writes.pop(hash, None)  # 自有写登记清理单点(S2): 种子已删, 不再有意义

    def restore_torrent(self, record: TorrentRecord) -> None:
        """跳检重加后恢复删除前记录(tracker_conf/惰性缓存保留); 幂等

        remove_torrent 会登记待报 removed; 此处撤销登记 —— 否则重加的同 hash 种子下轮
        被误判为"已删除"(多余的组内缺文件扫描与 on_torrent_deleted 事件)。
        """
        self.by_hash[record.hash] = record
        self._pending_removed.discard(record.hash)
