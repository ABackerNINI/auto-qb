# WEB UI 浏览器断言 (e2e)

> 摘要: 前端渲染逻辑只能靠真浏览器验 —— `tests/e2e/`(@playwright/test, 全量单点)的用法、断言清单、以及断言设计的全部已知坑。
> 触发: 冒烟, 浏览器, 前端改动, ui_harness, e2e, Playwright, agent-browser, 双 UI, 乐观 UI 断言, 红绿双验

## 为什么必须做

- **前端渲染逻辑无法靠 pytest 覆盖**: 模板表达式错误(computed 当函数调用等)会让页面整块空白而**测试全绿** ⇒
  改前端必须做浏览器冒烟(假 qB + 临时 data_dir, 完事清理)。
- **半个例外**: 整包 JS 语法损坏 / 模板引用缺失静态资源属**纯静态可判定**, 已由 `test_frontend_static_bundle_health` 守阵; 模板 / 表达式错误仍只能真机看 —— 白屏判别归坑档, 见 [pitfalls/testing/smoke.md](../pitfalls/testing/smoke.md)「整页白屏」条。

## 断言轨道(环境与安装见 [browser-env.md](browser-env.md))

> **断言轨道只有一条**: `tests/e2e/`(@playwright/test)是 WEB UI 浏览器断言的**全量单点**。
> `agent-browser` 只作人工开页 / 快速看渲染的辅助, 不承载断言。

## 怎么跑

- `scripts/ui_harness.py` —— 起一个**真 `create_app` + 真 `QbManager` + `FakeClient` + 合成种子**的桩服务
  (`--torrents N --groups N --port P --cmd-result ok|error|hang --state-revert-ms N --skip-check-menu on|off
  --hr-scene on|empty|off`; `--port` 默认 0 = 由脚本取号, 排障时才显式传具体口)。e2e 轨道下由
  `playwright.config.mjs` 的 `webServer` **自动起停**(桩 `--port 0` 由 OS 分配, `webServer.wait`
  从启动行捕获实绑端口并经 `UI_HARNESS_PORT` 回传给 spec; `reuseExistingServer: false`),
  不需要人工先起, 也无需预知或指定端口。
- `commands run dev.e2e` —— 跑 `tests/e2e/` **全量集**(@playwright/test, chromium, prism/atlas 双皮肤循环)。
  双皮肤是**冒烟运行时预算**口径(`harness.mjs` 的 `SKINS`), 不是能力限制(桩服务静态挂载通用, 四皮肤都能访问);
  跨皮肤**只读测量**类断言(如 `views.spec` 的做种时间格行高守阵)走 `SKINS_ALL`(四皮肤, 数据驱动同一份断言体)。
  spec 分工: `views.spec`(渲染健康/视图/筛选器/轮询分档) ·
  `multiselect-shows.spec`(追剧 + 多选右键, 存量 flaky 所在块) · `optimistic.spec`(乐观 UI 全家) ·
  `menus.spec`(菜单族 + W5-off fail-closed) · `perf.spec`(性能埋点, 阈值逐字保留) ·
  `hr-history.spec`(HR 表③) · `column-prefs.spec`(列设置守阵 ×5) ·
  `missing-sites-import.spec`(issue 26-11-04-2312 驱动的补齐: 设置→站点「导入缺失站点」三分支 + 零 PUT 落盘)。
- **「每次改前端」门禁**: **`npm run test:e2e:fast`(`--grep @fast`)绿**; 触碰乐观 UI / 菜单 / 列设置时**加跑对应 spec 文件**
  (dev.e2e 支持传 spec 路径过滤); 全量矩阵轮(ok|error|hang × skip-check on|off ×
  hr-scene on|empty|off × torrents 规模, 六行命令见 `.commands/dev/config.toml` 的 `dev.e2e` note)
  在收尾 / 排障时**串行人跑, 每轮独立起桩**(env 组合决定桩形态, 参数名与 ui_harness.py CLI 一一对应)。
