# 7427 passed + 9 skipped + 1 xfailed —— S6 分视图游标落地后基线

> 摘要: S6 分视图游标落地后基线（含评审两轮修复：抓包守阵缺失、重置自证、未知 viewMode、连续切换同 rid）
> 基线时间: 2026-12-05 15:01

## 验收数字

```
TOTAL                                                32116  32116     0%
7427 passed, 9 skipped, 1 xfailed, 14 warnings in 302.71s (0:05:02)
```

相对上一条切片（7423 passed / 9 skipped / 1 xfailed）：passed +4（S6 分视图游标 node 电池与窗口守阵新增用例；窗口 40→300 使部分截断用例代际随之调整）。测在评审两轮收敛、修复全部落地的树上。Linux 侧未重测。

**Refs:** memory-bank/tasks/26-12-05-0050-webui-state-delivery-overhaul.yaml

## 本改动面

- `src/auto_qb/webui/runtime_common.py`：时间线窗口 `_DELTA_TIMELINE_MAX` 40→300（D21，`deque(maxlen=...)` 自动跟随）；守阵硬编码 40 改为读常量防再漂移。
- 前端分视图游标（D11）：`state.js` 新增 `lastRids`（torrents/groups/shows 三格）+ computed `lastRid` 代理读写当前 viewMode 那格（保留对外接口）；`view.js` setViewMode 切视图不再置空、带目标视图自己的游标（滑出 300 代由服务端 `_reduce_delta` 判据回全量）；`polling.js` reqView/reqRid 成对并保留在途旧视图轮采纳守卫；`auth.js`/`lifecycle.js` 重置清全部格；`views_common.py` 注释同步。
- 守阵：`test_webui_s6_view_cursor.py`（新增，node 电池真跑 computed 代理、eval 真实 auth/lifecycle 重置、未知 viewMode 回 null 不造键、同 rid 连续切换守非当前格）、`test_webui_delta_mirror.py`/`test_webui_delta_delta.py`（窗口常量同步 + 切回增量/窗外全量）、e2e `delta-sync.spec.mjs`（真实旁听切页后 `/api/state` 请求串 rid/view + 响应 full=false + 无顶层四数组）。
- 评审：分面（正确性 + 安全 + 测试缺口）两轮收敛至零 actionable，计数取 `review.findings.counts`（全轮累计口径见本批提交信息的 `Review:` trailer）。变异验证切视图仍置空、重置只清当前格、getter 不判 undefined、守卫弱化（F1 两皮肤）均转红后还原，src/ 原样。r2 正确性面正文曾误报 2 条未闭合，追问后澄清为误判、findings 空数组。
