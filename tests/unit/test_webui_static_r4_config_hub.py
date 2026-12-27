"""test_webui_static_r4_config_hub 测试计划: 存量评审 R4 static 主题清池 P06 —— config_hub*(tracker/hr/tm)域
1 修复回归 + 3 node 电池(R5#154 修复; R5#172/173/174 补测)

## 测试计划(每个测试函数一条)
- test_r4_tm_shutdown_rollback_presence: R5#154 修复回归 —— 「关闭工具」保存失败后的回滚尊重
  磁盘原态: enabled 键盘上本就不存在(默认真)时删键还原(cfgExists 假 + cfgDirty 不翻真),
  不再无条件写 "true" 把多余键留在内存树里(修复前 cfgDirty 凭空翻真, 下次保存把多余键写进
  YAML); 键盘上存在时行为不变(回滚写回 "true"); traffic_source 段整个不存在(被 cfgSetBool
  顺手新建)时回滚连空段一起回收(cfgDelPath 只删叶, 空 {} 残留曾让 cfgDirty 凭空翻真,
  issue 26-11-08-0229 #6); 各场景 shutdownErr 落账、shutting 复位; 确认框迁 danger 结构化骨架
  (_dlgOpen: hero=流量监控工具/警示块列将停止功能, 有脏改动才出第二块一并保存提示)
- test_r4_tracker_search_battery: R5#172(major) —— 站点搜索匹配语义四单点直跑:
  trackerNorm 的 CJK 归一(中文词不折空 —— 「中文搜索直接废掉」事故回归锚)、
  trackerParseQuery 负词/短语/孤立 -/未闭合引号宽容容错/negOnly、trackerRows 序列化兜底
  (名称行恒最前/布尔跳过/数字 String/列表逐项/dict 递归叶子/掩码哨兵跳过/空串与未知键不搜)、
  hubTrackerHits 负词整站排除 + 正词跨行 AND + chip 去重/组序/上限 3/more 计数
- test_r4_hr_site_binding_battery: R5#173 —— HR 站点接入绑定五分支: 显式 tracker 存在=已映射/
  不存在=warn 保存后校验报错/自动绑定唯一命中(精确相等/右向子域/反向子域)/多命中歧义/未绑定,
  endsWith 双向子域匹配正反例(伪装域 hhan.club.evil.com 与前缀粘连 nothhan.club 不命中);
  hrSiteSetEnabled「未配置不写垃圾键」守卫(关+缺键零写/关+有键写 false/开+缺键写 true)与
  hrSiteEnabled 读侧(cfgTruthy 口径)
- test_gtm_cpp_collector_matrix_battery: 评审 E F14 —— 采集服务卡七类状态标记/文字/class、四按钮 disabled 矩阵，
  与 tmCppCollectorAction/tmGtmImport 成功/失败/在飞回执(fetch 打桩)
- test_gtm_cpp_tmload_provider_and_caliber_row_battery: 评审 E r2 F20 —— tmLoad 以 /api/traffic/monitor/status
  载荷打桩, 断言 tm.provider/status 落账并联动 tmCpp()/tmSummary()/采集服务卡, 以及 tmCaliberRow() 返回 caliber 字段项
- test_r4_tm_form_roundtrip_battery: R5#174 —— 工具参数表单往返: tmParams 全 12 键
  normalize->buildPayload 恒等(复合串与裸数值两形态, 「裸数值无损往返」注释承诺)、list 拆分
  (trim/空串/null)/未回显键不发明值/time·size·speed 复合串原样回传(不再 Number() 化)/
  text·int 归一(空串 int 兜 0)/tmNormalizeForm 列表折逗号串、tmPickApplyExe 路径分隔符选择
  (Windows 反斜杠与 POSIX 斜杠 + 尾斜杠剥离)与空名/空路径 no-op

加载口径: config_hub 域经 webui_helpers.bundle_file("config_hub.js") 聚合(根 + hr/tracker/tm
三片段清单序, 与拆分前同一份代码); tm 回滚电池与 hr 绑定电池依赖的 cfg* 读写单点
(cfgSave/cfgSetBool/cfgDelPath/cfgExists/cfgRaw/cfgTrackerNames/cfgSetPath)在 config_editor
bundle(真文件并入)。computed(hubTrackerHits/hubTrackerIndex)经 window.CONFIG_HUB.computed
取出后挂 getter(与真实例取值等价)。_dlgOpen/api/toast 按浏览器契约给桩。无 node 静默跳过
(与既有 node 电池同口径, 不引入 pytest skip)。
"""

import os

from test_webui_static_r4_node_batteries import _assert_battery, _run_probe
from webui_helpers import STATIC_ROOT, bundle_file

_HUB_BUNDLE = bundle_file("config_hub.js")
_EDITOR_BUNDLE = bundle_file("config_editor.js")
_DLGS_BUNDLE = bundle_file("dialogs.js")
_TRAFFIC_CARD_HTML = os.path.join(STATIC_ROOT, "shared", "tpl", "traffic-card.html")

# node v24 的 -e 对「顶层 await + require」报 ERR_AMBIGUOUS_MODULE_SYNTAX: 电池体一律包 IIFE
# (与 P05 config_editor 电池同款包装)。收尾报告 {ok, total, failed} 逐条带断言名
_IIFE_OPEN = "(async () => {\n"
_IIFE_CLOSE = (
    'console.log(JSON.stringify({\n'
    '  ok: checks.filter((c) => c[1]).length, total: checks.length,\n'
    '  failed: checks.filter((c) => !c[1]).map((c) => c[0]),\n'
    '}));\n'
    '})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });'
)

# R5#154 修复回归: tmShutdownTool 保存失败回滚尊重磁盘原态 --------------------------------
_NODE_TM_ROLLBACK_PROBE = _IIFE_OPEN + r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));  // config_editor bundle(cfgSave/SetBool/DelPath/Exists)
eval(fs.readFileSync(process.argv[2], "utf8"));  // config_hub bundle(config_hub_tm.js 的 tmShutdownTool)
const M = Object.assign({}, window.CONFIG_EDITOR.methods, window.CONFIG_HUB.methods);

