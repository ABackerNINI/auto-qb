---
name: ui-design
user-invocable: true
description: 'UI 设计专项技能入口：需要界面/视觉设计时，先用 commands run ui-design.list 检索 .agents/ui-skills 下的专项技能，再按输出相对路径读对应 SKILL.md 全文。ONLY WHEN 显式要求 UI 设计（网页/原型/设计系统/配色/排版/海报/PPT 视觉等）才走本入口；DO NOT USE FOR 交付文档、报表、测试、纯文字总结或与视觉设计无关的任务。'
---

# ui-design

专项技能正文在 `.agents/ui-skills/<技能名>/SKILL.md`，不静态罗列技能名（技能会增删、静态列表会过期），一律现查现读。

1. 列全部：`commands run ui-design.list`，每行 `name | 一行描述 | 相对路径`。
2. 收窄：`commands run ui-design.list -- --grep <关键词>`，大小写不敏感，联合匹配技能名 / 描述 / 相对路径（例如 `--grep theme`）。
3. 读全文：按输出第三列的相对路径用 Read 打开对应 `SKILL.md`，再按其指引执行。
