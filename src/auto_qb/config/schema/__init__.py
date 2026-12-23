"""配置 UI 元数据: WEB UI 图形化配置编辑器的唯一描述来源(纯声明, 无副作用)

包拆分结构(2026-09-15 大文件拆分批次二):
- fields.py     Field/Group/Plugin 数据类 + 控件 kind 与选项常量(零依赖)
- trackers.py   站点段字段(HR 输出字段/站点 hr/站点字段)
- rules.py      规则字段 + 条件/动作插件表
- groups.py     GROUPS 顶层分组表(左导航 6 分组; 日志/WebUI/通知 已并入 basic, 2026-09-26)
- __init__.py   访问函数(config_fields/schema_payload 等) + 全量重导出

职责:
- 描述 config 顶层每个可编辑键的展示方式(分组/标签/控件类型/单位/枚举/帮助/必填)
- 描述 trackers 站点段与站点 hr 段字段
- 描述规则级字段与全部条件/动作插件的 spec 结构

设计约束(与 memory-bank/conventions.md 一致):
1. **不承载正确性规则**: 合法性唯一入口仍是 config.validate_config(本模块只做输入提示与控件选择),
   前端提交的仍是 YAML 形状树, 由 load_config 走与启动完全相同的校验路径。
2. **键集合必须与 validation.KNOWN_*_KEYS 完全一致** —— 由 tests/test_config_schema.py 守卫,
   新增配置键若忘记登记此处, 守卫测试直接失败(保证"每一项配置都可图形化")。
3. **插件表必须覆盖 registry 注册的全部插件** —— 同样由守卫测试保证(13 条件 / 12 动作;
   W5 起本表从 registry 条目按名派生, 见 plugin_table)。
4. 热重载级别不在此声明: 三张手写级别表(L0/L1/L2)已随 hot-reload-simplify W4 退役,
   现由 config/impact.py 的 R 级重启闸(RESTART_SECTIONS)+ 各消费模块 apply 自判承载
   (换对象即生效为默认语义), 避免双份维护。

字段键名与 YAML 空间一致(标量全为字符串), 前端持有的树即磁盘 YAML 的同构表示。
"""
from typing import Any, Dict, Tuple

from .fields import (
    CHECKING_BASIC,
    CHECKING_MODES,
    DELETED_ALLOWED_ACTIONS,
    EXECUTE_ONCE,
    Field,
    Group,
    HR_MODES,
    ITEM_KINDS,
    KINDS,
    LOG_LEVELS,
    NOTIFY_CHANNELS,
    NOTIFY_LEVELS,
    ON_ERROR_DEFAULTS,
    ON_ERROR_POLICIES,
    Plugin,
    SIZE_UNITS,
    SPEC_KINDS,
    SPEED_UNITS,
    STATE_ATTRS,
    STOP_IF,
    TIME_UNITS,
    TRANSFER_AFTER_STATES,
    TRANSFER_TARGET_TYPES,
    TRIGGERS,
    UNIT_KINDS,
    VISUAL_MARKER_COLOR_SLOTS,
    VISUAL_MARKER_EFFECTS,
    VISUAL_MARKER_ICONS,
    VISUAL_MARKER_SLOT_ICONS,
    VISUAL_MARKER_SOURCES,
)
from ..visual_markers import VISUAL_MARKER_PRESETS
from .groups import GROUPS
from .hr import HR_CHECK_CHANNEL_FIELDS, HR_CHECK_FIELDS, HR_CHECK_SITES_FIELDS
from .rules import ACTION_PLUGINS, CHECKING_SECTION_FIELDS, CONDITION_PLUGINS, RULE_FIELDS
from .trackers import HR_OUTPUT_FIELDS, TRACKER_FIELDS, TRACKER_HR_FIELDS

__all__ = [
    "Field",
    "Group",
    "Plugin",
    "KINDS",
    "UNIT_KINDS",
    "TIME_UNITS",
    "SIZE_UNITS",
    "SPEED_UNITS",
    "SPEC_KINDS",
    "ITEM_KINDS",
    "LOG_LEVELS",
    "NOTIFY_LEVELS",
    "NOTIFY_CHANNELS",
    "EXECUTE_ONCE",
    "ON_ERROR_POLICIES",
    "ON_ERROR_DEFAULTS",
    "STOP_IF",
    "TRIGGERS",
    "CHECKING_BASIC",
    "CHECKING_MODES",
    "HR_MODES",
    "STATE_ATTRS",
    "DELETED_ALLOWED_ACTIONS",
    "TRANSFER_TARGET_TYPES",
    "TRANSFER_AFTER_STATES",
    "VISUAL_MARKER_SOURCES",
    "VISUAL_MARKER_EFFECTS",
    "VISUAL_MARKER_COLOR_SLOTS",
    "VISUAL_MARKER_ICONS",
    "VISUAL_MARKER_SLOT_ICONS",
    "VISUAL_MARKER_PRESETS",
    "HR_OUTPUT_FIELDS",
    "TRACKER_HR_FIELDS",
    "TRACKER_FIELDS",
    "HR_CHECK_FIELDS",
    "HR_CHECK_CHANNEL_FIELDS",
    "HR_CHECK_SITES_FIELDS",
    "RULE_FIELDS",
    "CONDITION_PLUGINS",
    "CHECKING_SECTION_FIELDS",
    "ACTION_PLUGINS",
    "GROUPS",
    "config_fields",
    "real_config_fields",
    "readonly_config_paths",
    "plugin_table",
    "schema_payload",
]


