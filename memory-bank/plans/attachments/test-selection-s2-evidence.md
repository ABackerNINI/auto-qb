# S2 收益预演证据 — 测试选择与增量覆盖率闸改造 P1

> 计划: `memory-bank/plans/26-12-17-0154-plan-test-selection-coverage.html`(§04 S2 / §06 D8 / §3.2-3.3)
> 任务: `memory-bank/tasks/26-12-17-0154-test-selection-coverage.yaml`
> 分支: `work/test-selection-coverage-p1` · HEAD: `d663a42552ddf584503aac7c6dbff47a9821d0c9`(无 remote, 未提交)
> 时间: 2026-12-17 (UTC+8) · 平台: Windows 11 · Python 3.13

## 结论(先看这里)

**MEDIAN=0.0**

**中位数 0.00% ≤ 60% → go(过闸, 继续 S3–S6)**; 若 > 60% 则停、方案重评(D8)。本轮远低于 60%, 且对分母口径敏感分析(见下)仍为 go, 结论稳健。

## 回放口径与简化(严格按 S2 brief)

- **变更集**: 每笔提交取其相对第一父提交的 diff 文件集(`git diff --name-only <commit>^ <commit>`); 窗口取 `--first-parent` 最近 40 笔 = 线性历史(50 笔内全为单父, 无 merge), 非「自 base_commit 起的累积窗口」—— 这是 brief 指定的 per-commit 回放模型, 与 D9 消费端累积窗口不同, 不建模 7 天时钟。
- **选择规则**: `selected(T) = footprint(T) ∩ changed_files ≠ ∅ OR T ∈ changed_files`。footprint = S1 聚合 JSON 里该测试文件触达的 src 文件「键集合」(行集不参与文件级选择; 不重新实现 arc 解析, 直接消费 `aggregate_test_context_lines.py` 的聚合产物)。
- **路径归一化**: footprint 的 src 键是绝对 Windows 路径, 统一剥到 repo 相对 POSIX(`src/...`)再与 git 输出求交 。
- **全集(total_test_files)= 265** = footprint 中的 unit 测试文件(D4 一期只覆盖 unit 面)。未纳入: 106 个零足迹 unit 测试文件 + 40 个 real 测试文件 —— 生产环境它们会 fail-closed 全跑(兜底②), 本回放按 brief 不建模兜底。
- **误差方向**: 文件级触发 = 改文件任意行触发其全部命中测试, 误差向「多跑」; 本回放对未映射零足迹文件记为「不跑」, 属乐观侧简化, 已用敏感性分析兜住(见下)。

## 精确提交范围

- 窗口: `e6545d69c0b8500b9230a6b89f995143b301d711..d663a42552ddf584503aac7c6dbff47a9821d0c9`(oldest..newest, 第一父; newest=`d663a42552`, oldest=`e6545d69`)
- 笔数: **40**(`git rev-list --first-parent -40 HEAD`, HEAD = `d663a42552`)
- 数据输入: S1 聚合产物 `s1_footprint.json`(tempdir, 1,634,192 B / 265 测试文件 / 182 src 路径, 见 S1 证据), 由 `scripts/aggregate_test_context_lines.py --out` 产出

## 复现命令

```bash
# 定位 S1 footprint(若 temp 已清, 按 S1 证据 §「聚合+体积」步 3 重产)
FP="$(.venv/Scripts/python.exe -c "import tempfile,os;print(os.path.join(tempfile.gettempdir(),'s1_footprint.json'))")"

# 正式回放(40 笔第一父提交)
.venv/Scripts/python.exe scripts/replay_test_selection.py --footprint "$FP" --repo . --commits 40 \
  --out "$(.venv/Scripts/python.exe -c "import tempfile,os;print(os.path.join(tempfile.gettempdir(),'s2_replay_report.json'))")"

# 纯函数自检(fixture, 不碰真 git / footprint)
.venv/Scripts/python.exe scripts/replay_test_selection.py --self-test

# ASCII 门禁
commands run test.ascii -- scripts/replay_test_selection.py
```

脚本: `scripts/replay_test_selection.py`(纯函数 `load_footprint` / `normalize_repo_path` / `select_test_files` / `selection_rate` / `distribution` / `verdict` + `--self-test` fixture 自检)。自检结果 `[ok] self-test passed`; ascii 0 命中 0 新增。

## 每笔提交选跑率(40 笔, newest 先)

