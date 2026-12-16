# spike-covctx 事实记录(草稿,报告用)

## 第0步 同步
- commands run my-commit-flow.sync -> `同步: 远端领先 2 笔 → 快进 d7efd990→3a4b0ce2` / `同步成功 3a4b0ce2` => 已同步 3a4b0ce2

## 版本 (1d)
- coverage 7.17.0 (uv.lock + import 双证), pytest-cov 7.1.0, python 3.13.18, pytest 9.2.0(-n 8 xdist)

## 关键机制发现(影响跑法)
- 本仓 tests/unit/_tmp_bootstrap.py::retarget_cov_data_file + tests/unit/_covgate.py 在 pytest_configure 把主 cov 的 _data._filename 与 combining_cov.config.data_file 重定向到实例根 R:\Temp\auto-qb-tests\<uuid>\cov;worker 靠 env COVERAGE_FILE(setdefault 到实例根)。
- 若手工设 COVERAGE_FILE=自定义路径:worker 尊重(带 context 的 per-worker 文件落自定义路径),但 master/combining_cov 被 retarget 绑回实例根 -> 合并只并入 master 自身 import 覆盖(15.77%,无 context),报告失真。=> spike 正确跑法:不设 COVERAGE_FILE,事后从实例根取 cov 文件。
- 实测证据: cov_probe.py 探针(probe.log): self.cov.config.data_file=.zwork/...(env), combining_cov.config.data_file=R:\Temp\...\cov; combinable_files hits=1(仅 master 自身文件)。

## 1a 上下文名与形态
- 干净跑法(3 文件,118 用例):合并产物 contexts=119 = 118 x '<完整nodeid>|run' + 1 x ''(静态)。
- 形态来自 pytest_cov TestContextPlugin.switch_context: <nodeid>|setup / |run / |teardown;空上下文不落表,本组用例 fixture 未触达 src 代码,故只见 |run。
- 静态 '' 上下文含 import 级覆盖(worker 各 ~1100 行/54 文件),聚合缓存时需单独处理(不属于任何测试文件)。

## 1b 单上下文 x 单文件行集
- 公开 API: lines() 无 contexts 形参;正确姿势 = cd.set_query_contexts([re.escape(ctx)]) + cd.lines(file)。实测样本 ctx -> 107 行/2 文件。
- sqlite 直查: --cov-branch 下 line_bits 为空(0 行),行数据全在 arc 表(context_id,file_id,fromno,tono);行集 = 正端点并集(>0),与公开 API 完全一致(cli.py 105 行 == 105,equal:True)。语句模式(line_bits)未实测(本仓固定 --cov-branch)。
- 注意: set_query_contexts 参数按正则匹配,需 re.escape(nodeid 内含 [ ] 等)。

## 1c 按测试文件聚合
- 3 文件实测: tests/unit/test_cli.py -> 8 src 文件 308 行(聚焦);tests/unit/test_conditions.py -> 49 文件 944 行;tests/unit/test_ops_recheck.py -> 42 文件 864 行。聚合合计 2116 行条目,bulk_extract.py 与 extract.py 数字一致。

## 第2步 A/B 开销(同机背靠背,n=8,3 文件)
- 各跑 warm + 2 轮: A(no ctx) wall 67.6/75.4s;B(ctx) wall 75.7/62.5s;pytest 内部耗时 6 轮全部 55.6-58.2s。
- 结论: 差值在噪声内(~0%),小面上 contexts 无可测开销。注: 04:50-04:57 同命令 12-16s,05:05 后 56-58s,机器负载有系统性波动(跨轮对比仅供参考)。

## 第4步 合并
- CoverageData.update 两份(两次独立跑,119 同名 context):合并后仍 119 个 context(不重复不覆盖),118 个用例上下文逐一验证 merged == la|lb 全部成立;同名上下文取并集实证通过。

## 第3步 全量实测(contexts)——3 次尝试全部失败,同负载无 contexts 对照组全绿

