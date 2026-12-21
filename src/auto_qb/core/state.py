"""状态持久化服务: state.json 读写的单点(plan kernel-module-refactor P0 从 RuleEngineMixin 迁出)

能力服务不是模块(plan §3.1): 无生命周期、无启用开关, 内核与模块共同消费 —— 规则执行历史、
跳检冷却、备份元数据、字段变化基线都落在这份 dict 上。调用面经 ctx.state.* 直达本服务
(QbManager 同名属性按处置 D1 永久委托到 ctx, ctx 为单一真相); 旧名兼容层已随别名层
处置 W3 整体退役(2026-10-01, 守阵 tests/test_qbmanager_alias_freeze.py)。

!单一写线程约束不变(kb.pit show concurrency-f5b830e6e9): save / maybe_flush / record_execution
只在主循环线程调用; 服务自身无锁、无线程, 不引入绕开该假设的并发代码(黄金法则 5)。
"""
import json
import logging
import os
from datetime import date, datetime, timedelta
from typing import Any, Callable, Iterable, List, Optional, Tuple

from ..infra import utils
from ..infra.clock import Clock, SYSTEM_CLOCK
from ..infra.versioning import CURRENT_VERSIONS, migrate
from .state_store import ShardedStateStore
from ..torrents import TorrentStore
from ..torrents.store import TransitionalSkipCounts

logger = logging.getLogger(__name__)

# 哨兵: 状态文件"存在但内容不可用"(与"文件不存在"区分 —— 后者是首启, 属正常, 不该告警)
_CORRUPT = object()

# exec_history 键面清理(issue A-03: rule:hash 键从不清, 种子已删/规则已禁的记录永久残留):
# - 日期淘汰: 早于 _EXEC_HISTORY_KEEP_DAYS 天的记录删除 —— 同日窗口(daily/hourly)的活跃键
#   永不受影响; 代价是超过保留期的 execute_once: once 去重与超长 cooldown 失效(可接受:
#   执行历史是去重辅助不是审计日志, 实际配置的 cooldown 均为小时~天级)。
# - 存量上限: 仍超出 _EXEC_HISTORY_MAX_ENTRIES 时按 ts 淘汰最旧的**非当日**记录 ——
#   当日记录一律保留(守「活跃键不被误清」); 单日键数天然有界(种子数 x 规则数), 淘汰后
#   规模上界 = 上限 + 单日活动量。
# 固定常量而非配置键: 数据保留期不是行为开关, 不值得为它开配置面。
_EXEC_HISTORY_KEEP_DAYS = 30
_EXEC_HISTORY_MAX_ENTRIES = 2000

# per-run trace 键面(W4, plan 26-11-01-0106 D5): state["rule_traces"]["{规则名}:{hash}"] = [条目...]
# 维度 = (规则 × 种子 hash), 定位「这条规则这次为什么没跑/跑了什么」的排障辅助, **无去重语义**
# —— 与 exec_history(去重依据)同键口径但互不迁移, 新键面不碰既有数据。固定常量而非配置键
# (数据保留期不是行为开关, 与上面 _EXEC_HISTORY_* 同判):
# - 每维度环形 _TRACE_KEEP_PER_DIM 条(计划拍板 3–5, 取上界 5: 单条已截断, 总量另有硬上限兜底);
# - 保留期 _TRACE_KEEP_DAYS 天: trace 的排障现场价值短, 远短于 exec_history 的 30 天;
# - 全键面总条目上限 _TRACE_MAX_ENTRIES 与单条序列化体积上限 _TRACE_ENTRY_MAX_BYTES 相乘
#   给出体积硬上界(plan W4 验收2的 1 MiB 红线): 300 x 2 KiB = 600 KiB 字节, 留 JSON 缩进
#   与键名开销余量; trace 无去重语义, 总量逐出当日记录也参与(见 _prune_rule_traces)。
_TRACE_KEEP_PER_DIM = 5
_TRACE_KEEP_DAYS = 7
_TRACE_MAX_ENTRIES = 300
_TRACE_ENTRY_MAX_BYTES = 2048