- 它验的是单测永远够不着的东西: 乐观 UI 的 pending→回滚、视图切换后的 payload 收敛、滚动总高与末行可达、
  主线程长任务、**批量动作是否真的合成一条请求**(靠请求计数断言 `/api/torrents/bulk` 与逐目标端点的次数 ——
  这类"发了几次请求"的断言单测根本写不出来)。**改前端任何一处渲染/交互逻辑后应当跑门禁。**

## 断言清单要点

> 以下断言语义现由 `tests/e2e/` 各 spec 承载(逐条红绿双验过的历史记录, 判据对新轨同样成立);
> 旧断言名 → 新 test 名的对账映射表在各 spec 文件头注释。

- "轮询间隔按种子量分档"、"滚动到底不塌陷"。
- **P1-2 占位总高 == 全量渲染**(同一帧序列里对照开关两侧 —— 见下方"读数时机"坑)。
- **P0-4 批量合单数请求**(2026-10-05 批量控制条退役后, 入口改走右键批量菜单 —— 与 CTX-03 同一套链路, 只是把 N 放大到 60 验合单规模)。
- **CTX-03 多选右键 = 对选中集合生效**(三视图各一条 + 种子页两条): 选中行右键出"批量暂停"、
  **未选中行右键仍是单目标菜单**(负向对照)、点批量只发 **1** 条 bulk(0 条逐目标)、乐观覆盖整个集合;
  追剧页 Ctrl 选两集 / 辅种页 Ctrl 选两组后右键均出批量菜单。判据刻意分两层 ——
  只验文案会漏掉"文案对、动作错"这个最容易犯的形态, 故文案与**请求计数**两条都要。
- **P0-3 整组 / 整集 / 整剧乐观**(组行 / 集行 / **剧行**各自的 `is-pending` 与状态色翻转 ——
  剧行是 [26-09-19-1959](../issues/26-09-19-1959-bug-webui-show-row-no-pending.html) 补的第三层:
  剧行默认折叠、集行不渲染, **只有剧行能显示"在飞"**)。
- **P0-3 补丁先于 POST**(注入 800ms 命令延迟仍要求 <400ms 出 pending)。
- **P0-3 值覆盖及时落回真值**(量 `pendingOps` 归零, 80~1000ms **带下界**)。
- **P0-3 压暗在回执后及时撤下**(量 DOM `.is-pending` 消失, **<250ms**)。
- **种子页筛选器有数据(计数 = 种子数)**(选项非空 + 计数 == 用 `vm.torrents` 现数的真值 + 弹层 DOM 真有项)。
- **真值事件后不被陈旧快照打回**(`page.route` 注入陈旧 payload ⇒ 行色必须不变、覆盖必须还在;
  再由"快照同意"那一版收工 —— **红验撤掉修复即变红**)。
- **CTX-04 / CTX-05 / CTX-06 右键次级菜单**(双 UI 各四条): ①悬停父项时子面板图标**仍是语义色**
  (读 `.ctx-sub .ico-queue` 的 computed color, 须 == `var(--teal)` 且 != `var(--fg-muted)` ——
  **用色值不用截图**, 修之前恒等于灰); ②移到别的菜单项后 450ms, `.ctx-sub` 必须为 0;
  ③一级 `has-sub` 恰好 1 个且文案「更多操作」; ④复制三项在该面板内。**已对 HEAD 红验**
  (回退棱镜的 CSS 与父项 `mouseleave` ⇒ ①②变红)。
- **BUG-8 刷新后追剧页不空白**、**BUG-9 辅种页复制磁力可用**。
- ⚠ `[prism] P0-3 剧行乐观` 实测抖过一次(双 UI 同轮跑, 机器负载高时 1.5s 轮询内未捕获),
  单 UI 重跑 46/0 ⇒ **时序抖动, 不是回归**; 看到它单独红先重跑一次再判。

### 压暗与值覆盖是**两条独立时间线**, 混量必恒红(2026-09-22 已修过一轮)

