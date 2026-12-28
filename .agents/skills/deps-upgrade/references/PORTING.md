# PORTING — deps-upgrade(自制: 依赖巡检与抬升)

轨道移植 runbook 单点: [memory-bank/references/PORTING.md](../../memory-bank/references/PORTING.md) —— 双场景详版/配置落点/回落语义一律以它为准, 本件不复制, 只声明本 skill 的依赖面(照实核实)。

| 依赖面 | 内容 |
|---|---|
| 数据件 | `project/deps.toml`(watch 条目/`[joint]` 联动清单/`[[support]]` 支持矩阵/bump 白名单)+ `project/impact-map.md`(依赖盘点/联合分析 runbook/落盘口径) —— 项目事实单点, **移植 = 只替换 `project/` 目录**(schema 见 SKILL.md「project/ 目录(移植边界)」) |
| 配置键 | `<skill>/config/project.toml` `[user_agent] value`(HTTP User-Agent 项目标识, 计划 26-11-17-0010 S11 批9b 外置 —— 缺省回落通用 `deps-upgrade/1.0 …` + stderr 提示, 非静默); deps.toml `[paths]`(lockfile/pyproject 路径, 默认 `uv.lock`/`pyproject.toml`); 检测脚本只读无状态、硬编码零项目词 (本项目实例值在本仓两份配置里) |
| 可选守卫 | 无 |
| 其它 | 被测对象: 项目的 `uv.lock` + `pyproject.toml`; 网络(PyPI/GitHub API, 单源失败标 `[unreachable]` 不炸整体); 巡检决策消费项目的 task id(本项目实例: `test.full`/`env.sync`)与 memory-bank(`kb.new report`/`kb.wrap`) |

## 需要哪些别的单元 (单拷即可复现)

- **通用单元**: commands 引擎(仅用于调用目标项目的测试与记账 task id; `scripts/check_updates.py` 纯 stdlib, 零跨单元 import, 自带测试全绿)。
- **项目侧工具(不随本单元移植)**: `uv.lock` / `pyproject.toml`、PyPI/GitHub API、目标项目自己的 task id 与 memory-bank 名额; 本单元 `project/` 两件按目标项目现状重写。

- **新项目绿地**: 拷 skill + 照 SKILL.md schema 新写 `project/` 两件。
- **开发中途存量(重点)**: 从现有 lockfile/pyproject 盘点依赖起稿 `project/deps.toml`(watch 型逐个挑、pin 型默认全扫), 支持矩阵留待首轮分析回填 —— 联合分析 runbook 模板照 `project/impact-map.md` 结构填。

## 从 SKILL 外迁的实现细节(正文只留调用方判据)

- **检测输出契约**: `scripts/check_updates.py` 的 stdout markdown —— watch 型按分支线(stable vs dev)报最新 tag / 发布时间; pin 型从 `uv.lock` 读当前钉定版、PyPI 查最新, 列「当前→最新」+ 版本线 + 是否已支持(对照 `deps.toml` 支持矩阵); 单源失败标 `[unreachable]` 不炸整体。脚本无缓存无 state、不写任何文件, Python 标准库 only、不引入新依赖、自身禁 emoji 纯 ASCII, 移植零改动。
- **三特殊联动的取舍理由**: qbittorrent / libtorrent / qbittorrent-api 任何一者有更新都要联合分析 —— 一个的升级会影响另两个的适配; 四工位 runbook 在 `project/impact-map.md` §3。
- **分档表来源**: 四条件全绿自动 bump 借鉴 Renovate automerge checklist。
- **单包 bump 的理由**: 一次只动一个包 —— uv 锁粘性、diff 最小, 回滚 = revert 一个变更单元。
- **新能力处置**: 🟡/🔵 举例含新端点合并请求、性能修正; 新能力的正确做法是加探测项(字段存在性 / 响应双形态), 不是抬版本下界 —— 最终目的为支持 qB v5.2.3 及之后所有版本。
- **两件 schema**: `deps.toml` = watch 条目(上游 repo / 分支线 / tag 过滤) + pin 扫描开关与豁免 + `[joint]` 联动清单 + `[[support]]` 支持矩阵锚点(检测脚本数据源, 改这里不改脚本); `impact-map.md` = 依赖盘点 / 影响面指要(写路径引用, 不整抄) / 联合分析 runbook / 本仓库 task id / 报告与 issue 落盘口径。
