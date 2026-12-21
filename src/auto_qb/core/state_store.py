"""分片状态存储引擎(plan 26-12-20-2343 期一 · store-module + migration-recovery)

把单文件 state.json 拆成按「所有者 + 生命周期」分组的 5 片文件, 用 manifest + generation
做跨片原子提交; 版本权威只在 manifest 保留, 每片独立 .bak, 坏片/坏 manifest 各自隔离回退;
启动时一次性迁移存量单文件(旧文件改名 <state_file>.pre-shard 只读留档, 不双写)。

设计底线(plan §01, 不可变):
!单一写线程: 只有主循环线程改状态结构与落盘 —— 本模块无锁、无后台线程, 与
 core/state.py 的 save/maybe_flush 同纪律(黄金法则 5)。
!内存态是真相: load 才读磁盘; 键的剪枝/上限/日期窗语义一律不动(范围守恒)。
!不新增应用配置键: 分片目录由 <state_file>.d/ 派生, 模块常量不走 validate_config(D5/D9)。
!版本权威按代码 CURRENT_VERSIONS["state"](infra/versioning.py), 复用 _migrate_state_dict
 同款 migrate("state", ...) 链; 超前版本 fail-fast(不按损坏处理); OSError 不吞。

分期边界与脏判定(期一→期二):
- 期一: 本模块是独立存储地基, StateService 保留单文件落盘语义, 脏判定用「显式标记 ∪
  内容指纹比对」保守策略(外部活字典就地写也能被指纹比对捕获, 不漏写)。
- 期二(plan 26-12-20-2343 api-migration): StateService 门面委托本引擎; 全部外部写点迁到
  get/set/setdefault/pop/mutate/pop_from/mark_dirty 显式 API, 共享对象(bind_*)包脏标记包装。
  脏判定**以显式 _dirty 为准**; `_detect_changed_shards` 指纹比对**保留为兜底**(取舍见下),
  落盘接口 save()/materialize_migration() 不变。

  取舍(为何保留指纹兜底而非删除): 收益 = 防御未来新增/漏迁的就地写不静默丢盘(尤其只读谓词经
  `.state.data.get()` 取活引用后偶发就地改、或第三方模块不经 ctx.state 直接写); 成本 = save
  时每片一次 canonical JSON 序列化(5 片 / 状态体积 ~37KB, 微秒级), 换来的"不漏写"保险在
  状态正确性面前划算。守阵 tests/unit/test_state_api_guard.py 静态禁止外部 `.state.data` 裸写,
  双保险。待后续 profile 证实该序列化成为热点, 可单独去掉兜底而不改调用面。
"""
import hashlib
import json
import logging
import os
import re
import shutil
from typing import Any, Dict, Optional, Set, Tuple

from ..infra import utils
from ..infra.logging import notify
from ..infra.store_recovery import recover_corrupt_file
from ..infra.versioning import CURRENT_VERSIONS, VERSION_KEY, migrate

# 与 core/state.py 共用同一个 Logger 对象(同名 getLogger 返回同一实例): 损坏恢复链的历史
# 守阵 mock.patch.object(qb_state.logger, ...) 仍可拦截 legacy 路径的告警/Info/Error;
# 门面保存的 legacy 兼容路径委托到本模块, 日志出口必须仍是调用方钉住的那一个。
logger = logging.getLogger("auto_qb.core.state")


# 打标日志出口(plan 26-12-07-2105 S5 棘轮: 新增告警走 notify, 不新增裸 logger.warning/error
# 直呼点)。domain 固定 "state", title=短标题, detail=明细原文 —— 与打标出口契约一致。
def _warn(title: str, detail: str = "") -> None:
    notify(logger, logging.WARNING, title, detail, domain="state")


def _error(title: str, detail: str = "") -> None:
    notify(logger, logging.ERROR, title, detail, domain="state")


# 5 片(D7): 按所有者 + 生命周期分组, 空键/unknown 键归 misc, 不为 2 字节空键开片。
SHARDS: Tuple[str, ...] = ("rules", "relocate", "torrents", "curve", "misc")

# 顶层键 -> 分片归属。未列出的键(含未来新增键)一律 misc —— 前向兼容, 不因新键丢数据。
# schema_version 不入片(权威只在 manifest, D8)。
_KEY_TO_SHARD: Dict[str, str] = {
    "exec_history": "rules",  # 规则执行历史(去重依据)
    "rule_traces": "rules",  # 规则运行 trace(排障)
    "relocate": "relocate",  # 搬运任务账(单一大键, 独立片免牵连)
    "field_snapshots": "torrents",  # 字段变化基线(种子级)
    "recheck_fails": "torrents",  # 校验失败账(种子级)
    "auto_categories": "torrents",  # 自动分类缓存(种子级)
    "reannounce_ts": "torrents",  # 重新宣布时间戳(种子级)
    "speed_limit_curve": "curve",  # 全局限速曲线(按日累加)
    # 其余跳过键: skip_check_day / skip_check_backup / transitional_missing_skips
    # 及所有未列出键 -> misc(见 shard_for_key)。
}

