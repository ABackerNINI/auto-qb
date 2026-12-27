"""配置数据模型: 数据类字段默认值 = 唯一默认值来源(解析后空间, 与字段类型注解一致)

仅 errors.py 外的两个常量为非字段默认用途:
- DEFAULT_CONFIG_FILE: CLI 配置文件参数缺省(cli.argparse)
- UNLIMITED_SPEED: exporter 生成 YAML 模板的原始串占位(输出格式)
"""
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .visual_markers import VISUAL_MARKER_PRESETS

DEFAULT_CONFIG_FILE = "config.yml"
UNLIMITED_SPEED = "0KiB/s"


@dataclass
class LoggingConfig:
    level: str | int = logging.INFO  # 等级名或数值; YAML 原始缺省 "INFO"
    file: str = ""
    max_bytes: int = 10 * 1024**2  # 字节; YAML 原始缺省 "10MiB"
    format: str = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"  # %(name)s = 来源模块


@dataclass
class QbittorrentConfig:
    host: str = "127.0.0.1"
    port: int = 8080
    username: str = ""
    password: str = ""
    api_key: str = ""  # qB Web UI 的 API Key(qB 5.x; 非空时经 Authorization: Bearer 直连, 不再走密码登录)

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"


@dataclass
class HRRule:
    """一条 HR 规则(站点级, 已合并全局默认输出设置)

    required_seeding_time: 做种时长要求(秒)
    required_seeding_time_raw: 原始时间字符串(如 "3D"), 用于 ${required_seeding_time} 变量替换
    required_share_ratio: 分享率要求, 0 = 不要求
    extra_seeding_time: 额外做种时间(秒), 做种满 required+extra 视为 "satisfied"
    condition: ('dlratio', ratio) 或 ('dlsize', bytes) 触发条件(下载比例/下载量)
    以下为输出设置(站点覆盖全局后的最终值):
      add_tag / add_category: 满足触发条件时添加的标签/分类(支持 ${required_seeding_time})
      overwrite_category: 添加分类时是否覆盖已有分类
      add_tag_for_satisfied / add_category_for_satisfied: 做种时长已满足要求+额外时间时添加
      overwrite_category_for_satisfied: 同上, 覆盖已有分类
      exclude_tags / exclude_categories: HR 排除表(计划 26-09-28-1805) —— 命中任一格式的种子
        不纳入 HR 体系(不打标/不在线核实/规则按未触发), 优先级高于站点侧一切管束;
        站点段与全局 hr 段取并集(去重保序), 不是覆盖。匹配语法同 remove_tags(MatchPattern 单点)
    """
    required_seeding_time: int = 0
    required_seeding_time_raw: str = ""
    required_share_ratio: float = 0.0
    extra_seeding_time: int = 0
    condition: tuple = ("dlratio", 0.8)
    add_tag: str = ""
    add_category: str = ""
    overwrite_category: bool = False
    add_tag_for_satisfied: str = ""
    add_category_for_satisfied: str = ""
    overwrite_category_for_satisfied: bool = False
    exclude_tags: List[str] = field(default_factory=list)
    exclude_categories: List[str] = field(default_factory=list)

    @property
    def required_total_seeding_time(self) -> int:
        """站点要求做种基准(秒) = required + extra(单一表示, issue 26-10-29-1310)

        「这颗种子要做多久才算完」的唯一算式: 本地达标判据(record._local_satisfied)、
        取数侧超额线(loader 派生 SiteHrCheckConfig.required_seeding_time)、打标侧超额
        豁免线回落(maintenance_mod._seed_exempt_baseline)、WEBUI 展示(views.hr_req_time)
        全部读它, 不再各自手算 req+extra —— 加一个时间字段只改这里一处。
        """
        return self.required_seeding_time + self.extra_seeding_time


@dataclass
class HrChannelConfig:
    """本地取数通道: 浏览器扩展拉清单/回传数据的本地端点(计划 §6; 去端口+跨机 = 计划 26-10-14-1241)

    enabled: 本实例是否有浏览器扩展可驱动; 默认 false(保守), 装上扩展后开启。
      WARN:本机有浏览器的实例推荐都启用 —— 抓取能力的硬边界是「本机有没有装扩展的浏览器」,
      而不是名额(默认回环 = 同机浏览器; host 配到私网后内网其它机器的浏览器也算, 见下);
      多通道不会双倍访问站点: 同站点靠「文件锁 + 有效期复用」保证只被访问一次。
    name: 实例标签(计划 26-11-10-0515 S3/D7): 发现响应 name 字段的来源 —— 多实例同机时扩展侧
      用来区分 clone 的工作区标签; 留空(默认)= 回落 data_dir 目录名。语义与旧「进程随机 uuid」
      相反: 跨重启稳定、人可读; 发现响应结构零变化(字段还是 {id, name, endpoint, token})。
    host: 端点监听地址(发现/数据两端同值); 默认 127.0.0.1 —— 同机部署零配置零感知。
      显式填私网地址(10.* / 172.16-31.* / 192.168.*)= 端点直绑跨机(NAS 部署形态);
      只接受 IP 字面量或 localhost(不支持主机名 —— 扩展侧判据按字面量); 非回环时配对码默认强制。
    port: 数据端点监听端口; **0(默认)= 交 OS 随机分配** —— 实绑端口经发现端点自动分发给扩展,
      重启后扩展靠再发现恢复, 用户无需关心; 显式非零 = 完全旧行为(同机多实例必须各用不同端口,
      被占 => 启动即报错)。
    discovery_port: 发现端点端口(默认 18788); 扩展只需配一个发现地址即可自动拿到全部实例的
      数据端点与 token(免逐个手抄)。0 = 关闭发现(扩展退手动配置); 显式值被占时按候选表顺延
      (18788 起连号 8 个 +0..+7 先绑先得), 全占则数据端点照常服务、发现不可用(退手动)。
    pairing: 配对码策略(计划 §04 S3): auto(默认)= host 非回环时强制 —— 非回环可达的发现端点
      是 LAN 上的 token 分发器, 必须有一道人工关口; 同机默认关(不需要)。
      on = 同机也强制; off = 永不(校验会挡「非回环 + off + 空 token」的组合)。
    token: 访问密钥; 留空 = 首次启动随机生成并持久化到 <data_dir>/hr.token(同 web.token 口径)
    extension_id: 可选。填了则 CORS 只放行该扩展 id(chrome-extension://<id>); 留空 = 放行任意扩展
      origin(**真鉴权仍是 token**, origin 白名单只是第二道 —— 见计划 §6)
    request_timeout: 取数线程等扩展回传的上限(秒)。必须有: 扩展中途被关掉时, 若无上限,
      持站点锁的取数线程会永久挂住(该站再也不会刷新、锁也永不释放); 超时按一次失败计入退避燔断
    """

    enabled: bool = False
    name: str = ""  # 实例标签; 空 = 回落 data_dir 目录名(计划 26-11-10-0515 S3/D7)
    host: str = "127.0.0.1"
    port: int = 0
    discovery_port: int = 18788
    pairing: str = "auto"
    token: str = ""
    extension_id: str = ""
    request_timeout: float = 180.0


