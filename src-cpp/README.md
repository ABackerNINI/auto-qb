# cpp-core-rewrite baseline 工具与夹具

本目录属于 `cpp-core-rewrite` 的 `baseline` 片，只包含新增的测试夹具、真机测量脚本和原始结果。既有 Python 产品代码 `src/`、真机轨 `tests/real/`、生产配置与运行时数据均未修改。

## 目录索引

- `tests/golden/`：确定性黄金夹具，共 33 个文件、约 94.8 KiB；其中 `README.md` 是来源、归一化规则、覆盖表和复跑说明，`manifest.json` 记录文件哈希。
- `tools/qbt_instance.py`：白名单测试 qB 的 `status|up|down|reset` 命令；只操作 `56589/56590` 与 `real-fake` 自造种子，优雅退出复用 `tests/real/runner.py` 的 `real.down` 口径。
- `tools/golden_capture.py`：小型确定性种子集的黄金采集脚本；输出 qB 同步/文件/tracker、五个写动作、产品 API、schema5 state 分片、manifest 和覆盖矩阵。
- `tools/golden_diff.py`：逐文件字节比较两次采集目录。
- `tools/verify_golden.py`：离线校验 manifest 哈希、JSON 可解析性、必备覆盖文件和五个写动作路径；不启动 qB，可供后续 C++ 回放 CI 直接调用。
- `tools/baseline_5000.py`：Python 版 5000 合成种子真机基线脚本；默认 10 个空闲种子、5000 个满载种子，使用 `tests/real/lib/app.py` 派生配置。
- `tools/cpplib/`：上述脚本复用的 qB、产品进程、记录代理、状态摘要、归一化和引导逻辑。
- `BASELINE-5000.md`：最近一次完整 5000 种子真机基线报告，由脚本从 `results/baseline-5000/report.json` 生成。
- `results/baseline-5000/`：本地运行产物（原始结构化报告、代理请求序列、各阶段派生配置、产品日志、state 摘要和规则分片），已 gitignore、不入库，由脚本复跑重生成。

## 常用命令

以下命令均在仓库根目录执行，Python 使用 `.venv/Scripts/python.exe`。

```powershell
# 测试实例状态/启动/优雅停止/清理自造种子
.venv\Scripts\python.exe src-cpp\tools\qbt_instance.py --port 56590 status
.venv\Scripts\python.exe src-cpp\tools\qbt_instance.py --port 56590 up
.venv\Scripts\python.exe src-cpp\tools\qbt_instance.py --port 56590 reset
.venv\Scripts\python.exe src-cpp\tools\qbt_instance.py --port 56590 down

# 重新采集黄金夹具（默认清理本次 real-fake 与 cpp-golden 分类）
.venv\Scripts\python.exe src-cpp\tools\golden_capture.py

# 比较两次独立采集；第二遍可指定独立输出目录/代理端口
.venv\Scripts\python.exe src-cpp\tools\golden_diff.py `
  src-cpp\tests\golden <第二遍输出目录>

# 离线校验静态夹具（不连 qB）
.venv\Scripts\python.exe src-cpp\tools\verify_golden.py

# 完整 5000 种子真机基线；默认结束清理种子、R: 自建目录和 qB
.venv\Scripts\python.exe src-cpp\tools\baseline_5000.py

# 仅根据已有 report.json 重建 Markdown，不启动 qB/产品
.venv\Scripts\python.exe src-cpp\tools\baseline_5000.py `
  --markdown-from src-cpp\results\baseline-5000\report.json
```

## 测量边界

- 5000 个种子为 256 KiB metadata-only/no-data 合成种子，不写入约 1.25 GiB 载荷；结果反映控制面、状态存储、HTTP 序列化和规则调度，不代表真实下载/上传吞吐。
- 首轮 qB 全量同步后的首份 `/api/state` 视图不等同于 tracker 详情补全和规则任务创建完成；脚本分别记录 `ingest` 与 `tracker_fanout`。
- 产品没有暴露内部主循环 tick 耗时/漂移计数器。外部 qB 同步请求和规则写批次间隔只能作为间接观测；若满载采样窗口内只有一个完整 sync 响应，报告明确不计算同步间隔，不用配置值替代实测。
- 规则吞吐的主口径是 qB 标签计数差；产品日志、代理请求数和 state `exec_history/rule_traces` 作为不同时点的旁证。

## CI 回放边界

`tests/golden/` 是静态文件，C++ 回放和 CI 只读取夹具，不启动 qB、不访问真实 tracker、不依赖 `R:` 或 `%TEMP%`。C++ 回放已由 `golden_replay` 测试接入，并由 `cpp.verify` 与 GitHub Actions `cpp-skeleton` 双端执行；真机产品对静态夹具的全量差分仍未跑，见 [ACCEPTANCE.md](ACCEPTANCE.md)。

