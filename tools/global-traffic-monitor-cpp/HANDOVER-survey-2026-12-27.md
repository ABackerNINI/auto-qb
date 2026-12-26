# 只读普查快照 (2026-12-27, 上一轮编排会话产出)
# 原 temp 路径 C:\Users\11059\AppData\Local\Temp\gtm-cpp-orchestration\survey.md 可能已失效, 以本文件为准。
# 内容为对仓库现状的事实普查(路径+行号), 供 gtm-cpp 实施参考; 不是计划, 决策以计划与任务档案为准。

# gtm-c++ implementation survey — facts report (read-only)

Repo: D:\Projects\zcode\auto-qb-zcode-clone1 @ develop, HEAD bf2a7d882 (tree clean at start). Surveyed 2026-12-27.
Plan context: memory-bank/plans/26-12-20-2238-plan-gtm-cpp.html §02–§04 (read in full, plus §05–§07).
Paths are repo-relative unless absolute. Format: path:line — fact.

SIDE EFFECT TO DISCLOSE: the 6 authorized `kb.find` lookups all missed; each miss appends a line to the TRACKED file
memory-bank/pitfalls/_data/_misses.jsonl (+6 lines; details in section I). Not reverted (needs a forbidden git write).

---------------------------------------------------------------------------------------------------
## A. Existing C++ conventions

### A0. PREMISE CORRECTION — the two directories named in the brief are NOT C++
- tools/qb-crash-capture/  -> only file is watch-qb-crash.ps1 (PowerShell). Zero C++.
- tools/sim/                -> 12 Python files (qb_capture*.py, sim_*.py). Zero C++.
- The repo's real C++ is in TWO places:
  1. src-cpp/              — the auto-qb C++ backend rewrite (~90 .cpp/.hpp, vcpkg-managed). What the `cpp` package and CI build.
  2. tools/etw-lan-bucket/ — single-file C++17 experiment + vendored krabsetw headers (section F).
  => No C++ convention exists under tools/ except etw-lan-bucket. Authoritative C++ conventions are src-cpp/'s.

### A1. src-cpp/ CMake (the de-facto convention)
- src-cpp/CMakeLists.txt:1-2   cmake_minimum_required 3.25; project(auto_qb_cpp VERSION 0.2.0 LANGUAGES CXX)
- :4-7   CMAKE_CXX_STANDARD 20, STANDARD_REQUIRED ON, EXTENSIONS OFF, EXPORT_COMPILE_COMMANDS ON
- :9-19  Version NOT hard-coded: regex-reads __version__ from ../src/auto_qb/__init__.py, configure_file cmake/version.hpp.in
- :21-26 find_package(spdlog|CLI11|ryml|httplib|nlohmann_json CONFIG REQUIRED) + Python3
- :28-36 INTERFACE target auto_qb_compile_options: MSVC -> NOMINMAX + /W4 /permissive- /utf-8; else -Wall -Wextra -Wpedantic
- :45-50 function(auto_qb_module name): one STATIC lib per module, alias auto_qb::<name>, PUBLIC include modules/<n>/include
- :141-147 auto_qb_core INTERFACE aggregator; :155-157 auto_qb_app; :186 add_executable(auto-qb)
- :162-184 Windows: POST_BUILD copy of ALL runtime DLLs from vcpkg installed bin next to every exe (shared triplet).
- **NO /MT anywhere.** Static runtime is NOT an existing convention (src-cpp = dynamic CRT + DLL deps). No
  MSVC_RUNTIME_LIBRARY / x64-windows-static-triplet usage in the repo. Plan D22 "静态链接运行库" is a NEW convention.
