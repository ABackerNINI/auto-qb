"""test_visual_markers_editor 测试计划: 「WebUI」卡视觉标识映射编辑器守阵(计划 26-12-16-0230 S1;
 26-12-23-1850 D20 加图标选择器)

## 背景
设置页「WebUI」卡新增「视觉标识」块: 匹配器列表增删改排(拖拽/上移、下移按钮 = 优先级) + 色号预览 +
可选图标选择器(白名单同源 schema constants, 留空按槽位自动, D20)。
行为层在 shared/visual_markers.js, 模板在 shared/tpl/visual-markers.html(x-template 组件),
编辑直接落 cfg.tree.config.web.visual_markers(整对象替换, 脏标记/保存/放弃走全局 actbar)。
本文件守阵两层: 1. node 真跑写路径喂后端 validate_config(两端对「合法配置」认定一致:
缺省=预置 / 清空=显式空列表 / 恢复预置=删键 / 排序=列表序) 2. 静态接线(manifest 装载序 /
mixin+component / 挂载面 / 拖拽与色号预览 / saveError 展示 / CSS 类成对)。

## 测试计划(每个测试函数一条)
- test_vm_write_path_passes_config_contract: node 真跑编辑器写路径(vmAdd/vmSet/vmMove/
  vmDragStart+vmDropAt+vmDropTail/vmRemove/vmClearAll/vmResetPresets), 写出的树逐态过
  validate_config; 未配置时展示预置副本(与 schema constants 同源); 清空写显式空列表不删键;
  恢复预置删 web.visual_markers 键; 拖拽 = 插到目标行之前 / 尾部追加; 展开下标随条目走
- test_vm_editor_wiring: 静态接线守阵 —— app.js mixin+component; 四份 manifest 成对登记且
  装载序 bt_backup_editor.js < visual_markers.js < app.js(与分片 visual-markers.html);
  settings-detail.html 的 hub.view === 'webui' 分支挂载 <aq-visual-markers>; 模板: 拖拽
  排序/上移·下移按钮/增删/编辑/色号预览(色板槽位类)/D20 图标白名单选择器与预览/saveError 聚合报错展示; 模板不得以
  ⋮/↑/↓ 字符代图标(拖拽/上移/下移全部用 #i-drag/#i-arrow-up/#i-arrow-down SVG); state.js
  vmk 视图态(不持久化, 无 localStorage); 共享层 .vmk-* 类成对
"""
import json
import os
import re
import shutil
import subprocess

from webui_helpers import read_shared
from webui_helpers import STATIC_ROOT, _UI_ALL, _ui_manifest

_VM_JS = os.path.join(STATIC_ROOT, "shared", "visual_markers.js")
_VM_TPL = os.path.join(STATIC_ROOT, "shared", "tpl", "visual-markers.html")
_DETAIL_TPL = os.path.join(STATIC_ROOT, "shared", "tpl", "settings-detail.html")
_STATE_JS = os.path.join(STATIC_ROOT, "shared", "state.js")
_SHARED_CSS = read_shared("console_hub.css")

# node 探针: 真 vm 桩上跑 visual_markers.js 的写路径, 输出各态写回的 config.web 与视图态 ——
# 交 python 侧过 validate_config(两端对"合法配置"的认定必须一致)。schema constants 由 python
# 从后端 schema_payload() 原样传入(前端值域/预置真值单点 = 后端, 不手抄)。
_NODE_VM_WRITE_PROBE = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));   // visual_markers.js: 行为层
const constants = JSON.parse(process.argv[2]);
const M = window.AQB_VISUAL_MARKERS;
const clone = (v) => JSON.parse(JSON.stringify(v));
/* 同级 web 键(读侧/保存方都依赖的其它配置): 写回必须整对象保留它们, 不能把 web 覆写成只剩 visual_markers */
const SIBLINGS = {
  skip_check_menu: "true",
  ctx_menu: { group: { order: ["resume"], hidden: [], sub: { order: [], hidden: [] } } },
};
const vm = {
  cfg: { tree: { config: { web: clone(SIBLINGS) } }, schema: { constants }, saving: false, saveError: "" },
  vmk: { edit: -1, drag: null, over: null },
  toasts: [],
  cfgConfig() { return this.cfg.tree.config || {}; },
  toast(...args) { vm.toasts.push(args); },
};
for (const k of Object.keys(M.methods)) vm[k] = M.methods[k];
/* computed 在真 Vue 实例上是取值属性; 桩里用 getter 同形 */
Object.defineProperty(vm, "vmList", { get() { return M.computed.vmList.call(vm); } });

