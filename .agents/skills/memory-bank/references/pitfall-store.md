# pitfall-store — 坑档条目数据模型与校验不变量（schema 单点）

> 计划来源：`memory-bank/plans/26-12-04-0912-plan-pitfall-structure.html` §3.1 / §3.5 / §04「store」行 / §06 D1–D26。
> 本文是字段、词表、不变量与校验分层的**唯一人读定义**；实现单点在 `<skill>/scripts/pitfall_store.py`（校验内核）。
> 改字段语义先改本文，再改内核与建件骨架，禁止在命令/文档里各写一份。
> 命令面与数据生命周期的单点在 [pitfall-lifecycle.md](pitfall-lifecycle.md)；本文只定 schema。

## 1. 载体与命名

一条坑一个文件：`memory-bank/pitfalls/_data/<class>/<id>.yaml`。

- `id` = 文件名 stem，kebab slug，**全库唯一**（跨类也唯一，避免引用歧义）。
- `class` ∈ 7 类：`backend` / `docs` / `git` / `kb` / `ops` / `testing` / `web-ui`；类枚举单点 `_common.PITFALL_CLASSES`。
- 写入不设白名单：编辑器直改 yaml；结构由守阵在提交前盯住，不靠命令写入口。
- `_tags.yaml` / `_misses.jsonl` 是元数据文件，**不是条目**，L1 校验时显式排除。

## 2. 字段表（§3.1 完整版）

| 字段 | 必填 | 类型 / 约束 |
|---|---|---|
| `id` | 是 | kebab slug，与文件名一致，全库唯一 |
| `class` | 是 | 7 类之一：`backend` / `docs` / `git` / `kb` / `ops` / `testing` / `web-ui`；与所在目录名一致 |
| `title` | 是 | 一句话标题（非空字符串） |
| `triggers` | 是 | 字符串数组，**≥3 个**；`(class, 每个元素)` 全库唯一（开放自由词，不进词表） |
| `tags` | 是 | 字符串数组，**≥1 个**；每个元素必须取自闭集词表 `_tags.yaml` |
| `trigger` | 是 | 何时适用（原「触发」正文，非空字符串）。**不参与唯一性**，与 `triggers` 是两回事 |
| `diagnose` | 是 | 怎么判别（原「判别」，非空字符串） |
| `fix` | 是 | 怎么处置（原「处置」），非空字符串，**≤ 2,000 字符**（单跳检索返回体上限） |
| `guard` | 否 | 守阵测试 node id 或路径（非空字符串）；为 `null` 时 `no_guard_reason` 必填 |
| `no_guard_reason` | 条件必填 | `guard` 为 `null` 时必填（非空字符串），否则必须缺省 —— 两者**互斥且穷尽** |
| `recurrence_log` | 否 | 数组，元素严格为 `{date, why}`（两键均存在且为非空字符串）；**复发次数 = 数组长度**（派生量，不另存整数） |
| `notes` | 否 | 长尾字段（根因 / 现象 / 教训 / 家族关系等）的收容处，自由文本 |
| `status` | 是 | 枚举 `open` / `solved`（未闭环留 `open`；已解决者 `solved`） |

体量口径：整条不设总上限，只有 `fix` ≤ 2,000 字符 —— 因为只有 `fix` 会被单跳检索整段返回；
`diagnose` 与 `notes` 不设上限。

## 3. 词表单点 `_data/_tags.yaml`

```yaml
tags:
  - name: <kebab-tag>
    axis: <栈 | 平台 | 现象 | 工具>
    desc: <一句话语义边界>
```

- `axis` 闭集：`栈` / `平台` / `现象` / `工具`（§05 默认，不引入「层」）。
- `desc` 一句话说清该 tag 的语义边界；缺 `axis` 或 `desc` 的词表项判无效。
- `name` 即条目 `tags` 数组里写的字符串；重名要拒，删有引用的 tag 要拒并打印引用条目（命令面属 `cmd` 步）。
- 词表是闭集：`tags` 里出现词表外的值，由 L2 ⑨ 判红。

## 4. 不变量（写错即红）

1. `triggers` 元素数 **≥3**；`tags` 元素数 **≥1**。
2. `(class, triggers[*])` 全库唯一 —— 跨类重复允许；正文字段 `trigger` 不参与唯一性。
3. `id` 全库唯一（含跨类）。
4. `id == 文件名 stem`；`class == 所在目录名`。
5. `guard` 与 `no_guard_reason` 互斥且穷尽：恰有一个非空值。
6. 复发次数是派生量，等于 `recurrence_log` 长度，不存独立整数。