def migrate_skip_count_keys(raw: dict) -> dict:
    """transitional_missing_skips 键面一次性迁移: 旧编码串 -> 组短号

    已是 32 位小写 hex 的键原样保留(二次加载幂等, 计数不丢); 旧键经 decode_group_key
    还原元组后取 group_key_fingerprint; 无法解码的条目丢弃并记 WARNING。两个旧键撞到同一
    短号时取较大计数, 保守延续容忍次数。
    """
    out: dict = {}
    for old_key, count in raw.items():
        if utils.is_group_short_key(old_key):
            key = old_key
        else:
            try:
                key = utils.group_key_fingerprint(utils.decode_group_key(old_key))
            except (ValueError, TypeError, LookupError):
                logger.warning("丢弃无法迁移的 transitional_missing_skips 键: %r", old_key)
                continue
        if key in out:
            out[key] = max(out[key], count)
        else:
            out[key] = count
    return out


def _evict_oldest(items: Iterable[Tuple[str, dict]],
                  overflow: int,
                  today_iso: str,
                  keep_today: bool = True) -> List[Tuple[str, dict]]:
    """上限逐出的排序口径单点(exec_history 与 rule_traces 共用): 按 ts 升序挑最旧淘汰,
    非当日记录优先 —— 「当日活跃键不被误清」由 keep_today 声明: exec_history 的去重活跃键
    一律保留(当日全保); rule_traces 无去重语义, 当日也参与逐出以硬保证体积上界。
    返回 (标识, 记录) 对列表, 容器删除由调用方按各自形状执行(dict 整键删 / 维度列表过滤)。
    """
    ordered = sorted((kv for kv in items if kv[1].get("date") != today_iso), key=lambda kv: kv[1].get("ts", 0))
    evict = ordered[:overflow]
    if not keep_today and len(evict) < overflow:
        todays = sorted((kv for kv in items if kv[1].get("date") == today_iso), key=lambda kv: kv[1].get("ts", 0))
        evict = evict + todays[:overflow - len(evict)]
    return evict


class _DirtyDictMixin:
    """dict 就地写后调用 self._on_mutate() 标脏所属片。

    绑定对象(field_snapshots / transitional_missing_skips)与外部模块共享同一身份, 外部就地改
    无法改走显式 API —— 在 mutating 方法上包一层 mark_dirty 使这类写也能被脏跟踪捕获。只标内存
    记账, 不写盘(黄金法则 5)。读方法(get/__getitem__/items...)不标脏。
    """
    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self._on_mutate()

    def __delitem__(self, key):
        super().__delitem__(key)
        self._on_mutate()

    def clear(self):
        super().clear()
        self._on_mutate()

    def pop(self, *args):
        result = super().pop(*args)
        self._on_mutate()
        return result

    def popitem(self):
        result = super().popitem()
        self._on_mutate()
        return result

    def setdefault(self, key, default=None):
        result = super().setdefault(key, default)
        self._on_mutate()
        return result

    def update(self, *args, **kwargs):
        super().update(*args, **kwargs)
        self._on_mutate()


class _DirtyFieldSnapshots(_DirtyDictMixin, dict):
    """带脏标记的 field_snapshots(dict 子类, 身份与 state 载荷/store 字段同一对象)"""
    def __init__(self, mark_dirty: Callable[[], None], *args, **kwargs):
        self._mark_dirty = mark_dirty
        super().__init__(*args, **kwargs)

    def _on_mutate(self) -> None:
        self._mark_dirty()


class _DirtyTransitionalSkipCounts(_DirtyDictMixin, TransitionalSkipCounts):
    """带脏标记的 TransitionalSkipCounts(键翻译逻辑继承父类, 写后标 misc 片脏)"""
    def __init__(self, mark_dirty: Callable[[], None], *args, **kwargs):
        self._mark_dirty = mark_dirty
        super().__init__(*args, **kwargs)

    def _on_mutate(self) -> None:
        self._mark_dirty()


