# 怎么跑测试

> 摘要: 跑全量的完整命令、工具 shell 必须设的 `TMPDIR`、耗时画像、WSL 侧复现 —— 以及"别并发跑"这类环境纪律。
> 触发: 跑测试, 全量, pytest, uv sync, TMPDIR, 覆盖率, 耗时, 并发, WSL, 图形化配置编辑器

## 命令

```bash
commands run env.sync                       # 依赖统一 uv 管理 (pyproject.toml + uv.lock); 首次 / 依赖变更后
commands run test.full                      # 全量 (pyproject [tool.pytest.ini_options] 已带 --cov=src --cov-report=term-missing --cov-branch)
commands run test.quick                     # 快速迭代; 提交闸门 (auto = true) 跑的就是这一档, 覆盖率基线另算
commands run test.one -- tests/unit/test_grouping_state.py      # 单文件
commands run test.one -- -k skip                          # 按关键词
```

- **当前基线数字** → [baseline.md](baseline.md)(口径段; 看数字 `commands run kb.baseline`); **逐次增量流水** → `testing/baselines/` 切片。
- `pyproject [tool.pytest.ini_options]`: `pythonpath = src`(env.sync 也会把项目 editable 装入 venv, 双保险), `testpaths = tests`, addopts 含覆盖率。
- **覆盖率闸只归全量, 且分平台**: 阈值**不在 `pyproject [tool.pytest.ini_options]` addopts**, 而在 `tests/unit/conftest.py::pytest_configure` —— Windows 99.5 / 其它平台 99.0(`COVERAGE_FLOOR_WIN` / `COVERAGE_FLOOR_OTHER`; **阈值权威 = 该常量**, 本行仅速览, 2026-11-05 起 88fc53f9 抬到现值)。它是对**全量收集面**设的门槛。`test.one`(单文件/筛选)已**内置 `--no-cov`**(2026-10-05, issue 26-10-05-0922-chore-pytest-cov-gate-test-one) —— 部分运行收集面小, 覆盖率必然远低于门槛, 不关闸就会把「用例全绿」打成覆盖率 FAIL(假红)。裸跑 `uv run pytest tests/unit/x.py -q` 仍会撞这条(需手工 `--no-cov`); 判据与处置见 [../pitfalls/testing/single-file-coverage-gate.md](../pitfalls/testing/single-file-coverage-gate.md), 分平台阈值为何必需见 [../pitfalls/testing/coverage-floor-platform.md](../pitfalls/testing/coverage-floor-platform.md)。

## ⚠️ `TMPDIR` 已内置在 task 里 —— 不要再手工加前缀

- **历史**: 工具 shell 的 `TMPDIR` 默认指向 `H:\Temp`, pytest 会在**会话结束的清理阶段**抛
  `PermissionError [WinError 5] … pytest-current`(**测试本身是过的**, 崩在符号链接的 `resolve` / `readlink`)⇒
  **退出码非 0**、提交闸门误判红。改 H 盘权限**无效**; 只改 `TMP` / `TEMP` 也无效(Python 的
  `tempfile` **先读 `TMPDIR`**); 只加 `--basetemp` 也不行(测试里直接用 `tempfile` 的仍落 H:)。
- **现在**: 前缀写在 `.commands/test/` 这个包里(`test.full` / `test.quick` / `test.one`),
  调用者**看不见也不用管** —— 这正是把命令收进包的价值: 不该靠每个人记得导出。
- ⚠ 手工加 POSIX 前缀 `TMPDIR=… cmd` 在本 shell **不生效**(实测 rc=1), 别再这么写。
- 完整判据与"治本解"见 [../pitfalls/testing/tmpdir.md](../pitfalls/testing/tmpdir.md)。

## 环境纪律

- **并行是默认**(`pyproject [tool.pytest.ini_options]` 的 `addopts = -n 8`, 2026-10-08 由 -n 4 上调(依据见 [parallel-run.md](../pitfalls/testing/parallel-run.md)), 需 dev 依赖 `pytest-xdist`): 全量带覆盖率
  **7.6s**(串行 `-n 0` 是 21s)。**单文件排查用 `-n 0`** —— 并行会慢在 worker 启动上。
  sidefx 台账已用 `workeroutput` 回传汇总(收尾打「(4 个并行 worker 汇总) … 越界 0 条」),
  所以「越界 0」这行不会消失; 覆盖率分支 partial 与串行差 1(219 vs 218)。
  ⚠ 既有说法"`FakeQbServer` 绑固定端口所以不能并行"**事实有误**(它用 `("127.0.0.1", 0)`)。
  样本与判据见 [../pitfalls/testing/parallel-run.md](../pitfalls/testing/parallel-run.md)。
