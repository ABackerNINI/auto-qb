"""test_traffic_store_contract 测试计划: qb_traffic_store.js store API 契约(node 真跑)

快照缝 S1 的数据层 API(create / commit / subscribe / getSnapshot/reconcileGet/ingestFrame)此前
只有纯函数行为电池, 本文件补真跑契约: 冻结快照(顶/数组/逐点/逐变化事件/嵌套对象)与入参零
共享、seq 严格递增、订阅派发拿到同一快照且异常隔离、replacePoints/replaceTail 与 changes
累积逐位; S2c-GET 迁入的 reconcileGet 另钉 k=1 裁尾/尾归并/余量线保留与 k>1 折叠种子逐位;
S2c-SSE 迁入的 ingestFrame 钉住尾点四分支/allowMid/provenance 门/k>1 折叠重建/保留窗修剪/
空值透传与入参零共享。S2d 追加: yMax 快照字段(commit 按 points × yCap 算)与旧 chart 口径逐位
等价; S2d r1-F1 追加 updateConfig 纯配置口 —— seq 不 bump / yMax 重算 / 不派发订阅;
S4 追加: 隐藏期 commit 照常合并/bump seq(数据层零隐藏门, 快照渲染节流在 beat 骨架)。

## 测试计划(每个测试函数一条)
- test_store_fx_change_derivation_battery: S5 辉光派生 store 侧电池(node 真跑) —— fxChanges 首笔建基线/同 t 改写零事件/Lv.2+3 尖峰进入与 Lv.1 退出各恰一次(0.05/0.30 阈值贴边)/真 0 静默, 事件带 at+fx 标记且 commit 加盖 seq 落袋, 非 fx 事件不被加盖; F8 追加 commit changes 按 N=64/W=600000ms 有界裁剪且进/出成对语义不变。
- test_store_contract_node_battery: node 真跑 store API 契约电池 —— create 深冻结/入参隔离、
  commit seq+1 新快照与逐点冻结、订阅同快照与抛错订阅者不中断派发、replace/changes 逐位
  累积、reconcileGet 落袋变换经 commit 后的 k=1/k>1 逐位结果、ingestFrame 帧变换逐点语义、
  updateConfig 纯配置更新 seq 不动 + yMax 重算 + 不派发订阅(S2d r1-F1)。
S2 守阵降级(26-12-09-0651): 旧路径断言仅为夹具/回归面, 非症状已修证明; 禁止清单见 test_webui_static_dom_panel_traffic_beat_gate._OLD_PATH_BAN。
"""
import json
import os
import shutil
import subprocess

from webui_helpers import STATIC_ROOT

_NODE_STDIN = "eval(require('fs').readFileSync(0,'utf8'))"

