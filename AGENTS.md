# AGENTS.md

所有AI编码代理的统一入口。完整知识库在`memory-bank/`——本文件只放路由与硬约束;不要凭印象答项目问题,按路由深入再动代码。
本文件有8000字符硬上限(超出部分被IDE注入静默截断);自限预算5100,改完用`doc.caps`自查。

## 知识库路由(本文件粗路由,细路由单点在`memory-bank/README.md`)

按任务读哪份文档的细则在`memory-bank/README.md`细路由表。检索纪律依次:`kb.active`、`kb.find`、README路由。

## 命令

想跑测试/格式化/提交/推送/包内脚本,第一步是找task id,不是拼裸命令(裸跑丢包内单点的环境陷阱);task id经引擎跑:`commands run <id>`,写法/全量清单(`list`/`list --all`/`show`)/收录协议见commands skill(`.agents/skills/commands/SKILL.md`),映射在`.commands/`各包`config.toml`。开工第一步sync、收尾test.full、提交ship.commit都是task id。收尾默认 full, quick 仅迭代; 判定表见 testing/run.md。

- Linux测试三面(pytest/e2e/变异)统一跑Docker常驻容器`auto-qb-testbed`(docker exec):容器不在跑先`test.linux-env`,别手拼docker;docker面累积先`test.linux-clean`演练再`--yes`;配方见`kb.pit show patching-windows-linux-ci-linux-ci-4`。
- 所有测试面一律非沙箱 shell 跑(test.full/quick/fix/one/perf/e2e/linux):沙箱内全量跑不完,判据见 testing/run.md「所有测试命令必须走非沙箱 shell」。
- 测试TMPDIR由`tests/unit/_tmp_bootstrap.py`自举探测,外部TMPDIR无自举标记→`[WARN]`忽略并接管(不再rc=4),别手工加前缀;换根改`TMP_ROOT_CANDIDATES`;判据见`kb.pit show tmpdir`。
- 新增测试必须同步该文件头部docstring的「测试计划」清单。

## 会话协议

完整规程(会话开始/收尾DoD/立档阈值4条/任务档案模板)见memory-bank skill(`.agents/skills/memory-bank/SKILL.md`);机械守卫`tests/unit/test_memory_bank_*.py`(四分)。

- 开始:①先同步(硬性,问答/只读轮次也必须)——`my-commit-flow.sync`,结果行`已同步 <hash>`贴进回复,失败照失败行处置重跑;禁止在落后分支上工作。只读评审子代理豁免,可写子代理不豁免。②`kb.active`看滚动状态。
- 建件与改版:一律命令化(`kb.new`/`kb.status`/`kb.bump`/`kb.wrap`),派生面零手写;族清单见`memory-bank/conventions/doc-forms.md`「创建/更新方式」。
- 收尾:每批先跑code-review skill(闸门强制`Review:` trailer),按其DoD(只要有修改就DoD,Review-Skip已退役无免评通道、无记账豁免):task按制品寻址,topic只视图不合并;`kb.wrap`写task事件+checksum,不建/不抬切片;任何改动必挂task档案+记账;事实回写`memory-bank/`与根README;收尾默认 test.full(闸门同款), quick 仅迭代(判定表见 testing/run.md); 切片由提交链自动生成, 不手建, 选择化轮不落切片(权威数字只取最新切片, 引用走`kb.baseline`, 绝不手抄)。新坑`kb.new pitfall`建yaml档;踩到已记坑`kb.pit recur`记`复发`+1并写没命中原因。最近改动看`kb.active`。
- 冲突裁决:代码>`memory-bank/`>根`README.md`>`想法.md`;漂移以代码为准并回写。
- 沟通与报告:把话说直白,少用引用/锚点。
- grilling口径:grilling特指grilling技能,用该技能时不要用harness内置的asktool(工具名随harness而异)。

## 产出口径

- 项目定位:要上线的真实生产项目——兼容/迁移/报错文案/默认值/错误处理按生产标准评估,禁以单人项目够用为由降级(详projectbrief.md)。
- 计划/报告:放`memory-bank/plans/`(审计/取证报告放`reports/`),一律单文件HTML、`kb.new`建;四工位边界见`memory-bank/conventions/doc-forms.md`。
- HTML一律dark主题:规格见`memory-bank/conventions/webui.md`。
- 测试基线数字只写一处:权威在`memory-bank/testing/baselines/`最新切片,其余一律引用不手抄(`kb.baseline`);口径见`memory-bank/testing/baseline.md`。

## 非ASCII图形符号(非强制)

代码/配置符号用ASCII(文档可用);不自动检查/不强制,定期统一清理。检查:`commands run test.ascii`;规则:`memory-bank/conventions/code-style.md`。

## 黄金法则(来自设计原则,违反即破坏设计)

