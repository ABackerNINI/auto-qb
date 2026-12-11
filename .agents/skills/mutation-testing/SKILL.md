---
name: mutation-testing
description: '变异测试定期审计的指导与流程: 按包/按模块在 Docker testbed 容器里跑 mutmut(Windows 侧兜底 pytest-gremlins), 用「机器提名 + 手工确认」把存活变异分成本洞 / 等价变异 / 假存活, 真洞入池、每轮记一条基线切片。USE FOR: 用户说「跑变异测试」「变异测试审计」「看看测试够不够硬」「补测试的薄弱面」时; 用户说「根据变异测试指导写一份针对 X 的分步执行计划」(X 是包名/模块/领域, 如 config)时 —— 按本 skill 的「派生计划」节写; 要给某个包做测试强度审计时。真洞 issue 只给了「变异形态」没给 id(形态级手搓复验)时; DO NOT USE FOR: 常规测试缺口盘点(走 test-gap-audit skill)、单纯加用例、把变异分数挂进提交闸门、前端(JS)变异测试(结构前提不具备, 见报告 §12)。'
user-invocable: true
---

# 变异测试定期审计

把「测试够不够硬」从直觉变成可测量的审计: 机器批量提名「活着的变异」, 人手工确认真洞。

- 证据与全部实测数字在报告 [26-10-08-0231-report-mutation-testing-feasibility.html](../../../memory-bank/reports/26-10-08-0231-report-mutation-testing-feasibility.html) —— 本 skill 只留「怎么做」, 框架比对/成本模型/实测表引报告不复述; 取舍理由与低频细节在 `references/PORTING.md`。
- 命令一律走 `.commands/mutants/` 包的 task id, 本 skill 不抄命令本体(手抄被 `commands run doc.drift` 判红)。
- 本 skill 是排期锚(常驻 issue)与执行之间的那层「怎么做」; 「要不要做/什么时候做」在 issue 侧, 「做到哪了」在任务档案侧。
- 环境: mutmut 主力面=Docker testbed 常驻容器 `auto-qb-testbed`, 镜像仓落容器内 `/root/auto-qb-tests/mutation/<pkg>`(默认按 `--target` 派生, 每目标一份); 旧 WSL 形态已退役, 历史留痕见「排障指针」。

## 前提: 四工位分工与关键取舍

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

关键取舍(照报告结论执行, 不重开): 只做定期审计; mutmut(容器)主力 + pytest-gremlins(Windows)兜底; 不进提交闸门; 按包跑、不一把全项目(硬约束 1); 前端(JS)不做; 目标不是「分数涨」, 是「包内不再有不知道为什么活着的变异」(等价变异杀不掉是数学事实)。理由与实测数字见 `references/PORTING.md`「设计取舍与实测依据」。

## 硬约束 (缺一条就会白跑、假绿或挤兑容器内存)

1. 按包/按模块切目标, 永不一把跑全 `src` —— 全量挤兑容器 VM 的共享内存(12G, 与宿主全部容器、并行全量 pytest 共用); 僵死救回=`docker restart auto-qb-testbed`(镜像仓在容器可写层, restart 保留; 重建容器才丢, 丢了 `mutants.step -- setup` 可重建)。
2. 选择池必须是「定向的几个测试文件」, 别用全 `tests/` —— 宽池的代价落在内存, 不在结论上(报告 §07 对照五)。
3. `process_isolation = "forkserver"` —— 默认 `fork` 会让注册表类守阵假红(同一份镜像树手跑却是绿的, 极难归因)。
4. 文本层守阵必须 `--deselect` —— mutmut 把变异体写进同一份文件, 「读源码文本做断言」的守阵在基线就红, 整轮直接中断(结构性劣势, gremlins 没有)。当前清单=包 `set_conf.py` 的 `DEFAULT_DESELECT`, 新增/改名文本层守阵时同步核这张表, 漂移由包内 `test_mutants.py` 的 `DeselectTableTest` 兜底(文件或函数改名即判红); flaky 用例另表 `FLAKY_DESELECT`, run 与 verify 都自动 deselect。
5. 必带 `-n 0 --no-cov` —— 抵消 `pyproject [tool.pytest.ini_options]` 的 addopts `-n 8` 与覆盖率闸; 否则报错/零变异/子集跑必不达标。
6. `--max-children` 别拉满 —— 容器 8 vCPU 配额(nproc=8), 默认取 `os.cpu_count()` 会打挂; 包级轮用默认 3(4路并发峰值曾 OOM)。
7. 基线不绿不开跑 —— 工具会直接跳过(实测 `skipping mutation testing because N baseline test(s) failed`); 先修基线。
8. 镜像别放慢盘 —— 容器形态天然满足: 根 fs=overlayfs, 无宿主盘挂载, `git clone` 容器内直连 Gitee, 无 IO 陷阱(WSL 时代 `/mnt/*` 9p 禁令已随形态退役, 留痕见包内 why.md 排障表)。

