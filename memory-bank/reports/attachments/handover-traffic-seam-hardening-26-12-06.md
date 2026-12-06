# 交接文档: WEBUI 流量图合并缝收口 S6 收口轮(26-12-06)

> 写于 2026-12-06, 配额耗尽前中断交接。上一份 = handover-traffic-seam-hardening-26-11-29.md(其 §二「B3 工作树未提交」已过时 —— 上轮已由用户授权以 55d8bb07 落库, 本轮已收口)。
> 计划单点: memory-bank/plans/26-11-26-2333-plan-webui-traffic-seam-hardening.html(§04 S0-S6, D1-D7 已拍板)
> 分支 `feat/traffic-seam-hardening-r2`(自 feat/traffic-seam-hardening@0b49093b 切出, 已推 origin/Gitee, **未推 develop**)。合流动作留给最后一步。

## 一、提交链

| 批 | 状态 | 提交 | Review trailer |
|---|---|---|---|
| B3 收口 S1-F2 拍门与拆步 | 完成 | `8e4f05b5` | 检 5/5 · 修 5 · 轮 3 |
| B4a S4-F5-1 stride 迟滞 | 完成 | `df6dfc31` | 检 6/6 · 修 4 · 轮 4 · 派发 2(nit 2 留痕) |
| B4b S4-F5-2/3/4 前端点修 | 完成 | `333e171d` | 检 3/3 · 修 2 · 轮 2(nit 1 留痕转 B5) |
| B5 S5 S0 裁决收编 | 完成 | `0b71cdd1` | 检 15/15 · 修 15 · 轮 6 · 派发 2 |
| B6-4a e2e 泵桩适配 | 完成 | `776b2ffc` | 检 14/14 · 修 13 · 轮 3 · 派发 2(nit 1 转 B6-4b) |
| B6-4b spec 适配 | **已提交待复评** | `248fe28b` | 无(配额中断, 用户授权跳过) |

B3–B5 四批的终态契约、设计要点、评审发现明细见上一份交接文档 §一/§二; 本文只记本轮新增。

## 二、S6 收口进度(B6 批)

### B6-1 全量测试(完成)

- `test.full`: **7107 passed, 23 skipped**(Linux 本机, 103.51s); `TOTAL 31850 statements, 0%`。
- 基线切片 `memory-bank/testing/baselines/26-11-30-0254-webui-traffic-seam-hardening.md`: **仅 Linux 本机一侧**, 切片内已声明不满足「两侧都重测」并禁止跨侧比 passed。Windows 侧与 testbed pytest 侧未测, 末态切片应补。

### B6-2 记账(完成)

- issue `26-11-22-1401`(瞬态左缺口)复核 → **翻 Done**: 修剪线/保留合并锚优先主干已落地并被 F5-4 升级, 守阵 stream A7/A7b/A7c、kernel L9b/L5-L7/J、gate G5 钉住; 残余 cap 剪穿面归计划 §02 嫌疑 #2(挂起, S6 复核已记), 真机长隐藏冒烟若再现按嫌疑 #2/新 issue。
- issue `26-12-06-0302` 入池(用户拍板): `publish_traffic_batch` 遇畸形系列在扇出中途抛异常, 后续 scope 同 tick 不派帧; 唯一生产调用方已兜住, 低优先级健壮性。**含一条依赖回写**: 该 issue 落地时开泵守卫的 `last_hit === -1` 判据须改为「该 scope 有订阅者却零命中即失败」(需 status 带 per-scope 订阅数)。
- 坑档: 新立 `pitfalls/kb/review-rerun-leaves-zombie-round.md`(复发 1); `pitfalls/ops/comments-circled-number-guard.md` 复发 +1(事件日 11-29)。`kb.index` 已重建。

### B6-3 e2e 25 败根因(本轮最关键发现)

- **根因**: e2e 泵 `scripts/ui_harness.py::_pump_loop` 直调 `publish_traffic_batch` 时传单点 dict; 提交 `669a11fd`(F2 修正帧重发)把入参契约改为点列(`_abs_points` 逐点迭代), 泵每次 publish 抛 `AttributeError`, 被泵的 `except Exception` 吞成一行 print, **SSE 线上零帧** → traffic 域 25 案只表现成「等帧超时」。
- **含义**: 自 B1(669a11fd)起至 B6-4a 之前, B1–B5 的前端行为改动**没有任何真实浏览器覆盖**, 只有 node 电池。上一份交接文档记录的「B2 e2e @fast 523P/0F」与代码事实矛盾(已核实: B2 树 7f909a18 里的泵与 `_abs_points` 与现在逐字相同, 泵在 B2 前一笔已坏)。
- 分类: 泵桩按新契约适配(A, 生产行为正确), 已由 B6-4a 收口。

