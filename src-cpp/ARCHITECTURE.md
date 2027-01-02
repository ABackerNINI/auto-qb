# auto-qb C++ 后端架构（module-design D2–D3 推荐方案）

> 状态：D2–D3 设计结论，进入 `skeleton` 前的实施基准。  
> 依据：`memory-bank/reports/26-12-24-0909-report-cpp-core-rewrite-module-design.html`（D2–D3 设计报告）、`memory-bank/reports/26-12-24-0749-report-cpp-core-rewrite-module-design.html`（D1 诊断与参照设计）、`memory-bank/plans/26-12-24-0523-plan-cpp-core-rewrite.html`（Q17 硬门与外部契约）。  
> 适用范围：`src-cpp/` 的模块边界、依赖方向、接口契约、状态所有权、与 Python 版外部契约的兼容口径及禁止照抄项。实施步骤、提交拆分、排期不在本文范围。

## 1. 一句话与总原则

C++ 后端采用**领域所有权 + 显式窄端口 + 静态组合根**：每个领域模块独占自己的状态与判断秘密，构造时只接收它真正需要的端口；跨模块只通过类型化端口/阶段事件协作，不共享可变上下文袋；`app` 是唯一知道具体实现与装配顺序的地方，内核只做时间、顺序、生命周期与失败上抛。

必须继承且不得改语义的不变量：

1. 单进程、单写线程：所有可变领域状态只在主事件循环线程读写；HTTP 工作线程只做编解码与命令投递，读取不可变快照；qB IO / 文件 IO 线程池只执行阻塞工作并把完成结果投回事件循环。
2. 2 秒主 tick、command / sync / task / micro 四条时间线及 `rid` 增量同步语义；相位顺序：`FullRound -> Transitions -> EventsRemoved -> NewTorrentsObserved -> EventsAdded -> TorrentAdded(逐种子) -> RemovedScan -> Post`（非刷新阶段：`QueueRebuilt`、`RuntimeRebuilt`）。阶段顺序与同阶段回调顺序即行为契约。
3. 订阅者/hook 异常**不逐订阅者隔离**：异常中断当前阶段剩余回调并原样上抛，主循环捕获记录并跳过本轮剩余收尾，下一轮恢复；不得私自改为「记错继续」。
4. 配置 fail-fast：`config_runtime` 一次性完成全量校验并聚合报错；配置非法不启动、不热提交。
5. 热重载：每次无条件广播 `apply_config(old, new)`，模块按自己认领段整段相等短路；未认领且发生变化的段 WARN 并触发一次运行时全量重建兜底。
6. 幂等、保守默认、`dry_run` 零写零落盘、状态持久化周期 ≥ 30 秒且优雅退出立即落盘；qB 写操作全部经 `write_actions` 单一收口。
7. 外部契约兼容：`config.yml`、`state.json`（schema5 分片/manifest）、`auto-qb-data` 目录布局、HTTP API（96 路由 + SSE + 静态前端）、CLI、qB WebUI API 调用语义与返回形状保持与 Python 版一致；前端静态资源零改动。

非目标：不改配置 schema 字段语义；不重写前端；不改变业务算法；不引入运行时插件/动态注册系统；不在本阶段把 Python 实现逐文件翻译过来。

## 2. 模块清单（模块边界 = 秘密边界）

`contracts` 与 `platform` 是支撑层；`runtime` 及以下前 8 个是服务/适配器模块；其余为领域模块；`app` 是组合根可执行目标。模块名是 C++ 目标/逻辑边界，不是 Python 文件名。