@dataclass
class HrCheckConfig:
    """HR 在线核实全局段(v3 波次模型 15 键口径, 计划 26-09-28-1932 §6.1 + 26-09-30-0240)

    整段缺省 = 功能关闭; 总开关 enabled 默认 false(保守默认, 黄金法则 2)。
    所有新键都必须进 validate_config 并同步 config/schema(守卫测试会查)。
    v3 删除的键(26 个): 频控双模型键(quota_model/page_rate_per_hour/page_burst/
    torrent_rate_per_hour/torrent_burst/max_pages_per_day/min_page_interval/
    max_torrents_per_hour/max_torrents_per_day/min_torrent_interval 改名)、
    max_pages_per_round/round 上限、failure_threshold/failure_cooldown(熔断删除)、
    unknown_policy(行 4 硬编码)、verified_ttl(放行永续)、index_retention/
    max_download_retries/channel_silence_warn/poll_interval/lock_timeout(常量化)、
    parse_missing_rate_max(S2 零容忍)、sites 条目的 mode/hr_page_scopes/
    max_pages_per_refresh/completed_age_limit/accept_empty_listing/auto_age_limit/
    seeding_exempt_ratio 等。
    """

    enabled: bool = False
    min_interval: float = 90.0  # 相邻两次站点请求最小间隔(秒), 页面 + 下载统一; 抖动只向上 +0~25%
    max_requests_per_day: int = 240  # 站点级日额保险(全部请求合计, 零点重置); 只防长跑超量
    max_pages_per_wave: int = 30  # 单波页数上限(安全阀: 防改版/异常导致翻页失控); 到顶该档截断
    allow_window: str = ""  # 仅该时段取数 "HH:MM-HH:MM"(可跨午夜); 空 = 全天。!与 notify.quiet_hours 语义相反
    shared_dir: str = ""  # 空 = 多实例不共享(站点文件落 <data_dir>/hr/); 多实例互通时指向同一目录
    reuse_window: float = 2 * 3600.0  # 数据复用窗(秒, 计划 26-09-30-0240): 波后窗内直接复用不取数; 生效 = min(本值, 拉取间隔)
    channel: HrChannelConfig = field(default_factory=HrChannelConfig)
    # 站点接入(计划 26-09-27-1318 REV2): 键 = 内置站点档案 id(config/site_presets.py),
    # 值 = enabled + tracker 显式映射 + refresh_interval; 站点启用/微调的唯一配置源。
    # trackers.<站点>.hr_check 只是绑定结果视图。
    sites: Dict[str, "SiteHrCheckConfig"] = field(default_factory=dict)


