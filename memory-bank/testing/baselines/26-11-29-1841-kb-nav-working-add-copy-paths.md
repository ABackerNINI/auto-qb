# 7095 passed + 6 skipped(根) —— kb.nav 右键加入正在处理顺带复制仓库路径

> 摘要: kb.nav 右键加入正在处理顺带复制仓库路径
> 基线时间: 2026-11-29 18:41
**Refs:** memory-bank/active-context/26-11-29-1841-kb-nav-working-add-copy-paths.md

## 验收数字

- `TOTAL: 31666 statements, 31666 missed, 0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7095 passed, 6 skipped in 264.43s (0:04:24)`
- 环境: Windows 本机；`test.full` 经项目 task id 运行，未手工设置 `TMPDIR`
- 范围: 导航页壳右键分发与交互守阵

## 本改动面

- `.agents/skills/memory-bank/scripts/nav_page.html`: ctxMenu 的 working 分发分支按 `links.every(isWorking)` 判方向 —— 加入时先 `toggleWorkingBatch(links)` 再复用 `copyPaths(links)` 复制冻结快照的仓库路径；全达态「移出」方向不复制
- `tests/unit/test_kb_nav_interaction.py`: 新增 `test_ctx_working_add_copies_paths`，静态钉方向判据/顺序/单点点复用，node 回放真实分发体覆盖加入、移出、混合、其他动作四态；临时摘除复制调用时守阵确实转红
