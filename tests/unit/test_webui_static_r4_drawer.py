"""test_webui_static_r4_drawer 测试计划: 存量评审 R4 static 主题清池 P07 —— 抽屉交互域 + 共享行为电池
3 修复回归(R5#60/61/62) + 5 补测电池(R5#56/145/69/68/148)

## 测试计划(每个测试函数一条)
- test_r4_share_limits_sentinel: R5#60(major) 修复回归 —— editShareLimits 哨兵契约与后端
  commands_limit.py::_cmd_set_share_limits 对齐(-2=用全局, -1=不限制): 输入 -2 三维原样透传
  (ratio_limit/seeding_time_limit/inactive_seeding_time_limit)、其它值透传原值(小时 x3600 转
  秒)、校验域 [-2, 0..] 之外(-1/-3/非数字)拒收且零投递、空输入 = 不修改零投递。S4 迁结构化
  骨架后文案钉在 lead + 三字段 help(各写 -2 = 恢复全局默认)、rule=global/hours/hours,
  全框不再出现 -1; 取消零投递
- test_r4_drawer_del_receipt_close: R5#61 修复回归 + 26-12-12-1431 §3.8 —— drawerDel 按删除回执 ok
  收口且只收「仍是同一 hash」的抽屉: 回执 ok+hash 未变(主轮询未落地)必收、期间换目标不收、
  失败不收、已关不收、memberByHash 已移除也收; _deleteFlow 回执按 code 分三档
  (partial_group / missing / 通用 error), 失败不清选择、成功恰好清一次, 文案不重复
- test_r4_deco_fingerprint_pair: R5#56 —— 组行装饰记忆化指纹对 build->hit 往返: 未脏行必命中、
  fp 长度不变量(n*9+3)、逐槽必失配(kind/size/category/site/tags 引用/site_alert/site_alert_msg/
  site_provisional/成员 relocate 签名字段/首成员 save_path/members 引用/成员数增减/组 relocate 签名)、
  失配后恢复原值复命中(逐槽值比对而非一次性)、重算回填后的新指纹对往返命中、
  无 relocate 字段与空成员组边界
- test_r4_delete_details_rows: R5#145 + 计划 26-12-12-1431 §3.1/3.5/3.7 + review F5/F6 —— 删除框:
  _hrRiskOf/_deleteView(hero/meta/chips) + 交互状态机(禁删/解禁/再禁、优先级、锁三态)
  + _delExpandHashes 真实算法(并集/已选排除/virtual 豁免/去重)
  + 排版纯函数与模板出口(_delWbr/_delMid/chips 两态/标题文案)
- test_r4_relocate_confirm_rows: R5#69 + 26-12-02-0054 S3 + 26-12-04-0004 S4 ——
  _relocateConfirmRows 纯函数(目录别名「未来种子」分支/非别名分支/未知 form 回落/reasons 以
  "; " 拼接/notes 取首个/多项 #n 前缀/cls 过滤/空结果空表; link_path 非空才渲染「实际建链
  位置」行显示 link_path -> link_target, 空则回退两根显示) + submitMoveDialog confirm 回路桩驱动(首投递 "confirm" ->
  收设定位置框 -> 确认框 true -> confirm=true 重发; 取消 -> 不重发带原路径重开; 再 confirm 仍
  "confirm" -> warn + 重开; 一次成功不经确认框; 批量走 _bulkEditPost; 空路径拒发) + 探测受理
  "probing" -> 收框开探测中模态(progress 结构化单钮「关闭窗口(后台继续)」/定性文案)、经 dlgOk
  -> dlgActs.onOk 点关闭钮保留收口人
  只清旗标不撤待续零后端请求, Esc/替换仍撤待续; 晚到 ok 收口、晚到 error 两层失败窗按 reason
  文案分流 fs/env 并给三路径; F1(major) 晚到 ok+
  confirm>0 先读 confirm 桶走确认回路(确认带 confirm=true 重发/取消留提示/闭包丢失用回执
  hashes+target 兜底 bulk 重发)、confirm=0 才成功 toast + 刷新抽屉
- test_r4_skip_check_structured_six_states: S2-C 批 A —— 跳检六态结构化视图逐字段(busy/全 ok/
  混合/force-only/blocked/降级) + 危险项勾选经 dlgActs.recompute 重算文案与禁用且不结算 Promise
  + 提交端点三取值(混合未勾选直接确认只送 ok 子集且 force=false/勾选走全量 force/全 ok 无 force)
  + seq 代际与 modal 身份戳双守卫
- test_r4_relocate_gate_structured: S2-C 批 A —— 迁移方式确认两分支(目录别名警示块/现有文件
  说明块)逐字段 + lead 单点 + 目标明细沿用 _relocateConfirmRows + 取消经 dlgActs.onCancel 回
  设定位置框带原路径、确认零重开、无明细不弹框
- test_r4_partial_move_expand_structured: S2-C 批 A —— 部分组移动默认不补全、error 部分组块
  逐组已选 x/y、expand 左钮补全/撤销逐字段重算(hero 变大/ok 块/左钮与确认文案)与选中集同步、
  取消回设定位置框带原路径、聚合缺失静默直发、单种子补全清 moveSingleHash 切 bulk 提交通道
  且撤销/取消还原
- test_r4_relocate_probe_continuation_dispatch: 26-12-02-0054 S3 —— commands.js onCmdEvent
  按 cmd_id 的跨 waitCmd 待续分派: warn 不提前收口/异 id 不误收/终态一次性消费/二次写丢弃/
  waiter 与待续并存各兑现一次/取消后晚到事件丢弃
- test_r4_drawer_clamp_height: R5#68 —— _drawerClampHeight 三组边界: 240 下界(px<240 提到
  240)/70vh 上界(px>max 压到 max, max=round(vh*0.7))/极小视口(70vh<240 时 min=max, px 双向
  夹到同一值) + 取整(落盘值不带亚像素尾数)
- test_r4_relocate_chain_popover: R5#148 —— 迁移路径链浮窗行为(vm 桩): relChainOpen 开/同 hash
  再开即关(翻转, 焦点回落触发钮)/关后再开重开、换 hash 重开 seq 单调自增、A 慢响应落袋不
  覆写 B(seq 代际守卫: data/loading/hash 全保 B)、关闭后响应不落袋(open 守卫)、relChainPlace
  四向定位(锚下方/左越界夹取/右越界夹取/下方放得下不翻面/极矮视口翻上方/无锚居中/关着零
  写入)、滚动即关(capture 监听; 浮窗内部滚动与浮窗自身不关)、resize 即关、relChainRefresh
  loading 中不重取 + 带 refresh=1
- test_r4_emptyhost_deadvar_gone: R5#62 —— emptyHost 死变量(赋值后零读者, 全仓 grep 证)删除后
  不回潮; 换代守卫注释与现状对齐(_dtUnmountOne 摘桥路径兜住, 不再声称未实现的「old 空必换代」);
  现行换代判据(同 seg 锚元素被换)保持原样

加载口径: drawer 域经 webui_helpers.bundle_file("drawer.js") 聚合(根 + files/general/rows 三片段
清单序); delete_flow.js/decorate.js 单文件直接 eval; relocate_chain.js 走 vm 沙箱(与既有
test_webui_relocate_chain.py 同式)。app.js 常量 L10N_GROUP 由电池自给(值 "辅种", 与 app.js 单点
一致)。confirmDialog/api/waitCmd/toast/closeDrawer 等按浏览器契约给桩。无 node 静默跳过
(与既有 node 电池同口径, 不引入 pytest skip)。
"""

import json
import os
import shutil
import subprocess

from webui_helpers import STATIC_ROOT, bundle_file, read_shared