@dataclass
class SiteHrCheckConfig:
    """站点级在线核实参数(v3: enabled + tracker + refresh_interval + idle_refresh_interval; 计划 §6.1 + 26-10-05-0555 S1)

    enabled: 启用即管 —— 判定语义硬编码(命中考察中管束 / 终态放行 / 无证据本地兜底),
    不再有 mode 分叉与 unknown_policy 撤退路径。partial/all 差异是站点事实(有没有清单页),
    归档案 listing 字段: 全站型(listing=none)不取数, 判定恒走行 4 本地兜底。
    !enabled 时该站 `hr` 段必填 —— 否则 tracker_conf.hr 为 None, check_hr_condition 恒 False,
      整站保护静默失效(配置期 fail-fast 拦下)。

    配置源在 hr_check.sites.<档案 id>; adapter / hr_page_url / download_path / page_param /
    listing 五个页面事实由内置站点档案(config/site_presets.py)填充, required_seeding_time
    由绑定站点的 hr 规则派生(超额线 3× 判据), 任何配置位置都不再接受。loaders 按
    「显式 tracker 直取 > 档案已知 announce 域默认映射查表」把档案条目派生填充到命中的
    TrackerConfig.hr_check, 下游(service / channel / parse / 锚点)只读本模型。
    """

    enabled: bool = False
    # 显式映射目标: 配置源在 hr_check.sites.<id>.tracker, 填 trackers 下的条目名(字符串相等引用,
    # 无匹配语义); 留空 = 用档案默认映射(已知 announce 域查表)。派生视图回填解析出的条目名。
    tracker: str = ""
    refresh_interval: float = 12 * 3600.0  # 拉取间隔(秒, 26-09-30-0240 改名: 原名「对账波周期」; 展示名见 schema)
    # 稳态降频间隔(秒, 计划 26-10-05-0555 S1): 对账对象集为空(本地无义务对象)时的对账节奏,
    # 对象集一翻非空自动回退 refresh_interval 并在下一 poll 立即拉取; 须 >= refresh_interval
    # (相等 = 等效关闭降频)。拍板 26-10-05: 默认 24H 默认启用。黄金法则 4: 进 validate_config
    # (含 idle >= refresh 交叉校验)与 schema。
    idle_refresh_interval: float = 24 * 3600.0
    # ---- 以下全部由档案/绑定派生(配置不再接受) —— 默认留空 = 「未绑定」状态 ----
    # 真值单点在 config/site_presets.SITE_PRESETS(issue 26-10-11-0032): 默认再写具体站点值
    # 即第二份可漂移表示(loaders._resolve_hr_site_bindings 派生填充时才见真值)
    adapter: str = ""  # 由站点档案填充; 空 = 未绑定(hr/adapters 工厂对空串回退 DEFAULT_ADAPTER)
    hr_page_url: str = ""  # 由站点档案按 web 域派生
    download_path: str = ""  # 由站点档案填充(须含 {id} 占位); passkey 由取数通道在页面上下文补
    page_param: str = ""  # 由站点档案填充
    listing: str = ""  # 由站点档案填充: list 清单型(取数) | none 全站型(不取数, 恒行 4 本地兜底); 空 = 未绑定
    #: 要求做种时长(秒, required + extra; 由绑定站点的 hr 规则派生) —— 超额线(常量 3×)判据
    required_seeding_time: float = 0.0

    @property
    def fetchable(self) -> bool:
        """本站是否参与取数(清单型才翻页; 全站型不取数) —— 取数侧集合单点在
        HrRefreshService.fetchable_sites(worker.run_once / refresh_all / request_refresh 消费,
        issue 26-10-05-0922); 判定侧不看我(resolve 按 view.listing 自行挡); 展示/状态口径用 enabled"""
        return self.enabled and self.listing == "list"


@dataclass
class TrackerConfig:
    name: str
    domains: List[str]
    tags: List[str] = field(default_factory=list)
    remove_tags: List[str] = field(default_factory=list)  # 删除标签格式(支持正则)
    upload_speed_limit: int = 0  # 字节/秒, 0 = 不限速; YAML 原始缺省 "0KiB/s"
    download_speed_limit: int = 0  # 字节/秒, 0 = 不限速
    hr: Optional[HRRule] = None  # HR 规则(已合并全局默认输出设置), None = 无 HR 配置
    # HR 在线核实的**绑定结果视图**: 配置源在 hr_check.sites.<档案 id>, loaders 按域名交集派生填充;
    # 旧 YAML 键 trackers.<站点>.hr_check 已随 schema v2 废除(计划 26-09-27-1930 §3.4), 不再是配置入口:
    # 仅迁移链一次性改写存量配置, 校验层 sections.py 命中该键即报错, 程序内不设常驻兼容层
    hr_check: Optional[SiteHrCheckConfig] = None
    rules: List[str] = field(default_factory=list)  # 规则引用列表, 如 ["@rule_set", "@rule_set.rule1"]
    groups: List[str] = field(default_factory=list)  # 站点分组(配置层声明, 不写种子); tracker_group 条件的匹配来源
    remove_similar_tags: bool = False  # 删除类似标签(站点覆盖全局后的值)


@dataclass
class GroupingConfig:
    """种子分组管理(辅种管理): 将指向相同文件列表的种子归为一组, 统一检查

    enabled: 启用分组检查(缺文件检查统一由分组事件驱动承担, 同组共享一次磁盘扫描)
    missing_tag: 文件丢失时整组添加的标签
    cross_group_conflict_check: 跨组文件交叉检查(默认关; 开启后检测不同辅种组的文件指向同一磁盘物理文件的交叉)
    """
    enabled: bool = True
    check_missing_files: bool = True  # 启用缺文件检查
    missing_tag: str = 'MISSING'
    cross_group_conflict_check: bool = False  # 跨组文件交叉检查(默认关)


@dataclass
class DownloadFuseConfig:
    """已完成种子下载保险丝(计划 26-11-03-0456 §05, 极简版)

    enabled: 总开关; 默认 false(保守默认, 等价今天行为)
    download_limit: 哨兵限速(字节/秒, YAML 原始缺省 "13KiB/s"); 校验要求 >0、整 KiB、
      KiB 数为奇数、<= 1024KiB —— 0(qB 语义 = 不限速)与偶数都直接报错
    confirm_ticks: 连续多少拍 dlspeed > 0 才暂停; 默认 3, 校验 1..20
    fuse_tag: 触发标记标签名; 默认 zFusePaused(S2/S3 使用; 默认值即保留名)
    """
    enabled: bool = False
    download_limit: int = 13 * 1024  # 13KiB/s
    confirm_ticks: int = 3
    fuse_tag: str = "zFusePaused"


@dataclass
class AddEpisodeTagsConfig:
    """种子添加时自动添加集数标签配置

    enabled: 总开关 (False 时整段功能不生效)
    add_tag_single: 单集模板, 含 ${episode_first} 占位 (此时 first=last), e.g. "zE${episode_first}"
    add_tag_multi: 多集模板, 含 ${episode_first}/${episode_last} 占位, e.g. "zE${episode_first}-${episode_last}"
    集数不连续视为解析不可靠, 不添加标签 (避免错标)
    """
    enabled: bool = False
    add_tag_single: str = "zE${episode_first}"
    add_tag_multi: str = "zE${episode_first}-${episode_last}"


