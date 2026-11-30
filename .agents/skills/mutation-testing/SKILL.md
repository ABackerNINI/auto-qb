---
name: mutation-testing
description: '变异测试定期审计的指导与流程: 按包/按模块在 Docker testbed 容器里跑 mutmut(Windows 侧兜底 pytest-gremlins), 用「机器提名 + 手工确认」把存活变异分成本洞 / 等价变异 / 假存活, 真洞入池、每轮记一条基线切片。USE FOR: 用户说「跑变异测试」「变异测试审计」「看看测试够不够硬」「补测试的薄弱面」时; 用户说「根据变异测试指导写一份针对 X 的分步执行计划」(X 是包名/模块/领域, 如 config)时 —— 按本 skill 的「派生计划」节写; 要给某个包做测试强度审计时。真洞 issue 只给了「变异形态」没给 id(形态级手搓复验)时; DO NOT USE FOR: 常规测试缺口盘点(走 test-gap-audit skill)、单纯加用例、把变异分数挂进提交闸门、前端(JS)变异测试(结构前提不具备, 见报告 §12)。'
user-invocable: true
---

# 变异测试定期审计

把「测试够不够硬」从直觉变成可测量的审计: 机器批量提名「活着的变异」, 人手工确认哪些是真洞。

- 证据与全部实测数字在报告 [26-10-08-0231-report-mutation-testing-feasibility.html](../../../memory-bank/reports/26-10-08-0231-report-mutation-testing-feasibility.html) —— 本 skill 只留「怎么做」; 框架比对/成本模型/实测表一律引报告, 不复述(复述必然漂移)。
- 命令一律走 `.commands/mutants/` 包的 task id, 本 skill 不抄命令本体(手抄会被 `commands run doc.drift` 判红)。
- 本 skill 是排期锚(常驻 issue)与执行之间的那层「怎么做」; 「要不要做/什么时候做」在 issue 侧, 「做到哪了」在任务档案侧。
- 环境: mutmut 主力面=Docker testbed 常驻容器 `auto-qb-testbed`, 镜像仓落容器内 `/root/auto-qb-tests/mutation/<pkg>`(默认按 `--target` 派生, 每目标一份); 旧 WSL 形态已退役, 历史留痕见文末「坑」。

## 这套流程怎么运转 (优化后的四段)

职责互不重叠的四段, 每段只在一个工位有权威(见 [doc-forms 约定](../../../memory-bank/conventions/doc-forms.md)):

| 段 | 是什么 | 谁做 | 落在哪 |
|---|---|---|---|
| 1 排期锚 | 常驻 issue, 状态恒 `Open`; 只管「要不要做/什么时候做/覆盖到哪几个包了」 | 用户拍板 | `memory-bank/issues/<stamp>-test-mutation-audit-standing.html` |
| 2 派生计划 | 针对某个包/模块的分步执行计划(一次一件事) | agent(按本 skill 的「派生计划」节) | `memory-bank/plans/<stamp>-plan-<topic>.html` |
| 3 执行一轮 | 按包跑一轮 mutmut → 手工确认存活变异 → 补测 → 复跑 | 人工(定期, 全量或部分) | 命令走 `.commands/mutants/` 包 |
| 4 记录 | 每轮一条基线切片; 确认的真洞各自入池或当场补测; 同步更新锚的 §07 覆盖进度总表 | agent | `testing/baselines/` + `issues/` + 锚 §07 |

- issue 只做锚, 不记流水: 轮次记录进任务档案+基线切片, issue 只留一行指针。例外: 锚 §07「覆盖进度总表」每轮实施后必更(见下文), 只放一行一个包的刻度与指针, 不是流水。重建台账/逐轮日志或把逐轮数字写回锚里会判红 —— 守卫 `check_mutation_anchor.py` 经 kb 包 `kb.anchor` task 显式挂载(不在 `kb.check` 默认链)。
- 一次计划只对一个包: 计划是「怎么修、为什么这么修」的冻结件; 跨包推进是多份计划的事。
- 真洞不是「issue 的一条」, 是「各自的 issue」: 确认成真洞后按 create-issue 独立入池; 常驻 issue 只做它们的共同上游。
- 每轮都要有基线切片: 没有切片的轮次等于没跑 —— 下一轮无法比较「存活数降了没有」。
- 人工执行=人工确认, 不是人工跑命令: 命令由 agent 跑; 人的不可替代动作是判断一个存活变异是不是真洞(唯一判据: 拿全套件手工改一次, 看红不红)。

