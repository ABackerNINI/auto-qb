"""表达式取值面(env): 名字 -> 取值器 + 静态类型 + 昂贵标记; 函数表; 语义静态校验

**单一事实源**: schema 暴露、前端提示、文档生成、静态校验都从 NAME_TABLE / FUNC_TABLE 派生,
不在别处再写一份名字清单。

名字可用性三态(见计划第 04 节):
- **恒定可用** —— 配置期只校验名字存在: tor.* / tracker.* / sys 的时间与计数 / 全部函数
- **运行期不可用** —— 数据源当时拿不到, getter 直接抛 ExprError, 由 Rule.process 兜住
  (本条规则本轮跳过, 不影响其它规则, 见 base.py)。
  WARN: **绝不降级成假值**: `sys.dl_speed` 拿不到就是报错, **不返回 0** —— 返回 0 会让
  「全局速度低于阈值」在数据源失效时**静默成真**, 进而批量触发限速/停止动作
- **「值不存在」≠「求值出错」** —— 未匹配站点 `tracker.name` = "Unknown"、无 HR 配置
  `tor.hr_condition_met` = false, 都是有定义的缺省, 正常参与求值, 不报错

昂贵标记(expensive): 有系统调用 / API 调用 / 遍历全库的取值, 求值侧按 ctx 缓存(见 eval.py),
并靠 and/or 短路避免无谓调用。时间类名字也标昂贵 —— 缓存后同一规则执行内时间一致。
"""
import logging
from dataclasses import dataclass, fields as dc_fields
from datetime import datetime
from typing import Any, Callable, Dict, Tuple

from ...config.schema.fields import STATE_ATTRS  # 枚举族单点(issue 26-10-11-0031): 第三份声明已删
from ...core import curves
from ...core.traffic_source import paths as traffic_paths
from ...core.traffic_source.reader import read_source_series
from ...infra import file_access, utils
from ...torrents import TorrentRecord
from ...torrents.compat import _SNAPSHOT_FIELDS
from .errors import ExprError, ExprSyntaxError
from .parser import Binary, Call, ListLit, Lit, Name, Unary
from .types import (
    ANY,
    BOOL,
    LIST,
    NUM,
    STR,
    check_op_types,
    check_unary_types,
    label,
    require_number,
    result_type,
    type_name,
)

logger = logging.getLogger(__name__)
_fallback_warned: set = set()

_SNAPSHOT_SET = frozenset(_SNAPSHOT_FIELDS)
_PY_KIND = {"str": STR, "int": NUM, "float": NUM, "bool": BOOL}


@dataclass(frozen=True)
class NameInfo:
    """一个可取值的名字

    type:      静态类型(num/bool/str/list/any), 供编译期类型检查
    getter:    ctx(RuleContext) -> 值; 数据源不可用时抛 ExprError
    expensive: 有 I/O / API / 全库遍历, 或需要同轮一致的时变值(时间) —— 求值侧按 ctx 缓存
    """

    name: str
    type: str
    getter: Callable[[Any], Any]
    expensive: bool = False
    help: str = ""


@dataclass(frozen=True)
class FuncInfo:
    """一个白名单函数

    arity:     允许的参数个数
    arg_types: 各参数位置的静态类型(ANY = 不检查)
    call:      (ctx, args已求值的 tuple) -> 值
    """

    name: str
    type: str
    arity: Tuple[int, ...]
    arg_types: Tuple[str, ...]
    call: Callable[[Any, tuple], Any]
    expensive: bool = False
    help: str = ""


# ---------- 取值器 ----------


def _attr(name: str):
    def get(ctx):
        return getattr(ctx.torrent, name)

    return get


def _state(attr: str):
    def get(ctx):
        enum = ctx.torrent.state_enum
        return bool(getattr(enum, attr, False)) if enum is not None else False

    return get


