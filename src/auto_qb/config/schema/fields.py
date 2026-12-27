"""schema 基础件: Field/Group/Plugin 数据类 + 控件 kind 与选项常量(纯声明)

config.schema 包拆分(2026-09-15 大文件拆分批次二): 本模块无项目内依赖,
其余 schema 子模块(trackers/rules/groups)全部由它派生。
"""
from dataclasses import dataclass
from typing import Any, Optional, Tuple
# 前端渲染契约: kind 决定控件类型; 未知 kind 退化为单行文本框(向前兼容)
#   bool 开关 | int 整数 | float 小数 | str 单行 | text 多行 | password 密码
#   enum 下拉 | range 区间串(a-b 或单值) | time 时间串 | size 大小串 | speed 速度串
#   ratio 触发条件串(80%) | path 路径串
#   str_list 普通字符串列表 | pattern_list 模式列表(regex:/:ignore_case)
#   compare_size / compare_time / compare_number 比较表达式
#   object 子表单 | keyed_list 单键映射列表 | curve / trackers / rules 专段编辑器
KINDS = frozenset(
    {
        "bool",
        "int",
        "float",
        "str",
        "text",
        "password",
        "enum",
        "range",
        "time",
        "size",
        "speed",
        "ratio",
        "path",
        "str_list",
        "pattern_list",
        "compare_size",
        "compare_time",
        "compare_number",
        "object",
        "keyed_list",
        "curve",
        "trackers",
        "rules",
        "rules_ref",
    }
)

# 数值 + 单位下拉的适用 kind(前端 UNIT_OPTIONS 表与之对应): 这些 kind 的输入框
# 渲染为 "数值框 + 单位下拉", 不再让用户手写 "30M"/"10MiB" 这类复合串
UNIT_KINDS = frozenset({"time", "size", "speed"})

TIME_UNITS = ("S", "M", "H", "D")

SIZE_UNITS = ("B", "KiB", "MiB", "GiB", "TiB")

SPEED_UNITS = ("B/s", "KiB/s", "MiB/s", "GiB/s")

# 插件 spec 形态(Plugin.spec_kind), 前端据此选择控件
# expr = 单行表达式(规则条件 expr), 前端渲染为文本框, 校验由后端配置期解析给出
SPEC_KINDS = frozenset({"str", "bool", "list", "object", "enum", "speed", "expr"})

# 插件列表项编辑方式(Plugin.item_kind): str 普通串 | pattern 模式串 | tag_group 逗号分组 | state_group 状态组
ITEM_KINDS = frozenset({"str", "pattern", "tag_group", "state_group"})


