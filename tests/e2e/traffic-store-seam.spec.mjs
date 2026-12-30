// @ts-check
/**
 * S7 e2e(plan 26-12-07-1911): /api/events 真 SSE 线桩逐连回 beat + retry 重连成稳定拍源,
 * 流量数据走生产事件泵与 GET 桩, 不伪造 EventSource。探针 = vm 包装(_qbChartBuild 计数 /
 * _qbTrafficBeat 记时刻与 seq) + fxBeatAt 采样面; 判据 = 每拍窗 <=1 建图、renderSeq 跟快照、
 * 同 seq 零重复、hidden 落袋零渲染且回场 hiddenPhase 翻转一次落地; 建图按探针记录的
 * beat 序号归属(而非 Date.now() 毫秒窗, 避免跨毫秒时上一拍建图误入下一拍窗)。
 *
 * ## 测试计划(plan 26-12-07-1911 §06 S7 / §08 四症状的桩面覆盖, 每条 test 一行)
 * - 同拍一次渲染: SSE 帧与 GET 对账交错落袋(停泵触发 watchdog GET → 立刻开泵)后跑 4 拍,
 *   至少一次建图证数据没冻住; 每 beat 窗 <=1 次 _qbChartBuild、renderSeq 与该拍快照 seq 对齐、
 *   fxBeatAt 单调不回退、相邻 beat 间隔稳定(800~4000ms), 证明 SSE/GET 到达不额外起拍。
 * - 同 seq 幂等: 泵只落首帧且 30s 步进(steps=1), 先等 renderSeq 追平首帧快照再开观察窗,
 *   观察窗按「同 seq 零建图 / 新 seq 恰一次建图」逐拍裁决(容忍 30s GET 对账合法新 seq),
 *   至少 2 拍同 seq 静默 + 间隔稳定, 证明静默拍不重渲染。
 * - hidden 零渲染 + 回场一次 rewin: 合成 hidden 后等 store seq 前进且 SSE beat 再到达,
 *   _qbChartBuild/转发 beats 计数不变; 回前台 visibilitychange 由 hiddenPhase 翻转直接
 *   一次落地到当时快照尾(S6, 26-12-09-0651 起无 resumeRewin 标记), 显示列尾/锚 ==
 *   当时快照尾; 随后首拍 beat 至多再落一次新 seq, 证明隐藏期零提交、回场不拆步追赶。
 */
import { expect, test } from '@playwright/test';
import { SKINS } from './harness.mjs';
import { openApp } from './lib/gestures.mjs';
import { readInst, withVm } from './lib/vm.mjs';
import { pumpStart, pumpStop, pumpStatus, pumpT0, waitStreamLive } from './lib/traffic-stream.mjs';
import { installRouteCleanup } from './lib/route-cleanup.mjs';

installRouteCleanup(test);

const N = 60;
const SI = 2;
const BEAT_RETRY = 1500;

function makePayload(base, up = 1000, dl = 2000) {
  const points = new Array(N), totals = new Array(N);
  for (let i = 0; i < N; i++) {
    const t = base + i * SI;
    points[i] = { t, dl, up };
    totals[i] = { t, dl, up };
  }
  return { points, totals, limits: [], meta: { window: '24h', interval_s: SI,
    sample_interval_s: SI, schema: 2, stride: 1, source: 'qb', stale: false,
    server_started_at: base - 3600 } };
}

/** 真 SSE 线桩: 每连回一帧 beat 后关闭, EventSource 按 retry 重连 => 稳定 1.5s 拍源 */
async function stubBeatWire(page) {
  await page.route((url) => url.pathname === '/api/events', (route) =>
    route.fulfill({ status: 200,
      headers: { 'content-type': 'text/event-stream', 'cache-control': 'no-cache' },
      body: `retry: ${BEAT_RETRY}\nevent: beat\ndata: {"ver":1}\n\n` }));
}

/** GET 对账桩: 计数用于等 watchdog 重拉; 列静态(base 一次算定, 泵尾点恒 > 列末) */
async function stubTrafficColumn(page) {
  const b0 = Math.floor(Date.now() / 1000 / SI) * SI - (N - 1) * SI;
  let loads = 0;
  await page.route('**/api/traffic/qb/torrent/*', (route) => {
    loads++;
    return route.fulfill({ json: makePayload(b0) });
  });
  return () => loads;
}

async function stubFlags(page) {
  await page.route('**/api/webui/flags', async (route) => {
    const json = await (await route.fetch()).json();
    return route.fulfill({ json: { ...json, qb_traffic_enabled: true } });
  });
}

