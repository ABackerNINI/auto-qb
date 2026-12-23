// @ts-check
import { expect, test } from '@playwright/test';
import { baseUrl, SKINS, SKINS_ALL } from './harness.mjs';
import { CMD_RESULT, requireMode } from './lib/mode.mjs';
import { collectRuntimeErrors, installRuntimeErrorGuard } from './lib/errors.mjs';
import { readInst } from './lib/vm.mjs';
import { tab, ctxItem, ctxItemById, clickRow, openApp, openMenuTexts, pickRows, bulkTap } from './lib/gestures.mjs';
import { armClick, armPending, readPending } from './lib/probes.mjs';

/**
 * 菜单族 + W5-off fail-closed(S4 批, 计划 26-10-06-0708 §3.3/§04 S4) —— 承接旧单页冒烟脚本
 * (S7 退役, git 历史可查)的**块D 其余**(CTX-03 段已随 S2 迁走)+ **W5-off 精简轮**。
 * 行号为取证时点值(计划 §2.2), 已按 grep 锚点复核(2026-10-06, 删块前):
 *
 * W2 限速 grep 锚点: `W2 批量限速/移动(计划 26-10-02-1955)` 起, 至收尾清选择止
 * (删块前 L371–459; 计划取证 L1019–1070)。内含: 批量菜单两项 / W5 四项齐 / 限速载荷形状
 * (留空方向不提交) / W5 限速成功回执 toast。
 * W3 跳检 grep 锚点: `W3 批量跳检(计划 26-10-02-1955)` 起, 至收尾清选择止
 * (删块前 L462–583; 计划取证 L1114–1192)。内含: 单选/批量菜单跳检项 / 确认框取消不提交 /
 * 确认后恰好 1 条 bulk(action=skip_check)。
 * W4 导出 grep 锚点: `W4 多选导出(计划 26-10-02-1955, D1 拍板 = 前端循环逐个触发下载)` 起,
 * 至 `W4 组选中场景` 块收尾止(删块前 L586–699; 计划取证 L1235–1311)。内含: 批量菜单导出项 /
 * 多选逐个请求(数 == 选中展开数) / W5 导出成功回执 toast / 组选中展开为整组成员。
 * CTX-04/05/06 grep 锚点: `CTX-04 / CTX-05 / CTX-06 —— 右键**次级菜单**的三条` 起,
 * 至 Escape 收尾止(删块前 L702–768; 计划取证 L1338–1383)。内含: 唯一次级入口(更多操作) /
 * 复制族并入 / 悬停父项时子面板图标仍是语义色 / 移出父项后子面板收起。
 * W5-off grep 锚点: `跳检菜单旗标「关」态精简轮(W5 汇总, 计划 26-10-02-1955)` 的
 * skipCheckOffChecks 函数(删块前 L132–190)+ smokeUi 内 `SKIP_CHECK === "off"` 早退分支
 * (删块前 L216–223; 计划取证 L233–271)。
 *
 * 模式门控(计划 §3.2 D1): 与旧脚本同构 —— 主路径组只在 skip-check **on** 跑(那些断言假定
 * flags 开, 关态下 W3「菜单含跳检项」会假红, 旧脚本 off 轮同款早退互斥); W5-off 精简组只在
 * **off** 跑, requireMode 按当前 env 整组跳过, skip 消息带当前值。另: W3 确认链限 ok|error
 * (确认钮靠预检回执解锁, hang 下预检不回执永不解锁, 见映射表 L572 行注)。
 *
 * ── 对账映射表(旧断言名 → 新 test 名) ──
 *  on 轮(块D 其余, 旧 add() 16 处/皮肤 → 新 7 test/皮肤):
 *  旧 add() 行号(删块前 grep 实测)  旧断言名                                       新去向下落
 *  L399  W2 批量菜单含限速/移动两项                                 → W2/W5 多选菜单: 两项 + 四项齐
 *  L404  W5 多选菜单四项齐(限速/移动/跳检/导出)                     → 同上(1:N 合并, 同一菜单快照)
 *  L437  W2 批量限速载荷形状(留空方向不提交)                        → W2 批量限速: 载荷形状 + toast
 *  L450  W5 批量限速成功回执 toast                                  → 同上 test 的 ok 分支 —— 旧 error
 *          轮该项恒红系存量假红(成功 toast 在 --cmd-result error 下不存在,
 *          S3 对账实测), 新轨修掉: 该断言只在 CMD_RESULT==='ok' 跑
 *  L494  W3 单选菜单含跳检项(flags 开)                              → W3 跳检菜单项: 单选 + 批量
 *  L507  W3 批量菜单含跳检项(flags 开)                              → 同上(1:N 合并)
 *  L535  W3 跳检确认框取消不提交                                    → W3 跳检确认链: 取消 / 确认提交
 *  L572  W3 跳检确认后提交 bulk(action=skip_check)                  → 同上(1:N 合并) —— S7 矩阵
 *          hang 轮实测该 test 需限 ok|error(确认钮靠预检回执解锁, hang 下
 *          永不解锁 ⇒ click 超时), 已补 requireMode 门控(2026-10-06)
 *  L615  W4 批量菜单含导出项                                        → W4 多选导出(arrange 步菜单断言)
 *  L632  W4 多选导出逐个请求(数 == 选中展开数)                      → 同上(升级为 poll 到 N)
 *  L645  W5 导出成功回执 toast                                      → 同上 test 尾段 —— exportMulti 走
 *          裸 fetch 不经命令泵, ok/error 两模式都出 toast(旧 error 轮实测
 *          本来就绿), 故**不**按模式门控, 与旧存量行为一致
 *  L691  W4 组选中导出展开为整组成员                                → W4 组选中导出(selHashSet 全量展开)
 *  L726  CTX-06 一级只有一个次级菜单入口(更多操作)                  → CTX-04/05/06 次级菜单四合一
 *  L735  CTX-06 复制族并入「更多操作」                              → 同上
 *  L753  CTX-04 悬停父项时子面板图标仍是语义色(不变灰)             → 同上
 *  L763  CTX-05 移出父项后子面板收起                                → 同上
 *  L781  顶栏三视图按钮存在                                          → **不迁移**: S2 删块F 残留的悬空
 *          add(ok=false 恒红, 计划内清除项), 本批随删块一并删除
 *  旧「页面上没有 .torrent-row 可右键」兜底分支(L718)不迁移 —— 新轨定位器拿不到行直接红。
 *  off 轮(W5-off 精简组, 旧 add() 4 处/皮肤 → 新 3 test/皮肤 + 守卫):
 *  L146  W5 off: flags 取到 skip_check_menu=false(fail-closed)      → W5 off: flags=false
 *  L158  W5 off: 单选/多选菜单无跳检项(无行兜底, 恒 false 分支)     → 不迁移(同上理由)
 *  L164  W5 off: 单选菜单不渲染跳检项(限速仍在)                     → W5 off: 单选菜单
 *  L184  W5 off: 多选菜单不渲染跳检项(限速/移动/导出照常)           → W5 off: 多选菜单
 *  L220  无 console.error / pageerror(off 轮收尾总检)               → installRuntimeErrorGuard
 *  · CTX-fit(**非旧脚本迁入**, 本 spec 新增): 视口下部行开批量菜单 → 菜单盒整体落在视口内 +
 *    底部项真实可点 —— issue 26-10-06-1717 的回归断言(计划外发现的正式修复轮补)。
 *  · CTX-fit 横轴两支(issue 26-10-20-0148 清偿, 2026-10-20): 此前横轴只有 CTX-fit 里一条
 *    "顺带"的右缘断言(锚点在行左缘 clientX≈14, 菜单盒 14..210 远离两缘 ⇒ 恒真), 左缘无用例。
 *    拆出后: 右缘支锚点贴滚动容器右缘(真实右键, clientX≈1426)断言右缘 ≤ 视口宽-8; 左缘支
 *    锚点 clientX=2(合成 contextmenu —— 真实手势结构上到不了, 见该支注释)断言左缘 ≥ 8。
 *  旧多选注入(vm.selMembers = …)在旧块里是取"已知选中集合"的手段; 新轨一律真实 Ctrl+click
 *  (D4 守则: 有真实 UI 路径的交互不借道 vm), 选中集合用 readInst 读数自证(第2类)。
 *
 * ── 对账实跑数字(五步对账 §5.1 × on/off 双轮, 2026-10-06 S4 批实测回填) ──
 *  · 步骤1 新 spec: 默认(on) commands run dev.e2e 全量 56 passed / 8 skipped(1.2m; 本 spec
 *    14 passed + off 组 6 skipped + hang 组 2 skipped, skip 消息可读); off 轮
 *    E2E_SKIP_CHECK=off commands run dev.e2e 全量 48 passed / 16 skipped(54.3s; 本 spec
 *    off 组 6 passed + on 组 14 skipped)。本 spec 单文件首跑 23.2s(14 passed / 6 skipped)。
 *  · 步骤2 旧脚本同参数轮(适配版): 桩 8232(off)/8233(on)/8234(error) --torrents 300 --ui both。
 *    两处临时对账脚手架(仅工作树, 已随删段一并消失, grep「临时对账脚手架」零残留):
 *    1) W4 导出段两块中和(存量 elementHandle.click 30s 超时会中断该皮肤整段, 让其后段可达);
 *    2) W2 的 armClick 依赖块C 的 armPending 预置 window.__p, S3 删块C 后前置消失 ⇒ 点击时
 *    pageerror「Cannot set properties of undefined (setting 't0')」污染收尾总检(此前被 W4
 *    超时掩盖), 适配按块C 原样预置 __p:
 *    - on 轮:  58 项 56 PASS / 2 FAIL —— 失败仅「顶栏三视图按钮存在」×2(S2 删块残留的悬空
 *      add, ok=false 恒红, 本批计划内删除); 对账范围内块D 其余 12 断言名 ×2 皮肤全 PASS。
 *    - off 轮: 8 项(--skip-check off 精简轮)全 PASS。
 *    - error 轮: 58 项 54 PASS / 4 FAIL —— 上两项之外「W5 批量限速成功回执 toast」×2 恒红
 *      (存量假红: 成功 toast 在 --cmd-result error 下不存在; 对照组: W4 导出 toast 走裸
 *      fetch 不经命令泵, error 下本来就绿)。新轨据此把限速 toast 断言门控到 ok 模式
 *      (修掉旧假红), 导出 toast 不门控(与旧存量行为一致)。
 *  · 步骤3 对账映射: 见上表 —— on 16 旧名/皮肤 → 7 test/皮肤(1:N 合并, 每个旧名有去向下落),
 *    off 4 旧名/皮肤 → 3 test/皮肤 + installRuntimeErrorGuard; 悬空 add 不迁移(删除)。
 *  · 步骤4 删旧块(与本 spec 同 commit): 旧脚本删块D 其余段 + W5-off 轮
 *    (skipCheckOffChecks + 早退分支 + SKIP_CHECK 参数/头注释)+ 探针三件退役
 *    (armPending/armClick/readPending, 零调用方)+ 悬空 add 一行, 净 28+/504-, node --check 过。
 *  · 步骤5 双复跑: 旧脚本(删段后, 同桩 8233)on 轮 32 项 0 FAIL —— 失败不增反清零: 任务书
 *    预期「仍仅 W4 存量 2 项」随 W4 段删除不再适用, 原 W4 存量超时/悬空 add/armClick
 *    pageerror 三类失败全部随所删段离开; 余下段(块B/设置/HR/列设置)在中和轮已证全绿。
 *    新 spec on/off 复跑绿(数字同步骤1); E2E_CMD_RESULT=error 抽验本 spec 14 passed /
 *    6 skipped(23.4s, 无恒红); npm run test:e2e:fast 4 passed(7.6s)不变。
 *  · 计划外发现(记录不修, 修不修走 issue 流程): ui_feedback.js 的 _menuPos(event, w=214,
 *    h=222) 以常量 h=222 估算菜单高度做视口钳位, 批量菜单 ~10 项实测 361px —— 行在视口
 *    下部时右键, 菜单底部溢出视口, 下方项(移动/标签分类/导出/批量删除)真实点击不可达
 *    (Playwright "outside of the viewport" 108 次重试耗尽; stub 150 组行占满文档时下部行
 *    滚不上来, 无 arrange 可解)。旧脚本 W4-组选中块的存量 elementHandle.click 超时使该
 *    问题从未暴露。本 spec 用「挑视口上部行」的 arrange 对冲(W4 组选中用例)。
 *    → **2026-10-06 已修**(issue 26-10-06-1717): _menuPos 只留"光标处初值", 新增
 *    ui_feedback.js::_menuFit 在开层 watcher 里按**实测** offsetWidth/Height 重钳位
 *    (state.js 的 menu/headMenu/filePrio 三个 watcher 单点)。本 spec 的 CTX-fit test
 *    是它的回归断言(挑**下部行**, 与 W4 的对冲方向相反)。
 *
 * ── D4 断言翻译守则落地说明(计划 §3.5) ──
 *  · 交互真实手势: 页签/菜单项/对话框按钮走 locator.click; 行点击(左键/修饰键/右键)走
 *    clickRow() 的 page.mouse —— 对冲写法沿用 multiselect-shows.spec(宽行居中滚动把行左缘
 *    落点滚出裁剪面的 flaky 机理与 5 拍 arrange, 见该文件头)。
 *  · evaluate 保留处(均有注释): 1) readInst 读 vm 内部字段(selMembers/selGroups/selHashSet/
 *    decoratedGroups/toasts —— 无 DOM 之外的取径, 第2类); 2) CTX-04 色探针在页面内比对
 *    var(--teal)/var(--fg-muted) 的 computed 解析值(对照 smoke.md Dark Reader 纪律: 颜色
 *    断言读自定义属性的解析结果, 不读裸 computed 背景); 3) W2 的 armPending+armClick 按
 *    旧 W2 用法原样移植(第2类时序探针; 旧脚本本段只钉 t0 不消费 —— 限速走 bulk 合单
 *    无乐观贴片, 保持同口径不新增断言)。
 *  · 阈值/语义性等待的**时长**逐字保留、机制 S4 后半显式化(S4 计划 26-11-05-0118): CTX-05
 *    移出后 450ms 内必须收起(收起延迟 ~180ms, 时长收紧即断言, toHaveCount 上限同值);
 *    W2/W4 toast 轮询上限 5s(旧 deadline 同值); W3 取消后 600ms 零 POST 观察窗(旧 400ms
 *    同款语义, 略放余量)、确认后 poll 到 1 再加 500ms 观察窗看"无误发"(旧 1200ms 等回执
 *    同语义)、块E 两条负条件观察窗(700/700ms, 旧 700/1200ms 拆正负两半)均走 Node 侧
 *    observeWindow; W5-off flags 轮询 10s(旧 waitForFunction 同值)。
 *  · 每 test 独立 context ⇒ 旧脚本跨块 settle sleep(等 3s 兜底窗口过/清选择/关弹层)不再需要。
 */

