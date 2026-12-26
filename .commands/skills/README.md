# skills 包 · 项目级技能目录（skills.list / skills.show）

小浣熊（Box-Agent 桌面端）没有项目级技能目录：它的技能源全在 profile 下（`~/.office-raccoon/agent/skills` 等），
看不到本仓 `.agents/skills/` 的 26 个 `SKILL.md`。本包把其它 harness 的「目录 → 按需正文」两段式补到命令面
（计划 `memory-bank/plans/26-12-27-0233-plan-skills-command.html`，拍板 D1–D9）。

## 两条入口

| task | 做什么 | 输出 |
|---|---|---|
| `skills.list` | 扫 `.agents/skills/*/SKILL.md` 顶层（跳过点前缀目录），每个技能一行 | `name \| description \| 相对仓库根路径`；`--grep <词>` 大小写不敏感联合匹配 name / description / path |
| `skills.show` | 按 frontmatter `name` 精确匹配，退而按目录名精确匹配 | `# Skill: <name>` + `**Skill Root Directory:** <绝对目录>` + 原样 `SKILL.md` 全文 |

用法（命令只写 task 形态，不抄命令本体）：

- 列清单：`commands run skills.list`
- 过滤：`commands run skills.list -- --grep 测试`
- 读全文：`commands run skills.show -- commands`
- 上层发现面：`commands list` 默认视图的二级折叠行（两条默认 tier=2）；`commands list skills` 展开两条 `when`；`commands show skills.list` 看单条。

## 判据（fail-closed）

- `skills.list`：frontmatter 缺失 / YAML 坏 / 不是映射 / 缺 `name` / `description` 为空 → 收集**全部**错误、stderr 逐条 `[STOP]`、`rc=2`，不静默跳过。description 空白折叠成一行、**不截断**；description 里的 `|` 换成全角 `｜`（保住三段可切）；带 UTF-8 BOM 的 `SKILL.md` 照常解析。
- `skills.show`：找不到或 frontmatter 重名 → `rc=2`，stderr 列近似候选 / 全部同名条目；不猜、不自动选。重名时可按目录名再查。
- 只读：不写任何文件，不写 `~/.office-raccoon/agent/`。

## 边界

- **独立扫描**：只认 `.agents/skills/<dir>/SKILL.md` 顶层；不读 `.agents/skills/.config/sync.toml` 的排除表，不碰 `scripts/sync_agent_skills.py`，与 sync 互不影响（D3）。
- **不并 `.agents/ui-skills`**：那是 `ui-design.list` 的地盘（D9）。
- **不读**用户级 / 内置技能源（D9）；不在 `AGENTS.md` 加指针（D4）。
- 逐条判定与风险见计划 §06 / §07。
