/* auto-qb WEB UI · 结构化弹窗骨架行为层(计划 26-12-13-1656 §3.1/§3.3/§3.4, S1b)
 *
 * 骨架与通用框共用单例 modal: _dlgOpen 只交一份「意图 = 视图模型(纯数据) + 动作(回调)」给
 * _openModal({kind:'structured', dlg: view, dlgActs: acts}); 模板 dialog-structured.html 按
 * modal.dlg 渲染, 页脚动作经 dlg* 方法回调调用方。签名纯加法, 既有 17 处 _openModal 调用点零变化。
 *
 * !三条硬约束(§3.1):
 *   1. 框内动作(选项/锁/补全/chips/校验)不改 resolveModal —— 只 mutate modal.dlg 再按需
 *      recompute; resolveModal 第一步就关框(删除框 R4 教训)。只有页脚三个出口才结算 Promise。
 *   2. 文案单点: 句子来自 spec / §3.7 的常量对象, 方法内不拼业务句; 本文件只留结构性 UI 词
 *      (复制 / 取消 / 确定 / 收起) 的统一词表 STRUCT_DLG_WORD。
 *   3. 主对象与元信息的取数复用 selection.js 的 selSizeSummaryOf / _partialGroupsOf 与
 *      delete_flow.js 的 _deleteMembers(同一组件上的其它 mixin), 不另写求和/计数算法 ——
 *      对照测试钉住与 _deleteView 在同一批目标上 hero/meta 逐字段相同。
 *
 * dlgActs 契约(调用方提供, 不进视图模型):
 *   onOk(result)      确认出口; result = true | "extra" | {fieldKey: value}
 *   onCancel()        取消/遮罩/Esc
 *   onExtra()         第三钮
 *   onLeft(dlg)       框内左钮(回到原处 / 先关闭工具 / 重新设定位置)—— 调用方决定关框或重开
 *   recompute(dlg)    框内状态变更后重算派生字段(如导入零段禁用、跳检六态); 可选
 *   onExpand(dlg)     补全/撤销补全(部分组移动); 可选, 缺省只翻 dlg.expand.on
 *   onLock(value)     锁状态变更; 可选
 *   onCopy(text)      复制主对象; 可选
 * 键名全包唯一(dlg* / _dlg* 前缀, _scan_mixin_wiring 重名守阵); 下划线前缀方法模板不引用
 * (Vue 模板编译器不解析), 只由本文件与调用方经 this 互调。
 *
 * !装载序: 排在 app.js 之前(四皮肤 tpl-manifest 已登记), 与 ui_receipt.js 同批; app.js 末尾
 *   app.mixin(window.AQB_DLG) 注入同一个组件实例。
 */
const STRUCT_DLG_WORD = {
  COPY: "复制",
  CANCEL: "取消",
  OK: "确定",
  COLLAPSE: "收起",
};

/* 锁钮文案单点(G6, 词表照 delete_flow.js DEL_TXT.lockOn/lockOff/lockToast): 模板只经
 * computed dlgLockTitle 取 tip(不直读模块常量); 切换反馈走现有 toast 通道, 文案同删除框。 */
const STRUCT_DLG_LOCK_TXT = {
  on: "锁定为默认：当前为勾选 · 点击锁定",
  off: "已锁定默认：勾选 · 点击解除",
  toastOn: (label) => `已锁定默认：${label}`,
  toastOff: "已解除锁定，恢复内置默认",
  toastDetail: "锁定值只保存在本机浏览器偏好，不影响其它用户；闸门命中时仍以闸门为准",
};

/* 即时校验规则单点(口径照 §08 模板 RULES; 错误文案是文案常量, 规则函数不含业务流程句)。
 * 字段的 rule 只是指向本表的键名; 函数签名 (值, 字段对象, 全部字段值) -> 错误文案 / 空串。 */
