# HANDOFF — cpp-acceptance-perf 实施交接

> 交接时间 2026-12-27。分支 `develop`（已 push 到 Gitee `origin`）。
> 计划：`memory-bank/plans/26-12-26-0713-plan-cpp-acceptance-perf.html`（批次 0→7）。
> 任务档案：`memory-bank/tasks/26-12-26-0713-cpp-acceptance-perf.yaml`（steps: rebaseline done / store done / state-body open / 其余 blocked）。
> 本次提交为**跳过 code review 要求的快照提交**（用户授权用原始 git 命令），没有 `Review:` trailer；下一批从本提交起算新评审锚点。

## 0. 一句话现状

- 批次 0（rebaseline）✅ 完成、评审闭合。
- 批次 1（store）✅ 完成、评审闭合（r1–r4，修 19 / 入池 1 / 检 30/30 / 轮 3；r3 作废）。
- 批次 2（state-body）◐ **刚开工**：只改了 `src-cpp/vcpkg.json`（加 simdjson 依赖），离线预编译树归档还没重建、CMake 还没接、代码没动。
- 批次 3–7 未开工。

## 1. 硬约束（AGENTS.md 摘要，必须遵守）

- 红线文件禁改禁提交：`config.yml`、`auto-qb-data/`。
- 禁止一切 `taskkill`；禁止对其它 clone 做任何写操作；禁读 `.agents/skills/` 下代码（SKILL.md 与规程指示文件除外）。
- 范围守恒：计划外缺陷入池 `memory-bank/issues/`，不顺手修。
- 提交/推送只认用户的「提交」触发词；正常流程走 `commands run ship.commit`（写 `.git/COMMIT_MSG_AI.txt` + trailer 机检）。本次是用户特批的原始 git 提交。
- 不主动提及记忆；凭据不得明文出现在回复/产物里。
- 用户已指示：**主会话亲自实施，不派子智能体实施；review 才派子智能体**。

## 2. 命令速查（cwd = 仓库根）

```bash
./commands.cmd run cpp.verify            # 7 步：doctor/configure/build/ctest(41 测试)/verify_golden/dependency_guard/version_smoke，约 1 分钟
./commands.cmd run test.full             # Python 面（C++ 改动时复用指纹 b4046f91，秒回）
./commands.cmd run kb.step -- cpp-acceptance-perf <step> open|done|blocked [--evidence '...'|--reason '...']
./commands.cmd run kb.wrap -- --key cpp-acceptance-perf --did '...'     # did 里不能出现 <...> 尖括号占位符
./commands.cmd run review.dispatch [--kind rereview]   # 开轮/复评；打印 CONTROL-MANIFEST 与 r<N>
./commands.cmd run review.finalize       # 收轮一条链（verify post→ingest→counts→trailer）；**绝不能在它之前单独跑 review.findings.ingest**（会改 control/ledger.json 导致 manifest 不符、整轮作废——r3 就是这么废的）
./commands.cmd run review.findings.counts  # 终态五值：修/入池/检P-T/轮
```

- C++ 构建（直接跑更快）：`VSLANG=1033 "$BOX_AGENT_PYTHON" .commands/cpp/scripts/cpp_build.py -- -- -k 0 > log 2>&1`，错误摘要用 `$BOX_AGENT_SCRATCH_DIR/errsum.py <log>`（MSVC 中文输出 GBK；`VSLANG=1033` 实测无效）。
- 单跑探针：`src-cpp/build/windows-msvc/tests/test_perf_probes.exe --probe <name>`。
- 冻结夹具：ctest `webui_snapshot_fixtures` 调 `src-cpp/tools/webui_snapshot_fixtures.py --mode check --exe <exe>`（`--mode capture` 重录；改夹具需谨慎，F1 入池项与此有关）。

## 3. 已完成的工作

### 批次 0 rebaseline（done）
- 7 条仓库内探针：`src-cpp/tests/unit/test_perf_probes.cpp`（Release 预设才注册 CTest：`perf_*`）。
  - 现预算：snapshot_publish ≤5ms；rule_pump_idle ≤50ms；rule_single_task ≤10ms（批次 4 复核）；record_snapshot_size ≤16 allocs/≤1360 B per seed；state_body_serialize ≤700ms（**批次 2 收紧要 ≤65ms**）；state_miss_e2e ≤1500ms（**批次 5 收紧 ≤300ms**）；full_sync_parse_extract ≤1500ms（**批次 6 收紧 ≤700ms**）。