### 现场与本机负载
- 本机 5+ clone 并存;测试期间另一 clone `C:\Projects\doubao\auto-qb-doubao-c1` 正跑重型 review 管线(pytest -n 8 + 多个 dispatch worker,峰值 31 个 python/uv 进程)。R: 为 NTFS 真盘(10G,余 6.7G)。
- 低负载直接实验:coverage.Coverage 在 R:\Temp 手工建 db → 成功,53KB 全 schema(排除 R: 盘永久性损坏)。

### 三次 contexts 全量(全部 rc=1,全部 worker cov db 0 字节损坏)
- run2(21:25:23Z,117s):`2 failed, 7070 passed, 8 skipped, 995 errors`,8 worker 中 1 个(pid10564)cov 文件 0 字节,该 worker 全部用例 setup 阶段 DataError;master 端 xdist INTERNALERROR(KeyError WorkerController gw0),junit 截断在 7581/8075,合并产物未生成。
- run1(21:23:38Z):实例目录 8 个 worker cov 全 0 字节(日志被 run2 截断,数字不可考,EXIT=1)。
- run3(21:30:26Z,362s):`1 failed, 2616 passed, 8 skipped, 10411 errors`,8/8 worker 全灭;master 仍在 sessionfinish 完成 combine(实例根 `cov` 561KB 生成),但其中只剩静态 '' 上下文(contexts=1,files=208,arc 14466)——全部 per-test 数据丢失。
- 错误形态(全部同一形态): `failed on setup with "coverage.exceptions.DataError: Couldn't use data file 'R:\Temp\auto-qb-tests\<uuid>\cov.Win11atE.pid<N>.<rnd>': no such table: context: (SQLITE_ERROR)"`,sql=`SELECT id FROM context WHERE context = ?`,即 coverage 对 0 字节无 schema 的 sqlite 反复查询失败。0 字节文件 mtime 在跑动期间持续刷新(反复 open/截断,从未写出 schema)。
- 时间线:05:22(本地)起 R:\Temp 各实例目录开始出现 0 字节 cov 文件(含非本会话来源),与 doubao 负载上线时间吻合;04:50-05:18 的 6 次小面跑(同样 -n 8 + contexts)全部健康。

### 对照组(同机同负载,无 --cov-context)
- 21:40:55Z 起,wall 498s,rc=0,**7815 passed, 8 skipped, 0 failed**,coverage 99.6%(32442 statements / 83 missed)——与基线量级完全一致。
- 8 个 worker cov 文件全部健康(0.6-1.3MB),合并产物正常生成。
- 结论:**corruption 只在带 --cov-context 的全量跑出现,无 contexts 完全复现不了**;小面 contexts 无恙。

### 机理推测(标注:推测,未实证根因)
- 无 contexts 时 coverage 数据全程在内存,worker 的 sqlite 文件只在收尾 save 时一次性写出(实测:对照组文件在跑动末期才出现);带 contexts 时每次 switch_context 即时写库,worker 文件在跑动早期集中创建 + 全程高频提交。0 字节形态 = 首次 schema 写失败后文件残留,后续所有操作 DataError。
- 首写失败诱因候选:Windows Defender 实时扫描对批量新建 sqlite 的锁/拦截(经典形态)、NTFS 目录并发创建竞争、或高负载下 I/O 超时。run2 1/8 与 run1/3 8/8 的差异支持概率性瞬时故障而非确定性缺陷。
- 复现成本极低(高并发 + contexts 即可),但本轮未做 AV 排除实验,根因定论留给后续。

### 3a-3e 数据状态
- 3a/3e:健康对照 498s / 7815 passed(基线同量级);contexts 全量无健康跑,`passed≈7815` 一致性验证**阻塞**。
- 3b:全量 contexts 产物(sqlite)无健康样本;worker 侧实测(run2,7 个健康 worker)单 worker cov db 2.2-34MB(约 16MB 均值,contexts 膨胀后);合并产物预估 ≈35-40MB(未取得健康样本);对照组合并产物 561KB(无 contexts,体量参考下限);小面 contexts 合并产物 2.0-2.4MB。
- 3c/3d:阻塞(需健康全量 contexts 数据)。小面外推估算:3 个测试文件聚合 JSON 18KB(~6KB/文件),490 个测试文件线性外推 ≈3MB JSON / gzip ≈0.6-1MB(粗估,待健康全量实测)。
- 静态 '' 上下文体量(run3 实测,master 进程,下限):204 files / 11453 lines;上限 = 全 src 池 32442 statements / ~208 files(取自对照组 coverage 总量)。worker 侧 import 覆盖并集会显著高于 master-only 数字(小面实测单 worker ~1100 行/54 文件)。

