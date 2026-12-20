# 客户机形态: 无本地 docker 引擎, testbed 走远程宿主机

> 摘要: 从 [testing/run.md](../run.md)「客户机形态」整节逐字外迁 (2026-12-20 cap 清零); 客户机只装 docker CLI、testbed 三面经远程宿主机引擎跑, 含拓扑 / 就绪单点 / 宿主机三件套 / 验证 / 诊断口径 / TMPDIR 实例根实证。以下正文逐字保留, 不压文案。
> 触发: docker, testbed, DOCKER_HOST, 远程宿主机, 2375, portproxy, 客户机, 回落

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
  `kb.pit show tmpdir`): 映射盘被 realpath 解析成 UNC ⇒
  产品卷语义/搬迁闸门片假红 + junction 不可建, 已从候选撤回并留守卫(Z: 永不入列)——
  实例根回落本地 %TEMP% 即正确; 内存盘共享只喂纯写面(real.seed 大种子 / sim root /
  真机搬迁 junction 探针)。