- :38-43 Coverage opt AUTO_QB_ENABLE_COVERAGE = GCC/Clang gcov only. :192-198 enable_testing + add_test(module_dependency_check
  -> cmake/check_dependencies.py enforces #include direction per ARCHITECTURE.md).
- src-cpp/CMakePresets.json:4-46 base(hidden, build/<preset>, vcpkg toolchain) / linux-release / linux-debug /
  windows-msvc (Ninja, CMAKE_CXX_COMPILER=cl, Release); testPresets for each.

### A2. Tests in src-cpp
- Framework: 49-line hand-rolled header src-cpp/tests/test_framework.hpp — CHECK(cond) / CHECK_EQ(a,b) (:48-49),
  ::auto_qb::test::finish(name) returns exit code (:38-44). NOT doctest/catch2/gtest (plan's doctest = new dependency).
- src-cpp/tests/CMakeLists.txt:3-11 auto_qb_add_test(name source): one exe per test file, links auto_qb_core + compile_options,
  copies runtime DLLs on Windows. 31 files in src-cpp/tests/unit/.
- Pattern: `auto_qb_add_test(test_X unit/test_X.cpp)` then `add_test(NAME X COMMAND test_X [fixture args])`; TIMEOUT 30 on heavy ones.
- :118-133 coverage_gate_selftest ctest + custom target coverage-gate -> tests/tools/coverage_gate.py (gcov; core 90% /
  peripheral 80%; unclassified module = FAIL).

### A3. `cpp` command package — .commands/cpp/ (HARD-WIRED to src-cpp)
- .commands/cpp/config.toml:1-5 [pack] tier=2 name="cpp". No README file exists; docs = the `when`/`note` keys. 7 tasks:
  - cpp.doctor    (:7-11)  -> doctor.py: probe VS/CMake/Ninja/vcpkg, write env.json. Flags --preset/--offline/--online/--check/--triplet
  - cpp.configure (:13-17) -> configure.py: doctor then `cmake --preset`; injects VsDevCmd env + VCPKG_*; offline fallback
  - cpp.build     (:19-23) -> build.py: `cmake --build --preset <p> --parallel 2` (default 2; pass-through after --)
  - cpp.test      (:25-29) -> test.py: `ctest --preset <p> --output-on-failure`; injects installed_bin into PATH (DLLs)
  - cpp.verify    (:31-35) -> verify.py: doctor+configure+build+ctest+verify_golden+dependency_guard+version_smoke (7 steps)
  - cpp.package   (:37-41) -> src-cpp/tools/package.py --env <env.json>: zip of exe + runtime DLLs + static/ + notices
  - cpp.accept    (:43-47) -> src-cpp/tools/acceptance/run.py --env <env.json>: real-machine acceptance (not in default gate)
- **NOT parameterized by tool directory. A new tool dir cannot plug in without code changes:**
  - .commands/cpp/scripts/_common.py:13 `CPP_DIR = ROOT / "src-cpp"` (constant); :22-27 only args --preset/--offline/--online
  - every wrapper (cpp_doctor/configure/build/test/verify.py:8) hard-inserts <repo>/src-cpp/tools/build on sys.path
  - src-cpp/tools/build/doctor.py:27 CPP_DIR = BUILD_TOOLS_DIR.parents[1]; :29 VCPKG_JSON = CPP_DIR/"vcpkg.json";
    :32-34 offline archives under CPP_DIR/vendor/vcpkg-offline; :495 reads CPP_DIR/CMakePresets.json; :566 exe "auto-qb.exe"
  - src-cpp/tools/build/verify.py:21-25 all src-cpp-specific; :82-96 version smoke expects "auto-qb <ver>"
  - only env override: AUTO_QB_CPP_CACHE (doctor.py:105, cache dir). No --source-dir/--tool-dir anywhere.
  - .commands/cpp/scripts/test_cpp_pkg.py:52 asserts the task tuple is EXACTLY the 7 names; :82 asserts EVERY wrapper script
    text contains "src-cpp"; :85-94 asserts _common.py imports doctor/configure and 4 src-cpp scripts exist.
- MSVC discovery (doctor.py): :167-187 vswhere.exe -> VS install with VC x64; :191-209 runs
  `VsDevCmd.bat -arch=x64 -host_arch=x64 -no_logo` and captures PATH/INCLUDE/LIB etc. (:47-51); :239-240 CMake + Ninja from the
  VS install `Common7/IDE/CommonExtensions/Microsoft/CMake/{CMake/bin/cmake.exe,Ninja/ninja.exe}`; :244-247 vcpkg = $VCPKG_ROOT
  else <VS>/VC/vcpkg. Linux :261-301 g++-13/g++/clang++ + cmake/ninja on PATH, vcpkg from
  $VCPKG_ROOT|$RUNNER_TEMP/vcpkg|/opt/vcpkg|~/vcpkg. default_preset() :487-488.

### A4. Style / convention docs
- memory-bank/conventions/code-style.md — ZERO C++ content (grep c++/cpp/hpp/clang/msvc: no hits). Python-only.
- C++ conventions live in src-cpp/ARCHITECTURE.md: §8 "模块变更与检查清单" :264-275 (deps via constructor only, types from
  `contracts`, register config in config_runtime, state keys in state_ledger, update app assembly table, run arch guard);
  §7 :244 "禁止照抄 Python 项". Mechanically enforced by src-cpp/cmake/check_dependencies.py.
- Only style config in tree: .editorconfig at repo root (no .clang-format / .clang-tidy / .cmake-format).
- src-cpp/README.md:59-69 dependency policy: versions ONLY in src-cpp/vcpkg.json (builtin-baseline
  989f06315183e19eab89fec6727d81442cc5a413 + 5 overrides spdlog 1.17.0, CLI11 2.7.2, ryml 0.16.0, cpp-httplib 0.72.0,
  nlohmann-json 3.12.0). cpp-httplib and nlohmann-json are ALREADY pinned in the tree, as tarballs (not expanded source).

### A5. Real-machine admission — memory-bank/testing/real-machine.md
- :7-14 four tracks: unit tests/ (gated by test.full), browser tests/e2e/ (gated), corpus sim (ungated), real tests/real/ (NEVER gated).
- :16 admission (anti-bloat): only (1) holds only when qB really executes, or (2) must touch real FS/process/registry.
  Look-and-feel goes to e2e. "同一件事三条轨都测 = 三份断言各自漂移, 选一条其余引用".
- :18 feature-completion driven; self-run acceptance same round; not done => must state a reason or mark BLOCKED.
- :20-30 hard constraints: whitelist instances only (tests/real/lib/env_registry.py), real-fake seeds only, zero touch of prod
  config.yml (guard refuses repo-root config.yml), don't touch other qB, never on the ship.* chain.
- :93-98 §06 one round: 1 pick slice; 2 drift check (§07); 3 `real.guard`; 4 step plan (plans/ HTML); 5 execute each
  PASS/FAIL/BLOCKED (no mid-round fixes); 6 record testing/real-baselines/<stamp>-real-<slice>.md (lowercase kebab slice name;
  kb.wrap --topic rejects uppercase) + anchor issue §07; 7 `ship.commit` test code, NO task archive for real slices
  (standing anchor issue 26-10-31-0641 is the archive).
- The real track is qB-centric (guard/seed/qB env); gtm-c++ ETW acceptance does not fit tests/real/ mechanics directly.

---------------------------------------------------------------------------------------------------
## B. CI

- Only GitHub Actions: .github/workflows/ci.yml (294 lines) + playwright.yml. NO Gitee CI (.gitee/ absent; no gitlab/appveyor/
  travis). Gitee is only a remote/mirror (.commands/my-commit-flow/.my-commit-flow.toml:9-11 main_candidates=["gitee","origin","github"]).
- ci.yml:6-11 triggers push/PR on develop|master|main + workflow_dispatch; :3-4 permissions contents: read; actions pinned by SHA.
- Windows runners: `windows-latest` for test-windows (:62-64) and test-gtm (:127-133); **`windows-2022` for cpp-skeleton**
  (:184-185, "MSVC 2022", preset windows-msvc). Linux: ubuntu-latest / ubuntu-24.04. playwright.yml: all ubuntu-latest.
- C++ job cpp-skeleton (ci.yml:172-227), working-directory src-cpp:
  - :199-201 Linux apt ninja-build g++-13 gcc-13 libssl-dev; NO Windows install step (relies on the runner image).
  - :203-214 bootstrap vcpkg at $VCPKG_BASELINE into $RUNNER_TEMP/vcpkg -> `echo VCPKG_ROOT=... >> $GITHUB_ENV`.
  - :218-219 single step `python tools/build/verify.py --preset ${{ matrix.preset }} --online --parallel 2` (runner Python 3.12
    via actions/setup-python, not uv; MSVC/CMake/Ninja located by doctor.py via vswhere). :221-227 uploads env.json artifact.
  - => MSVC + CMake ARE present on windows-2022 (job green per src-cpp/README.md:130); CMake = the VS-bundled one.
- Coverage job cpp-coverage (ci.yml:229-293): Linux GCC/gcov ONLY (-DCMAKE_BUILD_TYPE=Debug -DAUTO_QB_ENABLE_COVERAGE=ON,
  target coverage-gate, GCOV_FAILURE_POLICY=fail). No Windows coverage job exists.
- Other jobs: test (ubuntu py3.12/3.13; also `pytest src-cpp/tests/tools` :46-48, verify_golden :50-52), test-windows, test-perf
  (continue-on-error), test-gtm (tools/global-traffic-monitor via uv, `pytest --cov-report=xml`).
- **OpenCppCoverage: NOT used anywhere.** Only hit outside the gtm-cpp plan: memory-bank/plans/26-12-24-0523-plan-cpp-core-rewrite.html:271,
  listed as a REJECTED alternative ("Windows 也接 OpenCppCoverage（多一套工具链维护）"). gtm-cpp plan (:255, :292) reverses that.
- No gate in ship.commit matches tools/* or src-cpp/* (see D): C++ edits are not built/tested at commit; only CI + review trailer.

### .gitattributes (complete, 13 lines) + .gitignore traps
- .gitattributes:3 `* text=auto eol=lf` (LF everywhere, overrides core.autocrlf)
- :6 `*.cmd text eol=crlf`; :7 `*.bat text eol=crlf` (cmd mis-splits LF; pinned by tests/test_commands_engine.py::test_wrapper_cmd_written_with_crlf_no_bom)
- :10-13 binary: `*.png`, `*.ico`, `*.pdf`, `*.mp4` ONLY. **No *.exe / *.dll rule.** Plan D29 requires adding `*.exe binary`.
- No exe/dll/pdb/lib is tracked anywhere today (git ls-files). gtm-cpp exes will be the FIRST tracked executables.
  Largest tracked binaries: src-cpp/vendor/vcpkg-offline/*.tar.gz (5–5.7 MB) and downloads/*.tar.gz (simdjson 9.7 MB).
- .gitignore:5 bare `test.py` ignores ANY file named test.py tree-wide (negation only :7 !src-cpp/tools/build/test.py) —
  TRAP for a new tool adding a wrapper named test.py. :64 `dist/` ignored; :136-137 /src-cpp/build/ + /src-cpp/vcpkg_installed/.
  **No generic `build/` ignore**: tools/etw-lan-bucket carries its own .gitignore (`/build/`, `/*.csv`, `*.etl`).
  tools/global-traffic-monitor-cpp/ needs its own .gitignore or build outputs become untracked reviewable noise (see D).

---------------------------------------------------------------------------------------------------
## C. Third-party library conventions — two DIFFERENT mechanisms exist

### C1. src-cpp = vcpkg manifest + controlled offline snapshot (tarballs, NOT expanded source)
- Commit 98a3a8d22 touched 4 files: memory-bank/tasks/26-12-26-0713-cpp-acceptance-perf.yaml (+12 events),
  src-cpp/vendor/vcpkg-offline/SHA256SUMS (+1 archive row; re-hashed the THIRD-PARTY-NOTICES.md row 53bedffb… -> df4fa42c…),
  src-cpp/vendor/vcpkg-offline/THIRD-PARTY-NOTICES.md (+3), src-cpp/vendor/vcpkg-offline/downloads/simdjson-simdjson-v5.5.0.tar.gz
  (new, 9,693,780 bytes, sha256 303efabe…).
- Offline snapshot location: src-cpp/vendor/vcpkg-offline/ = registry-989f0631.tar.gz (vcpkg ports+versions at baseline),
  installed-x64-windows-release.tar.gz (prebuilt Windows dep tree), overlay-ports/{brotli,c4core,cli11,cpp-httplib,fmt,
  nlohmann-json,ryml,spdlog,vcpkg-cmake,vcpkg-cmake-config}/, downloads/<org>-<repo>-v<ver>.tar.gz, vcpkg-configuration.template.json,
  SHA256SUMS, THIRD-PARTY-NOTICES.md.
- License registry file: src-cpp/vendor/vcpkg-offline/THIRD-PARTY-NOTICES.md. Entry format:
  - :12-24 table "宽松许可运行期/链接期依赖", columns `| 组件 | 版本 | 许可 | 归档 |`; e.g. :24
    `| simdjson | 5.5.0 | (Apache-2.0 OR MIT) AND BSL-1.0 AND BSD-3-Clause | simdjson-simdjson-v5.5.0.tar.gz |`
  - :28 free-text license breakdown paragraph for mixed-license components
  - :30-39 section "构建期工具与辅助 port（不入发行包）" (msys2 pkgconf = GPL/LGPL: "严禁打包进发行 zip")
  - :3 header pins the baseline. SHA256SUMS covers EVERY file incl. the notices file itself (61 entries) — editing the notices
    file REQUIRES re-hashing its own row; cpp.doctor --check re-verifies (doctor.py:679-680).
- Documented procedure: there is NO standalone "add a vendored lib" doc. De-facto steps reconstructed from the commit + src-cpp/README.md:61-69:
  1. add dependency + version pin ("overrides") to src-cpp/vcpkg.json — single source of truth (README.md:63);
  2. place the source archive at src-cpp/vendor/vcpkg-offline/downloads/ with the EXACT name the registry portfile expects
     (commit msg: "从环境转移包取回 vcpkg 期望文件名的 simdjson 源码归档");
  3. add `<sha256>  downloads/<file>` to SHA256SUMS (alphabetical placement observed);
  4. add a row to the THIRD-PARTY-NOTICES.md table (+ breakdown paragraph if mixed-license), then recompute the SHA256SUMS row
     for THIRD-PARTY-NOTICES.md itself;
  5. (Windows offline prebuilt path only) rebuild installed-x64-windows-release.tar.gz — commit 98a3a8d22 DEFERRED this
     ("vcpkg.json 依赖/override 与 installed 预编译树重做仍留批次 2 实施时完成");
  6. verify `cpp.doctor` snapshot check (61 项) + `cpp.verify` clean rebuild 7 steps green (commit message 实测);
  7. an overlay-port under overlay-ports/ when the baseline port needs patching (9 exist);
  8. packaging: src-cpp/tools/package.py:163-178 copies the notices into the zip; if absent -> "licenses pending review" text.

### C2. tools/etw-lan-bucket = expanded vendored source tree (the precedent matching the plan's vendor/ approach)
- tools/etw-lan-bucket/vendor/LICENSE-krabsetw.txt (25 lines, MIT) + vendor/krabs/krabs.hpp + vendor/krabs/krabs/*.hpp
  (39 files, ~9,200 lines incl. krabs/testing/*). README.md:30 "不要修改 vendor 内文件，除非明确知道在改第三方代码".
- Tracked, and COUNTED in the review trailer of commit 90d167b93 (see D5). Consumed via CMakeLists.txt:11-13
  `target_include_directories(... PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/vendor")`.

### C3. Implication for the plan
- Plan wants vendor/ with EXPANDED sources (krabsetw, cpp-httplib, nlohmann/json, doctest) + offline build = mechanism C2, not C1.
  So `cpp.*` cannot build it (A3), and src-cpp/vendor/vcpkg-offline/THIRD-PARTY-NOTICES.md is scoped to the vcpkg snapshot —
  the new tool needs its own notices (as etw-lan-bucket does with a LICENSE file).
- krabsetw already exists expanded in tools/etw-lan-bucket/vendor/krabs/ (plan D28 removes that dir after acceptance — reusable).
  Version parity candidates: cpp-httplib 0.72.0, nlohmann-json 3.12.0 (src-cpp/vcpkg.json:24-25).

---------------------------------------------------------------------------------------------------
## D. Review-gate reviewable surface — single point: .commands/review/scripts/review_content.py (810 lines)

Consumers (import review_content): review_pack.py:49, review_dispatch.py:70, review_snapshot.py:45, review_handoff.py:66,
check_review_trace.py:134 (the `review.trace` gate run by ship.commit), plus a literal copy in my-commit-flow commit.py (D3).

### D1. What counts as reviewable lines
- review_content.py:247-250 `_counted(path, gen)`: a path COUNTS unless (a) generated or (b) under a BOOKKEEPING prefix.
  No extension-based inclusion — any non-excluded file counts (code, docs, HTML, YAML, CMake, markdown).
- :443-471 numstat_batch(base): per-commit `git diff --numstat --no-renames` on first-parent mainline + side-branch commits lacking
  a Review/Review-Skip trailer + `git diff HEAD` (worktree). Lines = added + deleted. :489-517 untracked_batch(): line count of file.
- :362 REVIEW_LINE_RE `^Review:\s*(.+)$`; :363 SKIP_LINE_RE `^Review-Skip:`; :382-410 anchor_commit = last first-parent commit with either.
- check_review_trace.py:31-32 **reviewable lines > 0 => `Review:` trailer MANDATORY** (50-line floor retired, 26-11-08-1240 D9).
- :29-30 **`Review-Skip:` is RETIRED: a new commit carrying it FAILS. No exemption channel exists.**
- :15-17 0 lines AND not sensitive AND no trailer => pass silently. :18-28 trailer validation: `<N> 行` == computed ±0; blocker/修/入池/检;
  `· 基 <12hex>` == batch_base_hash; >400 lines => `· 派发 <K>` with K >= 2.
- review_content.py:138 TIER_LINE_LIMIT = 400; :712-723 dispatch_faces: <=400 & not sensitive -> 1 face; >400 or sensitive -> 2
  (正确性+测试缺口 | 正确性+安全); both -> 3. Over-limit is NOT split, it just adds reviewers.

### D2. Exclusion surface — HARD-CODED, not configurable
- 记账类 BOOKKEEPING_PREFIXES review_content.py:76-85 — the complete list: "memory-bank/tasks/", "memory-bank/active-context/",
  "memory-bank/testing/baselines/", "memory-bank/testing/real-baselines/", "memory-bank/testing/test-selection-map.json",
  "memory-bank/reports/attachments/legacy-review4/", ".review-cache/".
- 生成物 review_content.py:223-244: `generated_paths()` shells out to `.agents/skills/memory-bank/scripts/gen_all.py --list`;
  fallback: basename startswith "_index" and endswith ".md".
- 二进制: :437-438 numstat `-` => file IS listed (for sensitive-face judgment) but 0 lines; :511-513 untracked binary
  (NUL in first 8192 bytes) => 0 lines, path still listed.
  => **A *.exe is worth 0 reviewable lines** (check_review_trace.py:15-17 "0 行二进制改动 — numstat 对二进制计 0 行").
  Caveat: a batch WITH a trailer is not short-circuited, so base-hash compare is a binary's only machine check (:16-17).
  Caveat 2: numstat binary detection honors .gitattributes — until `*.exe binary` exists, `.gitattributes:3 * text=auto` may make git
  treat an exe as text and emit a huge meaningless line count. Adding the rule (D29) is what makes 0-line treatment reliable.
- NON_CODE_PREFIXES :131 = ("memory-bank/", "docs/", ".review-cache/") — affects ONLY the sensitive-scan scope
  (:525-541, :544-563), NOT line counting.

### D3. Can vendor/ or generated files be excluded via config? — NO.
- .commands/my-commit-flow/.my-commit-flow.toml has NO review-exclusion key. Top-level keys are a CLOSED whitelist —
  .commands/my-commit-flow/scripts/_ship_config.py:51-73 KEY_DEFAULTS: confirmed, branch, main_host_mark, main_candidates,
  mirror_host_mark, mirror, red_lines, warn_lines, gates, platform_hints, staged_panic, pitfalls_index, each_limit,
  baseline_keep_recent, auto_resolve_generated, generated_list_cmd, generated_regen_cmd. Unknown key => STOP (.my-commit-flow.toml:48,:75).
- Only pluggable path list: `generated_list_cmd` (.my-commit-flow.toml:54 -> gen_all.py --list). **DO NOT use it to hide vendor/**:
  auto_resolve_generated=true (:50) resolves conflicts entirely inside that list by "任取一侧 + 重跑生成器"; :52 warns
  "列错 = 静默丢内容" — vendored files listed as generated would be silently discarded on merge conflict.
- Gate match patterns: src/*, tests/*, specific files, .commands/*, memory-bank/*, docs/*, AGENTS.md, *.html, and five always-on
  `match = [""]` gates: review.trace (:269-274), kb.gate --from-git (:287-300), scripts/sync_agent_skills.py (:308-312),
  check_context_caps.py (:327-333), check_command_drift.py (:343-349). **Nothing matches tools/* or src-cpp/*.**
- Second copy: .commands/my-commit-flow/scripts/commit.py:104-113 BOOKKEEPING_PREFIXES (literal; :99-103 "跨包不 import… 不判红");
  used only for the "评审边界" hint line (:457-467).
- => Excluding tools/global-traffic-monitor-cpp/vendor/ requires EDITING review_content.py:76-85 (+ commit.py:104-113 in sync) and
  tests in .commands/review/scripts/test_review_pkg.py that pin the surface. That is a change to the review gate itself.

### D4. Sensitive-face cost of vendored C++ (applies even to the commit that introduces it)
- review_content.py:102-106 CODE_EXTENSIONS includes c h cpp cc cxx hpp hh => vendored sources are in scan scope.
- :92 SENSITIVE_LINE_RE `(?i)(password|passwd|secret|token|credential|api[_-]?key)`; :93 SENSITIVE_PATH_MARKERS
  ("credential","auth","token","secret","password") — case-insensitive substring on path.
- Tracked files: only ADDED lines scanned (:566 added_lines). A first vendor commit = every line added. cpp-httplib (Bearer/Authorization
  handling), nlohmann/json, doctest will almost certainly contain "token"/"secret"/password" => batch flagged sensitive =>
  "不论行数必须评" + 安全 face (check_review_trace.py:109-114).
- Excluding vendor/ from LINE COUNT via BOOKKEEPING_PREFIXES also drops it from the gate's sensitive path set — a policy decision.

### D5. Precedent — how the krabsetw vendor tree was actually committed
- Commit 90d167b93 (2026-12-11) "新增独立 ETW LAN/WAN 分桶采集工具": 41 files, 10,368 insertions, ~9,200 of them
  tools/etw-lan-bucket/vendor/krabs/**. Trailer: `Review: ETW LAN/WAN 分桶工具 · 10348 行 · blocker 0 · 修 7 · 入池 0 · 检 7/7 · 轮 2 · 基 e8ef35e89379 · 派发 3 · 齐平 5e6fa38e`
  => ALL vendored lines counted; 3 faces dispatched; 2 rounds. This is today's established practice.
- Commit 98a3a8d22 (simdjson tarball): `Review: 代码配置 · 6 行` — a tarball is 0 lines; only SHA256SUMS + notices + task yaml counted.

---------------------------------------------------------------------------------------------------
## E. GTM facts to mirror (tools/global-traffic-monitor/src/gtm/)

Sizes: __main__.py 636, config.py 591, identity.py 449, installer.py 578, nic.py 394, notifier.py 237, sampler.py 726,
server.py 589, storage.py 688, units.py 175 = 5,078 lines (plan says ~3300).

### E1. Config keys + defaults (config.py)
- :47-60 DEFAULT_SAMPLE_INTERVAL_S=5.0; DEFAULT_FLUSH_DELTA_MIB=1; DEFAULT_FLUSH_INTERVAL_S=30.0; DEFAULT_NOTIFY_THRESHOLD_MIB=100;
  DEFAULT_HTTP_HOST="127.0.0.1"; DEFAULT_HTTP_PORT=0 (kernel-assigned random port); DEFAULT_LEASE_TTL_S=180.0;
  DEFAULT_HEARTBEAT_INTERVAL_S=60.0; DEFAULT_NOTIFY_TIMEOUT_S=3.0; DEFAULT_SAMPLE_RATE_WARN_BPS=1024**3 ("1GiB/s").
- :65-88 @dataclass(frozen=True) Config: sample_interval, flush_delta_bytes, flush_interval_s, notify_threshold_bytes, http_host,
  http_port, lease_ttl_s, heartbeat_interval_s, notify_timeout_s, sample_rate_warn_bps, adapter_include: Tuple=(), adapter_exclude: Tuple=(),
  autostart: bool=True.
- :95-111 field classes: _DURATION_FIELDS (sample_interval, flush_interval_s, lease_ttl_s, heartbeat_interval_s, notify_timeout_s),
  _SIZE_FIELDS (flush_delta_bytes, notify_threshold_bytes), _RATE_FIELDS (sample_rate_warn_bps), _INT_FIELDS (http_port),
  _HOST_FIELDS (http_host), _LIST_FIELDS, _BOOL_FIELDS (autostart); _KNOWN_FIELDS = union.
- :113-115 _V2_FIELDS = _RATE_FIELDS: newer keys live only in <data_dir>/config.v2.yml so older versions roll back with zero effect.
- :199-218 _check_http_host: loopback ONLY (ipaddress.is_loopback or "localhost"); error "控制面强制绑定回环地址 (127.0.0.0/8 或 ::1)";
  applied at load AND PUT /config.
- :247-299 validate_payload: unknown key => error "未知配置键"; errors AGGREGATED and returned together ("黄金法则 4: 全量 + 聚合");
  success = replace(Config(), **overrides) (full-object, last-writer-wins). :579-590 ConfigHolder .current()/.replace().

### E2. Compound strings (units.py) — single point for string <-> quantity
- :30 TIME_UNITS=("S","M","H","D"); :33 SIZE_UNITS=("B","KiB","MiB","GiB","TiB") binary ladder only (matches auto-qb
  config.schema.fields; "多认一个 PiB 就会出现界面选不出来的值").
- :40 _DURATION_RE `^([\d.]+)\s*([SMHD])$` IGNORECASE; :41 _SIZE_RE `^([\d.]+)\s*([KMGTP]?i?B)$`; :42 _SPEED_RE `^([\d.]+)\s*([KMGTP]?i?B)/s$`.
- :35 _DURATION_SCALE {S:1,M:60,H:3600,D:86400}; :37 _SIZE_SCALE {B:1,KIB:1024,MIB:1024**2,GIB:1024**3,TIB:1024**4}.
- :64-83 parse_duration: bare number => seconds (legacy); bool rejected; "5S"->5.0, "5M"->300.0.
- :86-107 parse_size: bare number => bytes (legacy); decimal "10MB" REJECTED; must be whole bytes (:110-114); "1MiB"->1048576.
- :117-138 parse_speed: bare number ALWAYS rejected; "1GiB/s"->1073741824.
- :141-168 format_*: largest unit that divides evenly, else base unit => parse(format(x)) == x. 1048576->"1MiB", 30.0->"30S", 5400->"90M".

### E3. HTTP control plane (server.py)
- :1-38 docstring is the contract. stdlib ThreadingHTTPServer; forced loopback; default port 0. :65 _MAX_BODY_BYTES = 1 MiB; :69 _TOKEN_BYTES=32.
- :72-114 TokenManager: `<data_dir>/monitor.token`; first start atomic generate (temp+rename); compare_digest; generated BEFORE listening (:197).
- :199-203 `allow_reuse_address = not sys.platform.startswith("win")` (Windows SO_REUSEADDR is pre-emptive => OFF there); bind failure = fail-fast.
  :205 port back-filled from server_address[1]; :208 _write_endpoint() right after bind.
- :274-303 handle(): auth gate FIRST — `Authorization: Bearer <token>`; on failure `_drain_body` then `401 {"error":"invalid token"}`;
  routes GET /status, PUT /config, POST /subscribe, /heartbeat, /unsubscribe, /autostart, /shutdown; else `404 {"error":"unknown endpoint: …"}`.
- :516-535 _drain_body: read+discard Content-Length bytes (cap 1 MiB, 64 KiB chunks) BEFORE the 401 (issue 26-11-03-1144: unread body =>
  RST => WinError 10053 on Windows clients). Chunked TE not drained.
- :315-345 GET /status keys: ok, day, day_up_bytes, day_down_bytes, day_total_bytes, last_event_id, subscriber_count, lease_ttl_s,
  heartbeat_interval_s, sample_interval, http_host, http_port, paths{dat,state,config,token}, config (echo), last_spike, uptime_s.
  New keys are append-only ("纯追加键, 旧消费方忽略即兼容").
- :347-361 PUT /config: JSON {"config":{...}}; validate => 400 {"ok":false,"errors":[...]}; success = save + hot swap under _config_write_lock.
- :363-389 POST /subscribe {endpoint, token}: endpoint must be http(s) with host; response carries heartbeat_interval_s.
  :391-404 /heartbeat {id}; :406-417 /unsubscribe {id}; 404 "unknown subscriber id".
- :423-471 POST /autostart {action: install|uninstall}: 400 payload / 501 unsupported platform / 500 AutostartError; idempotent no-op = 200.
  Then under _config_write_lock (issue 26-10-30-0624 T-01): config.autostart=(action=="install"), save, holder.replace; then
  `_patch_endpoint_autostart()` (:473-498): re-read endpoint.json, rewrite autostart_registered via live probe, autostart_error=None,
  atomic rewrite (issue 26-10-31-0537). Missing pointer => no patch.
- :500-514 POST /shutdown: respond 200 FIRST, then set stop_event; exit happens in cmd_run finally.
- Leases :23-25, :305: lazy prune at each authed request; last_heartbeat + lease_ttl(180s); no sweeper thread.

### E4. Notify event body — the six keys (notifier.py)
- :5, :24 "六个键, 不多不少"; built :138-143: {"event_id": int (storage.bump_event_id, monotonic), "day": "YYYY-MM-DD",
  "up_bytes": int, "down_bytes": int, "total_bytes": int, "ts": round(time.time(), 3)}.
- :113 trigger: delta since last notify >= notify_threshold_bytes (100 MiB) OR baseline_reset OR catch_up. :158-166 no subscribers =>
  skip; in-flight cap => skip; :205 push failure not retried (slow-poll fallback).
- Consumer: src/auto_qb/webui/server/routes/traffic_monitor.py:170-197 _parse_notify_event validates ALL six -> 400 listing each bad key;
  NotifyGate :137-167 dedups by monotonic event_id (per app instance, in memory).

### E5. Pointer file endpoint.json (storage.py + server.py)
- storage.py:101-111 _platform_data_home(): Windows %LOCALAPPDATA% (fallback ~/AppData/Local); macOS ~/Library/Application Support;
  Linux $XDG_DATA_HOME or ~/.local/share.
- :120-122 POINTER_DIR_NAME="global-traffic-monitor", ENDPOINT_FILE_NAME="endpoint.json", INSTANCE_LOCK_FILE_NAME="instance.lock";
  :125 ENDPOINT_SCHEMA = 1; :128-137 pointer_dir()/endpoint_path(); :140-142 instance lock beside the pointer.
- :145-153 write_endpoint: atomic_write_text, JSON indent=2 sort_keys=True + "\n". :156-163 remove_endpoint idempotent.
- server.py:230-242 payload (11 keys): schema, version, pid, started_at (ISO local, seconds), host, port, data_dir (abs), token_path (abs),
  exe_path, autostart_registered (live probe), autostart_error (null if none; optional, schema not bumped).
  :223-249 written right after bind; failure => WARNING only; atexit removal; stop() removes (:219).
- auto-qb reader: core/traffic_source/agent.py:45-49 same constants (comment :44 "改这里必须同步 ../tools/global-traffic-monitor");
  :244-287 parse_pointer rejects schema != 1; :158 _host_is_local (loopback); :186-208 _token_path_confined (token_path inside data_dir).
- => gtm-cpp: pointer dir %LOCALAPPDATA%/global-traffic-monitor-cpp/; agent.py needs a SECOND pointer dir + schema.

### E6. launch.cmd (tools/global-traffic-monitor/launch.cmd, CRLF)
- setlocal; if exist "%~dp0.venv\Scripts\pythonw.exe" -> `pythonw.exe -m gtm run --autostart`; elif python.exe -> same;
  else `uv run --project "%~dp0." global-traffic-monitor run --autostart` (pythonw preferred = no console window, S5/D7).
- Sibling claim.cmd (manual primary re-registration); launch.sh / claim.sh for POSIX. .gitattributes:6 forces CRLF;
  auto-qb agent.py:65 _LAUNCHER_WINDOWS="launch.cmd" (D19 launcher contract).

### E7. Day boundary / clock rollback / sleep (sampler.py)
- :533-534 now = clock(); day = now.date() (LOCAL day boundary). :537 now_mono = time.monotonic() taken with the counter read.
- :545-559 ONLY forward: `day_rolled = self._day is not None and day > self._day` -> reset day_up/day_down to 0.
  `day < self._day` (rollback) => WARNING "挂钟回跳 … 当日累计不清零", day PINNED to the old day; self-heals once clock passes it.
- Sleep/wake: NO special case — the next sample diffs against the previous per-NIC baseline, so the whole gap lands in the current day.
  Rate warning uses eff_dt = min(dt, 3*interval) (:64 WARN_DT_CLAMP_FACTOR=3; _dt_since_last :626-650); restart wall fallback <= 7 days (:68).
- :561-562 no adapter passes filter => 0 accounted + WARNING, baselines untouched.
- Loop __main__.py:259-293 _run_loop: holder.current each tick; rebuild AdapterFilter; set_flush_params; sample_once(interval_hint,
  rate_warn_bps); storage.record; notifier.notify(catch_up=first_frame); per-tick exception => ERROR, loop survives;
  `stop_event.wait(cfg.sample_interval)`. First successful frame triggers a catch_up notify (:271-273).

### E8. Per-NIC baseline diff + 7-day memory (sampler.py)
- :571-599 per selected NIC: prev = _nic_base.get(name); None => NEW: set baseline only, account 0 (I6 under-report not inflate);
  du = cur - prev; du < 0 => counter_reset, WARNING, delta = 0 (per NIC per direction, :582-589); sum; next_base[name] = cur.
- :595-599 `_nic_base.update(next_base)` — MERGE not replace (vanished NICs keep memory); _nic_seen[name]=now; _prune_nic_base(now).
- :717-726 _prune_nic_base: drop entries not seen for > _NIC_BASE_TTL_DAYS (:77 = 7).
- :73 SNAPSHOT_VERSION = 2 (v2 added nic_baseline; v1 accepted => baselines empty => first sample re-baselines); :328-349 snapshot();
  :351-397 restore(); :422-441 _restore_v2; :489-520 restore_from_dat fallback.
- :80 _LOOPBACK_RE `^(lo|lo\d+|loopback\b.*)$`; :181-220 AdapterFilter: include (whitelist if non-empty) -> exclude ->
  exclude_loopback (default True) -> exclude_down (default True); include cannot override the last two.
- Windows counters: nic.py (GetIfTable2 whole-table single read; psutil fallback) — issue 26-10-20-2345 (psutil 149-177 control ops/round).

### E9. Flush rules (storage.py)
- :63-64 DEFAULT_FLUSH_DELTA_BYTES = 1 MiB; DEFAULT_FLUSH_INTERVAL_S = 30.0.
- :350-386 FlushPolicy: clock = monotonic; due() => first frame (_last_at None) OR day_total - _last_total >= delta_bytes
  OR now - _last_at >= interval_s. reset() on day roll re-bases both.
- :656-673 Storage.record(): if day_rolled -> flush() the OLD day's final value FIRST, then _policy.reset; upsert today;
  if due() -> flush(); state.json written EVERY sample under _state_lock (kill -9 loses <= 1 interval).
- :675-679 flush() = dat.flush() + mark_flushed. Forced flush points: first frame, day roll, before notify (event carries
  authoritative totals, dat already consistent), exit (cmd_run finally __main__.py:425-439 -> storage.close()).
- :224-260 atomic_write_text: same-dir temp -> flush -> fsync -> os.replace; :205-220 _replace_retry 5 x 0.05 s on PermissionError
  (Windows: reader holding the target handle => WinError 5).

### E10. history_traffic.dat format (storage.py)
- :57-59 unit KB = 1024 (same constant as auto-qb core/curves.py); FLOOR on write ("宁可少报不可虚增").
- :67 DAT_HEADER = `lines: "{n}"`; rows `YYYY/MM/DD upKB/downKB` (SLASH date, space, slash-separated, KiB floored), NEWEST FIRST (:310-312).
- DAT_ROW_RE (sampler.py:84) `^(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d+)/(\d+)$` — identical regex in auto-qb core/curves.py:83.
- :278-301 load(): missing => empty; `lines:` ignored; bad/illegal-date rows skipped with WARNING; last duplicate date wins.
- (Plan D10 deliberately uses a DIFFERENT format: history_traffic.tsv, `# schema=1`, tab-separated bytes.)

### E11. Autostart via HKCU Run + pointer rewrite (installer.py)
- :55 WINDOWS_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"; :57 WINDOWS_COMMAND_MAX = 260 — longer command =>
  AutostartError BEFORE writing (a truncated value = unrunnable command).
- :7-11 why not schtasks: `/SC ONLOGON` is a system-level trigger, denied (rc=1) for standard users; nobody to click UAC. HKCU Run =
  per-user-logon, zero elevation, stdlib winreg. (Pit id `windows-onlogon-autostart-elevation`.)
- :275-276 is_registered = Run value exists. :278-300 register(): existing == command => ACTION_SKIPPED; else
  CreateKeyEx(HKEY_CURRENT_USER, Run, KEY_SET_VALUE) + SetValueEx(name, REG_SZ, command) — unconditional overwrite converges state.
- Registered command = `<sys.executable> -m gtm run --data-dir <ABS>` (:18-21): data_dir ABSOLUTE because logon-session env is uncontrolled.
- Decision authority = tool config `autostart` (S14/D13): `run --autostart` registers only if config.autostart=true
  (__main__.py:443-465); POST /autostart writes that key; user-disabled => not reinstalled on relaunch.
- Other platforms :4-5 systemd user unit `global-traffic-monitor.service` + `systemctl --user enable --now`; launchd
  `com.global-traffic-monitor.autostart`. :27-30 never parse localized command output; trust exit codes only.
- Pointer rewrite after the action: server.py:470 + :473-498 (E3).
- identity.py (449 lines) = "正主注册与让位" (primary.json / deferred.json / tool-id; claim.cmd). Plan D16 DROPS this for gtm-cpp.

### E12. GTM tests pinning these behaviours (tools/global-traffic-monitor/tests/)
- test_units.py (compound strings); test_config.py (keys/defaults/validation/loopback host); test_storage.py (dat format, flush policy,
  atomic write, endpoint pointer); test_sampler.py (per-NIC baseline, 7-day TTL, rollback, day roll, filter);
  test_server.py + test_server_routes.py (401 + body drain, /status, subscribe/heartbeat/unsubscribe leases);
  test_server_autostart.py (autostart + config write-back + pointer patch); test_notifier.py (six keys, threshold);
  test_installer.py (HKCU Run via FakeRegistry, over-limit fail-fast, no platform command on Windows); test_identity.py;
  test_main_run.py (run loop, forced flush, lock); test_nic.py; test_smoke.py. Support: conftest.py, server_support.py, manual_e2e_relay.py.
- pyproject.toml:63-65 addopts "-q --cov=gtm --cov-branch --cov-report=term-missing" (+ --cov-fail-under; ci.yml:159-160).

---------------------------------------------------------------------------------------------------
## F. tools/etw-lan-bucket

### F1. Files + sizes (tracked)
- src/main.cpp 49,762 bytes / 1,348 lines (single file). CMakeLists.txt 38 lines. README.md 188 lines. .gitignore 3 lines.
- vendor/LICENSE-krabsetw.txt (25 lines, MIT) + vendor/krabs/krabs.hpp (65) + vendor/krabs/krabs/*.hpp — 38 headers, ~9,100 lines.
- No tests/ dir: the test is `etw-lan-bucket --self-test` registered as a ctest (CMakeLists.txt:15-16).

### F2. CMakeLists.txt (38 lines) + build
- :1 cmake_minimum_required 3.20; :5 CMAKE_CXX_STANDARD 17; :9 add_executable(etw-lan-bucket src/main.cpp);
  :11-13 include `${CMAKE_CURRENT_SOURCE_DIR}/vendor`; :15-16 enable_testing + add_test(etw_lan_bucket_self_test ... --self-test);
  :18-23 defs UNICODE _UNICODE NOMINMAX WIN32_LEAN_AND_MEAN; :25-26 MSVC /W4 /permissive- /EHsc; :31-37 link advapi32 ole32 iphlpapi
  ws2_32 debug comsuppwd / optimized comsuppw.
- README.md:34-46: VS Build Tools 2019/2022 + Windows SDK; `cmake -S . -B build -G "Visual Studio 17 2022" -A x64` + `--config Release`;
  krabsetw native is x64/ARM64 only; comsuppw.lib ships with MSVC core (no ATL needed; VS 2022 17.8 verified).
- README.md:15 target env: Windows 11 build 26300, VS 2022 Community 17.8 (v143), Windows SDK 10.0.22621, CMake 4.0.

### F3. ETW session configuration (main.cpp)
- :1265 provider GUID `{7dd42a49-5329-4832-8dfd-43d979153a88}` = Microsoft-Windows-Kernel-Network
- :1266-1268 `krabs::provider<> provider(network_guid); provider.any(std::numeric_limits<ULONGLONG>::max()); provider.level(5);`
  (ALL keywords 0xFFFFFFFFFFFFFFFF; level 5 = verbose)
- :1271-1273 filter on event IDs {10, 11, 26, 27, 42, 43, 58, 59}; :1274-1282 on_event callback + on_error callback (provider_error_events++).
- :1175-1188 configure_trace(): EVENT_TRACE_PROPERTIES BufferSize = 256 (KB per buffer); MinimumBuffers = max(16, cores*2);
  MaximumBuffers = max(128, cores*16); FlushTimer = 1 (s); LogFileMode left 0 (krabs => real-time, no per-processor buffering).
- :1284-1293 preflight query_session_stats(name): session exists => throw "ETW session already exists … stop it explicitly"
  (does NOT silently stop it like krabs default); other status than SUCCESS / ERROR_WMI_INSTANCE_NOT_FOUND => throw.
- :1295-1298 `krabs::user_trace trace(session); configure_trace(trace); trace.enable(provider); trace.open();` then baseline stats;
  consumer thread `trace.process()` (:1309-1316); reporter thread every 5 s (:1318+).
- Session name default `auto-qb-etw-lan-bucket` (README.md:79); leftover cleanup `logman stop auto-qb-etw-lan-bucket -ets` (README.md:67).
- Lost counters :699-711 ControlTraceW -> properties.EventsLost + properties.RealTimeBuffersLost; per-row deltas via delta_or_zero (:1096-1097).

### F4. daddr/saddr handling incl. the TCP receive-direction fix
- :484-510 map_event_id: 10/26 -> tcp, transmit; 11/27 -> tcp, receive; 42/58 -> udp, transmit; 43/59 -> udp, receive; else false.
- :512-523 read_event_size: property "size" as uint32, else uint64, else throw (counted as parse failure).
- :525-536 `peer_field_name(tcp, transmit)` returns `transmit || tcp ? L"daddr" : L"saddr"`.
  => TCP (BOTH directions) uses daddr; UDP send daddr; UDP RECEIVE saddr.
  Rationale (:525-532): TCP events name endpoints from the LOCAL socket's side in both directions (saddr = this machine, daddr = peer), so
  TCP receive also carries the peer in daddr. Measured on build 26300 incl. accepted connections; cross-checked against a PerfView trace.
  Windows' own event message words TCP receive like UDP receive and "cannot be followed literally".
- :538-572 on_network_event: size -> normalize_peer (IPv4-mapped ::ffff:a.b.c.d -> IPv4, :243-247) -> skip loopback if
  skip_loopback_events (counted in loopback_skipped_*) -> counters.add(tcp, transmit, is_lan_peer(peer, lan), bytes);
  catch(...) => parse_fail. Callback thread does one match + one atomic add (README.md:119).
- :194-212 default_lan_prefixes(): 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16, 127.0.0.0/8, fc00::/7, fe80::/10, ::1/128.
  DIFFERS from plan §03: experiment LACKS 100.64.0.0/10 and treats multicast/broadcast as WAN (README.md:96 "组播 … 与 100.64.0.0/10
  不在内置前缀里, 默认算 WAN"); it INCLUDES loopback prefixes (skipped before matching anyway); flat first-match list, not LPM with
  user override; no on-link prefixes. gtm-cpp plan adds all of those.
- Excluded by design: retransmit 14/30, local copy 18/34 (README.md:115; report 1708).
- NIC comparison column :589-600 read_adapter_aliases via GetAdaptersAddresses (GTM's NIC universe = psutil net_if_stats keys), NOT raw
  GetIfTable2 (also lists NDIS filter instances; README.md:98: 18 rows, physical NIC counted 4x).

### F5. README §7 对账方法 (README.md:141-149)
- :143 run GTM and the tool on the same machine, both with default adapter filtering.
- :144 same-layer check: sum CSV nic_total_delta vs GTM same-window bytes (dat is KB integer). Byte-exact: read GTM data_dir state.json
  last_up_bytes/last_down_bytes at two instants, diff against nic_tx_cumulative/nic_rx_cumulative. Compare WHOLE intervals, never rows
  (two independent 5 s cadences). Without a state snapshot: use gtm.log notify lines `day=... up=... down=...`, subtract adjacent same-day
  lines; tool truth lies between its cumulative before/after — the envelope method.
- :145 etw_lan_bytes = L4/event-layer LAN; etw_wan_bytes = public from the same stream. Prefer etw_wan_bytes directly; do NOT use
  nic_total - etw_lan as exact public.
- :146 any row with etw_lost_delta or etw_buffers_lost_delta != 0 => untrusted; persistent => rerun with bigger buffers.
- :147 adapter_include/exclude alignment via --nic-include/--nic-exclude (regex dialects differ: Python vs ECMAScript).
- :149 end-of-run read last row: elapsed_seconds, etw_events_lost_total, nic_total_cumulative, etw_total_cumulative,
  proc_cpu_ms_cumulative (/seconds = single-core share), proc_working_set_bytes (vs first row).

### F6. README §8 自检清单 (README.md:151-162) — 6 items
- :155 (1) admin start; `Selected NICs at start > 0`; NO ERROR/WARN (three WARN classes: initial NIC table read failure,
       SetConsoleCtrlHandler failure, ETW query failure — any one = fail).
- :156 (2) LAN TCP (curl http://<gateway>/ x dozens, or copy to NAS): tcp_lan_rx/tx grow. ping is ICMP — unusable. Gateway DNS
       (nslookup example.com <gateway>): udp_lan_rx_bytes grows.
- :157 (3) public download `curl -4` (MUST force IPv4, else a wrong-field impl passes falsely), then `-6` if IPv6 available:
       tcp_wan_tx/rx grow, tcp_lan_rx must not. Public DNS (nslookup example.com 223.5.5.5): udp_wan_rx grows.
- :158 (4) loopback TCP (iperf3, or a 127.0.0.1/::1 service): appears in etw_loopback_skipped_bytes (~2x sent: once per direction), not LAN/WAN.
- :159 (5) every row etw_query_status=0, etw_lost_delta=0, etw_parse_fail_events=0.
- :160 (6) nic_total_delta trend matches GTM 5 s deltas; magnitude gaps explainable by KB rounding and cadence boundaries.
- :162 then §7 long run; acceptance duration per agreement (2 h).
- Plan §04 D18 extends this with: multicast/broadcast (mDNS/SSDP) -> LAN; IPv6 LAN device with global unicast -> LAN; exact controlled
  transfer (64 MiB); service install/upgrade/uninstall/refuse; stop/start service gap accounting.

### F7. Admin / LocalService / Performance Log Users
- README.md:54 "必须用管理员权限运行。微软文档写 Performance Log Users 组员也可以建会话，但 build 26300 上该组普通账号不提权
  启动 StartTrace 仍返回拒绝访问（实测，原因未查明）… 不提权时程序会打印 ERROR: Need to be an admin 并以退出码 1 结束".
- **The code has NO admin check.** grep admin/IsUserAnAdmin/CheckTokenMembership/TokenElevation in main.cpp hits only help text
  :307 "Run from an elevated command prompt" and the NIC field AdminStatus :676. Non-admin exits via StartTrace failure
  (confirms plan §02 :119).
- **LocalService / LocalSystem / CreateService / Windows service: ZERO mentions** in README.md and main.cpp. Only report 1708 mentions
  LocalService. => D26 (LocalService can create an ETW real-time session) is UNVERIFIED anywhere in the repo (plan §04 day-1 check #1).
- README.md:178 limits: needs admin; ETW real-time session is machine-level; preflight refuses an existing session; no auto-reconnect
  (session stopped externally => CSV keeps writing zeros); --output rejects symlinks/reparse points on any path level.
- README.md:187 timestamp_local is wall clock (stepped back 1 s twice in 24 h); use elapsed_seconds.

---------------------------------------------------------------------------------------------------
## G. Three reports — implementation-relevant facts only

### G1. memory-bank/reports/26-12-13-1104-report-etw-lan-bucket-long-test.html
- §01 :83-92 long test NOT signed off (TCP receive read the wrong field); the other four criteria passed: 24 h zero lost events / zero
  parse failures; CPU 0.047% single core; working set ~10.8 MiB; NIC column reconciled with GTM 234/234 segments inside envelope.
- 长测设置 :94-103: 2026-12-12 07:01:46 -> 12-13 07:01:47, exit 0; binary sha256[0:16] f4cc19f246f8af2b (predates commit e75b6b53c);
  default params, interval 5 s, session auto-qb-etw-lan-bucket; NICs 以太网/VMnet1/VMnet8; GTM default filter, same 3 NICs, never restarted;
  CSV tools/etw-lan-bucket/build/runs/long-1day.csv (NOT committed); stdout 12 lines, no WARN/ERROR.
- 运行完整性 :104-114: 17,280 rows / 86,400.009 s (each 4.985–5.015 s); 11,646,365 events (134.8/s avg; busiest minute 225,825;
  peak row 40,394); lost events/buffers 0; parse fail / provider error / query fail all 0 (all rows checked); 3 NICs throughout; 0 resets.
- 进程开销 :115-122: CPU 40,484 ms = 0.047% single core (fit: ~1.4 s/hour fixed + ~0.6 µs/event); WS first 10.15 MiB, peak 10.93,
  last 10.81, flat for the last 12 h; load avg 2.4 Mbit/s, busiest 5 s 106 Mbit/s.
- 流量总量 :123-137: ETW bytes = 92.0% of NIC bytes (down 94.7%, up 76.9%); down gap ≈ Ethernet header + FCS; up gap 2–5% of download ≈ pure ACKs.
- 与 GTM 对账 :166-176 (envelope method): whole range up 3,959,449,315 B within GTM [3,922,083,286; 3,978,611,534]; down 21,928,734,454
  within [21,880,949,676; 22,034,278,818]. Per segment: 236 GTM readings -> 234 segments, ALL inside envelope; midpoints up
  3,884,265,498 vs GTM 3,884,092,137; down 21,725,381,828 vs 21,724,280,640. Envelope width median up 0.7 MB / down 15.5 MB.
- 2 小时验收采集 :250-274: binary 4f41f0844fda209f (relaunched fb83d7f7289a037b, comment-only diff); `--duration 7200 --interval 5`;
  2026-12-13 14:22:44 -> 16:22:44; 1,440 rows / 7,200.003 s; 2,274,916 events (316/s; peak row 26,317); all loss/failure counters 0;
  CPU 3,937 ms = 0.0547% single core; WS 10.16–10.67 MiB; avg 2.02 Mbit/s, busiest 5 s 92.9 Mbit/s; GTM state.json sampled every second.
  Checklist (script sent -> tool recorded bytes): LAN HTTP 60x 621,720 -> tcp_lan_rx 638,580; forced-IPv4 public 2x10 MB -> tcp_wan_rx
  20,434,440 (tcp_lan_rx 425,720 incl. background); curl -6 2x3 MB -> tcp_wan_rx 7,115,831, tcp_lan_rx 0; public DNS v4 400x 190,723 ->
  udp_wan_rx 220,216; public DNS v6 400x 189,013 -> 254,829; gateway DNS 400x 24,400 -> udp_lan_rx 26,316; loopback 100 MiB sent
  104,857,600 -> loopback_skipped 209,793,196 (~2x); ::1 20 MiB -> 42,030,665; dual-stack to gateway 100x 1,064,300 -> tcp_lan_rx 1,064,300 (EXACT).
  GTM reconciliation: whole range vs GTM day counter diff up +32,848 B (+0.0028%), down +89,187 B (+0.013%); per-5 s envelope up
  1,330/1,438, down 1,403/1,438 inside; outliers small, in burst windows. ETW/NIC ratio this run down 76.9% / up 78.9% (UDP-heavy up).
- 其他发现 :275-283: leftover ETW session `auto-qb-etw-probe` from a logman probe ran for days; system clock stepped back 1 s twice
  (tool unaffected — monotonic); IPv6 default route came and went; one exit code 3 of 8 runs (MSVC abort() code; cause unknown; data complete).

### G2. memory-bank/reports/26-12-11-1650-report-gtm-lan-traffic-exclusion.html
- §04 route 1 :153-164: Windows options — user-mode ESTATS (GetExtendedTcpTable + per-connection Set/Get PerTcpConnectionEStats; TCP only,
  no UDP/ICMP; admin + UAC; MUST check the Set return or Get yields garbage) vs WFP callout / Npcap+BPF (driver signing, kernel risk).
  Cross-platform layers are not comparable (Linux eBPF IP layer, Windows ESTATS app bytes, macOS PF packets, GTM interface bytes).
- 共同前提 :168-174: default prefix set = RFC1918 + IPv4/IPv6 link-local + ULA + CGNAT + local multicast, user add/remove;
  LONGEST prefix match, miss = public; same-length user rule wins; must allow exceptions (home IPv6 global-unicast LAN, VPN peer nets,
  hairpin NAT); "统计层排除与策略层放行是两件事" (the tool never blocks).
- §05 :176-185: keep the total series unchanged; WAN as a separate optional series in GET /status + events; new keys via v2 overlay
  (default off) + validate_payload + WebUI + two-sided contract tests; caliber switch needs version/migration (don't mix old/new in the
  same day counters); elevation must be auditable/refusable — degrade with a warning, never fake totals.

### G3. memory-bank/reports/26-12-11-1708-report-gtm-windows-lan-subtraction.html
- Performance Log Users: §02 :95 (ETW row) — "StartTrace 需管理员或 Performance Log Users 或 LocalService". The concrete rejection
  observation lives in tools/etw-lan-bucket/README.md:54 (build 26300; standard user in that group; un-elevated StartTrace => access
  denied; cause unknown). The report does not diagnose further. §01 :83 "常驻 ETW 会话需要管理员或 LocalService 身份, 且必须监控 EventsLost".
- Measured costs (:95-100): GetIfTable2 whole table p50 1.80 ms / p95 2.23 ms (53 rows); single hardware NIC p50 0.15 ms; connection
  tables (4 tables, ~1500 conns) 57–61 ms per pass (1.5 s refresh ≈ 4% of a core); ETW consumer ~1.0 µs/event normal (415 ev/s ->
  0.42 ms/s ≈ 0.04% core), loopback stress 29,188 ev/s -> 6.61 ms/s (~0.23 µs/event), 0 lost; WFP/Npcap/pktmon not measured.
- Event set :101: only 10/11/26/27/42/43/58/59; exclude retransmit 14/30 and stack-copy 18/34.
- Error model §03 :102-118: NIC L2 vs L4 payload; MTU-1500 full packet ≈ 54 B headers ≈ 3.6%; 50 B payload small packet ≈ 108% error
  (result can double); Wi-Fi adds 802.11 retransmit frames; two async samplers at 1 Gbps x 10 ms skew ≈ 1.25 MB. Gateway attribution
  is a policy choice the tool must not make silently.
- §04 :119-128: recommends a LocalService resident service subscribing to the provider, one remote-prefix test per event, LAN/WAN
  accumulate; attribute events to GTM's 5 s window by event timestamp; EventsLost into the health check, fall back to "no public caliber" on loss.

---------------------------------------------------------------------------------------------------
## H. auto-qb touchpoints

### H1. Config schema — src/auto_qb/config/schema/groups.py + the sync chain for a NEW key
- groups.py:644-725 group "流量与限速" -> Field("traffic_source","object") children:
  enabled (:654-664, bool default True, affects=("global_speed_limit_curve","rules","history_chart"));
  refresh_interval (:665-675, kind "time", default "10M", unit_default "M");
  provider (:676-684, kind "enum", default "traffic_monitor", options=("traffic_monitor","global_traffic_monitor"));
  traffic_monitor (:685-700, object, show_if=("provider","traffic_monitor"), child dat_path "path");
  global_traffic_monitor (:701-723, object, show_if=("provider","global_traffic_monitor"), children tool_dir "str", tool_exe "path",
  notify_cooldown_s "time" (retired, compat only)).
  => Add: third enum option `global_traffic_monitor_cpp`; a sibling object block with show_if (tool_dir, tool_exe); a new `caliber`
     enum Field (wan|total, default wan). Field kind vocabulary schema/fields.py:20-29 ("str","bool","list","object","enum","time","path",…);
     Field dataclass :103-119 (key,label,kind,default,unit,options,help,required,show_if,fields,…).
- "The schema directory that must stay in sync" = src/auto_qb/config/schema/ (files __init__.py, fields.py, groups.py, hr.py, rules.py,
  trackers.py). It is the single source for validation KNOWN_* sets, UI metadata (schema_payload(), schema/__init__.py:164), enum tables,
  and the key surface. Guard tests:
  * tests/unit/test_config_schema.py (726 lines): test_top_level_keys_match_validation :99; test_object_section_keys_match_validation :127
    (each object section's subkeys == KNOWN_*_KEYS); test_enum_fields_have_options :266; test_object_fields_have_children :275;
    test_validation_enums_are_schema_derived :348-376 (validation/env constants must BE the schema.fields objects — `is` identity);
    test_docs_config_facts_match_code :408; test_schema_payload_is_complete :424.
  * tests/unit/test_config_key_surface.py (520 lines) — the "third frozen copy":
    test_config_key_surface_matches_baseline :158 — key surface + config version vs frozen tests/fixtures/config_key_surface.txt.
    ADDING A KEY = non-breaking => regenerate via `commands run test.keys-update` (docstring :15-16; render_baseline :128-139 "生成物, 禁止手改").
    Removing/renaming = bump CURRENT_VERSIONS["config"] + register migration.
    test_loader_probe_table_covers_named_leaf_surface :478 — "新增键不配探针当场红": every named leaf needs a loader probe with an
    explicit YAML value != default. test_named_leaf_keys_round_trip_through_load_config :491.
- validate_config: src/auto_qb/config/validation/core.py:287 `def validate_config(data) -> List[str]`; exported config/__init__.py:45.
  Section validators in validation/sections.py. traffic_source: sections.py:118 KNOWN_TRAFFIC_SOURCE_KEYS = {"enabled","provider",
  "refresh_interval","traffic_monitor","global_traffic_monitor"}; :120 KNOWN_TRAFFIC_SOURCE_TM_KEYS={"dat_path"}; :123
  KNOWN_TRAFFIC_SOURCE_TOOL_KEYS={"tool_dir","tool_exe","notify_cooldown_s"}; :903-969 _validate_traffic_source — provider enum checked
  at :932 as a LITERAL tuple (not schema-derived); provider=traffic_monitor requires non-empty dat_path unless enabled=false (:966-969).
  Rules gate validation/rules.py:98-135 _ExprGate / traffic_configured — runs BEFORE traffic_source validation, must tolerate a malformed section.
- Dataclasses src/auto_qb/config/models.py:490 TrafficMonitorSourceConfig; :499 GlobalTrafficMonitorSourceConfig (tool_dir, tool_exe,
  notify_cooldown_s=600.0); :515-542 TrafficSourceConfig (enabled=True, provider="traffic_monitor", refresh_interval=600.0,
  traffic_monitor=…, global_traffic_monitor=…); attached :678. Loader src/auto_qb/config/loaders.py:584-624 load_traffic_source_config; wired :776.

### H2. core/traffic_source/ — provider dispatch today
- Files: __init__.py (7), agent.py (635), paths.py (115), reader.py (54). No others.
- paths.py = dispatch single point: :36 DAT_FILE_NAME = "history_traffic.dat" (cross-package contract, "只在这里出现一次");
  :44-51 source_enabled(config) — `is not False` identity test (mock sections must not read as off); :54-57 _provider(config);
  :60-68 tool_dat_path(): agent.discover() -> ep.data_dir + DAT_FILE_NAME;
  :71-82 dat_path(config): off -> ""; provider=="global_traffic_monitor" -> tool_dat_path(); else traffic_monitor.dat_path;
  :85-97 source_signature(config) = (enabled, provider, traffic_monitor.dat_path) — hot-reload "source switched => refresh now";
  :100-115 unavailable_reason(config) — human text per branch (must stay in sync with dat_path branches: verdict-scope-parity).
- reader.py:28-51 read_source_rows(dat_path) -> (rows, bad_count, failure|None); codes :20-25 CODE_DAT_MISSING="dat_missing",
  CODE_DAT_EMPTY="dat_empty", CODE_SOURCE_MISSING="source_missing" (emitted by callers for an empty path). Never raises; the caller
  keeps the last value and reports. Calls curves.parse_history_dat — a TSV source needs a new function or a branch here.
- agent.py (discover / probe / launch): :45-49 pointer constants (E5); :62 _DEFAULT_TOOL_DIR_PARTS=("tools","global-traffic-monitor");
  :65-66 launchers launch.cmd / launch.sh; :69 PROBE_TIMEOUT_S=10.0; :74 SPIKE_TIMEOUT_S=3.0; :81-82 FIRST_BOOT_WINDOW_S=120,
  STEADY_WINDOW_S=10; :85 RELAUNCH_BACKOFF_S=30; :97-117 pointer_dir()/endpoint_path() (tests monkeypatch endpoint_path — issue 26-11-18-0308);
  :125-144 ToolEndpoint / LaunchTarget; :146-157 read_pointer; :158 _host_is_local (loopback); :186-208 _token_path_confined;
  :224-242 _send_allowed (credential-exfil gate before any HTTP); :244-287 parse_pointer (schema==1); :289 discover();
  :294-315 probe() -> GET /status must be 200; :318+ fetch_last_spike; ensure_running() (D10: tool_exe first, else tool_dir/<launcher>,
  else repo default dir; Windows CREATE_NO_WINDOW / POSIX new session).
  => gtm-cpp needs its own pointer dir, exe name and probably its own endpoint dataclass.
- Dispatch elsewhere: webui/server/routes/traffic_monitor.py:72-79 _provider(manager); webui/tool_client.py:337-360 _desired() —
  subscribes ONLY when provider == "global_traffic_monitor" (:354) and web.enabled is True and a credential exists.

### H3. core/curves.py (163 lines) — day-row type + aggregation
- :27 KB = 1024. :30 `HistoryRow = Tuple[date, int, int]` (day, up_bytes, down_bytes) — a plain tuple alias.
- :33-43 normalize_period: "day"/"1D"/"D" -> "day"; "month"; r"(\d+)D" -> "ND" (N>=1) else ValueError.
- :46-64 period_sort_key: day=(0,) < ND=(1,N) < month=(2,) (frontend replica in webui/static/shared/config_editor_curve.js).
- :69-94 parse_history_dat(text, scale=KB): regex `(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d+)/(\d+)`; "lines:" header + blanks ignored;
  bad rows counted; duplicate date -> last wins; ascending by date; values * scale.
- :97-113 aggregate(rows, period, today): "day" -> rows where r[0]==today; "month" -> same year+month; "Nd" -> [today-N+1, today];
  missing dates count as 0; returns (up_sum, down_sum). No row for today => (0,0) — "自动回落放宽".
  The plan wants the OPPOSITE for wan/lan (any missing day in the window => whole window unavailable) — new semantics, not a tweak.
- :116-146 curve_speed / merge_direction; :148-161 kib/bytes helpers.
- Direct dat parsers today (must be rerouted through the reader per the plan): reader.py:44, rules/expr/env.py:206-207 (opens the file itself).

### H4. rules/expr/env.py
- :22 imports STATE_ATTRS from config.schema.fields (enum single source); :24 `from ...core.traffic_source import paths as traffic_paths`.
- :182-212 _traffic(period, index): get(ctx) raises ExprError if source_enabled false (:197-198), if
  global_speed_limit_curve.enabled false (:199-202), if dat_path empty (:203-204); else OPENS THE FILE DIRECTLY (:206-207,
  curves.parse_history_dat) and returns curves.aggregate(rows, period)[index] (:210). :190 "读文件是 I/O -> 标昂贵(按 ctx 缓存)".
- :360-369 the rule variables (expensive=True): sys.upload_today = _traffic("day",0); sys.download_today = _traffic("day",1);
  sys.upload_month = _traffic("month",0). No download_month today.
- :455 `GATED_NAMES = frozenset({"sys.upload_today", "sys.download_today", "sys.upload_month"})` — the gating list.
  :478 gated_names_in(node) = used_names(node) & GATED_NAMES. Exported rules/expr/__init__.py:15,39.
  Consumed by config/validation/rules.py:303-325 — at CONFIG time, using a gated name without a configured data source is an error
  ("取值 … 无数据源 —— 需在 config.traffic_source 配置当前生效来源", rules.py:323).
  => "门控名单同步" = extend GATED_NAMES with sys.download_month + the sys.wan_*/sys.total_*/sys.lan_* families.
- Tests pinning: tests/unit/test_expr_eval.py, tests/unit/test_config_misc.py.

### H5. core/modules/speed_curve_mod.py (351 lines) and traffic_snapshot_mod.py (446 lines)
- speed_curve_mod.py: :45-47 imports traffic_paths + read_source_rows/CODE_SOURCE_MISSING; :119-120 consumes ("global_speed_limit_curve",
  "traffic_source"); :169 source_enabled check; :181-189 empty dat_path => stale + source_missing, no disk read, WARNING once;
  :197 read_source_rows; :203 bad rows WARNING; :211-219 per curve point curves.aggregate(rows, pc.period, today) -> curve_speed(up_bytes,
  pc.upload_points) / (down_bytes, pc.download_points) -> bytes_to_kib.
- traffic_snapshot_mod.py: :43 MODULE_NAME="traffic_snapshot"; :47 TASK_NAME="traffic_snapshot_refresh";
  :52 PERIODS = (("day","今日"),("month","本月")) fixed two rows (consumer = top-bar "今日流量" pill; ND not in the snapshot);
  :56 ANOMALY_KEY="gtm_anomaly" (optional); :59-60 state constants; :63-91 derive_state(source_state, limit_state) priority
  off > stale > disabled > dry_run > ok; :105-111 _history_rows -> [{"date","up","down"}] served via /api/traffic/history (NOT in polling
  responses); :114-120 _period_rows -> [{"period","label","up","down"}] via curves.aggregate; :232-259 refresh (off => publish_off;
  empty path => stale + unavailable_reason; read_source_rows); :285-334 publish_event(day, up, down): ZERO disk read — patches the day
  row from the event's authoritative totals with a per-day HIGH-WATER clamp (_hw) so values never regress (crash-recovery catch_up events
  arrive low). Signature is (day, up, down) only => must grow for wan/lan/availability/gap fields.
  => "按口径取周期累计" lands in :114-120 (snapshot) and speed_curve_mod.py:211 (curve).

### H6. webui/tool_client.py (478) and webui/server/routes/traffic_monitor.py (401)
- tool_client.py: :62 NOTIFY_PATH="/api/traffic/monitor/notify"; :67 _AUTH_HEADER_KEY built as "Auth"+"orization"; :47 _TOOL_TIMEOUT_S=5.0;
  :51 _DEFAULT_HEARTBEAT_S=60.0 (overridden by heartbeat_interval_s from /subscribe, :472); :55 _NOT_READY_POLL_S=3.0; :58 _STOP_JOIN_TIMEOUT_S=6.0;
  :70 ToolUnreachable; :74 read_token(path); :83 call_tool(base_url, path, method, credential, payload, timeout) — the single HTTP primitive;
  :130 TrafficMonitorSubscriber (one thread): :168 agent; :174 sync(); :184 request_relaunch(); :197 stop(); :253 _run(); :273 _pass();
  :337 _desired(); :364 _register() (POST /subscribe); :397 _heartbeat(); :422 _unregister(). Provider check :353-355 (== "global_traffic_monitor" only).
- routes/traffic_monitor.py (FastAPI APIRouter, build_router :200; all under /api/traffic/monitor/*): GET status :206 (always 200; five-state
  + tool /status echo when ready); PUT config :218 (proxy to tool PUT /config, read-then-write); POST autostart (proxy); POST relaunch;
  POST claim (manual primary re-register); POST shutdown (proxy); POST notify :62 (receive face). :137-167 NotifyGate;
  :170-197 _parse_notify_event (six keys, 400 on any bad). New per plan: proxy POST /collector (install|upgrade|uninstall) and POST /import.

### H7. Frontend — src/auto_qb/webui/static/
- Framework: **Vue 3 Options API, global build** — `/shared/vendor/vue.global.prod.js` loaded by each skin's index.html
  (atlas/index.html:161). **NO build step / bundler**: no package.json/vite/webpack/ts under static/; files are served as-is and listed
  explicitly in each skin's index.html manifest (templates `{src:"/shared/tpl/x.html", into:"body"}` atlas/index.html:158; scripts :172-229).
  Load order = manifest order (dialogs_history.js:4).
- Four skins: atlas/, console/, flux/, prism/ (each index.html + style.css + css/) + fx/ (showcase). Shared code in shared/.
- shared/ = 134 files, ~51,900 lines. Traffic-relevant files:
  * shared/tpl/traffic-card.html — the merged "流量与限速" card x-template (#tpl-aq-traffic-card)
  * shared/traffic_card.js (20 lines) — component shell ONLY; inject/provide `ce`; "这里不定义任何方法" (mixin-name collision guard
    tests/webui_static_scan_js.py::_scan_mixin_wiring)
  * shared/config_hub_tm.js (28.7 KB) — root-mixin methods `tm*`: polls GET /api/traffic/monitor/status (:121), relaunch (:157),
    shutdown (:232), claim (:290), PUT config (:351), autostart toggle (:363), last_spike (:378); states ready/launching/launch_failed/
    not_running/not_installed (:112)
  * shared/config_hub.js (37 KB) — root config-editor hub hosting the card; shared/config_editor*.js — generic field editor driven by
    schema_payload() (new enum/object fields render from the schema automatically)
  * shared/dialogs_history.js (40 lines) — openHistory/loadHistory -> GET /api/traffic/history (:14), historyState; hover helpers.
    The daily history chart computeds (historyBuckets/histGeom/histSeries) live in the dialogs root file (shared/dialogs.js).
  * shared/qb_traffic_chart.js (319 KB) + qb_traffic_store.js — qB speed chart (not the daily history chart)
  * shared/tpl/statusbar.html / topbar.html — status bar and "今日流量" pill templates
  * shared/console_hub*.css — cross-skin shared rule family (tail section is the single point)
- memory-bank/conventions/webui.md hard rules (:7-21): :9 menu items are data (CTX_ITEM_DEFS); :10 wording single point shared/wording.js,
  no raw English tokens; :11 token discipline — token-name sets must be EQUAL across the four skins, a new token = added in all four the
  same round; new modals use only `--modal-w-*` tiers; typography/spacing literals frozen by ratchet guard #25; :12 buttons `.bt` family,
  modal tone via _openModal; :13 busy skeleton only via _mgrRun/_panelLoad/_postWaitCmd, no raw sticky toast; :14 tooltips via native `title`
  + `.aq-tip` delegation (no new floating layers; not inside z>90 layers); :16 byte-identical cross-skin rules go to shared/console_hub.css
  tail; :18 fragment-template class <-> CSS pairing guard (tests/unit/test_webui_static_skins_skin.py::test_frontend_colstyle_tpl_class_css_paired);
  :19 statusbar speed group 13ch fixed slots (shared/console_hub_panels.css; e2e statusbar-speed-geometry.spec.mjs); :20 motion via data-fx +
  window.AQB_FX, every @keyframes needs prefers-reduced-motion, atlas/prism/console reference nothing in shared/fx/; :21 dark theme only,
  `color-scheme: dark` mandatory.
- Plan's new card states (未安装/运行中/已停止/待升级/总量口径/当日缺口/上次失败) + "no modal, dismissible status-bar hint" extend
  config_hub_tm.js + traffic-card.html + statusbar.html; any NEW file must be added to all four skins' manifests the same round.

### H8. docs/configuration.md traffic sections
- :420 "## 全局限速曲线"; :426-434 data source configured once in top-level traffic_source (provider switch); :467 curve sort by period;
  :481 "### 流量数据来源：Traffic Monitor"; :497 "## 整机流量监视器工具（global-traffic-monitor）";
  :584 "### auto-qb 侧配置（traffic_source）" (YAML sample :588-593; :603 strict exclusivity / no silent fallback;
  :605 two cadences + third fast path = gtm events patch the pill with zero disk read; :608 "启用" vs "关闭工具" are different things);
  :622 "### 迁移：从 Traffic Monitor 切到整机流量监视器（检查单）"; :679 "## qB 流量采样（qb_traffic）".
- Guarded in part by tests/unit/test_config_schema.py::test_docs_config_facts_match_code (:408).

### H9. e2e layout + contract tests
- tests/e2e/ = 93 entries: *.spec.mjs + harness.mjs (148 lines) + global-teardown.mjs + lib/ (dt-dead-class, errors, gestures, mode,
  probes, route-cleanup, scope_ring, traffic-stream, vm). Config playwright.config.mjs at repo root. Specs are .mjs with `// @ts-check`.
- Harness (harness.mjs:1-16): stub server = scripts/ui_harness.py — real auto_qb.webui.create_app + real QbManager + FakeClient +
  synthetic seeds, long-running under Playwright webServer; port via OS (`--port 0`, captured by WAIT_STDOUT :38 into UI_HARNESS_PORT);
  modes via E2E_* env; "每次改前端" gate = `npm run test:e2e:fast` (@fast subset); full matrix run serially (.commands/dev/config.toml dev.e2e).
  Specs use baseUrl() lazily and installRouteCleanup(test) (flaky-timing guard, tests/test_flaky_timing_guards.py scanner 5).
- Traffic-related e2e: gtm-alert.spec.mjs (anomaly banner; patches only status.traffic.gtm_anomaly via route.fetch; SKINS = prism|atlas),
  traffic-source-switch.spec.mjs (ce-injection regression for the traffic_source master switch), traffic-fx-*.spec.mjs,
  traffic-gap-zones, traffic-grid-stability, traffic-store-seam, traffic-stream, statusbar-speed-geometry, settings-backup.
- Unit contract tests (tests/unit/): test_web_traffic_monitor.py (routes); test_web_traffic_monitor_notify.py (six-key receive face);
  test_tool_client.py + test_traffic_monitor_client.py (subscribe/heartbeat/unsubscribe);
  test_traffic_source_agent_{probe,spawn,state}.py; test_traffic_source_paths.py; test_traffic_source_reader.py;
  test_traffic_snapshot.py; test_speed_curve_traffic.py; test_config_traffic_monitor.py; test_web_traffic_limit_card.py;
  test_webui_static_dom_panel_gtm_alert.py; test_ui_harness_gtm_sandbox.py; test_ui_harness_traffic_pump.py.
  GTM side: tools/global-traffic-monitor/tests/server_support.py + test_server*.py. "两侧契约测试同轮跑" = both suites in one round.

---------------------------------------------------------------------------------------------------
## I. KB mechanics

- `commands show kb.step` (from repo root; `commands` = /c/Users/11059/bin/commands; task shell `uv run python .agents/skills/memory-bank/scripts/task_state.py step`, timeout 60s):
  usage `commands run kb.step -- <address> <step-id> <state> [--evidence '...'] [--reason '...']`;
  <address> = task key | task YAML path | issue slug or .html path | plan topic or .html path | old topic (must be unique), or --key/--issue/--plan;
  **accepted step states: open / done / blocked** — done REQUIRES --evidence, blocked REQUIRES --reason (stored in step.evidence);
  transitions open->done/blocked, blocked->open/done; done is terminal; same state = idempotent no-write.
  First step leaving open -> task/plan/issue auto In Progress; all done + evidence + no hold -> auto Done; blocked/hold keep In Progress.
  Cascade only via the task's explicit plan/issues[] bindings; multi-issue tasks flip together. On success prints `NEXT: kb.wrap`.
  `--define` registers a NEW step on an existing task (unknown step id without the flag => rc=1, no silent creation); terminal
  (Done/Dropped) tasks refuse registration. Any error => rc=1 and zero partial writes.
- `commands show kb.wrap` (shell wrap_session.py, 60s): appends a kb.wrap bookkeeping event (events + checksum) to the task found by
  artifact address; --topic/--key/--issue/--plan are four-way-exclusive; ambiguity => rc=1 with candidates and zero writes; --archive is a
  fallback address only (kebab or path); no task YAML => hint only, zero writes; same `did` idempotent; since P2 it does NOT create/raise
  active-context slices nor edit legacy .md archives (closing view = kb.active). Shape in the simdjson commit: event with
  `command: kb.wrap` and `to: '<summary>'` plus a checksum bump.
- `commands run kb.pit show kb-subagent-concurrency` (class kb, status open):
  trigger: dispatching several foreground subagents in one message (e.g. review faces), or dispatching foreground while background agents
  run; diagnose: agent call fails with `user concurrency limit exceeded`, the same prompt succeeds when re-dispatched alone;
  fix: check for a wake-able instance first (subagent-lifecycle skill, unlimited backoff), else RE-DISPATCH the rejected face ALONE —
  do not change the prompt or shrink the task, and do not serialize the whole round because of one rejection; plan with the cap as a given
  (prefer background agents, leave headroom). guard: none recorded.
- `kb.find`: 7 classes / 861 entries — backend 146, docs 14, git 53, kb 71, ops 38, testing 260, web-ui 279. Class REQUIRED; zero hits in a
  class auto-falls back to the whole library with an explicit notice; only a single hit prints the body; every miss is APPENDED to
  memory-bank/pitfalls/_data/_misses.jsonl (a tracked file).
- kb.find results for this topic — 6 queries, ALL 0 hits (with fallback): "MSVC cl.exe 编译失败或工具链找不到"; "cmake 配置或构建 C++ 工程失败";
  "C++ 构建产物或链接运行库出问题"; "需要管理员权限或 UAC 提权失败"; "Windows 服务安装或 ETW 会话创建被拒绝";
  "vendored 第三方库或离线依赖快照校验失败". These appended 6 lines to memory-bank/pitfalls/_data/_misses.jsonl at 2026-12-27T03:13:46–50+08:00
  (the only repo change from this survey; `git diff` shows exactly +6 insertions in that one file).
- Cross-checked by read-only grep over memory-bank/pitfalls/_data/**/*.yaml: cmake/CMake 0 files; OpenCppCoverage 0; LocalService /
  CreateService / "Windows 服务" 0; MSVC|vcpkg|cl.exe|msbuild 1 (testing/tmpdir.yaml — unrelated, about TMPDIR); "ETW" 12 files but all
  false positives (n-etw-ork / vi-etw). => **The KB has NO pitfall for MSVC/cmake/C++ builds, OpenCppCoverage, Windows service install,
  ETW session creation, or vendoring.** These will be new pits.
- Elevation-adjacent pits that DO exist:
  * backend/windows-onlogon-autostart-elevation.yaml — `schtasks /SC ONLOGON` rejected (rc=1 拒绝访问) for standard users; fix = HKCU Run
    REG_SZ via winreg; Run value hard limit 260 chars (fail-fast before write); "已注册" judged by value existence, register() overwrites
    unconditionally; leftover schtasks tasks must be deleted manually. Guard: tools/global-traffic-monitor/tests/test_installer.py.
  * ops/agent-cmd-symlink-privilege-uac-runas.yaml — the agent command context lacks SeCreateSymbolicLinkPrivilege: os.symlink false-red;
    confirm with `whoami /priv`; a true UAC elevation is required. Directly relevant to "non-elevated parent launches an elevated service
    install": the UAC prompt must be a real elevation, not an agent-context quirk.
  * backend/alias-links-winerror-1314.yaml — WinError 1314 (ERROR_PRIVILEGE_NOT_HELD) is ALSO returned for path-length problems
    (>= 260 chars); classify by path length FIRST, then privilege (single point infra/alias_fs.py::classify_link_failure).
    Relevant to a service under %ProgramFiles%\global-traffic-monitor-cpp\.
  * passing mentions of 提权/UAC: backend/alias-links-reparse-data-buffer-junction-mountpointreparsebuffer-flags.yaml,
    ops/host-forward-daemon.yaml, ops/vnu-gate-bootstrap.yaml, testing/py313-mkdir-0700-protected-dacl.yaml.

---------------------------------------------------------------------------------------------------
## Cross-cutting decision points surfaced by this survey (not stated in the plan)
 1. tools/qb-crash-capture and tools/sim are not C++; the only C++ precedent under tools/ is etw-lan-bucket (C++17, VS generator, self-test ctest).
 2. The `cpp.*` command package cannot build a new tool dir without editing _common.py / doctor.py / test_cpp_pkg.py (all assert src-cpp).
 3. No /MT convention exists; src-cpp is shared-CRT + vcpkg DLLs. Static CRT + source vendoring is new ground.
 4. Vendored source lines COUNT in the review gate (precedent 90d167b93: 10,348 lines, 3 faces, 2 rounds). No config exclusion exists;
    the only levers are BOOKKEEPING_PREFIXES (hard-coded, two copies) or the dangerous generated_list_cmd.
 5. Vendored C++ will trip the sensitive-face regex (token/secret/password) => mandatory review + 安全 face on the vendor commit.
 6. .exe = 0 reviewable lines via numstat, but only reliably once `*.exe binary` is in .gitattributes (today: no exe rule, no exe tracked).
 7. CI has NO OpenCppCoverage and NO Windows coverage job; windows-2022 has MSVC + VS-bundled CMake (green cpp-skeleton job proves it).
 8. The KB is empty on C++ build / service / UAC pitfalls; the three elevation pits that exist are listed in I.
 9. .gitignore:5 `test.py` tree-wide trap; no generic build/ ignore — the new tool needs its own .gitignore.
10. LocalService ETW capability is unverified anywhere in the repo; the experiment has no admin check and no service code at all.
