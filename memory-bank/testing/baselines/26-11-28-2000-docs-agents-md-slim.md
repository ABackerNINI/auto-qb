# 7073 passed + 6 skipped —— AGENTS.md 瘦身批终态全绿

> 摘要: AGENTS.md 瘦身批终态全绿
> 基线时间: 2026-11-28 20:00

## 验收数字

```text
TOTAL                                                31453  31453     0%
7073 passed, 6 skipped, 1 warning in 427.03s (0:07:07)
```

## 本改动面

纯文档批, 零代码/测试改动 —— 汇总行与上基线一致(7073+6)。改动面:

- AGENTS.md 整文件重写(7984→4568, LF 归一; 路由与硬约束重排, 装饰三分类清理)
- 锚点回写 4 文件: memory-bank/conventions/collaboration.md / memory-bank/README.md / .agents/skills/memory-bank/SKILL.md / memory-bank/pitfalls/docs/anchor-quote.md
- 新增: .agents/skills/agent-docs/(通用文档产出与瘦身 skill)、memory-bank/pitfalls/docs/write-tool-crlf-char-cap.md(坑档)、memory-bank/plans/26-11-28-1705-plan-agents-md-slim.html+附件(计划件)、memory-bank/tasks/26-11-28-2010-docs-agents-md-slim.md(档案)、memory-bank/active-context/26-11-28-1938-docs-agents-md-slim.md(切片)、memory-bank/issues/26-11-28-1931-test-caps-agent-docs-skill.html(issue)
- 生成物: memory-bank/pitfalls/docs/_index.md(索引重建)