# 种子转移 per-target 字段集键闭合单点(计划 26-10-31-0306 §03): 校验(validate/sections)、
# loader 补缺、模板默认都以本表为源; save_path 锁死必开(同机硬约束: 关掉 = 目标侧数据不可达)。
TRANSFER_FIELD_KEYS = (
    "save_path",
    "category",
    "tags",
    "share_ratio_limit",
    "seeding_time_limit",
    "up_limit",
    "down_limit",
    "super_seeding",
)


def default_transfer_fields() -> Dict[str, bool]:
    """新建 target 模板默认(计划 §03 字段集表): 除超级做种外全部字段开(保存路径锁死必开)"""
    return {key: key != "super_seeding" for key in TRANSFER_FIELD_KEYS}


@dataclass(frozen=True)
class TransferPathMapEntry:
    """web.transfer.targets[].path_map 单条映射: 保存路径前缀改写(计划 §03; YAML 键 from/to)

    src: 源保存路径前缀(YAML 键 from); dst: 目标侧前缀(YAML 键 to)。
    有序前缀替换, 首条命中生效; 默认空表 = 原样(不做任何改写)。
    """
    src: str
    dst: str


@dataclass
class TransferTargetConfig:
    """一个转移目标下载器(web.transfer.targets[] 条目, 计划 26-10-31-0306 §03 per-target 配置)

    name: 目标名(全表唯一, 非空)
    type: 下载器类型枚举(qb/tr; tr 留接口 stub)
    base_url: 目标 Web UI 地址(http(s)://host[:port]; enabled=true 时必须配置)
    username/password: 目标凭据(明文落 config.yml, 与主 qB 凭据同款; UI 遮显)
    api_key: 目标 Web UI 的 API Key(qB 5.x; 非空时经 Authorization: Bearer 直连, 不再走密码登录)
    enabled: 启用开关; 默认 False(保守默认, 黄金法则 2 —— 转移是高风险动作)
    fields: per-target 字段集(键闭合 = TRANSFER_FIELD_KEYS; loader 对缺失键补模板默认);
      save_path 锁死必开, 显式 false 被校验拒绝
    after_state: 转移后状态单选: keep = 保持原状态(默认) / paused = 统一暂停(D9)
    skip_check: 跳过校验开关, 默认开; 未完成种子由执行层自动降级为校验添加(D2/D8)
    path_map: 路径映射规则表(有序 from→to, 默认空 = 原样)
    """
    name: str = ""
    type: str = "qb"
    base_url: str = ""
    username: str = ""
    password: str = ""
    api_key: str = ""  # 与主 qB(QbittorrentConfig.api_key)同款; 空串 = 未配置, 走密码登录
    enabled: bool = False
    fields: Dict[str, bool] = field(default_factory=default_transfer_fields)
    after_state: str = "keep"
    skip_check: bool = True
    path_map: Tuple[TransferPathMapEntry, ...] = ()


@dataclass
class TransferConfig:
    """种子转移配置(web.transfer, 计划 26-10-31-0306 §03): 目标下载器列表

    targets: 目标列表; 空(缺省) = 未配置任何目标, 转移功能不可用(交互层空态指路设置页)。
    整段挂在 web 下, 不新增顶层段 —— 消费方(W2 执行层/设置页)只读本对象。
    """
    targets: Tuple[TransferTargetConfig, ...] = ()


@dataclass(frozen=True)
class VisualMarker:
    """一条视觉标识匹配器(web.visual_markers.markers[] 条目, 计划 26-12-16-0230 §03①)

    source: 匹配源(枚举 tag|category, D6); value: 匹配值(种子 tag 或分类名);
    name: 显示名; color: 色号槽位(1~6, D11 固定色板); effect: 效果枚举(v1 仅 background=底色,
    缺字段回落 background, D9); icon: 可选图标(schema.fields.VISUAL_MARKER_ICONS 白名单,
    留空按色号槽位自动分配内置图标, D20)。优先级 = markers 列表顺序(D12), 条目不带优先级字段。
    """
    source: str = "tag"
    value: str = ""
    name: str = ""
    color: str = "1"
    effect: str = "background"
    icon: str = ""


def default_visual_markers() -> Tuple[VisualMarker, ...]:
    """预置 6 项默认映射(D7): 优先级序 = 预置表序; 只预置定义, 不预建 qB tag"""
    return tuple(VisualMarker(**preset) for preset in VISUAL_MARKER_PRESETS)


@dataclass
class VisualMarkersConfig:
    """WEBUI 视觉标识映射(web.visual_markers, 计划 26-12-16-0230 §03①)

    markers 列表序即优先级(D12); 缺省 = 6 项系统预置(预置为缺省生成, D7);
    显式空列表 = 清空(零视觉变化, 黄金法则 2 保守默认)。
    """
    markers: Tuple[VisualMarker, ...] = field(default_factory=default_visual_markers)


