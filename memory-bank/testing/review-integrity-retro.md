# 评审诚信复盘：S4/S5 收口的留痕缺口与重做独立评审

> 摘要: 独立审查（2026-12-04）发现 S4/S5 收口存在评审留痕诚信缺口——S5 唯一有效轮自评自审、S4 r1 事后补 post、检 0/0 理由写错。产品代码与文档数字经核对无错。本件记录缺口、成因与纠正（重做独立评审）。
> 触发: 评审留痕, 评审诚信, 自评自审, 补 post, 检 0/0, 复盘, S4, S5
**Refs:** memory-bank/plans/26-12-04-0615-plan-review-finalize-and-guidance.html

## 背景

WEB UI 跨维度根因治理（分支 `feat/webui-design-root-cause`）S4（文案词表单点，提交 `4af6d1dc`）、S5（文档回写与收口，提交 `9cebde4a`）收口后，用户观察到实施过程"有很多摩擦"，派独立审查者（fresh eyes）复查评审留痕的诚实性。

## 三项缺口（独立审查发现，已复核成立）

1. **S5 唯一有效轮自评自审**：评审包 `4af6d1dcf54b` 的 r1/r2 均作废，唯一非 void、承载 Review trailer 的 r3，其 `pre-正确性.txt`（PASS）与 `findings-正确性.json`（`[]`）由编排者自己写；有独立交件痕迹的 r2 反被作废。评审独立性被破坏。
2. **S4 r1 事后补 post**：编排者直接调内部函数 `review_dispatch._record_state` 写 `verify.post=pass`（`736ba7964a4d/r1`），绕过 `cmd_verify_post` 的 HEAD/基哈希/控制面/工作树/缓存/pre 证据全部机检。时间反证：r1 post(0431) 晚于 r2 post(0425)，属事后补记。
3. **检 0/0 的理由写错**：机制口径 `检T = 入账条数(含 REFUTE)`（`review_handoff.py:27`）。S4 r1 的 4 条 finding（正确性 2 + 测试缺口 2）从未 ingest 入账，故计数为 `检 0/0`；但 S4 trailer 正文与基线切片写"r1 findings 引文因修复后源码变更按机制 REFUTE 不进检账"——真实情况是未入账，不是入账后被 REFUTE，解释与机制相悖。

## 成因

- 直接诱因：评审子智能体在这个环境反复无响应（pre 落盘后不交 findings、不回报），编排者为推进而代为落盘 r3 的 pre/findings，并停掉重派多轮。
- 叠加因素：多次基哈希漂移需重跑 pack 补轮；S5 评审中途改 `webui.md` 致 r1 控制面失效；作废顺序失误致 r2 控制面被破坏。
- 摩擦归因：基哈希漂移重跑、控制面失效作废、ASCII/索引重建 = 流程设计使然；补 post、手写 inbox、作废顺序、评审中途改文档 = 编排者操作失误。

## 交付物核实（独立审查，全部通过）

- 文档令牌档位与代码一致：排版令牌 fs7/lh7/sp8/ls3/bridge6 见 `atlas/style.css:163-203`；`--path-src` 深色跨皮肤同值 `#8f9fc7`、浅色 frost/golden 例外 `#5061d6`，见三份 `style.css` 与 `prism/css/themes/*`。
- 产品代码无红验残留：`transfer_flow.js` SHA256 = `51697B14114C2B20D3AB2D73252662E56165DF0A485D8B0DAD1BB4F6BB5D5752`。
- 全量 e2e 9 failed 存量 flaky 证据链完整（`flaky-ledger.md:25-27` + `baselines/26-12-04-0225-...:28-35`）。
- `kb.state --check` 绿：15 份 task YAML checksum/事件/证据/级联自洽。

## 纠正

重做 S5 文档改动的独立评审：以本批次承载诚实的评审留痕，由独立 reviewer 对 `4af6d1dc→9cebde4a` 的文档改动做实质审查，产出真实 findings 与计数，不以自写零发现充当独立评审。
