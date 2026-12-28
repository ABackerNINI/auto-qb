# HANDOFF — cpp-acceptance-perf 批次 2 收口交接

> 交接时间 2026-12-28。分支 `handoff/cpp-acceptance-perf-b2`（基于 develop `73c2765c9`，非 develop 交接分支；本交接随本分支提交入库）。
> 计划：`memory-bank/plans/26-12-26-0713-plan-cpp-acceptance-perf.html`（批次 0 到 7；已回填 R5、R6）。
> 任务档案：`memory-bank/tasks/26-12-26-0713-cpp-acceptance-perf.yaml`（steps: rebaseline done / store done / state-body open / 其余 blocked）。
> 上一版交接（批次 2 开工版）已随 `73c2765c9` 入库，本文取代它。

## 0. 一句话现状 + 第一件事

- 批次 0、1 已在 develop `73c2765c9`（评审闭合）。
- 批次 2（state-body）实现完成并在本分支交付：基建（simdjson 离线快照脚本化 + CMake 接线）+ 正文（B1 写出器、脱敏内联、B2 缓存）+ 用例 + 文档 + 计划 R5/R6 + 坑档/issue 入池。
- 评审 r1（三面 15 条）全部修完；r2 复评：安全 3/3 闭合、正确性 15/15 闭合、测试缺口 13/15 闭合 + 1 新增 = **F16/F17/F18 三条 minor（全为测试加固 + 一个 gzip 注入点）**。B 子智能体已把这三条修复落盘（含用例），但断在验证前（宿主额度耗尽）——**未跑门禁、未收轮**。
- 批次 3 到 7 未开工。
- **第一件事（按顺序）**：
  1. `commands run cpp.verify`（热树约 1 分钟，ctest 41/41；红先复跑一次判抖动，见 §3 抖动条）。冻结夹具目录 `src-cpp/tests/fixtures/` 必须零改动、32 条原样通过。
  2. `commands run review.dispatch` 判去向：若打印最终 `Review:` trailer（复评后收批 / 可自查闭合）-> 收批；若开 r3 复评轮 -> 读 `.review-cache/findings/13b132a730de/control/dispatch.md` 与 `r3/brief-rereview.md`，派 3 个只读评审子智能体（正确性/安全/测试缺口，规则见 §5.5），再 `commands run review.finalize`（**绝不可先单独跑 review.findings.ingest**）。
  3. 收轮后 `commands run kb.step -- cpp-acceptance-perf state-body done --evidence '...'` + `commands run kb.wrap -- --key cpp-acceptance-perf --did '...对照表...'`。
  4. 停点：等用户发「提交」（本分支不是 develop，提交/合并方式听用户）。
  5. 然后批次 3 -> 4 -> 5 -> 6 -> 7（D20 不跳批）。

## 1. 分支、提交与评审台账

- 本分支从 develop `73c2765c9` 拉出，提交全部批次 2 工作树改动 + 本交接。未带 `Review:` trailer（原始 git 提交，用户授权跳过评审闸门）。
- `memory-bank/testing/test-selection-map.json` 是 `test.full` 的派生更新（base_commit、时间戳），随批提交。
- 仓库根有一个 ACL 拒绝访问的 `.pytest_cache/` 目录（删不掉，非本批制造），已写进本地 `.git/info/exclude`（`/.pytest_cache/`），不入库，别删别管。
- `.review-cache/` 已 gitignore，评审台账在本机 `.review-cache/findings/13b132a730de/control/ledger.json`，不随分支走。同机同 clone 续作可直接接 r2/r3；换 clone 则台账缺失，`review.dispatch` 会冷启动重算（锚点仍是最近带 Review trailer 的 `13b132a730de`，等于要重新审一遍大批 diff，先与用户确认）。

## 2. 硬约束（AGENTS.md 摘要，必须遵守）

- 红线文件禁改禁提交：`config.yml`、`auto-qb-data/`。
- 禁止一切 `taskkill`；禁止对其它 clone 做任何写操作；禁读 `.agents/skills/` 下代码（SKILL.md 与规程指示文件除外）。
- 范围守恒：计划外缺陷一行都不改，入池 `memory-bank/issues/`（create-issue skill）。
- 提交/推送只认用户「提交」触发词；正常流程 `commands run ship.commit`（写 `.git/COMMIT_MSG_AI.txt` + trailer 机检）；本分支首笔提交是用户特批的原始 git 提交。
- 不主动提及记忆；凭据不得明文出现在回复/产物里。
- 本会话用户口径（下会话以用户当场指示为准）：主会话只委派/验收，不亲自实施；实施子智能体最多 3 个、跨批次续用同一实例（A 基建 / B webui / C 规则泵），有写冲突的实施者必须串行；只读子智能体可并行。

## 3. 命令速查与避坑（cwd = 仓库根）

```bash
commands run cpp.verify                 # 7 步：doctor/configure/build/ctest(41)/verify_golden/dependency_guard/version_smoke
commands run cpp.test                   # 全量 CTest 带失败详情
commands run test.full -- --no-gate-reuse   # 强制真跑 Python 全量门（见下）
commands run kb.step -- cpp-acceptance-perf <step> open|done|blocked [--evidence '...'|--reason '...']
commands run kb.wrap -- --key cpp-acceptance-perf --did '...'
commands run kb.bump <html> --note '...'   # 计划改版追加 R 行
commands run kb.pit -- check --all
commands run kb.check
commands run review.dispatch [-- --kind rereview]   # 开轮；打印 control/dispatch.md 与 r<N>
commands run review.finalize            # 收轮一条链 post->ingest->counts->trailer；绝不可先单独 ingest
commands run review.findings.counts     # 终态五值
commands run review.findings.disp --set F16=fix ...  # 改处置
commands run review.findings.brief -- --for fix|rereview
```

