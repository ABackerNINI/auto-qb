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

`tests/golden/` 是静态文件，后续 C++ 回放和 CI 只读取夹具，不启动 qB、不访问真实 tracker、不依赖 `R:` 或 `%TEMP%`。本基线片尚未新增 C++ 回放可执行程序或 CI workflow；那是后续实现/接入工作，不属于本次采集脚本与夹具交付。

## C++ 骨架（skeleton 片）

目录边界见 `ARCHITECTURE.md`：`modules/<module>/{include,src}` 每模块一个静态库目标 `auto_qb_<module>`，`auto_qb_core` 为聚合接口库，组合根在 `apps/auto_qb`，测试在 `tests/`。

依赖用 vcpkg manifest（`vcpkg.json`）锁定 baseline 与 `spdlog` / `CLI11` / `ryml` / `cpp-httplib` / `nlohmann-json`；Windows 额外声明 `openssl`，Linux 使用系统 OpenSSL 开发包（Ubuntu 安装 `libssl-dev`）。CMake 在找到 OpenSSL 时定义 `CPPHTTPLIB_OPENSSL_SUPPORT`，qB 地址可用显式 `https://` 且默认校验服务器证书；非回环主机使用明文 `http://` 时启动会输出安全警告。CMake 版本从 `../src/auto_qb/__init__.py` 的 `__version__` 生成 `build/generated/auto_qb/version.hpp`，因此 configure 需要仓库完整布局。

在 Linux（CMake >=3.25、Ninja、vcpkg）上：

```bash
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_TOOLCHAIN_FILE=/path/to/vcpkg/scripts/buildsystems/vcpkg.cmake \
  -DVCPKG_TARGET_TRIPLET=x64-linux
cmake --build build --parallel 2
ctest --test-dir build --output-on-failure
./build/auto-qb --version
```

也可用预设：`cmake --preset linux-release`、`cmake --build --preset linux-release`、`ctest --preset linux-release`（Windows 用 `windows-msvc`，需先进入 MSVC 开发者环境并设置 `VCPKG_ROOT`）。

最小运行：

```bash
./build/auto-qb tests/fixtures/minimal.yml --dry-run --once
```

`--once` 仅用于骨架冒烟：完成一次配置加载、qB 同步、规则打标和 state 落盘后退出。`--dry-run` 仍会读取 qB 但不会发送写请求。

测试说明：

- `config_validation`：与 Python 校验器逐条对齐的 12 个 fixture 用例（35 条错误），另含数值/曲线/HR 等边界矩阵、坏 YAML、空段清洗、HTTPS 配置加载与 `add_episode_tags` YAML 加载/校验。
- `golden_replay`：用本地假 qB HTTP 服务回放 `tests/golden/qB/` 的 `sync_full`、五份增量、files/trackers/info 与 `write_sequence`，校验真实 QbClient 解析、增量字段合并、detail 懒缓存/失效、无消费方时不做急切预取、WriteActions 写请求序列与 dry-run 零写语义。
- `platform` / `state_ledger` / `qb_client` / `pipeline`：事件循环停止清队列与定时顺序、有界线程池拒绝/异常隔离、POSIX 0600/0700 原子写与失败清理、五片 state 的读写/manifest 一致性/迁移/坏文件拒绝、假 qB HTTP 失败与分批重试、增量同步新增/移除集合。
- `rules` / `runtime` / `assembly`：规则条件解析与去重/冷却/写失败短路、真实 WriteActions dry-run 语义、固定节拍与可注入时钟的主循环边界；`assembly` 仅验证各模块可默认构造、去重订阅、StageBoard 广播顺序与不崩溃（不代表事件接收或写副作用行为验收）。
- `tick_drift`：5000 种子内存回放 3 个 tick，断言最大漂移 <= 1000ms。
- `idle_rss`：Linux 上用 `getrusage` 断言空闲 RSS <= 15 MiB。
- `cli_smoke`：启动内置假 qB HTTP 服务并跑完整组合根最小闭环，覆盖 `--dry-run --once` 只同步不写、禁用规则零写请求和各类启动失败的非 0 退出码。
- `module_dependency_check`：调用 `cmake/check_dependencies.py` 检查 `#include "auto_qb/<module>/..."` 方向符合 `ARCHITECTURE.md`。

### engine-core 进展（进行中）

已完成同步/写入协议首小片：`contracts` 扩全 torrent/file/tracker 视图与写动作端口；`qb_client` 对齐 qB 5.x 请求形状（sync 使用 POST form `rid`、`deleteFiles` 使用 `True/False`）、增量 partial 字段合并、files/trackers 懒缓存+失效与 query 编码、`torrents_info`，以及 addTags/setCategory/stop/start/delete/setLocation 写入；`write_actions` 覆盖上述写动作与 dry-run/失败回执；`sync_pipeline` 不再无条件预取 detail，改由消费方按需拉取（QbClient 保留 `prefetch_details` 并发预热能力供显式调用）。`golden_replay` 已覆盖 qB 读/写夹具。随后补齐第二小片：`maintenance` 实现集数标签纯函数（视频扩展名过滤、目录剥离、第x集/SxxExx/EPxx/Exx 模式优先级、区间展开与上限 9999、非连续放弃、模板格式化）及新增种子回调（启用时才拉 files、已有 tag 幂等跳过、dry-run 透传、关闭时零拉取零写、详情失败隔离）；`tracker` 实现 tracker URL host 归一化（scheme/userinfo/端口/路径、IPv6 去方括号）与 exact-or-dot-boundary 域名匹配；`config_runtime` 新增 `add_episode_tags` 配置视图与解析（兼容 YAML 字符串布尔），并新增 `maintenance`、`tracker` 两个 CTest（Linux VM 共 15 项通过）。但完整 engine-core 尚未完成：maintenance 其余标签/分类/维护任务、ops 跳检与保护策略、hr、grouping/partial-group 后端闸门、relocate、traffic_monitor/speed_policy、fuse、transfer、webui/notify、product state/`/api/state` 缓存与增量、W4 完整 Golden 差分仍未从桩模块替换为生产实现。