@dataclass(frozen=True)
class Field:
    """一个可编辑字段的 UI 元数据

    key:        YAML 空间键名(与 validation 的已知键一致)
    kind:       控件类型(见 KINDS)
    default:    "新增条目/新建站点/新建规则"时的初始值(YAML 空间, 标量为字符串); 仅作初始值, 非校验依据
    unit:       输入框单位提示(时间/大小/速度等)
    options:    enum 的可选值
    show_if:    (同段字段 key, 触发值) —— 仅当该字段等于该值时显示(如 checking 的自定义程序路径)
    fields:     kind == "object" 时的子字段
    optional:   object 字段是否可整段省略(前端以开关控制该键存在性, 子字段随之显示/隐藏)
    ui_only:    UI 专段入口(不对应真实配置键, 如规则集 "rules" 对应动态的 *_rules 键)
    tone:       语义语调("danger"/"important") —— 破坏性/不可逆字段显式声明, 前端据此给行条纹
                与行内「?」按钮上语义色; 优先于前端 HUB_TONE 静态表, 留空 = 无语义行(中性灰)。
                只标真正破坏性的字段, "需重启"这类提示用 risk 文案即可, 不标 tone
    readonly:   程序托管字段(issue 26-09-28-2135): 展示给用户但不支持在设置页修改 —— 前端渲染
                禁用控件 + 「程序维护」标记, 后端写盘前回退为磁盘旧值(防线见 writer 的
                _fallback_readonly_fields)。只标"后端机制会覆盖/回退用户输入"的字段(程序盖章、
                R 级进程身份), 别拿它表达"改了风险大"(那是 risk 文案的职责)
    unit_default: kind 属 UNIT_KINDS 时的**首选单位**(未配置/无法解析该值时下拉框的初值)。
                  留空则前端回退到该 kind 的第一个单位; 常见值可由默认值后缀直接读出
                  (如 default="3D" -> D), 只有需要偏离默认值后缀时才显式声明
                  (如 extra_seeding_time 的 default 为 0S, 但用户习惯从 H 开始填)。
    hidden:     暂不图形化(2026-10-10): 键仍在配置契约里 —— 校验层接受、loader 读取、存量
                配置里的值原样保留 —— 只是设置页不渲染它(前端 cfgFlatten 跳过)。用于"键合法
                但在 UI 上表达不出有效差异"的字段(如 v1 的 notify.channels: 渠道值域只有
                platform 一档且等于缺省, 勾选/取消两个方向都没有可观测差异; 取消还会写出
                校验层拒绝的空列表)。**不要拿它表达"改了风险大"**(那是 risk 文案的职责),
                也不要拿它替掉校验层的键(那样存量配置会变成未知键)。
    tri_state:   三态键(report 26-10-03-0504 方案 B 阶段 1): True = 该键的显式空串('')是合法值,
                 不被 _strip_none 当作「未配置」剥掉。仅对**站点段回退链键**有意义 —— 站点 hr 段里
                 '' = 「覆盖为空」(如本站不打标), 键缺失 = 跟随全局; 全局段同名键的 '' 语义仍是
                 「使用默认值」, 照剥。剥离豁免的单点在 validation._strip_none(键集合按本声明派生,
                 tests/test_config_schema.py 守卫声明面与剥离行为一致)。bool 键不标(config 层
                 "false" 本就可与未配置区分), list 键不标(exclude_* 保持并集语义, 空 == 缺失)。
    affects:     依赖元数据(D4/P3, 26-10-17-1737 S1): 关闭/改动本字段会连带停摆的**功能标识**
                 元组(如 traffic_source.enabled -> ("global_speed_limit_curve", "rules",
                 "history_chart"))。只作前端确认框「受影响功能」清单的数据源(与 disable 文案
                 同源, 不各写一遍), **不承载正确性规则**; 留空 = 无连带功能。
    """
    key: str
    label: str
    kind: str = "str"
    default: Any = None
    unit: str = ""
    options: Tuple[str, ...] = ()
    help: str = ""
    required: bool = False
    placeholder: str = ""
    show_if: Tuple[str, str] = ()
    min: Optional[float] = None
    max: Optional[float] = None
    fields: Tuple["Field", ...] = ()
    optional: bool = False
    ui_only: bool = False
    grey_if: Tuple[str, str] = ()
    group_of: str = ""
    risk: str = ""
    tone: str = ""  # "danger"/"important"; 见类 docstring —— 前端行条纹与「?」按钮的语义色单点
    unit_default: str = ""
    open: bool = False  # object 段缺省展开态(True = 平铺不渲染折叠头; 现 schema 仅 hr_check 段在用)
    readonly: bool = False  # 程序托管字段: 见类 docstring —— 前端禁用渲染 + writer 写盘回退防线共用此标
    hidden: bool = False  # 暂不图形化: 见类 docstring —— 键仍在配置契约里, 只是不进设置页渲染
    tri_state: bool = False  # 三态键(站点级「覆盖为空」): 见类 docstring —— _strip_none 豁免按此标派生
    affects: Tuple[str, ...] = ()  # 依赖元数据(关闭它会停摆哪些功能): 见类 docstring


@dataclass(frozen=True)
class Group:
    """左侧导航分组: 一组顶层配置键(按声明顺序展示)"""
    key: str
    label: str
    help: str = ""
    fields: Tuple[Field, ...] = ()
    icon: str = ""  # sprite symbol id(如 i-settings); 空 = 前端用默认图标


@dataclass(frozen=True)
class Plugin:
    """条件/动作插件 UI 元数据

    spec_kind: 单值 "str" | 开关 "bool" | 列表 "list" | 子表单 "object" | 枚举 "enum" | 速度 "speed"
    item_kind: spec_kind == "list" 时列表项的编辑方式(见 ITEM_KINDS)
    options:   spec_kind == "enum" 时的可选值
    fields:    spec_kind == "object" 时的子字段
    """
    name: str
    label: str
    kind: str  # condition | action
    spec_kind: str
    help: str = ""
    item_kind: str = ""
    options: Tuple[str, ...] = ()
    placeholder: str = ""
    fields: Tuple[Field, ...] = ()
    risk: str = ""  # 非空 = 高风险插件(前端在卡片头显示醒目警示)


