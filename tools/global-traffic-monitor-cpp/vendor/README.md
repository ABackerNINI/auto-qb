# vendor/：入库的第三方库源码

四个库按上游发布版的原始文件入库，一个字节不改；构建只读本目录，不联网拉依赖。不要改本目录里的文件；升级按下文整文件替换。

## 组件与钉住的版本

| 组件 | 目录 | 版本 | 上游提交 | 许可 | 文件数 | 行数 |
| --- | --- | --- | --- | --- | --- | --- |
| [krabsetw](https://github.com/microsoft/krabsetw) | `krabsetw/` | 无（上游没有 tag，也没有 GitHub release；钉 master 上的提交） | `d71d74e12ae7df09f6353e664bade9328fe09031` | MIT，`LICENSE` | 36 | 9,018 |
| [cpp-httplib](https://github.com/yhirose/cpp-httplib) | `cpp-httplib/` | `v0.72.0` | `573302761d94ac186b892938e112fec4e337f6da` | MIT，`LICENSE` | 2 | 26,227 |
| [nlohmann/json](https://github.com/nlohmann/json) | `nlohmann-json/` | `v3.12.0` | `55f93686c01528224f448c19128836e7df245f72` | MIT，`LICENSE.MIT` | 2 | 25,547 |
| [doctest](https://github.com/doctest/doctest) | `doctest/` | `v2.5.3` | `2d0a9359a60c51affe2a9bebb1be1dca47868151` | MIT，`LICENSE.txt` | 2 | 9,169 |

合计 42 个文件、69,961 行。版本是 2026-12-27 当天 api.github.com 的 `releases/latest`（krabsetw 没有发布，取 master 头）。

- krabsetw 的 35 个头文件原与实验件 `tools/etw-lan-bucket/vendor/krabs/` 的 blob 完全相同（历史同源留痕）；实验件已按 D28 于 2026-12-31 移除，不要按该路径查找。
- 许可登记在 `src-cpp/vendor/vcpkg-offline/THIRD-PARTY-NOTICES.md`「以源码入库的依赖」一节。

## 纳入方式

每个组件目录内，文件路径与上游相同。入库的是上游提交里该路径的 blob 原始字节（`git cat-file blob`），没有经过转换或编辑。入库后的 blob 等于上游 blob，靠的是上级目录 `.gitattributes` 里的 `vendor/** -text`：四个组件目录下的文件进出都不做行尾转换，将来升级进来的上游 blob 即使带 CRLF 也不会在 `git add` 时被归一。`vendor/README.md` 是手工维护的第一方文件，不在这条规则里，行尾照常归一成 LF。当前 42 个上游 blob 都是 LF 行尾、无 BOM、普通文件（mode 100644）。

只取构建用得到的文件：krabsetw 是入口头 `krabs/krabs.hpp` 加它直接或间接包含的 34 个头（其中 7 个在 `krabs/testing/`，入口头自己就包含它们），以及许可文件；另外三个库各只要单头文件和许可文件。krabsetw 的头文件只依赖 Windows SDK 与 CRT，不需要 WIL。

## 构建接入

| 组件 | 头文件目录（相对本目录） | 包含写法 |
| --- | --- | --- |
| krabsetw | `krabsetw/` | `#include "krabs/krabs.hpp"` |
| cpp-httplib | `cpp-httplib/` | `#include "httplib.h"` |
| nlohmann/json | `nlohmann-json/single_include/` | `#include <nlohmann/json.hpp>` |
| doctest | `doctest/` | `#include "doctest/doctest.h"` |

- krabsetw 必须带 `UNICODE` 和 `_UNICODE` 编译，否则 `krabs/kt.hpp` 第 108 行 `return KERNEL_LOGGER_NAME;` 编译失败（C2440）；已移除的实验件当年也是这么编的。
- 用 `/utf-8` 编译，否则代码页 936 下 `httplib.h` 会报 C4819。
- `/W4` 下第三方头只有一条告警：`httplib.h` 第 18771 行 C4127。建议把本目录当外部头（`/external:I` 加 `/external:W0`）。
- 链接库由头文件里的 `#pragma comment(lib, ...)` 自带：krabsetw 是 `advapi32`、`ole32`、`tdh`、`ntdll`、`comsuppw`，cpp-httplib 是 `ws2_32`。
- 不定义 `HTTPLIB_OPENSSL_SUPPORT` 和 `HTTPLIB_ZLIB_SUPPORT`：控制面是回环地址上的明文 HTTP。
- 2026-12-27 实测（MSVC 14.38.33130，`/MT /std:c++20 /EHsc /W4`）：四个库各写一个探针，另把四个库放进同一个翻译单元，全部编译、链接、运行通过；`/permissive-` 下结果相同；生成的 exe 只依赖系统 DLL，没有 CRT DLL。

## 核对

日常核对用仓库里的守卫，离线、不联网。改了 `tools/global-traffic-monitor-cpp/`、`src-cpp/vendor/` 或 `src-cpp/tests/` 时提交闸门自动跑它；平时手动跑 `commands run test.cpp-vendor`。CI 的两个系统 job 也会跑到它。

它读本文件的两张表和 `src-cpp/vendor/vcpkg-offline/THIRD-PARTY-NOTICES.md` 的登记行，任何一条不成立就红：

- 清单里的每个文件都在；`git hash-object --no-filters` 等于「上游 blob」；sha256 相符；按当前行尾属性 `git add` 会存下的 blob 也是同一个。
- 四个组件目录里的文件与清单完全相同，目录里没有符号链接；`vendor/` 顶层只有 `README.md` 和四个组件目录。
- 暂存区和 HEAD 里 `vendor/` 下已入库的条目（首笔提交前为空）都是普通文件、都在清单里（`README.md` 除外）、blob 与清单相同。
- 组件表的「行数」「文件数」和「合计」行与文件本身一致。
- 登记行与组件表是同一批组件，括号前的版本、许可类型、钉住的 tag 或提交都相同；每行写的组件目录和许可文件都在。
- 行尾属性：四个组件目录下不做行尾转换，`vendor/README.md` 和目录内其余文本文件为 LF，`.cmd`、`.bat` 为 CRLF，五类二进制扩展名（含入库的 `.exe`）不做转换。

要与上游本身对账（比如核对表里的提交号）时，把下面整段存成脚本，在仓库根目录用 Git Bash 执行。需要联网。脚本从组件表读出每个组件的提交，四个组件逐一比对，失败会累计，退出码非零就是有不一致（tag 已不指向表里提交的组件直接判红，只有 master 允许按提交号取回）：

```bash
#!/usr/bin/env bash
# 与上游对账（需要联网）。在仓库根目录执行：bash <本脚本>。退出码非零 = 有不一致。
# U（放上游克隆的仓库外目录）与 V（vendor 目录）可用环境变量覆盖。
U="${U:-$HOME/gtm-cpp-up}"; V="${V:-tools/global-traffic-monitor-cpp/vendor}"; rc=0

# 组件表（第三列目录、第四列版本、第五列提交）-> "tag 或 master 提交 上游地址"
plan() {
  awk -F'|' -v d="$1" '{
    p = $3; gsub(/[` \/]/, "", p); if (p != d) next
    ref = "master"; if (match($4, /`[^`]+`/)) ref = substr($4, RSTART + 1, RLENGTH - 2)
    c = $5; gsub(/[` ]/, "", c); u = $2; sub(/^.*\(/, "", u); sub(/\).*$/, "", u)
    print ref, c, u; exit
  }' "$V/README.md"
}

