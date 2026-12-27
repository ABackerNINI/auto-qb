"""配置解析加载: load_config 入口 + 各段 load_* 函数(仅转换, 合法性由 validation.validate_config 保证)

取值统一走 _get: 键存在 → parse(原始串); 键缺失 → dataclass 字段默认(解析后空间, 不再 parse),
默认值单一来源 = models 中的 dataclass 字段默认。
"""
import logging
from typing import Any, Callable, Dict, List, Optional

import yaml

from ..core import curves
from ..infra.errors import SchemaVersionError
from ..infra.utils import MatchPattern, parse_bool, parse_fsize, parse_hr_condition, parse_speed, parse_time
from ..infra.versioning import migrate_with_notes
from .errors import ConfigError
from .models import (
    AddEpisodeTagsConfig,
    Config,
    CurvePoint,
    DownloadFuseConfig,
    FsConfig,
    GlobalSpeedLimitCurve,
    GlobalTrafficMonitorCppSourceConfig,
    GlobalTrafficMonitorSourceConfig,
    GroupingConfig,
    HRRule,
    HrChannelConfig,
    HrCheckConfig,
    LoggingConfig,
    NotifyConfig,
    PathMapEntry,
    RelocateConfig,
    SiteHrCheckConfig,
    TrafficMonitorSourceConfig,
    TrafficSourceConfig,
    TRANSFER_FIELD_KEYS,
    TransferConfig,
    TransferPathMapEntry,
    TransferTargetConfig,
    default_transfer_fields,
    VisualMarker,
    VisualMarkersConfig,
    WebConfig,
    PeriodCurve,
    QbittorrentConfig,
    QbTraffic,
    TrackerConfig,
)
from . import site_presets
from .compat import normalize_legacy_rules
from .validation import _strip_none, validate_config
from .validation.core import _is_bare_zero


def _under(data_dir: str, *parts: str) -> str:
    """把 parts 拼到数据主目录下(正斜杠风格, 去掉 data_dir 尾部斜杠; 配置空间路径统一用 /)"""
    base = str(data_dir).rstrip("/\\")
    return "/".join([base, *parts])


def _parse_time_bare_zero_ok(value: Any) -> float:
    """parse_time 的裸 0 放行包装(R4#9/#15): 「0 = 关闭/不去重/不冷却」文档口径键的 loader 侧解析单点

    覆盖面(R4#9/#15 + issue 26-11-08-0703 补两键): state_save_interval / notify.dedup_window /
    example_rules.*.cooldown / gtm.notify_cooldown_s —— 校验层(_is_bare_zero)放行裸 0 后,
    解析侧对同键的 parse_time 必须同口径 —— 否则裸 0 过了校验却在模型构建期抛裸
    ValueError(绕过 load_config「配置问题统一抛 ConfigError」契约, 比修复前的干净校验
    报错更糟)。判定复用校验层同一谓词(无第二份口径), 非 0 值原样走 parse_time
    (「数值须带单位后缀」契约不变)。
    """
    return 0.0 if _is_bare_zero(value) else parse_time(value)


def _get(spec: dict, key: str, default: Any, parse: Callable[[Any], Any] | None = None) -> Any:
    """段内键读取统一入口: 键存在 → parse(原始串); 键缺失 → 字段默认(解析后空间, 不再 parse)"""
    if key not in spec:
        return default
    value = spec[key]
    return parse(value) if parse else value


def _get_episode_tags(spec: Any) -> "AddEpisodeTagsConfig":
    """解析 config.add_episode_tags 段 -> AddEpisodeTagsConfig 实例(已校验, 这里仅转换)"""
    d = AddEpisodeTagsConfig()
    if not isinstance(spec, dict):
        return d
    return AddEpisodeTagsConfig(
        enabled=_get(spec, "enabled", d.enabled, parse_bool),
        add_tag_single=_get(spec, "add_tag_single", d.add_tag_single),
        add_tag_multi=_get(spec, "add_tag_multi", d.add_tag_multi),
    )


def _parse_log_level(value: str) -> int:
    """日志等级名 -> logging 数值等级(合法性由 validate_config 保证)"""
    return getattr(logging, str(value).upper())


def load_logging_config(spec: dict, default_file: str = "") -> LoggingConfig:
    d = LoggingConfig()
    return LoggingConfig(
        level=_get(spec, "level", d.level, _parse_log_level),
        # file 未配置(留空/空串, 均被 _strip_none 视为未配置) -> default_file 默认落盘; 仅代码层直接传 file="" 才是仅控制台
        file=_get(spec, "file", default_file),
        max_bytes=_get(spec, "max_bytes", d.max_bytes, parse_fsize),
        format=_get(spec, "format", d.format),
    )


def load_qbittorrent_config(spec: dict) -> QbittorrentConfig:
    d = QbittorrentConfig()
    return QbittorrentConfig(
        host=_get(spec, "host", d.host),
        port=_get(spec, "port", d.port, int),
        username=_get(spec, "username", d.username),
        password=_get(spec, "password", d.password),
        api_key=_get(spec, "api_key", d.api_key),
    )


def load_grouping_config(spec: dict) -> GroupingConfig:
    d = GroupingConfig()
    return GroupingConfig(
        enabled=_get(spec, "enabled", d.enabled, parse_bool),
        check_missing_files=_get(spec, "check_missing_files", d.check_missing_files, parse_bool),
        missing_tag=_get(spec, "missing_tag", d.missing_tag),
        cross_group_conflict_check=_get(spec, "cross_group_conflict_check", d.cross_group_conflict_check, parse_bool),
    )