# 契约电池: 直接 eval 真 store.js(无桩无跳过), 全部断言在 node 内逐条留名。
_NODE_STORE_CONTRACT_PROBE = r"""
const fs = require("fs");
eval(fs.readFileSync(process.argv[1], "utf8"));
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const frozen = (o) => Object.isFrozen(o);
const shape = (pts) => pts.map((p) => [p.t, p.dl, p.up]);

// A. create 初始快照: 顶/数组/逐点/逐事件深冻结 + 与入参零共享
const inPoints = [{ t: 10, dl: 1, up: 2 }, { t: 20, dl: 3, up: 4 }];
const inTail = [{ t: 20, dl: 3, up: 4 }];
const inChanges = [{ kind: "init", meta: { tag: "a" } }];
const st = QBTrafficStore.create({ points: inPoints, tail: inTail, changes: inChanges, seq: 7 });
const s0 = st.getSnapshot();
ok("create seq=7", s0.seq === 7);
ok("create 顶/数组冻结", frozen(s0) && frozen(s0.points) && frozen(s0.tail) && frozen(s0.changes));
ok("create 逐点/逐事件冻结",
  s0.points.every(frozen) && s0.tail.every(frozen) && s0.changes.every(frozen));
ok("create 事件嵌套冻结", frozen(s0.changes[0].meta));
ok("create 子对象零共享",
  s0.points[0] !== inPoints[0] && s0.tail[0] !== inTail[0]
  && s0.changes[0] !== inChanges[0] && s0.changes[0].meta !== inChanges[0].meta);
inPoints[0].dl = 999;
inChanges[0].meta.tag = "mutated";
ok("create 后改入参不污染快照", s0.points[0].dl === 1 && s0.changes[0].meta.tag === "a");
s0.points[0].dl = 555;
ok("冻结点写入无效", s0.points[0].dl === 1 && frozen(s0.points[0]));

// B. subscribe + commit: seq+1 / 新快照 / 同一快照派发 / 抛错订阅者异常隔离
const seen = [];
const errors = [];
const origErr = console.error;
console.error = (...args) => errors.push(args);
let boomCalled = false;
st.subscribe((s) => seen.push(["a", s]));
st.subscribe((s) => { boomCalled = true; throw new Error("boom"); });
st.subscribe((s) => seen.push(["c", s]));
const s1 = st.commit({ points: [{ t: 30, dl: 5, up: 6 }], changes: [{ kind: "add", at: 30 }] });
console.error = origErr;
ok("commit seq+1 / 新快照 / getSnapshot 同步",
  s1.seq === 8 && s1 !== s0 && st.getSnapshot() === s1);
ok("commit points/tail/changes 冻结",
  frozen(s1.points) && frozen(s1.tail) && frozen(s1.changes));
ok("commit 逐点/逐事件冻结",
  s1.points.every(frozen) && s1.tail.every(frozen) && s1.changes.every(frozen));
ok("commit 旧快照不变", s0.seq === 7 && s0.points.length === 2 && s0.changes.length === 1
  && JSON.stringify(shape(s0.points)) === "[[10,1,2],[20,3,4]]");
ok("commit 追加点逐位", JSON.stringify(shape(s1.points)) === "[[10,1,2],[20,3,4],[30,5,6]]"
  && JSON.stringify(shape(s1.tail)) === "[[20,3,4],[30,5,6]]");
ok("订阅者收到同一快照且抛错不中断派发", seen.length === 2 && boomCalled
  && seen[0][0] === "a" && seen[0][1] === s1 && seen[1][0] === "c" && seen[1][1] === s1);
ok("订阅抛错统一上报且 commit 不抛", errors.length === 1
  && errors[0][0] === "[QBTrafficStore] subscriber error(s)"
  && errors[0][1][0].message === "boom");

// C. replacePoints/replaceTail 与 changes 累积逐位
const rp = [{ t: 100, dl: 7, up: 8 }];
const rt = [{ t: 100, dl: 7, up: 8 }];
const rc = { kind: "replace", nested: { x: [1, 2] } };
const s2 = st.commit({ replacePoints: rp, replaceTail: rt, changes: [rc] });
ok("replace seq+1 / 新快照", s2.seq === 9 && s2 !== s1 && st.getSnapshot() === s2);
ok("replacePoints 整列替换逐位", JSON.stringify(shape(s2.points)) === "[[100,7,8]]");
ok("replaceTail 整列替换逐位", JSON.stringify(shape(s2.tail)) === "[[100,7,8]]");
ok("changes 累积逐位", s2.changes.length === 3
  && s2.changes[0].kind === "init" && s2.changes[0].meta.tag === "a"
  && s2.changes[1].kind === "add" && s2.changes[1].at === 30
  && s2.changes[2].kind === "replace"
  && s2.changes[2].nested.x[0] === 1 && s2.changes[2].nested.x[1] === 2);
ok("replace 入参零共享 + 深冻结", s2.points[0] !== rp[0] && s2.tail[0] !== rt[0]
  && s2.changes[2] !== rc && s2.changes[2].nested !== rc.nested
  && frozen(s2.points[0]) && frozen(s2.tail[0])
  && frozen(s2.changes[2].nested) && frozen(s2.changes[2].nested.x));
rp[0].dl = 999;
rc.nested.x[0] = 999;
ok("改 replace 入参不污染快照", s2.points[0].dl === 7 && s2.changes[2].nested.x[0] === 1);
const s3 = st.commit({});
ok("空 commit 仍 seq+1 且冻结", s3.seq === 10 && s3 !== s2 && frozen(s3)
  && frozen(s3.points) && frozen(s3.tail) && frozen(s3.changes)
  && JSON.stringify(shape(s3.points)) === "[[100,7,8]]");

// C2. S2d yMax 快照字段: commit 落袋按全列 points × yCap 算, 与旧 chart 扫描逐位等价
const ys = QBTrafficStore.create({ points: [{ t: 10, dl: 2, up: 4 }, { t: 20, dl: 8, up: 6 }] });
const y0 = ys.getSnapshot();
ok("yMax 自动档: 全列峰 8 x 1.05 = 8.4 且随快照冻结", y0.yMax === 8.4 && frozen(y0));
const y1 = ys.commit({ yCap: 120 });
ok("yMax 固定上限保底: max(120, 8.4) = 120, 旧快照不变", y1.yMax === 120 && y0.yMax === 8.4);
const y2 = ys.commit({ points: [{ t: 30, dl: 200, up: 1 }] });
ok("yMax 峰值超上限按峰值: 200 x 1.05 = 210", y2.yMax === 210);
const ysNull = QBTrafficStore.create({ points: [{ t: 1, dl: null, up: 5 }, { t: 2, dl: -3, up: null }] });
ok("yMax null/负值不入扫描: 峰 5 x 1.05 = 5.25", ysNull.getSnapshot().yMax === 5.25);
const ysEmpty = QBTrafficStore.create();
ok("yMax 空列回落 1", ysEmpty.getSnapshot().yMax === 1);
// 逐位对照: 与旧 chart 判定帧 _qbYRange(dmax, cap)[1] 同式(峰需 > 0 才计)
const oldYMax = (pts, cap) => { let dmax = 0;
  for (const p of pts) { if (p.up != null && p.up > dmax) dmax = p.up;
    if (p.dl != null && p.dl > dmax) dmax = p.dl; }
  const peak = dmax > 0 ? dmax : 0; const top = peak > 0 ? peak * 1.05 : 1;
  return cap > 0 ? Math.max(cap, top) : top; };
const yp = [{ t: 1, dl: 37.3, up: 19.7 }, { t: 2, dl: 4, up: 91.1 }, { t: 3, dl: 0, up: null }];
const ysPar = QBTrafficStore.create({ points: yp, yCap: 70 });
ok("yMax 与旧口径逐位等价(cap 低于峰)", ysPar.getSnapshot().yMax === oldYMax(yp, 70));
const ysPar2 = QBTrafficStore.create({ points: yp, yCap: 200 });
ok("yMax 与旧口径逐位等价(cap 高于峰)", ysPar2.getSnapshot().yMax === oldYMax(yp, 200));

// C3. S2d r1-F1: updateConfig 纯配置更新口 —— seq 不 bump(批次5 幂等钥匙), yMax 重算,
//     新冻结快照, getSnapshot 同步, 不派发订阅(配置非数据事件)
const cu = QBTrafficStore.create({ points: [{ t: 1, dl: 2, up: 4 }, { t: 2, dl: 8, up: 6 }], seq: 5 });
const uc0 = cu.getSnapshot();
const seenUc = [];
cu.subscribe((s) => seenUc.push(s));
const uc1 = cu.updateConfig({ yCap: 120 });
ok("updateConfig seq 不变 + 新冻结快照 + getSnapshot 同步",
  uc1.seq === 5 && uc1 !== uc0 && frozen(uc1) && cu.getSnapshot() === uc1);
ok("updateConfig 按新 cap 重算 yMax(max(120,8.4)) + 数据面逐位不变",
  uc1.yMax === 120 && JSON.stringify(shape(uc1.points)) === "[[1,2,4],[2,8,6]]" && frozen(uc1.points));
ok("updateConfig 旧快照不变 + 不派发订阅(配置非数据事件)",
  uc0.seq === 5 && uc0.yMax === 8.4 && seenUc.length === 0);
const uc2 = cu.updateConfig({ yCap: 0 });
ok("updateConfig 回落自动档 yMax=8.4 且 seq 仍 5", uc2.yMax === 8.4 && uc2.seq === 5);
const uc3 = cu.commit({ points: [{ t: 3, dl: 1, up: 1 }] });
ok("updateConfig 后数据 commit 仍 seq+1(幂等钥匙只认数据)", uc3.seq === 6 && seenUc.length === 1);

// D. reconcileGet(S2c-GET 迁入面): k=1 裁尾/尾归并/余量线保留 + k>1 折叠种子, 经 commit 落袋
const rg1 = QBTrafficStore.create();
const get1 = { points: [{ t: 100, dl: 1, up: 2 }, { t: 110, dl: 3, up: 4 }] };
const old1 = [{ t: 70, dl: 9, up: 9 }, { t: 80, dl: 8, up: 8 }, { t: 60, dl: 6, up: 6 }];
const r1 = rg1.reconcileGet(old1, get1, { schema: 2, stride: 1, span_s: 30, interval_s: 10 },
  { tail: [{ t: 105, dl: 5, up: 6 }, { t: 110, dl: 99, up: 99 }, { t: 120, dl: 7, up: 8 }], cap: 10 });
ok("reconcileGet k=1: 裁尾只留 t>cut, 尾点按 ts 回并, 余量线 70 含界保留/60 弃",
  JSON.stringify(shape(r1.points)) === "[[70,9,9],[80,8,8],[100,1,2],[110,3,4],[120,7,8]]"
  && JSON.stringify(shape(r1.tail)) === "[[120,7,8]]" && r1.cut === 110 && r1.base === null);
const c1 = rg1.commit({ replacePoints: r1.points, replaceTail: r1.tail });
ok("reconcileGet k=1 经 commit 落袋逐位/冻结", c1.seq === 1 && frozen(c1.points[0])
  && JSON.stringify(shape(c1.points)) === "[[70,9,9],[80,8,8],[100,1,2],[110,3,4],[120,7,8]]");
const rg2 = QBTrafficStore.create();
const get2 = { points: [{ t: 996, dl: 100, up: 40 }, { t: 1000, dl: 110, up: 45 }, { t: 1004, dl: 150, up: 50 }] };
const r2 = rg2.reconcileGet(null, get2, { schema: 2, stride: 3, sample_interval_s: 2, interval_s: 6 },
  { tail: [{ t: 1006, dl: 130, up: 30 }, { t: 1008, dl: 140, up: 35 }], cap: 10 });
ok("reconcileGet k>1: 折叠种子 + 银行家舍入逐位(143/43), base 为 GET 原列",
  r2.base === get2.points && JSON.stringify(shape(r2.points))
    === "[[996,100,40],[1000,110,45],[1006,143,43],[1008,140,35]]"
  && JSON.stringify(shape(r2.tail)) === "[[1006,130,30],[1008,140,35]]");
const c2 = rg2.commit({ replacePoints: r2.points, replaceTail: r2.tail });
ok("reconcileGet k>1 经 commit 落袋逐位/冻结", c2.seq === 1 && frozen(c2.points)
  && JSON.stringify(shape(c2.points)) === "[[996,100,40],[1000,110,45],[1006,143,43],[1008,140,35]]");
// E. ingestFrame(S2c-SSE 迁入面): 帧数据变换逐点语义 + 入参零共享 + changed/advanced 回执
const ig = QBTrafficStore.create();
const opts1 = { cap: 564, allowMid: true, stride: 1 };
const inP = [{ t: 100, dl: 1, up: 2 }];
const inT = [];
const e1 = ig.ingestFrame(inP, inT, [{ t: 130, dl: 3, up: 4 }], opts1);
ok("ingestFrame 追加: 显示列/尾缓冲同步 + 入参零共享",
  JSON.stringify(shape(e1.points)) === "[[100,1,2],[130,3,4]]"
  && JSON.stringify(shape(e1.tail)) === "[[130,3,4]]"
  && inP.length === 1 && inT.length === 0 && e1.advanced && e1.changed);
const e2 = ig.ingestFrame(e1.points, e1.tail, [{ t: 130, dl: 9, up: 4 }], opts1);
ok("ingestFrame 同 t 尾点替代 + tail 同位改写",
  JSON.stringify(shape(e2.points)) === "[[100,1,2],[130,9,4]]"
  && JSON.stringify(shape(e2.tail)) === "[[130,9,4]]" && e2.advanced);
const e3 = ig.ingestFrame(e2.points, e2.tail, [{ t: 130, dl: 9, up: 4 }], opts1);
ok("ingestFrame 同值重发零变化(advanced/changed=false)",
  !e3.advanced && !e3.changed && e3.points[1].dl === 9);
const e4 = ig.ingestFrame(e3.points, e3.tail, [{ t: 90, dl: 0, up: 0 }], opts1);
ok("ingestFrame 乱序旧点丢弃(不得回退)", !e4.advanced && e4.points[0].t === 100);
const e5 = ig.ingestFrame(e4.points, e4.tail, [{ t: 140, dl: null, up: null }], opts1);
ok("ingestFrame 空值点原样透传", e5.points[2].dl === null && e5.points[2].up === null);
const e6 = ig.ingestFrame(e5.points, e5.tail, [{ t: 130, dl: 30, up: 40 }], opts1);
ok("ingestFrame 中段同 t 改写(allowMid): 显示列原位 + tail 同位",
  e6.points[1].dl === 30 && e6.tail[0].dl === 30 && e6.advanced);
const e7 = ig.ingestFrame(e6.points, e6.tail, [{ t: 130, dl: 99, up: 99 }],
  { cap: 564, allowMid: false, stride: 1 });
ok("ingestFrame allowMid=false 回落: 中段旧点丢弃", !e7.advanced && e7.points[1].dl === 30);
const baseK = [{ t: 1000, dl: 10, up: 5 }, { t: 1004, dl: 20, up: 8 }];
const tailK = [{ t: 1006, dl: 1, up: 1 }, { t: 1008, dl: 2, up: 2 }];
const optsK = { cap: 564, allowMid: true, stride: 3,
  meta: { schema: 2, stride: 3, sample_interval_s: 2, interval_s: 6 }, base: baseK };
const e8 = ig.ingestFrame(baseK, tailK, [{ t: 1000, dl: 70, up: 1 }], optsK);
ok("ingestFrame k>1 无同位 GET 组点修正丢弃(折叠面 provenance 门)",
  !e8.advanced && !e8.changed && e8.points.length === 2 && tailK[0].dl === 1);
const e9 = ig.ingestFrame(baseK, tailK, [{ t: 1006, dl: 80, up: 2 }], optsK);
ok("ingestFrame k>1 尾缓冲同位改写 + 折叠重建(tail 真值入列, 原始样本不直入)",
  e9.advanced && e9.changed && e9.tail[0].dl === 80 && tailK[0].dl === 1
  && e9.points !== baseK && e9.points[1].t === 1006 && e9.points[1].dl === 40
  && !e9.points.some((p) => p.dl === 1));
const trimPts = [{ t: 640, dl: 1, up: 1 }, { t: 730, dl: 2, up: 2 }, { t: 1030, dl: 3, up: 3 }];
const e10 = ig.ingestFrame(trimPts, [], [], { cap: 564, trimS: 360, anchorT: 0 });
ok("ingestFrame 保留窗修剪: 陈旧头剪除, advanced=false/changed=true",
  e10.points.length === 2 && e10.points[0].t === 730 && !e10.advanced && e10.changed);
const e11 = ig.ingestFrame(trimPts, [], [], { cap: 564, trimS: 0, anchorT: 0 });
ok("ingestFrame 隐藏期无修剪门: 列原样零变化", !e11.changed && e11.points.length === 3);

// E. S4 回场语义: 数据层零隐藏门, 隐藏期 commit 照常合并/bump seq(快照渲染节流只在骨架 beat)
global.document = { hidden: true };
const hid = QBTrafficStore.create({ points: [{ t: 10, dl: 1, up: 2 }] });
const hidSnap = hid.commit({ points: [{ t: 20, dl: 3, up: 4 }] });
ok("隐藏期 commit 照常合并 + seq 递增(数据层不读 document.hidden, 推快照由 beat 门控)",
  global.document.hidden === true && hidSnap.seq === 1
  && JSON.stringify(shape(hidSnap.points)) === "[[10,1,2],[20,3,4]]"
  && hid.getSnapshot() === hidSnap);
global.document.hidden = false;
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""

# S5 辉光派生电池: store.fxChanges 真跑(Lv.2/3 尖峰进与 Lv.1 退出各恰一次, 阈值 0.05/0.30 贴边,
# 同 t 幂等, commit 加盖 seq); F8 追加 changes 有界裁剪(N=64/W=600000ms)且不伤派生语义。
_NODE_STORE_FX_PROBE = r"""
const fs = require("fs");
eval(fs.readFileSync(process.argv[1], "utf8"));
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const st = QBTrafficStore.create();
const p = (t, up, dl) => [{ t: t, up: up, dl: dl }];
// 首笔建基线: level 1(无前值), 非尖峰。
let es = st.fxChanges(p(10, 100, 50), 1000);
ok("首笔派生两轨 value 事件且带 fx/at/t/kind", es.length === 2
  && es[0].fx === true && es[0].at === 1000 && es[0].t === 10
  && es[0].kind === "value" && es[0].level === 1);
