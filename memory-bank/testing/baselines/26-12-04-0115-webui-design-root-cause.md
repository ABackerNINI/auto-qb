# 7210 passed + 8 skipped —— WEB UI 治理 P3c-b flux+prism 字号 codemod

> 摘要: WEB UI 治理 P3c-b flux+prism 字号 codemod
> 基线时间: 2026-12-04 01:15

## 验收数字

| 项 | 实测 |
| --- | --- |
| TOTAL | 31919 / 31919 (0%) |
| 汇总 | 7210 passed, 8 skipped in 315.41s (0:05:15) |

`commands run test.full -- --reason "WEB UI 治理 P3c-b flux+prism 字号 codemod 涉码轮全量复核"` 实测输出誊写。与上轮 P3c-a 基线（7210 / 8）持平。

## 本改动面

- `src/auto_qb/webui/static/{flux,prism}/style.css` 与 `css/*.css`：298 处字号替换（260 处 `font-size` 声明 + 38 处 `font:` 简写字号部分），档位 167 处 `--fs-*`、半像素 bridge 131 处 `--old-fs-*`（拆分计数经复评按 diff 实测校正，总数 298 不变）（用户裁决接受方案 D4″ 收敛）。15px×4 / `.86em` / toast-s 12px（守阵 `webui_static_scan_js.py:558` 硬钉，回退）共 6 处保留字面量；行高数字全部不动。至此四皮肤字号 codemod（P3c-a + P3c-b）完成。
- `tests/unit/webui_static_scan_css.py`：`_TYPO_FONT_SHORTHAND_ROOTS` frozenset 由 2 扩至 4（加 `flux/style.css`、`prism/css/base.css`），917-920 注释同步更新为"四皮肤根字号已迁"，扫描逻辑未改。
- `tests/unit/fixtures/typography_ratchet_baseline.json`：files 段仅 flux/prism 的 `font-size` 条目下调，`_meta.totals` 更新为 1303/1006/font_size 130（其余三值不变），守阵同口径复核 MATCH。
- 验收：`bundle_health` / `token_parity` / `test_plan_docstring_guard` 绿，pair e2e 4 passed；三面评审零发现。
