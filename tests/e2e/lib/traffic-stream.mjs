// @ts-check
/**
 * 流量步进 SSE 事件泵助手(plan 26-11-18-0037 阶段 3 e2e 面)。
 *
 * 桩侧单点 = scripts/ui_harness.py::_install_traffic_stream_probe(POST /__harness__/traffic_stream,
 * start/stop/status 三形态): 泵把每 tick 显示点真值按到生产同一发布点(WebUIRuntime.
 * publish_traffic_batch), 帧走真 /api/traffic/qb/stream 线(票据/心跳/seq/扇出全真)。
 * e2e 只负责: pumpT0(si) 算好 t0(锚当前墙钟)后开泵、等流 live、按需停泵。
 *
 * 时序纪律: 泵首帧**立即落** —— 必须先等流 live(waitStreamLive)再 pumpStart, 否则首帧
 * 扑空(无订阅者时 publish 静默丢弃, hub 契约: 静默是停流信号, seq 不虚增)。steps=0 不限
 * 泵量, ttl_s(默认 45s)安全自停; start 自带顶槽(单泵, 上一用例残留自动清)。
 *
 * t0 口径(评审 T4b #1, 锚墙钟单点 pumpT0): t0 = floor(now/si)*si + si —— 首帧 t = 当前
 * si 网格的下一格: 恒 > GET 桩列末 colEnd(colEnd <= 桩安装时刻 <= now < t0) => _qbStream
 * Append 恒走追加分支, 显示列 = GET 组点列 + 事件尾点; 且事件 lastT 跟住墙钟 —— 前端
 * watchdog(D9: lastT 落后墙钟 >3x si 立即 GET 重拉)与「滞后 Ns」徽标量纲不误触发。旧
 * 「锚桩安装时刻 colEnd + si」在慢环境(建桩->开泵耗时 >3x si)下 lastT 落后墙钟超阈:
 * 徽标案「来帧期 toBeHidden」假红; 泵案经 watchdog 重拉沿 tail 归并产出与停推前逐位相同
 * 列 -> 零变化拍段 spawn 非空 -> per-run 断言假红(两面同修, 断言面过滤见各 spec)。
 * 例外(步进连续性案, tests/e2e/traffic-fx-frames.spec.mjs; B3 拍门后引入): t0 = 桩列末 + si
 * 或 + 2 si(首帧一格 / 两格两档)—— 墙钟网格可让首帧离列末 2 格, B3 拍门即拆步(追平拍不带
 * 新点)。代价即上段末句: 事件 lastT 落后墙钟约「建桩->开泵耗时」, 超阈期间前端 watchdog
 * 会重拉(落同列 GET); 该案的断言面已按零变化拍段过滤、续滑拍 / 追平拍归类适配。
 */

import { expect } from '@playwright/test';
import { baseUrl } from '../harness.mjs';
import { readInst } from './vm.mjs';

/** 泵数值缺省(与桩端点 up/dl 缺省一致: 1000/2000; si 无缺省 —— pumpStart 必传, 桩端点的
 * si=1.5 缺省只服务手工调用; 快拍档各案显式传 si) */
export const PUMP_UP_DEFAULT = 1000;
export const PUMP_DL_DEFAULT = 2000;

/**
 * 本地 /api/events 拍源桩(单点, traffic-fx-frames / traffic-grid-stability 共用):
 * S3 单一拍源改造后 /api/events 的 beat 是流量图唯一渲染拍源, e2e 桩无生产主循环不自产
 * beat —— 事件泵帧只落 store 不起拍, 判定帧停摆 / 拍段采样预算必超时。不用「每连回一帧
 * beat 后关闭」的 route 桩: polling.js::es.onerror 关流后按固定 3000ms 换票重连(不看
 * retry 字段), 那种桩实际拍周期恒 ≈3s 且每用例触发断线错误 toast, 与生产 main_tick 1.5s
 * 脱节。Playwright route.fulfill 无法保持 SSE 长连, 故在页面 init 期把 /api/events 的
 * EventSource 换成按生产 _qbPollMs 1.5s 同档定时 beat 的本地拍源(不关流/无 onerror 重连),
 * 非 /api/events 连接一律交还真 EventSource; 其它事件类型(cmd/truth/errlog)由 traffic-stream /
 * traffic-store-seam 等真 SSE 线规格覆盖, 本桩只服务流量图拍源面。
 * @param {import('@playwright/test').Page} page
 * @param {number} [ms] 拍间隔(默认 1500, 与生产 main_tick 同档)
 */
