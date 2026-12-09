"""test_webui_static_dom_panel_traffic_beat_gate 测试计划: webui 前端静态守阵: 详情面板 / 弹窗 / 浮层

S3 批 INV-2 拍门与拆步追平行为级不变量电池(plan 26-11-26-2333 §01 INV-2 / §03 F4 / §04 S3 行 /
§07 风险表「拆步追平期间新数据到达」「恰 2 格时延」「隐藏期积压 >4 回场 rewin」三行; D4 拍板口径)。
验收判据: 任意场景下单拍视口位移 <= 1 格或 rewin; 单拍新增线段 <= 1 或 rewin; 无回跳;
「恰 2 格拆两拍」断言在阵; 隐藏期积压 > 4 格回场 rewin 诚实瞬时落地保留。

## 测试计划(每个测试函数一条)
- test_frontend_qb_beat_gate_battery: INV-2 拍门 14 确定性场景行为电池(node 调度器真跑: 真 mixin
  方法 + 提交语义忠实 vendor 的桩 uPlot + 假 rAF 时钟 + 手动触发定时器桩, 同节拍内核 S 电池范式;
  红绿双验(86 检查点, 修后实测口径; F5 点修束批 26-11-29 增 G13/G14 两场景 17 检查点 -> 103, 评审 r1-F1 再增 1 -> 104): 基线 7f909a18(拆步缺失面)红 44/86 —— G2×7+G3×6+G6×4+
  G7×5 = 22(拆步缺失主面: 旧形态单拍滑全积压/恰 2 格单拍滑两段, 每拍位移判据与拆两拍判据双红)
  + G9×5+G10a×5+G10b×5+G11×3+G12×4 = 22(拆步机件缺失时守阵场景连带); 基线 55d8bb07(B3
  首轮, 守卫缺失面)红 11/86 —— G9×3+G10a×3+G10b×2+G11×3, 全部落在守卫/重挂面(G12 钉面绿:
  无守卫形态下尾相位起拍本就照常); 修后(本轮)86/86 全过 0 红(F5 批修后 103/103, r1-F1 修后 104/104)。变异红 M-B(阈值回退 2 格)/
  M-C(拆步摘除)/M-D(自触发摘除)/M-E(换档 rewin 摘除)/M-F(全量 rewin) 见批次台账; G12 的
  钉面变异红见其场景节注) ——
  G1 稳态单帧(收敛锚 +1 格: cells=1 正常起拍不拆步/零自发起拍柄/视口连续零回跳/单拍位移恰
    1 格/新增线段恰 1) +
  G2 恰停 2 拍(+2 格: 「恰 2 格拆两拍」判据钉面 —— 拍 1 目标钳一格(记账滞后于尾)+ 下一拍 beat,
    拍 2 放行剩余一格; 两拍各滑一段视口连续; 尾值收敛只在拍 1(离屏), 拍 2 揭晓零改写) +
  G3 积压 3 格(三拍各一格连续播: 钳/钳/正常; 追平完成视口落尾 + setData 恰三笔) +
  G4 积压 5 格(cells=5 > 4 -> rewin 瞬时落地: 判定帧单笔 x+y 落目标锚视口/无滑动帧/零自发起拍柄
    零挂/shown 直落真值) +
  G5 隐藏 30s 回场(delta=20 格, S0b 实测口径: 隐藏期积压 > 4 格回场 rewin 诚实瞬时落地保留,
    与现状一致不劣化; 判定帧瞬时落尾 + 零自发起拍柄) +
  G6 断档帧+对账 GET 同拍(拆步拍 1 在途被 GET 同拍判定帧打断: 积压从在途显示位重算仍拆步
    (钳一格)+ 零自发起拍柄(count 恒 0)+ 视口落打断位零回跳 + 下一拍 beat 放行追平到 GET 尾) +
  G7 重连积压连发(连发积压 3 格拆步追平期间新数据继续到达: 每拍判定帧重算剩余格数, 追平目标
    动态延展(记账目标 1240 落后于新尾 1270 继续拆步), 4 拍各一格滑到新尾; 对账 GET 既有打断
    续滑路径照走 —— G6 同面) +
  G8 stride 翻动(meta.interval_s 组距标称 30->60 = stride 翻 k: 名义变化 rewin 优先于拆步
    (2 格积压也 rewin)/step 记账换档/瞬时落地/零自发起拍柄) +
  G9 预览×拆步追平抢占(r1#1 major 探针场景转正: 空窗预览 old=null 零自发起拍柄 -> 下一拍 beat 到来撞在途预览,
    守卫跳过本拍, 等预览还原真值后由后续 beat 追平; 判据 = 显示列终值 == 真值 40/80, 假值不进
    setData —— 修复前假值经收敛帧提交进显示列) +
  G10 收口无自发起拍柄(r1#2 两路: G10a 预览接管次区相位收口后由下一拍 beat 重裁决 + beat 遇在途预览跳过;
    G10b rescale 收口后不再自发起拍(S3 单一拍源), 追平由下一拍 beat 驱动) +
  G11 未收敛 L1 遇 beat 跳过(r1#3: 守卫等收敛帧落真值后再由后续 beat 追平, 不拿半程插值当目标;
    判据 = 恢复可见后真值最终展示) +
  G12 尾相位中下一拍 beat 到来直接起拍(r1-F3 守阵缺口: 生产默认 tail:true 下静置追平到期时前拍必已
    收敛入尾相位, 守卫两态对尾相位不命中 -> 判定帧照常起拍(beats+1 不推迟)+ 视口连续零回跳
    + 追平收口零自发起拍柄; 钉面变异红与证据见场景节注) +
  G13 F5-2 纵轴过渡帧序(plan 26-11-26-2333 §03 F5-2, S1-3 双跳根除面: y 重定不与值改写同拍
    抢跑 —— L1 收敛在途拍钉档保持上拍显示档 st.yMax 记账, 新档随收敛帧落真值同帧落地, 与
    「纯数值收敛帧先钉 y」既有口径合流; 判据 = 本拍 y 钉序列 [42..42, 84] —— 判定帧/收敛期
    恒上拍档, 收敛帧恰落真值档; 记账 st.yMax 收敛帧换档; 红绿双验: 现行代码红 4 项见场景节注) +
  G14 F5-3 GET 换列重基(plan §03 F5-3, S4-1: 换列尾点对齐断言 —— 换列后末段端点无一帧错位;
    评审 r1-F1 增「记账缝」检查点): GET 落袋标记 swap 置位(_qbStreamOnLoad)后首判定帧 L1 prev
    取新列尾同 t 点(尾位真值自身)重基 —— 旧 shown 不跨换列写进新列尾(尾点即真值,
    needsTail=false), 记账消费即清; r1-F1: 重基拍 = 真值即落拍(钉真值档起滑), 收敛前来一判定帧
    (重连回放连发/同 flush 双 build 纯同步可达)记账必须已同帧换账 —— 保持档不回陈旧档(S1-3
    双跳不在换列缝复活; 下一拍 L1 照常对照段); 红绿双验: 现行代码(prev=旧 shown + 主路记账
    不同步)红 4 项(判定帧对齐/轨重基形态/记账缝/记账清)见场景节注) +
  全场景共用不变量面(每场景收口三断言): 每拍视口位移 <= 1 格或 rewin / 每拍新增线段 <= 1 或
  rewin(线段 = 进入视口点数, 列点距恒组距下由位移判据承载)/视口 max 提交序列单调不减(无回跳)。
  场景开头 beats.length = 0 并排 timerMap.clear() —— 前序场景泄漏的定时器不得串入本场景(r2#2;
  变异跑下的桩状态假红按每场景独立计时判读, 不作级联解释)。
  G15 静默拍追平链(评审 r2-F3/F5): fireTimer 由「直调 _qbBeatStart」改为真 _qbChartBeat
  (桩 store 快照/seq 恒定), 场景 G2/G3/G6/G7/G9-G12 全走真路径不弱化; G15 钉 2~4 格突发
  积压首拍只消化一格后, seq 不变的静默 beat 逐拍续判追平(3 格 -> 3 判定帧), 收口后同 seq
  零判定帧零渲染。F3 修复前本场景 6 项红。S4 追加 G16 回场首拍: 2 格积压一次 rewin 到尾 +
  标记消费即清 + 后续静默拍零判定帧(可见期拆步多拍路径保留, 回场不再走)。无 node 静默跳过
  (同 _NODE_QB_TRAFFIC_PROBE 口径)。
- test_r4_visible_beat_old_paths_forbidden: 结构护栏(非通过证明) —— 八条旧路径签名禁止清单(含 S6);
  严格 xfail 预置(S3–S7 未删时红), 路径删除后 XPASS 强制翻正 marker, 之后旧路径回来即红。
"""
import json

