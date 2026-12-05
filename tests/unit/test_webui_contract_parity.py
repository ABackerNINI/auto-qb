"""test_webui_contract_parity 测试计划: 跨视图数据契约的机械守阵

## 测试计划(每个测试函数一条)
- test_view_arrays_contract_parity: 参数化 VIEW_ARRAYS 每个视图键, 用真实前端 consumer 代码在 node 中真跑
  "冷启动只喂该视图数组" 与 "稳态只更新该视图数组" 两种载荷, 逐项比对全量载荷基线; 同时钉住按视图
  键保留原引用的赋值语义
- test_torrent_view_arrays_include_singles_seam: S7a 接缝守阵 —— 种子页裁剪必须连带 singles hash
  引用, 否则 removed.singles / delta.singles 无下发通道; 与上面的 consumer parity 一起钉死三视图同形
- test_frontend_consumer_raw_view_array_reads_confined: 静态守阵, 常驻消费者只许在各自的单点取数函数里
  裸读 this.groups/this.torrents/this.singles; 下游派生消费者裸读即红, 并带注入式活性探针
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from auto_qb.webui.views_common import VIEW_ARRAYS
from webui_helpers import STATIC_ROOT, read_shared

# Node battery: load the real production mixins, run every always-on consumer against
# a full-payload baseline and against a payload carrying exactly one view's arrays.
# Same harness shape as tests/unit/webui_static_dom_* probes (node -e + global.window + eval argv).
_NODE_CONTRACT_PARITY_PROBE = r"""
const fs = require("fs");
global.window = {};
for (const p of process.argv.slice(1, 6)) eval(fs.readFileSync(p, "utf8"));
// app.js owns STATE_RANK; extract the production table instead of duplicating it here.
const appSrc = fs.readFileSync(process.argv[6], "utf8");
const rank = appSrc.match(/const STATE_RANK = (\{[^}]*\});/);
const rankLast = appSrc.match(/const STATE_RANK_LAST = (\d+);/);
if (!rank || !rankLast) throw new Error("STATE_RANK table not found in app.js");
global.STATE_RANK = eval("(" + rank[1] + ")");
global.STATE_RANK_LAST = Number(rankLast[1]);
// VIEW_TABLE in app.js is the production frontend-mode -> backend-view-key map.
// Derive viewMode from it instead of guessing a plural suffix.
const vt = appSrc.match(/const VIEW_TABLE = (\{[^}]*\});/);
if (!vt) throw new Error("VIEW_TABLE not found in app.js");
const viewTable = eval("(" + vt[1] + ")");
const view = process.argv[7];
const viewMode = Object.keys(viewTable).find((k) => viewTable[k] === view);
if (!viewMode) throw new Error("no frontend viewMode maps to view " + view);
const arrays = JSON.parse(process.argv[8]);
const M = Object.assign({}, window.AQB_DECORATE.methods, window.AQB_DIALOGS.methods,
  window.AQB_FILTERS.methods, window.AQB_ADD.methods, window.AQB_POLL.methods);
const C = Object.assign({}, window.AQB_DECORATE.computed, window.AQB_DIALOGS.computed,
  window.AQB_FILTERS.computed, window.AQB_ADD.computed, window.AQB_POLL.computed || {});
const seed = (h, extra) => Object.assign({
  hash: h, name: h, category: "", tags: [], site: "", save_path: "", added_on: 0, kind: "other"
}, extra || {});
const full = {
  groups: [{ key: "g1", members: ["HA", "HB"], count: 2 }],
  // S4b: singles 是 hash 引用数组, 客户端从同拍 torrents 物化独立行拷贝
  singles: ["HC"],
  torrents: [
    seed("HA", { category: "Movies", tags: ["tag1", "tag2"], save_path: "R:/Seeds/A",
      added_on: 100, kind: "seeding", site: "siteA" }),
    seed("HB", { category: "TV", tags: ["tag2"], save_path: "R:/Seeds/B",
      added_on: 200, kind: "downloading", site: "siteB" }),
    seed("HC", { category: "Movies", tags: ["tag3"], save_path: "R:/Seeds/C",
      added_on: 300, kind: "paused", site: "siteA" }),
  ],
  shows: { list: [{ key: "show1", seasons: [{ season: 1, episodes: [
    { key: ["ep", 1], state: "seeding", members: ["HA"] },
  ] }] }], unrecognized: [] },
  status: { totals: { dlspeed: 1234, upspeed: 5678 } },
};
const scopedFor = (keys) => {
  const out = { status: full.status };
  for (const k of keys) out[k] = full[k];
  return out;
};
const scoped = scopedFor(arrays);
// Negative control: dropping an array from this view must change at least one consumer.
// Without this, a broken battery could report green forever (dead-branch guard).
const reduced = scopedFor(arrays.slice(1));
const clone = (x) => JSON.parse(JSON.stringify(x));
const J = (x) => JSON.stringify(x);
const sorted = (xs) => xs.slice().sort();
const mapEnt = (m) => sorted([...(m || new Map()).entries()].map(([k, v]) => k + ":" + v));

