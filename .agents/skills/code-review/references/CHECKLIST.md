# 评审 checklist(20 条)— code-review

单点声明: 本件是 code-review skill ⑥ 的 checklist 单点, SKILL.md ⑥ 只留路由桩。

使用现场: (a) 批次评审 —— reviewer 派遣提示附本件路径, 冷启动照路径读, 逐条过; (b) code-review skill ⑧ 降级自查 —— 无子代理环境主 agent 按件逐条自查。

稳定性: 条目编号与三面分组不得重排 —— `memory-bank/pitfalls/kb/doc-verify-completed-claim.md` 逐字引用「文档面 checklist 第 17/20 条」; 红线条目(12)在本件内, `references/PORTING.md` 的红线依赖声明照旧成立。件内锚点省略 `memory-bank/` 前缀(conventions/… 即 memory-bank/conventions/…)。

## 通用面

1. Goal: 改动对准任务目标, 修根因而非症状。
2. Design: 与周边架构一致, 未引入平行机制。
3. 正确性: 边界条件、错误路径、对用户与调用方都正确。
4. Tests: 新行为有测试、测试有意义且会真失败。
5. 可读性: 有无更简单的等价实现; 命名传达意图; 注释解释 why 而非 what。
6. 安全面: 硬编码凭据、日志泄敏、输入未校验。

## 本仓库面(条条挂锚点, 锚点失效 = 文档修正任务; 法则内容与 AGENTS.md 黄金法则重复是故意的 —— 法则单点在 AGENTS.md, 本面把法则转成逐条检查动作)

7. 幂等性: 重复执行无副作用; 窗口语义走 state_file 去重(`record_execution`), 不靠循环频率 → AGENTS.md 法则 1。
8. 单一写线程: 队列结构与 state_file 只由主循环线程写; 查 TOCTOU → 法则 5。
9. 状态持久化: 跨轮状态进 state_file; 优雅退出立即落盘 + 周期落盘 → 法则 3。
10. fail-fast: 新配置键进了 `validate_config` 且同步 `src/auto_qb/config/schema/` → 法则 4(键面守卫 `test_config_key_surface` 已兜底, 查守卫外侧面)。
11. 保守默认: 高风险动作默认关, 只对显式配置范围生效 → 法则 2。
12. 红线: diff 未触碰 `config.yml` / `auto-qb-data/` → AGENTS.md 红线节 + `pitfalls/ops/prod-files.md`。
13. 范围守恒: diff 无计划外文件与"顺手改" → 法则 6 + scope-guard skill。
14. 非ASCII图形符号: 代码/配置无 emoji 与图形符号 → `conventions/code-style.md`(提交闸门 test.quick 已拦表 A 新增 —— 冻结表纯只拦新增, `tests/test_ascii_symbol_guard.py`; 评审查语义面: 豁免理由/冻结递减/表 B 边界)。
15. 测试基建: 新增测试同步 docstring"测试计划"清单; TMPDIR 约束未破坏 → AGENTS.md 测试节 + `pitfalls/testing/tmpdir.md`。
16. 真机准入: 完工功能落入真机轨两类准入 → 真机验收已做或理由已明示 → `testing/real-machine.md` §00/§06。

## 文档面(文档也要评, 这几条机器判不了)

17. 事实: 文档里的命令、路径、行号、计数在快照里真实存在且对得上(实测: 计划引用 `commit.py:279` 已失效、基线写 "+16 例" 实为 17)。
18. 口径: 与单点定义一致, 没有造出第二份口径; 指针指向的文件真实存在。
19. 可执行: 照文档步骤能走通 —— 参数必填、前置条件、停手点是否写清。
20. 反面证据: 结论是否只挑了支持自己的证据; 有没有该写而未写的反例。
