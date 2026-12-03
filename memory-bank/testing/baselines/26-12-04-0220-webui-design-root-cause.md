# 7210 passed + 8 skipped —— WEB UI 治理 S3 浅色主题 9 项收口 + WCAG 守阵

> 摘要: WEB UI 治理 S3 浅色主题 9 项收口（S3a 对比度/硬编码/WCAG 守阵 + S3b 五项语义一致性）
> 基线时间: 2026-12-04 02:20

## 验收数字

| 项 | 实测 |
| --- | --- |
| TOTAL | 31919 / 31919 (0%) |
| 汇总 | 7210 passed, 8 skipped in 265.33s (0:04:25) |

`commands run test.full -- --reason "WEB UI 治理 S3 浅色主题 9 项收口 + WCAG 守阵全量复核"` 实测输出誊写。与上轮 P3c-b 基线（7210 / 8）持平。

## 本改动面

- **S3a 对比度（2 项）**：`prism/css/themes/frost.css` `--accent-hi #4f80bd→#4774ab`、`--fg-dim #6f88a0→#5f7489`；`golden.css` `--accent-hi #b8880f→#8e690c`、`--fg-dim #857657→#7b6e51`；`--ring` RGB 同步新 accent-hi（frost `rgba(71,116,171,.4)` / golden `rgba(142,105,12,.4)`），HSV 色相饱和度不变、最小必要压暗。四令牌对 `--bg-card`/`--bg-row` 最不利实测 4.60~4.62:1，全过 WCAG AA 4.5:1；`--accent` 主色未动。
- **S3a 硬编码（2 处）**：四皮肤 `.service-banner` 由散写红底浅字改 `color:var(--on-error); background:var(--error); border-bottom:1px solid var(--error-line)`（`.ico` 同色），声明逐字统一、消除 prism `#ffe0e0` vs 其余 `#fecaca` 漂移；8 皮肤前景/背景对比度 5.22~6.73:1。四皮肤 `.f-cell:hover` 由 `linear-gradient(rgba(127,127,127,.16))` 改 `background:var(--surface-2)`（atlas/prism 在 views.css，console/flux 在 components.css），旧写法零残留。
- **S3a 守阵 #27**：`tests/unit/webui_static_scan_css.py` 新增 `_wcag_rel_lum`/`_wcag_contrast`/`_wcag_hex_rgb`/`_scan_light_theme_wcag`（公式等价 `test_kb_nav_shell.py:137-149`，纯函数不 import 测试模块），`webui_static_scan_js.py` 注册进 `_scan_frontend_assets()`，`memory-bank/testing/guards.md` 登记。钉 frost/golden 两前景令牌 × 两背景 ≥4.5:1，不钉具体色值（未来调色达标即放行）。编排者独立红验：注入 frost `--fg-dim` 旧值 → 精确报红（3.51/3.65:1），SHA256 字节级复原 → 绿、零残留。未新增独立 `test_*`（走汇总路径）。
- **S3b 语义/一致性（5 项）**：① 选中态统一 `--sel-*`：四皮肤 12 文件 56 规则 115 声明，用 `var(--sel-X, var(--accent-Y))` 兜底，覆盖 tab/theme-item/pop-item/opt-pill/抽屉选中行，非选中态（hover/普通链接/`.sb-alt.on` 绿/`.opt-pill.danger.on`/`:selection`）逐字未动；② `--path-src` 跨皮肤同值：atlas/console/flux `#8fa8c4`/`#7d97ba`/`#7d9bc2` → `#8f9fc7`（与 prism 深色三主题一致），浅色 frost/golden `#5061d6` 为对比度例外保持，`shared/row_lang.css` 注释与兜底同步；③ 方向令牌并轨：四皮肤 `.ico-up/.ico-down` 与 `.sb-item` 内共 16 处 `--green`/`--blue` → `--today-up`(indigo/紫)/`--today-down`(teal/蓝绿)，符合 2026-10-04 拍板；④ status-strip 底色：atlas `components.css` `#111722` → `var(--bg-row)`（精确同值，FX-09 注释/`padding:7px`/`min-height:42px` 逐字未动）；⑤ 陈旧兜底：三皮肤 `.sb-today .v-up` 的 `var(--today-up, var(--teal, var(--accent)))` → `var(--today-up)`（--teal 是下行色，错误兜底删除）。
- **范围守恒**：深色三主题 galaxy/ocean/orbit 零改动；`typography_ratchet_baseline.json` 未动（1303/1006/font_size 130 与 P3c-b 一致，本批纯改颜色/令牌引用）；四皮肤 token parity 绿（无令牌名增删）；未新增 `test_*`（`test_test_plan_docstring_guard` 6 passed）。
- **验收**：`bundle_health` / `token_parity` / `test_plan_docstring_guard` 绿，pair 行高 e2e 4 passed；三面评审（正确性/安全/测试缺口）零发现，post verify PASS，counts 修 0/入池 0/检 0/0/轮 1。
- **已知覆盖取舍**：方案 §04 S3 的"frost/golden e2e 截图抽查"因仓库无专用截图 spec 未执行，以静态守阵 #27 + 数值自检兜底，如实标注为人工抽查项（未假称已截图验证）。