| 模块 | 职责一句话 | 对外隐藏的秘密 | 依赖（只列模块名） | 认领配置段（消费者） | 自有状态 / 数据 |
|---|---|---|---|---|---|
| `contracts` | 阶段事件、端口、快照、命令回执、配置视图的单一类型定义 | 跨模块数据形状、失败语义、顺序约束 | 无（仅标准库） | — | 无 |
| `platform` | 事件循环/IO 线程池、时钟、文件系统、HTTP 客户端/服务端、YAML/JSON 编解码、日志、进程锁、系统通知与托盘适配 | OS/库细节、资源生命周期、编码细节；HTTP 客户端按线程局部、按 base_url 分桶复用 keep-alive 连接 | `contracts` | `logging` | 进程级句柄/缓存；线程局部 HTTP 客户端缓存 |
| `runtime` | 主循环、四条时间线触发、生命周期启停、命令投递与主循环异常兜底 | 节拍、等待超时、启动/停止顺序、失败处理 | `contracts`、`platform` | `main_tick`、`sync_interval`、`max_tasks_per_tick`、`state_save_interval`、`qbittorrent` | 运行态时钟/停止标志 |
| `config_runtime` | YAML 解析、全量聚合校验、不可变 `ConfigSnapshot`、段变化判定、热重载广播与未认领兜底 | schema、派生视图、错误聚合、段认领表 | `contracts`、`platform` | 全部段的认领注册表（本身不消费业务段） | 当前 `ConfigSnapshot`、段认领注册表 |
| `state_ledger` | `state.json` schema5 分片/清单/迁移/原子写/脏跟踪/周期落盘；登记类型化状态切片 | 落盘格式、分片归属、原子替换、迁移、未知键保留 | `contracts`、`platform` | — | `state.json` 及 `.d/` 分片、`manifest.json` |
| `task_scheduler` | 周期任务队列：到期最小堆、每 tick 预算、interval/重试退避重入队；让位（defer gate）回调签名就位但未接线 | 调度算法、任务重入队与断点；在途集合/队列代次暂未实现 | `contracts`、`platform` | — | 任务堆 |
| `qb_client` | qB WebUI 协议适配：登录、版本缓存、`sync/maindata`、`files`/`trackers` 读、写请求编码、批量与重试/超时 | 线上协议、认证/session、版本兼容、批量边界、读缓存失效 | `contracts`、`platform` | — | 会话/版本缓存、按 hash 惰性读缓存 |
| `write_actions` | qB 写操作唯一收口：`dry_run` 门、速率限制、批量、写后 `torrent_store` 一致性、删除锚点扩展、回执 | 逻辑写语义、期望效果、策略组合、失败分类 | `contracts`、`qb_client`；端口：`TorrentMutations`、`RelocateDeleteGuard`、`WritePolicy` | — | 在途写/期望账（仅主循环线程） |
| `torrent_store` | 种子权威只读模型：sync 合并、`rid`、索引、字段基线/增量、不可变快照、写后期望应用 | 快照结构、索引、合并与差分、快照发布 | `contracts`、`platform` | — | 内存种子快照/索引；`field_snapshots` 切片 |
| `sync_pipeline` | 一次刷新轮：rid 同步 -> 校验/fs 自检 -> 固定顺序类型化阶段；抑制窗与重放请求 | 刷新阶段顺序、何时算一轮、抑制协议 | `contracts`、`qb_client`、`torrent_store`、`task_scheduler` | — | 轮内中间数据、抑制位（请求位 + live 位） |
| `tracker` | tracker 配置匹配、新增/全量轮重匹配、`tracker_conf` 注解、每 tracker 限速 | 域名匹配规则、告警/限速策略 | `contracts`；端口 `WriteActionsPort` | `trackers` | tracker 运行态缓存（不落盘） |
| `maintenance` | 标签/分类/集数标签/维护任务与 `auto_categories` 清理 | 标签规则、维护节奏、集数标签判定 | `contracts`；端口 `WriteActionsPort` | `delete_tags`、`delete_tags_if_has_no_torrents`、`add_episode_tags`、`maintenance_tag_mode`、`remove_similar_tags`、`hr` | `auto_categories` 切片 |
| `ops` | 危险操作独立层：recheck、跳检相位机、filelist 校验、保护策略与冷却；微步线认领者 | 高危动作门禁、提交点检查、冷却/去重策略 | `contracts`；端口 `WriteActionsPort` | `skip_checking_tag` | `skip_check_day`、`skip_check_backup`、`recheck_fails`、`recheck_cooldowns` 切片 |
| `grouping` | 辅种分组、缺文件扫描、下载冲突闸门、组空解散与过渡态容忍计数 | 分组键、归组/裂组规则、缺文件与冲突判定 | `contracts`；端口 `WriteActionsPort`、`MaintenancePort` | `grouping` | `transitional_missing_skips` 切片、轮内扫描去重集合 |
| `rules` | 规则引擎：事件分派、触发/条件/动作、去重冷却、执行历史、L2/全量重建；interval 规则任务经 `task_scheduler` 队列在任务线按预算驱动 | 规则语义、动作装配、执行历史/冷却、interval 任务调度 | `contracts`、`task_scheduler`；端口：`OpsPort`、`MaintenancePort`、`GroupingPort`、`RelocatePort`、`TransferPort`、`WriteActionsPort` 等 | `rules_config`、`interval` | `exec_history`、`rule_traces`、`reannounce_ts` 切片；interval 任务队列（内存） |
| `hr` | HR 在线核实子系统：站点适配、bencode/解析、波次队列、状态/报告 | 站点协议差异、波次状态机、限速与线程生命周期 | `contracts`、`platform` | `hr_check`、`trackers`（HR 派生部分） | HR 自有存储/运行态（兼容现有数据目录） |
| `relocate` | 整组迁移：别名单元、只读预检、作业账本、相位机执行与 mover/anchor 语义 | 路径/别名几何、作业状态机、删除锚点扩展 | `contracts`、`platform`、`hr`（bencode 编解码, fastresume 改写）；端口 `WriteActionsPort`、`GroupingPort` | `relocate` | `relocate` 作业账本切片、迁移日志/状态 |
| `traffic_monitor` | 流量传感器与历史：v4 `.dat` 块采样、序列/聚合、来源快照所有者 | 采样格式、块基线/回合、来源/周期/历史视图 | `contracts`、`platform` | `traffic_source`、`qb_traffic` | 流量快照（source/periods/history）；`qb-traffic-v4/` 数据文件 |
| `speed_policy` | 全局限速曲线策略：由曲线与流量快照计算限速并经 `write_actions` 写 qB | 曲线分档/最严规则、手动保护、节流 | `contracts`；`TrafficSnapshotPort`、`WriteActionsPort` | `global_speed_limit_curve`、`traffic_source` | `speed_limit_curve` 切片；快照 `limit` 段经端口发布 |
| `fuse` | 已完成种子下载保险丝状态机（armed/triggered/released）与标签 | 熔断阈值、确认拍数、放行语义、自愈 | `contracts`；`WriteActionsPort` | `download_fuse` | `download_fuse` 切片 |
| `transfer` | 种子转移编排：导出 -> 字段映射 -> 目标添加 -> 验证 -> 删源；下载器适配器 | 适配器协议差异、状态门与失败分类、不删数据的底线 | `contracts`、`platform`；`WriteActionsPort` | `transfer` 相关段（按 schema 登记） | 转移运行态/回执 |
| `tvshows` | TV 剧纯解析：名称侧季/集/区间/合包/日期 EpisodeKey 与标题清洗键归一 + 文件清单兜底 `parse_files`/`refine_with_files`、全量 NFKC 归一；剧-季-集分桶与行组装落在 app 读模型投影层 | 解析正则、标题清洗、键归一噪声去除与文件清单季/集提取；纯函数无运行态端口、不落盘 | `contracts` | — | 内部只读 LRU 缓存（容量 4096，不落盘） |
| `webui` | HTTP 适配与表现：96 路由、SSE、静态前端托管、命令入队/回执/真值、视图投影、搜索索引 | HTTP/JSON/SSE 契约、视图形状、搜索字段与脏标记、命令真值 | `contracts`；各领域只读/命令端口 | `web` | 命令队列/真值/视图版本/搜索索引（运行态） |
| `notify` | 通知通道与配置：系统通知挂载/热重载、托盘会话开关 | OS 通知方式、文案/通道细节 | `contracts`、`platform` | `notify` | 通知通道句柄 |
| `app`（组合根，可执行） | CLI/信号/锁/托盘入口；创建所有对象、按唯一装配表接线、启动与停止 | 具体实现与装配顺序；唯一允许依赖全部模块的目标 | 所有模块 | 无（汇总 config owner 注册） | 进程生命周期 |