function makeCtx(pl) {
  const ctx = Object.assign({}, M);
  for (const [k, fn] of Object.entries(C)) {
    Object.defineProperty(ctx, k, { get() { return fn.call(ctx); }, configurable: true });
  }
  Object.assign(ctx, {
    groups: [], singles: [], torrents: [],
    shows: { list: [], unrecognized: [] },
    status: clone(pl.status),
    viewMode: viewMode,
  });
  ctx.applyStateRows(clone(pl));
  return ctx;
}
function snap(ctx) {
  const rec = ctx._addRecencyMaps();
  return {
    totals: [ctx.totalDl, ctx.totalUl],
    members: sorted([...ctx.memberByHash.keys()].filter((k) => k !== "undefined")),
    dist: ctx.distSegments.map((s) => s.kind + ":" + s.count + ":" + s.pct.toFixed(3)),
    facets: ["tag", "category", "site", "path", "relocate"]
      .map((k) => k + "=" + J(ctx._facetOptions(k))),
    recencyRows: sorted(ctx._addRecencyRows().map((r) => r.hash)),
    recencyMaps: [mapEnt(rec.cat), mapEnt(rec.tag), mapEnt(rec.path)],
  };
}
const baseline = makeCtx(full);
const baseSnap = snap(baseline);
const coldSnap = snap(makeCtx(scoped));
const before = {};
for (const k of ["groups", "singles", "torrents", "shows"]) before[k] = baseline[k];
baseline.applyStateRows(clone(scoped));
const warmSnap = snap(baseline);
const kept = ["groups", "singles", "torrents", "shows"].map((k) =>
  k + ":" + (arrays.indexOf(k) >= 0 ? "updated" : (baseline[k] === before[k] ? "kept" : "LOST")));
const failed = [];
if (J(snap(makeCtx(reduced))) === J(baseSnap)) failed.push("battery dead: reduced view arrays changed no consumer");
if (J(coldSnap) !== J(baseSnap)) failed.push("cold-start consumer parity");
if (J(warmSnap) !== J(baseSnap)) failed.push("steady-state consumer parity");
for (const k of kept) if (k.endsWith(":LOST")) failed.push("key-preserved assignment " + k);
console.log(JSON.stringify({ view: view, arrays: arrays, baseSnap: baseSnap, coldSnap: coldSnap,
  warmSnap: warmSnap, kept: kept, failed: failed }));