- 测试**基本全部使用 Fake, 不连真实 qBittorrent**(随时可全量运行)。唯一例外是
  `test_local_qb_service.py` 与 `test_ui.py::test_connect_failure_throttles_logging`(走 `FakeQbServer`)。
- **耗时画像**: **当前数字以 [baseline.md](baseline.md) 为准, 本节只记量级与成因**(避免两处各自漂移)。
  2026-09-23 末态: **默认并行(`-n 4`)带覆盖率约 7.6s**; 串行 `-n 0` 约 **21s**
  (同日更早是 61s / 75s 量级)。Linux(WSL, ext4) 约 **12s** 量级(旧测)。
  ⚠ **单次数字没有意义, 报耗时必须带区间** —— 逐次实测集只在 [baseline.md](baseline.md) 里枚举一处。
  ❗**耗时曾被"每次文件操作的固定开销"支配**(不是 Python / 覆盖率): 初始态每次操作收
  **20ms(写)/ 43ms(删)** 的固定过路费(与数据量无关, 三块盘一致), 全量一次建 577 个临时目录 ⇒ 约 26s。
  **已由系统层排除项治好**(现 `mkdir` 0.13 / 写 0.21 / `remove` 0.16 / `rmdir` 0.14ms, 全部 <1ms)
  ⇒ 全量 **75s → 19.6s**。⇒ 这 3.8× 来自**环境**不是代码; 若哪天又变慢, **先按操作类型逐项复测**,
  并注意白名单**粒度**(只加项目子目录没用, 要按 Temp 目录加)。定位三步与探针见
  [../pitfalls/testing/perf-measurement.md](../pitfalls/testing/perf-measurement.md)。
- ⚠ **别用 `| tail -N` 接 pytest** —— 会缓冲到进程结束才出输出, 容易误判成卡死。
- ⚠ **别用"全量总时"判断某处优化省了多少** —— 会被别处抵消(实测: 守卫收尾从 4.7~9.0s 掉到 1.04s,
  总时却没降, 因为同一次跑里另一处冒出 10s)。收益一律看 `--durations` 里**目标条目本身**或 A/B 两次跑。
- ⚠ **有并发负载时测出的耗时一律是假的**(本机放大得特别狠: 同一份代码 62.87s ↔ 124.48s)。
- ⚠ 主循环节拍类用例用**真实睡眠**(0.05~0.6s)观测节拍, **不能用 mocked 时钟** ——
  时间不前进会导致"两条线都不到期"的死循环, 用例会**挂死而非失败**。
- 覆盖率现状: 总覆盖率**以 [baseline.md](baseline.md) 为准**(此处不抄数字); 低洼是 `ui.py`(GUI 本体真机冒烟不单测);
  近乎全绿(94%~100%): `config/impact.py` / `config/schema.py` / `logging.py` / `qbapi.py` /
  `registry.py` / `taskqueue.py` / `tracker.py`。

## WSL 侧复现(平台差异)

- **不要复用 Windows 建的 `.venv`**: 项目在 `/mnt/d/...`、`.venv` 是 Windows 侧 `commands run env.sync`
  建的(`Lib/` + `Scripts/`)时, WSL 的 uv 会判定环境不兼容并试图删掉重建 ⇒
  `error: failed to remove directory .venv/Lib: Input/output error (os error 5)`,
  而且可能把 Windows 侧的 venv 弄坏。
- **解法**: 给 WSL **单独指定环境目录** —— 先 `export UV_PROJECT_ENVIRONMENT=/tmp/aqb-venv`,
  再 `commands run env.sync` 与 `commands run test.full`
  (首次同步约几十秒, 之后 `/tmp` 里的环境可复用)。
