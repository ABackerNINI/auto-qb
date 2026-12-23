// @ts-check
import { expect, test } from '@playwright/test';
import { SKINS, SKINS_ALL } from './harness.mjs';
import { installRuntimeErrorGuard } from './lib/errors.mjs';
import { bulkTap, clickRow, openApp, tab } from './lib/gestures.mjs';
import { installRouteCleanup } from './lib/route-cleanup.mjs';
import { readInst, withVm } from './lib/vm.mjs';

/**
 * 行右键「标识」子菜单 e2e(计划 26-12-16-0230 §04 S3, 步骤 id: quickmark; 2026-12-23 验收 D14 纳入 category 源)。
 *
 * 静态/node 接线守阵(tests/unit/test_visual_markers_menu.py + test_webui_ctx_menu_registry.py)已证
 * 注册表父项/子项过滤/方向判据/在途重复点 no-op;_本文件只证只有真浏览器才看得见的五件:
 *   1) 右键种子行 -> 「标识」父项在座, 悬停展开子面板: 按映射序列出 tag 源 + category 源两类标识
 *      (序 = 特殊 / 待删 / 在追), id 分别为 vmk-tag:<value> / vmk-cat:<value>;
 *   2) 点击 tag 子项切换 tag: 加方向先 POST /api/tags 建定义再 POST /api/torrents/bulk add_tags;
 *      已带则摘走 remove_tags 且不再建定义; 菜单点后收起;
 *   3) category 单行加→清除: 非 Movies 先 POST /api/categories 再 set_category 设为 Movies;
 *      目标全员已是 Movies 则直接 set_category category:'' 且不再 POST /api/categories;
 *      多选批量同口径(混合分类→设值 / 全员同分类→清除), 且在途重复点 no-op(挂起期间同步双点只发一次建分类 + 一次 set_category);
 *   4) 多选批量同口径: Ctrl+click 两行 -> 混合态(一/零) -> add_tags 两个 hash; 全员已带 -> remove_tags 两个;
 *   5) 在途重复点 no-op: /api/torrents/bulk 挂起期间对同一子项同步双点 -> 只发一次 /api/tags + 一次 bulk;
 *      设置页「WebUI」卡定制面板: 一级行有「标识」且可取消勾选 -> 保存写回 ctx_menu.member.hidden
 *      且 order 留槽 -> 不刷新页面右键菜单当场隐藏; 「恢复默认」保存后回归。
 *
 * 注入纪律(D4): 映射经 GET /api/config 打补丁(不碰 harness 临时 config.yml / 生产 config.yml);
 * 行 tags/category 用 withVm 注入 + 80ms 心跳(真实轮询 2s 会复原, 心跳兜住竞窗); 手势一律真鼠标。
 * 皮肤覆盖: QM_SKINS = prism/atlas/flux(2026-12-23 验收裁定 S3 e2e 补 flux)。
 */

installRouteCleanup(test);

/** S3 快速切换 e2e 皮肤覆盖: 既有 SKINS(prism/atlas) + flux。 */
const QM_SKINS = [...SKINS, 'flux'];

/** 测试映射(与 visual-markers.spec.mjs 同 fixture): 特殊(tag HHan) / 待删(category Movies) / 在追(tag hr-e2e)。 */
const MARKERS = [
  { source: 'tag', value: 'HHan', name: '特殊', color: '2', effect: 'background' },
  { source: 'category', value: 'Movies', name: '待删', color: '1', effect: 'background' },
  { source: 'tag', value: 'hr-e2e', name: '在追', color: '3', effect: 'background' },
];

/** 子面板按映射序列出的两类源标识(含 category 源「待删」)。 */
const WANT_LABELS = ['特殊', '待删', '在追'];

/** 拦截 GET /api/config 打补丁: 注回 web.visual_markers(必需) + web.ctx_menu(可选, 由 getLayout 读)。 */
async function stubConfig(page, getLayout = () => null, markers = MARKERS) {
  await page.route('**/api/config', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const res = await route.fetch();
    const json = await res.json();
    if (json && json.tree && json.tree.config) {
      const web = Object.assign({}, json.tree.config.web, { visual_markers: { markers: markers } });
      const layout = getLayout();
      if (layout) web.ctx_menu = layout;
      json.tree.config.web = web;
    }
    return route.fulfill({ json });
  });
}

/** 种子页首屏 3 条渲染行 hash(前 3 行; 行窗口 ~26 行, 300 种子下恒在窗口内)。 */
async function rowHashes(page) {
  await tab(page, 'torrents').click();
  await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
  const hs = await page.evaluate(() =>
    Array.from(document.querySelectorAll('.torrent-row')).slice(0, 3).map((el) => el.getAttribute('data-hash')));
  expect(hs.length, '种子页首屏渲染行不足 3 行(行窗口/桩数据变了?)').toBe(3);
  return /** @type {string[]} */ (hs);
}

/**
 * 给指定 hash 注入 tags + category + 80ms 心跳(vm.torrents/singles/groups.members 同写,
 * memberByHash 两路都同步)。spec 值可为 tags 数组(只写 tags)或 {tags, category}(两类都写)。
 */
async function installTags(page, spec) {
  await withVm(page, `
    window.__qmSpec = ${JSON.stringify(spec)};
    const apply = () => {
      const spec = window.__qmSpec || {};
      const put = (o) => {
        if (!o || !Object.prototype.hasOwnProperty.call(spec, o.hash)) return;
        const want = spec[o.hash];
        if (Array.isArray(want)) {
          const cur = Array.isArray(o.tags) ? o.tags : [];
          if (cur.length !== want.length || cur.some((v, i) => v !== want[i])) o.tags = want.slice();
          return;
        }
        if (!want || typeof want !== "object") return;
        if (Array.isArray(want.tags)) {
          const cur = Array.isArray(o.tags) ? o.tags : [];
          if (cur.length !== want.tags.length || cur.some((v, i) => v !== want.tags[i])) o.tags = want.tags.slice();
        }
        if (typeof want.category === "string" && o.category !== want.category) o.category = want.category;
      };
      for (const t of (vm.torrents || [])) put(t);
      for (const s of (vm.singles || [])) put(s);
      for (const g of (vm.groups || [])) { for (const m of (g.members || [])) put(m); }
    };
    apply();
    if (window.__qmBeat) clearInterval(window.__qmBeat);
    window.__qmBeat = setInterval(apply, 80);
    return true;
  `);
}

/** 更新心跳规格(随后用 expect.poll 等行 tags/category 真变)。 */
async function setTags(page, spec) {
  await withVm(page, `window.__qmSpec = ${JSON.stringify(spec)};`);
}

/** 读某 hash 在 memberByHash 里的当前 tags(空返回 null)。 */
const readTags = (page, hash) =>
  readInst(page, `(() => { const m = vm.memberByHash ? vm.memberByHash.get(${JSON.stringify(hash)}) : null; return m ? (Array.isArray(m.tags) ? m.tags.slice() : []) : null; })()`);

/** 读某 hash 在 memberByHash 里的当前 category(空返回 null)。 */
const readCategory = (page, hash) =>
  readInst(page, `(() => { const m = vm.memberByHash ? vm.memberByHash.get(${JSON.stringify(hash)}) : null; return m ? (typeof m.category === "string" ? m.category : "") : null; })()`);

/** 右键某行并悬停「标识」父项展开子面板; 返回父/子面板 locator。 */
async function openQuickmark(page, row) {
  await clickRow(page, row, { button: 'right' });
  await expect(page.locator('.ctx-menu')).toBeVisible({ timeout: 5_000 });
  const parent = page.locator('.ctx-menu > .ctx-item.has-sub[data-item="quickmark"]');
  await expect(parent).toBeVisible({ timeout: 5_000 });
  await parent.hover();
  const sub = parent.locator('.ctx-sub');
  await expect(sub).toBeVisible({ timeout: 3_000 });
  return { parent, sub };
}

