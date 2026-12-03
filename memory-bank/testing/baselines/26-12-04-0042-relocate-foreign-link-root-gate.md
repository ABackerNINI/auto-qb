# 7240 passed + 7 skipped(根) —— 旧路径闸门建链锚实施全量基线

> 摘要: 旧路径闸门建链锚实施全量基线(含五轮评审修复补的测试缺口、继承面、建链形态与全量扫成员并集用例)
> 基线时间: 2026-12-04 02:03

## 验收数字

```
[ok] test.full (276.7s)
  TOTAL                                                31973  31973     0%
  7240 passed, 7 skipped in 275.43s (0:04:35)
```

## 本改动面

- `src/auto_qb/core/modules/relocate_units.py`: 新增建链锚/全 job 成员/建链位置三个纯函数；precheck 回执增 `link_path`/`link_target`。
- `src/auto_qb/core/modules/relocate_foreign.py`: 场景 A、done 边、继承条目边接建链锚；全量扫与 drain 豁免已知成员和 probe；mismatch WARNING 中性化。
- `src/auto_qb/webui/static/shared/decorate.js` / `drawer.js`: 文案同步；确认框新增实际建链位置行。
- `tests/unit/test_relocate_foreign.py` / `test_relocate_units.py` / `test_webui_static_r4_drawer.py` / `test_webui_relocate_pop.py`: 回归、纯函数全形态与 UI 行断言。
