# 执行者 — run cce7a5ea participant 0

# 诊断裁决:`--cov-context=test` 全量面损坏 = **(c) 特定测试毒化**

开工:`commands run my-commit-flow.sync` → `同步成功 5b57ec86`(远端领先 3 笔已快进)。

毒源文件:**`tests/unit/test_covgate_boot.py`** 的两个嵌套 pytest 用例。规模阈值是假象——同一收集面(3111 vs 3098 用例)含毒源即死、剔除即活，负载/Defender/R: 盘全部排除。

## 各实验结果

| 实验 | 结果 | 关键数字与摘录 |
|---|---|---|
| E1 Defender 排除 | ❌ 权限不足 | `Get-MpPreference ExclusionPath` → `N/A: Must be an administrator to view exclusions`(非管理员读不到，按纪律未改；裁决不依赖它) |
| E2 全量+contexts+debug(2 跑) | ❌ 2/2 复现 | 226s/319s,rc=3,`4581 errors`,INTERNALERROR gw4;**8 worker 中 4 个(E2r1)与 8/8(E2r2)0 字节**;SQL debug 抓到全生命周期(见下) |
| E3 半仓 [a-m](3111 用例) | ❌ 死 | 337s,rc=3,`1522 passed, 2858 errors`,6/6 worker 文件 0 字节 |
| E4 毒源文件单独跑(12 用例) | ❌ 死(确证) | 357s,rc=3,`12 passed`+INTERNALERROR gw2,1 worker 0 字节 |
| E5 子集 12 文件(991 用例) | ✅ 活 | 76s,`991 passed`,零 DataError,rc=1 仅覆盖率闸(子集面预期) |
| E3b2 同规模翻转(a-m 显式剔除毒源，3098 用例) | ✅ 活(裁决关键) | 420s,`3097 passed, 1 skipped`,0 errors;合并产物 37.3MB 直读验证 **ctx=2282(2281 per-test)/arc=962,643 完整可用** |

## 机理链(每步代码/日志实证)

1. `test_gate_effective_under_xdist_dir_collection`(`tests/unit/test_covgate_boot.py:191`)嵌套 `pytest tests -k test_clock -n 2` **未清 addopts** → 继承 `--cov=src` → 嵌套 pytest-cov 激活；它继承 `COVERAGE_FILE=<实例根>/cov` 与同一实例根(`tests/unit/test_covgate_boot.py:154` 的单进程版同理)。
2. 嵌套 pytest-cov 启动即 `erase()`(pytest_cov/engine.py:260/310;xdist 面 engine.py:393 `data_suffix=True` 经 coverage/control.py `parallel=bool_or_none(data_suffix)` 传入,control.py:777 `erase(parallel=config.parallel)`)。
3. `CoverageData.erase(parallel=True)`(coverage/sqldata.py:915-933)按 `data_file + ".*"` **通配 glob 删除实例根下所有 `cov.*`**——外层 run 的 worker 数据文件连锅端；glob 竞态解释 E2r1 的 4 死 4 活(erase 瞬间已存在的文件死，晚建者幸存)。
4. 外层 worker 的 CoverageData 每对象**只查一次 schema**(debug 实证：17331 次 connect 仅 15 次良性 `coverage_schema` 异常)，文件被删后下次 connect 重建 0 字节空文件、直接查 context → `no such table: context` ×14219 → 每用例 DataError 级联 → xdist INTERNALERROR → combine 只剩静态数据(ctx=1/arc=14466/file=208,与 spike run3 产物逐字一致)。
5. **修正 spike 推测**：不是「首写失败」——debug 实证 db 健康写了 1-4 分钟(E2r2 有 554 次成功 context INSERT)后一次性全灭；也无任何 disk I/O error / database locked。

## (b) 分支问题的实测答案(方案分叉直接依据)

分片/采集跑**只要剔除毒源文件**，-n 8 + contexts 在 991 与 3098 规模全健康，per-test contexts 完整(E3b2 产物已验证)。全量 contexts 要用，处置是**测试改造**(非基建)：两个用例 spawn 嵌套 pytest 时清 `COVERAGE_FILE`/`TMPDIR` 或加 `-o addopts=`,让嵌套 run 不触碰共享实例根。附带坑:`--ignore` 对显式文件参数**无效**(E3b 实测)，排除必须用显式文件列表。

## 没验证什么 / 开放项

- E5 产物跑后 1 分钟被替换成 53KB 空库的肇事者**未归因**(E5 面内已排除 memory_bank_docs——其 "pytest" 是文档断言 token、subprocess 全是 monkeypatch 假件；最可能是某次 run 的孤儿嵌套 pytest-cov,推测未实证)。不影响裁决。
- run2 plain `cov` mtime 早于收尾 combine 的写入者、xdist 死 worker 重派导致的计数虚高，未深究(报告伪影)。
- E2r1/E2r2 的 err.log 为空属预期(coverage debug 走 stderr 被 pytest capture 吞掉，需 `COVERAGE_DEBUG_FILE` 直写)。

## 产物

全部日志与脚本在 `.zwork/spike-covctx-diag/`(7 轮跑的 `*.out/err.log`、`load.ps1`、`rthash.ps1`),13MB SQL debug 原件抢救至 `.zwork/spike-covctx-diag/evidence/`。**注意**:`diag-notes.md` 报告文件两次被 Safety Guard 以 approval-unavailable 拒绝落盘(沙箱写审批通道不可用)，按纪律未再重试——以上即完整报告内容，如需存档请在下一轮明示，我再落盘。