/** 子面板可见项文案(取 .ctx-text, 避开键帽留白; 分隔线不算项)。 */
const subLabels = (sub) => sub.locator('.ctx-item .ctx-text').allInnerTexts()
  .then((/** @type {string[]} */ arr) => arr.map((t) => t.trim()));

/** POST /api/tags 计数 + body 捕获(创建标签定义链)。 */
function tagCreateTap(page) {
  const hits = { n: 0, bodies: /** @type {any[]} */ ([]) };
  const onReq = (/** @type {import('@playwright/test').Request} */ r) => {
    if (r.method() !== 'POST') return;
    if (!/\/api\/tags(\?|$)/.test(r.url())) return;
    hits.n++;
    try { hits.bodies.push(JSON.parse(r.postData() || '{}')); } catch { hits.bodies.push(null); }
  };
  page.on('request', onReq);
  return { hits, off: () => page.off('request', onReq) };
}

/** POST /api/categories 计数 + body 捕获(category 加方向先建分类定义链)。 */
function categoryCreateTap(page) {
  const hits = { n: 0, bodies: /** @type {any[]} */ ([]) };
  const onReq = (/** @type {import('@playwright/test').Request} */ r) => {
    if (r.method() !== 'POST') return;
    if (!/\/api\/categories(\?|$)/.test(r.url())) return;
    hits.n++;
    try { hits.bodies.push(JSON.parse(r.postData() || '{}')); } catch { hits.bodies.push(null); }
  };
  page.on('request', onReq);
  return { hits, off: () => page.off('request', onReq) };
}

/** 读标识子项 DOM 顺序、几何、图标、色样与三态(纯 DOM 读数; D18/D19/D20 共用)。 */
const readMarkItems = (sub) => sub.locator('.ctx-item.vmk-mark-item').evaluateAll((els) =>
  /** @type {any[]} */ (els).map((el) => {
    const kids = Array.from(el.children).map((c) => String(c.getAttribute('class') || ''));
    const text = el.querySelector('.ctx-text');
    const tail = el.querySelector('.ctx-vmk-tail');
    const sw = el.querySelector('.vmk-swatch');
    const tick = el.querySelector('.ctx-tick');
    const iconUse = el.querySelector('svg.ico use');
    const rect = (/** @type {Element | null} */ x) => (x ? x.getBoundingClientRect() : null);
    const tr = rect(text);
    const tailR = rect(tail);
    const tickR = rect(tick);
    return {
      id: el.getAttribute('data-item'),
      cls: String(el.className),
      kids,
      itemOpacity: getComputedStyle(el).opacity,
      textColor: text ? getComputedStyle(text).color : null,
      textRight: tr ? tr.right : null,
      tailLeft: tailR ? tailR.left : null,
      tailRight: tailR ? tailR.right : null,
      itemRight: el.getBoundingClientRect().right,
      iconUse: iconUse ? iconUse.getAttribute('href') : null,
      swatchBg: sw ? getComputedStyle(sw).backgroundColor : null,
      swatchFill: sw ? sw.style.getPropertyValue('--vmk-fill') : '',
      swatchW: sw ? parseFloat(getComputedStyle(sw).width) : null,
      swatchH: sw ? parseFloat(getComputedStyle(sw).height) : null,
      tickOpacity: tick ? getComputedStyle(tick).opacity : null,
      tickLeft: tickR ? tickR.left : null,
      kbdSlots: el.querySelectorAll('.ctx-kbd-slot').length,
      textOverflow: text ? getComputedStyle(text).textOverflow : null,
      whiteSpace: text ? getComputedStyle(text).whiteSpace : null,
      subWidth: el.closest('.ctx-sub') ? el.closest('.ctx-sub').getBoundingClientRect().width : null,
    };
  }));

