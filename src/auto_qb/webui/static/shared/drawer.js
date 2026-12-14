/* auto-qb WEB UI · 种子详情抽屉(通用/Tracker/文件/Peer 与就地编辑)
 *
 * app.js 按域拆分出的片段(2026-09-20)。约定与 config_editor.js / config_rules.js 同一范式:
 * 挂到 window.AQB_DRAWER, 由 app.js 末尾 app.mixin(window.AQB_DRAWER) 注入同一个 Vue 实例 ——
 * 方法体里的 this 仍是那个组件实例, 跨模块互调与拆分前完全等价。
 *
 * !本文件在 HTML 里必须排在 app.js **之前**(app.js 末尾要读 window.AQB_DRAWER);
 *   用到的列模型常量(TABLE_COLUMNS / MIN_COL_PX / STATE_RANK …)仍单点定义在 app.js 顶部。
 *
 * W1(计划 26-10-11-2106): 取数 / 竞态 / 等待集合 / 软切换序号已剥到 shared/drawer_store.js
 *   (window.AQB_DRAWER_STORE)。本文件只留「面板开合 / 几何 / 拖高 / 持久化 / 跟随挂点 / 过渡钩子 /
 *   派生列表」; 四 fetcher 与软切换协议的调用点仍写 `this._fetchDrawerXxx`, 由 mixin 合并解析 ——
 *   调用形态与拆分前逐字等价。
 */
/* 跳检预检 gate id -> 分组行短标签(S4, 计划 26-10-05-0314): 取值与 ops_mod.GateVerdict 的
 * gate 对齐(G3-G8 / partial / dedup / filelist + gone); 漂移只影响分组行可读性, 不影响分流判定。 */
const SKIP_GATE_LABELS = {
  G3: "已完成", G4: "活跃中", G5: "校验在途", G6: "组内正在下载",
  G7: "组内校验在途", G8: "组内校验失败", partial: "部分下载", dedup: "今日已跳检",
  filelist: "丢失文件", gone: "已不在客户端",
};
/* 跳检结构化视图的固定文案(计划 26-12-13-1656 §08 skipVm / §3.8): 四处代价行与降级尾句
 * 单点, 方法内不另拼业务句; 行形态 name + text 对齐 dialog-structured.html 的 dlg-row。 */
const SKIP_COST_ROWS = [
  { name: "统计清零", text: "本地统计(上传/下载量、做种时间)将被清空" },
  { name: "未哈希校验", text: "数据未经哈希校验" },
  { name: "无参考", text: "无参考对照的跳检属高风险操作" },
  { name: "H&R 在管", text: "未放行的 H&R 种子: 做种时间锚点会倒退、超额线(3×)推迟" },
];
const SKIP_PRECHECK_FALLBACK = "后端闸门仍会在执行时拦截";

/* 设定位置对话框: 下拉开层后「限高重测」的延时(2026-10-29)。开层时 body 的 padding-bottom 走
 * 200ms 过渡(三皮肤 dialogs.css `.modal.move-dialog .add-dialog-body`), 过渡**进行中**量到的净空
 * 只有一半 -> _fitAddPop 会把列表误限到 120px 且不再自恢复; 过渡结束(+余量)后复位重测一次。
 * !本常量必须 > CSS 过渡时长 —— 改任一边必须同步另一边(守阵查两处都在)。 */
const MOVE_POP_SETTLE_MS = 240;

/* S1c(§3.7): 投递层回执词还原。调用方仍只传 done 完成短语(okText, 签名不动), 失败时在此
 * 还原成 verb 动作短语, 让失败句式统一成「{verb}失败 / {verb}未生效，目标保持原状态」,
 * 不再拼出「限速已更新失败」「已重命名失败」这类完成态+失败的碰撞。 */
const AQB_RC_DONE_TO_VERB = {
  "限速已更新": "更新限速",
  "分享率限制已更新": "更新分享率限制",
  "已重命名": "重命名",
  "tracker 已添加": "添加 tracker",
  "tracker 已删除": "删除 tracker",
};
function rcVerbOf(done, action) {
  const s = String(done == null ? "" : done);
  if (AQB_RC_DONE_TO_VERB[s]) return AQB_RC_DONE_TO_VERB[s];
  if (/^已添加 \d+ 条 tracker$/.test(s)) return "添加 tracker";
  if (/已更新$/.test(s)) return "更新" + s.slice(0, -3);
  return s || String(action || "操作");
}

/* ---------------- 页签合并(W4, 计划 26-10-11-2106: 合并状态收进面板核心单点) ----------------
 * W3 前这套判据住在模板选择层(AQB_DRAWER_TPL mixin, 插件/变体层) —— 但合并是
 * **抽屉级布局状态**, 不是插件层概念; W4 把它收进本文件(渲染核心)。
 * W6(同计划)起模板选择层(drawer_templates.js)整体退役并收进本文件: 密度档单点/
 * 读侧白名单迁移/右键菜单与显隐判据全在(见下方「模板选择层」段), 变体设施零残留 ——
 * 「抽屉只剩一套渲染技术」终态。
 * !单一状态源(计划 W4 目标「不再 computed 与模板两处读法」): 合并对 MERGE_PAIRS 是**列表**
 *   (有序), 渲染列组(dtPairCols)/合并页签清单(dtMergeTabList)/命中判据(_dtPairOf)共此一份
 *   —— tpl/drawer.html 不再硬编码 gc/tp 两个 <template> 分支与两张合并页签按钮(删「渲染列组
 *   vs 命中」双份判据, 计划 W4 改动面)。
 * !R2->R3 历史(判据语义, 不得回退): R2 曾按标志值渲染固定一对 + 挂载按当前对找宿主 = 空列 bug
 *   (用户报「选择并排后 tracker/用户标签显示常规/内容且为空」); R3 起列组/挂载/命中统一读
 *   「当前页签所属对」(dtPair)。宽度门 1920 是**暂态遮蔽**(dtSplitOn/dtMergeTabsOn 判 false,
 *   drawerMerge 标志不动) —— 缩窗过门回落单栏, 拉宽自动恢复; 门常量与两列封顶 2400(W6 起
 *   在三皮肤 views.css 的合并布局段)都是 W4 停手点, 口径不变。 */
const MERGE_STORE_KEY = "autoqb.ui.drawerMerge";
const DT_MERGE_MIN_WIDTH = 1920;
const MERGE_PAIRS = [
  { id: "gc", label: "常规&内容", tabs: ["general", "content"] },
  { id: "tp", label: "Tracker&用户", tabs: ["trackers", "peers"] },
];
/* 合并列的列头小节标题(单栏页签按钮的文案在 tpl/drawer.html 硬编码, 属其自身呈现, 不在此列) */
const DT_TAB_LABELS = { general: "常规", trackers: "Tracker", peers: "用户", content: "内容" };
/* 跨文件单点: 合并对的**结构**只在本文件定义一次, 任何消费方不得自建第二份映射
 * (双份判据即 R2 空列 bug 的根)。
 * !赋值形态与 AQB_DRAWER_TPL_REG 同(先建局部量再赋 window): 它是普通单点对象不是 mixin,
 * 不走 app.mixin 注入, 也就不用 `window.X = {` 字面量(mixin 接线守阵只钉「定义了必须注入」的
 * mixin 面, 见 _scan_mixin_wiring)。 */
const AQB_DRAWER_MERGE_SINGLE = {
  PAIRS: MERGE_PAIRS,
  MIN_WIDTH: DT_MERGE_MIN_WIDTH,
  pairOf(tab) {
    for (let i = 0; i < MERGE_PAIRS.length; i++) {
      if (MERGE_PAIRS[i].tabs.indexOf(tab) >= 0) return MERGE_PAIRS[i];
    }
    return null;
  },
};
window.AQB_DRAWER_MERGE = AQB_DRAWER_MERGE_SINGLE;

/* ---------------- 模板选择层落点(恢复注, 计划 26-10-11-2106 W7) ----------------
 * 右键菜单 computed 组 / 读侧 readSel / 显隐判据 dtHostOn / 挂载机械(_dtMount 系列/_dtSync/
 * _dtNotify/_dtRender/dtHtml/KIT/HELPERS)的原家是 drawer_templates.js(W4 期形态)。W5/W6 曾
 * 把选择层收进本文件并退役变体层(声明式密度档) —— W7 用户裁定该退役**越权**(计划目标只是
 * 「表格与主表能力统一」, 从未授权动模板), 变体层原样恢复, 选择层随之归位 drawer_templates.js
 * (装载序: 本文件 < drawer_templates.js < 变体自注册 < state.js, 见其头注); 本文件只保留
 * 合并(W4 收口)与形态判据(W3)。 */