def _run_probe(probe, *args):
    """跑一个 node 电池: 无 node 静默跳过(返回 None); 输出末行必须是 {ok, total, failed} JSON"""
    node = shutil.which("node")
    if not node:
        return None
    proc = subprocess.run(
        [node, "-e", probe, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"node 电池跑挂: {proc.stderr.strip()}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _assert_battery(report, what):
    assert report is not None, "无 node: 本电池静默跳过(与既有电池同口径)"
    assert report["failed"] == [], f"{what} {report['ok']}/{report['total']} 过, 失败: {report['failed']}"


def _shared_path(name):
    return os.path.join(STATIC_ROOT, "shared", name)


# R5#60(major) 修复回归: editShareLimits 哨兵 -2(与 commands_limit.py -1/-2 语义对齐) ----------
_NODE_SHARE_LIMITS_PROBE = r"""
const fs = require("fs");
global.window = { AQB_DRAWER_TPL_REG: { helpers: {} } };
const src = fs.readFileSync(process.argv[1], "utf8");
eval(src + "\n;globalThis.__W2__ = window.AQB_DRAWER;");
const DM = globalThis.__W2__.methods;

const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);

// 桩: _editDetail 给详情, _dlgOpen(S4 结构化骨架)回放字段值并留档, _editPost 记录投递载荷
const mkCtx = (res) => {
  const c = Object.assign({}, DM, {
    menu: { hash: "H1", visible: true },
    drawer: { open: false, hash: "H1", detail: null },
    opened: [], posts: [], toasts: [],
  });
  c._editDetail = async () => null;
  c._dlgOpen = async (spec) => { c.opened.push(spec); return res; };
  c.toast = (title, kind, ms, opts) => c.toasts.push({ msg: title + ((opts && opts.detail) || ""), title, detail: (opts && opts.detail) || "", kind });
  c._editPost = async (hash, action, body, okText) => { c.posts.push({ hash, action, body, okText }); return true; };
  return c;
};
const warnOf = (c) => c.toasts.filter((t) => t.kind === "warn").map((t) => t.msg).join(" | ");

(async () => {
  // 1. 输入 -2 三维: 透传 -2(用全局), 不再有任何哨兵改写
  let c = mkCtx({ ratio: "-2", time: "-2", inactive: "-2" });
  await c.editShareLimits();
  ok("输入 -2 三维透传 -2(回执语义=用全局, 不再写 -1 永不限制)",
     c.posts.length === 1 && JSON.stringify(c.posts[0].body) === JSON.stringify({
       ratio_limit: -2, seeding_time_limit: -2, inactive_seeding_time_limit: -2 }));
  ok("投递端点与目标正确", c.posts[0].action === "share-limits" && c.posts[0].hash === "H1");
  ok("输入 -2 无校验告警", warnOf(c) === "");

  // 2. 其它值透传原值: 小时 x3600 转秒, 分享率原值
  c = mkCtx({ ratio: "1.5", time: "24", inactive: "0" });
  await c.editShareLimits();
  ok("常规值透传原值(1.5 / 24h=86400s / 0 原样)",
     c.posts.length === 1 && JSON.stringify(c.posts[0].body) === JSON.stringify({
       ratio_limit: 1.5, seeding_time_limit: 86400, inactive_seeding_time_limit: 0 }));

  // 3. 混合: 空 = 不修改, -2 哨兵只落在有值维度
  c = mkCtx({ ratio: "", time: "-2", inactive: "3.5" });
  await c.editShareLimits();
  ok("空维度不投递, -2 只落在有值维度(3.5h=12600s)",
     c.posts.length === 1 && JSON.stringify(c.posts[0].body) === JSON.stringify({
       seeding_time_limit: -2, inactive_seeding_time_limit: 12600 }));

  // 4. 校验域 [-2, 0..] 之外拒收(照现行校验形态: 负数只放行 -2): 零投递 + warn
  for (const [field, val, re] of [
    ["ratio", "-1", /分享率无效.*-2/], ["ratio", "-3", /分享率无效/],
    ["time", "-1", /时长无效.*-2/], ["inactive", "abc", /时长无效/],
  ]) {
    c = mkCtx({ ratio: "", time: "", inactive: "", [field]: val });
    await c.editShareLimits();
    ok(`域外值拒收: ${field}=${val}(零投递 + 文案钉 -2)`, c.posts.length === 0 && re.test(warnOf(c)));
  }

  // 5. 全空 = 不修改: 零投递
  c = mkCtx({ ratio: "", time: "", inactive: "" });
  await c.editShareLimits();
  ok("全空输入零投递(未作修改提示)", c.posts.length === 0 && /未作修改/.test(c.toasts.map((t) => t.msg).join("|")));

  // 6. 结构化字段文案钉 -2(S4: 旧 body 句子迁到 lead, 三字段 "-2 = 恢复全局默认" 落在 help)
  c = mkCtx(null);
  await c.editShareLimits();
  const spec = c.opened[0];
  ok("表单 lead 写清停止做种, 三字段 help 各钉 -2 = 恢复全局默认",
     spec && spec.cls === "form" && spec.lead === "达到任一限制后该种子将停止做种。" &&
     spec.fields.length === 3 && spec.fields.every((f) => f.help === "-2 = 恢复全局默认"));
  ok("三字段 rule 齐全(global/hours/hours), 全框不再出现 -1",
     spec && spec.fields.map((f) => f.rule).join(",") === "global,hours,hours" &&
     [spec.title, spec.lead, ...spec.fields.flatMap((f) => [f.label, f.unit, f.placeholder, f.help])]
       .join("|").indexOf("-1") < 0);

  // 7. 取消(res=null): 零投递
  c = mkCtx(null);
  await c.editShareLimits();
  ok("取消零投递", c.posts.length === 0);
})().then(() => {
  console.log(JSON.stringify({
    ok: checks.filter((x) => x[1]).length, total: checks.length,
    failed: checks.filter((x) => !x[1]).map((x) => x[0]),
  }));
}).catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""

# R5#61 修复回归: drawerDel 按删除回执 ok 收口(竞态判据退役) ---------------------------------
_NODE_DRAWER_DEL_PROBE = r"""
const fs = require("fs");
global.window = { AQB_DRAWER_TPL_REG: { helpers: {} } };
global.L10N_GROUP = "辅种";   // app.js 单点(电池自给)
const srcDrawer = fs.readFileSync(process.argv[1], "utf8");
eval(srcDrawer + "\n;globalThis.__W2__ = window.AQB_DRAWER;");
const srcDel = fs.readFileSync(process.argv[2], "utf8");
eval(srcDel + "\n;globalThis.__W3__ = window.AQB_DELETE;");
const DM = globalThis.__W2__.methods;
const DE = globalThis.__W3__.methods;

const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const settle = async (n = 6) => { for (let i = 0; i < n; i++) await new Promise((r) => setTimeout(r, 0)); };

/* 桩: memberByHash 是 Map(轮询每 1.5~3s 才落地; 桩静态 = 钉「回执后成员仍在」的竞态形态)。
 * _confirmDelete 回放确认结果, waitCmd 回放聚合回执, closeDrawer 记次。 */
const mkCtx = ({ confirm = {}, receipt = {}, known = ["H1"], apiFail = false,
                singles = [{ hash: "H1", name: "种子甲" }] } = {}) => {
  const c = Object.assign({}, DM, DE, {
    menu: { hash: "", visible: false },
    drawer: { open: true, hash: "H1", detail: null },
    memberByHash: new Map(known.map((h) => [h, { hash: h, name: "N_" + h }])),
    singles, torrents: [], filteredGroups: [],
    closed: 0, posts: [], toasts: [], cleared: 0,
  });
  c.closeDrawer = () => { c.closed += 1; };
  c.toast = (title, kind, ms, opts) => c.toasts.push({ msg: title + ((opts && opts.detail) || ""), title, detail: (opts && opts.detail) || "", kind });
  c.clearSelection = () => { c.cleared += 1; };
  c._auditScope = () => {};
  c._confirmDelete = async () => confirm;             // {checks:{...}} 或 null(取消)
  c._reannounceAll = async () => true;
  c.reannouncePlan = () => ({ keys: [], hashes: [], skipped: 0 });
  // 站点徽章对齐(删除前置汇报): _deleteFlow 的 job 改 {url, hashes} 形状, 组 job 经
  // commands.js::_jobHashes 展开成员(真机为同实例 mixin, 本电池不自带所以补桩)。
  c._jobHashes = () => ["H1"];
  c.reannounceBlocked = () => false;
  c.selSizeSummaryOf = () => ({ total: 0, occupy: 0 });
  c.fmtSize = (n) => String(n);
  // S2(计划 26-11-11-0820)起 _deleteDetails 消费 selection.js 的部分组谓词; 本电池不加载
  // selection.js, 桩空返回=「无部分组」负例口径(真跑集成见 node_batteries 的删除链部分组行电池);
  // S3 起谓词与聚合(_partialGroupsSummary)成对消费, 桩同给(空聚合 = 不加行, 与桩空谓词同口径)
  c._partialGroupsOf = () => [];
  c._partialGroupsSummary = () => null;
  c.api = async (url, opts) => {
    if (apiFail) throw new Error("boom");
    c.posts.push({ url, body: JSON.parse(opts.body) });
    return { cmd_id: "c1" };
  };
  c.waitCmd = async () => receipt;                     // {ok: ...} 聚合回执
  return c;
};

(async () => {
  const OKCONFIRM = { checks: { reannounce: false, delete_files: false } };

  // 1. 回执 ok + hash 未变 + memberByHash 仍列被删 hash(主轮询未落地) -> 必收(修复前红:
  //    旧判据 !memberByHash.get() 为假 => 不收, 抽屉停在已删种子上)
  let c = mkCtx({ confirm: OKCONFIRM, receipt: { ok: true }, known: ["H1"] });
  c.drawerDel();
  await settle();
  ok("回执 ok+hash 未变 -> 收抽屉(即使 memberByHash 还没落地)", c.closed === 1);
  ok("pending 标志收口复位", c._drawerDeletePending === false);
  ok("bulk 删除载荷齐全", c.posts.length === 1 && c.posts[0].body.action === "delete" &&
     c.posts[0].body.hashes.join() === "H1" && c.posts[0].body.delete_files === false);

  // 2. 回执 ok + 期间用户换了 drawer 目标 -> 不收(判据 hash 必须是调用点捕获的被删 hash)
  c = mkCtx({ confirm: OKCONFIRM, receipt: { ok: true }, known: ["H1"] });
  c.waitCmd = async () => { c.drawer.hash = "H2"; return { ok: true }; };
  c.drawerDel();
  await settle();
  ok("回执 ok+已换目标 -> 不收新目标的抽屉", c.closed === 0 && c.drawer.hash === "H2");

  // 3. 回执失败 -> 不收
  c = mkCtx({ confirm: OKCONFIRM, receipt: { ok: false, error: "qB 拒绝" }, known: ["H1"] });
  c.drawerDel();
  await settle();
  ok("回执失败 -> 不收(且报删除失败)",
     c.closed === 0 && c.toasts.some((t) => t.kind === "error" && /删除失败/.test(t.msg)));

  // 4. 抽屉已关 -> 不收(回执慢于手动关面板)
  c = mkCtx({ confirm: OKCONFIRM, receipt: { ok: true }, known: ["H1"] });
  c.waitCmd = async () => { c.drawer.open = false; return { ok: true }; };
  c.drawerDel();
  await settle();
  ok("回执到达时抽屉已关 -> 不收", c.closed === 0);

  // 5. 回执 ok + memberByHash 已移除(轮询先落地) -> 照样收(判据只认回执, 不读成员表)
  c = mkCtx({ confirm: OKCONFIRM, receipt: { ok: true }, known: [] });
  c.drawerDel();
  await settle();
  ok("回执 ok+成员表已移除 -> 收", c.closed === 1);

  // ---- _deleteFlow 回执契约(delTorrent 的返回来源) ----
  // 6. 用户取消确认框 -> false
  c = mkCtx({ confirm: null, known: ["H1"] });
  ok("取消确认框 -> delTorrent false", await c.delTorrent("H1") === false && c.posts.length === 0);
  // 7. 汇报前置失败 -> false(保守口径不放宽)
  c = mkCtx({ confirm: { checks: { reannounce: true, delete_files: true } }, known: ["H1"] });
  c.reannouncePlan = () => ({ keys: ["g1"], hashes: [], skipped: 0 });
  c._reannounceAll = async () => false;
  ok("汇报前置失败 -> false 零删除投递", await c.delTorrent("H1") === false && c.posts.length === 0);
  // 8. 发送异常 -> false
  c = mkCtx({ confirm: OKCONFIRM, receipt: { ok: true }, known: ["H1"], apiFail: true });
  ok("发送异常 -> false", await c.delTorrent("H1") === false && c.closed === 0);
  // 9. 未知目标(找不到成员) -> falsy
  c = mkCtx({ known: [], singles: [] });
  ok("未知目标 -> falsy 不投递", !(await c.delTorrent("H1")) && c.posts.length === 0);

  // ---- §3.8 回执三档: 只按 code 分流, 不从组名/错误文本猜, 失败一律不清选择 ----
  // 10. 整批被拒: 拒单文本带组名(用户可控), 前端不得靠关键词分流; 结论不说"未完全成功"
  c = mkCtx({ confirm: OKCONFIRM, receipt: { ok: false, code: "partial_group",
              error: "辅种组「Show」还有 1 个成员未包含: 删除文件会破坏共享文件" } });
  await c.delTorrent("H1");
  ok("拒单码 -> 整批未执行文案 + 下一步 + 选择保留",
     c.cleared === 0 && c.toasts.some((t) => t.title === "删除被拒绝（未执行）" &&
       /改「整组一起删除」/.test(t.detail) && !t.detail.includes("请改选整组后重试") &&
       !/未完全成功/.test(t.msg) && !/部分种子可能仍在列表/.test(t.msg)));

  // 11. 部分缺失: N/M 只读 truth, error 文本里的 "2/3" 不得被拿来解析
  c = mkCtx({ confirm: OKCONFIRM, receipt: { ok: false, code: "missing",
              error: "2/3 个种子不存在或已被删除", truth: { deleted: 2, missing: 1 } } });
  await c.delTorrent("H1");
  ok("缺失码 -> 结论只用 truth 的 N/M + 选择保留",
     c.cleared === 0 && c.toasts.some((t) => t.title === "已删除 2 个，1 个不在列表" &&
       /下一轮轮询/.test(t.detail)));

  // 11b. 纯组键缺失(G>0/M=0) -> 不得显示「0 个不在列表」(review F1)
  c = mkCtx({ confirm: OKCONFIRM, receipt: { ok: false, code: "missing",
              error: "1/1 个组不存在或成员为空", truth: { deleted: 1, missing: 0, missing_groups: 1 } } });
  await c.delTorrent("H1");
  ok("缺失码组分支 -> 结论报组数而非 0 个不在列表",
     c.cleared === 0 && c.toasts.some((t) => t.title === "已删除 1 个，1 个组不在列表"));

  // 12. 无码/未知码的 error -> 通用失败档, 不说"未完全成功"
  c = mkCtx({ confirm: OKCONFIRM, receipt: { ok: false, error: "qB 下线（组名含非活跃也不改档）" } });
  await c.delTorrent("H1");
  ok("无码 error -> 通用失败档 + 选择保留",
     c.cleared === 0 && c.toasts.some((t) => t.title === "删除失败" &&
       /种子可能仍在列表/.test(t.detail)));

  // 13. 成功 -> 成功档 + 恰好清一次选择
  c = mkCtx({ confirm: OKCONFIRM, receipt: { ok: true } });
  await c.delTorrent("H1");
  ok("成功档 -> 恰好清一次选择", c.cleared === 1 &&
     c.toasts.some((t) => /^已删除 1 个种子/.test(t.title)));

  // 14. review F5: 用户点了「整组一起删除」后, 补集必须并入 bulk 投递的 hashes
  c = mkCtx({ confirm: { checks: { reannounce: false, delete_files: true } },
              receipt: { ok: true }, known: ["H1", "H2"] });
  c._confirmDelete = async () => {
    c._delExtraHashes = ["H2"];
    return { checks: { reannounce: false, delete_files: true } };
  };
  await c.delTorrent("H1");
  ok("补全态提交 -> bulk hashes 含补入成员",
     c.posts.length === 1 && c.posts[0].body.hashes.slice().sort().join() === "H1,H2");
})().then(() => {
  console.log(JSON.stringify({
    ok: checks.filter((x) => x[1]).length, total: checks.length,
    failed: checks.filter((x) => !x[1]).map((x) => x[0]),
  }));
}).catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""

# R5#56: 组行装饰记忆化指纹对 build->hit 往返 --------------------------------------------------
_NODE_DECO_FP_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
eval(src + "\n;globalThis.__X = { B: _decoFpBuild, H: _decoFpHit };");
const B = globalThis.__X.B;
const H = globalThis.__X.H;

const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);

const mkMember = (over) => Object.assign({
  hash: "h1", kind: "seeding", size: 100, category: "cat", site: "s1",
  tags: ["t1"], site_alert: "", site_alert_msg: "", site_provisional: false,
  relocate: { state: "moving", phase: "watching", job_id: "j1", mover: true, origin: "web",
              alias_kind: "symlink", alias_count: 2, src: "R:/a", dst: "R:/b",
              created_at: 1, armed_at: 2, updated_at: 3, reason: "" },
  save_path: "R:/a",
}, over);
const mkGroup = (members, relocate) => ({ key: "g1", members, relocate: relocate || null });

const m1 = mkMember();
const m2 = mkMember({ hash: "h2", kind: "downloading", size: 200, site: "s2", save_path: "R:/c" });
const g = mkGroup([m1, m2], { state: "mixed", pending: 1, total: 2, job_ids: ["j1"], dst: ["R:/b"], updated_at: 9 });

// 1. 未脏行必命中 + 长度不变量
const fp = B(g);
ok("未脏行 build->hit 命中", H(g, fp) === true);
ok("fp 长度不变量 n*9+3(与 build 槽清单逐字对应)", fp.length === 2 * 9 + 3);

// 2. 逐槽必失配(成员 9 列值槽 + save_path); 每槽配对还原(值槽换引用, relocate 是原地改值
// 槽 —— 签名槽的还原必须写回原字段值, 只还原引用不够)
const relSnap = JSON.parse(JSON.stringify(m1.relocate));
const snap = { kind: m1.kind, size: m1.size, category: m1.category, site: m1.site, tags: m1.tags,
               site_alert: m1.site_alert, site_alert_msg: m1.site_alert_msg,
               site_provisional: m1.site_provisional, save_path: m1.save_path };
const mutAndMiss = (name, fn, undo) => {
  fn();
  const missed = H(g, fp) === false;
  undo();
  ok(name + "(改槽必失配, 还原复命中)", missed && H(g, fp) === true);
};
const setRel = (field, v) => { m1.relocate[field] = v; };
mutAndMiss("槽: kind", () => { m1.kind = "pausedDL"; }, () => { m1.kind = snap.kind; });
mutAndMiss("槽: size", () => { m1.size = 111; }, () => { m1.size = snap.size; });
mutAndMiss("槽: category", () => { m1.category = "cat2"; }, () => { m1.category = snap.category; });
mutAndMiss("槽: site", () => { m1.site = "s9"; }, () => { m1.site = snap.site; });
mutAndMiss("槽: tags 引用(换新数组即失配)", () => { m1.tags = ["t1"]; }, () => { m1.tags = snap.tags; });
mutAndMiss("槽: site_alert", () => { m1.site_alert = "err"; }, () => { m1.site_alert = snap.site_alert; });
mutAndMiss("槽: site_alert_msg", () => { m1.site_alert_msg = "boom"; }, () => { m1.site_alert_msg = snap.site_alert_msg; });
mutAndMiss("槽: site_provisional(基础代压暗, R3 二拍翻假必须触发 delta 重绘)",
           () => { m1.site_provisional = true; }, () => { m1.site_provisional = snap.site_provisional; });
mutAndMiss("槽: 成员 relocate.state(P0 相位推进只改值)",
           () => setRel("state", "done"), () => setRel("state", relSnap.state));
mutAndMiss("槽: 成员 relocate.src(P1 详情段消费)",
           () => setRel("src", "R:/z"), () => setRel("src", relSnap.src));
mutAndMiss("槽: 成员 relocate.armed_at",
           () => setRel("armed_at", 99), () => setRel("armed_at", relSnap.armed_at));
mutAndMiss("槽: 首成员 save_path", () => { m1.save_path = "R:/q"; }, () => { m1.save_path = snap.save_path; });

// 3. 结构面: members 引用 / 成员数增减 / 组 relocate 签名
const membersRef = g.members;
g.members = [m1, m2];
ok("槽: members 引用被换(内容相等也失配, 引用槽)", H(g, fp) === false);
g.members = membersRef;
g.members.push(mkMember({ hash: "h3" }));
ok("成员新增必失配", H(g, fp) === false);
g.members.pop();
g.members.pop();
ok("成员减少必失配", H(g, fp) === false);
g.members.push(m2);
ok("成员还原(引用同前)复命中", H(g, fp) === true);
const rel = g.relocate;
g.relocate = Object.assign({}, rel, { updated_at: 10 });
ok("槽: 组 relocate.updated_at(徽标 title 消费)", H(g, fp) === false);
g.relocate = Object.assign({}, rel, { pending: 5 });
ok("槽: 组 relocate.pending", H(g, fp) === false);
g.relocate = rel;
ok("组 relocate 还原复命中", H(g, fp) === true);

// 4. 重算回填后再往返: 改值 -> 新 fp -> 命中(缓存回填口径)
m1.kind = "error";
const fp2 = B(g);
ok("失配重算后的新指纹对自身往返命中", H(g, fp2) === true && H(g, fp) === false);

// 5. 边界: 无 relocate(签名空串)/空成员组
const gPlain = mkGroup([mkMember({ relocate: undefined })], null);
ok("无 relocate 字段照常往返命中", H(gPlain, B(gPlain)) === true);
const gEmpty = mkGroup([], null);
ok("空成员组往返命中(save_path 槽落 undefined)", H(gEmpty, B(gEmpty)) === true);
console.log(JSON.stringify({
  ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]),
}));
"""

# R5#145 + 计划 26-12-12-1431 §3.1: 删除框视图模型(_hrRiskOf/_deleteView) -----------------
_NODE_DELETE_DETAILS_PROBE = r"""
const fs = require("fs");
global.window = {};
global.L10N_GROUP = "辅种";   // app.js 单点(电池自给)
/* 锁偏好读写走浏览器 localStorage; 电池内用内存桩(_delLockRead/_delLockWrite 的阈值是
 * "on|off|缺键", 与真浏览器行为同形), 沙箱里不碰真存储。 */