let s = st.commit({ points: p(10, 100, 50), changes: es });
ok("fx 事件随 commit 落袋且加盖本次 seq", s.changes.length === 2
  && s.changes[0].seq === s.seq && s.changes[1].seq === s.seq
  && Object.isFrozen(s.changes[0]));
// 同 t 改写: 零事件(不二次触发)。
ok("同 t 改写零事件(幂等)", st.fxChanges(p(10, 400, 50), 1100).length === 0);
// F9 中档: up 100 -> 120(d=0.20 >=0.05 且 <0.30) = Lv.2 spike-enter;
// 再 120 -> 122(d≈0.017 <0.05) = Lv.1 spike-exit。阈值贴边逐点钉。
const lvl = QBTrafficStore._qbFxChangeLevel;
ok("_qbFxChangeLevel 阈值贴边(0.05/0.30)", lvl(100, 104) === 1 && lvl(100, 105) === 2
  && lvl(100, 129) === 2 && lvl(100, 130) === 3);
es = st.fxChanges(p(15, 120, 50), 1150);
ok("中档尖峰进入恰一次(up Lv.2 spike-enter)", es.length === 2
  && es[0].kind === "spike-enter" && es[0].level === 2 && es[1].level === 1);
es = st.fxChanges(p(16, 122, 50), 1160);
ok("中档尖峰退出恰一次(up Lv.1 spike-exit)", es.length === 2
  && es[0].kind === "spike-exit" && es[0].level === 1 && es[1].level === 1);