- 32 条冻结夹具：`src-cpp/tests/fixtures/webui_snapshots/{empty,mixed}/*.body` + `manifest.json`，由 `src-cpp/tools/webui_snapshot_fixtures.py` capture（真实二进制 + 假 qB；`status.version` 归一 `<VERSION>`，ETag 重算 FNV-1a）。
- `src-cpp/ACCEPTANCE.md` §2 复测表（批 0 基线：p95 92.36ms 达标 / RSS 80.39MiB / CPU 3.76% / 默认吞吐 14.33 未达标）。
- Server-Timing 头（`state_server_timing`，module.cpp:1904）与用例；`src-cpp/tools/acceptance/*` 的 tick_drift + 默认吞吐档 + D1 双阈值（批次 0 改）。
- 已知计划外缺陷（已记录 ACCEPTANCE.md，**未修，待用户裁决**）：`state_protocol.cpp parse_int64` 忽略符号，`rid=-1` 解析为 `1`。
- 入池 issue：`memory-bank/issues/26-12-27-0305-bug-cpp-state-tracker-redaction-query-secret.html`（F1：/api/state 的 tracker 字段 query 串凭据 `passkey=abc` 未打码，与 /api/search 口径不一致；与「逐字节一致 + 冻结夹具」底线冲突，待用户裁决）。对应 task `memory-bank/tasks/26-12-27-0305-cpp-state-tracker-redaction-query-secret.yaml`。

### 批次 1 store（done，评审闭合）
改动要点（全部已在树里）：
- `contracts/types.hpp`：`Torrent` 49 字段；拷贝构造 **private default**（`is_copy_constructible_v<Torrent>` 仍为 false）、拷贝赋值 delete、move default；`[[nodiscard]] Torrent clone() const { return Torrent(*this); }`。`TorrentRef = shared_ptr<const Torrent>`。新 `Snapshot`：`std::vector<TorrentRef> rows_` + `const_iterator`（`operator*`→`const Torrent&`，`ref()`→`const TorrentRef&`）；`Snapshot(std::vector<TorrentRef>)` 排序并**无条件**校验空句柄+重复 id（invalid_argument）；`static std::shared_ptr<const Snapshot> from_sorted(std::vector<TorrentRef>)` 无条件校验非空+严格升序（invalid_argument）；拷贝构造/赋值 delete；`find/contains` noexcept；**`at()` 返回 TorrentRef**（缺失抛 out_of_range，不再是裸引用）；私有 `require_non_null`。
- `torrent_store.cpp`：全量 COW；每写入口先本地构建 `next_snapshot`/`next_categories`/`next_tags` 等再一次性提交（强异常安全）；无变化（含空增量 sync）**不发布新快照**；`apply_sync` 增量+空 `present_fields`=整条替换；`apply_delete_tags` 先算 `erased`、命中才克隆。
- `qb_client.cpp`：`parse_torrent(id, value, bool build_present_fields=true)`，sync_maindata 传 `!full_update`。
- `rules/rule_engine`：`known_torrents_` 改 `std::map<std::string, TorrentRef>`、`baseline_torrent(string, TorrentRef)`；`process_rule` 用 `torrent.clone()`；`on_post` 用迭代器 `it.ref()`。
- 其它模块（fuse/grouping/maintenance/ops/relocate/transfer/sync_pipeline/app/webui）适配 TorrentRef/`at()->`；`StateSlice<T>::set(const T&)`（C4）。
- 测试：`test_contracts_coverage`（签名 static_assert 清单 + `test_snapshot_from_sorted_contract` + null 拒绝）、`test_invariants`（`make_sentinel_torrent` 49 字段哨兵 + 49 变量结构化绑定字段数编译期守卫 + `test_torrent_clone_copies_every_field`、`test_store_noop_writes_do_not_publish`、`test_store_snapshot_copy_on_write_invariants`、ingest 整条替换分支、跨线程读 live 快照校验）、`test_rules` known_torrents_ 共享句柄用例（gone_anime/gone_movie）。
- 探针实测（批次 1 后）：snapshot_publish 1.29ms/5；rule_pump_idle 5.44ms/50；rule_single_task 1.88ms/10；record_snapshot_size 11 allocs/1136B/16/1360；state_body_serialize 仍 ~226ms/700。
- 最近一次全绿：`cpp.verify` 7 步全绿（ctest 41/41）+ `test.full` 复用指纹 b4046f91。**注意：这是改 `vcpkg.json` 之前的绿灯；vcpkg.json 不影响预编译路径构建（见 §5），但未重跑 verify**。

