# 临时目录与跑全量

> 摘要: 临时目录须在 `tempfile.gettempdir()` 之下、覆盖率文件不能留仓库根; 别预设 TMPDIR——外部注入会被 `[WARN]` 警告并吞掉、自举接管, 换根只改单一配置点 `TMP_ROOT_CANDIDATES`, 别手工加前缀。
> 触发: 跑全量, basetemp, TMPDIR, 临时目录, 覆盖率文件, pytest-current, 耗时, 手工跑子集, R 盘缺席, 回落 TEMP, 快照守阵, 自举, auto-qb-tests, 外部 TMPDIR 警告吞值, 自举接管, rc=3, 测试互斥锁, coverage 落点, Z 盘共享, 宿主机内存盘

**Refs:** memory-bank/plans/26-11-02-0657-plan-testing-tmpdir-bootstrap.html, memory-bank/tasks/26-11-28-1618-test-remote-docker-testbed.md, memory-bank/plans/26-12-03-0106-plan-pitfall-remediation.html

### 测试 TMPDIR 已由 `tests/unit/_tmp_bootstrap.py` 自举接管(2026-11-02); 外部 TMPDIR 警告后忽略并接管(不再 rc=4, 2026-12-03 P0)

- **触发**: 跑 tests/ 树的任何 pytest; 或想在 shell / run config / config.toml 里手工设 `TMPDIR`。
- **判别**:
  · 探测 R: → H: → 系统 `%TEMP%`(单一配置点 `TMP_ROOT_CANDIDATES`; 本机无 R/H ⇒ 常态走 `%TEMP%`);
    实例根 `<根>/auto-qb-tests/<repo hash8>-<pid>-<rand6>` —— 连跑两次根互异, xdist worker 同根;
    各 clone 按 repo 路径 hash 分根, 互不共享。
  · **映射盘共享不可作测试实例根**(26-11-28 实测撤回): Z:\R(宿主机内存盘经 VMware HGFS 共享)
    曾试入候选, 全量 187 failed —— 映射盘被 realpath 解析成 `\\vmware-host\...` UNC ⇒ 产品卷
    语义/搬迁闸门把 src 判远程卷成片假红, 且 junction 在共享挂载不可建(需本地 NTFS 卷, 另证)。
    已从候选撤回并留守卫(顺序用例断言 Z: 永不入列); 内存盘共享只喂纯写面 —— real.seed 大种子
    (`tests/real/seed.py::RAM_ROOT_CANDIDATES` 探针)与 sim root(`AUTOQB_SIM_ROOT`), 真机搬迁
    数据走 rm04 的 junction 试建探针(共享盘探不过自动退 .work)。
    客户机 docker testbed 拓扑与配方: testing/run.md「客户机形态」。
  · 外部 `TMPDIR`(值不含 `auto-qb-tests` 标记)→ stderr 打 `[WARN]` 响亮警告后 `os.environ.pop("TMPDIR")`,
    其值被吞掉、照常走自举探测(不再 rc=4; 2026-12-03 P0 根治); 幂等口(值含 `auto-qb-tests`)不变。
    旧 `set "TMPDIR=R:/Temp/auto-qb/tests"` 前缀**已废止**(R: 在本机不存在, 该写法自 2026-09-23 引入起
    从未生效, 全靠 gettempdir 静默回落掩盖 —— git 考证见计划 `plans/26-11-02-0657`)。
  · 同口径已下沉到包测试(2026-11-14): `.commands/conftest.py` 对全体包测试拒收「gettempdir 落在仓库根
    之内」(rc=4 + FATAL, 判据 .git 含 HEAD / worktree 文件形态与 `_snapshot._find_repo_root` 同源;
    回归阵 `.commands/test_conftest_guard.py`) —— 背景(沙箱 /tmp 不可写 ⇒ tempfile 候选末位静默回落
    CWD=仓库根)与事故链单点在 `issues/26-11-14-0857-…snapshot-anchor.html`。
  · 本文件 2026-09 诸条目里「手工把 TMPDIR 指到某盘」的处置均为**前自举时代**写法;
    症状机制(basetemp 须在 `gettempdir()` 之下 / 收尾 `pytest-current` 崩溃)仍有效, 处置以本条为准。
  · coverage 落点: pytest-cov 在 `pytest_load_initial_conftests`(tryfirst) 就把 data_file 绑成
    CWD 的 `.coverage`(早于一切 conftest), env `COVERAGE_FILE` 对主进程**无效**;
    conftest `pytest_configure` 调 `_tmp_bootstrap.retarget_cov_data_file()` 改写 `_data._filename`
    重定向(xdist worker 启动晚, env 天然有效)。**若升级 pytest-cov/coverage 后仓库根又见 `.coverage.*`,
    先查这个私有面**(钉版于 uv.lock, 回归阵 `tests/unit/test_tmp_bootstrap.py`)。
  · 同 clone 写重型全量互斥锁 `<系统temp>/auto-qb-locks/<repo hash8>`: 撞锁 **rc=3** + 打印持锁者,
    强杀后下一位自愈; 残留实例根按「mtime 超 12h 且内嵌 pid 已死」双条件清扫(阈值暂定可调)。