def _hr(method: str):
    """HR 判定: 无 tracker_conf -> false(有定义的缺省, 不是错误)

    「站点未配 hr 不判定」不在本层重复判定 —— 记录侧 _hr_guard 是该口径单点,
    本函数委托即守卫(原抄的 `not tracker_conf.hr` 半句已删, issue b-r17b01-hr-absent-default)。
    与条件侧 HrCondition 的分歧是有意契约, 勿单边改齐: 无 hr 配置时本侧
    tor.hr_satisfied=false(达标语义 —— WebUI「可删/不能删」徽章走 check_hr_satisfied,
    若改 true 无 HR 站点会集体跳「已达标」); 条件侧 satisfied=true(义务语义 —— 没有要求=视为已满足)。
    """
    def get(ctx):
        tor = ctx.torrent
        if tor.tracker_conf is None:
            return False
        return bool(getattr(tor, method)())

    return get


def _age(ctx):
    return datetime.now().timestamp() - (ctx.torrent.added_on or 0)


def _idle(ctx):
    """距上次活动秒数; last_activity = -1(从未传输)按无穷大处理 —— 从未活动即无限久"""
    last = ctx.torrent.last_activity
    if last is None or last < 0:
        return float("inf")
    return datetime.now().timestamp() - last


def _server_state(ctx) -> dict:
    """qB 全局状态; 未同步即不可用(报错, 不返回假值)"""
    store = getattr(ctx.manager, "store", None)
    ss = getattr(store, "server_state", None) if store is not None else None
    if not isinstance(ss, dict) or not ss:
        raise ExprError("数据源不可用: qB 全局状态(server_state)尚未同步, 该值当前不能用于判断")
    return ss


def _server_value(key: str, kind: str):
    def get(ctx):
        ss = _server_state(ctx)
        if key not in ss:
            raise ExprError(f"数据源缺失字段: qB 全局状态(server_state)没有 '{key}'")
        value = ss[key]
        if kind is BOOL:
            return bool(value)
        return value

    return get


def _count(pred=None):
    """全局种子计数; 带谓词的需要遍历全库 -> 昂贵(按 ctx 缓存)。

    无谓词直接 len(by_hash) O(1), 不做全库浅拷贝(曾每求值 list(values()) 只取 len,
    3000 种子库 interval:0 规则每轮数百万次元素拷贝, 纯浪费)。
    """
    def get(ctx):
        if pred is None:
            return len(ctx.manager.store.by_hash)
        records = list(ctx.manager.store.by_hash.values())
        return sum(1 for t in records if pred(t))

    return get


def _pred_state(attr: str):
    def pred(rec) -> bool:
        enum = getattr(rec, "state_enum", None)
        return bool(getattr(enum, attr, False)) if enum is not None else False

    return pred


def _tracker_names(ctx):
    """该种子所有 tracker URL 命中的站点配置名集合(一拖多站的种子用这个)"""
    tor = ctx.torrent
    confs = utils.match_tracker_confs(ctx.config.trackers, tor.tracker_urls(ctx.client))
    return frozenset(c.name for c in confs)


