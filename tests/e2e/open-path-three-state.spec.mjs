// @ts-check
import { expect, test } from '@playwright/test';
import { SKINS } from './harness.mjs';
import { installRuntimeErrorGuard } from './lib/errors.mjs';
import { clickRow, ctxItemById, openApp } from './lib/gestures.mjs';
import { readInst, withVm } from './lib/vm.mjs';

/**
 * S1.2 / 计划 26-11-28-0730: 打开目标文件夹前端三态 —— 真浏览器双皮肤验两段式可见与幂等。
 * 判定主体在 node 电池真跑(test_webui_open_path_three_state.py), 本 spec 只验 DOM/观察面:
 *   <2s 全程零 toast / >2s busy 条 / 终态归档 busy 另起结果条 / 同目标连点只一发 / 失败复制兜底。
 * 注入只走 withVm 第 1 类(桩 api/waitCmd/copyText 控制两跳时序), 不真发 qB/系统打开请求。
 * 真实点击挂点走 ctxItemById('open-path')(gestures.mjs:26), 不经 vm 直调。
 */
/* 38a3e8774 通知标题明细显式契约: toast 条目字段 text -> title */
const OP_TOASTS = "(vm.toasts || []).map((t) => t.kind + '|' + t.title).filter((s) => /打开目标文件夹/.test(s))";

async function stubOpenPath(page) {
  await withVm(page, `
    vm.__opLog = [];
    vm.__opCopies = [];
    vm.__opResolve = null;
    const origApi = vm.api.bind(vm);
    vm.api = async (path, opt) => {
      if (path === '/api/open-path') {
        vm.__opLog.push(['post', JSON.parse(opt.body)]);
        return { queued: true, cmd_id: 'abcdef0123456789' };
      }
      return origApi(path, opt);
    };
    vm.copyText = (text, label) => { vm.__opCopies.push([text, label]); };
    vm.waitCmd = (cmdId) => new Promise((resolve) => {
      vm.__opLog.push(['wait', cmdId]);
      vm.__opResolve = (receipt) => { vm.__opResolve = null; resolve(receipt); };
    });
    return true;
  `);
}

async function clickOpenPath(page) {
  await clickRow(page, page.locator('.group-row').first(), { button: 'right' });
  await ctxItemById(page, 'open-path').click();
}

async function release(page, receipt) {
  await withVm(page, `if (vm.__opResolve) vm.__opResolve(${JSON.stringify(receipt)}); return true;`);
}

for (const skin of SKINS) {
  test.describe(`打开目标文件夹三态 ${skin}`, () => {
    installRuntimeErrorGuard(test);

    test(`<2s 零 toast / 终态一条结果 @fast (${skin})`, async ({ page }) => {
      await openApp(page, skin);
      await stubOpenPath(page);
      await clickOpenPath(page);

      // POST 已即时回执, waitCmd 挂起未放闸 —— 2s 内没有任何提示条(busy 也不能冒)
      expect(await readInst(page, OP_TOASTS)).toEqual([]);
      expect(await readInst(page, "vm.__opLog.map((e) => e[0])")).toEqual(['post', 'wait']);

      await release(page, { ok: true, truth: { opened: '/data/A', select: false } });
      await expect.poll(() => readInst(page, OP_TOASTS), { timeout: 8_000 })
        .toEqual(['ok|已打开目标文件夹: /data/A']);
      expect(await readInst(page, "vm.__opLog.filter((e) => e[0] === 'post').length")).toBe(1);
    });

    test(`>2s busy 两段式 / 连点单任务 / 失败复制兜底 @fast (${skin})`, async ({ page }) => {
      await openApp(page, skin);
      await stubOpenPath(page);
      await clickOpenPath(page);
      // 同目标连点: 闸在场, 第二发连 POST 都不发
      await clickOpenPath(page);
      expect(await readInst(page, "vm.__opLog.filter((e) => e[0] === 'post').length")).toBe(1);

      // 2s 延迟到点才亮 busy, 此时尚未结算
      await expect.poll(() => readInst(page, OP_TOASTS), { timeout: 8_000 })
        .toEqual(['busy|打开目标文件夹…']);
      await release(page, { ok: false, error: '打开目标文件夹超时: Shell 段超过 8 秒', status: 'error' });

      // 两段式: busy 归档成中性 info 留在队列, 结果条另起一条(不是原位改字)
      await expect.poll(() => readInst(page, OP_TOASTS), { timeout: 8_000 }).toEqual([
        'info|打开目标文件夹…',
        'error|打开目标文件夹失败: 打开目标文件夹超时: Shell 段超过 8 秒',
      ]);
      await expect.poll(() => readInst(page, 'vm.__opCopies.length')).toBe(1);
      expect(await readInst(page, 'vm.__opCopies[0][1]')).toBe('目标路径');
    });
  });
}
