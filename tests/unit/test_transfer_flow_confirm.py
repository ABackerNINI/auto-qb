"""test_transfer_flow_confirm 测试计划: 种子转移确认弹窗(四段式)守阵(计划 26-10-31-0306 W4 后半/T7)

## 背景
右键菜单「转移到」子项点击后进 transfer_flow.js::transferOpen 的四段式确认流
(预检 -> 明细 -> 执行 -> 结算, 参照 delete_flow::_deleteFlow 范本)。预检是**前端轻量**
(后端无独立预检路由, 不新开): 目标存在+启用 / hash 在当前列表态 / 状态门预演(与
orchestrator.gate_verdict 同口径); export 可用性与目标连通性后置到执行段失败分类。
改写路径预览的前端映射 trMapSavePath 必须与 orchestrator.map_save_path 逐位同语义
(§07 风险 1 的肉眼可查防线, 映射配错 = 目标 recheck 得 0%)。本文件守阵三层:
1. 映射语义/状态门判据用**后端真函数/真值**对账(node 真跑前端实现, python 侧跑后端单点)
2. node 真 vm 桩跑 transferOpen 全链: 桩 _dlgOpen/read dlgActs(结构化框 §08 transferVm),
   锁三态 + 显式覆盖 / 结构化 status/code 分流 / 增量 prune / 单飞闸 / 双跳幂等
3. 静态接线(mixin 注入 / manifest 装载序 / 顶层声明无撞名 / 字段标签不抄第二份 /
   钉 _dlgOpen + 机器键, 禁止 _transferConfirm 复用 _openModal、禁止 _transferExec 读中文状态键)。

## 测试计划(每个测试函数一条)
- test_tf_map_save_path_parity: 前端 trMapSavePath ↔ 后端 orchestrator.map_save_path
  逐位同语义(node 喂树形状 [{from,to}], python 喂 TransferPathMapEntry(src,dst), 十组
  用例两两对表): 空表原样 / 首条命中生效(有序) / 真前缀才命中 / 无命中原样 / 空 from
  规则跳过 / 前缀恰等 / 只替换一次(命中即返回, 不再吃后续规则) / 分隔符错形态双向命中
  (正斜杠 from 对反斜杠 sp、反斜杠 from 对正斜杠 sp —— 分隔符归一化口径, issue
  26-11-01-0334, 与后端 _path_sep_norm 同语义单点对账)
- test_tf_gate_states_match_backend: 状态门预演集(window.AQB_TRANSFER_GATE_STATES)与
  orchestrator 的 _DOWNLOAD_PIPELINE_STATES/_ALLOWED_STATES/_MISSING_FILES_STATE 逐位
  相等 —— 预演「将跳过」与执行段真门判据漂移 = 弹窗承诺与回执不一致
- test_tf_open_flow_vm_probe: node 真 vm 桩跑 transferOpen 全链: 目标不存在/未启用
  toast 拦下(不开弹窗不投递); hash 失效/下载管线态进 skips(不投递); 全被排除 toast
  收口; 确认取消零副作用; 结构化框 hero/meta/chips/blocks/opts/lock 逐字段读 dlgActs;
  偏好锁三态(未锁定默认不保留 / 锁定 true / 锁定 false / 用户显式勾选覆盖锁定值)经
  recompute 写回 gate -> POST 载荷 keep_source 提供才透传; 结算只读 status/reason/code
  (中文键故意与 status 反着给也以 status 为准), toast 失败/跳过/全成三态 + truth 缺失
  不谎称成功; 部分失败只 prune 成功且源已删行(source_delete_failed 保持选中), 不清全部
  选择 + 单飞闸 + 发送失败不误挂 pending + 双跳两段/竞态不降级; 偏好锁保留源种子
  (keep_source=true)时结算跳过 prune、选择集整批保留(lockedOn/overrideOn 判别面)
- test_tf_wiring_static: 静态接线守阵 —— app.js mixin(window.AQB_TRANSFER_FLOW); 三份
  manifest 装载序 transfer_targets.js < transfer_flow.js < app.js; 顶层声明(TR_*/trMap)
  全仓唯一(classic script 顶层撞名 = 整文件 SyntaxError); 字段/类型标签只从
  transfer_targets.js 的 window 挂载面取(transfer_flow.js 不出现第二份标签字面量);
  明细钉 _dlgOpen/dlgActs/recompute + danger/count, 禁止 _transferConfirm 再出现 _openModal;
  结算钉机器键 it.status/it.reason/it.code, 禁止 _transferExec 读中文状态键, 禁止 clearSelection
  全清、必须走 _transferPruneSelection(source_delete_failed); 结算走 setRowIcon/toast/_finishToast;
  S2 两段: _transferRenderAccepted/_transferSettleIcon/「后台验证中」在位, 且受理段只在
  POST 返回后渲染(静态顺序钉)
- test_tf_backend_no_accept_signal_guard: S2-a 后端守阵 —— transfer 后端零 notify 推送点;
  全 webui 仅 set_result 一处 notify("cmd") 且在函数体内; 终态经 _transfer_receipt -> set_result
  覆盖同 cmd_id; SSE 事件面除 plan 26-12-06-0531 S2 新增 beat 外无增减(现六项); waitCmd 三态终结语义未改; 回执端口只在主循环
  drain 收敛(worker 线程只投结果队列)
"""
import json
import os
import re
import shutil
import subprocess

