"""test_visual_markers_menu 测试计划: 行右键「标识」子菜单守阵(计划 26-12-16-0230 S3, 步骤 id: quickmark)

## 背景
S3 = 行右键「标识」子菜单(按映射序列出 web.visual_markers 里的 tag 源 + category 源标识; 点击对当前
菜单作用域切换: tag 全员已带 -> remove_tags, 否则先 POST /api/tags 再 add_tags; category 目标闭包
全员同分类 -> 直接 set_category 清除分类(category:""), 否则先 POST /api/categories 再 set_category
设为该分类; 审计/统计/回执复用既有 add_tags/remove_tags/set_category 口径) + 挂 ctx_menu 注册表
(kind:"submenu", subName: CTX_MARK_SUB, multi/member/group 三支与「标签/分类…」同支集; 布局/显隐照走
web.ctx_menu 与定制面板, 不新造平行机制)。元信息弹窗的完整 tag/分类编辑能力保留不动(dialogs.js 不改)。

本文件守阵两层:
  1. node 电池真跑(shared/visual_markers_render.js + shared/visual_markers_menu.js): 子项含 tag+category
     两类源(映射序/ID/label/icon/act 参数); 空映射给空态灰项并可跳设置卡; tag 与 category 切换方向
     (加/清除/混合多选/全员同值/单组 keys 口径); category 仅加方向 POST /api/categories; 入参/源 trim
     与非法 no-op; 在途重复点(创建 POST await 窗口亦挡) = no-op 只投一次; _auditScope/_newCmdStats/
     _postWaitCmd/菜单收起接线。
    3. D18/D19: 色样 vmkFill 与行底色同管线(vmkFillExpr), 状态三态 all/partial/none 打开现算 +
     命令回执 ctxMarkRefresh 递增刷新, 在途 ctxMarkBusy 模板灰态。
    4. D20: 子项图标消费编译条目 icon(6 预置专属 symbol, 未配按槽位回落, 逐项可区分)。

## 测试计划(每个测试函数一条)

- test_vmm_menu_node_battery: node 电池真跑「标识」子菜单数据面与切换动作(子项含 tag/category 两类源/空态跳设置/tag 加摘方向/category 加清除方向/多选与单组/在途重复点 no-op/入参守卫/D18 色样同管线/D19 三态与回执刷新/D20 预置与槽位图标)
- test_vmm_menu_wiring_static: 静态接线守阵(注册表三支 quickmark 父项与 REG 导出/ctxRenderLayer 动态分派/app.js mixin/四皮肤装载序/state 键/动作与端点接线/D20 图标消费接线)
"""
import json
import os
import shutil
import subprocess

from webui_helpers import STATIC_ROOT, _UI_ALL, _ui_manifest

_SHARED = os.path.join(STATIC_ROOT, "shared")
_RENDER_JS = os.path.join(_SHARED, "visual_markers_render.js")
_MENU_JS = os.path.join(_SHARED, "visual_markers_menu.js")
_CTX_JS = os.path.join(_SHARED, "ctx_menu.js")
_CTX_TPL = os.path.join(_SHARED, "tpl", "ctx-menus.html")
_STATE_JS = os.path.join(_SHARED, "state.js")
_APP_JS = os.path.join(_SHARED, "app.js")

