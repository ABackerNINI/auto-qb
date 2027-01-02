// @ts-check
import { defineConfig, devices } from '@playwright/test';
import { BACKEND, BOOT_FIRST, HARNESS_CMD, WAIT_STDOUT } from './tests/e2e/harness.mjs';

/**
 * S5 e2e 并行化(计划 26-11-05-0118 §04 S5 / §06 D14): 并行的正确形态是 **shard 多进程**
 * (`npm run test:e2e:fast:shard -- --index x --total N`, 包装器 tests/e2e/shard-run.mjs), 不是
 * workers —— 每个 shard 进程各自拉起**独立 webServer**(桩恒 `--port 0` 由 OS 分配, 互不冲突;
 * `reuseExistingServer:false` 纵深不受影响), shard 内仍 workers:1(单共享桩的确定性口径不变)。
 *
 * CPU 敏感量具 spec(perf.spec.mjs 量具节拍/CPU 时间断言; drawer-content-perf.spec.mjs mut
 * 预算按 ~500ms 观察窗标定)在多 shard 并发下数字会漂 —— **不进 shard 轮转**: 包装器置
 * `E2E_SHARD_TOTAL` 时 testIgnore 生效将其排除, 由 `npm run test:e2e:perf-serial` 串行补跑
 * (门控档 E2E_TORRENTS=600)。手跑 `npx playwright test` 不设该 env, 串行全量口径不变。
 * 模式矩阵轮(env 组合决定桩形态)仍**轮间串行人跑**, 提速落在每轮内部 —— 见 tests/e2e/harness.mjs。
 */
const SHARDED = !!process.env.E2E_SHARD_TOTAL;
/* CPU 敏感量具 spec: shard 轮转排除、由 tests/e2e/perf-serial.mjs 串行补跑(两处清单必须同步改,
 * 否则 spec 从门禁组合里掉出去)。traffic-fx-frames 是节拍动效的帧级采样量具 —— 断言里有
 * 拍墙钟 <= animEnd+900ms 与采样帧数下限(按帧距折算), rAF 帧距被并发拖长即假红。 */
const CPU_SENSITIVE_SPECS = ['**/perf.spec.mjs', '**/drawer-content-perf.spec.mjs', '**/traffic-fx-frames.spec.mjs'];

/* boot-first 模式隔离(plan 26-11-18-0259 S2 评审): E2E_BOOT_FIRST=on 的桩形态与全套件
 * **结构性不兼容**(store 不预灌 -> 启动首轮由 boot_go 放行/站点健康注入跳过/无启动 rebuild),
 * 其余 spec 无一声明 bootFirst 门控(requireMode) —— 按 dev.e2e 矩阵轮口径带 env 误跑全套件
 * 会把不兼容桩当成默认桩, 成批假红。该轮 testMatch 白名单只剩冷启动两跳 spec
 * (与 mode.mjs requireMode / harness.mjs assertModesValid 的防误跑口径对齐; 默认模式本分支
 * 不生效, spec 集逐字不变。!实测: testIgnore 的 `!` 否定写法会把白名单文件一并吃掉 ——
 * Playwright 的 ignore 语义是"命中任一模式即忽略", 不能当"all except"用, 故走 testMatch)。 */
const BOOT_FIRST_ISOLATED = BOOT_FIRST === 'on';
const BOOT_FIRST_ONLY = ['**/boot-first-two-hop.spec.mjs'];

/* C++ 后端隔离(issue 26-12-30-1039): E2E_BACKEND=cpp 时桩是原生二进制 + 成对归组夹具,
 * 与全套件的 Python 桩形态结构性不兼容 —— 白名单只放 views.spec(@fast 子集 + 实测绿的 @cpp
 * 打标子集)、C++ 主流程 smoke、traffic-fx-panel.spec(全 @fast) 与 traffic-source-switch.spec,
 * 其余 spec 不进本轮; 默认 python 模式本分支不生效, spec 集逐字不变。cpp-backend.spec.mjs 只服务
 * cpp 档, python 模式下由 testIgnore 排除(与 shard/boot-first 排除清单合并)。 */
const CPP_BACKEND = BACKEND === 'cpp';
const CPP_SPECS = ['**/cpp-backend.spec.mjs'];
const CPP_MATCH = [
  '**/views.spec.mjs',
  '**/cpp-backend.spec.mjs',
  '**/traffic-fx-panel.spec.mjs',
  '**/traffic-source-switch.spec.mjs',
];

