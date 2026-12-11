# ETW LAN/WAN 分桶采集小工具交接说明

## 1. 用途与边界

这是独立实验工具，不接入 auto-qb，不修改 GTM，不写 `history_traffic.dat`。

它做三件事：

1. 实时订阅 ETW provider `Microsoft-Windows-Kernel-Network`，只处理 8 个收发事件 ID。
2. 按事件的远端地址把字节数分为 LAN / WAN 两桶，每 5 秒写一行 CSV。
3. 同时用 `GetIfTable2` 每 5 秒读一次物理网卡累计字节，给出与 GTM 网卡总量同层的对照列。

设计目标是判断「ETW 分桶采可行性 + 性能开销 + 与 GTM 总数的量级关系」，不是精确计费工具，也不是生产采集器。

本机没有编译环境，交付的是未编译源码；编译与运行交给带 VS Build Tools + Windows SDK 的那台机器。

## 2. 文件清单

```text
tools/etw-lan-bucket/
├── CMakeLists.txt
├── README.md
├── src/
│   └── main.cpp
└── vendor/
    ├── LICENSE-krabsetw.txt
    └── krabs/                 # Microsoft krabsetw 头文件，已本地化
```

`vendor/krabs` 来自 Microsoft krabsetw，MIT 许可见 `vendor/LICENSE-krabsetw.txt`。不要修改 vendor 内文件，除非明确知道在改第三方代码。

## 3. 构建

需要：Windows 10/11 x64、Visual Studio Build Tools 2019/2022（含 C++ 桌面开发与 Windows 10/11 SDK）、CMake 3.20+。krabsetw native 只支持 x64 / ARM64，本工具按 x64 构建。

在 `tools/etw-lan-bucket` 目录执行：

```bat
cmake -S . -B build -G "Visual Studio 17 2022" -A x64
cmake --build build --config Release
ctest --test-dir build -C Release --output-on-failure
```

`ctest` 只跑纯逻辑自检（CIDR / 事件映射 / 回环判定 / CSV 列数），不需要管理员权限；它必须通过后才进入采集。

如果那台机器是 VS 2019 Build Tools，把 generator 换成 `"Visual Studio 16 2019"`。如果提示找不到 `comsuppw.lib` / `comsuppwd.lib`，安装 VS Build Tools 的 “C++ ATL for latest v143 build tools” 组件后重新配置。

产物：

```text
build\Release\etw-lan-bucket.exe
```

必须用管理员权限运行：

```bat
build\Release\etw-lan-bucket.exe --duration 86400 --interval 5 --output 1day.csv
```

`--duration 86400` 表示跑 1 天后自动停止并补写最后一段；不传 `--duration` 则一直跑到 Ctrl+C。Ctrl+C / Ctrl+Break 会触发最后一次落盘。

如果上次异常退出留下同名 ETW session，启动会失败；可先执行：

```bat
logman stop auto-qb-etw-lan-bucket -ets
```

或用 `--session` 换一个名字。

## 4. 参数

| 参数 | 含义 |
| --- | --- |
| `--interval N` | 报告间隔秒数，默认 5，最大 3600 |
| `--duration N` | 总运行时长秒数，0 表示直到 Ctrl+C，默认 0 |
| `--output PATH` | CSV 路径，默认 `etw-lan-bucket.csv` |
| `--session NAME` | ETW session 名，默认 `auto-qb-etw-lan-bucket` |
| `--lan CIDR[,CIDR]` | 追加 LAN 网段，可重复传 |
| `--lan-reset` | 清空内置 LAN 网段后再应用 `--lan`，与参数顺序无关 |
| `--include-loopback` | 把回环 IP 事件计入 LAN；默认完全跳过回环事件 |
| `--include-down` | `GetIfTable2` 对照列也统计 down 网卡；默认排除 |
| `--include-loopback-nic` | `GetIfTable2` 对照列也统计回环网卡；默认排除 |
| `--nic-include REGEX` | 只统计别名匹配正则的网卡，大小写不敏感 |
| `--nic-exclude REGEX` | 排除别名匹配正则的网卡，大小写不敏感 |
| `--self-test` | 只跑纯逻辑自检并退出，不需要管理员权限 |
| `--help` | 帮助 |