## 续跑增补(第二轮,同日 05:40-06:05)

### attempt4(21:50:54Z,224s,contexts)
- `737 passed, 8 skipped, 14162 errors`,8/8 worker 0 字节,KeyError gw3 INTERNALERROR。
- 期间另一 clone **workbuddy/auto-qb-wb-c1**(tmp 前缀 cb0f1e92)同机在跑无 contexts 提交闸门全量,worker 文件健康(0.6-1.3MB,worker 收尾交错落盘),05:55:52 完成:rc=0 / 7818 passed / 315s / 99.6%。证明同机同负载下无 contexts 全量稳定。

### attempt5(21:59:32Z,~4min,contexts,**改用 `uv run python -m pytest` 绕开入口点**)
- worker 文件 0 字节 4→7→8 渐进全灭,同形态 DataError。**排除 venv 入口点因素**:corruption 与用哪个解释器无关。

### 附带发现:.venv 入口点 trampoline 污染(独立于 corruption,需另行处置)
- 本仓 `.venv/Scripts/pytest.exe` 与 `py.test.exe`(uv trampoline)内嵌解释器路径为 **`C:\Projects\workbuddy\auto-qb-wb-c1\.venv\Scripts\python.exe`**(二进制内实证,`__main__.py` shebang 同);`python.exe` 无此问题(0 hits)。
- 后果:本仓 `uv run pytest` 实际运行 **workbuddy 的解释器 + workbuddy site-packages**,仅 cwd/tests/conftest 是本仓。这就是 INTERNALERROR traceback 全是 workbuddy venv 路径的原因(谜底)。
- 两 venv 关键版本恰好一致(coverage 7.17.0 / pytest-cov 7.1.0 / pytest 9.2.0),日常跑不出错,属潜伏地雷:workbuddy 升级依赖或删 venv 时本仓测试面会静默换轨。
- attempt5 用 `python -m pytest` 走本仓 python.exe 验证:corruption 不因此消失 → trampoline 与 corruption 无关,但 trampoline 本身建议 `uv sync` 重建 Scripts 修复(本轮只读 spike,未动)。

### 最终裁决矩阵
| 组合 | 结果 |
|---|---|
| 小面 3 文件 + contexts + -n 8(今日 6 跑) | ✅ 全健康 |
| 全量 8075 tests + contexts + -n 8(4 跑) | ❌ 4/4 灾难(0 字节 worker cov db → 995-14162 errors → xdist INTERNALERROR) |
| 全量 + contexts + 本仓 venv `-m pytest`(1 跑) | ❌ 同败(排除入口点因素) |
| 全量 无 contexts + -n 8(同机同负载) | ✅ rc=0,7815 passed,498s,99.6% |
| 低负载 R: 盘直写 coverage db | ✅ 正常建表 |

### 结论(第3步判:❌ 阻塞)
- `--cov-context=test` 在本仓 full 面(约 8075 用例、-n 8 xdist、Windows)当前**不可用**,失败模式 100% 复现且规模相关(小面无恙),与解释器入口、机器负载(doubao 并发管线在跑)无关或至少不被它们单独解释。
- 失败机理未定论(推测见前节);复现极稳定:full + contexts 即可。定位建议(交给后续,不属本轮):① `COVERAGE_DEBUG=sql` 捕捉首个失败 SQL;② 逐目录二分找规模/特定文件阈值;③ AV(Defender)排除 R: 后复跑;④ 单 worker(-n 1)全量对照。
- 对"测试选择 + 增量覆盖率闸"计划的建议:contexts 路线在 full 面落地前被本 blocker 挡住;小面/中途规模未测,缓存体积估算(3c)停留在外推值。

