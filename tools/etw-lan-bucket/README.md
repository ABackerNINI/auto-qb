# ETW LAN/WAN 分桶采集小工具交接说明

## 1. 用途与边界

这是独立实验工具，不接入 auto-qb，不修改 GTM，不写 `history_traffic.dat`。

它做三件事：

1. 实时订阅 ETW provider `Microsoft-Windows-Kernel-Network`，只处理 8 个收发事件 ID。
2. 按事件的远端地址把字节数分为 LAN / WAN 两桶，每 5 秒写一行 CSV。
3. 按 GTM 的网卡名单每 5 秒读一次网卡累计字节（名单来自 `GetAdaptersAddresses`，字节数来自 `GetIfTable2`），给出与 GTM 同层、同名单的对照列。

设计目标是判断「ETW 分桶采可行性 + 性能开销 + 与 GTM 总数的量级关系」，不是精确计费工具，也不是生产采集器。

已在目标机器编译并实跑 5 分钟短测、24 小时长测和 2 小时验收采集：Windows 11 专业版 build 26300、VS 2022 Community 17.8（v143）、Windows SDK 10.0.22621、CMake 4.0。长测证明了运行稳定性、开销和网卡对照列与 GTM 一致，但长测所用的版本在 TCP 接收方向取错了对端字段（见第 5 节）。修正后的版本按第 8 节清单加一轮 2 小时采集复核（用户决定以 2 小时替代 1 天），签收以此为依据；记录见 `memory-bank/reports/26-12-13-1104-report-etw-lan-bucket-long-test.html`。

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

`ctest` 只跑纯逻辑自检（CIDR / 事件映射 / 对端字段 / 回环判定 / LAN-WAN 归属 / 双栈对端还原 / 网卡名单 / CSV 列数），不需要管理员权限；它必须通过后才进入采集。

如果那台机器是 VS 2019 Build Tools，把 generator 换成 `"Visual Studio 16 2019"`。krabsetw 头文件用 `#pragma comment` 引入的 `comsuppw.lib` / `comsuppwd.lib` 随 MSVC 核心库装在 `VC\Tools\MSVC\<版本>\lib\x64`，不需要 ATL 组件（VS 2022 17.8 实测，没装 ATL 也能链接）。

产物：

```text
build\Release\etw-lan-bucket.exe
```

必须用管理员权限运行。微软文档写 Performance Log Users 组员也可以建会话，但 build 26300 上该组普通账号不提权启动 `StartTrace` 仍返回拒绝访问（实测，原因未查明），所以按「必须提权」对待。不提权时程序会打印 `ERROR: Need to be an admin` 并以退出码 1 结束，不会留下会话。

网卡别名可能含中文。要把控制台输出看对，先执行 `chcp 65001`；重定向到文件时内容本来就是 UTF-8。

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

内置 LAN 前缀：`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`、`169.254.0.0/16`、`127.0.0.0/8`、`fc00::/7`、`fe80::/10`、`::1/128`。默认即使前缀命中，回环地址也会先被跳过，这与 GTM 默认排除回环网卡的口径一致。组播（`224.0.0.0/4`、`ff00::/8`）与 `100.64.0.0/10` 不在内置前缀里，默认算 WAN；IPv6 全球单播地址的局域网对端（家用 IPv6 常见）也会算 WAN，需要时用 `--lan` 追加。

网卡对照列的名单与 GTM 默认口径一致：只收 `GetAdaptersAddresses` 列出的适配器（也就是 GTM 所用 psutil `net_if_stats()` 的键集），再排除回环名和 down 状态。不能直接加 `GetIfTable2` 全表——它还列出 `以太网-QoS Packet Scheduler-0000`、`以太网-WFP ... Lightweight Filter` 这类轻量过滤实例，字节数与基础网卡完全相同，全加会把同一块网卡算多遍。本机实测：全表 18 行，物理网卡被算 4 遍；按名单只有 3 张，与 GTM 一致。启动时会逐行打印选中的网卡别名，启动后名单每 5 秒重取一次，插拔网卡会被感知。

## 5. 采集口径

只计这 8 个事件 ID：

| ID | 方向 | 协议 | 对端字段 |
| --- | --- | --- | --- |
| 10 | send | TCP IPv4 | `daddr` |
| 11 | receive | TCP IPv4 | `daddr` |
| 26 | send | TCP IPv6 | `daddr` |
| 27 | receive | TCP IPv6 | `daddr` |
| 42 | send | UDP IPv4 | `daddr` |
| 43 | receive | UDP IPv4 | `saddr` |
| 58 | send | UDP IPv6 | `daddr` |
| 59 | receive | UDP IPv6 | `saddr` |

