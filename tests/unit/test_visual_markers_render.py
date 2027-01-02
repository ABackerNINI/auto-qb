"""test_visual_markers_render 测试计划: WEBUI 视觉标识渲染引擎守阵(计划 26-12-16-0230 S2, 步骤 id: render-engine)

## 背景
S2 主表先行(组行 + 种子行): 行判定纯函数 `VMR_ENGINE`(shared/visual_markers_render.js 顶部单点) ->
行底色表达式 `--vmk-fill`(color-mix(in srgb, var(--vmk-slot-N) 权重, var(--bg)) 单色档 / 可选分段色带) ->
mixin `AQB_VMK_RENDER` 的行模板绑定两件套(vmkCls / vmkStyle) + chip 流光绑定(vmkChipCls) + 读侧缓存 vmkMapReload。
行级 tooltip 已移除(27-01-02 计划 webui-visual-marker-chip-shimmer), 标识名由命中映射的
.tag-chip/.cat-chip 流光承载(VMR_ENGINE.chipSlot -> vmk-mark vmk-slot-N)。
层序/状态让位/流光在 shared/visual_markers.css(零色值, 只消费 --vmk-* 令牌); 色号槽位令牌在四皮肤主题 CSS
(atlas/console/flux style.css + prism 五主题 themes/*.css, 8 个 --vmk-* 名集相等)。

本文件守阵两层:
  1. node 电池真跑(不经字符串锚): 判定纯函数全形态(compile 归一/丢弃/matchRow 映射序与去重/
     matchGroup 全命中-部分命中两态/fill 单色-色带-几何 px 停靠/classOf/chipSlot) + mixin 语义
     (vmkMapReload 显式/缺键回落预置/清空/失败保持; vmkHits memo 命中与失效; vmkChipCls 命中与让位;
     band 档偏好写入); 以及呈现偏好 boot 读值(localStorage 单键 -> html[data-vmk-render], 默认 single 保守档)。
  2. 静态守阵: app.js mixin 注入与次序; 四皮肤 manifest 装载序(visual_markers.js < render < state.js <
     app.js) 与 index.html CSS link(row_lang.css 之后恰一次); 行模板两件套(主表组行/种子行 + S6 次级
     面辅种明细行/剧行/集行/集明细成员行/未识别行)与 7 处视觉标识 tooltip 清零 + 6 处 chip 流光绑定;
     刷新点接线(auth/lifecycle/config_editor); state.js 新键; ui_prefs.js 偏好键登记; visual-markers.html
     呈现档 select; visual_markers.css 层序与 chip 流光关键形态 + 零字面色值; 四皮肤 8 个 --vmk-* 令牌
     名集相等, 槽位为逐主题色号原值表(S4/D11: 显式 hex 原值且六枚互异、prism 五主题原值两两不同、
     亮主题权重 14-16%)。

## 测试计划(每个测试函数一条)
- test_vmr_engine_node_battery: node 电池真跑 VMR_ENGINE 判定纯函数 —— compile 归一(trim/name 缺省/
  slot 归一/icon 白名单与槽位回落/非法条目丢弃/列表序 sig); matchRow(tag 交集/category 相等/映射序优先/去重/区分大小写/
  空输入); matchGroup(全命中 partial:false / 部分命中 partial:true / 单成员组=行语义 / 空成员 / 无命中);
  fill(空 ""/single/partial 权重/band 单命中=single/band 2-3 段绝对 px 停靠/BAND_PX); classOf(空/
  vmk-on/vmk-on vmk-part 只看主标识); chipSlot(source+value 精确匹配/tag 与 category 两类源/列表序最高优先/
  大小写敏感/空白不 trim(与行命中精确同口径)/未命中 null/非法 source); mixin(vmkMapReload 显式 markers/缺键回落 schema 预置/
  显式空列表清空/失败保持旧缓存; vmkHits 行/组两套 WeakMap memo 命中与输入变更失效、映射 sig 变更重算;
  vmkStyle/vmkCls 无命中 null/空串; vmkChipCls 命中产 vmk-mark vmk-slot-N/未命中空串;
  band 档 vmkSetRenderMode 写 state+localStorage+html 属性、非法值回落 single; S6 membersOf 剧行
  seasons/episodes 展平去重 + 剧行走 matchGroup/两件套同口径)
- test_vmr_pref_boot_node_battery: node 电池真跑呈现偏好 boot 读取 —— 空存储/非法值回落 single、
  band 读回 band 并同步 html[data-vmk-render]、键名与 MODES 单点
- test_vmr_render_wiring_static: 静态接线守阵 —— app.js mixin 注入与 AQB_VISUAL_MARKERS 次序; 四皮肤
  manifest 装载序 visual_markers.js < visual_markers_render.js < state.js < app.js; 四皮肤 index.html
  visual_markers.css link 恰一次且位于 row_lang.css 之后; groups.html/torrents.html/shows.html 主表与
  S6 次级面(辅种明细行/剧行/集行/集明细成员行/未识别行)行模板两件套绑定 + 无 vmkTip/data-aq-tip 视觉标识
  残留 + xtpl-cells.html/xtpl.html 6 处 chip vmkChipCls 绑定(含 hrExclClass 判让位)与无平行判定守阵;
  auth.js/lifecycle.js/config_editor.js 刷新点; state.js vmkMap/vmkRender; ui_prefs.js 偏好键登记;
  visual-markers.html 呈现档 select 接 vmkRenderMode/vmkSetRenderMode
- test_vmr_css_layer_and_token_static: 静态守阵 —— visual_markers.css 三段层序(flat/wave/亮主题)关键
  形态(.rl-scope .group-row.vmk-on / .rl-scope .member-row.vmk-on / > :first-child 镜像 / .rl-zebra 让位 / :not(:hover/.selected/
  .partial/.expanded/.search-hit) 让位 / var(--vmk-fill, var(--bg))) + chip 流光形态(vmk-slot-1..6 槽位映射/
  vmk-chip-sweep 3.6s ::after 扫光/::before 留空/.f-on 本体底线/HR+f-on 组合态底线走 background-image 不碰 HR box-shadow/
  .hr-excl 无流光/prefers-reduced-motion 降级)
  + 零字面色值 + 花括号配平; 四皮肤+prism 五主题 8 个 --vmk-* 令牌名集相等、各恰一次、槽位为逐主题色号原值表(显式 hex、六枚
  互异、prism 五主题两两不同, S4/D11 定稿)、亮主题权重 14-16%、权重为百分比且 0 < part < full
"""
import json
import os
import re
import shutil
import subprocess

from auto_qb.config import schema
from webui_helpers import STATIC_ROOT, _UI_ALL, _ui_manifest

_SHARED = os.path.join(STATIC_ROOT, "shared")
_RENDER_JS = os.path.join(_SHARED, "visual_markers_render.js")
_VMK_CSS = os.path.join(_SHARED, "visual_markers.css")
_STATE_JS = os.path.join(_SHARED, "state.js")
_APP_JS = os.path.join(_SHARED, "app.js")
_AUTH_JS = os.path.join(_SHARED, "auth.js")
_LIFECYCLE_JS = os.path.join(_SHARED, "lifecycle.js")
_CFG_EDITOR_JS = os.path.join(_SHARED, "config_editor.js")
_UI_PREFS_JS = os.path.join(_SHARED, "ui_prefs.js")
_GROUPS_TPL = os.path.join(_SHARED, "tpl", "groups.html")
_TORRENTS_TPL = os.path.join(_SHARED, "tpl", "torrents.html")
_SHOWS_TPL = os.path.join(_SHARED, "tpl", "shows.html")
_XTPL_CELLS_TPL = os.path.join(_SHARED, "tpl", "xtpl-cells.html")
_XTPL_TPL = os.path.join(_SHARED, "tpl", "xtpl.html")
_VM_TPL = os.path.join(_SHARED, "tpl", "visual-markers.html")