const PUT_FAIL = async (url, opts) => { if (opts && opts.method === "PUT") throw new Error("2 处配置错误"); return {}; };

function makeVm(tree, apiImpl) {
  const vm = Object.assign({}, M, {
    cfg: {
      tree: JSON.parse(JSON.stringify(tree)), baseline: JSON.stringify(tree),
      schema: null, loading: false, saving: false, error: "", saveError: "",
      trackerKey: null, ruleGroupKey: null, openRuleMeta: {}, openSections: {}, openGroups: {},
      openLists: {}, openCurves: {}, picker: { open: false, groupKey: "", ruleName: "", list: "" },
      chartHover: null,
    },
    tm: { shutting: false, shutdownMsg: "", shutdownErr: "" },
    toasts: [],
    toast(msg, kind) { vm.toasts.push([msg, kind]); },
    async api(url, opts) { return (apiImpl || PUT_FAIL)(url, opts); },
    dlgSpecs: [],
    async _dlgOpen(spec) { vm.dlgSpecs.push(spec); return true; },
  });
  Object.defineProperty(vm, "cfgDirty", {
    get() { return vm.cfg.tree ? JSON.stringify(vm.cfg.tree) !== vm.cfg.baseline : false; },
  });
  return vm;
}
const ENABLED = ["config", "traffic_source", "enabled"];
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);

// (1) 键盘上本就不存在(默认真; traffic_source 段在但没写 enabled —— 盘上真实形态):
//   保存失败回滚必须删键还原, 而不是把 enabled:"true" 留在内存树里
const vm1 = makeVm({ config: { trackers: { A: {} }, traffic_source: { provider: "traffic_monitor" } } });
await vm1.tmShutdownTool();
ok("关闭工具: danger 结构化骨架", vm1.dlgSpecs.length === 1 && vm1.dlgSpecs[0].cls === "confirm" &&
   vm1.dlgSpecs[0].tone === "danger" && vm1.dlgSpecs[0].title === "关闭工具" &&
   vm1.dlgSpecs[0].hero.kind === "name" && vm1.dlgSpecs[0].hero.text === "流量监控工具" &&
   vm1.dlgSpecs[0].ok.text === "关闭工具");
ok("关闭工具: 警示块列将停止功能 + 净树无脏改动块", vm1.dlgSpecs[0].blocks.length === 1 &&
   vm1.dlgSpecs[0].blocks[0].tone === "warn" && vm1.dlgSpecs[0].blocks[0].title === "将停止的功能" &&
   vm1.dlgSpecs[0].blocks[0].note === "" &&
   vm1.dlgSpecs[0].blocks[0].foot.indexOf("开机自启注册不受影响") >= 0 &&
   vm1.dlgSpecs[0].blocks[0].foot.indexOf("启用") >= 0);
ok("保存失败: shutdownErr 落账不谎报成功", vm1.tm.shutdownErr === "保存失败, 未停止工具(可重试)");
ok("保存失败: 不停工具(无 shutdown 成功回执)", vm1.tm.shutdownMsg === "");
ok("回滚后 shutting 复位(finally)", vm1.tm.shutting === false);
ok("键原不存在: 回滚删键(cfgExists 为假, 修复前写 true 必红)", vm1.cfgExists(ENABLED) === false);
ok("键原不存在: cfgDirty 不翻真(内存树回 baseline, 修复前必红)", vm1.cfgDirty === false);
ok("键原不存在: traffic_source 段既有键(provider)不受回滚牵连",
   vm1.cfgRaw(["config", "traffic_source", "provider"]) === "traffic_monitor");

// (2) 键盘上存在(enabled: "true"): 行为不变 —— 回滚写回 "true"
const vm2 = makeVm({ config: { traffic_source: { enabled: "true", provider: "traffic_monitor" } } });
await vm2.tmShutdownTool();
ok("键原存在: 回滚写回 true(原行为保持)", vm2.cfgRaw(ENABLED) === "true");
ok("键原存在: cfgDirty 不翻真", vm2.cfgDirty === false);
ok("键原存在: shutdownErr 同样落账", vm2.tm.shutdownErr.indexOf("保存失败") >= 0);

// (3) 段整个不存在(盘上无 traffic_source 键): cfgSetBool 会顺手新建段, 保存失败回滚删叶后
//   必残留空 {} 容器(cfgDelPath 只删叶) —— 回滚须连空段一起回收(issue 26-11-08-0229 #6)
const vm3 = makeVm({ config: { trackers: { A: {} } } });
await vm3.tmShutdownTool();
ok("段原不存在: 回滚后空段整个回收(cfgExists 为假)", vm3.cfgExists(["config", "traffic_source"]) === false);
ok("段原不存在: cfgDirty 不翻真(修复前空 {} 残留必红)", vm3.cfgDirty === false);
ok("段原不存在: trackers 等既有键不受牵连", vm3.cfgExists(["config", "trackers", "A"]) === true);
ok("段原不存在: shutdownErr 落账", vm3.tm.shutdownErr === "保存失败, 未停止工具(可重试)");

// (4) 有脏改动: 警示块多出「其它未保存改动会一并保存」第二块
const vm4 = makeVm({ config: { trackers: { A: {} } } });
vm4.cfg.tree.config.trackers.A.dirty = 1;   // 制造与 baseline 的分叉 -> cfgDirty 真
await vm4.tmShutdownTool();
ok("有脏改动: 多出第二警示块(一并保存)", vm4.dlgSpecs.length === 1 &&
   vm4.dlgSpecs[0].blocks.length === 2 && vm4.dlgSpecs[0].blocks[1].tone === "warn" &&
   vm4.dlgSpecs[0].blocks[1].title === "其它未保存改动会一并保存" &&
   vm4.dlgSpecs[0].blocks[1].note === "" &&
   vm4.dlgSpecs[0].blocks[1].foot.indexOf("一并保存") >= 0);