- **`cpp.build` / `cpp.test` / `cpp.accept` 的 `--` 选项透传坏了**（`unrecognized arguments`，入池 issue `26-12-27-0823-bug-cpp-commands-option-passthrough-broken`）。单跑测试直接调 exe：`src-cpp/build/windows-msvc/tests/test_*.exe`（DLL 已在 exe 旁）；单跑探针 `test_perf_probes.exe --probe <name>`。
- **test.full 指纹面已覆盖全库 `*.py`**（2026-12-28 修 `26-12-27-0823`：`.commands/test/scripts/test_full_reason.py` 的 `CACHE_SURFACE` 在目录面之外加入 `"*.py"`）。此前只改 `src-cpp/` 会吃复用凭据掩盖全库扫描型守卫的假绿已闭环（守阵 `test_cache_surface_covers_repo_wide_py_guards`）；若改动落在非 py 面且可能命中全库扫描守卫，收尾仍可加 `commands run test.full -- --no-gate-reuse` 强制真跑一次（全量约 150-200s）。
- 直接跑 pytest 要 `-p no:cacheprovider --basetemp=$TEMP/<dir>`（仓库根 `.pytest_cache` 问题）；不要用 `commands run test.one`。C++ 单测注意共用固定临时目录的坑（issue `26-12-27-0959`）：同机别并行跑两个 ctest 实例。
- 离线快照脚本：`src-cpp/tools/build/refresh_offline_snapshot.py`（带 `--check` 逐字节复现校验，不带写回）。改 `src-cpp/vendor/vcpkg-offline/` 下任何东西后跑它，再 `commands run cpp.doctor -- --offline`（按归档 hash 重新物化 prebuilt），再 `cpp.verify`。**不要手删** `%LOCALAPPDATA%/auto-qb-cpp/cache/prebuilt`；不要走 vcpkg manifest 解析（离线 registry 是 git-tree 格式走不通）。
- 抖动（坑档 `cpp-verify-ctest-false-red-under-load`）：`cpp.verify` 的 ctest 偶发假红：冷构建首轮或后台负载约 40% 时 `perf_rule_single_task` 超 10ms 预算（实测 9.3-35.5ms）；`invariants` 已在本批加起跑握手修掉。门禁红先复跑一次，连红两次才当真；不要为了过门放宽预算。
- 测试 qB：56589、56590 监听中（`src-cpp/tools/acceptance` 那边有 qbt_instance.py 可查状态）；本会话 Docker 守护进程不可用，Linux 测试面（pytest/e2e/变异）未跑。
- 评审流程教训（同旧版）：`review.dispatch` 开轮 -&gt; 读 `control/dispatch.md` 与 `r<N>/brief-rereview.md` -&gt; 派 3 个只读子智能体（预算 80 steps / 48 tool calls；只写 `r<N>/inbox/findings-<面>.json`，零发现也写 `[]`，先落盘再回报）-&gt; **直接 `review.finalize`** -&gt; 读 PASS/REFUTE/计数 -&gt; 逐条修 -&gt; 再 `review.dispatch` 判去向 -&gt; 记账。

## 4. 已完成：批次 0、1（develop `73c2765c9`）

- 批次 0 rebaseline：7 条仓库内探针（`src-cpp/tests/unit/test_perf_probes.cpp`，仅 Release 注册：`perf_*`）；32 条冻结夹具（`src-cpp/tests/fixtures/webui_snapshots/{empty,mixed}` + `manifest.json`，由 `src-cpp/tools/webui_snapshot_fixtures.py` 生成/比对，`status.version` 归一 `&lt;VERSION&gt;`，ETag 重算）；`src-cpp/ACCEPTANCE.md` §2 基线表；Server-Timing 头（`state_server_timing`）；`src-cpp/tools/acceptance/*` 的 tick_drift + 默认吞吐档 + D1 双阈值。
- 批次 1 store：`Torrent` 49 字段、拷贝构造 private default + `clone()`、`TorrentRef = shared_ptr&lt;const Torrent&gt;`、`Snapshot` 按 id 排序的 `TorrentRef` 数组 + 无条件校验 + `from_sorted`；`torrent_store` 全量 COW（无变化不发布）；`qb_client::parse_torrent` 加 `build_present_fields`；规则引擎 `known_torrents_` 持 `TorrentRef`；`StateSlice::set(const T&amp;)`；对应 COW 不变量、跨线程、编译期签名守卫等用例。探针收紧（snapshot_publish 1.29/5、rule_pump_idle 5.44/50、rule_single_task 1.88/10、record_snapshot_size 11/1136B/16/1360）。评审 r1-r4 闭合（修 19 / 入池 1 / 检 30/30 / 轮 3）。
- 已知入池待裁决（不要动）：F1 `/api/state` tracker 字段 query 串凭据未打码（issue `26-12-27-0305`）；`parse_int64` 丢符号位（记 ACCEPTANCE.md）。

