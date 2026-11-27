# 交接文档: WEBUI 流量图合并缝结构收口(26-11-26-2333 计划)子代理实施

> 写于 2026-11-27, token 预算耗尽前的会话中断交接。下一会话从「当前状态」节直接续跑。
> 计划单点: memory-bank/plans/26-11-26-2333-plan-webui-traffic-seam-hardening.html(§04 S0-S6 六批, D1-D7 已拍板)

## 编排约定(本任务的既定纪律, 勿改)

- 分支: `feat/traffic-seam-hardening`, 已推远端(origin 存在同名分支, 上游已设, tip = b25b693b, 2026-11-27 用户指令推送)。子代理开工**仍禁**自行 sync; 同步改由主会话收批时用 `commands run my-commit-flow.sync`(分支已跟踪远端, 树脏会给失败行); 不 push 除非用户显式指令。
- 每批: 派「执行者」(7914429d-3415-4b64-baff-c129bd36e0ae)实施 → 主会话按 code-review skill 收批(见下)→ `commands run ship.commit -- --no-push tests src memory-bank` 本地提交(显式传路径!)→ 下一批串行。
- 提交必须显式传路径 `tests src memory-bank`: 工作区有**开工前就存在的未跟踪目录** `config/` 与 `tests-real/`(内含 config.yml 副本/web.token 等**红线文件**), 不传路径会被闸门拒跑; 这两个目录永不暂存、永不删除(非本任务产物)。
- 评审收批流程(已跑通四轮): `ship.gate` 预跑全绿 → `review.pack` 取基哈希 → 派「审阅者」(6223e2d2-689e-4e6b-bbe0-cbffe20f6487)只读评审, 提示词照抄 code-review skill ④三件套(base=pack 基线 / 自检锚=当前 HEAD / 远端 tip=本地分支态探针无 ref) → `review.check` 过检 → 裁决 → 修复派执行者 → 扳机复评(pack 新基 + 限定复评轮)直到零 actionable → 提交。
- **评审发现 JSON 的坑(三次踩中)**: 子代理写的 findings 文件可能是 UTF-8 BOM 或 GBK 编码, 且 `relevance` 字段塞说明文字(只准「相关/不相关」两词)——被机检 REFUTE 的条目按规程弃置不复核; 若内容经主会话独立核实属实, 修复计「自发顺手修」不计入 trailer 的 修/入池, trailer 的 检 P/T 按实际过检数如实报(P ≥ 修+入池 必须成立)。
- trailer 格式: `Review: <范围> · <N> 行 · blocker <N> · 修 <N> · 入池 <N> · 检 P/T · 轮 R · 基 <pack基哈希> · 派发 <K>`; N 行 = pack 输出的闸门实算行数。
- 子智能体失败: SendMessage 续跑; 非正常失败 3 次停手等人工。写批次严格串行, 只读评审可并行(分面档按 pack 分档提示)。

## 当前状态(按序)

| 批 | 状态 | 提交 | 关键事实 |
|---|---|---|---|
| P0 建分支 | 完成 | — | 自 develop @ 268e07f3 切出 |
| S0a 真机面+0037欠账 | 完成(并入 S0 提交) | dfa19b7d | 测试 qB 36595 经 real.up 拉起; e2e @fast 549/555 过/1 败/5 跳(唯一失败 main-table-pinned-matrix 悬停采样守卫, 非流量系既有失败, 容器计时竞态嫌疑); 冒烟面干净 |
| S0b 真机取证 | 完成(并入 S0 提交) | dfa19b7d | 四主窗+三补窗采集; **F2 裁决=实施**(静默阈值 0.005 @qb_traffic_chart.js 现行 :805, 实测改写幅度=列峰 58%~100%, 超两数量级); S4 八条: 属实 3(S4-4/5/8)/不属实 0/未取证 5(S4-1/2/3/6/7); 归窗: 双跳→S1-1、整体跳变→S2-1(触发器 S3-2)、折线→S3-3(S3-1 半实证)。报告: memory-bank/reports/26-11-27-0526-report-webui-traffic-seam-hardening.html; 探针已还原零残留 |
| CL1 电池拆分 | 完成 | 21bb0be0 | 8140 行 test_webui_static_dom_panel_traffic.py 拆 8 份域文件, 零行为; test.quick 7042P+2S 前后一致。已知范围外候选: 「皮肤档位口径」注记在 10 份非 traffic 域测试文件有历史副本 |
| S1a 装配对齐 F3 | 完成 | b25b693b | 组键换时间桶锚 floor(ts/(k*si)); tail_open=发射列尾点身份; k=1 直通逐位不变; 9 文件 +425/-144; 修法明细 memory-bank/reports/attachments/s1a-notes-26-11-27.md |
| S1b 对账等价电池 | 已提交并推远端 | 本批提交(见 git log) | 4 新文件; test.quick 7052P+2S; 装配真缺陷=无; 评审形态 = 主会话降级自查(⑥ checklist 逐条零发现; 无子代理评审 —— token 预算约束 + 用户直接提交指令), S6 接缝终审补抽本批接缝 |
| S1-F2 修正帧 | 未开始 | — | S0 证据已触发实施 |
| S2/S3/S4/S5/S6 | 未开始 | — | 见「剩余批次」节 |

### S1b 已提交内容(供接手者定位)

- tests/unit/fixtures/traffic_seam_s1b_fixtures.json(8 场景确定性 fixture, 生成单点 tests/unit/fixtures/gen_traffic_seam_s1b.py 重跑 SHA256 同值)
- tests/unit/traffic_seam_s1b_support.py(fold_reference 折叠参照, 195 行, 不 import 装配实现)
- tests/unit/test_traffic_seam_s1b_battery.py(8 用例; 脊柱逐位==GET 去末真值点/活尾==末真值点/tail_open 一致/k=1 恒等/摊配形状不变)
- S2 的 JS parity 电池必须复用同一批 fixture(计划 §04 S2 行)。

