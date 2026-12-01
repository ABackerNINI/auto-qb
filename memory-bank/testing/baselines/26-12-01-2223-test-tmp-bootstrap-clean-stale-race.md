# 7125 passed + 8 skipped —— _clean_stale 竞态修复与守阵验证

> 摘要: _clean_stale 竞态修复与守阵验证
> 基线时间: 2026-12-01 22:23
**Refs:** memory-bank/issues/26-11-29-1707-test-tmp-bootstrap-clean-stale-race.html

## 验收数字

- `TOTAL                                                31874  31874     0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7125 passed, 8 skipped in 252.78s (0:04:12)`
- 环境: Windows 本机；`test.full` 经项目 task id 运行，未手工设置 `TMPDIR`
- 守阵先行红验: 修复前两条新用例复现 `FileNotFoundError`（`test.one` 输出 2 failed / 8 passed）；修复后单文件 10 passed
- 评审: 只读评审零发现（检 0/0，轮 1），评审前置闸门绿

## 本改动面

- `tests/unit/_tmp_bootstrap.py`::_clean_stale: 逐目录元数据读取收口 `FileNotFoundError`，只跳过竞态条目；权限等其它 `OSError` 仍上抛
- `tests/unit/test_tmp_bootstrap.py`: 新增三条确定性守阵（窗口内删除 / 两清理者重叠 / 非竞态 `OSError` 上抛），同步头部「测试计划」清单
- 认领链: 基线通过 `kb.new --refs` 与 issue 双向关联；切片只记本轮实测，不手抄差值