### B6-4a 泵桩修复(完成, 776b2ffc)

- `_pump_frame(scope, t, dl, up)` 纯函数生成点列载荷; 异常摘要记 `cfg["last_err"]` 并经 status 透出; (err, hit) 局部变量 → `last_err` 先写 → `last_hit` 最后写, 且落在失败分支 print 之前; 自停靠档(泵自然退出后 status 回退读末泵, 让 steps=1 的泵仍可被守卫读到首帧); 显式 stop 清档。
- 开泵守卫 `assertPumpFirstFrameLanded`(tests/e2e/lib/traffic-stream.mjs): 轮询到 `pushed>=1`, 仅 `last_hit===-1` 判红并带 scope/last_t/last_err, 超时带末次 status 全文; `last_hit===0`(无订阅者)放行。全仓 14 个开泵点都经 `pumpStart`。
- pytest 契约守卫 `tests/unit/test_ui_harness_traffic_pump.py`(10 项): 真泵帧到达订阅者 / 自停靠档与 stop / publish 失败记录与恢复清空 / 静态接线钉住(正则剥块注释 + 行首锚, 四种注释形态验证) / 红验 characterization 测试。
- 反向验证双份: e2e 层(改回单点 dict → 单用例 2.6s 失败在 pumpStart, 报错带 AttributeError); 单测层(调用点改回内联 dict → 三条真泵用例红, 报错带完整 status)。
- 已知缺口 2 条: ①守卫 10s 轮询超时分支无执行证据(定级 nit, 放行逻辑由 27 个绿用例常驻执行); ②静态接线断言只防删行与字段名写错, 注释形态已覆盖但格式化极端变形未测。

### B6-4b spec 适配(**已提交 248fe28b, 未复评未跑 e2e**)

泵修好后三 spec @fast 27P/2F, 剩余 2 败是 `tests/e2e/traffic-fx-frames.spec.mjs:378`「步进连续性」两皮肤, 分类 A(spec 未跟上 B3 拆步契约)。

**已完成改动**(4 文件):
- `tests/e2e/traffic-fx-frames.spec.mjs`: 首帧格数参数化 1/2 两档(`t0 = colEnd + 2*gap`, 标题 `[首帧N格]`, 2 用例 → 4 用例); 新切段函数 `beatRunsById`(anim 对象换新即断段, 共享 `beatRuns` 未动); 探针加 `bid/anchor/step/armed`; 按数据拍计 +1、追平拍单独断言; `dxN <= step`(INV-2); 续滑拍行程下限按自身位移折算; 打断接缝跳过 <=1px 边界对照(回跳由全帧单调覆盖); 采样器兜底停止(第 4 个数据拍起拍即收口, 被截断段只免行程/帧数/墙钟); 1 格档「数据拍至少一段段末被采到(非 cut)」(防兜底掩盖主区不收敛); 注释全面改口径。
- `tests/unit/test_ui_harness_traffic_pump.py`: 静态接线正则行首锚 + `re.M` + 剥块注释(部分识字面量, 已知局限已注)。
- `tests/e2e/lib/traffic-stream.mjs` / `scripts/ui_harness.py`: 仅说明文字(开泵 t0 存在不锚墙钟的例外)。

**已验证数字**(F10-F13 之前的状态): 四用例 × `--repeat-each 3` = **12 passed**; 节流 rAF 220/250ms + 强制同列 GET 两皮肤 **通过**(自持链出现、兜底触发, 逐拍位移均 <= 一格); 三 spec @fast 回归 **31 passed**; 泵单测 10 passed; 生产侧变异(去掉 2 格钳一格)**2 格档三处红 / 1 格档绿**。