_SLOT_NAMES = [
    "--vmk-slot-1",
    "--vmk-slot-2",
    "--vmk-slot-3",
    "--vmk-slot-4",
    "--vmk-slot-5",
    "--vmk-slot-6",
    "--vmk-tint-w",
    "--vmk-tint-w-part",
]
_TOKEN_FILES = [
    os.path.join(STATIC_ROOT, "atlas", "style.css"),
    os.path.join(STATIC_ROOT, "console", "style.css"),
    os.path.join(STATIC_ROOT, "flux", "style.css"),
    os.path.join(STATIC_ROOT, "prism", "css", "themes", "ocean.css"),
    os.path.join(STATIC_ROOT, "prism", "css", "themes", "galaxy.css"),
    os.path.join(STATIC_ROOT, "prism", "css", "themes", "frost.css"),
    os.path.join(STATIC_ROOT, "prism", "css", "themes", "golden.css"),
    os.path.join(STATIC_ROOT, "prism", "css", "themes", "orbit.css"),
]

# node 电池: 桩 window/document/localStorage 后真跑 visual_markers_render.js, 输出全形态结果 JSON。
# schema constants 由 python 从后端 schema_payload() 原样传入(预置真值单点 = 后端, 不手抄第二份)。
_NODE_RENDER_PROBE = r"""
const fs = require("fs");
const store = {};
global.localStorage = {
  getItem(k) { return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
const attrs = {};
global.document = {
  documentElement: {
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null; },
  },
};
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));
const E = window.AQB_VMK_ENGINE;
const M = window.AQB_VMK_RENDER;
const P = window.AQB_VMK_RENDER_PREF;
const presets = JSON.parse(process.argv[2]);
const constants = JSON.parse(process.argv[3]);
const out = {};

// ---- 0. 挂载面与偏好初始态(默认 single 保守档)
out.globals = Object.keys(window).filter((k) => k.indexOf("AQB_VMK") === 0).sort();
out.prefKey = P.KEY;
out.prefModes = P.MODES.slice();
out.prefDefault = P.get();
out.attrAfterInit = attrs["data-vmk-render"] === undefined ? null : attrs["data-vmk-render"];
out.storeEmptyAtInit = Object.keys(store).length === 0;

// ---- 1. compile: 预置编译 + 归一/丢弃
const pre = E.compile(presets);
out.presetNames = pre.items.map((i) => i.name);
out.presetSlots = pre.items.map((i) => i.slot);
out.presetIcons = pre.items.map((i) => i.icon);
out.iconCases = E.compile([
  { source: "tag", value: "a", name: "A", color: "2", icon: "i-bolt" },
  { source: "tag", value: "b", name: "B", color: "2" },
  { source: "tag", value: "c", name: "C", color: "5", icon: "#i-trash" },
  { source: "tag", value: "d", name: "D", color: "6", icon: "\ud83d\udd1d" },
], constants).items.map((i) => i.icon);
out.noConstantsIconCases = E.compile([
  { source: "tag", value: "a", name: "A", color: "2", icon: "i-bolt" },
  { source: "tag", value: "b", name: "B", color: "2" },
  { source: "tag", value: "c", name: "C", color: "5", icon: "#i-trash" },
  { source: "tag", value: "d", name: "D", color: "6", icon: "\ud83d\udd1d" },
]).items.map((i) => i.icon);
out.slotIconsFallback = E.SLOT_ICONS.slice();
out.presetN = pre.items.length;
out.presetSig = pre.sig;
out.presetSigDiffersOnReorder = E.compile(presets.slice().reverse()).sig !== pre.sig;
const dirty = [
  { source: " tag ", value: "  HHan  ", name: "", color: "9" },
  { source: "bogus", value: "x" },
  { source: "tag", value: "   " },
  null, "str", [], 42,
  { source: "category", value: " Movies ", name: " 电影 ", color: " 3 " },
  { source: "tag", value: "x", color: 4 },
];
out.dirty = E.compile(dirty).items;
out.emptyCompileItems = E.compile(null).items.length;
out.emptyCompileSig = E.compile(null).sig;
out.slotCases = ["1", "6", " 2 ", "0", "7", "x", "", null, undefined, 3].map((v) => E.slot(v));

// ---- 2. matchRow: tag 交集 / category 相等 / 映射序优先 / 去重 / 区分大小写
const CL = [
  { source: "tag", value: "HHan", name: "特殊", color: "2" },
  { source: "category", value: "Movies", name: "待删", color: "1" },
  { source: "tag", value: "hr-e2e", name: "在追", color: "3" },
  { source: "tag", value: "low-ratio", name: "低比例", color: "4" },
];
const C = E.compile(CL);
out.rowSingle = E.matchRow(C, { tags: ["HHan", "x"], category: "TV" });
out.rowTriple = E.matchRow(C, { tags: ["HHan", "hr-e2e"], category: "Movies" });
out.rowMappingOrder = E.matchRow(C, { tags: ["low-ratio", "hr-e2e", "HHan"], category: "" }).map((h) => h.name);
out.rowDupTags = E.matchRow(C, { tags: ["HHan", "HHan"], category: "TV" }).length;
out.rowCaseSensitive = E.matchRow(C, { tags: ["hhan"], category: "movies" }).length;
out.rowNoTags = E.matchRow(C, { category: "TV" }).length;
out.rowNull = E.matchRow(C, null).length;
out.rowEmptyCompiled = E.matchRow(E.compile([]), { tags: ["HHan"], category: "Movies" }).length;
out.rowNoMapFields = E.matchRow(C, { tags: undefined, category: undefined }).length;

// ---- 3. matchGroup: 全命中 partial:false / 部分命中 partial:true / 单成员=行语义
const gMixed = E.matchGroup(C, [{ tags: ["HHan"], category: "TV" }, { tags: ["HHan", "hr-e2e"], category: "TV" }]);
out.groupMixed = gMixed; // 特殊 全命中, 在追 部分命中
const gPart = E.matchGroup(C, [{ tags: ["hr-e2e"], category: "TV" }, { tags: ["HHan", "hr-e2e"], category: "TV" }]);
out.groupPart = gPart; // 特殊 部分命中(主标识), 在追 全命中
out.groupSingle = E.matchGroup(C, [{ tags: ["HHan", "hr-e2e"], category: "Movies" }]);
out.groupEmpty = E.matchGroup(C, []).length;
out.groupNone = E.matchGroup(C, [{ tags: [], category: "TV" }, { tags: [], category: "" }]).length;
out.groupCatPartial = E.matchGroup(C, [{ tags: [], category: "Movies" }, { tags: [], category: "TV" }]);
out.groupCatAll = E.matchGroup(C, [{ category: "Movies" }, { category: "Movies" }]);
out.groupEmptyCompiled = E.matchGroup(E.compile([]), [{ tags: ["HHan"] }]).length;
out.groupNonArr = E.matchGroup(C, null).length;

// ---- 3b. S6 次级面聚合: 剧行 seasons[*].episodes[*].members 展平(按 hash 去重); 单行/原始串跳过
const hA = { hash: "hA", tags: ["HHan"], category: "TV" };
const hB = { hash: "hB", tags: ["HHan", "hr-e2e"], category: "TV" };
const showObj = { seasons: [{ episodes: [{ members: [hA] }, { members: [hA, hB] }] }] };
out.showMembersLen = E.membersOf(showObj).length;
out.showMembersHashes = E.membersOf(showObj).map((m) => m.hash);
out.membersOfGroupLen = E.membersOf({ members: [hA] }).length;
out.membersOfRow = E.membersOf({ tags: ["HHan"], category: "TV" });
out.membersOfEmptySeasonsLen = E.membersOf({ seasons: [] }).length;
out.membersOfRawStringsLen = E.membersOf({ seasons: [{ episodes: [{ members: ["hA", null] }] }] }).length;
// S6 剧行 fullMembers(过滤前全集)优先于裁剪后的 seasons, 防搜索/筛选切换让满/部分命中与 tip 跳变
const showFiltered = { seasons: [{ episodes: [{ members: [hA] }] }], fullMembers: [hA, hB] };
out.showFullMembersLen = E.membersOf(showFiltered).length;
out.showFullMembersHashes = E.membersOf(showFiltered).map((m) => m.hash);

// ---- 4. primary / mixExpr / fill / classOf / chipSlot
const h1 = E.matchRow(C, { tags: ["HHan"], category: "TV" });
const h3 = E.matchRow(C, { tags: ["HHan", "hr-e2e"], category: "Movies" });
out.primaryEmpty = E.primary([]);
out.primaryName = E.primary(h3).name;
out.mixFull = E.mixExpr("2", false);
out.mixPart = E.mixExpr("2", true);
out.mixBadSlot = E.mixExpr("9", false);
out.fillEmptySingle = E.fill([], "single");
out.fillEmptyBand = E.fill([], "band");
out.fillSingle = E.fill(h1, "single");
out.fillSingleBand = E.fill(h1, "band");
out.fillBand2 = E.fill(h3.slice(0, 2), "band");
out.fillBand3 = E.fill(h3, "band");
out.fillBandPart = E.fill(gMixed, "band");
out.bandPx = E.BAND_PX;
out.clsEmpty = E.classOf([]);
out.clsFull = E.classOf(h1);
out.clsPart = E.classOf(gPart);
out.clsPartNotPrimary = E.classOf(gMixed);
out.chipSlotEmpty = E.chipSlot(E.compile([]), "tag", "HHan");
out.chipSlotTag = E.chipSlot(C, "tag", "HHan");
out.chipSlotCat = E.chipSlot(C, "category", "Movies");
out.chipSlotCase = E.chipSlot(C, "tag", "hhan");
out.chipSlotBadSource = E.chipSlot(C, "bogus", "HHan");
out.chipSlotCatAsTag = E.chipSlot(C, "tag", "Movies");
out.chipSlotNull = E.chipSlot(C, "tag", null);
out.chipSlotTrim = E.chipSlot(C, " tag ", " HHan ");
// 同 source+value 重复映射时列表序最高者(优先级序)取色
out.chipSlotFirstWins = E.chipSlot(E.compile([
  { source: "tag", value: "dup", color: "2" },
  { source: "tag", value: "dup", color: "5" },
]), "tag", "dup");

// ---- 5. mixin: vmkMapReload / memo / 三件套 / 偏好写入
const treeExplicit = { tree: { config: { web: { visual_markers: { markers: [
  { source: "tag", value: "HHan", name: "特殊", color: "2" },
  { source: "category", value: "Movies", name: "待删", color: "1" },
] } } } } };
const treeMissing = { tree: { config: { web: { skip_check_menu: "true" } } } };
const treeCleared = { tree: { config: { web: { visual_markers: { markers: [] } } } } };
const schemaResp = { constants: Object.assign({ visual_marker_presets: presets }, constants) };
let confResp = treeExplicit;
let mode = "ok";
const calls = [];
const ctx = {
  vmkMap: { sig: "", items: [] },
  vmkRender: "single",
  api(url) {
    calls.push(url);
    if (mode === "fail") return Promise.reject(new Error("boom"));
    if (url === "/api/config") return Promise.resolve(confResp);
    if (url === "/api/config/schema") return Promise.resolve(schemaResp);
    return Promise.reject(new Error("unexpected url " + url));
  },
};
for (const k of Object.keys(M.methods)) ctx[k] = M.methods[k];

(async () => {
  // 空映射守阵: 零命中 = 空串 / null / 空串
  out.zeroCls = ctx.vmkCls({ tags: ["HHan"], category: "Movies" });
  out.zeroStyle = ctx.vmkStyle({ tags: ["HHan"], category: "Movies" });
  out.zeroChipCls = ctx.vmkChipCls("tag", "HHan");
  out.defaultMode = ctx.vmkRenderMode();

  // 显式 markers
  await ctx.vmkMapReload();
  out.reloadCalls = calls.slice();
  out.reloadNames = ctx.vmkCompiled().items.map((i) => i.name);
  out.reloadSig = ctx.vmkCompiled().sig;

  // S6 次级面: 剧行走 matchGroup 聚合(特殊全命中), cls/style 与主表同口径;
  // 剧集成员标签变更 -> 聚合 memo 失效且转部分命中。
  const showRow = { seasons: [{ episodes: [{ members: [
    { hash: "hA", tags: ["HHan"], category: "TV" },
    { hash: "hB", tags: ["HHan", "hr-e2e"], category: "TV" },
  ] }] }] };
  const sh1 = ctx.vmkHits(showRow);
  out.showHits = sh1;
  out.showCls = ctx.vmkCls(showRow);
  out.showStyle = ctx.vmkStyle(showRow);
  out.showChipCls = ctx.vmkChipCls("tag", "HHan");
  out.showMemoSame = ctx.vmkHits(showRow) === sh1;
  showRow.seasons[0].episodes[0].members[1].tags = [];
  const sh2 = ctx.vmkHits(showRow);
  out.showMemoInvalidated = sh2 !== sh1 && sh2[0].partial === true;
  out.showPartialCls = ctx.vmkCls(showRow);
  // 搜索/筛选把可见 seasons 裁到仅 hA 时: 剧行仍按 fullMembers(hA+hB) 聚合 = 部分命中, 不跳成满强度
  const showFilteredRow = {
    fullMembers: [
      { hash: "fA", tags: ["HHan"], category: "TV" },
      { hash: "fB", tags: [], category: "TV" },
    ],
    seasons: [{ episodes: [{ members: [{ hash: "fA", tags: ["HHan"], category: "TV" }] }] }],
  };
  out.showFilteredHits = ctx.vmkHits(showFilteredRow);
  out.showFilteredCls = ctx.vmkCls(showFilteredRow);

  // memo: 行对象 WeakMap 命中 / 同内容数组同键 / 内容变更失效 / category 变更失效
  const row = { tags: ["HHan"], category: "TV" };
  const a1 = ctx.vmkHits(row);
  out.memoSame = ctx.vmkHits(row) === a1 && a1.length === 1;
  row.tags = ["HHan"];
  out.memoSameContent = ctx.vmkHits(row) === a1;
  row.tags = ["x"];
  const a3 = ctx.vmkHits(row);
  out.memoChanged = a3 !== a1 && a3.length === 0;
  row.category = "Movies";
  out.memoCatChanged = ctx.vmkHits(row).map((h) => h.name);
  // 组行 memo: 成员追加后失效且转部分命中
  const grp = { members: [{ tags: ["HHan"], category: "TV" }] };
  const g1 = ctx.vmkHits(grp);
  out.groupMemoSame = ctx.vmkHits(grp) === g1 && g1.length === 1 && g1[0].partial === false;
  grp.members.push({ tags: [], category: "TV" });
  const g3 = ctx.vmkHits(grp);
  out.groupMemoInvalidated = g3 !== g1 && g3[0].partial === true;
  out.groupStyle = ctx.vmkStyle(grp);
  out.groupChipCls = ctx.vmkChipCls("category", "Movies");
  out.groupChipClsTag = ctx.vmkChipCls("tag", "HHan");
  out.rowStyle = ctx.vmkStyle(row);
  out.rowChipCls = ctx.vmkChipCls("tag", "HHan");
  out.rowChipClsCat = ctx.vmkChipCls("category", "Movies");
  out.rowChipClsMiss = ctx.vmkChipCls("tag", "x");
  out.rowCls = ctx.vmkCls(row);

  // 缺键回落 schema 预置(且 sig 变更让同一 row 对象重算)
  confResp = treeMissing;
  await ctx.vmkMapReload();
  out.fallbackNames = ctx.vmkCompiled().items.map((i) => i.name);
  out.fallbackChipCls = ctx.vmkChipCls("tag", "特殊");
  out.fallbackPresetEq = JSON.stringify(ctx.vmkCompiled().sig) === JSON.stringify(pre.sig);
  out.sigChangedRecompute = ctx.vmkHits(row).map((h) => h.name);

  // 显式空列表 = 清空(零视觉)
  confResp = treeCleared;
  await ctx.vmkMapReload();
  out.clearedItems = ctx.vmkCompiled().items.length;
  out.clearedCls = ctx.vmkCls({ tags: ["HHan"], category: "Movies" });
  out.clearedChipCls = ctx.vmkChipCls("tag", "特殊");

  // 失败保持上次缓存
  confResp = treeExplicit;
  await ctx.vmkMapReload();
  out.beforeFailNames = ctx.vmkCompiled().items.map((i) => i.name);
  mode = "fail";
  await ctx.vmkMapReload();
  out.afterFailNames = ctx.vmkCompiled().items.map((i) => i.name);
  out.afterFailChipCls = ctx.vmkChipCls("tag", "HHan");
  mode = "ok";

  // band 档偏好写入: state + localStorage + html 属性; 非法值回落 single
  const multi = { tags: ["HHan"], category: "Movies" };
  out.singleStyle = ctx.vmkStyle(multi);
  out.setBand = ctx.vmkSetRenderMode("band");
  out.bandRender = ctx.vmkRenderMode();
  out.bandStored = store["autoqb.ui.vmkRender"];
  out.bandAttr = attrs["data-vmk-render"];
  out.bandStyle = ctx.vmkStyle(multi);
  out.bandSingleHitStyle = ctx.vmkStyle({ tags: ["HHan"], category: "TV" });
  out.setBad = ctx.vmkSetRenderMode("bogus");
  out.badStored = store["autoqb.ui.vmkRender"];
  out.badAttr = attrs["data-vmk-render"];
  out.badRender = ctx.vmkRenderMode();
  out.prefAfterSet = P.get();
  ctx.vmkRender = "weird";
  out.weirdMode = ctx.vmkRenderMode();
  out.nullRowCls = ctx.vmkCls(null);
  out.nullChipCls = ctx.vmkChipCls(null, undefined);

  console.log(JSON.stringify(out));
})();
"""

