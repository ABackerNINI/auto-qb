# 交接文档: 整组迁移同文件夹多辅种组锚点碰撞(src==dst)修复(issue 26-12-05-0530)

> **交接时间**: 2026-12-06 02:50(会话 token 将尽, 用户指示收口)
> **分支**: `fix/relocate-shared-folder-anchor-collision`(从 develop @ 152e8691d 拉出, 本文件随该分支首提交入库)
> **一句话现状**: 代码修复 + 守阵 + 真机用例 + 文档回写**全部完成并已验证**(全量闸门 7379 passed / 7 skipped); **评审链未走完**(r1 正确性面只交了 1 条 P3 nit, 测试缺口面两次被上游中断未交件, 用户裁决「最后那个 review 质量不高, 舍弃」); 因此本分支**未经评审闸门**, 由用户授权用原生 git 提交跳过闸门。
> **接手第一件事**: 见 §6「下一步」—— 先补完评审(或按用户新指示), 再决定合流。

## 0. 必读(按序)

1. **issue**: `memory-bank/issues/26-12-05-0530-bug-relocate-shared-folder-anchor-collision.html` —— 生产事故取证、根因链、建议修法(§01–§06)、实际修法与偏差(§07「修复后补充」, 已回填)。
2. **坑档**: `kb.pit show relocate-shared-folder-anchor-collision` —— 新入册的结构化坑档(判别/处置/守阵); 同族先例 `kb.pit show windows-relocate-traps-save-path-direct` 已记 `recurrence_log` 一条(复发 1 次)。
3. **架构事实**: `memory-bank/architecture/hr-groups.md` 「整组迁移」节新增「作用域成员判据」条。
4. **真机基线**: `memory-bank/testing/real-baselines/26-12-05-0732-real-rm04-shared-folder-groups.md`。
5. **本批全量基线**: `memory-bank/testing/baselines/26-12-05-0736-relocate-shared-folder-anchor-collision.md`(数字权威)。
6. **任务账**: `memory-bank/tasks/26-12-05-0530-relocate-shared-folder-anchor-collision.yaml`(status Done, verify 步 done 带证据)。

## 1. 生产事故与根因(已定案)

- **现场**: 2026-12-04 19:14, 生产 auto-qb(commit `8ac37f148`)一次批量迁移 35 个种子拆 19 个 job。`Tanuki.to.Kitsune...` 一个子文件夹下有 9 个不同辅种组(每集一组)。先发起的 E09 组建出 file_links 在途 job 后, 同文件夹后续组在算源位置时命中它的作用域, `src` 被解析成它的 `dst`(= 本次 target), 即 `src == dst`。
- **后果**: E06 组(9 成员)→ 建链自链接 `[WinError 183]` → 重建 3 次耗尽 `rebuild_exhausted`; mover 文件已被 qB 搬到 H 盘, 其余 8 个成员 save_path 仍在 R 盘且原路径无别名 → **悬空**(qB 显示 100%/stalledUP, 触发读盘或重启才暴露)。单成员组「碰巧正确」但 job 账 src==dst 来源记错。
- **根因**: `_physical_anchor` / `resolve_physical` / `scope_hit` 把「内容根相同」当成「同一组成员」, 不校验成员; 且执行链三处「已在目标位置」幂等判断拿账面 save_path 与 target 比, 与 job 的 src 来源(锚点)口径不一致, 全没拦住。
- **生产现场遗留**(代码修复范围之外, 需用户操作): R 盘那 8 个悬空种子(E06 组非 mover 成员, hash 见 issue §02-C)建议在 qB 侧原生「设置位置」到 `H:\PT\LongSeeding\xloli\小文件拉保种时间` 恢复; E09 组 job `jr-6735c5302ec2` 处于 armed 收尾窗, 等 qB 下线窗由回收 daemon 改写; 失败 job `jr-74260acf61ff` 为终态历史。**本会话对生产 clone 全程只读**。

## 2. 代码改动(5 个源文件, 已定案勿回退)

设计裁决(用户拍板): 逐文件链接形态的成员判据 = **hash 成员** 或 **声明文件恰等于 job.plan.files**; 目录别名形态不要求成员(真实整目录重定向)。