@dataclass
class WebConfig:
    """WEB UI(辅种管理)配置

    enabled: 总开关(False 时不启动 Web 服务器, 保守默认)
    host: 监听地址 —— 默认仅本机; WARN: 显式改为 0.0.0.0 会将可删除种子的管理接口暴露到网络,
    建议配合反向代理与鉴权使用
    port: 监听端口
    token: 访问密钥(Bearer 鉴权); 留空 = 首次启动随机生成并持久化到 data_dir/web.token
    skip_local_verify: 本机(loopback)连接跳过 token 鉴权, 直接进入 —— 仅对 127.0.0.1/::1 生效,
    host 对外暴露时远端请求仍强制鉴权; 保守默认关闭(开启弱化本机安全边界)
    skip_check_menu: 右键菜单显示跳检(同时控制单选与多选菜单项显示及 web 端点放行);
    保守默认关闭(fail-closed: 菜单不显示 + web 端点拒绝), rule 源跳检不受影响
    ctx_menu: 行右键菜单四支(单组/单种子/整集整剧/多选批量)的用户布局(计划 26-10-20-0024);
    结构 = {支名: {order: [项 id | "sep:分隔线 token"], hidden: [隐藏项 id], sub: {order: [...], hidden: [...]}}};
    缺省 None = 四支全用默认布局(与静态模板逐位一致, 不写配置零漂移); 原样 dict 透传
    (宽松: 形状由校验层把关, 项 id 语义由前端注册表解释, 未知 id 前端补尾/忽略)
    visual_markers: WEBUI 视觉标识映射(计划 26-12-16-0230 §03①, D6/D8/D9/D11/D12):
    {markers: [{source: tag|category, value, name, color: 色号槽位 1~6, effect: background}]};
    列表序即优先级(D12); 缺省 = 6 项系统预置; 显式空 markers = 清空(零视觉变化)。
    """
    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = 8080
    token: str = ""
    skip_local_verify: bool = False
    skip_check_menu: bool = False
    ctx_menu: Optional[Dict[str, Any]] = None
    # 种子转移(计划 26-10-31-0306 W1): 目标下载器配置; 空 = 未配置, 功能不可用(保守默认)
    transfer: "TransferConfig" = field(default_factory=TransferConfig)
    # WEBUI 视觉标识映射(计划 26-12-16-0230 S1): tag/分类 -> 视觉标识; 缺省 = 6 项系统预置,
    # 显式空 markers = 清空(零视觉变化); 后端零新状态, 仅配置定义(S2 渲染层只读)
    visual_markers: "VisualMarkersConfig" = field(default_factory=VisualMarkersConfig)


@dataclass
class NotifyConfig:
    """主动通知配置: 程序 ERROR 日志经平台原生通知推送(notify 模块, 零第三方依赖)

    enabled: 总开关 (False 时不挂载日志 handler, 保守默认)
    min_level: 通知最低日志级别 (INFO/WARNING/ERROR, 大小写不敏感; 默认 ERROR = 只有
      真正危险才弹窗, WARNING 仅排障 —— 想看排障消息时手动调低)
    quiet_hours: 免打扰时段 "HH:MM-HH:MM" (支持跨午夜, 如 "23:00-08:00"); 空 = 不启用;
      时段内跳过发送(含 ERROR, 仅 DEBUG 记录) —— 全屏/演示场景由 OS 专注助手管理,
      本项面向睡眠时段
    max_per_hour: 每小时通知上限, 超出丢弃(防通知风暴; 内存态, 重启重置)
    dedup_window: 相同 (来源 logger, 级别, 消息前 80 字符) 的去重窗口(秒), 0 = 不去重
    channels: 渠道列表, v1 仅支持单一 platform 渠道(平台原生, 按运行平台自动分派); 默认即 platform
    """
    enabled: bool = False
    min_level: str = "ERROR"
    quiet_hours: str = ""
    max_per_hour: int = 20
    dedup_window: float = 600.0  # 秒; YAML 原始缺省 "10M"
    channels: List[str] = field(default_factory=lambda: ["platform"])  # v1 仅平台原生单渠道


@dataclass
class CurvePoint:
    """限速曲线档位点: 该 period 内累计流量(字节)低于 threshold_bytes 的区间按 speed_bytes_per_s 限制

    全程分档覆盖语义: 每档速度用于"尚未达到本档阈值"的区间(首档覆盖低端, 末档延续),
    由 curves.curve_speed 实现。speed = 0 表示该档不限速。
    """
    threshold_bytes: int
    speed_bytes_per_s: int


@dataclass
class PeriodCurve:
    """一条限速曲线: 一个累计口径(period)下的上传/下载限速档位表

    period 已归一化: "day"(当天) / "month"(当月累计) / "Nd"(最近 N 天滚动累计)
    upload_points: 上传档位表(按阈值升序); None = 该曲线不管理上传方向
    download_points: 下载档位表(按阈值升序); None = 该曲线不管理下载方向
    """
    period: str
    upload_points: Optional[List[CurvePoint]] = None
    download_points: Optional[List[CurvePoint]] = None


@dataclass
class GlobalSpeedLimitCurve:
    """全局限速曲线配置

    curves: 多条 period 曲线(同方向多条命中时取最严限速, 见 curves.merge_direction)
    interval: 曲线任务执行间隔(秒), 对应配置 interval: 10M; None = 未指定, 回退主 interval
    enabled: 功能总开关; True(缺省) = 现行行为, False = 整体停用(曲线任务短路不动 qB, Web 端视为未启用)
    !数据源(dat 文件路径)已迁到顶层 traffic_source 段(计划 26-10-17-0339 S15), 取数走
    core.traffic_source.paths.dat_path(config)(R2/D20: 工具来源的路径是运行期事实)。
    """
    curves: List[PeriodCurve]
    interval: Optional[float] = None  # 秒; None = 使用 config.interval
    enabled: bool = True  # False = 整体停用(任务短路: 不读 dat 不写 qB, 不按曲线调档)