## 关键取舍 (照抄自报告的结论, 不再重开)

| 取舍 | 定论 | 理由(引报告) |
|---|---|---|
| 做不做 | 做, 但只在定期审计 | 便宜(每变异0.015–0.16s), 但仍是全量测试的几十倍(§02/§08) |
| 框架 | mutmut(容器)主力+pytest-gremlins(Windows)兜底 | 同环境同池: mutmut 用58%墙时打3.8倍变异, 且打得到字符串/语句类(§07) |
| 进不进闸门 | 不进 | 反馈太慢; 工具硬要求基线全绿才开跑; 覆盖闸门已挂98%(§02) |
| 一把跑全项目 | 不行, 按包是硬要求 | 实测37%/74%两处把宿主打挂(§07 对照四, WSL 时代实测; 容器12G共享内存同理勿试) |
| 前端(JS) | 暂不做 | 无单元层, 唯一执行面是真浏览器 e2e, 前提不成立(§12) |
| 目标 | 不是「分数涨」 | 是「包内不再有不知道为什么活着的变异」; 等价变异杀不掉是数学事实(§11) |

## 硬约束 (缺一条就会白跑、假绿或挤兑容器内存)

1. 按包/按模块切目标, 永不一把跑全 `src` —— 全量挤兑容器 VM 的共享内存(12G, 与宿主全部容器、并行全量 pytest 共用); 僵死救回=`docker restart auto-qb-testbed`(镜像仓在容器可写层, restart 保留; 重建容器才丢, 丢了 `mutants.setup` 可重建)。
2. 选择池必须是「定向的几个测试文件」, 别用全 `tests/` —— 宽池的代价落在内存, 不在结论上(报告 §07 对照五)。
3. `process_isolation = "forkserver"` —— 默认 `fork` 会让注册表类守阵假红(同一份镜像树手跑却是绿的, 极难归因)。
4. 文本层守阵必须 `--deselect` —— mutmut 把变异体写进同一份文件, 「读源码文本做断言」的守阵在基线就红, 整轮直接中断(结构性劣势, gremlins 没有)。当前清单=包 `set_conf.py` 的 `DEFAULT_DESELECT`, 新增/改名文本层守阵时同步核这张表, 漂移由包内 `test_mutants.py` 的 `DeselectTableTest` 兜底(文件或函数改名即判红); flaky 用例另表 `FLAKY_DESELECT`, run 与 verify 都自动 deselect。
5. 必带 `-n 0 --no-cov` —— 抵消 `pyproject [tool.pytest.ini_options]` 的 addopts `-n 8` 与覆盖率闸; 否则报错/零变异/子集跑必不达标。
6. `--max-children` 别拉满 —— 容器 8 vCPU 配额(nproc=8), 默认取 `os.cpu_count()` 会打挂; 包级轮用默认 3(4路并发峰值曾 OOM)。
7. 基线不绿不开跑 —— 工具会直接跳过(实测 `skipping mutation testing because N baseline test(s) failed`); 先修基线。
8. 镜像别放慢盘 —— 容器形态天然满足: 根 fs=overlayfs, 无宿主盘挂载, `git clone` 容器内直连 Gitee, 无 IO 陷阱(WSL 时代 `/mnt/*` 9p 禁令已随形态退役, 留痕见包内 why.md 排障表)。

9-15 是流程约束(脚本没法内建, 靠执行时守):