"""

_CONSUMER_SOURCES = {
    "decorate.js": {
        "totalDl": (),
        "totalUl": (),
        "memberByHash": ("this.groups", "this.singles", "this.torrents"),
    },
    "dialogs.js": {
        "distSegments": ("this.groups", "this.singles", "this.torrents"),
        "distTotal": (),
    },
    "filters.js":
        {
            "facetRows": ("this.torrents", ),
            "_facetOptions": (),
            "tagOptions": (),
            "categoryOptions": (),
            "siteOptions": (),
            "pathOptions": (),
            "relocateOptions": (),
        },
    "add_torrent.js":
        {
            "_addRecencyRows": ("this.torrents", "this.singles"),
            "_addRecencyMaps": (),
            "loadAddOptions": (),
        },
    "polling.js": {
        "applyStateRows": ("this.groups", "this.singles", "this.torrents"),
    },
}
_RAW_ARRAY_TOKENS = ("this.groups", "this.singles", "this.torrents")


def _function_body(text, name):
    """Body of a method/computed declared at four-space indentation, else None."""
    m = re.search(r"(?m)^    (?:async )?" + re.escape(name) + r"\([^\n]*\) \{\n(.*?)\n    \},", text, re.S)
    return m.group(1) if m else None


def _scan_raw_view_array_reads(problems, sources=None):
    """Confine raw view-array reads to one named single-point accessor per consumer family.

    Same style as webui_static_scan_js.py scanners: regex bodies + problems list.
    Downstream consumers (status totals, facet options, recency maps, distTotal) must
    delegate to their family's accessor; a restored raw read in any of them goes red.
    The accessor itself must still contain its expected tokens, so deleting the
    accessor's reads cannot leave the scanner vacuously green.
    """
    sources = sources or {name: read_shared(name) for name in _CONSUMER_SOURCES}
    for name, spec in _CONSUMER_SOURCES.items():
        text = sources[name]
        for fn, allowed in spec.items():
            body = _function_body(text, fn)
            if body is None:
                problems.append("{}:{} missing function body (renamed or moved? sync this guard)".format(name, fn))
                continue
            for token in _RAW_ARRAY_TOKENS:
                if token in body and token not in allowed:
                    problems.append("{}::{} raw read {} outside single-point accessor".format(name, fn, token))
            for token in allowed:
                if token not in body:
                    problems.append("{}::{} lost single-point read {} (guard would be dead)".format(name, fn, token))


@pytest.mark.parametrize("view", sorted(VIEW_ARRAYS))
def test_view_arrays_contract_parity(view):
    """Every VIEW_ARRAYS key must feed every always-on consumer with parity to full payload.

    Two scenarios per view: cold start (only that view's arrays arrive) and steady state
    (a scoped poll updates only that view's keys, other keys keep their old references).
    The node battery executes the real JS mixins; no second harness is introduced.
    """
    node = shutil.which("node")
    assert node, "node is required for the contract-parity battery (no silent skip: machine guard)"
    shared = os.path.join(STATIC_ROOT, "shared")
    files = [
        os.path.join(shared, name)
        for name in ("decorate.js", "dialogs.js", "filters.js", "add_torrent.js", "polling.js", "app.js")
    ]
    proc = subprocess.run(
        [node, "-e", _NODE_CONTRACT_PARITY_PROBE, *files, view,
         json.dumps(VIEW_ARRAYS[view])],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, "contract-parity node probe crashed: {}".format((proc.stderr or "").strip()[:500])
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], (
        "view={} arrays={} parity failed: {}\nbaseline={}\ncold={}\nwarm={}\nkeys={}".format(
            view, report["arrays"], report["failed"], report["baseSnap"], report["coldSnap"], report["warmSnap"],
            report["kept"]
        )
    )


def test_torrent_view_arrays_include_singles_seam():
    """S7a: 种子页必须连带 singles hash 引用, 归组/删除才有 removed.singles 下发通道。

    VIEW_ARRAYS 是服务端全量裁剪与增量桶裁剪的单一事实源; 漏掉 singles 会让
    polling.js 的 removed.singles 消费位永远收不到种子页的陈旧行剔除信号。
    """
    assert "torrents" in VIEW_ARRAYS["torrent"]
    assert "singles" in VIEW_ARRAYS["torrent"], "S7a 接缝回退: view=torrent 不再带 singles 引用"


def test_frontend_consumer_raw_view_array_reads_confined():
    """Static guard plus a synthetic liveness probe (no dead branch)."""
    problems = []
    _scan_raw_view_array_reads(problems)
    assert problems == [], "raw view-array reads escaped their single-point accessors: {}".format(problems)

    sources = {name: read_shared(name) for name in _CONSUMER_SOURCES}
    needle = "return t ? t.dlspeed : 0;"
    assert sources["decorate.js"].count(needle) == 1, "liveness probe anchor changed; sync this guard"
    sources["decorate.js"] = sources["decorate.js"].replace(needle, "return this.groups.length;")
    injected = []
    _scan_raw_view_array_reads(injected, sources)
    assert any("totalDl" in p for p in injected), "static guard is dead: injected raw read not caught"
