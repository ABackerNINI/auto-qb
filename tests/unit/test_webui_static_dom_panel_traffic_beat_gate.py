"""test_webui_static_dom_panel_traffic_beat_gate 测试计划: webui 前端静态守阵: 详情面板 / 弹窗 / 浮层

S3 批 INV-2 拍门与拆步追平行为级不变量电池(plan 26-11-26-2333 §01 INV-2 / §03 F4 / §04 S3 行 /
§07 风险表「拆步追平期间新数据到达」「恰 2 格时延」「隐藏期积压 >4 回场 rewin」三行; D4 拍板口径)。
验收判据: 任意场景下单拍视口位移 <= 1 格或 rewin; 单拍新增线段 <= 1 或 rewin; 无回跳;
「恰 2 格拆两拍」断言在阵; 隐藏期积压 > 4 格回场 rewin 诚实瞬时落地保留。

## 测试计划(每个测试函数一条)
- test_frontend_qb_beat_gate_battery: INV-2 拍门 17 确定性场景行为电池(node 调度器真跑: 真 mixin
  方法 + 提交语义忠实 vendor 的桩 uPlot + 假 rAF 时钟 + 手动触发定时器桩, 同节拍内核 S 电池范式;
  红绿双验(86 检查点, 修后实测口径; F5 点修束批 26-11-29 增 G13/G14 两场景 17 检查点 -> 103, 评审 r1-F1 再增 1 -> 104; 批 B 返工(F3 一次落地)合并逐格追平场景 -> 119; 评审同 seq 静默拍回归 G17 再增 6 -> 125): 基线 7f909a18(拆步缺失面)红 44/86 —— G2×7+G3×6+G6×4+
  G7×5 = 22(拆步缺失主面: 旧形态单拍滑全积压/恰 2 格单拍滑两段, 每拍位移判据与拆两拍判据双红)
  + G9×5+G10a×5+G10b×5+G11×3+G12×4 = 22(拆步机件缺失时守阵场景连带); 基线 55d8bb07(B3
  首轮, 守卫缺失面)红 11/86 —— G9×3+G10a×3+G10b×2+G11×3, 全部落在守卫/重挂面(G12 钉面绿:
  无守卫形态下尾相位起拍本就照常); 修后(本轮)86/86 全过 0 红(F5 批修后 103/103, r1-F1 修后 104/104, 批 B 返工后 119/119, G17 回归后 125/125)。变异红 M-B(阈值回退 2 格)/
  M-C(拆步摘除)/M-D(自触发摘除)/M-E(换档 rewin 摘除)/M-F(全量 rewin) 见批次台账; G12 的
  钉面变异红见其场景节注) ——
  G1 稳态单帧(收敛锚 +1 格: cells=1 正常起拍不拆步/零自发起拍柄/视口连续零回跳/单拍位移恰
    1 格/新增线段恰 1) +
  G2 恰停 2 拍(+2 格: 一次落地钉面 —— 目标直接对齐最新尾 1210(显示锚钳一格滑入)+ 积压同拍归零
    + 视口一次钉 [1090,1210] + setData 恰一笔) +
  G3 积压 3 格(一次落地到最新尾 1240: 视口一次钉 [1120,1240] + setData 恰一笔 —— 不再三拍各一格) +
  G4 积压 5 格(cells=5 -> rewin 数据一次落地: 判定帧单笔 x+y 落目标锚视口/显示锚钳一格滑入
    /零自发起拍柄零挂/shown 经 L1 收敛) +
  G5 隐藏 30s 回场(delta=20 格, S0b 实测口径: 数据一次落尾 + 显示锚钳一格滑入, 零自发起拍柄) +
  G6 断档帧+对账 GET 同拍(一格位移拍在途被 GET 同拍判定帧打断: 积压从在途显示位重算 >=2 格
    -> 一次落地整份快照到 GET 尾 1210 + 零自发起拍柄(count 恒 0)) +
  G7 重连积压连发(首拍 3 格积压一次落地到 1240; 期间新数据继续到达(尾 1270)按新尾裁决 ——
    一格位移滑动落地, 积压不跨拍累积) +
  G8 stride 翻动(meta.interval_s 组距标称 30->60 = stride 翻 k: 名义变化 rewin 优先于拆步
    (2 格积压也 rewin)/step 记账换档/数据一次落地+显示锚钳一格滑入/零自发起拍柄) +
  G9 预览×落地抢占(r1#1 major 探针场景转正; 2026-12-11 节奏修复翻正: 空窗预览 old=null 零自发起拍柄
    -> 下一拍 beat 撞在途预览时先还原真值再同拍起拍; 判据 = 显示列终值 == 真值, 假值不进 setData,
    且 beats+1 不白等一拍) +
  G10 收口无自发起拍柄(r1#2 两路: G10a 预览接管次区相位收口后由下一拍 beat 同拍重裁决(先还原预览);
    G10b rescale 收口后不再自发起拍(S3 单一拍源), 落地由下一拍 beat 驱动) +
  G11 未收敛 L1 遇 beat 抢占(r1#3 场景; 2026-12-11 翻正: 半程 shown 先钉到本拍 target 并关尾段插值门,
    L0 在途锚保留续滑, 同拍起拍; 判据 = 半程值不作 prev/target, 真值最终展示且不丢拍) +
  G12 尾相位中下一拍 beat 到来直接起拍(r1-F3 守阵缺口: 生产默认 tail:true 下续拍 beat 到来时前拍必已
    收敛入尾相位, 守卫两态对尾相位不命中 -> 判定帧照常起拍(beats+1 不推迟)+ 视口连续零回跳
    + 收口零自发起拍柄; 钉面变异红与证据见场景节注) +
  G13 F5-2 纵轴过渡帧序(plan 26-11-26-2333 §03 F5-2, S1-3 双跳根除面: y 重定不与值改写同拍
    抢跑 —— S3 一拍一次钉档: 判定帧从 store 快照一次钉真值档 84, 本拍 y 钉序列全程恒 84,
    收敛帧不再落档; 记账 st.yMax 判定帧即换; 红绿双验: 旧两段式(判定帧显示档 -> 收敛帧真值档)
    红 4 项见场景节注) +
  G13b 偶发 4 曲线根治(26-12-11 评审 major): span 缺席(haveVp=false)判定帧仍钉 y 真值档 42,
    u.scales.y.max === anim.yMax(两把尺根治, I4 一把尺), x 仍交 auto(x/y 解耦); 红绿双验: 修复前
    y 钉档绑在 haveVp 门内 -> 红 2 项, 修复后绿 +
  G14 F5-3 GET 换列重基(plan §03 F5-3, S4-1: 换列尾点对齐断言 —— 换列后末段端点无一帧错位;
    评审 r1-F1 增「记账缝」检查点): GET 落袋标记 swap 置位(_qbStreamOnLoad)后首判定帧 L1 prev
    取新列尾同 t 点(尾位真值自身)重基 —— 旧 shown 不跨换列写进新列尾(尾点即真值,
    needsTail=false), 记账消费即清; r1-F1: 重基拍 = 真值即落拍(钉真值档起滑), 收敛前来一判定帧
    (重连回放连发/同 flush 双 build 纯同步可达)记账必须已同帧换账 —— 保持档不回陈旧档(S1-3
    双跳不在换列缝复活; 下一拍 L1 照常对照段); 红绿双验: 现行代码(prev=旧 shown + 主路记账
    不同步)红 4 项(判定帧对齐/轨重基形态/记账缝/记账清)见场景节注) +
  全场景共用不变量面(每场景收口三断言): 每拍视口位移 <= 1 格或 rewin(>=2 格积压恒走 rewin
  一次落地, 故一格位移约束只对正常拍成立)/每拍新增线段 <= 1 或 rewin(线段 = 进入视口点数, 列点距
  恒组距下由位移判据承载)/视口 max 提交序列单调不减(无回跳)。
  场景开头 beats.length = 0 并排 timerMap.clear() —— 前序场景泄漏的定时器不得串入本场景(r2#2;
  变异跑下的桩状态假红按每场景独立计时判读, 不作级联解释)。
  G15 一次落地链(评审 r2-F3/F5 + 批 B 返工 F3): fireTimer 由「直调 _qbBeatStart」改为真
  _qbChartBeat, 场景 G2/G3/G6/G7/G9-G12 全走真路径不弱化; G15 钉同 seq 静默拍零裁决零渲染
  (不靠静默拍续裁), 新提交(new seq)的 beat 一次落地整份快照到最新尾(3 格积压同拍归零),
  收口后同 seq 零判定帧零渲染。F3 修复前本场景 6 项红。S4 追加 G16 回场首拍: 2 格积压一次
  rewin 到尾 + 后续静默拍零判定帧; S6 起回场由 hiddenPhase 翻转直接驱动一次落地(无打标消费)。
  G17 同 seq 静默拍不碰在途态(评审 r1-F1/F2 回归): 预览在途不还原不取消、L1 半程不钉 target
  且 needsTail 保持, beats/setData 零增; 只有新 seq 才收口抢占。
  无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。
- test_r4_visible_beat_get_recovery_landing: F1/F2 恢复性一次性落地(非拍源) —— 降级 GET 落袋骨架
  只 _qbLoad 不转发拍(旧 relay 回潮即红), 落袋成功后只经 _qbRecoverLand 单点补拍; 条件 = 活图
  缺席 或 单调活戳距上一条服务端 beat/ver > 固定 6s 窗(不跟随采样间隔); 隐藏期只写 store 不打拍。
  静态钉 + node 十三态行为电池(四态各恰一次/零次 + 墙钟回跳零转发 + 补拍后同窗不重复 + 隐藏期零打拍 + nextTick 延后各分支)。
- test_r4_visible_beat_old_paths_forbidden: 结构护栏(非通过证明) —— 八条旧路径签名禁止清单;
  S3(收敛帧二次落地)/S4(同 seq 残余追平)/S5(resumeRewin)/S6(forceRewin 墙钟特例 + 旧快照
  回退压 level=0)/S7(store.subscribe 死接口与 d.points/st.tail 镜像写)全数已删并翻正常驻断言,
  旧路径回来即红。
- test_r4_visible_beat_pending_paths_xfail: S7 已删、八条禁止项全进常驻护栏、无遗留 xfail 预置
  (函数名保留历史; 实际断言 set(_OLD_PATH_BAN)==_DELETED_PATHS, 无 xfail marker)。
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
// S4 单一拍源: 同 seq 静默拍零渲染零裁决 —— fireTimer = 「下一笔新提交(new seq)的 beat」
// 仿真: 桩无建图宿主, 用 _qbChartBuild 桩走真 _qbChartBeat 全链(前置守卫 -> build ->
// _qbBeatStart), 每拍 seq 递增避开同 seq 早退; 快路 setData 由 _qbBeatStart wrapper 模拟。
// 拆步追平只由新提交的 beat 驱动, 不再靠静默拍残余重裁决; 同 seq 静默拍零裁决由 G15/G16
// 直接调真 _qbChartBeat 钉面。
const setBeatTruth = (col) => {
  self._beatTruth = [col[0].slice(), col[1].slice(), col[2].slice()];
};
const fireTimer = () => {
  const u = self._qbCharts.global;
  if (!u || !u._qbBeat) return false;
  const seq = (self._qbStreams && self._qbStreams.global && self._qbStreams.global.renderSeq) || 7;
  self._qbChartBuild = (scope) => {
    self._qbBeatStart(scope, u);
    return true;
  };
  // 生产 store 快照独立于显示面: _qbChartBeat 先取快照判 seq, 再按需要还原预览/L1。
  // 测试桩用 _beatTruth 显式给落袋真值(预览/插值在途时不能读 u.data 假值/半程值)。
  const snapF = () => {
    const src = self._beatTruth || [u.data[0], u.data[1], u.data[2]];
    const xs = src[0] || [];
    const points = xs.map((t, i) => ({ t: t, up: (src[1] || [])[i], dl: (src[2] || [])[i] }));
    return { seq: seq + 1, points: points, yMax: snapYMax() };
  };
  self._qbStreams = { global: {
    store: { getSnapshot: snapF, commit: snapF, updateConfig: snapF },
    renderSeq: seq,
  } };
  const fired = self._qbChartBeat("global");
  self._beatTruth = null;
  return fired;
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
      // F1: 与真 uPlot 一致 —— scales.x 只在判定帧 setScale 落一次(钉最终锚 anchorTo), 动画帧
      // 的 L0 滑移是绘制层画布变换(_qbDrawBegin), 不写 scales。桩不再把 dispAnchor 折进 scales,
      // 否则「收敛后视口回跳到滑动起点」的缝被桩掩盖(setScaleLog/vpMaxLog 只记真实提交)。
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
  // S3 快路模拟: 生产判定帧前 setData 一次落袋真值(data/scales 一拍一次), 桩无建图宿主
  // 故在此补齐 —— setDataCount 计数 = 判定帧数(收敛帧不再二次 setData)。
  if (u && typeof u.setData === "function") u.setData([u.data[0], u.data[1], u.data[2]]);
  realBeatStart.call(self, scope, u);
  // 真 uPlot 的 setScale 即提交; 桩只攒 pending, 这里 flush 让判定帧显式视口/钉档即时生效
  // (旧形态靠收敛帧 setData+redraw(false,true)顺带提交, 二次落地删除后补此桩语义)。
  if (u && typeof u.commit === "function") u.commit();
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
  ok("G1 稳态单帧: cells=1 正常起拍(目标锚 = 新尾 1210, 记账落尾)+ 零自发起拍柄 + 视口一次钉"
    + "最终锚 [1090,1210](F1: 非滑动起点, 连续零回跳) + 尾点摆回显示值",
    rafMap.size === 1 && u._qbBeat.anim !== null && u._qbBeat.anim.anchorTo === 1210
    && u._qbBeat.anim.anchorFrom === 1180 && u._qbBeat.anchor === 1210
    && timerCount() === 0 && u.setScaleLog[0][1] === 1090 && u.setScaleLog[0][2] === 1210
    && u._qbBeat.tracks.up.shown === 30 && u._qbBeat.tracks.dl.shown === 60);
  drain();
  ok("G1 收敛: 显式视口 [1090,1210] + 真值 40/80 写回 + setData 恰一笔",
    u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u.data[1][6] === 40 && u.data[2][6] === 80 && u.setDataCount === 1
    && u._qbBeat.anchor === 1210 && timerCount() === 0);
  // F1 正向断言: 收敛后 x 视口 == anchorTo(1210, 不是滑动起点 1180); 桩不再折 dispAnchor 进
  // scales(与真 uPlot 一致), 判定帧一次钉最终锚 + 零第二次 setScale 才过 —— 旧回跳形态此笔红。
  ok("F1 收敛后 x 视口 == anchorTo(1210, 非滑动起点 1180) + 全拍只一笔 x setScale",
    u._qbBeat.anim === null && u.scales.x.max === 1210 && u.scales.x.min === 1090
    && u.setScaleLog.filter((r) => r[0] === "x").length === 1);
  invAll(u, STEP, [], "G1");
}
// —— G2 恰停 2 拍(+2 格): 新 seq beat 一次落地整份快照(积压同拍归零, 不逐格追平) ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(0, 40); col[2].push(0, 80);   // 恰停两拍合并帧: +2 格
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);   // 收敛锚 1150, 尾 1210 -> 积压 60 = 2 格
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("G2 恰 2 格一次落地: 目标直接对齐最新尾 1210(不钳一格)+ 视口瞬时 [1090,1210]"
    + " + 零自发起拍柄",
    u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1090 && u.setScaleLog[0][2] === 1210
    && u._qbBeat.anchor === 1210 && timerCount() === 0);
  drain();
  ok("G2 收口: 视口保持 [1090,1210] + 真值 40/80 + setData 恰一笔(单判定帧)+ 锚记账落尾",
    u._qbBeat.anim === null && u.setDataCount === 1 && u.scales.x.min === 1090
    && u.scales.x.max === 1210 && u.data[1][6] === 40 && u.data[2][6] === 80
    && u._qbBeat.anchor === 1210);
  ok("G2 判据: 单判定帧, 积压 2 格同拍归零(位移 2 格一次落地)",
    beats.length === 1 && close_(beats[0].to - beats[0].from, 2 * STEP));
  invAll(u, STEP, [0], "G2");
}
// —— G3 积压 3 格: 一次落地到最新尾(不逐格追平) ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210, 1240); col[1].push(0, 0, 40); col[2].push(0, 0, 80);
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);   // 积压 90 = 3 格
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("G3 积压 3 格一次落地: 目标直接对齐最新尾 1240 + 视口瞬时 [1120,1240] + 零自发起拍柄",
    u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1120 && u.setScaleLog[0][2] === 1240
    && u._qbBeat.anchor === 1240 && timerCount() === 0);
  drain();
  ok("G3 收口: 视口保持 [1120,1240] + 真值 40/80 + setData 恰一笔 + 锚记账落尾",
    u._qbBeat.anim === null && u.scales.x.min === 1120 && u.scales.x.max === 1240
    && u.setDataCount === 1 && u._qbBeat.anchor === 1240 && timerCount() === 0);
  ok("G3 判据: 单判定帧(3 格积压同拍归零, 不再三拍各一格)",
    beats.length === 1 && close_(beats[0].to - beats[0].from, 3 * STEP));
  invAll(u, STEP, [0], "G3");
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
  ok("G4 积压 5 格 rewin: 判定帧单笔 x+y 落目标锚视口 [1180,1300] + 数据一次落地 + 显示锚钳一格滑入"
    + "(from=1270,to=1300) + 零自发起拍柄零挂 + shown 仍在 prev(L1 尾段收敛中)",
    u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1180 && u.setScaleLog[0][2] === 1300
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === true
    && close_(u._qbBeat.anim.anchorFrom, 1270) && close_(u._qbBeat.anim.anchorTo, 1300)
    && u._qbBeat.anchor === 1300 && timerCount() === 0
    && u._qbBeat.tracks.up.shown === 30 && u._qbBeat.tracks.dl.shown === 60);
  drain();
  ok("G4 rewin 收敛: L1 收口到真值 + 显式视口保持 [1180,1300]", u._qbBeat.anim === null
    && u.scales.x.min === 1180 && u.scales.x.max === 1300 && u.setDataCount === 1
    && u._qbBeat.tracks.up.shown === 40 && u._qbBeat.tracks.dl.shown === 80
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
  ok("G5 隐藏 30s 回场(20 格)rewin: 落尾锚视口 [1630,1750] + 数据一次落地 + 显示锚钳一格滑入"
    + "(from=1720,to=1750) + 零自发起拍柄",
    u.setScaleLog.length === 2 && u.setScaleLog[0][1] === 1630 && u.setScaleLog[0][2] === 1750
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === true
    && close_(u._qbBeat.anim.anchorFrom, 1720) && close_(u._qbBeat.anim.anchorTo, 1750)
    && u._qbBeat.anchor === 1750 && timerCount() === 0);
  drain();
  ok("G5 收敛: 显式视口保持 [1630,1750] + L1 收口", u._qbBeat.anim === null
    && u.scales.x.min === 1630 && u.scales.x.max === 1750
    && u._qbBeat.tracks.up.shown === 40 && u._qbBeat.tracks.dl.shown === 80
    && timerCount() === 0);
  ok("G5 判据: 单判定帧", beats.length === 1 && close_(beats[0].to - beats[0].from, 600));
  invAll(u, STEP, [0], "G5");
}
// —— G6 断档帧+对账 GET 同拍: 一格位移拍在途被 GET 同拍判定帧打断(积压从在途位重算,
//           >=2 格一次落地整份快照到最新尾) ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180); col[1].push(30); col[2].push(60);   // 断档帧: +1 格, 值恒
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // D1: 断档帧判定 -> 一格位移滑动拍(目标 1180)
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }   // 拍 1 在途(clock 150)
  const hold6 = _qbAnimAnchorAt(u._qbBeat.anim);
  ok("G6 前置: 一格位移拍在途(目标 1180 + 零自发起拍柄)", close_(u._qbBeat.anim.anchorTo, 1180)
    && timerCount() === 0 && hold6 > 1150 && hold6 < 1180);
  // 对账 GET 同拍落袋: 整列替换(尾 1210 —— 从在途显示位起算积压 >= 2 格)
  col[0].push(1210); col[1].push(30); col[2].push(60);
  u.data = [col[0].slice(), col[1].slice(), col[2].slice()];
  self._qbBeatStart("global", u);   // D2: GET 同拍判定帧
  const xw6 = u.setScaleLog[u.setScaleLog.length - 2];
  ok("G6 GET 同拍打断: 积压从在途显示位重算(>=2 格)-> 一次落地整份快照到最新尾 1210"
    + " + 视口瞬时 [1090,1210] + 零自发起拍柄(count 恒 0)",
    !!xw6 && xw6[0] === "x" && xw6[1] === 1090 && xw6[2] === 1210
    && u._qbBeat.anchor === 1210 && timerCount() === 0);
  drain();
  ok("G6 收口: 视口 [1090,1210](GET 尾)+ 锚记账落尾 + 零自发起拍柄 + 无回跳",
    u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u._qbBeat.anchor === 1210 && timerCount() === 0);
  invAll(u, STEP, [1], "G6");
}
// —— G7 重连积压连发: 首拍一次落地到最新尾; 期间新数据继续到达按新尾裁决 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210, 1240); col[1].push(30, 30, 30); col[2].push(60, 60, 60);   // 连发积压 3 格, 值恒
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // D1: 3 格积压 -> 一次落地到 1240
  drain();
  ok("G7 首拍: 3 格积压一次落地到最新尾 1240 + 视口 [1120,1240] + 零自发起拍柄",
    u._qbBeat.anim === null && u.scales.x.min === 1120 && u.scales.x.max === 1240
    && u._qbBeat.anchor === 1240 && timerCount() === 0);
  // 期间新数据继续到达(重连后帧流恢复): 尾 1270(+1 格) -> 帧触发判定帧
  col[0].push(1270); col[1].push(30); col[2].push(60);
  u.data = [col[0], col[1], col[2]];
  self._qbBeatStart("global", u);
  ok("G7 追平中新到达: 判定帧按最新尾 1270 起拍(一格位移滑动)+ 零自发起拍柄",
    u._qbBeat.anim !== null && u._qbBeat.anim.anchorTo === 1270
    && u._qbBeat.anim.anchorFrom === 1240 && timerCount() === 0);
  drain();
  ok("G7 收口: 视口 [1150,1270] + 锚落尾 + 两拍(3 格一次落地 + 1 格滑动)",
    u._qbBeat.anim === null && u.scales.x.min === 1150 && u.scales.x.max === 1270
    && u._qbBeat.anchor === 1270 && timerCount() === 0 && beats.length === 2
    && close_(beats[0].to - beats[0].from, 3 * STEP)
    && close_(beats[1].to - beats[1].from, STEP));
  invAll(u, STEP, [0], "G7");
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
  ok("G8 stride 翻动: 名义变化 rewin 优先于拆步(2 格积压一次落地)+ step 记账换档 60"
    + "+ 落新尾锚视口 [1090,1210] + 显示锚钳一格滑入(from=1150,to=1210) + 零自发起拍柄",
    u.setScaleLog.length === 2 && u.setScaleLog[0][1] === 1090 && u.setScaleLog[0][2] === 1210
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === true
    && close_(u._qbBeat.anim.anchorFrom, 1150) && close_(u._qbBeat.anim.anchorTo, 1210)
    && u._qbBeat.step === 60 && u._qbBeat.anchor === 1210 && timerCount() === 0
    && u._qbBeat.tracks.up.shown === 30);
  drain();
  ok("G8 rewin 收敛: 显式视口保持 [1090,1210] + L1 收口", u._qbBeat.anim === null
    && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u._qbBeat.tracks.up.shown === 40 && timerCount() === 0);
  self.qbHistData = undefined;
  ok("G8 判据: 单判定帧(换档不拆步)", beats.length === 1
    && close_(beats[0].to - beats[0].from, 60));
  invAll(u, 60, [0], "G8");
}
// —— G9 预览×拆步追平抢占(评审 r1#1 major 探针场景转正; 2026-12-11 节奏修复翻正):
//          拆步拍收敛后的 anim 空窗点「预览一拍」(old=null 不走取消分支、零自发起拍柄), 下一拍
//          beat 到来撞在途预览 —— 旧守卫推迟整拍, 新路径先 _qbPreviewRestore 还原真值显示面再
//          取消预览, 同拍用真值快照起拍(假值不进轨/不进 setData)。判据: 显示列终值 == 真值,
//          不再白等一拍。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180, 1210); col[1].push(0, 40); col[2].push(0, 80);
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // 2 格积压 -> 一次落地到最新尾 1210
  drain();                          // 拍 1 收敛 -> anim 空窗(CFG_ON 无 tail: 不入次区相位)
  ok("G9 前置: 首拍一次落地收敛入空窗 + 零自发起拍柄 + 显示列真值 40/80",
    u._qbBeat.anim === null && u._qbBeat.anchor === 1210 && timerCount() === 0
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  const cfgSaved9 = global.window.AQB_FX_CFG;
  global.window.AQB_FX_CFG = Object.assign({}, CFG_ON, { particles: 0.5 });
  self._qbPreviewBeat("global");    // 空窗点预览一拍: old=null 不走取消分支, 零自发起拍柄(r1#1 前提)
  ok("G9 预览起拍: old=null 零自发起拍柄(评审 r1#1 触发前提)+ 预览令牌在途",
    u._qbBeat.anim !== null && u._qbBeat.anim.preview !== undefined
    && self.fxPreviewing === true && timerCount() === 0);
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }   // 预览插值中: 假值已上显示列
  ok("G9 预览假值上屏(触发前提): 显示尾偏离真值", u._qbBeat.tracks.up.shown !== 40 && u._qbBeat.tracks.dl.shown !== 80);
  setBeatTruth(col);                // 生产 store 真值与显示面分离: 假值不得进新拍快照
  fireTimer();                      // 下一拍 beat 撞在途预览: 先还原真值再同拍起拍(不再丢拍)
  ok("G9 抢占: 在途预览先还原真值再取消, 本拍即起判定帧(beats=2, 预览令牌清, 假值不进轨)",
    self.fxPreviewing === false && beats.length === 2
    && (u._qbBeat.anim === null || u._qbBeat.anim.preview === undefined)
    && u._qbBeat.tracks.up.shown === 40 && u._qbBeat.tracks.dl.shown === 80);
  drain();                          // 抢占拍(若带 fx-only 装饰)收口
  ok("G9 收口还原: 真值 40/80 在整个显示面(假值不落任何真值面 —— §05.4 第 5 条)",
    u._qbBeat.anim === null && self.fxPreviewing === false
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  global.window.AQB_FX_CFG = cfgSaved9;
  col[0].push(1240); col[1].push(40); col[2].push(80);   // 新真值到达: 尾 1240(+1 格)
  u.data = [col[0], col[1], col[2]];
  fireTimer();                      // 下一拍 beat: 一格位移正常落地(真值为轨)
  drain();
  ok("G9 收口: 新真值 beat 落地 1240(显示列终值 == 真值, 假值 34/81 不出现)+ 视口 [1120,1240]"
    + "+ 锚落尾 + 零自发起拍柄", u._qbBeat.anim === null && u.data[1][7] === 40 && u.data[2][7] === 80
    && u.scales.x.min === 1120 && u.scales.x.max === 1240 && u._qbBeat.anchor === 1240
    && timerCount() === 0);
  invAll(u, STEP, [0], "G9");
}
// —— G10 收口无自发起拍柄(评审 r1#2): 预览接管次区相位 / rescale 两路经 _qbBeatCancel 清拆步
//          零自发起拍柄, 而这两路没有新真值 setData 不会立刻有判定帧重挂 —— 2026-12-11 起
//          下一拍 beat 不再被在途预览推迟: 先还原真值显示面再起拍, 同拍完成重裁决(G9 同面)。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180); col[1].push(40); col[2].push(80);   // 一格位移拍
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  const cfgSaved10 = global.window.AQB_FX_CFG;
  global.window.AQB_FX_CFG = Object.assign({}, CFG_ON, { tail: true, particles: 0.5 });
  self._qbBeatStart("global", u);   // 一格位移滑动拍(目标 1180), 零自发起拍柄
  for (let i = 0; i < 30; i++) { nowMs += 50; pump(); }   // clock 1500: 拍 1 已收敛入次区相位
  ok("G10a 前置: 拍 1 收敛入次区相位(相位中段, 有界泵不抽干)+ 零自发起拍柄", u._qbBeat.anim !== null
    && u._qbBeat.anim.phase === "tail" && timerCount() === 0
    && u.data[1][5] === 40 && u.data[2][5] === 80);
  self._qbPreviewBeat("global");    // 预览接管次区相位: 修复前收口无重挂 -> 追平停摆
  ok("G10a 接管重挂: 预览起拍(接管次区)收口后由下一拍 beat 重裁决",
    u._qbBeat.anim !== null && u._qbBeat.anim.preview !== undefined
    && self.fxPreviewing === true && timerCount() === 0);
  setBeatTruth(col);                // 生产 store 真值与显示面分离: 假值不得进新拍快照
  fireTimer();                      // 下一拍 beat 撞在途预览: 还原真值后同拍起拍
  ok("G10a 抢占: 在途预览先还原再取消, 本拍即重裁决(beats=2, 预览令牌清)",
    self.fxPreviewing === false && beats.length === 2
    && (u._qbBeat.anim === null || u._qbBeat.anim.preview === undefined)
    && u._qbBeat.tracks.up.shown === 40 && u._qbBeat.tracks.dl.shown === 80);
  drain();                          // 抢占拍(若带 fx-only 装饰)收口
  ok("G10a 收口还原: 真值 40/80 回显示列", u._qbBeat.anim === null
    && self.fxPreviewing === false && u.data[1][5] === 40 && u.data[2][5] === 80);
  global.window.AQB_FX_CFG = cfgSaved10;
  col[0].push(1210); col[1].push(40); col[2].push(80);   // 新样本: 尾 1210(+1 格)
  u.data = [col[0], col[1], col[2]];
  fireTimer();                      // 下一拍 beat: 一格位移正常起拍(此时无预览、值已收敛)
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
  col[0].push(1180); col[1].push(40); col[2].push(80);   // 一格位移拍
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // 一格位移滑动拍(目标 1180), 零自发起拍柄
  ok("G10b 前置: 一格位移拍在途 + 零自发起拍柄", u._qbBeat.anim !== null && timerCount() === 0);
  self._qbChartRescale("global");   // y 重排入口: 终止在途拍落真值 + 收口, 不再重挂自发拍
  ok("G10b rescale 断自发起拍: 在途拍终止落真值 + 零自发起拍柄",
    u._qbBeat.anim === null && u.data[1][5] === 40 && u.data[2][5] === 80
    && timerCount() === 0 && beats.length === 1);
  col[0].push(1210); col[1].push(40); col[2].push(80);   // 新样本: 尾 1210(+1 格)
  u.data = [col[0], col[1], col[2]];
  self._qbBeatStart("global", u);   // 下一拍 beat 驱动: 判定帧按最新尾起拍
  drain();
  ok("G10b 收口: beat 驱动追平到尾视口 [1090,1210] + 锚落尾 + 零自发起拍柄 + 真值保持",
    u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u._qbBeat.anchor === 1210 && timerCount() === 0
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  invAll(u, STEP, [], "G10b");
}
// —— G11 未收敛 L1 遇 beat 抢占(评审 r1#3 场景; 2026-12-11 节奏修复翻正): 旧守卫整拍跳过
//          造成间隔忽长。新路径先把半程 shown 钉到本拍已落袋的 target 并关掉尾段插值门,
//          再以真值起拍; L0 在途锚保留供新拍续滑, 半程值不作新拍 prev。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180); col[1].push(40); col[2].push(80);   // 一格位移拍
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // 一格位移滑动拍(目标 1180), 零自发起拍柄
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }   // 拍 1 在途: L1 半程(clock 150)
  ok("G11 前置: 拍 1 L1 半程(显示尾插值中偏离真值)", u._qbBeat.anim !== null
    && u._qbBeat.tracks.up.shown > 30 && u._qbBeat.tracks.up.shown < 40);
  global.document.hidden = true;    // 隐藏页: rAF 冻结(时钟不推进), 骨架本不转发 beat
  setBeatTruth(col);                // 生产 store 真值与显示面分离: 半程值不得进新拍快照
  fireTimer();                      // 竞态 beat 撞未收敛 L1: 收口真值后同拍抢占(不再丢拍)
  ok("G11 抢占: 未收敛 L1 先收口到真值再起拍(beats=2, 半程值不作 prev, 目标锚不变)",
    u._qbBeat.anim !== null && u._qbBeat.anim.preview === undefined
    && close_(u._qbBeat.anim.anchorTo, 1180) && beats.length === 2
    && u._qbBeat.tracks.up.shown === 40 && u._qbBeat.tracks.up.prev === 40
    && u._qbBeat.tracks.dl.shown === 80 && u._qbBeat.tracks.dl.prev === 80);
  global.document.hidden = false;
  drain();                          // 抢占拍收口: 真值落袋
  ok("G11 抢占收敛: 真值 40/80 落袋(半程值未作目标)", u._qbBeat.anim === null
    && u.data[1][5] === 40 && u.data[2][5] === 80);
  col[0].push(1210); col[1].push(40); col[2].push(80);   // 新样本: 尾 1210(+1 格)
  u.data = [col[0], col[1], col[2]];
  fireTimer();                      // 下一拍 beat: 一格位移从记账锚滑到尾(真值为轨)
  drain();
  ok("G11 收口: 一格位移落地(视口 [1090,1210] + 锚落尾 + 真值提交)+ 零自发起拍柄",
    u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u._qbBeat.anchor === 1210 && timerCount() === 0
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  invAll(u, STEP, [], "G11");
}
// —— G12 尾相位中下一拍 beat 照常起拍(评审 r1-F3 守阵缺口): 生产默认 tail:true 下 beat 间隔
//          1000ms > animEnd 600ms, 静置续拍 beat 到来时前拍必已收敛入尾相位 —— 「尾相位中判定帧
//          直接起拍(打断次区装饰)」是常规续拍形态; 其余场景 CFG_ON 无 tail、beat 到来时 anim
//          恒 null, 若守卫收敛判据误伤尾相位或尾相位在途拍被判定帧取消时缺清理, 旧检查点无一
//          可红。前置守卫两态对尾相位均不命中(preview===undefined 且 tracks 已收敛
//          shown==target)-> 照常起拍 + 视口连续零回跳 + 收口零自发起拍柄。
//          红绿双验(钉面非缺陷, 现行代码上绿属预期): 变异红 = 前置守卫追加尾相位误伤分支
//          `|| (aC && aC.phase === "tail")`(评审断言的「守卫收敛判据误伤尾相位」形态 —— 尾
//          相位 shown===target 仍被推迟, 白等 tailMs 2s)-> 本场景「判定帧照常起拍」与「收口」
//          两项红(beats 恒 1 + 零自发起拍柄 timerCount=0), 其余项不受牵连; 还原后回绿。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180); col[1].push(40); col[2].push(80);   // 一格位移拍
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  const cfgSaved12 = global.window.AQB_FX_CFG;
  global.window.AQB_FX_CFG = Object.assign({}, CFG_ON, { tail: true, particles: 0.5 });
  self._qbBeatStart("global", u);   // 一格位移滑动拍(目标 1180), 零自发起拍柄
  for (let i = 0; i < 30; i++) { nowMs += 50; pump(); }   // clock 1500: 拍 1 已收敛入尾相位
  ok("G12 前置: 拍 1 收敛入尾相位(相位中段)+ 零自发起拍柄 + 显示列真值", u._qbBeat.anim !== null
    && u._qbBeat.anim.phase === "tail" && timerCount() === 0
    && u.data[1][5] === 40 && u.data[2][5] === 80);
  col[0].push(1210); col[1].push(40); col[2].push(80);   // 新样本: 尾 1210(+1 格)
  u.data = [col[0], col[1], col[2]];
  fireTimer();                      // 下一拍 beat 到来撞尾相位: 守卫两态不命中 -> 判定帧照常起拍(不推迟)
  ok("G12 尾相位中下一拍 beat 到来照常起拍: 判定帧 +1 不推迟(beats+1, 续拍打断次区装饰换真拍主区)"
    + "+ 一格位移正常起拍(目标 1210)+ 零自发起拍柄",
    u._qbBeat.anim !== null && u._qbBeat.anim.preview === undefined
    && close_(u._qbBeat.anim.anchorTo, 1210) && beats.length === 2 && timerCount() === 0
    && rafMap.size === 1);
  global.window.AQB_FX_CFG = cfgSaved12;
  drain();                          // 续拍收敛(尾已关: 收敛后不再入相位)
  ok("G12 收口: 视口 [1090,1210] + 真值提交 + 锚落尾 + 零自发起拍柄",
    u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u._qbBeat.anchor === 1210 && timerCount() === 0
    && u.data[1][6] === 40 && u.data[2][6] === 80);
  invAll(u, STEP, [], "G12");
}
// —— G13 F5-2 纵轴过渡帧序(plan 26-11-26-2333 §03 F5-2, S1-3): y 重定不与值改写同拍抢跑 ——
//          S3 一拍一次钉档: 判定帧从 store 快照一次钉真值档 84, 本拍 y 钉序列全程恒 84
//          (判定帧/过渡期同一把尺), st.yMax 判定帧即换; 收敛帧只 redraw(false,true)+锚同步,
//          不再落档(旧「判定帧显示档 42 -> 收敛帧真值档 84」两段式整条删除)。红绿双验: 旧
//          两段式红 4 项(前置记账/判定帧钉档/过渡帧序/收敛帧记账); 修复后绿。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 6, 40, 20);          // [1030..1180], 全列峰 40 -> 档 42
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1180, STEP, SPAN, 30, 20);   // 旧显示尾 30/20 -> 尾值 40 收敛
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);              // 拍 1: 首拍无记账回落真值档 42(钉档 = 现状)
  drain();
  ok("G13 前置: 拍 1 收敛落真值 40 + 真值档 42 记账(st.yMax —— 判定帧钉档记账)",
    u._qbBeat.anim === null && u.data[1][5] === 40 && u.scales.y.max === 42
    && u._qbBeat.yMax === 42);
  ok("G13 拍 1 档序: 首拍钉档序列恒 42(真值档, 无记账回落不劣化)",
    u.setScaleLog.every((e) => e[0] !== "y" || e[2] === 42));
  // 拍 2: 新样本 1210 = 新列峰 80(新档 84)—— S3 一拍一次钉档: 判定帧从 store 快照一次钉
  // 真值档 84, 不再有「判定帧显示档 42 -> 收敛帧真值档 84」两次落档(旧 F5-2 延后换档
  // a.yMaxNext 与收敛帧 st.yMax 回写整条删除)。
  col[0].push(1210); col[1].push(80); col[2].push(20);
  u.data = [col[0], col[1], col[2]];
  const yCnt2 = u.setScaleLog.filter((e) => e[0] === "y").length;
  self._qbBeatStart("global", u);
  const ySeq2 = u.setScaleLog.filter((e) => e[0] === "y").map((e) => e[2]).slice(yCnt2);
  ok("G13 判定帧一次钉真值档: 本拍 y 钉序列起点 = 84(全列新档判定帧即落, 无显示档抢跑)"
    + "+ 尾点摆回显示值 40(L1 收敛在途)",
    ySeq2.length > 0 && ySeq2[0] === 84 && u._qbBeat.tracks.up.shown === 40
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsTail === true
    && u._qbBeat.yMax === 84);
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }   // 收敛中段(先钉 y 再提交口径)
  const ySeqMid = u.setScaleLog.filter((e) => e[0] === "y").map((e) => e[2]).slice(yCnt2);
  ok("G13 过渡帧序: S5 动画帧零 setScale(y), 判定帧一笔钉档 84(全程一把尺)",
    ySeqMid.length === 1 && ySeqMid.every((v) => v === 84));
  drain();
  const ySeqEnd = u.setScaleLog.filter((e) => e[0] === "y").map((e) => e[2]).slice(yCnt2);
  ok("G13 收敛帧落地: 真值 80 + 收敛帧不再落档(y 钉序列全程 84, 无二次落档)"
    + "+ 记账 st.yMax = 84 判定帧即换",
    u._qbBeat.anim === null && u.data[1][6] === 80 && u.scales.y.max === 84
    && ySeqEnd.every((v) => v === 84) && u._qbBeat.yMax === 84);
  invAll(u, STEP, [], "G13");
}
// —— G13b 偶发 4 曲线根治(26-12-11 评审 major): span 缺席(haveVp=false)判定帧仍钉 y 真值档 ——
//          根因 = 旧代码把 y setScale 绑在 haveVp(x 视口)门内, span 缺席时 y 交 auto 按可视窗重推,
//          与 anim.yMax=yMaxBeat(全列快照)两把尺分叉 —— 原生 series/辉光走 scale 尺、锚点/粒子/
//          尾光点走 anim 尺, 同一列画到两个 y = 偶发整条重影(4 曲线, calm 档 blurCap=0 退清晰实线)。
//          修复后 y 无条件钉真值档, u.scales.y.max === anim.yMax 恒成立(I4 一把尺), x 仍只在
//          haveVp 时钉(span 缺席退 auto, x/y 解耦)。红绿双验: 修复前(y 钉档在 haveVp 门内)
//          本场景红 2 项(判定帧零 y 钉档 / scales≠anim); 修复后绿。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 6, 40, 20);          // 全列峰 40 -> 真值档 42
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1180, STEP, 0, 30, 20);   // span=0 -> haveVp=false(meta 缺席回落 st.span=0)
  self._qbCharts = { global: u };
  self.qbHistData = undefined;                 // span_s 缺席 -> spanNom=0
  const yCnt = u.setScaleLog.filter((e) => e[0] === "y").length;
  self._qbBeatStart("global", u);
  const ySeq = u.setScaleLog.filter((e) => e[0] === "y").slice(yCnt);
  const a = u._qbBeat && u._qbBeat.anim;
  ok("G13b 根治 haveVp=false: 判定帧仍钉 y 真值档 42(y 钉档不随 x 视口 span 缺席跳过)",
    ySeq.length === 1 && ySeq[0][1] === 0 && ySeq[0][2] === 42);
  ok("G13b 根治 haveVp=false: u.scales.y.max === anim.yMax(显示面一把尺, 无两把尺分叉)",
    !!a && a.yMax === 42 && u.scales.y.max === 42);
  ok("G13b 根治 haveVp=false: x 视口仍交 auto(span 缺席不钉 x, x/y 钉档解耦)",
    u.setScaleLog.slice(yCnt).filter((e) => e[0] === "x").length === 0);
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
  ok("G14 记账缝(S3 一拍一次钉档): 重基拍记账同帧换 42; 收敛前判定帧从快照一次钉新真值档 84"
    + "(不回陈旧 21, 也不滞留显示档 42 —— 两判定帧间每帧一把尺)",
    u._qbBeat.yMax === 84 && ySeq14.length > 0 && ySeq14[0] === 84
    && u._qbBeat.anim !== null && u._qbBeat.anim.yMax === 84);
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
    u._qbBeat.anim !== null && u._qbBeat.anim.needsTail === true && u._qbBeat.tracks.up.shown === 80);
  drain();
  ok("G14 对照收口: 真值 60 落袋", u._qbBeat.anim === null && u.data[1][7] === 60);
  invAll(u, STEP, [1], "G14");
  self._qbStreams = undefined;   // 场景隔离: 换列标记流状态不串入后续场景
}
// —— G15 一次落地钉面(S4/D10 + F3): 新 seq beat 取最新快照一次落地整份快照(积压同拍归零),
//     同 seq 静默拍零裁决零渲染 —— 旧「静默拍逐拍续裁 / 2~4 格钳一格逐格追平」整条删除。
//     fireTimer 走真 _qbChartBeat(seq 递增 + build 桩), silentStore 钉同 seq 静默拍。 ——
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
  ok("G15 同 seq 静默拍零裁决: 3 格积压在场也不起判定帧(旧残余追平/逐格追平删除)",
    self._qbChartBeat("global") === false && beats.length === 0 && u.setDataCount === 0
    && u._qbBeat.anim === null && timerCount() === 0);
  ok("G15 新提交 beat 1: 同帧 setData 落袋 + 一次落地到最新尾 1240(积压同拍归零, 不逐格)",
    fireTimer() === true && beats.length === 1 && u.setDataCount === 1
    && close_(u._qbBeat.anchor, 1240) && timerCount() === 0);
  drain();
  silentStore();
  ok("G15 静默拍 2: 同 seq 零判定帧零渲染(不靠静默拍追平)",
    self._qbChartBeat("global") === false && beats.length === 1 && u.setDataCount === 1);
  col[0].push(1270); col[1].push(40); col[2].push(80);   // 新样本: 尾 1270(+1 格)
  u.data = [col[0], col[1], col[2]];
  ok("G15 新提交 beat 2: 新尾 1270 一格位移正常起拍(积压不跨拍累积)",
    fireTimer() === true && beats.length === 2 && u.setDataCount === 2
    && close_(u._qbBeat.anim.anchorTo, 1270));
  drain();
  ok("G15 收口: 视口 [1150,1270] + 锚落尾 + 零自发起拍柄",
    u._qbBeat.anim === null && u.scales.x.min === 1150 && u.scales.x.max === 1270
    && u._qbBeat.anchor === 1270 && timerCount() === 0);
  silentStore();
  ok("G15 追平后同 seq 静默拍: 零判定帧零渲染(seq 幂等不破坏)",
    self._qbChartBeat("global") === false && beats.length === 2 && u.setDataCount === 2);
  invAll(u, STEP, [0], "G15");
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
  u._qbBeat.hiddenPhase = true;   // S6: lifecycle 注入隐藏态(chart 零 document.hidden 判定)
  self._qbCharts = { global: u };
  ok("G16 前置: 回场前 2 格积压在场(旧拆步路径会拆两拍)", u._qbBeat.hiddenPhase === true);
  u._qbBeat.hiddenPhase = false;  // 翻转即一次落地, 无打标/消费柄
  self._qbBeatStart("global", u);
  ok("G16 回场首拍: 一次 rewin 到尾 1210(落 [1090,1210])+ 显示锚钳一格滑入(from=1180,to=1210)+ 零自发柄",
    beats.length === 1 && close_(beats[0].to - beats[0].from, 2 * STEP)
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === true
    && close_(u._qbBeat.anim.anchorFrom, 1180) && close_(u._qbBeat.anim.anchorTo, 1210)
    && u._qbBeat.anchor === 1210 && u._qbBeat.hiddenPhase === false
    && u.setScaleLog[0][0] === "x" && u.setScaleLog[0][1] === 1090
    && u.setScaleLog[0][2] === 1210 && timerCount() === 0);
  drain();
  ok("G16 单次收口: 后续同 seq 静默拍零判定帧零渲染(视口保持 [1090,1210])",
    self._qbChartBeat("global") === false && beats.length === 1 && u.setDataCount === 1
    && u._qbBeat.anim === null && u.scales.x.min === 1090 && u.scales.x.max === 1210
    && u._qbBeat.tracks.up.shown === 40 && u._qbBeat.tracks.dl.shown === 80);
  invAll(u, STEP, [0], "G16");
}
// —— G17 同 seq 静默拍不碰在途态(评审 r1-F1/F2 回归): 预览/L1 在途时静默 beat 只写状态行
//     时间戳, 不还原预览、不钉半程值、不清 needsTail; 只有新 seq 才收口抢占。 ——
{
  beats.length = 0; timerMap.clear();
  const col = mkCol(1030, 5, 30, 60);
  col[0].push(1180); col[1].push(40); col[2].push(80);
  const u = mkU(col[0], col[1], col[2]);
  u._qbBeat = mkBeat(1150, STEP, SPAN, 30, 60);
  self._qbCharts = { global: u };
  const silent = () => { self._qbStreams = { global: {
    store: { getSnapshot: () => ({ seq: 7, points: col[0].map((t, i) => ({
      t: t, up: col[1][i], dl: col[2][i] })) }) }, renderSeq: 7,
  } }; };
  silent();
  const cfgSaved17 = global.window.AQB_FX_CFG;
  global.window.AQB_FX_CFG = Object.assign({}, CFG_ON, { particles: 0.5 });
  self._qbPreviewBeat("global");
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }
  const anim17 = u._qbBeat.anim;
  const shown17 = u._qbBeat.tracks.up.shown;
  const beats17 = beats.length;
  const set17 = u.setDataCount;
  ok("G17 预览静默拍: 同 seq 不还原不取消, 假值/预览令牌原样保留(beats/setData 零增)",
    self._qbChartBeat("global") === false && u._qbBeat.anim === anim17
    && self.fxPreviewing === true && u._qbBeat.tracks.up.shown === shown17
    && beats.length === beats17 && u.setDataCount === set17);
  global.window.AQB_FX_CFG = cfgSaved17;
  self._qbPreviewRestore(u, anim17);
  self._qbBeatCancel(u);
  col[0].push(1210); col[1].push(80); col[2].push(20);   // 新样本: L1 半程 40 -> 80
  u.data = [col[0], col[1], col[2]];
  self._qbBeatStart("global", u);
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }
  const animL1 = u._qbBeat.anim;
  const half17 = u._qbBeat.tracks.up.shown;
  const beatsL1 = beats.length;
  silent();
  ok("G17 L1 静默拍: 同 seq 不钉半程不关尾段门, 在途动画原样保留(beats 零增)",
    self._qbChartBeat("global") === false && u._qbBeat.anim === animL1
    && u._qbBeat.tracks.up.shown === half17 && u._qbBeat.tracks.up.shown < 80
    && u._qbBeat.tracks.up.prev === 40 && animL1.needsTail === true
    && beats.length === beatsL1);
  self._qbBeatCancel(u);
  invAll(u, STEP, [0], "G17");
  self._qbStreams = undefined;
}
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_frontend_qb_beat_gate_battery():
    """INV-2 拍门 17 确定性场景行为电池(plan 26-11-26-2333 §04 S3 行验收判据)

    红绿双验(实测口径, 86 检查点; F5 批 26-11-29 增 G13/G14 两场景 17 检查点 -> 103, 评审 r1-F1 再增 1 -> 104; 批 B 返工(F3 一次落地)合并逐格追平场景 -> 119): 基线 7f909a18(拆步缺失面)跑本电池 -> 红 44/86, 其中
    G2×7+G3×6+G6×4+G7×5 = 22(旧形态单拍滑全积压/恰 2 格单拍滑两段, 每拍位移判据与拆两拍
    判据双红)+ G9/G10/G11 守阵场景连带 18 + G12 连带 4; 基线 55d8bb07(B3 首轮, 守卫缺失面)
    跑本电池 -> 红 11/86(G9×3+G10a×3+G10b×2+G11×3, 全部落在守卫/重挂面 —— 守卫摘除即红的
    钉面; G12 钉面绿 —— 无守卫形态下尾相位起拍本就照常); 绿 = 全部 17 场景 + 共用不变量
    三断言全过 0 红(修后实测 86/86; F5 批修后 103/103, r1-F1 修后 104/104, 批 B 返工后 119/119, G17 回归后 125/125)。变异红跑 -> M-B(rewin 阈值回退 cells>2)/M-C(拆步摘除)/
    M-D(自触发摘除)/M-E(换档 rewin 摘除)/M-F(全量 rewin) 各令对应场景红; G12 的钉面变异红
    (守卫误伤尾相位分支)见其场景节注。G13(F5-2 纵轴过渡)红绿双验: 现行代码(判定帧即钉全列
    新档)红 4 项 —— G13 前置记账(st.yMax 缺)/G13 判定帧钉档(84 != 42)/G13 过渡帧序(收敛期
    混入 84)/G13 收敛帧记账(st.yMax 缺); 修复后绿。G14(F5-3 换列重基)红绿双验: 现行代码
    (prev=旧 shown 跨换列)红 3 项 —— G14 判定帧对齐(旧值 30 写进新列尾 + prev/target/shown
    未重基)/G14 轨重基形态(delta/level 未按直落真值归零)/G14 记账清(swap 不消费); 修复后
    绿。评审 r1-F1(F5-2 记账缝)红绿双验: 现行代码(主路真值即落拍记账不等收敛帧不同步)红 1 项
    —— G14 记账缝(重基拍记账未换 42, 收敛前判定帧 y 钉/anim.yMax 滞留陈旧 21); 修复后绿
    (104/104)。评审 r2-F5: fireTimer 全场景改真 _qbChartBeat(桩 store seq 恒定), 新增 G15
    一次落地钉面(总 125 项, 修后 125/125 —— r2 前 104 项; 批 B 返工 F3 合并 G2/G3/G6/G7/G15
    的逐格追平断言为一次落地)。场景面见模块 docstring 测试计划。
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
# 八条禁止项全集保留; 批 B(S3/S4)与批 C(S5/S6)删完即翻正常驻断言, 未删的 S7 继续严格
# xfail 预置(XPASS 会强制翻正 marker), 逐批翻正, 不让测试闸门因未删路径假红。
_OLD_PATH_BAN = {
    "S3 _qbBeatConverge 二次 setData+setScale+尾点摆回":
        ("qb_traffic_chart.js", "u.setScale(\"y\", { min: 0, max: yMaxEnd })"),
    "S4 _qbChartBeat 同 seq 静默拍残余追平": ("qb_traffic_chart.js", "this._qbBeatStart(scope, uB);"),
    "S5 resumeRewin 回场打标": ("qb_traffic_chart.js", "resumeRewin"),
    "S6 forceRewin 墙钟抬升特例": ("qb_traffic_chart.js", "const fxLastAt = forceRewin ? Date.now() : (st.fxBeatAt || 0);"),
    "S6 旧快照回退压 level=0 分支": ("qb_traffic_chart.js", "} else if (forceRewin && !fxSnap.events.length) {"),
    "S7 store.subscribe 空接口": ("qb_traffic_store.js", "function subscribe(fn) {"),
    "S7 chart 镜像写 d.points": ("qb_traffic_chart.js", "d.points = snap.points.slice()"),
    "S7 chart 镜像写 st.tail": ("qb_traffic_chart.js", "st.tail = snap.tail.slice()"),
}
# 批 B/C/D 已删 -> 八条全部常驻护栏; S7(store 纯化)本批删除后无遗留 xfail 预置。
_DELETED_PATHS = {
    "S3 _qbBeatConverge 二次 setData+setScale+尾点摆回",
    "S4 _qbChartBeat 同 seq 静默拍残余追平",
    "S5 resumeRewin 回场打标",
    "S6 forceRewin 墙钟抬升特例",
    "S6 旧快照回退压 level=0 分支",
    "S7 store.subscribe 空接口",
    "S7 chart 镜像写 d.points",
    "S7 chart 镜像写 st.tail",
}
# F7: 八条禁止项总数钉死 —— 误删清单里任一条时集合差自然缩小、用例仍绿; 总数守卫让丢条即红。
assert len(_OLD_PATH_BAN) == 8, f"旧路径禁止清单必须恒为 8 条, 实际 {len(_OLD_PATH_BAN)}"
assert len(_DELETED_PATHS) == 8, f"已删项必须恒为 8 条, 实际 {len(_DELETED_PATHS)}"