9. 池要覆盖被测包的「函数面」—— 池窄到只剩几个文件时, 被测包里没有被池碰过的函数会整片落进 `no tests`, 那批变异连三分类都做不了; 定池时先核「目标包的公开函数有没有对应的池内用例」, 缺的先补进池再跑。
10. S4 的规模要主动收窄 —— 逐条跑全套件是整轮时间大头(~15s/条); 别对「全部存活」无差别开跑: 先用 `mutants.report` 的汇总挑优先文件(判据密度×出错代价高的档), 或按变异形态(`continue→break`/边界/`and-or`/语句删除)筛, 再 `mutants.verify`。基线不必全绿 —— `verify` 自带一遍基线, 判据是差集; 但基线越红判据越弱, 真要做量化结论先把平台失败修绿。
11. 复跑要带「新守阵」时用 `--no-refresh` —— `mutants.run` 默认会 `git checkout -f` 把镜像刷成 develop, 未提交的测试改动会被冲掉; 补测后的复跑先把新测试 `cp` 进镜像 `tests/`, 再 `--no-refresh`。S4 要的是 develop 的全套件, 用默认(刷新)即可。
12. 每轮实施完成后同步更新常驻锚 §07 覆盖进度总表 —— 跑完一轮(出基线切片)就改该包那一行(日期/变异数/杀死率/轮次/状态/切片链接), 新包先插行; 不更视为该轮未收尾。规程见下节「覆盖进度总表(收尾必更)」。
13. 手上只有「变异形态」没有 id 时, 走形态级手搓复验, 别硬凑 `mutants.verify` —— 真洞 issue 常只写形态给不出 id, 而 `mutants.verify` 是按 id 工作的。做法见下节「形态级手搓复验(无 id 时的第二条路)」。
14. 并行会话别共用同一份镜像仓 —— 容器是全宿主共享的, 同 target 的并行会话仍互冲: `mutants.run` 每次都 `rm -rf mutants`, 并行会话一开跑就把你正在跑的 `mutants/<pkg>/*.meta` 一起删掉。同目标并行用 `--mirror <容器内绝对路径>` 各占一份(`report`/`verify` 带同一个 `--mirror`), 并存时把 `--children` 降到 2(对方 3); 不同目标用按 `--target` 派生的默认仓即天然隔离。判别与处置见 [pitfalls/testing/mutants-shared-mirror.md](../../../memory-bank/pitfalls/testing/mutants-shared-mirror.md)。
15. 整包单轮可能 >60min, 且被截断后可续跑(`mutants.run` timeout 7200s) —— 撞超时不要从零重跑: mutmut 对未变函数保留既有 `exit_code`, 直接在容器里进镜像仓续跑会跳过已有结果、只补余量, 与整跑等价(配方见包 note)。注意续跑必须绕过 `mutants.run`(它每次都 `rm -rf mutants` 把续跑点删掉); 结果照旧落 `mutants/*.meta`, 之后 `mutants.report` 正常读。更稳的是先按模块切(见「派生计划」§5 停手点)。

1-8 条全部由 `.commands/mutants/` 包的脚本内建(它们是「看着正常但不生效」的写法), 正常路径不需要手工拼; 逐条取证与 14 条坑的完整表在报告 §10。

## 命令 (一律走 task id)

| task id | 干什么 | 什么时候用 |
|---|---|---|
| `commands run mutants.setup` | 建/刷新容器内镜像仓+装工具 | 首次, 或镜像落后时(其余命令会自动确保) |
| `commands run mutants.run -- <目标glob> <池文件...>` | 对某包/模块跑一轮 mutmut | 主力: 每轮审计 |
| `commands run mutants.report -- <目标glob>` | 把上一轮的存活/未覆盖变异导出成带 diff 的清单+按状态/按模块汇总 | 首轮跑完, 三分类之前(`mutmut results` 只有 id, 没有文件:行与变异内容) |
| `commands run mutants.verify -- --from-report <清单>` | 对候选逐条 apply → 跑全套件 → 还原, 记 KILLED/SURVIVED(判据=本次失败-基线失败的差集, 基线常红不影响) | S4 手工确认的机械化(整轮时间大头, 先缩小候选) |
| `commands run mutants.gremlins -- <目标文件> <池文件...>` | Windows 侧兜底/交叉验证 | 不想开容器、用第二工具在 Windows 侧核对数字 |
| `commands run mutants.status` | 看镜像状态+上一轮结果摘要 | 轮次之间回看 |

- 细节(`<args>` 形态/缺省池/退出码语义)用 `commands run show mutants.run` 取, 不要翻文档。
- 包内深读(为什么这么写/排障/结果怎么读)在 `.commands/mutants/references/` —— 按 `doc` 指针读, 别整读。
- 别为跑变异去动主仓库的 `pyproject.toml`/`.venv` —— 镜像与工具在容器侧独立, 主仓库环境不动(报告 §01 的沙箱纪律)。

## 一轮的标准步骤 (round protocol)

入场条件: 基线全绿(`commands run test.quick` 过)。不绿先修, 别跑变异。

