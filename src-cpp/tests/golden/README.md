# cpp-core 黄金夹具（golden fixtures）

本目录是 C++ core 重写的**静态协议夹具**。它由真实 Python 产品 + 白名单测试 qB
实例录制，但进入版本库后只是 JSON/JSON 分片文件。后续 C++ 单测/回放**只读取这些
文件，不启动 qB、不启动产品、不访问网络、不执行写动作**。

- 录制器：`src-cpp/tools/golden_capture.py`
- qB 实例封装：`src-cpp/tools/qbt_instance.py`、`src-cpp/tools/cpplib/qbctl.py`
- 归一化规则：`src-cpp/tools/cpplib/normalize.py`（版本常量 `NORMALIZATION_VERSION = "2"`，定义在 `src-cpp/tools/golden_capture.py`）
- 两遍比对：`src-cpp/tools/golden_diff.py`
- 机器可读覆盖表：`coverage.json`
- 内容清单/哈希：`manifest.json`（不含 `manifest.json` 自身、本 README，以及产品运行时分片索引 `state/files/state.json.d/manifest.json`）
- 离线单测：`src-cpp/tests/tools/test_cpp_tools.py`（`.venv\Scripts\python.exe -m pytest src-cpp\tests\tools -q -o addopts=`）

## 1. 来源与环境指纹

最后一次规范采集：2026-12-24。

| 项 | 值 |
| --- | --- |
| 仓库 HEAD | `8e6ee8af5c257cc2003ae3a0b77416b8adadf2bb`（develop） |
| 操作系统 | Windows 11，`10.0.26300`（`platform.platform()`） |
| Python | `3.13.18`（仓库 `.venv`） |
| 产品版本 | `0.2.0`（`auto_qb.__version__`） |
| qBittorrent | `v5.2.3`，仅白名单副实例 `127.0.0.1:56590` |
| qB 安装目录 | 已归一化为 `<QB_INSTALL_DIR>`（原值为测试机 `C:\Programs\qBittorrent-testing2`） |
| 种子标签 | `real-fake`（`tests/real/lib/guard.py` 定义的安全标签） |
| 专用分类 | `cpp-golden`；写动作标签 `golden-action` |
| announce | 死端口 `http://127.0.0.1:1/announce`（固定值，不连接真实 tracker） |

`meta.json` 中的 `qb.webapi_version` 为 `null`：qB 5.2.3 下该版本探测请求未返回可解析
结果，录制器按非致命错误记录；qB 主版本 `qb.version` 是权威环境信息。

## 2. 种子集（固定名称/内容/announce/infohash）

三个种子的文件内容由 `golden_capture.py:SEED_SPECS` 与
`cpplib/qbctl.py` 确定性生成，piece 哈希、infohash 与文件大小稳定：

| key | 名称 | 形态/大小 | infohash |
| --- | --- | --- | --- |
| `alpha` | `cpp-golden-alpha.bin` | 单文件 4096 B，salt `cpp-golden-alpha-v1` | `824d4fa372456f7612990ece9a1dd7366eaf6795` |
| `beta` | `cpp-golden-beta/` | 多文件：`readme.txt` 1472 B、`data/payload.bin` 8192 B | `0c2e7949e11b85bcafed1632a3600ceace31dbc3` |
| `gamma` | `cpp-golden-gamma.bin` | 单文件 8192 B，salt `cpp-golden-gamma-v1` | `a39a2e6e637adc2becf1df11249c278736ec2ed8` |

采集开始前会 reset 同一分类和所有 `real-fake` 种子（含 qB 托管数据），并删除本次
qB 下载目录与派生产品 `case/` 目录；因此重复执行不会累积状态。qB 实例本身不被重置，
其全局 `rid` 会单调增长，但每个夹具内部都按数值顺序重新编号（见第 5 节）。

## 3. 写动作顺序与产品命令

产品侧通过真实 HTTP 命令 API 驱动，五个动作的 `receipt.status` 均为 `"ok"`，见
`product/command_receipts.json`。qB 侧实际请求（经录制代理）见
`qB/write_sequence.json`，数组顺序就是执行顺序：