""" + "\n" + _IIFE_CLOSE

# R5#172(major): 站点搜索匹配语义四单点 ----------------------------------------------------
_NODE_TRACKER_SEARCH_PROBE = _IIFE_OPEN + r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));  // config_editor bundle(cfgConfig/cfgTrackerNames)
eval(fs.readFileSync(process.argv[2], "utf8"));  // config_hub bundle(tracker 三单点 + hits computed)
const HC = window.CONFIG_HUB.computed;
const M = Object.assign({}, window.CONFIG_EDITOR.methods, window.CONFIG_HUB.methods);

const TRACKERS = {
  "HHan": { domains: ["hhan.club", "www.hhan.club"], tags: ["汉化组"], rules: ["auto-skip"] },
  "Plain": { domains: ["plain.io"], tags: ["eng"], upload_speed_limit: "10MiB/s" },
  "Masked": { domains: ["masked.net"], hr: "********", secret: "notsearchable" },
  "Chip": { tags: ["mx"], domains: ["mx.club", "mx.club"], groups: ["mx2"], remove_tags: ["mx3"], rules: ["mx4"] },
};
const vm = Object.assign({}, M, {
  cfg: { tree: { config: { trackers: TRACKERS } }, trackerQuery: "", trackerKey: null },
});
Object.defineProperty(vm, "hubTrackerIndex", {
  get() { return HC.hubTrackerIndex.call(vm); },
});
const hits = (q) => { vm.cfg.trackerQuery = q; return HC.hubTrackerHits.call(vm); };
const norm = (s) => M.trackerNorm.call(vm, s);
const parse = (q) => M.trackerParseQuery.call(vm, q);
const rows = (name, entry) => M.trackerRows.call(vm, name, entry);
const J = (v) => JSON.stringify(v);
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);

// ---- trackerNorm: CJK 归一(ASCII \W 会把整个中文词折成空格, 中文搜索直接废掉 —— 事故锚) ----
ok("norm: 分隔符折单空格 + 小写", norm("HH.club--Misc") === "hh club misc");
ok("norm: 中文词原样保留(u 标志 [^\\p{L}\\p{N}] 口径)", norm("汉化组") === "汉化组");
ok("norm: 中英混排 CJK 不折空", norm("HH 汉化 v2") === "hh 汉化 v2");

// ---- trackerParseQuery: 负词 / 短语 / 宽容容错 / negOnly ----
ok("parse: 空格分词 = 隐式 AND", J(parse("alpha beta")).includes('"pos":["alpha","beta"]'));
ok("parse: -词 进排除表", J(parse("alpha -beta")) === J({ pos: ["alpha"], neg: ["beta"], negOnly: false }));
ok("parse: 短语整串保留空格", J(parse('"big row"')).includes('"pos":["big row"]'));
ok("parse: -短语 进排除表", J(parse('-"big row"')).includes('"neg":["big row"]'));
ok("parse: 孤立 - 忽略(归一后空串丢弃)", J(parse(" - ")).includes('"pos":[]') && J(parse(" - ")).includes('"neg":[]'));
ok("parse: 未闭合引号宽容容错(内容不丢, 收到行尾)",
   J(parse('alpha "beta gamma')) === J({ pos: ["alpha", "beta", "gamma"], neg: [], negOnly: false }));
ok("parse: 只有负词时 negOnly 置位", parse("-a -b").negOnly === true && parse("a -b").negOnly === false);

// ---- trackerRows: 序列化兜底口径 ----
const r0 = rows("HHan", TRACKERS.HHan);
ok("rows: 名称行恒在最前", r0[0].grp === "名称" && r0[0].raw === "HHan" && r0[0].n === "hhan");
ok("rows: 列表逐项 + 归一", r0.slice(1).some((r) => r.grp === "域名" && r.raw === "hhan.club" && r.n === "hhan club"));
const rMask = rows("Masked", TRACKERS.Masked);
ok("rows: 掩码哨兵整行跳过(R 级值不可搜)", !rMask.some((r) => r.raw === "********" || r.raw.indexOf("*") >= 0));
ok("rows: 表外键不入搜索面(secret/note 不产行)", !rMask.some((r) => r.raw === "notsearchable"));
const rScal = rows("S", { tags: true, upload_speed_limit: 42, groups: ["", "g"], hr: { add_tag: "deep" } });
ok("rows: 布尔跳过(无可读文本)", !rScal.some((r) => r.raw === "true"));
ok("rows: 数字 String() 化", rScal.some((r) => r.grp === "上传限速" && r.raw === "42" && r.n === "42"));
ok("rows: 空串项跳过(不出空 chip), 非空项保留",
   rScal.filter((r) => r.grp === "分组").length === 1 && rScal.some((r) => r.raw === "g"));
ok("rows: dict 递归到叶子(组标签跟随所在键)", rScal.some((r) => r.grp === "H&R" && r.raw === "deep"));

// ---- hubTrackerHits: 负词整站排除 / 正词 AND / chip 组序与上限 ----
ok("hits: 空词不激活", hits("").active === false && hits("").total === 4);
ok("hits: 只有排除词 = negOnly 空结果", (() => { const r = hits("-plain"); return r.active && r.kind === "negOnly" && r.hits.length === 0 && r.total === 4; })());
ok("hits: CJK 正词命中(中文搜索活的)", hits("汉化").hits.map((h) => h.name).join(",") === "HHan");
ok("hits: 正词跨行 AND(名称+标签各中一词才留)", hits("汉化 hhan").hits.length === 1 && hits("汉化 hhan").hits[0].nameHit === true);
ok("hits: 负词整站排除(标签命中也救不回)", hits("汉化 -hhan").hits.length === 0);
ok("hits: 负词排除其余照常(命中名单精确)", J(hits("汉化 -plain").hits.map((h) => h.name)) === J(["HHan"]));
ok("hits: 掩码/表外键的站点按名称仍可搜", hits("masked").hits.length === 1 && hits("notsearchable").hits.length === 0);
const chipHit = hits("mx");
ok("hits: chip 组序(标签<域名<分组)与上限 3",
   chipHit.hits.length === 1 && J(chipHit.hits[0].chips.map((c) => c.grp)) === J(["标签", "域名", "分组"]));
ok("hits: 超限折进 more 计数", chipHit.hits[0].chips.length === 3 && chipHit.hits[0].more === 2);
ok("hits: chip 去重(同组同值只留一条)",
   chipHit.hits[0].chips.filter((c) => c.grp === "域名").length === 1);
ok("hits: 名称行不产 chip, nameHit 独立标记", chipHit.hits[0].nameHit === false);
""" + "\n" + _IIFE_CLOSE