1. 定目标与池 —— 一个包或一个模块; 池=直接相关的那几个测试文件(先核「覆盖函数面」, 见硬约束 9)。目标里必须有 mutmut 能变异的语句面(分支/默认值/字符串字面量/边界这些真实逻辑) —— 纯 Protocol/常量单点类模块会生成 0 变异, stats 阶段报「no test case for any mutant」提前收工, 看着像环境坏了(实例与处置见 `mutants.run` note)。开跑前 `mutants.status` 的注册表为空(`mutants/` 无 `.meta`)就是中招, 换目标, 不是修环境。
2. 跑一轮 —— `commands run mutants.run -- --target '<glob>' --pool <池...>`; 记下变异数/杀死率/耗时/工具版本/选择池。
3. 导出清单 —— `commands run mutants.report -- --target '<glob>'`; 拿到带 diff 的清单+按状态/按模块汇总。(别拿 `mutmut results` 的纯 id 清单去分类 —— 没有变异内容判不了真洞/等价。)
4. 三分类 —— 逐条判「真洞/等价变异/假存活」(见下节)。分类是人的动作, 不是工具输出。
5. 手工确认(S4) —— 两路, 按手上有什么选:
   - id 级(有 id 清单): `commands run mutants.verify -- --from-report <清单> [--only-status survived]`, 对每条候选在全套件下 apply → 跑 → 还原。这是量化与逐 id 归因的唯一判据; 先按硬约束 10 收窄。KILLED=假存活(全套件能杀, 只是池没选到); SURVIVED=真洞候选(夹着少量等价变异, 逐个判)。判据是与基线的差集(开跑先量一遍未变异套件的既有失败集合); `APPLY_FAIL`/`TIMEOUT`/`UNKNOWN` 是未判定, 不算 SURVIVED; 重跑同一命令会自动重试。
   - 形态级(只有形态、没给 id): 按硬约束 13 手搓同构变异跑定向池(见下节)。这一路不产出存活计数, 只回答「这个形态的守阵在不在/新补的守阵是不是空转」。
6. 处置 —— 真洞 → 各自入池(`test` 缺口/`bug`)或当场补断言(走正常测试流程, 补完 `commands run test.full -- --reason "变异修复后全量复核"`); 补的守阵必须红验(套上同构变异 → 目标用例变红 → 还原复绿, 源码零残留)。等价变异 → 记一笔「为什么等价」, 不追。假存活 → 记一笔「相关测试不在池里」, 必要时加进池下一轮复跑。
7. 复跑 —— 同一目标同一池再跑一轮(带新守阵时见硬约束 11), 看存活数是否下降(换池的数字不可比)。
8. 记录 —— 新建一条基线切片(字段见「记录口径 (每轮一条基线切片)」), 在任务档案追加一行轮次。
9. 更新常驻锚的覆盖进度表(必做, 不是可选) —— 改 issue §07「覆盖进度总表」里该包那一行: 上次测试日期/变异数/杀死率/轮次/状态/基线切片链接。规程见下节「覆盖进度总表(收尾必更)」。这步没做完, 一轮不算收尾。

## 三分类: 真洞 / 等价变异 / 假存活

| 类 | 判据 | 处置 |
|---|---|---|
| 真洞 | 全套件手工造同构变异 → 变红(测试存在但没进池=假存活)或不变红(真的没测试抓得住)且行为确实错了(真缺口) | 入池/补测 |
| 等价变异 | 变异后行为与原代码在所有输入上等价(如 `@dataclass(frozen=True)` → `False`、离散域上 `a <= b` 与 `a < b` 的某些形态) | 记一笔理由, 不追 |
| 假存活 | 相关测试不在选择池里 —— 换宽池就死了 | 记一笔; 需要时加进池复跑 |

存活数是「选择池」的函数 —— 实测同一 `utils.py` 只换池, 存活 97 → 70(−27%); 一个被判存活的变异, 拿全套件手工验证其实是被杀死的。这条不先立规矩就投产, 第一份存活清单会被当成缺口单, 人力全浪费在伪洞上。完整判据见坑档 [mutation-pool-artifact.md](../../../memory-bank/pitfalls/testing/mutation-pool-artifact.md)。

