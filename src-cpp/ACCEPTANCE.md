# cpp-core-rewrite 验收与发布状态

日期：2027-01-01（CST）（初版 2026-12-28，仅覆盖 §2.2 终测；2026-12-30 的 webui-parity S9 与 2026-12-31 的 0646/0647/parity/e2e 回写并入 §3，对应 HEAD `84a21944c`；2027-01-01 leftovers Phase A–D 装配/边界与 e2e 39 passed 回写并入 §3，对应分支 `impl/cpp-webui-parity-leftovers` HEAD `0a2da165`；2027-01-01 Round2 B1–B8 回写并入 §3/§4，分支 `impl/cpp-webui-parity-leftovers-2` HEAD `6afd1d9c`）
基线提交（2026-12-28 终测）：`cf0202c01de399439b956aec8216a3af5f0d3824`（性能攻坚分支 `feat/cpp-acceptance-perf-b2`，终测时工作树干净、无未提交改动）；终测二进制为 `windows-msvc` 预设 `CMAKE_BUILD_TYPE=Release`，`src-cpp/build/windows-msvc/auto-qb.exe`（2,944,000 字节，mtime 2026-12-28 07:14:28），`--version` 输出 `auto-qb 0.2.0`。历史基线复测（2026-12-27，`98a3a8d22`）数字见 §2 / §2.1，不再覆写。
验收口径：计划 `memory-bank/plans/26-12-24-0523-plan-cpp-core-rewrite.html` §06（测试 qB 56589/56590 + 静态黄金夹具，不使用失修仿真端）；构建与运行环境口径见 `memory-bank/plans/26-12-25-2319-plan-cpp-build-pipeline.html`（单一 manifest、在线优先/同 baseline 离线回退、CMake 运行期 DLL 就近拷贝、本地与 CI 同源）。

## 1. 已实测项

| 验收项 | 方法/环境 | 实测结果 | 状态 |
|---|---|---|---|
| 静态黄金夹具 | Windows `.venv\Scripts\python.exe src-cpp\tools\verify_golden.py`；`cpp.verify` 内含 `verify_golden` 步骤 | 33 文件，30 哈希 + 3 豁免，覆盖矩阵、5 写动作序列、状态分片重建全部通过 | PASS |
| C++ 单元/集成/不变量测试（Windows） | `commands run cpp.verify -- --online`（VS 自带 CMake 4.3.1 / MSVC 19.52 / Ninja，`windows-msvc` preset） | 2026-12-26 记录：7 步全通过，CTest 33/33，含 `app_web`/`config_persistence`/`relocate`/`golden_replay`/`cli_smoke`/`tick_drift`/`idle_rss`。此后 S2–S9（路由/parity/tvshows 等）新增测试；2027-01-01 Round2 分支 `impl/cpp-webui-parity-leftovers-2` 实测 CTest 56/56、`webui_parity_strict` 0 条；Python test.full 最新以测试基线切片为准（`kb.baseline`） | PASS |
| C++ 单元/集成/不变量测试（Linux） | GitHub Actions `cpp-skeleton (GCC 13)` 与本地 Docker `auto-qb-cpp-linux-verify`：`VCPKG_ROOT=/tmp/vcpkg python3 tools/build/verify.py --preset linux-release --online --parallel 2` | 2026-12-26 记录：7 步全通过，CTest 33/33，build 126/126。2027-01-01 容器 GCC13 构建 133/133、CTest 54/55（唯一红 `perf_snapshot_publish` 性能面）；cpp e2e 39 passed（`linux_e2e.py --backend python|cpp`）；Linux CI tar 优先 GNU tar；`link_info` POSIX `is_link` 已修（`fe9a5e08`） | PASS（ctest 1 红为性能面） |
| 覆盖率门禁 | GitHub Actions `cpp-coverage` 与本地 Docker 同款 `coverage-gate` | core 90.16% ≥90%，peripheral 88.19% ≥80%，退出码 0（W4 历史证据 90.30%/88.08%/overall 89.21%） | PASS |
| 构建与 CI 环境指纹 | GitHub Actions run `51842035144` / `51843729725` 全量 10 job success；三份 `env.json` artifact（`cpp-env-GCC 13`/`cpp-env-MSVC 2022`/`cpp-env-coverage`） | 均为 `online / github`、baseline `989f0631`、vcpkg `2026-11-30`；14 个干净 `develop` 克隆快进到 `afd6e702` 且 `cpp.doctor` 全绿 | PASS |
| Windows 运行期 DLL | 零 PATH 直跑 `auto-qb.exe --version`；CMake `POST_BUILD` 就近拷贝 `AUTO_QB_RUNTIME_DLL_DIR` 中 DLL | 输出 `auto-qb 0.2.0`，`spdlog.dll`/`brotlidec.dll` 缺失弹窗消除 | PASS |
| 测试 qB 可用性 | Windows `qbt_instance.py --port 56590 status` | v5.2.3，PID 15948，`C:\Programs\qBittorrent-testing2\qbittorrent.exe`，0 种子，firewalled | 可连接 |
| 测试 qB 56589 | Windows `qbt_instance.py --port 56589 status` | 未监听（DOWN；2026-12-25 与 2026-12-27 批次 0 记录；2026-12-27 复测一时在监听，之后未复测） | 2026-12-25 本表实测时未启动；2026-12-27 批次 0 复测时也未启动，复测用的是 56590；2026-12-27 复测一时 56589 与 56590 均在监听，复测一用的是 56590 |

## 2. 真实 qB 验收矩阵（批次 0 rebaseline 复测，多项未达门槛）

下表性能数字为 **批次 0 rebaseline 复测**（2026-12-27）：`src-cpp/tools/acceptance/run.py --env src-cpp/build/windows-msvc/env.json --seeds 5000 --port 56590`，Windows 原生 `auto-qb.exe`（`windows-msvc` 预设 **Release**，基线提交 `98a3a8d22` + 工作树批次 0 改动）在测试 qB 56590（v5.2.3）上用 5000 个 metadata-only 合成种子实测；原始报告 `src-cpp/results/acceptance/report_5000.json`（gitignored）。旧表（`cb360782` 时代）的 455.28 ms p95 等数字已被本轮复测取代。

