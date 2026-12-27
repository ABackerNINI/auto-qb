# 配置参考

> auto-qb 的完整配置手册：通用约定、完整 YAML 示例、全局限速曲线与规则系统、整机流量监视器工具（global-traffic-monitor）。
> 无论用 Web UI 图形化编辑（推荐）还是直接编辑 YAML，**字段与语义完全一致**。功能总览见 [README](../README.md)。

## 两种配置方式

| 方式 | 适用 | 生效方式 |
|------|------|----------|
| **Web UI 设置页**（推荐） | 日常全部配置：基础、qB 连接、日志、通知、站点、规则集、全局限速曲线 | 保存前自动校验（不通过不落盘）→ 自动备份 `.bak` → 立即生效（需重启的项自动回退并提示） |
| **直接编辑 YAML** | 批量调整、纳入版本管理 | 改完**重启程序**生效；启动时全量校验，所有错误一次列全 |

Web UI 表单与 YAML 键一一对应；两种方式可混用——Web UI 保存会写回配置文件，并保留你原有的注释与书写风格。热重载仅 Web UI 保存管线支持，直接改 YAML 后必须重启。

## 通用约定与注意事项

- 启动时全量检查配置（未知配置项 / 必填项 / 格式 / 取值范围 / 规则引用），所有错误一次列全，不会带病运行；显式留空的配置项视为未配置、使用默认值
- 标签 / 分类 / 路径匹配支持正则（`regex:` 前缀）与忽略大小写（`:ignore_case` 后缀）
- Windows 路径请用 `/` 作分隔符（`\` 在正则中是转义符）；路径匹配默认区分大小写
- 速度单位：`B/s` 或 `[KMG]iB/s`；文件大小单位：`B` 或 `[KMGT]iB`；时间单位：`S` 秒 / `M` 分 / `H` 时 / `D` 天（均不区分大小写）
- 以横杠"-"开头的配置可以同时有多个
- **运行时数据目录** `data_dir`（默认 `auto-qb-data/`）：状态文件、单实例锁、日志、跳检备份默认都存放在其下，多实例运行请为每个实例指定不同目录；状态文件路径也可用 `state_file` 显式指定（优先于 data_dir 派生）

## 完整配置示例

```yaml
---
config:
    # qBittorrent 连接信息
    qbittorrent:
        host: 127.0.0.1
        port: 8080
        username: <USERNAME>
        password: (你的 qB 口令)

    # 运行时数据主目录: 状态/单实例锁/日志/跳检备份默认均存其下; 默认 auto-qb-data, 多实例请用不同路径
    data_dir: "auto-qb-data"

    # 主循环任务线检查间隔(0.5S~1H)
    main_tick: 2S
    # 种子状态同步线间隔: 只拉 qB 增量刷新快照/事件, 不跑任务(1S~10M; 默认 1.5S, 与 qB 自带 WebUI 同量级)
    sync_interval: 1.5S
    # 状态周期落盘间隔: 断电/强杀等非优雅终止时最多丢失该窗口内的状态(默认 120S; 须 >= 30S, 0 = 关闭)
    state_save_interval: 120S
    # 每个循环最大执行任务数(1~500, 默认 20), 种子数多可适当增加
    max_tasks_per_tick: 50

    # 内置任务检查间隔(1S~1D; 从上一轮处理结束开始计时，不叠加)
    interval: 60S

    # 日志设置(留空则默认落盘到 <data_dir>/logs/auto-qb.log)
    log:
        file: ""                 # 日志文件路径，默认 <data_dir>/logs/auto-qb.log
        level: INFO              # 日志等级
        max_bytes: 10MiB         # 日志轮转大小(1MiB~1GiB)
        format: "%(asctime)s [%(levelname)s] %(name)s: %(message)s" # 日志格式(与 models.LoggingConfig 缺省一致)

    # Web UI: 辅种管理 + 图形化配置编辑(默认关闭; 推荐的日常配置方式)
    web:
        enabled: false           # 启用后随主程序启动(--dry-run 不启动)
        host: "127.0.0.1"        # 监听地址, 默认仅本机; 改 0.0.0.0 会暴露管理接口
        port: 8080               # 监听端口
        token: (留空)            # 访问密钥; 留空首启随机生成 -> <data_dir>/web.token
        skip_local_verify: false  # 本机(127.0.0.1)访问跳过密钥鉴权直接进入; 对外暴露仍强制
        # skip_check_menu: false  # 右键菜单显示跳检(单选/单组/多选): 默认关闭 = 菜单不显示且 web 端点拒绝; 规则源跳检不受影响
        # 种子转移(计划 26-10-31-0306): 把种子转移到其它下载器; 默认空 = 未配置目标, 功能不可用
        # transfer:
        #     targets:                       # 目标列表, 每项一套独立配置; name 全表唯一
        #         - name: "tr1"              # 目标名(非空、全表唯一)
        #           type: qb                 # 下载器类型: qb(先行) | tr(接口预留)
        #           base_url: "http://127.0.0.1:8081"  # 目标 Web UI 地址(http(s)://; enabled 时必填)
        #           username: (目标用户名)
        #           password: (目标口令)
        #           api_key: ""              # qB 5.x API Key; 非空时经 Bearer 直连, 不走密码登录
        #           enabled: false           # 目标启用开关, 默认关闭(转移是高风险动作)
        #           fields:                  # 转移字段集; save_path 锁死必开, 缺键按模板默认补齐
        #               save_path: true
        #               category: true
        #               tags: true
        #               share_ratio_limit: true
        #               seeding_time_limit: true
        #               up_limit: true
        #               down_limit: true
        #               super_seeding: false  # 唯一默认关闭的字段
        #           after_state: keep        # 转移后状态: keep(保持原状态, 默认) | paused(统一暂停)
        #           skip_check: true         # 跳过校验(默认开; 未完成种子执行层自动降级为校验添加)
        #           path_map: []             # 有序 from->to 保存路径前缀替换; 首条命中生效, 空 = 原样
        #             # - from: "D:/Downloads"
        #             #   to: "/mnt/downloads"
        # 视觉标识映射(计划 26-12-16-0230): 把指定标签/分类映射成行底色标识; 列表顺序即优先级(靠前者优先)
        # 缺省 = 6 项系统预置(待删/特殊/在追/珍藏/暂缓/看过, 只预置定义不预建 qB tag); markers: [] = 清空(零视觉变化)
        # visual_markers:
        #     markers:
        #         - source: tag        # 匹配源: tag(标签) | category(分类)
        #           value: "待删"      # 匹配值(标签名/分类名, 非空; 同一 source+value 只允许一条)
        #           name: "待删"       # 显示名(非空)
        #           color: "1"         # 色号槽位 1~6(固定色板, 逐主题取色)
        #           effect: background # 效果枚举, v1 仅 background(底色); 缺字段自动回落 background

    # 主动通知: WARNING 及以上日志推送系统原生通知(默认关闭)
    # ❗容器部署无效: 无桌面会话, 且 slim 镜像没有 notify-send —— send() 只返回 False, 静默无通知
    notify:
        enabled: true              # 启用主动通知
        min_level: WARNING         # 通知最低日志级别: INFO / WARNING / ERROR
        quiet_hours: "23:00-08:00" # 免打扰时段(支持跨午夜)，时段内跳过发送；留空不启用
        max_per_hour: 20           # 每小时通知上限(正整数且 ≤100)，超出丢弃(防风暴)
        dedup_window: 10M          # 相同通知的去重窗口(≤24H)，0 表示不去重
        # channels: [platform]     # 通知渠道，v1 仅平台原生通知(缺省即启用); 该项暂不在设置页显示(唯一渠道 == 缺省, 勾选与否无差异), 手写在 YAML 里仍然合法

    # 删除种子类似(单词相同大小写不同)的标签
    remove_similar_tags: true

    # 自动添加集数标签，仅种子添加时触发; 模板含 ${episode_first}/${episode_last} 占位,
    # 单集/多集分别配置，多集仅在集数连续时生成，不连续视为不可靠放弃添加
    add_episode_tags:
        enabled: true                                       # 启用自动添加集数标签
        add_tag_single: "zE${episode_first}"                # 单集标签格式
        add_tag_multi: "zE${episode_first}-${episode_last}" # 多集标签格式

    # 种子分组管理(辅种管理)
    grouping:
        enabled: true             # 启用种子分组
        check_missing_files: true # 启用缺文件检查(❗容器部署且未配 fs.path_map 时必须设为 false:
                                  #   程序读 qB 报回的宿主保存路径, 容器里看不到那块盘 ⇒ 误暂停整组;
                                  #   配好映射后可保持 true —— 见 docs/deployment.md §11.3/§11.5)
        missing_tag: MISSING      # 文件丢失时整组添加的标签

    # 整组迁移(计划 26-10-18-1604): 辅种组整体搬到新目录后用链接保持旧路径可读; 默认关。
    # 本段热重载即生效(不需要重启进程); 完整说明见[#整组迁移（relocate）]
    # relocate:
    #     enabled: false             # 总开关; 关 = 三个入口逐字节保持现状
    #     alias_file_threshold: 8    # 文件数 >= 阈值且目录专属(确认后) => 目录别名; 否则逐文件链接
    #     hard_max_links: 2000       # 逐文件链接条数硬上限; 超过且无法用目录别名 => 拒绝
    #     verify: size               # size(默认) | sample(抽样 SHA1)
    #     allow_uac: true            # 允许弹 UAC 提权建 symlink; false = 直接拒绝
    #     move_stall_timeout: 10m    # 停滞判据: dst 不增长且 qB 不在 moving 超过该时长 => 失败
    #     move_warn_after: 2h        # 超过该时长仍在搬 => 只提示"已超预期", 不判失败
    #     low_space_warn: 10GiB      # 别名目标卷低空间告警阈值(只告警, 不暂停)
    #     assume_shared: false       # 显式声明 qB 与 auto-qb 已共享文件系统: 跳过同机探测(回执标注未经验证)

    # 下载目录路径映射(容器部署, plan 26-09-27-1407): qB 报回的宿主路径前缀 -> 本容器挂载点。
    # 留空(默认)= 完全现状(宿主直跑 / Linux 同路径挂载不需要); 配好映射后缺文件扫描/跳检前置/
    # exists()/disk_*()/目录浏览恢复可用, 映射 miss 一律判「不可判定」不误判缺失。
    # 完整说明与 Windows 宿主样例: docs/deployment.md §11.5
    fs:
        path_map: []
        # - from: "D:/Downloads"   # qB 报回的宿主保存路径前缀
        #   to: "/mnt/downloads"   # 本容器挂载点(compose -v D:\Downloads:/mnt/downloads:ro)

    # 全局自动彻底删除标签
    delete_tags:                        # 彻底删除的标签格式，支持正则
        - "M-Team - TP:ignore_case"
        - "regex:^BTSCHOOL$"
    delete_tags_if_has_no_torrents:     # 无种子使用时才删除
        - "@tracker_tags:ignore_case"   # 引用全部 tracker 配置的标签， 并忽略大小写
        - "regex:^zE.*$"                # 删除所有集数标签
        - "MISSING"                     # 删除缺失文件标签

    # 全局 HR 设置(可在 tracker 中单独配置 hr 覆盖全局设置)
    hr:
        add_tag: ''                                                     # 满足 HR 触发条件时添加的标签格式，支持变量: ${required_seeding_time} - 要求做种时长
        add_category: '!!HR${required_seeding_time}!!'                  # 满足 HR 触发条件时添加的分类格式，支持变量
        overwrite_category: false                                       # HR 触发条件时是否覆盖分类 (qb中一个种子只能有一个分类)
        add_tag_for_satisfied: ''                                       # 做种时长满足要求时添加的标签格式
        add_category_for_satisfied: '--HR${required_seeding_time}--'    # 做种时长满足要求时添加的分类格式
        overwrite_category_for_satisfied: false                         # 做种时长满足要求时是否覆盖分类

    # 跳检成功标签(全局统一, checking 动作不可按规则覆盖)
    # 带此标签的种子未经哈希校验, 查找参考种子时一律排除(防"未验证"经辅种参考链传播); 默认 zSkipChecked
    skip_checking_tag: zSkipChecked

    # 全局限速曲线配置 (需配置数据来源, 完整示例见[#全局限速曲线])
    # global_speed_limit_curve:

    # 自定义规则集 (名称以 "_rules" 结尾): 完整示例见[#规则系统])
    # example_rules:
    #     rule1: ...

    # tracker 站点配置 (也可在 Web UI 设置页增删改, 「站点」分区可一键导入缺失站点自动生成默认配置;
    # 用 YAML 时建议先 `--export-yaml missing.yml --only-missing` 导出骨架再改;
    # 缺失站点默认按种子共现合并为一个站点, `--split-trackers` 可拆回逐域名条目)
    trackers:
        tracker1:                                  # 自定义 tracker 站点名称
            domains:                               # 站点域名，可以有多个
                - domain1
                - domain2
            tags:                                  # 自动添加站点标签
                - tag1
                - tag2
            remove_tags:                           # 自动删除站点标签，支持正则
                - tag3
                - tag4
            groups:                                # 站点分组(可多个，供规则 tracker_group 条件按分组筛选；配置层概念，不写种子)
                - 国内
            upload_speed_limit: 1000KiB/s          # 单种上传限速，0 指无限制
            download_speed_limit: 10MiB/s          # 单种下载限速，0 指无限制
            hr:                                    # HR 规则(可覆盖全局设置)
                required_seeding_time: 3D          # 要求做种时间
                required_share_ratio: 2.0          # 要求分享率(0~100)
                extra_seeding_time: 12H            # 额外做种时间防止意外
                condition: 80%                     # 触发 HR 的下载比例(0 < 比例 ≤ 100)；也可用绝对量(须 >0)，如 10MiB
                # 输出四键 add_tag / add_category / add_tag_for_satisfied / add_category_for_satisfied
                # 也可在此覆盖全局；config v4 起站点段显式空串 = 「覆盖为空」(如本站不打标)，整键删除 = 跟随全局
            # rules:                               # tracker 引用规则(完整示例见[#规则系统])
            #     - "@example_rules"               # 引用整个规则集
            #     - "@example_rules.rule1"         # 引用具体规则
        tracker2:
            # ...