推论: 假存活率也是池宽的函数, 池宽时 `mutants.verify` 帮不上忙 —— 池宽到覆盖整包时, S4 抽验全是 SURVIVED、零假存活(池内测试碰过几乎所有函数, 没有「池外能杀」的候选可捞); 池窄时同一动作捞到大量假存活。池宽时别指望 `mutants.verify` 缩小候选(它只会把候选原样确认一遍), 工作量落在读 diff 判真洞 vs 等价(机器给不了); 池窄时它才是「捞假存活」的利器。判据是「池内测试有没有碰过这个函数」(实测见包内 why.md)。

为什么机器提名+手工确认: 手工红验回答「我刚写的守阵是不是空转」(与行为同构, 是收尾动作); 机器变异回答「哪些地方我从没想过要写守阵」—— 后者人做不了(没人会去改自己没动过的那几万行)。两者是分工, 不是替换。

等价变异里最容易误判成真洞的一类: 派生值恰好等于字段默认 —— 「默认值换成 None」「删掉整个关键字实参」这类变异, 若被删的派生值与 dataclass 字段默认同值, 则在任何输入上都看不出差别, 变异是等价的, 但看起来像「删了还活着」。判等价之前先问一句: 我造的输入真能把「派生值」和「字段默认」区分开吗; 区分不开就先造能区分的输入(合成非默认档案/「键在」与「键缺」两种配置各来一份), 再下结论。

## 形态级手搓复验(无 id 时的第二条路)

什么时候用: 候选是「形态」而不是 id —— 真洞 issue 只写了「默认值换成 None」「实参被删」这类描述; 或者要验的变异工具根本不会生成(见下)。此时 `mutants.verify` 无从下手。

做法(一份临时脚本, 落 `tmp-analysis/`, 已 gitignore; 入池前删或不提交都行):

1. 按形态列出若干条同构变异, 每条一个精确锚点 —— 替换型或删除型(删掉整行)。
2. 逐条: `read_bytes` → 替换/删行 → 跑定向池(就那几个相关测试文件, 不是全套件) → 原字节回写还原。
3. 同一份脚本跑两遍: 补测前=形态复验(存活几条 → 缺口在不在, 顺带发现「已被既有守阵杀死」的过期条目); 补测后=红验(必须全红, 否则守阵空转)。

成本: ≈3s/条(定向池) vs `mutants.verify` ≈15s/条(全套件), 且复验+红验两轮共用同一份脚本。

另一种用途(工具做不到的): mutmut 只在现有代码上做变换, 造不出「能让差别显形的输入」—— 派生值==字段默认时, 现存代码上的那条删除是等价变异, mutmut 里根本没有可用条目; 手搓可以自己造变异+自己造输入(合成档案/反向对照配置), 把「守阵真的看得见篡改」验出来。

边界(别越界):

- 手搓变异不是 mutmut 的编号, 不能拿它的条数报「存活数/杀死率」, 也不与复跑的新杀条目逐 id 对应 —— 量化仍然只认 `mutants.run` 同目标同池复跑。切片里要如实写「手搓 N 条用于形态复验与红验, 量化数字来自 mutmut 复跑」。
- 锚点纪律(否则「看着在验、其实没验到」): 锚点 `count != 1` 必须报错停手(报 `ANCHOR-MISS` 而不是假绿); 字节层比对时锚点要 `.encode()`(拿 str 锚点比 bytes 行恒不相等); 单行锚点在同文件里出现在两个函数就带上相邻行; 缩进用 `" " * N` 拼, 不手抄。四种失配形态与处置见 [pitfalls/testing/redverify-anchor-lineendings.md](../../../memory-bank/pitfalls/testing/redverify-anchor-lineendings.md)。

## 记录口径 (每轮一条基线切片)

命名与体例照 [testing/baseline.md](../../../memory-bank/testing/baseline.md): `testing/baselines/YY-MM-DD-HHMM-mutants-<包>.md`。必填字段(缺了跨轮不可比):

- 目标(glob) · 选择池(逐个文件) · 变异总数 · 杀死/存活/`no tests`/超时 计数 · 杀死率
- 耗时(墙时+CPU) · 工具名+版本 · `--max-children` · 机器(容器 vCPU/内存形态)
- 首轮与复跑各一行(复跑要写「同目标同池+补测」并给存活数增减; 有新增存活要单独点出)
- 手工确认后的真洞数+指向各自 issue 的链接 · S4 覆盖了多少条/其中假存活多少
- 切片自带一行 `**Refs:** <任务档案路径>`(认领链反向声明)

