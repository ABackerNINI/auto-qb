# 7453 passed, 8 skipped, 14 warnings in 329.45s (0:05:29) —— 接手批：rebase 新基线 + P3 nit + 两轮评审 + 五项入池后基线

> 摘要: 接手批：rebase 新基线 + P3 nit + 两轮评审 + 五项入池后基线
> 基线时间: 2026-12-06 06:33
**Refs:** memory-bank/issues/26-12-05-0530-bug-relocate-shared-folder-anchor-collision.html

## 验收数字

```
TOTAL                                                32168  32168     0%
7453 passed, 8 skipped, 14 warnings in 329.45s (0:05:29)
```
Linux 侧未重测: 改动无平台分叉(坏形大小归一与大小写折叠分支在单测内按 os.name 断言), Linux 由 CI 兜底。

## 本改动面

- 代码: `relocate_units.py` P3 nit 修复 —— `_file_set_of` 的 except 补 `OverflowError`, 污染 state.json 的 Infinity/NaN 坏形大小一律 None 不抛; 交接档案 §2 的 5 个源文件设计裁决(成员判据/两层兜底/缓存键)全部保持原样。
- 测试: `test_relocate_scope_membership.py` 新增坏形大小守阵 + 大小写变体假绿修正; `test_grouping_misc.py` 新增跨组 realpath 缓存键白盒守阵(变异红验通过)。
- 文档: 交接 §7 五项已知未修问题入池(5 份 issue 同 topic 串联 + 共享 task YAML); 基线切片认领链指向原 issue `26-12-05-0530`。
- 评审: 两批评审各自闭合 —— 接手批分面两轮(r1 交 2 修 2, r2 双零发现), 入池批分面一轮(1 minor 修, 自查闭合); 各批评审数字见对应提交信息 `Review:` trailer。
