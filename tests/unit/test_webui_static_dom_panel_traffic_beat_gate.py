"""test_webui_static_dom_panel_traffic_beat_gate 测试计划: webui 前端静态守阵: 详情面板 / 弹窗 / 浮层

S3 批 INV-2 拍门与拆步追平行为级不变量电池(plan 26-11-26-2333 §01 INV-2 / §03 F4 / §04 S3 行 /
§07 风险表「拆步追平期间新数据到达」「恰 2 格时延」「隐藏期积压 >4 回场 rewin」三行; D4 拍板口径)。
验收判据: 任意场景下单拍视口位移 <= 1 格或 rewin; 单拍新增线段 <= 1 或 rewin; 无回跳;
「恰 2 格拆两拍」断言在阵; 隐藏期积压 > 4 格回场 rewin 诚实瞬时落地保留。

## 测试计划(每个测试函数一条)
- test_frontend_qb_beat_gate_battery: INV-2 拍门 8 确定性场景行为电池(node 调度器真跑: 真 mixin
  方法 + 提交语义忠实 vendor 的桩 uPlot + 假 rAF 时钟 + 手动触发定时器桩, 同节拍内核 S 电池范式;
  红绿双验: 基线 7f909a18 红 G2/G3/G6/G7(拆步缺失面), 新代码变异红 M-B(阈值回退 2 格)/M-C(拆步
  摘除)/M-D(自触发摘除)/M-E(换档 rewin 摘除)/M-F(全量 rewin) 见批次台账) ——
  G1 稳态单帧(收敛锚 +1 格: cells=1 正常起拍不拆步/自触发柄零挂/视口连续零回跳/单拍位移恰
    1 格/新增线段恰 1) +
  G2 恰停 2 拍(+2 格: 「恰 2 格拆两拍」判据钉面 —— 拍 1 目标钳一格(记账滞后于尾)+ 拍末自触发,
    拍 2 放行剩余一格; 两拍各滑一段视口连续; 尾值收敛只在拍 1(离屏), 拍 2 揭晓零改写) +
  G3 积压 3 格(三拍各一格连续播: 钳/钳/正常; 追平完成视口落尾 + setData 恰三笔) +
  G4 积压 5 格(cells=5 > 4 -> rewin 瞬时落地: 判定帧单笔 x+y 落目标锚视口/无滑动帧/自触发柄
    零挂/shown 直落真值) +
  G5 隐藏 30s 回场(delta=20 格, S0b 实测口径: 隐藏期积压 > 4 格回场 rewin 诚实瞬时落地保留,
    与现状一致不劣化; 判定帧瞬时落尾 + 柄零挂) +
  G6 断档帧+对账 GET 同拍(拆步拍 1 在途被 GET 同拍判定帧打断: 积压从在途显示位重算仍拆步
    (钳一格)+ 自触发柄重挂不堆叠(count 恒 1)+ 视口落打断位零回跳 + 自触发放行追平到 GET 尾) +
  G7 重连积压连发(连发积压 3 格拆步追平期间新数据继续到达: 每拍判定帧重算剩余格数, 追平目标
    动态延展(记账目标 1240 落后于新尾 1270 继续拆步), 4 拍各一格滑到新尾; 对账 GET 既有打断
    续滑路径照走 —— G6 同面) +
  G8 stride 翻动(meta.interval_s 组距标称 30->60 = stride 翻 k: 名义变化 rewin 优先于拆步
    (2 格积压也 rewin)/step 记账换档/瞬时落地/自触发柄零挂) +
  全场景共用不变量面(每场景收口三断言): 每拍视口位移 <= 1 格或 rewin / 每拍新增线段 <= 1 或
  rewin(线段 = 进入视口点数, 列点距恒组距下由位移判据承载)/视口 max 提交序列单调不减(无回跳)。
  无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。
"""
import json

import os

import shutil

import subprocess

from webui_helpers import STATIC_ROOT

from webui_dom_panel_support import _NODE_STDIN_WRAPPER

# INV-2 拍门场景行为 node 电池(plan 26-11-26-2333 §04 S3): 真 mixin 方法 + 桩 uPlot 域对象 +
# 假 rAF/performance 时钟 + 手动触发定时器桩, 逐判定帧断言拍门三态裁决与共用不变量。
# 无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。
_NODE_QB_BEAT_GATE_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
const { methods, _qbAnimAnchorAt } = new Function(src
  + "\nreturn { methods: window.AQB_QB_TRAFFIC.methods, _qbAnimAnchorAt: _qbAnimAnchorAt };")();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const close_ = (a, b) => Math.abs(a - b) < 1e-6;