| 指标 | 计划门槛 | 本轮结果（批次 0 复测） | 状态 |
|---|---|---|---|
| 10 种子空闲 RSS | ≤15MB | 中位 12.70MiB，峰值 15.93MiB；20 次 `/api/state` 轮询后 12.96MiB | PASS |
| 10 种子启动到 Web 可交互 | ≤3s | 0.526s（10 种子同步 0.016s） | PASS |
| 10 种子 `/api/state` p95 | ≤200ms | 16.29ms（p50 15.54ms，20 次轮询；RSS 50 次采样） | PASS |
| 10 种子稳态空闲 CPU | ≤1% | 0.47%（单核百分比） | PASS |
| 5000 种子内存 RSS | ≤50MB，且 ≤Python 实测 40% | 稳态中位 80.39MiB，峰值 205.57MiB；30 次 `/api/state` 请求后 172.18MiB | FAIL |
| 5000 种子启动到 Web 可交互 | ≤3s | 0.654s（首次响应）；同步完成于启动后 0.651s | PASS |
| 5000 种子 `/api/state` p95 | ≤200ms | 92.36ms（p50 66.30ms，30 次串行请求） | PASS |
| 5000 种子稳态 CPU | ≤1% | 3.76%（`main_tick=2S`/`sync_interval=2S`，采样窗口内不并发轮询） | FAIL |
| 规则吞吐（包络配置） | ≥200 任务/s | `main_tick=1S`、`sync_interval=1S`、`max_tasks_per_tick=500`：60.97s 完成 874 个新标签，按总时长 14.33 任务/s、活跃窗口 60.10s 约 14.54 任务/s；60s 窗口内未完成 5000 | FAIL |
| 规则吞吐（默认配置，D1 双阈值） | ≥3.58 且 ≤10 任务/s | `main_tick=2S`、`sync_interval=2S`、`max_tasks_per_tick=20`：60.93s 完成 879 个新标签，按总时长 14.43 任务/s、活跃窗口 14.64 任务/s（下界 PASS、上界 FAIL：预算未被消费，超出标称上限 10） | FAIL |
| 稳态 tick 漂移 | ≤1s | 验收脚本已接入真机测量：本轮 `report_5000.json` 的 intervals=0 由批次 0 当时的 `/api/state?rid=-1` rid 轮询测得（评审 r2 后改为「吞吐窗口之后 20s、轮询 `/api/status` 的 `search_rev`」，尚未真机复测）；max_drift_ms=null → **NOT_MEASURED**。`search_rev`=sync.rid 是「主 tick 采到 qB 数据变化」的代理指标，不是主循环 tick 计数；归因「规则泵内联处理占满主循环、窗口内 rid 未前进」为推断，待 C1 后验证。CTest `tick_drift` 5000 种子内存回放 3 tick 通过（max_drift 1.83ms，旧记录）。待批次 3（C1）后复测 | 未测到（部分验证） |
| `tests/real` 真机冒烟 | 对 C++ 二进制跑一轮 | 2027-01-01 接线完成：`REAL_BACKEND=cpp`（`tests/real/lib/app.py`，缺省 python 零变化）。2027-01-02 冒烟轮（环境2，`auto-qb.exe` 5,771,776 字节，mtime 2027-01-02 01:01，HEAD `3b060a64`）：RM01 全片 —— RM01-01 PASS；RM01-02/03/04/05/06/07 FAIL（全是产品侧缺口：单实例锁缺失 / 无优雅退出通路 / 无 `--export-yaml` / 日志措辞差异 / 托盘无 `ui.port` 对应 RM01-09 的 SKIP）；RM01-08 假绿（用例进程内直调 Python autostart 模块，对 cpp 记 N/A）。RM02-01/03/04 首轮"全绿"是 Python 证据（rm02 本地 start 副本硬编码 python，评审 r1 major 抓出）；接线修复（薄壳 `check_target=False` 复用 `app.start`）后 cpp 复跑：RM02-01/03 FAIL 于日志锚（「启动 qB 管理器」等启动行 C++ 无对应输出），RM02-04 FAIL 于**同步线节拍 2.0s ≠ 配置 sync_interval 1.5S**（C++ 同步线跟随 main_tick=2S，子 tick 间隔未生效 —— 新产品发现；web 就绪与经代理连 qB 均正常）。以上产品缺口入池 `27-01-02-0219`。判绿条件 = 0219 闭合后重跑 RM01 全片 + RM02-01/03/04 | 已跑（产品缺口阻塞判绿） |
| 黄金夹具全量差分（C++ 产品对静态夹具） | 全量差分 | 静态校验通过 + `golden_replay` 假 qB 回放通过；真机产品差分未跑：`golden_capture.py` 的 `state/` 终态分片夹具依赖 graceful stop 后 `state.save()` 落盘，而 C++ 无优雅退出通路（`27-01-02-0219`），capture 的 C++ 启动路径与停机通道接线被此前置阻塞 | 部分验证（blocked，前置 0219） |

口径说明：

- 10 种子与 5000 种子阶段使用 `grouping.enabled=false`、`notify.enabled=false`、`sync_interval=2S`、`main_tick=2S`；RSS/CPU 在无并发 `/api/state` 轮询的窗口内采样，p95 在采样结束后串行请求 30 次。`/api/state?rid=-1` 在 5000 种子时响应约 6MB，轮询会推高 Windows 工作集，故同时记录了轮询后 RSS。
- 与旧表相比：新的构建流程二进制上 `/api/state` p95 由 455.28ms 复测为 92.36ms（已低于 200ms 门槛；本批未改性能实现，只加了 `Server-Timing` 诊断头），p50 66.30ms；RSS（80.39MiB）、稳态 CPU（3.76%）与规则吞吐（包络 14.33 任务/s；默认配置 14.43 任务/s 超出标称上限 10）仍未达门槛。
- 规则吞吐双口径（D1）：包络配置沿用旧表写法（`main_tick=1S`、`sync_interval=1S`、`max_tasks_per_tick=500`，门槛 ≥200 任务/s）；默认配置档（`main_tick=2S`、`max_tasks_per_tick=20`）门槛为同机 Python 基线 3.58 任务/s 至标称上限 10 任务/s。当前实现未消费 `max_tasks_per_tick`，默认配置实测 14.43 任务/s 超过上限，故上界 FAIL。
- `Server-Timing`（D3，仅诊断）：`/api/state` 未命中时返回本次生成耗时 `state;dur=<毫秒三位小数>`，命中缓存与 304 返回 `state;dur=0.000`（`test_webui` 有用例）。
- tick 漂移真机测量：批 0 已把测量接入验收脚本（`measure_tick_drift`，D5），但本轮 `sync.rid()` 在 20s 窗口内未变化（规则泵内联循环占满主循环，qB sync 不再推进），得到 intervals=0 → NOT_MEASURED，如实记录为缺口，待 C1 队列落地后随批次 7 复测。
- 批次 0 ② 七条仓库内性能探针已落地：`src-cpp/tests/unit/test_perf_probes.cpp`（`snapshot_publish` / `rule_pump_idle` / `rule_single_task` / `record_snapshot_size` / `state_body_serialize` / `state_miss_e2e` / `full_sync_parse_extract`，`--probe <name>`，只在 Release 预设且非覆盖构建注册进默认 CTest，失败打印实测值与预算）。起步预算按探针表，其中 `state_body_serialize` 本机实测约 226ms（构建行 142 + 组装/脱敏/dump 84），按「起步预算 ≥ 当前实测 3 倍」取 700ms（探针表原写的 400ms 对应 91.28ms 微基准）。③ 冻结夹具已落地：`src-cpp/tools/webui_snapshot_fixtures.py`（`--mode capture|check`）+ `src-cpp/tests/fixtures/webui_snapshots/`（empty / mixed 两场景，共 32 条：`/api/state` 全量与 group/torrent/show 视图、rid=1 未变化形状、8 个 `state_snapshot()` GET 路由及 `q`/`limit`/`exclude_auto` 查询样本；`status.version` 归一为 `<VERSION>`、ETag 按归一正文 FNV-1a 重算），CTest `webui_snapshot_fixtures` 做逐字节比对（cpp.verify 41/41 绿）。
- 诊断中撞见的计划外缺陷（已修，issue `26-12-29-0022` 状态 Done）：`state_protocol.cpp` 的 `parse_int64` 曾跳过符号位（`first = text.data() + begin`），`rid=-1` 被解析为 `1`——当 revision 恰为 1 时 `/api/state?rid=-1` 返回 `updated:false, full:false` 的 482 字节响应而非全量；现实现保留 `-` 符号并做 INT64_MIN 范围检查（另吸收 `+` 前缀），已补用例；夹具的全量样本仍沿用既有的 `rid=0` 约定，不需重采。
- 构建流程摩擦已闭合（2026-12-26）：`openssl` 移入可选 `https` feature，`test_golden_replay.cpp` 复用 `auto_qb_hr` 目标的 `auto_qb::hr::sha256_hex`，不再依赖 `openssl/evp.h`；CMake `POST_BUILD` 就近拷贝运行期 DLL。Windows MSVC 2022 与 Linux GCC 13 的 CTest 33/33、覆盖率门与 GitHub Actions 双端已全绿。

