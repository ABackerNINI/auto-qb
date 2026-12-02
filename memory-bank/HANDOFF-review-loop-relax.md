# 交接文档: 评审修复循环比例化(计划 26-11-29-0135)

> **状态: 已完成并归档(2026-11-29)** —— 内容已并入任务档案 [26-11-29-dev-review-loop-relax](tasks/26-11-29-0242-dev-review-loop-relax.md); 本文件保留作过程记录, 不再作为工作入口。

> **交接时间**: 2026-11-29(用户指示「只写交接文档不提交」)
> **分支**: `review-loop-relax`(本地分支, **未推远端**; 基于 develop `8f7468ac`)
> **一句话现状**: B1(立项)已提交 `4b2a8b8d`; **B2(增量快照)实现+测试全绿但未提交**; B3(闸门机检)/B4(SKILL.md)/B5(收尾)未开工。B2 已走五轮评审收敛到零 actionable, 但**分面档只派了 1 个代理**(流程偏差, 补派被用户拒绝), 提交因此暂停。

## 0. 必读(按序)

1. `memory-bank/plans/26-11-29-0135-plan-dev-review-loop-relax.html` — 方案与拍板 D1-D12(+R2 改判: 累计口径)
2. `memory-bank/tasks/26-11-29-0242-dev-review-loop-relax.md` — 任务档案(R0 立档; R1/R2 待收尾 `kb.wrap` 追加)
3. 本文件

## 1. 已完成(勿回退)

### B1(已提交 `4b2a8b8d`)

计划件 + 任务档案, 含 grilling 全部结论(D1-D12)与实测数据(40 批中 24 批 ≥2 轮; blocker 全 0)。

### B2(工作树未提交, 6 个文件)

- `.commands/review/scripts/review_snapshot.py`(新, ~250 行): 增量快照模块。
- `.commands/review/scripts/review_pack.py`: 接线 `record_pack` + 判据行输出(在敏感面/红线预警之后)。
- `.commands/review/scripts/review_content.py`: `SNAPSHOT_CACHE_PREFIX = ".review-cache/"` 进排除面; `SENSITIVE_LINE_RE`/`SENSITIVE_PATH_MARKERS` 收编(闸门仍持同值抄本)。
- `.commands/review/scripts/test_review_pkg.py`: 新增 `SnapshotTest` 11 例; 全文件 159 passed。
- `.commands/my-commit-flow/scripts/commit.py`: 抄本同步 `.review-cache/` 一行。
- `.gitignore`: 追加 `/.review-cache/`。

**终态设计(五轮评审逼出来的, 回退即复发)**:

1. **增量 = 自本批首条有效树(首轮 pack 快照)累计** —— 不是「自上轮 pack」。修 200 行判关闭后补 1 行再 pack 仍是 201 行累计; 单调不可洗。代价: 复评轮后再修也按累计, 多算不少算。
2. **阈值 30 行 + 批级敏感面/红线一票否决**(批级 = pack 本轮现算的 sensitive_hits/red_hits, 不是增量面局部扫描; 增量 '+' 行是批级面的子集, 所以不会再漏)。
3. **fail-closed 单一表示**: 增量不可判定 = `increment: None` → 判据行「关闭」。快照捕获失败/diff 失败/无基线/缓存损坏全部落这一支。
4. **缓存损坏 = 本批基线永久失效到换锚点**(`baseline_invalid`): 写坏 `.review-cache/` 再重跑 pack 不会洗成「增量 0 允许」; 换锚点(新批次)才恢复。
5. **缓存三重排除**: `.gitignore` + `review_content` 排除面(不计行/不进哈希) + pack 的 `untracked_all` 剔除(防记录里含敏感路径字符串被全文扫描自污染); 快照树用临时 excludesFile 排除 `.review-cache/`(否则快照树自带缓存内容漂移)。
6. **输出行**(pack, 在预警行后): `增量: N 行(阈值 30) -> 自查通道: 允许/关闭(...)`; 首轮 `不适用`; 损坏/失效/不可用各有专用文案。

**缓存格式**(`.review-cache/snapshot.json`, 闸门 B3 要读): `{"entries": [...]}`, 每条
`{"anchor", "base_hash", "tree", "increment", "first_round", "corrupt", "baseline_invalid", "sensitive", "red"}`; 每轮 pack 追加, 本批条目恒保留(>40 只裁中间)。