明确不计：TCP 重传 14/30、TCP 本地拷贝 18/34。对端地址在哪个字段是实测出来的（build 26300，对照方法见第 8 节）：TCP 事件两个方向都以本机套接字为视角命名，`saddr` 是本机地址、`daddr` 是对端，所以 TCP 接收事件也从 `daddr` 取对端；UDP 接收事件保持数据包顺序，发送方在 `saddr`。旧 MOF 文档把两个字段笼统写成源地址和目的地址，按“接收一律看 `saddr`”实现时，TCP 下行实际是按本机地址分桶：本机地址是内网段时 IPv4 的 TCP 下行全部进 LAN 桶，本机地址是全球 IPv6 时 IPv6 的 TCP 下行全部进 WAN 桶。

两个补充口径：双栈套接字访问 IPv4 对端时，对端以 IPv4 映射地址 `::ffff:a.b.c.d` 出现，会先还原成 IPv4 再分桶；`--include-loopback` 下回环地址直接计入 LAN，不看前缀表，所以和 `--lan-reset` 同用时也不会被算成 WAN。

每个事件只做一次远端地址匹配和一次原子加法；回调线程不做文件 IO、系统 API 调用或正则匹配。`GetAdaptersAddresses`、`GetIfTable2`、进程 CPU 采样、CSV 写入、ETW 丢失统计查询都在单独的报告线程，每 5 秒一次。

## 6. CSV 列

每行是一个报告窗口。所有 `*_delta` / `*_bytes` 列是本窗口增量；`*_cumulative` 列是进程启动以来累计。

同一个 `--output` 再次启动会续写，不重复写表头。文件已有表头但与当前版本的列不一致时拒绝启动，旧版本留下的 CSV 要换文件名或删掉。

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
| 进程开销 | `proc_cpu_ms_delta`, `proc_cpu_ms_cumulative`, `proc_working_set_bytes` | 本进程用户态加内核态 CPU 时间（毫秒）与工作集字节数；`GetProcessTimes` 按 15.6 ms 计数，短窗口的 delta 多为 0，看长窗口的累计列 |

`etw_total_bytes` 不是 NIC 总字节的等价物：它来自内核网络事件的 `size` 字段，且已排除重传、本地拷贝和默认回环。它用于看趋势和量级，不用于替代 GTM 总数。

## 7. 与 GTM 对比

1. 同一台机器同时运行 GTM 和本工具，GTM 用默认适配器过滤（排除回环/down），本工具也保持默认。
2. 采集结束后，把 CSV 的 `nic_total_delta` 全部相加，与 GTM 同一窗口记录的总字节（注意 GTM dat 是 KB 整数）比较；这一路是同层对照，应该比较接近。要按字节精确对账，读 GTM 数据目录 `state.json` 的 `last_up_bytes` / `last_down_bytes`（同一批网卡的累计计数器），取两个时刻的差，与 `nic_tx_cumulative` / `nic_rx_cumulative` 比。两边各按自己的 5 秒节拍采样，边界不会重合，上行这类突发流量会让短窗口的差值达到一次突发的大小，所以要对整段总量，不要逐行对。`state.json` 只留最新一个采样点，采集期间没留快照时改用 `gtm.log`：每次推送通知记一行 `day=... up=... down=...`，是记日志那一刻的当日累计。同一天内相邻两行相减，与工具在同样两个时刻的累计值比；时刻落在两行之间时，工具的真值在它前后两行的累计之间，GTM 的差值落进这个区间就算对上。
3. 把 `etw_lan_bytes` 全部相加得到 L4/事件层 LAN 量；`etw_wan_bytes` 是同一事件流里的公网量。优先直接看 `etw_wan_bytes`，不要用 `nic_total - etw_lan` 当精确公网数。
4. 如果任一行 `etw_lost_delta` 或 `etw_buffers_lost_delta` 非 0，该行标记不可信；若持续非 0，这次采集不能用于性能结论，应增大 trace buffer 或降低负载后重跑。
5. 若 GTM 配了 `adapter_include` / `adapter_exclude`，本工具用 `--nic-include` / `--nic-exclude` 尽量对齐；两边正则语法不同（Python vs ECMAScript），简单别名/子串模式一致，复杂模式需人工核对 `nic_rows` 和选中别名。

长测结束后读 CSV 末行即可：`elapsed_seconds`（运行时长）、`etw_events_lost_total`、`nic_total_cumulative`、`etw_total_cumulative`、`proc_cpu_ms_cumulative`（除以运行秒数得单核占用）、`proc_working_set_bytes`（与首行比看有没有增长）。这几个数足以判断「长时间常驻是否可接受」。

## 8. 自检清单

在目标机器上先跑 5 分钟短测：

