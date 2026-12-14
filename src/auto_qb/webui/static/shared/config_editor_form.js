/* config_editor_form.js — R4 大文件拆分(计划 26-11-02-2342 §07)
 * 配置编辑器 · 实体新增/重命名/删除(站点·Tracker·规则组·规则)。
 * 只搬方法定义, 实现逐行未改; 根文件已定义该域, 本片段在其后原地扩充(Object.assign)。
 * 加载序 = 四套皮肤 index.html 清单里紧跟根文件之后(与拆分前同一迭代替换序)。
 */

/* 命名实体删除确认文案(S3 批1): 四个入口(cfgTrackerRemove / cfgRuleRemoveGroup /
 * cfgRuleRemove / cfgCurveDisable)共用一份框, 差异只经 def.ctx 传入 label/hero, 不复制四份。
 * 主对象=名称; 「影响」块说明统一写明保存后生效; 成功后补一条统一句式回执。 */
const CFG_ENT_TXT = {
  impactTitle: "影响",
  saveAfter: "保存后生效",
  done: (label) => `已删除${label}`,
  doneDetail: (label) => `${label}已从配置中移除，${CFG_ENT_TXT.saveAfter}，配置树下一轮刷新即反映。`,
};

/* 命名实体增/改表单文案(S4-B/P1/P2): 名称冲突的判据在 STRUCT_DLG_RULES.nonempty 单点,
 * 名集合经字段对象传入; 这里只放文案。成功回执走 _rcOk 单点, detail 逐字保留「保存后生效」,
 * 不用 helper 的默认尾句覆盖旧原因(S4-A 的教训)。 */
const CFG_NAME_TXT = {
  fieldLabel: "名称",
  okAdd: "添加",
  okRename: "重命名",
  verbAdd: (label) => `新增${label}`,
  verbRename: (label) => `重命名${label}`,
  added: (label, name) => `${label}「${name}」已新增`,
  renamed: (label, name) => `${label}已重命名为「${name}」`,
  detail: (done) => `${done}，${CFG_ENT_TXT.saveAfter}，配置树下一轮刷新即反映。`,
};

