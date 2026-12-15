// @ts-check
import { expect, test } from '@playwright/test';
import { baseUrl, SKINS_ALL } from './harness.mjs';
import { collectRuntimeErrors, installRuntimeErrorGuard } from './lib/errors.mjs';
import { openApp } from './lib/gestures.mjs';
import { installRouteCleanup } from './lib/route-cleanup.mjs';
import { readInst, withVm } from './lib/vm.mjs';

installRouteCleanup(test);

/**
 * 结构化弹窗骨架返工(S1 壳 + S2 组件, 计划 26-12-13-1656 §3 / 26-12-15-2042 G1-G10)四皮肤真浏览器守阵。
 *
 * 覆盖:
 *   1. 四皮肤 computedStyle: 框背景 rgb / 圆角(prism 主题令牌 vs 三皮肤模板色板), prism 标题条无左条
 *      无底色左内距归零 / 块四边 1px 边线, 非 prism 标题条 2px 左条 + 底色, 块 2px 左条;
 *      页脚外层 .modal-actions 零内距 + 16px 上距, 内层 .dlg-actions 12px 16px, 并与删除框
 *      (.modal.del-compact .modal-actions)同皮肤页脚内距/上距/右缘对拍; 左钮 x 位置贴内容左缘;
 *      每皮肤留一张截图(仅内存 attach, 不写仓库源文件)。
 *   2. 交互组件: 路径胶囊中段截断(mid 10/20) + 全路径提示; 锁钮图标(单 path 切换)/aria-pressed/
 *      tip/toast/偏好落盘; expand 左钮类名与样式(bt dlg-l small danger-line)+ 点击回调;
 *      aria-disabled 确认钮禁用态样式 + 点击 toast 反馈(不关框)。
 *   3. 真实 UI 表单框(抽屉 Tracker 页签 04 变体「添加 Tracker」): textarea 普通回车换行不提交,
 *      Ctrl+Enter 提交且两行 URL 都进 POST; 空值禁用确认钮 aria-disabled + 点击不提交不关框。
 *
 * 断言口径: 皮肤背景/圆角用字面 rgb/px 钉死(prism 钉 ocean 主题, addInitScript 预置 localStorage);
 * 禁用态/危险色按皮肤现算; 交互全部 locator 真手势, 仅合成骨架框与删除框用 withVm 第 1 类注入
 * (骨架模板与 CSS 是 shared 单点, 合成 spec 走真实 _dlgOpen/_deleteFlow 与真实 DOM/CSS)。
 */

/** 等弹窗子树动画/过渡落定再量几何(.modal 入场带 scale, 见 rename-dialog-fit.spec)。 */
const settleAnim = (/** @type {import('@playwright/test').Locator} */ loc) =>
  loc.evaluate((el) => Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished.catch(() => {}))));

/** 与 structured_dialog.js::_dlgMid 同算法(中段截断, 超长才截)。 */
const mid = (/** @type {string} */ s, /** @type {number} */ head, /** @type {number} */ tail) =>
  s.length <= head + tail + 1 ? s : s.slice(0, head) + '…' + s.slice(-tail);

/** prism 主题钉 ocean(暗色默认), 避免无头浏览器 prefers-color-scheme 落亮色 frost 造成色值漂移。 */
const pinPrismOcean = (/** @type {import('@playwright/test').Page} */ page) =>
  page.addInitScript(() => {
    try { localStorage.setItem('autoqb.ui.theme', 'ocean'); } catch (e) { /* 隐私模式 */ }
  });

/** 四皮肤字族(§06 Q4: 骨架继承皮肤 --font-ui, 与删除框逐字同值)。 */
const FONT = '"Segoe UI", "Microsoft YaHei", system-ui, sans-serif';

/** 非 prism 三皮肤共用模板色板主钮/危险钮色值(四皮肤成对, G2/F7)。 */
const DARK_OK = {
  okDanger: { bg: 'rgb(240, 149, 149)', fg: 'rgb(43, 13, 13)' },
  okPrimary: { bg: 'rgb(255, 255, 255)', fg: 'rgb(31, 31, 31)' },
};

/** 四皮肤背景/圆角/主钮色值期望(结构化框自身色板: 非 prism 走模板色板 #1f1f1f, prism 吃 ocean 主题令牌)。 */
const EXPECT = {
  prism: {
    bg: 'rgb(21, 35, 58)', radius: '8px', danger: 'rgb(243, 118, 111)',
    okDanger: { bg: 'rgb(243, 118, 111)', fg: 'rgb(43, 12, 12)' },
    okPrimary: { bg: 'rgb(58, 166, 166)', fg: 'rgb(4, 40, 42)' },
    blockBorder: { warn: 'rgb(245, 187, 66)', info: 'rgb(58, 166, 166)', error: 'rgb(243, 118, 111)' },
  },
  atlas: { bg: 'rgb(31, 31, 31)', radius: '14px', danger: 'rgb(240, 149, 149)', ...DARK_OK },
  console: { bg: 'rgb(31, 31, 31)', radius: '0px', danger: 'rgb(240, 149, 149)', ...DARK_OK },
  flux: { bg: 'rgb(31, 31, 31)', radius: '0px', danger: 'rgb(240, 149, 149)', ...DARK_OK },
};

/** 禁用确认钮 hover/active 冻结采样(F1: 无辉光/位移/滤镜/扫光/波纹, 底色冻结为常态色)。 */
const disabledLook = (/** @type {Element} */ el) => {
  const c = getComputedStyle(el);
  const a = getComputedStyle(el, '::after');
  return {
    bg: c.backgroundColor, color: c.color, shadow: c.boxShadow, transform: c.transform, filter: c.filter,
    afterDisplay: a.display, afterAnim: a.animationName, ripple: el.querySelectorAll('.fx-ripple').length,
  };
};

