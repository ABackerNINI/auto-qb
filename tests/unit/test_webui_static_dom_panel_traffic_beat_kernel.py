"""test_webui_static_dom_panel_traffic_beat_kernel 测试计划: webui 前端静态守阵: 详情面板 / 弹窗 / 浮层

原 test_webui_static_dom_panel_traffic.py 按域拆分(move-only, 2026-11-27); 测试 ID/名称/断言零变化。

## 测试计划(每个测试函数一条)
- test_frontend_qb_beat_kernel_battery: [S5 守阵] 判定帧 _qbFxTrackNext 接第 4 参(快照派生 level); L0/L1 插值与隐藏期 rAF 冻结保持, beat 拍源不变。 节拍内核 S1 电池 + 接缝静态钉(plan 26-11-12-1139 §03 节奏模型/L0/L1, §06 S1 行; 尾锚显式视口换代 26-11-22-0858; INV-2 拍门 F4 26-11-26-2333) —— node 电池双发(new Function 取出口径): 节奏公式四组(multiplier 1/2/8 与 600s 长窗 -> beat 600/夹顶 1000, 下限 320 与非法 period 防御) + 每拍时间线(impact 0.12/shift=shiftRatio×beat 防御夹取/converge [0,0.6](t=0 起步; impact 窗 shown 已移动 + ease 越界夹取 + I4 单调无 overshoot 全域扫 + 装饰帧保障零 Δ 兜底)/tail=min(period-beat,2000) 封顶非常驻, animEnd<=beat<=1000 全域扫 = I1) + easeOut 三次多项式单调无 overshoot(D9) + 0.75px 最小可见位移规则(短窗播平移/长窗瞬时/0.75 边界/量不到宽瞬时) + L1 双轨独立(上传 Δ=0 恒 Lv.1 下限(F1) + 下载 Lv.3/Δ 分档端点归属 0.005/0.05/0.30/真 0 与缺口轨恒静默/缺参向后兼容/复活轨直落真值/分母可视下限防爆炸/0->0 守卫) + 以显示值接续不回跳(I3) + 锚视口纯函数面 _qbAnchorJudge(J1-J10: 单调锚数据锚 = max(st.anchor,tail) 旧窗响应晚到不回拖/组距标称与名义窗长变化 rewin/INV-2 拍门: 积压格数 cells=ceil(积压/组距) 从实际显示视口锚(anchorHold 优先)起算, <=1 正常 / >=2 一次落地 rewin(J4 恰 2 格 / J7b 恰 4 格 / J7c 跨 4 格同一条路径 —— 无上界两套)/J7d 在途积压按显示位/J8 首拍锚起步/J9-J10 meta 缺席防御/J11 回场首拍 hiddenPhase 翻转单次 rewin)+ _qbAnimAnchorAt(L1-L4: 在途锚现值单点 帧循环与打断续滑共用/clock=0=anchorFrom/clock>=shiftMs 钳 anchorTo/末帧 ulp 吸附/easeOut 特征值 0.875/零 mutate)+ _qbRetainHistory(L5-L7: t<新列头恰等不并入 与 keepLine 含界对称/keepLine 外弃/引用共享/防御空列与新头无 t)+ _qbTrimStaleHead 余量线(L8-L9c: 保留窗 span+margin=2 组距/尾点无 t 不剪/keepS 非法不剪/锚=视口锚优先 领先尾按锚修剪列仍覆盖视口左缘 无锚回落尾/摘要窗内桶数 余量列不计 缺 span_s/旧契约回落全列长) + 调度器面 S0-S20b(S0/S0b 桩忠实性含 redraw(false,true) 不重写 x pending —— 尾锚显式视口依赖此语义/S1-S2 平移全生命周期: 视口落滑动起点=上一收敛视口 左右缘双连续 + 逐帧锚单调不减两缘同步跨度恒名义窗 + 判定帧显式重申覆盖列全宽 auto + 锚记账落位/S3 打断接续 L1 值面 + 积压从在途位重算 >=2 格一次落地整份快照(不逐格)/S4 隐藏暂停恢复(注入 hiddenPhase)/S5 reduce 显式视口一次落笔(旧零 setScale 交 auto 随换代退役)/S6 enabled=false 不短路/S7 零变化拍 fx 在场 + 显式视口照常落笔/S7a 真 0 静默 + 显式视口照常/S7b 尾值不变滚窗平移照播尾点零改写/S8 长窗 gate 拒绝瞬时落地目标锚视口 恰一次 x+y —— 旧 auto 落地面退役 instant/长窗恒定压缩变体随补点退役消失/S9-S9c 换档瞬时(组距标称+名义窗长变化)/积压 7 格 rewin/恰 2 格一次落地到最新尾(不逐格)/S10 销毁终止/S11 rescale 显式视口重申锚不动/S12-S12f 零变化拍族(连拍/活动 fx/静态 fx/lead 加亮/判据分支钉面): S12-S12b 显式视口每拍同值落笔 + S12c 活动 fx 零变化拍循环止于动画活动窗(fxEndMs = beat×_QB_FX_PART_RATIO = 550 < animEndMs 600 —— 装饰帧保障窗尽即收敛, animEnd 尾段空转帧根除, 装饰帧保障 redraw 在场 = 动画被服务 D7)/S12d 静态 fx(impact=0 + neon/粒子/束/切片门全关, _qbFxBurstAnimated 判据 false)fxEndMs=0 首帧即收敛循环即退 + cfg.tail 开下次区衔接照常入 tail 相位(巡回光点动画保留 D7)+ S12e dual=lead+impact=0+neon/粒子/束/切片门全关(评审 r1-F1: 锚钩子从属轨末段加亮不挂 imp/neon 门)fxEndMs=550 锚钩子加亮动画被服务 D7 —— 判据镜像补 _qbDrawFxAnchor 分支, 漏镜像首帧收砍淡出动效)/S12f 判据切片(glitch)/粒子/扫描束三分支变异钉面(评审 r4-F12:三 cfg 变体各仅对应分支成立, fxEndMs=550 缺分支即误落 0 静态误判砍动效 D7)/S13-S13b 悬停读数面/S14 零位移打断续滑全链(在途锚直读 零回跳 —— 旧 _qbInheritedViewport 公式重建退役)/S15 真滚动打断积压从在途位重算 >=2 格一次落地到最新尾/S16 rewin 打断瞬时落地新窗长锚视口/S17 单调锚尾回退不回拖/S18 instant 档瞬时落地目标锚视口 恒定压缩变体随补点退役消失/S19 建图拍底座 anchor=列尾真值 step=meta 组距标称 span=meta 名义窗长 + 建图初始视口播种 [锚-span,锚] 免首绘 auto 全列宽闪帧/S20b 余量列变异盲区封堵: 列含余量点 setData 的列全宽 auto 必须被判定帧显式重申覆盖 判定帧 setScale("x") 行删除即红 —— 其余场景列恒真值无余量 auto 与锚视口同形拦不住/S20c 余量持峰: 余量列含真实峰值点 判定帧 y 成对钉 终态 y == 全列钉值且动画期零泵动(判定帧/L0 帧 setScale("y") 行删除即红); 自发起拍柄桩 = 手动触发定时器队列, 挂起不触发即无副作用) + 接缝静态钉 a-k(a 快路纯 setData 三列原样落袋->同帧 _qbBeatStart 补点构造/继承捕获退役/b 判定帧显式视口无条件落笔 vAnchor-j.span + y 成对钉(F5-2 契约适配 26-11-29: 判定帧钉值 = 本拍显示档 yMaxBeat —— L1 收敛在途拍保持上拍显示档 st.yMax 记账不与值改写同拍抢跑, 真值判定帧即落拍钉真值档; 行为面 = gate 电池 G13)+ 帧循环 anchor=a-_qbAnimAnchorAt(a) 单锚位守卫 + min=anchor-a.span max=anchor + y 成对 + 纯数值收敛帧先钉 y 再 redraw + yMax 全列扫描 + 收敛帧只留 redraw(false,true)+锚同步+tail 相位(不写 data/scales/y 档 —— S3 一拍一次落地)/c 右缘刻位过滤+标签逐帧现算+tick freeze 退役/d reduce 读有效值单点/d2 F5-3 GET 换列重基单柄(判定帧双轨推进 _qbFxTrackNext(swapped ? null : ...) + swap 标记消费即清 stQ.swap=false + 置位面 _qbStreamOnLoad st.swap=true —— 旧 shown 不跨换列写进新列尾, S4-1; 行为面 = gate 电池 G14)/e destroy 先 cancel/f beat 展示值复用单点/g BOM 纪律/h I3 反向钉/i tooltip 读数面接缝/j rescale 收口 setData 后 x 重申 + y 成对钉(y 紧跟 x, 按新 cap 全列重算 yMax, 钉 b 同款成对形态; F5-2: 重排显式换档 st.yMax 记账同步)/k 尾锚反向钉: 退役件 _qbRollJudge/_qbPadTailColumns/_qbInheritedViewport/_qbBeatVpRem/_qbPad 剥注释全文件零残留 + _qbAnchorJudge 单点消费 + st.anchor/step/span 记账 + 悬停索引直通 + yMax 全列 + anchorPrev/disp 单点 + 历史保留合并单点; 取数窗口分量钉在 wiring 电池; INV-2 场景行为电池(红绿双验)单列 beat_gate 电池 —— 场景枚举/检查点计数/红绿口径单点 = 该文件 docstring 测试计划, 此处不枚举免两处维护)。评审 r2-F5: 调度器 fireTimer 由直调 _qbBeatStart 改为真 _qbChartBeat(桩 store 快照/seq 记账), S3/S9c/S15 一次落地全走真路径不弱化。无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)
S2 守阵降级(26-12-09-0651): 旧路径断言仅为夹具/回归面, 非症状已修证明; 禁止清单见 test_webui_static_dom_panel_traffic_beat_gate._OLD_PATH_BAN。
- test_f2_rev_stamp_and_f4_snapshot_truth: F2 响应式版本戳每拍 store.commit 递增且四个读快照 computed 依赖它; F4 快照 points 与 d.points 分叉时 _qbHoverOf/摄取输入取快照真值(node 行为电池 + 静态钉)。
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

# 节拍内核 node 电池(S1, plan 26-11-12-1139 §03 节奏模型/L0/L1): 公式/时间线/easeOut/状态机/
# 0.75px 规则真跑; _qbTrimStaleHead 迁 qb_traffic_store.js 后同序先 eval store 再 eval chart。
# new Function 取出口径(模块级 const 不随 sloppy eval 外泄, 同 _NODE_QB_FX_PROBE);
# 无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。
_NODE_QB_BEAT_PROBE = r"""
const fs = require("fs");
global.window = {};
// 同序求值: 先 qb_traffic_store.js(纯函数单点), 再 qb_traffic_chart.js(节拍内核)
const src = fs.readFileSync(process.argv[1], "utf8") + "\n" + fs.readFileSync(process.argv[2], "utf8");
const {
  _qbBeatMs, _qbBeatTimeline, _qbFxEaseOut, _qbFxCellPx, _qbFxShouldShift,
  _qbFxLevel, _qbFxTrackNext, _qbFxShown, _qbAnchorJudge, _qbAnimAnchorAt, _qbFxShiftGate,
  _qbRetainHistory, _qbTrimStaleHead, _qbDropRightEdgeSplits, _QB_X_SPLIT_EPS,
} = new Function(src + "\nreturn { _qbBeatMs, _qbBeatTimeline, _qbFxEaseOut, _qbFxCellPx,"
  + " _qbFxShouldShift, _qbFxLevel, _qbFxTrackNext, _qbFxShown, _qbAnchorJudge, _qbAnimAnchorAt,"
  + " _qbFxShiftGate, _qbRetainHistory, _qbTrimStaleHead, _qbDropRightEdgeSplits, _QB_X_SPLIT_EPS };")();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const close = (a, b, eps) => Math.abs(a - b) <= (eps === undefined ? 1e-9 : eps);
// —— A. 节奏公式四组(I1/I2, §03 自适应示例表: multiplier 1/2/8 与 600s 长窗) ——
ok("multiplier=1 (period 1.5s) -> beat 600ms", _qbBeatMs(1500) === 600);
ok("multiplier=2 (period 3s) -> beat 夹顶 1000ms", _qbBeatMs(3000) === 1000);
ok("multiplier=8 (period 12s) -> beat 夹顶 1000ms", _qbBeatMs(12000) === 1000);
ok("600s 长窗 -> beat 夹顶 1000ms", _qbBeatMs(600000) === 1000);
ok("beat 下限 320(period 800ms)", _qbBeatMs(800) === 320);
ok("period 非法(NaN/0/负)回落下限 320", _qbBeatMs(NaN) === 320 && _qbBeatMs(0) === 320 && _qbBeatMs(-5) === 320);
// —— B. 每拍时间线(§03 公式代码块: impact 0.12 / shift=shiftRatio×beat / converge [0,0.6]
//       (t=0 起步 —— B5/D1, 旧 [0.12,0.6] 退役) / tail = min(period-beat, 2000) 封顶非常驻) ——
let tl = _qbBeatTimeline(1500, 0.6);
ok("1.5s 拍: beat 600 / impact 72 / shift 360", tl.beat === 600 && close(tl.impactMs, 72) && close(tl.shiftMs, 360));
ok("1.5s 拍: 收敛窗 360ms(0-0.6 beat, t=0 起步), animEnd=540(2026-12-11 粒子窗 0.9 覆盖; <=beat 不变)",
  close(tl.convergeMs, 360) && close(tl.animEndMs, 540));
ok("1.5s 拍: 次区 tail 900ms", tl.tailMs === 900);
tl = _qbBeatTimeline(3000, 0.6);
ok("3s 拍: beat 夹顶 1000 / impact 120 / shift 600", tl.beat === 1000 && close(tl.impactMs, 120) && close(tl.shiftMs, 600));
tl = _qbBeatTimeline(12000, 0.6);
ok("12s 拍: tail 封顶 2000(绝不常驻)", tl.tailMs === 2000 && tl.beat === 1000);
tl = _qbBeatTimeline(600000, 0.6);
ok("600s 长窗: tail 2000 / beat 1000 / period 夹取保持", tl.tailMs === 2000 && tl.beat === 1000 && tl.period === 600000);
ok("timeline period 下限夹取(800 -> 1500)", _qbBeatTimeline(800, 0.6).period === 1500);
ok("animEnd <= beat <= 1000(I1 真值落地保证; period x shiftRatio 全域扫)", (() => {
  for (const period of [1500, 3000, 12000, 600000]) {
    for (const sr of [0.2, 0.6, 1]) {
      const t = _qbBeatTimeline(period, sr);
      if (!(t.animEndMs <= t.beat + 1e-9 && t.beat <= 1000)) return false;
    }
  }
  return true;
})());
ok("shiftRatio 防御夹取(0 与越下界钳 0.2/越上界钳 1/缺省 undefined 回落 0.6)", _qbBeatTimeline(3000, 0).shiftMs === 200
  && _qbBeatTimeline(3000, 0.05).shiftMs === 200 && _qbBeatTimeline(3000, 5).shiftMs === 1000
  && _qbBeatTimeline(3000, undefined).shiftMs === 600);
// —— C. easeOut(D9: 三次多项式, 严格单调无 overshoot, 值域 [0,1]) ——
ok("端点 f(0)=0 f(1)=1; 越界夹取 f(-1)=0 f(2)=1", _qbFxEaseOut(0) === 0 && _qbFxEaseOut(1) === 1
  && _qbFxEaseOut(-1) === 0 && _qbFxEaseOut(2) === 1);
ok("f(0.5)=0.875(三次多项式特征值)", close(_qbFxEaseOut(0.5), 0.875));
ok("1000 采样单调不减且恒在 [0,1]", (() => {
  let prev = -1;
  for (let i = 0; i <= 1000; i++) {
    const v = _qbFxEaseOut(i / 1000);
    if (v < prev || v < 0 || v > 1) return false;
    prev = v;
  }
  return true;
})());
// —— D. 0.75px 最小可见位移规则(单格像素 = 绘图宽/点数) ——
ok("短窗 40 点/800px = 20px/格 -> 播 L0 过渡", _qbFxCellPx(800, 40) === 20 && _qbFxShouldShift(20));
ok("长序列 2880 点/800px ~ 0.28px/格(旧 24h 形, F1 后生产不可达, 保留为内核行为钉) -> 瞬时落地", _qbFxCellPx(800, 2880) < 0.75
  && !_qbFxShouldShift(_qbFxCellPx(800, 2880)));
ok("边界 0.75px 恰好可播(>= 判据)", _qbFxShouldShift(0.75) && !_qbFxShouldShift(0.749));
ok("量不到宽/零点数 -> 瞬时(宁可不动画不可错动画)", !_qbFxShouldShift(_qbFxCellPx(0, 40))
  && !_qbFxShouldShift(_qbFxCellPx(800, 0)));