def load_download_fuse_config(spec: dict) -> DownloadFuseConfig:
    """解析 config.download_fuse 段(已完成种子下载保险丝, 默认关闭)"""
    d = DownloadFuseConfig()
    return DownloadFuseConfig(
        enabled=_get(spec, "enabled", d.enabled, parse_bool),
        download_limit=_get(spec, "download_limit", d.download_limit, parse_speed),
        confirm_ticks=_get(spec, "confirm_ticks", d.confirm_ticks, int),
        fuse_tag=_get(spec, "fuse_tag", d.fuse_tag),
    )


def _load_transfer_target(spec: dict) -> TransferTargetConfig:
    """解析一个转移目标(web.transfer.targets[] 条目, 计划 26-10-31-0306 W1; 仅转换, 合法性由校验层保证)

    fields: 缺失键补「新建模板默认」(default_transfer_fields, 计划 §03 表) —— loader 产出
    键闭合的完整字段集, 下游(W2 执行层)不做缺键兜底; 显式值原样保留(往返无损)。
    """
    d = TransferTargetConfig()
    raw_fields = spec.get("fields")
    fields = default_transfer_fields()
    if isinstance(raw_fields, dict):
        for key in TRANSFER_FIELD_KEYS:
            if key in raw_fields:
                fields[key] = parse_bool(raw_fields[key])
    raw_map = spec.get("path_map")
    path_map = tuple(
        TransferPathMapEntry(src=str(entry.get("from", "") or "").strip(), dst=str(entry.get("to", "") or "").strip())
        for entry in raw_map if isinstance(entry, dict)
    ) if isinstance(raw_map, list) else ()
    return TransferTargetConfig(
        name=str(spec.get("name", d.name) or "").strip(),
        type=str(spec.get("type", d.type) or d.type),
        base_url=str(spec.get("base_url", d.base_url) or "").strip(),
        username=str(spec.get("username", d.username) or ""),
        password=str(spec.get("password", d.password) or ""),
        api_key=str(spec.get("api_key", d.api_key) or ""),
        enabled=_get(spec, "enabled", d.enabled, parse_bool),
        fields=fields,
        after_state=str(spec.get("after_state", d.after_state) or d.after_state),
        skip_check=_get(spec, "skip_check", d.skip_check, parse_bool),
        path_map=path_map,
    )


def _load_transfer_config(spec: Any) -> TransferConfig:
    """解析 web.transfer 段(计划 26-10-31-0306 W1): targets 列表逐项转换; 空/缺省 = 未配置"""
    if not isinstance(spec, dict):
        return TransferConfig()
    raw_targets = spec.get("targets")
    if not isinstance(raw_targets, list):
        return TransferConfig()
    return TransferConfig(targets=tuple(_load_transfer_target(item) for item in raw_targets if isinstance(item, dict)))


def _load_visual_markers(spec: Any) -> VisualMarkersConfig:
    """解析 web.visual_markers 段(计划 26-12-16-0230 §03①): markers 列表逐项转换; 空/缺省 = 预置

    缺省(整段缺失 / 无 markers 键) = 6 项系统预置(预置为缺省生成, D7);
    显式 markers: [] = 空表(清空, 零视觉变化); effect 缺键回落 background(旧配置自动适配, D9);
    icon 可选(缺键/留空 = 读侧按色号槽位自动回落内置图标, D20)。
    仅转换, 合法性由 validate_config 保证。
    """
    if not isinstance(spec, dict):
        return VisualMarkersConfig()
    raw = spec.get("markers")
    if not isinstance(raw, list):
        return VisualMarkersConfig()
    markers = tuple(
        VisualMarker(
            source=str(item.get("source", "") or "").strip(),
            value=str(item.get("value", "") or "").strip(),
            name=str(item.get("name", "") or "").strip(),
            color=str(item.get("color", "") or "").strip(),
            effect=str(item.get("effect", "") or "background").strip() or "background",
            icon=str(item.get("icon", "") or "").strip(),
        ) for item in raw if isinstance(item, dict)
    )
    return VisualMarkersConfig(markers=markers)


def load_web_config(spec: dict) -> WebConfig:
    """解析 web 段(仅转换, 合法性由 validate_config 保证)"""
    d = WebConfig()
    return WebConfig(
        enabled=_get(spec, "enabled", d.enabled, parse_bool),
        host=_get(spec, "host", d.host),
        port=_get(spec, "port", d.port, int),
        token=_get(spec, "token", d.token),
        skip_local_verify=_get(spec, "skip_local_verify", d.skip_local_verify, parse_bool),
        skip_check_menu=_get(spec, "skip_check_menu", d.skip_check_menu, parse_bool),
        # ctx_menu 原样 dict 透传(计划 26-10-20-0024 W1): 形状由校验层把关, 项 id 语义由前端
        # 注册表解释(未知 id 前端补尾/忽略) —— loader 不解析内容, 换版本不丢布局
        ctx_menu=_get(spec, "ctx_menu", d.ctx_menu),
        # 种子转移(计划 26-10-31-0306 W1): targets 列表解析成带模板默认的带类型结构
        transfer=_load_transfer_config(spec.get("transfer")),
        # WEBUI 视觉标识(计划 26-12-16-0230 S1): 缺省/无 markers = 6 项系统预置; 空列表 = 清空
        visual_markers=_load_visual_markers(spec.get("visual_markers")),
    )