## 5. 已完成：批次 2 state-body（本分支）

### 5.1 基建（子智能体 A）

- 新脚本 `src-cpp/tools/build/refresh_offline_snapshot.py`（约 930 行，`--check` / `--keep-work`）：
  - 读 `vcpkg.json` 取 simdjson 版本 -&gt; 解压 `vendor/vcpkg-offline/downloads/simdjson-simdjson-v5.5.0.tar.gz` -&gt; 用 doctor `env.json` 的 cmake/ninja/MSVC 构建（旧交接 §4 那组选项 + 两个确定性开关：链接器 `/Brepro`；禁 PCH，否则导入库带变动的 PCH 签名符号）-&gt; install 到 staging。
  - portfile 后处理：`include/simdjson.h` 顶部加 `SIMDJSON_USING_WINDOWS_DYNAMIC_LIBRARY` 块；`lib/cmake/simdjson/*` 搬 `share/simdjson/`（`_IMPORT_PREFIX` 链 2 次 PATH）；`lib/pkgconfig/simdjson.pc` prefix 改 `${pcfiledir}/../..`；`share/simdjson/copyright`。
  - 归档确定性重打：444 -&gt; 454 条目（5699863 -&gt; 8400888 字节），mtime 固定 2000-01-01、uid/gid 0；sha256 `b415792f158fdf621fdfdf09c76d0a4e5d7fb208f20ec88ab19640363cde89e7`。`SHA256SUMS` 61 项（`5e2dfe7b...`）。
  - 构建前核验（F1 修复）：`verify_existing_snapshot` 按现有 SHA256SUMS 核验（只豁免许可清单一行）；清单差异闸 `sums_diff_violations` 只允许三类变化：归档行、许可清单行重登记、本端口源码归档最多新增一行；其余点名拒绝，无命令行放行口。
  - 测试：`src-cpp/tests/tools/test_build_pipeline_scripts.py` 新增约 650 行（核验、篡改/缺失/逃逸/非法行/重复/未登记/豁免、--check 0/1 不落盘、重复运行 `_write_if_changed` False、main 退出码、两道闸等）。注意 `test_offline_snapshot_hashes_match_canonical_git_blobs` 拿 `git show HEAD:` blob 比对：提交前必红、提交后转绿。
- CMake：顶层 `find_package(simdjson CONFIG REQUIRED)`；`target_link_libraries(auto_qb_webui PUBLIC simdjson::simdjson)`；`AUTO_QB_RUNTIME_DLL_DIR` 的 glob 自动拷 `simdjson.dll` 到 exe 旁与 `cpp.package`；dependency_guard 只扫 `#include &lt;auto_qb/...&gt;` 无白名单，不需要改。
- 文档：`src-cpp/README.md`、`THIRD-PARTY-NOTICES.md`（6 条 overrides、10 个 overlay-ports、simdjson.dll 行）。
- 验证做过的：隔离缓存离线构建（`AUTO_QB_CPP_CACHE` 指空目录 -&gt; doctor 42s -&gt; configure -&gt; 129 步全量构建 -&gt; ctest 41/41 -&gt; `--version` 通过）。CI 在线路径（ubuntu / windows-2022 在线 vcpkg manifest）只做静态证据，未实跑。
- 用法与坑：`#include "simdjson.h"`（只有合并版单头，`#include "simdjson/..."` 找不到）；`SIMDJSON_USING_WINDOWS_DYNAMIC_LIBRARY=1`、`SIMDJSON_THREADS_ENABLED=1` 由目标传播；头 11 MB 只在写出器 .cpp 里 include；**`sb.append(nlohmann::json 对象)` 能编译但运行即崩（0xC0000409）**；MSVC /W4 下 simdjson 头报 3 条警告（C4100 x2、C4244）已用 pragma 包在写出器编译单元里（批次 6 qb_client 编译单元还会遇到）。

### 5.2 正文（子智能体 B）

- 新文件：`src-cpp/modules/webui/include/auto_qb/webui/state_body.hpp`（`StateBodyParts`、`state_body_direct_shape()`、`write_state_body()`）、`src-cpp/modules/webui/src/state_body_writer.cpp`（唯一含 simdjson 头的编译单元）、`src-cpp/modules/webui/src/state_redaction.hpp`（脱敏规则单点，DOM 与写出器共用）。r2 修复时 `state_body_buffer_hint` 已收回匿名命名空间（不在公开头）。
- 写出器决策（第 0 步差分实验结论）：
  - 结构/字符串/整数/bool 走 simdjson `string_builder`；**double 调 nlohmann 的 `detail::to_chars`**（Grisu2）——simdjson 的 Schubfach 在约 0.04%-0.14% 的值上输出不同（例 0.42626：nlohmann `0.42625999999999997` vs simdjson `0.42626`）；NaN/inf 写 `null`。
  - 合法 UTF-8 时转义两边一致；非法 UTF-8：写出器写完整份 SIMD 校验不合法就返回空 -&gt; 回退旧 DOM 路径（旧路径 dump 抛 nlohmann type_error.316 -&gt; 路由 500，与改前一致）。
  - 形态门槛 `state_body_direct_shape()`：快照没有 singles/shows、groups 与 torrents 是数组、顶层没有 updated/full/delta/removed 同名键，否则走 DOM 路径原位覆盖。
  - **一次请求一份 store 快照**（r1 F4 修复）：`contracts/web_ports.hpp` 新增 `WebStateView{snapshot, rows}` 与 `virtual WebStateView state_view()`（默认 `{state_snapshot(), nullptr}`，合成 read model 路径不变）；`AppWebReadModelDeps` 加 `store_snapshot`；`AppWebReadModel::state_view()` 一次 `store.snapshot()` 派生 DOM 计数/groups/torrents 与 typed 行；`handle_state` 只调一次，跟踪器基线与写出行同源。
  - 键序：未变化 `status,categories,tags,speed,server,totals,rid,state_version,updated,full`；full 按 view 追加 groups/singles/shows/torrents 子集；delta 追加 `delta,removed`。