| 文件 | 改动 |
|---|---|
| `relocate_units.py` | `_file_set_of` 文件表归一助手; `RelocateJob.covers_members`(hashes ∪ plan.extra_members) / `covers_files`(plan.files 恰等) / `covers`(判据单点); `scope_hit(..., *, hashes, files=None)` 逐文件形态要求 `covers`, 继承条目同款; `resolve_physical` 透传; 新 `GATE_ANCHOR_COLLISION`; 纯函数 `rebuild_exhausted_hint` |
| `relocate_exec.py` | `_physical_anchor(..., hashes)` 走 `scope_hit` 成员判据; `_start_job` 锚点==目标(平台折叠口径)直接 blocked(零副作用); `_guard_self_link`(链接位==目标拒绝自链接, 先于目录别名占位 rmdir); `rebuild_exhausted` 文案接线 |
| `relocate_plan.py` | `_buckets` 传 `(rec.hash,)` + `fmap`; `precheck_add` 传 `hashes=()` |
| `relocate_lifecycle.py` | `resolve_physical` 透传 `hashes/files` |
| `grouping_mod.py` | `_physical_dir` 加 `hashes/files`; 三个调用点传参; 跨组检测的 realpath 缓存键由 save_path 改为解析结果(否则同根成员组与非成员组共用缓存) |

**验证过的关键语义**(改动前先红后绿): 别名窗内新增的同内容辅种照旧并组(`test_new_member_joins_alias_group` 恢复原语义); 同内容根、文件不同的兄弟组不并组(新反向守阵); 链式再迁移(前任在收尾窗)锚点解析不变(`test_relocate_supersede.py` 全绿)。

## 3. 测试与验证(已完成, 可复跑)

- 单测守阵: `tests/unit/test_relocate_scope_membership.py`(**17 条**, 含 3 条执行入口复现 + 成员判据各分支 + 两层兜底 + 文案)。变异红验: `covers` 恒 True / 恒 False / 两层兜底失效均按预期变红(17 条红 15 条, 余 2 条与变异点无关)。
- 既有用例: 10 个测试文件补传参与语义恢复(详见 `git show --stat` 本分支首提交)。
- **真机**: `tests/real/rm04_relocate/test_rm04_e10_shared_folder_groups.py`(`[RM04-40]`, L2, 438 行)。子智能体两遍 PASS + 主会话独立复跑 PASS(95s)。测试实例已 `real.down` 优雅关闭; 现场 `tests/real/.work` 已清净。
- **全量闸门**: `commands run test.full -- --reason "..."` → **7379 passed, 7 skipped**(148.9s, 覆盖率闸 rc=0); 覆盖基线见 §0-5。
- 定向: `commands run test.one -- <相关 16 文件>` → 520 passed。
- 格式化/符号: `dev.fmt` 过; `test.ascii` 全库 0 新增。

**复跑命令**:
```
commands run test.one -- tests/unit/test_relocate_scope_membership.py tests/unit/test_grouping_relocate.py tests/unit/test_relocate_units.py tests/unit/test_relocate_supersede.py
commands run test.full -- --reason "接手复核"
commands run real.up -- --port all && commands run real.run -- --case RM04-40 --yes && commands run real.down -- --port all
```

## 4. 文档回写(已完成, 勿重复)

- issue 回填 §07(复验 + 实际修法/验证 + 与建议方案的偏差); 状态 Open → **Done**(kb.step 级联, 徽标 + meta 两处一致)。
- 坑档入册 `relocate-shared-folder-anchor-collision`(backend, solved); 家族坑 `windows-relocate-traps-save-path-direct` 记复发 1 次(带「为什么没命中」)。
- 坑档计数 846 → **847**: `tests/unit/test_kb_pit_find.py`(测试名与断言) + `tests/unit/test_kb_pit_index.py`(3 处断言与注释) + `memory-bank/README.md` + `.agents/skills/memory-bank/references/pitfall-lifecycle.md`。
- 真机基线 1 份 + 全量基线切片 1 份; `architecture/hr-groups.md` 增判据一条。
- task YAML: status Done, verify 步 done(证据串含全量与真机记录)。

## 5. 评审状态(未完成, 必须如实看待)