def load_notify_config(spec: dict) -> NotifyConfig:
    """解析 notify 段: channels 显式配置时提取渠道名(v1 仅 platform, 单键映射已由 validate_config 保证); 缺省默认启用平台渠道"""
    d = NotifyConfig()
    channels = d.channels
    raw_channels = spec.get("channels")
    if raw_channels:  # 显式非空列表(先验证再解析: 结构与渠道名合法性已由校验层保证)
        channels = [next(iter(item)) for item in raw_channels]
    return NotifyConfig(
        enabled=_get(spec, "enabled", d.enabled, parse_bool),
        min_level=_get(spec, "min_level", d.min_level, lambda v: str(v).strip().upper()),
        quiet_hours=_get(spec, "quiet_hours", d.quiet_hours),
        max_per_hour=_get(spec, "max_per_hour", d.max_per_hour, int),
        dedup_window=_get(spec, "dedup_window", d.dedup_window, _parse_time_bare_zero_ok),
        channels=channels,
    )


def load_hr_check_config(spec: Any) -> HrCheckConfig:
    """解析 config.hr_check 段(v3 15 键口径: 功能开关 + 单频控三键 + 本地取数通道 + 站点接入)

    整段缺省 = 空字典 => 全部走字段默认(功能关闭, 保守默认)。
    """
    d = HrCheckConfig()
    if not isinstance(spec, dict):
        return d
    channel_spec = spec.get("channel")
    channel_default = HrChannelConfig()
    channel = HrChannelConfig(
        enabled=_get(channel_spec, "enabled", channel_default.enabled, parse_bool)
        if isinstance(channel_spec, dict) else channel_default.enabled,
        name=_get(channel_spec, "name", channel_default.name)
        if isinstance(channel_spec, dict) else channel_default.name,
        host=_get(channel_spec, "host", channel_default.host)
        if isinstance(channel_spec, dict) else channel_default.host,
        port=_get(channel_spec, "port", channel_default.port, int)
        if isinstance(channel_spec, dict) else channel_default.port,
        discovery_port=_get(channel_spec, "discovery_port", channel_default.discovery_port, int)
        if isinstance(channel_spec, dict) else channel_default.discovery_port,
        pairing=_get(channel_spec, "pairing", channel_default.pairing)
        if isinstance(channel_spec, dict) else channel_default.pairing,
        token=_get(channel_spec, "token", channel_default.token)
        if isinstance(channel_spec, dict) else channel_default.token,
        extension_id=_get(channel_spec, "extension_id", channel_default.extension_id)
        if isinstance(channel_spec, dict) else channel_default.extension_id,
        request_timeout=_get(channel_spec, "request_timeout", channel_default.request_timeout, parse_time)
        if isinstance(channel_spec, dict) else channel_default.request_timeout,
    )
    # 站点接入: 键 = 内置站点档案 id; 值 = enabled + tracker + refresh_interval + idle_refresh_interval。
    # 合法性(档案 id 已登记 / 绑定唯一 / 缺 hr 段)由 validate_config 保证, 这里只转换。
    sites_spec = spec.get("sites")
    sites = {
        str(preset_id): load_site_hr_check_config(entry)
        for preset_id, entry in sites_spec.items()
    } if isinstance(sites_spec, dict) else {}
    return HrCheckConfig(
        enabled=_get(spec, "enabled", d.enabled, parse_bool),
        min_interval=_get(spec, "min_interval", d.min_interval, parse_time),
        max_requests_per_day=_get(spec, "max_requests_per_day", d.max_requests_per_day, int),
        max_pages_per_wave=_get(spec, "max_pages_per_wave", d.max_pages_per_wave, int),
        allow_window=_get(spec, "allow_window", d.allow_window),
        shared_dir=_get(spec, "shared_dir", d.shared_dir),
        reuse_window=_get(spec, "reuse_window", d.reuse_window, parse_time),
        channel=channel,
        sites=sites,
    )


def load_site_hr_check_config(spec: Any) -> SiteHrCheckConfig:
    """解析站点级在线核实条目 hr_check.sites.<档案 id>(enabled + tracker + refresh_interval
    + idle_refresh_interval); 缺省 = 不启用。

    页面事实五键(adapter/hr_page_url/download_path/page_param/listing)属未知键(校验层拦下) ——
    值一律以档案为准(计划 26-09-27-1930 §3.2; listing 归档 v3)。
    """
    d = SiteHrCheckConfig()
    if not isinstance(spec, dict):
        return d
    return SiteHrCheckConfig(
        enabled=_get(spec, "enabled", d.enabled, parse_bool),
        tracker=_get(spec, "tracker", d.tracker, lambda v: str(v).strip()),
        refresh_interval=_get(spec, "refresh_interval", d.refresh_interval, parse_time),
        idle_refresh_interval=_get(spec, "idle_refresh_interval", d.idle_refresh_interval, parse_time),
    )


def load_fs_config(spec: Any) -> FsConfig:
    """解析 config.fs 段(仅转换, 结构与值合法性由 validate_config._validate_fs 保证)

    path_map: list[{from: 宿主路径前缀, to: 容器挂载点}] -> tuple[PathMapEntry, ...]
    """
    d = FsConfig()
    if not isinstance(spec, dict):
        return d
    entries = [
        PathMapEntry(src=str(item["from"]).strip(), dst=str(item["to"]).strip())
        for item in (spec.get("path_map") or [])
    ]
    return FsConfig(path_map=tuple(entries))