def _traffic(period: str, index: int, family: str | None = None):
    """全局流量口径(plan 26-12-20-2238 D11/D12): 取数走读取器单点, 按口径聚合

    family=None: 跟随 `traffic_source.caliber`(wan 默认/total), 窗口内缺该序列时退回总量并提示;
    family 显式(total/wan/lan): 不受口径影响, 窗口内任一天缺该序列则报错(该规则本轮跳过)。
    WARN: 未配置数据源 -> 报错(该名字被禁用), **不返回 0**: 返回 0 会让「今日上传已达标」
    这类条件在没配数据源时静默成假、在配了但文件不可读时同样失真, 两头都不可接受。
    读文件是 I/O -> 标昂贵(按 ctx 缓存), 建议只在低频规则里用。
    """
    def get(ctx):
        if not traffic_paths.source_enabled(ctx.config):
            raise ExprError(traffic_paths.unavailable_reason(ctx.config))
        conf = getattr(ctx.config, "global_speed_limit_curve", None)
        dat_path = traffic_paths.dat_path(ctx.config)
        if not getattr(conf, "enabled", True):
            raise ExprError("数据源未启用: config.global_speed_limit_curve.enabled 为 false")
        if not dat_path:
            raise ExprError(traffic_paths.unavailable_reason(ctx.config))
        rows, _bad, fail = read_source_series(dat_path)
        if fail is not None:
            if fail["code"] == "dat_missing":
                raise ExprError(f"数据源不可读: '{dat_path}': {fail['text'].split(': ', 1)[-1]}")
            raise ExprError(f"数据源不可用: {fail['text']}")
        caliber = traffic_paths.caliber(ctx.config)
        use_family = family or caliber
        agg = curves.aggregate_series(rows, period, use_family, caliber=caliber, follow_caliber=family is None)
        if agg.fallback:
            key = (period, use_family)
            if key not in _fallback_warned:
                _fallback_warned.add(key)
                logger.warning(f"流量口径 {use_family} 在 {period} 窗口内有缺口/不可用, 已退回总量口径并提示")
        if not agg.available:
            raise ExprError(f"数据源不可用: {use_family} 序列在 {period} 窗口内存在缺口或不可用, 该规则本轮跳过")
        return agg.up if index == 0 else agg.down

    return get


def disk_usage_value(path, attr: str):
    """取 path 所在盘的用量属性(free / total / used) —— 表达式 freespace()/disk_*() 与
    FreespaceCondition 共用(conditions.py 从此导入), 消四处逐字同的「取数 + 错误映射」。

    「不可判定」显式报错(报告 §05), **绝不降级成假值**: 映射 miss 转 ExprError;
    盘不可读/盘符掉线同口径 —— 磁盘故障时规则由静默失活变显式报错 + ERROR。
    ExprError 由 Rule.process 兜成「本条规则本轮跳过, 不影响其它规则」。
    """
    path = str(path)
    try:
        return getattr(file_access.get_file_access().disk_usage(path), attr)
    except file_access.FileAccessError as e:
        raise ExprError(str(e)) from e
    except (OSError, ValueError) as e:
        raise ExprError(f"磁盘不可用: '{path}': {e}") from e


def _freespace(ctx, args):
    return disk_usage_value(args[0], "free")


def _disk_total(ctx, args):
    return disk_usage_value(args[0], "total")


def _disk_used(ctx, args):
    return disk_usage_value(args[0], "used")


def _exists(ctx, args):
    """存在性: 经文件访问层(容器映射三态; Local 实现顺带补齐 Windows 长路径前缀语义,
    原先裸 os.path.exists 对 >MAX_PATH 路径恒 False)"""
    value = file_access.get_file_access().exists(str(args[0]))
    if value is file_access.UNDETERMINED:
        raise ExprError(f"路径不可判定(未命中 fs.path_map 映射): '{args[0]}'")
    return value


def _file_count(ctx, args):
    return len(ctx.torrent.files(ctx.client))


def _raw(ctx, args):
    """读前向兼容字段(_raw / 未声明字段); 字段不存在 -> 报错(不静默给 0)"""
    name = str(args[0])
    try:
        return getattr(ctx.torrent, name)
    except AttributeError as e:
        raise ExprError(f"种子上没有字段 '{name}'") from e


def _len_of(ctx, args):
    value = args[0]
    try:
        return len(value)
    except TypeError as e:
        raise ExprError(f"'len' 的参数不可计长: {label(type_name(value))}") from e


def _num_unary(fn):
    def call(ctx, args):
        return fn(require_number(args[0], "该函数的参数"))

    return call


def _min_max(fn):
    def call(ctx, args):
        for a in args:
            require_number(a, "该函数的参数")
        return fn(args)

    return call


# ---------- 名字表 ----------


def _ann_name(t) -> str:
    return t if isinstance(t, str) else getattr(t, "__name__", "")