const prefStore = {};
global.localStorage = {
  getItem: (k) => (k in prefStore ? prefStore[k] : null),
  setItem: (k, v) => { prefStore[k] = String(v); },
  removeItem: (k) => { delete prefStore[k]; },
};
const src = fs.readFileSync(process.argv[1], "utf8");
eval(src + "\n;globalThis.__W3__ = window.AQB_DELETE;");
const DE = globalThis.__W3__.methods;
const DC = globalThis.__W3__.computed;

const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);

const mkMember = (over) => Object.assign({
  hash: "h1", name: "种子甲", site: "s1", save_path: "R:/a", size: 100,
  hr_safety: "", hr_safety_text: "",
}, over);
const mkCtx = (groups, members, summary) => Object.assign({}, DE, {
  _findGroup: (k) => groups.find((g) => g.key === k) || null,
  memberByHash: new Map(members.map((m) => [m.hash, m])),
  selSizeSummaryOf: () => summary || { total: 300, occupy: 300 },
  fmtSize: (n) => n + "B",
  // _deleteView 消费 selection.js 的部分组谓词; 本电池不加载 selection.js, 桩空返回=「无部分组」
  // 负例口径(真跑集成见 node_batteries 的 test_r4_delete_details_partial_group_row 电池)。
  _partialGroupsOf: () => [],
  _partialGroupsSummary: () => null,
});
const V = (groups, members, summary, keys, hashes, opts) =>
  DE._deleteView.call(mkCtx(groups, members, summary), keys, hashes, opts || {});

// ---- _hrRiskOf: HR_NO_DELETE 只认 danger ----
const c = mkCtx([], [], null);
ok("空目标 -> null(不加风险行)", DE._hrRiskOf.call(c, []) === null);
ok("failed/warning 不点名(HR_NO_DELETE 只认 danger)",
   DE._hrRiskOf.call(c, [mkMember({ hr_safety: "failed", hr_safety_text: "考核未过" }),
                         mkMember({ hash: "h2", hr_safety: "warning", hr_safety_text: "疑似辅种" })]) === null);
let risk = DE._hrRiskOf.call(c, [mkMember({ hr_safety: "danger", hr_safety_text: "考察中" })]);
ok("danger 点名: 计数/来源/名字", risk && risk.count === 1 && risk.srcs === "考察中" && risk.names === "种子甲" && risk.more === "");
risk = DE._hrRiskOf.call(c, [
  mkMember({ hr_safety: "danger", hr_safety_text: "考察中" }),
  mkMember({ hash: "h2", name: "种子乙", site: "s2", hr_safety: "danger", hr_safety_text: "考察中" }),
]);
ok("来源短语去重(同文案只列一次)", risk.srcs === "考察中");
ok("多名字以、拼接", risk.names === "种子甲、种子乙" && risk.count === 2);

// 名字截 3 + more 后缀; 无名回落 hash 前 12
const many = ["甲", "乙", "丙", "丁"].map((n, i) =>
  mkMember({ hash: "hash" + i, name: "种子" + n, hr_safety: "danger", hr_safety_text: "T" + i }));
risk = DE._hrRiskOf.call(c, many);
ok("名字最多列 3 个 + 「 等 4 个」后缀", risk.names === "种子甲、种子乙、种子丙" && risk.more === " 等 4 个");
risk = DE._hrRiskOf.call(c, [mkMember({ hash: "abcdefghij1234", name: "", hr_safety: "danger", hr_safety_text: "T" })]);
ok("无名成员回落 hash 前 12 位", risk.names === "abcdefghij12");

// ---- _deleteView: 三段式视图模型(§3.1) ----
// 单目标: hero 退化成名字; meta 基准; chips 站点/路径去重
const groups = [];
const members = [mkMember()];
let v = V(groups, members, null, [], ["h1"]);
ok("单目标: hero 退化成名字", v.hero.kind === "name" && v.hero.text === "种子甲");
ok("单目标: meta 基准(成员/总大小) + chips 站点/路径",
   v.meta[0] === "1 个种子" && v.meta[1] === "300B" &&
   v.chips.sites.join() === "s1" && v.chips.paths.join() === "R:/a");
ok("occupy==total 无实际占用段", !v.meta.some((s) => s.indexOf("实际占用") === 0));

// 实际占用条件段: occupy<total 才追加(单份文件恒不出现, 故用多目标走 count 分支触发)
v = V(groups, members, { total: 300, occupy: 100 }, [], ["h1", "h2"]);
ok("occupy<total -> meta 含实际占用段", v.meta.some((s) => s === "实际占用 100B"));

// 站点/路径去重; 异值各自成数组; 空集合回落空数组(模板层回落 —)
const two = [mkMember(), mkMember({ hash: "h2", name: "种子乙", site: "s1", save_path: "R:/a" })];
v = V(groups, two, null, [], ["h1", "h2"]);
ok("站点/路径去重(重复值只列一次)",
   v.chips.sites.length === 1 && v.chips.sites[0] === "s1" &&
   v.chips.paths.length === 1 && v.chips.paths[0] === "R:/a");
ok("双目标多 hash 走计数摘要",
   v.hero.kind === "count" && v.hero.text === "2 个种子" &&
   v.meta.some((s) => s === "2 个未归组种子"));
const diff = [mkMember(), mkMember({ hash: "h2", name: "种子乙", site: "s2", save_path: "R:/b" })];
v = V(groups, diff, null, [], ["h1", "h2"]);
ok("异值站点/路径各自成数组", v.chips.sites.join() === "s1,s2" && v.chips.paths.join() === "R:/a,R:/b");
v = V(groups, [mkMember({ site: "", save_path: "" })], null, [], ["h1"]);
ok("空站点/路径 -> chips 空数组(模板层回落 —)",
   v.chips.sites.length === 0 && v.chips.paths.length === 0);

// 组展开: 常规组展到成员; virtual 组取 members[0]; keys/hashes 交叠去重
const gNormal = { key: "g1", members: [mkMember(), mkMember({ hash: "h2", name: "种子乙" })] };
const gVirtual = { key: "u-h9", virtual: true, members: [mkMember({ hash: "h9", name: "虚拟" })] };
const all = [mkMember(), mkMember({ hash: "h2", name: "种子乙" }), mkMember({ hash: "h9", name: "虚拟" })];
v = V([gNormal, gVirtual], all, null, ["g1"], []);
ok("常规组展开到成员级(2 个)", v.meta[0] === "2 个种子");
v = V([gNormal, gVirtual], all, null, ["u-h9"], []);
ok("virtual 组只取 members[0]", v.meta[0] === "1 个种子" && v.hero.text === "虚拟");
v = V([gNormal, gVirtual], all, null, ["g1"], ["h1"]);
ok("keys/hashes 交叠按 hash 去重(仍 2 个)", v.hero.text === "2 个种子");

// 形参形态: keys/hashes + opts 默认值(opts 是交互态袋, 无必填勾选入参)
ok("_deleteView 形参恰 keys/hashes + 默认 opts", DE._deleteView.length === 2);

// ---- 交互状态机(§3.5): 部分组 + 勾文件 -> 删除钮禁用; 补全解禁; 撤销再禁 ----
const pg = { key: "g1", name: "组A", members: [mkMember(), mkMember({ hash: "h2", name: "种子乙" })] };
const sc = mkCtx([pg], pg.members, null);
sc._partialGroupsOf = () => [{ key: "g1", name: "组A", sel: 1, total: 2 }];
sc._delExpandHashes = () => ["h2"];
sc.modal = {
  kind: "delete",
  delCtx: { keys: [], hashes: ["h1"], gap0: 1, gateDisabled: false },
  checks: [
    { key: "reannounce", label: "汇报", checked: true, disabled: false, title: "" },
    { key: "delete_files", label: "文件", checked: false, disabled: false, title: "" },
  ],
  delView: DE._deleteView.call(sc, [], ["h1"], {}),
  delExpanded: false, delChipsOpen: false, okDisabled: false,
};
DE.refreshDelView.call(sc);
ok("部分组未勾文件 -> 删除钮可用 + 左钮不出现",
   sc.modal.okDisabled === false && sc.modal.delView.canExpand === false);
sc.modal.checks[1].checked = true;
DE.refreshDelView.call(sc);
ok("勾文件 -> 删除钮禁用 + hint 落到 tooltip + 左钮出现",
   sc.modal.okDisabled === true && !!sc.modal.delView.hint &&
   sc.modal.okTitle === sc.modal.delView.hint && sc.modal.delView.canExpand === true);
DE.delToggleExpand.call(sc);
ok("补全 -> 绿块 + 删除钮解禁 + tooltip 清空 + 左钮仍在(撤销态)",
   sc.modal.delExpanded === true && sc.modal.okDisabled === false && sc.modal.okTitle === "" &&
   sc.modal.delView.blocks[0].tone === "ok" && sc.modal.delView.canExpand === true);
DE.toggleDelCheck.call(sc, 1);   // 补全态取消勾文件, toggleDelCheck 内部已 refresh
ok("补全态取消勾文件 -> 仍保持解禁", sc.modal.okDisabled === false && sc.modal.delExpanded === true);
DE.delToggleExpand.call(sc);     // 撤销补全(delete_files 此刻未勾)
ok("撤销补全 -> 回到红块且删除钮不误禁",
   sc.modal.delExpanded === false && sc.modal.delView.blocks[0].tone === "error" &&
   sc.modal.okDisabled === false);
sc.modal.checks[1].checked = true;
DE.refreshDelView.call(sc);
ok("撤销后再勾文件 -> 删除钮再次禁用", sc.modal.okDisabled === true);

// ---- 汇报项默认值优先级(§3.5)与锁三态(§3.7) ----
const cc = mkCtx([], [], null);
let cfg = null;
cc._openModal = (c) => { cfg = c; return Promise.resolve(false); };
prefStore["autoqb.ui.delReannounce"] = "off";
DE._confirmDelete.call(cc, { reannounceGate: { disabled: false }, delView: {} });
ok("锁定 off -> 开框默认不勾选 + 开框即禁冲突态",
   cfg.checks[0].checked === false && cfg.checks[0].disabled === false && cfg.okDisabled === false);
DE._confirmDelete.call(cc, { reannounceGate: { disabled: true, title: "全非活跃" }, delView: {} });
ok("闸门优先于锁定: 禁用且不勾选", cfg.checks[0].disabled === true && cfg.checks[0].checked === false);
delete prefStore["autoqb.ui.delReannounce"];
DE._confirmDelete.call(cc, { reannounceGate: { disabled: false }, delView: {} });
ok("未锁定 -> 内置默认勾选", cfg.checks[0].checked === true);

