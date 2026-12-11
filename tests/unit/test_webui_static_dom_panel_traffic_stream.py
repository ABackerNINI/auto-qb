"""test_webui_static_dom_panel_traffic_stream 测试计划: webui 前端静态守阵: 详情面板 / 弹窗 / 浮层

原 test_webui_static_dom_panel_traffic.py 按域拆分(move-only, 2026-11-27); 测试 ID/名称/断言零变化。

## 测试计划(每个测试函数一条)
- test_frontend_qb_stream_merge_degrade_and_badge_battery: SSE 主路径 node 电池 + 生命周期静态钉(T4a, plan 26-11-18-0037 阶段 3 子波 2; D7/D9/E1/E4/E7) —— 判定帧节拍源换轴后的前端事件驱动面, 行为级真跑(真骨架 polling.js + 真图方法 + EventSource/票据桩): 合并语义纯函数 _qbStreamAppend(t > 列末追加「最新测量」尾点=步进 / t == 列末尾点替代 / 同值重发 false / t < 列末丢弃(GET 竞态不得回退) / 显式空值点透传 / 超预算 500+64 从头截断) + wiring(换票 POST /api/events/ticket -> EventSource ?scope=&ticket= 建流 / 对账 30s + watchdog 两张骨架定时器 / hello+onopen 双源 live) + 数据帧(首帧基线=后端「断档检测在基线之后」契约 / seq 连续推进 / 断档立即 GET 重拉 + 3s 节流防断档风暴 / GET 快照晚于事件按 ts 归并: t > GET 列末保留其余折叠) + 徽标 D3(两文案两态: 滞后 Ns = 末样本 ts vs 墙钟超 3 x si / 已断连 = retry/degraded/pullFail 叠加静默 / connecting 不惊扰; 恢复自动消显; 位置 = 判定线 x/绘图区顶沿, 变值才写; ensure 幂等) + 降级 E7(票据 503 计失败轮, 连续 3 轮 3s/轮失败 -> GET 轮询 qb:<scope> 接管 + 对账停摆 + 60s 保守重试; 恢复 = 流回来撤销降级 + 轮询退役 + 立即对账) + 清理面(_qbStreamStop 收 ES/重试定时器/三张定时器/状态缓冲, 幂等; 重开先停后起不泄漏; 目标未就绪不开流; 落票后复查= polling.js #7 同款竞态窗口); 静态钉: E4 常量五件(对账 30000/静默 3/重连 3000/失败上限 3/降级恢复 60000)+ 尾点预算(500+64)+ _QB_SCOPES stream 构建器三形态(与后端 _parse_scope 同语法)+ 生命周期挂钩(openDrawerTraffic _qbStreamStart / drawer_store 页签 _qbStreamStart("torrent") / _stopDrawerPoll 与 _qbTeardown 收流 / _qbReloadOnEnter _qbStreamResume / 换窗不动流)+ 徽标接线(build ensure + _qbFxAnchorSync 顶部搭车(anc 早退之前, 不受 FX 门控)+ destroy 清记录)+ CSS 单点(transform 右收/pointer-events:none/z-index 2 照 tooltip 惯例, --warn 断连色)+ 会话代际三件(_qbStreamStop 翻代 gen / _qbStreamConnect 两处 await 后核验 / onopen/hello/帧/onerror 四监听器来连核验 st.es === es)+ 失败计数单点(onopen 不清 —— 握手成功 ≠ 可用 / _qbStreamFrame 来帧清); 行为面含 watchdog 静默沿(>3 x si)三检查点: 静默沿立即 GET 重拉一次(D6)+ silentPull 记账防同段静默重复重拉(D6b)+ 新帧到复位(下一次静默重新判, D6c) + A7 名义窗头部修剪真跑(2026-11-21, 修「左移时左边曲线不出窗口而是整列 x 向压缩」): _qbStreamFrame 数据入口面按保留窗剪: 修剪线 = 视口锚 − (span_s + margin=2×组距)(锚缺/无效回落尾点) 剪除头部陈旧点(schema=2 + span_s 门) —— store 列与显示列恒对齐(悬停取值/缺口区段索引零错位面) + 数据到达零起拍(S3); 无 span_s 门关不剪(旧后端/agg 回落); F5-4 锚语义换代(plan 26-11-26-2333 §03 F5-4, S4-6): 修剪线锚 = 显示视口锚(在途滑动拍取 _qbAnimAnchorAt 在途位 —— B3 anchorHold 同款捕获, 预览/静止回落记账锚), 拆步期间左缘余量 2 组距不被目标锚吃掉(A7c 余量断言, 红绿双验) + F2 修正帧中段同 t 改写(plan 26-11-26-2333 §03 F2, INV-3): _qbStreamAppend 第四分支(t < 列末且 allowMid -> 倒扫同位点原位改写 + tail 同位同步 / 无同位点丢弃不回退不插入 / 同值幂等零变化; allowMid 缺省 false 回落丢弃) + allowMid = meta.schema===2 门(_qbStreamFrame 传门: 旧 schema/agg 段窗回落现行为, 尾位替代分支不受门控) + 帧级单帧多点全落位(修正点中段/尾位改写 + 新点追加, seq 照常推进不跳号)。k>1 列尾位同 t 门(评审轮3#2: 首分支同受 provenance 门 —— GET 活尾组点 t=cut 居列末, 修正点 t==cut 覆写 k 样本聚合; 尾缓冲有同位 entry 照常改写+tail 同步)。无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。F1 活尾组折叠批次契约适配(2026-11-28, plan §03 F1/S2): k>1(schema=2 + stride>1)显示列由折叠派生重建(store 单点 _qbFoldColumn, INV-1 单一形状), _qbStreamAppend 的 k>1 分支换尾缓冲面 —— 中段修正 = 尾缓冲同位 entry 才改写(provenance 门语义保留, 显示列由折叠重建拾取, 不触显示列)/列末同 t 同门; A8h/A8i 两用例按 F1 契约改写(尾缓冲摄取 + getPoints 基线 + 折叠重建断言, 门语义不变), k=1 用例与断言零变化; 折叠单点的行为/parity/静态钉面在 test_traffic_seam_s2_fold_parity.py(S2 批次电池)。S3 单一拍源(D8): 帧/GET 只更新 store, beat 每拍一次快照渲染(同 seq 静默拍零渲染), 隐藏期拍源跳过、回场首拍补齐, polling.js beat 转发 hook 与静态钉见 H/I 节。评审 r2-F6: J 节行为用例(真 _qbChartBuild/_qbChartBeat/_qbOnThemeChange +
轻量 DOM/uPlot 桩)钉「落袋 seq=N 首拍渲染 → themechange 重建回填 seq → 同 seq 静默拍零重复渲染」;
变异(回填行删)J2/J3 红。
S2 守阵降级(26-12-09-0651): 旧路径断言仅为夹具/回归面, 非症状已修证明; 禁止清单见 test_webui_static_dom_panel_traffic_beat_gate._OLD_PATH_BAN。
"""
import json

import os

import re

import shutil

import subprocess

from pathlib import Path

from auto_qb.webui.commands import REANNOUNCE_BLOCKED_STATES as _PY_BLOCKED_STATES

from auto_qb.webui.commands import REANNOUNCE_INACTIVE_SKIP as _PY_INACTIVE_SKIP

from webui_helpers import read_shared
from webui_helpers import (
    STATIC_ROOT,
    _UI_ALL,
    _ui_manifest,
    _ui_aggregate,
    _ui_css_aggregate,
    _ui_css_effective,
    _app_bundle_files,
    _app_bundle_text,
)

from webui_dom_panel_support import _tpl_body

from webui_dom_panel_support import _NODE_STDIN_WRAPPER