const STRUCT_DLG_RULES = {
  /* S4-B(P1/P2): 非空之外还承载命名冲突 —— 名集合经字段对象传入(f.names), f.suffix 把用户输入
   * 归一到名集合坐标(规则集 _rules 后缀), f.entity 是实体名。整条口径留在本表, 不另造规则表,
   * 错误文案去掉「cfg 树同名键」术语并保留「操作已中止，配置未改动」。 */
  nonempty(v, f) {
    if (!v) return "不能为空";
    if (f && f.names && f.names.length) {
      const key = f.suffix && !v.endsWith(f.suffix) ? v + f.suffix : v;
      if (f.names.indexOf(key) >= 0) {
        return (f.entity || "名称") + "「" + v + "」已存在；操作已中止，配置未改动。";
      }
    }
    return "";
  },
  nonneg(v, f) {
    return v === "" || /^\d+(\.\d+)?$/.test(v) ? "" : "需为非负数字" + (f.unit ? "(" + f.unit + ")" : "");
  },
  hours(v) {
    return v === "" || v === "-2" || /^\d+(\.\d+)?$/.test(v) ? "" : "需为非负小时数或 -2";
  },
  global(v) {
    return v === "" || v === "-2" || /^\d+(\.\d+)?$/.test(v) ? "" : "需为非负数字或 -2";
  },
  urls(v) {
    const lines = String(v).split(/[\s,]+/).filter(Boolean);
    for (let i = 0; i < lines.length; i++) {
      if (lines[i].indexOf("://") < 0) return "第 " + (i + 1) + " 条不像 tracker 地址(缺少协议头)";
    }
    return "";
  },
};

