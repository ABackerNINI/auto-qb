// @ts-check
import { expect, test } from '@playwright/test';
import { baseUrl, SKINS, SKINS_ALL } from './harness.mjs';
import { collectRuntimeErrors, installRuntimeErrorGuard } from './lib/errors.mjs';
import { openApp, tab } from './lib/gestures.mjs';
import { installRouteCleanup } from './lib/route-cleanup.mjs';
import { readInst, withVm } from './lib/vm.mjs';

/**
 * 视觉标识渲染引擎 e2e(计划 26-12-16-0230 §04 S2, 步骤 id: render-engine) —— S2 主表先行的
 * 真浏览器验收层(组行 + 种子行; 次级面占位 S6 另做)。
 *
 * 分工: 判定纯函数(映射序优先级 / 组行全命中-部分命中聚合 / fill 单色-色带-绝对 px 停靠 / chipSlot)、mixin
 * 语义(vmkMapReload 三态 / memo / 偏好写入 / vmkChipCls)、四皮肤 8 个 --vmk-* 令牌名集与层序规则形态由
 * tests/unit/test_visual_markers_render.py(node 电池 + 静态守卫)承担; 本文件只证**只有真浏览器
 * 才看得见**的四件:
 *   1) 命中行底色真的落到像素 = color-mix(in srgb, var(--vmk-slot-N) 权重, var(--bg)) —— 期望值从
 *      页面现读的 CSS 变量真值经探针元素现算, **不写死任何色值**(四皮肤同口径; prism 五主题逐一切);
 *   2) 27-01-02 计划: 行级 tooltip 已移除, 标识名由命中映射的 .tag-chip/.cat-chip 流光承载 ——
 *      每行无 data-aq-tip / 悬停不弹标识浮层, 命中 chip 挂 vmk-mark vmk-slot-N 与 ::after 3.6s 扫光,
 *      未命中 chip 保持原样; D7 组合态(.f-on 底线 / .hr-excl 无流光 / .hr-pending 左竖线)与
 *      prefers-reduced-motion 降级态另由专章覆盖;
 *   3) D4 层序: 标识 tint 铺栈底(静止态接管) -> hover / 选中压其上 -> wave 行语言斑马让位、扫光悬停
 *      保 tint; 行板与吸左首格(:first-child)同表达式 --vmk-fill(不同源横滚会露异色竖带);
 *   4) 零配置(缺键回落预置)/ 清空映射(显式空列表) = 零视觉变化(无 vmk-on 类/无 --vmk-fill/无 vmk-mark)、
 *      零行为变化(普通点击光标照常); 可选档 band(分段色带)单命中不变 / 多命中出 linear-gradient。
 *
 * 注入纪律(D4 evaluate 两类):
 *   · 映射配置经 page.route 拦截 GET /api/config 注回树(不写 harness 临时 config.yml, 不碰生产
 *     config.yml; ctx-custom.spec 同款)—— 路由回调含 await(route.fetch) 故文件级装 installRouteCleanup;
 *   · 合成种子(scripts/ui_harness.py)的 tags/category 用 withVm 注入 + 80ms 心跳重注(colstyle §5
 *     先例; 真实轮询每 2s 用服务端数据复原, 心跳兜住竞窗), 断言一律 expect.poll —— 轮询复原只会让
 *     目标态"暂时消失", 不会让错色"碰巧出现"(无假绿);
 *   · 悬停/选中一律真手势(page.mouse.move / Ctrl+click 行左缘 {8,8}); 过渡期背景(transition 160ms)
 *     按 main-table-pinned-selected 的「连续三拍、拍距 200ms 同签名」稳态口径量底;
 *   · 期望值零硬编码色值: 基础色/悬停色/选中色用**同皮肤同主题的零命中对照行**现量, tint 色用
 *     --vmk-* 令牌现读真值经 color-mix 管线算式现算。
 */

installRouteCleanup(test);

/** 四皮肤 8 个色号槽位/权重令牌(名集与四皮肤主题 CSS 声明逐字一致; 静态守阵另钉名集相等)。 */
const VMK_TOKENS = [
  '--vmk-slot-1', '--vmk-slot-2', '--vmk-slot-3', '--vmk-slot-4', '--vmk-slot-5', '--vmk-slot-6',
  '--vmk-tint-w', '--vmk-tint-w-part',
];

/** prism 五主题(单点 prism/js/theme.js THEMES; 逐主题取色通道面)。 */
const PRISM_THEMES = ['ocean', 'galaxy', 'frost', 'golden', 'orbit'];

/** 呈现偏好键(单点 visual_markers_render.js VMR_PREF.KEY; ui_prefs.js PREF_KEYS 已登记)。 */
const PREF_KEY = 'autoqb.ui.vmkRender';

/**
 * 测试映射(3 项, 列表序 = 优先级序): 特殊(tag HHan, 槽 2) > 待删(category Movies, 槽 1) >
 * 在追(tag hr-e2e, 槽 3)。合成种子标签池 = HHan/seed-3D/low-ratio/hr-e2e, 分类池 = ""/Movies/TV/Anime,
 * 故这里刻意用与池同名的值与分类名(category 走精确相等)。
 */
const MARKERS = [
  { source: 'tag', value: 'HHan', name: '特殊', color: '2', effect: 'background' },
  { source: 'category', value: 'Movies', name: '待删', color: '1', effect: 'background' },
  { source: 'tag', value: 'hr-e2e', name: '在追', color: '3', effect: 'background' },
];

/** 单色 tint 期望表达式(与 VMR_ENGINE.mixExpr 同管线; 色值/权重全走现读 CSS 变量, 零字面色值)。 */
const TINT_EXPR = (/** @type {string} */ slot, /** @type {boolean} */ partial = false) =>
  `color-mix(in srgb, var(--vmk-slot-${slot}) ${partial ? 'var(--vmk-tint-w-part)' : 'var(--vmk-tint-w)'}, var(--bg))`;

/** 浏览器现算色字符串 -> [r,g,b,a](兼容 rgb()/rgba() 与 color-mix 返回的 color(srgb r g b); S4 通道差断言只读页面真值, 不写死色值)。 */
function parseRgba(/** @type {string} */ s) {
  let m = /rgba?\(([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,\s/]+([\d.]+))?\)/.exec(s);
  if (m) return [Number(m[1]), Number(m[2]), Number(m[3]), m[4] === undefined ? 1 : Number(m[4])];
  m = /color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+))?\)/.exec(s);
  if (m) return [Number(m[1]) * 255, Number(m[2]) * 255, Number(m[3]) * 255, m[4] === undefined ? 1 : Number(m[4])];
  throw new Error(`无法解析现算色: ${s}`);
}

/** 两色最大单通道差(S4 可辨性通道口径; 阈值由测试统一断言)。 */
function maxChannelDiff(/** @type {number[]} */ a, /** @type {number[]} */ b) {
  return Math.max(...[0, 1, 2].map((i) => Math.abs(a[i] - b[i])));
}

/** 把半透明叠层色按 alpha 叠到不透明底上(选中态 linear-gradient 叠加的实际合成色)。 */
function blendOver(/** @type {number[]} */ fg, /** @type {number[]} */ bg) {
  const a = fg[3];
  return [0, 1, 2].map((i) => fg[i] * a + bg[i] * (1 - a));
}

/** 读一行实际合成的底色: backgroundColor 之上再按 backgroundImage 首层渐变色 alpha 叠加(亮主题选中态是 bg-row + sel-bg 渐变)。 */
function rowBgRgb(/** @type {{ bg: string, img: string }} */ row) {
  const base = parseRgba(row.bg);
  if (!row.img || row.img === 'none') return base;
  const m = /(?:rgba?\([^)]*\)|color\(srgb[^)]*\))/.exec(row.img);
  if (!m) return base;
  return blendOver(parseRgba(m[0]), base);
}

/** 现读该主题六枚 tint 的合成色(零写死色值)。 */
async function collectTintRgbs(/** @type {import('@playwright/test').Page} */ page) {
  /** @type {number[][]} */
  const tints = [];
  for (let i = 1; i <= 6; i++) tints.push(parseRgba((await probeBg(page, TINT_EXPR(String(i)))).bg));
  return tints;
}

/** 六枚 tint 两两通道差 >= 10 且各对 --bg >= 20; 返回最小两两通道差作为核色证据。 */
function assertTintPaletteSeparation(/** @type {number[][]} */ tints, /** @type {number[]} */ baseRgb, /** @type {string} */ label) {
  let minPair = Infinity;
  for (let i = 0; i < tints.length; i++) {
    const dBase = maxChannelDiff(tints[i], baseRgb);
    expect(dBase, `${label} 槽 ${i + 1} tint 与 --bg 通道差过小: ${dBase}`).toBeGreaterThanOrEqual(20);
    for (let j = i + 1; j < tints.length; j++) {
      const d = maxChannelDiff(tints[i], tints[j]);
      minPair = Math.min(minPair, d);
      expect(d, `${label} 槽 ${i + 1}/${j + 1} tint 通道差过小(六色不可辨): ${d}`).toBeGreaterThanOrEqual(10);
    }
  }
  return minPair;
}

/**
 * D16 叠加态核色: 六枚 tint 逐枚经 hover / 选中半透明叠加后,
 * 1) 标识通道仍在(叠加后 tint 与叠加后 --bg 通道差 >= 10);
 * 2) 叠加态与静止态可辨(叠加后 tint 与静止 tint 差 >= 4);
 * 3) hover 与选中叠加态彼此可辨(差 >= 4)。零写死色值, 全走页面现读令牌。
 */
function assertTintStateSeparation(
  /** @type {number[][]} */ tints,
  /** @type {number[]} */ baseRgb,
  /** @type {number[]} */ hoverOverlay,
  /** @type {number[]} */ selOverlay,
  /** @type {string} */ label
) {
  const hoverBase = blendOver(hoverOverlay, baseRgb);
  const selBase = blendOver(selOverlay, baseRgb);
  tints.forEach((tint, i) => {
    const h = blendOver(hoverOverlay, tint);
    const s = blendOver(selOverlay, tint);
    const dHoverTint = maxChannelDiff(h, hoverBase);
    const dSelTint = maxChannelDiff(s, selBase);
    expect(dHoverTint, `${label} 槽 ${i + 1} hover 叠加后标识通道仍在(与零命中对照差 ${dHoverTint})`).toBeGreaterThanOrEqual(10);
    expect(dSelTint, `${label} 槽 ${i + 1} 选中叠加后标识通道仍在(与零命中对照差 ${dSelTint})`).toBeGreaterThanOrEqual(10);
    const dHover = maxChannelDiff(h, tint);
    const dSel = maxChannelDiff(s, tint);
    expect(dHover, `${label} 槽 ${i + 1} hover 叠加辨识度不足: ${dHover}`).toBeGreaterThanOrEqual(4);
    expect(dSel, `${label} 槽 ${i + 1} 选中叠加辨识度不足: ${dSel}`).toBeGreaterThanOrEqual(4);
    expect(maxChannelDiff(h, s), `${label} 槽 ${i + 1} hover 与选中叠加态不可辨`).toBeGreaterThanOrEqual(4);
  });
}

/**
 * 拦截 GET /api/config 把 web.visual_markers 注回树(真实响应上打补丁, 其余配置原样保留)。
 * @param {import('@playwright/test').Page} page
 * @param {any[] | null} markers null = 删键(缺键回落预置); 数组 = 显式 markers(含 [] = 清空)
 */
async function stubMarkers(page, markers) {
  await page.route('**/api/config', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const res = await route.fetch();
    const json = await res.json();
    if (json && json.tree && json.tree.config) {
      const web = Object.assign({}, json.tree.config.web);
      if (markers === null) delete web.visual_markers;
      else web.visual_markers = { markers };
      json.tree.config.web = web;
    }
    return route.fulfill({ json });
  });
}

/** 预置 localStorage(addInitScript 赶在 app.js/theme.js 读存储之前; colstyle presetColStyle 先例)。 */
function presetLocal(/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ key, /** @type {string} */ value) {
  return page.addInitScript((/** @type {[string, string]} */ kv) => {
    localStorage.setItem(kv[0], kv[1]);
  }, /** @type {[string, string]} */ ([key, value]));
}

/** 平铺种子页: 切页签 + 等首行(种子行 = .group-row.torrent-row)。 */
async function openTorrents(/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ skin) {
  await openApp(page, skin);
  await tab(page, 'torrents').click();
  await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
}

/** 页面内取 html 令牌真值(文本) -> 对象。 */
const readTokenText = (/** @type {import('@playwright/test').Page} */ page) => page.evaluate((/** @type {string[]} */ names) => {
  const cs = getComputedStyle(document.documentElement);
  /** @type {Record<string, string>} */
  const out = {};
  for (const n of names) out[n] = cs.getPropertyValue(n).trim();
  return out;
}, VMK_TOKENS);

/** 探针: 把一条 background 表达式套在离屏元素上取**浏览器现算**的计算背景(读现有 CSS 变量真值)。 */
const probeBg = (/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ expr) => page.evaluate((/** @type {string} */ e) => {
  const d = document.createElement('div');
  d.style.cssText = 'position:fixed;left:-9999px;top:0;width:10px;height:10px;pointer-events:none';
  d.style.background = e;
  document.body.appendChild(d);
  const cs = getComputedStyle(d);
  const out = { bg: cs.backgroundColor, img: cs.backgroundImage };
  d.remove();
  return out;
}, expr);

/** 六枚槽位逐枚现算为计算色(钉「槽位真能解出六枚互异颜色」, 不写死色值)。 */
const probeSlots = (/** @type {import('@playwright/test').Page} */ page) => page.evaluate(() => {
  const d = document.createElement('div');
  d.style.cssText = 'position:fixed;left:-9999px;top:0;width:10px;height:10px;pointer-events:none';
  document.body.appendChild(d);
  /** @type {string[]} */
  const out = [];
  for (let i = 1; i <= 6; i++) {
    d.style.background = `var(--vmk-slot-${i})`;
    out.push(getComputedStyle(d).backgroundColor);
  }
  d.remove();
  return out;
});