1. `addTags`：`POST /api/v2/torrents/addTags`，`tags=golden-action`（alpha）。
2. `setCategory`：`POST /api/v2/torrents/setCategory`，`category=cpp-golden`（beta）。
3. `pause`：qB 5.2 实际端点是 `POST /api/v2/torrents/stop`（alpha）。
4. `resume`：qB 5.2 实际端点是 `POST /api/v2/torrents/start`（alpha）。
5. `delete`：`POST /api/v2/torrents/delete`，`deleteFiles=True`（gamma）。

产品侧入口是批量命令 `POST /api/torrents/bulk`（`add_tags`、`set_category`）和单种子
路由 `POST /api/torrents/{hash}/pause|resume|delete`；删除请求体为
`{"delete_files": true}`。命令入队返回的 `cmd_id`/`request_id` 属于运行时标识，已从
夹具中移除（见第 5 节），但 `queued`、终态 `status`、`error` 等业务回执保留。

## 4. 夹具目录与覆盖表

最后一次稳定采集共 **33 个文件**：`manifest.json` 统计其中 30 个被哈希的文件；
另 3 个文件按显式豁免不参与哈希，分别是 `manifest.json` 自身、本 README，以及
产品运行时分片索引 `state/files/state.json.d/manifest.json`（随 state 目录收录，
用于标明分片组成，不是请求/响应内容）。`verify_golden.py` 的通过行输出
`files=33 hashed=30 exempt=3`，与本说明口径一致。`coverage.json` 是机器可读覆盖表（18 行）；人工对照如下：

| 验收项 | 夹具文件 | 备注 |
| --- | --- | --- |
| 全量 sync（`sync/maindata`，`rid=0` 请求） | `qB/sync_full.json` | 采集前等待 qB 校验结束，`state/progress/pieces_have` 已稳定 |
| 增量 sync：addTags | `qB/sync_incremental_add_tags.json` | 真实 `torrents` 变更，`selection=action-predicate` |
| 增量 sync：setCategory | `qB/sync_incremental_set_category.json` | 分类字段增量 |
| 增量 sync：pause/stop | `qB/sync_incremental_pause.json` | 暂停态增量 |
| 增量 sync：resume/start | `qB/sync_incremental_resume.json` | 恢复态增量 |
| 增量 sync：delete | `qB/sync_incremental_delete.json` | 含 `torrents_removed`，并带删除后 tracker 映射 |
| `torrents/files` | `qB/files_alpha.json`、`qB/files_beta.json` | 分别覆盖单文件与多文件目录结构 |
| `torrents/trackers` | `qB/trackers_alpha.json`、`qB/trackers_beta.json` | 含死 announce、伪 tracker（DHT/PeX/LSD）结构 |
| `torrents/info` | `qB/torrents_info.json` | qB 全量种子列表的补充快照 |
| 写请求序列 | `qB/write_sequence.json` | 恰好 5 条，含 method/path/query/form；空 qB 200 响应记录为 `response_text:""` |
| 产品命令回执 | `product/command_receipts.json` | 入队参数、`queued`、轮询到的终态 `status/error` |
| 产品状态代次 | `product/state_01_initial.json` … `state_06_deleted.json` | 与 5 个动作一一对应；`state_01` 为稳定后的首次 `/api/state?rid=-1` |
| 只读 API | `product/api_status.json`、`product/api_groups.json`、`product/api_state_default.json` | 含 `/api/status`、`/api/groups`、默认 `/api/state`（不带 `rid=-1`） |
| 持久化状态 | `state/files/state.json.d/manifest.json` 及 `curve/misc/relocate/rules/torrents/*.v2.json`、`state/merged_state.json` | 见第 6 节；分片 `manifest.json` 是产品运行时索引，随目录收录但不参与请求/响应哈希；旧版单体 `state.json` 若存在也会被收录（本次无） |

`coverage.json` 中每个写动作的 `present:true` 由录制器根据实际 qB 路径生成。增量选择
逻辑（`find_incremental`）优先选择匹配动作谓词的变更；若没有谓词命中，则在所有非 full
增量中选择变更集合最大的一条，并写入 `selection:"largest-change-set"` 与 `note`。最终
五份增量均为 `action-predicate`，没有使用空 `rid` ack 冒充业务变更。

