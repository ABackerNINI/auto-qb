# 7432 passed + 8 skipped —— review.dispatch 开新轮前置校验(issue 26-12-05-0528)修复后基线

> 摘要: review.dispatch 开新轮前置校验(issue 26-12-05-0528)修复后基线
> 基线时间: 2026-12-05 07:05

## 验收数字

```
TOTAL                                                32116  32116     0%
7432 passed, 8 skipped, 14 warnings in 298.95s (0:04:58)
```
Linux 侧未重测（本批只改 .commands/review 包脚本与 tests/ 单个用例文件；包内用例归 test.pkg.scoped 收）。跑时仓库根的本地残留目录 `tmp-analysis/`（gitignored，非本批产物）在场：`test_kb_pit_migrate::test_unresolved_ledger_matches_plan` 已按 .gitignore 裁剪替身，不再被它顶红。相对上一版 +71 passed / +1 skipped 来自同步进来的远端 10 笔提交与本批新增用例。

**Refs:** memory-bank/tasks/26-12-05-0528-review-dispatch-open-round-guard.yaml

## 本改动面

- `review_dispatch.py`: 新增 `_open_round_blocker`，`cmd_dispatch` 在任何写入之前校验台账最新轮 —— 非 void 且 `verify.post` 不在 pass|unverified 时 rc=2 拒开新轮，失败行点名轮次与 post 态并给两条出路（等它交件走完 post 与 ingest / 先 `verify --phase post` 闭合它）；`cmd_verify_post` 的 anomaly 早退分支补落 void（崩溃窗口/旧台账只记 anomaly 时给脚本闭合路，文案「已作废该轮」）。
- `test_review_pkg.py`: 新增 7 条用例（拒开零副作用、post=pass/unverified/void 三种闭合态放行、post=anomaly 拒开、anomaly 且 void 未落时 verify post 补落 void 后重开、失败行两条出路文案）；4 条既有用例改为先闭合上一轮再开新轮（`close_round` / `void_latest` 两个夹具方法）。
- 文档回写: 坑档 `review-void-before-redispatch` 的 guard/fix 改为「机检已落地」；`review.dispatch` 命令 note 同步前置校验；issue 26-12-05-0528 翻 Done。
- `test_kb_pit_migrate.py`: 真仓替身 `_real_files_without_git` 原来硬编码跳过集合、从不读 `.gitignore`，本地 gitignored 残留目录（如 `tmp-analysis/`）会被当成仓库文件扫进去，把 46 行台账顶成 550 条未解析引用而假红；新增 `_ignored_paths`（解析根 .gitignore，无 glob 规则按路径前缀裁剪）与 `_is_ignored`（自身或祖先命中即跳过），并补回归用例 `test_real_files_stand_in_skips_gitignored_paths`。
- 评审: 全能档两轮（锚点 352a3d79：r1 报 1 minor + 2 nit，分别指向 anomaly 态无脚本闭合路、config note 与坑档仍写「落 void」；全部按 fix 处置后 r2 复评 closed 3 / new 0）。计数 修 3 / 入池 0 / 检 3/3 / 轮 2，见本批提交信息的 `Review:` trailer。