/**
 * 负条件观察窗(观察程序参数, 非条件等待): 「点了不该发的请求」没法用 expect.poll 表达 ——
 * poll 首拍即中会提前通过, 观察窗必须真实流逝才给「坏情况发生」留出暴露时长, 窗后读计数断言。
 * 走 Node 侧 setTimeout(不占页面时钟); e2e setTimeout 审计口径: 观察/业务延迟语义, 保留并注释。
 * @param {number} ms
 */
const observeWindow = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** /export 请求计数(W4 逐个导出口径, 旧 onReq 同款)。 */
const exportTap = (/** @type {import('@playwright/test').Page} */ page) => {
  const hits = { n: 0 };
  const onReq = (/** @type {import('@playwright/test').Request} */ r) => {
    if (/\/api\/torrents\/[^/?]+\/export(\?|$)/.test(r.url())) hits.n++;
  };
  page.on('request', onReq);
  return { hits, off: () => page.off('request', onReq) };
};

/**
 * reannounce 命令 POST 计数 + 目标 token 采集(块E「非活跃禁汇报」的行为层实证: 置灰项被点也不得
 * 发请求; 混选用例还要看"打到谁身上", 故连 URL 里的目标一起收)。
 * token 取 `/api/torrents/{token}/reannounce` 段: 投递收敛后组目标会展开为逐成员 hash(仅活跃的
 * 在列), 故正常路径 token 就是 40 位 hash —— 断言"非活跃行的 hash 不在其中"才落得住。
 */
const reannounceTap = (/** @type {import('@playwright/test').Page} */ page) => {
  const hits = { n: 0, targets: /** @type {string[]} */ ([]) };
  const onReq = (/** @type {import('@playwright/test').Request} */ r) => {
    if (r.method() !== 'POST' || !/\/reannounce(\?|$)/.test(r.url())) return;
    hits.n++;
    const m = /\/api\/(?:torrents|groups)\/([^/?]+)\/reannounce/.exec(r.url());
    if (m) hits.targets.push(decodeURIComponent(m[1]));
  };
  page.on('request', onReq);
  return { hits, off: () => page.off('request', onReq) };
};

/** 删除确认框视觉精修回归主体: 由 SKINS 默认矩阵与 SKINS_ALL 补足矩阵共用, 避免四皮肤 CSS 改动只验两套。 */
const hoverLayerRegression = async (page, skin) => {
  requireMode(test, { cmdResult: ['ok'] });
  await openApp(page, skin);
  await tab(page, 'torrents').click();
  await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
  await page.evaluate(() => {
    const vm = document.querySelector('#app')._vnode.component.proxy;
    const g = vm.decoratedGroups.find((x) => x && !x.virtual && x.members && x.members.length > 1);
    return void vm._deleteFlow({ keys: [], hashes: [g.members[0].hash], title: '删除该种子' });
  });
  await expect(page.locator('.modal')).toBeVisible({ timeout: 5_000 });
  await page.locator('.modal').evaluate((el) => Promise.all(el.getAnimations().map((a) => a.finished.catch(() => undefined))));
  const report = page.locator('.del-opts .del-opt').first();
  const lock = report.locator('.del-lock');
  const danger = page.locator('.del-opts .del-opt.danger');

  // 读取 hover 态颜色前等过渡落定(否则读到过渡起点的透明色)
  const settle = (loc) => loc.evaluate((el) => Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished.catch(() => undefined))));
  await report.locator('.del-opt-main').hover();
  await settle(report);
  const hover = await page.evaluate(() => {
    const row = document.querySelector('.del-opts .del-opt:not(.is-gated)');
    const m = row.querySelector('.del-opt-main');
    const l = row.querySelector('.del-lock');
    const cs = (el) => getComputedStyle(el);
    return {
      mainBg: cs(m).backgroundColor, lockBg: cs(l).backgroundColor,
      mainH: m.getBoundingClientRect().height, lockH: l.getBoundingClientRect().height,
    };
  });
  expect(hover.mainBg, 'hover 时锁格与主按钮底色一致').toBe(hover.lockBg);
  expect(hover.mainBg, 'hover 底色不得透明').not.toBe('rgba(0, 0, 0, 0)');
  expect(Math.abs(hover.mainH - hover.lockH), '锁格与主按钮等高').toBeLessThan(1);
  await lock.hover();
  await settle(report);
  expect(await lock.evaluate((el) => getComputedStyle(el).backgroundColor),
    'hover 锁本体时与整行同底色').toBe(hover.mainBg);

  // 颜色令牌按当前皮肤现算, 不写死 RGB —— 四套皮肤同口径。
  const token = (name) => page.evaluate((n) => {
    const probe = document.createElement('span');
    probe.style.borderColor = `var(${n})`;
    document.querySelector('.modal.del-compact').appendChild(probe);
    const value = getComputedStyle(probe).borderTopColor;
    probe.remove();
    return value;
  }, name);
  const info = await token('--del-info');
  const dangerColor = await token('--del-danger');
  const borderOf = (loc) => loc.evaluate((el) => getComputedStyle(el).borderTopColor);
  await report.hover();
  await settle(report);
  expect(await borderOf(report), '汇报项 hover 边框用信息色而非危险色').toBe(info);
  await danger.hover();
  await settle(danger);
  expect(await borderOf(danger), '删除文件项 hover 边框保留危险色').toBe(dangerColor);

  await page.locator('.del-opts .del-opt').nth(1).locator('.del-opt-main').click();
  const ok = page.locator('.modal-actions .bt.danger-solid');
  await expect(ok).toBeDisabled();
  await ok.hover();
  await expect(page.locator('.aq-tip')).toBeVisible({ timeout: 3_000 });
  const layers = await page.evaluate(() => ({
    tip: Number(getComputedStyle(document.querySelector('.aq-tip')).zIndex),
    mask: Number(getComputedStyle(document.querySelector('.modal-mask')).zIndex),
  }));
  expect(layers.tip, 'tooltip 层级须高于确认框遮罩').toBeGreaterThan(layers.mask);
};