_NODE_MENU_PROBE = r"""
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
eval(fs.readFileSync(process.argv[1], "utf8"));   // visual_markers_render.js(引擎 + 偏好)
eval(fs.readFileSync(process.argv[2], "utf8"));   // visual_markers_menu.js(子菜单数据面 + 切换动作)
const E = window.AQB_VMK_ENGINE;
const RM = window.AQB_VMK_RENDER.methods;
const MM = window.AQB_VMK_MENU.methods;
const constants = JSON.parse(process.argv[3]);
const MK = [
  { source: "tag", value: "在追", name: "在追", color: "3" },
  { source: "category", value: "Movies", name: "待删", color: "1" },
  { source: "tag", value: "HHan", name: "特殊", color: "2" },
];

function mkVm(markers, scope, rows) {
  const rec = { api: [], post: [], postOpts: [], audit: [], toast: [], stats: [], openSettings: 0, hubGo: [], patch: 0, postMark: 0 };
  const mm = new Map();
  for (const [h, role] of Object.entries(rows || {})) {
    const tags = Array.isArray(role) ? role.slice() : ((role && Array.isArray(role.tags)) ? role.tags.slice() : []);
    const category = Array.isArray(role) ? "" : String((role && role.category) || "");
    mm.set(h, { hash: h, tags: tags, category: category });
  }
  const vm = {
    rec,
    flags: {},
    menu: { visible: true },
    ctxMarkBusy: false,
    ctxMarkRefresh: 0,
    __defer: null,
    __postResult: true,
    vmkMap: E.compile(markers),
    _ctxScope() { return scope; },
    memberByHash: mm,
    api(url, opts) {
      const body = opts && opts.body ? JSON.parse(opts.body) : null;
      rec.api.push({ url, body });
      return vm.__defer ? vm.__defer.promise : Promise.resolve({ ok: true });
    },
    _postWaitCmd(obj, key, url, body, o) {
      rec.post.push({ obj: obj === vm, key, url, body });
      rec.postOpts.push(o || {});
      obj[key] = true;
      return Promise.resolve(vm.__postResult).then((ok) => { obj[key] = false; if (o && o.onPost) o.onPost(); return ok; });
    },
    _auditScope(name, payload) { rec.audit.push({ name, payload }); },
    toast(msg, kind, ttl, opts) { rec.toast.push({ msg, kind, ttl, opts }); },
    _newCmdStats(action) { rec.stats.push(action); return {}; },
    _markCmdPatch() { rec.patch++; },
    _markCmdPost() { rec.postMark++; },
    openSettings() { rec.openSettings++; return Promise.resolve(); },
    hubGo(v) { rec.hubGo.push(v); },
  };
  vm.vmkCompiled = RM.vmkCompiled.bind(vm);   // 真实渲染引擎读侧单点(vmkMap -> 编译映射)
  vm.vmkFillExpr = RM.vmkFillExpr.bind(vm);   // D18 色样表达式同源单点
  for (const k of Object.keys(MM)) vm[k] = MM[k].bind(vm);   // 仿 Vue mixin 合并到实例
  return vm;
}
const out = {};
(async () => {
  // 1. 子项: 列出 tag + category 两类源(映射序), label=name, id=vmk-tag:/vmk-cat:, act 透传(source, value)
  {
    const vm = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    const items = MM.ctxMarkMenuItems.call(vm);
    out.itemIds = items.map((i) => i.id);
    out.itemLabels = items.map((i) => i.label);
    out.itemKinds = items.map((i) => i.kind);
    out.itemGated = items.map((i) => i.gated);
    out.itemNoKey = items.every((i) => !("key" in i));
    out.itemIcons = items.map((i) => i.icon && i.icon.use);
    out.itemFills = items.map((i) => i.vmkFill);
    out.itemStates = items.map((i) => i.markState);
    const vmTag = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    out.itemActTagRet = await items[0].act(vmTag);
    out.itemActTagPost = vmTag.rec.post[0] && vmTag.rec.post[0].body;
    const vmCat = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    out.itemActCatRet = await items[1].act(vmCat);
    out.itemActCatApi = vmCat.rec.api.slice();
    out.itemActCatPost = vmCat.rec.post[0] && vmCat.rec.post[0].body;
  }
  // 2. 空映射(无任何条目) -> 一条空态灰项, 点击跳设置 WebUI 卡; 仅 category 源不算空映射
  {
    const vm = mkVm([], { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    const items = MM.ctxMarkMenuItems.call(vm);
    out.emptyN = items.length;
    out.emptyLabel = items[0] && items[0].label;
    out.emptyGated = items[0] && items[0].gated;
    out.emptyCls = items[0] && items[0].cls;
    out.emptyId = items[0] && items[0].id;
    await items[0].act(vm);
    await Promise.resolve();
    out.emptyOpenSettings = vm.rec.openSettings;
    out.emptyHubGo = vm.rec.hubGo.slice();
    out.emptyMenuHidden = vm.menu.visible === false;
    const vmCatOnly = mkVm([{ source: "category", value: "Movies", name: "待删", color: "1" }], { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    const cItems = MM.ctxMarkMenuItems.call(vmCatOnly);
    out.catOnlyIds = cItems.map((i) => i.id);
    out.catOnlyLabels = cItems.map((i) => i.label);
    out.catOnlyGated = cItems.map((i) => i.gated);
  }
  // 3. tag 加方向: 未带 -> add_tags; 先 POST /api/tags 建定义, 再 POST bulk; 记审计/统计/回执; 收菜单
  {
    const vm = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    out.addRet = await vm.ctxMarkToggle("tag", "在追");
    out.addApi = vm.rec.api.slice();
    out.addPost = vm.rec.post.map((p) => ({ obj: p.obj, key: p.key, url: p.url, body: p.body }));
    out.addPostOpts = vm.rec.postOpts.map((o) => ({ okMsg: o.okMsg, cmdFail: o.cmdFail }));
    out.addAudit = vm.rec.audit.map((a) => a.name);
    out.addStats = vm.rec.stats.slice();
    out.addPatch = vm.rec.patch;
    out.addPostMark = vm.rec.postMark;
    out.addBusyAfter = vm.ctxMarkBusy;
    out.addMenuHidden = vm.menu.visible === false;
  }
  // 4. tag 摘方向: 全员已带 -> remove_tags(且不建标签定义 POST)
  {
    const vm = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: ["HHan", "x"] });
    out.remRet = await vm.ctxMarkToggle("tag", "HHan");
    out.remApi = vm.rec.api.length;
    out.remBody = vm.rec.post[0] && vm.rec.post[0].body;
    out.remAudit = vm.rec.audit.map((a) => a.name);
  }
  // 5. tag 多选批量: 混合态(一个带一个不带) -> add_tags 两个 hash; 全员已带 -> remove_tags 两个 hash
  {
    const scope = { keys: [], hashes: ["h1", "h2"], closure: new Set(["h1", "h2"]) };
    const vmMix = mkVm(MK, scope, { h1: ["HHan"], h2: [] });
    await vmMix.ctxMarkToggle("tag", "HHan");
    out.mixBody = vmMix.rec.post[0] && vmMix.rec.post[0].body;
    const vmAll = mkVm(MK, scope, { h1: ["HHan"], h2: ["HHan"] });
    await vmAll.ctxMarkToggle("tag", "HHan");
    out.allBody = vmAll.rec.post[0] && vmAll.rec.post[0].body;
  }
  // 6. tag 单组: 作用域 keys 口径(hashes 空, closure = 成员 hash); 全员已带 -> remove_tags keys
  {
    const vm = mkVm(MK, { keys: ["G%201"], hashes: [], closure: new Set(["h1", "h2"]) }, { h1: ["在追"], h2: ["在追"] });
    await vm.ctxMarkToggle("tag", "在追");
    out.groupBody = vm.rec.post[0] && vm.rec.post[0].body;
  }
  // 7. tag 在途重复点 no-op: 创建 POST await 窗口内第二次调用被 busy 闸挡住; 收口后可再发
  {
    let resolveDefer = null;
    const defer = { promise: new Promise((r) => { resolveDefer = r; }) };
    const vm = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    vm.__defer = defer;
    const p1 = vm.ctxMarkToggle("tag", "在追");
    out.dupBusyDuring = vm.ctxMarkBusy === true;
    const r2 = await vm.ctxMarkToggle("tag", "在追");
    out.dupSecondRet = r2;
    out.dupApiDuring = vm.rec.api.length;
    out.dupPostDuring = vm.rec.post.length;
    resolveDefer({ ok: true });
    out.dupFirstRet = await p1;
    out.dupBusyAfter = vm.ctxMarkBusy;
    vm.__defer = null;
    out.dupRetryRet = await vm.ctxMarkToggle("tag", "在追");
    out.dupApiTotal = vm.rec.api.length;
    out.dupPostTotal = vm.rec.post.length;
  }
  // 8. 入参: 空/空白/非法 source no-op; 两侧空白 trim; 无目标(keys/hashes 全空) no-op
  {
    const vm = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    out.invEmpty = await vm.ctxMarkToggle("tag", "   ");
    out.invSrc = await vm.ctxMarkToggle("bogus", "在追");
    out.invCatEmpty = await vm.ctxMarkToggle("category", "   ");
    out.invNullApi = vm.rec.api.length + vm.rec.post.length;
    out.trimRet = await vm.ctxMarkToggle("tag", "  在追  ");
    out.trimTag = vm.rec.post[0] && vm.rec.post[0].body.tags[0];
    const vmCatTrim = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    out.trimCatRet = await vmCatTrim.ctxMarkToggle("category", "  Movies  ");
    out.trimCatApi = vmCatTrim.rec.api.slice();
    out.trimCatPost = vmCatTrim.rec.post[0] && vmCatTrim.rec.post[0].body;
    const vm0 = mkVm(MK, { keys: [], hashes: [], closure: new Set() }, {});
    out.noTarget = await vm0.ctxMarkToggle("tag", "在追");
    out.noTargetCalls = vm0.rec.api.length + vm0.rec.post.length;
  }
  // 9. tag 创建 POST 失败(非 auth): warn toast 对齐 metaAddNewTags 且不阻断打标; busy 归位可再发
  {
    let rejectDefer = null;
    const defer = { promise: new Promise((r, j) => { rejectDefer = j; }) };
    const vm = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    vm.__defer = defer;
    const p = vm.ctxMarkToggle("tag", "在追");
    rejectDefer(new Error("tags create 500"));
    out.rejRet = await p;
    out.rejBusyAfter = vm.ctxMarkBusy;
    out.rejToast = vm.rec.toast.slice();
    out.rejPostN = vm.rec.post.length;
    vm.__defer = null;
    out.rejRetryRet = await vm.ctxMarkToggle("tag", "在追");
    out.rejRetryPostN = vm.rec.post.length;
  }
  // 10. _postWaitCmd 返回 false(回执失败): busy 归 false 且可再次发起
  {
    const vm = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    vm.__postResult = false;
    out.postFailRet = await vm.ctxMarkToggle("tag", "在追");
    out.postFailBusyAfter = vm.ctxMarkBusy;
    out.postFailPostN = vm.rec.post.length;
    vm.__postResult = true;
    out.postFailRetryRet = await vm.ctxMarkToggle("tag", "在追");
    out.postFailRetryPostN = vm.rec.post.length;
  }
  // 11. tag 组作用域 closure 部分命中 -> add_tags + keys 口径; 多选 keys+hashes 同非空 body 形状
  {
    const vmPart = mkVm(MK, { keys: ["G%201"], hashes: [], closure: new Set(["h1", "h2"]) }, { h1: ["在追"], h2: [] });
    await vmPart.ctxMarkToggle("tag", "在追");
    out.groupPartBody = vmPart.rec.post[0] && vmPart.rec.post[0].body;
    out.groupPartApiN = vmPart.rec.api.length;
    const vmBoth = mkVm(MK, { keys: ["G%201"], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    await vmBoth.ctxMarkToggle("tag", "在追");
    out.multiBothBody = vmBoth.rec.post[0] && vmBoth.rec.post[0].body;
  }
  // 12. category 加方向: 非全员同分类 -> 先 POST /api/categories 再 set_category 设值; 审计/统计/回执对齐
  {
    const vm = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    out.catAddRet = await vm.ctxMarkToggle("category", "Movies");
    out.catAddApi = vm.rec.api.slice();
    out.catAddPost = vm.rec.post.map((p) => ({ obj: p.obj, key: p.key, url: p.url, body: p.body }));
    out.catAddPostOpts = vm.rec.postOpts.map((o) => ({ okMsg: o.okMsg, cmdFail: o.cmdFail }));
    out.catAddAudit = vm.rec.audit.map((a) => a.name);
    out.catAddStats = vm.rec.stats.slice();
    out.catAddPatch = vm.rec.patch;
    out.catAddPostMark = vm.rec.postMark;
    out.catAddBusyAfter = vm.ctxMarkBusy;
    out.catAddMenuHidden = vm.menu.visible === false;
  }
  // 13. category 清除方向: 目标闭包全员同分类 -> 直接 set_category category:""; 不 POST /api/categories
  {
    const vm = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "Movies" } });
    out.catRemRet = await vm.ctxMarkToggle("category", "Movies");
    out.catRemApi = vm.rec.api.length;
    out.catRemPost = vm.rec.post[0] && vm.rec.post[0].body;
    out.catRemPostOpts = vm.rec.postOpts.map((o) => ({ okMsg: o.okMsg, cmdFail: o.cmdFail }));
    out.catRemAudit = vm.rec.audit.map((a) => a.name);
    out.catRemStats = vm.rec.stats.slice();
    out.catRemPatch = vm.rec.patch;
    out.catRemPostMark = vm.rec.postMark;
  }
  // 14. category 多选批量: 混合态(一个 Movies 一个空) -> set Movies 两个 hash + POST; 全员 Movies -> clear '' 两个 hash 不 POST
  {
    const scope = { keys: [], hashes: ["h1", "h2"], closure: new Set(["h1", "h2"]) };
    const vmMix = mkVm(MK, scope, { h1: { tags: [], category: "Movies" }, h2: { tags: [], category: "" } });
    await vmMix.ctxMarkToggle("category", "Movies");
    out.catMixBody = vmMix.rec.post[0] && vmMix.rec.post[0].body;
    out.catMixApiN = vmMix.rec.api.length;
    const vmAll = mkVm(MK, scope, { h1: { tags: [], category: "Movies" }, h2: { tags: [], category: "Movies" } });
    await vmAll.ctxMarkToggle("category", "Movies");
    out.catAllBody = vmAll.rec.post[0] && vmAll.rec.post[0].body;
    out.catAllApiN = vmAll.rec.api.length;
  }
  // 15. category 单组: keys 口径; 部分同分类 -> set Movies + POST; 全员同分类 -> clear '' 不 POST
  {
    const scope = { keys: ["G%201"], hashes: [], closure: new Set(["h1", "h2"]) };
    const vmPart = mkVm(MK, scope, { h1: { tags: [], category: "Movies" }, h2: { tags: [], category: "" } });
    await vmPart.ctxMarkToggle("category", "Movies");
    out.catGroupPartBody = vmPart.rec.post[0] && vmPart.rec.post[0].body;
    out.catGroupPartApiN = vmPart.rec.api.length;
    const vmAll = mkVm(MK, scope, { h1: { tags: [], category: "Movies" }, h2: { tags: [], category: "Movies" } });
    await vmAll.ctxMarkToggle("category", "Movies");
    out.catGroupAllBody = vmAll.rec.post[0] && vmAll.rec.post[0].body;
    out.catGroupAllApiN = vmAll.rec.api.length;
  }
  // 16. category 创建 POST 失败(非 auth): warn toast 对齐 metaSetCategory 且不阻断设置; busy 归位可再发
  {
    let rejectDefer = null;
    const defer = { promise: new Promise((r, j) => { rejectDefer = j; }) };
    const vm = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    vm.__defer = defer;
    const p = vm.ctxMarkToggle("category", "Movies");
    rejectDefer(new Error("categories create 500"));
    out.catRejRet = await p;
    out.catRejBusyAfter = vm.ctxMarkBusy;
    out.catRejToast = vm.rec.toast.slice();
    out.catRejPostN = vm.rec.post.length;
    vm.__defer = null;
    out.catRejRetryRet = await vm.ctxMarkToggle("category", "Movies");
    out.catRejRetryPostN = vm.rec.post.length;
  }
  // 17. category 在途重复点 no-op: POST /api/categories await 窗口内第二次调用被 busy 闸挡住; 收口后可再发
  {
    let resolveDefer = null;
    const defer = { promise: new Promise((r) => { resolveDefer = r; }) };
    const vm = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    vm.__defer = defer;
    const p1 = vm.ctxMarkToggle("category", "Movies");
    out.catDupBusyDuring = vm.ctxMarkBusy === true;
    const r2 = await vm.ctxMarkToggle("category", "Movies");
    out.catDupSecondRet = r2;
    out.catDupApiDuring = vm.rec.api.length;
    out.catDupPostDuring = vm.rec.post.length;
    resolveDefer({ ok: true });
    out.catDupFirstRet = await p1;
    out.catDupBusyAfter = vm.ctxMarkBusy;
    vm.__defer = null;
    out.catDupRetryRet = await vm.ctxMarkToggle("category", "Movies");
    out.catDupApiTotal = vm.rec.api.length;
    out.catDupPostTotal = vm.rec.post.length;
  }
  // 18. category 回执失败: busy 归零且可再发
  {
    const vm = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    vm.__postResult = false;
    out.catPostFailRet = await vm.ctxMarkToggle("category", "Movies");
    out.catPostFailBusyAfter = vm.ctxMarkBusy;
    out.catPostFailPostN = vm.rec.post.length;
    vm.__postResult = true;
    out.catPostFailRetryRet = await vm.ctxMarkToggle("category", "Movies");
    out.catPostFailRetryPostN = vm.rec.post.length;
  }
  // 19. D18/D19 色样同管线 + 状态三态 + 回执刷新: 未带=none / 部分=partial / 全员=all
  {
    const scope = { keys: [], hashes: ["h1", "h2"], closure: new Set(["h1", "h2"]) };
    const noneVm = mkVm(MK, scope, { h1: { tags: [], category: "" }, h2: { tags: [], category: "" } });
    out.stateNone = MM.ctxMarkMenuItems.call(noneVm).map((i) => i.markState);
    const partVm = mkVm(MK, scope, { h1: { tags: ["在追"], category: "" }, h2: { tags: [], category: "" } });
    out.statePartial = MM.ctxMarkMenuItems.call(partVm).map((i) => i.markState);
    const allVm = mkVm(MK, scope, { h1: { tags: ["在追", "HHan"], category: "Movies" }, h2: { tags: ["在追", "HHan"], category: "Movies" } });
    out.stateAll = MM.ctxMarkMenuItems.call(allVm).map((i) => i.markState);
    out.stateFills = MM.ctxMarkMenuItems.call(allVm).map((i) => i.vmkFill);
    out.fillExprAll = RM.vmkFillExpr.call(allVm, "1") === out.stateFills[1]
      && RM.vmkFillExpr.call(allVm, "2") === out.stateFills[2]
      && RM.vmkFillExpr.call(allVm, "3") === out.stateFills[0];
    const before = allVm.ctxMarkRefresh;
    await allVm.ctxMarkToggle("tag", "在追");
    out.refreshBumped = allVm.ctxMarkRefresh === before + 1;
  }
  // 19b. D19 边界: 空 closure -> none; memberByHash 缺 hash 跳过, 不误判 partial/all
  {
    const emptyVm = mkVm(MK, { keys: [], hashes: [], closure: new Set() }, { h1: { tags: ["在追"], category: "" } });
    out.stateEmptyClosure = MM.ctxMarkMenuItems.call(emptyVm).map((i) => i.markState);
    const missingVm = mkVm(MK, { keys: [], hashes: ["h1", "h2"], closure: new Set(["h1", "h2"]) }, { h1: { tags: ["在追"], category: "" } });
    out.stateMissingMember = MM.ctxMarkMenuItems.call(missingVm).map((i) => i.markState);
    const missingOnlyVm = mkVm(MK, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, {});
    out.stateMissingOnly = MM.ctxMarkMenuItems.call(missingOnlyVm).map((i) => i.markState);
  }
  // 20. D20: 6 预置专属图标 + 未配 icon 的自定义项按色号槽位自动回落(逐项可区分)
  {
    const pVm = mkVm(constants.visual_marker_presets, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    out.d20PresetIcons = MM.ctxMarkMenuItems.call(pVm).map((i) => i.icon.use);
    const custom = ["1", "2", "3", "4", "5", "6"].map((c, idx) => ({
      source: idx % 2 ? "category" : "tag", value: "v" + c, name: "n" + c, color: c,
    }));
    const cVm = mkVm(custom, { keys: [], hashes: ["h1"], closure: new Set(["h1"]) }, { h1: { tags: [], category: "" } });
    out.d20SlotIcons = MM.ctxMarkMenuItems.call(cVm).map((i) => i.icon.use);
  }
  console.log(JSON.stringify(out));
})();
"""