```

## HR 在线核实(`hr_check`)

> 🚧 **取数通道已落地(去端口+跨机, 计划 26-10-14-1241)**: 后端起**本地数据端点**(默认只听回环,
> `host` 可配到私网 = NAS/跨机直绑)+ **发现端点**(默认 18788, 扩展只配它即可自动拿到本实例的端点与
> token —— 登记簿按 clone 物理拆分, 发现响应只含本 clone 的实例, 不含同机其它 clone 的)+ 配对码门(非回环默认强制) —— 由
> [`extensions/hr-fetch-proxy/`](../extensions/hr-fetch-proxy/README.md)(浏览器扩展)拉清单并回传
> 页面 DOM 与 `.torrent` 字节 —— 后端**零 cookie / 零直连站点**。装上扩展并在 `channel` 里开启后
> 才会真的在线核实; 没装扩展的实例只读共享站点数据(不会报错, 也不会静默降级为直连)。

部分站点只对**一部分**种子计 H&R, 且不提供可机读的逐种标记 —— 只能上站查。`hr_check` 就是为此而生。
**判定语义是硬编码的, 没有撤退路径**(v3, 计划 26-09-28-1932): 对每个绑定站点的种子按四行判定表出结论 ——
**命中考察中(A) → 受管束**(网站绝对权威, 本地达标与否都管, 删了前功尽弃真吃 H&R); **命中终态档
B 已达标 / C 未达标 / D 已免罪 → 放行**(站点结论已定, 终态不可逆); **覆盖范围内未列出 → 放行**
(站点不管它了); **无有效站点证据 → 本地判据兜底**(达标放行 / 未达标管束 —— 「本地做种达到要求
就可视为完成, 在线核实只是保障准确」)。做种时长 ≥ 3 × 要求时长(程序常量)的种子免除在线对账义务
(不为它翻页下载), 但被动命中考察中仍照常管束。

- **全局段** `config.hr_check`(9 键 = 7 个标量键 + `channel` + `sites`): `enabled`(总开关, 默认 false) + 单频控三键 ——
  `min_interval`(默认 90S, 相邻请求最小间隔, 页面与 .torrent 统一适用, 抖动只向上 +0~25%)、
  `max_requests_per_day`(默认 240, 站点级日额保险, 零点重置)、`max_pages_per_wave`(默认 30,
  单波页数上限安全阀, 到顶该档截断, 下波从头再翻) + `allow_window`(可选, 仅该时段取数) +
  `shared_dir`(多实例共享目录) + `reuse_window`(默认 2H, 数据复用窗 —— 一波取完后的新鲜窗,
  窗内直接复用不取数, 生效 = min(本值, 拉取间隔)) + `channel`。
- **取数通道** `hr_check.channel`(9 键, 去端口+跨机+实例标签): `enabled`(本实例是否有扩展可驱动)、
  `name`(实例标签, 默认空 = 回落 data_dir 目录名, 经发现响应的 `name` 字段供扩展区分实例 ——
  多 clone 目录名天然互异, 目录撞车时才需显式设键; 改后需重启生效)、
  `host`(监听地址, 默认 `127.0.0.1` 同机零感知; 填私网 IP 即跨机直绑/NAS, 只收 IP 字面量或 localhost)、
  `port`(**默认 0 = 交 OS 随机**, 实绑端口经发现端点自动分发给扩展; 显式非零 = 完全旧行为,
  同机多实例必须各不相同, 被占则启动直接报错)、`discovery_port`(默认 18788; 0 = 关闭发现;
  被占自动顺延 +1..+7(连号 8 个 18788-18795), 全占则数据端点照常、扩展退手动)、`pairing`(默认 `auto`: host 非回环时
  发现端点要求 6 位配对码 —— 启动日志/HR 状态卡可见; `on` 恒要; `off` 永不 —— 非回环 + off +
  未配 token 会被校验拒绝)、`token`(留空 = 随机生成到 `<data_dir>/hr.token`; 配了发现后扩展免手抄)、
  `extension_id`(可选: 填了就只放行该扩展 id, 留空 = 靠 token 鉴权; ❗留空时任意扩展 origin 都能带上
  正确 token 调用端点 —— 启动时会记一条 WARNING 提示, 建议把扩展的固定 id 填进来作第二道防线)、
  `request_timeout`(默认 180S: 等扩展回传的上限)。
  !迁移: 旧配置显式 `port: 18788` 会与新默认发现端口相撞(启动即报错) —— 二选一:
  `port: 0`(推荐, 18788 转正为发现端口)或 `discovery_port: 18789`。
  安装与配置步骤见 [扩展说明](../extensions/hr-fetch-proxy/README.md)。
- **站点接入** `hr_check.sites.<站点>`(**唯一站点配置源**, 共 4 键): `enabled`(启用即管) +
  `tracker`(显式绑定; 留空 = 档案按 announce 域自动映射) + `refresh_interval`(拉取间隔, 默认 12H;
  自上次健康波起每隔多久重新拉取, 失败的档位随下一轮自然重试; 点「立即拉取」可越过本闸,
  频控仍生效) + `idle_refresh_interval`(稳态拉取间隔, 默认 24H: 本地无义务对象(对账对象集为空)时
  改用的对账节奏, 对象集一翻非空自动回退拉取间隔并下一轮立即拉取; 须 ≥ 拉取间隔,
  相等 = 等效关闭降频)。页面地址、解析器、种子下载路径、翻页参数、清单形态(listing)这些
  **程序已知、人易配错**的内容由内置站点档案自动填充, 配置里写这些值不再被接受。
- **波次与数据有效性**: 每个对账波都从第 1 页开始、以覆盖全部对象(未对账 ∪ 考察中)为目标 ——
  首波深(大站 20 页级), 此后随种子对账/转终态/做满 3× 单调变浅, 稳态一两页即停。拿到有效的数据
  **永续有效**(终态不可逆), 没有时效只有真伪; 页面失败/解析失效只让该档证据在失效点截断
  (之前的数据照常生效), 下个周期自然重试 —— 没有熔断、没有停用、没有退避。
- **证据防伪**(防改版吞行被误放行): 批量签发「未列出」放行前过两道闸 —— ① A 档流转守恒
  (上波考察中行本波留存率 ≥ 70% —— 管束正证据唯一来源是 A 档, A 只会流向终态档, 总量变化
  不构成漏 HR 面, 故不再设骤降闸); ② 结构完好**且全档有效**的零行波**不签发放行**,
  需 `--hr-confirm-empty <站点>`(或 WebUI 站点卡片「确认空清单」按钮)写一次性人工对账戳 ——
  清单再现任何非零行时确认戳自动失效。❗「全档有效」是判据的一部分: 一页都没取到(A/B/C 全失效)
  或只取到部分档位的波**不算零行波** —— 它连清单都没看到, 说「清单为空」是假话, 会把人引向
  人工对账(2026-10-28 那次 12H 故障正是这么被误导的); 病因在通道侧, 见下面「日志标签」的
  `[HR 通道不可用]`。上波命中考察中、本波没看到的种子**维持管束**(失踪观察期):
  自身位置被覆盖且连续 2 波未重见才判「移出」放行。
- **登录失效**: 页面变成登录页 ⇒ 记 `[HR 登录失效]` 告警(不计失败), 该档截断, 周期自然重试 ——
  只有去浏览器登录才有用。

配置期会直接报错的规则(都是为了不让人踩到「保护静默失效」):

1. **`sites` 的键必须是已登记的档案 id** —— 未入档案的站点不允许启用(运行期只会静默跳过, 必须配置期拦下);
   报错文案会给出当前已支持清单。
2. **启用的站点必须绑定成功** —— 默认映射: 档案已知 announce 域在站点 `domains`(同命名空间)查表,
   双向子域容错, 恰好 1 个命中即自动绑定; 绑不上(0 命中)或歧义(≥2 命中)时报错并要求在条目里
   显式填 `tracker` 指定。绑定的站点还必须配置 `hr` 段, 否则该站的 HR 判定前置条件恒为假,
   整站保护不会有任何提示地失效。

### 已支持站点与绑定规则

启用一个站点 = 在 `hr_check.sites` 下写一行 `enabled: true`, **零 URL / 路径 / 参数 / 域名引用填写**:

```yaml
config:
    hr_check:
        enabled: true
        min_interval: 90S            # 相邻请求最小间隔(页面 + 下载统一)
        max_requests_per_day: 240    # 日额保险
        max_pages_per_wave: 30       # 单波页数上限
        # reuse_window: 2H           # 数据复用窗(波后新鲜窗, 生效 ≤ 拉取间隔)
        sites:
            btschool:
                enabled: true
                # ↓ 三键可省
                # tracker: BTSchool      # 显式绑定(自动映射未命中/歧义时必填)
                # refresh_interval: 12H  # 拉取间隔
                # idle_refresh_interval: 24H  # 稳态拉取间隔(对账对象集为空时; 须 ≥ 拉取间隔, 相等 = 等效关闭)