/** 读一行种子行的计算背景/类/浮层/内联填充(行板 + 吸左首格两件)。 */
const readRow = (/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ hash) => page.evaluate((/** @type {string} */ h) => {
  const el = document.querySelector(`.torrent-row[data-hash="${h}"]`);
  if (!el) return null;
  const cs = getComputedStyle(el);
  const pcs = getComputedStyle(el, '::before');
  const first = el.firstElementChild;
  const fcs = first ? getComputedStyle(first) : null;
  return {
    cls: String(el.className),
    bg: cs.backgroundColor,
    img: cs.backgroundImage,
    firstBg: fcs ? fcs.backgroundColor : null,
    firstImg: fcs ? fcs.backgroundImage : null,
    barOpacity: pcs.opacity,
    barBg: pcs.backgroundColor,
    tip: el.getAttribute('data-aq-tip'),
    fill: el.style.getPropertyValue('--vmk-fill'),
    hovered: el.matches(':hover'),
    zebra: el.classList.contains('rl-zebra'),
    selected: el.classList.contains('selected'),
  };
}, hash);

/** 行角色表(按下标: 0 单命中槽2 / 1 三命中 / 2 未命中 / 3 单命中槽2(奇数行: wave 斑马位) /
 *  4 分类单命中槽1 / 5 未命中(奇数行: 对照斑马位))。 */
const roleSpec = (/** @type {string[]} */ hs) => ({
  [hs[0]]: { tags: ['HHan'], category: 'TV' },
  [hs[1]]: { tags: ['HHan', 'hr-e2e'], category: 'Movies' },
  [hs[2]]: { tags: [], category: 'TV' },
  [hs[3]]: { tags: ['HHan'], category: 'TV' },
  [hs[4]]: { tags: [], category: 'Movies' },
  [hs[5]]: { tags: [], category: 'Anime' },
});

/**
 * 给首屏 6 条渲染中的种子行注入角色 tags/category + 80ms 心跳重注(真实轮询 2s 复原后兜住竞窗)。
 * @param {import('@playwright/test').Page} page
 * @returns {Promise<string[]>} 6 条 hash(下标 = 角色序)
 */
async function injectRoles(page) {
  const hs = await page.evaluate(() =>
    Array.from(document.querySelectorAll('.torrent-row')).slice(0, 6).map((el) => el.getAttribute('data-hash')));
  expect(hs.length, '种子页首屏渲染行不足 6 行(行窗口/桩数据变了?)').toBe(6);
  const spec = roleSpec(/** @type {string[]} */ (hs));
  await withVm(page, `
    const spec = ${JSON.stringify(spec)};
    const apply = () => {
      for (const t of (vm.torrents || [])) {
        const s = spec[t.hash];
        if (!s) continue;
        const cur = Array.isArray(t.tags) ? t.tags : [];
        const same = cur.length === s.tags.length && cur.every((v, i) => v === s.tags[i]);
        if (!same) t.tags = s.tags.slice();
        if (t.category !== s.category) t.category = s.category;
      }
    };
    apply();
    if (window.__vmkBeat) clearInterval(window.__vmkBeat);
    window.__vmkBeat = setInterval(apply, 80);
    return true;
  `);
  return /** @type {string[]} */ (hs);
}

/** 等某行的行板/首格/状态类进入稳态(连续三拍同签名, 拍距 200ms —— 过渡期 160ms 不取中间值)。 */
async function awaitRowStable(/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ hash, timeout = 8_000) {
  /** @type {string[]} */
  const seq = [];
  await expect.poll(async () => {
    const r = await readRow(page, hash);
    const sig = r ? `${r.bg}|${r.img}|${r.firstBg}|${r.firstImg}|${r.hovered}|${r.selected}|${r.zebra}` : 'null';
    seq.push(sig);
    if (seq.length > 3) seq.shift();
    return seq.length === 3 && seq[0] !== 'null' && seq[0] === seq[1] && seq[1] === seq[2];
  }, { timeout, intervals: [200] }).toBe(true);
  const r = await readRow(page, hash);
  if (!r) throw new Error(`行 ${hash} 消失(窗口变了?)`);
  return r;
}

/** 行盒(取不到返回 null)。 */
const rowBox = (/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ hash) => page.evaluate((/** @type {string} */ h) => {
  const el = document.querySelector(`.torrent-row[data-hash="${h}"]`);
  if (!el) return null;
  const r = el.getBoundingClientRect();
  if (r.width <= 0 || r.height <= 0) return null;
  return { x: r.left, y: r.top, w: r.width, h: r.height };
}, hash);

/** 真手势悬停某行(逐拍试, 吸顶表头遮挡时返 false)。 */
async function hoverRow(/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ hash) {
  for (let attempt = 0; attempt < 3; attempt++) {
    const b = await rowBox(page, hash);
    if (!b) return false;
    const x = Math.min(b.x + Math.min(b.w / 2, 400), 1300);
    const y = Math.min(Math.max(b.y + b.h / 2, 8), 880);
    await page.mouse.move(x, y);
    const hit = await page.evaluate((/** @type {string} */ h) =>
      document.querySelector(`.torrent-row[data-hash="${h}"]`)?.matches(':hover') === true, hash);
    if (hit) return true;
  }
  return false;
}

/** 真手势 Ctrl+click 某行左缘 {8,8}(选中/反选; main-table-pinned-selected 同款落点纪律)。 */
async function ctrlClickRow(/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ hash) {
  const b = await rowBox(page, hash);
  if (!b) throw new Error(`行 ${hash} 不可见(无法 Ctrl+click)`);
  const x = Math.min(b.x + 8, 1400);
  const y = Math.min(Math.max(b.y + b.h / 2, 8), 880);
  await page.mouse.move(5, 5);
  await page.keyboard.down('Control');
  try {
    await page.mouse.click(x, y);
  } finally {
    await page.keyboard.up('Control');
  }
}

/** 读单行当前态(expect.poll 常用)。 */
const pollRow = (/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ hash) => readRow(page, hash);

/** 读某行内 .tag-chip/.cat-chip 的流光契约(槽位色源 / ::after 扫光 / 组合态伪元素)。 */
const readRowChips = (/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ rowSel) => page.evaluate((sel) => {
  return Array.from(document.querySelectorAll(`${sel} .tag-chip, ${sel} .cat-chip`)).map((el) => {
    const cs = getComputedStyle(el);
    const as = getComputedStyle(el, '::after');
    return {
      text: (el.textContent || '').trim(),
      cls: Array.from(el.classList),
      chipC: cs.getPropertyValue('--vmk-chip-c').trim(),
      afterAnim: as.animationName,
      afterDisplay: as.display,
      afterDur: as.animationDuration,
      shadow: cs.boxShadow,
    };
  });
}, rowSel);

/**
 * 断言行内 chip 流光契约(零写死色值): 命中 chip 挂 vmk-mark vmk-slot-N,
 * --vmk-chip-c 指向 --vmk-slot-N, ::after 3.6s vmk-chip-sweep 扫光; 未命中 chip 无 vmk-mark。
 * @param {Record<string, string | null>} want 文本 -> 槽位号/null(未命中)
 */
async function expectRowChipMarks(
  /** @type {import('@playwright/test').Page} */ page,
  /** @type {string} */ rowSel,
  /** @type {Record<string, string | null>} */ want
) {
  // --vmk-chip-c 保留 var() 解析后的令牌原文本(hex), 与页面现读 --vmk-slot-N 逐字比对(零写死色值)
  const tokens = await readTokenText(page);
  const expectMap = Object.fromEntries(Object.entries(want).map(([k, v]) => [k, v === null ? null : ({
    slot: v,
    chipC: tokens[`--vmk-slot-${v}`],
    afterAnim: 'vmk-chip-sweep',
    afterDisplay: 'block',
    afterDur: '3.6s',
  })]));
  await expect.poll(async () => {
    const chips = await readRowChips(page, rowSel);
    if (!chips.length) return null;
    /** @type {Record<string, any>} */
    const out = {};
    for (const c of chips) {
      const slot = c.cls.find((k) => k.startsWith('vmk-slot-'));
      out[c.text] = c.cls.includes('vmk-mark') ? {
        slot: slot ? slot.slice(9) : null,
        chipC: c.chipC,
        afterAnim: c.afterAnim,
        afterDisplay: c.afterDisplay,
        afterDur: c.afterDur,
      } : null;
    }
    return out;
  }, { message: `行 chip 流光未达期望态: ${rowSel}`, timeout: 10_000 }).toEqual(expectMap);
}

/* ---------------- 组页组行(D4 同款: 组 key 含 Windows 路径反斜杠, 一律按 data-key 等值查找, 不拼 CSS 属性选择器) ---------------- */

/** 读一行组行的计算背景/类/浮层/内联填充(行板 + 吸左首格两件)。 */
const readGroupRow = (/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ key) => page.evaluate((/** @type {string} */ k) => {
  const el = Array.from(document.querySelectorAll('.group-row[data-table="group"]')).find((x) => x.getAttribute('data-key') === k);
  if (!el) return null;
  const cs = getComputedStyle(el);
  const pcs = getComputedStyle(el, '::before');
  const first = el.firstElementChild;
  const fcs = first ? getComputedStyle(first) : null;
  return {
    cls: String(el.className),
    bg: cs.backgroundColor,
    img: cs.backgroundImage,
    firstBg: fcs ? fcs.backgroundColor : null,
    firstImg: fcs ? fcs.backgroundImage : null,
    barOpacity: pcs.opacity,
    tip: el.getAttribute('data-aq-tip'),
    fill: el.style.getPropertyValue('--vmk-fill'),
    hovered: el.matches(':hover'),
    selected: el.classList.contains('selected'),
  };
}, key);

/** 等组行进入稳态(连续三拍同签名, 拍距 200ms)。 */
async function awaitGroupRowStable(/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ key, timeout = 8_000) {
  /** @type {string[]} */
  const seq = [];
  await expect.poll(async () => {
    const r = await readGroupRow(page, key);
    const sig = r ? `${r.bg}|${r.img}|${r.firstBg}|${r.firstImg}|${r.hovered}|${r.selected}` : 'null';
    seq.push(sig);
    if (seq.length > 3) seq.shift();
    return seq.length === 3 && seq[0] !== 'null' && seq[0] === seq[1] && seq[1] === seq[2];
  }, { timeout, intervals: [200] }).toBe(true);
  const r = await readGroupRow(page, key);
  if (!r) throw new Error(`组行 ${key} 消失(窗口变了?)`);
  return r;
}

/** 组行盒(取不到返回 null)。 */
const groupRowBox = (/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ key) => page.evaluate((/** @type {string} */ k) => {
  const el = Array.from(document.querySelectorAll('.group-row[data-table="group"]')).find((x) => x.getAttribute('data-key') === k);
  if (!el) return null;
  const r = el.getBoundingClientRect();
  if (r.width <= 0 || r.height <= 0) return null;
  return { x: r.left, y: r.top, w: r.width, h: r.height };
}, key);

/** 真手势悬停某组行(逐拍试, 吸顶表头遮挡时返 false)。 */
async function hoverGroupRow(/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ key) {
  for (let attempt = 0; attempt < 3; attempt++) {
    const b = await groupRowBox(page, key);
    if (!b) return false;
    const x = Math.min(b.x + Math.min(b.w / 2, 400), 1300);
    const y = Math.min(Math.max(b.y + b.h / 2, 8), 880);
    await page.mouse.move(x, y);
    const hit = await page.evaluate((/** @type {string} */ k) => {
      const el = Array.from(document.querySelectorAll('.group-row[data-table="group"]')).find((x) => x.getAttribute('data-key') === k);
      return !!el && el.matches(':hover');
    }, key);
    if (hit) return true;
  }
  return false;
}

/** 真手势 Ctrl+click 某组行左缘 {8,8}(选中/反选; 与种子行同款落点纪律)。 */
async function ctrlClickGroupRow(/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ key) {
  const b = await groupRowBox(page, key);
  if (!b) throw new Error(`组行 ${key} 不可见(无法 Ctrl+click)`);
  const x = Math.min(b.x + 8, 1400);
  const y = Math.min(Math.max(b.y + b.h / 2, 8), 880);
  await page.mouse.move(5, 5);
  await page.keyboard.down('Control');
  try {
    await page.mouse.click(x, y);
  } finally {
    await page.keyboard.up('Control');
  }
}

/**
 * 组页首屏选 3 条多成员组行注入成员角色 + 80ms 心跳重注(真实轮询 2s 复原后兜住竞窗):
 *   kPart: 成员 A 带 HHan + 全员 Movies -> 特殊 部分命中(主标识, 弱化) + 待删 全命中;
 *   kFull: 全员 HHan + TV -> 特殊 全命中(满强度, 不带 vmk-part);
 *   kZero: 全员无命中标签 + TV -> 零属性(对照组, 供 hover/选中让位现量)。
 * @param {import('@playwright/test').Page} page
 */
async function injectGroupRoles(page) {
  const rows = /** @type {{ key: string, members: number }[]} */ (await readInst(page, `Array.from(document.querySelectorAll('.group-row[data-table="group"]'))
    .map((el) => {
      const k = el.getAttribute('data-key');
      const g = (vm.groups || []).find((x) => x.key === k);
      return { key: k, members: g && Array.isArray(g.members) ? g.members.length : 0 };
    })`));
  const picked = (/** @type {{ key: string, members: number }[]} */ (rows || [])).filter((r) => r.members >= 2).slice(0, 3);
  expect(picked.length, '组页首屏不足 3 条多成员组行(合成种子应按组对成 2 成员组; 行窗口/桩数据变了?)').toBe(3);
  const [kPart, kFull, kZero] = picked.map((r) => r.key);
  await withVm(page, `
    const roles = ${JSON.stringify({ kPart, kFull, kZero })};
    const apply = () => {
      for (const g of (vm.groups || [])) {
        const ms = g.members || [];
        if (!ms.length) continue;
        let want = null;
        if (g.key === roles.kPart) want = ms.map((m, i) => ({ tags: i === 0 ? ['HHan'] : [], category: 'Movies' }));
        else if (g.key === roles.kFull) want = ms.map(() => ({ tags: ['HHan'], category: 'TV' }));
        else if (g.key === roles.kZero) want = ms.map(() => ({ tags: [], category: 'TV' }));
        if (!want) continue;
        ms.forEach((m, i) => {
          const w = want[i];
          const cur = Array.isArray(m.tags) ? m.tags : [];
          const same = cur.length === w.tags.length && cur.every((v, j) => v === w.tags[j]);
          if (!same) m.tags = w.tags.slice();
          if (m.category !== w.category) m.category = w.category;
        });
      }
    };
    apply();
    if (window.__vmkGroupBeat) clearInterval(window.__vmkGroupBeat);
    window.__vmkGroupBeat = setInterval(apply, 80);
    return true;
  `);
  return { kPart, kFull, kZero };
}

/* ---------------- S6 次级行面通用读取/悬停/注入 helper ---------------- */