本轮为产出 Windows 二进制修复了 5 处 MSVC/Windows/qB 兼容问题并已在提交 `a019c279e` 评审提交：`tray_win32.cpp` 头文件顺序与 `IDI_APPLICATION` 宽字符宏、`CMakeLists.txt` 的 `NOMINMAX`、`parse_core.cpp` 的 `<functional>` 与递归 lambda 赋值顺序、`test_platform.cpp` 的路径字符串参数、`qb_client.cpp` 对 qB 本机免鉴权登录（仅凭据均为空且 204 空 body）的适配与边界单测。

### 2.1 复测一（批次 2 state-body，2026-12-27）

口径：计划 `26-12-26-0713` §04 批次 2 的「复测一」。二进制为 `windows-msvc` 预设 Release（`src-cpp/build/windows-msvc/auto-qb.exe`，`--version` 输出 `auto-qb 0.2.0`），提交 `73c2765c9` 加工作树里未提交的批次 2 改动（B1 直接写出器、B2 共享正文与按需 gzip 与按字节封顶缓存、simdjson 5.5.0 接线）。命令 `src-cpp/tools/acceptance/run.py --env src-cpp/build/windows-msvc/env.json --seeds 5000 --port 56590`，测试 qB 56590（v5.2.3，firewalled），5000 个 metadata-only 合成种子（`real-fake`）。原始报告 `src-cpp/results/acceptance/report_5000.json`（gitignored；`generated_at` 2026-12-26T23:46:20Z，errors 为空，收尾删净 5000 个种子）。

这一轮量到的是批次 1 与批次 2 的合计效果：批次 1（store）按计划没有安排真机复测，所以相对批次 0 的变化拆不开两批各自的贡献。批次 2 单独的仓内证据是探针 `state_body_serialize`（约 226ms 降到 4.6 到 6.1ms）和 `state_miss_e2e`（合成模型上未命中路径的服务端耗时 147.6ms 降到 40 到 53ms）。

| 指标 | 计划门槛 | 批次 0 复测 | 复测一（批次 1+2） | 状态 |
|---|---|---|---|---|
| 10 种子空闲 RSS | ≤15MB | 中位 12.70MiB，峰值 15.93MiB；20 次 `/api/state` 轮询后 12.96MiB | 中位 12.04MiB，峰值 15.20MiB；20 次轮询后 12.26MiB | PASS |
| 10 种子启动到 Web 可交互 | ≤3s | 0.526s | 0.530s | PASS |
| 10 种子 `/api/state` p95 | ≤200ms | 16.29ms（p50 15.54ms） | 20.60ms（p50 18.18ms） | PASS |
| 10 种子稳态空闲 CPU | ≤1% | 0.47% | 0.31% | PASS |
| 5000 种子内存 RSS | ≤50MB，且 ≤Python 实测 40% | 稳态中位 80.39MiB，峰值 205.57MiB；30 次 `/api/state` 请求后 172.18MiB | 稳态中位 26.14MiB，峰值 117.06MiB；30 次 `/api/state` 轮询后 88.05MiB | PASS（40% 子句：26.14MiB 约 27.4MB，低于 43.2MB；终测以批次 7 为准） |
| 5000 种子启动到 Web 可交互 | ≤3s | 0.654s（同步完成于启动后 0.651s） | 0.643s（5000 条同步完成于启动后 0.610s） | PASS |
| 5000 种子 `/api/state` p95 | ≤200ms | 92.36ms（p50 66.30ms） | 82.14ms（p50 58.55ms，30 次串行请求） | PASS |
| 5000 种子稳态 CPU | ≤1% | 3.76% | 0.65% | PASS |
| 规则吞吐（包络配置） | ≥200 任务/s | 14.33 任务/s（活跃窗口约 14.54） | 38.72 任务/s（活跃窗口 60.04s 约 39.28；60s 内完成 2358/5000） | FAIL |
| 规则吞吐（默认配置，D1 双阈值） | ≥3.58 且 ≤10 任务/s | 14.43 任务/s | 38.85 任务/s（活跃窗口 59.81s 约 39.41；完成 2357/5000） | FAIL（下界 PASS，上界 FAIL） |
| 稳态 tick 漂移 | ≤1s | NOT_MEASURED（intervals=0） | NOT_MEASURED：20s 窗口内 `search_rev` 无变化，intervals=0，`max_drift_ms=null` | 未测到（待批次 3） |

复测一说明：