window.AQB_DRAWER = {
  computed: {
    /* 抽屉可见性(2026-10-04 双形态; 2026-10-06 收页面守卫; 2026-10-08 三视图共用):
     * 两形态一律只在主内容页(page === "groups")渲染 —— 面板是 sticky 吸底的停靠面板, 在设置页
     * (整幅配置工作台, 自己的滚动容器铺满)会压住页面底部的内容块, 看着像设置页的一部分
     * (用户报「qB 全局流量图错误地出现在设置页」)。种子详情**三视图共用**(2026-10-08 计划
     * 26-10-08-1217): 种子页/辅种页/追剧页都是表行, 成员行 hash 三视图同源(selHashSet), 面板
     * 作为表行附属对三视图一视同仁; 不再限种子视图。
     * !状态位 drawer.open **不随切页翻**: 面板 DOM 退场但抽屉状态保持 —— 回主内容页面板连同
     *   数据/窗口选择原样回来(W1 验收项, 与原先「DOM 随种子视图 v-if 出入」同语义)。 */
    drawerVisible() {
      if (!this.drawer.open) return false;
      if (this.page !== "groups") return false;
      return true;  // 三视图共用(流量形态与种子详情都只限主内容页)
    },
    /* ---------------- 形态判据收口(W3, 计划 26-10-11-2106; W6 收全) ----------------
     * 面板两形态由一个字段裁决: kind === "seed"(种子详情, 五页签) / "traffic"(qB 口径流量图,
     * 三挂点)。此前的字面量比较散落在模板与四个片段里(drawer.html 三处 / 本文件二处 /
     * 模板选择层 / menu.js / shortcuts.js) —— 「同功能多形态各一份, 改一处漏一处」
     * (表 B 问题 4)正是从这种散点长出来的。现收成下面的派生单点。
     * !非根实例(全局 mixin 会注入 <transition> 的 BaseTransition 假实例)一律 false: 判据自带
     *   `this.drawer &&` 守卫, 调用方不必再抄一遍(旧写法每处都要写 `this.drawer &&` 或
     *   先判 `!this.drawer` 提前返回, 漏一处就是 BaseTransition 上求值抛错)。
     * W6: qb_traffic_chart.js 的 _QB_SCOPES.active/stale 与 qbCurScope 也已改吃本单点
     *   (W3 停手点「uPlot 与图表模块零改动」在 W6 兑现) —— 全仓 `drawer.kind` 字面量只余
     *   本文件两个定义处(守阵 test_frontend_drawer_form_judge_single_point 钉死)。 */
    drawerIsSeed() {
      return !!(this.drawer && this.drawer.kind === "seed");
    },
    drawerIsTraffic() {
      return !!(this.drawer && this.drawer.kind === "traffic");
    },
    /* 头部标题块的成员徽标口径(单点): 徽标色档(k-<kind>)/ 图标 / 悬浮状态语三处同源。此前那段
     * `(memberByHash.get(drawer.hash) || {}).kind || 'other'` 在头部模板里手抄三遍 —— 同一
     * 「改一处漏一处」的形态, 故一并收口(与上面两个形态判据同批, 都是「头部渲染的输入」)。
     * memberByHash 是根数据里的 Map(Vue 3 对集合做响应式代理), 缺失(换目标瞬间 / 成员不在当前
     * 视图)回落 { kind: "other" } —— 与旧模板逐字同义: 状态语走 stateText(它读 error_reason),
     * 故这里给的是**对象**而不是 kind 字符串, 不能退化成 stateText({ kind })。 */
    drawerMember() {
      const m = this.memberByHash && this.memberByHash.get(this.drawer && this.drawer.hash);
      return m || { kind: "other" };
    },
    drawerMemberKind() {
      return this.drawerMember.kind || "other";
    },
    /* ---------------- 页签合并(W4 收口, 计划 26-10-09-2219 R3 语义) ----------------
     * dtMergeOn/dtMergeTabsOn/dtPair/dtSplitOn 四个判据与 R3 逐字同义, 只换落点到面板核心;
     * dtMergeTabList/dtPairCols 是 W4 新增的**渲染单点** —— 合并页签按钮与双列列组改由
     * v-for 消费, 模板不再硬编码 gc/tp 分支(删「渲染列组 vs 命中」双份判据)。 */
    /* R3: 合并开关是否开启(off|on; 兼容 R2 旧值 gc/tp —— 初值读取已迁移, 这里再兜一道) */
    dtMergeOn() {
      return (this.drawerMerge || "off") !== "off";
    },
    /* R3: 页签栏是否呈现合并页签 —— 开关开 + 门内。页签栏只在种子详情头部渲染(流量形态另有
     * 头部), 故无需再排除流量形态。门外回落四页签(暂态遮蔽, 标志不动)。 */
    dtMergeTabsOn() {
      return this.dtMergeOn && this.dtMergeGateOk();
    },
    /* R3: 当前页签所属的合并对("gc"|"tp"|null) —— 合并双列「渲染哪两列」的单点判据,
     * 与数据供给(drawer_store.js)同源; 流量与对外页签返回 null。 */
    dtPair() {
      return this._dtPairOf(this.drawer && this.drawer.tab);
    },
    /* R2 S2(计划 26-10-09-2219)·R3 修正: 合并布局生效判据(模板 v-if 单点) —— 开关开启 +
     * 种子详情形态 + 当前页签属于某一对 + 门内。门是暂态遮蔽: dtWinW(state.js 显式建字段)由
     * 核心 resize 监听防抖回写, 标志本身不动; 关面板/流量形态自然 false。 */
    dtSplitOn() {
      if (!this.dtMergeOn) return false;
      if (this.qbTrafficActive) return false;
      if (!this.dtPair) return false;
      return this.dtMergeGateOk();
    },
    /* W4: 合并页签清单(页签栏单点) —— 注册表是 boot 期静态数据, 依赖 dtMergeTabsOn
     * 翻转即可; 高亮判据在模板内联 mt.id === dtPair(与列组同源, 无独立高亮态)。
     * 26-10-20-2231: 形状改为 <aq-seg> 契约 [{v, label}](只做投影, 结构事实仍是 MERGE_PAIRS
     * 一份; pairOf/dtPairCols 读的也还是它) —— 页签钮从此不在模板里手写。 */
    dtMergeTabList() {
      return window.AQB_DRAWER_MERGE.PAIRS.map((p) => ({ v: p.id, label: p.label }));
    },
    /* 非合并态的四页签清单(同 <aq-seg> 契约): 文案单点是 DT_TAB_LABELS(合并列的列头也读它),
     * 顺序取该表的插入序(general/trackers/peers/content) —— 模板此前四个 <button> 逐字写死,
     * 与 DT_TAB_LABELS 是同一批文案的两份拷贝。 */
    dtTabItems() {
      return Object.keys(DT_TAB_LABELS).map((t) => ({ v: t, label: DT_TAB_LABELS[t] }));
    },
    /* W4: 当前生效对的列定义(正文双列 v-for 单点)。general 列经 props 传详情(组件 prop 面
     * 与单栏一致), 其余列组件无 props(v-bind 空对象 = 无操作); label 即 .dt-col-head 文案。 */
    dtPairCols() {
      const p = window.AQB_DRAWER_MERGE.pairOf(this.drawer && this.drawer.tab);
      if (!p) return [];
      return p.tabs.map((tab) => ({
        tab,
        label: DT_TAB_LABELS[tab] || tab,
        props: tab === "general" ? { d: this.drawer.detail } : {},
      }));
    },
  },
  /* W4 收口的两条监听(语义逐字未改): (1) resize 防抖回写 dtWinW +
   * 门跨越后重挂/补给; (2) drawerMerge 换代(右键开关)后重挂 + 第二列数据补给。
   * !全局 mixin 会波及子组件与 <transition> 的 BaseTransition 假实例(其上无数据面), 必须
   * `if (!this.drawer) return;` 守卫 —— 与模板选择层的 traffic 通知同规避式(后者在
   * drawer_templates.js 的 mixin 里, 同为全局注入, 互不重复注册)。 */
  mounted() {
    if (!this.drawer) return;
    this._mergeOnResize = () => {
      clearTimeout(this._mergeResizeT);
      this._mergeResizeT = setTimeout(() => {
        this._mergeResizeT = null;
        /* 2026-10-14: 与 dtToggleMerge 同口径 —— 门跨越前先熄桥(单独一帧卸桥), 否则
         * dtSplitOn 同帧翻转时拆桥会撞上 Teleport 目标被移除, Vue 运行期崩溃。 */
        if (this.dtSplitOn) this._dtBridgesOff();
        this.dtWinW = window.innerWidth;
        this.$nextTick(() => {
          this._dtSync();  /* v-if 换代后旧宿主 isConnected 已假, 卸旧重挂(W7 恢复) */
          /* 门跨越恢复双列时第二列数据可能从未拉过(影子期零请求语义), 补给一次 */
          if (this.dtSplitOn && typeof this._drawerMergeSupply === "function") this._drawerMergeSupply();
        });
      }, 150);
    };
    window.addEventListener("resize", this._mergeOnResize);
    this._unwatchMerge = this.$watch("drawerMerge", () => {
      this.$nextTick(() => {
        this._dtSync();  /* 布局换代重挂(W7 恢复插件面) + 第二列数据补给 */
        if (this.dtSplitOn && typeof this._drawerMergeSupply === "function") this._drawerMergeSupply();
      });
    });
  },
  beforeUnmount() {
    if (this._unwatchMerge) {
      this._unwatchMerge();
      this._unwatchMerge = null;
    }
    if (this._mergeOnResize) {
      window.removeEventListener("resize", this._mergeOnResize);
      this._mergeOnResize = null;
    }
    if (this._mergeResizeT) {
      clearTimeout(this._mergeResizeT);
      this._mergeResizeT = null;
    }
  },
  methods: {
    /* ---------------- 页签合并(W4 收口) ----------------
     * 方法体与 R3 逐字同义, 只换落点; W5 起无插件挂载机械, 布局换代全靠 v-if 响应式。 */
    /* R2 S2·R3: 当前页签所属合并对("gc"|"tp"|null) —— 合并页签高亮(模板 mt.id === dtPair)、
     * 双列列组(dtPair)与数据供给(drawer_store.js)的单点判据;
     * 流量与对外页签返回 null。 */
    _dtPairOf(tab) {
      if (this.qbTrafficActive) return null;
      const p = window.AQB_DRAWER_MERGE.pairOf(tab);
      return p ? p.id : null;
    },
    /* R2 S3·R3: 合并开关宽度门(右键菜单置灰与挂载守卫共用同一判据, 常量单点 MIN_WIDTH) */
    dtMergeGateOk() {
      return (this.dtWinW || window.innerWidth || 0) >= window.AQB_DRAWER_MERGE.MIN_WIDTH;
    },
    /* R3: 右键菜单单开关落点 —— 门内才生效, 再点即关 + 落盘。
     * 布局换代靠 v-if 响应式自翻(W5 起无插件重挂); 第二列数据补给(_drawerMergeSupply,
     * 本体在 drawer_store.js)由 drawerMerge 的 $watch 单发统一触发(本文件 mounted 注册)。 */
    dtToggleMerge() {
      if (!this.dtMergeGateOk()) return; /* 置灰项双保险: class 拦显示, 这里拦行为 */
      const v = this.dtMergeOn ? "off" : "on";
      /* 2026-10-14: 先把所有变体表格体桥熄灯, **下一拍**再翻合并标志 ——
       * 桥的 v-if 与所属 DOM 分支(v-if="dtSplitOn")同帧翻转时, Vue 拆桥会撞上“Teleport
       * 目标正被同帧移除”, 报 `Cannot destructure property 'bum' of 'e' as it is null`
       * (运行期崩溃, 合并开关/视口门跨越必现 —— 经典渲染链移除后四内容页签默认带桥才暴露)。
       * 分两帧: 第一帧只卸桥(锚还在文档里), 第二帧才拆分支, 无桥可拆即无崩溃。 */
      this._dtBridgesOff();
      this.$nextTick(() => { this.drawerMerge = v; });
      try { localStorage.setItem(MERGE_STORE_KEY, JSON.stringify(v)); } catch (e) { /* 写失败本轮仍生效 */ }
      if (this.drawerMenu) this.drawerMenu.visible = false;
    },
    /* R3: 合并页签点击落点 —— 切到该对(已在其中则零副作用, 避免无谓重拉); 目标页签取对的首列
     * (列序按对固定; 双列两列都会被挂载, 对内的具体取值不影响呈现, 只决定"主列=当前页签"的
     * 挂载归属与头部模板切换器指向)。 */
    dtMergeTabPick(pairId) {
      const p = window.AQB_DRAWER_MERGE.PAIRS.find((x) => x.id === pairId);
      if (!p) return;
      if (p.tabs.indexOf(this.drawer && this.drawer.tab) >= 0) return;
      if (typeof this.drawerTab === "function") this.drawerTab(p.tabs[0]);
    },
    /* ---------------- 页签键帽徽标(计划 26-11-12-0344 S4) ----------------
     * 五页签 Alt+1..5 徽标, 串一律 shortcuts.js kbDrawerTabKbd 单点现算(按 shortcut id 引用
     * 注册表条目, 合并态与键盘 run 同表 KB_MERGE_TAB_REMAP, 模板零手抄键位串, I1)。
     * 形态: 模板经 <aq-seg> 的 :kbd-of 回调逐项取(方法而非把串烘进 dtTabItems/dtMergeTabList
     * computed —— 清单 computed 无响应式依赖会缓存一次永不重估, 键帽串跟着钉死; 方法随每次
     * 渲染重取)。草稿源 = AQB_KEYS.load() 同步快照(引擎 _kbTable 同口径)非响应式 —— 改绑
     * 即时跟随靠 kbKeysRev 代次(state.js): 适配器每个变更点(_kbReloadKeys/_kbApplyOverrides/
     * kbSaveKeys/kbDraftRevert)+1, 本方法渲染期 void 读该字段注册渲染依赖 => 变更即重渲染
     * 重取(顶栏 kbKeycapOf 同款)。沙箱(node 电池不 eval shortcuts.js)与适配器缺位时回空串
     * 不渲染 —— 键帽渲染面由 test_webui_kbd_keycap node 电池守。 */
    _dtTabKbd(pages, merged) {
      void this.kbKeysRev;  // 键位代次依赖注册(见 state.js kbKeysRev 注); 值恒取适配器快照
      if (typeof kbDrawerTabKbd !== "function") return "";
      const draft = window.AQB_KEYS && typeof window.AQB_KEYS.load === "function" ? window.AQB_KEYS.load() : null;
      return kbDrawerTabKbd(pages, merged, draft);
    },
    /* 非合并态四页签(it.v = 页签名 general/trackers/peers/content) -> 各自档位 Alt+1..4 */
    dtTabKbdOf(it) {
      return it ? this._dtTabKbd([it.v], false) : "";
    },
    /* 合并态两张对页签(it.v = 对 id gc/tp) -> 反查 KB_MERGE_TAB_REMAP 命中对内页面的档位
     * (gc = Alt+1 / tp = Alt+2); 流量页签第三张(Alt+3)见 dtTrafficKbd */
    dtMergeTabKbdOf(it) {
      const p = it && window.AQB_DRAWER_MERGE ? window.AQB_DRAWER_MERGE.PAIRS.find((x) => x.id === it.v) : null;
      return this._dtTabKbd(p ? p.tabs : [], true);
    },
    /* 流量页签按钮徽标: 非合并 Alt+5(drawer-tab-traffic)/ 合并态重排成第 3 档(drawer-tab-peers,
     * Alt+3)—— merged 判据与键盘侧同一 computed dtMergeTabsOn(_kbMergeTabsOn 只是其透传) */
    dtTrafficKbd() {
      return this._dtTabKbd(["traffic"], this.dtMergeTabsOn);
    },
    /* ---------------- 模板选择层(W7 归位 drawer_templates.js, 见其 mixin) ----------------
     * _dtCurTab/dtHostOn/dtMenuPick/dtPersistSel 已随选择层回原家; 本文件零残留(双份定义会被
     * mixin 静默覆盖, 守阵 _scan_mixin_wiring/成员重名钉会红)。 */
    /* 自动种子管理开关(种子页右键 R2 补遗): 复用 torrentCmd 回执链 */
    autoTmmToggle() {
      const m = this.menuTorrent();
      this.torrentCmd("auto-tmm", { enable: !m.auto_tmm }, m.auto_tmm ? "关闭自动种子管理" : "开启自动种子管理");
    },
    /* 右键菜单当前种子(SEED_ITEM 完整字段): 供菜单项动态文案/开关初值 */
    menuTorrent() {
      return this.memberByHash.get(this.menu.hash) || {};
    },
    /* 种子控制命令(R2): 带 body 的单种命令(校验/超级做种/强制启动/队列) —— 走既有回执链。
     * !目标解析(S3/M3, 2026-10-10): `hash` 显式传入, 缺省回落 `menu.hash`(右键菜单路径本就以被点
     *   行为目标)。此前抽屉路径靠**写 this.menu.hash** 把抽屉目标"塞"进来 —— menu 状态被当成了
     *   全局目标变量(机制 3, 见 conventions/webui-scope.md §3)。 */
    async torrentCmd(action, body = null, okText = "", hash = "") {
      this.menu.visible = false;
      const target = hash || this.menu.hash;
      if (!target) return;
      /* 强制重新汇报闸门(qB 口径): 非活跃种子(暂停/停止·排队·校验·错误)拒绝 —— 详情面板 tracker
       * 页签的重报钮已置灰(右键菜单项走 drawerReannounceGate; 旧变体 04/05/06 同款, W5 退役),
       * 这里是行为层兜底(与 ctx-menu 的"class 拦显示、行为层再拦一道"同款)。本方法两条入口共用:
       * 单选右键菜单的控制命令, 与详情面板 drawerCmd(目标 = 抽屉 hash)。 */
      if (action === "reannounce" && !this._guardReannounce({ keys: [], hashes: [target] })) return;
      /* 重新校验先确认(计划 26-10-05-0314 S3): 只拦 recheck, 其它命令通道行为不变 ——
       * 单选右键(ctx-menus.html)与抽屉内命令(drawerCmd)同走本方法, 一处接入两入口覆盖;
       * 取消 = 直接返回, 尚未发请求, 零副作用。helper 与文案单点在 commands.js。 */
      if (action === "recheck") {
        const ok = await this._recheckConfirm("该种子");
        if (!ok) return;
      }
      try {
        const resp = await this.api(`/api/torrents/${target}/${action}`, {
          method: "POST",
          body: body ? JSON.stringify(body) : undefined,
        });
        const r = await this.waitCmd(resp.cmd_id);
        if (r.ok) this.toast("已执行", "ok", 2500, { detail: `${okText || action}` });
        else {
          const rc = window.AQB_RECEIPT._rcFail(okText || action, okText || action, r);
          this.toast(rc.title, "error", 8000, { detail: rc.detail });
        }
      } catch (e) {
        if (!e.auth) this.toast("命令发送失败: " + e.message, "error", null, { detail: "命令 POST 抛错: " + e.message + "；未送达 qB，抽屉状态未改。" });
      }
    },
    /* 抽屉内命令: 与 torrentCmd 同链路, 目标 = 抽屉当前 hash(显式传参, 不动 menu 状态) */
    drawerCmd(action, body = null, okText = "") {
      this.torrentCmd(action, body, okText, this.drawer.hash);
    },
    /* ---------------- 右键跳检(P2', plan 26-09-30-0109 §3.6; S4 预检对话框 26-10-05-0314) ----------------
     * 高风险操作: 删除并以跳过校验方式重加, 本地统计(上传/下载量、做种时间)被清零,
     * 数据未经哈希校验。S4 起确认框升级为预检对话框(_skipCheckDialog, 单发/批量两入口共用):
     * 进框即禁用确认, 预检(ops 同谓词 dry-run)回执后按三分流渲染原因与逃生通道;
     * 固定警示区(统计清零/未哈希校验/无参考高风险/HR 在管)始终显示。执行走 ops 层四阶段,
     * 阻塞主循环 ~6s, 期间其它命令排队 —— waitCmd 放宽到 60s(与批量同口径)。 */
    async skipCheckTorrent() {
      this.menu.visible = false;
      const hash = this.menu.hash;
      if (!hash) return;
      await this._skipCheckDialog([hash], { mode: "single", hash, groupKeys: [], memberHashes: [hash] });
    },
    /* 跳检预检对话框状态机(S4, 计划 26-10-05-0314 §04; 单发/批量两入口共用):
     * 进框(确认禁用 + busy + 固定警示区) -> 发预检(POST /api/torrents/skip-check/precheck,
     * 后端 ops 同谓词 dry-run) -> 回执后按三分流切换:
     *   全 ok        -> 确认「跳检 N 个」(送全量, 不带 force);
     *   ok+force 混合 -> 确认「跳检 N 个可跳检」(只送 ok 子集) + 危险项「仍要强制跳检 M 个」,
     *                    勾选后确认变「强制跳检全部 N」(送全量 + force=true);
     *   force-only    -> 确认保持禁用, 勾选危险项才可执行;
     *   含 blocked    -> 确认禁用(blocked 硬闸, force 只豁瞬态闸门救不回), 按原因分组列出;
     *   预检失败      -> D10 降级: 启用普通确认(= 旧 danger 确认框行为: 确认后执行, 后端闸门
     *                    执行时照拦), 永不出强制项 —— force 必须先见赌注才出现(plan §07)。
     * 结构化骨架: 六态共用 _skipDialogView, 回执/勾选只 mutate modal.dlg 经 gate.apply 重算;
     * 只有页脚出口经骨架结算(强制勾选映射回历史 "extra" 语义), 框内动作不 resolveModal。
     * 执行路径闸门原样全跑, 预检与执行之间没有信任传递(plan §03 callout)。
     * exec: {mode:"single", hash} | {mode:"bulk", groupKeys, memberHashes} —— 提交端点与 toast
     * 形态两入口各异, 由 _skipExec 按 mode 分派; 本方法只管对话框与预检状态机。 */
    async _skipCheckDialog(hashes, exec) {
      const n = hashes.length;
      // 代际: 单例 modal 下再开新框会把旧 Promise 结算为取消 —— 旧框在途的预检回执
      // 不得污染新框, 落袋前一律按 seq 复核
      const seq = (this._skipCheckSeq = (this._skipCheckSeq || 0) + 1);
      const member = n === 1 ? (this.memberByHash.get(hashes[0]) || {}) : null;
      // 六态共用一份交互态: 预检回执与框内强制项都只改它, 再经 apply 重算同一份 modal.dlg。
      const gate = {
        state: { total: n, name: (member && member.name) || String(hashes[0] || ""), mode: "busy", force: 0, blocked: 0, rows: [], reason: "", forceOn: false },
        apply: (dlg) => {
          const v = this._skipDialogView(gate.state);
          dlg.hero = { ...v.hero };
          dlg.meta = v.meta.slice();
          dlg.busy = v.busy;
          dlg.blocks = v.blocks;
          dlg.opts = v.opts;
          dlg.ok = { ...v.ok };
          dlg._okBase = { ...v.ok };
        },
      };
      const p = this._dlgOpen({
        ...this._skipDialogView(gate.state),
        dlgActs: {
          // 强制项勾选只 mutate modal.dlg, 经 recompute 重算文案/禁用; 不结算 Promise
          recompute: (dlg) => {
            gate.state.forceOn = !!(dlg.opts && dlg.opts[0] && dlg.opts[0].checked);
            gate.apply(dlg);
          },
        },
      });
      this._skipPrecheck(seq, this.modal.mid, hashes, gate);  // 不 await: 对话框已开, 回执异步落框; mid = 本框身份戳
      let choice = await p;
      // 骨架 dlgOk 只结算 true; 危险项勾选态映射回历史的 "extra"(强制作业端点语义不变)
      if (choice === true && gate.state.forceOn) choice = "extra";
      if (!choice) return;  // 取消/Esc/遮罩: 零副作用(此时未发任何执行请求)
      // 走到这说明点的是确认/强制钮 —— _skipVerdict 只在 seq 复核通过后写入, 故取值必属
      // 当前这框(新框会先把旧 Promise 结算成取消); 兜底按降级(全量不带 force)处理
      const v = this._skipVerdict || { degraded: true, okHashes: hashes };
      if (choice === "extra") return this._skipExec(exec, hashes, true);  // 强制: 全量 + force=true
      // 确认: 降级 = 全量不带 force(= 旧确认框行为); 正常 = ok 子集(全 ok 时即全量)
      return this._skipExec(exec, v.degraded ? hashes : v.okHashes, false);
    },
    /* 跳检六态结构化视图(计划 §08 skipVm / §3.8): 纯数据组装, 句子只在常量/本函数单点;
     * 交互态(强制项勾选)由 _skipCheckDialog 的 gate 持有时不进视图模型。 */
    _skipDialogView(o) {
      const total = o.total || 0;
      const force = o.force || 0;
      const blocked = o.blocked || 0;
      const mode = o.mode || "ok";
      const blocks = [{ tone: "warn", title: "跳检的代价", note: "", rows: SKIP_COST_ROWS.slice(), foot: "" }];
      let opts = [], ok;
      if (mode === "mixed" || mode === "force") {
        blocks.push({ tone: "warn", title: "需强制", note: `${force} 个`, rows: o.rows || [], foot: "可强制跳检，强制后的风险自担。" });
        opts = [{ key: "force", label: `仍要强制跳检 ${force} 个`, note: "", checked: !!o.forceOn, danger: true, gated: false, tip: "" }];
        if (o.forceOn) ok = { text: `强制跳检全部 ${total} 个`, disabled: false, tip: "" };
        else if (mode === "force") ok = { text: `强制跳检全部 ${total} 个`, disabled: true, tip: "只能强制跳检，先勾选强制" };
        else ok = { text: `跳检 ${total - force} 个可跳检`, disabled: false, tip: "" };
      } else if (mode === "blocked") {
        blocks.push({ tone: "error", title: "禁止", note: `${blocked} 个`, rows: o.rows || [], foot: "" });
        ok = { text: `跳检 ${total} 个`, disabled: true, tip: `有 ${blocked} 个目标被禁止跳检，先解决原因` };
      } else if (mode === "degraded") {
        blocks.push({ tone: "warn", title: "预检失败", note: "", rows: [{ name: "原因", text: o.reason || "" }], foot: SKIP_PRECHECK_FALLBACK });
        ok = { text: `跳检 ${total} 个`, disabled: false, tip: "" };
      } else if (mode === "busy") {
        ok = { text: `跳检 ${total} 个`, disabled: true, tip: "正在检查前置条件" };
      } else {
        ok = { text: `跳检 ${total} 个`, disabled: false, tip: "" };
      }
      return {
        tone: "danger", title: "跳检",
        hero: total > 1 ? { kind: "count", text: `${total} 个种子` } : { kind: "name", text: String(o.name || "") },
        meta: mode === "busy" ? [] : [`可跳检 ${total - force - blocked}`, `需强制 ${force}`, `禁止 ${blocked}`],
        busy: mode === "busy" ? "正在检查前置条件…" : "",
        blocks, opts, ok,
      };
    },
    /* 预检投递与落框(不 await 调用): 回执后把三分流结果接在固定警示区之后, 并按态切换
     * 确认/强制钮。非 ok 回执与请求异常一律走 D10 降级; 403(web.skip_check_menu 关)同形 ——
     * 文案自解释, 执行端点同样有 403 兜底(fail-closed, 前端降级不构成绕过)。 */
    async _skipPrecheck(seq, mid, hashes, gate) {
      let rows = [], okHashes = [], counts = null, degraded = false;
      try {
        const resp = await this.api("/api/torrents/skip-check/precheck", {
          method: "POST",
          body: JSON.stringify({ hashes }),
        });
        const r = await this.waitCmd(resp.cmd_id, 60000);
        if (r.ok && r.truth && Array.isArray(r.truth.results)) {
          const results = r.truth.results;
          counts = {
            ok: results.filter((x) => x.cls === "ok").length,
            force: results.filter((x) => x.cls === "force").length,
            blocked: results.filter((x) => x.cls === "blocked").length,
          };
          okHashes = results.filter((x) => x.cls === "ok").map((x) => x.hash);
          rows = this._skipVerdictRows(results);
        } else {
          degraded = true;
          rows = [{ label: "预检失败", value: r.ok ? "回执缺少预检数据" : r.error }];
        }
      } catch (e) {
        if (e.auth) return;  // 401 已由 _logout 收口(modal 一并清空), 无需也不得再动
        degraded = true;
        rows = [{ label: "预检失败", value: e.message }];
      }
      // 迟到回执 / 框已关 / 已被新框取代: 不落袋(防旧结果驱动新框的按钮)。seq 复核跳检
      // 代际, 身份戳复核弹窗本身(F1-01 守卫单点 ui_feedback._modalIsCurrent) —— 取消跳检框
      // 后 seq 不递增, 用户再开限速/重命名等无关 modal(共用单例)时只有身份戳拦得住
      if (seq !== this._skipCheckSeq || !this._modalIsCurrent(mid)) return;
      this._skipVerdict = { degraded, okHashes };
      gate.state.counts = counts;
      gate.state.force = counts ? counts.force : 0;
      gate.state.blocked = counts ? counts.blocked : 0;
      gate.state.rows = rows.map((x) => ({ name: x.label, text: x.value }));
      gate.state.reason = degraded ? ((rows[0] && rows[0].value) || "") : "";
      // 六态只切交互态, 再经 gate.apply 一次性重算 modal.dlg(不 resolveModal)
      if (degraded) {
        // D10 降级: 可用普通确认(= 全量不带 force), 永不出现强制项
        gate.state.mode = "degraded";
      } else if (counts.blocked) {
        // 含 blocked: 一律不可执行, 用户须先解决原因
        gate.state.mode = "blocked";
      } else if (counts.ok && counts.force) {
        // ok+force 混合: 确认只送 ok 子集, 勾选危险项才送全量 + force=true
        gate.state.mode = "mixed";
      } else if (counts.force) {
        // force-only: 确认保持禁用, 只有勾选危险项才可执行
        gate.state.mode = "force";
      } else {
        // 全 ok: 启用确认(送全量, 不带 force)
        gate.state.mode = "ok";
      }
      gate.apply(this.modal.dlg);
    },
    /* 预检回执 -> verdict 行式明细(不含固定警示区): 批量 = 计数行 + 按原因分组行
     * (同 (cls, gate) 聚合, 「禁止 · 已完成 ×3: 名A, 名B, …」单行省略, 组内名称上限
     * 5 个 + 「等 X 个」); 单发 = 全量原因行(原因+后果+出路三段式原文, 无未过闸门时
     * 给一条「前置条件全部满足」正行)。gate 短标签表见文件头 SKIP_GATE_LABELS。 */
    _skipVerdictRows(results) {
      const rows = [];
      const ok = results.filter((x) => x.cls === "ok");
      const force = results.filter((x) => x.cls === "force");
      const blocked = results.filter((x) => x.cls === "blocked");
      if (results.length > 1) {
        rows.push({
          icon: "#i-select-all",
          // 计数行按最坏结果取档: 有禁止->error, 有需强制->warn, 全 ok->ok(计划 26-10-19-2341)
          tone: blocked.length ? "error" : force.length ? "warn" : "ok",
          label: "预检",
          value: `可跳检 ${ok.length} / 需强制 ${force.length} / 禁止 ${blocked.length}`,
        });
        const groups = new Map();
        for (const r of results) {
          for (const x of r.reasons || []) {
            const key = `${x.cls}|${x.gate}`;
            if (!groups.has(key)) groups.set(key, { cls: x.cls, gate: x.gate, names: [] });
            groups.get(key).names.push(r.name || r.hash.slice(0, 12));
          }
        }
        for (const g of groups.values()) {
          const shown = g.names.slice(0, 5);  // 组内名称展示上限 5 个
          rows.push({
            icon: g.cls === "blocked" ? "#i-x-circle" : "#i-hourglass",
            // 「禁止」此前与「需强制」共用同一个灰 —— 硬闸语义没在视觉上表达出来
            tone: g.cls === "blocked" ? "error" : "warn",
            label: `${g.cls === "blocked" ? "禁止" : "需强制"} · ${SKIP_GATE_LABELS[g.gate] || g.gate} ×${g.names.length}`,
            value: shown.join(", ") + (g.names.length > shown.length ? ` 等 ${g.names.length} 个` : ""),
            wide: true,
          });
        }
      } else {
        const reasons = (results[0] && results[0].reasons) || [];
        if (!reasons.length) {
          rows.push({ icon: "#i-check-circle", tone: "ok", label: "预检", value: "前置条件全部满足, 可跳检" });
        } else {
          for (const x of reasons) {
            rows.push({
              icon: x.cls === "blocked" ? "#i-x-circle" : "#i-hourglass",
              tone: x.cls === "blocked" ? "error" : "warn",
              label: x.cls === "blocked" ? "禁止" : "需强制",
              value: x.text,
              wide: true,
            });
          }
        }
      }
      return rows;
    },
    /* 跳检执行分派(确认/强制钮共落点): 单发 POST /api/torrents/{hash}/skip-check(body 仅在
     * force 时携带 force 键, 缺省载荷与历史一致); 批量 POST /api/torrents/bulk
     * (action=skip_check, ok 子集只走 hashes 通道, 强制按 keys+hashes 整份 + force=true)。
     * 执行路径后端重跑全部闸门 —— blocked 照旧硬拒, force 只豁瞬态; 拒绝文案经
     * error 回执 toast 展示。单枚跳检阻塞主循环 ~6s 级, waitCmd 放宽到 60s + SSE cmd
     * 事件赛跑兜底(waitCmd 实现), 回执未到前批量常驻 toast 停留「进行中」。 */
    async _skipExec(exec, hashes, force) {
      try {
        if (exec.mode === "single") {
          const hash = exec.hash;
          const m = this.memberByHash.get(hash) || {};
          const resp = await this.api(`/api/torrents/${hash}/skip-check`, {
            method: "POST",
            body: force ? JSON.stringify({ force: true }) : undefined,
          });
          const r = await this.waitCmd(resp.cmd_id, 60000);
          if (r.ok) this.toast("已跳检", "ok", 3000, { detail: `${m.name || hash.slice(0, 12)}` });
          else {
            const rc = window.AQB_RECEIPT._rcFail("跳检", "跳检", r);
            this.toast(rc.title, "error", 8000, { detail: rc.detail });
          }
          return;
        }
        const n = force ? exec.groupKeys.length + exec.memberHashes.length : hashes.length;
        const resp = await this.api("/api/torrents/bulk", {
          method: "POST",
          body: JSON.stringify({
            action: "skip_check",
            keys: force ? exec.groupKeys : [],
            hashes: force ? exec.memberHashes : hashes,
            ...(force ? { force: true } : {}),
          }),
        });
        const run = this._runningToast(`批量跳检已提交: ${n} 个目标, 每个约需数秒`, `共 ${n} 个目标已提交跳检，qB 主循环逐个执行，结果条稍后通知。`);
        const r = await this.waitCmd(resp.cmd_id, 60000);
        if (r.ok) await this._settleRunningToast(run, "ok", `已执行: 批量跳检(${n} 个目标)`, 3000, 900, `全部 ${n} 个目标的跳检已由 qB 执行完成，种子状态以本轮回执为准。`);
        else {
          const rc = window.AQB_RECEIPT._rcFail("批量跳检", "批量跳检", r);
          await this._settleRunningToast(run, "error", rc.title, 8000, 900, rc.detail);
        }
      } catch (e) {
        if (!e.auth) {
          this.toast((exec.mode === "single" ? "命令发送失败: " : "批量跳检命令发送失败: ") + e.message, "error", null,
            { detail: "跳检请求抛错: " + e.message + "（" + exec.mode + " 模式）；命令未投递，未产生校验任务。" });
        }
      }
    },
    /* ---------------- 种子编辑对话框(D 轮): 限速/分享率限制/移动/重命名 ----------------
     * 统一形态: 多字段 .modal(modal.fields) + 回执 toast; 预填当前值, 空输入 = 不修改。
     * hash 约定: 菜单调用不传参取 menu.hash, 抽屉调用显式传 drawer.hash(与 drawerCmd 同约定)。 */
    _editTargetHash(h) {
      const hash = h || this.menu.hash;
      this.menu.visible = false;
      return hash || "";
    },
    /* 编辑类对话框取当前值: 抽屉已开且同一 hash 直接用 drawer.detail(免一次请求) */
    async _editDetail(hash) {
      if (this.drawer.open && this.drawer.hash === hash && this.drawer.detail) {
        return this.drawer.detail;
      }
      try {
        const r = await this.api(`/api/torrents/${hash}`);
        return (r && r.torrent) || null;
      } catch (e) {
        if (!e.auth) this.toast("当前值获取失败: " + e.message, "error", null, { detail: "GET /api/torrents/" + hash + " 失败: " + e.message + "；无法读取当前值，编辑对话框不预填。" });
        return null;
      }
    },
    /* ---------------- 整组迁移 confirm 回路(issue 26-11-04-0734 / 计划 26-10-18-1604 P5) ----------------
     * 后端按设计「未确认零副作用」: relocate_exec 对 cls=confirm 直接 continue, 回执仍 status=ok,
     * 只在 truth.summary.confirm 里计数 —— 前端必须在 r.ok 之上再读 summary, 否则会把「等确认」
     * 误报成「已执行」。下列方法供 _editPost / _bulkEditPost 两条投递路径共用。 */
    _relocateConfirmCount(r) {
      return Number((r && r.truth && r.truth.summary && r.truth.summary.confirm) || 0);
    },
    /* 探测受理回执判别(计划 26-12-02-0054 S3): 后端 _relocate_receipt 对「仅探测中」回 warn,
     * r.ok=false 但 truth.summary.probing > 0 —— 这是受理不是失败。两条投递路径据此返回独立
     * 哨兵 "probing", 交 submitMoveDialog 收设定位置框并开探测中模态, 不落「移动失败」toast。 */
    _relocateProbingCount(r) {
      return Number((r && r.truth && r.truth.summary && r.truth.summary.probing) || 0);
    },
    /* 确认框行表: 形态/来源/目标/[实际建链位置]/未来种子/原因/提示; 目录别名把「以后新增也落新位置」讲透。
     * 多项时加 #n 前缀(verdict 行 key 按序号生成, 同 label 不会撞键)。 */
    _relocateConfirmRows(r) {
      const FORMS = { dir_alias: "目录别名(在目标路径建目录/符号链接)", file_links: "逐文件链接", direct: "直接搬移" };
      const items = ((r && r.truth && r.truth.results) || []).filter((it) => it && it.cls === "confirm");
      const multi = items.length > 1;
      const rows = [];
      items.forEach((it, i) => {
        const p = multi ? `#${i + 1} ` : "";
        const alias = it.form === "dir_alias";
        rows.push({ icon: "#i-folder-open", label: p + "迁移形态", value: FORMS[it.form] || String(it.form || "未知") });
        /* 整组语义披露(计划 26-11-07-1300 R6b, 拍板 D8): 回执 item 带 member_count 且 >1 时来源行
         * 值后缀披露成员数; 旧回执无该字段 / 单成员 = 不披露(展示形状与历史逐字一致)。
         * 只改本行 value, 不新增行, 触发条件(_relocateConfirmGate)不动。 */
        const members = Number(it.member_count || 0);
        const src = String(it.save_path || "") + (members > 1 ? `(整组 ${members} 个成员)` : "");
        rows.push({ icon: "#i-folder", label: p + "来源", value: src });
        rows.push({ icon: "#i-folder", label: p + "目标", value: String(it.target || ""), wide: true });
        /* S4/D4(计划 26-12-04-0004): 实际建链位置 —— 仅目录别名 item 带 link_path(算式同
         * 执行侧 _scope_rel); 空则整行不渲染, direct 形态仍只有来源/目标两根。 */
        const linkPath = String(it.link_path || "");
        if (linkPath) {
          rows.push({
            icon: "#i-link", label: p + "实际建链位置",
            value: linkPath + " -> " + String(it.link_target || ""), wide: true,
          });
        }
        rows.push({
          icon: alias ? "#i-warn" : "#i-info",
          label: p + "未来种子",
          value: alias
            ? "受影响: 目录别名指向新位置, 该目录以后新增/写入的文件也会落到新目标路径"
            : "不受影响: 只链接本组现有文件, 以后新增的种子仍按各自保存路径落盘",
          wide: true,
        });
        const reason = (it.reasons || []).map((x) => x && x.text).filter(Boolean).join("; ");
        if (reason) rows.push({ icon: "#i-warn", label: p + "原因", value: reason, wide: true });
        const note = (it.notes || []).filter(Boolean)[0];
        if (note) rows.push({ icon: "#i-info", label: p + "提示", value: note, wide: true });
      });
      return rows;
    },
    /* 二次确认框(返回 Promise<boolean>); 取消 = 不重发、零副作用, 回设定位置框带原路径。
     * 结构化确认(计划 §08 relocateVm): 警示色标题条 + 主色钮; 那一句「确认前不做任何改动」
     * 只住 lead, 不在块里重复; 明细行沿用 _relocateConfirmRows 单点, 只换结构化行形态。 */
    async _relocateConfirmGate(r) {
      const items = ((r && r.truth && r.truth.results) || []).filter((it) => it && it.cls === "confirm");
      if (!items.length) {  // 回执只有计数没有明细: 不猜、不弹无信息框
        this.toast("迁移未发起", "warn", 8000, { detail: "回执缺少确认明细, 请稍后重试" });
        return false;
      }
      const hasAlias = items.some((it) => it.form === "dir_alias");
      const rows = this._relocateConfirmRows(r).map((x) => ({ name: x.label, text: x.value }));
      const blocks = [
        hasAlias
          ? { tone: "warn", title: "目录别名", note: "影响以后新增", rows: [], foot: "该目录会指向新位置，以后新增或写入的文件也会落到新目标路径。" }
          : { tone: "info", title: "现有文件", note: "不影响以后新增", rows: [], foot: "只链接本组现有文件，以后新增的种子仍按各自保存路径落盘。" },
        { tone: "info", title: "目标", note: "", rows: rows, foot: "" },
      ];
      return (await this._dlgOpen({
        cls: "confirm", tone: "warn", title: "需确认: 迁移方式",
        hero: { kind: "count", text: `${items.length} 个目标` },
        lead: "确认前不做任何改动(不建任务、不动 qB)。",
        blocks: blocks,
        ok: { text: "确认迁移" }, cancel: "取消",
        dlgActs: {
          onCancel: () => {
            // 与探测失败框左钮同一个重开函数, 带回设定位置时手输的原路径
            this.openMoveDialog(this.moveTargets, this.moveScope, this.moveSingleHash, this.movePathInput || "");
          },
        },
      })) === true;
    },
    /* 探测中模态(D5/D18): 结构化进行中框(计划 §08 base-progress), 不造裸 sticky toast、
     * 不原位改字(webui.md:13)。单钮「关闭窗口(后台继续)」经 dlgActs.onOk 先清 probing 旗标
     * 再结算 —— 骨架 dlgOk 结算 true, p.then 见旗标已清即不撤待续, 后端探测继续(D8/D18)。
     * Esc / 被替换等仍走 dlgCancel -> resolveModal(false), 旗标未清故照旧撤待续。
     * 文案定性: 无 ETA、无百分比, 后端没有时长字段。 */
    _openRelocateProbeModal(cmdId) {
      this._relocateProbingOpen = true;
      const targets = this.moveTargets || { groupKeys: [], memberHashes: [] };
      const count = this._deleteMembers(targets.groupKeys, targets.memberHashes).length;
      const p = this._dlgOpen({
        cls: "progress", tone: "neutral", title: "同机探测进行中",
        hero: { kind: "count", text: `${count} 个目标` },
        busy: "正在同机探测, 请稍候…",
        lead: "正在核对 qB 与本机是否共享文件系统。本轮未建账、未下发 setLocation, 数据未移动。若确认对象在探测窗内发生变化, 仍会再次询问, 不代你点头。",
        ok: { text: "关闭窗口(后台继续)" }, cancel: "",
        dlgActs: {
          onOk: () => this._relocateProbeBackgroundClose(),
        },
      });
      p.then((choice) => {
        // 背景关闭/终态收口都先把 _relocateProbingOpen 置 false 再 resolveModal,
        // 这里只接 Esc / 被替换这类旗标仍在的取消(D30 关窗后收口人得以保留)。
        if (choice === false && this._relocateProbingOpen) this._relocateProbeCancel(cmdId);
      });
    },
    /* D18: 探测中框的关闭钮只关窗, 不撤 _probeContinuations、不发后端取消请求。
     * 顺序与 _relocateProbeTerminal 一致: 先清旗标再 resolveModal(false), 让 p.then
     * 认清「关窗=后台继续」; 晚到终态由保留的 cmd_id 收口人按 wasOpen=false 走通知面板+toast。 */
    _relocateProbeBackgroundClose() {
      this._relocateProbingOpen = false;
      this.resolveModal(false);
    },
    _relocateProbeCancel(cmdId) {
      this._relocateProbingOpen = false;
      this._relocateProbeRepost = null;
      this._probeContinuationCancel(cmdId);
    },
    /* 晚到同 cmd_id 终态(commands.js onCmdEvent 待续分派): 关探测中模态 -> 按回执收口。
     * 成功先读 confirm 桶(后端 D9 退闸: status=ok + truth.summary.confirm>0 = 零副作用等确认)——
     * 命中走二次确认回路, 不报「已移动」成功; confirm=0 才走成功文案 + 刷新抽屉。
     * 失败按 S2-A 结构化 code(probe_env/probe_fs)分流两层窗, D26: 不再认错误文案关键词;
     * 第三种无码形状落普通「移动失败」toast。
     * D30: 探测窗已被用户关闭时晚到的 confirm 不弹确认框、不自动续做 —— 只通知面板留档
     * + toast 提示“迁移在等确认, 请重新发起移动”。 */
    async _relocateProbeTerminal(rec) {
      // 必须在清零前取: 下面先置 false 再 resolveModal(false), 让 _openRelocateProbeModal
      // 的 p.then 只接用户取消, 待续收口人得以保留(关闭窗口=后台继续); wasOpen 即“窗是否还开着”。
      const wasOpen = this._relocateProbingOpen === true;
      this._relocateProbingOpen = false;
      const repost = this._relocateProbeRepost || null;
      this._relocateProbeRepost = null;
      if (this.modal && this.modal.visible) this.resolveModal(false);
      const err = String((rec && rec.error) || "");
      if (rec && rec.status === "ok") {
        if (this._relocateConfirmCount(rec) > 0) {
          if (!wasOpen) { this._relocateProbeLateConfirmNotice(); return; }
          await this._relocateProbeConfirm(rec, repost);
          return;
        }
        this.toast(this._relocateDoneText({ truth: rec.truth }, "移动"), "ok", 2500, { detail: "探测受理的晚到终态已确认, 移动指令执行完成; 目标路径与文件已按回执迁移。" });
        if (this.drawer && this.drawer.open && this.drawer.hash) this._fetchDrawerDetail();
        return;
      }
      if (rec && (rec.code === "probe_env" || rec.code === "probe_fs")) {
        await this._openRelocateProbeFailModal(rec);
        return;
      }
      this.toast(`移动失败: ${err || "未知原因"}`, "error", 8000, { detail: `迁移命令回执失败（${err || "未给出原因"}）；未进入确认/探测分支，目标路径与文件未改动。` });
    },
    /* D30 / Q28(§3.8 / §06): 探测窗已关时晚到 confirm 的唯一出口 —— 不弹二次确认框、
     * 不发重发请求, 只走通知面板记录通道(warn 档)与一条 toast。两句文案在本方法单点,
     * 面板与 toast 同一句标题, 便于用户关窗后回看。 */
    _relocateProbeLateConfirmNotice() {
      const title = "迁移在等确认，请重新发起移动";
      const detail = "探测窗已关闭; 后端回执显示本次移动仍在等待确认, 未执行任何改动。若要继续, 请重新发起移动。";
      this._recordNotice(title, detail, "warn");
      this.toast(title, "warn", null, { detail: detail });
    },
    /* 晚到终态 confirm>0 的收口(与 submitMoveDialog :1078-1097 的 confirm 回路同构):
     * 复用 _pendingRelocateConfirm 回执槽 + _relocateConfirmGate 二次确认框; 确认 = 带 confirm=true
     * 重发同一命令(成功 toast 由投递点按真实回执给), 取消 = 留提示、零副作用不重发、不谎报成功。
     * 晚到时 submitMoveDialog 已返回 —— 重发靠探测受理时锁存的 post 闭包(同一 location/targets/hash);
     * 闭包不在才退而用回执 truth.results 的 confirm 项(hashes + target)组一条最小 bulk 重发。 */
    async _relocateProbeConfirm(rec, repost) {
      this._pendingRelocateConfirm = rec;
      const receipt = this._pendingRelocateConfirm;
      this._pendingRelocateConfirm = null;
      if (!(await this._relocateConfirmGate(receipt))) {
        this.toast("迁移未发起", "warn", 8000, { detail: "已取消确认, 后端未做任何改动" });
        return;
      }
      if (typeof repost !== "function") repost = this._relocateProbeRepostFromReceipt(rec);
      if (typeof repost !== "function") {
        this.toast("迁移未发起", "warn", 8000, { detail: "无法重建原命令上下文, 请重新发起移动" });
        return;
      }
      this.moveBusy = true;
      let final = false;
      try {
        final = await repost(true);
      } finally {
        this.moveBusy = false;
      }
      if (final === true) return;  // 成功: 框已收, 成功 toast 由投递点按真实回执给
      if (final === "probing") {
        const cmdId = this._relocateProbeCmdId || "";
        this._relocateProbeCmdId = "";
        this._openRelocateProbeModal(cmdId);
        return;
      }
      if (final === "confirm") this.toast("迁移未发起", "warn", 8000, { detail: "后端仍在等确认(未执行任何改动)" });
      else this.toast("迁移重发未成功", "warn", 8000, { detail: "请检查后重新发起移动" });
    },
    /* 上下文已不在时的兜底重发: 只取回执 confirm 项里的 hashes + target 组一条 bulk 投递 */
    _relocateProbeRepostFromReceipt(rec) {
      const items = ((rec && rec.truth && rec.truth.results) || []).filter((it) => it && it.cls === "confirm");
      const hashes = [];
      let location = "";
      for (const it of items) {
        for (const h of (it.hashes || [])) if (h && !hashes.includes(h)) hashes.push(h);
        if (!location && it.target) location = it.target;
      }
      if (!location || !hashes.length) return null;
      return (confirm) => this._bulkEditPost(
        { groupKeys: [], memberHashes: hashes }, "location",
        confirm ? { location, confirm: true } : { location }, "批量移动"
      );
    },
    /* 两层失败窗(D4 / §3.10, 结构化 notice 框): 上层「原因」块 = 结构化 code 分类一句 +
     * 结论原文; 下层三条「现在能否搬」路径各带代价。D26/Q29: 只认 rec.code(probe_env /
     * probe_fs), 分类关键词表已删, 无文案兜底 —— 无码的第三种错误形状由调用方落普通
     * 「移动失败」toast, 不进本窗。只给指引与说明, 不做一键改配置 / 清缓存。
     * 左钮「重新设定位置」与确认框取消分支同一个重开函数, 带回手输的原路径(D10/P10)。 */
    async _openRelocateProbeFailModal(rec) {
      const code = (rec && rec.code) || "";
      const err = String((rec && rec.error) || "");
      const env = code === "probe_env";
      const why = env
        ? "环境性失败(未缓存): qB 连接、权限、磁盘或队列等临时故障, 与本机的文件系统可达性无关; 该结论未写入缓存, 下次真实触发自动重试。"
        : "文件系统不可达(已缓存, 同指纹不重试): qB 读不到本机 src 或写不进 dst, 通常是容器挂载 / 路径映射没有覆盖源与目标路径; 结论已缓存, 不会每轮白试。";
      const retry = env
        ? "排查 qB 连接/权限/磁盘/队列后重新发起本次移动 = 新命令 + 重新确认(新 cmd_id), 不复用旧回执与旧摘要。"
        : "修正 fs.path_map 使映射覆盖源与目标路径(改配置需重启生效); 确认 qB 与 auto-qb 确实共享文件系统后可配置 relocate.assume_shared; 手工清理 state.relocate.probes 没有 WebUI 命令, 需在服务端操作。修好后重新发起。";
      await this._dlgOpen({
        cls: "notice", tone: "danger", title: "同机探测失败",
        hero: { kind: "name", text: "本轮未移动" },
        lead: "同机探测未通过。本轮未建账、未下发 setLocation, 种子数据未移动。",
        blocks: [
          { tone: "error", title: "原因", note: env ? "环境性失败(未缓存)" : "文件系统不可达(已缓存)", rows: [{ name: "探测结论", text: err }], foot: why },
          { tone: "info", title: "路径一", note: "", rows: [], foot: "关闭 relocate.enabled: 配置热生效, 移动退化为 qB 原生 setLocation, 可立即搬。代价: 不再建 job / 目录别名 / 收尾, 不再有 foreign 与幂等保护; 若只搬组内部分成员, 共享文件被搬走会让其余成员缺文件。风险自担。" },
          { tone: "info", title: "路径二", note: "", rows: [], foot: "relocate.assume_shared=true: 配置热生效, 保留 job / 别名 / 收尾管理且跳过探测。代价: 由你声明 qB 与 auto-qb 共享文件系统, 未经实测验证; 若实际不共享, 搬错方向需全量回退写盘。风险自担。" },
          { tone: "info", title: "路径三", note: "", rows: [], foot: retry },
        ],
        left: { text: "重新设定位置" },
        ok: { text: "知道了" }, cancel: "",
        dlgActs: {
          onLeft: () => {
            this.resolveModal(false);
            this.openMoveDialog(this.moveTargets, this.moveScope, this.moveSingleHash, this.movePathInput || "");
          },
        },
      });
    },
    /* 部分组迁移关确认框(S3, 计划 26-11-11-0820 D3): 目标含「只选中一部分」的辅种组且整组
     * 迁移关闭时, 设定位置提交前弹(error 档 + danger 钮), 列受影响组与缺口成员数 —— 迁移关
     * 直发会把组内共享文件搬走, 其余未选中成员仍指向旧路径, 缺文件是必然结局且原本全程静默。
     * 确认才发; 取消由 dlgActs.onCancel 回设定位置框并带原路径(与 _relocateConfirmGate 的
     * confirm 回路同分工)。结构化补全态走 expand 左钮, 默认不补全。判定单点 = selection.js::_partialGroupsOf, 聚合单点 =
     * _partialGroupsSummary(与删除链 S2 行共用); 文案钉住词「将缺文件」与「整组迁移」
     * (S5 守阵双向钉)。 */
    async _partialMoveConfirmGate(partials) {
      const agg = this._partialGroupsSummary(partials);
      if (!agg) return true;  // R6: 聚合解析不出不误拦, 静默直发
      const targets = this.moveTargets || { groupKeys: [], memberHashes: [] };
      const keys = (targets.groupKeys || []).slice();
      const baseHashes = (targets.memberHashes || []).slice();
      // 补全集合沿用删除链单点算法, 判定仍是 selection.js::_partialGroupsOf; 默认不补全
      const extra = this._delExpandHashes(keys, baseHashes);
      const fullHashes = baseHashes.concat(extra);
      const state = { expanded: false };
      const origSingle = this.moveSingleHash;  // 取消/撤销补全要还原的单种子上下文
      const viewOf = (expanded) => {
        const hs = expanded ? fullHashes : baseHashes;
        const count = this._deleteMembers(keys, hs).length;
        return {
          cls: "confirm", tone: "danger", title: "需确认: 部分组移动",
          hero: { kind: "count", text: `${count} 个种子` },
          meta: [`目标位置 ${this.movePathInput || ""}`],
          lead: "当前未开启整组迁移, 只搬选中的种子; 组内成员共享同一份物理文件, 共享文件随选中成员搬走后, 组内其余成员仍指向旧路径。",
          blocks: expanded
            ? [{ tone: "ok", title: "已补全", note: `整组 · 已补入 ${extra.length} 个成员`, rows: [], foot: "补进来的成员共享同一份物理文件，实际占用不变。" }]
            : [{ tone: "error", title: "部分组", note: `${agg.gap} 个成员缺文件`,
              rows: partials.map((p) => ({ name: `辅种组 ${p.name}`, count: `已选 ${p.sel}/${p.total}` })),
              foot: "组内成员共享同一份文件，搬走后其余成员将缺文件。" }],
          expand: { text: expanded ? "撤销补全" : `整组一起移动(补入 ${extra.length} 个)`, on: expanded },
          ok: { text: expanded ? "开始移动" : "仍要移动" }, cancel: "取消",
        };
      };
      const p = this._dlgOpen({
        ...viewOf(false),
        dlgActs: {
          // 页脚左钮(expand)只改 modal.dlg 与调用方目标集, 不结算 Promise
          onExpand: (dlg) => {
            state.expanded = !state.expanded;
            this.moveTargets = { groupKeys: keys.slice(), memberHashes: (state.expanded ? fullHashes : baseHashes).slice() };
            // 补全必须换提交通道, 否则显示整组实际只搬一个: 进补全态清空单种子 hash, 让 post 走 bulk。
            // 撤销补全则还原, 保持未补全时仍按单种子提交。
            this.moveSingleHash = state.expanded ? "" : origSingle;
            const v = viewOf(state.expanded);
            dlg.hero = { ...v.hero };
            dlg.meta = v.meta.slice();
            dlg.blocks = v.blocks;
            dlg.expand = { ...v.expand };
            dlg.ok = { ...v.ok };
            dlg._okBase = { ...v.ok };
          },
          onCancel: () => {
            this.moveTargets = { groupKeys: keys.slice(), memberHashes: baseHashes.slice() };
            this.moveSingleHash = origSingle;  // 补全后取消也不能丢单种子上下文
            this.openMoveDialog(this.moveTargets, this.moveScope, this.moveSingleHash, this.movePathInput || "");
          },
        },
      });
      return (await p) === true;
    },
    /* 成功 toast 按真实回执计数(整组迁移回执带 truth.summary; 其余动作无 summary 走原文案) */
    _relocateDoneText(r, okText) {
      const s = (r && r.truth && r.truth.summary) || null;
      if (!s) return `已执行: ${okText}`;
      const parts = [`已发起 ${s.started || 0} 项`];
      if (s.skip) parts.push(`跳过 ${s.skip} 项`);
      if (s.blocked) parts.push(`拒绝 ${s.blocked} 项`);
      if (s.confirm) parts.push(`待确认 ${s.confirm} 项`);
      return `已执行: ${okText} — ${parts.join(" / ")}`;
    },
    /* 编辑类命令统一投递: api + waitCmd 回执 + toast 三态; 成功后按动作刷新抽屉对应页签数据。
     * 返回 true/false; 整组迁移命中 confirm 时返回 "confirm"(零副作用等确认, 交 submitMoveDialog
     * 开二次确认框后带 confirm=true 重发), 不弹成功。 */
    async _editPost(hash, action, body, okText) {
      try {
        const resp = await this.api(`/api/torrents/${hash}/${action}`, {
          method: "POST",
          body: JSON.stringify(body),
        });
        const r = await this.waitCmd(resp.cmd_id);
        /* 探测受理(warn, r.ok=false 但 truth.summary.probing>0): 独立哨兵交 submitMoveDialog 收框
         * 开探测中模态, 不落下方「移动失败」toast; 同时登记同 cmd_id 晚到终态的收口人。 */
        if (!r.ok && action === "location" && this._relocateProbingCount(r) > 0) {
          this._relocateProbeCmdId = resp.cmd_id;
          this._probeContinuationRegister(resp.cmd_id, (rec) => this._relocateProbeTerminal(rec));
          return "probing";
        }
        /* 整组迁移命中 confirm(目录别名/长路径校正): 后端零副作用等确认, 回执仍 ok —— 不报成功 */
        if (r.ok && action === "location" && this._relocateConfirmCount(r) > 0) {
          this._pendingRelocateConfirm = r;
          return "confirm";
        }
        if (r.ok) {
          /* S4(§3.7): 成功回执走 _rcOk 单点(一句结论一句原因); 失败路径仍走下方 _rcFail */
          const rc = window.AQB_RECEIPT._rcOk(rcVerbOf(okText, action), this._relocateDoneText(r, okText));
          /* 成功原因旧文案保留: tracker 成功回执断言依赖「命令已由 qB 执行成功」片段, 不能随 detail 丢失 */
          rc.detail = `${okText} 命令已由 qB 执行成功，目标状态以本轮回执为准。`;
          this.toast(rc.title, "ok", 2500, { detail: rc.detail });
          if (this.drawer.open && this.drawer.hash === hash) {
            this._fetchDrawerDetail();
            if (action.startsWith("trackers/")) this._fetchDrawerTrackers(true);
            else if (action === "files/priority" || action === "rename-fs") this._fetchDrawerFiles(true);
          }
          return true;
        }
        const rc = window.AQB_RECEIPT._rcFail(rcVerbOf(okText, action), okText, r);
        this.toast(rc.title, "error", 8000, { detail: rc.detail });
      } catch (e) {
        if (!e.auth) this.toast(`${okText}命令发送失败: ` + e.message, "error", null, { detail: `${okText} 的 POST 抛错: ${e.message}；命令未投递到后端，本地状态未改。` });
      }
      return false;
    },
    /* 速度限制…: 上传/下载两输入(KiB/s; 空=不改, 0=不限) -> POST limits(×1024 转 bytes, 0 原样传) */
    async editLimits(h = "") {
      const hash = this._editTargetHash(h);
      if (!hash) return;
      const d = await this._editDetail(hash);
      const kiB = (bytes) => (bytes > 0 ? String(Math.round(this.bytesToKib(bytes))) : "");  // 不限/未设(≤0)留空
      /* S4(D6): 表单类走结构化骨架 —— 校验交给 fields 的 rule(nonneg)在框内即时完成,
       * 主对象显示当前种子名。下面的 Number 检查只作防御兜底, 正常路径不会触发。 */
      const res = await this._dlgOpen({
        cls: "form", tone: "neutral", title: "速度限制",
        hero: { kind: "name", text: (d && d.name) || hash },
        fields: [
          { key: "up", label: "上传限制", unit: "KiB/s", value: d ? kiB(d.up_limit) : "", placeholder: "留空不修改，0 = 不限", rule: "nonneg" },
          { key: "dl", label: "下载限制", unit: "KiB/s", value: d ? kiB(d.dl_limit) : "", placeholder: "留空不修改，0 = 不限", rule: "nonneg" },
        ],
        ok: { text: "应用" },
      });
      if (!res) return;
      const body = {};
      for (const [k, key] of [["up", "up_limit"], ["dl", "dl_limit"]]) {
        if (res[k] === "") continue;  // 空 = 不修改
        const n = Number(res[k]);
        if (!Number.isFinite(n) || n < 0) {
          this.toast("限速值无效", "warn", null, { detail: "需为非负数字(KiB/s)" });
          return;
        }
        body[key] = Math.round(this.kibToBytes(n));  // KiB/s -> bytes/s; 0 原样传(后端语义 = 不限)
      }
      if (!Object.keys(body).length) {
        this.toast("未作修改", "ok", 2000, { detail: "输入与当前值一致" });
        return;
      }
      await this._editPost(hash, "limits", body, "限速已更新");
    },
    /* 分享率限制…: 分享率/做种时间(h)/不活跃做种时间(h) -> POST share-limits(-2 = 恢复全局默认)
     * 哨兵语义与后端 commands_limit.py::_cmd_set_share_limits 对齐: 对话框只提供 -2 恢复全局
     * (校验只放非负数字与 -2); 后端 -1 = 不限制语义保留但对话框不设入口(残余入池, R5#60)。 */
    async editShareLimits(h = "") {
      const hash = this._editTargetHash(h);
      if (!hash) return;
      const d = await this._editDetail(hash);
      const hrs = (sec) => (sec > 0 ? String(Math.round((sec / 3600) * 100) / 100) : "");  // 哨兵/未设留空: -2=全局, -1=不限制(仅后端语义, 对话框无入口), 0=未设
      /* S4(D7): 表单类走结构化骨架 —— 三字段各带 rule(global/hours/hours)框内即时校验,
       * "-2 = 恢复全局默认"写在每个字段 help(语义不动, D21; -1 仍无入口)。 */
      const res = await this._dlgOpen({
        cls: "form", tone: "neutral", title: "分享率限制",
        hero: { kind: "name", text: (d && d.name) || hash },
        lead: "达到任一限制后该种子将停止做种。",
        fields: [
          { key: "ratio", label: "分享率上限", value: d && d.max_ratio >= 0 ? String(d.max_ratio) : "", help: "-2 = 恢复全局默认", rule: "global" },
          { key: "time", label: "做种时间上限", unit: "小时", value: d ? hrs(d.max_seeding_time) : "", help: "-2 = 恢复全局默认", rule: "hours" },
          { key: "inactive", label: "不活跃做种上限", unit: "小时", value: d ? hrs(d.max_inactive_seeding_time) : "", help: "-2 = 恢复全局默认", rule: "hours" },
        ],
        ok: { text: "应用" },
      });
      if (!res) return;
      const body = {};
      if (res.ratio !== "") {
        const n = Number(res.ratio);
        if (!Number.isFinite(n) || (n < 0 && n !== -2)) {
          this.toast("分享率无效", "warn", null, { detail: "需为非负数字或 -2" });
          return;
        }
        body.ratio_limit = n;
      }
      for (const [k, key] of [["time", "seeding_time_limit"], ["inactive", "inactive_seeding_time_limit"]]) {
        if (res[k] === "") continue;  // 空 = 不修改
        const n = Number(res[k]);
        if (!Number.isFinite(n) || (n < 0 && n !== -2)) {
          this.toast("时长无效", "warn", null, { detail: "需为非负小时数或 -2" });
          return;
        }
        body[key] = n === -2 ? -2 : Math.round(n * 3600);  // 小时 -> 秒; -2 原样(用全局)
      }
      if (!Object.keys(body).length) {
        this.toast("未作修改", "ok", 2000, { detail: "输入与当前值一致" });
        return;
      }
      await this._editPost(hash, "share-limits", body, "分享率限制已更新");
    },
    /* 设定位置…(2026-10-13): 单种子/单组/多选批量三入口统一改, 保存路径下拉候选按「最近使用」
     * 排序(与添加种子保存路径同口径, 复用 add_torrent.js 的 _addRecencyMaps/_addOrderByRecent/_addNormPath
     * 单点 —— 全局 mixin 合并, 跨模块互调与拆分前逐字等价)。下拉候选 = /api/paths 已知保存路径;
     * 单种子预填当前 save_path, 批量/单组无预填(各值不同, 预填误导)。目标集合打开时刻锁定(与 meta 同口径)。
     * combobox 收层/限高/悬停与添加种子三下拉 + meta 分类同套口径(见 pitfalls/web-ui/combobox-focusout-close)。
     * 三入口名/签名(editMove/editMoveMulti/editMoveGroup)与下游投递(editMove->_editPost,
     * editMoveMulti/editMoveGroup->_bulkEditPost)不变 —— 守阵 + 触发登记表钉这些。 */
    async editMove(h = "") {
      const hash = this._editTargetHash(h);
      if (!hash) return;
      const d = await this._editDetail(hash);
      return this.openMoveDialog({ groupKeys: [], memberHashes: [hash] }, "", hash, d ? d.save_path || "" : "");
    },
    /* ---------------- 设定位置对话框状态机(单种子/单组/多选批量共用) ---------------- */
    openMoveDialog(targets, scope, singleHash, prefill) {
      this.moveTargets = targets;
      this.moveOpen = true;
      this.moveSingleHash = singleHash;
      this.moveScope = scope;
      this.moveCount = targets.groupKeys.length + targets.memberHashes.length;
      this.movePathMenu = false;
      this.movePathHi = -1;
      this.movePathMouseAt = null;
      this.moveBusy = false;
      this.movePathInput = prefill || "";
      /* 部分组扩张披露条数据(S4, 计划 26-11-11-0820 D4): 迁移开(flags.relocate_enabled === true)
       * 时开框瞬间算一次部分组聚合存入, 供 move-dialog.html 披露条消费。!R2 硬约束: 模板不得引用
       * _ 前缀标识符(Vue 模板编译器不解析, delete_flow.js WARN 原注), 故判定/聚合单点
       * (_partialGroupsOf/_partialGroupsSummary)只在 JS 侧带接收者消费, 模板只读本非下划线字段。
       * 迁移关是 S3 确认框的面(不在此算, 重开也落 null); 旗标解析不出(R6)降级为无条;
       * 非部分组 _partialGroupsSummary 返回 null 同样无条。R6 竞态同口径: 披露条只在开框瞬间
       * 算得出才显示, 开框到提交之间组解散/成员增减不追算不阻断 —— 迁移开的提交面行为安全
       * 由后端 _buckets 级联保证(与删除链「解析出不拦」同族哲学)。 */
      this.movePartialDisclosure = null;
      if (this.flags && this.flags.relocate_enabled === true) {
        this.movePartialDisclosure = this._partialGroupsSummary(this._partialGroupsOf(
          (targets && targets.groupKeys) || [],
          (targets && targets.memberHashes) || [],
        ));
      }
      this.loadMoveOptions();
      // 惰性补拉(issue 26-11-11-0633): flags 未取到时补一发, 「整组迁移已启用」提示
      // (move-dialog.html v-if="flags.relocate_enabled")补拉成功后按响应式亮起;
      // fire-and-forget 不阻塞开框, 已取到/在途时零副作用
      this.ensureWebFlags();
      // 开对话框即聚焦输入框(键盘路径可直接打字/回车), 但**不展开下拉**(2026-10-29 用户拍板):
      // 打开就弹面板会让「第一眼」是开层态, 收层时窗口高度骤变 = 跳变。抑制标志只消费一次,
      // 之后点输入框 / 按方向键照常展开(见 openMovePathMenu 首行)。
      this.moveSuppressOpen = true;
      clearTimeout(this._movePopSettleT);
      this.$nextTick(() => {
        const el = this.$refs.movePathInputEl;
        if (el) el.focus();
      });
    },
    closeMove() {
      if (this.moveBusy) return;  // 命令回执等待期不允许误关(与 meta 同口径)
      clearTimeout(this._movePopSettleT);
      this.moveOpen = false;
    },
    async loadMoveOptions() {
      // 路径候选拉(与添加种子保存路径同端点); 单端点失败静默降级为空(不阻塞对话框, 照 loadAddOptions 先例)
      let paths = [];
      try {
        paths = (await this.api("/api/paths")).paths || [];
      } catch (e) {
        paths = [];
      }
      if (this.moveOpen) {  // 仅对话框仍开着时回填(慢响应不得污染下一次打开)
        // 「最近使用」排序单点复用(与添加种子保存路径同口径): 跨视图取数 _addRecencyMaps 现算
        const recent = this._addRecencyMaps();
        this.movePathOptions = _addOrderByRecent(paths, recent.path);
      }
    },
    openMovePathMenu() {
      // 打开即聚焦的那一次不展开(2026-10-29): 抑制标志只消费一次, 之后点输入框/方向键照常展开
      if (this.moveSuppressOpen) { this.moveSuppressOpen = false; return; }
      this._popBlurCancel("_movePopBlurT");  // 焦点回到本输入框时撤销挂起的失焦收层, 菜单不闪
      this.movePathMouseAt = null;  // 开层复位悬停门限坐标(同 addCatMouseAt)
      this.movePathHi = this.movePathOptions.indexOf(this.movePathInput.trim());
      this.movePathMenu = true;
      this._hiScroll("movePathList");
      this._movePopSettle();  // 高度过渡结束后复位重测限高(过渡中量到的净空只有一半)
    },
    /* 高度过渡后的限高重测(2026-10-29): 开层时 body 的 padding-bottom 走 200ms 过渡, 过渡中量到的
     * 净空偏小会把列表误限到 120px 且不再自恢复 -> 过渡结束(+余量)后 _fitAddPop 复位重测一次。
     * 时长单点见文件头 MOVE_POP_SETTLE_MS(必须 > CSS 过渡时长, 改任一边同步另一边)。 */
    _movePopSettle() {
      clearTimeout(this._movePopSettleT);
      this._movePopSettleT = setTimeout(() => {
        if (this.movePathMenu) this._fitAddPop("movePathList");
      }, MOVE_POP_SETTLE_MS);
    },
    moveApplyPath(p) {
      // 点选候选 = 只回填 + 收面板, **不提交**(2026-10-29 用户报障「点选项就移动」): 真正移动只由
      // 「设定位置」按钮或手输回车发起, 与添加种子 pickAddPath 同口径(那边点选也只回填)。
      this.movePathInput = p;
      this.movePathMenu = false;
      this.movePathHi = -1;
      clearTimeout(this._movePopSettleT);
    },
    onMovePathKeydown(e) {
      // 与 meta 分类下拉同套单点(comboKeydown, add_torrent.js): 上下循环高亮(开层即展开)。
      // 2026-10-29 起语义分两条: 有高亮项回车 = 只回填(经 moveApplyPath, 再按一次才提交);
      // 无高亮/手输回车 = 直接提交(走 onEnter 钩子, 其余四个下拉不传该钩子)。Esc 只收面板。
      this.comboKeydown({
        items: () => this.movePathOptions,
        open: () => this.movePathMenu,
        setOpen: (v) => { this.movePathMenu = v; },
        hi: () => this.movePathHi,
        setHi: (v) => { this.movePathHi = v; },
        onPick: (p) => this.moveApplyPath(p),
        enterFallback: () => { const p = (this.movePathInput || "").trim(); return p || null; },
        // 回车直接提交: 回车是明确的确认手势(不是误点), 手输路径后不该逼用户再挪鼠标
        onEnter: (p) => { this.movePathInput = p; this.movePathMenu = false; this.movePathHi = -1; this.submitMoveDialog(); },
        listRef: "movePathList",
        openOnArrow: true,
      }, e);
    },
    /* 失焦收层(与添加种子三下拉 + meta 分类同套单点 _popBlurArm, 见 pitfalls/web-ui/combobox-focusout-close:
     * 40ms 合帧守卫是必需的 —— 点字段 label(for= 转发激活)时浏览器先 blur 再把焦点转回输入框,
     * 同步收层 = 关了又开; 焦点真回来由 openMovePathMenu 撤销。收层前问 _popBlurShouldHold(add_torrent.js 单点)。 */
    movePathBlurClose() {
      this._popBlurArm("_movePopBlurT", () => {
        clearTimeout(this._movePopSettleT);
        this.movePathMenu = false;
        this.movePathHi = -1;
      });
    },
    async submitMoveDialog() {
      if (this.moveBusy) return;
      const location = String(this.movePathInput || "").trim();
      if (!location) {
        this.toast("路径不能为空", "warn", null, { detail: "请填写新的保存位置" });
        return;
      }
      const post = (confirm) => {
        const body = confirm ? { location, confirm: true } : { location };
        return this.moveSingleHash
          ? this._editPost(this.moveSingleHash, "location", body, "移动")
          : this._bulkEditPost(this.moveTargets, "location", body, "批量移动");
      };
      /* 部分组迁移关确认框(S3, 计划 26-11-11-0820 D3): 目标含部分组且**明确知道整组迁移关**
       * 时, 确认才发; 迁移开(flags.relocate_enabled)不弹(那是 S4 披露条的面, 行为安全由后端
       * _buckets 级联全组保证); 非部分组维持现状直发零新增弹层。R6: 旗标解析不出(flags 取不到/
       * relocate_enabled 非 false)与组判定解析不出(快照竞态/decoratedGroups 缺失)一律静默
       * 直发, 绝不因判定失败阻断正常操作。 */
      let gated = null;  // 闸内确认后投递的重开钩子(确认框把框先收了, 失败须照 confirm 回路失败分支重开)
      if (this.flags && this.flags.relocate_enabled === false) {
        const partials = this._partialGroupsOf(
          (this.moveTargets && this.moveTargets.groupKeys) || [],
          (this.moveTargets && this.moveTargets.memberHashes) || [],
        );
        if (partials.length) {
          /* 弹层顺序照 confirm 回路先例(R3 防双遮罩互盖, :866-876 逐位复刻): 两层全屏遮罩
           * 同 z-index 且 move-dialog 在 DOM 靠后, 留着会被确认框盖住 —— 先收 moveOpen 再开
           * 确认框, 取消带原路径重开(可改路径/改选整组再试), 确认则落回下方正常投递链。 */
          this.moveOpen = false;
          const reopen = () => this.openMoveDialog(this.moveTargets, this.moveScope, this.moveSingleHash, location);
          // 取消的重开由确认框 dlgActs.onCancel 统一做(带回原路径), 此处只收口零副作用返回
          if (!(await this._partialMoveConfirmGate(partials))) return;
          gated = reopen;  // 确认后投递若失败, 框已被闸先收 —— 末尾带原路径重开, 手输路径不丢
        }
      }
      this.moveBusy = true;
      let ok = false;
      try {
        // 部分组闸放行位(issue 26-11-11-0823): 闸内确认过(gated 非空)即带 confirm=true 重发 ——
        // 后端迁移关部分组闸「无 confirm 拒单、confirm 放行」, S3 确认框就是那道确认。
        // 旗标陈旧致后端实际武装态时 confirm 会被 relocate 消费(跳过其交互确认回执):
        // 用户刚在 S3 框确认过同一动作, 语义已满足, 且 blocked/部署/探测闸全部照跑不受影响。
        ok = await post(gated !== null);
      } finally {
        this.moveBusy = false;
      }
      /* 探测受理(计划 26-12-02-0054 S3): 先收设定位置框(两层遮罩同 z-index, 留着会被模态盖住),
       * 再开探测中模态; 不再重开设定位置框、不弹失败 toast。晚到同 cmd_id 终态由 commands.js
       * 待续分派调 _relocateProbeTerminal 收口; 取消只关前端窗, 后端探测继续(D8)。 */
      if (ok === "probing") {
        const cmdId = this._relocateProbeCmdId || "";
        this._relocateProbeCmdId = "";
        /* 锁存投递闭包: 晚到终态若带 confirm 桶, submitMoveDialog 早已返回 —— _relocateProbeTerminal
         * 靠这条闭包带 confirm=true 重发同一 location/targets/hash(与下方 confirm 回路同构)。 */
        this._relocateProbeRepost = post;
        this.moveOpen = false;
        this._openRelocateProbeModal(cmdId);
        return;
      }
      /* confirm 回路(issue 26-11-04-0734): 后端零副作用等确认 -> 先收设定位置框再开确认框。
       * 两层全屏遮罩同 z-index 且 move-dialog 在 DOM 靠后, 留着会被确认框盖住; 取消/失败则带
       * 原路径重开(可改路径再试), 确认则带 confirm=true 重发同一命令。 */
      if (ok === "confirm") {
        const receipt = this._pendingRelocateConfirm;
        this._pendingRelocateConfirm = null;
        this.moveOpen = false;
        const reopen = () => this.openMoveDialog(this.moveTargets, this.moveScope, this.moveSingleHash, location);
        // 取消的重开由确认框 dlgActs.onCancel 统一做(带回原路径), 此处只收口零副作用返回
        if (!(await this._relocateConfirmGate(receipt))) return;
        this.moveBusy = true;
        let final = false;
        try {
          final = await post(true);
        } finally {
          this.moveBusy = false;
        }
        if (final === true) return;  // 成功: 框已收, 成功 toast 由投递点按真实回执给
        if (final === "confirm") this.toast("迁移未发起", "warn", 8000, { detail: "后端仍在等确认(未执行任何改动)" });
        reopen();
        return;
      }
      if (ok) this.moveOpen = false;  // 成功即关(与添加种子同口径); 失败留对话框开着让用户改路径
      else if (gated) gated();  // 闸内确认后失败: 框已被闸先收, :929 的「留着」落空 —— 照 confirm 回路失败分支带原路径重开
    },
    /* ---------------- 批量编辑(多选右键, 计划 26-10-02-1955 W2): 批量限速 / 批量移动 ----------------
     * 与单选编辑同一家族, 但三处不同: 目标集合是整个选中集合(_bulkTargets 口径, 组键 + 成员 hash
     * 整份交给后端, 展开去重的单一权威在后端); 无当前值可预填(多选各值不同, 预填必然误导);
     * 提交走 /api/torrents/bulk 合单通道(一次 POST + 一个聚合回执), 不做乐观贴片 —— 限速/移动
     * 的行值由 QbApi 写方法同步 store 快照 + bulk_torrents 的 RESYNC 补刷新落行(与标签/分类
     * 的 _metaBulk 同一观感)。 */
    /* 批量速度限制…: 双输入各自独立, 留空 = 该方向不提交(D3 拍板), KiB/s ×1024 与单选同口径。
     * targets / scope 可覆盖: 单组右键(editLimitsGroup)传该组成员 + scope="该组的";
     * 缺省 = 多选右键(选中集合 + "选中的")。 */
    async editLimitsMulti(targets = null, scope = "选中的") {
      this.menu.visible = false;
      targets = targets || this._bulkTargets();
      if (!targets.groupKeys.length && !targets.memberHashes.length) return;
      /* S4(D8): 表单类走结构化骨架 —— 多目标显示计数, 两字段 rule(nonneg)框内即时校验;
       * 无预填(各目标值不同), scope 仅保留在签名里供单组入口透传。 */
      const res = await this._dlgOpen({
        cls: "form", tone: "neutral", title: "批量速度限制",
        hero: { kind: "count", text: `${targets.groupKeys.length + targets.memberHashes.length} 个种子` },
        fields: [
          { key: "up", label: "上传限制", unit: "KiB/s", value: "", placeholder: "留空不修改，0 = 不限", rule: "nonneg" },
          { key: "dl", label: "下载限制", unit: "KiB/s", value: "", placeholder: "留空不修改，0 = 不限", rule: "nonneg" },
        ],
        ok: { text: "应用" },
      });
      if (!res) return;
      const body = {};
      for (const [k, key] of [["up", "up_limit"], ["dl", "dl_limit"]]) {
        if (res[k] === "") continue;  // 空 = 不修改该项(只提交有值方向)
        const n = Number(res[k]);
        if (!Number.isFinite(n) || n < 0) {
          this.toast("限速值无效", "warn", null, { detail: "需为非负数字(KiB/s)" });
          return;
        }
        body[key] = Math.round(this.kibToBytes(n));  // KiB/s 转 bytes/s; 0 原样传(qB 语义 = 不限)
      }
      if (!Object.keys(body).length) {
        this.toast("未作修改", "ok", 2000, { detail: "输入与当前值一致" });
        return;
      }
      await this._bulkEditPost(targets, "limits", body, "批量速度限制");
    },
    /* 批量设定位置…: 与单种子同对话框状态机(openMoveDialog), 多选无预填(各值不同, 预填误导)。
     * targets / scope 可覆盖: 单组右键(editMoveGroup)传该组成员 + scope="该组的"; 缺省 = 多选右键。
     * 提交走 _bulkEditPost(与单种子 _editPost 同链路, 由 submitMoveDialog 按 moveSingleHash 分). */
    async editMoveMulti(targets = null, scope = "选中的") {
      this.menu.visible = false;
      targets = targets || this._bulkTargets();
      const n = targets.groupKeys.length + targets.memberHashes.length;
      if (!n) return;
      return this.openMoveDialog(targets, scope, "", "");
    },
    /* 批量跳检…(计划 26-10-02-1955 W3; S4 起确认框升级为预检对话框 26-10-05-0314):
     * 目标集合缺省 = _bulkTargets(多选右键), 单组右键(skipCheckGroup)传该组成员;
     * 组键就地展开成成员 hash 后交 _skipCheckDialog(预检展示与
     * ok 子集的单一口径); 强制路径仍按 keys+hashes 双通道整份提交(与历史载荷同形 + force 键)。
     * 菜单显隐由 flags.skip_check_menu 门控(W1), 后端 bulk 分派处同样 fail-closed。 */
    async skipCheckMulti(targets = null) {
      this.menu.visible = false;
      targets = targets || this._bulkTargets();
      const n = targets.groupKeys.length + targets.memberHashes.length;
      if (!n) return;
      const hashes = [...targets.memberHashes];
      for (const k of targets.groupKeys) {
        const g = this._findGroup(k);
        for (const m of (g && g.members) || []) {
          if (!hashes.includes(m.hash)) hashes.push(m.hash);
        }
      }
      await this._skipCheckDialog(hashes, { mode: "bulk", groupKeys: targets.groupKeys, memberHashes: targets.memberHashes });
    },
    /* 批量编辑统一投递: 与 _metaBulk 同链路(api + waitCmd + toast 三态), 目标集合用打开
     * 对话框时刻锁定的 targets; 不做乐观贴片(见本节头注释)。 */
    async _bulkEditPost(targets, action, extra, okText) {
      const { groupKeys, memberHashes } = targets;
      try {
        const resp = await this.api("/api/torrents/bulk", {
          method: "POST",
          body: JSON.stringify({ action, keys: groupKeys, hashes: memberHashes, ...extra }),
        });
        const r = await this.waitCmd(resp.cmd_id);
        /* 探测受理: 同 _editPost, 返回 "probing" 并登记晚到终态收口人, 不落失败 toast */
        if (!r.ok && action === "location" && this._relocateProbingCount(r) > 0) {
          this._relocateProbeCmdId = resp.cmd_id;
          this._probeContinuationRegister(resp.cmd_id, (rec) => this._relocateProbeTerminal(rec));
          return "probing";
        }
        /* 整组迁移命中 confirm: 同 _editPost, 返回 "confirm" 交 submitMoveDialog 二次确认后重发 */
        if (r.ok && action === "location" && this._relocateConfirmCount(r) > 0) {
          this._pendingRelocateConfirm = r;
          return "confirm";
        }
        if (r.ok) {
          /* S4(§3.7): 成功回执走 _rcOk 单点; 失败路径仍走下方 _rcFail */
          const done = this._relocateDoneText(r, `${okText}(${groupKeys.length + memberHashes.length} 个目标)`);
          const rc = window.AQB_RECEIPT._rcOk(rcVerbOf(okText, action), done);
          /* 成功原因旧文案保留: 批量成功回执明细须逐字还原「已对 N 个目标执行成功, 目标状态以回执为准。」 */
          rc.detail = `${okText} 已对 ${groupKeys.length + memberHashes.length} 个目标执行成功，目标状态以回执为准。`;
          this.toast(rc.title, "ok", 2500, { detail: rc.detail });
        } else {
          const rc = window.AQB_RECEIPT._rcFail(rcVerbOf(okText, action), okText, r);
          this.toast(rc.title, "error", 8000, { detail: rc.detail });
        }
        return r.ok;
      } catch (e) {
        if (!e.auth) this.toast(`${okText}命令发送失败: ` + e.message, "error", null, { detail: `${okText} 的 POST 抛错: ${e.message}；命令未投递到后端，本地状态未改。` });
        return false;
      }
    },
    /* 重命名…: 种子显示名(不改磁盘文件名) -> POST rename */
    async editRename(h = "") {
      const hash = this._editTargetHash(h);
      if (!hash) return;
      const d = await this._editDetail(hash);
      /* S4(D9): 表单类走结构化骨架。宽档照旧 860px —— wide:true 经 dialog-structured.html
       * 的 width-class 落 .modal.dlg-modal.is-wide, structured_dialog.css 映射到
       * --modal-w-add(与设定位置/添加种子同档); 不再复用通用框的 cls:"rename-dialog"。
       * 主对象 = 当前名; 新名称字段 rule(nonempty)框内即时校验。 */
      const res = await this._dlgOpen({
        cls: "form", tone: "neutral", wide: true, title: "重命名种子",
        hero: { kind: "name", text: (d && d.name) || hash },
        fields: [{ key: "name", label: "新名称", value: d ? d.name || "" : "", help: "只改显示名，不影响磁盘上的文件和目录名。", rule: "nonempty" }],
        ok: { text: "重命名" },
      });
      if (!res) return;
      if (!res.name) {
        this.toast("名称不能为空", "warn", null, { detail: "请输入新的显示名" });
        return;
      }
      /* S1 重命名乐观补丁(计划 26-10-30-0610): 对话框确认后、POST 之前把新名贴上行与抽屉。
       * 覆盖面(决策 D3): _forEachRow 三数组(torrents/singles/组成员)+ 抽屉 detail;
       * 头部标题(drawerTitle)经 memberByHash 自动跟随 —— memberByHash 的值与三数组是
       * **同一批对象引用**, 补丁落行即落索引, 无需(也不得)另写一份。
       * 回执链沿用 _editPost: ok 转 hold(值覆盖保持到快照 name 同意, 不弹回),
       * error / 发送异常 / 等待超时都返回 false -> resolveOptimistic(false) 回滚原名;
       * 3s 无回执由 _expirePending 兜底回滚, 不留假状态。
       * 回滚面对称覆盖抽屉 detail(_syncDrawerRollback, issue 26-10-30-0818): 贴补丁时写了
       * detail.name, 失败/超时两条回滚出口都必须把它还原, 否则抽屉标题回落分支停留新名直到重开。 */
      const prevDetailName = (this.drawer.open && this.drawer.hash === hash && this.drawer.detail)
        ? this.drawer.detail.name : null;
      this.applyOptimisticPatch([hash], "rename", { name: res.name });
      if (prevDetailName !== null) {
        this.drawer.detail.name = res.name;
        /* hash 不在当前视图三数组时 applyOptimisticPatch 采不到 prev, detail 是该 hash 唯一的
         * 旧名落点 —— 回填进 op.prev 让失败/超时回滚仍有原名可退(issue 26-10-30-0818);
         * 行在视图时 prev.name 已采到真值, 不覆盖。 */
        const op = this.pendingOps[hash];
        if (op && op.prev.name === undefined) op.prev.name = prevDetailName;
      }
      const ok = await this._editPost(hash, "rename", { name: res.name }, "已重命名");
      this.resolveOptimistic([hash], ok);
    },
  },
  watch: {
    /* 设定位置下拉限高(与添加种子三下拉 + meta 分类同口径, add_torrent.js::_fitAddPop 注释):
     * 开层(watcher movePathMenu)/候选到位(loadMoveOptions)/过滤词变化(movePathInput)三处都要重限,
     * 少一处出现"删字后候选涨回全量把对话框撑变形"。 */
    movePathMenu(v) {
      if (v) this._fitAddPop("movePathList");
    },
    movePathInput() {
      if (this.movePathMenu) this._fitAddPop("movePathList");
    },
    movePathOptions() {
      if (this.movePathMenu) this._fitAddPop("movePathList");
    },
  },
};