from webui_helpers import STATIC_ROOT, _UI_ALL, _ui_manifest

_TF_JS = os.path.join(STATIC_ROOT, "shared", "transfer_flow.js")
_TT_JS = os.path.join(STATIC_ROOT, "shared", "transfer_targets.js")
_APP_JS = os.path.join(STATIC_ROOT, "shared", "app.js")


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


# node 探针: 前端映射函数(trMapSavePath, 经 window 挂载面)吃树形状 [{from,to}] 的八组用例;
# 输出逐条结果交 python 侧与 orchestrator.map_save_path(TransferPathMapEntry) 两两对表。
_NODE_MAP_PROBE = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));
const f = window.AQB_TRANSFER_MAP_SAVE_PATH;
const cases = [
  { sp: "/downloads/a/b", rules: [] },
  { sp: "/a/b/c", rules: [{ from: "/a", to: "/x" }, { from: "/a/b", to: "/y" }] },
  { sp: "/a/b/c", rules: [{ from: "/a/b", to: "/y" }, { from: "/a", to: "/x" }] },
  { sp: "/abc/d", rules: [{ from: "/abx", to: "/z" }] },
  { sp: "/nope/d", rules: [{ from: "/a", to: "/x" }] },
  { sp: "/a/d", rules: [{ from: "", to: "/x" }, { from: "/a", to: "/y" }] },
  { sp: "/a", rules: [{ from: "/a", to: "/x" }] },
  { sp: "/a/b", rules: [{ from: "/a", to: "/x" }, { from: "/a/b", to: "/y" }] },
  { sp: "D:\\data\\seeds\\tr-map", rules: [{ from: "D:/data/seeds", to: "X:/alias" }] },
  { sp: "D:/data/seeds/tr-map", rules: [{ from: "D:\\data\\seeds", to: "X:\\alias" }] },
];
const out = cases.map((c) => f(c.sp, c.rules));
console.log(JSON.stringify(out));
"""

# node 探针: 状态门预演集(直读 window 挂载面)
_NODE_GATE_PROBE = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));
console.log(JSON.stringify(window.AQB_TRANSFER_GATE_STATES));
"""


def test_tf_map_save_path_parity():
    """前端改写预览映射 ↔ 后端 orchestrator.map_save_path 逐位同语义(§07 风险 1 防线)

    弹窗预览如果与执行段的真映射语义漂移(有序/首条命中/真前缀), 用户肉眼核对过的路径
    与实际改写结果不一致 —— 预览就成了装饰。两端各跑各的真实现, 八组用例两两对表。
    """
    node = shutil.which("node")
    if not node:
        return
    fe = _run_node(node, _NODE_MAP_PROBE, _TF_JS)

    from auto_qb.config.models import TransferPathMapEntry
    from auto_qb.transfer.orchestrator import map_save_path

    cases = [
        ("/downloads/a/b", []),
        ("/a/b/c", [("/a", "/x"), ("/a/b", "/y")]),
        ("/a/b/c", [("/a/b", "/y"), ("/a", "/x")]),
        ("/abc/d", [("/abx", "/z")]),
        ("/nope/d", [("/a", "/x")]),
        ("/a/d", [("", "/x"), ("/a", "/y")]),
        ("/a", [("/a", "/x")]),
        ("/a/b", [("/a", "/x"), ("/a/b", "/y")]),
        (r"D:\data\seeds\tr-map", [("D:/data/seeds", "X:/alias")]),
        ("D:/data/seeds/tr-map", [(r"D:\data\seeds", r"X:\alias")]),
    ]
    for (sp, rules), got_fe in zip(cases, fe):
        be = map_save_path(sp, [TransferPathMapEntry(src=a, dst=b) for a, b in rules])
        assert got_fe == be, (f"改写预览与执行段映射语义漂移: save_path={sp!r} rules={rules} "
                              f"前端={got_fe!r} 后端={be!r}")
    # 语义自证(非镜像): 首条命中生效(第二条不吃)、无命中原样、真前缀才命中;
    # 分隔符错形态(issue 26-11-01-0334)双向命中且只替换前缀段(to 原样不归一)
    assert fe[1] == "/x/b/c" and fe[2] == "/y/c" and fe[3] == "/abc/d" and fe[4] == "/nope/d"
    assert fe[8] == "X:/alias" + r"\tr-map", fe[8]
    assert fe[9] == r"X:\alias" + "/tr-map", fe[9]


def test_tf_gate_states_match_backend():
    """状态门预演集 ↔ orchestrator 判据逐位相等(预演承诺 = 执行段真门)"""
    node = shutil.which("node")
    if not node:
        return
    fe = _run_node(node, _NODE_GATE_PROBE, _TF_JS)

    from auto_qb.transfer import orchestrator

    assert sorted(fe["pipeline"]) == sorted(orchestrator._DOWNLOAD_PIPELINE_STATES
                                           ), ("前端下载管线态预演集与后端 _DOWNLOAD_PIPELINE_STATES 漂移")
    assert sorted(fe["allowed"]) == sorted(orchestrator._ALLOWED_STATES), ("前端放行白名单预演集与后端 _ALLOWED_STATES 漂移")
    assert fe["missing"] == orchestrator._MISSING_FILES_STATE, "missingFiles 判据漂移"


