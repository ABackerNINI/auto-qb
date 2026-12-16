r"""test_webui_seedview_partial_group_fallback 测试计划: 种子页 groups 缺席时删除框部分组回退(方案 D)

后端按视图分片, 种子页 VIEW_ARRAYS["torrent"] 只回 torrents/singles 不回 groups, 刷新后
decoratedGroups 恒空, 原 _partialGroupsOf/_findGroup 只走组面 => 部分组判定恒空、补全钮不渲染。
本电池加载真实 selection.js + delete_flow.js(node 电池, app.mixin 同实例注入等价), 钉住
occ_key 惰性索引回退链: 零网络/零端点/零载荷, 不挂 computed/不进模板/不写状态字段。

## 测试计划(每个测试函数一条)
- test_seedview_partial_groups_fallback_four_gates: 种子页 groups=[] 时同 occ_key 多成员命中 -> _partialGroupsOf 出 sel/total/name; 四类不触发(全选 sel==total / 单成员组 total<=1 / 虚拟行 virtual / 组键入选)逐例钉住
- test_seedview_find_group_occ_key_synthesis_and_priority: _findGroup 组面双 miss 时按 occ_key 合成最小组(key/name/virtual:false + 同键全部成员 hash), 组面命中返回权威对象逐字段一致(引用不变), filteredGroups 命中与 decoratedGroups 优先级不被回退覆盖, 全 miss 返回 null
- test_seedview_del_expand_hashes_union: _delExpandHashes 种子页补全 == 同 occ_key 未选成员并集(去重/排除已选/多组并集), 与辅种页权威组面结果一致
- test_seedview_delete_view_matches_group_page: _deleteView 种子页单辅种部分组 hero 名/meta 与辅种页逐字段一致, 部分组+未归组混选的 hero count/covered/ungrouped 亦逐字段一致
- test_seedview_group_page_zero_regression: 辅种页 groups 非空时既有五形态逐字节不变(组键入选/全选/部分/跨组混合/单成员+虚拟行), 极端竞态缺组面/缺 torrents 不抛不误拦

无 node 静默跳过(与既有 node 电池同口径, 不引入 pytest skip)。
"""

import json
import os
import shutil
import subprocess

from webui_helpers import STATIC_ROOT

_SEL_PATH = os.path.join(STATIC_ROOT, "shared", "selection.js")
_DEL_PATH = os.path.join(STATIC_ROOT, "shared", "delete_flow.js")

