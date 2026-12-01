# 7098 passed + 8 skipped —— ship.commit 成功结果行语义修正全量复核

> 摘要: 7098 passed + 8 skipped —— ship.commit 成功结果行语义修正全量复核
> 基线时间: 2026-12-01 08:06

## 验收数字

- `TOTAL                                                31666  31666     0%` —— src 覆盖率总量行(Windows 本机实测,
  coverage-xdist-zero 形态同前; 缺口净额 = 31666 − 31666 = **0**)
- 汇总行: `7098 passed, 8 skipped in 130.68s (0:02:10)` —— `test.full` 实测誊写, 退出码 0 全绿
- 环境: Windows 本机(环境2 C盘机); `[ok] test.full (131.7s)`, 经项目 task id 运行; 上片 26-12-01-0739
  亦为 Windows 本机, Linux 侧本轮未重测, 不混采
- 包内脚本: `commands run test.pkg` 实测 `764 passed, 78 subtests passed in 135.00s` —— 守阵文件
  `.commands/my-commit-flow/scripts/test_commit.py` 在收集面内; 红验 `test.one` 11 failed / 65 passed,
  绿验 `test.fix` 11 passed / 65 deselected

## 本改动面

- `.commands/my-commit-flow/scripts/commit.py`: 内联推送核验通过的全成功结果行由「提交成功 <hash>」改为
  「提交推送成功 <hash>」; 未推送各出口(`--no-push` / 同步失败 / 复跑闸门红 / push 失败)保持
  「提交成功 <hash>(未推送)」, 不冒充已推
- `.commands/my-commit-flow/scripts/test_commit.py`: 全成功路径断言与测试计划清单改新文案; `--no-push`
  出口的断言仍钉未推送口径(红验抓出过这处误改并当场纠正)
- 契约文档: 根 `AGENTS.md`、包 `README.md` / `ship/config.toml` / `references/pipeline.md`、
  `memory-bank/pitfalls/git/{push,message}.md` 同步两档口径; `kb.index` 重建
- 闸门: `kb.check` / `doc.caps` 无硬违规(存量 cap 债务另转告); 评审结论随本专题入库