9-15 是流程约束(脚本没法内建, 靠执行时守):

9. 池要覆盖被测包的「函数面」—— 池窄到只剩几个文件时, 被测包里没有被池碰过的函数会整片落进 `no tests`, 那批变异连三分类都做不了; 定池时先核「目标包的公开函数有没有对应的池内用例」, 缺的先补进池再跑。
10. S4 的规模要主动收窄 —— 逐条跑全套件是整轮时间大头(~15s/条); 别对「全部存活」无差别开跑: 先用 `mutants.step -- report` 的汇总挑优先文件(判据密度×出错代价高的档), 或按变异形态(`continue→break`/边界/`and-or`/语句删除)筛, 再 `mutants.step -- verify`。基线不必全绿 —— `verify` 自带一遍基线, 判据是差集; 但基线越红判据越弱, 真要做量化结论先把平台失败修绿。
11. 复跑要带「新守阵」时用 `--no-refresh` —— `mutants.step -- run` 默认会 `git checkout -f` 把镜像刷成 develop, 未提交的测试改动会被冲掉; 补测后的复跑先把新测试 `cp` 进镜像 `tests/`, 再 `--no-refresh`。S4 要的是 develop 的全套件, 用默认(刷新)即可。
12. 每轮实施完成后同步更新常驻锚 §07 覆盖进度总表 —— 跑完一轮(出基线切片)就改该包那一行(日期/变异数/杀死率/轮次/状态/切片链接), 新包先插行; 不更视为该轮未收尾。规程见「记录与收尾」的「覆盖进度总表(收尾必更)」。
13. 手上只有「变异形态」没有 id 时, 走形态级手搓复验, 别硬凑 `mutants.step -- verify` —— 真洞 issue 常只写形态给不出 id, 而 `mutants.step -- verify` 是按 id 工作的。做法见「形态级手搓复验(无 id 时的第二条路)」节。
14. 并行会话别共用同一份镜像仓 —— 容器是全宿主共享的, 同 target 的并行会话仍互冲: `mutants.step -- run` 每次都 `rm -rf mutants`, 并行会话一开跑就把你正在跑的 `mutants/<pkg>/*.meta` 一起删掉。同目标并行用 `--mirror <容器内绝对路径>` 各占一份(`report`/`verify` 带同一个 `--mirror`), 并存时把 `--children` 降到 2(对方 3); 不同目标用按 `--target` 派生的默认仓即天然隔离。判别与处置见 `kb.pit show mutants-shared-mirror`。
15. 整包单轮可能 >60min, 且被截断后可续跑(`mutants.step -- run` timeout 7200s) —— 撞超时不要从零重跑: mutmut 对未变函数保留既有 `exit_code`, 直接在容器里进镜像仓续跑会跳过已有结果、只补余量, 与整跑等价(配方见包 note)。注意续跑必须绕过 `mutants.step -- run`(它每次都 `rm -rf mutants` 把续跑点删掉); 结果照旧落 `mutants/*.meta`, 之后 `mutants.step -- report` 正常读。更稳的是先按模块切(见「派生计划」§5 停手点)。