```

当前内置档案(随版本发布; 新站点/新 adapter 以 `src/auto_qb/config/site_presets.py` 为准):

| 档案 id | 解析器 | web 域(派生 HR 页) | announce 域(默认映射查表键) | HR 页 | 种子下载 | 翻页参数 |
|---|---|---|---|---|---|---|
| `btschool` | `nexusphp` | `pt.btschool.club` | `pt.btschool.club` | `/myhr.php` | `/download.php?id={id}` | `page` |
| `carpt` | `carpt` | `carpt.net` | `tracker.carpt.net` | `/myhr.php` | `/download.php?id={id}` | `page` |

- **绑定 = 映射**: web 域与 announce 域是两个命名空间, **永不互相比对**(CarPT 两域无关正是例证)。
  默认映射查表命中即零配置绑定; 显式 `tracker` 填 trackers 下的条目名直取。
- **旧键**: `trackers.<站点>.hr_check` 已废除 —— config v1→v2 迁移自动改写到 `hr_check.sites`
  (v2→v3 再把条目里残留的 `mode: partial/all` 转为 `enabled: true`), v3 起出现即直接删除, 无常驻兼容。

### 想接的站点不在档案里怎么办

站点「可启用」的判定单点在内置档案表(`src/auto_qb/config/site_presets.py`), 未入档案的站点配置期就会被拒。
新站点按三种情形接入(登记点单点化, 见 `src/auto_qb/hr/adapters/__init__.py` 模块说明):

1. **NexusPHP 标准形态**(`myhr.php` 九列表, 绝大多数 PT 站): 不用写代码, 只在 `site_presets.py` 立一条档案
   (adapter=`nexusphp` + 档案域名 + 页面路径), 随版本发布后即可在 `hr_check.sites` 点选启用。
2. **页面形态变体**(状态参数/表头名不同, 如 CarPT): 写一个薄 adapter 并在 `hr/adapters/__init__.py` 登记名字, 再立档案。
3. **有更便宜的来源**(JSON 接口 / 逐种 HR 标记, 可完全不下载 `.torrent`): 写一个 adapter, 接口不变, 再立档案。

- 站点之间**完全隔离**: 各自一个站点文件(`<data_dir>/hr/<站点>.json`)、各自一把锁、各自一本频控账本 ——
  一个站点失败或正在慢速取数, 不会影响另一个。
- 取数在**登录态下**由浏览器扩展完成(后端零 cookie); 档案里的页面事实**拿不准就先跑一次走查**
  (`--hr-once`) —— 它会如实报「未找到 HR 表(疑似改版)」或「排序假设不成立」, 而不是默默少抓。

❗`hr_check.allow_window` 与 `notify.quiet_hours` **语义相反**: 那个是「这段时间不发通知」,
本项是「只在这段时间取数」。

❗多实例共享同一账号时: 把 `hr_check.shared_dir` 指向各实例都能看到的**同一目录**(网络盘可以,
云同步盘不可用), 并让各实例用**不同的 `channel.port`**。同站点靠「文件锁 + 复用窗」保证只被访问一次,
所以**每台有浏览器的实例都建议开 `channel`** —— 不会双倍访问站点, 却消掉了「只有一台能抓」的单点。

只读走查(不写文件、不连 qB, 可与正式实例并发):

```bash
python src/auto-qb.py config.yml --hr-once
# 用保存下来的页面离线验证解析与索引(目录里按 <档位>.html 命名, 如 A.html)
python src/auto-qb.py config.yml --hr-once --hr-html-dir ./saved-pages
```

只读现状(同样不写盘 / 不连 qB / **不取数**): 把**已落盘**的数据摊开给你核对 —— 各档波次状态
(页数/行数/覆盖边界/截断原因)、守恒观测、放行签发开关、观察期中的种子数, 以及最需要人眼对账的
**明细表**(`tid / 档位 / 上传量 / 下载量 / 分享率 / 还需做种 / 名称 / infohash`; 档位写实际意思 ——
考察中 / 已达标 / 未达标 / 已免罪, 「还需做种」与站点页面同形态, 可逐格核对):

```bash
python src/auto-qb.py config.yml --hr-status            # 每站点最多显示 10 行明细
python src/auto-qb.py config.yml --hr-status --hr-status-rows 50
```

人工对账(写操作, 单独执行): 排查确认「账号的 HR 清单确实为空」后, 用一次性确认戳解除零行波的
签发冻结 —— 之后零行波可正常签发放行, 清单再现非零行时戳自动失效:

```bash
python src/auto-qb.py config.yml --hr-confirm-empty btschool
```

站点级现状在**界面里**也能看: 设置页「HR 在线核实」分区页尾「站点状态」 —— 每站点一段,
写着数据新鲜度(上次取波 / 最近健康波 / 复用窗)、各档波次状态、频控账本、守恒观测,
以及一句「**现在为什么不放行**」; 零行未确认的站点直接给「确认空清单」按钮。
其中「通道」一行是**病因位**: 正常 / 静默 / 未启用 / **扩展未授权该站点(去扩展选项页授权)** /
**扩展连不上站点网络(查浏览器网络/代理)** —— 后两态出现时, 「现在为什么不放行」会**先说病因**,
不会再劝你去点「确认空清单」或「先让扩展跑一轮取数」(那正是当时做不成的事)。
它与 `--hr-status` 是**同一层数据**(同一个 `hr.status` 快照, 字段口径单点), 只是呈现不同 ——
界面里看到的是「打开时那一刻」的只读快照, 不会触发任何取数。

### 计数口径校准(页头「H&R:」计数, 计划 26-09-29-2036)

部分站点的页头状态栏带一枚「H&R:」计数条(摘要形, 每页都有): BTSchool 是 2 个数
(`H&R:考察中/未达标`, 未达标红色加粗), CarPT 是 3 个数(`H&R:考察中/未达标/上限`,
上限 = 处罚阈值不是行数)。后端把其中**档位行的声明数**(考察中 / 未达标)当作每档一枚
「当波自报的绝对行数真值」参与对平: 某档翻到全深度后, 实抓行数必须与声明对平,
对不平当波**冻结批量「未列出」签发**(下一波自愈; 连续 3 波对不平会 ERROR 升级提示走查)。
这道防线与分页标记完全解耦 —— 翻页标记失效时页头计数仍然说真话, 是清单防误放行的最后一道闸。

当前已启用: **BTSchool**(2 数, 考察中位已样张实证)与 **CarPT**(3 数, 取前两位)。
两站页头都没有「已达标」位 ⇒ 已达标档无声明(不猜); 也因此「三档全 0 自证空集」不触发,
零行波仍走 `--hr-confirm-empty` 人工确认。截断 / 未翻完的波实抓 < 声明是预期差值,
只记进 notes(`实抓 N/声明 M, 差 X 行`)不告警不冻结。

展示面与行为面同口径(M3, 2026-09-30): 「各档声明齐全且全 0」= 计数自证空集的站点**无需人工戳** ——
`--hr-status` 零行尾注标「计数自证空集, 无需人工确认」, WebUI 摘掉「零行未确认」标签与「确认空清单」
按钮; 站点状态块「各档波次」以徽章逐档显示 `rows/声明` 与对不平态。无计数 / 声明不全的站点维持原样。

给新站点启用计数的铁律 —— **宁可不用, 不可错用**(校准错误 = 永久假冻结):

1. 先采当期样张: 计数条原文 + 对应档位**翻到末页**的完整页面, 归档留存;
2. 实证「计数 == 全深度翻页实抓行数」(用项目 parser 对样张实抓核对), 每个数字的档位语义逐一钉死;
3. 覆写 `hr/adapters` 里该站 adapter 的 `parse_counters`, 把样张路径 / 载体形态 / 推导规则 /
   实证日期写进 adapter docstring —— 证据链留档, 下一个人接手时不用重新考古;
4. 位数为 0 或与钉死的位数不符一律返回空(无证据降级回现状), 绝不猜。

### 出问题时先看日志标签

「需要人做点什么」的事件在日志里都带标签前缀(可直接 `grep "[HR "` 过滤):

| 标签 | 意思 | 该做什么 |
|---|---|---|
| `[HR 登录失效]` | 那个浏览器里的站点登录态掉了(页面变成登录页) | 去该浏览器登录这个站点(该档截断, 周期自然重试) |
| `[HR 页面改版]` | 表头找不到 / 字段缺失 / 排序崩塌 / 守恒或骤降不过 ⇒ 该档截断; 计数对不平 ⇒ 当波冻结批量签发(下波自愈) | 人工核对站点 HR 页结构与页头「H&R:」计数; 连续 3 波失效 / 对不平会 ERROR 告警建议走查 |
| `[HR 通道静默]` | 端点长期没被扩展联系(浏览器没开 / 扩展停用 / 端口或 token 不一致) | 按告警里列的**受影响站点**逐个自查 |
| `[HR 通道不可用]` | 取数请求**没发出去**(与「站点给了坏页面」是两回事, 故**不推进**档位连续失效计数, 也不会带 `[HR 页面改版]`)。三种: ① 扩展**未授权该站点**(MV3 站点 origin 是可选权限, **重装/重载扩展会清空**) ② 扩展到该站点的**网络请求失败**(DNS / 代理 / VPN / 断网) ③ 等扩展回传超时(浏览器没开 / 任务没被轮询到) | ① 打开扩展选项页 →「② 站点权限」看每行右侧状态列, 点「授权未授权站点」(徽标红底 `!` 是同一信号) ② 查浏览器所在机器的网络 / 代理 / VPN 规则 ③ 确认浏览器与扩展在运行 |

❗**日志里出现 `配额/间隔受限(间隔: 还差 Ns)` 不是故障** —— 那是后端在按自己的频控节奏取数:
波内每个请求之间至少隔 `min_interval`(默认 90s), 默认配置下一波要跑好几分钟是正常的。
这类「被自己拦住」的状态按 INFO 记录(且同一原因只记一次, 不逐轮刷); 只有**页面/字段/翻页问题**、
取数失败、通道静默才会 WARNING —— 因为 WARNING 会被 notify 推成系统通知, 若把频控也算进去就会弹窗轰炸。
启动 / 关闭 / 热重载这些「程序自己决定要发生」的消息同理走 INFO。
想知道「数据到底拉到没有 / 对不对」用 `--hr-status`, 想知道「现在能不能取到数」用 `--hr-once`。

站点数据文件(<data_dir>/hr/<站点>.json, 或 `shared_dir` 下的同名文件)自带两层保护:
每次写盘把上一版留为 `<站点>.json.bak`; 读到**坏文件**(空文件 / 非 JSON)时把现场挪到
`<站点>.json.bad-<时间戳>` 并尝试用 `.bak` 恢复 —— 丢失索引/已取记录等于要重新烧配额抓一遍
(`hr_downloaded` 没了还会重下 .torrent), 所以值得两份。若反复出现这一告警, 先看 `.bad-*` 里到底是什么:
**空文件**通常是写盘被中断或有编辑器 / 同步盘在动这个目录(HR 目录不要放云同步盘)。

## 全局限速曲线

> 本软件自身不监控整机流量，需配一个外部流量数据来源：Traffic Monitor，或随仓的整机流量监视器工具。

根据流量数据来源记录的每日流量，按日 / N天 / 月等周期聚合，上传或下载量达到阈值后自动收紧 qB 全局限速；同一方向命中多条曲线时取**最严**限速。

**数据源只配一处**：顶层 `traffic_source` 段（见下文「全局流量来源」），曲线段不再内联来源 —— 换来源 = 改一个 `provider`，曲线本身不动。

```yaml
---
config:
    traffic_source: # 全局流量来源: 限速曲线与 expr 流量条件共用, 换来源只改 provider
        enabled: true        # 段级总开关(缺省 true); false = 停一切取数(曲线发 off 快照, 不自动拉起工具)
        refresh_interval: 10M # 历史图刷新节奏(10S~1H), 与曲线的 interval 互相独立
        provider: traffic_monitor
        traffic_monitor:
            dat_path: "D:/Programs/TrafficMonitor/history_traffic.dat" # 路径若需使用\，则请使用\\
    global_speed_limit_curve:
        enabled: true            # 功能总开关(缺省 true); false = 整体停用
        interval: 10M            # 曲线任务执行间隔(缺省回退主 interval); 只管读数 + 写限速, 不管图刷新
        curves: # 每条 period 曲线为 curve 单项映射; 重复 period 拒绝
            - curve:
                period: DAY    # 周期，支持 DAY(当天)、MONTH(当月)、ND(最近N天)
                upload_curve:  # 由上传量阈值和对应速度组成，限制上传速度(阈值须严格递增)
                    - 10GiB:   # 上传量小于 10GiB 时，限制上传速度为 6MiB/s
                        upload_speed_limit: 6MiB/s
                    - 20GiB:   # 上传量大于等于 10GiB 且小于 20GiB 时，限制上传速度为 5MiB/s
                        upload_speed_limit: 5MiB/s
                    - 50GiB:   # ...
                        upload_speed_limit: 2MiB/s
                    - 100GiB:
                        upload_speed_limit: 1MiB/s
                download_curve: # 由下载量阈值和对应速度组成，限制下载速度(可省略 = 不管理该方向)
                    - 100GiB:   # 同理
                        download_speed_limit: 5MiB/s
                    - 200GiB:
                        download_speed_limit: 2MiB/s
            - curve: # 多条曲线同方向取最严限速(各 period 口径都需满足)
                period: 7D
                upload_curve:
                    - 50GiB:
                        upload_speed_limit: 4MiB/s
            # ... 可继续添加 MONTH / ND 等周期的 curve
