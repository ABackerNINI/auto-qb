# 代码注释里的圈号图形符号只在 test.full 暴露

> 摘要: 代码注释里的圈号图形符号只在 test.full 暴露
> 触发: 在 .py 注释/文档串里用 ①-⑳ ⑤⑦ 这类圈号引用 skill 章节号
**Refs:** memory-bank/tasks/26-11-29-0242-dev-review-loop-relax.md

## 本篇只回答

代码注释/文档串里引用 skill 章节号时, 为什么用圈号(①-⑳)会过提交闸门却在 `test.full` 才红, 以及换成 ASCII 写法的处置。

### 圈号引用 skill 章节号: 提交闸门全绿, `test.full` 报非 ASCII 图形符号超量

- **触发**: 在 `.commands/**/*.py` 注释或 docstring 里用圈号(①-⑳)引用 code-review skill 的章节号(如「skill ⑤ 修复循环」)。
- **判别**: `tests/unit/test_ascii_symbol_guard.py::test_repo_matches_frozen` 报「新增/超量 <file> [circled]: 实测 1 > 冻结 0」; 提交闸门(`test.pkg.scoped`)**只跑 `.commands` 包测试**, 不含 `tests/unit`, 所以提交时全绿、`test.full` 才红 —— **闸门绿不等于编码约束满足**。
- **处置**: 注释改 ASCII 写法(`skill 第 5 节(产出与裁决)` / `plan ... 第 5 节`); 写完 `commands run kb.index`; 别去改冻结表(那是存量豁免, 不是新增许可)。
- **守阵**: `tests/unit/test_ascii_symbol_guard.py::test_repo_matches_frozen`(只在 `test.full` 轨, 提交闸门不覆盖)。