# node 探针: 真 vm 桩跑 transferOpen 全链(预检/明细/执行/结算)。桩面只喂 vm 缺的方法,
# 方法体之间的 this 互调与真实例等价(与 test_transfer_targets_editor 探针同范式)。
_NODE_FLOW_PROBE = r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));  // transfer_targets.js: 字段/类型标签挂载面
eval(fs.readFileSync(process.argv[2], "utf8"));  // transfer_flow.js: 行为层
const M = window.AQB_TRANSFER_FLOW.methods;

/* 桩面只喂 vm 缺失的 mixin 面(结构化框/偏好/选择组回扫), _transferPruneSelection 用真方法。
 * transfer_flow 的方法体之间 this 互调与真实例等价(test_transfer_targets_editor 探针同范式)。 */
function makeVm(opt) {
  const o = opt || {};
  const vm = {
    trTargets: [{
      name: "副种机", type: "qb", enabled: "true", skip_check: "true",
      fields: { save_path: "true", category: "true", tags: "false", super_seeding: "false" },
      path_map: [{ from: "/downloads", to: "/data" }],
    }],
    members: new Map([
      ["h-ok", { hash: "h-ok", name: "A", state: "pausedUP", save_path: "/downloads/a" }],
      ["h-dl", { hash: "h-dl", name: "B", state: "downloading", save_path: "/downloads/b" }],
      ["h-up", { hash: "h-up", name: "C", state: "stalledUP", save_path: "/other/c" }],
    ]),
    _transferRunning: false,
    toasts: [], icons: {}, iconLog: [], apiCalls: [], reloads: 0, cleared: 0,
    selMembers: ["h-ok", "h-dl", "h-up", "h-gone"], syncCalls: 0, pruned: [],
    modalCfg: null, dlgActs: null, onDlgOpen: null, dlgRes: true, openModalCalls: 0,
    pref: o.pref === undefined ? null : o.pref, prefReads: [],
    cmdResult: null, apiShouldThrow: false,
    cfgTruthy(v) {
      if (typeof v === "boolean") return v;
      return ["true", "1", "yes", "on"].includes(String(v).trim().toLowerCase());
    },
    memberByHash: null,  // 下面挂 getter 转发 members
    toast(text, kind) { const id = vm.toasts.length + 1; vm.toasts.push({ id, text, kind }); return id; },
    _finishToast(id, kind, text) {
      const t = vm.toasts.find((x) => x.id === id);
      if (t) { t.kind = kind; t.text = text; t.finished = true; }
    },
    _runningToast(text) { return { tid: vm.toast(text, "busy"), text, at: Date.now() }; },
    _settleRunningToast(ref, kind, text) {
      vm._finishToast(ref.tid, "info", ref.text);
      if (text) vm.toast(text, kind);
      return Promise.resolve();
    },
    setRowIcon(hash, kind, msg) { vm.icons[hash] = { kind, msg }; vm.iconLog.push([hash, kind, msg]); },
    api(path, options) {
      if (vm.apiShouldThrow) return Promise.reject(new Error("boom"));
      vm.apiCalls.push([path, options]);
      return Promise.resolve({ cmd_id: "c1" });
    },
    waitCmd() { return Promise.resolve(vm.cmdResult); },
    transferTargetsReload() { vm.reloads += 1; return Promise.resolve(); },
    clearSelection() { vm.cleared += 1; },
    _auditScope() {},
    _selSyncGroups() { vm.syncCalls += 1; },
    _dlgPrefRead(key) { vm.prefReads.push(key); return vm.pref; },
    _dlgPrefWrite() {},  // 锁写由骨架负责, 业务层不重做
    _dlgOpen(spec) {
      vm.modalCfg = spec;
      vm.dlgActs = spec.dlgActs || {};
      if (vm.onDlgOpen) vm.onDlgOpen(spec);  // 模拟框内勾选(在确认前改 opts 并跑 recompute)
      return Promise.resolve(vm.dlgRes);
    },
    _openModal() { vm.openModalCalls += 1; return Promise.resolve(false); },
  };
  Object.defineProperty(vm, "memberByHash", { get() { return vm.members; } });
  for (const k of Object.keys(M)) vm[k] = M[k].bind(vm);
  // 记录增量 prune 入参; 真方法仍执行(选择集增删由它落地, 断言同时看 selMembers)
  const realPrune = vm._transferPruneSelection;
  vm._transferPruneSelection = (hashes) => {
    vm.pruned = (Array.isArray(hashes) ? hashes : []).slice();
    return realPrune(hashes);
  };
  return vm;
}

const out = {};
const okReceipt = (rows) => ({ ok: true, truth: { results: rows, summary: {}, target: "副种机" } });

