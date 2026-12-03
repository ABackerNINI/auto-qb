# 7210 passed + 8 skipped —— WEB UI 治理 P3c-a atlas+console 字号 codemod

> 摘要: WEB UI 治理 P3c-a atlas+console 字号 codemod
> 基线时间: 2026-12-03 23:56

## 验收数字

| 项 | 实测 |
| --- | --- |
| TOTAL | 31919 / 31919 (0%) |
| 汇总 | 7210 passed, 8 skipped in 160.15s (0:02:40) |

`commands run test.full -- --reason "WEB UI 治理 P3c-a atlas+console 字号 codemod 涉码轮全量复核"` 实测输出誊写。与上轮 P4b 基线（7210 / 8）持平。

## 本改动面

- `src/auto_qb/webui/static/{atlas,console}/style.css` + `css/{components,dialogs,views}.css`：297 处字号替换（259 处 `font-size` 声明 + 38 处 `font:` 简写字号部分）。档位 164 处直迁 `--fs-*`，半像素 bridge 133 处迁 `--old-fs-*`（用户裁决接受方案 D4″ 的半像素收敛）；15px 四特例保留字面量；行高数字全部不动。
- `tests/unit/fixtures/typography_ratchet_baseline.json`：files 段仅 atlas/console 的 `font-size` 条目下调，`_meta.totals` 更新为 1563/1006/font_size 390（line-height 85 / letter-spacing 82 / spacing 1006 不变），守阵同口径复核 MATCH。
- **评审 F1 修复**：`webui_static_scan_css.py` 新增 `font:` 简写字号独立扫描（`font-size(shorthand)` 键，仅钉已迁移的两处全局根字号，避免污染全仓约 50 处未迁简写）；`guards.md` #25 同一行补口径。编排者独立红验（注入 `font: 14px/1.55` → 精确报 `atlas/style.css:208`、SHA256 复原绿）。
- 验收：`bundle_health` / `token_parity` / `test_plan_docstring_guard` 绿，pair e2e 4 passed；评审 1 轮零 blocker、F1 minor 已修。
