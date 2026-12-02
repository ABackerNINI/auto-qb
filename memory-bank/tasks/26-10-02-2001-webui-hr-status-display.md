# 26-10-02-webui-hr-status-display — WEBUI HR 在线核实信息展示改造

**Status:** Done
**Added:** 2026-10-02 20:01
**Updated:** 2026-10-03 21:54
**Summary:** HR 在线核实展示二轮改造: 上一轮(26-10-01-2216 详情表)后用户反馈 6 条展示问题(站点状态默认折叠 / 表格拥挤需展开全屏倾向覆盖式弹窗 / 老旧未做种种子的默认隐藏 / 表头可点击排序参考种子页 / "B毕业"改"已达标" / 档位·上次核实·状态三段文本结构化重组)。计划 26-10-02-1936 拍板(①用户改判「展开即覆盖式全屏, 不另设全屏钮」; ②a③a④a⑤a 按推荐)后四阶段全部实施并逐笔入库(b50c2873 后端 / 888a0e29 折叠+全屏 / 8cb2da59 表格 / ca77ff23 收尾)。test.full 2309 passed + 3 skipped / 99%(基线 26-10-03-0440); 真机走查待用户执行(唯一待办)。
**Topics:** webui-hr-status-display
**Refs:** memory-bank/plans/26-10-02-1936-plan-webui-hr-status-display-rework.html

## 原始请求

用户: 派子智能体分阶段依次实施 WEBUI HR 在线核实信息展示改造(之前已改造过有文档), 强关联可合并、特大任务拆小防长任务 token O(n^2)、串行不并列、待拍板先询问、主会话只委派总结、代码任务每阶段单独提交、子代理异常失败 3 次停手等人工。问题 6 条:

1. 站点状态需要可折叠, 默认折叠。
2. 站点状态表很拥挤导致多个栏换行, 点击展开后扩展至网页全屏(除导航栏与状态栏), 可考虑覆盖式弹窗。
3. 状态表混入很多老旧(未做种)的种子, 与做种中的混乱; 默认隐藏, 给按钮可查看。
4. 状态表需可点击表头排序, 参考种子页; 暂不做拖动与隐藏列。
5. "B毕业"表达不清, 需更换, 比如"已达标"。
6. 档位"B已达标" / 上次核实(放行判定)"未核实" / 状态"在列 · 最近被见到 10-02 18:33" 三段混乱, 需重新梳理。

先行: 写一份计划文档含简单样式模板, 调整后决定。

## 思考过程与决策

- **编排策略**: 主会话只委派与总结; 计划轮一个子代理完成(调研 + 计划产出一体, 免跨代理上下文搬运); 实施轮按阶段串行派发, 强关联合并进同阶段, 单阶段工作量可控防长任务; 代码阶段每阶段独立提交(ship.commit), 文档轮不提交随本专题入库; 子代理异常失败 3 次停手。
- **计划轮结论**(子代理调研, 详情见计划文档): 5 决策点推荐 —— ①覆盖式弹窗(复用 modal 基建, 状态随节点保留; 内嵌全屏侵入大) ②"毕业"用户可见 4 处全改 + 注释 6 处保留 ③做种中/老旧判定收后端单点 `local_present`(本地库存在含暂停, 暂停仍是义务对象) ④三列结构化(档位徽章 / 核实结论徽章+副行 / 在列徽章+最近被见到副行) ⑤折叠后首次展开才拉数(运行日志 hubLogsToggle 先例)。
- **关键现状**: 排序参考 `shared/sort.js` 三态 setSet(首点降→再点升→复默认), 箭头在 torrents.html; 折叠先例 settings-detail.html:372-397 + config_hub.js:399-406; 本地 join 原料 routes/hr.py 闭包内 manager.store.by_hash; "毕业"可见 4 处(status.py:66 / resolve.py:234,350 / events.py:109) + 注释 6 处 + 测试钉 2 处; ESC 关闭需与 26-10-02-1632(ESC 清筛选)核对作用域优先级; 三套 UI CSS 成对改(守阵锚 aqb:hr-detail-table / aqb:hr-diag 可复用)。

## 实现计划

计划文档 [plans/26-10-02-1936-plan-webui-hr-status-display-rework.html](../plans/26-10-02-1936-plan-webui-hr-status-display-rework.html)(含 5 项可交互样式模板: 折叠过渡 / 覆盖式全屏 / 老旧切换 / 三态排序箭头 / 信息重组)。拍板后串行:

| 阶段 | 范围 | 提交 |
|---|---|---|
| 1 后端 | 明细行只读标记 `local_present`(routes/hr.py join manager.store.by_hash) + "毕业"文案 4 处替换 + 测试 | 独立提交 |
| 2 前端骨架 | 站点状态区默认折叠(首次展开才拉数) + 覆盖式全屏弹窗 | 独立提交 |
| 3 前端表格 | 做种中/老旧过滤 + 表头三态排序 + 三列信息重组 | 独立提交 |
| 4 回归收尾 | 守阵 + 真机走查 + test.full + 基线切片 | 独立提交(回写主会话安排) |

## 子任务状态表

| # | 子任务 | 状态 |
|---|---|---|
| 1 | 调研 + 计划文档(含样式模板)产出 | Done |
| 2 | 用户拍板(5 决策点) | Done |
| 3 | 阶段 1 后端: local_present + 文案替换 + 测试 | Done |
| 4 | 阶段 2 前端骨架: 默认折叠 + 全屏弹窗 | Done |
| 5 | 阶段 3 前端表格: 过滤 + 排序 + 信息重组 | Done |
| 6 | 阶段 4 回归收尾 | Done |
| 7 | 真机走查(用户手动, 需真实 qB + HR 数据) | Open |
| 8 | 切换钮文案「显示老旧种子」→「显示未做种」(2026-10-03 后续修订) | Done |
| 9 | 文案再修订: 「未做种/只看做种中」→「已删除种子/本地仍在列」(2026-10-03 二次驳回) | Done |
| 10 | §8 B2/B3/B4 + C1 四项修复(2026-10-03 后续指派) | Done |

## 进度日志