### 评审账本（批 98a3a8d2218f）
- 位置 `.review-cache/findings/98a3a8d2218f/control/ledger.json`。
- 非作废轮：r1 review、r2 rereview、r4 rereview（轮 3）；r3 void（先 ingest 后 finalize 导致控制面 hash 变）。
- 终态（`review.findings.counts`）：修 19 / 入池 1 / 检 30/30 / 轮 3。
- `review.dispatch` 去向曾打印：「修复后收批(不发新派遣单)」，trailer：`Review: 代码配置 · 3703 行 · blocker 0 · 修 19 · 入池 1 · 检 30/30 · 基 93512618d91e · 派发 3 · 轮 3 · 复评后修 2089 行 · 落后 不可核实`。
  - 之后又改了 `vcpkg.json` 与新增本交接文档 → 该基哈希已失效；若下一批要带 trailer 提交，需在新改动前重新 `review.dispatch`（新轮）或按新批处理。
- 评审流程教训（下一批照做）：
  1. `review.dispatch` → 读 `control/dispatch.md` 与 `r<N>/brief-rereview.md`。
  2. 派 3 个只读子智能体（正确性/安全/测试缺口），**预算上限 80 steps / 48 tool calls**（会被 clamp）；派遣词必须：读那张单、**先把 findings JSON 落盘到 `r<N>/inbox/findings-<面>.json` 再回报**、`write_scope` 只给 `…/r<N>/inbox`、`required_tools` 要含 `write_file`。三面预算常耗尽 → 主 agent 可把 reviewer 回报的原文 JSON 逐字写进 inbox 对应文件（引文必须逐字、行号 ±3 内）。
  3. **直接 `review.finalize`**（不要先 ingest）→ 读 PASS/REFUTE、F-id、trailer。
  4. 逐条修/处置（初值 disposition 由 ingest 写；不同意才 `review.findings.disp --set F..=fix|issue|drop|nit`）。
  5. 修完重跑构建 + `cpp.verify` + `test.full` → 再 `review.dispatch` 看去向（`修复后收批`=收口；`复评一轮`/`再核一轮`=再派子智能体）。
  6. `kb.step`/`kb.wrap` 记账（对照表写进 kb.wrap 的 `--did`）。

## 4. 批次 2 state-body：已做/未做 + 设计要点（下一 agent 从这里接）

### 已做
- `src-cpp/vcpkg.json`：dependencies 加 `"simdjson"`，overrides 加 `{ "name": "simdjson", "version-semver": "5.5.0" }`（本提交带入；离线预编译树**尚未**重建 → 现在的树能照常构建是因为 Windows 离线走 `VCPKG_MANIFEST_MODE=OFF` + `CMAKE_PREFIX_PATH=<prebuilt>`，CMake 还没 `find_package(simdjson)`）。
- 已把更新后的 vcpkg.json 拷到 `%LOCALAPPDATA%/auto-qb-cpp/cache/manifest-offline/vcpkg.json`（机器缓存，不是仓库）。
- 已验证可用的 simdjson 构建配方（在会话 scratch，可重跑）：`$BOX_AGENT_SCRATCH_DIR/build_simdjson.py` → 解压 `vendor/vcpkg-offline/downloads/simdjson-simdjson-v5.5.0.tar.gz`，用 env.json 的 cmake/ninja/MSVC（`configure.injected_env`）按 registry portfile 同选项构建：
  - `-G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=ON -DSIMDJSON_DEVELOPER_MODE=OFF -DSIMDJSON_SANITIZE*=OFF -DSIMDJSON_DEVELOPMENT_CHECKS=OFF -DSIMDJSON_VERBOSE_LOGGING=OFF -DSIMDJSON_EXCEPTIONS=ON -DSIMDJSON_ENABLE_THREADS=ON -DSIMDJSON_DISABLE_DEPRECATED_API=OFF -DSIMDJSON_SKIPUTF8VALIDATION=OFF -DSIMDJSON_BUILD_TOOLS=OFF`
  - 产物（stage/x64-windows）：`bin/simdjson.dll`、`include/simdjson.h`(11MB amalgamated)、`lib/simdjson.lib`、`lib/cmake/simdjson/*`、`lib/pkgconfig/simdjson.pc`。

