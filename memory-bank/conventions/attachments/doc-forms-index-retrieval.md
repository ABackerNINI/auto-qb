# 文档形态: 索引与检索

> 摘要: `conventions/doc-forms.md` 的索引与检索协议(四工位零索引 / 坑档索引 26-12-04 退役 / gen_doc_map 机检) —— 整节逐字外迁, 本节是该主题的现行权威。
> 触发: kb.nav, kb.index, gen_doc_map, 索引, 检索, 机检, 台账

## 索引与检索 (2026-11-08 重构后)

- 记录层(四工位)**零索引**: `plans/` `reports/` `issues/` `tasks/` 的 `_index` 全部退役 ——
  人走 `commands run kb.nav`(台账/专题视图**现算, 不落盘**; 默认只展**活跃**专题, `--topic <key>` 单专题下钻),
  agent 走 `grep -rn "<词>" memory-bank/`。
- **坑档索引已整体退役** (2026-12-04, 计划 26-12-04-0912): 原「pitfalls 类 `_index.md` = 全库唯一
  生成索引例外」连同全部坑档 md/附件删除, 检索改走 `commands run kb.find`(现象句单跳;
  FTS5 `_data/_index.db` 不入库、读时重建); **坑档条目 yaml 是唯一权威**, 没有生成物可手改,
  `kb.index` 收缩为兼容空跑入口 (gen_all 生成集合为空)。2026-11-18 的触发行不截断机检
  (issue 26-11-18-0326) 随索引退役失去对象; 写三行头「触发」行仍把高区分度词放前面
  (利于 grep/kb.nav 扫读), 但不存在「前 ~120 字符才进索引」的暗预算。
- 机检(无物化文件): 缺主键 / **主键形态越界(逗号·非 kebab)** / 状态词表越界 / 单向认领链
  = `gen_doc_map.py --check`(fail-closed: 空库判红, 2026-11-17 计划 26-11-17-0010 S2 摘出
  `kb.check` 默认链、经 `kb.docmap` 显式挂载, 提交闸门经 commands 引擎指向该 task, 纯文档轮也覆盖)。

## 导航页口径 (2026-11-07, 2026-12-11 修订)

- **导航页口径 (2026-11-07)**: `kb.nav` 五态渲染: `ok`(可下钻)/`ext`(KB 非台账, 可打开)/`repo`(仓库根如 `resources/`, 不可点)/`basename`(失效按 basename 在 `testing/baselines/attachments/` 找回)/`dead`(真失效; 含历史预期死链 35 条, 计划 §07 R1, 非机检故障)。解析只在 `nav_data`, 不改 `collect()` 扫描面与「台账件」定义; 判据对齐 `check_claim_chain` (ref=仓库根相对; 归档回退仅 `testing/baselines/`), 页面「未入库」≠丢件。**该 `basename` 归档回退随旧归档口径一并退役**(2026-12-11, 计划 26-12-11-1024): `attachments/` 已全清、不再外迁, 这条回退仅对历史残留目录生效, 新裁掉的切片引用直接判 `dead` (按拍板接受死链)。