- 轮询后的 RSS（本批重点盯的项目）：30 次 `/api/state?rid=-1` 后 88.05MiB，是稳态中位的 3.4 倍（批次 0 为 172.18MiB）。本批没有逐项归因。按代码推断（未实测拆分），主要持有者是增量跟踪器在批次 5 之前仍保存全部行的整份 DOM，以及未命中那次 `state_snapshot()` 建出的行 DOM；正文缓存本身按字节封顶 32MiB（raw 与 gzip 缓冲区的 capacity 合计）。
- p95 的 30 次请求里只有第一次未命中，其余命中缓存，所以 82.14ms 主要是命中路径加客户端解析传输；真机上没有单独量未命中那一次的服务端耗时。
- 中位 RSS、稳态 CPU 与规则吞吐相对批次 0 的改善来自批次 1 的记录瘦身与写时复制，本批不碰规则泵。默认配置仍超出标称上限 10 任务/s（每 tick 预算未被消费），包络配置仍远低于 200 任务/s，待批次 3、4。
- tick 漂移与批次 0 一样没有测到。
- 环境记录：本轮第一次尝试在造种子阶段中止，已加入 4433 个种子后 qB 的单次 HTTP 调用超过客户端 15s 超时（`TimeoutError('timed out')`，5000 种子档四项 NOT_MEASURED，脚本收尾删净这 4433 个种子）；实例随后恢复正常（版本查询 7ms），第二次尝试完整跑完。两次之间没有改代码，二进制相同。

截至复测一：5000 种子 RSS 中位、`/api/state` p95、稳态 CPU 三项达到门槛；规则吞吐（包络 ≥200 与默认配置上界 ≤10）未达；tick 漂移未测到。`acceptance` 仍为 blocked。

阻塞/未通过结论（2026-12-31 更新；批次 2 复测一当时的历史数字见本节上表与 §2.1）：2026-12-28 终测（§2.2）中 5000 种子 RSS 中位 27.89 MiB、`/api/state` p95 88.53 ms、稳态 CPU 0.52%、启动到可交互 0.709 s 已达门槛；仍未达标 4 项——10 种子空闲 RSS 15.37 MiB（> 15 MiB）、包络配置规则吞吐 124.52 任务/s（< 200）、默认配置 10.23 任务/s（> 10 标称上限，下界 ≥3.58 PASS）、稳态 tick 漂移 max 2018.24 ms（> 1000 ms）。性能攻坚计划 `26-12-26-0713` 的批次 0–7 已全部完成且子计划标 Done（批次 1/2 见 §2.1；批次 3 rule-queue、4 batch-write、5 state-slim、6 simdjson、7 终测均已落地），但这 4 项 FAIL 尚无承接计划或入池 issue 负责修复与复测（2027-01-01 偏差审计补记：4 项 FAIL 已入池 `memory-bank/issues/27-01-01-1750-perf-cpp-acceptance-perf-throughput-unmet.html` 与 `27-01-01-1750-perf-cpp-acceptance-perf-rss-tick-drift-unmet.html`；tests/real 接线与真机 Golden 差分入池 `27-01-01-1750-test-cpp-acceptance-real-smoke-golden-diff-missing.html`；engine-core 域级缺口与架构守卫另见同前缀 5 条 issue）。`tests/real` 真机冒烟（无 C++ 二进制接线）与真机 Golden 全量差分仍未完成；webui 路由面已按金清单全部接出（见 §3），剩余 §3.1 显式降级项与 §3.2 数据缺口未闭合。因此 `acceptance` 仍为 blocked，`rollout` 不能启动。

### 2.2 终测（批次 7，2026-12-28）

口径：性能计划 `26-12-26-0713` §04 批次 7 的终测（D20 顺序末轮）。命令 `.venv\Scripts\python.exe src-cpp\tools\acceptance\run.py --env src-cpp/build/windows-msvc/env.json --seeds 5000 --port 56590`；二进制 `windows-msvc` 预设 Release，auto-qb 0.2.0，提交 `cf0202c0`（工作树干净）；测试 qB 56590 v5.2.3（firewalled），5000 个 metadata-only 合成种子。原始报告 `src-cpp/results/acceptance/report_5000.json`（gitignored）：`generated_at` 2026-12-27T23:57:23+00:00（CST 2026-12-28 07:57），`errors` 为空，收尾删净 5000 个种子（清理 1 个临时目录根，`cleanup_error` 为空）；qB 为本轮手动拉起，脚本未自动关停。

门槛口径（主计划 §01 + 性能计划 D1/D2/D22）：5000 种子 RSS ≤50 MiB 且 ≤43.2 MB（D22：主计划 Python 满载基线 108.0 MB ×40%；`BASELINE-5000.md` 166.5 MiB×40%=66.6 MiB 仅参考）；`/api/state` p95 ≤200 ms；稳态 CPU ≤1%（单核折算）；规则吞吐默认配置 ≥3.58 且 ≤10 任务/s、包络配置 ≥200 任务/s；10 种子空闲 RSS ≤15 MiB；启动到可交互 ≤3 s；稳态 tick 漂移 ≤1 s。状态列按报告 `thresholds` 逐项如实填。

| 指标 | 计划门槛 | 终测结果（批次 7，2026-12-28） | 状态 |
|---|---|---|---|
| 10 种子空闲 RSS | ≤15 MiB | 中位 15.37 MiB，峰值 18.42 MiB；20 次 `/api/state` 轮询前 15.37、轮询后 15.63 MiB（50 次采样） | FAIL（15.37 > 15） |
| 10 种子启动到可交互 | ≤3 s | 0.550 s（10 种子同步 0.015 s） | PASS |
| 10 种子 `/api/state` p95 | ≤200 ms | 16.24 ms（p50 15.42 ms，20 次轮询） | PASS |
| 10 种子稳态空闲 CPU | ≤1% | 0.0%（单核百分比） | PASS |
| 5000 种子内存 RSS | ≤50 MiB 且 ≤43.2 MB（D22） | 稳态中位 27.89 MiB（≈29.2 MB），峰值 97.70 MiB；30 次轮询前 27.89、轮询后 61.06 MiB（60 次采样） | PASS（≤50 MiB、≤43.2 MB 均满足） |
| 5000 种子启动到可交互 | ≤3 s | 0.709 s（5000 条同步完成于启动后 0.234 s） | PASS |
| 5000 种子 `/api/state` p95 | ≤200 ms | 88.53 ms（p50 63.39 ms，30 次串行请求） | PASS |
| 5000 种子稳态 CPU | ≤1% | 0.52%（采样窗口内不并发轮询） | PASS |
| 规则吞吐（包络配置，D1） | ≥200 任务/s | `main_tick=1S`、`sync_interval=1S`、`max_tasks_per_tick=500`：40.156 s 完成 5000 个标签，保守 124.52 任务/s；活跃窗口 38.777 s，活跃 128.94 任务/s（首标签 1.379 s、末标签 40.156 s） | FAIL（124.52 < 200） |
| 规则吞吐（默认配置，D1 双阈值） | ≥3.58 且 ≤10 任务/s | `main_tick=2S`、`sync_interval=2S`、`max_tasks_per_tick=20`：60.583 s 窗口内完成 620 个标签（未跑到 5000 全量），保守 10.23 任务/s；活跃窗口 59.613 s，活跃 10.40 任务/s（首标签 0.476 s、末标签 60.089 s） | FAIL（下界 ≥3.58 PASS；上界 ≤10 FAIL：10.23 超标称上限） |
| 稳态 tick 漂移 | ≤1 s | 已测到：period 2000.0 ms，intervals 7，max_drift 2018.24 ms，median 648.36 ms；tail intervals [1351.64, 4018.24, 2120.09, 1876.06, 4014.01, 4008.01, 1851.01] ms | FAIL（2018.24 > 1000） |