verify() {  # $1 = 组件目录，其余 = 原样镜像的上游路径
  local n=$1; shift
  local ref commit url
  read -r ref commit url <<< "$(plan "$n")"
  if [ "${#commit}" != 40 ]; then echo "$n: 组件表里找不到提交" >&2; rc=1; return; fi
  if [ ! -d "$U/$n/.git" ] && ! git clone --quiet --depth 1 --no-tags --single-branch --branch "$ref" "$url" "$U/$n"; then
    echo "$n: 克隆失败" >&2; rc=1; return
  fi
  # 克隆按 tag 或 master 取，钉住的是提交。HEAD 不同时：只有 master 允许按提交号取回（它本来就会前进）；
  # tag 必须仍指向表里的提交，否则「版本」列与「上游提交」列已经对不上
  if [ "$(git -C "$U/$n" rev-parse HEAD)" != "$commit" ]; then
    if [ "$ref" != master ]; then
      echo "$n: tag $ref 已不指向表里的提交 $commit" >&2; rc=1; return
    fi
    git -C "$U/$n" fetch --quiet --depth 1 origin "$commit" && git -C "$U/$n" checkout --quiet --detach FETCH_HEAD \
      || { echo "$n: 取不到提交 $commit" >&2; rc=1; return; }
  fi
  [ "$(git -C "$U/$n" rev-parse HEAD)" = "$commit" ] || { echo "$n: 上游提交不符" >&2; rc=1; }
  diff <(git -C "$U/$n" ls-tree -r HEAD -- "$@" | awk -F'\t' '{split($1, a, " "); print $2, a[3]}' | sort) \
       <(cd "$V/$n" && find . -type f | sed 's#^\./##' | sort | while read -r f; do echo "$f $(git hash-object --no-filters "$f")"; done) \
       || { echo "$n: 与上游不一致" >&2; rc=1; }
}