# R5#173: HR 站点接入绑定五分支 + 未配置不写垃圾键守卫 --------------------------------------
_NODE_HR_BINDING_PROBE = _IIFE_OPEN + r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));  // config_editor bundle(cfgRaw/cfgTrackerNames/SetBool/Exists)
eval(fs.readFileSync(process.argv[2], "utf8"));  // config_hub bundle(config_hub_hr.js)
const M = Object.assign({}, window.CONFIG_EDITOR.methods, window.CONFIG_HUB.methods);

const TRACKERS = {
  Uniq: { domains: ["sub.uniq.club"] },     // 右向子域: t.endsWith("." + trackerDomain)
  Exact: { domains: ["exact.club"] },       // 精确相等
  Rev: { domains: ["rev.club"] },           // 反向子域: trackerDomain.endsWith("." + t)
  Amb1: { domains: ["amb.club"] },
  Amb2: { domains: ["amb.club"] },          // 多命中歧义
  Evil: { domains: ["hhan.club.evil.com"] },   // endsWith 反例: 后缀粘连不算
  Noth: { domains: ["nothhan.club"] },         // endsWith 反例: 前缀粘连不算
};
function makeVm(sites) {
  const vm = Object.assign({}, M, {
    cfg: { tree: { config: { trackers: TRACKERS, hr_check: { sites: JSON.parse(JSON.stringify(sites || {})) } } } },
  });
  return vm;
}
const binding = (vm, id, dom) => M.hrSiteBinding.call(vm, { id: id, tracker_domain: dom });
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);

// ---- hrSiteBinding 五分支 ----
const vmE = makeVm({ p_ok: { tracker: "Exact", enabled: "true" }, p_ghost: { tracker: "Ghost" }, p_both: { tracker: "Exact" } });
let b = binding(vmE, "p_ok", "whatever.club");
ok("分支1: 显式 tracker 存在 = 已映射(绿)", b.cls === "" && b.text === "已映射: Exact");
b = binding(vmE, "p_ghost", "whatever.club");
ok("分支2: 显式 tracker 不存在 = warn(保存后校验会报错)", b.cls === "warn" && b.text.indexOf("Ghost 不存在") >= 0);
const vmA = makeVm({});
b = binding(vmA, "p_sub", "uniq.club");
ok("分支3a: 自动绑定唯一命中(右向子域 sub.uniq.club)", b.cls === "" && b.text === "已自动绑定: Uniq（档案默认映射）");
b = binding(vmA, "p_exact", "exact.club");
ok("分支3b: 自动绑定(精确相等)", b.cls === "" && b.text.indexOf("已自动绑定: Exact") >= 0);
b = binding(vmA, "p_rev", "announce.rev.club");
ok("分支3c: 自动绑定(反向子域容错, announce 域 -> 裸域档案)", b.cls === "" && b.text.indexOf("已自动绑定: Rev") >= 0);
b = binding(vmA, "p_amb", "amb.club");
ok("分支4: 多命中歧义 = warn 并点名全部", b.cls === "warn" && b.text.indexOf("歧义") >= 0 &&
   b.text.indexOf("Amb1") >= 0 && b.text.indexOf("Amb2") >= 0);
b = binding(vmA, "p_none", "missing.club");
ok("分支5: 未绑定 = warn 给补配指引", b.cls === "warn" && b.text.indexOf("未绑定") >= 0 && b.text.indexOf("missing.club") >= 0);
b = binding(vmA, "p_spoof", "hhan.club");
ok("endsWith 反例: 伪装域(hhan.club.evil.com)与前缀粘连(nothhan.club)不命中 -> 未绑定",
   b.cls === "warn" && b.text.indexOf("未绑定") >= 0);
b = binding(vmE, "p_both", "amb.club");
ok("显式 tracker 优先于自动查表(歧义域名下仍走已映射)", b.cls === "" && b.text === "已映射: Exact");
const vmT = makeVm({ p_trim: { tracker: "  Exact  " } });
b = binding(vmT, "p_trim", " UNIQ.CLUB ");
ok("归一口径: 显式名 trim / 档案域 trim+小写", b.cls === "" && b.text.indexOf("已映射: Exact") >= 0);