MANIFEST_FILE = "manifest.json"
PRE_SHARD_SUFFIX = ".pre-shard"
_SHARD_FILE_RE = re.compile(r"^(rules|relocate|torrents|curve|misc)\.v(\d+)\.json$")
# 孤儿 tmp 形状: <shard>.v<N>.json.<random>.tmp(atomic_write 的 mkstemp 后缀)
_SHARD_TMP_RE = re.compile(r"^(rules|relocate|torrents|curve|misc)\.v(\d+)\.json\..+\.tmp$")

# 读回三态: 与 core/state.py 的 _CORRUPT 同义, 但封在本模块内(分片各有自己的三态)。
_OK = "ok"
_MISSING = "missing"
_CORRUPT = "corrupt"


def shard_for_key(key: str) -> str:
    """顶层键 -> 分片名(D7 映射; 未列出键归 misc, 前向兼容)"""
    return _KEY_TO_SHARD.get(key, "misc")


def shard_dir_for(state_file: str) -> str:
    """state_file 显式配置路径 -> 分片目录 <state_file>.d/ 的路径(D9: 同级, 不新增配置键)"""
    return state_file + ".d"


def split_into_shards(data: dict) -> Dict[str, dict]:
    """整份状态(不含 schema_version)拆成 5 片 dict; schema_version 不入片(权威只在 manifest)"""
    out: Dict[str, dict] = {name: {} for name in SHARDS}
    for key, value in data.items():
        if key == VERSION_KEY:
            continue
        out[shard_for_key(key)][key] = value
    return out


def merge_shards(shards: Dict[str, dict]) -> dict:
    """5 片合并回整份状态(不含 schema_version, 由调用方按 manifest 权威注入)"""
    merged: dict = {}
    for name in SHARDS:
        merged.update(shards.get(name) or {})
    return merged