### 关键发现（离线快照）
- `%LOCALAPPDATA%/auto-qb-cpp/cache/registry-989f0631`（由 `registry-989f0631.tar.gz` 解出）**已含 simdjson 5.5.0**（baseline.json 已指 5.5.0，ports/simdjson 存在，SHA512 与 downloads 里的 tar 对应）。
- 试跑 vcpkg 离线 manifest 安装（`vcpkg.exe install --triplet x64-windows --x-manifest-root=…/manifest-offline --x-install-root=… --downloads-root=src-cpp/vendor/vcpkg-offline/downloads`）**失败**：registry 快照的 `versions/*/*.json` 是 git-tree 格式，filesystem registry 要 `path` 字段（`versions/s-/simdjson.json: unexpected field 'git-tree', did you mean 'path'?`）。vcpkg 根目录 `…/VS/18/Community/VC/vcpkg` 无 ports 目录（不能 classic 模式）。→ **结论：不要走 vcpkg manifest 解析**，按上面 CMake 配方直接产出 simdjson 安装树并并入预编译归档。
- `$LOCALAPPDATA/vcpkg/downloads` 已有 7z/PowerShell/cmake 工具缓存（环境准备好）；`vcpkg_root`/`cmake`/`ninja` 见 `src-cpp/build/windows-msvc/env.json`。