/** 读任意次级行(按 selector + 属性等值定位): 类表/计算背景/首格/浮层/内联 --vmk-fill。 */
const readAnyRow = (/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ selector, /** @type {string} */ attr, /** @type {string} */ val) => page.evaluate(([sel, a, v]) => {
  const els = Array.from(document.querySelectorAll(sel));
  const el = a ? els.find((x) => x.getAttribute(a) === v) : els[0];
  if (!el) return null;
  const cs = getComputedStyle(el);
  const first = el.firstElementChild;
  const fcs = first ? getComputedStyle(first) : null;
  return {
    classes: Array.from(el.classList),
    bg: cs.backgroundColor,
    img: cs.backgroundImage,
    firstBg: fcs ? fcs.backgroundColor : null,
    firstImg: fcs ? fcs.backgroundImage : null,
    tip: el.getAttribute('data-aq-tip'),
    fill: el.style.getPropertyValue('--vmk-fill'),
    hovered: el.matches(':hover'),
    selected: el.classList.contains('selected'),
  };
}, /** @type {[string, string, string]} */ ([selector, attr, val]));

/** 原子轮询次级行期望态(避免轮询复原/过渡竞窗把多字段拆成不同拍)。 */
async function expectSubRow(/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ selector, /** @type {string} */ attr, /** @type {string} */ val, /** @type {Record<string, any>} */ want, timeout = 10_000) {
  await expect.poll(async () => {
    const r = await readAnyRow(page, selector, attr, val);
    if (!r) return null;
    /** @type {Record<string, any>} */
    const full = {
      on: r.classes.includes('vmk-on'),
      part: r.classes.includes('vmk-part'),
      fill: r.fill,
      bg: r.bg,
      img: r.img,
      firstBg: r.firstBg,
      firstImg: r.firstImg,
      tip: r.tip,
    };
    /** @type {Record<string, any>} */
    const out = {};
    for (const k of Object.keys(want)) out[k] = full[k];
    return out;
  }, { message: `次级行未达期望态: ${selector}[${attr}=${val}]`, timeout }).toEqual(want);
}

/** 真手势悬停任意次级行(先滚进视口, 再逐拍试落点)。 */
async function hoverAnyRow(/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ selector, /** @type {string} */ attr, /** @type {string} */ val) {
  await page.evaluate(([sel, a, v]) => {
    const els = Array.from(document.querySelectorAll(sel));
    const el = a ? els.find((x) => x.getAttribute(a) === v) : els[0];
    if (el) el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
  }, /** @type {[string, string, string]} */ ([selector, attr, val]));
  // scroll 事件会触发 ui_feedback 立即收起浮层(锚点位移); 等两帧渲染落定后再移动指针, 避免把刚起的浮层隐掉
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve(undefined)))));
  for (let attempt = 0; attempt < 3; attempt++) {
    const b = await page.evaluate(([sel, a, v]) => {
      const els = Array.from(document.querySelectorAll(sel));
      const el = a ? els.find((x) => x.getAttribute(a) === v) : els[0];
      if (!el) return null;
      const r = el.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) return null;
      return { x: r.left, y: r.top, w: r.width, h: r.height };
    }, /** @type {[string, string, string]} */ ([selector, attr, val]));
    if (!b) return false;
    const x = Math.min(b.x + Math.min(b.w / 2, 400), 1300);
    const y = Math.min(Math.max(b.y + b.h / 2, 8), 880);
    await page.mouse.move(x, y);
    const hit = await page.evaluate(([sel, a, v]) => {
      const els = Array.from(document.querySelectorAll(sel));
      const el = a ? els.find((x) => x.getAttribute(a) === v) : els[0];
      return !!el && el.matches(':hover');
    }, /** @type {[string, string, string]} */ ([selector, attr, val]));
    if (hit) return true;
  }
  return false;
}

/** 真手势 Ctrl+click 任意次级行(选中/反选; 与 ctrlClickRow 同落点纪律)。 */
async function ctrlClickAnyRow(/** @type {import('@playwright/test').Page} */ page, /** @type {string} */ selector, /** @type {string} */ attr, /** @type {string} */ val) {
  await page.evaluate(([sel, a, v]) => {
    const els = Array.from(document.querySelectorAll(sel));
    const el = a ? els.find((x) => x.getAttribute(a) === v) : els[0];
    if (el) el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
  }, /** @type {[string, string, string]} */ ([selector, attr, val]));
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve(undefined)))));
  const b = await page.evaluate(([sel, a, v]) => {
    const els = Array.from(document.querySelectorAll(sel));
    const el = a ? els.find((x) => x.getAttribute(a) === v) : els[0];
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: r.left, y: r.top, w: r.width, h: r.height };
  }, /** @type {[string, string, string]} */ ([selector, attr, val]));
  if (!b || b.w <= 0 || b.h <= 0) throw new Error(`次级行 ${selector}[${attr}=${val}] 不可见(无法 Ctrl+click)`);
  const x = Math.min(b.x + Math.min(b.w / 2, 400), 1300);
  const y = Math.min(Math.max(b.y + b.h / 2, 8), 880);
  await page.mouse.move(5, 5);
  await page.keyboard.down('Control');
  try {
    await page.mouse.click(x, y);
  } finally {
    await page.keyboard.up('Control');
  }
}

/** 按 hash 给成员对象注入 tags/category + 80ms 心跳重注(同步 groups/singles/torrents 三份, 覆盖 memberByHash 取值顺序)。 */
async function injectRolesByHash(/** @type {import('@playwright/test').Page} */ page, /** @type {Record<string, { tags: string[], category: string }>} */ roles, /** @type {string | null} */ unrecHash = null) {
  await withVm(page, `
    const roles = ${JSON.stringify(roles)};
    const unrec = ${JSON.stringify(unrecHash)};
    const def = { tags: [], category: 'TV' };
    const setOne = (m) => {
      if (!m || !m.hash) return;
      const w = roles[m.hash] || def;
      const cur = Array.isArray(m.tags) ? m.tags : [];
      const same = cur.length === w.tags.length && cur.every((v, i) => v === w.tags[i]);
      if (!same) m.tags = w.tags.slice();
      if (m.category !== w.category) m.category = w.category;
    };
    const apply = () => {
      for (const g of (vm.groups || [])) for (const m of (g.members || [])) setOne(m);
      for (const m of (vm.singles || [])) setOne(m);
      for (const m of (vm.torrents || [])) setOne(m);
      if (unrec && vm.shows) {
        const cur = Array.isArray(vm.shows.unrecognized) ? vm.shows.unrecognized : [];
        if (cur.indexOf(unrec) < 0) vm.shows.unrecognized = cur.concat([unrec]);
      }
    };
    apply();
    if (window.__vmkBeat) clearInterval(window.__vmkBeat);
    window.__vmkBeat = setInterval(apply, 80);
    return true;
  `);
}

/** 属性选择器值转义(次级面 key 含路径/竖线, 一律按等值属性定位)。 */
function attrSel(/** @type {string} */ attr, /** @type {string} */ val) {
  return `[${attr}="${String(val).replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"]`;
}

/** 追剧集行 id 构造(与 shows.js::showEpRowId 同式)。 */
function showEpRowId(/** @type {string} */ showKey, /** @type {number | null} */ season, /** @type {string} */ epKeyStr) {
  return `${showKey}|${season === null || season === undefined ? '~' : season}|${epKeyStr}`;
}

/* ==========================================================================
 * §1. 四皮肤主表种子行: 命中底色(现读令牌 color-mix) + 全命中浮层 + 未命中零属性
 * ========================================================================== */
