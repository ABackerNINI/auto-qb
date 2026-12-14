// @ts-check
import { expect, test } from '@playwright/test';
import { SKINS } from './harness.mjs';
import { installRuntimeErrorGuard } from './lib/errors.mjs';
import { openApp } from './lib/gestures.mjs';
import { readInst, withVm } from './lib/vm.mjs';

/**
 * S2-b / 双跳时序(计划 26-11-27-0530): transfer 受理段 POST 返回后本地渲染,
 * 终态回执到达才结算三件套; 已结算行不得被后到的受理段渲染降级回「后台验证中」。
 * 判定主体在 node 电池真跑(test_transfer_flow_confirm.py), 本 spec 在真浏览器双皮肤
 * (SKINS: prism/atlas, 模板与 CSS 是 shared 单点)验两段可见与幂等的 DOM 侧观感,
 * 并验结算按 status/code 只移除成功且源已删的选择行(失败/跳过/source_delete_failed 保留)。
 * 注入只走 withVm 第 1 类(桩 POST/waitCmd/setRowIcon 控制两跳时序), 不真发 qB 请求。
 */
for (const skin of SKINS) {
  test.describe(`转移两段回执 ${skin}`, () => {
    installRuntimeErrorGuard(test);

    test(`受理段先到 / 终态后到 / 已结算不降级 @fast (${skin})`, async ({ page }) => {
      await openApp(page, skin);

      // 桩两跳: POST 立即回 cmd_id -> 受理段 pending「后台验证中」可见;
      // waitCmd 挂起等 __tfResolve -> 终态回执才结算。setRowIcon 落内存探针。
      await withVm(page, `
        vm.__tfIcons = {}; vm.__tfLog = []; vm.__tfSettled = null;
        const origApi = vm.api.bind(vm);
        vm.api = async (path, opt) => {
          if (path === '/api/transfer/run') {
            vm.__tfPosted = JSON.parse(opt.body);
            return { cmd_id: 'c-e2e' };
          }
          return origApi(path, opt);
        };
        vm.setRowIcon = (h, kind, msg) => {
          vm.__tfIcons[h] = { kind, msg }; vm.__tfLog.push([h, kind, msg]);
        };
        vm._runningToast = () => ({ tid: -1 });
        vm._finishToast = () => {};
        vm._settleRunningToast = () => Promise.resolve();
        vm.transferTargetsReload = () => Promise.resolve();
        vm.selMembers = ['ee01', 'ee-other'];
        vm.__tfCleared = 0;
        vm.clearSelection = () => { vm.__tfCleared += 1; };
        const origSettle = vm._transferSettleIcon.bind(vm);
        vm._transferSettleIcon = (settled, h, k, r) => {
          vm.__tfSettled = settled; return origSettle(settled, h, k, r);
        };
        vm.__tfResolve = null;
        vm.waitCmd = () => new Promise((r) => {
          vm.__tfResolve = () => r({ ok: true, truth: { results: [
            { hash: 'ee01', '状态': '成功', '原因': '', status: 'success', code: '' },
          ] } });
        });
        vm._transferRunning = false;
        vm.__tfRun = vm._transferExec('副种机', '副种机', ['ee01'], [], false);
      `);

      // 第一跳: POST 已回, 受理段 pending + 「后台验证中」可见, 尚未结算
      await expect.poll(() => readInst(page, "vm.__tfIcons.ee01 && vm.__tfIcons.ee01.msg")).toBe('后台验证中');
      expect(await readInst(page, "vm.__tfIcons.ee01.kind")).toBe('pending');
      expect(await readInst(page, "vm.__tfSettled")).toBe(null);

      // 第二跳: 放终态回执 -> 三件套结算(行内 ok / toast ok / 目标缓存刷新)
      await withVm(page, `vm.__tfResolve(); return true;`);
      await readInst(page, `vm.__tfRun.then(() => true)`);
      expect(await readInst(page, "vm.__tfIcons.ee01.kind")).toBe('ok');
      expect(await readInst(page, "vm.__tfLog.length")).toBe(2);
      // D11: 只把成功且源已删的 ee01 移出选择, 其余保持选中且不清全部
      expect(await readInst(page, "vm.selMembers")).toEqual(['ee-other']);
      expect(await readInst(page, "vm.__tfCleared")).toBe(0);

      // 双跳竞态: 终态已记账后, 后到的受理段渲染不得降级已结算行
      await withVm(page, `vm._transferRenderAccepted(['ee01'], vm.__tfSettled, 40000); return true;`);
      expect(await readInst(page, "vm.__tfIcons.ee01.kind")).toBe('ok');
      expect(await readInst(page, "vm.__tfLog.length")).toBe(2);
    });

    test(`部分失败只移除成功且源已删行; 失败/跳过/源删除失败保持选中 @fast (${skin})`, async ({ page }) => {
      await openApp(page, skin);
      // 回执 status/code 继续在 truth 里; 中文键故意反着给也不影响分流(以 status 为准)。
      await withVm(page, `
        vm.__tfIcons = {}; vm.__tfLog = []; vm.__tfCleared = 0;
        vm.selMembers = ['p-ok', 'p-fail', 'p-src', 'p-skip', 'p-other'];
        const origApi = vm.api.bind(vm);
        vm.api = async (path, opt) => {
          if (path === '/api/transfer/run') return { cmd_id: 'c-prune' };
          return origApi(path, opt);
        };
        vm.setRowIcon = (h, kind, msg) => { vm.__tfIcons[h] = { kind, msg }; vm.__tfLog.push([h, kind, msg]); };
        vm._runningToast = () => ({ tid: -1 });
        vm._finishToast = () => {};
        vm._settleRunningToast = () => Promise.resolve();
        vm.transferTargetsReload = () => Promise.resolve();
        vm.clearSelection = () => { vm.__tfCleared += 1; };
        vm._transferRunning = false;
        vm.waitCmd = () => Promise.resolve({ ok: true, truth: { results: [
          { hash: 'p-ok', status: 'success', reason: '机器成功', code: '' },
          { hash: 'p-fail', status: 'failed', reason: '导出失败', code: 'export_failed' },
          { hash: 'p-src', status: 'success', reason: '源删除失败, 源已保留', code: 'source_delete_failed' },
          { hash: 'p-skip', status: 'skipped', reason: '目标已存在', code: 'duplicate' },
        ] } });
        vm.__tfRun = vm._transferExec('副种机', '副种机', ['p-ok', 'p-fail', 'p-src', 'p-skip'], [], false);
      `);
      await readInst(page, `vm.__tfRun.then(() => true)`);

      expect(await readInst(page, "vm.__tfIcons['p-ok'].kind")).toBe('ok');
      expect(await readInst(page, "vm.__tfIcons['p-fail'].kind")).toBe('error');
      expect(await readInst(page, "vm.__tfIcons['p-src'].kind")).toBe('ok');
      expect(await readInst(page, "vm.__tfIcons['p-skip'].kind")).toBe('warn');
      // 只移除 success + code != source_delete_failed 的 p-ok; 其余保持选中, 且不清全部
      expect(await readInst(page, "vm.selMembers")).toEqual(['p-fail', 'p-src', 'p-skip', 'p-other']);
      expect(await readInst(page, "vm.__tfCleared")).toBe(0);
    });
  });
}