test.describe('行右键「标识」子菜单(S3 quickmark)', () => {
  installRuntimeErrorGuard(test);

  for (const skin of QM_SKINS) {
    test(`[${skin}] 子菜单按映射序列出两类源 + 单种子 tag 加/摘方向 + 在途重复点 no-op`, async ({ page }) => {
      await stubConfig(page);
      await openApp(page, skin);
      const hs = await rowHashes(page);
      /** 行 tags 规格(0=加方向目标, 1=重复点目标, 2=占位) */
      const spec = { [hs[0]]: [], [hs[1]]: [], [hs[2]]: [] };
      await installTags(page, spec);
      await expect.poll(() => readTags(page, hs[0])).toEqual([]);
      await expect.poll(() => readTags(page, hs[1])).toEqual([]);

      const bulk = bulkTap(page);
      const creates = tagCreateTap(page);

      /* ---------- 1. 子面板按映射序列出 tag 源 + category 源标识 ---------- */
      const row0 = page.locator(`.torrent-row[data-hash="${hs[0]}"]`);
      let { sub } = await openQuickmark(page, row0);
      expect(await subLabels(sub), '「标识」子面板应按映射序列出 tag 源与 category 源标识').toEqual(WANT_LABELS);
      await expect(sub.locator('.ctx-item[data-item="vmk-tag:HHan"]')).toHaveCount(1);
      await expect(sub.locator('.ctx-item[data-item="vmk-cat:Movies"]')).toHaveCount(1);
      await expect(sub.locator('.ctx-item[data-item="vmk-tag:hr-e2e"]')).toHaveCount(1);

      /* ---------- 2. 未带 -> 加: 先 POST /api/tags 建定义, 再 bulk add_tags; 点后收菜单 ---------- */
      await sub.locator('.ctx-item[data-item="vmk-tag:hr-e2e"]').click();
      await expect.poll(() => bulk.hits.n, { message: '加方向未见 /api/torrents/bulk' }).toBe(1);
      expect(JSON.parse(bulk.hits.body || '{}'), '加方向 bulk 载荷').toEqual({
        action: 'add_tags', keys: [], hashes: [hs[0]], tags: ['hr-e2e'],
      });
      await expect.poll(() => creates.hits.n, { message: '加方向须先 POST /api/tags 建标签定义' }).toBe(1);
      expect(creates.hits.bodies[0], '创建标签定义载荷').toEqual({ tags: ['hr-e2e'] });
      await expect(page.locator('.ctx-menu'), '点击子项后菜单应收起').toHaveCount(0);

      /* ---------- 3. 已带 -> 摘: remove_tags, 且不再 POST /api/tags ---------- */
      spec[hs[0]] = ['hr-e2e'];
      await setTags(page, spec);
      await expect.poll(() => readTags(page, hs[0]), { message: '行 tags 注入未生效' }).toEqual(['hr-e2e']);
      ({ sub } = await openQuickmark(page, row0));
      const bulkN = bulk.hits.n;
      const createN = creates.hits.n;
      await sub.locator('.ctx-item[data-item="vmk-tag:hr-e2e"]').click();
      await expect.poll(() => bulk.hits.n, { message: '摘方向未见 /api/torrents/bulk' }).toBe(bulkN + 1);
      expect(JSON.parse(bulk.hits.body || '{}'), '摘方向 bulk 载荷').toEqual({
        action: 'remove_tags', keys: [], hashes: [hs[0]], tags: ['hr-e2e'],
      });
      await expect(page.locator('.ctx-menu')).toHaveCount(0);
      /* 等摘方向回执收口(busy 闸归零)后再进入重复点用例 */
      await expect.poll(() => readInst(page, 'vm.ctxMarkBusy')).toBe(false);
      expect(creates.hits.n, '摘方向不得再 POST /api/tags 建定义').toBe(createN);

      /* ---------- 4. 在途重复点 no-op: bulk 挂起期间同步双点同一子项 -> 只出一建一打 ---------- */
      /** @type {() => void} */
      let releaseBulk = () => {};
      const gate = new Promise((/** @type {(v?: any) => void} */ r) => { releaseBulk = () => r(null); });
      /** @type {(route: import('@playwright/test').Route) => Promise<any>} */
      const bulkHandler = async (route) => {
        if (route.request().method() !== 'POST') return route.continue();
        await gate;
        return route.continue();
      };
      await page.route('**/api/torrents/bulk', bulkHandler);

      const row1 = page.locator(`.torrent-row[data-hash="${hs[1]}"]`);
      ({ sub } = await openQuickmark(page, row1));
      const b0 = bulk.hits.n;
      const c0 = creates.hits.n;
      await sub.locator('.ctx-item[data-item="vmk-tag:hr-e2e"]').evaluate((/** @type {HTMLElement} */ el) => {
        el.dispatchEvent(new MouseEvent('click', { bubbles: true }));
        el.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      });
      await expect.poll(() => creates.hits.n, { message: '第一发未建标签定义' }).toBe(c0 + 1);
      await expect.poll(() => readInst(page, 'vm.ctxMarkBusy'), { message: 'bulk 挂起期间 busy 闸应在途' }).toBe(true);
      await expect.poll(() => bulk.hits.n, { message: '第一发未投 bulk' }).toBe(b0 + 1);
      expect(creates.hits.n, '同步双点的第二发应被 busy 闸挡下(创建 POST 也只一次)').toBe(c0 + 1);
      /* 载荷只一条(行 1), 第二发未漏出第二份 */
      expect(JSON.parse(bulk.hits.body || '{}').hashes).toEqual([hs[1]]);

      releaseBulk();
      await expect.poll(() => readInst(page, 'vm.ctxMarkBusy'), { message: '回执收口后 busy 闸应归零' }).toBe(false);
      expect(bulk.hits.n, '释放后仍只一条 bulk(重复点 = no-op)').toBe(b0 + 1);
      expect(creates.hits.n, '释放后仍只一条创建 POST(重复点 = no-op)').toBe(c0 + 1);
      await page.unroute('**/api/torrents/bulk', bulkHandler);
      bulk.off();
      creates.off();
    });
  }

  for (const skin of QM_SKINS) {
    test(`[${skin}] category 单行: 「待删」加→清除方向与 /api/categories 先建后设`, async ({ page }) => {
      await stubConfig(page);
      await openApp(page, skin);
      const hs = await rowHashes(page);
      const spec = {
        [hs[0]]: { tags: [], category: '' },
        [hs[1]]: { tags: [], category: '' },
        [hs[2]]: { tags: [], category: '' },
      };
      await installTags(page, spec);
      await expect.poll(() => readCategory(page, hs[0]), { message: '行 category 心跳注入未生效' }).toBe('');

      const bulk = bulkTap(page);
      const creates = tagCreateTap(page);
      const catCreates = categoryCreateTap(page);
      /** @type {string[]} */
      const seq = [];
      const onSeq = (/** @type {import('@playwright/test').Request} */ r) => {
        if (r.method() !== 'POST') return;
        if (/\/api\/categories(\?|$)/.test(r.url())) seq.push('category');
        else if (r.url().includes('/api/torrents/bulk')) seq.push('bulk');
        else if (/\/api\/tags(\?|$)/.test(r.url())) seq.push('tag');
      };
      page.on('request', onSeq);

      const row0 = page.locator(`.torrent-row[data-hash="${hs[0]}"]`);
      let { sub } = await openQuickmark(page, row0);
      expect(await subLabels(sub), '「标识」子面板应按映射序列出 tag/category 两类源').toEqual(WANT_LABELS);
      await expect(sub.locator('.ctx-item[data-item="vmk-cat:Movies"]')).toHaveCount(1);
      await expect(sub.locator('.ctx-item[data-item="vmk-tag:HHan"]')).toHaveCount(1);

      /* ---------- 1. 非 Movies(空) -> 加: 先 POST /api/categories {name:Movies}, 再 bulk set_category Movies ---------- */
      seq.length = 0;
      await sub.locator('.ctx-item[data-item="vmk-cat:Movies"]').click();
      await expect.poll(() => bulk.hits.n, { message: 'category 加方向未见 /api/torrents/bulk' }).toBe(1);
      expect(JSON.parse(bulk.hits.body || '{}'), 'category 加方向 bulk 载荷').toEqual({
        action: 'set_category', keys: [], hashes: [hs[0]], category: 'Movies',
      });
      await expect.poll(() => catCreates.hits.n, { message: 'category 加方向须先 POST /api/categories' }).toBe(1);
      expect(catCreates.hits.bodies[0], '创建分类载荷').toEqual({ name: 'Movies' });
      expect(seq.slice(0, 2), 'category 加方向必须先 POST /api/categories 再投 bulk').toEqual(['category', 'bulk']);
      await expect(page.locator('.ctx-menu'), '点击 category 子项后菜单应收起').toHaveCount(0);
      await expect.poll(() => readInst(page, 'vm.ctxMarkBusy')).toBe(false);
      expect(creates.hits.n, 'category 切换不得 POST /api/tags').toBe(0);

      /* ---------- 2. 全员已是 Movies -> 清除: set_category category:'' 且不再 POST /api/categories ---------- */
      spec[hs[0]] = { tags: [], category: 'Movies' };
      await setTags(page, spec);
      await expect.poll(() => readCategory(page, hs[0]), { message: '行 category=Movies 注入未生效' }).toBe('Movies');
      ({ sub } = await openQuickmark(page, row0));
      const catN = catCreates.hits.n;
      const bulkN = bulk.hits.n;
      await sub.locator('.ctx-item[data-item="vmk-cat:Movies"]').click();
      await expect.poll(() => bulk.hits.n, { message: 'category 清除方向未见 /api/torrents/bulk' }).toBe(bulkN + 1);
      const body2 = JSON.parse(bulk.hits.body || '{}');
      expect(body2, '全员同分类应走清除方向(category 空串)').toEqual({
        action: 'set_category', keys: [], hashes: [hs[0]], category: '',
      });
      await expect.poll(() => readInst(page, 'vm.ctxMarkBusy')).toBe(false);
      expect(catCreates.hits.n, '清除方向不得再 POST /api/categories').toBe(catN);
      expect(creates.hits.n, 'category 清除不得 POST /api/tags').toBe(0);
      await expect(page.locator('.ctx-menu')).toHaveCount(0);

      page.off('request', onSeq);
      bulk.off();
      creates.off();
      catCreates.off();
    });
  }

  for (const skin of QM_SKINS) {
    test(`[${skin}] category 多选批量与在途重复点: 混合设值 / 全员同分类清除 / 同步双点只一建一设`, async ({ page }) => {
      await stubConfig(page);
      await openApp(page, skin);
      const hs = await rowHashes(page);
      const spec = {
        [hs[0]]: { tags: [], category: 'Movies' },
        [hs[1]]: { tags: [], category: '' },
        [hs[2]]: { tags: [], category: '' },
      };
      await installTags(page, spec);
      await expect.poll(() => readCategory(page, hs[0]), { message: '行0 category=Movies 注入未生效' }).toBe('Movies');
      await expect.poll(() => readCategory(page, hs[1]), { message: '行1 category 空注入未生效' }).toBe('');

      const bulk = bulkTap(page);
      const creates = tagCreateTap(page);
      const catCreates = categoryCreateTap(page);
      const row0 = page.locator(`.torrent-row[data-hash="${hs[0]}"]`);
      const row1 = page.locator(`.torrent-row[data-hash="${hs[1]}"]`);
      await clickRow(page, row0, { modifiers: ['Control'] });
      await clickRow(page, row1, { modifiers: ['Control'] });
      const picked = await readInst(page, 'vm.selMembers.slice()');
      expect(picked, 'Ctrl+click 两行后 selMembers').toHaveLength(2);
      expect(new Set(picked), '选中集合应含两行 hash').toEqual(new Set([hs[0], hs[1]]));

      /* ---------- 1. 多选混合分类(行0 Movies / 行1 空) -> 设值 Movies: 先 POST /api/categories 再 bulk set_category ---------- */
      let { sub } = await openQuickmark(page, row0);
      expect(await page.locator('.ctx-menu[data-kind]').first().getAttribute('data-kind'), '多选右键应落 multi 支').toBe('multi');
      expect(await subLabels(sub)).toEqual(WANT_LABELS);
      await sub.locator('.ctx-item[data-item="vmk-cat:Movies"]').click();
      await expect.poll(() => bulk.hits.n, { message: '多选 category 混合方向未见 bulk' }).toBe(1);
      const body1 = JSON.parse(bulk.hits.body || '{}');
      expect(body1.action, '混合分类应走 set_category 设值').toBe('set_category');
      expect(body1.category, '设值方向 category 应为 Movies').toBe('Movies');
      expect(body1.keys).toEqual([]);
      expect(body1.hashes, '批量目标应为选中两行 hash').toHaveLength(2);
      expect(new Set(body1.hashes)).toEqual(new Set([hs[0], hs[1]]));
      await expect.poll(() => catCreates.hits.n, { message: '多选 category 设值须先 POST /api/categories' }).toBe(1);
      expect(catCreates.hits.bodies[0], '创建分类载荷').toEqual({ name: 'Movies' });
      await expect(page.locator('.ctx-menu'), '点击后菜单应收起').toHaveCount(0);
      await expect.poll(() => readInst(page, 'vm.ctxMarkBusy')).toBe(false);
      expect(creates.hits.n, 'category 切换不得 POST /api/tags').toBe(0);

      /* ---------- 2. 在途重复点 no-op: bulk 挂起期间同步双点 -> 只一次 POST /api/categories + 一次 set_category ---------- */
      spec[hs[0]] = { tags: [], category: 'Movies' };
      spec[hs[1]] = { tags: [], category: '' };
      await setTags(page, spec);
      await expect.poll(() => readCategory(page, hs[1]), { message: '混合态 category 心跳注入未保持' }).toBe('');
      /** @type {() => void} */
      let releaseBulk = () => {};
      const gate = new Promise((/** @type {(v?: any) => void} */ r) => { releaseBulk = () => r(null); });
      /** @type {(route: import('@playwright/test').Route) => Promise<any>} */
      const bulkHandler = async (route) => {
        if (route.request().method() !== 'POST') return route.continue();
        await gate;
        return route.continue();
      };
      await page.route('**/api/torrents/bulk', bulkHandler);
      ({ sub } = await openQuickmark(page, row0));
      expect(await page.locator('.ctx-menu[data-kind]').first().getAttribute('data-kind'), '选中集合保持 multi').toBe('multi');
      const b0 = bulk.hits.n;
      const c0 = catCreates.hits.n;
      await sub.locator('.ctx-item[data-item="vmk-cat:Movies"]').evaluate((/** @type {HTMLElement} */ el) => {
        el.dispatchEvent(new MouseEvent('click', { bubbles: true }));
        el.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      });
      await expect.poll(() => catCreates.hits.n, { message: '第一发未 POST /api/categories' }).toBe(c0 + 1);
      await expect.poll(() => readInst(page, 'vm.ctxMarkBusy'), { message: 'bulk 挂起期间 busy 闸应在途' }).toBe(true);
      await expect.poll(() => bulk.hits.n, { message: '第一发未投 bulk' }).toBe(b0 + 1);
      expect(catCreates.hits.n, '同步双点的第二发应被 busy 闸挡下(category POST 也只一次)').toBe(c0 + 1);
      const dupBody = JSON.parse(bulk.hits.body || '{}');
      expect(dupBody.action).toBe('set_category');
      expect(dupBody.category).toBe('Movies');
      expect(dupBody.keys).toEqual([]);
      expect(new Set(dupBody.hashes)).toEqual(new Set([hs[0], hs[1]]));
      releaseBulk();
      await expect.poll(() => readInst(page, 'vm.ctxMarkBusy'), { message: '回执收口后 busy 闸应归零' }).toBe(false);
      expect(bulk.hits.n, '释放后仍只一条 bulk(重复点 = no-op)').toBe(b0 + 1);
      expect(catCreates.hits.n, '释放后仍只一条创建 POST(重复点 = no-op)').toBe(c0 + 1);
      await expect(page.locator('.ctx-menu'), '重复点后菜单应保持收起').toHaveCount(0);
      await page.unroute('**/api/torrents/bulk', bulkHandler);

      /* ---------- 3. 全员同分类 Movies -> 清除: set_category category:'' 且不再 POST /api/categories ---------- */
      spec[hs[0]] = { tags: [], category: 'Movies' };
      spec[hs[1]] = { tags: [], category: 'Movies' };
      await setTags(page, spec);
      await expect.poll(() => readCategory(page, hs[1]), { message: '行1 category=Movies 注入未生效' }).toBe('Movies');
      ({ sub } = await openQuickmark(page, row0));
      expect(await page.locator('.ctx-menu[data-kind]').first().getAttribute('data-kind'), '选中集合保持 multi').toBe('multi');
      const b1 = bulk.hits.n;
      const c1 = catCreates.hits.n;
      await sub.locator('.ctx-item[data-item="vmk-cat:Movies"]').click();
      await expect.poll(() => bulk.hits.n, { message: '多选 category 清除方向未见 bulk' }).toBe(b1 + 1);
      const body2 = JSON.parse(bulk.hits.body || '{}');
      expect(body2.action, '全员同分类应走 set_category 清除').toBe('set_category');
      expect(body2.category, '清除方向 category 应为空串').toBe('');
      expect(body2.keys).toEqual([]);
      expect(body2.hashes).toHaveLength(2);
      expect(new Set(body2.hashes)).toEqual(new Set([hs[0], hs[1]]));
      await expect.poll(() => readInst(page, 'vm.ctxMarkBusy')).toBe(false);
      expect(catCreates.hits.n, '清除方向不得 POST /api/categories').toBe(c1);
      expect(creates.hits.n, 'category 批量不得 POST /api/tags').toBe(0);
      await expect(page.locator('.ctx-menu'), '点击清除后菜单应收起').toHaveCount(0);

      await page.keyboard.press('Escape');
      bulk.off();
      creates.off();
      catCreates.off();
    });
  }

  for (const skin of QM_SKINS) {
    test(`[${skin}] 多选批量: 「标识」对选中集合切换 tag(混合态加 / 全员已带摘)`, async ({ page }) => {
      await stubConfig(page);
      await openApp(page, skin);
      const hs = await rowHashes(page);
      /* 混合态: 行 0 已带 HHan, 行 1 未带 -> 点「特殊」应 add_tags 到两个 hash(已带的成员集合语义 no-op) */
      const spec = { [hs[0]]: ['HHan'], [hs[1]]: [], [hs[2]]: [] };
      await installTags(page, spec);
      await expect.poll(() => readTags(page, hs[0])).toEqual(['HHan']);
      await expect.poll(() => readTags(page, hs[1])).toEqual([]);

      const bulk = bulkTap(page);
      const creates = tagCreateTap(page);
      const row0 = page.locator(`.torrent-row[data-hash="${hs[0]}"]`);
      const row1 = page.locator(`.torrent-row[data-hash="${hs[1]}"]`);
      await clickRow(page, row0, { modifiers: ['Control'] });
      await clickRow(page, row1, { modifiers: ['Control'] });
      const picked = await readInst(page, 'vm.selMembers.slice()');
      expect(picked, 'Ctrl+click 两行后 selMembers').toHaveLength(2);
      expect(new Set(picked)).toEqual(new Set([hs[0], hs[1]]));

      let { sub } = await openQuickmark(page, row0);
      const scope = await page.locator('.ctx-menu[data-kind]').first().getAttribute('data-kind');
      expect(scope, '多选右键应落 multi 支').toBe('multi');
      await sub.locator('.ctx-item[data-item="vmk-tag:HHan"]').click();
      await expect.poll(() => bulk.hits.n, { message: '多选批量未见 bulk' }).toBe(1);
      const body1 = JSON.parse(bulk.hits.body || '{}');
      expect(body1.action, '混合态(有一行未带)应走加方向').toBe('add_tags');
      expect(body1.tags).toEqual(['HHan']);
      expect(body1.keys).toEqual([]);
      expect(body1.hashes).toHaveLength(2);
      expect(new Set(body1.hashes), '批量目标 = 选中两行 hash').toEqual(new Set([hs[0], hs[1]]));
      await expect.poll(() => creates.hits.n, '加方向先建标签定义').toBe(1);
      await expect(page.locator('.ctx-menu')).toHaveCount(0);
      await expect.poll(() => readInst(page, 'vm.ctxMarkBusy')).toBe(false);

      /* 全员已带 -> 再点「特殊」应 remove_tags 两个 hash */
      spec[hs[0]] = ['HHan'];
      spec[hs[1]] = ['HHan'];
      await setTags(page, spec);
      await expect.poll(() => readTags(page, hs[1])).toEqual(['HHan']);
      ({ sub } = await openQuickmark(page, row0));
      expect(await page.locator('.ctx-menu[data-kind]').first().getAttribute('data-kind'), '选中集合保持 multi').toBe('multi');
      await sub.locator('.ctx-item[data-item="vmk-tag:HHan"]').click();
      await expect.poll(() => bulk.hits.n, { message: '全员已带摘方向未见 bulk' }).toBe(2);
      const body2 = JSON.parse(bulk.hits.body || '{}');
      expect(body2.action, '全员已带应走摘方向').toBe('remove_tags');
      expect(body2.tags).toEqual(['HHan']);
      expect(body2.keys).toEqual([]);
      expect(body2.hashes).toHaveLength(2);
      expect(new Set(body2.hashes)).toEqual(new Set([hs[0], hs[1]]));
      expect(creates.hits.n, '摘方向不得再建标签定义').toBe(1);
      await page.keyboard.press('Escape');
      bulk.off();
      creates.off();
    });
  }

  for (const skin of QM_SKINS) {
    test(`[${skin}] 单组: 「标识」按组 key 批量切换整组成员 tag`, async ({ page }) => {
      await stubConfig(page);
      await openApp(page, skin);
      /* 默认落点 = 组页(viewMode 初值 groups): 取首屏首条真实组行的 key + 成员 hash */
      await expect(page.locator('.group-row[data-table="group"]').first()).toBeVisible({ timeout: 15_000 });
      const info = /** @type {{key: string, hashes: string[]} | null} */ (await readInst(page, `(() => {
        const el = document.querySelector('.group-row[data-table="group"]');
        const k = el ? el.getAttribute('data-key') : '';
        const g = (vm.groups || []).find((x) => x.key === k);
        return k && g && !g.virtual ? { key: k, hashes: (g.members || []).map((m) => m.hash) } : null;
      })()`));
      expect(info && info.hashes.length, '组页首屏首行应是真实多成员组(非虚拟行)').toBeGreaterThan(0);
      const gkey = info.key;
      const ghashes = info.hashes;
      const spec = {};
      for (const h of ghashes) spec[h] = [];
      await installTags(page, spec);
      await expect.poll(() => readTags(page, ghashes[0])).toEqual([]);

      const bulk = bulkTap(page);
      const creates = tagCreateTap(page);
      const gRow = page.locator('.group-row[data-table="group"]').first();
      await clickRow(page, gRow, { button: 'right' });
      await expect(page.locator('.ctx-menu')).toBeVisible({ timeout: 5_000 });
      expect(await page.locator('.ctx-menu[data-kind]').first().getAttribute('data-kind'), '单组右键应落 group 支').toBe('group');
      const parent = page.locator('.ctx-menu > .ctx-item.has-sub[data-item="quickmark"]');
      await expect(parent).toBeVisible();
      await parent.hover();
      let sub = parent.locator('.ctx-sub');
      await expect(sub).toBeVisible({ timeout: 3_000 });
      expect(await subLabels(sub)).toEqual(WANT_LABELS);

      /* 未带 -> 加: 目标 = 组 key(与 group 支 act() 的 keys 口径同源, _ctxScope 单点) */
      await sub.locator('.ctx-item[data-item="vmk-tag:HHan"]').click();
      await expect.poll(() => bulk.hits.n, { message: '单组加方向未见 bulk' }).toBe(1);
      expect(JSON.parse(bulk.hits.body || '{}'), '单组加方向 bulk 载荷').toEqual({
        action: 'add_tags', keys: [gkey], hashes: [], tags: ['HHan'],
      });
      await expect.poll(() => creates.hits.n).toBe(1);
      await expect(page.locator('.ctx-menu')).toHaveCount(0);
      await expect.poll(() => readInst(page, 'vm.ctxMarkBusy')).toBe(false);

      /* 全员已带 -> 摘(closure 成员 tags 决定方向) */
      for (const h of ghashes) spec[h] = ['HHan'];
      await setTags(page, spec);
      await expect.poll(() => readTags(page, ghashes[ghashes.length - 1])).toEqual(['HHan']);
      await clickRow(page, gRow, { button: 'right' });
      await expect(page.locator('.ctx-menu')).toBeVisible({ timeout: 5_000 });
      await parent.hover();
      sub = parent.locator('.ctx-sub');
      await expect(sub).toBeVisible({ timeout: 3_000 });
      await sub.locator('.ctx-item[data-item="vmk-tag:HHan"]').click();
      await expect.poll(() => bulk.hits.n, { message: '单组摘方向未见 bulk' }).toBe(2);
      expect(JSON.parse(bulk.hits.body || '{}'), '单组摘方向 bulk 载荷').toEqual({
        action: 'remove_tags', keys: [gkey], hashes: [], tags: ['HHan'],
      });
      expect(creates.hits.n, '单组摘方向不得再建标签定义').toBe(1);
      await page.keyboard.press('Escape');
      bulk.off();
      creates.off();
    });
  }

  for (const skin of QM_SKINS) {
    test(`[${skin}] 定制面板: 「标识」行可见可显隐 + 保存热应用 + 恢复默认`, async ({ page }) => {
      /** @type {any} */
      let layout = null;
      /** @type {any} */
      let saved = null;
      await page.route('**/api/webui/flags', (route) => route.fulfill({
        json: { skip_check_menu: true, qb_traffic_enabled: true, ctx_menu: layout },
      }));
      await page.route('**/api/config', async (route) => {
        if (route.request().method() !== 'GET') {
          if (route.request().method() !== 'PUT') return route.continue();
          saved = route.request().postDataJSON();
          layout = (saved && saved.tree && saved.tree.config && saved.tree.config.web && saved.tree.config.web.ctx_menu) || null;
          return route.fulfill({ json: { changes: ['web.ctx_menu', 'web.visual_markers'], restart_required: [] } });
        }
        const res = await route.fetch();
        const json = await res.json();
        if (json && json.tree && json.tree.config) {
          const web = Object.assign({}, json.tree.config.web, { visual_markers: { markers: MARKERS } });
          if (layout) web.ctx_menu = layout;
          json.tree.config.web = web;
        }
        return route.fulfill({ json });
      });

      await openApp(page, skin);
      const hs = await rowHashes(page);
      const row = page.locator(`.torrent-row[data-hash="${hs[0]}"]`);
      await installTags(page, { [hs[0]]: [] });

      /* 1. 隐藏前: 右键「标识」在座, 子面板按映射序列出两类源标识 */
      let { sub } = await openQuickmark(page, row);
      expect(await subLabels(sub)).toEqual(WANT_LABELS);
      await page.keyboard.press('Escape');

      /* 2. 进设置 -> 「WebUI」卡 -> 展开定制块: 一级区有「标识」行(可见, 默认勾选) */
      await page.locator('nav.tabs-right button').first().click();
      await expect(page.locator('.hb-grid .hb-card').first()).toBeVisible({ timeout: 20_000 });
      await page.locator('.hb-card', { hasText: '右键菜单布局定制' }).first().click();
      const blk = page.locator('.ctx-custom');
      await expect(blk).toBeVisible({ timeout: 10_000 });
      await blk.getByRole('button', { name: '展开', exact: true }).click();
      const secTop = blk.locator('.ctx-custom-sec').nth(0);
      const qrow = secTop.locator('.ctx-custom-row', { hasText: '标识' });
      await expect(qrow, '定制面板一级区应有「标识」行').toHaveCount(1);
      await expect(qrow).toBeVisible();
      const qchk = qrow.locator('.ctx-custom-chk input');
      await expect(qchk).toBeChecked();

      /* 3. 取消勾选 -> 保存: 写回 ctx_menu.member.hidden 含 quickmark, order 保留槽位 */
      await qchk.uncheck();
      const actbar = page.locator('.hb-actbar');
      await expect(actbar).toContainText('有改动还没保存');
      await actbar.locator('.hb-btn.primary').click();
      await expect.poll(() => saved, { message: 'PUT /api/config 未发出', timeout: 15_000 }).not.toBeNull();
      const member = saved.tree.config.web.ctx_menu.member;
      expect(member.hidden, '隐藏项没写进布局').toContain('quickmark');
      expect(member.order, '隐藏必须保留槽位(勾回来要归位)').toContain('quickmark');
      expect(saved.tree.config.web.visual_markers.markers, '保存布局不得改坏视觉标识映射').toEqual(MARKERS);

      /* 4. 不刷新页面, 右键菜单当场隐藏「标识」; 相邻项还在 */
      await tab(page, 'torrents').click();
      await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
      await clickRow(page, row, { button: 'right' });
      await expect(page.locator('.ctx-menu')).toBeVisible({ timeout: 5_000 });
      await expect(page.locator('.ctx-menu > .ctx-item.has-sub[data-item="quickmark"]'), '保存后「标识」应热隐藏').toHaveCount(0);
      await expect(page.locator('.ctx-menu > .ctx-item[data-item="meta"]'), '隐藏「标识」不得带走「标签/分类…」').toHaveCount(1);
      await page.keyboard.press('Escape');

      /* 5. 「恢复默认」-> 保存: 回写不再含 quickmark in hidden; 右键「标识」回归 */
      await page.locator('nav.tabs-right button').first().click();
      if (!(await blk.isVisible().catch(() => false))) {
        await expect(page.locator('.hb-grid .hb-card').first()).toBeVisible({ timeout: 20_000 });
        await page.locator('.hb-card', { hasText: '右键菜单布局定制' }).first().click();
      }
      await expect(blk).toBeVisible({ timeout: 10_000 });
      const expandBtn = blk.getByRole('button', { name: '展开', exact: true });
      if (await expandBtn.isVisible().catch(() => false)) await expandBtn.click();
      saved = null;
      await blk.getByRole('button', { name: '恢复默认' }).click();
      await expect(page.locator('.modal')).toHaveCount(0);
      await expect(actbar).toContainText('有改动还没保存');
      await actbar.locator('.hb-btn.primary').click();
      await expect.poll(() => saved, { message: '恢复默认后 PUT /api/config 未发出', timeout: 15_000 }).not.toBeNull();
      const resetMember = saved.tree.config.web.ctx_menu.member;
      expect(resetMember.hidden || [], '恢复默认后 hidden 不应再含 quickmark').not.toContain('quickmark');
      expect(resetMember.order, '恢复默认后「标识」槽位仍在').toContain('quickmark');

      await tab(page, 'torrents').click();
      await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
      ({ sub } = await openQuickmark(page, row));
      expect(await subLabels(sub), '恢复默认后子面板照旧按映射序列出两类源标识').toEqual(WANT_LABELS);
      await page.keyboard.press('Escape');
    });
  }
});

