# 守阵清单

> 摘要: 全库**机械守阵**的汇总 —— 一条 = 守阵名 + 钉住的结论 + 怎么红验。新增守阵时登记到这里。
> 触发: 守阵, 静态守卫, 防回潮, 红验, 钉住, 加守卫, 守卫清单

> **守阵 = 把"靠人记的规则"变成"违反就红"的测试。**
> ⇒ **能变成红的, 从文本搬进守阵; 搬不动的, 必须在做那个动作的决策点可见。**
>
> **登记规则**: 新增守阵必须同时 ①在本表加一行 ②在被测文件头部 docstring 的「测试计划」清单加一行
> ③**做一次红验**(把被测修复临时还原 / 注入违例, 确认它真的变红)。

> **批次守阵外迁存档**: 主循环/WEB解耦 · 后端高风险动作 · S2-S6 四批次 · 仿真/语料/平台语义 · src 结构卫生 · 规则表达式内核 · 配置键面 · 提交流水线包 · 流量聚合封口 · 种子状态 A 系 —— 原文 → [attachments/guards-batches-archive.md](attachments/guards-batches-archive.md) (节标题同名, 检索按守阵名)。

## 知识库结构(`tests/unit/test_memory_bank_*.py`)

> 守卫清单与逐条结论由测试本身维护, 此处只留指针: 见 `tests/unit/test_memory_bank_*.py`(四分)与 [file-conventions.md「`tests/unit/test_memory_bank_*.py` 守知识库结构」](file-conventions.md); 逐条「钉住的结论 + 红验」表见 [attachments/guards-batches-archive.md](attachments/guards-batches-archive.md)「知识库结构守卫」; 检查器在 `.agents/skills/memory-bank/scripts/check_kb_structure.py`。