- B2 缓存：`StateCacheEntry` 存 `shared_ptr&lt;const string&gt; raw` + 可选 gzip + etag + LRU；字节预算 `WebRuntimeOptions::state_cache_byte_budget` 默认 32 MiB（按 capacity() 计、gzip 计入；单条大于预算不缓存）；gzip 懒生成（Accept-Encoding 且 raw 至少 1024，锁外生成；挂载前确认 `cached-&gt;second.raw == raw_body`（F2 修复，r2 加 `gzip_builder` 注入点 + 用例））；304 不带 Content-Encoding（与改前一致）；新增只读访问器 `state_cache_entries()`（module.hpp:214）与 `state_cache_bytes_used()`。
- `state_protocol.cpp/.hpp`：`redact_node` 改用共享规则；新增 `build_state_response`；`StateDeltaTracker::apply` 加 `include_full_arrays` 参数；crc32 表改 `constexpr std::array`（F3，删 init_crc32/crc_initialized）。
- 测试：`test_app_web.cpp` 新增约 780 行（脱敏等价两段：全量 + delta；独立参照 `reference_redact`；`test_state_view_pins_one_store_snapshot`；F14 样本：state 全带 userinfo URL、category 3 个带 URL（保留普通名分组与未分组种子）、seed-06 id 带 URL；F18 三个会计数钩子断言 DOM 钩子 0 次调用）；`test_webui.cpp` 新增约 1250 行（写出器 vs DOM 直接差分、B2 三条用例、F5/F7/F8/F9/F10/F11/F12/F15 用例、F16 operator new 分配观察、F17 gzip_builder 用例 test_webui.cpp:2260、并发首访 barrier 用例）；`test_perf_probes.cpp` 改走写出器，`state_body_serialize` 预算 65 ms，`state_miss_e2e` 模型带 typed 行。
- 夹具工具：`src-cpp/tools/webui_snapshot_fixtures.py` 把私有 `free_port` 换成 `tests/unit/_test_ports.py`（否则 `test_free_port_single_source` 必红；只动端口分配，夹具与比对逻辑没动）；**冻结夹具目录零改动，禁止 `--mode capture` 重录**。
- 文档：`src-cpp/ACCEPTANCE.md` 新增 §2.1 复测一、§2 结论段与 §4 状态更新；计划回填 R5、R6（R6 记对 §04 批次 2 验收字面的偏离：id/hash_v1 七个种子 6 个明文、category 3 个 URL、state 全 URL）。

### 5.3 探针实测（批次 2 后最后一次实测，B 报告 + 主会话复核）

- `state_body_serialize`：16 次 4.6-6.6 ms，中位约 5.8 ms（正文 5,038,821 字节），预算 65 ms
- `state_miss_e2e`：40-53 ms（模型不带 typed 行时 147.6 ms），预算 1500（批次 5 收紧到 300）
- `snapshot_publish` 3.00 ms / 5 ms；`rule_pump_idle` 6.05 / 50；`rule_single_task` 2.95-4.89 / 10；`record_snapshot_size` 11.001 次 / 1136.06 B（预算 16 / 1360）；`full_sync_parse_extract` 275-344 / 1500

### 5.4 复测一（`src-cpp/ACCEPTANCE.md` §2.1）

- 二进制 windows-msvc Release，提交 `73c2765c9` + 批次 2 工作树，测试 qB 56590，5000 合成种子。
- RSS 中位 26.14 MiB（峰值 117.06；30 次轮询后 88.05）PASS；`/api/state` p95 82.14 ms（p50 58.55）PASS；稳态 CPU 0.65% PASS；**吞吐：包络 38.72、默认 38.85 任务/s FAIL**（批次 3/4 才修；默认还超上界 10）；tick 漂移未测到；10 种子档全过（RSS 中位 12.04 MiB、启动 0.530 s、p95 20.6 ms、CPU 0.31%）。
- 轮询后 RSS 88.05 MiB 是稳态中位 3.4 倍，未逐项归因（推断：跟踪器到批次 5 前还持整份行 DOM）。

### 5.5 评审账（本批）

