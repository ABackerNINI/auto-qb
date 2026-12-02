# tmpdir · 外部 TMPDIR 拒收 rc=4 的 12 次复发流水(原文归档)

> 摘要: 外迁自 `memory-bank/pitfalls/testing/tmpdir.md` —— 2026-12-03 P0 根治(外部 TMPDIR 改为 `[WARN]` 警告 + 吞掉外部值继续自举, 不再 rc=4)后, 12 次复发流水逐字照搬留史, **未物理删除**。
> 触发: TMPDIR, rc=4, env -u, 复发, 外迁流水, 自举接管

**Refs:** memory-bank/pitfalls/testing/tmpdir.md

- **复发**: 1(2026-11-04)—— AI shell 环境自带外部 `TMPDIR=C:\Users\…\AppData\Local\Temp`,
  裸 `uv run pytest` 与 `commands run test.full`(后台 shell 同 env)双双 rc=4, `env -u TMPDIR` 前缀后正常
  (为什么没命中: AGENTS.md 有该硬约束提示但开工只读了 pitfalls 总索引没进 testing 类索引;
  收尾跑全量换后台 shell 时又忘了 env 随 shell 走)。
- **复发**: 2(2026-11-04)—— 同日不同 clone 再踩同形: `commands run test.quick` 直跑 rc=4,
  `unset TMPDIR` 后过。为什么没命中: 跑测试前没进 testing 类索引(路由没到);
  失败行自带清理配方, 照做即过, 零排查成本。
- **复发**: 3(2026-11-06)—— issue 26-11-06-0330 收尾跑全量: 本 shell 自带 `TMPDIR=H:\Temp`,
  `commands run test.full` 1.3s 内 rc=4(拒收), 前缀 `TMPDIR= commands run test.full` 即过。
  为什么没命中: 又是在收尾"顺手跑个全量"时忘了 env 随 shell 走 —— 与上两轮同款,
  开工/收尾两次跑测试前都应先过一次 testing 类索引。
- **复发**: 4(2026-11-06)—— issue 26-11-06-0247 收尾: 自己的 `test.full` / `test.one` 都加了
  `env -u TMPDIR`, 但 `commands run ship.commit` **内部的闸门** `test.quick` 是同 env 子进程,
  于是提交被闸门拦下(rc=4)。为什么没命中: 把「跑测试要清 TMPDIR」记成了「我的 test.* 调用要清」,
  漏了闸门/流水线里的间接调用 —— 处置: **提交也走 `env -u TMPDIR commands run ship.commit`**。
- **复发**: 5(2026-11-08)—— issue 26-11-08-0703 修复轮首次 `commands run test.one` 直跑 rc=4
  (本 shell 自带 `TMPDIR=H:\Temp`), 加 `env -u TMPDIR` 前缀后全绿; 其后 `test.full` 从第一次就带前缀。
  为什么没命中: 开工只读了 pitfalls 总索引与 conventions 总索引, 没进 testing 类索引(路由没到);
  且把 AGENTS.md「别手工加前缀」读成了不必清 env —— 应把「跑任何 pytest 前先 `env -u TMPDIR`」当固定动作。
- **复发**: 6(2026-11-08)—— 修 Linux CI `test_r4_shortcuts_engine_table_and_keydown` 偶发红时,
  首次 `commands run test.one` 又直跑 rc=4(本 shell 仍自带 `TMPDIR=H:\Temp`), `env -u TMPDIR` 后过;
  本轮其后所有 pytest 均带前缀。为什么没命中: 开工按「先索引后 grep」读了总索引/README, 但定位焦点在
  前端 node 电池, 没顺着 testing 类索引点开本文件 —— 跨专题时最容易漏的固定动作。