终测说明：

- 与批次 0 复测 / 复测一对比（5000 种子 RSS 中位，MiB）：80.39 → 26.14 → 27.89；轮询后 RSS：172.18 → 88.05 → 61.06（持续下降）；`/api/state` p95（ms）：92.36 → 82.14 → 88.53；稳态 CPU（%）：3.76 → 0.65 → 0.52；包络吞吐（任务/s）：14.33 → 38.72 → 124.52；默认吞吐（任务/s）：14.43 → 38.85 → 10.23。终测 RSS 中位略高于复测一，仍在门槛内；包络吞吐较前两轮大幅提升但未达 200，默认配置仍略超 10 标称上限。
- 轮询后 RSS：30 次 `/api/state` 后 61.06 MiB，是稳态中位 27.89 MiB 的约 2.19 倍（批次 0 为 2.14 倍、复测一为 3.37 倍）；Windows 工作集被全量响应轮询推高，未逐项归因。
- tick 漂移：本轮已测到（intervals=7，复测一与批次 0 均为 intervals=0、NOT_MEASURED），但最大漂移 2018.24 ms 超过 1 s 门槛；tail 多个 interval 落在 1.85–4.02 s，未拆出是主 tick 延迟还是规则泵占用。
- 偏离记录（D20）：性能计划要求批次 2 后、批次 4 后、批次 7 终测三次真机复测；复测二（批次 4 后）未单独执行，批次 4（C2 批量写）、5（状态瘦身）、6（simdjson 解析）的效果由本次终测一并覆盖，未拆出各批独立贡献。
- 仍未闭合：`state_protocol.cpp` 的 `parse_int64` 丢符号位已在 issue `26-12-29-0022` 修复（Done）；`tests/real` 真机冒烟（缺 C++ 二进制接线）与真机 Golden 全量差分仍未做（截至批次 7 终测 2026-12-28；此后接线与首轮冒烟已完成，见 §2 与 §4，待 0219 闭合后判绿）；webui-parity 路由面已全部接出，剩余 §3.1 显式降级项与 §3.2 数据缺口（见 §3）。本次仅为 5000 种子性能项终测，4 项性能未达标且上述阻塞未闭合，`acceptance` 与 `rollout` 仍为 blocked，不构成整体验收通过。

## 3. webui-parity 路由表面核验（S9，2026-12-30，HEAD `867da0d69`）

金清单为 `tests/unit/test_web_route_manifest.py` 的 `_GOLDEN_ROUTES`（98 条 method+path）。S9 逐条核对 C++ 注册面：原生 `module.cpp` 路由 32 条、命令分发器（`apps/auto_qb/web_routes*.cpp`）扩展路由 65 条、静态 SPA 兜底 1 条；**无遗漏路由**，未知 API 路径回 JSON 404、方法不匹配回 405 + `Allow`，未见 404/405 遮蔽。此前 S1 阶段的 501 占位桩（`write_route_not_implemented`）已由 S3–S8b 的处理器接出，不再作为未实现路由的回退。

### 3.1 显式诚实降级项（接缝已落；仅无生产者/无可用执行器时按契约回 501/502/409，不伪造成功）

| 路由 | 状态码 / 错误码 | 理由 |
|---|---|---|
| `POST /api/open-path` | 501 `open_path_unsupported`（仅无打开器 / `--once` 无会话） | 本地打开已接生产端口 `LocalOpenPathPort`（Win `ShellExecuteW` / POSIX `xdg-open`·`open`，B4 `f655e9e9`）；命令通道去 501，终态投影 `CommandQueue`，失败不伪造成功。边界：Windows 文件管理器「在资源管理器中选中」高亮未复刻；POSIX 打开器退出码不入回执。 |
| `PUT /api/traffic/monitor/config`、`POST /autostart`、`/shutdown`、`/collector`、`/import` | 502 `tool_unreachable`（仅工具桥不可达） | gtm 工具桥 `tool_call` 已装配（指针发现 + 回环严格字面量解析 + token 控制字符闸 + 5s 超时 + Bearer 转发 + 5 端点映射，S4 `8e1877df`；B5 `cacc9342` 删除 env 覆盖生产可见性分支，出站响应体 1 MiB 上限超限回 502）；生产经桥转发外部 GTM 工具，工具不可达回 502。边界：指针数据根仅 Windows；真实 GTM 生产者进程与订阅线程仍在 Python。 |
| `POST /api/traffic/monitor/relaunch` | 409 `relaunch_conflict` | `LocalTrafficAgentPort` 已挂（B5 `cacc9342`，desired 纯函数双 provider；alive 诚实 false，因 C++ 无 gtm 订阅线程）；冲突守卫先行回 409，不伪造拉起成功。 |

**transfer 两条路由已装配（非未装配降级）**：生产组合根 `app.cpp:1853` 无条件构造 `TransferModule`，适配器工厂按目标类型选 `QbTransferTargetAdapter`（真实 qB `add_torrent_file`，`app.cpp:468-533`）或 `UnsupportedTransferTargetAdapter`（`type=tr`），`app.cpp:2093` 注入 `deps.transfer`。`POST /api/transfer/run`、`/api/transfer/test` 在生产根走真实链路：目标不存在/未启用/探测失败回 400 `transfer_target_unavailable`，批次执行失败回 502 `transfer_batch_failed`；501 `transfer_unavailable` 仅在 `deps.transfer` 为空时触发（`web_routes_transfer.cpp:127-128`，仅测试置空依赖路径，见 `test_web_routes_transfer.cpp:440-447`），生产根不触发。

**已装配、旧条件性 501 已拆除（非未装配降级）**：