1. 管理员启动，确认输出里 `Selected NICs at start > 0`，且控制台没有任何 `ERROR` 或 `WARN`。三类 WARN（初始网卡表读取失败、`SetConsoleCtrlHandler` 失败、ETW 查询失败）任一条出现都算自检不通过，不能把「没有 ERROR」当通过。
2. 用 TCP 访问局域网设备，例如把 `curl http://<内网网关>/` 连续执行几十次，或向内网 NAS 拷贝大文件：`tcp_lan_rx_bytes` / `tcp_lan_tx_bytes` 应明显增长。`ping` 是 ICMP，不在这 8 个事件里，不能用来验证。再向网关查几十次 DNS（`nslookup example.com <内网网关>`），`udp_lan_rx_bytes` 应增长。
3. `curl -4 https://www.example.com` 或公网 iperf3，再用 `curl -4` 下载一段几 MB 的公网文件：`tcp_wan_tx_bytes` / `tcp_wan_rx_bytes` 应明显增长，`tcp_lan_rx_bytes` 不应跟着涨。必须用 `-4` 强制 IPv4：本机 IPv6 可用时下载会走 IPv6，而取错字段的实现会把 IPv6 下行算成 WAN，不强制地址族时这一条会假通过；本机 IPv6 可用时再用 `-6` 重复一次。向公网 DNS（如 `nslookup example.com 223.5.5.5`）查几十次，`udp_wan_rx_bytes` 应增长。
4. 本机回环 TCP 传输（回环 iperf3，或任意 `127.0.0.1` / `::1` 上的本机服务）：默认应体现在 `etw_loopback_skipped_bytes`，不进入 LAN/WAN。这个数对收发各记一次，约为实际发送量的两倍。
5. 每一行 `etw_query_status=0`、`etw_lost_delta=0`、`etw_parse_fail_events=0`。
6. `nic_total_delta` 与同时段 GTM 的 5 秒增量趋势一致，量级差异可用 KB 取整和采样边界解释。

通过后即可按第 7 节跑长测；验收采集的时长以需求方约定为准，本项目为 2 小时（见第 1 节）。

## 9. 回传与签收

交付不等于验收。目标机器完成后请回传以下证据：

1. `ctest --test-dir build -C Release --output-on-failure` 的完整输出（必须全绿）。
2. 采集启动时的控制台输出（stdout + stderr 原文，含 `Selected NICs at start`、session、output、interval、duration 五行配置）。
3. 完整 CSV；至少包含首尾各一行，采集超过几小时另附若干抽样行。
4. GTM 同窗口的总数（dat 原文、`state.json` 快照或 WebUI 截图）与 `nic_total_delta` 合计的对照值；短于一天的采集用同日 GTM 当日计数的首尾差。dat 每行是 `YYYY/MM/DD 上行KB/下行KB`，按 KiB 向下取整，且按自然日统计，与采集窗口不对齐时只能看量级。
5. 第 8 节 6 条自检逐项结果，按「通过 / 不通过 / 不适用 + 证据行号」写清。

判定人：运行机器的操作者逐项勾选，需求方确认对照值可接受。只有收到以上回传且无 blocker 项，才把任务 `dev-etw-lan-bucket` 签收为完成；在此之前该任务保持 Open，不把「源码已交付」写成「自检已通过」。

## 10. 已知限制

- 需要管理员权限；ETW real-time session 是机器级资源。程序会先 preflight 查询同名 session：已存在即拒绝启动并提示人工处理，不会像 krabsetw 默认行为那样顺手停掉现有 session。
- `--output` 会先解析成绝对路径，并拒绝路径上任一级（含目标文件本身）的符号链接/重解析点；仍应放在仅管理员可写的目录中，不依赖这个检查防 TOCTOU 竞态。
- 5 秒分桶按报告线程的原子交换边界，不按每个事件时间戳归属；边界附近有秒级偏差，长时间累计不受影响。ETW 事件约每秒批量送到用户态，一次大流量传输会被分到相邻两行。
- 分桶只看对端地址。经本机自己的非回环地址访问本机服务的流量不上网卡，但会按对端前缀归入 LAN 或 WAN。
- ETW `size` 与 NIC `InOctets`/`OutOctets` 不是同一层：前者不含以太网头、重传和某些本地拷贝；两者只做趋势对照，不做减法定义。
- Hyper-V / WSL / Docker vSwitch、IPsec 隧道、代理类软件会改变可见的远端地址；隧道流量按外层地址分桶。
- `--include-loopback` 只改变 IP 事件口径；若要让网卡对照列也含回环网卡，需另加 `--include-loopback-nic`。
- 本工具没有自动重连：ETW session 被外部停止后不会自行恢复，CSV 会继续写零值行，需人工检查 `etw_query_status` / 事件数。
- 提交 `e75b6b53c` 及更早的版本在 TCP 接收方向读的是 `saddr`，实际按本机地址分桶：本机地址是内网段时 IPv4 的 TCP 下行全部被算成 LAN，本机地址是全球 IPv6 时 IPv6 的 TCP 下行全部被算成 WAN。那些版本产出的 CSV 里，`tcp_lan_rx_bytes` 与 `tcp_wan_rx_bytes` 两列不能用于内外网拆分；TCP 上行两列和 UDP 各列不受影响。
- `timestamp_local` 取自系统时钟，系统校时会直接体现在时间戳上（实测 24 小时内被回拨两次、各 1 秒）；算时长或速率用 `elapsed_seconds`。
- 没有接入 auto-qb；范围仅本目录源码与说明。