## C++ 骨架（skeleton 片）

目录边界见 `ARCHITECTURE.md`：`modules/<module>/{include,src}` 每模块一个静态库目标 `auto_qb_<module>`，`auto_qb_core` 为聚合接口库，组合根在 `apps/auto_qb`，测试在 `tests/`。

### 依赖与离线回退（单一 manifest）

依赖版本只认 `src-cpp/vcpkg.json`：`builtin-baseline` 固定为 `989f06315183e19eab89fec6727d81442cc5a413` + 6 条 `overrides`，默认依赖 `spdlog` / `CLI11` / `ryml` / `cpp-httplib` / `nlohmann-json` / `simdjson`，不再存在第二份 manifest。Windows 的 `openssl` 已移入可选 `https` feature，默认离线路径不拉 OpenSSL；`test_golden_replay` 复用 `auto_qb_hr` 的可移植 `sha256_hex`，因此全量 CTest 不依赖 OpenSSL。

- **在线优先**：使用同一 baseline 的 GitHub builtin registry + binary cache；`cpp.doctor` 把 `vcpkg.json` 原样复制到 `%LOCALAPPDATA%/auto-qb-cpp/cache/manifest-online` 作为 `VCPKG_MANIFEST_DIR`，避免仓库内出现离线 registry 配置。
- **离线回退**：仓库内只存归档 `vendor/vcpkg-offline/registry-989f0631.tar.gz`（同一 baseline `989f0631…` 的 `ports/`+`versions/`）、10 个 `overlay-ports/`、`downloads/` 源码归档，以及 Windows x64 Release 预编译依赖树归档 `installed-x64-windows-release.tar.gz`（本机无法获取 vcpkg 构建期工具归档时使用；`simdjson` 部分由 `tools/build/refresh_offline_snapshot.py` 离线重做并入，版本与选项同 portfile，归档确定性重打、`SHA256SUMS` 全量重算，`--check` 可验证可复现）。`cpp.doctor` 校验快照后按需解压 registry 与预编译树到机器共享缓存 `%LOCALAPPDATA%/auto-qb-cpp/cache/`，并从 `vendor/vcpkg-offline/vcpkg-configuration.template.json` 渲染生成 `manifest-offline/vcpkg-configuration.json`（`default-registry` 指向本地 filesystem 快照）。在线/离线两路均从**同一 baseline commit** 解析依赖版本。
- **完整性校验**：`vendor/vcpkg-offline/SHA256SUMS` 逐项覆盖全部离线文件；`cpp.doctor --check` 重验清单与全部快照文件，哈希不符或预编译树不完整即 fail-fast，不静默降级到未钉版本。许可清单见 `vendor/vcpkg-offline/THIRD-PARTY-NOTICES.md`（msys2 等构建期工具不入发行包）。

CMake 在找到 OpenSSL 时定义 `CPPHTTPLIB_OPENSSL_SUPPORT` 并链接 `OpenSSL::SSL` / `OpenSSL::Crypto`（qB 地址可用显式 `https://` 且默认校验服务器证书；非回环主机使用明文 `http://` 时启动会输出安全警告）；未找到时输出显式 STATUS 提示 HTTPS 关闭及启用方式。需要 HTTPS 时在线解析 OpenSSL 并配置 `-DVCPKG_MANIFEST_FEATURES=https`（Linux 可用系统 `libssl-dev`）。CMake 版本从 `../src/auto_qb/__init__.py` 的 `__version__` 生成 `build/generated/auto_qb/version.hpp`，因此 configure 需要仓库完整布局。

在 Linux（CMake >=3.25、Ninja、vcpkg）上：

```bash
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_TOOLCHAIN_FILE=/path/to/vcpkg/scripts/buildsystems/vcpkg.cmake \
  -DVCPKG_TARGET_TRIPLET=x64-linux
cmake --build build --parallel 2
ctest --test-dir build --output-on-failure
./build/auto-qb --version
```

也可用预设：`cmake --preset linux-release`、`cmake --build --preset linux-release`、`ctest --preset linux-release`（Windows 用 `windows-msvc`，需先进入 MSVC 开发者环境并设置 `VCPKG_ROOT`；离线构建额外设置 `VCPKG_DOWNLOADS=%CD%\src-cpp\vendor\vcpkg-offline\downloads`）。

### 覆盖率采集与门禁

覆盖率只在显式开启的 GCC/Clang Debug 构建中启用，默认构建不插桩：

```bash
cmake -S . -B build-cov -G Ninja -DCMAKE_BUILD_TYPE=Debug \
  -DAUTO_QB_ENABLE_COVERAGE=ON \
  -DCMAKE_TOOLCHAIN_FILE=/path/to/vcpkg/scripts/buildsystems/vcpkg.cmake \
  -DVCPKG_TARGET_TRIPLET=x64-linux
cmake --build build-cov --parallel 2
ctest --test-dir build-cov --output-on-failure
cmake --build build-cov --target coverage-gate
```