const values = () => vm.cfg.tree.config.web.visual_markers.markers.map((m) => m.value);
/* 同级 web 键快照(剔除 visual_markers): 断言各写回路径原样保留 */
const siblings = () => {
  const web = vm.cfg.tree.config.web;
  const rest = {};
  for (const k of Object.keys(web)) if (k !== "visual_markers") rest[k] = clone(web[k]);
  return JSON.stringify(rest);
};
const out = { components: Object.keys(window).filter((k) => k.startsWith("AQ_VISUAL") || k.startsWith("AQB_VISUAL")) };
out.siblingsExpected = JSON.stringify(SIBLINGS);

// ---- 1. 未配置(树里无 visual_markers): 生效列表 = 系统预置副本, 不算自定义, 不造脏
out.defaultList = clone(vm.vmList);
out.defaultCustomized = vm.vmCustomized();
out.defaultReadout = vm.vmCardReadout();
out.treeUntouched = clone(vm.cfg.tree.config.web);
out.siblingsDefault = siblings();
out.slotFallback = vm.vmSlot("9");
out.slotOk = vm.vmSlot("3");
out.iconWhitelist = vm.vmkIcons();
out.slotIcons = vm.vmkSlotIcons();
out.presetIconUses = vm.vmList.map((m) => vm.vmIconUse(m));

// ---- 2. 未配置时点新增: 生效列表(预置)整体落树 + 新条目追加在末尾, 展开该行
vm.vmAdd();
out.treeAfterAdd = clone(vm.cfg.tree.config.web);
out.siblingsAdd = siblings();
out.editAfterAdd = vm.vmk.edit;
out.addReadout = vm.vmCardReadout();
vm.vmRemove(6);                  // 删掉刚加的空条目 -> 6 项预置显式落树
out.afterRemoveAdded = values();

// ---- 3. 清空后从零新增, 逐字段编辑(源/值/名/色号; 效果缺省 = background)
vm.vmClearAll();
vm.vmAdd();
out.template = clone(vm.cfg.tree.config.web.visual_markers.markers);
out.editAfterFromEmptyAdd = vm.vmk.edit;
vm.vmSet(0, "source", "category");
vm.vmSet(0, "value", "动画");
vm.vmSet(0, "name", "番剧");
vm.vmSet(0, "color", "3");
vm.vmSet(0, "icon", "i-bolt");
out.patched = clone(vm.cfg.tree.config.web.visual_markers.markers);
out.iconPickedUse = vm.vmIconUse(vm.vmList[0]);
out.slotFallbackUse = vm.vmIconUse({ color: "5" });
out.badIconUse = vm.vmIconUse({ color: "3", icon: "#i-bogus" });
vm.vmSet(0, "icon", "");
out.iconCleared = clone(vm.cfg.tree.config.web.visual_markers.markers[0]);
out.iconClearedUse = vm.vmIconUse(vm.vmList[0]);
out.siblingsPatched = siblings();