/* 全链异步走 async IIFE(顶层 await 会被 Node 22 模块探测重试成 ESM, require 失效) */
(async () => {

const lastToast = () => vm.toasts[vm.toasts.length - 1] || null;

// ---- 1. 目标侧拦下: 不存在 / 未启用 -> toast error, 不开框不投递
let vm = makeVm();
vm.trTargets = [];
await vm.transferOpen("副种机", ["h-ok"]);
out.noTarget = { toasts: vm.toasts.length, modal: vm.modalCfg, api: vm.apiCalls.length };
vm = makeVm();
vm.trTargets[0].enabled = "false";
await vm.transferOpen("副种机", ["h-ok"]);
out.disabled = { toasts: vm.toasts.length, modal: vm.modalCfg, api: vm.apiCalls.length };

// ---- 2. 预检排除 + 结构化确认框 + 结算; 回执只读机器键
vm = makeVm();
vm.cmdResult = okReceipt([{ hash: "h-ok", status: "success", reason: "", code: "" }]);
await vm.transferOpen("副种机", ["h-ok", "h-dl", "h-gone"]);
out.precheck = {
  apiPaths: vm.apiCalls.map((c) => c[0]),
  body: JSON.parse(vm.apiCalls[0][1].body),
  title: vm.modalCfg.title, tone: vm.modalCfg.tone, wide: vm.modalCfg.wide === true,
  hero: vm.modalCfg.hero, meta: vm.modalCfg.meta, lead: vm.modalCfg.lead,
  chips: vm.modalCfg.chips.paths,
  blocks: vm.modalCfg.blocks.map((b) => ({ tone: b.tone, title: b.title, note: b.note, rows: b.rows, foot: b.foot })),
  opt: vm.modalCfg.opts[0], lock: vm.modalCfg.lock, ok: vm.modalCfg.ok, cancel: vm.modalCfg.cancel,
  hasRecompute: typeof vm.dlgActs.recompute === "function", openModalCalls: vm.openModalCalls,
};
out.settleOk = {
  icons: vm.icons, toast: lastToast(), pruned: vm.pruned,
  selMembers: vm.selMembers.slice(), cleared: vm.cleared, syncCalls: vm.syncCalls,
};

// ---- 2b 纯全成(无预检排除): toast ok 档 + 删源口径文案
vm = makeVm();
vm.cmdResult = okReceipt([{ hash: "h-ok", status: "success", reason: "", code: "" }]);
await vm.transferOpen("副种机", ["h-ok"]);
out.settlePure = { toast: lastToast() };

// ---- 3. 全被排除: toast 收口, 不开框不投递
vm = makeVm();
await vm.transferOpen("副种机", ["h-dl", "h-gone"]);
out.allExcluded = { toasts: vm.toasts.length, modal: vm.modalCfg, api: vm.apiCalls.length };

// ---- 4. 取消 = 零副作用(仍走过 _dlgOpen, 但页脚取消 resolve false)
vm = makeVm();
vm.dlgRes = false;
await vm.transferOpen("副种机", ["h-ok"]);
out.cancelled = { api: vm.apiCalls.length, icons: Object.keys(vm.icons).length, opened: !!vm.modalCfg };

// ---- 5. 偏好锁三态 + 用户显式勾选覆盖锁定值(显式 > 锁定 > 内置默认不保留)
const lockCases = {};
for (const [label, pref, flip] of [
  ["unlocked", null, false], ["lockedOn", true, false], ["lockedOff", false, false],
  ["overrideOn", false, true], ["overrideOff", true, true],
]) {
  const x = makeVm({ pref });
  if (flip) x.onDlgOpen = (spec) => {
    spec.opts[0].checked = !spec.opts[0].checked;
    spec.dlgActs.recompute(spec);
  };
  x.cmdResult = okReceipt([{ hash: "h-ok", status: "success", reason: "", code: "" }]);
  await x.transferOpen("副种机", ["h-ok"]);
  lockCases[label] = {
    checked: x.modalCfg.opts[0].checked, lockValue: x.modalCfg.lock.value,
    body: JSON.parse(x.apiCalls[0][1].body), prefKey: x.prefReads[0],
    pruned: x.pruned.slice(), selMembers: x.selMembers.slice(),
  };
}
out.lock = lockCases;

// ---- 6. 结构化分流: 中文键故意与 status 反着给, 以 status 为准
vm = makeVm();
vm.cmdResult = okReceipt([
  { hash: "h-ok", status: "success", "状态": "失败", reason: "机器成功", "原因": "中文失败", code: "" },
  { hash: "h-up", status: "failed", "状态": "成功", reason: "机器失败", "原因": "中文成功", code: "add_failed" },
]);
await vm.transferOpen("副种机", ["h-ok", "h-up"]);
out.structured = {
  icons: vm.icons, pruned: vm.pruned, selMembers: vm.selMembers.slice(), toast: lastToast(),
};

// ---- 7. 部分失败 + 源删除失败: 只 prune 成功且源已删行, 不清全部选择
vm = makeVm();
vm.cmdResult = okReceipt([
  { hash: "h-ok", status: "success", reason: "", code: "" },
  { hash: "h-up", status: "failed", reason: "导出失败", code: "export_failed" },
  { hash: "h-dl", status: "success", reason: "源删除失败, 源已保留", code: "source_delete_failed" },
  { hash: "h-gone", status: "skipped", reason: "目标已存在", code: "duplicate" },
]);
await vm.transferOpen("副种机", ["h-ok", "h-up", "h-dl", "h-gone"]);
out.partial = {
  icons: vm.icons, pruned: vm.pruned, selMembers: vm.selMembers.slice(),
  cleared: vm.cleared, syncCalls: vm.syncCalls, toast: lastToast(),
};

// ---- 8. truth 缺失: ok 回执无 results -> 全批 warn; 命令失败 -> 全批 error
vm = makeVm();
vm.cmdResult = { ok: true, truth: {} };
await vm.transferOpen("副种机", ["h-ok"]);
out.noTruth = { icons: vm.icons, toast: lastToast() };
vm = makeVm();
vm.cmdResult = { ok: false, error: "转移目标未启用: 副种机" };
await vm.transferOpen("副种机", ["h-ok"]);
out.cmdFail = { icons: vm.icons, toast: lastToast() };

// ---- 9. 发送失败: POST 抛错不误挂 pending + toast error + 单飞闸复位
vm = makeVm();
vm.apiShouldThrow = true;
await vm.transferOpen("副种机", ["h-ok"]);
out.sendFail = { icons: vm.icons, log: vm.iconLog.slice(), toast: lastToast(), running: vm._transferRunning };

// ---- 10. 单飞闸: 执行中重复 transferOpen 直接返回
vm = makeVm();
vm._transferRunning = true;
await vm.transferOpen("副种机", ["h-ok"]);
out.singleFlight = { modal: vm.modalCfg, api: vm.apiCalls.length };

// ---- 11. 两段可见: POST 返回后受理段 pending -> 终态才结算三件套
vm = makeVm();
vm.cmdResult = okReceipt([{ hash: "h-ok", status: "success", reason: "", code: "" }]);
const seen = {};
vm.waitCmd = (cmdId, ms) => {
  seen.cmdId = cmdId; seen.ms = ms;
  seen.icons = JSON.parse(JSON.stringify(vm.icons));
  seen.iconLog = vm.iconLog.slice();
  return Promise.resolve(vm.cmdResult);
};
await vm.transferOpen("副种机", ["h-ok"]);
out.twoHop = {
  atWait: seen, icons: vm.icons, toast: lastToast(),
  apiPaths: vm.apiCalls.map((c) => c[0]),
};

// ---- 12. 双跳竞态: 终态先记账, 后到的受理段不降级已结算行
vm = makeVm();
vm.cmdResult = okReceipt([{ hash: "h-ok", status: "success", reason: "", code: "" }]);
const cap = {};
vm._transferRenderAccepted = (s, settled, ms) => {
  cap.acceptSet = settled;
  return M._transferRenderAccepted.call(vm, s, settled, ms);
};
vm._transferSettleIcon = (settled, h, k, r) => {
  cap.settleSet = settled;
  return M._transferSettleIcon.call(vm, settled, h, k, r);
};
await vm.transferOpen("副种机", ["h-ok"]);
const beforeLate = JSON.parse(JSON.stringify(vm.icons["h-ok"]));
M._transferRenderAccepted.call(vm, ["h-ok"], cap.settleSet, 40000);
out.race = {
  sameSet: cap.acceptSet === cap.settleSet,
  settled: [...cap.settleSet], before: beforeLate, after: { ...vm.icons["h-ok"] },
  log: vm.iconLog.slice(),
};

console.log(JSON.stringify(out));

})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""


