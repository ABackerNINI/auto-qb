# 7210 passed + 8 skipped —— WEB UI 治理 P4a flux 间距 codemod

> 摘要: WEB UI 治理 P4a flux 间距 codemod
> 基线时间: 2026-12-03 17:41

## 验收数字

| 项 | 实测 |
| --- | --- |
| TOTAL | 31919 / 31919 (0%) |
| 汇总 | 7210 passed, 8 skipped in 227.98s (0:03:47) |

`commands run test.full -- --reason "WEB UI 治理 P4a flux 间距 codemod 涉码轮全量复核"` 实测输出誊写。与上轮 P3b 基线（7210 / 8）持平。

## 本改动面

- `src/auto_qb/webui/static/flux/css/components.css`、`dialogs.css`、`views.css`：424 处间距字面量迁 `var(--sp-*)`，档位就近 4/8/12/16/20/24/32/48。保留 0 / 负偏移 / 1px 发丝线 / `calc()`-`clamp()`-`var()` 兜底 / 272px 动画预留 / 三处守阵测试硬钉字面量。
- chip 盒尺寸守恒三处（`components.css:342/348/356`）逐字未动——P3b F1 教训已前置覆盖；同形但非守恒的 7px（`.topbar .ver`、`.ep-key` 等）照常迁移。
- `tests/unit/fixtures/typography_ratchet_baseline.json`：files 段仅 flux 间距条目下调，`_meta.totals` 同步 2245/1429（font-size 649 / line-height 85 / letter-spacing 82 不变），守阵同口径复核 MATCH。
- 守阵与 e2e：`test_frontend_static_bundle_health` / `test_frontend_skin_css_token_parity` 绿，`relocate-pair-row-height.spec.mjs` 四皮肤 4 passed。
