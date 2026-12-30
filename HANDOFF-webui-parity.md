# HANDOFF — webui-parity（C++ 重写：WebUI 98 路由逐条复刻）

> 交接对象：下一位接手本切片的 agent。本文件只讲「现在在哪、还剩什么、怎么接」。
> 计划源：`memory-bank/plans/26-12-24-0523-plan-cpp-core-rewrite.html`（切片 `webui-parity`）
> 任务档案：`memory-bank/tasks/26-12-24-0523-cpp-core-rewrite.yaml`
> 用户已拍板：① issue `cpp-state-protocol-parse-int64-sign` 纳入本切片（已修）；② 口径 = Python 98 条路由**全量逐条复刻**（含外部工具依赖路由，按 Python 契约诚实降级，不伪造成功）。

## 1. 分支与提交

- 工作分支：`impl/webui-parity`（从本地 `develop` 的 `452de7ac7` 切出），已推送 `origin`（gitee）与 `github` 镜像；**未合回 develop**，等待用户提交指令。
- 提交序列（本地 + 远端）：

| 批次 | commit | 内容 |
| --- | --- | --- |
| S1 | `af766bd6d` | 修 parse_int64 负号（issue 已关）+ 98 路由扩展基座 |
| S2 | `2b287c635` | QbClient 19 个 qB 写/读方法 + server_state/alt 限速/HR 自动标签数据缺口 |
| S3 | `d090480c5` | `WebRouteDispatcher` 基座 + 同步命令桥 + torrent_detail 17 路由 + static_ui 3 重定向 |
| S4 | `252926401` | torrent_cmds 单种子 15 条写/预检路由 |
| S5 | `4fb0072d4` | torrent_cmds 其余 10 条 + groups 写 4 条 |
| S6 | `912c27442` | relocate_chain 3 + fs 4 + keys 2 + sites/missing 1 + expr/eval 1 |
| S7 | `147c8ef68` | hr 5 + backup 2 |
| S8a | `678955049` | traffic_monitor 9 条路由（+ r2 安全面 1 条 minor 修补）与交接文档 |

> S8a 特殊说明：因额度中断，**未跑完整 `commands run cpp.verify`**，只做了增量 `commands run cpp.build`（11 目标全链链接通过）与 `test_web_routes_traffic_monitor.exe`（`[PASS]`）。评审闭环按用户指示用原始 git 提交跳过：r1 的 14 条发现（1 major F9/F10 在测试面 + minor）已全修，r2 安全面 1 条 minor（dat 路径符号链接/Windows 尾随点空格逃逸）已在提交前修掉；r2 正确性面与测试缺口面**未跑**。交接方请补跑 `commands run cpp.verify` 确认全绿。

## 2. 现有架构（改代码前必读）

- 组合根：`src-cpp/apps/auto_qb/app.cpp`；`run_app()` 里 `wire_web_extension_routes`（见 `web_routes.hpp:312`）把 dispatcher 接到 `WebuiModule::set_extension_handler`。
- 路由登记：`src-cpp/modules/webui/src/module.cpp:1460-1545` 的 `extension_routes` 表，把 Python 侧剩余路由登记成「extension 路由」；命中后走注入的 handler，未注入/未命中返回显式 501（`write_route_not_implemented` / `traffic_stream_not_implemented`）。
- 扩展路由核心：`src-cpp/apps/auto_qb/web_routes.hpp`（316 行）：
  - `WebRouteDeps`：qb / store / sync / writes / ops / grouping / web / hr / processor / config 指针 + `runtime_post` + `live_config` + `cache` + `tool_call`（外部 gtm 工具桥，C++-only 构建为空 → 代理路由诚实降级）。
  - `WebRouteDispatcher`：`add(method, pattern, handler, regex)` / `handle(req)`。
  - 同步命令桥 `dispatch_web_write(deps, command, payload)`：HTTP 线程提交 `web.commands().submit()` + `runtime_post()` 唤醒主循环 → 主循环 `drain_web_commands` → `WebCommandProcessor::process` 分发到 `execute_*_command` → HTTP 线程有界等待（默认 3000ms）拿回执并按 `WebCommandProcessResult` 返回状态码/JSON；超时 504、`--once` 无事件循环 503，**绝不伪造 202/成功**。
  - 共享 helper：`parse_body` / `current_config` / `int_param` / `float_param` / `bool_field` / `string_field` / `list_field` / `valid_category_name` / `valid_tag_name` / `mask_sensitive_config` / `content_disposition` / `require_torrent_param` / `domain_validation_error`，以及各批 `*_command_names()` 白名单集合（命令名必须进白名单，否则 `/api/commands` 可绕过校验）。
- 各批路由文件（均只新增独立文件，互不重叠）：