自定义 LAN 示例：

```bat
etw-lan-bucket.exe --lan-reset --lan 192.168.1.0/24,10.10.0.0/16 --duration 3600 --output custom.csv
```

内置 LAN 前缀：`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`、`169.254.0.0/16`、`127.0.0.0/8`、`fc00::/7`、`fe80::/10`、`::1/128`。默认即使前缀命中，回环地址也会先被跳过，这与 GTM 默认排除回环网卡的口径一致。

## 5. 采集口径

只计这 8 个事件 ID：

| ID | 方向 | 协议 | 远端字段 |
| --- | --- | --- | --- |
| 10 | send | TCP IPv4 | `daddr` |
| 11 | receive | TCP IPv4 | `saddr` |
| 26 | send | TCP IPv6 | `daddr` |
| 27 | receive | TCP IPv6 | `saddr` |
| 42 | send | UDP IPv4 | `daddr` |
| 43 | receive | UDP IPv4 | `saddr` |
| 58 | send | UDP IPv6 | `daddr` |
| 59 | receive | UDP IPv6 | `saddr` |

明确不计：TCP 重传 14/30、TCP 本地拷贝 18/34。发送事件的对端在 `daddr`，接收事件的对端在 `saddr`，这一点与旧 MOF 文档一致，代码按方向选择字段。

每个事件只做一次远端地址匹配和一次原子加法；回调线程不做文件 IO、`GetIfTable2` 或正则匹配。`GetIfTable2`、CSV 写入、ETW 丢失统计查询都在单独的报告线程，每 5 秒一次。

## 6. CSV 列

每行是一个报告窗口。所有 `*_delta` / `*_bytes` 列是本窗口增量；`*_cumulative` 列是进程启动以来累计。

| 列组 | 列 | 说明 |
| --- | --- | --- |
| 时间 | `timestamp_local`, `elapsed_seconds`, `interval_seconds` | 本地时间、启动后秒数、实际窗口秒数 |
| 网卡对照 | `nic_rows`, `nic_rx_delta`, `nic_tx_delta`, `nic_total_delta` | 选中网卡数；`GetIfTable2` 的 `InOctets`/`OutOctets` 窗口增量 |
| 网卡累计 | `nic_rx_cumulative`, `nic_tx_cumulative`, `nic_total_cumulative`, `nic_resets` | 自启动累计；计数器回退次数 |
| 事件健康 | `etw_callback_events`, `etw_parse_fail_events`, `etw_parse_fail_bytes`, `etw_loopback_skipped_events`, `etw_loopback_skipped_bytes`, `etw_provider_error_events` | 回调数、解析失败、跳过回环、provider 错误 |
| 分桶明细 | `tcp_lan_tx_bytes` ... `udp_wan_rx_bytes` | 协议 × 内外网 × 收发的字节数 |
| 分桶汇总 | `etw_lan_bytes`, `etw_wan_bytes`, `etw_total_bytes` | 本窗口 LAN / WAN / 合计 |
| 累计汇总 | `etw_lan_cumulative`, `etw_wan_cumulative`, `etw_total_cumulative` | 进程启动以来累计 |
| 丢事件 | `etw_lost_delta`, `etw_buffers_lost_delta`, `etw_events_lost_total`, `etw_buffers_lost_total`, `etw_query_status` | ETW 会话丢事件/缓冲区；`query_status=0` 为查询成功 |

`etw_total_bytes` 不是 NIC 总字节的等价物：它来自内核网络事件的 `size` 字段，且已排除重传、本地拷贝和默认回环。它用于看趋势和量级，不用于替代 GTM 总数。

## 7. 与 GTM 对比

1. 同一台机器同时运行 GTM 和本工具，GTM 用默认适配器过滤（排除回环/down），本工具也保持默认。
2. 1 天后，把 CSV 的 `nic_total_delta` 全部相加，与 GTM 同一天记录的总字节（注意 GTM dat 是 KB 整数）比较；这一路是同层对照，应该比较接近。
3. 把 `etw_lan_bytes` 全部相加得到 L4/事件层 LAN 量；`etw_wan_bytes` 是同一事件流里的公网量。优先直接看 `etw_wan_bytes`，不要用 `nic_total - etw_lan` 当精确公网数。
4. 如果任一行 `etw_lost_delta` 或 `etw_buffers_lost_delta` 非 0，该行标记不可信；若持续非 0，这次采集不能用于性能结论，应增大 trace buffer 或降低负载后重跑。
5. 若 GTM 配了 `adapter_include` / `adapter_exclude`，本工具用 `--nic-include` / `--nic-exclude` 尽量对齐；两边正则语法不同（Python vs ECMAScript），简单别名/子串模式一致，复杂模式需人工核对 `nic_rows` 和选中别名。