mkdir -p "$U"
verify krabsetw LICENSE krabs/krabs.hpp krabs/krabs
verify cpp-httplib LICENSE httplib.h
verify nlohmann-json LICENSE.MIT single_include/nlohmann/json.hpp
verify doctest LICENSE.txt doctest/doctest.h
[ "$rc" = 0 ] && echo "四个组件均与上游一致"
exit "$rc"
```

下表的 sha256 是文件原始字节的 SHA-256，可用 `sha256sum <文件>` 对照。

## 升级

1. 查新版本：`curl -s https://api.github.com/repos/<owner>/<repo>/releases/latest | grep tag_name`；krabsetw 用 `git ls-remote https://github.com/microsoft/krabsetw HEAD` 取 master 提交。
2. 按「核对」取到新提交，确认许可文件名和许可类型没有变。
3. 用新提交的 blob 覆盖本目录里的同名文件，文件清单有增减时同步增减，路径保持与上游相同。取原始字节的命令：`git -C <上游克隆> cat-file blob <提交>:<路径> > <本目录里的目标文件>`。
4. 跑守卫和上游对账脚本，更新本文件的两张表，以及 `THIRD-PARTY-NOTICES.md` 的登记行。改了登记文件就要重算它在 `SHA256SUMS` 里那一行，然后重跑 `cpp.doctor --offline` 刷新 `env.json` 里记着的 `snapshot_sha256`，再跑 `cpp.doctor --check`。必须带 `--offline`：不带参数的 `cpp.doctor` 在能联网的机器上会改走在线模式，哈希没有刷新，离线快照用户的构建被悄悄切到 GitHub registry。
5. 自 exe 与 `manifest.json` 入库后（构建件在后续批次入库）才适用：每次升级重新构建它们，并与源码放进同一个提交，入库的二进制才能对上当前源码。

## 文件清单

路径相对组件目录，与上游路径相同。

### krabsetw（36 个文件）