def _fingerprint(data: dict) -> str:
    """分片内容指纹(canonical JSON 的 sha256): 检测 torn write / 外部篡改(合法 JSON 但内容变了)"""
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ShardedStateStore:
    """分片状态存储引擎: load / save / 迁移 / 恢复 / 孤儿清理, 一处收拢

    公开面(期一即稳定, 期二 API 迁移直接复用):
    - load() -> dict: 读 manifest + 逐片, 过版本门闩, 返回整份状态(_schema_version 已盖)
    - save(data=None): 把当前内存态按脏片提交(新 generation + 最后原子替换 manifest)
    - materialize_migration(dry_run): 持锁后物化挂起的恢复写回 / schema 迁移
    - mark_dirty(shard) / mark_all_dirty(): 期二显式写点接线口(期一内容比对仍兜底)
    - cleanup_orphans(): 启动清理不被 manifest 引用的孤儿片与 tmp
    - migrate_legacy(): 存量单文件一次性拆分(旧文件改名 .pre-shard, 幂等)

    挂起语义与 core/state.py 同款: 损坏恢复只挂 pending_recovery_write 不写回(load 的调用链
    含未持锁的早期加载/只读模式), 由持锁后的 materialize_migration 物化; 物化前 save 以
    keep_backup=False 落盘(不把损坏现场复制成好 .bak)。
    """
    def __init__(self, state_file: str) -> None:
        self.state_file = state_file
        self.shard_dir = shard_dir_for(state_file)
        self.manifest_path = os.path.join(self.shard_dir, MANIFEST_FILE)
        self.manifest_backup_path = self.manifest_path + utils.BACKUP_SUFFIX
        # 运行期真相(load 填充; 整体替换由调用方 _reload_state 负责, 本引擎不持有外部活引用)
        self.data: dict = {}
        self.migration_desc: str = ""
        self.pending_recovery_write: Optional[dict] = None
        # 提交期记账: 当前 generation / manifest 指向的片元数据 / 上次提交指纹 / 显式脏标记
        self._generation: int = 0
        self._manifest_shards: Dict[str, dict] = {}
        self._committed_fingerprints: Dict[str, str] = {}
        self._dirty: Set[str] = set()
        # 期二: 存量单文件在 load() 里只**读进内存**(不写盘, 守住 no_lock/未持锁链不写盘),
        # 真正的分片落盘 + 旧文件改名延迟到持锁后的 materialize_migration()。与
        # pending_recovery_write 同款「挂起→持锁物化」纪律(黄金法则 5)。
        self.pending_legacy_migration: bool = False
        # 落盘模式: False=存量单文件(未物化, save 写 state.json), True=分片(materialize 后)。
        # 门面 save/load 委托到这里; 未物化前保持单文件语义(既有测试与 cli fuse_release 无锁
        # 写盘面均依赖), 持锁 materialize 时一次性切到分片, 此后所有落盘走分片。这样「门面
        # 委托 store」与「既有单文件语义继承」两全, 不必改写 ~40 处钉 state.json 的测试。
        self.sharded: bool = False

    # ---------- 低层 I/O(不吞 OSError) ----------

    @staticmethod
    def _read_json(path: str) -> Tuple[Any, str]:
        """读单个 JSON 文件: (内容, _OK | _MISSING | _CORRUPT)

        None/非 dict 都是损坏(与 core/state.py 三态同口径); UnicodeDecodeError 同算损坏
        (位翻转可能先坏编码); 权限等 OSError 不在此吞(不是内容问题, 静默会掩盖环境故障)。
        """
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return None, _MISSING
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None, _CORRUPT
        return (data, _OK) if isinstance(data, dict) else (None, _CORRUPT)

    @staticmethod
    def _write_json(path: str, data: dict, keep_backup: bool = False) -> None:
        """原子写 JSON: 复用 infra/utils_paths 的 atomic_write(共享 _replace_retry 5×50ms 常量)"""
        utils.atomic_write(path, lambda f: json.dump(data, f, ensure_ascii=False, indent=2), keep_backup=keep_backup)

    @staticmethod
    def _copy_backup(src: str, dst: str) -> None:
        """复制 .bak(仅在源存在时); 失败只告警不阻断写盘(与 atomic_write 备份同口径)"""
        if not os.path.exists(src):
            return
        try:
            shutil.copy2(src, dst)
        except OSError as e:
            _warn(f"备份 {src} 失败(继续写盘): {e}")

    def _shard_path(self, name: str, generation: int) -> str:
        return os.path.join(self.shard_dir, f"{name}.v{generation}.json")

    def _shard_backup_path(self, name: str) -> str:
        return os.path.join(self.shard_dir, f"{name}{utils.BACKUP_SUFFIX}")

    # ---------- manifest ----------

    def _valid_manifest(self, data: Any) -> bool:
        """manifest 结构校验: schema_version int / generation int / shards dict 逐片合法"""
        if not isinstance(data, dict):
            return False
        ver = data.get(VERSION_KEY)
        gen = data.get("generation")
        shards = data.get("shards")
        if isinstance(ver, bool) or not isinstance(ver, int) or ver < 1:
            return False
        if isinstance(gen, bool) or not isinstance(gen, int) or gen < 0:
            return False
        if not isinstance(shards, dict):
            return False
        for name, entry in shards.items():
            if not isinstance(entry, dict) or not isinstance(entry.get("file"),
                                                             str) or not isinstance(entry.get("fingerprint"), str):
                return False
        return True

    def _read_manifest_backup(self) -> Tuple[Optional[dict], Optional[str]]:
        """manifest.bak 读法契约(给 recover_corrupt_file): (dict|None, 不可用原因|None)"""
        data, status = self._read_json(self.manifest_backup_path)
        if status == _OK and self._valid_manifest(data):
            return data, None
        return None, "没有 manifest 备份" if status == _MISSING else "manifest 备份内容不可用"

    def _load_manifest(self) -> Tuple[Optional[dict], bool]:
        """读 manifest: 坏 -> 退 manifest.bak(recover_corrupt_file 编排) -> 仍坏返回 (None, _) 触发重建

        返回 (manifest, 是否从备份恢复): 恢复标志上交 load() 立 pending_recovery_write ——
        manifest.bak 是唯一好备份, 盘上 manifest 此刻是损坏现场, 挂起期 save 以
        keep_backup=False 落盘, 否则会把损坏 manifest 复制成新 .bak(同 core/state.py 自愈纪律)。
        """
        data, status = self._read_json(self.manifest_path)
        if status == _MISSING:
            return None, False
        if status == _OK and self._valid_manifest(data):
            return data, False
        _warn(f"manifest 损坏, 尝试备份恢复: {self.manifest_path}")
        rec = recover_corrupt_file(
            read_backup=self._read_manifest_backup,
            logger=logger,
            what="状态 manifest",
        )
        if rec.recovered:
            logger.info("已用 manifest.bak 恢复(不立即写回, 待下次提交物化)")
            return rec.data, True
        _error("manifest 备份也不可用 -> 按严格版本门闩扫描重建")
        return None, False

    def _rebuild_manifest(self) -> Optional[dict]:
        """manifest 双坏时扫描重建: 每片取最高版本的合法文件, 版本按 v1 从严重放迁移链

        版本权威只在 manifest(D8), 双坏时无从得知真实版本 —— 保守按 v1 重放迁移链:
        现行迁移(v1→v5)全是幂等手术(补键/清账), 对已是 v5 的内容再跑一遍零副作用。
        """
        shards: Dict[str, dict] = {}
        for name in SHARDS:
            candidates = self._scan_shard_versions(name)
            if not candidates:
                continue
            gen, path = candidates[-1]  # 最高版本
            data, status = self._read_json(path)
            if status == _OK:
                shards[name] = {"file": os.path.basename(path), "fingerprint": _fingerprint(data)}
        if not shards:
            return None
        generation = 1 + max((self._version_of(e["file"]) for e in shards.values()), default=0)
        _warn(f"manifest 重建: 扫描到 {len(shards)} 片, generation={generation}(版本按 v1 重放)")
        return {
            VERSION_KEY: 1,
            "generation": generation,
            "shards": shards,
        }

    def _scan_shard_versions(self, name: str) -> list:
        """列出某片所有 <name>.v<N>.json, 按版本号升序 [(gen, path), ...]"""
        try:
            names = os.listdir(self.shard_dir)
        except OSError as e:
            _warn(f"无法列出分片目录(跳过重建): {self.shard_dir} - {e}")
            return []
        found = []
        for entry in names:
            m = _SHARD_FILE_RE.match(entry)
            if m and m.group(1) == name:
                found.append((int(m.group(2)), os.path.join(self.shard_dir, entry)))
        return sorted(found)

    @staticmethod
    def _version_of(filename: str) -> int:
        m = _SHARD_FILE_RE.match(filename)
        return int(m.group(2)) if m else 0

    # ---------- 加载 / 恢复 ----------

    def _read_shard_backup(self, name: str) -> Tuple[Optional[dict], Optional[str]]:
        """单片 .bak 读法契约(给 recover_corrupt_file): (dict|None, 不可用原因|None)"""
        data, status = self._read_json(self._shard_backup_path(name))
        if status == _OK:
            return data, None
        return None, "没有分片备份" if status == _MISSING else "分片备份内容不可用"

    def _load_shard(self, name: str, entry: dict) -> Tuple[dict, bool]:
        """读单片: 内容损坏/指纹不符 -> 退该片 .bak(recover_corrupt_file 编排) -> 仍坏空片

        返回 (片内容, 是否发生恢复)。坏片隔离: 只退这一片, 其余片不受牵连。
        """
        path = os.path.join(self.shard_dir, entry["file"])
        data, status = self._read_json(path)
        if status == _OK and _fingerprint(data) == entry["fingerprint"]:
            return data, False
        reason = "文件不存在" if status == _MISSING else ("指纹不符" if status == _OK else "内容损坏")
        _warn(f"分片 {name} 不可用({reason}), 尝试该片备份: {path}")
        rec = recover_corrupt_file(
            read_backup=lambda: self._read_shard_backup(name),
            logger=logger,
            what=f"分片 {name}",
        )
        if rec.recovered:
            logger.info(f"分片 {name} 已用备份恢复(写回挂起, 待下次提交物化)")
            return rec.data, True
        _error(f"分片 {name} 备份也不可用 -> 该片从空开始")
        return {}, True

    def load(self) -> dict:
        """读 manifest + 逐片合并 + 版本门闩, 返回整份状态(带 schema_version 章)

        - 无 manifest/无片: 首启, 静默返回 {}
        - 片损坏/指纹不符: 只退该片 .bak, 其余不受牵连; 恢复内容只进 pending 不写回
        - manifest 损坏: 先退 manifest.bak, 再按 v1 扫描重建
        - 超前版本: migrate() 抛 SchemaVersionError 直接放出去 fail-fast(不算损坏)
        """
        self.migration_desc = ""
        self.pending_recovery_write = None
        self._dirty.clear()
        manifest, manifest_recovered = self._load_manifest()
        if manifest is None:
            manifest = self._rebuild_manifest()
        if manifest is None:
            self.data = {}
            self._generation = 0
            self._manifest_shards = {}
            self._committed_fingerprints = {}
            return {}

        self._generation = manifest["generation"]
        raw_shards: Dict[str, dict] = {}
        recovered = False
        for name in SHARDS:
            entry = manifest["shards"].get(name)
            if entry is None:
                raw_shards[name] = {}
                continue
            data, did_recover = self._load_shard(name, entry)
            raw_shards[name] = data
            recovered = recovered or did_recover

        merged = merge_shards(raw_shards)
        merged[VERSION_KEY] = manifest[VERSION_KEY]
        # 版本权威: manifest 里的 schema_version 才是门闩输入(超前版本在此 fail-fast)。
        merged, desc = migrate("state", merged)
        if desc:
            self.migration_desc = desc
            logger.debug(f"state schema 已迁移 {desc}(内存生效)")

        self._manifest_shards = dict(manifest["shards"])
        self._committed_fingerprints = {n: e["fingerprint"] for n, e in manifest["shards"].items()}
        self.data = merged
        if recovered or manifest_recovered:
            # 挂起只反映最近一次 load 的结果; 物化前 save 以 keep_backup=False 保护
            # 各片 .bak 与 manifest.bak(盘上损坏现场不得复制成新备份)
            self.pending_recovery_write = dict(merged)
        return merged

    # ---------- 脏标记 / 落盘 ----------

    def mark_dirty(self, shard: str) -> None:
        """显式标记某片脏(期二写点接线口; 本方法幂等, 只内存记账不写盘)"""
        if shard not in SHARDS:
            raise ValueError(f"未知分片 {shard!r}(合法: {SHARDS})")
        self._dirty.add(shard)

    def mark_all_dirty(self) -> None:
        """显式全片脏(期二 bulk 写点 / flush_all 用)"""
        self._dirty.update(SHARDS)

    def mark_key_dirty(self, key: str) -> None:
        """按顶层键标记其所属片脏(期二显式 API 的共用底座)"""
        self.mark_dirty(shard_for_key(key))

    # ---------- 期二显式读写 API(StateService 门面委托到这里) ----------
    # 读返回活引用仅供只读消费; 一切写入口都在这里 mark_key_dirty, 使写点绕过「就地改活字典」
    # 也能被脏跟踪捕获。默认无锁无写盘(黄金法则 5)。

    def get(self, key: str, default: Any = None) -> Any:
        """只读访问顶层键(期二统一读口)"""
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        """显式写顶层键并标脏所属片"""
        self.data[key] = value
        self.mark_key_dirty(key)

    def setdefault(self, key: str, default: Any = None) -> Any:
        """惰性创建并标脏所属片; 返回容器供后续就地写(已被脏标记覆盖)"""
        value = self.data.setdefault(key, default)
        self.mark_key_dirty(key)
        return value

    def pop(self, key: str, *args: Any) -> Any:
        """显式删除顶层键并标脏所属片(语义同 dict.pop)"""
        value = self.data.pop(key, *args)
        self.mark_key_dirty(key)
        return value

    def mutate(self, key: str, fn: Any, default_factory: Any = None) -> Any:
        """对顶层键的值就地变换, 变换后标脏所属片。

        fn 收到当前值(缺失且给 default_factory 时先物化再传入), 返回值非同一对象时写回。
        供「get(...).pop(...)」这类复合写点改走显式 API。
        """
        current = self.data.get(key)
        if current is None and default_factory is not None:
            current = default_factory()
            self.data[key] = current
        result = fn(current)
        if result is not current:
            self.data[key] = result
        self.mark_key_dirty(key)
        return result

    def pop_from(self, key: str, subkey: str, default: Any = None) -> Any:
        """弹出顶层键容器内指定子键并返回被弹值, 有实际删除才标脏(key 容器缺失则 no-op)。

        供 `state.get(key, {}).pop(subkey)` 这类嵌套删除写点改走显式 API —— 避免裸引用就地写
        绕过脏跟踪(期二写点迁移)。空操作不标脏, 与旧 `if not meta: return` 路径等价。
        """
        container = self.data.get(key)
        if not isinstance(container, dict) or subkey not in container:
            return default
        value = container.pop(subkey)
        self.mark_key_dirty(key)
        return value

    def _detect_changed_shards(self, shards: Dict[str, dict]) -> Set[str]:
        """兜底脏判定(期二保留): 逐片内容指纹 vs 上次提交指纹, 捕获漏迁/未来的就地写。

        期二以显式 _dirty 为准; 本方法是保险 rather than 主路径(取舍见模块 docstring)。保留
        意味着 save 多一次 per-shard 序列化, 但守住"绝不因漏标脏而静默丢状态"的正确性底线。
        tests/unit/test_state_api_guard.py 静态禁止外部裸写, 与本兜底形成双保险。
        """
        return {name for name in SHARDS if _fingerprint(shards[name]) != self._committed_fingerprints.get(name, "")}

    def save(self, data: Optional[dict] = None) -> None:
        """按脏片提交: 只写脏片新版本, 最后原子替换 manifest(崩溃不留跨片混合态)

        期一脏判定 = 显式标记 ∪ 内容指纹比对(见 _detect_changed_shards)。无脏片 -> no-op,
        不推进 generation、不重写 manifest(非脏 + 破间隔等价 no-op, D10 的底座)—— 但此 no-op
        仅在**无恢复挂起**时成立: healed(pending 非空)时无条件至少重写一次 manifest 并清挂起,
        对齐 core/state.py::_write_back_recovered「恢复写回不依赖脏判定」语义。否则 manifest
        损坏退 .bak 恢复后各片未变(无脏片)时 save 提前返回, 盘上损坏的 manifest 永不写回、
        pending_recovery_write 永不清, materialize_migration 的恢复写回契约落空。
        挂起恢复期 keep_backup=False: 不把损坏现场复制成好 .bak。
        """
        if data is not None:
            self.data = data
        shards = split_into_shards(self.data)
        healed = self.pending_recovery_write is not None
        dirty = self._dirty | self._detect_changed_shards(shards)
        if not dirty and not healed:
            return

        new_gen = self._generation + 1
        new_manifest_shards = dict(self._manifest_shards)
        for name in sorted(dirty):
            content = shards[name]
            old_file = self._manifest_shards.get(name, {}).get("file")
            # 挂起期不更新 .bak(盘上是损坏现场, 复制它会盖掉唯一好备份)
            if not healed and old_file:
                self._copy_backup(os.path.join(self.shard_dir, old_file), self._shard_backup_path(name))
            filename = f"{name}.v{new_gen}.json"
            self._write_json(self._shard_path(name, new_gen), content)
            new_manifest_shards[name] = {"file": filename, "fingerprint": _fingerprint(content)}

        new_manifest = {
            VERSION_KEY: CURRENT_VERSIONS["state"],  # 权威只在 manifest; 落盘即最新版本
            "generation": new_gen,
            "shards": new_manifest_shards,
        }
        # 挂起期不动 manifest.bak(坏 manifest 现场不覆盖好备份)
        if not healed:
            self._copy_backup(self.manifest_path, self.manifest_backup_path)
        self._write_json(self.manifest_path, new_manifest)

        self._generation = new_gen
        self._manifest_shards = new_manifest_shards
        self._committed_fingerprints = {n: e["fingerprint"] for n, e in new_manifest_shards.items()}
        self._dirty.clear()
        if healed:
            logger.info("分片恢复出的状态已随本次提交写回(自愈完成, 各片 .bak 保持不动)")
            self.pending_recovery_write = None

    # ---------- 期二 legacy 兼容路径(未物化前的单文件语义, 委托自 core/state.py) ----------
    # 门面 load/save/materialize 在 sharded=False 时走这里, 保持既有单文件损坏/恢复/版本门闩
    # 语义逐字不变; 持锁 materialize 切 sharded=True 后走分片路径。日志与 utils/os 均是共享
    # 模块对象, 既有守阵 mock.patch.object(qb_state.logger/utils/os, ...) 依旧拦截。

    def legacy_load(self) -> dict:
        """存量单文件 load(含损坏→.bak 恢复挂起 + 版本门闩), 逐字继承原 StateService.load"""
        self.migration_desc = ""
        self.pending_recovery_write = None
        self._dirty.clear()
        content, status = self._read_json(self.state_file)
        # _read_json 三态: (dict, _OK) / (None, _MISSING) / (None, _CORRUPT)
        # 注意: 本方法沿用 StateService.load 的既有契约 —— 只**返回**加载结果, 不写 self.data
        # (整体替换由调用方 mgr.state = load() 的 setter 完成)。物化时拆片提交的真相由
        # materialize_legacy 以 pending_recovery_write / 已回填的 self.data 为准, 不在此处塞。
        if status != _CORRUPT:
            raw = content if isinstance(content, dict) else {}
            return self._legacy_migrate(raw)
        bak_path = self.state_file + utils.BACKUP_SUFFIX
        logger.warning(f"状态文件损坏, 无法解析(原样保留待查, 不删除): {self.state_file}")
        rec = recover_corrupt_file(
            read_backup=self._read_legacy_backup_dict,
            logger=logger,
            what="状态文件",
        )
        if rec.recovered:
            logger.info(f"已用备份恢复状态: {bak_path}({len(rec.data)} 个键) —— 执行历史与跨日去重以备份为准;"
                        "恢复写回挂起, 待持锁后物化(未持锁不写盘)")
            bak = self._legacy_migrate(rec.data)
            self.pending_recovery_write = bak
            return bak
        logger.error(f"备份 {bak_path} 也不可用 -> 状态从空开始: 规则执行历史与跨日去重记录会丢失(同一天可能重复跳检)")
        return {}

    def _read_legacy_backup_dict(self) -> Tuple[Optional[dict], Optional[str]]:
        """备份读法契约(给 infra 恢复链): (dict|None, 不可用原因|None)"""
        data, status = self._read_json(self.state_file + utils.BACKUP_SUFFIX)
        if status == _OK and isinstance(data, dict):
            return data, None
        return None, "没有备份文件" if status == _MISSING else "备份内容不可用"

    def _legacy_migrate(self, data: dict) -> dict:
        """存量状态过 schema 升级链; 描述记入 migration_desc(空态不盖章)"""
        if not data:
            return data
        data, desc = migrate("state", data)
        if desc:
            self.migration_desc = desc
            logger.debug(f"state.json schema 已迁移 {desc}(内存生效)")
        return data

    @staticmethod
    def _legacy_payload(data: dict) -> dict:
        """落盘载荷盖 schema_version 章(不改内存真相)"""
        return {**data, "schema_version": CURRENT_VERSIONS["state"]}

    def legacy_save(self) -> None:
        """存量单文件落盘(原子写 + .bak), 恢复挂起期间 keep_backup=False 自愈"""
        healed = self.pending_recovery_write is not None
        try:
            utils.atomic_write(
                self.state_file,
                lambda f: json.dump(self._legacy_payload(self.data), f, ensure_ascii=False, indent=2),
                keep_backup=not healed,
            )
            if healed:
                logger.info("备份恢复出的状态已随本次保存写回主文件(自愈完成, .bak 保持不动)")
            self.pending_recovery_write = None
        except OSError as e:
            logger.error(f"保存状态文件失败: {e}")

    def _legacy_write_back_recovered(self, data: dict) -> bool:
        """把恢复出的状态写回主文件(不带 keep_backup), 失败只告警不抛"""
        try:
            utils.atomic_write(
                self.state_file, lambda f: json.dump(self._legacy_payload(data), f, ensure_ascii=False, indent=2)
            )
            return True
        except OSError as e:
            logger.warning(f"把备份状态写回 {self.state_file} 失败(不阻断启动, 下次落盘会再试): {e}")
            return False

    def materialize_legacy(self, dry_run: bool) -> None:
        """未物化(单文件模式)下的持锁物化: 恢复写回 + schema 迁移落盘 + 一次性拆片。

        三层挂起按序, 与历史 StateService.materialize_migration 同款时序:
        1) pending_recovery_write → legacy 写回主文件(keep_backup=False 语义, 失败保持挂起);
        2) migration_desc → legacy save 落版本章;
        3) 一次性拆片 → commit_memory_to_shards(内存态已是最终真相, 不重读磁盘), 切 sharded。
        dry-run 全程不落盘, 挂起保持(进程随后退出, 无后续物化机会)。
        """
        if self.pending_recovery_write is not None:
            recovery = self.pending_recovery_write
            if dry_run:
                logger.info("备份恢复出的状态写回挂起(dry-run 不落盘, 主文件在盘上仍为损坏内容)")
            elif self._legacy_write_back_recovered(recovery):
                # load() 的调用方(门面 _reload_state)通常已把恢复内容回填 self.data(mgr.state =
                # load()); 但直接调 load() 的只读/测试/物化路径未回填 —— 拆片提交的必须是恢复
                # 出的内容本身(物化语义), 而非调用方此前留在 data 里的陈旧载荷。故写回成功后
                # 无条件以恢复载荷覆盖内存真相(此时它即权威), 再拆片。
                self.data = dict(recovery)
                self.pending_recovery_write = None
                logger.info("备份恢复出的状态已写回主文件(自愈完成)")
        if self.migration_desc:
            if dry_run:
                logger.info(f"state.json schema 已迁移 {self.migration_desc}(dry-run 仅内存生效, 不落盘)")
                return
            logger.info(f"state.json schema 已迁移 {self.migration_desc}, 物化落盘")
            self.legacy_save()
        # 一次性拆片(存量升级的正常路径; 首启无旧文件也在此建立分片目录)
        if dry_run:
            if self.pending_legacy_migration:
                logger.info("存量单文件分片迁移挂起(dry-run 不落盘)")
            return
        try:
            self.commit_memory_to_shards()
        except OSError as e:
            logger.warning(f"存量单文件分片迁移落盘失败(下次启动重试): {e}")
            return
        self.pending_legacy_migration = False
        self.pending_recovery_write = None
        self.migration_desc = ""

    def has_shards(self) -> bool:
        """是否存在由 manifest 引用的分片 —— 启动判据: 无分片才走存量单文件一次性迁移。

        manifest 损坏但可由 .bak 恢复时也算「已分片」, 避免用已改名的空 legacy 覆写真实分片
        (与 migrate_legacy 的 already_migrated 同口径)。
        """
        manifest, recovered = self._load_manifest()
        if manifest is None:
            return os.path.exists(self.state_file + PRE_SHARD_SUFFIX)
        return recovered or bool(manifest.get("shards"))

    def load_legacy_memory(self) -> Tuple[dict, str]:
        """只读存量单文件到内存(load 的 pre-lock 路径, 不写盘): 损坏退 .bak + 版本门闩。

        迁移的落盘(建分片目录/写片/旧文件改名)延迟到持锁后的 materialize_migration,
        以守住「未持锁不写盘」(黄金法则 5)。返回 (状态 dict, 迁移描述)。
        """
        legacy, recovered = self._load_legacy_file()
        if not isinstance(legacy, dict):
            legacy = {}
        desc = ""
        if legacy:
            legacy, desc = migrate("state", legacy)  # 超前版本 fail-fast(不按损坏处理)
        self.data = legacy
        if recovered:
            self.pending_recovery_write = dict(legacy)
        return legacy, desc

    def commit_memory_to_shards(self) -> None:
        """把当前内存态一次性写成 5 片 v1 + manifest, 旧文件改名 .pre-shard。

        与 migrate_legacy 的区别(关键): 不重读磁盘、不替换 self.data —— 保留门面在 load 阶段
        已写进 self.data 的 bind_* 共享对象(_DirtyFieldSnapshots / _DirtyTransitionalSkipCounts)
        身份。load_legacy_memory() 之后 self.data 已是迁移后的真相, 这里只负责把它落盘。
        """
        os.makedirs(self.shard_dir, exist_ok=True)
        shards = split_into_shards(self.data)
        entries: Dict[str, dict] = {}
        for name in SHARDS:
            filename = f"{name}.v1.json"
            self._write_json(os.path.join(self.shard_dir, filename), shards[name])
            entries[name] = {"file": filename, "fingerprint": _fingerprint(shards[name])}
        self._write_json(
            self.manifest_path, {
                VERSION_KEY: CURRENT_VERSIONS["state"],
                "generation": 1,
                "shards": entries,
            }
        )
        if os.path.exists(self.state_file):
            self._rename_legacy()
        self._generation = 1
        self._manifest_shards = entries
        self._committed_fingerprints = {n: e["fingerprint"] for n, e in entries.items()}
        self._dirty.clear()
        self.sharded = True  # 此后 save/load 全走分片(单文件已改名 .pre-shard)

    def materialize_migration(self, dry_run: bool) -> None:
        """持锁后物化挂起写回 + schema 迁移(与 core/state.py 同款时序, 期二接线)

        - 存量单文件迁移先走(期二): load() 阶段只把 legacy 读进内存, 此处才真正拆片落盘 +
          旧文件改名; dry-run 不落盘(与退出路径 if not dry_run 同口径)。
        - 恢复写回随后: save() 检测到挂起自动 keep_backup=False, 成功即清挂起
        - schema 迁移随后: save() 落盘迁移后的内容(若内容指纹未变则 no-op)
        - dry-run 不落盘, 挂起保持(dry-run 进程随后退出, 无后续物化机会)
        """
        if self.pending_legacy_migration:
            self.pending_legacy_migration = False
            if dry_run:
                logger.info("存量单文件分片迁移挂起(dry-run 不落盘)")
            else:
                # 内存态已是迁移/恢复后的真相(load_legacy_memory 已跑门闩, bind_* 已包装共享对象):
                # 直接落盘这份内存, 不重读磁盘、不替换 self.data —— 保住共享对象身份。
                self.commit_memory_to_shards()
                self.pending_recovery_write = None  # 恢复内容已随本次拆片落定
                self.migration_desc = ""  # 迁移链已在 load_legacy_memory 内生效
            return
        if self.pending_recovery_write is not None:
            if dry_run:
                logger.info("分片恢复写回挂起(dry-run 不落盘)")
                return
            self.save()
            logger.info("分片恢复出的状态已写回(自愈完成)")
        if self.migration_desc:
            if dry_run:
                logger.info(f"state schema 已迁移 {self.migration_desc}(dry-run 仅内存生效, 不落盘)")
                return
            logger.info(f"state schema 已迁移 {self.migration_desc}, 物化落盘")
            self.save()

    # ---------- 孤儿清理 ----------

    def cleanup_orphans(self) -> None:
        """清理不被 manifest 引用的孤儿片 + 孤儿 tmp(持锁后调用; 未持锁不写盘/删盘)

        判据 = 严格文件名形状: 只删 <name>.v<N>.json 且不在 manifest 引用集中的文件,
        与 <name>.v<N>.json.<random>.tmp; .bak / 别人的文件一概不碰(D2/D9)。
        """
        referenced = {e["file"] for e in self._manifest_shards.values()}
        try:
            names = os.listdir(self.shard_dir)
        except OSError as e:
            _warn(f"无法列出分片目录(跳过孤儿清理): {self.shard_dir} - {e}")
            return
        removed = 0
        for name in names:
            m = _SHARD_FILE_RE.match(name)
            is_orphan = bool(m) and name not in referenced
            is_tmp = bool(_SHARD_TMP_RE.match(name))
            if not (is_orphan or is_tmp):
                continue
            try:
                os.remove(os.path.join(self.shard_dir, name))
                removed += 1
            except OSError as e:
                _warn(f"删除孤儿文件失败(跳过): {name} - {e}")
        if removed:
            logger.info(f"清理 {removed} 个孤儿分片/tmp 文件")

    # ---------- 一次性迁移 ----------

    def _load_legacy_file(self) -> Tuple[dict, bool]:
        """读存量单文件: 损坏 -> 退 .bak(recover_corrupt_file 编排) -> 过版本门闩

        返回 (状态 dict, 是否从备份恢复)。挂起语义与 core/state.py 同款: 恢复内容只返回,
        物化由调用方持锁后完成(migrate_legacy 在写盘前已完成, 无需再挂起)。
        """
        data, status = self._read_json(self.state_file)
        if status == _OK:
            return data, False
        if status == _MISSING:
            return {}, False
        _warn(f"存量状态文件损坏, 尝试备份恢复: {self.state_file}")
        rec = recover_corrupt_file(
            read_backup=self._read_legacy_backup,
            logger=logger,
            what="存量状态文件",
        )
        if rec.recovered:
            logger.info(f"存量状态已用 {self.state_file}{utils.BACKUP_SUFFIX} 恢复")
            return rec.data, True
        _error("存量状态备份也不可用 -> 迁移从空状态开始")
        return {}, True

    def _read_legacy_backup(self) -> Tuple[Optional[dict], Optional[str]]:
        data, status = self._read_json(self.state_file + utils.BACKUP_SUFFIX)
        if status == _OK:
            return data, None
        return None, "没有存量状态备份" if status == _MISSING else "存量状态备份内容不可用"

    def migrate_legacy(self) -> bool:
        """存量单文件一次性拆分落盘; 旧文件改名 <state_file>.pre-shard 只读留档

        幂等: 已有合法 manifest 或 <state_file>.pre-shard 归档存在 -> 若 state.json 仍在则补做
        改名(崩溃续跑), 否则 no-op(False)。归档存在也是「已迁移」—— manifest 损坏/丢失时若只认
        合法 manifest, 会从已改名的空 legacy 全量重迁, 把 5 片覆写成 {}、整份状态清空。
        崩溃安全: 先写齐全部 5 片(v1) 再写 manifest(最后原子替换) —— 中途崩溃则无 manifest,
        下次 load 扫描重建能拿到全部片; 旧文件只在 manifest 落定后才改名, 不双写(D3)。
        """
        manifest, _ = self._read_json(self.manifest_path)
        already_migrated = (manifest is not None and
                            self._valid_manifest(manifest)) or os.path.exists(self.state_file + PRE_SHARD_SUFFIX)
        if already_migrated:
            if os.path.exists(self.state_file):
                self._rename_legacy()
            return False

        legacy, _ = self._load_legacy_file()
        if legacy and not isinstance(legacy, dict):
            legacy = {}
        legacy = dict(legacy)
        # 空态(首启/备份也不可用)直接原样拆分: 与 StateService._migrate_state_dict 同口径 ——
        # 空 dict 走迁移链会被 v2→v3 补 field_snapshots 并盖章, 破坏"空态为空"语义。
        if legacy:
            legacy, desc = migrate("state", legacy)  # 超前版本 fail-fast(不按损坏处理)
            self.migration_desc = desc

        os.makedirs(self.shard_dir, exist_ok=True)
        shards = split_into_shards(legacy)
        entries: Dict[str, dict] = {}
        for name in SHARDS:
            filename = f"{name}.v1.json"
            self._write_json(os.path.join(self.shard_dir, filename), shards[name])
            entries[name] = {"file": filename, "fingerprint": _fingerprint(shards[name])}
        self._write_json(
            self.manifest_path, {
                VERSION_KEY: CURRENT_VERSIONS["state"],
                "generation": 1,
                "shards": entries,
            }
        )

        if os.path.exists(self.state_file):
            self._rename_legacy()
        # 迁移后本引擎即指向新分片; 调用方需以 load() 回填内存态
        self.load()
        return True

    def _rename_legacy(self) -> None:
        """旧单文件改名 .pre-shard 只读留档(不删、不改写, 旧版本文件不被改写)"""
        target = self.state_file + PRE_SHARD_SUFFIX
        try:
            os.replace(self.state_file, target)
            logger.info(f"存量单文件已改名留档: {target}(只读; 后续不再改写旧文件)")
        except OSError as e:
            _warn(f"存量单文件改名失败(不影响分片使用): {e}")


__all__ = [
    "SHARDS",
    "ShardedStateStore",
    "merge_shards",
    "shard_dir_for",
    "shard_for_key",
    "split_into_shards",
]