1. 幂等性:重复执行不得有副作用;每天一次这类窗口语义靠state_file去重(`record_execution`),不依赖循环频率。
2. 保守默认:高风险动作(跳检/强制汇报/删除种子/覆盖限速)默认关闭,只对显式配置范围生效。
3. 状态持久化:跨轮状态统一进state_file;优雅退出立即落盘+按state_save_interval周期落盘(下限30s,0=关)。
4. fail-fast:配置在`config.validate_config`全量校验聚合报错,之后代码假定其正确;新配置键必须进validate_config并同步`src/auto_qb/config/schema/`(守卫测试会查)。
5. 单一写线程:只有主循环线程改任务队列结构与state_file;不引入绕开该假设的并发代码。
6. 范围守恒:计划外缺陷一行都不改,入池`memory-bank/issues/`(create-issue skill);该不该现在修见scope-guard skill。
7. 请求边界:先判问答/只读还是执行任务——问答只在回复作答,不入池/立档/出计划/改文件/commit push;继续/你看着办不构成授权,①新建文件②入池issue③commit/push逐项显式确认;开工同步不受本条豁免。认领口径:issue保持Open不动,task首步启动才机器派生自动In Progress,无需agent认领动作。反面案例见kb.pit show request-boundary。

## 红线(生产文件,禁止改动/提交)

- `config.yml`:生产配置(PT域名/tracker规则/qB凭据),非示例,见`examples/minimal.yml`。
- `auto-qb-data/`:运行时数据(state.json/锁/日志/跳检备份),已gitignore,别顺手格式化或重排。
- 明细见`kb.pit show prod-files`。

## 进程安全:禁止一切taskkill

豁免仅三处脚本内定点杀(先核身份再定点):`port_kill.py`(dev.port-kill;非python监听者须`--yes`)、`hr_fetch_experiment.py`(按cmdline定点)、`clone_kill.py`(dev.clone-kill;`--match`+`--yes`双闸,自身/祖先硬排除)。shell直接执行taskkill一律禁止;依据与边界走`kb.find ops`坑档检索。

## Skill代码禁读

禁读`.agents/skills/`下代码(SKILL.md与规程指示的文件除外)——按skill规程处置。例外仅skill疑似缺陷排障:经用户显式授权才可读;想绕过流程不构成读代码理由。

## 环境硬约束:Git操作(AI工具shell特有)

工作区模式:多clone并行,每AI实例一份独立克隆,跨clone同步一律走Gitee `develop`(细则`memory-bank/conventions/collaboration.md`;事故档案走`kb.find git`检索)。

- rebase/merge/stash可用;危险操作前备份用`git.backup`(见26-12-14-2136计划)。落后/分叉一律`my-commit-flow.sync`(树脏给失败行,自带解锁配方)。
- ref核验与推送核验已内联进ship脚本,不要手工核验(本shell`refs/remotes/*`写入与`push --dry-run`不可信);排障用`my-commit-flow.verify-ref`,详`kb.pit show refs-ref-ship-commit-head-refs-heads-branch-loose`。
- 机检与停手点一律走task id(`list`/`show`看展开)。包内README与`references/`只在排障/迁移时读。

## 跨仓库操作:绝对禁止(需显式强授权)

- 除当前工作clone外,对其它clone的任何写操作一律绝对禁止——改文件/`git apply`/复制覆盖/跑git命令。
- 授权指令只认用户显式说出授权;提交不算——只授权commit+push到远端。
- 未授权时停下来问:改动在别的clone不生效这类情况,如实报告交用户决定;跨工作区同步一律走Gitee `develop`,没有第二种路径。
- 完整定义(判据/事故实证/止损纪律)见`memory-bank/conventions/collaboration.md`「跨仓库操作」节。

## 提交/PR

步骤与机检一律走task id。收到提交后:①收尾回写文档(DoD);②消息写进`.git/COMMIT_MSG_AI.txt`;③`ship.commit`:消息机检(误报逃生=msg_check_allow)+闸门+暂存+提交+内部同步(提交先行)+核ref+推Gitee全自动;结果行`提交推送成功 <hash>`(提交+内联推送均已核验;未推送各出口仍报`提交成功 <hash>(未推送)`);推送未完成补`ship.push`。`my-commit-flow.sync`只剩会话开工用途。

- 协作主线:日常在`develop`,以Gitee为准,交付与否只看Gitee;GitHub只作镜像、允许滞后,别用它判断进度。
- 触发词口径:提交=commit+push一次走完;触发词只认提交/入库/推上去,继续/接着做/ok/你看着办不算。本条是提交口径的单点定义,优先于`memory-bank/`历史表述。
- 提交信息=gitmoji+中文:首行`<gitmoji> <中文一句话概述>`,空行后写动机/取舍/影响/实测数字(提交那一刻实测);小改只写首行。emoji走gitmoji skill。
- 推送顺序与镜像由`ship.push`全自动(先origin、核远端、尝试一次镜像;全程静默;不重试/不换道/不回滚)。
- 回写合流交脚本:回写件随主提交暂存,合流由提交后rebase完成(`_index`撞车自动化解);已推送不能amend+强推。
