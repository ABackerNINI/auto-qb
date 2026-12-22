# WEB UI 产出口径与令牌

> 摘要: 菜单/入口分层、令牌分工、按钮体系、悬浮提示、选中摘要口径、fx 动效库与 flux 皮肤、流量图节拍动效与数值面板、HTML dark 主题、迁移状态展示、列风格机制变量与片段模板配对 —— 前端产出口径的唯一出处。各主题已外迁到 `attachments/webui-*.md`, 见下方主题地图。
> 触发: WEB UI 约定, 菜单分层, 令牌, 主题, dark, HTML 产出, tooltip, 悬浮提示, 键位提示, 键帽, 选中摘要, occ_key, 实际占用, fx, 动效, data-fx, flux, 皮肤, preset, reduced-motion, 节拍动效, 流量图动效, beat, 左移, 扫描束, fx-panel, qbFx, 迁移状态, rel-pair, relocate_pop, --path-src, _pathPositions, 位置集, 列风格, colstyle, --cs-fill, 机制变量, cs- 命名空间, 片段模板, 配对守阵
**Refs:** memory-bank/issues/26-10-20-2231-refactor-fe-css-rule-family-dup.html, memory-bank/plans/26-10-31-2316-plan-webui-fx-skin.html

## 写 WebUI 前必读(硬规则)

