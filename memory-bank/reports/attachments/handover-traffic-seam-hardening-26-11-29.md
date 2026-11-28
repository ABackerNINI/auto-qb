# 交接文档: WEBUI 流量图合并缝结构收口(26-11-26-2333)第二轮子代理实施

> 写于 2026-11-29, token 预算耗尽前中断交接。上一份交接 = handover-traffic-seam-hardening-26-11-27.md(存档, 记 S0/S1a/S1b 完成)。本份记 B1/B2 已提交、B3 未收口、B4-S6 待做。
> 计划单点: memory-bank/plans/26-11-26-2333-plan-webui-traffic-seam-hardening.html(§04 S0-S6, D1-D7 已拍板)

## 一、分支与已提交成果

分支 `feat/traffic-seam-hardening`(本地与 origin 同名, 远端 tip 交接时 = 本交接提交)。**全程未推 develop**, 合流动作留给最后一步(见 §六)。

| 批次 | 状态 | 提交 | 规模 | 评审 |
|---|---|---|---|---|
| S0/S1a/S1b | 完成(上轮) | dfa19b7d / 21bb0be0 / b25b693b / 2afb48c2 | — | 上轮已评 |
| B1 S1-F2 修正帧重发 | **完成** | `669a11fd` | 1553 行 | 7 轮收敛: 17 独立问题全修(blocker 6), 零入池 |
| B2 S2 前端活尾组折叠 F1 | **完成** | `7f909a18` | 972 行 | 6 轮收敛: 9 问题全修(零 blocker) |
| B3 S3 拍门与拆步 F4 | **未提交, 工作树** | — | 696 行(4 文件) | 首轮双面评完(6 条发现), **修复轮只起步即 quota 中断** |
| B4/B5/B6 | 未开始 | — | — | — |

B1 终态定律(评审 7 轮收敛出来的核心契约): **任意拍序下修正点各向分量 == GET 该槽真值**。修正点携 `abs` 双向绝对真值, 派发值台账无条件记每个已派发点, 组 scope 驻留组值+份额合成(无基线弃发走对账)。
B2 终态: 派生式折叠(显示列 = fold(getPoints, tail) 纯函数重建), 桶键 floor(t/W), 活尾组值 Σ(rate×cov)/Σcov, 银行家舍入单点, k=1/无 stride/agg 段窗回落, B1 provenance 门语义保留。

## 二、B3 当前未提交状态(接手第一件事)

工作树 4 文件, 均已完成首轮实施并**电池全绿**:
- `src/auto_qb/webui/static/shared/qb_traffic_chart.js`(+100/-? 含 `_qbAnchorJudge` 三态裁决 + `st.catchT` 单柄拆步状态机)
- `tests/unit/test_webui_static_dom_panel_traffic_beat_gate.py`(新增 435 行, 8 场景 50 检查点行为电池)
- `tests/unit/test_webui_static_dom_panel_traffic_beat_kernel.py`(适配 +158/-? J4/J7 换 cells 边界 + J7b/c/d 新增)
- `tests/e2e/traffic-grid-stability.spec.mjs`(+2/-1 纯注释)

**验证过的**: `node --check` 通过; `test.one` 跑 gate 电池 1 passed(8 场景在一个函数内)、kernel 电池 1 passed。

**B3 设计要点**(评审者已核实成立): 积压 = 新尾 − **显示视口锚**(在途拍取 anchorHold, 静止拍取记账锚, 首拍 0), cells=ceil(积压/step); ≤1 正常起拍; 2~4 拆步(钳一格, 记账锚滞后, `st.catchT` 单柄定时器自触发, 回调带追平守卫); >4 或 step/span 名义变化 rewin。J7d 主张核实为真: 按记账位算会低估积压。

### B3 评审发现 6 条(引文全过检, 明细在 tmp-analysis/review-b3-r1.json / review-b3-r2.json)