@dataclass
class QbTraffic:
    """qB 口径流量采样(plan 26-10-03-0946 方案C §06)

    采样器按生效间隔(sample_interval_multiplier * main_tick 秒)周期读内存快照(零新增 qB 请求)
    产出全局/单种两系列采样点, 供 qB 口径流量图消费(方案C: 采样点逐系列落 dat 文件, 由存储阶段接手)。
    enabled: 功能总开关; False(缺省) = 不建任务不建目录零文件(保守默认, 黄金法则 2)
    sample_interval_multiplier: 采样间隔 = main_tick 的整数倍数(int >= 1), 默认 1 = 1 * main_tick
        (跟随主循环节拍); 相对旧秒值键 sample_interval 默认 30s 的变更是本切片明示的行为变更
        (计划 26-11-10-0252 D7/D9)。校验口径: int >= 1 且有效秒数 multiplier * main_tick <= 600
        (硬校验, 倍数本身无独立上限); 生效间隔也是 24h 视图的栅格宽。旧秒值键 sample_interval 已
        退役(硬切 D1; 存量配置由迁移链 config v6->v7 保行为换算, 终态程序其余部分零旧键分支)。
    flush_interval: 缓冲批量落盘周期(秒, v3 新键), 校验 60-3600s 整数秒; 崩溃丢失窗口 <= 该值
    配比口径(v4 计划 26-10-05-2200 裁决 N2): delta 收益依赖 flush_interval 远大于生效间隔
        (sample_interval_multiplier * main_tick 秒; 块内 >= 约 20 行才能吃满块头基线 delta 收益)。
        默认 1 倍时生效间隔 = main_tick, 块内行数随 main_tick 变化; 不加 validate_config 硬约束
        (保守默认, 升级前合法配置不得被拒)。
    raw_window: raw 段(高分辨率采样行)保留窗(秒), 校验边界 1h-90d(26-10-04 自 72h 放宽)
    rollup_window: hour 段(小时均值)保留窗 + 系列淘汰龄 两义合一(秒, v3 26-10-04-1957 §06.1);
        校验边界 7d 起无上限(26-10-04 取消 90d 上限, 足够久即等效永久)。原「聚合补算窗口
        (= 天文件存活期)」一义已解耦 —— 启动恢复读集下界 = agg 水位所在日, 不由此窗口决定
        (plan 26-10-12-2010, 见 core/modules/traffic_sample_mod.py §4.3)
    """
    enabled: bool = False
    sample_interval_multiplier: int = 1  # main_tick 整数倍数; 默认 1 = 1 * main_tick
    flush_interval: float = 600.0  # 秒; YAML 原始缺省 "10M"
    raw_window: float = 86400.0  # 秒; YAML 原始缺省 "24H"
    rollup_window: float = 2592000.0  # 秒; YAML 原始缺省 "30D"


@dataclass
class TrafficMonitorSourceConfig:
    """traffic_source.traffic_monitor: Traffic Monitor(dat 文件)来源参数

    dat_path: history_traffic.dat 路径(每行 "YYYY/MM/DD <上传KB>/<下载KB>", 单位 KB=1024B)
    """
    dat_path: str = ""


@dataclass
class GlobalTrafficMonitorSourceConfig:
    """traffic_source.global_traffic_monitor: 全局流量监视器(工具 gtm)来源参数

    tool_dir / tool_exe: 工具安装位置与启动目标(D10 解析顺序: tool_exe 优先, 否则 tool_dir 里的
      启动器)。**这里没有 data_dir** —— 数据目录是工具自己的事实, 由它在发现指针
      endpoint.json 里报出; 配置里再存一份只会与真值漂移(计划 26-10-17-0339 R2/D20)。
    notify_cooldown_s: **已退役(26-10-21)** —— 曾是"收到事件后的刷新冷却(秒)"; 事件改零读盘
      补丁后(用户拍板「读盘本身就是副作用, 要尽量减少读盘」)无成本可节流, 键保留仅为兼容
      旧配置(校验/读入照旧), 取值不再被读取。
    """
    tool_dir: str = ""
    tool_exe: str = ""
    notify_cooldown_s: float = 600.0


@dataclass
class GlobalTrafficMonitorCppSourceConfig:
    """traffic_source.global_traffic_monitor_cpp: gtm-c++ 来源参数(plan 26-12-20-2238 §03)

    tool_dir / tool_exe: 工具安装位置与启动目标; 数据目录由工具指针
      %LOCALAPPDATA%/global-traffic-monitor-cpp/endpoint.json 报出, 配置里不存副本。
    """
    tool_dir: str = ""
    tool_exe: str = ""


@dataclass
class TrafficSourceConfig:
    """全局流量来源(顶层 traffic_source 段, 计划 26-10-17-0339 S15/D1; 26-10-17-1737 S1 总开关)

    enabled: 数据来源功能总开关(D1 修订, 26-10-17-1737): True(缺省) = 现行行为;
      False = 停取数 / 停订阅 / 停自动拉起(闸门单点: paths.dat_path / tool_client._desired /
      agent.ensure_running), 曲线任务发 off 快照、expr 流量变量显式报错(不静默当 0)。
      **不写盘改别的功能的配置**(不擅自动 global_speed_limit_curve.enabled, D5) ——
      开回来自动恢复, 无需重配曲线。
    provider: 当前生效来源("traffic_monitor" 或 "global_traffic_monitor"); 两来源参数可并存,
      但只有 provider 指向的那一个参与取数(严格互斥, D1)。
    traffic_monitor / global_traffic_monitor: 两个来源的参数(互斥生效)。
    refresh_interval: 来源侧**文件读盘节奏**(秒, 26-10-18-0813 A3/D9; 26-10-21 语义收紧):
      traffic_snapshot 模块按它读一次 dat 并发布历史/累计 —— 读盘是成本(用户拍板「读盘本身
      就是副作用, 要尽量减少读盘」), 全部文件读盘(定时 / 配置切源 / 兜底)都收拢在这一个
      闸门。工具来源下 gtm 阈值事件**零读盘直达补丁**今日流量(publish_event, 事件自带权威
      累计), 本间隔不再拦截事件, 只做兜底。**与限速曲线的 interval 互相独立** —— 那个只管
      "读数 + 写限速", 不管图刷新; 改一个不会连带改另一个。

    !取数路径**不在本对象里算**(R2/D20): 工具来源的 dat 路径是运行期事实(工具自己报在发现
    指针里), 配置面无从得知。所有取数方一律调 `core.traffic_source.paths.dat_path(config)`
    —— 那是唯一入口; 本对象只承载「用户能配什么」。
    """

    enabled: bool = True
    provider: str = "traffic_monitor"
    caliber: str = "wan"
    refresh_interval: float = 600.0
    traffic_monitor: TrafficMonitorSourceConfig = field(default_factory=TrafficMonitorSourceConfig)
    global_traffic_monitor: GlobalTrafficMonitorSourceConfig = field(default_factory=GlobalTrafficMonitorSourceConfig)
    global_traffic_monitor_cpp: GlobalTrafficMonitorCppSourceConfig = field(
        default_factory=GlobalTrafficMonitorCppSourceConfig
    )