def test_tf_open_flow_vm_probe():
    """node 真 vm 桩跑 transferOpen 全链: 预检/结构化确认框/载荷/结算机器键分流/prune/单飞闸/双跳幂等"""
    node = shutil.which("node")
    if not node:
        return
    rep = _run_node(node, _NODE_FLOW_PROBE, _TT_JS, _TF_JS)

    # ---- 1. 目标侧拦下
    assert rep["noTarget"] == {"toasts": 1, "modal": None, "api": 0}, rep["noTarget"]
    assert rep["disabled"]["toasts"] == 1 and not rep["disabled"]["modal"] and rep["disabled"]["api"] == 0

    # ---- 2. 预检排除 + 结构化确认框: 只投递放行的 h-ok, 框内四段齐备且不再走 _openModal
    pc = rep["precheck"]
    assert pc["apiPaths"][0] == "/api/transfer/run", pc["apiPaths"]
    # 结算后的列表态刷新走真实现 transferTargetsReload(经 api 拉 /api/config) —— 桩被
    # mixin 真方法覆盖是探针形态使然, 这里就认"结算后确有一次配置拉取"为刷新证据
    assert "/api/config" in pc["apiPaths"], pc["apiPaths"]
    assert pc["body"] == {"target_id": "副种机", "hashes": ["h-ok"]}, f"预检排除的 hash 不得进投递载荷: {pc['body']}"
    assert pc["title"] == "转移" and pc["tone"] == "danger" and pc["wide"] is False, pc
    assert pc["hero"] == {"kind": "count", "text": "1 个种子"}, pc["hero"]
    assert pc["meta"][0] == "目标「副种机」(qBittorrent)" and "分类" in pc["meta"][1], pc["meta"]
    assert pc["chips"] == ["/downloads/a -> /data/a"], pc["chips"]
    kinds = [(b["tone"], b["title"]) for b in pc["blocks"]]
    assert ("warn", "将跳过") in kinds and ("warn", "跳检警示") in kinds and ("info", "路径映射") in kinds, kinds
    skip = [b for b in pc["blocks"] if b["title"] == "将跳过"][0]
    assert skip["note"] == "2 个" and len(skip["rows"]) == 2, skip  # 理由去重(两个不同原因)
    pathblk = [b for b in pc["blocks"] if b["title"] == "路径映射"][0]
    assert any("规则" in r["text"] for r in pathblk["rows"]), pathblk  # 规则不丢
    assert pc["opt"]["key"] == "keep" and pc["opt"]["checked"] is False, pc["opt"]
    assert pc["lock"] == {"pref": "autoqb.ui.transferKeepSource", "value": None}, pc["lock"]
    assert pc["ok"] == {"text": "开始转移"} and pc["cancel"] == "取消", pc
    # D11(S3): 去 lead(正文不再复述「只移动任务不动数据」); 目标/转移字段仍在 meta 单点。
    assert not pc.get("lead"), "D11(S3) 必须去 lead"
    assert any("目标「" in m for m in pc["meta"]) and any("转移字段" in m for m in pc["meta"]), pc["meta"]
    assert pc["hasRecompute"] is True and pc["openModalCalls"] == 0, "结构化框必须带 recompute 且不复用旧 _openModal"

    # ---- 2/2b. 结算: 图标 + toast + 只 prune 成功行, 不全清
    so = rep["settleOk"]
    assert so["icons"]["h-ok"]["kind"] == "ok", so["icons"]
    assert so["toast"]["kind"] == "timeout" and "成功 1, 跳过 2" in so["toast"]["text"], so["toast"]
    assert so["pruned"] == ["h-ok"] and so["selMembers"] == ["h-dl", "h-up", "h-gone"], so
    assert so["cleared"] == 0, "结算不得调用 clearSelection 全清"  # 旧全清已废止
    assert so["syncCalls"] == 1, "成员变了须回扫 _selSyncGroups"
    assert rep["settlePure"]["toast"]["kind"] == "ok"
    assert "数据文件未动" in rep["settlePure"]["toast"]["text"], rep["settlePure"]["toast"]

    # ---- 3. 全被排除 / 4. 取消零副作用
    assert rep["allExcluded"]["toasts"] == 1 and not rep["allExcluded"]["modal"] and rep["allExcluded"]["api"] == 0
    ca = rep["cancelled"]
    assert ca["api"] == 0 and not ca["icons"] and ca["opened"] is True, ca  # 开过框但页脚取消

    # ---- 5. 锁三态 + 显式覆盖(显式 > 锁定 > 内置默认不保留)
    lk = rep["lock"]
    assert lk["unlocked"]["checked"] is False and lk["unlocked"]["lockValue"] is None
    assert "keep_source" not in lk["unlocked"]["body"], lk["unlocked"]["body"]
    assert lk["lockedOn"]["checked"] is True and lk["lockedOn"]["lockValue"] is True
    assert lk["lockedOn"]["body"]["keep_source"] is True, lk["lockedOn"]["body"]
    assert lk["lockedOff"]["checked"] is False and lk["lockedOff"]["lockValue"] is False
    assert "keep_source" not in lk["lockedOff"]["body"], lk["lockedOff"]["body"]
    assert lk["overrideOn"]["checked"] is True and lk["overrideOn"]["body"]["keep_source"] is True, lk["overrideOn"]
    assert lk["overrideOff"]["checked"] is False and "keep_source" not in lk["overrideOff"]["body"], lk["overrideOff"]
    assert all(v["prefKey"] == "autoqb.ui.transferKeepSource" for v in lk.values()), lk
    # 保留源种子(keep_source=true)结算跳过 prune, 选择集整批保留; 不保留源则 prune 掉成功行 h-ok
    for keep_label in ("lockedOn", "overrideOn"):
        assert lk[keep_label]["pruned"] == [], lk[keep_label]
        assert lk[keep_label]["selMembers"] == ["h-ok", "h-dl", "h-up", "h-gone"], lk[keep_label]
    for drop_label in ("unlocked", "lockedOff", "overrideOff"):
        assert lk[drop_label]["pruned"] == ["h-ok"], lk[drop_label]
        assert lk[drop_label]["selMembers"] == ["h-dl", "h-up", "h-gone"], lk[drop_label]

    # ---- 6. 中文键故意反着给: 以 status 为准
    st = rep["structured"]
    assert st["icons"]["h-ok"]["kind"] == "ok" and st["icons"]["h-ok"]["msg"] == "机器成功", st["icons"]
    assert st["icons"]["h-up"]["kind"] == "error" and st["icons"]["h-up"]["msg"] == "机器失败", st["icons"]
    assert st["pruned"] == ["h-ok"] and st["selMembers"] == ["h-dl", "h-up", "h-gone"], st

    # ---- 7. 部分失败 + 源删除失败: 只移除成功且源已删行, 失败/跳过/源未删保持选中
    pt = rep["partial"]
    assert pt["icons"]["h-ok"]["kind"] == "ok" and pt["icons"]["h-up"]["kind"] == "error", pt["icons"]
    assert pt["icons"]["h-dl"]["kind"] == "ok" and pt["icons"]["h-gone"]["kind"] == "warn", pt["icons"]
    assert pt["pruned"] == ["h-ok"], pt
    assert pt["selMembers"] == ["h-dl", "h-up", "h-gone"], pt
    assert pt["cleared"] == 0 and pt["syncCalls"] == 1, pt

    # ---- 8. truth 缺失两兜底都不谎称成功
    assert rep["noTruth"]["icons"]["h-ok"]["kind"] == "warn", rep["noTruth"]["icons"]
    assert rep["noTruth"]["toast"]["kind"] == "timeout"
    assert rep["cmdFail"]["icons"]["h-ok"]["kind"] == "error", rep["cmdFail"]["icons"]
    assert rep["cmdFail"]["toast"]["kind"] == "error" and "未启用" in rep["cmdFail"]["toast"]["text"]

    # ---- 9. 发送失败: POST 抛错从未渲染 pending + 单飞闸复位
    sf = rep["sendFail"]
    assert sf["icons"].get("h-ok", {}).get("kind", "") == "" and sf["log"] == [], sf
    assert sf["toast"]["kind"] == "error" and sf["running"] is False

    # ---- 10. 单飞闸
    assert rep["singleFlight"] == {"modal": None, "api": 0}, rep["singleFlight"]

    # ---- 11. 两段可见: POST 返回后受理段 pending, 终态回执才结算三件套
    th = rep["twoHop"]
    assert th["atWait"]["cmdId"] == "c1", th["atWait"]
    aw = th["atWait"]["icons"]["h-ok"]
    assert aw["kind"] == "pending" and "后台验证中" in aw["msg"], th["atWait"]
    assert th["atWait"]["iconLog"][0] == ["h-ok", "pending", "后台验证中"], th["atWait"]["iconLog"]
    assert th["icons"]["h-ok"]["kind"] == "ok", th["icons"]
    assert th["toast"]["kind"] == "ok" and "/api/config" in th["apiPaths"], th

    # ---- 12. 双跳竞态幂等: 两段共用同一 settled, 迟到受理段不降级已结算行
    rc = rep["race"]
    assert rc["sameSet"] is True, "受理段与终态段未共用本批 settled 集合"
    assert rc["settled"] == ["h-ok"], rc["settled"]
    assert rc["before"]["kind"] == "ok" and rc["after"]["kind"] == "ok", rc
    assert rc["after"]["msg"] == rc["before"]["msg"], rc
    assert len(rc["log"]) == 2, "已结算后迟到的受理段渲染不应再落 pending 图标"


