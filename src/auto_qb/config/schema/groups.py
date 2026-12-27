"""schema 顶层分组: GROUPS 表(左导航分组, 顺序即表单顺序)"""
from typing import Tuple

from ...infra.versioning import CURRENT_VERSIONS
from .fields import (
    Field,
    Group,
    LOG_LEVELS,
    NOTIFY_CHANNELS,
    NOTIFY_LEVELS,
    RELOCATE_VERIFY_MODES,
    TRAFFIC_CALIBERS,
    TRAFFIC_SOURCE_PROVIDERS,
)
from .hr import HR_CHECK_FIELDS
from .trackers import HR_OUTPUT_FIELDS

GROUPS: Tuple[Group, ...] = (
    Group(
        "basic",
        "基础",
        "qB 连接、运行节奏与 WebUI / 日志 / 通知",
        fields=(
            Field(
                "qbittorrent",
                "qBittorrent",
                "object",
                help="auto-qb 通过 qB 的 Web UI 连接并管理种子(需在 qB 中开启 Web UI)",
                fields=(
                    Field(
                        "host",
                        "主机",
                        "str",
                        default="127.0.0.1",
                        required=True,
                        placeholder="127.0.0.1",
                        help="qB 所在机器的 IP; 本机运行保持 127.0.0.1"
                    ),
                    Field(
                        "port",
                        "端口",
                        "int",
                        default="8080",
                        required=True,
                        min=1,
                        max=65535,
                        help="qB Web UI 的端口(qB 设置 → Web UI 里可查)"
                    ),
                    Field("username", "用户名", "str", default="", help="qB Web UI 的登录用户名"),
                    Field("password", "密码", "password", default="", help="qB Web UI 的登录密码"),
                    Field(
                        "api_key",
                        "API Key",
                        "password",
                        default="",
                        help="qB 5.x Web UI 的 API Key(设置 → Web UI 里可查); 非空时优先使用, 无需密码"
                    ),
                )
            ),
            Field(
                "main_tick",
                "主循环间隔",
                "time",
                default="2S",
                required=True,
                help="自动管理的心跳频率: 种子状态变化与到期的任务都按它刷新; 不能为 0",
            ),
            Field(
                "sync_interval",
                "种子状态同步间隔",
                "time",
                default="1.5S",
                help=(
                    "只刷新种子状态/速度的节拍; 比主循环更密(默认 1.5 秒, 与 qB 自带 WebUI 的 1500ms 同量级), "
                    "但不跑任务、不预取 tracker、不建搜索索引 —— 那些仍按主循环间隔, 避免 qB 请求被放大。 "
                    "大于主循环间隔时按主循环间隔生效"
                ),
            ),
            Field(
                "state_save_interval",
                "状态周期落盘间隔",
                "time",
                default="120S",
                help=(
                    "运行状态(state.json)的周期落盘间隔: 崩溃/强杀/断电等非优雅终止时最多丢这么多秒的运行期状态, "
                    "优雅退出仍立即落盘。0 = 关闭(仅优雅退出时落盘, 旧行为); 下限 30 秒 —— "
                    "状态变更频率是小时~天级, 更激进的间隔只会放大磁盘写入"
                ),
            ),
            Field(
                "max_tasks_per_tick",
                "每轮最大任务数",
                "int",
                default="20",
                min=1,
                help="一轮最多执行多少个到期的自动化任务; 太大单轮耗时长(界面/响应变钝), 保持默认即可",
            ),
            Field(
                "interval",
                "内置任务间隔",
                "time",
                default="60S",
                help="维护/全局清理/曲线等内置任务的执行周期; 以上一轮到期时刻起算, 执行耗时不计入, 不会越跑越密",
            ),
            Field(
                "data_dir",
                "运行时数据目录",
                "path",
                default="auto-qb-data",
                help="运行状态、日志、跳检备份等文件的存放目录(相对启动时的工作目录, 或绝对路径)",
                risk="修改后需重启进程才生效",
                readonly=True,  # R 级(进程身份): 保存时回退磁盘旧值, 只能在配置文件中改(issue 26-09-28-2135)
            ),
            Field(
                "state_file",
                "状态文件",
                "path",
                default="",
                help="运行状态存档(重启后接着上次进度继续); 省略整键 = <data_dir>/state.json。WebUI 中本项只读, 调整需直接编辑 YAML 并重启",
                risk="修改后需重启进程才生效",
                readonly=True,  # R 级(进程身份): 同 data_dir, 保存时回退磁盘旧值
            ),
            Field(
                "schema_version",
                "配置 schema 版本",
                "int",
                # 默认派生版本链单点(issue 26-10-11-0032): 不再手写 "1"(与真实版本已漂移) ——
                # 与 writer._stamp_schema_version 盖的章同源(infra.versioning.CURRENT_VERSIONS)
                default=str(CURRENT_VERSIONS["config"]),
                min=1,
                help="配置文件格式版本标记(升级链, 计划 26-09-26-0506): 旧版本配置加载时自动逐级迁移, 无需手写",
                risk="文件格式标记, 程序保存时自动盖章 —— 请勿手改",
                readonly=True,  # 程序盖章(_stamp_schema_version 无条件覆盖): 手改必然被盖掉
            ),
            # ↓ 日志 / WEB UI / 通知 三个短段并入常规组(2026-09-26 用户要求: 设置首页少几张卡, 设置页不再单列);
            #   不声明 open —— 三段在「常规」分区页里经 hubBlocks 各自成块、永远展开(2026-09-28 用户要求:
            #   分类名要显性, 「常规/日志」而不是并入「常规/常规」; 不折叠保持 2026-09-15 平铺诉求)
            Field(
                "log",
                "日志",
                "object",
                help="落盘轮转与格式",
                fields=(
                    Field(
                        "level",
                        "日志等级",
                        "enum",
                        default="INFO",
                        options=LOG_LEVELS,
                        help="日志落盘 / 控制台的详细程度: DEBUG 最详细, CRITICAL 只记严重错误。只影响输出 —— 是否推送通知只看「通知 → 最低通知级别」"
                    ),
                    Field("file", "日志文件", "path", default="", help="留空 = <data_dir>/logs/auto-qb.log"),
                    Field(
                        "max_bytes",
                        "轮转大小",
                        "size",
                        default="10MiB",
                        unit_default="MiB",
                        help="单个日志文件写满就另起新文件(保留 5 个旧备份), 防止日志无限膨胀"
                    ),
                    Field(
                        "format",
                        "日志格式",
                        "str",
                        default="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                        help="日志行的格式模板(Python logging 格式串); 不熟悉保持默认即可",
                    ),
                )
            ),
            Field(
                "web",
                "WebUI",
                "object",
                help="图形界面的监听与鉴权",
                fields=(
                    Field("enabled", "启用", "bool", default="false", help="启用后可在浏览器打开 主机:端口 管理种子与配置(默认关闭)"),
                    Field(
                        "host",
                        "监听地址",
                        "str",
                        default="127.0.0.1",
                        help="保持 127.0.0.1 = 仅本机可访问",
                        risk="改成 0.0.0.0 会把可暂停/删除种子的管理界面暴露给局域网其他设备",
                    ),
                    Field(
                        "port", "监听端口", "int", default="8080", min=1, max=65535, help="WebUI 的端口; 若与 qB Web UI 相同请改开一个"
                    ),
                    Field(
                        "token",
                        "访问密钥",
                        "password",
                        default="",
                        help="登录 WebUI 用的密钥; 仅限 ASCII 字符(含非 ASCII 会被校验拒绝); 留空 = 首次启动随机生成, 存到状态文件同目录(默认即 data_dir)的 web.token; 启动日志只提示文件路径, 密钥内容不打印"
                    ),
                    Field(
                        "skip_local_verify",
                        "跳过本地验证",
                        "bool",
                        default="false",
                        help="本机(127.0.0.1)打开 WebUI 免输入访问密钥; 远程访问仍需密钥",
                        risk="仅对本机连接生效, 对外暴露(host 非本机)仍强制鉴权; 开启弱化本机安全边界",
                    ),
                    # skip_check_menu(计划 26-10-20-0024 W4, D6): 渲染面从「常规」分区 web 块
                    # 迁入设置页新卡「WebUI」(与 ctx_menu 定制块同卡, 作为后续 webui 设置的新家)。
                    # 打 hidden 而不是从 schema 摘掉: 键仍在配置契约里(校验接受 / loader 读 /
                    # 存量配置里的值原样保留), 只是不进通用编辑树 —— 摘掉会被键面守卫判成"删键"。
                    # !迁移注意: 老块(常规分区 web 块)里该项不再出现, 不是功能没了, 是新卡里那个
                    # 同一个键(help 文案指路); fail-closed 语义与后端 403 兜底一字不变。
                    Field(
                        "skip_check_menu",
                        "右键菜单显示跳检",
                        "bool",
                        default="false",
                        hidden=True,
                        help="开启后种子右键菜单(单选/单组/多选)显示跳检项, web 端点同步放行; 关闭时菜单不显示且端点拒绝(fail-closed), 规则源的跳检不受影响; 本开关在设置页「WebUI」卡(与右键菜单定制同卡)",
                    ),
                    # ctx_menu(右键菜单用户布局, 计划 26-10-20-0024): 结构是数据不是 UI 元数据
                    # (四支 × 两层 × 项 id 列表), 通用编辑树表达不了; 定制 UI 在设置页新卡「WebUI」
                    # 的客户端块里(与快捷键分区同款), 读写走 cfg.tree.web.ctx_menu 整对象替换。
                    # 故打 hidden 而不是从 schema 摘掉: 键仍在配置契约里(校验接受 / loader 读 /
                    # 存量配置里的值原样保留), 只是不进通用编辑树渲染 —— 摘掉会被键面守卫判成"删键"。
                    Field(
                        "ctx_menu",
                        "右键菜单布局",
                        "object",
                        hidden=True,
                        help="右键菜单四支(单组/单种子/整集整剧/多选批量)的用户布局: 重排/显隐/一级与「更多操作」次级间移动; 在设置页「WebUI」卡定制; 缺省 = 默认布局",
                    ),
                    # transfer(种子转移, 计划 26-10-31-0306 W1): targets 列表(名称/类型/地址/凭据/
                    # 启用/per-target 字段集/转移后状态/跳过校验/路径映射)是用户自定条目的列表结构,
                    # 通用编辑树表达不了 —— 与 ctx_menu 同款: 打 hidden, 键仍在配置契约里(校验接受 /
                    # loader 读), 专卡编辑器(设置页「WebUI」卡目标编辑器)在后续任务落地。
                    Field(
                        "transfer",
                        "种子转移",
                        "object",
                        hidden=True,
                        help="把种子任务原样转移到其它下载器(移动任务、不动数据): targets 列表每个目标各配 "
                        "名称/类型(qb/tr)/地址/用户名/密码/API Key/启用开关/per-target 字段集(保存路径锁死必开, "
                        "超级做种默认关)/转移后状态(保持原状态/统一暂停)/跳过校验/路径映射; "
                        "目标编辑器在设置页「WebUI」卡; 缺省空表 = 未配置任何目标, 功能不可用",
                    ),
                    # visual_markers(WEBUI 视觉标识映射, 计划 26-12-16-0230 §03① / S1, D6/D8/D9/D11/D12;
                    # 26-12-23-1850 D20 加可选 icon):
                    # 结构 {markers: [{source: tag|category, value, name, color: 1~6, effect: background,
                    # icon?: 白名单 SVG symbol}]}, 列表序即优先级 —— 是数据不是 UI 元数据, 通用编辑树
                    # 表达不了(与 ctx_menu/transfer 同款): 打 hidden 保留在配置契约里(校验接受 / loader 读 /
                    # 存量值保留), 专用编辑器在设置页「WebUI」卡(shared/visual_markers.js +
                    # tpl/visual-markers.html); 摘掉会被键面守卫判成删键。
                    Field(
                        "visual_markers",
                        "视觉标识",
                        "object",
                        hidden=True,
                        help="WEBUI 主表行底色的视觉标识映射: 把指定标签/分类映射成色号标识, 列表顺序即优先级; "
                        "可选 icon 复用四皮肤既有 SVG symbol 白名单(未配按色号槽位自动分配内置图标); "
                        "缺省 = 6 项系统预置(待删/特殊/在追/珍藏/暂缓/看过, 只预置定义不预建 qB tag), "
                        "清空列表 = 零视觉变化; 编辑器在设置页「WebUI」卡",
                    ),
                )
            ),
            Field(
                "notify",
                "通知",
                "object",
                help="WARNING 及以上日志推送平台原生通知",
                fields=(
                    Field("enabled", "启用", "bool", default="false", help="开启后程序消息(出错/危险情况等)按系统原生通知推送, 无需额外配置"),
                    Field(
                        "min_level",
                        "最低通知级别",
                        "enum",
                        default="ERROR",
                        options=NOTIFY_LEVELS,
                        grey_if=("enabled", "true"),
                        help="日志达到该级别才推送(默认 ERROR = 只推真正危险; 排障时可临时调低)",
                    ),
                    Field(
                        "quiet_hours",
                        "免打扰时段",
                        "str",
                        default="",
                        placeholder="23:00-08:00",
                        grey_if=("enabled", "true"),
                        help="该时段内不推送(可跨午夜); 留空 = 全天推送"
                    ),
                    Field(
                        "max_per_hour",
                        "每小时上限",
                        "int",
                        default="20",
                        min=1,
                        grey_if=("enabled", "true"),
                        help="每小时最多推送的条数, 超出丢弃(防刷屏)"
                    ),
                    Field(
                        "dedup_window",
                        "去重窗口",
                        "time",
                        default="10M",
                        grey_if=("enabled", "true"),
                        help="该窗口内「同一来源 + 同级别 + 消息开头 80 字相同」的通知只推第一条, 避免重复轰炸; 0 = 不去重",
                    ),
                    # notify.channels(通知渠道)暂不图形化(2026-10-10 报障): v1 渠道值域只有
                    # platform 一档, 而 loader 缺省即 ["platform"] —— 设置页的勾选框两个方向都
                    # 表达不出有效差异: 勾选 = 写一条与缺省等价的键; 取消 = 写空列表, 既与"键
                    # 缺失"不同构(脏标记消不掉), 又被校验层以「必须是非空列表」拒绝保存。
                    # 故打 hidden 而不是从 schema 摘掉: 键仍在配置契约里(校验接受 / loader 读 /
                    # 存量配置里的值原样保留), 只是不进设置页渲染 —— 摘掉会被键面守卫判成"删键"
                    # (破坏性变更, 要抬版本 + 写迁移)。等多渠道(webhook/邮件/Telegram, 想法.md)
                    # 落地: 去掉 hidden 即可恢复(那时空列表才有"一个都不选"的语义, 且要同步放开
                    # 校验层的非空约束)。
                    Field(
                        "channels",
                        "通知渠道",
                        "keyed_list",
                        default=["platform"],
                        options=NOTIFY_CHANNELS,
                        grey_if=("enabled", "true"),
                        hidden=True,
                        help="当前仅支持系统原生通知(Windows/macOS/Linux)"
                    ),
                )
            ),
        ),
        icon="i-settings",
    ),
    # 站点排第二(2026-10-06 用户要求): 紧跟「常规」, 日常最常改的分区前置;
    # 顺序即设置首页卡片顺序(hubCards 直接按 schema.groups 渲染, 见 config_hub.js)
    Group(
        "trackers",
        "站点",
        "站点匹配、标签、限速与 HR",
        fields=(Field("trackers", "站点列表", "trackers", default={}, help="按 tracker 域名匹配种子; 未配置的站点不做任何管理"), ),
        icon="i-globe",
    ),
    Group(
        "maintenance",
        "自动化",
        "标签/分类/HR/辅种分组管理",
        fields=(
            Field(
                "remove_similar_tags",
                "删除类似标签",
                "bool",
                default="false",
                help="自动清理与站点标签仅大小写不同的重复变体(站点标签 HHan 保留, 种子上的 hhan 被摘除); 站点配置里可单独覆盖"
            ),
            Field(
                "maintenance_tag_mode",
                "维护 tags 节奏",
                "enum",
                default="interval",
                options=("interval", "on_change"),
                help="站点 tags 维护(补打站点标签/清理移除标签/相似标签清理)的执行时机: "
                "interval = 每个内置任务间隔执行一次(默认, 行为不变); "
                "on_change = 种子添加时执行一次, 之后仅在种子的 tags 被程序之外改动时重新检查 —— "
                "省掉无变化轮次里的 qB 往返。HR 标签/分类部分不受此开关影响, 恒按周期执行"
            ),
            Field(
                "skip_checking_tag",
                "跳检标签名",
                "str",
                default="zSkipChecked",
                help="跳检成功的种子会打上此标签(表示未经哈希校验); 查找跳检参考种子时会排除它们, 防止错误扩散; 留空 = 不启用",
            ),
            Field(
                "grouping",
                "辅种分组",
                "object",
                help="把指向相同文件的种子(辅种)归为一组: 统一检查缺文件, 发现异常整组暂停, 避免重复下载",
                fields=(
                    Field("enabled", "启用分组", "bool", default="true", help="开启后按组(而不是单个种子)做缺文件检查"),
                    Field(
                        "check_missing_files",
                        "启用缺文件检查",
                        "bool",
                        default="true",
                        grey_if=("enabled", "true"),
                        help="核对组内文件是否还在磁盘上; 缺失则整组暂停并打标签",
                    ),
                    Field(
                        "missing_tag",
                        "缺文件标签",
                        "str",
                        default="MISSING",
                        grey_if=("enabled", "true"),
                        help="发现缺文件时给组内每个种子添加的标签",
                    ),
                    Field(
                        "cross_group_conflict_check",
                        "跨组文件交叉检查",
                        "bool",
                        default="false",
                        grey_if=("enabled", "true"),
                        help="开启后检测不同辅种组的文件指向同一磁盘物理文件（部分重叠/大小写/别名目录），警告并暂停涉事下载方；默认关闭",
                    ),
                )
            ),
            Field(
                "download_fuse",
                "下载保险丝",
                "object",
                help="已完成种子出现下载流量时先用低限速兜底, 连续确认后暂停并打标, 防止「已完成却被重新拉取」的重复下载; "
                "整段缺省 = 功能未启用(默认关闭, 行为与今天一致)",
                fields=(
                    Field(
                        "enabled",
                        "启用",
                        "bool",
                        default="false",
                        help="总开关; 默认关闭 = 不增加任何 qB 读写与判断",
                    ),
                    Field(
                        "download_limit",
                        "哨兵限速",
                        "speed",
                        default="13KiB/s",
                        grey_if=("enabled", "true"),
                        help="检测到已完成种子有下载流量时先压到的限速(>0、整数 KiB、KiB 数为奇数、<=1024KiB; 0 = 不限速, 不接受)",
                    ),
                    Field(
                        "confirm_ticks",
                        "确认拍数",
                        "int",
                        default="3",
                        min=1,
                        max=20,
                        grey_if=("enabled", "true"),
                        help="连续多少拍检测到 dlspeed > 0 才判定为真实下载并暂停; 1 = 首拍即暂停",
                    ),
                    Field(
                        "fuse_tag",
                        "保险丝标签",
                        "str",
                        default="zFusePaused",
                        grey_if=("enabled", "true"),
                        help="触发保险丝后给种子添加的标记标签; 有此标签的种子不会重复暂停",
                    ),
                )
            ),
            Field(
                "relocate",
                "整组迁移",
                "object",
                help="把辅种组整体搬到新目录(如腾挪盘位), 搬完用文件链接/目录别名让旧路径继续可读, "
                "搬迁落位只记账, 由回收 daemon 在 qB 下线窗口批量改写 fastresume 收尾, qB 重启后成员原生加载新路径; "
                "收尾窗(armed/rewritten)的组可直接再迁; fastresume 收尾依赖本段 bt_backup 键(留空 = 迁移预检拒绝)。"
                "本段热重载即生效, 不需要重启进程; **推荐以管理员身份运行 auto-qb**, 可免去每次迁移的 UAC 确认。"
                "整段缺省 = 功能未启用(默认关闭, 三个入口逐字节保持现状)",
                fields=(
                    Field(
                        "enabled",
                        "启用",
                        "bool",
                        default="false",
                        help="总开关; 关闭时 WebUI「移动位置」/规则 move_to/添加对话框三条入口都不提供迁移能力",
                    ),
                    Field(
                        "alias_file_threshold",
                        "目录别名文件数阈值",
                        "int",
                        default="8",
                        min=1,
                        grey_if=("enabled", "true"),
                        help="组内文件数达到该值、且目录确为本组专属(二次确认)时才用目录别名(整目录一条链接); "
                        "文件数不足或目录不专属 ⇒ 逐文件建链接",
                    ),
                    Field(
                        "hard_max_links",
                        "逐文件链接硬上限",
                        "int",
                        default="2000",
                        min=1,
                        grey_if=("enabled", "true"),
                        help="逐文件链接条数硬上限; 超过且无法用目录别名时拒绝执行(防一次建出上千条链接)",
                    ),
                    Field(
                        "verify",
                        "迁移校验口径",
                        "enum",
                        default="size",
                        options=RELOCATE_VERIFY_MODES,
                        grey_if=("enabled", "true"),
                        help="size(默认)= 目标侧文件数与总大小和源侧对齐即通过; sample = 抽样 SHA1(更严, 更慢)",
                    ),
                    Field(
                        "allow_uac",
                        "允许 UAC 提权",
                        "bool",
                        default="true",
                        grey_if=("enabled", "true"),
                        help="需要建符号链接而权限不足时允许弹 UAC 提升; 关闭 = 直接拒绝、不弹窗。"
                        "**推荐以管理员身份运行 auto-qb**, 可免去每次迁移的 UAC 确认",
                    ),
                    Field(
                        "move_stall_timeout",
                        "停滞判超时",
                        "time",
                        default="10M",
                        unit_default="M",
                        grey_if=("enabled", "true"),
                        help="目标位置体积不增长、且 qB 不在移动状态超过该时长 ⇒ 判迁移失败(只删已建链接, 不自动搬回)",
                    ),
                    Field(
                        "move_warn_after",
                        "耗时提示阈值",
                        "time",
                        default="2H",
                        unit_default="H",
                        grey_if=("enabled", "true"),
                        help="超过该时长仍在搬 ⇒ 只提示「已超预期」, 不判失败",
                    ),
                    Field(
                        "low_space_warn",
                        "目标卷低空间告警",
                        "size",
                        default="10GiB",
                        unit_default="GiB",
                        grey_if=("enabled", "true"),
                        help="别名目标卷剩余空间低于该值时告警(只告警, 不暂停); 填 0 = 不告警",
                    ),
                    Field(
                        "assume_shared",
                        "声明已共享文件系统",
                        "bool",
                        default="false",
                        grey_if=("enabled", "true"),
                        help="显式声明 qB 与 auto-qb 已共享文件系统: 跳过同机探测, 回执将标注未经 auto-qb 验证"
                        "(由用户承担风险); 默认关闭 = 多成员组首次迁移前照常做一次性强探测",
                    ),
                    Field(
                        "pending_tag",
                        "待收尾镜像标签",
                        "str",
                        default="",
                        grey_if=("enabled", "true"),
                        help="可选: 迁移进入待收尾(armed)时给组内种子打上此标签, 进入终态时摘除, 便于在 qB 界面直接识别。"
                        "标签只写不读 —— 迁移状态仍以 auto-qb 自身记录为准, 用户手动删除标签不影响判断; "
                        "必须落在保留命名空间(以 zRelocate 开头, 如 zRelocatePending); 留空(默认)= 不打标签, 零额外 qB 写",
                    ),
                    # bt_backup(计划 26-11-11-0259 S1 收编, 原顶层 bt_backup 表退役): 单实例标量。
                    # qB 的 WebAPI 不暴露 BT_backup 路径, 也不可跨文件系统读取 —— 本程序与 qB 同机
                    # 时可推导/探测, 远程 qB 须手写(计划 §2.3 可探测性矩阵)。
                    # S4 起打 hidden(语义 = 组件接管渲染, 与 web.transfer/ctx_menu 同款): 设置页
                    # 「整组迁移」块内嵌专用编辑器(单路径输入 + 自动探测按钮 + 证据展示)是唯一
                    # 编辑面; 不打 hidden 则通用编辑树与本编辑器同键双输入框。
                    Field(
                        "bt_backup",
                        "BT_backup 目录",
                        "path",
                        default="",
                        grey_if=("enabled", "true"),
                        hidden=True,
                        help="qB 的 BT_backup 目录(fastresume 收尾改写用): 留空 = fastresume 收尾未启用; "
                        "可在设置页自动探测; qB 与本程序不同文件系统时须手写",
                    ),
                    Field(
                        "foreign_torrent",
                        "外部旧路径种子处置",
                        "bool",
                        default="true",
                        grey_if=("enabled", "true"),
                        help="IYUU 等外部工具经 qB 按旧路径加进来的辅种种子(relocate 整组迁移改过路径后): "
                        "收尾窗内到达的自动零破坏纳入在途收尾, 收尾后到达的只通知不动(含数据现位置提示); "
                        "全程不删种/不重加/不跳检/不自动校验。关闭 = 不侦测不处置(行为与无此功能一致); "
                        "处置以「旧路径命中 + 文件清单一致」为前提, 清单不一致只告警",
                    ),
                ),
            ),
            Field(
                "fs",
                "文件访问(容器部署)",
                "object",
                default=None,
                optional=True,
                help="下载目录路径映射(fs.path_map, plan 26-09-27-1407): 容器部署且挂载点与 qB 报回的保存路径不一致时配置; "
                "宿主直跑 / Linux 同路径挂载留空 = 完全现状。修改后需重启进程才生效",
                readonly=True,  # R 级段(文件访问层单例构造期一次): 整段保存时回退磁盘旧值, WebUI 只读展示
                fields=(
                    Field(
                        "path_map",
                        "路径映射表",
                        "text",
                        default="",
                        help="在 config.yml 按 YAML 列表编辑(WebUI 只读展示): 每条 {from: qB 报回的宿主路径前缀, "
                        "to: 本容器挂载点}, 如 from: \"D:/Downloads\" / to: \"/mnt/downloads\"。配好映射后缺文件扫描/跳检前置/"
                        "exists()/disk_*()/目录浏览恢复可用, 详见 docs/deployment.md §11.5; 映射 miss 一律「不可判定」,"
                        "绝不误判「不存在」",
                        risk="修改后需重启进程才生效",
                        readonly=True,  # 段整体 readonly; 叶子再打标一次 —— 前端叶子分支只认自身 Field.readonly
                    ),
                )
            ),
            Field(
                "add_episode_tags",
                "集数标签",
                "object",
                help="从种子的视频文件名解析集数自动打标签; 新增种子时触发(启动首轮会对现有种子统一补打一次), 集数不连续视为不可靠、不打标",
                fields=(
                    Field(
                        "enabled",
                        "启用",
                        "bool",
                        default="false",
                        help="开启后按文件名中的显式集数标记(第x集 / S01E05 / EP05 / E05)自动打标签; 仅视频文件参与, 解析不到不打标"
                    ),
                    Field(
                        "add_tag_single",
                        "单集模板",
                        "str",
                        default="zE${episode_first}",
                        grey_if=("enabled", "true"),
                        help="${episode_first} = 集数; 例: zE01"
                    ),
                    Field(
                        "add_tag_multi",
                        "多集模板",
                        "str",
                        default="zE${episode_first}-${episode_last}",
                        grey_if=("enabled", "true"),
                        help="${episode_first}/${episode_last} = 首/末集; 例: zE01-12"
                    ),
                )
            ),
            Field(
                "delete_tags",
                "彻底删除标签",
                "pattern_list",
                default=[],
                help="从所有种子上摘除匹配的标签, 并从 qB 全局标签表里注销; 支持 regex:/、:ignore_case 与 @tracker_tags 引用",
                risk="仍被 HR 标签 / 站点标签配置引用的, 下一维护轮会重新打上(与删除互相打架); 规则条件里按该标签匹配的逻辑会停止命中",
                tone="danger",
            ),
            Field(
                "delete_tags_if_has_no_torrents",
                "删除无种子标签",
                "pattern_list",
                default=[],
                help="只删已经没有种子在用的标签(安全清理残留定义; 仍有种子使用时不删)"
            ),
            Field("hr", "HR 全局默认", "object", help="HR 动作(加标签/分类)的全局默认值; 站点 hr 段未设置对应字段时回退到这里", fields=HR_OUTPUT_FIELDS),
        ),
        icon="i-cards",
    ),
    # 流量与限速(计划 26-10-18-0813 B1/D17/D13): 原「流量图」「全局流量来源」「限速曲线」三组
    # 合并为一组 —— 三者共用一份流量口径(来源决定读谁的累计流量, 曲线据此写限速, qB 采样是另一份
    # 本地记录), 分成三张首页卡会让"关掉来源后曲线与图一起停"这件事在三处各说一半。
    # 组 key = traffic_limit(前端视图名同此); 组 key 与配置段名无关, 模块 sections() 不受影响。
    # 字段顺序 = 卡内区序: 来源 -> 限速曲线 -> 流量图采样。
    Group(
        "traffic_limit",
        "流量与限速",
        "数据来源、按累计流量调限速、qB 流量采样记录 — 三者共用一份流量口径",
        fields=(
            Field(
                "traffic_source",
                "流量来源",
                "object",
                help="限速曲线与 expr 流量条件取数用的数据源; provider 一键切换生效来源"
                "(两个来源的参数可以并存, 但只有 provider 指向的那个参与取数)",
                fields=(
                    Field(
                        "enabled",
                        "启用",
                        "bool",
                        default=True,
                        help="数据来源总开关(计划 26-10-17-1737 S1): 关闭 = 停止一切取数 —— "
                        "限速曲线与 expr 流量条件暂停取数(曲线不动 qB、流量条件显式报错), "
                        "工具订阅与自动拉起也停止; 已写入的配置原样保留, 开回来自动恢复, "
                        "不需要重配曲线",
                        affects=("global_speed_limit_curve", "rules", "history_chart"),
                    ),
                    Field(
                        "refresh_interval",
                        "刷新间隔",
                        "time",
                        default="10M",
                        unit_default="M",
                        help="多久重读一次来源文件并发布流量快照(历史图 / 今日流量): 10S ~ 1H; "
                        "与限速曲线的「执行间隔」互相独立 —— 那个只管读数并按曲线写限速, 不管图刷新。"
                        "读盘有成本, 全部文件读盘都收拢在这个闸门; 工具来源下阈值事件零读盘直达补丁"
                        "今日流量(26-10-21 起), 本间隔只做兜底",
                    ),
                    Field(
                        "provider",
                        "来源",
                        "enum",
                        default="traffic_monitor",
                        options=TRAFFIC_SOURCE_PROVIDERS,
                        help="当前生效的数据源: traffic_monitor = 读 Traffic Monitor 的 history_traffic.dat; "
                        "global_traffic_monitor = 读整机流量监视器工具(gtm)数据目录下的 history_traffic.dat; "
                        "global_traffic_monitor_cpp = 读 gtm-c++ 的 history_traffic.tsv(公网/内网分桶)",
                    ),
                    Field(
                        "caliber",
                        "自动化口径",
                        "enum",
                        default="wan",
                        options=TRAFFIC_CALIBERS,
                        help="限速曲线与规则表达式默认跟随的口径(plan 26-12-20-2238 D11): "
                        "wan = 公网口径(不含内网), 公网数据不可用时退回总量并提示; total = 总量口径。"
                        "sys.wan_*/sys.total_*/sys.lan_* 指名变量不受本开关影响",
                    ),
                    Field(
                        "traffic_monitor",
                        "Traffic Monitor 来源",
                        "object",
                        show_if=("provider", "traffic_monitor"),
                        help="provider 为 traffic_monitor 时生效的参数",
                        fields=(
                            Field(
                                "dat_path",
                                "dat 文件路径",
                                "path",
                                default="",
                                help="Traffic Monitor 的 history_traffic.dat 路径(每行 \"YYYY/MM/DD <上传KB>/<下载KB>\")",
                            ),
                        ),
                    ),
                    Field(
                        "global_traffic_monitor",
                        "整机流量监视器来源",
                        "object",
                        show_if=("provider", "global_traffic_monitor"),
                        help="provider 为 global_traffic_monitor 时生效的参数。"
                        "数据目录不在这里配 —— 工具自己会在发现指针里报出真实数据目录, "
                        "状态区「数据目录」显示的就是它(避免配一份与真值漂移的副本)",
                        fields=(
                            Field("tool_dir", "工具目录", "str", default="", help="工具 gtm 的安装目录"),
                            Field("tool_exe", "工具可执行文件", "path", default="", help="工具 gtm 的可执行文件路径"),
                            Field(
                                "notify_cooldown_s",
                                "刷新冷却(已退役)",
                                "time",
                                default="10M",
                                unit_default="M",
                                help="(已退役 26-10-21) 曾是收到工具事件后刷新历史图的冷却间隔(秒), "
                                "0S = 不冷却; 现事件自带权威累计、零读盘直达补丁今日流量, 无成本可节流 —— "
                                "保留此键仅为兼容旧配置, 改它不影响任何行为",
                            ),
                        ),
                    ),
                    Field(
                        "global_traffic_monitor_cpp",
                        "gtm-c++ 来源",
                        "object",
                        show_if=("provider", "global_traffic_monitor_cpp"),
                        help="provider 为 global_traffic_monitor_cpp 时生效的参数(plan 26-12-20-2238 §03)。"
                        "数据目录不在这里配 —— 工具自己会在 %LOCALAPPDATA%/global-traffic-monitor-cpp/"
                        "endpoint.json 报出真实数据目录",
                        fields=(
                            Field("tool_dir", "工具目录", "str", default="", help="gtm-c++ 的安装目录"),
                            Field("tool_exe", "工具可执行文件", "path", default="", help="gtm-c++ 的可执行文件路径"),
                        ),
                    ),
                ),
            ),
            Field(
                "global_speed_limit_curve",
                "全局限速曲线",
                "curve",
                default=None,
                help="根据流量数据源(见「流量来源」)统计的累计流量(当天/当月/最近 N 天)自动调 qB 全局限速; "
                "某档限速填 0 = 该档不限速; enabled: false 整体停用(缺省启用)",
            ),
            Field(
                "qb_traffic",
                "qB 流量采样",
                "object",
                default=None,
                optional=True,  # 整段缺省 = 未启用(None), 与 enabled 双重闸门(保守默认)
                help="按采样间隔周期记录 qB 口径的上传/下载流量(读内存快照, 零新增 qB 请求), 供 WEB UI 流量图消费; 整段缺省或 enabled: false = 不采样零开销",
                fields=(
                    Field("enabled", "启用", "bool", default="false", help="功能总开关; false(缺省) = 不建采样任务不建目录零文件(保守默认)"),
                    Field(
                        "sample_interval_multiplier",
                        "采样间隔倍数",
                        "int",
                        default="1",
                        min=1,
                        help="流量采样周期 = 本倍数 x 主循环节拍 main_tick, 也是 24h 视图的曲线颗粒; "
                        "默认 1 = 1 倍(跟随主循环节拍, 不再是旧版的固定 30 秒); "
                        "有效秒数 倍数 x main_tick 须 <= 600s, 倍数本身无独立上限; "
                        "存储: main_tick 默认 2s 时 1 倍 = 2s, raw 行数约为旧 30s 的 15 倍"
                        "(24h 视图桶数上限 500: 桶宽自动取采样间隔的整倍, 满窗恒 +1 进行中桶)",
                    ),
                    Field(
                        "flush_interval",
                        "落盘间隔",
                        "time",
                        default="10M",
                        help="采样缓冲的批量落盘周期(60 秒 ~ 1 小时, 整数秒): 采样点先入内存缓冲, 每过一个周期单次批量追加写盘; 越大写盘越少, 但崩溃丢失窗口越大(默认 10 分钟)"
                    ),
                    Field(
                        "raw_window",
                        "高分辨率保留窗",
                        "time",
                        default="24H",
                        help="原始采样行(逐点速率 + 累计)的保留时长(1 小时 ~ 3 个月); 24h 视图从它取数, 超窗的行随小时封口被裁剪"
                    ),
                    Field(
                        "rollup_window",
                        "小时均值保留窗",
                        "time",
                        default="30D",
                        help="小时封口行(均值/峰值)的保留时长(7 天起, 不设上限 —— 设得足够久即等效永久保留); 30d 视图从它取数, 也是已删种子文件的淘汰龄"
                    ),
                ),
            ),
        ),
        icon="i-traffic",
    ),
    Group(
        "rules",
        "规则集",
        "条件 + 动作的自动化规则",
        fields=(
            # UI 专段: 真实配置键是动态的 "<名称>_rules"(规则集名由用户自定), 故标记 ui_only
            Field("rules", "规则集", "rules", default={}, ui_only=True, help="全部规则集(配置文件里以 _rules 结尾的段)"),
        ),
        icon="i-bolt",
    ),
    # HR 在线核实排末尾(2026-10-06 用户要求): 低频 / 进阶配置后置
    Group(
        "hr_check",
        "HR 在线核实",
        "部分种子 HR 站点的在线核实(取 HR 统计页 + 对账建索引)",
        fields=(
            Field(
                "hr_check",
                "在线核实",
                "object",
                default=None,
                optional=True,
                open=True,
                help="部分站点只有一部分种子受 HR 约束, 且站点不提供可机读的逐种标记 ⇒ 逐种子在线核实; "
                "未接入的站点行为完全不变",
                fields=HR_CHECK_FIELDS,
            ),
        ),
        icon="i-clock",
    ),
)