def load_tracker_config(
    name: str,
    spec: dict,
    hr: HRRule,
    global_remove_similar: bool,
) -> TrackerConfig:
    d = TrackerConfig(name=name, domains=spec["domains"])
    return TrackerConfig(
        name=name,
        domains=spec["domains"],
        tags=_get(spec, "tags", d.tags),
        remove_tags=_get(spec, "remove_tags", d.remove_tags),
        upload_speed_limit=_get(spec, "upload_speed_limit", d.upload_speed_limit, parse_speed),
        download_speed_limit=_get(spec, "download_speed_limit", d.download_speed_limit, parse_speed),
        hr=hr,
        rules=_get(spec, "rules", d.rules),
        groups=_get(spec, "groups", d.groups),
        # 站点未设置时回退全局值(运行参数, 非字段默认)
        remove_similar_tags=_get(spec, "remove_similar_tags", global_remove_similar, parse_bool),
    )


def _resolve_hr_site_bindings(hr_check: HrCheckConfig, trackers: Dict[str, TrackerConfig]) -> None:
    """HR 站点绑定收敛(计划 26-09-27-1930 §3.3): 就地改写 trackers.*.hr_check 为派生视图

    每个 enabled 的 hr_check.sites 条目按「显式直取 > 默认查表」解析目标站点:
    1. 显式映射: 条目 tracker 非空 -> 按 trackers 键名直取(无任何匹配语义);
    2. 默认映射: tracker 为空 -> match_trackers 用档案已知 announce 域在同命名空间查表,
       恰好 1 个命中即自动绑定(用户零配置);
    解析结果派生填充 TrackerConfig.hr_check(adapter/URL/路径/参数/listing 来自档案,
    required_seeding_time 来自绑定站点的 hr 规则基准 required_total_seeding_time(req+extra, 超额线 3× 判据),
    refresh_interval/idle_refresh_interval 来自配置, URL = https://{档案 web_domain}{page_path}, 与用户 domains
    写法无关); 派生视图的 tracker 字段回填解析出的条目名。未启用不绑定; 绑不上/绑多个/
    显式键不存在/唯一性/缺 hr 段由 validate_config 独立完成, 这里假定配置已合法。

    旧键 trackers.*.hr_check 由 schema 迁移链(config/migrations.py)在更早的阶段一次性
    改写, 这里看不到也不处理旧键 —— 程序内不存在常驻兼容层。
    """
    for preset_id, site_conf in hr_check.sites.items():
        if not site_conf.enabled:
            continue
        preset = site_presets.find_preset(preset_id)
        if preset is None:
            continue  # 未登记档案: 校验层报错
        explicit = site_conf.tracker.strip()
        if explicit:
            if explicit not in trackers:
                continue  # 显式键不存在: 校验层报错
            name = explicit
        else:
            matched = site_presets.match_trackers(preset, {n: tc.domains for n, tc in trackers.items()})
            if len(matched) != 1:
                continue  # 绑不上/绑多个: 校验层报错
            name = matched[0]
        hr_rule = trackers[name].hr
        trackers[name].hr_check = SiteHrCheckConfig(
            enabled=True,
            tracker=name,
            refresh_interval=site_conf.refresh_interval,
            idle_refresh_interval=site_conf.idle_refresh_interval,
            adapter=preset.adapter,
            hr_page_url=preset.page_url(),
            download_path=preset.download_path,
            page_param=preset.page_param,
            listing=preset.listing,
            required_seeding_time=(float(hr_rule.required_total_seeding_time) if hr_rule is not None else 0.0),
        )


# HR 输出字段键表(load_global_hr / load_tracker_hr 共用): (spec 键名, 解析器)。
# 键面驱动收敛两处逐键 _get/out 样板 —— 键名与 HRRule 字段同名, 新增输出字段只改本表一处;
# 解析器为 None = 原样透传(str 字段不设解析, tri_state 的 '' 才能原样存活)。
_HR_OUTPUT_FIELDS: tuple = (
    ("add_tag", None),
    ("add_category", None),
    ("overwrite_category", parse_bool),
    ("add_tag_for_satisfied", None),
    ("add_category_for_satisfied", None),
    ("overwrite_category_for_satisfied", parse_bool),
)


def _load_hr_output_fields(spec: dict, fallback: dict | None, d: HRRule) -> Dict[str, Any]:
    """HR 输出字段读取(_HR_OUTPUT_FIELDS 键表驱动): 逐键 spec -> fallback -> HRRule 字段默认

    按键存在性取值(不是按真假): 站点键存在且值为 ''(tri_state 三态, v4 起 _strip_none 不剥)
    时返回 '' 作为合并生效值 = 「覆盖为空」; 消费端(maintenance_mod)对空串按不打标/不设置处理。
    仅 spec/fallback 命中的值过解析器, 字段默认是解析后空间不再 parse(与 _get 同约定);
    fallback=None 时跳过中段(load_global_hr 只有 spec -> 字段默认一层)。
    """
    values: Dict[str, Any] = {}
    for key, parse in _HR_OUTPUT_FIELDS:
        if key in spec:
            value: Any = spec[key]
        elif fallback is not None and key in fallback:
            value = fallback[key]
        else:
            value = getattr(d, key)
            parse = None
        values[key] = parse(value) if parse else value
    return values


def _hr_exclude_union(global_hr: dict, spec: dict, key: str) -> List[str]:
    """排除表并集(去重保序): 全局在前站点追加, 剔除空项 —— 站点段只能在全局之上追加"""
    merged: List[str] = []
    for item in (*(global_hr.get(key) or ()), *(spec.get(key) or ())):
        if item and item not in merged:
            merged.append(item)
    return merged