## 5. 归一化规则（精确口径）

归一化是**结构等价**处理，不是把所有数字清零。代码事实以
`src-cpp/tools/cpplib/normalize.py` 为准；版本号 `NORMALIZATION_VERSION` 变更时应重新
生成全部夹具并更新本说明。

### 5.1 路径与端口（字符串内替换）

`PathMasker` 对反斜杠/正斜杠两种形式做大小写不敏感替换：

- 本次临时工作根 → `<WORK>`
- qB 下载数据目录 → `<QB_DATA>`（`%WORK%\qb-data`）
- 产品数据目录 → `<DATA_DIR>`（`%WORK%\case\data`）
- 仓库根 → `<REPO>`
- qB 安装目录 → `<QB_INSTALL_DIR>`
- 产品 Web 端口（默认 `39210`）→ `<WEB_PORT>`
- 录制代理端口（默认 `39211`）→ `<QB_PROXY_PORT>`

端口使用数字词边界正则，避免替换其他数字中的子串。qB 白名单端口 `56590` 是固定测试
目标，**不**替换；种子 announce 中的死端口 `1` 也保留（它是固定业务 URL）。

所有字符串值还会做凭据掩码：URL userinfo（`scheme://user:pass@host/...`）替换为
`scheme://<redacted>@host/...`；查询参数 `passkey`、`token`、`secret`、`password`、
`passwd`、`pwd`、`api_key`、`apikey`、`access_token`、`refresh_token`、`auth_key`、
`auth`、`key`（含 URL 编码形式 `passkey%3D...`）的值替换为 `<redacted>`。

### 5.2 `rid` 重编号

每个夹具文件独立处理：

- JSON 整数 `rid` 与表单十进制字符串 `rid`（如 `"1"`）都参与；
- URL query 中的 `?rid=N` 同样处理；
- `rid=0` 保持 `0`，其余按数值升序映射为 `1,2,3,...`；
- 表单字符串的类型保持为字符串。

这样跨 qB 重启/长期运行单调增长的服务端 rid 不会造成 diff，同时保留请求 rid 与响应
rid 的关联。

### 5.3 被删除的纯运行时键

以下键（小写精确匹配）在归一化时**直接删除**，而不是写成 `0`。原因是 qB 增量同步可能
在某一轮省略零值计数器；若写成 `0`，“键存在/缺失”仍会随调度变化。删除后字段出现与否
在重复采集间一致。

时间/活动类：

```text
added_on completion_on last_activity time_active seeding_time eta
timestamp updated_at created_at saved_at saved_at_iso generated_at
server_time now datetime logged_at started_at finished_at expires_at
retry_at next_run_at last_run_at
```

速度、字节、比率与容量类：

```text
upspeed dlspeed upspeed_avg dlspeed_avg speed_down speed_up
download_speed upload_speed downloaded downloaded_session uploaded
uploaded_session downloaded_data uploaded_data downloaded_total
uploaded_total amount_left ratio ratio_limit max_ratio popularity
availability free_space_on_disk free_space disk_free completed
```

连接/计数类：

```text
num_seeds num_leechs num_complete num_incomplete num_peers
num_connections num_pending num_unread num_times_downloaded
```

身份、令牌与内容校验类（避免 PID/token/哈希指纹随运行变化）：

```text
pid process_id cmd_id command_id request_id trace_id correlation_id
session_id sid cookie token authorization
password passwd pwd pass passkey secret client_secret access_token
refresh_token id_token api_key apikey auth_token auth_key set_cookie
credential credentials private_key secret_key
fingerprint checksum sha256 hash_sum content_hash etag
generation sync_id update_id seq_no
t_offset_s last_seen ts date
```

本轮新增的 qB 全局队列/搜索版本/announce 时间/聚合错误位：

```text
average_time_queue reannounce search_rev min_announce next_announce
last_announce has_other_announce_error
```

后缀规则（小写键名以这些后缀结尾）：

```text
_at _ts _time _on _speed _bytes _ms _announce
```