**未完成**: r3 评审出的 F10-F13 已落代码但**未跑 e2e、未复评**(修复轮遇配额中断)。四条内容:
1. **F10(minor)**: 1 格档补「数据拍至少一段非 cut」—— 已落(`dataCut.some((c) => !c)`, spec:566)。
2. **F11(nit)**: 兜底注释的链起头覆盖两档 —— 已落(spec:485-486)。
3. **F12(nit)**: 兜底标记语义改「段末未被采到」—— 已落(spec:392/:490/:559/:586)。
4. **F13(nit)**: 单测措辞改「部分识字面量」+ docstring 补已知局限 —— 已落(:37/:143)。

**接手第一件事**: 对本笔(248fe28b)跑四用例 × 2~3 + 节流场景确认 F10-F13 的改动没引入回归, 然后开 r4 复评(`review.pack` → `review.dispatch --kind rereview` → 派遣单照读), 零 actionable 后按 F10-F13 是否算「修复轮增量 >30 行 / 无 blocker」判是否再复评。评审留痕在 `.review-cache/findings/776b2ffcbb56/`(r1-r3, 13 条, F10-F13 未 ingest)。

## 三、剩余工作清单

1. **B6-4b 收口**: 验证 + r4 复评 + 如需修复; 完成后本批 trailer 记 `检 13/13 · 修 13 · 轮 4`(F10-F13 计入时按实际)。
2. **B6-4c testbed 全量 e2e**: `commands run test.linux-e2e -- --full`(约 60 分钟, 后台跑)。期望 **零 failed**; 若有败先分诊(契约适配 / 真回归 / 容器计时)。**注意**: 容器内现有本会话插桩残留进程(见 §四), 会占用约 1.3 核; 若全量 e2e 出现计时类假红, 先排除该因素。
3. **B6-5 收口**:
   - 计划 S6 验收记录 + 翻 Done。**真机三判据按用户拍板记 BLOCKED 改约**(本机无 D盘机/C盘机 EXE, `real.*` 不可用; 三判据原文见计划 §04 S6: 1m/5m 稳态 >=10min 无双跳无折线; 30m+ 无折线无塌直; 探针计数恒 0)。计划翻 Done 时须在正文写明真机项 BLOCKED 及留给 Windows 侧会话。
   - 档案 `memory-bank/tasks/26-11-26-0129-webui-traffic-seam-hardening.md`(rebase 后由原路径改名) 子任务状态表 + 进度日志(本轮未跑 `kb.wrap`, 收尾时补)。
   - **接缝终审**(code-review skill: 仅批数 >=2 时做, 只看跨批接缝, <=200 行): 本轮欠账两项 —— ①上轮未补抽的 **S1b 与 S2 批接缝**(上轮交接文档第 7 条); ②本轮 **B6-4a/B6-4b 与前端契约的接缝**(泵载荷契约、e2e 停止条件与拍门语义)。不重评已评代码。
   - 末态 test.full + 基线切片(**testbed 与 Linux 本机两侧**; Windows 侧不可得则如实声明), 数字实测。
   - `kb.wrap` + 坑档收尾。
4. **合流**: `commands run my-commit-flow.sync` → `cp -a .git <备份>` → 分支 rebase 到本地 develop 保线性 → **停, 等用户显式说「提交」** → `ship.commit` → 推 Gitee develop。
5. **收尾清理**: 合流后删 `feat/traffic-seam-hardening-r2`(本地+origin); 容器 `step-fb-*` 会话目录(`test.linux-clean --name <slug>`, pid 活时会被拒); `.review-cache` 可留; 范围外候选记录见上一份交接文档 §六.6(皮肤档位口径注记、既有 e2e 失败 main-table-pinned-matrix)。

## 四、环境备忘(本轮实测)