后续批(S1-F2 起)收批步骤不变: `ship.gate` → `review.pack` → 审阅者评审 → 修复循环 → 提交(trailer 基哈希以收批时 pack 输出为准)。

## 任务完成后需要清理(接手者在 S6 收口/合流后逐项执行)

1. **分支处置**: 任务全部收口并合流 develop 后, 删 `feat/traffic-seam-hardening`(本地 + origin 远端; github 镜像同名分支如已存在一并删)。**合流只准 rebase 本分支到本地 develop 保线性, 绝不把任何其它分支/目录内容混入 develop**; config/ 与 tests-real/ 永不进任何提交。
2. **tmp-analysis/ 评审留痕**: review-*.json(findings)与 s0a-smoke*.yml / s0a-smoke-data/ —— 任务收口后删(未跟踪/ignored 工作区)。
3. **测试 qB 实例回收**: 若 36595 仍在跑, `commands run real.down -- --port 36595`(禁 taskkill)。
4. **陈旧 monitor 哨两条**(file_tail 源已无新行, 无害): 会话里 monitor list 后 cancel。
5. **范围外收敛候选(不是清理, 是防丢单列)**: 「皮肤档位口径」注记在 10 份非 traffic 域测试文件的历史副本; 既有 e2e 失败 main-table-pinned-matrix(容器计时竞态嫌疑, 非本任务引入); 未知归属的 config/ 与 tests-real/ 未跟踪目录(开工前既有, 处置权在用户)。
6. **S0b 探针已还原零残留, 无需清理**; s0b-probe md 里的探针还原/复挂指引保留(S6 复挂对照要用)。
7. **S1b 评审欠账**: 本批是降级自查形态, S6 接缝终审必须额外抽验本批与 S2 批的接缝(fixture 消费面两侧一致性)。

## 剩余批次要点(细节以计划原文为准)

1. **S1-F2 修正帧重发**(已触发): traffic_sample_events.py + runtime_stream.py 发修正点(同 t 异值, 按 scope 合并单帧多点, seq 正常递增); 前端 qb_traffic_chart.js(现 :1258-1288 一带)补中段同 t 改写分支(现走乱序旧点丢弃); 守阵=改写必重发/seq 连续/断档兜底不回归; 修正帧仅 schema=2 流生效。
2. **S2 前端活尾组折叠 F1(INV-1)**: 显示列合流处(_qbStreamFrame/_qbStreamOnLoad)折叠; 首次消费 meta.stride, 无 stride/agg 段窗回落现行为; JS/Python parity 用 S1b fixture; INV-1 静态钉(入列口后无原始点第二形态)。
3. **S3 拍门与拆步 F4(INV-2)**: _qbBeatStart 进门前 gate; 积压 2~4 格拆步追平, >4 格或真换窗 rewin; 行为级电池 8 场景红绿双验(稳态/恰停 2 拍/积压 3 格/积压 5 格/隐藏 30s 回场/断档帧+对账 GET 同拍/重连积压连发/stride 翻动)。S0 实测: 恰 2 拍 @1m = 3.08 格已跨 rewin 阈值, 隐藏 30s 回场 delta=20 格。
4. **S4 点修束 F5**: stride 迟滞(连续 2 次一致才切)/纵轴过渡(与纯数值收敛帧先钉 y 合流)/GET 换列 prev 取新列尾同 t 点(S4-1)/修剪线锚改显示锚(S4-6), 各带守阵。
5. **S5 S0 裁决收编 F6**: S4-4/5/8(属实)修复或入池; 未取证 5 条记档销案; **计划外嫌疑「落盘面 04:55:53 起停写而 GET 内存面正常」**(s0b 报告有专节)须处置: 修/入池/销案三选一, 证据在 memory-bank/reports/attachments/s0b-probe-26-11-27.md 与 s0b-raw/。
6. **S6 收口**: 全量+e2e+真机冒烟三判据(1m/5m 稳态 ≥10min 无双跳无折线; 30m+ 无折线无塌直; 探针计数基线对照恒 0 —— 基线在 s0b 报告); issue 26-11-22-1401 复核; `kb.new baseline` 基线切片(数字从实测誊写); 计划 kb.bump 翻 Done; code-review 接缝终审(≤200 行); memory-bank 收尾 DoD(kb.wrap/回写/pitfalls)。
7. **合流**: 全部批完成后回 develop, `commands run my-commit-flow.sync` 先同步 develop, 分支 rebase 保线性(合流前建议 cp -a .git 备份), **然后停, 等用户显式「提交」指令**。合流后按「任务完成后需要清理」节逐项收尾。

## 环境备忘

- 测试 qB 36595 可能仍在跑(v5.2.3, 真实种子 0 个已全暂停); 回收: `commands run real.down -- --port 36595`。禁一切 taskkill(残留用 dev.port-kill / dev.clone-kill)。
- Docker testbed 容器常驻(e2e 用); 电池当前实测: test.quick 7052P+2S(含未提交 S1b); test.full 口径权威基线切片 = memory-bank/testing/baselines/26-11-27-0125(7036P+6S), 消息里引用基线只写这一处, quick 数字标注 quick 口径。
- 评审对账电池/守阵放 tests/unit 对应域文件时同步 docstring「## 测试计划」清单(有守卫)。
- 两个陈旧 monitor(file_tail 哨)可能还会投递过期行, 无害, 可忽略或取消。
- 临时文件清理面: tmp-analysis/review-*.json 是评审发现留痕(可留可删); s0a-smoke*.yml/data 在 tmp-analysis(未跟踪, 无害)。
