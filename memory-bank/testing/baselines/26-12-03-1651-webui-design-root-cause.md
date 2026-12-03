# 7210 passed + 8 skipped —— WEB UI 治理 P3b console 间距 codemod + chip 守恒修复

> 摘要: WEB UI 治理 P3b console 间距 codemod + chip 守恒修复
> 基线时间: 2026-12-03 16:51

## 验收数字

| 项 | 实测 |
| --- | --- |
| TOTAL | 31919 / 31919 (0%) |
| 汇总 | 7210 passed, 8 skipped in 199.69s (0:03:19) |

`commands run test.full -- --reason "WEB UI 治理 P3b console 间距 codemod 涉码轮全量复核"` 实测输出誊写。与上轮 P3a 基线（7210 / 8）持平。

## 本改动面

- `src/auto_qb/webui/static/console/css/components.css`、`dialogs.css`、`views.css`：428 处间距字面量迁 `var(--sp-*)`，档位就近 4/8/12/16/20/24/32/48；保留 0/负值/1px 发丝线/`calc()`/`clamp()`/`var()` 兜底/272px 动画预留/三处守阵测试硬钉字面量。
- `src/auto_qb/webui/static/atlas/css/components.css`、`console/css/components.css`：评审 F1 修复——常规 `.tag-chip`/`.cat-chip` 水平 padding 回退 `1px 7px`，与排除态 `0 6px` + 1px border 的盒尺寸守恒注释口径一致（P3a 修复当时只回退排除态，本批补齐常规侧）。
- `tests/unit/fixtures/typography_ratchet_baseline.json`：files 段仅 atlas/console 间距条目下调，`_meta.totals` 同步 2669/1853（font-size 649 / line-height 85 / letter-spacing 82 不变），守阵同口径复核 MATCH。
- 守阵与 e2e：`test_frontend_static_bundle_health` / `test_frontend_skin_css_token_parity` 绿，`relocate-pair-row-height.spec.mjs` 四皮肤 4 passed。
