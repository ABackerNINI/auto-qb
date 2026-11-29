# 盘符路径字面量断言是 Windows 前提, POSIX 侧测试面必然失配

> 摘要: Windows 盘符路径字面量(Z:/R、R:\qbt-fake 等)的放行断言在 Linux 侧测试面必然失配 —— 修测试的平台前提, 不修守卫
> 触发: 跨 clone: Windows 侧提交的守卫用例在 Linux clone/testbed 跑同一套 tests/unit 翻红, 红在「不该越界却判越界」的放行断言上

### 盘符字面量在 POSIX 上是相对路径, 归一后与白名单根必然失配 —— 错的是断言前提不是守卫策略

- **触发**: 跨 clone 场景。Windows 侧(环境2)提交的用例断言盘符路径字面量被 sidefx 守卫放行(2026-11-29 实证:
  `test_sidefx_ram_scratch_allowed_and_outside`, 随 4ae7f554 Z:\R 内存盘接入而来), Linux clone/testbed 跑同一套
  tests/unit 时该断言翻红, 守卫代码零改动、Windows 侧照旧全绿。
- **判别**: POSIX 上 `Z:/R/...` 这类字面量是**相对路径** —— `_norm_path`(realpath)按 CWD 拼接成不存在的落点;
  且根字面量(`Z:\R\qbt-fake`)里的 `\` 不构成路径分隔, 整段成一个目录名, 与事件路径的 `/` 分隔形态必然失配
  ⇒ 守卫判越界。守卫判越界正是「宁可误报」的设计行为, 失配的是**断言前提**(Windows 盘符路径语义), 不是策略。
  指纹: 同一用例 Windows 绿 / Linux 红, 红在放行断言而面外(判越界)断言两侧都绿。
- **处置**: 修测试不修守卫 —— 放行断言收进 `if os.name == "nt":` 前提块, docstring 与测试计划行记明前提。
  两个反模式: ①**不要**用「挂载存在性探测」当跳过条件(Windows 侧就算落点被 `real.seed.clean` 清掉,
  字面量归一仍一致, 断言照常生效 —— 真前提是平台语义不是盘在不在); ②**不要**往守卫加字面量兜底比对
  (会放松 Windows 侧 UNC 归一防线, 守卫保守面是设计)。面外(判越界)断言平台无关, 保留常跑,
  白名单「不过宽」的验证不丢。
- **守阵**: `tests/unit/test_sidefx.py::test_sidefx_ram_scratch_allowed_and_outside`(修后形态: 放行半边
  nt 限定, 面外半边平台无关)。
- **复发**: 0