| 文件 | 行数 | 导出 |
| --- | --- | --- |
| `web_routes.cpp` | 856 | dispatcher/桥/`execute_webui_domain_command` + torrent_detail |
| `web_routes_torrent_cmds.cpp` | 380 | `register_torrent_cmds_routes` / `execute_torrent_cmds_command` |
| `web_routes_torrent_bulk.cpp` | 523 | `register_torrent_bulk_routes` / `execute_torrent_bulk_command` |
| `web_routes_misc.cpp` | 741 | `register_misc_routes` / `execute_misc_command` |
| `web_routes_hr_backup.cpp` | 687 | `register_hr_backup_routes` / `execute_hr_backup_command` |
| `web_routes_traffic_monitor.cpp` | 454 | `register_traffic_monitor_routes` / `execute_traffic_monitor_command` |

- 测试文件：`src-cpp/tests/unit/test_web_routes_*.cpp`（6 个，均在 `src-cpp/tests/CMakeLists.txt` 注册），单批 350–1000 行。
- 关键约束：领域模块互相不得 include（`cmake/check_dependencies.py` 守卫）；写操作只在主循环执行（HTTP 线程只读）；测试用唯一临时目录（避免多 clone 撞固定 TEMP）；golden 33 文件不得变。

## 3. 已完成覆盖（98 条路由口径）

- 原生（module.cpp 原有约 38 条）：state/config/commands/logs/torrents 列表/categories/tags/speed/mode/traffic/qb/torrent、transfer 的 3 条 GET、static 与 SPA 等。
- S3–S8a 扩展：torrent_detail 17、torrent_cmds 25、groups 写 4、relocate_chain 3、fs 4、keys 2、sites/missing 1、expr/eval 1、hr 5、backup 2、traffic_monitor 9、static_ui 3 重定向。
- 已用清单测试（S1 建立的 98 条 method+path 对照）保证无 404、405/Allow 与鉴权 guard 未被遮蔽。

## 4. 剩余工作（按序执行）

### S8b（剩余 3 条路由，约 500–700 行含测试）
1. `GET /api/traffic/qb/stream`（SSE）：`module.cpp:3687 handle_traffic_stream` 目前直接 501 `traffic_stream_not_implemented`（已有 `extension_handler` 转交口，但 dispatcher 未注册）。对照 `src/auto_qb/webui/server/routes/traffic_stream.py` 复刻：事件名/字段/心跳/首帧快照、`scope` 参数、客户端断开清理。C++ 侧先确认 `platform/http_server` 是否支持流式分块响应（长连接/`Transfer-Encoding: chunked` 或等价写回调）；若不支持，需在 platform 层做最小流式能力或按 Python 契约用现有 SSE 机制（`module.cpp` 若已有 SSE 路由 helper 可复用，先 grep `text/event-stream`）。**注意**：不伪造推送——没有真实事件总线时，用现有流量快照周期轮询生成事件并按真实数据出帧，断开即停。
   - SSE 不进同步命令桥（长连接会撞 3000ms 超时），需独立 handler 且不进写白名单。
2. `POST /api/transfer/run`、`POST /api/transfer/test`（2 条）：`module.cpp:3774 handle_transfer_write` 已做原生入参校验（target 存在/启用、`hashes` 字符串数组等）并在末尾（3852 行）转 `handle_extension_route`，dispatcher 当前无 handler → 501。对照 `src/auto_qb/webui/server/routes/transfer.py` 与 S2 已补的 transfer 端口，实现 `register_transfer_routes` + `execute_transfer_command`（新文件 `web_routes_transfer.cpp`，避免改别人文件），接入 `wire_web_extension_routes` 与白名单，并新增 `test_web_routes_transfer.cpp`。
3. 收尾该批：`commands run review.dispatch` → 3 个只读评审子代理（正确性/安全/测试缺口）→ `review.finalize` → 修发现 → 复评 → `commands run kb.wrap -- --topic cpp-core-rewrite --did "..."` → 提交。

### S9 全量验收与文档回写（约 300–500 行）
- 98 条路由全覆盖核验：核对每条 Python 路由在 C++ 端返回非 501（除按契约应 501/202 的降级路径外），产出对照结果。
- 黄金 HTTP 响应差分：用 `src-cpp/tools/webui_snapshot_fixtures.py` 对比 Python/C++ 的 `/api/state`、`/api/config`、`/api/commands`、`/api/torrents` 等关键响应结构（字段名/类型/null 语义）。
- 前端 e2e 冒烟：playwright 配置在根 `playwright.config.mjs`，跑前端主流程（列表/详情/单种子控制/设置/HR/迁移/流量监控）无 4xx/5xx 及控制台错误。
- 托盘边界核对（tray 仅 UI 壳层，不新开业务口径）。
- 文档回写：`src-cpp/ACCEPTANCE.md`（§3 剩余清单清零/保留显式降级项）、`src-cpp/README.md`、计划切片状态、`kb.wrap` 记 S9 事件；跑 `commands run test.full`（Python 全量）并把数字写进基线切片（不手抄数字）。
- 合并：`git rebase develop` 保线性（不推送），等待用户提交指令再 `ship.commit`（推送）。

## 5. 交接注意（踩过的坑）

