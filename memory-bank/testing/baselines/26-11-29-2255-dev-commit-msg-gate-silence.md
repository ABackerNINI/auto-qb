# 7082 passed + 23 skipped —— commit-msg-gate-silence 收尾: c2 警告移除+闸门跳过静默

> 摘要: commit-msg-gate-silence 收尾: c2 警告移除+闸门跳过静默(Linux, test.full 全绿背书)
> 基线时间: 2026-11-29 22:55

**Refs:** memory-bank/tasks/26-11-29-2258-dev-commit-msg-gate-silence.md

## 验收数字

- `TOTAL                                                31666  31666     0%` —— src 覆盖率总量行(本切片实测;
  与上片 26-11-29-2043 同签名, 缺口净额 = 31666 − 31666 = **0**)
- 汇总行: `7082 passed, 23 skipped in 89.87s (0:01:29)`
- 环境: test.full 经项目 task id 运行(引擎行 90.5s)
- 相对上片 26-11-29-2043: passed +2 / skipped 持平 —— 其间远端快进 11 笔合入含新增守卫用例;
  本批改动面在 .commands 包内测试, 不进 test.full 收集面

## 本改动面

- `msg_check.py`: 裸段落 c2 催促警告移除(词表只剩 a5 全角冒号/c5 数字检查两用途; `_LABEL_HEAD_RE` 退役,
  `_LABEL_FULLWIDTH_RE` 是其子集行为等价)
- `_pipeline.py`: run_gates 展开期 skip 全静默(反转 26-11-17-2339 批次的可见提示; skip 返回值保留)
- `test_commit.py` / `test_pipeline.py`: 契约改写 —— 裸段落零警告 / 跳过零输出; 模块头测试计划同步
- 包内测试: `test.pkg` 708 passed + 78 subtests(修后两跑; .commands 收集面, 不计入本切片 TOTAL)
- 旧 issue 26-11-17-2339 §07 反转注记 + doc-refs 双向补链; pkg_scoped 零包兜底提示保留(D3)