```

> 全局限速曲线也可在 Web UI 设置页以表单 + 阶梯图方式编辑。

### 曲线排序：按 period 自动排序

`curves` 列表在 Web UI 展示与运行时模型里都按 period **自动排序**，手写 `config.yml` 时曲线的先后顺序随意。

**排序键**（键序定义单点）：`day` 最前 < `{N}D`（按 N 的**数值**比较，`2D` < `10D`）< `month` **恒最后**。period 别名（`DAY` / `D` / `1D` → day；`MONTH`）先归一化再判键。`month` 不按当月实际天数参与比较（否则 28–31 天的波动会导致重排翻转），键序恒定，排序幂等。

**三层自动排序**：

- **Web UI 展示**：打开设置页时接口对配置树里的曲线段排序，编辑器打开即有序；树里任一 period 非法（如运行中手改引入）则该次**整段放弃排序**、按原样展示。
- **运行时模型**：程序加载配置时在构造曲线模型前排序（同方向多曲线取最严的合并与列表序无关，排序纯规范面，`period_stats` 日志行序随键序）。
- **UI 编辑**：新增曲线按天数**定位插入**（默认 `1D` 归一为 day，插到同键的 day 条目之后、其余条目之前），不再尾部追加；修改 period 在提交时（失焦 / 回车）整段重排。前端解析不了 period 时同样整段放弃（新增退回尾部追加），不部分重排。

**落盘收敛**：乱序的手写文件不会在启动时被改写（无启动迁移）；下次在 Web UI 保存时经「整体替换」语义自然重排为规范序 —— **注意**：该次保存会丢失曲线段列表项内的注释，需要注释的保存前自行留档；已有序的配置保存走字节稳定路径，注释无损。

### 流量数据来源：Traffic Monitor

[Traffic Monitor](https://github.com/zhongyang219/TrafficMonitor)（[Gitee 镜像](https://gitee.com/zhongyang219/TrafficMonitor)）是一款显示当前网速、CPU / 内存利用率的桌面悬浮窗软件。可以记录每天的上传 / 下载流量，建议开启开机自启，以便持续记录流量。

> **如何找到数据文件路径？** 常规设置 → 配置和数据文件 → 打开配置文件所在目录。其中 `history_traffic.dat` 记录了每天的上传 / 下载流量历史，格式如下：

```text
lines: "30"
2026/09/04 64033621/104743685
2026/09/03 23295975/37857445
2026/09/02 23243979/53483350
...
```

> 希望接入其它流量监控软件可提Issue。若不想依赖外部软件，也可直接用随仓的 **global-traffic-monitor** 工具自己记录整机流量历史 —— 见下节。

## 整机流量监视器工具（global-traffic-monitor）

> 本软件自身不监控整机流量。全局限速曲线的数据来源除了 Traffic Monitor，还可以改用随仓的独立小工具 **global-traffic-monitor**（源码 `tools/global-traffic-monitor/`，Python 包名 `gtm`，TrafficMonitor 替代）：它常驻记录整机流量历史，并在流量变化超阈值时通知 auto-qb 刷新流量图。

**用户不需要配端口、也不需要配密钥** —— 工具把「我在哪」写进发现指针，auto-qb 自己找、自己拉起（见下文「auto-qb 侧：发现与自动拉起」）。

### 定位与边界

- **口径**：整机全适配器合计，默认排除回环（loopback）与 down 状态的网卡，可用 `adapter_include` / `adapter_exclude` 正则再圈定（匹配网卡名）。记账按**逐网卡基线**做差后求和：新出现的网卡只立基线（历史累计不入账），消失的网卡保留记忆（7 天未见才清理），因此断连/过滤集收缩不会把网卡生命周期累计一次性计入当日总量。
- **落盘**：Traffic Monitor 兼容格式 —— 每行 `YYYY/MM/DD 上传KB/下载KB`（KB = 1024B，向下取整），首行 `lines: "N"`；与既有 dat 解析器完全兼容。
- **取数路径**：auto-qb **不需要你配数据目录** —— 工具把真实数据目录写进发现指针 `endpoint.json`，auto-qb 从指针取 `<数据目录>/history_traffic.dat`（配置里没有这个键；工具换目录也不用改配置）。设置页「流量与限速」卡（来源区）状态区显示的「数据目录」就是指针里的值。
- **唯一写者**：工具是历史文件的唯一写者，落盘用「临时文件 + 原子替换」，任意数量读者在任意时刻都看到完整一致的文件（见下方「双写者禁令」）。
- **进程形态**：独立进程 + 开机自启 + **整机单实例**（多 auto-qb 实例共享同一个工具，各自订阅互不干扰）。auto-qb **不守护**它：只负责「发现 → 缺席时拉起一次 → 订阅」，不管它之后死活。
- 工具**不参与限速联动**：限速仍由 auto-qb 按 `global_speed_limit_curve` 的曲线决定。

### 安装、运行与数据目录

```bash
cd tools/global-traffic-monitor
uv sync                                # 独立 venv（工具自带解释器，启动器优先用它），与主项目环境互不污染
uv run global-traffic-monitor --version # 打印版本，验证安装

uv run global-traffic-monitor run      # 前台运行（自启项拉起的是 `python -m gtm run --data-dir <DIR>`）
uv run global-traffic-monitor endpoint # 读发现指针，打印当前 host:port / token_path / data_dir（排障用）
```

**数据目录**默认是**工具安装目录下的 `data/`**（源码态 = `tools/global-traffic-monitor/data/`；编译态 = 可执行文件同级的 `data/`）—— 不取当前工作目录：被 auto-qb 拉起或开机自启时，进程的 cwd 常常是 `%Windir%\system32`，按 cwd 落盘会散到各处。环境变量 `GLOBAL_TRAFFIC_MONITOR_DATA_DIR` 或 `--data-dir` 仍可覆盖（**发现指针不随之移动**）；老版本留在用户目录的数据，首次启动时若目标为空会**一次性自动搬迁**（幂等）。

| 目录 | 位置 | 放什么 |
|---|---|---|
| 数据目录 | `<工具安装目录>/data` | `history_traffic.dat`、`state.json`、`config.yml`、`monitor.token` |
| 发现指针目录（用户级） | Windows `%LOCALAPPDATA%\global-traffic-monitor\`；macOS `~/Library/Application Support/global-traffic-monitor/`；Linux `$XDG_DATA_HOME/global-traffic-monitor/`（缺省 `~/.local/share/...`） | `endpoint.json`（「我在哪」，bind 成功后原子写、优雅退出删）、`instance.lock`（整机单实例锁） |

数据目录里的文件与用途：`history_traffic.dat`（TM 兼容历史）、`state.json`（快照 / 当日累计 / 订阅注册表，每次采样原子写）、`monitor.token`（控制面密钥，首次启动自动生成）、`config.yml`（工具参数，首次经设置页保存后出现）。

**控制面端口是随机的**（`http_port` 默认 `0`，由内核分配）—— 别去猜端口，一切以指针为准（`global-traffic-monitor endpoint` 打印，auto-qb 也是读它）。**全部端点都要请求头 `Authorization`**，其值由 `Bearer` 前缀加一个空格再加 `monitor.token` 文件内容拼成（缺 / 错返回 401）；日常操作走 auto-qb 设置页即可，不必手拼。

### 工具参数

工具参数存在工具数据目录的 `config.yml`，日常经 auto-qb 设置页「流量与限速」卡（来源区）读写（高级项折叠）；也可以直接编辑 YAML 后重启工具（控制面配置写入是**全量覆盖**语义，设置页按「读后写」提交）。

**时间与大小写成复合串**（一个字段一个值）：时间 `5S` / `2.5S` / `5M` / `2H` / `1D`，大小 `1MiB` / `500KiB` / `100GiB`（只认二进制单位 B/KiB/MiB/GiB/TiB，`10MB` 这种十进制写法会被拒）。设置页把它们渲染成「数值 + 单位下拉 + ?」，盘上存的仍是这一个复合串。**旧版写下的裸数值照样能读**（`sample_interval: 5.0` 按秒、`flush_delta_bytes: 1048576` 按字节），工具启动时会一次性把它们改写成复合串（日志里会有一行「旧式数值配置已迁移」）。

| 参数 | 默认 | 说明 |
|---|---|---|
| `sample_interval` | `5S` | 采样间隔；非优雅终止的丢失窗口 ≤ 此值 |
| `flush_delta_bytes` / `flush_interval_s` | `1MiB` / `30S` | 落盘节流：日累计变化 ≥ 1MiB 或距上次落盘 ≥ 30 秒才写盘（首帧必写） |
| `notify_threshold_bytes` | `100MiB` | 通知阈值（当日上下行合计变化） |
| `http_host` / `http_port` | `127.0.0.1` / **0** | 控制面绑定（只建议听回环）；`0` = 内核分配随机端口，真实端口写进指针；改绑定需重启工具 |
| `lease_ttl_s` / `heartbeat_interval_s` | `3M`（180 秒）/ `1M`（60 秒） | 订阅租约与心跳周期 |
| `notify_timeout_s` | `3S` | 单个订阅者推送超时 |
| `adapter_include` / `adapter_exclude` | 空 | 网卡名正则白 / 黑名单（include 先于 exclude；回环与 down 恒排除） |
| `sample_rate_warn_bps` | `1GiB/s` | 单轮速率告警阈值：单卡单方向 `delta / eff_dt`（`eff_dt = min(dt, 3×sample_interval)`）严格超出才 WARNING 并写 `/status.last_spike`；**只告警，不记 0、不改当日累计** |
| `autostart` | true | 自启意图的**唯一裁决点**：显式改成 `false`（设置页关掉开关）= 之后任何拉起都**不**再注册，不会被自动装回 |

`sample_rate_warn_bps` 是 v2 新键，只写数据目录的 `config.v2.yml`（工具启动时自动创建/补齐，文件缺失或缺键才写）；主 `config.yml` 永不含该键，旧版本读不到未知键即可零操作回滚。告警的主告知面是 auto-qb 顶栏常驻横幅（读快照 `gtm_anomaly`，来源 `/status.last_spike`）；设置页「最近异常」行与 GTM `/status` 是次级入口，`gtm.log` 只作取证。

### 开机自启（三平台）

```bash
uv run global-traffic-monitor install-autostart --data-dir <数据目录>   # 注册（幂等）
uv run global-traffic-monitor uninstall-autostart                      # 卸载（幂等）
```

| 平台 | 机制 | 注册项 |
|---|---|---|
| Windows | `HKCU\...\Run` 注册表值（当前用户，登录时触发，**零提权**） | 注册表值 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` → `global-traffic-monitor` |
| Linux | `systemctl --user enable --now` | `~/.config/systemd/user/global-traffic-monitor.service` |
| macOS | `launchctl bootstrap gui/<uid>` | `~/Library/LaunchAgents/com.global-traffic-monitor.autostart.plist` |