def config_fields() -> Tuple[Field, ...]:
    """全部 config 顶层字段(守卫测试与键集合导出的单一入口)"""
    return tuple(f for g in GROUPS for f in g.fields)


def real_config_fields() -> Tuple[Field, ...]:
    """对应真实配置键的顶层字段(排除 UI 专段入口)"""
    return tuple(f for f in config_fields() if not f.ui_only)


def readonly_config_paths() -> Tuple[str, ...]:
    """readonly(程序托管)字段的点路径, 不含 "config." 前缀(如 "data_dir" / "fs.path_map")

    消费方是 writer 的写盘防线(_fallback_readonly_fields): 提交树里这些路径的值回退为磁盘旧值。
    递归进非 readonly 的 object 段找嵌套叶子; readonly 段只取段路径、不再展开 —— 段整体回退时
    子树已随之覆盖(现 schema 的 fs 段与其叶子 path_map 都打标, 回退按段路径生效)。
    """
    out: list = []

    def walk(fields: Tuple[Field, ...], prefix: str) -> None:
        for f in fields:
            if f.ui_only:
                continue
            path = f"{prefix}.{f.key}" if prefix else f.key
            if f.readonly:
                out.append(path)
                continue  # readonly 段整体回退, 子树不必重复收集
            if f.kind == "object":
                walk(f.fields or (), path)

    walk(real_config_fields(), "")
    return tuple(out)


def plugin_table() -> Dict[str, Tuple[Plugin, ...]]:
    """插件元数据表: {"condition": (...), "action": (...)}
    W5/G9 派生: 表 = registry 条目**按名引用**本包声明(声明作者单点仍是 .rules 手写元组,
    方向 R6-a, 延迟导入躲 rules->config 环); 新增插件只注册 registry 一处即入表
    (演示测试验收 1.), 声明零复制。守卫测试钉住派生序 == 手写声明序。
    """
    from ...rules import registry  # 延迟导入: rules 包反向依赖 config, 顶层导入会循环

    return {"condition": registry.condition_plugins(), "action": registry.action_plugins()}


def schema_payload() -> Dict[str, Any]:
    """给 /api/config/schema 的完整载荷(热重载级别不在此, 由 API 层合并)"""
    from ..site_presets import SITE_PRESETS  # 延迟导入: schema 模块加载期不依赖具体档案数据

    return {
        "groups": GROUPS,
        "tracker_fields": TRACKER_FIELDS,
        "rule_fields": RULE_FIELDS,
        "plugins": plugin_table(),
        "constants":
            {
                "log_levels":
                    list(LOG_LEVELS),
                "notify_levels":
                    list(NOTIFY_LEVELS),
                "notify_channels":
                    list(NOTIFY_CHANNELS),
                "execute_once":
                    list(EXECUTE_ONCE),
                # 动作级错误策略(plan 26-11-01-0106 W2/G5): webui 动作卡 on_error 控件的
                # 取值域与默认值(与后端 normalize 注入的缺省同源, schema/fields 单点)
                "on_error_policies":
                    list(ON_ERROR_POLICIES),
                "on_error_defaults":
                    dict(ON_ERROR_DEFAULTS),
                # stop_if 已随 stop_following_rules_if 退役(D1, plan 26-11-01-0106 W1):
                # 前端不再提供该枚举下拉; 键面识别保留在 RULE_FIELDS/validation(升级检测)
                "triggers":
                    list(TRIGGERS),
                "checking_basic":
                    list(CHECKING_BASIC),
                "checking_modes":
                    list(CHECKING_MODES),
                "hr_modes":
                    list(HR_MODES),
                "state_attrs":
                    list(STATE_ATTRS),
                "deleted_allowed_actions":
                    list(DELETED_ALLOWED_ACTIONS),
                # WEBUI 视觉标识映射(计划 26-12-16-0230 §03① / S1, D6/D7/D9/D11):
                # 编辑器「视觉标识」卡的下拉值域 + 预置 6 项默认映射(一键恢复预置的数据源,
                # 与 models.default_visual_markers 同源 = config/visual_markers.py 单点)
                "visual_marker_sources":
                    list(VISUAL_MARKER_SOURCES),
                "visual_marker_effects":
                    list(VISUAL_MARKER_EFFECTS),
                "visual_marker_color_slots":
                    list(VISUAL_MARKER_COLOR_SLOTS),
                # D20: 图标白名单(四皮肤既有 67 个 SVG symbol) + 未配 icon 时按槽位 1..6 回落的一组内置图标
                "visual_marker_icons":
                    list(VISUAL_MARKER_ICONS),
                "visual_marker_slot_icons":
                    list(VISUAL_MARKER_SLOT_ICONS),
                "visual_marker_presets": [dict(p) for p in VISUAL_MARKER_PRESETS],
                # 内置 HR 站点档案(计划 26-09-27-1318; 双域字段见 26-09-27-1930 §3.2): 「HR 在线核实」
                # 分区站点接入卡片的数据源 —— 卡片键集合来自这里(而非配置里已存在的键), 点选启用即
                # 写入 hr_check.sites.<id>; web_domain 只派生页面地址, tracker_domain 供默认映射展示
                "hr_check_site_presets":
                    [
                        {
                            "id": p.preset_id,
                            "adapter": p.adapter,
                            "web_domain": p.web_domain,
                            "tracker_domain": p.tracker_domain,
                            "page_path": p.page_path,
                            "download_path": p.download_path,
                            "page_param": p.page_param,
                        } for p in SITE_PRESETS.values()
                    ],
            },
    }
