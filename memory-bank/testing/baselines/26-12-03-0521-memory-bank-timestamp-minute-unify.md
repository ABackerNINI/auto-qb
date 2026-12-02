# 7196 passed + 7 skipped(根) —— 时间戳统一到分全量复核

> 摘要: Memory Bank 制品时间戳统一到 4 位到分 —— 存量 490 件更名(含计划外 2 件外迁附件) + 793 处元数据补分 + 全库旧路径引用链清零；口径改造覆盖守卫、生成器、查重、cap 边界与文档规程。
> 基线时间: 2026-12-03 05:21
**Refs:** memory-bank/tasks/26-12-03-0451-memory-bank-timestamp-minute-unify.yaml

## 验收数字

- `TOTAL                                                31919  31919     0%` —— src 覆盖率总量行(本切片实测)
- 汇总行: `7196 passed, 7 skipped in 189.03s (0:03:09)`
- 包内脚本测试: `commands run test.pkg` 764 passed + 78 subtests passed(改了 `.commands/` 包脚本必跑)
- 环境: Windows 本机；`test.full` 经项目 task id 运行，reason 为 "时间戳统一到分全量复核"；默认并行 `-n 8`
- 机检电池: `kb.check` / `kb.docmap` / `doc.links` / `doc.drift` / `kb.anchor` / `kb.active` / `kb.index` 全绿；债务如实保留(切片数 126≥120 告警、cap 债务 1 项)，本会话不清理

## 本改动面

- `.agents/skills/memory-bank/scripts/timekit.py`: `TASK_PREFIX_RE` 切 HHMM；新增 `DATE_ONLY_PREFIX_RE` 显式拒绝 date-only 旧名(堵住「不匹配就放行」)；扫描面 `rglob` 递归覆盖 `pitfalls/<类>/attachments/` 与各目录 `attachments/`；增量路径共用 `_rx_for_dir`
- `.agents/skills/memory-bank/scripts/_common.py`: `TASK_FILE_RE` / `TASK_YAML_FILE_RE` 收紧到 HHMM；`CAP_TASK_FREEZE` 改 `26-11-05-0000` 按完整戳比较
- `.agents/skills/memory-bank/scripts/check_kb_structure.py`: `_TASK_STAMP_RE` 截全戳，与 cap 常量同改(11-05 当天件参与 cap)
- `.agents/skills/memory-bank/scripts/check_doc_templates.py`: 冻结线档案圈面注释同步到分口径
- `.agents/skills/memory-bank/scripts/new_doc.py`: 派生档案名改 `kb.time stamp` 形态；查重前缀兼容 HHMM 与 date-only 两种精度(忽略日期时间按 slug 比对)；`Added:` / `Updated:` 占位到分
- `.agents/skills/memory-bank/scripts/gen_active_recent.py` / `gen_doc_map.py`: task 排序键与 `Updated` 认领链 stamp 保留到分
- `.agents/skills/memory-bank/SKILL.md` / `memory-bank/conventions/doc-forms.md`: 档案命名、元数据精度与按 slug 查重口径同步
- `tests/unit/test_memory_bank_docs.py`: 日期守卫三层的夹具改为 HHMM 名并同步断言文案
- 存量迁移: 490 件 `git mv` 到 HHMM 名(含 `testing/attachments/` 2 件计划盘面遗漏项)；793 处 `Added/Updated` 补分(4 处带附注原样保留，另有 4 处源码/配置元数据示例同口径)；按内存映射全库精确替换旧路径(含库外 `.commands/` / `docs/` / `tests/`)，本任务 task YAML checksum 同步重算；12 个 CRLF 混排文件字节级归一