const lc = mkCtx([], [], null);
lc.modal = { kind: "delete", checks: [{ key: "reannounce", checked: true, disabled: false, title: "" }], delLocked: null };
lc.toast = () => {};
DE.toggleDelLock.call(lc);
ok("锁三态1: 未锁 -> 写入当前勾选值(on)",
   prefStore["autoqb.ui.delReannounce"] === "on" && lc.modal.delLocked === true);
DE.toggleDelLock.call(lc);
ok("锁三态2: 已锁且同值 -> 删键解除",
   prefStore["autoqb.ui.delReannounce"] === undefined && lc.modal.delLocked === null);
prefStore["autoqb.ui.delReannounce"] = "on";
lc.modal.delLocked = true;
lc.modal.checks[0].checked = false;
DE.toggleDelLock.call(lc);
ok("锁三态3: 已锁且异值 -> 改写为当前值(off)",
   prefStore["autoqb.ui.delReannounce"] === "off" && lc.modal.delLocked === false);
prefStore["autoqb.ui.delReannounce"] = "on";
lc.modal.delLocked = true;
lc.modal.checks[0].disabled = true;
DE.toggleDelLock.call(lc);
ok("闸门命中 -> 锁不改写偏好",
   prefStore["autoqb.ui.delReannounce"] === "on" && lc.modal.delLocked === true);

// ---- review F5: 补全集合真实算法(多组并集 / 已选排除 / virtual 豁免 / 去重) ----
const ep = mkCtx([], [], null);
const ga = { key: "ga", members: [mkMember({ hash: "a1" }), mkMember({ hash: "a2" }), mkMember({ hash: "a2" }), mkMember({ hash: "a3" })] };
const gb = { key: "gb", members: [mkMember({ hash: "b1" }), mkMember({ hash: "b2" })] };
const gv = { key: "u-z", virtual: true, members: [mkMember({ hash: "z1" })] };
ep._findGroup = (k) => [ga, gb, gv].find((g) => g.key === k) || null;
ep._partialGroupsOf = () => [
  { key: "ga", name: "A", sel: 1, total: 3 },
  { key: "gb", name: "B", sel: 1, total: 2 },
  { key: "u-z", name: "V", sel: 1, total: 2 },  // virtual 必须豁免
];
ok("补全集合 = 各组成员并集减已选 + 去重 + virtual 豁免",
   DE._delExpandHashes.call(ep, [], ["a1", "b1", "b1"]).slice().sort().join() === "a2,a3,b2");
ep._partialGroupsOf = () => [];
ok("无部分组 -> 补全集合为空", DE._delExpandHashes.call(ep, [], ["a1"]).length === 0);

// ---- review F6: 排版纯函数与模板出口(段切分 / 中段省略 / chips 两态 / 标题文案) ----
const uc = mkCtx([], [], null);
ok("_delWbr 按分隔符切段", DE._delWbr.call(uc, "[A].B-C").join("|") === "[|A]|.|B-|C");
ok("_delWbr 空值回落单空段", DE._delWbr.call(uc, "").join("|") === "");
ok("_delMid 超阈值保头尾加省略号", DE._delMid.call(uc, "abcdefghij", 4, 3) === "abcd…hij");
ok("_delMid 阈值内原样", DE._delMid.call(uc, "abcde", 2, 2) === "abcde");
uc.modal = {
  kind: "delete", delChipsOpen: false, delLocked: null,
  checks: [{ key: "reannounce", checked: true, disabled: false, title: "" }],
  delView: {
    hero: { kind: "name", text: "[A].B" },
    chips: { sites: ["s1", "s2", "s3", "s4"], paths: ["p1", "p2", "p3"] },
    chipMore: { sites: 1, paths: 1 }, gap: 2, expanded: false,
  },
};
ok("chips 折叠态: 站点 3 / 路径 2 / 隐藏数 2",
   DC.shownSites.call(uc).length === 3 && DC.shownPaths.call(uc).length === 2 && DC.moreCount.call(uc) === 2);
uc.modal.delChipsOpen = true;
ok("chips 展开态: 全量 + 隐藏数仍 2(「收起」入口可达)",
   DC.shownSites.call(uc).length === 4 && DC.shownPaths.call(uc).length === 3 && DC.moreCount.call(uc) === 2);
ok("delExpandBtnText 两态文案",
   DC.delExpandBtnText.call(uc) === "整组一起删除（补入 2 个）" &&
   (uc.modal.delView.expanded = true, DC.delExpandBtnText.call(uc) === "撤销补全"));
uc.modal.delView.expanded = false;
ok("delLockTitle 未锁/锁勾选/锁不勾选",
   DC.delLockTitle.call(uc) === "锁定为默认：当前为勾选 · 点击锁定" &&
   (uc.modal.delLocked = true, DC.delLockTitle.call(uc) === "已锁定默认：勾选 · 点击解除") &&
   (uc.modal.delLocked = false, DC.delLockTitle.call(uc) === "已锁定默认：不勾选 · 点击解除"));
uc.modal.checks[0].disabled = true;
uc.modal.checks[0].title = "全非活跃";
ok("闸门优先: 锁标题让位禁用原因", DC.delLockTitle.call(uc) === "全非活跃");
console.log(JSON.stringify({
  ok: checks.filter((x) => x[1]).length, total: checks.length,
  failed: checks.filter((x) => !x[1]).map((x) => x[0]),
}));
"""

# R5#69: 迁移确认框行表纯函数 + submitMoveDialog confirm 回路 ---------------------------------
_NODE_RELOCATE_CONFIRM_PROBE = r"""
const fs = require("fs");
global.window = { AQB_DRAWER_TPL_REG: { helpers: {} } };
const src = fs.readFileSync(process.argv[1], "utf8");
eval(src + "\n;globalThis.__W2__ = window.AQB_DRAWER;");
const DM = globalThis.__W2__.methods;

const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);

// ---- _relocateConfirmCount / _relocateConfirmRows 纯函数 ----
const ctx = Object.assign({}, DM);
ok("无 truth -> count 0", DM._relocateConfirmCount.call(ctx, {}) === 0);
ok("truth.summary.confirm 直读", DM._relocateConfirmCount.call(ctx, { truth: { summary: { confirm: 2 } } }) === 2);

const item = (over) => Object.assign({
  cls: "confirm", form: "dir_alias", save_path: "R:/src", target: "R:/dst",
  reasons: [{ text: "别名" }, { text: "长路径" }, {}], notes: ["note1", "note2"],
}, over);
const rcpt = (items) => ({ truth: { summary: { confirm: items.length }, results: items } });

// 单项目录别名: 「未来种子」别名分支 + reasons 拼接 + notes 首个 + 无 #n 前缀
let rows = DM._relocateConfirmRows.call(ctx, rcpt([item()]));
ok("单项目: 无 #n 前缀, 形态映射目录别名", rows.length >= 4 &&
   rows[0].label === "迁移形态" && /目录别名/.test(rows[0].value));
ok("目录别名分支: 未来种子=受影响(以后新增也落新位置)",
   /受影响/.test(rows[3].value) && /以后新增\/写入的文件也会落到新目标路径/.test(rows[3].value));
ok("reasons 以 '; ' 拼接且空项滤掉", rows.some((r) => r.label === "原因" && r.value === "别名; 长路径"));
ok("notes 取首个", rows.some((r) => r.label === "提示" && r.value === "note1"));
ok("别名行 icon 走 warn", rows[3].icon === "#i-warn");
ok("无 link_path 的项不渲染建链位置行(旧回执/直接搬移不回退)",
   !rows.some((r) => r.label.indexOf("实际建链位置") >= 0));

// S4/D4(26-12-04-0004): link_path 非空才渲染「实际建链位置」行, 显示 link_path -> link_target
let linkedRows = DM._relocateConfirmRows.call(ctx, rcpt([item({
  link_path: "h:/pt/longseeding/mteam/Show", link_target: "I:/PT/LongSeeding/MTeam/Show"
})]));
ok("目录别名带 link_path: 渲染实际建链位置行(src -> dst)",
   linkedRows.some((r) => r.label === "实际建链位置" &&
     r.value === "h:/pt/longseeding/mteam/Show -> I:/PT/LongSeeding/MTeam/Show" && r.icon === "#i-link"));
ok("建链位置行不挤掉来源/目标两根",
   linkedRows.some((r) => r.label === "来源" && r.value === "R:/src") &&
   linkedRows.some((r) => r.label === "目标" && r.value === "R:/dst"));

// 多项: #n 前缀; 非别名分支; 未知 form 回落
rows = DM._relocateConfirmRows.call(ctx, rcpt([
  item(),
  item({ form: "file_links", reasons: [], notes: [] }),
  item({ form: "mystery", reasons: [], notes: [] }),
]));
ok("多项 #n 前缀(#1/#2/#3 同 label 不撞键)",
   rows.some((r) => r.label === "#1 迁移形态") && rows.some((r) => r.label === "#2 迁移形态") &&
   rows.some((r) => r.label === "#3 迁移形态"));
ok("非别名分支: 未来种子=不受影响(只链接现有文件)",
   rows.some((r) => r.label === "#2 未来种子" && /不受影响/.test(r.value) &&
                    /以后新增的种子仍按各自保存路径落盘/.test(r.value)));
ok("未知 form 回落 String(form)", rows.some((r) => r.label === "#3 迁移形态" && r.value === "mystery"));
ok("无 reasons/notes 的项不加行", !rows.some((r) => r.label === "#2 原因" || r.label === "#2 提示"));
ok("多项建链位置行同样带 #n 前缀",
   DM._relocateConfirmRows.call(ctx, rcpt([
     item({ link_path: "R:/src/Show", link_target: "R:/dst/Show" }),
     item({ form: "file_links", reasons: [], notes: [], link_path: "", link_target: "" }),
   ])).some((r) => r.label === "#1 实际建链位置" &&
            r.value === "R:/src/Show -> R:/dst/Show"));

// 非 confirm 项过滤 + 空结果
ok("cls!=confirm 的项被过滤",
   DM._relocateConfirmRows.call(ctx, rcpt([item({ cls: "ok" })])).length === 0);
ok("空/缺 truth -> 空行表", DM._relocateConfirmRows.call(ctx, {}).length === 0 &&
   DM._relocateConfirmRows.call(ctx, { truth: { results: [] } }).length === 0);

// ---- submitMoveDialog confirm 回路(桩驱动) ----
const mkMoveCtx = (script) => {
  // script: { first, gate, second } —— first/second 为投递返回值, gate 为确认框结果;
  // 返回 "confirm" 时按真 _editPost 契约挂 _pendingRelocateConfirm(在途回执)。
  const c = Object.assign({}, DM, {
    moveBusy: false, moveOpen: true, movePathInput: "R:/dst",
    moveSingleHash: "H1", moveTargets: { groupKeys: [], memberHashes: ["H1"] }, moveScope: "",
    movePathMenu: false, movePathHi: -1,
    flags: { relocate_enabled: false },
    posts: [], toasts: [], gates: 0,
    _pendingRelocateConfirm: null, _relocateProbeCmdId: "",
    _probeContinuations: new Map(), probeModals: [], resolved: 0,
    modal: { visible: false },
  });
  // S3(计划 26-11-11-0820)起 submitMoveDialog 消费 selection.js 的部分组谓词 + flags 旗标;
  // 本电池不加载 selection.js, 桩空返回 =「无部分组」负例口径(S3 落点真跑集成见
  // node_batteries 的迁移关部分组确认框电池)
  c._partialGroupsOf = () => [];
  c.$nextTick = (fn) => fn();
  c.$refs = {};
  c.toast = (title, kind, ms, opts) => c.toasts.push({ msg: title + ((opts && opts.detail) || ""), title, detail: (opts && opts.detail) || "", kind });
  c.loadMoveOptions = () => {};
  // issue 26-11-11-0633: openMoveDialog 开框时补拉 flags —— 本电池只验确认回路, 计数替身
  c.ensureWebFlags = () => { c.ensures = (c.ensures || 0) + 1; };
  // 本电池只钉 submitMoveDialog 回路, 确认框自身由 _NODE_RELOCATE_GATE_PROBE 真跑;
  // 这里按新语义在取消分支模拟 gate 的 dlgActs.onCancel(带原路径重开)副作用。
  c._relocateConfirmGate = async () => {
    c.gates += 1;
    if (!script.gate) {
      c.moveOpen = true;
      c.movePathInput = "R:/dst";
      c.ensures = (c.ensures || 0) + 1;
    }
    return script.gate;
  };
  // 探测中模态: 留 resolve 句柄让真 p.then 在关窗/终态结算时跑(不再桩成永不结算),
  // 初始不结算 —— 只有走页脚出口(resolveModal)才结算, 与真 _openModal 同序。
  c._openModal = (cfg) => {
    c.probeModals.push(cfg);
    c.modal = { visible: true };
    return new Promise((resolve) => { c._probeResolve = resolve; });
  };
  // S2-B/S2-C: 结构化框统一桩 _dlgOpen(收 spec + dlgActs), 不加载 structured_dialog.js
  c._dlgOpen = (spec) => {
    c.probeModals.push(spec);
    c.modal = { visible: true, kind: "structured", dlg: spec, dlgActs: spec.dlgActs || {} };
    return new Promise((resolve) => { c._dlgResolve = resolve; });
  };
  // 真页脚出口: 先 resolve 再回调(与 dlgOk/dlgCancel 同序), 供关窗/确认用例真点按钮
  c.clickDlgOk = () => {
    const acts = (c.modal && c.modal.dlgActs) || {};
    c.resolveModal(true);
    if (typeof acts.onOk === "function") acts.onOk(true);
  };
  c.clickDlgCancel = () => {
    const acts = (c.modal && c.modal.dlgActs) || {};
    c.resolveModal(false);
    if (typeof acts.onCancel === "function") acts.onCancel();
  };
  c._deleteMembers = () => [];  // 探测窗 hero 计数取数桩(本电池只钉关窗回路)
  c._recordNotice = (...args) => { c.notices = c.notices || []; c.notices.push(args); };
  c.resolveModal = (choice) => {
    if (!c.modal.visible) return;  // 与真 ui_feedback.resolveModal 同序: 重复关窗不再结算
    c.resolved += 1;
    c.modal = { visible: false };
    if (c._probeResolve) { const r = c._probeResolve; c._probeResolve = null; r(choice); }
    if (c._dlgResolve) { const r = c._dlgResolve; c._dlgResolve = null; r(choice); }
  };
  c._probeContinuationRegister = (cid, fn) => c._probeContinuations.set(cid, fn);
  c._probeContinuationCancel = (cid) => c._probeContinuations.delete(cid);
  const postImpl = (via, confirm, body, targets) => {
    c.posts.push({ via, confirm, location: (body && body.location) || c.movePathInput,
                   hashes: targets && targets.memberHashes });
    const rv = confirm ? script.second : script.first;
    if (rv === "confirm") c._pendingRelocateConfirm = { truth: { summary: { confirm: 1 } } };
    if (rv === "probing") {
      c._relocateProbeCmdId = script.cmdId || "c-probe";
      c._probeContinuations.set(c._relocateProbeCmdId, (rec) => c._relocateProbeTerminal(rec));
    }
    return rv;
  };
  c._editPost = async (hash, action, body) => postImpl("single", !!body.confirm, body);
  c._bulkEditPost = async (targets, action, body) => postImpl("bulk", !!body.confirm, body, targets);
  return c;
};
const msgs = (c) => c.toasts.map((t) => t.msg).join("|");

