## 状态词 (5 词, 四形态共用)

> 从 [doc-forms.md](../doc-forms.md)「状态词」整段外迁 (2026-12-13 cap 清零); 以下正文逐字保留, 不压文案。

`Open` → `In Progress` → `Done` | `Dropped` | `Superseded`

映射: issue `Fixed`→Done / `WontFix`→Dropped / `Duplicate`→Superseded; 档案 `Pending`→Open / `Completed`→Done / `Abandoned`→Dropped; plan Open/In Progress/Superseded; report 出厂即 `Done`(不得停在 Open/In Progress, 退役只走 Dropped/Superseded; 机检 `test_docs_forms.py::test_reports_are_done`)。

> **单点**: 5 词表定义在 `_common.DOC_STATUSES` (gen_doc_map 与 test_docs_forms import 同源, 不手抄); 表外值被 `kb.status` 与 `gen_doc_map --check` 拒 (2026-10-16, `kb.pit show doc-status-meta`)。与档案 4 词表 (`In Progress/Open/Done/Dropped`) 不同, 别套用。