for (const skin of SKINS_ALL) {
  test(`[${skin}] 种子行底色 = color-mix(现读槽位令牌) + 命中 chip 槽位流光(无行浮层) + 未命中零属性`, async ({ page }) => {
    collectRuntimeErrors(page);
    /* prism 默认主题随系统 prefers-color-scheme(无头恒 light -> frost); 本用例固定深色主题 ocean
     * 让「深色 flat 静止态接管」与另三皮肤同口径; 亮主题 + 五主题通道由 §5 单独覆盖。 */
    if (skin === 'prism') await presetLocal(page, 'autoqb.ui.theme', 'ocean');
    await stubMarkers(page, MARKERS);
    await openTorrents(page, skin);
    const hs = await injectRoles(page);
    const [hSingle, hMulti, hZero, hSingle2, hCat, hZero2] = hs;

    await expect.poll(async () => (await pollRow(page, hSingle))?.cls.includes('vmk-on'), {
      message: '命中行未挂 vmk-on(读侧缓存 vmkMapReload 没加载/模板绑定断了?)', timeout: 15_000,
    }).toBe(true);

    // ---- 令牌现读真值: 8 枚齐全 / 无未解 var() / 权重百分比且 0 < part < full <= 100
    const t = await readTokenText(page);
    for (const n of VMK_TOKENS) {
      expect(t[n], `${skin} 缺令牌 ${n}(逐主题取色通道断)`).toBeTruthy();
      expect(t[n].includes('var('), `${skin} 令牌 ${n} 未解成真值: ${t[n]}`).toBe(false);
    }
    const wFull = parseFloat(t['--vmk-tint-w']);
    const wPart = parseFloat(t['--vmk-tint-w-part']);
    expect(t['--vmk-tint-w'].endsWith('%') && t['--vmk-tint-w-part'].endsWith('%'), `权重应为百分比: ${t['--vmk-tint-w']} / ${t['--vmk-tint-w-part']}`).toBe(true);
    expect(wFull > 0 && wPart > 0 && wPart < wFull && wFull <= 100, `权重结构应满足 0 < part < full <= 100: ${wFull}/${wPart}`).toBe(true);

    // 六枚槽位逐枚现算为计算色且互异(槽位 6 是 color-mix 派生色也要解得开)
    const slots = await probeSlots(page);
    expect(new Set(slots).size, `${skin} 六枚色号槽位应解出六枚互异颜色: ${slots.join(' / ')}`).toBe(6);

    // ---- 现算期望色: tint 表达式走页面真值探针; 基础底色同用探针读 var(--bg)
    const tint2 = (await probeBg(page, TINT_EXPR('2'))).bg;
    const tint1 = (await probeBg(page, TINT_EXPR('1'))).bg;
    const tint3 = (await probeBg(page, TINT_EXPR('3'))).bg;
    const base = (await probeBg(page, 'var(--bg)')).bg;
    expect(tint2, 'tint 应区别于基础底色(色号槽位没被解析/权重为 0?)').not.toBe(base);
    expect(new Set([tint1, tint2, tint3]).size, '三枚槽位混出的 tint 应互异').toBe(3);

    // ---- S4 逐皮肤通道比对: 六枚 tint 两两 >= 10, tint 对 --bg >= 20(零写死色值, 全读现算值)
    /** @type {number[][]} */
    const skinTintRgbs = [];
    for (let i = 1; i <= 6; i++) skinTintRgbs.push(parseRgba((await probeBg(page, TINT_EXPR(String(i)))).bg));
    const skinBaseRgb = parseRgba(base);
    for (let i = 0; i < skinTintRgbs.length; i++) {
      expect(maxChannelDiff(skinTintRgbs[i], skinBaseRgb), `[${skin}] 槽 ${i + 1} tint 与 --bg 通道差过小: ${maxChannelDiff(skinTintRgbs[i], skinBaseRgb)}`).toBeGreaterThanOrEqual(20);
      for (let j = i + 1; j < skinTintRgbs.length; j++) {
        expect(maxChannelDiff(skinTintRgbs[i], skinTintRgbs[j]), `[${skin}] 槽 ${i + 1}/${j + 1} tint 通道差过小(六色不可辨): ${maxChannelDiff(skinTintRgbs[i], skinTintRgbs[j])}`).toBeGreaterThanOrEqual(10);
      }
    }

    // ---- 单命中行(槽 2 特殊): 类/内联 --vmk-fill/行板+首格同色/浮层文案
    const rSingle = await awaitRowStable(page, hSingle);
    expect(rSingle.cls.split(/\s+/)).toContain('vmk-on');
    expect(rSingle.cls.split(/\s+/)).not.toContain('vmk-part');
    expect(rSingle.fill, '单色档 --vmk-fill 应为 color-mix 表达式').toBe(TINT_EXPR('2'));
    expect(rSingle.bg, `单命中行底色 != color-mix(--vmk-slot-2, --bg) 现算值(${skin})`).toBe(tint2);
    expect(rSingle.firstBg, '吸左首格必须与行板同填 --vmk-fill(异源横滚露异色竖带)').toBe(tint2);
    expect(rSingle.img).toBe('none');
    expect(rSingle.firstImg).toBe('none');
    expect(rSingle.tip, '视觉标识行 tooltip 应已移除').toBeNull();
    // HHan 与站点名一致, 被 mTags 过滤不渲染 chip(D6: 命中行判定但标签列无对应 chip, 不补造)
    await expectRowChipMarks(page, `.torrent-row[data-hash="${hSingle}"]`, { TV: null });

    // ---- 三命中行: 默认单色档只染主标识(映射列表序最高者: HHan 特殊 槽 2), 三枚命中 chip 各自流光
    const rMulti = await awaitRowStable(page, hMulti);
    expect(rMulti.cls.split(/\s+/)).toContain('vmk-on');
    expect(rMulti.fill).toBe(TINT_EXPR('2'));
    expect(rMulti.bg, '默认单色档应染主标识(列表序最高者), 不随命中数改色').toBe(tint2);
    expect(rMulti.firstBg).toBe(tint2);
    expect(rMulti.tip, '视觉标识行 tooltip 应已移除').toBeNull();
    await expectRowChipMarks(page, `.torrent-row[data-hash="${hMulti}"]`, {
      'hr-e2e': '3', Movies: '1',
    });

    // ---- 分类单命中行(仅 category Movies -> 槽 1 待删): 证明 category 精确相等命中真出炉
    const rCat = await awaitRowStable(page, hCat);
    expect(rCat.cls.split(/\s+/)).toContain('vmk-on');
    expect(rCat.fill).toBe(TINT_EXPR('1'));
    expect(rCat.bg).toBe(tint1);
    expect(rCat.firstBg).toBe(tint1);
    expect(rCat.tip, '视觉标识行 tooltip 应已移除').toBeNull();
    await expectRowChipMarks(page, `.torrent-row[data-hash="${hCat}"]`, { Movies: '1' });

    // ---- 未命中行: 零类/零内联 --vmk-fill/零浮层/零流光 chip/底色 = 原行底(零视觉变化)
    for (const h of [hZero, hZero2]) {
      const r = await awaitRowStable(page, h);
      expect(r.cls.split(/\s+/)).not.toContain('vmk-on');
      expect(r.fill, '未命中行不得落 --vmk-fill').toBe('');
      expect(r.tip, '未命中行不得落 data-aq-tip').toBeNull();
      expect(r.bg, '未命中行底色应保持原基础行底').toBe(base);
      expect(r.img).toBe('none');
      const chips = await readRowChips(page, `.torrent-row[data-hash="${h}"]`);
      expect(chips.some((c) => c.cls.includes('vmk-mark')), '未命中行不得有 chip 流光').toBe(false);
    }

    // ---- 悬停三命中行不再弹视觉标识浮层(ui_feedback 通用 .aq-tip 仍保留给其它功能)
    expect(await hoverRow(page, hMulti), '指针未能落在三命中行内(遮挡?)').toBe(true);
    await expect(page.locator('.aq-tip'), '视觉标识行悬停不应弹出标识浮层').toHaveCount(0, { timeout: 1_000 });
    await page.mouse.move(5, 5);
  });

  /* ========================================================================
   * §2. 叠加态(D16 层序): --vmk-fill 常驻底, hover/选中以半透明层叠加而非替换;
   *     wave 斑马让位 + ::after 扫光照旧; 左条 --rl-bar-on 保选中辨识
   * ======================================================================== */
  test(`[${skin}] 叠加态: hover/选中半透明叠加后标识底色通道仍在, 叠加态可辨`, async ({ page }) => {
    collectRuntimeErrors(page);
    if (skin === 'prism') await presetLocal(page, 'autoqb.ui.theme', 'ocean');
    await stubMarkers(page, MARKERS);
    await openTorrents(page, skin);
    const hs = await injectRoles(page);
    const [hHit, , , , , hCtrl] = hs;
    await expect.poll(async () => (await pollRow(page, hHit))?.cls.includes('vmk-on'), { timeout: 15_000 }).toBe(true);

    const tint2 = (await probeBg(page, TINT_EXPR('2'))).bg;   // hHit = 单命中槽 2
    const baseRgb2 = parseRgba((await probeBg(page, 'var(--bg)')).bg);
    const barOn = (await probeBg(page, 'var(--rl-bar-on, var(--accent))')).bg;
    const st = await awaitRowStable(page, hHit);
    expect(st.bg, '静止态: 标识 tint 应在行底栈底').toBe(tint2);
    expect(st.firstBg).toBe(tint2);
    expect(st.img, '静止态无状态叠层').toBe('none');

    // ---- flat hover: 半透明叠加层覆盖常驻 --vmk-fill(行板与吸左首格同构)
    const hoverOverlay = await probeBg(page, 'var(--rl-hover-overlay)');
    const selOverlay = await probeBg(page, 'var(--rl-sel-overlay)');
    expect(await hoverRow(page, hCtrl), '指针未能落在对照行内').toBe(true);
    await expect.poll(async () => (await pollRow(page, hCtrl))?.hovered, { timeout: 5_000 }).toBe(true);
    const ctrlHover = await awaitRowStable(page, hCtrl);
    expect(ctrlHover.bg, '对照行 hover 底应区别于其静止态(悬停规则没生效?)').not.toBe(tint2);

    expect(await hoverRow(page, hHit), '指针未能落在命中行内').toBe(true);
    await expect.poll(async () => (await pollRow(page, hHit))?.hovered, { timeout: 5_000 }).toBe(true);
    const hitHover = await awaitRowStable(page, hHit);
    expect(hitHover.bg, 'hover 后 --vmk-fill 底色通道仍常驻(不得整属性替换)').toBe(tint2);
    expect(hitHover.firstBg, 'hover 后吸左首格底色通道仍常驻').toBe(tint2);
    expect(hitHover.img, 'hover 应为半透明叠层').toContain(hoverOverlay.bg);
    expect(hitHover.firstImg, 'hover 首格应与行板同款叠加层').toBe(hitHover.img);
    expect(maxChannelDiff(rowBgRgb(hitHover), rowBgRgb(st)), 'hover 叠加后应与静止态可辨').toBeGreaterThanOrEqual(4);
    expect(maxChannelDiff(rowBgRgb(hitHover), rowBgRgb(ctrlHover)), 'hover 叠加后标识通道仍在(与零命中对照合成色可辨)')
      .toBeGreaterThanOrEqual(10);
    await page.mouse.move(5, 5);

    // ---- 选中: 对照行 Ctrl+click 现量选中底; 命中行保留 --vmk-fill + accent 半透明叠加 + 左条辨识
    await ctrlClickRow(page, hCtrl);
    await expect.poll(async () => (await pollRow(page, hCtrl))?.selected, { message: 'Ctrl+click 未能选中对照行', timeout: 5_000 }).toBe(true);
    await page.mouse.move(5, 5);
    await expect.poll(async () => (await pollRow(page, hCtrl))?.hovered, { timeout: 5_000 }).toBe(false);
    const ctrlSel = await awaitRowStable(page, hCtrl);

    // S4 四皮肤统一六槽通道守阵: 六枚 tint 逐枚在 hover/选中叠加后仍可辨
    const skinTints = await collectTintRgbs(page);
    assertTintPaletteSeparation(skinTints, baseRgb2, `[${skin}]`);
    assertTintStateSeparation(skinTints, baseRgb2, parseRgba(hoverOverlay.bg), parseRgba(selOverlay.bg), `[${skin}]`);

    await ctrlClickRow(page, hHit);
    await expect.poll(async () => (await pollRow(page, hHit))?.selected, { message: 'Ctrl+click 未能选中命中行', timeout: 5_000 }).toBe(true);
    await page.mouse.move(5, 5);
    await expect.poll(async () => (await pollRow(page, hHit))?.hovered, { timeout: 5_000 }).toBe(false);
    const hitSel = await awaitRowStable(page, hHit);
    expect(hitSel.bg, '选中态 --vmk-fill 底色通道仍常驻').toBe(tint2);
    expect(hitSel.firstBg, '选中态首格 --vmk-fill 底色通道仍常驻').toBe(tint2);
    expect(hitSel.img, '选中态应为 accent 半透明叠层(区别于 hover 叠层)').toContain(selOverlay.bg);
    expect(hitSel.firstImg, '选中态首格应与行板同款叠层').toBe(hitSel.img);
    expect(maxChannelDiff(rowBgRgb(hitSel), rowBgRgb(st)), '选中叠加后应与静止态可辨').toBeGreaterThanOrEqual(4);
    expect(maxChannelDiff(rowBgRgb(hitSel), rowBgRgb(ctrlSel)), '选中叠加后标识通道仍在(与零命中对照合成色可辨)')
      .toBeGreaterThanOrEqual(10);
    expect(hitSel.barOpacity, '选中辨识: 左条 --rl-bar-on 应在场').toBe('1');
    expect(ctrlSel.barOpacity, '零命中对照行选中左条也应在场').toBe('1');
    expect(hitSel.barBg, '左条应取 --rl-bar-on(accent)').toBe(barOn);
    expect(maxChannelDiff(rowBgRgb(hitSel), rowBgRgb(hitHover)), '选中叠加与 hover 叠加应可辨').toBeGreaterThanOrEqual(4);

    // 反选复位: 选中撤销后回到纯 tint
    await ctrlClickRow(page, hCtrl);
    await expect.poll(async () => (await pollRow(page, hCtrl))?.selected, { timeout: 5_000 }).toBe(false);
    await ctrlClickRow(page, hHit);
    await expect.poll(async () => (await pollRow(page, hHit))?.selected, { timeout: 5_000 }).toBe(false);
    await page.mouse.move(5, 5);
    await expect.poll(async () => (await pollRow(page, hHit))?.img, { message: '反选后叠层未撤', timeout: 5_000 }).toBe('none');
    await expect.poll(async () => (await pollRow(page, hHit))?.bg, { message: '反选后 tint 未回归', timeout: 5_000 }).toBe(tint2);

    // ---- wave 行语言: 奇数序号行打 .rl-zebra(h1=三命中/奇数, h5=零命中/奇数; h0 偶数)
    await page.evaluate(() => /** @type {any} */ (window).AutoQbRowLang.set('wave'));
    await expect.poll(() => page.evaluate(() => document.documentElement.getAttribute('data-rowlang')), { timeout: 5_000 }).toBe('wave');
    const hMulti = hs[1];
    const hZero = hs[2];
    await expect.poll(async () => (await pollRow(page, hCtrl))?.zebra, { message: 'wave 下奇数行未打 .rl-zebra(斑马标线没起)' }).toBe(true);
    await expect.poll(async () => (await pollRow(page, hMulti))?.zebra, { message: '三命中行(h1, 奇数)应带 .rl-zebra' }).toBe(true);

    // 非命中斑马行: 斑马底照常可见(与偶数非命中行 h2 的透明底不同) -> 斑马让位不是把斑马关掉
    const zebraZero = await awaitRowStable(page, hCtrl);
    const evenZero = await awaitRowStable(page, hZero);
    expect(zebraZero.cls.split(/\s+/)).toContain('rl-zebra');
    expect(zebraZero.cls.split(/\s+/)).not.toContain('vmk-on');
    expect(evenZero.zebra).toBe(false);
    expect(zebraZero.bg, '非命中斑马行应照常显示斑马底(对照偶数行应透明)').not.toBe(evenZero.bg);

    // 标识斑马行: tint 压过斑马(单色底 = tint, 无斑马渐层/无叠色), 行板与首格同 tint
    const rWaveMulti = await awaitRowStable(page, hMulti);
    expect(rWaveMulti.cls.split(/\s+/)).toContain('vmk-on');
    expect(rWaveMulti.cls.split(/\s+/)).toContain('rl-zebra');
    expect(rWaveMulti.bg, 'wave 斑马行应让位给标识 tint').toBe(tint2);
    expect(rWaveMulti.img, '标识行斑马渐层应让位(不得与 tint 叠双色)').toBe('none');
    expect(rWaveMulti.firstBg, 'wave 首格应与行板同 tint').toBe(tint2);
    expect(rWaveMulti.firstImg, 'wave 首格斑马合成应让位').toBe('none');

    // wave 悬停: 高亮走 ::after 扫光层, 行板底仍保 tint(不排除 :hover 的波行语义)
    expect(await hoverRow(page, hMulti), '指针未能落在 wave 标识行内').toBe(true);
    await expect.poll(async () => (await pollRow(page, hMulti))?.hovered, { timeout: 5_000 }).toBe(true);
    const waveHover = await awaitRowStable(page, hMulti);
    expect(waveHover.bg, 'wave 悬停下行板底应保持标识 tint(扫光层不改行板底)').toBe(tint2);
    expect(waveHover.firstBg).toBe(tint2);
    await page.mouse.move(5, 5);

    // wave 选中: accent 叠加在常驻 tint 之上, 左条辨识照旧
    await ctrlClickRow(page, hMulti);
    await expect.poll(async () => (await pollRow(page, hMulti))?.selected, { message: 'wave 选中未生效', timeout: 5_000 }).toBe(true);
    await page.mouse.move(5, 5);
    await expect.poll(async () => (await pollRow(page, hMulti))?.hovered, { timeout: 5_000 }).toBe(false);
    const waveSel = await awaitRowStable(page, hMulti);
    expect(waveSel.bg, 'wave 选中后 --vmk-fill 仍常驻底').toBe(tint2);
    expect(waveSel.img, 'wave 选中应为半透明 accent 叠加').toContain(selOverlay.bg);
    expect(waveSel.barOpacity, 'wave 选中左条应在场').toBe('1');
    await ctrlClickRow(page, hMulti);
    await expect.poll(async () => (await pollRow(page, hMulti))?.selected, { timeout: 5_000 }).toBe(false);

    /* ---- prism 亮主题(frost/golden): 同一套 shared 叠加规则, 两亮主题逐主题现读令牌真值 ---- */
    if (skin === 'prism') {
      await page.evaluate(() => /** @type {any} */ (window).AutoQbRowLang.set('flat'));
      await expect.poll(() => page.evaluate(() => document.documentElement.getAttribute('data-rowlang')), { timeout: 5_000 }).toBe('flat');

      for (const theme of ['frost', 'golden']) {
        await page.evaluate((/** @type {string} */ t) => /** @type {any} */ (window).AutoQbTheme.set(t), theme);
        await expect.poll(() => page.evaluate(() => document.documentElement.getAttribute('data-theme')), {
          message: `切主题 ${theme} 未落 data-theme`, timeout: 5_000,
        }).toBe(theme);

        const lightTint = (await probeBg(page, TINT_EXPR('2'))).bg;
        const lightHover = await probeBg(page, 'var(--rl-hover-overlay)');
        const lightSel = await probeBg(page, 'var(--rl-sel-overlay)');
        expect(lightTint, `[${theme}] 亮主题 tint 应区别于 --bg 底色`).not.toBe((await probeBg(page, 'var(--bg)')).bg);
        const stLight = await awaitRowStable(page, hHit);
        expect(stLight.bg, `[${theme}] 亮主题静止态: 标识 tint 应接管行底`).toBe(lightTint);
        expect(stLight.firstBg, `[${theme}] 亮主题静止态: 首格应与行板同 tint`).toBe(lightTint);

        // hover 叠加(亮主题分支): 标识通道仍在 + 叠加态可辨
        expect(await hoverRow(page, hCtrl), `[${theme}] 指针未能落在对照行内`).toBe(true);
        await expect.poll(async () => (await pollRow(page, hCtrl))?.hovered, { timeout: 5_000 }).toBe(true);
        const lcHover = await awaitRowStable(page, hCtrl);
        expect(await hoverRow(page, hHit), `[${theme}] 指针未能落在命中行内`).toBe(true);
        await expect.poll(async () => (await pollRow(page, hHit))?.hovered, { timeout: 5_000 }).toBe(true);
        const lhHover = await awaitRowStable(page, hHit);
        expect(lhHover.bg, `[${theme}] hover 后 --vmk-fill 常驻`).toBe(lightTint);
        expect(lhHover.firstBg, `[${theme}] hover 后首格 --vmk-fill 常驻`).toBe(lightTint);
        expect(lhHover.img, `[${theme}] hover 半透明叠加`).toContain(lightHover.bg);
        expect(maxChannelDiff(rowBgRgb(lhHover), rowBgRgb(stLight)), `[${theme}] hover 叠加可辨`).toBeGreaterThanOrEqual(4);
        expect(maxChannelDiff(rowBgRgb(lhHover), rowBgRgb(lcHover)), `[${theme}] hover 叠加后标识通道仍在`).toBeGreaterThanOrEqual(10);
        await page.mouse.move(5, 5);

        // 选中叠加(亮主题分支)
        await ctrlClickRow(page, hCtrl);
        await expect.poll(async () => (await pollRow(page, hCtrl))?.selected, { message: `[${theme}] Ctrl+click 未能选中对照行`, timeout: 5_000 }).toBe(true);
        await page.mouse.move(5, 5);
        await expect.poll(async () => (await pollRow(page, hCtrl))?.hovered, { timeout: 5_000 }).toBe(false);
        const lcSel = await awaitRowStable(page, hCtrl);
        await ctrlClickRow(page, hHit);
        await expect.poll(async () => (await pollRow(page, hHit))?.selected, { message: `[${theme}] Ctrl+click 未能选中命中行`, timeout: 5_000 }).toBe(true);
        await page.mouse.move(5, 5);
        await expect.poll(async () => (await pollRow(page, hHit))?.hovered, { timeout: 5_000 }).toBe(false);
        const lhSel = await awaitRowStable(page, hHit);
        expect(lhSel.bg, `[${theme}] 选中态 --vmk-fill 常驻`).toBe(lightTint);
        expect(lhSel.firstBg, `[${theme}] 选中态首格 --vmk-fill 常驻`).toBe(lightTint);
        expect(lhSel.img, `[${theme}] 选中半透明叠加`).toContain(lightSel.bg);
        expect(maxChannelDiff(rowBgRgb(lhSel), rowBgRgb(stLight)), `[${theme}] 选中叠加可辨`).toBeGreaterThanOrEqual(4);
        expect(maxChannelDiff(rowBgRgb(lhSel), rowBgRgb(lcSel)), `[${theme}] 选中叠加后标识通道仍在`).toBeGreaterThanOrEqual(10);
        expect(lhSel.barOpacity, `[${theme}] 选中左条应在场`).toBe('1');

        // 反选复位: 亮主题 tint 回归
        await ctrlClickRow(page, hCtrl);
        await expect.poll(async () => (await pollRow(page, hCtrl))?.selected, { timeout: 5_000 }).toBe(false);
        await ctrlClickRow(page, hHit);
        await expect.poll(async () => (await pollRow(page, hHit))?.selected, { timeout: 5_000 }).toBe(false);
        await page.mouse.move(5, 5);
        await expect.poll(async () => (await pollRow(page, hHit))?.img, { message: `[${theme}] 反选后叠层未撤`, timeout: 5_000 }).toBe('none');
        await expect.poll(async () => (await pollRow(page, hHit))?.bg, { message: `[${theme}] 反选后亮主题 tint 未回归`, timeout: 5_000 }).toBe(lightTint);
      }
    }
  });

  /* ========================================================================
   * §3. 可选档 band(分段色带): 多命中出 linear-gradient, 单命中不变; 偏好落 localStorage
   * ======================================================================== */
  test(`[${skin}] 呈现档 band(可选档): 多命中分段色带 + 单命中不变 + 偏好落 localStorage`, async ({ page }) => {
    collectRuntimeErrors(page);
    if (skin === 'prism') await presetLocal(page, 'autoqb.ui.theme', 'ocean');
    await stubMarkers(page, MARKERS);
    await openTorrents(page, skin);
    const hs = await injectRoles(page);
    const [hSingle, hMulti, , , hCat] = hs;
    await expect.poll(async () => (await pollRow(page, hMulti))?.cls.includes('vmk-on'), { timeout: 15_000 }).toBe(true);

    const tint2 = (await probeBg(page, TINT_EXPR('2'))).bg;
    const tint1 = (await probeBg(page, TINT_EXPR('1'))).bg;
    expect(await readInst(page, 'vm.vmkRenderMode()'), '默认呈现档应为 single(保守档)').toBe('single');
    expect(await page.evaluate(() => document.documentElement.getAttribute('data-vmk-render')), '默认 html[data-vmk-render] 应 single').toBe('single');

    // 切 band(写 state + localStorage + html 属性; 写链 UI 路径由 §6 设置页 select 承担)
    await withVm(page, "vm.vmkSetRenderMode('band');");
    await expect.poll(() => readInst(page, 'vm.vmkRenderMode()'), { message: 'vm.vmkRenderMode 未切到 band', timeout: 5_000 }).toBe('band');
    expect(await page.evaluate((/** @type {string} */ k) => localStorage.getItem(k), PREF_KEY), 'band 偏好应落 localStorage 单键').toBe('band');
    expect(await page.evaluate(() => document.documentElement.getAttribute('data-vmk-render')), 'band 偏好应同步 html[data-vmk-render]').toBe('band');

    // 多命中行(hMulti = 特殊+待删+在追): 分段色带 (linear-gradient), 行板与吸左首格同表达式
    await expect.poll(async () => (await pollRow(page, hMulti))?.img.startsWith('linear-gradient('), {
      message: 'band 档多命中行未出分段色带 backgroundImage', timeout: 5_000,
    }).toBe(true);
    const rMulti = await awaitRowStable(page, hMulti);
    expect(rMulti.fill.startsWith('linear-gradient(90deg,'), `--vmk-fill 应为 90deg 分段色带: ${rMulti.fill}`).toBe(true);
    expect(rMulti.img.startsWith('linear-gradient(')).toBe(true);
    expect(rMulti.img, '吸左首格与行板应同一色带表达式(几何对齐)').toBe(rMulti.firstImg);
    expect(rMulti.bg, '色带档行板 backgroundColor 应与首格相等').toBe(rMulti.firstBg);
    expect(rMulti.bg, '色带档不应再落单色 tint 底').not.toBe(tint2);

    // 单命中行 band 档等同于 single(不变)
    const rSingle = await awaitRowStable(page, hSingle);
    expect(rSingle.fill).toBe(TINT_EXPR('2'));
    expect(rSingle.bg).toBe(tint2);
    expect(rSingle.firstBg).toBe(tint2);
    expect(rSingle.img).toBe('none');
    const rCat = await awaitRowStable(page, hCat);
    expect(rCat.bg).toBe(tint1);
    expect(rCat.img).toBe('none');
  });

  /* ========================================================================
   * §4. 零配置(缺键回落预置) / 清空映射(显式空列表) = 零视觉变化 + 零行为变化
   * ======================================================================== */
  test(`[${skin}] 零配置/清空映射: 零视觉变化 + 零行为变化`, async ({ page }) => {
    collectRuntimeErrors(page);
    const domProbe = () => page.evaluate(() => ({
      on: document.querySelectorAll('.group-row.vmk-on').length,
      tips: document.querySelectorAll('.group-row[data-aq-tip]').length,
      marks: document.querySelectorAll('.group-row .tag-chip.vmk-mark, .group-row .cat-chip.vmk-mark').length,
      fills: Array.from(document.querySelectorAll('.group-row')).filter((el) => el.style.getPropertyValue('--vmk-fill')).length,
      rows: document.querySelectorAll('.torrent-row').length,
    }));

    // ---- 缺键: /api/config 树无 web.visual_markers -> 渲染读侧回落 schema constants 预置(6 项)
    await openTorrents(page, skin);
    await expect.poll(() => readInst(page, 'vm.vmkCompiled().items.length'), {
      message: '缺 web.visual_markers 时应回落系统预置 6 项', timeout: 15_000,
    }).toBe(6);
    // 预置 6 项全是 tag 映射(待删/特殊/在追/珍藏/暂缓/看过), 合成种子标签池不含这些值 -> 一命中都没有
    // 轮询只断言三项零值(行数随虚拟窗口波动, 不能在 poll 期望对象里 await 冻结); 行数样本另断言
    await expect.poll(async () => {
      const d = await domProbe();
      return { on: d.on, tips: d.tips, marks: d.marks, fills: d.fills };
    }, { message: '预置映射不该命中合成种子(样本自证前提破了)', timeout: 10_000 })
      .toEqual({ on: 0, tips: 0, marks: 0, fills: 0 });
    const dflt = await domProbe();
    expect(dflt.rows, '种子行应有可见样本').toBeGreaterThan(0);
    expect(dflt.rows, '轮询通过后行数应与当前渲染种子行数一致').toBe(await page.locator('.torrent-row').count());

    // 零行为变化: 普通点击行照常落键盘光标 .kb-cursor(不选中、不弹抽屉)
    const box = await page.locator('.torrent-row').first().boundingBox();
    expect(box, '首行取不到行盒').not.toBeNull();
    await page.mouse.click(/** @type {any} */ (box).x + 8, /** @type {any} */ (box).y + /** @type {any} */ (box).height / 2);
    await expect.poll(() => page.evaluate(() =>
      document.querySelectorAll('.torrent-row.kb-cursor').length), { message: '零配置下点击行未落 .kb-cursor(行为变化?)', timeout: 5_000 }).toBeGreaterThan(0);
    expect(await page.evaluate(() => document.querySelectorAll('.torrent-row.selected').length), '普通点击不应选中行').toBe(0);

    // ---- 清空映射: 显式 markers: [] -> 编译 0 项; 重载后仍零视觉变化
    await stubMarkers(page, []);
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 30_000 });
    await expect.poll(() => readInst(page, 'vm.vmkCompiled().items.length'), {
      message: '显式 markers: [] 应清空映射(0 项)', timeout: 15_000,
    }).toBe(0);
    const cleared = await domProbe();
    expect(cleared.on, '清空映射后不应有任何标识行').toBe(0);
    expect(cleared.tips).toBe(0);
    expect(cleared.marks, '清空映射后不应有任何 chip 流光').toBe(0);
    expect(cleared.fills).toBe(0);
    expect(cleared.rows, '种子行应有可见样本').toBeGreaterThan(0);
    // 清空后点击行为照常
    const box2 = await page.locator('.torrent-row').first().boundingBox();
    await page.mouse.click(/** @type {any} */ (box2).x + 8, /** @type {any} */ (box2).y + /** @type {any} */ (box2).height / 2);
    await expect.poll(() => page.evaluate(() => document.querySelectorAll('.torrent-row.kb-cursor').length), { timeout: 5_000 }).toBeGreaterThan(0);
    expect(await page.evaluate(() => document.querySelectorAll('.torrent-row.selected').length)).toBe(0);
  });

  /* ========================================================================
   * §4b. 组页组行(主表先行的另一半): 成员聚合 -> 部分命中弱化 / 全命中满强度 /「(部分成员)」浮层
   *      + hover/选中让位(组行同口径)
   * ======================================================================== */
  test(`[${skin}] 组页组行: 成员聚合(部分命中弱化/全命中)底色 + 共同 chip 流光 + hover/选中半透明叠加`, async ({ page }) => {
    collectRuntimeErrors(page);
    if (skin === 'prism') await presetLocal(page, 'autoqb.ui.theme', 'ocean');
    await stubMarkers(page, MARKERS);
    // 默认落点即组页(viewMode 初值 groups): 不切页签, 直接验收 .group-row[data-table="group"]
    await openApp(page, skin);
    await expect(page.locator('.group-row[data-table="group"]').first()).toBeVisible({ timeout: 15_000 });
    const { kPart, kFull, kZero } = await injectGroupRoles(page);

    await expect.poll(async () => {
      const r = await readGroupRow(page, kPart);
      const cls = r ? r.cls.split(/\s+/) : [];
      return cls.includes('vmk-on') && cls.includes('vmk-part');
    }, { message: '部分命中组行未同挂 vmk-on+vmk-part(组行聚合绑定断了?)', timeout: 15_000 }).toBe(true);

    const tint2Part = (await probeBg(page, TINT_EXPR('2', true))).bg;
    const tint2Full = (await probeBg(page, TINT_EXPR('2', false))).bg;
    const base = (await probeBg(page, 'var(--bg)')).bg;
    expect(tint2Part, '弱化权重 tint 应区别于满强度 tint(部分命中弱化呈现)').not.toBe(tint2Full);
    expect(tint2Part).not.toBe(base);

    // ---- 部分命中组(kPart: 成员 A 带 HHan + 全员 Movies): 特殊部分命中(主标识, 弱化) + 待删全命中
    const rPart = await awaitGroupRowStable(page, kPart);
    expect(rPart.cls.split(/\s+/)).toEqual(expect.arrayContaining(['vmk-on', 'vmk-part']));
    expect(rPart.fill, '部分命中主标识应走弱化权重 --vmk-tint-w-part').toBe(TINT_EXPR('2', true));
    expect(rPart.bg, '部分命中组行底色 != 弱化权重现算 color-mix').toBe(tint2Part);
    expect(rPart.firstBg, '组行吸左首格应与行板同填 --vmk-fill').toBe(tint2Part);
    expect(rPart.img).toBe('none');
    expect(rPart.tip, '视觉标识行 tooltip 应已移除').toBeNull();
    // D6: kPart 共同标签为空(部分命中由 .vmk-part 表达), 共同分类 Movies 命中 -> 槽 1 流光
    const groupKeyAttr = (/** @type {string} */ k) => `.group-row[data-table="group"]${attrSel('data-key', k)}`;
    await expectRowChipMarks(page, groupKeyAttr(kPart), { Movies: '1' });

    // 悬停部分命中组行不再弹视觉标识浮层
    expect(await hoverGroupRow(page, kPart), '指针未能落在部分命中组行内').toBe(true);
    await expect(page.locator('.aq-tip'), '视觉标识组行悬停不应弹出标识浮层').toHaveCount(0, { timeout: 1_000 });
    await page.mouse.move(5, 5);

    // ---- 全命中组(kFull: 全员 HHan): vmk-on 不带 vmk-part, 满强度权重, 共同标签 HHan 流光
    const rFull = await awaitGroupRowStable(page, kFull);
    expect(rFull.cls.split(/\s+/)).toContain('vmk-on');
    expect(rFull.cls.split(/\s+/)).not.toContain('vmk-part');
    expect(rFull.fill).toBe(TINT_EXPR('2'));
    expect(rFull.bg).toBe(tint2Full);
    expect(rFull.firstBg).toBe(tint2Full);
    expect(rFull.tip, '视觉标识行 tooltip 应已移除').toBeNull();
    await expectRowChipMarks(page, groupKeyAttr(kFull), { TV: null });

    // ---- 零命中组(kZero): 零类/零填充/零浮层/零流光/原行底
    const rZero = await awaitGroupRowStable(page, kZero);
    expect(rZero.cls.split(/\s+/)).not.toContain('vmk-on');
    expect(rZero.fill).toBe('');
    expect(rZero.tip).toBeNull();
    expect(rZero.bg).toBe(base);
    expect((await readRowChips(page, groupKeyAttr(kZero))).some((c) => c.cls.includes('vmk-mark'))).toBe(false);

    // ---- D16 叠加态(组行同口径): --vmk-fill 常驻, hover / 选中以半透明层叠加而非替换
    const hoverOverlay = await probeBg(page, 'var(--rl-hover-overlay)');
    const selOverlay = await probeBg(page, 'var(--rl-sel-overlay)');
    expect(await hoverGroupRow(page, kZero), '指针未能落在零命中对照组行内').toBe(true);
    await expect.poll(async () => (await readGroupRow(page, kZero))?.hovered, { timeout: 5_000 }).toBe(true);
    const ctrlHover = await awaitGroupRowStable(page, kZero);
    expect(await hoverGroupRow(page, kPart), '指针未能落在部分命中组行内').toBe(true);
    await expect.poll(async () => (await readGroupRow(page, kPart))?.hovered, { timeout: 5_000 }).toBe(true);
    const hitHover = await awaitGroupRowStable(page, kPart);
    expect(hitHover.bg, '组行 hover 后部分命中 --vmk-fill 仍常驻').toBe(tint2Part);
    expect(hitHover.firstBg, '组行 hover 首格部分命中 --vmk-fill 仍常驻').toBe(tint2Part);
    expect(hitHover.img, '组行 hover 应为半透明叠加层').toContain(hoverOverlay.bg);
    expect(hitHover.firstImg, '组行 hover 首格应与行板同款叠加').toBe(hitHover.img);
    expect(maxChannelDiff(rowBgRgb(hitHover), rowBgRgb(rPart)), '组行 hover 叠加后应与静止态可辨').toBeGreaterThanOrEqual(4);
    expect(maxChannelDiff(rowBgRgb(hitHover), rowBgRgb(ctrlHover)), '组行 hover 叠加后标识通道仍在(与零命中对照可辨)')
      .toBeGreaterThanOrEqual(10);
    await page.mouse.move(5, 5);

    await ctrlClickGroupRow(page, kZero);
    await expect.poll(async () => (await readGroupRow(page, kZero))?.selected, { message: 'Ctrl+click 未能选中对照组', timeout: 5_000 }).toBe(true);
    await page.mouse.move(5, 5);
    await expect.poll(async () => (await readGroupRow(page, kZero))?.hovered, { timeout: 5_000 }).toBe(false);
    const ctrlSel = await awaitGroupRowStable(page, kZero);
    await ctrlClickGroupRow(page, kPart);
    await expect.poll(async () => (await readGroupRow(page, kPart))?.selected, { message: 'Ctrl+click 未能选中部分命中组', timeout: 5_000 }).toBe(true);
    await page.mouse.move(5, 5);
    await expect.poll(async () => (await readGroupRow(page, kPart))?.hovered, { timeout: 5_000 }).toBe(false);
    const hitSel = await awaitGroupRowStable(page, kPart);
    expect(hitSel.bg, '组行选中态 --vmk-fill 仍常驻底').toBe(tint2Part);
    expect(hitSel.firstBg, '组行选中态首格 --vmk-fill 仍常驻底').toBe(tint2Part);
    expect(hitSel.img, '组行选中态应为半透明 accent 叠加(区别于 hover 叠层)').toContain(selOverlay.bg);
    expect(hitSel.firstImg, '组行选中态首格应与行板同款叠加').toBe(hitSel.img);
    expect(maxChannelDiff(rowBgRgb(hitSel), rowBgRgb(rPart)), '组行选中叠加后应与静止态可辨').toBeGreaterThanOrEqual(4);
    expect(maxChannelDiff(rowBgRgb(hitSel), rowBgRgb(ctrlSel)), '组行选中叠加后标识通道仍在(与零命中对照可辨)')
      .toBeGreaterThanOrEqual(10);
    expect(hitSel.barOpacity, '组行选中辨识: 左条 --rl-bar-on 应在场').toBe('1');

    // ---- D16 展开/搜索命中叠加(含吸左首格同构): --vmk-fill 常驻, 渐层叠在上 ----
    const expOverlay = await probeBg(page, 'var(--bg-sunken)');
    await page.locator(`.group-row[data-table="group"][data-key="${kFull}"] .g-name`).click({ force: true });
    await expect.poll(async () => (await readGroupRow(page, kFull))?.cls.includes('expanded'), { timeout: 5_000 }).toBe(true);
    const hitExp = await awaitGroupRowStable(page, kFull);
    expect(hitExp.bg, '组行展开态 --vmk-fill 仍常驻底').toBe(tint2Full);
    expect(hitExp.img, '组行展开态应为 --bg-sunken 半透明叠加').toContain(expOverlay.bg);
    expect(hitExp.firstBg, '组行展开态首格 --vmk-fill 仍常驻').toBe(tint2Full);
    expect(hitExp.firstImg, '组行展开态首格应与行板同款叠加').toBe(hitExp.img);
    await page.locator(`.group-row[data-table="group"][data-key="${kFull}"] .g-name`).click({ force: true });
    await expect.poll(async () => !(await readGroupRow(page, kFull))?.cls.includes('expanded'), { timeout: 5_000 }).toBe(true);

    const searchOverlay = await probeBg(page, 'var(--accent-soft)');
    // 组行不由 filters.js 绑 search-hit(仅成员行/show 行绑), 故在真实 .group-row.vmk-on 上现加类
    // 验 CSS 层序: 同步读计算样式, 避免 Vue 重绘复原竞窗。
    const hitSearch = await page.evaluate((k) => {
      const el = Array.from(document.querySelectorAll('.group-row[data-table="group"]'))
        .find((x) => x.getAttribute('data-key') === k);
      if (!el) return null;
      el.classList.add('search-hit');
      const cs = getComputedStyle(el);
      const first = el.firstElementChild;
      const fcs = first ? getComputedStyle(first) : null;
      return { bg: cs.backgroundColor, img: cs.backgroundImage, firstBg: fcs ? fcs.backgroundColor : null, firstImg: fcs ? fcs.backgroundImage : null };
    }, kFull);
    expect(hitSearch, '搜索命中层序探针未找到组行').toBeTruthy();
    expect(hitSearch.bg, '组行 search-hit 态 --vmk-fill 仍常驻底').toBe(tint2Full);
    expect(hitSearch.img, '组行 search-hit 态应为 --accent-soft 渐层叠加').toContain(searchOverlay.bg);
    expect(hitSearch.firstBg, '组行 search-hit 态首格 --vmk-fill 仍常驻').toBe(tint2Full);
    expect(hitSearch.firstImg, '组行 search-hit 态首格应与行板同款叠加').toBe(hitSearch.img);
    await page.evaluate((k) => {
      const el = Array.from(document.querySelectorAll('.group-row[data-table="group"]'))
        .find((x) => x.getAttribute('data-key') === k);
      if (el) el.classList.remove('search-hit');
    }, kFull);
  });
}