// ---- hrSiteSetEnabled: 未配置不写垃圾键守卫 + hrSiteEnabled 读侧 ----
const vmS = makeVm({ p_on: { enabled: "true" }, p_off: { enabled: "false", note: "keep" } });
ok("读侧: enabled true 为开", M.hrSiteEnabled.call(vmS, "p_on") === true);
ok("读侧: enabled false 为关", M.hrSiteEnabled.call(vmS, "p_off") === false);
ok("读侧: 无条目 = 关", M.hrSiteEnabled.call(vmS, "absent") === false);
M.hrSiteSetEnabled.call(vmS, "fresh", false);
ok("守卫: 关 + 键未配置 = 零写(不产垃圾键)", vmS.cfgExists(["config", "hr_check", "sites", "fresh"]) === false);
M.hrSiteSetEnabled.call(vmS, "p_off", false);
ok("关 + 键已配置 = 写 false", vmS.cfgRaw(["config", "hr_check", "sites", "p_off", "enabled"]) === "false");
ok("关 + 键已配置: 同条目其它键不牵连", vmS.cfgRaw(["config", "hr_check", "sites", "p_off", "note"]) === "keep");
M.hrSiteSetEnabled.call(vmS, "fresh2", true);
ok("开 + 键未配置 = 写 true(启用本来就要落键)", vmS.cfgRaw(["config", "hr_check", "sites", "fresh2", "enabled"]) === "true");
""" + "\n" + _IIFE_CLOSE

# R5#174: 工具参数表单往返(tmNormalizeForm -> tmBuildPayload) -------------------------------
_NODE_TM_FORM_PROBE = _IIFE_OPEN + r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));  // config_editor bundle(cfgSetPath/cfgRaw)
eval(fs.readFileSync(process.argv[2], "utf8"));  // config_hub bundle(config_hub_tm.js)
const M = Object.assign({}, window.CONFIG_EDITOR.methods, window.CONFIG_HUB.methods);

function makeVm() {
  const vm = Object.assign({}, M, {
    cfg: { tree: { config: {} } },
    tm: { form: {}, pick: { open: false, name: "", error: "", path: "" } },
  });
  return vm;
}
const J = (v) => JSON.stringify(v);
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);

const vm = makeVm();
ok("tmParams 全 12 键(键面漂移先红这里)", vm.tmParams().length === 12);
const kinds = {};
for (const p of vm.tmParams()) kinds[p.key] = p.kind;
ok("12 键 kind 面: time5/size2/speed1/text1/int1/list2",
   J(["sample_interval", "flush_interval_s", "lease_ttl_s", "heartbeat_interval_s", "notify_timeout_s"].every((k) => kinds[k] === "time")) &&
   kinds.flush_delta_bytes === "size" && kinds.notify_threshold_bytes === "size" &&
   kinds.sample_rate_warn_bps === "speed" && kinds.http_host === "text" && kinds.http_port === "int" &&
   kinds.adapter_include === "list" && kinds.adapter_exclude === "list");

// 往返恒等(形态1: 工具侧复合串 + 裸 int + 列表) —— normalize -> buildPayload 原样
const TOOL = {
  sample_interval: "5S", flush_delta_bytes: "1MiB", flush_interval_s: "30S",
  notify_threshold_bytes: "100MiB", sample_rate_warn_bps: "1GiB/s",
  http_host: "127.0.0.1", http_port: 0,
  lease_ttl_s: "3M", heartbeat_interval_s: "1M", notify_timeout_s: "3S",
  adapter_include: ["eth[0-9]+", "ETH"], adapter_exclude: ["VPN", "vEth"],
};
vm.tm.form = vm.tmNormalizeForm(TOOL);
ok("往返恒等: 复合串/裸 int/列表 12 键全量", J(vm.tmBuildPayload()) === J(TOOL));

// 往返恒等(形态2: 旧版工具回显裸数值) —— 「裸数值无损往返」是注释明确承诺的语义
const BARE = {
  sample_interval: 5, flush_delta_bytes: 1048576, flush_interval_s: 30,
  notify_threshold_bytes: 104857600, sample_rate_warn_bps: 1073741824,
  http_host: "127.0.0.1", http_port: 0,
  lease_ttl_s: 180, heartbeat_interval_s: 60, notify_timeout_s: 3,
  adapter_include: [], adapter_exclude: [],
};
vm.tm.form = vm.tmNormalizeForm(BARE);
ok("往返恒等: 裸数值无损往返(不再 Number() 化丢单位)", J(vm.tmBuildPayload()) === J(BARE));

// list 拆分: trim / 空串 / null
vm.tm.form = { adapter_include: "a, b,,c" };
ok("list: 逗号拆分 + trim + 空段滤除", J(vm.tmBuildPayload().adapter_include) === J(["a", "b", "c"]));
vm.tm.form = { adapter_include: "" };
ok("list: 空串 -> 空数组(不是 [''])", J(vm.tmBuildPayload().adapter_include) === J([]));
vm.tm.form = { adapter_include: null };
ok("list: null -> 空数组", J(vm.tmBuildPayload().adapter_include) === J([]));

// 未回显键不发明值(丢给工具侧默认)
vm.tm.form = { http_host: "0.0.0.0" };
ok("未回显键不发明值(载荷只含回显过的键)", J(vm.tmBuildPayload()) === J({ http_host: "0.0.0.0" }));

// time/size/speed 复合串原样回传(旧版 Number() 化会 NaN 丢单位)
vm.tm.form = { sample_interval: "30S", flush_delta_bytes: "10MiB", sample_rate_warn_bps: "1GiB/s" };
const outC = vm.tmBuildPayload();
ok("复合串原样回传(不做数值化)", outC.sample_interval === "30S" && outC.flush_delta_bytes === "10MiB" &&
   outC.sample_rate_warn_bps === "1GiB/s");

// text/int 归一: text String() 化与空兜、int Number() 化与空兜 0
vm.tm.form = { http_host: 42, http_port: "8080" };
ok("text 归一 String()/int 归一 Number()", vm.tmBuildPayload().http_host === "42" && vm.tmBuildPayload().http_port === 8080);
vm.tm.form = { http_host: null, http_port: "" };
ok("text 空 -> 空串/int 空 -> 0", vm.tmBuildPayload().http_host === "" && vm.tmBuildPayload().http_port === 0);

// tmNormalizeForm: 列表折逗号串, 其余原样; 空入参 {}
ok("normalize: 列表折逗号串", J(vm.tmNormalizeForm({ a: ["x", "y"], b: "z" })) === J({ a: "x, y", b: "z" }));
ok("normalize: null 入参 -> {}", J(vm.tmNormalizeForm(null)) === J({}));

// tmPickApplyExe: 路径分隔符选择 + 尾斜杠剥离 + 空名/空路径 no-op
const EXE = ["config", "traffic_source", "global_traffic_monitor", "tool_exe"];
vm.tm.pick = { open: true, name: "gtm.exe", error: "", path: "D:\\Tools\\GTM\\" };
vm.tmPickApplyExe();
ok("exe: Windows 分隔符 + 尾斜杠剥离", vm.cfgRaw(EXE) === "D:\\Tools\\GTM\\gtm.exe");
vm.tm.pick = { open: true, name: "gtm", path: "/usr/local/bin" };
vm.tmPickApplyExe();
ok("exe: POSIX 分隔符", vm.cfgRaw(EXE) === "/usr/local/bin/gtm");
const vm2 = makeVm();
vm2.tm.pick = { open: true, name: "", path: "/x" };
vm2.tmPickApplyExe();
vm2.tm.pick = { open: true, name: "g.exe", path: "" };
vm2.tmPickApplyExe();
ok("exe: 空名/空路径 no-op(不写半截路径)", vm2.cfgExists(EXE) === false);
""" + "\n" + _IIFE_CLOSE