for (const skin of SKINS_ALL) {
  const exp = EXPECT[skin];

  test.describe(`结构化弹窗骨架 ${skin}`, () => {
    installRuntimeErrorGuard(test);

    test(`[${skin}] 四皮肤观感: 背景/圆角/strip/block/页脚/左钮 x 位置 + 删除框页脚对拍 @fast`, async ({ page }, testInfo) => {
      await pinPrismOcean(page);
      await openApp(page, skin);
      if (skin === 'prism') await expect(page.locator('html')).toHaveAttribute('data-theme', 'ocean');

      await withVm(page, `vm.__dlgP = vm._dlgOpen({
        tone: "danger", title: "骨架验收",
        hero: { kind: "count", text: "3 个种子" },
        meta: ["目标「副种机」(qB)", "转移字段: 保存路径"],
        chips: { paths: ["/downloads/library/movies/2026/Some.Movie/file.mkv"] },
        lead: "转移只移动下载任务, 不动任何数据文件。",
        blocks: [
          { tone: "warn", title: "将跳过", note: "1 个", rows: [{ name: "源数据文件已丢失", count: "1 个" }, { name: "保存路径", text: "/downloads/a" }, { name: "", text: "/raw/path" }], foot: "跳过的不会被改动。" },
          { tone: "info", title: "路径映射", note: "", rows: [{ name: "路径映射", text: "未配置映射, 保存路径原样转移" }], foot: "" },
          { tone: "error", title: "错误", note: "", rows: [{ name: "错误项", text: "/err/path" }], foot: "" },
        ],
        opts: [{ key: "keep", label: "仅本次保留源种子", note: "转移成功后也不删除源任务", checked: true }],
        lock: { pref: "autoqb.ui.transferKeepSource", value: null },
        left: { text: "回到原处", tip: "回到原处" },
        ok: { text: "开始转移" }, cancel: "取消",
      }); return true;`);
      const dlg = page.locator('.modal.dlg-modal');
      await expect(dlg).toBeVisible();
      await settleAnim(dlg);

      // Q3: 只有 prism 壳带 data-skin="prism" 标记, 其它皮肤不命中 prism 规则
      expect(await page.evaluate(() => document.documentElement.getAttribute('data-skin')))
        .toBe(skin === 'prism' ? 'prism' : null);

      const m = await dlg.evaluate((d) => {
        const cs = (/** @type {Element} */ el) => getComputedStyle(el);
        const R = (/** @type {Element} */ el) => el.getBoundingClientRect();
        const strip = d.querySelector('.dlg-strip');
        const blk = d.querySelector('.dlg-block');
        const act = d.querySelector('.modal-actions');
        const acts = d.querySelector('.dlg-actions');
        const leftBtn = d.querySelector('.dlg-actions .dlg-l');
        const ok = d.querySelector('.dlg-actions .bt.danger-solid');
        return {
          bg: cs(d).backgroundColor,
          radius: cs(d).borderTopLeftRadius,
          width: Math.round(R(d).width),
          wide: d.classList.contains('is-wide'),
          font: cs(d).fontFamily,
          strip: {
            blw: cs(strip).borderLeftWidth, bls: cs(strip).borderLeftStyle,
            pl: cs(strip).paddingLeft, bg: cs(strip).backgroundColor, color: cs(strip).color,
          },
          blk: {
            bt: cs(blk).borderTopWidth, br: cs(blk).borderRightWidth,
            bb: cs(blk).borderBottomWidth, bl: cs(blk).borderLeftWidth,
          },
          blocks: [...d.querySelectorAll('.dlg-block')].map((b) => ({
            tone: b.getAttribute('data-tone'),
            bt: cs(b).borderTopWidth, br: cs(b).borderRightWidth,
            bb: cs(b).borderBottomWidth, bl: cs(b).borderLeftWidth,
            borderColor: cs(b).borderTopColor,
          })),
          rows: [...d.querySelectorAll('.dlg-block[data-tone="warn"] .dlg-row')].map((r) => ({
            cls: r.className,
            /* 全局悬浮提示单点(ui_feedback 标题迁移)把原生 title 迁进 data-aq-tip */
            title: r.getAttribute('data-aq-tip') || r.getAttribute('title'),
            g: r.querySelector('.g') ? r.querySelector('.g').textContent : null,
            c: r.querySelector('.c') ? r.querySelector('.c').textContent : null,
            x: r.querySelector('.x') ? r.querySelector('.x').textContent : null,
          })),
          okDanger: { bg: cs(ok).backgroundColor, color: cs(ok).color, font: cs(ok).fontFamily },
          act: {
            display: cs(act).display, mt: cs(act).marginTop,
            pt: cs(act).paddingTop, pr: cs(act).paddingRight,
            pb: cs(act).paddingBottom, pl: cs(act).paddingLeft,
          },
          acts: {
            pt: cs(acts).paddingTop, pr: cs(acts).paddingRight,
            pb: cs(acts).paddingBottom, pl: cs(acts).paddingLeft,
          },
          leftX: R(leftBtn).left - R(acts).left,
          rightInset: R(d).right - R(ok).right,
        };
      });

      // 框背景 / 圆角(G2: prism 吃主题令牌, 三皮肤模板色板; flux 方角)
      expect(m.bg, `${skin} 框背景`).toBe(exp.bg);
      expect(m.radius, `${skin} 框圆角`).toBe(exp.radius);
      // G4/F11: 默认 600 宽档, 不带 is-wide
      expect(m.wide, `${skin} 骨架框不得带 is-wide`).toBe(false);
      expect(m.width, `${skin} 骨架框 600 宽档`).toBe(600);
      // F7: 危险主钮背景/文字色 + 框/主钮字族(继承皮肤 --font-ui)
      expect(m.okDanger.bg, `${skin} 危险主钮背景色`).toBe(exp.okDanger.bg);
      expect(m.okDanger.color, `${skin} 危险主钮文字色`).toBe(exp.okDanger.fg);
      expect(m.font, `${skin} 结构化框字族`).toBe(FONT);
      expect(m.okDanger.font, `${skin} 主钮字族`).toBe(FONT);
      // 标题条(G3): prism 无左条/无底色/左内距归零/正文色; 非 prism 保留 2px 左条 + 危险底色
      if (skin === 'prism') {
        expect(m.strip.blw, 'prism 标题条无左条').toBe('0px');
        expect(m.strip.bls, 'prism 标题条无左边框样式').toBe('none');
        expect(m.strip.pl, 'prism 标题条左内距归零').toBe('0px');
        expect(m.strip.bg, 'prism 标题条无底色').toBe('rgba(0, 0, 0, 0)');
        expect(m.strip.color, 'prism 标题条正文色').toBe('rgb(233, 239, 247)');
        expect(m.blk, 'prism 块四边 1px 边线').toEqual({ bt: '1px', br: '1px', bb: '1px', bl: '1px' });
        // F8: 每档 tone 的块边线色解析到 --b-tone(--dlg-warn/--dlg-info/--dlg-danger)
        expect(m.blocks.map((b) => b.tone), 'prism 风险块 tone 顺序').toEqual(['warn', 'info', 'error']);
        for (const b of m.blocks) {
          expect({ bt: b.bt, br: b.br, bb: b.bb, bl: b.bl }, `prism ${b.tone} 块四边 1px`).toEqual({ bt: '1px', br: '1px', bb: '1px', bl: '1px' });
          expect(b.borderColor, `prism ${b.tone} 块边线色 = --b-tone`).toBe(exp.blockBorder[b.tone]);
        }
      } else {
        expect(m.strip.blw, `${skin} 标题条 2px 左条`).toBe('2px');
        expect(m.strip.pl, `${skin} 标题条左内距`).toBe('12px');
        expect(m.strip.bg, `${skin} 标题条危险底色`).toBe('rgb(56, 45, 45)');
        expect(m.strip.color, `${skin} 标题条危险色文字`).toBe(exp.danger);
        expect(m.blk, `${skin} 块保留 2px 左条`).toEqual({ bt: '0px', br: '0px', bb: '0px', bl: '2px' });
        for (const b of m.blocks) {
          expect({ bt: b.bt, br: b.br, bb: b.bb, bl: b.bl }, `${skin} ${b.tone} 块保留 2px 左条`).toEqual({ bt: '0px', br: '0px', bb: '0px', bl: '2px' });
        }
      }
      // G9/F9: 风险行真实 DOM —— count 行自动 mono + title=name; text 行 title=name: text; 空 name 文本行不出 .g
      expect(m.rows, `${skin} 风险行 DOM 类名/title/.g`).toEqual([
        { cls: 'dlg-row mono', title: '源数据文件已丢失', g: '源数据文件已丢失', c: '1 个', x: null },
        { cls: 'dlg-row is-text', title: '保存路径: /downloads/a', g: '保存路径', c: null, x: '/downloads/a' },
        { cls: 'dlg-row is-text', title: '/raw/path', g: null, c: null, x: '/raw/path' },
      ]);
      // 页脚(Q4): 外层 .modal-actions 零内距 + 16px 上距(对齐删除框), 内层 .dlg-actions 12px 16px
      expect(m.act, `${skin} 页脚外层`).toEqual({
        display: 'block', mt: '16px', pt: '0px', pr: '0px', pb: '0px', pl: '0px',
      });
      expect(m.acts, `${skin} 页脚内层`).toEqual({ pt: '12px', pr: '16px', pb: '12px', pl: '16px' });
      // 左钮 x 位置: 贴 .dlg-actions 内容左缘(margin-right:auto 推回左端, padding-left 16px)
      expect(Math.abs(m.leftX - 16), `${skin} 左钮 x 位置(距页脚行左缘 16px)`).toBeLessThan(1);
      expect(m.rightInset, `${skin} 确认钮距框右缘`).toBeGreaterThan(0);

      // 留截图(仅内存 attach 到 Playwright 产物, 不写仓库文件)
      const shot = await page.screenshot();
      expect(shot.length, '四皮肤截图非空').toBeGreaterThan(1000);
      await testInfo.attach(`structured-dialog-${skin}.png`, { body: shot, contentType: 'image/png' });

      await dlg.locator('.dlg-actions .bt.ghost').click();
      await expect(dlg).toBeHidden();

      // 删除框页脚/字体/prism 覆盖对拍(删除框零改动, 结构化页脚间距与 prism 覆盖必须与它同值)
      const opened = await withVm(page, `
        const g = vm.decoratedGroups.find((x) => x && !x.virtual && x.members && x.members.length > 1);
        if (!g) return false;
        const h = g.members[0].hash;
        const m = vm.memberByHash.get(h);
        if (m) { m.hr_safety = "danger"; m.hr_safety_text = "H&R 考核中"; }
        vm.__delP = vm._deleteFlow({ keys: [], hashes: [h], title: "删除该种子" });
        return true;
      `);
      expect(opened, '删除框已打开(需存在多成员非虚拟组)').toBe(true);
      const del = page.locator('.modal.del-compact');
      await expect(del).toBeVisible({ timeout: 10_000 });
      await settleAnim(del);
      const dm = await del.evaluate((d) => {
        const cs = (/** @type {Element} */ el) => getComputedStyle(el);
        const R = (/** @type {Element} */ el) => el.getBoundingClientRect();
        const act = d.querySelector('.modal-actions');
        const ok = d.querySelector('.modal-actions .bt.danger-solid');
        const strip = d.querySelector('.del-strip');
        const blk = d.querySelector('.del-block');
        return {
          mt: cs(act).marginTop,
          pt: cs(act).paddingTop, pr: cs(act).paddingRight,
          pb: cs(act).paddingBottom, pl: cs(act).paddingLeft,
          rightInset: R(d).right - R(ok).right,
          font: cs(d).fontFamily,
          strip: {
            blw: cs(strip).borderLeftWidth, bls: cs(strip).borderLeftStyle,
            pl: cs(strip).paddingLeft, bg: cs(strip).backgroundColor, color: cs(strip).color,
          },
          block: blk ? {
            bt: cs(blk).borderTopWidth, br: cs(blk).borderRightWidth,
            bb: cs(blk).borderBottomWidth, bl: cs(blk).borderLeftWidth,
            borderColor: cs(blk).borderTopColor,
          } : null,
        };
      });
      expect(dm.mt, `${skin} 结构化/删除框页脚上距一致`).toBe(m.act.mt);
      expect([dm.pt, dm.pr, dm.pb, dm.pl], `${skin} 结构化内层/删除框页脚内距一致`)
        .toEqual([m.acts.pt, m.acts.pr, m.acts.pb, m.acts.pl]);
      expect(Math.abs(dm.rightInset - m.rightInset), `${skin} 结构化/删除框确认钮右缘一致`).toBeLessThan(1);
      // F7: 结构化框与删除框字族逐字一致(Q4: 继承皮肤 --font-ui)
      expect(dm.font, `${skin} 删除框字族`).toBe(FONT);
      expect(dm.font, `${skin} 结构化/删除框字族一致`).toBe(m.font);
      // F8: prism 覆盖与删除框逐项对拍(标题条无左条/透明底/零左内距/正文色; 风险块 1px --b-tone 边线)
      if (skin === 'prism') {
        expect(dm.strip, 'prism 删除框标题条实测').toEqual({
          blw: '0px', bls: 'none', pl: '0px', bg: 'rgba(0, 0, 0, 0)', color: 'rgb(233, 239, 247)',
        });
        expect(dm.strip, 'prism 结构化/删除框标题条逐项一致').toEqual(m.strip);
        expect(dm.block, 'prism 删除框风险块四边 1px + --del-danger 边线').not.toBeNull();
        expect(dm.block, 'prism 删除框风险块实测').toEqual({
          bt: '1px', br: '1px', bb: '1px', bl: '1px', borderColor: 'rgb(243, 118, 111)',
        });
        const errBlock = m.blocks.find((b) => b.tone === 'error');
        expect(errBlock.borderColor, 'prism 结构化 error 块与删除框块边线色一致').toBe(dm.block.borderColor);
      }
      await del.locator('.modal-actions .bt.ghost').click();
      await expect(del).toBeHidden();
    });

    test(`[${skin}] 路径中段截断 + 锁钮图标/toast + expand 类名与样式 + 禁用确认钮点击反馈 @fast`, async ({ page }) => {
      await pinPrismOcean(page);
      await openApp(page, skin);

      const longPath = '/downloads/library/movies/2026/Some.Movie.2026.1080p/file.mkv';
      await withVm(page, `vm.__dlgP = vm._dlgOpen({
        tone: "neutral", title: "骨架交互",
        hero: { kind: "name", text: "Some.Movie.2026.1080p" },
        chips: { paths: [${JSON.stringify(longPath)}] },
        opts: [{ key: "keep", label: "仅本次保留源种子", note: "转移成功后也不删除源任务", checked: true }],
        lock: { pref: "autoqb.ui.transferKeepSource", value: null },
        expand: { text: "整组一起移动(补入 2 个)", on: false },
        ok: { text: "导入", disabled: true, tip: "至少勾选一段" }, cancel: "取消",
        dlgActs: {
          onExpand: (d) => {
            d.expand.on = !d.expand.on;
            d.expand.text = d.expand.on ? "撤销补全" : "整组一起移动(补入 2 个)";
          },
        },
      }); return true;`);
      const dlg = page.locator('.modal.dlg-modal');
      await expect(dlg).toBeVisible();
      await settleAnim(dlg);

      // F10: 确认钮 aria-disabled=true 开框时默认焦点落取消钮(.bt.ghost), 不落禁用确认钮
      const cancelBtn = dlg.locator('.dlg-actions .bt.ghost');
      await expect(cancelBtn, `${skin} 禁用确认钮开框默认焦点落取消钮(G10/F10)`).toBeFocused();

      // F7/F11: 主钮(primary)背景/文字色 + 字族 + 600 宽档(无 is-wide)
      const g0 = await dlg.evaluate((d) => {
        const cs = (/** @type {Element} */ el) => getComputedStyle(el);
        const R = (/** @type {Element} */ el) => el.getBoundingClientRect();
        const ok = d.querySelector('.dlg-actions .bt.primary');
        const ghost = d.querySelector('.dlg-actions .bt.ghost');
        return {
          width: Math.round(R(d).width),
          wide: d.classList.contains('is-wide'),
          font: cs(d).fontFamily,
          okBg: cs(ok).backgroundColor,
          okColor: cs(ok).color,
          okFont: cs(ok).fontFamily,
          ghostBg: cs(ghost).backgroundColor,
        };
      });
      expect(g0.wide, `${skin} 骨架框不得带 is-wide`).toBe(false);
      expect(g0.width, `${skin} 骨架框 600 宽档`).toBe(600);
      expect(g0.font, `${skin} 结构化框字族`).toBe(FONT);
      expect(g0.okBg, `${skin} 主钮背景色`).toBe(exp.okPrimary.bg);
      expect(g0.okColor, `${skin} 主钮文字色`).toBe(exp.okPrimary.fg);
      expect(g0.okFont, `${skin} 主钮字族`).toBe(FONT);

      // G8: 路径胶囊中段截断(mid 10/20), title 保留全路径
      const chip = dlg.locator('.dlg-chip.mono');
      await expect(chip).toHaveCount(1);
      await expect(chip).toHaveText(mid(longPath, 10, 20));
      expect(await chip.evaluate((el) => el.getAttribute('data-aq-tip') || el.getAttribute('title')))
        .toBe(longPath);

      // G6: 锁钮图标(单 path 切换)+ aria-pressed + tip + toast + localStorage
      const lock = dlg.locator('.dlg-lock');
      await expect(lock).toBeVisible();
      await expect(lock).toHaveAttribute('aria-pressed', 'false');
      await expect(lock).toHaveAttribute('data-aq-tip', '锁定为默认：当前为勾选 · 点击锁定');
      await expect(lock.locator('svg path')).toHaveCount(1);
      await expect(lock.locator('svg path')).toHaveAttribute('d', 'M4 7V5a4 4 0 0 1 7.5-2');

      await lock.click();
      await expect(lock).toHaveAttribute('aria-pressed', 'true');
      await expect(lock).toHaveClass(/\bis-on\b/);
      await expect(lock).toHaveAttribute('data-aq-tip', '已锁定默认：勾选 · 点击解除');
      await expect(lock.locator('svg path')).toHaveCount(1);
      await expect(lock.locator('svg path')).toHaveAttribute('d', 'M4 7V5a4 4 0 0 1 8 0v2');
      const lockDetail = '锁定值只保存在本机浏览器偏好，不影响其它用户；闸门命中时仍以闸门为准';
      const toastOn = page.locator('.toast.info').filter({
        has: page.locator('.toast-t', { hasText: '已锁定默认：勾选' }),
      }).last();
      await expect(toastOn.locator('.toast-t')).toHaveText('已锁定默认：勾选');
      await expect(toastOn.locator('.toast-s')).toHaveText(lockDetail);
      expect(await page.evaluate(() => localStorage.getItem('autoqb.ui.transferKeepSource'))).toBe('on');

      await lock.click();
      await expect(lock).toHaveAttribute('aria-pressed', 'false');
      await expect(lock).not.toHaveClass(/\bis-on\b/);
      await expect(lock).toHaveAttribute('data-aq-tip', '锁定为默认：当前为勾选 · 点击锁定');
      const toastOff = page.locator('.toast.info').filter({
        has: page.locator('.toast-t', { hasText: '已解除锁定，恢复内置默认' }),
      }).last();
      await expect(toastOff.locator('.toast-t')).toHaveText('已解除锁定，恢复内置默认');
      await expect(toastOff.locator('.toast-s')).toHaveText(lockDetail);
      expect(await page.evaluate(() => localStorage.getItem('autoqb.ui.transferKeepSource'))).toBe(null);

      // G7: expand 左钮类名 bt dlg-l small danger-line + 12px 危险色 + 点击回调改文案(不关框)
      const expBtn = dlg.locator('.dlg-actions .bt.dlg-l.small.danger-line');
      await expect(expBtn).toHaveText('整组一起移动(补入 2 个)');
      const es = await expBtn.evaluate((el) => {
        const c = getComputedStyle(el);
        return { fs: c.fontSize, color: c.color, border: c.borderTopColor };
      });
      expect(es.fs, `${skin} expand 小号字号`).toBe('12px');
      expect(es.color, `${skin} expand 危险色文字`).toBe(exp.danger);
      expect(es.border, `${skin} expand 危险色描边`).toBe(es.color);
      // F1 反向: 非禁用按钮 hover 视觉仍生效(flux 辉光/sheen/ripple 不被禁用抑制误伤)
      await expBtn.hover();
      await settleAnim(expBtn);
      const eh = await expBtn.evaluate((el) => {
        const c = getComputedStyle(el);
        const a = getComputedStyle(el, '::after');
        return { bg: c.backgroundColor, shadow: c.boxShadow, afterAnim: a.animationName };
      });
      expect(eh.bg, `${skin} 非禁用按钮 hover 底色仍生效`).not.toBe('rgba(0, 0, 0, 0)');
      if (skin === 'flux') {
        expect(eh.shadow, 'flux 非禁用按钮 hover 辉光仍在').not.toBe('none');
        expect(eh.afterAnim, 'flux 非禁用按钮 hover sheen 仍在').toContain('fx-sheen');
        await page.mouse.down();
        await expect(expBtn.locator('.fx-ripple'), 'flux 非禁用按钮 pointerdown 仍注入 ripple').toHaveCount(1);
        await page.mouse.up();
      } else {
        await expBtn.click();
      }
      await expect(expBtn).toHaveText('撤销补全');
      await expect(dlg).toBeVisible();

      // G10: aria-disabled 确认钮禁用态样式 + 点击给 toast 反馈(不提交不关框)
      const ok = dlg.locator('.dlg-actions .bt.primary');
      await expect(ok).toHaveAttribute('aria-disabled', 'true');
      await expect(ok).toHaveClass(/\bis-disabled\b/);
      await expect(ok).toHaveAttribute('data-aq-tip', '至少勾选一段');
      const oks = await ok.evaluate((el) => {
        const c = getComputedStyle(el);
        return { cursor: c.cursor, opacity: Number(c.opacity) };
      });
      expect(oks.cursor, `${skin} 禁用确认钮光标`).toBe('not-allowed');
      expect(oks.opacity, `${skin} 禁用确认钮透明度`).toBeCloseTo(0.45, 2);
      // F1: 禁用态 hover/active 压掉四皮肤辉光/扫光/按压位移/ripple, 底色冻结
      const frozen = {
        bg: exp.okPrimary.bg, color: exp.okPrimary.fg, shadow: 'none', transform: 'none', filter: 'none',
        afterDisplay: 'none', afterAnim: 'none', ripple: 0,
      };
      await ok.hover({ force: true });
      await settleAnim(ok);
      expect(await ok.evaluate(disabledLook), `${skin} 禁用确认钮 hover 无辉光/位移/变色/扫光`).toEqual(frozen);
      // aria-disabled 不是原生 disabled, 浏览器照常派发 click; Playwright actionability 会把
      // aria-disabled 当 disabled 拦住, 故按下/抬起走真实鼠标落点(force 只用于 hover)
      await page.mouse.down();
      expect(await ok.evaluate(disabledLook), `${skin} 禁用确认钮按下无位移/辉光/波纹/扫光`).toEqual(frozen);
      await page.mouse.up();
      const warn = page.locator('.toast.warn').filter({
        has: page.locator('.toast-t', { hasText: '至少勾选一段' }),
      }).last();
      await expect(warn.locator('.toast-t')).toHaveText('至少勾选一段');
      await expect(warn.locator('.toast-s')).toHaveText('确认钮当前不可用，未提交');
      await expect(dlg, '禁用确认钮点击不得关框').toBeVisible();

      // F1 反向: 非禁用取消钮 hover 视觉仍生效(底色变化; flux 另有辉光/sheen)
      await cancelBtn.hover();
      await settleAnim(cancelBtn);
      const gh = await cancelBtn.evaluate((el) => {
        const c = getComputedStyle(el);
        const a = getComputedStyle(el, '::after');
        return { bg: c.backgroundColor, shadow: c.boxShadow, afterAnim: a.animationName };
      });
      expect(gh.bg, `${skin} 非禁用按钮 hover 底色变化`).not.toBe(g0.ghostBg);
      if (skin === 'flux') {
        expect(gh.shadow, 'flux 非禁用按钮 hover 辉光仍在').not.toBe('none');
        expect(gh.afterAnim, 'flux 非禁用按钮 hover sheen 仍在').toContain('fx-sheen');
      }
      await cancelBtn.click();
      await expect(dlg).toBeHidden();

      // F9/G5: 单行 input 回车确认(合成 IME 事件不触发) —— 合成 form 框经真实 _dlgOpen
      await withVm(page, `
        vm.__dlgRes = null;
        vm._dlgOpen({
          cls: "form", tone: "neutral", title: "单行回车",
          fields: [{ key: "name", label: "名称", value: "A", rule: "nonempty" }],
          ok: { text: "保存" }, cancel: "取消",
        }).then((r) => { vm.__dlgRes = r; });
        return true;`);
      await expect(dlg.locator('.dlg-strip')).toHaveText('单行回车');
      const inp = dlg.locator('.dlg-fields input.dlg-in');
      await inp.fill('B');
      const imeSingle = await inp.evaluate((el) => {
        const fire = (init, kc) => {
          const ev = new KeyboardEvent('keydown', Object.assign({ key: 'Enter', code: 'Enter', bubbles: true, cancelable: true }, init));
          if (kc != null && ev.keyCode !== kc) Object.defineProperty(ev, 'keyCode', { value: kc });
          el.dispatchEvent(ev);
          return ev.defaultPrevented;
        };
        return { composing: fire({ isComposing: true }), kc229: fire({}, 229) };
      });
      expect(imeSingle, `${skin} 单行 input IME 组字回车不触发确认`).toEqual({ composing: false, kc229: false });
      await expect(dlg).toBeVisible();
      expect(await readInst(page, 'vm.__dlgRes')).toBe(null);
      await inp.press('Enter');
      await expect(dlg).toBeHidden();
      await expect.poll(() => readInst(page, 'vm.__dlgRes')).toEqual({ name: 'B' });

      // F13: tone:danger + ok.disabled 的 .bt.danger-solid 禁用钮 hover/active 冻结
      // (底色/文字色冻结为 okDanger.bg/fg, 无阴影/位移/扫光/波纹; 合成框经真实 _dlgOpen)
      await withVm(page, `
        vm.__dlgRes = null;
        vm._dlgOpen({
          tone: "danger", title: "危险禁用钮",
          opts: [{ key: "config_yaml", label: "主配置", checked: false }],
          ok: { text: "导入", disabled: true, tip: "危险确认不可用" }, cancel: "取消",
        }).then((r) => { vm.__dlgRes = r; });
        return true;`);
      await expect(dlg.locator('.dlg-strip')).toHaveText('危险禁用钮');
      const dok = dlg.locator('.dlg-actions .bt.danger-solid');
      await expect(dok).toHaveAttribute('aria-disabled', 'true');
      await expect(dok).toHaveClass(/\bis-disabled\b/);
      const dfrozen = {
        bg: exp.okDanger.bg, color: exp.okDanger.fg, shadow: 'none', transform: 'none', filter: 'none',
        afterDisplay: 'none', afterAnim: 'none', ripple: 0,
      };
      await dok.hover({ force: true });
      await settleAnim(dok);
      expect(await dok.evaluate(disabledLook), `${skin} 危险禁用钮 hover 底色/文字色冻结无辉光/位移/扫光`).toEqual(dfrozen);
      await page.mouse.down();
      expect(await dok.evaluate(disabledLook), `${skin} 危险禁用钮按下冻结无位移/波纹/扫光`).toEqual(dfrozen);
      await page.mouse.up();
      const dwarn = page.locator('.toast.warn').filter({
        has: page.locator('.toast-t', { hasText: '危险确认不可用' }),
      }).last();
      await expect(dwarn.locator('.toast-t')).toHaveText('危险确认不可用');
      await expect(dwarn.locator('.toast-s')).toHaveText('确认钮当前不可用，未提交');
      await expect(dlg).toBeVisible();
      await dlg.locator('.dlg-actions .bt.ghost').click();
      await expect(dlg).toBeHidden();
      await expect.poll(() => readInst(page, 'vm.__dlgRes')).toBe(false);
    });

    test(`[${skin}] 添加 Tracker 表单: 多行普通回车换行 / Ctrl+Enter 提交 / 禁用确认钮不提交 @fast`, async ({ page }) => {
      collectRuntimeErrors(page);
      await pinPrismOcean(page);
      await page.setViewportSize({ width: 2560, height: 1200 });
      await page.addInitScript(() =>
        localStorage.setItem('autoqb.ui.drawerTpl', JSON.stringify({ trackers: '04' })));
      await page.goto(`${baseUrl()}/${skin}/`, { waitUntil: 'domcontentloaded' });
      await expect(page.locator('#app')).not.toHaveAttribute('v-cloak', { timeout: 15_000 });
      await expect(page.locator('.group-row').first()).toBeVisible({ timeout: 30_000 });
      await page.click('nav.tabs [data-view="torrents"]');
      await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
      await page.locator('.torrent-row', { hasText: /做种|下载/ }).first().dblclick({ force: true });
      const drawer = page.locator('.drawer-dock > .drawer');
      await expect(drawer).toBeVisible({ timeout: 5_000 });
      await drawer.locator('.drawer-tabs button', { hasText: 'Tracker' }).click();
      await expect(drawer.locator('.dt04-wrap')).toBeVisible({ timeout: 10_000 });
      await drawer.locator('.dt04-add').click();

      const dlg = page.locator('.modal.dlg-modal');
      await expect(dlg.locator('.dlg-strip')).toHaveText('添加 Tracker');
      const ta = dlg.locator('.dlg-fields textarea.dlg-in');
      await expect(ta).toBeVisible();
      const ok = dlg.locator('.dlg-actions .bt.primary');
      const cancelBtn = dlg.locator('.dlg-actions .bt.ghost');

      /** @type {Array<{urls: string[]}>} */
      const posts = [];
      page.on('request', (r) => {
        if (r.method() === 'POST' && /\/trackers\/add(\?|$)/.test(r.url())) {
          try { posts.push(JSON.parse(r.postData() || '{}')); } catch (e) { /* 非 JSON 忽略 */ }
        }
      });

      // F10: 真实表单框开框即禁用确认钮 -> 默认焦点落取消钮
      await expect(cancelBtn, '禁用确认钮表单开框默认焦点落取消钮(G10/F10)').toBeFocused();

      // 空值禁用态: aria-disabled + 禁用样式
      await expect(ok).toHaveAttribute('aria-disabled', 'true');
      await expect(ok).toHaveClass(/\bis-disabled\b/);
      const oks = await ok.evaluate((el) => {
        const c = getComputedStyle(el);
        return { cursor: c.cursor, opacity: Number(c.opacity) };
      });
      expect(oks.cursor).toBe('not-allowed');
      expect(oks.opacity).toBeCloseTo(0.45, 2);

      // F2: 空值禁用来自 recompute(无行内错误) —— Ctrl+Enter 与点击都必须有可见 toast 反馈
      await ta.press('Control+Enter');
      const warn = page.locator('.toast.warn').filter({
        has: page.locator('.toast-t', { hasText: '至少填一条 tracker 地址' }),
      }).last();
      await expect(warn.locator('.toast-t'), '空值禁用表单 Ctrl+Enter 须给可见反馈(F2)').toHaveText('至少填一条 tracker 地址');
      await expect(warn.locator('.toast-s')).toHaveText('确认钮当前不可用，未提交');
      const enterToastId = await warn.getAttribute('data-id');
      expect(enterToastId, 'Ctrl+Enter toast 带 data-id').toBeTruthy();
      await expect(dlg, '禁用确认钮回车不得关框').toBeVisible();
      expect(posts.length, '空值 Ctrl+Enter 不得发 POST').toBe(0);
      await expect(dlg.locator('.dlg-err'), '空值表单无行内校验错误').toHaveCount(0);

      // F1: 禁用确认钮 hover/active 冻结(无辉光/位移/扫光/波纹), 点击仍给同一 toast
      const frozen = {
        bg: exp.okPrimary.bg, color: exp.okPrimary.fg, shadow: 'none', transform: 'none', filter: 'none',
        afterDisplay: 'none', afterAnim: 'none', ripple: 0,
      };
      await ok.hover({ force: true });
      await settleAnim(ok);
      expect(await ok.evaluate(disabledLook), `${skin} 表单禁用确认钮 hover 冻结`).toEqual(frozen);
      await page.mouse.down();
      expect(await ok.evaluate(disabledLook), `${skin} 表单禁用确认钮按下冻结`).toEqual(frozen);
      await page.mouse.up();
      // F12: 独立验证点击反馈 —— 必须新增一条 data-id 不同于 Ctrl+Enter 那条的同标题/明细 toast
      const clickWarns = page.locator('.toast.warn').filter({
        has: page.locator('.toast-t', { hasText: '至少填一条 tracker 地址' }),
      });
      await expect.poll(async () => {
        const ids = await clickWarns.evaluateAll((els) => els.map((e) => e.getAttribute('data-id')));
        return ids.filter((id) => id && id !== enterToastId).length;
      }, { message: '点击后必须新增一条独立 toast(不得复用 Ctrl+Enter 那条, F12)' }).toBeGreaterThan(0);
      const clickToastId = await clickWarns.evaluateAll(
        (els, prev) => {
          const el = els.find((e) => e.getAttribute('data-id') !== prev);
          return el ? el.getAttribute('data-id') : null;
        },
        enterToastId,
      );
      expect(clickToastId, '点击新增 toast 带独立 data-id').toBeTruthy();
      const clickWarn = page.locator(`.toast.warn[data-id="${clickToastId}"]`);
      await expect(clickWarn.locator('.toast-t')).toHaveText('至少填一条 tracker 地址');
      await expect(clickWarn.locator('.toast-s')).toHaveText('确认钮当前不可用，未提交');
      await expect(dlg).toBeVisible();
      expect(posts.length, '空值点禁用确认钮不得发 POST').toBe(0);

      // F6: rule 表单非法值 -> 行内 .dlg-err 可见; 点禁用确认钮保输入/不关框/不提交/不 toast 校验错误
      await ta.fill('not-a-url');
      const err = dlg.locator('.dlg-fields .dlg-err');
      await expect(err, 'rule 表单非法值行内错误可见').toBeVisible();
      await expect(err).toHaveText('第 1 条不像 tracker 地址(缺少协议头)');
      await expect(ok).toHaveAttribute('aria-disabled', 'true');
      await expect(ok).toHaveAttribute('data-aq-tip', '第 1 条不像 tracker 地址(缺少协议头)');
      await expect(dlg.locator('.dlg-fields .dlg-help')).toHaveCount(0);
      await ok.click({ force: true });
      await expect(err, '点禁用确认钮后行内错误仍在').toBeVisible();
      await expect(err).toHaveText('第 1 条不像 tracker 地址(缺少协议头)');
      expect(await ta.inputValue(), '禁用确认钮点击后输入必须保留').toBe('not-a-url');
      await expect(dlg).toBeVisible();
      expect(posts.length, '非法值点禁用确认钮不得发 POST').toBe(0);
      await expect(page.locator('.toast.warn').filter({
        has: page.locator('.toast-t', { hasText: '第 1 条不像 tracker 地址' }),
      }), '有行内错误时不另弹 toast').toHaveCount(0);

      // G5/F9: textarea 普通回车只换行不提交; 合成 IME 组字回车(isComposing / keyCode 229)不确认
      const u1 = 'https://tracker-new.example.org/announce.php';
      const u2 = 'https://tracker-two.example.org/announce.php';
      await ta.fill(u1);
      await expect(dlg.locator('.dlg-fields .dlg-help')).toContainText('将添加 1 条');
      const ime = await ta.evaluate((el) => {
        const fire = (init, kc) => {
          const ev = new KeyboardEvent('keydown', Object.assign({ key: 'Enter', code: 'Enter', bubbles: true, cancelable: true }, init));
          if (kc != null && ev.keyCode !== kc) Object.defineProperty(ev, 'keyCode', { value: kc });
          el.dispatchEvent(ev);
          return ev.defaultPrevented;
        };
        return { composing: fire({ isComposing: true }), kc229: fire({}, 229) };
      });
      expect(ime, `${skin} textarea IME 组字回车不触发确认`).toEqual({ composing: false, kc229: false });
      expect(await ta.inputValue(), 'IME 组字回车不得插入换行或提交').toBe(u1);
      await expect(dlg).toBeVisible();
      expect(posts.length, 'IME 组字回车不得发 POST').toBe(0);
      await ta.press('Enter');
      expect(await ta.inputValue(), '普通回车在 textarea 内换行').toBe(`${u1}\n`);
      await expect(dlg, '普通回车不得关框提交').toBeVisible();
      expect(posts.length, '普通回车不得发 POST').toBe(0);

      await page.keyboard.type(u2);
      await expect(dlg.locator('.dlg-fields .dlg-help')).toContainText('将添加 2 条');

      // Ctrl+Enter 提交: 两行 URL 都进载荷, 框关闭 + 回执 toast
      await ta.press('Control+Enter');
      await expect(dlg).toBeHidden();
      await expect.poll(() => posts.length, { message: 'Ctrl+Enter 应发恰好 1 条 trackers/add POST' }).toBe(1);
      expect(posts[0].urls, '换行分隔的两条 URL 都进入提交载荷').toEqual([u1, u2]);
      const toast = page.locator('.toast.ok').filter({
        has: page.locator('.toast-t', { hasText: '已添加 2 条 tracker' }),
      }).last();
      await expect(toast.locator('.toast-t')).toHaveText('已执行: 已添加 2 条 tracker');
      await expect(toast.locator('.toast-s')).toContainText('命令已由 qB 执行成功');
    });

    test(`[${skin}] G4/F11 落点确认/转移确认 600px 宽档(无 is-wide) + 转移默认焦点落取消钮 @fast`, async ({ page }) => {
      await pinPrismOcean(page);
      await openApp(page, skin);

      // D10 落点确认: 桩预检回执走真实 _relocateAddGate -> 真实 _dlgOpen/模板/CSS
      await page.route('**/api/relocate/precheck-add', (route) => route.fulfill({
        status: 200, contentType: 'application/json', body: JSON.stringify({ cmd_id: 'e2e-reloc-1' }),
      }));
      await page.route('**/api/cmd/e2e-reloc-1', (route) => route.fulfill({
        status: 200, contentType: 'application/json', body: JSON.stringify({
          status: 'ok',
          truth: {
            cls: 'confirm', gate: 'alias_scope', reasons: [{ gate: 'alias_scope', text: '整组迁移别名生效中' }],
            requested_path: '/downloads/req', actual_path: '/data/alias', volume_free: 3 * 1024 * 1024 * 1024,
          },
        }),
      }));
      await withVm(page, `
        vm.addSavePath = "/downloads/req";
        vm.addFiles = [{ name: "Ubuntu.torrent", size: 1 }];
        vm.addUrls = "";
        vm.__relocRes = null;
        vm._relocateAddGate().then((v) => { vm.__relocRes = v; });
        return true;`);
      const dlg = page.locator('.modal.dlg-modal');
      await expect(dlg.locator('.dlg-strip')).toHaveText('落点确认');
      await settleAnim(dlg);
      const reloc = await dlg.evaluate((d) => ({
        w: Math.round(d.getBoundingClientRect().width), wide: d.classList.contains('is-wide'),
      }));
      expect(reloc, `${skin} D10 落点确认 600 宽档(不传 wide)`).toEqual({ w: 600, wide: false });
      await dlg.locator('.dlg-actions .bt.primary').click();
      await expect(dlg).toBeHidden();
      await expect.poll(() => readInst(page, 'vm.__relocRes')).toBe(true);

      // D11 转移确认: 真实 _transferConfirm -> 600 宽档 + tone danger 默认焦点落取消钮
      await withVm(page, `
        vm.__tfRes = null;
        vm._transferConfirm({ name: "副种机", type: "qb", enabled: "true", fields: {}, path_map: [], skip_check: false }, ["h-e2e-1"], [])
          .then((r) => { vm.__tfRes = r; });
        return true;`);
      await expect(dlg.locator('.dlg-strip')).toHaveText('转移到「副种机」');
      await settleAnim(dlg);
      const tf = await dlg.evaluate((d) => ({
        w: Math.round(d.getBoundingClientRect().width), wide: d.classList.contains('is-wide'),
      }));
      expect(tf, `${skin} D11 转移确认 600 宽档(不传 wide)`).toEqual({ w: 600, wide: false });
      await expect(dlg.locator('.dlg-actions .bt.ghost'), `${skin} 转移框 tone danger 默认焦点落取消钮`).toBeFocused();
      await dlg.locator('.dlg-actions .bt.ghost').click();
      await expect(dlg).toBeHidden();
      await expect.poll(() => readInst(page, 'vm.__tfRes')).toBe(null);
    });
  });
}