`no tests`(没有任何测试覆盖)与 `survived`(有覆盖但没杀掉)是两类, 分开记 —— 两个工具的分母不同, 分数只能各自纵向比, 别横向混。

三条记录纪律(前两条是机械守卫, 会判红; 第三条靠执行时守):

- 切片之外不手抄 `N passed` —— 回写守卫(判据族 B)只允许测试数字出现在 `testing/baselines/` 切片里; 任务档案/active-context/主题文档一律写「见 `kb.baseline`」或指向切片, 否则 `test.quick` 判红。
- 新建的 issue 要填 `doc-refs` —— 被任务档案的 `Refs` 列出时必须反向声明认领方路径, 否则 `kb.check` 报「认领链单向」。
- 轮次号先看远端再取 —— 轮次记在共享档案里, 多 clone 并行时两个会话可能各挑同一个号; 开工前 `git fetch` 看远端档案已到哪一轮, 合流 rebase 时后到者重编号。

## 覆盖进度总表(收尾必更)

常驻排期锚 issue `memory-bank/issues/<stamp>-test-mutation-audit-standing.html` 的 §07 覆盖进度总表是「覆盖到哪几个包了」的唯一事实源 —— 该表一行一个包/模块, 列为: 包/模块(目标名) · 上次测试日期(`YYYY-MM-DD`) · 变异数(该轮实测总数, 复跑不叠加取当轮) · 杀死率(首轮 → 复跑, 无复跑则单值) · 编号/轮次(任务档案里的轮次号) · 状态(三档: `待做`/`已做(余量在池)`/`已做(已清)`) · 基线切片/计划/任务档案链接(切片取最近一次)。

更新时机(硬约束 12): 每次变异测试实施完成后 —— 即某包跑完一轮(`mutants.run`)并产出基线切片 —— 必须同步更新该表再走收尾回写: 该包那一行的日期/变异数/杀死率/轮次/状态/切片链接; 状态从 `待做` 变 `已做` 同步改; 新开一个包前先插一行(状态 `待做`), 跑完再填数字 —— 不允许出现「只有数字没有切片」的行。

为什么不违反「issue 不记流水」: 这张表只放汇总刻度+指针(一行一个包), 轮次明细仍在基线切片与任务档案里, 不是再记一遍流水。

口径自查(收尾时对着看, 与 `kb.check`/回写守卫并行的自律项): 表中每个「已做」行都有基线切片链接 · 日期与切片一致 · 变异数/杀死率与切片逐位一致 · 无一包只填数字不挂链接; 表里不放 `N passed`(手抄会被回写守卫判红)。

派生计划执行到 S8(更新常驻锚)时, 本节是验收项之一(见「派生计划」§4 验收)。

## 派生「针对 X 的分步执行计划」

用户说「根据变异测试指导写一份针对 <X> 的分步执行计划」(X 如 `config`)时, 按本节骨架写。产出走 `commands run kb.new plan` 命令化创建, 放 `memory-bank/plans/<stamp>-plan-<topic>.html`(单文件 HTML, dark 主题; 视觉/骨架规格单点在 memory-bank skill `templates/`, 不走 delivery-artifact)。骨架(每一节都必须落到 X 上, 不许留泛泛的模板话):

