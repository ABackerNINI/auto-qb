# 26-11-28-webui-open-path-hang — WEBUI 打开目标文件夹偶发卡死：取证与异步隔离修复

**Status:** Done
**Added:** 2026-11-28 07:41
**Updated:** 2026-11-28 07:41
**Summary:** 根因未确证（真机现场未捕获，qB 离线/无前台条件），按 D7/S1' 走未确证加固：同步 Shell/DCOM 调用隔离+硬超时、deferred 终态回执、前端两段式三态落地，全量全绿见 kb.baseline；属加固非修复，不宣称已修复。
**Topics:** webui-open-path-hang
**Refs:** memory-bank/plans/26-11-28-0730-plan-webui-open-path-hang.html, memory-bank/issues/26-11-28-0731-bug-webui-open-path-hang.html, memory-bank/pitfalls/web-ui/plan-decision-vs-static-guard.md, memory-bank/testing/baselines/26-11-28-2006-webui-open-path-hang.md

## 本篇只回答

怎么在「先稳定复现并抓到根因」的前提下修复 WEBUI 打开目标文件夹偶发卡死，以及抓不到现场时如何诚实降级为加固。方案细节见计划（Refs 第一条）。

## 原始请求

1. WEBUI 使用「打开目标文件夹」时偶尔导致 auto-qb 卡死，彻底无响应，WEBUI 断联，无相关 log，无法 Ctrl+C 退出。
2. 触发平台：Win11 uv 直跑；触发方式：选中种子按键盘 o；右键菜单未测但猜测一致（后端问题）。
3. 只是偶尔触发，强关终端重启后选同种子正常。
4. 先分析原因（已完成：同步 Shell 调用占死 uvicorn worker + 置前 Win32 调用两个嫌疑面）。
5. 后续指令：grilling 然后出修复计划；Q4 选 c+a——**需要找到根因、稳定复现，再确定方案是否适用**；Q8 强调常规 <2s 无感、慢 Shell 显示「正在执行」、避免用户再点一次；其余按推荐。

## 思考过程与决策

四轮 grilling（Q1-Q12 + Q8a/b/c）全部拍板，逐条记在计划 §06（D1-D15）。关键取舍：

- **根因未定不先修**：用户明确要求先稳定复现再定方案，故设计树根改为「取证 gate」，修复是 gate 通过后的后置分支；gate 空手走「未确证加固」而非宣称修复（D4/D7/D14）。
- **命令队列不能直投**：handler 在主循环同步执行，投进去只是把阻塞搬到主循环、违反单一写线程；改走 transfer 已验证的 deferred 回执通道（后台跑完→回灌→主循环 set_result）（D1/D9）。
- **时延与状态的平衡**：常规 <2s 不弹 toast（延迟 2s 才显示 busy），慢 Shell 有「正在执行」，同目标在途连点被 inflight Set 吞掉（D8/D10/D11）。
- **置前不倒退**：置前是历史三轮修出的体验，保留但搬进同一隔离边界、加总时限，失败静默语义不变（D3）。
- **诊断不碰配置**：faulthandler 看门狗用环境变量开关，绕开「新配置键进 validate_config+schema」的成本（D12）。

三份只读事实清单（命令队列/日志/真机基建、诊断工具、异步回执）均已并入计划 §02/§03，避免计划落地时重新调查。

**S0.4 / D14 判决（2026-11-28）**：静态取证确认同步 Shell/DCOM 调用全无超时（`utils.py:433/464/512/530/532`），故障注入确定性证明「Shell 挂起→请求线程占死→WEBUI 断联」症状链，根因落在猜测①（同步 Shell/DCOM 调用挂起占死 uvicorn worker）面上；无证据指向 D14「不适用」分支（GIL/ctypes 其他根因），故异步隔离修复方案判适用。**但真机现场未捕获**（S0.3 未复现，qB 离线/无前台条件），按 D7/S1' 走「未确证加固」——根因未确证，属加固非修复，不写已修复。

**D10 两段式改判（用户 2026-11-28 拍板更正）**：原「`_finishToast` 原位改文案」与现行静态守阵 `webui_static_scan_js.py:608-660` 冲突（守阵强制 sticky 只能由 `_runningToast` 建、结算走 `_settleRunningToast`，全栈调用点下限 10，否则回执快时用户读作「第一个窗口被第二个顶掉」）；改采两段式：`_runningToast` 延迟 2s 显示 busy、`_settleRunningToast` 归档 busy 条并另起结果条，计划 §03/§06 D10 与前端实现同步改口径，原方案废弃。坑档 `web-ui/plan-decision-vs-static-guard`。

## 实现计划

分三期，完整步骤与判据见计划 §04：S0 取证 gate（埋点+看门狗、故障注入、真机复现、适用性判决）→ S1 修复（后端 deferred 回执 + 隔离；前端三态 + 幂等闸）→ S2 验收（守阵同步 + 真机 20+20 次）。gate 不通过走 S1' 加固分支。

## 子任务状态表

| 步 | 内容 | 状态 |
|---|---|---|
| S0.1 | 端点 INFO / Shell DEBUG 耗时埋点 + 环境变量 faulthandler 看门狗 | Done |
| S0.2 | 故障注入：patch `_win_shell_open` 为挂起，验证请求线程占死链 | Done |
| S0.3 | 真机 CDP 重复按 o/右键 + 前台条件叠加，抓现场或记录未复现 | 未复现（qB 离线/无前台条件） |
| S0.4 | 按 D14 判决方案适用性，结论写回本节 | Done（判决见「思考过程与决策」） |
| S1.1 | 后端：新 open_path 命令 + deferred 回执 + Shell/置前 daemon 隔离与超时 | Done |
| S1.2 | 前端：cmd_id 等待 + 2s 延迟 busy + inflight 闸 + 复制路径兜底（两段式） | Done |
| S2 | 守阵同步与新增用例 + 真机 20+20 次冒烟 + 全量测试 | 守阵/新增用例/全量 Done；真机 20+20 未实跑（环境缺 qB/前台条件） |

## 进度日志

### R0 · 立档 (2026-11-28)

完成原因分析与四轮 grilling 拍板；建计划 HTML、任务档案、issue 三件并补齐双向认领链。尚未动任何代码——下一步是 S0 取证 gate，未拿到根因证据前不进 S1。

### R1 · 实施完成 (2026-11-28)

五批提交随本专题入库：`3a9815c5`（S0 取证埋点与确定性复现）、`f56046f5`（看门狗覆盖运行期并防启动看门狗误 cancel）、`3a28c256`（S1.1 批次1 daemon 隔离执行入口与硬超时契约）、`07263f57`（S1.1 批次2 端点改 enqueue 与 deferred 终态回执）、`446370d7`（S1.2 前端两段式三态与按目标幂等闸）。全量测试全绿（实测数字见 kb.baseline）；前端 e2e open-path-three-state 4 passed 为桩真跑。

口径（硬约束）：按 D7/S1' 走「未确证加固」分支——S0.3 未复现（qB 离线/无前台条件）、S2 真机 CDP 20+20 未实跑（环境缺 qB/前台条件），根因未确证，属加固非修复，不写已修复。S0.4 判决见「思考过程与决策」（根因落猜测①面，无 D14「不适用」证据，方案适用但真机现场未捕获）。拍板方案与静态守阵冲突按 D10 两段式改判处置，坑档 `web-ui/plan-decision-vs-static-guard`。
