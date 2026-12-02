# 7092 passed + 6 skipped —— 评审交接机械化: findings 台账与派遣单落地收尾

> 摘要: 评审交接机械化: findings 台账与派遣单落地收尾
> 基线时间: 2026-11-29 16:38
**Refs:** memory-bank/tasks/26-11-29-0721-dev-review-handoff-mech.md

## 验收数字

`summary` 行: `7092 passed, 6 skipped, 1 warning in 452.85s (0:07:32)`; 覆盖率表末行原样: `TOTAL 31666 31666 0%`。

- 首跑曾红在非 ASCII 图形符号守卫: 新写的 brief 文案里引用 skill 圈号 ⑤, `test_repo_matches_frozen` 报 `[circled]: 实测 1 > 冻结 0`; 改 ASCII 写法后本轮全绿 —— 同一坑档 `pitfalls/ops/comments-circled-number-guard.md` 再次命中, 提交闸门不覆盖 `tests/unit`。
- 包内守阵单跑: `273 passed, 48 subtests passed`; 符号守卫单跑: `1 passed`。数字口径与逐位对比见 `memory-bank/testing/baseline.md`。

## 本改动面

- `.commands/review/scripts/review_handoff.py` / `review_dispatch.py`: 新建台账内核(ingest/disp/brief/counts)与派遣单/verify(pre-post), 含外部锚、四条判红条件、三态证据闸与 void 落点; 接缝修复补 brief 对派遣单的互认与下游纪律。
- `.commands/review/scripts/test_review_pkg.py` / `.commands/review/config.toml`: 新增 `HandoffFindingsTest` / `ReviewDispatch*` / `CrossBatchIntegrationTest` 三类守阵与六个 task id; 端到端用例串起 dispatch -> pre -> post -> ingest -> counts。
- `.agents/skills/code-review/SKILL.md` 与 `memory-bank/pitfalls/kb/` 三条坑档: 规程改走派遣单与文件路径收包, 只读契约收窄到 inbox, 补「先修后验」坑与仓库内落点口径。
- 计划件与任务档案: `memory-bank/plans/26-11-29-0639-plan-dev-review-handoff-mech.html`、`memory-bank/tasks/26-11-29-0721-dev-review-handoff-mech.md` 记录拍板与 B1-B5 施工轮次。
