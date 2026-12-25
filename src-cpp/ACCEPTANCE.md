# cpp-core-rewrite 验收与发布状态

日期：2026-12-25（CST）
基线提交：`cb360782`（`develop`）
验收口径：计划 `memory-bank/plans/26-12-24-0523-plan-cpp-core-rewrite.html` §06（测试 qB 56589/56590 + 静态黄金夹具，不使用失修仿真端）。

## 1. 已实测项

| 验收项 | 方法/环境 | 实测结果 | 状态 |
|---|---|---|---|
| 静态黄金夹具 | Windows `.venv\Scripts\python.exe src-cpp\tools\verify_golden.py` | 33 文件，30 哈希 + 3 豁免，覆盖矩阵、5 写动作序列、状态分片重建全部通过 | PASS |
| C++ 单元/集成/不变量测试 | VM Ubuntu 22.04、g++ 11.4、cmake 3.31.10、Ninja；`ctest --test-dir build --output-on-failure` | 33/33 passed，0 failed，11.10s；包含 platform/webui/app_web/tick_drift/idle_rss/golden_replay/cli_smoke | PASS |
| 覆盖率门禁（W4 复跑证据） | VM `build-cov` + `coverage-gate` | core 90.30%（6839/7574）≥90%，peripheral 88.08%（6446/7318）≥80%，overall 89.21%，退出码 0 | PASS |
| 测试 qB 可用性 | Windows `qbt_instance.py --port 56590 status` | v5.2.3，PID 15948，`C:\Programs\qBittorrent-testing2\qbittorrent.exe`，0 种子，firewalled | 可连接 |
| 测试 qB 56589 | Windows `qbt_instance.py --port 56589 status` | 未监听（DOWN） | 本次未启动 |

## 2. 真实 qB 验收矩阵（已实测，多项未达门槛）

Windows 原生 `auto-qb.exe` 已用随 Visual Studio 安装的 CMake 4.3.1-msvc1、MSVC 19.52 与 VS 自带 vcpkg（配合项目内 `.vcpkg-work` 离线 overlay ports）产出；已构建 `auto-qb` 与 `test_qb_client` 目标，后者 Windows 运行 `[PASS] qb_client`。当前依赖为 HTTP-only（未安装 OpenSSL，未定义 `CPPHTTPLIB_OPENSSL_SUPPORT`），完整测试目标仍因缺 `openssl/evp.h` 未编译。在测试 qB 56590（v5.2.3）上用 5000 个 metadata-only 合成种子实测；脚本与原始日志位于本地未跟踪目录 `.vcpkg-work/`。

| 指标 | 计划门槛 | 本轮结果 | 状态 |
|---|---|---|---|
| 10 种子空闲 RSS | ≤15MB | 中位 14.77MiB，峰值 17.39MiB | PASS |
| 10 种子启动到 Web 可交互 | ≤3s | 1.175s | PASS |
| 10 种子 `/api/state` p95 | ≤200ms | 16.73ms（p50 15.96ms） | PASS |
| 10 种子稳态空闲 CPU | ≤1% | 0.47%（单核百分比） | PASS |
| 5000 种子内存 RSS | ≤50MB，且 ≤Python 实测 40% | 稳态中位 84.74MiB，峰值 209.45MiB；30 次 `/api/state` 请求后 175.34MiB | FAIL |
| 5000 种子启动到 Web 可交互 | ≤3s | 0.564s（首次响应）；同步完成于启动后约 0.674s | PASS |
| 5000 种子 `/api/state` p95 | ≤200ms | 455.28ms（p50 67.87ms，30 次串行请求） | FAIL |
| 5000 种子稳态 CPU | ≤1% | 4.28%（`main_tick=2S`/`sync_interval=2S`，采样前不并发压测） | FAIL |
| 规则吞吐 | ≥200 任务/s | 提高为 `main_tick=1S`、`sync_interval=1S`、`max_tasks_per_tick=500` 后，启动后 60.87s 总时长完成 887 个新标签：按总时长约 14.57 任务/s、按首个至最后标签活跃窗口 59.93s 约 14.8 任务/s；60s 窗口内未完成 5000 | FAIL |
| 稳态 tick 漂移 | ≤1s | 仅 VM `tick_drift` 5000 种子内存回放 3 tick 通过；未做 Windows 真机专门测量 | 部分验证 |
| `tests/real` 真机冒烟 | 对 C++ 二进制跑一轮 | 未跑；本轮为自定义验收脚本直连真机 qB | 未完成 |
| 黄金夹具全量差分（C++ 产品对静态夹具） | 全量差分 | 静态校验通过 + `golden_replay` 假 qB 回放通过；未跑真机产品差分 | 部分验证 |

