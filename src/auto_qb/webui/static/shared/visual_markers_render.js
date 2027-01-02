/* visual_markers_render.js — WEBUI 视觉标识渲染引擎(计划 26-12-16-0230 S2, 步骤 id: render-engine)
 *
 * 职责(主表先行: 组行 + 种子行; S6 才做次级面):
 *   1. 判定纯函数(单点, 零 DOM/零 Vue 依赖, 顶部 VMR_ENGINE):
 *        行:   行 tags ∩ 映射 tag 值 ∪ 分类命中 -> 有序标识集(映射列表序 = 优先级序, 列表序最高者 = 主标识)
 *        组行: 成员标识集聚合(逐条映射统计命中成员数: 全员命中 = 满强度 / 部分命中 = 弱化呈现)
 *      行底色与标签/分类 chip 的流光高亮都只消费这里的判定结果, 模板/CSS 不另算命中。
 *   2. 行底色表达式单点(VMR_ENGINE.fill): color-mix(in srgb, var(--vmk-slot-N) 权重, var(--bg)) ——
 *      色源 = 皮肤主题令牌(--vmk-slot-1..6 / 权重 --vmk-tint-w / --vmk-tint-w-part, 逐主题适配),
 *      本文件零色值; 层序/状态让位/斑马让位全在 shared/visual_markers.css。
 *   3. 呈现偏好(可选档, D5=C 保守默认): 多标识默认只染主标识(单色档); 分段色带为可选档
 *      (命中 ≥2 时并排分段, 绝对 px 分段 → 行板与吸左首格同几何)。偏好只进 localStorage
 *      ["autoqb.ui.vmkRender"], 默认 single; 不进配置、不进服务端。范式同 colstyle.js/rowlang.js。
 *   4. 读侧缓存: 登录后/本机免鉴权入页/设置页保存后拉 GET /api/config + /api/config/schema(预置真值
 *      与图标白名单在后端 constants) -> 编译进 state.vmkMap(整份替换); 渲染只读 state.vmkMap, 不另拉。
 *      缺键/缺 visual_markers/缺 markers 数组 = 系统预置 6 项; 显式 markers: [] = 清空(零视觉变化)。
 *      D20: 编译条目带 icon(白名单 symbol id), 未配/非法按色号槽位回落 SLOT_ICONS(逐槽互异)。
 *
 * 记忆化(沿 decorate.js WeakMap + 输入指纹范式): 主表轮询/选中/hover 都会重渲染行, 判定结果按
 * 行对象(组行 = 组对象)进 WeakMap, 指纹 = 映射 sig + 行输入(tags 值/category 值, 组行再加成员数
 * 与逐成员输入); 映射换了(sig 变)或行输入变了才重算。
 *
 * 装载序: 本文件须排在 state.js / app.js 之前(清单里与 visual_markers.js 同行并排);
 * app.js 末尾 app.mixin(window.AQB_VMK_RENDER) 注入。
 */
"use strict";

