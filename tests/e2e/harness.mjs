/**
 * e2e 桩服务参数的**单点定义** —— playwright.config.mjs(负责起服务)、各 spec(负责断言)
 * 与 tests/e2e/lib/mode.mjs(负责模式门控)都从这里读, 免得端口/种子数/模式在两处各写一份然后悄悄漂移。
 *
 * 后端两档(env `E2E_BACKEND`, 默认 python):
 *   · python(默认): 桩服务 scripts/ui_harness.py —— 真 `auto_qb.webui.create_app` + 真 QbManager
 *     + FakeClient + 合成种子(端点/鉴权/静态挂载全是生产代码, 只有数据是人造的);
 *   · cpp: 桩服务 scripts/cpp_ui_harness.py —— 拉起步编译的原生 `auto-qb` 二进制 + 进程内 FakeQb
 *     + 确定性成对归组夹具, 前端 static 走生产目录(issue 26-12-30-1039)。
 * 两档都是**长驻**进程(阻塞在服务循环), 正好交给 Playwright 的 webServer 托管 —— 不要指望它自己返回。
 *
 * 模式矩阵走 env 参数化(计划 26-10-06-0708 §3.2 D1): E2E_CMD_RESULT / E2E_SKIP_PRECHECK /
 * E2E_SKIP_CHECK / E2E_HR_SCENE / E2E_TORRENTS, 参数名与 ui_harness.py 的 CLI(--cmd-result /
 * --skip-precheck / --skip-check-menu / --hr-scene / --torrents)一一对应。默认档 = ok/ok/on/on/300(旧冒烟轨默认轮口径, 沿用不改);
 * 模式轮是**串行人跑**(env 组合决定桩形态, 每轮独立起桩), 不是并行实例。
 * 注意: 这些桩专用模式档只服务 Python 桩; E2E_BACKEND=cpp 时若非默认值, assertModesValid fail fast。
 *
 * S7 终态(2026-10-06): 旧单页冒烟脚本已退役, tests/e2e/ 是 WEB UI 浏览器断言的**全量单点**;
 * 「每次改前端」门禁 = `npm run test:e2e:fast`(@fast 子集), 全量矩阵轮的六行命令见
 * .commands/dev/config.toml 的 dev.e2e note(串行人跑, 每轮独立起桩)。
 */

/**
 * 端口由 OS 分配(计划 26-11-03-0316): 桩命令恒传 `--port 0`, 实绑端口由 `ui_harness.py`
 * 启动行打印, 再由 `playwright.config.mjs` 的 `webServer.wait` 命名捕获组写入
 * `process.env.UI_HARNESS_PORT`。spec 侧一律 `baseUrl()` **懒取值** —— 模块加载发生在
 * webServer setup 之前, 任何模块级常量都会拿到 undefined。
 *
 * 不复用外部服务 / 不提供固定口覆盖: `reuseExistingServer=false` 保留作纵深防御;
 * 旧 `E2E_PORT` 覆盖已取消, 环境中若残留该变量直接报错(多 clone 下固定口必然互相抢,
 * 撞上残留桩还会验错对象 —— 见 kb.pit show smoke-playwright-node-modules-node-path 的假信心事故)。
 */
const LEGACY_PORT_ENV = 'E2E_PORT' in process.env;
if (LEGACY_PORT_ENV) {
  throw new Error(
    `[e2e] E2E_PORT=${process.env['E2E_PORT']} 已取消: 测试端口一律由 OS 分配(webServer.wait 捕获), ` +
    '请从环境变量中移除 E2E_PORT 再跑; 排障场景请先确认没有残留桩, 不要改回固定口'
  );
}

/** 捕获契约: 与 scripts/ui_harness.py 的启动行逐字对应(实绑端口 → UI_HARNESS_PORT)。 */
export const WAIT_STDOUT = /\[harness\] http:\/\/127\.0\.0\.1:(?<ui_harness_port>\d+)\//;

/**
 * 桩服务基址 —— **必须在使用时调用**: webServer setup 在 spec 加载之后才注入 env, 模块级
 * 求值会早于注入。缺 env 直接抛(不回退任何固定口), 消息写明期望值与排障入口。
 */
export function baseUrl() {
  const port = process.env.UI_HARNESS_PORT;
  if (!port) {
    throw new Error(
      '[e2e] UI_HARNESS_PORT 未注入: Playwright webServer.wait 没捕获到桩端口\n' +
      '  NEXT: 确认 playwright.config.mjs 的 webServer 有 wait.stdout=WAIT_STDOUT, ' +
      '且 scripts/ui_harness.py 启动行含 "[harness] http://127.0.0.1:<端口>/"'
    );
  }
  return `http://127.0.0.1:${port}`;
}

