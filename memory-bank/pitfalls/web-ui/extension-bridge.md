# 浏览器扩展 ↔ 本地端点

> 摘要: 扩展是**装在用户浏览器里**的交付物 —— pytest 跑不到它的运行期, 而浏览器 API 的报错几乎全指向不了根因; 2026-09-24 用户实测踩到两条(裸域名喂给权限 API / 端点没起只报 `Failed to fetch`), 2026-09-25 又踩到一条(`active:false` 的后台标签仍被抬出来抢版面)。另含 MV3 落盘设施(运行日志/台账)的 storage 口径与 promise 串行链自引用死锁(静默, 无报错), 以及 2026-10-16 加的可见性信号(徽标)两条: 计划里的图形符号不能抄进代码、写台账与读台账不能并发。2026-10-28 补第四条: **站点 origin 是可选权限, 重装/重载扩展会静默清空**, 症状与「端点没起」同为一句 `Failed to fetch` 而动作相反。
> 触发: 浏览器扩展, chrome 扩展, MV3, permissions.request, Invalid value for origin pattern, Missing scheme separator, Failed to fetch, host_permissions, optional_host_permissions, permissions.getAll, permissions.contains, 站点未授权, 重装扩展, 重新加载扩展, 可选权限丢失, no-permission, 零行, 结构完好但清单为 0, localhost, 127.0.0.1, 本地端点, 归一化用户输入, 后台标签, tabs.create, active false, 抢焦点, 弹窗, 隐藏窗口, windows.create, 直取, fetch, credentials include, SameSite, 登录页, 离屏, offscreen, popup, 运行日志, 日志分级, 环形缓冲, storage.local, 防抖落盘, promise 死锁, 串行链, 徽标, badge, setBadgeText, setBadgeBackgroundColor, 图形符号, ASCII, 台账, instanceHealth, Promise.all 顺序
**Refs:** memory-bank/plans/26-10-29-0147-plan-hr-ext-site-permission.html

- **复发**: 3 (同一句 `Failed to fetch` 的三个变体 —— ① 从未授予过站点权限 ② 授予了但写法不对/只授了一半 ③ **曾授予、重装或重载扩展后丢失**, 后者 2026-10-28 实报 12h, 见下表末行)

## 两条实测报错 → 根因 → 处置

| 用户看到的 | 真实根因 | 处置 |
|---|---|---|
| `TypeError: Failed to fetch` | ① 后端**端点根本没起** —— 它要三个开关同时满足(`hr_check.enabled` + 至少一个站点 `mode != off` + `hr_check.channel.enabled`), 缺一就没有监听, 浏览器只会给这一句; ② 地址写法不对(`127.0.0.1:8788` 无 scheme 会被当**相对地址**解析到扩展自己的 origin); ③ `localhost` 解析到 IPv6 回环而后端只 listen `127.0.0.1`; ④ 写成 `https://`(后端端点不提供 TLS) | ① 把手写清单写进文档最显眼处 + 选项页加**自测端点连通**按钮, 把"连不上 / 401 / 403"分开; ② 端点也走归一化(补 scheme / `localhost` 折成 `127.0.0.1` / 协议固定 `http`); ③ `host_permissions` 同时给 `127.0.0.1` 与 `localhost`、`[::1]` 别名 |
| 站点取数一直 `Failed to fetch`, 但**拉清单/自测全正常**(2026-10-28 实报, 12h 全站零行) | MV3 的**站点 origin 是可选权限**(`optional_host_permissions`, 安装时不授予、运行时申请), 而 **重装 / 重新加载扩展会把它们全部清空** —— 该扩展 `first_install_time == last_update_time`, Edge `Secure Preferences` 里 `explicit_host` 只剩三个回环 origin。于是 `fetch(url,{credentials:'include'})` 被 CORS 拒, 浏览器只给一句 `TypeError: Failed to fetch`, 与「端点没起」**同一句话、完全不同病因** | ① 扩展侧取数**前**先查 `permissions.getAll()` 并按 origin 匹配, 未授权就**不发请求**、直接回 `kind:'no-permission'` ② 选项页逐站显示授权态 + 顶部「N 个站点未授权」汇总条与一键授权 ③ 后端把该 `kind` 归**通道层**(不推进 `fail_streak`、不挂 `[HR 页面改版]`), 并在站点卡显示「扩展未授权该站点」 ④ 文档把「授权站点」写成独立安装步骤 + 醒目标注重装会重置 |