/* ==========================================================================
 * §4c. S6 次级行面(prism 深色主题真实渲染): 辅种明细 .member-row、追剧剧行/集行
 *      (部分命中弱化) 与集明细成员行/未识别成员行的 .vmk-on 底色 + 无行浮层
 * ========================================================================== */
test('[prism] 次级行面 · 辅种明细成员行: .member-row.vmk-on 底色/浮层 + 未命中零属性', async ({ page }) => {
  collectRuntimeErrors(page);
  await presetLocal(page, 'autoqb.ui.theme', 'ocean');
  await stubMarkers(page, MARKERS);
  await openApp(page, 'prism');
  await expect(page.locator('.group-row[data-table="group"]').first()).toBeVisible({ timeout: 15_000 });

  // 展开首组 -> 明细成员行(.detail .member-row)
  await page.locator('.group-row[data-table="group"]').first().locator('.g-name').click({ force: true });
  const members = page.locator('.detail .member-row');
  await expect(members.first()).toBeVisible({ timeout: 10_000 });
  expect(await members.count(), '首组展开后应至少渲染 2 条成员行').toBeGreaterThanOrEqual(2);
  const hHit = await members.nth(0).getAttribute('data-hash');
  const hZero = await members.nth(1).getAttribute('data-hash');
  expect(hHit && hZero, '成员行应带 data-hash').toBeTruthy();

  // hHit: tag HHan -> 特殊(槽 2 满强度); hZero: 默认 TV 无标签 -> 零命中
  await injectRolesByHash(page, { [/** @type {string} */ (hHit)]: { tags: ['HHan'], category: 'TV' } });
  await page.mouse.move(5, 5);
  const tint2 = (await probeBg(page, TINT_EXPR('2'))).bg;

  await expectSubRow(page, '.detail .member-row', 'data-hash', /** @type {string} */ (hHit), {
    on: true, part: false, fill: TINT_EXPR('2'), bg: tint2, img: 'none', tip: null,
  });
  await expectRowChipMarks(page, `.detail .member-row${attrSel('data-hash', /** @type {string} */ (hHit))}`, { TV: null });
  await expectSubRow(page, '.detail .member-row', 'data-hash', /** @type {string} */ (hZero), {
    on: false, part: false, fill: '', tip: null,
  });

  // 悬停命中成员行不再弹视觉标识浮层
  expect(await hoverAnyRow(page, '.detail .member-row', 'data-hash', /** @type {string} */ (hHit)), '指针未能落在命中成员行内').toBe(true);
  await expect(page.locator('.aq-tip'), '辅种明细成员行悬停不应弹出标识浮层').toHaveCount(0, { timeout: 1_000 });

  // D16 叠加态: 成员行 hover 保留 --vmk-fill, 半透明叠加层在上, 移开后恢复 none
  const hoverOverlay = await probeBg(page, 'var(--rl-hover-overlay)');
  await expect.poll(async () => (await readAnyRow(page, '.detail .member-row', 'data-hash', /** @type {string} */ (hHit)))?.hovered, { timeout: 5_000 }).toBe(true);
  const hitHover = await readAnyRow(page, '.detail .member-row', 'data-hash', /** @type {string} */ (hHit));
  expect(hitHover.bg, '成员行 hover 后 --vmk-fill 仍常驻底').toBe(tint2);
  expect(hitHover.img, '成员行 hover 应为半透明叠加层').toContain(hoverOverlay.bg);
  await page.mouse.move(5, 5);
  await expectSubRow(page, '.detail .member-row', 'data-hash', /** @type {string} */ (hHit), {
    on: true, part: false, fill: TINT_EXPR('2'), bg: tint2, img: 'none', tip: null,
  });

  // D16 选中/半选叠加: 成员行 Ctrl+click 选中后 --vmk-fill 常驻, --rl-sel-overlay 叠层在上; 反选恢复 none
  const selOverlay = await probeBg(page, 'var(--rl-sel-overlay)');
  await ctrlClickAnyRow(page, '.detail .member-row', 'data-hash', /** @type {string} */ (hHit));
  await expect.poll(async () => (await readAnyRow(page, '.detail .member-row', 'data-hash', /** @type {string} */ (hHit)))?.selected, { timeout: 5_000 }).toBe(true);
  await page.mouse.move(5, 5);
  const hitSel = await readAnyRow(page, '.detail .member-row', 'data-hash', /** @type {string} */ (hHit));
  expect(hitSel.bg, '成员行选中后 --vmk-fill 仍常驻底').toBe(tint2);
  expect(hitSel.img, '成员行选中应为 --rl-sel-overlay 半透明叠加').toContain(selOverlay.bg);
  await ctrlClickAnyRow(page, '.detail .member-row', 'data-hash', /** @type {string} */ (hHit));
  await expect.poll(async () => (await readAnyRow(page, '.detail .member-row', 'data-hash', /** @type {string} */ (hHit)))?.selected, { timeout: 5_000 }).toBe(false);
  await page.mouse.move(5, 5);
  await expectSubRow(page, '.detail .member-row', 'data-hash', /** @type {string} */ (hHit), {
    on: true, part: false, fill: TINT_EXPR('2'), bg: tint2, img: 'none', tip: null,
  });

  // D16 search-hit 叠加: --accent-soft 渐层叠在 --vmk-fill 之上, 移除类后恢复 none
  const searchOverlay = await probeBg(page, 'var(--accent-soft)');
  const hitSearch = await page.evaluate((h) => {
    const el = Array.from(document.querySelectorAll('.detail .member-row')).find((x) => x.getAttribute('data-hash') === h);
    if (!el) return null;
    el.classList.add('search-hit');
    const cs = getComputedStyle(el);
    return { bg: cs.backgroundColor, img: cs.backgroundImage };
  }, /** @type {string} */ (hHit));
  expect(hitSearch, '成员行 search-hit 层序探针未找到行').toBeTruthy();
  expect(hitSearch.bg, '成员行 search-hit 态 --vmk-fill 仍常驻底').toBe(tint2);
  expect(hitSearch.img, '成员行 search-hit 态应为 --accent-soft 渐层叠加').toContain(searchOverlay.bg);
  await page.evaluate((h) => {
    const el = Array.from(document.querySelectorAll('.detail .member-row')).find((x) => x.getAttribute('data-hash') === h);
    if (el) el.classList.remove('search-hit');
  }, /** @type {string} */ (hHit));
  await expectSubRow(page, '.detail .member-row', 'data-hash', /** @type {string} */ (hHit), {
    on: true, part: false, fill: TINT_EXPR('2'), bg: tint2, img: 'none', tip: null,
  });
});