1-8 条由 `.commands/mutants/` 包的脚本内建(「看着正常但不生效」的写法), 正常路径不需手工拼; 逐条取证与 14 条坑的完整表在报告 §10。

## 命令 (一律走 task id)

| task id | 干什么 | 什么时候用 |
|---|---|---|
| `commands run mutants.step -- setup` | 建/刷新容器内镜像仓+装工具 | 首次, 或镜像落后时(其余命令会自动确保) |
| `commands run mutants.step -- run <目标glob> <池文件...>` | 对某包/模块跑一轮 mutmut | 主力: 每轮审计 |
| `commands run mutants.step -- report <目标glob>` | 把上一轮的存活/未覆盖变异导出成带 diff 的清单+按状态/按模块汇总 | 首轮跑完, 三分类之前(`mutmut results` 只有 id, 没有文件:行与变异内容) |
| `commands run mutants.step -- verify --from-report <清单>` | 对候选逐条 apply → 跑全套件 → 还原, 记 KILLED/SURVIVED(判据=本次失败-基线失败的差集, 基线常红不影响) | S4 手工确认的机械化(整轮时间大头, 先缩小候选) |
| `commands run mutants.step -- gremlins <目标文件> <池文件...>` | Windows 侧兜底/交叉验证 | 不想开容器、用第二工具在 Windows 侧核对数字 |
| `commands run mutants.step -- status` | 看镜像状态+上一轮结果摘要 | 轮次之间回看 |

- 细节(`<args>` 形态/缺省池/退出码语义)用 `commands show mutants.step` 取, 不要翻文档。
- 包内深读(为什么这么写/排障/结果怎么读)在 `.commands/mutants/references/` —— 按 `doc` 指针读, 勿整读。
- 别为跑变异去动主仓库的 `pyproject.toml`/`.venv` —— 镜像与工具在容器侧独立, 主仓库环境不动(报告 §01 沙箱纪律)。

## 一轮的标准步骤 (round protocol)

入场条件: 基线全绿(`commands run test.quick` 过), 不绿先修别跑变异。

1. 定目标与池 —— 一个包或一个模块; 池=直接相关的那几个测试文件(先核「覆盖函数面」, 见硬约束 9)。目标必须含 mutmut 可变异的语句面(分支/默认值/字符串字面量/边界); 纯 Protocol/常量单点类模块生成 0 变异、stats 报「no test case for any mutant」提前收工, 看着像环境坏了(实例见 `mutants.step -- run` note)。开跑前 `mutants.step -- status` 注册表为空(`mutants/` 无 `.meta`)即中招, 换目标不是修环境。
2. 跑一轮 —— `commands run mutants.step -- run --target '<glob>' --pool <池...>`; 记下变异数/杀死率/耗时/工具版本/选择池。
3. 导出清单 —— `commands run mutants.step -- report --target '<glob>'`; 拿到带 diff 的清单+按状态/按模块汇总。(别拿 `mutmut results` 的纯 id 清单去分类 —— 没有变异内容判不了真洞/等价。)
4. 三分类 —— 逐条判「真洞/等价变异/假存活」(见下节)。分类是人的动作, 非工具输出。
5. 手工确认(S4) —— 两路, 按手上有什么选:
   - id 级(有 id 清单): `commands run mutants.step -- verify --from-report <清单> [--only-status survived]`, 对每条候选在全套件下 apply → 跑 → 还原。量化与逐 id 归因的唯一判据; 先按硬约束 10 收窄。KILLED=假存活(池没选到而已); SURVIVED=真洞候选(夹少量等价, 逐个判)。判据=与基线差集(开跑先量未变异套件的既有失败集合); `APPLY_FAIL`/`TIMEOUT`/`UNKNOWN` 是未判定, 不算 SURVIVED; 重跑自动重试。
   - 形态级(只有形态、没给 id): 按硬约束 13 手搓同构变异跑定向池(见「形态级手搓复验」)。这一路不产出存活计数, 只回答「这个形态的守阵在不在/新补的守阵是不是空转」。
