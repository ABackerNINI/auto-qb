# 26-10-04-webui-qb-traffic-storage — qB 流量历史存储压缩与「速度 0 vs 断线」语义

**Status:** Done
**Added:** 2026-10-04 06:58
**Updated:** 2026-10-04 09:57
**Summary:** 用户报两问题: ①qb 流量速度 0 被记录为「断线无数据」②压缩流量记录文件/提高保存密度(速度 0 是常态可压缩, 时间高重复可「开始时间+间隔」推算, 注意配置可改)。三路子智能体网络调研 + 本仓代码取证完成, 调研报告 [26-10-04-0636](../reports/26-10-04-0636-report-qb-traffic-storage.html) 落文; 用户拍板「按推荐的方案」(B · v2 零值行程行)后, 实施计划 [26-10-04-0721](../plans/26-10-04-0721-plan-qb-traffic-v2-zrow.html) 落文: z 行型 + 开放行程五触发(新增 600s 时间刷新 R1 / null 先封口 R2 / 头行升级时机 R3) + 读侧覆盖展开 + 前端三态文案, 五阶段派发 ≈3.5-5 人日, 零新配置键, API 形状不动。P1-P5 已于 2026-10-04 全部完成(分支 feature/traffic-v2-zrow, 9b7c1bf7), test.full 2497 passed + 4 skipped / 覆盖率 99%; 实测压缩比 raw 段空闲 16.4-17.9x(目标 ≥5x 达标)、全文件 2.98x(估算 3.5-5x 偏高, hour 段地板占比高于估算, 详见进度日志); 悬停渲染等真机条目待 dev.run 核对。
**Topics:** torrent-traffic-stats

## 原始请求

调研成熟的解决方案，解决以下问题，写一份详细的报告（调研可交给子智能体）：
- qb 流量速度 0 被记录为「断线无数据」
- 压缩流量纪录文件大小，提高保存间隔。速度为 0 是常态可据此压缩；时间也是高重复信息，可考虑保存开始时间+间隔、之后推算，注意配置可能更改。

执行口径：先确定如何保存流量历史，对比方案优劣；暂时不考虑二进制形式保存（可调研对比供以后选择）；然后在此基础上解决问题一。

## 思考过程与决策

- **现状取证**（代码事实，报告 §02）：v1 行式 dat 逐点落盘（`raw,<ts>,<4列>`，null 行全空），全局恒采（0 也写行）、单种活跃过滤（`dlspeed>0 or upspeed>0` 才采，空闲零行，方案C刻意拍板）；读侧空桶=null=断线语义；组图借 global.dat 区分真空闲/停机（单种图做不到）；前端 spanGaps:false + 悬停「断线 · 无数据」(drawer.html:115)。
- **问题一根因**（报告 §03）：主因 = 单种活跃过滤的语义倒挂（最大量常态观测落入异常编码）；次因 = tooltip 文案二义 / 间隔配置变更旧段变稀伪断线 / 全局活跃段偶发抖动缺口。全局与组图的 0 线语义本就正确，问题收敛在单种。
- **调研横向结论**（报告 §04）：工业界 0 与无数据严格二分（Prometheus stale marker / RRD heartbeat / Netdata gap 点 / Grafana null 三选项 / 状态页三态）；qB 生态（qB 桌面 / VueTorrent / Flood / Deluge）全部定频推 0 样本，唯一同构先例 ruTorrent trafic 固定桶把空闲渲染成 0，无任何先例把空闲画成缺口。
- **存储决策**（报告 §05-06）：推荐 **v2 零值行程行**（`z,<start>,<end>,<dl_total>,<up_total>`，开放行程内存延伸、三触发封口[非零样本/小时封口/120 样本上限]，读侧覆盖展开）。压缩主力是零值行而非时间戳列（后者仅占 ~23%），z 行自带时间边界 → 免疫间隔配置变更；用户提案「开始时间+间隔推算」的工业版（段头隐含时间戳）成立但文本下仅 +20% 且与坏行容错相抵 → v3 备选。JSONL 反向 2.6x 排除；整文件 gzip/zstd 失去可 grep 性不采用；二进制留档（SQLite 最低成本 / Gorilla 最高密度 / Parquet 只适合归档导出 / RRD-Whisper 对空闲零收益）。
- **关键拍板点**（留给实施计划）：①单种行程开启条件建议「已有数据文件或已开行程才记 0」（防从未传输种子击穿文件数三闸，语义=动过才画 0 线）；②前端第一版只改文案不动 API 形状；③全局活跃段 spanGaps 阈值默认不做。

## 实现计划

实施计划已落文：[plans/26-10-04-0721-plan-qb-traffic-v2-zrow.html](../plans/26-10-04-0721-plan-qb-traffic-v2-zrow.html)（Open，落地权威——与报告冲突以计划为准）。五阶段派发：
1. P1 存储层 v2：头行版本门闩（双读单写 + R3 升级时机）+ z 行型格式化/解析/坏行校验 + append_z_run + z 感知 hour 聚合（traffic_store.py）。
2. P2 采样器开放行程：行程结构 + 五触发（非零/null 先封口 R2/600s 刷新 R1/120 上限/小时 flush-all）+ 单种开启条件 has_entry（traffic_sample_mod.py）。
3. P3 读侧展开：栅格覆盖语义（相交即覆盖/混桶 raw 优先）/ totals 续链 / 组空态判据补 zruns（traffic_grid.py + traffic_qb.py 一行）。
4. P4 前端三态文案：0 桶状态行 / 缺口合并文案 / 图例 hint / 空态文案（drawer.html + qb_traffic_chart.js）。
5. P5 收尾：报告 §8.3 五条验收 + 实测压缩比入基线切片 + 文档回写。
计划对报告的三处修正（R1/R2/R3）见计划 §00；压缩比口径修正为全文件 ≈3.5-5x（raw 段 ≈20x, hour 段是地板）。