// —— 桩环境(同节拍内核调度器电池): 假 rAF 队列 + 可拨毫秒时钟 + 手动触发定时器队列 ——
let rafId = 0;
const rafMap = new Map();
global.requestAnimationFrame = (cb) => { rafMap.set(++rafId, cb); return rafId; };
global.cancelAnimationFrame = (id) => { rafMap.delete(id); };
let timerId = 0;
const timerMap = new Map();
global.setTimeout = (cb, ms) => { timerMap.set(++timerId, { cb, ms }); return timerId; };
global.clearTimeout = (id) => { timerMap.delete(id); };
const timerCount = () => timerMap.size;
const fireTimer = () => {
  const first = timerMap.entries().next();
  if (first.done) return false;
  const [id, t] = first.value;
  timerMap.delete(id);
  t.cb();
  return true;
};
let nowMs = 0;
Object.defineProperty(global, "performance", { value: { now: () => nowMs }, configurable: true });
global.document = { hidden: false };
function mkU(xs, up, dl) {
  const u = {
    root: { isConnected: true },
    data: [xs, up, dl],
    scales: { x: { min: xs[0], max: xs[xs.length - 1] }, y: { min: 0, max: 1 } },
    bbox: { left: 60, top: 10, width: 800, height: 300 },
    yCap: 0,
    pending: {},
    setScaleLog: [], setDataCount: 0, redrawCount: 0, destroyed: false,
    vpMaxLog: [],   // 视口 max 提交序列(无回跳断言面)
    setScale(k, r) {
      if (k === "x") this.vpMaxLog.push(r.max);
      this.pending[k] = { min: r.min, max: r.max };
      this.setScaleLog.push([k, r.min, r.max]);
    },
    setData(d) {
      this.data = d;
      this.setDataCount++;
      this.pending = { x: { min: d[0][0], max: d[0][d[0].length - 1] } };
      this.commit();
    },
    redraw(l, e) {
      this.redrawCount++;
      if (l !== false) this.pending.x = { min: this.scales.x.min, max: this.scales.x.max };
      this.commit();
    },
    commit() {
      const px = this.pending.x;
      const py = this.pending.y;
      this.pending = {};
      if (!px) {
        if (py) this.scales.y = { min: py.min, max: py.max };
        return;
      }
      const xs2 = this.data[0];
      let lo = 0;
      let hi = xs2.length - 1;
      while (lo < hi && xs2[lo] < px.min) lo++;
      while (hi > lo && xs2[hi] > px.max) hi--;
      if (py) {
        this.scales.y = { min: py.min, max: py.max };
      } else {
        let dmax = 0;
        for (const col of [this.data[1], this.data[2]]) {
          for (let i = lo; i <= hi; i++) {
            const v = col[i];
            if (v != null && v > dmax) dmax = v;
          }
        }
        const top = dmax > 0 ? dmax * 1.05 : 1;
        this.scales.y = { min: 0, max: this.yCap > 0 ? Math.max(this.yCap, top) : top };
      }
      this.scales.x = { min: px.min, max: px.max };
    },
    destroy() { this.destroyed = true; },
  };
  return u;
}
function mkBeat(anchor, step, span, upShown, dlShown) {
  return {
    raf: 0, anim: null, catchT: 0, anchor, step, span,
    tracks: {
      up: { prev: upShown, target: upShown, shown: upShown, delta: 0, level: 0, live: true },
      dl: { prev: dlShown, target: dlShown, shown: dlShown, delta: 0, level: 0, live: true },
    },
  };
}
const self = Object.assign({}, methods, {
  _qbPollMs: () => 3000,  // beat 1000 / shift 600 / converge 600(同节拍内核口径)
  _qbCharts: {},
});
const CFG_ON = { enabled: true, on: true, shiftRatio: 0.6 };
global.window.AQB_FX_CFG = CFG_ON;
const SPAN = 120;
const STEP = 30;
// 每拍判定帧足迹采集: _qbBeatStart 包一层, 记录判定前实际显示锚(在途位优先)与本拍目标锚
const beats = [];
const realBeatStart = self._qbBeatStart;
self._qbBeatStart = function (scope, u) {
  const st0 = u && u._qbBeat;
  const shownA = st0 && st0.anim && st0.anim.needsShift && st0.anim.preview === undefined
    ? _qbAnimAnchorAt(st0.anim)
    : (st0 && st0.anchor > 0 ? st0.anchor : null);
  realBeatStart.call(self, scope, u);
  const st1 = u && u._qbBeat;
  const a = st1 && st1.anim;
  beats.push({ from: shownA, to: a ? a.anchorTo : (st1 ? st1.anchor : shownA),
    shift: !!(a && a.needsShift) });
};
// 共用不变量面(plan §04 S3 验收判据, 每场景收口三断言): 每拍视口位移 <= 1 格或 rewin /
// 每拍新增线段 <= 1 或 rewin(线段 = 进入视口点数)/ 视口 max 提交序列单调不减(无回跳)
const EPS = 1e-6;
const invAll = (u, step, rewinIdx, tag) => {
  const rw = new Set(rewinIdx);
  ok(tag + " | 不变量: 每拍视口位移 <= 1 格或 rewin(" + beats.length + " 判定帧)",
    beats.every((b) => b.from == null || rw.has(beats.indexOf(b))
      || b.to - b.from <= step * (1 + 1e-9) + EPS));
  ok(tag + " | 不变量: 每拍新增线段 <= 1 或 rewin(非 rewin 拍进入视口点数)",
    beats.every((b) => {
      if (b.from == null || rw.has(beats.indexOf(b))) return true;
      const n = u.data[0].filter((t) => t > b.from + EPS && t <= b.to + EPS).length;
      return n <= 1;
    }));
  ok(tag + " | 不变量: 视口 max 提交序列单调不减(无回跳, " + u.vpMaxLog.length + " 笔提交)",
    u.vpMaxLog.every((v, i) => i === 0 || v >= u.vpMaxLog[i - 1] - EPS));
};
const mkCol = (t0, n, upTail, dlTail) => {
  const xs = Array.from({ length: n }, (_, i) => t0 + i * STEP);
  const up = new Array(n).fill(0);
  const dl = new Array(n).fill(0);
  up[n - 1] = upTail;
  dl[n - 1] = dlTail;
  return [xs, up, dl];
};
const pump = () => {
  const fns = [...rafMap.values()];
  rafMap.clear();
  fns.forEach((f) => f());
  const cu = self._qbCharts.global;
  if (cu && cu.commit) cu.commit();
};
const drain = () => { let g = 0; while (rafMap.size && g++ < 400) { nowMs += 50; pump(); } return g; };