test('[prism] 次级行面 · 追剧剧行/集行部分命中弱化 + 集明细/未识别成员行', async ({ page }) => {
  collectRuntimeErrors(page);
  await presetLocal(page, 'autoqb.ui.theme', 'ocean');
  await stubMarkers(page, MARKERS);
  await openApp(page, 'prism');
  await tab(page, 'shows').click();
  await expect(page.locator('.show-row').first()).toBeVisible({ timeout: 30_000 });

  // 取真实渲染的首剧数据(按 data-key 反查 vm.shows.list, 不假设列表序)
  const showKey = await page.locator('.show-row').first().getAttribute('data-key');
  expect(showKey, '剧行应带 data-key').toBeTruthy();
  const info = /** @type {{ key: string, eps: { season: number | null, epKeyStr: string, members: string[] }[], allHashes: string[] }} */ (await readInst(page, `(() => {
    const s = (vm.shows.list || []).find((x) => x.key === ${JSON.stringify(showKey)});
    if (!s) return null;
    const eps = [];
    const all = [];
    const seen = new Set();
    for (const sn of s.seasons) {
      for (const e of sn.episodes) {
        eps.push({ season: (sn.season === null || sn.season === undefined) ? null : sn.season, epKeyStr: e.key.join('-'), members: e.members.slice() });
        for (const h of e.members) if (!seen.has(h)) { seen.add(h); all.push(h); }
      }
    }
    return { key: s.key, eps, allHashes: all };
  })()`));
  expect(info, '首剧数据不可读').toBeTruthy();
  const multiEps = info.eps.filter((e) => e.members.length >= 2);
  expect(multiEps.length, '首剧应至少有 2 集且每集 >= 2 成员(合成种子数据前提)').toBeGreaterThanOrEqual(2);
  const epPart = multiEps[0];
  const epFull = multiEps[1];
  const used = new Set([...epPart.members, ...epFull.members]);
  const uHash = info.allHashes.find((h) => !used.has(h));
  expect(uHash, '首剧应存在第三成员用于未识别行').toBeTruthy();

  // 角色: epPart 首成员 HHan(部分命中); epFull 全员 HHan(全命中); uHash 分类 Movies(未识别行命中待删)
  /** @type {Record<string, { tags: string[], category: string }>} */
  const roles = { [epPart.members[0]]: { tags: ['HHan'], category: 'TV' } };
  for (const h of epFull.members) roles[h] = { tags: ['HHan'], category: 'TV' };
  roles[/** @type {string} */ (uHash)] = { tags: [], category: 'Movies' };
  await injectRolesByHash(page, roles, /** @type {string} */ (uHash));
  await page.mouse.move(5, 5);

  const tint2Part = (await probeBg(page, TINT_EXPR('2', true))).bg;
  const tint2Full = (await probeBg(page, TINT_EXPR('2', false))).bg;
  const tint1 = (await probeBg(page, TINT_EXPR('1'))).bg;
  expect(tint2Part, '弱化权重 tint 应区别于满强度 tint').not.toBe(tint2Full);

  // 1) 剧行: 成员聚合部分命中(特殊 + 待删均部分) -> vmk-on + vmk-part + 弱化底色, 无行浮层
  await expectSubRow(page, '.show-row', 'data-key', /** @type {string} */ (showKey), {
    on: true, part: true, fill: TINT_EXPR('2', true), bg: tint2Part, img: 'none', firstBg: tint2Part, tip: null,
  });
  expect(await hoverAnyRow(page, '.show-row', 'data-key', /** @type {string} */ (showKey)), '指针未能落在剧行内').toBe(true);
  await expect(page.locator('.aq-tip'), '视觉标识剧行悬停不应弹出标识浮层').toHaveCount(0, { timeout: 1_000 });
  await page.mouse.move(5, 5);

  // 展开剧行 -> 集行(.ep-row): epPart 部分命中弱化 / epFull 全命中满强度
  await page.locator(`.show-row${attrSel('data-key', /** @type {string} */ (showKey))}`).locator('.g-name').click({ force: true });
  await expect(page.locator('.ep-row').first()).toBeVisible({ timeout: 10_000 });
  const partId = showEpRowId(/** @type {string} */ (showKey), epPart.season, epPart.epKeyStr);
  const fullId = showEpRowId(/** @type {string} */ (showKey), epFull.season, epFull.epKeyStr);
  await expectSubRow(page, '.ep-row', 'data-key', partId, {
    on: true, part: true, fill: TINT_EXPR('2', true), bg: tint2Part, img: 'none', firstBg: tint2Part, tip: null,
  });
  await expectSubRow(page, '.ep-row', 'data-key', fullId, {
    on: true, part: false, fill: TINT_EXPR('2'), bg: tint2Full, img: 'none', firstBg: tint2Full, tip: null,
  });

  // 2) 集明细: 展开 epPart -> 命中成员行(vmk-on 满强度 + HHan 槽 2 流光) + 未命中成员行(零属性)
  await page.locator(`.ep-row${attrSel('data-key', partId)}`).locator('.ep-name').click({ force: true });
  await expect(page.locator('.detail .member-row').first()).toBeVisible({ timeout: 10_000 });
  await expectSubRow(page, '.detail .member-row', 'data-hash', epPart.members[0], {
    on: true, part: false, fill: TINT_EXPR('2'), bg: tint2Full, img: 'none', tip: null,
  });
  await expectRowChipMarks(page, `.detail .member-row${attrSel('data-hash', epPart.members[0])}`, { TV: null });
  await expectSubRow(page, '.detail .member-row', 'data-hash', epPart.members[1], {
    on: false, part: false, fill: '', tip: null,
  });

  // 3) 未识别成员行(.unrecognized-row): 展开后命中分类 Movies -> 待删(槽 1)满强度, 无行浮层
  await expect(page.locator('.unrecognized-head')).toHaveCount(1, { timeout: 10_000 });
  if (!(await readInst(page, 'vm.unrecognizedOpen'))) await page.locator('.unrecognized-head').click();
  await expectSubRow(page, '.unrecognized-row', '', '', {
    on: true, part: false, fill: TINT_EXPR('1'), bg: tint1, img: 'none', tip: null,
  });
  // 落点走行左内边距(子节点 .m-site/.m-name 自带 title 浮层, 中心落点会命中内层 title 提示)
  const uBox = await page.locator('.unrecognized-row').first().boundingBox();
  expect(uBox, '未识别成员行取不到行盒').not.toBeNull();
  await page.mouse.move(/** @type {any} */ (uBox).x + 2, Math.min(Math.max(/** @type {any} */ (uBox).y + /** @type {any} */ (uBox).height / 2, 8), 880));
  await expect(page.locator('.aq-tip'), '视觉标识未识别成员行悬停不应弹出标识浮层').toHaveCount(0, { timeout: 1_000 });
  await page.mouse.move(5, 5);
});