import os

import re

import shutil

import subprocess

import pytest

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
const timerCount = () => timerMap.size;   // S3: 生产不再挂自发起拍柄, 恒 0
// S3 单一拍源: 原 catchArm/setTimeout 自发起拍柄已删除 —— fireTimer = 真实 _qbChartBeat
// 的「下一拍 beat」仿真(不再直调 _qbBeatStart)。桩 store 快照/seq 记账: 场景首拍直接调
// _qbBeatStart(无 _qbChartBuild 记账), 故桩 renderSeq === snap.seq 恒为静默拍; 残余积压
// 追平由 _qbChartBeat 的 F3 判据走 _qbBeatStart 续判, 钉住 beat→judge→追平链。
const fireTimer = () => {
  const u = self._qbCharts.global;
  if (!u || !u._qbBeat) return false;
  const xs = u.data && u.data[0] || [];
  const points = xs.map((t, i) => ({ t: t, up: (u.data[1] || [])[i], dl: (u.data[2] || [])[i] }));
  const seq = 7;   // 桩快照 seq 恒定: 无新提交(静默拍), 只验残余积压追平
  self._qbStreams = { global: {
    store: { getSnapshot: () => ({ seq: seq, points: points, yMax: snapYMax() }),
      commit: () => ({ seq: seq, points: points, yMax: snapYMax() }),
      updateConfig: () => ({ seq: seq, points: points, yMax: snapYMax() }) },
    renderSeq: seq,
  } };
  return self._qbChartBeat("global");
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
    valToPos(v, k) {   // 线性映射桩(次区光点相位帧消费 —— 位置量化面, 断言不读像素)
      return k === "x"
        ? ((v - this.scales.x.min) / Math.max(1e-9, this.scales.x.max - this.scales.x.min))
          * this.bbox.width
        : this.bbox.height * (1 - v / Math.max(1e-9, this.scales.y.max));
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
// S2d桩: 场景直调 _qbBeatStart 不经 _qbChartBuild, 补 store 快照 yMax(口径同生产全列扫描)
function snapYMax() {
  const u = self._qbCharts.global;
  let dmax = 0;
  if (u) for (const col of [u.data[1], u.data[2]]) for (const v of col)
    if (v != null && v > dmax) dmax = v;
  return dmax > 0 ? dmax * 1.05 : 1;
}
self._qbStreams = { global: {
  store: { getSnapshot: () => ({ seq: 7, points: [], yMax: snapYMax() }),
    commit: () => ({ seq: 7, points: [], yMax: snapYMax() }),
    updateConfig: () => ({ seq: 7, points: [], yMax: snapYMax() }) },
  renderSeq: 7,
} };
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

// —— G1 稳态单帧: 收敛锚 +1 格(cells=1 正常起拍, 不拆步零自发起拍柄) ——
{
  beats.length = 0; timerMap.clear();   // 场景隔离: 前序场景泄漏的定时器不得串入本场景(r2#2)

  const col = mkCol(1030, 6, 30, 60);          // [1030..1180], 旧尾 1180
  col[0].push(1210); col[1].push(40); col[2].push(80);   // 新帧: 尾 +1 格 = 1210, 值变化
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1180, STEP, SPAN, 30, 60);   // 收敛锚 = 旧尾 1180
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("G1 稳态单帧: cells=1 正常起拍(目标锚 = 新尾 1210, 记账落尾)+ 零自发起拍柄 + 视口落"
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
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(0, 40); col[2].push(0, 80);   // 恰停两拍合并帧: +2 格
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);   // 收敛锚 1150, 尾 1210 -> 积压 60 = 2 格
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("G2 恰 2 格拆两拍(拍 1): 目标钳一格(anchorTo = 1180, 记账滞后于尾)+ 零自发起拍柄 + 视口"
    + "落滑动起点 [1030,1150]",
    u._qbBeat.anim !== null && u._qbBeat.anim.anchorTo === 1180
    && u._qbBeat.anim.anchorFrom === 1150 && u._qbBeat.anchor === 1180
    && timerCount() === 0 && u.setScaleLog[0][1] === 1030 && u.setScaleLog[0][2] === 1150);
  drain();
  ok("G2 拍 1 收敛: 视口停半程 [1060,1180] + 尾值 40/80 已在离屏收敛(拍 2 揭晓零改写)",
    u._qbBeat.anim === null && u.scales.x.min === 1060 && u.scales.x.max === 1180
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  fireTimer();   // 下一拍 beat(生产序: 拍 1 已收敛)
  ok("G2 恰 2 格拆两拍(拍 2): 下一拍 beat 起拍剩余一格(目标 = 尾 1210)+ 视口落上一收敛视口"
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
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210, 1240); col[1].push(0, 0, 40); col[2].push(0, 0, 80);
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);   // 积压 90 = 3 格
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("G3 拍 1: 目标钳一格(1180)+ 零自发起拍柄", u._qbBeat.anim !== null
    && u._qbBeat.anim.anchorTo === 1180 && u._qbBeat.anchor === 1180 && timerCount() === 0);
  drain(); fireTimer();   // 拍 1 已收敛, 下一拍 beat D2(生产序: beat 到来时滑动已收敛)
  ok("G3 拍 2: 下一拍 beat 判定帧重算剩余格数(2 格)仍钳一格(1210)+ 零自发起拍柄(count 恒 0)",
    u._qbBeat.anim !== null && u._qbBeat.anim.anchorTo === 1210 && u._qbBeat.anchor === 1210
    && timerCount() === 0);
  drain(); fireTimer(); drain();
  ok("G3 拍 3(追平): 剩余 1 格正常起拍到尾 + 视口 [1120,1240] + setData 恰三笔 + 零自发起拍柄",
    u._qbBeat.anim === null && u.scales.x.min === 1120 && u.scales.x.max === 1240
    && u.setDataCount === 3 && u._qbBeat.anchor === 1240 && timerCount() === 0);
  ok("G3 判据: 三拍各滑一段(判定帧数 3, 位移各 1 格)", beats.length === 3
    && beats.every((b) => close_(b.to - b.from, STEP)));
  invAll(u, STEP, [], "G3");
}
// —— G4 积压 5 格(cells=5 > 4): rewin 瞬时落地 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  for (let i = 0; i < 5; i++) { col[0].push(1180 + i * STEP); col[1].push(0); col[2].push(0); }
  col[1][9] = 40; col[2][9] = 80;   // 尾 1300(积压 150 = 5 格), 值变化
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("G4 积压 5 格 rewin: 判定帧单笔 x+y 瞬时落目标锚视口 [1180,1300] + 无滑动帧 + 零自发起拍柄"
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
  beats.length = 0; timerMap.clear();
  const n = 26;
  const col = mkCol(1150 - (n - 1) * STEP, n, 30, 60);   // 旧尾 1150
  for (let i = 0; i < 20; i++) { col[0].push(1180 + i * STEP); col[1].push(0); col[2].push(0); }
  col[1][n + 19] = 40; col[2][n + 19] = 80;   // 尾 1750(积压 600 = 20 格)
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("G5 隐藏 30s 回场(20 格)rewin: 瞬时落尾锚视口 [1630,1750] + 无滑动帧 + 零自发起拍柄"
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
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(30, 30); col[2].push(60, 60);   // 断档合并帧: +2 格, 值恒
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // D1: 断档帧判定 -> 拆步拍 1(目标 1180)
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }   // 拍 1 在途(clock 150)
  const hold6 = _qbAnimAnchorAt(u._qbBeat.anim);
  ok("G6 前置: 拆步拍 1 在途(目标钳一格 1180 + 零自发起拍柄)", close_(u._qbBeat.anim.anchorTo, 1180)
    && timerCount() === 0 && hold6 > 1150 && hold6 < 1180);
  // 对账 GET 同拍落袋: 整列替换(尾 1210 同值 —— GET cut + 尾缓冲归并后同形), 判定帧打断在途
  u.data = [col[0].slice(), col[1].slice(), col[2].slice()];
  self._qbBeatStart("global", u);   // D2: GET 同拍判定帧
  const xw6 = u.setScaleLog[u.setScaleLog.length - 2];
  ok("G6 GET 同拍打断: 视口落打断位(零回跳)+ 积压从在途显示位重算仍拆步(目标 = hold+30)"
    + "+ 零自发起拍柄(count 恒 0)",
    rafMap.size === 1 && !!xw6 && xw6[0] === "x"
    && Math.abs(xw6[1] - (hold6 - SPAN)) < 1e-9 && Math.abs(xw6[2] - hold6) < 1e-9
    && close_(u._qbBeat.anim.anchorTo, hold6 + 30) && close_(u._qbBeat.anchor, hold6 + 30)
    && timerCount() === 0);
  drain();
  fireTimer();   // 下一拍 beat: 追平剩余到 GET 尾
  drain();
  ok("G6 拆步追平完成: 视口 [1090,1210](GET 尾)+ 锚记账落尾 + 零自发起拍柄 + 无回跳",
    u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u._qbBeat.anchor === 1210 && timerCount() === 0);
  invAll(u, STEP, [], "G6");
}
// —— G7 重连积压连发: 拆步追平期间新数据继续到达(目标动态延展) ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210, 1240); col[1].push(30, 30, 30); col[2].push(60, 60, 60);   // 连发积压 3 格, 值恒
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // D1: 积压 3 格 -> 拆步拍 1(1180)
  drain(); fireTimer(); drain();    // D2: 剩余 2 格 -> 拆步拍 2(1210)
  ok("G7 前置: 拍 2 收敛于 1210(旧尾)", u._qbBeat.anim === null && u._qbBeat.anchor === 1210
    && timerCount() === 0);
  // 追平期间新数据继续到达(重连后帧流恢复): 尾 1270(+1 格) -> 帧触发判定帧 D3
  col[0].push(1270); col[1].push(30); col[2].push(60);
  u.data = [col[0], col[1], col[2]];
  self._qbBeatStart("global", u);   // D3: 重算剩余格数(2 格) -> 仍拆步
  ok("G7 目标动态延展: 追平中新到达在判定帧重算剩余格数(1270-1210=2 格 -> 拆步目标 1240"
    + " = 旧尾, 记账落后新尾继续追平)+ 下一拍 beat 重裁决",
    u._qbBeat.anim !== null && u._qbBeat.anim.anchorTo === 1240 && u._qbBeat.anchor === 1240
    && timerCount() === 0);
  drain(); fireTimer(); drain();    // D4: 剩余 1 格 -> 正常起拍到新尾
  ok("G7 追平到延展后新尾: 视口 [1150,1270] + 零自发起拍柄 + 4 拍各一格",
    u._qbBeat.anim === null && u.scales.x.min === 1150 && u.scales.x.max === 1270
    && u._qbBeat.anchor === 1270 && timerCount() === 0 && beats.length === 4
    && beats.every((b) => close_(b.to - b.from, STEP)));
  invAll(u, STEP, [], "G7");
}
// —— G8 stride 翻动(meta.interval_s 组距标称 30->60): 名义变化 rewin 优先于拆步 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(0, 40); col[2].push(0, 80);   // 尾 1210(旧口径 2 格)
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self.qbHistData = { meta: { interval_s: 60, span_s: SPAN } };   // stride 翻 k: 组距 30 -> 60
  self._qbBeatStart("global", u);
  ok("G8 stride 翻动: 名义变化 rewin 优先于拆步(2 格积压也瞬时落地)+ step 记账换档 60"
    + "+ 瞬时落新尾锚视口 [1090,1210] + 零自发起拍柄",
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
// —— G9 预览×拆步追平抢占(评审 r1#1 major 探针场景转正): 拆步拍收敛后的 anim 空窗点「预览
//          一拍」(old=null 不走取消分支、零自发起拍柄), 下一拍 beat 到来撞在途预览 —— 修复前起拍取消预览但
//          跳过 _qbPreviewRestore, 追平拍以显示尾假值为轨目标(prev==target 收敛死掉), 收敛
//          帧 setData 提交假值(评审探针实测: 真值 40/80 被替换为 34.02/81.69)。守卫语义:
//          定时器回调是全文件唯一没有先行真值 setData 的 _qbBeatStart 入口 —— §05.4 第 4
//          条「真值抢占 = 新真值已落袋」前提在此不成立, fire 时遇在途预览推迟起拍下一拍 beat,
//          等预览自身收口还原真值后再追平。判据: 显示列终值 == 真值, 假值不进 setData。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(0, 40); col[2].push(0, 80);
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // 拆步拍 1(目标钳一格 1180), 零自发起拍柄
  drain();                          // 拍 1 收敛 -> anim 空窗(CFG_ON 无 tail: 不入次区相位)
  ok("G9 前置: 拆步拍 1 收敛入空窗 + 零自发起拍柄(积压 1 格待追平)+ 显示列真值 40/80",
    u._qbBeat.anim === null && u._qbBeat.anchor === 1180 && timerCount() === 0
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  const cfgSaved9 = global.window.AQB_FX_CFG;
  global.window.AQB_FX_CFG = Object.assign({}, CFG_ON, { particles: 0.5 });
  self._qbPreviewBeat("global");    // 空窗点预览一拍: old=null 不走取消分支, 零自发起拍柄(r1#1 前提)
  ok("G9 预览起拍: old=null 零自发起拍柄(评审 r1#1 触发前提)+ 预览令牌在途",
    u._qbBeat.anim !== null && u._qbBeat.anim.preview !== undefined
    && self.fxPreviewing === true && timerCount() === 0);
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }   // 预览插值中: 假值已上显示列
  ok("G9 预览假值上屏(触发前提): 显示尾偏离真值", u.data[1][6] !== 40 && u.data[2][6] !== 80);
  fireTimer();                      // 下一拍 beat 到来撞在途预览: 前置守卫推迟起拍下一拍 beat(修复点)
  ok("G9 守卫: 下一拍 beat 到来遇在途预览推迟(预览不被取消、无判定帧起拍、下一拍 beat 重裁决)",
    u._qbBeat.anim !== null && u._qbBeat.anim.preview !== undefined
    && self.fxPreviewing === true && timerCount() === 0 && beats.length === 1);
  drain();                          // 预览播完: 末帧还原真值显示面
  ok("G9 预览收口还原: 真值 40/80 回显示列(假值不落任何真值面 —— §05.4 第 5 条)",
    u._qbBeat.anim === null && self.fxPreviewing === false
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  global.window.AQB_FX_CFG = cfgSaved9;
  fireTimer();                      // 下一拍 beat: 追平拍以真值为轨起拍
  drain();
  ok("G9 收口: 追平拍提交真值 40/80(显示列终值 == 真值, 假值 34/81 不出现)+ 视口 [1090,1210]"
    + "+ 锚落尾 + 零自发起拍柄", u._qbBeat.anim === null && u.data[1][6] === 40 && u.data[2][6] === 80
    && u.scales.x.min === 1090 && u.scales.x.max === 1210 && u._qbBeat.anchor === 1210
    && timerCount() === 0);
  invAll(u, STEP, [], "G9");
}
// —— G10 收口无自发起拍柄(评审 r1#2): 预览接管次区相位 / rescale 两路经 _qbBeatCancel 清拆步
//          零自发起拍柄, 而这两路没有新真值 setData 不会立刻有判定帧重挂 —— 积压仍在时追平停
//          摆至下一笔数据(≤1 采样周期)。守卫面: 下一拍 beat 重裁决单点(_qbCatchArm)按积压重挂, 到期
//          遇在途预览由回调前置守卫推迟(G9 同面)。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(0, 40); col[2].push(0, 80);
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  const cfgSaved10 = global.window.AQB_FX_CFG;
  global.window.AQB_FX_CFG = Object.assign({}, CFG_ON, { tail: true, particles: 0.5 });
  self._qbBeatStart("global", u);   // 拆步拍 1(目标 1180), 零自发起拍柄
  for (let i = 0; i < 30; i++) { nowMs += 50; pump(); }   // clock 1500: 拍 1 已收敛入次区相位
  ok("G10a 前置: 拍 1 收敛入次区相位(相位中段, 有界泵不抽干)+ 零自发起拍柄", u._qbBeat.anim !== null
    && u._qbBeat.anim.phase === "tail" && timerCount() === 0);
  self._qbPreviewBeat("global");    // 预览接管次区相位: 修复前收口无重挂 -> 追平停摆
  ok("G10a 接管重挂: 预览起拍(接管次区)收口后由下一拍 beat 重裁决",
    u._qbBeat.anim !== null && u._qbBeat.anim.preview !== undefined
    && self.fxPreviewing === true && timerCount() === 0);
  fireTimer();                      // 下一拍 beat遇在途预览: 前置守卫推迟(不起拍不清预览)
  ok("G10a 守卫: 下一拍 beat 到来遇在途预览推迟重挂(预览存活、无判定帧)",
    u._qbBeat.anim !== null && u._qbBeat.anim.preview !== undefined
    && self.fxPreviewing === true && timerCount() === 0 && beats.length === 1);
  drain();                          // 预览播完: 还原真值
  ok("G10a 预览收口还原: 真值 40/80 回显示列", u._qbBeat.anim === null
    && self.fxPreviewing === false && u.data[1][6] === 40 && u.data[2][6] === 80);
  global.window.AQB_FX_CFG = cfgSaved10;
  fireTimer();                      // 追平拍: 剩余 1 格正常起拍(此时无预览、值已收敛)
  drain();
  ok("G10a 收口: 视口 [1090,1210] + 真值提交 + 锚落尾 + 零自发起拍柄",
    u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u._qbBeat.anchor === 1210 && timerCount() === 0
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  invAll(u, STEP, [], "G10a");
}
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(0, 40); col[2].push(0, 80);
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // 拆步拍 1(目标 1180), 零自发起拍柄
  ok("G10b 前置: 拆步拍 1 在途 + 零自发起拍柄", u._qbBeat.anim !== null && timerCount() === 0);
  self._qbChartRescale("global");   // y 重排入口: 终止在途拍落真值 + 收口, 不再重挂自发拍
  ok("G10b rescale 断自发起拍: 在途拍终止落真值 + 积压仍在(尾 1210 领先记账锚 1180)但零自发起拍柄",
    u._qbBeat.anim === null && u.data[1][6] === 40 && u.data[2][6] === 80
    && timerCount() === 0 && beats.length === 1);
  self._qbBeatStart("global", u);   // 下一拍 beat 驱动: 判定帧按最新积压重算(1 格)正常起拍
  drain();
  ok("G10b 收口: beat 驱动追平到尾视口 [1090,1210] + 锚落尾 + 零自发起拍柄 + 真值保持",
    u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u._qbBeat.anchor === 1210 && timerCount() === 0
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  invAll(u, STEP, [], "G10b");
}
// —— G11 未收敛 L1 遇 beat 跳过(评审 r1#3 语义迁入拍源): 起拍会把 L1 半程插值当目标
//          (prev==target 收敛死掉), 真值不展示直到下一笔数据(旧形态在途拍恢复可见后续播,
//          属回归面)。守卫语义: 值收敛未完成 -> _qbChartBeat 跳过本拍, 等收敛帧落真值后
//          由下一拍重裁决, 不拿半程值当目标; 隐藏期 setTimeout 自发起拍路已随 catchArm 删除。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(0, 40); col[2].push(0, 80);
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // 拆步拍 1(目标 1180), 零自发起拍柄
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }   // 拍 1 在途: L1 半程(clock 150)
  ok("G11 前置: 拍 1 L1 半程(显示尾插值中偏离真值)", u._qbBeat.anim !== null
    && u.data[1][6] > 30 && u.data[1][6] < 40);
  global.document.hidden = true;    // 隐藏页: rAF 冻结(时钟不推进), 骨架本不转发 beat
  fireTimer();                      // 竞态 beat 到达撞未收敛 L1: 守卫跳过本拍(等收敛后下一拍重裁决)
  ok("G11 守卫: beat 遇未收敛 L1 跳过本拍(无新判定帧、拍 1 仍在途、目标锚不变)",
    u._qbBeat.anim !== null && u._qbBeat.anim.preview === undefined
    && close_(u._qbBeat.anim.anchorTo, 1180) && timerCount() === 0 && beats.length === 1);
  global.document.hidden = false;
  drain();                          // 恢复可见: 拍 1 从当前显示值接续, 收敛帧落真值
  ok("G11 拍 1 收敛: 真值 40/80 落袋(半程值只作显示接续不作目标)", u._qbBeat.anim === null
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  fireTimer();                      // 下一拍 beat: 追平拍从记账锚续到尾(真值为轨)
  drain();
  ok("G11 收口: 追平拍真值轨(视口 [1090,1210] + 锚落尾 + 真值提交)+ 零自发起拍柄",
    u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u._qbBeat.anchor === 1210 && timerCount() === 0
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  invAll(u, STEP, [], "G11");
}
// —— G12 尾相位中下一拍 beat 照常起拍(评审 r1-F3 守阵缺口): 生产默认 tail:true 下 beat 间隔
//          1000ms > animEnd 600ms, 静置追平 beat 到来时前拍必已收敛入尾相位 —— 「尾相位中判定帧
//          直接起拍(打断次区装饰)」是拆步追平的常规续拍形态; 其余场景 CFG_ON 无 tail、beat 到来
//          时 anim 恒 null, 若守卫收敛判据误伤尾相位或尾相位在途拍被判定帧取消时缺清理, 旧
//          检查点无一可红。前置守卫两态对尾相位均不命中(preview===undefined 且 tracks 已收敛
//          shown==target)-> 照常起拍 + 视口连续零回跳 + 追平收口零自发起拍柄。
//          红绿双验(钉面非缺陷, 现行代码上绿属预期): 变异红 = 前置守卫追加尾相位误伤分支
//          `|| (aC && aC.phase === "tail")`(评审断言的「守卫收敛判据误伤尾相位」形态 —— 尾
//          相位 shown===target 仍被推迟, 追平白等 tailMs 2s)-> 本场景「判定帧照常起拍」与
//          「追平收口」两项红(beats 恒 1 + 零自发起拍柄 timerCount=0, 追平永不落地), 其余 84 项不
//          受牵连; 还原后回绿。实测: 现行代码绿 86/86(钉面)/变异红 2 项(G12 起拍 + G12 收口)
//          /还原绿 86/86。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(0, 40); col[2].push(0, 80);
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  const cfgSaved12 = global.window.AQB_FX_CFG;
  global.window.AQB_FX_CFG = Object.assign({}, CFG_ON, { tail: true, particles: 0.5 });
  self._qbBeatStart("global", u);   // 拆步拍 1(目标 1180), 零自发起拍柄
  for (let i = 0; i < 30; i++) { nowMs += 50; pump(); }   // clock 1500: 拍 1 已收敛入尾相位
  ok("G12 前置: 拍 1 收敛入尾相位(相位中段)+ 零自发起拍柄 + 显示列真值", u._qbBeat.anim !== null
    && u._qbBeat.anim.phase === "tail" && timerCount() === 0
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  fireTimer();                      // 下一拍 beat 到来撞尾相位: 守卫两态不命中 -> 判定帧照常起拍(不推迟)
  ok("G12 尾相位中下一拍 beat 到来照常起拍: 判定帧 +1 不推迟(beats+1, 追平拍打断次区装饰换真拍主区)"
    + "+ 剩余 1 格正常起拍(目标 1210)+ 零自发起拍柄",
    u._qbBeat.anim !== null && u._qbBeat.anim.preview === undefined
    && close_(u._qbBeat.anim.anchorTo, 1210) && beats.length === 2 && timerCount() === 0
    && rafMap.size === 1);
  global.window.AQB_FX_CFG = cfgSaved12;
  drain();                          // 追平拍收敛(尾已关: 收敛后不再入相位)
  ok("G12 收口: 视口 [1090,1210] + 真值提交 + 锚落尾 + 零自发起拍柄",
    u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u._qbBeat.anchor === 1210 && timerCount() === 0
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  invAll(u, STEP, [], "G12");
}
// —— G13 F5-2 纵轴过渡帧序(plan 26-11-26-2333 §03 F5-2, S1-3): y 重定不与值改写同拍抢跑 ——
//          L1 收敛在途的拍钉档保持上拍显示档(st.yMax 记账), 新档随收敛帧落真值同帧落地
//          (_qbBeatConverge 钉真值档 —— 与「纯数值收敛帧先钉 y」既有口径合流: 同一把
//          「先钉 y 再提交」机制, 钉值换真值档); 真值判定帧即落的拍(rewin/零变化/换列重基)
//          钉真值档不推迟。红绿双验: 现行代码(判定帧即钉全列新档 —— S1-3 双跳面)红 4 项
//          (G13 前置记账 / G13 判定帧钉档 / G13 过渡帧序 / G13 收敛帧记账); 修复后绿。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 6, 40, 20);          // [1030..1180], 全列峰 40 -> 档 42
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1180, STEP, SPAN, 30, 20);   // 旧显示尾 30/20 -> 尾值 40 收敛
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);              // 拍 1: 首拍无记账回落真值档 42(钉档 = 现状)
  drain();
  ok("G13 前置: 拍 1 收敛落真值 40 + 显示档 42 记账(st.yMax —— 收敛帧换档记账)",
    u._qbBeat.anim === null && u.data[1][5] === 40 && u.scales.y.max === 42
    && u._qbBeat.yMax === 42);
  ok("G13 拍 1 档序: 首拍钉档序列恒 42(真值档, 无记账回落不劣化)",
    u.setScaleLog.every((e) => e[0] !== "y" || e[2] === 42));
  // 拍 2: 新样本 1210 = 新列峰 80(新档 84)—— 值改写与 L1 收敛同拍: 判定帧钉档必须保持
  // 上拍显示档 42(不与值改写同拍抢跑 —— S1-3 双跳根除面), 新档 84 随收敛帧落真值同帧落地
  col[0].push(1210); col[1].push(80); col[2].push(20);
  u.data = [col[0], col[1], col[2]];
  const yCnt2 = u.setScaleLog.filter((e) => e[0] === "y").length;
  self._qbBeatStart("global", u);
  const ySeq2 = u.setScaleLog.filter((e) => e[0] === "y").map((e) => e[2]).slice(yCnt2);
  ok("G13 判定帧钉档保持上拍显示档: 本拍 y 钉序列起点 = 42(全列新档 84 不在判定帧落)"
    + "+ 尾点摆回显示值 40(L1 收敛在途)",
    ySeq2.length > 0 && ySeq2[0] === 42 && u.data[1][6] === 40
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsTail === true);
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }   // 收敛中段(纯数值收敛帧先钉 y 既有口径)
  const ySeqMid = u.setScaleLog.filter((e) => e[0] === "y").map((e) => e[2]).slice(yCnt2);
  ok("G13 过渡帧序: 收敛期钉档恒 42(先钉 y 再提交, 新档不逐帧漏入)",
    ySeqMid.length > 1 && ySeqMid.every((v) => v === 42));
  drain();
  const ySeqEnd = u.setScaleLog.filter((e) => e[0] === "y").map((e) => e[2]).slice(yCnt2);
  ok("G13 收敛帧落地: 真值 80 + y 重定恰在收敛帧(y 钉序列末位 = 新档 84, 前段恒 42)"
    + "+ 记账换档(st.yMax = 84 —— 下拍保持档以此为准)",
    u._qbBeat.anim === null && u.data[1][6] === 80 && u.scales.y.max === 84
    && ySeqEnd[ySeqEnd.length - 1] === 84 && ySeqEnd.slice(0, -1).every((v) => v === 42)
    && u._qbBeat.yMax === 84);
  invAll(u, STEP, [], "G13");
}
// —— G14 F5-3 GET 换列重基(plan 26-11-26-2333 §03 F5-3, S4-1): GET 落袋重建显示列后, L1
//          prev 不再取旧 shown 跨换列收敛(t=0 把旧显示值写进新列尾 —— 末段端点错位一拍,
//          靠收敛帧纠正), 改取新列尾同 t 点(尾位真值自身)重基 —— 换列拍尾点恒真值对齐,
//          显示列 == fold(getPoints, tail) 不被 L1 拖回旧值(B2 契约); 重基 = 复活直落真值
//          语义(_qbFxTrackNext(null, ...)), 消费即清(单柄), 下一拍 L1 照常。评审 r1-F1 记账
//          缝检查点: 换列重基拍 = 真值即落拍(钉真值档起滑), 收敛前来一判定帧(重连回放连发/
//          同 flush 双 build 纯同步可达)记账必须已同帧换账 —— 否则下拍以陈旧档钉回, S1-3
//          双跳在换列缝复活。红绿双验: 现行代码(prev=旧 shown 跨换列 + 主路记账不同步)红 4 项
//          —— G14 判定帧对齐 / G14 轨重基形态 / G14 记账缝 / G14 记账清; 修复后绿。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 6, 40, 20);          // GET 落袋列: 尾 1180 真值 40/20(整列已按基准重建)
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 20);   // 旧轨 shown 30 = 旧列尾显示值(尾点已被换列替换)
  u._qbBeat.yMax = 21;   // 旧显示档记账(换列前显示面 = dmax 20 形态档)—— 换列重基拍钉真值档
  // 42 后必须同帧换账, 否则收敛前来判定帧即以 21 陈旧档钉回(评审 r1-F1 缝)
  self._qbCharts = { global: u };
  self._qbStreams = { global: { want: true, swap: true,   // GET 落袋标记(_qbStreamOnLoad 置位)
    store: { getSnapshot: () => ({ seq: 7, points: [], yMax: snapYMax() }) } } };
  self._qbBeatStart("global", u);
  ok("G14 判定帧对齐: 换列拍尾点即真值 40(旧显示值 30 不写进新列尾 —— 无一帧错位)"
    + "+ 轨重基(prev==target 直落真值, needsTail=false)+ 视口起滑(尾领先记账锚 1 格)",
    u.data[1][5] === 40 && u._qbBeat.anim !== null && u._qbBeat.anim.needsTail === false
    && u._qbBeat.tracks.up.prev === 40 && u._qbBeat.tracks.up.target === 40
    && u._qbBeat.tracks.up.shown === 40 && u._qbBeat.anchor === 1180);
  ok("G14 轨重基形态: delta 记账归零 + Lv.1 活跃轨下限保持(fx 语义不变)",
    u._qbBeat.tracks.up.delta === 0 && u._qbBeat.tracks.up.level === 1
    && u._qbBeat.tracks.up.live === true);
  // 评审 r1-F1 记账缝: 换列重基拍(真值即落, 钉真值档 42 起滑)收敛前同 flush 再来一判定帧
  //(值变化 -> L1 收敛在途)—— 记账必须已随判定帧换到 42, 本拍保持档 42 不回 21 陈旧档
  col[0].push(1210); col[1].push(80); col[2].push(20);
  u.data = [col[0], col[1], col[2]];
  const yCnt14 = u.setScaleLog.filter((e) => e[0] === "y").length;
  self._qbBeatStart("global", u);
  const ySeq14 = u.setScaleLog.filter((e) => e[0] === "y").map((e) => e[2]).slice(yCnt14);
  ok("G14 记账缝(评审 r1-F1): 重基拍记账同帧换 42(st.yMax)—— 收敛前判定帧保持档 42 不回"
    + "陈旧 21(判定帧 y 钉 = 42 + anim.yMax = 42, 两判定帧间无提交 —— 显示档以钉值序为准)",
    u._qbBeat.yMax === 42 && ySeq14.length > 0 && ySeq14[0] === 42
    && u._qbBeat.anim !== null && u._qbBeat.anim.yMax === 42);
  drain();
  ok("G14 尾点恒真值: 收敛帧后重基拍尾点仍 40(全程无旧值回退帧 —— 对账差值即落即显)",
    u._qbBeat.anim === null && u.data[1][5] === 40);
  ok("G14 记账清: 换列标记消费即清(单柄 —— 不常驻杀收敛)",
    self._qbStreams.global.swap === false);
  // 对照: 无换列标记的普通拍 L1 照常收敛(重基只落在换列拍, 不伤常规滑入收敛)
  col[0].push(1240); col[1].push(60); col[2].push(20);
  u.data = [col[0], col[1], col[2]];
  self._qbBeatStart("global", u);
  ok("G14 对照(下一拍无标记): L1 照常起收敛(尾点摆回显示值 80 -> 收敛 60)",
    u._qbBeat.anim !== null && u._qbBeat.anim.needsTail === true && u.data[1][7] === 80);
  drain();
  ok("G14 对照收口: 真值 60 落袋", u._qbBeat.anim === null && u.data[1][7] === 60);
  invAll(u, STEP, [], "G14");
  self._qbStreams = undefined;   // 场景隔离: 换列标记流状态不串入后续场景
}
// —— G15 静默拍追平链(评审 r2-F3/F5 钉面): 2~4 格突发积压首拍只消化一格, 其后 seq 不变
//     (无新提交)的静默 beat 必须继续逐拍重裁决消化剩余格, 视口追平尾点; F3 修复前
//     `renderSeq===snap.seq` 一律早退 -> 追平停摆, 本场景 6 项红。全程走真 _qbChartBeat,
//     桩 store 的 seq 恒定(静默拍), 钉住 beat→judge→beatStart 链。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210, 1240); col[1].push(0, 0, 40); col[2].push(0, 0, 80); // 3 格积压
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  const silentStore = () => {
    const xs = u.data[0];
    const points = xs.map((t, i) => ({ t: t, up: u.data[1][i], dl: u.data[2][i] }));
    self._qbStreams = { global: {
      store: { getSnapshot: () => ({ seq: 7, points: points }) },
      renderSeq: 7,
    } };
  };
  silentStore();
  ok("G15 静默首拍: seq 同仍发起判定帧(3 格积压钳一格 1180)+ 零 _qbChartBuild(本电池无建图桩"
    + " → setData 0)+ 零自发柄",
    self._qbChartBeat("global") === true && beats.length === 1 && u.setDataCount === 0
    && u._qbBeat.anchor === 1180 && close_(u._qbBeat.anim.anchorTo, 1180) && timerCount() === 0);
  drain();
  silentStore();
  ok("G15 静默拍 2: seq 同、锚仍落后尾 → 继续钳一格到 1210(判定帧 2)",
    self._qbChartBeat("global") === true && beats.length === 2
    && close_(u._qbBeat.anim.anchorTo, 1210) && u._qbBeat.anchor === 1210);
  drain();
  silentStore();
  ok("G15 静默拍 3(追平): 剩余 1 格正常起拍到尾 1240(判定帧恰三笔)",
    self._qbChartBeat("global") === true && beats.length === 3
    && close_(u._qbBeat.anim.anchorTo, 1240) && u._qbBeat.anchor === 1240);
  drain();
  ok("G15 追平收敛: 视口 [1120,1240] + 三判定帧各一次收敛 setData",
    u.scales.x.min === 1120 && u.scales.x.max === 1240 && u.setDataCount === 3);
  ok("G15 收口: 视口落尾 [1120,1240] + 锚记账落尾 + 零自发起拍柄",
    u._qbBeat.anim === null && u.scales.x.min === 1120 && u.scales.x.max === 1240
    && u._qbBeat.anchor === 1240 && timerCount() === 0);
  silentStore();
  ok("G15 追平后静默拍: 尾锚重合零残余 → 零判定帧零渲染(seq 幂等不破坏)",
    self._qbChartBeat("global") === false && beats.length === 3 && u.setDataCount === 3);
  invAll(u, STEP, [], "G15");
  self._qbStreams = undefined;
}
// —— G16 回场首拍(S4/D9): 隐藏期 2 格积压不再拆两拍, 首拍一次 rewin 到最终快照尾;
//     标记消费即清, 后续同 seq 静默拍零判定帧(不许每拍 rewin)。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(0, 40); col[2].push(0, 80);
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  u._qbBeat.resumeRewin = true;   // 隐藏帧两处 hidden 门置位(静态钉在 misc/行为钉在 S4)
  self._qbCharts = { global: u };
  ok("G16 前置: 回场标记在场(2 格积压 —— 旧拆步路径会拆两拍)", u._qbBeat.resumeRewin === true);
  ok("G16 回场首拍: 一次 rewin 到尾 1210(瞬时落 [1090,1210])+ 标记消费即清 + 零自发柄",
    fireTimer() === true && beats.length === 1 && close_(beats[0].to - beats[0].from, 2 * STEP)
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === false
    && u._qbBeat.anchor === 1210 && u._qbBeat.resumeRewin === false
    && u.setScaleLog[0][0] === "x" && u.setScaleLog[0][1] === 1090
    && u.setScaleLog[0][2] === 1210 && timerCount() === 0);
  drain();
  ok("G16 单次收口: 后续同 seq 静默拍零判定帧零渲染(视口保持 [1090,1210])",
    fireTimer() === false && beats.length === 1 && u.setDataCount === 1
    && u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210);
  invAll(u, STEP, [0], "G16");
}
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_frontend_qb_beat_gate_battery():
    """INV-2 拍门 14 确定性场景行为电池(plan 26-11-26-2333 §04 S3 行验收判据)

    红绿双验(实测口径, 86 检查点; F5 批 26-11-29 增 G13/G14 两场景 17 检查点 -> 103, 评审 r1-F1 再增 1 -> 104): 基线 7f909a18(拆步缺失面)跑本电池 -> 红 44/86, 其中
    G2×7+G3×6+G6×4+G7×5 = 22(旧形态单拍滑全积压/恰 2 格单拍滑两段, 每拍位移判据与拆两拍
    判据双红)+ G9/G10/G11 守阵场景连带 18 + G12 连带 4; 基线 55d8bb07(B3 首轮, 守卫缺失面)
    跑本电池 -> 红 11/86(G9×3+G10a×3+G10b×2+G11×3, 全部落在守卫/重挂面 —— 守卫摘除即红的
    钉面; G12 钉面绿 —— 无守卫形态下尾相位起拍本就照常); 绿 = 全部 12 场景 + 共用不变量
    三断言全过 0 红(修后实测 86/86; F5 批修后 103/103, r1-F1 修后 104/104)。变异红跑 -> M-B(rewin 阈值回退 cells>2)/M-C(拆步摘除)/
    M-D(自触发摘除)/M-E(换档 rewin 摘除)/M-F(全量 rewin) 各令对应场景红; G12 的钉面变异红
    (守卫误伤尾相位分支)见其场景节注。G13(F5-2 纵轴过渡)红绿双验: 现行代码(判定帧即钉全列
    新档)红 4 项 —— G13 前置记账(st.yMax 缺)/G13 判定帧钉档(84 != 42)/G13 过渡帧序(收敛期
    混入 84)/G13 收敛帧记账(st.yMax 缺); 修复后绿。G14(F5-3 换列重基)红绿双验: 现行代码
    (prev=旧 shown 跨换列)红 3 项 —— G14 判定帧对齐(旧值 30 写进新列尾 + prev/target/shown
    未重基)/G14 轨重基形态(delta/level 未按直落真值归零)/G14 记账清(swap 不消费); 修复后
    绿。评审 r1-F1(F5-2 记账缝)红绿双验: 现行代码(主路真值即落拍记账不等收敛帧不同步)红 1 项
    —— G14 记账缝(重基拍记账未换 42, 收敛前判定帧 y 钉/anim.yMax 滞留陈旧 21); 修复后绿
    (104/104)。评审 r2-F5: fireTimer 全场景改真 _qbChartBeat(桩 store seq 恒定), 新增 G15
    静默追平钉面 9 项(总 113 项, 修后 113/113 —— r2 前 104 项)。场景面见模块 docstring 测试计划。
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


# S2 结构护栏(plan 26-12-09-0651 §04): 四症状的制造点整条删除, 老行为电池不再当症状已修证明。
# 严格 xfail = 预置「已知未删」; S3–S7 删除后本条 XPASS 会强制翻正 marker, 此后旧路径回来即红。
_OLD_PATH_BAN = {
    "S3 _qbBeatConverge 二次 setData+setScale+尾点摆回": ("qb_traffic_chart.js", "_qbBeatConverge(scope, u) {"),
    "S4 _qbChartBeat 同 seq 静默拍残余追平": ("qb_traffic_chart.js", "this._qbBeatStart(scope, uB);"),
    "S5 resumeRewin 回场打标": ("qb_traffic_chart.js", "resumeRewin"),
    "S6 forceRewin 墙钟抬升特例": ("qb_traffic_chart.js", "const fxLastAt = forceRewin ? Date.now() : (st.fxBeatAt || 0);"),
    "S6 旧快照回退压 level=0 分支": ("qb_traffic_chart.js", "} else if (forceRewin && !fxSnap.events.length) {"),
    "S7 store.subscribe 空接口": ("qb_traffic_store.js", "function subscribe(fn) {"),
    "S7 chart 镜像写 d.points": ("qb_traffic_chart.js", "d.points = snap.points.slice()"),
    "S7 chart 镜像写 st.tail": ("qb_traffic_chart.js", "st.tail = snap.tail.slice()"),
}


@pytest.mark.xfail(strict=True, reason="S3–S7 未删旧路径; 删除后 XPASS 强制翻正为常驻护栏")
def test_r4_visible_beat_old_paths_forbidden():
    """禁止清单只做结构护栏: 旧路径回来即红, 不再以守阵全绿当症状已修。"""
    shared = os.path.join(STATIC_ROOT, "shared")
    live = {}
    for label, (rel, token) in _OLD_PATH_BAN.items():
        text = open(os.path.join(shared, rel), encoding="utf-8").read()
        code = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        code = re.sub(r"//[^\n]*", "", code)
        if token in code:
            live[label] = rel
    assert not live, f"旧路径禁止清单仍在(不得重新引入): {live}"