- **处置**: 一律 `commands run test.*` 或裸 `uv run pytest tests ...`, **任何层都别预设 TMPDIR**
  (外部注入会被 `[WARN]` 警告并吞掉、自举接管, 不必再 `env -u` 前缀); 换根只改单一配置点 `TMP_ROOT_CANDIDATES`。

> 已外迁: 外部 TMPDIR 拒收 rc=4 的 12 次复发流水(含各自「为什么没命中」) → [attachments/tmpdir-external-reject-recurrences.md](attachments/tmpdir-external-reject-recurrences.md)(26-12-03 P0 根治后留史, 未物理删除)
> 根治(2026-12-03 P0): 外部 TMPDIR 改为 `[WARN]` 警告 + 吞掉外部值继续自举, 不再 rc=4; 计划 `plans/26-12-03-0106-plan-pitfall-remediation.html`。

### `--basetemp` 换了目录会让 4 条 sidefx 用例**假红**

- **触发**: 想换临时目录跑全量(2026-09-22)。
- **判别**: 换 basetemp 时**必须仍在 `tempfile.gettempdir()`(本机 `H:\Temp`)之下** ——
  `test_sidefx_is_temp_path` 断言 `sidefx.is_temp_path(tmp_path)`,
  挪到 `C:\Users\...\AppData\Local\Temp` 会挂 4 条
  (`is_temp_path` / `policy_allows_known_effects` / `recorder_installed_and_records` /
  `rmtree_dir_fd_entries_not_flagged`)+ 1 条 ERROR, **看着像真失败, 实为临时目录搬家的假红**。
- **处置**: 正确姿势 `uv run pytest tests -q --no-cov --basetemp "H:/Temp/<新目录>"` → 与基线一致。
- **复发**: 2 —— `--basetemp` 落在 TMPDIR **之外**(如 `R:/Temp/auto-qb/pa_bt`)跑全量再次同形假红
  (为什么没命中: 路由到了 [../../testing/run.md](../../testing/run.md) 却没顺着点开本文件)。
  同日复核: basetemp 落在 `tempfile.gettempdir()` **之内**即不假红
  (`--basetemp=R:/Temp/auto-qb/tests/bt` 实测越界 0 条、守卫全绿)。

> 已外迁: 测试基线临时目录/覆盖率落点(`basetemp` 须在仓库外且目录不存在)四条机制与处置写法 → [attachments/tmpdir-baseline-coverage.md](attachments/tmpdir-baseline-coverage.md)(26-11-28 cap 清零)

## 规程单点

- 「直接跑全量 / 不比挑子集」、`| tail -N` 禁用口径的单点在 [../../testing/run.md](../../testing/run.md)「环境纪律」; 并发假耗时见 [perf-measurement.md](perf-measurement.md)。

> 已外迁: 全量 pytest 报 pytest-current 假红(临时目录污染) → [attachments/26-11-22-1617-tmpdir-env-false-red.md](attachments/26-11-22-1617-tmpdir-env-false-red.md)(26-11-22 cap 清零)

> 「❗工具 shell 的 `TMPDIR` 指向 `H:\Temp`, pytest 会在**会话结束时**崩」条目(2026-09 自举前时代, 手工固定写法已废止)已外迁: [attachments/26-11-08-1954-tmpdir-tool-shell-crash.md](attachments/26-11-08-1954-tmpdir-tool-shell-crash.md)(26-11-08 cap 清零) —— 含「rename 临时根」治本解与复发 11/12。

**❗在工具沙箱内跑全量也会假红**(另案): 沙箱拒写 `R:\Temp` ⇒ `TMPDIR` 等于没设 ⇒ 回落 `H:\Temp` 收尾崩 ——
点号全过也判红, 关沙箱即消失。已拆至 [sandbox-full-run.md](sandbox-full-run.md)(2026-09-26, 本文件超 cap 拆分)。

> 已外迁: 约定盘缺席/不可见致 TMPDIR 回落、临时目录隔离用例假红 → [attachments/26-11-22-1617-tmpdir-env-false-red.md](attachments/26-11-22-1617-tmpdir-env-false-red.md)(26-11-22 cap 清零)