门禁脚本为 `tests/tools/coverage_gate.py`，报告写入 `build-cov/coverage/coverage.json` 与 `coverage.md`，不入库。核心模块阈值 90%，外围模块阈值 80%；`apps` 归外围，未登记的新模块会判为 `unclassified` 并使门禁失败。阈值按未舍入的 `covered/total` 比率判定，报告中的两位小数仅用于展示；例如 89.995% 即使四舍五入显示为 90.00%，仍会失败。gcov 子进程失败、报告读取失败或没有任何 `.gcda` 默认属于采集失败，门禁非零退出；只有显式 `--gcov-failure-policy warn`（或 `GCOV_FAILURE_POLICY=warn`）才保留旧的警告降级行为，且 JSON/Markdown 仍记录 `collection_failures`。W4 补测后的最终实测：总体 89.21%（13285/14892），核心 90.30%（6839/7574）、外围 88.08%（6446/7318）均通过，`coverage-gate` 退出码为 0。`contracts`、`qb_client`、`relocate`、`rules` 等模块仍有未覆盖的错误/边界分支，但聚合门禁已按原阈值通过；没有下调阈值、挪动模块分类或伪造报告。

最小运行：

```bash
./build/auto-qb tests/fixtures/minimal.yml --dry-run --once
```

`--once` 仅用于骨架冒烟：完成一次配置加载、qB 同步、规则打标和 state 落盘后退出。`--dry-run` 仍会读取 qB 但不会发送写请求。

测试说明：

- `config_validation`：与 Python 校验器逐条对齐的 12 个 fixture 用例（35 条错误），另含数值/曲线/HR 等边界矩阵、坏 YAML、空段清洗、HTTPS 配置加载与 `add_episode_tags` YAML 加载/校验。
- `config_error_matrix`：以聚合错误断言覆盖顶层/标量、qB、分组、HR、fuse、文件映射、relocate、通知、Web transfer、流量曲线、HR 检查、tracker/tag 引用、规则条件/动作/触发器等非法配置分支。
- `config_persistence`：覆盖深度合并、凭据与 URL userinfo 掩码恢复、旧值身份校验、备份、非法配置不覆盖旧文件、空路径/目录写入失败和原子写路径。
- `config_views`：覆盖 transfer/web/notify 等视图的默认值、类型转换、时长/整数解析、未知字段、路径映射、channel 兼容键和非法值。
- `contracts_coverage`：覆盖端口默认实现、HTTP/规则动作错误类型、时间/尺寸/速度/整数区间/时钟区间和状态属性解析原语。
- `golden_replay`：用本地假 qB HTTP 服务回放 `tests/golden/qB/` 的 `sync_full`、五份增量、files/trackers/info 与 `write_sequence`，校验真实 QbClient 解析、增量字段合并、detail 懒缓存/失效、无消费方时不做急切预取、WriteActions 写请求序列与 dry-run 零写语义；Golden JSON 解析返回值已显式处理，消除 `warn_unused_result`。
- `platform` / `state_ledger` / `qb_client` / `pipeline`：事件循环停止清队列与定时顺序、有界线程池拒绝/异常隔离、POSIX 0600/0700 原子写与失败清理、五片 state 的读写/manifest 一致性/迁移/坏文件拒绝、假 qB HTTP 失败与分批重试、增量同步新增/移除集合。
- `rules` / `runtime` / `assembly`：规则条件解析与去重/冷却/写失败短路、真实 WriteActions dry-run 语义、固定节拍与可注入时钟的主循环边界；另覆盖赋值比较、路径模式、手动限速判断、状态分组和 tracker 绑定变化触发的配置重建判断。`assembly` 仅验证各模块可默认构造、去重订阅、StageBoard 广播顺序与不崩溃（不代表事件接收或写副作用行为验收）。
- `relocate`：除真实迁移、回滚、清理、分组和幂等测试外，覆盖本地文件系统的目录/文件/符号链接探测、列表与空间查询、缺失源/目标已存在/父目录不可创建/空目录清理，以及禁用、空哈希、空目标等前置拦截。
- `tick_drift`：5000 种子内存回放 3 个 tick，断言最大漂移 <= 1000ms。
- `idle_rss`：Linux 上用 `getrusage` 断言空闲 RSS <= 15 MiB。
- `cli_smoke`：启动内置假 qB HTTP 服务并跑完整组合根最小闭环，覆盖 `--dry-run --once` 只同步不写、禁用规则零写请求和各类启动失败的非 0 退出码。
- `module_dependency_check`：调用 `cmake/check_dependencies.py` 检查 `#include "auto_qb/<module>/..."` 方向符合 `ARCHITECTURE.md`。

