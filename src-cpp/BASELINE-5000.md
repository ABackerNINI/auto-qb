# Python 版 5000 合成种子真机基线

生成时间（UTC）：2026-12-23T23:16:15+00:00

本报告由 `src-cpp/tools/baseline_5000.py` 在白名单测试 qB `56590`（v5.2.3）与真实 Python 产品 `0.2.0` 上采集。种子为 **metadata-only / no-data** 的 `real-fake` 合成种子（单文件 256 KiB，本机 LAN 地址的死 tracker 端口），未写入约 1.25 GB 载荷；因此本结果反映控制面、状态存储、API 序列化与规则调度，不代表真实 BT 下载/上传吞吐或磁盘写入带宽。

历史 `memory-bank/testing/sim-5000.md` 是独立 HTTP 仿真服务端的口径参考（如首轮 14.4 s、约 10.6 tasks/s），**不是本次真机数字**；下表均为本次真实 qB + Python 产品实测。

## 1. 关键结果

| 指标 | 10 种子空闲档 | 5000 种子满载档 |
| --- | ---: | ---: |
| RSS 常驻中位数（末 10 s 窗口） | 73.1 MiB | 166.5 MiB |
| RSS 采样峰值（全进程） | 74.5 MiB | 170.5 MiB |
| 首次 `/api/state` 200（相对产品启动） | 2.091 s | 2.119 s |
| 产品 store 首轮灌齐种子数（首份视图） | 2.12 s（10） | 3.06 s（5000） |
| 首轮 tracker 详情补全（代理计数） | 未采集（该阶段未启用记录代理） | 158.27 s / 5000 次 |
| 优雅退出后 state 活动片字节 / 规则历史 | 75 / 0 | 75 / 0 |

直接 qB 全量 `sync/maindata?rid=0`：0.409 s，响应 8400034 字节，解析种子 5000。

### `/api/state?rid=-1` 全量延迟（满载稳态）

样本数 30（另丢弃 1 次预热）；响应体中位数约 10180218.0 字节。

| min | p50 | p95 | p99 | max | mean |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 90.941 ms | 112.147 ms | 125.294 ms | 132.388 ms | 132.388 ms | 112.936 ms |

### 规则任务吞吐

规则 `baseline_rules.baseline_all` 条件为 `size>=1KiB`，动作为 `add_tags:cpp-baseline-rule`；实际配置 `main_tick=2S`、`max_tasks_per_tick=20`，按每 tick 上限换算的标称速率 10.0 tasks/s（不是实测完成速率）。

- 测量窗口：35.167 s；窗口内新增打标种子 126；实测完成速率 **3.583 tasks/s**。
- warm-up 起点标签数 23，窗口结束标签数 149；首轮 tracker 补全耗时 155.206 s（不计入吞吐窗口）。
- 测量窗口结束时产品日志正则匹配 `动作[add_tags] 成功` 156 行；规则异常 0、Traceback 0。
- 优雅退出后复制的完整 `rule/product.log` 简单子串计数为 159；代理最终记录 158 个 addTags、state 中 `exec_history=158`。各计数时点不同，停止阶段可能仍有最后动作/状态写入；因此窗口速率以 qB 标签差为准，总动作量同时保留日志、代理与 state 三个口径。
- 代理记录 addTags 请求 158 次、写批次 16 个；批间隔中位数 2.674 s、最大 18.279 s（批次按 >1 s 间隔切分）。按首末请求墙钟跨度 56.509 s 折算约 2.796 actions/s，包含启动等待、批次间隔和尾段，不是测量窗口内的稳态速率。
- 规则阶段退出后 state 为 schema5 分片目录：活动片 110052 B、19 个文件（含备份/旧版），`exec_history=158`、`rule_traces=158`；`manifest.json` 与 `rules.v2.json` 已复制到该阶段结果目录。

### 同步/节拍观测

轻量代理在满载阶段仅记录到 1 个完整 `sync/maindata` 响应，无法计算请求间隔；配置值 `sync_interval=2S` 不能代替实测节拍。首轮 tracker 补全、qB 长轮询或产品主循环阻塞都可能使后续请求在采样窗口结束前未完成；现有轻量代理没有单独记录请求开始时间，因此未进一步归因。

产品未在 `/api/status` 暴露主循环内部 tick 耗时或漂移计数器，因此这里报告的是外部可观测的 qB 同步请求节拍与规则写批次节拍；不能把它等同于内部 `main_tick` 调度漂移。规则吞吐的批次间隔可作为主循环节拍的间接证据。

## 2. 测量方法与样本口径

