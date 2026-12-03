# 时间戳统一到分时, 展示层的截戳函数也要改 —— 数据源合规不等于显示合规
> 摘要: 统一制品时间戳精度时, 只改生成侧/守卫侧的正则与元数据还不够 —— 数据读取层若另有"展示截到日期"的派生函数, 会把已合规的 HHMM 在渲染前截回 date-only, 机检全绿而用户看到旧精度。
> 触发: 时间戳统一到分, 精度改造, HHMM, 展示截戳, 截到日期, kb.nav 仍显示日期, 迁移后仍只显示到日期, 渲染层精度回退
**Refs:** memory-bank/tasks/26-12-03-0451-memory-bank-timestamp-minute-unify.yaml

## 触发
把 KB 制品时间戳从 date-only 统一到 4 位到分(HHMM)后, `kb.nav` 台账里 313 份计划 + 86 份报告仍只显示到日期(共 399 件), 而 issue / task 与「更新时间」列都已到分。

## 判别
- 数据源侧全绿: 488 件改名完成, `doc-added` / `doc-updated` meta 798 处合规, `timekit` / `check_doc_templates` 正则已切 HHMM, `kb.check` / `kb.docmap` 全绿 —— 但显示不对。
- 顺着显示链路往上找: `kb.nav` 数据来自 `nav_data.collect_nav()` → `gen_doc_map.collect()`；后者对 plans/reports 的 `stamp` 调了 `_date_stamp()`(2026-09-28 的旧展示口径), 只保留 `stamp[:8]`, 把 meta 里的 HHMM 截成 `YY-MM-DD`。
- 关键判别: 精度改造的落点清单只列了生成器与守卫正则, 漏了"消费/展示层的派生函数"。凡有 `[:8]` / `截到日期` / 精度降级的形状, 都是漏改候选。

## 处置
- 删除展示层截断(`gen_doc_map._date_stamp()`), `doc-added` 原样透传, 缺失回落文件名前缀戳；在改动处留 why 注释标明旧口径作废。
- 守阵要在**两层**同时钉住: `gen_doc_map.collect()` 本体 + `nav_data.collect_nav()` 的 enrich 结果, 防"只改一层"的假绿；断言用 `len(stamp) == 13` 这样的形状判据, 不用值相等(值与具体夹具绑死)。
- 改完复扫真实数据: 台账戳 date-only 计数必须归零(本例 399 → 0), 不能只靠桩测试绿。
- 同类迁移的统一口径: 盘点落点时把"读取/渲染/导出"侧同搜一遍(`grep` 精度降级形状), 别只盯写入侧。