/**
 * WEB UI 真浏览器冒烟 —— 本仓库"静态守阵之外"的那一层门禁。
 *
 * 定位(S7 终态, 2026-10-06): 旧单页冒烟脚本已退役, 本文件 + tests/e2e/ 是 WEB UI 浏览器断言的
 * **全量单点** —— 全部 ≈105 处断言由 tests/e2e/ 下按块拆分的 spec 承接(各文件头有对账映射表)。
 *   · 模式矩阵(双皮肤 × ok|error|hang × skip-check on|off × hr-scene on|empty|off)走 env
 *     参数化(见 tests/e2e/harness.mjs); 「每次改前端」门禁 = `npm run test:e2e:fast`(@fast 子集,
 *     分钟级), 全量矩阵轮在收尾/排障时跑(六行命令见 .commands/dev/config.toml 的 dev.e2e note);
 *   · 桩服务由本配置的 webServer 自动拉起, 不需要人工先起 `scripts/ui_harness.py`。
 *
 * 为什么是 `.mjs` 而不是 `.js`: 根 `package.json` 是 `"type": "commonjs"`(不能改成 module ——
 * tests/unit/test_extension_proxy_manifest.py::test_js_syntax_passes_node_check 会对 extensions 下的
 * .js 跑 `node --check`, 改 type 会让它们被按 ESM 解析)。仓库既有约定就是**显式扩展名**: ESM 用
 * `.mjs`、确需 CJS 的脚本用 `.cjs`, 同一原因。
 */
export default defineConfig({
  testDir: './tests/e2e',

  /* 仅 shard 会话(tests/e2e/shard-run.mjs 置 E2E_SHARD_TOTAL)排除 CPU 敏感量具 spec —— 见文件头注释;
   * boot-first 轮(E2E_BOOT_FIRST=on)白名单只剩冷启动两跳 spec; cpp 轮(E2E_BACKEND=cpp)白名单只剩
   * views.spec + C++ smoke + traffic-fx-panel + traffic-source-switch, 且跑 @fast 与实测绿的
   * @cpp 打标用例(见上方注释)。python 默认模式: testMatch/testIgnore 逐字不变。 */
  testIgnore: CPP_BACKEND
    ? undefined
    : BOOT_FIRST_ISOLATED ? undefined
      : SHARDED ? [...CPU_SENSITIVE_SPECS, ...CPP_SPECS] : CPP_SPECS,
  testMatch: CPP_BACKEND ? CPP_MATCH : BOOT_FIRST_ISOLATED ? BOOT_FIRST_ONLY : undefined,
  /* cpp 档只跑 @fast 或打了 @cpp 的用例: 白名单内 views.spec 未打标的非 fast 用例也排除, 直接
   * E2E_BACKEND=cpp npx playwright test 同样只落安全子集(不依赖包装器传 --grep)。 */
  grep: CPP_BACKEND ? /@fast|@cpp/ : undefined,

  /* Windows 上给 webServer 收尾兜底 —— 不兜的话用例全 PASS 但命令永不退出(根因与实测见该文件
   * 顶部注释)。非 Windows 是 no-op, CI 不受影响。 */
  globalTeardown: './tests/e2e/global-teardown.mjs',

  /* 桩服务是**单个共享实例**, 用例之间会互相影响观测(轮询 / 乐观态), 故不并发 ——
   * 这是冒烟不是压测, 确定性优先于速度。 */
  fullyParallel: false,
  workers: 1,

  /* 源码里留了 test.only 就别让 CI 静默少跑 */
  forbidOnly: !!process.env.CI,
  /* retry 探测口径(计划 26-11-05-0118 §06 D9): CI retries=1 保留为**探测器**, 不是修复 ——
   * Playwright 报 flaky(retry 后绿)的用例当场记进台账(memory-bank/testing/flaky-ledger.md)并当场修;
   * pytest 主套件 reruns 恒 0(不养隔离区)。本地恒 0, 失败立即红。 */
  retries: process.env.CI ? 1 : 0,

  reporter: [['list'], ['html', { open: 'never' }]],

  use: {
    /* 不设 use 里的 baseURL 属性 —— 端口要到 webServer setup 才由 wait 捕获注入, 而配置对象在
     * setup 之前就已求值, 这里只能拿到 undefined; spec 一律用 harness.mjs 的 baseUrl() 懒取值。 */
    /* 失败重跑时留 trace —— 时序类故障(乐观 UI 回滚 / 合帧竞态)光看断言消息看不出时序 */
    trace: 'on-first-retry',
  },

  /* 只配 chromium: 本项目 UI 是内部工具, scaffold 默认的 firefox+webkit 三浏览器矩阵纯属浪费。
   * 视口 1440x900 沿用旧冒烟轨的既定口径 —— 行窗口化 / 版式类断言对宽度敏感, 改了会得出不同结论。 */
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } },
    },
  ],

  webServer: {
    command: HARNESS_CMD,
    /* 端口不再写死: 桩传 --port 0, `wait.stdout` 的正则从启动行捕获实绑端口并注入
     * `process.env.UI_HARNESS_PORT`。url/port 与 wait 互斥 —— 只给 wait。 */
    wait: { stdout: WAIT_STDOUT },
    /* ! **不复用**已存在的服务: 多 clone 工作区下复用会连上别的 clone 的残留 harness,
     * 于是"全 PASS"验的是旧代码(smoke.md 记的假信心事故)。端口被占时宁可直接失败。 */
    reuseExistingServer: false,
    timeout: 120_000,
    /* 把桩服务首行(监听地址 + 种子/组数)打进日志 —— 排障第一眼看的就是它 */
    stdout: 'pipe',
    stderr: 'pipe',
  },
});
