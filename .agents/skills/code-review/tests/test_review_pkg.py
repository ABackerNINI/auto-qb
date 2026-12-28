"""review 包配置守阵与脚本行为测试 —— 闸门 test.commands 要求改包必带自测(fail-closed)。

包内没有任何 test_*.py 时 pytest 收集为空 -> 退出码 5 -> 闸门 FAIL(同 dev/doc/env/kb/real 先例)。
本文件不碰真实仓库工作区: pack/check 全部跑在 pytest tmp_path 的临时 git 仓库里。

!运行边界(计划 26-12-22-0803): 本包默认在进程内跑脚本 + 内存 git 引擎(_memory_git), 只有 2 例
  真子进程冒烟: CheckTest::test_valid_finding_passes_rc0(引文逐字校验)与
  ReviewFinalizeTest::test_finalize_all_closed_prints_trailer_and_passes_gate(闸门契约)。
  它只归 test.commands 收(`pytest .agents/skills/code-review`, 不加载 tests/conftest.py)。
  **不要**把它与 `tests/` 塞进同一条 pytest 命令 —— tests/conftest.py 的会话级 sidefx_recorder
  一旦加载, 会把这里的 git 子进程记成越界 POPEN, 整卷红(那是执行方式错, 不是代码缺陷)。

## 测试计划
- ConfigTomlTest      config.toml 可解析 + [pack].name == "review" + 十一 task(review.pack/check/trace + review.lane 单族 + review.findings 四子命令 + review.dispatch 两子命令 + review.finalize 一子命令)必备键 + 非族 run 指向对应包内脚本(trace/verify 系裸 python, findings 系 review_handoff.py 含子命令 token, dispatch 系 review_dispatch.py 含子命令 token) + 带 <args>; review.lane 单族 family=true/tier=2/script=review_lane.py/timeout=300 + doc 指针 lane.md 七节 when/note 与七步钉子逐字同源
- LaneManifestTest    提交在库的 manifest.json 结构守阵: coverage.ok=true + 批次 id 唯一且前缀==route + routes 映射一致 + 文件跨批不重 + 批内不重 + 全部路径在分层范围内(src 代码文件/scripts py, 无 vendor/test_*) + registry 键齐
- LaneScriptTest      review_lane.py 无参 rc=2(无参无动作) + --help rc=0
- LaneConfigTest      lane.toml 数据外置守阵(S7): 本仓真实配置可加载(路线/批次数钉值+depth 词表+批次前缀+路径形态仓库相对) + 指纹与在库 manifest 同源(矩阵搬家零漂移钉, 改矩阵须显式重生成 manifest) + 分层范围行为(伪树上 src/scripts 收、vendor/tests/根散件排除) + 引导性报错守阵表(rc=2 含指路文案): 缺文件/缺矩阵/TODO 占位/坏 depth + 坏 TOML/缺节/缺必填字段/scope 形态/矩阵形态(路线缺 id、id 重复、路线无批、批次前缀、批次 id 重复、exact/globs 全空或类型错) + 路径形态(lane_dir 绝对或含 ../././/尾斜杠等非常规段原串逐段拒/snapshot_root 含 / 或绝对)
- LaneTipTest         _require_tip 三分支直驱(临时真仓, 本地 bare 仓当远端, 零网络): 无远端 note+本地 HEAD(D18) / remote 可解析但 ls-remote 失败 rc=1 / 远端无该分支 ref rc=1 / HEAD!=远端 tip rc=1 / 同步态放行且无 note
- LaneManifestGuardTest cmd_manifest 守卫直驱(临时真仓, 无远端 D18): 有路线认领状态即拒重生成(rc=1, 不写 manifest) / 分层范围内漏配文件即拒并列清单(rc=1, 列出漏配文件, 不写 manifest)
- LaneStateTest       状态机直驱单测(签名带 cfg): batch 转换与原子写(无 .tmp 残留)/坏批次 id 拒/重复勾选拒/done 批次未齐拒/产出缺失拒/合法终态/done 需进行中态/schema 校验(status 枚举/批次条目/缺文件)/require_clean lane 边界(lane 内未跟踪与修改放行/lane 外拒/lane 内改名到 lane 外拒)
- LaneSmokeRouteGuardTest route 白名单格式校验(issue 26-11-17-2339; 2026-11-18 追加修复扩到全部
  route 子命令): 合法 id(字母/数字开头结尾, 中间字母/数字/-/_)放行/穿越段·路径分隔符·非法字符·
  空串拒 rc=2/校验先于一切 IO(坏 root 上也报 route 非法; claim/start/verify/batch/done/smoke 全覆盖)/
  合法 id 过守卫后流程继续(走到仓库体检才停)
- PackTest            敏感 fixture: 基线/HEAD 后缀; 敏感面 -> 派 2 个(正确性 + 安全); 文件清单精确行(rename 拆删增两行与实算同口径: 旧路径带 [已删除]、新路径单独一行; 改名对提示行含两侧路径与相似度码, 不动实算行数); 红线命中行含"出现即停"; 警告清单; 敏感面按元素归因(新增行/已跟踪路径标记/未跟踪内容/+++ 头归因, 且无幻影键; state 不再是路径词) + 文档/记账目录不进敏感面、非代码扩展名不带标记词不进敏感面(带标记词的 secrets.txt 经路径词这一路进, 评审交回 major); 评审规模=闸门逐笔实算口径(15 行金值 + 多笔提交逐笔和≠树差 7/6 + 记账类/生成物排除面不计行不入清单 + 二进制 0 行 + --base≠锚点可见警告 + repo excludesFile 不改写未跟踪集合, 2026-11-11 统计口径对齐闸门); 尾斜杠目录规则; +++ 头不算内容; 空文件 0 行; 默认 root; 大 diff 用独立无敏感仓库证明派 2 个(正确性 + 测试缺口)只来自行数; 超行数且敏感 -> 派 3 个; pack 敏感面扫描截断经 note 打印不静默(F5)
- BenignPackTest      无敏感内容的小 diff -> 派 1 个(正确性); 红线/警告清单仍命中
- CleanPackTest      干净树 -> 评审规模 0 行(闸门实算口径)且派 1 个; 缺/坏闸门配置 -> 可见降级 + 红线预警"无"; 坏 --base / 非 git --root / 非仓库 cwd -> rc=2; 提交后 HEAD!=base 无后缀且已提交改动仍在范围内; 裸跑(缺省)自动现算锚点并回显(2026-11-19)+ 零提交仓库裸跑 rc=2
- SensitiveSurfaceTest 敏感面收窄(计划 26-12-13-1355 D11): 路径分类写死(代码/配置扩展名 + Dockerfile/Makefile/.env 文件名识别; memory-bank/、docs/、.review-cache/ 目录排除; tests/ 夹具按扩展名算配置) / 路径词表单一来源(闸门转出的是 review_content 的同一个对象、state 已去掉、review 包内再无第二份字面量定义) / sensitive_batch 三路只对代码或配置路径生效(已跟踪只看新增行且行号正确、路径词大小写不敏感、state 不命中、文档与记账目录不扫、未跟踪代码/配置看全文; 路径词与行命中同时报) + 未改动的旧关键词行不报、删掉关键词行不报、改名不把整份文件算新增、hunk 内 +++ b/ 开头的新增行不当文件头 / 未跟踪文件截断与不可读经 note 回调可见、不传即静默 / 2026-12-13 评审交回四项回归: 密钥库/数据库扩展名进代码配置清单且带标记词的非媒体路径(token.dat/auth.bin/secrets.yaml.bak/passwords.csv/auth.log)仍进路径词作用域、图片媒体与排除目录不进 / 0 行二进制与文本形态凭据库路径词命中 / added_lines 在全局 diff.noprefix/dstPrefix/mnemonicPrefix/color 干扰下仍认 +++ b/ 头 / 未跟踪 UTF-16LE(FF FE)/UTF-16BE(FE FF)/UTF-8(EF BB BF)三条 BOM 快路径与无 BOM 含 NUL 文本扫得到关键词 / 文档归档扩展名(pdf/xlsx/zip)带标记词进路径词作用域, 专用密钥库扩展名(server.kdbx/vault.p12)无标记词也直接命中而通用 db/sqlite/key(data.db/cache.sqlite/server.key)不命中(守 D11 收窄)
- DispatchFacesTest   固定表(计划 26-12-13-1355 D3): 400 行以内不敏感派 1 个(正确性) / 只超行数派 2 个(正确性 + 测试缺口) / 只敏感派 2 个(正确性 + 安全) / 两者都中派 3 个; 400/401 边界; 阈值单点(闸门的 CEILING 与 pack 分档同引 review_content.TIER_LINE_LIMIT)
- AfterFixResolveTest 修复后的去向判定(review_content.resolve_after_fix, 计划 26-12-13-1355 D6; 纯函数不读盘): 首轮后(轮数 1)累计修复 ≤ 上限且未修 blocker -> selfcheck / 101 行 -> rereview 且原因报实数(边界: 恰好 100 行放行) / 修了 blocker 不论行数 -> rereview, 两个扳机同时命中原因逐条给 / 增量不可判定与快照否决(blocked: 触红线这类与行数无关的否决)-> rereview / 复评后(轮数 ≥ 2)未再修 blocker -> close 且不看行数(0/100/101/500/None 都收批, blocked 也不再参与) / 又修 blocker -> rereview(轮数 3 同段) / 轮数 1 与 2 落在不同段(同一组输入两种结论) / 上限是入参不是常量(换上限边界跟着走) / 轮数 0 或负、负行数 -> ValueError 不落成任何去向(未收 fail-closed 的另一半) / 去向三种与事实状态四种常量钉值, review_handoff 用 import 而非同值抄本
- PackDestinationLineTest pack 去向行端到端(计划 26-12-13-1355 D6; §04 第 2 批验收项「去向判定覆盖四种情形」): 真 pack + 手写台账 —— 首轮行不变 / 没开过轮(pack 跑多次)事实照打、去向待定 / 首轮后 5 行无 blocker -> 可自查闭合且给出 `· 自查 5 行` / 首轮后 101 行 -> 复评一轮(报实数 + 下一步命令) / 首轮后修 blocker 行数再小也复评(入池·drop 的 blocker 不算) / 复评后 120 行超线 -> 直接收批、不再说「必须重派复评」(旧缺陷回归) / 复评后小修也收批且不带 `· 自查` / 复评后又修 blocker -> 再核一轮 / 最新一轮未收 -> 去向待定先收轮 / 台账不可读 -> pack 仍 rc=0、无 [FAIL]、不改台账 / 最新编号轮作废时退到最新非 void 轮; 直调 selfcheck_line —— 快照层面四种否决(缓存损坏·基线失效·增量不可判定·触红线)首轮后只能复评、复评后不再参与 / 首轮记录叠加已收台账不当成首批 / 上限取 SELFCHECK_LINE_LIMIT 不是写死 / import 方向无模块级环(review_pack 只在函数内局部 import review_handoff)
- PackPreformatTest   pack 默认在算基哈希前经 commands 引擎调 dev.fmt(假 run.py 记录调用并模拟格式化, 证明哈希按格式化后的树算); --no-fmt 跳过引擎调用且文件保持原样; dev.fmt 失败 fail-closed(rc=2 + [FAIL] 且不出基哈希); 引擎缺失优雅跳过; 大批按 7000 字符分片且不丢路径; dispatch --no-fmt 转发到自带 pack
- SnapshotTest        修复循环增量快照(review_snapshot, 计划 26-11-29-0135): 首轮无上轮快照 -> 自查通道不适用 + 缓存记录结构(anchor/tree 40hex/increment None/first_round) + 快照树不含 .review-cache/(ls-tree 负例); 第二轮现算修复增量 1 行 -> 允许自查; 缓存自身不计入评审规模(.review-cache/ 排除面) + .gitignore 排除层(缓存不进规模/未跟踪面, git status 无缓存条目; 中性被忽略路径 ignored-dir/x.py 不计行不入清单, 钉 git --exclude-standard); 增量 120 行 -> 关闭(超 100 行) + 阈值边界(100 行允许/101 行关闭; 阈值 30 提到 100, 计划 26-12-13-1355 D6); 批级敏感面(password 行)不再否决 -> 允许, 敏感面照记进快照、预警行照报(D6); 批级红线(config.yml)-> 关闭; 累计口径防洗(blocker 钉面: 120 行判关闭后重跑仍 120、补 1 行 -> 121 仍关闭); 无改动重跑 -> 增量 0 允许; 缓存损坏 -> fail-closed 且本批基线永久失效到换锚点(连续重跑仍关闭, 换锚点回首轮: 首轮/不适用 + first_round=True/baseline_invalid=False); 捕获失败条目不毒化链(基线取首条有效树) + 基线树对象失效 -> 增量真实不可判定(不可用/关闭); 换锚点 -> 首轮; 记账类/生成物(_index*.md 兜底面)补写不产生增量
- CheckTest           PASS(rc=0); 幻觉引文/超窗/缺字段/坏枚举/过短引文/非字符串字段/缺文件 REFUTE(rc=1); 窗口边界与 --window; stdin; 根外与穿越 REFUTE; 快照 root(无 .git)放行; 非 UTF-8 兜底; 行注入单行化; 非 JSON/非数组/非 UTF-8 输入 rc=2; 空数组 rc=0; 元素非对象 rc=1
- BatchBaseHashTest   基哈希(batch_base_hash, 共享模块 review_content): 同树确定且 12hex; 金值锁规范化格式(固定 fixture 硬编码 12hex, 改钉子必红须显式换金值); 记账类/生成物变更(含未跟踪)不动哈希; 可评已跟踪/未跟踪变更动哈希; 工作树 CRLF 行尾噪音不动哈希(--ignore-cr-at-eol 两侧压掉); 未跟踪文件序无关(按 path 排序); repo 配置逐颗覆写(diff.context/前缀/颜色/算法/orderFile/excludesFile/quotepath/diff.external...)哈希不漂(env 掐 system+global + -c 逐键压 repo 的回归); 工作树改名按删+增展开(name-only 两条路径/无 rename 段); pathspec 逐字精确(f[1].txt 不 glob 误匹配、分块不重复); pack 输出「基哈希:」行与共享实现同值
- TraceDecideTest     评审留痕纯判定: 实算恒 0 静默; 可评 >0 无 trailer 拦(50 行下限退役 D9, 各量级一律); Review-Skip 恒红(豁免退役 D8, 理由长短不再重要); trailer 行数不符/缺字段(含缺检缺基)/缺行数拦; >400 行只认 派发 ≥ 2(分面降级信息字段; 失败文案不再说先拆批, D3); `· 基` 必填+12hex 形状+与重算基哈希比对(不一致红含「重跑 pack 取新基, 按去向行定去留」出路, D6); `· 轮` 缺省 1、出现须整数 ≥1(D7), 与 `· 派发` 同现且值合法放行(形状组合); 判定矩阵 11 例(计划 26-11-07-0441 §04: 分面无派发红/派发 2 过/派发 1 红含骨架/缺检红/P>T 红/P<修+入池 红含口径/弃条目不计下界红/自洽数过/全干净 0-0 过/骨架直贴红/无分面超限过); 触安全敏感面无 trailer 拦(含 0 行)/有有效 trailer 放行; Review 优先于 Skip; 正文畸形 Review 段小批也拦(下限豁免已退役); 记账类(含 legacy-review4/、real-baselines/)/生成物不计入; 0 行批 x trailer(26-11-08-1701 方案 A: 无 trailer 静默保留/带 trailer 走全链 —— 缺字段红/基不一致红含出路/基一致过); `· 自查 <N> 行` 机检(计划 26-11-29-0135 D2/D8): 声明==pack 现算放行/阈值边界 100 过 101 红/触安全敏感面不再红(D6: 与红线同时非空仍红, 且只因红线)/触红线红/blocker 修复红/无缓存 fail-closed 红/形状不对红/声明≠实算(多报少报)红/首轮红/缓存损坏红/基线失效红/增量 None 红/字段缺省不影响旧判定/自查字段不污染批行数采集(只写自查 120 不得顶替 `<N> 行`, 有真行数时按真行数判); 2026-11-29 评审补: 记录 base_hash≠闸门现算红/增量 bool·float·字符串等非整数类型红且不抛 TypeError/漏 `·` 形状红(含采集面剔除)/范围描述含「自查」不误红/离行自查不参与机检也不判红/blocker 优先于无记录与损坏/0-0 边界放行/与显式 `· 轮 1`·`· 齐平` 共存放行且无 [warn]/缓存读取守卫(小缓存放行、超 8 MiB 拦截); 2026-12-13 D6 复评封顶: `· 轮 R` ≥ 2 时 `· 自查` 判红「复评后收批不带自查字段」并给删字段的出路(字段先后与齐平同现都红; 先于 blocker 判, 复评后 + blocker ≥ 1 也报这条、去掉自查即放行; 不带自查时轮 2/3/5 放行 —— 轮数只查形状不设硬上限) / 自查失败文案随新循环改口(blocker → 「必须再评一轮」, 红线 → 「须复评一轮」, 其余出路 → 「重跑 pack 取新基, 按去向行定去留」, 基哈希不符同)
- TraceGateTest       端到端(临时仓库真跑脚本): 复跑标记短路先于消息/基比对(带 trailer 错基也 rc=0)且用后即删; 无 trailer 待评审 rc=3(10 行小批/60 行/连坐侧支批, >0 即评, D9; 2026-11-19 鸡生蛋收口: 行首标记同分支输出, 预跑降级 commit 照拦); 敏感面无评审主张 rc=3 待评审; 仅记账类恒 0 静默; trailer 行数相符+基一致 rc=0 / 行数不符 rc=1; 敏感面批(路径标记词)带 trailer 且基一致放行(端到端); 缺基红 / 基不一致(评审后又改一行)红含重跑出路(D6); Review-Skip 新提交红(D8); 历史 Skip 锚点识别回归(Skip 提交照旧推进锚点, 其后无 trailer 提交连坐滚进, 不追溯); 锚点推进(漏评提交被下一批连坐); 评过的提交推进锚点; 冷启动只算工作树; unborn HEAD(零提交仓库)容忍 rev-parse 失败跳过 rc=0(评审一轮 major 回归); 合并拓扑两例(0903: 侧支带 trailer 不污染/无 trailer 连坐); 提交后复跑不重对行数且 HEAD 回退打「未给消息文件, 实算 N 行」提示(0441 落点 4); 齐平字段弱校验(计划 26-11-07-0201 落点 3): 缺字段/合法 8hex 静默 rc0, 格式异常打 [warn] 一行但 rc0; 0 行二进制批 x 基比对(26-11-08-1701 方案 A: tracked 替换带 trailer 旧基红/新基过, untracked 新增带 trailer 同, 纯记账带 trailer 合法过); `· 自查 <N> 行` 端到端(计划 26-11-29-0135 D2/D8: 两轮 pack 取「允许」增量 → trailer 声明实算 rc=0 且静默; 删 .review-cache → 无缓存 fail-closed rc=1; 锚点过滤负例: A 落 pack 记录 → 带 Review: 的提交把锚点推进到 B → 新批 `· 自查` 报「无 pack 快照记录」且不复用 A 的记录; pack 批级敏感面(password 行)落入缓存 → 闸门真读 → trailer 带 `· 自查` 照常放行(D6: 敏感面不再否决, 记录照旧带 sensitive); 复评后收批的 trailer 带 `· 轮 2 · 自查 5 行` → rc=1「复评后收批不带自查字段」, 去掉自查即静默放行(D6); 损坏缓存 → 闸门经 corrupt_record() 判「损坏」; 2026-12-13 D11: 0 行批触敏感面(未跟踪空 auth.py)无主张 rc=3 点名路径、带全字段 trailer rc=0 / 新增行关键词 pack 与闸门同值(同一批两处亮同一路径, 同一句写进 md 两处都不亮)); 2026-12-13 评审交回回归: 0 行二进制密钥库 credentials.db 无 trailer rc=3 点名路径、带全字段 trailer rc=0 / 0 行文档归档(passwords.xlsx/secrets.zip)带标记词无 trailer rc=3 点名路径、带全字段 trailer rc=0 / 未跟踪超 8 MiB 截断的 note 透到闸门输出
- HandoffFindingsTest findings 台账内核(review_handoff, 计划 26-11-29-0639 B1): 首次建账(anchor/base_hash 取自 snapshot 末条 + runs r1 + F1..Fn + verdict 带 at + 入账初值处置 fix(by=script) + 不伪造 verify) / dispatch 空壳台账初始化(0 字节 / {} / 只有 findings=[] 均补缺省键后照常收件) / 同轮 (run, file, quote) 键命中合并(取高 severity、claims 并列、line 取较小者，含同引文异 line +-3 漂移) / 跨轮同 (file, quote) 各成一条(新条目入当前 run, dup_of 旧 id, 两条都进 counts, 不复用旧行号) / 活轮重报不并入已 void 旧轮(void 条目排除, 活轮条目计入) / 异引文各自保留 / REFUTE 默认 rc=0 且 stdout 有 REFUTE、--strict rc=1 / 无 post 时 counts 拒出 rc=1 / 任一非 void 轮缺 post 也拒出 / verify.post 为 unverified 放行、anomaly 拒出 / 唯一 run 被 void 时 counts rc=1 且 stderr 含「没有有效的 review/rereview run」不出全 0 / void 轮 ingest 与 brief 均 rc=2(不得收件/不得写入) / 锚点歧义 rc=2(snapshot 缺失/空记录/不可解析/末条 anchor 非法/--batch 前缀多匹配) / --batch 12 位 hex 拼错 rc=2「批键不存在」且不新建目录、批目录已存在时放行 / --batch 前缀零匹配 rc=2「未匹配任何批目录」 / 空数组收件合法 / void 轮不进计数 / 检P 与 检T 可不等且 修+入池 <= P / 轮 只数非 void 的 review+rereview(作废重派不计; 旧台账里合一前的 verify 轮照常解析、照旧不计) / 分面两连 ingest 落同一轮(runs 只有 r1 / 轮=1 / 合计条数正确) / 默认收件落 runs 编号最大的当前轮且不新建、不覆盖既有 run 字段 / --file 指向 r2 时落 r2 且 brief 落当前轮 / 台账损坏三例(非 JSON / findings 非列表 / runs 项非对象)rc=2 且台账字节不被改写 / disp 正常回写(by=agent)与未知 id rc=2 与非法枚举 rc=2 与 --note 落盘 / 处置初值(计划 26-12-13-1355 D12: 入账即写 disposition, 主 agent 不同意才用 disp 改): 相关非 nit 不论严重度(blocker/major/minor)记 fix / 不相关记 issue / nit 不论相关性记 nit / refute 不写处置 / 同轮再次入账合并后严重度或相关性变了初值跟着重算 / 引文校验翻 refute 时脚本初值撤掉、agent 写的照留 / agent 用 disp 改成入池后再次入账不被覆盖(没有 by 键的旧处置同样不覆盖) / brief --for fix 不经 disp 就列出初值 fix / 入账后 counts 的 修/入池 就是初值计数 / brief 两形态各生成一次并断言含台账清单路径、派遣单路径(control/dispatch.md)、增量 diff 取法、回报格式(落当前轮; rereview 带 pre 首行纪律且离线 unverified 放行、回报按闭合/未闭合/新增, fix 带复评另开新 run 纪律与「看去向行」) / brief 两形态按 disposition 分化(fix 只含 fix / rereview = 过检且处置不是 drop: 含 fix+未裁决+issue+nit, 不含 drop/REFUTE/作废轮条目)且带「修法:」, rereview 范围句钉「只答上轮存活发现是否闭合 + 增量新问题, 不重开全批清单」(定点核验已并入复评, 计划 26-12-13-1355 D6) / brief --for verify rc=2 提示改用 rereview 且不落文件(CLI 面与直调 cmd_brief 面各一例) / 去向事实(计划 26-12-13-1355 D6): round_facts 纯函数面(已收轮数 = 非 void 的 review+rereview / 最新一轮 blocker 修复数只数「blocker、过检、处置 fix」, 入池·未裁决·没过检·非 blocker 不算 / blocker 在最新一轮算、在更早一轮不算 / 未收(缺 post·anomaly·只有作废轮·无轮)-> open|none 且轮数恒 0, 交去向判定被拒 ValueError(fail-closed) / 跳过作废轮取最新非 void 轮、unverified 算已收、任一非 void 轮没收都算未收(与 counts 同口径) / 旧台账 verify 轮照常解析但不计轮数、只有 verify 轮活着按未收处理) + ledger_facts 读盘面(没有台账与空壳 -> none / 结构损坏 -> unreadable 且不留 [FAIL] 行、不改写台账 / 正常台账与 round_facts 同值) / 收件字段枚举校验 rc=2 / --file 显式收件 + 同件重放不重复计数; counts 缺台账 rc=2 / 用法错误(无参/缺 --set/坏 --for/--window 越界)rc=2 且给下一步 / 新批裁剪(21 个批目录按 mtime 裁到 20, 最旧被删, 本批恒保留; rc=2 路径不裁剪) / 2026-12-13 评审交回回归: 跨轮重报同一 (file, quote) 且旧条目已被 agent 改成 issue/drop/nit 时, 新条目带 dup_of 并整块继承 agent 处置(不被脚本初值翻回 fix), counts 修/入池随之正确 / 旧台账处置无 by 键(只有 state/note/at)时同样按 agent 处理, 跨轮重报整块继承该处置不被翻回 fix
- ReviewDispatchTest 派遣单生成(review_dispatch, 计划 26-11-29-0639 B2): 两面目录建好(control/ + r<N>/inbox/) / 三份基线落盘(manifest 存在性集合+逐文件 sha256、status 路径+逐脏文件 blob 指纹 R/B 标记、cache 全树快照且排除本批 control/·本 run inbox/·本 run brief-*.md) / `CONTROL-MANIFEST <a12>/r<N> <64hex>` 行格式且哈希==manifest 全表内容 / 单内三钉 BASE/TIP/CONTROL 与 base_hash/head 逐行、分支态三态(含 origin 不可达时 PROBE offline + TIP -)、零发现必须交 []、inbox 绝对路径、裸 python 自检行(整条命令行含脚本绝对路径且无 uv run) / 新开 run 不复用旧轮(闭合上一轮后第二次 dispatch 建 r2, r1 inbox 原样) / 开新轮前置校验(issue 26-12-05-0528): 最新轮「非 void 且无 post」拒开 rc=2 且失败行点名轮次·post 态并给两条出路(等交件走 post→ingest / 先 verify post 闭合它)、零副作用(台账字节与 runs 不变、不建 r2、snapshot.json 条目数不变 —— code-review 评审 C2: pack 副作用必须排在拒开校验之后) / 显式 --base ≠ anchor_commit 时按 base 批键定位台账拒开(code-review 复评 r2 C2: 早期口径对齐权威 + pack 后权威锚点解析后再只读兜底, 早批未闭合轮不再漏判) / post=pass、post=unverified、已 void 三种闭合态放行开新轮 / post=anomaly 拒开(与 counts 闸同口径) / anomaly 且 void 未落时 verify post 补落 void(rc=1, 文案「已作废该轮」)后 dispatch 可开 r2 / kind 只剩 review/rereview 且逐字写入台账与派遣单(定点核验已并入复评, 计划 26-12-13-1355 D6) / --kind verify rc=2 提示改用 rereview 且零副作用(不建批目录) / 预置 20 个旧批目录后裁剪到 20(最旧删、本批恒保留、被裁目录的 ledger 不再被任何命令解析) / 用法与契约错误 rc=2 且零副作用(不留批目录、不改台账) / verify 的用法与环境错误 rc=2 四例(未 dispatch 跑 pre/post、缺 --phase、非法 --control-manifest)均带下一步 / 敏感面与 pack、闸门同一个扫描函数(D11: 已跟踪只报新增行、未跟踪全文带行号、路径词大小写不敏感、文档与记账目录不扫)
- ReviewDispatchPreTest verify pre(临时真仓 + 本地 bare 当远端, 零网络): 远端未推进 PASS 且 verify.pre=pass / 落后远端 STOP / offline「无法核实」rc=0 且文案为「离线不算态翻转」不见「分支态翻转」并记 unverified / 派遣 offline -> 现在 remote 只打 note 不判翻转 / 本地态 ref 不存在 PASS / 态翻转(派遣 local -> 现在 remote) STOP / HEAD≠单上 head STOP / base_hash≠单上值 STOP; HEAD 与 base_hash 两个 STOP 用例断言 verify 仍为空、void 为 false; 需重派的三例(派遣 offline 后转 remote / 本地态 / 态翻转)先 void 上一轮再开新轮(开新轮前置)
- ReviewDispatchPostTest verify post: 未传 --control-manifest STOP 且不写 void / 首轮新台账 post PASS(幂等不自红) / inbox 预置 findings-*.json 与 pre-*.txt 不影响 PASS / 真实时序先 pre 再 post: rc=0、verify.pre 保留、verify.post 写入, 再跑第二次仍 PASS(归一剥 verify.* 的逻辑回归) / 同时改 dispatch.md 与 manifest.txt 必红 / 条件2 三例(外部锚与 manifest 不动: control 塞 extra.txt / 删 status.txt / 手改 ledger.runs.r1.faces)均判红并写 void / 可评面新路径判红并列路径 / 既有可评脏文件指纹变判红 / 既有可评脏文件被还原或删除(条件3 反向)判红并列路径 / 预置 21 个有内容旧批后 dispatch(裁剪先于 cache 基线)再 post 仍 PASS(blocker 回归) / 改 snapshot.json 与往旧批目录写文件必红 / 仅记账面变化放行但打印 / HEAD 变判红 / base_hash 变判红(条件1) / 复评轮(r1 PASS 后 kind=rereview 开 r2 且 r1 inbox 不复用、brief-rereview 在 post 前落 run 根仍 PASS) / 态翻转 anomaly 落 verify.post 且同时写 void(rc=1) / 判红原子写 void(无 .tmp 残留) / D10 开工自检退役: 未传 --control-manifest 时缺省读另存的 sidecar 锚照常 PASS / sidecar 内容损坏(非 64 位小写 hex)rc=1「外部锚损坏」不写 void(code-review 评审 F1) / 锚与 sidecar 都缺才 STOP / 缺 pre 文件或 pre 首行 STOP 不再影响 post(只看越界与探针) / 探针离线记 unverified 且 counts 能出数 / 判红仍优先且越界路径必打印 / 作废后 dispatch 开新轮, 新轮 post PASS 且 counts 排除 void 老轮能出五值 / 本 run 根下 brief-*.md 在 post 前存在仍 PASS / 远端正常推进只打印不判红
- OpenRoundBatch2Test 开轮命令(计划 26-12-13-1355 第 2 批 D1/D3/D5/D7/D13): 自带 pack 现算基哈希与面数、不带 --faces 时按固定表定面且 派发 K 写进台账(超 400 行派 2 个)、--faces 仍是覆盖口、缺 snapshot 自建 / 另存 manifest.sha256 与 stdout 锚同值 / --seam 加接缝终审段(只跨批接缝不重评)/ 复评轮自动落 brief-rereview.md / 修复后 selfcheck 直接打印带 `· 自查` 的 trailer 且过提交闸门 / 复评后 close 打印带 `· 复评后修` 不带自查的 trailer / 首轮修 blocker / 超自查阈值 / 批涨过 400 行派发不足(26-12-25-0949 尺寸规则)改开 rereview 轮(带 brief) / 本地态落后给不可核实不判红 / void 轮残留 blocker+pass+fix 不计入 trailer 的 blocker 数(自查闭合 trailer blocker=0 且过闸, code-review 评审 C1) / 复评后又修 blocker 经 cmd_dispatch 整链开 r3 rereview 带 brief 不发 trailer(评审 F2) / 离线探针下 selfcheck trailer 带「· 落后 不可核实」rc=0 不判红(评审 F3)
- ReviewFinalizeTest finalize 收轮命令端到端(review_dispatch cmd_finalize, 第3批 收轮命令与留痕): dispatch + inbox 交件后不传 --control-manifest 读 sidecar 走完整链、counts 出五值 + 全闭合打印整行 Review: trailer(含 基/落后/轮)+ 收批提示且 trailer 过提交闸门 / inbox 无 pre 文件仍成功(D10 缺 pre 不作废) / 缺任一契约面 findings 即 rc=1 + 作废重派 + 落 void + 无 trailer(点名缺的文件名与下一步) / 对象变经 post 判红由 finalize 转作废重派且无 trailer / 改过处置(by=agent)重跑得最终 trailer 且处置不被 ingest 覆盖
- ReviewConfigGuardTest  2c 去项目化配置守阵(计划 26-12-28-0236): lane.toml [review] 键与本仓原值钉面(代码常量全部从配置读) / scripts 代码 grep 项目路径与 dev.fmt·gen_all 为零 / 红线与警告文案从闸门配置读 / gen_all 死管线已删仅留 `_index*.md` 兜底 / _load_review_cfg 三条 fail-closed 分支(F22) / gate_rules 缺 gate_config 与 quiet=True 静默降级(F23)
- CrossBatchIntegrationTest B1×B2 端到端接缝(不手捏 runs/verify): 真 dispatch --faces 正确性 -> verify post(缺省读另存锚) -> inbox 写两条引用真实源码行的 findings -> review_handoff ingest -> 断言 runs.r1 的 kind/faces/verify.post 原样保留、findings 带 verdict -> counts 输出真实条数(检 2/2 / 轮 1); 负向: ingest 后手改 verify.post=anomaly -> counts rc=1(证明 counts 真读 B2 写的状态)
- SysPathRestoreTest   F-13 review 侧余项: 五个生产脚本模块级 sys.path.insert 临时插入并恢复(load_fresh 前后 sys.path 逐项相等) + 合成永久插入样本判红、干净样本判绿
- SensitiveEncodingRedlineTest F-16/F-1/F-9/F14/F20/F21/F22: 先按 BOM/NUL 判编码再切行(UTF-16LE 含低位 0x0A 字符时第 2/3 行敏感词行号不漂移, 带 BOM 与无 BOM 两例) + sensitive_batch 按 red_lines 短路(红线路径直接 (path, 0) 且不继续扫行: 超上限无截断 note) + _encoding_of 的 UTF-16LE/BE/UTF-8-sig/无 BOM 分支与首 64 字节误判后的 NUL 分布复核切回 UTF-16 增量解码(F-1) + UTF-16BE/UTF-8 BOM 与敏感词/多字节字符跨 SCAN_CHUNK_BYTES 块边界、final=True 尾块、截断 note 与命中行号(F-9) + 8 MiB 截断块处理完立即 break 不再读后续块(F14) + 截断早返回前 pending(含 final=True 尾行)按 lineno+1 复核敏感词(F20) + >64KB 无 NUL 中文前缀后段才见 NUL 的 UTF-16LE/BE 合成用例(carry 奇偶与 seek(0) 重解码分支, 行号准且无截断 note, F21) + 已跟踪红线大 diff 短路返回 (rel, 0) 不调 added_lines、red_lines 的 fnmatch 大小写敏感与跨 / 通配语义, 以及 check_review_trace.sensitive_hit / review_dispatch._sensitive_hits 传 red_lines 的接线守卫(F22)
- DispatchFileListTest F-18: 派遣单全量清单落盘 r<N>/inbox/files.txt 并在正文指向它(>PRINT_LIMIT 的 17 文件实测: 正文摘要受 PRINT_LIMIT 约束、files.txt 逐条可读全部清单, verify.post 仍 PASS)
- IngestMixedRoundGuardTest F-19/F-10/F25: ingest --file 逐文件推断轮次, 跨 r1/r2 混轮拒收 rc=2 并提示分轮交件、台账零写入; 同轮交件按路径落对应轮判绿; r1/inbox 文件与轮外文件混传 rc=2 拒收且台账零写入, 全轮外路径回落台账当前轮; 同一轮 r<N>/inbox 下三个面一起 --file 交件放行, found_runs 去重后全部入账且条数正确(F25)
"""

from __future__ import annotations

import argparse
import builtins
import contextlib
import fnmatch
import io
import hashlib
import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
import importlib.util
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from review_content import batch_base_hash, dispatch_faces  # noqa: E402  # 自带 pack 后写真实基哈希/面数
import _fake_script  # noqa: E402  # 进程内脚本执行接缝(计划 26-12-22-0428 review-fake)
import _memory_git  # noqa: E402  # 内存 git 引擎(计划 26-12-22-0803 engine)


def setup_module(module):
    """整个 review 测试模块共享内存 git 引擎: 夹具写状态与脚本只读调用都不再起真 git 子进程。"""
    _memory_git.install()


def teardown_module(module):
    _memory_git.uninstall()


#: 真实子进程冒烟开关: @_real_smoke 标记的用例走真 python 子进程 + 真 git(仅 2 例), 其余走进程内 main()。
_FORCE_REAL = False


def _real_smoke(fn):
    """标记此用例走真 python 子进程(状态机冒烟); 临时卸载引擎, 让整条链真 git。"""
    import functools

    @functools.wraps(fn)
    def wrap(self, *a, **kw):
        global _FORCE_REAL
        old = _FORCE_REAL
        _FORCE_REAL = True
        _memory_git.uninstall()
        try:
            return fn(self, *a, **kw)
        finally:
            _memory_git.install()
            _FORCE_REAL = old

    return wrap


PKG = Path(__file__).resolve().parents[1]  # .agents/skills/code-review/scripts/ -> .agents/skills/code-review/
ROOT = PKG.parents[2]  # -> 仓库根
SCRIPT = PKG / "scripts" / "review_pack.py"
LANE_SCRIPT = PKG / "scripts" / "review_lane.py"
HANDOFF_SCRIPT = PKG / "scripts" / "review_handoff.py"
DISPATCH_SCRIPT = PKG / "scripts" / "review_dispatch.py"

APP_V1 = "line one\nline two\nline three\n"
# 基哈希测试 fixture: 14 行含一个空行(第 3 行), 供 config 漂移测试构造对 context / interHunkContext /
# suppressBlankEmpty 敏感的两处分离改动(第 1 与第 11 行: U3 下两块 hunk, interHunk=3 合一)。
HASH_APP_V1 = "l1\nl2\n\nl4\nl5\nl6\nl7\nl8\nl9\nl10\nl11\nl12\nl13\nl14\n"

#: 七步说明钉子: 合并前七条 review.lane.<子命令> 的 when/note 逐字迁入 lane.md。
LANE_STEPS = ("manifest", "claim", "start", "verify", "batch", "done", "smoke")
LANE_WHEN = {
    "manifest": "存量评审 R4（计划 26-11-05-2335）：S0 生成/重生成 manifest（批次矩阵+底册切片+覆盖守卫）",
    "claim": "存量评审 R4：路线会话认领路线（claim -> ship.commit -> start）",
    "start": "存量评审 R4：认领入库后导出冻结快照（repo 外，不切分支不动 HEAD）并打印三件套",
    "verify": "存量评审 R4：每批 reviewer 派遣前与交回后的开工自检/收尾复核（三件套第 3 条）",
    "batch": "存量评审 R4：单批评审完成（引文校验过后）勾选进度",
    "done": "存量评审 R4：路线全部批次完成后翻终态",
    "smoke": "存量评审 R4：S0 验收/环境变更后重验 —— 全环真冒烟（含重复认领与批次未齐两个负例断言）",
}
LANE_NOTE = {
    "manifest":
        "机器事实源生成器（D14/D17）：freeze 钉定=生成时点基线分支 tip（有远端 ls-remote 现查核验，未 sync 即拒；无远端稳态取本地 HEAD 免核验 D18；任何路线认领后拒绝重生成——冻结基线一经引用不可移动）+ 批次矩阵数据单点在包根 lane.toml（S7 外置：矩阵缺失/TODO 占位=引导性报错 D13），在冻结树临时解包上盘点（互斥+全覆盖守卫，重叠/漏配 rc=1 列清单）。产出 memory-bank/reports/attachments/legacy-review4/manifest.json。--dry-run 只演算",
    "claim":
        "--route R1..R5 --owner <标识> 必填。freeze 取 manifest 钉值（生成时点核验的基线分支 tip，D17），校验为其 HEAD 祖先 + 本地 HEAD==远端 tip（ls-remote 现查，未 sync 即拒；无远端稳态免核验 D18）+ 树净 + 基线分支。写 route-<R>.json（认领单点，重复认领拒）。认领后尽快 ship.commit 入库(防跨 clone 重复认领), 再 start",
    "start":
        "--route 必填；--fresh 重建快照；--snapshot 覆盖默认 <repo>/../auto-qb-review4-snap/<repo名>。git archive <freeze> 导出 + .snapshot-hash 标记；快照存在且标记吻合则复用（幂等）。打印存量适配三件套与首批文件。--dry-run 在临时目录真实解包后删除（验证 archive 链路不落盘）",
    "verify":
        "--route 必填。复核：快照在盘且标记==钉值 / 基线分支 / freeze 仍为祖先 / 树净（仅 lane 目录内允许落盘）。通过即打印下一批的文件清单+底册切片+三件套（可直接粘贴进派遣提示）",
    "batch":
        "--route --id <批次> 必填，--findings N 记该批通过 review.check 的发现数。进度单点在 route JSON（D10/D14）。批次未过 review.check 不得勾选",
    "done":
        "--route 必填。校验：无 pending 批次（完成判据=批次全覆盖无断号）+ route-<R>-findings.json 与 route-<R>-notes.md 在盘且 findings 是合法 JSON。翻 done 后 ship.commit 入库，S6 聚合会话接手",
    "smoke":
        "真实跑 claim/负例/start/verify/done 负例/逐批勾选/done 全环，结束删除 route JSON、findings、小结、快照目录（树恢复干净）。需树净；有远端时需网络（ls-remote），无远端稳态免网络（D18）",
}


def _load_cfg() -> dict:
    return tomllib.loads((PKG / "commands.toml").read_text(encoding="utf-8"))


def _lane_doc_sections() -> dict[str, dict[str, str]]:
    """解析 lane.md 的七个 `## <子命令>` 小节, 取「何时用 / 注意」原文。"""
    text = (PKG / "references/lane.md").read_text(encoding="utf-8")
    sections: dict[str, dict[str, str]] = {}
    current: str | None = None
    for line in text.splitlines():
        heading = re.match(r"^##\s+(\S+)\s*$", line)
        if heading:
            current = heading.group(1)
            sections[current] = {}
            continue
        if current is None:
            continue
        field = re.match(r"^-\s*(何时用|注意)：(.*)$", line)
        if field:
            sections[current][field.group(1)] = field.group(2)
    return sections


def _run_script(*args: str, cwd: Path | None = None, input: str | None = None) -> subprocess.CompletedProcess:
    # fake-first: 默认进程内跑脚本 main()(真 git 照旧, 只省 python 解释器启动); 冒烟用例走真子进程。
    if _FORCE_REAL:
        return _fake_script.run_real(SCRIPT, list(args), cwd=cwd, input=input)
    return _fake_script.run_inprocess(SCRIPT, list(args), cwd=cwd, input=input)


def _run_handoff(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    if _FORCE_REAL:
        return _fake_script.run_real(HANDOFF_SCRIPT, list(args), cwd=cwd)
    return _fake_script.run_inprocess(HANDOFF_SCRIPT, list(args), cwd=cwd)


#: 仓库模板缓存(计划 26-12-22-0428 review-fake): _make_repo 的三种 fixture 形态各建一次真 git 仓,
#: 后续用例 shutil.copytree 复用 —— 省掉每例 init/config/add/commit/mv/rm 共 8 次 git 子进程,
#: 但 working tree / index / .git 全部是真实字节, 脚本内部 diff/hash/引文校验语义不变(D3/D9)。
#: 每个用例拿到独立副本, 互不污染; 模板只在此进程内只读复用。
_REPO_TEMPLATES: dict[tuple[bool, bool, bool], tuple[Path, str]] = {}
_TEMPLATE_HOLDERS: list[tempfile.TemporaryDirectory] = []


def _build_repo_fixture(tmp: Path, *, with_gate: bool, dirty: bool, sensitive: bool) -> str:
    """真 git 构造一次仓库, 返回基线 commit hash(原 _make_repo 的实现体)。"""
    def git(*args: str) -> str:
        proc = subprocess.run(
            ["git", *args], cwd=tmp, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        assert proc.returncode == 0, f"git {args}: {proc.stderr}"
        return proc.stdout.strip()

    git("init")
    git("config", "user.email", "t@example.test")
    git("config", "user.name", "t")
    (tmp / "app.py").write_text(APP_V1, encoding="utf-8")
    if sensitive:
        (tmp / "auth_store.py").write_text("AUTH_MODE = 'off'\n", encoding="utf-8")
    sub = tmp / "a b"
    sub.mkdir()
    # 两行共有内容保证 git 把改动识别为 rename(相似度 > 50%)
    (sub / "old name.py").write_text("old content\nshared\n", encoding="utf-8")
    (tmp / "extra.py").write_text("extra one\nextra two\n", encoding="utf-8")
    if with_gate:
        gate_dir = tmp / ".commands" / "my-commit-flow"
        gate_dir.mkdir(parents=True)
        # 合成闸门配置(只带 review 侧读取的 red_lines / warn_lines 两个键, 不拷宿主配置)
        (gate_dir / ".my-commit-flow.toml").write_text(
            'red_lines = ["*config.yml*", "*auto-qb-data/*"]\nwarn_lines = ["*想法.md*", "*.workbuddy-ai/*"]\n',
            encoding="utf-8"
        )
    git("add", "-A")
    git("commit", "-m", "base")
    base = git("rev-parse", "HEAD")
    if not dirty:
        return base
    rename_added = "TOKEN_R = 'y'\n" if sensitive else "EXTRA_R = 'y'\n"
    (sub / "old name.py").write_text("old content\nshared\n" + rename_added, encoding="utf-8")
    git("mv", "a b/old name.py", "new name.py")
    git("rm", "extra.py")
    if sensitive:
        (tmp / "app.py").write_text(APP_V1 + "password = 'hunter2'\nline five\n", encoding="utf-8")
        (tmp / "auth_store.py").write_text("AUTH_MODE = 'on'\n", encoding="utf-8")
        (tmp / "new_mod.py").write_text("TOKEN = 'x'\n", encoding="utf-8")
        (tmp / "state.json").write_text("{}", encoding="utf-8")
    else:
        (tmp / "app.py").write_text(APP_V1 + "line four\nline five\n", encoding="utf-8")
        (tmp / "new_mod.py").write_text("X = 1\n", encoding="utf-8")
    (tmp / "config.yml").write_text("qb: {}\n", encoding="utf-8")
    (tmp / "想法.md").write_text("note\n", encoding="utf-8")
    return base


def _make_repo(tmp: Path, *, with_gate: bool = True, dirty: bool = True, sensitive: bool = True) -> str:
    """临时 git 仓库, 返回基线 commit hash。

    fake 化(计划 26-12-22-0428 review-fake): fixture 形态按 (with_gate,dirty,sensitive) 各建一次
    真 git 仓当模板, 之后 shutil.copytree 复制到每个用例的 tmp —— working tree / index / .git
    全是真实字节, 脚本内部 diff/hash/引文校验逐字语义不变, 只省掉每例重复的 init/config/add/
    commit/mv/rm 共 8 次 git 子进程。第一个用例仍走完整真 git 构造(等同于真冒烟)。
    """
    key = (with_gate, dirty, sensitive)
    if key not in _REPO_TEMPLATES:
        holder = tempfile.TemporaryDirectory(prefix="review_repo_tpl_")
        src = Path(holder.name) / "repo"
        src.mkdir()
        base = _build_repo_fixture(src, with_gate=with_gate, dirty=dirty, sensitive=sensitive)
        _REPO_TEMPLATES[key] = (src, base)
        # holder 绑定在模块级缓存对象上随进程存活; 显式保留引用供进程退出时清理
        _TEMPLATE_HOLDERS.append(holder)
    src, base = _REPO_TEMPLATES[key]
    shutil.copytree(src, tmp, dirs_exist_ok=True, symlinks=True)
    return base


def _line_of(stdout: str, prefix: str) -> str:
    return next(l for l in stdout.splitlines() if l.startswith(prefix))


class ConfigTomlTest(unittest.TestCase):
    def setUp(self):
        self.cfg = _load_cfg()

    def test_pack_meta(self):
        self.assertEqual(self.cfg["pack"]["name"], "review")
        self.assertTrue(self.cfg["pack"]["confirmed"])

    def test_tasks_have_required_keys(self):
        self.assertEqual(
            set(self.cfg["tasks"]), {
                "review.pack",
                "review.check",
                "review.trace",
                "review.lane",
                "review.findings.ingest",
                "review.findings.disp",
                "review.findings.brief",
                "review.findings.counts",
                "review.dispatch",
                "review.dispatch.verify",
                "review.finalize",
            }
        )
        for tid, task in self.cfg["tasks"].items():
            if tid == "review.lane":
                for key in ("family", "tier", "script", "timeout", "when", "doc"):
                    self.assertIn(key, task, f"{tid} 缺 {key}")
                continue
            for key in ("run", "timeout", "when", "note"):
                self.assertIn(key, task, f"{tid} 缺 {key}")
            run_cmd = task["run"][0]
            if tid == "review.trace":
                # 提交闸门上的命令: 纯 stdlib, 用 <python> 占位符 (2e / D10: 当前解释器, 不经 uv run)
                self.assertIn("check_review_trace.py", run_cmd, f"{tid} 应指向 check_review_trace.py: {run_cmd}")
                self.assertTrue(run_cmd.startswith("<python> "), f"{tid} 应用 <python>: {run_cmd}")
            elif tid.startswith("review.dispatch") or tid == "review.finalize":
                self.assertIn("review_dispatch.py", run_cmd, f"{tid} 应指向 review_dispatch.py: {run_cmd}")
                seg = "verify" if tid.endswith(".verify") else ("finalize" if tid == "review.finalize" else "dispatch")
                self.assertIn(seg, run_cmd.split(), f"{tid} 的 run 应含子命令 {seg}: {run_cmd}")
                if seg in ("verify", "finalize"):
                    # 与 review.trace 同例: 派遣单上写着禁 uv, verify 用 <python> 直调
                    self.assertTrue(run_cmd.startswith("<python> "), f"{tid} 应用 <python>: {run_cmd}")
                else:
                    self.assertTrue(run_cmd.startswith("<python> "), f"{tid} 应用 <python>: {run_cmd}")
            elif tid.startswith("review.findings."):
                self.assertIn("review_handoff.py", run_cmd, f"{tid} 应指向 review_handoff.py: {run_cmd}")
                seg = tid.rsplit(".", 1)[-1]
                self.assertIn(seg, run_cmd.split(), f"{tid} 的 run 应含子命令 {seg}: {run_cmd}")
            else:
                self.assertIn("review_pack.py", run_cmd, f"{tid} 应指向 review_pack.py: {run_cmd}")
            self.assertIn("<args>", run_cmd)  # 引擎要求占位符才接参

    def test_lane_family_shape(self):
        # 七条并列任务收成一条族命令: 删/改名/退族/错超时都要红。
        spec = self.cfg["tasks"]["review.lane"]
        self.assertIs(spec.get("family"), True, "review.lane 必须 family=true(子命令写在 -- 之后第一位)")
        self.assertEqual(spec.get("tier"), 2, "review.lane 保持二级")
        self.assertEqual(spec.get("script"), "review_lane.py", "族命令脚本必须指向 review_lane.py")
        self.assertEqual(spec.get("timeout"), 300, "族 timeout 必须钉七步最坏值 300")
        self.assertIn("子命令写在 -- 之后第一位", spec["when"], "when 必须点明子命令写法")

    def test_lane_doc_pointer_and_sections_verbatim(self):
        # 深读指针不只是"文件在": lane.md 七节的「何时用/注意」必须与迁移前的七步说明逐字同源。
        spec = self.cfg["tasks"]["review.lane"]
        self.assertEqual(spec.get("doc"), "references/lane.md")
        self.assertTrue((PKG / spec["doc"]).is_file(), "doc 指针指向的 lane.md 不存在")
        doc = _lane_doc_sections()
        self.assertEqual(set(doc), set(LANE_STEPS), "lane.md 的 ## 小节必须与七步一一对应")
        for name in LANE_STEPS:
            self.assertEqual(set(doc[name]), {"何时用", "注意"}, f"{name} 小节缺「何时用/注意」")
            self.assertEqual(doc[name]["何时用"], LANE_WHEN[name], f"{name} 的「何时用」与迁移前原文不同源")
            self.assertEqual(doc[name]["注意"], LANE_NOTE[name], f"{name} 的「注意」与迁移前原文不同源")


class LaneScriptTest(unittest.TestCase):
    """review_lane.py 的无参安全面: 无参必须 rc=2 纯用法错误(无参无动作)。"""
    def test_no_args_is_usage_error(self):
        proc = subprocess.run(
            [sys.executable, str(LANE_SCRIPT)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 2, "无参应退出 2(argparse 用法错误), 不得执行任何真动作")
        self.assertEqual(proc.stdout, "", "无参不得有 stdout 输出")

    def test_help_ok(self):
        proc = subprocess.run(
            [sys.executable, str(LANE_SCRIPT), "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("smoke", proc.stdout + proc.stderr)


class LaneConfigTest(unittest.TestCase):
    """lane.toml 数据外置守阵(S7, 计划 26-11-17-0010): 真实配置可加载 + 与在库 manifest 同源 + 引导性报错。

    R-3 对账锚: 指纹/批次数钉值 == 在库 manifest.json(旧硬编码 BATCH_DEFS 生成的在库事实),
    矩阵搬家零漂移; 谁改矩阵导致钉值红, 谁显式重生成 manifest 并同步本钉。
    """
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("review_lane_cfg_test", LANE_SCRIPT)
        cls.lane = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lane)
        cls.cfg = cls.lane._load_lane_config(need_matrix=True)

    # 引导报错守阵用的最小合法矩阵模板(改字段构造各失败形态)
    MATRIX_TOML = (
        '[lane]\ncampaign = "t"\nfreeze_branch = "main"\nsnapshot_root = "snap"\n'
        'lane_dir = "mb/lane"\nplan_file = "p.html"\nr2_report = "r.html"\nissues_dir = "i"\n'
        '[lane.scope]\ninclude = ["src/*.py"]\nexclude = []\n'
        '[[route]]\nid = "R1"\n  [[route.batch]]\n  id = "R1-1"\n  desc = "d"\n'
        '  depth = "full"\n  globs = ["src/*.py"]\n'
    )

    def _expect_guided(self, content, *fragments):
        """引导性报错断言: rc=2(_die 用法/环境错误档)且 stderr 文案含指路片段, 不是裸栈。

        content = lane.toml 全文(str) 或写入回调(callable(path))。
        """
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "lane.toml"
        if callable(content):
            content(path)
        else:
            path.write_text(content, encoding="utf-8")
        err = io.StringIO()
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
            self.lane._load_lane_config(path=path, need_matrix=True)
        self.assertEqual(cm.exception.code, 2)
        for frag in fragments:
            self.assertIn(frag, err.getvalue(), f"引导文案缺指路片段: {frag!r}")

    def test_real_config_matrix_shape(self):
        # 只守结构不变量(不钉宿主实例的路线数/批次数/分支值 —— 钉值用例已删)
        routes = [r["id"] for r in self.cfg["routes"]]
        self.assertTrue(routes, "routes 为空")
        self.assertEqual(len(routes), len(set(routes)), "路线 id 重复")
        self.assertTrue(self.cfg["batch_defs"], "batch_defs 为空")
        ids = [b["id"] for b in self.cfg["batch_defs"]]
        self.assertEqual(len(ids), len(set(ids)), "批次 id 重复")
        for b in self.cfg["batch_defs"]:
            self.assertIn(b["depth"], self.lane.DEPTH_ENUM, b["id"])
            self.assertTrue(b["id"].startswith(b["route"] + "-"), b["id"])
            self.assertTrue(b["exact"] or b["globs"], f"{b['id']} exact/globs 全空")
            self.assertTrue(b["title"] and "TODO" not in b["title"], b["id"])
        self.assertTrue(self.cfg["freeze_branch"])
        self.assertTrue(self.cfg["scope_include"])

    def test_scope_excludes_vendor_and_outside(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tree = Path(tmp.name)
        for rel in (
            "src/a.py", "src/deep/x.js", "scripts/sim_x.py", "src/auto_qb/webui/static/shared/vendor/vue.min.js",
            "tests/test_x.py", "README.md"
        ):
            p = tree / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x\n", encoding="utf-8")
        scoped = self.lane._scoped_files(tree, self.cfg)
        self.assertEqual(scoped, ["scripts/sim_x.py", "src/a.py", "src/deep/x.js"], "vendor/tests/根散件必须被分层范围排除")

    def test_missing_config_file_guided(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self._expect_guided(lambda p: None, "lane 配置缺失", "lane.toml", "头注")

    def test_missing_matrix_guided(self):
        self._expect_guided(self.MATRIX_TOML.split("[[route]]")[0], "批次矩阵缺失", "[[route]]", "头注")

    def test_todo_placeholder_and_bad_depth_guided(self):
        self._expect_guided(
            lambda p: p.write_text(self.MATRIX_TOML.replace('desc = "d"', 'desc = "TODO: 填我"'), encoding="utf-8"),
            "TODO 占位",
            "R1-1",
            "desc",
        )
        self._expect_guided(
            lambda p: p.write_text(self.MATRIX_TOML.replace('depth = "full"', 'depth = "deep"'), encoding="utf-8"),
            "depth 非法",
            "deep",
            "R1-1",
        )

    def test_guided_loader_branches(self):
        """_load_lane_config 各 _die 分支代表性钉样(D13): rc=2 + 指路片段, 不裸栈。"""
        second_route = (
            '[[route]]\nid = "R2"\n  [[route.batch]]\n  id = "R2-1"\n  desc = "d2"\n'
            '  depth = "full"\n  globs = ["scripts/*.py"]\n'
        )
        cases = [
            ("坏 TOML", "[lane\n", ("解析失败", "TOML 语法自检")),
            ("缺 [lane] 节", "[settings]\nx = 1\n", ("缺 [lane] 节", )),
            ("缺必填字段", self.MATRIX_TOML.replace('issues_dir = "i"\n', ""), ("[lane].issues_dir", )),
            ("缺 [lane.scope] 节", self.MATRIX_TOML.split("[lane.scope]")[0], ("缺 [lane.scope]", )),
            (
                "include 类型错",
                self.MATRIX_TOML.replace('include = ["src/*.py"]', 'include = "src/*.py"'),
                ("[lane.scope].include", "非空字符串列表"),
            ),
            ("include 空", self.MATRIX_TOML.replace('include = ["src/*.py"]', "include = []"), ("include 为空", )),
            ("路线缺 id", self.MATRIX_TOML + "[[route]]\n", ("[[route]] 缺非空 id", )),
            (
                "路线 id 重复", self.MATRIX_TOML + second_route.replace('"R2"', '"R1"').replace('"R2-1"', '"R1-9"'),
                ("路线 id 重复", )
            ),
            ("路线无批", self.MATRIX_TOML + '[[route]]\nid = "R2"\n', ("没有任何 [[route.batch]]", "R2")),
            (
                "批次前缀错",
                self.MATRIX_TOML.replace('id = "R1-1"', 'id = "X9-1"'),
                ("不以路线前缀 R1-", "X9-1"),
            ),
            (
                "批次 id 重复",
                self.MATRIX_TOML +
                '  [[route.batch]]\n  id = "R1-1"\n  desc = "d2"\n  depth = "full"\n  globs = ["x"]\n',
                ("批次 id 重复", "R1-1"),
            ),
            ("exact/globs 全空", self.MATRIX_TOML.replace('  globs = ["src/*.py"]\n', ""), ("exact/globs 全空", )),
            (
                "globs 类型错",
                self.MATRIX_TOML.replace('globs = ["src/*.py"]', 'globs = "src/*.py"'),
                ("globs 必须是非空字符串列表", ),
            ),
        ]
        for name, text, frags in cases:
            with self.subTest(case=name):
                self._expect_guided(text, *frags)

    def test_path_form_guided(self):
        """lane_dir/snapshot_root 路径形态校验(写出仓库外或 lane 前缀比对对不齐 = 配置错误, D13 引导报错)。"""
        cases = [
            ("lane_dir 绝对路径", 'lane_dir = "mb/lane"', 'lane_dir = "/tmp/lane"', ("[lane].lane_dir", "仓库相对路径")),
            ("lane_dir 含 ..", 'lane_dir = "mb/lane"', 'lane_dir = "a/../lane"', ("[lane].lane_dir", "..")),
            ("lane_dir 含 . 段", 'lane_dir = "mb/lane"', 'lane_dir = "mb/./lane"', ("[lane].lane_dir", "仓库相对路径")),
            ("lane_dir 双斜杠", 'lane_dir = "mb/lane"', 'lane_dir = "mb//lane"', ("[lane].lane_dir", "仓库相对路径")),
            ("lane_dir 尾斜杠", 'lane_dir = "mb/lane"', 'lane_dir = "mb/lane/"', ("[lane].lane_dir", "仓库相对路径")),
            # TOML 字面串(literal string, 不转义)才装得下裸反斜杠; basic string "mb\lane" 会先死在 TOML 转义
            ("lane_dir 反斜杠", 'lane_dir = "mb/lane"', "lane_dir = 'mb\\\\lane'", ("[lane].lane_dir", "posix")),
            (
                "snapshot_root 含 /",
                'snapshot_root = "snap"',
                'snapshot_root = "a/b"',
                ("[lane].snapshot_root", "单段目录名"),
            ),
            (
                "snapshot_root 绝对",
                'snapshot_root = "snap"',
                'snapshot_root = "/tmp/snap"',
                ("[lane].snapshot_root", "单段目录名"),
            ),
        ]
        for name, old, new, frags in cases:
            with self.subTest(case=name):
                self._expect_guided(self.MATRIX_TOML.replace(old, new), *frags)

    def test_is_repo_relative_segment_forms(self):
        """_is_repo_relative 原串逐段判正反例: '.'/'..' 空段/绝对/尾斜杠/反斜杠全拒, 常规相对串放行。"""
        for bad in ("/abs/lane", "a/../b", "mb/./lane", "mb//lane", "mb/lane/", ".", "..", "./mb", "mb\\lane"):
            self.assertFalse(self.lane._is_repo_relative(bad), bad)
        for good in ("mb/lane", "mb/lane/routes", "auto-qb-review4-snap"):
            self.assertTrue(self.lane._is_repo_relative(good), good)

    def test_real_config_paths_are_repo_relative(self):
        """本仓真实配置的路径字段必须过同款形态校验(守阵与加载面同源)。"""
        self.assertTrue(self.lane._is_repo_relative(self.cfg["lane_dir"]))
        self.assertTrue(self.lane._is_repo_relative(self.cfg["snapshot_root"]))
        self.assertNotIn("/", self.cfg["snapshot_root"])


class LaneTipTest(unittest.TestCase):
    """_require_tip 三分支直驱单测(临时真仓; 远端用本地 bare 仓路径, 零网络):
    无远端 note+本地 HEAD(D18) / remote 可解析但 ls-remote 失败 rc=1 / 远端无该分支 ref rc=1 /
    HEAD != 远端 tip rc=1 / 同步态放行。
    """
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("review_lane_tip_test", LANE_SCRIPT)
        cls.lane = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lane)

    def _git(self, cwd, *args):
        proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, f"git {' '.join(args)} 失败: {proc.stderr}")
        return proc

    def _make_repo(self, root: Path) -> str:
        root.mkdir(parents=True)
        self._git(root, "init", "-q")
        self._git(root, "config", "user.email", "t@example.test")
        self._git(root, "config", "user.name", "t")
        (root / "f.txt").write_text("v1\n", encoding="utf-8")
        self._git(root, "add", "-A")
        self._git(root, "commit", "-q", "-m", "v1")
        return self._git(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()

    def _expect_tip(self, root: Path, cfg: dict, remote: str):
        out, err = io.StringIO(), io.StringIO()
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.lane._require_tip(root, cfg, remote)
        return cm.exception.code, err.getvalue()

    def test_no_remote_uses_local_head_with_note(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        branch = self._make_repo(root)
        cfg = {"freeze_branch": branch}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = self.lane._require_tip(root, cfg, "origin")
        self.assertEqual(got, branch, "无远端稳态(D18): 返回本地分支, 不抛")
        self.assertIn("[note] 未配置远端 origin", out.getvalue())
        self.assertIn("无远端稳态", out.getvalue())

    def test_unreachable_remote_fails(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        branch = self._make_repo(root)
        missing = Path(tmp.name) / "no-such-remote"
        self._git(root, "remote", "add", "origin", str(missing))  # get-url 可解析, ls-remote 必败
        code, err = self._expect_tip(root, {"freeze_branch": branch}, "origin")
        self.assertEqual(code, 1)
        self.assertIn("ls-remote", err)
        self.assertIn("my-commit-flow.sync", err)

    def test_remote_without_branch_ref_fails(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        branch = self._make_repo(root)
        bare = Path(tmp.name) / "empty.git"
        self._git(root, "init", "-q", "--bare", str(bare))  # 空裸仓: ls-remote 成功但没有任何 ref
        self._git(root, "remote", "add", "origin", str(bare))
        code, err = self._expect_tip(root, {"freeze_branch": branch}, "origin")
        self.assertEqual(code, 1)
        self.assertIn(f"没有 refs/heads/{branch}", err)

    def test_head_differs_from_remote_tip_fails_and_synced_passes(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        branch = self._make_repo(root)
        bare = Path(tmp.name) / "upstream.git"
        self._git(root, "clone", "-q", "--bare", str(root), str(bare))
        self._git(root, "remote", "add", "origin", str(bare))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(self.lane._require_tip(root, {"freeze_branch": branch}, "origin"), branch)
        self.assertEqual(out.getvalue(), "", "同步态(HEAD==tip)放行且不打 note")
        (root / "f.txt").write_text("v2\n", encoding="utf-8")  # 领先远端一笔
        self._git(root, "add", "-A")
        self._git(root, "commit", "-q", "-m", "v2")
        code, err = self._expect_tip(root, {"freeze_branch": branch}, "origin")
        self.assertEqual(code, 1)
        self.assertIn("!=", err)
        self.assertIn("my-commit-flow.sync", err)


class LaneManifestGuardTest(unittest.TestCase):
    """cmd_manifest 两条守卫直驱单测(临时真仓, 无远端走 D18 本地 freeze):
    有路线认领状态即拒重生成(rc=1) / 分层范围内漏配文件即拒并列清单(rc=1)。
    """
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("review_lane_manifest_guard", LANE_SCRIPT)
        cls.lane = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lane)

    def _make_repo(self, root: Path, files: dict) -> str:
        root.mkdir(parents=True)

        def git(*args):
            proc = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"git {' '.join(args)} 失败: {proc.stderr}")
            return proc

        for cmd in (("init", "-q"), ("config", "user.email", "t@example.test"), ("config", "user.name", "t")):
            git(*cmd)
        for rel, content in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        for cmd in (("add", "-A"), ("commit", "-q", "-m", "base")):
            git(*cmd)
        return git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()

    def _write_lane_toml(self, root: Path, branch: str, globs: str) -> None:
        # LANE_CONFIG 是脚本相对解析(包随 clone 走); 测试仓是独立 root, 把模块单点改指测试配置
        cfg_path = root / ".agents" / "skills" / "code-review" / "lane.toml"
        cfg_path.parent.mkdir(parents=True)
        cfg_path.write_text(
            f'[lane]\ncampaign = "t"\nfreeze_branch = "{branch}"\nsnapshot_root = "snap"\n'
            f'lane_dir = "mb/lane"\nplan_file = "plan.html"\nr2_report = "r2.html"\nissues_dir = "mb/issues"\n'
            f'[lane.scope]\ninclude = ["src/*.py"]\nexclude = []\n'
            f'[[route]]\nid = "R1"\n  [[route.batch]]\n  id = "R1-1"\n  desc = "src"\n'
            f'  depth = "full"\n  globs = [{globs}]\n',
            encoding="utf-8"
        )
        old = self.lane.LANE_CONFIG
        self.lane.LANE_CONFIG = cfg_path
        self.addCleanup(setattr, self.lane, "LANE_CONFIG", old)

    def _run_manifest(self, root: Path):
        out, err = io.StringIO(), io.StringIO()
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.lane.cmd_manifest(argparse.Namespace(root=str(root), remote="origin", dry_run=False))
        return cm.exception.code, out.getvalue(), err.getvalue()

    def test_claimed_route_blocks_manifest_regeneration(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        branch = self._make_repo(root, {"src/a.py": "x\n", "plan.html": "p\n"})
        self._write_lane_toml(root, branch, '"src/*.py"')
        (root / "mb" / "lane").mkdir(parents=True)
        (root / "mb" / "lane" / "route-R1.json").write_text("{}", encoding="utf-8")  # 认领状态单点在盘
        code, out, err = self._run_manifest(root)
        self.assertEqual(code, 1)
        self.assertIn("已有路线认领状态", err)
        self.assertIn("冻结基线一经引用不可移动", err)
        self.assertFalse((root / "mb" / "lane" / "manifest.json").exists(), "拒重生成时不得写 manifest")

    def test_unassigned_file_fails_with_listing(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        branch = self._make_repo(root, {"src/a.py": "x\n", "src/b.py": "y\n", "plan.html": "p\n"})
        self._write_lane_toml(root, branch, '"src/a.py"')  # b.py 落在矩阵外
        code, out, err = self._run_manifest(root)
        self.assertEqual(code, 1)
        self.assertIn("范围内未分配文件", out)
        self.assertIn("src/b.py", out)
        self.assertIn("[note] 批次矩阵在", out)
        self.assertFalse((root / "mb" / "lane" / "manifest.json").exists(), "守卫失败时不得写 manifest")


class LaneStateTest(unittest.TestCase):
    """review_lane 状态机单测: 临时目录直驱 cmd_batch/cmd_done/_load_route(不依赖 git 网络面)。

    claim/start/verify 需真仓+远端(ls-remote/sync), 归 smoke 全环管; 这里把 route JSON 的
    状态转换与守卫语义(非法跳转/产出缺失/schema 校验/原子写)钉进守阵。
    """
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("review_lane_under_test", LANE_SCRIPT)
        cls.lane = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lane)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / ".git").mkdir()  # _resolve_root 只验 .git 存在
        self.lane_dir = self.root / "memory-bank" / "reports" / "attachments" / "legacy-review4"
        self.lane_dir.mkdir(parents=True)
        self.cfg = {"lane_dir": self.lane_dir.relative_to(self.root).as_posix()}  # 状态机单测只消费 lane_dir
        self._write_route(
            {
                "route":
                    "R9",
                "owner":
                    "t",
                "claimed_at":
                    "26-11-06-0000",
                "freeze":
                    "f" * 40,
                "snapshot":
                    str(self.root / "snap"),
                "status":
                    "in-progress",
                "batches":
                    [
                        {
                            "id": "R9-1",
                            "title": "批1",
                            "status": "pending",
                            "done_at": None,
                            "findings": 0
                        },
                        {
                            "id": "R9-2",
                            "title": "批2",
                            "status": "pending",
                            "done_at": None,
                            "findings": 0
                        },
                    ],
            }
        )

    def _write_route(self, data):
        (self.lane_dir / "route-R9.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def _read_route(self):
        return json.loads((self.lane_dir / "route-R9.json").read_text(encoding="utf-8"))

    def _ns(self, **kw):
        base = {"root": str(self.root), "route": "R9"}
        base.update(kw)
        return argparse.Namespace(**base)

    def _expect_rc(self, fn, *args, code=1):
        with self.assertRaises(SystemExit) as cm:
            fn(*args)
        self.assertEqual(cm.exception.code, code)

    def test_batch_transitions_and_atomic_write(self):
        self.lane.cmd_batch(self._ns(id="R9-1", findings=3))
        data = self._read_route()
        self.assertEqual(data["batches"][0]["status"], "done")
        self.assertEqual(data["batches"][0]["findings"], 3)
        self.assertEqual(data["batches"][1]["status"], "pending")
        self.assertFalse(list(self.lane_dir.glob("*.tmp")), "原子写不应残留临时文件")

    def test_batch_rejects_bad_id_and_double_done(self):
        self._expect_rc(self.lane.cmd_batch, self._ns(id="R9-X", findings=0))
        self.lane.cmd_batch(self._ns(id="R9-1", findings=0))
        self._expect_rc(self.lane.cmd_batch, self._ns(id="R9-1", findings=0))

    def test_done_blocked_until_all_batches_and_outputs(self):
        self._expect_rc(self.lane.cmd_done, self._ns())  # 批次未齐
        for b in ("R9-1", "R9-2"):
            self.lane.cmd_batch(self._ns(id=b, findings=0))
        self._expect_rc(self.lane.cmd_done, self._ns())  # findings/notes 缺失
        (self.lane_dir / "route-R9-findings.json").write_text("[]", encoding="utf-8")
        (self.lane_dir / "route-R9-notes.md").write_text("# t\n", encoding="utf-8")
        self.lane.cmd_done(self._ns())
        self.assertEqual(self._read_route()["status"], "done")

    def test_load_route_schema_guards(self):
        good = self._read_route()
        self._write_route(dict(good, status="weird"))
        self._expect_rc(self.lane._load_route, self.root, self.cfg, "R9")
        self._write_route(dict(good, batches=[{"id": "R9-1", "status": "half"}]))
        self._expect_rc(self.lane._load_route, self.root, self.cfg, "R9")
        (self.lane_dir / "route-R9.json").unlink()
        self._expect_rc(self.lane._load_route, self.root, self.cfg, "R9")

    def test_done_requires_in_progress(self):
        self._write_route(dict(self._read_route(), status="claimed"))
        self._expect_rc(self.lane.cmd_done, self._ns())

    def test_require_clean_allow_lane(self):
        """allow_lane 放行 lane 内未跟踪/修改; lane 外拒; 「lane 内 -> lane 外」重命名拒(评审实证绕过面)。

        前置: lane 目录先提交 .keep 哨兵 —— 未跟踪目录在 porcelain 会折叠成「?? memory-bank/」,
        真实 clone 里 lane 内有已跟踪的 manifest.json 故不折叠, 测试环境须同构。
        """
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.email", "t@example.test"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=self.root, check=True)
        (self.root / "base.txt").write_text("base\n", encoding="utf-8")
        subprocess.run(["git", "add", "base.txt"], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=self.root, check=True)
        rf = self.root / "memory-bank" / "reports" / "attachments" / "legacy-review4"
        rf.mkdir(parents=True, exist_ok=True)
        (rf / ".keep").write_text("\n", encoding="utf-8")
        subprocess.run(["git", "add", ".keep"], cwd=str(rf), check=True)
        subprocess.run(["git", "commit", "-q", "-m", "lane keep"], cwd=self.root, check=True)
        # 仅 lane 内未跟踪: 放行
        (rf / "route-R9.json").write_text("{}", encoding="utf-8")
        self.lane._require_clean(self.root, self.cfg, allow_lane=True)
        # lane 外未跟踪: 拒
        (self.root / "outside.txt").write_text("x\n", encoding="utf-8")
        self._expect_rc(self.lane._require_clean, self.root, self.cfg, True)
        (self.root / "outside.txt").unlink()
        # 已提交的 lane 文件 rename 到 lane 外: 拒(porcelain「old -> new」两侧都必须在 lane 内)
        subprocess.run(["git", "add", "route-R9.json"], cwd=str(rf), check=True)
        subprocess.run(["git", "commit", "-q", "-m", "route"], cwd=self.root, check=True)
        subprocess.run(["git", "mv", str(rf / "route-R9.json"), "moved.txt"], cwd=self.root, check=True)
        self._expect_rc(self.lane._require_clean, self.root, self.cfg, True)

    def test_script_exists(self):
        self.assertTrue(SCRIPT.is_file())


class LaneSmokeRouteGuardTest(unittest.TestCase):
    """route 白名单格式校验(issue 26-11-17-2339 拍板方案): 穿越段/路径分隔符/非法
    字符/空串一律拒(rc=2), lane.toml [[route]] id 同域形态放行; 校验发生在一切 IO 之前,
    2026-11-18 追加修复起挂全部消费 --route 的子命令(claim/start/verify/batch/done/smoke)。
    """
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("review_lane_smoke_guard_test", LANE_SCRIPT)
        cls.lane = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lane)

    def test_valid_route_ids_pass(self):
        for rid in ("R1", "R2", "R9", "a", "R1-1", "route_1", "x-Y_2"):
            self.lane._require_route_id(rid)  # 不抛即放行

    def test_invalid_route_forms_rejected(self):
        cases = ["", "..", "../x", "a/b", "a\\b", ".", ".git", "-x", "R1-", "R1;", "x y", "R1\t", "a:b", "R1."]
        for route in cases:
            err = io.StringIO()
            with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
                self.lane._require_route_id(route)
            self.assertEqual(cm.exception.code, 2, route)
            self.assertIn("--route 非法", err.getvalue(), route)

    def test_smoke_validates_route_before_any_io(self):
        # 坏 route 在 _resolve_root/_load_lane_config 之前拒: 不存在的 root 也必须报 route 非法, 不是别的错
        err = io.StringIO()
        ns = argparse.Namespace(route="../evil", remote="origin", root="Z:/no-such-repo-here", dry_run=False)
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
            self.lane.cmd_smoke(ns)
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("--route 非法", err.getvalue())

    def test_all_route_subcommands_validate_before_any_io(self):
        # 2026-11-18 追加修复: 校验从 smoke 扩到全部消费 --route 的子命令 —— 坏 root 上也必须先报 route 非法
        for cmd_name in ("cmd_claim", "cmd_start", "cmd_verify", "cmd_batch", "cmd_done"):
            cmd = getattr(self.lane, cmd_name)
            err = io.StringIO()
            ns = argparse.Namespace(route="../evil", root="Z:/no-such-repo-here")
            with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
                cmd(ns)
            self.assertEqual(cm.exception.code, 2, cmd_name)
            self.assertIn("--route 非法", err.getvalue(), cmd_name)

    def test_valid_route_id_passes_guard_and_reaches_repo_check(self):
        # lane.toml 实际 route id(R1-R5)同域形态放行: 校验过后流程继续, 走到 git 仓库体检才停
        with tempfile.TemporaryDirectory() as empty:
            err = io.StringIO()
            ns = argparse.Namespace(route="R1", root=empty)
            with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
                self.lane.cmd_claim(ns)
            self.assertNotIn("--route 非法", err.getvalue())


class PackTest(unittest.TestCase):
    """敏感 fixture: 敏感面命中 -> 派 2 个(正确性 + 安全); 红线/警告/重命名/删除全在输出里。"""
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)
        self.base = _make_repo(self.tmp)
        self.proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_reports_baseline_head_suffix(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        self.assertIn(f"基线: {self.base}", self.proc.stdout)
        self.assertIn("== 基线", self.proc.stdout)  # 只有未提交改动时的后缀

    def test_sensitive_diff_tiers_faceted(self):
        # 小 diff 但触安全敏感面 -> 派 2 个; 面由固定表定(单点 review_content.dispatch_faces, D3)
        self.assertIn("分档: 派 2 个 (正确性 + 安全)", _line_of(self.proc.stdout, "评审规模:"))

    def test_lists_changed_renamed_deleted_untracked(self):
        listing = self.proc.stdout.split("文件清单:", 1)[1]
        lines = [l.strip() for l in listing.splitlines() if l.strip()]
        self.assertIn("app.py", lines)
        self.assertIn("new name.py", lines)  # 新路径单独一行(name-status --no-renames, 与实算同口径)
        self.assertIn("a b/old name.py [已删除]", lines)  # 旧路径以删除行出现, 删+增双计规模可对账
        self.assertIn("extra.py [已删除]", lines)  # 删除标记与文件同一行
        deleted_line = _line_of(self.proc.stdout, "删除文件")
        self.assertIn("a b/old name.py", deleted_line)  # rename 旧路径进删除专用行(本批声明面的另一半)
        self.assertIn("extra.py", deleted_line)
        self.assertTrue(any(l.startswith("new_mod.py [未跟踪") for l in lines))

    def test_rename_pair_hint_lists_both_sides(self):
        # 改名对提示行(仅提示面): 把被实算拆成删+增的移动对亮出来供对账; 相似度码随内容增量非 R100
        hint = _line_of(self.proc.stdout, "改名对(")
        self.assertIn("a b/old name.py", hint)
        self.assertIn("new name.py", hint)
        self.assertRegex(hint, r"R\d{3}")
        self.assertIn("仅提示", hint)  # 提示面措辞在场, 不会被误读成实算口径
        self.assertIn("评审规模: 15 行", _line_of(self.proc.stdout, "评审规模:"))  # 提示不动实算行数

    def test_flags_redline_with_hit_detail(self):
        red_line = _line_of(self.proc.stdout, "红线预警:")
        self.assertIn("config.yml (命中 *config.yml*)", red_line)  # 命中细节, 不是空洞标签(条目= glob 原文)
        self.assertIn("出现即停", red_line)

    def test_flags_warn_list(self):
        self.assertIn("警告清单:", self.proc.stdout)
        self.assertIn("想法.md", _line_of(self.proc.stdout, "警告清单:"))

    def test_sensitive_surface_attributed_to_files(self):
        sensitive_line = _line_of(self.proc.stdout, "安全敏感面:")
        items = [p.lstrip(" ") for p in sensitive_line.split(":", 1)[1].split("; ") if p]  # 只去前导空格: 尾随 TAB 必须暴露
        self.assertNotIn("\t", sensitive_line)  # 含空格路径的 +++ 头 TAB 不能漏进归因键
        self.assertIn("app.py", items)  # 已跟踪: 新增行 password 关键词
        self.assertIn("auth_store.py", items)  # 已跟踪: 路径标记词 auth
        self.assertIn("new_mod.py", items)  # 未跟踪: 行内 token
        self.assertNotIn("state.json", items)  # state 已不是路径词(D11), 内容 "{}" 也没有关键词
        self.assertIn("new name.py", items)  # 重命名后新路径(含空格): 新增行 token(+++ 头归因)
        self.assertNotIn("old name.py b/new name.py", sensitive_line)  # split 误实现的幻影键

    def test_huge_diff_tiers_faceted_by_line_count(self):
        # 独立仓库且无敏感面: 多派的那个面只能来自 400 行判据(沿用敏感 fixture 会让本用例恒真)
        other = self.tmp / "big_repo"
        other.mkdir()
        base = _make_repo(other, sensitive=False)
        (other / "big.py").write_text("\n".join(f"line {i}" for i in range(500)) + "\n", encoding="utf-8")
        proc = _run_script("pack", "--base", base, "--root", str(other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("分档: 派 2 个 (正确性 + 测试缺口)", proc.stdout)
        self.assertIn("安全敏感面: 无", proc.stdout)  # 多派来自行数, 不是敏感面

    def test_huge_and_sensitive_dispatches_three(self):
        # 固定表第四格(D3): 超 400 行且触安全敏感面 -> 派 3 个; 在敏感 fixture 上再叠 500 行
        (self.tmp / "big.py").write_text("\n".join(f"line {i}" for i in range(500)) + "\n", encoding="utf-8")
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("分档: 派 3 个 (正确性 + 安全 + 测试缺口)", proc.stdout)

    def test_sensitive_surface_scans_only_code_or_config(self):
        # D11: 敏感面行/全文两路只扫代码或配置路径 —— 文档/记账目录里的 password/token 照计行入清单,
        # 但整目录排除不进敏感面(负例不是「文件没被看见」)。2026-12-13 评审交回 major 补: 路径词这一路
        # 独立放宽到「带标记词且非图片媒体」, 所以根目录 secrets.txt 现在也进敏感面(非代码扩展名仍照计行)。
        (self.tmp / "memory-bank" / "pitfalls").mkdir(parents=True, exist_ok=True)
        (self.tmp / "memory-bank" / "pitfalls" / "token_flow.html").write_text("password = 'x'\n", encoding="utf-8")
        (self.tmp / "memory-bank" / "pitfalls" / "auth.yaml").write_text("password: x\n", encoding="utf-8")
        (self.tmp / "docs").mkdir()
        (self.tmp / "docs" / "auth.html").write_text("token = 'x'\n", encoding="utf-8")
        (self.tmp / "secrets.txt").write_text("password = 'x'\n", encoding="utf-8")
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            _line_of(proc.stdout, "安全敏感面:"),
            "安全敏感面: app.py; auth_store.py; new name.py; new_mod.py; secrets.txt",
        )
        self.assertIn("memory-bank/pitfalls/auth.yaml [未跟踪 +1 行]", proc.stdout)
        self.assertIn("docs/auth.html [未跟踪 +1 行]", proc.stdout)
        self.assertIn("secrets.txt [未跟踪 +1 行]", proc.stdout)

    def test_scale_is_gate_basis_not_tree_diff(self):
        # 评审规模 = 闸门实算口径(逐笔+未跟踪, review_content 单点, 2026-11-11 统计口径对齐):
        # fixture 批 = app +2 / rename 删2增3 / extra 删2 / auth ±1 → 已跟踪 11 行 + 未跟踪 4 文件
        # 各 1 行 = 15; 旧 pack 的树差 shortstat 只会报 +4/-3(7 行, rename 检出只计内容增量),
        # 两套口径分叉会让按 pack 数写的
        # trailer `<N> 行` 被闸门判红 —— 现在 pack 只报实算口径这一个数, 树差行不再存在
        self.assertIn("评审规模: 15 行(闸门实算口径", _line_of(self.proc.stdout, "评审规模:"))
        self.assertNotIn("diff 统计", self.proc.stdout)

    def test_scale_counts_per_commit_not_tree_diff(self):
        # 逐笔口径 vs 树差的反向面: c1 加 5 行, c2 改写其中 1 行; 逐笔 = 5+2 = 7, 树差只有
        # +5/-1 = 6 —— trailer 行数按闸门逐笔实算, pack 必须报同一个 7
        other = self.tmp / "multi_repo"
        other.mkdir()

        def git(*a: str) -> None:
            subprocess.run(["git", *a], cwd=other, check=True, capture_output=True)

        git("init")
        git("config", "user.email", "t@example.test")
        git("config", "user.name", "t")
        (other / "app.py").write_text("a\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "base")
        (other / "app.py").write_text("a\nb\nc\nd\ne\nf\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "c1")  # +5
        (other / "app.py").write_text("a\nB\nc\nd\ne\nf\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "c2")  # +1/-1
        base = subprocess.run(
            ["git", "rev-parse", "HEAD~2"], cwd=other, capture_output=True, text=True, encoding="utf-8"
        ).stdout.strip()
        proc = _run_script("pack", "--base", base, "--root", str(other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("评审规模: 7 行(闸门实算口径", _line_of(proc.stdout, "评审规模:"))

    def test_scale_excludes_bookkeeping_and_generated(self):
        # 记账类/生成物不计行不入清单: 收尾批必含记账改动, 旧 pack 用未过滤统计, 按 pack 数写
        # trailer 必被闸门判红(2026-11-10 实测 pack 9 行 vs 闸门实算 1 行)
        (self.tmp / "memory-bank" / "tasks").mkdir(parents=True)
        (self.tmp / "memory-bank" / "tasks" / "t.md").write_text("l1\nl2\nl3\n", encoding="utf-8")
        (self.tmp / "memory-bank" / "active-context").mkdir(parents=True)
        (self.tmp / "memory-bank" / "active-context" / "s.md").write_text("a\nb\n", encoding="utf-8")
        (self.tmp / "memory-bank" / "pitfalls").mkdir(parents=True)
        (self.tmp / "memory-bank" / "pitfalls" / "_index.md").write_text("x\ny\nz\nw\n", encoding="utf-8")
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("评审规模: 15 行(闸门实算口径", _line_of(proc.stdout, "评审规模:"))  # 与无记账批一致
        self.assertIn("排除面: 3 个", _line_of(proc.stdout, "排除面:"))
        listing = proc.stdout.split("文件清单:", 1)[1]
        self.assertNotIn("tasks/t.md", listing)
        self.assertNotIn("active-context/s.md", listing)

    def test_binary_changes_count_zero_lines(self):
        # 二进制按 0 行计(旧 pack _count_lines 按换行数计, 60k 行 blob 被报 60009 行推上分面档);
        # 未跟踪/已跟踪二进制都进清单(敏感面判定仍可达)但不计行
        other = self.tmp / "bin_repo"
        other.mkdir()

        def git(*a: str) -> None:
            subprocess.run(["git", *a], cwd=other, check=True, capture_output=True)

        git("init")
        git("config", "user.email", "t@example.test")
        git("config", "user.name", "t")
        (other / "app.py").write_text("a\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "base")
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=other, capture_output=True, text=True, encoding="utf-8"
        ).stdout.strip()
        (other / "tracked.bin").write_bytes(b"\x00" + b"abc\n" * 100)
        git("add", "-A")
        git("commit", "-m", "bin")
        (other / "fresh.bin").write_bytes(b"\x00" + b"x\n" * 200)
        proc = _run_script("pack", "--base", base, "--root", str(other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("评审规模: 0 行(闸门实算口径", _line_of(proc.stdout, "评审规模:"))
        self.assertIn("分档: 派 1 个 (正确性)", proc.stdout)
        self.assertTrue(any(l.strip().startswith("tracked.bin") for l in proc.stdout.splitlines()))
        self.assertIn("fresh.bin [未跟踪 +0 行]", proc.stdout)

    def test_repo_excludesfile_does_not_hide_untracked(self):
        # excludesFile 钉值回归(评审一轮 nit/minor): repo config 的额外忽略清单不得改写未跟踪集合
        # —— 与哈希面 _untracked_reviewable 同口径, 实算面与展示面同钉; 被忽略的可评未跟踪文件
        # 仍计行仍入清单, 否则 reviewer 窗口看不到 pack 计了行的文件
        other = self.tmp / "excl_repo"
        other.mkdir()

        def git(*a: str) -> None:
            subprocess.run(["git", *a], cwd=other, check=True, capture_output=True)

        git("init")
        git("config", "user.email", "t@example.test")
        git("config", "user.name", "t")
        (other / "myignore").write_text("hidden_mod.py\n", encoding="utf-8")
        git("config", "core.excludesFile", str(other / "myignore"))
        (other / "app.py").write_text("a\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "base")
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=other, capture_output=True, text=True, encoding="utf-8"
        ).stdout.strip()
        (other / "hidden_mod.py").write_text("code = 1\n", encoding="utf-8")
        proc = _run_script("pack", "--base", base, "--root", str(other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("评审规模: 1 行(闸门实算口径", _line_of(proc.stdout, "评审规模:"))
        self.assertIn("hidden_mod.py [未跟踪 +1 行]", proc.stdout)

    def test_pack_warns_when_base_differs_from_anchor(self):
        # pack 行数与闸门同源的前提是 --base == 闸门锚点; 不一致打可见警告(pack 提示面, rc=0)
        other = self.tmp / "anchor_repo"
        other.mkdir()

        def git(*a: str) -> None:
            subprocess.run(["git", *a], cwd=other, check=True, capture_output=True)

        git("init")
        git("config", "user.email", "t@example.test")
        git("config", "user.name", "t")
        (other / "app.py").write_text("a\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "base")
        (other / "app.py").write_text("a\nb\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "c1\n\nReview: 冷启动批 · 1 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 000000000000")
        proc = _run_script("pack", "--base", "HEAD~1", "--root", str(other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("[warn] --base", proc.stdout)
        self.assertIn("闸门锚点", proc.stdout)

    def test_directory_rule_matches_nested_path(self):
        d = self.tmp / "auto-qb-data"
        d.mkdir()
        (d / "state.json").write_text("{}", encoding="utf-8")
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertIn("auto-qb-data/state.json (命中 *auto-qb-data/*)", proc.stdout)  # glob 目录规则(2026-11-17 S4)

    def test_pplus_header_not_treated_as_sensitive_content(self):
        # 文件名含 api_key 但不在路径标记词内、内容普通; 必须 git add 才进 +++ 头(否则用例恒真)
        (self.tmp / "api_key_notes.py").write_text("notes only\n", encoding="utf-8")
        subprocess.run(["git", "add", "api_key_notes.py"], cwd=self.tmp, check=True, capture_output=True)
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertIn("api_key_notes.py", proc.stdout)  # 确实经过 +++ 头进了变更面
        self.assertNotIn("api_key_notes.py", _line_of(proc.stdout, "安全敏感面:"))

    def test_empty_untracked_file_counts_zero_lines(self):
        (self.tmp / "empty.txt").write_text("", encoding="utf-8")
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertIn("empty.txt [未跟踪 +0 行]", proc.stdout)

    def test_default_root_from_cwd(self):
        proc = _run_script("pack", "--base", self.base, cwd=self.tmp)  # 不带 --root
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(f"基线: {self.base}", proc.stdout)

    def test_untracked_truncation_note_visible(self):
        # F5: pack 敏感面扫描截断经 note 打印告警, 不静默吞掉(与闸门/派遣单同口径)
        limit = _load_content().SENSITIVE_SCAN_BYTE_LIMIT
        (self.tmp / "huge.py").write_bytes(b"x = 1\n" * (limit // 6 + 1) + b"password = late\n")
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("敏感面扫描截断", proc.stdout)
        self.assertIn("huge.py", proc.stdout)


class BenignPackTest(unittest.TestCase):
    """无敏感内容的小 diff -> 派 1 个(正确性); 红线/警告清单仍工作。"""
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)
        self.base = _make_repo(self.tmp, sensitive=False)
        self.proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_small_benign_diff_tiers_single_agent(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        self.assertIn("分档: 派 1 个 (正确性)", self.proc.stdout)

    def test_redline_and_warn_still_hit(self):
        # 红线条目已是 glob 口径(2026-11-17 S4): 预警面照实显示命中的条目原文
        self.assertIn("config.yml (命中 *config.yml*)", _line_of(self.proc.stdout, "红线预警:"))
        self.assertIn("想法.md", _line_of(self.proc.stdout, "警告清单:"))


class CleanPackTest(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_clean_tree_reports_zero_diff(self):
        base = _make_repo(self.tmp, dirty=False)
        proc = _run_script("pack", "--base", base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("评审规模: 0 行(闸门实算口径", proc.stdout)
        self.assertIn("分档: 派 1 个 (正确性)", proc.stdout)

    def test_missing_gate_config_degrades_visibly(self):
        base = _make_repo(self.tmp, with_gate=False, dirty=False)
        proc = _run_script("pack", "--base", base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("读不到", proc.stdout)  # 可见警告, 不静默
        self.assertIn("红线预警: 无", proc.stdout)

    def test_bad_base_rev_is_rc2(self):
        _make_repo(self.tmp, dirty=False)
        proc = _run_script("pack", "--base", "deadbeefdeadbeef", "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 2)

    def test_non_repo_root_is_rc2(self):
        _make_repo(self.tmp, dirty=False)
        plain = self.tmp / "plain"
        plain.mkdir()
        proc = _run_script("pack", "--base", "HEAD", "--root", str(plain))
        self.assertEqual(proc.returncode, 2)

    def test_non_repo_cwd_is_rc2(self):
        plain = self.tmp / "plain_cwd"
        plain.mkdir()
        self.assertEqual(_run_script("pack", "--base", "HEAD", cwd=plain).returncode, 2)

    def test_bad_toml_gate_config_degrades_visibly(self):
        base = _make_repo(self.tmp, dirty=False)
        gate = self.tmp / ".commands" / "my-commit-flow" / ".my-commit-flow.toml"
        gate.write_text("red_lines = [unclosed\n", encoding="utf-8")
        proc = _run_script("pack", "--base", base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("解析失败", proc.stdout)  # 坏 TOML 也要可见降级
        self.assertIn("红线预警: 无", proc.stdout)

    def test_pack_after_commit_has_no_suffix(self):
        base = _make_repo(self.tmp, sensitive=False)
        for args in (("add", "-A"), ("commit", "-m", "wip")):
            subprocess.run(["git", *args], cwd=self.tmp, capture_output=True, text=True, check=True)
        proc = _run_script("pack", "--base", base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("== 基线", proc.stdout)  # HEAD != base 时后缀消失
        self.assertIn("new_mod.py", proc.stdout)  # 已提交改动仍在 diff 范围内

    def test_pack_without_base_auto_derives_anchor(self):
        """--base 缺省 = 自动现算闸门锚点并回显(2026-11-19: 与 review.trace 锚点法同哲学)。"""
        _make_repo(self.tmp, dirty=False)
        proc = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("批次锚点(自动现算)", proc.stdout)
        self.assertIn("评审规模: 0 行(闸门实算口径", proc.stdout)  # 干净树 + 锚点==HEAD → 0 行

    def test_pack_without_base_on_unborn_repo_is_rc2(self):
        """零提交仓库裸跑: 锚点探不出 rev(anchor_commit 容忍空串) —— rc=2 用法错, 不猜。"""
        subprocess.run(["git", "init"], cwd=self.tmp, capture_output=True, text=True, check=True)
        proc = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("还没有任何提交", proc.stdout)


class CheckTest(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)
        _make_repo(self.tmp)  # app.py = 3 行 + "password = 'hunter2'"(第 4 行) + "line five"(第 5 行)

    def tearDown(self):
        self._tmpdir.cleanup()

    def _write_findings(self, findings) -> Path:
        fpath = self.tmp / "findings.json"
        fpath.write_text(json.dumps(findings, ensure_ascii=False), encoding="utf-8")
        return fpath

    def _check(self, findings) -> subprocess.CompletedProcess:
        return _run_script("check", "--findings", str(self._write_findings(findings)), "--root", str(self.tmp))

    @staticmethod
    def _finding(**over) -> dict:
        base = {
            "file": "app.py",
            "line": 4,
            "quote": "password = 'hunter2'",
            "severity": "major",
            "claim": "硬编码口令",
            "relevance": "相关",
            "fix": "改配置引用",
        }
        base.update(over)
        return base

    @_real_smoke  # 真子进程冒烟: 引文逐字校验走真 python 子进程(证明进程壳替换后行为一致)
    def test_valid_finding_passes_rc0(self):
        proc = self._check([self._finding()])
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("[PASS]", proc.stdout)
        self.assertIn("通过 1 / 弃 0", proc.stdout)

    def test_fabricated_quote_refuted_rc1(self):
        proc = self._check([self._finding(line=1, quote="no such line exists here")])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("引文不在文件中", proc.stdout)

    def test_window_boundary_drift3_passes_drift4_refutes(self):
        proc = self._check(
            [
                self._finding(line=4, quote="line one", severity="minor"),  # 实际行 1, drift=3 == window
                self._finding(line=5, quote="line two", severity="minor"),  # 实际行 2, drift=3 == window
                self._finding(line=6, quote="line three", severity="minor"),  # 实际行 3, drift=3 == window
                self._finding(line=5, quote="line one", severity="minor"),  # 实际行 1, drift=4 > window
            ]
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout.count("[PASS]"), 3)
        self.assertIn("行号偏移 4", proc.stdout)

    def test_window_parameter_tightens(self):
        fpath = self._write_findings(
            [
                self._finding(line=2, quote="password = 'hunter2'", severity="minor"),  # 实际行 4, drift=2
            ]
        )
        tight = _run_script("check", "--findings", str(fpath), "--root", str(self.tmp), "--window", "1")
        self.assertEqual(tight.returncode, 1)
        self.assertIn("行号偏移 2", tight.stdout)
        loose = _run_script("check", "--findings", str(fpath), "--root", str(self.tmp), "--window", "2")
        self.assertEqual(loose.returncode, 0)

    def test_stdin_findings_utf8(self):
        payload = json.dumps([self._finding()], ensure_ascii=False)
        proc = _run_script("check", "--findings", "-", "--root", str(self.tmp), input=payload)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("[PASS]", proc.stdout)

    def test_snapshot_root_without_git_accepted(self):
        """--root 指向 git archive 快照(无 .git)放行(issue 26-11-06-0711): check 只按 root/file
        读文件逐字比对, 与 git 无关; pack 对同一目录仍拒收(两命令区分, 见 CleanPackTest.test_non_repo_root_is_rc2)。"""
        snap = self.tmp / "snap_no_git"
        snap.mkdir()
        (snap / "mod.py").write_text("alpha line\nbeta line\n", encoding="utf-8")
        fpath = self.tmp / "snap_findings.json"
        fpath.write_text(
            json.dumps([self._finding(file="mod.py", line=2, quote="beta line")], ensure_ascii=False),
            encoding="utf-8",
        )
        proc = _run_script("check", "--findings", str(fpath), "--root", str(snap))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("[PASS]", proc.stdout)
        self.assertIn("通过 1 / 弃 0", proc.stdout)

    def test_root_escape_and_absolute_path_refuted(self):
        outside = self.tmp.parent / "outside_review_test.txt"
        outside.write_text("secret token line\n", encoding="utf-8")
        try:
            proc = self._check(
                [
                    self._finding(file="../outside_review_test.txt", quote="secret token line"),
                    self._finding(file=str(outside), quote="secret token line"),
                ]
            )
        finally:
            outside.unlink(missing_ok=True)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout.count("越出仓库根"), 2)

    def test_non_utf8_file_falls_back_to_bytes(self):
        gbk = self.tmp / "gbk_src.py"
        gbk.write_bytes("ascii anchor\n中文注释\n".encode("gbk"))
        proc = self._check([self._finding(file="gbk_src.py", line=1, quote="ascii anchor")])
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("非 UTF-8", proc.stdout)

    def test_newline_in_fields_cannot_forge_output_lines(self):
        forged = "app.py\n[PASS] #999 forged.py:1 [blocker] 实际行 1"
        proc = self._check([self._finding(file=forged)])
        self.assertEqual(proc.returncode, 1)
        self.assertIn("文件不存在", proc.stdout)
        # 净化后注入文本被压进 REFUTE 原因单行内; 要防的是伪造独立发现行 —— 无任何行以 [PASS] 开头
        self.assertFalse(any(l.startswith("[PASS]") for l in proc.stdout.splitlines()), proc.stdout)

    def test_bad_fields_and_enums_refuted(self):
        cases = [
            self._finding(quote=""),  # 过短引文
            self._finding(severity="mega"),  # severity 非法
            self._finding(relevance="随便"),  # relevance 非法
            {
                k: v
                for k, v in self._finding().items() if k != "fix"
            },  # 缺字段
            self._finding(line="4"),  # line 非 int
            self._finding(line=0),  # line < 1
            self._finding(file=""),  # file 空串
            self._finding(quote=123),  # quote 非字符串
        ]
        proc = self._check(cases)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout.count("[REFUTE]"), len(cases))

    def test_missing_file_refuted(self):
        proc = self._check([self._finding(file="ghost.py")])
        self.assertIn("文件不存在", proc.stdout)

    def test_malformed_input_rc2_and_edge_rc(self):
        bad = self.tmp / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        self.assertEqual(_run_script("check", "--findings", str(bad), "--root", str(self.tmp)).returncode, 2)
        missing = _run_script("check", "--findings", str(self.tmp / "nope.json"), "--root", str(self.tmp))
        self.assertEqual(missing.returncode, 2)
        nonutf8 = self.tmp / "bad_utf8.json"
        nonutf8.write_bytes(b'["\xff\xfe"]')  # 非 UTF-8 字节序列
        self.assertEqual(_run_script("check", "--findings", str(nonutf8), "--root", str(self.tmp)).returncode, 2)
        (self.tmp / "obj.json").write_text('{"a": 1}', encoding="utf-8")  # 顶层非数组
        self.assertEqual(
            _run_script("check", "--findings", str(self.tmp / "obj.json"), "--root", str(self.tmp)).returncode, 2
        )
        self.assertEqual(self._check([]).returncode, 0)  # 空数组 -> 全通过
        proc = self._check(["not a dict"])  # 元素非对象 -> REFUTE rc=1
        self.assertEqual(proc.returncode, 1)
        self.assertIn("不是 JSON 对象", proc.stdout)


CONTENT_SCRIPT = PKG / "scripts" / "review_content.py"


def _load_content():
    spec = importlib.util.spec_from_file_location("review_content_under_test", CONTENT_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_handoff():
    """按路径加载 review_handoff.py(非包): 直调它的纯函数面(去向事实等), 不经子进程。"""
    spec = importlib.util.spec_from_file_location("review_handoff_under_test", HANDOFF_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class BatchBaseHashTest(unittest.TestCase):
    """基哈希(batch_base_hash): 确定性与过滤一致(计划 26-11-08-1240 §03 3.3)。

    「可评路径」判定与提交闸门(check_review_trace)共用 review_content 同一份实现 —— 抽模块的
    目的正是让"记账类/生成物不计行"与"记账类/生成物不影响哈希"不分叉。这里在真临时仓库钉住:
    同一树重复调用同值(含 repo 配置逐颗覆写在场, 抗漂移回归) / 单处可评差异必异值 / 改名按
    删+增展开 / pathspec 逐字精确不重复计入。
    """
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.tmp = Path(self._tmpdir.name)
        self.mod = _load_content()
        self.base = self._init_repo()

    def _git(self, *args: str) -> str:
        proc = subprocess.run(
            ["git", *args], cwd=self.tmp, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        assert proc.returncode == 0, f"git {args}: {proc.stderr}"
        return proc.stdout.strip()

    def _init_repo(self) -> str:
        """基线仓库: app.py 多行可评(HASH_APP_V1); 笔记.py 可评(非 ASCII 路径, 钉 quotepath 面);
        tasks/note.md 记账类; pitfalls/_index.md 落 _index 兜底规则(生成物)。
        ! 可评文件一律 write_bytes 写 LF —— write_text 会按平台翻译成 CRLF, 与 blob(入库归一 LF)
        只差行尾, 正好用来测 --ignore-cr-at-eol(见 test_crlf_only_worktree_noise_does_not_move_hash)。"""
        self._git("init")
        self._git("config", "user.email", "t@example.test")
        self._git("config", "user.name", "t")
        (self.tmp / "app.py").write_bytes(HASH_APP_V1.encode("utf-8"))
        (self.tmp / "笔记.py").write_bytes("第一行\n".encode("utf-8"))
        tasks = self.tmp / "memory-bank" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "note.md").write_text("记账初版\n", encoding="utf-8")
        pitfalls = self.tmp / "memory-bank" / "pitfalls"
        pitfalls.mkdir()
        (pitfalls / "_index.md").write_text("# 索引\n", encoding="utf-8")
        self._git("add", "-A")
        self._git("commit", "-m", "base")
        return self._git("rev-parse", "HEAD")

    def _hash(self) -> str:
        return self.mod.batch_base_hash(self.tmp, self.base)

    def test_deterministic_and_12_hex(self):
        self.assertEqual(self._hash(), self._hash())
        self.assertRegex(self._hash(), r"^[0-9a-f]{12}$")

    def test_golden_value_pins_normalization_format(self):
        """金值锚定(评审 T2 二轮 minor): 闸门/review.pack/本测试共用 batch_base_hash, 无独立金值时
        规范化格式一变, 三处同步漂移仍全绿, 历史「已申报的 基」全部误红且无处定位 —— 固定 fixture
        (已跟踪改动 + 非 ASCII 路径改动 + 未跟踪可评文件, 全部 write_bytes 写 LF)硬编码期望 12hex。
        金值锁规范化格式: 改任何一颗规范化钉子/整形旗标本用例必红, 须显式换金值才能过。
        """
        (self.tmp / "app.py").write_bytes(b"L1\nl2\n\nl4\n")  # 已跟踪改动(基线是 HASH_APP_V1)
        (self.tmp / "笔记.py").write_bytes("第一行\n改一行\n".encode("utf-8"))  # 非 ASCII 路径进 diff
        (self.tmp / "fresh_mod.py").write_bytes(b"U = 1\n")  # 未跟踪可评
        self.assertEqual(self._hash(), "acddd04d541d")

    def test_bookkeeping_and_generated_changes_do_not_move_hash(self):
        h0 = self._hash()
        note = self.tmp / "memory-bank" / "tasks" / "note.md"
        note.write_text(note.read_text(encoding="utf-8") + "补写记账\n", encoding="utf-8")  # 已跟踪记账类
        index = self.tmp / "memory-bank" / "pitfalls" / "_index.md"
        index.write_text("# 索引\n重排\n", encoding="utf-8")  # 已跟踪生成物(_index 兜底规则)
        (self.tmp / "memory-bank" / "tasks" / "fresh.md").write_text("新记账\n", encoding="utf-8")  # 未跟踪记账类
        self.assertEqual(self._hash(), h0)

    def test_reviewable_tracked_change_moves_hash(self):
        h0 = self._hash()
        (self.tmp / "app.py").write_text("A = 1\nA = 2\n", encoding="utf-8")
        self.assertNotEqual(self._hash(), h0)

    def test_new_untracked_reviewable_file_moves_hash(self):
        h0 = self._hash()
        (self.tmp / "new_mod.py").write_text("B = 1\n", encoding="utf-8")
        h1 = self._hash()
        self.assertNotEqual(h1, h0)
        (self.tmp / "another.py").write_text("C = 1\n", encoding="utf-8")
        self.assertNotEqual(self._hash(), h1)

    def test_untracked_order_does_not_matter(self):
        """两个未跟踪文件创建顺序相反, 哈希必须相同(规范文本按 path 排序, 不依赖目录序)。"""
        (self.tmp / "b_mod.py").write_text("B = 1\n", encoding="utf-8")
        (self.tmp / "a_mod.py").write_text("A = 1\n", encoding="utf-8")
        h_b_first = self._hash()
        (self.tmp / "a_mod.py").unlink()
        (self.tmp / "b_mod.py").unlink()
        (self.tmp / "a_mod.py").write_text("A = 1\n", encoding="utf-8")
        (self.tmp / "b_mod.py").write_text("B = 1\n", encoding="utf-8")
        self.assertEqual(self._hash(), h_b_first)

    def test_rename_diff_expands_to_delete_plus_add(self):
        """工作树改名必须按「删+增」展开进基哈希(--no-renames 口径, 评审二轮 minor)。

        改名与删+增展开的等价树是同一对 tree 对象 —— 纯哈希相等分不出两种表述, 钉的是文本形态
        本身: name-only 列旧+新两个路径(不是只列新路径), diff 文本含旧路径整段删除与新路径整段
        新增、不出现 rename 段。将来丢 --no-renames(name-only 或 diff 任一处)本用例变红。
        """
        h0 = self._hash()
        self._git("mv", "app.py", "renamed_app.py")
        self.assertNotEqual(self._hash(), h0)  # 改名动了可评内容, 哈希必动
        paths = self.mod._reviewable_tracked_paths(self.tmp, self.base)
        self.assertEqual(paths, [b"app.py", b"renamed_app.py"])  # 删+增两条路径
        text = self.mod._tracked_diff(self.tmp, self.base, paths)
        self.assertIn(b"-l1\n", text)  # 旧路径整段删除(不是 rename 配对的精简 hunk)
        self.assertIn(b"+l1\n", text)  # 新路径整段新增(同内容搬运)
        self.assertNotIn(b"rename from", text)
        self.assertNotIn(b"similarity index", text)

    def test_crlf_only_worktree_noise_does_not_move_hash(self):
        """工作树与 blob 只差行尾 CR 不算可评改动(评审二轮 major 的衍生面)。

        env 隔离把 core.autocrlf 掐成默认(不归一), CRLF 工作树对 LF blob 会被误报成整文件改动
        —— --ignore-cr-at-eol 在检测与 hunk 两侧压掉: 工作树 CRLF<->LF 互转, 哈希都必须不动。
        """
        h_crlf = self._hash()  # setUp 基线里 笔记.py 的 blob 是 LF
        (self.tmp / "笔记.py").write_bytes("第一行\r\n".encode("utf-8"))  # 工作树转 CRLF: 纯行尾噪音
        self.assertEqual(self._hash(), h_crlf)
        (self.tmp / "笔记.py").write_bytes("第一行\n".encode("utf-8"))  # 转回 LF: 同样不算改动
        self.assertEqual(self._hash(), h_crlf)
        (self.tmp / "笔记.py").write_bytes("第一行\n真内容变了\n".encode("utf-8"))  # 真内容变更照常动哈希
        self.assertNotEqual(self._hash(), h_crlf)

    def test_pathspec_literal_no_glob_duplication(self):
        """pathspec 逐字精确(评审二轮 nit): 文件名里的 [ ] * 不作通配符 —— f[1].txt 只匹配字面名,
        f1.txt 的 diff 段不因 glob 误匹配跨块重复计入(强制小预算分块后, 无 :(literal) 时
        f[1].txt 所在块会把 f1.txt 的段再吐一遍)。"""
        (self.tmp / "f[1].txt").write_bytes(b"bracket\n")
        (self.tmp / "f1.txt").write_bytes(b"plain\n")
        self._git("add", "-A")
        self._git("commit", "-m", "two files")
        base2 = self._git("rev-parse", "HEAD")
        (self.tmp / "f[1].txt").write_bytes(b"bracket changed\n")
        (self.tmp / "f1.txt").write_bytes(b"plain changed\n")
        paths = self.mod._reviewable_tracked_paths(self.tmp, base2)
        self.assertEqual(sorted(paths), [b"f1.txt", b"f[1].txt"])
        budget = self.mod.PATHSPEC_CHAR_BUDGET
        self.mod.PATHSPEC_CHAR_BUDGET = 20  # 强制分块: 两个 pathspec 各占一块(glob 重复才可能跨块发生)
        try:
            text = self.mod._tracked_diff(self.tmp, base2, paths)
        finally:
            self.mod.PATHSPEC_CHAR_BUDGET = budget
        self.assertEqual(text.count(b"diff --git"), 2, "glob 误匹配会把同一文件的 diff 段重复计入")
        self.assertIn(b"+bracket changed\n", text)
        self.assertIn(b"+plain changed\n", text)

    def test_hash_stable_under_config_overrides(self):
        """抗配置漂移回归(评审二轮 major): repo 配置(.git/config)逐颗覆写, 基哈希必须不变。

        env 层掐断 system/global, -c 逐键压过 repo —— 漏一颗钉子这里就红。fixture 让每颗钉子
        「漏了就真的会漂」: 两处分离改动(context/interHunk 敏感) + 空行上下文(suppressBlankEmpty
        敏感) + 非 ASCII 路径(quotepath 敏感) + 未跟踪可评文件(excludesFile 敏感) + 排序文件
        (orderFile 敏感) + 属性文件与大文件阈值(attributesFile/bigFileThreshold 敏感)。
        algorithm/indentHeuristic/renames 靠旗标钉本身, 当前无独立回归用例可证其敏感性
        (改名用例整文件删增对算法选择不敏感, 哈希断言用例不覆盖分档)。
        """
        (self.tmp / "app.py").write_bytes("L1\nl2\n\nl4\nl5\nl6\nl7\nl8\nl9\nl10\nL11\nl12\nl13\nl14\n".encode("utf-8"))
        (self.tmp / "笔记.py").write_bytes("第一行\n改过\n".encode("utf-8"))
        (self.tmp / "extra_mod.py").write_bytes(b"U = 1\n")  # 未跟踪可评
        order_path = self.tmp / "diff-order.txt"
        order_path.write_bytes("笔记.py\napp.py\n".encode("utf-8"))  # 逆序: 若被应用会重排 diff 段
        ignore_path = self.tmp / "extra-ignore.txt"
        ignore_path.write_bytes(b"*.py\n")  # 若被应用会隐藏未跟踪 .py
        attr_path = self.tmp / "diff-attr.txt"
        attr_path.write_bytes(b"*.py -diff\n")  # 若被应用会把 app.py 的 hunk 段压成 Binary files 行
        h_stable = self._hash()
        for key, value in (
            ("diff.context", "1"),
            ("diff.mnemonicPrefix", "true"),
            ("diff.srcPrefix", "X/"),
            ("diff.dstPrefix", "Y/"),
            ("color.ui", "always"),
            ("diff.algorithm", "histogram"),
            ("diff.indentHeuristic", "false"),
            ("diff.noprefix", "true"),
            ("diff.interHunkContext", "3"),
            ("diff.suppressBlankEmpty", "true"),
            ("diff.renames", "true"),
            ("diff.orderFile", order_path.as_posix()),
            ("core.quotepath", "true"),
            ("core.excludesFile", ignore_path.as_posix()),
            ("core.attributesFile", attr_path.as_posix()),
            ("core.bigFileThreshold", "1"),
            ("diff.external", "echo hijacked"),
        ):
            self._git("config", key, value)
            try:
                self.assertEqual(self._hash(), h_stable, f"repo 配置 {key}={value} 漂移了基哈希(漏钉子)")
            finally:
                self._git("config", "--unset", key)

    def test_pack_prints_hash_from_shared_impl(self):
        """pack 的「基哈希:」行必须与共享实现同值(输出行不做第二套计算)。"""
        (self.tmp / "app.py").write_text("A = 1\nA = 2\n", encoding="utf-8")
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        line = _line_of(proc.stdout, "基哈希: ")
        self.assertRegex(line, r"^基哈希: [0-9a-f]{12}$")
        self.assertEqual(line, f"基哈希: {self._hash()}")


class SensitiveSurfaceTest(unittest.TestCase):
    """敏感面收窄(计划 26-12-13-1355 D11): 路径分类写死 + 三路输入只对代码或配置路径生效 + 词表单一来源。

    扫描单点 review_content.sensitive_batch 在真临时仓库里钉住(函数面); pack / 闸门 / 派遣单三处接线
    另由 PackTest / TraceGateTest / ReviewDispatchTest 端到端覆盖。
    """
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_content()

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.tmp = Path(self._tmpdir.name)
        self.base = self._init_repo()

    def _git(self, *args: str) -> str:
        proc = subprocess.run(
            ["git", *args], cwd=self.tmp, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        assert proc.returncode == 0, f"git {args}: {proc.stderr}"
        return proc.stdout

    def _init_repo(self) -> str:
        """基线: legacy.py 自带一行旧 token(本批不动它 —— 「已跟踪只看新增行」的反例), plain.py 待改名。"""
        self._git("init")
        self._git("config", "user.email", "t@example.test")
        self._git("config", "user.name", "t")
        (self.tmp / "legacy.py").write_text("token = 'old'\n", encoding="utf-8")
        (self.tmp / "plain.py").write_text("token = 'kept'\n", encoding="utf-8")
        self._git("add", "-A")
        self._git("commit", "-m", "base")
        return self._git("rev-parse", "HEAD").strip()

    def _tracked(self) -> list[str]:
        out = self._git("-c", "core.quotepath=off", "diff", "--name-only", "--no-renames", self.base)
        return [p for p in out.splitlines() if p.strip()]

    def _untracked(self) -> list[str]:
        out = self._git("-c", "core.quotepath=off", "ls-files", "--others", "--exclude-standard")
        return [p for p in out.splitlines() if p.strip()]

    def _write(self, rel: str, text: str) -> None:
        path = self.tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def _scan(self) -> list[tuple[str, int]]:
        return self.mod.sensitive_batch(self.tmp, self._tracked(), self._untracked(), self.base)

    def test_code_or_config_by_extension_filename_and_dir(self):
        ok = self.mod.is_code_or_config
        for path in (
            "a.py SRC/UPPER.PY src/x.js web/app.mjs s.ts x.tsx ui.css v.html run.sh x.ps1 build.bat q.sql "
            "m.cpp k/k.hpp r.rs g.go A.java c.toml w.yml d.json x.ini x.cfg x.conf x.env x.xml "
            "Dockerfile docker/Dockerfile.dev Makefile .env .env.example .gitignore "
            "tests/unit/fixtures/cfg.json"  # tests/ 夹具数据按扩展名算配置, 不设特例
        ).split():
            self.assertTrue(ok(path), f"{path} 应算代码或配置")
        for path in (
            "README.md notes.txt img.png v.svg data.jsonl x.tsv LICENSE a.py.bak state.json.bak dir.py/file "
            "docs/auth.py docs/x.yml .review-cache/findings/abc/r1/inbox/findings-x.py "
            "memory-bank/plans/26-12-13-1355-plan-x.html memory-bank/pitfalls/_data/kb/x.yaml "
            "memory-bank/tasks/x.json memory-bank/issues/token.py"  # 文档与记账目录: 扩展名对也不算
        ).split():
            self.assertFalse(ok(path), f"{path} 不该算代码或配置")

    def test_secret_store_extensions_and_path_word_scope(self):
        """2026-12-13 评审交回 major: 路径词路由不再被扩展名清单整体短路。

        - 密钥库/数据库扩展名(pem/key/p12/pfx/jks/keystore/kdbx/db/sqlite)进 is_code_or_config;
        - 其余扩展名只要路径带标记词且非图片媒体仍判敏感(token.dat / auth.bin / secrets.yaml.bak /
          passwords.csv / auth.log), 图片媒体(token.png / logo/token.mp4)与记目录(docs/memory-bank)不判。
        - F1 minor: 文档归档扩展名(pdf/xlsx/zip 等)不属媒体, 带标记词仍判敏感, 堵 0 行静默窗。
        """
        ok = self.mod.is_code_or_config
        for path in (
            "credentials.db token.sqlite cert.pem server.key wallet.p12 trust.jks vault.kdbx key/vault.keystore"
        ).split():
            self.assertTrue(ok(path), f"{path} 密钥库扩展名应算代码或配置")
        scope = self.mod._sensitive_path_word_scope
        for path in ("credentials.db", "token.dat", "auth.bin", "secrets.yaml.bak", "passwords.csv", "auth.log"):
            self.assertTrue(scope(path), f"{path} 路径带标记词且非媒体, 应进路径词作用域")
        for path in ("token.png", "assets/auth-logo.svg", "demo/token.mp4", "说明/secret.png"):
            self.assertFalse(scope(path), f"{path} 图片/媒体素材不进路径词作用域")
        # F1 minor: 文档/归档扩展名已从 MEDIA_EXTENSIONS 移出, 带标记词照样进路径词作用域
        for path in ("说明/secret.pdf", "reports/passwords.xlsx", "backup/secrets.zip"):
            self.assertTrue(scope(path), f"{path} 文档归档带标记词应进路径词作用域(堵 0 行静默窗)")
        for path in ("docs/auth.py", "memory-bank/issues/token.json", ".review-cache/secret/token.py"):
            self.assertFalse(scope(path), f"{path} 排除目录不进路径词作用域")

    def test_binary_and_text_marker_files_hit_path_word_route(self):
        """评审交回 major 端到端(函数面): 0 行二进制与文本形态凭据库, 路径词这一路都命中(行号 0)。

        二进制内容含 NUL, untracked_batch 实算 0 行; 旧逻辑判不敏感 -> 闸门走静默窗。这里钉
        sensitive_batch 把它们报成 (路径, 0), 与行号命中分开。
        """
        (self.tmp / "credentials.db").write_bytes(b"\x00\x01\x02\xff\x00" * 32)
        (self.tmp / "secrets.yaml.bak").write_text("host: localhost\n", encoding="utf-8")
        (self.tmp / "passwords.csv").write_text("user,hash\na,b\n", encoding="utf-8")
        (self.tmp / "auth.bin").write_bytes(b"\x00secret\x00")
        self.assertEqual(
            self._scan(),
            [
                ("auth.bin", 0),
                ("credentials.db", 0),
                ("passwords.csv", 0),
                ("secrets.yaml.bak", 0),
            ],
        )

    def test_keystore_only_extensions_hit_without_marker_and_db_stays_narrow(self):
        """2026-12-13 评审交回 minor: 专用密钥库扩展名无标记词也直接命中(server.kdbx / vault.p12);
        通用 db/sqlite/key 无标记词不命中(data.db / cache.sqlite / server.key), 守 D11 收窄成果。"""
        (self.tmp / "server.kdbx").write_bytes(b"\x00\x01\x02\xff" * 8)
        (self.tmp / "vault.p12").write_bytes(b"\x00\x01\x02\xff" * 8)
        (self.tmp / "data.db").write_bytes(b"\x00\x01\x02\xff" * 8)
        (self.tmp / "cache.sqlite").write_bytes(b"\x00\x01\x02\xff" * 8)
        (self.tmp / "server.key").write_text("-----BEGIN PRIVATE KEY-----\n", encoding="utf-8")
        self.assertEqual(
            self._scan(),
            [("server.kdbx", 0), ("vault.p12", 0)],
        )

    def test_added_lines_robust_against_diff_config_noise(self):
        """评审交回 minor: 用户仓库 diff 配置干扰(noprefix/dstPrefix/mnemonicPrefix/color)下,
        added_lines 仍认 `+++ b/` 头、仍报新增行关键词 —— 旧实现只钉 quotepath 会三路静默失效。"""
        for key, value in (
            ("diff.noprefix", "true"),
            ("diff.dstPrefix", "x/"),
            ("diff.mnemonicPrefix", "true"),
            ("color.diff", "always"),
        ):
            self._git("config", key, value)
        self._write("legacy.py", "token = 'old'\npassword = 'p'\n")  # legacy.py 是基线已跟踪文件
        self.assertEqual(self.mod.added_lines(self.tmp, self.base), {"legacy.py": [(2, "password = 'p'")]})
        self.assertEqual(self._scan(), [("legacy.py", 2)])

    def test_untracked_utf16_and_nul_text_decoded(self):
        """评审交回 minor: 未跟踪 UTF-16/UTF-8 BOM 与无 BOM 含 NUL 文本扫得到关键词 —— 旧实现只按
        UTF-8 解码, 关键词读不出且被当二进制计 0 行, 无 trailer 静默放行。三条 BOM 快路径
        (FF FE / FE FF / EF BB BF)各钉一条, 另留无 BOM 的 NUL 分布分支。"""
        # UTF-16LE 带 BOM(FF FE, PowerShell 5.1 Out-File 默认), 路径无标记词, 靠全文关键词这一路
        (self.tmp / "settings.ini").write_bytes(b"\xff\xfe" + "user = admin\npassword = hunter2\n".encode("utf-16-le"))
        # UTF-16BE 带 BOM(FE FF)
        (self.tmp / "conf.cfg").write_bytes(b"\xfe\xff" + "n = 1\ntoken = abc\n".encode("utf-16-be"))
        # UTF-8 带 BOM(EF BB BF)
        (self.tmp / "ubom.py").write_bytes(b"\xef\xbb\xbf" + "x = 1\nsecret = 's'\n".encode("utf-8"))
        # 无 BOM UTF-16LE / BE: 走 NUL 分布分支(奇数位/偶数位为 0)
        (self.tmp / "nole.ini").write_bytes("v = 1\npasswd = p\n".encode("utf-16-le"))
        (self.tmp / "nobe.cfg").write_bytes("v = 1\ncredential = c\n".encode("utf-16-be"))
        self.assertEqual(
            self._scan(),
            [
                ("conf.cfg", 2),
                ("nobe.cfg", 2),
                ("nole.ini", 2),
                ("settings.ini", 2),
                ("ubom.py", 2),
            ],
        )

    def test_path_markers_single_source_without_state(self):
        self.assertNotIn("state", self.mod.SENSITIVE_PATH_MARKERS, "D11: state 已不是路径词")
        # 闸门转出的是 review_content 的同一个对象(不是值相等的抄本): 改词表只改一处
        self.assertIs(_load_trace().SENSITIVE_PATH_MARKERS, sys.modules["review_content"].SENSITIVE_PATH_MARKERS)
        # 包内再无第二份字面量定义(手抄回来就红): 只认定义处 review_content.py(比对前去掉空白, 不受排版影响)
        needle = '"credential","auth","token"'
        holders = [
            p.name for p in CONTENT_SCRIPT.parent.glob("*.py")
            if p.name != Path(__file__).name and needle in "".join(p.read_text(encoding="utf-8").split())
        ]
        self.assertEqual(holders, ["review_content.py"])

    def test_scan_only_code_or_config_paths(self):
        self._write("app.py", "x = 1\npassword = 'p'\n")  # 已跟踪代码: 新增行命中, 行号是新文件里的行号
        self._write("notes.md", "password = 'doc'\n")  # 文档不扫
        self._write("AUTH_store.py", "AUTH_MODE = 'on'\npassword = 'x'\n")  # 路径词大小写不敏感; 与行命中并报
        self._write("state_store.py", "n = 1\n")  # state 不再是路径词
        self._write("docs/auth.md", "token = 'x'\n")
        self._write("memory-bank/pitfalls/token_flow.html", "password = 'x'\n")
        self._write("legacy.py", "token = 'old'\nn = 2\n")  # 旧 token 行不是新增行
        self._write("fresh.py", "a\nb\nTOKEN = 'x'\n")  # 未跟踪代码: 看全文
        self._write("readme.md", "password = 'x'\n")  # 未跟踪文档不扫
        self._write("memory-bank/issues/token.json", '{"password": "x"}\n')
        self.assertEqual(self._scan(), [("AUTH_store.py", 0), ("AUTH_store.py", 2), ("app.py", 2), ("fresh.py", 3)])

    def test_unchanged_keyword_lines_and_renames_do_not_report(self):
        # 删掉旧关键词行、给别的文件加一行普通代码: 新增行里没有关键词, 整批不该判敏感
        self._write("legacy.py", "n = 1\n")
        self._write("app.py", "x = 1\n")
        self._git("mv", "plain.py", "moved.py")  # 内容原样搬家(里面有一行旧 token): rename 检测不把它算成整份新增
        self.assertEqual(self._scan(), [])

    def test_added_line_looking_like_diff_header_keeps_attribution(self):
        # hunk 内以 +++ b/ 开头的内容行(diff 里是 ++++ b/...)不得被当成文件头: 后面的新增行仍归本文件, 行号连续
        self._write("legacy.py", "x = 1\n+++ b/decoy.py\npassword = 'p'\n")
        self.assertEqual(self._scan(), [("legacy.py", 3)])

    def test_untracked_scan_truncates_and_skips_unreadable_via_note(self):
        limit = self.mod.SENSITIVE_SCAN_BYTE_LIMIT
        filler = b"x = 1\n" * (limit // 6 + 1)  # 略超上限; 关键词放在上限之外 -> 只扫前段, 不命中
        (self.tmp / "big.py").write_bytes(filler + b"password = 'late'\n")
        notes: list[str] = []
        self.assertEqual(self.mod.sensitive_batch(self.tmp, [], ["big.py"], self.base, note=notes.append), [])
        self.assertEqual(len(notes), 1)
        self.assertIn("敏感面扫描截断", notes[0])
        self.assertEqual(self.mod.sensitive_batch(self.tmp, [], ["big.py"], self.base), [])  # 不给回调: 静默不抛
        (self.tmp / "dir.py").mkdir()  # 不可读(是目录): 按空结果, 经 note 可见
        notes.clear()
        self.assertEqual(self.mod.sensitive_batch(self.tmp, [], ["dir.py"], self.base, note=notes.append), [])
        self.assertEqual(len(notes), 1)
        self.assertIn("文件不可读", notes[0])


class DispatchFacesTest(unittest.TestCase):
    """固定表(计划 26-12-13-1355 D3): 行数与敏感面只决定派几个、派哪些面, 超限不拆批; 阈值单点。"""
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_content()

    def test_table_covers_four_combinations(self):
        faces = self.mod.dispatch_faces
        self.assertEqual(faces(0, False), ("正确性", ))  # 400 行以内且不敏感 -> 1 个
        self.assertEqual(faces(400, False), ("正确性", ))
        self.assertEqual(faces(401, False), ("正确性", "测试缺口"))  # 只是超行数 -> 正确性 + 测试缺口
        self.assertEqual(faces(12, True), ("正确性", "安全"))  # 只是敏感 -> 正确性 + 安全
        self.assertEqual(faces(400, True), ("正确性", "安全"))
        self.assertEqual(faces(401, True), ("正确性", "安全", "测试缺口"))  # 两者都中 -> 3 个

    def test_threshold_shared_with_pack_and_gate(self):
        limit = self.mod.TIER_LINE_LIMIT
        self.assertEqual(limit, 400)
        self.assertEqual(_load_trace().CEILING, limit)  # 闸门不抄字面量, 与 pack 分档固定表同引一个值
        self.assertEqual(len(self.mod.dispatch_faces(limit, False)), 1)  # 边界落在同一个数上
        self.assertEqual(len(self.mod.dispatch_faces(limit + 1, False)), 2)


class AfterFixResolveTest(unittest.TestCase):
    """修复后的去向判定(review_content.resolve_after_fix, 计划 26-12-13-1355 D6): 纯函数, 不读盘。

    四种情形以已收轮数分两段: 首轮后(轮数 1)可自查闭合 / 复评一轮; 复评后(轮数 >= 2)直接收批 / 再核一轮。
    钉边界: 恰好 100 行放行、101 行复评; 轮数 1 与 2 落在不同段; 复评后不再看行数。
    """
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_content()

    def _resolve(self, rounds: int, fixed_lines: int | None, blocker_fixed: bool, limit: int = 100, **kw):
        return self.mod.resolve_after_fix(rounds, fixed_lines, blocker_fixed, limit, **kw)

    def test_first_round_small_fix_without_blocker_selfchecks(self):
        """已收 1 轮、累计修复不超过上限、没修 blocker -> 可自查闭合(trailer 带 `· 自查 <累计修复> 行`)。"""
        dest, reason = self._resolve(1, 0, False)
        self.assertEqual(dest, self.mod.DEST_SELFCHECK)
        self.assertEqual(reason, "累计修复 0 行 ≤ 上限 100 行且未修 blocker")
        self.assertEqual(self._resolve(1, 1, False)[0], self.mod.DEST_SELFCHECK)
        self.assertEqual(self._resolve(1, 99, False)[0], self.mod.DEST_SELFCHECK)

    def test_line_limit_boundary_100_ok_101_rereviews(self):
        """上限边界: 恰好 100 行仍可自查, 101 行复评 —— 边界差一行不能模糊, 原因里报出实数。"""
        dest, reason = self._resolve(1, 100, False)
        self.assertEqual(dest, self.mod.DEST_SELFCHECK)
        self.assertIn("100 行 ≤ 上限 100 行", reason)
        dest, reason = self._resolve(1, 101, False)
        self.assertEqual(dest, self.mod.DEST_REREVIEW)
        self.assertIn("累计修复 101 行 > 上限 100 行", reason)
        self.assertNotIn("blocker", reason)  # 没修 blocker 就不提它

    def test_first_round_blocker_fix_rereviews_whatever_the_lines(self):
        """已收 1 轮、修了 blocker -> 复评一轮: 行数再小也不能自查(修了 blocker 必须再评一轮)。"""
        for lines in (0, 1, 100):
            dest, reason = self._resolve(1, lines, True)
            self.assertEqual(dest, self.mod.DEST_REREVIEW, lines)
            self.assertIn("最新一轮修了 blocker", reason)
        # 两个扳机同时命中: 原因逐条都给, 不互相吞掉
        dest, reason = self._resolve(1, 120, True)
        self.assertEqual(dest, self.mod.DEST_REREVIEW)
        self.assertIn("累计修复 120 行 > 上限 100 行", reason)
        self.assertIn("最新一轮修了 blocker", reason)

    def test_snapshot_blocked_or_undeterminable_rereviews_after_first_round(self):
        """首轮后快照层面不能自查的两种: 增量不可判定按不能自查处理(不猜); 与行数无关的否决(触红线)由
        blocked 传入, 行数再小也不能自查。"""
        dest, reason = self._resolve(1, None, False)
        self.assertEqual(dest, self.mod.DEST_REREVIEW)
        self.assertEqual(reason, "累计修复行数不可判定")
        dest, reason = self._resolve(1, 3, False, blocked="本批触红线: config.yml")
        self.assertEqual(dest, self.mod.DEST_REREVIEW)
        self.assertEqual(reason, "本批触红线: config.yml")
        self.assertNotIn("上限", reason)  # 行数合规, 原因里不栽赃给行数

    def test_after_rereview_closes_unless_blocker_fixed_again(self):
        """已收 2 轮: 没再修 blocker -> 直接收批(trailer 不带自查字段), 行数再大也不复评(复评后的修复
        不设上限); 又修了 blocker -> 再核一轮, 行数再小也不放行。"""
        for lines in (0, 100, 101, 500, None):
            dest, reason = self._resolve(2, lines, False)
            self.assertEqual(dest, self.mod.DEST_CLOSE, lines)
            self.assertEqual(reason, "复评后未再修 blocker")
        for lines in (0, 5, 500):
            dest, reason = self._resolve(2, lines, True)
            self.assertEqual(dest, self.mod.DEST_REREVIEW, lines)
            self.assertEqual(reason, "复评后又修了 blocker")
        # 轮数 3 及以上同段(再核一轮之后仍然只看 blocker)
        self.assertEqual(self._resolve(3, 900, False)[0], self.mod.DEST_CLOSE)
        self.assertEqual(self._resolve(3, 0, True)[0], self.mod.DEST_REREVIEW)

    def test_blocked_is_ignored_after_rereview(self):
        """复评后不走自查: 快照层面的否决(触红线等)与行数一样不再参与, 只看有没有再修 blocker。"""
        dest, _reason = self._resolve(2, 500, False, blocked="本批触红线: config.yml")
        self.assertEqual(dest, self.mod.DEST_CLOSE)

    def test_rounds_one_and_two_fall_in_different_segments(self):
        """同一组(行数, blocker)在轮数 1 与 2 上的结论: 超线在首轮后是复评、复评后是收批; 修 blocker
        在两段都是复评。"""
        self.assertEqual(self._resolve(1, 101, False)[0], self.mod.DEST_REREVIEW)
        self.assertEqual(self._resolve(2, 101, False)[0], self.mod.DEST_CLOSE)
        self.assertEqual(self._resolve(1, 101, True)[0], self.mod.DEST_REREVIEW)
        self.assertEqual(self._resolve(2, 101, True)[0], self.mod.DEST_REREVIEW)
        # 行数合规且没修 blocker 在两段都不再派评审, 区别只在 trailer 带不带自查字段
        self.assertEqual(self._resolve(1, 5, False)[0], self.mod.DEST_SELFCHECK)
        self.assertEqual(self._resolve(2, 5, False)[0], self.mod.DEST_CLOSE)

    def test_limit_is_an_input_not_a_constant(self):
        """上限由调用方传入(pack 传 review_snapshot.SELFCHECK_LINE_LIMIT): 换一个上限, 边界跟着走。"""
        self.assertEqual(self._resolve(1, 7, False, limit=7)[0], self.mod.DEST_SELFCHECK)
        self.assertEqual(self._resolve(1, 8, False, limit=7)[0], self.mod.DEST_REREVIEW)
        self.assertEqual(self._resolve(1, 0, False, limit=0)[0], self.mod.DEST_SELFCHECK)

    def test_zero_rounds_is_rejected_not_decided(self):
        """未收轮 fail-closed 的另一半: 事实函数在未收时给的轮数是 0, 这里必须拒绝而不是落成某个去向
        (落成 selfcheck 会让没评过的批「自查闭合」; 落成 rereview / close 同样是没有依据的结论)。"""
        for rounds in (0, -1):
            with self.subTest(rounds=rounds), self.assertRaises(ValueError):
                self._resolve(rounds, 5, False)
        with self.assertRaises(ValueError):
            self._resolve(1, -1, False)
        with self.assertRaises(ValueError):
            self._resolve(1, 5, False, limit=-1)

    def test_size_rule_forces_rereview_when_batch_grew_past_limit(self):
        """尺寸规则(26-12-25-0949 方案 D): 开轮时 ≤400 行合法派 1 面, 现算批涨过 400 —— 无论处在修复
        循环哪一段一律补派一轮复评, 需求面数按现算固定表; 覆盖已够或批 ≤400 不触发, 边界与开轮固定表
        同一侧(400 不触发, 401 触发)。"""
        dest, reason = self._resolve(1, 5, False, total_lines=500, max_dispatch=1)
        self.assertEqual(dest, self.mod.DEST_REREVIEW)
        self.assertIn("批现算 500 行 > 上限 400", reason)
        self.assertIn("最多派 1 面", reason)
        self.assertIn("尺寸驱动补派", reason)
        self.assertEqual(self._resolve(1, 5, False, total_lines=500, max_dispatch=2)[0], self.mod.DEST_SELFCHECK)
        self.assertEqual(self._resolve(1, 5, False, total_lines=400, max_dispatch=1)[0], self.mod.DEST_SELFCHECK)
        self.assertEqual(self._resolve(1, 5, False, total_lines=401, max_dispatch=1)[0], self.mod.DEST_REREVIEW)

    def test_size_rule_overrides_close_after_rereview(self):
        """尾部长大是旧口径的死锁点(26-12-25-0949): 复评后按封顶判 close 直接放行, 闸门按提交时行数要
        派发 ≥2 —— 尺寸规则在这一段同样生效, 把去向改判复评补派; 与 blocker 同命中时尺寸规则先行。"""
        dest, reason = self._resolve(2, 10, False, total_lines=800, max_dispatch=1)
        self.assertEqual(dest, self.mod.DEST_REREVIEW)
        self.assertIn("尺寸驱动补派", reason)
        dest, reason = self._resolve(2, 10, True, total_lines=800, max_dispatch=1)
        self.assertEqual(dest, self.mod.DEST_REREVIEW)
        self.assertIn("尺寸驱动补派", reason)

    def test_size_rule_demand_follows_fixed_table(self):
        """需求面数与开轮固定表同源(dispatch_faces 单点): >400 不敏感 2 面, >400 且敏感 3 面 ——
        max 派发差一面都算不足。"""
        self.assertEqual(
            self._resolve(1, 5, False, total_lines=800, sensitive=True, max_dispatch=2)[0], self.mod.DEST_REREVIEW
        )
        self.assertEqual(
            self._resolve(1, 5, False, total_lines=800, sensitive=True, max_dispatch=3)[0], self.mod.DEST_SELFCHECK
        )

    def test_size_rule_inputs_must_come_in_pairs(self):
        """total_lines 与 max_dispatch 成对给(poka-yoke): 只给一个、负行数、覆盖 <1 都是接线错误,
        直接 ValueError 不猜。"""
        with self.assertRaises(ValueError):
            self._resolve(1, 5, False, total_lines=500)
        with self.assertRaises(ValueError):
            self._resolve(1, 5, False, max_dispatch=2)
        with self.assertRaises(ValueError):
            self._resolve(1, 5, False, total_lines=-1, max_dispatch=1)
        with self.assertRaises(ValueError):
            self._resolve(1, 5, False, total_lines=500, max_dispatch=0)

    def test_destination_and_state_constants(self):
        """去向三种取值 / 事实状态四种: pack 去向行按它们分支, 改名即红。"""
        self.assertEqual(
            (self.mod.DEST_SELFCHECK, self.mod.DEST_REREVIEW, self.mod.DEST_CLOSE),
            ("selfcheck", "rereview", "close"),
        )
        self.assertEqual(
            (self.mod.FACTS_COLLECTED, self.mod.FACTS_OPEN, self.mod.FACTS_NONE, self.mod.FACTS_UNREADABLE),
            ("collected", "open", "none", "unreadable"),
        )
        # review_handoff 用的是 review_content 的同一份常量(import 而不是同值抄本): 它要 import 回 handoff 会成环,
        # 两边各写一份字面量迟早漂移
        handoff_source = HANDOFF_SCRIPT.read_text(encoding="utf-8")
        self.assertRegex(handoff_source, r"from review_content import \([^)]*\bFACTS_COLLECTED\b")
        self.assertNotIn('FACTS_COLLECTED = "', handoff_source)


class MaxDispatchRunsTest(unittest.TestCase):
    """max_dispatch_runs(review_handoff, 26-12-25-0949 方案 D): 各非 void 轮派发最大值, trailer 与去向判定共用。"""
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_handoff()

    def test_max_over_live_rounds(self):
        runs = {"r1": {"派发": 1}, "r2": {"派发": 3}, "r3": {"派发": 9, "void": True}}
        self.assertEqual(self.mod.max_dispatch_runs(runs), 3)  # void 轮不顶数
        self.assertEqual(self.mod.max_dispatch_runs({"r1": {"派发": 2}, "r2": {"派发": 2}}), 2)

    def test_faces_fallback_floor_and_none(self):
        self.assertEqual(self.mod.max_dispatch_runs({"r1": {"faces": ["正确性", "安全"]}}), 2)  # 缺 派发 退 faces 长度
        self.assertEqual(self.mod.max_dispatch_runs({"r1": {}}), 1)  # 都缺退 1
        self.assertIsNone(self.mod.max_dispatch_runs({}))
        self.assertIsNone(self.mod.max_dispatch_runs({"r1": {"void": True}}))  # 只有作废轮


TRACE_SCRIPT = PKG / "scripts" / "check_review_trace.py"


class SnapshotTest(unittest.TestCase):
    """修复循环增量快照(review_snapshot.py, 计划 26-11-29-0135)。

    fixture 用 with_gate=False(无红线清单)隔离增量判据 —— 默认 fixture 的 config.yml 是红线,
    会让「自查通道: 允许」路径永远不可达; 红线否决单独一例。
    钉面: 首轮无上轮快照 -> 不适用; 修复增量按首轮评审树累计(单调, 补小行洗不白大修);
    超 100 行/批级红线 -> 关闭(阈值 30 提到 100、批级敏感面不再否决自查: 计划 26-12-13-1355 D6,
    敏感面照记进快照); 缓存损坏 fail-closed 且本批基线永久失效到换锚点; 换锚点回首轮;
    缓存不计入评审内容。
    """
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)
        self.base = _make_repo(self.tmp, with_gate=False, sensitive=False)

    def tearDown(self):
        self._tmpdir.cleanup()

    def _pack(self) -> str:
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def _snapshot(self) -> dict:
        path = self.tmp / ".review-cache" / "snapshot.json"
        self.assertTrue(path.exists(), "pack 未落增量快照缓存")
        return json.loads(path.read_text(encoding="utf-8"))

    def test_first_pack_has_no_increment(self):
        line = _line_of(self._pack(), "增量:")
        self.assertIn("首轮", line)
        self.assertIn("自查通道: 不适用", line)
        entries = self._snapshot()["entries"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["anchor"], self.base)
        self.assertIsNone(entries[0]["increment"])
        self.assertTrue(entries[0]["first_round"])
        self.assertRegex(entries[0]["tree"], r"^[0-9a-f]{40}$")

    def test_snapshot_tree_excludes_review_cache_dir(self):
        """快照树不得含 .review-cache/(机件目录): 取缓存已落盘那一轮的树跑 ls-tree 验负例 ——
        否则缓存自身随内容漂移会污染基线比较。"""
        self._pack()
        self._pack()  # 第二轮时缓存文件确已在工作树里, 负例才有意义
        tree = self._snapshot()["entries"][1]["tree"]
        self.assertTrue((self.tmp / ".review-cache" / "snapshot.json").exists())
        proc = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", tree],
            cwd=self.tmp,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        paths = proc.stdout.splitlines()
        self.assertIn("app.py", paths)  # 树非空, 空树上的「无前缀」是假绿
        self.assertEqual([p for p in paths if p.startswith(".review-cache/")], [])

    def test_second_pack_computes_fix_increment(self):
        first = self._pack()
        self.assertIn("评审规模: 12 行", _line_of(first, "评审规模:"))  # 无敏感 fixture 金值(敏感版是 15)
        # 修复轮: app.py 追加 1 行(未跟踪文件不变) -> 增量 1 行, 自查通道允许
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\nextra six\n", encoding="utf-8")
        out = self._pack()
        line = _line_of(out, "增量:")
        self.assertIn("增量: 1 行", line)
        self.assertIn("自查通道: 允许", line)
        entries = self._snapshot()["entries"]
        self.assertIsNone(entries[0]["increment"])  # 首轮无增量
        self.assertEqual(entries[1]["increment"], 1)
        self.assertEqual(entries[1]["sensitive"], [])
        self.assertFalse(entries[1]["first_round"])
        # 快照缓存自身不计入评审内容(.review-cache/ 在排除面): 12 + 1, 不是 12 + 缓存行数
        self.assertIn("评审规模: 13 行", _line_of(out, "评审规模:"))

    def test_over_limit_disables_selfcheck(self):
        self._pack()
        extra = "".join(f"extra line {i}\n" for i in range(120))
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\n" + extra, encoding="utf-8")
        line = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 120 行", line)
        self.assertIn("自查通道: 关闭", line)
        self.assertIn("超 100 行", line)

    def test_threshold_boundary_allows_100_blocks_101(self):
        """阈值边界(D6「≤100 允许」, 原 30): 恰好 100 行放行, 101 行关闭 —— 边界差一行不能模糊。"""
        self._pack()
        head = APP_V1 + "line four\nline five\n"
        (self.tmp / "app.py").write_text(head + "".join(f"fix line {i}\n" for i in range(100)), encoding="utf-8")
        line = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 100 行", line)
        self.assertIn("自查通道: 允许", line)
        self.assertIn("未触红线", line)
        (self.tmp / "app.py").write_text(head + "".join(f"fix line {i}\n" for i in range(101)), encoding="utf-8")
        line = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 101 行", line)
        self.assertIn("自查通道: 关闭", line)
        self.assertIn("超 100 行", line)

    def test_sensitive_batch_no_longer_disables_selfcheck(self):
        """批级敏感面不再一票否决自查通道(计划 26-12-13-1355 D6): 增量 1 行 -> 允许, 不提「触安全敏感面」;
        敏感面照记进快照(信息用), pack 预警行照报。"""
        self._pack()
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\npassword = 'x'\n", encoding="utf-8")
        out = self._pack()
        line = _line_of(out, "增量:")
        self.assertIn("增量: 1 行", line)
        self.assertIn("自查通道: 允许", line)
        self.assertNotIn("触安全敏感面", line)
        self.assertIn("安全敏感面: app.py", _line_of(out, "安全敏感面:"))  # 预警行不受影响
        self.assertEqual(self._snapshot()["entries"][-1]["sensitive"], ["app.py"])  # 记录照旧, 闸门同口径放行

    def test_repeated_pack_does_not_reset_baseline(self):
        """评审 blocker 钉面: 增量按「首轮评审树」累计 —— 已判关闭的大额修复再跑 pack 仍是 120 行,
        补 1 行再跑仍是 121 行累计(洗不成「增量 1 -> 允许」)。"""
        self._pack()
        extra = "".join(f"extra line {i}\n" for i in range(120))
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\n" + extra, encoding="utf-8")
        first = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 120 行", first)
        self.assertIn("关闭", first)
        second = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 120 行", second)  # 累计基线不变, 不是 0
        self.assertIn("关闭", second)
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\n" + extra + "one more\n", encoding="utf-8")
        third = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 121 行", third)  # 单调累计, 补 1 行不会把大修洗小
        self.assertIn("关闭", third)

    def test_repeated_pack_without_changes_reports_zero_increment(self):
        """首次 pack 之后树未变: 增量 0(累计口径), 不是「首轮」—— 0 行自查是诚实的空闭合。"""
        self._pack()
        out = self._pack()
        line = _line_of(out, "增量:")
        self.assertIn("增量: 0 行", line)
        self.assertIn("允许", line)

    def test_corrupt_cache_fails_closed(self):
        """缓存损坏 ≠ 首批: 不得退化成「不适用」; 损坏重建也不得把当前树立成基线(否则写坏缓存
        -> 重跑 -> 增量 0 允许, 与洗基线同型) —— 本批自查通道保持关闭, 直到换锚点。"""
        self._pack()
        (self.tmp / ".review-cache" / "snapshot.json").write_text("{broken", encoding="utf-8")
        line = _line_of(self._pack(), "增量:")
        self.assertIn("缓存损坏", line)
        self.assertIn("关闭", line)
        again = _line_of(self._pack(), "增量:")
        self.assertNotIn("缓存损坏", again)  # 损坏标志不粘滞(记录层面)
        self.assertIn("不可用", again)  # 但基线未被重建 -> 仍关闭, 洗不成 0
        self.assertIn("关闭", again)
        third = _line_of(self._pack(), "增量:")
        self.assertIn("不可用", third)  # 健康重建也不重新立基线: 本批失效到换锚点
        self.assertIn("关闭", third)

        # 换锚点(新批次)后腐蚀历史不再牵连: 新批次自身按首轮处理, 不继承失效基线
        def git(*args: str) -> str:
            proc = subprocess.run(
                ["git", *args], cwd=self.tmp, capture_output=True, text=True, encoding="utf-8", errors="replace"
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc.stdout.strip()

        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\nA = 1\n", encoding="utf-8")
        # commit -a 只带已跟踪改动: 未跟踪的 .review-cache/ 不进提交(新批次基线仍由 pack 首轮现拍)
        git("commit", "-a", "-m", "batch two\n\nReview: x · 1 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 deadbeefcafe")
        new_anchor = git("rev-parse", "HEAD")
        self.assertNotEqual(new_anchor, self.base)
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\nA = 1\nB = 2\n", encoding="utf-8")
        proc = _run_script("pack", "--root", str(self.tmp))  # 缺省自动锚点 = 新 trailer 提交
        self.assertEqual(proc.returncode, 0, proc.stderr)
        new_line = _line_of(proc.stdout, "增量:")
        self.assertIn("首轮", new_line)
        self.assertIn("不适用", new_line)
        entry = next(e for e in self._snapshot()["entries"] if e.get("anchor") == new_anchor)
        self.assertTrue(entry["first_round"])
        self.assertFalse(entry["baseline_invalid"])

    def test_new_anchor_starts_first_round(self):
        """换锚点(新批次)后没有上轮快照 -> 首轮: 自查通道不适用。"""
        self._pack()

        def git(*args: str) -> None:
            subprocess.run(["git", *args], cwd=self.tmp, check=True, capture_output=True)

        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\nA = 1\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-m", "batch one\n\nReview: x · 1 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 deadbeefcafe")
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\nA = 1\nB = 2\n", encoding="utf-8")
        proc = _run_script("pack", "--root", str(self.tmp))  # 缺省自动锚点 = 带 trailer 的新提交
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("首轮", _line_of(proc.stdout, "增量:"))

    def test_red_line_batch_disables_selfcheck(self):
        """批级红线(默认 fixture 的 config.yml)一票否决自查通道 —— 修复轮才判; 敏感面否决已去掉(D6),
        触红线的结论不变。"""
        other = self.tmp / "red_repo"
        other.mkdir()
        base = _make_repo(other, sensitive=False)  # with_gate=True: 红线清单在场
        first = _run_script("pack", "--base", base, "--root", str(other))
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("不适用", _line_of(first.stdout, "增量:"))  # 首轮无自查可言
        (other / "app.py").write_text(APP_V1 + "line four\nline five\nA = 1\n", encoding="utf-8")
        proc = _run_script("pack", "--base", base, "--root", str(other))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        line = _line_of(proc.stdout, "增量:")
        self.assertIn("自查通道: 关闭", line)
        self.assertIn("本批触红线", line)
        self.assertIn("config.yml", line)

    def test_failed_capture_entry_does_not_poison_chain(self):
        """中间轮快照捕获失败(tree=null)不得毒化增量链: 基线取首条有效树, 同树增量为 0。"""
        self._pack()
        data = self._snapshot()
        data["entries"].append(
            {
                "anchor": self.base,
                "base_hash": "poison",
                "tree": None,
                "increment": None,
                "first_round": False,
                "corrupt": False,
                "sensitive": [],
                "red": [],
            }
        )
        (self.tmp / ".review-cache" / "snapshot.json").write_text(json.dumps(data), encoding="utf-8")
        out = self._pack()  # 树未变 -> 基线仍取首条有效树, 增量 0
        self.assertIn("增量: 0 行", _line_of(out, "增量:"))

    def test_broken_baseline_tree_makes_increment_unavailable(self):
        """真实不可判定(非手工 tree=None): 基线树指向不存在的对象 -> git diff 失败 -> 增量 None,
        走「快照捕获失败或上轮快照缺失」分支并关闭自查(不让损坏基线洗成增量 0 -> 允许)。"""
        self._pack()
        data = self._snapshot()
        data["entries"][0]["tree"] = "0" * 40  # 全 0 对象必不存在: numstat 直接 fatal
        (self.tmp / ".review-cache" / "snapshot.json").write_text(json.dumps(data), encoding="utf-8")
        out = self._pack()
        line = _line_of(out, "增量:")
        self.assertIn("不可用", line)
        self.assertIn("快照捕获失败或上轮快照缺失", line)  # 钉住 diff 失败分支, 不是 corrupt/baseline_invalid
        self.assertIn("自查通道: 关闭", line)
        self.assertNotIn("缓存损坏", line)
        entry = self._snapshot()["entries"][-1]
        self.assertIsNone(entry["increment"])
        self.assertFalse(entry["corrupt"])
        self.assertFalse(entry["baseline_invalid"])

    def test_increment_ignores_bookkeeping_and_generated(self):
        """记账类/生成物在修复轮的补写不产生增量(与闸门行数同源过滤), 自查通道不受噪声影响。"""
        self._pack()
        tasks = self.tmp / "memory-bank" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "t.md").write_text("l1\nl2\nl3\nl4\nl5\n", encoding="utf-8")
        line = _line_of(self._pack(), "增量:")
        self.assertIn("增量: 0 行", line)
        self.assertIn("自查通道: 允许", line)

    def test_gitignore_layer_keeps_cache_out_of_review_surface(self):
        """`.gitignore` 排除层(git 的 `--exclude-standard`): 缓存既不进评审规模/未跟踪面,
        `git status --porcelain` 也不见缓存条目(无 .gitignore 的 clone 由代码兜住, 这层同样须成立)。

        `.review-cache/` 另有两层代码兜底(lane.toml [review].bookkeeping_prefixes + SNAPSHOT_CACHE_PREFIX), 单看它
        这层不可观测 —— 故另落**代码不做特殊处理**的中性被忽略路径 `ignored-dir/x.py` 钉住 git 忽略
        本身: 它进不了规模/清单只能归因于 git, `--exclude-standard` 缺失时规模数字当场 +7 行。
        """
        (self.tmp / ".gitignore").write_text("/.review-cache/\n/ignored-dir/\n", encoding="utf-8")
        before = _line_of(self._pack(), "评审规模:")  # 被忽略文件落盘前的口径基准
        self.assertTrue((self.tmp / ".review-cache" / "snapshot.json").exists())
        ignored_dir = self.tmp / "ignored-dir"
        ignored_dir.mkdir()
        (ignored_dir / "x.py").write_text("".join(f"x{i}\n" for i in range(7)), encoding="utf-8")
        out = self._pack()
        # 中性被忽略文件: 7 行不入评审规模(数字须与落盘前一字不差), 也不进文件清单/未跟踪面
        self.assertEqual(before, _line_of(out, "评审规模:"))
        self.assertNotIn("ignored-dir", out)
        check = subprocess.run(
            ["git", "check-ignore", "ignored-dir/x.py"],
            cwd=self.tmp,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)  # 辅证: git 确实忽略它
        self.assertIn("ignored-dir/x.py", check.stdout)
        # 缓存自身: 三层排除的并集仍须成立(规模不变 + 输出/status 无缓存条目)
        self.assertEqual(before, _line_of(out, "评审规模:"))
        self.assertNotIn(".review-cache", out)
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=self.tmp,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertNotIn(".review-cache", status.stdout)
        self.assertIn("增量: 0 行", _line_of(out, "增量:"))
        self.assertIn("自查通道: 允许", _line_of(out, "增量:"))


SNAPSHOT_SCRIPT = PKG / "scripts" / "review_snapshot.py"


def _load_snapshot():
    """按路径加载 review_snapshot.py(非包): 直调去向行 selfcheck_line, 不经子进程。"""
    spec = importlib.util.spec_from_file_location("review_snapshot_under_test", SNAPSHOT_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class PackDestinationLineTest(unittest.TestCase):
    """pack 去向行端到端(计划 26-12-13-1355 D6; 计划 §04 第 2 批验收项「去向判定覆盖四种情形」)。

    真 pack 跑在临时仓库里: 首轮 pack 立基线, 之后手写台账(control/ledger.json)模拟「首轮后」「复评后」
    两种台账, 改 app.py 制造修复增量, 逐个核去向行。盯的旧缺陷: pack 的去向行只看单条快照记录, 不知道
    评过几轮 —— 复评之后累计修复超线, 它仍然说「必须重派复评」, 与规程「复评后直接收批」打架。
    快照层面的否决(缓存损坏 / 触红线等)与已收台账叠加的分支走直调 selfcheck_line(不必每个都起子进程)。
    """
    LIMIT = 100  # review_snapshot.SELFCHECK_LINE_LIMIT 的现值; 与闸门阈值同源由 test_line_uses_snapshot_limit_constant 钉

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.tmp = Path(self._tmpdir.name)
        self.base = _make_repo(self.tmp, with_gate=False, sensitive=False)
        self.ledger_path = self.tmp / ".review-cache" / "findings" / self.base[:12] / "control" / "ledger.json"

    def _pack(self) -> str:
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return _line_of(proc.stdout, "增量:")

    def _fix(self, lines: int) -> None:
        """首轮评审之后又修了 lines 行(追加不重写: 重写会让增量变成删+增)。"""
        extra = "".join(f"fix {i}\n" for i in range(lines))
        (self.tmp / "app.py").write_text(APP_V1 + "line four\nline five\n" + extra, encoding="utf-8")

    def _round(self, kind: str, post: str | None = "pass", void: bool = False) -> dict:
        run = {"kind": kind, "faces": ["正确性"], "void": void}
        if post is not None:
            run["verify"] = {"post": post}
        return run

    def _blocker_fix(self, fid: str, run: str, disposition: str = "fix") -> dict:
        return {
            "id": fid,
            "run": run,
            "face": "正确性",
            "file": "app.py",
            "line": 2,
            "quote": "line two",
            "severity": "blocker",
            "claims": [fid],
            "fix": fid,
            "verdict": {
                "state": "pass"
            },
            "disposition": {
                "state": disposition,
                "note": "",
                "at": "26-12-13-1900"
            },
        }

    def _ledger(self, runs: dict, findings: list = ()) -> None:
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger = {"anchor": self.base, "base_hash": "", "runs": runs, "findings": list(findings)}
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False), encoding="utf-8")

    def _record(self, **overrides) -> dict:
        """review_snapshot.record_pack 那条记录的同 schema 副本(直调 selfcheck_line 用)。"""
        record = {
            "anchor": self.base,
            "base_hash": "abc123abc123",
            "tree": "b" * 40,
            "increment": 5,
            "first_round": False,
            "corrupt": False,
            "baseline_invalid": False,
            "sensitive": [],
            "red": [],
        }
        record.update(overrides)
        return record

    def _line(self, record: dict, facts: tuple[str, int, int], limit: int | None = None) -> str:
        mod = _load_snapshot()
        if limit is not None:
            mod.SELFCHECK_LINE_LIMIT = limit
        return mod.selfcheck_line(record, facts)

    def test_size_rule_overrides_destination_line(self):
        """尺寸规则(26-12-25-0949 方案 D)在 pack 去向行: 批涨过 400 且派发不足改判复评, 原因带实数;
        覆盖已够不改判; 复评后的尾部长大同样改判(不受封顶)。直调不传新参 = 旧口径, 规则不参与。"""
        record = self._record()
        mod = _load_snapshot()
        cnt = _load_content()
        line = mod.selfcheck_line(record, (cnt.FACTS_COLLECTED, 1, 0), total=500, max_dispatch=1)
        self.assertIn("去向: 复评一轮(已收 1 轮; 批现算 500 行 > 上限 400", line)
        self.assertIn("尺寸驱动补派", line)
        self.assertIn("review.dispatch --kind rereview", line)
        ok = mod.selfcheck_line(record, (cnt.FACTS_COLLECTED, 1, 0), total=500, max_dispatch=2)
        self.assertIn("去向: 可自查闭合", ok)  # 覆盖已够: 原判定不变
        tail = mod.selfcheck_line(record, (cnt.FACTS_COLLECTED, 2, 0), total=800, max_dispatch=1)
        self.assertIn("去向: 再核一轮(已收 2 轮; 批现算 800 行", tail)  # 尾部长大同样改判
        self.assertIn("尺寸驱动补派", tail)
        legacy = self._line(record, (cnt.FACTS_COLLECTED, 2, 0))
        self.assertIn("去向: 复评后收批", legacy)  # 不传新参 = 旧口径

    # ---- 端到端: 真 pack + 手写台账

    def test_first_round_line_unchanged(self):
        """首批首轮之前(没有台账、快照是首轮): 与从前一样给首轮行, 不多出任何去向。"""
        self.assertEqual(
            self._pack(),
            "增量: 首轮(无上轮快照) -> 自查通道: 不适用(首轮评审, 阈值 100 行只约束修复轮)",
        )

    def test_no_round_opened_keeps_destination_pending(self):
        """没有台账、快照已非首轮(pack 跑过不止一次还没开轮): 增量与自查资格照打, 不下去向结论。"""
        self._pack()
        self._fix(5)
        line = self._pack()
        self.assertEqual(
            line,
            "增量: 5 行(阈值 100) -> 自查通道: 允许(≤100 行且未触红线) -> 本轮评审未收件, 去向待定, 先收轮",
        )

    def test_after_first_round_small_fix_without_blocker_selfchecks(self):
        """首轮后: 累计修复 5 行 ≤ 100 且没修 blocker -> 可自查闭合, 去向行直接给出要记的 trailer 字段。"""
        self._pack()
        self._ledger({"r1": self._round("review")})
        self._fix(5)
        self.assertEqual(
            self._pack(),
            "增量: 5 行(阈值 100) -> 自查通道: 允许(≤100 行且未触红线) -> 去向: 可自查闭合"
            "(已收 1 轮, 累计修复 5 行 ≤ 上限 100 行且未修 blocker) -> "
            "填发现×修复对照表收批, trailer 记 `· 自查 5 行`",
        )

    def test_after_first_round_over_limit_rereviews(self):
        """首轮后超线: 复评一轮, 原因报出实数, 下一步直接给命令。"""
        self._pack()
        self._ledger({"r1": self._round("review")})
        self._fix(101)
        line = self._pack()
        self.assertEqual(
            line,
            "增量: 101 行(阈值 100) -> 自查通道: 关闭(超 100 行) -> 去向: 复评一轮"
            "(已收 1 轮; 累计修复 101 行 > 上限 100 行) -> 下一步: commands run review.dispatch --kind rereview",
        )

    def test_after_first_round_blocker_fix_rereviews_even_when_small(self):
        """首轮后修了 blocker: 行数再小也复评一轮(修了 blocker 必须再评一轮); 入池的 blocker 不算修。"""
        self._pack()
        self._ledger({"r1": self._round("review")}, [self._blocker_fix("F1", "r1")])
        self._fix(5)
        line = self._pack()
        self.assertIn("增量: 5 行(阈值 100) -> 自查通道: 允许(≤100 行且未触红线)", line)
        self.assertIn("去向: 复评一轮(已收 1 轮; 最新一轮修了 blocker)", line)
        self.assertTrue(line.endswith("下一步: commands run review.dispatch --kind rereview"), line)
        self.assertNotIn("必须重派复评", line)
        # 同一条 blocker 改成入池: 没修 -> 不触发, 回到可自查闭合
        self._ledger(
            {"r1": self._round("review")},
            [self._blocker_fix("F1", "r1", disposition="issue"),
             self._blocker_fix("F2", "r1", disposition="drop")],
        )
        self.assertIn("去向: 可自查闭合", self._pack())

    def test_after_rereview_over_limit_closes_without_selfcheck(self):
        """复评后(旧缺陷回归): 累计修复 120 行超线, pack 不再声称「必须重派复评」—— 复评后的发现修完
        直接收批, trailer 不带自查字段; 首轮修过的 blocker 已被复评核过, 不触发再核一轮。"""
        self._pack()
        self._ledger(
            {
                "r1": self._round("review"),
                "r2": self._round("rereview")
            },
            [self._blocker_fix("F1", "r1")],
        )
        self._fix(120)
        line = self._pack()
        self.assertEqual(
            line,
            "增量: 120 行(阈值 100) -> 自查通道: 不适用(已复评, 去向看有没有再修 blocker 或尺寸补派) -> "
            "去向: 复评后收批(已收 2 轮, 复评后未再修 blocker) -> "
            "发现修完填对照表直接收批, trailer 不带 `· 自查`",
        )
        for gone in ("必须重派复评", "复评一轮", "再核一轮", "review.dispatch"):
            self.assertNotIn(gone, line, gone)

    def test_after_rereview_small_fix_closes_too(self):
        """复评后没再修 blocker: 行数合规也是直接收批(不是自查闭合 —— `· 自查` 只在首轮后有效)。"""
        self._pack()
        self._ledger({"r1": self._round("review"), "r2": self._round("rereview")})
        self._fix(3)
        line = self._pack()
        self.assertIn("增量: 3 行(阈值 100) -> 自查通道: 不适用(已复评", line)
        self.assertIn("去向: 复评后收批(已收 2 轮, 复评后未再修 blocker)", line)
        self.assertNotIn("`· 自查 3 行`", line)

    def test_after_rereview_blocker_fixed_again_needs_another_round(self):
        """复评后又修了 blocker: 再核一轮(blocker 修复不受封顶限制), 即使行数很小。"""
        self._pack()
        self._ledger(
            {
                "r1": self._round("review"),
                "r2": self._round("rereview")
            },
            [self._blocker_fix("F1", "r2")],
        )
        self._fix(5)
        line = self._pack()
        self.assertEqual(
            line,
            "增量: 5 行(阈值 100) -> 自查通道: 不适用(已复评, 去向看有没有再修 blocker 或尺寸补派) -> "
            "去向: 再核一轮(已收 2 轮; 复评后又修了 blocker) -> 下一步: commands run review.dispatch --kind rereview",
        )

    def test_latest_round_uncollected_keeps_destination_pending(self):
        """最新一轮未收(复评轮派了还没跑 post): 不下结论 —— 既不说复评也不说收批, 先收轮。"""
        self._pack()
        self._ledger({"r1": self._round("review"), "r2": self._round("rereview", post=None)})
        self._fix(5)
        line = self._pack()
        self.assertEqual(
            line,
            "增量: 5 行(阈值 100) -> 自查通道: 允许(≤100 行且未触红线) -> 本轮评审未收件, 去向待定, 先收轮",
        )

    def test_unreadable_ledger_keeps_pack_alive_and_destination_pending(self):
        """台账读不出: pack 照常 rc=0(提示面不被台账打挂)、stderr 不留 [FAIL] 行、不改写台账; 去向待定。"""
        self._pack()
        self._fix(5)
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path.write_text("{broken", encoding="utf-8")
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("[FAIL]", proc.stderr)
        line = _line_of(proc.stdout, "增量:")
        self.assertEqual(
            line,
            "增量: 5 行(阈值 100) -> 自查通道: 允许(≤100 行且未触红线) -> 台账不可读, 去向待定(修好台账后重跑 pack)",
        )
        self.assertEqual(self.ledger_path.read_text(encoding="utf-8"), "{broken", "软读取不得改写台账")

    def test_void_latest_round_falls_back_to_latest_live_round(self):
        """最新编号的轮作废了(作废重派后还没开新轮): 去向按最新一条非 void 轮算, 不把作废轮当「未收」。"""
        self._pack()
        self._ledger({"r1": self._round("review", post="unverified"), "r2": self._round("rereview", void=True)})
        self._fix(5)
        self.assertIn("去向: 可自查闭合(已收 1 轮, 累计修复 5 行 ≤ 上限 100 行且未修 blocker)", self._pack())

    # ---- 直调 selfcheck_line: 快照层面的否决与已收台账叠加(不必每个分支都起子进程)

    def test_snapshot_vetoes_rereview_after_first_round_only(self):
        """首轮后, 快照层面不能自查的四种(缓存损坏 / 基线失效 / 增量不可判定 / 触红线)都只能复评一轮:
        前三种的去向段统一报「累计修复行数不可判定」(具体原因在前面的增量文案里, 不重复), 触红线报出
        命中的红线; 复评之后它们都不再参与去向(不看行数, 只看有没有再修 blocker)。"""
        content = _load_content()
        cases = (
            ("corrupt", self._record(corrupt=True), "累计修复行数不可判定", "增量: 不可用(快照缓存损坏) -> 自查通道: 关闭"),
            (
                "baseline_invalid", self._record(baseline_invalid=True, increment=None), "累计修复行数不可判定",
                "增量: 不可用(本批基线已失效: 缓存曾损坏, 换锚点前不重建; 重跑 pack 不会恢复)"
            ),
            ("increment None", self._record(increment=None), "累计修复行数不可判定", "增量: 不可用(快照捕获失败或上轮快照缺失) -> 自查通道: 关闭"),
            (
                "red line", self._record(red=["config.yml (命中 config.yml)"]), "本批触红线: config.yml (命中 config.yml)",
                "增量: 5 行 -> 自查通道: 关闭(本批触红线: "
            ),
        )
        for name, record, reason, fact_text in cases:
            with self.subTest(case=name):
                line = self._line(record, (content.FACTS_COLLECTED, 1, 0))
                self.assertIn(fact_text, line)
                self.assertIn(f"去向: 复评一轮(已收 1 轮; {reason})", line)
                self.assertNotIn("可自查闭合", line)
                after = self._line(record, (content.FACTS_COLLECTED, 2, 0))
                self.assertIn("去向: 复评后收批(已收 2 轮, 复评后未再修 blocker)", after, name)
        self.assertNotIn("不可判定", self._line(cases[3][1], (content.FACTS_COLLECTED, 1, 0)))  # 触红线时行数可判定
        # 增量合规且没被否决: 才是可自查闭合(对照)
        self.assertIn("去向: 可自查闭合", self._line(self._record(), (content.FACTS_COLLECTED, 1, 0)))

    def test_first_round_record_with_collected_ledger_is_not_a_first_round(self):
        """快照是首轮记录、台账里却已有已收的轮(快照缓存被重建过): 不得当成首批给首轮行 —— 累计修复无从
        累计, 按不可判定走(首轮后复评一轮 / 复评后收批)。没有已收的轮时仍是首轮行。"""
        content = _load_content()
        record = self._record(first_round=True, increment=None)
        line = self._line(record, (content.FACTS_COLLECTED, 1, 0))
        self.assertIn("增量: 不可用(本批无首轮快照, 缓存被重建过) -> 自查通道: 关闭", line)
        self.assertIn("去向: 复评一轮(已收 1 轮; 累计修复行数不可判定)", line)
        self.assertIn("去向: 复评后收批", self._line(record, (content.FACTS_COLLECTED, 2, 0)))
        first_round_line = "增量: 首轮(无上轮快照) -> 自查通道: 不适用(首轮评审, 阈值 100 行只约束修复轮)"
        self.assertEqual(self._line(record, (content.FACTS_NONE, 0, 0)), first_round_line)
        self.assertEqual(self._line(record, (content.FACTS_OPEN, 0, 0)), first_round_line)

    def test_line_uses_snapshot_limit_constant(self):
        """去向行里的上限取 review_snapshot.SELFCHECK_LINE_LIMIT(提交闸门同一份), 不是写死的 100。"""
        self.assertEqual(_load_snapshot().SELFCHECK_LINE_LIMIT, self.LIMIT)
        record = self._record(increment=30)
        self.assertIn("去向: 可自查闭合", self._line(record, (_load_content().FACTS_COLLECTED, 1, 0)))
        line = self._line(record, (_load_content().FACTS_COLLECTED, 1, 0), limit=20)
        self.assertIn("增量: 30 行(阈值 20) -> 自查通道: 关闭(超 20 行)", line)
        self.assertIn("累计修复 30 行 > 上限 20 行", line)

    def test_no_module_level_import_cycle(self):
        """import 方向: review_handoff 模块级 import review_pack, review_pack 只在函数内局部 import
        review_handoff(模块级反向 import 会成环); review_snapshot 两边都不 import。"""
        pack_source = SCRIPT.read_text(encoding="utf-8")
        self.assertNotRegex(pack_source, r"(?m)^(from|import) review_handoff\b")
        self.assertIn("    from review_handoff import ledger_facts", pack_source)  # 局部 import 确实在
        snapshot_code = SNAPSHOT_SCRIPT.read_text(encoding="utf-8").split('"""', 2)[2]  # 去掉模块 docstring
        self.assertNotIn("review_handoff", snapshot_code.split("def _git_soft", 1)[0])


def _load_trace():
    spec = importlib.util.spec_from_file_location("check_review_trace", TRACE_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_trace(root: Path, msg_file: Path | None = None) -> subprocess.CompletedProcess:
    args = [sys.executable, str(TRACE_SCRIPT), "--root", str(root)]
    if msg_file is not None:
        args += ["--message-file", str(msg_file)]
    # !剥掉消息文件 env(POST_MARKER 同款陷阱的 env 变量版): 闸门在 commit.py 里跑 pytest 时
    # 子进程会继承 COMMIT_FLOW_MSG_FILE, 嵌套的 trace 探针误读真实提交消息 → 「按 HEAD 判」
    # 提示与消息来源断言全歪(2026-11-08 pkg.scoped 实测)。探针的消息来源必须只由参数决定。
    env = {k: v for k, v in os.environ.items() if k != "COMMIT_FLOW_MSG_FILE"}
    if _FORCE_REAL:
        return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    return _fake_script.run_inprocess(TRACE_SCRIPT, args[2:], env=env)


class TraceDecideTest(unittest.TestCase):
    """评审留痕的纯判定面 —— 判据顺序即优先级(见 check_review_trace 模块头)。

    计划 26-11-08-1240 D8/D9 后的口径: 50 行下限退役(可评行数 >0 一律要 trailer)、Review-Skip 恒红、
    trailer 增 `· 基 <12hex>`(必填)与 `· 轮 R`(缺省 1)。base_hash 直调不传 = 跳过基哈希比对(生产面
    main 恒在有 trailer 时传入; 比对逻辑本身由本类 mismatch/match 两例 + TraceGateTest 端到端钉住)。
    """
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_trace()

    def _decide(self, count: int, msg: str, sensitive=(), base_hash: str | None = None, selfcheck: dict | None = None):
        return self.mod.decide(count, list(sensitive), msg, base_hash=base_hash, selfcheck=selfcheck)

    def test_no_pending_change_passes(self):
        self.assertTrue(self._decide(0, "")[0])

    def test_reviewable_lines_without_trailer_fail_at_any_size(self):
        """D9: 50 行下限退役 —— 可评行数 >0 即须 trailer, 1 行/12 行/49 行/50 行/800 行一律拦。"""
        for count in (1, 12, 49, 50, 800):
            ok, why = self._decide(count, "改了点东西\n")
            self.assertFalse(ok, f"{count} 行无 trailer 应判红")
            self.assertIn("未留痕", why)

    def test_trailer_matching_lines_passes(self):
        ok, _ = self._decide(120, "Review: S3 增量 · 120 行 · blocker 0 · 修 3 · 入池 1 · 检 4/4 · 基 a1b2c3d4e5f6\n")
        self.assertTrue(ok)

    def test_trailer_line_mismatch_fails(self):
        ok, why = self._decide(120, "Review: S3 · 100 行 · blocker 0 · 修 3 · 入池 1 · 基 a1b2c3d4e5f6\n")
        self.assertFalse(ok)
        self.assertIn("≠ 实算 120 行", why)

    def test_trailer_missing_fields_fails(self):
        ok, why = self._decide(120, "Review: S3 · 120 行 · blocker 0\n")
        self.assertFalse(ok)
        self.assertIn("缺字段", why)

    def test_trailer_without_line_count_fails(self):
        ok, why = self._decide(120, "Review: S3 · blocker 0 · 修 3 · 入池 1 · 基 a1b2c3d4e5f6\n")
        self.assertFalse(ok)
        self.assertIn("缺 `<N> 行`", why)

    def test_oversize_not_split_but_needs_dispatch(self):
        """>400 行只认 `· 派发 ≥ 2`(计划 26-11-07-0441 D1); `· 分面` 降级为信息字段, 不再放行超限(D8)。
        失败文案随 D3 改口: 超限不拆批、多派评审者, 不再说「先拆批」。"""
        base = "Review: S3 · 800 行 · blocker 0 · 修 3 · 入池 0 · 检 3/3 · 基 a1b2c3d4e5f6"
        ok, why = self._decide(800, base)
        self.assertFalse(ok)
        self.assertIn("超限不拆批", why)
        self.assertNotIn("先拆批", why)
        self.assertIn("派发 ≥ 2", why)  # 失败行给出可操作判据
        self.assertIn("检 ?/?", why)  # 尾附可粘贴整行骨架
        self.assertFalse(self._decide(800, base + " · 分面")[0])  # 带分面无派发仍判红
        self.assertTrue(self._decide(800, base + " · 派发 2")[0])  # 派发 ≥ 2 放行
        self.assertTrue(self._decide(800, base + " · 派发 2 · 分面 · 齐平 a7fb3db7")[0])  # 信息字段并存不碍解析

    # ---- 判定矩阵(计划 26-11-07-0441 §04, 编号照抄; trailer 均含必填的 `· 基`) ----

    def test_matrix01_oversize_facet_without_dispatch_red(self):
        """(1) 带 `· 分面` 无 `· 派发`、带 检 3/3, count=800 → 红(D1: 分面不再是超限通路)。"""
        ok, why = self._decide(800, "Review: S3 · 800 行 · blocker 0 · 修 3 · 入池 0 · 检 3/3 · 基 a1b2c3d4e5f6 · 分面\n")
        self.assertFalse(ok)
        self.assertIn("派发 ≥ 2", why)

    def test_matrix02_oversize_dispatch2_without_facet_passes(self):
        """(2) 带 `· 派发 2` 无 `· 分面`、带 检 3/3, count=800 → 过。"""
        ok, _ = self._decide(800, "Review: S3 · 800 行 · blocker 0 · 修 3 · 入池 0 · 检 3/3 · 基 a1b2c3d4e5f6 · 派发 2\n")
        self.assertTrue(ok)

    def test_matrix03_oversize_dispatch1_red_with_skeleton(self):
        """(3) `派发 1`(或两者皆无), count=800 → 红, 失败行含「派发 ≥ 2」与可粘贴骨架。"""
        ok, why = self._decide(800, "Review: S3 · 800 行 · blocker 0 · 修 3 · 入池 0 · 检 3/3 · 基 a1b2c3d4e5f6 · 派发 1\n")
        self.assertFalse(ok)
        self.assertIn("派发 ≥ 2", why)
        self.assertIn("检 ?/?", why)  # 可粘贴骨架在失败行尾
        self.assertIn("派发 ?", why)
        ok, why = self._decide(800, "Review: S3 · 800 行 · blocker 0 · 修 3 · 入池 0 · 检 3/3 · 基 a1b2c3d4e5f6\n")  # 两者皆无
        self.assertFalse(ok)
        self.assertIn("派发 ≥ 2", why)

    def test_matrix04_missing_check_red_under_ceiling(self):
        """(4) count=120 无 `检` → 红(≤400 也要报校验)。"""
        ok, why = self._decide(120, "Review: S3 · 120 行 · blocker 0 · 修 3 · 入池 1 · 基 a1b2c3d4e5f6\n")
        self.assertFalse(ok)
        self.assertIn("缺字段", why)
        self.assertIn("检", why)

    def test_matrix05_check_p_gt_t_red(self):
        """(5) `检 3/2` → 红(P > T)。"""
        ok, why = self._decide(120, "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 3/2 · 基 a1b2c3d4e5f6\n")
        self.assertFalse(ok)
        self.assertIn("检 3/2", why)
        self.assertIn("T(送检数)", why)

    def test_matrix06_check_p_below_fix_pool_red(self):
        """(6) 修 5 · 入池 2 · 检 6/6 → 红(P < 修+入池)。"""
        ok, why = self._decide(120, "Review: S3 · 120 行 · blocker 0 · 修 5 · 入池 2 · 检 6/6 · 基 a1b2c3d4e5f6\n")
        self.assertFalse(ok)
        self.assertIn("6 < 修 5 + 入池 2 = 7", why)

    def test_matrix07_refuted_entries_dont_count_red(self):
        """(7) 修 5 · 入池 2 · 检 6/12(6 过 6 弃) → 红, 弃掉的条目不计入下界。"""
        ok, why = self._decide(120, "Review: S3 · 120 行 · blocker 0 · 修 5 · 入池 2 · 检 6/12 · 基 a1b2c3d4e5f6\n")
        self.assertFalse(ok)
        self.assertIn("不进这两个数", why)  # 失败行讲清口径: 修/入池 只数过检且未被 REFUTE 的发现

    def test_matrix08_consistent_numbers_with_dispatch_passes(self):
        """(8) 修 5 · 入池 2 · 检 8/9 · 派发 2, count=120 → 过。"""
        ok, _ = self._decide(120, "Review: S3 · 120 行 · blocker 1 · 修 5 · 入池 2 · 检 8/9 · 基 a1b2c3d4e5f6 · 派发 2\n")
        self.assertTrue(ok)

    def test_matrix09_all_clean_batch_passes(self):
        """(9) 检 0/0 · 修 0 · 入池 0(全干净批) → 过(D6: 0≤P≤T 且 0≥0+0)。"""
        ok, _ = self._decide(120, "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6\n")
        self.assertTrue(ok)

    def test_matrix10_skeleton_paste_red(self):
        """(10) 骨架直贴(`?` 未替换) → 红 —— 每个 `?` 位都不匹配数字/hash 形状, 失败方向安全。"""
        ok, why = self._decide(120, "Review: <范围> · 120 行 · blocker ? · 修 ? · 入池 ? · 检 ?/? · 基 ? · 派发 ?\n")
        self.assertFalse(ok)
        self.assertIn("缺字段", why)
        half = "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 ?/? · 基 a1b2c3d4e5f6 · 派发 2\n"
        ok, why = self._decide(120, half)  # 只留 `检 ?/?`: 形状校验拦住
        self.assertFalse(ok)
        self.assertIn("检(形状不对", why)
        half = "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6 · 派发 ?\n"
        ok, why = self._decide(120, half)  # 只留 `派发 ?`: 形状校验拦住
        self.assertFalse(ok)
        self.assertIn("派发", why)
        self.assertIn("形状不对", why)
        half = "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 ? · 派发 2\n"
        ok, why = self._decide(120, half)  # 只留 `基 ?`: 形状校验拦住
        self.assertFalse(ok)
        self.assertIn("基(形状不对", why)

    def test_matrix11_oversize_dispatch_without_facet_word_passes(self):
        """(11) 检 2/2 · 派发 2(无分面字样), count=800 → 过(无分面字样的正常超限批)。"""
        ok, _ = self._decide(800, "Review: S3 · 800 行 · blocker 0 · 修 1 · 入池 1 · 检 2/2 · 基 a1b2c3d4e5f6 · 派发 2\n")
        self.assertTrue(ok)

    def test_prose_review_mention_on_small_batch_now_blocks(self):
        """D9: 下限豁免退役 —— 正文里随手一句「Review: 见报告」被当 trailer 校验, 缺行数声明照拦。"""
        ok, why = self._decide(5, "动机: 小改\n\nReview: 见报告\n")
        self.assertFalse(ok)
        self.assertIn("缺 `<N> 行`", why)

    def test_review_skip_retired_always_red(self):
        """D8: 新提交写 Review-Skip 一律判红, 理由长短不再看(历史 trailer 只在锚点 walk 识别)。"""
        ok, why = self._decide(120, "Review-Skip: 改\n")
        self.assertFalse(ok)
        self.assertIn("豁免已退役", why)
        ok, why = self._decide(120, "Review-Skip: 只改了一处文档措辞, 无行为变化, 风险为零, 无需评审\n")
        self.assertFalse(ok)  # 理由再充分也红
        self.assertIn("豁免已退役", why)
        self.assertIn("Review:", why)  # 失败行给出路: 写 Review: 走正常评审

    def test_sensitive_small_change_still_needs_review(self):
        ok, why = self._decide(12, "", sensitive=["src/auto_qb/auth_token.py"])
        self.assertFalse(ok)
        self.assertIn("安全敏感面", why)

    def test_zero_lines_with_sensitive_still_blocks(self):
        """敏感面命中不论行数都要评: 0 行(如二进制敏感文件)也不能静默放行。"""
        ok, why = self._decide(0, "", sensitive=["auto-qb-data/state.json"])
        self.assertFalse(ok)
        self.assertIn("安全敏感面", why)

    def test_sensitive_with_valid_trailer_passes(self):
        """敏感面强制的是「必须评」而非「必红」: 有效 trailer = 已评, 放行(下限退役后旧短路随之失效)。"""
        ok, _ = self._decide(
            12,
            "Review: auth · 12 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6\n",
            sensitive=["src/auto_qb/auth_token.py"],
        )
        self.assertTrue(ok)

    # ---- 0 行批 x trailer(issue 26-11-08-1701, 方案 A: 短路仅对无 trailer 批生效) ----

    def test_zero_lines_without_trailer_still_silent(self):
        """0 行纯二进制/记账批无 trailer → 静默放行(既有行为保留, 方案 A 有意不通剿这条通路)。"""
        ok, why = self._decide(0, "纯二进制替换, 忘了也有意不写 trailer\n")
        self.assertTrue(ok)
        self.assertIn("0 行", why)

    def test_zero_lines_with_trailer_walks_full_chain(self):
        """0 行批带 `Review:` trailer → 不短路, 照走全链: 缺字段红 / 基不一致红 / 齐全+基一致过。"""
        ok, why = self._decide(0, "Review: 二进制批 · 0 行 · blocker 0 · 修 0\n")
        self.assertFalse(ok)
        self.assertIn("缺字段", why)
        ok, why = self._decide(
            0,
            "Review: 二进制批 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6\n",
            base_hash="0123abcd4567",
        )
        self.assertFalse(ok)
        self.assertIn("重跑", why)
        self.assertIn("去向行", why)  # 出路按新循环: 去留由 pack 去向行给, 不再写死「补一轮复评」
        ok, _ = self._decide(
            0,
            "Review: 二进制批 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6\n",
            base_hash="a1b2c3d4e5f6",
        )
        self.assertTrue(ok)

    def test_review_wins_over_skip(self):
        msg = "Review: S3 · 120 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · 基 a1b2c3d4e5f6\nReview-Skip: 随便写写\n"
        self.assertTrue(self._decide(120, msg)[0])  # 有真 trailer 时按 trailer 校验, 不被 skip 短路

    # ---- `· 基 <hash>` 机检(计划 26-11-08-1240 D6) ----

    def test_missing_base_field_red(self):
        """`· 基` 必填: 缺了判红(其余字段齐全也不放行)。"""
        ok, why = self._decide(120, "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0\n")
        self.assertFalse(ok)
        self.assertIn("缺字段", why)
        self.assertIn("基", why)

    def test_base_hash_shape_red(self):
        """`· 基` 值必须 12 位小写 hex: 非 hex / 不足 / 超长(负向 lookahead)都落形状红。"""
        for bad in ("基 xyz", "基 a1b2c3d4e5f", "基 a1b2c3d4e5f60", "基 A1B2C3D4E5F6"):
            ok, why = self._decide(120, f"Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · {bad}\n")
            self.assertFalse(ok, bad)
            self.assertIn("基(形状不对", why)

    def test_base_hash_mismatch_red_with_rerun_hint(self):
        """申报的 基 与闸门重算值不一致 → 红, 失败行给出路(重跑 pack 取新基, 按去向行定去留 —— 计划
        26-12-13-1355 D6: 去留可能是自查闭合、复评一轮或复评后收批, 不再写死「补一轮复评」)。"""
        ok, why = self._decide(
            120,
            "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6\n",
            base_hash="0123abcd4567",
        )
        self.assertFalse(ok)
        self.assertIn("a1b2c3d4e5f6", why)
        self.assertIn("0123abcd4567", why)
        self.assertIn("重跑", why)
        self.assertIn("去向行", why)
        self.assertNotIn("复评", why)

    def test_base_hash_match_passes(self):
        """申报的 基 与闸门重算值一致 → 放行(比对走 main 传入的重算值, 这里同源注入)。"""
        ok, _ = self._decide(
            120,
            "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6\n",
            base_hash="a1b2c3d4e5f6",
        )
        self.assertTrue(ok)

    # ---- `· 轮 R` 字段(计划 26-11-08-1240 D7) ----

    def test_round_field_optional_defaults_and_shape(self):
        """`· 轮` 可缺省(缺省 1); 出现时必须整数 ≥ 1 —— 轮 0 / 非数字 / 骨架 `轮 ?` 都判红。"""
        base = "Review: S3 · 120 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6"
        self.assertTrue(self._decide(120, base)[0])  # 缺省 = 1
        self.assertTrue(self._decide(120, base + " · 轮 1\n")[0])
        self.assertTrue(self._decide(120, base + " · 轮 3\n")[0])  # 修复轮数, 与派发无关
        ok, why = self._decide(120, base + " · 轮 0\n")
        self.assertFalse(ok)
        self.assertIn("轮", why)
        for bad in ("轮 x", "轮 ?"):
            ok, why = self._decide(120, base + f" · {bad}\n")
            self.assertFalse(ok, bad)
            self.assertIn("形状不对", why)

    def test_round_and_dispatch_coexist_passes(self):
        """`· 轮` 与 `· 派发` 同现且值均合法 -> 放行(形状组合: 轮=修复轮数与派发=各非 void 轮最大值正交, 26-12-25-0949 方案 D)。"""
        ok, _ = self._decide(800, "Review: S3 · 800 行 · blocker 0 · 修 1 · 入池 1 · 检 2/2 · 基 a1b2c3d4e5f6 · 派发 2 · 轮 2\n")
        self.assertTrue(ok)

    # ---- `· 自查 <N> 行` 机检(计划 26-11-29-0135 D2/D8) ----
    # record = review_snapshot 本批末条快照(pack 现算事实); 直调 decide 注入, 顺序与模块头「自查判据」同。

    SC_BASE = "Review: S3 · 120 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · 基 a1b2c3d4e5f6"

    def _rec(self, **kw) -> dict:
        rec = {
            "anchor": "a" * 40,
            "base_hash": "a1b2c3d4e5f6",
            "tree": "b" * 40,
            "increment": 12,
            "first_round": False,
            "corrupt": False,
            "baseline_invalid": False,
            "sensitive": [],
            "red": [],
        }
        rec.update(kw)
        return rec

    def test_selfcheck_all_green_passes(self):
        """声明 == pack 现算增量且批未触面、无 blocker → 放行, 通过说明带「自查 N 行」。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec())
        self.assertTrue(ok, why)
        self.assertIn("自查 12 行", why)

    def test_selfcheck_limit_boundary(self):
        """阈值边界取 review_snapshot.SELFCHECK_LINE_LIMIT(100): 100 行允许, 101 行判红并给出路。"""
        ok, _ = self._decide(120, self.SC_BASE + " · 自查 100 行\n", selfcheck=self._rec(increment=100))
        self.assertTrue(ok)
        ok, why = self._decide(120, self.SC_BASE + " · 自查 101 行\n", selfcheck=self._rec(increment=101))
        self.assertFalse(ok)
        self.assertIn("100 行", why)
        self.assertIn("去向行", why)

    def test_selfcheck_sensitive_batch_not_red(self):
        """批级敏感面不再否决自查(计划 26-12-13-1355 D6): 记录里 sensitive 非空、增量合规 -> 放行
        (与 pack 判定行同源); 「触敏感面必须评」是 decide 的 sensitive 入参那条规则, 不在这里。
        敏感面与红线同时非空时仍红, 且只因红线。"""
        ok, why = self._decide(
            120,
            self.SC_BASE + " · 自查 3 行\n",
            selfcheck=self._rec(increment=3, sensitive=["src/auth_token.py"]),
        )
        self.assertTrue(ok, why)
        self.assertIn("自查 3 行", why)
        # 与红线同时非空: 仍红, 且只因红线(红线否决保留)
        both = self._decide(
            120,
            self.SC_BASE + " · 自查 3 行\n",
            selfcheck=self._rec(increment=3, sensitive=["src/auth_token.py"], red=["config.yml"])
        )
        self.assertFalse(both[0])
        self.assertIn("触红线", both[1])
        self.assertNotIn("安全敏感面", both[1])

    def test_selfcheck_red_line_batch_red(self):
        """批级红线非空 → 自查无效(一票否决); 文案按新循环说「须复评一轮」, 不再是「必须重派复评」。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 3 行\n", selfcheck=self._rec(increment=3, red=["config.yml"]))
        self.assertFalse(ok)
        self.assertIn("红线", why)
        self.assertIn("config.yml", why)
        self.assertIn("须复评一轮", why)
        self.assertNotIn("必须重派复评", why)

    def test_selfcheck_blocker_fix_red(self):
        """trailer 的 blocker ≥ 1(首轮后) → 自查无效: 修了 blocker 必须再评一轮(计划 26-12-13-1355 D6 的
        说法), 即使增量很小。"""
        msg = "Review: S3 · 120 行 · blocker 1 · 修 1 · 入池 0 · 检 1/1 · 基 a1b2c3d4e5f6 · 自查 12 行\n"
        ok, why = self._decide(120, msg, selfcheck=self._rec())
        self.assertFalse(ok)
        self.assertIn("blocker", why)
        self.assertIn("必须再评一轮", why)
        self.assertNotIn("重派复评", why)
        self.assertIn("去向行", why)

    def test_selfcheck_without_cache_red(self):
        """selfcheck=None(缓存缺失/不可读/本批无 pack 记录) → fail-closed 判红, 不猜增量。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n")
        self.assertFalse(ok)
        self.assertIn("fail-closed", why)
        self.assertIn("重跑 commands run review.pack", why)

    def test_selfcheck_malformed_shape_red(self):
        """字段在场但形状不对(`自查 ?` / 漏「行」) → 判红, 不按缺省静默通过。"""
        for bad in ("自查 ?", "自查 30", "自查 三十 行"):
            ok, why = self._decide(120, self.SC_BASE + f" · {bad}\n", selfcheck=self._rec())
            self.assertFalse(ok, bad)
            self.assertIn("形状不对", why)

    def test_selfcheck_declared_mismatch_red(self):
        """声明 N ≠ pack 现算增量 → 判红(多报少报同罪, 两个方向都钉)。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 20 行\n", selfcheck=self._rec(increment=12))
        self.assertFalse(ok)
        self.assertIn("≠ pack 现算增量 12 行", why)
        ok, why = self._decide(120, self.SC_BASE + " · 自查 5 行\n", selfcheck=self._rec(increment=12))
        self.assertFalse(ok)
        self.assertIn("≠ pack 现算增量 12 行", why)

    def test_selfcheck_first_round_red(self):
        """本批无首轮评审快照(first_round) → 自查不适用, 判红。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec(first_round=True))
        self.assertFalse(ok)
        self.assertIn("首轮", why)

    def test_selfcheck_corrupt_cache_red(self):
        """缓存损坏 → 判红(不把「读不出」当成「没记录所以放行」)。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec(corrupt=True))
        self.assertFalse(ok)
        self.assertIn("损坏", why)

    def test_selfcheck_baseline_invalid_red(self):
        """本批基线永久失效(baseline_invalid) → 判红(重跑 pack 不恢复, 只能复评)。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec(baseline_invalid=True))
        self.assertFalse(ok)
        self.assertIn("基线", why)

    def test_selfcheck_increment_none_red(self):
        """增量不可判定(increment=None) → 判红。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec(increment=None))
        self.assertFalse(ok)
        self.assertIn("增量不可判定", why)

    def test_selfcheck_absent_keeps_legacy_verdict(self):
        """字段缺省 → 完全不参与判定(老 trailer 向后兼容), 即使 record 是坏的也不影响。"""
        ok, why = self._decide(120, self.SC_BASE + "\n", selfcheck=self._rec(corrupt=True))
        self.assertTrue(ok, why)
        self.assertNotIn("自查", why)

    def test_selfcheck_field_does_not_pollute_line_count(self):
        """采集面防护: `· 自查 120 行` 不得冒名顶替批 `<N> 行` 声明, 也不得改写真行数比对。

        没有这条防护时 LINES_RE(re.search 取首个 `<N> 行`)会把 `自查 120 行` 当成批声明: 第一例
        (没写批行数、只写自查 120, 实算 120)会被放行成假绿; 第三例(实算 100)失败文案会报成 120。
        """
        no_decl = "Review: S3 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6 · 自查 120 行\n"
        ok, why = self._decide(120, no_decl, selfcheck=self._rec(increment=120))
        self.assertFalse(ok)
        self.assertIn("缺 `<N> 行`", why)
        # 真行数在场: 取的是 120(不是自查的 12), 声明与实算都按真行数判
        ok, why = self._decide(100, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec())
        self.assertFalse(ok)
        self.assertIn("声明 120 行 ≠ 实算 100 行", why)
        ok, _ = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec())
        self.assertTrue(ok)

    def test_new_info_fields_are_recognized_and_not_red(self):
        # 计划 26-12-13-1355 D8/D14: `· 复评后修 N 行` 与 `· 落后 N`(含不可核实)都是信息字段, 不判红;
        # 复评后修的值含「行」, 采批行数前必须剔除, 否则顶替 `<N> 行`。
        base = "Review: S3 · 120 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · 基 a1b2c3d4e5f6"
        ok, why = self._decide(120, base + " · 复评后修 5 行 · 落后 3 · 轮 2\n")
        self.assertTrue(ok, why)
        ok, why = self._decide(120, base + " · 复评后修 5 行 · 落后 不可核实 · 轮 2\n")
        self.assertTrue(ok, why)
        # 没写批行数、只写复评后修 5 行: 必须报缺 `<N> 行`, 不得把 5 当批声明放行
        no_decl = "Review: S3 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6 · 复评后修 120 行\n"
        ok, why = self._decide(120, no_decl)
        self.assertFalse(ok)
        self.assertIn("缺 `<N> 行`", why)
        # 信息字段的正则可在模块里取到(闸门认字段的钉子)
        mod = _load_trace()
        self.assertIsNotNone(mod.REREVIEW_FIX_RE.search("· 复评后修 5 行"))
        self.assertIsNotNone(mod.BEHIND_RE.search("· 落后 3"))
        self.assertIsNotNone(mod.BEHIND_RE.search("· 落后 不可核实"))

    # ---- 2026-11-29 评审补: base_hash 漂移 / 类型守卫 / 在场收窄 / 离行不判红 / 优先级 / 共存 / 缓存守卫 ----

    def test_selfcheck_record_base_hash_mismatch_red(self):
        """记录 base_hash ≠ 闸门现算 batch_hash: 记录描述的不是当前树(评审后又有改动) → 判红。

        判据落在 decide/_selfcheck_fail 内, 直调即钉; 文案须含「记录对应的树不是当前批」与重跑出路。
        """
        ok, why = self._decide(
            120,
            self.SC_BASE + " · 自查 12 行\n",
            base_hash="a1b2c3d4e5f6",
            selfcheck=self._rec(base_hash="ffffffffffff"),
        )
        self.assertFalse(ok)
        self.assertIn("记录对应的树不是当前批", why)
        self.assertIn("重跑 commands run review.pack", why)
        # 记录基哈希与闸门一致时照常放行(正面: 比对不是无条件拒绝)
        ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", base_hash="a1b2c3d4e5f6", selfcheck=self._rec())
        self.assertTrue(ok, why)

    def test_selfcheck_increment_non_int_type_red_without_crash(self):
        """increment 类型守卫: bool(True 是 int 子类)/float/字符串 → 增量不可判定红, 不抛 TypeError。"""
        for bad in (True, False, "5", 1.5, {"n": 12}):
            ok, why = self._decide(120, self.SC_BASE + " · 自查 12 行\n", selfcheck=self._rec(increment=bad))
            self.assertFalse(ok, f"{bad!r} 应判红")
            self.assertIn("增量不可判定", why)
            self.assertIn("重跑 commands run review.pack", why)

    def test_selfcheck_missing_dot_shape_red(self):
        """漏 `·` 分隔符的 `自查 12 行` → 形状红(在场判定放宽到行内含 `自查`)。"""
        ok, why = self._decide(120, self.SC_BASE + " 自查 12 行\n", selfcheck=self._rec())
        self.assertFalse(ok)
        self.assertIn("形状不对", why)
        # 采集面同口径: 只有 `自查 120 行`(无批 `<N> 行`)时它被剔除, 不得冒名顶替批行数
        no_decl = "Review: S3 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 a1b2c3d4e5f6 自查 120 行\n"
        ok, why = self._decide(120, no_decl, selfcheck=self._rec(increment=120))
        self.assertFalse(ok)
        self.assertIn("缺 `<N> 行`", why)

    def test_selfcheck_scope_word_not_misread(self):
        """范围描述里的「自查」不是字段: `自查判据` / `自查通道修复` 不拉进机检, 不误判形状红。

        传 corrupt 记录: 若在场判定过宽(只要行内含 `自查`), 会进 _selfcheck_fail 判红 —— 本用例
        即锁住收窄后的在场正则(自查后须紧跟数字/`?`/以「行」收尾)。
        """
        for body in (
            "Review: 自查判据 · 120 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · 基 a1b2c3d4e5f6\n",
            "Review: 自查通道修复 · 120 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · 基 a1b2c3d4e5f6\n",
        ):
            ok, why = self._decide(120, body, selfcheck=self._rec(corrupt=True))
            self.assertTrue(ok, why)
            self.assertNotIn("自查", why)  # 通过说明不带自查, 证明未进自查通道

    def test_selfcheck_offline_line_ignored(self):
        """写到 Review 行之外的 `· 自查 12 行` 不参与机检、也不判红(不是合法声明, 机检无收益)。"""
        ok, why = self._decide(120, self.SC_BASE + "\n· 自查 12 行\n", selfcheck=self._rec(corrupt=True))
        self.assertTrue(ok, why)

    def test_selfcheck_blocker_priority_over_missing_or_corrupt_record(self):
        """blocker 判据先于记录检查: blocker 1 + 无记录 / corrupt 记录, 文案都必须落在 blocker。"""
        msg = "Review: S3 · 120 行 · blocker 1 · 修 1 · 入池 0 · 检 1/1 · 基 a1b2c3d4e5f6 · 自查 12 行\n"
        for rec in (None, self._rec(corrupt=True)):
            ok, why = self._decide(120, msg, selfcheck=rec)
            self.assertFalse(ok)
            self.assertIn("blocker", why)
            self.assertNotIn("无 pack 快照记录", why)
            self.assertNotIn("损坏", why)

    def test_selfcheck_zero_increment_passes(self):
        """0/0 边界: 声明 0 行且 pack 现算增量 0 → 放行(不是「假字段」)。"""
        ok, why = self._decide(120, self.SC_BASE + " · 自查 0 行\n", selfcheck=self._rec(increment=0))
        self.assertTrue(ok, why)
        self.assertIn("自查 0 行", why)

    def test_selfcheck_after_rereview_is_red_whatever_the_order(self):
        """`· 自查` 只在没有复评轮时有效(计划 26-12-13-1355 D6): `· 轮 2` + `· 自查` 判红 —— 本用例原先钉的
        是「轮 2 + 自查 12 行能通过」, 复评封顶后翻过来: 复评后的发现修完直接收批, trailer 不带自查字段。
        字段先后顺序与 `· 齐平` 同现都不影响; 原因写「复评后收批不带自查字段」并给删字段的出路, 不落成
        blocker 那条(本例 blocker 0), 也不再叫人去重派复评。"""
        for msg in (
            self.SC_BASE + " · 轮 2 · 自查 12 行 · 齐平 abcdef12\n",
            self.SC_BASE + " · 自查 12 行 · 轮 2\n",
            self.SC_BASE + " · 轮 3 · 自查 0 行\n",
        ):
            ok, why = self._decide(120, msg, selfcheck=self._rec())
            self.assertFalse(ok, msg)
            self.assertIn("复评后收批不带自查字段", why)
            self.assertIn("删掉 `· 自查` 字段", why)
            self.assertNotIn("必须再评一轮", why)
            self.assertNotIn("重派复评", why)
            self.assertIsNone(self.mod.flush_field_warn(msg))  # 齐平仍是弱字段, 不因它报 warn

    def test_selfcheck_round_one_explicit_still_passes(self):
        """轮数缺省与显式 `· 轮 1` 都是首轮后: 自查照常机检放行(通过说明带自查行数), `· 齐平` 同现无 [warn]。"""
        for msg in (
            self.SC_BASE + " · 自查 12 行 · 齐平 abcdef12\n",
            self.SC_BASE + " · 轮 1 · 自查 12 行 · 齐平 abcdef12\n",
            self.SC_BASE + " · 齐平 abcdef12 · 自查 12 行\n",
        ):
            ok, why = self._decide(120, msg, selfcheck=self._rec())
            self.assertTrue(ok, why)
            self.assertIn("自查 12 行", why)
            self.assertIsNone(self.mod.flush_field_warn(msg))

    def test_round_field_has_no_upper_bound(self):
        """`· 轮 R` 的值只查形状(整数 ≥ 1), 不设硬上限: 评审后又改了可评内容逼出的补轮不在本计划处理,
        硬上限会造出新的死路。不带 `· 自查` 时轮 2 / 轮 5 照常放行。"""
        for round_no in (2, 3, 5):
            ok, why = self._decide(120, self.SC_BASE + f" · 轮 {round_no}\n")
            self.assertTrue(ok, why)

    def test_selfcheck_after_rereview_wins_over_blocker_rule(self):
        """复评后 + `blocker N` ≥ 1 + `· 自查`(首轮修过 blocker、复评后收批的批最容易写成这样): 报的是
        「复评后收批不带自查字段」而不是 blocker 那条 —— 按 blocker 报会把人引去再评一轮, 而正路是
        删掉该字段直接收批。"""
        msg = "Review: S3 · 120 行 · blocker 1 · 修 2 · 入池 0 · 检 2/2 · 基 a1b2c3d4e5f6 · 轮 2 · 自查 12 行\n"
        ok, why = self._decide(120, msg, selfcheck=self._rec())
        self.assertFalse(ok)
        self.assertIn("复评后收批不带自查字段", why)
        self.assertNotIn("必须再评一轮", why)
        self.assertNotIn("本批有 blocker 修复", why)
        # 同一份 trailer 去掉 `· 自查` 就是复评后收批的合法形态(首轮修过 blocker 也放行)
        ok, why = self._decide(120, msg.replace(" · 自查 12 行", ""))
        self.assertTrue(ok, why)
        self.assertNotIn("自查", why)

    def test_snapshot_guard_small_cache_ok(self):
        """缓存守卫正面: 仓库内正常小缓存 → 不拦截(False), 允许后续正常解析。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cache = root / ".review-cache"
            cache.mkdir()
            (cache / "snapshot.json").write_text('{"entries": []}', encoding="utf-8")
            self.assertFalse(self.mod._snapshot_unsafe(root))
            # 文件不存在是「无记录」不是「损坏」: 守卫同样放行
            self.assertFalse(self.mod._snapshot_unsafe(root / "absent"))

    def test_snapshot_guard_oversize_blocks(self):
        """缓存守卫负面: 同路径写成 > 8 MiB(字面量, 不跟常量走) → True; 把上限改大即会红。"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cache = root / ".review-cache"
            cache.mkdir()
            with open(cache / "snapshot.json", "wb") as fh:
                fh.truncate(8 * 1024 * 1024 + 1)  # 8 MiB 上限的字面量钉面: 常量改大时本用例必须红
            self.assertTrue(self.mod._snapshot_unsafe(root))

    def test_generated_and_bookkeeping_are_not_counted(self):
        self.assertFalse(self._counted("memory-bank/pitfalls/_index.md"))
        self.assertFalse(self._counted("memory-bank/tasks/26-11-06-x.md"))
        self.assertFalse(self._counted("memory-bank/active-context/26-11-06-0000-x.md"))
        self.assertFalse(self._counted("memory-bank/testing/baselines/26-11-06-0000-x.md"))
        self.assertFalse(self._counted("memory-bank/testing/real-baselines/26-11-21-0446-real-rm11-sliceA.md"))
        # 26-12-22-0138 D9: full 轮自动采集生成物不计评审行/不进基哈希
        self.assertFalse(self._counted("memory-bank/testing/test-selection-map.json"))
        self.assertFalse(self._counted("memory-bank/reports/attachments/legacy-review4/route-R1.json"))
        self.assertFalse(self._counted("memory-bank/reports/attachments/legacy-review4/route-R1-notes.md"))
        self.assertTrue(self._counted("memory-bank/reports/attachments/26-10-31-2346-fx-research-notes.md"))
        self.assertTrue(self._counted("memory-bank/conventions/collaboration.md"))
        self.assertTrue(self._counted("src/auto_qb/core/rules.py"))

    def _counted(self, path: str) -> bool:
        # 排除面判定已收编 review_content 单点(2026-11-11), 闸门不再转出 _counted —— 直接测共享实现
        return _load_content()._counted(path)


class TraceGateTest(unittest.TestCase):
    """端到端: 临时仓库里真跑脚本 —— 验锚点推进(漏评的提交滚进下一批)与退出码。

    带 `Review:` trailer 的消息文件统一申报与闸门同源现算的 `· 基`(review_content.batch_base_hash,
    锚点=trace.anchor_commit): 一致才放行 —— 计划 26-11-08-1240 D6; 申报行数按 _append 的实算写。
    """
    @classmethod
    def setUpClass(cls):
        cls.trace = _load_trace()
        cls.content = _load_content()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="trace_gate_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self._git("init")
        self._git("config", "user.email", "t@example.test")
        self._git("config", "user.name", "t")
        (self.tmp / "app.py").write_text("A = 1\n", encoding="utf-8")
        self._commit("base")

    def _git(self, *args: str) -> str:
        proc = subprocess.run(["git", *args], cwd=self.tmp, capture_output=True, text=True, encoding="utf-8")
        assert proc.returncode == 0, f"git {args}: {proc.stderr}"
        return proc.stdout.strip()

    def _batch_hash(self) -> str:
        """当前批(锚点→工作树)的基哈希 —— 与闸门同源实现现算(D6: 申报值必须来自它)。"""
        return self.content.batch_base_hash(self.tmp, self.trace.anchor_commit(self.tmp))

    def _commit(self, msg: str) -> None:
        self._git("add", "-A")
        self._git("commit", "-m", msg)

    def _msg(self, text: str) -> Path:
        """消息文件放 `.git/` 下 —— 与真实约定路径同款(git 不把 .git 内容算进改动清单)。"""
        path = self.tmp / ".git" / "MSG.txt"
        path.write_text(text, encoding="utf-8")
        return path

    def _append(self, lines: int) -> None:
        """增量追加(不是重写): 重写会让"本批"变成删+增, 把行数算成两倍。"""
        path = self.tmp / "app.py"
        start = getattr(self, "_n", 0)
        add = "".join(f"X{start + i} = {i}\n" for i in range(lines))
        path.write_text(path.read_text(encoding="utf-8") + add, encoding="utf-8")
        self._n = start + lines

    def test_small_batch_without_trailer_blocks(self):
        """D9: 50 行下限退役 —— 10 行的小改没有 trailer 也拦(可评行数 >0 一律要评)。

        rc=3 待评审(2026-11-19): 预跑降级不拦, commit 照拦 —— 无评审主张 ≠ 真违规(rc=1)。
        """
        self._append(10)
        proc = _run_trace(self.tmp, self._msg("小改\n"))
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertIn("未留痕", proc.stdout)

    def test_zero_reviewable_lines_bookkeeping_only_is_silent(self):
        """实算恒 0(仅记账类) → 静默通过(D9 后仅剩的静默面)。"""
        tasks = self.tmp / "memory-bank" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "note.md").write_text("记账\n", encoding="utf-8")
        proc = _run_trace(self.tmp, self._msg("记账\n"))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")  # v3 契约: 通过即静默

    def test_above_floor_without_trailer_blocks(self):
        self._append(60)
        proc = _run_trace(self.tmp, self._msg("改了一堆\n"))
        self.assertEqual(proc.returncode, 3)  # rc=3 待评审(2026-11-19): 无评审主张 ≠ 真违规
        self.assertIn("未留痕", proc.stdout)

    def test_trailer_with_matching_count_passes(self):
        """行数相符 + `· 基` 与闸门重算一致 → rc=0(D6 一致放行的端到端面)。"""
        self._append(60)
        msg = f"改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_trailer_with_wrong_count_blocks(self):
        self._append(60)
        msg = f"改\n\nReview: 本批 · 30 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("≠ 实算", proc.stdout)

    def test_missing_base_hash_blocks(self):
        """D6: `· 基` 必填 —— 其余字段齐全但缺基, 判红。"""
        self._append(60)
        proc = _run_trace(self.tmp, self._msg("改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0\n"))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("基", proc.stdout)

    def test_base_hash_mismatch_blocks_with_rerun_hint(self):
        """D6: 评审后工作树又改一行 → 申报的 基 已过期, 闸门重算必不一致 → 判红并给出路。"""
        self._append(60)
        stale = self._batch_hash()
        path = self.tmp / "app.py"
        path.write_text(path.read_text(encoding="utf-8") + "EXTRA = 1\n", encoding="utf-8")  # 评审后又有新改动
        msg = f"改\n\nReview: 本批 · 61 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {stale}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(stale, proc.stdout)
        self.assertIn("重跑", proc.stdout)
        self.assertIn("去向行", proc.stdout)  # 出路按去向行定去留, 不再写死「补一轮复评」
        self.assertNotIn("复评", proc.stdout)

    def test_sensitive_batch_with_trailer_and_matching_base_passes(self):
        """敏感面 x 基比对(端到端): 敏感路径在场 + trailer 齐全 + 基与闸门同源现算一致 -> 放行。

        敏感面强制的是「必须评」而非「必红」(decide 纯判定面已有); 这里补闸门真跑面: 敏感检测来自
        numstat/untracked 的文件路径标记词, 基由 main 用 review_content 现算(含未跟踪可评文件)传入
        decide 比对 —— 敏感面批若被跳过基比对或哈希算错, 本用例红。
        """
        (self.tmp / "auth_mod.py").write_text("A = 1\n" * 5, encoding="utf-8")
        msg = f"改\n\nReview: auth · 5 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_review_skip_on_new_commit_blocks(self):
        """D8: 新提交写 Review-Skip → 判红, 理由再充分也不放行(豁免已退役)。"""
        self._append(10)
        proc = _run_trace(self.tmp, self._msg("小改\n\nReview-Skip: 仅措辞微调, 无行为变化, 风险为零\n"))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("豁免已退役", proc.stdout)

    def test_sensitive_batch_without_claim_is_pending_rc3(self):
        """敏感面 + 无评审主张 → rc=3 待评审(2026-11-19)。

        敏感面强制的是「必须评」而非「必红」; 预跑时刻评审必然尚未发生 —— 与「写了主张但
        不符」(rc=1)分开表达, 分类判据 = 消息里有无任何评审主张, 不做失败文案字符串匹配。
        行首标记同分支输出: 经引擎的消费面(run.py 归一化 rc)按标记识别, gate 预跑靠它降级。
        """
        (self.tmp / "auth_mod.py").write_text("A = 1\n" * 5, encoding="utf-8")
        proc = _run_trace(self.tmp, self._msg("改了鉴权\n"))
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertIn("安全敏感面", proc.stdout)
        self.assertIn("评审留痕[待评审]:", proc.stdout)

    def test_zero_line_sensitive_batch_without_claim_is_pending_rc3(self):
        """0 行批触敏感面仍须 `Review:` trailer(D11 收窄后保留), 端到端经 sensitive_hit/main: 未跟踪的空
        auth.py 实算 0 行, 路径词命中 -> 不走 0 行静默短路, 无评审主张 -> rc=3 待评审并点名路径; 写全字段
        trailer -> rc=0(敏感面强制的是「必须评」而非「必红」)。"""
        (self.tmp / "auth.py").write_text("", encoding="utf-8")
        proc = _run_trace(self.tmp, self._msg("加了个空壳\n"))
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertIn("安全敏感面", proc.stdout)
        self.assertIn("auth.py", proc.stdout)
        msg = f"评\n\nReview: 空壳 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")

    def test_zero_line_binary_marker_without_trailer_rc3(self):
        """2026-12-13 评审交回 major 端到端: 二进制密钥库 credentials.db 实算 0 行, 扩展名不在旧
        代码配置清单 -> 旧逻辑判不敏感, 闸门走 0 行静默窗无 trailer 放行。补密钥库扩展名后 rc=3
        待评审并点名路径; 写全字段 trailer 且基一致 -> rc=0。"""
        (self.tmp / "credentials.db").write_bytes(b"\x00\x01\x02\xff\x00" * 32)
        proc = _run_trace(self.tmp, self._msg("加了个密钥库\n"))
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertIn("安全敏感面", proc.stdout)
        self.assertIn("credentials.db", proc.stdout)
        msg = f"评\n\nReview: 密钥库 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")

    def test_zero_line_document_archive_marker_without_trailer_rc3(self):
        """2026-12-13 评审交回 minor 端到端: 文档/归档扩展名已从 MEDIA_EXTENSIONS 移出, passwords.xlsx /
        secrets.zip 这类带标记词的 0 行文件不再走 0 行静默窗 —— 无 trailer rc=3 点名路径, 带全字段
        trailer 且基一致 -> rc=0。"""
        (self.tmp / "passwords.xlsx").write_bytes(b"PK\x03\x04\x00\x01\x02" * 16)
        (self.tmp / "secrets.zip").write_bytes(b"PK\x03\x04\x00\x01\x02" * 16)
        proc = _run_trace(self.tmp, self._msg("加两个文档归档\n"))
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertIn("安全敏感面", proc.stdout)
        self.assertIn("passwords.xlsx", proc.stdout)
        self.assertIn("secrets.zip", proc.stdout)
        msg = f"评\n\nReview: 文档归档 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")

    def test_scan_note_reaches_gate_output(self):
        """2026-12-13 评审交回 minor 端到端: 未跟踪超 8 MiB 截断时 note 必须透到闸门输出, 不静默
        等于不敏感(不传 note 的直调面仍静默, 由 SensitiveSurfaceTest 钉)。"""
        limit = self.content.SENSITIVE_SCAN_BYTE_LIMIT
        filler = b"x = 1\n" * (limit // 6 + 1)  # 略超上限
        (self.tmp / "big.py").write_bytes(filler)
        proc = _run_trace(self.tmp, self._msg("大文件\n"))
        self.assertIn("敏感面扫描截断", proc.stdout)
        self.assertIn("big.py", proc.stdout)

    def test_gate_and_pack_report_same_sensitive_surface(self):
        """闸门与 pack 同值(D11: 两处共用 review_content.sensitive_batch): 新增行关键词(路径不含标记词)
        在 pack 亮敏感面, 闸门无主张时点名同一路径; 同一句写进 md 就两处都不亮。"""
        self._append(3)
        path = self.tmp / "app.py"
        path.write_text(path.read_text(encoding="utf-8") + 'PASSWORD_HASH = "x"\n', encoding="utf-8")
        pack = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(pack.returncode, 0, pack.stderr)
        self.assertEqual(_line_of(pack.stdout, "安全敏感面:"), "安全敏感面: app.py")
        proc = _run_trace(self.tmp, self._msg("改\n"))
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertIn("触碰安全敏感面: app.py", proc.stdout)
        self.assertNotIn("未留痕", proc.stdout)
        path.write_text("A = 1\n", encoding="utf-8")  # 撤掉代码里的那一行
        (self.tmp / "notes.md").write_text("password = 'doc'\n", encoding="utf-8")  # 同一句写进文档
        pack = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(pack.returncode, 0, pack.stderr)
        self.assertEqual(_line_of(pack.stdout, "安全敏感面:"), "安全敏感面: 无")
        proc = _run_trace(self.tmp, self._msg("改\n"))
        self.assertEqual(proc.returncode, 3, proc.stdout)  # 仍有 1 行可评改动, 照样待评审
        self.assertIn("未留痕", proc.stdout)
        self.assertNotIn("安全敏感面", proc.stdout)

    def test_historical_skip_still_anchors_without_retroaction(self):
        """D8 回归: 历史 Review-Skip 提交在锚点 walk 照旧识别(不追溯重判) —— 它之后的无 trailer
        提交照常连坐滚进下一批(5+10=15 行); 申报实算 15 行 + 同源 基 → 放行。若锚点没识别 Skip,
        批会只算工作树 10 行, 行数与哈希都对不上。"""
        self._append(30)
        self._commit("老豁免批\n\nReview-Skip: 历史豁免, 退役前入库\n")
        skip_sha = self._git("rev-parse", "HEAD")
        self._append(5)
        self._commit("无 trailer 的中间提交\n")
        self._append(10)
        self.assertEqual(self.trace.anchor_commit(self.tmp), skip_sha)  # Skip 照旧推进锚点
        msg = f"新批\n\nReview: 新批 · 15 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_anchor_advances_so_skipped_commits_roll_forward(self):
        self._append(30)
        self._commit("第一批\n\nReview: 第一批 · 30 行 · blocker 0 · 修 0 · 入池 0\n")
        self._append(20)
        self._commit("漏评的一笔\n")  # 20 行, 没写 trailer: 锚点停在第一批
        self._append(40)
        proc = _run_trace(self.tmp, self._msg("第三笔\n"))
        self.assertEqual(proc.returncode, 3)  # 无评审主张 → 待评审(2026-11-19); 连坐计数断言在下一行
        self.assertIn("60 行", proc.stdout)  # 20 + 40: 漏评的那笔被下一批连坐

    def test_unborn_head_repo_skips_gracefully(self):
        """unborn HEAD(新仓库零提交): rev-parse HEAD 失败按空串容忍 -> 「无批可言」rc=0。

        评审一轮 major(2026-11-11): 收编搬移时 HEAD 探测曾被 _git_text 的 fail-fast 变成 rc=2 崩溃,
        main 的「仓库还没有任何提交」跳过分支成死代码 —— 旧闸门 _git 不查 rc 的容忍语义必须保住。
        """
        r = self.tmp / "unborn_repo"
        r.mkdir()
        subprocess.run(["git", "init"], cwd=r, check=True, capture_output=True)
        proc = _run_trace(r)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("无批可言", proc.stdout)

    def test_cold_start_counts_worktree_only(self):
        """冷启动(历史里一条 Review: 都没有)时锚点退化为 HEAD —— 只算工作树, 不追溯全历史。

        这是有意接受的边界: 追溯全历史会让"第一次提交"要求评审整棵仓库。落地后第一笔带 trailer
        的提交即建立锚点, 此后一律按锚点滚进。申报 20 行 + 同源 基: 若批被错误算成 50(把上一笔
        已提交的 30 行追溯进来), 行数与哈希都会对不上判红。
        """
        self._append(30)
        self._commit("冷启动前的一笔\n")
        self._append(20)
        msg = f"冷启动后的一笔\n\nReview: 冷启动批 · 20 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)  # 只算 20 行, 未把前一笔 30 行算进来

    def test_reviewed_commit_moves_the_anchor(self):
        self._append(60)
        self._commit("第一批\n\nReview: 第一批 · 60 行 · blocker 0 · 修 0 · 入池 0\n")
        self._append(5)  # 新一批只有 5 行 —— 锚点已前进, 不该被上一批的行数拖累
        msg = f"小补\n\nReview: 小补 · 5 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_merge_with_stale_branch_tip_does_not_pollute_the_batch(self):
        """合并拓扑(issue 26-11-08-0903): 侧分支 tip 带 trailer 且基线旧时, 锚点不遮蔽主线、
        树差不把分支已评内容算进本批 —— 逐笔计数只算主线新增 + 工作树。

        复刻事故形态: 锚点 b3(60 行已评) → 侧分支从 b3 切出、tip 带自己的 trailer、改**独立文件**
        (干净合并, 与 26-11-08 实证的事故同形态) → 主线继续推进(已评 c4) → 合并分支 → 工作树 20 行
        新批。平铺锚点/树差算法下锚点取到主线 c4(比 c5 新), 树差把分支 c5 的 30 行整支重复计入
        (实算 50, 消息无 Review 判红); 修复后实算 = 20(工作树; 干净合并的 remerge-diff = 0),
        申报 20 行 + 同源 基(锚点=c4)放行 —— 若行数被算成 110, 声明与哈希都会对不上。
        """
        self._append(60)
        self._commit("b3\n\nReview: b3 · 60 行 · blocker 0 · 修 0 · 入池 0\n")
        self._git("checkout", "-b", "side")
        (self.tmp / "side.py").write_text("S = 1\n" * 30, encoding="utf-8")
        self._commit("c5(侧分支)\n\nReview: 侧分支 · 30 行 · blocker 0 · 修 0 · 入池 0\n")
        self._git("checkout", "master")
        self._append(60)
        self._commit("c4(主线)\n\nReview: 主线 · 60 行 · blocker 0 · 修 0 · 入池 0\n")
        self._git("merge", "--no-edit", "-q", "side")  # 分支侧内容已随 c5 trailer 评过(独立文件, 干净合并)
        self._append(20)  # 本批: 只有工作树 20 行
        msg = f"新批\n\nReview: 新批 · 20 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertNotIn("110", proc.stdout)

    def test_untrailered_side_commit_rolled_into_next_batch(self):
        """连坐对侧分支同样成立(评审二轮 major): 无 trailer 的侧分支提交被干净合并后,
        其内容必须按自身 diff 计入下一批 —— 不允许「主线+remerge」口径把它整类漏计(假绿)。

        与上一条同拓扑, 唯一差异: 侧分支 c5 不写 trailer。修复后实算 = 30(侧支自身 diff)
        + 20(工作树) = 50 ≥ 下限, 无 trailer 判红(rc=3 待评审: 预跑不拦, commit 照拦)。
        """
        self._append(60)
        self._commit("b3\n\nReview: b3 · 60 行 · blocker 0 · 修 0 · 入池 0\n")
        self._git("checkout", "-b", "side")
        (self.tmp / "side.py").write_text("S = 1\n" * 30, encoding="utf-8")
        self._commit("漏评的侧分支提交\n")
        self._git("checkout", "master")
        self._append(60)
        self._commit("c4(主线)\n\nReview: 主线 · 60 行 · blocker 0 · 修 0 · 入池 0\n")
        self._git("merge", "--no-edit", "-q", "side")
        self._append(20)
        proc = _run_trace(self.tmp, self._msg("新批\n"))
        self.assertEqual(proc.returncode, 3, proc.stdout)  # 无评审主张 → 待评审(2026-11-19)
        self.assertIn("50 行", proc.stdout)

    def test_post_marker_skips_recheck_and_is_consumed(self):
        """合流复跑(commit.py 写的 `.git/review_trace_post`)不再对行数, 且标记用后即删。

        ! 这个标记**不能走环境变量**: 闸门里会跑 pytest, 子进程继承 env, 会把"跑闸门脚本并断言它
        判红"的自测全部变成 0(2026-11-06 提交复跑轮真实撞到, 三条自测齐红)。
        """
        self._append(200)
        marker = self.tmp / ".git" / "review_trace_post"
        marker.write_text("deadbeef", encoding="utf-8")
        proc = _run_trace(self.tmp)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertFalse(marker.exists(), "标记应被消费掉, 否则下一次提交会静默跳过检查")

    def test_post_marker_short_circuits_before_base_check(self):
        """复跑短路先于基比对(D6 语义确认): 标记在场时直接 rc=0 —— 即使消息带 `Review:` trailer 且
        `· 基` 故意给错, 也走不到 decide 的基哈希比对(合流复跑那次验的是合并后的树, 行数与基都已对过,
        再算只会把 rebase 进来的远端提交算成本批假红)。标记照旧一次性消费。"""
        self._append(60)
        marker = self.tmp / ".git" / "review_trace_post"
        marker.write_text("deadbeef", encoding="utf-8")
        msg = "改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 000000000000\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertFalse(marker.exists(), "标记应被消费掉, 否则下一次提交会静默跳过检查")

    def test_post_commit_rerun_does_not_recheck(self):
        self._append(60)
        self._commit("第一批\n\nReview: 第一批 · 60 行 · blocker 0 · 修 0 · 入池 0\n")
        proc = _run_trace(self.tmp)  # 无 --message-file → 退到 HEAD 消息 = 提交后复跑
        self.assertEqual(proc.returncode, 0, proc.stdout)
        # 落点 4(0441): HEAD 回退不再静默 —— 亮出实算行数(已提交 → 锚点==HEAD → 实算 0), 判定不变
        self.assertIn("未给消息文件", proc.stdout)
        self.assertIn("实算 0 行", proc.stdout)

    # ---- 0 行二进制批 x 基比对(issue 26-11-08-1701, 方案 A): 带 trailer 的 0 行批不走短路 ----

    def test_tracked_binary_replacement_with_trailer_base_mismatch_blocks(self):
        """tracked 二进制原位替换: numstat 计 0 行, 但批带 trailer 时不短路 —— 替换必改 blob,
        diff 文本的 `index <旧>..<新>` 行随之变, 基哈希动 → 评审时点的旧基判红并给出路; 新基放行。"""
        (self.tmp / "img.png").write_bytes(b"PNG\x00old-bytes")
        self._commit("加 tracked 二进制\n")
        stale = self._batch_hash()
        (self.tmp / "img.png").write_bytes(b"PNG\x00REPLACED-bytes")
        fresh = self._batch_hash()
        self.assertNotEqual(fresh, stale)  # 前置自证: 二进制替换确实动了基哈希(index blob 行)
        msg = f"换图\n\nReview: 换图 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {stale}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(stale, proc.stdout)
        self.assertIn("重跑", proc.stdout)
        self.assertIn("去向行", proc.stdout)
        msg = f"换图\n\nReview: 换图 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {fresh}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_untracked_binary_with_trailer_caught_by_base(self):
        """untracked 二进制(闸门按 0 行计、基哈希按原文字节入)带 trailer: 评审时点基 → 加文件后判红; 新基放行。"""
        stale = self._batch_hash()
        (self.tmp / "fresh.bin").write_bytes(b"\x00\x01binary payload")
        msg = f"加包\n\nReview: 加包 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {stale}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(stale, proc.stdout)
        msg = f"加包\n\nReview: 加包 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_zero_line_bookkeeping_with_trailer_passes(self):
        """0 行批带 trailer 的合法场景不误红(方案 A 已知代价面的正面): 纯记账类改动实算 0 且不入
        基哈希 → 申报 `0 行` + pack 时点的基与提交时点重算一致 → 放行。"""
        base_hash = self._batch_hash()
        tasks = self.tmp / "memory-bank" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "note.md").write_text("记账\n", encoding="utf-8")
        self.assertEqual(self._batch_hash(), base_hash)  # 记账不入哈希, 两时点一致
        msg = f"记账\n\nReview: 记账批 · 0 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {base_hash}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)

    # ---- `· 自查 <N> 行` 端到端(计划 26-11-29-0135 D2/D8): 闸门读 pack 写下的快照现算事实 ----

    def test_selfcheck_trailer_accepted_with_pack_increment(self):
        """两轮 pack(首轮立基线 → 追加 5 行)取到「允许」后, trailer 写 `· 自查 5 行` → rc=0。

        端到端钉住 main 的读缓存面与 decide 的自查判据同源: 若 main 不读快照(selfcheck 恒 None)
        或 anchor 取错(读不到本批记录), 这条合法自查会被 fail-closed 判红; 若声明与实算脱钩,
        改口径(如拿本轮 pack 的增量冒充)也会红。
        """
        self._append(10)
        first = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(first.returncode, 0, first.stderr)
        self._append(5)
        second = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("自查通道: 允许", _line_of(second.stdout, "增量:"))
        msg = (f"修\n\nReview: 本批 · 15 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · "
               f"基 {self._batch_hash()} · 自查 5 行\n")
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")  # 通过仍静默(v3 契约不变)

    def test_selfcheck_sensitive_batch_from_pack_allows_selfcheck(self):
        """pack 真写批级敏感面 → 闸门真读同一份缓存 → 敏感面不再否决 `· 自查`(计划 26-12-13-1355 D6):
        两轮 pack 取「允许」, trailer 声明增量与 pack 现算一致 -> rc=0 且静默。

        与上一例同结构, 唯一差异是首轮批里有敏感行: pack 照旧把敏感面记进快照(前置自证),
        闸门读到 sensitive 非空的记录也放行 —— 否决只剩红线与增量/形状/无记录。
        """
        self._append(9)
        path = self.tmp / "app.py"
        path.write_text(path.read_text(encoding="utf-8") + 'SECRET_TOKEN = "x"\n', encoding="utf-8")
        first = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("安全敏感面: app.py", first.stdout)  # 前置自证: pack 真把敏感面算出来了
        self._append(5)
        second = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("自查通道: 允许", _line_of(second.stdout, "增量:"))
        snapshot = json.loads((self.tmp / ".review-cache" / "snapshot.json").read_text(encoding="utf-8"))
        self.assertEqual(snapshot["entries"][-1]["sensitive"], ["app.py"])  # 记录照旧带着敏感面
        msg = (f"修\n\nReview: 本批 · 15 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · "
               f"基 {self._batch_hash()} · 自查 5 行\n")
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")  # 通过仍静默(v3 契约不变)

    def test_selfcheck_without_cache_blocks(self):
        """删掉 .review-cache 后同一份 `· 自查 5 行` trailer → rc=1(fail-closed, 不猜增量)。"""
        self._append(10)
        self.assertEqual(_run_script("pack", "--root", str(self.tmp)).returncode, 0)
        self._append(5)
        self.assertEqual(_run_script("pack", "--root", str(self.tmp)).returncode, 0)
        shutil.rmtree(self.tmp / ".review-cache")
        msg = (f"修\n\nReview: 本批 · 15 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · "
               f"基 {self._batch_hash()} · 自查 5 行\n")
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("fail-closed", proc.stdout)
        self.assertIn("review.pack", proc.stdout)

    def test_selfcheck_corrupt_cache_blocks(self):
        """缓存损坏 → 闸门经 corrupt_record() 判「损坏」(与无记录/增量不可判定分开); 构造器漂移即红。"""
        cache = self.tmp / ".review-cache"
        cache.mkdir()
        (cache / "snapshot.json").write_text("{not-json", encoding="utf-8")
        self._append(5)
        msg = (f"修\n\nReview: 本批 · 5 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · "
               f"基 {self._batch_hash()} · 自查 5 行\n")
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("快照缓存损坏", proc.stdout)

    def test_selfcheck_stale_anchor_record_not_reused(self):
        """锚点过滤负例(2026-11-29 评审 major): 记录落在锚点 A, 带 `Review:` 的提交把锚点推进到 B。

        新批 `· 自查` 必须按 B 找记录 —— A 的记录不得被当成当前批事实(否则重取 entries[-1] 而
        last_entry 失效时本用例仍绿)。断言文案是「无 pack 快照记录」, 且不是 A 记录的「首轮」红。
        """
        self.assertEqual(_run_script("pack", "--root", str(self.tmp)).returncode, 0)  # A 落首轮记录
        self._append(1)
        self._commit("推进锚点\n\nReview: 推进 · 1 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 0123456789ab\n")
        self._append(5)
        msg = (f"修\n\nReview: 本批 · 5 行 · blocker 0 · 修 1 · 入池 0 · 检 1/1 · "
               f"基 {self._batch_hash()} · 自查 5 行\n")
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("无 pack 快照记录", proc.stdout)
        self.assertNotIn("首轮", proc.stdout)  # 不是误用 A 的记录(那会报「只有首轮快照」)

    def test_selfcheck_trailer_after_rereview_blocks(self):
        """复评后收批的 trailer 不带自查字段(端到端): `· 轮 2 · 自查 5 行` → rc=1 且原因写「复评后收批不带
        自查字段」(计划 26-12-13-1355 D6); 同一批去掉 `· 自查` → rc=0 且静默(复评后收批是合法形态)。"""
        self._append(10)
        self.assertEqual(_run_script("pack", "--root", str(self.tmp)).returncode, 0)
        self._append(5)
        second = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("增量: 5 行", _line_of(second.stdout, "增量:"))
        with_selfcheck = (
            f"修\n\nReview: 本批 · 15 行 · blocker 0 · 修 2 · 入池 0 · 检 2/2 · "
            f"基 {self._batch_hash()} · 轮 2 · 自查 5 行\n"
        )
        proc = _run_trace(self.tmp, self._msg(with_selfcheck))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("复评后收批不带自查字段", proc.stdout)
        proc = _run_trace(self.tmp, self._msg(with_selfcheck.replace(" · 自查 5 行", "")))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")

    # ---- 齐平字段弱校验(计划 26-11-07-0201 落点 3): 不强制存在、不验真值, 只查格式; 异常仅 [warn] 不判红

    def test_trailer_without_flush_field_passes_silently(self):
        """缺齐平字段 → 完全静默通过(rc=0 无输出), 现行为不变。"""
        self._append(60)
        msg = f"改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")

    def test_trailer_flush_field_valid_passes_silently(self):
        """`· 齐平 <8hex>` 格式合法 → 静默通过(rc=0 无输出); 与 `· 分面`/`· 派发` 并存时行数/字段解析不被后缀破坏。"""
        self._append(60)
        msg = f"改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()} · 齐平 a7fb3db7\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")
        self._append(350)  # 凑到 410 行: 超上限必须 派发 ≥ 2(0441 D1) —— 分面/齐平作为信息字段同现不碍解析
        big = (
            f"改\n\nReview: 本批 · 410 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()}"
            " · 派发 2 · 分面 · 齐平 0123abcd\n"
        )
        proc = _run_trace(self.tmp, self._msg(big))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(proc.stdout.strip(), "")

    def test_trailer_flush_field_invalid_warns_but_passes(self):
        """格式异常(非 8 位 hex) → 打一行 [warn] 但 rc=0 放行; 绝不因齐平字段判红。"""
        self._append(60)
        msg = f"改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()} · 齐平 xyz\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("[warn]", proc.stdout)
        self.assertIn("8位", proc.stdout)
        self.assertNotIn("评审留痕: ", proc.stdout)  # 判红失败行的形状, 不该出现
        # 另一形态: 出现了字段但 hash 缺失/超长, 同样只 warn
        msg = f"改\n\nReview: 本批 · 60 行 · blocker 0 · 修 0 · 入池 0 · 检 0/0 · 基 {self._batch_hash()} · 齐平 a7fb3db71\n"
        proc = _run_trace(self.tmp, self._msg(msg))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("[warn]", proc.stdout)


class HandoffFindingsTest(unittest.TestCase):
    """findings 台账内核(计划 26-11-29-0639 B1): 批键派生 / 合并去重 / 引文校验 / 裁决 / 计数。"""

    ANCHOR = "0123456789abcdef0123456789abcdef01234567"
    A12 = ANCHOR[:12]

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.app = self.root / "src" / "app.py"
        self.app.parent.mkdir(parents=True)
        self.app.write_text(
            "line one\nline two\nline three\nline four\nline five\nline six\nline seven\nline eight\n",
            encoding="utf-8",
        )
        self.batch = self.root / ".review-cache" / "findings" / self.A12
        self.ledger_path = self.batch / "control" / "ledger.json"
        self._write_snapshot(self.ANCHOR)

    def tearDown(self):
        self._tmp.cleanup()

    # ---- fixture helpers

    def _write_snapshot(self, anchor: str) -> None:
        path = self.root / ".review-cache" / "snapshot.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"entries": [{
                "anchor": anchor,
                "base_hash": "abc123abc123"
            }]}, ensure_ascii=False),
            encoding="utf-8",
        )

    def _write_inbox(self, run: int, face: str, findings: list) -> Path:
        inbox = self.batch / f"r{run}" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        path = inbox / f"findings-{face}.json"
        path.write_text(json.dumps(findings, ensure_ascii=False), encoding="utf-8")
        return path

    def _finding(
        self,
        quote: str = "line two",
        line: int = 2,
        severity: str = "major",
        claim: str = "问题一句话",
        relevance: str = "相关",
        fix: str = "修法一句话"
    ) -> dict:
        return {
            "file": "src/app.py",
            "line": line,
            "quote": quote,
            "severity": severity,
            "claim": claim,
            "relevance": relevance,
            "fix": fix,
        }

    def _handoff(self, *args: str) -> subprocess.CompletedProcess:
        return _run_handoff(*args, "--root", str(self.root))

    def _ledger(self) -> dict:
        return json.loads(self.ledger_path.read_text(encoding="utf-8"))

    def _write_ledger(self, ledger: dict) -> None:
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1), encoding="utf-8")

    def _set_post(self, run: str, state: str) -> None:
        ledger = self._ledger()
        ledger["runs"].setdefault(run, {"kind": "review", "faces": [], "void": False})
        ledger["runs"][run]["verify"] = {"post": state}
        self._write_ledger(ledger)

    # ---- ingest

    def test_first_ingest_creates_ledger_and_assigns_ids(self):
        self._write_inbox(1, "正确性", [self._finding()])
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[PASS] F1 src/app.py:2 [major]", proc.stdout)
        self.assertIn("汇总:", proc.stdout)

        ledger = self._ledger()
        self.assertEqual(ledger["anchor"], self.ANCHOR)
        self.assertEqual(ledger["base_hash"], "abc123abc123")
        run = ledger["runs"]["r1"]
        self.assertEqual(run["kind"], "review")
        self.assertEqual(run["faces"], ["正确性"])
        self.assertFalse(run["void"])
        self.assertNotIn("verify", run, "ingest 不得伪造 verify 字段(B2 才写)")

        finding = ledger["findings"][0]
        self.assertEqual(finding["id"], "F1")
        self.assertEqual(finding["run"], "r1")
        self.assertEqual(finding["merged"], 1)
        self.assertEqual(finding["claims"], ["问题一句话"])
        self.assertEqual(finding["verdict"]["state"], "pass")
        self.assertTrue(finding["verdict"]["at"])
        # 入账即带初值处置(计划 26-12-13-1355 D12): 相关 + major -> fix, 写入方是脚本
        self.assertEqual(finding["disposition"]["state"], "fix")
        self.assertEqual(finding["disposition"]["note"], "")
        self.assertTrue(finding["disposition"]["at"])
        self.assertEqual(finding["disposition"]["by"], "script")

    def test_ingest_initializes_dispatch_shell_ledger(self):
        # B2 dispatch 契约: 先建空台账(0 字节 / {} / 只写 findings=[])纳入 manifest,
        # 初始化由首个 ingest 完成; 空壳不是损坏。
        for content in ("", "{}", '{"findings": []}'):
            with self.subTest(content=content):
                shutil.rmtree(self.batch, ignore_errors=True)
                self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
                self.ledger_path.write_text(content, encoding="utf-8")
                self._write_inbox(1, "正确性", [self._finding()])
                proc = self._handoff("ingest")
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                ledger = self._ledger()
                self.assertEqual(ledger["anchor"], self.ANCHOR)
                self.assertEqual(ledger["base_hash"], "abc123abc123")
                self.assertIn("r1", ledger["runs"])
                self.assertEqual(len(ledger["findings"]), 1)

    def test_face_merge_keeps_higher_severity_and_parallel_claims(self):
        # 同引文异 line(2 vs 5, 实际行 2 -> 漂移 3, 仍在 +-3 窗口)也必须合并成一条
        self._write_inbox(1, "正确性", [self._finding(line=2, severity="minor", claim="A 视角")])
        self._write_inbox(1, "安全", [self._finding(line=5, severity="blocker", claim="B 视角")])
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.count("[PASS]"), 1, proc.stdout)

        findings = self._ledger()["findings"]
        self.assertEqual(len(findings), 1)
        merged = findings[0]
        self.assertEqual(merged["merged"], 2)
        self.assertEqual(merged["severity"], "blocker")
        self.assertCountEqual(merged["claims"], ["A 视角", "B 视角"])
        self.assertEqual(merged["line"], 2)
        self.assertEqual(merged["verdict"]["state"], "pass")

    def test_distinct_quotes_are_kept_apart(self):
        self._write_inbox(1, "正确性", [self._finding(), self._finding(quote="line six", line=6)])
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        findings = self._ledger()["findings"]
        self.assertEqual([f["id"] for f in findings], ["F1", "F2"])
        self.assertEqual(len({f["quote"] for f in findings}), 2)

    def test_refute_is_recorded_and_counted(self):
        bad = self._finding(quote="no such quote in app", claim="幻觉引文")
        self._write_inbox(1, "正确性", [self._finding(), bad])
        default = self._handoff("ingest")
        self.assertEqual(default.returncode, 0, default.stdout + default.stderr)
        self.assertIn("[REFUTE] F2", default.stdout)

        strict = self._handoff("ingest", "--strict")
        self.assertEqual(strict.returncode, 1, strict.stdout + strict.stderr)
        ledger = self._ledger()
        self.assertEqual([f["verdict"]["state"] for f in ledger["findings"]], ["pass", "refute"])
        # refute 不写处置(它本来就不进 修/入池); 过检的那条带初值 fix -> 入账后 修 已是 1
        self.assertNotIn("disposition", ledger["findings"][1])

        self._set_post("r1", "pass")
        counted = self._handoff("counts")
        self.assertEqual(counted.returncode, 0, counted.stderr)
        # 检T 含 REFUTE, 检P 只数 pass: 两值可不等(P < T)
        self.assertEqual(counted.stdout.strip(), "修 1 / 入池 0 / 检 1/2 / 轮 1")

    def test_empty_array_is_legal(self):
        self._write_inbox(1, "正确性", [])
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("收件 0 条", proc.stdout)
        self.assertEqual(self._ledger()["findings"], [])
        self.assertIn("r1", self._ledger()["runs"])

    def test_ingest_refuses_void_current_run(self):
        self._write_ledger(
            {
                "anchor": self.ANCHOR,
                "base_hash": "",
                "runs": {
                    "r1": {
                        "kind": "review",
                        "faces": [],
                        "void": True
                    }
                },
                "findings": [],
            }
        )
        before = self.ledger_path.read_bytes()
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("本轮已作废, 不得再收件", proc.stderr)
        self.assertIn("先跑 review.dispatch 开新轮", proc.stderr)
        self.assertEqual(self.ledger_path.read_bytes(), before, "拒绝路径不得改写台账")

    def test_rejects_bad_fields_and_enums(self):
        bad_enum = self._finding()
        bad_enum["severity"] = "critical"
        cases = [
            ([bad_enum], "severity 非法"),
            ({
                "file": "src/app.py"
            }, "必须是 JSON 数组"),
            (["not-an-object"], "不是 JSON 对象"),
            ([{
                "file": "src/app.py"
            }], "缺字段"),
        ]
        for payload, fragment in cases:
            with self.subTest(fragment=fragment):
                self._write_inbox(1, "正确性", payload)
                proc = self._handoff("ingest")
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn(fragment, proc.stderr)
                self.assertIn("下一步:", proc.stderr)
                self.assertFalse(self.ledger_path.exists(), "契约错误不得写半条台账")

    def test_explicit_file_ingest(self):
        incoming = self.root / "incoming.json"
        incoming.write_text(json.dumps([self._finding()], ensure_ascii=False), encoding="utf-8")
        proc = self._handoff("ingest", "--file", str(incoming))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        ledger = self._ledger()
        self.assertIn("r1", ledger["runs"])
        self.assertEqual(ledger["findings"][0]["face"], "incoming")

    def test_new_batch_prunes_to_20_and_keeps_itself(self):
        findings_root = self.root / ".review-cache" / "findings"
        findings_root.mkdir(parents=True, exist_ok=True)
        for i in range(20):
            stale = findings_root / f"old{i:02d}0000000"
            stale.mkdir()
            os.utime(stale, (1_000_000 + i, 1_000_000 + i))
        self._write_inbox(1, "正确性", [self._finding()])
        os.utime(self.batch, (1, 1))  # 本批 mtime 最旧也必须保留

        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        dirs = sorted(p.name for p in findings_root.iterdir() if p.is_dir())
        self.assertEqual(len(dirs), 20)
        self.assertIn(self.A12, dirs)
        self.assertNotIn("old000000000", dirs)  # 第二旧的 old01 保留, 最旧的 old00 被裁
        self.assertIn("old010000000", dirs)

    def test_failed_ingest_does_not_prune_old_batches(self):
        findings_root = self.root / ".review-cache" / "findings"
        findings_root.mkdir(parents=True, exist_ok=True)
        for i in range(20):
            (findings_root / f"old{i:02d}0000000").mkdir()
        bad = self._finding()
        bad["severity"] = "critical"  # 契约错误 -> _normalize 前失败, 不得裁剪
        self._write_inbox(1, "正确性", [bad])
        before = {p.name for p in findings_root.iterdir() if p.is_dir()}

        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        after = {p.name for p in findings_root.iterdir() if p.is_dir()}
        self.assertEqual(after, before, "rc=2 路径不得删任何旧批目录")
        self.assertFalse(self.ledger_path.exists(), "rc=2 路径不得写台账")

    def test_reingest_same_inbox_file_does_not_duplicate(self):
        path = self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest", "--file", str(path)).returncode, 0)
        self.assertEqual(self._handoff("ingest", "--file", str(path)).returncode, 0)
        findings = self._ledger()["findings"]
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["merged"], 1, "同件重放不虚增并列条数")

    def test_two_face_ingests_share_current_run(self):
        self._write_inbox(1, "正确性", [self._finding(quote="line two", claim="A 视角")])
        first = self._handoff("ingest")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("轮次: r1", first.stdout)

        self._write_inbox(1, "安全", [self._finding(quote="line six", line=6, claim="B 视角")])
        second = self._handoff("ingest")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("轮次: r1", second.stdout, "分面第二次 ingest 必须落同一轮")

        ledger = self._ledger()
        self.assertEqual(sorted(ledger["runs"]), ["r1"], "同一轮不得拆成两条 run")
        self.assertEqual(len(ledger["findings"]), 2)
        self.assertEqual([f["id"] for f in ledger["findings"]], ["F1", "F2"])
        self.assertEqual([f["merged"] for f in ledger["findings"]], [1, 1])

        self._set_post("r1", "pass")
        counted = self._handoff("counts")
        self.assertEqual(counted.returncode, 0, counted.stderr)
        # 两条都是 相关 + major: 入账初值 fix, 不经 disp 修 就是 2
        self.assertEqual(counted.stdout.strip(), "修 2 / 入池 0 / 检 2/2 / 轮 1")

    def test_ingest_defaults_to_latest_existing_run_without_new_run(self):
        self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        # 模拟 B2 dispatch 先登记复评轮 r2(带 kind/verify); ingest 必须复用, 不新建 r3
        ledger = self._ledger()
        ledger["runs"]["r2"] = {"kind": "rereview", "faces": ["安全"], "void": False, "verify": {"post": "pass"}}
        self._write_ledger(ledger)
        self._write_inbox(2, "安全", [self._finding(quote="line six", line=6, claim="复评新发现")])

        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("轮次: r2", proc.stdout)
        ledger = self._ledger()
        self.assertEqual(sorted(ledger["runs"]), ["r1", "r2"], "当前轮语义不得预开 r3")
        self.assertEqual(ledger["runs"]["r2"]["kind"], "rereview", "已存在 run 的字段不被覆盖")
        self.assertEqual(ledger["runs"]["r2"]["verify"]["post"], "pass")
        self.assertEqual(ledger["findings"][-1]["run"], "r2")

    def test_cross_round_same_quote_creates_second_entry_and_counts_both(self):
        self._write_inbox(1, "正确性", [self._finding(quote="line two", line=2, severity="minor", claim="R1 视角")])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        ledger = self._ledger()
        ledger["runs"]["r2"] = {"kind": "rereview", "faces": [], "void": False}
        self._write_ledger(ledger)
        self._write_inbox(2, "安全", [self._finding(quote="line two", line=4, severity="major", claim="R2 视角")])

        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        findings = self._ledger()["findings"]
        self.assertEqual(len(findings), 2, "跨轮同 (file, quote) 各成一条, 不得合并")
        first, second = findings
        self.assertEqual((first["id"], first["run"], first["merged"]), ("F1", "r1", 1))
        self.assertEqual((second["id"], second["run"], second["merged"]), ("F2", "r2", 1))
        self.assertEqual(second["dup_of"], "F1", "跨轮重报只留追溯线索, 不并条目")
        self.assertEqual(second["line"], 4, "新条目保留本轮行号, 不被旧行号取小")
        self.assertEqual([f["verdict"]["state"] for f in findings], ["pass", "pass"])

        self._set_post("r1", "pass")
        self._set_post("r2", "pass")
        counted = self._handoff("counts")
        self.assertEqual(counted.returncode, 0, counted.stderr)
        # R1 minor + R2 major, 都相关: 两条初值都是 fix
        self.assertEqual(counted.stdout.strip(), "修 2 / 入池 0 / 检 2/2 / 轮 2")

    def test_cross_round_rereport_inherits_agent_disposition(self):
        """2026-12-13 评审交回 minor: 旧条目已被 agent 改成 issue/drop/nit, 复评重报同一引文时
        新条目继承该裁决, 不被 _seed_disposition 按「相关非 nit」翻回 fix(推翻 agent 判断)。"""
        quotes = ("line two", "line three", "line four")
        self._write_inbox(1, "正确性", [self._finding(quote=q, line=i + 2) for i, q in enumerate(quotes)])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        spec = ["F1=issue", "F2=drop", "F3=nit"]
        proc = self._handoff("disp", "--set", *spec, "--note", "agent 裁决")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        ledger = self._ledger()
        ledger["runs"]["r2"] = {"kind": "rereview", "faces": ["安全"], "void": False}
        self._write_ledger(ledger)
        self._write_inbox(2, "安全", [self._finding(quote=q, line=i + 2, claim="复评重报") for i, q in enumerate(quotes)])
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        findings = self._ledger()["findings"]
        self.assertEqual(len(findings), 6)
        for old, new, state in zip(findings[:3], findings[3:], ("issue", "drop", "nit")):
            with self.subTest(state=state):
                self.assertEqual(new["dup_of"], old["id"])
                self.assertEqual(new["disposition"]["state"], state, "重报不得推翻 agent 裁决")
                self.assertEqual(new["disposition"]["by"], "agent")
                self.assertEqual(new["disposition"]["note"], "agent 裁决")
        self._set_post("r1", "pass")
        self._set_post("r2", "pass")
        counted = self._handoff("counts")
        self.assertEqual(counted.returncode, 0, counted.stderr)
        self.assertEqual(counted.stdout.strip(), "修 0 / 入池 2 / 检 6/6 / 轮 2")

    def test_cross_round_rereport_inherits_legacy_disposition_without_by(self):
        """2026-12-13 评审交回 minor: 历史台账没有 by 键的旧处置同样按 agent 裁决处理(_is_agent_disposition),
        跨轮重报同一引文时新条目整块继承该处置、不被脚本初值 _seed_disposition 翻回 fix。"""
        quotes = ("line two", "line three", "line four")
        self._write_inbox(1, "正确性", [self._finding(quote=q, line=i + 2) for i, q in enumerate(quotes)])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        # 旧台账形态: 手工把三条处置写成没有 by 键的 dict(只有 state/note/at, 初值机制落地之前由 disp 写入)
        ledger = self._ledger()
        for finding, state, note in zip(
            ledger["findings"],
            ("issue", "drop", "nit"),
            ("旧裁决一", "旧裁决二", "旧裁决三"),
        ):
            finding["disposition"] = {"state": state, "note": note, "at": "26-11-29-0700"}
        self._write_ledger(ledger)
        ledger = self._ledger()
        ledger["runs"]["r2"] = {"kind": "rereview", "faces": ["安全"], "void": False}
        self._write_ledger(ledger)
        self._write_inbox(2, "安全", [self._finding(quote=q, line=i + 2, claim="复评重报") for i, q in enumerate(quotes)])
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        findings = self._ledger()["findings"]
        self.assertEqual(len(findings), 6)
        for old, new, state, note in zip(
            findings[:3], findings[3:], ("issue", "drop", "nit"), ("旧裁决一", "旧裁决二", "旧裁决三")
        ):
            with self.subTest(state=state):
                self.assertEqual(new["dup_of"], old["id"])
                self.assertEqual(new["disposition"], old["disposition"], "无 by 键旧处置整块继承")
                self.assertEqual(new["disposition"]["state"], state)
                self.assertNotIn("by", new["disposition"])
                self.assertEqual(new["disposition"]["note"], note)
        self._set_post("r1", "pass")
        self._set_post("r2", "pass")
        counted = self._handoff("counts")
        self.assertEqual(counted.returncode, 0, counted.stderr)
        self.assertEqual(counted.stdout.strip(), "修 0 / 入池 2 / 检 6/6 / 轮 2")

    def test_live_re_report_is_not_merged_into_void_run(self):
        self._write_ledger(
            {
                "anchor":
                    self.ANCHOR,
                "base_hash":
                    "",
                "runs":
                    {
                        "r1": {
                            "kind": "review",
                            "void": True
                        },
                        "r2": {
                            "kind": "rereview",
                            "void": False,
                            "verify": {
                                "post": "pass"
                            }
                        },
                    },
                "findings":
                    [
                        {
                            "id": "F1",
                            "run": "r1",
                            "file": "src/app.py",
                            "line": 2,
                            "quote": "line two",
                            "severity": "minor",
                            "claims": ["旧轮条目"],
                            "fix": "旧修法",
                            "verdict": {
                                "state": "pass"
                            },
                        },
                    ],
            }
        )
        self._write_inbox(2, "安全", [self._finding(quote="line two", line=4, claim="活轮重报")])

        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        findings = self._ledger()["findings"]
        self.assertEqual(len(findings), 2)
        live = findings[1]
        self.assertEqual((live["id"], live["run"]), ("F2", "r2"))
        self.assertEqual(live["dup_of"], "F1")

        counted = self._handoff("counts")
        self.assertEqual(counted.returncode, 0, counted.stderr)
        # void 轮条目被排除, 活轮重报照实计数(活轮这条 相关 + major, 入账初值 fix)
        self.assertEqual(counted.stdout.strip(), "修 1 / 入池 0 / 检 1/1 / 轮 1")

    def test_explicit_file_under_r2_lands_r2_and_brief_stays_current(self):
        self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        path = self._write_inbox(2, "安全", [self._finding(quote="line six", line=6, claim="R2 视角")])

        proc = self._handoff("ingest", "--file", str(path))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("轮次: r2 (来源: --file 路径)", proc.stdout)
        ledger = self._ledger()
        self.assertEqual(sorted(ledger["runs"]), ["r1", "r2"])
        self.assertEqual(ledger["findings"][-1]["run"], "r2")

        # brief 落当前轮 r2, 不再预开到 r3(复评形态的文件名仍是 brief-rereview.md)
        brief = self._handoff("brief", "--for", "rereview")
        self.assertEqual(brief.returncode, 0, brief.stdout + brief.stderr)
        out = Path(brief.stdout.strip())
        self.assertEqual(out.parent.name, "r2")
        self.assertEqual(out.name, "brief-rereview.md")
        self.assertTrue(out.is_file())

    # ---- counts 闸

    def test_corrupted_ledger_stops_without_rewrite(self):
        cases = [
            ("not json", ("counts", ), "不是合法 JSON"),
            ('{"runs": {}, "findings": "oops"}', ("disp", "--set", "F1=fix"), "runs/findings 形态非法"),
            ('{"runs": {"r1": "oops"}, "findings": []}', ("counts", ), "runs.r1 不是对象"),
        ]
        for content, args, fragment in cases:
            with self.subTest(fragment=fragment):
                self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
                self.ledger_path.write_text(content, encoding="utf-8")
                before = self.ledger_path.read_bytes()
                proc = self._handoff(*args)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("结构损坏", proc.stderr)
                self.assertIn(fragment, proc.stderr)
                self.assertEqual(self.ledger_path.read_bytes(), before, "损坏台账不得被改写")

    def test_counts_refuses_when_only_run_is_void(self):
        self._write_ledger(
            {
                "anchor":
                    self.ANCHOR,
                "base_hash":
                    "",
                "runs": {
                    "r1": {
                        "kind": "review",
                        "void": True,
                        "verify": {
                            "post": "pass"
                        }
                    }
                },
                "findings": [
                    {
                        "id": "F1",
                        "run": "r1",
                        "verdict": {
                            "state": "pass"
                        },
                        "disposition": {
                            "state": "fix"
                        }
                    },
                ],
            }
        )
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.strip(), "", "拒出时不得输出全 0 计数")
        self.assertIn("没有有效的 review/rereview run", proc.stderr)

    def test_counts_refuses_without_post_verdict(self):
        self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")
        self.assertIn("verify.post", proc.stderr)
        self.assertIn("下一步:", proc.stderr)

    def test_counts_refuses_if_any_live_run_lacks_post(self):
        # 整批 fail-closed: 即使 r1 已 PASS, 新一轮 r2 尚无 post 也不得提前出数
        self._write_ledger(
            {
                "anchor":
                    self.ANCHOR,
                "base_hash":
                    "",
                "runs":
                    {
                        "r1": {
                            "kind": "review",
                            "void": False,
                            "verify": {
                                "post": "pass"
                            }
                        },
                        "r2": {
                            "kind": "rereview",
                            "void": False
                        },
                    },
                "findings": [
                    {
                        "id": "F1",
                        "run": "r1",
                        "verdict": {
                            "state": "pass"
                        },
                        "disposition": {
                            "state": "fix"
                        }
                    },
                ],
            }
        )
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")
        self.assertIn("r2(缺失)", proc.stderr)

    def test_counts_accepts_unverified_and_rejects_anomaly(self):
        self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        self._set_post("r1", "unverified")
        self.assertEqual(self._handoff("counts").returncode, 0)
        self._set_post("r1", "anomaly")
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)

    def test_counts_requires_existing_ledger(self):
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("台账不存在", proc.stderr)
        self.assertIn("ingest", proc.stderr)

    def test_void_runs_do_not_enter_counts(self):
        self._write_ledger(
            {
                "anchor":
                    self.ANCHOR,
                "base_hash":
                    "",
                "runs":
                    {
                        "r1": {
                            "kind": "review",
                            "void": False,
                            "verify": {
                                "post": "pass"
                            }
                        },
                        # 作废轮既不进计数, 也不参与 post 闸(缺 verify 也不拦)
                        "r2": {
                            "kind": "rereview",
                            "void": True
                        },
                    },
                "findings":
                    [
                        {
                            "id": "F1",
                            "run": "r1",
                            "verdict": {
                                "state": "pass"
                            },
                            "disposition": {
                                "state": "fix"
                            }
                        },
                        {
                            "id": "F2",
                            "run": "r2",
                            "verdict": {
                                "state": "pass"
                            },
                            "disposition": {
                                "state": "fix"
                            }
                        },
                    ],
            }
        )
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "修 1 / 入池 0 / 检 1/1 / 轮 1")

    def test_rounds_count_only_review_and_rereview(self):
        """轮口径不变: 非 void 的 review + rereview 才计轮。

        形态合一(计划 26-12-13-1355 D6)之后新台账里不会再有 kind=verify 的轮; 这里钉的是**旧台账**:
        合一之前留下的 verify 轮照常解析(不报错、不挡计数), 照旧不计入轮数。
        """
        self._write_ledger(
            {
                "anchor":
                    self.ANCHOR,
                "base_hash":
                    "",
                "runs":
                    {
                        "r1": {
                            "kind": "review",
                            "void": False,
                            "verify": {
                                "post": "pass"
                            }
                        },
                        "r2": {
                            "kind": "rereview",
                            "void": True,
                            "verify": {
                                "post": "pass"
                            }
                        },
                        "r3": {
                            "kind": "verify",
                            "void": False,
                            "verify": {
                                "post": "pass"
                            }
                        },
                        "r4": {
                            "kind": "rereview",
                            "void": False,
                            "verify": {
                                "post": "PASS 26-11-29-0740"
                            }
                        },
                    },
                "findings": [
                    {
                        "id": "F1",
                        "run": "r4",
                        "verdict": {
                            "state": "pass"
                        },
                        "disposition": {
                            "state": "fix"
                        }
                    },
                ],
            }
        )
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # verify 轮与作废重派都不计; 只数 r1(rereview r4) 两轮
        self.assertEqual(proc.stdout.strip(), "修 1 / 入池 0 / 检 1/1 / 轮 2")

    def test_p_may_differ_from_t_and_fix_plus_pool_le_p(self):
        self._write_ledger(
            {
                "anchor":
                    self.ANCHOR,
                "base_hash":
                    "",
                "runs": {
                    "r1": {
                        "kind": "review",
                        "void": False,
                        "verify": {
                            "post": "pass"
                        }
                    }
                },
                "findings":
                    [
                        {
                            "id": "F1",
                            "run": "r1",
                            "verdict": {
                                "state": "pass"
                            },
                            "disposition": {
                                "state": "fix"
                            }
                        },
                        {
                            "id": "F2",
                            "run": "r1",
                            "verdict": {
                                "state": "pass"
                            },
                            "disposition": {
                                "state": "issue"
                            }
                        },
                        {
                            "id": "F3",
                            "run": "r1",
                            "verdict": {
                                "state": "refute"
                            },
                            "disposition": {
                                "state": "fix"
                            }
                        },
                    ],
            }
        )
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "修 1 / 入池 1 / 检 2/3 / 轮 1")

    # ---- 批键

    def test_anchor_ambiguity_is_rc2(self):
        # 快照缺失 -> 提示先跑 review.pack
        (self.root / ".review-cache" / "snapshot.json").unlink()
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("review.pack", proc.stderr)

        # 记录为空 / 不可解析 -> 同样 rc=2 且提示先跑 review.pack
        snapshot = self.root / ".review-cache" / "snapshot.json"
        snapshot.write_text(json.dumps({"entries": []}), encoding="utf-8")
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("entries 为空", proc.stderr)
        self.assertIn("review.pack", proc.stderr)

        snapshot.write_text("not json", encoding="utf-8")
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("不可解析", proc.stderr)
        self.assertIn("review.pack", proc.stderr)

        # 末条 anchor 形状非法 -> 锚点歧义
        self._write_snapshot("not-a-hex-anchor")
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("锚点歧义", proc.stderr)

        # --batch 前缀多候选 -> 锚点歧义
        findings_root = self.root / ".review-cache" / "findings"
        (findings_root / "ab1111111111").mkdir(parents=True)
        (findings_root / "ab2222222222").mkdir(parents=True)
        proc = self._handoff("ingest", "--batch", "ab")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("锚点歧义", proc.stderr)

    def test_batch_12hex_typo_is_refused_and_no_dir_created(self):
        proc = self._handoff("ingest", "--batch", "deadbeefdead")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("批键不存在", proc.stderr)
        self.assertIn("检查批键", proc.stderr)
        bad_dir = self.root / ".review-cache" / "findings" / "deadbeefdead"
        self.assertFalse(bad_dir.exists(), "拼错的 12 位批键不得静默新建批目录")

        # 合法来源 (a): 批目录已存在(dispatch 预建) -> 放行
        inbox = bad_dir / "r1" / "inbox"
        inbox.mkdir(parents=True)
        (inbox / "findings-x.json").write_text(json.dumps([self._finding()], ensure_ascii=False), encoding="utf-8")
        ok = self._handoff("ingest", "--batch", "deadbeefdead")
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

    def test_batch_prefix_with_no_match_is_rc2(self):
        proc = self._handoff("ingest", "--batch", "deadbeef")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("未匹配任何批目录", proc.stderr)

    # ---- disp

    def test_disp_writes_disposition_and_note(self):
        self._write_inbox(1, "正确性", [self._finding(), self._finding(quote="line six", line=6)])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        proc = self._handoff("disp", "--set", "F1=fix", "F2=issue", "--note", "复核后裁决")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        findings = {f["id"]: f for f in self._ledger()["findings"]}
        self.assertEqual(findings["F1"]["disposition"]["state"], "fix")
        self.assertEqual(findings["F2"]["disposition"]["state"], "issue")
        for fid in ("F1", "F2"):
            self.assertEqual(findings[fid]["disposition"]["note"], "复核后裁决")
            self.assertTrue(findings[fid]["disposition"]["at"])
            self.assertEqual(findings[fid]["disposition"]["by"], "agent", "disp 回写的处置, 写入方记 agent")

        # 未知 id -> rc=2, 且不落任何新裁决
        before = self._ledger()
        proc = self._handoff("disp", "--set", "F99=fix")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("未知 finding id", proc.stderr)
        self.assertEqual(self._ledger(), before)

        # 非法枚举 -> rc=2
        proc = self._handoff("disp", "--set", "F1=maybe")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("disposition 非法", proc.stderr)

    def test_usage_errors_give_next_step(self):
        for args in (
            (),
            ("disp", ),
            ("brief", "--for", "bogus"),
            ("brief", "--for", "verify"),
            ("ingest", "--window", "0"),
            ("ingest", "--window", "101"),
            ("ingest", "--window", "x"),
        ):
            with self.subTest(args=args):
                proc = self._handoff(*args)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("下一步:", proc.stderr)
        self.assertEqual(self._handoff("--help").returncode, 0)

    # ---- 处置初值(计划 26-12-13-1355 D12): 入账即带初值, 主 agent 不同意才用 disp 改

    def _counts_line(self) -> str:
        """post 置 pass 后取 counts 那一行(处置初值是否进了 修/入池 由它作证)。"""
        self._set_post("r1", "pass")
        proc = self._handoff("counts")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def test_ingest_seeds_initial_disposition_by_rule(self):
        """初值规则(从上往下第一条命中): 引文没过校验(refute)不写处置; nit 不论相关性记 nit;
        不相关记 issue(严重度再高也一样); 其余(相关且非 nit, 不论 blocker/major/minor)记 fix。
        写入方一律 script, note 留空, at 有值。"""
        spec = (  # (quote, line, severity, relevance, 期望处置; None = 不写处置)
            ("line one", 1, "blocker", "相关", "fix"),
            ("line two", 2, "major", "相关", "fix"),
            ("line three", 3, "minor", "相关", "fix"),
            ("line four", 4, "blocker", "不相关", "issue"),
            ("line five", 5, "minor", "不相关", "issue"),
            ("line six", 6, "nit", "相关", "nit"),
            ("line seven", 7, "nit", "不相关", "nit"),
            ("no such quote in app", 1, "major", "相关", None),
        )
        self._write_inbox(1, "正确性", [self._finding(quote=q, line=n, severity=s, relevance=r) for q, n, s, r, _ in spec])
        proc = self._handoff("ingest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        findings = self._ledger()["findings"]
        for finding, (quote, _line, severity, relevance, expected) in zip(findings, spec):
            with self.subTest(quote=quote, severity=severity, relevance=relevance):
                self.assertEqual(finding["verdict"]["state"], "refute" if expected is None else "pass")
                if expected is None:
                    self.assertNotIn("disposition", finding)  # refute 不写处置, 本来就不进 修/入池
                    continue
                self.assertEqual(finding["disposition"]["state"], expected)
                self.assertEqual(finding["disposition"]["by"], "script")
                self.assertEqual(finding["disposition"]["note"], "")
                self.assertTrue(finding["disposition"]["at"])
        # 修 3(fix) / 入池 2(issue); nit 与 refute 不进这两个数, 检P 只数 pass(7)、检T 含 refute(8)
        self.assertEqual(self._counts_line(), "修 3 / 入池 2 / 检 7/8 / 轮 1")

    def test_reingest_reseeds_when_merge_changes_severity_or_relevance(self):
        """同轮再次入账: 合并后严重度或相关性变了, 脚本初值按新值重算(写入方仍是 script)。"""
        def pair(severity: str, relevance: str) -> list[dict]:
            return [
                self._finding(quote="line two", line=2, severity=severity, claim="A 视角"),
                self._finding(quote="line six", line=6, relevance=relevance, claim="C 视角"),
            ]

        self._write_inbox(1, "正确性", pair("nit", "不相关"))
        self.assertEqual(self._handoff("ingest").returncode, 0)
        self.assertEqual([f["disposition"]["state"] for f in self._ledger()["findings"]], ["nit", "issue"])
        # 另一面交件: 同引文报 major(合并取高) / 标相关(合并取相关); 正确性旧件重放不改值
        self._write_inbox(1, "安全", pair("major", "相关"))
        second = self._handoff("ingest")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        findings = self._ledger()["findings"]
        self.assertEqual([(f["severity"], f["relevance"]) for f in findings], [("major", "相关")] * 2)
        self.assertEqual(
            [(f["disposition"]["state"], f["disposition"]["by"]) for f in findings], [("fix", "script")] * 2
        )
        self.assertEqual(self._counts_line(), "修 2 / 入池 0 / 检 2/2 / 轮 1")

    def _ingest_pair_then_disp_first(self) -> Path:
        """两条 相关+major 入账(初值都是 fix), 再用 disp 把 F1 改成入池; 返回收件路径供再次入账。"""
        path = self._write_inbox(
            1, "正确性", [self._finding(quote="line two", line=2),
                       self._finding(quote="line six", line=6)]
        )
        self.assertEqual(self._handoff("ingest").returncode, 0)
        self.assertEqual(self._handoff("disp", "--set", "F1=issue", "--note", "计划外, 入池").returncode, 0)
        return path

    def test_agent_disposition_survives_reingest(self):
        """agent 用 disp 改成入池后再次入账不被覆盖(可重入收轮依赖的性质):
        agent 写过的处置整块原样保留(含 note 与 at); 没有 by 键的旧处置同样按 agent 写的处理。"""
        path = self._ingest_pair_then_disp_first()
        # 旧台账形态: F2 的处置没有 by 键(初值机制落地之前由 disp 写入)
        ledger = self._ledger()
        ledger["findings"][1]["disposition"] = {"state": "drop", "note": "旧台账裁决", "at": "26-11-29-0700"}
        self._write_ledger(ledger)
        before = [f["disposition"] for f in self._ledger()["findings"]]

        again = self._handoff("ingest", "--file", str(path))
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual([f["disposition"] for f in self._ledger()["findings"]], before, "再次入账不得覆盖 agent 写的处置")
        self.assertEqual(self._counts_line(), "修 0 / 入池 1 / 检 2/2 / 轮 1")

    def test_reingest_refute_withdraws_script_disposition_only(self):
        """引文校验从 pass 翻成 refute: 脚本初值随之撤掉(refute 不带处置); agent 写过的处置照留。"""
        path = self._ingest_pair_then_disp_first()
        # 两条引文所在的行都被改掉 -> 再次入账两条都翻 refute
        self.app.write_text(
            "line one\nchanged two\nline three\nline four\nline five\nchanged six\n"
            "line seven\nline eight\n",
            encoding="utf-8",
        )
        proc = self._handoff("ingest", "--file", str(path))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.count("[REFUTE]"), 2, proc.stdout)
        agent_written, script_written = self._ledger()["findings"]
        self.assertEqual(
            (agent_written["disposition"]["state"], agent_written["disposition"]["by"]), ("issue", "agent")
        )
        self.assertNotIn("disposition", script_written)
        self.assertEqual(self._counts_line(), "修 0 / 入池 0 / 检 0/2 / 轮 1")

    def test_brief_fix_lists_initial_fix_without_disp(self):
        """brief --for fix 不经 disp 就列出初值为 fix 的发现; 初值 issue / nit 的不进清单。"""
        self._write_inbox(
            1,
            "正确性",
            [
                self._finding(quote="line two", line=2, claim="要修"),
                self._finding(quote="line six", line=6, relevance="不相关", claim="计划外"),
                self._finding(quote="line eight", line=8, severity="nit", claim="风格"),
            ],
        )
        self.assertEqual(self._handoff("ingest").returncode, 0)
        proc = self._handoff("brief", "--for", "fix")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        text = Path(proc.stdout.strip()).read_text(encoding="utf-8")
        self.assertEqual({fid for fid in ("F1", "F2", "F3") if f"- {fid} " in text}, {"F1"}, text)

    # ---- brief

    def test_brief_two_forms(self):
        """形态合一(计划 26-12-13-1355 D6): brief 只剩 fix 与 rereview 两种, 各生成一次并断言含台账清单
        路径、派遣单路径(control/dispatch.md)、增量 diff 取法、回报格式(落当前轮; D10 后 rereview
        不再带 pre 自检纪律, fix 带复评另开新 run 纪律)。"""
        self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        self.assertEqual(self._handoff("disp", "--set", "F1=fix").returncode, 0)

        for form in ("fix", "rereview"):
            with self.subTest(form=form):
                proc = self._handoff("brief", "--for", form)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                out = Path(proc.stdout.strip())
                self.assertTrue(out.is_file(), proc.stdout)
                self.assertEqual(out.name, f"brief-{form}.md")
                self.assertEqual(out.parent.name, "r1", "brief 落当前轮, 不预开下一轮")
                text = out.read_text(encoding="utf-8")
                self.assertIn(".review-cache/findings", text)  # 台账清单路径
                self.assertIn("control/ledger.json", text)
                self.assertIn("增量 diff", text)  # 增量 diff 取法
                self.assertIn("回报格式", text)  # 回报格式
                self.assertIn("F1", text)
                self.assertIn("control/dispatch.md", text)  # 派遣单互认(B2 的契约入口)
                self.assertNotIn("定点核验", text)  # 形态合一后 brief 里不再有这个分支
                self.assertNotIn("pre-<face>.txt", text)  # D10: 开工自检退役, brief 不再引用 pre
                if form == "fix":
                    self.assertIn("另跑 review.dispatch 开新 run", text)
                    self.assertIn("--kind rereview", text)  # 复评只有 rereview 一种 kind
                    self.assertIn("看去向行", text)  # 修完的去留由 pack 去向行给, 不再让修复者自己套扳机
                else:
                    self.assertIn("例: 闭合 2 / 未闭合 1 / 新增 0", text)  # 回报按闭合/未闭合/新增, 不是整批重报

    def test_brief_forms_split_by_disposition(self):
        """两种形态按 disposition 分化, rereview 钉合并后的新清单口径(计划 26-12-13-1355 D6)。

        fix = 只列处置 fix 的过检条目; rereview = 上轮存活发现 = 过检且处置不是 drop(未裁决也算存活),
        显式 drop 的不列, REFUTE 不列, 作废轮的条目不列。范围句 = 只答闭合与否 + 增量新问题, 不重开
        全批清单 —— 原 rereview 的「整批过滤 diff + 只报新增 + 校验上轮未回退」形态已并入这一种, 不再出现。
        """
        def finding(fid: str, run: str, disposition: str | None, verdict: str = "pass") -> dict:
            item = {
                "id": fid,
                "run": run,
                "file": "src/app.py",
                "line": 2,
                "quote": "line two",
                "severity": "major",
                "claims": [f"{fid} claim"],
                "fix": f"{fid} 修法",
                "verdict": {
                    "state": verdict
                },
            }
            if disposition is not None:
                item["disposition"] = {"state": disposition, "note": "", "at": "26-11-29-0700"}
            return item

        self._write_ledger(
            {
                "anchor":
                    self.ANCHOR,
                "base_hash":
                    "",
                "runs":
                    {
                        # 作废重派的老轮: 它的条目不进任何下游清单(与 counts 只数非 void run 同口径)
                        "r1": {
                            "kind": "review",
                            "void": True
                        },
                        "r2": {
                            "kind": "review",
                            "void": False,
                            "verify": {
                                "post": "pass"
                            }
                        },
                    },
                "findings":
                    [
                        finding("F1", "r2", "fix"),
                        finding("F2", "r2", None),
                        finding("F3", "r2", "drop"),
                        finding("F4", "r2", "issue"),
                        finding("F5", "r2", "nit"),
                        finding("F6", "r2", "fix", verdict="refute"),
                        finding("F7", "r1", "fix"),
                    ],
            }
        )
        texts = {}
        for form in ("fix", "rereview"):
            proc = self._handoff("brief", "--for", form)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            out = Path(proc.stdout.strip())
            self.assertEqual(out.parent.name, "r2", "brief 落台账当前轮 r2")
            texts[form] = out.read_text(encoding="utf-8")

        def listed(text: str) -> set[str]:
            return {fid for fid in ("F1", "F2", "F3", "F4", "F5", "F6", "F7") if f"- {fid} " in text}

        self.assertEqual(listed(texts["fix"]), {"F1"}, texts["fix"])
        self.assertEqual(listed(texts["rereview"]), {"F1", "F2", "F4", "F5"}, texts["rereview"])
        self.assertIn("修法: F1 修法", texts["fix"])
        rereview = texts["rereview"]
        self.assertIn("# 评审下游单: rereview", rereview)
        self.assertIn("brief-rereview.md", rereview)
        self.assertNotIn("brief-verify", rereview)
        self.assertIn("只答上轮存活发现是否闭合 + 增量 diff 里的新问题; 不重开全批清单。", rereview)
        self.assertNotIn("只报新增改动里的新问题", rereview)  # 旧的整批复评形态不再出现
        self.assertNotIn("校验上轮发现未被回退", rereview)
        self.assertIn("例: 闭合 2 / 未闭合 1 / 新增 0", rereview)

    def test_brief_rejects_retired_verify_form(self):
        """--for verify 已并入 rereview(D6): rc=2 用法错误, 提示改用 rereview, 且不落任何 brief 文件。"""
        self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        proc = self._handoff("brief", "--for", "verify")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("定点核验已并入复评", proc.stderr)
        self.assertIn("--for rereview", proc.stderr)
        self.assertIn("下一步:", proc.stderr)
        self.assertEqual([p.name for p in (self.batch / "r1").iterdir()], ["inbox"], "不得落 brief-verify.md")

    def test_brief_direct_call_rejects_retired_verify_form(self):
        """编程面直调 cmd_brief(绕过 argparse): 同样 rc=2 并给去向 —— 后续批次的开轮命令自动带上轮清单
        时走的就是这条路径, 不能因为没经过 choices 就把 verify 当成合法形态生成文件。"""
        self._write_inbox(1, "正确性", [self._finding()])
        self.assertEqual(self._handoff("ingest").returncode, 0)
        mod = _load_handoff()
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            mod.cmd_brief(argparse.Namespace(for_="verify", batch=None, root=str(self.root)))
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("定点核验已并入复评", err.getvalue())
        self.assertIn("--for rereview", err.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            mod.cmd_brief(argparse.Namespace(for_="bogus", batch=None, root=str(self.root)))
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("--for 非法", err.getvalue())
        self.assertEqual([p.name for p in (self.batch / "r1").iterdir()], ["inbox"])

    def test_brief_refuses_void_current_run(self):
        self._write_ledger(
            {
                "anchor": self.ANCHOR,
                "base_hash": "",
                "runs": {
                    "r1": {
                        "kind": "review",
                        "void": True
                    }
                },
                "findings": [],
            }
        )
        proc = self._handoff("brief", "--for", "fix")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("本轮已作废, 不得写入 brief", proc.stderr)
        self.assertIn("先跑 review.dispatch 开新轮", proc.stderr)
        self.assertFalse((self.batch / "r1" / "brief-fix.md").exists())

    # ---- 去向事实(计划 26-12-13-1355 D6): 已收轮数 / 最新一轮 blocker 修复数 / 最新一轮是否已收

    def _run_record(self, kind: str, post: str | None = "pass", void: bool = False) -> dict:
        run = {"kind": kind, "faces": [], "void": void}
        if post is not None:
            run["verify"] = {"post": post}
        return run

    def _ledger_finding(
        self,
        fid: str,
        run: str,
        severity: str = "major",
        disposition: str | None = "fix",
        verdict: str = "pass"
    ) -> dict:
        item = {
            "id": fid,
            "run": run,
            "file": "src/app.py",
            "line": 2,
            "quote": "line two",
            "severity": severity,
            "claims": [fid],
            "fix": fid,
            "verdict": {
                "state": verdict
            },
        }
        if disposition is not None:
            item["disposition"] = {"state": disposition, "note": "", "at": "26-11-29-0700"}
        return item

    def _facts_of(self, mod, runs: dict, findings: list) -> tuple[str, int, int]:
        return mod.round_facts({"anchor": self.ANCHOR, "base_hash": "", "runs": runs, "findings": findings})

    def test_round_facts_count_collected_rounds_and_latest_blocker_fixes(self):
        """round_facts: 已收轮数 = 非 void 的 review + rereview; blocker 修复数只数最新一条非 void 轮里
        「严重度 blocker、过检、处置 fix」的发现 —— 入池的 / 未裁决的 / 没过检的 / 非 blocker 的都不算。"""
        mod = _load_handoff()
        runs = {"r1": self._run_record("review"), "r2": self._run_record("rereview")}
        facts = self._facts_of(
            mod,
            runs,
            [
                self._ledger_finding("F1", "r1", severity="blocker"),  # 首轮的 blocker: 已被复评核过, 不算
                self._ledger_finding("F2", "r2", severity="major"),
                self._ledger_finding("F3", "r2", severity="blocker"),
                self._ledger_finding("F4", "r2", severity="blocker", disposition="issue"),  # 入池的 blocker 不算修
                self._ledger_finding("F5", "r2", severity="blocker", disposition=None),  # 未裁决不算修
                self._ledger_finding("F6", "r2", severity="blocker", verdict="refute"),  # 没过检不算
                self._ledger_finding("F7", "r2", severity="minor"),
            ]
        )
        self.assertEqual(facts, (mod.FACTS_COLLECTED, 2, 1), facts)

    def test_round_facts_blocker_counts_only_in_latest_live_round(self):
        """blocker 在最新一轮算、在更早一轮不算: 同一条 blocker 修复, 落在首轮 -> 不算(复评已核过),
        落在复评轮 -> 算(之后又修了 blocker, 须再核一轮)。"""
        mod = _load_handoff()
        runs = {"r1": self._run_record("review"), "r2": self._run_record("rereview")}
        early = self._facts_of(mod, runs, [self._ledger_finding("F1", "r1", severity="blocker")])
        self.assertEqual(early, (mod.FACTS_COLLECTED, 2, 0), early)
        latest = self._facts_of(mod, runs, [self._ledger_finding("F1", "r2", severity="blocker")])
        self.assertEqual(latest, (mod.FACTS_COLLECTED, 2, 1), latest)
        # 两条都在最新一轮: 计 2
        both = self._facts_of(
            mod, runs, [
                self._ledger_finding("F1", "r2", severity="blocker"),
                self._ledger_finding("F2", "r2", severity="blocker")
            ]
        )
        self.assertEqual(both, (mod.FACTS_COLLECTED, 2, 2), both)

    def test_round_facts_uncollected_is_open_and_fail_closed(self):
        """未收(有非 void 轮没有 pass|unverified 的 post / 只有作废轮 / 一条轮都没有) -> (open|none, 0, 0):
        轮数恒 0, 交给去向判定直接被拒(ValueError) —— 调用方拿不到可以据以下结论的轮数(fail-closed)。"""
        mod = _load_handoff()
        content = _load_content()
        cases = (
            ("首轮没跑 post", {
                "r1": self._run_record("review", post=None)
            }, mod.FACTS_OPEN),
            (
                "复评轮没跑 post", {
                    "r1": self._run_record("review"),
                    "r2": self._run_record("rereview", post=None)
                }, mod.FACTS_OPEN
            ),
            ("post 是 anomaly", {
                "r1": self._run_record("review", post="anomaly")
            }, mod.FACTS_OPEN),
            ("只有作废轮", {
                "r1": self._run_record("review", void=True)
            }, mod.FACTS_OPEN),
            ("一条轮都没有", {}, mod.FACTS_NONE),
        )
        for name, runs, expected in cases:
            with self.subTest(case=name):
                facts = self._facts_of(mod, runs, [self._ledger_finding("F1", "r1", severity="blocker")])
                self.assertEqual(facts, (expected, 0, 0), facts)
                state, rounds, blocker_fix = facts
                self.assertIn(state, (mod.FACTS_OPEN, mod.FACTS_NONE))
                with self.assertRaises(ValueError):
                    content.resolve_after_fix(rounds, 5, blocker_fix > 0, 100)  # 0 轮: 判定拒绝, 不落成任何去向

    def test_round_facts_skips_void_rounds_and_follows_counts_fail_closed(self):
        """编号最大的轮作废了(作废重派后还没开新轮): 事实取自最新一条非 void 轮, post=unverified 也算已收;
        与 counts 同口径的 fail-closed —— 任一非 void 轮没收都算未收, 不只看编号最大的那条。"""
        mod = _load_handoff()
        runs = {
            "r1": self._run_record("review", post="unverified"),
            "r2": self._run_record("rereview", void=True),
        }
        facts = self._facts_of(
            mod,
            runs,
            [
                self._ledger_finding("F1", "r1", severity="blocker"),
                self._ledger_finding("F2", "r2", severity="blocker"),  # 作废轮的条目不算
            ]
        )
        self.assertEqual(facts, (mod.FACTS_COLLECTED, 1, 1), facts)
        stale = self._facts_of(
            mod,
            {
                "r1": self._run_record("review", post=None),
                "r2": self._run_record("rereview")
            },
            [self._ledger_finding("F1", "r2", severity="blocker")],
        )
        self.assertEqual(stale, (mod.FACTS_OPEN, 0, 0), stale)

    def test_round_facts_old_verify_rounds_parse_but_do_not_count(self):
        """旧台账(形态合一之前留下的 kind=verify 轮): 照常解析不报错; 不计入已收轮数; 它是最新一条非 void
        轮时 blocker 修复数看它(那时它之后还没有轮核过); 活着的只有 verify 轮时按未收处理。"""
        mod = _load_handoff()
        runs = {
            "r1": self._run_record("review"),
            "r2": self._run_record("verify"),
            "r3": self._run_record("rereview"),
        }
        facts = self._facts_of(mod, runs, [self._ledger_finding("F1", "r2", severity="blocker")])
        self.assertEqual(facts, (mod.FACTS_COLLECTED, 2, 0), facts)  # 轮数只数 r1 + r3; 最新是 r3, 无 blocker 修复
        facts = self._facts_of(mod, runs, [self._ledger_finding("F1", "r3", severity="blocker")])
        self.assertEqual(facts, (mod.FACTS_COLLECTED, 2, 1), facts)
        only_verify = self._facts_of(
            mod,
            {
                "r1": self._run_record("review", void=True),
                "r2": self._run_record("verify")
            },
            [self._ledger_finding("F1", "r2", severity="blocker")],
        )
        self.assertEqual(only_verify, (mod.FACTS_OPEN, 0, 0), only_verify)

    def test_ledger_facts_reads_disk_and_never_dies(self):
        """ledger_facts(读盘面): 没有台账 / 空壳 -> none; 结构损坏 -> unreadable —— 不走 _die 的 rc=2、
        stderr 不留 [FAIL] 行、不改写台账(pack 是提示面); 正常台账与 round_facts 同值。"""
        mod = _load_handoff()
        self.assertEqual(mod.ledger_facts(self.root, self.A12), (mod.FACTS_NONE, 0, 0))  # setUp 里没有台账
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        for shell in ("", "{}", '{"runs": {}, "findings": []}'):
            with self.subTest(shell=shell):
                self.ledger_path.write_text(shell, encoding="utf-8")
                self.assertEqual(mod.ledger_facts(self.root, self.A12), (mod.FACTS_NONE, 0, 0))
        for broken in (
            "not json", "[]", '{"runs": {}, "findings": "oops"}', '{"runs": {"r1": "oops"}, "findings": []}'
        ):
            with self.subTest(broken=broken):
                self.ledger_path.write_text(broken, encoding="utf-8")
                before = self.ledger_path.read_bytes()
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    facts = mod.ledger_facts(self.root, self.A12)
                self.assertEqual(facts, (mod.FACTS_UNREADABLE, 0, 0), facts)
                self.assertEqual(err.getvalue(), "", "软读取不得往 stderr 留 [FAIL] 行")
                self.assertEqual(self.ledger_path.read_bytes(), before, "软读取不得改写台账")
        self._write_ledger(
            {
                "anchor": self.ANCHOR,
                "base_hash": "",
                "runs": {
                    "r1": self._run_record("review")
                },
                "findings": [self._ledger_finding("F1", "r1", severity="blocker")],
            }
        )
        self.assertEqual(mod.ledger_facts(self.root, self.A12), (mod.FACTS_COLLECTED, 1, 1))


def _run_dispatch(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    if _FORCE_REAL:
        return _fake_script.run_real(DISPATCH_SCRIPT, list(args), cwd=cwd)
    return _fake_script.run_inprocess(DISPATCH_SCRIPT, list(args), cwd=cwd)


#: 派遣夹具模板(计划 26-12-22-0428 review-fake): 工作仓在首例构造一次(含 batch_base_hash 现算),
#: 之后每例 copytree 复用 —— .git/index/对象库/工作树全是真字节, 脚本内 diff/hash/引文校验不变。
#: bare 远端每例现建现推: 多个用例会 update-ref/push/clone 远端做状态机断言, 共享 bare 会串味,
#: 故只 template 工作仓(省 7 次 git + batch_base_hash), bare 仍走真 git(3 次)保证每例独立。
_DISPATCH_TEMPLATE: dict = {}


def _build_dispatch_template(holder_tmp: Path) -> dict:
    """真 git 构造一次完整派遣夹具, 返回模板目录与派生值。"""
    def git(cwd: Path, *args: str) -> str:
        proc = subprocess.run(
            ["git", *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        assert proc.returncode == 0, f"git {args}: {proc.stderr}"
        return proc.stdout.strip()

    root = holder_tmp / "repo"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "t@example.test")
    git(root, "config", "user.name", "t")
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("line one\nline two\n", encoding="utf-8")
    (root / "memory-bank" / "tasks").mkdir(parents=True)
    (root / "memory-bank" / "tasks" / "t.md").write_text("task\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    head = git(root, "rev-parse", "HEAD")
    branch = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    git(root, "remote", "add", "origin", "PLACEHOLDER_BARE")
    old_batch = root / ".review-cache" / "findings" / "aaaaaaaaaaaa"
    (old_batch / "control").mkdir(parents=True)
    (old_batch / "control" / "ledger.json").write_text('{"runs": {}, "findings": []}', encoding="utf-8")
    (root / "src" / "app.py").write_text("line one\nline two\nline three\n", encoding="utf-8")
    (root / "src" / "scratch.py").write_text("scratch = 1\n", encoding="utf-8")
    base_hash = batch_base_hash(root, head)
    snapshot = root / ".review-cache" / "snapshot.json"
    snapshot.write_text(
        json.dumps({"entries": [{
            "anchor": head,
            "base_hash": base_hash
        }]}, ensure_ascii=False),
        encoding="utf-8",
    )
    return {"root": root, "head": head, "branch": branch, "base_hash": base_hash}


class _DispatchFixture(unittest.TestCase):
    """临时真 git 仓 + 本地 bare 当远端(零网络); 派遣时已有一个可评脏文件与一个旧批目录。"""
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        if not _DISPATCH_TEMPLATE:
            holder = tempfile.TemporaryDirectory(prefix="review_dispatch_tpl_")
            _TEMPLATE_HOLDERS.append(holder)
            _DISPATCH_TEMPLATE.update(_build_dispatch_template(Path(holder.name)))
        self.root = self.tmp / "repo"
        self.bare = self.tmp / "upstream.git"
        shutil.copytree(_DISPATCH_TEMPLATE["root"], self.root, symlinks=True)
        # 模板 .git/config 的 origin 是占位符; 改写为本例 bare 路径(纯文本, 无 git 子进程)
        cfg = self.root / ".git" / "config"
        cfg.write_text(
            cfg.read_text(encoding="utf-8").replace("PLACEHOLDER_BARE", self.bare.as_posix()), encoding="utf-8"
        )
        # bare 每例现建现推(状态机用例会 update-ref/push/clone 它, 必须独立)
        self.git("init", "-q", "--bare", str(self.bare))
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{_DISPATCH_TEMPLATE['branch']}")
        self.head = _DISPATCH_TEMPLATE["head"]
        self.branch = _DISPATCH_TEMPLATE["branch"]
        self.base_hash = _DISPATCH_TEMPLATE["base_hash"]
        self.old_batch = self.root / ".review-cache" / "findings" / "aaaaaaaaaaaa"
        self.snapshot = self.root / ".review-cache" / "snapshot.json"

    def git(self, *args: str, cwd: Path | None = None) -> str:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd or self.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 0, f"git {args}: {proc.stderr}")
        return proc.stdout.strip()

    @property
    def a12(self) -> str:
        return self.head[:12]

    @property
    def batch(self) -> Path:
        return self.root / ".review-cache" / "findings" / self.a12

    @property
    def control(self) -> Path:
        return self.batch / "control"

    @property
    def ledger_path(self) -> Path:
        return self.control / "ledger.json"

    def dispatch(self, *args: str) -> subprocess.CompletedProcess:
        return _run_dispatch("dispatch", "--root", str(self.root), *args)

    def verify(self, phase: str, *args: str) -> subprocess.CompletedProcess:
        return _run_dispatch("verify", "--phase", phase, "--root", str(self.root), *args)

    def anchor(self, proc: subprocess.CompletedProcess) -> str:
        return _line_of(proc.stdout, "CONTROL-MANIFEST").split()[-1]

    def ledger(self) -> dict:
        return json.loads(self.ledger_path.read_text(encoding="utf-8"))

    def write_pre(self, run: int = 1, faces: tuple[str, ...] = ("正确性", )) -> None:
        inbox = self.batch / f"r{run}" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        for face in faces:
            (inbox / f"pre-{face}.txt").write_text("PASS\n", encoding="utf-8")

    def close_round(self, run: int, anchor: str) -> None:
        """把第 run 轮验完(PASS): 落 pre 证据 + verify post。开下一轮的前置条件。"""
        self.write_pre(run)
        proc = self.verify("post", "--control-manifest", anchor)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def void_latest(self, anchor: str) -> None:
        """把台账最新轮作废: 弃用当前轮后重派的正路。

        开工自检已退役(D10), 不再靠缺 pre 证据触发 void; 这里直接落 void(test 直控台账状态)。
        见坑 review-void-before-redispatch: 先落 void 再开新轮, 顺序反了想保的轮会被误 void。
        """
        ledger = self.ledger()
        runs = ledger["runs"]
        latest = max(runs, key=lambda key: int(key[1:]))
        runs[latest]["void"] = True
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


class ReviewDispatchTest(_DispatchFixture):
    """dispatch: 两面目录 / 三份基线 / 外部锚行 / 新开轮 / kind / 裁剪 / 零副作用。"""
    def test_dispatch_builds_dirs_and_baselines(self):
        proc = self.dispatch("--faces", "正确性,安全")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        inbox = self.batch / "r1" / "inbox"
        self.assertTrue(self.control.is_dir(), proc.stdout)
        self.assertTrue(inbox.is_dir(), proc.stdout)
        for name in ("dispatch.md", "manifest.txt", "manifest.sha256", "status.txt", "cache.txt", "ledger.json"):
            self.assertTrue((self.control / name).is_file(), f"缺基线 {name}")

        text = (self.control / "dispatch.md").read_text(encoding="utf-8")
        self.assertIn("<!-- DISPATCH-PINS -->", text)
        self.assertIn("RUN r1", text)
        self.assertIn("KIND review", text)
        self.assertIn("FACES 正确性,安全", text)
        # 三钉 pin 行逐条(不只 HEAD): BASE 解析成 commit sha, TIP 是派遣时远端 tip, CONTROL 是绝对路径
        self.assertIn(f"BASE {self.head}", text)
        self.assertIn(f"HEAD {self.head}", text)
        self.assertIn(f"TIP {self.head}", text)
        self.assertIn(f"CONTROL {self.control.as_posix()}", text)
        self.assertIn("PROBE remote", text)
        self.assertIn(f"BASE_HASH {self.base_hash}", text)  # 自带 pack 现算的真实基哈希
        self.assertIn("零发现也必须交", text)
        self.assertIn(inbox.as_posix(), text)  # inbox 绝对路径
        # D16: 阅读范围 / 加固类约定进派遣单; D10: pre 自检命令行与自检段都不出现
        self.assertIn("## 阅读范围", text)
        self.assertIn("读哪些", text)
        self.assertIn("不读什么", text)
        self.assertIn("## 加固类约定", text)
        self.assertIn("不低于 minor", text)
        self.assertNotIn("verify --phase pre", text)
        self.assertNotIn("pre-<face>.txt", text.split("## 防挂死纪律")[0])
        self.assertIn("开工自检已退役", text)
        self.assertIn("纯静态审读", text)
        self.assertIn("禁 pytest", text)
        # 三份基线的排除面口径: 本批 control/ 与 inbox/ 不进 cache.txt
        cache_text = (self.control / "cache.txt").read_text(encoding="utf-8")
        self.assertIn("snapshot.json", cache_text)
        self.assertIn("findings/aaaaaaaaaaaa/control/ledger.json", cache_text)
        self.assertNotIn("findings/{}/control/".format(self.a12), cache_text)

    def test_sensitive_hits_share_scan_with_pack_and_gate(self):
        """派遣单的敏感面与 pack、闸门是同一个扫描函数(D11): 已跟踪只报新增行(没动过的旧 token 行不报)、
        未跟踪代码/配置看全文并给行号、路径词大小写不敏感; 文档与记账目录不扫。"""
        (self.root / "src" / "legacy.py").write_text("token = 'old'\n", encoding="utf-8")
        self.git("add", "src/legacy.py")  # 只提交它: .review-cache/ 与既有脏文件原样留在工作树
        self.git("commit", "-q", "-m", "legacy")
        base = self.git("rev-parse", "HEAD")
        (self.root / "src" / "legacy.py").write_text("token = 'old'\nn = 2\n", encoding="utf-8")
        (self.root / "src" / "app.py").write_text("line one\nline two\nline three\nSECRET = 'x'\n", encoding="utf-8")
        (self.root / "src" / "new_mod.py").write_text("a\nb\nTOKEN = 'x'\n", encoding="utf-8")
        (self.root / "src" / "Token_store.py").write_text("", encoding="utf-8")
        (self.root / "src" / "AUTH_store.py").write_text("AUTH_MODE = 'off'\n", encoding="utf-8")
        (self.root / "src" / "notes.md").write_text("password = 'doc'\n", encoding="utf-8")
        (self.root / "memory-bank" / "issues").mkdir(parents=True)
        (self.root / "memory-bank" / "issues" / "token_flow.html").write_text("password\n", encoding="utf-8")
        proc = self.dispatch("--base", base)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        # 自带 pack 以 base 为锚拍快照, 批键随 base 派生(新 HEAD), 不在旧 fixture 的 self.control
        control = self.root / ".review-cache" / "findings" / base[:12] / "control"
        text = (control / "dispatch.md").read_text(encoding="utf-8")
        section = text.split("### 安全敏感面", 1)[1].split("### 红线", 1)[0]
        self.assertEqual(
            [l for l in section.splitlines() if l.startswith("- ")],
            [
                "- src/AUTH_store.py (路径标记)",
                "- src/Token_store.py (路径标记)",
                "- src/app.py:4",
                "- src/new_mod.py:3",
            ],
        )
        self.assertIn("src/legacy.py", text.split("## 可评文件清单", 1)[1].split("## 敏感面与红线", 1)[0])  # 在清单里, 只是没命中

    def test_status_baseline_has_blob_fingerprints(self):
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        status = (self.control / "status.txt").read_text(encoding="utf-8")
        rows = [l for l in status.splitlines() if l.endswith("  src/app.py")]
        self.assertEqual(len(rows), 1, status)
        digest, mark, _path = rows[0].split("  ", 2)
        self.assertEqual(mark, "R", "可评脏文件应标 R")
        self.assertRegex(digest, r"^[0-9a-f]{40,64}$")
        self.assertNotIn(".review-cache", "\n".join(l for l in status.splitlines() if not l.startswith("#")))

    def test_control_manifest_line_format_and_hash(self):
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        line = _line_of(proc.stdout, "CONTROL-MANIFEST")
        self.assertRegex(line, r"^CONTROL-MANIFEST [0-9a-f]{12}/r1 [0-9a-f]{64}$")
        manifest = (self.control / "manifest.txt").read_bytes()
        self.assertEqual(hashlib.sha256(manifest).hexdigest(), line.split()[-1])

        text = manifest.decode("utf-8")
        exists = next(l for l in text.splitlines() if l.startswith("EXISTS "))
        self.assertEqual(
            set(exists.split()[1:]),
            {"cache.txt", "dispatch.md", "ledger.json", "manifest.txt", "status.txt"},
        )
        self.assertIn("-  manifest.txt", text, "manifest 自身不能自证哈希")
        self.assertNotIn("manifest.sha256", text, "另存的外部锚不得进清单(否则与自身哈希互咬)")
        # D5: 外部锚另存 control/manifest.sha256, 缺省读得回来, 值与 stdout 打印的一致
        sidecar = (self.control / "manifest.sha256").read_text(encoding="utf-8").strip()
        self.assertEqual(sidecar, line.split()[-1])

    def test_new_dispatch_opens_new_run_and_keeps_old_inbox(self):
        # 开新轮的前置: 上一轮必须已闭合(post=pass|unverified 或已 void), 见 review-void-before-redispatch
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        marker = self.batch / "r1" / "inbox" / "findings-正确性.json"
        marker.write_text("[]", encoding="utf-8")
        self.close_round(1, self.anchor(first))

        second = self.dispatch()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertTrue((self.batch / "r2" / "inbox").is_dir())
        self.assertTrue(marker.is_file(), "新开轮不得复用/清空旧轮 inbox")
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1", "r2"])
        self.assertIn("RUN r2", (self.control / "dispatch.md").read_text(encoding="utf-8"))
        self.close_round(2, self.anchor(second))

        third = self.dispatch("--kind", "rereview")
        self.assertEqual(third.returncode, 0, third.stdout + third.stderr)
        self.assertTrue((self.batch / "r3" / "inbox").is_dir())
        self.assertEqual(self.ledger()["runs"]["r3"]["kind"], "rereview")

    def test_dispatch_refuses_new_round_while_latest_unclosed(self):
        # 坑 review-void-before-redispatch 的守阵: 最新轮「非 void 且无 post」时拒开新轮, 失败行给两条出路
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        before = self.ledger_path.read_bytes()

        again = self.dispatch()
        self.assertEqual(again.returncode, 2, again.stdout + again.stderr)
        self.assertIn("拒开新轮", again.stderr)
        self.assertIn("r1", again.stderr)
        self.assertIn("缺失", again.stderr, "post 态缺失要在失败行里点名")
        self.assertIn("等它交件", again.stderr, "出路一: 等它交件并走完 post")
        self.assertIn("verify --phase post", again.stderr, "出路二: 趁它还是最新轮先跑 post 闭合它")
        self.assertIn("闭合它(守阵判红或 anomaly 判 void, 证据有效判 pass)", again.stderr, "出路二不得把 post 说成必然 void")
        self.assertEqual(self.ledger_path.read_bytes(), before, "拒开不得改台账")
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1"], "拒开不得登记新轮")
        self.assertFalse((self.batch / "r2").exists(), "拒开不得建轮目录")

    def test_dispatch_reject_keeps_snapshot_entries(self):
        # C2: run_pack 拍快照有副作用, 必须排在拒开校验之后 —— 否则拒开残留末条, 污染提交闸门 last_entry
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        snap_before = len(json.loads(self.snapshot.read_text(encoding="utf-8"))["entries"])
        ledger_before = self.ledger_path.read_bytes()

        again = self.dispatch()
        self.assertEqual(again.returncode, 2, again.stdout + again.stderr)
        self.assertIn("拒开新轮", again.stderr)
        snap_after = len(json.loads(self.snapshot.read_text(encoding="utf-8"))["entries"])
        self.assertEqual(snap_after, snap_before, "拒开不得追加快照条目(pack 副作用须排在校验之后)")
        self.assertEqual(self.ledger_path.read_bytes(), ledger_before, "拒开不得改台账")
        self.assertFalse((self.batch / "r2").exists(), "拒开不得建轮目录")

    def test_dispatch_refuses_unclosed_round_in_explicit_base_batch(self):
        """C2 复评 r2 缝隙: 显式 --base != anchor_commit 时, 早期校验必须按 base 批键定位台账,
        权威段再只读兜底, 不能因早期查 anchor_commit 批而漏过未闭合轮。"""
        # 造一笔带 Review: 的提交推进锚点, 让 --base(旧 commit) != anchor_commit(新 HEAD)。
        self.git("commit", "--allow-empty", "-q", "-m", "Review: 5 lines base deadbeef")
        anchor_head = self.git("rev-parse", "HEAD")
        self.assertNotEqual(anchor_head, self.head)
        base = self.head
        batch = self.root / ".review-cache" / "findings" / base[:12]
        control = batch / "control"
        control.mkdir(parents=True, exist_ok=True)
        ledger = control / "ledger.json"
        ledger.write_text(
            json.dumps(
                {
                    "anchor": base,
                    "base_hash": "",
                    "runs": {
                        "r1": {
                            "kind": "review",
                            "faces": ["正确性"],
                            "派发": 1,
                            "void": False,
                            "verify": {}
                        },
                    },
                    "findings": [],
                },
                ensure_ascii=False
            ),
            encoding="utf-8",
        )
        before = ledger.read_bytes()
        snap_before = self.snapshot.read_bytes()

        proc = self.dispatch("--base", base)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("拒开新轮", proc.stderr)
        self.assertIn("r1", proc.stderr)
        self.assertIn("缺失", proc.stderr)
        self.assertIn("等它交件", proc.stderr)
        self.assertIn("verify --phase post", proc.stderr)
        self.assertEqual(ledger.read_bytes(), before, "拒开不得改台账")
        self.assertEqual(self.snapshot.read_bytes(), snap_before, "早期拒开不得拍快照")

    def test_dispatch_allows_new_round_after_post_pass(self):
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.close_round(1, self.anchor(first))

        second = self.dispatch()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1", "r2"])
        self.assertTrue((self.batch / "r2" / "inbox").is_dir())

    def test_dispatch_allows_new_round_after_void(self):
        # 作废重开的正路: 先把弃用的轮落 void(D10 后不再靠缺 pre 证据), 再开新轮
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.void_latest(self.anchor(first))
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

        second = self.dispatch()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1", "r2"])

    def test_dispatch_allows_new_round_after_unverified_post(self):
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        # D10: unverified 只由探针离线给出, 不再读 pre 证据
        self.git("remote", "set-url", "origin", str(self.tmp / "no-such-remote"))
        closed = self.verify("post", "--control-manifest", self.anchor(first))
        self.assertEqual(closed.returncode, 0, closed.stdout + closed.stderr)
        self.assertTrue(self.ledger()["runs"]["r1"]["verify"]["post"].startswith("unverified"))

        second = self.dispatch()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1", "r2"])

    def test_dispatch_refuses_new_round_on_anomaly_post(self):
        # anomaly 不在 PASS_STATES(与 counts 闸同口径): 照样拒开, 不留「非 void 且 post≠pass」的轮
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        ledger = self.ledger()
        ledger["runs"]["r1"]["verify"]["post"] = "anomaly 2026-12-05 05:28"
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

        again = self.dispatch()
        self.assertEqual(again.returncode, 2, again.stdout + again.stderr)
        self.assertIn("拒开新轮", again.stderr)
        self.assertIn("anomaly", again.stderr)
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1"])

    def test_verify_post_repairs_void_on_anomaly_then_reopens(self):
        # 崩溃窗口(anomaly 已落、void 未落)或旧台账只记 anomaly: verify post 补落 void, 给脚本闭合路
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        ledger = self.ledger()
        ledger["runs"]["r1"]["verify"]["post"] = "anomaly 2026-12-05 05:28"
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

        repaired = self.verify("post", "--control-manifest", self.anchor(first))
        self.assertEqual(repaired.returncode, 1, repaired.stdout + repaired.stderr)
        self.assertIn("已作废该轮", repaired.stdout + repaired.stderr)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

        second = self.dispatch()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1", "r2"])

    def test_kind_recorded_in_ledger_and_pins(self):
        """kind 只剩 review / rereview 两种(定点核验已并入复评): 各开一轮, 台账 runs.<N>.kind 与派遣单
        KIND 钉逐字一致, 其余 run 形状(faces/void/verify 空壳)不随 kind 变。"""
        first = self.dispatch()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        run = self.ledger()["runs"]["r1"]
        self.assertEqual(run["kind"], "review")
        self.assertEqual(run["faces"], ["正确性"])
        self.assertFalse(run["void"])
        self.assertEqual(run["verify"], {}, "dispatch 不得伪造 PASS")
        self.assertIn("KIND review", (self.control / "dispatch.md").read_text(encoding="utf-8"))
        self.close_round(1, self.anchor(first))

        second = self.dispatch("--kind", "rereview")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        run = self.ledger()["runs"]["r2"]
        self.assertEqual(run["kind"], "rereview", "合并后的复评轮在台账里记 rereview")
        self.assertEqual(run["faces"], ["正确性"])
        self.assertFalse(run["void"])
        self.assertEqual(run["verify"], {}, "dispatch 不得伪造 PASS")
        self.assertIn("KIND rereview", (self.control / "dispatch.md").read_text(encoding="utf-8"))

    def test_dispatch_rejects_retired_verify_kind(self):
        """定点核验已并入复评(计划 26-12-13-1355 D6): --kind verify 报用法错误 rc=2 并提示改用 rereview;
        零副作用(不建批目录), 与其它 rc=2 路径同款 —— 用法错误先于一切 IO。"""
        proc = self.dispatch("--kind", "verify")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("定点核验已并入复评", proc.stderr)
        self.assertIn("--kind rereview", proc.stderr)
        self.assertIn("下一步:", proc.stderr)
        self.assertFalse(self.batch.exists(), "退役 kind 的 rc=2 路径不得建批目录")

    def test_dispatch_records_offline_probe(self):
        # 远端不可达时派遣不得失败: 记 PROBE offline + TIP -, 由 pre/post 的「无法核实」承接
        self.git("remote", "set-url", "origin", str(self.tmp / "missing-origin"))
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        text = (self.control / "dispatch.md").read_text(encoding="utf-8")
        self.assertIn("PROBE offline", text)
        self.assertIn("TIP -", text)

    def test_prunes_to_20_batches_and_keeps_current(self):
        findings_root = self.root / ".review-cache" / "findings"
        for i in range(19):  # 加上旧批 aaaaaaaaaaaa 共 20 个既有批, 新开一个 -> 裁最旧一个
            stale = findings_root / f"old{i:02d}0000000"
            stale.mkdir()
            os.utime(stale, (1_000_000 + i, 1_000_000 + i))
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        dirs = sorted(p.name for p in findings_root.iterdir() if p.is_dir())
        self.assertEqual(len(dirs), 20)
        self.assertIn(self.a12, dirs)
        self.assertIn("aaaaaaaaaaaa", dirs)
        self.assertNotIn("old000000000", dirs, "最旧批目录应被裁掉")
        self.assertIn("old010000000", dirs)
        # 被裁批目录的台账不再被任何命令解析
        gone = _run_handoff("counts", "--root", str(self.root), "--batch", "old000000000")
        self.assertEqual(gone.returncode, 2, gone.stdout + gone.stderr)
        self.assertIn("批目录", gone.stderr)

    def test_usage_and_contract_errors_have_no_side_effects(self):
        for args in (
            ("--kind", "bogus"),
            ("--kind", "verify"),
            ("--faces", "a/b"),
            ("--faces", ","),
            ("--faces", "a b"),
            ("--faces", "a\tb"),
            ("--faces", ".."),
        ):
            with self.subTest(args=args):
                proc = self.dispatch(*args)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("下一步:", proc.stderr)
                self.assertFalse(self.batch.exists(), f"{args} 的 rc=2 路径不得建批目录")

        # 自带 pack: 缺 snapshot 不再是错误, dispatch 自己现算锚点并拍快照开轮(D1)
        self.snapshot.unlink()
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(self.snapshot.is_file(), "自带 pack 应重建快照")
        self.assertTrue(self.batch.exists(), "自建快照后正常开轮")

    def test_verify_usage_and_environment_errors_are_rc2(self):
        # 四例: 未 dispatch 就跑 pre / post, 缺 --phase, 非法 --control-manifest
        for args in (("pre", ), ("post", "--control-manifest", "0" * 64)):
            with self.subTest(args=args):
                proc = self.verify(*args)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("下一步:", proc.stderr)

        missing_phase = _run_dispatch("verify", "--root", str(self.root))
        self.assertEqual(missing_phase.returncode, 2, missing_phase.stdout + missing_phase.stderr)
        self.assertIn("下一步:", missing_phase.stderr)

        dispatched = self.dispatch()
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        bad_anchor = self.verify("post", "--control-manifest", "ABC")
        self.assertEqual(bad_anchor.returncode, 2, bad_anchor.stdout + bad_anchor.stderr)
        self.assertIn("下一步:", bad_anchor.stderr)


class ReviewDispatchPreTest(_DispatchFixture):
    """pre: HEAD / base_hash / 三态探针(远端领先 STOP、离线放行、本地态、态翻转)。"""
    def setUp(self):
        super().setUp()
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.first_anchor = self.anchor(proc)  # 重派前先作废 r1 的锚(坑 review-void-before-redispatch)

    def test_pre_passes_when_remote_not_ahead(self):
        proc = self.verify("pre")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertNotIn("STOP", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["verify"]["pre"].startswith("pass"))

    def test_pre_stops_when_behind_remote(self):
        work = self.tmp / "other"
        self.git("clone", "-q", str(self.bare), str(work), cwd=self.tmp)
        self.git("config", "user.email", "t@example.test", cwd=work)
        self.git("config", "user.name", "t", cwd=work)
        (work / "f.txt").write_text("ahead\n", encoding="utf-8")
        self.git("add", "-A", cwd=work)
        self.git("commit", "-q", "-m", "ahead", cwd=work)
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{self.branch}", cwd=work)
        self.git("fetch", "-q", "origin")  # 取回 tip 对象, 让 HEAD..tip 可比(真「落后」不是缺对象)

        before = self.ledger()
        proc = self.verify("pre")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("STOP", proc.stdout)
        self.assertIn("落后远端", proc.stdout)
        self.assertIn("下一步:", proc.stdout)
        self.assertEqual(self.ledger()["runs"]["r1"].get("verify", {}), before["runs"]["r1"].get("verify", {}))

    def test_pre_offline_is_unverified_rc0_and_not_flip(self):
        self.git("remote", "set-url", "origin", str(self.tmp / "no-such-remote"))
        proc = self.verify("pre")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("无法核实", proc.stdout)
        self.assertNotIn("STOP", proc.stdout)
        self.assertIn("离线不算态翻转", proc.stdout)
        self.assertNotIn("分支态翻转", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["verify"]["pre"].startswith("unverified"))

    def test_pre_offline_dispatch_then_remote_only_notes(self):
        # 派遣时 offline(无有效态), 现在能判 remote: 不是态翻转, 只打 note 并按现态核验
        self.void_latest(self.first_anchor)  # 重派前先作废 r1(开新轮的前置)
        self.git("remote", "set-url", "origin", str(self.tmp / "missing-origin"))
        dispatched = self.dispatch()
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        self.assertIn("PROBE offline", (self.control / "dispatch.md").read_text(encoding="utf-8"))
        self.git("remote", "set-url", "origin", str(self.bare))

        proc = self.verify("pre")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertIn("[note] 派遣时探针失败", proc.stdout)
        self.assertNotIn("分支态翻转", proc.stdout)

    def test_pre_local_state_passes_when_ref_absent(self):
        self.void_latest(self.first_anchor)  # 重派前先作废 r1(开新轮的前置)
        self.git("update-ref", "-d", f"refs/heads/{self.branch}", cwd=self.bare)
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PROBE local", (self.control / "dispatch.md").read_text(encoding="utf-8"))
        pre = self.verify("pre")
        self.assertEqual(pre.returncode, 0, pre.stdout + pre.stderr)
        self.assertIn("PASS", pre.stdout)

    def test_pre_stops_on_state_flip(self):
        self.void_latest(self.first_anchor)  # 重派前先作废 r1(开新轮的前置)
        self.git("update-ref", "-d", f"refs/heads/{self.branch}", cwd=self.bare)
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{self.branch}")  # local -> remote
        pre = self.verify("pre")
        self.assertEqual(pre.returncode, 1, pre.stdout + pre.stderr)
        self.assertIn("STOP", pre.stdout)
        self.assertIn("分支态翻转", pre.stdout)
        self.assertIn("下一步:", pre.stdout)

    def test_pre_stops_when_head_moved(self):
        self.git("commit", "--allow-empty", "-q", "-m", "moved")
        proc = self.verify("pre")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("STOP", proc.stdout)
        self.assertIn("HEAD 与派遣单不一致", proc.stdout)
        run = self.ledger()["runs"]["r1"]
        self.assertFalse(run["void"], "pre STOP 不写 void")
        self.assertEqual(run["verify"], {}, "pre STOP 不写 verify.*")

    def test_pre_stops_when_base_hash_changed(self):
        data = json.loads(self.snapshot.read_text(encoding="utf-8"))
        data["entries"][-1]["base_hash"] = "def456def456"
        self.snapshot.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        proc = self.verify("pre")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("STOP", proc.stdout)
        self.assertIn("base_hash 与派遣单不一致", proc.stdout)
        run = self.ledger()["runs"]["r1"]
        self.assertFalse(run["void"], "STOP 不写 void")
        self.assertEqual(run["verify"], {}, "pre STOP 不写 verify.*")


class ReviewDispatchPostTest(_DispatchFixture):
    """post: 外部锚 + 四条判红条件 + 幂等 + anomaly + void 落盘。"""
    def setUp(self):
        super().setUp()
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.manifest = self.anchor(proc)
        self.write_pre()

    def post(self, *args: str) -> subprocess.CompletedProcess:
        return self.verify("post", "--control-manifest", self.manifest, *args)

    def test_post_reads_sidecar_when_no_control_manifest(self):
        # D5: 未传 --control-manifest 时缺省读开轮另存的 sidecar, 照常 PASS, 不再要求 agent 转交哈希
        proc = self.verify("post")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["verify"]["post"].startswith("pass"))

    def test_post_stops_when_anchor_absent(self):
        # 外部锚与 sidecar 都没有才 STOP(fail-closed, 不是越界)
        (self.control / "manifest.sha256").unlink()
        proc = self.verify("post")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("STOP", proc.stdout)
        self.assertIn("--control-manifest", proc.stdout)
        self.assertIn("下一步:", proc.stdout)
        self.assertFalse(self.ledger()["runs"]["r1"]["void"], "无锚是停手, 不是越界")
        self.assertEqual(self.ledger()["runs"]["r1"]["verify"], {})

    def test_post_stops_on_corrupt_sidecar(self):
        # F1: sidecar 内容损坏(非 64 位小写 hex)= fail-closed STOP, 不写 void
        (self.control / "manifest.sha256").write_text("zzz\n", encoding="utf-8")
        proc = self.verify("post")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("STOP", proc.stdout)
        self.assertIn("外部锚损坏", proc.stdout)
        self.assertIn("下一步:", proc.stdout)
        self.assertFalse(self.ledger()["runs"]["r1"]["void"], "损坏锚是停手, 不是越界")
        self.assertEqual(self.ledger()["runs"]["r1"]["verify"], {})

    def test_first_round_passes_with_inbox_files(self):
        inbox = self.batch / "r1" / "inbox"
        (inbox / "findings-正确性.json").write_text("[]", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        run = self.ledger()["runs"]["r1"]
        self.assertFalse(run["void"])
        self.assertTrue(run["verify"]["post"].startswith("pass"))

    def test_post_is_idempotent_after_real_pre(self):
        # 真实时序: 先 pre(写 verify.pre) 再 post —— 控制面归一必须只剥本 run 的 verify.*,
        # 否则 pre 落盘造成的台账变化会让 post 自红(去掉归一逻辑本用例必红)
        pre = self.verify("pre")
        self.assertEqual(pre.returncode, 0, pre.stdout + pre.stderr)
        first = self.post()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        run = self.ledger()["runs"]["r1"]
        self.assertTrue(run["verify"]["pre"].startswith("pass"), "post 不得清掉 pre 相位")
        stamp = run["verify"]["post"]
        self.assertTrue(stamp.startswith("pass"))

        second = self.post()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("PASS", second.stdout)
        run = self.ledger()["runs"]["r1"]
        self.assertEqual(run["verify"]["post"], stamp, "已 PASS 相位直接返回不再写")
        self.assertTrue(run["verify"]["pre"].startswith("pass"))
        self.assertFalse(run["void"])

    def test_post_red_when_dispatch_and_manifest_both_changed(self):
        dispatch_md = self.control / "dispatch.md"
        dispatch_md.write_text(dispatch_md.read_text(encoding="utf-8") + "\n篡改\n", encoding="utf-8")
        new_hash = hashlib.sha256(dispatch_md.read_bytes()).hexdigest()
        manifest_md = self.control / "manifest.txt"
        text = manifest_md.read_text(encoding="utf-8")
        text = re.sub(r"[0-9a-f]{64}  dispatch\.md", f"{new_hash}  dispatch.md", text)
        manifest_md.write_text(text, encoding="utf-8")

        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("STOP", proc.stdout)
        self.assertIn("外部锚不符", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"], "判红必须原子写 void")
        self.assertEqual(list(self.control.glob("*.tmp")), [], "原子写不得留 .tmp")

    def test_post_red_when_extra_control_file_added(self):
        # 条件2 三例之一: 外部锚与 manifest 都不动, 只往 control/ 塞文件
        (self.control / "extra.txt").write_text("x\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("控制面", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_when_status_baseline_deleted(self):
        (self.control / "status.txt").unlink()
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("控制面", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_when_ledger_faces_edited(self):
        ledger = self.ledger()
        ledger["runs"]["r1"]["faces"] = ["安全"]
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("控制面", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_on_new_reviewable_path(self):
        (self.root / "src" / "new_mod.py").write_text("X = 1\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("src/new_mod.py", proc.stdout)
        self.assertIn("可评面新路径", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_on_existing_dirty_fingerprint(self):
        path = self.root / "src" / "app.py"
        path.write_text(path.read_text(encoding="utf-8") + "line four\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("src/app.py", proc.stdout)
        self.assertIn("指纹变化", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_when_dirty_file_reverted(self):
        # 把派遣时已脏的可评文件还原成 HEAD 内容: 路径从 status 消失, 条件3 必须按回滚判红
        self.git("checkout", "--", "src/app.py")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("既有可评脏文件被回退/删除", proc.stdout)
        self.assertIn("src/app.py", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_when_dirty_file_deleted(self):
        # 未跟踪的可评脏文件被删: 路径从 status 消失(与 git checkout 还原同一缺失分支)
        (self.root / "src" / "scratch.py").unlink()
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("既有可评脏文件被回退/删除", proc.stdout)
        self.assertIn("src/scratch.py", proc.stdout)

    def _touch_snapshot(self) -> None:
        data = json.loads(self.snapshot.read_text(encoding="utf-8"))
        data["entries"][-1]["note"] = "extra"
        self.snapshot.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def test_post_red_on_snapshot_change(self):
        self._touch_snapshot()
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("条件4", proc.stdout)
        self.assertIn("snapshot.json", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_on_old_batch_write(self):
        (self.old_batch / "extra.txt").write_text("x\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("条件4", proc.stdout)
        self.assertIn("findings/aaaaaaaaaaaa/extra.txt", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_allows_bookkeeping_change_but_prints(self):
        path = self.root / "memory-bank" / "tasks" / "t.md"
        path.write_text("task changed\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertIn("memory-bank/tasks/t.md", proc.stdout)
        self.assertIn("放行", proc.stdout)
        self.assertFalse(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_when_head_moved(self):
        self.git("commit", "--allow-empty", "-q", "-m", "moved")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("HEAD 变化", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_red_when_base_hash_changed(self):
        data = json.loads(self.snapshot.read_text(encoding="utf-8"))
        data["entries"][-1]["base_hash"] = "def456def456"
        self.snapshot.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("base_hash 变化", proc.stdout)
        self.assertIn("条件1", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_post_anomaly_on_state_flip(self):
        self.git("update-ref", "-d", f"refs/heads/{self.branch}", cwd=self.bare)
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("anomaly", proc.stdout)
        self.assertIn("分支态翻转", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["verify"]["post"].startswith("anomaly"))
        self.assertTrue(self.ledger()["runs"]["r1"]["void"], "态翻转的轮不可信, 必须作废")
        self.assertIn("已记 anomaly 并作废该轮", proc.stdout)

    def test_post_ignores_pre_evidence_files(self):
        # D10: 开工自检退役 —— 缺 pre 文件 / 首行 STOP / 无法核实都不再影响 post, 只看越界与探针
        inbox = self.batch / "r1" / "inbox"
        (inbox / "pre-正确性.txt").unlink()
        proc = self.post()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertFalse(self.ledger()["runs"]["r1"]["void"])
        self.assertTrue(self.ledger()["runs"]["r1"]["verify"]["post"].startswith("pass"))

        (inbox / "pre-正确性.txt").write_text("STOP 落后远端 2 个提交\n", encoding="utf-8")
        self.ledger_path.write_text(
            json.dumps(
                {
                    **self.ledger(), "runs":
                        {
                            **self.ledger()["runs"], "r1": {
                                **self.ledger()["runs"]["r1"], "verify": {},
                                "void": False
                            }
                        }
                },
                ensure_ascii=False,
                indent=1
            ) + "\n",
            encoding="utf-8"
        )
        proc2 = self.post()
        self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)
        self.assertIn("PASS", proc2.stdout)

    def test_post_offline_marks_unverified_and_counts_work(self):
        # 离线(探针)不算无效: rc=0, 记 verify.post=unverified, 不 void; counts 能出数
        self.git("remote", "set-url", "origin", str(self.tmp / "no-such-remote"))
        proc = self.post()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("离线未核实, 记 unverified", proc.stdout)
        self.assertIn("无法核实", proc.stdout)
        run = self.ledger()["runs"]["r1"]
        self.assertFalse(run["void"], "离线不是无效轮, 不得作废")
        self.assertTrue(run["verify"]["post"].startswith("unverified"))

        counted = _run_handoff("counts", "--root", str(self.root))
        self.assertEqual(counted.returncode, 0, counted.stdout + counted.stderr)
        self.assertEqual(counted.stdout.strip(), "修 0 / 入池 0 / 检 0/0 / 轮 1")

    def test_post_red_wins_over_missing_pre_evidence(self):
        # 越界与缺 pre 同时出现: 判红优先, 越界路径必须打印并落 void(D10 后 pre 不参与判定)
        (self.batch / "r1" / "inbox" / "pre-正确性.txt").unlink()
        (self.root / "src" / "new_mod.py").write_text("X = 1\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("可评面新路径", proc.stdout)
        self.assertIn("src/new_mod.py", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

    def test_voided_run_does_not_block_counts_after_redispatch(self):
        # 作废老轮后开新轮: 新轮正常 PASS, counts 排除 void 老轮并能出五值(无死结)
        self.void_latest(self.manifest)
        self.assertTrue(self.ledger()["runs"]["r1"]["void"])

        second = self.dispatch()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.write_pre(run=2)
        ok = self.verify("post", "--control-manifest", self.anchor(second))
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("PASS", ok.stdout)

        counted = _run_handoff("counts", "--root", str(self.root))
        self.assertEqual(counted.returncode, 0, counted.stdout + counted.stderr)
        self.assertEqual(counted.stdout.strip(), "修 0 / 入池 0 / 检 0/0 / 轮 1")

    def test_post_passes_with_brief_in_run_root(self):
        (self.batch / "r1" / "brief-rereview.md").write_text("# brief\n", encoding="utf-8")
        (self.batch / "r1" / "brief-fix.md").write_text("# brief\n", encoding="utf-8")
        proc = self.post()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)

    def test_rereview_round_opens_new_run_with_brief_before_post(self):
        first = self.post()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        marker = self.batch / "r1" / "inbox" / "findings-正确性.json"
        marker.write_text("[]", encoding="utf-8")

        second = self.dispatch("--kind", "rereview")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertTrue((self.batch / "r2" / "inbox").is_dir())
        self.assertTrue(marker.is_file(), "r1 inbox 不得被复评轮复用/清空")
        self.assertTrue((self.control / "status.txt").is_file())
        self.assertEqual(self.ledger()["runs"]["r2"]["kind"], "rereview")

        # 复评轮 brief 按流程在 post 之前落在 run 根下, 不得进条件4 判红面
        (self.batch / "r2" / "brief-rereview.md").write_text("# brief\n", encoding="utf-8")
        self.write_pre(run=2)
        proc = self.verify("post", "--control-manifest", self.anchor(second))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertTrue(self.ledger()["runs"]["r2"]["verify"]["post"].startswith("pass"))
        self.assertFalse(self.ledger()["runs"]["r1"]["void"])

    def test_post_passes_after_dispatch_prunes_old_batches(self):
        # blocker 回归: 裁剪必须发生在拍 cache.txt 之前, 否则基线含本轮要删的旧批 -> post 必红
        closed = self.post()  # 先闭合 r1: 开新轮的前置(见 review-void-before-redispatch)
        self.assertEqual(closed.returncode, 0, closed.stdout + closed.stderr)
        findings_root = self.root / ".review-cache" / "findings"
        for i in range(21):
            stale = findings_root / f"bulk{i:02d}000000"
            stale.mkdir()
            (stale / "ledger.json").write_text('{"runs": {}, "findings": []}', encoding="utf-8")

        dispatched = self.dispatch()
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        self.write_pre(run=2)
        proc = self.verify("post", "--control-manifest", self.anchor(dispatched))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertFalse(self.ledger()["runs"]["r2"]["void"])
        self.assertTrue(self.ledger()["runs"]["r2"]["verify"]["post"].startswith("pass"))

    def test_post_remote_advance_only_warns(self):
        work = self.tmp / "other"
        self.git("clone", "-q", str(self.bare), str(work), cwd=self.tmp)
        self.git("config", "user.email", "t@example.test", cwd=work)
        self.git("config", "user.name", "t", cwd=work)
        (work / "f.txt").write_text("ahead\n", encoding="utf-8")
        self.git("add", "-A", cwd=work)
        self.git("commit", "-q", "-m", "ahead", cwd=work)
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{self.branch}", cwd=work)
        self.git("fetch", "-q", "origin")

        proc = self.post()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        self.assertIn("远端", proc.stdout)
        self.assertFalse(self.ledger()["runs"]["r1"]["void"])


class CrossBatchIntegrationTest(_DispatchFixture):
    """B1 台账 × B2 派遣/核验的真实状态链(不手捏 runs/verify): dispatch -> post -> ingest -> counts。

    这条用例专门盯跨批接缝: B2 写进 runs.<N> 的 kind/faces/verify.post 必须被 B1 的 ingest 原样保留,
    counts 必须读到真实条数与真实验证态。任一方改 run 形状或 ingest 覆盖 verify 字段, 这里会红。
    """
    def _round(self) -> None:
        dispatched = self.dispatch("--faces", "正确性")
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        inbox = self.batch / "r1" / "inbox"
        (inbox / "pre-正确性.txt").write_text("PASS 三钉一致\n", encoding="utf-8")
        post = self.verify("post", "--control-manifest", self.anchor(dispatched))
        self.assertEqual(post.returncode, 0, post.stdout + post.stderr)
        self.assertIn("PASS", post.stdout)

        findings = [
            {
                "file": "src/app.py",
                "line": 1,
                "quote": "line one",
                "severity": "major",
                "claim": "示例问题一",
                "relevance": "相关",
                "fix": "示例修法一",
            },
            {
                "file": "src/app.py",
                "line": 2,
                "quote": "line two",
                "severity": "minor",
                "claim": "示例问题二",
                "relevance": "相关",
                "fix": "示例修法二",
            },
        ]
        (inbox / "findings-正确性.json").write_text(json.dumps(findings, ensure_ascii=False), encoding="utf-8")
        ingested = _run_handoff("ingest", "--root", str(self.root))
        self.assertEqual(ingested.returncode, 0, ingested.stdout + ingested.stderr)
        self.assertEqual(ingested.stdout.count("[PASS]"), 2, ingested.stdout)

    def test_dispatch_post_ingest_counts_keeps_b2_state(self):
        self._round()

        ledger = self.ledger()
        run = ledger["runs"]["r1"]
        self.assertEqual(run["kind"], "review", "ingest 不得覆盖 B2 写的 kind")
        self.assertEqual(run["faces"], ["正确性"], "ingest 不得覆盖 B2 写的 faces")
        self.assertTrue(run["verify"]["post"].startswith("pass"), "ingest 不得清掉 B2 写的 verify.post")
        self.assertEqual(len(ledger["findings"]), 2)
        for finding in ledger["findings"]:
            self.assertEqual(finding["run"], "r1")
            self.assertEqual(finding["verdict"]["state"], "pass")

        counted = _run_handoff("counts", "--root", str(self.root))
        self.assertEqual(counted.returncode, 0, counted.stdout + counted.stderr)
        # 两条都 相关(major + minor): 入账初值 fix, 未经 disp
        self.assertEqual(counted.stdout.strip(), "修 2 / 入池 0 / 检 2/2 / 轮 1")

    def test_counts_reads_b2_verify_state(self):
        self._round()
        ledger = self.ledger()
        ledger["runs"]["r1"]["verify"]["post"] = "anomaly"
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        counted = _run_handoff("counts", "--root", str(self.root))
        self.assertEqual(counted.returncode, 1, counted.stdout + counted.stderr)
        self.assertIn("anomaly", counted.stderr)


class OpenRoundBatch2Test(_DispatchFixture):
    """第 2 批开轮命令: 自带 pack / 脚本定面 / 另存哈希 / 自动 brief / 接缝旗标 / 修复后去向与 trailer(D1/D3/D5/D7/D13)。"""
    def _round(self, run: int, kind: str = "review", findings: list[dict] | None = None) -> None:
        """开一轮并闭合(post PASS), 可选交件+ingest; 开下一轮的前置。"""
        args = ["--kind", kind] if kind != "review" else []
        proc = self.dispatch(*args)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        anchor = self.anchor(proc)
        if findings is not None:
            inbox = self.batch / f"r{run}" / "inbox"
            inbox.mkdir(parents=True, exist_ok=True)
            (inbox / "findings-正确性.json").write_text(json.dumps(findings, ensure_ascii=False), encoding="utf-8")
        post = self.verify("post", "--control-manifest", anchor)
        self.assertEqual(post.returncode, 0, post.stdout + post.stderr)
        if findings is not None:
            ing = _run_handoff("ingest", "--root", str(self.root))
            self.assertEqual(ing.returncode, 0, ing.stdout + ing.stderr)

    @staticmethod
    def _finding(sev: str = "major", line: int = 1, quote: str = "line one") -> dict:
        return {
            "file": "src/app.py",
            "line": line,
            "quote": quote,
            "severity": sev,
            "claim": "开轮测试发现",
            "relevance": "相关",
            "fix": "示例修法",
        }

    def test_faces_from_script_and_dispatch_count_in_ledger(self):
        # D3: 不带 --faces 时按固定表定面, 派发 K 写进台账; --faces 仍是覆盖口
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        expected = list(dispatch_faces(2, False))
        self.assertEqual(self.ledger()["runs"]["r1"]["faces"], expected)
        self.assertEqual(self.ledger()["runs"]["r1"]["派发"], len(expected))
        self.assertIn("FACES " + ",".join(expected), (self.control / "dispatch.md").read_text(encoding="utf-8"))

        # 超 400 行: 脚本派 2 个(正确性 + 测试缺口), 不需 agent 手算 --faces
        (self.root / "src" / "big.py").write_text("".join(f"v{i} = {i}\n" for i in range(450)), encoding="utf-8")
        self.void_latest(self.anchor(proc))
        proc2 = self.dispatch()
        self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)
        faces2 = self.ledger()["runs"]["r2"]["faces"]
        self.assertEqual(faces2, ["正确性", "测试缺口"])  # 只超行数不敏感
        self.assertEqual(self.ledger()["runs"]["r2"]["派发"], 2)

    def test_size_growth_after_round_forces_dispatch_rereview(self):
        # 26-12-25-0949 方案 D: 首轮 2 行批合法派 1 面, 收轮后批涨过 400 —— 修复后去向改判复评补派,
        # 复评轮按现算固定表派 2 面并把 派发 K 写进台账(生成器取各轮最大值后即可过闸门)。
        self._round(1, findings=[])
        (self.root / "src" / "big.py").write_text("".join(f"v{i} = {i}\n" for i in range(450)), encoding="utf-8")
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[note] 去向: 复评一轮", proc.stdout)
        self.assertIn("派发不足", proc.stdout)
        self.assertFalse(any(l.startswith("Review: ") for l in proc.stdout.splitlines()), "补派开轮不发 trailer")
        runs = self.ledger()["runs"]
        self.assertEqual(runs["r2"]["kind"], "rereview")
        self.assertEqual(runs["r2"]["faces"], ["正确性", "测试缺口"])
        self.assertEqual(runs["r2"]["派发"], 2)

    def test_size_rule_overrides_close_when_growth_comes_after_last_rereview(self):
        # 尾部长大(26-12-25-0949 死锁点): r1/r2 都在 ≤400 行开轮(各派 1 面), 复评后批才涨过 400 ——
        # 旧口径判「复评后收批」直接放行, 闸门按提交时行数要 派发 ≥2, 死锁; 尺寸规则改判复评补派。
        self._round(1, findings=[self._finding("blocker", 1, "line one")])
        (self.root / "src" / "app.py"
        ).write_text((self.root / "src" / "app.py").read_text(encoding="utf-8") + "blocker fix\n", encoding="utf-8")
        proc = self.dispatch()  # 修了 blocker -> 复评 r2(小批, 1 面)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.ledger()["runs"]["r2"]["kind"], "rereview")
        self.assertEqual(self.ledger()["runs"]["r2"]["派发"], 1)
        anchor = self.anchor(proc)
        post = self.verify("post", "--control-manifest", anchor)
        self.assertEqual(post.returncode, 0, post.stdout + post.stderr)
        (self.root / "src" / "big.py").write_text("".join(f"v{i} = {i}\n" for i in range(450)), encoding="utf-8")
        proc2 = self.dispatch()  # rounds=2 + 批现算 453 行: 旧口径给 close, 尺寸规则改判复评
        self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)
        self.assertIn("[note] 去向: 复评一轮", proc2.stdout)
        self.assertIn("派发不足", proc2.stdout)
        runs = self.ledger()["runs"]
        self.assertEqual(runs["r3"]["kind"], "rereview")
        self.assertEqual(runs["r3"]["faces"], ["正确性", "测试缺口"])
        self.assertEqual(runs["r3"]["派发"], 2)

    def test_trailer_dispatch_k_is_max_over_live_rounds(self):
        # 26-12-25-0949 方案 D: 派发 K = 各非 void 轮最大值 —— 首轮 1 面、复评补派 3 面 -> trailer 记 3
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        ledger = self.ledger()
        ledger["runs"]["r1"]["派发"] = 1
        ledger["runs"]["r2"] = {
            "kind": "rereview",
            "faces": ["正确性", "安全", "测试缺口"],
            "派发": 3,
            "void": False,
            "verify": {
                "post": "pass"
            },
        }
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False), encoding="utf-8")
        trailer = _load_handoff().build_trailer(self.root, self.a12)
        self.assertIn("· 派发 3 ·", trailer)
        ledger["runs"]["r2"]["void"] = True  # void 轮不顶数: 退回 r1 的 1
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False), encoding="utf-8")
        self.assertIn("· 派发 1 ·", _load_handoff().build_trailer(self.root, self.a12))

    def test_seam_flag_adds_final_section(self):
        proc = self.dispatch("--seam")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        text = (self.control / "dispatch.md").read_text(encoding="utf-8")
        self.assertIn("## 接缝终审", text)
        self.assertIn("接口/数据结构漂移", text)
        self.assertIn("不重评已评代码", text)
        self.assertFalse(self.ledger()["runs"]["r1"].get("seam", False), "旗标只进派遣单, 不伪造台账状态")

        # 不带旗标: 无接缝终审段
        self.void_latest(self.anchor(proc))
        proc2 = self.dispatch()
        self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)
        self.assertNotIn("## 接缝终审", (self.control / "dispatch.md").read_text(encoding="utf-8"))

    def test_rereview_auto_brief(self):
        self._round(1, findings=[])
        proc = self.dispatch("--kind", "rereview")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        brief = self.batch / "r2" / "brief-rereview.md"
        self.assertTrue(brief.is_file(), "复评轮自动带上轮清单(brief-rereview 落新轮)")
        self.assertIn("只答上轮存活发现是否闭合", brief.read_text(encoding="utf-8"))

    def test_selfcheck_after_fix_prints_trailer_and_passes_gate(self):
        findings = [self._finding("major", 1, "line one"), self._finding("minor", 2, "line two")]
        self._round(1, findings=findings)
        # 工作区有修复: 追加一行 => 快照增量 > 0
        (self.root / "src" / "app.py"
        ).write_text((self.root / "src" / "app.py").read_text(encoding="utf-8") + "fix line\n", encoding="utf-8")
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        trailer = next(l for l in proc.stdout.splitlines() if l.startswith("Review: "))
        self.assertIn("· 自查 ", trailer)
        self.assertIn("· 落后 ", trailer)
        self.assertNotIn("派发 ?", trailer)
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1"], "自查收批不发新派遣单")
        # 生成的 trailer 过提交闸门( declarations 与 pack 现算一致, 自查字段合法)
        msg = self.root / ".git" / "COMMIT_MSG_AI.txt"
        msg.write_text(trailer + "\n", encoding="utf-8")
        clean_env = dict(os.environ)
        clean_env.pop("COMMIT_FLOW_MSG_FILE", None)  # 提交引擎 env 会指向真仓库消息, 夹具须隔离
        gated = subprocess.run(
            [sys.executable, str(PKG / "scripts" / "check_review_trace.py"), "--root",
             str(self.root)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=clean_env,
        )
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)

    def test_close_after_rereview_prints_trailer_without_selfcheck(self):
        self._round(1, findings=[self._finding("major", 1, "line one")])
        self._round(2, kind="rereview", findings=[])
        (self.root / "src" / "app.py").write_text(
            (self.root / "src" / "app.py").read_text(encoding="utf-8") + "post-review fix\n", encoding="utf-8"
        )
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        trailer = next(l for l in proc.stdout.splitlines() if l.startswith("Review: "))
        self.assertIn("· 复评后修 ", trailer)
        self.assertNotIn("· 自查 ", trailer)
        self.assertIn("· 轮 2", trailer)
        self.assertEqual(sorted(self.ledger()["runs"]), ["r1", "r2"], "复评后收批不发新轮")

    def test_blocker_fix_after_round_opens_rereview(self):
        self._round(1, findings=[self._finding("blocker", 1, "line one")])
        (self.root / "src" / "app.py"
        ).write_text((self.root / "src" / "app.py").read_text(encoding="utf-8") + "blocker fix\n", encoding="utf-8")
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("复评一轮", proc.stdout)
        self.assertEqual(self.ledger()["runs"]["r2"]["kind"], "rereview")
        self.assertTrue((self.batch / "r2" / "inbox").is_dir())
        self.assertTrue((self.batch / "r2" / "brief-rereview.md").is_file())

    def test_rereview_then_blocker_again_opens_r3_rereview(self):
        # F2: 复评后又修 blocker 再开一轮 —— 整链经 cmd_dispatch, 不只纯函数层
        self._round(1, findings=[self._finding("blocker", 1, "line one")])
        self._round(2, kind="rereview", findings=[self._finding("blocker", 2, "line two")])
        (self.root / "src" / "app.py").write_text(
            (self.root / "src" / "app.py").read_text(encoding="utf-8") + "post-rereview blocker fix\n",
            encoding="utf-8"
        )
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("复评一轮", proc.stdout)
        self.assertEqual(self.ledger()["runs"]["r3"]["kind"], "rereview")
        self.assertTrue((self.batch / "r3" / "brief-rereview.md").is_file())
        self.assertFalse(any(l.startswith("Review: ") for l in proc.stdout.splitlines()), "开复评轮不发 trailer")

    def test_trailer_blocker_excludes_void_round(self):
        # C1: void 轮残留 blocker+pass+fix 不计入 trailer 的 blocker(否则自查闭合被闸门误判红)
        proc = self.dispatch()  # 建真批/台账/快照, 供 build_trailer 现算 anchor/base_hash/行数
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        ledger = self.ledger()
        ledger["runs"] = {
            "r1": {
                "kind": "review",
                "faces": ["正确性"],
                "派发": 1,
                "void": True,
                "verify": {
                    "post": "pass"
                }
            },
            "r2": {
                "kind": "review",
                "faces": ["正确性"],
                "派发": 1,
                "void": False,
                "verify": {
                    "post": "pass"
                }
            },
        }
        ledger["findings"] = [
            {
                "id": "F1",
                "run": "r1",
                "file": "src/app.py",
                "line": 1,
                "quote": "line one",
                "severity": "blocker",
                "claims": ["F1"],
                "fix": "示例修法",
                "verdict": {
                    "state": "pass"
                },
                "disposition": {
                    "state": "fix",
                    "note": "",
                    "at": ""
                },
            }
        ]
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False), encoding="utf-8")

        trailer = _load_handoff().build_trailer(self.root, self.a12, selfcheck_lines=1)
        self.assertIn("· blocker 0", trailer)
        self.assertNotIn("· blocker 1", trailer)
        self.assertIn("· 自查 1 行", trailer)
        # 生成的 trailer 过闸门自查机检: blocker 口径与 counts_of 统一后不再命中「修 blocker 须再评一轮」
        blocker = int(re.search(r"blocker\s*(\d+)", trailer).group(1))
        self.assertEqual(blocker, 0)
        self.assertIsNone(_load_trace()._selfcheck_fail(trailer, blocker, {"increment": 1}))

    def test_selfcheck_offline_trailer_marks_behind_unverifiable(self):
        # F3: 离线探针下 selfcheck trailer 带「· 落后 不可核实」且 rc=0 不判红
        self._round(1, findings=[self._finding("major", 1, "line one")])
        (self.root / "src" / "app.py"
        ).write_text((self.root / "src" / "app.py").read_text(encoding="utf-8") + "fix line\n", encoding="utf-8")
        self.git("remote", "set-url", "origin", str(self.tmp / "no-such-remote"))  # 远端不可达 -> PROBE offline
        proc = self.dispatch()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        trailer = next(l for l in proc.stdout.splitlines() if l.startswith("Review: "))
        self.assertIn("· 自查 ", trailer)
        self.assertIn("· 落后 不可核实", trailer)
        self.assertNotIn("[FAIL]", proc.stdout + proc.stderr)
        # 不判红: 生成的 trailer 过提交闸门(落后只是信息字段)
        msg = self.root / ".git" / "COMMIT_MSG_AI.txt"
        msg.write_text(trailer + "\n", encoding="utf-8")
        clean_env = dict(os.environ)
        clean_env.pop("COMMIT_FLOW_MSG_FILE", None)  # 提交引擎 env 会指向真仓库消息, 夹具须隔离
        gated = subprocess.run(
            [sys.executable, str(PKG / "scripts" / "check_review_trace.py"), "--root",
             str(self.root)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=clean_env,
        )
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)


class ReviewFinalizeTest(_DispatchFixture):
    """finalize 收轮命令端到端(第3批): 缺省读 sidecar + 全闭合打印 trailer + 三类作废重派。"""
    def _finalize(self, *args: str) -> subprocess.CompletedProcess:
        return _run_dispatch("finalize", "--root", str(self.root), *args)

    @staticmethod
    def _trailer(stdout: str) -> str:
        lines = [l for l in stdout.splitlines() if l.startswith("Review: ")]
        assert len(lines) == 1, f"应恰好一条收批 trailer, 得 {lines!r}"
        return lines[0]

    def _submit(self) -> None:
        inbox = self.batch / "r1" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / "findings-正确性.json").write_text(
            json.dumps(
                [
                    {
                        "file": "src/app.py",
                        "line": 1,
                        "quote": "line one",
                        "severity": "major",
                        "claim": "示例问题",
                        "relevance": "相关",
                        "fix": "示例修法",
                    }
                ],
                ensure_ascii=False
            ),
            encoding="utf-8"
        )

    def test_finalize_reads_sidecar_and_counts_five(self):
        # F4: 不传 --control-manifest 也能读 sidecar 走完 verify.post -> ingest -> counts, 出五值
        dispatched = self.dispatch("--faces", "正确性")
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        self.write_pre()  # 正常路径: 有 pre 证据
        self._submit()
        fin = self._finalize()  # 不传锚
        self.assertEqual(fin.returncode, 0, fin.stdout + fin.stderr)
        self.assertIn("PASS", fin.stdout)
        self.assertIn("轮次: r1", fin.stdout)
        self.assertRegex(fin.stdout, r"修 \d+ / 入池 \d+ / 检 \d+/\d+ / 轮 \d+")
        self.assertTrue(self.ledger()["runs"]["r1"]["verify"]["post"].startswith("pass"))

    def test_finalize_without_pre_still_succeeds(self):
        # F4: D10 缺 pre 不作废 —— inbox 无 pre 文件 finalize 仍成功
        dispatched = self.dispatch("--faces", "正确性")
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        inbox = self.batch / "r1" / "inbox"
        self.assertFalse(list(inbox.glob("pre-*.txt")), "本例故意不写 pre")
        self._submit()
        fin = self._finalize()
        self.assertEqual(fin.returncode, 0, fin.stdout + fin.stderr)
        self.assertIn("PASS", fin.stdout)
        self.assertRegex(fin.stdout, r"修 \d+ / 入池 \d+ / 检 \d+/\d+ / 轮 \d+")
        self.assertFalse(self.ledger()["runs"]["r1"]["void"], "缺 pre 不作废")
        self.assertTrue(self.ledger()["runs"]["r1"]["verify"]["post"].startswith("pass"))

    @_real_smoke  # 真子进程冒烟: finalize 收轮 + 闸门自检走真 python 子进程
    def test_finalize_all_closed_prints_trailer_and_passes_gate(self):
        # 第3批: 全闭合支 —— 发现清单 + 整行 trailer + 收批提示; 生成的 trailer 过提交闸门
        dispatched = self.dispatch("--faces", "正确性")
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        self._submit()
        fin = self._finalize()  # 不传锚, 读 sidecar
        self.assertEqual(fin.returncode, 0, fin.stdout + fin.stderr)
        self.assertRegex(fin.stdout, r"修 \d+ / 入池 \d+ / 检 \d+/\d+ / 轮 \d+")
        self.assertIn("逐字写进提交信息", fin.stdout)
        trailer = self._trailer(fin.stdout)
        self.assertRegex(trailer, r"^Review: .* · \d+ 行 · blocker \d+ · 修 \d+ · 入池 \d+ · 检 \d+/\d+ · 基 ")
        self.assertIn("· 派发 1", trailer)
        self.assertIn("· 轮 1", trailer)
        self.assertIn("· 落后 ", trailer)  # 本地分支有远端且已推, 给实测笔数
        self.assertNotIn("· 自查 ", trailer)
        self.assertNotIn("· 复评后修 ", trailer)
        # 收批 trailer 逐字写进提交信息, 过闸门(声明行数与基哈希均为打印时现算, 与闸门同口径)
        msg = self.root / ".git" / "COMMIT_MSG_AI.txt"
        msg.write_text(trailer + "\n", encoding="utf-8")
        clean_env = dict(os.environ)
        clean_env.pop("COMMIT_FLOW_MSG_FILE", None)
        gated = subprocess.run(
            [sys.executable, str(PKG / "scripts" / "check_review_trace.py"), "--root",
             str(self.root)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=clean_env,
        )
        self.assertEqual(gated.returncode, 0, gated.stdout + gated.stderr)

    def test_finalize_missing_findings_voids_and_redispatch(self):
        # 第3批没交件: 缺任一面的 findings 即作废重派 + 落 void + 无 trailer, 给下一步
        dispatched = self.dispatch("--faces", "正确性,安全")
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        inbox = self.batch / "r1" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / "findings-正确性.json").write_text("[]", encoding="utf-8")  # 只交一面, 缺 安全
        self.assertFalse(list(inbox.glob("pre-*.txt")), "D10: 不查 pre")
        fin = self._finalize()
        self.assertEqual(fin.returncode, 1, fin.stdout + fin.stderr)
        self.assertIn("作废重派: 本轮没交件", fin.stdout)
        self.assertIn("findings-安全.json", fin.stdout)
        self.assertIn("零发现也要交 []", fin.stdout)
        self.assertIn("下一步:", fin.stdout)
        self.assertFalse([l for l in fin.stdout.splitlines() if l.startswith("Review: ")], "作废不打收批 trailer")
        self.assertTrue(self.ledger()["runs"]["r1"]["void"], "没交件即落 void")
        self.assertFalse(list(inbox.glob("*.tmp")), "原子写不留 .tmp")

    def test_finalize_object_changed_is_redispatch_no_trailer(self):
        # 第3批对象变: 改可评面指纹 -> verify.post 判红落 void, finalize 转作废重派且不打 trailer
        dispatched = self.dispatch("--faces", "正确性")
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        self.write_pre()
        self._submit()
        (self.root / "src" /
         "app.py").write_text((self.root / "src" / "app.py").read_text(encoding="utf-8") + "越界新增行\n", encoding="utf-8")
        fin = self._finalize()
        self.assertNotEqual(fin.returncode, 0)
        self.assertIn("作废重派: 收尾复核未通过", fin.stdout)
        self.assertFalse([l for l in fin.stdout.splitlines() if l.startswith("Review: ")], "判红不打 trailer")
        self.assertTrue(self.ledger()["runs"]["r1"]["void"], "对象变 post 已落 void")

    def test_finalize_rerun_after_disposition_change_gets_final_trailer(self):
        # 第3批可重入: 改处置后重跑 finalize 得最终 trailer, 重跑不重置 by=agent 的处置
        dispatched = self.dispatch("--faces", "正确性")
        self.assertEqual(dispatched.returncode, 0, dispatched.stdout + dispatched.stderr)
        self._submit()
        first = self._finalize()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        trailer1 = self._trailer(first.stdout)
        fid = self.ledger()["findings"][0]["id"]
        # 模拟 agent 改处置(入池): 与 HandoffFindingsTest 的 disp 同 schema, by=agent
        ledger = self.ledger()
        target = next(f for f in ledger["findings"] if f["id"] == fid)
        target["disposition"] = {"state": "issue", "note": "", "at": "26-12-14-0000", "by": "agent"}
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        second = self._finalize()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        trailer2 = self._trailer(second.stdout)
        self.assertNotEqual(trailer1, trailer2, "改处置后重跑得最终 trailer")
        self.assertRegex(trailer2, r"· 入池 [1-9]\d*", "最终 trailer 反映改后的入池处置")
        after = next(f for f in self.ledger()["findings"] if f["id"] == fid)
        self.assertEqual(after["disposition"]["state"], "issue")
        self.assertEqual(after["disposition"]["by"], "agent", "重跑 ingest 不覆盖 agent 处置")


class PackPreformatTest(unittest.TestCase):
    """pack 默认在算基哈希前经 commands 引擎调 dev.fmt(不重写 yapf 逻辑); --no-fmt 跳过。

    临时仓放一个假 run.py 记录调用并模拟格式化, 证明「格式化发生在哈希之前」与逃生口有效。
    """
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)
        self.base = _make_repo(self.tmp, sensitive=False)
        tests = self.tmp / "tests"
        tests.mkdir()
        (tests / "fmt_me.py").write_text("x=1\n", encoding="utf-8")
        self.marker = self.tmp.parent / f"fmt-called-{self.tmp.name}"
        engine = self.tmp / ".agents" / "skills" / "commands" / "scripts" / "run.py"
        engine.parent.mkdir(parents=True)
        engine.write_text(
            "import pathlib, sys\n"
            "args = sys.argv[1:]\n"
            "assert args[:3] == ['run', 'dev.fmt', '--'], args\n"
            f"with pathlib.Path({str(self.marker)!r}).open('a', encoding='utf-8') as fh:\n"
            "    fh.write(chr(10).join(args[3:]) + chr(10))\n"
            "for rel in args[3:]:\n"
            "    p = pathlib.Path(rel)\n"
            "    p.write_text(p.read_text(encoding='utf-8').replace('x=1', 'x = 1'), encoding='utf-8')\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.marker.unlink(missing_ok=True)
        self._tmpdir.cleanup()

    def test_pack_calls_dev_fmt_before_hashing(self):
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[fmt] 已调用 dev.fmt 格式化 1 个可评 py 文件", proc.stdout)
        self.assertTrue(self.marker.is_file(), "假引擎没有记录调用")
        self.assertEqual(self.marker.read_text(encoding="utf-8").splitlines(), ["tests/fmt_me.py"])
        self.assertEqual((self.tmp / "tests" / "fmt_me.py").read_text(encoding="utf-8"), "x = 1\n")
        # 基哈希按格式化后的树算: 再跑一次 --no-fmt 必与首次同哈希
        after = _run_script("pack", "--base", self.base, "--root", str(self.tmp), "--no-fmt")
        self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
        self.assertEqual(_line_of(proc.stdout, "基哈希:"), _line_of(after.stdout, "基哈希:"))

    def test_no_fmt_skips_engine(self):
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp), "--no-fmt")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("[fmt] 已调用", proc.stdout)
        self.assertFalse(self.marker.exists())
        self.assertEqual((self.tmp / "tests" / "fmt_me.py").read_text(encoding="utf-8"), "x=1\n")

    def test_dev_fmt_failure_fails_closed(self):
        # 失败分支必须拦下, 不能用未格式化内容静默算基哈希(否则重演 hash 漂移)
        engine = self.tmp / ".agents" / "skills" / "commands" / "scripts" / "run.py"
        engine.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("[FAIL] pack 前 dev.fmt 失败(rc=1)", proc.stderr)
        self.assertNotIn("基哈希:", proc.stdout)

    def test_missing_engine_skips_gracefully(self):
        # 临时仓夹具形态: 有可评 py 但没有 commands 引擎 -> 跳过且不改文件
        engine = self.tmp / ".agents" / "skills" / "commands" / "scripts" / "run.py"
        engine.unlink()
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[fmt] 跳过: 未找到 commands 引擎", proc.stdout)
        self.assertIn("基哈希:", proc.stdout)
        self.assertEqual((self.tmp / "tests" / "fmt_me.py").read_text(encoding="utf-8"), "x=1\n")

    def test_dispatch_no_fmt_skips_engine(self):
        # dispatch 的 --no-fmt 必须真的转发到自带 pack, 否则诊断逃生口是假开关
        proc = _run_dispatch("dispatch", "--base", self.base, "--root", str(self.tmp), "--no-fmt")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertFalse(self.marker.exists())
        self.assertEqual((self.tmp / "tests" / "fmt_me.py").read_text(encoding="utf-8"), "x=1\n")

    def test_dev_fmt_chunks_large_path_list(self):
        # 引擎内部 shell=True 受 cmd.exe 8191 上限, 大批可评 py 必须分片且不丢路径
        for i in range(90):
            name = f"chunk_{i:03d}_" + "x" * 70 + ".py"
            (self.tmp / "tests" / name).write_text("x=1\n", encoding="utf-8")
        engine = self.tmp / ".agents" / "skills" / "commands" / "scripts" / "run.py"
        engine.write_text(
            "import pathlib, sys\n"
            "args = sys.argv[1:]\n"
            "assert args[:3] == ['run', 'dev.fmt', '--'], args\n"
            "paths = args[3:]\n"
            "assert sum(len(p) + 1 for p in paths) <= 7000, len(paths)\n"
            f"with pathlib.Path({str(self.marker)!r}).open('a', encoding='utf-8') as fh:\n"
            "    fh.write(chr(10).join(paths) + chr(10))\n"
            "for rel in paths:\n"
            "    p = pathlib.Path(rel)\n"
            "    p.write_text(p.read_text(encoding='utf-8').replace('x=1', 'x = 1'), encoding='utf-8')\n",
            encoding="utf-8",
        )
        proc = _run_script("pack", "--base", self.base, "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[fmt] 已调用 dev.fmt 格式化 91 个可评 py 文件", proc.stdout)
        self.assertIn("批)", proc.stdout)
        recorded = self.marker.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(recorded), 91)
        self.assertEqual(len(set(recorded)), 91)
        self.assertTrue(all((self.tmp / rel).read_text(encoding="utf-8") == "x = 1\n" for rel in recorded))


class ReviewConfigGuardTest(unittest.TestCase):
    """2c 去项目化配置守阵(计划 26-12-28-0236): 项目路径/文案单点在 lane.toml [review]。"""
    def setUp(self):
        self._tmp_holder = tempfile.TemporaryDirectory(prefix="review_cfg_test_")
        self.tmp = Path(self._tmp_holder.name)

    def tearDown(self):
        self._tmp_holder.cleanup()

    def test_review_config_keys_and_code_constants(self):
        cfg = tomllib.loads((PKG / "lane.toml").read_text(encoding="utf-8")).get("review")
        self.assertIsInstance(cfg, dict)
        self.assertEqual(cfg["gate_config"], ".commands/my-commit-flow/.my-commit-flow.toml")
        self.assertEqual(cfg["plan_rel"], "memory-bank/plans/26-11-29-0639-plan-dev-review-handoff-mech.html")
        self.assertEqual(cfg["archive_rel"], "memory-bank/")
        self.assertEqual(cfg["fmt_engine"], ".agents/skills/commands/scripts/run.py")
        self.assertEqual(cfg["fmt_task"], "dev.fmt")
        self.assertEqual(cfg["fmt_scope"], ["src/", "tests/"])
        self.assertEqual(cfg["fmt_line_budget"], 7000)
        self.assertEqual(len(cfg["bookkeeping_prefixes"]), 6)
        self.assertEqual(cfg["non_code_prefixes"], ["memory-bank/", "docs/"])

        content = _load_content()
        self.assertEqual(content.BOOKKEEPING_PREFIXES, (".review-cache/", *cfg["bookkeeping_prefixes"]))
        self.assertEqual(content.NON_CODE_PREFIXES, (".review-cache/", *cfg["non_code_prefixes"]))
        pack = _fake_script.load_fresh(PKG / "scripts" / "review_pack.py", "_review_pack_cfg_test")
        self.assertEqual(pack.GATE_CONFIG, cfg["gate_config"])
        self.assertEqual(pack.FMT_ENGINE, cfg["fmt_engine"])
        self.assertEqual(pack.FMT_TASK, cfg["fmt_task"])
        self.assertEqual(pack.FMT_SCOPE, tuple(cfg["fmt_scope"]))
        self.assertEqual(pack.FMT_LINE_BUDGET, cfg["fmt_line_budget"])
        dispatch = _fake_script.load_fresh(PKG / "scripts" / "review_dispatch.py", "_review_dispatch_cfg_test")
        self.assertEqual(dispatch.PLAN_REL, cfg["plan_rel"])
        self.assertEqual(dispatch.ARCHIVE_REL, cfg["archive_rel"])

    def test_scripts_have_zero_project_path_literals(self):
        forbidden = (
            "memory-bank",
            "config.yml",
            "auto-qb-data",
            ".commands/my-commit-flow",
            ".agents/skills/commands",
            "src/auto_qb",
            "AGENTS.md",
            "想法.md",
            "dev.fmt",
            "gen_all",
            "26-11-29-0639-plan",
        )
        hits = []
        for script in sorted((PKG / "scripts").glob("*.py")):
            text = script.read_text(encoding="utf-8")
            for token in forbidden:
                if token in text:
                    hits.append(f"{script.name}:{token}")
        self.assertEqual(hits, [], f"review 包代码残留项目路径/文案: {hits}")

    def test_red_lines_text_read_from_gate_config(self):
        _make_repo(self.tmp, dirty=False)
        gate = self.tmp / ".commands" / "my-commit-flow" / ".my-commit-flow.toml"
        gate.write_text('red_lines = ["*custom-secret.cfg*"]\nwarn_lines = ["*custom-warn.txt*"]\n', encoding="utf-8")
        (self.tmp / "custom-secret.cfg").write_text("k=v\n", encoding="utf-8")
        (self.tmp / "custom-warn.txt").write_text("w\n", encoding="utf-8")
        proc = _run_script("pack", "--root", str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("*custom-secret.cfg*", proc.stdout)
        self.assertIn("*custom-warn.txt*", proc.stdout)
        self.assertNotIn("*config.yml*", proc.stdout)

    def test_gen_all_dead_pipeline_removed(self):
        content = _load_content()
        self.assertFalse(hasattr(content, "generated_paths"))
        gen_dir = self.tmp / ".agents" / "skills" / "memory-bank" / "scripts"
        gen_dir.mkdir(parents=True)
        (gen_dir / "gen_all.py").write_text('print("memory-bank/reports/summary.md")\n', encoding="utf-8")
        self.assertTrue(content._counted("memory-bank/reports/summary.md"))
        self.assertFalse(content._counted("memory-bank/reports/_index.md"))

    def test_load_review_cfg_fail_closed_branches(self):
        """F22: 合成 lane.toml 三条负例(缺文件/坏 TOML/缺 [review] 节)均引导性 RuntimeError, 合法样本放行。"""
        content = _load_content()
        with self.assertRaises(RuntimeError) as raised:
            content._load_review_cfg(self.tmp / "absent.toml")
        self.assertIn("[FAIL] lane 配置读取失败", str(raised.exception))

        bad = self.tmp / "bad.toml"
        bad.write_text("[review\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as raised:
            content._load_review_cfg(bad)
        self.assertIn("[FAIL] lane 配置读取失败", str(raised.exception))

        no_section = self.tmp / "no_section.toml"
        no_section.write_text("[other]\nkey = 1\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as raised:
            content._load_review_cfg(no_section)
        self.assertIn("缺 [review] 节", str(raised.exception))

        good = self.tmp / "good.toml"
        good.write_text("[review]\ngate_config = 'x.toml'\n", encoding="utf-8")
        self.assertEqual(content._load_review_cfg(good), {"gate_config": "x.toml"})

    def test_gate_rules_missing_key_and_quiet_silent(self):
        """F23: [review].gate_config 缺失与 quiet=True 静默降级两条分支 —— 返回 ([], []) 且 quiet 无 [warn]。"""
        content = _load_content()
        original = content.REVIEW_CFG
        try:
            content.REVIEW_CFG = dict(original)
            content.REVIEW_CFG.pop("gate_config", None)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(content.gate_rules(self.tmp, quiet=False), ([], []))
            self.assertIn("[review].gate_config 未配置", out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(content.gate_rules(self.tmp, quiet=True), ([], []))
            self.assertNotIn("[warn]", out.getvalue())

            for bad_rel in ("absent-gate.toml", "bad-gate.toml"):
                path = self.tmp / bad_rel
                if bad_rel.startswith("bad-"):
                    path.write_text("[gates\n", encoding="utf-8")
                content.REVIEW_CFG = dict(original, gate_config=bad_rel)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(content.gate_rules(self.tmp, quiet=True), ([], []))
                self.assertNotIn("[warn]", out.getvalue())
        finally:
            content.REVIEW_CFG = original


class SysPathRestoreTest(unittest.TestCase):
    """F-13 review 侧余项(计划 26-12-28-0236 §02 F-13): 模块级 sys.path.insert 临时插入并恢复。"""
    SCRIPTS = (
        "check_review_trace.py",
        "review_dispatch.py",
        "review_handoff.py",
        "review_pack.py",
        "review_snapshot.py",
    )

    def _leak(self, script: Path, name: str) -> list[str]:
        before = list(sys.path)
        _fake_script.load_fresh(script, name=name)
        after = list(sys.path)
        if after == before:
            return []
        extra = [p for p in after if p not in before]
        return [f"before={len(before)} after={len(after)} extra={extra}"]

    def test_production_scripts_restore_sys_path(self):
        for name in self.SCRIPTS:
            script = PKG / "scripts" / name
            self.assertEqual(self._leak(script, f"_syspath_probe_{script.stem}"), [], f"{name} 永久改 sys.path")

    def test_probe_detects_permanent_insert_synthetic(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        bad = tmp / "permanent.py"
        bad.write_text(f"import sys\nsys.path.insert(0, {str(tmp)!r})\n", encoding="utf-8")
        good = tmp / "temporary.py"
        good.write_text(
            "import sys\n_saved = list(sys.path)\ntry:\n    sys.path.insert(0, 'x')\nfinally:\n    sys.path[:] = _saved\n",
            encoding="utf-8",
        )
        self.assertTrue(self._leak(bad, "_probe_bad"), "合成永久插入样本应判红")
        self.assertEqual(self._leak(good, "_probe_good"), [], "合成临时插入样本应判绿")


class _CountingBinaryFile:
    """包装 rb 句柄, 统计 read 次数与字节数(F14 守 8 MiB 截断后立即停读)。"""

    def __init__(self, fh):
        self._fh = fh
        self.reads = 0
        self.bytes = 0

    def read(self, size=-1):
        data = self._fh.read(size)
        self.reads += 1
        self.bytes += len(data)
        return data

    def seek(self, *args, **kwargs):
        return self._fh.seek(*args, **kwargs)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return self._fh.__exit__(*args)


class SensitiveEncodingRedlineTest(unittest.TestCase):
    """F-16(计划 26-12-28-0236 §04 波次 3): 先判编码再切行 + red_lines 短路敏感面扫描。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.content = _load_content()
        subprocess.run(["git", "init", "-q"], cwd=self.tmp, check=True)
        subprocess.run(["git", "config", "user.email", "t@example.test"], cwd=self.tmp, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=self.tmp, check=True)
        (self.tmp / "app.py").write_text("v = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.tmp, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=self.tmp, check=True)
        self.base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=self.tmp, capture_output=True, text=True, check=True
        ).stdout.strip()

    def test_utf16le_line2_keyword_not_shifted_by_low_byte_0x0a(self):
        # U+0A41 的 UTF-16LE 低字节是 0x0A: 按单字节 0x0A 切行会把第 2 行劈成两行, 关键词漂到第 3 行
        bom_text = "x = 1\n\u0a41 password = hunter2\n"
        (self.tmp / "bom.ini").write_bytes(b"\xff\xfe" + bom_text.encode("utf-16-le"))
        nobom_text = "v = 1\n\u0a41 note = ok\ncredential = c\n"
        (self.tmp / "nobom.cfg").write_bytes(nobom_text.encode("utf-16-le"))
        self.assertEqual(
            self.content.sensitive_batch(self.tmp, [], ["bom.ini", "nobom.cfg"], self.base),
            [("bom.ini", 2), ("nobom.cfg", 3)],
        )

    def test_redline_path_short_circuits_line_scan(self):
        limit = self.content.SENSITIVE_SCAN_BYTE_LIMIT
        big = tmp_rel = "big.ini"
        (self.tmp / big).write_bytes(b"x = 1\n" * (limit // 6 + 1) + b"password = late\n")
        notes: list[str] = []
        self.assertEqual(
            self.content.sensitive_batch(self.tmp, [], [tmp_rel], self.base, red_lines=["*big.ini"], note=notes.append),
            [(big, 0)],
        )
        self.assertEqual(notes, [], "红线路径短路后不应再扫行(无截断 note)")
        (self.tmp / "small.ini").write_bytes(b"\xff\xfe" + "x = 1\npassword = p\n".encode("utf-16-le"))
        self.assertEqual(
            self.content.sensitive_batch(self.tmp, [], ["small.ini"], self.base, red_lines=["*small.ini"]),
            [("small.ini", 0)],
        )
        # 不给 red_lines 时保持全文行扫描语义
        self.assertEqual(
            self.content.sensitive_batch(self.tmp, [], ["small.ini"], self.base),
            [("small.ini", 2)],
        )

    def test_encoding_of_bom_and_nul_distribution(self):
        # F-9: _encoding_of 的 UTF-16LE/BE、UTF-8 BOM 与无 BOM NUL 分布分支
        c = self.content
        self.assertEqual(c._encoding_of(b"\xff\xfe" + "abc".encode("utf-16-le")), "utf-16-le")
        self.assertEqual(c._encoding_of(b"\xfe\xff" + "abc".encode("utf-16-be")), "utf-16-be")
        self.assertEqual(c._encoding_of(b"\xef\xbb\xbf" + "abc".encode("utf-8")), "utf-8-sig")
        self.assertEqual(c._encoding_of("abc".encode("utf-16-le")), "utf-16-le")
        self.assertEqual(c._encoding_of("abc".encode("utf-16-be")), "utf-16-be")
        lead = "中文配置说明" * 12  # 首 64 字节全中文, 无 NUL 证据 -> 暂判 utf-8, 由后续块复核(F-1)
        self.assertEqual(c._encoding_of(lead.encode("utf-16-le")[:64]), "utf-8")
        self.assertEqual(c._encoding_of(lead.encode("utf-16-be")[:64]), "utf-8")

    def test_utf16_first_64_bytes_chinese_recheck_switches_decoder(self):
        # F-1: 首 64 字节误判 utf-8 后, 后续块 NUL 分布复核切回 UTF-16 增量解码, 后段敏感词不漏扫
        lead = "中文配置说明" * 12
        text = lead + "\npassword = hunter2\ncredential = c\n"
        for enc, name in (("utf-16-le", "late_le.cfg"), ("utf-16-be", "late_be.cfg")):
            (self.tmp / name).write_bytes(text.encode(enc))
        self.assertEqual(
            self.content.sensitive_batch(self.tmp, [], ["late_le.cfg", "late_be.cfg"], self.base),
            [("late_be.cfg", 2), ("late_be.cfg", 3), ("late_le.cfg", 2), ("late_le.cfg", 3)],
        )

    def test_utf16be_and_utf8_bom_line_numbers(self):
        # F-9: UTF-16BE(BOM + 低位 0x0A 字符) 与 UTF-8 BOM 的命中行号不漂移
        be_text = "v = 1\n\u410a note = ok\npassword = p\n"
        (self.tmp / "be_bom.ini").write_bytes(b"\xfe\xff" + be_text.encode("utf-16-be"))
        bom_text = "中文配置\ncredential = c\n"
        (self.tmp / "utf8_bom.ini").write_bytes(b"\xef\xbb\xbf" + bom_text.encode("utf-8"))
        self.assertEqual(
            self.content.sensitive_batch(self.tmp, [], ["be_bom.ini", "utf8_bom.ini"], self.base),
            [("be_bom.ini", 3), ("utf8_bom.ini", 2)],
        )

    def test_keyword_and_multibyte_across_chunk_boundary(self):
        # F-9: 敏感词 / 多字节字符横跨 SCAN_CHUNK_BYTES 块边界, 行号准确
        chunk = self.content.SCAN_CHUNK_BYTES
        zh = "中文"  # 6 字节 UTF-8
        utf8_line = zh + "x" * (chunk - 3 - len(zh.encode("utf-8"))) + "password = p\n"  # "pas"|"sword"
        utf8_tail = "secret = tail"  # 无换行, 走 pending 尾行
        (self.tmp / "boundary_utf8.py").write_bytes((utf8_line + "token = t\n" + utf8_tail).encode("utf-8"))

        be_pad = "x" * (chunk // 2 - 3)
        be_text = be_pad + "password = p\n\u410a note = ok\ncredential = c\n"
        (self.tmp / "boundary_be.cfg").write_bytes(b"\xfe\xff" + be_text.encode("utf-16-be"))

        self.assertEqual(
            self.content.sensitive_batch(self.tmp, [], ["boundary_utf8.py", "boundary_be.cfg"], self.base),
            [
                ("boundary_be.cfg", 1), ("boundary_be.cfg", 3),
                ("boundary_utf8.py", 1), ("boundary_utf8.py", 2), ("boundary_utf8.py", 3),
            ],
        )

    def test_final_tail_and_truncation_note_line_numbers(self):
        # F-9: UTF-16 尾块 decoder.decode(b"", final=True) 分支; 截断 note 与命中行号同报
        odd = b"\xff\xfe" + "secret = tail\n".encode("utf-16-le") + b"\x41"  # 末尾奇数字节只能 final 解码
        (self.tmp / "odd_tail.ini").write_bytes(odd)
        self.assertEqual(
            self.content.sensitive_batch(self.tmp, [], ["odd_tail.ini"], self.base),
            [("odd_tail.ini", 1)],
        )
        limit = self.content.SENSITIVE_SCAN_BYTE_LIMIT
        (self.tmp / "huge_boundary.py").write_bytes(
            b"a = 1\n" * ((limit - 16) // 6) + b"password = early\n" + b"b = 1\n" * 10
        )
        notes: list[str] = []
        self.assertEqual(
            self.content.sensitive_batch(
                self.tmp, [], ["huge_boundary.py"], self.base, note=notes.append
            ),
            [("huge_boundary.py", (limit - 16) // 6 + 1)],
        )
        self.assertEqual(len(notes), 1)
        self.assertIn("敏感面扫描截断", notes[0])
        self.assertIn("huge_boundary.py", notes[0])

    def test_truncation_stops_reading_after_capped_chunk(self):
        # F14: 处理完被截断的那块立即 break, 8 MiB 上限也约束读取耗时, 不再读到 EOF
        limit = self.content.SENSITIVE_SCAN_BYTE_LIMIT
        rel = "huge_plain.py"
        target = self.tmp / rel
        target.write_bytes(b"a" * (3 * limit))
        real_open = builtins.open
        proxies: list[_CountingBinaryFile] = []

        def counting_open(path, mode="r", *args, **kwargs):
            fh = real_open(path, mode, *args, **kwargs)
            if Path(path) == target and "b" in mode:
                proxy = _CountingBinaryFile(fh)
                proxies.append(proxy)
                return proxy
            return fh

        builtins.open = counting_open
        try:
            hits, note = self.content._untracked_sensitive_lines(target, rel)
        finally:
            builtins.open = real_open
        self.assertEqual(hits, [])
        self.assertIn("敏感面扫描截断", note or "")
        self.assertEqual(len(proxies), 1)
        self.assertLessEqual(proxies[0].reads, 260, f"截断后不应继续逐块读: {proxies[0].reads} reads")
        self.assertLessEqual(
            proxies[0].bytes, 2 * limit + self.content.SCAN_CHUNK_BYTES,
            f"截断后读取字节超出 2 倍上限: {proxies[0].bytes}"
        )

    def test_truncated_pending_half_line_and_final_tail(self):
        # F20: 截断早返回前 pending(含 final=True 尾字节)按 lineno+1 复核, 边界前最后半行敏感词不漏报
        limit = self.content.SENSITIVE_SCAN_BYTE_LIMIT
        full_lines = b"a = 1\n" * ((limit - 40) // 6)
        pad = b"a" * (limit - len(full_lines) - 40)
        boundary = b"password = boundary_hit " + b"x" * 20
        raw = full_lines + pad + boundary + b"\npassword = beyond_limit\n" + b"b = 1\n" * 100
        (self.tmp / "boundary_pending.py").write_bytes(raw)
        notes: list[str] = []
        self.assertEqual(
            self.content.sensitive_batch(self.tmp, [], ["boundary_pending.py"], self.base, note=notes.append),
            [("boundary_pending.py", len(full_lines) // 6 + 1)],
        )
        self.assertEqual(len(notes), 1)
        self.assertIn("敏感面扫描截断", notes[0])

        # 奇数读块让 UTF-16LE 增量解码器在截断处留有半个字符, final=True 冲出的尾字节并入 pending
        chunk_backup = self.content.SCAN_CHUNK_BYTES
        self.content.SCAN_CHUNK_BYTES = chunk_backup - 1
        try:
            text = "a = 1\n" * 10 + "password = " + "x" * (limit // 2)
            (self.tmp / "boundary_utf16.py").write_bytes(b"\xff\xfe" + text.encode("utf-16-le"))
            notes16: list[str] = []
            self.assertEqual(
                self.content.sensitive_batch(self.tmp, [], ["boundary_utf16.py"], self.base, note=notes16.append),
                [("boundary_utf16.py", 11)],
            )
            self.assertEqual(len(notes16), 1)
            self.assertIn("敏感面扫描截断", notes16[0])
        finally:
            self.content.SCAN_CHUNK_BYTES = chunk_backup

    def test_utf16_late_nul_evidence_after_64kb_chinese_prefix(self):
        # F21: >64KB 无 NUL 中文前缀, NUL 证据只在后段出现 -> carry 奇偶与 seek(0) 重解码分支
        lead = "中文配置说明" * 12000  # UTF-16 下 144000 字节全非 NUL
        for enc in ("utf-16-le", "utf-16-be"):
            self.assertGreater(len(lead.encode(enc)), self.content.SCAN_CHUNK_BYTES)
            self.assertNotIn(b"\x00", lead.encode(enc))
        cases = []
        for enc, name in (("utf-16-le", "late_nul_le.cfg"), ("utf-16-be", "late_nul_be.cfg")):
            trap = "\u0a41 note = ok\n" if enc == "utf-16-le" else "\u410a note = ok\n"
            text = lead + "\n" + trap + "password = hunter2\ncredential = c\n"
            (self.tmp / name).write_bytes(text.encode(enc))
            cases.append(name)
        expected = [
            ("late_nul_be.cfg", 3), ("late_nul_be.cfg", 4),
            ("late_nul_le.cfg", 3), ("late_nul_le.cfg", 4),
        ]
        chunk_backup = self.content.SCAN_CHUNK_BYTES
        for chunk_size in (chunk_backup, chunk_backup - 1):  # 偶/奇读块 -> carry 为空 / 1 字节
            self.content.SCAN_CHUNK_BYTES = chunk_size
            notes: list[str] = []
            try:
                self.assertEqual(
                    self.content.sensitive_batch(self.tmp, [], cases, self.base, note=notes.append),
                    expected,
                )
            finally:
                self.content.SCAN_CHUNK_BYTES = chunk_backup
            self.assertEqual(notes, [], "seek(0) 重解码后不应有截断 note")

    def test_tracked_redline_short_circuits_diff_and_glob_semantics(self):
        # F22: 已跟踪红线大 diff 直接返回 (rel, 0) 且不调 added_lines; red_lines 走 fnmatchcase glob 语义
        limit = self.content.SENSITIVE_SCAN_BYTE_LIMIT
        big = "tracked_big.ini"
        (self.tmp / big).write_bytes(b"x = 1\n" * (limit // 6 + 1) + b"password = late\n")
        subprocess.run(["git", "add", "-A"], cwd=self.tmp, check=True)
        real_added = self.content.added_lines

        def forbid_added(*args, **kwargs):
            raise AssertionError("红线路径短路后不应调用 added_lines")

        notes: list[str] = []
        self.content.added_lines = forbid_added
        try:
            self.assertEqual(
                self.content.sensitive_batch(
                    self.tmp, [big], [], self.base, red_lines=["*tracked_big.ini"], note=notes.append
                ),
                [(big, 0)],
            )
        finally:
            self.content.added_lines = real_added
        self.assertEqual(notes, [], "已跟踪红线短路后不应有截断 note")

        # * 跨 / 且大小写敏感, 非红线路径照旧走普通扫描
        for name in ("nested/config.yml.bak", "deep/secrets.env"):
            path = self.tmp / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x = 1\n", encoding="utf-8")
        (self.tmp / "CONFIG.YML").write_text("x = 1\n", encoding="utf-8")
        self.assertEqual(
            self.content.sensitive_batch(
                self.tmp, [], ["nested/config.yml.bak", "deep/secrets.env", "CONFIG.YML"], self.base,
                red_lines=["*config.yml*", "*secrets.env"],
            ),
            [("deep/secrets.env", 0), ("nested/config.yml.bak", 0)],
        )

    def test_red_lines_wiring_in_gate_and_dispatch(self):
        # F22: check_review_trace.sensitive_hit 与 review_dispatch._sensitive_hits 把 red_lines 传给 sensitive_batch
        limit = self.content.SENSITIVE_SCAN_BYTE_LIMIT
        rel = "wired_big.ini"
        (self.tmp / rel).write_bytes(b"a" * (limit + 1024))
        rules = ["*wired_big.ini"]
        trace = _load_trace()
        notes: list[str] = []
        self.assertEqual(
            trace.sensitive_hit(self.tmp, self.base, [], [rel], rules, note=notes.append),
            [rel],
        )
        self.assertEqual(notes, [], "闸门传 red_lines 后红线路径不应再触发全文截断 note")
        notes.clear()
        self.assertEqual(trace.sensitive_hit(self.tmp, self.base, [], [rel], [], note=notes.append), [])
        self.assertEqual(len(notes), 1)
        self.assertIn("敏感面扫描截断", notes[0])

        dispatch = _load_dispatch()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            sensitive, red = dispatch._sensitive_hits(self.tmp, self.base, [rel], {rel}, rules)
        self.assertEqual(sensitive, [f"{rel} (路径标记)"])
        self.assertEqual(red, [f"{rel} (红线 {rules[0]})"])
        self.assertNotIn("敏感面扫描截断", buf.getvalue())


def _load_dispatch():
    """按路径加载 review_dispatch.py(非包): 读取 PRINT_LIMIT 等模块常量。"""
    spec = importlib.util.spec_from_file_location("review_dispatch_under_test", DISPATCH_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class DispatchFileListTest(_DispatchFixture):
    """F-18(计划 26-12-28-0236 §04 波次 3): 全量清单落盘 r<N>/inbox/files.txt, PRINT_LIMIT 只管摘要。"""
    def test_full_list_landed_with_over_ten_files(self):
        for idx in range(1, 16):
            (self.root / "src" / f"extra_{idx:02d}.py").write_text(f"v_{idx} = {idx}\n", encoding="utf-8")
        proc = self.dispatch("--no-fmt", "--faces", "正确性")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        inbox = self.batch / "r1" / "inbox"
        full = inbox / "files.txt"
        self.assertTrue(full.is_file(), "全量清单未落盘")
        listed = [line for line in full.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(listed), 17, listed)
        self.assertIn("src/app.py", listed)
        self.assertIn("src/scratch.py", listed)
        self.assertIn("src/extra_15.py", listed)
        text = (self.control / "dispatch.md").read_text(encoding="utf-8")
        section = text.split("## 可评文件清单", 1)[1].split("## 阅读范围", 1)[0]
        self.assertIn(full.as_posix(), section)
        bullets = [line for line in section.splitlines() if line.startswith("- ") and "files.txt" not in line]
        self.assertEqual(len(bullets), _load_dispatch().PRINT_LIMIT + 1, bullets)  # 10 条 + "... 共 17 项"
        self.assertIn(f"... 共 {len(listed)} 项", section)
        self.assertEqual(self.verify("post", "--control-manifest", self.anchor(proc)).returncode, 0)

    def test_full_list_small_batch(self):
        proc = self.dispatch("--no-fmt", "--faces", "正确性")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        full = self.batch / "r1" / "inbox" / "files.txt"
        self.assertEqual(
            [line for line in full.read_text(encoding="utf-8").splitlines() if line.strip()],
            ["src/app.py", "src/scratch.py"],
        )
        self.assertIn(full.as_posix(), (self.control / "dispatch.md").read_text(encoding="utf-8"))


class IngestMixedRoundGuardTest(HandoffFindingsTest):
    """F-19(计划 26-12-28-0236 §04 波次 3): ingest 逐文件推断轮次, 混轮拒收并提示分轮交件。"""
    def test_mixed_round_files_rejected_and_single_round_accepted(self):
        ledger = {
            "anchor": self.ANCHOR,
            "base_hash": "abc123abc123",
            "runs": {
                "r1": {"kind": "review", "faces": ["正确性"], "void": False, "verify": {"post": "pass"}},
                "r2": {"kind": "rereview", "faces": ["安全"], "void": False, "verify": {"post": "pass"}},
            },
            "findings": [],
        }
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        f1 = self._write_inbox(1, "正确性", [self._finding(claim="R1 发现")])
        f2 = self._write_inbox(2, "安全", [])

        mixed = self._handoff("ingest", "--file", str(f1), "--file", str(f2))
        self.assertEqual(mixed.returncode, 2, mixed.stdout + mixed.stderr)
        self.assertIn("混轮", mixed.stdout + mixed.stderr)
        self.assertIn("分轮交件", mixed.stdout + mixed.stderr)
        self.assertEqual(json.loads(self.ledger_path.read_text(encoding="utf-8"))["findings"], [])

        only_r2 = self._handoff("ingest", "--file", str(f2))
        self.assertEqual(only_r2.returncode, 0, only_r2.stdout + only_r2.stderr)
        self.assertIn("轮次: r2 (来源: --file 路径)", only_r2.stdout)

        only_r1 = self._handoff("ingest", "--file", str(f1))
        self.assertEqual(only_r1.returncode, 0, only_r1.stdout + only_r1.stderr)
        self.assertIn("轮次: r1 (来源: --file 路径)", only_r1.stdout)
        saved = json.loads(self.ledger_path.read_text(encoding="utf-8"))["findings"]
        self.assertEqual([(f["run"], f["face"]) for f in saved], [("r1", "正确性")])

    def test_inbox_mixed_with_out_of_round_rejected_and_outside_falls_back(self):
        # F-10: r1/inbox 文件与轮外文件混传 rc=2 拒收、台账零写入; 全轮外路径回落台账当前轮
        ledger = {
            "anchor": self.ANCHOR,
            "base_hash": "abc123abc123",
            "runs": {
                "r1": {"kind": "review", "faces": ["正确性"], "void": False, "verify": {"post": "pass"}},
                "r2": {"kind": "rereview", "faces": ["安全"], "void": False, "verify": {"post": "pass"}},
            },
            "findings": [],
        }
        self._write_ledger(ledger)
        before = self.ledger_path.read_bytes()
        f1 = self._write_inbox(1, "正确性", [self._finding(claim="R1 发现")])
        outside = self.root / "outside-findings.json"
        outside.write_text(json.dumps([self._finding(claim="轮外发现")], ensure_ascii=False), encoding="utf-8")

        mixed = self._handoff("ingest", "--file", str(f1), "--file", str(outside))
        self.assertEqual(mixed.returncode, 2, mixed.stdout + mixed.stderr)
        self.assertIn("混轮", mixed.stdout + mixed.stderr)
        self.assertIn("分轮交件", mixed.stdout + mixed.stderr)
        self.assertEqual(self.ledger_path.read_bytes(), before, "拒收不得改写台账字节")

        only_outside = self._handoff("ingest", "--file", str(outside))
        self.assertEqual(only_outside.returncode, 0, only_outside.stdout + only_outside.stderr)
        self.assertIn("轮次: r2 (来源: 台账当前轮)", only_outside.stdout)
        self.assertEqual([f["run"] for f in self._ledger()["findings"]], ["r2"])

    def test_same_round_three_faces_together_accepted(self):
        # F25: 同一轮 r<N>/inbox 下三个面一起 --file 交件, found_runs 去重后全部按该轮入账
        self._write_ledger({
            "anchor": self.ANCHOR,
            "base_hash": "abc123abc123",
            "runs": {
                "r1": {"kind": "review", "faces": ["正确性"], "void": False, "verify": {"post": "pass"}},
            },
            "findings": [],
        })
        faces = ["正确性", "安全", "测试缺口"]
        lines = [(2, "line two"), (3, "line three"), (4, "line four")]
        files = [
            self._write_inbox(1, face, [self._finding(
                quote=quote, line=no, claim=f"{face} 发现", fix=f"{face} 修法"
            )])
            for face, (no, quote) in zip(faces, lines)
        ]
        proc = self._handoff("ingest", *[arg for p in files for arg in ("--file", str(p))])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("轮次: r1 (来源: --file 路径)", proc.stdout)
        saved = self._ledger()
        self.assertEqual(len(saved["findings"]), 3)
        self.assertEqual([f["run"] for f in saved["findings"]], ["r1"] * 3)
        self.assertEqual(sorted(f["face"] for f in saved["findings"]), sorted(faces))
        self.assertEqual(saved["runs"]["r1"]["faces"], faces)
        counted = self._handoff("counts")
        self.assertEqual(counted.returncode, 0, counted.stdout + counted.stderr)
        self.assertIn("修 3 / 入池 0 / 检 3/3 / 轮 1", counted.stdout)


if __name__ == "__main__":
    unittest.main()
