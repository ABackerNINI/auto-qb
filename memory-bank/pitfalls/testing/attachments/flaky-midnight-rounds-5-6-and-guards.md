# 跨零点 flaky · 五次/六次实证与守阵详情(外迁)

> 摘要: `pitfalls/testing/flaky-midnight-daycount.md` 的第五 / 第六次实证原文与 P1 第 6 个 AST 扫描器守阵详情外迁存档; 正文原样照搬, 标题降一级以避开坑档条目扫描。
> 触发: 默认 epoch, 本地钟点, 跨时区, 滚动窗, 桶数翻转, 边界秒, 响应全等, 尾桶错位, 端点时钟, 双面钟, _freeze_traffic_endpoint_clock, 第 6 个 AST 扫描器, flaky_allowlist

> 相对链接整体下移一层(本文件在 `pitfalls/testing/attachments/`); 第二 / 第四次实证仍在 [flaky-midnight-rounds-2-4.md](flaky-midnight-rounds-2-4.md)。

## 2026-11-03 五次实证: 冻结 epoch 的**默认值**在其他时区落到日界前(不是 ts+i 循环)

- **触发**: 用例用固定时钟 `_Clock()`(默认 `1_700_000_000.0`)派生 `h1 = now // 3600 * 3600` / `h2 = h1 + 3600`,
  再以 `h2 + 3610` 作封口水位; 本机 UTC+8 下本地钟点 06:13(同日), CI 的 ubuntu / win32 两个 runner 均为 UTC,
  本地钟点 22:13 ⇒ 水位跨本地午夜, `_agg_flush_series` 的**日封口**提前触发。
- **判别**: 失败签名 `agg.day_hours == 0`(期望 2)、`month_days` 恰一行 `cov_s=3600`、`day_epoch=None` ——
  生产按小时/按天语义**正确**, 是"同日多 hour"用例前提在另一个时区不成立。**别**去改日封口条件。
- **处置**: 时钟钉在**本地正午** `_Clock(now=_w5_ts(2026, 6, 15, 12, 0, 0))`(与 0013 轮正午锚点同口径),
  前后各 12h 余量、跨时区恒同日; 不要用 `int(time.time())` 现时刻。
- **守阵**: `tests/unit/test_traffic_sample_store.py::test_w5_ingest_acc_same_day_multi_hour`; 红验 = `TZ=UTC` 下旧写法必红
  (实测 `day_hours=0`), 改后绿; 本机 UTC+8 下两版都绿, 只在本机跑等于没验。
- **为什么没命中**: 第一眼把"固定时钟"当成"时刻无关", 没算默认 epoch 在**目标时区的本地钟点**
  (`1_700_000_000` 在 UTC = 22:13, 离日界仅 1h47m); 本机 UTC+8 恰好离日界 17h+, 掩盖了这条。
  下次看到用例内固定 epoch, 先问一句**该 epoch 在 CI 时区的本地钟点离日界多远**。

## 2026-11-03 六次实证: 滚动窗栅格桶数在边界秒翻转(跨请求比较响应全等必红; 复发 3)

- **触发**: 用例两次 GET 同一 raw 段窗端点(`window=5m`)之间执行落盘, 断言响应逐点全等
  (`assert body == live_body`)。栅格是滚动窗 `[now-300, now)`, 桶数 = `ceil((now - floor(now-300))/30)`:
  `now % 30 == 0`(恰在边界秒)时开放桶 `[now, now+30)` 覆盖为 0 被省略 = **10 桶**,
  下一秒 `r > 0` 又补回 = **11 桶** —— 第二次响应在尾部多一个空桶, `meta` 不变(`stale=False`)。
  失败签名: `points`/`totals` 长度差一, pytest 列表 diff 显示中部插入一个 `None`(对齐渲染位置,
  实际差异在尾部); 本机(Windows)请求间隔亚秒恒绿, CI 慢一点才有概率触发。
- **判别**: 是**用例假设**而非产品缺陷 —— `build_grid(window, now)` 的滚动窗语义与
  "欠覆盖桶不出现" 都正确; 与快照/flush 去重、stale 降级无关(两次响应数据点完全一致, 只差尾部空桶)。
- **处置**: 入口钉钟 `now = int(time.time()); monkeypatch.setattr(time, "time", lambda: float(now))` ——
  服务端 `_grid`(traffic_qb.py)与用例同读 `time.time()`, **钉一次双边生效**, 三次请求同一栅格;
  不要改成"只比有效桶/放宽长度语义"(会放掉快照与 flush 竞态不重不漏的判别力)。
  守阵: 受控时钟取 `r=0/5/29` 三档(边界秒、边界后、边界前)三次请求逐点全等均绿;
  红验: 允许时钟在两次请求间推进 5s(从 `r=0` 到 `r=5`)即复现尾部多一个 `None`。
- **为什么没命中(复发 3)**: 0024 与 2026-10-22 两轮只把"周期边界"理解成自然日/窗口起点
  (`now-600` 跨日、`base` 派生量), 没把它推广到**桶宽取整**本身: 任何
  `ceil((t1 - floor(t0)) / interval)` 形状的栅格, `t1 % interval == 0` 与 `> 0` 是两种桶数形态。
  下次写"多次请求响应必须全等"的用例, 先问一句**两次请求之间时钟是否冻结**;
  凡是滚动窗端点(`/api/traffic/qb/*` 的 raw 段), 一律钉钟再比全等。
- **补(同轮, 复发 4): 尾桶定位类同族** —— `points[-1]`/`[-2]`/`totals[-1]` 取自
  `build_grid(now).last`, 端点另行现读墙钟: 整点/零点跨过即尾桶前移一格/一天。
  处置改为 **B(只替换端点模块时钟对象)**: `tests/webui_helpers._freeze_traffic_endpoint_clock`
  把 `traffic_qb.time` 换成固定钟(测试进程其它 `time.time` 不冻), 三条用例各接一行。
  红/绿实证(双面钟: 用例帧读边界前 B-1, traffic_qb 帧读边界后 B+1):
  `3d/group_30d` 旧写法 `assert None == {'t': <昨日开放小时>}`(行 189/295),
  `6mo` 旧写法 `assert None == {'t': <昨日日界>}`(行 228); 接 B 后三条全绿。
  判别口诀: 断言量若来自**用例侧边界推导**(尾桶/长度/全等), 端点时钟必须与用例同源;
  若只用**绝对桶键**查找(带 ≥1 桶余量), 跨边界无害, 不必钉。

## 守阵详情(P1, 计划 26-12-03-1310 §03 S3 / §04 S3)

- `tests/unit/test_flaky_timing_guards.py` 增第 6 个 AST 扫描器: 拦未配 `v4_day_epoch` / 钉钟的跨天喂数、默认 epoch、跨响应全等、尾桶断言; 复用 `flaky_allowlist.py` 保留真钟用例。
- 验收口径: 合成红验探针证明撤掉冻结即红; `TZ=UTC` 下全量绿。
- 以上守阵覆盖的逐轮现场即本文件前两节; 一次 / 三次实证见 [flaky-midnight-rounds-1-and-3.md](flaky-midnight-rounds-1-and-3.md), 二次 / 四次实证见 [flaky-midnight-rounds-2-4.md](flaky-midnight-rounds-2-4.md)。