模块边界约束：领域模块之间**不得互相 include**；领域模块只能 include `contracts`（及必要的 `platform` 对接口的适配头）。`platform`、`contracts` 不得 include 任何领域模块或 `app`。只有 `app` 包含全部具体实现头。依赖方向由 CMake 目标与头文件包含检查（CI）双重保证。

## 3. 推荐方案结构

### 3.1 改前（Python，@ ea170b53 摘要）

```
QbManager（内核 + 组合根 + 主循环 + 业务残留）
 ├─ AppContext（13 个可变 Optional 字段：服务 + 8 个兄弟模块句柄）
 ├─ EventBus（字符串相位 -> handler 列表；payload 裸 dict）
 ├─ ModuleHost（getattr 探测 loop hooks；模块名单）
 └─ 14 个模块（部分模块直接持整个 QbManager；模块互 import 4 组未守卫）
        └─ 经 ctx.* / getattr(ctx, "...", None) 运行时取依赖
状态：StateService 单一可变 dict，键语义散落使用方
```

### 3.2 改后（推荐方案 A）

```
app（唯一静态组合根：CLI、锁、托盘、装配表、端口接线）
 ├─ runtime（主循环/时间线/生命周期/命令投递）── platform ── contracts
 ├─ config_runtime（快照/校验/段归属/热重载广播）
 ├─ state_ledger（state.json 分片/迁移/原子写；登记领域切片）
 ├─ task_scheduler（任务队列）
 ├─ qb_client（qB 线协议/缓存/批量）── platform
 ├─ write_actions（唯一 qB 写收口；经端口更新 store / 查询 relocate 锚点）
 ├─ torrent_store（同步快照/索引/差分/不可变视图）
 ├─ sync_pipeline（同步轮 + 固定顺序类型化阶段板 + 抑制窗）
 └─ 领域模块（只依赖 contracts 端口，彼此不 include）:
      tracker | maintenance | ops | grouping | rules | hr | relocate |
      traffic_monitor | speed_policy | fuse | transfer | tvshows | webui | notify
```

典型请求路径：

- 一次 tick：`runtime` 定时触发 -> `sync_pipeline.run_round()` -> `qb_client` 拉 `sync/maindata` -> `torrent_store.apply_sync` -> 校验/自检 -> 按序发阶段：`FullRound -> Transitions -> EventsRemoved -> NewTorrentsObserved(tracker 注解) -> EventsAdded(rules) -> TorrentAdded(逐 hash：maintenance/tracker/rules/grouping) -> RemovedScan(grouping/maintenance) -> Post(grouping/fuse)` -> `Synced` 由 `webui` 自己判断搜索脏标记 -> 任务线 `task_scheduler.run_due()` -> `webui` 等 `LoopTailParticipant` 收尾 -> `state_ledger.maybe_flush()`。
- 一次 HTTP 删除命令：HTTP 线程解码/鉴权 -> 命令投递到 `runtime` 命令线 -> `webui` 命令处理调用 `write_actions.delete(hashes, delete_files)` -> `write_actions` 检查 `dry_run`/限流、经 `RelocateDeleteGuard` 扩展 mover 锚点、调用 `qb_client` 写 qB、成功后经 `TorrentMutations` 更新 `torrent_store` 快照期望 -> 返回类型化回执 -> HTTP 线程编码响应。

## 4. 接口与契约

### 4.1 阶段事件（替代字符串 EventBus + 裸 dict）

`contracts/pipeline.h` 定义强类型值对象与固定阶段集合，`sync_pipeline` 持有唯一阶段顺序与阶段板；调用方与模块都不能自造阶段字符串。

```cpp
struct FullRound { bool dry_run; };
struct Transitions { bool dry_run; };
struct EventsRemoved { RemovedBatch batch; bool dry_run; };
struct NewTorrentsObserved { std::span<const TorrentId> added; bool dry_run; };
struct EventsAdded { AddedBatch batch; bool dry_run; };
struct TorrentAdded { TorrentId id; bool dry_run; };
struct RemovedScan { std::span<const TorrentId> hashes; bool dry_run; };
struct Post { bool dry_run; };
// 非刷新阶段：QueueRebuilt / RuntimeRebuilt / Synced
```

- 订阅：模块在构造或装配时向 `StageBoard` 注册 `void(const Stage&)` 回调；注册顺序 = 装配表顺序；同阶段严格按该顺序同步调用。
- 不变式：阶段顺序唯一写在 `sync_pipeline` 的阶段表；改顺序 = 行为变更，必须同步黄金夹具与测试；`EventsRemoved`/`EventsAdded` 是抑制窗仅有的两个受控阶段（请求位与 live 旗标分离；`take_suppression()` 在读走请求位前，失败轮不消费、抑制跨失败轮存活）。
- 错误模式：回调抛异常/返回错误不再调用同阶段剩余回调，原样上抛 `runtime` 主循环兜底；不做逐回调隔离。
- `Synced` 阶段由 `torrent_store` 同步完成/字段差分产生，`webui` 订阅后自行对照它拥有的搜索触发字段决定是否置脏；内核/`sync_pipeline` 不再知道搜索字段。
- 新增阶段必须在 `contracts` 定义类型并在阶段表登记，未提供/未消费由编译期和 CI 检查暴露。

