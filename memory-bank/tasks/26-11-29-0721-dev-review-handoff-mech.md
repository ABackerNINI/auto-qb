# 26-11-29-dev-review-handoff-mech — 评审交接机械化改造

**Status:** Done
**Added:** 2026-11-29 07:21
**Updated:** 2026-11-29 07:21
**Summary:** 评审交接机械化: findings 台账 + 派遣单 + 三钉机检; B1-B5 全部入库, test.full 全绿(见 kb.baseline)
**Topics:** dev-review-handoff-mech
**Refs:** memory-bank/plans/26-11-29-0639-plan-dev-review-handoff-mech.html, memory-bank/testing/baselines/26-11-29-1638-dev-review-handoff-mech.md

## 本篇只回答

本次评审交接机械化改造的实施过程与状态; 方案与拍板结论单点在计划 [26-11-29-0639](plans/26-11-29-0639-plan-dev-review-handoff-mech.html)。

## 原始请求

1. 「code review流程优化: 代码审查子智能体的结果json传回主智能体, 主智能体需要抄写json给验证器, 并将json传给修复子智能体, json需要抄写几次, 一不注意就会搞错. 初步想法是json直接写文件, 传递文件名, 或者文件名也由机械传递. grilling, 然后出一个方案」
2. 「按推荐。对了, 我记得代码审查子智能体开工三钉, 能否也做成机械式?」
3. 「按推荐」(第二轮 Q6-Q9 全部采纳)

## 思考过程与决策

grilling 两轮九问收敛, 拍板 D1-D9 单点在计划 [26-11-29-0639](plans/26-11-29-0639-plan-dev-review-handoff-mech.html) §06。关键取舍:

- 完整性只有「reviewer 自己写文件」能保证 —— 主 agent 代抄即便只抄一次, 丢一条也无人能发现(`review.check` 只验引文与字段, 不验条数); 代价是只读契约收窄为「仅准写 inbox」, 换 `verify post` 机检。
- 落点选仓库内 `.review-cache/`: 它已在 `review_content.BOOKKEEPING_PREFIXES`(不计行/不进快照树/gitignore), 坑档旧口径「放仓库外临时文件」的理由已失效。
- 三钉与三件套一并机件化: 派遣单携带 + 一条 `verify`, 顺带闭掉「pack 后树被改动」「分支态翻转」「评审期间远端推进」三个现在无人看的面。
- post 判据用 `base_hash` 而非工作树 tree hash: tree 会把主 agent 在等评审时补写的记账件算成改动, 属误杀。
- L2(闸门交叉校验 修/入池)不做, 避免把改动从评审流程扩到提交闸门契约。

## 实现计划

五批, 每批独立可验(B1-B2 脚本面, B3-B4 规则与文档面, B5 收尾); 判据与内容单点在计划 §04。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| B1 | findings 台账(`ingest/disp/brief/counts`)+ 批次键解析 + 分面合并 + `counts` 五值派生与 post 闸 + 守阵 | Done (2026-11-29) |
| B2 | 派遣单生成(两面目录 + 三基线 + 外部锚 + 三态判定)+ `verify --phase pre\|post` 四条判红条件 | Done (2026-11-29) |
| B3 | SKILL 改写: ③④⑤⑦ + 只读契约收窄到 inbox + 防挂死纪律入单 + 反模式两条 | Done (2026-11-29) |
| B4 | 坑档与口径回写(placeholder 坑补仓库内落点 / 新增「先修后验」坑 / 旧口径同改) | Done (2026-11-29) |
| B5 | 收尾: test.full + 基线切片 + kb.wrap + 档案回写 + 接缝终审 | Done (2026-11-29) |

## 进度日志

### R0 · 立档 (2026-11-29)

立项轮: 盘面实测(4 处搬运 + 3 处手算 + 三钉与三件套手抄; `.review-cache/` 已在排除面; `--findings` 本来就吃文件路径)+ grilling 两轮九问拍板 D1-D9 + 计划入库 Open(五批待显式开工) + 档案立档; 零代码改动。

### R1 · 计划件六轮评审 (2026-11-29)

计划件(259 行, dark 单 HTML)按 ① 触发走完评审: 首轮分面 2 个子代理(事实口径面 + 可执行面)共 20 发现(2 blocker / 9 major), 其后四轮复评逐轮收敛(13 → 12 → 9 → 1 → 0), 收口核验轮零新增。全部发现当场修, 零入池。

六轮里改出的实质设计(都是原稿没有的):
- 控制面 / 收件面分离(`control/` 与 `r<N>/inbox/`), 且控制面"变没变"由 `dispatch` 打印、主 agent 持有的 `CONTROL-MANIFEST` 外部锚判定 —— 只写"不可写"不成立, 改完文件再改清单就自洽了。
- 台账收为单一累积件 + `runs.<N>.void`, 作废轮由 `verify` 原子写, 计数跳过 void。
- 五值派生规则分列(`检 T`= 入账数 / `检 P`= pass 数 / `修`= fix∩pass / `入池`= issue∩pass / `轮`= review+rereview run 数), 避免 修+入池 = 2T 与闸门 `P ≥ 修+入池` 结构性冲突。
- `cache.txt` 排除面必须含本 run 的 `brief-*.md`: 复评轮先 dispatch 再 brief 再派遣, 不排除则每轮复评恒判红。
- verify 状态枚举 `pass/unverified/anomaly`, `counts` 认前两者、拒 `anomaly`, 否则离线场景 fail-closed 变死结。
- post 幂等(比对前剥离本 run 的 `verify.*`), 否则重跑把合法轮判死。