// ---- 4. 追加两条 -> ↑↓ / 越界 / 拖拽中途 / 拖到尾 / 展开下标随条目走
vm.vmAdd();  // idx 1
vm.vmSet(1, "value", "待删"); vm.vmSet(1, "name", "待删"); vm.vmSet(1, "color", "1");
vm.vmAdd();  // idx 2
vm.vmSet(2, "value", "看过"); vm.vmSet(2, "name", "看过"); vm.vmSet(2, "color", "6");
out.beforeMove = values();
vm.vmk.edit = 0;
vm.vmMove(0, 1);                 // 动画 下移一位 -> 待删, 动画, 看过
out.afterMoveDown = values();
out.editFollowsMove = vm.vmk.edit;   // 展开态跟着条目走 -> 1
vm.vmMove(0, -1);                // 首位上移 = 越界无效
out.afterMoveTopNoop = values();
vm.vmDragStart(0, null);
vm.vmDragOver(2);
out.overAfterDragOver = vm.vmk.over;
vm.vmDropAt(2);                  // 落到行 2 之前 = 插到 index 1 -> 动画, 待删, 看过
out.afterDropAt = values();
out.dragCleared = vm.vmk.drag === null && vm.vmk.over === null;
vm.vmDragStart(0, null);
vm.vmDropTail();                 // 拖到列表尾 = 追加 -> 待删, 看过, 动画
out.afterDropTail = values();
vm.vmDragStart(1, null);
vm.vmDragOver(0);
vm.vmDragEnd();                  // 拖到一半取消: 顺序不变, 拖拽态清空
out.afterDragEnd = values();
out.endDragCleared = vm.vmk.drag === null && vm.vmk.over === null;

// ---- 5. 删除某行(无确认框; 编辑器下标随动)
vm.vmk.edit = 1;
vm.vmRemove(0);                  // 删 待删 -> 看过, 动画
out.afterRemove = values();
out.editAfterRemove = vm.vmk.edit;   // 1 -> 0

// ---- 6. 一键清空: 写显式空列表(不删 visual_markers 键 / 不删 markers 键)
vm.vmClearAll();
out.afterClear = clone(vm.cfg.tree.config.web);
out.siblingsClear = siblings();
out.clearReadout = vm.vmCardReadout();
out.clearCustomized = vm.vmCustomized();
out.clearEdit = vm.vmk.edit;

// ---- 7. 恢复预置: 删 web.visual_markers 键(回到缺省生成), 不算自定义
vm.vmResetPresets();
out.afterReset = clone(vm.cfg.tree.config.web);
out.siblingsReset = siblings();
out.resetCustomized = vm.vmCustomized();
out.resetReadout = vm.vmCardReadout();

// ---- 8. 展开/拖拽下标随动分支全覆盖(edit 指向别行时被移动/被删除条目跨过)
// 预置 6 项: [待删, 特殊, 在追, 珍藏, 暂缓, 看过]
vm.vmResetPresets();
vm.vmk.edit = 2;                     // 展开「在追」(idx 2)
vm.vmMoveTo(1, 3);                   // 「特殊」idx1 下移到 idx3: edit 落在 (from, to] -> 跨过, 2 -> 1
out.crossDownValues = values();
out.crossDownName = vm.vmList[1].value;
out.editCrossDown = vm.vmk.edit;
vm.vmMoveTo(4, 1);                   // 此时 [待删, 在追, 珍藏, 特殊, 暂缓, 看过]; 「暂缓」idx4 上移到 idx1:
                                     // edit(1) 落在 [to, from) -> 跨过, 1 -> 2
out.crossUpValues = values();
out.crossUpName = vm.vmList[2].value;
out.editCrossUp = vm.vmk.edit;
// 删除展开行(edit === i) -> 收起(-1)
vm.vmRemove(2);
out.editRemoveSelf = vm.vmk.edit;
// 删除展开行之前的条目(edit > i) -> 下标左移
vm.vmk.edit = 2;
vm.vmRemove(0);
out.editRemoveBefore = vm.vmk.edit;
out.removeBeforeValues = values();
// 删除展开行之后的条目(edit < i) -> 下标不动
vm.vmk.edit = 1;
vm.vmRemove(vm.vmList.length - 1);
out.editRemoveAfter = vm.vmk.edit;

