// @ts-check
import { expect, test } from '@playwright/test';
import { baseUrl, SKINS } from './harness.mjs';
import { collectRuntimeErrors, installRuntimeErrorGuard } from './lib/errors.mjs';
import { expectNoDeadClass } from './lib/dt-dead-class.mjs';
import { INST } from './lib/vm.mjs';
import { installRouteCleanup } from './lib/route-cleanup.mjs';

/* 收尾竞态兜底(issue 26-11-13-0234): /api/webui/flags 桩回调内 await route.fetch 飞行中撞用例
 * 结束 → "Test ended" 假红; file 级 afterEach 统一卸载(机制与判据见 route-cleanup.mjs)。
 * 接线由静态守阵钉住(tests/test_flaky_timing_guards.py 扫描器 5): 摘掉本调用 pytest 必红。 */
installRouteCleanup(test);

/**
 * 抽屉页签合并(R2 计划 26-10-09-2219 · R3 修订) —— 单开关 / 合并页签 / 双列布局 / 宽度门:
 *   1. 宽视口(≥1920): 正文右键 → 菜单「合并页签」可用且关态无勾 → 点击 → 页签栏收敛为
 *      [常规&内容][Tracker&用户] 两张合并页签, 正文双列(列头 常规/内容, 两列各挂本页签当前所选实现);
 *      再右键 → 勾选态在 → 再点已开启项 → 关闭(再开菜单勾消失), 页签栏回四页签单栏。
 *      2026-11-15 用户报「勾一直是勾选状态」: 关/开/再关三态都钉 .ctx-tick, 且该项零 title
 *      (自绘 .aq-tip z90 恒被 .ctx-menu z100 盖住, 提示已移除)。
 *   2. R3 回归(用户报「选择并排后 tracker/用户标签显示常规/内容且为空」): 合并开启下点
 *      [Tracker&用户] 合并页签 → 列头变 Tracker/用户 且两列有内容(不再渲染旧对列头 + 空列)。
 *   3. 窄视口(<1920): 菜单项置灰(.is-gated), 点击零状态变化(dtToggleMerge 双保险拦截), 四页签原样。
 *   4. 2026-10-10 模板选择迁右键: 合并态右键左列弹常规变体、右列弹内容变体(菜单选项集按命中列),
 *      两列各自选择互不影响。
 *   5. 2026-10-10 用户报「合并后右侧空白右键弹左列模板」回归: 右列(内容)通常短于左列, 其下方
 *      空白格区/列间隙不落在任何 .dt-col 元素上 —— 右键仍须归右列(不得回落当前/左列)。
 *   6. 计划 26-11-12-0344 S4 页签键帽徽标: 五页签 Alt+1..5 常驻键帽; 合并态与键盘 run 同表
 *      KB_MERGE_TAB_REMAP 位次重排(流量 Alt+5 -> Alt+3, 第 4/5 档停用), 开/关两态 + 改绑跟随。
 * 断言口径: 真实手势(右键 click button:'right'), 不借道 vm。
 *
 * !2026-10-14(「移除四内容页签经典 UI」)后口径简化: 四内容页签**只有变体一档**(经典渲染链已删),
 * 正文恒挂在 `[data-dt-host]` 宿主上(挂载态带 `.dt-tpl` 类), 缺省档 = 各页签首个变体
 * (常规 01 / Tracker 04 / 用户 07 / 内容 10); 流量页签反过来只剩经典(无变体宿主)。
 * 列表锚点: 变体桥渲染出的引擎表壳(.group-table + .group-row[data-table="drawer<Variant>"] + cells
 * 渲染器, 拖宽/排序/右键隐藏/列偏好与主视图同源)。
 */

const WIDE = { width: 2560, height: 1200 };
const NARROW = { width: 1280, height: 800 };

const MERGE_ITEM = '.ctx-item:has-text("合并页签")';

/**
 * 抽屉入场过渡跑完的显式化(.drawer-enter-active: transform .2s + opacity .18s) —— 旧 300ms
 * 睡等「赌过渡跑完, 再去点正文/量几何」的 getAnimations 化。过滤 iterations=Infinity 的常驻
 * 动画(pending 徽标脉冲等永不 finished, 不滤会挂死)。
 * @param {import('@playwright/test').Locator} loc
 */
const settleDrawerAnim = (loc) => loc.evaluate((el) => Promise.all(
  el.getAnimations({ subtree: true })
    .filter((a) => a.effect && a.effect.getComputedTiming().iterations !== Infinity)
    .map((a) => a.finished.catch(() => {}))));

async function openTorrentDrawer(page) {
  await page.click('nav.tabs [data-view="torrents"]');
  await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
  await page.dblclick('.torrent-row >> nth=0', { force: true });
  const drawer = page.locator('.drawer-dock > .drawer');
  await expect(drawer).toBeVisible({ timeout: 5_000 });
  return drawer;
}

