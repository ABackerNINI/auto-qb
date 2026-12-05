"""test_webui_s6_view_cursor 测试计划: B8 / S6-view-cursor(plan 26-12-05-0050)

窗口从 40 放宽到 300 代(D21); 前端每个视图各记游标、切视图带该视图游标请求(D11)。
守阵分三层: 窗口常量与源码接线静态钉、真跑 state.js computed + view.js setViewMode +
polling.js _refreshOnce 的 node 电池、服务端窗口内切回增量/窗外全量的镜子用例(在
test_webui_delta_mirror.py::test_s6_switch_back_within_window_delta_then_slide_out_full)。

## 测试计划(每个测试函数一条)
- test_timeline_window_constant_is_300: D21 上限守阵 —— 单一常量为 300, 守阵不再硬编码 40
- test_view_cursor_source_wiring: 接线静态钉 —— state.js 建 lastRids 四视图格与 computed 代理、
  view.js 切视图不再置空游标、polling.js 请求串用当拍视图/游标成对快照且保留采纳守卫、
  auth.js/lifecycle.js 重置清全部视图格
- test_s6_per_view_cursor_js_battery: node 电池真跑 —— 写当前格只落当前视图、切视图读目标格、
  切回旧视图仍带自己的游标、未知 viewMode 读 null 且只读不造新格、请求串 rid/view 成对且增量
  载荷无全量数组、在途旧视图轮不回写任何格、两格同 rid 连续切换不回写非当前格、eval auth.js/
  lifecycle.js 后真调 _logout 重置清全部格
"""
import json
import os
import re
import shutil
import subprocess

from auto_qb.webui.runtime_common import _DELTA_TIMELINE_MAX

from webui_helpers import STATIC_ROOT


def _shared(name):
    return os.path.join(STATIC_ROOT, "shared", name)


def _read(name):
    with open(_shared(name), encoding="utf-8") as fh:
        return fh.read()


def test_timeline_window_constant_is_300():
    assert _DELTA_TIMELINE_MAX == 300, "D21: 时间线窗口从 40 放宽到 300"


def test_view_cursor_source_wiring():
    state = _read("state.js")
    assert "lastRids: { torrents: null, groups: null, shows: null }" in state
    assert re.search(r"\n    lastRid: \{\s*\n      get\(\) \{", state), "lastRid 必须是可写 computed 代理"
    assert "this.lastRids[this.viewMode]" in state

    view = _read("view.js")
    match = re.search(r"setViewMode\(mode\)\s*\{(.*?)\n    \},", view, re.S)
    assert match, "view.js 找不到 setViewMode(mode)"
    body = match.group(1)
    assert "this.lastRid = null" not in body, "切视图不得再置空游标强制全量"
    assert "lastRids[viewMode]" in body

    polling = _read("polling.js")
    assert "const reqView = this.viewMode;" in polling
    assert "const reqRid = this.lastRid;" in polling
    assert "if (reqRid !== null) qs.push(`rid=${reqRid}`);" in polling
    assert "typeof state.rid === \"number\" && this.viewMode === reqView" in polling, \
        "在途旧视图轮游标采纳守卫被删/改宽"

    for name in ("auth.js", "lifecycle.js"):
        src = _read(name)
        assert "Object.keys(this.lastRids)" in src, f"{name} 重置必须清全部视图游标"