- **复发**: 7(2026-11-10)—— issue 26-11-07-1216 修复轮首次 `commands run test.quick` 直跑 rc=4
  (本 clone 的 shell 自带 `TMPDIR=C:\Users\…\AppData\Local\Temp`), `TMPDIR=` 清空后过, 其后全带前缀。
  为什么没命中: AGENTS.md 测试节与失败行都写了判据, 但开工没把「跑任何 pytest 前先清 TMPDIR」
  当固定动作 —— 又一次证明该动作要放在跑测试的第一条命令里, 不是踩到 rc=4 再补。
- **复发**: 8(2026-11-10)—— 修复 GitHub CI 四组 e2e 既有红收尾, `commands run test.full` 直跑 1.0s
  rc=4(本 shell 自带 `TMPDIR=H:\Temp`), `env -u TMPDIR -u TEMP -u TMP` 后全绿; 其后所有
  pytest / test.full 均带前缀。为什么没命中: 开工按协议同步 + 读 kb.active 切片, 但没进
  testing 类索引, 直到失败行打出自检配方才想起 —— 与复发 3/5/6/7 同款「收尾顺手跑全量」形态;
  本轮还额外确认 `ship.commit` 内部闸门同 env, 提交也要带前缀(复发 4)。
- **复发**: 9(2026-11-11)—— webui 双排 title 退役批: 首次 `test.quick` rc=4 后补 `unset TMPDIR` 过,
  但**评审前置链 `sync && ship.gate` 组合命令漏带前缀**, `ship.gate` 内部 `test.quick` 再 rc=4 一次。
  为什么没命中: 已把前缀记成「跑测试的命令要带」, 漏了**组合命令里间接跑 pytest 的非 test.* 环节**
  (ship.gate 预跑闸门) —— 同复发 4 的「闸门同 env」教训换了个入口(ship.gate 而非 ship.commit)再犯;
  前缀应挂在**整条组合命令**开头, 不是只挂 test.* 调用。
- **复发**: 10(2026-11-18)—— 两则 e2e 恒红修复收尾, 首次 `commands run test.full` 直跑 1.0s rc=4
  (本 shell 自带 `TMPDIR=H:\Temp`), `unset TMPDIR` 后干净重跑。为什么没命中: 评审、包生成、文档
  回填每一步都盯住了, 唯独把「跑 pytest 前先清 TMPDIR」留成失败后的补救动作 —— 与复发 3/5/6/7/8
  完全同款; 前缀必须挂在 `test.full` 命令本身, 不等失败行提示。
- **复发**: 11(2026-11-19)—— 置前焦点修复轮: ①首次聚焦 pytest(`uv run pytest tests/unit/test_utils_windows.py`)
  直跑 rc=4(本 shell 自带 `TMPDIR=C:\Users\…\AppData\Local\Temp`); ②加了前缀跑测试后, **评审前置链
  `commands run ship.gate` 又裸跑**, 闸门内部 test.quick 同 env 再 rc=4 一次(同复发 4/9 的间接调用教训)。
  为什么没命中: AGENTS.md 顶部警告读过, 但没把「跑任何 pytest 前先 `env -u TMPDIR`」和「前缀挂整条
  组合命令开头」当固定动作, 两次都是失败行提示后补的 —— 该动作必须在开工读 AGENTS.md 时就挂上。
- **复发**: 12(2026-11-22)—— 多子代理委派实施轮: 开工后台基线 `commands run test.full` 直跑 rc=4
  (失败行提示后全程改挂 `env -u TMPDIR`, 与复发 11 同款「读档后仍以失败行为触发器」); 复评轮
  `commands run ship.gate` 又一次裸跑 rc=4(与复发 11-② 同点: 闸门内部 test.quick 同 env)。
  为什么没命中: AGENTS.md 与坑档的「闸门/提交同 env」教训已在档, 但开工第一跑仍默认直跑 task id ——
  动作化程度不够, 应把「本 shell 每条含 pytest 的命令(含 ship.gate/ship.commit/test.*)一律带
  `env -u TMPDIR` 前缀」当作开工同步后立即落进会话工作约定的第一步。