(async () => {
  // 1. 完整确认回路: 首发零副作用 "confirm" -> 收框 -> 确认 -> confirm=true 重发 -> 成功收口
  let c = mkMoveCtx({ first: "confirm", gate: true, second: true });
  await c.submitMoveDialog();
  ok("回路 1: 两次投递(首发无 confirm, 重发带 confirm=true)",
     c.posts.length === 2 && c.posts[0].confirm === false && c.posts[1].confirm === true &&
     c.posts[1].location === "R:/dst" && c.posts.every((p) => p.via === "single"));
  ok("回路 1: 确认框只开一次, 成功后框收不再重开(confirm 分支非探测中模态)",
     c.gates === 1 && c.moveOpen === false && c.probeModals.length === 0);
  ok("回路 1: 在途回执被消费清空", c._pendingRelocateConfirm === null && c.moveBusy === false);

  // 2. 取消: 确认框 false -> 不重发, 带原路径重开
  c = mkMoveCtx({ first: "confirm", gate: false, second: true });
  await c.submitMoveDialog();
  ok("回路 2: 取消只投递一次(零副作用不重发)", c.posts.length === 1 && c.posts[0].confirm === false);
  ok("回路 2: 带原路径重开设定位置框", c.moveOpen === true && c.movePathInput === "R:/dst"
     && c.ensures === 1);  // 重开走 openMoveDialog -> flags 惰性补拉挂点(issue 26-11-11-0633), 计数钉住回归面

  // 3. 再 confirm 仍 "confirm"(后端仍在等确认): warn + 重开, 不误报成功
  c = mkMoveCtx({ first: "confirm", gate: true, second: "confirm" });
  await c.submitMoveDialog();
  ok("回路 3: 二发仍 confirm -> warn + 重开(两次投递, 探测中模态不开)",
     c.posts.length === 2 && c.moveOpen === true && c.ensures === 1 &&
     c.probeModals.length === 0 && /迁移未发起.*仍在等确认/.test(msgs(c)));

  // 4. 一次成功不经确认框; 5. 批量路径走 _bulkEditPost
  c = mkMoveCtx({ first: true, gate: true, second: true });
  await c.submitMoveDialog();
  ok("一次成功: 单次投递 + 收框(确认框不开)", c.posts.length === 1 && c.gates === 0 && c.moveOpen === false);
  c = mkMoveCtx({ first: true, gate: true, second: true });
  c.moveSingleHash = null;
  await c.submitMoveDialog();
  ok("批量目标走 _bulkEditPost", c.posts.length === 1 && c.posts[0].via === "bulk");

  // 6. 空路径拒发
  c = mkMoveCtx({ first: true, gate: true, second: true });
  c.movePathInput = "   ";
  await c.submitMoveDialog();
  ok("空路径拒发(warn + 零投递)", c.posts.length === 0 && /路径不能为空/.test(msgs(c)));

  // 7. 探测受理: 首发返回 "probing" -> 收设定位置框 + 开探测中模态, 不重开、不弹失败
  c = mkMoveCtx({ first: "probing", gate: false, second: true, cmdId: "c-probe" });
  await c.submitMoveDialog();
  ok("回路 7: 探测受理只投递一次且收设定位置框",
     c.posts.length === 1 && c.moveOpen === false && c.gates === 0);
  ok("回路 7: 探测中模态开结构化 progress 框(单钮后台继续/定性文案)",
     c.probeModals.length === 1 && c.probeModals[0].cls === "progress" &&
     c.probeModals[0].tone === "neutral" && c.probeModals[0].cancel === "" &&
     c.probeModals[0].ok.text === "关闭窗口(后台继续)" &&
     typeof c.probeModals[0].dlgActs.onOk === "function" &&
     /共享文件系统/.test(c.probeModals[0].lead) && /未建账/.test(c.probeModals[0].lead) &&
     !/%/.test(c.probeModals[0].lead) && !/探测窗内/.test(c.probeModals[0].lead));
  ok("回路 7: 不落失败 toast、不重开设定位置框", !/失败/.test(msgs(c)) && !c.ensures);
  ok("回路 7: cmd_id 待续收口人已登记", c._probeContinuations.has("c-probe") && c._relocateProbingOpen === true);

  // 8. D18: 真点「关闭窗口(后台继续)」—— dlgOk 结算 true 后 dlgActs.onOk 清旗标,
  //     p.then 见旗标已清即不撤待续; 零后端请求。
  const postsBefore = c.posts.length;
  c.clickDlgOk();
  await Promise.resolve();  // 让 p.then 在同轮 microtask 落袋
  ok("回路 8: 后台继续关窗只清旗标, 待续与投递保持",
     c._relocateProbingOpen === false && c._probeContinuations.has("c-probe") &&
     c.posts.length === postsBefore && c.resolved === 1);

  // 8b. Esc/被替换路径: 直接 resolveModal(false) 且旗标仍在, 照旧撤待续、零后端请求
  c = mkMoveCtx({ first: "probing", gate: false, second: true, cmdId: "c-esc" });
  await c.submitMoveDialog();
  const postsBeforeEsc = c.posts.length;
  c.resolveModal(false);
  await Promise.resolve();
  ok("回路 8b: Esc/替换关窗仍撤待续, 零后端请求",
     c._probeContinuations.size === 0 && c.posts.length === postsBeforeEsc &&
     c._relocateProbingOpen === false);

  // 9. 晚到同 cmd_id 终态(成功): 关探测中模态 + 成功 toast, 不再弹确认框
  c = mkMoveCtx({ first: "probing", gate: false, second: true, cmdId: "c-ok" });
  await c.submitMoveDialog();
  c._probeContinuations.get("c-ok")({ cmd_id: "c-ok", status: "ok", truth: { summary: { started: 1 } } });
  // 直接调收口人绕开了 commands.js 的一次性撤登记(那条由待续分派电池钉住), 这里只验界面收口
  ok("回路 9: 晚到 ok 收口 -> 关模态 + 成功 toast",
     c.resolved === 1 && c.modal.visible === false && /已执行.*已发起 1 项/.test(msgs(c)));

  // 10. 晚到失败(fs 类): D26 只认 rec.code=probe_fs, 结构化失败窗 = 原因块 + 三路径块
  c = mkMoveCtx({ first: "probing", gate: false, second: true, cmdId: "c-fail" });
  await c.submitMoveDialog();
  c._probeContinuations.get("c-fail")({
    cmd_id: "c-fail", status: "error", code: "probe_fs",
    error: "同机探测失败(read_proof_timeout): 结论已缓存",
  });
  let failCfg = c.probeModals[c.probeModals.length - 1];
  ok("回路 10: 失败收口开结构化两层窗(原因 + 三路径)",
     c.resolved === 1 && c.probeModals.length === 2 && failCfg.cls === "notice" &&
     failCfg.blocks.length === 4 && failCfg.blocks[0].tone === "error");
  ok("回路 10: probe_fs 判为文件系统分类 + 修路径映射指引", failCfg.blocks[0].note === "文件系统" &&
     /路径映射/.test(failCfg.blocks[3].foot));
  ok("回路 10: 三路径给关闭/assume_shared/修根因, 不代操作",
     /relocate\.enabled/.test(failCfg.blocks[1].foot) &&
     /assume_shared/.test(failCfg.blocks[2].foot) &&
     /重新发起/.test(failCfg.blocks[3].foot));
  ok("回路 10: 左钮回设定位置框带原路径, 无新后端请求", failCfg.left.text === "重新设定位置" &&
     typeof failCfg.dlgActs.onLeft === "function");

  // 11. 晚到失败(env 类): probe_env -> 未缓存 + 新命令重试指引, 不复用旧 cmd_id
  c = mkMoveCtx({ first: "probing", gate: false, second: true, cmdId: "c-env" });
  await c.submitMoveDialog();
  c._probeContinuations.get("c-env")({
    cmd_id: "c-env", status: "error", code: "probe_env",
    error: "同机探测失败(api_unavailable): 自动续跑已终止(环境性失败未缓存)",
  });
  failCfg = c.probeModals[c.probeModals.length - 1];
  ok("回路 11: probe_env 按环境性分类 + 重新发起指引",
     failCfg.blocks[0].note === "环境性" && /重新发起/.test(failCfg.blocks[3].foot));

  // 11b. D26: 无码(结论重放异常)不进失败窗, 落普通移动失败 toast
  c = mkMoveCtx({ first: "probing", gate: false, second: true, cmdId: "c-nocode" });
  await c.submitMoveDialog();
  c._probeContinuations.get("c-nocode")({ cmd_id: "c-nocode", status: "error", error: "结论重放异常" });
  ok("回路 11b: 无结构化码不按文案猜分类", c.probeModals.length === 1 &&
     /移动失败/.test(msgs(c)));

  // F1(major): 后端 D9 退闸 —— 晚到终态 status=ok 但 truth.summary.confirm>0 时零副作用等确认,
  // 前端必须先读 confirm 桶走二次确认回路(确认后带 confirm=true 重发同一命令), 不谎报「已移动」。
  const confirmRec = (cmdId, n = 1) => ({
    cmd_id: cmdId, status: "ok",
    truth: {
      summary: { started: 0, confirm: n },
      results: Array.from({ length: n }, (_, i) => ({
        cls: "confirm", form: "dir_alias", save_path: "R:/src", target: "R:/dst",
        hashes: ["H" + (i + 1)], member_count: 1, reasons: [{ text: "别名" }], notes: [],
      })),
    },
  });
  // 12. confirm>0 + 用户确认: 开二次确认框 -> 带 confirm=true 重发同一 location, 不弹成功 toast
  c = mkMoveCtx({ first: "probing", gate: true, second: true, cmdId: "c-confirm" });
  await c.submitMoveDialog();
  const postsAtProbe = c.posts.length;
  await c._probeContinuations.get("c-confirm")(confirmRec("c-confirm"));
  ok("回路 12: 晚到 ok+confirm>0 走确认框(不谎报成功)", c.gates === 1 &&
     c.posts.length === postsAtProbe + 1 && c.posts[postsAtProbe].confirm === true &&
     c.posts[postsAtProbe].location === "R:/dst" && c.posts[postsAtProbe].via === "single" &&
     !/已执行/.test(msgs(c)));
  ok("回路 12: 重发成功由投递点按真实回执给 toast(收口人不重复报、状态清理)",
     c.moveBusy === false && c._pendingRelocateConfirm === null && c._relocateProbeRepost === null);

  // 13. confirm>0 取消: 不重发、零副作用、留提示不谎报成功
  c = mkMoveCtx({ first: "probing", gate: false, second: true, cmdId: "c-confirm-cancel" });
  await c.submitMoveDialog();
  const postsBeforeCancel = c.posts.length;
  await c._probeContinuations.get("c-confirm-cancel")(confirmRec("c-confirm-cancel"));
  ok("回路 13: 取消不重发、留提示、不谎报成功", c.gates === 1 &&
     c.posts.length === postsBeforeCancel && /已取消确认/.test(msgs(c)) && !/已执行/.test(msgs(c)));

  // 14. confirm>0 且投递闭包丢失: 用回执 confirm 项的 hashes + target 组最小 bulk 重发
  c = mkMoveCtx({ first: "probing", gate: true, second: true, cmdId: "c-fallback" });
  await c.submitMoveDialog();
  c._relocateProbeRepost = null;  // 模拟晚到时原上下文已不在
  await c._probeContinuations.get("c-fallback")(confirmRec("c-fallback", 2));
  ok("回路 14: 兜底重发走 bulk + confirm=true(hashes/target 取回执)", c.posts.length === 2 &&
     c.posts[1].via === "bulk" && c.posts[1].confirm === true &&
     c.posts[1].location === "R:/dst" && c.posts[1].hashes.join(",") === "H1,H2");

  // 15. confirm=0: 仍走成功 toast + 刷新抽屉(确认框不开)
  c = mkMoveCtx({ first: "probing", gate: true, second: true, cmdId: "c-confirm-zero" });
  c.drawer = { open: true, hash: "H1" };
  c._fetchDrawerDetail = () => { c.details = (c.details || 0) + 1; };
  await c.submitMoveDialog();
  await c._probeContinuations.get("c-confirm-zero")({
    cmd_id: "c-confirm-zero", status: "ok", truth: { summary: { started: 1, confirm: 0 } },
  });
  ok("回路 15: confirm=0 仍走成功 toast + 刷新抽屉(确认框不开)", c.gates === 0 &&
     /已执行.*已发起 1 项/.test(msgs(c)) && c.details === 1);

  // 16. D30/Q28: 真点后台继续钮关探测窗后晚到 confirm>0 —— 不弹确认框、不重发,
  //     只走通知面板(warn)+toast; 待续收口人保留并真被分派(关窗=后台继续)
  c = mkMoveCtx({ first: "probing", gate: true, second: true, cmdId: "c-d30" });
  await c.submitMoveDialog();
  const postsBeforeD30 = c.posts.length;
  c.clickDlgOk();  // 真实关窗路径: dlgOk -> onOk -> 清旗标, 不直接改 vm 状态
  await Promise.resolve();
  ok("回路 16: D30 真关窗只清旗标、待续仍在册", c._relocateProbingOpen === false &&
     c._probeContinuations.has("c-d30") && c.resolved === 1);
  await c._probeContinuations.get("c-d30")(confirmRec("c-d30"));
  ok("回路 16: D30 关窗后晚到 confirm 不弹框、不重发", c.gates === 0 &&
     c.posts.length === postsBeforeD30 && !/已执行/.test(msgs(c)) &&
     c._probeContinuations.has("c-d30"));
  ok("回路 16: D30 只记 warn 通知 + 提示重新发起移动",
     Array.isArray(c.notices) && c.notices.length === 1 &&
     c.notices[0][0] === "迁移在等确认，请重新发起移动" && c.notices[0][2] === "warn" &&
     /迁移在等确认，请重新发起移动/.test(msgs(c)));
})().then(() => {
  console.log(JSON.stringify({
    ok: checks.filter((x) => x[1]).length, total: checks.length,
    failed: checks.filter((x) => !x[1]).map((x) => x[0]),
  }));
}).catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""