> 已外迁: 裸域名/权限模式报错与后台标签抢版面的实测根因与处置行 —— 详细步骤与实测证据见 [attachments/extension-bridge-guarded-implementation.md](attachments/extension-bridge-guarded-implementation.md)(26-12-03 P1 守阵外迁)

## 硬约束

- **网络层失败只有一句 `Failed to fetch`** ⇒ 必须自己翻译成可操作清单(后端在跑吗 / 哪几个开关 / 端口 / 主机写法),
  并把自测做成按钮(用户点一下就知道是"连不上"还是"401 token 不对"还是"403 来源被拒")。
- **同一句 `Failed to fetch` 有两个完全不同的病因, 且动作相反**: 「端点没起」要人去查后端, 「站点未授权」要人去
  扩展选项页。**判据不在错误文本里**(浏览器不给), 只能靠**发请求之前**的自查: 目标 origin 是否在
  `permissions.getAll()` 里。故取数路径必须是「先查权限 → 未授权则不发请求 → 回 `kind:'no-permission'`」,
  而不是「发了再说, 错了再猜」。
- **可选权限会在重装/重载扩展时静默清零**: 任何依赖站点 origin 的能力都必须**每轮重新核对**, 不能缓存在
  内存里跨 SW 回收; 也不能把「安装成功」当成「权限还在」。用户侧对应口径: **重装后必须重新授权**,
  这条要写在安装步骤里(不是排障表里)。
- **⚠ 未闭环(26-12-03, D16: 平台约束, 非可修缺陷)**: MV3 重装 / 重新加载会静默清空可选站点权限, 这一条**不因 P1 守阵而解决**。守阵只保证「检测 + 重授权 UI」—— 取数前查权限、未授权零请求回 `no-permission`, 选项页逐站显示授权态与一键授权; 不声称平台行为已被根治。
- **端点"何时才会启动"要写在文档第一屏**: 后端保守默认(全关)是对的, 但用户不会自己推出"要开三个开关"。

> 已外迁: 输入归一化 / originGranted 纯函数 / 归一化单点 / unhandledrejection / 后台取数不借窗口 / MV3 落盘 promise 串行链 —— 详细步骤与实测证据见 [attachments/extension-bridge-guarded-implementation.md](attachments/extension-bridge-guarded-implementation.md)(26-12-03 P1 守阵外迁)

## 直取与渲染的分工(2026-09-25 定型)

详细步骤与实测证据见 [attachments/extension-bridge-guarded-implementation.md](attachments/extension-bridge-guarded-implementation.md)(26-12-03 P1 守阵外迁); 核心判据: 直取优先, 仅在「没表格 / 有密码输入框」时升级离屏渲染通道。

## 可见性信号: 徽标与台账(2026-10-16 加, 计划 26-10-15-2357 S1/S2)

详细步骤与实测证据见 [attachments/extension-bridge-guarded-implementation.md](attachments/extension-bridge-guarded-implementation.md)(26-12-03 P1 守阵外迁); 核心判据: 徽标文案 ASCII、台账先落盘再刷徽标、五态唯一推导函数且「站点未授权」排在「连接正常」之前。

## 守阵

详细步骤与实测证据见 [attachments/extension-bridge-guarded-implementation.md](attachments/extension-bridge-guarded-implementation.md)(26-12-03 P1 守阵外迁); 守阵含统一 `guardedSiteFetch` 原语、共享纯函数与 ledger→badge 顺序测试, 必须真跑 JS 而非只 `node --check`。
