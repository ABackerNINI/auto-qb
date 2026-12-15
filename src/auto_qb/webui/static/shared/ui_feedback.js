/* auto-qb WEB UI · 交互反馈原语(toast / 站内确认框 / 菜单定位)
 *
 * app.js 按域拆分出的片段(2026-09-20)。约定与 config_editor.js / config_rules.js 同一范式:
 * 挂到 window.AQB_FEEDBACK, 由 app.js 末尾 app.mixin(window.AQB_FEEDBACK) 注入同一个 Vue 实例 ——
 * 方法体里的 this 仍是那个组件实例, 跨模块互调与拆分前完全等价。
 *
 * !本文件在 HTML 里必须排在 app.js **之前**(app.js 末尾要读 window.AQB_FEEDBACK);
 *   用到的列模型常量(TABLE_COLUMNS / MIN_COL_PX / STATE_RANK …)仍单点定义在 app.js 顶部。
 */
/* toast 停留时长策略(单点) --------------------------------------------------
 * 用户报「右下角错误信息停留太短」(2026-10-05): 此前 error / timeout 缺省只有 4000ms
 * (少数调用点自填 8000ms) —— 报错文案常带原因段, 4s 根本读不完。
 * 口径 = 按 kind 设**下限**: 调用点缺省 ms 取下限, 显式传更短的 ms 一律抬到下限
 * (传更长照旧, 不封顶)。这样全量 error / timeout 调用点(约 30 处, 散在 8 个片段文件)
 * 无需逐个改, 以后新写的调用点也不会再退回短停留。想再调长只动这一个常量。
 * sticky 常驻条不经此处(early return), info / ok 行为不变(缺省 4000)。
 */
const TOAST_MS_DEFAULT = 4000;
const TOAST_MS_FLOOR = { error: 12000, timeout: 12000, warn: 8000 };
const toastMs = (kind, ms) => {
  const floor = TOAST_MS_FLOOR[kind] || 0;
  return ms == null ? Math.max(TOAST_MS_DEFAULT, floor) : Math.max(ms, floor);
};

/* 通知环形缓冲(WEBUI 通知 S1 数据层) --------------------------------
 * 把 error / timeout 类 toast 在**发出瞬间**收进会话内环形缓冲(根组件 _errHistory,
 * 字段定义在 state.js), 供后续步骤的通知面板回看 —— toast 停留再长也会错过。
 * 收集时机 = emit 即收而非退场时收: auth.js 登录/重连走 this.toasts = [] 整表清空,
 * 绕过 _dropToast, 退场钩子会漏掉刚发出的条目。sticky「等待中」条 emit 时是 busy,
 * 不在 ERR_HISTORY_KINDS 里(busy 本身永不入历史), 只在 _finishToast 结算成 timeout /
 * error 终态时经 _recordErrorToast 首次入历史; emit 即收 + settle upsert 双钩子靠
 * 同 id 去重, 同一条错误只留一条。纯内存: 零 localStorage/sessionStorage、不进
 * state_file, 刷新即失(会话内回看); cap 50 环形, 超限挤掉最旧。
 */
const ERR_HISTORY_CAP = 50;
const ERR_HISTORY_KINDS = { error: 1, timeout: 1 };

/* 通知收件箱时间口径(S4a) -------------------------------------------------
 * 条目 ts 一律 epoch ms(lifecycle._errBackendClock 已把后端秒换算过); 分组与相对时间
 * 都按**本地日**切, 不用 UTC(跨时区不能在半夜把今天切成昨天)。以下划线私有函数定义,
 * 再由 mixin 的 nt* 公开方法暴露给 Vue 模板 —— 模板代理不认 _ 前缀方法。
 * 相对时间压缩到 5-6 字符为主(刚刚 / N分钟前 / HH:MM / MM-DD), 绝对时间走 title。 */