export async function installBeatWire(page, ms = 1500) {
  await page.addInitScript((intervalMs) => {
    window.__qbBeatPaused = false;
    const Real = window.EventSource;
    window.EventSource = function (url) {
      if (!String(url).startsWith('/api/events')) return new Real(url);
      const listeners = Object.create(null);
      const es = {
        readyState: 1,
        onopen: null,
        onerror: null,
        addEventListener(type, fn) { (listeners[type] || (listeners[type] = [])).push(fn); },
        removeEventListener(type, fn) {
          if (!listeners[type]) return;
          listeners[type] = listeners[type].filter((x) => x !== fn);
        },
        close() { clearInterval(timer); this.readyState = 2; },
      };
      const timer = setInterval(() => {
        if (window.__qbBeatPaused) return;
        for (const fn of listeners.beat || []) fn({ data: '{"ver":1}' });
      }, intervalMs);
      Promise.resolve().then(() => { if (es.onopen) es.onopen(); });
      return es;
    };
  }, ms);
}

/**
 * 停发本地拍源 beat(静图预览等真值快照用例用): 只关周期 beat, 已起拍照常落地。
 * @param {import('@playwright/test').Page} page
 */
export async function pauseBeatWire(page) {
  await page.evaluate(() => { window.__qbBeatPaused = true; });
}

/**
 * 泵 t0 锚(墙钟, 评审 T4b #1 单点): t0 = floor(now/si)*si + si —— 首帧 t = 当前 si 网格的
 * 下一格, 恒 > GET 桩列末 colEnd 且事件 lastT 跟住墙钟(口径详见文件头 t0 口径注)。
 * @param {number} si 帧间隔秒(与 pumpStart 的 si 同值)
 * @returns {number} 首帧 epoch 秒
 */
export function pumpT0(si) {
  return Math.floor(Date.now() / 1000 / si) * si + si;
}

/**
 * 开泵(start 顶槽; 首帧落地并过开泵守卫 assertPumpFirstFrameLanded 后才返回)。si/t0 必传:
 * si = 帧间隔秒(也是每帧 t 的步进), t0 = 首帧 epoch 秒(调用点默认 pumpT0(si) 锚当前墙钟 ——
 * 见文件头 t0 口径注; 唯一例外是步进连续性案取桩列末 + si / + 2 si, 代价是 watchdog 可能
 * 重拉, 见文件头例外条)。
 * @param {import('@playwright/test').APIRequestContext} request
 * @param {{scope: string, si: number, t0: number, steps?: number, up?: number, dl?: number, ttl?: number}} cfg
 */
export async function pumpStart(request, cfg) {
  const res = await request.post(baseUrl() + '/__harness__/traffic_stream', {
    params: {
      mode: 'start',
      scope: cfg.scope,
      si: cfg.si,
      t0: cfg.t0,
      steps: cfg.steps ?? 0,
      up: cfg.up ?? PUMP_UP_DEFAULT,
      dl: cfg.dl ?? PUMP_DL_DEFAULT,
      ttl_s: cfg.ttl ?? 45,
    },
  });
  if (!res.ok()) throw new Error('traffic pump start failed: HTTP ' + res.status() + ' ' + (await res.text()));
  const body = await res.json();
  if (body && body.ok === false) throw new Error('traffic pump start rejected: ' + JSON.stringify(body));
  await assertPumpFirstFrameLanded(request, cfg);
  return body;
}

/**
 * 开泵守卫: 轮询 status 直到首帧已发(pushed >= 1), 两种「泵坏」信号抛 Error, 带 scope /
 * 当时的 t / last_err —— 泵烂了在开泵这一步就红, 不再表现成各用例「等帧超时」:
 *   (A) last_hit === -1(publish 把异常抛到调用方);
 *   (B) scope_subs > 0 却 last_hit === 0(该 scope 有订阅者却零命中 —— issue 26-12-06-0302
 *     publish 层按 scope 吞畸形系列后, 畸形载荷不再抛异常, 泵坏信号从 -1 变成 0)。
 * last_hit === 0 且 scope_subs === 0 不判失败: publish 成功但无订阅者(帧静默丢弃), 无 SSE
 * 连接的降级路径下开泵是合法用例。scope_subs 是本泵 scope 的订阅数(status 带出), 不能用
 * subs 全 scope 总数代替。只看 pushed 不看 running: steps=1 的泵首帧即自停, 桩侧自停后
 * status 仍回末泵字段(start / stop 之后才只剩 {running: false})。
 *
 * 反向验证(2026-12-06, 评审 r1 F7): 把 ui_harness.py 的 _pump_frame 函数体临时改回单点 dict,
 * testbed 跑 traffic-stream.spec.mjs「事件到达->渲染延迟」单例 —— 2.6s 即红(没拖到等帧超时),
 * 报错「traffic pump publish failed」出自本函数的 throw(经 pumpStart 抛出); 还原后同例转绿。
 * issue 26-12-06-0302 落地后该畸形载荷走信号(B)(有订阅者零命中), 红路径覆盖 (B) 这条; 10s
 * 轮询超时分支没有执行证据。
 * @param {import('@playwright/test').APIRequestContext} request
 * @param {{scope: string}} cfg
 */
