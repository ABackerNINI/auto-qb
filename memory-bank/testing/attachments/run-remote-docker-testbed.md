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

## C++ Linux CI 复验容器 `auto-qb-cpp-linux-verify` (2026-12-26)

> 用途: 在本机复现 `.github/workflows/ci.yml` 的 `cpp-skeleton`(ubuntu-24.04 / GCC 13)与
> `cpp-coverage` 两 job, 用与本地 `cpp.verify` 同一份 `tools/build/` 脚本跑 Linux 端;
> 与 Python 测试三面专用的 `auto-qb-testbed` 容器分开, 互不污染。
> 触发: C++ Linux CI, GCC 13, cpp.verify, vcpkg, VCPKG_ROOT, auto-qb-cpp-linux-verify

- **容器**: 独立常驻容器 `auto-qb-cpp-linux-verify`, 基底 `auto-qb-testbed:48e6fda6`
  (Ubuntu 24.04.5, 与 CI `ubuntu-24.04` 对齐); 启动 `docker run -d --name
  auto-qb-cpp-linux-verify auto-qb-testbed:48e6fda6 sleep infinity`。容器直连 GitHub,
  无需代理(与本机 Windows 需付费代理形成对照)。
- **一次性工具链**(对齐 CI: apt 装 ninja/g++-13/gcc-13/libssl-dev, runner 预装 cmake/pkg-config):
  `DEBIAN_FRONTEND=noninteractive apt-get install -y ninja-build g++-13 gcc-13 libssl-dev
  cmake pkg-config curl zip unzip tar` (缺 `zip/unzip` 时 `bootstrap-vcpkg.sh` 直接报
  `Could not find zip`)。
- **vcpkg baseline**: `git clone -q https://github.com/microsoft/vcpkg.git /tmp/vcpkg &&
  git -C /tmp/vcpkg checkout 989f06315183e19eab89fec6727d81442cc5a413 &&
  /tmp/vcpkg/bootstrap-vcpkg.sh -disableMetrics` (与 `src-cpp/vcpkg.json` 的
  `builtin-baseline` 同源; 实测 tool 版本 2026-11-30-43a535d19973ad34883828ded8ccac274e6905ed)。
- **代码面**: tar 流推送运行方工作树(含未提交 WIP)到 `/root/auto-qb-cpp-verify`, 排除
  `src-cpp/build`、`src-cpp/vcpkg_installed`、`src-cpp/vendor`、`__pycache__`:
  `tar -cf - --exclude=... src-cpp src pyproject.toml | docker exec -i
  auto-qb-cpp-linux-verify bash -lc 'mkdir -p /root/auto-qb-cpp-verify && tar -xf - -C
  /root/auto-qb-cpp-verify'`。容器零 bind mount, 与 `test.linux` 同口径。
- ⚠ **VCPKG_ROOT 注入坑**: Docker Desktop 会向 `docker exec` 自动注入宿主
  `VCPKG_ROOT=C:/Users/movef/AppData/Local/Temp/vcpkg`, 且 `docker exec -e
  VCPKG_ROOT=/tmp/vcpkg` **不生效**(doctor 报「找不到 vcpkg」)。必须用命令内行内赋值:
  `VCPKG_ROOT=/tmp/vcpkg python3 tools/build/verify.py --preset linux-release --online
  --parallel 2`。
- **CI 同款命令**: `cpp-skeleton` 即上述 `verify.py --preset linux-release --online
  --parallel 2`(7 步: doctor/configure/build/ctest/verify_golden/dependency_guard/version_smoke);
  `cpp-coverage` 为 `doctor.py --preset linux-release --online` →
  `configure.py --preset linux-release --online -- -DCMAKE_BUILD_TYPE=Debug
  -DAUTO_QB_ENABLE_COVERAGE=ON` → `build.py` → `test.py` →
  `cmake --build build/linux-release --target coverage-gate`。
- **口径与边界**: 容器内改动只用于探明问题, **交付修复必须落主仓**; 该容器可在提交前
  预验 Linux 端, 但不替代 GitHub Actions 上传的 `env.json` artifact 对账与真实 CI 放行。

## cpp e2e ELF 预置(2027-01-01)

> 用途: `test.linux-e2e --backend cpp` 在 `auto-qb-testbed` 容器内跑原生 C++ 二进制 e2e;
> ELF 不烘焙进 testbed 镜像, 需先在 verify 容器构建后拷入 testbed 固定路径。
> 触发: test.linux-e2e --backend cpp, E2E_CPP_EXE, /opt/auto-qb-linux/auto-qb, cpp_ui_harness

- **产物来源**: verify 容器 `auto-qb-cpp-linux-verify` 内 `src-cpp/build/linux-release/auto-qb`
  (随 `cpp.verify` / `verify.py --preset linux-release` 构建); 动态依赖仅 libssl/libcrypto/
  libstdc++/libgcc/libc, testbed 镜像齐备, 无需另拷 vcpkg 产物。
- **拷入固定路径**: 宿主经 docker CLI 两跳 tar 流(无宿主 tar/python 入 PATH 时可走 tarfile 流式):
  `docker exec auto-qb-cpp-linux-verify tar -cf - -C <build-dir> auto-qb | docker exec -i
  auto-qb-testbed tar -xf - -C /opt/auto-qb-linux && chmod +x /opt/auto-qb-linux/auto-qb`。
  固定路径 = `.commands/test/scripts/linux_e2e.py::CPP_EXE_DEFAULT`, 经 `E2E_CPP_EXE` 传给
  `scripts/cpp_ui_harness.py`; 该路径缺失/不可执行时 task 以 rc 27 在推代码前响亮失败。
- **复跑**: `commands run test.linux-e2e --backend cpp`(默认 `--backend python`, 桩档不变);
  代码快照/venv/node_modules 接挂与 Python 桩档同一套, 差异仅后端选择 env 与 ELF 前置校验。
- **边界**: ELF 是 Linux release 产物, 换架构/ glibc 后须重新构建拷入; 镜像重建(test.linux-env)
  会清空 `/opt/auto-qb-linux`, 需按上述重拷。
