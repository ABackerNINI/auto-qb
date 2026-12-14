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
 * 2) E2E_CMD_RESULT=probe —— 移动命令两段回执: warn+probing 受理登记待续收口人,
 *    桩延迟 2s 经 set_result 补发同 cmd_id 的 ok+confirm 终态, SSE 触发
 *    _relocateProbeTerminal -> D30 关窗分支只落通知面板 + toast; 关窗走真
 *    「关闭窗口(后台继续)」钮(结构化骨架 dlgOk -> dlgActs.onOk), 不直接改 vm 状态;
 *    窗仍开着才走「需确认: 迁移方式」二次确认框(node 电池断言)。
 *
 * 门控走 requireMode(lib/mode.mjs), skip 消息带当前 env 值; 判定主体(三分流渲染语句/命令
 * 载荷)另有 node 电池与单测守阵, 本 spec 只钉真浏览器里"桩回执到前端渲染"这条接缝。
 * 桩函数自身的回执形状另有非浏览器守阵 tests/unit/test_ui_harness_receipt_modes.py。
 */
const H = (i) => i.toString(16).padStart(40, '0');
const TARGETS = [H(0), H(1), H(2)];

/** 三枚目标在桩 case 分支下的确定性分流: need-force 末枚 force; forbidden 全 blocked;
 *  mixed 依 i%3 = blocked/force/ok。结构化视图字段与 _skipDialogView/_skipPrecheck 同形。 */
