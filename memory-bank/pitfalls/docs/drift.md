# 文档与代码的一致性

> 摘要: 文档与代码冲突时的裁决顺序、`🚧` 标注到底是什么意思、示例配置文件自己也会漂移, 以及哪些历史记录不必再查。
> 触发: 文档与代码不符, 看到 🚧 标注, 回写知识库, 想删"已实现"的标注, 示例配置过时, 抄示例当底子, examples/minimal.yml, 新示例 yml, 退役文件引用清理

**Refs:** memory-bank/tasks/26-10-06-1917-docs-ui-smoke-comment-residue.md, memory-bank/tasks/26-11-12-0147-backend-stale-ref-utf8-pin.md

## 裁决与标注

### 冲突裁决顺序: 代码 > `memory-bank/` > 根 `README.md` > `想法.md`

- **触发**: 发现文档与代码不一致 / 决定以哪份为准。
- **判别**: 三份文档之间对同一事实说法不同。
- **处置**: 一律**以代码为准并回写**; `想法.md` 是设计草稿, 不随实现同步, 不拿它当事实源。

### `🚧` 的语义是"未实现 **或** 已实现但未经实盘验证"

- **触发**: 看到规则系统一节里的 `🚧`, 想"已经实现了, 可以摘掉"。
- **判别**: `🚧` 覆盖 trigger / execute_once / cooldown、size / trackers / state / hr / date_time / seedtime /
  upload_* / freespace 条件、checking / move_to / reannounce 动作、`stop_following_rules_if`。
- **处置**: **必须保留, 勿因"已实现"而移除** —— 这些属"代码有单测但作者认定未经实盘验证"那一档(曾误删, 已按作者要求恢复)。

## 退役件的引用清理

### 清理退役件的引用时, 验收 grep 必须覆盖**全部受版本控制的文件** —— 只扫 `*.md` 或只扫某个目录 = 假绿

- **触发**: 退役一个脚本 / 文件(删文件 + 改注释 + 回写文档), 用一条 grep 做验收。
- **判别**: 验收 grep 带 `--include="*.md"`、或把面限定在 `memory-bank/` 之类的目录 ⇒ **产品源码(js / py / css / tpl)与 `scripts/` 里的注释不在扫描面内**, 那一侧判绿是假绿。退役脚本名的注释尤其容易漏 —— 常散布在**产品侧**(讲实测数字的出处)与**桩脚本侧**(讲参数怎么配套), 两处都不在 md 面上。
- **处置**: 验收跑 `git grep -n <名>`(**不带** `--include`、不加目录过滤)看全量, 然后**按类判读**: ①受版本控制的代码 / 配置 / 脚本必须 0; ②`memory-bank/` 的冻结件(档案 / 计划 / 报告 / issues / activeContext 切片 / 一次性基线快照)**一律不改** —— 它们记的是"当时是什么样"; ③被 gitignore 的 agent 草稿(`.workbuddy*/`)不属仓库面。注释里的「见 `<路径>`」与正文同等对待: 它也是指路, 指到已删文件就是漂移。
- **复发**: +1 (2026-11-12): 目录级退役(`memory-bank/config-reference/`, 2026-11-08)的清理验收漏掉
  脚本 docstring(print 文案)、docs/ 与 webui static 注释, 活性残留 7 处至本批全仓清零才暴露 ——
  正是本条判别面写的「只扫部分面=假绿」形态, 且多出两个易漏位: **docstring 与 print 文案里也指路**
  (不只是 `# 注释`), **无连字符变体路径**(`configreference` 类)单点 grep 抓不到。为什么没命中:
  路由没到 —— 退役批未对照本条跑全量 `git grep` 验收。指路目标随退役换权威(现行 =
  `src/auto_qb/config/schema/` + validate_config 与键面快照 `tests/unit/fixtures/config_key_surface.txt`),
  改指时先核目标单点仍适用再写, 不适用的删死链保留事实。
- **守阵**: 未下沉 —— 泛化需要一份「退役名册」(哪些名字算退役、谁维护); 已复发 +1, 再评估结论:
  名册仍是缺失前提(退役面无结构化登记, 守阵无法判"哪个名字算退役"), 下沉稳阵成本仍大于收益,
  暂以「退役批收尾必须全量 `git grep` 退役名(含变体)」为流程约束; 第 3 次复发再立名册。

## 示例文件漂移

### 抄既有示例/文档里的配置当新配置的底子前, 先过一遍 fail-fast 校验 —— 示例文件自己可能已经过时

- **触发**: 写新的示例配置 / 测试 yml, 顺手拿 `examples/minimal.yml` 或 README 里的配置片段当底子。
- **判别**: 示例文件**没有守卫测试盯着**, schema 演进后无人回写 —— 旧键名 / 旧值形态过不了当前
  fail-fast 校验(校验单点 `config.validate_config`, 分节实现在 `config/validation/`),
  且旧写法还可能被解析器**静默忽略** = 功能实际是关的。抄之前先 `load_config()` 验一遍就知道。
- **处置**: 新示例文件落盘后**立即 `load_config()` 验一遍**(它就是校验单点, 别信底子);
  发现既有示例漂移**一行不改** —— 属计划外缺陷, 报告交用户决定(范围守恒)。
- **守阵**: `tests/unit/test_config_load.py::test_example_minimal_yml_passes_fail_fast` /
  `test_example_docker_config_yml_passes_fail_fast` —— 两份示例过 fail-fast 校验 + 钉各自承诺的
  开箱语义/容器契约字段; minimal 守阵红验过(HEAD 旧形态 → 红)。新示例文件进来时往这里追加一条。

## 不必再查的历史记录

### 已落地的历史项 + 仍敞着的 TODO

- **触发**: 想确认某条历史设计是否已实现 / 找 TODO。
- **判别**: 见下两串。
- **处置**:
  - **不必再查**: 单实例锁与 fail-fast 全量配置校验(2026-09-05)、三个种子事件触发时机(2026-09-12)、
    HR 判定单点化与 tags/category/trackers 的 `:ignore_case`(2026-09-12)、集数标签模板(2026-09-05)。
  - **仍留的 TODO**: `config/loaders.py` 的 `# TODO: optimize`; `CheckAction.execute` 闸门 0 上方
    "未完成且暂停的种子 recheck 后仍未完成会再次校验"(有 3 次/日冷却兜底, 未彻底处理)。
