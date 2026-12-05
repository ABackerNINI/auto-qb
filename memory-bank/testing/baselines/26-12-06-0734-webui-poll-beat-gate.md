# 7435P/8S 覆盖率0% —— test.full 全绿基线

> 摘要: test.full 全绿基线
> 基线时间: 2026-12-06 07:34

## 验收数字

```text
TOTAL                                                32117  32117     0%
7435 passed, 8 skipped, 14 warnings in 324.65s (0:05:24)
```

## 本改动面

- `memory-bank/plans/26-12-06-0531-plan-webui-poll-beat-gate.html`: beat 活信号 + 轮询看门狗门控计划(R1–R3 修订)
- `memory-bank/tasks/26-12-06-0531-webui-poll-beat-gate.yaml`: 六步任务档案(批次1 S1–S4 落地)
- `src/auto_qb/webui/runtime_views.py`: flush_views() 入口每拍 notify("beat", {"ver": group_view_ver})
- `src/auto_qb/webui/static/shared/polling.js`: beat/ver 共用版本去重; guard 加 _pushFresh 四项门控; 失败/断线/altOverride 在途开闸
- `tests/unit/test_webui_beat_signal.py`: 后端每拍 beat 单测
- `tests/unit/test_webui_static_r4_poll_auth_lifecycle.py`: 门控真值表 + 事件面六项守阵
- `tests/unit/test_transfer_flow_confirm.py`: 受 beat 影响的用例同步
- `tests/unit/test_webui_delta_delta.py`: 受 beat 影响的用例同步
- `tests/unit/test_webui_static_dom_panel_misc.py`: 事件面清单同步
- `tests/e2e/delta-sync.spec.mjs`: S5 注入持续 beat 流, 旁听 6s 内 /api/state 请求数 = 0
- `memory-bank/pitfalls/_data/web-ui/inflight-flag-no-timeout.yaml`: 在途合流壳复发 +1(2026-12-06, 串行同 rid 未命中)
- `memory-bank/testing/baselines/26-12-06-0734-webui-poll-beat-gate.md`: 本切片