Object.assign(window.CONFIG_EDITOR.methods, {

    /* ---------------------------------------------------------- 命名实体增/改/删(单点骨架)
     *
     * 报告 26-10-20-2231(R20-C-01~04): 「新增有名实体 / 重命名 / 删除」这三个语义, 在站点
     * (config.trackers.<名>)、规则集(config.<组>_rules)、规则(config.<组>.<规则名>)上各抄过
     * 一遍 —— 骨架逐字相同(trim -> 空判 -> 查重 -> 写树 -> 同步选中键), 差异只有路径 / 文案 /
     * 初始值 / 选中键。这里收成三个参数化方法, 实体差异用 def 声明: 新口径(名称长度校验、
     * 保留字、删除前备份)只改这一处, 不再按实体各补一遍。
     *
     * def = {
     *   path:    实体容器(父层)的绝对路径; name 缺省 = 直接对 path 本身动手(如限速曲线整段)
     *   name:    实体键名(增 / 改 / 删的目标)
     *   label:   查重提示里的实体名(如 "站点")
     *   initial: 新增时的初始值(站点 spec / 规则集 {} / 规则 {conditions,actions})
     *   normalize: (name) => name, 新增前的键名规范化(规则集补 _rules 后缀; 缺省不改)
     *   select:  (name, oldName) => void, 增 / 改后把编辑器停在新实体上
     *   after:   () => void, 删除后的收尾(选中键回落到剩余首项 / 收走空父段)
     *   title / body / okText: 重命名与删除对话框的文案
     * }
     *
     * 入口分工: 增 / 改的命名交互(开框 + 空名 + 查重)现在都在本文件的 cfgEntityAdd /
     * cfgEntityRename(S4-B), 唯一新增调用方 config_hub.js::hubAddEntity 只透传文案 / 初始值;
     * 删的入口仍在本文件(模板直接调 cfg*Remove)。三骨架只有一份。
     */
    async cfgEntityAdd(def) {
      /* S4(D2/P2): 新增命名交互收进本骨架(唯一调用方 hubAddEntity 只透传文案/prefill)。
       * 名集合与后缀走字段对象, 空名/冲突在框内由 STRUCT_DLG_RULES.nonempty 即时拦。 */
      const raw = this.cfgRaw(def.path);
      const names = raw && typeof raw === "object" && !Array.isArray(raw) ? Object.keys(raw) : [];
      const t = CFG_NAME_TXT;
      const label = def.label || "配置";
      const res = await this._dlgOpen({
        cls: "form", tone: "neutral", title: def.title || "新增配置",
        hero: { kind: "name", text: label },
        fields: [{
          key: "name", label: t.fieldLabel, value: String(def.prefill || def.name || ""),
          placeholder: def.placeholder || "", rule: "nonempty",
          names, suffix: def.nameSuffix || "", entity: label,
        }],
        ok: { text: def.okText || t.okAdd },
      });
      if (!res) return false;
      let name = String(res.name == null ? "" : res.name).trim();
      if (def.normalize) name = def.normalize(name);
      if (!name) return false;
      const path = [...def.path, name];
      if (this.cfgExists(path)) return false;  // 框内已拦冲突, 这里只作防御(操作中止, 配置未改动)
      this.cfgSetPath(path, def.initial);
      if (def.select) def.select(name, null);
      // 补成功回执: _rcOk 单点, detail 逐字保留「保存后生效」旧说明
      const done = t.added(label, name);
      const rc = window.AQB_RECEIPT._rcOk(t.verbAdd(label), done);
      rc.detail = t.detail(done);
      this.toast(rc.title, "ok", 2500, { detail: rc.detail });
      return true;
    },
    async cfgEntityRename(def) {
      /* S4(D1/P1): 重命名走结构化表单 —— 主对象=旧名, 名称字段 rule:nonempty;
       * 除旧名外的既有键经 f.names 传入做框内冲突校验, 无「同名也算冲突」的误拦。 */
      const container = this.cfgRaw(def.path);
      const names = container && typeof container === "object" && !Array.isArray(container)
        ? Object.keys(container).filter((k) => k !== def.name) : [];
      const t = CFG_NAME_TXT;
      const label = def.label || "配置";
      const res = await this._dlgOpen({
        cls: "form", tone: "neutral", title: def.title || "重命名配置",
        hero: { kind: "name", text: String(def.name || "") },
        fields: [{
          key: "name", label: t.fieldLabel, value: String(def.name || ""),
          rule: "nonempty", names, entity: label,
        }],
        ok: { text: def.okText || t.okRename },
      });
      if (!res) return false;
      const name = String(res.name == null ? "" : res.name).trim();
      if (!name || name === def.name) return false;  // 未改名 = 操作中止, 配置未改动
      if (!container || typeof container !== "object") return false;
      if (names.indexOf(name) >= 0) return false;  // 框内已拦冲突, 这里只作防御
      // 换键靠重建对象: 直接把值搬到新键会挪到末尾, 而列表顺序就是用户看到的实体顺序
      const rebuilt = {};
      for (const [k, v] of Object.entries(container)) rebuilt[k === def.name ? name : k] = v;
      this.cfgSetPath(def.path, rebuilt);
      if (def.select) def.select(name, def.name);
      const done = t.renamed(label, name);
      const rc = window.AQB_RECEIPT._rcOk(t.verbRename(label), done);
      rc.detail = t.detail(done);
      this.toast(rc.title, "ok", 2500, { detail: rc.detail });
      return true;
    },
    async cfgEntityRemove(def) {
      const ctx = def.ctx || {};
      const txt = CFG_ENT_TXT;
      // 剥掉 body 末尾句号再拼, 避免「…移除。；保存后生效」的「。；」连续标点; 四入口 foot 统一「。」收尾
      const body = String(def.body || "").replace(/。\s*$/, "");
      const foot = body.indexOf(txt.saveAfter) >= 0 ? body + "。" : body + "；" + txt.saveAfter + "。";
      const ok = await this._dlgOpen({
        cls: "confirm", tone: "danger", title: def.title,
        hero: { kind: "name", text: ctx.hero || def.name || "该配置" },
        blocks: [{ tone: "warn", title: txt.impactTitle, note: "", rows: [], foot }],
        ok: { text: def.okText || "删除" },
      });
      if (!ok) return false;
      this.cfgDelPath(def.name === undefined ? def.path : [...def.path, def.name]);
      if (def.after) def.after();
      // 补成功回执: 一句结论 + 一句下一步(双句不重复), 无命令通道故直接 toast
      const label = ctx.label || def.label || "配置";
      this.toast(txt.done(label), "ok", 2500, { detail: txt.doneDetail(label) });
      return true;
    },

    /* ---------------------------------------------------------- 站点编辑器 */

    cfgTrackerNames() {
      return Object.keys(this.cfgConfig().trackers || {});
    },
    cfgConfigPath() {
      return ["config"];
    },
    /* 站点实体差异清单(骨架见上方 cfgEntity*): 集合在 config.trackers 下, 选中键 trackerKey */
    cfgTrackerDef(name) {
      return {
        path: [...this.cfgConfigPath(), "trackers"],
        name,
        label: "站点",
        initial: this.cfgTrackerInitial(),
        select: (n) => { this.cfg.trackerKey = n; },
      };
    },
    /* 新站点的初始值: schema 声明为 str_list 的字段先给空数组, 其余键留空由后端走默认 */
    cfgTrackerInitial() {
      const spec = {};
      for (const f of (this.cfg.schema && this.cfg.schema.tracker_fields) || []) {
        if (f.kind === "str_list") spec[f.key] = [];
      }
      return spec;
    },
    async cfgTrackerRename(oldName) {
      return this.cfgEntityRename({ ...this.cfgTrackerDef(oldName), title: "重命名站点配置" });
    },
    async cfgTrackerRemove(name) {
      return this.cfgEntityRemove({
        ...this.cfgTrackerDef(name),
        ctx: { label: "站点配置", hero: name },
        title: `删除站点 ${name} 的配置`,
        body: "仅从配置文件中移除该站点段(不影响 qB 中的种子), 保存后生效。",
        okText: "删除",
        after: () => {
          // 最后一个站点删掉后连 trackers 段一起收走(留个空段在 YAML 里没有意义)
          const names = this.cfgTrackerNames();
          if (!names.length) this.cfgDelPath([...this.cfgConfigPath(), "trackers"]);
          this.cfg.trackerKey = names.length ? names[0] : null;
        },
      });
    },
    /* 当前站点的渲染项(站点字段 + hr 子段) */
    cfgTrackerItems() {
      const name = this.cfg.trackerKey;
      if (!name || !this.cfg.schema) return [];
      const base = [...this.cfgConfigPath(), "trackers", name];
      return this.cfgFlatten(this.cfg.schema.tracker_fields, base, 0);
    },

    /* ---------------------------------------------------------- 规则集编辑器 */

    cfgRuleGroups() {
      const conf = this.cfgConfig();
      const out = {};
      for (const [k, v] of Object.entries(conf)) {
        if (k.endsWith("_rules") && v && typeof v === "object") out[k] = v;
      }
      return out;
    },
    cfgRuleGroupNames() {
      return Object.keys(this.cfgRuleGroups());
    },
    /* 规则集实体差异清单: 集合在 config 根下, 选中键 ruleGroupKey; _rules 后缀是识别口径 */
    cfgRuleGroupDef(name) {
      const suffix = "_rules";
      return {
        path: this.cfgConfigPath(),
        name,
        label: "规则集",
        initial: {},
        // 后缀规范化放在骨架调用点(新增时才知道用户输入), 不预改 def.name —— 删除走的是既有键。
        // nameSuffix 让框内冲突校验归一到同一坐标(输入 foo 与既有 foo_rules 判为同名)。
        nameSuffix: suffix,
        normalize: (n) => (n && !n.endsWith(suffix) ? n + suffix : n),
        select: (x) => { this.cfg.ruleGroupKey = x; },
      };
    },
    async cfgRuleRemoveGroup(name) {
      return this.cfgEntityRemove({
        ...this.cfgRuleGroupDef(name),
        ctx: { label: "规则集", hero: name },
        title: `删除规则集 ${name}`,
        body: "该规则集下的全部规则将一并移除。",
        okText: "删除规则集",
        after: () => {
          const names = this.cfgRuleGroupNames();
          this.cfg.ruleGroupKey = names.length ? names[0] : null;
        },
      });
    },
    cfgRuleNames(groupKey) {
      const group = this.cfgRuleGroups()[groupKey] || {};
      return Object.keys(group);
    },
    /* 规则实体差异清单: 集合是所属规则集段; 规则没有独立选中键(选中由规则集决定) */
    cfgRuleDef(groupKey, name) {
      return {
        path: [...this.cfgConfigPath(), groupKey],
        name,
        label: "规则",
        // 新规则仅给 conditions/actions 两个空列表, 其余键留空由后端走默认值(保持 YAML 简洁)
        initial: { conditions: [], actions: [] },
      };
    },
    async cfgRuleRemove(groupKey, ruleName) {
      return this.cfgEntityRemove({
        ...this.cfgRuleDef(groupKey, ruleName),
        ctx: { label: "规则", hero: ruleName },
        title: `删除规则 ${ruleName}`,
        body: "该规则的条件与动作配置将一并移除。",
        okText: "删除规则",
      });
    },
    async cfgRuleRename(groupKey, ruleName) {
      return this.cfgEntityRename({ ...this.cfgRuleDef(groupKey, ruleName), title: "重命名规则" });
    },
    cfgRulePath(groupKey, ruleName) {
      return [...this.cfgConfigPath(), groupKey, ruleName];
    },
});
