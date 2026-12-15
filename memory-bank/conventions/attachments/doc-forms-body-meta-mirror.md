## 正文 `.meta` 镜像块口径 (plan/report)

> 随守卫落地外迁 (2026-12-16, issue 26-12-15-0143); doc-forms.md cap 余量见零, 指针行留主题文档, 细节在此。

plan/report 模板在正文封面把 head 的 `doc-added` / `doc-updated` / `doc-status` 人工双写成 `<b>doc-*</b> 值` 镜像行, 容器两种形态: `<div class="meta">…</div>` 与 `<p class="meta">…</p>` (后者存量见 26-12-13-1735 交接计划 / 26-12-04-2049 报告; `metagrid` / `metaline` / `meta-row` 容器不带 doc-* 镜像行, 不在守卫面)。

**口径** (2026-12-16 定, issue 26-12-15-0143 §03):

- 只对**含镜像块**的件生效; 无块的存量件豁免。
- 镜像了的 `doc-*` 键与 head 对齐: `doc-added` / `doc-updated` **逐字相等**; `doc-status` 以 head 状态词**开头**后可接括注 (如 `Done(P1/P2 已实施验收)`), 不做逐字相等 —— 版本史细节活在正文「版本」行, 不进镜像。
- head 是唯一权威: `kb.bump` 只抬 head 时正文会停在旧值 (存量 12 份 16 处漂移已随守卫落地同批清理, 2026-12-16)。

> **单点**: 守卫 `test_docs_forms.py::test_body_meta_mirror_consistency` (pytest 面; 提交闸门 `gen_doc_map --check` 不查镜像, 纯文档轮靠收尾 test.full 兜底)。改口径先改守卫与本文档, 别手抄正则。