def test_tf_wiring_static():
    """静态接线守阵: mixin 注入 / manifest 装载序 / 顶层声明无撞名 / 标签不抄第二份"""
    app_js = open(_APP_JS, encoding="utf-8").read()
    assert "app.mixin(window.AQB_TRANSFER_FLOW)" in app_js, "app.js 缺 transfer_flow mixin 注入(整块方法消失)"

    # 三份 manifest 装载序: transfer_targets.js(挂载面供给方) < transfer_flow.js < app.js
    for ui in _UI_ALL:
        scripts = _ui_manifest(ui)["scripts"]
        assert "/shared/transfer_flow.js" in scripts, f"{ui} 清单缺 transfer_flow.js"
        assert scripts.index("/shared/transfer_targets.js") < scripts.index("/shared/transfer_flow.js") \
            < scripts.index("/shared/app.js"), f"{ui} 装载序错误(挂载面必须先于消费方)"

    tf = open(_TF_JS, encoding="utf-8").read()
    # classic script 顶层声明共享全局词法环境: 本文件的顶层 const/function 全仓名单在全仓唯一
    names = re.findall(r"^(?:const|function)\s+([A-Za-z_$][\w$]*)", tf, re.M)
    assert names, "transfer_flow.js 未检出顶层声明(守阵提取失效)"
    for other in os.listdir(os.path.join(STATIC_ROOT, "shared")):
        if not other.endswith(".js") or other == "transfer_flow.js" or other.startswith("vendor"):
            continue
        src = open(os.path.join(STATIC_ROOT, "shared", other), encoding="utf-8").read()
        for n in names:
            assert not re.search(rf"^(?:const|function|let|var)\s+{re.escape(n)}\b", src,
                                 re.M), (f"顶层声明撞名: {n} 同时出现在 transfer_flow.js 与 {other}(整文件 SyntaxError)")
    # 字段/类型标签单点在 transfer_targets.js 的 window 挂载面, 本文件不得抄第二份字面量
    for label in ("分享率限制", "做种时长限制", "超级做种", "Transmission(预留)"):
        assert label not in tf, f"transfer_flow.js 硬编码标签 {label}(单点在 transfer_targets.js, 抄第二份必漂移)"
    assert "window.AQB_TRANSFER_FIELDS" in tf and "window.AQB_TRANSFER_TYPE_LABELS" in tf, (
        "transfer_flow.js 未从挂载面取字段/类型标签"
    )
    # 明细走结构化框 _dlgOpen(§08 transferVm, 不新增 tpl 分片); 结算三件套走单点;
    # S2 两段渲染/结算成对共用 settled; 选择增量收口走 _transferPruneSelection
    for needle in (
        "_dlgOpen",
        "dlgActs",
        "recompute",
        "_dlgPrefRead",
        "setRowIcon",
        "waitCmd",
        "_finishToast",
        "/api/transfer/run",
        "_transferRenderAccepted",
        "_transferSettleIcon",
        "后台验证中",
        "_transferPruneSelection",
        "source_delete_failed",
    ):
        assert needle in tf, f"transfer_flow.js 缺 {needle}(四段式/结构化接线断裂)"
    confirm_body = tf[tf.index("async _transferConfirm("):]
    confirm_body = confirm_body[:confirm_body.index("    /* 执行段 + 结算段")]
    assert "_openModal" not in confirm_body, "_transferConfirm 不得再复用旧 _openModal"
    assert "tone: \"danger\"" in confirm_body and "kind: \"count\"" in confirm_body, "D11 tone/hero 漂移"
    # 受理段只在 POST 返回后渲染: pending 图标 SET 不得出现在 this.api(...) 之前
    exec_body = tf[tf.index("async _transferExec("):]
    assert "this.api(\"/api/transfer/run\"" in exec_body
    assert exec_body.index("this._transferRenderAccepted(") > exec_body.index("this.api(\"/api/transfer/run\""), \
        "受理段不得在 POST 之前渲染"
    # 结算只读机器键: 中文键在回执里但前端按 status/code 分流, 不得出现中文取值词
    for bad in ('it["状态"]', 'it["原因"]', 'label === "成功"', 'label === "失败"'):
        assert bad not in exec_body, f"_transferExec 不得读中文状态键/词: {bad}"
    for good in ("it.status", "it.reason", "it.code", "status === \"success\"", "status === \"failed\""):
        assert good in exec_body, f"_transferExec 缺结构化字段: {good}"
    assert "this.clearSelection(" not in exec_body, "结算不得调用 clearSelection 全清选中集"
    assert "this._transferPruneSelection(" in exec_body, "结算须走增量 prune"


