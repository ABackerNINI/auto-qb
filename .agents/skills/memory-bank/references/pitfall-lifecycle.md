# pitfall-lifecycle — 坑档数据生命周期与命令面

> 计划来源：`memory-bank/plans/26-12-04-0912-plan-pitfall-structure.html` §3.2 / §3.3 / §3.6 / §04「convention」行 / D2 / D7 / D19。
> 数据 schema 单点在 [pitfall-store.md](pitfall-store.md)；命令收录单点在 `.commands/kb/config.toml`。本文只讲**生命周期与命令面**，不复制字段表。
> 改命令先收录进 `kb` 包再改本文；一次性脚本不因跑过一次就升格为命令。

## 1. 载体与终态

坑档只有一种权威载体：`memory-bank/pitfalls/_data/<7 类>/<id>.yaml`，一条一文件，id 全库唯一。
markdown 主档、附件、`_index.md`、`_about.md` 已随 26-12-04 migrate 全部删除；
旧引用改写为 `kb.pit show <id>`，不再有「主件 / 附件谁是原文」这回事。
派生的 FTS5 库 `_data/_index.db` 读时按需重建、gitignore **不入库**。

## 2. 旧三档处置 → yaml 字段

前序计划的三档判据保留，执行形态换成字段与 `status`：

| 旧判据 | 新落点 | 约束 |
|---|---|---|
| 有守阵且已解决 → 整条删 | 文件删除（`git rm`） | 删前守阵测试内必须有注释写明它守的是什么坑；不留墓碑 / 指针 / 附件，复发靠 git 史找回 |
| 无守阵 → 处置压一句 | `fix` 回填；超 2,000 字符才压，删掉的叙事进 `notes` | `guard: null` 时 `no_guard_reason` 必填；`fix` ≤ 2,000 是硬上限 |
| 未闭环 → 保留现状 | `status: open`，字段照填 | 闭环后改 `solved`；`open` 不删、`solved` 不留附件 |

通用动作：

- 复发：只追加 `recurrence_log` 的 `{date, why}`，次数 = 数组长度，不存独立整数；走 `kb.pit recur`。
- 删除或 `git mv` 改 id：含 D / R 的批次额外跑 L3 ⑬ 引用完整性，旧 id 悬空会当场红。
- 写入不设白名单：编辑器直改 yaml；结构由提交前守阵（L1 单文件 / L2 跨条目 / L3 全量）盯住，不靠命令写入口。
- 不提供 `kb.pit add` / `set` / `rm`：迁移、codemod、rebase 合流本来就直接写文件。

## 3. 命令面（已收录的 `kb.*`）

| 命令 | 用途 | 关键行为 |
|---|---|---|
| `kb.find <类> "<现象句>"` | 单跳检索 | 类必选；类内 0 命中自动回退全库并提示；单命中返回全文，多命中只给列表；查空追加 `_data/_misses.jsonl` |
| `kb.find --classes` | 看类目 | 打印 7 类 + 条目数 + 一句话范围，替代读 `_about.md` 那一跳（现 847 条） |
| `kb.find --tag <t>` / `--guard none` / `--recur-min 1` | 切片过滤 | `--recur-min 1` 的 0 条不进、1 条进 |
| `kb.pit show <id>` | 打印单条全文 | 引用一律写命令语义，不写文件路径 |
| `kb.pit recur <id> --why "..."` | 记复发 | 追加带日期与「为什么没命中」的 `recurrence_log` 元素 |
| `kb.pit tag-add` / `tag-rm` | 词表维护 | 闭集 `_tags.yaml` 带 `axis` + `desc`；删有引用的 tag 拒并打印引用条目 |
| `kb.pit check --staged\|--all` | 结构自检 | `--staged` 读暂存快照（闸门挂这个），`--all` 全量；内置校验次数 / 键读取次数两个计数器 |
| `kb.new pitfall <slug> --class <类> --title <标题> --triggers <词,...> [--guard <node-id>]` | 建骨架 | 既有命令从写 md 改成写 yaml；不带 `--guard` 时 `no_guard_reason` 留空逼人工填 |

检索纪律（粗路由在根 `AGENTS.md`）：`commands run kb.active` → `commands run kb.find ...` → `memory-bank/README.md` 细路由。

## 4. 不进命令面的脚本

下列脚本直接 `python <skill-dir>/scripts/<name>.py ...` 跑，**不注册 `kb.*`**，不是命令面的一部分：
`pitfall_import.py`（存量 md → yaml）、`pitfall_migrate.py`（删除 / 审计）、`pitfall_tags.py`（词表与撞词审计）、
`pitfall_index.py`（FTS5 建库）、`pitfall_store.py`（校验内核，供守阵 import）。
一次性迁移跑完就留在脚本层；把它们升格成命令只会多一条要同步的写入路径。

## 5. 删除后的找回

删掉的条目 `kb.find` 不再命中。找回走 git 史：`git log -S"<触发词>" -- memory-bank/pitfalls/` 或
`git log -- <旧路径>`；原计划的 `kb.history` 命令尚未收录进 `kb` 包，收录前以 git 史为准。
重记按新 schema 建 yaml，不回填旧 md、不留「已外迁」指针。