def _build_name_table() -> Dict[str, NameInfo]:
    table: Dict[str, NameInfo] = {}

    # A. 种子快照字段(70 个, 类型从 TorrentRecord 注解派生, 与 qB 字段同名)
    for f in dc_fields(TorrentRecord):
        if f.name not in _SNAPSHOT_SET or f.name == "tags":
            continue
        kind = _PY_KIND.get(_ann_name(f.type))
        if kind is None:
            continue
        table["tor." + f.name] = NameInfo("tor." + f.name, kind, _attr(f.name))

    # tor.tags 取集合(供 in 与"任一元素命中"的 ~), 原始逗号串另给 tags_raw
    table["tor.tags"] = NameInfo("tor.tags", LIST, lambda ctx: ctx.torrent.tags_set)
    table["tor.tags_raw"] = NameInfo("tor.tags_raw", STR, _attr("tags"))

    # B. 派生值
    for attr in STATE_ATTRS:
        table["tor." + attr] = NameInfo("tor." + attr, BOOL, _state(attr))
    table["tor.progress_pct"] = NameInfo("tor.progress_pct", NUM, lambda ctx: ctx.torrent.progress * 100)
    table["tor.tags_count"] = NameInfo("tor.tags_count", NUM, lambda ctx: len(ctx.torrent.tags_set))
    # HR 三名(计划 26-09-30-0559 §6): hr_condition_met 语义从「本机下载触发(带站点侧短路)」
    # 变更为「需管束」(与打标/规则 condition-met 同源) —— 已发布表达式, 存量规则若用它过滤
    # 「我下载的种子」应手动迁移到 tor.hr_local_triggered(纯本地触发判据, 辅种判别力);
    # hr_satisfied = 义务已了单点, 不变。
    table["tor.hr_condition_met"] = NameInfo("tor.hr_condition_met", BOOL, _hr("hr_managed"))
    table["tor.hr_local_triggered"] = NameInfo("tor.hr_local_triggered", BOOL, _hr("check_hr_condition"))
    table["tor.hr_satisfied"] = NameInfo("tor.hr_satisfied", BOOL, _hr("check_hr_satisfied"))
    table["tor.age"] = NameInfo("tor.age", NUM, _age)
    table["tor.idle"] = NameInfo("tor.idle", NUM, _idle)

    # C. 站点配置(主站点 = TorrentRecord.tracker_conf, 见计划第 04 节 C)
    table["tracker.name"] = NameInfo(
        "tracker.name",
        STR,
        lambda ctx: ctx.torrent.tracker_conf.name if ctx.torrent.tracker_conf is not None else "Unknown",
        help="主站点配置名; 未匹配站点 = Unknown"
    )
    table["tracker.groups"] = NameInfo(
        "tracker.groups",
        LIST,
        lambda ctx: list(ctx.torrent.tracker_conf.groups) if ctx.torrent.tracker_conf is not None else [],
        help="主站点声明的分组; 未匹配站点 = 空列表"
    )
    table["tracker.names"] = NameInfo(
        "tracker.names", LIST, _tracker_names, expensive=True, help="该种子所有 tracker URL 命中的站点名集合"
    )
    table["tracker.url"] = NameInfo("tracker.url", STR, _attr("tracker"))

    # D. 环境与全局(时间类标昂贵 -> 同一规则执行内取值一致)
    table["sys.now"] = NameInfo("sys.now", NUM, lambda ctx: datetime.now().timestamp(), expensive=True)
    table["sys.hour"] = NameInfo("sys.hour", NUM, lambda ctx: datetime.now().hour, expensive=True)
    table["sys.minute"] = NameInfo("sys.minute", NUM, lambda ctx: datetime.now().minute, expensive=True)
    table["sys.time_of_day"] = NameInfo(
        "sys.time_of_day", NUM, lambda ctx: datetime.now().hour * 60 + datetime.now().minute, expensive=True
    )
    table["sys.dow"] = NameInfo("sys.dow", NUM, lambda ctx: datetime.now().isoweekday(), expensive=True)
    table["sys.dom"] = NameInfo("sys.dom", NUM, lambda ctx: datetime.now().day, expensive=True)
    table["sys.torrent_count"] = NameInfo("sys.torrent_count", NUM, _count())
    table["sys.downloading_count"] = NameInfo(
        "sys.downloading_count", NUM, _count(_pred_state("is_downloading")), expensive=True
    )
    table["sys.seeding_count"] = NameInfo("sys.seeding_count", NUM, _count(_pred_state("is_uploading")), expensive=True)
    # 全局流量: 依赖配置的数据源(见 GATED_NAMES, 配置期即禁用); 现有四名跟随 caliber
    table["sys.upload_today"] = NameInfo(
        "sys.upload_today", NUM, _traffic("day", 0), expensive=True, help="全局今日上传(跟随自动化口径)"
    )
    table["sys.download_today"] = NameInfo(
        "sys.download_today", NUM, _traffic("day", 1), expensive=True, help="全局今日下载(跟随自动化口径)"
    )
    table["sys.upload_month"] = NameInfo(
        "sys.upload_month", NUM, _traffic("month", 0), expensive=True, help="全局本月上传(跟随自动化口径)"
    )
    table["sys.download_month"] = NameInfo(
        "sys.download_month", NUM, _traffic("month", 1), expensive=True, help="全局本月下载(跟随自动化口径)"
    )
    # 指名三族 × 今日/本月 × 上下行(plan 26-12-20-2238 D11): 不受口径影响, 缺序列报错跳过
    for family in curves.SERIES_FAMILIES:
        for period, suffix, period_cn in (("day", "today", "今日"), ("month", "month", "本月")):
            for direction, index, dir_cn in (("upload", 0, "上传"), ("download", 1, "下载")):
                name = f"sys.{family}_{direction}_{suffix}"
                table[name] = NameInfo(
                    name,
                    NUM,
                    _traffic(period, index, family=family),
                    expensive=True,
                    help=f"{family} 口径{period_cn}{dir_cn}(需 traffic_source)",
                )
    # 依赖 qB server_state: 未同步即不可用(报错, 不返回假 0)
    for name, key, kind in (
        ("sys.dl_speed", "dl_info_speed", NUM),
        ("sys.up_speed", "up_info_speed", NUM),
        ("sys.dl_limit", "dl_rate_limit", NUM),
        ("sys.up_limit", "up_rate_limit", NUM),
        ("sys.alt_speed_on", "use_alt_speed_limits", BOOL),
    ):
        table[name] = NameInfo(name, kind, _server_value(key, kind), help="数据源: qB 全局状态 server_state")
    return table