### 4.2 生命周期与配置接口

- 生命周期由 `app` 的静态装配表交给 `runtime`：构造顺序为依赖偏序，启动按表正序、停止逆序；`start`/`stop` 必须幂等，`stop` 先叫停后 join。
- `Configurable::apply_config(const ConfigSnapshot& old, const ConfigSnapshot& next) -> ApplyOutcome`：每次热重载无条件调用；模块只比较自己认领段（值相等即短路返回 `none`）；返回 `{module, action, detail}` 供汇总。禁止重建中央 L0/L1/L2 分派表。
- `config_runtime` 维护段认领注册表（模块名 -> 段集合），启动/CI 校验「配置 schema 全部顶层段至少有一个认领者，且不出现幽灵段」；变更段无人认领 -> WARN + 触发 `RuntimeRebuilt` 一次。
- 模块以 `contracts/config_claims.hpp` 的 `ConfigClaim`（静态 `config_claim()`，只读）声明模块名与认领段；`app` 的 `production_claimed_config_sections()` 按装配序聚合为 section -> [模块名] 数组，供 `/api/config/schema` 的 `levels.claimed_sections` 排障对照（认领名用 C++ 模块名：`platform` / `speed_policy` / `traffic_monitor`）。
- 配置对象为不可变 `std::shared_ptr<const ConfigSnapshot>`；模块每轮现读当前快照，不跨轮缓存旧对象；热重载提交只发生在主循环线程。

### 4.3 能力接口（替代 getattr loop hooks）

`contracts/capabilities.h` 定义显式接口，`app` 只把实现了对应接口的模块指针交给 `runtime`，无字符串探测、无 `hasattr/getattr` 等价物：

- `CommandLineParticipant { bool consume_commands(); }`
- `SyncLineParticipant { void after_sync(bool force, bool site_provisional); }`
- `TaskLineParticipant { void after_tasks(bool force); }`
- `MicroLineParticipant { bool has_work() const; TimePoint next_due() const; void step_micro(bool dry_run); }`
- `LoopTailParticipant { void after_loop_iteration(); }`

所有可变状态仍只在主循环线程；接口调用顺序与 Python `ModuleHost` 的登记序一致：`command_line` 不短路（全部参与者都跑），`sync_line` / `task_line` / `micro_line` 按装配表顺序。

### 4.4 端口与写操作契约

端口定义在 `contracts`，实现由 `app` 注入；消费者只依赖自己需要的窄端口，不存在万能 `AppContext`：

| 端口（消费者定义/使用） | 提供方 | 语义要点 |
|---|---|---|
| `TorrentReadModel` | `torrent_store` | 只读查询/不可变快照；按 hash、状态、标签、分类、保存路径、tracker 索引；不暴露可变内部容器 |
| `TorrentMutations` | `torrent_store` | 仅 `sync_pipeline` 的 sync 合并与 `write_actions` 的写后期望账；主循环线程调用 |
| `QbReadPort` | `qb_client` | `sync_maindata`、`files`、`trackers` 等读；返回领域 DTO；缓存失效由写路径/同步路径显式通知 |
| `WriteActionsPort` | `write_actions` | 所有 qB 写意图：标签/分类（含创建/删除标签与分类）、`pause`/`resume`/`start`/`stop`、`delete`、`set_location`、单种与全局限速（`set_upload_limit`/`set_download_limit`/`set_global_speed_limits`）、`add`/`recheck`/`reannounce` 及 qB 关闭等；输入业务值，不含 HTTP/JSON 细节 |
| `RelocateDeleteGuard` | `relocate` | `expand_delete_hashes(requested, delete_files)`：带文件删(delete_files=true)且命中活跃迁移 job 成员时，仅追加在册 mover hash；不带文件删或 mover 不在册则零追加（对齐 `anchor_mover_hashes` / Python `torrents_delete`） |
| `OpsPort` | `ops` | 规则/Web 调用的危险动作入口与检查查询（recheck/跳检/校验失败冷却）；保护策略只在 `ops` 内 |
| `MaintenancePort` | `maintenance` | 标签/分类/集数动作入口，供规则/分组/维护调用 |
| `GroupingPort` | `grouping` | 整组重归组/查询接口；供规则与 relocate 调用 |
| `RelocatePort` | `relocate` | 只读预检（`relocate_precheck`/`relocate_precheck_add`）、能力视图、活动作业/历史查询，以及变更命令：`relocate_execute(confirm)`、`relocate_cancel(job_id, confirm)`、`relocate_clear_history()`、立即收尾确认（`/api/relocate/finalize-now`，经 `write_actions` 下发 `app/shutdown`）；`webui`/`rules` 只经此端口 |
| `HrPort` | `hr` | HR 只读视图/状态/站点条目/历史查询，以及命令 `confirm_empty(site)`（`/api/hr/confirm-empty`，写站点空核实标记）与 `refresh()`（`/api/hr/refresh`，置 force 旗标并唤醒取数线程）；站点文件属 `hr` 自有存储，不经 qB `write_actions`；供 `webui`/`rules` |
| `TrafficSnapshotPort` | `traffic_monitor` | 发布来源快照、`publish_limit` 段级写入、读取不可变快照；`speed_policy` 只写 `limit` 段 |
| `TaskQueuePort` | `task_scheduler` | 对齐缺口：端口尚未接线；规则 interval 任务当前由 `rules` 内部持有队列驱动。按名幂等自注册、在途集合与队列代次查询未实现；不暴露堆内部 |
| `StateSlice<T>` | `state_ledger` | 领域自有状态切片的类型化读写与标脏；不暴露全局 dict |