## 前端 / WEB UI

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_frontend_computed_not_invoked_as_function` | computed 不得当函数调用(`this.xxx()`); 注释行跳过 | 写 `this.unitParts()` |
| `test_frontend_member_window_functions_live_in_methods` | 成员行窗口的带参函数必须在 `methods:` 内 | 挪进 `computed:` |
| `test_frontend_static_bundle_health` | 静态资源健康 **11 项**: 冲突标记残留 / JS 注释孤儿续行 / `node --check` 真语法校验 / CSS 规则块漏闭合 / `<transition>` 吞弹窗 / 模板引用的静态资源存在 / `STATE_RANK` 与后端逐项一致 + `seeding` 严格先于 `paused` / 集成员取 hash 必含 `memberHashesOf(` / 筛选器走 `facetRows`+`_facetOptions` 单点 / 挂件类名在 CSS 有定义 | 注入各类违例(实测 5 种) |
| `test_frontend_static_bundle_health` #25 排版字面量 ratchet (26-12-03, 计划 26-12-03-1306 S2 / D10') | 四皮肤 CSS + 各 shell 挂的 shared CSS 生效面里 `font-size` / `line-height` / `letter-spacing` / `margin` / `padding` / `gap` 全族属性的散写数值 —— 含 font: 简写字号（font-size(shorthand) 独立键, 仅钉 P3c-a 迁移的两处全局根字号）, 冻结在 `tests/unit/fixtures/typography_ratchet_baseline.json`(文件 -> 属性 -> 字面量 -> 次数, 实测 649 处 font-size / 3524 处总字面量); 实测次数 > 基线即红(新值基线为 0), 基线内既有值与次数放行 —— 拦 codemod 期间反向加回散写值, 迁移后计数自然下降、每批下调基线单调收紧, 覆盖率达标前不升全树硬禁 | 临时给某皮肤 CSS 加 `font-size: 19px`(基线外新值) -> 红; 还原 -> 绿(26-12-03 实测, 注入点 `atlas/css/components.css`); 文件集空红验: monkeypatch `_typography_css_files` 返回 `[]` -> 报「扫描文件集为空」红, 还原 -> 绿; 文件集非空但无散写值(迁移完成)不红 |
| `test_frontend_static_bundle_health` #26 status-strip 高度锁定 (26-12-03, P4b 评审 minor) | 四皮肤 x `components.css`/`views.css` 共 8 个 `.status-strip` 锚点: 上下 padding 必须 = 7px 字面量(含窄屏 media), `components.css` 同块 min-height 必须 = 该皮肤原值(atlas/console/flux=42px, prism=41px), 与注释算式 `min-height = 7px*2 + 内容高 + 1px 边框` 一致 —— 拦 codemod 把 7px 迁到 `var(--sp-8)`(8px) 后元素撑高 2px 推动下方表格, 破坏 FX-09「锁定筛选行高度」(ratchet 不管算式、pair 行高 e2e 不覆盖本条); 扫不到带 padding 的规则块也红(反空转) | 临时把 `atlas/css/components.css:72` 的 7px 改回 `var(--sp-8)` -> 守阵红并报该文件:行号 + 实测 8px / 期望 7px; 还原 -> 绿(26-12-03 实测) |
| `test_frontend_static_bundle_health` #27 亮色主题小字令牌 WCAG AA (26-12-04, 方案 §04 S3a) | `prism/css/themes/frost.css` / `golden.css` 的 `--accent-hi` / `--fg-dim` 对 `--bg-card` / `--bg-row` **逐一** >= 4.5:1 (按最不利背景分别断言, 不钉具体色值 —— 任意未来调色只要达标即放行); 公式复用 `tests/unit/test_kb_nav_shell.py:137-149` 的 `_rel_lum`/`_contrast` 口径(等价纯函数, 扫描模块不 import 测试模块); 主题块/令牌解析不到或值非十六进制一律红(反空转); 本批无明确"大字"令牌对, 不引入 3:1 断言凑数 | 临时把 `prism/css/themes/frost.css:19` 的 `--fg-dim` 改回旧值 `#6f88a0` -> 守阵红并报令牌/背景/实测比值(3.51:1 < 4.5); 字节级复原后绿(26-12-04 实测) |
| `test_frontend_static_bundle_health` #28 禁英文 token 直出 (26-12-04, 方案 §04 S4) | qB 内部 state token(`missingFiles`/`metaDL`/`stalledUP`/`queuedDL`/`forcedUP` 等)只在内部标识面出现(常量/键/守卫/CSS/data-*); **字符串/模板字面量的中文文案体**与 `tpl/*.html` 文本节点/`title`/`placeholder`/`aria-label` 里裸写即红 —— 中文徽章有词而转移弹窗漏英文 token 是同一概念两种呈现; 模板 `${...}` 仍是代码面剥离, 但含 CJK 文案里的裸 `${state}` / `${state \|\| "空"}` / `+ state +` 插值/拼接形态同样红(映射包装 `${TR_STATE_CN[state] \|\| state}` / `${STATE_CN[state]}` 与业务变量/函数 `${cnt}` / `${size(d.uploaded)}` 放行); 字段名解释(`qB uploaded` 等)白名单放行; 词值单点在 `shared/wording.js:STATE_CN`; 四重反空转(bundle/tpl 文件集非空 + 文案样本 >0 + check_copy 扫到的 CJK 文案 chunk 内 token 命中 ≥5 + 隔离探针确认 check_copy 真能产出 finding) | 临时把 `transfer_flow.js:213` 改回 `源数据文件已丢失(missingFiles), 不可转移` -> 红并报文件:行号 + token; `:214` 改回裸插值 `下载管线态(${state}), 不可转移` -> 红并报「shared/transfer_flow.js:214 界面文案里裸写 state「state」(模板插值) + 用 STATE_CN/TR_STATE_CN 映射包装」; `:214` 改回拼接 `"下载管线态(" + state + "), 不可转移"` -> 红并报「state「+ state +」(字符串拼接)」; `:215` 裸插值 `未知状态(${state})` -> 红报 :215; 改回映射包装 `下载管线态(${TR_STATE_CN[state] \|\| state}), 不可转移` / `未知状态(${TR_STATE_CN[state] \|\| state \|\| "空"})` -> 绿; 各形态均字节级复原(transfer_flow.js SHA256 51697B14…D5752 每次复原一致); 注释掉 `check_copy` 的 `out.append` -> 红「检出能力空转: 合成文案未产出 finding」, 复原后绿(webui_static_scan_js.py SHA256 8C81B4A3…EBCBD 一致); `const X="missingFiles"`/`STATE_TEXT[state]`/`includes(state)`/`${cnt}`/`${size(d.uploaded)}` 均不红(26-12-04 实测) |
| `test_frontend_dist_segments_aggregates_per_view` | 状态分布必须按 `viewMode` 分支取数 | 改回只数 `groups` |
| `test_frontend_cols_store_single_setitem_site` | 全仓**唯一** `setItem` 漏斗 | 加第二个 `setItem` |
| `test_frontend_persist_page_takes_intent_only` | 派生值(自适应 px)进不了持久化路径 | 把 `colWidths` 落盘 |
| `test_frontend_col_manual_flag_not_revived` | 已删的 `colManual` 标志不得复活 | 写回 `colManual` |
| `test_frontend_toast_duration_floor_by_kind` | toast 停留下限单点 `TOAST_MS_FLOOR` 对 error / timeout ≥8s 生效 + `toast()` / `_finishToast()` 两条排期路径都走 `toastMs(kind, ms)` 且 `ms` 缺省为 `null` | 下限降到 4s / 排期改回裸 `ms` / `ms = null` 写死 4000(三例实测全红) |
| `test_frontend_ctx_menu_refit_by_measured_size` | 浮层菜单开层**实测**钳位接线(issue 26-10-06-1717): `_menuFit` 按 `offsetWidth/offsetHeight` 算(常量估算回潮即红)且以视口为界 + 先复位兜底限高; 三个菜单容器 ref(`ctxMenu`/`headMenuEl`/`filePrioEl`)与三个开层 watcher 的 `(stateKey, refName)` 一一对上且都在 `$nextTick` 里量; `_menuFitRefit` 现读 `this[stateKey]`/`this.$refs[refName]` 并守 `visible` | 摘 `ref="ctxMenu"`(实测红在「ctx-menus.html 缺 ref」) |
| `test_api_state_skips_jsonable_encoder` | 热路径不得走 `jsonable_encoder`(计数替身; 清单排除 `/api/config/schema`) | `return payload` |
| `test_api_state_view_scoped_payload` | 按视图回传 + 未知 `view` 全回(保守默认) | 改 `VIEW_ARRAYS` |
| `test_ensure_group_state_show_view_carries_member_index` | 追剧页回传必须**连带成员索引**(groups+singles+torrents) | 只回 shows |
| `test_api_readonly_endpoints_short_cache` | 短缓存四边界: 窗口内合并 / **写命令后立即失效** / 断连仍 503 | 去掉失效接线 |
| `test_view_rebuild_waits_for_client_consume` | 上一版没被取走就不产下一版; **脏标记必须保留** + **`force=True` 必须绕过** | 去掉门控 |
| `test_api_fs_dirs_case_sibling_is_outside_whitelist` | 大小写兄弟目录判越界(**仅 Linux 真跑**, win32 skip) | 让 `_fs_real` 做 NTFS 折叠 |

## 流量聚合封口批次守阵 (26-10-13, 红验 26-10-13 @工作区)

> 已外迁: 5 条守阵(小时 cov 下限 / 亚秒跨日封口 / 同 epoch 重封 / 迟到补记 / 逐系列隔离) → [attachments/guards-batches-archive.md](attachments/guards-batches-archive.md) 「流量聚合封口批次守阵」。

## 种子状态 A 系批次守阵 (26-10-13-0540 S1 值层 / S2 deferral / S3 收尾, 红验 26-10-13 @工作区)

> 已外迁: 15 条守阵(own_writes 逐出/TTL/组判据/不落盘 · run_due defer_gate · 跳检与决策链让位 · 值层/值域/发射/一致性/端到端/幂等) + 语义主线与口径链接 → [attachments/guards-batches-archive.md](attachments/guards-batches-archive.md) 「种子状态 A 系批次守阵」。

## 2026-11 专题守阵(已外迁)

> 任务队列 dry_run 契约 / flaky 治理批次 / 类型注解 mypy allowlist / infra 依赖纪律 AST / xdist 临时脚本隔离 —— 五节原文(含红验与判据链接) → [attachments/guards-batches-archive.md](attachments/guards-batches-archive.md)。

## 通用纪律

- **红验优先用运行时 monkeypatch 还原旧实现**(不碰工作区), `lru_cache` 记得先 `cache_clear()`。
- **一条守阵只钉一个结论**; 想同时钉两侧(过严 / 过松)就写两条断言 —— 只钉一侧会被"更严格"或"更宽松"两头骗过。
- **静态扫描类守阵必须先剥注释**: `os.path.normcase` / `colManual` 这些串就写在 docstring 与注释里当反例,
  纯文本扫描会被注释骗过(冒烟的 `_scan_filter_facets` 同理, 见 `_strip_js_comments`)。
- 相关坑的完整判据见 `kb.pit show assertions-febb0a839e` 与
  `kb.pit show patching-windows-linux-ci-linux-ci-4`。

## commands 命令面防回潮 (26-12-07, 计划 26-12-06-2359 §04 第 5 批 / D9-D10)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_commands_engine.py::test_default_view_tier1_count_within_cap` | `commands list` 默认逐条铺出的一级命令 ≤ 40 条；从真实 `.commands/*/config.toml` 经引擎加载取值，只钉上限不钉当前数 | 运行时把上限降到 31（当前 32）⇒ 红；还原 ⇒ 绿 |
| `test_commands_engine.py::test_tier1_when_within_engine_limit` | 一级命令的 `when` ≤ 引擎 `MAX_TIER1_WHEN`(80 字符)；二级只进索引行，不受此限 | 运行时把上限降到 72（当前最长 73）⇒ 红；还原 ⇒ 绿 |
| `test_commands_engine.py::test_retired_command_ids_absent_from_live_surface` | 四族旧子命令 + 两条旧别名不得出现在非冻结面；按「命令.子命令」整词边界判定，冻结件（`memory-bank/testing/real-baselines/`、`tasks/`、`plans/`、`reports/`、`issues/`、`active-context/`、`baselines/`、`HANDOFF-commands-surface-slim.md`、`.review-cache/`、`.git/`）与五处白名单外零命中 | 合成探针注入真残留 ⇒ 红；五处白名单字面量、边界近似串、冻结件样本均不红 |