# 评审 E F14: gtm-c++ 采集服务卡七类状态标记 + 按钮禁用矩阵 + 两动作回执 ---------------------
_NODE_TM_CPP_MATRIX_PROBE = _IIFE_OPEN + r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));  // config_editor bundle(cfgText/cfgBool)
eval(fs.readFileSync(process.argv[2], "utf8"));  // dialogs bundle(_panelLoad 真身)
eval(fs.readFileSync(process.argv[3], "utf8"));  // config_hub bundle(config_hub_tm.js)
const M = Object.assign({}, window.AQB_DIALOGS.methods, window.CONFIG_EDITOR.methods, window.CONFIG_HUB.methods);
const TPL = fs.readFileSync(process.argv[4], "utf8");
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const J = (v) => JSON.stringify(v);

function makeVm(over) {
  const vm = Object.assign({}, M, {
    cfg: { tree: { config: { traffic_source: { provider: "global_traffic_monitor_cpp", enabled: "true" } } } },
    trafficCaliber: { caliber: "wan", fallback: false, wan_available: true },
    tm: {
      state: "ready", reachable: true, loading: false, version: "1.0.0",
      collectorBusy: false, collectorMsg: "", collectorErr: "",
      importBusy: false, importMsg: "", importErr: "",
      status: null,
    },
    apiCalls: [], tmLoads: 0, apiReply: () => ({}),
    async api(url, opt) {
      vm.apiCalls.push({ url, method: (opt && opt.method) || "GET", body: opt && opt.body });
      const r = vm.apiReply(url, opt);
      if (r && r.__error) throw new Error(r.__error);
      return r;
    },
    async tmLoad() { vm.tmLoads++; },
    toast() {},
  });
  Object.assign(vm.tm, (over && over.tm) || {});
  if (over && over.cfg !== undefined) vm.cfg = over.cfg;
  if (over && over.trafficCaliber !== undefined) vm.trafficCaliber = over.trafficCaliber;
  return vm;
}
function btnDisabled(vm, label) {
  const i = TPL.indexOf(label);
  ok("模板含按钮 " + label, i >= 0);
  const seg = TPL.slice(Math.max(0, i - 400), i);
  const m = seg.match(/:disabled="([^"]+)"/g);
  ok("按钮有 disabled 表达式 " + label, !!m && m.length > 0);
  const expr = m[m.length - 1].slice(':disabled="'.length, -1);
  return new Function("$root", "return (" + expr + ")")(vm);
}

// ---- 状态矩阵: 七类标记文字 / class / 四按钮禁用条件 ----
// (1) 工具不可达 -> 回落 tmStateText/tmStateClass, 四按钮全禁
const v1 = makeVm({ tm: { reachable: false, state: "not_running" } });
ok("状态1 不可达文字/class 回落", v1.tmCppStateText() === "未运行" && v1.tmCppStateClass() === "off");
ok("状态1 不可达四按钮全禁",
   btnDisabled(v1, "启用（需管理员确认）") === true && btnDisabled(v1, "升级（需管理员确认）") === true &&
   btnDisabled(v1, "卸载（需管理员确认）") === true && btnDisabled(v1, "从 GTM 导入") === true);

// (2) 可达但无 collector 段 -> 未安装采集服务, 只允许启用/导入
const v2 = makeVm();
ok("状态2 无 collector 段文字/class", v2.tmCppStateText() === "未安装采集服务" && v2.tmCppStateClass() === "warn");
ok("状态2 无标记", J(v2.tmCppFlags()) === J([]));
ok("状态2 启用/导入放行, 升级/卸载禁用",
   btnDisabled(v2, "启用（需管理员确认）") === false && btnDisabled(v2, "升级（需管理员确认）") === true &&
   btnDisabled(v2, "卸载（需管理员确认）") === true && btnDisabled(v2, "从 GTM 导入") === false);

// (3) 已安装运行中 -> ok 绿灯, 四按钮全开
const v3 = makeVm({ tm: { status: { collector: { installed: true, running: true, version: "1.0.0" } } } });
ok("状态3 已安装运行中文字/class", v3.tmCppStateText() === "已安装运行中" && v3.tmCppStateClass() === "ok");
ok("状态3 四按钮全开",
   btnDisabled(v3, "启用（需管理员确认）") === false && btnDisabled(v3, "升级（需管理员确认）") === false &&
   btnDisabled(v3, "卸载（需管理员确认）") === false && btnDisabled(v3, "从 GTM 导入") === false);

// (4) 已安装服务已停止 -> warn 灯
const v4 = makeVm({ tm: { status: { collector: { installed: true, running: false, version: "1.0.0" } } } });
ok("状态4 服务已停止文字/class", v4.tmCppStateText() === "服务已停止" && v4.tmCppStateClass() === "warn");

// (5) 有新版本待升级(仅版本不一致时出标记)
const v5 = makeVm({ tm: { status: { collector: { installed: true, running: true, version: "1.1.0" }, wan_available: true } } });
ok("状态5 新版本标记", J(v5.tmCppFlags()) === J(["有新版本待升级"]));
const v5b = makeVm({ tm: { status: { installed: false, version: "1.1.0" } } });
ok("状态5 未安装不打新版本标记", J(v5b.tmCppFlags()) === J([]));

// (6) 当前按总量口径: 配置口径 total 或明确无公网 wan_available=false
const v6a = makeVm({ trafficCaliber: { caliber: "total", fallback: false, wan_available: null } });
ok("状态6a 配置 total 标记", J(v6a.tmCppFlags()) === J(["当前按总量口径"]));
const v6b = makeVm({ tm: { status: { wan_available: false } } });
ok("状态6b 明确无公网标记", J(v6b.tmCppFlags()) === J(["当前按总量口径"]));
const v6c = makeVm({ tm: { status: { wan_available: null } } });
ok("状态6c wan_available=null 不误报", J(v6c.tmCppFlags()) === J([]));