`write_actions` 契约：

- 输入是领域值（`TorrentId` 集合、标签/分类/路径、布尔/枚举参数），`dry_run` 显式传参；`dry_run=true` 绝不发 qB 写、绝不改 `torrent_store`/state，只返回计划回执。
- 顺序约束：检查策略与 `dry_run` -> 规范化/批量/锚点扩展 -> `qb_client` 写 -> 成功后应用期望到 `torrent_store` -> 返回 `WriteReceipt{status, action, detail}`；写失败不得应用期望效果。多批请求中失败批不应用期望、不落成功回执；已成功批保留其已生效期望，重试按幂等语义续跑。
- 错误模式：断连、连接拒绝、超时、HTTP 非 2xx（含 5xx、429）与 API 业务错误为类型化错误，回执带状态与原因；传输层单次尝试（连接 3 秒 / 读取 10 秒超时，与 Python `REQUESTS_TIMEOUT=(3,10)` 一致），无隐式自动重试；是否重试由上层策略显式决定（规则动作 `on_error=retry` 按 `retries`/`backoff` 入队，relocate 等按自身相位机退避）；不吞错、不伪造成功。
- 所有逻辑写操作都必须经过该模块；领域模块不得直接调用 `qb_client` 的写方法。

### 4.5 读模型与线程发布

- `torrent_store` 在每次同步/写期望后发布不可变只读快照（`std::shared_ptr<const Snapshot>`，原子替换）；HTTP/SSE 线程只读该快照与 `traffic_monitor`/`hr`/`webui` 发布的不可变视图，不触碰可变领域状态。
- 领域模块在事件循环内通过 `TorrentReadModel` 读当前模型，不跨线程读可变对象。
- 线程归属：主循环线程独占所有 `StateSlice`、`task_scheduler`、`torrent_store`、`sync_pipeline`、`webui` 命令队列/真值/搜索索引、`traffic_monitor` 写侧、`hr` 运行态；IO 线程池只做纯阻塞工作（HTTP 调用、文件读写、哈希/扫描）并通过完成回调回投事件循环；不得在 IO 线程修改领域状态。

### 4.6 错误模式总表

| 场景 | 行为 |
|---|---|
| 启动配置非法 | `config_runtime` 聚合全部错误，打印/记录并拒绝启动（与 Python 版逐条一致） |
| 已有实例持锁 | 启动失败并报告锁持有者，行为同现版 |
| 回调/订阅者抛异常 | 中断当前阶段剩余回调并原样上抛，主循环记录「主循环异常」，跳过本轮剩余收尾，下一轮恢复 |
| qB 断连/超时/5xx | 类型化错误返回调用方；模块按各自策略跳过/重试；不缓存过期 client；`online` 仅在版本与读检查成功后可置真 |
| 写操作失败 | 返回失败回执，不改快照期望，不落状态；调用方可见 |
| state.json 缺失/损坏/旧版本 | 沿用现有三态处理（缺失按首启、损坏记告警、按 schema 迁移）并保持未知键不丢 |
| `dry_run` | 全路径零 qB 写、零状态落盘；日志/分支与实际一致 |

## 5. 状态所有权

`state_ledger` 只拥有**持久化机制**：`state.json` schema5 顶层结构、5 个分片（`rules` / `relocate` / `torrents` / `curve` / `misc`）与 `manifest.json` 的布局、分片文件名/版本、加载迁移、原子替换、脏跟踪、周期/退出落盘、未知键保留。业务键的语义与结构由唯一领域所有者拥有：

| 状态键 / 数据 | 唯一所有者 | 访问方式 |
|---|---|---|
| `exec_history`、`rule_traces`、`reannounce_ts` | `rules` | `StateSlice<RuleState>`；其他模块经 rules 端口查询，不直接读键 |
| `skip_check_day`、`skip_check_backup`、`recheck_fails`、`recheck_cooldowns` | `ops` | `StateSlice<OpsState>`；rules/web 经 `OpsPort` |
| `transitional_missing_skips` | `grouping` | `StateSlice<GroupingState>`；缺文件扫描逻辑内聚在 grouping |
| `auto_categories` | `maintenance` | `StateSlice<MaintenanceState>` |
| `download_fuse` | `fuse` | `StateSlice<FuseState>` |
| `relocate`（作业账本） | `relocate` | `StateSlice<RelocateState>` |
| `speed_limit_curve` | `speed_policy` | `StateSlice<SpeedCurveState>` |
| `field_snapshots` | `torrent_store` | `StateSlice<TorrentBaseline>`，由同步/写期望更新 |
| `qb-traffic-v4/` 数据文件、流量快照 | `traffic_monitor` | 自有存储与 `TrafficSnapshotPort` 不可变快照 |
| HR 运行/持久数据 | `hr` | 自有存储，兼容现有 `auto-qb-data` 布局；经 `HrPort` 暴露只读查询及 confirm-empty/refresh 命令 |
| 未登记/未知顶层键 | `state_ledger` 保留（`misc` 分片原样透传） | 不丢弃、不改写、不擅自解释；未来新键由对应模块注册后接管 |

约束：状态写入只发生在主循环线程；跨模块需要另一领域的状态时只能经该领域端口，不再共享可变 dict；`state_ledger` 的序列化输出必须能被 Python 版读回（解析后结构等价，输出顺序稳定，整数/浮点/UTF-8 规则与现版一致）。

