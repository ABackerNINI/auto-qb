# 7210 passed + 8 skipped —— WEB UI 治理 S4 文案词表单点

> 摘要: WEB UI 治理 S4 文案词表单点（wording.js 单点 + 三份 STATE_TEXT 收敛 + 禁 token 直出守阵 #28）
> 基线时间: 2026-12-04 02:25

## 验收数字

| 项 | 实测 |
| --- | --- |
| TOTAL | 31919 / 31919 (0%) |
| 汇总 | 7210 passed, 8 skipped in 265s 量级（test.full） |
| test.quick | 7142 passed, 3 skipped |
| 静态 bundle_health / docstring 守阵 | 1 passed / 6 passed（含守阵 #1-#28） |
| 全量 e2e | 742 例：709 passed / **9 failed** / 24 skipped（33.8m） |

`commands run test.full -- --reason "WEB UI S4 文案词表单点全量复核"` 实测 7210/8，与上轮 S3/P3c-b 基线持平。

## 本改动面

- **词表单点**：新增 `src/auto_qb/webui/static/shared/wording.js`（104 行，12 类概念）：STATE_TEXT(17键)/SEEDING_STATES、RELOCATE 两表、H&R/Tracker/tier/uploaded/状态词/QB_PEER_WORDS、PUNCT/STATE_CN/TAG_SPLIT_RE/BIZ_NOUNS。声明形态 `const AQB_WORDING = {...}; window.AQB_WORDING = AQB_WORDING;`（避开 mixin 守阵 `^window.X = {` 正则）。四份 `index.html` manifest 在 uPlot 同行加入（净增 0 行，保住 flux shell 257 行冻结上限），位置在三条 drawer_tpl 之前（atlas:160 vs 208-210）。
- **三份 STATE_TEXT 收敛**：`drawer_tpl/01:25-26`/`02:25-26`/`03:27-28` 删本地 17 键字面量改 `window.AQB_WORDING.*` 引用，保留原变量名 → 消费点 01:229/02:239/03:202/03:329 零改。三处标签 `split(",")` → `split(/[,\uFF0C]/)`；`add_torrent.js:162` 同口径统一。
- **token 直出修复**：`transfer_flow.js:213-215` 三处（`源数据文件已丢失(missingFiles)` / `下载管线态(${state})` / `未知状态(${state})`）改中文映射 `STATE_CN`（内部 code 映射不到时保留原值兜底合法）；`TR_GATE_*`/`decorate.js:147` 键/CSS class 未动。`delete_flow.js:224` toast 复验 `_scan_toast_copy_two_part` 绿。
- **半角标点全角化**：topbar.html:59/61/63、statusbar.html:57、delete_flow.js:224/300、transfer_flow.js:146、state.js:567、drawer_files.js:12、四份 index.html 登录提示；`data_dir/web.token` 路径原样。改前 grep e2e 无文案断言依赖，**未改任何 e2e spec**。
- **app.js:723-726**：`L10N_GROUP` 改读 `window.AQB_WORDING.BIZ_NOUNS.SEED_GROUP` 带同值兜底（node 隔离电池只截 app.js 头、无 manifest，实测无兜底会崩 6 处）。
- **守阵 #28**：`webui_static_scan_js.py` 新增 `_scan_wording_no_bare_token`（:96）+ 注册（:1045）+ docstring #28（:974），`guards.md` 登记。判据：JS 只看字符串/模板字面量体、HTML 只看文本节点 + title/placeholder/aria-label（剥 `{{...}}`），字面量须含 CJK 才算文案，token 需词边界；白名单=qB 字段名解释/纯 token 常量/键名/守卫/CSS/data-*/注释。**S4 评审后修复升级**：模板 `${...}` 不再一刀剥离——含 CJK 文案里裸 `${state}` / `${state || "空"}` / `${d.state}` 与字符串拼接 `+ state +` 同样判红，映射包装 `${TR_STATE_CN[state] || state}` / `${STATE_CN[state]}` 与业务插值 `${cnt}` / `${size(d.uploaded)}` 放行；反空转从三道升四道（文件集非空 + 文案样本>0 + check_copy 扫到的 CJK 文案 chunk 内 token 命中≥5 + 隔离探针喂 5 个 token 确认 check_copy 真能产出 finding）。合成红验四类形态 + 检出能力退化红验全过，编排者独立复验 12/12 形态全过。
- **红线守恒**：三处 qB 权威词（`num_leechs`「用户」/`stalledUP`「做种」/`moving`「移动中」）未改；RELOCATE「迁移中」与 qB「移动中」分命名空间未合并、RELOCATE 词值未动（被 `test_webui_relocate_visibility.py` 10+ 处硬钉）；深色三主题未改；ratchet 基线 1303/1006/130 未动。

## 全量 e2e 9 failed 的定性（独立验证，存量 flaky 非本批回归）

全量 742 例 9 failed，经独立验证子智能体三轮定向复跑 + diff 面交叉核对，判定**存量 flaky，与本批无关**，已登记 `memory-bank/testing/flaky-ledger.md`（3 行归组，2026-12-04）。证据链：

1. **diff 面**：`git diff 736ba7964 -- tests/e2e/` 0 行（本批未改任何 e2e spec）；9 条失败涉及的产品代码（dt07/09/11 变体、dock/row-window、ctx-menu/menus 复位、multiselect）全不在 S4 diff。本批改的三份 general 01/02/03 是"无表格"变体，STATE_TEXT 值逐字相同、wording.js 纯数据无 DOM/CSS 副作用。
2. **三轮复跑签名**：第 2 轮 106 例 87P/9F、第 3 轮 22 例 15P/7F；multiselect 失败皮肤跨四轮翻转（全量 atlas → 实施方定向 prism → 验证第2轮 atlas → 第3轮 atlas），非确定性直接证据。6 条 sticky `gapAboveHead=2` 签名三轮一致，但 ≤1px 阈值 historically 是测量口径非绝对像素判据，本批无可触达该几何面的代码路径。
3. **历史留痕**：`sticky-scrollpad-inset.md:14`（10-14 入场动画测量竞态）、`26-10-13-1039:129/:138`（peers-sticky 偶发红复跑转绿）、`26-10-06-1717:79`（click-landing 存量 flaky，spec 自身标注）、`drawer-dock-stability.spec.mjs:929`（flux S-A"竞速抛硬币"）、`menus.spec.mjs:564-575`（CTX-reopen 计时器竞速）——均早于本批 1-2 个月。
4. **消噪建议（非本批范围）**：几何守阵 ±1px 阈值放宽到 ±2px 或测量期冻结轮询/动画路由，另立测试基建项。

## 验收

`bundle_health` / `token_parity` / `test_plan_docstring_guard` / `test.quick` / `test.full` 全绿；静态 bundle_health 含守阵 #1-#28。评审包 `736ba7964a4d`：r1 三面评审发现 4 条全部修复；r2/r3 复评零发现确认闭合。最终 S4 提交口径：`修 0 / 入池 0 / 检 0/0 / 轮 3`，基哈希 `d07f1dae5bf5`，406 行。计数说明更正：r1 的 4 条 finding 因修复后引文失效未 ingest 入账，故检 T=0（非"ingest 后被 REFUTE 不进账"）——详见 [评审诚信复盘](../review-integrity-retro.md)。
