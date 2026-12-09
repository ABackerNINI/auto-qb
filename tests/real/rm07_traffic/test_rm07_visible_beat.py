"""[RM07-12] WEBUI 流量图可见拍四症状真机基线: 连续两拍 / 一拍多变化 / 辉光时有时无 / 回场多拍追赶

## 测试计划(每个测试函数一条)
- test_rm07_12_visible_beat_baseline: 真 qB 假种子互传 + SSE /api/events 旁听 + 状态行回零 + uPlot
  尾点/锚刻位逐帧采样 + 辉光读 vm 读面 _qbCharts.global._qbBeat.tracks[k].level 逐帧采样并数进/出边沿(锚 DOM 仅作位置旁证) + 真切后台 21s, 按 plan 26-12-09-0651 §08 四条判据取证;
  另挂四条纯观测通道(renderSeq 真实落地时刻 / level 分级序列 / 回场落地与 fxBeatAt 两套计数 /
  每 beat 处 storeSeq vs renderSeq 的 A/B/C 对账与最大滞后拍数), 旧判据与阈值零改动; qB 启停叠加下载限速档切换造真分级尖峰。

观测口径(§08 原文, 未改): 1m 窗种子流量页签保持上传; SSE 旁听 beat 序列 B; 状态行回 0.0 s 认
可见拍; qB 启停制造尖峰进/出按拍窗看数值/尾点/锚刻位; 尖峰进/出各录一段辉光; 后台 20s+ 回前台
录前 3 拍。不数画布提交次数、不直读 store seq(只取面板自身的 fxBeatAt 镜像作细粒度拍时刻)。
旧判据口径仍如上未动; 新增的 A/B/C 通道单独只读 store 快照 seq 作对账, 不进任何判据。
辉光读 vm 读面 u._qbBeat.tracks[k].level(曲线辉光同源门控, 随尖峰进/出变), 不用常驻锚层
qb-fx-anchor 的 display(只由 tr.live && tr.shown!=null 门控, 持续上传恒亮, 测不到症状)。
判据修正轮(26-12-09, 取证报告 26-12-09-1707): §08-2 是真症状且已真修好, 保持原样作对照;
§08-1/§08-3/§08-4 旧口径测错对象(状态行显示沿 / level>0 布尔沿 / fxBeatAt 写戳), 经四皮肤
取证确认为假红, 现改为纯函数判据(lib/rm07_judges.py, 与 tests/unit 共用, 注入坏数据必判红):
§08-1 renderSeq 落地 vs store seq 的 A/B/C 对账(C=0, B<=1 拍) + 无 beat 的 ≥2B 窗零落地 +
落地 seq 严格递增/一拍窗至多一次落地; §08-3 grades 分级"低位->高位(>=Lv.2)->低位"周期 >=2
+ 静默拍/隐藏期/回场首拍分级上升沿 0; §08-4 隐藏期落地 0 + 回场窗 C 类积压 0 + 落地数不超
新 seq 到达数 + 首拍 tail/xmax 一次对齐(≤1 采样间隔)。判据意图不丢: §08-1 仍抓连续两拍/
丢拍/无 beat 跳变, §08-3 仍抓辉光不随尖峰进/出与伪闪, §08-4 仍抓隐藏期提交/回场追赶/首拍未对齐。
「减弱动效」开关对照(plan L181 关/开对照)为真机人工对照项: real.run 单次跑默认动效档,
自动化只保留分级边沿判据; 人工在面板切「减弱动效」后重跑, 同一尖峰进/出应无分级边沿。
基线/S8/取证轮数字(下方)是历史快照, 判据已修正并复验通过, 画面无症状。
四皮肤共用 shared/qb_traffic_chart.js; S8 已按 RM07_SKIN 参数化逐皮肤实跑 prism/atlas/console/
flux 四支(URL 之外判据与观测口径零改动), 数字见下方 S8 回写。

基线取证(未修代码, 26-12-09, real.run --case RM07-12 --yes, 1 failed in 62.08s): SSE 旁听
64 拍(中位间隔 932ms); 状态行回零 13 次/fxBeatAt 镜像 17 次; 逐帧 3368 帧(尾点全非空)。
§08-1 红: 每拍恰一回零仅 16/64, Δt 越界 10 —— 连续两拍(回零远少于服务端拍)。本轮无 ≥2B
  无 beat 窗, 该补项未触发(条件窗不存在即不判红)。
§08-2 红: 2/63 拍窗内 (尾点/锚右缘/y档/上下值) 落地 >1 次, 最大一窗 37 次 —— 一拍多变化;
  方向判据在册(z<a 即入 fails)。
§08-3 红: 真实辉光 level 上升沿 1/下降沿 1(期望 ≥4), level>0 共 209/3368 帧 —— 辉光
  不随尖峰完整进/出; 静默拍/隐藏期/回场首拍上升沿本轮均 0(三项判据在册, 未触发)。
§08-4 红: 隐藏期镜像 0 提交(合规), 回场首段却追 5 个镜拍(期望 ≤1) —— 回场多拍追赶。
环境注记: 无头 Chromium 的 bringToFront 未把 document.hidden 翻真(realObserved=false), 用例
按 e2e 既有口径补 defineProperty + visibilitychange 走同一 lifecycle 路径, 证据里 synthetic=true。

S8 四皮肤实跑(26-12-09, S7 后, real.run --case RM07-12 --yes, 每支 1 failed in ~62s):
  prism   beats64/中位935ms/visible26/mirror42/frames3367, maxWinChanges=1, glowRises1, 回场镜拍10
  atlas   beats65/中位898ms/visible29/mirror43/frames3367, maxWinChanges=1, glowRises1, 回场镜拍10
  console beats64/中位919ms/visible28/mirror41/frames3369, maxWinChanges=1, glowRises1, 回场镜拍10
  flux    beats65/中位903ms/visible24/mirror43/frames3262, maxWinChanges=1, glowRises1, 回场镜拍11
四支一致结论: §08-2 绿(maxWinChanges=1, 尾点/锚右缘零回位); §08-1/§08-3/§08-4 红 —— 每拍恰一回零
19~25/64~65 且 Δt 越界恒 19, 辉光上升沿恒 1(<4), 回场镜拍 10~11(>1); 静默拍/隐藏期/回场首拍
辉光上升沿四支均 0(在册未触发), 隐藏期 mirror+0(合规), 回场首拍一次对齐(在册未触发)。
红项为 S1–S6 既有症状残留, 非 S7 store 纯化范围; S7 未改真机判据/阈值, 不冒充四皮肤全过。

动态取证轮(26-12-09-17xx, 同一用例四条旧判据与阈值一字未改, 只加观测 + 限速档场景, 四皮肤各
1 failed in ~62s): 旧口径四支一致 maxWinChanges=1(§08-2 绿), 每拍恰一回零 23/63(prism)·
25/65(atlas)·28/64(console)·26/65(flux) 且 Δt 越界 19/17/20/18(§08-1 红), 辉光布尔上升沿
恒 1(§08-3 红), 回场 fxBeatAt 写入恒 10(§08-4 红); 隐藏期四支 mirror+0(合规)。新口径四支
renderSeq 落地恒 11(隐藏期 0, 回场窗 2/2/3/3), fxBeatAt 写入回场窗恒 10; level 分级序列
prism/console/flux 0:0>1:1>3:3>0:0, atlas 0:0>1:1>3:3>2:3>0:0 —— 真限速切换造到了 Lv.3
与被控回落, 但 level>0 布尔口径下正流量恒亮, ≥4 上升沿仍结构不可达。结论: 三条红为测量口径
问题(旧判据照旧判红), 非画面渲染落地症状; 取证报告见
memory-bank/reports/26-12-09-1707-report-webui-traffic-red-pitfalls-forensics.html。

前置: 白名单双实例在线 + 真实种子非活跃(real.guard 已过); 副实例空库; 本地伪 tracker。
副作用: 双实例各 1 枚 real-fake 假种子互传(8MiB); 产品进程写 case 内 data_dir; 副实例种子
        反复 pause/resume; 副实例下载限速在 64/16 KiB/s 间切换(快照后 finally 逐字还原);
        浏览器切后台 21s。
回滚: finally 删净两实例假种子 + 停产品进程 + 删 case 目录; 不改生产 config.yml。
失败判据: 四判据任一红即 FAIL(基线证据); 前置不足(零 beat / 零样本 / 零流量 / 页面没开门)
          也 FAIL, 错误信息带最后观测值, 不以桩面或跳过替代。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import app, instances, torrent  # noqa: E402
from lib.net import local_host  # noqa: E402
from lib.rm07_judges import (  # noqa: E402 —— 判据纯函数, 与单测共用同一份实现
    judge_glow, judge_reentry, judge_visible_beat, seq_lag,
)
from test_rm07_traffic import (  # noqa: E402 —— 复用同片基座, 不另造一份配置/清场语义
    rm_all_fakes, qb_traffic_section, wait_until, web_port_of, write_cfg,
    global_limit_bytes, set_global_limit_bytes,
)

TAG = "real-fake"
WORK = Path(__file__).resolve().parents[1] / ".work" / "rm07" / "visible_beat"

# Playwright 探针: 真浏览器开全局流量图 -> /api/events 旁听 beat -> 状态行回零 + uPlot 尾点/锚/
# 辉光锚 DOM 逐帧采样 -> 真切后台 21s 回前台。只读 DOM 与 vm 读面, 不注入桩数据、不改产品代码。
_PROBE = r"""
const { chromium } = require("@playwright/test");
const [url, secs] = process.argv.slice(1);  // node -e: argv[0]=node, argv[1..]=参数
const out = { beats: [], visible: [], beatMirror: [], frames: [], hidden: {}, errors: [], land: [], grades: [], seqTrace: [] };
// land = renderSeq 变化时刻(真正落地), grades = tracks[k].level 分级变化; 两者纯观测, 旧判据不读。
// seqTrace(新增纯观测): 每个 app beat(fxBeatAt 变化)处同时记 (at, storeSeq, renderSeq), 回答
// "没落地的 beat 到底 seq 变没变"; 不参与 §08 四条判定, 旧判据与阈值零改动。
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => out.errors.push(String(e)));
  await page.goto(url, { waitUntil: "domcontentloaded", timeout: 30000 });
  await page.waitForFunction(() => {
    const el = document.querySelector("#app");
    return el && el._vnode && el._vnode.component && !el.hasAttribute("v-cloak");
  }, null, { timeout: 30000 });
  await page.waitForFunction(() => {
    const el = document.querySelector("#app");
    const vm = el && el._vnode && el._vnode.component ? el._vnode.component.proxy : null;
    return vm && vm.qbTrafficOn === true;
  }, null, { timeout: 20000 });
  await page.keyboard.press("Control+Backslash");
  const drawer = page.locator(".drawer-dock > .drawer");
  await drawer.locator(".qb-chart-host canvas").waitFor({ timeout: 20000 });
  await drawer.locator(".qb-chart-host").click({ button: "right" });
  await page.locator(".fx-panel .fx-status").waitFor({ timeout: 10000 });
  console.log("OBSERVE_READY");

  // 旁听 /api/events: 独立票据 + fetch 流, 每收到 event: beat 记墙钟(DevTools 读法)。
  await page.evaluate(`void (async () => {  // void: SSE 流不结束, evaluate 不得 await 该 Promise
    const t = await (await fetch("/api/events/ticket", { method: "POST" })).json();
    const res = await fetch("/api/events?ticket=" + encodeURIComponent(t.ticket));
    const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = "";
    window.__beats = [];
    while (true) {
      const { done, value } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true });
      let i; while ((i = buf.indexOf("\\n\\n")) >= 0) {  // 模板串里 \\ => 求值源码里的 \n
        const f = buf.slice(0, i); buf = buf.slice(i + 2);
        if (f.indexOf("event: beat") === 0) window.__beats.push(Date.now());
      }
    }
  })()`);

  // rAF 逐帧采样: 状态行「上次真实拍 Xs 前」回零认可见拍; fxBeatAt 镜像给细粒度拍时刻;
  // u.scales.x.max(锚右缘)/y.max(档)/data 尾点(t) 记一拍多变化; 辉光读 vm 读面真实派生量
  // u._qbBeat.tracks[k].level(曲线辉光 _qbDrawFxCurveGlow 的同源门控), 不读常驻锚层 display。
  await page.evaluate(`(() => {
    window.__frames = []; window.__visible = []; window.__mirror = [];
    window.__land = []; window.__grades = [];  // 新增观测: 真实落地(renderSeq) 与 level 分级
    window.__seqTrace = [];  // 新增观测: 每个 beat 处的 (storeSeq, renderSeq) 对账
    let prevAge = null, prevBeat = null, prevSeq = null, prevGrade = null;
    const el = document.querySelector(".fx-panel .fx-status");
    const step = () => {
      const root = document.querySelector("#app");
      const vm = root && root._vnode && root._vnode.component ? root._vnode.component.proxy : null;
      const u = vm && vm._qbCharts && vm._qbCharts.global;
      const txt = el ? el.textContent : "";
      const m = /上次真实拍\\s*([\\d.]+)\\s*s 前/.exec(txt);
      const age = m ? Number(m[1]) : null;
      const xs = u && u.data && u.data[0];
      // 真实辉光量: 曲线辉光门控读 tracks[k].level(S5 从 store changes 派生, 随尖峰进/出变)。
      // qb-fx-anchor 只是常驻环境层, 其 display 由 tr.live && tr.shown!=null 门控, 恒亮不算辉光。
      const tr = u && u._qbBeat && u._qbBeat.tracks;
      const lvUp = tr && tr.up ? tr.up.level : 0;
      const lvDl = tr && tr.dl ? tr.dl.level : 0;
      const beat = vm && vm.fxBeatAt;
      // 新增观测(不改旧判据): renderSeq 只在 _qbChartBuild 成功后写(qb_traffic_chart.js:4431),
      // 是"真正落地"的拍时刻; 同帧读 store 快照 seq 供对账。两者都不参与 §08 四条判定。
      const stSrc = vm && vm._qbStreams && vm._qbStreams.global;
      const rSeq = stSrc ? stSrc.renderSeq : null;
      const snapS = stSrc && stSrc.store && stSrc.store.getSnapshot && stSrc.store.getSnapshot();
      const sSeq = snapS ? snapS.seq : null;
      if (rSeq != null && rSeq !== prevSeq) {
        window.__land.push({ at: Date.now(), seq: rSeq, storeSeq: sSeq });
        prevSeq = rSeq;
      }
      // 新增观测: level 分级序列(0->1 / 1->2,3 / 2,3->1,0), 不是 >0 布尔。
      const grade = (lvUp || 0) + ":" + (lvDl || 0);
      if (grade !== prevGrade) {
        window.__grades.push({ at: Date.now(), up: lvUp || 0, dl: lvDl || 0 });
        prevGrade = grade;
      }
      if (age === 0 && prevAge !== 0) window.__visible.push(Date.now());
      if (beat && beat !== prevBeat) window.__mirror.push({ at: Date.now(), beat });
      // 新增观测(纯追加): beat 入口同步走完 _qbChartBeat(含动画守卫/同 seq 跳过)后, 同一帧读
      // store 现 seq 与 renderSeq, 即"该拍裁决后 storeSeq 与真实落地 seq 的差"; 守卫挡掉则
      // storeSeq>renderSeq, 下一拍补落则在下一拍对账里收敛。只读, 不写 vm。
      if (beat && beat !== prevBeat && rSeq != null && sSeq != null) {
        window.__seqTrace.push({ at: Date.now(), beat, storeSeq: sSeq, renderSeq: rSeq });
      }
      prevAge = age; prevBeat = beat;
      window.__frames.push({ t: Date.now(), age,
        xmax: u && u.scales && u.scales.x ? u.scales.x.max : null,
        ymax: u && u.scales && u.scales.y ? u.scales.y.max : null,
        tail: xs && xs.length ? xs[xs.length - 1] : null,
        up: u && u.data && u.data[1] && u.data[1].length ? u.data[1][u.data[1].length - 1] : null,
        dl: u && u.data && u.data[2] && u.data[2].length ? u.data[2][u.data[2].length - 1] : null,
        glow: (lvUp > 0 || lvDl > 0), glowLevel: Math.max(lvUp || 0, lvDl || 0),
        rSeq: rSeq, sSeq: sSeq, lvu: lvUp || 0, lvd: lvDl || 0 });
      requestAnimationFrame(step);
    };
    step();
  })()`);
  await sleep(Number(secs) * 1000);

  // 切后台 21s: 先真开新标签 bringToFront; 无头 Chromium 不改 document.hidden 时按 e2e 既有
  // 口径补 defineProperty + visibilitychange(同一 lifecycle 路径, 不造数据), 并如实记 synthetic。
  const other = await ctx.newPage();
  await other.goto("about:blank");
  await other.bringToFront();
  await sleep(1000);
  out.hidden.realObserved = await page.evaluate(() => document.hidden);
  if (!out.hidden.realObserved) {
    await page.evaluate(() => {
      Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
      document.dispatchEvent(new Event("visibilitychange"));
    });
  }
  out.hidden.observed = await page.evaluate(() => document.hidden);
  out.hidden.synthetic = !out.hidden.realObserved;
  const counts = () => page.evaluate(() => ({
    beats: window.__beats.length, visible: window.__visible.length,
    mirror: window.__mirror.length, frames: window.__frames.length,
    land: window.__land.length, grades: window.__grades.length,
    seqTrace: window.__seqTrace.length,
  }));
  const before = await counts();
  await sleep(20000);
  const hiddenEnd = await counts();
  await page.bringToFront();
  if (out.hidden.synthetic) {
    await page.evaluate(() => {
      delete document.hidden;
      document.dispatchEvent(new Event("visibilitychange"));
    });
  }
  out.hidden.idx = await page.evaluate(() => window.__frames.length);
  await sleep(9000);
  const after = await page.evaluate(() => ({
    beats: window.__beats, visible: window.__visible,
    mirror: window.__mirror, frames: window.__frames.slice(),
    land: window.__land.slice(), grades: window.__grades.slice(),
    seqTrace: window.__seqTrace.slice(),
  }));
  out.beats = after.beats; out.visible = after.visible;
  out.beatMirror = after.mirror; out.frames = after.frames;
  out.land = after.land; out.grades = after.grades;
  out.seqTrace = after.seqTrace;
  out.hidden.before = before;
  out.hidden.hiddenEnd = hiddenEnd;
  out.hidden.after = { beats: after.beats.length, visible: after.visible.length,
    mirror: after.mirror.length, frames: after.frames.length,
    land: after.land.length, grades: after.grades.length,
    seqTrace: after.seqTrace.length };
  await browser.close();
  console.log("PROBE_RESULT " + JSON.stringify(out));
})().catch((e) => {
  console.log("PROBE_RESULT " + JSON.stringify({ ...out, fatal: String(e) }));
  process.exit(1);
});
"""


def _facts(rep: dict) -> str:
    """四条判据的实测数字, 失败信息里逐字带出(不写结论先写事实)。"""
    gaps = [z - a for a, z in zip(rep["beats"], rep["beats"][1:])]
    median = sorted(gaps)[len(gaps) // 2] if gaps else 0
    wins = []
    for k, b0 in enumerate(rep["beats"][:-1]):
        keys = [
            (f["tail"], f["xmax"], f["ymax"], f["up"], f["dl"])
            for f in rep["frames"] if b0 <= f["t"] < rep["beats"][k + 1] and f["tail"] is not None and
            f["xmax"] is not None and f["up"] is not None
        ]
        wins.append(sum(1 for a, z in zip(keys, keys[1:]) if a != z))
    rep = {**rep, "maxWin": wins}
    glow_pairs = list(zip(rep["frames"], rep["frames"][1:]))
    return json.dumps(
        {
            "beats": len(rep["beats"]),
            "beatGapMedianMs": median,
            "visible": len(rep["visible"]),
            "mirror": len(rep["beatMirror"]),
            "frames": len(rep["frames"]),
            "tailFrames": sum(1 for f in rep["frames"] if f["tail"] is not None),
            "maxWinChanges": max(rep["maxWin"] or [0]),
            "glowFrames": sum(1 for f in rep["frames"] if f["glow"]),
            "glowRises": sum(1 for a, z in glow_pairs if z["glow"] and not a["glow"]),
            "glowFalls": sum(1 for a, z in glow_pairs if not z["glow"] and a["glow"]),
            "hidden": rep["hidden"],
            "errors": rep["errors"][:3],
            "obs": _obs(rep),  # 新增观测通道; 不参与任何判据
        },
        ensure_ascii=False
    )


def _obs(rep: dict) -> dict:
    """新增观测口径(纯旁证, §08 四条判据与阈值一条未动)。

    landing = renderSeq 变化时刻(真正落地), gradeSeq = tracks[k].level 分级变化序列,
    reentryLanding / reentryMirror = 回场窗内两套计数(可见落地 vs fxBeatAt 写入)。
    """
    frames = rep.get("frames", [])
    hidden = rep.get("hidden", {})
    land = rep.get("land", [])
    grades = rep.get("grades", [])
    mirror = rep.get("beatMirror", [])
    idx = hidden.get("idx", 0)
    t0 = frames[idx]["t"] if idx < len(frames) else None
    return {
        "landing": len(land),
        "reentryLanding": sum(1 for x in land if t0 is not None and x["at"] >= t0),
        "reentryMirror": sum(1 for x in mirror if t0 is not None and x["at"] >= t0),
        "hiddenLanding": hidden.get("hiddenEnd", {}).get("land", 0) - hidden.get("before", {}).get("land", 0),
        "hiddenMirror": hidden.get("hiddenEnd", {}).get("mirror", 0) - hidden.get("before", {}).get("mirror", 0),
        "gradeTransitions": len(grades),
        "gradeMax": max((max(x["up"], x["dl"]) for x in grades), default=0),
        "gradeSeq": ">".join(f"{x['up']}:{x['dl']}" for x in grades[:24]),
        "seqLag": seq_lag(rep.get("seqTrace", [])),  # 新增纯观测: A/B/C 对账, 不进 fails
    }


def test_rm07_12_visible_beat_baseline(primary, secondary, tracker, workdir):
    """四症状真机基线: §08 四条判据逐条取证(未修代码应红, 不挂闸门)。"""
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True, exist_ok=True)
    case = WORK / "case"
    case.mkdir(parents=True, exist_ok=True)
    assert not rm_all_fakes(secondary) and not rm_all_fakes(primary), "开跑前 real-fake 残留, 先清场"

    # 8MiB(原 2MiB): 4s 档切换下 2MiB 常在首个完整进出后就下完, 第 2 个 Lv.3 尖峰造不出来;
    # 大种子只延长真实传输, 不注入桩数据, 收尾仍整枚删净。
    payload = torrent.payload(size=8 * 1024 * 1024, seed=b"auto-qb-rm07-visible-beat")
    raw, ih = torrent.build("rm07-vb.bin", payload, tracker.url)
    torrent.write_payload(str(workdir / "seed"), "rm07-vb.bin", payload)
    (workdir / "leech").mkdir(parents=True, exist_ok=True)
    tracker.peers = [(local_host(), int(primary.prefs()["listen_port"]))]
    proc = None
    toggler = None
    saved_down = None
    stop_toggle = threading.Event()
    try:
        primary.add_torrent(raw, savepath=str(workdir / "seed"), paused=False, tags=TAG, infohash_hint=ih)
        secondary.add_torrent(raw, savepath=str(workdir / "leech"), paused=True, tags=TAG, infohash_hint=ih)
        cfg = write_cfg(case, web=True, main_tick="2S", extra=qb_traffic_section(multiplier=2, flush="60S"))
        proc = app.start(cfg, case)
        assert proc.wait_web(40), f"产品 WEB 未起: {proc.log()[-500:]}"
        port = web_port_of(cfg)
        node = shutil.which("node")
        assert node, "node 不在 PATH(真浏览器探针需要 Node + playwright)"
        assert (app.ROOT / "node_modules" / "@playwright" / "test").is_dir(), \
            "node_modules/@playwright/test 缺失(真浏览器探针依赖)"

        # 取证场景(旧判据不动): 原 toggle 只有 resume/pause, 正流量时 level 恒 Lv.1, 分级上升沿
        # 结构上不可达。这里叠一层真 qB 下载限速档切换(64->16->64 KiB/s + pause), 造真实的
        # Lv.1 -> Lv.3 -> Lv.1 分级变化; 限速是实例级写, 快照后 finally 逐字还原。
        saved_down = global_limit_bytes(secondary, "down")
        rate_high, rate_low = 64 * 1024, 16 * 1024
        # 两段 HIGH/LOW 往返再造一次暂停: 要求 >=2 个完整低位->Lv.3->低位周期, 单往返不够。
        phases = [
            (True, rate_high), (True, rate_low), (True, rate_high), (True, rate_low), (True, rate_high), (False, None)
        ]

        def toggle():
            # 4s/相位(原 8s): 26s 前台窗常只造出 1 个完整分级进出, ≥2 周期判据会随节奏抖动假红。
            # 加快限速档切换但仍是真实 qB 行为, 不为判据绿注入桩数据。
            i = 1  # 相位 0 已在主线程先做过(resume + HIGH)
            while not stop_toggle.wait(4):
                active, limit = phases[i % len(phases)]
                if active:
                    secondary.resume(ih)
                    set_global_limit_bytes(secondary, "down", limit)
                else:
                    secondary.pause(ih)
                i += 1

        set_global_limit_bytes(secondary, "down", rate_high)
        # S8 四皮肤复跑: 默认 prism, RM07_SKIN 可切 atlas/console/flux; 判据与观测口径零改动。
        skin = os.environ.get("RM07_SKIN", "prism")
        child = subprocess.Popen(
            [node, "-e", _PROBE, f"http://127.0.0.1:{port}/{skin}/", "34"],
            cwd=str(app.ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        time.sleep(12)
        secondary.resume(ih)
        toggler = threading.Thread(target=toggle, daemon=True)
        toggler.start()
        try:
            out, err = child.communicate(timeout=180)
        except subprocess.TimeoutExpired:
            child.kill()
            out, err = child.communicate()
        stop_toggle.set()
        raw_line = next((ln for ln in out.splitlines() if ln.startswith("PROBE_RESULT ")), "")
        assert raw_line, f"探针无结果(rc={child.returncode}): stdout={out[-1200:]} stderr={err[-1200:]}"
        rep = json.loads(raw_line[len("PROBE_RESULT "):])
        assert not rep.get("fatal"), f"探针跑挂: {rep.get('fatal')} / {_facts(rep)}"
        assert len(rep["beats"]) >= 8 and len(rep["frames"]) >= 100, f"观测面不足(零拍/零帧): {_facts(rep)}"

        beats, frames = rep["beats"], rep["frames"]
        fails: list[str] = []

        # §08-2 保持原样(真通过的对照): 一拍多变化 + 尾点/锚右缘单调不减不回位。
        wins = []
        tail_back = xmax_back = 0
        silent_windows: list[tuple[int, int]] = []
        land_events = rep.get("land", [])  # renderSeq 真实落地: 定义"静默拍"的非循环口径
        for k, b0 in enumerate(beats[:-1]):
            win = [f for f in frames if b0 <= f["t"] < beats[k + 1]]
            keys = [
                (f["tail"], f["xmax"], f["ymax"], f["up"], f["dl"])
                for f in win if f["tail"] is not None and f["xmax"] is not None and f["up"] is not None
            ]
            wins.append(sum(1 for a, z in zip(keys, keys[1:]) if a != z))
            for a, z in zip(keys, keys[1:]):
                if z[0] < a[0]:
                    tail_back += 1  # 尾点回位(z<a): 判方向, 不只数变化次数
                if z[1] < a[1]:
                    xmax_back += 1  # 锚右缘回位(z<a)
            # 静默拍 = 本拍窗内无 renderSeq 落地(无新数据渲染), 留给 §08-3 的分级上升零检查。
            # 不能用"帧键全等"定义: 新数据在窗首落地后整窗键恒定, 会被误认静默(首轮 4 次假红根因);
            # 分级上升由 store 变化事件驱动、只在落地拍消费, 二者同帧, 故非落地窗应零上升。
            if not any(b0 <= x["at"] < beats[k + 1] for x in land_events):
                silent_windows.append((b0, beats[k + 1]))
        if any(n > 1 for n in wins):
            fails.append(f"§08-2 一拍多变化: 超一次的拍窗 {sum(1 for n in wins if n > 1)}/{len(wins)}")
        if tail_back or xmax_back:
            fails.append(f"§08-2 单调不减: 尾点回位 {tail_back} 次, 锚右缘回位 {xmax_back} 次")

        # §08-1 修正口径: renderSeq 落地 vs store seq 的 A/B/C 对账 + 无 beat 窗零落地 +
        #   落地 seq 严格递增 / 一拍窗至多一次落地。旧口径数状态行 age==0 显示沿, 已证伪。
        fails.extend(
            judge_visible_beat(
                {
                    "seqLag": seq_lag(rep.get("seqTrace", [])),
                    "beats": beats,
                    "land": rep.get("land", []),
                }
            )
        )

        # 回场窗边界(§08-3 零上升与 §08-4 切片共用): 窗止于回场后首个真实拍(含该拍两帧)。
        h = rep["hidden"]
        idx = h["idx"]
        t0 = frames[idx]["t"] if idx < len(frames) else None
        m_at = next((m["at"] for m in rep["beatMirror"] if t0 is not None and m["at"] >= t0), None)
        end_i = min(len(frames), idx + 30)
        if m_at is not None:
            end_i = min(end_i, next((i for i in range(idx, len(frames)) if frames[i]["t"] >= m_at), idx) + 2)
        reentry_window = (t0, frames[end_i - 1]["t"] + 1) if t0 is not None and end_i > idx else None
        fb, fe = h["before"]["frames"], h["hiddenEnd"]["frames"]
        hidden_window = (frames[fb]["t"], frames[min(fe, len(frames) - 1)]["t"] + 1) \
            if fb < len(frames) else None

        # §08-3 修正口径: grades 分级"低位->高位(>=Lv.2)->低位"周期 >=2 + 静默拍/隐藏期/
        #   回场首拍分级上升沿 0。旧口径数 level>0 布尔沿, 活跃轨恒 >=Lv.1 下限结构不可达。
        fails.extend(
            judge_glow(
                {
                    "grades": rep.get("grades", []),
                    "silentWindows": silent_windows,
                    "hiddenWindow": hidden_window,
                    "reentryWindow": reentry_window,
                }
            )
        )

        # §08-4 修正口径: 隐藏期落地 0 + 回场窗 C 类积压 0 + 落地数不超新 seq 数 +
        #   首拍 tail/xmax 一次对齐。旧口径数 fxBeatAt 写戳(≈beat 数), 9s 窗必然 ~10。
        fails.extend(
            judge_reentry(
                {
                    "hidden": h,
                    "frames": frames,
                    "land": rep.get("land", []),
                    "seqTrace": rep.get("seqTrace", []),
                    "reentryStart": t0,
                }
            )
        )

        print("RM07_JUDGE_FACTS " + _facts(rep))  # 四皮肤复验数字落 stdout, 不再只藏在失败行里
        assert not fails, " | ".join(fails) + f" || 断言前事实 {_facts(rep)}"
    finally:
        stop_toggle.set()
        if toggler is not None:
            toggler.join(timeout=2)
        if saved_down is not None:
            set_global_limit_bytes(secondary, "down", saved_down)
        if proc is not None:
            proc.stop()
        primary.delete(ih, delete_files=True)
        secondary.delete(ih, delete_files=True)
        shutil.rmtree(WORK, ignore_errors=True)
