# 7196 passed + 7 skipped —— occ_key 短指纹止血验收基线

> 摘要: occ_key 短指纹止血验收基线
> 基线时间: 2026-12-02 13:41

## 验收数字

```
TOTAL                                                31919  31919     0%
7196 passed, 7 skipped in 293.90s (0:04:53)
```

## 本改动面

- `src/auto_qb/infra/utils_paths.py`: 新增 `group_key_fingerprint`(blake2b-128, lru_cache)
- `src/auto_qb/infra/utils.py`: 转出 `group_key_fingerprint`
- `src/auto_qb/webui/views_row.py`: `occ_key` 改短指纹, 组行 key 与路由不动
- `tests/unit/test_web_backend_misc_views.py`: `test_member_view_occ_key` 覆盖同组/跨组/同路径不同文件列表/黄金 digest/未归组/稳定性/种子页继承
- `memory-bank/conventions/attachments/webui-interaction.md` 与 `static/shared/selection.js`: 契约与注释同步
- 两份真实 delta 抓包同法重写后: 14,659 B / 16,798 B(改前 107,663 B / 121,498 B), 均 ≤ 20 KB 验收线
