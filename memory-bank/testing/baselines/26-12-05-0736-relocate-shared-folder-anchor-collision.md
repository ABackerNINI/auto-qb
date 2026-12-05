# 7379 —— 整组迁移作用域成员判据修复后基线

> 摘要: 整组迁移作用域成员判据修复后基线
> 基线时间: 2026-12-05 07:36

## 验收数字

```
TOTAL                                                32025  32025     0%
7379 passed, 7 skipped, 14 warnings in 146.97s (0:02:26)
```
Linux 侧未重测: 改动无平台分叉(平台大小写折叠分支在单测内按 os.name 断言), Linux 由 CI 兜底。

## 本改动面

- 代码: `relocate_units.py`(成员判据单点 covers / scope_hit / resolve_physical / 兜底 gate / 文案纯函数), `relocate_exec.py`(_physical_anchor 成员判据 / _start_job 锚点闸 / _guard_self_link), `relocate_plan.py`(_buckets 与 precheck_add 传参), `relocate_lifecycle.py`(透传), `grouping_mod.py`(物理解析与跨组检测缓存键)。
- 测试: 新增 `tests/unit/test_relocate_scope_membership.py`(17 条, 含执行入口复现); 新增真机 `tests/real/rm04_relocate/test_rm04_e10_shared_folder_groups.py`([RM04-40], 子智能体两遍 + 主会话复跑 PASS); 既有 relocate / grouping 用例补传参与语义恢复。
- 文档: issue `26-12-05-0530` 回填修复后补充; 坑档新增 `kb.pit show relocate-shared-folder-anchor-collision` 并给 `windows-relocate-traps-save-path-direct` 记复发; 坑档计数 846→847(2 测试 + 2 文档); `architecture/hr-groups.md` 增作用域成员判据一条。
- 评审: 见本批提交信息的 `Review:` trailer。
