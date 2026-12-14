// @ts-check
import { expect, test } from '@playwright/test';
import { SKINS } from './harness.mjs';
import { installRuntimeErrorGuard } from './lib/errors.mjs';
import { openApp } from './lib/gestures.mjs';
import { SKIP_PRECHECK, requireMode } from './lib/mode.mjs';
import { readInst, withVm } from './lib/vm.mjs';

/**
 * 对话框回执桩模式的浏览器消费(plan 26-12-13-1656 §4.3 / S2 e2e):
 * 1) E2E_SKIP_PRECHECK=need-force|forbidden|mixed —— 桩命令泵伪造 skip_check_precheck
 *    的 truth.results 三分流, 真前端 _skipPrecheck 按 counts 渲染预检行与三态按钮;
 * 2) E2E_CMD_RESULT=probe —— 移动命令两段回执: warn+probing 受理开探测中模态并登记
 *    待续收口人, 桩延迟 2s 经 set_result 补发同 cmd_id 的 ok+confirm 终态, SSE 触发
 *    _relocateProbeTerminal -> 关探测窗 -> 开「需确认: 迁移方式」二次确认框。
 *
 * 门控走 requireMode(lib/mode.mjs), skip 消息带当前 env 值; 判定主体(三分流渲染语句/命令
 * 载荷)另有 node 电池与单测守阵, 本 spec 只钉真浏览器里"桩回执到前端渲染"这条接缝。
 * 桩函数自身的回执形状另有非浏览器守阵 tests/unit/test_ui_harness_receipt_modes.py。
 */
const H = (i) => i.toString(16).padStart(40, '0');
const TARGETS = [H(0), H(1), H(2)];

/** 三枚目标在桩 case 分支下的确定性分流: need-force 末枚 force; forbidden 全 blocked;
 *  mixed 依 i%3 = blocked/force/ok。按钮态与计数行文案 _skipVerdictRows/_skipPrecheck 同形。 */
const VERDICT = {
  // gate 码经 drawer.js SKIP_GATE_LABELS 翻成短标签再拼进 verdict 行: dedup -> 今日已跳检,
  // filelist -> 丢失文件(计划 26-10-05-0314 S4 既有口径, §3.8「按原因分组」未改文案)。
  'need-force': {
    summary: '可跳检 2 / 需强制 1 / 禁止 0', tone: 'warn',
    okDisabled: false, okText: '跳检 2 个可跳检的', extraText: '强制跳检全部 3',
    gates: ['需强制 · 今日已跳检 ×1'],
  },
  forbidden: {
    summary: '可跳检 0 / 需强制 0 / 禁止 3', tone: 'error',
    okDisabled: true, extraText: '',
    gates: ['禁止 · 丢失文件 ×3'],
  },
  mixed: {
    summary: '可跳检 1 / 需强制 1 / 禁止 1', tone: 'error',
    okDisabled: true, extraText: '',
    gates: ['禁止 · 丢失文件 ×1', '需强制 · 今日已跳检 ×1'],
  },
};