const VERDICT = {
  // gate 码经 drawer.js SKIP_GATE_LABELS 翻成短标签再拼进分组行: dedup -> 今日已跳检,
  // filelist -> 丢失文件(既有口径, §3.8「按原因分组」未改文案)。
  'need-force': {
    summary: '可跳检 2 / 需强制 1 / 禁止 0', tone: 'warn', blockTitle: '需强制', blockNote: '1 个',
    meta: ['可跳检 2', '需强制 1', '禁止 0'],
    ok: { text: '跳检 2 个可跳检', disabled: false, tip: '' }, forceOpt: '仍要强制跳检 1 个',
    gates: ['需强制 · 今日已跳检 ×1'],
  },
  forbidden: {
    summary: '可跳检 0 / 需强制 0 / 禁止 3', tone: 'error', blockTitle: '禁止', blockNote: '3 个',
    meta: ['可跳检 0', '需强制 0', '禁止 3'],
    ok: { text: '跳检 3 个', disabled: true, tip: '有 3 个目标被禁止跳检，先解决原因' }, forceOpt: '',
    gates: ['禁止 · 丢失文件 ×3'],
  },
  mixed: {
    summary: '可跳检 1 / 需强制 1 / 禁止 1', tone: 'error', blockTitle: '禁止', blockNote: '1 个',
    meta: ['可跳检 1', '需强制 1', '禁止 1'],
    ok: { text: '跳检 3 个', disabled: true, tip: '有 1 个目标被禁止跳检，先解决原因' }, forceOpt: '',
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
        // 进框即 dlg.busy 非空 + ok 禁用; 回执落袋后 dlg.busy 清空 —— 以该翻转作同步点(不睡等).
        await expect.poll(
          () => readInst(page, 'vm.modal && vm.modal.kind === "structured" && vm.modal.dlg.busy === ""'),
          { message: '跳检预检回执未落袋(modal.dlg.busy 仍非空)', timeout: 15_000 },
        ).toBe(true);

        const dlg = await readInst(page, `({
          blocks: vm.modal.dlg.blocks.map((b) => ({
            title: b.title, note: b.note, tone: b.tone,
            rows: b.rows.map((r) => ({ name: r.name, text: r.text })),
          })),
          ok: vm.modal.dlg.ok, meta: vm.modal.dlg.meta,
          opts: vm.modal.dlg.opts.map((o) => ({ label: o.label, checked: o.checked, danger: o.danger })),
        })`);
        expect(dlg.blocks[0].title, '固定代价块必须始终在').toBe('跳检的代价');
        expect(dlg.blocks[0].rows.length).toBe(4);
        const verdictBlock = dlg.blocks.find((b) => b.title === want.blockTitle);
        expect(verdictBlock, `预检分流块失踪: ${JSON.stringify(dlg.blocks)}`).toBeTruthy();
        expect(verdictBlock.note).toBe(want.blockNote);
        expect(verdictBlock.tone).toBe(want.tone);
        expect(verdictBlock.rows.some((r) => r.name === '预检' && r.text === want.summary),
          `预检计数行失踪: ${JSON.stringify(verdictBlock.rows)}`).toBe(true);
        for (const gate of want.gates)
          expect(verdictBlock.rows.some((r) => r.name.startsWith(gate)), `缺原因行 ${gate}`).toBe(true);
        expect(dlg.ok).toEqual(want.ok);
        expect(dlg.meta).toEqual(want.meta);
        if (want.forceOpt)
          expect(dlg.opts).toEqual([{ label: want.forceOpt, checked: false, danger: true }]);
        else
          expect(dlg.opts).toEqual([]);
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
        // 只钉「晚到终态真被 SSE 消费」这条回执接缝; 本用例不直接开探测窗, 走 D30 关窗
        // 分支(只提示不弹框), 二次确认框形态由下方 D30 用例与 node 电池分工断言。
        await expect.poll(
          () => readInst(page,
            `!vm._probeContinuations || !vm._probeContinuations.has(${JSON.stringify(cmdId)})`),
          { message: '晚到 confirm 终态未到(待续收口人未消费)', timeout: 20_000 },
        ).toBe(true);
      });

      // D30 / Q28 (plan 26-12-13-1656 §3.8 / §06 D30): 用户关闭探测窗后, 晚到的
      // "需确认" 终态不得再弹二次确认框; 只落通知面板(warn) + toast「迁移在等确认，请重新发起移动」。
      // S2-B 的旧用例直接改 vm._relocateProbingOpen 绕开了真 UI —— 那条路径线上不可达。
      // 现在开真探测中模态并点「关闭窗口(后台继续)」钮, 走 dlgOk -> dlgActs.onOk -> p.then 真路径。
      test(`D30 关探测窗后晚到 confirm 不弹框只提示 (${skin})`, async ({ page }) => {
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
        const cmdId = await readInst(page, 'vm._relocateProbeCmdId');
        expect(typeof cmdId === 'string' && cmdId.length > 0, '受理段应记住 cmd_id').toBe(true);
        expect(await readInst(page,
          `vm._probeContinuations && vm._probeContinuations.has(${JSON.stringify(cmdId)})`),
        '受理段登记同 cmd_id 的待续收口人').toBe(true);
        // 生产里这步由 submitMoveDialog 做; 这里直投 _bulkEditPost 后补开同一个真模态,
        // 保证关窗手势打在「关闭窗口(后台继续)」钮上而非操纵 vm 内部状态。
        await withVm(page, `
          vm._openRelocateProbeModal(vm._relocateProbeCmdId);
          return true;
        `);
        // 结构化骨架的确认钮在 .dlg-actions 内(中性样式, 不再是通用框的 ghost 次钮)。
        const closeBtn = page.locator('.modal-actions .dlg-actions .bt', { hasText: '关闭窗口(后台继续)' });
        await expect(closeBtn, '探测中模态应渲染后台继续关闭钮').toBeVisible();
        // 给待续收口人挂号: 证明晚到 confirm 真被 SSE 分派进 _relocateProbeTerminal。
        await withVm(page, `
          vm.__d30Terminal = [];
          const cid = vm._relocateProbeCmdId;
          const fn = vm._probeContinuations.get(cid);
          vm._probeContinuations.set(cid, (rec) => {
            const s = (rec && rec.truth && rec.truth.summary) || {};
            vm.__d30Terminal.push((rec && rec.status) + '|' + (s.confirm || 0));
            return fn(rec);
          });
          return true;
        `);
        await closeBtn.click();
        expect(await readInst(page, 'vm._relocateProbingOpen'),
          '真关窗必须先清 probing 旗标').toBe(false);
        expect(await readInst(page,
          `!!(vm._probeContinuations && vm._probeContinuations.has(${JSON.stringify(cmdId)}))`),
        'close-window must keep the cmd_id continuation for the late terminal').toBe(true);
        // 晚到 confirm 终态抵达后: 不得出现「需确认: 迁移方式」二次确认框。
        // 以通知落袋作同步点 —— 空 modal.title 会立刻满足 not.toBe, 不能当终态已到。
        const noticeExpr = 'JSON.stringify((vm.errHistory || vm._errHistory || []).map((n) => n.title || n.text || n.detail || ""))';
        await expect.poll(
          () => readInst(page, noticeExpr),
          { message: 'D30 晚到 confirm 未落通知面板', timeout: 20_000 },
        ).toContain('迁移在等确认，请重新发起移动');
        expect(await readInst(page, 'vm.__d30Terminal.join(",")'),
          '晚到 confirm 必须真被分派进 _relocateProbeTerminal').toContain('ok|1');
        await expect.poll(
          () => readInst(page, '(vm.toasts || []).map((t) => t.kind + "|" + t.title).join(",")'),
          { message: 'D30 晚到 confirm 未落 warn toast', timeout: 5_000 },
        ).toContain('warn|迁移在等确认，请重新发起移动');
        await expect.poll(
          () => readInst(page, 'vm.modal && vm.modal.visible ? vm.modal.title : ""'),
          { timeout: 5_000 },
        ).not.toBe('需确认: 迁移方式');
      });
    });
  });
}