// —— G1 稳态单帧: 收敛锚 +1 格(cells=1 正常起拍, 不拆步不挂柄) ——
{
  beats.length = 0;
  const col = mkCol(1030, 6, 30, 60);          // [1030..1180], 旧尾 1180
  col[0].push(1210); col[1].push(40); col[2].push(80);   // 新帧: 尾 +1 格 = 1210, 值变化
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1180, STEP, SPAN, 30, 60);   // 收敛锚 = 旧尾 1180
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("G1 稳态单帧: cells=1 正常起拍(目标锚 = 新尾 1210, 记账落尾)+ 自触发柄零挂 + 视口落"
    + "上一收敛视口 [1060,1180](连续零回跳) + 尾点摆回显示值",
    rafMap.size === 1 && u._qbBeat.anim !== null && u._qbBeat.anim.anchorTo === 1210
    && u._qbBeat.anim.anchorFrom === 1180 && u._qbBeat.anchor === 1210
    && timerCount() === 0 && u.setScaleLog[0][1] === 1060 && u.setScaleLog[0][2] === 1180
    && u.data[1][6] === 30 && u.data[2][6] === 60);
  drain();
  ok("G1 收敛: 显式视口 [1090,1210] + 真值 40/80 写回 + setData 恰一笔",
    u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u.data[1][6] === 40 && u.data[2][6] === 80 && u.setDataCount === 1
    && u._qbBeat.anchor === 1210 && timerCount() === 0);
  invAll(u, STEP, [], "G1");
}
// —— G2 恰停 2 拍(+2 格): 「恰 2 格拆两拍」判据钉面(S3-1 根除) ——
{
  beats.length = 0;
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(0, 40); col[2].push(0, 80);   // 恰停两拍合并帧: +2 格
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);   // 收敛锚 1150, 尾 1210 -> 积压 60 = 2 格
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("G2 恰 2 格拆两拍(拍 1): 目标钳一格(anchorTo = 1180, 记账滞后于尾)+ 拆步柄已挂 + 视口"
    + "落滑动起点 [1030,1150]",
    u._qbBeat.anim !== null && u._qbBeat.anim.anchorTo === 1180
    && u._qbBeat.anim.anchorFrom === 1150 && u._qbBeat.anchor === 1180
    && timerCount() === 1 && u.setScaleLog[0][1] === 1030 && u.setScaleLog[0][2] === 1150);
  drain();
  ok("G2 拍 1 收敛: 视口停半程 [1060,1180] + 尾值 40/80 已在离屏收敛(拍 2 揭晓零改写)",
    u._qbBeat.anim === null && u.scales.x.min === 1060 && u.scales.x.max === 1180
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  fireTimer();   // 拍末自触发(生产序: 拍 1 已收敛)
  ok("G2 恰 2 格拆两拍(拍 2): 自触发起拍剩余一格(目标 = 尾 1210)+ 视口落上一收敛视口"
    + " [1060,1180](与拍 1 终点连续零回跳)+ 不再重挂",
    rafMap.size === 1 && u._qbBeat.anim !== null && u._qbBeat.anim.anchorTo === 1210
    && u._qbBeat.anim.anchorFrom === 1180 && u.setScaleLog[u.setScaleLog.length - 2][1] === 1060
    && u.setScaleLog[u.setScaleLog.length - 2][2] === 1180 && timerCount() === 0);
  drain();
  ok("G2 收口: 两拍各滑一段后视口 [1090,1210] + setData 恰两笔(两判定帧)+ 锚记账落尾",
    u._qbBeat.anim === null && u.setDataCount === 2 && u.scales.x.min === 1090
    && u.scales.x.max === 1210 && u._qbBeat.anchor === 1210);
  ok("G2 判据: 恰 2 格 = 恰两拍(判定帧数 2, 各位移 1 格 —— 不再回退)",
    beats.length === 2 && close_(beats[0].to - beats[0].from, STEP)
    && close_(beats[1].to - beats[1].from, STEP));
  invAll(u, STEP, [], "G2");
}
// —— G3 积压 3 格: 三拍各一格连续播(钳/钳/正常) ——
{
  beats.length = 0;
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210, 1240); col[1].push(0, 0, 40); col[2].push(0, 0, 80);
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);   // 积压 90 = 3 格
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("G3 拍 1: 目标钳一格(1180)+ 柄挂", u._qbBeat.anim !== null
    && u._qbBeat.anim.anchorTo === 1180 && u._qbBeat.anchor === 1180 && timerCount() === 1);
  drain(); fireTimer();   // 拍 1 已收敛, 自触发 D2(生产序: 柄 = beat 时长, 触发时滑动已收敛)
  ok("G3 拍 2: 自触发判定帧重算剩余格数(2 格)仍钳一格(1210)+ 柄重挂不堆叠(count 恒 1)",
    u._qbBeat.anim !== null && u._qbBeat.anim.anchorTo === 1210 && u._qbBeat.anchor === 1210
    && timerCount() === 1);
  drain(); fireTimer(); drain();
  ok("G3 拍 3(追平): 剩余 1 格正常起拍到尾 + 视口 [1120,1240] + setData 恰三笔 + 柄清",
    u._qbBeat.anim === null && u.scales.x.min === 1120 && u.scales.x.max === 1240
    && u.setDataCount === 3 && u._qbBeat.anchor === 1240 && timerCount() === 0);
  ok("G3 判据: 三拍各滑一段(判定帧数 3, 位移各 1 格)", beats.length === 3
    && beats.every((b) => close_(b.to - b.from, STEP)));
  invAll(u, STEP, [], "G3");
}
// —— G4 积压 5 格(cells=5 > 4): rewin 瞬时落地 ——
{
  beats.length = 0;
  const col = mkCol(1030, 5, 30, 60);
  for (let i = 0; i < 5; i++) { col[0].push(1180 + i * STEP); col[1].push(0); col[2].push(0); }
  col[1][9] = 40; col[2][9] = 80;   // 尾 1300(积压 150 = 5 格), 值变化
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("G4 积压 5 格 rewin: 判定帧单笔 x+y 瞬时落目标锚视口 [1180,1300] + 无滑动帧 + 自触发柄"
    + "零挂 + shown 直落真值(诚实瞬时落地)",
    u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1180 && u.setScaleLog[0][2] === 1300
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === false
    && u._qbBeat.anchor === 1300 && timerCount() === 0
    && u._qbBeat.tracks.up.shown === 40 && u._qbBeat.tracks.dl.shown === 80);
  drain();
  ok("G4 rewin 收敛: fx-only 拍收口 + 显式视口保持 [1180,1300]", u._qbBeat.anim === null
    && u.scales.x.min === 1180 && u.scales.x.max === 1300 && u.setDataCount === 1
    && timerCount() === 0);
  ok("G4 判据: 单判定帧(不拆步)", beats.length === 1 && close_(beats[0].to - beats[0].from, 150));
  invAll(u, STEP, [0], "G4");
}
// —— G5 隐藏 30s 回场(delta=20 格, S0b 实测口径): rewin 诚实瞬时落地保留 ——
{
  beats.length = 0;
  const n = 26;
  const col = mkCol(1150 - (n - 1) * STEP, n, 30, 60);   // 旧尾 1150
  for (let i = 0; i < 20; i++) { col[0].push(1180 + i * STEP); col[1].push(0); col[2].push(0); }
  col[1][n + 19] = 40; col[2][n + 19] = 80;   // 尾 1750(积压 600 = 20 格)
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("G5 隐藏 30s 回场(20 格)rewin: 瞬时落尾锚视口 [1630,1750] + 无滑动帧 + 柄零挂"
    + "(与现状一致不劣化 —— 诚实瞬时落地保留)",
    u.setScaleLog.length === 2 && u.setScaleLog[0][1] === 1630 && u.setScaleLog[0][2] === 1750
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === false
    && u._qbBeat.anchor === 1750 && timerCount() === 0);
  drain();
  ok("G5 收敛: 显式视口保持 [1630,1750]", u._qbBeat.anim === null
    && u.scales.x.min === 1630 && u.scales.x.max === 1750 && timerCount() === 0);
  ok("G5 判据: 单判定帧", beats.length === 1 && close_(beats[0].to - beats[0].from, 600));
  invAll(u, STEP, [0], "G5");
}
// —— G6 断档帧+对账 GET 同拍: 拆步拍在途被 GET 同拍判定帧打断(积压从在途位重算) ——
{
  beats.length = 0;
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(30, 30); col[2].push(60, 60);   // 断档合并帧: +2 格, 值恒
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // D1: 断档帧判定 -> 拆步拍 1(目标 1180)
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }   // 拍 1 在途(clock 150)
  const hold6 = _qbAnimAnchorAt(u._qbBeat.anim);
  ok("G6 前置: 拆步拍 1 在途(目标钳一格 1180 + 柄挂)", close_(u._qbBeat.anim.anchorTo, 1180)
    && timerCount() === 1 && hold6 > 1150 && hold6 < 1180);
  // 对账 GET 同拍落袋: 整列替换(尾 1210 同值 —— GET cut + 尾缓冲归并后同形), 判定帧打断在途
  u.data = [col[0].slice(), col[1].slice(), col[2].slice()];
  self._qbBeatStart("global", u);   // D2: GET 同拍判定帧
  const xw6 = u.setScaleLog[u.setScaleLog.length - 2];
  ok("G6 GET 同拍打断: 视口落打断位(零回跳)+ 积压从在途显示位重算仍拆步(目标 = hold+30)"
    + "+ 柄重挂不堆叠(count 恒 1)",
    rafMap.size === 1 && !!xw6 && xw6[0] === "x"
    && Math.abs(xw6[1] - (hold6 - SPAN)) < 1e-9 && Math.abs(xw6[2] - hold6) < 1e-9
    && close_(u._qbBeat.anim.anchorTo, hold6 + 30) && close_(u._qbBeat.anchor, hold6 + 30)
    && timerCount() === 1);
  drain();
  fireTimer();   // 自触发: 追平剩余到 GET 尾
  drain();
  ok("G6 拆步追平完成: 视口 [1090,1210](GET 尾)+ 锚记账落尾 + 柄清 + 无回跳",
    u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u._qbBeat.anchor === 1210 && timerCount() === 0);
  invAll(u, STEP, [], "G6");
}
// —— G7 重连积压连发: 拆步追平期间新数据继续到达(目标动态延展) ——
{
  beats.length = 0;
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210, 1240); col[1].push(30, 30, 30); col[2].push(60, 60, 60);   // 连发积压 3 格, 值恒
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // D1: 积压 3 格 -> 拆步拍 1(1180)
  drain(); fireTimer(); drain();    // D2: 剩余 2 格 -> 拆步拍 2(1210)
  ok("G7 前置: 拍 2 收敛于 1210(旧尾)", u._qbBeat.anim === null && u._qbBeat.anchor === 1210
    && timerCount() === 1);
  // 追平期间新数据继续到达(重连后帧流恢复): 尾 1270(+1 格) -> 帧触发判定帧 D3
  col[0].push(1270); col[1].push(30); col[2].push(60);
  u.data = [col[0], col[1], col[2]];
  self._qbBeatStart("global", u);   // D3: 重算剩余格数(2 格) -> 仍拆步
  ok("G7 目标动态延展: 追平中新到达在判定帧重算剩余格数(1270-1210=2 格 -> 拆步目标 1240"
    + " = 旧尾, 记账落后新尾继续追平)+ 柄重挂",
    u._qbBeat.anim !== null && u._qbBeat.anim.anchorTo === 1240 && u._qbBeat.anchor === 1240
    && timerCount() === 1);
  drain(); fireTimer(); drain();    // D4: 剩余 1 格 -> 正常起拍到新尾
  ok("G7 追平到延展后新尾: 视口 [1150,1270] + 柄清 + 4 拍各一格",
    u._qbBeat.anim === null && u.scales.x.min === 1150 && u.scales.x.max === 1270
    && u._qbBeat.anchor === 1270 && timerCount() === 0 && beats.length === 4
    && beats.every((b) => close_(b.to - b.from, STEP)));
  invAll(u, STEP, [], "G7");
}
// —— G8 stride 翻动(meta.interval_s 组距标称 30->60): 名义变化 rewin 优先于拆步 ——
{
  beats.length = 0;
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(0, 40); col[2].push(0, 80);   // 尾 1210(旧口径 2 格)
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self.qbHistData = { meta: { interval_s: 60, span_s: SPAN } };   // stride 翻 k: 组距 30 -> 60
  self._qbBeatStart("global", u);
  ok("G8 stride 翻动: 名义变化 rewin 优先于拆步(2 格积压也瞬时落地)+ step 记账换档 60"
    + "+ 瞬时落新尾锚视口 [1090,1210] + 柄零挂",
    u.setScaleLog.length === 2 && u.setScaleLog[0][1] === 1090 && u.setScaleLog[0][2] === 1210
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === false
    && u._qbBeat.step === 60 && u._qbBeat.anchor === 1210 && timerCount() === 0
    && u._qbBeat.tracks.up.shown === 40);
  drain();
  ok("G8 rewin 收敛: 显式视口保持 [1090,1210]", u._qbBeat.anim === null
    && u.scales.x.min === 1090 && u.scales.x.max === 1210 && timerCount() === 0);
  self.qbHistData = undefined;
  ok("G8 判据: 单判定帧(换档不拆步)", beats.length === 1
    && close_(beats[0].to - beats[0].from, 60));
  invAll(u, 60, [0], "G8");
}
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_frontend_qb_beat_gate_battery():
    """INV-2 拍门 8 确定性场景行为电池(plan 26-11-26-2333 §04 S3 行验收判据)

    红绿双验(批次台账): 基线 7f909a18(拆步缺失面)跑本电池 -> G2/G3/G6/G7 红(旧形态单拍
    滑全积压/恰 2 格单拍滑两段, 每拍位移判据与拆两拍判据双红); 新代码变异红跑 -> M-B(rewin
    阈值回退 cells>2)/M-C(拆步摘除)/M-D(自触发摘除)/M-E(换档 rewin 摘除)/M-F(全量 rewin)
    各令对应场景红; 绿 = 全部 8 场景 + 共用不变量三断言全过。场景面见模块 docstring 测试计划。
    """
    shared = os.path.join(STATIC_ROOT, "shared")
    node = shutil.which("node")
    if not node:
        return
    proc = subprocess.run(
        [node, "-e", _NODE_STDIN_WRAPPER, os.path.join(shared, "qb_traffic_chart.js")],
        input=_NODE_QB_BEAT_GATE_PROBE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"INV-2 拍门场景电池 node 跑挂: {proc.stderr.strip()}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], \
        f"拍门场景电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"
