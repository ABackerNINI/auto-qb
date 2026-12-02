# 26-11-28-test-remote-docker-testbed — 客户机远程 docker 回落: testbed 常规测试手段

**Status:** In Progress
**Added:** 2026-11-28 16:18
**Updated:** 2026-11-28 16:18
**Summary:** 客户机 clone 不装本地 docker 引擎, testbed 测试三面经 DOCKER_HOST 走远程宿主机 —— linux_env.ensure_docker() 单点自动回落, 客户机形态成为常规测试手段; 配方单点 run.md「客户机形态」
**Topics:** test-remote-docker-testbed
**Refs:** memory-bank/tasks/26-11-12-0225-test-linux-testbed.md, memory-bank/pitfalls/testing/tmpdir.md

## 本篇只回答

客户机(无本地 docker 引擎)怎么把 testbed 测试三面(pytest / e2e / 变异)跑起来, 以及这套远程回落如何固化为常规手段(代码单点、环境配置、文档口径)。宿主机侧的 testbed 架构本体(D4 推模式 / D1-D8 拍板)在 26-11-12-test-linux-testbed 档案, 本篇不复述。

## 原始请求

1. 客户机经 docker.txt 的 TCP 方式连接宿主机 Docker(192.168.1.122:2375), 先测试连接性。
2. (宿主机侧配合)防火墙放行 2375(「公用」档); netstat 证实 Docker Desktop 勾选框只绑 127.0.0.1 → 补 netsh portproxy 桥到外网卡 192.168.1.122:2375。
3. 问询 portproxy 持久性与局域网限制方案 → 拍板: 规则存注册表永久; 防火墙作用域限源客户机网段(192.168.110.0/24), portproxy 绑具体外网卡 IP。
4. 可行性问询: 在宿主机 docker 上跑 testbed 相关测试是否可行(注: 本机 Z:\R = 宿主机 R:\ 内存盘共享)→ 实测论证可行(容器零 bind mount, tar 推模式, 代码面来自运行方工作树)。
5. 拍板实施: 「将此方案作为常规的 docker 测试手段, 更改相关文档与代码。即如果机器没有 docker, 转而使用此方法探测」; 客户机用用户级 DOCKER_HOST 环境变量(不用 docker context, 本机不装本地引擎)。

## 思考过程与决策

- **可行性论证(实测)**: 远程 inspect 容器 `Mounts: []` / `Binds: null` —— testbed 容器零 bind mount, 代码传输 = tar 流推送(含未提交 WIP 与 .git), venv 用镜像内模板 + uv delta 补差; 脚本经 subprocess 调 docker CLI(CLI 天然认 DOCKER_HOST/context)⇒ 推流来源是「脚本在哪跑」而非「容器在哪」, 客户机工作树原样进远程容器。客户机 uv.lock hash8 与宿主容器镜像 tag 同源(48e6fda6), test.linux-env 远程跑即秒级 no-op。
- **回落语义拍板(实现前)**: CLI 缺席先探 winget 已知位置(旧会话 PATH 未刷新也认); 已设 DOCKER_HOST = 用户显式钉的目标, 不可达不二次回落(不改写用户 env); 未设且本机引擎不可达才自动回落(可经 AUTO_QB_TESTBED_DOCKER_HOST 覆盖, 命名随 AUTO_QB_TESTBED_HUB_MIRRORS 先例); 回落失败还原环境变量。linux_clean 需要 daemon 未起也出降级报告 → require_engine=False 降级面(旧行为不变)。
- **探测点收敛**: 五个 testbed task(test.linux / -env / -e2e / -clean / mutants)各自有一份 `shutil.which("docker")` 拷贝, mutants 已跨包 import linux_env ⇒ helper 落 linux_env.py 单点, 五处调用点全替换, 删无用 import。
- **Z:\R 口径合流**: 实施中途 sync 撞远端 4ae7f554(另一 clone 实测 Z:\R 作 pytest 实例根 187 failed 已撤回并留守卫)⇒ tmpdir.md 冲突区按「代码 > memory-bank」取远端实证版本, 弃本侧重复警告; run.md「客户机形态」的 TMPDIR 警告改引实证口径(realpath→UNC 假红 + junction 不可建; 内存盘共享只喂纯写面)。
- **评审裁决**: 全能档单子代理两轮; 轮 1 唯一发现 = nit(诊断行 netstat 端口硬编码 2375, 与 curl 行在覆盖端口时矛盾)→ 引文过检后当场修(_target_port 从目标 URL 解析, 缺省/解析失败回 2375 + 守阵), 轮 2 零 actionable 收口。
- **AGENTS.md 不动**: 实施时仅 16 字符余量, 任何条款都会破 8000 硬上限 ⇒ 发现性问题走 run.md/collaboration.md 承载, AGENTS.md 原文保持。