- 2026-10-02 19:55 — 计划轮完成: sync 2a9932d9 → 定位入口(plans/26-10-01-2216 前案、hr_status.js、views.py、hr/*) → 子代理调研并产出计划 plans/26-10-02-1936(单文件 HTML dark 主题, 5 项 mockup) → 立档本档案。生产文件零改动, 待拍板后按阶段派子代理串行实施。
- 2026-10-02/03 — 用户拍板: **决策点①改判**「展开即覆盖式全屏, 不另设独立全屏钮」(原推荐 a 的覆盖式机制保留, 只去掉"另设钮"的形态); ②a(「毕业」→「已达标」, 注释保留) / ③a(`local_present` 后端 join 单点) / ④a(三列重组) / ⑤a(首次展开才拉数)均按推荐。四阶段串行实施并逐笔独立提交:
  - **阶段 1 后端 `b50c2873`**: `routes/hr.py::mark_local_present` 单点(响应层追加只读 `local_present`, join `manager.store.by_hash`, infohash v1→v2 顺序 casefold 探测, 本地存在含暂停; 不落盘不进轮询载荷); 「毕业」用户可见 4 处改「已达标」(status.py:51,66 / resolve.py:234,350 / events.py:109), 注释按拍板保留。
  - **阶段 2 前端骨架 `888a0e29`**: 站点状态块默认折叠(仅头部摘要行, hubGo 打开分区不再自动拉数) + 「展开」即 fixed 覆盖式全屏(`.hr-full-mask`/`.hr-full-modal` 三套 UI CSS 成对, 让出顶栏/状态栏, 单节点 v-show 不搬 DOM); ESC 挂 lifecycle 退栈链对话框层级(先于 26-10-02-1632「清全部面筛」兜底) + ✕/遮罩两路, dialogs.js escBusy 名单同步; 首次展开才拉数, 折叠态点立即拉取/刷新顺手展开再拉。真浏览器目检发现 atlas `.hb-cut` clip-path 裁剪 fixed 后代坑 → 覆盖层改 .hb-blk 兄弟节点, 坑独立入档 pitfalls/web-ui/clip-path-clips-fixed.md。三套 UI 目检过。
  - **阶段 3 前端表格 `8cb2da59`**: 老旧过滤(默认只看做种中 `local_present`, 与档位 chips AND, 空态文案区分「本地没有 HR 种子」/「该档位暂无」两口径) + 十列三态排序(对齐 shared/sort.js 范式, 模块级纯函数比较器, 空值恒末位) + 三列重组(档位徽章 / 核实结论徽章+副行 / 在列徽章+「观察期·最近被见到」副行)。三套 UI 目检过。
  - **阶段 4 收尾 `ca77ff23`**: 守阵复核 5 项零缺口(零代码改动); test.full **2309 passed + 3 skipped / 99%**(34.59s @ 8cb2da59, 基线切片 [testing/baselines/26-10-03-0440](../testing/baselines/attachments/26-10-03-0440-webui-hr-status-display-rework-done.md))。
- 2026-10-03 04:52 — 收尾回写: 本档案置 Done / 计划 26-10-02-1936 置 Done(§9 v2) / activeContext 切片完结化 + 条目迁出 progress/implemented-webui.md / pitfalls 新立 clip-path-clips-fixed / README.md 与 ui-location-persist.md 旧描述最小修正。**真机走查待用户执行**(唯一未验证面, 子任务表保留 Open)。
- 2026-10-03 23:35 (后续修订 · 文案二次驳回) — 用户驳回上轮「显示未做种 / 只看做种中」: 指「未做种」实为**本地已删除**(不是"没在做种"), 且「只看做种中」的反向态**含暂停等状态**(并非都在做种)。改动(用户可见文案三处): `hrsOldBtnText` 默认态「显示未做种 (N)」→「显示已删除种子 (N)」, 反向态「只看做种中 (M)」→「只看本地仍在列 (M)」; `hrsEmptyText` 已删除视图空态「该站点没有未做种的种子」→「该站点没有已删除的种子」。同层注释(hr_status.js 状态声明 + 切换钮段 + 行集/空态段)与模板注释(settings-detail.html)、守阵标签(test_web.py 两处 docstring + 扫描标签 + 断言文案)一并换词, 并加**旧措辞零残留断言**(`未做种`/`只看做种中` 不得出现在 hr_status.js, 含注释)。语义判据: routes/hr.py:22-36 `local_present` = 本地 qB 库存在该种子(**含暂停**, 与做种状态无关), 键探测 infohash v1→v2 casefold。**保留**内部标识符 `oldOn`/`hrsOldOnOf`/`hrsToggleOld`/`hrsOldBtnText`(沿用「毕业→已达标」只改可见文案保留语义 token 的先例)。测试: tests/test_web.py -k hr 33 passed; test.full **2416 passed + 3 skipped / 99%**(45.75s, 基线切片 [testing/baselines/26-10-03-2335](../testing/baselines/attachments/26-10-03-2335-webui-hr-deleted-label.md))。本轮回写件留在工作树, 等用户提交指令统一入库。

- 2026-10-03 23:47 (后续修订 · 二轮修复) — 用户指令「一并看看」→ 指派并落地 §8 **B2/B3/B4 + 候选 C1** 四项:
  - **B4 退役行徽章语义**. 判据: service.py:1162 退役时把 missing_streak 清零 ⇒ 退役行结构性恒显「失踪 0 波」。改 hr_status.js `hrsPresenceText`/`hrsPresenceCls`: 退役行有放行记录显「已移出」(蓝 hr-pres-out, 与「已核实」同义) / 无记录显「已退役」(中性 hr-pres-off); 「失踪 N 波」只承担活跃行观察期(副行「观察期 N · 最近被见到」不变)。三套 UI CSS 成对改(hr-pres-miss 退役, 新增 hr-pres-out)。
  - **B2 「下次拉取」措辞**. status.py `fresh_text`(下次核对清单) + blocking_reason 兜底 + hr_status.js kv 行标签三处换词, 点明是对账节奏(下次核对站点清单的时刻)非取种进度。
  - **B3 核实结论中间态**. 后端刻意「命中不写 verified」(防伪, 守阵 test_hr_service.py:744/748), 无记录 + 行在列 + 终态档(B/C/D)显「未核实」掩没「已达标」⇒ 前端新增中间态「在列·<档位人话>」(蓝) + 副行「站侧已定论, 行未移出」。**后端零改动**, 只消费现状字段(verified_source/lane/lane_text/active); 新增模块级 `hrsTerminalLane` 判据(仅展示). 严守「切勿改成命中即写 verified」。
  - **C1 wave_ts 跨波冻结(真 bug)**. service.py:522 `wave_ts = prev.wave_ts if prev.ok else 0.0` + 每波 `if st.wave_ts <= 0` 置一次 ⇒ 连续 ok 档 wave_ts 永停进程内首成功波, 违背 model.py:319「本档最近一波完成取的时刻」, 缺席证明新鲜度闸(service.py:1406-1407 `anchor.added_on > st.wave_ts`)用陈旧基准 ⇒ 近几天新加种子拿不到「未列出」批量放行。修法 = 置 0 不跨波继承(本波重算首页时刻); 方向安全(只让合法放行发生, 不新增误放行 —— 缺席仍须本波位置覆盖, 判据在 cutoff_done 非 wave_ts)。新增回归 test_wave_ts_refreshes_every_wave_not_frozen(变异验证: 还原旧码即红)。
  - **未做**: A1 设计确认项(零对象稳态拉长间隔, 产品取舍) / C3(30 天静默淘汰预告) 未动, 仍等指派。
  - 测试: `test.full` **2417 passed + 3 skipped / 99%**(37.22s); 基线切片 [testing/baselines/26-10-03-2348-hr-display-defects-b234-c1](../testing/baselines/attachments/26-10-03-2348-hr-display-defects-b234-c1.md)。回写件留工作树