- 批量 `recheck` / `skip-check`、单种子 `skip-check` 经真实 QbOpsPort 适配器（S1 `700a9d58`）；relocate 链 `precheck` / `precheck-add` / `cancel` / `history/clear` 与 relocate 执行经真实 `RelocateModule` 装配（S2 `92768425`）。旧 `bulk_recheck_unwired` / `bulk_skip_check_unwired` / `relocate_execution_unwired` / `skip_check_execution_unwired` / `relocate_precheck_unwired` / `relocate_precheck_add_unwired` / `relocate_cancel_unwired` / `relocate_clear_history_unwired` 501 已从代码拆除。
- B2（`eac4917f`）已闭合：`inactive_seeding_time_limit` / `share_limit_action` / `share_limits_mode` 源字段接通；写动作走 writes 端口化（失败回 502）；`request_recheck` / `release_recheck`；OpsState 落 ledger；snapshot 预算 1400。
- B2b（`b2cdc055`）已闭合：bulk skip 终态聚合端到端（bulk↔cmd tracker → `/api/cmd/{id}` 聚合回执，部分失败 502 `skip_partial_failed`）；bulk `add_tags` / `remove_tags` / `set_category` / limits / location 经 `WriteActionsPort`（失败 502）。残留：`delete` 批量动作仍直连 qB；同步批量动作未逐 hash 拆计数。
- B3a/B3b/B3c relocate 已闭合：状态接 ledger（`relocate_state` 分片、序列化/逐型守卫 parse、切片回滚，`959b3941`）；precheck-add 真实落点探测（作用域命中 / alias 链接识别含 Win junction 与 POSIX 硬链 / actual_path 镜像 / volume_free 真实卷空间，`4bcd98e9`）；dir_alias / file_links 建链（Win 真 junction 重解析点，幂等孤儿入账，失败零成本回滚，`setLocation` 失败清 alias_paths，`20beace5`）；TransferPort / OpsPort 无 producer 时保 fs 回退；`move_failed` 路由 502 注入；bencode 编码器 + fastresume 改写接 execute（setLocation 后 retarget 记 `job.fastresume`，`6afd1d9c`）；`finalize_pending` 保守停滞判据（体积双采样 5s 节流 / moving 豁免 / dry-run 闸 / 失败回滚）。残留：relocate foreign 旧种探测未做；fastresume 相对形态键解析、混合/v2 按 infohash 兜底未做。

### 3.2 残留缺口（非路由缺失）

