# S0/S1 证据 — 测试选择与增量覆盖率闸改造 P1

> 计划: `memory-bank/plans/26-12-17-0154-plan-test-selection-coverage.html`
> 任务: `memory-bank/tasks/26-12-17-0154-test-selection-coverage.yaml`
> 分支: `work/test-selection-coverage-p1` · HEAD: `a1baff7194bf520dcbb2dbf98d78bc378e2a9e2c`(无 remote, uncommitted)
> 采集时间: 2026-12-17 (UTC+8) · 平台: Windows 11 · Python 3.13 / pytest 9.2 / pytest-cov 7.1 / coverage 7.17

## S0 前置修复(毒源 + 环境 + 守阵)

### 代码修复 `tests/unit/test_covgate_boot.py`

毒源机理(附件 C): 两个嵌套 pytest 都激活 pytest-cov, 子进程在 `pytest_load_initial_conftests`(早于 conftest bootstrap)就 `Coverage(...).erase()`, 按 `COVERAGE_FILE` 的 `<path>.*` 通配删文件; 继承外层 TMPDIR/COVERAGE_FILE 即连锅端外层 worker 的 `cov.*`, 带 contexts 时显形为 0 字节库 → `no such table: context` → xdist INTERNALERROR。

修复: 新增纯函数 `_clean_nested_cov_env()`, 给两个 `subprocess.run` 传 `env=_clean_nested_cov_env()`(清 TMPDIR + COVERAGE_FILE)。
- 清 COVERAGE_FILE: 让子进程 erase 落到 cwd `.coverage.*`, 不碰外层实例根;
- 清 TMPDIR: 令 `_tmp_bootstrap` 幂等口不复用外层实例根, 改探测独立新根并 setdefault COVERAGE_FILE 到新根(只清 COVERAGE_FILE 会按继承的 TMPDIR 回灌外层根, `retarget` 又无条件重绑 —— 单清无效, F11 实证)。
- `test_gate_fires_fail_line_in_subprocess`(非覆盖面用例): 保留 `-o addopts=`, 显式 `--cov=src --cov-branch`; **新增 TOTAL>0 断言**, 原有 FAIL 行 + rc!=0 断言保留。
- `test_gate_effective_under_xdist_dir_collection`(覆盖面用例): **保留 `--cov=src`**(从 addopts 继承, 不清 addopts —— 清了就失去被验的覆盖率旗标), 仅清 env; FAIL 行 + TOTAL>0 断言保留。

### 永久守阵(防复发, 不真跑嵌套 pytest-cov)

- `test_nested_cov_env_drops_shared_instance_root`: cov.* 泄漏探针 —— monkeypatch 造 `auto-qb-tests` 假实例根, 断言净化 env 不含 TMPDIR/COVERAGE_FILE、无任何 env 值落外层根、按 `_pick_root` 推得的独立实例根不同于外层、父进程 env 未被改。
- `test_all_nested_pytest_spawns_sanitize_cov_env`: AST 静态钉本文件所有起 pytest 的 spawn(`subprocess.run` / `Popen` / `from subprocess import` 别名)至少两处, 都必须传 `env=_clean_nested_cov_env()`(新增嵌套 spawn 忘清 env 即先红)。
- `test_pytest_exe_trampoline_points_to_this_clone`: 读 `.venv/Scripts/pytest.exe` 二进制内嵌解释器路径, 断言 resolve 后等于本仓 `.venv/Scripts/python.exe`; 非 Windows skip, Windows 下入口点缺失直接 assert 红(不再静默 skip)。

### 环境动作

`commands run env.sync` → rc=0 (0.1s): `Resolved 69 packages in 0.95ms` / `Checked 64 packages in 4ms` —— 本仓 venv 已一致, 无包变更。
入口点内嵌路径核对: `c:\Projects\workbuddy-ai\auto-qb-wbai-c1\.venv\Scripts\python.exe`(本仓, 非兄弟 clone `auto-qb-wbai-c2`)。诊断附件里的兄弟 clone 症状来自早期 clone 布局; 本仓当前已正确, 守阵(b) 将其钉死。未提交任何 venv 文件(gitignored)。