def load_global_hr(spec: dict) -> HRRule:
    """解析全局 hr 段: 输出字段(spec -> 字段默认一层) + 排除表(仅本段)"""
    d = HRRule()
    return HRRule(
        **_load_hr_output_fields(spec, None, d),
        exclude_tags=list(_get(spec, "exclude_tags", d.exclude_tags)),
        exclude_categories=list(_get(spec, "exclude_categories", d.exclude_categories)),
    )


def load_tracker_hr(spec: dict, global_hr: dict) -> HRRule:
    """解析站点 hr 配置段, 与全局 hr 默认输出设置合并(站点字段优先, 全局兜底, 字段默认兜底全局)

    站点段: required_seeding_time(必填) / required_share_ratio / extra_seeding_time /
            condition(80% 或 10MiB) + 可覆盖全局的输出字段; 合法性由 validate_config 保证。
    排除表(exclude_tags/exclude_categories, 计划 26-09-28-1805)不走上带回退链:
    取「全局 ∪ 站点」并集(去重保序) —— 排除只收窄管束面, 站点段只能在全局之上追加,
    覆盖语义会埋「站点段写了就静默丢全局」的陷阱。
    """
    return HRRule(
        # 原始时间字符串用于变量替换: "3D" / "12H" / "1.5D"
        required_seeding_time=parse_time(spec["required_seeding_time"]),
        required_seeding_time_raw=str(spec["required_seeding_time"]).strip().upper(),
        required_share_ratio=float(spec.get("required_share_ratio", 0) or 0),
        extra_seeding_time=parse_time(str(spec.get("extra_seeding_time", "0S") or "0S")),
        condition=parse_hr_condition(spec.get("condition", "80%")),
        **_load_hr_output_fields(spec, global_hr, HRRule()),
        exclude_tags=_hr_exclude_union(global_hr, spec, "exclude_tags"),
        exclude_categories=_hr_exclude_union(global_hr, spec, "exclude_categories"),
    )


def load_global_speed_limit_curve(spec: dict | None) -> Optional[GlobalSpeedLimitCurve]:
    """解析 config.global_speed_limit_curve 段(spec 为 None/缺省 -> None, 不启用)

    先验证再解析: 结构/键/数值合法性由 validation._validate_global_speed_limit_curve 在
    fail-fast 校验阶段聚合完成, 此处仅做转换, 可假定配置正确(不含任何检查)。
    数据源(dat 文件路径)已迁到顶层 traffic_source 段(计划 26-10-17-0339 S15), 本段只留
    curves/interval/enabled; 取数经 core.traffic_source.paths.dat_path(config)。
    配置样式:
        interval: 10M              # 曲线任务执行间隔(可选, 缺省用主 interval)
        enabled: true              # 功能总开关(可选, 缺省 true; false = 整体停用, 任务短路不动 qB)
        curves:
            - curve:                # 每条 period 曲线为 curve 单项映射
                period: 1D          # day/1D | month | ND(最近 N 天)
                upload_curve:       # 阈值(parse_fsize) -> {upload_speed_limit: 速度}
                    - 10GiB: {upload_speed_limit: 6MiB/s}
                download_curve:     # 可省略(省略 = 不管理该方向)
                    - 30GiB: {download_speed_limit: 11MiB/s}
            - curve:
                period: 7D
                upload_curve: [...]
    """
    if spec is None:
        return None

    period_curves: List[PeriodCurve] = []
    for item in spec["curves"]:
        curve_spec = item["curve"]
        period_curves.append(
            PeriodCurve(
                period=curves.normalize_period(curve_spec["period"]),
                upload_points=(
                    _parse_curve_points(curve_spec["upload_curve"], "upload_speed_limit")
                    if "upload_curve" in curve_spec else None
                ),
                download_points=(
                    _parse_curve_points(curve_spec["download_curve"], "download_speed_limit")
                    if "download_curve" in curve_spec else None
                ),
            )
        )
    # 模型 curves 按 period 键升序(计划 26-11-18-0801 S2, 键序见 curves.period_sort_key D5):
    # 运行时与列表序无关(同方向 min 合并), 排序纯规范面 —— period_stats 日志序稳定, diff
    # 基线两侧一致(消灭首次保存 phantom diff)。输入已过校验层(非法/重复 period 已拒),
    # 排序必成, 无放弃分支。
    period_curves.sort(key=lambda c: curves.period_sort_key(c.period))
    # curves 为必填(无默认), 其余可选键取值统一走 _get(issue 26-10-11-0032):
    # 字段默认经类属性读取(dataclass 有默认值的字段即类属性, 默认值单源仍是 models)
    return GlobalSpeedLimitCurve(
        curves=period_curves,
        interval=_get(spec, "interval", GlobalSpeedLimitCurve.interval, parse_time),
        enabled=_get(spec, "enabled", GlobalSpeedLimitCurve.enabled, parse_bool),
    )