/* ============================================================================
 * D18/D19 精修验收: 色样同管线、项内顺序右对齐、三态实勾/半透明勾/留空、
 * 打开现算 + 回执刷新、在途 ctxMarkBusy 灰态、极长标识名自然撑开不截断。
 * ========================================================================== */
test.describe('行右键「标识」子菜单 · 色样与三态(D18/D19)', () => {
  installRuntimeErrorGuard(test);

  for (const skin of QM_SKINS) {
    test(`[${skin}] D18 色样取 --vmk-fill 同管线 · 图标→名称→色样+勾右对齐 · 不占快捷键槽`, async ({ page }) => {
      await stubConfig(page);
      await openApp(page, skin);
      const hs = await rowHashes(page);
      await installTags(page, { [hs[0]]: { tags: ['hr-e2e'], category: '' }, [hs[1]]: {}, [hs[2]]: {} });
      await expect.poll(() => readTags(page, hs[0])).toEqual(['hr-e2e']);
      const row0 = page.locator(`.torrent-row[data-hash="${hs[0]}"]`);
      await expect(row0).toHaveClass(/vmk-on/);

      const { sub } = await openQuickmark(page, row0);
      await expect(sub.locator('.ctx-kbd-slot'), 'D17 标识子菜单不占 88px 快捷键槽').toHaveCount(0);
      const items = await readMarkItems(sub);
      expect(items.map((i) => i.id)).toEqual(['vmk-tag:HHan', 'vmk-cat:Movies', 'vmk-tag:hr-e2e']);
      for (const it of items) {
        expect(it.kbdSlots, `${it.id} 不得含快捷键槽`).toBe(0);
        expect(it.kids.length, `${it.id} 顺序: 图标→名称→色样+勾尾`).toBe(3);
        expect(it.kids[0]).toContain('ico');
        expect(it.kids[1]).toBe('ctx-text');
        expect(it.kids[2]).toBe('ctx-vmk-tail');
        expect(Math.abs(it.tailRight - it.itemRight), `${it.id} 色样尾应右侧对齐`).toBeLessThanOrEqual(10);
        expect(it.textRight, `${it.id} 名称在色样尾之前`).toBeLessThanOrEqual(it.tailLeft);
        expect(it.swatchH, `${it.id} 迷你色块高 12px`).toBe(12);
        expect(it.swatchW, `${it.id} 迷你色块宽 28px`).toBe(28);
      }
      expect(items.map((i) => i.swatchFill), '色样表达式逐槽取自 vmkFillExpr').toEqual([
        'color-mix(in srgb, var(--vmk-slot-2) var(--vmk-tint-w), var(--bg))',
        'color-mix(in srgb, var(--vmk-slot-1) var(--vmk-tint-w), var(--bg))',
        'color-mix(in srgb, var(--vmk-slot-3) var(--vmk-tint-w), var(--bg))',
      ]);
      /* 与打标行底色同管线: 行 --vmk-fill 与「在追」色样逐字相等, 且 CSS 现算色一致 */
      const rowFill = await row0.evaluate((el) => el.style.getPropertyValue('--vmk-fill'));
      expect(items[2].swatchFill, '色样与打标行底色同表达式').toBe(rowFill);
      const resolved = await page.evaluate((expr) => {
        const probe = document.createElement('span');
        probe.style.cssText = 'position:fixed;left:-9999px;top:0;width:4px;height:4px;background:' + expr;
        document.body.appendChild(probe);
        const bg = getComputedStyle(probe).backgroundColor;
        probe.remove();
        return bg;
      }, rowFill);
      expect(items[2].swatchBg, '色样现算色须等于 --vmk-fill 解析色(不被设置页 .vmk-swatch 形覆盖)').toBe(resolved);
      expect(items[2].swatchBg, '色样须真实着色(不得透明)').not.toBe('rgba(0, 0, 0, 0)');
      await page.keyboard.press('Escape');
    });
  }

  for (const skin of QM_SKINS) {
    test(`[${skin}] D19 三态实勾/半透明勾/留空 · 仅降状态槽亮度 · 回执后现算刷新`, async ({ page }) => {
      await stubConfig(page);
      await openApp(page, skin);
      const hs = await rowHashes(page);
      /* 两行选中集合: 行0 全带三标识, 行1 仅带「在追」 -> 特殊/待删 = partial, 在追 = all */
      const spec = {
        [hs[0]]: { tags: ['HHan', 'hr-e2e'], category: 'Movies' },
        [hs[1]]: { tags: ['hr-e2e'], category: '' },
        [hs[2]]: { tags: [], category: '' },
      };
      await installTags(page, spec);
      await expect.poll(() => readTags(page, hs[0])).toEqual(['HHan', 'hr-e2e']);
      await expect.poll(() => readTags(page, hs[1])).toEqual(['hr-e2e']);
      const row0 = page.locator(`.torrent-row[data-hash="${hs[0]}"]`);
      const row2 = page.locator(`.torrent-row[data-hash="${hs[2]}"]`);
      const row1 = page.locator(`.torrent-row[data-hash="${hs[1]}"]`);
      await clickRow(page, row0, { modifiers: ['Control'] });
      await clickRow(page, row1, { modifiers: ['Control'] });
      expect(await readInst(page, 'vm.selMembers.slice()')).toHaveLength(2);

      let { sub } = await openQuickmark(page, row0);
      const partialAll = await readMarkItems(sub);
      expect(partialAll.map((i) => i.cls.includes('vmk-mark-part'))).toEqual([true, true, false]);
      expect(partialAll.map((i) => i.cls.includes('vmk-mark-all'))).toEqual([false, false, true]);
      expect(partialAll.map((i) => i.tickOpacity)).toEqual(['0.45', '0.45', '1']);
      expect(partialAll.every((i) => i.itemOpacity === '1'), '部分态不得整项降亮').toBe(true);
      expect(new Set(partialAll.map((i) => i.textColor)).size, '三态文字颜色一致(不降亮)').toBe(1);
      await page.keyboard.press('Escape');
      await expect(page.locator('.ctx-menu')).toHaveCount(0);

      /* 零命中单行: 三枚均留空(无勾), 文字颜色/项透明度仍不变 */
      await clickRow(page, row2);
      ({ sub } = await openQuickmark(page, row2));
      const noneItems = await readMarkItems(sub);
      expect(noneItems.map((i) => i.tickOpacity)).toEqual([null, null, null]);
      expect(noneItems.every((i) => i.itemOpacity === '1'), '未带态不得整项置灰').toBe(true);
      expect(noneItems[0].textColor, '未带态文字亮度与已带态一致').toBe(partialAll[0].textColor);
      await page.keyboard.press('Escape');
      await expect(page.locator('.ctx-menu')).toHaveCount(0);

      /* 命令回执后刷新: 单行带「特殊」 -> 点「特殊」摘走 -> 菜单重开应变为留空 */
      spec[hs[2]] = { tags: ['HHan'], category: '' };
      await setTags(page, spec);
      await expect.poll(() => readTags(page, hs[2])).toEqual(['HHan']);
      ({ sub } = await openQuickmark(page, row2));
      expect((await readMarkItems(sub))[0].tickOpacity, '回执前「特殊」实勾').toBe('1');
      await sub.locator('.ctx-item[data-item="vmk-tag:HHan"]').click();
      await expect(page.locator('.ctx-menu')).toHaveCount(0);
      await expect.poll(() => readInst(page, 'vm.ctxMarkBusy')).toBe(false);
      spec[hs[2]] = { tags: [], category: '' };
      await setTags(page, spec);
      ({ sub } = await openQuickmark(page, row2));
      expect((await readMarkItems(sub))[0].tickOpacity, '命令回执刷新后「特殊」应留空').toBe(null);
      await page.keyboard.press('Escape');
    });
  }

  test('[prism] D19 在途 ctxMarkBusy 灰态: 仅命令在途期间 is-gated', async ({ page }) => {
    await stubConfig(page);
    await openApp(page, 'prism');
    const hs = await rowHashes(page);
    await installTags(page, { [hs[0]]: { tags: ['HHan'], category: '' }, [hs[1]]: {}, [hs[2]]: {} });
    await expect.poll(() => readTags(page, hs[0])).toEqual(['HHan']);
    const row0 = page.locator(`.torrent-row[data-hash="${hs[0]}"]`);
    /** @type {() => void} */
    let releaseBulk = () => {};
    const gate = new Promise((/** @type {(v?: any) => void} */ r) => { releaseBulk = () => r(null); });
    await page.route('**/api/torrents/bulk', async (route) => {
      if (route.request().method() !== 'POST') return route.continue();
      await gate;
      return route.continue();
    });
    const { sub } = await openQuickmark(page, row0);
    const target = sub.locator('.ctx-item[data-item="vmk-tag:HHan"]');
    await expect(target).not.toHaveClass(/is-gated/);
    const normalColor = await target.evaluate((el) => getComputedStyle(el).color);
    await target.click();
    await expect.poll(() => readInst(page, 'vm.ctxMarkBusy'), { message: 'bulk 挂起期间 busy 应在途' }).toBe(true);
    await expect(page.locator('.ctx-menu')).toHaveCount(0);
    /* 在途期间另开「标识」子菜单: 沿用 ctxMarkBusy 灰态(既有 is-gated 置灰 + 禁点) */
    const row1 = page.locator(`.torrent-row[data-hash="${hs[1]}"]`);
    const busySub = (await openQuickmark(page, row1)).sub;
    const busyItems = busySub.locator('.ctx-item.vmk-mark-item');
    await expect(busyItems).toHaveCount(3);
    await expect(busyItems.first()).toHaveClass(/is-gated/);
    const gated = await busyItems.first().evaluate((el) => {
      const cs = getComputedStyle(el);
      return { color: cs.color, pointerEvents: cs.pointerEvents };
    });
    expect(gated.color, '在途灰态应走既有 is-gated 置灰').not.toBe(normalColor);
    expect(gated.pointerEvents, '在途灰态应禁重复点击').toBe('none');
    releaseBulk();
    await expect.poll(() => readInst(page, 'vm.ctxMarkBusy')).toBe(false);
    await page.keyboard.press('Escape');
  });

  test('[prism] D17/D18 极长标识名自然撑开: 不省略号、不换行、子面板收进视口', async ({ page }) => {
    const LONG = '极长视觉标识名称用于验证子菜单自然撑开不截断不换行ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
    await stubConfig(page, () => null, [{ source: 'tag', value: 'long-e2e', name: LONG, color: '4', effect: 'background' }]);
    await openApp(page, 'prism');
    const hs = await rowHashes(page);
    const row0 = page.locator(`.torrent-row[data-hash="${hs[0]}"]`);
    const { sub } = await openQuickmark(page, row0);
    const items = await readMarkItems(sub);
    expect(items).toHaveLength(1);
    const it = items[0];
    expect(it.textOverflow, '长标识名不得省略号').not.toBe('ellipsis');
    expect(it.whiteSpace, '长标识名不得换行').toBe('nowrap');
    expect(it.subWidth, '子面板应被长名自然撑开(高于 196px 下限)').toBeGreaterThan(196);
    const fit = await sub.evaluate((el) => {
      const r = el.getBoundingClientRect();
      return { left: r.left, right: r.right, vw: window.innerWidth, flip: el.classList.contains('flip-x') };
    });
    expect(fit.left, '子面板左缘须在视口内').toBeGreaterThanOrEqual(0);
    expect(fit.right, '子面板右缘须在视口内(钳位或 flip-x)').toBeLessThanOrEqual(fit.vw + 1);
    expect(fit.flip || fit.right <= fit.vw, '视口溢出须经 flip-x 或钳位复核').toBe(true);
    await page.keyboard.press('Escape');
  });
});