/* ------------------------------------------------------------------ *
 * 模式矩阵: 默认值 + env 覆盖(计划 26-10-06-0708 §3.2 示意, 逐字落地) *
 * ------------------------------------------------------------------ */

/** 命令泵回执形态 —— 对应 ui_harness.py `--cmd-result`(ok | error | hang | reject | probe)。
 *  probe: 移动命令先 warn+probing 受理, 再经 set_result 补发 ok+confirm 晚到终态(SSE 可达)。 */
export const CMD_RESULT = process.env.E2E_CMD_RESULT || 'ok';

/** 跳检预检三分流桩值 —— 对应 ui_harness.py `--skip-precheck`(ok | need-force | forbidden | mixed)。
 *  ok 全可跳检 / need-force 混 ok+force / forbidden 含 blocked / mixed 三种 cls 全含。 */
export const SKIP_PRECHECK = process.env.E2E_SKIP_PRECHECK || 'ok';

/** 跳检菜单旗标桩值 —— 对应 ui_harness.py `--skip-check-menu`(on | off)。 */
export const SKIP_CHECK = process.env.E2E_SKIP_CHECK || 'on';

/** HR 在线核实桩场景 —— 对应 ui_harness.py `--hr-scene`(on | empty | off)。 */
export const HR_SCENE = process.env.E2E_HR_SCENE || 'on';

/**
 * 冷启动两跳观测模式(plan 26-11-18-0259 S2 e2e) —— 对应 ui_harness.py `--boot-first`(on | off)。
 * on: 桩 store 不预灌, 启动首轮经真实 _sync_line 在主线程跑(提前发布基础代), 归组在 files 闸口
 * 挂起, 由 /__harness__/boot_go 与 /__harness__/boot_gate 分两跳放行(tests/e2e/boot-first-two-hop.spec.mjs);
 * off(默认): 桩行为与历史逐字不变。
 */
export const BOOT_FIRST = process.env.E2E_BOOT_FIRST || 'off';

/** 合成种子总数 —— 与桩服务的 `--torrents` 同值, 供数据契约/轮询分档断言使用。 */
export const TORRENTS = Number(process.env.E2E_TORRENTS || 300);

/** 后端档位: python = Python 产品桩(ui_harness.py); cpp = 原生 C++ 二进制(cpp_ui_harness.py)。 */
export const BACKEND = process.env.E2E_BACKEND || 'python';

/** 模式维度的合法取值(与 ui_harness.py 的 argparse choices 逐字对齐)。 */
const MODE_CHOICES = {
  BACKEND: ['python', 'cpp'],
  CMD_RESULT: ['ok', 'error', 'hang', 'reject', 'probe'],
  SKIP_PRECHECK: ['ok', 'need-force', 'forbidden', 'mixed'],
  SKIP_CHECK: ['on', 'off'],
  HR_SCENE: ['on', 'empty', 'off'],
  BOOT_FIRST: ['on', 'off'],
};

/** Python 桩专用模式档的默认值; cpp 后端不认识这些档, 带非默认值 fail fast。 */
const PY_STUB_DEFAULTS = {
  CMD_RESULT: 'ok',
  SKIP_PRECHECK: 'ok',
  SKIP_CHECK: 'on',
  HR_SCENE: 'on',
  BOOT_FIRST: 'off',
};

/**
 * 矩阵合法性自检 —— 非法值 fail fast(module load 即抛, config 加载阶段就拦下,
 * 不会等到 webServer 起不来才给一句 argparse 报错)。mode.mjs 也调它: 单点在这里。
 */
