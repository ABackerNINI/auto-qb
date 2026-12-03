# 7210 passed + 8 skipped —— WEB UI 治理 P3a atlas 间距 codemod

> 摘要: WEB UI 治理 P3a atlas 间距 codemod
> 基线时间: 2026-12-03 16:03

## 验收数字

```
TOTAL                                                31919  31919     0%
7210 passed, 8 skipped in 345.32s (0:05:45)
```

## 本改动面

- P3a（S2b 第一批）：atlas/css/components.css、dialogs.css、views.css 把 432 处间距字面量迁到 --sp-* 令牌（就近取档 4/8/12/16/20/24/32/48；0 值/负值/1px/calc()/272px 动画预留/守阵硬钉值保留字面量）。style.css 只有 2 处 0 值未改。
- tests/unit/fixtures/typography_ratchet_baseline.json：files 段只 atlas 间距条目下调 432、_meta.totals 同步（all 3524→3092→3093、spacing 2708→2276→2277，末次 +1 为 F1 修复的 6px 特例回退）。用守阵 _TYPRO_PROP_RE 同口径复核 files 段与 _meta 逐项相等。
- 评审 F1 minor：排除态 chip `padding: 0 6px` 被迁成 8px 破坏盒尺寸守恒（新增 1px border 需 6px 抵消），已回退为 6px 特例、同步基线；正确率面子代理发现，编排者独立核实。
- dev.e2e relocate-pair-row-height 4 passed（四皮肤 pair 行高不变量绿）；test.full 数字与上切持平。
