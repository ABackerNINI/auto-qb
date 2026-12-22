/* auto-qb WEB UI · 种子转移交互流(计划 26-10-31-0306 W4 前半/T6)
 *
 * 分工:
 *   本文件              转移交互的**触发单点**: 菜单读侧(启用目标列表) + 触发钩子 transferOpen
 *   ctx_menu.js         「转移到」父项注册(kind:"submenu" + subName:"transfer", 四支各一项,
 *                       布局可经 web.ctx_menu 定制 —— 与其它菜单项同一套注册/合并/渲染体系)
 *   tpl/ctx-menus.html  submenu 骨架(父项/子项骨架各一份, 四支与「更多操作」共用)
 *   transfer_targets.js 设置页目标编辑器(T5, 写侧) —— 本文件只读配置, 不写树
 *
 * 读侧数据(菜单子项 = config.web.transfer.targets 中 enabled=true 的目标, D5):
 *   GET /api/config 现拉, 缓存进 trTargets(state.js, 整表替换) —— 菜单渲染只读缓存:
 *     (1) 登录后预拉一次(lifecycle.js / auth.js 的 loadWebFlags 调用点旁边);
 *     (2) 设置页保存成功后重拉(config_editor.js cfgSave, 与 loadWebFlags 同节奏);
 *     (3) 展开「转移到」子面板时重拉(menu.js openSub 钩子, 收窄外部改配置的陈旧窗)。
 *   三处都只**刷新缓存**, 渲染永远读 trTargets; 拉取失败保持上次缓存(菜单是瞬态浮层,
 *   不 toast 不打断, 下次展开再试)。目标按 name 寻址(与 POST /api/transfer/run 的
 *   target_id 同口径, 也与 ttTest 一致) —— 无名/未启用的目标不进菜单。
 *
 * 触发钩子(T7, 本任务实现):
 *   transferOpen(targetId, hashes) —— 确认弹窗四段式(预检 -> 明细 -> 执行 -> 结算, 参照
 *   delete_flow.js::_deleteFlow 范本); 菜单与未来入口一律只把 (target_id, hashes) 交到
 *   这里, 不自带任何弹窗/预检/执行逻辑(范围守恒: T6 只做菜单, 弹窗是本文件)。
 *
 * 四段式分工(T7 实测口径):
 *   预检(前端轻量, 后端无独立预检路由, 不新开): 目标存在+启用(trTargets 缓存) / 逐 hash
 *     在当前列表表态(memberByHash = groups ∪ singles ∪ torrents 全量) / 状态门预演(与
 *     orchestrator.gate_verdict 同口径: missingFiles / 下载管线态 / 白名单外未知态 -> 将跳过)。
 *     预检能拦的(目标失效 / hash 失效 / 状态门)给出「将跳过及原因」且**不投递**;
 *     export 可用性与目标连通性前端无轻量判据, 后置到执行段失败分类(EXPORT_FAILED /
 *     AUTH_FAILED / ADD_FAILED / VERIFY_*), 由回执逐项结算。
 *   明细(单弹窗, 复用 structured_dialog::_dlgOpen 的结构化框, 不新增 tpl 分片):
 *     目标名/类型 / 数量 / 将跳过及原因 / 字段清单(按 target.fields 开关) / 改写路径预览
 *     (trMapSavePath: 有序前缀替换、首条命中、只作用保存路径终值 —— 与 orchestrator.
 *     map_save_path 逐位同语义, 守阵 test_transfer_flow_confirm.py 用后端真函数对账) /
 *     跳检警示(skip_check 开时) / 「仅本次保留源种子」勾选带锁(默认 = 锁定值或不保留, D1/D7)。
 *   执行: 确认后 POST /api/transfer/run 走 waitCmd(超时随批量放大); _transferRunning
 *     单飞闸禁重复触发; 受理段 = POST 成功返回 cmd_id 后才本地渲染 pending「后台验证中」
 *     (仅供可见, 不结算 —— 后端不推受理信号), 双跳竞态 settled 局部标记防终态被降级。
 *   结算(批量管线三件套: waitCmd 回执 + toast 三态 + setRowIcon 行内图标): 回执 truth.
 *     results 逐项只读机器键 status/reason/code 落图标(success/failed/其余 -> ok/error/warn,
 *     原因进图标 tooltip; 中文键在回执里但前端不再按中文词分流); toast 按失败>跳过>全成
 *     三态给计数与首因; truth 缺失不谎称成功(统一 warn, reannounce 同口径)。只把成功且
 *     code != source_delete_failed 的行移出选中集, 失败/跳过/源未删行保持选中。
 *
 * !不变量文案: 转移只移任务不动数据 —— 弹窗 body 明示「目标添加并验证成功后才删源任务
 *   (仅任务, 不删文件)」; 任何不成功路径源保留由后端 orchestrator 保证。
 * !装载序: 三份 index.html 清单里本文件排在 transfer_targets.js 之后、app.js 之前(app.js
 *   末尾 app.mixin 注入, 启动时要读 window.AQB_*)。
 * !与其它 mixin 同款: 方法名是全局命名空间(跨 mixin 重名会被静默合并盖掉且不报错,
 *   _scan_mixin_wiring 钉这种形态) —— 本文件方法全走 transfer 与 ctxTransfer 前缀。
 * !顶层 const/function 全走 TR_ / trMap 前缀(classic script 顶层声明共享全局词法环境,
 *   跨文件撞名 = 整文件 SyntaxError, 见 pitfalls/web-ui/classic-script-top-level-const-collision)。
 */