// 尖峰进入: up 122 -> 200(63.9% >= 30%)恰一笔 spike-enter; dl 2% 以下仍 value。
es = st.fxChanges(p(20, 200, 51), 1200);
ok("尖峰进入恰一次(up spike-enter, dl value)", es.length === 2
  && es[0].kind === "spike-enter" && es[0].level === 3
  && es[1].kind === "value" && es[1].level === 1);
s = st.commit({ points: p(20, 200, 51), changes: es });
ok("尖峰进入事件带独立 seq", s.changes[2].seq === s.seq && s.changes[3].seq === s.seq);
// 尖峰退出: up 200 -> 205(2.5% < 5%)恰一笔 spike-exit; 同 t 再读零事件。
es = st.fxChanges(p(30, 205, 51), 1300);
ok("尖峰退出恰一次(up spike-exit)", es.length === 2
  && es[0].kind === "spike-exit" && es[0].level === 1);
ok("尖峰退出后同 t 不重放", st.fxChanges(p(30, 999, 999), 1350).length === 0);
// 真 0 静默: level 0(非尖峰态回零只记 value, 不误报 exit)。
es = st.fxChanges(p(40, 0, 0), 1400);
ok("真 0 静默: 两轨 level 0", es.length === 2
  && es[0].kind === "value" && es[0].level === 0 && es[1].level === 0);
