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

## 任务队列 dry_run 契约 (26-11-03, 红验 26-11-03 @工作区)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_taskqueue.py::test_run_due_passes_dry_run_to_handler` | `--dry-run` 的任务路径安全承诺压在三环实参链上: `run_due(dry_run=True)` → `_run_one(task, dry_run)` → `handler(task, dry_run)`; handler 第二实参必须是 dry_run 原值, 缺省 `False` 反向对照 | 运行时替换还原两种变异形态(`run_due` 传 None / `_run_one` 传 None)⇒ 两条实测全红(真值断言失败), 还原后绿; 同池 mutmut 复跑已转 KILLED(见切片 26-10-31-0518) |

> 本守阵由变异审计 core/ W1(R25 S5)补入, 对应 issue `26-10-31-0449-bug-taskqueue-dry-run-chain`。

## flaky 治理批次守阵 (26-11-06, S6 收口)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_platform_tolerance_guards.py::test_repo_skipif_all_have_reason_and_owner` | tests/ 全部 `pytest.mark.skipif` 必须带 `reason=`(平台/环境语义依据)与 `# owner: <名>`(装饰器行范围内) —— 规范单点 `tests/unit/platform_tolerance.py` | 删任一 owner 注释 ⇒ 红(2026-11-06 实测: `test_grouping_relocate.py:116` 注入后红在「缺负责人」); 合成源红验内建(缺 reason/缺 owner/双全三形态) |
| `test_platform_tolerance_guards.py::test_platform_tolerance_constants_sane` | 容差常量自洽: 下界余量 >= 2 tick(31.2ms)且 >= 历史最小充分余量 20ms, 刻度常量 15.6ms 不被无意改小 | 改 `WIN_TIMER_TICK_S`/`SLEEP_LOWER_MARGIN_S` 破坏不等式 ⇒ 红 |

> 规范正文: [file-conventions.md](file-conventions.md)「跨平台断言规范」节; 计时余量的判别与实证
> 见 [../pitfalls/testing/timing-tolerance.md](../pitfalls/testing/timing-tolerance.md)。
> 随机序周巡检(pytest-randomly)不是守阵而是巡检入口: `commands run test.random-order`,
> 约定见 [flaky-ledger.md](flaky-ledger.md)「巡检约定」节。

## 类型注解 / mypy allowlist (26-11-06, 计划 26-11-05-0635 §04 S4, 专题 type-annotations-mypy)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_mypy_allowlist_guard.py`(11 例; 真仓对账面 = `test_repo_allowlist_matches_frozen`) | 钉住 `pyproject.toml` `[tool.mypy]` 三张清单: ignore_errors 整模块豁免面 / disable_error_code 的 (模块, 码) 豁免对 / 收紧面 disallow_untyped_defs 模块集合 —— 新增豁免红、递减不红, 但**递减须同步撤下冻结条目, 撤下后回加当场红**(递减不可逆) / 顶层 disable_error_code·ignore_errors 全局豁免一律红 / 收紧面回撤红、新增收紧不红 | 合成 TOML 回加已递减的 `auto_qb.core.qbclient[override]` 对(内建 `test_frozen_rejects_re_add_of_reduced_exemption`)⇒ 红; 2026-11-07 实测: 向真仓 pyproject 注入 `auto_qb.core.redprobe_tmp[union-attr]` ⇒ 红在「新增 disable_error_code 豁免对(守阵冻结外)」, 撤注入后 11 passed |

> 只做静态扫描, **不在 pytest 内跑 mypy** —— 豁免面外的类型正确性由 `commands run dev.typecheck` 验收(拍板 D3)。
> 登记来源: issue `26-11-06-0744-docs-guards-mypy-allowlist-unregistered`(守阵 2026-11-06 随 S4 落地但漏登记, 2026-11-07 补登记)。

## infra 依赖纪律 AST 守阵 (26-11-08, issue 26-11-08-0703)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_infra_import_discipline.py::test_repo_infra_imports_follow_discipline` | `infra/` 全部 .py 的运行期 import 只允许 stdlib / 三方 / `auto_qb.infra*`; 解析到 `auto_qb` 根包或其余子包(config / core / webui / tray / ...)、爬出根包的相对导入一律红(白名单口径, 以后新增层自动罩住)。TYPE_CHECKING 块按 R4#18 放行, 但例外只许 `auto_qb.config*`, core / 表现层只做标注也不许上行; else 分支与函数内延迟导入照查 | 合成源 9 种上行形态逐条判红 + tmp 目录注入违例文件判红; 真仓 16 文件镜像注入 `from ..config import NotifyConfig` 实测恰好一条红(2026-11-08); **反空转**: 真仓断言文件数 >=10 且扫到 notify.py 的例外节点 |
| `test_infra_import_discipline.py` 其余 7 例 | 放行面(包内一层相对 / stdlib / 三方 / 绝对自引用) / config 例外不外扩 / TYPE_CHECKING 的 else 仍属运行期 / 延迟导入照查 | 合成源内建, 每条用例本身即红验样本 |

> 判据来源: [计划 26-09-22-2112 §04](../plans/26-09-22-2112-src-layout-restructure-plan.html) 依赖方向表 + `infra/__init__.py:15` 纪律声明; R4#18 把 notify.py 的 config 引用收进 TYPE_CHECKING(运行期零依赖)。用 AST 而非文本: 纪律声明本身就写在 `__init__.py` 的 docstring 里, 文本扫描会假红。

## xdist 临时脚本隔离 (26-11-09, issue 26-11-08-1955)

| 守阵 | 钉住的结论 | 红验 |
|---|---|---|
| `test_webui_static_r4_static_batteries.py::test_bundle_file_is_process_private` | `bundle_file` 落点掺 `os.getpid()` 且内容 == `read_shared` | 摘 pid ⇒ 红(2026-11-09 实测) |
| `test_extension_proxy_page_fetch.py::test_background_bundle_is_process_private` | `background_bundle` 落点掺 pid 且非空 | 摘 pid ⇒ 红(2026-11-09 实测) |

> 根因: xdist worker 共用自举实例根, 固定文件名被并发 `open(..., "w")` 截断 → node 读到 0 字节。判据见 [../pitfalls/testing/parallel-run.md](../pitfalls/testing/parallel-run.md)。

## 通用纪律

- **红验优先用运行时 monkeypatch 还原旧实现**(不碰工作区), `lru_cache` 记得先 `cache_clear()`。
- **一条守阵只钉一个结论**; 想同时钉两侧(过严 / 过松)就写两条断言 —— 只钉一侧会被"更严格"或"更宽松"两头骗过。
- **静态扫描类守阵必须先剥注释**: `os.path.normcase` / `colManual` 这些串就写在 docstring 与注释里当反例,
  纯文本扫描会被注释骗过(冒烟的 `_scan_filter_facets` 同理, 见 `_strip_js_comments`)。
- 相关坑的完整判据见 [../pitfalls/testing/assertions.md](../pitfalls/testing/assertions.md) 与
  [../pitfalls/testing/patching.md](../pitfalls/testing/patching.md)。