- `review.pack`: 批次锚点 `152e8691d`, **1831 行**, 分面档(正确性 / 测试缺口), 基哈希 `94f0cc3a6893`, 敏感面命中 `test_grouping_state.py` 等 14 处, 红线无。
- `review.dispatch`: r1 已建(`.review-cache/findings/152e8691dfcb/`, gitignored)。
- **正确性面**: 交了 **1 条 P3 nit**(引文已逐字核验 + 主会话独立复现):
  - `src/auto_qb/core/modules/relocate_units.py:738` `_file_set_of` 的 `except (AttributeError, TypeError, ValueError)` **漏 `OverflowError`**: 手工污染 state.json 使 `plan.files` 大小成 `Infinity`(json 默认接受)时, `int(inf)` 抛 `OverflowError` 穿出 `scope_hit` → 打断整批迁移回执。修法: except 元组补 `OverflowError`(或先 `isinstance(size, int)` 再 `int`)。
  - **本会话未修**(用户已裁决本轮评审舍弃, 且 token 将尽)。是否修由接手方按新指示定。
- **测试缺口面**: 两次派遣均被上游中断(第一次限流、第二次流中断), 未交 `findings-测试缺口.json`; 该面**无结论**。
- **用户裁决**: 「最后那个 review 质量不高, 舍弃」。即本轮 r1 整轮作废, **不算已评审**。
- 因未走完评审, `ship.commit` 闸门被用户显式授权绕过, 用原生 git 提交; 本批提交**不带 `Review:` trailer** —— 下一轮 `review.pack` 的批次锚点仍停在 `152e8691d`, 本批改动会自动滚进接手方下一批评审(这是有意为之, 不要补假 trailer)。

## 6. 下一步(建议顺序)

1. **补完评审**(必须): 先 `commands run my-commit-flow.sync` + `ship.gate`, 再 `review.pack`(锚点会自动含本批) → `review.dispatch --faces 正确性,测试缺口` → 两个只读 reviewer 串行派 → `post → ingest → disp` → 修发现 → 按扳机复评 → `finalize`。注意本批 **>400 行且触敏感面**, 需 ≥2 派发。
2. **决定那条 P3 nit 修不修**: 修则同步补守阵(构造 `plan.files` 含 `Infinity` 的坏账账, 断言 `covers_files` 为 False 且不抛)。
3. **剩余风险**(已知未修, 建议入池, 见 §7)。
4. 合流: 评审收口后由用户拍板走 `ship.commit`(或合回 develop 后提交)。**不要**在本分支未经评审就合入 develop。
5. 可选: 真机回归 RM04-01/05/08 未跑(用户当时指示不跑), 需要时补跑。

## 7. 已知未修问题(本批范围外, 建议入池/另开)

1. **A8 残余路径**(issue §06 外): grouping 关闭或 store 查不到分组时, 单独迁移「别名窗内新增的同内容辅种」仍会搬走别名链接(无 handover)。接手方可考虑: `_predecessors_of` 也按文件表认成员, 或 `_start_job` 对「锚点靠非 hash 成员解析出来、却认领不到前任」的请求直接拒绝。
2. **foreign 侦测面对同文件夹兄弟组告警**(既有): 只迁一个组时其余组被记 mismatch 并告警, 用内容根相等判据, 不经 `scope_hit`; 与本次修复同族但未动。
3. **`_summ` 不统计 started**(既有): 日志「迁移执行(N hash -> M 项): ok 0/confirm 0/blocked 0」看着像零动作。
4. **`AGENTS.md` 收尾条目过时**: 仍写「新坑写进 `pitfalls/<类>/<主题>.md` 并重跑 `kb.index`」, 上游 9 笔已把坑档迁 yaml(`kb.new pitfall` / `kb.pit recur` / `kb.find`), 需另会话语义修订。
5. **cap 债务**(既有, 不拦提交): `memory-bank/testing/flaky-ledger.md` 与 `guards.md` 超 8,000; 会话切片 126 条 ≥ 120。

## 8. 环境与现场注意

- **生产**: `D:\Projects\auto-qb`(commit `8ac37f148`)与 qB 16585 **全程只读, 未动**。
- **真机测试实例**: 环境1(D 盘机)主 36595 / 副 36596, 已优雅关闭; 再次使用前 `real.up -- --port all`, `real.guard` 先过。跨 clone 共用, 跑前确认无其他 clone 在测。
- **证据**: RM04-40 证据 JSON 在 `R:\Temp\auto-qb-rm04-40-evidence\`(仓库外, 可随时删); 测试实例里 real-fake 种子收尾已清零。
- **评审缓存**: `.review-cache/findings/152e8691dfcb/`(gitignored, 含 r1 inbox 与 control); 若接手方重开评审, 以新 `review.pack` 的锚点/基哈希为准。
- **本分支提交**: 原生 git(用户授权跳过闸门), 提交信息含动机/影响/实测数字; 未带 `Review:` trailer(见 §5)。