# global-traffic-monitor-cpp

Global Traffic Monitor(GTM)的 C++ 重写。两个可执行文件、公共静态库、采集与编排逻辑、控制面、
与 auto-qb 的对接均已完成实现并过评审；真机 UAC 轮、2h/24h 长测与 2c/3c 验收已通过（2026-12-29 ~ 12-30），
见 [HANDOVER-2026-12-27.md](HANDOVER-2026-12-27.md) 与
[26-12-20-2238-plan-gtm-cpp.html](../../memory-bank/plans/26-12-20-2238-plan-gtm-cpp.html)。
Python 版 GTM 在 `../global-traffic-monitor/`, 本目录不动它。

## 可执行文件

两个 exe 都入库在 `bin/win-x64/`, Windows x64, 静态链接 CRT(`/MT`)。

| 文件 | 产品名(`--build-info` 的 `name`) | 角色 |
| --- | --- | --- |
| `global-traffic-monitor-cpp.exe` | `global-traffic-monitor-cpp` | orchestrator: 采样窗口、日序列与状态持久化、HTTP 控制面、通知、自启与单实例锁 |
| `global-traffic-monitor-cpp-collector.exe` | `global-traffic-monitor-cpp-collector` | collector: krabsetw ETW 采集、内网前缀表、命名管道服务端与 Windows 服务安装 |

`bin/win-x64/manifest.json` 记着每个 exe 的 sha256 与大小, 以及构建它们的版本、源码指纹与工具链。它与 exe 都是
`scripts/package.py` 生成的, 不要手改。

## 命令行约定

公共约定（两个 exe 相同）：

- `--build-info`: 打印四行 `key=value` 后退出, 退出码 0。只有 ASCII, 行尾固定为 LF(重定向到文件也是 LF):

  ```
  name=global-traffic-monitor-cpp
  version=0.1.0
  fingerprint=<64 位小写十六进制>
  toolchain=MSVC 19.52.37032
  ```

- `--help` / `-h`: 用法, 退出码 0。
- 退出码: `0` 成功, `1` 运行期失败, `2` 用法错误(未知选项、参数缺失、互斥组合不合法)。

orchestrator: `global-traffic-monitor-cpp [--data-dir DIR] [--autostart] [run]`。无参默认 `run` 进入采样循环；
`--data-dir` 覆盖数据目录(环境变量 `GLOBAL_TRAFFIC_MONITOR_CPP_DATA_DIR`)；`--autostart` 传递自启意图给
`config.autostart=true`；`--build-info` 可与上述选项并存，只与 `--help` 互斥。

collector: `--service | --install | --uninstall | --upgrade | --dump | --probe | --build-info | --help`，
无参报用法错误(退出码 2)。`--service` 由 SCM 拉起；`--install` / `--uninstall` / `--upgrade` 需提权
(LocalService 默认，建不了 ETW 会话时回退 LocalSystem)；`--dump` 经命名管道读一次一致快照；`--probe`
只读环境探测，不提权、不弹 UAC。

版本号只在 `version.txt` 定义一处(与 GTM 的 `pyproject.toml` 一样是单一来源), 构建时注入。

## 目录

```
CMakeLists.txt           工程定义(C++20, MSVC x64, Ninja, 静态 CRT, 固定期望哈希生成)
version.txt              版本号
coverage-threshold.json  src/common 行覆盖率的阈值(P1: 目前 pending, 只报不拦)
launch.cmd               自启启动器(CRLF; 优先 exe, 其次 pythonw/python, 否则 uv)
scripts/                 build_info.py 指纹 / build.py 构建 / package.py 打包 / check_binaries.py 核对 /
                         expected_binaries.py 固定期望哈希 / coverage_gate.py 覆盖率门 / functional_selfcheck.py 阶段5自检
src/common/              公共静态库 gtm_common: 地址与 CIDR、内网表、8 个 ETW 事件、管道协议 v3(含挑战响应握手)、配置与复合单位、
                         原子写与私有 DACL、日序列、state、采样窗口、导入合并、通知事件
src/collector/           collector: krabsetw ETW 会话、直连前缀、命名管道服务端、互认证密钥与 HMAC、Windows 服务管理、CLI
src/orchestrator/        orchestrator: GetIfTable2 网卡读数、管道客户端、HTTP 控制面、带外提权动作、
                         通知推送、HKCU Run 自启、单实例锁、token、启动器
tests/                   doctest 单元测试(CTest)
vendor/                  入库的第三方库源码(krabsetw / cpp-httplib / nlohmann/json / doctest), 见 vendor/README.md
bin/win-x64/             入库的 exe 与 manifest.json
build/                   构建目录, 不入库
```

## 构建、测试、打包、核对

全部走 task id, 不要手工拼 cmake 命令(PATH 上的 cmake 与 python 可能不是预期版本)。

