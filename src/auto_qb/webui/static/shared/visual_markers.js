/* auto-qb WEB UI · 设置页「WebUI」卡的视觉标识映射编辑器(计划 26-12-16-0230 §03① / §04 S1, D6/D7/D8/D9/D11/D12;
 * 26-12-23-1850 D20 加可选 icon 选择器)
 *
 * 分工(与 transfer_targets.js / ctx_menu_custom.js 同款分层):
 *   本文件                      行为层: 读 config.web.visual_markers -> 用户增删改排 -> 整对象替换写回配置树
 *   tpl/visual-markers.html     x-template(aq-visual-markers 组件, into: body): 只摆列表与控件
 *   tpl/settings-detail.html    <template v-else-if="hub.view === 'webui'"> 里一行挂载
 *
 * 草稿不另存(同 ctx_menu_custom.js / transfer_targets.js):
 *   编辑直接落在 cfg.tree.config.web.visual_markers —— 面板显示的永远是"当前草稿"本身。
 *   脏标记由 cfgDirty(全树 JSON 对比 baseline)自动接管, 保存走全局 cfgSave(无独立保存钮),
 *   放弃走全局 cfgDiscard —— 与其它配置项一字不差的语义。写回一律**整对象替换**
 *   (this.cfg.tree.config.web = {...}): 不给"深层新增键没触发渲染"留理论缝隙。
 *
 * !空列表 != 缺键(与 transfer 的「空表删键」刻意相反, 别照抄):
 *   后端语义(计划 D7, 黄金法则 2 保守默认): 键缺失 / 无 markers 键 = 6 项系统预置(预置为缺省生成);
 *   显式 markers: [] = 清空(零视觉变化)。所以:
 *   - 「清空」= 写 { markers: [] } —— markers: [] 必须在树里(空列表不被 _strip_none 剥掉);
 *   - 「恢复预置」= 删 web.visual_markers 键(回到缺省生成, 不手抄第二份预置);
 *   - 未配置(键缺失)时面板展示的是预置清单副本(生效列表), 首次编辑/清空才落树(打开页面不造脏)。
 *
 * 树形状(与磁盘 YAML 同构, 标量全为字符串 —— yaml.BaseLoader 语义):
 *   config.web.visual_markers.markers = [ { source("tag"|"category"), value, name,
 *     color("1".."6" 色号槽位), effect("background"), icon?(白名单 SVG symbol id) }, ... ]
 *   列表顺序即优先级(D12, 零 priority 字段; 靠前者优先)。合法性全由后端 validate_config
 *   聚合把关(保存 400 拦下), 前端不做平行校验(两份规则必漂移); 报错经 cfg.saveError 原样展开。
 *
 * 语义进配置、呈现偏好走浏览器本地存储(既有先例约束): 配置里只写语义字段(icon 可选), 面板呈现偏好
 * 一律不进配置树; 本编辑器也不需要任何持久化偏好(视图态在 state.js 的 vmk, 不落浏览器存储)。
 *
 * !装载序: 四份 index.html 清单里本文件紧跟 bt_backup_editor.js 之后、app.js 之前
 *   (app.js 末尾 app.mixin 注入, 启动时要读 window.AQB_*)。组件件 AQ_VISUAL_MARKERS_COMPONENT
 *   与 transfer_targets.js 同款纯模板件: 模板在 x-template, 数据与动作经 $root 回调根实例,
 *   组件里不写任何方法(重名会被合并盖掉且不报错, _scan_mixin_wiring 钉这种形态)。
 * !与 transfer_targets.js 同款顶层展开形态(无 IIFE 包裹): 顶层 const 全部 VMK_ 前缀
 *   (跨文件撞名守阵按名单对账, 无重名)。
 */

/* 展示标签表(仅人话标签; 取值域真值单点在后端 schema constants.visual_marker_*):
 * 源 tag|category -> 标签/分类; 效果枚举 v1 仅 background -> 底色(D9)。 */
const VMK_SOURCE_LABELS = { tag: "标签", category: "分类" };
const VMK_EFFECT_LABELS = { background: "底色" };