## 2. B2 评审记录(5 轮)

- 轮 1(初始): 322 行, 分面档(触敏感面)——**实际只派 1 个代理(正确性+安全+测试合并), 低于「2-3 按面拆」的规则, 属流程偏差**; 13 发现(1 blocker: 重复 pack 洗基线; 2 major; 8 minor; 2 nit)全修。
- 轮 2: 5 发现(minor/nit)全修, 其中附注点出「补小行洗基线」的第二跳 → 改为累计口径。
- 轮 3: 3 发现(NF1 缓存损坏重建反成基线 / NF2 与计划口径不一致 / NF3 措辞)全修; 计划同步 R2。
- 轮 4: 3 条纯文案 nit 全修。
- 轮 5: 零 actionable。
- 引文校验: 用 `.review-cache` 里的快照树(`git archive <tree>`)重建每轮评审时点快照, 逐轮 `review.check --root` —— 24 条全部 PASS(`检 24/24`)。**这个快照重建法可复用**: 缓存里每条 entry 的 tree 就是当时的评审态。
- 补派测试缺口面代理时被用户拒绝 → 该面未独立评审(测试面已由同一代理在两轮里出过 2 条测试相关发现并修复)。

## 3. 未完成

| 项 | 内容 | 状态 |
|---|---|---|
| B2 提交 | 等用户指令; trailer 拟 `Review: B2 增量快照(pack+缓存+测试) · 481 行 · blocker 0 · 修 24 · 入池 0 · 检 24/24 · 轮 5 · 基 81cc9c4c9a77 · 派发 1`(派发 1 是事实, 偏差需在档案 review 行留痕) | 停 |
| B3 | 提交闸门 `check_review_trace.py` 加 `· 自查 <N> 行` 机检 + 守卫测试 | 未开工 |
| B4 | SKILL.md ①④⑤⑦ 修订 | 未开工 |
| B5 | test.full + 基线切片 + kb.wrap + 接缝终审(批数 ≥2 需做) | 未开工 |

**B3 设计已定(照此实现)**: 解析 `· 自查 <N> 行`(present 但无数字 → 形状红); 出现时依次判: ① `blocker N ≥ 1` → 红(blocker 修复必复评); ② `last_entry(root, base)` 为 None / `corrupt` / `baseline_invalid` / `first_round` / `increment is None` → 红(fail-closed); ③ `sensitive` 或 `red` 非空 → 红; ④ `increment > 30` → 红; ⑤ `N != increment` → 红(声明必须等于实算); 全过放行。失败行带出路「重跑 pack 取新基 + 重派复评」。`decide()` 加可选参数 `selfcheck=None`(测试直调), main() 仅在消息含 `自查` 时读缓存。测试: TraceDecideTest 补 自查矩阵(过/超线/敏感/blocker/无缓存/形状), TraceGateTest 补端到端(pack→改→pack→trailer 自查→rc=0; 无缓存→rc=1)。

**B4 要点**: SKILL.md 铁律句+①(收口触发表加批数=1 豁免 D11)、④(修查分离/委派分工: 修复子智能体修、主会话查、修复者不自查; 子代理续跑能力分支: 支持「向既有实例发消息」则复用, 否则全新派遣+发现清单随包; **措辞不钉死宿主 API 名**)、⑤(扳机比例化 + 累计口径 + 自查通道 + 对照表)、⑦(`· 自查` 字段 + 闸门规则); frontmatter description 同步; 反模式补「自查造假/修复者自查」。

## 4. 环境与坑备忘

- **pack 前置 gate 预跑**(`commands run ship.gate`)本轮耗时 3-4 分钟/次, 五轮评审的成本大头在这里; pack 本身 ~8s(快照 7s)。
- **评审代理复用**: 同一 reviewer 用 `SendMessage` 续跑五轮, 上下文连续(这体验证了方案 D9)。注意: 续跑的最终报告可能被截断, 缺 ②③ 时直接发消息让它补发精简版即可。
- **本批 `.review-cache` 已有 7 条记录**, 其中 entry1 是捕获失败(tree=None)的历史; 不影响后续(基线取首条有效树)。
- 分支是本地分支态: 评审派遣三钉第三钉填「本地分支态(探针 ref 不存在)」; gitee 网络偶发瞬断, 探针失败打「无法核实」继续。
- 用户已明确: **不提交**; 恢复动作(提交/开工 B3)需用户显式指令。