| 路径 | 上游 blob | sha256 |
| --- | --- | --- |
| `LICENSE` | `a369f2b524edf4df6b8b57b7ceb224b176ebe1f4` | `7596e68bbc129bf55e3d7cf97cf03327a12634bcb60809ba4d38e2f06de6734f` |
| `krabs/krabs.hpp` | `e7af8761aae3d16ef95fab19712bc6a0af872f54` | `24d192e1cadc329e6512a3e5cf51063be71085b784e93b27a106cea33422a290` |
| `krabs/krabs/client.hpp` | `010d9d3baa7ddc3cb56c115f58bbd2a979b6edf4` | `0acc19b9a69fe71dbf521202303d1af26f83d6b19679f4b7ed67dbf1d46ff6df` |
| `krabs/krabs/collection_view.hpp` | `be301a929b6a408b7fe9d3c226bfeb583102f1a9` | `3ca2f007dd13bd61931f81919f59e99213908a158ef74f71423288addd8455a0` |
| `krabs/krabs/compiler_check.hpp` | `85227a7e9e2f76af0bcfe6dbd72eb8690e8e5a95` | `442023b9de532c69a266040dc6d0e569022a7713ffb034d1616c9e8a53a2b076` |
| `krabs/krabs/errors.hpp` | `046fbb1182a6dcf553bd7920472d618e586cd92b` | `c1cde2b36352e5891dae3f0eb2895cef2572ebd078a64500e8502fb7770e65de` |
| `krabs/krabs/etw.hpp` | `3fccf2fef4a80d02d75cf84f4d7070452c33db87` | `ab0403709eea5c898b300117b2cc8750e647f5eaff81e47607c0731eee134a4b` |
| `krabs/krabs/filtering/comparers.hpp` | `31d106dc4663d8d864fd1f9e3715fad9ed3a0652` | `01ee015ddaa708f8c60cd11c1f4178a5c69fb58f33d589f4340c908f51ed5988` |
| `krabs/krabs/filtering/event_filter.hpp` | `3d414ef41802f6e0d48d7518891274fbc371ba4d` | `2d146572eed5d42c66193e18dd912a0c8543c2d760bae61c74092822fe34d3fd` |
| `krabs/krabs/filtering/predicates.hpp` | `2f6803020bebdfaeabac9aa4ef06d247e782cf65` | `ba25a40ef1039f3a50dc77cb0eead639caed17dc88f11511961179a568a9deb5` |
| `krabs/krabs/filtering/view_adapters.hpp` | `f12152eb2bd537163c1e262b91caf4501e91576a` | `831790160a3368a10b46f0457d85c6d1f69a41f2366e5290499b23f4b83c1b3a` |
| `krabs/krabs/guid.hpp` | `1ecf207d605161c67a6cd3d7f0261786c78ff35e` | `ec881832c42295c7df40ea48ee07d1ac3b5eaeab559ac812b3a4b7cc6bf1a927` |
| `krabs/krabs/kernel_guids.hpp` | `47b3ec56fa68f7df497faf9f5ac71ccf5745b2f6` | `a8520432f5e139c432adeffe86bf40d13a62871c5e77e9c94a43cb1ce31ed7d1` |
| `krabs/krabs/kernel_providers.hpp` | `d82904856d40fc80a88b4364b5420cd628a8d5f4` | `ffc4dc575d96ba903b0c0bc2309931eadb1bf11453bae86b840641aed280f9ff` |
| `krabs/krabs/kt.hpp` | `512b694540050c4abb77fca9f678c41706f6d37f` | `d2f92db044944e3b5a10a6c1b48f8b29abdd86c53c6a2867ec7b47c5cc0fcda9` |
| `krabs/krabs/parse_types.hpp` | `caefede4ac0e84ad9c7e174626ef35f872933617` | `ddb598966d7cd9b56caa76fbce116fa3f99837774d43ed265be631722684da1c` |
| `krabs/krabs/parser.hpp` | `003e2d9c08d8579fb894f7a73c3bc26ed515b258` | `62661ef7e951361f5248647173dc8e6471936e7e7f040f53cee3bcd8b5f51ae3` |
| `krabs/krabs/perfinfo_groupmask.hpp` | `84be2ca6e18fc38b1014fae9e67bbe449786aecf` | `990ae447decb4ab22abd0444f4234fe36a6033d681144fc5da9038082e7486e1` |
| `krabs/krabs/property.hpp` | `f7c5d86a23f4566e01fe664cfeda2bafcde6cd97` | `6c3635ef261700b294413c60fba5c3336bb33e38f2904cc84a6599a6623a9a29` |
| `krabs/krabs/provider.hpp` | `4ba7ee59973e00140b6fb515c8f618ceaaee0f1a` | `2765574057bae56ee1c3fc583c1b7bbf1bfec0f244612764d69652027dccc33b` |
| `krabs/krabs/schema.hpp` | `b2925278b0b9d09eb8a03d4506790c34072b3a23` | `eeb5e8d81933b6c0f77db0e98e9afbf3017f363132f88669f215aeb9427d5029` |
| `krabs/krabs/schema_locator.hpp` | `f8f1877b3034bc2f1c6e663d9664af797ed11501` | `134450781904485f49e3cb47bfe2bfa2b7d917fca13998c0271fa9a29f993abf` |
| `krabs/krabs/size_provider.hpp` | `0f2ab751a58d9514772ea8082b694c64a1bcdc93` | `61b51a9dc66e93ac57a0aa66163334c9c087a16eff52a4822608cceba32ddeb1` |
| `krabs/krabs/tdh_helpers.hpp` | `1cef1597fed6f1947ac37819c8c3eefadb00d3e3` | `991d9bf734fcdb18c12c27573ef4b0ca7e9ce218937bbd0b3e29c676c699b8d7` |
| `krabs/krabs/testing/event_filter_proxy.hpp` | `76ee05ef388b8f031daa1abed08d937c1fdc0193` | `e7888856b4ad9c4dee58c587830045cf4a2183c486effe509761fc94c3129478` |
| `krabs/krabs/testing/extended_data_builder.hpp` | `e0ae9b3525ce0964bfebefafeef4f072f0a3b544` | `43facf71b545275e6d9cdfbc7a921bf8ddb2a94d29ab7e731f7165cb124bfb21` |
| `krabs/krabs/testing/filler.hpp` | `3e28e742d2cf38e771ed1e62d9a4d46c742bc78f` | `f024c810a44e420b9bf61f6ea0c9062936db541183425e63ddc2b2038a68553b` |
| `krabs/krabs/testing/proxy.hpp` | `4b59e841478dd7d6f1ae9a9bf52aec23d07d598c` | `32664e1aecd51ae12642043ba313e610e69a9baddd23a183f00a54b6db41f600` |
| `krabs/krabs/testing/record_builder.hpp` | `4f5426e92c9964809c4ab8ec0f889f0f79fa1a9b` | `1a5719c9fb7c1d1f33af0255ccd1aa99a15b8f64d41f8d1ea1dc4fac3720fe6b` |
| `krabs/krabs/testing/record_property_thunk.hpp` | `43b8e2b7cfad34d0c7cb2b88b818ead4909462c7` | `df58e8a7cff229dcae558ad34cc798d1e5c77b1642775b7720c8c3e356133d77` |
| `krabs/krabs/testing/synth_record.hpp` | `5276111d9077b6bfde16f39dcd1c6afc6e50bade` | `6f8adaa47f90229a434ebb1422924a44e3140440251d175865e5fa2e2ed14535` |
| `krabs/krabs/trace.hpp` | `c335c46ddd47581aba35e2dca2ca38ad8fba7eea` | `fe4dd7912d07cecae1fc0aa2764900c3b4d3e20d44df1b38ae90f21845add7d4` |
| `krabs/krabs/trace_context.hpp` | `762a17e3f8c6a09622a5c2d0d2e1abcf3565de20` | `3db01dc50b85a19f37c4e96b4c4dd62a900bf944b13f3a73c8bcfd613a740e28` |
| `krabs/krabs/ut.hpp` | `801e44b2f849a8490e82d4a623a735aaf2615d0a` | `dd4ca22fae10c2e215f6975e11116688f0be8c5cb3b98209fe23d8fd66f753e5` |
| `krabs/krabs/version_helpers.hpp` | `198f6c9aa29d461d8a09cb487809b4545b38f129` | `2216839b7482bd9ea6b0155ecb9406be6620c6aa55d1bbf00f2199d044c85368` |
| `krabs/krabs/wstring_convert.hpp` | `84c9d7b97b8349b626aac959a6667239d36004ab` | `480a1a11d4ea9d0fdf92616f780f9ed677f73056ea48f109e98af75d2dfa72b2` |