口径说明：

- 10 种子与 5000 种子阶段使用 `grouping.enabled=false`、`notify.enabled=false`、`sync_interval=2S`、`main_tick=2S`；RSS/CPU 在无并发 `/api/state` 轮询的窗口内采样，p95 在采样结束后串行请求 30 次。`/api/state?rid=-1` 在 5000 种子时响应约 5.94MB，轮询会推高 Windows 工作集，故同时记录了轮询后 RSS。
- 规则吞吐配置高于 `ARCHITECTURE.md` 冻结口径的默认预算（2s tick、`max_tasks_per_tick=20`，标称上限 10 任务/s）。默认配置在架构上无法达到 200/s；本次提高预算后仍只观测到约 14.57–14.8 标签/s（按总时长/活跃窗口两种口径），说明写路径/规则泵未达到目标，未将 200/s 记为通过。
- Windows 完整测试集未全量编译：`test_golden_replay.cpp` 依赖 `openssl/evp.h`，本轮未安装 OpenSSL；仅构建 `auto-qb` 与 `test_qb_client` 目标（后者 Windows 执行 `[PASS]`）。VM Ubuntu 22.04 的 33/33 CTest 结果来自 Linux 工具链，不能替代 Windows MSVC 全量测试。

本轮为产出 Windows 二进制修复了 5 处 MSVC/Windows/qB 兼容问题并已在提交 `a019c279e` 评审提交：`tray_win32.cpp` 头文件顺序与 `IDI_APPLICATION` 宽字符宏、`CMakeLists.txt` 的 `NOMINMAX`、`parse_core.cpp` 的 `<functional>` 与递归 lambda 赋值顺序、`test_platform.cpp` 的路径字符串参数、`qb_client.cpp` 对 qB 本机免鉴权登录（仅凭据均为空且 204 空 body）的适配与边界单测。

阻塞/未通过结论：5000 种子 RSS、`/api/state` p95、5000 种子稳态 CPU、规则吞吐未达门槛；Windows 完整 CTest 与 `tests/real` 冒烟未完成。因此 `acceptance` 仍为 blocked，`rollout` 不能启动。

## 3. webui-parity 未完成范围

当前已实现并测试只读/配置/状态/errlog/traffic/transfer 只读子集；以下 Python 路由仍未原生实现（括号内多为该文件未实现路由总数；已接的写路由统一返回显式 501 `write_route_not_implemented`，不伪造成功）：

- `backup.py`（2）、`fs.py`（4 条路由，其中写路由 2）、`groups` 写（4）及完整聚合/指纹、`hr.py`（5）、`keys.py`（2）、`relocate_chain.py`（3）、`sites.py`（1 条，GET）、`torrent_cmds.py`（25）、`torrent_detail.py`（17 条路由，其中写路由 8）
- `traffic_monitor` 写路由 6 个（另有 GET status 1 个，合计 7 条路由）与 SSE（1）、transfer `run/test` 写（校验后 501）
- 数据缺口：搜索生产文件索引、qB server_state/实时上传速度、备用限速 alt 字段、分类实时拉取、HR 自动标签配置字段等

上述缺口使 `webui-parity`、`acceptance`、`rollout` 步骤保持 blocked；`rollout` 的 GitHub Release 双包（Python 包 + C++ zip）、第三方许可清单与 Python 退场窗口尚未执行。

## 4. 后续项

1. 处理 Windows 真机验收未达项：5000 种子 RSS（84.74MiB > 50MiB）、`/api/state` p95（455.28ms > 200ms）、5000 种子稳态 CPU（4.28% > 1%）与规则吞吐（14.8 tasks/s < 200）的根因与优化；决定是否按 `ARCHITECTURE.md` §6.1 申请调度/批量写语义变更，或按默认配置口径复测并如实降级验收结论。
2. 安装 OpenSSL 后编译 Windows 完整 CTest 目标，补跑 `tests/real` 真机冒烟和黄金夹具全量差分；56589 仍未启动。
3. 按可测闭环继续补齐 webui 写路由与数据缺口，逐批评审；不得将 501 桩计为完成。
4. 真实 qB 验收通过后再制作 C++ release zip、更新 Release 说明并启动 Python 退场周期。
5. 上批评审新入池 4 条 minor（错误环 Unicode 空白集合、畸形 UTF-8 边界测试、transfer/traffic 异常降级测试、transfer 持久化 state 合并测试）待后续补齐；接缝终审 1 条重复错误环写入也待补。