for (const skin of SKINS) {
  test.describe(`抽屉页签合并 ${skin}`, () => {
    installRuntimeErrorGuard(test);

    test(`宽视口: 合并页签开关 + 双列 + 切对不受污染 @fast (${skin})`, async ({ page }) => {
      collectRuntimeErrors(page);
      await page.setViewportSize(WIDE);
      await page.goto(`${baseUrl()}/${skin}/`, { waitUntil: 'domcontentloaded' });
      await expect(page.locator('#app')).not.toHaveAttribute('v-cloak', { timeout: 15_000 });
      await expect(page.locator('.group-row').first()).toBeVisible({ timeout: 30_000 });
      const drawer = await openTorrentDrawer(page);
      await settleDrawerAnim(drawer); // 旧 300ms 睡等: 抽屉入场过渡(200ms)跑完的显式化

      // 默认四页签(合并关闭): Tracker 单页签在
      // 页签键帽徽标(计划 26-11-12-0344 S4)追加在按钮文本尾: 页签锚定匹配一律带尾随空格(/^Tracker /)
      await expect(drawer.locator('.drawer-tabs button', { hasText: /^Tracker / })).toBeVisible();

      // 开启合并: 右键 → 单开关「合并页签」(门内可点)
      await drawer.locator('.drawer-body').click({ button: 'right' });
      const menu = page.locator('.ctx-menu');
      await expect(menu).toBeVisible();
      const item = menu.locator(MERGE_ITEM);
      await expect(item).not.toHaveClass(/is-gated/);
      // 关态: 勾不得在(2026-11-15 用户报「一直是勾选状态」); 该项不挂 title/自绘 tooltip
      await expect(item.locator('.ctx-tick')).toHaveCount(0);
      expect(await item.evaluate((el) => [el.getAttribute('title'), el.getAttribute('data-aq-tip')]))
        .toEqual([null, null]);
      await item.click();

      // 页签栏收敛为两合并页签(四页签隐去)
      await expect(drawer.locator('.drawer-tabs button', { hasText: '常规&内容' })).toBeVisible();
      await expect(drawer.locator('.drawer-tabs button', { hasText: 'Tracker&用户' })).toBeVisible();
      await expect(drawer.locator('.drawer-tabs button', { hasText: /^Tracker / })).toHaveCount(0);

      // gc 双列: 列头 常规/内容; 两列正文都渲染出来(2026-10-14 起两列**同为变体宿主**, 缺省档 =
      // 各页签首个变体: 常规 01 / 内容 10)
      const split = drawer.locator('.drawer-split');
      await expect(split).toBeVisible({ timeout: 5_000 });
      await expect(split).toHaveAttribute('data-merge', 'gc');
      await expect(split.locator('.dt-col-head', { hasText: '常规' })).toBeVisible();
      await expect(split.locator('.dt-col-head', { hasText: '内容' })).toBeVisible();
      const genCol = split.locator('.dt-col[data-dt-tab="general"]');
      const conCol = split.locator('.dt-col[data-dt-tab="content"]');
      await expect(genCol.locator('.dt-host[data-dt-host="general"]')).toHaveClass(/dt-tpl/, { timeout: 5_000 });
      await expect(genCol.locator('.dt-host[data-dt-host="general"]')).not.toBeEmpty();
      await expect(conCol.locator('.dt-host[data-dt-host="content"]')).toHaveClass(/dt-tpl/, { timeout: 5_000 });
      await expect(conCol.locator('.dt-host[data-dt-host="content"]')).not.toBeEmpty();
      // 桩灌了文件数据: 内容列表格渲染出行(目录聚合行; 缺省变体 10 的表 id = drawerContentV10)
      await expect(conCol.locator('.group-row[data-table="drawerContentV10"]').first()).toBeVisible();

      // R3 回归: 点 [Tracker&用户] 合并页签 → 列组换成 Tracker/用户 且两列有内容(不再空列)
      await drawer.locator('.drawer-tabs button', { hasText: 'Tracker&用户' }).click();
      await expect(split).toHaveAttribute('data-merge', 'tp');
      await expect(split.locator('.dt-col-head', { hasText: 'Tracker' })).toBeVisible();
      await expect(split.locator('.dt-col-head', { hasText: '用户' })).toBeVisible();
      // trackers / peers 两列正文都非空(缺省变体: trackers 04 卡片态 / peers 07 四卡仪表)
      await expect(split.locator('.dt-col[data-dt-tab="trackers"] .dt-host[data-dt-host="trackers"]'))
        .toHaveClass(/dt-tpl/, { timeout: 5_000 });
      await expect(split.locator('.dt-col[data-dt-tab="peers"] .dt-host[data-dt-host="peers"]'))
        .not.toBeEmpty();
      await expect(split).not.toHaveAttribute('data-merge', 'gc');

      // 再右键 → 勾选态在 → 再点已开启项 = 关 → 双列消失, 页签栏回四页签(单栏宿主回归)
      await drawer.locator('.drawer-body').click({ button: 'right' });
      await expect(menu).toBeVisible();
      await expect(menu.locator(MERGE_ITEM).locator('.ctx-tick')).toHaveCount(1);
      await menu.locator(MERGE_ITEM).click();
      await expect(split).toHaveCount(0);
      await expect(drawer.locator('.drawer-tabs button', { hasText: /^Tracker / })).toBeVisible();
      await expect(drawer.locator('.drawer-tabs button', { hasText: 'Tracker&用户' })).toHaveCount(0);

      // 再关后重新开菜单: 勾必须随真实开关态消失(开→关双向)
      // 先钉合并项在场: 无该项时 toHaveCount(0) 恒绿(关合并后单栏 .drawer-body 右键可能命中
      // 桥表 group-head 弹列菜单), 否则这条断言就是安慰剂 —— 2026-11-15 评审补钉
      await drawer.locator('.drawer-body').click({ button: 'right' });
      await expect(menu).toBeVisible();
      await expect(menu.locator(MERGE_ITEM)).toBeVisible();
      await expect(menu.locator(MERGE_ITEM).locator('.ctx-tick')).toHaveCount(0);
    });

    test(`窄视口: 门内置灰可见, 点击零状态变化 @fast (${skin})`, async ({ page }) => {
      collectRuntimeErrors(page);
      await page.setViewportSize(NARROW);
      await page.goto(`${baseUrl()}/${skin}/`, { waitUntil: 'domcontentloaded' });
      await expect(page.locator('#app')).not.toHaveAttribute('v-cloak', { timeout: 15_000 });
      await expect(page.locator('.group-row').first()).toBeVisible({ timeout: 30_000 });
      const drawer = await openTorrentDrawer(page);

      await drawer.locator('.drawer-body').click({ button: 'right' });
      const menu = page.locator('.ctx-menu');
      await expect(menu).toBeVisible();
      const item = menu.locator(MERGE_ITEM);
      await expect(item).toHaveClass(/is-gated/);

      // 置灰项完全禁用 = 零状态变化(菜单保持打开, 不出双列, 页签栏仍四页签)
      // pointer-events:none 真禁鼠标点击; 派发原生 click 绕过后 dtToggleMerge 行为层仍拦一道
      expect(await item.evaluate((el) => getComputedStyle(el).pointerEvents), '置灰项应 pointer-events:none')
        .toBe('none');
      await item.dispatchEvent('click');
      await expect(menu).toBeVisible();
      await expect(drawer.locator('.drawer-split')).toHaveCount(0);
      await expect(drawer.locator('.drawer-tabs button', { hasText: '常规&内容' })).toHaveCount(0);
      await expect(drawer.locator('.drawer-tabs button', { hasText: /^Tracker / })).toBeVisible();
      // 单栏正文不受扰动(缺省变体 01 的正文仍在; 单栏下只有当前页签渲染正文)
      await expect(drawer.locator('.drawer-body .dt-host[data-dt-host="general"]')).not.toBeEmpty();
    });

    test(`门跨越: 窄视口无合并(标志保留) → 拉宽自动恢复 → 缩窗回落 @fast (${skin})`, async ({ page }) => {
      /* W4(计划 26-10-11-2106): 门是**暂态遮蔽** —— 缩窗过门双列回落单栏(drawerMerge 标志
       * 不动), 拉宽自动恢复。合并的两条监听(resize 防抖 150ms 回写 dtWinW + drawerMerge
       * $watch)W4 自 drawer_templates.js 迁 drawer.js, 本用例真手势钉住这条链: 预置
       * drawerMerge=on → 1280 开面板(无双列/页签栏四页签) → 拉宽 2560(双列自动恢复 + 页签栏
       * 收敛 + 第二列数据补给到位) → 缩回 1280(回落单栏) → 再拉宽(直接恢复 = 标志未被门撤销)。 */
      collectRuntimeErrors(page);
      await page.addInitScript(() => localStorage.setItem("autoqb.ui.drawerMerge", JSON.stringify("on")));
      await page.setViewportSize(NARROW);
      await page.goto(`${baseUrl()}/${skin}/`, { waitUntil: 'domcontentloaded' });
      await expect(page.locator('#app')).not.toHaveAttribute('v-cloak', { timeout: 15_000 });
      await expect(page.locator('.group-row').first()).toBeVisible({ timeout: 30_000 });
      const drawer = await openTorrentDrawer(page);

      // 窄视口: 门遮蔽 —— 无双列, 页签栏仍是四页签(合并页签不在)
      const split = drawer.locator('.drawer-split');
      await expect(split).toHaveCount(0);
      await expect(drawer.locator('.drawer-tabs button', { hasText: '常规&内容' })).toHaveCount(0);
      await expect(drawer.locator('.drawer-tabs button', { hasText: /^Tracker / })).toBeVisible();

      // 门只遮蔽不撤标志: 置灰态下勾仍读真实开关(dtMergeOn=on ⇒ 勾在), 不是恒真形态判据
      // (2026-11-15 评审补钉; 右键走页签栏避开单栏变体表的 group-head 列菜单)
      await drawer.locator('.drawer-tabs').click({ button: 'right' });
      const gatedMenu = page.locator('.ctx-menu');
      await expect(gatedMenu.locator(MERGE_ITEM)).toBeVisible();
      await expect(gatedMenu.locator(MERGE_ITEM)).toHaveClass(/is-gated/);
      await expect(gatedMenu.locator(MERGE_ITEM).locator('.ctx-tick')).toHaveCount(1);
      await page.keyboard.press('Escape');
      await expect(gatedMenu).toHaveCount(0, { timeout: 5_000 });

      // 拉宽过门: 双列自动恢复(列组 = gc, 初值常规页); 第二列(内容)数据补给到位(行渲染出来)
      await page.setViewportSize(WIDE);
      await expect(split, '拉宽过门后双列必须自动恢复(门是暂态遮蔽, 标志未被撤销)').toBeVisible({ timeout: 5_000 });
      await expect(split).toHaveAttribute('data-merge', 'gc');
      await expect(split.locator('.dt-col-head', { hasText: '常规' })).toBeVisible();
      await expect(split.locator('.dt-col[data-dt-tab="content"] .group-row[data-table="drawerContentV10"]').first())
        .toBeVisible({ timeout: 5_000 });
      await expect(drawer.locator('.drawer-tabs button', { hasText: '常规&内容' })).toBeVisible();

      // 缩回门外: 双列回落单栏, 四页签回来; 再拉宽直接恢复(标志仍在, 不需重新开合并)
      await page.setViewportSize(NARROW);
      await expect(split).toHaveCount(0);
      await expect(drawer.locator('.drawer-tabs button', { hasText: /^Tracker / })).toBeVisible();
      await page.setViewportSize(WIDE);
      await expect(split, '再拉宽必须直接恢复(门只遮蔽, 不撤销用户的合并意图)').toBeVisible({ timeout: 5_000 });
    });

    test(`合并态快捷键: Alt+1/2 切两合并页签, Alt+4 停用 @fast (${skin})`, async ({ page }) => {
      /* 2026-10-10 用户报「标签合并后没有同步修改快捷键」的回归: 合并成功时 Alt+1..5 按位次重排到
       * 三张可见页签(1=常规&内容 / 2=Tracker&用户 / 3=流量), 4/5 停用。此处真按键验 Alt+1/2 切对、
       * Alt+4 零变化(不借道 vm; 判据读双列 data-merge, 与用户所见一致)。 */
      collectRuntimeErrors(page);
      await page.setViewportSize(WIDE);
      await page.goto(`${baseUrl()}/${skin}/`, { waitUntil: 'domcontentloaded' });
      await expect(page.locator('#app')).not.toHaveAttribute('v-cloak', { timeout: 15_000 });
      await expect(page.locator('.group-row').first()).toBeVisible({ timeout: 30_000 });
      const drawer = await openTorrentDrawer(page);
      await settleDrawerAnim(drawer); // 旧 300ms 睡等: 抽屉入场过渡(200ms)跑完的显式化

      // 开合并: 右键单开关 -> 页签栏收敛, 默认双列 = gc
      await drawer.locator('.drawer-body').click({ button: 'right' });
      await page.locator('.ctx-menu').locator(MERGE_ITEM).click();
      const split = drawer.locator('.drawer-split');
      await expect(split).toHaveAttribute('data-merge', 'gc', { timeout: 5_000 });

      // Alt+2 -> Tracker&用户(tp); Alt+1 -> 回常规&内容(gc); Alt+4 合并态停用 -> 零变化(仍 gc)
      await page.keyboard.press('Alt+Digit2');
      await expect(split, 'Alt+2 必须切到 Tracker&用户 对').toHaveAttribute('data-merge', 'tp', { timeout: 5_000 });
      await page.keyboard.press('Alt+Digit1');
      await expect(split, 'Alt+1 必须切回 常规&内容 对').toHaveAttribute('data-merge', 'gc', { timeout: 5_000 });
      await page.keyboard.press('Alt+Digit4');
      await expect(split, 'Alt+4 合并态停用, 双列不得切换').toHaveAttribute('data-merge', 'gc', { timeout: 5_000 });
    });

    test(`页签键帽徽标: 非合并 Alt+1..5 / 合并态位次重排 + 改绑跟随 @fast (${skin})`, async ({ page }) => {
      /* 计划 26-11-12-0344 S4: 五页签 Alt+1..5 常驻键帽(串走 shortcuts.js kbDrawerTabKbd 单点,
       * 模板零手抄)。合并态徽标与键盘 run 同表 KB_MERGE_TAB_REMAP —— 可见页签徽标随位次变
       * (流量 Alt+5 -> Alt+3), 第 4/5 档(remap null)合并态不显示。断言面 = 两态真实键帽文本
       * (不借道 vm) + 改绑即时跟随(AQB_KEYS.apply 试用稿单点, e2e menus 菜单键帽同范式)。
       * 流量页签受 qbTrafficOn 门控(v-if fail-closed) —— route mock /api/webui/flags 开门
       * (ctx-custom 同款), 否则第五页签不渲染, Alt+5 徽标无从断言。 */
      collectRuntimeErrors(page);
      await page.route('**/api/webui/flags', async (route) => {
        const json = await (await route.fetch()).json();
        return route.fulfill({ json: { ...json, qb_traffic_enabled: true } });
      });
      await page.setViewportSize(WIDE);
      await page.goto(`${baseUrl()}/${skin}/`, { waitUntil: 'domcontentloaded' });
      await expect(page.locator('#app')).not.toHaveAttribute('v-cloak', { timeout: 15_000 });
      await expect(page.locator('.group-row').first()).toBeVisible({ timeout: 30_000 });
      const drawer = await openTorrentDrawer(page);
      await settleDrawerAnim(drawer);
      const menu = page.locator('.ctx-menu');
      const tabKbd = (re) => drawer.locator('.drawer-tabs button', { hasText: re }).locator('.aq-kbd');
      const toggleMerge = async () => {
        /* 右键页签栏(与正文同绑 openDrawerMenu, 不被变体表头覆盖), 点完等菜单离场 */
        await drawer.locator('.drawer-tabs').click({ button: 'right' });
        await expect(menu).toHaveCount(1);
        await menu.locator(MERGE_ITEM).click();
        await expect(menu).toHaveCount(0, { timeout: 5_000 });
      };

      // ---- 非合并态: 四页签 + 流量页签, 徽标 = 注册表五档原样(Alt+1..5, 现算显示串)
      await expect(drawer.locator('.drawer-tabs button')).toHaveCount(5, { timeout: 5_000 });
      await expect(tabKbd(/^常规 /), '非合并常规页签徽标 Alt+1').toHaveText('Alt + 1');
      await expect(tabKbd(/^Tracker /), '非合并 Tracker 页签徽标 Alt+2').toHaveText('Alt + 2');
      await expect(tabKbd(/^用户 /), '非合并用户页签徽标 Alt+3').toHaveText('Alt + 3');
      await expect(tabKbd(/^内容 /), '非合并内容页签徽标 Alt+4').toHaveText('Alt + 4');
      await expect(tabKbd(/^流量 /), '非合并流量页签徽标 Alt+5').toHaveText('Alt + 5');

      // W5 角标(计划 26-11-14-0041 S4): 徽标绝对定位、不进布局流 => 按住反引号显影前后页签
      // 几何不变(页签宽度只由 label 决定, 不因键位在/不在/长短变化)。
      const tabBox = drawer.locator('.drawer-tabs button', { hasText: /^常规 / });
      const w0 = await tabBox.evaluate((el) => el.getBoundingClientRect().width);
      await page.keyboard.down('Backquote');
      await expect(tabKbd(/^常规 /), '反引号显影态键帽可见').toBeVisible();
      const w1 = await tabBox.evaluate((el) => el.getBoundingClientRect().width);
      await page.keyboard.up('Backquote');
      await expect(tabKbd(/^常规 /), '松开反引号键帽隐藏').toBeHidden();
      expect(w1, '显影前后页签宽度不变(W5: 徽标不进布局流)').toBeCloseTo(w0, 1);

      // ---- 开合并: 三张可见页签, 徽标随 KB_MERGE_TAB_REMAP 位次重排(与键盘 run 同表)
      await toggleMerge();
      await expect(drawer.locator('.drawer-tabs button')).toHaveCount(3, { timeout: 5_000 });
      await expect(tabKbd(/常规&内容/), '合并态常规&内容徽标 = 第 1 档').toHaveText('Alt + 1');
      await expect(tabKbd(/Tracker&用户/), '合并态 Tracker&用户徽标 = 第 2 档').toHaveText('Alt + 2');
      await expect(tabKbd(/^流量 /), '合并态流量页签徽标随位次变 Alt+5 -> Alt+3').toHaveText('Alt + 3');

      // ---- 改绑即时跟随: 走产品路径 = 面板「即时试用」单点 _kbApplyOverrides(vm 注入, e2e D4
      // 允许的桩态注入类; 它写 AQB_KEYS 适配器 + kbKeysRev 代次 +1 => 常驻键帽面重渲染重取)。
      // 不能只裸调 AQB_KEYS.apply: 适配器快照非响应式, 抽屉是常驻 DOM 不像右键菜单逐次开层重渲,
      // 不经变更点(面板单点/重载)就不会重渲染 —— 产品改绑必经面板单点, 借道它才是真契约。
      // 合并态流量徽标读的是第 3 档(drawer-tab-peers, peers->traffic 重排), 改绑它流量徽标
      // 即时变(读草稿非模板基准)。
      await page.evaluate(`(() => {
        const vm = ${INST};
        vm && vm._kbApplyOverrides && vm._kbApplyOverrides({ 'drawer-tab-peers': 'KeyZ' });
      })()`);
      await expect(tabKbd(/^流量 /), '改绑第 3 档后合并态流量徽标即时跟随(读草稿, I1)').toHaveText('Z');
      await page.evaluate(`(() => {
        const vm = ${INST};
        vm && vm._kbApplyOverrides && vm._kbApplyOverrides({});  // 收口: 清空试用稿(内存态防串台)
      })()`);
      await expect(tabKbd(/^流量 /), '回滚后徽标复位 Alt+3').toHaveText('Alt + 3');

      // ---- 关合并: 四页签回来, 徽标回落五档原样(位次重排只作用合并态)
      await toggleMerge();
      await expect(drawer.locator('.drawer-tabs button')).toHaveCount(5, { timeout: 5_000 });
      await expect(tabKbd(/^流量 /), '关合并后流量页签徽标回落 Alt+5').toHaveText('Alt + 5');
      await expect(tabKbd(/^内容 /), '关合并后内容页签徽标 Alt+4 恢复').toHaveText('Alt + 4');
    });

    test(`合并态切换: 桥变体列换代不得抛错且内容不丢 @fast (${skin})`, async ({ page }) => {
      /* 2026-10-14 用户报「种子详情模板合并态切换时内容消失」的守阵。
       * 病根: 布局换代(合并开关 / 门跨越)的 patch 顺序 = 「先拆旧分支(旧锚随之离场) → 再挂新分支」,
       * 而父级 v-if 的 dtBridgeOn 是在**拆之前**求值的 —— 那一窗里 <teleport> 被挂到已消失的锚上;
       * Vue 生产版对此**静默不挂子节点**(无警告), 之后卸载该 teleport 时对 null component 解构抛
       * TypeError, 整次 patch 中断 ⇒ 抽屉停在半渲染态(用户所见「内容消失」, 且再开合并也回不去)。
       * 修法: teleport 的目标存在性判据(dtBridgeTargetOn)放进**桥组件自己的渲染拍** —— 与 teleport
       * 的 mount 同拍, 拿到的才是真值。
       * 断言口径(两层, 都不借道 vm):
       *   1. 零运行期错误 —— patch 中断必留 console.error, 是本缺陷最直接的证据(installRuntimeErrorGuard
       *     会在 afterEach 兜底; 这里逐点提前断言, 让失败落在具体步骤上);
       *   2. 内容不丢 —— 关合并后单栏当前页签的桥变体表格行仍在; 再开合并时双列与右列桥表行都回来。 */
      collectRuntimeErrors(page);
      await page.setViewportSize(WIDE);
      await page.goto(`${baseUrl()}/${skin}/`, { waitUntil: 'domcontentloaded' });
      await expect(page.locator('#app')).not.toHaveAttribute('v-cloak', { timeout: 15_000 });
      await expect(page.locator('.group-row').first()).toBeVisible({ timeout: 30_000 });
      const drawer = await openTorrentDrawer(page);
      await settleDrawerAnim(drawer); // 旧 300ms 睡等: 抽屉入场过渡(200ms)跑完的显式化

      const menu = page.locator('.ctx-menu');
      const noErr = (where) => expect(collectRuntimeErrors(page),
        `${where}: 合并态换代不得抛运行期错误(Teleport 目标缺失 ⇒ patch 中断 ⇒ 内容消失)`).toEqual([]);
      /* 2026-10-14(经典渲染链退役后同轮加固):
       * 1. 右键目标用**.dt-col-head**(列标签, 在变体宿主之外)而非列元素本身 —— 列中心在变体态
       *    会命中桥表 `.group-head`(列头 @contextmenu.stop 独占右键)而弹出列菜单, 取不到模板项;
       * 2. 点完菜单项后等菜单**离场**(pop 过渡期间旧菜单仍在 DOM, 与下一次右键的新菜单并存会撞
       *    strict mode violation: 两个 .ctx-menu)。 */
      const settle = () => expect(page.locator('.ctx-menu')).toHaveCount(0, { timeout: 5_000 });
      const pick = async (col, label) => {
        await col.locator('.dt-col-head').click({ button: 'right' });
        await expect(menu).toHaveCount(1);
        await expect(menu).toBeVisible();
        await menu.locator('.ctx-item', { hasText: label }).first().click();
        await settle();
      };
      const toggleMerge = async () => {
        /* 右键目标用页签栏(与正文同绑 openDrawerMenu, 但永不被变体表头覆盖 —— 单栏变体态
         * 点 .drawer-body 中心会命中桥表 group-head 弹列菜单), 取当前页签 menu 即可。 */
        await drawer.locator('.drawer-tabs').click({ button: 'right' });
        await expect(menu).toHaveCount(1);
        await expect(menu).toBeVisible();
        await menu.locator(MERGE_ITEM).click();
        await settle();
      };

      // ---- gc 对: 右列(内容)挂桥变体「树 + 详情」, 桥表行渲染出来
      await toggleMerge();
      const split = drawer.locator('.drawer-split');
      await expect(split).toHaveAttribute('data-merge', 'gc', { timeout: 5_000 });
      await pick(split.locator('.dt-col[data-dt-tab="content"]'), '树 + 详情');
      await expect(split.locator('.dt-col[data-dt-tab="content"] .group-row[data-table="drawerContentV10"]').first())
        .toBeVisible({ timeout: 5_000 });
      await noErr('gc 双列挂桥变体');

      // 关合并: 单栏回落当前页签(常规), 且不得抛错(patch 未中断)
      // 2026-10-14(经典渲染链退役): 单栏常规页不再渲染经典 `.drawer-sec` 分组块(该 CSS 已随
      // 死类清除) —— 改钉缺省变体 01 的根容器 `.dt01-wrap`(同段仍不借道 vm, 断言形态不变)。
      await toggleMerge();
      await expect(split).toHaveCount(0);
      await expect(drawer.locator('.drawer-body .dt-host .dt01-wrap').first()).toBeVisible();
      await noErr('gc 关合并');

      // 再开合并: 双列与右列桥表行都必须回来(内容不丢 = patch 未被打断的可见证据)
      await toggleMerge();
      await expect(split).toHaveAttribute('data-merge', 'gc', { timeout: 5_000 });
      await expect(split.locator('.dt-col[data-dt-tab="content"] .group-row[data-table="drawerContentV10"]').first())
        .toBeVisible({ timeout: 5_000 });
      await noErr('gc 再开合并');

      // ---- tp 对: 两列都挂桥变体(trackers 04 / peers 07)。
      // 关合并后当前页签(trackers)的桥表行必须还在 —— 报障现场: 修前此处行数归零, 单栏只剩外壳。
      await drawer.locator('.drawer-tabs button', { hasText: 'Tracker&用户' }).click();
      const split2 = drawer.locator('.drawer-split');
      await expect(split2).toHaveAttribute('data-merge', 'tp', { timeout: 5_000 });
      await pick(split2.locator('.dt-col[data-dt-tab="trackers"]'), '状态卡片栅格');
      await pick(split2.locator('.dt-col[data-dt-tab="peers"]'), '四卡仪表');
      await expect(split2.locator('.dt-col[data-dt-tab="peers"] .group-row[data-table="drawerPeerV07"]').first())
        .toBeVisible({ timeout: 5_000 });
      await noErr('tp 双列挂桥变体');

      await toggleMerge();
      await expect(split2).toHaveCount(0);
      await expect(drawer.locator('.drawer-body .group-row[data-table="drawerTrackerV04"]').first(),
        '关合并后当前页签(trackers)的桥变体表格行必须仍在(修前: patch 中断 ⇒ 行全丢)')
        .toBeVisible({ timeout: 5_000 });
      await noErr('tp 关合并');

      // 再开合并: 双列与两列桥表行都回来(内容不丢)
      await toggleMerge();
      await expect(split2).toHaveAttribute('data-merge', 'tp', { timeout: 5_000 });
      await expect(split2.locator('.dt-col[data-dt-tab="peers"] .group-row[data-table="drawerPeerV07"]').first())
        .toBeVisible({ timeout: 5_000 });
      await noErr('tp 再开合并');

      // 门跨越(同一 patch 顺序的另一条路径): 缩窗过门回落单栏、拉宽自动恢复, 全程零错且内容在
      await page.setViewportSize(NARROW);
      await expect(split2).toHaveCount(0);
      await expect(drawer.locator('.drawer-body .group-row[data-table="drawerTrackerV04"]').first()).toBeVisible();
      await page.setViewportSize(WIDE);
      await expect(split2).toHaveAttribute('data-merge', 'tp', { timeout: 5_000 });
      await expect(split2.locator('.dt-col[data-dt-tab="peers"] .group-row[data-table="drawerPeerV07"]').first())
        .toBeVisible({ timeout: 5_000 });
      await noErr('门跨越往返');
    });

    test(`宽视口: 右键各列弹各自模板选择(左常规/右内容) @fast (${skin})`, async ({ page }) => {
      /* 2026-10-10 用户动议「模板选择改为右键选择, 在对应的区域弹右键; 合并时左边弹常规的模板选择,
       * 右边弹内容的模板选择」: 头部下拉退役, 右键命中的列决定菜单里的模板选项集(左列=常规变体,
       * 右列=内容变体), 两列选择互不影响(各自页签记忆)。断言口径: 真实手势(右键 click button:'right'),
       * 不借道 vm; 变体挂载态经宿主 .dt-tpl 类(DOM 可见事实)。 */
      collectRuntimeErrors(page);
      await page.setViewportSize(WIDE);
      await page.goto(`${baseUrl()}/${skin}/`, { waitUntil: 'domcontentloaded' });
      await expect(page.locator('#app')).not.toHaveAttribute('v-cloak', { timeout: 15_000 });
      await expect(page.locator('.group-row').first()).toBeVisible({ timeout: 30_000 });
      const drawer = await openTorrentDrawer(page);
      await settleDrawerAnim(drawer); // 旧 300ms 睡等: 抽屉入场过渡(200ms)跑完的显式化
      // 场景锚: 缺省变体宿主已挂载(.dt-tpl) —— expectNoDeadClass 扫全文档, 宿主没挂上时变体
      // 侧的 class 根本不在场, 死类检查会空过(旧 300ms 睡等隐含赌的就是这个挂载)
      await expect(drawer.locator('.dt-host[data-dt-host="general"]'))
        .toHaveClass(/dt-tpl/, { timeout: 5_000 });
      // 死类守阵(坑档 esc-attr-quote-dead-class): 变体(dtHtml 字符串 DOM)态全文档零「类名含引号」
      await expectNoDeadClass(page, '合并前缺省变体态');

      // 开合并 -> gc 双列
      await drawer.locator('.drawer-body').click({ button: 'right' });
      await page.locator('.ctx-menu').locator(MERGE_ITEM).click();
      const split = drawer.locator('.drawer-split');
      await expect(split).toHaveAttribute('data-merge', 'gc', { timeout: 5_000 });

      const menu = page.locator('.ctx-menu');
      const leftCol = split.locator('.dt-col[data-dt-tab="general"]');
      const rightCol = split.locator('.dt-col[data-dt-tab="content"]');
      const leftItem = menu.locator('.ctx-item', { hasText: '英雄行·键值栅格' }); // general 变体 01
      const rightItem = menu.locator('.ctx-item', { hasText: '树表批量' }); // content 变体 11

      // 左列右键 -> 菜单出常规变体, 不出内容变体
      await leftCol.click({ button: 'right' });
      await expect(menu).toBeVisible();
      await expect(leftItem).toBeVisible();
      await expect(menu.locator('.ctx-item', { hasText: '树表批量' })).toHaveCount(0);
      await leftItem.click();
      // 左列换到变体 01(宿主恒在, 挂载态带 .dt-tpl); 右列仍是它自己的缺省档(内容 10), 不受牵连
      await expect(split.locator('[data-dt-host="general"]')).toHaveClass(/dt-tpl/, { timeout: 5_000 });
      await expect(split.locator('[data-dt-host="content"]')).toHaveClass(/dt-tpl/);
      // 死类守阵: 变体 01(dtHtml 字符串 DOM)挂载态全文档零「类名含引号」
      await expectNoDeadClass(page, '常规变体 01 挂载态');

      // 右列右键 -> 菜单出内容变体, 不出常规变体
      await rightCol.click({ button: 'right' });
      await expect(menu).toBeVisible();
      await expect(rightItem).toBeVisible();
      await expect(menu.locator('.ctx-item', { hasText: '英雄行·键值栅格' })).toHaveCount(0);
      await rightItem.click();
      await expect(split.locator('[data-dt-host="content"]')).toHaveClass(/dt-tpl/, { timeout: 5_000 });
      // 死类守阵: 变体 11 挂载态 + 双变体并存态全文档零「类名含引号」
      await expectNoDeadClass(page, '内容变体 11 挂载态');
      // 两列各自记忆(左 01 / 右 11) —— 互不牵连是「按命中列定目标页签」的效果判据
      const store = JSON.parse(await page.evaluate(() => localStorage.getItem('autoqb.ui.drawerTpl') || '{}'));
      expect(store.general, '左列记忆 = 常规变体 01').toBe('01');
      expect(store.content, '右列记忆 = 内容变体 11').toBe('11');

      // 2026-10-10 用户报「右侧空白右键弹左列模板」回归: 右列(内容)短于左列(常规), 右列下方
      // 空白格区不属于任何 .dt-col(align-items:start 不撑高) —— 右键该处仍须归右列(内容页签),
      // 不得回落当前/左列。真实手势点右列底缘 + 40px(钳在正文可视底内), 菜单出内容变体。
      const rightBox = await rightCol.boundingBox();
      const bodyBox = await drawer.locator('.drawer-body').boundingBox();
      const blankY = Math.min(rightBox.y + rightBox.height + 40, bodyBox.y + bodyBox.height - 8);
      await page.mouse.click(rightBox.x + rightBox.width / 2, blankY, { button: 'right' });
      await expect(menu, '右列下方空白右键必须仍弹右列(内容)模板菜单').toBeVisible();
      await expect(rightItem, '右列空白命中须归内容页签, 不得回落左列').toBeVisible();
      await expect(menu.locator('.ctx-item', { hasText: '英雄行·键值栅格' })).toHaveCount(0);
      await page.mouse.click(5, 5); // 收菜单, 不点任何项(避免改动选择)
    });
  });
}