# 真跑三域源码: state.js 的 computed 代理被直接挂到替身 vm 上, view.js/polling.js 真方法驱动。
_NODE_S6_CURSOR_PROBE = r"""
const fs = require("fs");
global.window = {};
global.document = { hidden: false, addEventListener() {}, removeEventListener() {} };
global.location = { pathname: "/atlas/" };
global.localStorage = { getItem: () => null, setItem: () => {}, removeItem: () => {} };
global.performance = { now: () => 0 };
eval(fs.readFileSync(process.argv[1], "utf8"));  // state.js
eval(fs.readFileSync(process.argv[2], "utf8"));  // view.js
eval(fs.readFileSync(process.argv[3], "utf8"));  // polling.js
eval(fs.readFileSync(process.argv[4], "utf8"));  // auth.js
eval(fs.readFileSync(process.argv[5], "utf8"));  // lifecycle.js
const S = window.AQB_STATE.computed;
const V = window.AQB_VIEW.methods;
const P = window.AQB_POLL.methods;
const A = window.AQB_AUTH.methods;
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const drain = async () => { for (let i = 0; i < 10; i++) await null; };
function mkVM(viewMode) {
  const vm = {
    viewMode, lastRids: { torrents: null, groups: null, shows: null },
    authOk: true, ui: "atlas", status: {}, selectedCount: 0,
    pollFails: 0, serviceDown: false, _refreshInFlight: false, _refreshQueued: false,
    paths: [], applied: [], answers: [], gates: [],
    stashExpandState() {}, restoreExpandState() {}, _clearSearchRefreshHint() {},
    _syncHeadHeight() {}, recomputeEffective() {}, $nextTick(fn) { if (fn) fn(); },
    refresh() {},
    authRequired: false, authPending: false, pendingToken: "", token: "", searchTimer: null,
    drawer: { open: true },
    stopPolling() {}, stopEvents() {}, clearSelection() {}, _qbTeardown() {},
    _modalInit() { return {}; }, cfgReset() {}, resetSearch() {},
  };
  Object.defineProperty(vm, "lastRid", {
    configurable: true,
    get() { return S.lastRid.get.call(vm); },
    set(v) { S.lastRid.set.call(vm, v); },
  });
  vm.api = async (path) => {
    const n = vm.paths.push(path);
    if (vm.gates[n - 1]) await vm.gates[n - 1];
    return vm.answers[n - 1] || { updated: false, status: {} };
  };
  vm._versionSelfHeal = () => false;
  vm._altOverrideReconcile = () => {};
  vm.applyStateRows = function (p) { vm.applied.push(p); };
  vm._snapshotTruth = () => {};
  vm._expirePending = () => {};
  vm.reapplyPending = () => {};
  vm._maybeSearchRefresh = () => {};
  vm.scheduleNext = () => {};
  return vm;
}
(async () => {
  const vm = mkVM("groups");
  vm.lastRid = 100;
  ok("写当前视图只落 groups 格", vm.lastRids.groups === 100 &&
    vm.lastRids.torrents === null && vm.lastRids.shows === null);
  V.setViewMode.call(vm, "torrents");
  ok("切视图读目标视图格(null), 旧格保留", vm.lastRid === null && vm.lastRids.groups === 100);
  vm.lastRid = 7;
  V.setViewMode.call(vm, "groups");
  ok("切回旧视图带自己的游标, 不串台", vm.lastRid === 100 && vm.lastRids.torrents === 7);
  const keysBeforeUnknown = Object.keys(vm.lastRids).sort().join(",");
  V.setViewMode.call(vm, "__unknown__");
  ok("未知 viewMode 的 lastRid 读 null", vm.lastRid === null);
  // 只读未知格: getter 不得借写入造出新键(不调 setter, setter 对未知键的写入不在本边界内)。
  ok("未知 viewMode 只读不造新格", Object.keys(vm.lastRids).sort().join(",") === keysBeforeUnknown);
  V.setViewMode.call(vm, "groups");

  vm.answers = [
    { updated: true, rid: 101, full: false, delta: { torrents: [{ hash: "H1" }] }, removed: {} },
    { updated: true, rid: 102, full: false, delta: { groups: [{ key: "K1" }] }, removed: {} },
  ];
  await P._refreshOnce.call(vm);
  ok("请求串带当前视图游标与视图名", vm.paths[0].includes("rid=100") &&
    vm.paths[0].includes("view=group"), vm.paths[0]);
  ok("采纳落当前视图格, 其它格不动", vm.lastRids.groups === 101 &&
    vm.lastRids.torrents === 7 && vm.lastRids.shows === null);
  V.setViewMode.call(vm, "torrents");
  await P._refreshOnce.call(vm);
  ok("切视图请求带目标视图自己的游标", vm.paths[1].includes("rid=7") &&
    vm.paths[1].includes("view=torrent"), vm.paths[1]);
  ok("增量载荷无全量数组", vm.applied.every((p) => !("torrents" in p) &&
    !("groups" in p) && !("singles" in p) && !("shows" in p)));
  ok("目标视图格采纳 rid", vm.lastRids.torrents === 102);
  V.setViewMode.call(vm, "groups");
  ok("再切回 groups 用 groups 自己的游标", vm.lastRid === 101);

  const g = mkVM("groups");
  g.lastRids.groups = 100;
  g.lastRids.torrents = 5;
  let release;
  g.gates = [new Promise((r) => { release = r; })];
  g.answers = [{ updated: true, rid: 200, full: false, delta: {}, removed: {} }];
  const inFlight = P._refreshOnce.call(g);
  await drain();
  V.setViewMode.call(g, "torrents");
  ok("在途旧视图轮期间切视图: 目标格保留自己的游标", g.lastRids.torrents === 5 &&
    g.lastRids.groups === 100);
  release();
  await inFlight;
  ok("在途旧视图轮不回写任何格", g.lastRids.groups === 100 && g.lastRids.torrents === 5);

  // 两格同 rid 的 groups -> torrents -> shows 连续切换: groups 旧轮挂起时 torrents 轮先落定,
  // 再切到 shows 才放旧轮。守卫若弱化成「reqRid 等于当前 lastRid 就写」, 旧轮会改写 shows 格。
  const s = mkVM("groups");
  s.lastRids.groups = 100;
  s.lastRids.torrents = 100;
  s.lastRids.shows = 100;
  let releaseOld;
  s.gates = [new Promise((r) => { releaseOld = r; })];
  s.answers = [
    { updated: true, rid: 300, full: false, delta: {}, removed: {} },
    { updated: true, rid: 200, full: false, delta: {}, removed: {} },
  ];
  const oldRound = P._refreshOnce.call(s);
  await drain();
  V.setViewMode.call(s, "torrents");
  await P._refreshOnce.call(s);
  ok("同 rid 连续切换: 当前轮照常采纳", s.lastRids.torrents === 200);
  V.setViewMode.call(s, "shows");
  releaseOld();
  await oldRound;
  ok("同 rid 连续切换后旧轮不回写任何非当前格",
    s.lastRids.groups === 100 && s.lastRids.torrents === 200 && s.lastRids.shows === 100 &&
    s.lastRid === 100);

  // 真调 auth.js 的 _logout 收口(lifecycle.js 已同批 eval): 测试只预置三格, 不清格。
  const r = mkVM("groups");
  r.lastRids.groups = 11;
  r.lastRids.torrents = 22;
  r.lastRids.shows = 33;
  ok("重置前置: 三格非零", Object.values(r.lastRids).every((v) => v > 0));
  A._logout.call(r, "重置守阵");
  ok("真调 _logout 重置清全部视图游标",
    Object.keys(r.lastRids).sort().join(",") === "groups,shows,torrents" &&
    Object.values(r.lastRids).every((v) => v === null));

  const failed = checks.filter((c) => !c[1]).map((c) => c[0]);
  console.log(JSON.stringify({ ok: checks.length - failed.length, total: checks.length, failed: failed }));
})().catch((e) => { console.error(e && e.stack || String(e)); process.exit(1); });
"""


def test_s6_per_view_cursor_js_battery():
    node = shutil.which("node")
    assert node, "无 node: 分视图游标电池无法运行"
    proc = subprocess.run(
        [
            node,
            "-e",
            _NODE_S6_CURSOR_PROBE,
            _shared("state.js"),
            _shared("view.js"),
            _shared("polling.js"),
            _shared("auth.js"),
            _shared("lifecycle.js"),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert proc.returncode == 0, f"node 电池跑挂: {proc.stderr.strip()}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], f"分视图游标电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"