/* ==========================================================================
 * §5. prism 五主题逐主题取色通道: 现读 --vmk-* 真值 + 行底色随主题变(不写死色值)
 * ========================================================================== */
test.describe('prism 五主题逐主题取色通道', () => {
  installRuntimeErrorGuard(test);

  test('[prism] 五主题逐一现读 --vmk-* 真值, 行底色 = 该主题现算 color-mix', async ({ page }) => {
    collectRuntimeErrors(page);
    await stubMarkers(page, MARKERS);
    await openTorrents(page, 'prism');
    const hs = await injectRoles(page);
    const [hSingle, , , , , hZero2] = hs;
    await expect.poll(async () => (await pollRow(page, hSingle))?.cls.includes('vmk-on'), { timeout: 15_000 }).toBe(true);

    /** @type {string[]} */
    const signatures = [];
    /** @type {string[]} */
    const rowBgs = [];
    /** @type {string[]} */
    const weightSigs = [];
    /** @type {number[]} 逐主题六枚 tint 最小两两通道差(S4 核色证据) */
    const channelMins = [];

    for (const theme of PRISM_THEMES) {
      await page.evaluate((/** @type {string} */ th) => /** @type {any} */ (window).AutoQbTheme.set(th), theme);
      await expect.poll(() => page.evaluate(() => document.documentElement.getAttribute('data-theme')), {
        message: `切主题 ${theme} 未落 data-theme`, timeout: 5_000,
      }).toBe(theme);

      const t = await readTokenText(page);
      for (const n of VMK_TOKENS) {
        expect(t[n], `[${theme}] 缺令牌 ${n}(逐主题取色通道断)`).toBeTruthy();
        expect(t[n].includes('var('), `[${theme}] 令牌 ${n} 未解成真值: ${t[n]}`).toBe(false);
      }
      const wf = parseFloat(t['--vmk-tint-w']);
      const wp = parseFloat(t['--vmk-tint-w-part']);
      expect(t['--vmk-tint-w'].endsWith('%') && t['--vmk-tint-w-part'].endsWith('%'), `[${theme}] 权重应为百分比`).toBe(true);
      expect(wf > 0 && wp > 0 && wp < wf && wf <= 100, `[${theme}] 权重结构应 0 < part < full <= 100: ${wf}/${wp}`).toBe(true);
      weightSigs.push(`${t['--vmk-tint-w']}|${t['--vmk-tint-w-part']}`);

      // 六枚槽位在该主题下逐一解得开且互异(含 color-mix 派生槽 6)
      const slots = await probeSlots(page);
      expect(new Set(slots).size, `[${theme}] 六枚槽位应解出六枚互异颜色: ${slots.join(' / ')}`).toBe(6);
      signatures.push(slots.join('|'));

      /* S4 通道比对(现读该主题真值, 零写死色值):
       * - 六枚 tint 两两最大单通道差 >= 10(六色两两可辨; 亮/暗同口径)
       * - tint 对 --bg >= 20(静止态标识本色可辨)
       * - D16 叠加: 六枚 tint 逐枚经 hover / 选中半透明叠加后仍与叠加后 --bg 差 >= 10,
       *   且叠加态与静止态可辨 >= 4, hover / 选中叠加彼此可辨 >= 4;
       *   零命中对照行现量证明叠加层在该主题真生效。 */
      const tints = await collectTintRgbs(page);
      const baseRgb = parseRgba((await probeBg(page, 'var(--bg)')).bg);
      const hoverOverlay = parseRgba((await probeBg(page, 'var(--rl-hover-overlay)')).bg);
      const selOverlay = parseRgba((await probeBg(page, 'var(--rl-sel-overlay)')).bg);
      expect(await hoverRow(page, hZero2), `[${theme}] 指针未能落在零命中对照行内`).toBe(true);
      await expect.poll(async () => (await pollRow(page, hZero2))?.hovered, { timeout: 5_000 }).toBe(true);
      const hoverRgb = rowBgRgb(await awaitRowStable(page, hZero2));
      expect(maxChannelDiff(hoverRgb, baseRgb), `[${theme}] 零命中对照行 hover 叠层未生效`).toBeGreaterThanOrEqual(4);
      await page.mouse.move(5, 5);
      await ctrlClickRow(page, hZero2);
      await expect.poll(async () => (await pollRow(page, hZero2))?.selected, { message: `[${theme}] Ctrl+click 未能选中对照行`, timeout: 5_000 }).toBe(true);
      await page.mouse.move(5, 5);
      await expect.poll(async () => (await pollRow(page, hZero2))?.hovered, { timeout: 5_000 }).toBe(false);
      const selRow = await awaitRowStable(page, hZero2);
      if (theme === 'frost' || theme === 'golden') {
        expect(selRow.img, `[${theme}] 亮主题选中底应带 sel-bg 渐变叠层(通道合成必须吃 img 而非只看 backgroundColor)`).toContain('linear-gradient');
      }
      const selRgb = rowBgRgb(selRow);
      expect(maxChannelDiff(selRgb, baseRgb), `[${theme}] 零命中对照行选中叠层未生效`).toBeGreaterThanOrEqual(4);
      await ctrlClickRow(page, hZero2);
      await expect.poll(async () => (await pollRow(page, hZero2))?.selected, { message: `[${theme}] Ctrl+click 未能取消对照行选中`, timeout: 5_000 }).toBe(false);
      await page.mouse.move(5, 5);
      const minPairDiff = assertTintPaletteSeparation(tints, baseRgb, `[${theme}]`);
      assertTintStateSeparation(tints, baseRgb, hoverOverlay, selOverlay, `[${theme}]`);
      channelMins.push(minPairDiff);

      // 行底色 = 该主题现算 color-mix (槽 2, 现读权重, 现读 --bg)
      const tint2 = (await probeBg(page, TINT_EXPR('2'))).bg;
      const r = await awaitRowStable(page, hSingle);
      expect(r.bg, `[${theme}] 行底色 != 该主题现算 color-mix(--vmk-slot-2, --vmk-tint-w, --bg)`).toBe(tint2);
      expect(r.firstBg, `[${theme}] 首格应与行板同主题 tint`).toBe(tint2);
      expect(r.fill, `[${theme}] --vmk-fill 表达式应走槽位令牌(不写死色值)`).toBe(TINT_EXPR('2'));
      rowBgs.push(r.bg);

      // chip 流光色源逐主题现读: hr-e2e 命中槽 3, ::after 扫光在跑
      const chip = await page.evaluate((h) => {
        const el = document.querySelector(`.torrent-row[data-hash="${h}"] .tag-chip.vmk-mark`);
        if (!el) return null;
        const cs = getComputedStyle(el);
        const d = document.createElement('div');
        d.style.cssText = 'position:fixed;left:-9999px;width:1px;height:1px;pointer-events:none';
        d.style.background = cs.getPropertyValue('--vmk-chip-c');
        document.body.appendChild(d);
        const chipColor = getComputedStyle(d).backgroundColor;
        d.remove();
        return { chipC: cs.getPropertyValue('--vmk-chip-c').trim(), chipColor, anim: getComputedStyle(el, '::after').animationName };
      }, hs[1]);
      // --vmk-chip-c 保留令牌原文本, 与页面现读 --vmk-slot-3 逐字比对; chipColor 走现算 rgb 比对
      expect(chip?.chipC, `[${theme}] chip 流光色源应解出 --vmk-slot-3 真值`).toBe((await readTokenText(page))['--vmk-slot-3']);
      expect(chip?.chipColor, `[${theme}] chip 流光色应解出该主题 --vmk-slot-3 真值`).toBe((await probeBg(page, 'var(--vmk-slot-3)')).bg);
      expect(chip?.anim, `[${theme}] chip 流光 ::after 应是 vmk-chip-sweep`).toBe('vmk-chip-sweep');
    }

    // 逐主题取色通道的硬证据: 五主题槽位签名两两不同 + 行底色五主题两两不同
    expect(new Set(signatures).size, `五主题槽位真值应两两不同(逐主题通道被同一套色顶替?): ${signatures.join(' ## ')}`).toBe(PRISM_THEMES.length);
    expect(new Set(rowBgs).size, `五主题下行底色应两两不同: ${rowBgs.join(' / ')}`).toBe(PRISM_THEMES.length);
    // 亮/暗主题权重在 S4 定稿: 暗 20%/10%, 亮 16%/8%(14-16% 区间), 五主题都必须给出合法百分比结构
    expect(weightSigs.length).toBe(PRISM_THEMES.length);
    expect(channelMins.length, `五主题应逐主题完成通道比对: ${channelMins.join(' / ')}`).toBe(PRISM_THEMES.length);
    expect(Math.min(...channelMins), `五主题最小两两通道差应 >= 10(核色证据: ${channelMins.join(' / ')})`).toBeGreaterThanOrEqual(10);
  });
});

/* ==========================================================================
 * §6. 呈现档偏好真实 UI 路径: 设置 → WebUI 卡 → 视觉标识块 select 切档写 localStorage + html 属性
 * ========================================================================== */