async function openTorrentTraffic(page) {
  await page.click('nav.tabs [data-view="torrents"]');
  await expect(page.locator('.torrent-row').first()).toBeVisible({ timeout: 15_000 });
  await page.dblclick('.torrent-row >> nth=0', { force: true });
  const drawer = page.locator('.drawer-dock > .drawer');
  await expect(drawer).toBeVisible({ timeout: 5_000 });
  await drawer.locator('.drawer-tabs button', { hasText: /^流量 / }).click();
  await expect(drawer.locator('.qb-chart-host canvas')).toBeVisible({ timeout: 15_000 });
  return drawer;
}

async function streamScope(page) {
  const hash = await readInst(page, 'vm.drawer && vm.drawer.hash');
  if (!hash) throw new Error('drawer.hash 取不到(种子抽屉未开)');
  return 'torrent:' + hash;
}

async function openChart(page, request, pumpCfg) {
  await pumpStop(request).catch(() => null);
  await stubFlags(page);
  await stubBeatWire(page);
  const getLoads = await stubTrafficColumn(page);
  await openApp(page, SKINS[0]);
  await installProbe(page);
  await openTorrentTraffic(page);
  await waitStreamLive(page);
  if (pumpCfg) await pumpStart(request, { scope: await streamScope(page), ...pumpCfg });
  return getLoads;
}

/** 注入计数探针: 包装真方法, return 原值; 不触碰 store / 数据面 */
async function installProbe(page) {
  await withVm(page, `
    if (!vm.__seamProbe) {
      const origBuild = vm._qbChartBuild;
      const origBeat = vm._qbTrafficBeat;
      const rec = { builds: [], beats: [], activeBeat: -1 };
      vm.__seamProbe = rec;
      vm._qbChartBuild = function (scope) {
        const st = vm._qbStreams && vm._qbStreams[scope];
        rec.builds.push({ at: Date.now(), beat: rec.activeBeat,
          seq: st && st.store ? st.store.getSnapshot().seq : 0 });
        return origBuild.apply(this, arguments);
      };
      vm._qbTrafficBeat = function () {
        const st = vm._qbStreams && vm._qbStreams.torrent;
        rec.beats.push({ at: Date.now(), fx: vm.fxBeatAt || 0,
          seq: st && st.store ? st.store.getSnapshot().seq : 0, renderSeq: 0 });
        rec.activeBeat = rec.beats.length - 1;
        const r = origBeat.apply(this, arguments);
        rec.beats[rec.beats.length - 1].renderSeq = st ? (st.renderSeq || 0) : 0;
        rec.activeBeat = -1;
        return r;
      };
    }
    return true;`);
}

const probe = (page) => withVm(page, `return vm.__seamProbe
  ? { builds: vm.__seamProbe.builds.slice(), beats: vm.__seamProbe.beats.slice() }
  : { builds: [], beats: [] };`);
const resetProbe = (page) => withVm(page, `if (vm.__seamProbe) {
  vm.__seamProbe.builds.length = 0; vm.__seamProbe.beats.length = 0; } return true;`);
const waitBeats = (page, n) => expect.poll(async () => (await probe(page)).beats.length, {
  message: `${n} 拍 beat 未在 30s 内到达(SSE 线桩断拍)`, timeout: 30_000,
}).toBeGreaterThanOrEqual(n);
const seqOf = (page) => readInst(page,
  'vm._qbStreams && vm._qbStreams.torrent && vm._qbStreams.torrent.store'
  + ' ? vm._qbStreams.torrent.store.getSnapshot().seq : 0');
/** SSE 活跃拍戳(polling.js 在 beat 监听器里无条件写, 隐藏期照常前进 —— 与渲染拍 fxBeatAt 分离) */
const sseBeatAt = (page) => readInst(page, 'vm._lastBeatAt || 0');
function assertStableGaps(rec) {
  for (const g of rec.beats.slice(1).map((b, i) => b.at - rec.beats[i].at)) {
    expect(g, `beat 间隔 ${g}ms 偏离 1.5s 线桩节拍`).toBeGreaterThan(800);
    expect(g, `beat 间隔 ${g}ms 偏离 1.5s 线桩节拍`).toBeLessThan(4000);
  }
}

/** 拍窗与建图对应: 每拍 <=1 建图, renderSeq 与该拍快照 seq 对齐, fxBeatAt 跟拍前进。
 * 归属按探针记录的 beat 序号(而非 Date.now() 毫秒窗): 建图常落在 beat.at+1ms,
 * 毫秒窗会把上一拍的建图误算进下一拍。 */