- **Docker testbed 可用**: 容器 `auto-qb-testbed` 在跑, 32 核, cpu/memory 无配额。命令: `test.linux-e2e`(默认 @fast, `--` 后透传 playwright)、`test.linux`(全量 pytest)、`test.linux-clean`(默认演练, `--yes` 落实)。容器内 e2e 数字**不进基线口径**。
- **容器残留进程(本会话造成)**: 一次 rAF 节流插桩的缺陷(每代排两个刷新定时器)导致会话 `step-fb-220` 卡死: worker pid 8226 占满 1 核 661MB + 渲染进程 ~1GB, 合计 ~2.3GB。引擎的 `timeout -k 30 10800` 预计约 UTC 00:52 自行收掉。**禁止 taskkill**; 之后用 `test.linux-clean --name step-fb-220` 清会话目录。另有 6 个已完结 `step-fb-*` 目录待常规清扫或点名清。
- **真机不可用**: 环境注册表两套(D盘机 36595 / C盘机 56589)EXE 均不在本机, `real.env` 直接 fail-closed; `real.up` 不可用。
- **Windows 侧 e2e 不可得**: 计划 e2e 数字锚 Windows 侧, 本机只能跑 testbed。
- **评审留痕**: `.review-cache/findings/<锚点>/`(clone 本地 gitignored, 不随推送)。B6-4b 锚 `776b2ffcbb56`, r1-r3 台账在 `control/ledger.json`, F10-F13 未 ingest(修复已落但未走 ingest/disp; 接手时可先 `review.findings.ingest` 补收, 或直接开 r4 复评)。
- **坑**: `review.pack` 与 `review.dispatch` 不要串在一条命令里(会跳过「读分档行」, 开出单面轮再改要删批目录重开); 批 >400 行或命中安全敏感面时 trailer 需 `派发 >=2`。

## 五、用户已拍板(勿再问)

| 决策 | 内容 |
|---|---|
| S5 计划外嫌疑(落盘 04:55:53 停写) | 销案(非缺陷: 纯空闲期零写入=z 游程设计行为)+ traffic_store docstring 崩溃窗口口径统一(已落地 0b71cdd1) |
| S4-4 / S4-5 | 修复(用户改判, 覆盖计划原口径; 已落地) |
| S4-8 | 销案(修复面已被 F4/B3 覆盖) |
| B6③ 真机三判据 | **直接记 BLOCKED 改约**, 真机冒烟留给 Windows 侧会话 |
| publish 畸形系列健壮性 | 入池 issue 26-12-06-0302, 本计划不修 |
| 本轮收尾 | 配额耗尽, **授权原始 git 提交跳过 code review**, 写交接文档并推远端非 develop 分支 |
| 最终提交 | 全部收口后停, 等用户显式「提交」指令(「继续/接着做」不算) |

## 六、关键口径与教训(接手必读)

- **e2e 泵契约**: `publish_traffic_batch` 的值必须是点列 `[{t, dl, up}]`(修正点另携 `"abs"`); 泵已适配并加守卫。任何改变该契约的提交必须同步改泵, 否则 SSE 零帧会静默回归。
- **拍门语义(INV-2)**: 每拍视口至多前进一格; 积压 2~4 格钳一格 + 定时器补追平拍(不带新点); >4 格或 step/span 名义变化 rewin。e2e 断言必须区分「数据拍」与「追平拍/续滑拍」。
- **e2e 时序敏感性**: 容器慢 CPU 下 rAF 帧距可达 200ms+(常规 16ms); 真值收敛、追平柄、采样停止条件都可能被拉长。用例断言不得依赖「每拍都完整走完」这类强前提, 否则慢环境假红; 反之也不得全靠兜底, 须保留「至少一段完整」的防放水断言。
- **基线切片**: 只写自己一侧的 TOTAL, 不写对照表; 单侧测量必须声明。
- **交接文档 26-11-29 的「B2 e2e 523P/0F」不可信** —— 当时泵已坏, 该数字应是空跑或记录有误; 后续引用 e2e 覆盖时以本轮之后(泵修好)的数字为准。
- 本笔 `248fe28b` 无 Review trailer, 复评未做; 下一笔带 trailer 的提交会以 `776b2ffc` 为锚点(锚点 walk 只认 `Review:`/`Review-Skip:`), 因此 `248fe28b` 会滚进下一批评审范围 —— 这是预期行为(接缝终审时一并看)。

## 七、本轮产出的评审留痕索引

- B6-4a 锚 `776b2ffcbb56`: r1(9 条: F1-F9) / r2(4 条: F10-F13) / r3(4 条: F10-F13, **已落代码未 ingest**) —— 注意 r2 与 r3 的编号在台账里是独立发的号, 复评时以 `.review-cache/findings/776b2ffcbb56/control/ledger.json` 的 findings 列表为准(F1-F9 = 泵桩批, F10-F13 = spec 批 r2 轮, F10-F13 二次出现 = spec 批 r3 轮)。
- 本笔 `248fe28b`: 无评审留痕。