/* 状态门预演集(与 transfer/orchestrator.py 的 gate 判据同口径; 守阵
 * test_transfer_flow_confirm.py 从后端真值逐位对账, 两处漂移当场红) */
const TR_GATE_MISSING_FILES = "missingFiles";
const TR_GATE_PIPELINE_STATES = [
  "metaDL", "downloading", "stalledDL", "queuedDL", "checkingDL", "allocating", "forcedDL",
];
const TR_GATE_ALLOWED_STATES = [
  "uploading", "stalledUP", "pausedUP", "stoppedUP", "queuedUP", "forcedUP", "checkingUP",
  "pausedDL", "stoppedDL", "error",
];
/* 状态 token -> 中文显示词(文案单点 shared/wording.js; 隔离载入缺表时映射不到保留原 code 兜底)。
 * 门集合常量仍是内部标识, 不因文案收敛改名。 */
const TR_STATE_CN = (window.AQB_WORDING && window.AQB_WORDING.STATE_CN) || {};

/* 分隔符归一(比对口径单点, 与后端 orchestrator._path_sep_norm 同语义): 反斜杠归一为
 * 正斜杠, 单字符换单字符保长 —— 折叠空间命中位置/长度回原串仍成立(见 pitfalls/backend/
 * fs-pathmap-tristate 的「折叠空间匹配、原串切片」纪律), 不做大小写折叠, 不动 to。
 * 两处漂移 = 弹窗预览与实际改写不一致, 守阵 test_tf_map_save_path_parity 双向用例对账。 */
function trSepNorm(p) {
  return String(p == null ? "" : p).replace(/\\/g, "/");
}
/* 保存路径改写(前端预览单点, 语义与 orchestrator.map_save_path 逐位一致):
 * 有序 from->to 前缀替换、首条命中生效、无命中原样; 只作用于保存路径终值(调用方保证)。
 * 比对在分隔符归一空间(trSepNorm)进行 —— from 配成正斜杠、save_path 是 qB Windows
 * 回读的反斜杠形态(或反之)同样命中; 命中后仍对**原串**做前缀替换(归一保长,
 * from.length 在原串上成立), to 原样拼接不做归一。
 * 入参 rules 是配置树形状([{from, to}, ...], 标量全字符串); 挂 window 供守阵探针
 * 用后端真函数对账, 不用正则剖 JS 源码。 */