- 注册的是一条 `python -m gtm run --data-dir <数据目录>` 守护命令：解释器取执行安装命令时用的那个 python（装了 gtm 的 venv），数据目录解析成绝对路径写死进注册项（登录会话里环境变量不可控）。**换了 venv 或数据目录**，先卸载再注册。
- 幂等判据 = 期望态是否达成（Windows 看 Run 值是否存在，内容与当前参数不一致时覆盖写；Linux / macOS 看单元文件或 plist 内容一致且已启用）；退出码 `0` = 达成（含无需动作）、`1` = 命令失败、`2` = 平台不支持。
- **Windows 走注册表而不是计划任务**：`schtasks /SC ONLOGON` 是「任何用户登录」级系统触发器，普通权限进程创建会被拒（`拒绝访问`），只有提权才能注册 —— 而工具由 auto-qb 以普通权限拉起，无人值守路径上没人点 UAC。HKCU Run 零提权，语义正好是「当前用户登录」。
- **Windows 两条注意**：①Run 值有 260 字符上限（解释器路径 + `-m gtm run --data-dir <数据目录>`），超了注册会 fail-fast 报错（不截断）—— 目录太深就把工具或数据目录挪短；②升级前若曾用**管理员**权限注册过旧计划任务，它会残留，管理员 cmd 执行 `schtasks /Delete /TN global-traffic-monitor-autostart /F` 清掉（报「找不到」= 本来就没有，正常）。
- 设置页的自启开关走同一条路径（经工具控制面 `POST /autostart` 代跑安装器，成功即回写工具 `config.yml` 的 `autostart`），可与命令行混用。**开关状态读指针里的 `autostart_registered`**，auto-qb 自己不存这个状态；**注册失败的原因读指针里的 `autostart_error`**（可选字段，成功/未尝试为 null），设置页在「未注册」后直接显示它 —— 否则用户只看到开关没生效、不知为什么。
- 自启项**不带** `--autostart`（它只是那条守护命令本身）；`--autostart` 只出现在「被 auto-qb 拉起」的那次执行里 —— 意图恒定，真不真注册由工具 config `autostart` 裁决。

### auto-qb 侧：发现与自动拉起

auto-qb 不配端口、不配密钥、不配工具命令行。它做三件事：

1. **读指针** —— `endpoint.json`（用户级指针目录）给出 host / port / `token_path` / `data_dir` / 版本 / 自启是否已注册；
2. **探活** —— 用指针里的地址发 `GET /status`，**200 才算在跑**（残留指针不算，也不阻止拉起；pid 只作展示）；
3. **缺席才拉起** —— 执行工具目录里的**启动器**（Windows `launch.cmd` / POSIX `launch.sh`，随工具发布），detached、**零参数**；拉起后等探活（首次引导 120s、常态 10s），失败按固定 30s 退避重试；探活成功即订阅（别的 auto-qb 实例已经拉起过就不重复拉）。

**为什么是启动器**：工具升级换命令形态（换解释器、换入口、换子命令）时只改启动器内容，auto-qb 零改动 —— 它只认识「执行这个脚本」一步。

### auto-qb 侧配置（traffic_source）

```yaml
config:
    traffic_source:
        refresh_interval: 10M              # 文件读盘节奏(兜底); 与限速曲线的 interval 是两个独立节拍
        provider: global_traffic_monitor   # 一键切换来源: traffic_monitor | global_traffic_monitor | global_traffic_monitor_cpp
        caliber: wan                       # 自动化口径: wan(默认, 公网) | total(总量); 与来源无关
        traffic_monitor:
            dat_path: "D:/Programs/TrafficMonitor/history_traffic.dat"   # provider=traffic_monitor 时生效
        global_traffic_monitor:
            tool_dir: ""           # 工具安装目录; 留空 = 仓库内 tools/global-traffic-monitor
            tool_exe: ""           # 显式可执行文件路径; 非空且存在则优先于启动器(编译版逃生门)
            notify_cooldown_s: 10M # (已退役 26-10-21) 曾是"收到事件后刷新历史图的冷却; 0S = 不冷却";
                                   # 现事件自带权威累计、零读盘直达补丁今日流量, 保留仅为兼容旧配置
        global_traffic_monitor_cpp:        # provider=global_traffic_monitor_cpp 时生效
            tool_dir: ""           # 工具安装目录; 留空 = 仓库内 tools/global-traffic-monitor-cpp
            tool_exe: ""           # 显式可执行文件路径; 非空且存在则优先于默认 exe
```

三点容易踩：

- **没有数据目录这个键**：工具的数据目录由它自己报在发现指针 `endpoint.json` 里，auto-qb 直接取 `<指针.data_dir>/history_traffic.dat` —— 换目录不用改配置，也不会出现"配置写的是旧目录"这种漂移。设置页状态区的「数据目录」显示的就是指针值（只读展示，不可编辑）。
- **严格互斥、不静默回退**：两边的参数可以并存（切来源不必重填），但只有 `provider` 指向的那个参与取数；工具没在跑（指针缺失）时取数为空并报「数据源不可得」，**不会**偷偷回退到 TM 文件。
- 工具的采样间隔 / 通知阈值 / 网卡过滤**不在 auto-qb 配置里**：它们属于工具，经控制面读写、默认即用、设置页高级项折叠。
- **两个节奏别混**：`traffic_source.refresh_interval`（默认 `10M`，10S~1H）管「多久重读一次来源文件」——读盘有成本，全部文件读盘（定时 / 配置切源 / 兜底）都收拢在这一个闸门；`global_speed_limit_curve.interval` 管「多久读一次数据、按曲线写一次 qB 限速」。两者默认都是 10 分钟但**互不影响** —— 把曲线间隔调慢不会让图变慢，反之亦然。曲线没配时前者照常生效（历史图仍有数据）。**工具来源下还有第三条、也是最快的一条**：gtm 阈值事件（默认每累计 100MiB）自带当日权威累计，auto-qb 收到即**零读盘**补丁「今日流量」 pill（26-10-21 起，旧的通知冷却已退役）—— 状态栏从此与设置页工具状态秒级一致（高流量约 10s 内；低流量时事件本身按 100MiB 阈值来，分钟级也远好于旧闸门）。
- 设置页把「**启用** 总开关 + 来源选择 + 工具状态 + 立即拉起 + 以本安装重登记 + 关闭工具」收在一张卡「**流量与限速**」的「数据来源」区里（与限速曲线、qB 流量采样同卡三区）；限速曲线卡只剩曲线本身。状态区五态：未安装 / 未运行 / 拉起中 / 已就绪（绿色）/ 拉起失败。
- **工具相关的三块只在来源=整机流量监视器(工具)时出现**：工具状态、工具参数（高级）、工具文件选择器。选「Traffic Monitor 文件」时它们整块隐藏 —— 那时工具在不在跑与本次取数无关，摆着只会误导。设置页不再有「打开工具设置」按钮：工具控制面是纯 JSON 且全路径强制 Bearer 鉴权，没有 HTML 设置页，点开只会看到 `{"error":"invalid token"}`；工具参数就在卡片里的「工具参数(高级)」调。
- **「启用」与「关闭工具」是两件事**：`enabled: false` 只停取数（曲线发 `off` 快照、不查档、不动 qB，也**不再拉起**工具），工具进程原地留着 —— 适合临时掐掉取数；「关闭工具」则进一步把工具进程停掉：先落盘 `enabled: false`，再 `POST /api/traffic/monitor/shutdown`（**先停订阅再停进程**，否则停的瞬间会被订阅线程抢拉）。**不切 `provider`**，开机自启注册也不动 —— 想恢复就打开「启用」，工具会按需重新拉起。确认框会列出受影响的功能（限速曲线 / expr 流量条件 / 历史流量图），清单来自 schema 字段的依赖元数据。

逐键校验边界由 `src/auto_qb/config/schema/` + `validate_config` 定义（键面快照基线：`tests/unit/fixtures/config_key_surface.txt`，再生入口 `commands run test.keys-update`）；工具侧完整说明见 [工具 README](../tools/global-traffic-monitor/README.md)。

### 多安装 / 多实例：正主注册与「以本安装重登记」

同机多个 auto-qb clone 可能各带一份 gtm 安装（数据落点默认跟随安装）。**正主注册**制度（计划 26-10-20-1316 §03，全部逻辑在工具侧，auto-qb 零记录读写）：

