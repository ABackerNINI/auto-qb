# Third-Party Notices — vcpkg offline snapshot

本目录是 `auto-qb-cpp` 的受控离线依赖快照，锚定 vcpkg baseline `989f06315183e19eab89fec6727d81442cc5a413`。

- `registry-989f0631.tar.gz`：从该 baseline commit 导出的 vcpkg `ports/` 与 `versions/` 元数据归档（Microsoft Corporation，MIT，见 vcpkg `LICENSE.txt`），按需解压到机器共享缓存，不入库展开目录。
- `overlay-ports/`：10 个离线 portfiles，版本与 manifest 的 6 条 overrides 及 baseline 对齐。
- `downloads/`：对应源码归档与 vcpkg 补丁（展开的工具缓存不入库）。
- `vcpkg-configuration.template.json`：离线 registry 配置模板，`<REGISTRY_CACHE>` / `<OVERLAY_PORTS>` 由 `cpp.doctor` 在机器缓存物化，避免仓库内出现机器相关绝对路径。
- `installed-x64-windows-release.tar.gz`：同一 baseline `989f0631…` 与 6 条 overrides 构建出的 Windows x64 Release 预编译依赖树归档（展开后含 `bin/`、`include/`、`lib/`、`share/`，不含 `debug/`、`tools/`、`*.pdb` 与 6 个 `*-debug.cmake` 导入配置，故仅供 Release 离线路径使用），由 `cpp.doctor` 按需解压到机器共享缓存，仅用于本机无法获取 vcpkg 构建期工具归档时的 Windows x64 离线安装路径；在线/CI 仍走 `src-cpp/vcpkg.json` 从源码构建，版本权威不变。`simdjson` 部分由 `src-cpp/tools/build/refresh_offline_snapshot.py` 离线重做：版本取自 manifest，源码归档先与 registry portfile 的 SHA512 对齐，再按同一 portfile 的 CMake 选项构建并复刻其安装后处理（CMake 配置位于 `share/simdjson/`，与在线 vcpkg 安装树同布局），最后确定性重打归档并全量重算 `SHA256SUMS`。
- `SHA256SUMS`：上述全部文件的 SHA256 清单（相对本目录）；校验不符应 fail-fast。

## 宽松许可运行期/链接期依赖

| 组件 | 版本 | 许可 | 归档 |
| --- | --- | --- | --- |
| spdlog | 1.17.0 (port-version 1) | MIT | `gabime-spdlog-v1.17.0.tar.gz` |
| fmt | 12.2.1 | MIT | `fmtlib-fmt-12.2.1.tar.gz` |
| CLI11 | 2.7.2 | BSD-3-Clause | `CLIUtils-CLI11-v2.7.2.tar.gz` |
| rapidyaml (ryml) | 0.16.0 | MIT | `biojppm-rapidyaml-v0.16.0.tar.gz` |
| c4core | 0.6.0 | MIT AND BSD-2-Clause AND BSL-1.0 | `biojppm-c4core-v0.6.0.tar.gz` |
| cpp-httplib | 0.72.0 | MIT | `yhirose-cpp-httplib-v0.72.0.tar.gz` |
| brotli | 1.2.1 | MIT | `google-brotli-v1.2.1.tar.gz` |
| nlohmann-json | 3.12.0 (port-version 2) | MIT | `nlohmann-json-v3.12.0.tar.gz` |
| simdjson | 5.5.0 | (Apache-2.0 OR MIT) AND BSL-1.0 AND BSD-3-Clause | `simdjson-simdjson-v5.5.0.tar.gz` |

上述组件均属 MIT / BSD / BSL 宽松许可；正式发行包需随附对应上游版权与许可全文（以源码归档内 LICENSE 为准）。`installed/x64-windows/bin/` 内的运行期 DLL（`brotlicommon.dll`、`brotlidec.dll`、`brotlienc.dll`、`fmt.dll`、`simdjson.dll`、`spdlog.dll`）即由上表同源归档编译产出，许可与对应上游一致；`brotli` 的 Brotli 源码及其 CMake 封装另含 BSD-3-Clause / MIT 声明，详见 `share/*/copyright` 与上游 LICENSE。

`simdjson` 的许可由多部分组成：主体 `LICENSE`（Apache-2.0）与 `LICENSE-MIT`（MIT），`src/to_chars.cpp` 含 Zmij 声明（MIT 或 BSL-1.0），`include/simdjson/nonstd/string_view.hpp` 为 BSL-1.0，`include/simdjson/internal/instruction_set.h` 为 BSD-3-Clause；完整文本见源码归档内对应文件。

## 构建期工具与辅助 port（不入发行包）

以下条目只用于 vcpkg 构建阶段，不作为运行期 DLL 或发行包内容分发：

- `vcpkg-cmake` (2026-12-15)、`vcpkg-cmake-config` (2026-07-21)：MIT，vcpkg 构建辅助 port。
- `fmt-backport-4813.patch`、`spdlog-backport-3541.patch`、`spdlog-backport-3543.patch`：vcpkg 上游回移植补丁，对应 MIT 项目。
- `msys2-mingw-w64-x86_64-pkgconf-1~2.5.1-1-any.pkg.tar.zst`、`msys2-msys2-runtime-3.6.5-1-x86_64.pkg.tar.zst` 及 `downloads/tools/msys2/3e71d1f8e22ab23f/`：MSYS2 / Cygwin pkgconf 构建期工具链（含 GPL/LGPL 等组件），**仅构建期使用，严禁打包进发行 zip**。
- `cmake-2db93235c6c3e53aac09a99e106f0a26ba4ef007.zip`、`debugbreak-328e4abca3384cbd0a69e70f263cc7b2794bff09.zip`、`fast_float-34164f547b7df3f5d794ff67e9f885c36819ebfc.zip`：vcpkg 构建期工具/辅助源码，不入发行包。

`https` feature 依赖的 OpenSSL（Apache-2.0）不在离线快照中；显式启用该 feature 时需自行提供在线/本地 OpenSSL 端口与其许可声明。

## 以源码入库的依赖（`tools/global-traffic-monitor-cpp/vendor/`）

以下组件由 gtm-c++ 工具（`tools/global-traffic-monitor-cpp/`）以源码形式入库，供其离线构建使用。它们不属于 vcpkg 离线快照，不进 `auto-qb-cpp` 发行包，也不在本目录的 `SHA256SUMS` 内（该清单只覆盖本目录）。入库文件与上游发布版逐字节相同，逐文件的 blob id 与 sha256 见 `tools/global-traffic-monitor-cpp/vendor/README.md`。

| 组件 | 版本 | 许可 | 源码位置 |
| --- | --- | --- | --- |
| krabsetw | master `d71d74e12ae7`（上游无 tag、无 release） | MIT | `tools/global-traffic-monitor-cpp/vendor/krabsetw/`（许可全文 `LICENSE`） |
| cpp-httplib | 0.72.0（`v0.72.0`） | MIT | `tools/global-traffic-monitor-cpp/vendor/cpp-httplib/`（许可全文 `LICENSE`） |
| nlohmann-json | 3.12.0（`v3.12.0`） | MIT | `tools/global-traffic-monitor-cpp/vendor/nlohmann-json/`（许可全文 `LICENSE.MIT`） |
| doctest | 2.5.3（`v2.5.3`） | MIT | `tools/global-traffic-monitor-cpp/vendor/doctest/`（许可全文 `LICENSE.txt`） |
