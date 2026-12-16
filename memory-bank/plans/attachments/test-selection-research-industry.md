# 研究员 — run d5c11d71 participant 0

## 调研报告:pytest 单仓项目的测试选择(test selection)方案

开工同步:`已同步 d7efd990`。以下所有版本号与特性均来自本次实际访问的网页,未能打开一手来源的地方已明确标注。

---

### 结论摘要(高置信)

对"tests/ 下 408 个测试文件(`test_*.py` 口径,含 368 个单测文件)、207 个 src 模块、本地 test.full 带分平台高阈值覆盖率闸(当前 Windows 99.5 / 其它 99.0,单点 `tests/unit/_covgate.py`)、CI 恒全量"这个约束组合,**pytest-testmon 是唯一同时满足"持久化 per-test 依赖库 + 可跳过 + 有强制全跑兜底 + 活跃维护"四项要求的现成插件**。它用 coverage.py 在运行时记录每个测试实际执行到的代码块 checksum 存入 `.testmondata`,与你要的"记录每个测试文件命中的源文件清单到持久缓存"完全同构。关键代价:它与 pytest-cov 并行跑会翻倍追踪开销(issue #262),且覆盖率闸只能挂在全量跑上——业界共识是"选择只做本地提速,权威全量跑(CI/夜间)不动",这与你"CI 不受影响"的设计天然一致。

---

### 1. pytest 生态插件对比

**pytest-testmon(推荐基准)**
- 机制:**运行时 coverage.py 追踪**,不是静态分析。官网原文:"collecting dependencies between tests and all executed code (internally using Coverage.py)"。依赖不止源码:还追踪环境变量、Python 版本、第三方包版本。
- 持久化:`.testmondata` 依赖库,每次测试执行即更新,"works independently of version control"(不依赖 git,对比 pytest-picked/pytest-run-changed)。位置可用 `TESTMON_DATAFILE` 环境变量改。
- 粒度:代码块(block)级 checksum——函数体变成"洞"被占位符替换,所以改函数体内的实现会触发测试,但"Block 3 can be changed to anything"只影响它自己的依赖者;方法的参数名变更会沿"参数 -> 方法 -> 类 -> 模块"层级扩散,导致**过度选择是设计使然**(宁多跑不漏跑)。
- 兜底:`--no-testmon`(完全关闭,即使配置里默认开)≈ 你要的强制全跑;`--testmon-noselect`(全跑但不 deselect,只重排序,把最可能失败的排前面)更精细。
- 维护状态:**活跃**。PyPI 最新稳定版 2.2.0(2025-12-01 发布),预发布 2.3.0b0(2026-10-29);Python >=3.10,MIT,Status "4 - Beta"。
- xdist:v1.4 起官方支持("v1.4 with xdist support is out!",并提到修复了 Windows 执行 bug);已知边角 issue:#245(xdist 下新增 Python 依赖时 pull 失败)、#42(旧版 runner 不回写 .testmondata 导致重跑偏多)。
- 官方明示的盲区:**静态资源文件(txt/xml)与外部服务(网络可达)不在追踪范围**;"testmon is likely to expose undesired test dependencies"(选择集高度可变,会暴露测试间隐藏耦合);**上次失败的测试总是重跑**。

**pytest-picked(不满足需求)**
- 机制:纯 git,按 `git status` 找**改动过的测试文件/目录本身**跑(README demo:改 `api.py` 没有任何测试被选中),不做源文件→测试的映射推导。
- 维护:pytest 官方插件清单显示最后更新 Nov 06, 2024,约两年无动作, effectively 休眠。

**pytest-run-changed(现成但已停更)**
- 机制:首跑全量采集依赖存入 `.pytest-deps` 持久文件,之后 `pytest --changed-only` 按 git 改动过滤;**这正是问题 5 的"持久缓存"形态之一**,但最新版 1.0.1 发布于 2021-04-02,不宜引入。

**pytest-mon(不存在/不可考)**
- 检索只命中一篇 2016 年前后的旧博客顺带提及;PyPI 项目页无法访问(抓取失败,未能确认包存在)。**不作为候选**,未找到一手来源。

**pytest-cov 衍生能力(自研路线的原料,见 §3/§5)**
- `--cov-context=test`(coverage.py 5.0 contexts):一次跑中为每个测试单独记录覆盖数据,context 形如 `test_functions.py::test_addition|run`,含 setup/run/teardown 三阶段;HTML 报告可 `show_contexts = True` 展示每行被哪些测试命中。**这就是"用现成闸门基础设施自采 per-test 映射"的原生入口**。

来源:https://www.testmon.org/ ; https://www.testmon.org/blog/determining-affected-tests ; https://www.testmon.org/blog/v14-with-xdist-support-is-out ; https://github.com/tarpas/pytest-testmon/issues/245 ; https://github.com/tarpas/pytest-testmon/issues/42 ; https://pypi.org/project/pytest-testmon/ ; https://github.com/anapaulagomes/pytest-picked ; https://docs.pytest.org/en/stable/reference/plugin_list.html ; https://pypi.org/project/pytest-run-changed/ ; https://pytest-cov.readthedocs.io/en/latest/contexts.html

---

### 2. 非 pytest 的业界做法

**Google:transition-based test selection(ICSE-SEIP 2019,一手论文已核)**
Leong 等《Assessing transition-based test selection algorithms at Google》用真实数据评估五种 RTS 启发式,结论对工程落点很有分量:
- 业界常忽略的三个工程要件:**transition 检测、数据采集分析、flaky 处理**;
- "algorithms based on the recent (transition) execution history do not perform as well as expected";胜出的是"基于测试被触发次数与触发该测试的 distinct 作者数"这类简单启发式;
- "the test selection problem remains largely open"——**连 Google 也没宣布一个可安心全量信任的选择器**。
- 佐证(二手):ICSE'22 FlakiMe 论文引述"flaky tests significantly mislead the test selection algorithms used in Google's continuous integration"。另注:更早的 TPPT'17《Test Selection at Google》我未能打开任何一手页面(多个 URL 抓取均失败),此处不引用其内容。

**Meta:Predictive Test Selection(arXiv 1810.05286,一手摘要已核)**
ML 分类器从历史 change→test 结果学习,为每个提交选测试子集;明确承认是近似:"may fail to select tests that would detect regressions";量化兜底是概率性的:成本降一半,"guaranteeing that over 95% of individual test failures and over 99.9% of faulty changes are still reported";"The method... also accounts for the non-determinism of test outcomes, also known as test flakiness"——flaky 必须先与真实失败区分,否则模型学不到最优策略(工程博客语)。

**Bazel:test 结果缓存(键=输入闭包)**
`--cache_test_results` 默认 yes 时缓存全部测试结果(`external` 标记除外,该 tag "will force test to be unconditionally executed");结果可复用的前提是测试的声明依赖闭包(srcs/deps)未变,`--cache_test_results=false` 强制全跑。与你的模型同型:缓存键就是"该测试声明的输入清单",失效即重跑。

**Nx affected:纯静态项目图**
"Affected projects are projects that have been changed and projects that depend on the changed projects"——静态依赖图推导,保守且快;已知坑:一个文件级变更可能被判定影响全部项目(discussion #5580)。

**Gradle/Android:核心无内建 RTS**
Gradle/AGP 内建只有 `--tests` 这类过滤;选择能力来自商业侧 Develocity Predictive Test Selection(见下)或第三方插件/工具(plugins.gradle.org 搜索结果、Teamscale TIA)。

**Develocity PTS(Gradle 生态的商业标杆,文档已核)——兜底策略最值得抄**
- 模型从自家 Build Scan 历史训练,按 Conservative/Standard/Fast 三档阈值选择;
- **两类测试无条件跑**:近期 flaky 的、上轮同输入被 skip 的;
- **没有自动的补跑机制,而是推荐的流水线形态**:快阶段只跑"relevant tests",post-merge/夜间/发版跑"remaining tests"(插件内置该选择模式)或干脆关掉 PTS 全量;
- 缓存命中复跑同代码时,"previously selected tests that passed are not selected again"。

**Rust cargo-nextest:不做改动驱动选择**
官网明确的能力是更快执行(3x)、filterset 表达式选择(按名/二进制/平台)、重试与分片;**没有任何 changed-file/impact analysis 或 VCS 集成**——说明快跑器与测试选择在 Rust 社区也是两件事。

来源:https://dl.acm.org/doi/10.1109/ICSE-SEIP.2019.00019 ; https://mpapad.github.io/publications/pdfs/ICSE22___Flakime.pdf ; https://arxiv.org/abs/1810.05286 ; https://engineering.fb.com/2018/11/21/developer-tools/predictive-test-selection ; https://bazel.build/reference/command-line-reference ; https://bazel.build/reference/be/common-definitions ; https://blog.engflow.com/2023/09/18/bazel-testing-tips ; https://nx.dev/docs/features/ci-features/affected ; https://github.com/nrwl/nx/discussions/5580 ; https://docs.develocity.ai/2026.4/guides/predictive-test-selection ; https://nexte.st/

---

### 3. 映射怎么维护最可靠:三条路线的假阴性风险与兜底

| 路线 | 假阴性(漏跑该跑的)主要来源 | 证据/性质 |
|---|---|---|
| (a) 手工声明 | 人类漂移:改了 import、抽了 fixture、参数化新场景,声明忘同步;且**没有任何机制会提醒你声明错了** | 无外部机制校验,靠纪律。490 个文件的规模下漂移必然发生 |
| (b) 静态 import 推导 | Python 动态面:字符串化动态 import、conftest fixture 隐式耦合、monkeypatch 的跨模块替换、数据/资源驱动行为;Nx 的经验也表明静态图会"过度扩散"(一个文件影响全部) | 静态图天然只见 import 边,不见执行边 |
| (c) 动态 coverage(testmon) | 覆盖率法与 coverage.py 同极限:**条件分支只跑了某些输入路径时,未执行分支的耦合不会被记录**;testmon 官网自认:静态资源(txt/xml)与外部服务不在追踪内;还有"高度可变的选择集会暴露隐藏依赖"这一面 | testmon 把可靠性锚在两条"solid assumptions"上:coverage.py 可靠判定已执行行;"未执行的行不可能影响该测试结果" |

业界共识的兜底(全部有出处):
1. **权威全量跑永远存在**:Develocity 明确推荐 nightly/post-merge 跑 "remaining tests";Meta 用 99.9% 概率保证接受残差;Google 2019 论文的结论是选择器本身不可全信。你"CI 恒全量"的设计正落在共识上。
2. **失败必重跑**:testmon "Testmon always re-executes tests which failed last time";Develocity "always selects recently flaky tests"。
3. **失败侧写留痕**:被跳过的测试及其原因进报告(Develocity Build Scan 记录未选测试"along with the reason why")。

来源:同上节各 URL;另 https://www.testmon.org/blog/determining-affected-tests

---

### 4. testmon 与 coverage-gate(pytest-cov 阈值闸)能否共存?

**能共存,但有明确代价与一个结构性冲突(高置信)。**
- 开销:issue #262 原文——pytest-cov alongside testmon "Works today but doubles the tracing overhead and requires coordinating two plugins that both hook into coverage.py"。
- 冲突面:testmon 官网:`--testmon-nocollect` 会被 "Forced if you run under debugger or coverage";调试失败时建议先排除 pytest-cov 干扰。两个插件都在 coverage.py 上挂钩子,叠加运行要协调。
- **结构性冲突(逻辑推断,非引用)**:覆盖率是"已执行测试集合"的函数。一旦选择生效、部分用例被 deselect,`--cov-fail-under` 量的是子集的覆盖率,大概率跌破分平台高阈值闸——这不是工具 bug,是闸的语义。业界处理方式就是 §2 的模式:**闸只挂全量跑**(CI/夜间/强制全跑),选择跑不挂闸;Develocity 的 "relevant tests vs remaining tests" 分级流水线即为此设计。
- 对你项目的推论:高阈值覆盖率闸应继续绑定 test.full 的全量语义;若让 test.full 也走选择,闸必须同时失效,否则每次都假红——**所以"test.full 保持全量、另设一个选择化的 quick/impact 面"比"test.full 本身选择化"更贴合现有闸门**。

来源:https://github.com/tarpas/pytest-testmon/issues/262 ; https://www.testmon.org/ ; https://docs.develocity.ai/2026.4/guides/predictive-test-selection

---

### 5. "per-test 源文件清单持久缓存"有无现成实现?

**有,而且是这类工具的标准形态(确定)**,无需自研核心机制:
- **pytest-testmon:`.testmondata` 就是这个缓存**——每个测试→代码块 checksum 的依赖库,本地跨轮持久,git 无关;还有 `--testmon-env` 支持同一文件内按环境分片、`TESTMON_DATAFILE` 自定义路径。
- pytest-run-changed:`.pytest-deps`,同型,但 2021 年停更。
- 自研原料:pytest-cov `--cov-context=test` + coverage.py 的 contexts/CoverageData API 可把 per-test 命中清单导出到自己的缓存(HTML 侧文档确认了 per-test 记录的存在), 学术侧同型工具还有 Java 的 Ekstazi("lightweight... Java library for regression testing",Apache Camel/CXF/Commons Math 采用)。

也就是说:**现成方案满足"记录+跳过"的主体;需要自研的只是外围**——把缓存纳入 state_file 式管理、与覆盖率闸的分面绑定、以及你自己的兜底开关封装。

来源:https://www.testmon.org/ ; https://pypi.org/project/pytest-run-changed/ ; https://pytest-cov.readthedocs.io/en/latest/contexts.html ; https://ekstazi.org/

---

### 6. 哪条路线最适合本项目

**推荐:testmon 路线,但让它挂在 quick 面,不动 test.full 的全量+闸语义。**

理由(每条都能回到上文出处):
1. **约束匹配度唯一**:你要的四要素——持久 per-test 映射(.testmondata)、跳过、强制全跑兜底(--no-testmon / --testmon-noselect)、活跃维护(2.3.0b0 于 2026-10 发布)——只有 testmon 一次集齐;pytest-picked 不做源→测试映射,pytest-run-changed 停更,手工声明与静态推导的假阴性问题在 Python 动态面下最重(§3)。
2. **与覆盖率闸的矛盾最小**:闸留在全量 test.full/CI,选择化跑不挂闸,正是 Develocity/业界的标准分层(§4)。CI 恒全量这一条与 Google/Meta/Develocity 共识一致,无需改。
3. **保守性可控**:testmon 宁多跑不漏跑(参数名变更也会触发其测试),对生产级项目这是正确方向的误差;且上次失败的测试总重跑,天然兜住回归复核(§1)。
4. **已知坑都有命名与对策**:xdist 自 v1.4 支持(#245/#42 是边角,容器环境新增依赖时留意);选择集可变会暴露测试间隐藏耦合——对你反而是免费的耦合审计;静态资源与外部服务不在追踪内,恰好你们已有 tmpdir 自举等显式基建,可在 pit 档记录"改配置/资源文件后强制全跑"这条操作纪律。

**不推荐的两条,一句话理由**:手工声明(490 文件的声明漂移没有任何机器校验兜住)与静态 import 推导(Python 的 fixture/monkeypatch/动态 import 边看不见,漏跑风险落在最难排查的地方)。

### 待证项
- TPPT'17《Test Selection at Google》原文:多个 URL(research.google/pubs、存储 PDF)抓取均失败,本文未引用其内容;如需原始结论,建议在能登录 ACM 的环境取 https://dl.acm.org/doi/10.1145/3139240.3139256 一带的工作坊论文集核实(此 DOI 未经核验)。
- pytest-mon:PyPI 页面抓取失败,未能确认包是否存在;结论按"不可用"处理。
- testmon 2.3.0b0 相对 2.2.0 的变更内容:PyPI 无 changelog,需看仓库 Releases 才能确认是否引入影响本项目的行为变化。