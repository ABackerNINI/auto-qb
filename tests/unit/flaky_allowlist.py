"""flaky 守阵白名单单点: 存量违例集中登记(flaky 治理计划 26-11-05-0118 S1)

六类守阵(tests/test_flaky_timing_guards.py)的存量违例全部收在这里 —— 守阵上线即全绿,
S2/S3/S4 清理时逐条删除收紧。**新增违例不经本表直接红**; 本表只许删除, 新增条目须带理由。

契约(机器可清点, 守阵两侧对账):
- 键 = 仓库相对路径(POSIX 形式; 第 6 类用 "路径::用例名"), 值 = {违例行文本(strip 后全等): 允许条数};
- 新增侧: 扫描出的违例行不在表内 / 条数超出 -> 守阵红;
- 失效侧: 表内行在对应文件已扫不到 / 条数下降 -> 守阵红(清理后必须回来删条目, 白名单只减不涨);
- 匹配口径: strip 后**全行全等**含行内注释 —— 改注释也判失效+新增, 强制同步本表;
  同文件同文本多处出现按条数记(清一处条数即降, 对账当场暴露)。
  行文本是**数据**(逐字镜像被扫文件原行, 含 e2e 注释里的既有符号) —— 非 ASCII 处按
  code-style 的数据例外保留, 不算代码用语。

各文件条目上方注释 = 该文件存量的清理归属与理由; 条目数 = 实测存量
(tests 裸 sleep **已清零**[S1 实测 27 处/15 文件 -> T3b 清 2 文件 8 处 -> S3 收口清 12 文件 18 处,
仅剩 clock.py 合法等待单点本体 1 处带理由保留] · e2e waitForTimeout **已全部清零**
[S1 实测 91 处/20 文件 -> S4 前半 2026-11-05 清 move-dialog-fit/dt-live-update/perf/
window-invalidation/column-prefs 5 文件 50 处 -> S4 后半 2026-11-05 清其余 15 文件 41 处,
替换为 expect 系/expect.poll/Node 侧观察窗后条目删净, S4 判据①达成] · src 裸取时 **已全部清零**
[core 90 处/16 文件、hr 12 处/5 文件、webui/traffic 35 处/11 文件、其余叶子 24 处/11 文件
已随 S2 各域提交清零, 本表 src 组只剩完成注释]
· bind 位固定端口 0 处), 与守阵扫描逐条对得上。
"""

# ---------- ALLOW_SLEEP_TESTS: tests/ 裸 time.sleep 调用(AST 实调用, patch 字符串不算) ----------
ALLOW_SLEEP_TESTS: dict[str, dict[str, int]] = {
    # wait_until 轮询节拍的睡眠 —— 收编后的合法等待单点本体(真睡的唯一合法位), 不清零
    "tests/unit/clock.py": {
        "time.sleep(interval)": 1
    },
    # S3 收口(2026-11-05): 其余 12 文件 18 处已全部清零, 条目删净 —— 线程协作点改 Event/
    # wait_until(判据①); 时间语义(TTL/覆盖戳)改注入假钟(判据②); 有意真窗(忙等观察窗/
    # h11 分片时序)改 Event.wait 真窗 + 注明判据③后不再属裸 sleep 实调用。
}

# ---------- ALLOW_TIME_SRC: src/ 裸 time.time()/time.monotonic[_ns]() 直调(clock.py 本体路径豁免, 不进本表) ----------
ALLOW_TIME_SRC: dict[str, dict[str, int]] = {
    # S2 core 域提交已完成(2026-11-05): 上表 16 文件 90 处已按 D8 构造期注入 clock 清零, 条目删净
    # S2 hr 域提交已完成(2026-11-05): 5 文件 12 处已按 D8 清零, 条目删净 —— 等待预算
    # (runtime.sleeper / queue.wait)走 SYSTEM_CLOCK.monotonic 单点保真实单调钟(与既有
    # sleeper/now_fn 可调用注入口径对齐, 阻塞预算不入假钟); 挂钟叶子走 SYSTEM_CLOCK.now() 单点。
    # S2 webui/traffic 域提交已完成(2026-11-05): 11 文件 35 处已按 D8 清零, 条目删净 ——
    # WebUIRuntime/ChainCache/RoCache 构造期注入 clock(WebUIRuntime 经 QbManager 装配链透传),
    # 路由/处理器与请求期栅格等叶子走 SYSTEM_CLOCK.now() 单点, lifecycle 等待预算走 monotonic 单点。
    # S2 其余叶子提交已完成(2026-11-05): 11 文件 24 处已按 D8 清零, 条目删净 —— src/ 裸取时归零
    # (除 clock.py 单点本体豁免), S2 收口。TorrentStore 构造期注入 clock(expect 调度与 state_since
    # 挂钟侧走注入钟 now, own_writes TTL 单调侧走注入钟 monotonic); 其余 10 文件叶子走
    # SYSTEM_CLOCK 单点: journal/probe/留证戳与 reannounce 限频/HR 锚点/托盘 uptime 挂钟语义走
    # now(), port_owner/utils/full_checking 等待预算与 base 同因节流单调语义走 monotonic()。
}