// —— E. L1 双轨独立(上传 Δ=0 恒 Lv.1 下限(F1: 值>0) + 下载 Lv.3 各自正确, 互不串味 —— I10/D2) ——
let up = _qbFxTrackNext({ prev: 100, target: 100, shown: 100, delta: 0, level: 0, live: true }, 100, 2);
let dl = _qbFxTrackNext({ prev: 50, target: 50, shown: 50, delta: 0, level: 0, live: true }, 100, 2);
ok("上传 Δ=0(值>0) -> Lv.1(F1 活跃轨恒 >=1 下限, 不再整段静默)", up.live && up.delta === 0 && up.level === 1);
ok("下载 50->100(delta=1.0) -> Lv.3", dl.level === 3 && close(dl.delta, 1) && dl.live);
ok("两轨 prev/shown 各自接续不串味", up.prev === 100 && up.shown === 100 && dl.prev === 50 && dl.shown === 50);
// —— F. Δ 分档阈值(0.005 静默线 / 0.05 / 0.30; 端点归属: >=0.005 起 Lv.1, >=0.05 起 Lv.2, >=0.3 Lv.3) ——
// F1(plan 26-11-14-1313): 值>0 的活跃轨恒 >=Lv.1(下限), 分档上限语义不变; 真 0(target==0)
// 与缺口轨(live=false)维持 Lv.0 静默。
const lvl = (prev, target, fl) => _qbFxTrackNext({ shown: prev }, target, fl === undefined ? 1 : fl).level;
ok("值>0 且 Δ<0.5% -> Lv.1(F1 下限; 旧静默线只降档不再归零)", lvl(1000, 1004.9) === 1);
ok("Δ=0.5% -> Lv.1", lvl(1000, 1005) === 1);
ok("Δ<5% Lv.1", lvl(1000, 1049.9) === 1);
ok("Δ=5% -> Lv.2", lvl(1000, 1050) === 2);
ok("Δ<30% Lv.2", lvl(1000, 1299.9) === 2);
ok("Δ=30% -> Lv.3", lvl(1000, 1300) === 3);
ok("真 0(target==0)恒 level 0(零流量静默 —— D2/A3; Δ 大也不升档)",
  _qbFxLevel(9, true, 0) === 0 && lvl(1000, 0) === 0 && _qbFxLevel(0.001, true, 0) === 0);
ok("live=false 恒 level 0(缺口轨静默; target 参不参与缺口判定)",
  _qbFxLevel(9, false) === 0 && _qbFxLevel(0.9, false, 100) === 0);
ok("target 缺参(旧 2 参调用形态)不炸且按 delta 分档(向后兼容 —— 缺参无值可判, 不吃 F1 下限)",
  _qbFxLevel(0.5, true) === 3 && _qbFxLevel(0.001, true) === 0);
// —— G. 缺口轨(live=false)与复活轨(D4/I10: 单列 null 该轨断线不插值, 另一轨照常) ——
let dead = _qbFxTrackNext({ prev: 42, target: 42, shown: 42, delta: 0, level: 1, live: true }, null, 2);
ok("尾桶 null -> 轨死: live=false/level 0/shown null(不插值)", !dead.live && dead.level === 0
  && dead.shown === null && dead.prev === null);
let rev = _qbFxTrackNext({ prev: null, target: null, shown: null, delta: 0, level: 0, live: false }, 500, 2);
ok("复活轨: 无从接续直落真值(不造 0->500 斜坡撒谎, delta=0 零插值), 值>0 恒 >=Lv.1(F1 下限 —— 复活即活跃轨)",
  rev.live && rev.prev === 500 && rev.shown === 500 && rev.delta === 0 && rev.level === 1);
// —— H. 分母可视下限(防 prev≈0 相对爆炸)与 0->0 守卫 ——
let tiny = _qbFxTrackNext({ shown: 0 }, 1, 2);
ok("prev=0: 分母=max(0,floor)=2, delta 有界(0.5)", close(tiny.delta, 0.5) && tiny.level === 3);
let zero = _qbFxTrackNext({ shown: 0 }, 0, 0);
ok("0->0: 分母 0 守卫 delta=0 -> level 0(零流量静默)", zero.delta === 0 && zero.level === 0 && zero.live);
// —— I. 以显示值接续不回跳(I3): 打断中值作为下一拍 prev, 收敛序列单调落在 [prev, target] ——
const seq = (prevShown, target, p) => _qbFxShown(_qbFxTrackNext({ shown: prevShown }, target, 0.01), p);
ok("上拍打断在 0.7, 新拍 target 1.0: prev=0.7 接续(禁止回跳)", _qbFxTrackNext({ shown: 0.7 }, 1.0, 0.01).prev === 0.7);
ok("上行收敛单调不回跳不越界(0.7 -> 1.0, 终点恰真值)", (() => {
  let prev = -1;
  for (let i = 0; i <= 100; i++) {
    const v = seq(0.7, 1.0, i / 100);
    if (v < prev - 1e-12 || v < 0.7 - 1e-12 || v > 1.0 + 1e-12) return false;
    prev = v;
  }
  return close(seq(0.7, 1.0, 0), 0.7) && close(seq(0.7, 1.0, 1), 1.0);
})());
ok("下行收敛同样单调(0.7 -> 0.3, 不回跳不上穿)", (() => {
  let prev = 2;
  for (let i = 0; i <= 100; i++) {
    const v = seq(0.7, 0.3, i / 100);
    if (v > prev + 1e-12 || v < 0.3 - 1e-12 || v > 0.7 + 1e-12) return false;
    prev = v;
  }
  return true;
})());
ok("收敛终点恒为真值(shown(p=1) === target)", close(seq(0.7, 1.0, 1), 1.0) && close(seq(10, 20, 1), 20));
// —— I-bis. converge 起步 t=0(模板保真二轮 S5/B5/D1): p=clock/convergeMs(convergeMs=0.6×beat),
//      impact 窗不再钉 prev; ease 越界夹取保留; I4 单调无 overshoot 全域扫(含 p>1 段) ——
ok("I-bis t=0 起步: convergeMs=0.6×beat(非 0.48), clock=0 shown=prev 但 clock>0 立即离开 prev", (() => {
  const tl = _qbBeatTimeline(1500, 0.6);   // beat 600, impact 72
  if (!close(tl.convergeMs, 360)) return false;
  const tr = _qbFxTrackNext({ shown: 10 }, 30, 1);
  const shownAt = (clock) => _qbFxShown(tr, clock / tl.convergeMs);
  return close(shownAt(0), 10) && shownAt(50) > 10 && shownAt(50) < 30;
})());
ok("I-bis impact 窗内(clock=0.06×beat<impact 0.12×beat)shown 已移动, 不再钉 prev", (() => {
  const tl = _qbBeatTimeline(3000, 0.6);   // beat 1000, impact 120
  const tr = _qbFxTrackNext({ shown: 10 }, 30, 1);
  const v = _qbFxShown(tr, 60 / tl.convergeMs);   // 60ms 在 impact 窗内
  return v > 10 && v < 30 && tl.impactMs === 120;
})());
ok("I-bis ease 越界夹取(p>1 shown=target, p=0 shown=prev)且无 overshoot", (() => {
  const tl = _qbBeatTimeline(1500, 0.6);
  const tr = _qbFxTrackNext({ shown: 10 }, 30, 1);
  return close(_qbFxShown(tr, (tl.convergeMs + 100) / tl.convergeMs), 30)
    && close(_qbFxShown(tr, 0), 10);
})());
ok("I-bis I4 单调无 overshoot 全域扫(clock 0..1.2×beat 含 p>1 段, 上行+下行恒在 [prev,target])", (() => {
  const tl = _qbBeatTimeline(1500, 0.6);
  for (const [a, b] of [[10, 30], [30, 10]]) {
    const tr = _qbFxTrackNext({ shown: a }, b, 1);
    let prev = a;
    for (let clock = 0; clock <= tl.beat * 1.2; clock += 5) {
      const v = _qbFxShown(tr, clock / tl.convergeMs);
      if ((b > a ? v < prev - 1e-12 : v > prev + 1e-12)
        || v < Math.min(a, b) - 1e-12 || v > Math.max(a, b) + 1e-12) return false;
      prev = v;
    }
  }
  return true;
})());
// —— J. 锚视口判定单点(计划 26-11-22-0858 换代 + INV-2 拍门 F4, plan 26-11-26-2333;
//        旧 _qbRollJudge/_qbPadTailColumns 退役; F3 后逐格拆步整条删除) ——
// 判据: anchor = max(st.anchor, tail)(单调 —— 旧窗响应晚到不回拖, 恒对齐最新尾点); 组距标称/
// 名义窗长变化 或 积压 >= 2 格 -> rewin 一次落地整份快照(不逐格追平 —— 积压同拍归零);
// 一格位移拍 slide。cells = ceil(积压/组距), 积压从实际显示视口锚起算(诊断面)。
{
  const st0 = { anchor: 1000, step: 1.5, span: 60 };
  ok("J1 锚滑动拍: anchor=max(1000,1001.5)=1001.5 / delta=1.5 / slide / 不 rewin",
    (() => { const j = _qbAnchorJudge(st0, 1001.5, 1.5, 60);
      return j.anchor === 1001.5 && j.delta === 1.5 && j.slide === true && j.rewin === false
        && j.step === 1.5 && j.span === 60 && j.cells === 1
        && j.from === 1000; })());
  ok("J2 锚单调(尾回退不回拖 —— 旧窗响应晚到与取数窗口分量构成双防线): anchor 恒 1000 / 零位移",
    (() => { const j = _qbAnchorJudge(st0, 999, 1.5, 60);
      return j.anchor === 1000 && j.delta === 0 && j.slide === false && j.rewin === false
        && j.cells === 0; })());
  ok("J3 积压 7 格(delta 10, cells=ceil(10/1.5)=7) -> rewin 一次落地(缺口折叠多格补拍/停摆"
    + "补齐不逐格追平; 旧「> 2 组距滚动域」判据退役)",
    (() => { const j = _qbAnchorJudge(st0, 1010, 1.5, 60);
      return j.rewin === true && !j.slide && j.anchor === 1010 && j.cells === 7; })());
  ok("J4 恰 2 格(delta=3 = 2x step, cells=2)一次落地: rewin 不 slide / 目标直接对齐尾点"
    + "(anchor = 1003, delta = 3 —— 积压同拍归零, 旧「拆两拍各钳一格」逐格追平整条删除)",
    (() => { const j = _qbAnchorJudge(st0, 1003, 1.5, 60);
      return j.rewin && !j.slide && j.cells === 2 && j.anchor === 1003 && j.delta === 3; })());
  ok("J5 组距标称变化 -> rewin(换窗/采样档变更/分组口径上调)",
    (() => { const j = _qbAnchorJudge(st0, 1001.5, 3, 60); return j.rewin === true && j.step === 3; })());
  ok("J6 名义窗长变化 -> rewin(换窗跨段)",
    (() => { const j = _qbAnchorJudge(st0, 1001.5, 1.5, 300); return j.rewin === true && j.span === 300; })());
  ok("J7a 积压 3.1 格非整格(cells=ceil(3.1/1.5)=3)一次落地: rewin / 目标对齐尾点",
    (() => { const j = _qbAnchorJudge(st0, 1003.1, 1.5, 60);
      return j.rewin === true && j.cells === 3 && j.anchor === 1003.1
        && close(j.delta, 3.1, 1e-9); })());
  ok("J7b 恰 4 格(delta=6.0, cells=4)一次落地(阈值只剩 2 格下界 —— 无 4 格上界)",
    (() => { const j = _qbAnchorJudge(st0, 1006, 1.5, 60);
      return j.rewin === true && j.cells === 4 && j.anchor === 1006; })());
  ok("J7c 积压跨 4 格(delta=6.1, cells=5)同一条一次落地路径(不保留 >4 另一套)",
    (() => { const j = _qbAnchorJudge(st0, 1006.1, 1.5, 60);
      return j.rewin === true && j.cells === 5 && j.anchor === 1006.1; })());
  ok("J7d 在途积压按显示位起算(anchorHold 捕获位优先于记账锚): 滑动中段打断, 积压从 hold 算",
    (() => { const j = _qbAnchorJudge(st0, 1010, 1.5, 60, 1005);
      return j.cells === 4 && j.from === 1005
        && j.rewin === true && j.anchor === 1010; })());
  ok("J8 首拍(st 无 anchor 记账): anchor=tail / delta=0 / 不滑不换档(建图锚起步)",
    (() => { const j = _qbAnchorJudge(null, 1000, 1.5, 60);
      return j.anchor === 1000 && j.delta === 0 && !j.slide && !j.rewin && j.cells === 0; })());
  ok("J9 meta 缺席防御: step/span 回落 st 记账(判据照常)",
    (() => { const j = _qbAnchorJudge(st0, 1001.5, NaN, NaN);
      return j.step === 1.5 && j.span === 60 && j.slide === true; })());
  ok("J10 全缺参防御: step/span 恒 0(调用方退 auto, 不动画)",
    (() => { const j = _qbAnchorJudge({ anchor: 1000, step: 0, span: 0 }, 1001.5, 0, 0);
      return j.step === 0 && j.span === 0; })());
  ok("J11 纯函数 force 入参(S6 生产恒传 false, 回场由 hiddenPhase 驱动): 2 格积压强制一次 rewin 到尾(单次切换, 不逐格)",
    (() => { const j = _qbAnchorJudge(st0, 1003, 1.5, 60, undefined, true);
      return j.rewin === true && j.cells === 2 && j.slide === false
        && j.anchor === 1003; })());
}
// —— K. x 轴右缘刻位过滤(issue 26-11-17-0936 第三次纠正, 模块级纯函数真跑) ——
{
  const max = 1794896895;   // 5s 整点, 1.5s 桶网格可精确落在其上
  const eps = _QB_X_SPLIT_EPS(max);
  ok("K1 eps 口径: max(1e-9, |vMax|×1e-12), 小域走绝对下限",
    close(eps, max * 1e-12, 1e-18) && _QB_X_SPLIT_EPS(0) === 1e-9
    && _QB_X_SPLIT_EPS(1e-6) === 1e-9);
  // 复刻 vendor $e: 固定 5s 网格, 把 <= vMax 的刻位全算进来(含恰好压在 vMax 的那一条)
  const gridGen = (u, i, min, mx) => {
    const out = [];
    for (let v = Math.ceil(min / 5) * 5; v <= mx; v += 5) out.push(v);
    return out;
  };
  const wrapped = _qbDropRightEdgeSplits(gridGen);
  const interior = [max - 10, max - 5];
  ok("K2 右缘整点被丢, 内部刻位全留(最右纵线不随 vMax 压整点进出)",
    JSON.stringify(wrapped(null, 0, max - 10, max, [], 0, false))
      === JSON.stringify(interior));
  ok("K3 vMax 未压整点时不过滤(vMax 与整点差 > eps)",
    JSON.stringify(wrapped(null, 0, max - 10, max + 1.5 - 1e-3, [], 0, false))
      === JSON.stringify([...interior, max]));
  ok("K4 eps 内微越界也丢(钳零后 1e-3 秒级残差不回潮)",
    JSON.stringify(wrapped(null, 0, max - 10, max + eps / 2, [], 0, false))
      === JSON.stringify(interior));
  ok("K5 透传生成器全部实参 + 返回新数组(不改生成器原结果)",
    (() => {
      const seen = [];
      const ret = [max];
      const spy = function () { seen.push([...arguments]); return ret; };
      const out = _qbDropRightEdgeSplits(spy)("u", 3, 0, max, [1, 5], 2, true);
      return out !== ret && seen.length === 1 && seen[0][0] === "u" && seen[0][1] === 3
        && seen[0][4][1] === 5 && seen[0][5] === 2 && seen[0][6] === true && out.length === 0;
    })());
  ok("K6 生成器返回 null 时回落空数组(不抛)",
    Array.isArray(_qbDropRightEdgeSplits(() => null)(null, 0, 0, max, [], 0, false))
    && _qbDropRightEdgeSplits(() => null)(null, 0, 0, max, [], 0, false).length === 0);
}
// —— L. 在途锚现值 + 历史保留合并 + 余量修剪(尾锚显式视口纯函数面, 计划 26-11-22-0858;
//       旧 _qbBeatVpRem/_qbInheritedViewport 打断继承重建随三不变量退役) ——
{
  const mkAnim = (over) => Object.assign({ needsShift: true, clock: 0, preview: undefined,
    anchorFrom: 1000, anchorTo: 1030, tl: { shiftMs: 600 } }, over || {});
  ok("L1 在途锚: clock=0 = anchorFrom(滑动起点), clock>=shiftMs = anchorTo(目标), [from,to] 单调",
    _qbAnimAnchorAt(mkAnim({ clock: 0 })) === 1000
    && _qbAnimAnchorAt(mkAnim({ clock: 600 })) === 1030
    && _qbAnimAnchorAt(mkAnim({ clock: 5000 })) === 1030
    && (() => { let prev = 999; for (let c = 0; c <= 600; c += 25) {
      const v = _qbAnimAnchorAt(mkAnim({ clock: c }));
      if (!(v >= prev && v <= 1030)) return false; prev = v; } return true; })());
  ok("L2 末帧吸附(clock=599: rem 约 1e-6 < 1e-3 阈值 -> 恰 anchorTo —— issue 26-11-17-0936 口径)",
    _qbAnimAnchorAt(mkAnim({ clock: 599 })) === 1030);
  ok("L3 中段 easeOut 三次曲线特征值(clock=300: e=0.875 -> 锚 = 1000 + 30x0.875)",
    Math.abs(_qbAnimAnchorAt(mkAnim({ clock: 300 })) - (1000 + 30 * 0.875)) < 1e-9);
  ok("L4 纯函数: anim 零 mutate(打断续滑捕获不得污染在途拍状态面)",
    (() => { const a = mkAnim({ clock: 200 }); const snap = JSON.stringify(a);
      _qbAnimAnchorAt(a); return JSON.stringify(a) === snap; })());
  // 历史保留合并(GET 落地清空余量列 -> 旧列真值点回填左缘裁剪数据; F5 补点携带的数据层等价替代)
  const newPts = [{ t: 1100, up: 1, dl: 2 }, { t: 1101.5, up: 1, dl: 2 }];
  const oldPts = [{ t: 1094, up: 1, dl: 2 }, { t: 1096, up: 1, dl: 2 }, { t: 1097.5, up: 1, dl: 2 }, { t: 1099, up: 1, dl: 2 }, { t: 1100, up: 1, dl: 2 }];
  ok("L5 保留合并: t < 新列头(1100, 恰等不并入 —— 与 keepLine 含界 >= 对称)且 >= 余量线(1096)"
    + "的真值点并入, 升序不破",
    (() => { const r = _qbRetainHistory(oldPts, newPts, 1096);
      return r.length === 3 && r[0].t === 1096 && r[2].t === 1099; })());
  ok("L6 保留线外旧点弃(1094 < 1096)且引用共享(点 dict 只读直传)",
    (() => { const r = _qbRetainHistory(oldPts, newPts, 1096); return r[0] === oldPts[1]; })());
  ok("L7 防御: 旧列空/新列空/null/新头无 t -> 空数组(调用方 concat 零操作)",
    _qbRetainHistory([], newPts, 1096).length === 0 && _qbRetainHistory(oldPts, [], 1096).length === 0
    && _qbRetainHistory(null, newPts, 1096).length === 0
    && _qbRetainHistory(oldPts, [{ up: 1 }], 1096).length === 0);
  // 余量修剪(列不变量: [anchor − (span+margin), anchor], margin = 2 组距; 修剪线视口锚优先、
  // 尾点回落 —— 左缘裁剪数据面)
  const pts = Array.from({ length: 45 }, (_, i) => ({ t: 1000 + i * 1.5, up: 1, dl: 2 }));
  const kept = _qbTrimStaleHead(pts, 60 + 3);   // tail=1066, 线=1003 -> 剪 2 点(1000/1001.5)
  ok("L8 余量修剪: 保留窗 = span+margin(63s) -> 列首 1003, 窗内点全留",
    kept.length === 43 && kept[0].t === 1003 && kept[kept.length - 1].t === 1066);
  ok("L9 防线: 尾点无 t 不剪 / keepS 非法不剪(调用方门已滤, 纯函数面零假设)",
    _qbTrimStaleHead([{ up: 1 }], 60).length === 1 && _qbTrimStaleHead(pts, 0) === pts);
  ok("L9b 锚优先: anchorT 领先尾时修剪线按锚(列仍覆盖视口左缘 —— G-B 防回潮; 锚=尾时同形)",
    (() => {
      const ptsA = Array.from({ length: 45 }, (_, i) => ({ t: 1000 + i * 1.5, up: 1, dl: 2 }));
      // 锚 1080 领先尾 1066: 线 = 1080 − 63 = 1017 -> 保留 t >= 1017: 列首 1018(首格 1016.5
      // 落线外), 33 点; 无锚回落尾 1066 -> 线 1003 -> 列首 1003, 43 点
      const keptA = _qbTrimStaleHead(ptsA, 63, 1080);
      return keptA.length === 33 && keptA[0].t === 1018
        && _qbTrimStaleHead(ptsA, 63).length === 43;  // 无锚回落尾 1066 -> 线 1003 -> 列首 1003
    })());

}
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""