## 实现计划

1. linux_env.py 落 docker 就绪单点: 常量(REMOTE_DOCKER_HOST_ENV/DEFAULT/WINGET_CLI_GLOB/DOCKER_PROBE_TIMEOUT_SECONDS) + `_docker_cli_available()`(PATH → winget 已知位置, 命中把目录前插子进程 PATH) + `_engine_reachable()`(docker version 带 timeout 兜悬挂) + `ensure_docker(require_engine=True)` 三分支(CLI STOP / 显式 DOCKER_HOST FAIL / 自动回落成功行与失败还原)+ `_target_port()`(诊断行端口从目标解析)。
2. 五个调用点替换: linux_ci.py / linux_e2e.py / linux_clean.py(require_engine=False) / linux_env.py main / mutants.py(raise Fail 引用上方明细行), 删四处无用 `import shutil`。
3. 守阵: test_linux_ci.py 新增 12 条(全桩不碰真 docker, 跨平台双文件名造 winget 树), docstring 测试计划同步。
4. 文档: run.md 新章节「客户机形态」(拓扑/单点/宿主机三件套/验证/诊断口径/TMPDIR 实证警告); collaboration.md 拓扑条目; tmpdir.md 冲突合流; config.toml test.linux-env note 补回落说明。
5. 真机 E2E: 客户机裸 shell(PATH 无 docker 于旧会话 / DOCKER_HOST 未设)跑 test.linux-env(回落行 + 秒级 no-op)与 test.linux-clean 演练(require_engine=False 面枚举远程)。
6. 闸门: test.pkg 全绿(含远端合并面), test.full 重钉基线。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| 1 | ensure_docker 单点 + 五调用点替换 + winget/timeout 探针 | Done(2026-11-28) |
| 2 | 守阵 12 条 + 测试计划同步 | Done(2026-11-28) |
| 3 | 文档四面(run.md/collaboration.md/tmpdir.md/config.toml) | Done(2026-11-28) |
| 4 | 真机 E2E(test.linux-env / test.linux-clean 裸 shell 回落) | Done(2026-11-28) |
| 5 | 评审两轮(轮 1 nit 修, 轮 2 零 actionable) | Done(2026-11-28) |
| 6 | test.full 基线切片重钉 | Done(2026-11-28) |
| 7 | 客户机用户级 DOCKER_HOST 环境变量(setx, 本会话已验证; 新终端自动生效) | Done(2026-11-28) |
| 8 | 防火墙规则作用域限源 IP 的实证(非白名单设备访问应不通) | Open(宿主机侧由用户执行, 配方在 run.md「客户机形态」) |

## 进度日志

### R0 · 立档 (2026-11-28)

- 连通性排障全程: ping/SMB 对照/三种工具误差分型/docker CLI(winget)定位 → 定位为 Docker Desktop 勾选框只绑回环 + 防火墙未放行; 用户宿主机侧补 portproxy + 防火墙后全链路通(_ping 200 / docker ps 出宿主容器列表)。
- 可行性实测四件: 容器零挂载 / CLI=subprocess 调用面 / uv.lock hash8 同源 / 远程 exec 通。
- 实施: ensure_docker 单点落 linux_env.py, 五调用点替换, 守阵全桩化; 中途 sync 快进 e90267a1→064a5700(远端 12 笔, 含 Z:\R 实测撤回), tmpdir.md 冲突按远端实证口径合流, mutants.py/config.toml 自动合并核验无损。
- 验证: test.pkg 全绿(合并树, 数字见 kb.baseline); 真机 E2E 两面(裸 shell 回落 + 远程枚举)通过; ship.gate 预跑全绿; 评审两轮收口(修 1 入池 0, 检 1/1, 轮 2)。
- 客户机环境: DOCKER_HOST 用户级钉 tcp://192.168.1.122:2375(setx 落地)。
- 本批改动随本专题入库; 真机轨准入(qB 真执行/真文件系统)不适用 —— 本批是测试基建, 其「真机面」即上述 E2E(对真实宿主机引擎跑通)。

- 2026-11-28 08:27 客户机远程 docker 回落落地: ensure_docker 单点+五调用点替换+守阵 12 条+客户机形态文档四面+真机 E2E 两面(回落/远程枚举)