_NODE_SEEDVIEW_FALLBACK_PROBE = r"""
const fs = require("fs");
global.window = {};
global.L10N_GROUP = "辅种";  // app.js 顶部常量, _deleteView 多目标分支引用
const selSrc = fs.readFileSync(process.argv[1], "utf8");
eval(selSrc + "\n;globalThis.__SEL__ = window.AQB_SELECTION;");
const delSrc = fs.readFileSync(process.argv[2], "utf8");
eval(delSrc + "\n;globalThis.__DEL__ = window.AQB_DELETE;");
// 两 mixin 合并进同一 ctx(生产由 app.mixin 逐个注入同一 Vue 实例, this 等价)
const M = Object.assign({}, globalThis.__SEL__.methods, globalThis.__DEL__.methods);
const memberHashesOf = (list) => (list || []).map(
  (m) => (typeof m === "string" ? m : (m && m.hash) || "")).filter(Boolean);
const fmtSize = (v) => String(v);

// 种子页平铺行: 组 kA 三成员 / 组 kC 两成员 / 组 kB 单成员 / 未归组 zz / 双成员虚拟行 v1,v2
const T = [
  { hash: "h1", name: "Alpha.S01E01-GROUP", occ_key: "kA", size: 10, site: "s1", save_path: "/p/A" },
  { hash: "h2", name: "Alpha.S01E02-GROUP", occ_key: "kA", size: 10, site: "s1", save_path: "/p/A" },
  { hash: "h3", name: "Alpha.S01E03-GROUP", occ_key: "kA", size: 10, site: "s1", save_path: "/p/A" },
  { hash: "c1", name: "Charlie.S01E01-GROUP", occ_key: "kC", size: 3, site: "s2", save_path: "/p/C" },
  { hash: "c2", name: "Charlie.S01E02-GROUP", occ_key: "kC", size: 3, site: "s2", save_path: "/p/C" },
  { hash: "s1", name: "Solo.Seed", occ_key: "kB", size: 4, site: "s3", save_path: "/p/S" },
  { hash: "zz", name: "Ungrouped", occ_key: null, size: 2, site: "s9", save_path: "/p/U" },
  { hash: "v1", name: "Virtual1", occ_key: null, size: 1 },
  { hash: "v2", name: "Virtual2", occ_key: null, size: 1 },
];
const memberByHash = new Map(T.map((m) => [m.hash, m]));
// 辅种页权威组面: name 取 recs[0].name(与 views_group.py 同口径), members 为行对象
const GA = { key: "kA", name: "Alpha.S01E01-GROUP", count: 3, members: [T[0], T[1], T[2]] };
const GC = { key: "kC", name: "Charlie.S01E01-GROUP", count: 2, members: [T[3], T[4]] };
const GB = { key: "kB", name: "Solo.Seed", count: 1, members: [T[5]] };
const V1 = { key: "u-zz", virtual: true, members: [{ hash: "zz" }] };
const V2 = { key: "u-v2", virtual: true, members: [{ hash: "v1" }, { hash: "v2" }] };
const GROUPS = [GA, GC, GB, V1, V2];

const mkCtx = (seed, over) => Object.assign({}, M, {
  memberHashesOf,
  memberByHash,
  fmtSize,
  decoratedGroups: seed ? [] : GROUPS,
  filteredGroups: seed ? [] : GROUPS,
  torrents: T,
}, over || {});
const seed = (over) => mkCtx(true, over);
const auth = (over) => mkCtx(false, over);

const groups = {};
const check = (g, name, cond) => {
  if (!groups[g]) groups[g] = [];
  groups[g].push([name, !!cond]);
};
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const names = (hashes) => hashes.slice().sort().join(",");

// ---- case: seedview partial groups predicate + four no-trigger gates ----
check("partial", "种子页 groups=[] 同 occ_key 三成员选 1 -> sel=1 total=3 name=首成员名", (() => {
  const r = M._partialGroupsOf.call(seed(), [], ["h1"]);
  return r.length === 1 && r[0].key === "kA" && r[0].sel === 1 &&
    r[0].total === 3 && r[0].name === "Alpha.S01E01-GROUP";
})());
check("partial", "种子页两组部分命中 -> 各出一条且口径互不串", (() => {
  const r = M._partialGroupsOf.call(seed(), [], ["h1", "c2"]);
  return r.length === 2 && r.some((p) => p.key === "kA" && p.sel === 1 && p.total === 3) &&
    r.some((p) => p.key === "kC" && p.sel === 1 && p.total === 2);
})());
check("partial", "不触发1: 全选 sel===total -> 空", M._partialGroupsOf.call(seed(), [], ["h1", "h2", "h3"]).length === 0);
check("partial", "不触发2: 单成员组 total<=1 -> 空", M._partialGroupsOf.call(seed(), [], ["s1"]).length === 0);
check("partial", "不触发3: 虚拟行(未归组 occ_key 空) -> 空", M._partialGroupsOf.call(seed(), [], ["zz", "v1"]).length === 0);
check("partial", "不触发4: 组键入选 -> 空(即使成员只选 1 个)",
  M._partialGroupsOf.call(seed(), ["kA"], ["h1"]).length === 0);
check("partial", "空入参/未知 hash -> 空不抛", (() => {
  try {
    return M._partialGroupsOf.call(seed(), null, null).length === 0 &&
      M._partialGroupsOf.call(seed(), [], ["nope"]).length === 0;
  } catch (e) { return false; }
})());

// ---- case: _findGroup lazy synthesis + authoritative priority ----
check("find", "组面双 miss -> 按 occ_key 合成最小组(key/name/virtual:false/全部成员 hash)", (() => {
  const r = M._findGroup.call(seed(), "kA");
  return !!r && r.key === "kA" && r.name === "Alpha.S01E01-GROUP" && r.virtual === false &&
    eq(names(memberHashesOf(r.members)), "h1,h2,h3");
})());
check("find", "合成 members 含未选与已选全部同键成员(选择态不裁成员)", (() => {
  const c = seed({ selMembers: ["h1"] });
  const r = M._findGroup.call(c, "kA");
  return !!r && memberHashesOf(r.members).includes("h1") &&
    memberHashesOf(r.members).includes("h2") && memberHashesOf(r.members).includes("h3");
})());
check("find", "decoratedGroups 命中 -> 返回权威对象逐字段一致(引用不变, 不被回退覆盖)",
  M._findGroup.call(auth(), "kA") === GA);
check("find", "decoratedGroups miss + filteredGroups 命中 -> 返回 filtered 权威对象",
  M._findGroup.call(seed({ filteredGroups: [GC] }), "kC") === GC);
check("find", "decoratedGroups 与 filteredGroups 同名不同实例 -> decoratedGroups 优先",
  (() => {
    const other = { key: "kA", name: "Filtered.Priority.Wrong", members: [] };
    return M._findGroup.call(seed({ filteredGroups: [other] }), "kA") === other &&
      M._findGroup.call(auth({ filteredGroups: [other] }), "kA") === GA;
  })());
check("find", "三面全 miss -> null(不造组, 不误拦)", (() => {
  const c = seed({ torrents: [], filteredGroups: [] });
  return M._findGroup.call(c, "absent") === null;
})());

// ---- case: _delExpandHashes union, dedupe, exclude selected ----
check("expand", "种子页补全 == 同 occ_key 未选成员并集(排除已选/去重)",
  eq(names(M._delExpandHashes.call(seed(), [], ["h1"])), "h2,h3"));
check("expand", "重复 hash 入参不影响补集",
  eq(names(M._delExpandHashes.call(seed(), [], ["h1", "h1"])), "h2,h3"));
check("expand", "多组混合补全 == 各组未选成员并集",
  eq(names(M._delExpandHashes.call(seed(), [], ["h1", "c1"])), "c2,h2,h3"));
check("expand", "种子页补全与辅种页权威组面逐字段一致",
  eq(names(M._delExpandHashes.call(seed(), [], ["h1"])),
    names(M._delExpandHashes.call(auth(), [], ["h1"]))));
check("expand", "无部分组 -> 空补集不误拦", M._delExpandHashes.call(seed(), [], []).length === 0);

// ---- case: _deleteView seed page == group page (hero/meta/covered/ungrouped) ----
check("view", "种子页单辅种部分组 hero 名/meta 与辅种页逐字段一致", (() => {
  const s = M._deleteView.call(seed(), [], ["h1"], { deleteFiles: true });
  const a = M._deleteView.call(auth(), [], ["h1"], { deleteFiles: true });
  return eq(s, a) && s.hero.kind === "name" && s.hero.text === "Alpha.S01E01-GROUP" &&
    eq(s.meta, ["已选 1 个种子", "10"]) && s.gap === 2 && s.canExpand === true &&
    s.blocks[0] && s.blocks[0].tone === "error";
})());
check("view", "部分组+未归组混选 -> hero count/meta covered+ungrouped 与辅种页逐字段一致", (() => {
  const s = M._deleteView.call(seed(), [], ["h1", "zz"], {});
  const a = M._deleteView.call(auth(), [], ["h1", "zz"], {});
  return eq(s, a) && s.hero.kind === "count" && s.hero.text === "2 个种子" &&
    s.meta.includes("1 个辅种") && s.meta.includes("1 个未归组种子");
})());
check("view", "种子页补全态 hero/meta 与辅种页逐字段一致(实际占用口径不变)", (() => {
  const opts = { deleteFiles: true, expanded: true, gap0: 2 };
  const s = M._deleteView.call(seed(), [], ["h1"], opts);
  const a = M._deleteView.call(auth(), [], ["h1"], opts);
  return eq(s, a) && s.gap === 0 && s.expanded === true &&
    s.hero.kind === "name" && s.hero.text === "Alpha.S01E01-GROUP";
})());

// ---- case: authoritative group page zero regression + R6 degradation ----
check("regress", "辅种页: 组键入选不触发(成员 hash 同存亦不触发)",
  M._partialGroupsOf.call(auth(), ["kA"], []).length === 0 &&
  M._partialGroupsOf.call(auth(), ["kA"], ["h1", "h2", "h3"]).length === 0);
check("regress", "辅种页: 全选 sel===total 不触发(组键未晋升降级面同)",
  M._partialGroupsOf.call(auth(), [], ["h1", "h2", "h3"]).length === 0);
check("regress", "辅种页: 部分选中 sel/total/name 逐字段与改前一致", (() => {
  const r = M._partialGroupsOf.call(auth(), [], ["h1"]);
  return r.length === 1 && r[0].key === "kA" && r[0].sel === 1 && r[0].total === 3 &&
    r[0].name === "Alpha.S01E01-GROUP";
})());
check("regress", "辅种页: 跨组混合(整组 A 组键 + 部分组 C 散员)只列 C", (() => {
  const r = M._partialGroupsOf.call(auth(), ["kA"], ["c1"]);
  return r.length === 1 && r[0].key === "kC" && r[0].sel === 1 && r[0].total === 2;
})());
check("regress", "辅种页: 单成员组/单成员虚拟行/双成员虚拟行均不触发",
  M._partialGroupsOf.call(auth(), [], ["s1"]).length === 0 &&
  M._partialGroupsOf.call(auth(), [], ["zz"]).length === 0 &&
  M._partialGroupsOf.call(auth(), [], ["v1"]).length === 0);
check("regress", "辅种页: 组面覆盖得住目标 hash 时回退零介入(权威组对象引用不变)",
  (() => {
    const r = M._partialGroupsOf.call(auth(), [], ["h1"]);
    return r.length === 1 && r[0].key === "kA" && M._findGroup.call(auth(), "kA") === GA;
  })());
check("regress", "极端竞态: decoratedGroups/torrents 全缺不抛且空返回(R6 不误拦)", (() => {
  try {
    return M._partialGroupsOf.call({ memberHashesOf }, [], ["h1"]).length === 0 &&
      M._delExpandHashes.call({ memberHashesOf, decoratedGroups: [], filteredGroups: [],
        _partialGroupsOf: () => [{ key: "kA", name: "x", sel: 1, total: 3 }],
        _findGroup: () => null }, [], ["h1"]).length === 0;
  } catch (e) { return false; }
})());
check("regress", "name 缺失 -> 兜组 key(组面与回退同口径)", (() => {
  const fromFace = M._partialGroupsOf.call(
    { memberHashesOf, decoratedGroups: [{ key: "X", members: [{ hash: "a" }, { hash: "b" }] }] },
    [], ["a"]);
  const fromSeed = M._partialGroupsOf.call(
    seed({ torrents: [{ hash: "a", occ_key: "Y" }, { hash: "b", occ_key: "Y" }] }), [], ["a"]);
  return fromFace.length === 1 && fromFace[0].name === "X" &&
    fromSeed.length === 1 && fromSeed[0].name === fromSeed[0].key;
})());

const out = {};
for (const [g, items] of Object.entries(groups)) {
  out[g] = {
    ok: items.filter((c) => c[1]).length,
    total: items.length,
    failed: items.filter((c) => !c[1]).map((c) => c[0]),
  };
}
console.log(JSON.stringify(out));
"""