# ==================== SSE 主路径 node 电池 + 生命周期静态钉(T4a, plan 26-11-18-0037 阶段 3
# 子波 2; D7/D9/E1/E4/E7) ====================
# 真骨架(polling.js)+ 真图方法 + EventSource/票据桩: 开连 / seq 断档重拉 / 30s 对账 / GET 竞态
# 归并 / 降级与恢复 / 清理面 / 徽标两文案两态; 纯函数面 _qbStreamAppend(qb_traffic_store.js 单点,
# 尾点替代/追加/竞态不回退/预算截断)。生命周期挂钩(打开/页签/收口/登出/换窗)为 python 静态钉。无 node 静默跳过(同
# _NODE_QB_TRAFFIC 口径)。
_NODE_QB_STREAM_PROBE = r"""
const fs = require("fs");
global.window = {};
// 文档桩: 骨架可见性 + 换肤事件总线(documentElement 同 target, F6 行为面) + 建图轻量 DOM 面
const docListeners = {};
global.document = {
  hidden: false,
  documentElement: {
    addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
    removeEventListener: (t, fn) => {
      docListeners[t] = (docListeners[t] || []).filter((f) => f !== fn);
    },
  },
  getElementById: () => ({}),                      // CSS 已注入: 建图跳过 style 追加
  createElement: () => ({ style: {}, appendChild() {}, remove() {} }),
  head: { appendChild() {} },
};
global.dispatchTheme = () => (docListeners["autoqb:themechange"] || []).slice()
  .forEach((fn) => fn());
global.getComputedStyle = () => ({ getPropertyValue: () => "" });
global.ResizeObserver = class { observe() {} disconnect() {} };
// 轻量 uPlot 桩: 全路径建图只需 axes/scales/bbox/setData/setScale/destroy, 不跑画布动画
global.uPlot = class {
  constructor(opts, data, root) {
    this.opts = opts; this.data = data; this.root = root;
    this.scales = { x: { min: data[0][0], max: data[0][data[0].length - 1] }, y: { min: 0, max: 1 } };
    this.bbox = { left: 0, top: 0, width: 800, height: 300 };
    this.axes = [{ splits: () => [] }];
    this.pending = {};
  }
  setData(d) { this.data = d; }
  setScale() {}
  redraw() {}
  destroy() { this.destroyed = true; }
};
eval(fs.readFileSync(process.argv[1], "utf8"));   // polling.js(骨架)
eval(fs.readFileSync(process.argv[2], "utf8"));   // qb_traffic_store.js(摄取纯函数单点)
eval(fs.readFileSync(process.argv[3], "utf8"));   // qb_traffic_chart.js
const P = window.AQB_POLL.methods;
const M = window.AQB_QB_TRAFFIC.methods;
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
// —— 桩: 定时器捕获(不真跑) / 可控墙钟 / EventSource 桩 / DOM 元素桩 ——
let timers = [];
let tseq = 0;
global.setTimeout = (fn, ms) => { const id = ++tseq; timers.push({ id, fn, ms, cleared: false, fired: false }); return id; };
global.clearTimeout = (id) => { const t = timers.find((x) => x.id === id); if (t) t.cleared = true; };
const fireOne = (ms) => {
  const t = timers.find((x) => !x.cleared && !x.fired && x.ms === ms);
  if (!t) return false;
  t.fired = true;
  t.fn();
  return true;
};
const timerArmed = (ms) => timers.some((x) => !x.cleared && !x.fired && x.ms === ms);
const realNow = Date.now; let off = 0;
Date.now = () => realNow() + off;
const nowS = () => Math.floor((realNow() + off) / 1000);
let esList = [];
global.EventSource = class {
  constructor(url) {
    this.url = url; this.closed = false; this._h = {}; this.onopen = null; this.onerror = null;
    esList.push(this);
  }
  addEventListener(t, fn) { (this._h[t] = this._h[t] || []).push(fn); }
  close() { this.closed = true; }
  emit(t, data) { (this._h[t] || []).forEach((fn) => fn({ data: JSON.stringify(data) })); }
  open() { if (this.onopen) this.onopen(); }
  fail() { if (this.onerror) this.onerror(); }
};
const flush = () => new Promise((r) => setImmediate(r));
const META = { interval_s: 30, sample_interval_s: 1.5, schema: 2, stride: 1 };
function mkVm(over) {
  const v = Object.assign({
    qbTrafficOn: true, drawerIsTraffic: true, drawer: { open: true, scope: "global" },
    page: "groups", qbHistWindow: "24h", qbHistData: null, qbHistLoading: false, qbHistError: "",
    authOk: true, apiCalls: [], apiFail: false, apiData: null,
    _qbCharts: null,
  }, over || {});
  Object.assign(v, M, { _qbChartBuild: () => {} });   // 真方法全域 + 建图桩(帧合并只验数据面)
  v.$nextTick = (fn) => { if (fn) fn(); };   // 渲染等价桩: 同步 flush(落袋/合并后当帧见数)
  v.startPoll = P.startPoll;
  v.stopPoll = P.stopPoll;
  v.api = async (path, opts) => {
    v.apiCalls.push({ path, opts: opts || {} });
    if (v.apiFail) throw new Error(v.apiFailMsg || "HTTP 503");
    if (path === "/api/events/ticket") return { ticket: "T-" + (v.ticketSeq = (v.ticketSeq || 0) + 1), ttl: 30 };
    return JSON.parse(JSON.stringify(v.apiData
      || { points: [], totals: [], limits: [], meta: META }));
  };
  return v;
}
const COL = (tEnd, n) => {
  // 造一列 n 个点(t 步进 30, 末点 t = tEnd, 升序)
  const pts = [];
  for (let i = 0; i < n; i++) pts.push({ t: tEnd - (n - 1 - i) * 30, dl: 1 + i, up: 2 + i });
  return { points: pts, totals: [], limits: [], meta: META };
};
// S7 快照唯一真值: 帧/GET 落袋后的显示列断言读 store 快照(空快照回落 GET 列, 同生产 _qbPointsOf)。
const S7P = (v) => {
  const st = v._qbStreams && v._qbStreams.global;
  const pts = st && st.store ? st.store.getSnapshot().points : [];
  return (pts && pts.length) ? pts
    : ((v.qbHistData && Array.isArray(v.qbHistData.points)) ? v.qbHistData.points : []);
};
const S7T = (v) => {
  const st = v._qbStreams && v._qbStreams.global;
  return (st && st.store) ? st.store.getSnapshot().tail : [];
};

(async () => {
  // —— A: 纯函数 _qbStreamAppend(合并语义三分支 + 预算截断 + 缓冲记账) ——
  {
    const pts = [{ t: 100, dl: 1, up: 2 }];
    const tail = [];
    ok("A1 t > 列末 -> 追加「最新测量」尾点(步进) + tail 缓冲同步登记",
      _qbStreamAppend(pts, tail, { t: 130, dl: 3, up: 4 }, 564) === true && pts.length === 2
      && pts[1].t === 130 && tail.length === 1 && tail[0].t === 130);
    ok("A2 t == 列末 -> 尾点替代(同 tick 重发/尾组刷新)",
      _qbStreamAppend(pts, tail, { t: 130, dl: 9, up: 4 }, 564) === true && pts.length === 2
      && pts[1].dl === 9 && tail.length === 1 && tail[0].dl === 9);
    ok("A3 同值重发 -> false(零变化不触发重画)",
      _qbStreamAppend(pts, tail, { t: 130, dl: 9, up: 4 }, 564) === false && pts.length === 2);
    ok("A4 t < 列末 -> 丢弃(GET 竞态纪律: 不得回退)",
      _qbStreamAppend(pts, tail, { t: 90, dl: 0, up: 0 }, 564) === false && pts[0].t === 100);
    const q = [{ t: 200, dl: null, up: null }];
    const tq = [];
    _qbStreamAppend(q, tq, { t: 230, dl: null, up: null }, 564);
    ok("A5 显式空值点透传(缺口真值, dl/up = null 原样)", q[1].dl === null && q[1].up === null);
    const big = []; const tbig = [];
    let adv = false;
    for (let i = 0; i < 600; i++) adv = _qbStreamAppend(big, tbig, { t: i * 10, dl: i, up: i }, 564) || adv;
    ok("A6 超预算(MAN_RAW 500 + 余量 64)从头截断(防御双通道同故障的无界增长)",
      big.length === 564 && big[0].t === 360 && tbig.length === 564);
    // —— A8: F2 修正帧中段同 t 原位改写(plan 26-11-26-2333 §03 F2; allowMid = schema=2 门)——
    {
      const src8 = [{ t: 100, dl: 1, up: 2 }, { t: 120, dl: 3, up: 4 }, { t: 140, dl: 5, up: 6 }];
      const pts8 = []; const tail8 = [];
      for (const p of src8) _qbStreamAppend(pts8, tail8, p, 564);   // 先建列 + tail 记账(独立列)
      ok("A8 中段同 t 改写(allowMid): t=120 修正点原位改写 + tail 同位同步(不插入不回退)",
        _qbStreamAppend(pts8, tail8, { t: 120, dl: 30, up: 40 }, 564, true, true) === true
        && pts8.length === 3 && pts8[1].dl === 30 && tail8[1].dl === 30);
      ok("A8b 无同位点(t=110 介于列内无匹配) -> 丢弃(不得回退不得插入)",
        _qbStreamAppend(pts8, tail8, { t: 110, dl: 9, up: 9 }, 564, true, true) === false
        && pts8.length === 3 && pts8[0].t === 100 && pts8[1].t === 120 && pts8[2].t === 140);
      ok("A8c 同值修正(重复到达) -> false 幂等(绝对值原位改写一次, 不叠加)",
        _qbStreamAppend(pts8, tail8, { t: 120, dl: 30, up: 40 }, 564, true, true) === false
        && pts8[1].dl === 30);
      ok("A8d allowMid 缺省 false(旧 schema/agg 段窗回落): 中段同 t 照旧丢弃(现行为)",
        _qbStreamAppend(pts8, tail8, { t: 120, dl: 99, up: 99 }, 564, true) === false
        && pts8[1].dl === 30);
      ok("A8e 尾位同 t 改写不经 allowMid(既有分支): 末点照常替代",
        _qbStreamAppend(pts8, tail8, { t: 140, dl: 50, up: 6 }, 564) === true && pts8[2].dl === 50);
      // 帧级: _qbStreamFrame 单帧多点(修正点 + 新点)在 schema=2 列全落位 + seq 照常推进
      const col8 = COL(1030, 5);   // t = 910..1030 步进 30
      col8.meta = { interval_s: 30, sample_interval_s: 1.5, schema: 2, stride: 1, span_s: 300 };
      const v8 = mkVm({ qbHistData: col8, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0 } } });
      let build8 = 0;
      v8._qbChartBuild = () => { build8 += 1; };
      v8._qbStreamFrame("global", { seq: 7, points: [
        { t: 970, dl: 70, up: 1 }, { t: 1030, dl: 80, up: 2 }, { t: 1060, dl: 9, up: 9 }] });
      ok("A8f 帧级单帧多点全落位: 中段 970 改写 + 尾位 1030 改写 + 1060 追加 + seq 推进 + 数据到达零拍(S3)",
        S7P(v8).length === 6 && S7P(v8)[2].t === 970
        && S7P(v8)[2].dl === 70 && S7P(v8)[4].dl === 80
        && S7P(v8)[5].t === 1060 && v8._qbStreams.global.seq === 7 && build8 === 0);
      // 旧 schema(无 schema 键)回落: 中段修正点丢弃, 尾位替代(既有分支)与新点追加照常
      const col9 = COL(1030, 5);
      col9.meta = { interval_s: 30, sample_interval_s: 1.5, stride: 1 };
      const v9 = mkVm({ qbHistData: col9, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0 } } });
      v9._qbChartBuild = () => {};
      v9._qbStreamFrame("global", { seq: 8, points: [
        { t: 970, dl: 70, up: 1 }, { t: 1030, dl: 80, up: 2 }, { t: 1060, dl: 9, up: 9 }] });
      ok("A8g 旧 schema 回落(兼容守阵): 中段修正点丢弃(现行为), 尾位替代/新点追加照常",
        S7P(v9).length === 6 && S7P(v9)[2].dl === 3
        && S7P(v9)[4].dl === 80 && S7P(v9)[5].t === 1060);
    }
      // —— A8h: k>1 落点 provenance 门(F1 折叠面, plan 26-11-26-2333 §03 F1/S2): 修正点
      //    落点判据 = 尾缓冲同位 entry(事件派发面, 评审 r1#5 门语义在折叠形态下保留) ——
      //    命中改写尾缓冲, 显示列由折叠派生重建拾取; GET 组点面(尾缓冲无同位)丢弃; k=1
      //    不设此门 ——
      {
        const colK = COL(1030, 5);   // GET 组点面 t = 910..1030 步进 30, meta stride=3
        colK.meta = { interval_s: 30, sample_interval_s: 1.5, schema: 2, stride: 3, span_s: 300 };
        const baseK = colK.points.map((p) => Object.assign({}, p));  // 基础列快照(getPoints)
        const tailK = [];
        // 尾缓冲摄取(F1 折叠面): 事件点只入尾缓冲, 显示列由折叠派生(scratch 过渡面)
        _qbStreamAppend([], tailK, { t: 1060, dl: 1, up: 1 }, 564);
        _qbStreamAppend([], tailK, { t: 1090, dl: 2, up: 2 }, 564);
        const stK = { want: true, seq: null, lastT: 0, getPoints: baseK };
        stK.store = QBTrafficStore.create({ tail: tailK });  // S7: 尾缓冲真值进 store 快照
        const vK = mkVm({ qbHistData: colK, _qbStreams: { global: stK } });
        let buildK = 0;
        vK._qbChartBuild = () => { buildK += 1; };
        // 修正帧: 1000/970 = GET 组点面(尾缓冲无同位)-> 丢弃; 1060 = 尾缓冲同位 -> 改写
        vK._qbStreamFrame("global", { seq: 9, points: [
          { t: 1000, dl: 70, up: 1 }, { t: 970, dl: 60, up: 1 }, { t: 1060, dl: 80, up: 2 }] });
        ok("A8h k>1 落点 provenance 门(F1 折叠面): GET 组点面(1000/970, 尾缓冲无同位)修正点丢弃(聚合不覆写),"
          + " 尾缓冲同位点(1060)改写 + 折叠重建拾取(显示列 1060 -> 80, 1090 保留) + 数据到达零拍",
          S7T(vK)[0].dl === 80 && S7P(vK).length === 7
          && S7P(vK).some((p) => p.t === 1060 && p.dl === 80)
          && S7P(vK).some((p) => p.t === 1090 && p.dl === 2)
          && !S7P(vK).some((p) => p.t === 1000 && p.dl === 70)
          && !S7P(vK).some((p) => p.t === 970 && p.dl === 60)
          && S7P(vK)[0].dl === 1 && buildK === 0);
        // k=1 同形不设门: 列内同位点(GET 逐样本透传面)照常改写(对照)
        const colK1 = COL(1030, 5);
        colK1.meta = { interval_s: 30, sample_interval_s: 1.5, schema: 2, stride: 1, span_s: 300 };
        const vK1 = mkVm({ qbHistData: colK1, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0 } } });
        vK1._qbChartBuild = () => {};
        vK1._qbStreamFrame("global", { seq: 10, points: [{ t: 1000, dl: 70, up: 1 }] });
        ok("A8h 对照(k=1 不设 provenance 门): 列内同位点照常改写",
          S7P(vK1)[3].dl === 70);
      }
      // —— A8i: k>1 列尾位同 t 门(F1 折叠面): 首分支(t === 列末 t)同受 provenance 门 ——
      //    GET 活尾组点(t = cut)居列末时, 修正点 t == cut 尾缓冲无同位 entry -> 丢弃(聚合
      //    不覆写); 尾缓冲有同位 entry(事件派发点)照常改写 + 折叠重建拾取 ——
      {
        const colL = COL(1030, 5);   // GET 组点面, 列末 1030 = 活尾组点(t = cut), 尾缓冲空
        colL.meta = { interval_s: 30, sample_interval_s: 1.5, schema: 2, stride: 3, span_s: 300 };
        const vL = mkVm({ qbHistData: colL, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0, getPoints: colL.points.map((p) => Object.assign({}, p)) } } });
        vL._qbChartBuild = () => {};
        vL._qbStreamFrame("global", { seq: 11, points: [{ t: 1030, dl: 70, up: 1 }] });
        ok("A8i k>1 尾位同 t 门: GET 活尾组点(尾缓冲无同位)修正点丢弃(聚合不覆写)",
          S7P(vL).length === 5 && S7P(vL)[4].dl === 5);
        const colM = COL(1030, 5);
        colM.meta = { interval_s: 30, sample_interval_s: 1.5, schema: 2, stride: 3, span_s: 300 };
        const baseM = colM.points.map((p) => Object.assign({}, p));
        const tailM = [];
        _qbStreamAppend([], tailM, { t: 1060, dl: 1, up: 1 }, 564);  // 尾缓冲同位(F1 折叠面摄取)
        const vM = mkVm({ qbHistData: colM, _qbStreams: { global: { want: true, tail: tailM, seq: null, lastT: 0, getPoints: baseM } } });
        vM._qbChartBuild = () => {};
        vM._qbStreamFrame("global", { seq: 12, points: [{ t: 1060, dl: 80, up: 2 }] });
        ok("A8i 对照: 尾缓冲有同位修正点照常改写 + 折叠重建拾取(显示列 1060 -> 80)",
          S7T(vM)[0].dl === 80 && S7P(vM).length === 6
          && S7P(vM)[5].t === 1060 && S7P(vM)[5].dl === 80);
      }
    // —— A7: 保留窗头部修剪(计划 26-11-22-0858 换代, _qbStreamFrame 数据入口面): 修剪线 =
    //          视口锚 − (span_s + margin)(margin = 2×组距), 锚缺/无效回落尾点 ——
    //          视口左缘滑动期余量列, store 列与显示列恒对齐(单列恒等)——
    {
      const col = COL(1030, 11);   // t = 730..1030 步进 30(跨度 300)
      col.points = [{ t: 640, dl: 1, up: 2 }].concat(col.points);  // 头部补陈旧点(t=640, 余量线外)
      col.meta = { interval_s: 30, sample_interval_s: 1.5, schema: 2, stride: 1, span_s: 300 };
      const v = mkVm({ qbHistData: col, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0 } } });
      let buildCalls = 0;
      v._qbChartBuild = () => { buildCalls += 1; };
      v._qbStreamFrame("global", { seq: 5, points: [{ t: 1060, dl: 9, up: 9 }] });
      // 尾点 1060 -> 保留线 1060 - (300 + 2x30) = 700: 头部 640 剪除(点列 13 -> 12), 700..730
      // 在余量区内保留(视口左缘滑动期的真实历史裁剪数据), store 列即修剪列
      ok("A7 修剪在数据入口面落地: store 列头部陈旧点剪除(首点 640 -> 730, 余量线 700 内的"
        + " 700/730 保留)+ 尾点推进(1060) + store/显示列同源(悬停索引零错位) + 数据到达零拍",
        S7P(v).length === 12 && S7P(v)[0].t === 730
        && S7P(v)[11].t === 1060 && buildCalls === 0);
      const col2 = COL(1030, 11);
      col2.points = [{ t: 640, dl: 1, up: 2 }].concat(col2.points);   // META 无 span_s: 门关
      const v2 = mkVm({ qbHistData: col2, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0 } } });
      v2._qbChartBuild = () => {};
      v2._qbStreamFrame("global", { seq: 6, points: [{ t: 1060, dl: 9, up: 9 }] });
      ok("A7 对照(无 span_s 门关, 旧后端/agg 回落): 列原样不剪(首点 640 保留, 尾点照常追加)",
        S7P(v2).length === 13 && S7P(v2)[0].t === 640
        && S7P(v2)[12].t === 1060);
      // —— A7b GET 落地历史保留合并行为(尾锚显式视口不变量(2)调用面, 评审轮2 minor):
      //    keepLine = 视口锚 − (span + margin) 锚优先 —— 旧列余量区真值点并入列头 ——
      {
        const col3 = COL(1030, 11);   // t = 730..1030
        col3.meta = { interval_s: 30, sample_interval_s: 1.5, schema: 2, stride: 1, span_s: 300 };
        const v3 = mkVm({ qbHistData: col3, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0 } } });
        v3._qbChartBuild = () => {};
        // 锚领先尾(旧窗响应落袋形态): 图记录锚 = 1060(尾 1030 前方 30s)
        v3._qbCharts = { global: { root: { isConnected: true }, data: col3.points.slice(),
          _qbBeat: { raf: 0, anim: null, anchor: 1060, step: 30, span: 300, tracks: {} } } };
        const oldPts3 = [{ t: 610, dl: 1, up: 2 }, { t: 640, dl: 1, up: 2 }, { t: 670, dl: 1, up: 2 }];
        const fresh3 = { points: buildCol(1000, 4), totals: [], limits: [], meta: col3.meta };
        function buildCol(t0, n) { const a = []; for (let i = 0; i < n; i++) a.push({ t: t0 + i * 30, dl: 1, up: 2 }); return a; }
        v3.qbHistData = fresh3;   // 真实流程: _qbLoad 先整列替换再调 _qbStreamOnLoad
        v3._qbStreamOnLoad("global", fresh3, oldPts3);
        // keepLine = max(锚 1060, 尾 1090) − 300 − 60 = 730 -> 旧列 610/640/670 全线外不并入,
        // 新列 [1000..1090] 全保留 —— 锚领先尾时不产生越线并入(负样本)
        const kept3 = S7P(v3);
        ok("A7b 保留合并(锚领先尾): keepLine 按视口锚, 线外旧点不并入(负样本), 列尾推进",
          kept3.length === fresh3.points.length && kept3[0].t === 1000
          && kept3[kept3.length - 1].t === 1090);
        // 正样本: 旧列含余量区真值点(锚 1060, 线 = 1060 − 360 = 700, 旧列 700..730 并入)
        const v4 = mkVm({ qbHistData: col3, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0 } } });
        v4._qbChartBuild = () => {};
        v4._qbCharts = { global: { root: { isConnected: true }, data: col3.points.slice(),
          _qbBeat: { raf: 0, anim: null, anchor: 1060, step: 30, span: 300, tracks: {} } } };
        const oldPts4 = [{ t: 700, dl: 1, up: 2 }, { t: 715, dl: 1, up: 2 }, { t: 670, dl: 1, up: 2 }];
        const fresh4 = { points: [{ t: 1060, dl: 1, up: 2 }], totals: [], limits: [], meta: col3.meta };
        v4.qbHistData = fresh4;   // 同上: 整列替换先行
        v4._qbStreamOnLoad("global", fresh4, oldPts4);
        const kept4 = S7P(v4);
        ok("A7b 正样本: 旧列余量区点(700/715 >= 线 700)并入列头, 线外(670)弃, 升序不破",
          kept4.length === 3 && kept4[0].t === 700 && kept4[2].t === 1060
          && kept4.every((p, i) => i === 0 || p.t > kept4[i - 1].t));
      }
      // —— A7c F5-4 修剪线锚 = 显示视口锚(plan 26-11-26-2333 §03 F5-4, S4-6): 修剪线余量
      //          断言(拆步期间左缘不被裁) —— 在途滑动拍取 _qbAnimAnchorAt 在途位(B3 anchorHold
      //          同款捕获), 不取目标记账锚: 目标锚在在途滑动时领先显示位, 位移吃掉左缘余量
      //          (delta=2 形态下恰好压线、边界无余量); 显示锚恒给视口左缘留足 2 组距真实历史。
      //          场景: 拆步拍 2 形态(记账锚 1180 = 滑动起点 1150 + 一格, 恰 2 格拆两拍的第二
      //          拍), 在途锚 ≈1167(clock 150/shift 600, easeOut 0.578), 显示线 = 1167-360
      //          ≈807; 目标线 = 1180-360 = 820 —— t=810 点在 [显示线, 目标线) 带内: 目标锚
      //          误剪 / 显示锚保留。红绿双验: 现行代码(修剪线取 st.anchor 目标锚)红 1 项
      //          (A7c 带内点保留); 修复后绿。 ——
      {
        const col5 = COL(1180, 12);   // t = 850..1180 步进 30
        col5.points = [{ t: 760, dl: 1, up: 2 }, { t: 810, dl: 1, up: 2 }].concat(col5.points);
        col5.meta = { interval_s: 30, sample_interval_s: 1.5, schema: 2, stride: 1, span_s: 300 };
        const v5 = mkVm({ qbHistData: col5, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0 } } });
        v5._qbChartBuild = () => {};
        // 拆步拍 2 在途滑动: 记账锚 1180(本拍目标), 在途锚 = 1150 + 30 x easeOut(150/600)
        // = 1167.34(显示视口锚 —— 用户正看到的位置)
        v5._qbCharts = { global: { root: { isConnected: true }, data: col5.points.slice(),
          _qbBeat: { raf: 0, catchT: 0, anchor: 1180, step: 30, span: 300, tracks: {},
            anim: { anchorFrom: 1150, anchorTo: 1180, span: 300, needsShift: true,
              preview: undefined, clock: 150, lastT: 1, lastAnchor: null,
              tl: { shiftMs: 600 }, phase: "impact", fx: null } } } };
        v5._qbStreamFrame("global", { seq: 5, points: [{ t: 1180, dl: 9, up: 9 }] });
        // 显示线 807.34: 810 保留(带内点 —— 目标锚 820 线误剪), 760 照剪(线外 —— 修剪语义本身不变)
        ok("A7c 修剪线锚 = 显示锚: 拆步在途滑动期左缘余量 2 组距完整(显示线 ~807 内的 810 保留,"
          + " 目标锚线 820 会误剪)+ 线外点(760)照常修剪 + 尾点推进",
          S7P(v5).some((p) => p.t === 810)
          && !S7P(v5).some((p) => p.t === 760)
          && S7P(v5)[S7P(v5).length - 1].t === 1180);
        // 对照: 静止拍(anim 缺席)回落记账锚 —— 修剪线语义与旧行为同形(线 = 1180-360 = 820)
        const col6 = COL(1180, 12);
        col6.points = [{ t: 760, dl: 1, up: 2 }, { t: 810, dl: 1, up: 2 }].concat(col6.points);
        col6.meta = { interval_s: 30, sample_interval_s: 1.5, schema: 2, stride: 1, span_s: 300 };
        const v6 = mkVm({ qbHistData: col6, _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0 } } });
        v6._qbChartBuild = () => {};
        v6._qbCharts = { global: { root: { isConnected: true }, data: col6.points.slice(),
          _qbBeat: { raf: 0, catchT: 0, anchor: 1180, step: 30, span: 300, tracks: {}, anim: null } } };
        v6._qbStreamFrame("global", { seq: 6, points: [{ t: 1180, dl: 9, up: 9 }] });
        ok("A7c 对照(静止拍): 记账锚回落同形(线 820 —— 810/760 皆线外照剪), 显示锚不放松静止面",
          !S7P(v6).some((p) => p.t === 810)
          && !S7P(v6).some((p) => p.t === 760)
          && S7P(v6)[0].t === 850);
      }
    }
  }
  // —— B: 开流 wiring(票据 -> EventSource -> live) ——
  const v = mkVm();
  v.qbHistData = COL(1030, 2);
  v._qbStreamStart("global");
  await flush(); await flush(); await flush();
  ok("B1 换票一次(POST /api/events/ticket) + EventSource 以 scope&ticket 建流",
    v.apiCalls.length === 1 && v.apiCalls[0].path === "/api/events/ticket"
    && v.apiCalls[0].opts.method === "POST"
    && esList.length === 1
    && esList[0].url === "/api/traffic/qb/stream?scope=global&ticket=T-1");
  ok("B2 对账 30s + watchdog 两张骨架定时器在表(qb-acc/qb-wd)",
    !!v._polls["qb-acc:global"] && !!v._polls["qb-wd:global"] && !v._polls["qb:global"]);
  const es = esList[0];
  ok("B3 流状态 connecting(票据/握手在途)", v._qbStreams.global.state === "connecting");
  es.emit("hello", { ok: true, scope: "global" });
  ok("B3b live(hello 开流标记 —— 双源汇一)", v._qbStreams.global.state === "live"
    && v._qbStreams.global.failRun === 0);   // 握手成功不清失败计数(R2: 清零认帧不认握手)
  es.open();
  ok("B3c onopen 同源幂等(已 live 再开零变化)", v._qbStreams.global.state === "live");
  const callsR = v.apiCalls.length;
  const esR = esList.length;
  v._qbStreamResume("global");
  ok("B3d 进场核对零操作(_qbStreamResume: 流在场 want=true 直返 —— 核对丢失即拆流重建)",
    esList.length === esR && v.apiCalls.length === callsR
    && v._qbStreams.global.state === "live" && v._qbStreams.global.want === true);
  // —— C: 数据帧(首帧基线 / 尾点替代推进 / seq 断档重拉) ——
  es.emit("traffic", { seq: 1, scope: "global", points: [{ t: 1030, dl: 30, up: 40 }] });
  ok("C1 首帧基线(断档检测在基线之后) + 同 t 尾点替代(GET 组尾点被事件样本真值替代 —— 步进)",
    v._qbStreams.global.seq === 1 && S7P(v).length === 2
    && S7P(v)[1].t === 1030 && S7P(v)[1].dl === 30);
  es.emit("traffic", { seq: 2, scope: "global", points: [{ t: 1060, dl: 5, up: 6 }] });
  ok("C2 seq 连续 + 新样本尾点追加(每 tick 替代推进) + tail 缓冲登记",
    v._qbStreams.global.seq === 2 && S7P(v).length === 3
    && S7P(v)[2].t === 1060
    && v._qbStreams.global.store.getSnapshot().tail.length === 2 && v._qbStreams.global.store.getSnapshot().tail[1].t === 1060);
  const callsC3 = v.apiCalls.length;
  es.emit("traffic", { seq: 9, scope: "global", points: [{ t: 1090, dl: 7, up: 8 }] });
  ok("C3 seq 断档(队列满丢弃留痕) -> seq 重基线 + 立即 GET 重拉(D9)",
    v._qbStreams.global.seq === 9 && v.apiCalls.length === callsC3 + 1
    && v.apiCalls[v.apiCalls.length - 1].path.indexOf("/api/traffic/qb/global") === 0);
  await flush(); await flush();
  ok("C3b 重拉落袋: GET 空列(无样本)时事件尾点缓冲全量归并回显示列",
    S7P(v).length === 3 && S7P(v)[2].t === 1090);
  // C4 重拉节流: 3s 内重复断档不再打 GET(防断档风暴)
  const callsC4 = v.apiCalls.length;
  es.emit("traffic", { seq: 20, scope: "global", points: [{ t: 1120, dl: 1, up: 1 }] });
  ok("C4 重拉 3s 节流(断档风暴防御): 节流窗内断档只重基线不发 GET",
    v._qbStreams.global.seq === 20 && v.apiCalls.length === callsC4);
  // —— C6(评审 T4a-R3/R2): ES onerror 路径 + 失败计数语义(清零认帧不认握手) ——
  {
    const vo = mkVm();
    vo.qbHistData = COL(1030, 2);
    vo._qbStreamStart("global");
    await flush(); await flush(); await flush();
    const eo = esList[esList.length - 1];
    eo.open();
    eo.emit("traffic", { seq: 1, scope: "global", points: [{ t: 1030, dl: 1, up: 1 }] });
    ok("C6pre live 且来帧计数归零(基线)", vo._qbStreams.global.state === "live"
      && vo._qbStreams.global.failRun === 0 && vo._qbStreams.global.es === eo);
    eo.fail();
    ok("C6a ES onerror(live->retry): 关连(st.es=null) + 计失败轮 1 + 3s 换票重开定时器"
      + "(漏置 null = 双连叠加/漏汇 retry = 永不降级, 任一回归即红)",
      eo.closed === true && vo._qbStreams.global.es === null
      && vo._qbStreams.global.state === "retry" && vo._qbStreams.global.failRun === 1
      && timerArmed(3000));
    fireOne(3000); await flush(); await flush(); await flush();
    const eo2 = esList[esList.length - 1];
    eo2.open();   // 握手成功但零帧(空闪连形态)
    ok("C6b 握手成功不清失败计数(onopen 不清 —— 空闪连 0/1 振荡形态被打破, R2)",
      vo._qbStreams.global.state === "live" && vo._qbStreams.global.failRun === 1);
    eo2.fail();
    ok("C6c 空闪连第 2 轮: 计轮 2(可积累到上限降级, E7 可达性)",
      vo._qbStreams.global.failRun === 2 && vo._qbStreams.global.state === "retry");
    fireOne(3000); await flush(); await flush(); await flush();
    const eo3 = esList[esList.length - 1];
    eo3.open();
    eo3.emit("traffic", { seq: 2, scope: "global", points: [{ t: 1060, dl: 2, up: 2 }] });
    ok("C6d 来帧清零(正常瞬断形态: 流过数据后断, 重连来帧即归零不积累)",
      vo._qbStreams.global.failRun === 0 && vo._qbStreams.global.state === "live");
    eo3.fail();
    ok("C6e 瞬断后再断: 计轮从 1 起算(前轮已被帧清零)",
      vo._qbStreams.global.failRun === 1 && timerArmed(3000));
    vo._qbStreamStop("global");
  }
  // —— C6f(评审 T4a-R3): 混合计轮(票据失败 1 轮 + ES 失败 2 轮交叉)达 3 -> 降级 ——
  {
    const vp = mkVm();
    vp.apiFail = true; vp.apiFailMsg = "HTTP 503";
    vp._qbStreamStart("global");
    await flush(); await flush(); await flush();   // 票据失败轮 1
    vp.apiFail = false;
    fireOne(3000); await flush(); await flush(); await flush();   // 重开: 建流成功
    const ep = esList[esList.length - 1];
    ep.open();                                     // 握手成功(零帧, 不清轮 —— R2)
    ep.fail();                                     // ES 失败轮 2
    fireOne(3000); await flush(); await flush(); await flush();   // 重开
    const ep2 = esList[esList.length - 1];
    ep2.open();
    ep2.fail();                                    // ES 失败轮 3 -> 降级
    ok("C6f 混合计轮(票据 1 + ES 2 交叉)达 3 -> 降级 GET 轮询接管(E7)",
      vp._qbStreams.global.failRun === 3 && vp._qbStreams.global.degraded === true
      && !!vp._polls["qb:global"]);
    vp._qbStreamStop("global");
  }
  // —— C5: GET 快照晚于事件(竞态归并): t > GET 列末 t 的尾点保留, t <= 的视为已折叠 ——
  {
    const v2 = mkVm();
    v2.qbHistData = COL(1030, 2);
    v2.apiData = COL(1030, 2);   // GET 列末 t = 1030
    v2._qbStreamStart("global");
    await flush(); await flush(); await flush();
    const e2 = esList[esList.length - 1];
    e2.open();
    e2.emit("traffic", { seq: 1, scope: "global", points: [{ t: 1030, dl: 30, up: 40 }] });
    e2.emit("traffic", { seq: 2, scope: "global", points: [{ t: 1060, dl: 5, up: 6 }] });
    v2.qbHistData = JSON.parse(JSON.stringify(v2.apiData));   // 模拟 _qbLoad 落袋次序(先换数据)
    v2._qbStreamOnLoad("global", v2.apiData);                 // 再做对账归并(生产同序)
    ok("C5 GET 竞态归并: t > GET列末 的事件尾点保留(1060), t <= 的被组粒度列折叠(1030 回 GET 真值)",
      S7P(v2).length === 3 && S7P(v2)[1].t === 1030
      && S7P(v2)[1].dl === 2 && S7P(v2)[2].t === 1060
      && v2._qbStreams.global.store.getSnapshot().tail.length === 1 && v2._qbStreams.global.store.getSnapshot().tail[0].t === 1060);
    ok("C5b GET 落袋 = 对账基准: pullFail 复位 + lastT 归位(取最新已知样本 ts)",
      v2._qbStreams.global.pullFail === false && v2._qbStreams.global.lastT === 1060);
  }
  // —— D: 徽标(两文案两态 / 恢复消显 / 位置同步) ——
  {
    function mkEl() {
      return {
        className: "", style: {}, textContent: "", isConnected: true, parentElement: null, children: [],
        classList: {
          _set: new Set(),
          toggle(cls, force) {
            const want = force === undefined ? !this._set.has(cls) : !!force;
            if (want) this._set.add(cls); else this._set.delete(cls);
            return want;
          },
          contains(cls) { return this._set.has(cls); },
        },
        remove() {
          if (this.parentElement) {
            const i = this.parentElement.children.indexOf(this);
            if (i >= 0) this.parentElement.children.splice(i, 1);
            this.parentElement = null;
          }
          this.isConnected = false;
        },
        appendChild(c) { c.parentElement = this; this.children.push(c); c.isConnected = true; },
      };
    }
    global.document.createElement = () => mkEl();
    const wrap = mkEl();
    const u = {
      root: { isConnected: true, querySelector: (s) => (s === ".u-wrap" ? wrap : null) },
      _wrap: wrap, bbox: { left: 60, top: 10, width: 800, height: 300 }, data: [],
      _qbScope: "global",
    };
    v._qbCharts = { global: u };
    v._qbStallBadgeEnsure(u);
    ok("D1 徽标建面: .qb-stall-badge 挂 .u-wrap(.u-wrap 末位) + 初始隐藏",
      !!u._qbStallBadge && u._qbStallBadge.className === "qb-stall-badge"
      && wrap.children[wrap.children.length - 1] === u._qbStallBadge
      && u._qbStallBadge.style.display === "none");
    v._qbStallBadgeEnsure(u);
    ok("D1b ensure 幂等(再调零操作 —— 与 _qbFxAnchorEnsure 同款纪律)",
      wrap.children.length === 1 && u._qbStallBadge === wrap.children[0]);
    const st = v._qbStreams.global;
    st.state = "live"; st.degraded = false; st.pullFail = false;
    st.lastT = nowS() - 100;   // 末样本落后墙钟 100s
    v.qbHistData.meta = Object.assign({}, META);   // si = 1.5 -> 阈值 4.5s
    v._qbStallBadgeSync(u);
    ok("D2 冻结态: 「滞后 Ns」(N = 末样本 ts vs 墙钟取整) + qb-stall-down 类不在",
      /^滞后 \d+s$/.test(u._qbStallBadge.textContent)
      && !u._qbStallBadge.classList.contains("qb-stall-down")
      && u._qbStallBadge.style.display === "");
    ok("D2b 位置 = 判定线 x(bbox 右缘 860)/绘图区顶沿(10+3) —— 尾点旁不遮菱形",
      u._qbStallBadge.style.left === "860px" && u._qbStallBadge.style.top === "13px");
    u._qbStallBadge.style.left = "keep";
    v._qbStallBadgeSync(u);
    ok("D2c 同位置重同步零改写(变值才写)", u._qbStallBadge.style.left === "keep");
    st.pullFail = true;
    v._qbStallBadgeSync(u);
    ok("D3 静默叠加对账失败 -> 升格「已断连」(两条取数路径都断) + qb-stall-down 类挂",
      u._qbStallBadge.textContent === "已断连"
      && u._qbStallBadge.classList.contains("qb-stall-down"));
    st.pullFail = false;
    st.lastT = nowS();   // 新帧到: 沉默解除
    v._qbStallBadgeSync(u);
    ok("D4 恢复(新帧到/seq 续上)徽标自动消显", u._qbStallBadge.style.display === "none");
    st.state = "retry";
    v._qbStallBadgeSync(u);
    ok("D5a 重连中(retry)-> 「已断连」(流断开且重连中)", u._qbStallBadge.textContent === "已断连");
    st.state = "live"; st.degraded = true;
    v._qbStallBadgeSync(u);
    ok("D5b 降级态 -> 「已断连」照显(E7)", u._qbStallBadge.textContent === "已断连");
    st.degraded = false; st.state = "connecting"; st.lastT = nowS() - 100;
    v._qbStallBadgeSync(u);
    ok("D5c connecting(票据/握手在途)不惊扰: 隐藏", u._qbStallBadge.style.display === "none");
    st.state = "stopped";
    v._qbStallBadgeSync(u);
    ok("D5d 流已停: 隐藏(want=false 同)", u._qbStallBadge.style.display === "none");
    // D6 静默沿立即 GET 重拉(watchdog 行为面): live + 静默超 3 x si -> 一次 GET
    // (墙钟前跳 10s: 越过 C3 重拉的 3s 节流窗 —— 本拍重拉是对账节流之外的独立通道)
    off += 10000;
    st.state = "live"; st.lastT = nowS() - 100; st.silentPull = false;
    const callsD6 = v.apiCalls.length;
    v._qbStallTick("global");
    ok("D6 静默沿(>3 x si)watchdog 立即 GET 重拉一次(D9) + silentPull 记账防重复",
      v.apiCalls.length === callsD6 + 1 && st.silentPull === true);
    v._qbStallTick("global");
    ok("D6b 同一段静默内不重复重拉(30s 对账兜周期)", v.apiCalls.length === callsD6 + 1);
    es.emit("traffic", { seq: 30, scope: "global", points: [{ t: nowS(), dl: 1, up: 1 }] });
    ok("D6c 新帧到: silentPull 复位(下一次静默重新判)", st.silentPull === false);
    // —— D7(评审 T4a-R4): pullFail 生产分支 —— 流活时对账 GET 失败(feeding 门内):
    //     pullFail 记账 + 数据不清 + 错误态不亮(回旧语义 = 对账失败闪空态一帧, 回归即红) ——
    {
      await flush(); await flush();   // D6 静默重拉的 GET 落定(loading 复位, 计时起点不叠)
      off += 10000;                   // 越过 D6 重拉的 3s 节流窗
      st.lastT = nowS();              // 静默解除基线(徽标先隐)
      v._qbStallBadgeSync(u);
      ok("D7 pre 徽标隐藏(数据面新鲜)", u._qbStallBadge.style.display === "none");
      v.apiFail = true; v.apiFailMsg = "HTTP 500";
      const dataBefore = v.qbHistData;
      const errBefore = v.qbHistError;
      v._qbReconcile("global");
      await flush(); await flush();
      ok("D7a 对账 GET 失败(feeding 门): pullFail 记账 + 显示列不清 + 错误态不亮",
        st.pullFail === true && v.qbHistData === dataBefore
        && v.qbHistError === errBefore && v.qbHistData !== null);
      st.lastT = nowS() - 100;        // 静默叠加 -> 徽标升格
      v._qbStallBadgeSync(u);
      ok("D7b 静默叠加对账失败: 徽标升格「已断连」(两条取数路径都断)",
        u._qbStallBadge.textContent === "已断连");
      v.apiFail = false;
      v.apiData = COL(2000, 3);
      v._qbStreamPullNow("global", true);   // 对账恢复(force: 生产 _qbLoad 全链)
      await flush(); await flush();
      ok("D7c 对账恢复: pullFail 复位 + 徽标退回(「已断连」升格撤销)",
        st.pullFail === false && u._qbStallBadge.textContent.indexOf("已断连") < 0);
      v.apiData = null;
    }
  }
  // —— E: 降级路径(E7: 票据 503 / 连续 3 轮失败 -> GET 轮询兜底; 60s 保守重试恢复) ——
  {
    const v3 = mkVm();
    v3.apiFail = true; v3.apiFailMsg = "HTTP 503";
    const esE = esList.length;
    v3._qbStreamStart("global");
    await flush(); await flush(); await flush();
    ok("E1 票据 503: 计失败轮 1 + 3s 换票重开定时器(照 polling.js 重试纪律)",
      v3._qbStreams.global.state === "retry" && v3._qbStreams.global.failRun === 1
      && timerArmed(3000) && esList.length === esE);   // 建流失败: 无新 ES 实例
    fireOne(3000); await flush(); await flush(); await flush();
    ok("E2 第 2 轮失败: 仍 retry(未达上限)", v3._qbStreams.global.failRun === 2
      && v3._qbStreams.global.degraded === false);
    fireOne(3000); await flush(); await flush(); await flush();
    ok("E3 连续 3 轮失败 -> 降级: GET 轮询接管(qb:global 在表) + 对账停摆 + 60s 恢复定时器",
      v3._qbStreams.global.degraded === true && v3._qbStreams.global.state === "degraded"
      && !!v3._polls["qb:global"] && timerArmed(60000));
    const callsE3 = v3.apiCalls.length;
    v3._qbReconcile("global");
    ok("E3b 降级态对账停摆(_qbStreamPullNow 的 degraded 门)", v3.apiCalls.length === callsE3);
    // 60s 重试(仍失败) -> 再走 retry -> 3 轮 -> 降级(已降级不重复拉轮询)
    fireOne(60000); await flush(); await flush(); await flush();
    fireOne(3000); await flush(); await flush(); await flush();
    fireOne(3000); await flush(); await flush(); await flush();
    fireOne(3000); await flush(); await flush(); await flush();
    ok("E4 降级恢复失败循环: 仍降级 + 轮询不重复重启(幂等)",
      v3._qbStreams.global.degraded === true && !!v3._polls["qb:global"] && timerArmed(60000));
    // 恢复: 票据/建流成功 -> live -> 降级撤销 + GET 轮询退役 + 立即对账
    v3.apiFail = false;
    v3.apiData = COL(2000, 3);
    fireOne(60000); await flush(); await flush(); await flush();
    const e3 = esList[esList.length - 1];
    e3.open();
    await flush(); await flush();
    ok("E5 流恢复: 降级撤销 + GET 轮询退役(qb:global 摘除) + 回 live",
      v3._qbStreams.global.degraded === false && v3._qbStreams.global.state === "live"
      && v3._polls["qb:global"] == null);
    ok("E5b 恢复后立即对账一次(轮询期可能积了滞后)",
      v3.apiCalls.some((c) => c.path.indexOf("/api/traffic/qb/global") === 0)
      && S7P(v3).length === 3);
    v3._qbStreamStop("global");
  }
  // —— F: 清理面(照 stopEvents 四件; 幂等) ——
  {
    // F0(评审 T4a-R6): 关流清「在挂的重试定时器」—— 先制造一轮票据失败(3s 定时器在挂)再关流
    const v7 = mkVm();
    v7.apiFail = true; v7.apiFailMsg = "HTTP 503";
    v7._qbStreamStart("global");
    await flush(); await flush(); await flush();   // 轮 1 失败 -> 3s 重试定时器在挂
    ok("F0 pre: 重试定时器确在挂(非空转前提)", timerArmed(3000)
      && v7._qbStreams.global.state === "retry");
    v7._qbStreamStop("global");
    ok("F0 关流清在挂重试定时器(fireOne 无拍可点 -> 不会再触发 connect)+ 单柄置 null + state 归位",
      !timerArmed(3000) && v7._qbStreams.global.retry === null
      && v7._qbStreams.global.state === "stopped");
    const v4 = mkVm();
    v4.qbHistData = COL(1030, 2);
    v4._qbStreamStart("global");
    await flush(); await flush(); await flush();
    const es4 = esList[esList.length - 1];
    es4.open();
    es4.emit("traffic", { seq: 1, scope: "global", points: [{ t: 1030, dl: 9, up: 9 }] });
    v4._qbStreamStop("global");
    ok("F1 关流: ES close + retry 清 + 三张定时器(qb-acc/qb-wd/qb)全收 + 状态归位",
      es4.closed === true && !timerArmed(3000) && !timerArmed(60000)
      && v4._polls["qb-acc:global"] == null && v4._polls["qb-wd:global"] == null
      && v4._polls["qb:global"] == null
      && v4._qbStreams.global.state === "stopped" && v4._qbStreams.global.want === false);
    ok("F1b seq/沉默基线随停流归置(S7 尾缓冲唯一真值在 store 快照, 不随 stop 清零)",
      S7T(v4).length === 1 && S7T(v4)[0].t === 1030
      && v4._qbStreams.global.seq === null
      && v4._qbStreams.global.lastT === 0 && v4._qbStreams.global.pullFail === false);
    v4._qbStreamStop("global");
    ok("F2 关流幂等(未开也安全, 重复调用零异常零变化)",
      v4._qbStreams.global.state === "stopped" && v4._qbStreams.global.want === false);
    const esBefore = esList.length;
    v4._qbStreamStart("global");
    await flush(); await flush(); await flush();
    ok("F3 重开: 先停后起(重复开连不泄漏 —— 恰一条新 ES)",
      esList.length === esBefore + 1 && v4._qbStreams.global.want === true);
    v4._qbStreamStop("global");
    // F4 目标未就绪(torrent 无 hash)不开流(防御: 空目标 URL 必 400)
    const v5 = mkVm({ drawer: { open: true, scope: "global" }, drawerIsTraffic: true });
    const esBefore5 = esList.length;
    v5._qbStreamStart("torrent");   // drawer.hash 缺失 -> stream() 给 "torrent:" -> 拒开
    ok("F4 目标未就绪(torrent 无 hash)不开流不发请求", esList.length === esBefore5
      && v5.apiCalls.length === 0);
    // F5 落票后复查(await 期间已停流): 票据到手但代际已翻(want 亦清) -> 不建流
    const esBefore6 = esList.length;
    const v6 = mkVm();
    v6._qbStreamStart("global");
    v6._qbStreamStop("global");   // await 换票期间关流(代际翻新)
    await flush(); await flush(); await flush();
    ok("F5 落票后复查(polling.js #7 同款竞态窗口 + 代际判据): 停流后落票不建流",
      esList.length === esBefore6 && v6._qbStreams.global.state === "stopped");
  }
  // —— G: 会话代际(评审 T4a-R1): stop/restart 翻代 —— 在途换票 continuation 落票即弃 ——
  {
    // a. 重开竞态(页签/抽屉在换票 RTT 内关-开): 旧 continuation 带票丢弃, 恰一条新 ES
    //    (无双建: 双建时 st.es 后写覆盖前写 = 先建 ES 永不 close 的订阅泄漏)
    const vg = mkVm();
    const esG = esList.length;
    vg._qbStreamStart("global");        // connect A 在途(换票 await)
    vg._qbStreamStop("global");         // 代际翻新 + 复位 busy 门
    vg._qbStreamStart("global");        // 新会话 connect B 在途
    await flush(); await flush(); await flush();
    ok("G1 重开竞态: 旧 continuation 带票丢弃不建流(恰一条新 ES —— 双建即泄漏)",
      esList.length === esG + 1 && vg.apiCalls.length === 2   // 两次换票都发出(旧票弃置)
      && vg._qbStreams.global.want === true && vg._qbStreams.global.gen >= 2);
    esList[esList.length - 1].open();
    ok("G1b 新会话状态完好(live 可达)", vg._qbStreams.global.state === "live");
    vg._qbStreamStop("global");
    // b. 在途重试定时器触发的 connect 被 stop 打断(同代际面)
    const vh = mkVm();
    vh.apiFail = true; vh.apiFailMsg = "HTTP 503";
    const esH = esList.length;
    vh._qbStreamStart("global");
    await flush(); await flush(); await flush();   // 轮 1 失败 -> 3s 重试定时器
    vh.apiFail = false;
    fireOne(3000);                      // 重试触发的 connect C 在途(换票 await)
    vh._qbStreamStop("global");         // 代际翻新: connect C 作废
    vh._qbStreamStart("global");        // 新会话 connect D
    await flush(); await flush(); await flush();
    ok("G2 在途重试触发的 connect 被 stop 打断: 旧 continuation 同样带票弃置(恰一条新 ES)",
      esList.length === esH + 1 && vh._qbStreams.global.want === true);
    esList[esList.length - 1].open();
    ok("G2b 新会话 live(重试路径同受代际保护)", vh._qbStreams.global.state === "live");
    vh._qbStreamStop("global");
    // c. 旧连监听器不误伤新会话(来连核验 st.es === es 三面: onerror/onopen/帧)
    const vk = mkVm();
    vk.qbHistData = COL(1030, 2);
    vk._qbStreamStart("global");
    await flush(); await flush(); await flush();
    const ek = esList[esList.length - 1];
    ek.open();
    const ghost = new global.EventSource("/api/traffic/qb/stream?scope=global&ticket=ghost");
    vk._qbStreams.global.es = ghost;    // 手工接管: 模拟新会话已建流、旧连未及 close 的窗口
    const callsK = vk.apiCalls.length;
    ek.fail();
    ok("G3 旧连 onerror: 不动新会话(st.es 保持 ghost / state 不翻 retry / 零重试定时器 / 零新请求)",
      vk._qbStreams.global.es === ghost && vk._qbStreams.global.state === "live"
      && !timerArmed(3000) && vk.apiCalls.length === callsK);
    ek.emit("traffic", { seq: 9, scope: "global", points: [{ t: 1090, dl: 7, up: 8 }] });
    ok("G3b 旧连帧: 不改写新会话显示列(合并零发生)",
      S7P(vk).length === 2 && S7P(vk)[1].t === 1030);
    vk._qbStreams.global.state = "connecting";   // 模拟 ghost 会话仍在握手
    ek.open();
    ok("G3c 旧连 onopen 不改写新会话状态(仍 connecting —— 防旧连监听器改写 st)",
      vk._qbStreams.global.state === "connecting");
    vk._qbStreamStop("global");
  }
  // —— H: S3 单一拍源: 帧只落袋; beat 驱动一拍一渲染; 静默拍幂等(隐藏门在骨架 I 节) ——
  {
    const vz = mkVm();
    let builds = 0;
    vz._qbChartBuild = () => { builds += 1; return true; };
    vz.qbHistData = COL(1030, 2);
    vz._qbStreamStart("global");
    await flush(); await flush(); await flush();
    const ez = esList[esList.length - 1];
    ez.open();
    ez.emit("traffic", { seq: 1, scope: "global", points: [{ t: 1030, dl: 9, up: 9 }] });
    ok("H1 帧到达零拍: 合并落袋 + seq 提交, 但 build 调用 0(S3 极性反转即红)",
      S7P(vz)[1].dl === 9 && builds === 0
      && vz._qbStreams.global.store.getSnapshot().seq > 0);
    vz._qbTrafficBeat();
    ok("H2 beat 驱动首拍: 快照渲染恰 1 次", builds === 1);
    vz._qbTrafficBeat();
    ok("H3 静默拍幂等: 同 seq 快照零渲染(无空拍抖动)", builds === 1);
    ez.emit("traffic", { seq: 2, scope: "global", points: [{ t: 1060, dl: 5, up: 6 }] });
    vz._qbTrafficBeat();
    ok("H4 下一拍 beat 取新快照渲染一次(存储照常推进, 不在数据到达侧起拍)",
      S7P(vz).length === 3 && S7P(vz)[2].t === 1060 && builds === 2);
    ez.emit("traffic", { seq: 3, scope: "global", points: [{ t: 1090, dl: 7, up: 8 }] });
    ok("H5 帧仍零拍", builds === 2 && S7P(vz)[3].t === 1090);
    vz._qbTrafficBeat();
    ok("H6 下一拍 beat 再渲染一次", builds === 3);
    // S6: 隐藏期数据层继续合并(commit seq 递增), 渲染仍由 beat 门控; 隐藏态由 lifecycle
    // 经 _qbTrafficVisibility 注入 hiddenPhase, 数据帧不再打回场标记(resumeRewin 已删)
    vz._qbCharts = { global: { _qbBeat: {}, redraw() {} } };
    global.document.hidden = true;
    vz._qbTrafficVisibility(true);
    const seqH = vz._qbStreams.global.store.getSnapshot().seq;
    ez.emit("traffic", { seq: 4, scope: "global", points: [{ t: 1120, dl: 4, up: 5 }] });
    ok("H7 隐藏期 store 照常合并+ seq 递增(隐藏门只挡 beat 渲染, 不挡 commit)",
      vz._qbStreams.global.store.getSnapshot().seq === seqH + 1
      && S7P(vz).some((p) => p.t === 1120) && builds === 3);
    ok("H8 隐藏态经 _qbTrafficVisibility 注入 hiddenPhase, 数据帧零 resumeRewin 打标(S6)",
      vz._qbCharts.global._qbBeat.hiddenPhase === true
      && vz._qbCharts.global._qbBeat.resumeRewin === undefined);
    global.document.hidden = false;
    vz._qbTrafficVisibility(false);   // hiddenPhase 翻转直接驱动一次落地
    ok("H9 回场首拍恢复渲染一次(hiddenPhase 翻转驱动, 取 store 最终快照)", builds === 4);
    vz._qbStreamStop("global");
  }
  // —— I: polling.js 的 /api/events beat 转发 hook(S3 接线; ver 监听不动) ——
  {
    let beats = 0;
    const vb = Object.assign({
      authOk: true, apiCalls: [], _lastBeatAt: undefined,
      _noteViewVersion: () => {},
      _qbTrafficBeat: () => { beats += 1; },
    }, P);
    vb.api = async (path) => {
      vb.apiCalls.push(path);
      return { ticket: "T-BEAT" };
    };
    await vb.startEvents();
    const eb = esList[esList.length - 1];
    eb.emit("ver", { ver: 1 });
    ok("I1 ver 监听不转发流量图拍(ver 语义零改动)", beats === 0);
    eb.emit("beat", { ver: 1 });
    ok("I2 beat 恰一次转发到流量图(单一拍源接线) + 活时间戳回填",
      beats === 1 && vb._lastBeatAt > 0);
    eb.emit("beat", "not-json");
    ok("I3 坏帧 beat 仍照转一拍(拍源不依赖 payload 解析)", beats === 2);
    global.document.hidden = true;
    eb.emit("beat", { ver: 2 });
    ok("I4 隐藏期 beat 不转发到图(渲染冻结单点在骨架, 活时间戳照回填)",
      beats === 2 && vb._lastBeatAt > 0);
    global.document.hidden = false;
    eb.emit("beat", { ver: 2 });
    ok("I5 回场下一拍 beat 恢复转发(图取 store 最终快照)", beats === 3);
    vb.stopEvents();
  }
  // —— J: r2-F6 换肤 seq 回填行为面(静态钉见 _qbOnThemeChange 文本断言) ——
  // 落袋 seq=N 首拍渲染 -> 派发 autoqb:themechange(destroy 清 seq -> 直建 -> 回填当前 seq)
  // -> 下一拍 seq 相同零重复渲染。真 _qbChartBuild/_qbChartBeat/_qbOnThemeChange, 只桩 rAF
  // 动画(与本用例无关的画布动效)与轻量 DOM/uPlot(见顶部桩)。F6 修复前(无 seq 回填)J3 红。
  {
    let builds = 0;
    const vj = mkVm();
    vj.qbHistData = COL(1030, 2);
    vj.$refs = { qbChartHost: {
      isConnected: true, clientWidth: 800, clientHeight: 300,
      addEventListener() {}, appendChild() {}, querySelector() { return null; },
    } };
    vj._qbChartBuild = function (scope, pts) { builds++; return M._qbChartBuild.call(this, scope, pts); };
    vj._qbBeatStart = () => {};   // 画布动画不在本用例面(首拍建图 seed 视口由真 build 完成)
    vj._qbStreamStart("global");
    await flush(); await flush(); await flush();
    const ej = esList[esList.length - 1];
    ej.open();
    ej.emit("traffic", { seq: 1, scope: "global", points: [{ t: 1060, dl: 5, up: 6 }] });
    const seqJ = vj._qbStreams.global.store.getSnapshot().seq;
    ok("J0 前置: 帧落袋 seq=N 且 build 0(数据到达零拍)", seqJ > 0 && builds === 0);
    vj._qbTrafficBeat();
    ok("J1 首拍渲染: build 恰一次 + renderSeq 记账为当前快照 seq",
      builds === 1 && vj._qbStreams.global.renderSeq === seqJ);
    global.dispatchTheme();
    ok("J2 换肤重建: themechange 触发真 _qbOnThemeChange 一次重建(build 2) + 回填当前 seq",
      builds === 2 && vj._qbCharts.global && !vj._qbCharts.global.destroyed
      && vj._qbStreams.global.renderSeq === seqJ);
    vj._qbTrafficBeat();
    ok("J3 下一拍 seq 同零重复渲染: build 仍恰两次(无回填时此处必红为 3)",
      builds === 2 && vj._qbStreams.global.renderSeq === seqJ);
    vj._qbStreamStop("global");
  }
  console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
    failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
})().catch((e) => { console.error("PROBE CRASH: " + (e && e.stack || e)); process.exit(1); });
"""