# 节拍调度器行为面 node 电池(S1): 真 mixin 方法 + 桩 uPlot 域对象 + 假 rAF/performance 时钟,
# 逐帧断言判定帧语义(起拍摆回/单调收敛/打断接续/隐藏暂停/reduce 短路/0.75px/跨窗/销毁终止)。
# 无 node 静默跳过(同 _NODE_QB_TRAFFIC_PROBE 口径)。
_NODE_QB_BEAT_SCHED_PROBE = r"""
const fs = require("fs");
global.window = {};
// 同序求值: 先 qb_traffic_store.js(纯函数单点), 再 qb_traffic_chart.js(节拍内核)
const src = fs.readFileSync(process.argv[1], "utf8") + "\n" + fs.readFileSync(process.argv[2], "utf8");
const { methods, _qbAnimAnchorAt } = new Function(src
  + "\nreturn { methods: window.AQB_QB_TRAFFIC.methods, _qbAnimAnchorAt: _qbAnimAnchorAt };")();
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const close_ = (a, b) => Math.abs(a - b) < 1e-9;
// —— 桩环境: 假 rAF 队列 + 可拨动的毫秒时钟 + 可开关的页面可见性 ——
let rafId = 0;
const rafMap = new Map();
global.requestAnimationFrame = (cb) => { rafMap.set(++rafId, cb); return rafId; };
global.cancelAnimationFrame = (id) => { rafMap.delete(id); };
/* S4 单一拍源: 生产已无 catchArm/setTimeout 自发起拍柄 —— 定时器桩保留仅为证明零挂柄,
 * fireTimer = 「下一笔新提交(new seq)的 beat」仿真: 桩无建图宿主, 用 _qbChartBuild 桩走真
 * _qbChartBeat 全链(前置守卫 -> build -> _qbBeatStart), 每拍 seq 递增避开同 seq 早退; 快路
 * setData 由 _qbBeatStart wrapper 模拟。一次落地只由新提交的 beat 驱动。 */
let timerId = 0;
const timerMap = new Map();
global.setTimeout = (cb, ms) => { timerMap.set(++timerId, { cb, ms }); return timerId; };
global.clearTimeout = (id) => { timerMap.delete(id); };
const timerCount = () => timerMap.size;   // 恒 0: 生产不再挂自发起拍柄
const fireTimer = () => {
  const u = self._qbCharts.global;
  if (!u || !u._qbBeat) return false;
  const seq = (self._qbStreams && self._qbStreams.global && self._qbStreams.global.renderSeq) || 7;
  const origBuild = self._qbChartBuild;
  self._qbChartBuild = (scope) => { self._qbBeatStart(scope, u); return true; };
  const xs = u.data && u.data[0] || [];
  const points = xs.map((t, i) => ({ t: t, up: (u.data[1] || [])[i], dl: (u.data[2] || [])[i] }));
  const snapF = () => ({ seq: seq + 1, points: points, yMax: snapYMax() });
  self._qbStreams = { global: {
    store: { getSnapshot: snapF, commit: snapF, updateConfig: snapF },
    renderSeq: seq,
  } };
  const fired = self._qbChartBeat("global");
  self._qbChartBuild = origBuild;   // 建图拍底座等场景要真 build, 桩不跨场景泄漏
  return fired;
};
let nowMs = 0;
Object.defineProperty(global, "performance", { value: { now: () => nowMs }, configurable: true });
global.document = { hidden: false };
/* 桩 uPlot 域对象, 提交语义按 vendor qn 忠实复刻: setScale 只写 pending(Kl), commit 消费;
 * redraw(l, e) 按 vendor 语义建模(l !== false 才写 x pending = current —— redraw(false, true)
 * 只提交既有 pending 并强制轴重算, 不写 x scale; 尾锚显式视口下收敛帧 setData(auto 全列宽)后
 * 的显式 setScale pending 必须由 redraw(false, true) 原样提交, 桩不忠实即把显式视口吃掉)。 */
function mkU(xs, up, dl) {
  const u = {
    root: { isConnected: true },
    data: [xs, up, dl],
    scales: { x: { min: xs[0], max: xs[xs.length - 1] }, y: { min: 0, max: 1 } },
    bbox: { left: 60, top: 10, width: 800, height: 300 },
    yCap: 0,
    pending: {},
    setScaleLog: [], setDataCount: 0, redrawCount: 0, destroyed: false, dispXLog: [],
    valToPos(v, k) {   // 线性映射桩(次区光点相位帧消费 —— S12d tail 相位衔接面; gate 电池同款)
      return k === "x"
        ? ((v - this.scales.x.min) / Math.max(1e-9, this.scales.x.max - this.scales.x.min))
          * this.bbox.width
        : this.bbox.height * (1 - v / Math.max(1e-9, this.scales.y.max));
    },
    setScale(k, r) {
      this.pending[k] = { min: r.min, max: r.max };
      this.setScaleLog.push([k, r.min, r.max]);
    },
    setData(d) {
      this.data = d;
      this.setDataCount++;
      this.pending = { x: { min: d[0][0], max: d[0][d[0].length - 1] } };  // resetScales=true: x auto 全列
      this.commit();
    },
    redraw(l, e) {
      this.redrawCount++;
      if (l !== false) this.pending.x = { min: this.scales.x.min, max: this.scales.x.max };
      this.commit();
    },
    commit() {
      // S5 绘制层: 真 uPlot 只在判定帧 setScale 一次; 动画帧的 L0 画布平移在桩里合成为
      // scales(= 显示视口)。setScaleLog 仍只记真实提交, 帧循环不再产生 x/y 提交。
      const stA = this._qbBeat;
      const animA = stA && stA.anim;
      let px = this.pending.x;
      if (px && animA && animA.needsShift && animA.phase !== "tail"
        && stA.dispAnchor != null) {
        px = { min: stA.dispAnchor - animA.span, max: stA.dispAnchor };
        this.dispXLog.push([px.min, px.max]);
      }
      const py = this.pending.y;
      this.pending = {};
      if (!px) {
        if (py) this.scales.y = { min: py.min, max: py.max };
        else if (animA && animA.yMax > 0) this.scales.y = { min: 0, max: animA.yMax };
        return;
      }
      const xs2 = this.data[0];
      let lo = 0;
      let hi = xs2.length - 1;
      while (lo < hi && xs2[lo] < px.min) lo++;
      while (hi > lo && xs2[hi] > px.max) hi--;
      if (py) {
        this.scales.y = { min: py.min, max: py.max };  // Kl.y 非 null: 原样拷贝, 跳过重推(vendor Bl)
      } else if (animA && animA.yMax > 0) {
        this.scales.y = { min: 0, max: animA.yMax };  // 判定帧钉档在动画期保持(uPlot 不重推 y)
      } else {
        let dmax = 0;  // y.auto: 按可视窗重算(vendor An(!0) + bn) —— 偏置窗会剔出窗沿峰值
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
/* 拍记账底座(尾锚显式视口换代): anchor = 上一收敛锚(单调跨拍记账), step/span = 组距标称/名义窗长
 * (meta 缺席时 judge 回落本记账 —— 场景不设 qbHistData 即走此路)。 */
function mkBeat(anchor, step, span, upShown, dlShown) {
  return {
    raf: 0, anim: null, anchor, step, span,
    tracks: {
      up: { prev: upShown, target: upShown, shown: upShown, delta: 0, level: 0, live: true },
      dl: { prev: dlShown, target: dlShown, shown: dlShown, delta: 0, level: 0, live: true },
    },
  };
}
const self = Object.assign({}, methods, {
  _qbPollMs: () => 3000,  // multiplier=2: period 3s -> beat 1000 / shift 600 / converge [0,600](t=0 起步)
  _qbCharts: {},
});
// S3 快路模拟: 生产判定帧前 setData 一次落袋真值(data/scales 一拍一次), 桩无建图宿主故在此
// 补齐 —— setDataCount 计数 = 判定帧数(收敛帧不再二次 setData); 真 uPlot 的 setScale 即提交,
// 桩只攒 pending, 故紧随 flush 一次让判定帧显式视口/钉档即时生效。
const realBeatStart = self._qbBeatStart;
self._qbBeatStart = function (scope, u) {
  if (u && typeof u.setData === "function") u.setData([u.data[0], u.data[1], u.data[2]]);
  realBeatStart.call(self, scope, u);
  if (u && typeof u.commit === "function") u.commit();
};
// S2d/S7桩: 场景直调 _qbBeatStart 不经 _qbChartBuild, 补 store 快照 yMax(口径同生产全列扫描);
// 快照 points 取场景落袋的 qbHistData.points —— 生产 S7 后 _qbPointsOf 从快照读真值。
function snapPoints() {
  return (self.qbHistData && Array.isArray(self.qbHistData.points)) ? self.qbHistData.points : [];
}
function snapYMax() {
  const u = self._qbCharts.global;
  let dmax = 0;
  if (u) for (const col of [u.data[1], u.data[2]]) for (const v of col)
    if (v != null && v > dmax) dmax = v;
  return dmax > 0 ? dmax * 1.05 : 1;
}
let stubSeq = 7;
self._qbStreams = { global: {
  store: { getSnapshot: () => ({ seq: stubSeq, points: snapPoints(), yMax: snapYMax() }),
    commit: () => ({ seq: ++stubSeq, points: snapPoints(), yMax: snapYMax() }),
    updateConfig: () => ({ seq: stubSeq, points: snapPoints(), yMax: snapYMax() }) },
  renderSeq: stubSeq,
} };
const CFG_ON = { enabled: true, on: true, shiftRatio: 0.6 };
global.window.AQB_FX_CFG = CFG_ON;
const XS1 = [1030, 1060, 1090, 1120, 1150];   // 5 点 x 30, 尾 1150
const SPAN1 = 120;                            // 名义窗长(场景不设 meta -> judge 回落 st.span)
const pump = () => {
  const fns = [...rafMap.values()];
  rafMap.clear();
  fns.forEach((f) => f());
  const cu = self._qbCharts.global;
  if (cu && cu.commit) cu.commit();  // 微任务渲染等价(同步块内 setScale 攒 pending, 帧末提交)
};
const drain = () => { let g = 0; while (rafMap.size && g++ < 200) { nowMs += 50; pump(); } return g; };
// —— S0: 桩忠实性对照 —— 无 y 钉的裸 x 提交确实按可视窗重推 y + redraw(false,true) 不写 x pending ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u.setScale("x", { min: 1000, max: 1120 });  // 判定帧显式视口
  u.commit();
  ok("S0 桩忠实性: 无 y 钉的 x 提交重推 y(峰值出窗 -> dmax=0 -> top=1, 复现 vendor 漂移)",
    u.scales.y.max === 1);
  const u2 = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u2.setData([XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]]);  // setData 交还 auto(全列宽, 复刻收敛帧)
  u2.setScale("x", { min: 1000, max: 1120 });   // 显式视口 pending(复刻 setData 后的显式重申)
  ok("S0b 桩忠实性: setData 的 auto 与显式视口不同值(auto 全列宽 vs 锚窗), redraw(false,true)"
    + " 只提交既有 pending 不重写 x(尾锚显式视口依赖此语义 —— 桩吃掉 pending 即收敛态回 auto 全列宽)",
    (() => { const before = u2.setScaleLog.length;
      u2.redraw(false, true);
      return u2.scales.x.min === 1000 && u2.scales.x.max === 1120
        && u2.setScaleLog.length === before; })());
}
// —— S1/S2: 完整一拍 —— 起拍视口落滑动起点(上一收敛视口, 左缘连续) + 尾点摆回显示值 + 逐帧锚
//            平移(两缘同步) + 收敛帧真值写回 + 显式视口重申(I1/I3/I4/I8 电池级) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);  // 上一收敛锚 1120(旧尾), 尾 1150 -> delta=30 滑动
  self._qbCharts = { global: u };
  const t0 = nowMs;
  self._qbBeatStart("global", u);
  u.commit();
  ok("S1 起拍: rAF 已挂 + 尾点摆回显示值(10/55) + F1 视口一次钉最终锚 [1030,1150](= 新尾锚,"
    + " 收敛帧清 anim 后自然重合 —— 非滑动起点 [1000,1120]) + y 钉成对(63)", rafMap.size === 1
    && u._qbBeat.tracks.up.shown === 10 && u._qbBeat.tracks.dl.shown === 55
    && u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1030 && u.setScaleLog[0][2] === 1150
    && u.setScaleLog[1][0] === "y" && u.setScaleLog[1][2] === 63);
  ok("S1 anim 记账: anchorFrom=1120/anchorTo=1150/span=120/needsShift+needsTail 双在场",
    u._qbBeat.anim !== null && u._qbBeat.anim.anchorFrom === 1120
    && u._qbBeat.anim.anchorTo === 1150 && u._qbBeat.anim.span === SPAN1
    && u._qbBeat.anim.needsShift === true && u._qbBeat.anim.needsTail === true);
  const tails = [];
  const ySeen = [];
  while (rafMap.size) {
    nowMs += 50;
    pump();
    if (u._qbBeat.anim && u._qbBeat.anim.phase !== "tail") {
      tails.push([u._qbBeat.tracks.up.shown, u._qbBeat.tracks.dl.shown]);
      ySeen.push(u.scales.y.max);
    }
  }
  ok("S2 I1 电池级: 动画结束时刻 - 判定时刻 <= beat(1000ms)", nowMs - t0 <= 1000);
  ok("S2 尾点序列单调收敛(10->30 与 55->60 无回跳无 overshoot)", tails.length > 3
    && tails.every((v, i) => i === 0 || (v[0] >= tails[i - 1][0] - 1e-12 && v[1] >= tails[i - 1][1] - 1e-12))
    && tails[0][0] >= 10 && tails[tails.length - 1][0] <= 30);
  const xLog = u.dispXLog;
  ok("S2 绘制层显示锚单调不减滑向目标(min 单调 -> 1150-120=1030, 两缘同步平移跨度恒 120 —— 尾锚平移"
    + "几何; 收敛帧显式重申与末帧锚位同值故取不减), 末笔 max = anchorTo 1150(ulp 吸附落锚)",
    xLog.length > 3
    && xLog.every((r, i) => i === 0 || r[1] >= xLog[i - 1][1] - 1e-9)
    && xLog.every((r) => close_(r[1] - r[0], SPAN1))
    && xLog[xLog.length - 1][1] === 1150);
  ok("S2 I4 纵轴定档: 每帧 y 恒 63(动画全程零漂移), 收敛帧成对钉同值(终态与全列钉值同尺)",
    ySeen.length > 0 && ySeen.every((v) => v === 63) && u.scales.y.max === 63);
  ok("S2 判定帧 x/y 成对提交(S5 起动画帧零 setScale, 显式视口一拍一次)",
    u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[1][0] === "y" && u.setScaleLog[1][2] === 63);
  ok("S2 收敛: setData 真值写回 + 显式锚视口重申 [1030,1150](auto 全列宽被覆盖 —— 不变量(1))"
    + " + 锚记账落位 1150", u._qbBeat.anim === null && u.setDataCount === 1
    && u.data[1][4] === 30 && u.data[2][4] === 60
    && u.scales.x.min === 1030 && u.scales.x.max === 1150
    && u._qbBeat.anchor === 1150 && u.redrawCount > 0);
}
// —— S3: 打断接续(L1 值面: 上拍未收敛即被新拍打断, 中断值作新拍 prev; 锚面 = 打断位续滑;
//     F4 拍门: 积压从在途显示位起算, >=2 格一次落地整份快照到最新尾点 —— 不逐格追平) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 5; i++) { nowMs += 50; pump(); }  // clock 200: 尾点已越过 impact 窗
  const midUp = u._qbBeat.tracks.up.shown;
  const hold3 = _qbAnimAnchorAt(u._qbBeat.anim);
  u.data = [[1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 80], [0, 0, 0, 0, 60]];
  self._qbBeatStart("global", u);
  const xLog3 = u.setScaleLog.slice(-2);
  ok("S3 打断: 新拍以当前显示值接续(prev=中断值, 不回跳), 积压从在途位重算(1180-hold 约 2 格"
    + " -> 一次落地整份快照到最新尾 1180, 不逐格)+ 视口瞬时 [1060,1180] + 零自发起拍柄",
    hold3 > 1120 && hold3 < 1180
    && midUp > 10 && u._qbBeat.tracks.up.prev === midUp
    && u._qbBeat.anchor === 1180 && xLog3[0][0] === "x"
    && xLog3[0][1] === 1060 && xLog3[0][2] === 1180
    && xLog3[1][0] === "y" && timerCount() === 0);
  drain();
  ok("S3 一次落地收口: 尾值真值 80 + 显式视口保持 [1060,1180] + 锚记账落尾 + 无残余帧",
    u.data[1][4] === 80 && u._qbBeat.anim === null && u.scales.x.min === 1060
    && u.scales.x.max === 1180 && u._qbBeat.anchor === 1180 && timerCount() === 0);
}
// —— S4: 页面隐藏暂停 + 恢复从当前显示值接续(不重播整拍) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }  // clock 100
  const before = { scale: u.setScaleLog.length, tail: u.data[1][4] };
  u._qbBeat.hiddenPhase = true;   // S6: lifecycle 注入的隐藏态
  nowMs += 5000;
  pump(); pump(); pump();  // 隐藏期 rAF 照常回调但时钟不推进
  ok("S4 隐藏暂停: 拍内时钟冻结(clock 恒 100, 视口/尾点零变化)+ 回场首拍标记已置", u._qbBeat.anim !== null
    && u._qbBeat.anim.clock === 100 && u.setScaleLog.length === before.scale
    && u.data[1][4] === before.tail && u._qbBeat.hiddenPhase === true);
  u._qbBeat.hiddenPhase = false;
  nowMs += 50;
  self._qbBeatFrame("global");  // 恢复首帧(hiddenPhase 翻转后由 lifecycle 重新驱动一帧): dt 从 0 起算(不吞隐藏 5s), 锚位与 shown 均无变化 -> 不提交
  ok("S4 恢复接续: 不重播整拍(clock 仍 100 续跑, 未吞 5s 未归 0)+ hiddenPhase 已撤",
    u._qbBeat.anim !== null && u._qbBeat.anim.clock === 100 && u._qbBeat.hiddenPhase === false);
  nowMs += 50;
  pump();  // 下一帧 clock 150: 正常推进
  ok("S4 恢复后正常推进(clock 150)", u._qbBeat.anim !== null && u._qbBeat.anim.clock === 150);
  drain();
  ok("S4 恢复后照常收敛至真值", u.data[1][4] === 30 && u._qbBeat.anim === null);
}
// —— S5/S6: reduce 短路(I7) vs enabled=false 不短路(§05.6) ——
{
  global.window.AQB_FX_CFG = { enabled: true, on: false, shiftRatio: 0.6 };
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S5 reduce 短路: 零 rAF/真值直落 + 显式锚视口一次落笔 [1030,1150](目标锚 —— 列含余量后"
    + " auto 恒偏宽, reduce 拍的瞬时平移也走显式视口; 旧「零 setScale 交 auto」随显式视口换代)",
    rafMap.size === 0 && u.data[1][4] === 30 && u.data[2][4] === 60
    && u._qbBeat.tracks.up.shown === 30
    && u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1030 && u.setScaleLog[0][2] === 1150);
  // S6 换一份新落袋数据(尾点 +1 格 + 尾值变化), enabled=false 时 L0/L1 必须照常执行
  global.window.AQB_FX_CFG = { enabled: false, on: false, shiftRatio: 0.6 };
  u.data = [[1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 40], [0, 0, 0, 0, 60]];
  const xBefore6 = u.setScaleLog.filter((r) => r[0] === "x").length;
  self._qbBeatStart("global", u);
  const xw6 = u.setScaleLog.filter((r) => r[0] === "x").slice(xBefore6);
  ok("S6 enabled=false 不短路: L0/L1 照常执行(数据刷新语义, 不是装饰) + F1 视口一次钉最终锚"
    + " [1060,1180](新尾 1180 - span 120, 非滑动起点 1150; 判定帧新增笔迹)", rafMap.size === 1
    && xw6.length === 1 && xw6[0][1] === 1060 && xw6[0][2] === 1180
    && u._qbBeat.tracks.up.shown === 30);
  drain();
  ok("S6 enabled=false 收敛落地 + 显式视口 [1060,1180]", u.data[1][4] === 40
    && u._qbBeat.anim === null && u.scales.x.max === 1180);
  global.window.AQB_FX_CFG = CFG_ON;
}
// —— S7/S7a/S7b: 零变化拍(锚零位移)F6 环境层解绑后只跑 fx / 双轨真 0 静默(显式视口照常落笔) /
//            尾值不变滚窗(尾点 +1 格) L0 照常 ——
{
  // F6/D3(plan 26-11-15-1104): 零变化拍 spawn 与早退门解绑 —— 值>0 恒 >=Lv.1(D1)贯彻全窗,
  // 数据面零动画(L0/L1 零 rAF 保留), 只跑 fx 的 impact 窗。显式视口无条件落笔(不变量(1):
  // setData 的列全宽 auto 必须被锚视口覆盖 —— 零变化拍也如此, 旧「零 setScale」随换代退役)。
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);  // 锚已收敛(=尾), 零位移 + 尾值无变化
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S7 零变化拍(F6 环境层解绑): anim.fx 在场 lv=1 且 anim 不带 shift/tail, 显式视口照常落笔"
    + " [1030,1150](零位移 -> vAnchor=目标), 数据零改写", u._qbBeat.anim !== null
    && u._qbBeat.anim.fx !== null && u._qbBeat.anim.fx.lv === 1
    && u._qbBeat.anim.needsShift === false && u._qbBeat.anim.needsTail === false
    && u.setScaleLog.length === 2 && u.setScaleLog[0][1] === 1030 && u.setScaleLog[0][2] === 1150
    && u.data[1][4] === 30 && u.data[2][4] === 60);
  drain();
  ok("S7 零变化拍收敛: 只跑 fx impact 窗(装饰帧保障 redraw 在场)+ 收敛帧 setData 清场 +"
    + " 显式视口重申", u.redrawCount > 0 && u.setDataCount === 1 && u._qbBeat.anim === null
    && u.scales.x.min === 1030 && u.scales.x.max === 1150 && u.data[1][4] === 30);
}
{
  // F6 收窄后的「双静默」面: 双轨真 0(值恒 0)零变化拍 lead=null -> spawn null -> 零 anim
  // 零 rAF 零数据提交(I10/D2); 显式视口照常落笔(视口面不是数据提交)。
  const u = mkU(XS1, [0, 0, 0, 0, 0], [0, 0, 0, 0, 0]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 0, 0);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S7a 双轨真 0 零变化拍: spawn null 零 rAF 零 anim + 判定帧一次落地后拍内零额外数据提交"
    + "(I10/D2) + 显式视口照常落笔",
    rafMap.size === 0 && u._qbBeat.anim === null && u.setDataCount === 1 && u.redrawCount === 0
    && u.setScaleLog.length === 2 && u.setScaleLog[0][1] === 1030 && u.setScaleLog[0][2] === 1150);
}
{
  // 尾值不变滚窗(尾点 +1 格, 值不变): 锚平移照播(delta=si) + 尾点零改写(L0 与数据驱动解耦)。
  // 旧「头切驱动摆回」形态(F5 dx0)随尾锚平移退役 —— 头切不动视口, 视口只随尾锚走。
  const u = mkU([1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);  // 锚 1150(旧尾), 尾 1180 -> delta=30 滑动
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S7b 尾值不变滚窗: L0 锚平移起拍(rAF=1 + F1 视口一次钉最终锚 [1060,1180] + y 钉成对) + fx 在场"
    + " lv=1(F1 下限)", rafMap.size === 1
    && u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1060 && u.setScaleLog[0][2] === 1180
    && u.setScaleLog[1][0] === "y"
    && u._qbBeat.anim !== null && u._qbBeat.anim.fx !== null && u._qbBeat.anim.fx.lv === 1);
  const tailAtStart = [u.data[1][4], u.data[2][4]];
  drain();
  ok("S7b 收敛: 尾点零改写(L0 滚动与数据驱动解耦不变) + 显式锚视口重申 [1060,1180]"
    + " + impact 窗装饰帧保障补 redraw", u.data[1][4] === tailAtStart[0]
    && u.data[2][4] === tailAtStart[1] && u.redrawCount > 0 && u.setDataCount === 1
    && u._qbBeat.anim === null && u.scales.x.min === 1060 && u.scales.x.max === 1180);
}
// —— S8: 长窗 0.75px 规则(gate 拒绝 -> 瞬时落地到目标锚视口, 尾点真变化仍收敛) ——
{
  const xs = Array.from({ length: 2880 }, (_, i) => 1000 + i * 30);
  const up = new Array(2880).fill(0);
  up[2879] = 30;
  const dl = new Array(2880).fill(0);
  const u = mkU(xs, up, dl);
  // 上一收敛锚 = 旧尾 87340(= 1000 + 2878x30), 尾 87370 -> delta=30; nWin = span/step = 2880
  // -> cellPx = 800/2880 约 0.28 < 0.75 -> gate 拒绝 -> 瞬时落地目标锚视口 [970, 87370]
  u._qbBeat = mkBeat(87340, 30, 86400, 10, 0);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S8 长窗 0.75px 规则: gate 拒绝不播平移(零滑动帧), 显式目标视口一次落笔 [970,87370]"
    + "(瞬时落地也有真值视口 —— 旧 auto 落地面退役, instant/长窗恒定压缩变体随补点退役消失)",
    u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 970 && u.setScaleLog[0][2] === 87370
    && rafMap.size === 1 && u._qbBeat.tracks.up.shown === 10);
  const drawn = () => u.setScaleLog.length + u.redrawCount + u.setDataCount;
  const ySeen = [];
  let guard = 0;
  let lastDrawn = drawn();
  while (rafMap.size && guard++ < 100) {
    nowMs += 50;
    pump();
    if (u._qbBeat && u._qbBeat.anim && drawn() > lastDrawn) {
      lastDrawn = drawn();
      ySeen.push(u.scales.y.max);
    }
  }
  ok("S8 长窗尾点收敛落地(逐帧 y 钉 + redraw 重画)", u.data[1][2879] === 30 && u._qbBeat.anim === null
    && u.redrawCount > 3 && u.setScaleLog.every((r) => r[0] !== "x" || (r[1] === 970 && r[2] === 87370))
    && ySeen.length > 3 && ySeen.every((v) => v === 31.5));
}
// —— S9/S9b/S9c: 跨窗换档瞬时(组距标称/名义窗长变化 -> rewin)/积压 >= 2 格一次落地整份
//            快照(不逐格追平) —— 旧「恰 2 组距仍平移 / 2~4 格拆两拍 / 滚动域外」判据随 F3 退役 ——
{
  // 真换档: 组距标称 30 -> 60 + 名义窗长 120 -> 240(meta 显式传入 —— 生产 meta 恒在场,
  // 场景经 qbHistData 提供)。数据/视口面瞬时落地到新窗长锚视口(不造假 morph), fx 照常在场。
  self.qbHistData = { meta: { interval_s: 60, span_s: 240 } };
  const u = mkU([1120, 1180, 1240], [0, 0, 50], [0, 0, 70]);
  u._qbBeat = mkBeat(1000, 30, 120, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S9 真换档(组距 30->60 + 窗长 120->240 -> rewin): 落新窗长锚视口 [1000,1240]"
    + "(尾桶已非同一桶, 不造假 morph) + 数据一次落地 + 显示锚钳一格滑入(from=1180,to=1240)"
    + " + fx 环境层在场(F6 解绑)",
    rafMap.size === 1 && u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1000 && u.setScaleLog[0][2] === 1240
    && u._qbBeat.tracks.up.shown === 10 && u._qbBeat.anim !== null
    && u._qbBeat.anim.fx !== null && u._qbBeat.anim.needsShift === true
    && close_(u._qbBeat.anim.anchorFrom, 1180) && close_(u._qbBeat.anim.anchorTo, 1240)
    && u._qbBeat.anim.needsTail === true && u._qbBeat.step === 60 && u._qbBeat.span === 240);
  drain();
  self.qbHistData = undefined;
}
{
  // 积压 > 4 格: delta = 210 -> cells = ceil(210/30) = 7 > 4 -> rewin 瞬时(停摆多拍补齐不假
  // morph; INV-2 cells 口径, 旧「滚动域外 > 2x step」判据退役 —— 场景判定结果不变)
  const u = mkU([1090, 1120, 1150, 1180, 1210], [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1000, 30, SPAN1, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S9b 积压 7 格(cells = 7 > 4)rewin: 落目标锚视口 [1090,1210] + 显示锚钳一格滑入(from=1180,to=1210)"
    + " + fx 照常在场",
    rafMap.size === 1 && u.setScaleLog.length === 2 && u.setScaleLog[0][1] === 1090
    && u.setScaleLog[0][2] === 1210 && u._qbBeat.tracks.up.shown === 30
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === true
    && close_(u._qbBeat.anim.anchorFrom, 1180) && close_(u._qbBeat.anim.anchorTo, 1210));
  drain();
}
{
  // 恰 2 格(delta = 60 = 2x step 30): F3 后一次落地整份快照 —— 旧「两拍各滑一段」逐格追平
  // 整条删除(1~3 格突发会成不动点、锚永久落后尾); 积压同拍归零, 显式视口直接对齐最新尾。
  const u = mkU([1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 30, 60);  // 锚 1120(旧尾), 尾 1180 -> 积压 60 = 2 格
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S9c 恰 2 格一次落地: 显式视口直接对齐尾 [1060,1180](不逐格追平)+ y 钉成对 + 锚记账落尾"
    + " + 零自发起拍柄", u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1060 && u.setScaleLog[0][2] === 1180
    && u.setScaleLog[1][0] === "y"
    && u._qbBeat.anchor === 1180 && timerCount() === 0);
  drain();
  ok("S9c 收口: 显式视口保持 [1060,1180] + 真值 30/60 + setData 恰一笔(单判定帧)+ 无残余帧",
    u._qbBeat.anim === null && u.setDataCount === 1
    && u.data[1][4] === 30 && u.data[2][4] === 60
    && u.scales.x.min === 1060 && u.scales.x.max === 1180 && u._qbBeat.anchor === 1180);
}
// —— S10: 销毁终止(换肤/关抽屉路径) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);
  self._qbCharts = { global: u };
  self._qbChartRos = { global: { disconnect() { } } };
  self._qbBeatStart("global", u);
  ok("S10 起拍就绪", rafMap.size === 1);
  const atStart = { scale: u.setScaleLog.length, data: u.setDataCount };
  self._qbChartDestroy("global");
  ok("S10 销毁终止: rAF 先摘 + 图已销毁(不留半帧)", rafMap.size === 0 && u.destroyed === true
    && self._qbCharts.global === null);
  pump();  // 已摘的回调不得再跑
  ok("S10 销毁后无残余帧(提交数停在起拍时刻)", u.setScaleLog.length === atStart.scale
    && u.setDataCount === atStart.data);
}
// —— S11: 在途拍内 _qbChartRescale(y 切档/限速变化入口): 终止在途拍直接落真值 + 显式视口重申 ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 4; i++) { nowMs += 50; pump(); }  // clock 150: 插值中
  ok("S11 前置: 在途拍插值中(显示尾偏离真值)", u._qbBeat.anim !== null
    && u._qbBeat.tracks.up.shown > 10 && u._qbBeat.tracks.up.shown < 30);
  self._qbChartRescale("global");
  ok("S11 rescale: 在途拍终止 + 判定帧/重排两次落地 + 显式锚视口重申 [1030,1150]"
    + "(锚记账不动 —— y 重排不搬窗口)", rafMap.size === 0 && u._qbBeat.anim === null
    && u.data[1][4] === 30 && u.data[2][4] === 60 && u.setDataCount === 2
    && u.scales.x.min === 1030 && u.scales.x.max === 1150);
  pump();
  ok("S11 rescale 后无残余帧", u.setDataCount === 2 && u._qbBeat.anim === null);
}
// —— S12: 零变化连拍(plan §03 I6 行验收列「Δ≈0 连拍 10 次叠加层零绘制(静态网格不计)」
//          的电池级等价)。CFG_ON 形态(无 impact 键)= 静态 fx 首帧即收敛(fxEndMs=0,
//          评审 r4-F13 —— impact 窗循环行为面单列 S12c 的 CFG_ON+impact 0.7 形态);
//          断言面: 每拍 fx 即抛即清(收敛帧清场零残留)、数据面零改写、显式视口每拍落笔
//          (静止态同值)、setData 恰收敛帧一笔; 全静默半边(真 0)归 S12b。 ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);  // 锚已收敛 = 尾: 每一拍都是零变化拍
  self._qbCharts = { global: u };
  const d0 = u.setDataCount;
  let clean = true;
  for (let i = 0; i < 10; i++) {
    const xBefore = u.setScaleLog.filter((r) => r[0] === "x").length;
    self._qbBeatStart("global", u);
    if (!(u._qbBeat.anim !== null && u._qbBeat.anim.fx !== null && u._qbBeat.anim.fx.lv === 1
      && u._qbBeat.anim.needsShift === false && u._qbBeat.anim.needsTail === false)) clean = false;
    const xw = u.setScaleLog.filter((r) => r[0] === "x").slice(xBefore);
    if (!(xw.length === 1 && xw[0][1] === 1030 && xw[0][2] === 1150)) clean = false;
    drain();
    if (!(u._qbBeat.anim === null && u.setDataCount === d0 + i + 1
      && u.data[1][4] === 30 && u.data[2][4] === 60
      && u.scales.x.min === 1030 && u.scales.x.max === 1150)) clean = false;
  }
  ok("S12 零变化连拍 10 次(F6 口径): 每拍 fx 在场即抛即清(收敛帧清场零残留), 数据面零改写,"
    + " 显式视口每拍同值落笔(零位移 -> 目标锚), setData 恰收敛帧一笔(叠加层零累积 —— I6)", clean);
}
{
  // 真 0 连拍(F6 后全静默面只属于真 0/缺口): 双轨恒 0 -> lead=null -> spawn null ->
  // 连拍 10 次每拍零 rAF 零 anim 零数据提交; 显式视口照常落笔(视口面非数据面)。
  const u = mkU(XS1, [0, 0, 0, 0, 0], [0, 0, 0, 0, 0]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 0, 0);
  self._qbCharts = { global: u };
  const at0 = { scale: u.setScaleLog.length, data: u.setDataCount, redraw: u.redrawCount };
  let silent = true;
  for (let i = 0; i < 10; i++) {
    self._qbBeatStart("global", u);
    if (rafMap.size !== 0 || u._qbBeat.anim !== null) silent = false;
    if (u.setDataCount !== at0.data + (i + 1) || u.redrawCount !== at0.redraw) silent = false;
    if (u.setScaleLog.length !== at0.scale + 2 * (i + 1)) silent = false;
  }
  ok("S12b 双轨真 0 零变化连拍 10 次: 每拍零 rAF 零 anim + 判定帧一次落地后拍内零额外数据提交"
    + "(I10/D2) + 显式视口照常落笔(静止态)", silent);
}
// —— S12c/S12d: 零变化拍 fx-only 循环止于动画活动窗(S4-5, plan 26-11-26-2333 §02 S4-5,
//            S5 收编修复)—— 活动 fx 循环服务冲击窗(装饰帧保障 = 唯一提交源)且止于
//            beatMs x _QB_FX_PART_RATIO(2026-12-11 抬到 0.9, animEnd 同步覆盖), animEndMs 尾段空转帧根除; 静态 fx(冲击窗内无任何
//            可见动画元素)首帧即收敛(循环即退)。D7: 判据保守方向, 活动拍照常; 收敛帧
//            次区衔接(tail 光点, cfg.tail 开)不受影响。 ——
{
  // S12c 活动 fx: CFG_ON 补 impact(生产默认 0.7 —— 冲击闪光/环/N 段的强度源)使判据成立
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);  // 锚已收敛 = 尾: 零变化拍
  self._qbCharts = { global: u };
  global.window.AQB_FX_CFG = Object.assign({}, CFG_ON, { impact: 0.7 });
  self._qbBeatStart("global", u);
  const a21 = u._qbBeat.anim;
  ok("S12c 活动 fx 起拍: anim.fx 在场 + fxEndMs = beat x PART_RATIO(900 = animEndMs)",
    a21 !== null && a21.fx !== null && a21.fxEndMs === 900);
  const redrawAtStart = u.redrawCount;
  let lastClock = -1;
  let g = 0;
  while (rafMap.size && g++ < 200) {
    nowMs += 50;
    pump();
    if (u._qbBeat.anim) lastClock = u._qbBeat.anim.clock;
    else break;
  }
  ok("S12c 活动 fx 收敛: 循环止于粒子窗末(lastClock < 900, 旧形态止于 550)"
    + " + 装饰帧保障 redraw 在场(动画被服务 —— D7) + 收敛帧 setData 清场",
    lastClock < 900 && u.redrawCount - redrawAtStart >= 10 && u.setDataCount === 1
    && u._qbBeat.anim === null && u.data[1][4] === 30);
  global.window.AQB_FX_CFG = CFG_ON;
}
{
  // S12d 静态 fx: impact=0 + neon/粒子/束/切片门全关 -> 冲击窗内零可见动画元素 ->
  // fxEndMs = 0 首帧即收敛(循环即退); cfg.tail 开 -> 次区衔接照常入 tail 相位(D7:
  // 巡回光点动画保留), 数据面真值落袋。
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);
  self._qbCharts = { global: u };
  global.window.AQB_FX_CFG = { enabled: true, on: true, shiftRatio: 0.6, impact: 0, tail: true };
  self._qbBeatStart("global", u);
  const a22 = u._qbBeat.anim;
  ok("S12d 静态 fx 起拍: anim.fx 在场(lv=1) + fxEndMs = 0(首帧即收敛)",
    a22 !== null && a22.fx !== null && a22.fxEndMs === 0
    && a22.needsShift === false && a22.needsTail === false);
  const dataBefore = [u.data[1][4], u.data[2][4]];
  nowMs += 50;
  pump();  // 首帧: clock=0 >= fxEndMs 0 -> 立即收敛
  ok("S12d 静态 fx 循环即退: 一帧收敛(anim 换 tail 相位 —— 次区光点动画照常, D7)"
    + " + 数据面真值落袋 + 显式视口已落笔", u._qbBeat.anim !== null
    && u._qbBeat.anim.phase === "tail" && u.data[1][4] === dataBefore[0]
    && u.setScaleLog.some((r) => r[0] === "x" && r[2] === 1150));
  drain();
  ok("S12d 静态 fx 尾相位收口: tail 光点循环至窗尽清场(anim null)", u._qbBeat.anim === null);
  global.window.AQB_FX_CFG = CFG_ON;
}
{
  // S12e(评审 r1-F1): dual="lead" + impact=0 + neon/粒子/束/切片门全关 —— 判据其余分支
  // 全 false, 但锚钩子从属轨末段加亮(0.45xens 随 t 衰减, 不挂 imp/neon 门)仍在动画 ->
  // fxEndMs 必须为冲击窗(2026-12-11 起 900)而非 0, 修前(漏锚钩子镜像)首帧收 = 砍该淡出动效(D7)。
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);
  self._qbCharts = { global: u };
  global.window.AQB_FX_CFG = { enabled: true, on: true, shiftRatio: 0.6, impact: 0, dual: "lead" };
  self._qbBeatStart("global", u);
  const aE = u._qbBeat.anim;
  ok("S12e lead 从属轨加亮面: anim.fx 在场 + fxEndMs = beat x PART_RATIO(900, 锚钩子加亮动画被服务 —— D7)",
    aE !== null && aE.fx !== null && aE.fxEndMs === 900);
  drain();
  ok("S12e lead 收敛: 循环服务加亮窗后正常收敛清场", u._qbBeat.anim === null && u.data[1][4] === 30);
  global.window.AQB_FX_CFG = CFG_ON;
}
{
  // S12f(评审 r4-F12): 判据切片(glitch)/粒子/扫描束三分支变异钉面 —— S12c 只钉 imp>0、
  // S12e 只钉 lead 钩子, 三分支此前无任何零变化拍场景携对应配置, 向 false 侧漂移(判据
  // 漏判静态 = 砍对应动效, D7 危险方向)全绿存活。三 cfg 变体共用同一循环骨架, 各变体
  // 仅对应分支成立(其余门全关), fxEndMs === 900 缺该分支即误落 0。
  const mkVariant = (extra) => {
    const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
    u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);
    self._qbCharts = { global: u };
    global.window.AQB_FX_CFG = Object.assign({ enabled: true, on: true, shiftRatio: 0.6, impact: 0 }, extra);
    self._qbBeatStart("global", u);
    const a = u._qbBeat.anim;
    global.window.AQB_FX_CFG = CFG_ON;
    return a;
  };
  ok("S12f 判据分支钉面: glitch 档(切片分支, palette=glitch || lv>=2)/particles(layers.particles"
    + "+partCap>0)/scan(layers.scan)三变体 fxEndMs = 900(对应动效被服务 —— D7)",
    mkVariant({ palette: "glitch" }).fxEndMs === 900
    && mkVariant({ layers: { particles: true }, particles: 0.7 }).fxEndMs === 900
    && mkVariant({ layers: { scan: true } }).fxEndMs === 900);
}
// —— S13: 动画中悬停读数面(I4 行为化, 静态钉 i 的运行时等价): tooltip 读 points 真值,
//          与 L1 插值写面(u.data)零交集; 索引钳制(越界/负值 -> null) ——
{
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 10, 55);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 4; i++) { nowMs += 50; pump(); }  // clock 200: 尾点插值中(收敛窗内)
  ok("S13 前置: 动画在途且绘制层显示尾已偏离真值(u.data 恒真值)", u._qbBeat.anim !== null
    && u._qbBeat.tracks.up.shown > 10 && u._qbBeat.tracks.up.shown < 30);
  self.qbHistData = { points: [{ t: 1030, up: 30, dl: 60 }, null, { t: 1090, up: 28, dl: 58 },
      { t: 1120, up: 29, dl: 59 }, { t: 1150, up: 30, dl: 60 }],
    limits: [], meta: { interval_s: 30 } };
  self.qbHistHoverIdx = 4;
  self.qbHistHoverLeft = 0;
  self._qbChartWs = { global: 800 };
  self.fmtTime = (ts) => "T" + ts;
  const h = self._qbHoverOf("global");
  ok("S13 动画中悬停: 读 points 真值 30/60(不读 u.data 插值面 —— tooltip 与已落袋真值逐字一致)",
    !!h && h.up === 30 && h.dl === 60 && h.gap === undefined && h.flip === false);
  self.qbHistHoverIdx = 99;
  ok("S13 索引越界 -> null(I8 钳制: 不越界读不造 undefined)", self._qbHoverOf("global") === null);
  self.qbHistHoverIdx = -1;
  ok("S13 负索引 -> null", self._qbHoverOf("global") === null);
  self.qbHistHoverIdx = 1;
  const hg = self._qbHoverOf("global");
  ok("S13 缺口桶悬停: gap=true + 区段 mid(链中间的洞走区段判据 —— 链 [0,4] 内 idx1 的洞), 同样零 u.data 触碰",
    !!hg && hg.gap === true && hg.zone === "mid");
  self.qbHistData = { points: [{ t: 1030, up: 30, dl: 60 }, { t: 1060, dl: null, up: null },
      { t: 1090, up: 28, dl: 58 }, { t: 1120, up: 29, dl: 59 }, { t: 1150, up: 30, dl: 60 }],
    limits: [], meta: { interval_s: 30 } };
  self.qbHistHoverIdx = 1;
  const hg2 = self._qbHoverOf("global");
  ok("S13b 显式空值点悬停(schema=2): gap=true + 区段 mid(双 null 分支真执行 —— 不按数据点渲染"
    + " null 速率, 零 u.data 触碰)",
    !!hg2 && hg2.gap === true && hg2.zone === "mid" && hg2.up === undefined && hg2.dl === undefined);
  self.qbHistHoverIdx = 0;
  const ht2 = self._qbHoverOf("global");
  ok("S13b 对照: 空值点列的真值点照常出速率(gap 分支不误吞真值点)",
    !!ht2 && ht2.up === 30 && ht2.dl === 60 && ht2.gap === undefined);
  self.qbHistData = undefined;
  drain();
}
// —— S14: 打断续滑(统一语义, 计划 26-11-22-0858; 旧方向B S21/S24/S25/S26 四场景随「在途锚
//          直读」统一为一族): 在途平移拍被零位移对账拍打断(GET 落袋撞滑动窗)—— 新拍从在途锚
//          续滑剩余位移(视口连续零回跳; 旧形态此处视口会跳回列全宽 auto) ——
{
  global.window.AQB_FX_CFG = CFG_ON;
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 30, 60);   // 拍 A: 锚 1120 -> 1150 平移
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }   // clock 150: 平移中段
  const hold = _qbAnimAnchorAt(u._qbBeat.anim);
  ok("S14 捕获: 在途平移拍取消瞬间锚位(自身状态直读 —— 旧 _qbInheritedViewport 公式重建退役)",
    hold > 1120 && hold < 1150);
  // 零位移对账拍打断(GET 落袋, 列同形同值: 尾 1150 == st.anchor -> delta=0)
  const logLenA = u.setScaleLog.length;
  self._qbBeatStart("global", u);
  const jx = u.setScaleLog[logLenA];
  const jy = u.setScaleLog[logLenA + 1];
  ok("S14 判定帧: 零位移打断照续滑(剩余位移 > 0 -> slide), F1 视口一次钉最终锚 1150(非打断瞬间锚位"
    + " —— 旧形态此处会落到列全宽 auto)+ x/y 钉成对 + anim anchorFrom = 在途锚",
    rafMap.size === 1 && !!jx && jx[0] === "x"
    && Math.abs(jx[1] - (1150 - SPAN1)) < 1e-9 && Math.abs(jx[2] - 1150) < 1e-9
    && !!jy && jy[0] === "y"
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === true
    && Math.abs(u._qbBeat.anim.anchorFrom - hold) < 1e-9
    && u._qbBeat.anim.anchorTo === 1150);
  const logLenB = u.setScaleLog.length;
  drain();
  const xLog14 = u.dispXLog.slice(logLenB).map((r) => ["x", r[0], r[1]]);
  ok("S14 收敛: 剩余位移滑完(min 从打断位单调滑向 1030, 全程无回跳) + 显式视口重申 [1030,1150]"
    + " + 锚记账落位", u._qbBeat.anim === null && u.setDataCount === 2
    && xLog14.length > 2
    && xLog14.every((r, i) => i === 0 || r[1] >= xLog14[i - 1][1] - 1e-9)
    && xLog14[0][1] >= hold - SPAN1 - 1e-9 && xLog14[xLog14.length - 1][2] === 1150
    && u.scales.x.min === 1030 && u._qbBeat.anchor === 1150);
}
// —— S15: 真滚动打断(新样本拍打断在途平移拍: 尾点 +1 格真推进)—— 新拍从打断位重算积压
//          (约 2 格 -> 一次落地整份快照到最新尾, 不逐格追平) ——
{
  global.window.AQB_FX_CFG = CFG_ON;
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }
  const hold15 = _qbAnimAnchorAt(u._qbBeat.anim);
  // 新样本拍打断(尾点 t 1180 推进一格 + 尾值真变化; 对在途位而言积压约 2 格 -> 一次落地)
  u.data = [[1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 80], [0, 0, 0, 0, 60]];
  const logLenC = u.setScaleLog.length;
  self._qbBeatStart("global", u);
  const jx15 = u.setScaleLog[logLenC];
  ok("S15 真滚动打断: 积压从在途位重算(约 2 格)-> 一次落地整份快照到最新尾 1180"
    + "(anchorTo = 1180, 不逐格)+ 显式视口直接 [1060,1180] + 零自发起拍柄",
    hold15 > 1120 && hold15 < 1180 && !!jx15 && jx15[0] === "x"
    && jx15[1] === 1060 && jx15[2] === 1180
    && u._qbBeat.anchor === 1180 && timerCount() === 0);
  drain();
  ok("S15 一次落地收口: 尾值 80 真值 + 显式视口 [1060,1180] + 锚记账落尾 + 无残余帧",
    u._qbBeat.anim === null && u.data[1][4] === 80
    && u.scales.x.min === 1060 && u.scales.x.max === 1180 && timerCount() === 0
    && u._qbBeat.anchor === 1180);
}
// —— S16: 换窗(rewin)打断在途平移拍不续滑 —— 几何不连续瞬时落地到新窗长锚视口(继承位让位
//          原生锚形; 旧继承门 !rewin 语义承袭) ——
{
  global.window.AQB_FX_CFG = CFG_ON;
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 30, 60);
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  for (let i = 0; i < 3; i++) { nowMs += 50; pump(); }
  const logLenE = u.setScaleLog.length;
  // 换窗打断(组距标称 30 -> 60 + 窗长 120 -> 240 = 真换档) —— meta 在拍 A 起拍之后才落,
  // 拍 A 走 st 回落正常滑动, 打断拍读新 meta 判 rewin(生产换窗 = 新 meta 随响应落袋)。
  self.qbHistData = { meta: { interval_s: 60, span_s: 240 } };
  u.data = [[1000, 1060, 1120, 1180, 1240], [7, 0, 0, 0, 80], [9, 0, 0, 0, 60]];
  self._qbBeatStart("global", u);
  const jx16 = u.setScaleLog[logLenE];
  ok("S16 rewin 打断不续滑: 落新窗长锚视口 [1000,1240](尾 1240 - span 240, 不落打断位)"
    + " + 显示锚钳一格滑入(from=1180,to=1240) + step/span 重定标", rafMap.size === 1 && !!jx16 && jx16[0] === "x"
    && jx16[1] === 1000 && jx16[2] === 1240
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === true
    && close_(u._qbBeat.anim.anchorFrom, 1180) && close_(u._qbBeat.anim.anchorTo, 1240)
    && u._qbBeat.step === 60 && u._qbBeat.span === 240);
  drain();
  ok("S16 rewin 打断收敛: fx-only 拍照常收口 + 显式视口保持", u._qbBeat.anim === null
    && u.scales.x.min === 1000 && u.scales.x.max === 1240);
  self.qbHistData = undefined;
}
// —— S17: 旧窗响应晚到(tail < 锚)不回拖 —— 单调锚(不变量(1))调度器面: 视口静止在当前锚 ——
{
  global.window.AQB_FX_CFG = CFG_ON;
  const u = mkU(XS1, [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);   // 锚已收敛 1150
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);   // 先落一笔目标视口 [1030,1150]
  drain();
  const minBefore = u.scales.x.min;
  // 旧窗响应(尾 1120 < 锚 1150)落袋: delta=0 -> 视口静止(不回拖)
  u.data = [[1000, 1030, 1060, 1090, 1120], [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]];
  self._qbBeatStart("global", u);
  ok("S17 单调锚: 尾回退(delta<0 -> j.anchor=max=1150)零位移 -> 视口静止 [1030,1150](不回拖)"
    + " + 锚记账保持", u.setScaleLog.filter((r) => r[0] === "x").slice(-1)[0][1] === 1030
    && u.scales.x.min === minBefore && u._qbBeat.anchor === 1150
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === false);
  drain();
  ok("S17 收敛: 视口恒 [1030,1150]", u._qbBeat.anim === null
    && u.scales.x.min === 1030 && u.scales.x.max === 1150);
}
// —— S18: instant 档(gate 拒绝)瞬时落地目标锚视口 —— 旧方向A「auto 落地含补点全宽 = 恒定压缩」
//          变体随补点退役结构性消失: 显式目标视口恒等名义窗 ——
{
  global.window.AQB_FX_CFG = { enabled: true, on: true, shiftRatio: 0.6, shift: "instant" };
  const u = mkU([1060, 1090, 1120, 1150, 1180], [0, 0, 0, 0, 30], [0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1150, 30, SPAN1, 30, 60);   // delta=30 滑动候选
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S18 instant 档: gate 拒绝 -> 瞬时落地目标锚视口 [1060,1180](跨度恰名义窗 —— 压缩不可表达)"
    + " + 零滑动帧 + fx 照常在场", rafMap.size === 1
    && u.setScaleLog.filter((r) => r[0] === "x").length === 1
    && u.setScaleLog[0][1] === 1060 && u.setScaleLog[0][2] === 1180
    && u._qbBeat.anim !== null && u._qbBeat.anim.needsShift === false
    && u._qbBeat.anim.fx !== null);
  drain();
  ok("S18 instant 档收敛: 显式视口保持 [1060,1180]", u._qbBeat.anim === null
    && u.scales.x.min === 1060 && u.scales.x.max === 1180);
  global.window.AQB_FX_CFG = CFG_ON;
}
// —— S19: 建图拍底座: 真 _qbChartBuild + 桩 uPlot/DOM 全链跑通 —— 拍底座 anchor/step/span
//          初值取列尾/meta 组距标称/名义窗长 + 建图初始视口播种(免首绘 auto 全列宽闪帧) ——
{
  global.document.getElementById = () => null;
  global.document.createElement = () => ({});
  global.document.head = { appendChild() {} };
  global.document.documentElement = { addEventListener() {} };
  global.getComputedStyle = () => ({ getPropertyValue: () => "" });
  global.ResizeObserver = function () { return { observe() {}, disconnect() {} }; };
  let builtOpts = null;
  global.uPlot = function (opts, data) {
    builtOpts = opts;
    return { root: { isConnected: true, querySelector: () => null }, data,
      scales: { x: { min: data[0][0], max: data[0][data[0].length - 1] }, y: { min: 0, max: 1 } },
      bbox: { left: 60, top: 10, width: 800, height: 300 },
      setData() {}, redraw() {}, setScale() {}, destroy() {} };
  };
  const host19 = { isConnected: true, clientWidth: 800, clientHeight: 300, addEventListener() {} };
  self.$refs = { qbChartHost: host19 };
  self.drawerIsTraffic = true;
  self.drawer = { open: true, scope: "global" };
  self.page = "groups";
  self._qbCharts = {};
  self._qbChartRos = {};
  self._qbThemeBound = false;
  // schema=2 相位抖动列(真值 t 间距 29/2/29/30 浮动) + meta 组距标称 30 / 名义窗长 150
  self.qbHistData = { points: [{ t: 1000, up: 1, dl: 2 }, { t: 1029, up: 3, dl: 4 },
      { t: 1031, up: 5, dl: 6 }, { t: 1060, up: 7, dl: 8 }, { t: 1090, up: 9, dl: 10 }],
    totals: [], limits: [],
    meta: { interval_s: 30, span_s: 150, sample_interval_s: 1.5, schema: 2, stride: 1 } };
  self._qbChartBuild("global");
  const u19 = self._qbCharts.global;
  ok("S19 建图拍底座(anchor = 列尾真值 1090 / step = meta 组距标称 30(非 xs[1]-xs[0]=29) /"
    + " span = meta 名义窗长 150) + 悬停锚 anchor.xs 全列真值",
    !!u19 && u19._qbBeat.anchor === 1090 && u19._qbBeat.step === 30 && u19._qbBeat.span === 150
    && !!self._qbAnchors.global && self._qbAnchors.global.xs.length === 5);
  ok("S19 建图初始视口播种: opts.scales.x.min/max = [锚-span, 锚] = [940,1090](免首绘 auto 全列宽"
    + " 闪帧 —— 旧 auto 起步随显式视口换代)",
    !!builtOpts && builtOpts.scales.x.min === 940 && builtOpts.scales.x.max === 1090);
  self.qbHistData = undefined;
  self.$refs = undefined;
  self.drawerIsTraffic = false;
  self.drawer = { open: false, scope: "" };
  self.page = "";
  self._qbThemeBound = false;
}
// —— S20b: 判定帧显式视口重申的变异盲区封堵(列含余量): 列 = [余量点 1000] + 窗内 [1030..1150]
//          —— setData 交还的 auto = 列全宽 [1000,1150](跨度 150 != 名义窗 120), 判定帧必须重申
//          锚视口 [1030,1150](收敛帧只留 redraw(false,true)+锚同步, 不写 data/scales/y 档)
//          —— 判定帧 setScale("x") 行删除即本用例红(其余场景列恒真值无余量, auto 与锚视口
//          同形拦不住) ——
{
  const u = mkU([1000].concat(XS1), [0, 0, 0, 0, 0, 30], [0, 0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 0, 0);   // 锚 1120, 尾 1150 -> delta=30 平移; 双轨有收敛面(shown=0 vs 尾值 30/60 经 _qbFxTrackNext -> needsTail=true), 断言面不变
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S20b 起拍: F1 视口一次钉最终锚 [1030,1150](余量点 1000 在视口左缘外 —— 列全宽 auto 被显式重申)",
    u.setScaleLog.length === 2 && u.setScaleLog[0][1] === 1030 && u.setScaleLog[0][2] === 1150);
  drain();
  ok("S20b 收敛: setData 交还列全宽 auto [1000,1150] 被显式锚视口 [1030,1150] 覆盖(跨度恰名义窗)"
    + " —— 判定帧显式重申行删除即本断言红(变异盲区封堵)",
    u._qbBeat.anim === null && u.scales.x.min === 1030 && u.scales.x.max === 1150
    && u.scales.x.max - u.scales.x.min === SPAN1);
}
// —— S20c: 余量持峰(判定帧 y 成对钉的变异盲区封堵): 余量列含真实峰值点(80 > 可视窗峰 60)——
//          判定帧全列扫描钉 y=84; 判定帧与每个 L0 平移帧的 setScale("x") 都成对补 setScale("y"),
//          否则 vendor 按锚窗可视数据重推 y(余量峰值剔出 -> 63), 动画期纵轴泵动; 收敛帧只留
//          redraw(false,true)+锚同步+tail 相位, 不写 data/scales/y 档 —— 判定帧/L0 帧 y 钉行
//          删除即红 ——
{
  const u = mkU([1000].concat(XS1), [80, 0, 0, 0, 0, 30], [0, 0, 0, 0, 0, 60]);
  u._qbBeat = mkBeat(1120, 30, SPAN1, 0, 0);   // 锚 1120, 尾 1150 -> delta=30 平移
  self._qbCharts = { global: u };
  self._qbBeatStart("global", u);
  ok("S20c 起拍: 全列扫描钉 y=84(余量峰值 80 入档 —— 全列真值基准, 非可视窗) + F1 视口一次钉"
    + "最终锚 [1030,1150]",
    u.setScaleLog.length === 2 && u.setScaleLog[0][0] === "x"
    && u.setScaleLog[0][1] === 1030 && u.setScaleLog[0][2] === 1150
    && u.setScaleLog[1][0] === "y" && u.setScaleLog[1][2] === 84);
  const ySeen20c = [];
  let guard20c = 0;
  while (rafMap.size && guard20c++ < 200) {
    nowMs += 50;
    pump();
    if (u._qbBeat.anim) ySeen20c.push(u.scales.y.max);
  }
  ok("S20c 收敛: 终态 y == 全列钉值 84 且动画期零泵动(可视窗基准 63 被成对钉盖住 —— 判定帧/L0"
    + " 帧 y 钉行删除即红)",
    u._qbBeat.anim === null && ySeen20c.length > 0 && ySeen20c.every((v) => v === 84)
    && u.scales.y.max === 84 && u.scales.x.min === 1030 && u.scales.x.max === 1150);
}
  ok("L9c 摘要窗内桶数(schema=2): 余量列不计(t >= 尾t − span_s 现数), 缺 span_s/旧契约回落全列长"
    + " —— 变异面: 比较符/线常数/回落分支各自变异即红",
    (() => {
      // S7: 快照唯一真值 —— vm 自带 store 桩, 快照 points 取本场景 qbHistData.points
      const mkVmL = (data) => Object.assign(Object.create(self), {
        qbHistData: data,
        _qbStreams: { global: { store: { getSnapshot: () => ({ points: data.points || [], seq: 0 }) } } },
      });
      const win = { points: [{ t: 1000, up: 1, dl: 2 }, { t: 1010, up: 1, dl: 2 }, { t: 1020, up: 1, dl: 2 }],
        totals: [], limits: [], meta: { schema: 2, interval_s: 10, span_s: 20 } };
      const margin = { points: [{ t: 995, up: 1, dl: 2 }].concat(win.points),
        totals: [], limits: [], meta: { schema: 2, interval_s: 10, span_s: 20 } };
      const agg = { points: [null, { up: 5 }, null, { up: 7 }], totals: [], limits: [],
        meta: { interval_s: 3600 } };
      const r1 = mkVmL(margin)._qbSummaryOf("global");   // 余量点 995 < 1020-20=1000 -> 不计
      const r2 = mkVmL(agg)._qbSummaryOf("global");      // 旧契约回落全列长 4
      return !!r1 && r1.buckets === 3 && !!r2 && r2.buckets === 4
        && mkVmL(win)._qbSummaryOf("global").buckets === 3;
    })());
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));

"""