def prune_day_keys(d: dict, today: date, keep_days: int, date_of: Callable[[str, dict], str]) -> None:
    """state 日键按日期淘汰的单点(仅主循环线程调用; 幂等)

    同一「state dict 按日期淘汰日键」约定在此收敛(issue 26-10-11-0207 R10): 早于保留窗
    (today - keep_days)的条目原地删除。date_of(key, value) 返回该条目的日期字符串(ISO
    形态) —— 日期存于键(speed_curve 日键)、值字段(exec_history["date"])或值本身
    (skip_check_day)三种形态由调用点声明; 「只留当日」= keep_days=0 的特例(当日及以后
    保留, 实际写入只产生当日日期)。调用方仍需自带 state.setdefault 取 dict —— 本函数只
    负责淘汰, 不负责键面创建。
    """
    cutoff = (today - timedelta(days=keep_days)).isoformat()
    for k in [k for k, v in d.items() if date_of(k, v) < cutoff]:
        del d[k]


class StateService:
    """状态持久化对外唯一门面(plan 26-12-20-2343 期二): load/save/物化委托 ShardedStateStore。

    外部见到的仍是同一份「运行期真相 dict」(QbManager.state → self.data), 但落盘格式、分片
    拓扑、manifest/generation、脏判定与损坏回退全部封在 core/state_store.py。门面只做三件事:
    1) 持有 store 并把 data/migration_desc/pending_recovery_write 作为委托属性暴露(保持既有
    调用面与测试形状不变); 2) 对外提供显式读写 API(get/set/setdefault/pop/mutate/mark_dirty),
    所有写点经它标脏; 3) 门面自身的历史/字段基线/bind 写点也改走显式 API。

    单一写线程约束不变(kb.pit show concurrency-f5b830e6e9): 本服务与 store 都无锁无线程。
    """
    def __init__(self, state_file: str, clock: Clock = SYSTEM_CLOCK) -> None:
        self.state_file = state_file
        # 唯一存储后端: 分片引擎。load/save/物化/孤儿清理全委托它, 本类不再直接碰 state.json。
        self._store = ShardedStateStore(state_file)
        # 周期落盘时钟(clock.py D8 构造期注入制): 默认 SYSTEM_CLOCK 向后兼容; qbmanager 透传
        # 自己的 _clock, 使 flush_dirty 守闸与 next_flush_at 同源(假钟场景不拿真钟 now 比假钟到期点)。
        self._clock = clock
        # 周期落盘到期点: run() 加载状态后重置为首个到期点(manager._next_state_flush_at 委托)
        self.next_flush_at: float = 0.0

    # ---------- 委托属性: 保持既有调用面(`ctx.state.data` / `.migration_desc` / 挂起标志) ----------

    @property
    def data(self) -> dict:
        """落盘载荷即运行期真相(与 store.data 同一对象; 整体替换发生在 load, 见调用方)"""
        return self._store.data

    @data.setter
    def data(self, value: dict) -> None:
        """整体替换内存态(仅启动加载/QbManager.state setter 用): 换对象即全片脏。"""
        self._store.data = value
        self._store.mark_all_dirty()

    @property
    def migration_desc(self) -> str:
        """最近一次 load 发生的 schema 迁移描述(委托 store)"""
        return self._store.migration_desc

    @migration_desc.setter
    def migration_desc(self, value: str) -> None:
        self._store.migration_desc = value

    @property
    def pending_recovery_write(self) -> Optional[dict]:
        """损坏恢复写回挂起(委托 store; 语义见 state_store.ShardedStateStore 类 docstring)"""
        return self._store.pending_recovery_write

    @pending_recovery_write.setter
    def pending_recovery_write(self, value: Optional[dict]) -> None:
        self._store.pending_recovery_write = value

    # ---------- 对外显式读写 API(全部走 store, 写口标脏) ----------

    def get(self, key: str, default: Any = None) -> Any:
        return self._store.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._store.set(key, value)

    def setdefault(self, key: str, default: Any = None) -> Any:
        return self._store.setdefault(key, default)

    def pop(self, key: str, *args: Any) -> Any:
        return self._store.pop(key, *args)

    def mutate(self, key: str, fn: Callable, default_factory: Any = None) -> Any:
        return self._store.mutate(key, fn, default_factory)

    def pop_from(self, key: str, subkey: str, default: Any = None) -> Any:
        """弹出顶层键容器内子键(有实际删除才标脏), 供嵌套删除写点走显式 API"""
        return self._store.pop_from(key, subkey, default)

    def mark_dirty(self, key: str) -> None:
        """标记顶层键所属片脏(共享对象就地写后调用)"""
        self._store.mark_key_dirty(key)

    # ---------- 加载 / 迁移 ----------

    def load(self) -> dict:
        """加载状态(委托 store): 按 store.sharded 模式分流 —— 分片路径 or 存量单文件路径。

        - 已分片(物化后 sharded=True, 或磁盘已有 manifest/.pre-shard): store.load() —— 逐片
          指纹校验, 坏片只退该片 .bak, manifest 坏退 .bak 再扫描重建; 恢复内容只挂
          pending_recovery_write, 物化在持锁后的 materialize_migration(未持锁不写盘)。
        - 未分片(未物化, 存量 state.json): store.legacy_load() —— 单文件损坏→.bak 恢复挂起 +
          v1→v5 门闩, 语义逐字继承; 一次性拆片落盘延迟到持锁后物化(D3 不双写), 故立
          pending_legacy_migration 标志。
        - 都没有: 首启静默返回 {}。

        SchemaVersionError(超前版本)从 store 直接放出去 fail-fast —— 不算损坏, 不回退备份。
        """
        if self._store.sharded or self._store.has_shards():
            self._store.sharded = True
            return self._store.load()
        data = self._store.legacy_load()
        self._store.pending_legacy_migration = bool(
            os.path.exists(self.state_file) or os.path.exists(self.state_file + utils.BACKUP_SUFFIX)
        )
        return data

    def _read_backup_dict(self) -> Tuple[dict, str]:
        """备份读法契约(给 infra 恢复链单点, issue 26-10-11-0240): (dict, None)=可用 /
        (None, 原因)=不可用 —— 与 hr `HrSiteStore.read_backup` 同形状, 解析口径
        (_CORRUPT 三态)封在本方法内。

        注意本方法**不做** schema 迁移: 迁移统一在 load() 拿到可用内容后过链(与主文件同口径),
        fail-fast 的 SchemaVersionError 因此照常放出去 —— 备份里也是同一个新版本时, 静默
        "回退"没有意义。
        """
        bak = self._read_state_file(self.state_file + utils.BACKUP_SUFFIX)
        if isinstance(bak, dict):
            return bak, None
        return None, "没有备份文件" if bak is None else "备份内容不可用"

    def _read_state_file(self, path: str) -> Any:
        """读单个状态文件: dict(可用) / None(不存在) / _CORRUPT(存在但内容不是合法 dict)

        None 与 _CORRUPT 必须分开: 前者是首启(静默开始), 后者是损坏(要告警 + 回退备份),
        混为一谈正是"损坏时静默清空"的根因。UnicodeDecodeError 同样算损坏 —— 位翻转可能
        先坏掉编码而不是 JSON 语法。OSError(权限等)不在此吞: 那不是内容问题, 静默会掩盖
        真正的运行环境故障。
        """
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return None
        except (json.JSONDecodeError, UnicodeDecodeError):
            return _CORRUPT
        return data if isinstance(data, dict) else _CORRUPT

    def _migrate_state_dict(self, data: dict) -> dict:
        """加载出的状态过 schema 升级链; 迁移描述记入 migration_desc(供物化点与测试)

        空 dict(首启 / 非 dict JSON 兜底)直接原样返回: 无内容可迁移, 若走链会被盖章成
        "已迁移", 诱发首启无意义落盘, 也破坏"首启静默返回 {}"语义。
        """
        if not data:
            return data
        data, desc = migrate("state", data)
        if desc:
            self.migration_desc = desc
            logger.debug(f"state.json schema 已迁移 {desc}(内存生效)")
        return data

    def _state_write_payload(self, data: dict) -> dict:
        """落盘载荷: 顶部盖 schema_version 章(不改内存真相) —— save / _write_back_recovered 共用"""
        return {**data, "schema_version": CURRENT_VERSIONS["state"]}

    def _write_back_recovered(self, data: dict) -> bool:
        """把从备份恢复出的状态写回主文件(**不带** keep_backup: 免得把损坏内容复制成新的 .bak)

        调用点 = materialize_migration(持锁后的启动物化点, issue 26-11-07-0527); 返回写回是否
        成功 —— 失败只告警、返回 False、不抛: 内存里已是恢复出的状态, 下次正常落盘同样能修好
        主文件, 调用方据返回值保持挂起(期间 save 的 keep_backup=False 继续保护 .bak)。
        写回载荷盖 schema_version 章(备份与主文件同版本, 盖章让恢复出的文件即刻带上版本标记)。
        """
        try:
            utils.atomic_write(
                self.state_file, lambda f: json.dump(self._state_write_payload(data), f, ensure_ascii=False, indent=2)
            )
            return True
        except OSError as e:
            logger.warning(f"把备份状态写回 {self.state_file} 失败(不阻断启动, 下次落盘会再试): {e}")
            return False

    def cleanup_orphan_tmp(self) -> None:
        """孤儿清理(委托 store): 清分片目录不被 manifest 引用的孤儿片与 tmp。

        兼容保留旧单文件形状 `<state_file>.<随机>.tmp` 的清理 —— 存量升级/崩溃残留的老 tmp
        仍要收掉, 但分片是主路径。判据 = 持锁后才清(见 QbManager.__init__ 调用点)。
        """
        self._store.cleanup_orphans()
        directory = os.path.dirname(os.path.abspath(self.state_file))
        prefix = os.path.basename(self.state_file) + "."
        suffix = utils.TMP_SUFFIX
        try:
            names = os.listdir(directory)
        except OSError as e:
            logger.warning(f"无法列出状态目录(跳过孤儿临时文件清理): {directory} - {e}")
            return
        removed = 0
        for name in names:
            if not (name.startswith(prefix) and name.endswith(suffix)) or len(name) <= len(prefix) + len(suffix):
                continue
            try:
                os.remove(os.path.join(directory, name))
                removed += 1
            except OSError as e:
                logger.warning(f"删除孤儿临时文件失败(跳过): {name} - {e}")
        if removed:
            logger.info(f"清理 {removed} 个孤儿临时文件: {prefix}*{suffix}")

    # ---------- 落盘(委托 store: 只写脏片 + manifest 最后原子替换) ----------

    def save(self) -> None:
        """落盘(委托 store, 按模式分流): 分片态只写脏片 + 最后原子替换 manifest; 未物化态
        仍写存量单文件(原子写 + .bak), 保持 cli fuse_release 等物化点之前的无锁写盘面语义。

        损坏恢复挂起期间(pending_recovery_write 非空)以 keep_backup=False 自愈: 不把损坏现场
        复制成好备份。分片态无脏片 + 无挂起 = no-op(D10 底座)。
        """
        if self._store.sharded:
            self._store.save()
        else:
            self._store.legacy_save()

    def materialize_migration(self, dry_run: bool) -> None:
        """持锁后物化挂起(委托 store, 按模式分流): 存量单文件拆片 + 损坏恢复写回 + schema 迁移。

        未物化态走 store.materialize_legacy(legacy 写回 + 版本章 save 后一次性拆片, 切分片态);
        分片态走 store.materialize_migration(逐片恢复写回 + 迁移)。dry-run 全程不落盘, 挂起保持。
        幂等: 迁移链重放同一条链(黄金法则 1), 恢复写回落盘前崩溃则下次启动重走 .bak 恢复链。
        """
        if self._store.sharded:
            self._store.materialize_migration(dry_run)
        else:
            self._store.materialize_legacy(dry_run)

    def maybe_flush(self, now: float, interval: float) -> None:
        """周期落盘(仅主循环线程调用): 把非优雅终止的状态丢失窗口压到 state_save_interval 以内

        save 原本仅优雅退出可达 —— taskkill /F / 原生崩溃 / 断电不产生 Python 异常,
        run() 的 finally 永不执行, 整个运行期的执行历史与去重记录全丢(issue 26-09-21-1347)。
        主循环每轮到期检查一次: 间隔读 state_save_interval(0 = 关闭, 回到仅退出落盘的旧行为;
        配置端下限 30s 防误配置写放大), 状态真实变更频率为小时~天级, 分钟级小文件写盘的
        写放大可忽略(生产实测 state.json ~37KB)。
        !interval 由调用方每调用现读传入(热重载 L0 语义: 改间隔即刻生效), 服务自身不持配置。
        刻意不做写点级 dirty 插桩: state 写点散在多个模块/动作文件, 逐点插桩必漏,
        周期兜底对未来新增写点同样生效。单一写线程约束不变 —— 本方法只在主循环线程跑。
        D10: 到期后只交 flush_dirty(ignore_interval=True) —— 闸已在此判过, 不再二次判;
        分片态无脏片时 store.save() 自身 no-op(「非脏 + 破间隔」不重写 manifest/D10)。
        """
        if interval <= 0:
            return
        if now >= self.next_flush_at:
            self.flush_dirty(ignore_interval=True)
            self.next_flush_at = now + interval

    def flush_dirty(self, ignore_interval: bool = False) -> None:
        """显式只写脏片(分片态 store.save 只提交脏片 + 最后原子替换 manifest; legacy 态写单文件)

        ignore_interval=False 守周期闸(未到期 no-op); True 忽略间隔立即写 —— 周期回调
        (maybe_flush 已判过闸)、危险动作屏障与人工强制 flush 走 True。非脏时 store.save()
        自身 no-op, 故本方法不会因「破间隔」重写全量(D10)。仅主循环线程调用。
        """
        if not ignore_interval and self._clock.now() < self.next_flush_at:
            return
        self.save()

    def flush_all(self) -> None:
        """全量 + fsync(优雅退出 / 人工触发): 标记全片脏后走 save, 5 片与 manifest 全量重写。

        atomic_write 内含 f.flush + os.fsync + os.replace(共享 _replace_retry), 「全量」指
        拓扑上的所有片而非绕过原子写。未物化 legacy 态退化为单文件全量写, 与退出路径既有
        语义一致。仅主循环线程调用。
        """
        self._store.mark_all_dirty()
        self.save()

    def barrier(self, shard: str) -> None:
        """危险动作前落盘屏障: 强制提交目标片(及其余脏片), 不看周期间隔(D10)。

        用于 skip_check_backup 写入后删种前(misc 片)、relocate 相位切换下发 setLocation 前
        (relocate 片): 强杀跳过 finally 时凭据已落盘, 不因周期未到而丢。目标片标脏后复用
        flush_dirty(ignore_interval=True), 分片态只写脏片, 不重写全量。仅主循环线程调用。
        """
        self._store.mark_dirty(shard)
        self.flush_dirty(ignore_interval=True)

    # ---------- 执行历史(规则去重依据) ----------

    def record_execution(self, rule_name: str, hash: str) -> None:
        """记录规则执行历史(execute_once/cooldown 去重依据); 仅主循环线程调用, 线程安全

        写入时顺带清理键面(对齐 ops_mod skip_check_day 的执行路径清理先例, issue A-03):
        日期淘汰 + 存量上限, 见模块头 _EXEC_HISTORY_* 常量注释。幂等: 重复执行清理结果一致。
        """
        now = datetime.now()
        history = self.setdefault("exec_history", {})
        self._prune_exec_history(history, now.date())
        history[f"{rule_name}:{hash}"] = {
            "ts": now.timestamp(),
            "date": now.date().isoformat(),
            "hour": now.hour,
        }

    def _prune_exec_history(self, history: dict, today: date) -> None:
        """exec_history 键面清理: 早于保留期的记录(prune_day_keys 单点) + 超上限时最旧的非当日记录(仅主循环线程)

        上限逐出的排序口径走 _evict_oldest 单点(与 rule_traces 共用; keep_today=True =
        当日记录一律保留, 守去重活跃键 —— 语义与重构前逐位一致)。
        """
        prune_day_keys(history, today, _EXEC_HISTORY_KEEP_DAYS, lambda k, v: v.get("date", ""))
        overflow = len(history) - _EXEC_HISTORY_MAX_ENTRIES
        if overflow > 0:
            for k, _ in _evict_oldest(list(history.items()), overflow, today.isoformat(), keep_today=True):
                del history[k]

    def get_exec_record(self, rule_name: str, hash: str) -> Optional[dict]:
        return self.get("exec_history", {}).get(f"{rule_name}:{hash}")

    # ---------- per-run trace(规则排障, W4) ----------

    def record_rule_trace(self, rule_name: str, hash: str, entry: dict) -> None:
        """记录一次规则运行的 trace(per-run, 维度 = 规则名:hash; 仅主循环线程调用)

        内容由调用方(Rule.process, rules/base.py)装配: verdict 结论 + 条件求值明细(已逐字段
        截断) + 动作步结果 + retry/断点信号; ts/date 由本方法补齐(环形/逐出的排序字段, 与
        exec_history 同口径)。幂等: 一次 process 调用恰好一条; 重复运行只是各追加一条并按
        环形/上限逐出, 不产生重复副作用。写入发生在单一写线程内, 落盘语义随 state_save_interval。
        """
        now = datetime.now()
        item = {**entry, "ts": now.timestamp(), "date": now.date().isoformat()}
        # 单条体积兜底: 调用方已逐字段截断, 这里对整条序列化**字节量**兜底(中文经 UTF-8
        # 膨胀, 字节口径才对得上磁盘占用); 超限降级为截断存根(保留 verdict 与排序字段) ——
        # 排障明细价值让位于 1 MiB 红线(plan W4 验收2, 红线是硬保证不是软目标)。
        if len(json.dumps(item, ensure_ascii=False, default=str).encode("utf-8")) > _TRACE_ENTRY_MAX_BYTES:
            item = {
                "ts": item["ts"],
                "date": item["date"],
                "verdict": str(entry.get("verdict", "")),
                "truncated": True,
            }
        traces = self.setdefault("rule_traces", {})
        dim = traces.setdefault(f"{rule_name}:{hash}", [])
        dim.append(item)
        if len(dim) > _TRACE_KEEP_PER_DIM:
            del dim[:len(dim) - _TRACE_KEEP_PER_DIM]
        self._prune_rule_traces(traces, now.date())

    def _prune_rule_traces(self, traces: dict, today: date) -> None:
        """rule_traces 键面清理(_prune_exec_history 同款机制: 保留期 + 上限逐出; 仅主循环线程, 幂等)

        - 日期淘汰: 维度最新条目早于保留期整维删除(prune_day_keys 单点复用 —— 维度内条目
          按运行时间紧密成簇, 以最新条目定维龄; 零条目维度立即删除);
        - 环形: 每维度只留最近 _TRACE_KEEP_PER_DIM 条(写入侧已裁, 此处兜底);
        - 总量上限: 超出 _TRACE_MAX_ENTRIES 按 _evict_oldest 淘汰 —— trace 无去重语义,
          当日记录也参与逐出(keep_today=False), 与单条体积上限相乘即 1 MiB 硬上界。
        """
        prune_day_keys(traces, today, _TRACE_KEEP_DAYS, lambda k, v: v[-1].get("date", "") if v else "")
        for dim in traces.values():
            if len(dim) > _TRACE_KEEP_PER_DIM:
                del dim[:len(dim) - _TRACE_KEEP_PER_DIM]
        overflow = sum(len(v) for v in traces.values()) - _TRACE_MAX_ENTRIES
        if overflow > 0:
            evict_ids = {
                id(e)
                for _, e in _evict_oldest(
                    [(k, e) for k, v in traces.items() for e in v], overflow, today.isoformat(), keep_today=False
                )
            }
            for k in traces:
                traces[k] = [e for e in traces[k] if id(e) not in evict_ids]
            for k in [k for k, v in traces.items() if not v]:
                del traces[k]

    # ---------- 字段变化基线 ----------

    def bind_field_snapshots(self, store: TorrentStore) -> None:
        """把 store.field_snapshots 绑定到 state 顶层键(同一对象)

        store 的 update_field_snapshots 原地更新该 dict —— 原地改即落盘内容, 不需要
        每次落盘前回拷。期二(plan 26-12-20-2343): 该共享对象包一层脏标记(_DirtyFieldSnapshots),
        外部就地写 clear/del/赋值 都标脏所属片, 无指纹比对也能被脏跟踪捕获。每次 self.data 被
        整体替换(启动加载)后必须重新绑定。
        """
        snapshots = self.get("field_snapshots")
        if not isinstance(snapshots, _DirtyFieldSnapshots):
            snapshots = _DirtyFieldSnapshots(lambda: self.mark_dirty("field_snapshots"), snapshots or {})
            self.set("field_snapshots", snapshots)
        store.field_snapshots = snapshots

    def bind_transitional_missing_skips(self, store: TorrentStore) -> None:
        """把 store.transitional_missing_skips 绑定到 state 顶层键(同一对象; issue 26-11-07-0527 条目4)

        过渡态连续计数并入持久化(黄金法则 3): 重启不再清零 —— 否则重启落在 qB 改名窗口
        附近后计数清零, 真实缺失组要多容忍最多 TRANSITIONAL_SKIP_LIMIT 次触发才被暂停+
        打 MISSING。形态: state["transitional_missing_skips"] 与 store 同字段是**同一个**
        TransitionalSkipCounts(与 field_snapshots 同款); 其内部存储即持久化键面(组短号,
        见该类 docstring), json 落盘零转换。加载时旧编码串键一次性迁移为短号, 已迁移的短号键
        原样保留 —— 二次加载幂等, 不丢计数。期二起该共享对象包脏标记(_DirtyTransitionalSkipCounts),
        外部原地写 get/set/pop/clear 都标 misc 片脏。
        老 state 文件缺键: setdefault 物化空表 —— 补键非破坏性, 按 versioning 纪律不走
        schema 版本链(不为补字段造版本; 与 rule_traces / auto_categories / speed_limit_curve
        等顶层键同口径)。每次 self.data 被整体替换(__init__/run() 双入口加载, 见
        _reload_state)后必须重新绑定; 热重载 L2 不重读磁盘 state(rules_mod.rebuild_runtime),
        运行期清空(reset_runtime)经同一对象落盘, 口径一致。
        """
        raw = self.get("transitional_missing_skips")
        if isinstance(raw, _DirtyTransitionalSkipCounts):
            wrapped = raw  # 已绑定(热重载不清空 state 时保持身份与标脏通道)
        else:
            wrapped = _DirtyTransitionalSkipCounts(
                lambda: self.mark_dirty("transitional_missing_skips"), migrate_skip_count_keys(raw or {})
            )
            self.set("transitional_missing_skips", wrapped)  # 同一对象落回载荷: 运行期原地改即落盘内容
        store.transitional_missing_skips = wrapped


__all__ = ["StateService", "prune_day_keys"]
