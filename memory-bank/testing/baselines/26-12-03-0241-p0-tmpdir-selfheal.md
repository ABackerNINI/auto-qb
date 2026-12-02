# 7196 passed + 7 skipped —— P0 TMPDIR 自愈收尾

> 摘要: P0 TMPDIR 自愈与坑档根治收尾全量复核 —— 外部 TMPDIR 改为 `[WARN]` 警告后吞值、由自举接管(不再 rc=4)、守阵与三处现行口径回写、坑档 12 条复发流水逐字外迁留指针；两批评审零 blocker。
> 基线时间: 2026-12-03 02:41
**Refs:** memory-bank/tasks/26-12-03-0118-pitfall-remediation.yaml

## 验收数字

- `TOTAL                                                31919  31919     0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7196 passed, 7 skipped in 242.21s (0:04:02)`
- 环境: Windows 本机；`test.full` 经项目 task id 运行，reason 为 "P0 收尾全量复核(代码+口径+坑档外迁后)"；未手工设置 `TMPDIR`，外部 TMPDIR 注入被 `[WARN]` 警告后吞掉原值、由 `tests/unit/_tmp_bootstrap.py` 自举接管(不再 rc=4)；换根只改单一配置点 `TMP_ROOT_CANDIDATES`
- 定向: `test_tmp_bootstrap` 10 passed(阶段1 守阵)
- 评审: 两批各一轮，阶段1 `检 2/2`、阶段2 `检 0/0`，blocker 0 / 修 0 / 入池 0，终轮正确/安全/测试缺口三面零发现

## 本改动面

- `tests/unit/_tmp_bootstrap.py`: 外部 TMPDIR 从 rc=4 拒收改为 `[WARN]` 警告 + 清外部值 + 自举接管；删 `RC_EXTERNAL_TMPDIR`，清 `tempfile.tempdir` 缓存防残留影响探测
- `tests/unit/test_tmp_bootstrap.py`: `test_external_tmpdir_rejected_rc4` 改为 `test_external_tmpdir_swallowed_with_warning` 守阵(外部值被吞且自举成功)，同步文件头测试计划清单
- `memory-bank/tasks/26-12-03-0118-pitfall-remediation.yaml`: 两批事件记账与 P0 步骤 evidence(阶段1/阶段2)
- `AGENTS.md`: 测试 TMPDIR 口径改为外部值 `[WARN]` 忽略并接管、不再 rc=4，补 `TMP_ROOT_CANDIDATES` 单一配置点
- `.commands/test/config.toml`: `test.full` 注释同步外部 TMPDIR 警告吞值口径
- `tests/unit/conftest.py`: 模块级自举注释同步警告吞值口径
- `memory-bank/pitfalls/testing/tmpdir.md`: 现行口径改写 + 12 条复发流水外迁留指针 + 根治说明
- `memory-bank/pitfalls/testing/_index-10.md`: tmpdir 条一句话与触发词同步警告吞值自举口径
- `memory-bank/pitfalls/testing/attachments/tmpdir-external-reject-recurrences.md`: 新建附件，12 条 rc=4 复发流水(含各自「为什么没命中」)逐字外迁留指针，未物理删除