1. 范围与目标 —— `src/auto_qb/<X>/`(glob 写全); 目标函数/类清单(按「判据密度 × 出错代价」排); 为什么先它: 引报告 §11 的对象优先级或 §09 的实测刻度(分数最低的先补); 显式排除不在范围内的文件/行为。
2. 测算基数(用报告实测密度与单价外推, 别拍脑袋) —— 变异数 ≈ 行数 × 1.0, 单轮时长用报告 §08/§09 的实测单价外推。口径按目标 glob 命中的全行算, 别自作聪明剔除「纯数据声明」行(config 首轮精化后估算反被实测反超 26%); 估算只用于排期, 首轮一律以实测为准并原样记进切片。墙时别用单价外推 —— mutmut 按「估计快的先跑」, 长尾极不均匀: 大包排期按「每 1,000 变异 ≥12min」并留 2x 余量, 并在计划里写明「单轮 >60min 就按模块切」(见 §5 停手点)。池: 列出 X 的直接测试文件, 说明为何不用全 `tests/`, 并核「池是否覆盖目标包的函数面」(见硬约束 9)。
3. 执行步骤(每步一条 `commands run <task>`, 不写裸命令): S1 环境 `mutants.setup`; S2 首轮 `mutants.run -- <X glob> <池...>`; S3 导出+三分类 `mutants.report` 拿带 diff 的清单 → 分类表(真洞/等价/假存活); S4 手工确认 `mutants.verify -- --from-report <清单>`(全套件 apply → 跑 → 还原), 先按硬约束 10 收窄候选, 候选若只有形态没给 id 改走硬约束 13(形态级手搓复验, 不进存活计数); S5 补测: 对确认的真洞加断言(正常测试流程+红验), 守阵要给「键在/键缺」两种输入(反向对照), 补完 `test.full`; S6 复跑: 同目标同池(带新守阵时 `--no-refresh`+先 cp 测试进镜像); S7 记录: 基线切片+真洞各自入池(issue 记得填 `doc-refs`); S8 更新常驻锚: 改 §07 覆盖进度总表该包那一行。
4. 验收(可判定): 每轮基线切片字段齐(见「记录口径」); 真洞全部已入池或已补测; 复跑存活数 ≤ 首轮(同池); 常驻锚 §07 覆盖进度总表已同步该包行(硬约束 12) —— 日期/变异数/杀死率与切片逐位一致且挂了切片链接。
5. 风险与停手点: 基线不绿 → 停, 先修; 容器僵死/无响应 → `docker restart auto-qb-testbed` 后降 `--max-children` 重来(镜像仓在容器可写层, restart 保留; 池越宽内存越紧 → 回定向池); 单轮墙时超 60min(撞 `mutants.run` 的 7200s timeout)或内存吃紧 → 按模块再切(先跑最大单模块, 再逐模块), 别硬撑整包, 已跑一半的可用 mutmut 续跑补齐(硬约束 15); 同目标有并行会话在跑变异 → `--mirror` 各占一份+降 `--children`(硬约束 14), 不同目标各用默认镜像仓即可。

计划的边界: 计划只写「怎么修/为什么这么修」, 不在计划里实施。执行时按 [memory-bank skill](../memory-bank/SKILL.md) 立任务档案, 轮次进档案。

## 坑

- 全部 14 条实测坑与处置在报告 §10(镜像/池/隔离/配置键名/`mutants/` 补料 227MB/WSL 无 `python`/8 核 …)。
- 方法论坑(窄池假存活)单点在 [pitfalls/testing/mutation-pool-artifact.md](../../../memory-bank/pitfalls/testing/mutation-pool-artifact.md)。
- 静态守阵盲区(变异测试补不了文本层守阵的缺陷, 两者各管一层)在 [pitfalls/testing/static-guard-mutation.md](../../../memory-bank/pitfalls/testing/static-guard-mutation.md)。
- 结果怎么读/状态存在哪(`mutmut results` 只有 id; 状态在 `mutants/<路径>.meta`, `mutmut-cache.db` 是 0 字节的幌子)在包内 [references/why.md](../../../.commands/mutants/references/why.md) —— 排障时才读。
- 手搓复验脚本的锚点失配 —— 共同后果是变异压根没生效却被判「存活」, 与「守阵真的挡不住」在输出上无法区分; 唯一兜底是「`count != 1` 就报 `ANCHOR-MISS` 停手」。见 [pitfalls/testing/redverify-anchor-lineendings.md](../../../memory-bank/pitfalls/testing/redverify-anchor-lineendings.md)。
- 壳层 `$PWD`/`$()` 失真 —— 容器形态不适用(`mutants.*` 全走 `docker exec`, 无该坑); 历史留痕(WSL 形态)见 [pitfalls/testing/mutants-wsl-shell.md](../../../memory-bank/pitfalls/testing/mutants-wsl-shell.md)。
- 并行共用镜像会被对方冲毁 —— 不同 target 用默认镜像仓即天然隔离; 判别与处置见 [pitfalls/testing/mutants-shared-mirror.md](../../../memory-bank/pitfalls/testing/mutants-shared-mirror.md)(硬约束 14)。
- S4 手工通道别直 apply 伪 hunk —— dump 的 `@@` 行号会漂移, 直接拿伪 hunk 打 patch 可能空读却 rc=0 假成功; 做法=定位唯一匹配行后整文件 post-image cp, 以 post-image 复跑为准。见包内 references/why.md 的「S4 手工通道」。
