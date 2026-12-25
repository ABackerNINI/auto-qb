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

## 2. 真实 qB 验收矩阵（未完成，阻塞）

以下计划指标需要 Windows 原生 `auto-qb.exe` 在测试 qB 上跑 10/5000 种子实测；本轮**没有测到，不得视为通过**：

| 指标 | 计划门槛 | 本轮结果 |
|---|---|---|
| 5000 种子内存 RSS | ≤50MB，且 ≤Python 实测 40% | 未测（阻塞） |
| 10 种子空闲 RSS | ≤15MB | 未测（阻塞；仅 VM Linux `idle_rss` 单测通过） |
| 启动到 Web 可交互 | ≤3s | 未测（阻塞） |
| 稳态 tick 漂移 | ≤1s | 未测（阻塞；仅 VM `tick_drift` 5000 种子内存回放 3 tick 通过） |
| `/api/state` p95 | ≤200ms | 未测（阻塞） |
| 规则吞吐 | ≥200 任务/s | 未测（阻塞） |
| 稳态空闲 CPU | ≤1% | 未测（阻塞） |
| `tests/real` 真机冒烟 | 对 C++ 二进制跑一轮 | 未测（阻塞） |
| 黄金夹具全量差分（C++ 产品对静态夹具） | 全量差分 | 仅静态校验 + `golden_replay` 假 qB 回放通过；未跑真机产品差分 |

阻塞原因：当前 Windows 工作机没有可用的 C++ 依赖安装与已编译的 `auto-qb.exe`（vcpkg 安装依赖时要求下载 CMake 4.5.1，下载因 `curl error 56` 失败，重试命令未获授权）。VM 构建产物位于另一台 Linux 主机，无法连接本机测试 qB，不能替代 Windows 原生验收。未用仿真端数字替代真机结果。

解除阻塞所需：在 Windows 安装/恢复 vcpkg 依赖（或提供 MSVC 构建产物 `auto-qb.exe`），启动 56589/56590 测试 qB 后运行 10/5000 种子实测脚本并回填本表。

## 3. webui-parity 未完成范围

当前已实现并测试只读/配置/状态/errlog/traffic/transfer 只读子集；以下 Python 路由仍未原生实现，写路由统一返回显式 501 `write_route_not_implemented`，不伪造成功：

- `backup.py`（2）、`fs.py`（4）、`groups` 写（4）及完整聚合/指纹、`hr.py`（5）、`keys.py`（2）、`relocate_chain.py`（3）、`sites.py`（1）、`torrent_cmds.py`（25）、`torrent_detail.py`（17）
- `traffic_monitor` 写（7）与 SSE（1）、transfer `run/test` 写（校验后 501）
- 数据缺口：搜索生产文件索引、qB server_state/实时上传速度、备用限速 alt 字段、分类实时拉取、HR 自动标签配置字段等

上述缺口使 `webui-parity`、`acceptance`、`rollout` 步骤保持 blocked；`rollout` 的 GitHub Release 双包（Python 包 + C++ zip）、第三方许可清单与 Python 退场窗口尚未执行。

## 4. 后续项

1. 修复 Windows vcpkg/CMake 下载阻塞，产出原生 `auto-qb.exe` 并执行第 2 节验收矩阵。
2. 按可测闭环继续补齐 webui 写路由与数据缺口，逐批评审；不得将 501 桩计为完成。
3. 真实 qB 验收通过后再制作 C++ release zip、更新 Release 说明并启动 Python 退场周期。
4. 上批评审新入池 4 条 minor（错误环 Unicode 空白集合、畸形 UTF-8 边界测试、transfer/traffic 异常降级测试、transfer 持久化 state 合并测试）待后续补齐。