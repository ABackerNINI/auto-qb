// @ts-check
import { expect, test } from '@playwright/test';
import { SKINS, SKINS_ALL } from './harness.mjs';
import { installRuntimeErrorGuard } from './lib/errors.mjs';
import { openApp } from './lib/gestures.mjs';
import { readInst, withVm } from './lib/vm.mjs';

/**
 * 通知面板 S5 守阵(计划 26-12-07-2105): 全部数据经 withVm 注入桩历史, 不碰真实用户数据。
 * 面板冒烟单点仍取 harness.mjs::SKINS; 四皮肤只读取证走 SKINS_ALL(harness.mjs); openApp 由 gestures.mjs 导出。
 * 会话隔离口径限制: harness 没有读 state_file 字节的端点, 浏览器也读不到盘; 本 spec 只拦截
 * 请求体(POST/PUT/PATCH 不得带 _nt* 五态), 静态零 Web Storage 写由 test_webui_notice_contract
 * 断言, 两者合起来钉住视图态不落盘, 不声称做过磁盘字节比对。
 */
const SEED = `Array.from({ length: 12 }, (_, i) => ({
  id: "t" + i, seq: i + 1, ts: Date.now() - (12 - i) * 1000,
  kind: ["error", "warn", "timeout", "info"][i % 4],
  title: "seed-" + (i % 4) + "-" + i,
  detail: "第一句。第二句? 第三句! ".repeat(8),
  src: "unit", source: "toast"
}))`;
const LONG_DETAIL = "第一句。第二句? 第三句! ".repeat(8);

