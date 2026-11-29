# 7082 passed + 23 skipped —— kb.nav wip 行标识改文字色通道

> 摘要: kb.nav wip 行标识改文字色通道(Linux, test.full 全绿背书)
> 基线时间: 2026-11-30 00:03
**Refs:** memory-bank/active-context/26-11-30-0003-kb-nav-wip-text-color.md

## 验收数字

- `TOTAL                                                31666  31666     0%` —— src 覆盖率总量行(本切片实测;
  与上片 26-11-29-2255 同签名, 缺口净额 = 31666 − 31666 = **0**)
- 汇总行: `7082 passed, 23 skipped in 92.60s (0:01:32)`
- 环境: Linux 本机；`test.full` 经项目 task id 运行，未手工设置 `TMPDIR`
- 范围: kb.nav 壳 wip 行标识改版与守阵

## 本改动面

- `.agents/skills/memory-bank/scripts/nav_page.html`: `tr.wip` 左侧 amber 色条规则与「源序让位」口径删除, 改六选择器整行文字染 `--amber`(序号 / 时间戳 / 标题 / 摘要 / 专题 / 链), 形态 / 状态 / 类型 chip 与图钉按钮保留原色, 不加背景 tint
- `tests/unit/test_kb_nav_shell.py`: `test_working_bar_specificity_below_selection` 改写为 `test_working_text_color_whole_row`(六选择器在位 / chip·图钉不染 / sel·msel 左条保留 / 左色条禁写回), 文件头「测试计划」清单同步
