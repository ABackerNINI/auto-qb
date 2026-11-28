# cap 外迁坑档条目后留空 ### 标题 = 三字段守卫判红

> 摘要: cap 外迁坑档条目后留空 ### 标题 = 三字段守卫判红
> 触发: cap 清理, 文档外迁, attachments, 留空标题, 空条目, 三字段守卫, test_kb_pitfall_entries_have_required_fields, 坑档条目缺字段

## 本篇只回答

坑档条目整段外迁到 `attachments/` 后，主文件该留什么才算没造出空条目。

### 坑档条目外迁后把 `###` 标题留在主文件只挂指针

- **触发**: 清 cap 债务按固定动作外迁 `pitfalls/**` 的 `###` 条目 —— 正文搬进 `attachments/`，主文件保留原标题 + 一行「已外迁 → ...」指针。
- **判别**: `commands run test.full` 报 `test_kb_pitfall_entries_have_required_fields` 红，错误形如 `条目「<原标题>」缺字段: 触发 / 判别 / 处置`；`kb.check` 与 `doc.caps -- --strict` 都不报这条，只有 pytest 守阵能抓。2026-11-28 实测：`tmpdir.md` 外迁「测试基线的临时目录与覆盖率文件必须落在仓库外…」后留空标题即中招。
- **处置**: 主文件连 `###` 标题一起删，只留 `> 已外迁: <摘要> → [attachments/<文件>.md](attachments/<文件>.md)(YY-MM-DD cap 清零)` 一行；标题与正文原样留在附件（附件头部三行元数据照填）。`##` 级小节不进条目扫描面，保留标题 + 指针合法（`ops/console-encoding.md` 多处既有先例）。
- **守阵**: `tests/unit/test_memory_bank_docs.py::test_kb_pitfall_entries_have_required_fields`；外迁后先定向跑 `commands run test.one -- tests/unit/test_memory_bank_docs.py`，再跑全量。
- **复发**: 0 (复踩时在此行追加「+N (日期): 为什么没命中」, 无复发可删本行)
