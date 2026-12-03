# 7210 passed + 8 skipped —— WEB UI 治理 P4b prism 间距 codemod + FX-09 高度锁定守阵

> 摘要: WEB UI 治理 P4b prism 间距 codemod + FX-09 高度锁定守阵
> 基线时间: 2026-12-03 19:27

## 验收数字

| 项 | 实测 |
| --- | --- |
| TOTAL | 31919 / 31919 (0%) |
| 汇总 | 7210 passed, 8 skipped in 166.26s (0:02:46) |

`commands run test.full -- --reason "WEB UI 治理 P4b prism 间距 codemod + FX-09 守阵 涉码轮全量复核"` 实测输出誊写。与上轮 P4a 基线（7210 / 8）持平。

## 本改动面

- `src/auto_qb/webui/static/prism/css/components.css`、`dialogs.css`、`views.css`：431 处间距字面量迁 `var(--sp-*)`，档位就近 4/8/12/16/20/24/32/48，保留各类特例。
- **FX-09 高度锁定回归修复**：`.status-strip` 上下 padding 被 codemod 从 7px 迁到 8px，而注释算式 `min-height = 7px*2 + 内容高 + 1px 边框` 与 min-height（prism 41 / 其余 42）不变，元素被撑高 2px 推动下方表格。prism 两处（components:102 / views:686）+ 追溯修复 atlas/console/flux 六处，均回退上下为 `7px` 字面量。
- **新增 FX-09 静态守阵**：`webui_static_scan_css.py` 的 `_status_strip_px` / `_scan_status_strip_height_lock`，注册到 `webui_static_scan_js.py::_scan_frontend_assets` 编号 26，钉住四皮肤 × components/views 共 8 锚点的上下 padding=7px 与 min-height 原值；解析不出/缺块按红反空转。`guards.md` 加 #26 登记。
- `tests/unit/fixtures/typography_ratchet_baseline.json`：files 段按 8 处回退同步，`_meta.totals` 更新为 1822/1006（font-size 649 / line-height 85 / letter-spacing 82 不变），守阵同口径复核 MATCH。
- 验收：`bundle_health` / `token_parity` / `test_test_plan_docstring_guard` 绿，pair e2e 4 passed；编排者独立红验（注入 8px → 守阵精确报行、SHA256 复原绿）。评审 r4 三面零发现，F1 minor 已以守阵闭合。
