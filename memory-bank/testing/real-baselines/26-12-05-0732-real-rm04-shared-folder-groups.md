# RM04-40 真机验收: 同文件夹多辅种组一次批量整组迁移 —— 3 PASS(SB 两遍 + 主会话独立复跑) / 0 FAIL

> 摘要: issue 26-12-05-0530 修复的真机自检。一个 save_path 下多个辅种组共用同一子文件夹(生产布局), 一次请求批量迁移 —— 三个 job 的源位置都是账面根(修复前后发组会被解析成先发 job 的目标 = src==dst), 组 A/B 逐文件别名各建各的原路径并武装, 组 C 单成员 direct 收口; 产品日志零「建链接失败」。
> 档位: L2(脚本自动断言; 负向对照未内建)。
> 用例: `tests/real/rm04_relocate/test_rm04_e10_shared_folder_groups.py::test_rm04_40_shared_folder_groups_batch_relocate`。

## 01 环境与基线

- 基线提交: `152e8691d`(修复在工作树未提交; 用例文件新加未跟踪)
- 环境: 环境1(D盘机), 主 36595 / 副 36596, qB v5.2.3, WebUI 免鉴权; 真实种子 0 个全暂停
- 起停: `commands run real.up -- --port all` 两实例启动成功; 收尾 `commands run real.down -- --port all` 双实例优雅退出, 恢复到开工前(实例未起)状态
- 守卫: 开工 `real.guard` 双实例 ok(`真实种子 0 个已全部暂停`); 收尾 `real.seed.list` 副实例 0 个种子
- 串行: `tests/real/rm04_relocate/conftest.py` serial.lock + 环境 fixture

## 02 执行结果

| 轮次 | 命令 | 结果 | 说明 |
|---|---|---|---|
| 子智能体 pass1 | `real.run -- --case RM04-40 --yes` | `[ok] real.run` / `1 passed in 97.61s` | 全链 A/B/C 五面断言绿 |
| 子智能体 pass2 | 同上 | `[ok] real.run` / `1 passed in 97.00s` | 清场重造后独立复跑, 复绿 |
| 主会话独立复跑 | 同上 | `[ok] real.run` / `1 passed in 94.62s` | 验收复跑, 绿 |

前两遍 FAIL(133.5s / 134.0s)是用例自身假设「先造的成员就是 mover」, 与产品无关; 修为从 state.json 的 job 账取 mover, 未放宽断言。回归用例(RM04-01/05/08)按用户指示未跑。

## 03 断言面与关键证据

- **回执**: 一次请求 5 个 hash → `status ok`, `summary: started 3 / skip 0 / confirm 0 / blocked 0 / probing 0 / accepted 0`; started 覆盖全部 5 个 hash。
- **job 账(state.json)**: A `jr-…` form=file_links phase=armed reason=''; B 同; C form=direct phase=done reason='direct'。三个 job 均 `src = <case>\src`(账面根 S), `dst = <case>\dst`(T)。
- **qB 账面**: 各组 mover(产品选的)save_path 到 T; 多成员组其余成员仍指 S(经别名读数据, 等 qB 下线窗改写)。
- **磁盘**: `src\Show\A.mkv` 与 `dst\Show\A.mkv` 同 (st_dev, st_ino), nlink 2/2; B.mkv 同; 单成员组 `C.mkv` 原路径已不存在、目标存在。
- **日志**: 「建链接失败」0 条; 「迁移发起」恰 3 条; 「已武装收尾」A/B 各 1; 「单成员组迁移完成」C 1 条。
- **分组视图(GET /api/groups)**: A 两成员一组(`dst` + `Show/A.mkv`), B 两成员一组(`dst` + `Show/B.mkv`), 两组键不同; 迁移前三组键首元都是 `src`。

## 04 产品缺口与修复

本次真机未发现新缺陷。两条既有现象(未修、未入池, 交主会话处置):

- `relocate | 迁移执行(5 个 hash -> 3 项): ok 0 / confirm 0 / blocked 0` —— `_summ` 只数 ok/confirm/blocked, 不统计 started 项, 该行看着像「零动作」。
- 回执备注里的「组外文件」清单随批次时序变化(先发组的数据搬走后, 后发组不再把它列为组外文件), 对逐文件链接形态无影响。
- 子智能体此前担心的 foreign 侦测对兄弟组告警, 在本布局未出现(`全量兜底扫描(arm): 入池候选 0 条`)。

## 05 产物落点

- 用例: `tests/real/rm04_relocate/test_rm04_e10_shared_folder_groups.py`
- 证据 JSON(仓库外, 可随时删): `R:\Temp\auto-qb-rm04-40-evidence\`
- 本文件是真机基线记录; 全量测试数字权威见 `testing/baselines/` 最新切片