### cpp-httplib（2 个文件）

| 路径 | 上游 blob | sha256 |
| --- | --- | --- |
| `LICENSE` | `3e5ed359a2bb16f52c383745c25f14bb7a81c9e4` | `4b45cbe16d7b71b89ae6127e26e0d90a029198ca5e958ad8e3d0b8bbed364d8b` |
| `httplib.h` | `9d24c9e8011096b888082cfae5ba75899cfa3899` | `f80415b523826eba32ce12cbcea998e90b0af70074216335baa1b61c677e5ed6` |

### nlohmann-json（2 个文件）

| 路径 | 上游 blob | sha256 |
| --- | --- | --- |
| `LICENSE.MIT` | `a1dacc8dbbd907c4b622ff1f08e279c27465dcbc` | `46a65cffd1ea955132d95a8dd921640714a8d6b537d2e4e482d31145ae95b603` |
| `single_include/nlohmann/json.hpp` | `82d69f7c5d044c9887c96b90c97f5639083ecd14` | `aaf127c04cb31c406e5b04a63f1ae89369fccde6d8fa7cdda1ed4f32dfc5de63` |

### doctest（2 个文件）

| 路径 | 上游 blob | sha256 |
| --- | --- | --- |
| `LICENSE.txt` | `5ae0eb1052c28da584bcf2fdcc6b7ef45c30952c` | `0fe0b331fa1513dcce8604ff1fa925f32d1cea17d8aeb1c2471fad40d291adc5` |
| `doctest/doctest.h` | `0b36ccafaed7f4802cdf1b1c322977489b1dd658` | `cfd518a3ef90f67e1f3ba514df23fb3627437de1a2feeba78cf5062a40021421` |