// ---- 9. vmkEnter: 进 WebUI 分区复位视图态(展开/拖拽源/悬停落点全清)
vm.vmk.edit = 2;
vm.vmk.drag = 1;
vm.vmk.over = 3;
vm.vmkEnter();
out.afterEnter = clone(vm.vmk);

// ---- 10. toast 均有 detail(回执契约)
out.toasts = vm.toasts.map((t) => ({ text: t[0], detail: t[3] && t[3].detail }));

// ---- 11. D20 兜底: schema constants 缺席时与 VMR_ENGINE.icon 同口径(正则形态白名单 + 6 槽回落)
vm.cfg.schema.constants = {};
out.noConstantsIconUses = [
  vm.vmIconUse({ color: "2", icon: "i-bolt" }),
  vm.vmIconUse({ color: "2" }),
  vm.vmIconUse({ color: "5", icon: "#i-trash" }),
  vm.vmIconUse({ color: "6", icon: "\ud83d\udd1d" }),
];
out.noConstantsSlotIcons = vm.vmkSlotIcons();

console.log(JSON.stringify(out));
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


def test_vm_write_path_passes_config_contract():
    """契约闭环守阵(S1): 编辑器真写路径 → 后端 validate_config 必须认

    未配置时展示预置(与 schema constants.visual_marker_presets 同源, 不手抄第二份);
    编辑写回走整对象替换; 列表序即优先级(↑↓/拖拽/尾部追加语义逐位钉住);
    清空 = 显式空列表(不删键, 才能压过缺省预置); 恢复预置 = 删键(回到缺省生成)。
    """
    node = shutil.which("node")
    if not node:
        return
    from auto_qb.config import schema
    from auto_qb.config.validation import validate_config

    constants = schema.schema_payload()["constants"]
    rep = _run_node(node, _NODE_VM_WRITE_PROBE, _VM_JS, json.dumps(constants, ensure_ascii=False))

    # ---- 0. 挂载面齐(行为层 mixin + 组件壳)
    assert "AQB_VISUAL_MARKERS" in rep["components"], rep["components"]
    assert "AQ_VISUAL_MARKERS_COMPONENT" in rep["components"], rep["components"]

    # ---- 1. 未配置: 生效列表 = schema 预置副本; 不算自定义; 不造脏(树原样)
    assert rep["defaultList"] == constants["visual_marker_presets"], (f"未配置时的生效列表 != 后端预置: {rep['defaultList']}")
    assert rep["defaultCustomized"] is False, "无 visual_markers 键时不应算自定义(恢复预置钮应禁用)"
    assert "visual_markers" not in rep["treeUntouched"], "仅展示预置副本不应把键写进树(打开页面不造脏)"
    assert rep["siblingsDefault"] == rep["siblingsExpected"], "只读展示不该动同级 web 键"
    assert rep["defaultReadout"] == "6 个视觉标识", rep["defaultReadout"]
    assert rep["slotFallback"] == "1" and rep["slotOk"] == "3", "色号归一(非法回落槽位 1)不对"
    # D20: 图标白名单与槽位回落图标同源 schema constants; 预置逐项图标预览与后端一致
    assert rep["iconWhitelist"] == constants["visual_marker_icons"], "编辑器图标白名单未取 schema constants"
    assert rep["slotIcons"] == constants["visual_marker_slot_icons"], "编辑器槽位回落图标未取 schema constants"
    assert rep["presetIconUses"] == ["#" + p["icon"] for p in constants["visual_marker_presets"]]

    # ---- 2. 未配置时新增: 生效列表(6 预置)整体落树 + 新条目追加在末尾(模板五字段标量全字符串), 展开新行
    markers_added = rep["treeAfterAdd"]["visual_markers"]["markers"]
    template = {"source": "tag", "value": "", "name": "", "color": "1", "effect": "background"}
    assert len(markers_added) == 7 and markers_added[:6] == constants["visual_marker_presets"], (
        f"未配置时新增: 预置应原样保留 + 追加新条目: {markers_added}"
    )
    assert markers_added[6] == template, f"新建模板形状不对: {markers_added[6]}"
    assert rep["editAfterAdd"] == 6, "新增后应展开该行编辑器"
    assert rep["addReadout"] == "7 个视觉标识", rep["addReadout"]
    assert rep["siblingsAdd"] == rep["siblingsExpected"], "新增写回把同级 web 键丢了/改了(保存会清掉 ctx_menu 等配置)"
    assert rep["afterRemoveAdded"] == [p["value"] for p in constants["visual_marker_presets"]], rep["afterRemoveAdded"]

    # ---- 3. 清空后从零新增再编辑写回: 五字段落树且整树过 validate_config 零错误
    assert rep["template"] == [template], f"清空后新增应只落新条目模板: {rep['template']}"
    assert rep["editAfterFromEmptyAdd"] == 0, "新增后应展开该行编辑器"
    tree = {"config": {"web": {"visual_markers": {"markers": rep["patched"]}}}}
    assert validate_config(tree) == [], f"编辑器真写路径产出过不了后端校验: {validate_config(tree)}"
    assert rep["patched"][0] == {
        "source": "category",
        "value": "动画",
        "name": "番剧",
        "color": "3",
        "effect": "background",
        "icon": "i-bolt",
    }, rep["patched"][0]
    assert validate_config({"config": {"web": {"visual_markers": {"markers": rep["patched"]}}}}) == []
    assert rep["iconPickedUse"] == "#i-bolt"
    assert rep["slotFallbackUse"] == "#" + constants["visual_marker_slot_icons"][4]
    assert rep["badIconUse"] == "#" + constants["visual_marker_slot_icons"][2]
    assert rep["iconCleared"]["icon"] == ""
    assert rep["iconClearedUse"] == "#" + constants["visual_marker_slot_icons"][2]
    assert validate_config({"config": {"web": {"visual_markers": {"markers": [rep["iconCleared"]]}}}}) == []
    # constants 缺席兜底与 VMR_ENGINE.icon 同口径(形态正则 + 6 槽回落, 不得放行任意串/全回落 #i-layers)
    assert rep["noConstantsIconUses"] == ["#i-bolt"] + [
        "#" + constants["visual_marker_slot_icons"][1],
        "#" + constants["visual_marker_slot_icons"][4],
        "#" + constants["visual_marker_slot_icons"][5],
    ], f"constants 缺席时编辑器图标兜底口径分叉: {rep['noConstantsIconUses']}"
    assert rep["noConstantsSlotIcons"] == list(constants["visual_marker_slot_icons"])
    assert rep["siblingsPatched"] == rep["siblingsExpected"], "编辑写回把同级 web 键丢了/改了(保存会清掉 ctx_menu 等配置)"

    # ---- 4. 排序语义: 列表序即优先级
    assert rep["beforeMove"] == ["动画", "待删", "看过"], rep["beforeMove"]
    assert rep["afterMoveDown"] == ["待删", "动画", "看过"], f"↓ 换位语义不对: {rep['afterMoveDown']}"
    assert rep["editFollowsMove"] == 1, "展开中的编辑器未跟着条目移动"
    assert rep["afterMoveTopNoop"] == ["待删", "动画", "看过"], "首位上移应越界忽略"
    assert rep["overAfterDragOver"] == 2, "dragover 未记录悬停落点"
    assert rep["afterDropAt"] == ["动画", "待删", "看过"], f"落到行前语义不对: {rep['afterDropAt']}"
    assert rep["dragCleared"] is True, "落点后拖拽态未清空"
    assert rep["afterDropTail"] == ["待删", "看过", "动画"], f"拖到尾追加语义不对: {rep['afterDropTail']}"
    assert rep["afterDragEnd"] == ["待删", "看过", "动画"], "拖拽取消(dragend)不应改顺序"
    assert rep["endDragCleared"] is True, "dragend 后拖拽态未清空"

    # ---- 5. 删除: 移行 + 编辑器下标随动(1 -> 0)
    assert rep["afterRemove"] == ["看过", "动画"], rep["afterRemove"]
    assert rep["editAfterRemove"] == 0, rep["editAfterRemove"]

    # ---- 6. 清空: 显式空列表(键在, 不删键) + 过校验 + 读数 + 同级键原样
    assert rep["afterClear"]["visual_markers"] == {"markers": []}, (f"清空必须写显式空列表(删键 = 回落预置, 清不掉): {rep['afterClear']}")
    assert rep["siblingsClear"] == rep["siblingsExpected"], "清空写回把同级 web 键丢了/改了"
    assert validate_config({"config": {"web": rep["afterClear"]}}) == [], "清空后的树过不了校验"
    assert rep["clearReadout"] == "视觉标识已清空", rep["clearReadout"]
    assert rep["clearCustomized"] is True, "已清空(显式空列表)应算自定义(可恢复预置)"
    assert rep["clearEdit"] == -1, "清空后应收起编辑器"

    # ---- 7. 恢复预置: 删 web.visual_markers 键, 回到缺省生成(6 项预置); 同级键原样保留
    assert rep["afterReset"] == json.loads(
        rep["siblingsExpected"]
    ), f"恢复预置应只删 visual_markers 键(同级键保留): {rep['afterReset']}"
    assert rep["siblingsReset"] == rep["siblingsExpected"], "恢复预置写回把同级 web 键丢了/改了"
    assert rep["resetCustomized"] is False and rep["resetReadout"] == "6 个视觉标识"

    # ---- 8. 展开下标随动分支全覆盖(删/移非展开条目时, 展开态跟着条目走或收起)
    assert rep["crossDownValues"] == ["待删", "在追", "珍藏", "特殊", "暂缓", "看过"], rep["crossDownValues"]
    assert rep["crossDownName"] == "在追" and rep["editCrossDown"] == 1, (
        f"向下移动跨过展开行: 展开下标应 -1 并仍指向同一条目: {rep['crossDownName']} @ {rep['editCrossDown']}"
    )
    assert rep["crossUpValues"] == ["待删", "暂缓", "在追", "珍藏", "特殊", "看过"], rep["crossUpValues"]
    assert rep["crossUpName"] == "在追" and rep["editCrossUp"] == 2, (
        f"向上移动跨过展开行: 展开下标应 +1 并仍指向同一条目: {rep['crossUpName']} @ {rep['editCrossUp']}"
    )
    assert rep["editRemoveSelf"] == -1, "删除正在展开的行后应收起编辑器(-1)"
    assert rep["removeBeforeValues"] == ["暂缓", "珍藏", "特殊", "看过"], rep["removeBeforeValues"]
    assert rep["editRemoveBefore"] == 1, "删除展开行之前的条目后, 展开下标应左移一位(仍指向「珍藏」)"
    assert rep["editRemoveAfter"] == 1, "删除展开行之后的条目不应动展开下标"

    # ---- 9. vmkEnter: 进 WebUI 分区复位视图态
    assert rep["afterEnter"] == {"edit": -1, "drag": None, "over": None}, f"vmkEnter 未复位视图态: {rep['afterEnter']}"

    # ---- 10. toast 契约: 均带 detail
    assert rep["toasts"] and all(t["detail"] for t in rep["toasts"]), rep["toasts"]