def _live_old_paths(labels):
    shared = os.path.join(STATIC_ROOT, "shared")
    live = {}
    for label in labels:
        rel, token = _OLD_PATH_BAN[label]
        text = open(os.path.join(shared, rel), encoding="utf-8").read()
        code = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        code = re.sub(r"//[^\n]*", "", code)
        if token in code:
            live[label] = rel
    return live


# F1/F2 恢复性一次性落地(非拍源)的 node 行为面: _qbRecoverLand 十三态 —— 未建图必补(唯一建图
# 入口)/已建图 + beat 新鲜零转发/墙钟回跳零转发/已建图 + 流已断(单调戳 > 固定 6s 窗)补一拍/
# 补拍后刷新戳同窗不重复/未达固定窗零转发/F11 隐藏期只写 store 不打拍/
# Vue DOM 异步 flush 宿主未挂载时推迟到 $nextTick 且不刷单调戳/宿主落定后补一拍/
# 排程后转隐藏不打拍/排程后 scope 失活不打拍/回调时宿主仍缺席不打拍不刷戳/无数据不排程。
_NODE_QB_RECOVER_PROBE = r"""
const fs = require("fs");
global.window = {};
let __mono = 100000;                               // F10: 单调时钟桩, 与墙钟解耦
global.performance = { now: () => __mono };
const src = fs.readFileSync(process.argv[1], "utf8");
const { methods } = new Function(src + "\nreturn { methods: window.AQB_QB_TRAFFIC.methods };")();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const self = Object.assign({}, methods, {
  qbTrafficOn: true, drawerIsTraffic: true, page: "groups",
  drawer: { open: true, scope: "global" },
  _qbPollMs: () => 3000,
});
let n = 0;
self._qbTrafficBeat = () => { n++; };
self._lastBeatMono = __mono;                           // F10: 单调活戳(墙钟仅展示)
self._qbCharts = {};                                   // 从未建图
self._qbRecoverLand("global");
ok("F1/F2 未建图: GET 落袋补一拍(beat 新鲜也补 —— 唯一建图入口)", n === 1);
self._qbCharts = { global: { root: { isConnected: true } } };   // 已建图
n = 0;
self._qbRecoverLand("global");
ok("F1/F2 已建图 + beat 新鲜: 零转发(SSE beat 仍是唯一周期拍源)", n === 0);
self._lastBeatAt = Date.now() - 86400000;              // 墙钟回跳一天, 不得影响断流判据
n = 0;
self._qbRecoverLand("global");
ok("F10 墙钟回跳不影响单调判据: 零转发", n === 0);
self._lastBeatMono = __mono - 6000 - 1;                // 距上一拍 > 固定 6s 窗 = 流已断
self._qbRecoverLand("global");
ok("F1/F2 已建图 + 流已断: 一次性补一拍(退化态可见画面兜底)", n === 1);
self._qbRecoverLand("global");
ok("F10 补拍后刷新单调戳: 同断流窗内不重复补拍", n === 1);
self._lastBeatMono = __mono - 6000 + 1000;             // 未达固定窗
n = 0;
self._qbRecoverLand("global");
ok("F1/F2 已建图 + 未达固定窗: 零转发(不无条件每拍转发 —— 旧 relay 不得回潮)", n === 0);
self._lastBeatMono = __mono - 6000 - 1;                // 流确已断, 但隐藏期
self._qbCharts = { global: { root: { isConnected: true }, _qbBeat: { hiddenPhase: true } } };
n = 0;
self._qbRecoverLand("global");
ok("F11 隐藏期: 只写 store 不打拍(回场由 hiddenPhase 翻转一次落地)", n === 0);
// Vue DOM 异步 flush: _qbLoad 已落袋但模板 v-if 尚未切出建图宿主 —— 恢复拍推迟到 nextTick
let deferred = null;
self.$nextTick = (fn) => { deferred = fn; };
self.$refs = {};
self._qbPointsOf = () => [{ t: 1, dl: 1, up: 1 }];
self._qbCharts = {};
self._lastBeatMono = __mono;
n = 0;
self._qbRecoverLand("global");
ok("宿主未挂载: 推迟到 $nextTick, 不立即打拍也不刷单调戳", n === 0 && !!deferred && self._lastBeatMono === __mono);
self.$refs = { qbChartHost: {} };
const __monoBefore = __mono;
__mono += 100;
deferred();
ok("$nextTick 宿主落定: 补一拍并刷新单调戳", n === 1 && self._lastBeatMono === __mono
   && self._lastBeatMono !== __monoBefore);
// F11: 排程后 DOM flush 前转隐藏, 回调须重查 hiddenPhase 不打拍
let deferred2 = null;
self.$nextTick = (fn) => { deferred2 = fn; };
self.$refs = {};
self._qbCharts = {};
self._lastBeatMono = __mono - 6000 - 1;
n = 0;
self._qbRecoverLand("global");
self.$refs = { qbChartHost: {} };
self._qbCharts = { global: { _qbBeat: { hiddenPhase: true } } };
deferred2();
ok("排程后转隐藏: nextTick 回调不打拍", n === 0);
// 排程后 scope 失活(抽屉关闭): 回调不打拍
let deferred3 = null;
self.$nextTick = (fn) => { deferred3 = fn; };
self.$refs = {};
self._qbCharts = {};
self._lastBeatMono = __mono - 6000 - 1;
n = 0;
self._qbRecoverLand("global");
self.$refs = { qbChartHost: {} };
self.drawer.open = false;
deferred3();
ok("排程后 scope 失活: nextTick 回调不打拍", n === 0);
self.drawer.open = true;
// 回调时宿主仍缺席: 不打拍也不刷单调戳
let deferred4 = null;
self.$nextTick = (fn) => { deferred4 = fn; };
self.$refs = {};
self._qbCharts = {};
self._lastBeatMono = __mono - 6000 - 1;
const __stale4 = self._lastBeatMono;
n = 0;
self._qbRecoverLand("global");
deferred4();
ok("回调时宿主仍缺席: 不打拍也不刷单调戳", n === 0 && self._lastBeatMono === __stale4);
// 无数据不排程 nextTick(有宿主缺席也不空转)
let deferred5 = null;
self.$nextTick = (fn) => { deferred5 = fn; };
self.$refs = {};
self._qbCharts = {};
self._lastBeatMono = __mono - 6000 - 1;
self._qbPointsOf = () => [];
n = 0;
self._qbRecoverLand("global");
ok("无数据不排程 nextTick(维持原即时补拍, 不空转 DOM 回调)", n === 1 && deferred5 === null);
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_r4_visible_beat_get_recovery_landing():
    """F1/F2 恢复性一次性落地: 降级 GET 落袋只在未建图/流已断时补一拍(非拍源)。

    静态钉: 降级骨架 fn 只 _qbLoad(不转发拍 —— 旧 relay 回潮即红); _qbLoad 落袋成功后只经
    _qbRecoverLand 单点补拍; 判据 = 活图实例缺席 或 单调活戳距上一条服务端 beat/ver > 固定
    6s 窗; F10 补拍后刷新戳 + F11 hiddenPhase 守卫在位。行为面(node): 十三态各恰一次/零次。
    """
    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()
    code = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    code = re.sub(r"//[^\n]*", "", code)
    poll = re.search(r"_qbPollStart\(scope\) \{\n(.*?)\n    \},", code, re.S)
    assert poll, "缺 _qbPollStart(降级 GET 轮询骨架)"
    poll_body = poll.group(1)
    assert "await this._qbLoad(scope);" in poll_body, "降级骨架必须只走 _qbLoad 取数"
    assert "_qbTrafficBeat" not in poll_body and "_qbChartBeat" not in poll_body, \
        "降级骨架不得转发渲染拍(SSE beat 仍是唯一周期拍源 —— 旧 relay 回潮即红)"
    rec = re.search(r"_qbRecoverLand\(scope\) \{\n(.*?)\n    \},", code, re.S)
    assert rec, "缺 _qbRecoverLand(恢复性一次性落地单点)"
    rb = rec.group(1)
    assert "this._qbTrafficBeat();" in rb, "恢复性落地必须调既有 _qbTrafficBeat 一次"
    assert "this._qbCharts && this._qbCharts[scope]" in rb, "条件 (a) 未建图必须按活图实例判"
    assert "_lastBeatMono" in rb and "performance.now()" in rb and "_QB_RECOVER_STALE_MS" in rb, \
        "条件 (b) 必须按单调活戳 + 固定秒级窗判流已断(不跟随采样间隔/不受墙钟跳变影响)"
    assert "Date.now()" not in rb, "断流兜底判据不得用墙钟 Date.now()(仅展示)"
    assert "_QB_RECOVER_STALE_MS = 6000" in code, "固定窗必须是 6s 量级, 不得跟随采样间隔"
    assert "hiddenPhase" in rb and rb.index("hiddenPhase") < rb.index("this._qbTrafficBeat();"), \
        "F11: 必须先读 hiddenPhase 守卫再打拍, 隐藏期只写 store 不打拍"
    assert "this._lastBeatMono = performance.now();" in rb, \
        "F10: 补拍后必须刷新单调戳, 同断流窗内不重复补拍"
    assert code.count("_qbRecoverLand(") == 2, \
        "_qbRecoverLand 只准在定义与 _qbLoad 落袋处各出现一次(周期骨架/帧面零直调)"
    assert code.index("this._qbRecoverLand(scope);") \
        > code.index("this._qbStreamOnLoad(scope, data, oldPoints);"), \
        "恢复性落地必须在 GET 落袋成功之后"
    node = shutil.which("node")
    if not node:
        return
    proc = subprocess.run(
        [node, "-e", _NODE_STDIN_WRAPPER, os.path.join(shared, "qb_traffic_chart.js")],
        input=_NODE_QB_RECOVER_PROBE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"恢复性落地电池 node 跑挂: {proc.stderr.strip()}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], \
        f"恢复性落地电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"
    assert report["ok"] == report["total"], \
        f"F12 兜底: 恢复性落地电池 ok != total(探针失败项收集不得被笔误吞掉): {report}"


def test_r4_visible_beat_old_paths_forbidden():
    """已删旧路径的常驻护栏: 旧路径回来即红, 不再以守阵全绿当症状已修。"""
    live = _live_old_paths(_DELETED_PATHS)
    assert not live, f"已删旧路径不得重新引入: {live}"


def test_r4_visible_beat_pending_paths_xfail():
    """S7 删除后全数翻正: 八条禁止项全部进常驻护栏, 无遗留待删项。"""
    assert set(_OLD_PATH_BAN) == _DELETED_PATHS, "S7 未翻正: 仍有旧路径停留在 xfail 预置"