def load_qb_traffic(spec: dict | None) -> Optional[QbTraffic]:
    """解析 config.qb_traffic 段(spec 为 None/缺省 -> None, 不启用)

    先验证再解析: 结构/键/数值合法性由 validation._validate_qb_traffic 在 fail-fast 校验
    阶段聚合完成, 此处仅做转换, 可假定配置正确(不含任何检查)。缺省键走 QbTraffic 默认值。
    配置样式:
        enabled: false                  # 功能总开关(缺省 false; false = 不建任务不建目录零文件)
        sample_interval_multiplier: 1   # 采样间隔 = 1 * main_tick(默认; int >= 1; 有效秒数 <= 600s)
        flush_interval: 10M             # 缓冲批量落盘周期(60S~1H, 整数秒)
        raw_window: 24H                 # raw 段保留窗(1h-90d)
        rollup_window: 30D              # hour 段保留窗(7d 起, 无上限)
    配比口径(v4 计划 26-10-05-2200 裁决 N2): delta 收益依赖 flush_interval 远大于生效间隔
        (sample_interval_multiplier * main_tick 秒; 块内 >= 约 20 行才能吃满块头基线 delta 收益)。
        默认 1 倍时生效间隔 = main_tick, 块内行数随 main_tick 变化, 故不做校验约束。
    """
    if spec is None:
        return None
    d = QbTraffic()
    return QbTraffic(
        enabled=_get(spec, "enabled", d.enabled, parse_bool),
        # 严格 int: BaseLoader 标量串按 int(串)解析, 拒 "1.5"/"30S" 等旧秒值残留(D1/D5, fail-fast)
        sample_interval_multiplier=_get(spec, "sample_interval_multiplier", d.sample_interval_multiplier, int),
        flush_interval=_get(spec, "flush_interval", d.flush_interval, parse_time),
        raw_window=_get(spec, "raw_window", d.raw_window, parse_time),
        rollup_window=_get(spec, "rollup_window", d.rollup_window, parse_time),
    )


def load_relocate_config(spec: Any) -> RelocateConfig:
    """解析 config.relocate 段(整组迁移, 计划 26-10-18-1604 §3.7)

    仅转换, 合法性由 validate_config._validate_relocate 保证(段缺省 = 全默认, 功能关)。
    verify/allow_uac 等布尔与枚举直接按 models 默认取 _get 回退; 时间键走 parse_time
    ("10m"/"2h"), 空间键走 parse_fsize("10GiB" —— 本仓 parse_fsize 只认二进制单位)。
    bt_backup(计划 26-11-11-0259 S1 收编, 原顶层 bt_backup 表退役)为标量路径, 剥首尾空白。
    foreign_torrent(计划 26-11-20-0434 S1)布尔键, 缺省 true(外部旧路径种子处置默认开启)。
    """
    d = RelocateConfig()
    if not isinstance(spec, dict):
        return d
    return RelocateConfig(
        enabled=_get(spec, "enabled", d.enabled, parse_bool),
        alias_file_threshold=_get(spec, "alias_file_threshold", d.alias_file_threshold, int),
        hard_max_links=_get(spec, "hard_max_links", d.hard_max_links, int),
        verify=_get(spec, "verify", d.verify, lambda v: str(v).strip().lower()),
        allow_uac=_get(spec, "allow_uac", d.allow_uac, parse_bool),
        move_stall_timeout=_get(spec, "move_stall_timeout", d.move_stall_timeout, parse_time),
        move_warn_after=_get(spec, "move_warn_after", d.move_warn_after, parse_time),
        low_space_warn=_get(spec, "low_space_warn", d.low_space_warn, parse_fsize),
        assume_shared=_get(spec, "assume_shared", d.assume_shared, parse_bool),
        pending_tag=_get(spec, "pending_tag", d.pending_tag, lambda v: str(v or "").strip()),
        bt_backup=_get(spec, "bt_backup", d.bt_backup, lambda v: str(v or "").strip()),
        foreign_torrent=_get(spec, "foreign_torrent", d.foreign_torrent, parse_bool),
    )


def load_traffic_source_config(spec: Any) -> TrafficSourceConfig:
    """解析 config.traffic_source 段(全局流量来源, 计划 26-10-17-0339 S15; 26-10-17-1737 S1 增 enabled)

    仅转换, 合法性由 validate_config._validate_traffic_source 保证。段缺省 = 全默认
    (provider="traffic_monitor", 两来源参数全空)。provider 缺省/留空 = traffic_monitor
    (与校验同口径)。两个子块的结构已在模型里给出默认工厂, 这里只覆盖显式键。
    enabled 缺省 true(总开关); 关闭 = 停一切取数(停订阅/停自动拉起), 运行期闸门判 False 生效。
    refresh_interval(26-10-18-0813 A3/D9)缺省 600s: 来源侧快照节奏, 与曲线 interval 解绑。
    """
    d = TrafficSourceConfig()
    if not isinstance(spec, dict):
        return d
    enabled = _get(spec, "enabled", d.enabled, parse_bool)
    refresh_interval = _get(spec, "refresh_interval", d.refresh_interval, parse_time)
    tm_spec = spec.get("traffic_monitor")
    tm_d = TrafficMonitorSourceConfig()
    traffic_monitor = TrafficMonitorSourceConfig(
        dat_path=_get(tm_spec, "dat_path", tm_d.dat_path) if isinstance(tm_spec, dict) else tm_d.dat_path,
    )
    tool_spec = spec.get("global_traffic_monitor")
    tool_d = GlobalTrafficMonitorSourceConfig()

    def _tool(key: str, parse: Callable[[Any], Any] | None = None) -> Any:
        if not isinstance(tool_spec, dict):
            return getattr(tool_d, key)
        return _get(tool_spec, key, getattr(tool_d, key), parse)

    global_traffic_monitor = GlobalTrafficMonitorSourceConfig(
        tool_dir=_tool("tool_dir"),
        tool_exe=_tool("tool_exe"),
        # 裸 0 = 不冷却(校验侧特判放行, issue 26-11-08-0703): 解析同口径走 _parse_time_bare_zero_ok
        notify_cooldown_s=_tool("notify_cooldown_s", _parse_time_bare_zero_ok),
    )
    cpp_spec = spec.get("global_traffic_monitor_cpp")
    cpp_d = GlobalTrafficMonitorCppSourceConfig()
    global_traffic_monitor_cpp = GlobalTrafficMonitorCppSourceConfig(
        tool_dir=_get(cpp_spec, "tool_dir", cpp_d.tool_dir) if isinstance(cpp_spec, dict) else cpp_d.tool_dir,
        tool_exe=_get(cpp_spec, "tool_exe", cpp_d.tool_exe) if isinstance(cpp_spec, dict) else cpp_d.tool_exe,
    )
    # provider 缺省/留空 = traffic_monitor(与校验同口径; 去空白后再兜底)
    provider = str(spec.get("provider") or "").strip() or d.provider
    caliber = str(spec.get("caliber") or "").strip() or d.caliber
    return TrafficSourceConfig(
        enabled=enabled,
        provider=provider,
        caliber=caliber,
        refresh_interval=refresh_interval,
        traffic_monitor=traffic_monitor,
        global_traffic_monitor=global_traffic_monitor,
        global_traffic_monitor_cpp=global_traffic_monitor_cpp,
    )