- ⚠ **仓库副本要 `cp -r` 到 `~/` 下**(不要放 `/tmp`): 副本落在临时目录里会让 `test_sidefx.py` 的两条
  `is_temp_path` 类用例**假红**(实测 /tmp 副本 2 failed, 同代码挪到 `~/` 即 0 failed —— **不是回归**)。

## 客户机形态: 无本地 docker 引擎, testbed 走远程宿主机 (2026-11-28)

- **拓扑**: 宿主机 192.168.1.122 是唯一 docker 引擎面(Docker Desktop + `auto-qb-testbed` 常驻容器);
  客户机 clone 只装 docker CLI(winget `Docker.DockerCLI`), **不装 Docker Desktop/引擎**。
  2026-11-28 起为常规测试手段: 客户机上 `test.linux` / `test.linux-env` / `test.linux-e2e` /
  `test.linux-clean` / `mutants.*` 原样可跑 —— testbed 是 tar 推模式(容器零 bind mount, 实测
  `Mounts: []`), 代码面来自**运行方工作树**(含未提交 WIP), 不依赖宿主路径。
- **docker 就绪单点**: `linux_env.ensure_docker()`(五个 task 共用) —— CLI 缺席先探 winget 已知
  位置(旧会话 PATH 未刷新也认); 本机引擎不可达且未设 `DOCKER_HOST` 时自动回落远程宿主机
  (运行时打印 `[docker] 回落` 行)。换宿主机: 环境变量 `AUTO_QB_TESTBED_DOCKER_HOST` 覆盖,
  不动代码; 用户已显式设 `DOCKER_HOST` 时信它不二次回落。
- **宿主机侧一次性配置**(全部永久, 重启不丢): ①Docker Desktop 勾选 "Expose daemon on
  tcp://localhost:2375 without TLS" —— **只绑 127.0.0.1, 远程连不上**(netstat 应见
  `127.0.0.1:2375` 而非 `0.0.0.0`); ②portproxy 桥到外网卡(管理员): `netsh interface portproxy
  add v4tov4 listenaddress=192.168.1.122 listenport=2375 connectaddress=127.0.0.1
  connectport=2375` —— 存注册表永久, 依赖 IP Helper(iphlpsvc)服务, **宿主机改 IP 需重建规则**
  (`netsh interface portproxy show all` 查); ③防火墙入站放行 TCP 2375,**作用域限源 IP**
  (只放客户机网段; 全网段放行 = 2375 无认证无加密, 谁连上谁拿宿主机 root 级控制面)。
- **验证**: 客户机 `curl http://192.168.1.122:2375/_ping` 秒回 `OK` + `docker ps` 出宿主机容器
  列表; 非白名单设备(如手机同 WiFi)访问应不通 —— 两边都对, 限制才算落地。
- ⚠ **诊断口径**: 客户机视角 `connection refused` ≈ 引擎没监听外网卡(SYN 到了被 RST);
  timeout ≈ 防火墙丢弃。宿主机侧三件套(expose/portproxy/防火墙)按序核对。
- ⚠ **客户机 pytest 的实例根不走 Z:\R 映射盘**(2026-11-28 实测撤回, 判据单点
  [../pitfalls/testing/tmpdir.md](../pitfalls/testing/tmpdir.md)): 映射盘被 realpath 解析成 UNC ⇒
  产品卷语义/搬迁闸门片假红 + junction 不可建, 已从候选撤回并留守卫(Z: 永不入列)——
  实例根回落本地 %TEMP% 即正确; 内存盘共享只喂纯写面(real.seed 大种子 / sim root /
  真机搬迁 junction 探针)。

## 图形化配置编辑器测试

- `test_config_schema.py` —— UI 元数据与配置键 / 插件的**一致性守卫**(20 项): 顶层键 vs `KNOWN_CONFIG_KEYS`、
  各段子键 vs `KNOWN_*_KEYS`、插件表 vs `registry`、kind / optional / enum 形态自检。
- `test_config_writer_*.py` —— 结构化写回: 读取语义 / 校验拒绝不碰磁盘 / 注释与标量风格保留 / 增删键 /
  R 级回退 / 预览不落盘 / 有损数字串不被规范化。
- ❗**新增配置键或插件时必须同步 `config/schema.py`**, 否则守卫测试**直接失败**。