- 锚点 `13b132a730de`（最近一条带 Review trailer 的提交）；评审范围 7596 -&gt; 9194 行（含 `73c2765c9` 的批次 0/1，因该提交无 trailer 被机械并入；那部分此前已闭合）。
- r1（三面）：15 条全过检，全部裁修（B 修 12、A 修 3 + 文档计数）；累计修复 1928 行 -&gt; 复评一轮。
- r2（三面复评）：安全 闭合 3 / 未闭合 0 / 新增 0；正确性 闭合 15 / 未闭合 0 / 新增 0；测试缺口 闭合 13 / 未闭合 2 / 新增 1 -&gt; **F16、F17、F18 三条 minor**（全部过引文校验）：
  - F16 `state_body_writer.cpp:444`：write_state_body 的缓冲预留要由实际分配观察验证（test_webui.cpp:1542 附近 operator new 计数 + largest_allocation；hint 收回匿名命名空间）。已落盘。
  - F17 `module.cpp:2099`：gzip 挂载确认要由注入点用例钉住（`WebRuntimeOptions::gzip_builder` module.hpp:55、module.cpp:2092、test_webui.cpp:2260）。已落盘。
  - F18 `test_app_web.cpp:2757`：F4 用例补 torrent_count/groups/torrents 会计数钩子并断言都为 0（test_app_web.cpp:2760-2779）。已落盘。
  - 另外 app.cpp、module.hpp、state_body.hpp 在 10:44 也有改动（随这三条修复一起；以 git show 本提交查看）。
- `review.finalize` 在 r2 后打印的 trailer（**r2 修复未验证、未收轮，最终以收轮输出为准**）：
  `Review: 代码配置 · 9194 行 · blocker 0 · 修 18 · 入池 0 · 检 18/18 · 基 54df6a3598b8 · 派发 3 · 轮 2 · 复评后修 1928 行 · 落后 不可核实`
- counts 现值：修 18 / 入池 0 / 检 18/18 / 轮 2（若 r3 新增会变）。
- 评审派单落点：`.review-cache/findings/13b132a730de/{control/dispatch.md,control/ledger.json,r1/,r2/}`；r2 未闭合三条全文在 `r2/inbox/findings-测试缺口.json`。

## 6. 关键技术事实速查（批次 2 后）

- 缓存键 `StateCacheKey{view, rid, revision}`；`cached_state_revision_` 变则清空；`invalidate_read_model()` 也 reset tracker 并清缓存。
- 脱敏规则 `state_redaction.hpp`（原 state_protocol.cpp:67-115）：敏感键子串 `password/passwd/passkey/token/secret/cookie/authkey/api_key/authorization`（tolower 后查）命中且非空且不等于 `********` -&gt; `********`；含 `://` 与 `@` 的字符串做 userinfo 掩码（只看第一个 `://`，authority_end 为首个 `/?#` 或串尾，已是 `***` 不变）；非字符串成员递归、数组逐元素递归、字符串数组元素（tags/members）不打码。种子行 49 键无一命中敏感词，13 字符串字段只走 URL 规则。delta 补丁行同样过规则。
- 种子行 49 键见 `app.cpp` 的 `torrent_to_web_json`（约 737-788）与 `state_body_writer.cpp`；测试参照三处（test_webui / test_app_web）；加字段时多处同步（test_webui 差分会红）。
- groups：按 category 分组（空 category 不入组）、std::map 字节序、行键序 `{key,name,category,count,members,torrents}`、members 按 id 升序；真 read model 无 singles/shows（固定 `singles:[]`、`shows:{"list":[],"unrecognized":[]}`）。
- `StateDeltaTracker::apply`（state_protocol.cpp）：reset 条件 `current_revision_==-1 || revision&lt;current`；unchanged 只回 rid/updated/full；full 条件（view 空 / requested_rid&lt;=0 / &gt;revision / timeline 空 / &lt; front）；patch_row 字母序、缺字段 null、`__missing__:true`；removed 形态 `{"torrents|groups|shows|singles":[ids]}`；时间线 300 代。
- `handle_state`（module.cpp，约 1922-2110）：命中路径锁内取 revision -&gt; 304/200；miss -&gt; `state_view()` -&gt; tracker.apply -&gt; `build_state_status` -&gt; 写出器（或 DOM）-&gt; `fnv1a_64_hex` ETag `W/"..."` -&gt; gzip 懒生成 -&gt; 入缓存（LRU + 字节预算）。
- 其它 7 个 `state_snapshot()` 消费路由（批次 5 B4 的改造对象，按符号找，批次 2 后行号有偏移）：/api/status、/api/groups、/api/search、/api/stats、/api/categories、/api/tags、/api/speed/mode。
- `WebReadModelPort`（contracts/web_ports.hpp）：`state_snapshot()` 纯虚、`state_revision()` 默认 0、`state_view()` 默认 `{state_snapshot(), nullptr}`。`AppWebReadModel` 在 app.cpp 匿名 namespace；`AppWebReadModelDeps` app.hpp:54-63 + `store_snapshot`；`create_app_web_read_model` app.hpp:65-75 / app.cpp 约 995-1013；`make_store_deps` app.cpp 约 792-860。
- 测试目标：链 `auto_qb_app` 的 test_fuse / test_transfer / test_app_web / test_assembly / test_cli_smoke（tests/CMakeLists.txt）；test_webui、test_perf_probes 只链 `auto_qb_core`（写出器因此只依赖 contracts + nlohmann）。
- `test_perf_probes.cpp`：kSeeds=5000(:46)、make_seeds(:81-149)、make_state_snapshot(:272-328)、旧镜像 `build_state_body`(:332-346，键序与真实 all 视图不同，不能当字节参照)、probe_state_body_serialize(:477-496 附近，预算 65.0)。