/* ------------------------------------------------------------------ 判定纯函数单点(node 电池直跑) */
const VMR_ENGINE = {
  /* 分段色带档: 每段固定 px 宽(绝对几何, 行板与吸左首格同一表达式时颜色在 x 轴逐像素对齐,
   * 不用 % 停靠点 —— % 随元素宽各自缩放, 首格会被压缩成另一条色带)。 */
  BAND_PX: 96,

  /* 槽位回落图标(D20): 与后端 schema.fields.VISUAL_MARKER_SLOT_ICONS 同源(守阵钉逐字相等),
   * 索引 = 色号槽位 1..6 - 1; 仅作 constants 缺席时的兜底, 正常路径读 schema payload。 */
  SLOT_ICONS: ["i-trash", "i-spark", "i-play", "i-shield", "i-hourglass", "i-check"],

  /* 颜色槽位归一: 只认 "1".."6"(与后端 schema constants.visual_marker_color_slots 同域),
   * 其余回落 "1"。后端已校验, 这里只对脏数据兜底, 不做第二份校验规则。 */
  slot(v) {
    const s = String(v == null ? "" : v).trim();
    return /^[1-6]$/.test(s) ? s : "1";
  },

  /* 条目图标归一(D20): 白名单真值 = 后端 constants.visual_marker_icons(不在此复制 67 个 symbol);
   * 非法/留空按 color 槽位回落 constants.visual_marker_slot_icons(兜底 SLOT_ICONS), 逐槽互异。 */
  icon(raw, slot, constants) {
    const c = constants && typeof constants === "object" ? constants : {};
    const allow = Array.isArray(c.visual_marker_icons) ? c.visual_marker_icons : null;
    const slots = Array.isArray(c.visual_marker_slot_icons) ? c.visual_marker_slot_icons : this.SLOT_ICONS;
    const s = String(raw && raw.icon != null ? raw.icon : "").trim();
    const ok = allow ? allow.indexOf(s) >= 0 : /^i-[a-z0-9-]+$/.test(s);
    if (ok) return s;
    return slots[Number(slot) - 1] || slots[0] || "i-layers";
  },

  /* 映射数组 -> 编译结果 { sig, items }。条目形状 = 后端 web.visual_markers.markers[]:
   * { source, value, name, color, effect, icon? }。只取渲染所需字段: source 只认 tag|category(其它永不命中),
   * value 去首尾空白(与后端判重归一 / 编辑器 trim 同口径), 空 value 永不命中直接丢弃;
   * name 缺省回落 value(与编辑器同口径); icon 走白名单+槽位回落(D20);
   * 列表序 = 优先级序(原样保留)。sig = 整份映射指纹(含顺序与图标)。
   * 第二参 opt 可传后端 schema constants(visual_marker_icons / visual_marker_slot_icons)。 */
  compile(list, opt) {
    const items = [];
    const arr = Array.isArray(list) ? list : [];
    for (let i = 0; i < arr.length; i++) {
      const raw = arr[i];
      if (!raw || typeof raw !== "object" || Array.isArray(raw)) continue;
      const source = String(raw.source == null ? "" : raw.source).trim();
      if (source !== "tag" && source !== "category") continue;
      const value = String(raw.value == null ? "" : raw.value).trim();
      if (!value) continue;
      const name = String(raw.name == null ? "" : raw.name).trim() || value;
      const slot = this.slot(raw.color);
      items.push({
        source: source, value: value, name: name, slot: slot,
        icon: this.icon(raw, slot, opt),
      });
    }
    return { sig: JSON.stringify(items), items: items };
  },

  /* 单条映射对单个种子行是否命中(tags 取交集 / category 取相等)。 */
  hit(it, row) {
    if (!it || !row || typeof row !== "object") return false;
    if (it.source === "tag") return Array.isArray(row.tags) && row.tags.indexOf(it.value) !== -1;
    return typeof row.category === "string" && row.category === it.value;
  },

  /* 种子行命中集合(有序, 按映射列表序): [{ idx, name, slot, partial:false }]。 */
  matchRow(compiled, row) {
    const items = compiled && Array.isArray(compiled.items) ? compiled.items : [];
    if (!items.length || !row || typeof row !== "object") return [];
    const hits = [];
    for (let i = 0; i < items.length; i++) {
      if (this.hit(items[i], row)) {
        hits.push({ idx: i, name: items[i].name, slot: items[i].slot, partial: false });
      }
    }
    return hits;
  },

  /* 聚合成员提取(S6): 组行/集行 = members 数组; 剧行优先 fullMembers(由 decoratedShows 按
   * 过滤前全集算好的成员对象, 搜索/筛选裁剪可见集不影响满/部分命中与 tip), 未附带时回落
   * seasons[*].episodes[*].members 展平(按 hash 去重); 普通成员/独立种子行 = null(走
   * matchRow 单行语义)。返回数组成立即走 matchGroup —— 次级面与主表共用同一判定, 不复制逻辑。 */
  membersOf(x) {
    if (!x || typeof x !== "object") return null;
    if (Array.isArray(x.members)) return x.members;
    if (Array.isArray(x.fullMembers)) return x.fullMembers;
    if (Array.isArray(x.seasons)) {
      const ms = [];
      const seen = Object.create(null);
      for (let i = 0; i < x.seasons.length; i++) {
        const sn = x.seasons[i] || {};
        const eps = Array.isArray(sn.episodes) ? sn.episodes : [];
        for (let j = 0; j < eps.length; j++) {
          const ep = eps[j] || {};
          const list = Array.isArray(ep.members) ? ep.members : [];
          for (let k = 0; k < list.length; k++) {
            const m = list[k];
            if (!m || typeof m !== "object") continue;
            const h = typeof m.hash === "string" ? m.hash : "";
            if (h) {
              if (seen[h]) continue;
              seen[h] = true;
            }
            ms.push(m);
          }
        }
      }
      return ms;
    }
    return null;
  },

  /* 组行/剧行命中集合 = 成员标识集聚合: 逐条映射(保持映射列表序)统计命中成员数 n ——
   *   n === 成员数(且 > 0) -> partial:false(全命中, 满强度)
   *   0 < n < 成员数      -> partial:true (部分命中, 弱化呈现)
   * 成员为空返回 []。单成员组等价于行语义(全命中)。 */
  matchGroup(compiled, members) {
    const items = compiled && Array.isArray(compiled.items) ? compiled.items : [];
    const ms = Array.isArray(members) ? members : [];
    if (!items.length || !ms.length) return [];
    const hits = [];
    for (let i = 0; i < items.length; i++) {
      let n = 0;
      for (let j = 0; j < ms.length; j++) {
        if (this.hit(items[i], ms[j])) n++;
      }
      if (n > 0) {
        hits.push({ idx: i, name: items[i].name, slot: items[i].slot, partial: n < ms.length });
      }
    }
    return hits;
  },

  /* 主标识 = 命中列表首项(映射列表序最高者); 行底色取色者(默认单色档)。 */
  primary(hits) {
    return hits && hits.length ? hits[0] : null;
  },

  /* 单枚标识的底色表达式: color-mix(in srgb, 色号槽位, 基准色 --bg) —— 与选中色同管线, 逐主题自动适配。
   * partial → 权重走 --vmk-tint-w-part(弱化); 权重/色源令牌都在各皮肤主题声明, 这里不写死色值。 */
  mixExpr(slot, partial) {
    const w = partial ? "var(--vmk-tint-w-part)" : "var(--vmk-tint-w)";
    return "color-mix(in srgb, var(--vmk-slot-" + this.slot(slot) + ") " + w + ", var(--bg))";
  },

  /* 行底色填充表达式(--vmk-fill 的值; 无命中 = 空串, 调用方据此不落属性):
   *   single(默认保守档): 只染主标识;
   *   band(可选档): 命中 ≥2 时并排分段色带(每段 BAND_PX 宽, 末段敞口到行尾); 单命中同 single。 */
  fill(hits, mode) {
    if (!hits || !hits.length) return "";
    if (mode !== "band" || hits.length < 2) {
      return this.mixExpr(hits[0].slot, !!hits[0].partial);
    }
    const w = this.BAND_PX;
    const stops = [];
    for (let i = 0; i < hits.length; i++) {
      const c = this.mixExpr(hits[i].slot, !!hits[i].partial);
      const a = i * w;
      stops.push(i === hits.length - 1 ? c + " " + a + "px" : c + " " + a + "px " + (a + w) + "px");
    }
    return "linear-gradient(90deg, " + stops.join(", ") + ")";
  },

  /* 行类名: 无命中 = 空串(零视觉/零行为变化); partial 只看主标识(单色档染色者; 色带档各段权重已在 fill 里)。 */
  classOf(hits) {
    if (!hits || !hits.length) return "";
    return hits[0].partial ? "vmk-on vmk-part" : "vmk-on";
  },

  /* 单枚 chip 的标识槽位(source + value 精确匹配编译映射, 列表序最高者优先); 未命中 null。
   * 只做 chip 自身值判定, 不依赖所在行 —— 聚合行只给实际出现且命中的 chip 流光, 不补造标签。 */
  chipSlot(compiled, source, value) {
    const items = compiled && Array.isArray(compiled.items) ? compiled.items : [];
    const s = String(source == null ? "" : source).trim();
    // value 与 hit() 同口径: 原值精确比较, 不 trim(否则 chip 流光与行命中判定会分叉)
    const v = value == null ? "" : String(value);
    if (!v || (s !== "tag" && s !== "category")) return null;
    for (let i = 0; i < items.length; i++) {
      if (items[i].source === s && items[i].value === v) return items[i].slot;
    }
    return null;
  },
};