for (const skin of SKINS) {
  test.describe(`通知面板交互 ${skin}`, () => {
    installRuntimeErrorGuard(test);

    test(`chip/搜索/展开/水位/清空/键盘/动效 @fast (${skin})`, async ({ page }) => {
      /** @type {string[]} */
      const leaked = [];
      /** @type {string[]} */
      const writes = [];
      page.on('request', (req) => {
        if (!['POST', 'PUT', 'PATCH'].includes(req.method())) return;
        const body = req.postData() || '';
        if (req.method() === 'PUT' && req.url().includes('/api/config')) writes.push(body);
        if (/_nt(Filter|Query|Open|Confirm|WatermarkIds)/.test(body)) leaked.push(`${req.method()} ${req.url()}`);
      });
      // 桩掉 PUT 回放, 不写 harness 真盘; GET/schema 放行真后端(cfgLoad + cfgSave 回读)
      await page.route('**/api/config', (route) => route.request().method() === 'PUT'
        ? route.fulfill({ json: { changes: [], restart_required: [] } })
        : route.continue());
      await openApp(page, skin);
      await withVm(page, `vm.errPanelOpen = false; vm._errHistory = ${SEED}; vm._errSeq = 100;`);

      const panel = page.locator('.err-panel');
      await page.locator('button.sb-err').click();
      await expect(panel).toBeVisible();
      await expect(panel.locator('.nt-row')).toHaveCount(12);

      // chip 计数基于全量历史, 切后可见行数必须等于 chip 上的数字
      const errorChip = panel.locator('.nt-chip').nth(1);
      const expected = Number((await errorChip.locator('.nt-count').innerText()).trim());
      expect(expected).toBeGreaterThan(0);
      await errorChip.click();
      await expect(errorChip).toHaveAttribute('aria-pressed', 'true');
      await expect.poll(() => panel.locator('.nt-row').count()).toBe(expected);

      // 搜索无匹配出空态, 清词后恢复
      await panel.locator('.nt-chip').first().click();
      await panel.locator('.nt-q').fill('no-such-keyword-xyz');
      await expect(panel.locator('.err-empty')).toBeVisible();
      await expect(panel.locator('.nt-row')).toHaveCount(0);
      await panel.locator('.nt-q').fill('');

      // 开面板后的新条目前出现唯一水位线, 且紧贴第一条新行
      await withVm(page, `vm.onErrlogEvent({seq: 9101, level: "ERROR", title: "new-error", detail: "${LONG_DETAIL}", src: "webui"});`);
      await expect(panel.locator('.nt-row')).toHaveCount(13);
      await expect(panel.locator('.nt-watermark')).toHaveCount(1);
      const wm = await panel.locator('.nt-watermark').evaluate((el) => ({
        cls: el.nextElementSibling ? el.nextElementSibling.className : '',
        text: el.nextElementSibling ? el.nextElementSibling.textContent || '' : '',
      }));
      expect(wm.cls).toContain('nt-row');
      expect(wm.text).toContain('new-error');

      // 展开只放开 clamp: 行高变大, 面板仍受 max-height 约束, 列表内滚承接溢出
      const target = panel.locator('.nt-row').filter({ hasText: 'new-error' }).first();
      const height = () => target.evaluate((el) => el.getBoundingClientRect().height);
      const before = await height();
      await target.locator('.nt-fold').click();
      expect(await height()).toBeGreaterThan(before + 1);
      const geo = await page.evaluate(`(() => {
        const p = document.querySelector('.err-panel');
        const l = p.querySelector('.nt-list');
        return { ph: p.getBoundingClientRect().height, ch: p.clientHeight,
          ls: l.scrollHeight, lc: l.clientHeight, oy: getComputedStyle(l).overflowY };
      })()`);
      expect(geo.ph).toBeLessThanOrEqual(561);
      expect(geo.ch).toBeLessThanOrEqual(561);
      expect(geo.oy).toBe('auto');
      expect(geo.ls).toBeGreaterThan(geo.lc);

      // Tab 必须经过 chip / 搜索 / 清空 / 行内按钮
      /** @type {string[]} */
      const seen = [];
      await panel.locator('.err-clear').focus();
      seen.push('err-clear');
      for (let i = 0; i < 18; i++) {
        await page.keyboard.press('Tab');
        seen.push(await page.evaluate('document.activeElement ? document.activeElement.className : ""'));
      }
      for (const cls of ['nt-chip', 'nt-q', 'err-clear', 'nt-fold', 'err-copy']) {
        expect(seen.some((c) => c.includes(cls)), `Tab 未经过 ${cls}: ${seen.join('|')}`).toBe(true);
      }

      // Esc 关闭且焦点归还状态栏入口; 关面板再开时水位快照失效
      await page.keyboard.press('Escape');
      await expect(panel).toHaveCount(0);
      await expect(page.locator('button.sb-err')).toBeFocused();
      await withVm(page, `vm.onErrlogEvent({seq: 9102, level: "INFO", title: "new-info", detail: "${LONG_DETAIL}", src: "webui"});`);
      await page.locator('button.sb-err').click();
      await expect(panel).toBeVisible();
      await expect(panel.locator('.nt-watermark')).toHaveCount(0);

      // 清空二次确认: 取消零写, 仅确认钮清历史
      const countBefore = await readInst(page, 'vm._errHistory.length');
      await panel.locator('.err-clear').click();
      await expect(panel.locator('.nt-confirm')).toBeVisible();
      await panel.locator('.nt-confirm-no').click();
      await expect(panel.locator('.nt-confirm')).toHaveCount(0);
      expect(await readInst(page, 'vm._errHistory.length')).toBe(countBefore);
      await panel.locator('.err-clear').click();
      await panel.locator('.nt-confirm-yes').click();
      await expect(panel.locator('.err-empty')).toBeVisible();
      expect(await readInst(page, 'vm._errHistory.length')).toBe(0);

      // reduced-motion 下动画归零
      await page.emulateMedia({ reducedMotion: 'reduce' });
      expect(await panel.evaluate((el) => getComputedStyle(el).animationDuration)).toBe('0s');

      // 面板仍开且搜索词非默认时, 经 VM 保存入口真发 PUT /api/config(非造请求)
      await panel.locator('.nt-q').fill('probe-write-leak');
      expect(await readInst(page, 'vm._ntQuery')).toBe('probe-write-leak');
      expect(await readInst(page, 'vm.errPanelOpen')).toBe(true);
      writes.length = 0;
      await withVm(page, 'return vm.cfgLoad().then(() => vm.cfgSave());');
      await expect.poll(() => writes.length, {
        message: '非默认视图态下未观察到 PUT /api/config', timeout: 15_000,
      }).toBeGreaterThan(0);
      expect(leaked, `面板视图态进了请求体: ${leaked.join('|')}`).toEqual([]);
    });
  });
}