6. 处置 —— 真洞 → 各自入池(`test` 缺口/`bug`)或当场补断言(正常测试流程, 补完 `commands run test.full -- --reason "变异修复后全量复核"`); 补的守阵必须红验(套同构变异 → 用例变红 → 还原复绿, 源码零残留)。等价变异记「为什么等价」不追; 假存活记「相关测试不在池里」, 必要时加池下轮复跑。
7. 复跑 —— 同一目标同一池再跑一轮(带新守阵时见硬约束 11), 看存活数是否下降(换池的数字不可比)。
8. 记录 —— 新建一条基线切片(字段见「记录与收尾」的「记录口径」), 在任务档案追加一行轮次。
9. 更新常驻锚的覆盖进度表(必做) —— 改 issue §07 该包那一行: 日期/变异数/杀死率/轮次/状态/切片链接; 规程见「记录与收尾」的「覆盖进度总表(收尾必更)」。没做完一轮不算收尾。

## 三分类: 真洞 / 等价变异 / 假存活

| 类 | 判据 | 处置 |
|---|---|---|
| 真洞 | 全套件手工造同构变异 → 变红(测试存在但没进池=假存活)或不变红(真的没测试抓得住)且行为确实错了(真缺口) | 入池/补测 |
| 等价变异 | 变异后行为与原代码在所有输入上等价(如 `@dataclass(frozen=True)` → `False`、离散域上 `a <= b` 与 `a < b` 的某些形态) | 记一笔理由, 不追 |
| 假存活 | 相关测试不在选择池里 —— 换宽池就死了 | 记一笔; 需要时加进池复跑 |

存活数是「选择池」的函数 —— 换池前后数字不可比; 一个被判存活的变异, 必须拿全套件手工复验再定真洞/假存活, 否则第一份存活清单会被当成缺口单, 人力全浪费在伪洞上(实测与池宽推论见 `kb.pit show mutation-pool-artifact` 及 `references/PORTING.md`「三分类判据补遗」)。

等价变异里最易误判成真洞的一类: 派生值恰好等于字段默认时, 任何输入都看不出差别, 看着像「删了还活着」其实等价 —— 判等价前先确认自己造的输入能把派生值与字段默认区分开, 区分不开先造能区分的输入再下结论(展开见 `references/PORTING.md`「三分类判据补遗」)。

## 记录与收尾

### 记录口径 (每轮一条基线切片)

命名与体例照 [testing/baseline.md](../../../memory-bank/testing/baseline.md): `testing/baselines/YY-MM-DD-HHMM-mutants-<包>.md`。必填字段(缺了跨轮不可比):

- 目标(glob) · 选择池(逐个文件) · 变异总数 · 杀死/存活/`no tests`/超时 计数 · 杀死率
- 耗时(墙时+CPU) · 工具名+版本 · `--max-children` · 机器(容器 vCPU/内存形态)
- 首轮与复跑各一行(复跑要写「同目标同池+补测」并给存活数增减; 有新增存活要单独点出)
- 手工确认后的真洞数+指向各自 issue 的链接 · S4 覆盖了多少条/其中假存活多少
- 切片自带一行 `**Refs:** <任务档案路径>`(认领链反向声明)

`no tests`(无覆盖)与 `survived`(有覆盖但没杀掉)分开记 —— 两工具分母不同, 分数只各自纵向比, 别横向混。

三条记录纪律(前两条是机械守卫, 会判红; 第三条靠执行时守):