/* 默认色号槽位(后端 constants.visual_marker_color_slots 缺席时的兜底; 正常路径读 schema payload) */
const VMK_FALLBACK_SLOTS = ["1", "2", "3", "4", "5", "6"];

/* 槽位回落图标兜底(后端 constants.visual_marker_slot_icons 缺席时; 与 VMR_ENGINE.SLOT_ICONS
 * 和 schema.fields.VISUAL_MARKER_SLOT_ICONS 逐字相等, 守阵对账, D20) */
const VMK_FALLBACK_SLOT_ICONS = ["i-trash", "i-spark", "i-play", "i-shield", "i-hourglass", "i-check"];

/* 挂 window 供守阵探针(test_visual_markers_editor.py)与复用方读取。 */
window.AQB_VISUAL_MARKER_LABELS = VMK_SOURCE_LABELS;

window.AQB_VISUAL_MARKERS = {
  computed: {
    /* 生效的映射列表(读侧单点): 树上有 visual_markers.markers 数组就用它(含空数组 = 已清空),
     * 否则回落到 schema payload 的系统预置副本(缺省 = 预置, 与后端 loader 同口径)。 */
    vmList() {
      const web = this.cfgConfig().web;
      const vm = web && typeof web === "object" && !Array.isArray(web) ? web.visual_markers : null;
      if (vm && typeof vm === "object" && !Array.isArray(vm) && Array.isArray(vm.markers)) return vm.markers;
      return this.vmPresets();
    },
  },
  methods: {
    /* ---------------------------------------------------------- 值域(读 schema constants) */
    vmkConstants() {
      const c = this.cfg && this.cfg.schema && this.cfg.schema.constants;
      return c && typeof c === "object" ? c : {};
    },
    vmkSources() {
      const arr = this.vmkConstants().visual_marker_sources;
      return Array.isArray(arr) && arr.length ? arr : Object.keys(VMK_SOURCE_LABELS);
    },
    vmkEffects() {
      const arr = this.vmkConstants().visual_marker_effects;
      return Array.isArray(arr) && arr.length ? arr : Object.keys(VMK_EFFECT_LABELS);
    },
    vmkSlots() {
      const arr = this.vmkConstants().visual_marker_color_slots;
      return Array.isArray(arr) && arr.length ? arr : VMK_FALLBACK_SLOTS.slice();
    },
    /* 图标白名单 / 槽位回落图标同源读 schema constants(不在前端复制 67 个 symbol, D20) */
    vmkIcons() {
      const arr = this.vmkConstants().visual_marker_icons;
      return Array.isArray(arr) ? arr : [];
    },
    vmkSlotIcons() {
      const arr = this.vmkConstants().visual_marker_slot_icons;
      return Array.isArray(arr) && arr.length ? arr : VMK_FALLBACK_SLOT_ICONS.slice();
    },
    /* 系统预置副本(每次新拷贝, 调用方随便改不会污染常量); 真值单点 = 后端 constants.visual_marker_presets */
    vmPresets() {
      const arr = this.vmkConstants().visual_marker_presets;
      if (!Array.isArray(arr)) return [];
      return arr.map((p) => ({
        source: String((p && p.source) || "tag"),
        value: String((p && p.value) || ""),
        name: String((p && p.name) || ""),
        color: String((p && p.color) || "1"),
        effect: String((p && p.effect) || "background"),
        icon: String((p && p.icon) || ""),
      }));
    },

    /* ---------------------------------------------------------- 读写地基 */
    /* 写回单点: 整对象替换 config.web; 始终写完整 visual_markers 对象(空列表 = 清空语义, 不删键) */
    vmPersist(markers) {
      const web = Object.assign({}, this.cfgConfig().web || {});
      web.visual_markers = { markers: markers.map((m) => Object.assign({}, m)) };
      this.cfg.tree.config.web = web;
    },
    /* 新建条目模板(5 个必填语义字段齐全, 标量全字符串; icon 可选不预写, 留空按槽位自动回落) */
    vmTemplate() {
      return { source: "tag", value: "", name: "", color: "1", effect: "background" };
    },
    /* 树上是否已显式落过 visual_markers(含已清空的空列表) —— 「恢复预置」按钮可用性判据 */
    vmCustomized() {
      const web = this.cfgConfig().web;
      const vm = web && typeof web === "object" && !Array.isArray(web) ? web.visual_markers : null;
      return !!(vm && typeof vm === "object" && !Array.isArray(vm) && Array.isArray(vm.markers));
    },
    /* 首页「WebUI」卡读数段: 未配置 = 空串(不占读数); 清空 = 「视觉标识已清空」; 否则数量 */
    vmCardReadout() {
      const n = this.vmList.length;
      if (!n) return this.vmCustomized() ? "视觉标识已清空" : "";
      return n + " 个视觉标识";
    },
    vmSourceLabel(source) {
      return VMK_SOURCE_LABELS[source] || source || "";
    },
    vmEffectLabel(effect) {
      return VMK_EFFECT_LABELS[effect || "background"] || effect || "";
    },
    /* 色号归一(展示用): 非法/缺省回落槽位 1; 合法域校验在后端 validate_config */
    vmSlot(slot) {
      const s = String(slot === undefined || slot === null ? "" : slot);
      return this.vmkSlots().indexOf(s) >= 0 ? s : "1";
    },
    vmSlotLabel(slot) {
      return "色" + this.vmSlot(slot);
    },
    /* 条目图标 <use> href(D20): 白名单内用条目 icon, 留空/非法按色号槽位回落内置图标(与
     * VMR_ENGINE.icon 同口径: constants 缺席时白名单退化为 /^i-[a-z0-9-]+$/ 形态校验,
     * 不把任意串当 symbol, 也不把 6 槽全回落 #i-layers) */
    vmIconUse(m) {
      const allow = this.vmkIcons();
      const icon = String((m && m.icon) || "").trim();
      const ok = allow.length ? allow.indexOf(icon) >= 0 : /^i-[a-z0-9-]+$/.test(icon);
      if (icon && ok) return "#" + icon;
      const slots = this.vmkSlotIcons();
      const idx = Number(this.vmSlot(m && m.color)) - 1;
      return "#" + (slots[idx] || slots[0] || "i-layers");
    },
    vmName(m) {
      const n = String((m && m.name) || "").trim();
      const v = String((m && m.value) || "").trim();
      return n || v || "(未配置)";
    },

    /* ---------------------------------------------------------- 面板视图态 */
    /* 进 WebUI 分区复位(视图态不持久化; 与 trTgt 的 ttPanelEnter 同款) */
    vmkEnter() {
      this.vmk.edit = -1;
      this.vmk.drag = null;
      this.vmk.over = null;
    },
    vmToggleEditor(i) {
      this.vmk.edit = this.vmk.edit === i ? -1 : i;
    },
    vmAdd() {
      const markers = this.vmList.slice();
      markers.push(this.vmTemplate());
      this.vmPersist(markers);
      this.vmk.edit = markers.length - 1;  // 新条目直接展开编辑
    },
    vmRemove(i) {
      const markers = this.vmList.slice();
      const m = markers[i];
      if (!m) return;
      const name = this.vmName(m);
      markers.splice(i, 1);
      this.vmPersist(markers);
      if (this.vmk.edit === i) this.vmk.edit = -1;
      else if (this.vmk.edit > i) this.vmk.edit -= 1;
      this.toast("已移除标识", "ok", 3000, { detail: `「${name}」已移除, 保存后生效` });
    },
    /* 一键清空(计划 S1 验收项): 写显式空列表 = 清掉 6 项预置, 零视觉变化; 不删键(删键 = 回落预置) */
    vmClearAll() {
      this.vmPersist([]);
      this.vmk.edit = -1;
      this.vmk.drag = null;
      this.vmk.over = null;
      this.toast("已清空视觉标识", "ok", 3500, {
        detail: "映射列表已清空(主表不显示任何标识底色)；保存后生效, 可点「恢复预置」找回 6 项系统预置",
      });
    },
    /* 恢复预置 = 删 web.visual_markers 键 -> 回到缺省生成(预置真值单点在后端, 不手抄第二份) */
    vmResetPresets() {
      const web = Object.assign({}, this.cfgConfig().web || {});
      delete web.visual_markers;
      this.cfg.tree.config.web = web;
      this.vmk.edit = -1;
      this.vmk.drag = null;
      this.vmk.over = null;
      this.toast("已恢复系统预置", "ok", 3500, {
        detail: "恢复为 6 项预置映射(待删/特殊/在追/珍藏/暂缓/看过)；保存后生效",
      });
    },

    /* ---------------------------------------------------------- 条目编辑写回 */
    vmReplace(i, next) {
      const markers = this.vmList.slice();
      if (!markers[i]) return;
      markers[i] = Object.assign({}, next);
      this.vmPersist(markers);
    },
    vmPatch(i, patch) {
      const m = this.vmList[i];
      if (!m) return;
      this.vmReplace(i, Object.assign({}, m, patch));
    },
    vmSet(i, key, value) {
      this.vmPatch(i, { [key]: value });
    },

    /* ---------------------------------------------------------- 排序(列表序即优先级, D12) */
    /* ↑↓ 换位: 只换位置不改内容; 差量越界静默忽略 */
    vmMove(i, delta) {
      this.vmMoveTo(i, i + delta);
    },
    vmMoveTo(from, to) {
      const markers = this.vmList.slice();
      if (from < 0 || from >= markers.length) return;
      if (to < 0 || to >= markers.length) return;
      if (from === to) return;
      const moved = markers.splice(from, 1)[0];
      markers.splice(to, 0, moved);
      this.vmPersist(markers);
      /* 展开中的行跟着条目走(编辑态下标随条目迁移) */
      if (this.vmk.edit === from) this.vmk.edit = to;
      else if (this.vmk.edit > from && this.vmk.edit <= to) this.vmk.edit -= 1;
      else if (this.vmk.edit < from && this.vmk.edit >= to) this.vmk.edit += 1;
    },
    /* 拖拽排序: 落到某一行 = 插到该行之前(与 ctx_menu_custom.js 的 cmDropAt 同口径);
     * 落在列表尾空白 = 追加到末尾。effectAllowed/setData 为 Firefox 起拖所必需。 */
    vmDragStart(i, ev) {
      this.vmk.drag = i;
      this.vmk.over = null;
      if (ev && ev.dataTransfer) {
        ev.dataTransfer.effectAllowed = "move";
        try {
          ev.dataTransfer.setData("text/plain", String(i));
        } catch (e) { /* 只读态拒写不影响拖拽本身(源在视图态里) */ }
      }
    },
    vmDragOver(i) {
      if (this.vmk.drag === null || this.vmk.drag === undefined) return;
      this.vmk.over = i;
    },
    vmDropAt(i) {
      const from = this.vmk.drag;
      this.vmk.drag = null;
      this.vmk.over = null;
      if (from === null || from === undefined || from === i) return;
      const to = from < i ? i - 1 : i;  // 先移除源再按目标行当下标插入
      this.vmMoveTo(from, to);
    },
    vmDropTail() {
      const from = this.vmk.drag;
      this.vmk.drag = null;
      this.vmk.over = null;
      if (from === null || from === undefined) return;
      this.vmMoveTo(from, this.vmList.length - 1);
    },
    vmDragEnd() {
      this.vmk.drag = null;
      this.vmk.over = null;
    },
  },
};

/* 组件壳(transfer_targets.js 同款纯模板件): 模板在 tpl/visual-markers.html 的 x-template,
 * 数据与动作经 $root 回调根实例 —— 这里不定义任何方法/数据。inject/provide 透传不可省:
 * 全局 mixin 给每个组件都挂 provide(){ce:this}, 不透传则卡内注入到的 ce 是本组件实例。 */
window.AQ_VISUAL_MARKERS_COMPONENT = {
  name: "aq-visual-markers",
  inject: ["ce"],
  provide() {
    return { ce: this.ce };
  },
  template: "#tpl-aq-visual-markers",
};