def test_tf_backend_no_accept_signal_guard():
    """S2-a 守阵(计划 26-11-27-0530): 后端不推受理信号 / 除 S2 新增 beat 外事件面不增项 / 单写线程纪律不变

    受理段一旦由服务端推, 无论走 cmd 还是 truth 都会被当终结态(onCmdEvent 按 id 无条件
    兑现 + warn 终结 / onTruthEvent 认 truth 即结算), 受理段会提前结算 —— 故后端零推送点
    是本批最高优先级硬约束。终态只经既有 receipt_port -> set_result -> notify("cmd") 覆盖
    同 cmd_id; waitCmd 三态终结语义不改; 不建新事件类型; 回执端口只在主循环 drain 路径收敛。
    """
    webui = os.path.dirname(STATIC_ROOT)
    tr = open(os.path.join(webui, "runtime_transfer.py"), encoding="utf-8").read()
    cmds = open(os.path.join(webui, "runtime_commands.py"), encoding="utf-8").read()
    rt = open(os.path.join(webui, "runtime.py"), encoding="utf-8").read()
    polling = open(os.path.join(STATIC_ROOT, "shared", "polling.js"), encoding="utf-8").read()
    commands_js = open(os.path.join(STATIC_ROOT, "shared", "commands.js"), encoding="utf-8").read()

    # 1. transfer 后端零 notify 推送点(受理信号绝不从服务端进事件面)
    assert "notify(" not in tr, "runtime_transfer.py 出现 notify: 受理段被服务端推出, 会被当终态提前结算"
    # 2. 全 webui 仅 set_result 一处 notify("cmd"), 且在 set_result 函数体内
    hits = []
    for name in os.listdir(webui):
        if not name.endswith(".py"):
            continue
        text = open(os.path.join(webui, name), encoding="utf-8").read()
        hits += [(name, i + 1) for i, line in enumerate(text.splitlines()) if 'notify("cmd"' in line]
    assert len(hits) == 1 and hits[0][0] == "runtime_commands.py", f"notify(cmd) 推送点非唯一: {hits}"
    body = cmds[cmds.index("    def set_result("):]
    body = body[:body.index("\n    def ")]
    assert 'notify("cmd"' in body, "notify(cmd) 不在 set_result 内(终态覆盖单点漂移)"
    # 3. 终态经门面 _transfer_receipt -> set_result 覆盖同 cmd_id
    assert "receipt_port=self._transfer_receipt" in rt and 'self.set_result(cmd_id, "ok", truth=payload)' in rt
    # 4. 事件面清单除 plan 26-12-06-0531 S2 新增 beat 外不增项: 恰为六项, 无受理段事件类型
    evs = re.findall(r'addEventListener\("([^"]+)"', polling)
    assert sorted(evs) == ["beat", "cmd", "errlog", "skip_check", "truth", "ver"], f"事件面清单漂移: {evs}"
    # 5. waitCmd 三态终结语义不改(warn 仍是终结态)
    assert 'r.status === "ok" || r.status === "error" || r.status === "warn"' in commands_js
    # 6. 单一写线程: 回执端口只在 drain 主循环路径收敛, worker 线程只投结果队列
    worker = tr[tr.index("    def _worker_loop("):]
    worker = worker[:worker.index("\n    def ")]
    assert "_receipt_port" not in worker, "worker 线程直写回执端口, 破坏单写线程纪律"
    drain = tr[tr.index("    def drain("):]
    drain = drain[:drain.index("\n    def ")]
    assert "_collect_results" in drain, "回执端口未在 drain 主循环路径收敛"
