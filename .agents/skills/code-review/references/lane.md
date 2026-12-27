# review.lane 七步说明

`review.lane` 是存量评审 R4 七步一族命令，子命令写在 `--` 之后第一位：
`commands run review.lane -- <子命令> <args>`。

本文件承接七步的「何时用」与「注意」原文（合并前各步任务块逐字迁入），
与包测试里钉死的七步说明同源；改任一步的说明，两处必须同步。

## manifest

- 何时用：存量评审 R4（计划 26-11-05-2335）：S0 生成/重生成 manifest（批次矩阵+底册切片+覆盖守卫）
- 注意：机器事实源生成器（D14/D17）：freeze 钉定=生成时点基线分支 tip（有远端 ls-remote 现查核验，未 sync 即拒；无远端稳态取本地 HEAD 免核验 D18；任何路线认领后拒绝重生成——冻结基线一经引用不可移动）+ 批次矩阵数据单点在包根 lane.toml（S7 外置：矩阵缺失/TODO 占位=引导性报错 D13），在冻结树临时解包上盘点（互斥+全覆盖守卫，重叠/漏配 rc=1 列清单）。产出 memory-bank/reports/attachments/legacy-review4/manifest.json。--dry-run 只演算

## claim

- 何时用：存量评审 R4：路线会话认领路线（claim -> ship.commit -> start）
- 注意：--route R1..R5 --owner <标识> 必填。freeze 取 manifest 钉值（生成时点核验的基线分支 tip，D17），校验为其 HEAD 祖先 + 本地 HEAD==远端 tip（ls-remote 现查，未 sync 即拒；无远端稳态免核验 D18）+ 树净 + 基线分支。写 route-<R>.json（认领单点，重复认领拒）。认领后尽快 ship.commit 入库(防跨 clone 重复认领), 再 start

## start

- 何时用：存量评审 R4：认领入库后导出冻结快照（repo 外，不切分支不动 HEAD）并打印三件套
- 注意：--route 必填；--fresh 重建快照；--snapshot 覆盖默认 <repo>/../auto-qb-review4-snap/<repo名>。git archive <freeze> 导出 + .snapshot-hash 标记；快照存在且标记吻合则复用（幂等）。打印存量适配三件套与首批文件。--dry-run 在临时目录真实解包后删除（验证 archive 链路不落盘）

## verify

- 何时用：存量评审 R4：每批 reviewer 派遣前与交回后的开工自检/收尾复核（三件套第 3 条）
- 注意：--route 必填。复核：快照在盘且标记==钉值 / 基线分支 / freeze 仍为祖先 / 树净（仅 lane 目录内允许落盘）。通过即打印下一批的文件清单+底册切片+三件套（可直接粘贴进派遣提示）

## batch

- 何时用：存量评审 R4：单批评审完成（引文校验过后）勾选进度
- 注意：--route --id <批次> 必填，--findings N 记该批通过 review.check 的发现数。进度单点在 route JSON（D10/D14）。批次未过 review.check 不得勾选

## done

- 何时用：存量评审 R4：路线全部批次完成后翻终态
- 注意：--route 必填。校验：无 pending 批次（完成判据=批次全覆盖无断号）+ route-<R>-findings.json 与 route-<R>-notes.md 在盘且 findings 是合法 JSON。翻 done 后 ship.commit 入库，S6 聚合会话接手

## smoke

- 何时用：存量评审 R4：S0 验收/环境变更后重验 —— 全环真冒烟（含重复认领与批次未齐两个负例断言）
- 注意：真实跑 claim/负例/start/verify/done 负例/逐批勾选/done 全环，结束删除 route JSON、findings、小结、快照目录（树恢复干净）。需树净；有远端时需网络（ls-remote），无远端稳态免网络（D18）