### S0 验收与测试结果

| 命令 | 结果 |
|---|---|
| `commands run test.ascii -- tests/unit/test_covgate_boot.py scripts/aggregate_test_context_lines.py` | rc=0, 0 命中 0 新增 |
| `commands run test.one -- tests/unit/test_covgate_boot.py` (强制 `--no-cov`) | rc=0, **16 passed in 26.54s** (原 13 + 新守阵 3); sidefx 台账 2 条越界 0 |
| `uv run python -m pytest tests/unit/test_covgate_boot.py -q -n 0 --cov-context=test --cov-fail-under=1` (S0 验收: **带 contexts 单跑**) | rc=0, **16 passed in 26.72s**, coverage 15.77% (`--cov-fail-under=1` 仅用于消解子集面假红, contexts 真实开启) |

无 contexts 时毒蛰眠, 不能作判别; 上表第二/三条即带 contexts 的有效验收, 均绿。

## S1 全量验证与体量实测

### 跑法与结果(全绿, 未走分片兜底)

```
uv run python -m pytest tests -q -n 8 --cov-context=test
```
- **未设 COVERAGE_FILE**(纪律: 采集跑手设会令 master/combining_cov 被 retarget 绑回实例根, 合并只剩 import 覆盖); 全程只读实例根产物。
- addopts(pyproject.toml 单点) = `-n 8 --cov=src --cov-report=term-missing --cov-branch -p no:randomly -m "not real_machine"`。
- **rc=0 · 7842 passed, 8 skipped, 14 warnings in 121.93s (0:02:01)** · `TOTAL 32450 / 83 missed / 11608 branches / 90 partial = 99.60%` · 闸阈值 99.5% reached。
- 对照 `commands run kb.baseline`: 最近基线 `7822 passed, 9 skipped in 145.367s`, coverage 99.6% (HEAD `e975c8e8`, "提交闸门")。当前 HEAD `a1baff719` 的 7842 passed 与基线同量级(+20: 3 条新守阵 + 期间提交增量)。
- 收集对账: `uv run python -m pytest tests --collect-only -q` → `7850/7997 tests collected (147 deselected)`, 等于 7842 passed + 8 skipped。

### 覆盖率数据位置与体量

- 实例根前缀(repo hash) = `9a9f891a`; 合并产物 = `<实例根>/cov`(后缀含本机 PID+随机串, 非固定路径)。复跑定位: `uv run python -c "import sys;sys.path.insert(0,'tests/unit');import _tmp_bootstrap as b;print(b._pick_root())"` 得 `.../auto-qb-tests/`, 取其中 `9a9f891a-*` 下 `cov`(按 mtime 取最新)。实测 **125,177,856 bytes (~119 MiB)**。
- 嵌套 run 已走独立实例根(同名前缀但不同 pid), 其小 cov 文件未污染外层合并产物。

### per-test context 对账机器判据(PASS)

脚本 `scripts/aggregate_test_context_lines.py::reconcile_contexts`, 纯函数 + `--self-test`, 判据 = 有非零 src arc 的 executed 用例 100% 有 per-test context(任一 `|run` / `|setup` / `|teardown` 阶段)。判据非 vacuous: `has_arcs` 亦取落进非 per-test 杂项 context(静态 `''` 排除)的 src arc, `--self-test` 注入该违规样本后断言 `arcs_but_no_context` 非空且退出码为 2。