- 种子：5000 个，单文件 256 KiB，`build_stream` 生成的元数据种子，`real-fake` 标签、本机 LAN 地址死 announce 端口、保存到内存盘 R: 的独立目录；不写载荷。
- RSS：每 0.2 s 用 `psapi.GetProcessMemoryInfo` 读取真实 Python 子进程（PID 取自 `state.lock.meta.json`）；常驻值取停止前最后 10 s 样本中位数，峰值取整个产品生命周期的 `PeakWorkingSetSize`。采样间隔可能漏掉极短尖峰。
- 启动：产品进程 `Popen` 后首次 HTTP 200 且 JSON 可解析的 `/api/state?rid=-1` 相对耗时；Web 日志就绪时间另列。
- 首轮灌入（首份视图）：`/api/state?view=torrent` 中种子数首次达到目标的耗时；该视图在首轮 qB 全量同步后提前发布，**不包含**后续逐种子tracker 详情补全。
- Tracker 补全：通过轻量代理统计 `/torrents/trackers` 调用数达到种子数的墙钟耗时；真实产品在这一首轮刷新中同步完成 tracker 域名匹配、规则任务创建等阶段，因此规则 warm-up 也可能等待该补全。
- 全量 state 延迟：tracker 补全完成后再等待约 8 s，顺序发起 30 次请求（另 1 次预热丢弃），客户端 `perf_counter`；不并发，避免把 HTTP 并发排队混入单请求延迟。
- 规则吞吐：先等待 tracker 补全及最多 420 s 的 warm-up（20 个标签），再以 qB `/torrents/info?tag=...` 的标签计数差作为完成动作数；测量窗口目标为新增 200 个或最长 35 s。它是完成速率，不是命令入队速率。若 warm-up 超时，报告不会把零标签解释为稳态吞吐，而会保留阶段日志。
- state 落盘：产品优雅退出后汇总 `data/state.json` 或当前版本的 `data/state.json.d/` 分片目录，记录活动片字节数、全部文件字节数、SHA256、`exec_history` 与 `rule_traces` 条目数；备份和旧版本片单独列示，但不重复计入当前规则历史。规则阶段的 `manifest.json` 与 `rules.v2.json` 始终复制；整片目录超过 10 MiB 时不复制原始 torrent 片。
- 所有时间均为墙钟；机器为 Windows 11、回环 qB，未做网络或磁盘载荷压测。

## 3. 环境指纹

```json
{
  "python": "3.13.18",
  "platform": "Windows-11-10.0.26300-SP0",
  "cpu_identifier": "AMD64 Family 25 Model 97 Stepping 2, AuthenticAMD",
  "cpu_logical_count": 32,
  "total_physical_bytes": 12883726336,
  "available_physical_bytes": 4711890944,
  "memory_load_percent": 63,
  "disks": {
    "C:\\": {
      "total_bytes": 106059264000,
      "free_bytes": 16970231808
    },
    "R:\\": {
      "total_bytes": 10718539776,
      "free_bytes": 10007769088
    }
  },
  "qb": {
    "port": 56590,
    "version": "v5.2.3",
    "exe": "C:\\Programs\\qBittorrent-testing2\\qbittorrent.exe",
    "connection": "firewalled"
  },
  "product_version": "0.2.0",
  "config": {
    "main_tick_s": 2.0,
    "sync_interval_s": 2.0,
    "state_save_interval_s": 30.0,
    "max_tasks_per_tick": 20
  },
  "seed": {
    "count": 5000,
    "idle_count": 10,
    "size_bytes_each": 262144,
    "no_data": true,
    "save_root": "R:\\qbt-fake\\cpp-baseline",
    "announce": "http://192.168.110.132:1/announce",
    "tag": "real-fake",
    "rule_tag": "cpp-baseline-rule"
  }
}
```

## 4. 原始数据与复跑

- 结构化结果：`results\baseline-5000/report.json`（本 Markdown 由同一脚本生成）。
- 逐阶段/采样明细：`results\baseline-5000/<phase>/`（派生配置、产品日志、state 摘要）与同级 `*_proxy_entries.json`。
- 以上 `results/` 均为本地运行产物（已 gitignore、不入库），由 `baseline_5000.py` 复跑重生成。
- 复跑：

```powershell
.venv\Scripts\python.exe src-cpp\tools\baseline_5000.py
```

默认开始前清理 `real-fake` 种子与 R: 自建目录，结束后再次清理并优雅关闭测试 qB；可用 `--keep-qb`、`--keep-work`、`--no-cleanup` 保留现场。