凭据类键名还按后缀匹配并整键删除：

```text
_password _passwd _pwd _secret _token _passkey _api_key _apikey
_access_key _secret_key _private_key _auth_key _credential _credentials
```

注意：`sha256` 只作为**产品 state 内字段**删除；顶层 `manifest.json` 的文件哈希是夹具
完整性元数据，由 `write_manifest` 直接生成，不经过该归一化。

### 5.4 按路径限定的删除/替换

- 产品 `/api/status` 的根级 `traffic` 子树与 `/api/state` 的 `status.traffic`（以及
  任何路径中出现 `traffic` 段的对象）统一按流量计数器处理：`down`、`up`、`download`、
  `upload`、`downloaded`、`uploaded`、`bytes`、`speed`、`down_speed`、`up_speed`、
  `total_down`、`total_up`、`download_rate`、`upload_rate` 等数值键**删除**；值为 `null`
  的计数键（如 `limit.actual.down`、`limit.target.up`，表示当前无生效限速值/测量值）
  同样删除，因此 `limit.actual` 归一化后为 `{}`。`state`、`reasons`、`periods[].label`、
  `periods[].period`、`source` 等枚举/字符串/布尔结构保留。流量模块首帧还可能处于
  半初始化状态；录制器在首个状态快照前轮询直到根级 `traffic` 的归一化结构连续两次
  一致，消除“周期/标签字段缺失”的启动竞争。
- qB `server_state` 与产品 `status.server` 下的**数值叶子**全部删除（布尔开关与字符串
  枚举、路径保留）。这覆盖 `queued_io_jobs`、DHT 节点数、全局速率/容量等可能在增量中
  省略或变化的统计。
- tracker 对象（含 `url` 且含 `tier` 或 `endpoints`）及 `endpoints[]` 列表项中的
  **非空 `msg`** 替换为 `<tracker-message>`：死 tracker 的 Winsock 文案会在“目标积极
  拒绝”和“地址无效”等错误间随系统调用时序变化；空字符串保留，因此“无 tracker 错误”
  与“有错误”的区别仍在。根级 `trackers` 路径下的对象同样适用。
- tracker 端点 `name` 若形如裸 `host:port` 本地套接字（如 `[::1]:53412`、带 zone id
  的链路本地地址 `[fe80::3055:e622:2d9e:6e24%13]:32719`、`127.0.0.1:8080`），替换为
  `<peer-endpoint>`。种子文件名（含下划线/连字符，无端口冒号）不会匹配该套接字正则，
  故 `torrents[].name` 保留。
- 绝对路径由第 5.1 节替换；路径型键（`save_path`、`content_path`、`data_dir`、
  `log_path` 等）即使不在显式集合中，其字符串值也会经过根目录替换。

### 5.5 录制层额外去除的字段

代理的全局递增序号 `seq` 不写入夹具：它取决于两次动作之间有多少次 sync 轮询，不是 qB
协议字段。请求顺序由 JSON 数组顺序表达，qB `rid` 表达协议层关联。代理记录的
`request_body_sha256`、`response_sha256`、`response_length`、`t_offset_s` 同样不写入。
写动作之外，代理在落盘前还会把记录中的凭据字段（如登录表单的 `password`/`passwd`/
`token`/`passkey` 等，含后缀匹配）替换为 `<redacted>`，并对 path/query 字符串做与
5.1 相同的 URL 凭据掩码，避免登录表单明文进入任何中间记录。
早期版本曾导出全量原始交换日志 `qB/qb_exchanges.json`，因其请求数量与调度强相关，已
移除；写操作只保留第 3 节的五个目标请求，轮询响应由全量/增量夹具与 files/trackers
专用夹具覆盖。

### 5.6 明确保留的业务字段

以下内容**不做数值归零或删除**：

- infohash、种子名、多文件相对路径、文件大小、piece 长度/哈希等种子元数据；
- `tags`、`category`、tracker `url`、announce 死端口、`tier`、`state` 枚举与
  `progress`；
- 写请求的方法、路径、query、表单参数（含 `hashes`、`tags`、`category`、
  `deleteFiles`）和产品命令的业务回执；