// 非 fx 事件不被加盖(契约逐位不变)。
const plain = QBTrafficStore.create();
const ps = plain.commit({ changes: [{ kind: "add", at: 30 }] });
ok("非 fx 事件保持原样无 seq 加盖", ps.changes[0].seq === undefined);
// F8: commit 裁剪有界(N=64/W=600000ms), 且不伤尖峰进/出成对语义。
{
  const realNow = Date.now;
  let nowMs = 1000000;
  Date.now = () => nowMs;
  try {
    const b = QBTrafficStore.create();
    let bs;
    for (let i = 1; i <= 80; i++) {
      const pts = [{ t: i, up: i === 2 ? 120 : 122, dl: 50 }];
      bs = b.commit({ points: pts, changes: b.fxChanges(pts, nowMs),
        yCap: 0 });
    }
    ok("changes 条数有界(N=64)且窗口外 fx 事件被裁", bs.changes.length === 64
      && bs.changes.length < 160
      && bs.changes.every((e) => e.fx !== true || e.at >= nowMs - 600000));
    const tStore = QBTrafficStore.create();
    const eOld = { fx: true, kind: "value", track: "up", level: 1,
      at: nowMs - 700000, t: 1 };  // 300000 < cutoff 400000
    const eFresh = { fx: true, kind: "value", track: "up", level: 2,
      at: nowMs - 1000, t: 2 };
    const ts = tStore.commit({ changes: [eOld, eFresh] });
    ok("W 窗外旧事件裁掉/窗内新事件保留", ts.changes.length === 1
      && ts.changes[0].at === eFresh.at && ts.changes[0].seq === ts.seq);
    const sx = QBTrafficStore.create();
    const q1 = [{ t: 1, up: 100, dl: 50 }];
    const q2 = [{ t: 2, up: 120, dl: 50 }];
    const q3 = [{ t: 3, up: 122, dl: 50 }];
    let xs = sx.commit({ points: q1, changes: sx.fxChanges(q1, nowMs), yCap: 0 });
    xs = sx.commit({ points: q2, changes: sx.fxChanges(q2, nowMs + 1000), yCap: 0 });
    xs = sx.commit({ points: q3, changes: sx.fxChanges(q3, nowMs + 2000), yCap: 0 });
    ok("裁剪后尖峰进/出仍各恰一次", xs.changes.length === 6
      && xs.changes.filter((e) => e.kind === "spike-enter").length === 1
      && xs.changes.filter((e) => e.kind === "spike-exit").length === 1);
  } finally {
    Date.now = realNow;
  }
}
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_store_fx_change_derivation_battery():
    """S5/F8: store 派生 Lv.2/3 尖峰进与 Lv.1 退出事件(带时间戳), commit 落袋盖 seq;
    同 t 幂等无二次触发; changes 按 N=64/W=600000ms 有界裁剪但进/出成对语义不变。"""
    node = shutil.which("node")
    assert node, "node 不可用: fx 派生电池无静默跳过口径"
    store_path = os.path.join(STATIC_ROOT, "shared", "qb_traffic_store.js")
    proc = subprocess.run(
        [node, "-e", _NODE_STDIN, store_path],
        input=_NODE_STORE_FX_PROBE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"fx 派生 node 电池跑挂: {proc.stderr.strip()}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], \
        f"fx 派生电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"


def test_store_contract_node_battery():
    """node 真跑 store API 契约(create/commit/subscribe/getSnapshot), 无 node 静默跳过口径。"""
    node = shutil.which("node")
    assert node, "node 不可用: store API 契约电池无静默跳过口径"
    store_path = os.path.join(STATIC_ROOT, "shared", "qb_traffic_store.js")
    proc = subprocess.run(
        [node, "-e", _NODE_STDIN, store_path],
        input=_NODE_STORE_CONTRACT_PROBE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"store 契约 node 电池跑挂: {proc.stderr.strip()}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], \
        f"store 契约电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"
