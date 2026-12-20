# 文档形态: 主键形态 (单值 kebab)

> 摘要: 从 [doc-forms.md](../doc-forms.md)「主键形态」整段逐字外迁 (2026-12-20 cap 清零); 档案 `**Topics:**` 与四形态 `doc-topic` 的单值主键口径与反例。以下正文逐字保留, 不压文案。
> 触发: 主键形态, Topics, doc-topic, kebab, 逗号复合键, gen_doc_map

- **主键形态 (单值, 2026-10-18 收紧)**: 档案 `**Topics:**` 与四形态 `doc-topic` 只能一个 kebab 主键 (`^[a-z0-9]+(-[a-z0-9]+)*$`); 逗号复合键会被当单键 → 检索落空 / 视图错分组 / 名录异形 (issue 26-10-18-0858; `kb.pit show doc-topics-comma-composite`)。多对多走 `**Refs:**` 双向链 (见「认领链」), 不占主键; `gen_doc_map --check` 对逗号/非 kebab 判红。**反例**: `**Topics:** webui-detail-panel-redesign, webui-drawer-templates`。