- **菜单项是数据不是模板**: 项集注册在 `shared/ctx_menu.js` 的 `CTX_ITEM_DEFS` / `CTX_SUB_ITEM_DEFS`, 模板只 `v-for` 消费; 支名由 `menu.js::ctxMenuKind()` 单点给出; 次级菜单入口由注册表 `kind: "submenu"` 声明(现状「更多操作」+「转移到」+「标识」(quickmark, 仅 multi/member/group 三支; 子项按映射序列出 tag/category 两类源, 点击切换 tag 或分类)三个, 口径见 `attachments/webui-menu-components.md`); 多选与单组两条入口的项集必须一致。
- **动作文案 = 动词 + 灰色种子数 N**: N = 实际受作用的种子总数, 计数单点 `selection.js::_seedCountOf`; scope 词(批量/该种子/整组/整剧/整集)不进可见文案; 概念词值单点 `shared/wording.js`, 禁英文 token 直出(守阵 #28)。
- **令牌纪律**: 同名语义只允许一个令牌族; 令牌名集四皮肤(atlas/prism/console/flux)必须相等; 新增令牌 = 四皮肤同轮补名; 新增弹窗只选 `--modal-w-*` 档位, 不写新数字; 字号 `--fs-*` / 行高 `--lh-*` / 间距 `--sp-*` / 字距 `--ls-*` 成族, 散写字面量由 ratchet 守阵 #25 冻结基线, 只拦新增; FX-09 守阵 #26 钉住 status-strip 高度算式。
- **按钮与弹窗**: 动作按钮一律 `.bt` 族, `<button>` 显式 `color`; 弹窗按后果等级染色走 `_openModal` 派生 tone, 新对话框不要自己判 danger。
- **busy 骨架**: 只走 `shared/dialogs.js` 的 `_mgrRun` / `_panelLoad` / `_postWaitCmd`, 不手抄; 禁止裸 `toast(..., {sticky: true})` 或用 `_finishToast` 原位改字顶掉进行中条。
- **悬浮提示**: 新元素继续写原生 `title`, 由 `.aq-tip` 委托层接管; 不新造浮层。例外(计划 26-11-12-0344 D10/I4): 键位提示不走 title/.aq-tip —— 键帽是常驻 DOM、取数链现算(口径见 `memory-bank/architecture/webui.md`「键位现场提示」节), 仅限键帽面。边界(D11): 控件自身功能说明不属键位提示(如状态栏开关钮的原生 `title`「按住 ` 显影 / 点此常驻」), 仍按惯例写 `title`。边界(2026-11-15 用户报障): 层级高于 `.aq-tip`(z90) 的浮层内部**不写** `title` —— 右键菜单 `.ctx-menu`(z100) 会把自绘提示整个盖住。
- **菜单勾选态**: 开关项的勾只读**开关自身的真值**(合并开关 = `dtMergeOn` / `drawerMerge`), 不得绑「该项是否出现」的形态判据(`dtMenuMergeOn` = 种子详情形态恒真 ⇒ 勾永远在, 2026-11-15 用户报障); 宽度门只做置灰遮蔽, 不撤销标志。
- **共用规则族**: 四皮肤逐字节相同的规则族进 `shared/console_hub.css` 尾段单点; 皮肤内保留真差异, 不许顺手抹平。
- **列风格机制变量 `--cs-fill`**(计划 26-11-20-0009, 2026-11-20 起): 表格填充色要「默认回落皮肤基线(--st 状态色链) + 用户显式选档才换色」时, 不在皮肤里写平行色规则 —— 皮肤基线消费位原位改行取 `var(--cs-fill, <原兜底>)`, 选档面只注**机制变量**不注颜色, 未选档变量无定义 = 零视觉变化。判定与着色的分工不变式: JS 恒不产颜色值, 渲染器只产档位类名(csb-/csp-/cst-/csu- 族), 颜色由 `html[data-cs-*] × 档位类` 派生映射选令牌; 列风格类名(cs-* 族与菜单色样 cs-*)是与既有 tone-/m-pair 链独立的命名空间, 不得复用既有类名扩义(引擎机理见 `memory-bank/architecture/webui.md`「列风格引擎」节)。
- **片段模板类→CSS 配对守阵**(计划 26-11-20-0009): 既有挂件闸 `_scan_page_class_wiring` 只扫 `<main>` 标签挂件类(实际命中 settings.html 等页壳, 四皮肤 index.html 无 `<main>`), **覆盖不到片段模板**(shared/tpl/ctx-menus.html / xtpl-cells.html 等手写块)新挂的类名 —— 在片段模板新增样式类时, 必须在四皮肤**各自**的有效级联面(皮肤 css 或 shared 聚合)都有定义, 并同步配对守阵的 used 面(`tests/unit/test_webui_static_skins_skin.py::test_frontend_colstyle_tpl_class_css_paired`, 现只扫列风格 cs- 前缀类; 后续其它片段模板新族照此模式扩展, 不掀历史类)。
- **状态栏速度组数值定宽**(计划 26-11-16-0130): `.sb-spd` 的 `.val`/`.lim` 各 13ch 定宽槽(`.val` 右对齐 / `.lim` 左对齐; 13 = fmtSpeed 最长形「1023.99 KiB/s」的精确上界)单点在 `shared/console_hub_panels.css` 尾段; 窄屏 `@media (max-width: 900px)` 把 `.lim` 退 4ch(只保 `.sb-speed` 右缘不动)。皮肤层任何命中 `.sb-spd ... .val/.lim` 的规则不得声明 min-width —— 机理: 数值串随量级变("0 B/s" 5 字符 -> "1023.99 KiB/s" 13 字符)而右钉组宽度跟随文本时整组左缘平移(2026-11-15 用户报障)。守阵 `_scan_statusbar_speed_width`(分层钉值)+ `tests/e2e/statusbar-speed-geometry.spec.mjs`(真浏览器逐帧几何); 同族机理先例见 `kb.pit show progress-bar-6cfee7b91d`。
- **动效隔离**: 走 `data-fx` / `data-fx-preset` + `window.AQB_FX` 单挂载器; 每个 `@keyframes` 配 `prefers-reduced-motion` 降级; atlas/prism/console 对 `shared/fx/` 零引用。
- **HTML 产出**: 一律 dark 主题(深色底 + 浅色字), 样式里必须写 `color-scheme: dark`。

## 主题地图(每节一行, 权威在附件)

- 菜单/入口分层原则 → [attachments/webui-menu-components.md](attachments/webui-menu-components.md) 「WEB UI 菜单/入口分层原则」
- 令牌分工 → [attachments/webui-theme-tokens.md](attachments/webui-theme-tokens.md) 「WEB UI 令牌分工」
- 排版令牌族 → [attachments/webui-theme-tokens.md](attachments/webui-theme-tokens.md) 「排版令牌族(2026-12-04 S1-S4)」
- 浅色主题对比度令牌 → [attachments/webui-theme-tokens.md](attachments/webui-theme-tokens.md) 「浅色主题对比度令牌(S3)」
- 文案词表单点 → [attachments/webui-theme-tokens.md](attachments/webui-theme-tokens.md) 「文案词表单点(S4)」
- 按钮体系 .bt → [attachments/webui-menu-components.md](attachments/webui-menu-components.md) 「WEB UI 按钮体系 .bt」
- 弹窗语义配色分级 → [attachments/webui-menu-components.md](attachments/webui-menu-components.md) 「WEB UI 弹窗语义配色分级」
- 四皮肤共用规则族 → [attachments/webui-menu-components.md](attachments/webui-menu-components.md) 「WEB UI 三皮肤共用规则族」(附件成文时三套, 冻结不追改)
- busy 骨架单点 → [attachments/webui-menu-components.md](attachments/webui-menu-components.md) 「WEB UI busy 骨架单点」
- 悬浮提示 .aq-tip → [attachments/webui-interaction.md](attachments/webui-interaction.md) 「WEB UI 悬浮提示 .aq-tip」
- 选中摘要口径 → [attachments/webui-interaction.md](attachments/webui-interaction.md) 「WEB UI 选中摘要口径」
- fx 动效库与 flux 皮肤 → [attachments/webui-fx.md](attachments/webui-fx.md) 「WEB UI fx 动效库与 flux 皮肤」
- 流量图节拍动效与数值面板 → [attachments/webui-traffic-beat.md](attachments/webui-traffic-beat.md) 「流量图节拍动效」(读写分离已落地：独立 store 快照层 + 单一 beat 拍源；全绿见 kb.baseline，此处不抄数字)
- HTML 文档 dark 主题 → [attachments/webui-theme-tokens.md](attachments/webui-theme-tokens.md) 「HTML 文档一律 dark 主题」
- 迁移状态展示口径 → 本文件「迁移状态展示口径(路径列)」

## 迁移状态展示口径(路径列)

- **行内两排 A→B 着色**: 状态唯一载体 = 颜色(两排按态着 accent/warn/error, 同为 `currentColor` 且 100% 不透明), 无底形无边框无药丸; **层级靠形状差异: 上排(当前位置)删除线标旧值, 下排(目标位置)常态**(26-11-10 修订 D6: 旧 `opacity:.55` 在深色底 + 高相似路径文本上被读成下排的淡影/伪影, 近视错觉); done/cancelled 回落单排; 判定单点 `decorate.js::relocateView(row)`, 指纹签名同步含 src。pair 模式**替换**单排路径(A 排承载同一值, 原路径行隐藏); **原生 `title` 同步退役**(2026-11-11: 双排时 A/B 已明文 + 悬停浮窗全量, title 只剩单条旧路径反成误导; 单排/one 保留供截断路径看全文, 判定谓词与 sp-body 隐藏同一 `mode !== 'pair'`)。
- **路径 chip 点击筛选(R3 D16, 修订原 D9 零点击)**: A/B 排带 `.f-cell`(cursor+hover)+ 各自独立 `.f-on`, 点击 = `filterFromChip('path', a/b)`(显示值即筛选值, toggle 语义); 仍不开抽屉/链浮窗, 详情走悬停浮窗。
- **路径筛选 = 位置集匹配(R3 D17)**: 匹配与选项计数同一单点 `decorate.js::_pathPositions(r)` —— save_path 恒参与, 进行中三态(moving/pending_finalize/failed)的迁移 src/dst 并入「保存位置」; done/cancelled 历史位置不参与(迁移完成即退出匹配, 既定推论)。消费点四处(filters.js _facetPick/组级谓词/虚拟行谓词 + hr.js _memberPass)禁止各写 save_path 判断。
- **悬停浮窗**: 详情走 `shared/relocate_pop.js`(调度与 hrPop 同参: enter 120ms / leave 160ms / 移入浮窗不关 / teleport body / ESC 退栈); 数据全来自行载荷, 零新请求。
- **待恢复余量展示(2026-11-15)**: 恢复确认账的展示面三处消费同一份后端投影(`member_relocate` 四字段 resume_pending_count/hashes/retries/exhausted, 空账零噪音)与同一文案单点 `decorate.js::relocateResumeText`(在途「恢复确认中」/穷尽「不再补发」, 区分位只认后端 resume_exhausted, 前端不重算; 穷尽文案不作时点承诺——成员仍可能自行回流, 该行随后消失, 真穷尽由机制侧穷尽告警兜底): 抽屉两条件行(drawer_rows.js, 哈希行 mono+copy)+ 浮窗 kv 行(relocate_pop.js, 仅种子行); 浮窗受既有触发边界约束——done/cancelled 行 relocateView 恒 null 不弹, 抽屉不受限(终态账的浮窗入口缺口入池记账)。穷尽上界借机制侧私有常数不复制数值(改值由 test_webui_relocate_visibility 钉扎兜住)。
- **行高恒等(2026-11-19)**: **双排不得使行高变化** —— pair 块 30.59px 超主表行内容盒 8.9px 会让该行较邻居独高、终态回落再缩回。修法单点 = `.has-relpair` 单元格 `margin: -5px 0` 吃进上下 padding(margin-box 20.59px ≤ 内容盒 ≥21.69px, 组行/种子行两分支同规则); 组行/种子行四皮肤实测逐行相等, e2e `relocate-pair-row-height.spec.mjs` 同行 A/B 逐行差分钉扎, 静态面 `test_p1_pair_cell_margin_keeps_row_height_constant`。动双排字号/行距/单元格布局前先想这 invariant。字号/行高走成对的 `--fs-*` / `--lh-*` 令牌, 散写基线见 `typography_ratchet_baseline.json`。
- **皮肤自适应单点**: 状态圆点/端点圆角 = `calc(var(--radius-sm) / 2)` 一条规则四皮肤自适应, 不写皮肤分支; 浮窗「当前位置」行用 `--path-src` 固定色令牌(不随状态色): 深色主题跨皮肤同值 `#8f9fc7`, 浅色 frost/golden 为对比度例外取 `#5061d6`(S3 统一后口径)。
- **视觉规格单点**: `memory-bank/plans/attachments/relocate-status-display-v2-mockup.html`(四皮肤可切换、交互可点)。
