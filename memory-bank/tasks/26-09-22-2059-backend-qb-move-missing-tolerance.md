# 26-09-22-2059-backend-qb-move-missing-tolerance.md — qB 移动 .!qB 后缀误判缺文件修复

**Status:** Done
**Added:** 2026-09-22 20:59
**Updated:** 2026-10-04 20:59
**Summary:** issue 26-09-21-0219(用户现场: qB 移动已完成种子偶发 .!qB 后缀 → 缺文件扫描误判 → 整组误停+MISSING)已认领; 修复计划已出(过渡态容忍 + 连续 3 次上限, 不加配置键), 待用户过目后实施
**Topics:** backend-qb-move-dot-qb

## 原始请求

用户 2026-09-22 指派:「认领issue, 但该issue涉及文件, 需小心, 先给一版修改计划: qB 移动已完成种子时有概率把文件改名为 .!qB 后缀, 导致重新校验并误触缺文件检查」。随后要求按 delivery-artifact skill 产出计划文档(memory-bank/plans/), 并指示「先提交」—— 计划先行入库, 代码实施待计划过目后另行开始。

## 思考过程与决策

- **链路核实**(基线 676f761): 三类触发源(删除 / save_path 变化 / 状态转移)汇于 `_check_missing_files` 单点 —— 修一处覆盖全部; 代表种 2026-09-12 放宽后 errored 可当代表, 恰覆盖重校验改名窗口; 扫描事件驱动, 轮内去重靠 `_missing_scanned_keys`(qbmanager.py:218/:663), 「本轮跳过」= 跳过本次触发事件 → 必须配连续次数上限。
- **取舍**: 采纳 issue 建议修法 1(过渡态容忍)为主体 + 连续 3 次上限兜底残留; 修法 2(移动后按组冷却)降为备选(需持久化状态 + 时序猜测, 升级条件已写入计划 §04); 修法 3(排除校验中)已被现有代码部分覆盖(MOVING 天然不在 complete/errored 集合)。
- **check_filelist 链路不改行为**: CheckAction 决策链 4 失败走 skip、不发 recheck, 最坏后果「跳检白跳一次」, 仅加「疑似 .!qB 过渡态」诊断文案。
- **不加新配置键**: 触发条件本身窄(原名缺失 且 孪生存在); 需要开关时再走 validate_config + schema.py 联动。计数放 store 不落盘(软信号, 重启归零方向保守, 沿用 verified_references 仅内存先例)。

## 实现计划

见 [qB 移动 .!qB 过渡态容忍修复计划](../plans/26-09-22-2038-qb-move-dot-qb-suffix-fix-plan.html):
§02 误判链路 5 步 / §03 修改点 5 项(utils 纯函数 + store 计数 + grouping 判定 + checking 文案) / §05 测试 6 条含 T1/T2 红验 / §07 实施顺序 10 步 / §08 验收标准。

## 子任务状态表

| 子任务 | 状态 |
|---|---|
| 认领 + 锚点复验 + 计划文档(memory-bank/plans/) | 完成(2026-09-22) |
| 守阵 T1–T6 写入 + 红验 | 待开始(用户过目计划后) |
| 代码实施(utils / torrents / grouping / checking) | 待开始 |
| 全量回归 + 数字与基线比对 | 待开始 |
| DEBUG 取证(真机受控移动, 现场自证日志锚) | 待开始 |
| issue 置 Fixed + 实际修法回填 + 索引重建 | 待开始 |

## 进度日志

- 2026-09-22 20:38 — 快进同步 origin/develop(d8d8bdd → 676f761, 本地 0 独有提交, 无冲突); 锚点符号全部复验仍在; 计划文档产出; issue 26-09-21-0219 置 In Progress(用户 20:20 指派认领)。
- 2026-09-22 20:58 — 用户指示「先提交」: 本档案随计划一并入库; 实施待用户过目计划后开始。


- 2026-10-04 18:41 — 状态 In Progress → Done：修复已落码: 过渡态容忍 + 连续 3 次上限(grouping_mod.py / ops_mod.py), 未加配置键; 所认领 issue 26-09-21-0219 已置 Done。