- 规则/组/迁移等持久化结构的键与非运行时值。

`progress` 按原值保留，不做 0/1 量化。录制前 `wait_qb_settled` 会等待初始校验结束且
`state/progress/pieces_have/priority` 连续稳定；本批已校验种子的完成进度为 `1.0`，
`gamma` 删除后不再出现在后续快照。C++ 解析器仍应容忍 qB 增量省略可选计数字段。

## 6. 持久化 state 的真实形态

产品为 schema 5 的分片状态库，目录为 `state.json.d/`：

```text
state.json.d/manifest.json
state.json.d/curve.v2.json
state.json.d/misc.v2.json
state.json.d/relocate.v2.json
state.json.d/rules.v2.json
state.json.d/torrents.v2.json
```

录制器只复制 `manifest.json` 引用的分片，排除历史 `*.v1.json`、`*.bak`、锁文件等迁移/
易变产物；若未来版本仍生成单体 `state.json`，也会一并复制。`state/merged_state.json`
是用 `tests/real/lib/state.py:read_state` 合并分片得到的逻辑视图。

本批没有配置任何规则，也没有触发需要持久化的组/迁移/重定位/曲线数据，因此：

- `curve`、`rules`、`relocate` 为 `{}`；
- `torrents.field_snapshots` 为 `{}`。

这与产品实现一致：`TorrentsStore.update_field_snapshots()` 只在存在规则监听字段时建立
哈希基线；监听集合为空时会清空 `field_snapshots`，`transitional_missing_skips` 也只在
真实出现“缺文件但有 `.!qB` 孪生文件”的过渡态时写入。qB 仍是种子实时状态的权威来源，
完整 torrent 业务对象在 `product/state_01..06.json` 与 `/api/state` 响应中。因此空的是
**规则驱动的持久化字段基线**，不是“没有落盘”：分片 manifest 与各 schema 5 文件均为
Python 产品真实运行并在优雅停止后留下的文件。

产品通过 sentinel 看门狗在进程内 `raise_signal(SIGTERM)` 触发自身优雅退出；没有使用
`taskkill`/外部强杀。`state_save_interval` 按配置校验下限设为 `30S`（本批运行短于该
间隔，主要落盘发生在初始化与退出流程）；如后续需要验证周期保存，可在采集参数中延长
运行时间或增加专门的保存触发测试。

## 7. 可重复性验证

采集脚本每次默认重置 `real-fake`/`cpp-golden` 分类、qB 下载目录与产品 `case/`，并使用
固定的本地 Web/代理端口（默认 `39210/39211`）。第二次独立运行使用不同的临时 work/out
与端口，以验证路径和端口掩码：

```powershell
# 第一遍：规范目录
.venv\Scripts\python.exe src-cpp\tools\golden_capture.py

# 第二遍：独立临时目录、独立端口
$rep = "$env:TEMP\cpp-golden-repeat5"
$rw  = "$env:TEMP\cpp-golden-repeat-work5"
.venv\Scripts\python.exe src-cpp\tools\golden_capture.py `
  --out $rep --work $rw `
  --web-port 39260 --proxy-port 39261

# 逐字节比较（包含 manifest.json）
.venv\Scripts\python.exe src-cpp\tools\golden_diff.py `
  src-cpp\tests\golden $rep
