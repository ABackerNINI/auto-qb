# codemod 换掉注释算式硬钉的间距, 几何不变量静默失守

> 摘要: 间距 codemod 按"就近取档"机械替换字面量时, 若某处的具体值被注释算式硬钉(如 `min-height = 7px*2 + 内容高 + 1px 边框'), 换档后算式与配对属性不动, 元素被撑高/压低, 而 ratchet 只拦计数新增(换档是计数下降)、pair 行高 e2e 也不覆盖该元素 —— 全程无任何守阵报警
> 触发: status-strip 筛选行高度锁定 FX-09, 批量段出现推动下方表格, min-height 41/42px 与实际撑高 43/44px 不符, chip 排除态盒尺寸守恒, 注释算式失效, codemod 就近取档
**Refs:** memory-bank/plans/26-12-03-1306-plan-webui-design-root-cause.html(S2 间距 codemod) · memory-bank/testing/guards.md(#26 FX-09 守阵) · memory-bank/pitfalls/web-ui/_about.md

### 7px 换 --sp-8(8px), 41px 的锁定行被撑到 43px

- **触发**: WEB UI 跨维度治理 S2 间距 codemod(P3a/P3b/P4a/P4b 四批, 四皮肤 × 数百处), 把 margin/padding/gap 字面量迁到 `--sp-{4,8,12,16,20,24,32,48}` 八档就近取值。7px equidistant 取大档 → 8px。

- **判别**: `prism/css/components.css` 的 `.status-strip` 注释逐字写 `min-height = 7px*2 内边距 + 26px 内容高(批量段) + 1px 下边框`, 实测 41px。codemod 把上下 padding 7px 换成 `var(--sp-8)`(8px) 后, min-height 与注释都不动 —— 批量段出现时内容高变 8×2+26+1=43px > 41px, 元素被撑高 2px, 推动下方表格与吸顶表头, 违反 FX-09「锁定筛选行高度」。窄屏 `views.css` media 内同构一处。atlas/console/flux 同构六处(算式 7px*2+27px+1px=42px)也被前批 codemod 破坏, 直到最后一批 prism 才被评审抓到。

- **根因**: 这类"注释算式硬钉的几何不变量"在 codemod 前后都没有自动守阵 —— ratchet 守阵只拦"字面量实测次数 > 基线次数", 7px→8px 是计数下降反而放行; pair 行高 e2e 只测双排 pair 行(A→B 恒等), 不覆盖 status-strip 批量段出现时的高度; 归一化比对把间距值当可改面, 只保证非间距属性逐字相同。于是值被改、注释没改、算式失效, 三道门全绿。同类还有 chip 排除态: `.cat-chip` 常规 padding 7px 与排除态 `padding: 0 6px` + 1px border 守恒(7×2 = 6×2+1×2), 迁 8px 后排除态窄 2px、邻行错位 —— 同一模式另见 P3b F1。

- **处置**: ① 被注释算式/守恒硬钉的间距值一律保留字面量, 作为 codemod 特例(与 0/负值/1px 发丝线/calc 内数值/动画预留同类), 迁移前通读每处附近注释, 凡见「不动/逐字/抵消/守恒/锁定/算式」即跳过; ② 本轮把 prism 两处 + atlas/console/flux 六处回退为 7px 字面量; ③ 补静态守阵 `_scan_status_strip_height_lock`(tests/unit/webui_static_scan_css.py, 注册到 _scan_frontend_assets 编号26), 钉死四皮肤 × components/views 共 8 锚点的上下 padding=7px 与 min-height 原值(42/42/42/41), `var(--sp-N)` 按 Npx 折算、解析不出/缺块按红反空转。

- **守阵**: guards.md #26; 编排者独立红验(注入 atlas/components.css:72 为 `var(--sp-8)` → 守阵精确报该行、SHA256 复原绿)。教训的通用形式: **codemod 的可改面判断不能只看"属性名属于目标族", 还要看该值是否被注释/配对属性钉成算式** —— 后续字号批(P3c)迁移半像素字号时同样要先扫 `min-height`/行高/盒尺寸守恒注释。

- **复发**: 1 (2026-12-03: 同一 FX-09 模式在 prism components.css:102 与 views.css:686 连抓两次, 第一次修完漏了窄屏同构处, 第二次全量扫 `.status-strip` 才穷尽)