- **谁是正主**：整机只有一个安装写数据，登记在用户级指针目录的 `primary.json`（三处 ID：安装 `tool-id` / `primary.json` / 数据 `<data>/tool-id` 一致才握笔）。
- **非正主即让位**：非正主安装的工具启动时**代拉正主后立即退出**，自身零写入 —— 工具死亡后无论哪个 auto-qb 先启动，数据都回到同一个落点，两份数据不会分裂。
- **状态区注记**：让位/被拒时工具在 `deferred.json` 写注记，auto-qb 状态区「正主注册」行只读展示（含人读处置指引）。
- **「以本安装重登记」**（claim，唯一人工易主通道）：二次确认后有界前台执行安装内 `claim.cmd` / `claim.sh`（零参数启动器，D19 同族）。护栏：工具正在跑 → 拒绝（先「关闭工具」）；数据目录属于其它安装 → 拒绝。标准流程 = **停止工具 → 以本安装重登记 → 立即拉起**。
- **纪律**：禁止拷贝安装目录（同 id 异路径会被拒绝）；新机先启想当正主的那份；移动安装目录 / 归并存量分裂数据都是显式人工动作，详见[工具 README 的「正主注册与让位」](../tools/global-traffic-monitor/README.md)。

### 迁移：从 Traffic Monitor 切到整机流量监视器（检查单）

前置：记下当前 `traffic_source.traffic_monitor.dat_path`（回退要改回来）。并存期 Traffic Monitor **继续照跑、只作对照读**。

1. **装工具** —— 上面「安装、运行与数据目录」的命令；`global-traffic-monitor --version` 有输出即过。
2. **试跑核对落盘** —— `uv run global-traffic-monitor run` 前台跑 1~2 分钟，Ctrl+C 退出；`<工具目录>/data/` 应出现 `history_traffic.dat`（首行 `lines: "1"`）、`state.json`、`monitor.token`；`state.json` 里的当日累计每帧都在涨，dat 行按落盘节流（变化 ≥ 1 MiB 或 ≥ 30s）刷新。
3. **正式起工具** —— 什么都不用做：切到 `provider: global_traffic_monitor` 后，auto-qb 发现它没跑会自动拉起（顺带按工具 config 裁决注册自启）；想手动起也行，注册自启用 `install-autostart --data-dir <正式目录>`。
4. **核对端点活着** —— `uv run global-traffic-monitor endpoint` 打印 `host:port` 与 `token_path`；对该地址的 `/status` 不带凭据应 401，带上凭据返回 JSON（含当日累计 / 末事件号 / 订阅者数 / 文件路径）。
5. **切来源** —— 设置页「流量与限速」→「数据来源」把来源选成整机流量监视器（或 YAML 改 `provider`）；**不用填任何路径** —— 工具的数据目录由发现指针给出（状态区「数据目录」显示的就是它，只读）。工具没在跑时曲线会报「数据源不可得」而不是回退 TM（不静默回退）。保存即热生效。
6. **确认取数换轨** —— 状态区显示「已就绪」（端口 / PID / 版本 / 数据目录 / 自启是否已注册）；限速曲线任务下一轮从工具 dat 读；顶栏 / 历史流量弹层会在工具推送通知后刷新（阈值默认 100 MiB）—— 也可能先被前端既有轮询刷新，两者都属正常。
7. **并行对照 24h** —— 见下节；未达标不要摘 TM。
8. **摘 TM** —— 停用 Traffic Monitor 的开机自启或退出它（它的历史文件留着不动）。此后整机流量历史只有工具一个写者。

回退（任一环节不对）：把 `provider` 改回 `traffic_monitor`（`dat_path` 一直留着，不用重填）；需要时 `global-traffic-monitor uninstall-autostart` 并停掉工具进程。

### 并行对照（24h，对照验收判据 E1）

- **做法**：迁移前让 TM 与工具 **并存各写各的文件**（互不干扰），跑满 24h 后比较同一天的日累计；差异达标再按上节第 8 步摘 TM。
- **口径差异先排除**：工具是「整机全适配器合计，排回环 / down」；TM 记录的是你勾选的网卡。机器上有虚拟网卡 / VPN / 多网卡时两者天然有差 —— 想严格对照，把工具的 `adapter_include` 正则收窄到与 TM 相同的网卡集合再比。
- **容差**：同日同方向相对偏差 ≤ 5% 视为吻合（要求两侧都覆盖全天；任一侧当天晚启动 / 中途退出，该日不可比）。
- **对照脚本**（Python，只读两份 dat；把两个参数换成实际路径）：

```python
import re
import sys
from pathlib import Path

ROW = re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d+)/(\d+)$")


def load(path):
    days = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        m = ROW.match(line.strip())
        if m:
            y, mo, d, up, down = m.groups()
            days[f"{y}-{int(mo):02d}-{int(d):02d}"] = (int(up) * 1024, int(down) * 1024)
    return days


tm, gtm = load(sys.argv[1]), load(sys.argv[2])
for day in sorted(set(tm) & set(gtm)):
    cells, same = [], True
    for name, a, b in (("up", tm[day][0], gtm[day][0]), ("down", tm[day][1], gtm[day][1])):
        rel = abs(a - b) / max(a, b) if max(a, b) else 0.0
        same = same and rel <= 0.05
        cells.append(f"{name} {a / 1048576:.1f} vs {b / 1048576:.1f} MiB ({rel * 100:.2f}%)")
    print(day, "PASS" if same else "CHECK", " | ".join(cells))
```

### 双写者禁令

- **同一份历史文件永远只能有一个写者**：要么 TM、要么工具 —— 并存期各写各的文件，绝不能让两者写同一路径（后写者会把对方的日累计覆盖成自己的读数，历史直接错乱，且两边都察觉不到）。
- 并存期 TM **只作对照读**：不要用工具去写 TM 正在写的那份文件；反过来，也不要把 TM 的输出目录设成工具的数据目录。
- 工具自身**整机单实例**：锁锚在用户级指针目录（`instance.lock`，不是数据目录），第二个实例在**绑端口之前**就 fail-fast，不会占端口、不会抢写。
- `provider` 指向谁，auto-qb 的取数就以谁为准（工具面取 `<data_dir>/history_traffic.dat`）；迁移完成后建议停掉 TM 的记录，避免两个来源被误引用。

## 整机流量监视器 C++（global-traffic-monitor-cpp）

> 源码与入库二进制在 `tools/global-traffic-monitor-cpp/`，计划见 [26-12-20-2238-plan-gtm-cpp.html](../memory-bank/plans/26-12-20-2238-plan-gtm-cpp.html)。与 GTM 并存（数据互不相通、每个 auto-qb 实例只接一个、可同机同时运行），GTM 一行不改；目前只做 Windows x64，其它平台留后续方向。

### 四件事与提权边界

- 要装一个 **Windows 采集服务**（`global-traffic-monitor-cpp-collector.exe`），编排层以普通权限运行。
- **启用 / 升级 / 卸载各需一次管理员确认**，日常运行零提权；auto-qb 只转发动作到工具控制面 `POST /collector`，**自己不发起 UAC、不安装服务**。设置页点击前写明会弹管理员确认。
- 服务只做网络字节的累计与分类，**不读流量内容**。
- 不装采集服务时**只有总量口径**：公网与内网列不可用，自动化按总量口径继续工作并留痕。

### 口径与规则变量

- `traffic_source.caliber`（`wan` 默认 / `total`）是 **auto-qb 侧**开关，与来源无关。`sys.upload_today` / `sys.download_today` / `sys.upload_month` / `sys.download_month` 跟随该口径；另有 12 个指名变量 `sys.{wan,total,lan}_{upload,download}_{today,month}`。指名三族在对应序列缺失时报错、该规则本轮跳过，不静默按 0 记账。
- 日序列文件 `history_traffic.tsv` 首行 `# schema=1`，固定 10 列：`date`、`total_up/down`、`wan_up/down`、`lan_up/down`、`gap_count`、`gap_seconds`、`flags`。字节不取整；`-` 表示不可用（`imported` 日公网按总量计、内网列 `-`）。聚合窗口内任一天缺公网/内网序列 ⇒ 整窗不可用；跟随口径退回总量并提示，当日缺口按总量计入公网并留痕。
- 顶栏今日流量默认公网，点开轮换总量与内网；历史图默认公网、可切换总量与内网；未启用内外网拆分（按总量口径）时状态栏有可关闭提示「当前按总量口径」，不弹模态框。

### 发现、导入与设置页

- 第二指针目录：Windows `%LOCALAPPDATA%\global-traffic-monitor-cpp\`，`endpoint.json`（`schema=1`），数据文件 `<数据目录>/history_traffic.tsv`。非 Windows 上该 provider 值合法但按未安装降级。
- 设置页「流量与限速」→「数据来源」选「整机流量监视器 C++」后出现采集服务卡：讲清上面四件事，提供**启用 / 升级 / 卸载 / 从 GTM 导入**四个按钮；状态覆盖未安装、已安装运行中、服务已停止、有新版本待升级、当前按总量口径、当日有缺口、上次操作失败。
- 「从 GTM 导入」经 `POST /api/traffic/monitor/import` 把 GTM 历史日一次性补进 gtm-c++（已有日期不动，导入日公网按总量计、内网 `-`）；工具的 `POST /collector` 动作经 `POST /api/traffic/monitor/collector` 代理并返回 202，结果由 `GET /api/traffic/monitor/status` 的 `collector` 段轮询。
- 工具侧配置与端点细节见 [工具 README](../tools/global-traffic-monitor-cpp/README.md)；键面权威仍归 `src/auto_qb/config/schema/` 与 `validate_config`。

## qB 流量采样（qb_traffic）

按采样间隔周期记录 qB 口径的上传/下载流量（读 qB 内存快照，零新增 qB 请求），供 Web UI 流量图（1m~24h 十个视图）消费。整段缺省或 `enabled: false` = 不建采样任务不建目录零文件（保守默认）。

```yaml
config:
    qb_traffic:
        enabled: true          # 功能总开关（默认 false）
        sample_interval_multiplier: 1   # main_tick 整数倍数，int >= 1，默认 1 = 跟随主循环节拍
        flush_interval: 10M    # 批量落盘周期（60S~1H，整数秒；默认 10M）
        raw_window: 24H        # 高分辨率采样行保留窗（1H~90D）
        rollup_window: 30D     # 小时均值行保留窗 + 系列淘汰龄（7D 起，无上限）