### 未做（批次 2 待办，建议顺序）
1. **离线快照重做脚本（D16：脚本化）**：新建 `src-cpp/tools/build/refresh_offline_snapshot.py`（名字可调）：
   - 读 `vcpkg.json` 找 simdjson 版本 → 解压 `vendor/vcpkg-offline/downloads/simdjson-simdjson-v<ver>.tar.gz` → CMake 构建（配方见上，复用 `configure.injected_env(doctor env.json)`）→ install 到 staging `x64-windows/`；
   - 复刻 portfile 后处理：(a) `include/simdjson.h` 顶部加 `#ifndef SIMDJSON_USING_WINDOWS_DYNAMIC_LIBRARY\n#define SIMDJSON_USING_WINDOWS_DYNAMIC_LIBRARY 1\n#endif\n`（vcpkg 原样）；(b) `lib/cmake/simdjson/*` 移到 `share/simdjson/` 并把 `simdjsonTargets.cmake` 里 4 行 `get_filename_component(_IMPORT_PREFIX … PATH)` 链改为 2 行（share/simdjson→share→prefix）；（也可不移、保持 lib/cmake/simdjson，CMake find_package 也能搜到——二选一并写进脚本注释）；(c) `lib/pkgconfig/simdjson.pc` prefix 改 `${pcfiledir}/../..`；(d) 写 `share/simdjson/copyright`（simdjson 的 LICENSE + LICENSE-MIT + 通知文本）；vcpkg.spdx/abi_info 可省（无测试引用）。
   - 解开现有 `vendor/vcpkg-offline/installed-x64-windows-release.tar.gz`（根为 `x64-windows/…`，444 条目，原始 tar 是 Python tarfile 非确定性打的）→ 覆盖新文件 → 确定性重打（排序、固定 mtime/uid/gid）→ 写回；
   - 全量重算 `vendor/vcpkg-offline/SHA256SUMS`（格式 `<64hex>  <相对路径>`，含 THIRD-PARTY-NOTICES.md、downloads/*、installed…、overlay-ports/**、registry…、template）；校验 THIRD-PARTY-NOTICES.md 有 simdjson 行（没有就报错提醒先改）；
   - 跑完后清 `%LOCALAPPDATA%/auto-qb-cpp/cache/prebuilt/x64-windows` 或重跑 `./commands.cmd run cpp.doctor`（`materialize_prebuilt` 会按归档 hash 重解压），`cpp.verify` 必须仍全绿。
2. **`src-cpp/vendor/vcpkg-offline/THIRD-PARTY-NOTICES.md`**：加 simdjson 5.5.0 行（许可 `(Apache-2.0 OR MIT) AND BSL-1.0 AND BSD-3-Clause`，归档 `simdjson-simdjson-v5.5.0.tar.gz`，来源 simdjson/simdjson v5.5.0），并同步更新 SHA256SUMS 里该文件的哈希（脚本会重算）。
3. **CMake**：顶层 `CMakeLists.txt` 加 `find_package(simdjson CONFIG REQUIRED)`；`target_link_libraries(auto_qb_webui PUBLIC simdjson::simdjson)`（批次 6 还要给 qb_client）。`AUTO_QB_RUNTIME_DLL_DIR` 的 DLL glob 会自动把 `simdjson.dll` 拷到 exe 旁（无需改）。README.md 里「5 条 overrides / 5 个依赖」的描述要同步改（README.md 在仓库 `src-cpp/README.md` 63–67 行附近）。
4. **B1：direct writer（string_builder）** —— 设计方向（已调研、未落码）：
   - 现状：`WebuiModule::handle_state`（`modules/webui/src/module.cpp:1922-2046`）在 miss 时：`snapshot = read_model_->state_snapshot()`（DOM）→ `state_tracker_->apply(revision, snapshot, view, rid)` → `build_state_status(snapshot, version_)` → `response = snapshot`（整份 DOM 拷贝）→ 合并 group_state（再拷数组）→ `redact_state_secrets(response)`（递归）→ `json_dump(response)` → `fnv1a_64_hex` → `gzip_store`（≥1024 无条件）→ `state_cache_`。
   - 目标：真 read model 走「写出器」：用 `simdjson::builder::string_builder`（`#include <simdjson.h>`，`simdjson::builder::string_builder sb; sb.start_object(); sb.append_key_value(k,v)…; std::string s = std::move(sb);`）把合并后的响应**流式写出**，不建合并 DOM、不做整份拷贝、脱敏规则内联进写出器；**torrents 行与 groups 行直接从 `contracts::Torrent` 结构体写**（字段顺序/键名对齐 `apps/auto_qb/app.cpp:735 torrent_to_web_json` 49 行 + `tags` 数组；groups 逻辑对齐 `app.cpp:800-831`：按 category（非空）分组、std::map 名称序、members 按 snapshot 顺序（id 升序）、`{key,name,category,count,members,torrents}`）。
   - 合成/测试 read model 路径**保持原样**：建议在 `contracts/web_ports.hpp` 的 `WebReadModelPort` 加默认返回 nullptr 的虚方法（如 `virtual std::shared_ptr<const Snapshot> state_torrents() { return nullptr; }` 或一个 `StateBodyView` 结构），真 read model（`AppWebReadModel`，app.cpp:617，`make_store_deps` app.cpp:792-860 里加 `store.snapshot()` 的来源）返回快照；`handle_state` 见 nullptr 走旧 DOM 路径。
   - 键序（ordered_json 插入序，必须逐字节一致）：`status, categories, tags, speed, server, totals, rid, state_version, updated, full`（无变化 rid 时到此为止，见 `mixed/state_unchanged.body`）；full 时再按 view 追加 `groups/singles/shows/torrents` 的子集（selected_keys：all→groups,singles,shows,torrents；group→groups,singles,torrents；torrent→torrents,singles；show→shows,groups,singles,torrents）；delta 时是 `… , full, delta, removed`。快照顶层原始键序（AppWebReadModel::state_snapshot）：status, groups, torrents, categories, tags, speed, server, totals, rid, state_version —— 输出态是「删 groups/torrents/singles/shows 后补 status，再追加 tracker 返回键」的结果（见上）。
   - 脱敏规则（`state_protocol.cpp:84-115`，必须原样复刻）：对象成员是字符串时——key 小写后含 `password/passwd/passkey/token/secret/cookie/authkey/api_key/authorization` 任一子串 → 非空且不等于 `********` 就换成 `********`；否则若值含 `://` 且含 `@` → `url_userinfo_redacted`（`://` 后到 `/?#` 之前找 `@`，`authority < at < authority_end`，已在 `://***@` 则不变，替换为 `://***@…`）；否则不处理。非字符串对象成员递归；数组逐元素递归；**字符串数组元素（如 tags）不打码**。delta 补丁行是对象成员，同样要过这套规则（键 `tracker` 等）。
   - 字节等价风险点（**动手前先写个小实验确认**，可用 `$BOX_AGENT_SCRATCH_DIR/build_simdjson.py` 的 stage 头文件+lib 手工 cl 编译）：simdjson `string_builder::append(double)` 走自研 `to_chars`，与 nlohmann 的浮点输出（如 `1.0`、`0.5`、`-2.0`、`-1.0`、`1.5`、`-0.0`）是否一致；字符串转义（控制字符 `\u00XX` 十六进制大小写、`\b\f\n\r\t`、是否转义 `/`、0x7F）与 nlohmann 是否逐字节一致。不一致的数字/转义就在写出器手写（整数用 to_string；double 若不一致可回退 nlohmann 的 `dump` 单值或自写）。**验证两把尺**：① 批次 0 冻结夹具逐字节（ctest webui_snapshot_fixtures）② 测试内 nlohmann 参照实现。
   - 推断：`state_snapshot()` DOM 仍要建（tracker 批次 5 才去 DOM）；可考虑给 `StateDeltaTracker::apply` 加参数让它 full 时不拷贝数组（它现在 `result[key] = snapshot.at(key)` 拷整份数组），由写出器直接从结构体写数组。
5. **B2：共享不可变正文 / 按需 gzip / 按字节封顶缓存（约 32 MiB）**：
   - `module.hpp` 里 `StateCacheEntry`/`StateCacheKey`/`state_cache_`/`state_lru_`/`kStateCacheMaxEntries`（现为 16 条封顶，约在 module.hpp:300-330）改成：缓存值存 `std::shared_ptr<const std::string> raw`（共享只读正文，命中路径零拷贝）、`etag`、可选 gzip（懒生成：只有请求带 `Accept-Encoding: gzip` 且 raw≥1024 才生成并缓存）；容量按字节合计 ≤ 约 32 MiB（`kStateCacheByteBudget`），超出按 LRU 淘汰（注意 gzip 是否计字节自定，写清注释）。
   - 返回 `HttpResponse.body` 仍是 `std::string`（http_server 出口还会拷一次，可接受）；304 + `Accept-Encoding: gzip` 时响应头与改前一致（`ETag`/`Vary`/`Server-Timing`/`Content-Encoding: gzip` 当 gzip_body 非空）。
   - 3 条 B2 用例（计划原文）：固定正文的 ETag == 对原始正文 FNV-1a 的预期十六进制；灌入超字节上限的多个 (view,rid) 键后旧条目被淘汰且重算结果与未缓存一致；`If-None-Match` + `Accept-Encoding: gzip` 的 304 响应头与改前一致。
6. **脱敏等价用例（两段，计划原文）**：全量段——经真实 read model（`create_app_web_read_model` 于 `apps/auto_qb/app.hpp`，测试可 link `auto_qb_app` 的如 test_app_web/test_assembly）样本：每个种子行字符串字段与 tags 元素都带 userinfo URL；断言正文与改前逐字节相同，且对象成员字符串值里不含 userinfo 明文（tags 元素不打码，只断言逐字节一致）。delta 段——rid 推进后带上一轮 rid 再请求（含字段变化行+新增种子整行补丁），断言补丁行掩码与全量同字段一致、正文与改前逐字节相同。合成模型既有守卫（test_webui.cpp 顶层 password/tracker_url）保持不动。
7. **探针收紧**：`probe_state_body_serialize`（test_perf_probes.cpp:477）要改成走新写出器（现在它自建 `build_state_body` 镜像旧 DOM 路径），预算 700→**65 ms**（期望 ~6.5ms，实测后再定，规则≥10×期望）；计划表 §04 探针行回填实测（`kb.bump` 加 R 行，之前 R4 是批次 1 回填）。
8. **门禁**：`cpp.verify` 7 步全绿（ctest 41/41）+ `test.full` 绿；之后 `kb.step`（state-body open→done，evidence）+ `kb.wrap` + 评审（§3 流程）。「干净克隆的离线构建验证」：新 clone 里跑 `cpp.doctor --offline` + `cpp.verify` 应绿（至少 `cpp.doctor --check` 验离线快照 hash 通过）。

## 5. 批次 3–7 概要（详见计划 §04 表）

- **3 rule-queue**：C1 interval 任务队列与预算、C3 长连接。移植 `tests/unit/test_taskqueue.py` 三条用例（test_run_due_max_tasks_one_budget / requeues_on_true / requeue_resets）+ 轮转用例。
- **4 batch-write**：C2 跨种子批量写（add_tags/remove_tags/set_category/pause/resume；reannounce 无 C++ 写入实现，实际 5 个动作；仅 interval 泵内；满 200 hash/冲突/切片结束冲刷；D11 整批失败按 on_error、不写 exec_history、不套用本地预期；D12/D13）。用假 qB 请求序列断言；复核 rule_single_task 预算；复测二。
- **5 state-slim**：B3 增量跟踪器去 DOM（比指针、结构体逐字段）；B4 其他路由不再建整行 DOM（8 个调 `state_snapshot()` 的 GET 路由：/api/status,/api/state,/api/groups,/api/search,/api/stats,/api/categories,/api/tags,/api/speed/mode）。验收：镜像不变量用例、delta 外壳对齐 `tests/unit/test_webui_delta_delta.py`、8 路由对冻结夹具逐字节；state_miss_e2e 收紧 ≤300ms。
- **6 simdjson**：E1 qb_client 全部 qB 响应改 simdjson on-demand（5 端点 7 解析函数，删 qb_client 的 nlohmann 解析）；先固化 nlohmann 差分夹具（49 字段逐个缺失/类型不符/截断/畸形/非 UTF-8，含抛不抛与异常类型）；Golden 回放一致；full_sync_parse_extract 收紧 ≤700ms。
- **7 acceptance**：真机复测三次中的终测；回写计划 §01/§06、ARCHITECTURE §6.1、ACCEPTANCE.md、README。验收总口径：5000 seeds RSS ≤50MiB 且 ≤ Python 基线 40%（43.2MB，D22）、/api/state p95 ≤200ms、稳态 CPU ≤1%、默认配置规则吞吐 ≥3.58 且 ≤10 tasks/s、包络 ≥200 tasks/s。

## 6. 关键技术事实速查

- 探针数/预算/实测：见 §3；`make_seeds(5000, true)` 在 test_perf_probes.cpp 顶部；`PerfStateModel`（probe state_miss_e2e 用）；`build_state_body`（probe 旧镜像，批次 2 要换）。
- `handle_state` 缓存键 `StateCacheKey{view, rid, revision}`；`cached_state_revision_` 变则清空；`state_lru_` 并行维护。
- `redact_node`/`url_userinfo_redacted`/`is_sensitive_key` 在 `state_protocol.cpp` 匿名 namespace（：67-115）；`redact_state_secrets` 公开包装（:386）。
- `StateDeltaTracker`：`apply(revision, snapshot, view, requested_rid)`；`reset` on `current_revision_==-1 || revision<current`；`Generation{revision, changed_fields, removed, unrecognized_changed}`；`patch_row` 取 `current_rows_` 的值，缺失字段写 `null`，行不存在打 `__missing__`。
- `fnv1a_64_hex` / `gzip_store` / `accepts_gzip` / `build_state_status` / `parse_state_query` 都在 state_protocol.cpp；`json_dump` 在 module.cpp 匿名 namespace。
- `AppWebReadModel::state_snapshot()`（app.cpp:638-691）键序：status, groups, torrents, categories, tags, speed, server, totals, rid, state_version；`status` 子键序：connected, paused, torrents, groups, version, traffic, search_rev（build_state_status 再补 server, totals 于末尾）。
- 冻结夹具目录：`src-cpp/tests/fixtures/webui_snapshots/{empty,mixed}`，`manifest.json` 存每路由的 etag/大小/哈希；`webui_snapshot_fixtures.py --mode check` 由 ctest 自动跑。
- 评审/记账产物：`.review-cache/`（gitignore，不入库）；`memory-bank/tasks/26-12-26-0713-cpp-acceptance-perf.yaml`（含全部 kb 事件与证据，是最权威的进度记录）；`memory-bank/plans/…cpp-acceptance-perf.html`（R4 已回填批次 1 探针实测）。
- scratch（会话内，可能不持久，仅参考）：`$BOX_AGENT_SCRATCH_DIR/build_simdjson.py`、`simdjson_build/stage/x64-windows/`、`errsum.py`、`plan.txt`（计划纯文本）。
