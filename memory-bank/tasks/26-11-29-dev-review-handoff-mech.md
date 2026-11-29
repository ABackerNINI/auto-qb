# 26-11-29-dev-review-handoff-mech — 评审交接机械化改造

**Status:** In Progress
**Added:** 2026-11-29
**Updated:** 2026-11-29
**Summary:** 评审交接机械化: findings 台账 + 派遣单 + 三钉机检; 立项与六轮评审已收口, B1-B5 施工待开工
**Topics:** dev-review-handoff-mech
**Refs:** memory-bank/plans/26-11-29-0639-plan-dev-review-handoff-mech.html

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
| B2 | 派遣单生成(两面目录 + 三基线 + 外部锚 + 三态判定)+ `verify --phase pre\|post` 四条判红条件 | Open |
| B3 | SKILL 改写: ③④⑤⑦ + 只读契约收窄到 inbox + 防挂死纪律入单 + 反模式两条 | Open |
| B4 | 坑档与口径回写(placeholder 坑补仓库内落点 / 新增「先修后验」坑 / 旧口径同改) | Open |
| B5 | 收尾: test.full + 基线切片 + kb.wrap + 档案回写 + 接缝终审 | Open |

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