// (7) 当日有缺口 + 上次操作失败
const v7a = makeVm({ tm: { status: { gap_count: 3 } } });
ok("状态7a 当日有缺口标记", J(v7a.tmCppFlags()) === J(["当日有缺口"]));
const v7b = makeVm({ tm: { status: { collector: { installed: true, last_action_result: "failed" } } } });
ok("状态7b last_action_result=failed 标记", J(v7b.tmCppFlags()) === J(["上次操作失败"]));
const v7c = makeVm({ tm: { status: { collector: { installed: true, last_action_error: "拒绝" } } } });
ok("状态7c last_action_error 标记", J(v7c.tmCppFlags()) === J(["上次操作失败"]));
const v7d = makeVm({
  tm: { status: { gap_count: 1, collector: { installed: true, version: "1.1.0", last_action_result: "failed" } } },
  trafficCaliber: { caliber: "total" },
});
ok("状态7d 多标记组合顺序", J(v7d.tmCppFlags()) === J(["有新版本待升级", "当前按总量口径", "当日有缺口", "上次操作失败"]));
// 来源总开关关 / 在飞中 -> 按模板表达式禁用
const vOff = makeVm({ cfg: { tree: { config: { traffic_source: { provider: "global_traffic_monitor_cpp", enabled: "false" } } } } });
ok("来源总开关关: 启用禁用", btnDisabled(vOff, "启用（需管理员确认）") === true);
const vBusy = makeVm({ tm: { collectorBusy: true, importBusy: true, status: { installed: true, running: true } } });
ok("在飞中: 四按钮全禁",
   btnDisabled(vBusy, "启用（需管理员确认）") === true && btnDisabled(vBusy, "升级（需管理员确认）") === true &&
   btnDisabled(vBusy, "卸载（需管理员确认）") === true && btnDisabled(vBusy, "从 GTM 导入") === true);
ok("管理员提示逐动作", v3.tmCppAdminTip("install").includes("启用") &&
   v3.tmCppAdminTip("upgrade").includes("升级") && v3.tmCppAdminTip("uninstall").includes("卸载"));

// ---- tmCppCollectorAction: 成功 / 拒绝 / 在飞 ----
const vAct = makeVm();
vAct.apiReply = () => ({ status: "accepted" });
await vAct.tmCppCollectorAction("install");
ok("collectorAction 成功: 202 回执文案 + POST 载荷 + tmLoad",
   vAct.tm.collectorMsg === "已提交，等待管理员确认" && vAct.tm.collectorErr === "" &&
   vAct.tm.collectorBusy === false && vAct.tmLoads === 1 &&
   vAct.apiCalls.length === 1 && vAct.apiCalls[0].url === "/api/traffic/monitor/collector" &&
   vAct.apiCalls[0].method === "POST" && vAct.apiCalls[0].body === '{"action":"install"}');
vAct.tm.collectorBusy = true;
await vAct.tmCppCollectorAction("upgrade");
ok("collectorAction 在飞: 零投递", vAct.apiCalls.length === 1);
vAct.tm.collectorBusy = false;
vAct.apiReply = () => ({ __error: "平台不支持" });
await vAct.tmCppCollectorAction("uninstall");
ok("collectorAction 失败: collectorErr 落账 + busy 复位",
   vAct.tm.collectorErr === "平台不支持" && vAct.tm.collectorMsg === "" && vAct.tm.collectorBusy === false);

// ---- tmGtmImport: 成功有天数 / 成功无天数 / 失败 / 在飞 ----
const vImp = makeVm();
vImp.apiReply = () => ({ added_days: 3 });
await vImp.tmGtmImport();
ok("tmGtmImport 成功: 导入天数文案 + POST {} + tmLoad",
   vImp.tm.importMsg === "已导入 3 天" && vImp.tm.importErr === "" && vImp.tm.importBusy === false &&
   vImp.tmLoads === 1 && vImp.apiCalls.length === 1 && vImp.apiCalls[0].url === "/api/traffic/monitor/import" &&
   vImp.apiCalls[0].method === "POST" && vImp.apiCalls[0].body === "{}");
vImp.apiReply = () => ({});
await vImp.tmGtmImport();
ok("tmGtmImport 成功无天数: 兜底文案", vImp.tm.importMsg === "已导入");
vImp.tm.importBusy = true;
await vImp.tmGtmImport();
ok("tmGtmImport 在飞: 零投递", vImp.apiCalls.length === 2);
vImp.tm.importBusy = false;
vImp.apiReply = () => ({ __error: "工具返回 400" });
await vImp.tmGtmImport();
ok("tmGtmImport 失败: importErr 落账 + busy 复位",
   vImp.tm.importErr === "工具返回 400" && vImp.tm.importMsg === "" && vImp.tm.importBusy === false);
""" + "\n" + _IIFE_CLOSE


def test_r4_tm_shutdown_rollback_presence():
    """R5#154 修复回归: 关闭工具保存失败回滚尊重磁盘原态(键缺失删键还原, cfgDirty 不翻真)"""
    report = _run_probe(_NODE_TM_ROLLBACK_PROBE, _EDITOR_BUNDLE, _HUB_BUNDLE)
    _assert_battery(report, "tm 关闭工具回滚电池")


def test_r4_tracker_search_battery():
    """R5#172(major): 站点搜索四单点真跑(norm CJK/parse 负词短语/rows 兜底/hits 排除 AND chip)"""
    report = _run_probe(_NODE_TRACKER_SEARCH_PROBE, _EDITOR_BUNDLE, _HUB_BUNDLE)
    _assert_battery(report, "站点搜索语义电池")


def test_r4_hr_site_binding_battery():
    """R5#173: HR 站点接入绑定五分支(显式/自动唯一/歧义/未绑定 + 子域双向正反例) + 垃圾键守卫"""
    report = _run_probe(_NODE_HR_BINDING_PROBE, _EDITOR_BUNDLE, _HUB_BUNDLE)
    _assert_battery(report, "HR 站点接入绑定电池")