- ①压暗(`.is-pending`)由**回执**结束(十几~几十 ms); ②值覆盖(`pendingOps`)压暗结束后继续盖住行值,
  到"服务端快照同意"才释放(真值 +120ms → ver 事件 → 去抖 60ms → 一轮 refresh)。两者混成一条 ⇒ 压暗必然撞下界 ⇒ **恒红**。
- **修法 = 拆成两条, 各量各的对象**: ①量 `pendingOps` 归零, 80~1000ms; ②量 DOM, <250ms。
- ⚠ **②的上界 250 是量出来的、不是拍的**: `.is-pending` 会一直挂到**值覆盖释放**才消失
  ⇒ 上界取 400 会让它**擦线过关**(实测 349/374ms), 压到 250 才必红; 正常路径 ~20ms(12 倍余量)。
  ❗该值**随库规模浮动**(refresh 越慢退化值越大), 3000 种子是定阈值口径。
- **红绿双验**: 注入"回执即 `delete pendingOps`"⇒ 双 UI 变红; 注释掉 `op.grey = false` ⇒ >250 变红; 撤回后全绿。


## 桩服务的行为(会真的改状态)

- **桩服务会真的改状态**(2026-09-19 起, 否则"真值对齐"类断言只会测到"走满 3s", 跟没测一样),
  并靠 `--state-revert-ms`(默认 1500)自愈 —— 真值**被 `/api/state` 取走后**再等这么久还原成初始状态。
  没它的话长驻桩服务会跨轮累积: 跑过一次"整剧暂停"(合成数据里一剧 = 全部种子)之后, 下一轮冒烟
  **所有行都是 `s-paused`**, 4 条"挑一个未暂停的行"的断言**集体假失败**(与被测代码无关)。
- ❗**回弹不能写成"生效后 N ms"的盲定时** —— 实测定时 4s 回弹把一次整组撤下拖到 **4149ms**
  (回弹跑到了前端观测之前, 把真值又改回去了)。
- **命令埋点已补齐两段**: `patchMs`(点击→补丁贴上)与 **`settleMs`**(点击→补丁撤下、行恢复正常)
  —— 两段都必埋, 只埋"贴上"时缺陷只表现为此段延迟, 日志全绿、只能靠用户肉眼报(曾因此连报三次)。
  `[perf]` 阈值按目标数分档(单目标 800ms / >100 目标 2500ms); 无回执(hang)只记不报(走 3s 兜底属设计)。
- 并**内置 A/B 基准**(同进程内关/开窗口化各跑 3 轮对比 refresh 与长任务)。
- 顺带一提: 换 `--torrents N` 跑不同规模的库, 就能量出"单轮 refresh 耗时 × 种子数"曲线 ——
  前端轮询档位就是这么定的(**1000:143ms / 3000:353ms / 5000:~550ms**)。

## 断言设计约定(全是踩过的坑)

- ⚠ **新增断言务必红绿双验**: 把被测优化临时关掉(如把 `bulkAct` 的合单分支短路成 `if (false && …)`),
  确认断言**真的变红**(实测拿到 "bulk 0 次 / 逐目标 60 次"), 再改回跑绿。否则很容易写出一条**"永远为真"的摆设断言**。
- ⚠ **延迟类缺陷必须人为造慢才测得出来**: 桩服务回执与本地 POST 都是**瞬时**的, 而真机大库下命令 POST 可达秒级 ⇒
  "补丁贴在 `await POST` 之后"这种**顺序型**缺陷在本地恒测不出来(冒烟一路 PASS, 直到用户真机肉眼报"点了 2-4s 才变")。
  解法: 用 `page.route(CMD_URL)` 给命令 POST **注入人为延迟**(800ms), 再断言"点击 → `.is-pending`"仍 < 400ms ——
  判的是"**补丁贴在第几行**", 不是"网络快不快"。
  ❗Playwright 新版的路由谓词收到的是 **URL 对象**不是字符串(直接 `u.includes` 会 `TypeError`), 先 `String(u)`。
  点击时刻取**菜单项的 click 事件**(捕获阶段), 不要用 Playwright 的 `h.click()` 时刻 —— 那含鼠标开销(实测虚高 ~250ms)。