| 指标 | 值 |
|---|---|
| executed(nodeid) | 7850 |
| contexts 总数 | 6657 (静态 `''` 1 + `\|run` 6231 + `\|setup` 386 + `\|teardown` 39) |
| per-test contexts(含各阶段) | 6656 (6657 - 静态 1) |
| per-test `\|run` contexts | 6231 |
| **有 arc 但无 per-test context(判据)** | **[] — 空, PASS(全量实跑; 红路径由 `--self-test` 注入违规样本复现)** |
| 无 per-test context 的用例(缺口) | 1616 (20.6%) |
| 仅 setup/teardown 落 arc(有 context, 非缺口) | 3 |
| orphan contexts(不在执行集) | [] |

缺口解释: 1616 个用例 fixture/测试体均未触达 src, coverage 的 `switch_context` 不落表(附件 B 1a「空上下文不落表」; E3b2 口径 2281 per-test contexts / 3098 executed, 缺口 26.4% 同因)。本轮缺口 20.6%, 方向与 E3b2 一致且更低。3 个 `setup/teardown-only` 用例仍有 per-test context(arc 落在 fixture 退出阶段而非 run 阶段), 不计缺口, 已逐一核对 context 行与 arc 数(631 / 625 / 9)。

### 按测试文件行集聚合 + JSON/gzip 体积

脚本 `scripts/aggregate_test_context_lines.py`(repo 根 `scripts/`, 纯函数优先, `--self-test` 通过)。
口径: branch 模式 `line_bits` 为空, 行集 = `arc.tono > 0` 落点正端点并集(只取 arc 落点, 不含 `fromno` 侧, 非 coverage.py `lines()` 双端点逐行口径; 按测试文件跨上下文/跨阶段取并集, 附件 B 1b); 静态 `''` 上下文(import 级覆盖)排除。

```
# 1) 采集(带 contexts; 不设 COVERAGE_FILE, 跑完从实例根只读)
uv run python -m pytest tests -q -n 8 --cov-context=test
uv run python -m pytest tests --collect-only -q > s1_collect.log
# 2) 定位合并产物 cov(见上节: _pick_root + 9a9f891a-* 按 mtime 取最新)
DB=$(uv run python -c "import sys;sys.path.insert(0,'tests/unit');import _tmp_bootstrap as b;print(sorted(b._pick_root().glob('9a9f891a-*'),key=lambda p:p.stat().st_mtime)[-1]/'cov')")
# 3) 聚合 + 机器判据(gzip<=2MB 且 arcs_but_no_context 为空 -> rc=0)
.venv/Scripts/python.exe scripts/aggregate_test_context_lines.py --db "$DB" --collect-log s1_collect.log --out s1_footprint.json
# 4) 判据红路径可复跑(纯函数注入违规样本 -> arcs_but_no_context 非空, 退出码 2)
.venv/Scripts/python.exe scripts/aggregate_test_context_lines.py --self-test
```

| 指标 | 值 |
|---|---|
| test_files | 265 |
| src_files | 208 |
| line_entries(测试文件×src 文件行集条目) | 237,461 |
| **JSON 裸字节** | **1,634,192 (~1.56 MiB)** |
| **gzip 字节** | **138,328 (~135 KiB)** |
| 每测试文件行集条目 min / median / mean / max | 1 / 789 / 896.1 / 3861 |
| top5 测试文件 | `test_web_relocate.py` 3861, `test_traffic_sample_store.py` 3186, `test_web_traffic_qb.py` 2987, `test_relocate_exec_jobs.py` 2971, `test_relocate_exec_run.py` 2954 |

P2 go 条件②(gzip ≤ 2MB 量级): **PASS** —— 135 KiB 远低于预算, 缓存进 git 无压力。该分布供 S2 回放选跑率与 P2 缓存设计复用。

### 范围外未动

未跑 `my-commit-flow.sync`; 无 commit / push / rebase / `taskkill`; 未写其它 clone; 未触 `config.yml` / `auto-qb-data/`; 未启动 S2–S7; 未跑 `kb.wrap`。分片收口(explicit file list, `--ignore` 对显式文件参数无效)未触发 —— 全量 contexts 一轮即绿。