/* ==========================================================================
 * D20 独立图标与配置: 6 预置每项专属图标且四皮肤逐项一致、未配 icon 按槽位回落、
 * 预览色样与三态在场、长名不截断不换行(叠加态通道在 visual-markers.spec.mjs
 * SKINS_ALL 常驻守阵覆盖)。
 * ========================================================================== */
test.describe('行右键「标识」子菜单 · 独立图标与配置(D20)', () => {
  installRuntimeErrorGuard(test);

  /** D20 六项预置专属图标(与 schema constants.visual_marker_presets 同源, 由 e2e 反查对账)。 */
  const PRESETS = [
    { source: 'tag', value: '待删', name: '待删', color: '1', effect: 'background', icon: 'i-trash' },
    { source: 'tag', value: '特殊', name: '特殊', color: '2', effect: 'background', icon: 'i-spark' },
    { source: 'tag', value: '在追', name: '在追', color: '3', effect: 'background', icon: 'i-play' },
    { source: 'tag', value: '珍藏', name: '珍藏', color: '4', effect: 'background', icon: 'i-shield' },
    { source: 'tag', value: '暂缓', name: '暂缓', color: '5', effect: 'background', icon: 'i-hourglass' },
    { source: 'tag', value: '看过', name: '看过', color: '6', effect: 'background', icon: 'i-check' },
  ];

  for (const skin of SKINS_ALL) {
    test(`[${skin}] D20 六预置每项专属图标互异且同源 + 预览色样与三态在场`, async ({ page }) => {
      await stubConfig(page, () => null, PRESETS);
      await openApp(page, skin);
      /* 反查后端 schema constants: 预置图标与槽位回落图标逐位同源, 禁另立第二份 */
      const schemaConst = await page.evaluate(() =>
        fetch('/api/config/schema').then((r) => r.json()).then((j) => j.constants));
      expect(schemaConst.visual_marker_presets, '后端预置与 D20 拍板图标不一致').toEqual(PRESETS);
      expect(schemaConst.visual_marker_icons.length, '白名单应复用四皮肤既有 SVG symbol').toBe(67);
      expect(new Set(schemaConst.visual_marker_presets.map((p) => p.icon)).size, '预置图标须逐项互异').toBe(6);

      /* 首行两枚全带、次行仅带首枚 -> 首项 all / 次项 partial / 其余 none */
      const hs = await rowHashes(page);
      const spec = {
        [hs[0]]: { tags: ['待删', '特殊'], category: '' },
        [hs[1]]: { tags: ['待删'], category: '' },
        [hs[2]]: {},
      };
      await installTags(page, spec);
      await expect.poll(() => readTags(page, hs[0])).toEqual(['待删', '特殊']);
      await expect.poll(() => readTags(page, hs[1])).toEqual(['待删']);
      const row0 = page.locator(`.torrent-row[data-hash="${hs[0]}"]`);
      const row1 = page.locator(`.torrent-row[data-hash="${hs[1]}"]`);
      await clickRow(page, row0, { modifiers: ['Control'] });
      await clickRow(page, row1, { modifiers: ['Control'] });
      const { sub } = await openQuickmark(page, row0);
      const items = await readMarkItems(sub);
      expect(items.map((i) => i.id)).toEqual(PRESETS.map((p) => 'vmk-tag:' + p.value));
      expect(items.map((i) => i.iconUse), '六预置图标应逐项取自专属 symbol')
        .toEqual(PRESETS.map((p) => '#' + p.icon));
      expect(new Set(items.map((i) => i.iconUse)).size, '每项图标互异').toBe(6);

      /* 色样预览同源 + 三态(实勾/半透明勾/留空), 文字与项不降亮 */
      expect(items[0].swatchFill).toBe(await row0.evaluate((el) => el.style.getPropertyValue('--vmk-fill')));
      expect(items.map((i) => i.tickOpacity)).toEqual(['1', '0.45', null, null, null, null]);
      expect(items.map((i) => i.cls.includes('vmk-mark-all'))).toEqual([true, false, false, false, false, false]);
      expect(items.map((i) => i.cls.includes('vmk-mark-part'))).toEqual([false, true, false, false, false, false]);
      expect(items.every((i) => i.itemOpacity === '1'), '三态不得整项降亮').toBe(true);
      expect(items.every((i) => i.swatchW === 28 && i.swatchH === 12), '每项预览色样在场').toBe(true);
      await page.keyboard.press('Escape');
    });
  }

  for (const skin of SKINS_ALL) {
    test(`[${skin}] D20 旧配置未配 icon 按槽位回落互异 + 长名不截断`, async ({ page }) => {
      const LONG = '极长视觉标识名称用于验证槽位回落图标与子菜单自然撑开不截断ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
      /* 旧配置形态: 六条均不带 icon 字段, 色号 1..6, 末条用极长名 */
      const custom = ['1', '2', '3', '4', '5', '6'].map((c, idx) => ({
        source: 'tag', value: 'old-' + c, name: idx === 5 ? LONG : '旧标识' + c, color: c, effect: 'background',
      }));
      expect(custom.every((m) => !('icon' in m)), '构造的旧配置不得含 icon 键').toBe(true);
      await stubConfig(page, () => null, custom);
      await openApp(page, skin);
      const schemaConst = await page.evaluate(() =>
        fetch('/api/config/schema').then((r) => r.json()).then((j) => j.constants));
      const hs = await rowHashes(page);
      const row0 = page.locator(`.torrent-row[data-hash="${hs[0]}"]`);
      const { sub } = await openQuickmark(page, row0);
      const items = await readMarkItems(sub);
      expect(items.map((i) => i.iconUse), '未配 icon 应按槽位自动分配内置图标')
        .toEqual(schemaConst.visual_marker_slot_icons.map((s) => '#' + s));
      expect(new Set(items.map((i) => i.iconUse)).size, '逐槽图标互异、各项可区分').toBe(6);
      const last = items[items.length - 1];
      expect(last.textOverflow, '长标识名不得省略号').not.toBe('ellipsis');
      expect(last.whiteSpace, '长标识名不得换行').toBe('nowrap');
      expect(last.subWidth, '子面板应被长名自然撑开').toBeGreaterThan(196);
      const fit = await sub.evaluate((el) => {
        const r = el.getBoundingClientRect();
        return { left: r.left, right: r.right, vw: window.innerWidth, flip: el.classList.contains('flip-x') };
      });
      expect(fit.left, '子面板左缘须在视口内').toBeGreaterThanOrEqual(0);
      expect(fit.right, '子面板右缘须在视口内').toBeLessThanOrEqual(fit.vw + 1);
      expect(fit.flip || fit.right <= fit.vw, '视口溢出须经 flip-x 或钳位复核').toBe(true);
      await page.keyboard.press('Escape');
    });
  }
});