# ---------- ALLOW_WAIT_TIMEOUT_E2E: tests/e2e/*.mjs 的 page.waitForTimeout(...) 固定睡等(含注释里的历史提及, 行文本全等口径) ----------
ALLOW_WAIT_TIMEOUT_E2E: dict[str, dict[str, int]] = {
    # S4 后半收口(2026-11-05): 15 文件 41 处已全部清零, 条目删净 —— 机制去向四类:
    # DOM 条件 -> expect(locator) 自动轮询(时长即断言的挂同值 timeout); 赌完成 -> expect.poll
    # (稳态类三拍口径, 拍距 >= 300ms 保静默跨度 >= 350ms); 负条件观察窗(「不该发生的」poll 首拍
    # 即中会提前通过)与页内采样器量具窗 -> Node 侧 setTimeout observeWindow/measureWindow
    # (时长逐字保留并注释); 合帧收层危险窗 -> rAF 逐帧采样恒真断言(move-dialog-fit 同款)。
    # S0 红验基线新增(2026-11-13, 计划 26-11-12-1048): drawer-dock-stability.spec.mjs 3 处,
    # 均为页内 rAF 采样器的「采满 X ms」观察窗/提交宽限, 非赌完成的睡等, 条件等待不适用:
    # - 700ms x2 = W2 收场采样过覆盖窗: 收场墙钟锁定(160ms 收场曲线 + 220ms 面板 detach),
    #   采样窗须盖过动画结束; 漏采面由前置断言把门(lastDockH<=2 / docHDrop>=面板高)
    # - 150ms x1 = W2 文档底显式 scrollTo(文档底)后的提交宽限, 前置断言 y==maxScroll 本身把门
    "tests/e2e/drawer-dock-stability.spec.mjs":
        {
            "await page.waitForTimeout(700);": 2,
            "await page.waitForTimeout(150);": 1,
        },
}

# ---------- ALLOW_BIND_PORT: 绑定调用位的字面固定端口(配置值位不拦) ----------
# 拦截面 = .bind( 方法位 + 构造位绑定族(socketserver 服务族 + socket.create_server, 26-11-11-0114 收编)。
# 实测存量 0: tests/ 全部 bind 已走 port=0 OS 分配(_test_ports 单点 + 26-11-03-0316 治理),
# 构造位绑定同样全 port=0(tests/helpers.py:516 / test_tool_client.py:85 / test_legacy_review4_scripts.py:320)。
# 表语义与上同: 文件 -> {行文本: 条数}; 有新固定口绑定位即红, 进表须带理由。
ALLOW_BIND_PORT: dict[str, dict[str, int]] = {}

# ---------- 第 6 类(S3): 跨零点/边界秒时刻 flaky 的三张豁免表 ----------
# 扫描器 6a/6b/6c 的违例都按 "tests/unit/x.py::test_name" 记账, 表语义与上同:
# 键 = 路径::用例名, 值 = {违例行文本(strip 后全等): 条数}。三表当前均为空 —— 六种已知形态
# 在 S3 落地前已全部修复(日计数锚 v4_day_epoch / 尾桶与全等断言钉端点钟 / 默认 epoch 改显式正午),
# 新冒头即红; 确需留真钟的用例两条豁免路径二选一:
#  1. 进本表并写明理由(跨文件清点, 适合长期豁免); 理由须回答「为什么跨零点/边界秒仍不红」;
#  2. 源码内就地写 `# S3-FLAKY-EXEMPT: <理由>`(整函数豁免, 理由与代码同处, 适合真钟窗口收边
#     这类必须留现时刻的用例 —— 如 test_api_payload_limits_shape_and_same_source 的 24h 窗由
#     服务端按真实 now 收尾, 锚了就与服务端窗分家)。
# 禁止「因为一直绿所以豁免」: 绿只说明本机时区没撞上边界, 不是跨时区安全证据。

# 6a: int(time.time()) 喂 range 循环且未锚 v4_day_epoch 的日计数阈值用例
ALLOW_DAYCOUNT_ORIGIN: dict[str, dict[str, int]] = {}

# 6b: 现时刻 + points[-1]/[-2]/totals[-1]/body==live_body 边界断言, 且无钉钟
ALLOW_BOUNDARY_FREEZE: dict[str, dict[str, int]] = {}

# 6c: 无参 FakeClock()/_Clock() + 同日/小时累计断言, 且起点未显式指定
ALLOW_DEFAULT_EPOCH_BOUNDARY: dict[str, dict[str, int]] = {}