- 切片之外不手抄 `N passed` —— 回写守卫(判据族 B)只允许测试数字出现在 `testing/baselines/` 切片; 任务档案/active-context/主题文档一律写「见 `kb.baseline`」或指向切片, 否则 `test.quick` 判红。
- 新建的 issue 要填 `doc-refs` —— 被任务档案 `Refs` 列出时必须反向声明认领方路径, 否则 `kb.check` 报「认领链单向」。
- 轮次号先看远端再取 —— 轮次记在共享档案, 多 clone 并行时两个会话可能各挑同一个号; 开工前 `git fetch` 看远端到哪一轮, rebase 合流时后到者重编号。

### 覆盖进度总表(收尾必更)

常驻排期锚 issue `memory-bank/issues/<stamp>-test-mutation-audit-standing.html` 的 §07 覆盖进度总表是「覆盖到哪几个包了」的唯一事实源 —— 一行一个包/模块, 列为: 包/模块(目标名) · 上次测试日期(`YYYY-MM-DD`) · 变异数(该轮实测, 复跑不叠加) · 杀死率(首轮 → 复跑, 无复跑则单值) · 编号/轮次(档案轮次号) · 状态(三档: `待做`/`已做(余量在池)`/`已做(已清)`) · 基线切片/计划/任务档案链接(切片取最近)。

更新时机(硬约束 12): 某包跑完一轮(`mutants.step -- run`)并产出基线切片后, 必须同步更新该表再走收尾回写: 该行的日期/变异数/杀死率/轮次/状态/切片链接; 状态 `待做` 变 `已做` 同步改; 新包先插行(状态 `待做`)跑完再填 —— 不允许「只有数字没有切片」的行。

这张表只放汇总刻度+指针(一行一个包), 轮次明细仍在切片与档案里, 不违反「issue 不记流水」。口径自查(收尾自律项, 与 `kb.check`/回写守卫并行): 每个「已做」行都有基线切片链接 · 日期与切片一致 · 变异数/杀死率与切片逐位一致 · 无一包只填数字不挂链接; 表里不放 `N passed`(手抄会被回写守卫判红)。

派生计划执行到 S8(更新常驻锚)时, 本节是验收项之一(见「派生计划」§4 验收)。

## 派生「针对 X 的分步执行计划」

用户说「根据变异测试指导写一份针对 <X> 的分步执行计划」(X 如 `config`)时, 按本节骨架写。产出走 `commands run kb.new plan` 命令化创建, 放 `memory-bank/plans/<stamp>-plan-<topic>.html`(单文件 HTML, dark 主题; 视觉/骨架规格单点在 memory-bank skill `templates/`, 不走 delivery-artifact)。骨架(每一节都必须落到 X 上, 不许留泛泛的模板话):