def test_vm_editor_wiring():
    """静态接线守阵: mixin/component/manifest 装载序/挂载面/拖拽排序/色号预览/saveError/CSS 成对"""
    app_js = open(os.path.join(STATIC_ROOT, "shared", "app.js"), encoding="utf-8").read()
    assert "app.mixin(window.AQB_VISUAL_MARKERS)" in app_js, "app.js 缺视觉标识编辑器 mixin 注入(整块方法消失)"
    assert 'app.component("aq-visual-markers", window.AQ_VISUAL_MARKERS_COMPONENT)' in app_js, (
        "app.js 缺 aq-visual-markers 组件注册(挂载点渲染不出)"
    )

    # 四份 manifest 成对登记 + 装载序: bt_backup_editor.js < visual_markers.js < app.js
    for ui in _UI_ALL:
        mf = _ui_manifest(ui)
        scripts = mf["scripts"]
        assert "/shared/visual_markers.js" in scripts, f"{ui} 清单缺 visual_markers.js(行为层加载不上)"
        i_bb = scripts.index("/shared/bt_backup_editor.js")
        i_vm = scripts.index("/shared/visual_markers.js")
        i_app = scripts.index("/shared/app.js")
        assert i_bb < i_vm < i_app, f"{ui} 装载序错误: {i_bb}/{i_vm}/{i_app}"
        parts = [p["src"] for p in mf["parts"]]
        assert "/shared/tpl/visual-markers.html" in parts, f"{ui} 清单缺 visual-markers.html 分片(模板 404 整页占位)"

    detail = open(_DETAIL_TPL, encoding="utf-8").read()
    m = re.search(r"<template v-else-if=\"hub\.view === 'webui'\">(.*?)</template>\s*(?:<!--|$)", detail, re.S)
    assert m, "settings-detail.html 的 webui 分支切不出来(结构变了? 同步守阵)"
    assert "<aq-visual-markers" in m.group(1), "webui 分支缺 <aq-visual-markers> 挂载(编辑器不渲染)"

    tpl = open(_VM_TPL, encoding="utf-8").read()
    js = open(_VM_JS, encoding="utf-8").read()
    assert 'type="text/x-template" id="tpl-aq-visual-markers"' in tpl, "x-template id 变了(组件找不到模板)"
    # 列表增删改排: 拖拽 + ↑↓ + 新增/删除/编辑
    for needle in (
        "$root.vmAdd()", "$root.vmRemove(i)", "$root.vmToggleEditor(i)", "$root.vmMove(i, -1)", "$root.vmMove(i, 1)",
        "$root.vmDragStart(i, $event)", "$root.vmDropAt(i)", "$root.vmDropTail()", "$root.vmDragEnd()"
    ):
        assert needle in tpl, f"模板缺 {needle}(列表增删改排不全)"
    assert 'draggable="true"' in tpl, "行未开启拖拽排序(优先级 = 列表序)"
    # 不能以图形字符代替图标: 拖拽/上移/下移全走既有 sprite symbol(四皮肤 index.html 均有)
    for glyph in ("⋮", "↑", "↓"):
        assert glyph not in tpl, f"visual-markers.html 不得出现字符图标 {glyph!r}(应使用既有 SVG symbol)"
    for sym in ("#i-drag", "#i-arrow-up", "#i-arrow-down"):
        assert sym in tpl, f"visual-markers.html 缺 SVG 图标引用 {sym}"
    assert ".vmk-grip { display: inline-flex; align-items: center;" in _SHARED_CSS, (
        "shared/console_hub*.css 缺 .vmk-grip 图标对齐规则(display:inline-flex;align-items:center)"
    )
    assert ".vmk-acts .ctx-custom-arrow { display: inline-flex; align-items: center; justify-content: center; }" in _SHARED_CSS, (
        "shared/console_hub*.css 缺视觉标识上移/下移按钮图标居中规则"
    )
    # 色号预览: 选中/列表共用的色板槽位类 + 槽位下拉
    assert "$root.vmSlot(m.color)" in tpl and "vmk-sw" in tpl, "缺色号预览(色板槽位类)"
    assert "$root.vmkSlots()" in tpl and "$root.vmSlotLabel(c)" in tpl, "缺色号槽位下拉"
    # 源/效果选项来自 schema constants(vmkSources/vmkEffects), 不手抄第二份值域
    assert "$root.vmkSources()" in tpl and "$root.vmkEffects()" in tpl, "源/效果选项未从 schema constants 取"
    # D20 图标选择器: 白名单同源 schema constants(vmkIcons), 预览走 vmIconUse, 留空按槽位自动
    assert "$root.vmkIcons()" in tpl and "$root.vmIconUse(m)" in tpl, "编辑器缺图标选择器/预览接线"
    assert '<option value="">按槽位自动</option>' in tpl, "图标选择器缺「按槽位自动」留空档"
    assert "vmkIcons()" in js and "vmkSlotIcons()" in js and "vmIconUse(m)" in js, (
        "visual_markers.js 缺 D20 图标白名单/槽位回落方法"
    )
    from auto_qb.config import schema
    m_fb = re.search(r"const VMK_FALLBACK_SLOT_ICONS = \[([^\]]+)\];", js)
    assert m_fb, "visual_markers.js 缺 VMK_FALLBACK_SLOT_ICONS 兜底常量"
    fb = re.findall(r'"([a-z0-9-]+)"', m_fb.group(1))
    assert tuple(fb) == tuple(schema.VISUAL_MARKER_SLOT_ICONS
                             ), (f"VMK_FALLBACK_SLOT_ICONS 与 schema.VISUAL_MARKER_SLOT_ICONS 漂移: {fb}")
    # 一键清空 + 恢复预置
    assert "$root.vmClearAll()" in tpl and "$root.vmResetPresets()" in tpl, "缺一键清空/恢复预置钮"
    # 聚合报错展示: cfg.saveError 由 cfgSave 写入(config_editor.js 单点), 编辑器块内 pre-wrap 展开
    assert "$root.cfg.saveError" in tpl and "vmk-saveerr" in tpl, "编辑器缺聚合报错展示位"
    assert "white-space: pre-wrap" in _SHARED_CSS, "saveError 展示位缺 pre-wrap(多行聚合报错挤成一行)"
    # 前端不做平行校验: 校验单点在后端 validate_config(保存 400 拦下)
    assert "validate_config" in js or "不做平行校验" in js, "前端不得自建第二份校验规则"

    # 进分区复位接线: config_hub.js 的 hubGo webui 分支必须调 vmkEnter(否则切走再进分区
    # 残留上次展开行/拖拽源), 且「WebUI」卡读数接 vmCardReadout
    hub_js = open(os.path.join(STATIC_ROOT, "shared", "config_hub.js"), encoding="utf-8").read()
    assert 'if (key === "webui" && this.vmkEnter) this.vmkEnter();' in hub_js, (
        "config_hub.js 的 hubGo 缺 webui 分支 vmkEnter 复位调用(进分区残留展开行/拖拽态)"
    )
    assert "this.vmCardReadout()" in hub_js, "config_hub.js 的「WebUI」卡读数未接 vmCardReadout"

    # state.js 视图态存在; 编辑器行为层/模板不得持久化视图态(不进 localStorage)
    state = open(_STATE_JS, encoding="utf-8").read()
    assert "vmk:" in state, "state.js 缺 vmk 视图态(展开编辑器/拖拽落点无处落)"
    for p in (_VM_JS, _VM_TPL):
        assert "localStorage" not in open(p, encoding="utf-8").read(), f"{os.path.basename(p)} 不得持久化视图态"

    # CSS 成对: 模板静态 class 里用到的 .vmk-* 必须在共享层有规则(四皮肤共担, 无单皮肤遗漏面)
    css = _SHARED_CSS
    used = set(re.findall(r'class="([^"]*)"', tpl))
    need = set()
    for c in used:
        for token in c.split():
            if token.startswith("vmk-"):
                need.add(token)
    assert need, "模板未检出 .vmk-* 类(守阵提取失效)"
    for cls in sorted(need):
        assert f".{cls}" in css, f"shared/console_hub*.css 缺 .{cls} 规则(整段无样式)"
    # 色号槽位类 vmk-sw1..6 成对(动态拼接的 :class 不在静态 class 提取面内)
    for slot in ("1", "2", "3", "4", "5", "6"):
        assert f".vmk-sw{slot} " in css or f".vmk-sw{slot} {{" in css or f".vmk-sw{slot}{{" in css, (
            f"shared/console_hub*.css 缺 .vmk-sw{slot} 色号预览规则"
        )