1. 提交闸门：本分支是本地分支无远端 → 子智能体开工**不要**跑 `my-commit-flow.sync`；每批正常流程是 `review.dispatch` → 3 面评审 → `review.finalize` → 修 → 复评 → `kb.wrap` → `ship.commit -- --no-push`。若用户再次要求跳过评审，直接用原始 git commit（首行 `<gitmoji> <中文一句>` + 空行正文），推送 `git push origin impl/webui-parity` 与 `git push github impl/webui-parity`。
2. 本地 `commands` 包装脚本：新 clone 若 `commands` 报宿主错误，先跑 `.venv/Scripts/python.exe .agents/skills/commands/scripts/install_wrapper.py --cwd-only` 生成 `commands.cmd`（本 clone 已生成）。
3. 测试占锁：Windows 上偶发残留 `test_*.exe` 占构建产物，只能用 `commands run dev.clone-kill -- --match <name>.exe`（先不带 `--yes` 看清单再 `--yes`），**禁止 taskkill**。
4. 单批改动控制在 700–800 行（含测试），不重构既有基座、不顺手修计划外缺陷（入池 issue）；每批新文件独立命名，避免写冲突。
5. 评审常见扣分点（沿用这批的规避清单）：JSON 非对象/缺字段/类型错误、NaN/∞/负数边界、路径穿越（`..`、绝对路径、Windows 尾随点空格、符号链接用 `weakly_canonical`）、403 门控与两步确认缺失、命令白名单漏项、离线/外部工具缺席时伪造成功、下载头 `Content-Disposition` 转义、SSE 断开清理、测试覆盖缺口（每条分支都要有用例）。
6. 禁碰：`config.yml`、`auto-qb-data/`；禁读 `.agents/skills/` 下代码（`SKILL.md` 除外）。

## 6. 快速自检命令

```
commands run cpp.build                      # 增量构建（约 10s）
commands run cpp.verify                     # 全量验证：doctor/configure/build/ctest/golden/依赖方向/version_smoke（约 3.5 分钟）
commands run review.dispatch                # 开评审轮（取派遣单与新基哈希）
commands run kb.wrap -- --topic cpp-core-rewrite --did "..."   # 记账（提交前）
git push origin impl/webui-parity && git push github impl/webui-parity
```

## 7. S9 收尾状态（2026-12-30，HEAD `867da0d69`，本地未推送、未 rebase）

S8b 三条路由（SSE `GET /api/traffic/qb/stream`、`POST /api/transfer/run`、`POST /api/transfer/test`）已在 `867da0d69` 本地提交。S9 全量验收结论：

- **98 路由覆盖**：金清单 `tests/unit/test_web_route_manifest.py` `_GOLDEN_ROUTES` 98 条全部落在 C++ 注册面内（原生 `module.cpp` 32、命令分发器 65、静态 SPA 兜底 1），无遗漏；未知 API 路径回 JSON 404、方法不匹配回 405 + `Allow`，无 404/405 遮蔽。显式诚实降级项（open-path / traffic_monitor 工具桥 / claim / relaunch / 条件性 relocate·bulk·skip-check 执行器）清单与错误码见 `src-cpp/ACCEPTANCE.md` §3.1；transfer 两条路由生产根已装配，真实失败路径为 400 `transfer_target_unavailable` / 502 `transfer_batch_failed`，501 `transfer_unavailable` 仅测试置空依赖时触发。
- **黄金 HTTP 差分**：`webui_snapshot_fixtures.py --mode check` 34 个捕获 0 失败；`golden_replay` 33 个黄金文件离线校验绿。缺口：脚本无 Python↔C++ 并排采集差分模式，本环境未跑 live 双端对比。
- **前端 e2e**：`node_modules` 已装、selfcheck 转绿；主流程子集 27 passed / 2 failed，两条失败均在 `traffic-stream.spec.mjs`（SSE 重连后徽标未消显，单独重试确定性复现；`git diff b30d61d50..HEAD -- src/auto_qb/webui/static scripts/ui_harness.py tests/e2e` 为空，与本分支 C++ 改动无关）。现有 harness 桩起的是 Python 产品（`ui_harness.py` + FakeClient），**未接 C++ 后端**。
- **托盘边界**：仅 UI 壳层，无设置窗口/无 GUI 框架/无业务口径新开；证据 `src-cpp/modules/platform/include/auto_qb/platform/tray.hpp`、`tray.cpp`、`tray_win32.cpp`、`tray_app_controller.hpp` 与 `app.cpp:2170-2232` 接线。
- **验证**：`commands run cpp.verify` 全绿（CTest 全过、`verify_golden` 绿、版本冒烟 0.2.0）；`commands run test.full` rc=0（数字由自动基线切片落盘，不在此手抄）。

归编排方/后续批次处理（本 S9 未做）：`kb.wrap` 记账、`rebase develop`、`ship.commit`/推送；待裁决项：`/api/state` 列表行富化层（站点/HR/分组/relocate）与 `/api/status` `paused` 口径（Python 为暂停开关布尔，C++ 当前为暂停种子计数）、e2e 接 C++ 后端、并排 HTTP 差分夹具。