# 26-12-02-0054 S3: 晚到同 cmd_id 终态的待续分派(vm 桩) --------------------------------------
_NODE_PROBE_CONTINUATION_PROBE = r"""
const fs = require("fs");
global.window = {};
const src = fs.readFileSync(process.argv[1], "utf8");
eval(src + "\n;globalThis.__C__ = window.AQB_COMMANDS;");
const C = globalThis.__C__.methods;
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const seen = [];
const c = Object.assign({}, C, { cmdStats: null, _cmdWaiters: new Map(), _probeContinuations: null });

C._probeContinuationRegister.call(c, "c-1", (rec) => seen.push(rec));
ok("登记进入 Map", typeof c._probeContinuations.get("c-1") === "function");
C.onCmdEvent.call(c, { cmd_id: "c-1", status: "warn", error: "已受理" });
ok("迟到的 warn 不提前收口", seen.length === 0 && c._probeContinuations.has("c-1"));
C.onCmdEvent.call(c, { cmd_id: "c-other", status: "ok", truth: {} });
ok("异 cmd_id 不误收", seen.length === 0 && c._probeContinuations.has("c-1"));
C.onCmdEvent.call(c, { cmd_id: "c-1", status: "ok", truth: { summary: { started: 1 } } });
ok("终态一次性消费并撤登记", seen.length === 1 && seen[0].status === "ok" && !c._probeContinuations.has("c-1"));
C.onCmdEvent.call(c, { cmd_id: "c-1", status: "error", error: "迟到第二条" });
ok("同 cmd_id 二次写丢弃", seen.length === 1);

let waiterGot = null;
c._cmdWaiters.set("c-2", (rec) => { waiterGot = rec; });
C._probeContinuationRegister.call(c, "c-2", (rec) => seen.push(rec));
C.onCmdEvent.call(c, { cmd_id: "c-2", status: "error", error: "失败" });
ok("waiter 与待续并存: 两边各兑现一次",
   waiterGot && waiterGot.status === "error" && seen.length === 2 && !c._probeContinuations.has("c-2"));

C._probeContinuationRegister.call(c, "c-3", (rec) => seen.push(rec));
C._probeContinuationCancel.call(c, "c-3");
ok("取消即撤待续", !c._probeContinuations.has("c-3"));
C.onCmdEvent.call(c, { cmd_id: "c-3", status: "ok" });
ok("取消后晚到事件丢弃(不发后端取消请求)", seen.length === 2);
console.log(JSON.stringify({
  ok: checks.filter((x) => x[1]).length, total: checks.length,
  failed: checks.filter((x) => !x[1]).map((x) => x[0]),
}));
"""

# R5#68: 抽屉面板高度夹取纯函数 ----------------------------------------------------------------
_NODE_CLAMP_PROBE = r"""
const fs = require("fs");
global.window = { AQB_DRAWER_TPL_REG: { helpers: {} } };
const src = fs.readFileSync(process.argv[1], "utf8");
eval(src + "\n;globalThis.__W2__ = window.AQB_DRAWER;");
const DM = globalThis.__W2__.methods;
const clamp = (px, vh) => DM._drawerClampHeight.call(Object.assign({}, DM), px, vh);

const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);

// 1. 240 下界(vh=1000: max=700)
ok("px<240 提到下界 240", clamp(100, 1000) === 240 && clamp(0, 1000) === 240 && clamp(-50, 1000) === 240);
ok("区间内原值返回", clamp(500, 1000) === 500 && clamp(700, 1000) === 700);
// 2. 70vh 上界
ok("px>max 压到 70vh 上界", clamp(1000, 1000) === 700 && clamp(99999, 1000) === 700);
ok("上界随视口取整(round(vh*0.7)): 999*0.7=699.3 -> 699", clamp(99999, 999) === 699);
// 3. 极小视口: 70vh<240 时 min/max 互换, 区间保持合法且不越过 70vh 红线
ok("vh=342(max=239): 上下界同为 239, 两侧输入夹到同一值",
   clamp(100, 342) === 239 && clamp(5000, 342) === 239);
ok("vh=200(max=140): px 双向夹到 140", clamp(50, 200) === 140 && clamp(1000, 200) === 140);
ok("vh=343(max=240): 恰在 240 红线上, 双向夹 240", clamp(100, 343) === 240 && clamp(1000, 343) === 240);
// 4. 取整(落盘值不带亚像素尾数)
ok("亚像素输入取整", clamp(500.4, 1000) === 500 && clamp(500.6, 1000) === 501);
console.log(JSON.stringify({
  ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]),
}));
"""

# R5#148: 迁移路径链浮窗行为(vm 桩) ------------------------------------------------------------
_NODE_REL_CHAIN_PROBE = r"""
const fs = require("fs"), vm = require("vm");
const listeners = [];
const popInner = { nodeType: 1 };
const pop = { nodeType: 1, contains: (t) => t === popInner, focus() {} };
const sandbox = {
  window: { innerWidth: 1024, innerHeight: 800,
            addEventListener: (t, fn, cap) => listeners.push({ t, fn, cap: !!cap }) },
  console,
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), sandbox);
const RC = sandbox.window.AQB_RELOCATE_CHAIN;
const M = RC.methods;
const settle = async (n = 5) => { for (let i = 0; i < n; i++) await new Promise((r) => setTimeout(r, 0)); };

const mkCtx = () => {
  const pending = [];
  const calls = [];
  const c = Object.assign({}, M, {
    relChain: RC.data().relChain,
    $refs: { relChainPop: pop },
    $nextTick: (fn) => fn(),
  });
  c.api = async (url) => new Promise((res) => { calls.push(url); pending.push({ url, res }); });
  c.pending = pending;
  c.calls = calls;
  return c;
};
const anchorOf = (o, focusCalls) => ({ focusCalls: focusCalls || 0,
  focus() { this.focusCalls += 1; },
  getBoundingClientRect: () => Object.assign({ left: 0, top: 0, width: 100, height: 40, right: 100, bottom: 40 }, o) });

const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);

(async () => {
  // ---- ctx1: 开关翻转 / seq 代际守卫 / 滚动与 resize 即关(全局监听只挂一次, 归 ctx1) ----
  const opener = anchorOf({ left: 600, top: 60, width: 200, bottom: 100 });
  const c1 = mkCtx();
  c1.relChainOpen("A", opener);
  ok("1. 开浮窗: open/hash/subtitle/loading 置位", c1.relChain.open === true && c1.relChain.hash === "A" &&
     c1.relChain.loading === true && c1.relChain.subtitle === "A");
  ok("1. 取数 URL 只带 hash(客户端零探测, 服务端派生起点)", c1.calls.length === 1 &&
     c1.calls[0] === "/api/relocate/chain?hash=A");
  ok("1. seq 自增", c1.relChain.seq >= 1);
  const sc = listeners.find((l) => l.t === "scroll");
  const rz = listeners.find((l) => l.t === "resize");
  ok("1. 全局监听已挂: scroll capture + resize", !!sc && sc.cap === true && !!rz);

  c1.relChainOpen("A", opener);
  ok("1. 同 hash 再开即关(开/关翻转) + 焦点回落触发钮", c1.relChain.open === false && opener.focusCalls === 1);
  c1.relChainOpen("A", opener);
  ok("1. 关后再开重开浮窗", c1.relChain.open === true && c1.relChain.hash === "A");

  // 2. A 慢响应落袋不覆写 B(seq 代际守卫)
  const seqBefore = c1.relChain.seq;
  c1.relChainOpen("B", opener);
  ok("2. 换 hash 重开: hash=B, loading, seq 再自增",
     c1.relChain.hash === "B" && c1.relChain.loading === true && c1.relChain.seq > seqBefore);
  const aRes = c1.pending[c1.pending.length - 2].res;   // A 的响应(B 之前挂起的那笔)
  aRes({ nodes: [{ path: "A-chain" }], cached: false });
  await settle();
  ok("2. A 慢响应被 seq 守卫丢弃: data 不被旧响应覆写",
     c1.relChain.data === null && c1.relChain.loading === true && c1.relChain.hash === "B");
  ok("2. B 的取数已发出", c1.calls[c1.calls.length - 1] === "/api/relocate/chain?hash=B");
  c1.pending[c1.pending.length - 1].res({ nodes: [{ path: "B-chain" }], cached: true });
  await settle();
  ok("2. B 响应落袋: data= B, loading 收口", c1.relChain.data && c1.relChain.data.nodes[0].path === "B-chain" &&
     c1.relChain.loading === false && c1.relChain.data.cached === true);

  // 3. 关闭后到达的响应同样丢弃(代际 + open 双守卫)
  c1.relChainClose();
  c1.relChainOpen("C", opener);
  c1.relChainClose();
  c1.pending[c1.pending.length - 1].res({ nodes: [{ path: "C-chain" }] });
  await settle();
  ok("3. 关闭后响应不落袋", c1.relChain.data === null && c1.relChain.open === false);

  // 5. 滚动即关(capture; 浮窗内部滚动/浮窗自身不关) + resize 即关
  c1.relChainOpen("A", opener);
  const focusBefore = opener.focusCalls;
  sc.fn({ target: { nodeType: 1 } });
  ok("5. 外部滚动即关(强制收口, 不回焦)", c1.relChain.open === false && opener.focusCalls === focusBefore);
  c1.relChainOpen("A", opener);
  sc.fn({ target: popInner });
  ok("5. 浮窗内部滚动不关(长链滚得动)", c1.relChain.open === true);
  sc.fn({ target: pop });
  ok("5. 目标即浮窗自身不关", c1.relChain.open === true);
  rz.fn();
  ok("5. resize 即关", c1.relChain.open === false);

  // 6. refresh: loading 中不重取; 空闲时带 refresh=1
  c1.relChainOpen("A", opener);
  c1.relChainRefresh();
  ok("6. loading 中不重取", c1.calls.filter((u) => u.includes("refresh=1")).length === 0);
  c1.pending[c1.pending.length - 1].res({ nodes: [] });
  await settle();
  c1.relChainRefresh();
  ok("6. 空闲刷新带 refresh=1", c1.calls[c1.calls.length - 1] === "/api/relocate/chain?hash=A&refresh=1");

  // ---- 4. relChainPlace 四向定位(独立 ctx) ----
  const c2 = mkCtx();
  c2.relChain.open = true;
  c2.relChain.hash = "A";
  c2.relChainPlace(anchorOf({ left: 600, width: 200, top: 60, bottom: 100 }));
  ok("4. 锚下方: left=r.right-width, top=r.bottom+8",
     c2.relChain.left === 340 && c2.relChain.top === 108 && c2.relChain.width === 460);
  c2.relChainPlace(anchorOf({ left: 0, width: 50, top: 300, bottom: 340 }));
  ok("4. 左越界夹到 pad", c2.relChain.left === 8);
  c2.relChainPlace(anchorOf({ left: 900, width: 200, top: 60, bottom: 100 }));
  ok("4. 右越界夹到 vw-width-pad", c2.relChain.left === 1024 - 460 - 8);
  c2.relChainPlace(anchorOf({ left: 600, width: 200, top: 380, bottom: 392 }));
  ok("4. 下方放得下不翻面", c2.relChain.top === 400);
  sandbox.window.innerHeight = 400;   // 极矮视口: top+360 超界 -> 翻到锚上方
  c2.relChainPlace(anchorOf({ left: 600, width: 200, top: 380, bottom: 392 }));
  ok("4. 下方放不下翻上方(max(pad, r.top-360))", c2.relChain.top === 20);
  sandbox.window.innerHeight = 800;
  c2.relChainPlace(null);
  ok("4. 无锚居中", c2.relChain.left === Math.max(8, (1024 - 460) / 2) &&
     c2.relChain.top === Math.max(8, (800 - 400) / 2));
  c2.relChain.open = false;
  c2.relChainPlace(anchorOf({ left: 600, width: 200, bottom: 100 }));
  ok("4. 关着不定位(零写入)", c2.relChain.left === Math.max(8, (1024 - 460) / 2) &&
     c2.relChain.top === Math.max(8, (800 - 400) / 2));
})().then(() => {
  console.log(JSON.stringify({
    ok: checks.filter((x) => x[1]).length, total: checks.length,
    failed: checks.filter((x) => !x[1]).map((x) => x[0]),
  }));
}).catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""

# S2-C 批 A: 跳检六态结构化视图电池(逐字段 + 强制勾选重算 + 代际/身份戳守卫) ---------------
_NODE_SKIP_STRUCTURED_PROBE = r"""
const fs = require("fs");
global.window = { AQB_DRAWER_TPL_REG: { helpers: {} } };
const src = fs.readFileSync(process.argv[1], "utf8");
eval(src + "\n;globalThis.__W2__ = window.AQB_DRAWER;");
const DM = globalThis.__W2__.methods;
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const land = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };
const rs = (n, cls, gate, start) => Array.from({ length: n }, (_, i) => ({
  cls, hash: "H" + (start + i + 1), name: "N" + (start + i + 1),
  reasons: cls === "ok" ? [] : [{ cls, gate, text: "原因" }],
}));
const mkCtx = (results, precheckOk) => {
  const c = Object.assign({}, DM, {
    memberByHash: new Map([["H1", { hash: "H1", name: "Alpha" }], ["H2", { hash: "H2", name: "Beta" }], ["H3", { hash: "H3", name: "Gamma" }]]),
    modal: { visible: false }, _skipCheckSeq: 0, midSeq: 0, dialogs: [], execs: [],
  });
  c.api = async () => ({ cmd_id: "c-pre" });
  c.waitCmd = async () => precheckOk === false ? { ok: false, error: "qB 拒绝" } : { ok: true, truth: { results: results || [] } };
  c._dlgOpen = (spec) => {
    c.dialogs.push(spec);
    c.modal = { visible: true, kind: "structured", dlg: spec, dlgActs: spec.dlgActs || {}, mid: ++c.midSeq };
    return new Promise((r) => { c._dlgResolve = r; });
  };
  c.resolveModal = (choice) => {
    if (!c.modal.visible) return;
    c.modal = { visible: false };
    const r = c._dlgResolve; c._dlgResolve = null;
    if (r) r(choice);
  };
  c.dlgOk = () => {
    const acts = (c.modal && c.modal.dlgActs) || {};
    c.resolveModal(true);
    if (typeof acts.onOk === "function") acts.onOk(true);
  };
  c._modalIsCurrent = (mid) => !!(mid && c.modal.visible && c.modal.mid === mid);
  c._skipExec = async (exec, hashes, force) => { c.execs.push({ hashes: hashes.slice(), force }); };
  return c;
};