```

- `sample_interval_multiplier`：采样间隔写成 `main_tick` 的**整数倍数**（`int >= 1`，默认 `1` = 跟随主循环节拍，即 `1 × main_tick`）。生效间隔 = `倍数 × main_tick` 秒，硬校验上限 `600s`（倍数本身无独立上限）——有效秒数超限启动时直接拒绝。整数倍数语义下不再存在「非整倍」失配，原「下限 `main_tick` / 非整倍运行期告警」口径随之退役。它同时是 24h 流量图的曲线颗粒，倍数越小曲线越细但存储体量线性增长。**升级行为变更**：旧版未显式配置 `sample_interval` 的存量默认是 30s，现改为 `1 × main_tick`（缺省 `main_tick = 2.0s` 即 2s，raw 行数约增至 15×，视图桶数因 `MAX_RAW_BUCKETS` 封顶不变）；要回到旧密度可显式写 `15`（`15 × 2s = 30s`）。旧秒值键 `sample_interval` 已退役（硬切）：残留按未知键启动即拒绝，存量配置由 config v6→v7 升级链自动换算为等价倍数。
- `flush_interval`：采样点先入内存缓冲，每过一个落盘周期单次批量追加写盘；越大写盘越少，但断电 / 强杀等非优雅终止时最多丢失该窗口内的采样点（默认 10 分钟）。

## 整组迁移（relocate）

把辅种组整体搬到新目录（腾挪盘位、集中存储）：搬完在旧目录用**文件链接 / 目录别名**让原路径继续可读；搬迁落位只记账，由回收 daemon 在 qB 下线窗口批量改写 fastresume 收尾（fastresume 收尾依赖本段 `bt_backup` 标量键，留空 = 迁移预检拒绝；可在设置页点「自动探测」回填，qB 与本程序不同文件系统时须手写路径），qB 重启后成员原生加载新路径，不需要手动逐种改位置。收尾窗（armed/rewritten）的组可直接再迁；仍拦截的是同组前段相位（moving/watching/moved）。默认关闭 —— `enabled: false`（缺省）时三个入口（WebUI「移动位置」/规则 `move_to`/添加对话框）逐字节保持现状。

**推荐以管理员身份运行 auto-qb** —— Windows 上未开开发者模式时创建符号链接需要提权，以管理员身份运行可免去每次迁移的 UAC 确认（`allow_uac: false` 则直接拒绝、不弹窗）。

```yaml
config:
    relocate:
        enabled: false             # 总开关（默认 false；关闭 = 三入口保持现状）
        alias_file_threshold: 8    # 文件数 >= 阈值且目录专属（二次确认后）→ 目录别名；否则逐文件链接
        hard_max_links: 2000       # 逐文件链接条数硬上限；超过且无法用目录别名 → 拒绝
        verify: size               # size（默认）= 文件数+总大小对齐；sample = 抽样 SHA1
        allow_uac: true            # 允许弹 UAC 提权建 symlink；false = 直接拒绝
        move_stall_timeout: 10m    # 停滞判据：dst 不增长且 qB 不在 moving 超过该时长 → 失败（不搬回）
        move_warn_after: 2h        # 超过该时长仍在搬 → 只提示"已超预期"，不判失败
        low_space_warn: 10GiB      # 别名目标卷低空间告警阈值（只告警，不暂停）；0 = 不告警
        assume_shared: false       # 显式声明 qB 与 auto-qb 已共享文件系统：跳过同机探测（回执标注未经验证）
```

- 本段与 `fs`（容器路径映射，改完要重启进程）分开：由迁移模块认领，**保存配置即时生效**，不需要重启。
- 文件链接 = 逐文件建链接（symlink；不支持时按平台探测结果用硬链接 / junction）；目录别名 = 整目录一条链接 —— 它会让该目录以后新增的种子也落到新位置，执行前会勾选确认。
- 大小单位只认二进制单位（`10GiB`，与全仓 `parse_fsize` 一致）；时间单位 `S/M/H/D`。
- 键面单一出处：`src/auto_qb/config/schema/`（快照基线 `tests/unit/fixtures/config_key_surface.txt`）。

## 规则系统

规则集名称以 `_rules` 结尾，挂在 `config` 段下；tracker 通过 `rules` 引用（`@规则集` 引用整组，`@规则集.规则名` 引用单条）。同一 `rules` 列表内重复引用同一条规则会被配置校验拒绝（同一引用写一次即可）：启动 / 保存时的配置校验直接报错（`规则引用重复(与第 N 条相同)`），不会静默去重或改写配置。规则同样可在 Web UI 设置页以卡片 + 选择面板方式编辑（13 种条件 / 12 种动作的选择、排序与参数）。

```yaml
---
config:
    example_rules: # 🚧
        rule1:
            enabled: true
            trigger: interval                      # 触发时机: interval / on_torrent_added / on_torrent_state_enum_changed / on_torrent_deleted / on_torrent_field_changed
            interval: 60S                          # 执行间隔(interval 触发时使用)
            # watch_fields: [tags, category]       # 仅 trigger: on_torrent_field_changed 时允许; 列出要监听的字段
            execute_once: never                    # 去重: never/once/daily/hourly 🚧
            cooldown: 0S                           # 距上次执行成功不足该时长则跳过 🚧
            conditions:                            # 筛选条件必须全部满足
                - path: /path/to/file              # 路径，支持正则
                - size: ">=100MiB"                 # 文件大小
                - tags:                            # 标签(不同标签组之间为或)
                    - tag1,tag2
                - category:                        # 分类
                    - category
                - trackers:                        # tracker 自定义名称(不同组之间为或) 🚧
                    - tracker1
                - state:                           # 语义化状态(不同组之间为或) 🚧
                    - is_complete&is_uploading     # 已完成且正在上传(& 连接)
                - hr: condition-met                # condition-met/condition-not-met/satisfied 🚧
                - date_time:                       # 当前时间 🚧
                    day_of_month: 1-31
                    day_of_week: 1-7
                    time: 10:00-23:00
                - seedtime: "<24H"                 # 做种时长 🚧
                - upload_ratio: ">1.5"             # 上传比率 🚧
                - freespace:                       # 剩余空间 🚧
                    path: "R:/"
                    amount: "<100GiB"
            actions:                               # 动作顺序执行，默认一个出错后续不执行
                - checking:                        # ⚠️ 校验/跳检(见下方 checking 动作说明) 🚧
                    basic_check: filelist          # filelist/piecehashes/custom
                    with_reference:                # 有参考种子(已完成的同组种子)
                        enabled: true              # 启用
                        mode: skip-checking        # skip-checking 跳检(风险可控)/full-checking 全量校验
                        auto_start: true           # 校验成功后自动开始
                    without_reference:             # 无参考种子
                        enabled: true              # 启用
                        mode: full-checking        # full-checking 安全；skip-checking 高风险
                        auto_start: true           # 校验成功后自动开始
                - start: true                      # 开始
                - stop: true                       # 暂停
                - print_torrent_details: true      # 打印种子详情到日志(只读留档; on_torrent_deleted 唯一允许动作)
                - add_tags:                        # 添加标签，支持变量
                    - tag-format1
                - remove_tags:                     # 删除标签，支持正则和变量
                    - tag-format3
                - add_category:                    # 添加分类
                    format: category-format
                    overwrite: true                # 强制覆盖已有分类
                - remove_category: true            # 自动删除站点分类
                - move_to:                         # ⚠️ 移动保存路径 🚧
                    path: /path/to/move/to
                    overwrite: true
                - reannounce: true                 # ⚠️ 强制汇报 tracker(有风险) 🚧
                - upload_speed_limit: 1000KiB/s    # 上传速度，不覆盖单数值
                - download_speed_limit: 1000KiB/s  # 下载速度，不覆盖单数值
    trackers:
        tracker1:
            domains:
                - domain1
            rules:                                 # tracker 引用规则
                - "@example_rules"                 # 引用整个规则集
                - "@example_rules.rule1"           # 引用具体规则