**必须修(A 组, 同根因一处守卫单点)**:
1. **[major, r1#1] 预览×拆步柄抢占致假值提交进显示列** (`qb_traffic_chart.js:4017` 一带)。拆步拍收敛后的 anim 空窗点「预览一拍」时 old=null 不走取消分支、柄存活; 柄到期起拍取消预览但跳过 `_qbPreviewRestore`, 追平拍以显示尾假值为轨目标(prev==target 收敛死掉), 收敛帧 setData 提交假值。评审者 node 探针实测: 真值 40/80 被替换为 34.02/81.69 并提交。根因 = 定时器回调是全文件唯一没有先行真值 setData 的 `_qbBeatStart` 入口, 破坏 §05.4「真值抢占=新真值已落袋」前提。
2. **[minor, r1#2] 预览 tail 相位接管/rescale 清柄无重挂** (`:4394`): 追平停摆 ≤1 采样周期。
3. **[minor, r1#3] 定时器拍打断未收敛的 L1** (`:4016`): 隐藏页 setTimeout 照跑 rAF 冻结, 半程插值当目标收敛死掉, 真值不展示直到下一笔数据(旧形态会续播, 属回归面)。

修法处方(评审者给): 定时器回调起拍前加「在途预览/未收敛值」前置守卫 + 柄重挂单点; 守卫语义 = fire 时若有在途预览(推迟起拍重挂柄)或值收敛未完成(等收敛, 不拿半程值当目标); 需新增守阵把评审者探针场景转正式用例(红绿双验)。

**顺手修(B/C 组, 小)**:
4. **[minor, r2#1] 基线红数字颠倒**: 电池文件 L415 一带写「基线红 28/50」, 实测为 **22/50 红、28/50 绿**(G2×7+G3×6+G6×4+G7×5=22)。改实测口径。
5. **[minor, r2#2] timerMap 跨场景泄漏**: 场景开头与 `beats.length = 0` 并排加 `timerMap.clear()`; 并把「M-G 的 G6 级联红」解释改为桩状态假红(实测 G6 前置 tc=3)。
6. **[nit, r1#4] judge 注释口径** (`:752`): 「拆步拍 = 恰一格」改为准确口径(在途打断的拆步拍 delta < 一格, 恰一格的是 disp)。

**评审者已裁决的范围外项**: ①`_qbPreviewBeat` 清柄 = 上述 r1#2, 建议本批修; ②隐藏期自触发柄推进 = 无缺陷不报(隐藏期每次从冻结显示位重算, 记账锚不越过显示位)。

## 三、编排纪律(本轮已跑通的流程, 勿改)

- **每批**: 执行者子代理实施(不 commit) → 主会话 `commands run my-commit-flow.sync` → `commands run ship.gate` 预跑 → `commands run review.pack` 取基哈希 → 派只读评审(code-review skill ④三件套三钉, >400 行派 2 名串行) → `commands run review.check --findings <json>` 过检 → 裁决 → 修复循环(扳机: 上一轮快照后有任何新 diff) → 零 actionable 才提交。
- **提交**: 消息写 `.git/COMMIT_MSG_AI.txt`, 然后 `commands run ship.commit -- --no-push tests src memory-bank .gitignore .commands`(**显式传路径**; 注意本机 `ship.commit` 子集警告是误报, 事后 `git show <hash> --stat` 核对全部文件进去了)。trailer 格式: `Review: <范围> · <N> 行 · blocker N · 修 N · 入池 N · 检 P/T · 轮 R · 基 <pack基哈希> · 派发 K`。
- **评审发现 JSON 坑**: 子代理可能写 BOM/GBK, `relevance` 只准「相关/不相关」两词; 被机检 REFUTE 的条目按规程弃置, 若内容经独立核实属实, 修法算「顺手修」不进 修/检 计数(P ≥ 修+入池 必须成立)。
- **子代理失败**: SendMessage 续跑; 非正常失败 3 次停手。本轮曾遇一次 15 分钟零活动(卡死), SendMessage 注入消息成功唤醒; 本轮最后遇 `exceed quota limit`(硬失败, 需换 agent)。
- **只读评审可并行, 写批严格串行**。

## 四、已抬的超时与抬线(本轮改动, 已在 B2 提交披露)

本机劣化期(温态计时闸同源)下 test.quick 到 350-520s、pkg 全跑 300-600s:
- `.commands/my-commit-flow/ship/config.toml`: ship.commit / ship.gate `timeout = 1500`(原默认 600)
- `.commands/test/config.toml`: test.pkg.scoped 300→900、test.pkg 300→900(注意 scoped 在受影响包 ≥2 时**内层转调** test.pkg, 两层都要抬)
- `.commands/my-commit-flow/.my-commit-flow.toml`: 闸门清单 test.pkg.scoped 项看门狗 300→900(与引擎任务超时是**两层**)
- `tests/unit/test_traffic_qb_bucket_cache_perf.py`: A4 组图两线 150/250→**600ms**(用户拍板「远端已抬线, 先简单抬线过测试, 合并时处理」; 已与 origin/develop@064a5700 逐字对齐, 但本地 docstring 未同步远端更新, 合流 rebase 时远端版本自动胜出)

## 五、环境备忘

- 本机**无 Docker**: `test.linux-e2e`/`test.linux-env` 不可用; e2e 改跑 Windows 侧 playwright @chromium(`npx playwright test --project=chromium` 一类, B2 实测 @fast 523P/0F)。testbed e2e 归 S6 待有 Docker 环境。
- 测试 qB 36595 未运行; S6 真机冒烟需 `commands run real.up` 拉起(禁 taskkill, 回收用 `real.down`)。
- `tests-real/` 旧目录已按用户拍板删除(.gitignore 已增忽略条目; 目录重构早已迁 tests/real/)。
- `origin/develop` 已被其它 clone 推进(交接时 2b4b1a51 之后还可能更新); 合流前必须 `commands run my-commit-flow.sync`。**跨仓库同步只走 Gitee develop; 本 clone 未做任何跨 clone 写操作。**
- `tmp-analysis/review-b*.json` 是各轮评审留痕(可留可删); `tmp-analysis/f2-debug-*.py` 等调试草稿可删。
- 测试基线: test.quick **7064P+2S**(B3 首轮实测, 含 B3 新电池)。权威全量基线切片仍是 memory-bank/testing/baselines/26-11-27-0125(7036P+6S, 上轮)。

## 六、剩余工作清单

1. **B3 收口**: 按 §二修 A/B/C 六条 → 复评轮 → 提交(原始 git 命令或 ship.commit --no-push 均可, 评审 trailer 数字用本轮累计: 检 6/6 · 修 6(会变) · 基 <最新 pack>)。
2. **B4 S4 点修束 F5**(计划 §03 F5/§04 S4): ① stride 迟滞(新 k 连续 2 次对账一致才切) ② 纵轴过渡(y 重定挪到收敛帧或 0.12×beat 过渡窗, 与「纯数值收敛帧先钉 y」合流) ③ GET 换列后 prev 取新列尾同 t 点(S4-1) ④ 修剪线锚改用显示锚, delta=2 时左缘留余量(S4-6)。各带守阵。范围: `traffic_group_assembly.py` / `qb_traffic_chart.js`。
3. **B5 S5 S0 裁决收编 F6**(计划 §04 S5): 属实三条处置 —— **S4-4**(组帧 t 取首成员真值, `runtime_stream.py:230`, 时钟漂移错位)与 **S4-5**(零变化拍也起 fx-only rAF 空转) **用户已拍板「修复」**; S4-8 是归窗排除项(其修复面已被 B3 拍门覆盖), 记档销案。未取证五条(S4-1/2/3/6/7)记档 → S4-1/S4-6 实际已被 B4 ③④ 收编。**计划外嫌疑「落盘面 04:55:53 起停写而 GET 内存面正常」用户拍板「先取证再问」**: 执行者先读 `memory-bank/reports/attachments/s0b-probe-26-11-27.md` 与 s0b-raw/ 给根因摘要与修法建议, **带回主会话问用户**再决定修/入池。
4. **B6 S6 收口**(计划 §04 S6): ①全量 test.full + 基线切片(`kb.new baseline`) ②e2e(有 Docker 则 testbed, 否则 Windows 侧) ③**真机三判据冒烟**(需 real.up 拉起 qB 36595: 1m/5m 稳态 ≥10min 无双跳无折线; 30m+ 无折线无塌直; 探针计数恒 0 —— 基线在 s0b 报告) ④issue 26-11-22-1401 复核 ⑤计划 kb.bump 翻 Done ⑥**code-review 接缝终审(≤200 行, 必须补抽 S1b 批与 S2 批的接缝 —— S1b 当时是主会话降级自查, 见上轮交接文档第 7 条欠账)** ⑦memory-bank 收尾 DoD(kb.wrap/回写/pitfalls/测试计划 docstring)。
5. **合流**: 全部收口后 `commands run my-commit-flow.sync` 同步 develop → `cp -a .git` 备份 → 分支 rebase 到本地 develop 保线性 → **停, 等用户显式说「提交」** → `ship.commit` → 推 Gitee develop。
6. **收尾清理**(合流后): 删 `feat/traffic-seam-hardening`(本地+origin+github 镜像); 删 tmp-analysis 评审留痕; qB 实例 real.down; 陈旧 monitor 哨 cancel; 范围外候选单列 —— 「皮肤档位口径」注记在 10 份非 traffic 域测试文件的历史副本、既有 e2e 失败 main-table-pinned-matrix(容器计时竞态嫌疑, 非本任务引入)。

## 七、用户已拍板的决策(勿再问)

| 决策 | 内容 |
|---|---|
| S5 落盘停写嫌疑 | 先取证(根因摘要+修法建议), **带回主会话问用户**再定修/入池 |
| S5 属实三条 | S4-4/S4-5 **修复**; S4-8 归窗排除记档销案 |
| tests-real/ 目录 | 重构遗留已迁 tests/real/, **删目录 + .gitignore 增忽略** (已执行) |
| A4 温态计时闸 | 远端已抬线, **本地先简单抬线过测试(150/250→600), 合并时处理** (已执行, 与远端逐字对齐) |
| 最终提交 | 全部收口后停, 等用户显式「提交」指令 —— 「继续/接着做」不算授权 |

## 八、本会话产出的评审留痕索引

- B1: tmp-analysis/review-b1-r1.json(5) / r2.json(7) / r3.json(3) / r4.json(1) / r5.json(2) / r6.json(空) / r7.json(空)
- B2: review-b2-r1.json(5) / r2.json(3) / r3.json(1) / r4.json(空) / r5.json(1, 引文 REFUTE 内容属实) / r6.json(空) / r7.json(空)
- B3: review-b3-r1.json(4) / r2.json(2) ← 未修