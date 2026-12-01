# RM04-39 真机验收: 未开始种子原生改目录即时成功 + 完成但缺文件仍硬拦 —— 2 PASS / 0 FAIL / 0 BLOCKED

> 摘要: 计划 26-12-01-0425 P4 真机用例补齐。环境2(C盘机 56589/56590)实跑 `[RM04-39]`，A 正向腿证明未开始种子不走整组迁移闸门、即时原生 `setLocation`、零 job/零延后；B 负向腿证明完成但声明文件被删仍 `GATE_SOURCE_MISSING` 硬拦；A3 幂等腿暴露并修复产品 store 快照滞后导致的重复下发。
> 档位: L3(脚本自动断言 + 负向对照内建)。
> 用例: `tests/real/rm04_relocate/test_rm04_never_started_native_move.py`。

## 01 环境与基线

- 基线提交: `e2fa53e2827a4d143ae2127f43e6a77570f23432`(计划提交；本轮实现改动尚未提交)
- 环境: 环境2(C盘机)，主 56589 / 副 56590，qB 5.2.3，WebUI 免鉴权；真实种子 0 个全暂停，自造 0 个
- 起停: `commands run real.up -- --port all` → `[ok] 56589 启动成功` / `[ok] 56590 启动成功`；收尾 `commands run real.down` → 双实例优雅退出
- 守卫: 开工 `real.guard` 双实例 `[ok]`；两遍真机后复跑 `real.guard` 双实例真实种子 0、自造 0
- 串行: `tests/real/rm04_relocate/conftest.py` serial.lock + 环境 fixture

## 02 执行结果

| 轮次 | 命令 | 结果 | 说明 |
|---|---|---|---|
| 耐久断轮 | `commands run real.run -- --case RM04-39 --yes` | `[FAIL] real.run` / `1 failed in 7.03s` | A3 幂等腿红: 产品 store 快照仍为 src，qB 现场已到 dst，复投返回 `started` 而非 `skip`；非环境假红，判产品幂等缺口 |
| 修复后 pass1 | 同上 | `[ok] real.run` / `1 passed in 6.00s` | 全链 A1/A2/A3/B/Z 绿 |
| 修复后 pass2 | 同上 | `[ok] real.run` / `1 passed in 7.29s` | 清场重造后独立复跑，全链复绿 |

正式两遍 run log 均 `[ok] real.run` + `1 passed`；断轮保留为产品缺口实证，不抹除。

## 03 断言面

- **A1 前提**: real-fake 无数据种子落 `case/src_never` 后 `qb.pause` → qB `progress=0`、state `stopped*`、`src/rm04c39never.bin` 与 `.!qB` 孪生均不在盘；BT_backup 的 `<hash>.fastresume` 在场 —— P1 实测结论(存在性只代表已添加)在真机再证，产品未据此误判已开始。
- **A2 正向**: WEB `POST /api/torrents/{hash}/location` 带 `confirm=false` → status `ok`；`summary.started>=1 / blocked=0 / accepted=0`；started 项 note 含「未开始种子: 原生改目录(无搬迁)」、`job_id` 为空、reasons 无 `source_missing`；qB save_path 翻到 dst，dst 无数据文件与孪生；零 job 账；日志「迁移发起」零增量、「原生 setLocation ->」恰 +1。
- **A3 幂等**: 同 hash 同 dst 复投 → `cls=skip`、started=0、accepted=0；save_path 不动、零 job、原生锚点零增量。修复前此腿红，修复产品 `_live_at_dst` 现场双读后绿。
- **B 负向对照**: 带数据种子校验完成(product store progress=1.0)后删除声明文件 → 同法投 location → `blocked`，gate=`source_missing`、文案含「源文件缺失」；无 started/accepted；save_path 不动、零 job、原生锚点零增量 —— E2.2 零搬移假成功防护不回退。
- **Z 收尾**: 产品 `AppProc.stop`(禁 taskkill) → `rm_all_fakes` 删净 → `case` 树 `purge_tree` 删净(不递归删穿链接)。

## 04 产品缺口与修复

- 断轮根因: 原生 `setLocation` 由 qB 立即改 qB 侧 save_path，但产品 store 要等下一拍同步；紧接着复投同一 hash+target 时 `_native_move_item` 只看 `rec.save_path`，漏判已到位，重复下发。违反计划 §01 幂等黄金法则。
- 修复: `relocate_exec.py` 新增 `_live_at_dst(client, records, target)`，现取 `torrents_info(torrent_hashes=...)` 的 save_path 作为第二道幂等门；store 快照或 qB 现场任一在 dst 即 `skip`；现场读失败/读不全一律 False 保守回落原判定，不把读失败伪装成功。
- 单测守阵: `tests/unit/test_relocate_never_started.py` 新增 `test_never_started_native_move_idempotent_when_store_stale`，以 qB 现场副本模拟快照滞后，断言复投 skip 且零重复下发。

## 05 产物落点

- 用例: `tests/real/rm04_relocate/test_rm04_never_started_native_move.py`
- 证据: `tests/real/.work/rm04/never_started/`（`rm04_39_{A1,A2,A3,B,Z}_<stamp>.json`，gitignored，每断言段一份，时刻后缀防覆写）
- 测试基线: `memory-bank/testing/baselines/26-12-01-0729-relocate-never-started-native-move.md`（7111 passed + 6 skipped，TOTAL 31820）
- 计划: `memory-bank/plans/26-12-01-0425-plan-relocate-not-started-move-false-block.html`（P4 本轮闭合）

## 06 统计与结论

**PASS 2 / FAIL 0(修复后) / BLOCKED 0**；修复前 1 断轮如实保留并列。P4 真机用例已补齐，A/B/A3 三腿分别钉住即时放行、E2.2 硬拦、快照滞后幂等；无产品回归，无环境假红混入 PASS 计数。