| 要做什么 | 命令 | 说明 |
| --- | --- | --- |
| 构建 | `commands run gtm-cpp.build` | 找 VS、取 vcvars64 环境、用 VS 自带的 CMake / Ninja 配置并构建, 产物在 `build/release/bin` |
| 测试 | `commands run gtm-cpp.test` | 按需构建后跑 CTest |
| 打包 | `commands run gtm-cpp.package` | release 构建, 把两个 exe 拷进 `bin/win-x64/`, 重写 `manifest.json`, 最后核对 |
| 核对 | `commands run gtm-cpp.check` | 入库 exe 对当前源码的指纹核对, 提交前跑; 提交闸门走 `--static-only`, 不执行同提交自证的 exe |

需要本机有 VS 2022(17.8 及以上, 带「使用 C++ 的桌面开发」组件, 自带 CMake 与 Ninja)和 Python 3.12+。不联网、不装
任何东西、不用 vcpkg; 依赖只有 `vendor/` 里的源码。构建参数可以透传: `commands run gtm-cpp.build -- --config debug`,
覆盖率构建用 `--config relwithdebinfo`(生成 PDB 供 OpenCppCoverage 使用)。

## 源码指纹

指纹回答「这个 exe 由哪些输入构建而来」。`--build-info` 里的 `fingerprint` 必须等于当前源码算出来的值, 否则 exe 是旧的。

- 定义只有一处: `scripts/build_info.py`。输入集合是 `src/**`、`vendor/**`(不含 `vendor/README.md`)、`cmake/**`、
  `CMakeLists.txt`、`CMakePresets.json`、`scripts/build.py`、`scripts/build_info.py`、`version.txt`, 也就是所有会让 exe
  字节变化的输入。`tests/`、`bin/`、`build/`、其余脚本与文档不进指纹: 改它们不需要重新打包。
- 算法: 文件按相对路径(POSIX 写法)排好序, 逐个把「路径 + 内容」喂进 SHA-256; 内容先把 CRLF 归一成 LF。所以指纹与构建目录、
  绝对路径、检出时的行尾设置都无关。
- 进 exe 的路径: CMake 在构建时调 `build_info.py header` 生成 `build/<config>/generated/gtm/build_info_generated.hpp`,
  `gtm_common` 把它编进两个 exe。输入有变化就重新生成并重编译; 没变化不落盘, 不触发重编译。文件有增减时 CMake 会重新配置。

核对脚本(`scripts/check_binaries.py`)查三件事: `manifest.json` 与 exe 文件本身一致(sha256、大小、目录里没有多余或缺落的
文件); exe 自报的 `name` / `version` / `fingerprint` / `toolchain` 与 manifest 一致; manifest 的指纹与版本等于当前源码的指纹
与 `version.txt`。任何一条不成立就退出码 1; 清单读不了退出码 2。核对别处的一份副本: `--source-root <目录> --bin-dir <目录>`;
不运行 exe 只比字节: `--static-only`(非 Windows 主机上用)。

## 刷新入库二进制

指纹集合里的任何文件改了, 入库的 exe 就过期了(`commands run gtm-cpp.check` 变红)。处置:

1. `commands run gtm-cpp.package`: 构建、拷贝、重写 manifest 并核对, 红了先修源码。
2. 把 exe、`manifest.json` 与源码改动放进同一个提交(D15)。

链接带 `/Brepro`: 同一份源码、同一套工具链构建出的 exe 字节相同, 所以源码没变时重复打包不会改 exe 与 manifest, 提交里没有
二进制噪音。换了一版 MSVC 会得到不同的字节和不同的 `toolchain` 行, 这时要重新打包并一起提交; CI 只核对指纹, 不比字节。

## CI

`ci.yml` 的 `gtm-cpp` job(windows-2022, VS 2022)与本地调同一份脚本: 构建并跑 CTest; 用 OpenCppCoverage 0.9.9.0
(choco 钉源与 sha256) 对 RelWithDebInfo 目的 `src/common` 量行覆盖率并过 `scripts/coverage_gate.py`; 跑
`scripts/check_binaries.py --static-only` 核对入库 exe 的指纹对得上当前源码。CI 首轮真跑在推送后进行。

覆盖率阈值是 P1「首轮实测后定」: `coverage-threshold.json` 现在是 `status: pending`, 门只报数不拦; 定下阈值后改成
`status: enforced` 并填 `line_percent`, 低于阈值 CI 变红。门按未舍入的比率判定, 每个 `.cpp` 都必须出现在报告里, 缺一个就红。
本地不量覆盖率: OpenCppCoverage 只有安装包、没有便携版, 不在开发机上做系统级安装。

## 与 auto-qb 的对接契约

auto-qb 侧 `traffic_source.provider: global_traffic_monitor_cpp` 接入本工具，与 GTM 并存、数据互不相通：