@dataclass(frozen=True)
class PathMapEntry:
    """fs.path_map 单条映射(容器部署): 逻辑空间前缀 -> 容器挂载点

    src: qB 报回的宿主保存路径前缀(YAML 键 `from`, 如 "D:/Downloads")
    dst: 本容器的挂载点(YAML 键 `to`, 如 "/mnt/downloads", 对应 compose -v ...:/mnt/downloads)
    """
    src: str
    dst: str


@dataclass
class FsConfig:
    """文件访问(fs 段, plan 26-09-27-1407): 下载数据目录的容器部署路径映射

    path_map: 映射表; 空(默认) = 完全现状(宿主直跑 / Linux 同路径挂载), 保守默认。
    非空时文件访问层切换为 Mapped 实现: qB 报回的宿主路径前缀译成容器挂载路径再做
    syscall(映射 miss 一律「不可判定」, 绝不判「不存在」—— 见 infra/file_access.py)。
    热重载 R 级(与 data_dir 同档): 修改后需重启进程。
    """
    path_map: tuple = ()  # Tuple[PathMapEntry, ...]


@dataclass
class RelocateConfig:
    """整组迁移(relocate 段, 计划 26-10-18-1604 §3.7): 辅种组保存位置迁移的管理员配置

    与 fs(容器路径映射, R 级要重启)分开: 本段由 RelocateModule.sections() 认领,
    热重载换对象即生效; enabled=false(缺省) = 三个入口(WebUI 移动位置/规则 move_to/
    添加对话框)逐字节保持现状(黄金法则 2 保守默认)。
    alias_file_threshold: 文件数 >= 该值且目录专属(二次确认后) ⇒ 目录别名(整条链接);
        低于该值或目录不专属 ⇒ 逐文件链接(symlink/硬链接, 由 alias_fs 探测结果决定形态)
    hard_max_links: 逐文件链接条数硬上限; 超过且无法用目录别名 ⇒ 拒绝执行
    verify: 迁移校验口径 —— size = 文件数+总大小对齐(默认); sample = 抽样 SHA1
    allow_uac: 是否允许弹 UAC 提升建 symlink(Windows 开发者模式/未开时的唯一通道);
        false = 直接拒绝, 不弹窗
    move_stall_timeout: 停滞判据 —— dst 体积不增长且 qB 不在 moving 超过该时长 ⇒ 判失败
        (失败零成本收尾: 只删已建链接, 不自动搬回)
    move_warn_after: 超过该时长仍在搬 ⇒ 只提示「已超预期」, 不判失败
    low_space_warn: 别名目标卷低空间告警阈值(只告警, 不暂停); 0 = 不告警
    assume_shared: 显式声明 qB 与 auto-qb 已共享文件系统(计划 26-11-04-0055 §03.2):
        true = 跳过一次性同机强探测(E1), 回执显著标注「未经 auto-qb 验证, 由用户承担」;
        false(默认, 保守默认)= 不跳过, 多成员组首次迁移前照常强探测。唯一越权逃生口
    foreign_torrent: 外部旧路径种子处置(计划 26-11-20-0434 S1): IYUU 等外部工具经 qB 按
        旧路径加进来的辅种种子 —— 收尾窗内到达的零破坏纳入在途收尾, 收尾后到达的只通知;
        默认 true(用户拍板 D5 改判, 原推荐默认关); false = 不侦测不处置(行为与无此功能一致)
    """

    enabled: bool = False
    alias_file_threshold: int = 8
    hard_max_links: int = 2000
    verify: str = "size"
    allow_uac: bool = True
    move_stall_timeout: float = 600.0  # 秒; YAML 原始缺省 "10m"
    move_warn_after: float = 2 * 3600.0  # 秒; YAML 原始缺省 "2h"
    low_space_warn: int = 10 * 1024**3  # 字节; YAML 原始写法 "10GiB"
    assume_shared: bool = False
    pending_tag: str = ""  # qB 待收尾镜像标签: 空(默认)= 关闭, 零 qB 写; 非空须落在 zRelocate 前缀下
    # qB 的 BT_backup 目录(计划 26-11-11-0259 S1, 单实例标量化): 空(默认)= fastresume 收尾
    # 功能未启用(预检给结构化拒绝, 不影响启动); qB 与本程序不同文件系统时须手写
    bt_backup: str = ""
    # 外部旧路径种子处置总开关(计划 26-11-20-0434 S1/D5): 默认开启(零破坏动作面 ——
    # 不删种/不重加/不跳检/不自动校验, 全程只纳入或通知); 消费面在 relocate_foreign(T2 批)
    foreign_torrent: bool = True