def _run_node(node, script, *args):
    proc = subprocess.run(
        [node, "-e", script, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"node 电池跑挂: {proc.stderr.strip()}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_vmm_menu_node_battery():
    """node 电池真跑「标识」子菜单数据面 + 切换动作(tag/category 两类源/方向/多选/单组/重复点 no-op/空态)"""
    node = shutil.which("node")
    if not node:
        return
    from auto_qb.config import schema
    constants = schema.schema_payload()["constants"]
    r = _run_node(node, _NODE_MENU_PROBE, _RENDER_JS, _MENU_JS, json.dumps(constants, ensure_ascii=False))

    # 1. 子项含 tag+category 两类源, 映射序, id 前缀按源区分, act 透传 (source, value)
    assert r["itemIds"] == ["vmk-tag:在追", "vmk-cat:Movies",
                            "vmk-tag:HHan"], (f"子项应按映射序列出 tag/category 两类源: {r['itemIds']}")
    assert r["itemLabels"] == ["在追", "待删", "特殊"], f"子项 label 应为映射 name: {r['itemLabels']}"
    assert r["itemKinds"] == ["item", "item", "item"] and r["itemGated"] == [False, False, False], r
    assert r["itemIcons"] == [
        "#" + constants["visual_marker_slot_icons"][2],
        "#" + constants["visual_marker_slot_icons"][0],
        "#" + constants["visual_marker_slot_icons"][1],
    ], f"未配 icon 的旧条目应按槽位分配内置图标: {r['itemIcons']}"
    assert r["itemNoKey"] is True, "动态子项不得带 key 字段"
    assert r["itemActTagRet"] is True and r["itemActTagPost"] == {
        "action": "add_tags",
        "keys": [],
        "hashes": ["h1"],
        "tags": ["在追"]
    }, f"tag 子项 act 应调 ctxMarkToggle('tag', value): {r['itemActTagPost']}"
    assert r["itemActCatRet"] is True and r["itemActCatApi"] == [
        {
            "url": "/api/categories",
            "body": {
                "name": "Movies"
            }
        }
    ] and r["itemActCatPost"] == {
        "action": "set_category",
        "keys": [],
        "hashes": ["h1"],
        "category": "Movies"
    }, f"category 子项 act 应调 ctxMarkToggle('category', value): {r['itemActCatApi']} / {r['itemActCatPost']}"

    # 2. 空映射(无任何条目) -> 空态灰项跳设置; 仅 category 源不算空映射
    assert r["emptyN"] == 1 and r["emptyId"] == "vmk-empty", f"空映射应给唯一空态项: {r}"
    assert "未配置标识" in r["emptyLabel"] and r["emptyGated"] is False and r["emptyCls"] == "muted", (
        f"空态项应灰态可点(cls=muted, gated=false, 否则 ctxRun 短路跳设置永不可达): {r}"
    )
    assert r["emptyOpenSettings"] == 1 and r["emptyHubGo"] == [
        "webui"
    ] and r["emptyMenuHidden"] is True, (f"空态项点击应跳设置 WebUI 卡并收菜单: {r}")
    assert r["catOnlyIds"] == ["vmk-cat:Movies"] and r["catOnlyLabels"] == ["待删"] and r["catOnlyGated"] == [
        False
    ], f"仅 category 源应列出该条目而非空态: {r['catOnlyIds']}/{r['catOnlyLabels']}"

    # 3. tag 加方向: 先 POST /api/tags 建定义, 再 POST /api/torrents/bulk add_tags
    assert r["addRet"] is True and r["addBusyAfter"] is False and r["addMenuHidden"] is True, r
    assert r["addApi"] == [{"url": "/api/tags", "body": {"tags": ["在追"]}}], f"加方向必须先建标签定义: {r['addApi']}"
    assert r["addPost"] == [
        {
            "obj": True,
            "key": "ctxMarkBusy",
            "url": "/api/torrents/bulk",
            "body": {
                "action": "add_tags",
                "keys": [],
                "hashes": ["h1"],
                "tags": ["在追"]
            },
        }
    ], f"加方向 bulk 载荷形状漂移: {r['addPost']}"
    assert r["addPostOpts"] == [{"okMsg": "已执行: 添加标签「在追」", "cmdFail": "添加标签「在追」失败"}], r["addPostOpts"]
    assert r["addAudit"] == ["ctxmark:add_tags"] and r["addStats"] == ["add_tags"], (r["addAudit"], r["addStats"])
    assert r["addPatch"] == 1 and r["addPostMark"] == 1, "标记/回执统计未走 _markCmdPatch/_markCmdPost"

    # 4. tag 摘方向: 全员已带 -> remove_tags, 不再 POST /api/tags
    assert r["remRet"] is True and r["remApi"] == 0, f"摘方向不建标签定义(实测 api={r['remApi']})"
    assert r["remBody"] == {"action": "remove_tags", "keys": [], "hashes": ["h1"], "tags": ["HHan"]}, r["remBody"]
    assert r["remAudit"] == ["ctxmark:remove_tags"], r

    # 5. tag 多选批量同口径: 混合态 -> add 两个; 全员已带 -> remove 两个
    assert r["mixBody"] == {"action": "add_tags", "keys": [], "hashes": ["h1", "h2"], "tags": ["HHan"]}, r["mixBody"]
    assert r["allBody"] == {"action": "remove_tags", "keys": [], "hashes": ["h1", "h2"], "tags": ["HHan"]}, r["allBody"]

    # 6. tag 单组: keys 口径, closure 定方向
    assert r["groupBody"] == {"action": "remove_tags", "keys": ["G%201"], "hashes": [], "tags": ["在追"]}, r["groupBody"]

    # 7. tag 在途重复点 no-op: 创建 POST 等待窗口内第二次调用静默返回 false 且不重复投递
    assert r["dupBusyDuring"] is True and r["dupSecondRet"] is False, f"在途重复点应被 busy 闸挡下: {r}"
    assert r["dupApiDuring"] == 1 and r["dupPostDuring"] == 0, f"第二发在创建 await 窗口内不得漏出: {r}"
    assert r["dupFirstRet"] is True and r["dupBusyAfter"] is False, r
    assert r["dupRetryRet"] is True and r["dupApiTotal"] == 2 and r["dupPostTotal"] == 2, (f"在途收口后应可再次发起(每次恰一建一打): {r}")

    # 8. 入参守卫 + trim
    assert r["invEmpty"] is False and r["invSrc"] is False and r["invCatEmpty"] is False and r["invNullApi"] == 0, (
        f"非法/空入参 no-op 不该发任何请求: {r}"
    )
    assert r["trimRet"] is True and r["trimTag"] == "在追", f"tag 两侧空白应 trim: {r['trimTag']}"
    assert r["trimCatRet"] is True and r["trimCatApi"] == [{
        "url": "/api/categories",
        "body": {
            "name": "Movies"
        }
    }] and r["trimCatPost"] == {
        "action": "set_category",
        "keys": [],
        "hashes": ["h1"],
        "category": "Movies"
    }, (f"category 两侧空白应 trim: {r['trimCatApi']} / {r['trimCatPost']}")
    assert r["noTarget"] is False and r["noTargetCalls"] == 0, f"空作用域 no-op: {r}"

    # 9. tag 创建 POST 失败(非 auth): warn toast 不阻断打标, busy 归位可再发
    assert r["rejRet"] is True and r["rejPostN"] == 1, f"标签创建失败不应阻断 bulk 打标: {r}"
    assert r["rejToast"] == [
        {
            "msg": "标签创建失败",
            "kind": "warn",
            "ttl": 4000,
            "opts": {
                "detail": "可能已存在，继续尝试打标"
            }
        }
    ], f"非 auth 创建失败应给 warn toast(对齐 metaAddNewTags): {r['rejToast']}"
    assert r["rejBusyAfter"] is False, "创建 POST 抛错后 busy 闸必须复位"
    assert r["rejRetryRet"] is True and r["rejRetryPostN"] == 2, f"busy 归位后应可再次发起: {r}"

    # 10. _postWaitCmd 返回 false: busy 归位且可再发
    assert r["postFailRet"] is False and r["postFailPostN"] == 1, r
    assert r["postFailBusyAfter"] is False, "回执失败路径 busy 闸必须复位"
    assert r["postFailRetryRet"] is True and r["postFailRetryPostN"] == 2, f"回执失败后应可再次发起: {r}"

    # 11. tag 单组 closure 部分命中 -> add_tags + keys 口径; 多选 keys+hashes 同非空形状
    assert r["groupPartBody"] == {
        "action": "add_tags",
        "keys": ["G%201"],
        "hashes": [],
        "tags": ["在追"]
    }, (f"组内部分成员已带应走 add_tags(keys 口径): {r['groupPartBody']}")
    assert r["groupPartApiN"] == 1, f"add 方向应建标签定义一次: {r['groupPartApiN']}"
    assert r["multiBothBody"] == {
        "action": "add_tags",
        "keys": ["G%201"],
        "hashes": ["h1"],
        "tags": ["在追"]
    }, (f"多选 keys+hashes 同非空时 body 形状漂移: {r['multiBothBody']}")

    # 12. category 加方向: 先 POST /api/categories 再 set_category 设值; 审计/统计/回执对齐
    assert r["catAddRet"] is True and r["catAddBusyAfter"] is False and r["catAddMenuHidden"] is True, r
    assert r["catAddApi"] == [{
        "url": "/api/categories",
        "body": {
            "name": "Movies"
        }
    }], (f"category 加方向必须先 POST /api/categories 建分类定义: {r['catAddApi']}")
    assert r["catAddPost"] == [
        {
            "obj": True,
            "key": "ctxMarkBusy",
            "url": "/api/torrents/bulk",
            "body": {
                "action": "set_category",
                "keys": [],
                "hashes": ["h1"],
                "category": "Movies"
            },
        }
    ], f"category 加方向 bulk 载荷形状漂移: {r['catAddPost']}"
    assert r["catAddPostOpts"] == [{"okMsg": "已执行: 设置分类「Movies」", "cmdFail": "设置分类「Movies」失败"}], (r["catAddPostOpts"])
    assert r["catAddAudit"] == ["ctxmark:set_category"] and r["catAddStats"] == ["set_category"
                                                                                ], (r["catAddAudit"], r["catAddStats"])
    assert r["catAddPatch"] == 1 and r["catAddPostMark"] == 1, "category 加方向统计未走 _markCmdPatch/_markCmdPost"

    # 13. category 清除方向: 全员同分类 -> 直接 set_category category:""; 不 POST /api/categories
    assert r["catRemRet"] is True and r["catRemApi"] == 0, f"清除方向不 POST 建分类(实测 api={r['catRemApi']})"
    assert r["catRemPost"] == {
        "action": "set_category",
        "keys": [],
        "hashes": ["h1"],
        "category": ""
    }, (f"清除方向 bulk 载荷应为 category:'': {r['catRemPost']}")
    assert r["catRemPostOpts"] == [{"okMsg": "已执行: 清除分类「Movies」", "cmdFail": "清除分类「Movies」失败"}], (r["catRemPostOpts"])
    assert r["catRemAudit"] == ["ctxmark:set_category"] and r["catRemStats"] == ["set_category"
                                                                                ], (r["catRemAudit"], r["catRemStats"])
    assert r["catRemPatch"] == 1 and r["catRemPostMark"] == 1, "category 清除方向统计未走 _markCmdPatch/_markCmdPost"

    # 14. category 多选批量: 混合态 -> set Movies 两个 hash + POST; 全员 Movies -> clear '' 两个 hash 不 POST
    assert r["catMixBody"] == {
        "action": "set_category",
        "keys": [],
        "hashes": ["h1", "h2"],
        "category": "Movies"
    } and r["catMixApiN"] == 1, (r["catMixBody"], r["catMixApiN"])
    assert r["catAllBody"] == {
        "action": "set_category",
        "keys": [],
        "hashes": ["h1", "h2"],
        "category": ""
    } and r["catAllApiN"] == 0, (r["catAllBody"], r["catAllApiN"])

    # 15. category 单组: keys 口径; 部分同分类 -> set Movies + POST; 全员同分类 -> clear '' 不 POST
    assert r["catGroupPartBody"] == {
        "action": "set_category",
        "keys": ["G%201"],
        "hashes": [],
        "category": "Movies"
    } and r["catGroupPartApiN"] == 1, (r["catGroupPartBody"], r["catGroupPartApiN"])
    assert r["catGroupAllBody"] == {
        "action": "set_category",
        "keys": ["G%201"],
        "hashes": [],
        "category": ""
    } and r["catGroupAllApiN"] == 0, (r["catGroupAllBody"], r["catGroupAllApiN"])

    # 16. category 创建 POST 失败(非 auth): warn toast 对齐 metaSetCategory 且不阻断设置; busy 归位可再发
    assert r["catRejRet"] is True and r["catRejPostN"] == 1, f"分类创建失败不应阻断 bulk 设置: {r}"
    assert r["catRejToast"] == [
        {
            "msg": "分类创建失败",
            "kind": "warn",
            "ttl": 4000,
            "opts": {
                "detail": "「Movies」可能已存在, 继续尝试设置"
            }
        }
    ], f"非 auth 创建失败应给 warn toast(对齐 metaSetCategory): {r['catRejToast']}"
    assert r["catRejBusyAfter"] is False, "分类创建 POST 抛错后 busy 闸必须复位"
    assert r["catRejRetryRet"] is True and r["catRejRetryPostN"] == 2, f"busy 归位后应可再次发起: {r}"

    # 17. category 在途重复点 no-op: POST /api/categories await 窗口内第二次调用静默 false 且不重复投递
    assert r["catDupBusyDuring"] is True and r["catDupSecondRet"] is False, f"在途重复点应被 busy 闸挡下: {r}"
    assert r["catDupApiDuring"] == 1 and r["catDupPostDuring"] == 0, f"第二发在分类创建 await 窗口内不得漏出: {r}"
    assert r["catDupFirstRet"] is True and r["catDupBusyAfter"] is False, r
    assert r["catDupRetryRet"] is True and r["catDupApiTotal"] == 2 and r["catDupPostTotal"] == 2, (
        f"在途收口后应可再次发起(每次恰一建一设): {r}"
    )

    # 18. category 回执失败: busy 归零且可再发
    assert r["catPostFailRet"] is False and r["catPostFailPostN"] == 1, r
    assert r["catPostFailBusyAfter"] is False, "category 回执失败路径 busy 闸必须复位"
    assert r["catPostFailRetryRet"] is True and r["catPostFailRetryPostN"] == 2, f"category 回执失败后应可再次发起: {r}"

    # 19. D18/D19 色样同管线 + 状态三态 + 命令回执刷新
    assert r["itemFills"] == [
        "color-mix(in srgb, var(--vmk-slot-3) var(--vmk-tint-w), var(--bg))",
        "color-mix(in srgb, var(--vmk-slot-1) var(--vmk-tint-w), var(--bg))",
        "color-mix(in srgb, var(--vmk-slot-2) var(--vmk-tint-w), var(--bg))",
    ], f"色样应与打标后行底色同管线(vmkFillExpr): {r['itemFills']}"
    assert r["fillExprAll"] is True, "色样表达式应逐槽取自 vmkFillExpr 单点"
    assert r["stateNone"] == ["none", "none", "none"], f"未带标识应三枚均留空: {r['stateNone']}"
    assert r["statePartial"] == ["partial", "none", "none"], f"部分已带应仅该项半透明勾: {r['statePartial']}"
    assert r["stateAll"] == ["all", "all", "all"], f"全员已带应三枚均实勾: {r['stateAll']}"
    assert r["refreshBumped"] is True, "命令回执后应递增 ctxMarkRefresh 触发现算刷新"
    assert r["stateEmptyClosure"] == ["none", "none", "none"], f"空 closure 应全为 none: {r['stateEmptyClosure']}"
    assert r["stateMissingMember"] == ["partial", "none",
                                       "none"], (f"memberByHash 缺 hash 应跳过且不误判 partial/all: {r['stateMissingMember']}")
    assert r["stateMissingOnly"] == ["none", "none", "none"], f"全部缺员应全为 none: {r['stateMissingOnly']}"

    # 20. D20: 6 预置专属图标 + 未配 icon 自定义项逐槽互异回落
    assert r["d20PresetIcons"] == ["#" + p["icon"] for p in constants["visual_marker_presets"]], r["d20PresetIcons"]
    assert len(set(r["d20PresetIcons"])) == 6 and all(s.startswith("#i-") for s in r["d20PresetIcons"])
    assert r["d20SlotIcons"] == ["#" + s for s in constants["visual_marker_slot_icons"]], r["d20SlotIcons"]
    assert len(set(r["d20SlotIcons"])) == 6, "未配 icon 的自定义项按槽位回落须逐项可区分"


def test_vmm_menu_wiring_static():
    """静态守阵: 注册表父项/装载序/mixin/state 键/动作接线"""
    ctx = open(_CTX_JS, encoding="utf-8").read()
    assert 'const CTX_MARK_SUB = "quickmark";' in ctx, "ctx_menu.js 缺 CTX_MARK_SUB 动态 submenu 名单点"
    assert "CTX_MARK_SUB," in ctx[ctx.index("window.AQB_CTX_MENU_REG = {"):], "REG 必须导出 CTX_MARK_SUB"
    assert "vm.ctxMarkMenuItems" in ctx, "ctxRenderLayer 动态子项解析缺 vm.ctxMarkMenuItems 单点"
    # 父项只挂 multi/member/group(与「标签/分类…」同支集), 不带 key, subName 指向 CTX_MARK_SUB
    for branch in ("multi", "member", "group"):
        seg = ctx[ctx.index("    %s: [" % branch):]
        seg = seg[:seg.index("    ],")]
        assert 'id: "quickmark", label: "标识"' in seg, f"{branch} 支缺「标识」父项"
        qline = [ln for ln in seg.splitlines() if 'id: "quickmark"' in ln][0]
        assert 'kind: "submenu"' in qline and "subName: CTX_MARK_SUB" in qline, f"{branch} quickmark 父项形状漂移: {qline}"
        assert "key:" not in qline, f"{branch} quickmark 是动态父项, 不得带 key 字段"
    epi = ctx[ctx.index("    episode: ["):]
    epi = epi[:epi.index("    ],")]
    assert 'id: "quickmark"' not in epi, "episode 支无「标签/分类…」, 不得加「标识」(项集同口径)"

    app_js = open(_APP_JS, encoding="utf-8").read()
    assert app_js.count("app.mixin(window.AQB_VMK_MENU)") == 1, "app.js 必须恰注入一次 AQB_VMK_MENU mixin"
    assert app_js.index("app.mixin(window.AQB_VMK_RENDER)") < app_js.index("app.mixin(window.AQB_VMK_MENU)"
                                                                          ), ("AQB_VMK_MENU 应排在 AQB_VMK_RENDER 之后")

    for ui in _UI_ALL:
        scripts = _ui_manifest(ui)["scripts"]
        assert "/shared/visual_markers_menu.js" in scripts, f"{ui} 清单缺 visual_markers_menu.js"
        i_ctx = scripts.index("/shared/ctx_menu.js")
        i_vr = scripts.index("/shared/visual_markers_render.js")
        i_menu = scripts.index("/shared/visual_markers_menu.js")
        i_state = scripts.index("/shared/state.js")
        i_app = scripts.index("/shared/app.js")
        assert i_ctx < i_menu and i_vr < i_menu < i_state < i_app, (
            f"{ui} 装载序错误(须 ctx_menu/render < visual_markers_menu < state.js < app.js): "
            f"{i_ctx}/{i_vr}/{i_menu}/{i_state}/{i_app}"
        )

    state = open(_STATE_JS, encoding="utf-8").read()
    assert "ctxMarkBusy: false" in state, "state.js 须声明 ctxMarkBusy(在途闸, 未声明不进响应式)"
    assert "ctxMarkRefresh: 0" in state, "state.js 须声明 ctxMarkRefresh(D19 回执刷新响应式锚)"

    menu_js = open(_MENU_JS, encoding="utf-8").read()
    assert 'window.AQB_VMK_MENU = {' in menu_js, "visual_markers_menu.js 缺 AQB_VMK_MENU 挂载面"
    for needle in (
        "ctxMarkMenuItems()",
        "ctxMarkScopeState(source, value)",
        "this.vmkFillExpr(it.slot)",
        '"#" + sym',
        "this.ctxMarkRefresh = (this.ctxMarkRefresh || 0) + 1;",
        "async ctxMarkToggle(source, value)",
        'this._ctxScope()',
        '"/api/tags"',
        '"/api/categories"',
        'if (!it || (it.source !== "tag" && it.source !== "category")) continue;',
        '"vmk-cat:"',
        '"vmk-tag:"',
        'this._postWaitCmd(this, "ctxMarkBusy", "/api/torrents/bulk", body, {',
        'this.menu.visible = false',
        'if ((src !== "tag" && src !== "category") || !val || this.ctxMarkBusy) return false;',
    ):
        assert needle in menu_js, f"visual_markers_menu.js 缺接线 {needle}"
    assert "/api/tags/post" not in menu_js and "/api/torrents/bulk_tags" not in menu_js, (
        "不得新开端点(走既有 /api/tags + /api/categories + /api/torrents/bulk)"
    )

    # D18/D19 模板分支静态守阵: 色样/三态/无键位槽/在途灰态/灰态类绑定缺一即红
    tpl = open(_CTX_TPL, encoding="utf-8").read()
    for needle in (
        'v-else-if="sit.vmkFill || sit.noKbd"',
        '[sit.cls, { \'is-gated\': sit.gated || !!ctxMarkBusy,',
        "'vmk-mark-all': sit.markState === 'all'",
        "'vmk-mark-part': sit.markState === 'partial'",
        'v-if="sit.vmkFill" class="vmk-swatch" :style="{ \'--vmk-fill\': sit.vmkFill }"',
        'v-if="sit.markState && sit.markState !== \'none\'" class="ico ico-sm ctx-tick"',
        '@click="ctxRun(sit)"',
    ):
        assert needle in tpl, f"ctx-menus.html 缺 D18/D19 模板绑定 {needle}"
    assert 'cls: "muted"' in menu_js and "gated: false" in menu_js, (
        "空态项须灰态可点(cls:muted, gated:false), 否则 ctxRun 短路跳设置不可达"
    )