(async () => {
  const hashes = ["H1", "H2", "H3"];
  const exec = { mode: "bulk", groupKeys: [], memberHashes: hashes };
  // 1. 进框 busy 态: 固定代价块四行 + busy + ok 禁用 + meta 空 + 无强制项
  let c = mkCtx(rs(3, "ok", "", 0), true);
  const p1 = c._skipCheckDialog(hashes, exec);
  const v0 = c.dialogs[0];
  ok("进框 busy: 代价块四行逐字段", v0.blocks[0].title === "跳检的代价" && v0.blocks[0].tone === "warn" &&
     v0.blocks[0].rows.length === 4 && v0.blocks[0].rows[0].name === "统计清零" &&
     v0.blocks[0].rows[3].name === "H&R 在管");
  ok("进框 busy: busy 文案 + ok 禁用 + meta 空 + 无强制项", v0.busy === "正在检查前置条件…" &&
     v0.ok.disabled === true && v0.ok.text === "跳检 3 个" && v0.meta.length === 0 && v0.opts.length === 0);
  ok("进框 hero 为计数", v0.hero.kind === "count" && v0.hero.text === "3 个种子");
  await land();
  ok("全 ok 落袋: busy 清空 + 只留代价块 + ok 可用", c.modal.dlg.busy === "" &&
     c.modal.dlg.blocks.length === 1 && c.modal.dlg.ok.text === "跳检 3 个" &&
     !c.modal.dlg.ok.disabled && c.modal.dlg.meta.join("|") === "可跳检 3|需强制 0|禁止 0");
  c.dlgOk(); await p1;
  ok("全 ok 提交: 全量 hashes 不带 force", c.execs.length === 1 && c.execs[0].force === false &&
     c.execs[0].hashes.join(",") === "H1,H2,H3");

  // 2. 混合态: 需强制块 + 危险项默认关; 勾选经 recompute 重算, 不结算 Promise
  c = mkCtx([...rs(2, "ok", "", 0), ...rs(1, "force", "dedup", 2)], true);
  const p2 = c._skipCheckDialog(hashes, exec);
  await land();
  let v = c.modal.dlg;
  ok("混合态: 需强制块 + 危险项默认关 + ok 只数可跳检", v.blocks.length === 2 &&
     v.blocks[1].title === "需强制" && v.blocks[1].note === "1 个" &&
     v.opts[0].label === "仍要强制跳检 1 个" && v.opts[0].checked === false && v.opts[0].danger === true &&
     v.ok.text === "跳检 2 个可跳检" && !v.ok.disabled);
  v.opts[0].checked = true;
  c.modal.dlgActs.recompute(v);
  ok("勾选后重算: 强制文案 + 可用, 不结算(框内动作硬约束)", v.ok.text === "强制跳检全部 3 个" &&
     !v.ok.disabled && c.execs.length === 0);
  c.dlgOk(); await p2;
  ok("强制提交: 全量 hashes + force=true", c.execs.length === 1 && c.execs[0].force === true &&
     c.execs[0].hashes.join(",") === "H1,H2,H3");

  // 2b. 混合态未勾选: 危险项默认关, 直接确认只送 ok 子集且不带 force
  c = mkCtx([...rs(2, "ok", "", 0), ...rs(1, "force", "dedup", 2)], true);
  const p2b = c._skipCheckDialog(hashes, exec);
  await land();
  v = c.modal.dlg;
  ok("混合态未勾选: 危险项关 + ok 只数可跳检", v.opts[0].checked === false &&
     v.ok.text === "跳检 2 个可跳检" && !v.ok.disabled);
  c.dlgOk(); await p2b;
  ok("混合未勾选提交: 只送 ok 子集且 force=false", c.execs.length === 1 &&
     c.execs[0].force === false && c.execs[0].hashes.join(",") === "H1,H2");

  // 3. force-only: 确认默认禁用并给提示; 勾选后才解禁
  c = mkCtx(rs(2, "force", "dedup", 0), true);
  const p3 = c._skipCheckDialog(["H1", "H2"], { mode: "single", hash: "H1" });
  await land();
  v = c.modal.dlg;
  ok("只有需强制: ok 禁用 + 提示 + 危险项 2 个", v.ok.disabled === true &&
     v.ok.tip === "只能强制跳检，先勾选强制" && v.opts[0].label === "仍要强制跳检 2 个");
  v.opts[0].checked = true; c.modal.dlgActs.recompute(v);
  ok("force-only 勾选后解禁", !v.ok.disabled && v.ok.text === "强制跳检全部 2 个");
  c.dlgOk(); await p3;

  // 4. 含 blocked: error 块 + 硬闸禁用 + 无强制项; 取消零提交
  c = mkCtx([...rs(1, "blocked", "filelist", 0), ...rs(2, "ok", "", 1)], true);
  const p4 = c._skipCheckDialog(hashes, exec);
  await land();
  v = c.modal.dlg;
  ok("含禁止: error 禁止块 + 硬闸提示 + 无强制项", v.blocks[1].tone === "error" &&
     v.blocks[1].title === "禁止" && v.blocks[1].note === "1 个" && v.ok.disabled === true &&
     v.ok.tip === "有 1 个目标被禁止跳检，先解决原因" && v.opts.length === 0);
  c.resolveModal(false); await p4;
  ok("禁止态取消零提交", c.execs.length === 0);

  // 5. D10 降级: 预检未完成块(计数不在块里/已在 meta) + 尾句 + ok 可用不带强制项 + 提交全量
  c = mkCtx(null, false);
  const p5 = c._skipCheckDialog(hashes, exec);
  await land();
  v = c.modal.dlg;
  ok("降级: 预检未完成块 + 尾句 + ok 可用无强制项", v.blocks[1].title === "预检未完成" &&
     v.blocks[1].rows[0].text === "qB 拒绝" &&
     v.blocks[1].foot === "后端闸门仍会在执行时拦截" &&
     v.ok.text === "跳检 3 个" && !v.ok.disabled && v.opts.length === 0 && v.meta.length === 0);
  c.dlgOk(); await p5;
  ok("降级提交: 全量 hashes 不带 force", c.execs.length === 1 && c.execs[0].force === false);

  // 6. 代际/身份戳守卫: 迟到回执不得污染已失效的框
  c = mkCtx(rs(3, "ok", "", 0), true);
  const p6 = c._skipCheckDialog(hashes, exec);
  c._skipCheckSeq++;
  await land();
  ok("seq 代际守卫: 迟到回执不落框", c.modal.dlg.busy === "正在检查前置条件…");
  c.resolveModal(false); await p6;
  c = mkCtx(rs(3, "ok", "", 0), true);
  const p7 = c._skipCheckDialog(hashes, exec);
  c.resolveModal(false); await Promise.resolve();
  c.modal = { visible: true, mid: 999 };  // 取消跳检框后开无关 modal
  await land();
  ok("身份戳守卫: 新框不被旧回执覆写", c.modal.dlg === undefined);
})().then(() => {
  console.log(JSON.stringify({
    ok: checks.filter((x) => x[1]).length, total: checks.length,
    failed: checks.filter((x) => !x[1]).map((x) => x[0]),
  }));
}).catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""

# S2-C 批 A: 迁移方式确认结构化视图电池(目录别名/仅现有文件两分支 + 取消回设定位置框) --------
_NODE_RELOCATE_GATE_PROBE = r"""
const fs = require("fs");
global.window = { AQB_DRAWER_TPL_REG: { helpers: {} } };
const src = fs.readFileSync(process.argv[1], "utf8");
eval(src + "\n;globalThis.__W2__ = window.AQB_DRAWER;");
const DM = globalThis.__W2__.methods;
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const land = async () => { for (let i = 0; i < 8; i++) await Promise.resolve(); };
const item = (over) => Object.assign({ cls: "confirm", form: "file_links", save_path: "R:/src", target: "R:/dst", reasons: [], notes: [] }, over);
const rcpt = (items) => ({ truth: { summary: { confirm: items.length }, results: items } });
const mkCtx = () => {
  const c = Object.assign({}, DM, {
    modal: { visible: false }, midSeq: 0, opens: [], reopens: [],
    moveTargets: { groupKeys: [], memberHashes: ["H1"] }, moveScope: "bulk", moveSingleHash: null,
    movePathInput: "R:/orig", toasts: [],
  });
  c._dlgOpen = (spec) => {
    c.opens.push(spec);
    c.modal = { visible: true, kind: "structured", dlg: spec, dlgActs: spec.dlgActs || {}, mid: ++c.midSeq };
    return new Promise((r) => { c._dlgResolve = r; });
  };
  c.resolveModal = (choice) => {
    if (!c.modal.visible) return;
    c.modal = { visible: false };
    const r = c._dlgResolve; c._dlgResolve = null;
    if (r) r(choice);
  };
  c.openMoveDialog = (...args) => { c.reopens.push(args); };
  c.toast = (title, kind, ms, opts) => c.toasts.push({ title, kind, detail: (opts && opts.detail) || "" });
  return c;
};

(async () => {
  // 1. 目录别名分支: 警示块 + 目标明细块 + lead 单点 + 取消回设定位置框带原路径
  let c = mkCtx();
  const g1 = c._relocateConfirmGate(rcpt([item({ form: "dir_alias" })]));
  await land();
  let v = c.modal.dlg;
  ok("别名分支: confirm/warn/标题/hero/单钮", v.cls === "confirm" && v.tone === "warn" &&
     v.title === "迁移方式需确认" && v.hero.text === "1 个目标" &&
     v.ok.text === "确认迁移" && v.cancel === "取消");
  ok("meta 单点: 确认前不改动句子只进 meta(逐字含半角冒号)", !v.lead &&
     v.meta.join("") === "确认前不做任何改动: 不建任务，不动 qB" &&
     v.blocks.every((b) => b.foot.indexOf("确认前不做任何改动") < 0));
  ok("别名块逐字段 + 目标明细沿用 _relocateConfirmRows", v.blocks.length === 2 &&
     v.blocks[0].tone === "warn" && v.blocks[0].title === "目录别名" &&
     v.blocks[0].note === "影响以后新增" &&
     v.blocks[0].foot === "该目录会指向新位置，以后新增或写入的文件也会落到新目标路径。" &&
     v.blocks[1].title === "目标" &&
     v.blocks[1].rows.some((r) => r.name === "迁移形态" && /目录别名/.test(r.count)));
  c.resolveModal(false);
  v = c.opens[0].dlgActs;  // resolve 后从 spec 取回调, 与 dlgCancel 同序
  v.onCancel();
  ok("取消回设定位置框: 同一重开函数带原路径", (await g1) === false && c.reopens.length === 1 &&
     c.reopens[0][1] === "bulk" && c.reopens[0][3] === "R:/orig");

  // 2. 仅现有文件分支: info 说明块; 确认不重开
  c = mkCtx();
  const g2 = c._relocateConfirmGate(rcpt([item()]));
  await land();
  v = c.modal.dlg;
  ok("现有文件分支: info 说明块逐字段", v.blocks.length === 2 && v.blocks[0].tone === "info" &&
     v.blocks[0].title === "现有文件" && v.blocks[0].note === "不影响以后新增" &&
     v.blocks[0].foot === "只链接本组现有文件，以后新增的种子仍按各自保存路径落盘。" &&
     v.blocks[1].rows.some((r) => r.name === "未来种子" && /不受影响/.test(r.count)));
  c.resolveModal(true);
  ok("确认结算 true 且零重开", (await g2) === true && c.reopens.length === 0);

  // 3. 无明细: 不弹框, 只 warn toast, 零重开
  c = mkCtx();
  const g3 = c._relocateConfirmGate({ truth: { results: [] } });
  ok("无明细: 不弹框 + warn 提示 + 返回 false", (await g3) === false &&
     c.opens.length === 0 && c.toasts.length === 1 && c.toasts[0].kind === "warn");
})().then(() => {
  console.log(JSON.stringify({
    ok: checks.filter((x) => x[1]).length, total: checks.length,
    failed: checks.filter((x) => !x[1]).map((x) => x[0]),
  }));
}).catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""

# S2-C 批 A: 部分组移动补全/撤销电池(默认不补全 + 逐字段重算 + 取消回设定位置框) -------------
_NODE_PARTIAL_MOVE_PROBE = r"""
const fs = require("fs");
global.window = { AQB_DRAWER_TPL_REG: { helpers: {} } };
const src = fs.readFileSync(process.argv[1], "utf8");
eval(src + "\n;globalThis.__W2__ = window.AQB_DRAWER;");
const DM = globalThis.__W2__.methods;
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
const land = async () => { for (let i = 0; i < 8; i++) await Promise.resolve(); };
const partials = [{ key: "gA", name: "Alpha", sel: 1, total: 2 }];
const mkCtx = () => {
  const c = Object.assign({}, DM, {
    modal: { visible: false }, midSeq: 0, opens: [], reopens: [],
    moveTargets: { groupKeys: [], memberHashes: ["H1"] }, moveScope: "", moveSingleHash: null,
    movePathInput: "R:/orig",
  });
  c._partialGroupsSummary = (ps) => ps && ps.length
    ? { names: ps.slice(0, 3).map((p) => "「" + p.name + "」").join(""), sel: 1, total: 2, gap: 1 } : null;
  c._delExpandHashes = (keys, hashes) => ["H2"];
  c._deleteMembers = (keys, hashes) => (hashes || []).map((h) => ({ hash: h }));
  c._dlgOpen = (spec) => {
    c.opens.push(spec);
    c.modal = { visible: true, kind: "structured", dlg: spec, dlgActs: spec.dlgActs || {}, mid: ++c.midSeq };
    return new Promise((r) => { c._dlgResolve = r; });
  };
  c.resolveModal = (choice) => {
    if (!c.modal.visible) return;
    c.modal = { visible: false };
    const r = c._dlgResolve; c._dlgResolve = null;
    if (r) r(choice);
  };
  c.openMoveDialog = (...args) => { c.reopens.push(args); };
  return c;
};

