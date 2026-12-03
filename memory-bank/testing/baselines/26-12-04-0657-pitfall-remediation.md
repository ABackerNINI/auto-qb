# 7246 passed + 7 skipped —— P2 坑档根治 S1-S4 实施后基线

> 摘要: P2 坑档根治 S1-S4 实施后基线
> 基线时间: 2026-12-04 06:57

## 验收数字

```
TOTAL                                                31973  31973     0%
7246 passed, 7 skipped in 233.44s (0:03:53)
```
`npm run test:e2e:fast`（合流前跑，本批只增静态守阵与测试接线）: 560 passed, 5 skipped (27.5m)。

**Refs:** memory-bank/tasks/26-12-03-0118-pitfall-remediation.yaml

## 本改动面

- S1 basetemp: `tests/unit/conftest.py`（`pytest_configure` 登记生效 basetemp + 越界一行 `[WARN]`）、`tests/unit/sidefx.py`（登记面，签名同源）、`tests/unit/test_sidefx.py`（原语/接线/边界守阵）。
- S2/S3 combobox: `add_torrent.js`（家族 DOM 派生 + `COMBO_LABEL_HOLD_MS`）、`dialogs_meta.js`、`drawer.js`（调用点去 id 名单）、`tests/e2e/lib/gestures.mjs`（`gestureHold` 上移）、`move-dialog-fit.spec.mjs`（改引用）、新增 `combo-label-press-hold.spec.mjs`、`tests/unit/test_webui_static_dom_panel_dialogs.py`（静态守阵）。
- S4 坑档: `pitfalls/web-ui/combobox-focusout-close.md`、`pitfalls/testing/tmpdir.md`，历史外迁两份 `attachments/`，主档各留一行指针；计划件 26-12-04-0448 与 task 0118 记账。
- 评审: 分面两轮起、共 5 轮收敛至零 actionable（检 7/7，修 7，入池 0）。