_REPORT = None


def _report():
    """跑一次 node 电池并缓存报告(五个用例共用同一份探针输出)。"""
    global _REPORT
    if _REPORT is None:
        node = shutil.which("node")
        assert node, "无 node: 本电池静默跳过(与既有 node 电池同口径)"
        proc = subprocess.run(
            [node, "-e", _NODE_SEEDVIEW_FALLBACK_PROBE, _SEL_PATH, _DEL_PATH],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.returncode == 0, f"node 电池跑挂: {proc.stderr.strip()}"
        _REPORT = json.loads(proc.stdout.strip().splitlines()[-1])
    return _REPORT


def _assert_case(name):
    report = _report()
    assert name in report, f"node 电池缺用例组 {name}"
    case = report[name]
    assert case["failed"] == [], (f"{name} {case['ok']}/{case['total']} 过, 失败: {case['failed']}")


def test_seedview_partial_groups_fallback_four_gates():
    """种子页 groups=[] 时同 occ_key 多成员命中出判定, 四类不触发逐例钉住。"""
    _assert_case("partial")


def test_seedview_find_group_occ_key_synthesis_and_priority():
    """_findGroup 惰性合成最小组, 权威组面/filteredGroups 优先级不被回退覆盖。"""
    _assert_case("find")


def test_seedview_del_expand_hashes_union():
    """补全集合 == 同 occ_key 未选成员并集(去重/排除已选/多组并集), 与辅种页一致。"""
    _assert_case("expand")


def test_seedview_delete_view_matches_group_page():
    """种子页删除框 hero 名/covered/ungrouped/meta 与辅种页逐字段一致。"""
    _assert_case("view")


def test_seedview_group_page_zero_regression():
    """辅种页 groups 非空既有五形态逐字节不变, 极端竞态不抛不误拦。"""
    _assert_case("regress")
