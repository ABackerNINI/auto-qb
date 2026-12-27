"""fail-fast 全量配置校验: 全部正确性检查集中于此, 聚合错误一次性报告(不抛异常, 由 load_config 统一抛出)

包拆分结构(2026-09-15 大文件拆分批次三):
- core.py      通用校验助手(_strip_none/_try*/_check_*) + validate_config 入口
- sections.py  config 各简单段校验器(log/qbittorrent/hr/grouping/web/notify/trackers 等)
- rules.py     规则集 spec 校验 + 插件 spec 深度校验分发
- curves.py    全局限速曲线段校验
- __init__.py  全量重导出(validate_config/KNOWN_*/_strip_none, 调用方零改动)

校验约定:
- 显式留空的键(空串/None)视为未配置, 走默认值(_strip_none); 必填键缺失则报错
- 例外(config v4, report 26-10-03-0504 方案 B 阶段 1): schema 声明 tri_state 的键在站点段
  config.trackers.<名>.hr.<键> 的空串保留 = 「覆盖为空」; 全局段同名键与其它键的空串照剥
- 校验聚合全部错误一次性报告(validate_config), 每条带配置路径(如 config.trackers.tracker1)
- 值格式复用 utils.parse_*(时间/大小/速度/布尔)单一事实来源
- 规则集 spec 的条件/动作名称经 registry 延迟导入校验(避免模块循环依赖)
"""
from ..schema.fields import (
    # 枚举族单点(issue 26-10-11-0031): 重导出改挂 schema 规范名, 旧 *-VALUES 别名已删
    CHECKING_BASIC,
    CHECKING_MODES,
    DELETED_ALLOWED_ACTIONS,
    EXECUTE_ONCE,
    FIELD_WATCH_ALLOWED,
    ON_ERROR_POLICIES,
    STOP_IF,
    TRIGGERS,
)
from .core import KNOWN_CONFIG_KEYS, MAINTENANCE_TAG_MODES, _strip_none, validate_config
from .rules import CHECKING_ACTION_KNOWN_KEYS, RULE_KNOWN_KEYS
from .sections import (
    KNOWN_FS_KEYS,
    KNOWN_DOWNLOAD_FUSE_KEYS,
    KNOWN_GROUPING_KEYS,
    KNOWN_HR_CHANNEL_KEYS,
    KNOWN_TRANSFER_KEYS,
    KNOWN_TRANSFER_TARGET_KEYS,
    KNOWN_VISUAL_MARKER_ENTRY_KEYS,
    KNOWN_VISUAL_MARKERS_KEYS,
    KNOWN_HR_CHECK_KEYS,
    KNOWN_HR_KEYS,
    KNOWN_LOG_KEYS,
    KNOWN_NOTIFY_KEYS,
    KNOWN_QBITTORRENT_KEYS,
    KNOWN_QB_TRAFFIC_KEYS,
    KNOWN_HR_SITE_KEYS,
    KNOWN_RELOCATE_KEYS,
    KNOWN_TRAFFIC_SOURCE_CPP_KEYS,
    KNOWN_TRAFFIC_SOURCE_KEYS,
    KNOWN_TRAFFIC_SOURCE_TM_KEYS,
    KNOWN_TRAFFIC_SOURCE_TOOL_KEYS,
    KNOWN_TRACKER_HR_KEYS,
    KNOWN_TRACKER_KEYS,
    KNOWN_WEB_KEYS,
    NOTIFY_CHANNELS,
    NOTIFY_LEVELS,
)

__all__ = [
    "validate_config",
    "_strip_none",
    "KNOWN_CONFIG_KEYS",
    "KNOWN_LOG_KEYS",
    "KNOWN_QBITTORRENT_KEYS",
    "KNOWN_GROUPING_KEYS",
    "KNOWN_DOWNLOAD_FUSE_KEYS",
    "KNOWN_QB_TRAFFIC_KEYS",
    "KNOWN_TRAFFIC_SOURCE_KEYS",
    "KNOWN_TRAFFIC_SOURCE_TM_KEYS",
    "KNOWN_TRAFFIC_SOURCE_TOOL_KEYS",
    "KNOWN_TRAFFIC_SOURCE_CPP_KEYS",
    "KNOWN_FS_KEYS",
    "KNOWN_RELOCATE_KEYS",
    "KNOWN_WEB_KEYS",
    "KNOWN_NOTIFY_KEYS",
    "NOTIFY_CHANNELS",
    "NOTIFY_LEVELS",
    "KNOWN_HR_KEYS",
    "KNOWN_TRACKER_KEYS",
    "KNOWN_TRACKER_HR_KEYS",
    "KNOWN_HR_CHECK_KEYS",
    "KNOWN_HR_CHANNEL_KEYS",
    "KNOWN_HR_SITE_KEYS",
    "KNOWN_TRANSFER_KEYS",
    "KNOWN_TRANSFER_TARGET_KEYS",
    "KNOWN_VISUAL_MARKERS_KEYS",
    "KNOWN_VISUAL_MARKER_ENTRY_KEYS",
    "RULE_KNOWN_KEYS",
    "EXECUTE_ONCE",
    "STOP_IF",
    "TRIGGERS",
    "FIELD_WATCH_ALLOWED",
    "MAINTENANCE_TAG_MODES",
    "DELETED_ALLOWED_ACTIONS",
    "CHECKING_ACTION_KNOWN_KEYS",
    "CHECKING_BASIC",
    "CHECKING_MODES",
    "ON_ERROR_POLICIES",
]