function assertOneBuildPerBeat(rec) {
  for (let i = 0; i < rec.beats.length; i++) {
    const b = rec.beats[i];
    expect(b.renderSeq, `第 ${i + 1} 拍 renderSeq 未跟快照 seq 对齐`).toBe(b.seq);
    if (i) {
      // fxBeatAt 只在真拍判定帧写入: 同 seq 静默拍可原地不动, 但不得回退
      expect(b.fx, 'fxBeatAt 不得回退').toBeGreaterThanOrEqual(rec.beats[i - 1].fx);
    }
    const own = rec.builds.filter((x) => x.beat === i);
    expect(own.length, `第 ${i + 1} 拍建图 ${own.length} 次(应 <=1)`).toBeLessThanOrEqual(1);
  }
  expect(rec.builds.filter((x) => x.beat < 0).length, '观察窗出现非 beat 触发的建图').toBe(0);
  if (rec.builds.length) {
    const fx = rec.beats.map((b) => b.fx);
    expect(Math.max(...fx), 'fxBeatAt 采样面未随任一真拍前进').toBeGreaterThan(Math.min(...fx));
  }
}

test.describe('流量图读写分离 · 单一拍源 / 静默幂等 / 回场一次切换(plan 26-12-07-1911 S7)', () => {
  test('[chromium] SSE 帧与 GET 对账交错: 同拍一次渲染 + 间隔稳定 @fast', async ({ page, request }) => {
    test.setTimeout(120_000);
    const getLoads = await openChart(page, request, { si: SI, t0: pumpT0(SI) });
    await waitBeats(page, 3);
    await resetProbe(page);

    /* 停泵 -> watchdog 静默重拉 GET -> 立刻开泵(首帧立即落): 两种写入在下一拍之前交错落袋 */
    const beforeGet = getLoads();
    await pumpStop(request);
    await expect.poll(() => getLoads(), {
      message: '停泵后 15s 内未见 watchdog GET 对账重拉', timeout: 15_000,
    }).toBeGreaterThan(beforeGet);
    await pumpStart(request, { scope: await streamScope(page), si: SI, t0: pumpT0(SI), ttl: 60 });
    await waitBeats(page, 4);
    const rec = await probe(page);
    expect(rec.builds.length, '交错落袋后 4 拍内至少一次建图(数据没冻住)').toBeGreaterThan(0);
    assertOneBuildPerBeat(rec);
    assertStableGaps(rec);
    expect((await pumpStatus(request)).pushed, '事件泵未持续落帧').toBeGreaterThan(1);
  });

  test('[chromium] 同 seq 静默拍零重复渲染 + beat 间隔稳定 @fast', async ({ page, request }) => {
    test.setTimeout(90_000);
    /* 泵只落首帧且按 30s 步进(steps=1): 后续无新推帧, 但 30s GET 对账仍可能带来
     * 一次合法新 seq —— 观察窗按「同 seq 零建图 / 新 seq 恰一次建图」逐拍裁决,
     * 不假设观察窗内 store 绝不前进。 */
    await openChart(page, request, { si: 30, t0: pumpT0(30), steps: 1 });

    /* 首帧落袋(seq 前进)与最近一拍的渲染有交错窗口: 先等 renderSeq 追平快照再清零探针,
     * 免得把「首帧那一次合法建图」误算成静默拍重复建图。 */
    await waitBeats(page, 3);
    await expect.poll(() => readInst(page,
      '(() => { const st = vm._qbStreams && vm._qbStreams.torrent;'
      + ' return st && st.store ? (st.store.getSnapshot().seq === st.renderSeq) : false; })()'), {
      message: '首帧快照未在 10s 内完成渲染(renderSeq 未追平 store seq)', timeout: 10_000,
    }).toBe(true);
    expect((await probe(page)).builds.length, '首帧未落图').toBeGreaterThan(0);
    await resetProbe(page);

    await waitBeats(page, 4);
    const rec = await probe(page);
    expect(rec.beats.length, '静默观察窗拍数不足').toBeGreaterThanOrEqual(4);
    assertOneBuildPerBeat(rec);
    let silent = 0;
    for (let i = 1; i < rec.beats.length; i++) {
      const inWindow = rec.builds.filter((x) => x.beat === i);
      if (rec.beats[i].seq === rec.beats[i - 1].seq) {
        silent++;
        expect(inWindow.length, `同 seq(${rec.beats[i].seq}) 静默拍出现重复建图`).toBe(0);
      } else {
        expect(inWindow.length, `新 seq(${rec.beats[i - 1].seq}->${rec.beats[i].seq}) 真拍未恰好建图一次`).toBe(1);
      }
    }
    expect(silent, '观察窗同 seq 静默拍不足, 幂等断言未覆盖').toBeGreaterThanOrEqual(2);
    assertStableGaps(rec);
  });

  test('[chromium] hidden 期数据落袋零渲染, 回场首拍一次 rewin 到最终快照 @fast', async ({ page, request }) => {
    test.setTimeout(120_000);
    await openChart(page, request, { si: SI, t0: pumpT0(SI), ttl: 90 });
    await waitBeats(page, 2);
    await waitBeats(page, 4);

    /* 合成隐藏态(Playwright 无切后台手势; 同 kbd-reveal 的 defineProperty + 事件口径) */
    await page.evaluate(`Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
      document.dispatchEvent(new Event('visibilitychange'));`);
    const before = await probe(page);
    const seqBefore = await seqOf(page);
    /* 隐藏期 beat 仍到 SSE 线(vm._lastBeatAt 每拍前进), 但骨架不转发 -> 探针 beats 不增。
     * 等 seq 前进后再等下一拍 SSE 戳, 保证新数据在 store 里至少经历一个完整隐藏拍窗。 */
    await expect.poll(() => seqOf(page), {
      message: '隐藏期 10s 内 store 未继续落袋', timeout: 10_000,
    }).toBeGreaterThan(seqBefore);
    const beatAfterSeq = await sseBeatAt(page);
    await expect.poll(() => sseBeatAt(page), {
      message: '隐藏期 8s 内无新的 SSE beat 到达(冻结观察窗不成立)', timeout: 8_000,
    }).toBeGreaterThan(beatAfterSeq);
    const during = await probe(page);
    const seqDuring = await seqOf(page);
    expect(seqDuring, '隐藏期 store 必须继续合并数据(seq 前进)').toBeGreaterThan(seqBefore);
    expect(during.builds.length, '隐藏期出现渲染提交').toBe(before.builds.length);
    expect(during.beats.length, '隐藏期 beat 转发到图(渲染冻结门失效)').toBe(before.beats.length);

    /* S6(26-12-09-0651): 回场由 lifecycle 的 hiddenPhase 翻转直接一次落地到翻转时刻的
     * 最终快照(seq 游标跳过隐藏期事件), 无 resumeRewin 标记; 同一 JS 任务内同步读探针,
     * 免得 SSE beat 在两次 evaluate 之间插入造成计数竞态。 */
    const reentry = await page.evaluate(() => {
      delete document.hidden;
      document.dispatchEvent(new Event('visibilitychange'));
      const vm = document.querySelector('#app')._vnode.component.proxy;
      return { builds: vm.__seamProbe.builds.slice(), beats: vm.__seamProbe.beats.slice() };
    });
    expect(reentry.builds.length - during.builds.length, '回场翻转未恰好一次落地').toBe(1);
    const tailRead = `(() => {
      const st = vm._qbStreams && vm._qbStreams.torrent;
      const u = vm._qbCharts && vm._qbCharts.torrent;
      const snap = st && st.store ? st.store.getSnapshot() : null;
      const xs = u && u.data && u.data[0];
      return { snapT: snap && snap.points.length ? snap.points[snap.points.length - 1].t : 0,
        drawnT: xs && xs.length ? xs[xs.length - 1] : 0,
        anchor: u && u._qbBeat ? u._qbBeat.anchor : 0,
        hiddenPhase: u && u._qbBeat ? !!u._qbBeat.hiddenPhase : null };
    })()`;
    const atReentry = await readInst(page, tailRead);
    expect(atReentry.drawnT, '回场翻转显示列尾未一次 rewin 到当时快照尾').toBe(atReentry.snapT);
    expect(atReentry.anchor, '回场翻转锚未一次 rewin 到当时快照尾').toBe(atReentry.snapT);
    expect(atReentry.hiddenPhase, '回场后 hiddenPhase 应清位').toBe(false);

    /* 回场首拍 beat 继续按拍消费新落袋 seq: 至多再落一次(不拆步追赶) */
    await waitBeats(page, during.beats.length + 1);
    const after = await probe(page);
    expect(after.builds.length - reentry.builds.length, '回场首拍拆步追赶(建图超过 1 次)')
      .toBeLessThanOrEqual(1);
    const tail = await readInst(page, tailRead);
    /* 首拍 beat 到站与下一帧样本落袋可交错: 显示列尾可能是刚落袋的最新快照的前一格,
     * 判据钉「不拆步追赶(至多落后 1 格)」且「锚与显示列尾一次对齐」。 */
    expect(tail.anchor, '回场锚未与显示列尾一次对齐').toBe(tail.drawnT);
    expect(tail.snapT - tail.drawnT, '回场显示列尾落后最终快照超过 1 格').toBeGreaterThanOrEqual(0);
    expect(tail.snapT - tail.drawnT, '回场显示列尾落后最终快照超过 1 格').toBeLessThanOrEqual(SI);
  });
});