def test_frontend_qb_stream_merge_degrade_and_badge_battery():
    """SSE 主路径 node 电池 + 生命周期静态钉(T4a, plan 26-11-18-0037 阶段 3 子波 2)

    判定帧节拍源换轴(D7)后的前端事件驱动面, 行为级真跑(真骨架 + 真图方法 + 桩):
    - 合并语义(模块级 _qbStreamAppend 纯函数): t > 列末追加「最新测量」尾点(步进) / t == 列末
      尾点替代 / 同值重发 false / t < 列末丢弃(GET 竞态不得回退) / 显式空值点透传 / 超预算
      (500+64)从头截断;
    - wiring: 换票(POST /api/events/ticket)-> EventSource(?scope=&ticket=) 建流; 对账 30s +
      watchdog 两张骨架定时器; live 状态经 onopen/hello 双源; 进场核对零操作
      (_qbStreamResume: 流在场 want=true 直返, 不重连不发票 —— B3d);
    - 数据帧: 首帧基线(断档检测在基线之后, 后端契约)/ seq 连续推进 / 断档立即 GET 重拉 +
      3s 节流防断档风暴 / GET 快照晚于事件按 ts 归并(t > GET 列末保留, 其余折叠);
    - watchdog 静默沿(D9/R7): 流 live 且末样本 ts 落后墙钟超 3 x si -> 立即 GET 重拉一次
      (D6)+ silentPull 记账防同一段静默重复重拉(D6b)+ 新帧到复位(下一次静默重新判, D6c);
    - ES onerror 路径(评审 T4a-R3): live->retry 迁移全链(关连 st.es=null + 计失败轮 + 3s
      换票重开定时器, C6a)/ 空闪连计轮形态(握手成功不清计数 -> 可积累到上限, C6b/C6c)/
      正常瞬断形态(来帧清零不积累, C6d/C6e)/ 混合计轮(票据 1 + ES 2 交叉达 3 降级, C6f);
    - pullFail 生产分支(评审 T4a-R4): 流活时对账 GET 失败(feeding 门内)pullFail 记账 +
      显示列不清 + 错误态不亮(D7a)+ 静默叠加徽标升格「已断连」(D7b)+ 对账恢复复位(D7c);
    - S3 单一拍源(D8; 评审 T4a-R5 隐藏节流换代): 帧/GET 落袋零起拍, beat 每拍恰好一次快照
      渲染; 同 seq 静默拍幂等零渲染; document.hidden 期照常落袋但骨架 beat 转发跳过, 回场
      下一拍恢复转发(H1-H9 图侧, H7-H9 钉隐藏期 commit 照常合并 + hiddenPhase 翻转驱动一次落地
      (零 resumeRewin 打标) + 首拍渲染 + I4-I5 骨架侧); polling.js beat -> _qbTrafficBeat 转发
      hook(I1-I5, ver 语义不动);
    - 徽标(D3): 两文案两态(滞后 Ns = 末样本 ts vs 墙钟超 3 x si; 已断连 = retry/degraded/
      pullFail 叠加静默; connecting 不惊扰)+ 恢复自动消显 + 位置 = 判定线 x / 顶沿(变值才写);
    - 降级(E7): 票据 503 计失败轮, 连续 3 轮(3s/轮)失败 -> GET 轮询接管(qb:<scope> 骨架句柄)
      + 对账停摆 + 60s 保守重试; 恢复 = 流回来即撤销降级 + 轮询退役 + 立即对账;
    - 清理面: _qbStreamStop 收 ES/重试定时器/三张定时器/状态缓冲, 幂等; 在挂重试定时器真实
      清验(先票据失败一轮再关流, F0 —— 活流直关的空转断言不算数); 重开先停后起不泄漏;
      目标未就绪不开流; 落票后复查(await 期间已停流不建流, polling.js #7 同款 + 代际判据);
    - 会话代际(评审 T4a-R1): stop/restart 翻代 -> 在途换票 continuation 落票即弃(重开竞态
      G1 / 在途重试触发的 connect 被 stop 打断 G2 两形态, 恰一条新 ES = 双建泄漏即红)/
      旧连监听器三面核验(st.es === es: onerror 不误伤新会话 G3、旧帧不改写显示列 G3b、
      旧 onopen 不改写状态 G3c)。
    静态钉: E4 常量五件(对账 30s/静默 3 x si/重连 3s/失败上限 3/降级恢复 60s)+ _QB_SCOPES
    stream 构建器三形态 + 生命周期挂钩(打开 _qbStreamStart / 页签 _qbStreamStart("torrent") /
    _stopDrawerPoll 与 _qbTeardown 收流 / 进场 _qbStreamResume / 换窗不动流)+ 徽标接线
    (build ensure + _qbFxAnchorSync 顶部搭车 + destroy 清记录)+ CSS 单点(pointer-events:none /
    z-index 2 照 tooltip 惯例, --warn 断连色)+ 会话代际三件(stop 翻代 / connect 两处 await 后
    核验 / 四监听器来连核验)+ 失败计数单点(onopen 不清 / _qbStreamFrame 清)。无 node 静默跳过
    (同 _NODE_QB_TRAFFIC 口径)。
    A7c(F5-4 修剪线锚 = 显示视口锚, plan 26-11-26-2333 §03 F5-4 / S4-6 修剪线余量断言): 拆步
    在途滑动期修剪线取 _qbAnimAnchorAt 在途位(左缘余量 2 组距完整, 带内点不被目标锚误剪)+
    线外点照常修剪 + 静止拍回落记账锚同形(对照); 红绿双验: 现行代码(修剪线取 st.anchor 目标
    锚)红 1 项(A7c 带内点保留), 修复后绿。
    """
    shared = os.path.join(STATIC_ROOT, "shared")
    poll_path = os.path.join(shared, "polling.js")
    store_path = os.path.join(shared, "qb_traffic_store.js")
    js_path = os.path.join(shared, "qb_traffic_chart.js")
    poll_js = open(poll_path, encoding="utf-8").read()
    js = open(js_path, encoding="utf-8").read()
    store_js = open(os.path.join(shared, "drawer_store.js"), encoding="utf-8").read()
    drawer_js = read_shared("drawer.js")
    auth_js = open(os.path.join(shared, "auth.js"), encoding="utf-8").read()

    # —— E4 常量(模块常量不进配置, D5): 值漂移必须同步计划与本守阵 ——
    assert "const _QB_STREAM_RECONCILE_MS = 30000;" in js, \
        "缺对账周期常量 30s(E4: 流活着也低频 GET 全量校准, 缓冲归位组粒度)"
    assert "const _QB_STREAM_SILENCE_X = 3;" in js, \
        "缺静默阈值常量 3(E4: 静默 > 3 x si 起显「滞后 Ns」, R7 诚实等待)"
    assert "const _QB_STREAM_RETRY_MS = 3000;" in js, \
        "缺重连节奏常量 3s(照 polling.js 一次性票据换新票重开同拍)"
    assert "const _QB_STREAM_FAIL_MAX = 3;" in js, \
        "缺连续失败上限常量 3(达到即降级 GET 轮询, E7)"
    assert "const _QB_STREAM_RETRY_DEGRADE_MS = 60000;" in js, \
        "缺降级恢复重试周期常量 60s(保守侧: 降级期 GET 轮询在供数, 每分钟静默重试一次流)"
    assert "const _QB_RAW_POINTS_MAX = 500;" in js and "const _QB_STREAM_TAIL_HEADROOM = 64;" in js, \
        "缺事件尾点预算常量(MAX_RAW_POINTS 500 = §03 契约 + 64 余量; 超界从头截断防无界增长)"
    # —— _QB_SCOPES stream 构建器(与后端 _parse_scope 三形态同语法, 前端不自行编码) ——
    assert 'stream: () => "global",' in js \
        and 'stream: (t) => "torrent:" + (t.drawer.hash || ""),' in js \
        and 'stream: (t) => "group:" + (t.qbGroupKey || ""),' in js, \
        "_QB_SCOPES 缺 SSE 订阅 scope 构建器(global/torrent:<hash>/group:<key>)"
    # —— 生命周期挂钩(打开 / 页签 / 收口 / 进场 / 换窗 / 登出) ——
    od = re.search(r"async openDrawerTraffic\(scope, key\) \{\n(.*?)\n    \},", js, re.S)
    assert od and "this._qbLoad(scope);" in od.group(1) \
        and "this._qbStreamStart(scope);" in od.group(1) \
        and "this._qbPollStart(scope)" not in od.group(1), \
        "openDrawerTraffic 必须首拉 + 起 SSE 流(_qbStreamStart); GET 轮询骨架只在降级态拉起"
    assert 'this._qbLoad("torrent");' in store_js and 'this._qbStreamStart("torrent");' in store_js, \
        "drawer_store.js 流量页签分支缺首拉 + 起 SSE 流"
    assert 'this._qbPollStop("torrent");' in store_js and 'this._qbStreamStop("torrent");' in store_js, \
        "drawer_store.js _stopDrawerPoll 必须同收流量轮询与 SSE 流(页签切走/换目标/关面板即断流)"
    td = re.search(r"_qbTeardown\(\) \{\n(.*?)\n    \},", js, re.S)
    assert td and "this._qbPollStop(s);" in td.group(1) \
        and "this._qbStreamStop(s);" in td.group(1) \
        and "this._qbChartDestroy(s);" in td.group(1), \
        "_qbTeardown 必须单点收三挂点轮询 + SSE 流 + 图(closeDrawer/形态切换/登出全走这里)"
    assert "this._qbTeardown();" in drawer_js and "this._qbTeardown();" in auth_js, \
        "closeDrawer 与 _logout 必须走 _qbTeardown 单点(流随收 —— 登出不留后台流)"
    re_b = re.search(r"_qbReloadOnEnter\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert re_b and "this._qbStreamResume(scope);" in re_b.group(1) \
        and "this._qbLoad(scope);" in re_b.group(1), \
        "_qbReloadOnEnter 必须进场核对流在场(_qbStreamResume; 流活着零操作不重连)"
    sw = re.search(r"async _qbSetWindow\(scope, w\) \{\n(.*?)\n    \},", js, re.S)
    assert sw and "_qbStreamStart" not in sw.group(1) and "_qbStreamStop" not in sw.group(1), \
        "换窗不得动流(窗口是 GET 参数, 流 scope 不变 —— 换窗只首拉 + 流续)"
    # 换窗跟手(2026-12-11 报障「切换时间视图不跟手, 延迟很高」): 落袋必须立即渲染一拍, 不能等
    # 主循环 tick 转发的 beat(main_tick 1.5s 起 = 点击后最多白等一拍才换图); 且在途拍必须先收口
    # (旧列 L1 显示值/在途锚作废), 否则 _qbChartBeat 的「在途拍不抢」守卫会退让 —— 一拍播放中
    # 切窗(约一半概率)又回到等一拍的老毛病。
    swb = sw.group(1)
    assert "await this._qbLoad(scope)" in swb, "换窗必须等落袋结果(立即落地的前提是数据已到手)"
    # 落袋布尔是上面那个 if 的输入: 少一行 return, landed 恒 undefined -> 立即渲染永不触发,
    # 换窗又回到等一拍的老毛病, 而 _qbSetWindow 的其余断言照绿(守阵必须钉住来源, 不能只钉消费)。
    load_blk = re.search(r"async _qbLoad\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert load_blk and "return landed;" in load_blk.group(1), \
        "_qbLoad 必须返回落袋布尔(换窗立即渲染的输入; 缺则 landed 恒 undefined = 静默退化)"
    assert "this._qbChartBeat(scope);" in swb, \
        "换窗落袋必须立即渲染(_qbSetWindow -> _qbChartBeat) —— 等主循环 beat 转发即换窗不跟手"
    assert swb.index("this._qbBeatCancel(u0);") < swb.index("this._qbChartBeat(scope);"), \
        "换窗必须先收口在途拍(旧列显示值作废)再起新拍 —— 否则被在途守卫挡回, 仍要等一拍"
    assert "t.shown = t.live ? t.target : null;" in swb, \
        "换窗收口必须把双轨显示值写回真值(与 _qbChartRescale 同款语义)"
    # —— 徽标接线(建面/同步搭车/销毁清记录)——
    assert "this._qbStallBadgeEnsure(u);" in js and "u._qbScope = scope;" in js, \
        "建图缺徽标幂等建面(_qbStallBadgeEnsure)或图记录缺 scope 反查标记(_qbSync 点无 scope 参数)"
    fx_sync = re.search(r"_qbFxAnchorSync\(u\) \{\n(.*?)\n      const anc = u && u\._qbFxAnchors;", js, re.S)
    assert fx_sync and "this._qbStallBadgeSync(u);" in fx_sync.group(1), \
        "徽标同步必须搭车 _qbFxAnchorSync 顶部(四处几何同步点覆盖面一致; 不受 FX 门控 —— anc 早退之前)"
    assert "u._qbStallBadge = null;" in js, "_qbChartDestroy 必须清徽标图记录引用(换肤/重建零残留)"
    # —— CSS 单点(_qbChartInjectCss: pointer-events/z-index 照 tooltip 惯例 views.css .hist-tip) ——
    assert ".qb-stall-badge { position: absolute; transform: translateX(-100%); padding-right: 6px;" \
        " pointer-events: none;" in js, \
        "徽标 CSS 缺 transform 右收/pointer-events:none(悬停/FX 不受干扰)"
    assert ".qb-stall-badge.qb-stall-down { color: var(--warn); }" in js, \
        "徽标断连态缺 --warn 色分义(两文案两态的视觉面)"
    # —— 会话代际与来连核验(评审 T4a-R1)/ 失败计数单点(评审 T4a-R2)——
    assert "st.gen = (st.gen || 0) + 1;" in js, \
        "_qbStreamStop 必须翻会话代际(在途换票 continuation 落票即弃 —— 重开竞态双建即订阅泄漏)"
    assert "const myGen = st.gen || 0;" in js and js.count("if (st.gen !== myGen) return;") == 2, \
        "_qbStreamConnect 必须在换票前捕获代际且两处 await 后核验(catch 分支 + 落票后), 旧 continuation 不得建流"
    assert "es.onopen = () => { if (st.es === es)" in js \
        and 'es.addEventListener("hello", () => { if (st.es === es)' in js \
        and js.count("if (st.es !== es) return;") >= 2, \
        "onopen/hello/帧/onerror 四监听器必须核验来连 === st.es(旧连不误伤新会话也不自救)"
    fb = re.search(r"_qbStreamOnOpen\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert fb and "st.failRun = 0" not in fb.group(1), \
        "失败计数不得在 onopen 清(握手成功 ≠ 可用 —— 空闪连 0/1 振荡使 E7 降级不可达, 评审 T4a-R2)"
    frm = re.search(r"_qbStreamFrame\(scope, fr\) \{\n(.*?)\n      if \(st\.seq == null\) \{", js, re.S)
    assert frm and "st.failRun = 0;" in frm.group(1), \
        "失败计数清零单点必须在 _qbStreamFrame(本连产出过数据帧)处 —— onopen 清即 R2 回归"
    # —— S3 单一拍源静态钉(D8): 数据落袋零起拍, beat 是唯一渲染入口 ——
    pbeat = re.search(r'es\.addEventListener\("beat", \(e\) => \{\n(.*?)\n      \}\);', poll_js, re.S)
    assert pbeat and "this._noteViewVersion(p.ver)" in pbeat.group(1) \
        and "this._qbTrafficBeat()" in pbeat.group(1) \
        and "!document.hidden" in pbeat.group(1), \
        "polling.js beat 监听必须保留 ver 裁决并向流量图转发一拍(隐藏期不转发; 单一拍源接线)"
    cbeat = re.search(r"_qbChartBeat\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert cbeat and "st.store.getSnapshot()" in cbeat.group(1) \
        and "st.renderSeq === snap.seq" in cbeat.group(1) \
        and "hidden" not in cbeat.group(1), \
        "_qbChartBeat 必须取 store 快照且同 seq 幂等(静默拍零渲染; 隐藏门只在骨架, 图侧零隐藏判断)"
    for pat in (r"_qbStreamFrame\(scope, fr\) \{\n(.*?)\n    \},", r"async _qbLoad\(scope\) \{\n(.*?)\n    \},"):
        body = re.search(pat, js, re.S)
        assert body and "_qbChartBuild" not in body.group(1), \
            "数据到达路径(_qbStreamFrame/_qbLoad)不得再调 _qbChartBuild —— 渲染只由 beat 驱动"
    rescale_s3 = re.search(r"_qbChartRescale\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert rescale_s3 and "_qbCatchArm" not in rescale_s3.group(1), \
        "rescale 不得重挂 catchArm 自发起拍柄(拆步追平交下一拍 beat)"
    # —— 本轮 r1 修复钉(F1/F2) ——
    assert "_qbCatchArm" not in js and "catchT" not in js, \
        "F1: catchArm 自发起拍柄(含 catchT 定时器记账)必须整函数删除, 拆步追平只由 beat 重裁决"
    theme_s3 = re.search(r"this\._qbOnThemeChange = \(\) => \{\n(.*?)\n        \};", js, re.S)
    assert theme_s3 and "this._qbChartBuild(s)" in theme_s3.group(1) \
        and "stT.renderSeq = snapT.seq" in theme_s3.group(1), \
        "F2: 换肤 destroy 清 seq 后直建必须回填当前快照 seq, 否则下一拍同 seq 重复渲染"

    node = shutil.which("node")
    if node:
        proc = subprocess.run(
            [node, "-e", _NODE_STDIN_WRAPPER, poll_path, store_path, js_path],
            input=_NODE_QB_STREAM_PROBE,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.returncode == 0, f"SSE 主路径 node 电池跑挂: {proc.stderr.strip()}"
        report = json.loads(proc.stdout.strip().splitlines()[-1])
        assert report["failed"] == [], \
            f"SSE 主路径电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"