建议同时记录：CPU 占用、运行时长、`etw_lost_total`、`nic_total_cumulative`、`etw_total_cumulative`。这几个数足以判断「长时间常驻是否可接受」。

## 8. 自检清单

在目标机器上先跑 5 分钟短测：

1. 管理员启动，确认输出里 `Selected NICs at start > 0`，且控制台没有任何 `ERROR` 或 `WARN`。三类 WARN（初始 `GetIfTable2` 失败、`SetConsoleCtrlHandler` 失败、ETW 查询失败）任一条出现都算自检不通过，不能把「没有 ERROR」当通过。
2. `ping <内网网关>` 或向内网 NAS 拷贝大文件：`tcp_lan_rx_bytes` / `tcp_lan_tx_bytes` 应明显增长。
3. `curl https://www.example.com` 或公网 iperf3：`tcp_wan_tx_bytes` / `tcp_wan_rx_bytes` 应明显增长。
4. 本机回环 iperf3：默认应体现在 `etw_loopback_skipped_bytes`，不进入 LAN/WAN。
5. 每一行 `etw_query_status=0`、`etw_lost_delta=0`、`etw_parse_fail_events=0`。
6. `nic_total_delta` 与同时段 GTM 的 5 秒增量趋势一致，量级差异可用 KB 取整和采样边界解释。

通过后即可按第 7 节跑 1 天长测。

## 9. 回传与签收

本机没有编译或运行过这个工具，交付不等于验收。目标机器完成后请回传以下证据：

1. `ctest --test-dir build -C Release --output-on-failure` 的完整输出（必须全绿）。
2. 采集启动时的控制台输出（stdout + stderr 原文，含 `Selected NICs at start`、session、output、interval、duration 五行配置）。
3. 完整 CSV；长测至少包含首尾各一行、一天中若干个抽样行。
4. GTM 同日总数（dat 原文或 WebUI 截图）与 `nic_total_delta` 全日合计的对照值。
5. 第 8 节 6 条自检逐项结果，按「通过 / 不通过 / 不适用 + 证据行号」写清。

判定人：运行机器的操作者逐项勾选，需求方确认对照值可接受。只有收到以上回传且无 blocker 项，才把任务 `dev-etw-lan-bucket` 签收为完成；在此之前该任务保持 Open，不把「源码已交付」写成「自检已通过」。

## 10. 已知限制

- 需要管理员权限；ETW real-time session 是机器级资源。程序会先 preflight 查询同名 session：已存在即拒绝启动并提示人工处理，不会像 krabsetw 默认行为那样顺手停掉现有 session。
- `--output` 会先解析成绝对路径，并拒绝路径上任一级（含目标文件本身）的符号链接/重解析点；仍应放在仅管理员可写的目录中，不依赖这个检查防 TOCTOU 竞态。
- 5 秒分桶按报告线程的原子交换边界，不按每个事件时间戳归属；边界附近有秒级偏差，长时间累计不受影响。
- ETW `size` 与 NIC `InOctets`/`OutOctets` 不是同一层：前者不含以太网头、重传和某些本地拷贝；两者只做趋势对照，不做减法定义。
- Hyper-V / WSL / Docker vSwitch、IPsec 隧道、代理类软件会改变可见的远端地址；隧道流量按外层地址分桶。
- `--include-loopback` 只改变 IP 事件口径；若要让网卡对照列也含回环网卡，需另加 `--include-loopback-nic`。
- 本工具没有自动重连：ETW session 被外部停止后不会自行恢复，CSV 会继续写零值行，需人工检查 `etw_query_status` / 事件数。
- 没有接入 auto-qb，也没有任何 commit/push 动作；交付范围仅本目录源码与说明。