## 5. 校验分层（§3.5，内核实现口径）

| 层 | 判据 | 作用域 / 数据源 |
|---|---|---|
| **L1 单文件（7 条）** | ①必填字段齐全 ②类型正确（含 `triggers`≥3 / `tags`≥1 / `status` 词表 / slug 形态）③`id` 与文件名一致 ④`class` 与目录一致且在 7 类内 ⑤`fix` ≤ 2,000 ⑥`guard` 与 `no_guard_reason` 互斥且穷尽 ⑦`recurrence_log` 元素 `{date, why}` 形态正确 | 只查改动且匹配 `_data/<类>/*.yaml` 的条目文件；显式排除 `_tags.yaml` / `_misses.jsonl` |
| **L2 跨条目（3 条）** | ⑧`(class, triggers[*])` 唯一 ⑨`tags` 全在闭集内 ⑩`id` 全库唯一 | 改动文件的暂存 blob + 全库条目的**键字段**（只读 `id / class / triggers / tags`，不解析正文，不读 `_index.db`）。⑨ 对键扫描到的每一条逐一比对闭集 |
| **L3 全量（4 条）** | ⑪零 `pitfalls/**/*.md` ⑫零 `attachments/` ⑬引用完整性：所有 `kb.pit show <id>` 的 id 都能解析到现存条目 ⑭条目正文零 `attachments/*.md` 死链指针 | ⑪⑫ 是树级 glob（恒跑）；⑬ 只在含删除(D)或重命名(R)时跑，「现存条目」以暂存树实际 yaml 为唯一依据，禁读 `_index.db`；⑭ 扫暂存树全量条目字符串叶（恒跑，拦 `fix` / `notes` / `triggers` 等处指向已删附件的指针） |

增量闸门 = L1 + L2 + ⑪⑫⑭；本批含 D 或 R 时额外跑 ⑬；`test.full` = L1+L2+L3 全量。
rebase / cherry-pick 不过增量闸门，兜底靠 `test.full`。

### 两个计数器（§3.5 可度量）

记 N = **改动后的暂存树条目数**（校验时实际存在的条目数；新增即 N+1 后的值，删除即 N−1 后的值）：

- **校验次数** == 本批 ACMR 命中的条目数（纯 D 批次为 0，属正常，此时由 ⑬ 兜底）。
- **键读取次数** == N（增删批次都取改动后的值，不写 N±1）。
- 键扫描耗时 < 0.5s @N≈978。

内核对应字段：`Stats.validated_count` = 校验次数，`Stats.keys_read_count` = 键读取次数。

## 6. 建件骨架（`kb.new pitfall`）

`kb.new pitfall <slug> --class <类> --title <标题> --triggers <词,...> [--guard <node-id>]`
产出 `_data/<类>/<slug>.yaml` 骨架：

- 带 `--guard`：`guard` 填非空值，`no_guard_reason` 缺省 → 骨架过 L1。
- 不带 `--guard`：`guard: null` 且 `no_guard_reason: ""`（空值占位）→ L1 必报红，逼人工填「为什么没有守阵」。
- `triggers` 预填 3 个占位元素、`tags` 预填 1 个占位 tag（均需人工换成真值；占位只保证 L1 形态合法，词表闭集由 L2 ⑨ 把关）。

不提供 `kb.pit add` / `set` / `rm`：迁移脚本、codemod、rebase 合流本来就直接写文件，设白名单等于第一天就破例。

## 7. 命令面接口（消费侧）

本文只定字段与不变量；下列**已收录**命令消费这些字段，命令行为不在本文复述（单点见 [pitfall-lifecycle.md](pitfall-lifecycle.md)）：

- 读：`kb.find <类> "<现象句>"` / `kb.find --classes`（检索）、`kb.pit show <id>`（单条全文）、`kb.pit check --staged|--all`（按 §5 分层校验）。
- 写：`kb.pit recur <id> --why "..."`（追加 `recurrence_log`）、`kb.pit tag-add` / `tag-rm`（维护 §3 闭集词表）、`kb.new pitfall`（§6 骨架）。
- `pitfall_import.py` / `pitfall_migrate.py` / `pitfall_tags.py` / `pitfall_index.py` 是一次性脚本，不进命令面；理由同上（迁移合流直改文件）。