def _build_func_table() -> Dict[str, FuncInfo]:
    return {
        "freespace": FuncInfo("freespace", NUM, (1, ), (STR, ), _freespace, expensive=True, help="该路径所在盘剩余字节"),
        "disk_total": FuncInfo("disk_total", NUM, (1, ), (STR, ), _disk_total, expensive=True, help="该路径所在盘总容量"),
        "disk_used": FuncInfo("disk_used", NUM, (1, ), (STR, ), _disk_used, expensive=True, help="该路径所在盘已用字节"),
        "exists": FuncInfo("exists", BOOL, (1, ), (STR, ), _exists, expensive=True, help="路径是否存在"),
        "file_count": FuncInfo("file_count", NUM, (0, ), (), _file_count, expensive=True, help="种子文件数(需拉文件列表)"),
        "raw": FuncInfo("raw", ANY, (1, ), (STR, ), _raw, help="读前向兼容字段, 仅用于 qB 新字段"),
        "len": FuncInfo("len", NUM, (1, ), (ANY, ), _len_of),
        "abs": FuncInfo("abs", NUM, (1, ), (NUM, ), _num_unary(abs)),
        "round": FuncInfo("round", NUM, (1, ), (NUM, ), _num_unary(round)),
        "min": FuncInfo("min", NUM, (2, ), (NUM, NUM), _min_max(min)),
        "max": FuncInfo("max", NUM, (2, ), (NUM, NUM), _min_max(max)),
        "days": FuncInfo("days", NUM, (1, ), (NUM, ), _num_unary(lambda n: n * 86400)),
        "hours": FuncInfo("hours", NUM, (1, ), (NUM, ), _num_unary(lambda n: n * 3600)),
    }


