# 7093 passed + 7 skipped(根) —— _clean_stale 竞态入池验证

> 摘要: _clean_stale 竞态入池验证
> 基线时间: 2026-11-29 17:22
**Refs:** memory-bank/issues/26-11-29-1707-test-tmp-bootstrap-clean-stale-race.html

## 验收数字

- `TOTAL: 31666 statements, 31666 missed, 0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7093 passed, 7 skipped, 1 warning in 292.92s (0:04:52)`
- 环境: Windows 本机；`test.full` 经项目 task id 运行，未手工设置 `TMPDIR`
- 范围: 零 `src/`、零测试代码改动；本切片只记录 issue 入池与收尾记账的验证基线

## 本改动面

- 新增 issue: `memory-bank/issues/26-11-29-1707-test-tmp-bootstrap-clean-stale-race.html`，记录 `_clean_stale` 的 TOCTOU 竞态、确定性复现证据、归因边界与建议修法
- 新增收尾切片: `memory-bank/active-context/26-11-29-1722-test-tmp-bootstrap-clean-stale-race.md`
- 认领链: 基线通过 `kb.new --refs` 与 issue 双向关联；issue 状态保持 `Open`
- 代码面: 未修改 `tests/unit/_tmp_bootstrap.py` 或任何其他源码、测试代码