def test_frontend_qb_beat_kernel_battery():
    """节拍内核 S1 电池 + 接缝静态钉(plan 26-11-12-1139 §03 节奏模型/L0/L1, §06 S1 行)

    行为面(node 电池, 无 node 静默跳过, 同 _NODE_QB_TRAFFIC_PROBE 口径):
    1. 节奏公式四组(I1/I2): multiplier 1(1.5s->600ms)/2(3s->夹顶 1000)/8(12s->夹顶)/600s 长窗
      (夹顶); beat 下限 320 与非法 period 防御;
    2. 每拍时间线(§03 公式代码块): impact 0.12 / shift=shiftRatio×beat(防御夹取 [0.2,1] 与
      缺省 0.6)/ converge [0,0.6](t=0 起步 —— B5/D1; impact 窗 shown 已移动不再钉 prev) /
      tail = min(period-beat, 2000) 封顶非常驻(P5);
      animEnd <= beat <= 1000 全域扫(I1 真值在 t<=beat<=1s 完全落地的可验证面, 公式
      max(shiftRatio,0.6)×beat 不变);
    3. easeOut 单调无 overshoot(D9 禁 spring): 1000 采样单调不减、恒在 [0,1]、端点/特征值;
      越界夹取保留(p=clock/convergeMs 越界自然落 prev/target 端点); I4 全域 clock 扫
      (0..1.2×beat, 含 p>1 段)单调无 overshoot 且值恒 [prev,target];
    4. 0.75px 最小可见位移规则: 短窗播 L0 / 长序列(旧 2880 点 24h 形, F1 后生产不可达, 保留为内核行为钉)瞬时 / 0.75 边界(>=)/ 量不到宽瞬时;
    5. L1 双轨独立(I10/D2): 上传 Δ=0 恒 Lv.1 下限(F1 值>0) + 下载 Lv.3 各自正确; Δ 分档端点归属(0.005/0.05/0.30, 上限不变); 真 0/缺口轨恒静默;
      缺口轨 live=false 不插值(D4)/复活轨直落真值不造斜坡/分母可视下限防爆炸/0->0 守卫;
    6. 以显示值接续不回跳(I3): 打断中值作下一拍 prev, 上下行收敛序列单调落在 [prev,target] 内、
      终点恰真值; 积压一次落地面(J4/J7a-J7d: cells=ceil(积压/组距) 从实际显示视口锚起算,
      >=2 格 rewin 一次落地整份快照到最新尾(不逐格)—— 旧「2~4 格钳一格 / >4 格 rewin」两套退役);
      S3/S9c/S15 一次落地全链(手动 beat 仿真桩, 零自发起拍柄);
    7. 调度器行为面(_NODE_QB_BEAT_SCHED_PROBE: 真 mixin 方法 + **提交语义忠实 vendor 的桩 uPlot**
      (setScale 攒 pending、x 提交即 An(!0)、y 无钉按可视窗重算/有钉原样拷贝, S0 对照用例先证桩
      会漂移) + 假 rAF/时钟, 逐帧断言): 完整一拍(起拍视口摆回旧位 [xs0-old] + 尾点摆回显示值
      -> 逐帧 dx 单调收缩归零 + 两轨尾点单调收敛 + 收敛帧 setData 交还 auto/真值写回/强制轴重算,
      动画结束-判定 <= beat = I1 电池级)/打断接续(中断值作新拍 prev 不回跳, 旧 rAF 已摘)/页面
      隐藏暂停(时钟冻结零变化)与恢复接续(不吞隐藏时长不重播)/reduce 短路(零 rAF 零 setScale
      真值面) vs enabled=false 不短路(L0/L1 照常)/零变化拍 F6 环境层解绑(只跑 fx 的 impact
      窗, 数据面零 x 提交零改写; 真 0 全静默归 S7a)/长窗 0.75px(零 setScale 但尾点
      真变化仍收敛)/跨窗换档一次落地+显示锚钳一格滑入(视口一次钉 —— fx 照常在场, F6)/积压 > 4 格(cells > 4)
      rewin 数据一次落地(同 F6 口径; INV-2 cells 口径, 旧「roll 上界 dx0>2x step」判据退役)/
      _qbChartDestroy 先摘 rAF
      后销毁无残余帧;
    8. I4 纵轴定档电池级(评审 #1 回归钉): 起拍与每个 shift 帧 setScale("x") 成对补 setScale("y",
      全窗真值档位 yMax = store 快照字段(S2d: commit 按 _qbYRange x yCap 口径算入快照)) —— 动画全程 y 恒定零漂移(桩忠实复刻下,
      无钉时 y 会随偏置窗剔出窗沿峰值垂直跳), 收敛帧与 x 重申成对钉同值(终态与全列钉值同尺
      —— 余量列持峰时 auto 重推按锚窗可视基准会泵动, S20c 封堵); x/y 提交计数相等;
      零变化滚窗(S7b)与纯数值收敛帧(S8)的 y 钉面各自覆盖;
    9. rescale 在途拍收口(评审 #6 回归钉): _qbChartRescale 在插值中触发 -> 在途拍终止 + 真值
      直接落袋 + setData 交还(不留半帧), 后续无残余帧;
    10. S4-a 盘点轮补三面(plan §10 探针的电池级等价; F1 后 S7b 改钉 fx 恒在场 lv=1 —— 值>0 恒 >=Lv.1, 原「双轨静默零装饰」面收窄为真 0/缺口轨(
      调度器面 —— L0 窗口滚动照滚); F6/D3 后 S7 改钉零变化拍只跑 fx 的 impact 窗(数据面零
      x 提交零改写)+ S7a 真 0 全静默 + S12 零变化连拍 10 次 fx 即抛即清(叠加层零累积)/S12b
      真 0 连拍全静默; S13 动画中悬停读数面行为化(_qbHoverOf 读 Vue points 真值 30/60 不读 u.data 插值面 +
      索引越界与负值 null(I8 钳制) + 链中洞 gap=true 区段 mid —— 静态钉 i 的运行时等价,
      「动画中悬停 tooltip 取值用例」不再依赖真浏览器) + S13b 显式空值点对照(schema=2 洞位
      {t, dl:null, up:null}: _qbHoverOf 双 null 分支真执行, 空值点不出速率出缺口文案 + 真值点
      照常出速率对照 —— 该分支回退成 !p 时全电池仍绿的变异盲区封堵, 评审 T3-R2)。
    11. 尾锚显式视口(计划 26-11-22-0858 换代; 旧 F5 补尾格/_qbRollJudge/_qbPadTailColumns/
      方向B打断继承四层退役): 纯函数面 _qbAnchorJudge(数据锚 = max(st.anchor, tail) 单调 —— 旧窗
      响应晚到不回拖; 组距标称/名义窗长变化 或 积压 >= 2 格 -> rewin 一次落地(不逐格))+ _qbAnimAnchorAt(在途锚现值单点 —— 帧循环与打断续滑共用,
      公式漂移即续滑回跳)
      + _qbRetainHistory(GET 落地历史保留合并)+ _qbTrimStaleHead 余量线(span+2 组距) + 调度器面
      S14(零位移打断续滑全链)/S15(真滚动打断 —— 积压从在途位重算 >=2 格一次落地到最新尾)/
      S16(rewin 打断瞬时落地)/S17
      (单调锚不回拖)/S18(instant 档瞬时落地目标锚视口 —— 方向A恒定压缩变体随补点退役消失)/
      S19(建图拍底座: anchor/step/span 初值 + 建图初始视口播种)/S20b(余量列盲区封堵 —— 判定帧
      setScale("x") 行删除即红)/S20c(余量持峰 —— 判定帧/L0 帧 setScale("y") 行删除即红, 终态 y == 全列钉值);
      INV-2 场景行为电池(红绿双验)单列 beat_gate 电池文件 —— 场景枚举/检查点计数/红绿口径
      单点 = 该文件 docstring 测试计划, 此处不枚举免两处维护。
    接缝面(静态钉):
    a. 续拉快路逐字序(尾锚显式视口): 纯 setData 落袋三列原样 -> 同帧 _qbBeatStart(补点构造/
      继承捕获退役 —— 打断续滑由判定帧读自身在途锚, 锚不依赖列形状, 无捕获时序约束);
    b. 显式视口无条件落笔(判定帧 setScale("x", 锚视口) + y 成对钉档)与每帧锚平移
      (_qbAnimAnchorAt 单点)与收敛帧 setData + 显式视口重申的成对在位;
    c. x 轴右缘刻位过滤 + 标签逐帧现算(issue 26-11-17-0936 三次纠正): 模块级
      _qbDropRightEdgeSplits 建图后挂 axes[0].splits 丢掉 >= vMax-eps 的右缘刻位;
      tick freeze 整体退役, 收敛帧 u.redraw(false, true) 强制轴重算保留;
    d. reduce 短路判据读 AQB_FX_CFG 的 on 有效值(on=false 的 reduce 分量才短路, I7);
    e. _qbChartDestroy 先 _qbBeatCancel 再 u.destroy()(换肤/关抽屉终止在途动画不留半帧);
    f. 面板 beat 展示值复用 _qbBeatMs 单点(第二份 clamp 公式退场);
    g. BOM 纪律: rAF/performance.now/document.hidden 只出现在 mixin 方法域, 模块级头部零触碰
      (node 探针 eval 本文件的顶层约束);
    h. I3 反向钉: 调度器域零 destroy/new uPlot/零 loading 触碰(逐帧 commit 只走 setScale/redraw);
    i. tooltip 读数面接缝(I4/S7): _qbHoverOf 读 store 快照真值(_qbPointsOf) 不读 u.data —— 与 L1 尾点
      插值写面(u.data 绘制面)零交集, 动画期 tooltip 与已落袋真值逐字一致。
    k. 尾锚显式视口反向钉(计划 26-11-22-0858): 剥注释后 _qbRollJudge/_qbPadTailColumns/
      _qbInheritedViewport/_qbBeatVpRem/_qbPad 全文件零残留(四层退役件不得旁路回潮)/ 判定帧
      _qbAnchorJudge 单点消费(meta 组距标称/名义窗长)+ st.anchor/step/span 记账 / 收敛帧显式
      视口重申(dropPad slice 退役) / rescale 显式视口重申 / 悬停索引直通(单列恒等 —— 补点扣减
      退役) / yMax 全列扫描 + _qbLoad 取数窗口分量(stale 判据双路 + w0 快照)+ 历史保留合并
      单点(_qbRetainHistory 迁入 store.reconcileGet 后 chart 只调 store 消费)。
    l. _qbTrimStaleHead 源码单点钉(r1#5, S2c-SSE 后): 剥注释后 chart 零同名定义/零直接消费、
      store 恰一处定义且 store.ingestFrame 唯一消费(帧面经 store.ingestFrame 合入后 commit
      落袋) —— 行为电池之外封堵 chart 重长实现。"""
    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()
    store_js = open(os.path.join(shared, "qb_traffic_store.js"), encoding="utf-8").read()
    js_code = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    js_code = re.sub(r"//[^\n]*", "", js_code)
    # —— 接缝静态钉 ——
    # l. 修剪函数单点(r1#5): 行为电池只钉语义, 源码再多一份同名实现必须红。
    assert "function _qbTrimStaleHead(" not in js_code, \
        "chart 侧重长 _qbTrimStaleHead 定义(S1 快照缝: 纯函数只在 store 单点维护)"
    assert store_js.count("function _qbTrimStaleHead(") == 1, \
        f"store 修剪定义漂移: {store_js.count('function _qbTrimStaleHead(')}(恰一处)"
    n_trim = js_code.count("QBTrafficStore._qbTrimStaleHead(")
    assert n_trim == 0, f"chart 修剪消费面漂移: {n_trim}(S2c-SSE 后帧面零直调, 迁 store.ingestFrame)"
    ig = re.search(r"function ingestFrame\(points, tail, pts, opts\) \{\n(.*?)\n    \}", store_js, re.S)
    assert ig, "store.ingestFrame 定义漂移(S2c-SSE 帧数据变换单点)"
    assert ig.group(1).count("_qbTrimStaleHead(outPoints, trimS, o.anchorT)") == 1 \
        and js_code.count("st.store.ingestFrame(") == 1, \
        "保留窗修剪须在 store.ingestFrame 单点消费, chart 帧面经 ingestFrame 合入"
    # a. 快路逐字序(F5; 变长点列适配 26-11-18-0037 阶段 3; 方向B打断继承 2026-11-22):
    #    补尾格判定单点(stepNom = meta 组距标称)-> 打断继承捕获(先于 setData —— setData 会
    #    把视口重置成含补点全宽 auto, 之后再读只剩全宽态; 读的是 prev.data[0] = 拍 A 显示列
    #    补点在内)-> setData 落袋 -> _qbPad 记账 -> 同帧起拍带第三参(既有 setData/_qbBeatStart
    #    相邻语义保持)
    assert re.search(r"prev\.setData\(\[data\.xs, data\.up, data\.dl\]\);\n\s*"
                     r"this\._qbBeatStart\(scope, prev\);", js), \
        "续拉快路必须纯 setData 三列原样落袋 -> 同帧 _qbBeatStart(尾锚显式视口: 补点构造/继承" \
        "捕获退役 —— 打断续滑由判定帧读自身在途锚, 无捕获时序约束)"
    # b. S5 一拍一次提交 + 绘制层显示插值: 判定帧显式 setScale("x"/"y") 一次落真值; 动画帧
    #    只更新 st.dispAnchor / tracks[k].shown, 由 _qbDrawBegin(L0 画布平移)/_qbDrawTail(L1
    #    尾点叠描)消费 —— 帧里零 setScale、零 u.data 尾点改写(D9)。
    start_blk = re.search(r"_qbBeatStart\(scope, u\) \{\n(.*?)\n    \},", js_code, re.S)
    assert start_blk, "qb_traffic_chart.js 缺 _qbBeatStart(判定帧开工单点)"
    assert 'u.setScale("x", { min: vAnchor - j.span, max: vAnchor });' in start_blk.group(1), \
        "判定帧必须无条件显式落笔锚视口(尾锚显式视口不变量(1): setData 的列全宽 auto 恒偏宽," \
        "显式视口是唯一真值 —— 含零变化早退拍/reduce 拍; vAnchor = 滑动起点或目标锚)"
    frame_blk = re.search(r"_qbBeatFrame\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert frame_blk, "qb_traffic_chart.js 缺 _qbBeatFrame(每帧推进单点)"
    fb = frame_blk.group(1)
    assert "const anchor = _qbAnimAnchorAt(a);" in fb \
        and "if (anchor !== a.lastAnchor)" in fb \
        and "st.dispAnchor = anchor;" in fb, \
        "L0 每帧按真实毫秒推进并写入绘制层显示锚(单点 _qbAnimAnchorAt, 提交守卫单锚位)"
    assert 'u.setScale("x", { min: anchor - a.span' not in fb \
        and 'u.setScale("y", { min: 0, max: a.yMax })' not in fb \
        and "u.data[1][n - 1] = shown" not in fb \
        and "u.data[2][n - 1] = shown" not in fb, \
        "S5: 动画帧零二次 setScale / 零 u.data 尾点改写(data/scales 一拍一次真值)"
    assert "_qbDrawBegin(u) {" in js and "_qbDrawTail(u, tk) {" in js \
        and "drawClear: [(u) => this._qbDrawBegin(u)" in js \
        and "(u) => this._qbDrawTail(u, tk)" in js \
        and "(u) => this._qbDrawEnd(u)" in js, \
        "L0/L1 显示插值必须落在 draw hooks(画布平移 + 尾点叠描), 不落提交面"
    vpfn = re.search(r"function _qbAnimAnchorAt\(a\) \{\n(.*?)\n\}", js, re.S)
    assert vpfn and "_qbFxEaseOut(a.clock / a.tl.shiftMs)" in vpfn.group(1) \
        and "a.anchorFrom + (a.anchorTo - a.anchorFrom) * e" in vpfn.group(1) \
        and "_QB_FX_L0_SNAP_REM" in vpfn.group(1), \
        "在途锚现值必须单点 _qbAnimAnchorAt(easeOut + 末帧 ulp 吸附钳在单点内 —— 帧循环与打断" \
        "续滑共用, 两处公式漂移即续滑回跳)"
    assert "const _QB_FX_L0_SNAP_REM = 1e-3;" in js, \
        "L0 末帧 ulp 吸附阈值常量 _QB_FX_L0_SNAP_REM 缺位或未按第五次取证上调到 1e-3" \
        "(1e-4 不足: 真机 rem=1.71e-4 帧未钳零令 splits 首刻位单帧换格)"
    assert 'u.setScale("y", { min: 0, max: yMaxBeat });' in start_blk.group(1), \
        "判定帧 y 钉必须紧跟 x 显式视口(同一提交批, 缺 y = 该提交按可视窗重推 y)"
    sb = start_blk.group(1)
    assert sb.index('u.setScale("x", { min: vAnchor - j.span') \
        < sb.index('u.setScale("y", { min: 0, max: yMaxBeat });'), \
        "_qbBeatStart 的 y 钉必须紧跟 x 显式视口(同一提交批)"
    # S2d: yMax 计算迁入 store 快照(commit 落袋时按 points × yCap 算), chart 帧面只读快照,
    # 不在帧内现算峰值(也不按锚窗可视数据重推) —— 静态钉 store 定义 + chart 读点两侧。
    assert "function _qbYMaxOf(points, cap) {" in store_js \
        and "_qbYRange(dmax, cap)[1]" in store_js \
        and "snap = makeSnapshot(points, tail," in store_js \
        and "_qbYMaxOf(points, yCap)" in store_js, \
        "yMax 必须由 store.commit 落袋时按 _qbYMaxOf(points,yCap) = _qbYRange × cap 口径算入快照"
    assert "stSrc.store.getSnapshot()" in sb and "const yMax = ySnap ? ySnap.yMax" in sb, \
        "判定帧 y 钉必须从 store 快照读 yMax(S2d: 不在帧内现算峰值, 不按锚窗可视数据重推)"
    conv_blk = re.search(r"_qbBeatConverge\(scope, u\) \{\n(.*?)\n    \},", js_code, re.S)
    assert conv_blk, "qb_traffic_chart.js 缺 _qbBeatConverge(收敛帧单点)"
    # S3 删二次落地(plan 26-12-09-0651 §04): 真值已在判定帧由快路 setData 一次落袋, 收敛帧
    # 整条删除二次 setData / 成对 setScale / 尾点摆回 / 二次落 y 档 —— 只留轴重申 + 锚同步 +
    # tail 相位 + 轨 shown 收口(下一拍前置守卫两态判据), 不得再写 u.data / u.scales。
    conv_body = conv_blk.group(1)
    assert "u.setData(" not in conv_body and "u.setScale(" not in conv_body \
        and "u.data[1]" not in conv_body and "u.data[2]" not in conv_body \
        and "st.yMax =" not in conv_body and "a.yMaxNext" not in conv_body, \
        "收敛帧不得二次写 data/scales/y 档(一拍一次落地): 旧 setData([u.data...]) + 成对 setScale" \
        " + 尾点摆回 + st.yMax = yMaxEnd 整条删除"
    assert "u.redraw(false, true);" in conv_body and "this._qbFxAnchorSync(u);" in conv_body \
        and conv_body.index("u.redraw(false, true);") < conv_body.index("this._qbFxAnchorSync(u);"), \
        "收敛帧只留绘制面职责: redraw(false,true) 强制轴重算 + 锚同步(尾相位衔接在后)"
    # 判定帧一次钉真值档: yMaxBeat = yMax(store 快照), 记账 st.yMax 同帧换, 不再有
    # 「先显示档后真值档」两次落档(yMaxPrev / yMaxNext 延后换档整条删除)。
    assert "const yMaxBeat = yMax;" in sb and "st.yMax = yMaxBeat;" in sb \
        and "yMaxPrev" not in sb and "yMaxNext" not in sb, \
        "判定帧必须从 store 快照 yMax 一次钉真值档(st.yMax 同帧换), 不得延后到收敛帧二次落档"
    # d2. F5-3 GET 换列重基(plan 26-11-26-2333 §03 F5-3, S4-1): 判定帧双轨推进必须过换列
    #     重基单柄(swap 标记消费即清, prev 取新列尾同 t 点 —— 旧 shown 不跨换列写进新列尾);
    #     换列标记置位面在 _qbStreamOnLoad(GET 落袋 = 对账基准单点)。行为面 = gate 电池 G14。
    assert "_qbFxTrackNext(swapped ? null : tr.up" in sb \
        and "_qbFxTrackNext(swapped ? null : tr.dl" in sb \
        and "stQ.swap = false;" in sb, \
        "判定帧缺 GET 换列重基单柄(旧 shown 跨换列收敛 = t=0 把旧显示值写进新列尾, 末段端点" \
        "错位一拍靠收敛帧纠正, S4-1)"
    assert "st.swap = true;" in js \
        and js.index("st.swap = true;") > js.index("_qbStreamOnLoad(scope, data, oldPoints) {"), \
        "GET 落袋缺换列标记置位(F5-3: 显示列按对账基准重建后 L1 显示连续性断点, 下一判定帧重基)"
    # c. x 轴右缘刻位过滤 + 标签逐帧现算(issue 26-11-17-0936 第三次纠正): 模块级包装单点
    conv_body = conv_blk.group(1)
    #    建图后挂 axes[0].splits, 丢掉 >= vMax - eps 的右缘刻位; tick freeze 整体退役。
    assert "const _QB_X_SPLIT_EPS = (max) => Math.max(1e-9, Math.abs(max) * 1e-12);" in js, \
        "右缘刻位容差必须模块级单点 eps=max(1e-9, |vMax|×1e-12)"
    assert "function _qbDropRightEdgeSplits(generator) {" in js \
        and "return raw.filter((v) => v < max - eps);" in js, \
        "x 轴 splits 包装必须丢掉 >= vMax - eps 的右缘刻位(最右纵线每两拍进出根治)"
    assert "u.axes[0].splits = _qbDropRightEdgeSplits(u.axes[0].splits);" in js, \
        "建图后必须把包装挂到 x 轴 splits(uPlot 建图时已把默认 generator 规范化进 axes[0].splits)"
    assert "_qbTickFreeze" not in js, \
        "tick freeze 必须整体退役(只冻文字不冻刻位 -> 标签与纵线错相跳)"
    assert "{ ...axis, values: (u, splits) => splits.map((ts) => this._qbTickLabel(ts, scope)) }," in js, \
        "x 轴标签必须每帧从实时 splits 现算(不得缓存/冻结)"
    # issue 26-11-17-0936 二次纠正(保留): L0 末帧钳零后收敛帧 scale 与末帧逐位相同, uPlot
    # 不置轴重算脏标记 -> 本次轴值不刷新。收敛帧强制 mt=true 重算一次(轴重申, 不写 data/scales)。
    assert "u.redraw(false, true);" in conv_body, \
        "收敛帧必须 u.redraw(false, true) 强制重算 axes(scale 未变时 uPlot 不会重算 _values, " \
        "轴值刷新慢一拍 = issue 26-11-17-0936 二次根因回潮)"
    # d. reduce 短路读有效值单点(on = enabled && !reduce 的 S0-b 产物)
    assert "cfg.enabled === true && cfg.on === false" in start_blk.group(1) \
        and "window.AQB_FX_CFG" in start_blk.group(1), \
        "reduce 短路必须读 AQB_FX_CFG.on 有效值(只有 reduce 分量短路, enabled=false 不短路 —— §05.6)"
    # e. 销毁终止: _qbBeatCancel 先于 u.destroy()(换肤/关抽屉不留半帧)
    destroy_blk = re.search(r"_qbChartDestroy\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert destroy_blk and "_qbBeatCancel(" in destroy_blk.group(1) \
        and destroy_blk.group(1).index("_qbBeatCancel(") < destroy_blk.group(1).index("u.destroy()"), \
        "_qbChartDestroy 必须先摘节拍 rAF 再销毁图(终止在途动画, 不留半帧)"
    # f. 面板 beat 展示值复用单点(第二份公式退场)
    assert "Math.round(_qbBeatMs(this._qbFxCurPeriodMs()))" in js \
        and "Math.min(1000, Math.max(320" not in js, \
        "beat 展示值必须复用 _qbBeatMs 单点(内联 clamp 公式不得回潮 —— 双写即漂移)"
    # g. BOM 纪律: 模块级头部(window.AQB_QB_TRAFFIC 之前)**代码**零 BOM 触碰(注释先剥掉 ——
    #    注释里提到这些 API 是纪律说明不是调用)
    head = js.split("window.AQB_QB_TRAFFIC = {")[0]
    head_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", head, flags=re.S))
    for bom in ("requestAnimationFrame", "performance.now", "document.hidden", "cancelAnimationFrame"):
        assert bom not in head_code, f"模块级头部代码不得触碰 BOM: {bom}(node 探针 eval 约束, 只准方法域惰性取)"
    # h. I3 反向钉: 调度器域零销毁重建/零 loading 触碰(逐帧 commit 只走 setScale/redraw)
    for blk in (start_blk.group(1), frame_blk.group(1), conv_blk.group(1)):
        assert "new uPlot" not in blk and "destroy(" not in blk and "loading" not in blk, \
            "节拍调度器域不得 destroy/new uPlot/触碰 loading 空态(I3 不闪; 逐帧 commit 只走 setScale/redraw)"
    assert "u.redraw();" in frame_blk.group(1), \
        "纯数值收敛帧(视口未动)必须显式 redraw 重建路径(尾点插值才可见)"
    # i. tooltip 读数面接缝(I4/S7): hover 读 store 快照真值, 与 L1 插值写面(u.data)零交集
    hover_blk = re.search(r"_qbHoverOf\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert hover_blk and "_qbPointsOf(scope)" in hover_blk.group(1) and "u.data" not in hover_blk.group(1), \
        "悬停取值必须读 store 快照真值(_qbPointsOf), 不得读 u.data —— L1 尾点插值写在 u.data 绘制面, 两面零交集"
    # j. rescale 在途拍收口(发现 #6): _qbChartRescale(y 切档/限速变化两入口)在在途拍内触发
    #    必须先落真值 + 终止拍, 再 setData 重排(否则动画帧的 y 钉盖过新档位
    #    一拍、偏置视口与新档位错配一帧); x 重申 + y 成对钉在位(钉 b 同款成对形态 ——
    #    静态钉面: 列与锚窗同形时行为电池拦不住 y 钉行被删); 行为面 = 调度器电池 S11
    rescale_blk = re.search(r"_qbChartRescale\(scope\) \{\n(.*?)\n    \},", js, re.S)
    assert rescale_blk, "qb_traffic_chart.js 缺 _qbChartRescale(y 轴重排单点)"
    rb = rescale_blk.group(1)
    assert "st.anim" in rb and "_qbBeatCancel(" in rb, \
        "_qbChartRescale 必须收口在途拍(落真值 + _qbBeatCancel), 再 setData 重排"
    assert rb.index("_qbBeatCancel(") < rb.index("u.setData([u.data[0], u.data[1], u.data[2]]);"), \
        "_qbChartRescale 必须先终止在途拍再 setData(重排不改数据, 终止即落真值不留半帧)"
    assert 'u.setScale("x", { min: stR.anchor - stR.span, max: stR.anchor });' in rb \
        and rb.index("u.setData([u.data[0], u.data[1], u.data[2]]);") \
        < rb.index('u.setScale("x", { min: stR.anchor - stR.span'), \
        "rescale 的 setData 交还列全宽 auto 后必须重申显式锚视口(尾锚显式视口不变量(1); 旧" \
        " dropPad slice/_qbPad 归零随单列恒等退役)"
    assert 'u.setScale("y", { min: 0, max: yMax });' in rb \
        and rb.index('u.setScale("x", { min: stR.anchor - stR.span') \
        < rb.index('u.setScale("y", { min: 0, max: yMax });') \
        and "stStore.updateConfig({ yCap: this._qbYCapOf(scope) })" in rb \
        and "ySnap.yMax" in rb, \
        "rescale 的 y 钉必须紧跟 x 重申成对; S2d: 换档经 store.updateConfig(yCap) 重算快照 yMax, " \
        "帧面只读 ySnap.yMax 不再现算(锚窗重推两把尺/不成对钉回退旧档一拍)"
    # S2d r1-F1: 配置变化不得 bump 数据 seq —— rescale 走 updateConfig 且不得同步 renderSeq,
    # 否则 setData 用旧 u.data 却把待渲染数据拍误标已渲染(陈旧显示窗), 破坏批次5 幂等。
    assert "stStore.commit(" not in rb and ".renderSeq =" not in rb, \
        "rescale 纯配置变化必须走 store.updateConfig(不 bump seq), 不得 commit 也不得同步 " \
        "renderSeq(否则待渲染数据被误标已渲染, 破坏批次5 同 seq 幂等/一拍一次渲染)"
    # k. 尾锚显式视口反向钉(计划 26-11-22-0858): 四层退役件剥注释后全文件零残留(不得旁路
    #    回潮) + 判定帧 _qbAnchorJudge 单点消费 + st.anchor/step/span 记账 + 悬停索引直通
    #    (单列恒等)+ yMax 全列扫描 + _qbLoad 取数窗口分量 + 历史保留合并单点。
    js_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", js, flags=re.S))
    assert "_qbRollJudge" not in js_code and "_qbPadTailColumns" not in js_code \
        and "_qbInheritedViewport" not in js_code and "_qbBeatVpRem" not in js_code, \
        "尾锚显式视口退役件(_qbRollJudge/_qbPadTailColumns/_qbInheritedViewport/_qbBeatVpRem)" \
        "剥注释后全文件零残留(回潮即绕过三不变量)"
    assert "_qbPad" not in js_code, \
        "补点记账 u._qbPad 剥注释后零残留(单列恒等: store 列 == 显示列, 补点面不得回潮)"
    assert "const j = _qbAnchorJudge(st, xs[n - 1]," in start_blk.group(1) \
        and "st.anchor = j.anchor;" in start_blk.group(1) \
        and "st.step = j.step;" in start_blk.group(1) and "st.span = j.span;" in start_blk.group(1), \
        "判定帧必须走 _qbAnchorJudge 单点(meta 组距标称/名义窗长入参)+ st.anchor/step/span " \
        "跨拍记账(单调锚与换档判据的单点消费面)"
    assert "this[def.hoverIdx] = idx;" in js \
        and "idx - (u._qbPad" not in js_code, \
        "悬停索引必须直通(单列恒等: store 列 == 显示列, 补点扣减面随补点退役)"
    assert "for (const p of points)" in store_js \
        and "if (up != null && up > dmax) dmax = up;" in store_js \
        and "if (dl != null && dl > dmax) dmax = dl;" in store_js \
        and "function _qbYMaxOf(" not in js_code, \
        "S2d: yMax 全列扫描迁入 store._qbYMaxOf(up/dl 两列逐点), chart 帧面零扫描(列即真值)"
    assert "const fromAnchor = anchorHold != null ? anchorHold : anchorTo - j.delta;" in start_blk.group(1) \
        and "const anchorPrev = j.rewin && j.step > 0" in start_blk.group(1) \
        and "? Math.max(fromAnchor, anchorTo - j.step) : fromAnchor;" in start_blk.group(1) \
        and "const disp = anchorTo - anchorPrev;" in start_blk.group(1), \
        "判定帧视口锚三态必须经 fromAnchor/anchorPrev/disp 单点(打断续滑 anchorHold 与上一收敛锚统一;" \
        " rewin 钳一格滑入 —— 全新位移拍与打断续滑拍同路, 旧 roll 伪真继承特判退役)"
    # 取数窗口分量钉(不变量(3))在 test_frontend_qb_traffic_chart_wiring(_qbLoad 块在该电池钉)。
    assert "function _qbRetainHistory(" not in js_code \
        and store_js.count("function _qbRetainHistory(") == 1 \
        and "var _qbRetainHistory = QBTrafficStore._qbRetainHistory;" in store_js \
        and "const oldPoints = this._qbPointsOf(scope);" in js \
        and "st.store.reconcileGet(" in js \
        and "_qbRetainHistory(oldPoints, pts, keepLine)" in store_js \
        and "_qbRetainHistory(oldPoints, points, keepLine)" in store_js, \
        "GET 落地必须走历史保留合并单点(定义只在 store.reconcileGet / chart 只调 store —— 余量列回填, G-B 防回潮)"
    # —— 行为面 node 电池(纯函数面 + 调度器行为面各一发) ——
    node = shutil.which("node")
    if not node:
        return
    for probe, tag in ((_NODE_QB_BEAT_PROBE, "节拍内核"), (_NODE_QB_BEAT_SCHED_PROBE, "节拍调度器")):
        proc = subprocess.run(
            [
                node, "-e", _NODE_STDIN_WRAPPER,
                os.path.join(shared, "qb_traffic_store.js"),
                os.path.join(shared, "qb_traffic_chart.js")
            ],
            input=probe,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
        assert proc.returncode == 0, f"{tag} node 电池跑挂: {proc.stderr.strip()}"
        report = json.loads(proc.stdout.strip().splitlines()[-1])
        assert report["failed"] == [], \
            f"{tag}电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"


def test_f2_rev_stamp_and_f4_snapshot_truth():
    """F2 响应式版本戳(每拍 store.commit 递增 + 快照读 computed 依赖) + F4 分叉行为断言。

    F2: 删 d.points 镜像写后快照(非响应式)取值的 computed 只在 GET 整列替换时失效;
        补一个 Vue 可跟踪的版本戳字段, 两处 commit 落袋各递增一次, 四个 computed 读它。
    F4: 桩 store 快照 points 与 d.points 取不同值, 断言 _qbHoverOf / 摄取输入读快照真值
        (旧镜像 d.points 副本不作为真值来源)。node 电池真跑, 无 node 静默跳过。
    """
    shared = os.path.join(STATIC_ROOT, "shared")
    js = open(os.path.join(shared, "qb_traffic_chart.js"), encoding="utf-8").read()
    js_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", js, flags=re.S))
    # F2 静态: 版本戳在 mixin data() 里声明(Vue 2 mixin data 合并进实例 => 响应式)
    assert "data() { return { _qbStoreRev: 0 }; }" in js_code, \
        "F2: 版本戳必须在 mixin data() 声明(Vue 可跟踪), 不得只挂普通实例字段"
    # F2 静态: 两处 store.commit 落袋各 bump 一次(帧面 + GET 对账), 恰两处
    assert js_code.count("this._qbStoreRevBump();") == 2 \
        and js_code.count("st.store.commit(") == 2, \
        "F2: 每拍 commit 必须各递增一次版本戳(帧面/GET 对账两处落袋)"
    # F2 静态: 读快照的四个 computed 都登记版本戳依赖
    for name in ("qbCurPoints", "qbCurHover", "qbCurSeamHint", "qbCurSummary"):
        blk = re.search(name + r"\(\) \{\n(.*?)\n    \},", js_code, re.S)
        assert blk and "this._qbStoreRev" in blk.group(1), \
            f"F2: {name} 必须读版本戳(快照非响应式, 靠版本戳每拍失效)"

    node = shutil.which("node")
    if not node:
        return
    probe = r"""
const fs = require("fs");
global.window = {};
global.document = { hidden: false };
const src = fs.readFileSync(process.argv[1], "utf8");
const T = new Function(src + "\nreturn { methods: window.AQB_QB_TRAFFIC.methods,"
  + " computed: window.AQB_QB_TRAFFIC.computed, data: window.AQB_QB_TRAFFIC.data };")();
const M = T.methods, C = T.computed;
const checks = [];
const ok = (n, cond) => checks.push([n, !!cond]);

// —— F2: 版本戳每拍递增 + computed 依赖 ——
const bumpVm = T.data.call({});
M._qbStoreRevBump.call(bumpVm);
M._qbStoreRevBump.call(bumpVm);
ok("F2 版本戳每拍递增(两拍 -> 2)", bumpVm._qbStoreRev === 2);
let rev = 0, reads = 0;
const vmR = Object.assign(T.data.call({}), M, {
  qbCurScope: "global", qbHistHoverIdx: -1, qbHistHoverLeft: 0,
  qbCurData: { points: [{ t: 1, up: 2, dl: 3 }], meta: {} },
  qbHistData: { points: [{ t: 1, up: 2, dl: 3 }], meta: {} },
});
Object.defineProperty(vmR, "_qbStoreRev", { get: () => { reads++; return rev; }, configurable: true });
C.qbCurPoints.call(vmR);
ok("F2 qbCurPoints 依赖版本戳", reads >= 1);
const r1 = reads; C.qbCurHover.call(vmR); ok("F2 qbCurHover 依赖版本戳", reads > r1);
const r2 = reads; C.qbCurSeamHint.call(vmR); ok("F2 qbCurSeamHint 依赖版本戳", reads > r2);
const r3 = reads; C.qbCurSummary.call(vmR); ok("F2 qbCurSummary 依赖版本戳", reads > r3);

// —— F4: 快照 points 与 d.points 分叉 -> 取快照真值 ——
const SNAP = [{ t: 1030, up: 11, dl: 22 }, { t: 1060, up: 33, dl: 44 }];
const OLD = [{ t: 1030, up: 99, dl: 88 }, { t: 1060, up: 77, dl: 66 }];
let ingestBase = null;
const vm4 = Object.assign(T.data.call({}), M, {
  qbHistData: { points: OLD, limits: [], meta: { interval_s: 30 } },
  qbHistHoverIdx: 1, qbHistHoverLeft: 0, _qbChartWs: { global: 800 },
  fmtTime: (t) => "T" + t, _qbCharts: {},
  _qbStreams: { global: { want: true, seq: null, lastT: 0, store: {
    getSnapshot: () => ({ points: SNAP, tail: [] }),
    ingestFrame: (base, tail, pts, opts) => {
      ingestBase = base;
      return { changed: false, advanced: false, points: base, tail: [] };
    },
    fxChanges: () => [], commit: () => {},
  } } },
});
const h4 = M._qbHoverOf.call(vm4, "global");
ok("F4 悬停取 store 快照真值 33/44(非 d.points 旧副本 77/66)",
  !!h4 && h4.up === 33 && h4.dl === 44 && h4.up !== OLD[1].up);
M._qbStreamFrame.call(vm4, "global", { seq: 1, points: [{ t: 1090, up: 55, dl: 66 }] });
ok("F4 摄取输入取 store 快照真值(非 d.points 旧副本)", ingestBase === SNAP && ingestBase !== OLD);

console.log(JSON.stringify({ total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]), ok: checks.filter((c) => c[1]).length }));
"""
    proc = subprocess.run(
        [node, "-e", _NODE_STDIN_WRAPPER, os.path.join(shared, "qb_traffic_chart.js")],
        input=probe,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace"
    )
    assert proc.returncode == 0, f"F2/F4 node 电池跑挂: {proc.stderr.strip()}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], \
        f"F2/F4 电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"