## 6. 外部契约兼容矩阵与验证面

| 外部契约 | C++ 必须保持 | 验证面 |
|---|---|---|
| `config.yml` | 全部键/默认值/合并语义、聚合校验错误文案与条目、未认领段兜底；不保留注释（Q5 已放宽） | 配置语料差分（PyYAML 习惯写法 + 现有配置样例）；错误聚合逐条对比 |
| `state.json` + `.d/` | schema5、5 分片文件名/版本、`manifest.json`、迁移、未知键保留、输出稳定 | Python 产生的分片夹具加载/回写 roundtrip；`verify_golden` 同口径状态代次断言 |
| `auto-qb-data/` | 目录/文件布局：日志、`qb-traffic-v4/`、relocate 日志/账本、锁等路径不变 | 真机数据目录对比与启动/恢复路径测试 |
| HTTP API + SSE + 静态前端 | 96 路由请求/响应字段、状态码、命令回执/真值、SSE 帧形状、静态资源字节不变；前端零改动 | 路由级差分测试 + 前端联调；黄金夹具回放 |
| CLI | 子命令、参数、退出码、`--version` 来自 `__version__` 单源 | CLI 回归用例 |
| qB WebUI API | `sync/maindata` + `rid` 增量、`files`/`trackers`、写动作参数（含 `deleteFiles=True`）、批量/限速/版本缓存与写后一致 | `src-cpp/tests/golden/` 33 文件/30 哈希 JSON 夹具；5 写动作有序回执与 `state_01..06` 代次；离线校验器 |
| 行为不变量 | 2s tick、相位顺序、异常不隔离、幂等/保守默认/dry_run、单一写线程、周期落盘 | 阶段板/事件循环单测、黄金回放、5000 种子基线指标（内存/延迟/吞吐）；吞吐口径见 §6.1，专项用例矩阵见 §6.2 |

### 6.1 吞吐验收口径（冻结）

> 2026-12-28 修订：按性能计划 26-12-26-0713 §06 的 D1（吞吐双口径）、D2（参考机）、D22（内存 40% 基线）订正；C1 队列预算与 C2 批量写已落地，包络配置的批量写路径已具备。

| 项 | 冻结口径 |
|---|---|
| 基准环境与配置（D2） | 参考机即采集 Python 基线的那台开发机：4 核 / 8 GB / Win10 22H2 x64 验收机，qBittorrent 与 auto-qb 同机回环，测试 qB v5.2.3；低配 4 GB 整机只作「能跑起来」确认，不做硬指标。默认配置 `main_tick=2S`、`sync_interval=2S`、`state_save_interval=30S`、`max_tasks_per_tick=20`；Python 对比值在同一台机器、同一配置、同一载荷上复跑取得（`BASELINE-5000.md` 的 3.583 tasks/s 仅作历史参考，不作跨机绝对门槛） |
| 固定载荷 | 5000 个 metadata-only 合成种子（单文件 256 KiB、死 tracker、无真实载荷）；单规则 `baseline_all`：条件 `size>=1KiB`，动作 `add_tags: cpp-baseline-rule` |
| 预热与测量窗口 | 先等待首轮 tracker 详情补全完成，再预热到至少 20 个新规则标签并丢弃预热；测量窗口从标签基线起，新增 200 个规则标签或最长 35 秒先到者结束，记录实际新增标签数、墙钟时长与结束标签数 |
| 统计对象（分别报告，不得互替） | ① 规则任务完成速率 = 窗口内 qB 标签差 / 墙钟（主验收口径）；② qB HTTP 请求数与请求/s（区分读/写）；③ 写批次数与批大小（标签写按 200 hash/请求）；④ 标签变化数；日志、代理计数、`exec_history` 仅作辅助核对 |
| 并发与限速条件 | 吞吐窗口内单一主循环写者，无并发 HTTP API 压测（仅窗口前后查询标签数）；`/api/state` p95 另用 30 次串行请求测量；不额外注入限速或人为 sleep；批量写按 200 hash/请求，`app/webapiVersion` 每连接只查一次；`max_tasks_per_tick` 是每 tick 预算而非限速器，测试不得绕过它 |
| 默认配置验收阈值（D1） | 保留 2 秒 tick 与 20/ tick 预算时，标称上限为 10 tasks/s（20/2s）；C++ 通过条件为同机同配置完成速率 ≥ Python 同机实测 3.58 任务/s，且 ≤ 标称上限 10 tasks/s，并记录是否达到上限。历史基线为 126 个新增标签 / 35.167 s = 3.583 tasks/s |
| 包络配置验收阈值（D1） | 包络配置 `main_tick=1S`、`sync_interval=1S`、`max_tasks_per_tick=500`，完成速率 ≥ 200 任务/s。C1 队列预算与 C2 批量写（200 hash/批 `addTags` 批量写 + 版本缓存）已落地；该口径统计规则判定完成速率，不是 qB 写完成速率，且须重跑阶段顺序/黄金夹具/幂等与写批次验证 |
| 内存 40% 基线（D22） | 内存对照以主计划满载基线 108.0 MB × 40% = 43.2 MB 定标（更严）；`src-cpp/BASELINE-5000.md` 同机实测满载 166.5 MiB × 40% = 66.6 MiB 仅作参考、不起约束。两份数字来历不同，不得混用 |
| 终测实测（2026-12-28） | 默认配置 10.23 任务/s（620 标签 / 60.583 s，未跑到 5000 全量、超 10 标称上限）；包络配置 124.52 任务/s（5000 标签 / 40.156 s，未达 200）。完整指标与 PASS/FAIL 见 `src-cpp/ACCEPTANCE.md` §2.2 |