(async () => {
  // 1. 初始态: 默认不补全, error 块逐组已选 x/y, 左钮补入数来自 _delExpandHashes
  let c = mkCtx();
  const g1 = c._partialMoveConfirmGate(partials);
  await land();
  let v = c.modal.dlg;
  ok("初始: confirm/danger + hero 1 个种子 + 目标位置", v.cls === "confirm" && v.tone === "danger" &&
     v.title === "移动" && v.hero.text === "1 个种子" &&
     v.meta.join("") === "目标位置 R:/orig");
  ok("初始: error 部分组块逐字段", v.blocks.length === 1 && v.blocks[0].tone === "error" &&
     v.blocks[0].title === "部分组" && v.blocks[0].note === "1 个成员缺文件" &&
     v.blocks[0].rows[0].name === "辅种组 Alpha" && v.blocks[0].rows[0].count === "已选 1/2" &&
     v.blocks[0].foot === "组内共享同一份文件，搬走后其余成员会缺文件。" &&
     !v.lead);
  ok("初始: 补全左钮 + 仍要移动 + 默认未补全", v.expand.text === "整组一起移动(补入 1 个)" &&
     v.expand.on === false && v.ok.text === "仍要移动" && v.cancel === "取消");

  // 2. 点左钮补全: 只改 modal.dlg + 调用方目标集, 不结算 Promise
  const acts = c.opens[0].dlgActs;
  acts.onExpand(v);
  ok("补全: hero 变大 + ok 块 + 左钮变撤销 + 确认变开始移动", v.hero.text === "2 个种子" &&
     v.blocks[0].tone === "ok" && v.blocks[0].title === "已补全" &&
     v.blocks[0].note === "整组 · 已补入 1 个成员" &&
     v.blocks[0].foot === "补进来的成员共享同一份物理文件，实际占用不变。" &&
     v.expand.text === "撤销补全" && v.expand.on === true && v.ok.text === "开始移动" &&
     c.reopens.length === 0);
  ok("补全: 调用方选中集并入补入成员", c.moveTargets.memberHashes.join(",") === "H1,H2");
  c.resolveModal(true);
  ok("补全后确认: gate 返回 true", (await g1) === true);

  // 3. 再点撤销: 回到初始态, 选中集复原
  c = mkCtx();
  const g2 = c._partialMoveConfirmGate(partials);
  await land();
  v = c.modal.dlg;
  const acts2 = c.opens[0].dlgActs;
  acts2.onExpand(v);
  acts2.onExpand(v);
  ok("撤销补全: hero/块/左钮/确认/选中集全部回初始", v.hero.text === "1 个种子" &&
     v.blocks[0].tone === "error" && v.expand.text === "整组一起移动(补入 1 个)" &&
     v.expand.on === false && v.ok.text === "仍要移动" &&
     c.moveTargets.memberHashes.join(",") === "H1");
  c.resolveModal(false);
  acts2.onCancel();
  ok("取消: gate false + 回设定位置框带原路径 + 选中集复原", (await g2) === false &&
     c.reopens.length === 1 && c.reopens[0][3] === "R:/orig" &&
     c.moveTargets.memberHashes.join(",") === "H1");

  // 4. 聚合解析不出: 静默直发, 不弹框
  c = mkCtx();
  ok("无部分组聚合: 不弹框直发", (await c._partialMoveConfirmGate([])) === true && c.opens.length === 0);

  // 5. 单种子入口: 补全必须切 bulk 通道, 撤销/取消还原单种子 hash
  c = mkCtx();
  c.moveSingleHash = "H1";
  const g5 = c._partialMoveConfirmGate(partials);
  await land();
  v = c.modal.dlg;
  const acts5 = c.opens[0].dlgActs;
  acts5.onExpand(v);
  ok("单种子补全: 清 moveSingleHash 走 bulk, 显示集与提交集一致", c.moveSingleHash === "" &&
     c.moveTargets.memberHashes.join(",") === "H1,H2");
  acts5.onExpand(v);
  ok("单种子撤销: 还原 moveSingleHash 与单种子集", c.moveSingleHash === "H1" &&
     c.moveTargets.memberHashes.join(",") === "H1");
  acts5.onExpand(v);
  c.resolveModal(false);
  acts5.onCancel();
  ok("单种子补全后取消: 还原 moveSingleHash 重开", c.moveSingleHash === "H1" &&
     c.reopens.length === 1 && c.reopens[0][2] === "H1");
  await g5;
})().then(() => {
  console.log(JSON.stringify({
    ok: checks.filter((x) => x[1]).length, total: checks.length,
    failed: checks.filter((x) => !x[1]).map((x) => x[0]),
  }));
}).catch((e) => { console.error(e && e.stack || e); process.exit(1); });
"""


def test_r4_share_limits_sentinel():
    """R5#60(major) 修复回归: editShareLimits 哨兵 -2 与后端 commands_limit.py 对齐 + 校验域 + 文案"""
    report = _run_probe(_NODE_SHARE_LIMITS_PROBE, bundle_file("drawer.js"))
    _assert_battery(report, "分享率哨兵电池")


def test_r4_drawer_del_receipt_close():
    """R5#61 修复回归 + 26-12-12-1431 §3.8 + review F5: drawerDel 按删除回执 ok 收口
    且只收同一 hash 的抽屉; _deleteFlow 回执按 code 分三档(partial_group/missing/通用 error),
    失败不清选择、成功恰好清一次; 补全态提交的 bulk hashes 含补入成员"""
    report = _run_probe(_NODE_DRAWER_DEL_PROBE, bundle_file("drawer.js"), _shared_path("delete_flow.js"))
    _assert_battery(report, "抽屉删除回执收口电池")


def test_r4_deco_fingerprint_pair():
    """R5#56: 装饰记忆化指纹对 build->hit 往返(未脏行必命中 / 逐槽必失配 / 还原复命中)"""
    report = _run_probe(_NODE_DECO_FP_PROBE, _shared_path("decorate.js"))
    _assert_battery(report, "装饰指纹对电池")


def test_r4_delete_details_rows():
    """R5#145 + 26-12-12-1431 §3.1/3.5/3.7 + review F5/F6: 删除框视图模型
    (_hrRiskOf/_deleteView) + 交互状态机 + 汇报默认优先级与锁三态 + 补全集合真实算法
    (并集/去重/virtual 豁免) + 排版纯函数与模板出口(chips 两态/锁标题/段切分/中段省略)"""
    report = _run_probe(_NODE_DELETE_DETAILS_PROBE, _shared_path("delete_flow.js"))
    _assert_battery(report, "删除明细行电池")


def test_r4_relocate_confirm_rows():
    """R5#69 + 26-12-02-0054 S3 + D18/D30: _relocateConfirmRows 纯函数 + confirm 回路 +
    探测中模态/真点关闭窗口(后台继续)/Esc 取消/晚到终态收口/两层失败窗(env 分类 + 三路径)
    桩驱动; F1(major) 晚到 ok+confirm>0 先读 confirm 桶走确认回路, 不谎报成功
    (确认重发/取消提示/回执兜底/confirm=0 成功); D30 真关窗后晚到 confirm 只通知不弹框"""
    report = _run_probe(_NODE_RELOCATE_CONFIRM_PROBE, bundle_file("drawer.js"))
    _assert_battery(report, "迁移确认回路电池")


def test_r4_skip_check_structured_six_states():
    """S2-C 批 A: 跳检六态结构化视图逐字段 + 强制勾选经 recompute 重算 + 混合未勾选只送 ok 子集
    且 force=false + 代际/身份戳守卫"""
    report = _run_probe(_NODE_SKIP_STRUCTURED_PROBE, bundle_file("drawer.js"))
    _assert_battery(report, "跳检六态结构化电池")


def test_r4_relocate_gate_structured():
    """S2-C 批 A: 迁移方式确认两分支结构化字段 + 取消经 dlgActs.onCancel 回设定位置框带原路径"""
    report = _run_probe(_NODE_RELOCATE_GATE_PROBE, bundle_file("drawer.js"))
    _assert_battery(report, "迁移方式确认结构化电池")


def test_r4_partial_move_expand_structured():
    """S2-C 批 A: 部分组移动默认不补全 + expand 补全/撤销逐字段重算 + 选中集同步 + 取消回原路径
    + 单种子补全清 moveSingleHash 切 bulk 提交通道且撤销/取消还原"""
    report = _run_probe(_NODE_PARTIAL_MOVE_PROBE, bundle_file("drawer.js"))
    _assert_battery(report, "部分组补全撤销结构化电池")


def test_r4_relocate_probe_continuation_dispatch():
    """26-12-02-0054 S3: 晚到同 cmd_id 终态跨 waitCmd 分派 —— warn 不早收/异 id 不误收/
    一次性消费/二次写丢弃/waiter 与待续并存/取消后事件丢弃"""
    report = _run_probe(_NODE_PROBE_CONTINUATION_PROBE, _shared_path("commands.js"))
    _assert_battery(report, "探测待续分派电池")


def test_r4_drawer_clamp_height():
    """R5#68: _drawerClampHeight 边界(240 下界 / 70vh 上界 / 极小视口 min-max 互换 / 取整)"""
    report = _run_probe(_NODE_CLAMP_PROBE, bundle_file("drawer.js"))
    _assert_battery(report, "面板高度夹取电池")


def test_r4_relocate_chain_popover():
    """R5#148: 路径链浮窗行为(vm 桩): 开关翻转 / seq 代际守卫 / relChainPlace 四向定位 / 滚动即关"""
    report = _run_probe(_NODE_REL_CHAIN_PROBE, _shared_path("relocate_chain.js"))
    _assert_battery(report, "路径链浮窗电池")


def test_r4_emptyhost_deadvar_gone():
    """R5#62: emptyHost 死变量删除后不回潮; 换代守卫注释与现状对齐(摘桥路径兜住)"""
    js = read_shared("drawer_templates.js")
    assert "emptyHost" not in js, "emptyHost 死变量回潮(赋值后零读者)"
    assert "var _k in old" not in js, "死变量配套的空遍历残留"
    # 注释不再声称「old 空 => 必须换代」的判别在本循环实现; 指名 _dtUnmountOne 摘桥兜住
    assert "_dtUnmountOne 摘桥兜住" in js, "换代守卫注释须与现状对齐(指名 _dtUnmountOne 摘桥路径)"
    # 现行换代判据(同 seg 锚元素被换)保持原样
    assert "old[s] !== seen[t][s]" in js, "同 seg 锚元素被换的换代判据不得被误删"