- 数据缺口（本批已闭合，2027-01-01 B7 `d7972bf3` 复核）：qB `server_state` 与实时上传/下载速度、备用限速 `alt_on`/`alt_current` 已取 qB API 真实字段（旧文档恒空/null 为过期记录）；relocate `alias_count` 已改真实值。`/api/state` 列表行已按 issue 1038 补齐 Python 视图行载荷（`dlspeed`/`upspeed`、`infohash_v1`/`infohash_v2`、新 sync 字段、`kind`/`error_reason`/`site`/`site_alert`/`occ_key`、分组聚合 `groups` 与 `singles`，以及顶层键与 `status` 归位），`/api/status` 仅回共享段（`paused` 为全局暂停开关布尔）；`server`/`totals` 归 `/api/state` 的 `status` 段保留，不在 `/api/status` 顶层。`/api/stats` 的 `paused` 口径（2027-01-02 闭合，issue `27-01-02-2018-bug-cpp-stats-paused-seed-count-parity`）：Python `/api/stats` 默认只回 `{server}`，C++ 默认响应已如此；`?detail=1` 内部观测扩展中 `paused` 改为与 `/api/status` 同源归一的全局暂停开关布尔（C++ 无全局暂停开关时恒 false），暂停种子计数改名 `paused_torrents`，并在跨端契约门禁固定默认形状只含 `server`。
- 本批已接通读侧（leftovers Phase B/C）：tracker 健康消息读侧（`error_reason` 的 `ERROR` 原文与 `site_alert` 的 `tracker_error`，trackers_cache 单飞 + 30s 负缓存，`301db3c9`）；组/单例 `members` 对外投影改行 hash（内部 store 查找仍按记录 id，`301db3c9`）；relocate 读侧标注投影（`job_for_hash` 按值查找/相位映射/缺字段诚实落空/`origin=unknown`，`60044bd8`）；分类/标签定义按需拉取 + 2s TTL 惰性缓存 + 定义写命令失效（`60044bd8`）；搜索生产文件索引（`search_files_for_hash` seam + `ShowsFilesCache` 单飞 + 每请求预算 16，`fa2f9435`）；typed 差分快路径死代码已拆除（`state_protocol` 去 `ingest_typed`/`diff_typed`/typed 字段表，`apply` 去 rows 参，`fa2f9435`）；HR 自动标签执行链（maintenance `add_hr_tag_or_category` 四段门禁/基准回落/satisfied·HR 两臂走 add_tags/set_category/模板展开/dry-run 零写/幂等，app 喂现读配置 verdict provider，`83626044`；定时泵 MaintenancePump 由 B6 `06fc88b8` 补；边界：StageBoard 订阅未接）。
- 仍未闭合的数据缺口：种子详情 `files[].file_map` 真实 GroupKey 未透传（Web 投影 GroupKey 以 `save_path`+相对路径+名称近似 Python file_map）；`site_provisional` 代际标志恒 false；relocate foreign notified 账未记（别名/建链/落点探测已闭合，见 §3.1）；GTM/caliber 真实生产者未接（`gtm_anomaly` 可选键形状已按 Python 对齐）。`shows` 名称侧 TV 解析与剧-季-集聚合已落地（commit `f8f4b9aa4`，`tvshows` 纯解析模块 + app 读模型投影层）；原列「后续 0646 批次补齐」的四项已于 2026-12-31 完成（commit `5638794b4`/`0f960aff5`，issue 26-12-31-0646/0910/0929 均 Done）：文件清单兜底 `refine_with_files`（`files_for_hash` 按需从 qB 拉取并缓存）、全量 NFKC（自包含生成表）、组前缀括号错配语义、HR 本地判定/计数聚合。HR 站点侧判定链接通后，成员行/详情/`/api/search` 均输出完整 21 个 `hr_*` 字段（站点 `hr_check` 四行判定/双 hash 合并/安全档位、`hr_tag*`/`hr_category*` 模板替换、缺证据回退本地；`/api/search` 与 `/api/state`/详情同源）；文件兜底未覆盖/空清单已按 pending 处理（保持名称侧分类，内部记录 pending、不进 HTTP 形状，负缓存 60s TTL 后重试），成功/失败/空清单条目均 60s TTL 过期重拉，不再进程内永久驻留。C++ typed 路径无 search-index 重建命令，pending 仅作内部标记，对齐 Python 服务端内部标志口径。
- 差分夹具：Python↔C++ 并排 HTTP 采集差分由 `src-cpp/tools/webui_snapshot_fixtures.py --mode parity` 独立入口承担（双端各跑一轮 FakeQb 采集、离线结构化差分；已知契约差异登记 `src-cpp/tools/webui_parity_allowlist.json`，`--strict` 不豁免，未登记差异退出码非 0）；strict 差分已归零（Phase A `0c9b210c`：48 条清零、allowlist 清空、`webui_parity_strict` 进 CTest 默认面与 CI cpp-skeleton），实时双端采集仍**不进 CTest 默认面**，留待 §3.2 数据缺口归零后接入（启动时序差已随 issue 0647 修复）。默认面自动化 = `webui_snapshot_fixtures`（C++ 冻结体 34 捕获、0 失败）对捕获响应执行 B1/B3/B5/B8/B9 跨端契约断言（`check_contract`，形状权威取 Python 产品，B5 脱敏判定复用 `src/auto_qb/webui/redaction.py` 权威规则并禁止回显明文凭据；`capture` 写盘前同样过门禁），`tests/unit/test_webui_parity_tool.py` 同步守卫冻结夹具与 `check_mode` 接线（issue 26-12-30-1949 已修，重捕夹具亦无法放过契约回归）+ `golden_replay`（33 个黄金文件离线校验绿）。
- parity 归类小结（2026-12-31 复核，commit `f8f4b9aa4`）：B1/B3/B8/B9 为 C++ bug，已修并从 allowlist 删除；B7 随 `f8f4b9aa4` 的 `tvshows` 模块 + shows 聚合对齐，已从 allowlist 删除；B2/B6/B10 为良性差异记录保留豁免；B4 为 Python bug（未归一 qB 原始 `savePath`），入池 `memory-bank/issues/26-12-30-1949-bug-webui-categories-raw-savepath-field.html`（2026-12-31 已修：Python `/api/categories` 归一蛇形 `save_path` 投影、allowlist 两条删除，parity categories 差异归零）；B5 脱敏安全项另列 `memory-bank/issues/26-12-30-1606-bug-webui-parity-b5-unmasked-row-fields.html`；`caliber` 恒 null 仍为已登记数据缺口（`gtm_anomaly` 已在 0647 收尾中按 Python 可选键形状对齐）；parity/`--strict` 门禁缺失入池 `memory-bank/issues/26-12-30-1949-test-webui-parity-gate-not-in-ci.html`（B1/B3/B5/B8/B9 契约形状与脱敏已由 CTest `webui_snapshot_fixtures` 与 pytest 自动守卫闭合；实时双端差分留待时序/数据缺口归零后接入）。本轮复跑 parity 严格报告共 117 条，shows/B7 残留 0：除 B2/B4/B5/B6/B10 既有 66 条登记差异外，另有 51 条未豁免差异，按实测分类为 28 条 `status.traffic.*` 启动时序差（Python 初始种子 `disabled/ok/periods=[]`，C++ 无快照投影为 `stale/source_missing/periods=2`）、2 条 `speed_mode.curve_enabled/curve_target` 值/类型差、21 条 `status.traffic.caliber`（7）+ `status.traffic.gtm_anomaly`（14）空形态缺口（§3.2 已登记的恒 null 数据缺口，未进 allowlist JSON）；以上均为既有面，非本批 shows 改动引入，B8/B9 代码未改（此前 1607 验收是 Python 侧 tick 后 stale 的时序）。本轮非严格 parity 因该 51 条未归零；strict 口径下 B7/shows 差异 0，B2/B4/B5/B6/B10 保持基线，未见 shows 回归。
- traffic 启动时序差已修（2026-12-31，issue `26-12-31-0647-bug-webui-parity-traffic-startup-timing`）：`src-cpp/tools/webui_snapshot_fixtures.py` 的 `capture_python` 在 full sync 就绪后等待 Python traffic 快照完成首次发布（`traffic_snapshot_published` 以非零 `ts` + 非空 `date` 为就绪标记，20s 超时抛错）再采集；C++ 产品语义与 `webui_parity_allowlist.json` 均未改。基于 `0f960aff5` 基线复跑 strict：99 条 → 修复后 62 条，28 条 traffic 启动时序差（7 路由 × `state`/`source.state`/`source.reasons`/`periods`）全部消失，同源 `traffic.caliber` 7 条与 `speed_mode.curve_enabled/curve_target` 2 条一并消失，新增 0；剩余 62 条为 `creation_date` 28、`stats.*` 18、`gtm_anomaly` 14、`delta/removed` 2，属其它既有 issue/缺口。修复经评审 r1（1 nit 留痕，blocker 0）与独立验收 PASS，allowlist 无需变更。
- 0647 两个收尾 issue（2026-12-31）：`webui-parity-speed-mode-curve-timing` 的 2 条 `speed_mode.curve_enabled/curve_target` 差随 traffic 首刊等待自然消除，复跑 strict 无 `speed_mode`/`caliber` finding，按复验证据直接关闭；`webui-parity-caliber-gtm-anomaly-null` 的 caliber 7 条同批自然消除，剩余 `gtm_anomaly` 14 条按方案 B 修复：`project_traffic_view` stale/正常快照分支省略 `gtm_anomaly` 键、off 分支保留显式 null 以对齐 Python `publish_off`（前端 `dialogs.js` 对缺键与 null 等价判空），重捕 14 个冻结夹具并更新 C++ 单测；strict 62 → 48（`gtm_anomaly` 14→0，其余类别 28/18/2 不变、新增 0），allowlist 无需变更，GTM/caliber 真实生产者仍留后续。
- 前端 e2e（cpp 后端档，issue `26-12-30-1039`；Phase D `0a2da165`）：harness 的 `E2E_BACKEND=cpp` 档由 `scripts/cpp_ui_harness.py` 拉真实 `auto-qb.exe` + 进程内 FakeQb（300 个成对归组确定性种子，C++ 投影得 150 组）+ 生产 `src/auto_qb/webui/static` 静态目录；一次性随机本地 token 搭配 `skip_local_verify` 回环免鉴权，子进程 env 与未就绪日志尾均脱敏，端口只走 `_test_ports.free_port()`；`tests/e2e/harness.mjs` / `lib/mode.mjs` / `playwright.config.mjs` 后端维度与 cpp 白名单（`views.spec.mjs` @fast + 实测绿的 @cpp 打标子集 + `cpp-backend.spec.mjs` + `traffic-fx-panel.spec.mjs` + `traffic-source-switch.spec.mjs`），后者含 C++ 夹具 `GROUP1` 专属指纹防回退 Python 桩，默认 python 档行为不变。早期基线 `npm run test:e2e:cpp` 实跑 **39 passed / 0 failed**（views @fast 8 + cpp-backend 5：3 条主流程 smoke + 2 条真实 UI 暂停写链[单行/整组] + traffic-fx-panel 26 前端桩面）；白名单清单与 grep 口径由单测 `test_cpp_e2e_harness.py` 守卫。
- e2e 边界（未入 cpp 白名单）：POSIX 容器面未实跑（NINI 本机有 docker CLI，引擎经 task id 自动回落远程宿主 `192.168.1.122`；常驻容器 `auto-qb-testbed` 运行中、`auto-qb-cpp-linux-verify` 可启动；Linux 原生 `auto-qb` 二进制未编译/推送，`linux_e2e` 未导出 `E2E_BACKEND=cpp`）；`traffic-fx-anchor` 换肤重建 2 红、`traffic-gap-zones` 悬停几何/文案 4 红未纳入（E3 批处理）；`traffic-stream` 未纳入：3 案仅降级轮询案绿，渲染延迟案第 5 帧落袋 1718ms>1500ms、徽标语案恢复推帧后「滞后 Ns」未消退（泵探针端点已具备，断在事件流相位/投影面）；`traffic-fx-frames`/`grid-stability`/`store-seam` 缺泵端点或投影 parity 未闭合。早期记录称「`views.spec.mjs` 非 @fast 用例依赖 Python 桩专属模式档」不成立：cpp 档拒绝的只是 Python 桩专用模式 env（assertModesValid fail-fast），非 fast 用例的真实阻塞是 schema 卡片 / 投影 parity；2027-01-02 真机复核实测绿的 14 条非 fast 用例已打 `@cpp` 纳入 cpp grep，仍未纳入的非 fast 用例（如种子页筛选器，relocate 投影面为空）受未闭合数据缺口阻塞。`perf.spec.mjs` / `drawer-content-perf.spec.mjs` / `traffic-fx-frames.spec.mjs` 维持 cpp 排除：量具预算按 Python 桩标定，且与 fx-frames 同族为 CPU 感量具，须串行口径，不进 cpp 共享桩档。写链用例仅断言浏览器侧 POST 载荷与 UI toast（FakeQb 进程内记录浏览器不可见），502 已知夹具回执放行正则未限定端点。夹具为只读合成数据。