/* ------------------------------------------------------------------ 呈现偏好(localStorage 单键 + html 属性) */
/* 键登记在 shared/ui_prefs.js PREF_KEYS(autoqb.ui.vmkRender); 默认 single(保守档); 非法值回落 single。 */
const VMR_PREF = (function () {
  const KEY = "autoqb.ui.vmkRender";
  const MODES = ["single", "band"];
  function norm(m) {
    return MODES.indexOf(m) >= 0 ? m : "single";
  }
  function read() {
    try {
      return norm(localStorage.getItem(KEY));
    } catch (e) {
      return "single";
    }
  }
  function sync(m) {
    const v = norm(m);
    try {
      document.documentElement.setAttribute("data-vmk-render", v);
    } catch (e) { /* 无 DOM 环境(单测)忽略 */ }
    return v;
  }
  sync(read());
  return {
    KEY: KEY,
    MODES: MODES,
    get: read,
    /* 写偏好 + 同步 html[data-vmk-render]; localStorage 不可用时本次会话仍生效 */
    set(m) {
      const v = norm(m);
      try {
        localStorage.setItem(KEY, v);
      } catch (e) { /* 隐私模式等: 会话内生效 */ }
      return sync(v);
    },
  };
})();

/* ------------------------------------------------------------------ 记忆化(WeakMap + 输入指纹) */
const VMR_ROW_MEMO = new WeakMap();
const VMR_GROUP_MEMO = new WeakMap();