def _parse_curve_points(raw_list: list[dict], direction_key: str) -> List[CurvePoint]:
    """解析 upload_curve/download_curve 列表 -> CurvePoint 列表(仅转换, 合法性由校验阶段保证)

    每元素为单项映射: 阈值大小(parse_fsize) -> {<direction_key>: 速度(parse_speed)};
    阈值已保证 > 0 且严格递增; 速度 >= 0(0 = 该档不限速)。
    """
    points: List[CurvePoint] = []
    for entry in raw_list:
        threshold_str, speed_spec = next(iter(entry.items()))
        points.append(
            CurvePoint(
                threshold_bytes=parse_fsize(str(threshold_str)),
                speed_bytes_per_s=parse_speed(str(speed_spec[direction_key])),
            )
        )
    return points


def normalize_schema_version(cfg: dict) -> None:
    """config.schema_version 归一成 int(就地; BaseLoader 标量全为字符串)

    归一失败保留原值 —— detect_version 会以原值的形状报错(「必须是整数」)。
    """
    if "schema_version" in cfg:
        try:
            cfg["schema_version"] = int(str(cfg["schema_version"]).strip())
        except (TypeError, ValueError):
            pass


def migrate_config_schema(data: dict, config_path: str) -> str:
    """配置 schema 版本迁移分派(计划 26-09-26-0506): 校验/物化前沿链迁到当前版本, 就地生效

    版本键在 config: 块内(config.schema_version), 缺失 = v1 存量口径 —— 存量配置零迁移成本。
    BaseLoader 标量全为字符串, 先归一成 int 再进版本检测。比程序新的版本 -> ConfigError 报出
    两个版本号(与校验聚合同一干净出口)。返回迁移描述(desc, 无迁移为 "") —— 本函数只做纯内存
    变换, 落盘与否、记什么日志由调用方决定。迁移函数附带的逐键变更明细(notes)在这里落成
    WARNING(v4 迁移的「显式置空已移除」用户拍板要求日志可见; load 与启动物化两条路径都经本
    函数, 告警单点在此)。

    调用点与物化口径(计划 26-09-27-2252): load_config 在校验前迁移加载结果(内存); 磁盘落盘由
    writer.materialize_schema_migration 在 run() 开头单点完成(版本号备份后立即原子写回), 不再
    等 WebUI 保存。WebUI 保存路径**不迁移**: 提交树版本低于当前被 writer 的版本闸门直接拒绝
    (页签过期, 指路刷新) —— 与启动物化构成两道防线, 堵死 2026-09-27 事故(落盘未迁移树 + 新版章)。
    """
    if not isinstance(data, dict):
        return ""  # 空文件/根节点非字典: 交给 validate_config 报错
    cfg = data.get("config")
    if not isinstance(cfg, dict):
        return ""
    normalize_schema_version(cfg)
    try:
        cfg, desc, notes = migrate_with_notes("config", cfg)
    except SchemaVersionError as e:
        raise ConfigError(f"配置 schema 版本问题({config_path}): {e}") from e
    logger = logging.getLogger(__name__)
    for note in notes:  # 迁移函数的人读变更明细(纯函数不 log, 经 migrate_with_notes 上交)
        logger.warning(f"配置 schema 迁移({config_path}) {desc}: {note}")
    if desc:
        logger.debug(f"配置 schema 已迁移 {desc}(内存生效)")
    return desc