# ---------- 枚举/取值域常量: 全仓单点(issue 26-10-11-0031) ----------
# 本模块是纯声明层, 以下取值域常量由 config/validation 与 rules/expr/env 引用派生 ——
# 同一事实不再第二份手写; 一致性由 tests/test_config_schema.py 的单源守卫(is 断言)钉住。

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")

NOTIFY_LEVELS = ("INFO", "WARNING", "ERROR")

NOTIFY_CHANNELS = ("platform", )  # v1 仅平台原生单渠道(按运行平台自动分派; 多渠道按 traffic_source 同模式演进)

# relocate.verify 校验口径(计划 26-10-18-1604 §3.7): size = 文件数+总大小对齐(默认);
# sample = 抽样 SHA1(更严, 更慢)。取值域单点在本表 —— validation/schema 两处引用同一对象。
RELOCATE_VERIFY_MODES = ("size", "sample")

# relocate.pending_tag 的保留命名空间(计划 26-11-04-1042 P3): 标签只是 qB 侧镜像,
# 仅写不读; 固定前缀避免与用户自定义标签/规则 remove_tags 相互污染。
RELOCATE_TAG_NS = "zRelocate"

# WEBUI 视觉标识映射(计划 26-12-16-0230 §03①, D6/D9/D11/D12; 26-12-23-1850 D20):
# 取值域单点在本表 —— validation/sections 与 schema payload 引用同一对象(枚举族单源守卫钉 is 断言)。
# - 源: tag(标签) | category(分类), 仅纳入映射的 tag/分类才有视觉(D1 路线 A: 吃 qB tag)
# - 效果: 枚举制, v1 仅 background(底色); 旧配置缺字段自动回落 background(D9)
# - 色号: 色号槽位制 1~6(固定色板), 逐主题取色在 S4 的色号原值表; 优先级 = 列表顺序(D12, 零新字段)
# - 图标: 可选 icon, 白名单 = 四皮肤 index.html SVG sprite 的 67 个 symbol id(去 "#" 前缀),
#   逐皮肤逐字相等; 不新造 sprite、禁 emoji/图形符号(D20)。未配 icon 的条目按色号槽位
#   1..6 自动分配 VISUAL_MARKER_SLOT_ICONS 中对应内置图标(逐槽互异, 旧配置零影响)。
VISUAL_MARKER_SOURCES = ("tag", "category")
VISUAL_MARKER_EFFECTS = ("background", )
VISUAL_MARKER_COLOR_SLOTS = ("1", "2", "3", "4", "5", "6")
VISUAL_MARKER_ICONS = (
    "i-arrow-down",
    "i-arrow-up",
    "i-bell",
    "i-bolt",
    "i-calendar",
    "i-cards",
    "i-caret",
    "i-chart",
    "i-check",
    "i-check-circle",
    "i-chevron",
    "i-chevron-up",
    "i-clock",
    "i-close",
    "i-columns",
    "i-copy",
    "i-download",
    "i-drag",
    "i-ellipsis",
    "i-external",
    "i-eye",
    "i-eye-off",
    "i-filter",
    "i-folder",
    "i-folder-open",
    "i-gauge",
    "i-globe",
    "i-hash",
    "i-hdd",
    "i-history",
    "i-hourglass",
    "i-hr",
    "i-inbox",
    "i-info",
    "i-layers",
    "i-link",
    "i-list",
    "i-lock",
    "i-monitor",
    "i-orbit",
    "i-panel",
    "i-pause",
    "i-pencil",
    "i-percent",
    "i-play",
    "i-plus",
    "i-prism",
    "i-pulse",
    "i-refresh",
    "i-search",
    "i-select-all",
    "i-settings",
    "i-shield",
    "i-sliders",
    "i-sort",
    "i-spark",
    "i-tag",
    "i-timer",
    "i-traffic",
    "i-trash",
    "i-trash-x",
    "i-turtle",
    "i-tv",
    "i-undo",
    "i-upload",
    "i-warn",
    "i-x-circle",
)
# 槽位回落图标(索引 = 色号槽位 1..6 - 1; 与 6 项预置图标同序, 每项互异)
VISUAL_MARKER_SLOT_ICONS = (
    "i-trash",
    "i-spark",
    "i-play",
    "i-shield",
    "i-hourglass",
    "i-check",
)