### engine-core 实现与覆盖

已完成同步/写入协议首小片：`contracts` 扩全 torrent/file/tracker 视图与写动作端口；`qb_client` 对齐 qB 5.x 请求形状（sync 使用 POST form `rid`、`deleteFiles` 使用 `True/False`）、增量 partial 字段合并、files/trackers 懒缓存+失效与 query 编码、`torrents_info`，以及 addTags/setCategory/stop/start/delete/setLocation 写入；`write_actions` 覆盖上述写动作与 dry-run/失败回执；`sync_pipeline` 不再无条件预取 detail，改由消费方按需拉取（QbClient 保留 `prefetch_details` 并发预热能力供显式调用）。`golden_replay` 已覆盖 qB 读/写夹具。随后补齐第二小片：`maintenance` 实现集数标签纯函数（视频扩展名过滤、目录剥离、第x集/SxxExx/EPxx/Exx 模式优先级、区间展开与上限 9999、非连续放弃、模板格式化）及新增种子回调（启用时才拉 files、已有 tag 幂等跳过、dry-run 透传、关闭时零拉取零写、详情失败隔离）；`tracker` 实现 tracker URL host 归一化（scheme/userinfo/端口/路径、IPv6 去方括号）与 exact-or-dot-boundary 域名匹配；`config_runtime` 新增 `add_episode_tags` 配置视图与解析（兼容 YAML 字符串布尔），并新增 `maintenance`、`tracker` 两个 CTest（Linux VM 共 15 项通过）。W4 已增强 C++ Golden 离线校验：manifest 哈希/大小、安全路径、JSON 可解析性、18 行 coverage 矩阵、5 个严格写请求、schema5 状态分片清单、分片重建与 `merged_state.json` 的逐项 JSON 差异；通用 JSON 比较支持键顺序无关、数组顺序敏感、浮点容差和显式精确路径归一化白名单，测试不会回写黄金文件。新增跨切面不变量用例覆盖保守默认、状态幂等/损坏不覆盖、分片路径逃逸、运行时异常与保存失败的 tick 语义、限速最严合并，以及空输入 no-op 与状态非法契约。覆盖率工具和 CTest 自测已接入。W4 收尾通过真实离线断言把核心覆盖率提升到 90.30%（6839/7574），外围为 88.08%（6446/7318），默认与覆盖率构建的 33 个 CTest 均通过，`coverage-gate` 退出码为 0；未通过降低阈值、挪动模块或伪造报告转绿。剩余覆盖缺口主要是异常系统调用、外部 HTTP/网络错误的部分深层路径、历史兼容分支和 Golden 尚未逐路由固化的产品输出字段对；`webui` 单测连续重复 30 次均通过，未复现此前偶发段错误，因此没有修改产品源码。

## 验收与发布状态

终测实测、阻塞与后续项见 [ACCEPTANCE.md](ACCEPTANCE.md) §2.2（2026-12-28，HEAD `cf0202c0`，windows-msvc Release，auto-qb 0.2.0，测试 qB 56590 v5.2.3，5000 个 metadata-only 合成种子）；本地 CTest 44/44 通过。性能计划批次 0–7 已跑完终测，本次 5000 种子：RSS 稳态中位 27.89 MiB（≤50 MiB、D22 43.2 MB 均 PASS）、`/api/state` p95 88.53 ms（PASS）、稳态 CPU 0.52%（PASS）；规则吞吐默认配置 10.23 任务/s（≥3.58 PASS、≤10 标称上限 FAIL）、包络配置 124.52 任务/s（≥200 FAIL）；tick 漂移最大 2018.24 ms（≤1000 FAIL）；10 种子空闲 RSS 15.37 MiB（≤15 FAIL），其余空闲项达标。

webui-parity 路由表面 S9 核验（2026-12-30，HEAD `867da0d69`）：金清单 98 条 method+path 全部接出注册面（原生模块 + 命令分发器 + 静态 SPA 兜底），无遗漏、无 404/405 遮蔽；显式诚实降级项（open-path、traffic_monitor 工具桥、claim、relaunch、relocate/批量写条件执行器）清单见 [ACCEPTANCE.md](ACCEPTANCE.md) §3.1，`cpp.verify` CTest 与 `webui_snapshot_fixtures` 冻结体比对全绿。剩余阻塞：§3.2 数据缺口与未装配桥接模块、Python↔C++ 并排 HTTP 差分夹具、`tests/real` C++ 接线与真机 Golden 全量差分、rollout 未做；`parse_int64` 丢符号位待裁决。性能项部分未达标且上述阻塞未闭合，`acceptance` 与 `rollout` 仍 blocked，本仓不构成整体验收通过。