上述缺口使 `webui-parity` / `acceptance` 仍不能计为整体通过（e2e 接 C++ 后端已闭合、strict 差分已归零（allowlist 空），剩余为 §3.1 显式降级端口/桥接缝、§3.2 数据缺口与 §2 的 4 项未达门槛性能项）；`rollout` 的 GitHub Release 双包（Python 包 + C++ zip）、第三方许可清单与 Python 退场窗口尚未执行。

## 4. 后续项

1. 性能攻坚计划 `memory-bank/plans/26-12-26-0713-plan-cpp-acceptance-perf.html`（任务档案 `cpp-acceptance-perf`）：
   - 批次 0 已收口：① 新流程 Release 二进制复测表（本节 §2）、② 七条仓库内性能探针、③ 32 条冻结夹具与逐字节比对、④ 验收脚本真机 tick 漂移测量 + 默认配置吞吐档 + D1 双阈值、⑤ `/api/state` `Server-Timing` 诊断头与用例；
   - 批次 1 已完成（A1-A5 store 结构共享与类型级免拷贝）；
   - 批次 2 已完成（基建：simdjson 5.5.0 引入、离线快照重做脚本化与 CMake 接线；正文：B1-B2 直接序列化与按需 gzip/字节封顶缓存；复测一见 §2.1）；
   - 批次 3（C1/C3 任务队列与长连接）、4（C2 跨种子批量写）、5（B3/B4 增量跟踪器去 DOM 与其他路由去整行 DOM）、6（E1 qb_client simdjson）已完成；批次 7（终测与主计划/ARCHITECTURE/README 回写）已完成，终测见 §2.2；
   - 未达标项（截至批次 7 终测，2026-12-28）：包络吞吐 124.52 < 200 任务/s FAIL；默认配置 10.23 任务/s 超 10 标称上限 FAIL（下界 ≥3.58 PASS）；10 种子空闲 RSS 15.37 MiB > 15 MiB FAIL；tick 漂移 max 2018.24 ms > 1000 ms FAIL。5000 种子 RSS 中位 27.89 MiB、`/api/state` p95 88.53 ms、稳态 CPU 0.52% 达门槛。复测二（批次 4 后）未单独执行，批次 4/5/6 效果由本次终测一并覆盖（见 §2.2 偏离记录）。
   - 计划外缺陷已闭合：`state_protocol.cpp` 的 `parse_int64` 丢符号位导致 `rid=-1` 被当作 `rid=1`（revision==1 时返回 `updated:false` 小响应），已在 issue `26-12-29-0022` 修复（Done）。
2. 补跑 `tests/real` 真机冒烟（接线与首轮冒烟已完成，待 `27-01-02-0219` 闭合后重跑 RM01 全片 + RM02-01/03/04 判绿）、黄金夹具真机全量差分（blocked，前置 0219 的优雅退出通路）；真机稳态 tick 漂移已在批次 7 终测测到（max 2018.24 ms，FAIL，见 §2.2），后续需定位主 tick 延迟与规则泵占用再复测；56589 在 2026-12-25 实测与 2026-12-27 批次 0 复测时均未启动（两次都用 56590），2026-12-27 复测一时两个实例均在监听（复测一用 56590）。在线 HTTP-only 构建打包需显式 `--allow-insecure-http` 或启用 `https` feature 提供 HTTPS。
3. 路由表面已按金清单接出（见 §3）；后续按可测闭环补齐 §3.2 残留数据缺口（file_map GroupKey、site_provisional、GTM/caliber 生产者）与 §3.1 残留边界（GTM 生产者进程、agent 订阅线程在 Python），逐批评审；不得将诚实降级的 501/502/409 计为完成。Python↔C++ 并排 HTTP 差分入口已由 issue 1039 落地（`webui_snapshot_fixtures.py --mode parity`，已知差异登记 `src-cpp/tools/webui_parity_allowlist.json`，当前为空，strict 0 条）。
4. 真实 qB 验收通过后再制作 C++ release zip、更新 Release 说明并启动 Python 退场周期。
5. 上批评审新入池 4 条 minor（错误环 Unicode 空白集合、畸形 UTF-8 边界测试、transfer/traffic 异常降级测试、transfer 持久化 state 合并测试）待后续补齐；接缝终审 1 条重复错误环写入也待补。