const NT_DAY_MS = 86400000;
function _ntLocal(ts) {
  const d = new Date(ts);
  const p = (n) => String(n).padStart(2, "0");
  return {
    d, p,
    key: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`,
  };
}
function _ntDayKey(ts) { return _ntLocal(ts).key; }
function _ntDayLabel(key) {
  const parts = key.split("-");
  if (parts.length !== 3) return key;
  const md = `${Number(parts[1])}月${Number(parts[2])}日`;
  const now = Date.now();
  if (key === _ntDayKey(now)) return `今天 · ${md}`;
  if (key === _ntDayKey(now - NT_DAY_MS)) return `昨天 · ${md}`;
  return md;
}
function _ntRelTime(ts) {
  const delta = Date.now() - ts;
  const { d, p, key } = _ntLocal(ts);
  if (delta >= 0 && delta < 60000) return "刚刚";
  if (delta >= 60000 && delta < 3600000) return `${Math.floor(delta / 60000)}分钟前`;
  const hm = `${p(d.getHours())}:${p(d.getMinutes())}`;
  if (key === _ntDayKey(Date.now())) return hm;
  if (key === _ntDayKey(Date.now() - NT_DAY_MS)) return `昨天${hm}`;
  return `${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

window.AQB_FEEDBACK = {
  methods: {
    /* ---------------------------------------------------------- 站内提示条(toast) */
    /* 停留时长见文件头 TOAST_MS_FLOOR(ms 缺省 = 按 kind 取下限) */
    toast(title, kind = "info", ms = null, opts = {}) {
      const id = ++this._toastSeq;
      const detail = opts.detail || "";
      this.toasts.push({ id, title, detail, kind });
      // 通知: emit 即收(上方注释; auth 整表清空绕过退场钩子, 所以不能等退场)
      if (ERR_HISTORY_KINDS[kind]) this._recordErrorToast(id, kind, title, detail);
      // fx(S6 后半, plan 26-10-31-2316): flux 皮肤的 toast 动效挂载点 —— 渲染落定后由
      // flux/fx-mount.js 差分扫描程序化补 data-fx(rise/ico-spring/countdown/danger);
      // ttl 与自动关闭同一来源(toastMs 单点解析), sticky 条传 0 = 不挂倒计时。其它皮肤零调用。
      // !第二参必须传本条 id: 同一 tick 里可能既有归档条(4000)又有新推入的结果条(12000),
      //   不按 id 命中的话先执行的那份 ttl 会落到后一条上(进度条与退场错位, 见 fx-mount.js 注释)。
      const wait = toastMs(kind, ms);
      if (this.ui === "flux" && window.AQB_FX_MOUNT) {
        const ttl = opts.sticky ? 0 : wait;
        this.$nextTick(() => window.AQB_FX_MOUNT.toastSync(ttl, id));
      }
      // sticky = 常驻不自动消失(强制重新汇报"等待中"): 由 _finishToast 更新终态后退场
      if (opts.sticky) return id;
      setTimeout(() => this._dropToast(id), wait);
      return id;
    },
    /* 常驻提示条结算: 原位更新标题/明细与样式(kind)后停留 ms 再退场 —— "等待中"->"成功/超时"的强反馈 */
    _finishToast(id, kind, title, ms = null, detail = "") {
      this._updateToast(id, { kind, title, detail });
      // 通知: 终态 upsert —— busy 链在此首次入历史, emit 即收过的条目在此覆盖(kind/title/detail 以终态为准)
      if (ERR_HISTORY_KINDS[kind]) this._recordErrorToast(id, kind, title, detail);
      // fx(S6 后半): 同 toast() —— busy 条原位升级成终态时, danger/倒计时按新 kind/ttl 补挂。
      // 两参都是"本条": 倒计时精确挂到这一条上(栈里可能还有别的 sticky / 归档条),
      // 见 flux/fx-mount.js::toastSync 的 id 命中说明
      const wait = toastMs(kind, ms);
      if (this.ui === "flux" && window.AQB_FX_MOUNT) {
        this.$nextTick(() => window.AQB_FX_MOUNT.toastSync(wait, id));
      }
      setTimeout(() => this._dropToast(id), wait);
    },
    _updateToast(id, patch) {
      const t = this.toasts.find((x) => x.id === id);
      if (t) Object.assign(t, patch);
    },
    _dropToast(id) {
      // fx(S6 后半): flux 退场走骨对 -- 被移除条 View Transitions 快照退场 + 存活条
      // FLIP 重排(fx-mount.js::toastDrop; RM/不支持 = 直接提交, 无动效终态)
      if (this.ui === "flux" && window.AQB_FX_MOUNT) {
        window.AQB_FX_MOUNT.toastDrop(() => { this.toasts = this.toasts.filter((t) => t.id !== id); });
        return;
      }
      this.toasts = this.toasts.filter((t) => t.id !== id);
    },
    /* --------------------------------------------- 通知(WEBUI 通知 S1 数据层) */
    /* 收集/更新单点: upsert by id —— emit 后又 settle 的条目同 id 覆盖(kind/title/detail 以终态为准),
     * 不产生重复; 新条目 unshift(新在上), 超过 ERR_HISTORY_CAP 挤掉最旧(环形语义)。
     * 条目形状 {id, seq, ts, kind, title, detail, src, source}: title/detail 是显式契约,
     * 不在展示层按标点二次切句; toast 来源无后端模块名, src 留空串。
     * 面板关闭期(errPanelOpen 为 false)计未读徽标 —— 后续面板 UI 直接绑 _errUnread。 */
    _recordErrorToast(id, kind, title, detail = "") {
      const hit = this._errHistory.find((e) => e.id === id);
      if (hit) {
        hit.kind = kind;
        hit.title = title;
        hit.detail = detail;
      } else {
        this._errHistory.unshift({
          id, seq: ++this._errSeq, ts: Date.now(), kind, title, detail, src: "", source: "toast",
        });
        if (this._errHistory.length > ERR_HISTORY_CAP) this._errHistory.pop();
      }
      if (!this.errPanelOpen) this._errUnread++;
    },
    /* 陈述型通知的单点(非 toast 来源): 「本地址还没有列偏好记录」这类**告知**走这里 ——
     * 只进通知面板(未读徽标照计), **不弹任何浮层**。
     * !为什么不用页面浮层(2026-10-09 用户实报): 自绘 fixed 横幅压在页面内容上, 且**每次自动化测试
     *   都触发**(测试用全新浏览器上下文, 没有"已提示"去重标记) => 每条截图都被它盖住一截。通知面板
     *   默认收起、只在状态栏入口留一个未读徽标, 既不占版面也不进截图。今后再加"陈述型"提示一律走
     *   本方法, 不要另起一个 document.createElement + position:fixed。
     * level(§3.9, S2-B)可选, 缺省 info 保持既有唯一调用方 columns_persist 零变化; warn /
     * danger 只改面板条目的 kind(warn 进 warn 桶, danger 进 error 桶), 不另弹浮层。source='notice'
     * 与 toast / backend 两条来源区分; id 用 "n"+seq 前缀 —— 与数字 toast id、"b"+后端 seq
     * 三方互不撞(_recordErrorToast 按 id upsert, 撞了会被当成同一条覆盖)。 */
    _recordNotice(title, detail, level = "info") {
      const kind = level === "warn" ? "warn" : level === "danger" ? "error" : "info";
      const seq = ++this._errSeq;
      this._errHistory.unshift({
        id: "n" + seq, seq, ts: Date.now(), kind, title, detail, src: "", source: "notice",
      });
      if (this._errHistory.length > ERR_HISTORY_CAP) this._errHistory.pop();
      if (!this.errPanelOpen) this._errUnread++;
    },
    /* 清空历史(面板「清空」动作入口): 历史/未读全归零; seq 不清 —— 保持单调,
     * 展示排序兜底不因清空而出现并列回退(后端条目用后端环的 seq, 同理不清)。 */
    _clearErrorHistory() {
      this._errHistory = [];
      this._errUnread = 0;
    },
    /* 模板别名: `_` 前缀方法对模板代理不可见(issue 26-10-03-1412), 面板「清空」经此中转。 */
    clearErrorHistory() {
      this._clearErrorHistory();
    },
    /* S4b 面板交互: 视图态只在根组件会话内字段(零持久化); chip 口径 error / warn(timeout+WARNING) / info */
    setNtFilter(kind) { this._ntFilter = ["all", "error", "warn", "info"].includes(kind) ? kind : "all"; },
    setNtQuery(q) { this._ntQuery = String(q == null ? "" : q); },
    ntFiltered(list) {
      const q = String(this._ntQuery || "").trim().toLocaleLowerCase();
      return (list || []).filter((e) => {
        const kind = this._ntFilter;
        if (kind === "error" && e.kind !== "error") return false;
        if (kind === "warn" && e.kind !== "warn" && e.kind !== "timeout") return false;
        if (kind === "info" && e.kind !== "info") return false;
        if (!q) return true;
        return [e.title, e.detail, e.src].some((v) => String(v == null ? "" : v).toLocaleLowerCase().includes(q));
      });
    },
    ntKindCount(kind) {
      const list = this._errHistory || [];
      if (kind === "all") return list.length;
      if (kind === "warn") return list.filter((e) => e.kind === "warn" || e.kind === "timeout").length;
      return list.filter((e) => e.kind === kind).length;
    },
    ntIsOpen(id) { return !!this._ntOpen[id]; },
    toggleNtFold(id) { this._ntOpen = { ...this._ntOpen, [id]: !this._ntOpen[id] }; },
    /* 清空的确认语义与 confirmDialog 一致: 取消 = 零写; 只有确认钮才清历史。 */
    openNtConfirm() { if (this._errHistory.length) this._ntConfirm = true; },
    cancelNtConfirm() { this._ntConfirm = false; },
    confirmNtClear() {
      this._ntConfirm = false;
      this._clearErrorHistory();
    },
    /* 水位线: 开面板时按 id 快照(见 state.js watcher), 在第一条不在快照中的行前出现一次;
     * 两尺 seq 不可比(toast _errSeq / 后端环 seq), 故按 id 成员关系 + 会话内插入序定位。 */
    ntIsWatermark(e) {
      const ids = this._ntWatermarkIds;
      if (!ids || ids.has(e.id)) return false;
      const list = this.ntFiltered(this._errHistory);
      const idx = list.findIndex((x) => !ids.has(x.id));
      return idx >= 0 && list[idx].id === e.id;
    },
    /* 时间展示口径单点(S5, 模板直接调用故为非下划线方法 —— 模板坑: 下划线方法模板调不到):
     * toast / backend 条目 ts 都是 epoch 毫秒数值(backend 在 lifecycle 合并时由后端秒换算),
     * 统一回 HH:MM:SS; 字符串分支仅作历史兜底。 */
    fmtErrTs(ts) {
      if (typeof ts === "string") return ts;
      const d = new Date(ts);
      const p = (n) => String(n).padStart(2, "0");
      return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
    },
    /* S4a 收件箱格式化公开别名(模板只调非下划线方法): 分组按本地日, 顺序沿用 errHistory
     * 的新在上原序(不重排、不改条目形状); 分组结果临时数组, 零 localStorage / state_file 写入。
     * ts 跨源非单调(后端按 seq 插 / toast+notice 按到达 unshift), 故按 day key 汇总而非相邻合并:
     * 同一 key 只出一组(:key 不重复), 组序 = 首次出现序, 组内保持原序。 */
    ntDayKey(ts) { return _ntDayKey(ts); },
    ntDayLabel(key) { return _ntDayLabel(key); },
    ntRelTime(ts) { return _ntRelTime(ts); },
    ntAbsTime(ts) {
      const { d } = _ntLocal(ts);
      return `${d.getMonth() + 1}月${d.getDate()}日 ${this.fmtErrTs(ts)}`;
    },
    ntGroups(list) {
      const byKey = new Map();
      for (const e of list || []) {
        const key = _ntDayKey(e.ts);
        let g = byKey.get(key);
        if (!g) {
          g = { key, label: _ntDayLabel(key), items: [] };
          byKey.set(key, g);
        }
        g.items.push(e);
      }
      return [...byKey.values()];
    },
    /* ------------------------------------------- 站内确认/输入框(替代 confirm/prompt) */
    _modalInit() {
      return {
        visible: false, title: "", body: "", okText: "", okTitle: "", cancelText: "",
        /* 次钮自定义的关窗动作(缺省 null = 模板照旧 resolveModal(false)); 探测中框用它
         * 在结算前先清旗标, 保留后端探测的晚到收口人(D18)。 */
        cancelAction: null,
        extraText: "",  // 第三个按钮文案(三选一框, 见 confirmThreeDialog); 空 = 不渲染该钮
        extraStyle: "", // 第三钮样式位(计划 26-11-03-2337 M4): "" | "ghost"。空 = 缺省 danger-solid
                        // (现状破坏性分支, 既有调用点零变化); "ghost" = 非破坏性第三钮按次钮渲染,
                        // 落地单点在 _openModal 的 $nextTick(_applyExtraBtnGhost), 只认这两个值
        danger: false, input: false, value: "", placeholder: "",
        checkbox: "", checked: false,  // 额外选项勾选框(如删除时"同时删除磁盘文件")
        checks: null,   // 多选项 [{key,label,checked,disabled?,title?}](删除确认框: 强制重新汇报 + 删除文件并存; disabled/title = 非活跃闸门禁用态, issue 26-10-17-1703)
        details: null,  // 目标信息区 [{icon,label,value}](删除确认框显示待删种子信息)
        fields: null,   // 多字段输入 [{key,label,value,placeholder}](编辑类对话框: 限速/分享率/移动/重命名)
        wide: false,    // 加宽形态(删除确认框: 摘要与选项宽松可读; DLG-01 成员明细区已移除)
        icon: "",       // 标题图标覆盖(如删除用 i-trash-x); 缺省按 danger 取 warn/info
        okDisabled: false, // 确认钮禁用(popovers.html :disabled 绑定; 跳检预检对话框 S4: 进框 true,
                           // 预检回执后按三分流解锁 —— 既有对话框缺省 false 零变化)
        busy: false,       // 「正在检查前置条件…」行(跳检预检对话框 S4: 预检在途, 回执后撤下)
        verdict: null,     // 三分流渲染区(跳检预检对话框 S4: 行式明细 [{icon,label,value,wide}],
                           // 复用 modal-details 范式; null = 不渲染)
        cls: "",           // 附加类名(按对话框定制宽度/形态, 如重命名走 rename-dialog 宽档);
                           // 空 = 不附加 —— 既有全部对话框零变化(popovers.html 类绑定并入)
        tone: "",          // 语义等级(弹窗语义配色分级, 计划 26-10-19-2341): "" | "error" | "warn";
                           // 空 = 由 danger 派生(danger->error, 否则 warn) —— 派生值与现状着色一致,
                           // 故既有全部调用点零变化; 只在 _openModal 单点派生, 不各写各的
        strip: false,      // 标题区警示条形态(-soft 底 + 左侧 3px 色条 + 圆角); false = 既有框外观
                           // 零变化 —— 仅删除确认框与跳检预检框显式开启(范围守恒 D7)
        /* 删除确认框专属态(计划 26-12-12-1431 S2): 空值 = 不挂载, 其余 17 处 _openModal
         * 调用点零变化 —— 新结构全靠 popovers.html 的 modal.kind === "delete" 分支隔离。
         * delExpanded / delChipsOpen 是纯 UI 态, 不进 delView; delLocked = 浏览器偏好快照
         * (null|true|false); delCtx 存重算视图所需的目标集合与 gap 快照。 */
        kind: "",          // "" | "delete" | "structured"; 只有删除框挂三段式信息区, structured 走独立分片
        /* 结构化弹窗骨架态(计划 26-12-13-1656 S1b): 与通用框共用单例 modal; dlg 是纯数据视图模型
         * (§3.3), dlgActs 是帧内动作回调(不进视图模型)。两者空 = 非 structured 框零变化。 */
        dlg: null,         // structured 框的视图模型(模板 dialog-structured.html 消费 modal.dlg.*)
        dlgActs: null,     // structured 框的动作回调(dlg* 方法经此回调调用方), 由 _dlgOpen 注入
        delView: null,     // _deleteView 视图模型(§3.2), null = 不渲染 .del-*
        delCtx: null,      // {keys, hashes, gap0, gateDisabled}: 框内重算视图的输入
        delLocked: null,   // 汇报项锁定偏好: null=未锁定 / true=勾选 / false=不勾选
        delExpanded: false,// 「整组一起删除」框内开关(点左钮翻, 不关框)
        delChipsOpen: false,// chips「+N」展开态; 关框即复位, 不持久化
      };
    },
    confirmDialog(title, body, opts = {}) {
      // 返回 Promise<boolean>; 取消/遮罩/Esc 均结算为 false(不做任何写操作)
      return this._openModal({
        title, body, input: false,
        okText: opts.okText || "确认", cancelText: opts.cancelText || "取消", danger: !!opts.danger,
      });
    },
    /* 三选一确认框: 返回 Promise<true|"extra"|false>(留在此类分支的语义由调用方给)
     *
     * 只有"刷新守卫"那类三分支才用得上 —— 两钮对话框表达不了「先保存再走 / 直接走 / 不走」
     * (报告 26-10-02-0508 U1-b: 键盘刷新弹自绘框, 之所以值得自绘就是因为多了「保存并刷新」这一支)。
     * 与 confirmDialog 的**布尔契约分开**, 互不影响: extraText 缺省为空 = 第三个钮不渲染,
     * 既有全部两钮对话框零变化。第三个钮缺省按**破坏性分支**渲染(danger-solid): 它代表
     * "放弃这批改动"这类不可逆选择, 排在「取消」与「确认」之间。
     * extraStyle(计划 26-11-03-2337 M4): 第三钮样式位 —— 缺省 "" = danger-solid(现状, 既有
     * 调用点零变化); "ghost" = 第三钮按次钮渲染, 给**非破坏性**的 extra 分支用(如站点导入的
     * 「拆分导入」—— 拆分不丢数据, 不该渲染成红钮)。只认这两个值, 其余一律兜底成缺省,
     * 避免任意字符串经 opts 流进 DOM 类名。落地单点见 _openModal 的 $nextTick。
     */
    confirmThreeDialog(title, body, opts = {}) {
      return this._openModal({
        title, body, input: false,
        okText: opts.okText || "确认", extraText: opts.extraText || "", cancelText: opts.cancelText || "取消",
        extraStyle: opts.extraStyle === "ghost" ? "ghost" : "",
        danger: !!opts.danger,
      });
    },
    /* 带"额外选项勾选框"的确认框: 返回 Promise<{checked:boolean}|null>(取消 = null)
     *
     * 与 confirmDialog 的**布尔契约分开**, 互不影响 —— 删除类操作需要"一个确认动作 + 一个可选附加项"
     * (是否连带磁盘文件), 拆成两个菜单项(保留文件/含文件)反而需要用户先判断自己点的是哪个。
     */
    confirmWithOption(title, body, opts = {}) {
      return this._openModal({
        title, body, checkbox: opts.checkbox || "", checked: !!opts.checked,
        okText: opts.okText || "确认", cancelText: opts.cancelText || "取消", danger: !!opts.danger,
      });
    },
    promptDialog(title, value, opts = {}) {
      // 返回 Promise<string|null>; 取消返回 null(与原生 prompt 语义一致)
      return this._openModal({
        title, body: opts.body || "", input: true, value: value || "", placeholder: opts.placeholder || "",
        okText: opts.okText || "确定", cancelText: opts.cancelText || "取消", danger: !!opts.danger,
      });
    },
    _openModal(cfg) {
      if (this.modal.visible) this.resolveModal(false);  // 单例: 上一个悬空 Promise 先结算为取消
      /* 语义等级派生单点(计划 26-10-19-2341): 显式 tone 优先, 缺省按 danger 推导 ——
       * danger->error(现状就是红)、否则 warn(现状就是琥珀), 两种推导都与既有着色一致,
       * 故 17 处既有调用点渲染结果零变化。派生只此一处: 若分散到各调用点, 新增对话框
       * 极易漏传而退化成无色。 */
      const tone = cfg.tone || (cfg.danger ? "error" : "warn");
      return new Promise((resolve) => {
        this._modalResolve = resolve;
        // 模态身份戳(issue 26-10-06-0028 F1-01 单点): 每开一框自增一次 mid, 随框存进
        // this.modal —— 「单例 modal + 异步落框」形态的落袋守卫统一走 _modalIsCurrent,
        // 防迟到异步回执把上一框的结果写进无关弹窗
        this.modal = { ...this._modalInit(), ...cfg, tone, visible: true, mid: (this._modalSeq = (this._modalSeq || 0) + 1) };
        this.$nextTick(() => {
          // extraStyle 落地单点(计划 26-11-03-2337 M4): 模板第三钮类名是静态 danger-solid
          // (popovers.html, 编译期 hoist, 不进动态 props), ghost 档只能在此按框换类 ——
          // 见 _applyExtraBtnGhost; 缺省 "" 完全不走这段, 既有框零变化。先换类再定焦点,
          // 焦点语义不变(仍落 modalOk, Enter = 确认钮 = 推荐分支)。
          if (this.modal.extraStyle === "ghost") this._applyExtraBtnGhost();
          /* 结构化框(S1b): 字段/焦点/回车由 dialog-structured.html 的 .dlg-in + dlgValidate/dlgEnter
           * 与 dlgOk 自理, 通用 modalInput/modalFields 聚焦不介入。这里只接默认焦点规则:
           * tone=danger / 确认钮禁用 / sDlg.focusCancel(§07·§08 三选一框显式要求, 默认 false)
           * -> 落取消钮(禁用钮 .focus() 无效, 不把 Enter 打在空焦点上), 否则落确认钮。
           * focusCancel 默认 false, 既有调用点焦点语义逐字节不变。 */
          if (this.modal.kind === "structured") {
            const confirmBtn = this.$refs.modalOk;
            if (!confirmBtn) return;
            const sDlg = this.modal.dlg || {};
            if (confirmBtn.disabled || confirmBtn.getAttribute("aria-disabled") === "true" || sDlg.tone === "danger" || sDlg.focusCancel) {
              const cancelBtn = confirmBtn.parentElement ? confirmBtn.parentElement.querySelector(".bt.ghost") : null;
              if (cancelBtn) cancelBtn.focus();
            } else confirmBtn.focus();
            return;
          }
          // 多字段形态聚焦第一个输入框(fields), 单输入形态聚焦 modalInput;
          // 确认类(计划 26-09-28-0354 §08): 默认焦点在「确定」钮 —— Enter 即确认(按钮原生行为),
          // Esc 取消走 lifecycle 退栈链。破坏性确认框(删除类, modal.danger)例外: 焦点落「取消」钮,
          // 避免 Enter 误触发不可逆删除; 非破坏性仍落「确定」。
          const el = (this.modal.fields && this.$refs.modalFields)
            ? this.$refs.modalFields.querySelector("input")
            : this.$refs.modalInput;
          if (el) {
            el.focus();
            el.select();
            return;
          }
          const ok = this.$refs.modalOk;
          if (!ok) return;
          if (this.modal.danger) {
            // 破坏性确认框: 默认焦点落「取消」钮(取消钮 = ok 同住 .modal-actions 的 .bt.ghost)。
            const cancel = ok.parentElement ? ok.parentElement.querySelector(".bt.ghost") : null;
            if (cancel) cancel.focus();
            return;
          }
          ok.focus();
        });
      });
    },
    /* extraStyle="ghost" 的落地单点(M4): 模板第三钮的类是**静态** "bt danger-solid", ghost
     * 档在开框后的这一帧把 danger-solid 换成 ghost(ghost 类弹窗组件里已有 = 取消钮同款,
     * 三皮肤各自定义, 复用不新加)。定位 = modalOk 的父容器(三钮同住 .modal-actions), 按
     * 「带 danger-solid 且文案 === extraText」双条件锁定第三钮 —— ok 钮在 danger 框里也带
     * danger-solid, 但文案是 okText, 不会误中。静态类不进 Vue 动态 props, 后续补丁(文案
     * 原位更新等)不回收换上的类; 每次开框重跑一次(v-if 重建后类还原成静态值, 恰好兜底)。
     * !前提: 本还原只适用「关->开」重建路径 —— _openModal 支持框可见时原地替换(单例先
     * resolve 旧框再开新框, 同一 tick 内 v-if 不重建), 若 ghost 框可见时被非 ghost 框原地
     * 替换, 换上的 ghost 类会残留 —— 该形态现网不存在(ghost 唯一调用点后续只会开无
     * extraText 的框, v-if 卸载即销毁突变), 若引入此形态需改 Vue 状态驱动类(:class)。
     * 只在 extraStyle === "ghost" 时被调 —— 缺省路径零 DOM 改动, 既有调用点渲染逐字节不变。 */
    _applyExtraBtnGhost() {
      const ok = this.$refs.modalOk;
      if (!ok || !ok.parentElement) return;
      for (const b of ok.parentElement.children) {
        if (b === ok || !b.classList || !b.classList.contains("danger-solid")) continue;
        if (b.textContent.trim() === this.modal.extraText) {
          b.classList.remove("danger-solid");
          b.classList.add("ghost");
        }
      }
    },
    /* 异步落框守卫单点(issue 26-10-06-0028 F1-01): 「单例 modal + 异步回执回写 this.modal」
     * 形态在落袋前必经 —— 比对发起时刻的框身份戳与当前可见框是否同一框(关闭/被任何新框
     * 取代即失配)。单靠业务代际 seq 兜不住「取消后 seq 不递增、用户已开无关弹窗」分支,
     * 身份戳才拦得住; 后续同形对话框一律复用本方法, 不再各写各的守卫。 */
    _modalIsCurrent(mid) {
      return !!(mid && this.modal.visible && this.modal.mid === mid);
    },
    /* choice: true(确认) | false(取消/Esc/点暗幕) | "extra"(第三个钮, 见 confirmThreeDialog)。
     * 既有调用点全走 true/false 两态, "extra" 只有三选一框会传, 老契约不变。 */
    resolveModal(choice) {
      if (!this.modal.visible) return;
      /* 结构化框(S1b): 出口由 dlgOk/dlgCancel/dlgExtra 直接给出结果(true / false / "extra" /
       * {字段值}), 不再从通用 input/fields/checks 派生 —— 对象结果在这里必须原样透传, 否则
       * 会被下面的 ok 判定当成取消。单例重置与身份戳语义照旧, 既有调用点不进本分支。 */
      if (this.modal.kind === "structured") {
        const sr = this._modalResolve;
        this._modalResolve = null;
        this.modal = this._modalInit();
        if (sr) sr(choice);
        return;
      }
      const { input, value, checkbox, checked, checks, fields } = this.modal;
      const resolve = this._modalResolve;
      this._modalResolve = null;
      this.modal = this._modalInit();
      if (!resolve) return;
      const hasChecks = !!(checkbox || (checks && checks.length));
      const hasFields = !!(fields && fields.length);
      const ok = choice === true || choice === "extra";
      if (ok) {
        if (input) resolve(value);
        else if (hasFields) {
          // 多字段编辑对话框: 返回 {key: value}(字符串, 调用方自行解析数字/判空)
          const vals = {};
          for (const f of fields) vals[f.key] = String(f.value ?? "").trim();
          resolve(vals);
        } else if (hasChecks) {
          // 勾选类确认返回 {checked, checks:{key:bool}}(向后兼容单 checkbox 的 checked 字段)
          const map = {};
          for (const c of checks || []) map[c.key] = c.checked;
          resolve({ checked, checks: map });
        } else resolve(choice === "extra" ? "extra" : true);
      } else resolve(input || hasChecks || hasFields ? null : false);
    },
    /* 锚点左缘 + 弹层宽度是否超出视口(边距走单点 overlay_fit.js::EDGE); ev.currentTarget 在同步代码内有效 */
    _menuOverflowsRight(anchor, menuW) {
      /* 浮层视口夹取几何单点(issue 26-10-20-2231): 别名方法内取 —— 经典脚本顶层 const
       * 进全局词法环境, 多文件同名即重复声明(整文件 SyntaxError, mixin 静默不注册)。 */
      const FIT = window.AQB_OVERLAY_FIT;
      if (!anchor || !anchor.getBoundingClientRect) return false;
      return FIT.probeRight(anchor.getBoundingClientRect().left, menuW);
    },
    /* 右键菜单定位**初值**: 视口边界吸附(菜单尺寸取常量估算, 避免先渲染再测量的抖动)。
     * WARN: 常量只是初值 —— 菜单真实高度随分支差一倍以上(批量菜单实测 393px, 此处按 222 估算),
     *   开层后必须再走一跳 _menuFitRefit 按**实测**尺寸重钳位, 否则锚点落在视口下部时菜单底
     *   会越过下缘, 底部菜单项真实点击不可达(issue 26-10-06-1717: Playwright 报
     *   "element is outside of the viewport" 重试到超时)。 */
    _menuPos(event, w = 214, h = 222) {
      const FIT = window.AQB_OVERLAY_FIT;
      return FIT.fitInViewport(null, event.clientX, event.clientY, { w: w, h: h });
    },
    /* 开层后按**实测**尺寸把菜单盒整体收进视口(issue 26-10-06-1717 的修法主体)。
     * 只认 offsetWidth/offsetHeight —— 菜单内容随分支(单种子/批量/整集/表头/文件优先级)
     * 与 flags(跳检项)变化, 常量估算拦不住。极矮视口下菜单比视口还高时(top 顶到 8 仍放不下)
     * 兜底限高 + 可滚, 保证底部项仍够得着; 限高每次开层先复位, 否则本次量到的是上次压过的高度。 */
    _menuFit(el, x, y) {
      if (!el) return { x, y };
      const FIT = window.AQB_OVERLAY_FIT;
      const EDGE = FIT.EDGE;           // 视口边缘留白(单点 overlay_fit.js)
      el.style.maxHeight = "";
      el.style.overflowY = "";
      const vw = window.innerWidth, vh = window.innerHeight;
      const w = el.offsetWidth, h = el.offsetHeight;
      const nx = FIT.clampAxis(x, w, vw, EDGE);
      let ny = FIT.clampAxis(y, h, vh, EDGE);
      if (h > vh - EDGE * 2) {
        /* 菜单高过视口: 顶到上缘并限高可滚(宁可滚动也要让底部项可达)。注: 此分支下
         * .ctx-sub 次级面板会随本盒一起被裁 —— 但菜单已占满视口, 子面板本也无处可展。 */
        el.style.maxHeight = (vh - EDGE * 2) + "px";
        el.style.overflowY = "auto";
        ny = EDGE;
      }
      return { x: nx, y: ny };
    },
    /* 开层 watcher 的单点出口(state.js 的 menu/headMenu/filePrio 三处调它)。
     * 现读 this[stateKey] 而不是闭包捕获: 量测在 $nextTick, 期间若又开了一次(换对象),
     * 这里拿到的已是新对象、新对象自己的 watcher 也已排队, 不会把旧位置写回新菜单。
     * $nextTick 回调在 Vue 补丁之后、浏览器绘制之前跑, 回写 x/y 触发的重渲染同帧完成 ——
     * 不产生"先弹错位置再跳一下"的可见抖动。
     * 二次收口(计划 26-11-12-0344 S2 实测发现): 菜单含键帽(.aq-kbd, 11px mono 字距为分数
     * 像素)后 max-content 宽越过 min-width 整数下限, 首次布局到回写触发的重渲染之间实测宽
     * 还会落定 ~2px(Chrome 对新插入内容的首轮文本 shaping 与终轮不等) —— 单次 $nextTick
     * 量测钳位后右缘仍可溢出 1~2px(e2e CTX-fit 右缘红)。故钳位回写后再排一帧按落定后的
     * 实测宽复核; 位置已在界内时复核是幂等的(不写回、不重排), 宽度若又变则最多再补两帧,
     * 有界收敛(26-11-17-0059 W2(1) 起 retries 2 -> 10: 弹层迁出 header 层叠上下文后首次量测
 * 落进 .pop 入场动画窗内(scale 缩放中, 实测宽偏小 ~8px), 动画 ~120ms ≈ 7 帧逐帧变宽,
 * 2 帧预算不够 -> 残留 ~8px 右缘溢出(e2e CTX-fit 右缘稳定红); 10 帧 > 动画窗, 宽度
 * 稳定后位置不再变化, 循环自止 —— 预算只是上限, 无动画时首帧即收敛)。rAF 在后台页签
 * 不触发 —— 菜单只在可见页签打开, 无此场景。 */
    _menuFitRefit(stateKey, refName) {
      const s = this[stateKey];
      if (!s || !s.visible) return;
      const p = this._menuFit(this.$refs[refName], s.x, s.y);
      s.x = p.x;
      s.y = p.y;
      let retries = 10;
      const settle = () => {
        const s2 = this[stateKey];
        if (!s2 || !s2.visible) return;
        const p2 = this._menuFit(this.$refs[refName], s2.x, s2.y);
        if (p2.x !== s2.x || p2.y !== s2.y) {
          s2.x = p2.x;
          s2.y = p2.y;
          if (retries-- > 0) requestAnimationFrame(settle);
        }
      };
      requestAnimationFrame(settle);
    },
  },
};

/* ==========================================================================
   全局悬浮提示(.aq-tip): 原生 title 的自绘替代 —— 视觉复刻设置页发光按钮配方
 * --------------------------------------------------------------------------
 * 触发面 = 一切带 title 的元素(模板里 130+ 处 title / :title 绑定零改动全量受益)。
 * 机制(原生 tooltip 断供式): title 属性在 DOM 层被**单向拦截** —— MutationObserver
 * 盯全文档, 任何时刻出现 title(模板渲染 / Vue :title 写回 / 新插入节点)即刻迁进
 * data-aq-tip 并删掉原属性, DOM 里从此不存在 title, 原生气泡无从弹出。
 * 前两轮的「hover 时摘 + 离开还原 + 悬浮期补摘」仍有缝: Vue 轮询把指针下的节点整个
 * 换掉时指针不动、mouseover 不触发, 新节点带着 title 直接还魂(用户报两 tooltip 交替),
 * 且原生气泡周期补摘存在定时器竞态。代价: title 不再还原 —— 原生悬浮语义由 .aq-tip
 * 承接; :title 绑定值变化时 Vue 仍会 setAttribute("title"), 被观察器再次截走, 数据流闭环。
 * 浮层触发 = document 级委托 mouseover / focusin 命中 [data-aq-tip], 350ms 后弹 .aq-tip;
 * 离开 / 失焦 / 点击 / 滚动 / 窗口失焦立即收起; 文案 show() 时现读最新值(轮询变值即显新值)。
 * 定位(2026-10-04 修): 上方优先 / 上方放不下转下方 / 两侧都放不下才允许溢出视口 —— **任何
 * 分支都不越过锚点**(旧版末尾无条件夹回视口内, 状态栏这类底缘锚点会被浮层压在身下)。
 * 让位(2026-10-07 修): 已开的通知面板(.err-panel)占着状态栏右段上方, 提示落点与它
 * 相交时直接收起不弹(浮层 z 90 < 面板 121, 弹了只露半截); 面板挂载也经 MutationObserver
 * 收起现显浮层(键盘 Enter 开面板不经过 mousedown)。
 * 另: 锚点在 350ms 窗口内被 Vue 整个换掉时已脱离文档(rect 全 0), 按记录的指针坐标
 * elementFromPoint 重解析当前锚点, 解析不到就收起 —— 否则浮层会落到视口左上角。
 * 锚定保活(2026-10-07 修): 详情面板 15 变体由轮询数据驱动整帧重建(replaceChildren), tooltip
 * 三条错位路径 —— (1)350ms 窗口内锚点被换掉后按旧指针坐标重解析可能中到别的元素(布局移位时
 * 旧坐标下的元素已不是原锚点), 键盘 focusin 路径更是无坐标可依; (2)浮层已显示后锚点被 5s 轮询
 * 换成新节点(mouseover 不再触发), 浮层停在旧坐标不跟随; (3)重建引发布局移位, 浮层不挪窝。
 * 修法: 定位抽 place() 单点(show 与显示期重定位共用, 夹取/避让同口径) + reacquire() 语义
 * 重解析(data-aq-tip 同文案的新节点里取视口位置离旧矩形最近者 —— 整帧重建的后继与原锚点
 * 同位, 距离≈0; 键盘路径无指针坐标也覆盖) + 浮层可见期间 rAF 帧环(watch/tick)做廉价体检:
 * 每帧只 1 次 getBoundingClientRect, 断链即语义重解析、rect 漂移超 1px 即重定位; 非断链
 * 不查询全文档, hide 后帧环自停零常驻成本。
 * 浮层单例挂 body 级 —— 脱离列表容器的 overflow / clip-path(同 hr-pop 与 .speed-pop 的教训);
 * 样式单点在 shared/console_hub.css 的 .aq-tip 段(三套皮肤同载, 颜色走皮肤令牌)。
 * 本块是纯 DOM 行为层, 不进 Vue mixin(不占 methods 命名空间, 也无重名风险)。
 * ========================================================================== */
(function () {
  "use strict";
  const SHOW_DELAY_MS = 350; // 与原生 tooltip 的迟滞感对齐, 掠过不闪
  const GAP = 6;             // 浮层与锚点的间距
  const FIT = window.AQB_OVERLAY_FIT; // 视口夹取几何单点(issue 26-10-20-2231)
  const EDGE = FIT.EDGE;     // 视口边缘留白(单点口径, 不再本地手写字面量)
  let tip = null;            // 单例浮层(懒建: 登录页等无 title 场景零 DOM 成本)
  let cur = null;            // 当前悬浮的 [data-aq-tip] 元素(嵌套组取最内层)
  let curX = NaN, curY = NaN; // 最近一次鼠标命中的视口坐标(锚点被换掉时按它重解析, 见 show)
  let curRect = null;        // 锚点最近一次视口矩形快照(enter 记 / place 刷新): 语义重解析与漂移检测的基准
  let timer = 0;
  let raf = 0;               // 显示期锚点监测帧句柄(见 watch/tick, 浮层可见期间每帧一次廉价体检)

  function tipEl() {
    if (!tip) {
      tip = document.createElement("div");
      tip.className = "aq-tip";
      tip.setAttribute("role", "tooltip");
      document.body.appendChild(tip);
    }
    return tip;
  }

  /* title -> data-aq-tip 单向迁移: 原属性即刻摘除, 原生气泡断供。
   * 自身 removeAttribute 也进观察器批次, 此时 getAttribute 为 null —— 幂等直返,
   * 不得误清刚写入的 data-aq-tip; 空串 title 视为清除提示, 连旧标记一并摘掉。 */
  function capture(el) {
    const v = el.getAttribute("title");
    if (v === null) return;
    el.removeAttribute("title");
    if (v) el.setAttribute("data-aq-tip", v);
    else el.removeAttribute("data-aq-tip");
  }

  /* 清场 sweep: 节点自身 + 子树里现存的 title 一次性迁走(启动清场 / 观察器新插入节点) */
  function sweep(root) {
    if (root.nodeType === 1 && root.hasAttribute("title")) capture(root);
    if (root.querySelectorAll) for (const el of root.querySelectorAll("[title]")) capture(el);
  }

  function hide() {
    if (timer) { clearTimeout(timer); timer = 0; }
    cur = null;
    curRect = null;          // 基准随锚点一并作废(下次 enter 重记), 悬空基准会污染重解析
    if (tip) tip.classList.remove("on"); // 监测帧(tick)见 cur 为空自会停, 无需显式 cancel
  }

  /* 锚点重解析(语义优先, 2026-10-07): 锚点被整帧重建换掉后, 旧指针坐标可能落在别的元素上
   * (变体重建引发布局移位), 键盘路径(focusin)更是根本没有坐标 —— 两条路都靠**语义线索**
   * 先行: 在 data-aq-tip 文案相同的新节点里挑「视口中心离旧矩形中心最近」的一个(整帧重建的
   * 后继节点与原锚点同位, 距离≈0; 同文案的远亲行/钮距离大, 不会误中; 嵌套同位组按中心距
   * 自然取回最内层)。语义解析不到(文案已变等)才退回指针坐标 elementFromPoint —— 仅鼠标
   * 路径参与(Number.isFinite 门, 键盘 NaN 不参与), 兼容 2026-10-04 的收口口径。只在断链
   * 瞬间调用一次(至多每轮询周期一次), 不在每帧路径上 —— 全文档查询只发生在这里。 */
  function reacquire() {
    const text = cur.getAttribute("data-aq-tip");
    if (text && curRect) {
      let best = null, bestD = Infinity;
      for (const el of document.querySelectorAll("[data-aq-tip]")) {
        if (el.getAttribute("data-aq-tip") !== text) continue;
        const r = el.getBoundingClientRect();
        const dx = r.left + r.width / 2 - (curRect.left + curRect.width / 2);
        const dy = r.top + r.height / 2 - (curRect.top + curRect.height / 2);
        const d = dx * dx + dy * dy;
        if (d < bestD) { bestD = d; best = el; }
      }
      if (best) return best;
    }
    if (Number.isFinite(curX)) {
      const hit = document.elementFromPoint(curX, curY);
      const el = hit && hit.closest ? hit.closest("[data-aq-tip]") : null;
      if (el) return el;
    }
    return null;
  }

  /* 定位单点(量测/夹取/err-panel 避让): show 初显与显示期重定位(watch)共用, 两条路径的
   * 夹取规则、面板避让、文案现读完全同口径。定位成功即刷新 curRect 基准(漂移检测用)。 */
  function place(anchor) {
    const text = anchor.getAttribute("data-aq-tip"); // 现读: 轮询变值即显最新文案
    if (!text || !text.trim()) { hide(); return; }
    const t = tipEl();
    t.textContent = text;      // title 一律按纯文本渲染, 不吃 HTML 注入
    t.classList.add("on");     // 先 display 再量测(display: none 量不到尺寸)
    const r = anchor.getBoundingClientRect();
    curRect = { left: r.left, top: r.top, width: r.width, height: r.height };
    const w = t.offsetWidth, h = t.offsetHeight;
    const vw = window.innerWidth, vh = window.innerHeight;
    // 水平: 锚点居中, 夹取到视口内(边距走单点); 浮层宽过视口时贴左(右段裁掉, 好过整块出屏)
    const x = FIT.clampAxis(r.left + r.width / 2 - w / 2, w, vw, EDGE);
    // 垂直: 首选上方(与锚点留 GAP) -> 上方放不下转下方 -> 两侧都放不下才允许溢出视口。
    // !末尾**不再无条件夹回视口内**: 状态栏锚点在视口底缘, 一旦走"转下方"分支, 旧版夹取会把
    //   浮层拉回状态栏上, 正好盖住它自己描述的元素(用户报的"挡住元素本身")。
    const above = r.top - h - GAP, below = r.bottom + GAP;
    let y;
    if (above >= EDGE) y = above;                                    // 上方放得下
    else if (below + h <= vh - EDGE) y = below;                      // 上方放不下, 下方放得下
    else y = r.top - EDGE >= vh - EDGE - r.bottom ? above : below;   // 两侧都放不下: 贴空间大的一侧
    // 已开的通知面板(.err-panel, z 121)正占着状态栏右段上方 —— 状态栏一排锚点的提示
    // 落点几乎都撞进面板区域, 而浮层 z(90) 低于面板, 弹了只会从面板边缘露出半截
    // (用户报「通知 tooltip 与弹窗重叠」)。按本函数「宁可不弹」口径直接收起, 面板
    // 收起后同一悬浮自然恢复。
    const panel = document.querySelector(".err-panel");
    if (panel) {
      const p = panel.getBoundingClientRect();
      if (x < p.right && x + w > p.left && y < p.bottom && y + h > p.top) { hide(); return; }
    }
    t.style.left = Math.round(x) + "px";
    t.style.top = Math.round(y) + "px";
  }

  function show(anchor) {
    // 锚点在 350ms 延时窗口内被整个换掉时(Vue 轮询重渲染, 见 pitfalls/web-ui/aq-tip-nested-title-double),
    // 它已脱离文档 —— getBoundingClientRect() 返回全 0, 浮层会落到视口左上角(表现为"位置错误")。
    // 语义优先重解析当前真正的锚点(键盘路径靠 enter 记下的矩形基准也有依凭);
    // 解析不到就收起(宁可不弹, 也不弹到错误位置)。
    if (anchor && !anchor.isConnected) {
      const el = reacquire();
      if (!el) { hide(); return; }
      anchor = el;
      cur = el;
    }
    place(anchor);
    watch();
  }

  /* 显示期锚点监测(2026-10-07): 详情面板 5s 轮询整帧重建, 浮层已显示后锚点被换成新节点
   * (指针不动就没有 mouseover, 浮层停在旧坐标不跟随)或重建引发布局移位。浮层可见期间挂
   * rAF 帧环, 每帧只做两项廉价检查(1 次 getBoundingClientRect + 4 次数值比对, 零 DOM 查询):
   * (1)锚点断链 -> reacquire 语义重解析后原位续显; (2)rect 漂移超 1px(重建移位/锚点自身内容
   * 变宽) -> 走 place 按新矩形重定位(夹取/避让同口径)。hide 后帧环见 cur 为空自停, 零常驻。 */
  function watch() {
    if (!raf) raf = requestAnimationFrame(tick);
  }
  function tick() {
    raf = 0;
    if (!cur || !tip || !tip.classList.contains("on")) return;
    if (!cur.isConnected) {
      const el = reacquire();
      if (!el) { hide(); return; }
      cur = el;
      place(el);
    } else {
      const r = cur.getBoundingClientRect();
      if (!curRect ||
          Math.abs(r.left - curRect.left) > 1 || Math.abs(r.top - curRect.top) > 1 ||
          Math.abs(r.width - curRect.width) > 1 || Math.abs(r.height - curRect.height) > 1) {
        place(cur); // 漂移超阈值: 按新矩形重定位(place 内刷新基准)
      }
    }
    if (cur) raf = requestAnimationFrame(tick);
  }

  function enter(target, x, y) {
    if (target === cur) return; // 锚点内部子元素间移动: 不重置延迟
    hide();
    if (!target) return;
    cur = target;
    curX = x; curY = y;        // 记住指针位置: 锚点被换掉时按它重解析(见 show)
    curRect = target.getBoundingClientRect(); // 锚点矩形基准: 键盘路径(无坐标)与语义重解析全靠它(见 reacquire/watch)
    timer = setTimeout(() => show(cur), SHOW_DELAY_MS);
  }

  document.addEventListener("mouseover", (ev) => {
    enter(ev.target instanceof Element ? ev.target.closest("[data-aq-tip]") : null, ev.clientX, ev.clientY);
  }, true);
  document.addEventListener("mouseout", (ev) => {
    // 只在真正离开当前锚点时收起; 锚点内部移动由 mouseover 判重兜住
    if (cur && (!(ev.relatedTarget instanceof Element) || !cur.contains(ev.relatedTarget))) hide();
  }, true);
  // 键盘可达性: Tab 聚焦到带提示的控件同样出提示, 移走即收(键盘路径无指针坐标, 传 NaN 不参与重解析)
  document.addEventListener("focusin", (ev) => {
    enter(ev.target instanceof Element ? ev.target.closest("[data-aq-tip]") : null, NaN, NaN);
  }, true);
  document.addEventListener("focusout", hide, true);
  // 点击(往往接着开菜单 / 弹窗)与滚动(锚点位移)时立即收起, 浮层不悬在旧位置
  document.addEventListener("mousedown", hide, true);
  window.addEventListener("scroll", hide, true);
  window.addEventListener("blur", hide);

  sweep(document);
  new MutationObserver((muts) => {
    for (const m of muts) {
      if (m.type === "attributes") capture(m.target);
      else for (const n of m.addedNodes) {
        sweep(n);
        // 通知面板挂载即收起现显浮层: 键盘路径(Tab 聚焦入口钮出提示后按 Enter)开面板
        // 不经过 mousedown, 浮层会滞留在面板底下(z 90 < 121)从边缘露半截; 鼠标路径
        // mousedown 已收过, 此处幂等。
        if (n.nodeType === 1 && (n.classList.contains("err-panel") || n.querySelector(".err-panel"))) hide();
      }
    }
  }).observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: ["title"] });
})();

/* ==========================================================================
   弹窗滚轮穿透兜底(仅老 Safari / iOS < 16 生效)
 * --------------------------------------------------------------------------
 * P1 CSS 主案(c485d492)已给 .modal-mask / .hr-full-mask 加 overscroll-behavior:
 * contain 截断滚动链, 但该属性 Safari / iOS 16 才支持 —— 本块用 CSS.supports
 * 门控: 支持则完全不注册监听(现代浏览器零开销), 不支持才挂 document 级捕获
 * wheel / touchmove, 遮罩开着时拦掉落点不在内滚区的滚动, 兜底穿透。
 * document 级 wheel 监听在部分浏览器默认 passive, 必须显式 {passive: false};
 * 每次事件现查遮罩状态, 弹窗叠加无需开/关计数, v-if 卸载自然失效。
 * ========================================================================== */
(function () {
  "use strict";
  if (window.CSS && CSS.supports && CSS.supports("overscroll-behavior", "contain")) return;
  // 放行名单: 7 类内滚区 + modal(通用壳自身, P1 加固后 overflow-y: auto 是滚动容器)
  const ALLOW = [
    "add-dialog-body", "add-pop-list", "db-list", "mgr-list", "meta-tags",
    "kb-help-body", "hr-full-modal-bd", "modal",
  ];
  const MASK_SEL = ".modal-mask, .hr-full-mask";

  // 老浏览器没有 composedPath 时回退 target 向上遍历
  function pathAllowed(e) {
    if (e.composedPath) {
      const path = e.composedPath();
      for (const el of path) {
        if (el && el.classList) {
          for (const name of ALLOW) if (el.classList.contains(name)) return true;
        }
      }
      return false;
    }
    let t = e.target;
    while (t && t.classList) {
      for (const name of ALLOW) if (t.classList.contains(name)) return true;
      t = t.parentElement;
    }
    return false;
  }

  function shouldBlock(e) {
    if (!document.querySelector(MASK_SEL)) return false;       // 遮罩没开: 不拦
    if (e.type === "wheel" && e.ctrlKey) return false;         // Ctrl+滚轮缩放手势放行
    return !pathAllowed(e);
  }

  const onScrollEvt = (e) => {
    if (shouldBlock(e)) e.preventDefault();
  };
  document.addEventListener("wheel", onScrollEvt, { capture: true, passive: false });
  document.addEventListener("touchmove", onScrollEvt, { capture: true, passive: false });
})();