/**
 * 四皮肤只读测量(非写路径验证): 真 toast 明细两节点 + 共载面块级排版。
 * 只做 VM 桩注入与几何读取 —— 不进设置页 / 不发写请求 / 不碰真实配置。
 */
for (const skin of SKINS_ALL) {
  test.describe(`真 toast 明细两行四皮肤只读测量 ${skin}`, () => {
    installRuntimeErrorGuard(test);

    test(`标题/明细两节点可见且明细在标题下方 @fast (${skin})`, async ({ page }) => {
      await openApp(page, skin);
      await withVm(page, 'vm.toast("标题", "error", null, { detail: "明细内容" });');
      const toastT = page.locator('.toast.error .toast-t').last();
      const toastS = page.locator('.toast.error .toast-s').last();
      await expect(toastT).toBeVisible();
      await expect(toastS).toBeVisible();
      const topT = await toastT.evaluate((el) => el.getBoundingClientRect().top);
      const topS = await toastS.evaluate((el) => el.getBoundingClientRect().top);
      expect(topS).toBeGreaterThan(topT);
    });

    test(`ok/warn/info toast 标题与明细两节点均非空 @fast (${skin})`, async ({ page }) => {
      await openApp(page, skin);
      await withVm(page, [
        'vm.toast("标题-ok", "ok", null, { detail: "明细-ok" });',
        'vm.toast("标题-warn", "warn", null, { detail: "明细-warn" });',
        'vm.toast("标题-info", "info", null, { detail: "明细-info" });',
      ].join('\n'));
      for (const kind of ['ok', 'warn', 'info']) {
        const toast = page.locator(`.toast.${kind}`).filter({
          has: page.locator('.toast-t', { hasText: `标题-${kind}` }),
        }).last();
        await expect(toast).toBeVisible();
        const title = toast.locator('.toast-t');
        const detail = toast.locator('.toast-s');
        await expect(title).not.toBeEmpty();
        await expect(detail).not.toBeEmpty();
        await expect(title).toHaveText(`标题-${kind}`);
        await expect(detail).toHaveText(`明细-${kind}`);
      }
    });

    test(`busy 原位结算 info 与 error 结果条两节点非空、明细按分流入史 @fast (${skin})`, async ({ page }) => {
      await openApp(page, skin);
      await withVm(page, `
        vm._errHistory = [];
        vm._errSeq = 0;
        const ref = vm._runningToast("进行中标题", "进行中明细");
        return vm._settleRunningToast(ref, "error", "结果标题", 6000, 1, "结果明细");
      `);
      // 原位 info 终态: 两节点非空, 不进历史(D7)
      const settled = page.locator('.toast.info').filter({
        has: page.locator('.toast-t', { hasText: '进行中标题' }),
      }).last();
      await expect(settled).toBeVisible();
      await expect(settled.locator('.toast-t')).toHaveText('进行中标题');
      await expect(settled.locator('.toast-s')).toHaveText('进行中明细');
      // 同流程另有 error 结果条: 两节点非空, 明细进历史
      const result = page.locator('.toast.error').filter({
        has: page.locator('.toast-t', { hasText: '结果标题' }),
      }).last();
      await expect(result).toBeVisible();
      await expect(result.locator('.toast-t')).toHaveText('结果标题');
      await expect(result.locator('.toast-s')).toHaveText('结果明细');
      const history = await readInst(page,
        'vm._errHistory.map((e) => e.kind + "|" + e.title + "|" + e.detail)');
      expect(history).toContain('error|结果标题|结果明细');
      expect(history.some((s) => s.includes('进行中标题')), 'busy 原位 info 终态不进历史').toBe(false);
    });
  });
}