for (const skin of SKINS) {
  test.describe(`皮肤 ${skin}(块D: 菜单族 + W5-off)`, () => {
    test.describe('块D 主路径(W2/W3/W4/CTX, skip-check on)', () => {
      /* 与旧脚本 off 轮早退同款互斥: 主路径断言假定 flags 开, 关态下 W3 会假红 */
      requireMode(test, { skipCheck: 'on' });
      installRuntimeErrorGuard(test);

      test('W2/W5 多选菜单: 含限速/移动两项 + 四项齐(限速/移动/跳检/导出)', async ({ page }) => {
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        const N = 3;
        await pickRows(page, N);
        await clickRow(page, page.locator('.torrent-row').nth(0), { button: 'right' });
        const texts = await openMenuTexts(page);
        // W2: 批量菜单含限速/移动两项(排序从宽, 只要求同时出现 —— 旧同口径)
        expect(texts.some((t) => t.includes('速度限制…')) && texts.some((t) => t.includes('设定位置…')),
          `批量菜单: ${texts.slice(0, 8).join(' / ')}`).toBe(true);
        // W5 汇总: 四项齐 —— 专抓"加了新项挤掉旧项"这类汇总遗漏(旧收录口径同款)
        expect(['速度限制…', '设定位置…', '跳过哈希校验…', '导出 .torrent'].every((k) => texts.some((t) => t.includes(k))),
          `四项齐: ${texts.join(' / ')}`).toBe(true);
        await page.keyboard.press('Escape');
      });

      test('W2 批量限速: 载荷形状(留空方向不提交) + 成功回执 toast(仅 ok 模式)', async ({ page }) => {
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        const N = 3;
        const picked = await pickRows(page, N);
        await clickRow(page, page.locator('.torrent-row').nth(0), { button: 'right' });
        const item = ctxItem(page, '速度限制…');
        await expect(item).toBeVisible({ timeout: 5_000 });
        const { hits, off } = bulkTap(page);
        // 旧 W2 用法原样移植(第2类时序探针): armClick 依赖 armPending 预置的 window.__p;
        // 旧脚本本段只钉 t0 不消费时序(限速走 bulk 合单、无乐观贴片), 同口径不新增断言。
        await armPending(page);
        await armClick(page, await item.elementHandle());
        await item.click();
        await expect(page.locator('.modal')).toBeVisible({ timeout: 5_000 });
        const inputs = page.locator('.dlg-fields .dlg-in');
        expect(await inputs.count(), '限速对话框双输入(上传/下载)').toBe(2);
        await inputs.nth(0).fill('1024'); // 上传 1024 KiB/s; 下载留空 = 不提交该项(D3)
        await page.locator('.dlg-actions .bt.primary').click();
        await expect.poll(() => hits.n, { message: '批量限速应发出恰好 1 条 bulk POST', timeout: 8_000 }).toBe(1);
        await observeWindow(500); // 观察窗: 确认没有第二条(旧 W3 同款"恰好 1 条"语义) —— 负条件观察窗, 见 observeWindow 注
        off();
        expect(hits.n, `选中 ${N} 个 → bulk ${hits.n} 条`).toBe(1);
        const posted = JSON.parse(/** @type {string} */ (hits.body));
        expect(posted.action, `载荷: ${JSON.stringify(posted).slice(0, 140)}`).toBe('limits');
        expect(posted.up_limit, '上传 1024 KiB/s → 1024*1024 bytes/s').toBe(1024 * 1024);
        expect('dl_limit' in posted, '留空方向不提交(dl_limit 键不出现)').toBe(false);
        expect([...posted.hashes].sort(), 'hashes 覆盖整个选中集合').toEqual([...picked].sort());

        if (CMD_RESULT === 'ok') {
          // 成功回执 toast 只在 ok 模式断言 —— error 桩下 waitCmd 回错误, 成功 toast 不存在
          // (旧 error 轮该项恒红系存量假红, S3 对账实测; 新轨按"该断言只该在 ok 模式跑"修掉)
          await expect.poll(async () => {
            const ts = await readInst(page, "(vm.toasts || []).map((t) => t.kind + '|' + t.title)");
            return (ts || []).includes(`ok|已执行: 批量速度限制(${N} 个目标)`);
          }, { message: `W5 成功回执 toast「已执行: 批量速度限制(${N} 个目标)」`, timeout: 5_000 }).toBe(true);
        }
        await readPending(page); // 收口: 清掉 armPending 的 10ms 采样器(与本 test 装的记录器配对)
      });

      test('W3 跳检菜单项(flags 开): 单选菜单 + 批量菜单都含跳检', async ({ page }) => {
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        const N = 3;
        await pickRows(page, N); // 先选中(后面批量菜单要用), 单选菜单右键未选中行不受影响
        // 单选: 右键未选中行(= 单目标菜单); 之后再右键选中锚点会整份替换菜单, 不会串台(旧同序)
        await clickRow(page, page.locator('.torrent-row').nth(N + 3), { button: 'right' });
        let texts = await openMenuTexts(page);
        expect(texts.some((t) => t.includes('跳过哈希校验…')), `单选菜单: ${texts.slice(0, 10).join(' / ')}`).toBe(true);
        // 批量: 右键选中锚点(重新校验之后、限速/移动之前, 从宽只要求出现 —— 旧同口径)
        await clickRow(page, page.locator('.torrent-row').nth(0), { button: 'right' });
        texts = await openMenuTexts(page);
        expect(texts.some((t) => t.includes('跳过哈希校验…')), `批量菜单: ${texts.slice(0, 9).join(' / ')}`).toBe(true);
        await page.keyboard.press('Escape');
      });

      test('W3 跳检确认链: 取消不提交 / 确认恰好 1 条 bulk(action=skip_check)(ok|error 模式)', async ({ page }) => {
        // hang 模式整条跳过(S7 矩阵轮 2026-10-06 实测补, 基线 26-10-06-1425): 确认按钮由
        // S4 跳检预检回执解锁(结构化骨架 aria-disabled 绑定 modal.dlg.ok.disabled, tpl/dialog-structured.html),
        // hang 下预检永不回执 ⇒ 按钮恒 disabled ⇒ click 必 30s 超时; error 模式预检有回执照常解锁
        // (矩阵 error 轮实测 0 failed), 故按 W2 toast「仅 ok 模式」同款口径限 ok|error。
        requireMode(test, { cmdResult: ['ok', 'error'] });
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        const N = 3;
        await pickRows(page, N);
        const { hits, off } = bulkTap(page);
        // 1. 取消: 点「跳检…」→ danger 确认框 → 点「取消」→ 零 bulk POST
        await clickRow(page, page.locator('.torrent-row').nth(0), { button: 'right' });
        await ctxItem(page, '跳过哈希校验…').click();
        await expect(page.locator('.modal')).toBeVisible({ timeout: 5_000 });
        await expect(page.locator('.dlg-strip')).toContainText('跳检');
        await page.locator('.dlg-actions .bt.ghost', { hasText: '取消' }).click();
        await observeWindow(600); // 旧 400ms 同款观察窗: 取消后不该有 POST —— 负条件观察窗, 见 observeWindow 注
        expect(hits.n, `取消后 bulk POST ${hits.n} 条`).toBe(0);
        // 选择未清(取消不提交也不清选) —— 旧脚本按 selMembers 现找锚点的同款自证
        expect(await readInst(page, 'vm.selMembers.length'), '取消后选择保持').toBe(N);
        // 2. 确认: 再走一遍 → 等预检解锁后点「跳检 N 个」→ 恰好 1 条 bulk(action=skip_check)
        await clickRow(page, page.locator('.torrent-row').nth(0), { button: 'right' });
        await ctxItem(page, '跳过哈希校验…').click();
        await expect(page.locator('.modal')).toBeVisible({ timeout: 5_000 });
        await page.locator('.dlg-actions .bt', { hasText: `跳检 ${N} 个` }).click();
        await expect.poll(() => hits.n, { message: '确认后应恰好 1 条 bulk POST', timeout: 8_000 }).toBe(1);
        await observeWindow(500); // 观察窗: 确认没有误发第二条(旧 1200ms 等回执同语义) —— 负条件观察窗, 见 observeWindow 注
        off();
        expect(hits.n, `确认后 bulk POST ${hits.n} 条`).toBe(1);
        const posted = JSON.parse(/** @type {string} */ (hits.body));
        expect(posted.action, `载荷: ${JSON.stringify(posted).slice(0, 140)}`).toBe('skip_check');
        expect(posted.hashes, '目标 = 选中集合').toHaveLength(N);
      });

      test('W4 多选导出: 逐个请求(数 == 选中展开数) + 成功回执 toast', async ({ page }) => {
        test.setTimeout(60_000); // 串行逐个 fetch, 组大时慢(旧 1.2s 等待的框架化等价)
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        const N = 3;
        await pickRows(page, N);
        await clickRow(page, page.locator('.torrent-row').nth(0), { button: 'right' });
        const texts = await openMenuTexts(page);
        expect(texts.some((t) => t.includes('导出 .torrent')), `批量菜单: ${texts.slice(0, 11).join(' / ')}`).toBe(true);
        const { hits, off } = exportTap(page);
        await ctxItem(page, '导出 .torrent').click();
        // 串行也全都会发: poll 到 N(旧固定等 1200ms 后断言 == N 的框架化等价)
        await expect.poll(() => hits.n, { message: `导出应对选中 ${N} 个逐个发请求(无 bulk 合单)`, timeout: 10_000 }).toBe(N);
        off();
        expect(hits.n, `选中 ${N} 个 → 导出请求 ${hits.n} 个(期望 ${N})`).toBe(N);
        // exportMulti 走裸 fetch 不经命令泵, ok/error 两模式都出成功 toast(旧 error 轮本来就绿)
        await expect.poll(async () => {
          const ts = await readInst(page, "(vm.toasts || []).map((t) => t.kind + '|' + t.title)");
          return (ts || []).includes(`ok|已导出: ${N} 个 .torrent 文件`);
        }, { message: `W5 导出成功回执 toast「已导出: ${N} 个 .torrent 文件」`, timeout: 5_000 }).toBe(true);
      });

      test('W4 组选中导出: 展开为整组成员(selHashSet 全量, 请求数 == 成员数)', async ({ page }) => {
        test.setTimeout(60_000); // 整组成员串行导出, 组大时慢
        await openApp(page, skin); // 默认分组视图
        const gRows = page.locator('.group-row[data-table="group"]');
        await expect(gRows.first()).toBeVisible({ timeout: 30_000 });
        // 反挑两个**已渲染且在视口上部**的实体组(行窗口化, 不假设排序; 只选 1 组时
        // _ctxMulti 的"范围一致"判定会降级单目标菜单 —— 旧注释同款, 必须选 2 组)。
        // 上部带的由来: 取证时批量菜单 ~10 项实测 393px 高于 _menuPos 定位用的 h=222 常量估算,
        // 行在视口下部时菜单底部溢出视口、下方菜单项真实点击不可达("outside of the viewport"
        // 108 次重试耗尽), 且 stub 150 组行占满文档、下部行滚不上来。该产品侧钳位问题已于
        // 2026-10-06 修复(issue 26-10-06-1717: ui_feedback.js::_menuFit 按实测高度重钳位,
        // 回归断言 = 本 spec 的 CTX-fit test); 这里保留"挑上部行"只是让本用例少一层依赖。
        const keys = await readInst(page, `(() => {
          const ok = new Set(vm.decoratedGroups
            .filter((g) => !g.virtual && (g.members || []).length).map((g) => g.key));
          const head = document.querySelector('.sticky-head');
          const min = (head ? head.getBoundingClientRect().bottom : 0) + 12;
          const out = [];
          for (const el of document.querySelectorAll('.group-row[data-table="group"]')) {
            const k = el.getAttribute('data-key');
            const r = el.getBoundingClientRect();
            if (ok.has(k) && r.top >= min && r.bottom <= 500) { out.push(k); if (out.length >= 2) break; }
          }
          return out;
        })()`);
        expect(keys, '视口上部找到两个可选的实体组').toHaveLength(2);
        const pickedRows = /** @type {string[]} */ (keys)
          .map((k) => page.locator(`.group-row[data-table="group"][data-key="${k}"]`));
        for (const r of pickedRows) {
          await clickRow(page, r, { modifiers: ['Control'] });
        }
        expect(await readInst(page, 'vm.selGroups.length'), 'Ctrl+click 两组后 selGroups').toBe(2);
        const ginfo = await readInst(page, `(() => {
          const sel = new Set(vm.selGroups);
          const gs = vm.decoratedGroups.filter((g) => sel.has(g.key));
          return { members: gs.reduce((n, g) => n + (g.members || []).length, 0), expanded: vm.selHashSet.size };
        })()`);
        expect(ginfo.expanded, `selHashSet 全量展开(${ginfo.expanded}) == 成员数(${ginfo.members})`)
          .toBe(ginfo.members);
        // 右键**选中**的组行(右键未选中组行会降级单目标菜单, 导出数就不对)
        await clickRow(page, pickedRows[0], { button: 'right' });
        const item = ctxItem(page, '导出 .torrent');
        await expect(item).toBeVisible({ timeout: 5_000 });
        const { hits, off } = exportTap(page);
        await item.click();
        await expect.poll(() => hits.n, {
          message: `组选中导出应展开为整组成员(${ginfo.members} 个请求)`, timeout: 15_000,
        }).toBe(ginfo.expanded);
        off();
        expect(hits.n, `2 组 ${ginfo.members} 成员 → 导出请求 ${hits.n} 个`).toBe(ginfo.expanded);
      });

      test('CTX-fit 视口下部行的批量菜单整份落在视口内(底部项可点)', async ({ page }) => {
        /* 回归(issue 26-10-06-1717): 钳位用常量 h=222 估算菜单高度, 批量菜单实测 ~361px ⇒
         * 锚点落在视口下部时菜单底越过下缘, 底部项(标签分类/导出/批量删除)真实点击不可达
         * (Playwright "element is outside of the viewport" 重试到超时)。修后按**实测高度**
         * 重钳位; 这里故意挑视口最下 220px 带内的行 —— 锚点 y 越低越容易溢出, 修复前必红。
         * 判据 = 几何(菜单盒整体在视口内) + 真实手势(点底部最后一项, 走 locator.click 不绕 vm)。 */
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        // 反挑**最靠下的两个**完整可见行: clickRow 对界内行不做居中滚动, 故锚点 y 可控
        // (与 W4 组选中导出那段"挑上部行"的对冲方向相反, 正是本回归的触发几何)。
        // 从末行倒着取, 行高不齐(带 H&R 的行多一行, 三皮肤 ~44/65px)也能稳定拿到底部行。
        const band = await readInst(page, `(() => {
          const out = [];
          const rows = [...document.querySelectorAll('.torrent-row')];
          for (let i = rows.length - 1; i >= 0; i--) {
            const r = rows[i].getBoundingClientRect();
            if (r.top >= window.innerHeight * 0.5 && r.bottom <= window.innerHeight - 8) {
              out.push(i);
              if (out.length >= 2) break;
            }
          }
          return out;
        })()`);
        expect(band, '视口下半带内找到两个完整可见的可右键行').toHaveLength(2);
        const picked = band.map((/** @type {number} */ i) => page.locator('.torrent-row').nth(i));
        for (const r of picked) {
          await clickRow(page, r, { modifiers: ['Control'] });
        }
        expect(await readInst(page, 'vm.selMembers.length'), 'Ctrl+click 两行后选中集合').toBe(2);
        await clickRow(page, picked[0], { button: 'right' });
        const menu = page.locator('.ctx-menu');
        await expect(menu).toBeVisible({ timeout: 5_000 });
        const vp = /** @type {{width: number, height: number}} */ (page.viewportSize());
        const b = /** @type {{x: number, y: number, width: number, height: number}} */ (await menu.boundingBox());
        expect(b, '菜单盒量不到').toBeTruthy();
        expect(Math.round(b.y + b.height),
          `菜单底 ${Math.round(b.y + b.height)} 应 ≤ 视口高 - 8(${vp.height - 8}) —— 溢出即底部项点不到`)
          .toBeLessThanOrEqual(vp.height - 8 + 1);
        // 横轴(左/右缘)断言不在本支: 本支锚点在行左缘(clientX≈14), 菜单盒 14..210 远离
        // 两缘, 顺带的横轴断言恒真 —— 已拆到下面两支独立用例(issue 26-10-20-0148)。
        // 底部最后一项走真实点击: 溢出时这里报 "outside of the viewport" 直到超时(修复前的签名)
        await ctxItemById(page, 'delete').click();
        await expect(page.locator('.modal')).toBeVisible({ timeout: 5_000 });
        await page.keyboard.press('Escape'); // 收掉确认框(本用例只验可达性, 不提交)
        await expect(page.locator('.modal')).toHaveCount(0);
      });

      /* CTX-fit 横轴(issue 26-10-20-0148 清偿): 左/右缘 clamp 的独立回归断言。
       * 由来: ui_feedback.js 的 _menuPos(开层估算)+ _menuFit(实测重钳位)两级都含
       * max(EDGE, …) 左缘钳位, 但 e2e 原先只有 CTX-fit 里一条顺带的右缘断言, 左缘无用例。
       * 几何事实(2026-10-20 实测, 双皮肤同): 表格滚动容器 .group-table 的左缘被 .layout 的
       * 12px padding 钉死(x=12), 行可点击区恒 ≥12, 而 clamp 的 EDGE=8 ⇒ 真实手势到不了
       * clientX<8, 左缘 clamp 结构上不可达; 右缘真实可达(锚点贴容器右缘)。
       * 左缘支因此走**合成 contextmenu**(clientX=2, dispatch 在真实行元素上): 事件仍经
       * 真实链路 Vue @contextmenu → openMemberMenu → _menuPos → _menuFit 实测重钳位,
       * 不借道 vm(D4 守则禁的是 vm 旁路; 本文件既有 dispatchEvent 先例 —— 块E 的 pill 点击)。
       * 红验(两支各自的可红性, 见 issue 报告 §04): 左缘两级 max 全拆 → 左缘支红/右缘支绿;
       * 右缘两级钳位全拆 → 右缘支红/左缘支绿。 */
      test('CTX-fit 右缘: 锚点贴滚动容器右缘, 菜单右缘钳进视口(≤ 视口宽 - 8)', async ({ page }) => {
        /* 真实手势: 行横跨整表(实测 2648px > 视口), 锚点 x 取容器右缘内侧 2px ——
         * clientX(≈1426) > 视口宽-估算宽-8 ⇒ 右缘两级 clamp 都咬合; 全拆则菜单右缘
         * = clientX + 实测宽(≈1622)越出视口, 本断言红(红验实测)。 */
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        const spot = await page.evaluate(() => {
          const cont = document.querySelector('.group-table');
          if (!cont) return null;
          const x = cont.getBoundingClientRect().right - 2;
          const guard = [...document.querySelectorAll('.sticky-head')]
            .reduce((m, h) => Math.max(m, h.getBoundingClientRect().bottom), 0);
          const rows = [...document.querySelectorAll('.torrent-row')];
          for (let i = 0; i < rows.length; i++) {
            const r = rows[i].getBoundingClientRect();
            if (r.top >= guard + 8 && r.bottom <= window.innerHeight - 8) {
              const y = r.top + r.height / 2;
              const hit = document.elementFromPoint(x, y);
              if (hit && rows[i].contains(hit)) return { x, y };
            }
          }
          return null;
        });
        expect(spot, '视口内找到完整可见行且容器右缘落点在行上').toBeTruthy();
        const s = /** @type {{x: number, y: number}} */ (spot);
        await page.mouse.click(s.x, s.y, { button: 'right' });
        const menu = page.locator('.ctx-menu');
        await expect(menu).toBeVisible({ timeout: 5_000 });
        const vp = /** @type {{width: number, height: number}} */ (page.viewportSize());
        /* 26-11-17-0059 W2(1) shell 修复后改 settle 轮询断言: 右缘 clamp 有两级收敛链
         * (_menuPos 估算钳位 -> _menuFitRefit $nextTick 实测钳位 -> rAF settle 逐帧复核),
         * 首帧按估算宽(214)钳位, 实测宽(246)在 settle 内落定 —— 修复前量测 roundtrip 恒
         * 落在收敛完成后, 修复后(弹层迁 #app 直属, 补丁/绘制时序前移)单帧快照可能捕到
         * 收敛中间帧(短暂右缘 +8px)。改 expect.toPass 轮询到 settle 落定再判: 用户可点
         * 的是落定态, 永久溢出(clamp 全拆)照样轮询超时红 —— 红验性质不变。 */
        await expect(async () => {
          const b2 = await menu.boundingBox();
          expect(b2, '菜单盒量不到').toBeTruthy();
          expect(Math.round(b2.x + b2.width),
            `菜单右缘 ${Math.round(b2.x + b2.width)} 应 ≤ 视口宽 - 8(${vp.width - 8}) —— 溢出即右缘项点不到`)
            .toBeLessThanOrEqual(vp.width - 8 + 1);
        }).toPass({ timeout: 5_000 });
        const b = await menu.boundingBox();
        expect(b, '菜单盒量不到').toBeTruthy();
        await page.keyboard.press('Escape');
        await expect(menu).toHaveCount(0);
      });

      test('CTX-fit 左缘: 锚点 clientX<8, 菜单左缘钳进视口(≥ 8)', async ({ page }) => {
        /* 合成 contextmenu(clientX=2)派发在真实行元素上(为何不能走真实手势见上注):
         * _menuPos 的 max(8,·) 与 _menuFit 的 max(EDGE,·) 应把菜单左缘钳回 8;
         * 两级全拆则菜单左缘 = 2, 本断言红(红验实测)。 */
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        const opened = await page.evaluate(() => {
          const guard = [...document.querySelectorAll('.sticky-head')]
            .reduce((m, h) => Math.max(m, h.getBoundingClientRect().bottom), 0);
          const rows = [...document.querySelectorAll('.torrent-row')];
          for (let i = 0; i < rows.length; i++) {
            const r = rows[i].getBoundingClientRect();
            if (r.top >= guard + 8 && r.bottom <= window.innerHeight - 8) {
              const y = r.top + r.height / 2;
              rows[i].dispatchEvent(new MouseEvent('contextmenu', {
                bubbles: true, cancelable: true, clientX: 2, clientY: y,
              }));
              return { y, row: rows[i].className };
            }
          }
          return null;
        });
        expect(opened, '视口内找到完整可见行(左缘锚点)').toBeTruthy();
        const menu = page.locator('.ctx-menu');
        await expect(menu).toBeVisible({ timeout: 5_000 });
        const b = /** @type {{x: number, y: number, width: number, height: number}} */ (await menu.boundingBox());
        expect(b, '菜单盒量不到').toBeTruthy();
        expect(Math.round(b.x),
          `菜单左缘 ${Math.round(b.x)} 应 ≥ 8 —— clientX=2 的锚点应被左缘 clamp 钳回(溢出即左缘项点不到)`)
          .toBeGreaterThanOrEqual(8 - 1);
        await page.keyboard.press('Escape');
        await expect(menu).toHaveCount(0);
      });

      test('CTX-04/05/06 次级菜单: 唯一入口(更多操作) / 复制族并入 / 悬停语义色不变灰 / 移出收起', async ({ page }) => {
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        await clickRow(page, page.locator('.torrent-row').nth(0), { button: 'right' });
        await expect(page.locator('.ctx-menu')).toBeVisible({ timeout: 5_000 });
        // CTX-06: 一级只允许一个**静态**次级菜单入口(复制族曾单列第二个子面板)。现产品另有
        // 两个动态父项:「转移到」(commit d839a417, subName=CTX_DYN_SUB, 目标来自当前种子/组)
        // 与「标识」(S3 计划 26-12-16-0230, subName=CTX_MARK_SUB, 子项 = 映射里的 tag 源标识),
        // 故一级 has-sub 恒 = 3: 动态转移 + 动态标识 + 静态「更多操作」。用 data-item 锁定身份, 不靠位置。
        const subs = page.locator('.ctx-menu > .ctx-item.has-sub');
        expect(await subs.count(), '一级 has-sub = 动态「转移到」+ 动态「标识」+ 静态「更多操作」').toBe(3);
        await expect(subs.filter({ hasText: '转移到' }), '动态次级入口「转移到」在座').toHaveCount(1);
        await expect(subs.filter({ hasText: '标识' }), '动态次级入口「标识」在座').toHaveCount(1);
        const more = page.locator('.ctx-menu > .ctx-item.has-sub[data-item="sub-more"]');
        await expect(more).toContainText('更多操作');
        // 展开子面板(hover 父项 —— 与用户路径一致)
        await more.hover();
        await expect(page.locator('.ctx-sub')).toBeVisible({ timeout: 3_000 });
        const panel = ((await page.locator('.ctx-sub').textContent()) || '').replace(/\s+/g, ' ');
        // 复制族只剩 name/hash 两项(copy-magnet 已退役, issue 26-11-09-0639)
        for (const t of ['复制名称', '复制哈希']) {
          expect(panel, `复制族并入「更多操作」面板: ${panel.slice(0, 90)}`).toContain(t);
        }
        expect(panel, '复制 magnet 不得回潮(入口已下线)').not.toContain('复制 magnet');
        // CTX-04: `.ctx-item:hover .ico` 是后代选择器, 而 .ctx-sub 是父项的 DOM 后代 ⇒ hover
        // 父项会把整个子面板图标刷成 --fg-muted(修之前的恒红形态)。判据: 悬停父项时子面板
        // 首项图标(.ico-queue)的 computed color 仍是语义色(--teal)。页面内比对 var() 的解析值
        // (smoke.md Dark Reader 纪律: 颜色断言读自定义属性解析结果; evaluate 第2类读数)。
        const probe = await page.evaluate(`(() => {
          const el = document.querySelector(".ctx-sub .ico-queue");
          if (!el) return null;
          const mk = (v) => { const s = document.createElement("span"); s.style.color = v; document.body.appendChild(s); return s; };
          const muted = mk("var(--fg-muted)"), teal = mk("var(--teal)");
          const out = {
            icon: getComputedStyle(el).color,
            muted: getComputedStyle(muted).color,
            teal: getComputedStyle(teal).color,
          };
          muted.remove(); teal.remove();
          return out;
        })()`);
        expect(probe, '子面板没展开, 读不到图标').toBeTruthy();
        expect(/** @type {{icon: string, teal: string, muted: string}} */ (probe).icon,
          `图标 ${probe && probe.icon} / 语义色(--teal) ${probe && probe.teal} / 灰(--fg-muted) ${probe && probe.muted}`)
          .toBe(/** @type {{icon: string, teal: string}} */ (probe).teal);
        expect(/** @type {{icon: string, muted: string}} */ (probe).icon).not.toBe(/** @type {{muted: string}} */ (probe).muted);
        // CTX-05: 只有 mouseenter 展开、没有任何收起 ⇒ 子面板会一直挂在屏幕上(修前形态)。
        // hover 到另一个一级项 → 450ms 后 .ctx-sub 必须为 0(收起延迟 ~180ms, 等 450ms 是断言语义)
        await page.locator('.ctx-menu > .ctx-item').first().hover();
        // 旧 450ms 睡等「收起延迟 ~180ms, 等 450ms 是断言语义」→ DOM 条件自动轮询且上限同值:
        // 收起必须发生在 450ms 内(不是"5s 内收就行" —— 时长收紧本身就是断言的一部分)
        await expect(page.locator('.ctx-sub')).toHaveCount(0, { timeout: 450 });
        await page.keyboard.press('Escape'); // 收尾关菜单
        await expect(page.locator('.ctx-menu')).toHaveCount(0);
      });

      /* CTX-reopen(issue 26-11-20-0321): 菜单已开且 flyout 展开时右键另一行 =
       * visible true->true 对象替换, state.js 的 menu.visible 关层 watcher 不触发; 旧实现把
       * subMenu/subFlip/subTop 与挂起计时器带进新菜单 —— 新菜单直接挂着旧面板, 钳位按旧
       * 父项位置算, hover 前不自愈。两支入口各测一次: 组行走 openMenu(flyout=转移到),
       * 单种子行走 openMemberMenu(flyout=更多操作)。首开用真实右键手势, 重开派合成
       * contextmenu 走真实 Vue handler(理由见用例内), 两处都不直接调 vm 方法。 */
      test('CTX-reopen 行菜单重开: 旧 flyout 与旧钳位不残留 @fast', async ({ page }) => {
        await openApp(page, skin);
        const reopen = async (/** @type {string} */ sel, /** @type {string} */ subItem) => {
          await expect(page.locator(sel).first()).toBeVisible({ timeout: 30_000 });
          // 首开落点从真实 DOM 量(不借 vm 造菜单); 重开另在同一次 evaluate 内派发,
          // 赶在 CTX-05 的 180ms 计时器前 —— 否则旧实现也自愈, 失去判别力。
          const first = /** @type {{x: number, y: number, id: string}} */ (await page.evaluate((selector) => {
            const guard = [...document.querySelectorAll('.sticky-head')]
              .reduce((mx, h) => Math.max(mx, h.getBoundingClientRect().bottom), 0);
            for (const el of document.querySelectorAll(selector)) {
              const r = el.getBoundingClientRect();
              const x = r.left + 8, y = r.top + 8;
              if (r.top >= guard + 8 && r.bottom <= window.innerHeight - 8) {
                const hit = document.elementFromPoint(x, y);
                if (hit && el.contains(hit)) {
                  return { x, y, id: el.getAttribute('data-key') || el.getAttribute('data-hash') || '' };
                }
              }
            }
            return null;
          }, sel));
          expect(first, `${sel}: 视口内找到可右键行`).toBeTruthy();
          await page.mouse.click(first.x, first.y, { button: 'right' });
          const menu = page.locator('.ctx-menu');
          await expect(menu).toBeVisible({ timeout: 5_000 });
          await page.locator(`.ctx-menu > .ctx-item.has-sub[data-item="${subItem}"]`).hover();
          await expect(page.locator('.ctx-menu .ctx-sub')).toBeVisible({ timeout: 3_000 });
          /* 先把指针移离旧父项: 合成重开只改 DOM 不挪鼠标, 新菜单在新锚点重排后旧指针
           * 可能正好落到新菜单的别的 has-sub 项(prism 落在「转移到」), mouseenter 合法开
           * 新面板, 把「重开即清链」判据污染成 hover 判据。移开只挂 180ms 收起计时,
           * 下面紧接的合成 contextmenu 在计时前派发, openMenu/openMemberMenu 的 keepSub
           * 会撤掉它 —— 旧实现不 keepSub/不清链仍会残留, 守阵强度不降。 */
          await page.mouse.move(0, 0);
          /* 重开这一下走**合成 contextmenu**(派在真实行元素上, 不绕 Vue handler): (1)必须赶在
           * CTX-05 的 180ms 收起计时器之前重开, 否则旧实现也自愈、守阵失去判别力; (2)菜单从
           * 首行向下展开会盖住邻近行, 坐标落点会打在旧菜单上(实测右键命中了第三行)。本文件
           * CTX-fit 左缘支同款先例: 真实手势结构上不可达时用 dispatchEvent 走真实链路。 */
          const secondId = await page.evaluate((selector) => {
            const rows = [...document.querySelectorAll(selector)];
            for (const el of rows.slice(3)) {
              const r = el.getBoundingClientRect();
              const id = el.getAttribute('data-key') || el.getAttribute('data-hash') || '';
              if (!id) continue;
              el.dispatchEvent(new MouseEvent('contextmenu', {
                bubbles: true, cancelable: true,
                clientX: r.left + 8, clientY: r.top + 8,
              }));
              return id;
            }
            return '';
          }, sel);
          expect(secondId, `${sel}: 找到第二行并派发重开`).toBeTruthy();
          await expect(menu, '重开后新菜单应在').toBeVisible({ timeout: 5_000 });
          // 目标必须真的换到第二行: 否则重开没走 openMenu, 下面三项断言在旧实现上也绿
          const targetKey = await readInst(page, sel.startsWith('.group-row') ? 'vm.menu.key' : 'vm.menu.hash');
          expect(targetKey, '重开应命中另一行的上下文对象').toBe(secondId);

          expect(await readInst(page, 'vm.subMenu'), 'vm.subMenu').toBe('');
          expect(await readInst(page, 'vm.subFlip'), 'vm.subFlip').toBe(false);
          expect(await readInst(page, 'vm.subTop'), 'vm.subTop').toBe(-6);
          await expect(page.locator('.ctx-menu .ctx-sub'), '旧 flyout 不得挂在新菜单上').toHaveCount(0);
          // 清链后 hover 仍可正常展开新面板(不是把 flyout 功能一并弄坏)
          await page.locator(`.ctx-menu > .ctx-item.has-sub[data-item="${subItem}"]`).hover();
          await expect(page.locator('.ctx-menu .ctx-sub')).toBeVisible({ timeout: 3_000 });
          await page.keyboard.press('Escape');
          await expect(menu).toHaveCount(0);
        };
        // openMenu: 组行(默认视图)的次级入口是「转移到」(member 支才另有「更多操作」)
        await reopen('.group-row[data-table="group"]', 'transfer');
        // openMemberMenu: 单种子行的次级入口「更多操作」
        await tab(page, 'torrents').click();
        await reopen('.torrent-row', 'sub-more');
      });

      /* 菜单键帽(计划 26-11-12-0344 S2): 键帽文本由注册表渲染层经 kbShortcutDisplay 现算
       * (kbSerialWithDraft ⊕ kbDisplayName, 菜单项 key 字段引用 shortcuts 注册表 shortcut id),
       * 断言面 = 有键位项出键帽 / danger 项照常(D5) / 不映射项(limits)与空位项(share-limits,
       * def:"")不渲染键帽但 label flex 吃满整行(I5 留白对齐) / 动态子项(转移到)零键帽 /
       * 改绑后键帽即时跟随(读 AQB_KEYS 草稿, I1) / 空位绑键后键帽自动出现(G2) /
       * 置灰行键帽随行(dyn gate 置灰项键帽色 == --fg-dim, 与 --fg 可区分)。
       * 改绑借用 window.AQB_KEYS.apply —— 设置键位面板「即时试用稿」的同一单点(shortcuts.js),
       * 面板 UI 改绑链由键位面板专题自守, 这里只证菜单侧读的是草稿不是模板基准。 */
      test('菜单键帽: 绑定项出键帽 / 不映射与空位项留白 / 改绑即时跟随 @fast', async ({ page }) => {
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        // 不选中直接右键 = member(单种子)菜单
        await clickRow(page, page.locator('.torrent-row').nth(0), { button: 'right' });
        const menu = page.locator('.ctx-menu');
        await expect(menu).toBeVisible({ timeout: 5_000 });
        // 绑定项出键帽(现算显示串): 启动 -> S
        await expect(ctxItemById(page, 'resume').locator('.aq-kbd')).toHaveText('S');
        // danger 项键帽照常显示(D5): 强制重新汇报 -> Shift + A
        await expect(ctxItemById(page, 'reannounce').locator('.aq-kbd')).toHaveText('Shift + A');
        // 不映射项留白: limits 无键帽节点, label 仍 flex 吃满整行(对齐位保留, I5)
        const limits = ctxItemById(page, 'limits');
        await expect(limits.locator('.aq-kbd')).toHaveCount(0);
        const grow = await limits.locator('.ctx-text').evaluate((el) => getComputedStyle(el).flexGrow);
        expect(grow, '无键位项 label 弹性吃满整行(I5 留白对齐)').toBe('1');
        // W4 恒渲染固定预留键位列(计划 26-11-14-0041 S3): 无键位项也恒渲染 .ctx-kbd-slot,
        // 槽内不渲染 kbd(空串留白, 不出现空括号), 且槽右缘与有键位项逐行对齐 —— 显影只切
        // 键帽 opacity/visibility, 槽恒在 DOM 几何不变 => 显影前后文字零位移(I3)。
        await expect(limits.locator('.ctx-kbd-slot')).toHaveCount(1);
        await expect(limits.locator('.ctx-kbd-slot')).toHaveText('');
        const blankSlotRight = await limits.locator('.ctx-kbd-slot').evaluate((el) => Math.round(el.getBoundingClientRect().right));
        const boundSlotRight = await ctxItemById(page, 'resume').locator('.ctx-kbd-slot').evaluate((el) => Math.round(el.getBoundingClientRect().right));
        expect(Math.abs(boundSlotRight - blankSlotRight), '恒渲染键位槽逐行右缘对齐(无键位项留白对齐)').toBeLessThanOrEqual(1);
        // 键帽右对齐: 键帽右缘 == 项右缘 - 项现算水平 padding(D17 收紧到 8px, ±1px, 与留白项共同守住右缘对齐)
        const align = await ctxItemById(page, 'resume').evaluate((el) => {
          const i = el.getBoundingClientRect();
          const k = el.querySelector('.aq-kbd').getBoundingClientRect();
          const st = getComputedStyle(el);
          return { delta: Math.round(i.right - parseFloat(st.paddingRight) - k.right), padRight: st.paddingRight };
        });
        expect(align.padRight, 'D17 四皮肤 .ctx-item 水平 padding 收紧到 8px').toBe('8px');
        expect(Math.abs(align.delta), `键帽右缘偏差 ${align.delta}px 应等于项右 padding`).toBeLessThanOrEqual(1);
        // 置灰行键帽随行(dyn gate, S2 增量): 桩 _STATES 轮转窗口内必有暂停行(delta-sync/optimistic
        // 挑行同款), 单目标全非活跃 -> reannounceMenuGate 拦 -> reannounce 项 is-gated(各皮肤
        // components.css 置灰链 label 走 --fg-dim)。S2 后 .aq-kbd 基形已弱化到 --fg-dim 且默认
        // 隐藏(显影 / 常驻态才可见); 显式 `.ctx-menu .ctx-item.is-gated .aq-kbd` 规则作为锚锁死
        // 置灰色, 防皮肤 hover / 高对比把键帽抬回 --fg(即旧基形)。颜色比对沿用 CTX-04 色探针
        // 口径(页面内解析 var() 再比 computed, 字符串 evaluate 形式): 键帽色必须 == --fg-dim
        // 解析值且 != --fg 解析值(后者只证两色可区分 —— 规则是否缺席由 test_webui_kbd_keycap
        // 的静态锚守, 不再靠本断言, 因基形已是 --fg-dim)。
        await page.keyboard.press('Escape');
        await expect(menu).toHaveCount(0);
        const pausedRows = page.locator('.torrent-row');
        const pausedCount = await pausedRows.count();
        let pausedRow = null;
        for (let i = 0; i < pausedCount; i++) {
          const cls = (await pausedRows.nth(i).getAttribute('class')) || '';
          if (cls.includes('s-paused')) { pausedRow = pausedRows.nth(i); break; }
        }
        expect(pausedRow, '存在暂停行(dyn gate 置灰形态的载体)').toBeTruthy();
        await clickRow(page, pausedRow, { button: 'right' });
        await expect(menu).toBeVisible({ timeout: 5_000 });
        const reann = ctxItemById(page, 'reannounce');
        await expect(reann, '暂停行 member 菜单 reannounce 置灰(dyn gate)').toHaveClass(/is-gated/);
        const kbdColor = await page.evaluate(`(() => {
          const item = document.querySelector('.ctx-menu .ctx-item.is-gated[data-item="reannounce"]');
          if (!item) return null;
          const kbd = item.querySelector('.aq-kbd');
          if (!kbd) return null;
          const mk = (v) => { const s = document.createElement("span"); s.style.color = v; document.body.appendChild(s); return s; };
          const dim = mk("var(--fg-dim)"), fg = mk("var(--fg)");
          const out = { kbd: getComputedStyle(kbd).color, dim: getComputedStyle(dim).color, fg: getComputedStyle(fg).color };
          dim.remove(); fg.remove();
          return out;
        })()`);
        expect(kbdColor, '置灰 reannounce 项未渲染或无键帽').toBeTruthy();
        expect(kbdColor.kbd,
          `置灰行键帽 ${kbdColor.kbd} 应随行走置灰(--fg-dim 解析值 ${kbdColor.dim})`).toBe(kbdColor.dim);
        expect(kbdColor.kbd, '常态键帽色(--fg)与置灰色可区分(否则本断言恒绿)').not.toBe(kbdColor.fg);
        // 「更多操作」次级: 绑定项出键帽(copy-name -> Shift + C), 空位项(share-limits)默认留白
        await page.locator('.ctx-menu > .ctx-item.has-sub[data-item="sub-more"]').hover();
        const subMore = page.locator('.ctx-menu > .ctx-item.has-sub[data-item="sub-more"] > .ctx-sub');
        await expect(subMore).toBeVisible({ timeout: 3_000 });
        await expect(subMore.locator('.ctx-item[data-item="copy-name"] .aq-kbd')).toHaveText('Shift + C');
        await expect(subMore.locator('.ctx-item[data-item="share-limits"] .aq-kbd')).toHaveCount(0);
        // W4: 空位项也恒渲染键位槽, 槽内留白(绑键后重开菜单才填文本, 见下方改绑用例)
        await expect(subMore.locator('.ctx-item[data-item="share-limits"] .ctx-kbd-slot')).toHaveCount(1);
        await expect(subMore.locator('.ctx-item[data-item="share-limits"] .ctx-kbd-slot')).toHaveText('');
        // 动态子项(转移到)零键帽: 子项由 vm 单点供给, 无 key 字段自然留白(I2)
        await page.locator('.ctx-menu > .ctx-item.has-sub[data-item="transfer"]').hover();
        const subTransfer = page.locator('.ctx-menu > .ctx-item.has-sub[data-item="transfer"] > .ctx-sub');
        await expect(subTransfer).toBeVisible({ timeout: 3_000 });
        expect(await subTransfer.locator('.aq-kbd').count(), '转移到子面板零键帽').toBe(0);
        expect(await subTransfer.locator('.ctx-kbd-slot').count(), '转移到子面板每项仍恒渲染键位槽(槽内留白)').toBeGreaterThan(0);
        await page.keyboard.press('Escape');
        await expect(menu).toHaveCount(0);
        // 改绑即时跟随: AQB_KEYS.apply = 设置键位面板「即时试用稿」同一单点, 草稿胜出模板基准(I1)
        // (字符串 evaluate 形式, 与 trigger-scope.spec 同款 —— 避开 @ts-check 对 AQB_* 自定义全局的误报)
        await page.evaluate(
          "window.AQB_KEYS && window.AQB_KEYS.apply({ schema_version: 1, template: 'aqb-default', overrides: { 'act-resume': 'KeyX', 'share-limits': 'KeyL' } })"
        );
        await clickRow(page, page.locator('.torrent-row').nth(1), { button: 'right' });
        await expect(ctxItemById(page, 'resume').locator('.aq-kbd'), '改绑后键帽即时跟随(读草稿非模板基准)').toHaveText('X');
        // 空位绑键后键帽自动出现(G2): share-limits -> L
        await page.locator('.ctx-menu > .ctx-item.has-sub[data-item="sub-more"]').hover();
        await expect(subMore).toBeVisible({ timeout: 3_000 });
        await expect(subMore.locator('.ctx-item[data-item="share-limits"] .aq-kbd'), '空位绑键后键帽出现').toHaveText('L');
        await page.keyboard.press('Escape');
        await expect(menu).toHaveCount(0);
        await page.evaluate('window.AQB_KEYS && window.AQB_KEYS.apply(null)'); // 收口: 回滚试用稿(内存态, 防同页复用串台)
      });

      /* CTX-sub fit(2026-10-10 用户报「二级菜单显示不全, 部分出现在屏幕外」的回归断言):
       * 子面板不能搬出父项(CTX-05 的 mouseleave 语义依赖它是父项 DOM 后代), 只能按触发
       * 位置就地收进视口 —— 水平: .ctx-sub 锚在父项**右缘**+4px, 旧判据从父项**左缘**+200
       * 估算少算一个父项宽, 菜单右缘离视口 200~390px 时判"不用翻", 子面板整条探出右缘;
       * 垂直: 子面板 ~12 项(≈440px)锚在父项顶-6px, 父项靠视口下部时底越下缘, 旧实现
       * 无任何垂直处理。断言 = 子面板盒四边全部收进视口(±1px, 与主菜单 CTX-fit 同口径)。
       * arrange: 挑视口下半带内完整可见的行, 右键点行右段(光标 x = vw-320, 落在旧判据
       * "不翻"窗口(vw-404, vw-214] 内且新判据必翻) —— 一级菜单钳位后父项靠下部, 双轴同证。 */
      test('CTX-sub fit: 子面板整盒收进视口(右缘翻转 + 底缘上移)', async ({ page }) => {
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        const spot = await page.evaluate(() => {
          const rows = [...document.querySelectorAll('.torrent-row')];
          for (let i = rows.length - 1; i >= 0; i--) {
            const r = rows[i].getBoundingClientRect();
            if (r.top >= window.innerHeight * 0.5 && r.bottom <= window.innerHeight - 8) {
              const x = Math.min(r.right - 12, window.innerWidth - 320);
              const y = r.top + 10;
              const hit = document.elementFromPoint(x, y);
              if (hit && rows[i].contains(hit)) return { x, y };
            }
          }
          return null;
        });
        expect(spot, '视口下半带内找到可右键的行(行右段落点)').toBeTruthy();
        await page.mouse.click(spot.x, spot.y, { button: 'right' });
        await expect(page.locator('.ctx-menu')).toBeVisible({ timeout: 5_000 });
        await page.locator('.ctx-menu > .ctx-item.has-sub[data-item="sub-more"]').hover();
        const sub = page.locator('.ctx-sub');
        await expect(sub).toBeVisible({ timeout: 3_000 });
        const vp = /** @type {{width: number, height: number}} */ (page.viewportSize());
        const b = /** @type {{x: number, y: number, width: number, height: number}} */ (await sub.boundingBox());
        expect(b, '子面板盒量不到').toBeTruthy();
        expect(Math.round(b.x + b.width),
          `子面板右缘 ${Math.round(b.x + b.width)} 应 ≤ 视口宽 - 8 —— 溢出即右缘项点不到`)
          .toBeLessThanOrEqual(vp.width - 8 + 1);
        expect(Math.round(b.x), `子面板左缘 ${Math.round(b.x)} 应 ≥ 8(翻转后不得越左缘)`)
          .toBeGreaterThanOrEqual(8 - 1);
        expect(Math.round(b.y + b.height),
          `子面板底缘 ${Math.round(b.y + b.height)} 应 ≤ 视口高 - 8 —— 旧实现无垂直钳位, 底越下缘`)
          .toBeLessThanOrEqual(vp.height - 8 + 1);
        expect(Math.round(b.y), `子面板顶缘 ${Math.round(b.y)} 应 ≥ 8(上移后不得越上缘)`)
          .toBeGreaterThanOrEqual(8 - 1);
        await page.keyboard.press('Escape'); // 收尾关菜单
        await expect(page.locator('.ctx-menu')).toHaveCount(0);
      });

      /* CTX-sub fit 首行场景(issue 26-11-13-0443): 右键**首行**时菜单贴视口顶、「更多操作」
       * 父项靠视口下部, 子面板被钳位上移收进视口 —— 但主菜单 _menuFitRefit 的 rAF 二次收口
       * 会在子面板**单次钳位之后**再修正一次菜单 x/y(~2px, 首钳用未落定分数像素尺寸), 锚点
       * 随之移动, 子面板不跟随 => 底缘溢出 vh-8 契约 ~2px, 末项「复制哈希」贴视口下缘被裁
       * (四皮肤一致)。修法 = 子面板补 _subFitRefit 二次收口(机理同主菜单)。
       * 断言 = 上一条同款四边收进视口, 但 arrange 换成首行, 且**等 subTop 收敛后再读盒** ——
       * hover 后立即读会读到主菜单 settle 搬移前的旧位置(红验 12/12 漏报的教训); 旧实现
       * subTop 恒不变故此等待对它即时通过, 判别力全在四边断言上。 */
      test('CTX-sub fit 首行场景: 二次收口后子面板整盒仍收进视口', async ({ page }) => {
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        await clickRow(page, page.locator('.torrent-row').nth(0), { button: 'right' });
        await expect(page.locator('.ctx-menu')).toBeVisible({ timeout: 5_000 });
        await page.locator('.ctx-menu > .ctx-item.has-sub[data-item="sub-more"]').hover();
        const sub = page.locator('.ctx-sub');
        await expect(sub).toBeVisible({ timeout: 3_000 });
        // 等钳位复核链收敛: subTop 跨两帧 rAF 不再变化(有界循环 1+3 帧内必稳, 见 _subFitRefit)
        await expect.poll(async () => {
          const a = await readInst(page, 'vm.subTop');
          await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
          const b = await readInst(page, 'vm.subTop');
          return a === b;
        }, { message: '子面板钳位复核应收敛(subTop 稳定)', timeout: 2_000 }).toBe(true);
        const vp = /** @type {{width: number, height: number}} */ (page.viewportSize());
        const b = /** @type {{x: number, y: number, width: number, height: number}} */ (await sub.boundingBox());
        expect(b, '子面板盒量不到').toBeTruthy();
        expect(Math.round(b.x + b.width),
          `子面板右缘 ${Math.round(b.x + b.width)} 应 ≤ 视口宽 - 8`)
          .toBeLessThanOrEqual(vp.width - 8 + 1);
        expect(Math.round(b.x), `子面板左缘 ${Math.round(b.x)} 应 ≥ 8`)
          .toBeGreaterThanOrEqual(8 - 1);
        expect(Math.round(b.y + b.height),
          `子面板底缘 ${Math.round(b.y + b.height)} 应 ≤ 视口高 - 8 —— 主菜单 settle 搬移锚点后 ` +
          '子面板不跟随, 底缘溢出契约(issue 26-11-13-0443: 末项复制哈希贴下缘被裁)')
          .toBeLessThanOrEqual(vp.height - 8 + 1);
        expect(Math.round(b.y), `子面板顶缘 ${Math.round(b.y)} 应 ≥ 8`)
          .toBeGreaterThanOrEqual(8 - 1);
        await page.keyboard.press('Escape'); // 收尾关菜单
        await expect(page.locator('.ctx-menu')).toHaveCount(0);
      });
    });

    test.describe('W5 off: fail-closed 门控精简组(skip-check off)', () => {
      /* 桩 --skip-check-menu off 起盘, 走真实 /api/webui/flags -> state.flags -> v-if 链。
       * 与旧脚本 off 轮同构: 只验门控, 主路径那些"菜单含跳检项"断言在关态下会假红故整组跳过。
       * 后端 gate 的 403 双态由 pytest 兜底(tests/test_web_auth.py), 这里只管前端渲染面。 */
      requireMode(test, { skipCheck: 'off' });
      installRuntimeErrorGuard(test);

      test('W5 off: flags 取到 skip_check_menu=false(fail-closed)', async ({ page }) => {
        await openApp(page, skin);
        // 必须是**布尔 false**(不是"没取到"的 undefined 形态 —— v-if 对 undefined 也隐藏,
        // 那是端点断链另一档故障, 会被误判成门控生效; 旧注释同款)
        await expect.poll(() => readInst(page, 'vm.flags ? vm.flags.skip_check_menu : null'), {
          message: 'flags.skip_check_menu 应为布尔 false(fail-closed)', timeout: 10_000,
        }).toBe(false);
      });

      test('W5 off: 单选菜单不渲染跳检项(限速仍在)', async ({ page }) => {
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        // 单选: 不选中任何行直接右键
        await clickRow(page, page.locator('.torrent-row').nth(0), { button: 'right' });
        const texts = await openMenuTexts(page);
        expect(texts.some((t) => t.includes('速度限制…')), `单选菜单: ${texts.slice(0, 10).join(' / ')}`).toBe(true);
        expect(texts.some((t) => t.includes('跳过哈希校验…')), '关态单选菜单不得渲染跳检项').toBe(false);
        await page.keyboard.press('Escape');
      });

      test('W5 off: 多选菜单不渲染跳检项(限速/移动/导出照常)', async ({ page }) => {
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        await pickRows(page, 3); // 门控只藏高危项: 多选菜单其余三项必须照常
        await clickRow(page, page.locator('.torrent-row').nth(0), { button: 'right' });
        const texts = await openMenuTexts(page);
        expect(['速度限制…', '设定位置…', '导出 .torrent'].every((k) => texts.some((t) => t.includes(k))),
          `多选菜单: ${texts.slice(0, 11).join(' / ')}`).toBe(true);
        expect(texts.some((t) => t.includes('跳过哈希校验…')), '关态多选菜单不得渲染跳检项').toBe(false);
        await page.keyboard.press('Escape');
      });
    });

    /* 块E: 强制汇报可用性(qB 口径) —— 非活跃种子(暂停/停止·排队·校验中·错误/文件丢失)的
     * 「强制汇报」必须置灰不可用, 活跃种子照常。判据单点 = `decorate.js::reannounceMenuGate`
     * (qB commit `aa189a7` 关闭 issue #12080: isPaused/isChecking/isQueued 时置灰)。
     * 行状态用**真实 DOM 类**选(`.torrent-row` 的 `s-<kind>` 由模板绑定, 桩状态池按 8 循环
     * ⇒ 首屏窗口内恒有 s-paused 与 s-seeding/s-downloading 两种), 不借 vm 造数据;
     * 三层断言 = 置灰类 + **完全禁用**(pointer-events:none 真禁点击 / 无 tooltip / 程序派发也零动作) +
     * **程序派发 click 零 reannounce 请求 / 零 toast**(2026-12-23 修「被禁用的右键仍可点击」: 此前置灰项仍可点击且带
     * 鼠标 tooltip, 点击后弹 error toast; 现改为完全禁用 —— 不挂 :title、ctxRun 短路 gated、零 toast)。 */
    test.describe('块E: 强制汇报可用性(qB 口径)', () => {
      installRuntimeErrorGuard(test);

      /* @fast: 「改前端必跑」门禁(harness.mjs 头部口径)—— 本条是本专题行为层绕行路径的回归断言 */
      test('非活跃种子置灰且零请求 / 活跃种子可用 @fast', async ({ page }) => {
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        const pausedRow = page.locator('.torrent-row.s-paused').first();
        const activeRow = page.locator('.torrent-row.s-seeding, .torrent-row.s-downloading').first();
        expect(await pausedRow.count(), '首屏窗口内应有 s-paused 行(桩状态池含 pausedUP/pausedDL)').toBeGreaterThan(0);
        expect(await activeRow.count(), '首屏窗口内应有活跃行').toBeGreaterThan(0);

        await clickRow(page, pausedRow, { button: 'right' });
        const item = ctxItem(page, '强制重新汇报');
        await expect(item).toBeVisible({ timeout: 5_000 });
        await expect(item, '非活跃种子的强制汇报项应置灰(is-gated)').toHaveClass(/is-gated/);
        /* 完全禁用: pointer-events:none 真禁鼠标点击与悬浮, 不挂 title/data-aq-tip(无 tooltip) */
        expect(await item.evaluate((el) => getComputedStyle(el).pointerEvents), '置灰项应 pointer-events:none')
          .toBe('none');
        expect((await item.getAttribute('data-aq-tip')) || (await item.getAttribute('title')),
          '置灰项不得挂 tooltip(title/data-aq-tip)').toBeNull();
        const { hits, off } = reannounceTap(page);
        // 派发原生 click 绕过 pointer-events:none, 验证 ctxRun 短路(零动作/零 toast)
        await item.dispatchEvent('click');
        await observeWindow(700); // 观察窗: 越过点击 -> 投递的短窗 —— 负条件观察窗, 见 observeWindow 注
        off();
        expect(hits.n, '非活跃种子点击强制汇报不得发出任何 reannounce 请求').toBe(0);
        expect((await readInst(page, "(vm.toasts || []).map((t) => t.kind + '|' + t.title)")) || [],
          '置灰项被点击后不得弹 error toast(完全禁用)').not.toContainEqual(
          expect.stringMatching(/^error\|.*无法强制重新汇报/)
        );

        // 活跃态对照: 同一菜单项不得置灰(判据只在非活跃目标上生效)
        await page.keyboard.press('Escape');
        await expect(page.locator('.ctx-menu')).toHaveCount(0);
        await clickRow(page, activeRow, { button: 'right' });
        const actItem = ctxItem(page, '强制重新汇报');
        await expect(actItem).toBeVisible({ timeout: 5_000 });
        expect(String(await actItem.getAttribute('class')), '活跃种子的强制汇报项不得置灰').not.toMatch(/is-gated/);
        await page.keyboard.press('Escape');
      });

      /* 混选(1 活跃 + 1 非活跃): 菜单按 qB 口径**放行**(oneCanForceReannounce = 任一活跃即可用),
       * 但投递必须收敛为活跃子集 —— 非活跃目标发出去 qB 引擎(libtorrent)只会静默空转, 而我们的
       * tracker 确认层会为它白等 item deadline(最长 600s)后落「未确认」, 把一次干净的成功报成
       * 部分失败(2026-10-10 投递收敛, 机理见 kb.pit show reannounce-inactive-gate-qb-state-kind)。
       * 断言按 **hash** 落(不数请求条数): 选中行可能同属一组而被展开为整组成员, 条数会随分组变,
       * 但"非活跃那个没被投递"这条在任何分组形态下都必须成立。 */
      test('混选放行但只汇报活跃目标 @fast', async ({ page }) => {
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        const pausedRow = page.locator('.torrent-row.s-paused').first();
        const activeRow = page.locator('.torrent-row.s-seeding, .torrent-row.s-downloading').first();
        expect(await pausedRow.count(), '首屏窗口内应有 s-paused 行').toBeGreaterThan(0);
        expect(await activeRow.count(), '首屏窗口内应有活跃行').toBeGreaterThan(0);
        const pausedHash = await pausedRow.getAttribute('data-hash');
        const activeHash = await activeRow.getAttribute('data-hash');
        expect(pausedHash && activeHash && pausedHash !== activeHash, '两个目标必须是不同种子').toBe(true);

        await clickRow(page, pausedRow, { modifiers: ['Control'] });
        await clickRow(page, activeRow, { modifiers: ['Control'] });
        expect(await readInst(page, '(vm.selMembers || []).length'), '混选应选中 2 个种子').toBe(2);

        await clickRow(page, activeRow, { button: 'right' });
        const item = ctxItem(page, '强制重新汇报');
        await expect(item).toBeVisible({ timeout: 5_000 });
        expect(String(await item.getAttribute('class')), '混选含活跃目标 -> 按 qB 口径放行(不得置灰)')
          .not.toMatch(/is-gated/);

        const { hits, off } = reannounceTap(page);
        await item.click();
        // 旧 1200ms 睡等拆两半: 正半「活跃目标已投递」是赌完成 -> expect.poll; 负半「非活跃
        // 目标不得补发」是负条件观察窗(见 observeWindow 注), 窗长与单选置灰用例的 700ms 同口径
        await expect.poll(() => hits.targets, { message: '活跃目标必须被投递', timeout: 8_000 })
          .toContain(activeHash);
        await observeWindow(700);
        off();
        expect(hits.targets, '活跃目标必须被投递').toContain(activeHash);
        expect(hits.targets, '非活跃目标不得被投递(混选时必须收敛掉)').not.toContain(pausedHash);
        await expect.poll(async () => {
          const ts = await readInst(page, "(vm.toasts || []).map((t) => t.title)");
          return (ts || []).some((x) => x.includes('跳过 1 个非活跃'));
        }, { message: '回执应体现被跳过的非活跃目标数(用户要看得懂"选了 2 个为什么只汇报了 1 个")',
          timeout: 8_000 }).toBe(true);
      });

      /* 删除确认框(issue 26-10-17-1703): 删除链是「非活跃禁汇报」专题唯一漏接的入口 ——
       * 六个删除入口(单种子/单组/批量/整集/抽屉/键盘)汇入 _deleteFlow, 默认勾选的「删除前
       * 强制重新汇报」对非活跃种子请求照发 -> 后端第二道闸 warn -> _reannounceAll 不放行 ->
       * 删除被整体中止(须手动取消勾选才能删)。修法两层: 闸门层(全非活跃时 opt-pill 禁用+
       * 取消勾选+title 给原因, 样式层真禁点击)与投递层(reannouncePlan 只投活跃)。
       * 断言按 hash 落(不数条数); 全暂停场景 = 零 reannounce 请求且删除成功;
       * 混选场景 = 只投活跃 + 跳过数在等待态就报 + 删除照常。 */
      test('删除确认框: 全非活跃目标汇报项禁用且删除照常成功 @fast', async ({ page }) => {
        // ok 模式门控: 删除回执 ok 才出「已删除」toast; error 模式下删除回执 error 是本动的预期
        requireMode(test, { cmdResult: ['ok'] });
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        const pausedRow = page.locator('.torrent-row.s-paused').first();
        expect(await pausedRow.count(), '首屏窗口内应有 s-paused 行').toBeGreaterThan(0);
        const pausedHash = await pausedRow.getAttribute('data-hash');

        await clickRow(page, pausedRow, { button: 'right' });
        await ctxItemById(page, 'delete').click();
        await expect(page.locator('.modal')).toBeVisible({ timeout: 5_000 });
        // 删除框改走 .del-* 三段式(计划 26-12-12-1431): 外壳 .del-opt 仍是胶囊本体,
        // 带 .opt-pill 类故 is-gated/on 语义不变; 选项本体是 .del-opt-main, 锁是 .del-lock。
        const pill = page.locator('.del-opts .del-opt').first();
        await expect(pill, '全非活跃目标的汇报项应禁用(is-gated)').toHaveClass(/is-gated/);
        expect(String(await pill.getAttribute('class')), '禁用即取消勾选(不得保持 on)').not.toMatch(/(^|\s)on(\s|$)/);
        await expect(pill, '禁用态应有 aria-disabled(辅助技术可感知)').toHaveAttribute('aria-disabled', 'true');
        /* 模板 @click 短路(第二层保险): aria-disabled 让 Playwright 按 actionability 拒绝真实
         * 点击(禁用语义为真), 故用合成 click 事件验"事件真到了也不切换" —— 与坑档口径相反,
         * 复选框点下去要有确定反馈(菜单项是"置灰仍可点、行为层再拦", 这里两层都拦)。 */
        await pill.locator('.del-opt-main').dispatchEvent('click');
        expect(String(await pill.getAttribute('class')), '禁用项收到点击事件也不得变为 on').not.toMatch(/(^|\s)on(\s|$)/);
        const tip = (await pill.getAttribute('data-aq-tip')) || (await pill.getAttribute('title'));
        expect(tip, '禁用原因应可见(data-aq-tip)').toMatch(/无法强制重新汇报/);

        const { hits, off } = reannounceTap(page);
        const bulk = bulkTap(page);
        await page.locator('.modal-actions .bt.danger-solid').click();
        await expect.poll(() => bulk.hits.n, { message: '删除应发出 bulk 投递', timeout: 8_000 }).toBe(1);
        const posted = JSON.parse(/** @type {string} */ (bulk.hits.body));
        expect(posted.action, '载荷 action=delete').toBe('delete');
        expect(posted.hashes, '删除集合按 hash 落(含目标种子)').toContain(pausedHash);
        off();
        expect(hits.n, '全非活跃目标不得发出任何 reannounce 请求(删除不再被「汇报未确认」中止)').toBe(0);
        await expect.poll(async () => {
          const ts = await readInst(page, "(vm.toasts || []).map((t) => t.kind + '|' + t.title)");
          return (ts || []).some((x) => x.startsWith('ok|已删除'));
        }, { message: '删除应照常成功(toast「已删除」)', timeout: 8_000 }).toBe(true);
      });

      test('删除确认框: 混选放行但只汇报活跃目标(删除照常) @fast', async ({ page }) => {
        requireMode(test, { cmdResult: ['ok'] });
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        const pausedRow = page.locator('.torrent-row.s-paused').first();
        const activeRow = page.locator('.torrent-row.s-seeding, .torrent-row.s-downloading').first();
        expect(await pausedRow.count(), '首屏窗口内应有 s-paused 行').toBeGreaterThan(0);
        expect(await activeRow.count(), '首屏窗口内应有活跃行').toBeGreaterThan(0);
        const pausedHash = await pausedRow.getAttribute('data-hash');
        const activeHash = await activeRow.getAttribute('data-hash');
        expect(pausedHash && activeHash && pausedHash !== activeHash, '两个目标必须是不同种子').toBe(true);

        await clickRow(page, pausedRow, { modifiers: ['Control'] });
        await clickRow(page, activeRow, { modifiers: ['Control'] });
        expect(await readInst(page, '(vm.selMembers || []).length'), '混选应选中 2 个种子').toBe(2);

        await clickRow(page, activeRow, { button: 'right' });
        await ctxItemById(page, 'delete').click();
        await expect(page.locator('.modal')).toBeVisible({ timeout: 5_000 });
        const pill = page.locator('.del-opts .del-opt').first();
        // 混选按 qB 口径放行(任一活跃即可用): 不禁用、保持默认勾选, 只在 pill 上报跳过数(D5)
        expect(String(await pill.getAttribute('class')), '混选含活跃目标 -> 汇报项不得禁用').not.toMatch(/is-gated/);
        await expect(pill, '混选时汇报项保持默认勾选').toHaveClass(/(^|\s)on(\s|$)/);
        await expect(pill, 'pill 应带跳过说明(对话框打开时即可见)').toContainText('非活跃目标将跳过');

        const { hits, off } = reannounceTap(page);
        const bulk = bulkTap(page);
        await page.locator('.modal-actions .bt.danger-solid').click();
        await expect.poll(() => bulk.hits.n, { message: '删除应发出 bulk 投递', timeout: 8_000 }).toBe(1);
        const posted = JSON.parse(/** @type {string} */ (bulk.hits.body));
        expect([...posted.hashes].sort(), '删除集合按 hash 落(混选两个目标都在)')
          .toEqual([activeHash, pausedHash].sort());
        off();
        expect(hits.targets, '活跃目标必须被投递').toContain(activeHash);
        expect(hits.targets, '非活跃目标不得被投递(混选时必须收敛掉)').not.toContain(pausedHash);
        await expect.poll(async () => {
          const ts = await readInst(page, "(vm.toasts || []).map((t) => t.title)");
          return (ts || []).some((x) => x.includes('跳过 1 个非活跃'));
        }, { message: '跳过数应在等待态就报出来(D5)', timeout: 8_000 }).toBe(true);
        await expect.poll(async () => {
          const ts = await readInst(page, "(vm.toasts || []).map((t) => t.kind + '|' + t.title)");
          return (ts || []).some((x) => x.startsWith('ok|已删除'));
        }, { message: '删除应照常成功(toast「已删除」)', timeout: 8_000 }).toBe(true);
      });

      /* 版式回归(用户实测): 提示区预留固定高度, 勾「删除文件」只换文案不撑高窗口。 */
      test('删除确认框: 勾选删文件只换禁用提示不撑高窗口 @fast', async ({ page }) => {
        requireMode(test, { cmdResult: ['ok'] });
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        await page.evaluate(() => {
          const vm = document.querySelector('#app')._vnode.component.proxy;
          const g = vm.decoratedGroups.find((x) => x && !x.virtual && x.members && x.members.length > 1);
          return void vm._deleteFlow({ keys: [], hashes: [g.members[0].hash], title: '删除该种子' });
        });
        await expect(page.locator('.modal')).toBeVisible({ timeout: 5_000 });
        await page.locator('.modal').evaluate((el) => Promise.all(el.getAnimations().map((a) => a.finished.catch(() => undefined))));
        const height = () => page.locator('.modal').evaluate((el) => el.getBoundingClientRect().height);
        const before = await height();
        const ok = page.locator('.modal-actions .bt.danger-solid');
        await page.locator('.del-opts .del-opt').nth(1).locator('.del-opt-main').click();
        await expect(ok).toBeDisabled();
        await expect(ok).toHaveAttribute('data-aq-tip', /整组一起删除.*取消.*删除磁盘文件/);
        expect(Math.abs((await height()) - before), '禁用原因走 tooltip, 勾选前后窗口高度不变').toBeLessThan(1);
      });

      /* 视觉精修回归(用户实测): 锁与主按钮 hover 同底色同高、非危险项 hover 不吃危险色边框、
       * 框内 tooltip 层级高于模态遮罩 —— 三者都是"看着不对但功能没坏"的静默回归面。 */
      test('删除确认框: hover 底色/边框语义与 tooltip 层级 @fast', async ({ page }) => hoverLayerRegression(page, skin));

      /* §3.8 拒单档(e2e 可达性): 桩 --cmd-result reject 只伪造「status=error +
       * code=partial_group」回执, 不跑后端判定。前端必须按 code 分流(拒单文本带用户可控
       * 组名, 文本关键词不可靠), 一句结论 + 一句下一步, 且整批未执行时选择必须留下。 */
      test('删除确认框: 拒单码落整批未执行档且保留选择 @fast', async ({ page }) => {
        requireMode(test, { cmdResult: ['reject'] });
        await openApp(page, skin);
        await tab(page, 'torrents').click();
        await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
        const row = page.locator('.torrent-row.s-seeding, .torrent-row.s-downloading').first();
        expect(await row.count(), '首屏应有活跃行').toBeGreaterThan(0);

        await clickRow(page, row, { modifiers: ['Control'] });
        expect(await readInst(page, '(vm.selMembers || []).length'), '删前应选中 1 个').toBe(1);
        await clickRow(page, row, { button: 'right' });
        await ctxItemById(page, 'delete').click();
        await expect(page.locator('.modal')).toBeVisible({ timeout: 5_000 });
        // 拒单桩对所有命令生效: 取消汇报项, 让唯一投递的 bulk 命令走拒单档
        await page.locator('.del-opts .del-opt').first().locator('.del-opt-main').click();
        await expect(page.locator('.del-opts .del-opt').first()).not.toHaveClass(/(^|\s)on(\s|$)/);
        await page.locator('.modal-actions .bt.danger-solid').click();

        await expect.poll(async () => {
          const ts = await readInst(page, "(vm.toasts || []).map((t) => t.title)");
          return (ts || []).some((x) => x === '删除被拒绝（未执行）');
        }, { message: '拒单码应落「整批未执行」结论句', timeout: 8_000 }).toBe(true);
        const detail = await readInst(page,
          "(vm.toasts || []).filter((t) => t.title === '删除被拒绝（未执行）').map((t) => t.detail)[0] || ''");
        expect(detail, '一句原因 + 一句下一步, 不重复结论').toMatch(/改「整组一起删除」|取消「同时删除磁盘文件」/);
        expect(detail, '后端拒单文案里的旧建议不得与本档出口重复').not.toMatch(/请改选整组后重试/);
        expect(detail, '整批未执行不得说成“未完全成功”').not.toMatch(/未完全成功|部分种子可能仍在列表/);
        expect(await readInst(page, '(vm.selMembers || []).length'), '失败不清空选择').toBe(1);
      });
    });
  });
}

/* 四皮肤同口径补足: console/flux 不在默认 SKINS 矩阵, 样式/几何回归用 SKINS_ALL 补跑。 */
for (const skin of SKINS_ALL.filter((s) => !SKINS.includes(s))) {
  test(`皮肤 ${skin} · 删除确认框 hover 底色/边框语义与 tooltip 层级 @fast`, async ({ page }) => {
    await hoverLayerRegression(page, skin);
  });
}