- ⚠ **两条反例(都是"摆设断言"的变体, 且都真的漏过了缺陷)**:
  ① **恒真断言** —— `add(ui, "切到追剧视图无异常", epRows >= 0)` 永远为真, 于是"追剧页 0 行"这种整页空白照样 PASS
  (BUG-8 就是这么溜过去的)。判据一律写成 `> 0` / 等值比较;
  ② **某种模式下恒红** —— 批量乐观那条断言在 `--expect-cmd error` 下 `pendingOps` 恒 0(回执瞬间返回,
  乐观窗口在采样前就关了)⇒ 该模式必红 ⇒ **没人跑 error 模式**。按模式分流: ok/hang 断言"覆盖全部目标",
  error 断言"回滚干净"。**"恒红"和"恒真"一样会让断言失去意义。**
- ⚠ **"真值对齐"类断言必须设下界, 且桩服务必须真的改状态**:
  ① 桩服务原本只回 `ok` **不改数据** ⇒ 真值永远不到 ⇒ 任何"pending 何时消失"的断言都只测到"走满 3s 兜底",
  跟没测一样。已加 `ui_harness.py::_apply_truth`(pause/resume 真改 `tor.state` 并 `rebuild_views()`),
  且**先回执、后改状态**(`_TRUTH_DELAY=0.12`)复刻真机补刷新的错位。
  ② 只设上界(<1000ms)会被"假对齐"骗过去: 判定若拿**行上的当前值**跟补丁比, 而那值正是自己上一轮贴的补丁 ⇒
  首轮必匹配、pending 22ms 就清, 断言绿得发亮却什么都没测到 —— 连"落回的是真值(`s-paused`)"那条都照样绿。
  **必须设下界**: 桩服务真值 +120ms 才落 ⇒ `clear` 落在 80~1000ms 才算数。红绿双验过: 把判定改回"拿行上的值比" ⇒ 22ms 变红。
  ③ error 模式没有"等真值"这回事(失败立即回滚 ~21ms), 给它套下界会恒红 ⇒ **按模式把下界置 0**。
- ⚠ **hang 模式(命令永不回执)是第三种模式, 独占一轮跑**: `--cmd-result hang` + `--expect-cmd hang` ⇒
  只跑 `hangChecks()`(双 UI **8 项 0 失败**), 判据 = pending 立即出现 / 3s 兜底清除 / **最终状态色 == 点击前**。
  ❗它判的是「**失败 / 未知绝不留永久假状态**」在无回执场景下还成不成立, ok / error 两轮**都碰不到** ——
  [26-09-19-2141](../issues/26-09-19-2141-bug-webui-pending-timeout-stale-patch.html)(超时后补丁值永久留在行上)
  就是这么溜过三道关口的。hang 下前端 `waitCmd` 超时是 40s, 混进主轮会把一轮拖到十分钟, 故做成**独立模式**。

## 跑之前的两个环境硬要求

- ⚠ `--basetemp` 必须仓外且**不存在**, `COVERAGE_FILE` 必须仓外 —— 四条机制与处置见 [../pitfalls/testing/attachments/tmpdir-baseline-coverage.md](../pitfalls/testing/attachments/tmpdir-baseline-coverage.md)「测试基线的临时目录与覆盖率文件必须落在仓库外」(自 tmpdir.md 外迁的单点)。
- **写 e2e 用例的硬约束**: ①依赖走 `package.json` devDependency(`@playwright/test`), spec 用 ESM `.mjs`
  显式扩展名(根 `type: commonjs` 不改 —— 会连带把 `extensions/*.js` 按 ESM 解析, 见任务档案
  26-10-06-test-playwright-e2e 的决策表); ②Vue 根实例走 `#app._vnode.component.proxy`
  (`__vue_app__._instance` 恒空); ③`@playwright/test` 版本须与本机 chromium 缓存对齐
  (环境侧细节见 [browser-env.md](browser-env.md), 取实例与读数时机的坑另见
  [../pitfalls/testing/smoke.md](../pitfalls/testing/smoke.md))。