## 子任务状态表

| # | 子任务 | 状态 | 产出 |
|---|---|---|---|
| 1 | 本仓代码取证（采样/存储/读侧/前端全链路） | Done | 报告 §02-03 |
| 2 | 三路子智能体外部调研 | Done | 报告 §04, §09 |
| 3 | 存储方案对比与推荐设计 v2 | Done | 报告 §05-06 |
| 4 | 问题一修法设计（v2 之上） | Done | 报告 §07 |
| 5 | 用户拍板（z 行方案 / 三个拍板点） | Done | 2026-10-04 用户「按推荐的方案」= 采纳 B + 报告三项建议 |
| 6 | 实施计划（plans/） | Done | [26-10-04-0721](../plans/26-10-04-0721-plan-qb-traffic-v2-zrow.html)（Open, 含 R1/R2/R3 修正） |
| 7 | v2 实施 + 测试 + 基线 | Done | 计划 [26-10-04-0721](../plans/26-10-04-0721-plan-qb-traffic-v2-zrow.html) P1-P5 (Done): 分支 feature/traffic-v2-zrow 五提交 dfb1abf3..9b7c1bf7, 基线切片 [26-10-04-0957](../testing/baselines/attachments/26-10-04-0957-qb-traffic-v2-done.md) |

## 进度日志

- 2026-10-04 06:47 调研轮完成：报告 [26-10-04-0636](../reports/26-10-04-0636-report-qb-traffic-storage.html) 落文（dark 单文件 HTML，doc-topic torrent-traffic-stats）。三路子智能体并行网络调研 + 本仓代码取证；test.full 因报告入池触发索引守卫红（预期），kb.index 重建后复跑记录基线。零代码改动，未提交。
- 2026-10-04 07:25 用户拍板「按推荐的方案」（= 报告 §05 候选 B · v2 零值行程行，三个拍板点随推荐答案采纳）；实施计划 [26-10-04-0721](../plans/26-10-04-0721-plan-qb-traffic-v2-zrow.html) 落文（Open）。计划对报告三处修正：R1 行程 600s 时间刷新封口（0 平线落盘延迟 ≤1h → ≤10min，治「活跃→停止后图尾缺口文案误标」）；R2 null 点先封口再写空值行（防 z 覆盖横跨断连期把未知虚标为 0）；R3 双读单写升级时机（v1 文件首次 z 追加或重写时升头行，「未升级不追加 z」为硬不变式）。压缩比口径修正：全文件 ≈3.5-5x（hour 段 40KB 是地板），raw 段空闲 ≈20x。零代码改动，未提交，待用户开工指令。
- 2026-10-04 09:57 P1-P5 实施完成（分支 feature/traffic-v2-zrow, 五提交 dfb1abf3..9b7c1bf7, 计划状态改 Done）。P1a/P1b 存储层 v2（z 行型 + 头行双读门闩 + append_z_run + R3 升级 + z 感知聚合）；P2 采样器开放行程（五触发 + has_entry 单种开启条件）；P3 读侧覆盖展开（z 覆盖 0 平线 + totals 续链 + 组空态判据补 zruns）；P4 前端三态文案（悬停 0 桶状态行「0 B/s · 空闲/做种中」/ 缺口合并文案 / 图例 hint / 空态收窄）。五条验收核对：①③ 桩级达标（0 平线经 test_traffic_grid::test_zrun_coverage_expansion / test_read_series_z_grid_expansion_end_to_end 还原 (0,0)；压缩比实测见下）；②④⑤ 引用既有用例（test_disconnect_seals_run_before_null_r2 / test_interval_change_mixed_series_sparse_active_and_zline / test_restart_loses_at_most_one_open_run + test_append_flush_kill_window_at_most_one_row）；悬停渲染三皮肤目检待真机（dev.run --dry-run 需真实 qB）。实测压缩比（一次性脚本, 真实写路径构造, 双侧解析零坏行）: 纯空闲 24h@30s raw 段 2880 零行 64.7KB vs 144 z 行 3.9KB = **16.4x**；典型工况（10 种子 1 活跃 2h）空闲段 2640 零行 108.3KB vs 132 z 行 6.1KB = **17.9x** —— 判据 3 目标 raw 段 ≥5x 达标；全文件（24h raw + 30d hour）154.0KB vs 51.7KB = **2.98x**, 低于估算 3.5-5x：估算把 v1 全文件上界 155-205KB 当分母（实际典型工况落 154KB 下沿）且 v1 零行实际字节偏短（115KB 估算偏高, 实测 64.7-108KB）。test.full **2497 passed + 4 skipped, 31.50s, 覆盖率 TOTAL 99%**（14677 语句 / 152 未覆盖 / 4964 分支 / 112 partial）, 基线切片 [26-10-04-0957](../testing/baselines/attachments/26-10-04-0957-qb-traffic-v2-done.md)。未提交（待用户「提交」指令）。