async function assertPumpFirstFrameLanded(request, cfg) {
  let st = null;
  await expect.poll(async () => {
    st = await pumpStatus(request);
    // 首帧未发出时回末次 status 全文(JSON): 轮询超时报错的 Received 自带 last_hit / last_err /
    // pushed / subs —— 泵线程在失败分支的 print 处带病死亡时(桩状态已落、pushed 未自增)病因不丢
    return st && st.pushed >= 1 ? 'pushed' : JSON.stringify(st);
  }, {
    message: '流量泵首帧未发出(status 轮询 10s 超时; scope=' + cfg.scope + ')',
    timeout: 10_000,
  }).toBe('pushed');
  if (st.last_hit === -1) {
    throw new Error('traffic pump publish failed: ' + JSON.stringify({
      scope: cfg.scope,
      t: st.last_t,
      last_err: st.last_err,
    }));
  }
  // issue 26-12-06-0302: publish 按 scope 吞畸形系列后, 畸形载荷的 last_hit 从 -1 变 0 ——
  // 有订阅者(scope_subs > 0)却零命中即判泵坏; 无订阅者零命中是合法降级路径
  if (st.scope_subs > 0 && st.last_hit === 0) {
    throw new Error('traffic pump delivered no frame to subscribers: ' + JSON.stringify({
      scope: cfg.scope,
      scope_subs: st.scope_subs,
      t: st.last_t,
      last_err: st.last_err,
    }));
  }
}

/** 停泵(幂等; 用例收尾不必显式调 —— ttl 自停兜底, 这里供需要精确停推时点的用例) */
export async function pumpStop(request) {
  const res = await request.post(baseUrl() + '/__harness__/traffic_stream', {
    params: { mode: 'stop' },
  });
  if (!res.ok()) throw new Error('traffic pump stop failed: HTTP ' + res.status());
  return res.json().catch(() => null);
}

/**
 * 泵状态(status): {running, scope, si, steps, pushed, last_t, last_push_at, last_hit, last_err,
 * subs, scope_subs}。
 * last_push_at = 末次 publish 墙钟秒(time.time) —— 渲染延迟断言的「样本落地」时刻;
 * last_hit = 末次 publish 送达的订阅队列数(0 = 无订阅者或帧被静默丢弃; -1 = publish 抛了异常,
 * last_err 带异常摘要「类型: 消息」); subs = 订阅队列总数; scope_subs = 本泵 scope 的订阅队列数
 * (issue 26-12-06-0302 开泵守卫据此判「有订阅者却零命中」)。泵自停(steps 采满 / ttl 到点)后末泵
 * 字段仍可读(running=false); start / stop 之后没有在跑的泵时只剩 {running: false}。
 */
export async function pumpStatus(request) {
  const res = await request.post(baseUrl() + '/__harness__/traffic_stream', {
    params: { mode: 'status' },
  });
  if (!res.ok()) throw new Error('traffic pump status failed: HTTP ' + res.status());
  return res.json();
}

/**
 * 等 SSE 流进 live 态(T4a 状态机: connecting -> live; 票据/握手失败卡 connecting 即超时红)。
 * 泵必须在本断言通过后再开 —— 见文件头时序纪律。
 * @param {import('@playwright/test').Page} page
 * @param {string} scope —— vm._qbStreams 的键: torrent | global | group
 */
export async function waitStreamLive(page, scope = 'torrent') {
  await expect.poll(() => readInst(page,
    `vm._qbStreams && vm._qbStreams.${scope} ? vm._qbStreams.${scope}.state : null`), {
    message: 'SSE 流未进 live(T4a connecting -> live 链路断了: 票据/握手/开流任一环)',
    timeout: 15_000,
  }).toBe('live');
}