/* 种子行指纹: 映射 sig + category 值 + tags 值序列(值序列而非引用: 轮询常量级替换数组时
 * 内容不变即命中缓存, 内容变了必失效)。 */
function vmrRowKey(row, sig) {
  const tags = Array.isArray(row.tags) ? row.tags.join("\u0003") : "";
  const cat = typeof row.category === "string" ? row.category : "";
  return sig + "\u0001" + cat + "\u0002" + tags;
}

/* 聚合行指纹(组行/集行/剧行): 映射 sig + 成员数 + 逐成员 category/tags 值(成员换序/换人/
 * 剧集增删都失效)。 */
function vmrGroupKey(ms, sig) {
  const list = Array.isArray(ms) ? ms : [];
  const parts = [sig, String(list.length)];
  for (let i = 0; i < list.length; i++) {
    const m = list[i] || {};
    parts.push(typeof m.category === "string" ? m.category : "");
    parts.push(Array.isArray(m.tags) ? m.tags.join("\u0003") : "");
  }
  return parts.join("\u0001");
}

/* ------------------------------------------------------------------ Vue mixin(渲染接线: 行绑定两件套 + chip 流光) */
window.AQB_VMK_RENDER = {
  methods: {
    /* 读侧缓存重载: GET /api/config + /api/config/schema -> 编译 -> this.vmkMap 整份替换。
     * 刷新点与 transferTargetsReload 同款(登录成功后 / 本机免鉴权入页 / 设置页保存成功)。
     * 失败保持上次缓存(首次失败 = 空映射 = 零视觉变化), 不打断主表。 */
    async vmkMapReload() {
      try {
        const res = await Promise.all([this.api("/api/config"), this.api("/api/config/schema")]);
        const conf = res[0];
        const sch = res[1];
        const constants = sch && sch.constants && typeof sch.constants === "object" ? sch.constants : {};
        const presets = Array.isArray(constants.visual_marker_presets) ? constants.visual_marker_presets : [];
        const config = conf && conf.tree && conf.tree.config ? conf.tree.config : {};
        const web = config.web && typeof config.web === "object" && !Array.isArray(config.web) ? config.web : {};
        const vm = web.visual_markers && typeof web.visual_markers === "object" && !Array.isArray(web.visual_markers)
          ? web.visual_markers
          : null;
        /* 语义与编辑器 vmList/loader 同款: 显式 markers 数组(含空数组 = 清空)优先; 缺键回落系统预置 */
        const raw = vm && Array.isArray(vm.markers) ? vm.markers : presets;
        this.vmkMap = VMR_ENGINE.compile(raw, constants);
      } catch (e) {
        /* 保持上次缓存 */
      }
    },
    /* 当前编译映射(防御: 未加载/形状不对按空映射处理 -> 零视觉变化) */
    vmkCompiled() {
      const m = this.vmkMap;
      return m && Array.isArray(m.items) ? m : { sig: "", items: [] };
    },
    /* 行命中(全部行面统一入口): 组行/集行(members) 或剧行(seasons 展平成员) -> 成员聚合;
     * 其余(成员行/种子行)按单行判定。返回按行对象缓存的命中数组(同一输入同一数组实例, 调用方只读不改)。 */
    vmkHits(x) {
      if (!x || typeof x !== "object") return [];
      const comp = this.vmkCompiled();
      if (!comp.items.length) return [];
      const ms = VMR_ENGINE.membersOf(x);
      const isGroup = ms !== null;
      const memo = isGroup ? VMR_GROUP_MEMO : VMR_ROW_MEMO;
      const key = isGroup ? vmrGroupKey(ms, comp.sig) : vmrRowKey(x, comp.sig);
      const prev = memo.get(x);
      if (prev && prev.key === key) return prev.hits;
      const hits = isGroup ? VMR_ENGINE.matchGroup(comp, ms) : VMR_ENGINE.matchRow(comp, x);
      memo.set(x, { key: key, hits: hits });
      return hits;
    },
    /* 行模板绑定两件套: 类名 / 底色自定义属性(--vmk-fill, 无命中 = null 不落 style) */
    vmkCls(x) {
      return VMR_ENGINE.classOf(this.vmkHits(x));
    },
    vmkStyle(x) {
      const hits = this.vmkHits(x);
      if (!hits.length) return null;
      return { "--vmk-fill": VMR_ENGINE.fill(hits, this.vmkRenderMode()) };
    },
    /* 单枚标识的色样填充表达式(D18): 与 vmkStyle 同管线(单命中满强度 color-mix), 逐主题现读;
     * 菜单色样自己消费 --vmk-fill, 与打标后的行底色同源同值。 */
    vmkFillExpr(slot) {
      return VMR_ENGINE.mixExpr(slot, false);
    },
    /* chip 模板绑定: 命中映射的标签/分类 chip 加流光类(vmk-mark vmk-slot-N), 未命中 = 空串。
     * 排除态(.hr-excl)由模板结合 hrExclClass 判让位, 不在此读行对象。 */
    vmkChipCls(source, value) {
      const slot = VMR_ENGINE.chipSlot(this.vmkCompiled(), source, value);
      return slot ? "vmk-mark vmk-slot-" + slot : "";
    },
    /* 多标识呈现偏好(single|band): 读方给模板/样式用, 写方落 localStorage + html 属性 */
    vmkRenderMode() {
      return this.vmkRender === "band" ? "band" : "single";
    },
    vmkSetRenderMode(mode) {
      const m = mode === "band" ? "band" : "single";
      this.vmkRender = m;
      if (window.AQB_VMK_RENDER_PREF && window.AQB_VMK_RENDER_PREF.set) window.AQB_VMK_RENDER_PREF.set(m);
      return m;
    },
  },
};

window.AQB_VMK_ENGINE = VMR_ENGINE;
window.AQB_VMK_RENDER_PREF = VMR_PREF;