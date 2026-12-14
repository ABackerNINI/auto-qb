# 降级自查(无子代理能力的工具环境)

当工具环境起不了只读评审子代理时, 主 agent 自己按同一规程评审 —— **只是把 reviewer 换成自己, 不是绕过台账的口子**。产出仍过引文校验、仍进纪律链, 判据与正常评审同源。

## 做法

1. 主 agent 按 [checklist.md](checklist.md) 20 条**逐条**自查, 产出与正常评审同 schema 的发现列表(schema、相关性/严重度判据、不报清单、分级处置见 [SKILL.md](../SKILL.md)「收轮·产出 schema / 不报清单 / 相关性裁决 / 分级处置」(单一来源, 此处不复述); 收件/计数/修复循环等机械口径另见 [mechanics.md](mechanics.md) ⑤⑦ 补充)。
2. 开轮: `commands run review.dispatch` 照常生成派遣单与 `control/`、`r<N>/inbox/`; 用 `--faces all` 作单面替身(此时主 agent 自兼 reviewer)。
3. 主 agent 把发现写进 `r<N>/inbox/findings-all.json`, 再走 `commands run review.finalize` 收轮(post → 没交件检测 → ingest → counts → 闭合打印 trailer)。**不降级回"贴正文"老路** —— 缺件/坏 JSON 同样 rc=2 停手, 不手抄。
4. 自我裁决**从严**: 相关性与严重度取保守侧; 拿不准的入池。引文没过 `commands run review.check` 的不采信。
5. **基哈希照常要求**: `· 基` 照填末轮 pack 输出值; `· 检 P/T`、`· 轮`、发现×修复对照表一律按 [mechanics.md](mechanics.md) ⑦ 留痕口径现算, 不手算。

## 与正常评审的差异

- 开工自检(pre 相位)已随 D10 退役, 降级自查**不写** `pre-*.txt`, finalize 也不因缺它作废 —— 与有子代理时同一口径。
- 其余(修复循环封顶两轮、100 行自查阈值、复评封顶、trailer 全字段)与 SKILL.md「一条直线」三节完全一致, 无独立分支。