for (const skin of SKINS) {
  test(`[${skin}] 呈现档 select 真实 UI 路径: 设置页切 band/single 写偏好`, async ({ page }) => {
    collectRuntimeErrors(page);
    await openApp(page, skin);
    await page.locator('nav.tabs-right button').first().click();
    await expect(page.locator('.hb-grid .hb-card').first()).toBeVisible({ timeout: 20_000 });
    await page.locator('.hb-card', { hasText: 'WebUI' }).first().click();

    const sel = page.locator('.hb-blk.vmk select.hb-select').first();
    await expect(sel, '「视觉标识」块缺多标识呈现档 select(模板/挂载点断了?)').toBeVisible({ timeout: 15_000 });
    await expect(sel, '默认档应为 single(保守默认)').toHaveValue('single');
    expect(await readInst(page, 'vm.vmkRenderMode()'), '默认 vmkRenderMode 应为 single').toBe('single');

    await sel.selectOption('band');
    await expect.poll(() => page.evaluate((/** @type {string} */ k) => localStorage.getItem(k), PREF_KEY), {
      message: 'UI 切 band 未写 localStorage 偏好键', timeout: 5_000,
    }).toBe('band');
    expect(await page.evaluate(() => document.documentElement.getAttribute('data-vmk-render')), 'UI 切 band 未同步 html[data-vmk-render]').toBe('band');
    expect(await readInst(page, 'vm.vmkRenderMode()'), 'UI 切 band 未写 state.vmkRender').toBe('band');

    await sel.selectOption('single');
    await expect.poll(() => page.evaluate((/** @type {string} */ k) => localStorage.getItem(k), PREF_KEY), {
      message: 'UI 切回 single 未写 localStorage 偏好键', timeout: 5_000,
    }).toBe('single');
    expect(await page.evaluate(() => document.documentElement.getAttribute('data-vmk-render'))).toBe('single');
    expect(await readInst(page, 'vm.vmkRenderMode()')).toBe('single');
  });
}

/* ==========================================================================
 * §7. 呈现档 band 偏好冷启动(boot 读键 -> 首屏像素): 开页前 localStorage 已是 band
 *     (§3 只验运行时切档后的色带; 本条验「预置偏好 -> 首屏即按 band 渲染」的 boot 链路)
 * ========================================================================== */
for (const skin of SKINS) {
  test(`[${skin}] band 偏好冷启动: localStorage 预置 -> 首屏即分段色带 + 设置页 select 读回 band`, async ({ page }) => {
    collectRuntimeErrors(page);
    if (skin === 'prism') await presetLocal(page, 'autoqb.ui.theme', 'ocean');
    await presetLocal(page, PREF_KEY, 'band');
    await stubMarkers(page, MARKERS);
    await openTorrents(page, skin);
    const hs = await injectRoles(page);
    const [hSingle, hMulti] = hs;
    await expect.poll(async () => (await pollRow(page, hMulti))?.cls.includes('vmk-on'), { timeout: 15_000 }).toBe(true);

    // ---- boot 读键: 未经任何运行时切档, html[data-vmk-render] 与 state.vmkRender 开页即 band
    expect(await page.evaluate(() => document.documentElement.getAttribute('data-vmk-render')), '开页前 localStorage=band 时 html[data-vmk-render] 首屏即应 band').toBe('band');
    expect(await readInst(page, 'vm.vmkRenderMode()'), 'band 冷启动 vmkRenderMode 应读回 band').toBe('band');

    // ---- 首屏像素: 多命中行直接是分段色带(不经过运行时切档), 单命中行仍单色 tint
    await expect.poll(async () => (await pollRow(page, hMulti))?.img.startsWith('linear-gradient('), {
      message: 'band 冷启动下多命中行首屏未出分段色带(boot 读键到渲染的链路断了)', timeout: 5_000,
    }).toBe(true);
    const rMulti = await awaitRowStable(page, hMulti);
    expect(rMulti.fill.startsWith('linear-gradient(90deg,'), `band 冷启动 --vmk-fill 应为 90deg 分段色带: ${rMulti.fill}`).toBe(true);
    expect(rMulti.img, 'band 冷启动首屏: 吸左首格与行板应同一色带表达式').toBe(rMulti.firstImg);
    const rSingle = await awaitRowStable(page, hSingle);
    expect(rSingle.fill).toBe(TINT_EXPR('2'));
    expect(rSingle.img).toBe('none');
    expect(rSingle.bg).toBe((await probeBg(page, TINT_EXPR('2'))).bg);

    // ---- 偏好读侧 UI 面: 设置页「视觉标识」块 select 读回 band(与 html 属性/存储同源)
    await page.locator('nav.tabs-right button').first().click();
    await expect(page.locator('.hb-grid .hb-card').first()).toBeVisible({ timeout: 20_000 });
    await page.locator('.hb-card', { hasText: 'WebUI' }).first().click();
    const sel = page.locator('.hb-blk.vmk select.hb-select').first();
    await expect(sel, '冷启动后设置页呈现档 select 应读回 band').toHaveValue('band', { timeout: 15_000 });
    expect(await page.evaluate(() => document.documentElement.getAttribute('data-vmk-render'))).toBe('band');
  });
}

/* ==========================================================================
 * §8. chip 流光契约(27-01-02 计划): 槽位色源现读 / 伪元素分工 / D7 组合态让位 /
 *     prefers-reduced-motion 降级态(四皮肤 + flux HR 左竖线共存)
 * ========================================================================== */
for (const skin of SKINS_ALL) {
  test(`[${skin}] chip 流光: 槽位色源现读 + ::before 留空 + D7 组合态让位 + reduced-motion 降级`, async ({ page }) => {
    collectRuntimeErrors(page);
    if (skin === 'prism') await presetLocal(page, 'autoqb.ui.theme', 'ocean');
    await stubMarkers(page, MARKERS);
    await openTorrents(page, skin);
    const hs = await injectRoles(page);
    const hMulti = hs[1];
    const rowSel = `.torrent-row[data-hash="${hMulti}"]`;
    await expect.poll(async () => (await pollRow(page, hMulti))?.cls.includes('vmk-on'), { timeout: 15_000 }).toBe(true);
    await expectRowChipMarks(page, rowSel, { 'hr-e2e': '3', Movies: '1' });

    // ---- 槽位色源现读: 命中 chip 的 --vmk-chip-c 分别解出该主题 --vmk-slot-N 真值(零写死色值)
    const chipColors = await page.evaluate((sel) => {
      /** @type {Record<string, string>} */
      const out = {};
      for (const el of document.querySelectorAll(`${sel} .tag-chip.vmk-mark, ${sel} .cat-chip.vmk-mark`)) {
        const d = document.createElement('div');
        d.style.cssText = 'position:fixed;left:-9999px;width:1px;height:1px;pointer-events:none';
        d.style.background = getComputedStyle(el).getPropertyValue('--vmk-chip-c');
        document.body.appendChild(d);
        out[(el.textContent || '').trim()] = getComputedStyle(d).backgroundColor;
        d.remove();
      }
      return out;
    }, rowSel);
    for (const [text, slot] of Object.entries({ 'hr-e2e': '3', Movies: '1' })) {
      expect(chipColors[text], `[${skin}] ${text} 流光色源应解出 --vmk-slot-${slot} 真值`).toBe(
        (await probeBg(page, `var(--vmk-slot-${slot})`)).bg
      );
    }
    const pseudo = await page.evaluate((sel) => {
      const el = document.querySelector(`${sel} .tag-chip.vmk-mark`);
      const before = getComputedStyle(el, '::before');
      const after = getComputedStyle(el, '::after');
      return { beforeContent: before.content, beforeAnim: before.animationName, afterAnim: after.animationName, afterDur: after.animationDuration };
    }, rowSel);
    // flux 的 HR 左竖线占用 ::before(content: ""), 其余皮肤 ::before 为 none; 扫光一律不占 ::before
    expect(['none', '""'], `[${skin}] ::before 须留空给 flux HR 左竖线`).toContain(pseudo.beforeContent);
    expect(pseudo.beforeAnim, `[${skin}] ::before 不得承载扫光动画`).toBe('none');
    expect(pseudo.afterAnim, `[${skin}] 扫光走 ::after`).toBe('vmk-chip-sweep');
    expect(pseudo.afterDur, `[${skin}] 扫光周期应 3.6s`).toBe('3.6s');

    // ---- D7 组合态让位(同步快照, 免 Vue 重绘复原): .f-on 底线 / .hr-pending 左竖线 / .hr-excl 无流光
    const combos = await page.evaluate((sel) => {
      const el = document.querySelector(`${sel} .tag-chip.vmk-mark`);
      /** @type {Record<string, any>} */
      const out = {};
      // components.css .tag-chip 对 box-shadow 有 transition, 同步快照须关过渡取最终态而非插值首帧;
      // 该 chip 原本自带 hr-done, 先清 HR 态再逐个叠加, 免 hr-done 与 hr-pending 同现时级联互相覆盖
      const prevTransition = el.style.transition;
      const origClasses = el.className;
      el.style.transition = 'none';
      el.classList.remove('hr-pending', 'hr-done', 'hr-excl');
      const snap = () => {
        const cs = getComputedStyle(el);
        const as = getComputedStyle(el, '::after');
        const bs = getComputedStyle(el, '::before');
        return {
          shadow: cs.boxShadow, bgImage: cs.backgroundImage, bgSize: cs.backgroundSize, bgPos: cs.backgroundPosition,
          afterAnim: as.animationName, afterDisplay: as.display, beforeShadow: bs.boxShadow,
        };
      };
      out.base = snap();
      el.classList.add('f-on'); out.fon = snap(); el.classList.remove('f-on');
      el.classList.add('hr-pending'); out.pending = snap(); el.classList.remove('hr-pending');
      el.classList.add('hr-done'); out.done = snap(); el.classList.remove('hr-done');
      el.classList.add('f-on', 'hr-pending'); out.fonPending = snap(); el.classList.remove('f-on', 'hr-pending');
      el.classList.add('f-on', 'hr-done'); out.fonDone = snap(); el.classList.remove('f-on', 'hr-done');
      el.classList.add('hr-excl'); out.excl = snap(); el.classList.remove('hr-excl');
      el.className = origClasses;
      el.style.transition = prevTransition;
      return out;
    }, rowSel);
    expect(combos.fon.shadow, `[${skin}] .f-on 底线改本体 box-shadow 承担`).toMatch(/-2px/);
    expect(combos.fon.shadow).toContain('inset');
    expect(combos.fon.afterAnim, `[${skin}] .f-on 下 ::after 仍为扫光`).toBe('vmk-chip-sweep');
    // prism/atlas 的 HR 态是 1px 全描边, console/flux 才是 2px 左竖线(本体/flux ::before)
    const pendingShadow = combos.pending.shadow + combos.pending.beforeShadow;
    const hrShadowRe = (skin === 'prism' || skin === 'atlas') ? /0px 0px 0px 1px/ : /2px 0px 0px/;
    expect(pendingShadow, `[${skin}] .hr-pending 自身 HR 描边/左竖线须保留`).toMatch(hrShadowRe);
    expect(pendingShadow, `[${skin}] .hr-pending 须改变 chip 自身 HR 描边/左竖线`).not.toBe(combos.base.shadow + combos.base.beforeShadow);
    expect(combos.pending.afterAnim, `[${skin}] .hr-pending 仅叠加扫光`).toBe('vmk-chip-sweep');
    expect(combos.excl.afterDisplay, `[${skin}] .hr-excl 排除态无流光`).toBe('none');
    // HR + f-on 组合态: 底线走本体 background-image 2px, 不覆盖各皮肤 HR box-shadow / flux ::before 左竖线
    for (const [key, hrKey] of [['fonPending', 'pending'], ['fonDone', 'done']]) {
      const c = combos[key];
      expect(c.bgImage, `[${skin}] ${key} 底线应走本体 background-image 直线`).toContain('linear-gradient');
      expect(c.bgSize, `[${skin}] ${key} 底线厚度应 2px`).toContain('2px');
      expect(c.bgPos, `[${skin}] ${key} 底线应贴底(计算值归一为 50% 100%)`).toContain('100%');
      expect(c.shadow + c.beforeShadow, `[${skin}] ${key} 不得抹掉 ${hrKey} 的 HR 线形`).toBe(
        combos[hrKey].shadow + combos[hrKey].beforeShadow
      );
      expect(c.afterAnim, `[${skin}] ${key} 下 ::after 仍为扫光`).toBe('vmk-chip-sweep');
    }

    // ---- prefers-reduced-motion 降级: 关停扫光, 保留静态淡高亮(槽位色源与淡底)
    await page.emulateMedia({ reducedMotion: 'reduce' });
    const reduced = await page.evaluate((sel) => {
      // Movies 分类 chip 为槽 1 且无 HR 态, 专门验证非 HR 态静态槽位淡底(不受 HR 语义底色干扰)
      const el = document.querySelector(`${sel} .cat-chip.vmk-mark`);
      const prevTransition = el.style.transition;
      el.style.transition = 'none'; // 关过渡, 取最终态而非插值首帧
      const cs = getComputedStyle(el);
      const reduced = {
        afterDisplay: getComputedStyle(el, '::after').display,
        chipC: cs.getPropertyValue('--vmk-chip-c').trim(),
        bg: cs.backgroundColor,
        desc: `${(el.textContent || '').trim()} [${Array.from(el.classList).join(' ')}] bg=${cs.backgroundColor} shadow=${cs.boxShadow}`,
      };
      el.style.transition = prevTransition;
      return reduced;
    }, rowSel);
    expect(reduced.afterDisplay, `[${skin}] reduce 下扫光应关停`).toBe('none');
    expect(reduced.chipC, `[${skin}] 降级后仍保留槽位色源`).toBe((await readTokenText(page))['--vmk-slot-1']);
    expect(reduced.bg, `[${skin}] 降级后仍保留静态淡高亮底色: ${reduced.desc}`).not.toBe('rgba(0, 0, 0, 0)');
    await page.emulateMedia({ reducedMotion: 'no-preference' });

    // ---- 命中 chip 真实点击: ::after pointer-events:none + position/overflow 不破坏筛选与行点击
    await page.locator(`${rowSel} .cat-chip.vmk-mark`).click();
    await expect.poll(async () => page.locator('.cat-chip.vmk-mark.f-on').count(), { timeout: 5_000 }).toBeGreaterThan(0);
    await page.locator('.cat-chip.vmk-mark.f-on').first().click();
    await expect.poll(async () => page.locator('.cat-chip.vmk-mark.f-on').count(), { timeout: 5_000 }).toBe(0);
    await ctrlClickRow(page, hMulti);
    await expect.poll(async () => (await pollRow(page, hMulti))?.selected, { timeout: 5_000 }).toBe(true);
    await ctrlClickRow(page, hMulti);
    await expect.poll(async () => (await pollRow(page, hMulti))?.selected, { timeout: 5_000 }).toBe(false);
  });
}