```

### 触发时机

| 触发时机                         | 状态      | 说明                                                                 |
|----------------------------------|-----------|----------------------------------------------------------------------|
| `interval`                       | ✅ 已实现  | 固定时间间隔循环一次                                                 |
| `on_torrent_added`               | ✅ 已实现  | 新种子添加时事件触发；checking 等异步动作经 rule-event 断点续跑       |
| `on_torrent_state_enum_changed`  | ✅ 已实现  | 种子 qB 状态枚举发生变化时事件触发                                   |
| `on_torrent_deleted`             | ✅ 已实现  | 种子删除时触发（现场为删除前快照）；仅允许 `print_torrent_details`    |
| `on_torrent_field_changed`       | ✅ 已实现  | 监听字段变化时事件触发；须配 `watch_fields` 键列出监听字段（见下）    |

`interval` 触发的规则未显式配置 `interval` 时，默认每个主循环 tick 检查一次（等价 `0S`，既有行为）；显式配置时必须 > 0。

`watch_fields` 仅在 `on_torrent_field_changed` 触发下允许配置（其它触发时机下出现即配置报错）：非空列表，取值限 `tags` / `category`（`state` 已有专属触发时机、`amount_left` 高频变化事件化即噪音，均不入白名单）。

### 筛选条件（13 种）

| 条件                     | 说明                                                                                      |
|--------------------------|-------------------------------------------------------------------------------------------|
| `path`                   | 保存路径，支持正则，使用 `/` 分隔符                                                         |
| `size`                   | 文件大小限制，支持比较符 `> < >= <=`                                                       |
| `tags`                   | 标签，不同标签组之间为或关系，支持正则和 `${required_seeding_time}` 变量                    |
| `category`               | 分类，支持正则和变量                                                                       |
| `trackers`               | tracker 自定义名称，不同组之间为或关系，支持正则                                            |
| `tracker_group`          | 站点分组：匹配站点 `groups` 字段声明的分组（配置层概念，不写种子），不同组之间为或关系，支持正则 |
| `state`                  | 语义化状态（见[状态映射表](#状态映射表)），支持 `&` 连接多个状态                             |
| `hr`                     | HR 筛选：`condition-met`（满足触发）/ `condition-not-met` / `satisfied`（满足要求 + 额外时长） |
| `date_time`              | 日期时间：`day_of_month` / `day_of_week` / `time`（`time` 为 `HH:MM-HH:MM`，支持跨午夜如 `23:00-08:00`；**按分钟粒度判定，端点所在的整分钟都算在内**，故 `00:00-23:59` 即全天） |
| `seedtime`               | 做种时长                                                                                  |
| `upload_ratio`           | 上传比率                                                                                  |
| `freespace`              | 指定路径剩余空间                                                                          |
| `expr`                   | 表达式条件：一行表达式自由组合种子字段与函数（如 `sys.dl_speed > 1`），名字带作用域前缀 `tor.* / tracker.* / sys.*`，编译期校验 |

### 动作（12 种）

| 动作                                          | 说明                                                                                       |
|-----------------------------------------------|--------------------------------------------------------------------------------------------|
| `checking`                                    | 校验 / 跳检：skip-checking (⚠️ __<font color="red">有风险!</font>__) 或 full-checking（安全） |
| `start` / `stop`                              | 开始 / 暂停种子                                                                            |
| `print_torrent_details`                       | 打印种子详情到日志（只读留档，不操作种子；`on_torrent_deleted` 触发下唯一允许的动作）        |
| `add_tags` / `remove_tags`                    | 添加 / 删除标签，支持正则和变量                                                             |
| `add_category` / `remove_category`            | 设置 / 清空分类，支持强制覆盖                                                               |
| `move_to`                                     | 移动保存路径                                                                               |
| `reannounce`                                  | 强制汇报 tracker (⚠️ __<font color="red">有风险!</font>__)                                 |
| `upload_speed_limit` / `download_speed_limit` | 单种上传 / 下载限速 （⚠️ 注意上传限速过低有风险）                                            |

> **已退役键**（plan 26-11-01-0106 W1）：`stop_following_rules_if`（规则级）与伪动作
> `ignore_next_action_error` 不再被引擎消费——配置校验仍识别两键用于升级检测：含键规则在
> **载入时自动转为未启用**（enabled=false）并出警告，配置原内容原样保留供改写；Web UI 规则卡
> 会对含键规则显示「未启用·含退役键」徽标与升级提示。改写指引：`ignore_next_action_error` 的
> 等价新写法为 `on_error: {policy: continue}`（`on_error` 随 W2 落地）；确需「首中即停」请等
> 引擎级 `evaluation` 选项（W4）。

### 去重与一次执行

- 规则默认 `execute_once: never`，只适合幂等动作（加 / 删标签、设分类）
- 非幂等动作（校验、开始、强制汇报、限速）**必须**配置 `execute_once` 或 `cooldown`，否则会在条件成立期间反复触发
- `execute_once` 取值：`never` / `once`（每种子仅一次）/ `daily`（每种子每天最多一次）/ `hourly`（每种子每小时最多一次）
- `cooldown` 可覆盖 `execute_once` 粒度，如 `execute_once: never` + `cooldown: 10M`
- 执行历史保存在数据目录的状态文件中，按 `规则名 + 种子 + 时间窗口(日/小时)` 记录；`daily` 按自然日切换
- 跳检另有独立兜底：同一种子当日只跳检一次（跨规则生效）+ 全量校验失败冷却窗口（`recheck_fail_cooldown`，缺省 1H，见下文「checking 安全保障」⑤）+ 全量校验连续失败 3 次当日冷却（防损坏文件反复校验死循环，次日重置）+ 强制汇报运行时最小间隔 10M（不依赖规则去重）

### 动作结果与错误处理

- 每个动作返回统一结果（`ActionResult` 四态，引擎侧口径以 `memory-bank/rule-system/rules-and-triggers.md`
  「Rule.process() 执行语义」为单一事实源）：
  - `success`：动作执行成功（dry-run 同样返回 `success`），继续后续动作
  - `failed`：API 非 200 / 抛异常 / 前置检查未通过，按动作 `on_error` 三档分派（见下）
  - `skipped`：条件不满足未执行（如标签已存在、分类已设置、段未启用），**不算失败**，继续
  - `pending`：动作已提交等待异步完成（目前仅 `full-checking` 校验），本轮规则执行在此中断、
    记断点待恢复；续跑从断点动作继续，并跳过条件评估与去重
- 动作 `failed` 按 per-step `on_error` 三档分派（W2 已落地）：`stop`（缺省）= **中断本条动作链**
  （后续动作不再执行）；`continue` = 记 WARNING 后继续后续动作；`retry` = 任务级 requeue
  （按 `backoff` 推迟重试，上限 `retries`，耗尽按 `stop` 收场）
- 规则级每轮执行结论为单值 verdict：`no_match` / `error` / `deduped` / `no_op` / `pending` /
  `executed` 六档 + `retry`（动作失败且该动作 `on_error.policy: retry` 时）——条件求值出错时本条
  规则本轮跳过（`error`），不影响其它规则；完整 verdict 表见上引主题文档
- 旧的 `stop_following_rules_if` / `ignore_next_action_error` 已退役（见上节「已退役键」），
  不再有任何停止 / 忽略语义

### 状态映射表

规则条件里的 `state` 是语义化状态，与 qB 官方状态语义一致（qB 5.4.0 口径）：

| 状态             | 覆盖的 qB state                                                                                            | 说明                             |
|------------------|------------------------------------------------------------------------------------------------------------|----------------------------------|
| `is_checking`    | checkingDL, checkingUP, checkingResumeData                                                                 | 正在校验                         |
| `is_downloading` | downloading, forcedDL, metaDL, forcedMetaDL, checkingDL, queuedDL, stalledDL, stoppedDL, pausedDL（旧版键） | 下载中（含已停止 / 排队 / 校验） |
| `is_complete`    | uploading, stalledUP, stoppedUP, pausedUP（旧版键）, forcedUP, queuedUP, checkingUP                         | 已完成下载                       |
| `is_uploading`   | uploading, forcedUP, stalledUP, queuedUP, checkingUP                                                       | 上传做种中                       |
| `is_errored`     | missingFiles, error                                                                                        | 出错                             |
| `is_stopped`     | stoppedDL, stoppedUP, pausedDL（旧版键）, pausedUP（旧版键）                                                | 已停止                           |

`is_complete&is_uploading` 即"正在做种中"（含 queuedUP/checkingUP）。
注意 `pausedDL` / `pausedUP` 是旧版键：qB 5.0 起已改名为 `stoppedDL` / `stoppedUP`（Web API v2.11.0），qB 5.4.0 WebUI 的状态映射只认 `stoppedDL`（Stopped，已停止）与 `stoppedUP`（Completed，已完成）；本项目对两套键均兼容识别，规则条件对旧版键同样命中。
`is_downloading` 含 stoppedDL 等已停止的下载状态；条件不支持 `!` 取反，需排除已停止的下载时用 `is_stopped` 另行判断。

### `checking` 动作说明

- `basic_check` 决定如何从同组「已完成」的成员中确定**参考种子**：
  - `filelist`：分组已保证文件列表与大小一致，候选直接作为参考（最宽松）
  - `piecehashes`：额外对比双方每个数据块的 hash 列表完全相同（不读取实际文件）；直接转种有效，重新制作且块大小不同的种子无效（较严格）
  - `custom`：运行外部程序判定（参数 `<候选hash> <保存路径>`，返回码 0 即视为参考，需配 `custom_basic_check_program_path`）
    - 单次执行最长等待默认 600s（10 分钟），可用 `custom_basic_check_timeout` 调整（时间串写法，如 `600S` / `10M`，必须为正）；超时会把程序强制结束，该候选视为非参考（记 WARNING），超时保险丝不可关闭
    - ❗**容器部署不可用**：该程序不在镜像里，`FileNotFoundError` 等执行失败按 WARNING 记日志后每个候选都判为「非参考」（超时同此处理；其它异常记 ERROR）。容器内请改用 `filelist` / `piecehashes`（同组文件一致性由分组保证，与能否读到磁盘无关）
  - 此外，历史上全量校验通过的种子会记入内存参考集，同样可作参考（程序重启后重新积累）
- 确定参考后按段执行（`with_reference` / `without_reference` 两段均可独立 `enabled: false` 关闭）：
  - **有参考种子**：`full-checking` 为 qB 自带全量哈希校验 __<font color="green">安全</font>__；`skip-checking` 跳检 __<font color="orange">风险相对可控</font>__
  - **无参考种子**：`full-checking` __<font color="green">安全</font>__；`skip-checking` 为⚠️ __<font color="red">高风险</font>__（仅做基础文件存在与大小对比、不做哈希校验直接开始，文件内容错误会上传垃圾数据，被大部分 PT 站点严令禁止）

**配置组合风险对照表**

| 参考种子              | 模式            | 风险等级                                     | 说明                                                                                |
|-----------------------|-----------------|----------------------------------------------|-------------------------------------------------------------------------------------|
| 有(with_reference)    | `full-checking` | __<font color="green">安全</font>__          | qB 全量哈希校验，且同组已有完整种子佐证数据                                          |
| 有(with_reference)    | `skip-checking` | __<font color="orange">风险相对可控</font>__ | 文件内容有同组完整种子参照，跳过哈希但数据相对可信                                   |
| 无(without_reference) | `full-checking` | __<font color="green">安全</font>__          | qB 全量哈希校验，本身不依赖参考种子                                                  |
| 无(without_reference) | `skip-checking` | __<font color="red">高风险</font>__          | 仅文件存在与大小对比、无任何哈希校验，内容错误即上传垃圾数据，被大部分 PT 站点严令禁止 |

> 「有参考」是否可靠取决于 `basic_check` 的严格度：`piecehashes`（块 hash 列表完全相同）严于 `filelist`（仅文件列表与大小一致）。判定越严格，「有参考 + skip-checking」的 <font color="orange">风险相对可控</font> 才越站得住脚；不确定时优先用 `full-checking`。

- **skip-checking 的机制与代价**：通过「导出种子 → **删除种子** → 重新导入时跳过哈希校验」实现，它可**保留**标签、分类、上传 / 下载限速、保存路径，但**丢失**下载量、上传量、做种时长、上传比率等**本地统计数据**（删除种子会清空 qB 本地统计，属固有代价），请务必谨慎使用。
  - 注意: 跳检在**删除种子之前**就会把 .torrent 备份到数据目录 `skip-check-backup/`（崩溃安全：删除是第一个不可逆步骤）；重加成功后备份自动清理，只有在重加失败或跳检途中程序崩溃时才会留下备份文件（连同 state 里的元数据），此时请自行手动恢复。
- 校验通过后的种子可成为同组其他种子的**参考种子**，让后续辅种走上面「有参考种子」的路径。
- **跳检打标与参考排除**（`skip_checking_tag`，默认 `zSkipChecked`）：跳检成功后自动给该种子打上标签，标记它**未经哈希校验**；此后查找参考种子时，凡带此标签的种子一律排除（即使它在内存参考集中）。这样可避免「未验证」的种子被当作可信参考、经辅种参考链把潜在的数据错误扩散到整组。标签名是全局配置 `config.skip_checking_tag`，对所有 checking 动作统一生效，不可按规则覆盖。
  - ⚠️ **修改标签名的风险**：标签打在种子上持久保存，而参考排除只认**当前配置**的标签名。更改全局标签名后：
    - 此前按旧标签打标的种子将**不再被排除**出参考种子——「未验证」的旧跳检种子会重新成为可信参考，数据错误可能经参考链扩散到整组；
    - 旧标签**不会自动移除**，仍残留在种子上；若日后改回旧名，这些种子又会重新被排除。
  - 建议：确需更换标签名时，先在 qB 中手动替换所有种子上的旧标签，再修改配置；并保持标签名长期稳定，避免频繁变更。

#### `checking` 安全保障

为防止误传垃圾数据被站点处罚，checking 动作在真正执行前会按顺序经过多道闸门，任一不满足即跳过或等待（均无副作用）：

**① 状态与分组门槛**

- 仅处理「暂停中且未完成」的种子；已完成或下载 / 做种中的种子直接跳过，避免已完成种子被反复校验
- 组内有种子正在下载 → 整组视为未完成，**不进行任何校验**（包括跳检）

**② 组内校验协同**

- 组内其它成员正在全量校验 → **让位等待**（组内共享同一份文件，并行校验只是重复读盘），待其完成后重走决策链；等待上限 2 小时，防止异常卡死
- 组内其它成员当日校验失败、且文件大小与本种子一致（即同一份物理数据）→ 校验结果必然相同，**直接跳过**（失败推断）

**③ 执行前文件复查**

- 分段确定后、真正校验前，再次确认文件全部存在且大小一致（分组虽已保证，仍强制复查一遍），不通过则跳过

**④ 跳检专属红线**（仅 skip-checking）

- **部分下载的种子禁止跳检**：下载到一半的种子，文件尺寸已被 qB 预分配为完整尺寸，尺寸检查发现不了尚未下载的部分，跳检会把空数据当作有效数据上传垃圾；**只有从未下载过（全新辅种、数据完整）的种子才能跳检**，部分下载请改用全量校验
- **同日去重**：同一种子当日最多跳检一次（跳检必然清空本地统计，重复跳检只有损失没有收益）

**⑤ 全量校验失败冷却**

- 校验失败冷却窗口（`recheck_fail_cooldown`，缺省 `1H`，不可关闭）：全量校验判定失败（校验已生效但未完成，或进度回落）后，该种子在窗口内不再重复校验——数据不随重试改变，窗口内重试只浪费 I/O；窗口从失败时刻起算，过期自动恢复重试，校验通过立即解除。窗口值按各 checking 动作分别配置（时间串写法，如 `30M` / `1H`，必须为正）
- 同一种子当日连续校验失败 3 次后不再重试（防止损坏文件触发反复校验死循环），次日自动重置；冷却窗口在前、不消耗该次数，窗口过期后的重试失败仍计入