**流程偏差自记(重要)**: 前两轮是「先修后验」—— 拿到发现直接改文档, 之后再跑 `review.check`, 于是 r1 与 r2 的引文 19/20 与 13/13 全部 REFUTE(不是幻觉引文, 是引文所在文本已被改掉)。按 ⑤ 口径这些条目不进 `修` 数, 因此实际处置 45 条而 trailer 只能报 13 —— 这条偏差正是本单要机械化掉的失效模式(收到即校验, 不给"先修"留窗口)。

### R2 · B1 台账内核 (2026-11-29)

委派实现子智能体落地 `.commands/review/scripts/review_handoff.py`(约 880 行, ingest/disp/brief/counts 四子命令)+ `.commands/review/config.toml` 四个 task + `test_review_pkg.py` 守阵; 包内测试实测全绿(见 kb.baseline)。

评审三轮: 分面 2 个代理(主逻辑面 8 条 / 测试与配置面 5 条, 13/13 引文过检) -> 复评 2 major -> 二次复评零发现。改出的三处实质修正:
- void 轮拒收: 当前轮已作废时 ingest/brief 一律 rc=2, 否则收件静默消失在计数外。
- `--batch` 12 位 hex 不再静默建目录(拼错一位曾可触发裁剪删旧批), prune 移到写账之后, 失败路径零副作用。
- 合并键由 `(file, quote)` 改判 `(run, file, quote)`(计划 R6 同步): 跨轮合并会把活轮重报并入已 void 旧轮, 且"line 取较小者"与 ±3 窗口在跨轮场景直接冲突; 跨轮同引文改各成一条并记 `dup_of`。

自记第二个偏差(**同一坑复发**): 复评那 2 条 major 又是先修后验, 未取得引文凭证 —— 与 R1 同因同果, 说明"收到发现立刻跑 check"这条纪律靠自觉守不住, 正是 B1 造的工具要接管的事。

### R3 · B2 派遣单与 verify (2026-11-29)

委派落地 `.commands/review/scripts/review_dispatch.py`(约 1072 行)与两个 task; 评审三轮(首评 15 条: 1 blocker / 5 major, 复评 1 major, 收口零发现), 15/15 引文过检。改出的实质修正:
- 裁剪必须先于 `cache.txt` 基线: 顺序反了条件4 会把"自己刚删的旧批"判成缓存被删, 每轮 dispatch 后 post 必红并 void。
- 条件3 遍历 baseline 与 current 的并集: 既有脏文件被 `checkout` 还原或删除也算越界(只查新路径会漏回滚)。
- 判红优先于 pre 证据闸, 且缺 pre 证据/STOP 一律 void: 否则留下"非 void 且无 post"的僵尸轮, `counts` 恒拒出。
- 离线首行 `无法核实` 按 `unverified` 放行而非作废: 与 `counts` 接受 unverified 同径, 否则离线场景评完即作废成死循环。

### R4 · B3 规程 + B4 坑档 (2026-11-29)

SKILL ③④⑤⑦⑧ 整段改写: 三件套换成派遣单路径, 手抄三钉/三态判定/手抄 JSON 全部退场; 只读契约收窄为 `r<N>/inbox/` 两个文件, 零发现必须交 `[]`; 新增坑档「先修后验」, 占位符坑补仓库内落点。评审四轮(首评 10 -> 2 major -> 1 major -> 终局零发现), 10/10 引文过检。
两处同批改判: 缺 pre 证据由"停手不写 void"改为"写 void"(防僵尸轮); post 判有效性改看 pre 文件**首行**, 但离线单独按 unverified 放行。

### R5 · B5 收尾 (2026-11-29)

接缝终审(跨批唯一一次)抓出两处 major 并修正: ① `brief` 生成的下游单不指认 `control/dispatch.md`, verify/rereview 子智能体不知道要把 pre 首行写进 inbox, post 会误判该轮无效 —— 补派遣单路径与首行纪律; ② B1×B2 的真实状态链没有端到端用例 —— 新增 `CrossBatchIntegrationTest`, 真跑 dispatch -> pre -> post -> ingest -> counts 并断言 B2 写的 `kind/faces/verify.post` 不被 ingest 覆盖, 负向改 `anomaly` 后 counts 拒出。

`test.full` 首跑红在符号守卫: 新文案里用圈号引用 skill 章节号, 提交闸门不覆盖 `tests/unit`, 与既有坑档 `pitfalls/ops/comments-circled-number-guard.md` 同因; 改 ASCII 写法后全绿(见 kb.baseline)。收尾机械件(基线切片 / kb.wrap / 状态翻转)随批落盘。

流程自记(第三次复发): 接缝这 2 条 major 未先跑 `review.check` 就动手改, 引文凭证拿不到, 按 ⑤ 口径不进 `修` 数 —— 本专题交付的机械化链正是为消灭这个窗口; 收尾终审另抓 1 major(brief 把离线首行「无法核实」误归入作废), 这次先过引文校验(1/1 PASS)再改, 计入 `修` 数。

- 2026-11-29 16:38 B1 台账 + B2 派遣单/verify + B3 规程 + B4 坑档 + B5 收尾全部落地: 评审交接零抄 JSON, 三钉与只读由派遣单机检; 接缝两缺口已修, test.full 全绿见 kb.baseline