## 7. 批次 3-4 只读预研结论（批次 3 开工直接可用；行号以本分支提交时为准）

1. **Python 参照语义**（`src/auto_qb/core/taskqueue.py`、`tests/unit/test_taskqueue.py`）：
   - 最小堆按 next_run；一次弹完整批再逐个跑（run_due 期间入队的留到下一次）；`max_tasks&lt;=0` 不限；让位者不占预算；返回实际执行数；调用点 `qbmanager.py:886-891`（`_task_line` 在 :874）。
   - 重新入队：handler 返回 REQUEUE；`retry_delay&gt;0` -&gt; `next_run=now+delay` 保留断点；否则 `next_run=now+interval`、`run_count+1`；interval 归一 `max(1.0, interval)`（:149-152）。
   - 重试：policy=retry、attempt&lt;retries（默认 3）、backoff 默认 60 常量（`rules/base.py:668-677`、`config/schema/fields.py:285`）-&gt; attempt+1 后 REQUEUE；正常完成清零；耗尽按 stop；handler 抛异常等同于 REQUEUE。
   - 配置 `max_tasks_per_tick` 默认 20，校验 1..500（`config/validation/core.py:340-352`、`config/models.py:617`）。
   - 三条用例要逐条移植：`test_run_due_max_tasks_one_budget`(:391-420，3 任务 max_tasks=1 -&gt; 1；同 now 再跑 -&gt; 1 且 len(ran)==2；对照缺省预算 -&gt; 3)、`test_run_due_requeues_on_true`(:109-120，interval 60：now 跑 1、now+59 回 0、now+60 回 1、run_count==2)、`test_run_due_requeue_resets`(:258-266，resume_index=1 且 keep_progress 入队，run_due 后 resume_index is None)。轮转依据：TT:409 注释 + `test_qbmanager_tasks.py:402-417`（3 任务预算 2 -&gt; 2 执行 1 留队）。
2. **关键发现（交接与计划里没有）**：
   - **预算挂 main_tick 任务线**：Python `_task_line` 在 `qbmanager.py:874`（main_tick 默认 2s；同步线只刷快照）。C++ 现在 interval 规则跑在 `on_post`（同步线，`sync_pipeline.cpp:82` 发 on_post；`runtime.cpp:38-43` 默认 1.5s）。主会话裁定：按 Python 对齐挂 main_tick（20/2s = 10 任务/s，与 D1 一致）。
   - 现有规则用例与探针的 `ConfigView` 没挂 runtime（nullptr，`config_views.hpp:264`；`test_rules.cpp:230-234`、`test_perf_probes.cpp:415/431`）-&gt; 读 `max_tasks_per_tick` 要防空（nullptr 怎么处理要定，或测试补齐）。
   - 生产装配没调 `set_state_slice` / `set_ports`（`app.cpp:1631-1632`）-&gt; 生产 `commit_state` 是空操作，引擎只走 `WriteActionsPort`（C4 的每切片提交一次只在测试夹具可观测）。
   - C++ `interval_due_` 是 `std::map&lt;"规则键|hash", double&gt;`（`rule_engine.hpp:197`）；缺项即到期（RE:1309-1313），跑完写 `now+max(0,interval)`（RE:1316，Python 是 max(1.0,..)）；清空点：L2 重建 1168-1175、on_full_round 1177-1183、on_post 开头 1255-1259；按种子清理 667-681；`schedule_interval`/`interval_due_for`（683-690）无人调用。
   - 内联块 `on_post` 1253-1322 / interval 1295-1317 在逐种子循环 1264-1319 里；每 tick 每种子各一次 `store_.find`(1296) 与 `candidate_rules_for`(1298)。
   - 执行链 `process_rule` 1014-1097 -&gt; `run_action_chain` 957-1012 -&gt; `execute_action` 692-955；每种子一次 qB 请求点：add_tags 738、remove_tags 766、set_category 810/834、resume 846、pause 855、reannounce 894（走默认 unsupported）。
   - `max_tasks_per_tick` 校验 `config.cpp:2613-2622`、解析 2858-2860、默认 `config_views.hpp:26`；配置外无读者。
   - 重试：`PendingRetry{next_step,attempt,due,prior_ok}`（rule_engine.hpp:150-155）存 `retries_`(:198)；RE:989-1003 写 retries_ `due=now+backoff`；恢复 1033-1043；只在内存，重建即清(1172)；C++ 重试恢复只在 interval 到期时检查（1035-1038 早退；1316 每次都推 now+interval），Python 是 backoff 直接顶替 interval。
   - `process_rule` 外层无 try/catch（全文件仅 :444 一处）-&gt; 一条规则抛异常会中断整个 on_post 循环（被 sync_pipeline.cpp:10-18 吞掉）；Python 是任务级隔离。
   - defer gate：C++ 无实现；仅空 `contracts::TaskQueuePort`(ports.hpp:365-368) 与未用的 `task_scheduler::TaskQueue`(task_queue.hpp:19-30，`pop_due(now, limit)` 已带预算，已链进 auto_qb_core CMakeLists.txt:100-101)；`ARCHITECTURE.md:34,152` 声称有能力而代码没有 -&gt; 批次 3 收尾时写对齐缺口进 ARCHITECTURE（计划 §07 后续项）。
   - RuleTrace rule_engine.hpp:51-64；动作行 43-49（status: ok/skipped/failed/pending；disposition: stop/continue/retry/none）；每 process_rule 一条，每维度留 5 条(RE:21,648-657)。
   - 同种子顺序：状态变化规则(1272) -&gt; 字段变化规则(1283) -&gt; interval 规则（candidate_rules_for 顺序）；动作按配置顺序；跨种子按快照 id 升序（types.hpp:134-141）。去重读 process_rule 开头克隆的工作副本(1018-1019)，同种子未冲刷的待写在副本里看不见（C2 批量要注意）。