- **发现指针**：`%LOCALAPPDATA%\global-traffic-monitor-cpp\endpoint.json`（`schema=1`），给出 `base_url` / `token_path` / `data_dir` / `version`；数据文件为 `<数据目录>/history_traffic.tsv`，首行 `# schema=1`，固定 10 列 `date total_up total_down wan_up wan_down lan_up lan_down gap_count gap_seconds flags`（字节不取整，`-` 表示不可用，`flags` 含 `imported` / `wan_unavailable`）。
- **控制面**：沿用 GTM 端点集并新增 `POST /collector`（`install|upgrade|uninstall`，立即 202 带外执行并弹一次管理员确认，结果经 `GET /status` 的 `collector` 段轮询）与 `POST /import`（`{rows:[{date,up_bytes,down_bytes}]}`，只补没有的日期，导入日公网按总量计、内网 `-`）。`GET /status` 附 `day_wan_up_bytes` / `day_wan_down_bytes` / `day_lan_up_bytes` / `day_lan_down_bytes` / `wan_available` / `gap_count` / `gap_seconds` / `collector`。
- **通知事件**：六键 + 可选 `wan_up_bytes` / `wan_down_bytes` / `lan_up_bytes` / `lan_down_bytes` / `wan_available`；auto-qb 侧缺新键仍按旧六键处理，非法新键 400。
- **口径与引导**：auto-qb 侧 `traffic_source.caliber`（`wan` 默认 / `total`）决定自动化口径；WebUI 顶栏今日流量与历史图默认公网、可切总量/内网，设置页采集服务卡讲清四件事并给出启用/升级/卸载/从 GTM 导入四按钮。auto-qb 只代理动作，不自行提权或安装服务。
- **平台**：当前仅 Windows x64；非 Windows 上配置值合法但按未安装降级。详见 [auto-qb 配置文档](../../docs/configuration.md) 与 [计划 §03](../../memory-bank/plans/26-12-20-2238-plan-gtm-cpp.html)。

## 当前状态与未完项

`commands run gtm-cpp.check` 全绿（`bin/win-x64/manifest.json` 与源码指纹 `bce1a882…` 一致，工具链 `MSVC 19.52.37032`）；真机 UAC 轮与 2h/24h 长测实测时指纹为 `62e59027…`，合流远端构建脚本修复（`cd8bfa00e`）后按最终树同笔重编刷新，业务源码未变；
`uv run python tools/global-traffic-monitor-cpp/scripts/functional_selfcheck.py` 可即时部分 `PASS 7 / SKIP 10 / FAIL 0`。

真机 UAC 轮与 2h/24h 长测已通过（2026-12-29 ~ 12-30，证据在仓库外 `%LOCALAPPDATA%\Temp\gtm-cpp-realtime\`）：

- 首日验证 1/4 关闭：LocalService 建 ETW 实时会话（`account=local_service / fallback=0`），非提权父进程经 UAC 安装服务；`--dump` 在非提权下因管道 DACL 拒绝属设计使然，管理员可执行。
- 阶段 2c：受控传输精确落桶（回环 1 MiB 只增 `loopback_skipped_events`、本机 IPv4 64 MiB 精确 67108864/67108864 落内网列、IPv4 公网 1 MiB 精确 1048576 落公网列、组播/广播 8192 落内网列、DNS UDP 29/61 字节在下一 ETW 刷新窗口入账；本机无 IPv6 全局出口，IPv6 公网用例不适用）；非提权 `--install/--uninstall/--upgrade` 拒绝；`--upgrade`/`--uninstall`/重装与 `sc stop`/`sc start`（0.34s 不可用窗口、新 `session_id`）均符合预期。
- 阶段 3c 与 2h/24h 长测：同窗口对账 `cpp/GTM` 总量比 2h `1.0032 / 1.0071`（up/down）、24h `1.0003 / 1.0001`；分桶字节在网卡总量包络内（24h `bucket/nic` `0.9358 / 0.9147`，`collector/GTM` `0.9399 / 0.9165`；ETW 不覆盖硬件卸载/部分非归属帧属既定口径，不修正）。1430 次采样全程两进程存活、单一 ETW `session_id`、零 `day_gap`、`events_lost=0`、`buffers_lost=0`、`parse_failures=0`、`max_loss_counter_seen=0`；cpp 最大工作集 12.2 MiB。

实验件 `tools/etw-lan-bucket` 已于 2026-12-31 按 D28 与用户裁定移除；24h 长测报告保留在 `memory-bank/reports/26-12-13-1104-report-etw-lan-bucket-long-test.html`。

仍未完（与本工具验收分离）：

- CI `gtm-cpp` job 首次真跑与覆盖率门槛实测（P1 定阈值后把 `coverage-threshold.json` 改 `enforced`）。
- 安全面 F1（采集管道服务端互认证加固）已入池 `memory-bank/issues/26-12-29-2024-bug-gtm-cpp-pipe-server-auth-hardening.html`，待后续专题处理。

事项来源与历史裁定见 [HANDOVER-2026-12-27.md](HANDOVER-2026-12-27.md)。