1. 范围与目标 —— `src/auto_qb/<X>/`(glob 写全); 目标函数/类清单(按「判据密度 × 出错代价」排, 引报告 §11 优先级或 §09 刻度); 显式排除范围外的文件/行为。
2. 测算基数 —— 变异数 ≈ 行数 × 1.0, 单轮时长用报告 §08/§09 实测单价外推; 估算只用于排期, 首轮一律以实测为准并原样记进切片。墙时别用单价外推(mutmut 长尾极不均匀): 大包按「每 1,000 变异 ≥12min」并留 2x 余量, 写明「单轮 >60min 就按模块切」(见 §5); 口径细节(别剔除纯数据声明行、长尾依据)见 `references/PORTING.md`「测算基数补遗」。池: 列出 X 的直接测试文件, 说明为何不用全 `tests/`, 并核「池是否覆盖目标包的函数面」(见硬约束 9)。
3. 执行步骤(每步一条 `commands run <task>`, 不写裸命令): S1 环境 `mutants.step -- setup`; S2 首轮 `mutants.step -- run <X glob> <池...>`; S3 导出+三分类 `mutants.step -- report` 拿带 diff 的清单 → 分类表(真洞/等价/假存活); S4 手工确认 `mutants.step -- verify --from-report <清单>`(全套件 apply → 跑 → 还原), 先按硬约束 10 收窄候选, 候选若只有形态没给 id 改走硬约束 13(形态级手搓复验, 不进存活计数); S5 补测: 对确认的真洞加断言(正常测试流程+红验), 守阵要给「键在/键缺」两种输入(反向对照), 补完 `test.full`; S6 复跑: 同目标同池(带新守阵时 `--no-refresh`+先 cp 测试进镜像); S7 记录: 基线切片+真洞各自入池(issue 记得填 `doc-refs`); S8 更新常驻锚: 改 §07 覆盖进度总表该包那一行。
4. 验收(可判定): 每轮基线切片字段齐(见「记录口径」); 真洞全部已入池或已补测; 复跑存活数 ≤ 首轮(同池); 常驻锚 §07 覆盖进度总表已同步该包行(硬约束 12) —— 日期/变异数/杀死率与切片逐位一致且挂了切片链接。
5. 风险与停手点: 基线不绿 → 停, 先修; 容器僵死/无响应 → `docker restart auto-qb-testbed` 后降 `--max-children` 重来(镜像仓在容器可写层, restart 保留; 池越宽内存越紧 → 回定向池); 单轮墙时超 60min(撞 `mutants.step -- run` 的 7200s timeout)或内存吃紧 → 按模块再切(先跑最大单模块, 再逐模块), 别硬撑整包, 已跑一半的可用 mutmut 续跑补齐(硬约束 15); 同目标有并行会话在跑变异 → `--mirror` 各占一份+降 `--children`(硬约束 14), 不同目标各用默认镜像仓即可。

计划的边界: 计划只写「怎么修/为什么这么修」, 不实施。执行时按 [memory-bank skill](../memory-bank/SKILL.md) 立任务档案, 轮次进档案。

## 形态级手搓复验(无 id 时的第二条路)

什么时候用: 候选是「形态」不是 id(真洞 issue 只写「默认值换成 None」「实参被删」这类描述), 或要验的变异工具根本不会生成 —— 此时 `mutants.step -- verify` 无从下手。

做法(一份临时脚本落 `tmp-analysis/`, 已 gitignore; 入池前删或不提交):

1. 按形态列出若干条同构变异, 每条一个精确锚点 —— 替换型或删除型(删掉整行)。
2. 逐条: `read_bytes` → 替换/删行 → 跑定向池(就那几个相关测试文件, 不是全套件) → 原字节回写还原。
3. 同一份脚本跑两遍: 补测前=形态复验(存活几条 → 缺口在不在, 顺带发现「已被既有守阵杀死」的过期条目); 补测后=红验(必须全红, 否则守阵空转)。

边界(别越界):

- 手搓变异不是 mutmut 编号, 不能拿它报「存活数/杀死率」, 不与复跑新杀条目逐 id 对应 —— 量化只认 `mutants.step -- run` 同目标同池复跑; 切片注明「手搓 N 条用于形态复验/红验, 量化数字来自 mutmut 复跑」。
- 锚点纪律(否则「看着在验、其实没验到」): 锚点 `count != 1` 必须报错停手(报 `ANCHOR-MISS` 而不是假绿); 字节层比对时锚点要 `.encode()`(拿 str 锚点比 bytes 行恒不相等); 单行锚点在同文件里出现在两个函数就带上相邻行; 缩进用 `" " * N` 拼, 不手抄。四种失配形态与处置见 `kb.pit show redverify-anchor-lineendings-global-traffic-monitor-s3`。

## 排障指针

低频排障细节(14 条实测坑、窄池假存活、静态守阵盲区、结果怎么读、WSL 壳层失真、并行镜像互冲、S4 伪 hunk)全部外迁到 `references/PORTING.md`「排障指针全集」及相关小节; 权威在报告 §10 / `kb.pit` / `.commands/mutants/references/why.md`, 按 `doc` 指针读, 别整读。