### 6.2 行为与故障专门用例矩阵

以下用例与黄金夹具并存：黄金夹具锁定成功路径与状态代次，本矩阵锁定危险分支、失败分支与生命周期独立性；全部要求断言副作用（qB 请求、快照、状态、回执）而不只比较返回值。

| 领域 | 用例分支 | 必须断言 |
|---|---|---|
| 部分组删除/迁移闸门（`grouping`/`webui`/`write_actions`/`relocate`） | 表驱动覆盖真实组（在册成员 >1）与子集选择：组键未选且未全选；`delete×deleteFiles=true`；`delete×deleteFiles=false`；迁移关时 `location` 无 confirm / `confirm=true`；迁移开时 `relocate_execute` 无 confirm / 显式 confirm；整组选择、组键选择、单成员组、未归组 | 部分组×带文件删除硬拒（错误码 `RC_PARTIAL_GROUP`，文案点名共存成员与缺口，与 Python `_partial_group_reject_msg` 一致，无 confirm 放行）；迁移关 `location` 无 confirm 拒单、`confirm=true` 放行；整组迁移部分组无 confirm 不建作业/不写 qB、确认后建作业。拒绝路径断言零 qB 写请求、`torrent_store` 快照不变、state 不写、无成功回执；放行路径断言 `deleteFiles` 与 `setLocation` 的 hashes/location 参数及回执/truth 与 Python 一致；`deleteFiles=false` 与整组/未归组不误拦 |
| qB 故障注入（`qb_client`/`write_actions`/`rules`/`relocate`） | 可注入 qB 客户端与假时钟：连接拒绝、连接/读取超时（3s/10s）、HTTP 5xx、HTTP 400/403、qB API 业务错误、429 限流、多批请求中后批失败、`app/webapiVersion` 缓存失效（版本变更/认证失效）与刷新 | 任一失败不应用期望到 `torrent_store`、不写 state、不落成功回执；错误分类与 Python 对齐；传输层无隐式循环重试；规则 `on_error=retry` 按 `retries`/`backoff` 重入队并从失败动作续跑，`stop`/`continue` 语义一致，假时钟推进验证退避次数与上限；429/5xx 上抛给上层策略而非吞掉；多批部分失败时仅成功批保留已生效期望、失败批无期望且重试幂等；缓存失效后重查版本再写；`online` 仅在版本与读检查成功后置真 |
| traffic_monitor 独立采样（`traffic_monitor`/`speed_policy`/`runtime`） | `traffic_monitor` 自注册周期任务；`speed_policy` 未启用、已停止、限速曲线缺失/为空、曲线热更新期间 | 采样与历史落盘不依赖 `speed_policy` 启停或曲线配置；`speed_policy` 启动/停止/热重载只影响限速写，不摘除或暂停采样任务；历史查询与 `TrafficSnapshotPort` 快照持续可读；重启恢复后采样任务仍由 `traffic_monitor` 自己注册 |

架构守卫（CI 必须可机械执行）：

1. 头文件/目标包含图检查：领域模块互不包含；`contracts` 不包含实现；只有 `app` 包含全部领域实现。
2. 唯一组合根：模块注册/装配顺序只允许出现在 `app` 的单一装配表；禁止第二份模块名清单。
3. 禁止动态发现：无字符串阶段名分发、无 `getattr`/反射式钩子探测、无运行时 `register` API。
4. 阶段顺序单点：阶段表只在 `sync_pipeline` 一处定义；改序会触发行为测试。
5. 状态键单点：每个持久状态键在 `state_ledger` 注册表中恰好一个所有者；未登记键不得由业务代码直接写入。

## 7. 禁止照抄 Python 项（硬清单）

| Python 现状（出处） | 禁止照抄的理由 | C++ 替代 |
|---|---|---|
| `AppContext` 13 个可变 `Optional` 属性、8 个兄弟模块句柄（`core/module.py:72-90`） | 运行时才知道依赖；缺依赖变静默 `None` | 构造注入窄端口；`contracts` 定义所需端口；编译期缺依赖即失败 |
| `getattr(ctx, "...", None)` 防御式取句柄（全库 74 处） | 把缺失依赖从 fail-fast 变静默降级 | 端口引用必填；测试替身实现同一端口 |
| `WebUIModule(self)` / `HrModule(self)` / `RulesModule(self)` 持整个 `QbManager`（`qbmanager.py:253,258,285`） | 依赖边界退化为整个内核 | 各消费口径的定义狭窄端口（读模型/命令/状态/端口） |
| 字符串相位 `EventBus` + `PhaseEvent(phase: str, payload: dict)`（`core/module.py:229-284`） | 名字/键/形状无单点类型，漏改静默不执行（0750/2147 事故） | 强类型阶段结构与固定阶段表；payload 是具名结构体 |
| `getattr` 探测 loop hooks（`module.py:129-133,392-439`） | 隐式发现，无接口签名约束 | `CommandLineParticipant` 等显式能力接口，装配时接线 |
| `Module` 协议的 `name/sections/start/stop/apply/subscribe` 模板 + 运行时 `register`（`core/module.py:119-175,324-388`） | 协议模板化掩盖边界；动态注册平台被静态 C++ 取代 | 每个角色独立接口/构造函数；`app` 静态装配表 |
| 按 Python 测试/行数切的文件树：`relocate_*.py` 15 文件、`traffic_sample_*.py` 5 文件、`webui/runtime_*.py` / `views_*.py` / `commands_*.py`、`ops_*.py` | 这些是实现与测试拆分，不是模块边界 | 每个领域一个模块目标；内部组件头文件私有，不对外暴露为边界 |
| 内核业务残留：`_SEARCH_TRIGGER_FIELDS` 与搜索脏标记（`qbmanager.py:88,1019-1027`）、tracker 匹配循环（`:1063-1078`）、`host.get("rules")`/`host.get("logging")`（`:571,206`）、`web.flush_truths()`/`resync_elapsed_ms()`（`:682,685,748`） | 内核变成谁都顺手改的热点，违反「只知何时」 | `webui` 自己订阅 `Synced` 判搜索脏并做 truth/搜索收尾；tracker 订阅 `NewTorrentsObserved`/`FullRound`；rules 走生命周期/端口；runtime 不认识任何领域名 |
| `QbApi` 反向 import relocate 活动作业做删除锚点（`core/qbapi.py:36-44`、`anchor_mover_hashes`） | 写门面依赖 relocate 内部登记，形成反向边 | `write_actions` 依赖 `RelocateDeleteGuard` 端口；relocate 实现并注入 |
| `StateService` 单一可变 dict + 裸字符串键（`core/state.py`、`state_store.py:68-72`） | 键语义散落使用方，写入无法按域校验 | `state_ledger` 保留分片兼容 + 每域 `StateSlice<T>` 唯一所有者 |
| 把 `QbManager` 成员/内部列表当模块接口或测试构造面（279 处测试构造） | 让测试面反向绑死内核形状 | 端口接口即测试面；C++ 测试用假端口/假 qB 夹具，不构造万能对象 |
| 通用字符串 `ApplyResult.action`/未受限动态扩展点 | 动作值无枚举约束、无编译期检查 | `ApplyOutcome` 类型化枚举 + 每模块强类型配置视图 |
| 把 JSON 万能 DOM/dict 作为领域内部状态与跨模块 payload | 信息泄漏 + 热路径内存/延迟风险（计划 §05） | 热路径（含 `qb_client` 的 qB 响应解析）用 simdjson on-demand 扫描到领域结构；其余小对象 nlohmann；跨模块只传具名值类型 |

