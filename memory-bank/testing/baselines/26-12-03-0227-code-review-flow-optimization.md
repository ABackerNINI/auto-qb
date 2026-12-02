# 7196 passed + 7 skipped —— code-review SKILL 瘦身 14992->8058 + 复用条款 + cap 锁值验收基线

> 摘要: code-review SKILL 瘦身 14992->8058 + 复用条款 + cap 锁值验收基线
> 基线时间: 2026-12-03 02:27

## 验收数字

```
TOTAL                                                31919  31919     0%
7196 passed, 7 skipped in 310.30s (0:05:10)
```

## 本改动面

- `.agents/skills/code-review/SKILL.md`: 14992 -> 8058 字符; ④⑤ 加「复评轮复用首轮 reviewer」条款(能力分支措辞, 不钉死 API); ③④⑤⑥⑦ 机械细节外置 + 反模式补回两处失效机理
- `.agents/skills/code-review/references/checklist.md`: 新建, ⑥ checklist 20 条外置
- `.agents/skills/code-review/references/mechanics.md`: 新建, 残余窗口/③④⑤⑦ 机械细节外置
- `scripts/check_context_caps.py`: SKILL_CAPS code-review cap 15100 -> 9200
- `tests/unit/test_memory_bank_docs.py`: `test_skill_caps_values_are_locked` 期望 15100 -> 9200