3. **WriteActionsPort**（ports.hpp:127-167）：5 个动作已收 `vector&lt;TorrentId&gt;`，统一 `WriteReceipt f(hashes, [param], bool dry_run)`；reannounce 默认实现 :143-148 返回 unsupported；`WriteReceipt{status,action,detail}` `ok()==status=="ok"`（types.hpp:252-258）；失败不抛异常回 `{"error",动作名,e.what()}`（write_actions.cpp:43-47）；无逐 hash 结果。dry_run 回 `{"ok",...,"dry_run"}` 不发请求不写 store(WA:33-37)。
   - 端点（qb_client.cpp，全 POST 表单）：addTags `hashes=a|b` `tags=t1,t2`(:619)；removeTags(:646)；setCategory(:670)；stop(:677)；start(:683)。addTags/removeTags 在 qb_client 已按 200 分片(:611-620,:639-647)，**但「满 200 冲刷」必须由批量层保证**（否则 `store_.apply_add_tags` 在整段循环后才执行 WA:39-40，第二次失败时 qB 已部分生效、本地整体没套用，「整批视为失败」不成立）。只有标签集相同的 add_tags/remove_tags 能合并；set_category 要目标分类相同。
4. **HttpClient**（platform/http_client.cpp）：`make_client` :17-28（连接 3s、读写 10s、不跟随跳转）；:35/:58/:89 每请求新建；只被 `QbClient::http_`（qb_client.hpp:64）持有；生产实例：主 qB(app.cpp:1624) 与每传输目标一个(app.cpp:600)。401/403 重登录全在 QbClient（get_with_reauth 314-325、post_write 327-339、内联 358-364/393-398/530-537；authenticate 265-299，set-cookie 248-256）。线程：请求同步串行在主循环线程（runtime.run app.cpp:1939 -&gt; EventLoop::run event_loop.cpp:28-66 -&gt; SyncPipeline::run_once -&gt; on_post）；唯一并发路径 QbClient::prefetch_details 2 线程 IoPool(556-593) 无调用方；httplib 0.72 Client 单连接不能跨线程共用 -&gt; 线程局部缓存按 base_url 区分；`request_count()`(qb_client.hpp:49) 测试可观测。
5. **C4 现状**：`StateSlice::set(const T&amp;)`(ports.hpp:375-377)、commit_state 传引用(RE:196-198)；调用在每次 process_rule（RE:1060,1066,1073,1085,1096、1140、on_post 末尾 1321）；只有测试绑 `MemoryRuleStateSlice`(rule_engine.hpp:74-82)；生产没绑（见上）。
6. **测试基础设施**：`test_framework.hpp` 的 CHECK/CHECK_EQ（不是 doctest）；`set_wall_clock`(rule_engine.hpp:108)；`FakeWrites`(test_rules.cpp:41-140，calls 列表 WriteCall :128 按调用序追加，可断言条数/hash 顺序/同种子顺序/dry_run，fail_all/fail_tags 注入失败)；`rule_with_tag`(:194-204)、`make_torrent`(:214-228)、`config_with`(:230-234)、`sync_store`(:243-249)、`last_trace`(:236-241)；驱动 `engine.on_post({})` 或 `on_torrent_added`。HTTP 层假 qB：test_qb_client.cpp:17-248 真 httplib::Server，只记计数与最后一次(:112,121-124)，未注册 removeTags/setCategory/stop/start -&gt; 批量写断言要在 HTTP 层新增按序记录。CMake：`auto_qb_add_test` :3-12，test_rules :45-46，test_qb_client :34-35；perf_* 仅 Release 且无覆盖率 :113-131。探针：`rule_pump_idle`(test_perf_probes.cpp:411-425，预算 50.0 :424)；`rule_single_task`(:427-449 走 on_torrent_added 触发，**不经过 interval 泵**；预算 10.0 :448)；kSeeds :46；LocalWrites :161-212。现有 TR 断言钉着 interval 行为：首轮立即到期、同刻第二轮不触发(TR:914-922)、`interval_due()` 访问器(TR:1052-1056, REH:133) -&gt; 换数据结构要保留或同步改。
7. **dry_run 与 exec_history**：dry_run 照常出 trace 只多 `dry_run=true`(RE:1028)；retry 档失败在 dry_run 下不挂起(RE:989 带 `!dry_run`) 改走 error(1004-1009)。exec_history 写入 `record_execution`(RE:640-646) 调用 :1089 条件 `!dry_run &amp;&amp; ok_action`；去重读 :616。本地预期状态：WriteActions qB 成功后 `store_.apply_*`(WA:40,67,117,144)；pause/resume/set_location 不套用(WA:170,222 注释)；引擎私有工作副本(RE:733,742,761,770,800-801,814-815,849,858，都带 !dry_run)；FakeWrites 也套用(TR:49,56,66,73)。时序：trace 动作状态、applied_actions_、工作副本修改在 execute_action 返回时决定(RE:739-745)；exec_history 在 process_rule 末尾(1089-1096) -&gt; 批量后要等冲刷才知道。
8. Golden 回放直接调 WriteActions 单 hash(test_golden_replay.cpp:931-935)，与批量无关。
9. 行号漂移：RE:1294-1316 -&gt; 1295-1317；RE:737 -&gt; 738；RE:887-898 -&gt; 888-899；HC:35/58/89 未变；config.cpp:2613-2621 未变（块到 2622）；ports.hpp:143 未变（签名 144）。
10. 未核实：qB 对部分 hash 不存在时怎么响应；httplib 复用连接被 qB 关闭后是否自动重连；transfer 模块是否在别的线程调主 qB 客户端。