NAME_TABLE: Dict[str, NameInfo] = _build_name_table()
FUNC_TABLE: Dict[str, FuncInfo] = _build_func_table()

# ---------- 语义静态校验(配置期) ----------


def static_type(node) -> str:
    """推导节点的静态类型, 顺带做名字/函数/参数/类型的静态检查(失败抛 ExprSyntaxError)"""
    if isinstance(node, Lit):
        return type_name(node.value)
    if isinstance(node, Name):
        info = NAME_TABLE.get(node.name)
        if info is None:
            raise ExprSyntaxError(f"未知取值 '{node.name}'", node.pos)
        return info.type
    if isinstance(node, Call):
        info = FUNC_TABLE.get(node.name)
        if info is None:
            raise ExprSyntaxError(f"未知函数 '{node.name}'", node.pos)
        if len(node.args) not in info.arity:
            want = "/".join(str(a) for a in info.arity)
            raise ExprSyntaxError(f"函数 '{node.name}' 参数个数应为 {want}, 得到 {len(node.args)}", node.pos)
        for arg, want in zip(node.args, info.arg_types):
            got = static_type(arg)
            if want != ANY and got not in (want, ANY):
                raise ExprSyntaxError(
                    f"函数 '{node.name}' 的参数类型应为 {label(want)}, 得到 {label(got)}",
                    arg.pos if isinstance(arg, (Name, Call)) else None
                )
        return info.type
    if isinstance(node, ListLit):
        for item in node.items:
            static_type(item)
        return LIST
    if isinstance(node, Unary):
        check_unary_types(node.op, static_type(node.operand))
        return result_type(node.op)
    if isinstance(node, Binary):
        left = static_type(node.left)
        right = static_type(node.right)
        check_op_types(node.op, left, right)
        return result_type(node.op)
    return ANY


def validate(node) -> None:
    """语义校验(配置期): 名字/函数/参数/类型 + **顶层结果必须是布尔**"""
    kind = static_type(node)
    if kind != BOOL:
        raise ExprSyntaxError(f"条件表达式的结果必须是布尔, 得到 {label(kind)}")


# ---------- 数据源门控(配置期禁用) ----------

# 需要"配置了数据源"才可用的名字: 没配 = 该名字禁用(配置期即拒绝, 见 config/validation/rules.py)
GATED_NAMES = frozenset(
    {"sys.upload_today", "sys.download_today", "sys.upload_month", "sys.download_month"} | {
        f"sys.{family}_{direction}_{period}"
        for family in curves.SERIES_FAMILIES
        for period in ("today", "month")
        for direction in ("upload", "download")
    }
)


def used_names(node) -> set:
    """AST 中用到的取值名(供数据源门控与文档生成)"""
    found = set()
    if isinstance(node, Name):
        found.add(node.name)
    elif isinstance(node, Unary):
        found |= used_names(node.operand)
    elif isinstance(node, Binary):
        found |= used_names(node.left) | used_names(node.right)
    elif isinstance(node, Call):
        for arg in node.args:
            found |= used_names(arg)
    elif isinstance(node, ListLit):
        for item in node.items:
            found |= used_names(item)
    return found


def gated_names_in(node) -> list:
    """AST 里用到、但当前配置无数据源的名字(空 = 无问题)"""
    return sorted(used_names(node) & GATED_NAMES)