```

最终结果（日志：`src-cpp/results/golden-run15.log` 与
`src-cpp/results/golden-run-repeat6.log`）：

```text
files A=32 B=32
IDENTICAL: all normalized fixtures and manifests match byte-for-byte
```

`golden_diff.py` 与 `manifest.json` 同口径跳过手写 `README.md`，因此比较文件数为 32
（目录共 33 个文件，含 README；30 个被哈希 + 根 `manifest.json` + 分片 `manifest.json`）。

规范 `manifest.json` 的 SHA-256：

```text
55931a316d84bbc23b3af5408ee2d00c802e348ba0e4b426f8b74b401ae7e6ba
```

（上面的哈希来自 README 生成前；README 被 manifest 明确排除，新增/修改 README 不改变
该哈希。任何夹具内容变化都会改变对应文件哈希与顶层 manifest。）

## 8. 重新生成与 CI 边界

人工重新生成的前置条件：

1. 仅使用白名单 qB 实例 `56589`/`56590`；脚本默认 `56590`，未启动时经既有
   `real.up` 口径拉起。
2. qB 中只允许存在 `real-fake` 测试种子；脚本 reset 只删除该标签种子和专用分类，
   不触碰真实种子、生产 `config.yml`、`auto-qb-data/`。
3. 产品配置由 `tests/real/lib/app.py:write_config` 派生到临时 `case/`，不复制生产配置。
4. 停止产品走 `real.down`/产品自身 SIGTERM 优雅退出；禁止 `taskkill` 或外部强杀。

CI/C++ 测试策略：

- 夹具是静态 JSON；回放测试不得调用 `golden_capture.py`、不得连接真实 qB 或外网。
  C++ 回放可在临时回环端口启动进程内假 qB 服务，仅用于验证客户端协议；采集器只在
  需要更新夹具的人工/维护任务中运行。测试不得写回 `tests/golden/`，运行时状态只写
  系统临时目录或 CMake 构建目录。
- 若 qB 版本、产品 schema 或归一化规则改变，应重新执行两遍采集、更新本 README 与
  `coverage.json`，并在 `golden_capture.py` 提升 `NORMALIZATION_VERSION`。
- 5000 个合成种子的规模/性能基线不放入本目录（避免约 10 MB 级全量载荷）；由
  `src-cpp/tools/baseline_5000.py` 单独采集，报告位于 `src-cpp/results/`。

## 9. C++ 离线契约与字段差分

`test_golden_replay` 中的 `verify_static_golden_contract` 直接读取本目录，不依赖采集器或
真实 qB，覆盖：

- `manifest.json` 的文件数、SHA-256、大小、路径逃逸、重复/多余/缺失文件；
- 所有 `.json` 夹具的语法可解析性；
- `meta.json` 的归一化版本、录制源码 SHA-1、6 个状态文件路径和 3 个种子的键/哈希元数据；
  其中 `git_head` 只校验格式与历史录制上下文，不与当前工作树 HEAD 比较；
- `coverage.json` 的 18 行矩阵及被引用夹具存在；
- `qB/write_sequence.json` 恰好 5 个严格顺序请求、HTTP 方法、端点、删除表单
  `deleteFiles=True`；
- schema 5 状态 manifest、5 个分片文件名、分片 JSON 对象、不安全路径和缺失分片；
- 按 manifest 重建五个分片的键值，并与 `state/merged_state.json` 做递归 JSON 比较；
  顶层 `schema_version` 不参与数据合并比较，因为它是分片清单/状态版本而不是分片业务键。

通用递归比较由 `collect_json_diffs` 实现：对象键顺序不影响结果，数组顺序敏感；整数按整数
比较，浮点使用绝对容差 `1e-9` 与相对容差 `1e-9`；每个差异输出 fixture、JSON Path、
expected/actual 摘要。归一化只能通过 `JsonDiffOptions.normalize_exact_paths` 显式传入
**精确 JSON 路径**集合；不支持通配符、键名后缀或“所有时间字段”的隐式吞错。当前 C++
自测只把合成输入中的 `/ts` 作为显式易变路径，并同时断言真实字段差异、数组乱序不会被
归一化吞掉。Python 采集器的时间戳、端口、凭据、`rid` 等归一化规则仍是黄金文件生成口径，
C++ 测试不会自动重新生成或改写这些文件。

需要区分：manifest 哈希保证入库夹具字节未变，递归比较保证有明确 expected/actual 对的
状态与协议字段一致；但本目录的 qB 响应主要是录制输入，产品 `state_01..06.json` 等是
历史捕获输出。现有 C++ 回放通过进程内假 qB、写序列、状态分片和领域单测覆盖关键行为，
尚不是所有 HTTP 路由都有独立的“当前产品输出 vs 静态期望”字段级 golden pair。新增静态
期望夹具时，应同时更新本 README、`coverage.json` 与 `manifest.json`；禁止测试自动覆盖
黄金文件。