function trMapSavePath(savePath, rules) {
  const sp = String(savePath == null ? "" : savePath);
  const list = Array.isArray(rules) ? rules : [];
  for (const rule of list) {
    const from = String((rule && rule.from != null) ? rule.from : "");
    if (from && trSepNorm(sp).startsWith(trSepNorm(from))) {
      return String((rule && rule.to != null) ? rule.to : "") + sp.slice(from.length);
    }
  }
  return sp;
}
window.AQB_TRANSFER_MAP_SAVE_PATH = trMapSavePath;
/* 状态门预演集同款挂载(守阵探针与后端 orchestrator 真值对账用)。
 * !先聚成常量再挂 window(不是 `window.X = {...}` 字面量形态) —— bundle 守阵把
 *   该形态识别为 mixin 待注入面, 而这是纯数据挂载点(AQB_TRANSFER_FIELDS 同款)。 */
const TR_GATE_STATES = {
  missing: TR_GATE_MISSING_FILES,
  pipeline: TR_GATE_PIPELINE_STATES,
  allowed: TR_GATE_ALLOWED_STATES,
};
window.AQB_TRANSFER_GATE_STATES = TR_GATE_STATES;

window.AQB_TRANSFER_FLOW = {
  methods: {
    /* ---------------------------------------------------------- 读侧缓存 */
    /* GET /api/config -> web.transfer.targets 缓存进 trTargets(整表替换, 失败保持旧缓存)。
     * 走配置树而非 /api/webui/flags: targets 是完整配置结构且会随设置页保存变化, 与
     * transfer_targets.js::ttList 同一份真值(磁盘树), 不另造下发通道。 */
    async transferTargetsReload() {
      try {
        const conf = await this.api("/api/config");
        const config = conf && conf.tree && conf.tree.config ? conf.tree.config : {};
        const web = config.web && typeof config.web === "object" ? config.web : {};
        const transfer = web.transfer && typeof web.transfer === "object" ? web.transfer : {};
        this.trTargets = Array.isArray(transfer.targets) ? transfer.targets : [];
      } catch (e) {
        /* 保持上次缓存: 不打断菜单(下次展开再试) */
      }
    },
    /* 「转移到」子面板的子项(注册表 ctxRenderLayer 经 vm 调用; **恒返回 >= 1 项** ——
     * 无启用目标时给空态灰项「未配置目标, 去设置」, 子面板永不空)。子项形状与注册表
     * 渲染项同构(id/kind/label/note/icon/cls/gated/title/act/level), 走同一条子项骨架。 */
    ctxTransferMenuItems() {
      const hashes = this.ctxTransferHashes();
      const items = [];
      for (const t of this.trTargets || []) {
        const name = String((t && t.name) || "").trim();
        if (!name || !this.cfgTruthy(t && t.enabled)) continue;
        items.push({
          id: "transfer:" + name,
          kind: "item",
          label: name,
          note: "",
          icon: { cls: "", use: "#i-hdd" },
          cls: "",
          gated: false,
          title: "",
          act: (vm) => vm.transferOpen(name, hashes),
          level: 1,
        });
      }
      if (!items.length) {
        items.push({
          id: "transfer-empty",
          kind: "item",
          label: "未配置目标，去设置",
          note: "",
          icon: { cls: "", use: "#i-settings" },
          cls: "muted",  // 灰态(样式诉求)但不禁用: gated 现专指完全禁用, 本项仍可点跳设置卡
          gated: false,
          title: "",
          act: (vm) => vm.ctxTransferGoSettings(),
          level: 1,
        });
      }
      return items;
    },
    /* 当前菜单作用对象的 hash 全集 —— 四支统一走作用域单点 selection.js::_ctxScope:
     * multi = 选中集(组 key 按成员闭包展开) / episode = menu.episode.hashes /
     * member = menu.hash / group = 该组成员闭包; D5「选中集优先, 否则整组成员」的语义
     * 由 _scopeResolve 承担, 这里不做第二套判据。菜单渲染时求值 = 开层快照(D5)。
     * !closure 是去重后的 hash 全集(组 key 的成员已展开), 正是 /api/transfer/run 的
     *   hashes[] 口径 —— 不送组 key(后端只认 hash)。 */
    ctxTransferHashes() {
      const d = this._ctxScope();
      return d && d.closure ? Array.from(d.closure) : [];
    },
    /* 空态灰项: 收菜单 -> 进设置页 -> 落「WebUI」卡(现有导航机制 openSettings + hubGo) */
    ctxTransferGoSettings() {
      this.menu.visible = false;
      this.openSettings().then(() => this.hubGo("webui"));
    },

    /* ---------------------------------------------------------- 触发钩子(T7 四段式) */
    /* 预检段(前端轻量): 目标存在+启用 / 逐 hash 在当前列表态 / 状态门预演。
     * 返回 {err} = 开不了弹窗(目标侧问题, toast 后返回); 否则 {target, send, skips}:
     * send = 预检放行、确认后真正投递的 hashes; skips = [{hash, reason}] 预检拦截项
     * (确认弹窗明示「将跳过及原因」, 执行时不投递 —— 与后端 gate_verdict 的跳过同口径,
     * 源任务与数据文件都不动)。export 可用性/目标连通性不在预检面(见文件头四段式分工)。 */
    _transferPrecheck(targetId, hashes) {
      const targets = Array.isArray(this.trTargets) ? this.trTargets : [];
      const want = String(targetId || "").trim();
      const target = targets.find((t) => String((t && t.name) || "").trim() === want);
      if (!target) return { err: `转移目标不存在或已改名: ${want}(见设置页「种子转移」)` };
      if (!this.cfgTruthy(target.enabled)) {
        return { err: `转移目标未启用: ${want}(在设置页「种子转移」里打开启用开关)` };
      }
      const seen = new Set();
      const send = [];
      const skips = [];
      for (const raw of Array.isArray(hashes) ? hashes : []) {
        const hash = String(raw || "");
        if (!hash || seen.has(hash)) continue;
        seen.add(hash);
        const m = this.memberByHash ? this.memberByHash.get(hash) : null;
        if (!m) {
          skips.push({ hash: hash, reason: "当前列表里找不到该种子(可能已被删除)" });
          continue;
        }
        const gate = this._transferGateText(String(m.state || ""));
        if (gate) {
          skips.push({ hash: hash, reason: gate });
          continue;
        }
        send.push(hash);
      }
      return { target: target, send: send, skips: skips };
    },
    /* 状态门预演单点: 拦截返回原因文案, 放行返回 ""。三档判据与文案同
     * orchestrator.gate_verdict 逐位一致(守阵用后端真值对账), 差别只在结果消费方向:
     * 后端落「跳过」回执, 前端在弹窗里先给「将跳过及原因」且不投递。 */
    _transferGateText(state) {
      if (state === TR_GATE_MISSING_FILES) return "源数据文件已丢失, 不可转移";
      if (TR_GATE_PIPELINE_STATES.includes(state)) return `下载管线态(${TR_STATE_CN[state] || state}), 不可转移`;
      if (!TR_GATE_ALLOWED_STATES.includes(state)) return `未知状态(${TR_STATE_CN[state] || state || "空"}), 保守拦截`;
      return "";
    },
    /* 字段清单文案: 按 target.fields 开关(window.AQB_TRANSFER_FIELDS 单点, 键序=展示序;
     * 缺键回退模板默认 = ttFieldOn 同口径)。保存路径锁死必开, 单独注记不进开关列表。 */
    _transferFieldList(target) {
      const fields = target && target.fields && typeof target.fields === "object" ? target.fields : {};
      const defs = window.AQB_TRANSFER_FIELDS || [];
      const on = [];
      for (const f of defs) {
        if (f.key === "save_path") continue;
        const v = fields[f.key];
        if (v === undefined ? !f.defOff : this.cfgTruthy(v)) on.push(f.label);
      }
      return on.length ? on.join("、") + "(保存路径恒转移)" : "仅保存路径(其余字段不跟随)";
    },
    /* 改写路径预览(计划 §07 风险 1 的肉眼可查防线): 对涉及源种子的保存路径终值逐条
     * 走 trMapSavePath, 唯一 (源 -> 改写后) 对逐行展示 + 命中种子数; 未命中/空路径单独
     * 注记。展示上限 6 组, 超出给汇总行(同一规则命中的改写口径相同, 不损失审查面)。 */
    _transferPathRows(target, send) {
      const rules = Array.isArray(target.path_map) ? target.path_map : [];
      if (!rules.length) {
        return [{ icon: "#i-folder-open", label: "路径映射", wide: true, value: "未配置映射, 保存路径原样转移" }];
      }
      const ruleTxt = rules
        .map((r) => `${String((r && r.from) || "")} -> ${String((r && r.to) || "")}`)
        .join("; ");
      const rows = [{
        icon: "#i-folder-open", label: "路径映射", wide: true,
        value: `${rules.length} 条规则(有序前缀替换, 首条命中生效): ${ruleTxt}`,
      }];
      const pairs = new Map();  // "src\ndst" -> 种子数
      let unchanged = 0;
      let noPath = 0;
      for (const h of send) {
        const m = this.memberByHash ? this.memberByHash.get(h) : null;
        const sp = String((m && m.save_path) || "");
        if (!sp) { noPath += 1; continue; }
        const dst = trMapSavePath(sp, rules);
        if (dst === sp) { unchanged += 1; continue; }
        const k = sp + "\n" + dst;
        pairs.set(k, (pairs.get(k) || 0) + 1);
      }
      const entries = [...pairs.entries()];
      const CAP = 6;
      for (const [k, n] of entries.slice(0, CAP)) {
        const sep = k.indexOf("\n");
        rows.push({
          icon: "#i-folder-open", label: "改写预览", wide: true,
          value: `${k.slice(0, sep)} -> ${k.slice(sep + 1)}`,
          hint: `${n} 个种子的保存路径将被改写为箭头后的值`,
        });
      }
      if (entries.length > CAP) {
        rows.push({
          icon: "#i-folder-open", label: "改写预览", wide: true,
          value: `其余 ${entries.length - CAP} 组未逐条列出(同一规则命中, 改写口径相同)`,
        });
      }
      if (unchanged) {
        rows.push({
          icon: "#i-folder-open", label: "未命中映射", wide: true,
          value: `${unchanged} 个种子保存路径原样(无规则命中其前缀)`,
        });
      }
      if (noPath) {
        rows.push({ icon: "#i-folder-open", label: "无保存路径", wide: true, value: `${noPath} 个种子当前未上报保存路径(执行时按 qB 实值为准)` });
      }
      return rows;
    },
    /* 明细段: 四段式的确认弹窗(结构化框 _dlgOpen, §08 transferVm; 不新增 tpl 分片)。
     * hero = 数量; meta = 目标/转移字段; chips.paths = 改写预览(旧 P13 重复 key 由此消解,
     * 其余路径行落「路径映射」info 块, 不丢规则/未命中/无保存路径); S3(D11)去 lead。
     * 「仅本次保留源种子」单选项带偏好锁(D7 升 danger), 默认 = 锁定值或内置不保留;
     * 框内勾选经 dlgActs.recompute 写回闭包 gate —— dlgOk 对非表单框只 resolve true,
     * 结果里没有 opts, 所以调用方要的 checks.keep_source 只能走闭包。 */
    async _transferConfirm(target, send, skips) {
      const name = String(target.name || "").trim();
      const type = String(target.type || "qb");
      const typeLabels = window.AQB_TRANSFER_TYPE_LABELS || {};
      const pref = "autoqb.ui.transferKeepSource";
      const locked = this._dlgPrefRead(pref);  // null(未锁定) / true / false
      const keep = locked === null ? false : locked;  // 显式操作 > 锁定值 > 内置默认(不保留)
      const gate = { keep: keep };
      const pathRows = this._transferPathRows(target, send);
      const chips = pathRows.filter((r) => r.label === "改写预览").map((r) => String(r.value || ""));
      const blocks = [];
      if (skips.length) {
        // D11(§08 transferVm): 行按种子逐条列「种子名 + 原因」, 不再按原因聚合。
        const seedName = (hash) => {
          const m = this.memberByHash ? this.memberByHash.get(hash) : null;
          return (m && m.name) || String(hash || "").slice(0, 12);
        };
        blocks.push({
          tone: "warn", title: "将跳过", note: `${skips.length} 个`,
          rows: skips.map((s) => ({ name: seedName(s.hash), count: s.reason })),
          foot: "跳过的不会被改动，源保留。",
        });
      }
      if (this.cfgTruthy(target.skip_check)) {
        blocks.push({
          tone: "warn", title: "跳检警示", note: "", rows: [],
          foot: "目标开启了「跳过校验」：未完成种子在执行时自动降级为校验添加。",
        });
      }
      blocks.push({
        tone: "info", title: "路径映射", note: "",
        rows: pathRows.filter((r) => r.label !== "改写预览")
          .map((r) => ({ name: String(r.label || ""), text: String(r.value || "") })),
        foot: "",
      });
      const res = await this._dlgOpen({
        tone: "danger", title: "转移",
        hero: { kind: "count", text: `${send.length} 个种子` },
        meta: [`目标「${name}」(${typeLabels[type] || type})`, `转移字段: ${this._transferFieldList(target)}`],
        chips: { paths: chips },
        blocks: blocks,
        opts: [{ key: "keep", label: "仅本次保留源种子", note: "转移成功后也不删除源任务", checked: keep }],
        lock: { pref: pref, value: locked === null ? null : keep },
        ok: { text: "开始转移" }, cancel: "取消",
        dlgActs: {
          /* 框内每次勾选都把权威态写回闭包; 锁图标由骨架 dlgToggleLock 自理, 业务层不重做。 */
          recompute: (dlg) => {
            gate.keep = !!(dlg.opts && dlg.opts[0] && dlg.opts[0].checked);
          },
        },
      });
      /* 只有页脚 confirm 才结算: 确认换回旧调用方形状, 取消(含 Esc/遮罩)返回 null。 */
      return res ? { checks: { keep_source: gate.keep } } : null;
    },
    /* 执行段 + 结算段: 确认后 POST /api/transfer/run 走 waitCmd, 回执逐项结算。
     * 两段可见(计划 26-11-27-0530 S2/D9): 受理段 = POST 成功返回 cmd_id 后**前端本地渲染**
     *   (pending 图标 + 「后台验证中」, 只给可见不结算 —— 后端不推受理信号: 服务端受理信号
     *   走 cmd 会被 onCmdEvent 按 id 无条件兑现 + warn 终结态当终态, 走 truth 会被
     *   onTruthEvent 认 truth 即结算, 两条路都会提前结算); 终态段 = 既有 receipt_port ->
     *   set_result -> notify("cmd") 覆盖同 cmd_id, waitCmd 兑现才落三件套(事件/SSE 丢失退回
     *   轮询兜底)。_transferRenderAccepted / _transferSettleIcon 共用本批 settled 集合:
     *   终态先到先记账, 后到的受理段渲染遇 settled 跳过, 不把已结算行降级回「后台验证中」。
     * _transferRunning 单飞闸: 执行中重复触发直接返回(删除流"确认后不可再改主意"同纪律);
     * waitCmd 超时随批量放大(串行逐种子, 单条最坏 = export+添加+验证 10s, 见 §07 风险 3),
     * 受理段 pending 图标兜底同步放大。结算三件套: 回执 truth.results 逐项 setRowIcon
     * (成功/跳过/失败 -> ok/warn/error, 原因进 tooltip) + toast 三态(失败>跳过>全成) +
     * 完成后刷新目标缓存(列表态交 rid 轮询自然对齐, 与删除流同口径)。 */
    /* 受理段渲染(第一跳): POST 成功返回 cmd_id 后才本地渲染 —— pending 行图标 +
     * 「后台验证中」文案(沿用原 pending 形态, 文案点明语义), 只给可见性不结算。
     * settled = 本批已结算 hash 集合; 已结算的跳过 —— 双跳竞态下终态先到先记账,
     * 后到的受理段渲染不得把已结算行降级回「后台验证中」。 */
    _transferRenderAccepted(send, settled, timeoutMs) {
      for (const h of send) if (!settled.has(h)) this.setRowIcon(h, "pending", "后台验证中", timeoutMs + 5000);
    },
    /* 终态落行图标(第二跳): 先把 hash 记进 settled 再落终态图标 —— 后到的受理段渲染
     * 经 settled 跳过, 已结算态不被改变(与 _transferRenderAccepted 成对, 同一集合)。 */
    _transferSettleIcon(settled, hash, kind, reason) {
      settled.add(hash);
      this.setRowIcon(hash, kind, reason);
    },
    async _transferExec(targetId, name, send, skips, keepSource) {
      if (this._transferRunning) return;
      this._transferRunning = true;
      const timeoutMs = Math.max(40000, send.length * 20000 + 20000);
      const run = this._runningToast(
        `转移已开始: ${send.length} 个种子到「${name}」, 串行执行, 数据文件不动`,
        `已提交 ${send.length} 个种子到目标「${name}」，qB 串行执行并逐项回执，结果条稍后通知。`
      );
      const settled = new Set();  // 本批已结算标记(双跳竞态; 局部, 不引入跨批全局状态)
      let r = null;
      let posted = false;
      try {
        const body = { target_id: targetId, hashes: send };
        if (keepSource) body.keep_source = true;  // 「提供才透传」, 与路由口径一致(缺省 = 默认删源)
        const resp = await this.api("/api/transfer/run", { method: "POST", body: JSON.stringify(body) });
        posted = true;
        // 第一跳: POST 成功返回 cmd_id 后才渲染受理段(失败路径不误挂 pending)
        this._transferRenderAccepted(send, settled, timeoutMs);
        r = await this.waitCmd(resp.cmd_id, timeoutMs);
      } catch (e) {
        /* POST 投递失败(网络/400): 从未渲染 pending —— 不撤销不落 error(种子没被碰过, 落红
         * 反而谎报), 只 toast。waitCmd 异常: pending 已渲染, 对未结算的撤销。 */
        if (posted) for (const h of send) if (!settled.has(h)) this.setRowIcon(h, "", "");
        this._finishToast(run.tid, "error", "转移命令发送失败: " + ((e && e.message) || e), 8000, "POST 或 waitCmd 抛错: " + ((e && e.message) || e) + "；未结算的 pending 图标已撤销，源种子未被移动。");
        this._transferRunning = false;
        return;
      }
      /* 结算: 回执 truth.results 逐项只读机器键 status/reason/code(中文键仍在回执里,
       * 但前端禁止按中文词分流 —— 与 status 不一致时一律以 status 为准)。三态:
       *   success -> ok, failed -> error, 其余(skipped/缺失/未知) -> warn 不谎称成功。
       * code=source_delete_failed 仍是 success(转移已成功), 但源任务没删掉 —— 不入
       * prune 名单, 保持选中交给用户处置。命令级失败/results 缺失两个兜底同旧口径。 */
      const truth = (r && r.truth) || {};
      const results = Array.isArray(truth.results) ? truth.results : null;
      const sentSet = new Set((send || []).map((h) => String(h || "")));
      const prunable = [];  // 成功且源任务确已删的 hash
      let okN = 0, skipN = 0, failN = 0, firstFail = "", firstSkip = "";
      if (results) {
        for (const it of results) {
          const hash = String((it && it.hash) || "");
          const status = String((it && it.status) || "");
          const reason = String((it && it.reason) || "");
          const code = String((it && it.code) || "");
          let kind = "warn";
          if (status === "success") {
            kind = "ok"; okN += 1;
            if (code !== "source_delete_failed" && sentSet.has(hash)) prunable.push(hash);
          } else if (status === "failed") {
            kind = "error"; failN += 1;
            if (!firstFail) firstFail = reason;
          } else {
            skipN += 1;
            if (!firstSkip) firstSkip = reason;
          }
          this._transferSettleIcon(settled, hash, kind, reason);
        }
      } else if (!r.ok) {
        failN = send.length;
        firstFail = String(r.error || "执行失败");
        for (const h of send) this._transferSettleIcon(settled, h, "error", firstFail);
      } else {
        skipN = send.length;
        firstSkip = "未收到逐项结果(以程序日志为准)";
        for (const h of send) this._transferSettleIcon(settled, h, "warn", firstSkip);
      }
      const allSkip = skipN + skips.length;
      const head = `转移结算: 目标「${name}」, 成功 ${okN}, 跳过 ${allSkip}, 失败 ${failN}`;
      if (failN) {
        await this._settleRunningToast(run, "error", `${head}; ${firstFail || "部分种子失败, 源已保留"}`, 8000, 900,
          `首个失败原因: ${firstFail || "后端未给出逐项原因"}；共 ${failN} 个失败，源任务按勾选保留。`);
      } else if (allSkip) {
        await this._settleRunningToast(run, "timeout", `${head}; ${firstSkip || "部分种子被跳过, 源保留"}`, 6000, 900,
          `首个跳过原因: ${firstSkip || "后端未给出逐项原因"}；共 ${allSkip} 个未转移，需人工确认是否重试。`);
      } else {
        await this._settleRunningToast(run, "ok",
          `${head}${keepSource ? "(按勾选保留源任务)" : "(源任务已删除, 数据文件未动)"}`, 3000, 900,
          `全部 ${okN} 个种子已转移到目标「${name}」${keepSource ? "，源任务按勾选保留" : "，源任务已删除但数据文件未动"}。`);
      }
      this.transferTargetsReload();  // 目标缓存对齐热重载后的配置; 列表态交 rid 轮询自然刷新
      /* 只把成功且源任务已删的行移出选中集: 失败/跳过/source_delete_failed 行保持选中,
       * 不再 clearSelection 全清(用户可据此重试未成功的行)。 */
      if (!keepSource) this._transferPruneSelection(prunable);
      this._transferRunning = false;
    },
    /* 选择集增量收口(前缀唯一, 避免与其它 mixin 撞名): 仅移除真正已删的 hash,
     * 其余(失败/跳过/保留源)原样留选; 成员变了再走 _selSyncGroups 回扫组完整性。 */
    _transferPruneSelection(hashes) {
      const gone = new Set((Array.isArray(hashes) ? hashes : []).map((h) => String(h || "")));
      if (!gone.size || !Array.isArray(this.selMembers)) return;
      this.selMembers = this.selMembers.filter((h) => !gone.has(String(h)));
      if (typeof this._selSyncGroups === "function") this._selSyncGroups();
    },
    /* 四段式入口: 菜单与未来入口只交 (target_id, hashes), 预检/明细/执行/结算全在本文件 */
    async transferOpen(targetId, hashes) {
      if (this._transferRunning) return;  // 执行中禁止重复触发(单飞闸, 与 _transferExec 同闸)
      const pre = this._transferPrecheck(targetId, hashes);
      if (pre.err) {
        this.toast(pre.err, "error", 8000, { detail: "预检闸门拒绝本次转移（目标或种子不满足条件），确认框未打开，未向后端投递命令。" });
        return;
      }
      this._auditScope("transfer", { keys: [], hashes: pre.send });  // S4 运行时审计(默认关, 只记账)
      if (!pre.send.length) {
        const reasons = [...new Set(pre.skips.map((s) => s.reason))].join("; ");
        this.toast(`没有可转移的种子: ${pre.skips.length} 个全部被预检排除(${reasons})`, "error", 8000, { detail: `逐项排除原因: ${reasons}；没有通过预检的种子，转移命令未发出。` });
        return;
      }
      const res = await this._transferConfirm(pre.target, pre.send, pre.skips);
      if (!res) return;  // 取消/Esc/遮罩 = 零副作用
      const keepSource = !!(res.checks && res.checks.keep_source);
      await this._transferExec(String(targetId || "").trim(), String(pre.target.name || "").trim(),
        pre.send, pre.skips, keepSource);
    },
  },
};