## 8. 批次 5-7 概要（计划 §04 原文摘）

- **5 state-slim**：B3 增量跟踪器去 DOM（比指针、结构体逐字段）；B4 其他路由不再建整行 DOM（7 个 GET 路由 + /api/state 共 8 个）；验收：镜像不变量用例（真实 read model + 真 TorrentStore，从 rid=0 逐轮吞 delta 合并等于全量；种子改分类/标签后行与受影响的 group 行进 delta、删除进 removed）、delta 外壳对齐 `tests/unit/test_webui_delta_delta.py`、8 路由对冻结夹具逐字节、补齐行掩码比对、`state_miss_e2e` 收紧到 300 ms。
- **6 simdjson**：E1 `qb_client` 全部 qB 响应改 simdjson on-demand（5 端点 7 解析函数，删 qb_client 的 nlohmann 解析）；先固化 nlohmann 差分夹具（49 字段逐个缺失/类型不符/截断/畸形/非 UTF-8，含抛不抛与异常类型）；Golden 回放一致；`full_sync_parse_extract` 收紧到 700 ms。注意 §5.1 的 simdjson 坑（`sb.append(json)` 崩；double 用 nlohmann to_chars；/W4 警告；on-demand 约束：只能向前读、值对象不能带 const、解析器线程局部、字符串视图必须拷出）。
- **7 acceptance**：真机终测；回写主计划 §01/§06、`ARCHITECTURE.md` §6.1、`ACCEPTANCE.md`、README。验收总口径：5000 seeds RSS 不超过 50 MiB 且不超过 Python 基线 40%（43.2 MB，D22）、`/api/state` p95 不超过 200 ms、稳态 CPU 不超过 1%、默认配置规则吞吐 3.58 到 10 tasks/s、包络配置至少 200 tasks/s。

## 9. 待裁决 / 已入池 / 已知问题

- F1（入池待用户裁决）：`/api/state` tracker 字段 query 串凭据 passkey 未打码（issue `26-12-27-0305-bug-cpp-state-tracker-redaction-query-secret`），与「逐字节一致」底线冲突，**维持现状不改**。
- `parse_int64` 丢符号位（rid=-1 解析为 1；记 ACCEPTANCE.md，未修待裁决）。
- 订阅者异常隔离（issue `26-12-26-0715-bug-cpp-sync-subscriber-exception-isolation`）；nlohmann 迁移（issue `26-12-26-0715-refactor-cpp-nlohmann-slim-to-simdjson`）。
- reannounce 在 C++ 无写入实现（规则动作空转；计划 §07 待用户定是否入池）。
- 新入池 3 条（本会话）：`26-12-27-0823-bug-test-full-reuse-fingerprint-misses-src-cpp-scan-guards`（test.full 复用指纹不含 src-cpp 面）；`26-12-27-0823-bug-cpp-commands-option-passthrough-broken`（cpp 包选项透传失效）；`26-12-27-0959-test-cpp-unit-tests-shared-fixed-temp-dir`（C++ 单测共用固定临时目录）。
- 新坑档 2 条（testing）：`test-full-reuse-mask-repo-wide-scan-guards`；`cpp-verify-ctest-false-red-under-load`。
- 其它：`perf_rule_single_task` 对负载敏感；simdjson 头 /W4 警告；`$TEMP` 下 8 个空的 `cpp-acceptance-seeds-*` 目录（更早遗留）。
- 未做的验证：Linux GCC 构建、覆盖率门（cpp-coverage；本机 Docker 不可用）；干净克隆离线构建只做了隔离缓存等价验证（`AUTO_QB_CPP_CACHE`），未真新 clone；CI 在线路径未实跑。

## 10. 给下一位 agent 的检查清单

1. `git status --short` 应干净（`.pytest_cache` 已本地排除）。
2. 跑 `commands run cpp.verify`；红先复跑；再 `commands run review.dispatch` 判去向，按 §0 推进到收批 trailer。
3. 收批后 `kb.step state-body done` + `kb.wrap`，更新 `ACCEPTANCE.md`/计划如需要。
4. 核对红线：`git diff --stat` 不得出现 `config.yml` / `auto-qb-data`；`src-cpp/tests/fixtures/` 零改动。
5. 进批次 3 前先读 §7；任务队列预算挂 main_tick 线；实施子智能体串行（最大 3 个续用）；每批过 `cpp.verify` + `test.full -- --no-gate-reuse` + 评审闭合再停点等「提交」。