export function assertModesValid() {
  const bad = [];
  if (!MODE_CHOICES.BACKEND.includes(BACKEND))
    bad.push(`E2E_BACKEND=${BACKEND}(允许: ${MODE_CHOICES.BACKEND.join('|')})`);
  if (!MODE_CHOICES.CMD_RESULT.includes(CMD_RESULT))
    bad.push(`E2E_CMD_RESULT=${CMD_RESULT}(允许: ${MODE_CHOICES.CMD_RESULT.join('|')})`);
  if (!MODE_CHOICES.SKIP_PRECHECK.includes(SKIP_PRECHECK))
    bad.push(`E2E_SKIP_PRECHECK=${SKIP_PRECHECK}(允许: ${MODE_CHOICES.SKIP_PRECHECK.join('|')})`);
  if (!MODE_CHOICES.SKIP_CHECK.includes(SKIP_CHECK))
    bad.push(`E2E_SKIP_CHECK=${SKIP_CHECK}(允许: ${MODE_CHOICES.SKIP_CHECK.join('|')})`);
  if (!MODE_CHOICES.HR_SCENE.includes(HR_SCENE))
    bad.push(`E2E_HR_SCENE=${HR_SCENE}(允许: ${MODE_CHOICES.HR_SCENE.join('|')})`);
  if (!Number.isInteger(TORRENTS) || TORRENTS <= 0)
    bad.push(`E2E_TORRENTS=${process.env.E2E_TORRENTS}(须为正整数)`);
  if (!MODE_CHOICES.BOOT_FIRST.includes(BOOT_FIRST))
    bad.push(`E2E_BOOT_FIRST=${BOOT_FIRST}(允许: ${MODE_CHOICES.BOOT_FIRST.join('|')})`);
  // C++ 后端只吃默认桩形态: 这些档是 Python 桩专用的回执/预检/HR/冷启动分支, 带非默认值即不相容。
  if (BACKEND === 'cpp') {
    const current = { CMD_RESULT, SKIP_PRECHECK, SKIP_CHECK, HR_SCENE, BOOT_FIRST };
    for (const [key, def] of Object.entries(PY_STUB_DEFAULTS)) {
      if (current[key] !== def)
        bad.push(`E2E_${key}=${current[key]}(C++ 后端不支持 Python 桩专用模式档, 须为默认 ${def})`);
    }
  }
  if (bad.length)
    throw new Error(`[e2e] 模式矩阵 env 非法:\n  - ${bad.join('\n  - ')}`);
}

assertModesValid();

/** 参与冒烟的皮肤(双皮肤都跑是旧冒烟轨以来的既定口径), `console` 不在其中, 只认 prism|atlas。
 *  这是**运行时预算**的选择而非能力限制: 桩服务的静态挂载是通用的(static/<名>/ 全量可服务),
 *  需要"四皮肤同口径"的只读测量(样式/几何一致性)用下面的 SKINS_ALL。 */
export const SKINS = ['prism', 'atlas'];

/** 全皮肤(四套): 只给跨皮肤**只读测量**类断言用(如做种时间格行高), 不参与冒烟口径 ——
 *  全量 e2e 若整体翻到四皮肤, 运行时长会翻倍, 且多数断言与皮肤无关。 */
export const SKINS_ALL = ['prism', 'atlas', 'console', 'flux'];

/**
 * 起桩服务的命令。用 `uv run` —— 与 .commands/dev/config.toml 的 dev.harness 保持**同一条口径**
 * (裸 `python` 会缺 qbittorrentapi, 别改成系统 python)。
 * 非默认参数才传: 命令首行即"本轮是什么模式"的可见证据(E2E_CMD_RESULT=error ⇒ 带 `--cmd-result error`)。
 * cpp 后端只传种子数与 `--port 0`, 其余 Python 桩专用标志一律不传(相容校验见 assertModesValid)。
 *
 * WARN 收尾依赖(踩过, 见 kb.pit show playwright-teardown-dev-e2e-err-module-not-found-playwright-test):
 * Playwright 停 webServer 时等的是子进程的 `'close'` 事件, 而 Node 的 `'close'` 要求**所有
 * stdio 管道都关闭**。Windows 上它用 `spawnSync('taskkill ...')`(带管道 stdio) —— 本机 node 的
 * `spawnSync` 遇管道 stdio 必 EBUSY, 失败被静默吞掉 => 桩服务没死 => 命令永不退出、桩端口残留。
 * 现由 `tests/e2e/global-teardown.mjs`(配置里的 `globalTeardown`)在 Playwright 动手之前用**异步**
 * taskkill 先杀掉进程树兜底; 非 Windows 走 `process.kill(-pid, SIGKILL)` 本来就没问题。
 */
const CPP_HARNESS_CMD = [
  'uv run python scripts/cpp_ui_harness.py',
  `--torrents ${TORRENTS}`,
  '--port 0',
].join(' ');

const PY_HARNESS_CMD = [
  'uv run python scripts/ui_harness.py',
  `--torrents ${TORRENTS}`,
  '--port 0',
  CMD_RESULT !== 'ok' ? `--cmd-result ${CMD_RESULT}` : '',
  SKIP_PRECHECK !== 'ok' ? `--skip-precheck ${SKIP_PRECHECK}` : '',
  SKIP_CHECK !== 'on' ? '--skip-check-menu off' : '',
  HR_SCENE !== 'on' ? `--hr-scene ${HR_SCENE}` : '',
  BOOT_FIRST !== 'off' ? '--boot-first on' : '',
].filter(Boolean).join(' ');

export const HARNESS_CMD = BACKEND === 'cpp' ? CPP_HARNESS_CMD : PY_HARNESS_CMD;