@dataclass
class Config:
    """配置聚合根: 全字段默认(= Config() 即全默认实例), 由 load_config 按 YAML 覆盖构造"""

    main_tick: float = 2.0  # 主循环间隔(秒); YAML 原始缺省 "2s"
    sync_interval: float = 1.5  # 种子状态同步间隔(秒): 只刷新快照, 不跑任务 —— 与 qB 自带 WebUI(1500ms)同量级
    max_tasks_per_tick: int = 20

    state_save_interval: float = 120.0  # 状态周期落盘间隔(秒): 非优雅终止时的状态丢失窗口; 0=关闭(仅优雅退出落盘); 下限 30s 防误配置写放大

    interval: float = 60.0  # 默认任务间隔: 种子列表刷新/种子级内置功能任务的默认 interval, 秒

    data_dir: str = "auto-qb-data"  # 运行时数据主目录: state/锁/日志/跳检备份默认均派生其下(显式配 state_file/log.file 优先)

    state_file: str = "auto-qb-data/state.json"  # 状态持久化文件(规则执行历史/上传量快照); 未显式配置时由 data_dir 派生为 <data_dir>/state.json

    logging: LoggingConfig = field(default_factory=LoggingConfig)

    rules_config: dict = field(default_factory=dict)  # 规则集原始配置: {规则集名: {规则名: spec}}

    remove_similar_tags: bool = False

    # 维护任务站点 tags 部分(add_tags/remove_tags/remove_similar_tags, 经 ctx.maintenance)的执行节奏
    # (计划 26-09-27-1438 D5): interval = 每个内置任务间隔执行(默认 = 迁移前行为);
    # on_change = 添加时执行一次, 之后仅在种子 tags 被外部改动时重检(HR 部分不受影响)
    maintenance_tag_mode: str = "interval"

    add_episode_tags: "AddEpisodeTagsConfig" = field(
        default_factory=AddEpisodeTagsConfig
    )  # 种子添加时自动添加集数标签(名称不含集数时从文件列表解析)

    hr: HRRule = field(default_factory=HRRule)  # 全局 HR 默认输出设置(站点 hr 段未设置时兜底)

    # 跳检(skip-checking)成功后给种子打的标签全局名: 带此标签的种子未经哈希校验, 查找参考种子时
    # 一律排除(防"未验证"经辅种参考链传播)。全局统一, 不按规则覆盖(checking 动作 spec 配同名键
    # 会被校验拒绝), 动作运行时经 ctx 直接读取本值。
    skip_checking_tag: str = "zSkipChecked"

    # 全局标签清理: 彻底删除的标签格式 / 彻底删除无种子的标签格式(均支持正则, regex: 前缀)
    delete_tags: List[str] = field(default_factory=list)
    delete_tags_if_has_no_torrents: List[str] = field(default_factory=list)

    grouping: GroupingConfig = field(default_factory=GroupingConfig)  # 种子分组管理(辅种管理)

    # 已完成种子下载保险丝(计划 26-11-03-0456): 默认关闭; 行为在 core/modules/fuse_mod
    download_fuse: DownloadFuseConfig = field(default_factory=DownloadFuseConfig)

    fs: FsConfig = field(default_factory=FsConfig)  # 文件访问(容器部署路径映射, 空 = 现状)

    web: WebConfig = field(default_factory=WebConfig)  # WEB UI(辅种管理)

    notify: NotifyConfig = field(default_factory=NotifyConfig)  # 主动通知: ERROR/WARNING 日志 -> 平台原生通知

    # HR 在线核实(部分种子 HR 站点): 取 HR 统计页 + 取 .torrent 算 infohash 对账建索引
    hr_check: HrCheckConfig = field(default_factory=HrCheckConfig)

    qbittorrent: QbittorrentConfig = field(default_factory=QbittorrentConfig)

    trackers: Dict[str, TrackerConfig] = field(default_factory=dict)

    # 全局限速曲线(Traffic Monitor): 读取 dat 流量, 按多条 period 曲线聚合, 自动设置 qB 全局速度限制
    global_speed_limit_curve: Optional[GlobalSpeedLimitCurve] = None  # None = 未启用

    # qB 口径流量采样(plan 26-10-03-0946 方案C): 全局/单种两系列周期采样, 供流量图消费
    qb_traffic: Optional[QbTraffic] = None  # None = 未启用(缺省; 键组整体缺省即功能未启用)

    # 全局流量来源(计划 26-10-17-0339 S15): 限速曲线/expr 取数的数据源单点; provider 决定生效来源
    traffic_source: TrafficSourceConfig = field(default_factory=TrafficSourceConfig)

    # 整组迁移(计划 26-10-18-1604 §3.7): 辅种组保存位置迁移; 热重载生效(非 R 级), 默认关
    relocate: RelocateConfig = field(default_factory=RelocateConfig)

    def hr_site_confs(self) -> Dict[str, SiteHrCheckConfig]:
        """{站点名: 站点核实参数} —— 「哪些站点接入了 hr_check」的派生单点(issue hr-site-derive-convention-dup)

        消费的是**绑定结果视图**(loaders 按域名交集派生填充, 配置源在 hr_check.sites.<档案 id>)。
        此前 hr/runtime.site_confs 与 hr/report._site_confs 各抄一份逐字同, 派生口径改在配置
        聚合根收口(runtime/report 已改从本单点取); webui routes/hr 的启用站点派生(webui 半)
        归轮 15 合流 —— 合流时也改从本单点取, 不再各写。
        """
        return {name: tc.hr_check for name, tc in self.trackers.items() if tc.hr_check is not None}


def bt_backup_path_of(config: Any) -> str:
    """当前 qB 的 BT_backup 目录纯读键(计划 26-11-11-0259 S1 标量化读法单点, 派生自 D1/D9)

    读 relocate.bt_backup 标量(单实例; 空/未配置 = fastresume 收尾功能未启用)。消费方:
    relocate 预检的 BT_backup 闸门 + 回收 daemon。模块级函数而非 Config 方法: 预检拿到的
    可能是替身配置(测试 FakeConfig 只备数据属性), 鸭子类型读键对两者一致; strip 兜底空白。
    """
    rel = getattr(config, "relocate", None)
    raw = getattr(rel, "bt_backup", "") if rel is not None else ""
    return str(raw or "").strip()