window.AQB_DLG = {
  methods: {
    /* ---------------- 公开 API(供调用方 / S1c 消费) ---------------- */
    /* 意图 -> Promise<结果>(true / false / "extra" / {字段值})。签名纯加法。 */
    _dlgOpen(spec) {
      const s = spec || {};
      const view = this._dlgView(s);
      return this._openModal({ kind: "structured", dlg: view, dlgActs: s.dlgActs || {} });
    },

    /* 纯视图模型构造器(§3.3): 入参是纯数据, 输出固定形状; 回调不进视图模型。
     * keys/hashes 在场时 hero/meta 走 _dlgHeroMeta(与 _deleteView 同源); 否则照抄 spec.hero/meta。 */
    _dlgView(spec) {
      const s = spec || {};
      const sok = s.ok || {};
      const v = {
        cls: s.cls || "confirm",
        tone: s.tone || "neutral",
        wide: !!s.wide,
        title: s.title || "",
        hero: null,
        meta: [],
        chips: {
          sites: [], paths: [], pathLabels: [], more: "", moreTip: "", collapseLabel: STRUCT_DLG_WORD.COLLAPSE,
          open: false, _allSites: [], _allPaths: [],
        },
        lead: s.lead || "",
        busy: s.busy || "",
        blocks: s.blocks || [],
        fields: (s.fields || []).map((f) => ({
          key: f.key,
          label: f.label || "",
          unit: f.unit || "",
          value: f.value == null ? "" : f.value,
          placeholder: f.placeholder || "",
          help: f.help || "",
          multiline: !!f.multiline,
          rule: f.rule || "",
          /* S4-B: 命名冲突规则的入参走字段对象(纯数据, 不把函数塞进视图模型)。仅在调用方
           * 提供时透传, 既有字段的逐字段断言零变化。 */
          ...(f.names != null ? { names: f.names.slice() } : {}),
          ...(f.suffix ? { suffix: f.suffix } : {}),
          ...(f.entity ? { entity: f.entity } : {}),
        })),
        errors: {},
        opts: (s.opts || []).map((o) => ({
          key: o.key,
          label: o.label || "",
          note: o.note || "",
          checked: !!o.checked,
          danger: !!o.danger,
          gated: !!o.gated,
          tip: o.tip || "",
        })),
        lock: s.lock || null,
        expand: s.expand || null,
        left: s.left || null,
        ok: { text: sok.text || STRUCT_DLG_WORD.OK, disabled: !!sok.disabled, tip: sok.tip || "" },
        cancel: "cancel" in s ? s.cancel : STRUCT_DLG_WORD.CANCEL,
        /* 焦点落到取消钮的显式开关(§07/§08 三选一框): 默认 false, 既有调用点零影响。
         * tone:danger / 确认钮禁用仍自动落取消钮(ui_feedback 焦点单点), 本字段只给「非 danger
         * 但也要焦点落取消钮」的框用(如 T1 刷新守卫 tone:warn 三选一 —— 确认钮须主色
         * 「保存并刷新」, 危险钮是 extra「放弃改动并刷新」, 不能靠 tone:danger 实现)。 */
        focusCancel: !!s.focusCancel,
        extra: s.extra || null,
        copyLabel: s.copyLabel || STRUCT_DLG_WORD.COPY,
        _okBase: null,
        _spec: s,
      };
      v._okBase = { ...v.ok };
      if (s.keys != null || s.hashes != null) {
        const hm = this._dlgHeroMeta(s.keys || [], s.hashes || []);
        v.hero = { ...hm.hero };
        v.meta = hm.meta.slice();
      } else {
        if (s.hero) {
          v.hero = { ...s.hero, text: String(s.hero.text == null ? "" : s.hero.text) };
          if (v.hero.kind === "name") {
            v.hero.segs = s.hero.segs ? s.hero.segs.slice() : this._dlgSegs(v.hero.text);
          }
        }
        if (s.meta) v.meta = s.meta.slice();
      }
      const cs = s.chips || {};
      v.chips._allSites = (cs.sites || []).slice();
      v.chips._allPaths = (cs.paths || []).slice();
      v.chips.moreTip = cs.moreTip || "";
      if (cs.collapseLabel) v.chips.collapseLabel = cs.collapseLabel;
      this._dlgChipsApply(v.chips);
      return v;
    },

    /* ---------------- hero / meta 取数(与删除框同源, 不新写算法) ----------------
     * 与 delete_flow::_deleteView 的 hero/meta 段逐字段同构 —— 单目标名字(组/种子/部分组),
     * 多目标计数 + 构成; 大小走 selSizeSummaryOf, fmtSize 仍是同一个格式化单点。
     * 本函数只产 hero/meta, 不产 strip/blocks(那些是删除框自己的业务)。 */
    _dlgHeroMeta(keys, hashes) {
      const ks = keys || [];
      const hs = hashes || [];
      const members = this._deleteMembers(ks, hs);
      const sizeSum = this.selSizeSummaryOf(members);
      const partials = this._partialGroupsOf(ks, hs) || [];
      const onlyKey = ks.length === 1 && !hs.length;
      const onlyHash = !ks.length && hs.length === 1;
      let singlePartial = false;
      if (!ks.length && partials.length === 1 && partials[0].total > 1 && hs.length) {
        const g = this._findGroup(partials[0].key);
        const memberHashes = new Set(((g && g.members) || []).map((m) => m && m.hash).filter(Boolean));
        singlePartial = hs.every((h) => memberHashes.has(h));
      }
      let hero, meta;
      if (onlyKey || onlyHash || singlePartial) {
        let name;
        if (onlyKey) {
          const g = this._findGroup(ks[0]);
          name = (g && g.name) || (members[0] && (members[0].name || String(members[0].hash).slice(0, 12))) || ks[0];
        } else if (singlePartial) {
          name = partials[0].name;
        } else {
          name = (members[0] && (members[0].name || String(members[0].hash).slice(0, 12))) || String(hs[0] || "").slice(0, 12);
        }
        hero = { kind: "name", text: String(name) };
        if (partials.length || onlyKey) {
          meta = [`${members.length} 个种子`, this.fmtSize(sizeSum.total)];
          if (sizeSum.occupy < sizeSum.total) meta.push(`实际占用 ${this.fmtSize(sizeSum.occupy)}`);
        } else {
          meta = ["1 个种子", this.fmtSize(sizeSum.total)];
        }
      } else {
        hero = { kind: "count", text: `${members.length} 个种子` };
        const covered = new Set();
        let groupCount = 0;
        for (const k of ks) {
          const g = this._findGroup(k);
          if (!g) continue;
          if (!g.virtual) groupCount++;
          for (const m of g.members || []) if (m && m.hash) covered.add(m.hash);
        }
        for (const p of partials) {
          groupCount++;
          const g = this._findGroup(p.key);
          if (g) for (const m of g.members || []) if (m && m.hash) covered.add(m.hash);
        }
        const ungrouped = hs.filter((h) => !covered.has(h)).length;
        meta = [];
        const groupWord = (window.AQB_WORDING && window.AQB_WORDING.BIZ_NOUNS
          && window.AQB_WORDING.BIZ_NOUNS.SEED_GROUP) || "辅种";
        if (groupCount) meta.push(`${groupCount} 个${groupWord}`);
        if (ungrouped) meta.push(`${ungrouped} 个未归组种子`);
        meta.push(this.fmtSize(sizeSum.total));
        if (sizeSum.occupy < sizeSum.total) meta.push(`实际占用 ${this.fmtSize(sizeSum.occupy)}`);
      }
      return { hero, meta };
    },

    /* 主对象长名分段(真实 <wbr> 断行, 与 _delWbr 同分隔符; 禁 v-html)。 */
    _dlgSegs(s) {
      const str = String(s == null ? "" : s);
      const parts = [];
      let cur = "";
      for (const ch of str) {
        cur += ch;
        if (".-_][".indexOf(ch) >= 0) { parts.push(cur); cur = ""; }
      }
      if (cur) parts.push(cur);
      return parts.length ? parts : [""];
    },

    /* 长串中段截断(同 §08 模板 mid / delete_flow.js _delMid): 路径胶囊显示用, title 仍留全路径。 */
    _dlgMid(s, head, tail) {
      const str = String(s == null ? "" : s);
      if (str.length <= head + tail + 1) return str;
      return str.slice(0, head) + "…" + str.slice(-tail);
    },

    /* chips 截断重算: 站点 3 / 路径 2(照删除框); 展开态用全量, more 是隐藏计数。
     * pathLabels 与 paths 同下标(G8): 渲染显示 mid(path,10,20), 保留全路径供 title。 */
    _dlgChipsApply(c) {
      const sites = c._allSites || [];
      const paths = c._allPaths || [];
      const sN = c.open ? sites.length : Math.min(3, sites.length);
      const pN = c.open ? paths.length : Math.min(2, paths.length);
      c.sites = sites.slice(0, sN);
      c.paths = paths.slice(0, pN);
      c.pathLabels = c.paths.map((p) => this._dlgMid(p, 10, 20));
      const hidden = (sites.length - sN) + (paths.length - pN);
      c.more = c.open ? (sites.length + paths.length > 0 ? c.collapseLabel : "") : (hidden > 0 ? "+" + hidden : "");
      c.collapse = !!c.open;
    },

    /* 偏好读写(autoqb.ui.transferKeepSource 已在 ui_prefs.js::PREF_KEYS 登记):
     * null = 未锁定(走内置默认); true/false = 用户勾选态。隐私模式吞异常, 锁不住也不打断。 */
    _dlgPrefRead(key) {
      let v = null;
      try { v = window.localStorage.getItem(key); } catch (e) { v = null; }
      if (v === "on" || v === "true") return true;
      if (v === "off" || v === "false") return false;
      return null;
    },
    _dlgPrefWrite(key, v) {
      try {
        if (v === null || v === undefined) window.localStorage.removeItem(key);
        else window.localStorage.setItem(key, v ? "on" : "off");
      } catch (e) { /* 隐私模式: 锁不住也不打断 */ }
    },

    /* ---------------- 模板帧内动作(不直接 resolveModal) ---------------- */
    /* 取消钮 / 遮罩 / Esc 的出口: 先结算, 再回调(回调里若重开新框, 不会被本框误结算)。 */
    dlgCancel() {
      const acts = (this.modal && this.modal.dlgActs) || {};
      this.resolveModal(false);
      if (typeof acts.onCancel === "function") acts.onCancel();
    },

    /* 确认钮: P16 + G10 —— 禁用态不提交不关框: 表单类走 dlgValidate 展示校验错误(保输入),
     * 非表单类给可见 toast 反馈(文案取 ok.tip, 缺省「当前不可执行」)。可用时表单返回字段值对象,
     * 其余 true。确认钮绑 aria-disabled 而非原生 disabled, 点击/键盘才能进到这里给反馈。 */
    dlgOk() {
      const dlg = this.modal && this.modal.kind === "structured" ? this.modal.dlg : null;
      if (!dlg) return;
      if (dlg.ok && dlg.ok.disabled) {
        if (dlg.fields && dlg.fields.length) {
          this.dlgValidate();
          /* 表单禁用但校验无错(如 tracker 空值由 recompute 禁用, urls 规则放行空串):
           * 仍须给可见反馈, 否则点击/Ctrl+Enter 静默无反应。 */
          if (!dlg.ok || !dlg.ok.disabled || Object.keys(dlg.errors || {}).length) return;
        }
        this.toast(dlg.ok.tip || "当前不可执行", "warn", 2500, { detail: "确认钮当前不可用，未提交" });
        return;
      }
      const acts = (this.modal && this.modal.dlgActs) || {};
      let result = true;
      if (dlg.fields && dlg.fields.length) {
        result = {};
        for (const f of dlg.fields) result[f.key] = String(f.value == null ? "" : f.value).trim();
      }
      this.resolveModal(result);
      if (typeof acts.onOk === "function") acts.onOk(result);
    },

    /* 第三钮(刷新守卫的放弃分支 / 合并拆分导入): 结算 "extra"。 */
    dlgExtra() {
      const acts = (this.modal && this.modal.dlgActs) || {};
      this.resolveModal("extra");
      if (typeof acts.onExtra === "function") acts.onExtra();
    },

    /* 左钮(回到原处 / 先关闭工具 / 重新设定位置)是框内出口: 交回调决定关框或重开, 不在此 resolve。 */
    dlgLeft() {
      const m = this.modal;
      if (!m || m.kind !== "structured" || !m.dlg || !m.dlg.left) return;
      const acts = m.dlgActs || {};
      if (typeof acts.onLeft === "function") acts.onLeft(m.dlg);
    },

    /* 复制主对象: 复用既有 copyText 通道(自绘提示); 句子来自 copyLabel(视图模型)。 */
    dlgCopyHero() {
      const dlg = this.modal && this.modal.dlg;
      if (!dlg || !dlg.hero) return;
      const text = String(dlg.hero.text == null ? "" : dlg.hero.text);
      if (typeof this.copyText === "function") this.copyText(text, dlg.copyLabel || STRUCT_DLG_WORD.COPY);
      const acts = (this.modal && this.modal.dlgActs) || {};
      if (typeof acts.onCopy === "function") acts.onCopy(text);
    },

    /* chips 展开/收起: 只翻 modal.dlg.chips.open 并重算, 不关框。 */
    dlgToggleChips() {
      const dlg = this.modal && this.modal.dlg;
      if (!dlg || !dlg.chips) return;
      dlg.chips.open = !dlg.chips.open;
      this._dlgChipsApply(dlg.chips);
    },

    /* 选项胶囊: 翻 checked 后交 recompute 重算派生态(如零段禁用), 不关框; gated 项不可点。 */
    dlgToggleOpt(i) {
      const dlg = this.modal && this.modal.dlg;
      if (!dlg || !dlg.opts) return;
      const o = dlg.opts[i];
      if (!o || o.gated) return;
      o.checked = !o.checked;
      const acts = (this.modal && this.modal.dlgActs) || {};
      if (typeof acts.recompute === "function") acts.recompute(dlg);
    },

    /* 首项右端偏好锁: 未锁 -> 锁当前勾选态(写 localStorage); 已锁 -> 解除(删键)。只改图标。 */
    dlgToggleLock() {
      const m = this.modal;
      if (!m || m.kind !== "structured" || !m.dlg || !m.dlg.lock) return;
      const dlg = m.dlg;
      const key = dlg.lock.pref || window.AQB_DLG.LOCK_PREF;
      // 偏好是锁的权威来源(视图模型 lock.value 只是开框时的展示快照), 先读再决定锁定/解除。
      const wasOn = this._dlgPrefRead(key) !== null;
      if (wasOn) {
        dlg.lock.value = null;
        this._dlgPrefWrite(key, null);
      } else {
        const opt = dlg.opts && dlg.opts[0];
        const v = !!(opt && opt.checked);
        dlg.lock.value = v;
        this._dlgPrefWrite(key, v);
      }
      const acts = m.dlgActs || {};
      if (typeof acts.onLock === "function") acts.onLock(dlg.lock.value);
      const opt = dlg.opts && dlg.opts[0];
      const label = (opt && opt.checked) ? "勾选" : "不勾选";
      this.toast(dlg.lock.value === null ? STRUCT_DLG_LOCK_TXT.toastOff : STRUCT_DLG_LOCK_TXT.toastOn(label), "info", 2500, {
        detail: STRUCT_DLG_LOCK_TXT.toastDetail,
      });
    },

    /* 补全/撤销补全: 默认只翻 expand.on, 业务补全集合交 onExpand(部分组移动那一套)。 */
    dlgToggleExpand() {
      const m = this.modal;
      if (!m || m.kind !== "structured" || !m.dlg || !m.dlg.expand) return;
      const acts = m.dlgActs || {};
      if (typeof acts.onExpand === "function") acts.onExpand(m.dlg);
      else m.dlg.expand.on = !m.dlg.expand.on;
    },

    /* 即时校验: 逐字段按 rule 键查 STRUCT_DLG_RULES, 错误填 modal.dlg.errors, 首条错误挂 ok.tip
     * 并禁用确认钮; 全部合法则从 _okBase 复位确认钮再交 recompute(不误解其它约束导致的禁用)。 */
    dlgValidate() {
      const m = this.modal;
      if (!m || m.kind !== "structured" || !m.dlg || !m.dlg.fields || !m.dlg.fields.length) return;
      const dlg = m.dlg;
      const errs = {};
      let first = "";
      const values = {};
      for (const f of dlg.fields) values[f.key] = f.value;
      for (const f of dlg.fields) {
        const rule = f.rule && STRUCT_DLG_RULES[f.rule];
        if (!rule) continue;
        const e = rule(String(f.value == null ? "" : f.value).trim(), f, values);
        if (e) {
          errs[f.key] = e;
          if (!first) first = e;
        }
      }
      dlg.errors = errs;
      if (first) {
        dlg.ok = { ...dlg.ok, disabled: true, tip: first };
      } else {
        dlg.ok = { ...(dlg._okBase || dlg.ok) };
        const acts = m.dlgActs || {};
        if (typeof acts.recompute === "function") acts.recompute(dlg);
      }
    },

    /* 字段内回车(P16 + G5): 判 isComposing(输入法组字中的回车不触发); 单行回车确认, 多行普通回车
     * 留给换行、Ctrl/Cmd+回车才确认(与 §08 模板 onkeydown 同口径)。确认时 preventDefault 并走
     * dlgOk —— 禁用态由 dlgOk 分流: 表单展示校验错误(保输入不关框), 非表单给可见反馈。 */
    dlgEnter(e) {
      const dlg = this.modal && this.modal.dlg;
      if (!dlg || !dlg.ok) return;
      if (e && (e.isComposing || e.keyCode === 229)) return;
      const multi = !!(e && e.target && String(e.target.tagName || "").toUpperCase() === "TEXTAREA");
      if (multi && !(e.ctrlKey || e.metaKey)) return;
      if (e && typeof e.preventDefault === "function") e.preventDefault();
      this.dlgOk();
    },
  },
  computed: {
    /* 确认钮样式: 通知/进行中类只有中性钮(§3.2, 失败框的「知道了」不是红实心);
     * 其余按 tone —— danger 红实心, 其它主色。 */
    dlgOkClass() {
      const dlg = this.modal && this.modal.dlg;
      if (!dlg) return "";
      if (dlg.cls === "notice" || dlg.cls === "progress") return "";
      return dlg.tone === "danger" ? "danger-solid" : "primary";
    },
    /* 锁钮提示(G6): 按锁定态与首项当前勾选生成, 词表照删除框 DEL_TXT.lockOn/lockOff
     * (已锁时把「勾选」替换成当前勾选态); 模板不直读模块常量, 只读本 computed。 */
    dlgLockTitle() {
      const dlg = this.modal && this.modal.dlg;
      if (!dlg || !dlg.lock) return "";
      const opt = dlg.opts && dlg.opts[0];
      const label = (opt && opt.checked) ? "勾选" : "不勾选";
      const tpl = dlg.lock.value === null ? STRUCT_DLG_LOCK_TXT.on : STRUCT_DLG_LOCK_TXT.off;
      return tpl.replace("勾选", label);
    },
  },
  LOCK_PREF: "autoqb.ui.transferKeepSource",
  RULES: STRUCT_DLG_RULES,
  WORD: STRUCT_DLG_WORD,
};