for (const skin of SKINS) {
  test.describe(`对话框回执桩模式 ${skin}`, () => {
    installRuntimeErrorGuard(test);

    test.describe('跳检预检三分流', () => {
      requireMode(test, { skipPrecheck: ['need-force', 'forbidden', 'mixed'] });

      test(`预检 verdict 渲染与按钮三态 @fast (${skin})`, async ({ page }) => {
        const want = VERDICT[/** @type {keyof typeof VERDICT} */ (SKIP_PRECHECK)];
        await openApp(page, skin);
        // 注入第 1 类(开框): 直接进 _skipCheckDialog, 预检 POST 仍走真桩命令泵(不 mock 回执)。
        await withVm(page, `
          vm.__skipDone = vm._skipCheckDialog(
            ${JSON.stringify(TARGETS)},
            { mode: 'bulk', groupKeys: [], memberHashes: ${JSON.stringify(TARGETS)} }
          );
          return true;
        `);
        // 进框即 okDisabled + busy; 回执落袋后 busy 清掉 —— 以 busy 翻转作同步点(不睡等).
        await expect.poll(
          () => readInst(page, 'vm.modal && vm.modal.busy === false'),
          { message: '跳检预检回执未落袋(modal.busy 仍 true)', timeout: 15_000 },
        ).toBe(true);

        const rows = await readInst(page,
          'vm.modal.verdict.map((r) => ({ label: r.label, value: r.value, tone: r.tone }))');
        expect(Array.isArray(rows)).toBe(true);
        const countRow = rows.find((r) => r.label === '预检');
        expect(countRow, `预检计数行失踪: ${JSON.stringify(rows)}`).toBeTruthy();
        expect(countRow.value).toBe(want.summary);
        expect(countRow.tone).toBe(want.tone);
        for (const gate of want.gates)
          expect(rows.some((r) => r.label.startsWith(gate)), `缺原因行 ${gate}`).toBe(true);

        expect(await readInst(page, 'vm.modal.okDisabled')).toBe(want.okDisabled);
        expect(await readInst(page, 'vm.modal.extraText')).toBe(want.extraText);
        if (want.okText) expect(await readInst(page, 'vm.modal.okText')).toBe(want.okText);
        await withVm(page, 'vm.resolveModal(false); return true;');
      });
    });

    test.describe('移动探测两段回执', () => {
      requireMode(test, { cmdResult: 'probe' });

      test(`受理段与晚到 confirm 终态 @fast (${skin})`, async ({ page }) => {
        await openApp(page, skin);
        // 注入第 1 类: 直接投递移动命令, 两段回执全由桩命令泵 + SSE 真发, 不 mock waitCmd。
        await withVm(page, `
          vm.__probeResult = null;
          vm.__probeRun = vm._bulkEditPost(
            { groupKeys: [], memberHashes: [${JSON.stringify(H(0))}] },
            'location', { location: '/e2e/probe-dst' }, '批量移动'
          ).then((v) => { vm.__probeResult = v; return v; });
          return true;
        `);
        // 第一跳: warn+probing 受理 -> 登记同 cmd_id 的待续收口人, 投递返回 "probing"。
        // 探测中模态由 submitMoveDialog 开; 本用例直投 _bulkEditPost, 只钉桩回执接缝,
        // 不断言 _relocateProbingOpen / modal.probeBusy 两个对话框层派生态。
        await expect.poll(
          () => readInst(page, 'vm.__probeResult'),
          { message: 'probe 受理段未到(桩未回 warn+probing)', timeout: 15_000 },
        ).toBe('probing');
        const cmdId = await readInst(page, 'vm._relocateProbeCmdId');
        expect(typeof cmdId === 'string' && cmdId.length > 0, '受理段应记住 cmd_id').toBe(true);
        expect(await readInst(page,
          `vm._probeContinuations && vm._probeContinuations.has(${JSON.stringify(cmdId)})`),
        '受理段登记同 cmd_id 的待续收口人').toBe(true);

        // 第二跳: 桩延迟补发 ok+confirm 终态 -> SSE 待续分派 -> 待续收口人摘除。
        // 只钉「晚到终态真被 SSE 消费」这条回执接缝; 探测窗关闭后的 no-popup 行为属
        // D30(S2-C 前端), 见下方 skipped 用例, 本用例不再断言二次确认框形态。
        await expect.poll(
          () => readInst(page,
            `!vm._probeContinuations || !vm._probeContinuations.has(${JSON.stringify(cmdId)})`),
          { message: '晚到 confirm 终态未到(待续收口人未消费)', timeout: 20_000 },
        ).toBe(true);
      });

      // D30 / Q28 (plan 26-12-13-1656 §3.8 / §06 D30): 用户关闭探测窗后, 晚到的
      // "需确认" 终态不得再弹二次确认框; 只应落通知面板 + toast「迁移在等确认，请重新发起移动」。
      // base 的 _relocateProbeTerminal 仍会开框(drawer.js), no-popup 行为在 S2-C 前端落地;
      // 本用例显式 SKIP, 只钉目标行为, 不留"靠违反 D30 才通过"的活断言。
      test(`D30 关探测窗后晚到 confirm 不弹框只提示 (${skin})`, async ({ page }) => {
        test.skip(true, 'D30 no-popup behavior lands in S2-C frontend');
        await openApp(page, skin);
        await withVm(page, `
          vm.__probeResult = null;
          vm.__probeRun = vm._bulkEditPost(
            { groupKeys: [], memberHashes: [${JSON.stringify(H(0))}] },
            'location', { location: '/e2e/probe-dst' }, '批量移动'
          ).then((v) => { vm.__probeResult = v; return v; });
          return true;
        `);
        await expect.poll(
          () => readInst(page, 'vm.__probeResult'),
          { message: 'probe 受理段未到(桩未回 warn+probing)', timeout: 15_000 },
        ).toBe('probing');
        // Simulate the user closing the probe window ("close window, backend continues"):
        // set the closed state FIRST, then settle the singleton modal via resolveModal(false).
        // Same order as _relocateProbeTerminal (drawer.js:722-725) -- it skips the
        // false -> _relocateProbeCancel branch in _openRelocateProbeModal, so the
        // _relocateProbeCmdId continuation stays registered for the late terminal.
        await withVm(page, `
          vm._relocateProbingOpen = false;
          vm.resolveModal(false);
          return true;
        `);
        expect(await readInst(page,
          '!!(vm._probeContinuations && vm._probeContinuations.has(vm._relocateProbeCmdId))'),
        'close-window must keep the cmd_id continuation for the late terminal').toBe(true);
        // 晚到 confirm 终态抵达后: 不得出现「需确认: 迁移方式」二次确认框。
        await expect.poll(
          () => readInst(page, 'vm.modal && vm.modal.visible ? vm.modal.title : ""'),
          { timeout: 20_000 },
        ).not.toBe('需确认: 迁移方式');
        // 同时应落通知面板/toast 一条含目标文案的提示(当前 base 尚未实现, S2-C 补)。
        const notices = await readInst(page,
          'JSON.stringify((vm.errHistory || vm._errHistory || []).map((n) => n.title || n.text || n.detail || ""))');
        expect(notices.includes('迁移在等确认，请重新发起移动')).toBe(true);
      });
    });
  });
}