def load_config(config_path: str) -> Config:
    """加载并解析配置文件; 任何配置问题统一抛 ConfigError(文件读取/YAML 解析/校验失败)"""
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = yaml.load(f, Loader=yaml.BaseLoader)
    except OSError as e:
        raise ConfigError(f"配置文件读取失败: {e}") from e
    except yaml.YAMLError as e:
        raise ConfigError(f"YAML 解析失败: {e}") from e

    # 显式留空的键视为未配置(走默认值), 再全量校验(聚合全部错误一次性反馈, fail-fast)
    data = _strip_none(data)
    migrate_config_schema(data, config_path)
    # 载入规范化单点(plan 26-11-01-0106 §3.2, 位置钉死): 归一后的形态才进校验器,
    # 引擎与校验器只认规范化后形态 —— legacy 词汇唯一容身在 config/compat.py
    normalize_legacy_rules(data)
    errors = validate_config(data)
    if errors:
        detail = "\n".join(f"  [{i + 1}] {e}" for i, e in enumerate(errors))
        raise ConfigError(f"配置校验失败({config_path}), 共 {len(errors)} 处:\n{detail}")

    cfg = data.get("config") or {}
    d = Config()  # 全字段默认实例(默认值唯一来源: models 数据类字段)

    # 规则集: config 段下所有以 "_rules" 结尾的键
    rules_config = {k: v for k, v in cfg.items() if k.endswith("_rules")}

    global_remove_similar = _get(cfg, "remove_similar_tags", d.remove_similar_tags, parse_bool)

    # HR 在线核实: 全局段(含 sites 站点接入)先解析; 绑定派生在 trackers 构建之后(计划 §3.5)
    hr_check = load_hr_check_config(_get(cfg, "hr_check", {}))

    # Trackers 配置(校验已保证 trackers 为字典或未配置)
    trackers = {}
    for name, tdata in cfg.get("trackers", {}).items():
        hr = load_tracker_hr(tdata["hr"], cfg.get("hr") or {}) if "hr" in tdata else None
        trackers[name] = load_tracker_config(name, tdata, hr, global_remove_similar)

    # 站点绑定收敛(计划 26-09-27-1930): 显式映射 > 默认映射查表 -> 派生 trackers.*.hr_check
    _resolve_hr_site_bindings(hr_check, trackers)

    # 全局标签清理格式: @tracker_tags 引用展开为所有 tracker 配置的 tags 并集
    tracker_tags = sorted({t for tc in trackers.values() for t in tc.tags})
    delete_tags = _expand_tracker_tags_refs(_get(cfg, "delete_tags", d.delete_tags), tracker_tags)
    delete_tags_if_has_no_torrents = _expand_tracker_tags_refs(
        _get(cfg, "delete_tags_if_has_no_torrents", d.delete_tags_if_has_no_torrents), tracker_tags
    )

    # 运行时数据主目录: 显式 state_file/log.file 优先; 未配置则派生到 data_dir 下
    data_dir = _get(cfg, "data_dir", d.data_dir)
    default_state_file = _under(data_dir, "state.json")
    default_log_file = _under(data_dir, "logs", "auto-qb.log")

    # 跳检标签全局名(动作运行时经 ctx 直接读取, 不注入动作 spec, 亦不可按规则覆盖)
    skip_checking_tag = str(_get(cfg, "skip_checking_tag", d.skip_checking_tag) or "").strip()

    return Config(
        main_tick=_get(cfg, "main_tick", d.main_tick, parse_time),
        sync_interval=_get(cfg, "sync_interval", d.sync_interval, parse_time),
        state_save_interval=_get(cfg, "state_save_interval", d.state_save_interval, _parse_time_bare_zero_ok),
        max_tasks_per_tick=_get(cfg, "max_tasks_per_tick", d.max_tasks_per_tick, int),
        interval=_get(cfg, "interval", d.interval, parse_time),
        data_dir=data_dir,
        state_file=_get(cfg, "state_file", default_state_file),
        logging=load_logging_config(_get(cfg, "log", {}), default_file=default_log_file),
        rules_config=rules_config,
        remove_similar_tags=global_remove_similar,
        maintenance_tag_mode=_get(
            cfg, "maintenance_tag_mode", d.maintenance_tag_mode, lambda v: str(v).strip().lower()
        ),
        add_episode_tags=_get_episode_tags(_get(cfg, "add_episode_tags", d.add_episode_tags)),
        hr=load_global_hr(_get(cfg, "hr", {})),
        skip_checking_tag=skip_checking_tag,
        delete_tags=delete_tags,
        delete_tags_if_has_no_torrents=delete_tags_if_has_no_torrents,
        grouping=load_grouping_config(_get(cfg, "grouping", {})),
        download_fuse=load_download_fuse_config(_get(cfg, "download_fuse", {})),
        fs=load_fs_config(_get(cfg, "fs", {})),
        notify=load_notify_config(_get(cfg, "notify", {})),
        web=load_web_config(_get(cfg, "web", {})),
        hr_check=hr_check,
        qbittorrent=load_qbittorrent_config(_get(cfg, "qbittorrent", {})),
        trackers=trackers,
        global_speed_limit_curve=load_global_speed_limit_curve(cfg.get("global_speed_limit_curve")),
        qb_traffic=load_qb_traffic(cfg.get("qb_traffic")),
        traffic_source=load_traffic_source_config(_get(cfg, "traffic_source", {})),
        relocate=load_relocate_config(_get(cfg, "relocate", {})),
    )


def _expand_tracker_tags_refs(items: List[str], tracker_tags: List[str]) -> List[str]:
    """展开 @tracker_tags 引用: 替换为所有 tracker 配置的 tags 并集(去重保序)

    模式语法(regex:/:ignore_case)解析统一走 utils.MatchPattern; 引用判定(@tracker_tags
    识别)用仅剥后缀的 body(保留 regex: 前缀, 与既有行为一致), 普通条目的查重与入集统一用
    含后缀的原始串 raw —— 键面一致才与书写顺序无关: 同 body 不同后缀(如 foo 与
    foo:ignore_case)是两条不同配置声明, 按 raw 去重两条都保留(不静默丢语义), 全同原串只留首条。
    """
    out: List[str] = []
    seen = set()
    for it in items or []:
        pat = MatchPattern.parse(str(it).strip())
        if pat.body == "@tracker_tags":
            for tag in tracker_tags:
                entry = tag + pat.suffix
                if entry not in seen:
                    seen.add(entry)
                    out.append(entry)
        elif pat.body and pat.raw not in seen:
            seen.add(pat.raw)
            out.append(pat.raw)
    return out