不禁止且必须保留的行为（避免误伤）：相位顺序、订阅者异常不隔离、热重载无条件 apply + 整段短路、未认领兜底、`dry_run`、保守默认、幂等、单一写线程、2s tick 与四条时间线语义、外部文件/接口兼容。

## 8. 模块变更与检查清单

新增/修改模块前按序检查：

1. 该模块独占的秘密是什么？删掉它复杂度会回到谁？（答不出说明边界不成立）
2. 依赖只写进构造函数，类型来自 `contracts`；不得新增 `ctx` 式容器或把具体实现头包含进来。
3. 需要新跨模块能力时，先在 `contracts` 定义最小端口或阶段结构，再让提供方实现；不要调用兄弟模块实现类。
4. 需要新配置段消费时，在 `config_runtime` 注册认领；需要新持久状态键时，在 `state_ledger` 登记唯一所有者并保持旧版兼容读写。
5. 需要新阶段时，在 `contracts` 定义类型并只改 `sync_pipeline` 的阶段表；同步评估失败/抑制语义与黄金夹具。
6. 更新 `app` 唯一装配表；运行架构守卫与分片测试/黄金夹具。

## 9. 仍存疑 / 待验证假设（进入 skeleton 前以夹具验证）

1. 类型化 `StateSlice<T>` 在完全不改变 `state.json` 分片布局与键形状的前提下覆盖全部现有键；实现前需用 Python 生成的 state 夹具做 roundtrip 差分。
2. `webui` 作为单一模块（内部再分 transport/routes/views/commands）能保持 96 路由/SSE/静态前端逐字节兼容；拆分边界留作内部组件，不升为顶层模块。
3. 同一事件循环上同步窄端口调用（规则动作、删除锚点查询、写后期望）不会引入重入问题；若实现中发现回调环，再用显式队列化/延迟命令处理，不改变模块边界。
4. `Synced` 阶段驱动搜索脏标记与 Python 现有「同步后立即置脏」时序等价，需用现有 Web 搜索用例与 SSE 时序测试锁定。
5. `traffic_monitor` 必须保留自注册周期任务：采样/历史初始化不能依赖 `speed_policy` 的启停或曲线配置；§6.2 用「限速策略未启用/停止、曲线缺失/热更新时采样仍落盘且历史可查」锁定，防止 C++ 装配把采样任务挂到限速策略生命周期。
6. `hr` 与 `relocate` 的内部组件（站点适配/波次、路径几何/相位机）继续按各自既有专项诊断结论实现；本文只固定其对外模块边界与端口，不重开内部边界。
7. 批次 3（rule-queue）对齐缺口：`task_scheduler::TaskQueue` 已落地到期最小堆、每 tick 预算（`max_tasks_per_tick`，缺省 20）、interval 重入队、重试退避保留断点、handler 异常视同重入队；interval 规则任务由 `rules` 在任务线（main_tick）泵出。**defer gate（让位）只留回调钩子，规则引擎未接线**（Python 侧用于让位于其他在途检查/任务）。仍未实现：任务在途集合、队列重建代次、`TaskQueuePort` 的按名幂等自注册与代次查询；随后续规则任务化再补。
8. 批次 4（batch-write）：跨种子批量写只在 interval 泵内生效，覆盖 `add_tags`/`remove_tags`/`set_category`（含分类清空）/`pause`/`resume` 五个动作；事件规则与其他调用方仍逐种子直写。批量按「动作 + 标签集 / 目标分类」聚合同批，单批最多 200 个 hash；满 200、触及有待处理批次的种子、切片（泵）结束时冲刷。整批失败时该批每个 hash 按所属规则的 `on_error` 处置：不写 `exec_history`、不套用本地预期状态、trace 记批次失败原因；`dry_run` 不发写请求，trace 形状与非 dry_run 一致。