# 种子转移(计划 26-10-31-0306 §03/D10): 目标下载器类型枚举(qb 先行, tr 留接口 stub)
# 与转移后状态单选(keep = 保持原状态[默认] / paused = 统一暂停, D9)。
# 取值域单点在本表 —— validation/sections 与 schema 声明引用同一对象。
TRANSFER_TARGET_TYPES = ("qb", "tr")
TRANSFER_AFTER_STATES = ("keep", "paused")

EXECUTE_ONCE = ("never", "once", "daily", "hourly")

# 动作级错误策略(plan 26-11-01-0106 W2/G5): 每动作 on_error = {policy, retries, backoff}
# - stop(默认) = 现行「失败即止」; continue 替代已退役的 ignore_next_action_error 布尔(D1 无运行时映射);
#   retry = 任务级 requeue(失败动作挂断点, 按 backoff 推迟下次到期, 最多 retries 次, 耗尽后按 stop 收场)
# - 取值域与缺省值单点在本表 —— compat(normalize 注入)/validation(fail-fast)/schema payload 三处引用同一对象
ON_ERROR_POLICIES = ("stop", "continue", "retry")

# on_error 缺省值(保守默认 = 现状行为): policy stop 即现行语义, retries/backoff 仅 policy=retry 时消费;
# normalize 单点对缺省 on_error 注入本表快照(补齐缺省字段), webui 控件默认值同源
ON_ERROR_DEFAULTS = {"policy": "stop", "retries": 3, "backoff": 60}

# evaluation 引擎参数(plan 26-11-01-0106 W4/D4): 规则级可选键, 只留 schema 枚举位 ——
# 默认 all = 现状(每规则每种子独立任务, 无「后续规则」链, 每轮完整求值并执行全部动作);
# first_match 为占位键值不实现(D4 拍板): 校验放行键位先占坑, 引擎对非 all 值显式 warning
# 按 all 处理(rule-system/rules-and-triggers.md 注明), 后续实现首中即停时键面零改动。
EVALUATION_MODES = ("all", "first_match")

STOP_IF = ("conditions-met", "conditions-not-met", "action-failed", "all-actions-succeed", "always", "never")

TRIGGERS = (
    "interval",
    "on_torrent_added",
    "on_torrent_deleted",
    "on_torrent_state_enum_changed",
    "on_torrent_field_changed",
)

# on_torrent_field_changed 可监听字段白名单(v1, 计划 26-09-27-1438 D2): state 已有专属触发时机,
# amount_left 高频变化事件化即噪音, 均不入列。
# W5/G10 起**声明源 = registry 条件条目的 watchable_field**(与条件名同源), 本表冻结为
# 双跑对账基准(test_registry_derived 钉住派生 == 本表); 消费面走 registry 派生访问器。
FIELD_WATCH_ALLOWED = ("tags", "category")

CHECKING_BASIC = ("filelist", "piecehashes", "custom")

CHECKING_MODES = ("skip-checking", "full-checking")

HR_MODES = ("condition-met", "condition-not-met", "satisfied")

# state 条件的 is_* 类别属性(qB TorrentState 语义; validation._validate_state_condition_spec
# 的报错文案与 rules/expr/env 的取值名表都从本表派生)
STATE_ATTRS = ("is_downloading", "is_uploading", "is_complete", "is_checking", "is_stopped", "is_paused", "is_errored")

# on_torrent_deleted 允许的动作白名单: 删除后种子无活现场, 现存动作几乎都对已删种子无意义,
# 仅允许"不依赖活现场"的只读/记录类动作(如 print_torrent_details)。未来通知/记录类动作加入此集合。
# 空集合 = 禁止任何动作(on_torrent_deleted 仅作语义占位)。其它触发时机不设白名单(全部动作可用)。
# W5/G11 起**声明源 = registry 动作条目的 deleted_ok**(兼容声明进条目), 本表冻结为
# 双跑对账基准(test_registry_derived 钉住派生 == 本表); 消费面走 registry 派生访问器。
DELETED_ALLOWED_ACTIONS = ("print_torrent_details", )

# 流量来源与自动化口径(plan 26-12-20-2238 §03 D11/D13): 取值域单点在 schema.fields,
# validation/sections 与 schema/groups 引用同一对象(与其余枚举族同纪律)。
TRAFFIC_SOURCE_PROVIDERS = ("traffic_monitor", "global_traffic_monitor", "global_traffic_monitor_cpp")
TRAFFIC_CALIBERS = ("wan", "total")