| # | commit | changed | selected | rate |
|---|--------|---------|----------|------|
| 1 | d663a42552 | 8 | 0 | 0.00% |
| 2 | a1baff7194 | 11 | 0 | 0.00% |
| 3 | 22f708e28b | 5 | 0 | 0.00% |
| 4 | 997db5f751 | 1002 | 0 | 0.00% |
| 5 | 2ef21ccb7d | 2 | 0 | 0.00% |
| 6 | f94b14e10d | 5 | 0 | 0.00% |
| 7 | a4e8286437 | 5 | 0 | 0.00% |
| 8 | 01f63bef0c | 7 | 0 | 0.00% |
| 9 | 31ab480bca | 6 | 0 | 0.00% |
| 10 | fe61eb4cd9 | 8 | 99 | 37.36% |
| 11 | 5b57ec8675 | 9 | 0 | 0.00% |
| 12 | fa5a6489bb | 35 | 6 | 2.26% |
| 13 | b9bcc41c29 | 21 | 2 | 0.75% |
| 14 | 3a4b0ce2ea | 6 | 0 | 0.00% |
| 15 | 91063afa2b | 3 | 0 | 0.00% |
| 16 | d7efd99063 | 19 | 0 | 0.00% |
| 17 | 8ce7f197ab | 2 | 0 | 0.00% |
| 18 | 5d8ff4706c | 3 | 0 | 0.00% |
| 19 | f0d8be4fd2 | 5 | 0 | 0.00% |
| 20 | c15fbb6420 | 2 | 0 | 0.00% |
| 21 | af7869e5c5 | 2 | 0 | 0.00% |
| 22 | af22cccace | 2 | 0 | 0.00% |
| 23 | ac7e865867 | 9 | 0 | 0.00% |
| 24 | f6aadd662b | 2 | 0 | 0.00% |
| 25 | 15fe343f0d | 3 | 0 | 0.00% |
| 26 | cc3fbdbc75 | 12 | 0 | 0.00% |
| 27 | f7f1dfc3b6 | 10 | 0 | 0.00% |
| 28 | 449dedabf8 | 2 | 0 | 0.00% |
| 29 | 53c600cf03 | 2 | 0 | 0.00% |
| 30 | 480ff6bc59 | 3 | 0 | 0.00% |
| 31 | 16d18351ff | 17 | 0 | 0.00% |
| 32 | cf0866a972 | 5 | 0 | 0.00% |
| 33 | 0a380f9f23 | 7 | 0 | 0.00% |
| 34 | 2a541a0153 | 5 | 0 | 0.00% |
| 35 | 5da365b7c6 | 9 | 0 | 0.00% |
| 36 | a0535d3563 | 1 | 0 | 0.00% |
| 37 | 77b6e86096 | 14 | 3 | 1.13% |
| 38 | 598d8d2aef | 7 | 1 | 0.38% |
| 39 | cc0d6a44e4 | 16 | 2 | 0.75% |
| 40 | e6545d69c0 | 2 | 0 | 0.00% |

## 分布统计(分母 = 265 足迹测试文件)

| 指标 | 值 |
|---|---|
| 笔数 count | 40 |
| min | 0.00% |
| **median** | **0.00%(MEDIAN=0.0)** |
| mean | 1.07%(0.010660) |
| max | 37.36%(0.373585, `fe61eb4cd9` 改 `src/auto_qb/webui/runtime_stream.py`) |
| 选跑率 > 0 的提交 | 6 / 40 |
| 选跑率 = 0 的提交 | 34 / 40 |

解读: 本窗口 40 笔里 34 笔只动 memory-bank / skills / 配置 / 非足迹 src, footprint 不命中 → 0% 选跑; 唯一显著命中是 `fe61eb4cd9`(webui runtime_stream 被广泛使用, 99/265)。文件级触发方向保守(多跑), 分布低位主要来自「改动面与足迹面错开」, 非漏跑模型缺陷。

## 敏感性(结论稳健性)

若把分母换成仓库全部 411 个 `test_*.py`, 并把 146 个无足迹文件按生产 fail-closed「恒选跑」计(乐观侧修正): 选跑率下限 146/411 = 35.52%, **中位 35.52% 仍 ≤ 60% → go**, 最大 59.61%(`fe61eb4cd9`)。两种口径均过闸, 结论不因分母选择翻转。

## 范围外未动

新增仅 `scripts/replay_test_selection.py` 与本证据件。未跑 `my-commit-flow.sync`; 无 commit / push / rebase / `taskkill`; 未写其它 clone; 未触 `config.yml` / `auto-qb-data/`; 未启动 S3–S7; 未跑 `kb.wrap`。未修改 B1(`d663a4255`)既有文件。footprint JSON 与回放报告均为 tempdir 产物, 未入库。