def test_r4_tm_form_roundtrip_battery():
    """R5#174: 工具参数表单往返(12 键恒等/裸数值无损/list 拆分/复合串原样/路径分隔符)"""
    report = _run_probe(_NODE_TM_FORM_PROBE, _EDITOR_BUNDLE, _HUB_BUNDLE)
    _assert_battery(report, "工具参数表单往返电池")


def test_gtm_cpp_collector_matrix_battery():
    """评审 E F14: 采集服务卡七类状态标记/按钮禁用矩阵 + 两个代理动作成功失败回执"""
    report = _run_probe(_NODE_TM_CPP_MATRIX_PROBE, _EDITOR_BUNDLE, _DLGS_BUNDLE, _HUB_BUNDLE, _TRAFFIC_CARD_HTML)
    _assert_battery(report, "采集服务卡状态矩阵电池")


# 评审 E r2 F20: tmLoad 回填 provider/status 联动 tmCpp/tmSummary + tmCaliberRow ---------------------
_NODE_TM_CPP_LOAD_PROBE = _IIFE_OPEN + r"""
const fs = require("fs");
global.window = {};
eval(fs.readFileSync(process.argv[1], "utf8"));  // config_editor bundle
eval(fs.readFileSync(process.argv[2], "utf8"));  // dialogs bundle(_panelLoad 真身)
eval(fs.readFileSync(process.argv[3], "utf8"));  // config_hub bundle(config_hub_tm.js)
const M = Object.assign({}, window.AQB_DIALOGS.methods, window.CONFIG_EDITOR.methods, window.CONFIG_HUB.methods);
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const J = (v) => JSON.stringify(v);

const CALIBER_FIELD = { key: "caliber", label: "流量口径", kind: "enum", default: "wan" };
function makeVm(provider, withCaliber) {
  const fields = [
    { key: "enabled", label: "启用", kind: "bool" },
    { key: "refresh_interval", label: "刷新间隔", kind: "time" },
  ];
  if (withCaliber !== false) fields.push(CALIBER_FIELD);
  const vm = Object.assign({}, M, {
    cfg: {
      tree: {
        config: {
          traffic_source: { provider: provider, enabled: "true" },
          global_speed_limit_curve: { curves: [{}] },
        },
      },
      schema: { groups: [{ key: "traffic_limit", fields: [{ key: "traffic_source", fields: fields }] }] },
      loading: false, saving: false, error: "", saveError: "",
      trackerKey: null, ruleGroupKey: null, openRuleMeta: {}, openSections: {}, openGroups: {},
      openLists: {}, openCurves: {}, picker: { open: false, groupKey: "", ruleName: "", list: "" },
      chartHover: null,
    },
    tm: {
      loading: false, loaded: false, error: "", provider: "", state: "not_running", reachable: false,
      status: null, version: "",
    },
    apiCalls: [], apiReply: () => ({}),
    async api(url, opt) {
      vm.apiCalls.push({ url: url, method: (opt && opt.method) || "GET" });
      return vm.apiReply(url, opt);
    },
    toast() {},
  });
  return vm;
}

const collector = { installed: true, running: true, version: "1.0.0" };
const cppStatus = {
  enabled: true, provider: "global_traffic_monitor_cpp", state: "ready", reachable: true,
  tool_url: "http://127.0.0.1:23456", token_path: "C:/tmp/token", version: "1.0.0",
  pid: 42, data_dir: "C:/tmp/data", autostart_registered: false, autostart_error: null,
  error: "", retry_s: 0, claim_note: null,
  status: { collector: collector, wan_available: true, gap_count: 0, config: { tool_dir: "C:/tmp" } },
};

const v = makeVm("global_traffic_monitor_cpp");
v.apiReply = () => cppStatus;
await v.tmLoad();
ok("tmLoad 请求 status 端点", v.apiCalls.length === 1 && v.apiCalls[0].url === "/api/traffic/monitor/status");
ok("tmLoad 落账 provider/enabled/state/reachable/version",
   v.tm.provider === "global_traffic_monitor_cpp" && v.tm.enabled === true &&
   v.tm.state === "ready" && v.tm.reachable === true && v.tm.version === "1.0.0");
ok("tmLoad 落账 tool_url/token_path/status/loaded",
   v.tm.toolUrl === "http://127.0.0.1:23456" && v.tm.tokenPath === "C:/tmp/token" &&
   v.tm.status === cppStatus.status && v.tm.loaded === true);
ok("tmLoad 联动 tmCpp()/tmSummary()/采集服务卡",
   v.tmCpp() === true && v.tmSummary().includes("整机流量监视器 C++") &&
   v.tmCppCollector() === collector && v.tmCppStateText() === "已安装运行中" && v.tmCppStateClass() === "ok");

const calRow = v.tmCaliberRow();
ok("tmCaliberRow 返回 caliber 字段项",
   !!calRow && calRow.type === "field" && calRow.field === CALIBER_FIELD &&
   J(calRow.path) === J(["config", "traffic_source", "caliber"]) &&
   J(calRow.owner) === J(["config", "traffic_source"]) && calRow.depth === 0);
ok("tmCaliberRow 无 caliber 字段返回 null", makeVm("global_traffic_monitor", false).tmCaliberRow() === null);

// 切回旧 gtm: tm.provider 与 tmSummary 随之回落
const vOld = makeVm("global_traffic_monitor");
vOld.apiReply = () => Object.assign({}, cppStatus, { provider: "global_traffic_monitor" });
await vOld.tmLoad();
ok("tmLoad 旧 gtm provider 回落", vOld.tm.provider === "global_traffic_monitor" &&
   vOld.tmCpp() === false && vOld.tmSummary().includes("整机流量监视器") &&
   !vOld.tmSummary().includes("C++"));
""" + "\n" + _IIFE_CLOSE


def test_gtm_cpp_tmload_provider_and_caliber_row_battery():
    """评审 E r2 F20: tmLoad 回填 provider/status 联动 tmCpp()/tmSummary() + tmCaliberRow()"""
    report = _run_probe(_NODE_TM_CPP_LOAD_PROBE, _EDITOR_BUNDLE, _DLGS_BUNDLE, _HUB_BUNDLE)
    _assert_battery(report, "tmLoad provider 与口径字段电池")