# 偏好 boot 读取电池: argv[2] = 预置存储值("__NONE__" = 无键)
_NODE_PREF_BOOT_PROBE = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[1], "utf8");
const stored = process.argv[2];
const store = {};
if (stored !== "__NONE__") store["autoqb.ui.vmkRender"] = stored;
let setCalls = 0;
const attrs = {};
global.localStorage = {
  getItem(k) { return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; },
  setItem(k, v) { setCalls++; store[k] = String(v); },
};
global.document = {
  documentElement: {
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null; },
  },
};
global.window = {};
eval(src);
const P = window.AQB_VMK_RENDER_PREF;
console.log(JSON.stringify({
  get: P.get(),
  attr: Object.prototype.hasOwnProperty.call(attrs, "data-vmk-render") ? attrs["data-vmk-render"] : null,
  key: P.KEY,
  modes: P.MODES.slice(),
  setCalls: setCalls,
}));
"""


def _run_node(node, probe, *args):
    proc = subprocess.run(
        [node, "-e", probe, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"探针跑挂: {proc.stderr.strip()}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _presets():
    from auto_qb.config import schema
    return schema.schema_payload()["constants"]["visual_marker_presets"]


def test_vmr_engine_node_battery():
    """node 电池真跑判定纯函数 + mixin 语义(S2 渲染引擎单点)"""
    node = shutil.which("node")
    if not node:
        return
    presets = _presets()
    constants = schema.schema_payload()["constants"]
    rep = _run_node(
        node, _NODE_RENDER_PROBE, _RENDER_JS, json.dumps(presets, ensure_ascii=False),
        json.dumps(constants, ensure_ascii=False)
    )

    # ---- 0. 挂载面 / 偏好初始态(默认 single 保守档; 初始不写 localStorage)
    assert rep["globals"] == ["AQB_VMK_ENGINE", "AQB_VMK_RENDER", "AQB_VMK_RENDER_PREF"], rep["globals"]
    assert rep["prefKey"] == "autoqb.ui.vmkRender", rep["prefKey"]
    assert rep["prefModes"] == ["single", "band"], rep["prefModes"]
    assert rep["prefDefault"] == "single", f"默认呈现档必须是 single(保守档): {rep['prefDefault']}"
    assert rep["attrAfterInit"] == "single", f"初始 html[data-vmk-render] 应为 single: {rep['attrAfterInit']}"
    assert rep["storeEmptyAtInit"] is True, "初始读偏好不得写 localStorage"

    # ---- 1. compile: 预置编译(与后端预置同形同序) + 归一/丢弃
    assert rep["presetN"] == len(presets), rep["presetN"]
    assert rep["presetNames"] == [p["name"] for p in presets], rep["presetNames"]
    assert rep["presetSlots"] == [p["color"] for p in presets], rep["presetSlots"]
    assert rep["presetIcons"] == [p["icon"] for p in presets], "D20 预置编译须保留专属图标"
    assert rep["iconCases"] == [
        "i-bolt",  # 白名单内直接用条目 icon
        constants["visual_marker_slot_icons"][1],  # 缺 icon 按槽位 2 回落
        constants["visual_marker_slot_icons"][4],  # # 前缀非法 -> 槽位 5
        constants["visual_marker_slot_icons"][5],  # emoji 非法 -> 槽位 6
    ], f"D20 图标白名单/槽位回落不对: {rep['iconCases']}"
    assert rep["noConstantsIconCases"] == ["i-bolt"] + [
        constants["visual_marker_slot_icons"][1],
        constants["visual_marker_slot_icons"][4],
        constants["visual_marker_slot_icons"][5],
    ], f"D20 constants 缺席时的形态白名单/槽位回落口径分叉: {rep['noConstantsIconCases']}"
    assert tuple(rep["slotIconsFallback"]) == tuple(
        schema.VISUAL_MARKER_SLOT_ICONS
    ), (f"VMR_ENGINE.SLOT_ICONS 与后端 schema.VISUAL_MARKER_SLOT_ICONS 漂移: {rep['slotIconsFallback']}")
    assert rep["presetSigDiffersOnReorder"] is True, "映射 sig 必须含列表序(换序 = 换优先级 = 必须重算)"
    assert rep["dirty"] == [
        {
            "source": "tag",
            "value": "HHan",
            "name": "HHan",
            "slot": "1",
            "icon": constants["visual_marker_slot_icons"][0]
        },
        {
            "source": "category",
            "value": "Movies",
            "name": "电影",
            "slot": "3",
            "icon": constants["visual_marker_slot_icons"][2]
        },
        {
            "source": "tag",
            "value": "x",
            "name": "x",
            "slot": "4",
            "icon": constants["visual_marker_slot_icons"][3]
        },
    ], f"compile 归一/丢弃不对: {rep['dirty']}"
    assert rep["emptyCompileItems"] == 0, "空/缺映射应编译成空列表"
    assert rep["slotCases"] == ["1", "6", "2", "1", "1", "1", "1", "1", "1", "3"], rep["slotCases"]

    # ---- 2. matchRow
    assert rep["rowSingle"] == [{"idx": 0, "name": "特殊", "slot": "2", "partial": False}], rep["rowSingle"]
    assert rep["rowTriple"] == [
        {
            "idx": 0,
            "name": "特殊",
            "slot": "2",
            "partial": False
        },
        {
            "idx": 1,
            "name": "待删",
            "slot": "1",
            "partial": False
        },
        {
            "idx": 2,
            "name": "在追",
            "slot": "3",
            "partial": False
        },
    ], rep["rowTriple"]
    assert rep["rowMappingOrder"] == ["特殊", "在追", "低比例"], (f"命中顺序必须按映射列表序(优先级序), 不按 tag 顺序: {rep['rowMappingOrder']}")
    assert rep["rowDupTags"] == 1, "重复 tag 不得产重复标识"
    assert rep["rowCaseSensitive"] == 0, "tag/category 匹配区分大小写"
    assert rep["rowNoTags"] == 0 and rep["rowNull"] == 0, rep
    assert rep["rowEmptyCompiled"] == 0, "空映射永不命中(零配置零视觉)"
    assert rep["rowNoMapFields"] == 0, rep["rowNoMapFields"]

    # ---- 3. matchGroup: 全命中/部分命中两态
    assert rep["groupMixed"] == [
        {
            "idx": 0,
            "name": "特殊",
            "slot": "2",
            "partial": False
        },
        {
            "idx": 2,
            "name": "在追",
            "slot": "3",
            "partial": True
        },
    ], f"组行聚合(逐映射全/部分命中)不对: {rep['groupMixed']}"
    assert rep["groupPart"] == [
        {
            "idx": 0,
            "name": "特殊",
            "slot": "2",
            "partial": True
        },
        {
            "idx": 2,
            "name": "在追",
            "slot": "3",
            "partial": False
        },
    ], rep["groupPart"]
    assert rep["groupSingle"] == [
        {
            "idx": 0,
            "name": "特殊",
            "slot": "2",
            "partial": False
        },
        {
            "idx": 1,
            "name": "待删",
            "slot": "1",
            "partial": False
        },
        {
            "idx": 2,
            "name": "在追",
            "slot": "3",
            "partial": False
        },
    ], "单成员组应等价行语义(全命中)"
    assert rep["groupEmpty"] == 0 and rep["groupNone"] == 0 and rep["groupNonArr"] == 0, "空成员/无命中/非法入参应返回空"
    assert rep["groupCatPartial"] == [{"idx": 1, "name": "待删", "slot": "1", "partial": True}], rep["groupCatPartial"]
    assert rep["groupCatAll"] == [{"idx": 1, "name": "待删", "slot": "1", "partial": False}], rep["groupCatAll"]
    assert rep["groupEmptyCompiled"] == 0, rep["groupEmptyCompiled"]

    # ---- 3b. S6 次级面聚合: 剧行 seasons/episodes 展平去重 + 单行/原始串边界
    assert rep["showMembersLen"] == 2, f"剧行成员展平应按 hash 去重: {rep['showMembersLen']}"
    assert rep["showMembersHashes"] == ["hA", "hB"], rep["showMembersHashes"]
    assert rep["membersOfGroupLen"] == 1, rep["membersOfGroupLen"]
    assert rep["membersOfRow"] is None, "普通成员/种子行 membersOf 必须 null(走 matchRow 单行语义)"
    assert rep["membersOfEmptySeasonsLen"] == 0, rep["membersOfEmptySeasonsLen"]
    assert rep["membersOfRawStringsLen"] == 0, "原始 hash 串/空项不产成员对象(不误当 tag 行)"
    assert rep["showFullMembersLen"] == 2, "剧行应优先取 fullMembers(过滤前全集), 不从裁剪 seasons 聚合"
    assert rep["showFullMembersHashes"] == ["hA", "hB"], rep["showFullMembersHashes"]

    # ---- 4. primary / fill / classOf / chipSlot
    assert rep["primaryEmpty"] is None and rep["primaryName"] == "特殊", rep
    assert rep["mixFull"] == "color-mix(in srgb, var(--vmk-slot-2) var(--vmk-tint-w), var(--bg))", rep["mixFull"]
    assert rep["mixPart"] == "color-mix(in srgb, var(--vmk-slot-2) var(--vmk-tint-w-part), var(--bg))", rep["mixPart"]
    assert rep["mixBadSlot"] == "color-mix(in srgb, var(--vmk-slot-1) var(--vmk-tint-w), var(--bg))", rep["mixBadSlot"]
    assert rep["fillEmptySingle"] == "" and rep["fillEmptyBand"] == "", "无命中 = 空表达式(不落 style)"
    assert rep["fillSingle"] == rep["mixFull"], "单色档取主标识"
    assert rep["fillSingleBand"] == rep["mixFull"], "色带档单命中等同单色档"
    assert rep["bandPx"] == 96, rep["bandPx"]
    m2 = "color-mix(in srgb, var(--vmk-slot-2) var(--vmk-tint-w), var(--bg))"
    m1 = "color-mix(in srgb, var(--vmk-slot-1) var(--vmk-tint-w), var(--bg))"
    m3 = "color-mix(in srgb, var(--vmk-slot-3) var(--vmk-tint-w), var(--bg))"
    assert rep["fillBand2"] == f"linear-gradient(90deg, {m2} 0px 96px, {m1} 96px)", rep["fillBand2"]
    assert rep["fillBand3"] == f"linear-gradient(90deg, {m2} 0px 96px, {m1} 96px 192px, {m3} 192px)", (
        f"色带三段绝对 px 停靠不对: {rep['fillBand3']}"
    )
    p2 = "color-mix(in srgb, var(--vmk-slot-2) var(--vmk-tint-w-part), var(--bg))"
    mp3 = "color-mix(in srgb, var(--vmk-slot-3) var(--vmk-tint-w-part), var(--bg))"
    assert rep["fillBandPart"] == f"linear-gradient(90deg, {m2} 0px 96px, {mp3} 96px)", rep["fillBandPart"]
    assert rep["clsEmpty"] == "" and rep["clsFull"] == "vmk-on" and rep["clsPart"] == "vmk-on vmk-part", rep
    assert rep["clsPartNotPrimary"] == "vmk-on", "partial 类只看主标识(非主标识部分命中不影响类)"
    assert rep["chipSlotEmpty"] is None and rep["chipSlotTag"] == "2" and rep["chipSlotCat"] == "1", rep
    assert rep["chipSlotCase"] is None, "chip 值匹配区分大小写"
    assert rep["chipSlotBadSource"] is None and rep["chipSlotCatAsTag"] is None, "source 必须精确匹配 tag|category"
    assert rep["chipSlotNull"] is None and rep["chipSlotTrim"] is None, (
        "chipSlot 与 hit 同口径原值精确比较, 含首尾空白不得命中(否则 chip 流光与行命中分叉)"
    )
    assert rep["chipSlotFirstWins"] == "2", "同 source+value 重复映射应取列表序最高者(优先级序)"

    # ---- 5. mixin 语义
    assert rep["zeroCls"] == "" and rep["zeroStyle"] is None and rep["zeroChipCls"] == "", (
        f"空映射下两件套与 chip 绑定必须零属性(零配置零视觉): {rep['zeroCls']}/{rep['zeroStyle']}/{rep['zeroChipCls']}"
    )
    assert rep["defaultMode"] == "single", rep["defaultMode"]
    assert rep["reloadCalls"] == ["/api/config", "/api/config/schema"], rep["reloadCalls"]
    assert rep["reloadNames"] == ["特殊", "待删"], rep["reloadNames"]
    assert rep["memoSame"] is True, "同对象同输入应复用 memo 数组实例"
    assert rep["memoSameContent"] is True, "tags 值序列不变(仅换数组)应命中缓存"
    assert rep["memoChanged"] is True, "tags 值变了必须失效重算"
    assert rep["memoCatChanged"] == ["待删"], rep["memoCatChanged"]
    assert rep["groupMemoSame"] is True, "组行 memo 应对同一成员形态复用"
    assert rep["groupMemoInvalidated"] is True, "成员变了组行 memo 必须失效且转部分命中"
    assert rep["groupStyle"] == {
        "--vmk-fill": "color-mix(in srgb, var(--vmk-slot-2) var(--vmk-tint-w-part), var(--bg))"
    }, f"组行部分命中应走弱化权重: {rep['groupStyle']}"
    assert rep["groupChipCls"] == "vmk-mark vmk-slot-1", rep["groupChipCls"]
    assert rep["groupChipClsTag"] == "vmk-mark vmk-slot-2", rep["groupChipClsTag"]
    # S6 次级面: 剧行(seasons/episodes 聚合)与主表同一 matchGroup/classOf 管线
    assert rep["showHits"] == [{"idx": 0, "name": "特殊", "slot": "2", "partial": False}], rep["showHits"]
    assert rep["showCls"] == "vmk-on", rep["showCls"]
    assert rep["showStyle"] == {
        "--vmk-fill": "color-mix(in srgb, var(--vmk-slot-2) var(--vmk-tint-w), var(--bg))"
    }, rep["showStyle"]
    assert rep["showChipCls"] == "vmk-mark vmk-slot-2", rep["showChipCls"]
    assert rep["showMemoSame"] is True, "剧行聚合 memo 应对同对象同成员复用"
    assert rep["showMemoInvalidated"] is True, "剧集成员标签变更后剧行聚合 memo 必须失效且转部分命中"
    assert rep["showPartialCls"] == "vmk-on vmk-part", rep["showPartialCls"]
    assert rep["showFilteredHits"] == [{
        "idx": 0,
        "name": "特殊",
        "slot": "2",
        "partial": True
    }], (f"剧行搜索/筛选裁剪可见集后仍应按 fullMembers 全集聚合(不跳成满命中): {rep['showFilteredHits']}")
    assert rep["showFilteredCls"] == "vmk-on vmk-part", rep["showFilteredCls"]
    assert rep["rowStyle"] == {
        "--vmk-fill": "color-mix(in srgb, var(--vmk-slot-1) var(--vmk-tint-w), var(--bg))"
    }, rep["rowStyle"]
    assert rep["rowChipCls"] == "vmk-mark vmk-slot-2", rep["rowChipCls"]
    assert rep["rowChipClsCat"] == "vmk-mark vmk-slot-1", rep["rowChipClsCat"]
    assert rep["rowChipClsMiss"] == "", "未命中标签不得挂 vmk-mark"
    assert rep["rowCls"] == "vmk-on", rep["rowCls"]
    assert rep["fallbackNames"] == [p["name"]
                                    for p in presets], (f"缺 web.visual_markers 应回落 schema 预置: {rep['fallbackNames']}")
    assert rep["fallbackPresetEq"] is True, "缺键回落编译结果应与预置同 sig"
    assert rep["fallbackChipCls"] == "vmk-mark vmk-slot-2", "缺键回落预置后 chip 流光应走预置槽位"
    assert rep["sigChangedRecompute"] == [], f"映射 sig 变更后同一行对象必须重算: {rep['sigChangedRecompute']}"
    assert rep["clearedItems"] == 0 and rep["clearedCls"] == "" and rep["clearedChipCls"] == "", (
        "显式 markers: [] 应清空 = 行与 chip 零视觉"
    )
    assert rep["beforeFailNames"] == ["特殊", "待删"] and rep["afterFailNames"] == ["特殊", "待删"], ("拉取失败应保持上次缓存")
    assert rep["afterFailChipCls"] == "vmk-mark vmk-slot-2", "拉取失败后旧缓存 chip 流光槽位应保持"
    assert rep["singleStyle"] == {
        "--vmk-fill": "color-mix(in srgb, var(--vmk-slot-2) var(--vmk-tint-w), var(--bg))"
    }, rep["singleStyle"]
    assert rep["setBand"] == "band" and rep["bandRender"] == "band", "切档应写 state 并返回新档"
    assert rep["bandStored"] == "band" and rep["bandAttr"] == "band", "切档应落 localStorage 单键 + html 属性"
    assert rep["bandStyle"] == {
        "--vmk-fill":
            (
                "linear-gradient(90deg, color-mix(in srgb, var(--vmk-slot-2) var(--vmk-tint-w), var(--bg)) 0px 96px, "
                "color-mix(in srgb, var(--vmk-slot-1) var(--vmk-tint-w), var(--bg)) 96px)"
            )
    }, f"band 档双命中应出分段色带: {rep['bandStyle']}"
    assert rep["bandSingleHitStyle"] == {
        "--vmk-fill": "color-mix(in srgb, var(--vmk-slot-2) var(--vmk-tint-w), var(--bg))"
    }, "band 档单命中应回落单色"
    assert rep["setBad"] == "single" and rep["badRender"] == "single", "非法档应回落 single"
    assert rep["badStored"] == "single" and rep["badAttr"] == "single", rep
    assert rep["prefAfterSet"] == "single", rep["prefAfterSet"]
    assert rep["weirdMode"] == "single", "state 脏值(非 band)一律读作 single"
    assert rep["nullRowCls"] == "" and rep["nullChipCls"] == "", "空行/空 chip 入参不抛且零属性"


def test_vmr_pref_boot_node_battery():
    """node 电池: 呈现偏好 boot 读值(localStorage 单键 -> get/attr, 默认 single)"""
    node = shutil.which("node")
    if not node:
        return
    expect_map = [
        ("__NONE__", "single"),
        ("single", "single"),
        ("band", "band"),
        ("bogus", "single"),
    ]
    for stored, want in expect_map:
        rep = _run_node(node, _NODE_PREF_BOOT_PROBE, _RENDER_JS, stored)
        assert rep["key"] == "autoqb.ui.vmkRender" and rep["modes"] == ["single", "band"], rep
        assert rep["get"] == want, f"存储值 {stored!r}: get() 应为 {want}, 实得 {rep['get']}"
        assert rep["attr"] == want, f"存储值 {stored!r}: html[data-vmk-render] 应为 {want}, 实得 {rep['attr']}"
        assert rep["setCalls"] == 0, "boot 读取仅同步属性, 不得回写 localStorage"


def test_vmr_render_wiring_static():
    """静态接线守阵: mixin/清单装载序/CSS link/模板三件套/刷新点/state/偏好登记/呈现档 select"""
    app_js = open(_APP_JS, encoding="utf-8").read()
    assert app_js.count("app.mixin(window.AQB_VMK_RENDER)") == 1, "app.js 必须恰注入一次 AQB_VMK_RENDER mixin"
    i_vm_mix = app_js.index("app.mixin(window.AQB_VISUAL_MARKERS)")
    i_vr_mix = app_js.index("app.mixin(window.AQB_VMK_RENDER)")
    assert i_vm_mix < i_vr_mix, "渲染引擎 mixin 应排在视觉标识编辑器 mixin 之后(注释口径: 紧跟其后)"

    for ui in _UI_ALL:
        mf = _ui_manifest(ui)
        scripts = mf["scripts"]
        assert "/shared/visual_markers_render.js" in scripts, f"{ui} 清单缺 visual_markers_render.js(渲染引擎不加载)"
        i_vm = scripts.index("/shared/visual_markers.js")
        i_vr = scripts.index("/shared/visual_markers_render.js")
        i_state = scripts.index("/shared/state.js")
        i_app = scripts.index("/shared/app.js")
        assert i_vm < i_vr < i_state < i_app, (
            f"{ui} 装载序错误(须 visual_markers.js < render < state.js < app.js): {i_vm}/{i_vr}/{i_state}/{i_app}"
        )
        shell = open(os.path.join(STATIC_ROOT, ui, "index.html"), encoding="utf-8").read()
        assert shell.count("/shared/visual_markers.css") == 1, f"{ui}/index.html 应恰引用一次 visual_markers.css"
        assert shell.index("/shared/row_lang.css") < shell.index("/shared/visual_markers.css"), (
            f"{ui}/index.html visual_markers.css 须排在 row_lang.css 之后(层序压过行语言基色)"
        )

    groups = open(_GROUPS_TPL, encoding="utf-8").read()
    for needle in ("vmkCls(g)", "vmkStyle(g)"):
        assert needle in groups, f"groups.html 组行缺绑定 {needle}"
    # S6 次级面: 辅种明细成员行(.member-row)同两件套绑定, 与主表同判定单点(无平行实现)
    for needle in ("vmkCls(m)", "vmkStyle(m)"):
        assert needle in groups, f"groups.html 辅种明细成员行缺绑定 {needle}"
    torrents = open(_TORRENTS_TPL, encoding="utf-8").read()
    for needle in ("vmkCls(m)", "vmkStyle(m)"):
        assert needle in torrents, f"torrents.html 种子行缺绑定 {needle}"
    # S6 次级面: shows 视图剧行(s)/集行(e)/集明细成员行(m)/未识别成员行(m)四行面同两件套;
    # 剧行/集行/明细成员行都复用 vmkCls/vmkStyle, 判定/聚合都在 VMR_ENGINE 单点。
    shows = open(_SHOWS_TPL, encoding="utf-8").read()
    for key in ("s", "e"):
        for fn in ("vmkCls", "vmkStyle"):
            assert f"{fn}({key})" in shows, f"shows.html 剧/集行缺绑定 {fn}({key})"
    for fn in ("vmkCls", "vmkStyle"):
        assert shows.count(f"{fn}(m)") >= 2, f"shows.html 集明细/未识别成员行应至少两处绑定 {fn}(m)"
    # 27-01-02 计划: 7 处行级视觉标识 tooltip 全部摘除, 判定/文案入口 tipText/vmkTip 清零
    for p in (_GROUPS_TPL, _TORRENTS_TPL, _SHOWS_TPL):
        assert "data-aq-tip" not in open(p, encoding="utf-8").read(), f"{os.path.basename(p)} 残留视觉标识行浮层绑定"
    # 6 处 chip 流光绑定(组行/种子行/成员行各 tag+category)与 .hr-excl 判让位
    cells_tpl = open(_XTPL_CELLS_TPL, encoding="utf-8").read()
    member_tpl = open(_XTPL_TPL, encoding="utf-8").read()
    assert cells_tpl.count("$root.vmkChipCls(") == 4, "xtpl-cells.html 应有 4 处 chip 流光绑定(组行/种子行各 tag+category)"
    assert member_tpl.count("$root.vmkChipCls(") == 2, "xtpl.html 应有 2 处成员行 chip 流光绑定(tag+category)"
    for needle in ("$root.vmkChipCls('tag', t)", "$root.vmkChipCls('category', g.commonCategory.value)"):
        assert needle in cells_tpl, f"组行 chip 流光绑定传参错误: 缺 {needle}"
    guard = "$root.hrExclClass('{}', m) ? '' : $root.vmkChipCls("
    for face, arg in (("tag", "'tag', t"), ("category", "'category', m.category")):
        needle = guard.format(face) + arg + ")"
        assert cells_tpl.count(needle) + member_tpl.count(needle) == 2, (f"成员/种子行 {face} chip 须恰 2 处经 hrExclClass 判让位")
    # 同判定单点守阵: 判定/聚合函数只在 visual_markers_render.js 单点, 其它实存共享脚本不得复制
    # matchRow/matchGroup 实现(清单只列真实存在的脚本并断言存在, 不留 isfile 静默跳过口)。
    render_js = open(_RENDER_JS, encoding="utf-8").read()
    assert "tipText(" not in render_js and "vmkTip" not in render_js, "visual_markers_render.js 残留视觉标识 tooltip 逻辑"
    assert "chipSlot(compiled, source, value)" in render_js and "vmkChipCls(source, value)" in render_js, (
        "visual_markers_render.js 缺 chip 流光判定单点"
    )
    assert "membersOf(x)" in render_js and "matchGroup(comp, ms)" in render_js, "VMR_ENGINE 缺 S6 聚合成员单点"
    assert "if (Array.isArray(x.fullMembers)) return x.fullMembers;" in render_js, (
        "VMR_ENGINE.membersOf 缺剧行 fullMembers 全集优先分支(过滤前聚合口径)"
    )
    shows_js = open(os.path.join(_SHARED, "shows.js"), encoding="utf-8").read()
    assert "const fullMembers = [];" in shows_js and "out.push({ ...s, seasons, fullMembers" in shows_js, (
        "shows.js decoratedShows 缺 fullMembers(过滤前成员全集, 防搜索/筛选跳变)挂载"
    )
    for name in ("app.js", "decorate.js", "filters.js", "shows.js", "visual_markers.js", "visual_markers_menu.js"):
        p = os.path.join(_SHARED, name)
        assert os.path.isfile(p), f"同判定单点扫描清单列了不存在脚本: {name}"
        src = open(p, encoding="utf-8").read()
        for pat in ("function matchRow(", "function matchGroup(", "matchRow(comp", "matchGroup(comp"):
            assert pat not in src, (f"{name} 不得平行实现 {pat.strip()} 判定(判定单点 = VMR_ENGINE in visual_markers_render.js)")

    for p, label in (
        (_AUTH_JS, "auth.js 登录成功"), (_LIFECYCLE_JS, "lifecycle.js 本机免鉴权入页"), (_CFG_EDITOR_JS, "config_editor.js 保存成功")
    ):
        assert "this.vmkMapReload();" in open(p, encoding="utf-8").read(), f"{label} 缺 vmkMapReload 刷新点"

    state = open(_STATE_JS, encoding="utf-8").read()
    assert "vmkMap:" in state and "vmkRender:" in state, "state.js 缺 vmkMap / vmkRender 字段"
    assert "AQB_VMK_RENDER_PREF.get()" in state, "state.js vmkRender 初值须取 AQB_VMK_RENDER_PREF.get()"

    prefs = open(_UI_PREFS_JS, encoding="utf-8").read()
    assert '"autoqb.ui.vmkRender"' in prefs, "ui_prefs.js PREF_KEYS 未登记 autoqb.ui.vmkRender"
    assert 'KEY = "autoqb.ui.vmkRender"' in open(_RENDER_JS, encoding="utf-8").read(), "偏好键名应与登记单点一致"

    vm_tpl = open(_VM_TPL, encoding="utf-8").read()
    assert "$root.vmkRenderMode()" in vm_tpl and "$root.vmkSetRenderMode($event.target.value)" in vm_tpl, (
        "visual-markers.html 缺多标识呈现档 select 接线(可选档入口)"
    )
    assert 'value="single"' in vm_tpl and 'value="band"' in vm_tpl, "呈现档 select 缺 single/band 两个选项"


def test_vmr_css_layer_and_token_static():
    """静态守阵: 层序规则形态/零色值 + 四皮肤逐主题 8 个 --vmk-* 令牌名集相等 + S4 色号原值表"""
    css = open(_VMK_CSS, encoding="utf-8").read()
    code = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    # 层序关键形态
    for needle in (
        ".rl-scope .group-row.vmk-on",
        ".rl-scope .member-row.vmk-on",
        "> :first-child",
        "background: var(--vmk-fill, var(--bg))",
        'html[data-rowlang="flat"]',
        'html[data-rowlang="wave"]',
        ".rl-zebra",
        'html[data-theme="frost"]',
        'html[data-theme="golden"]',
        ":not(.selected)",
        ":not(.partial)",
        ":not(.expanded)",
        ":not(.search-hit)",
        "var(--rl-hover-overlay)",
        "var(--rl-sel-overlay)",
        "linear-gradient(90deg, var(--accent-soft), transparent 220px), var(--vmk-fill, var(--bg))",
    ):
        assert needle in code, f"visual_markers.css 缺层序规则形态「{needle}」"
    assert ":not(:hover)" not in code, "D16: visual_markers.css 不得再用 :not(:hover) 撤回标识底色"
    assert code.count(".vmk-on:not(") == 1 and ":hover > :first-child" in code, (
        "D16: 仅允许 flat hover 首格为对齐 row_lang.css 特异性排除其它状态层, 不得用 :not 撤回 --vmk-fill"
    )
    # chip 流光形态(27-01-02 计划): 槽位色源 / ::after 扫光 / ::before 留给 flux HR 竖线 /
    # .f-on 本体底线 / .hr-excl 无流光 / reduced-motion 降级
    for needle in (
        ".rl-scope .tag-chip.vmk-slot-1, .rl-scope .cat-chip.vmk-slot-1 { --vmk-chip-c: var(--vmk-slot-1); }",
        ".rl-scope .tag-chip.vmk-mark,",
        "@keyframes vmk-chip-sweep",
        "animation: vmk-chip-sweep 3.6s ease-in-out infinite;",
        ".rl-scope .tag-chip.vmk-mark::after,",
        ".rl-scope .tag-chip.vmk-mark.hr-excl::after,",
        ".rl-scope .torrent-row .tag-chip.vmk-mark.f-on:not(.hr-pending):not(.hr-done):not(.hr-excl),",
        "box-shadow: inset 0 -2px 0 currentColor,",
        ".rl-scope .tag-chip.vmk-mark.f-on.hr-pending,",
        "background-image: linear-gradient(currentColor, currentColor);",
        "background-size: 100% 2px;",
        "@media (prefers-reduced-motion: reduce)",
    ):
        assert needle in code, f"visual_markers.css 缺 chip 流光规则形态「{needle}」"
    assert 'data-fx-preset="off"' not in code, "不引入未注册的 fx-off 预设(AQB_FX.audit 会报 unknownPreset)"
    # 零字面色值(色源只走皮肤令牌)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", code), "visual_markers.css 不得写字面 hex 色值(色源 = 皮肤令牌)"
    assert not re.search(r"\b(?:rgba?|hsla?)\(", code), "visual_markers.css 不得写字面 rgb()/hsl() 色值"
    assert code.count("{") == code.count("}"), "visual_markers.css 花括号未配平"
    assert code.count("{") >= 6, f"层序规则条数过少(疑似整段丢失): {code.count('{')}"

    # 每文件 8 个令牌恰一次、名集四皮肤/五主题相等; 槽位 = 逐主题色号原值表(S4/D11 定稿:
    # 显式 hex 原值, 六枚互异; prism 五主题原值表两两不同, 亮主题权重调档 14-16%); 权重百分比结构
    seen_sets = {}
    prism_slot_sigs = {}
    for path in _TOKEN_FILES:
        rel = os.path.relpath(path, STATIC_ROOT).replace(os.sep, "/")
        txt = open(path, encoding="utf-8").read()
        decls = re.findall(r"(--vmk-[a-z0-9-]+)\s*:\s*([^;]+);", txt)
        names = [n for n, _ in decls]
        assert len(names) == len(set(names)), f"{rel} 令牌有重复声明: {names}"
        assert set(names) == set(
            _SLOT_NAMES
        ), f"{rel} --vmk-* 令牌名集不对: 缺 {sorted(set(_SLOT_NAMES) - set(names))}, 多 {sorted(set(names) - set(_SLOT_NAMES))}"
        seen_sets[rel] = set(names)
        vals = dict(decls)
        slots = []
        for i in range(1, 7):
            v = vals[f"--vmk-slot-{i}"].strip()
            assert re.fullmatch(r"#[0-9a-fA-F]{6}", v), (f"{rel} --vmk-slot-{i} 应为逐主题色号原值表(6 位 hex 原值): {v}")
            slots.append(v.lower())
        assert len(set(slots)) == 6, f"{rel} 六枚色号原值应互异: {slots}"
        if rel.startswith("prism/css/themes/"):
            prism_slot_sigs[rel] = tuple(slots)
        w = vals["--vmk-tint-w"].strip()
        wp = vals["--vmk-tint-w-part"].strip()
        for label, raw in (("--vmk-tint-w", w), ("--vmk-tint-w-part", wp)):
            assert re.fullmatch(r"\d+(?:\.\d+)?%", raw), f"{rel} {label} 应为百分比: {raw}"
        full = float(w.rstrip("%"))
        part = float(wp.rstrip("%"))
        assert 0 < part < full <= 100, f"{rel} 权重结构应满足 0 < part < full <= 100: {w} / {wp}"
        if rel in ("prism/css/themes/frost.css", "prism/css/themes/golden.css"):
            assert 14 <= full <= 16, f"{rel} 亮主题 tint 权重应在 D11 调档区间 14-16%: {w}"
    assert len(set(prism_slot_sigs.values())) == len(prism_slot_sigs), (f"prism 五主题色号原值表应逐主题取值两两不同: {prism_slot_sigs}")
    ref = next(iter(seen_sets.values()))
    for rel, s in seen_sets.items():
        assert s == ref, f"{rel} 的 --vmk-* 令牌名集与其它皮肤不等(四皮肤同标门禁)"
