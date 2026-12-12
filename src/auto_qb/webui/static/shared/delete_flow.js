/* auto-qb WEB UI · 删除流程(详情统计/确认框/连带文件)
 *
 * app.js 按域拆分出的片段(2026-09-20)。约定与 config_editor.js / config_rules.js 同一范式:
 * 挂到 window.AQB_DELETE, 由 app.js 末尾 app.mixin(window.AQB_DELETE) 注入同一个 Vue 实例 ——
 * 方法体里的 this 仍是那个组件实例, 跨模块互调与拆分前完全等价。
 *
 * !本文件在 HTML 里必须排在 app.js **之前**(app.js 末尾要读 window.AQB_DELETE);
 *   用到的列模型常量(TABLE_COLUMNS / MIN_COL_PX / STATE_RANK …)仍单点定义在 app.js 顶部。
 */

/* 「不能删」档位集(2026-09-25): danger=考察中(进行中, 橙) —— 删除可能新增 H&R 惩罚, 点名拦截。
 * failed=考核未通过(终态红档)**不在**此集合: 考核期已过、结果已成立, 删除无新增惩罚,
 * 点名「不能删」不符合实际(2026-09-25 用户修正)。warning=疑似辅种(黄档, 2026-09-30 计划
 * hr-trigger-semantics)**不在**此集合: 黄档警示「注意」不禁止删除, 与语义一致。
 * token 由后端 hr.resolve.safety_display 单点派生, 前端只集合比对; 消费点 = 删除确认框的
 * HR 风险点名(_hrRiskOf) —— 与删除链同一目标集合派生。 */
const HR_NO_DELETE = new Set(["danger"]);

/* 非活跃类 warn 的识别(D6 竞态兜底, issue 26-10-17-1703): 后端第二道闸的回执文案两种形态 ——
 *   单种: "未确认: 种子非活跃(暂停/停止/排队/校验中/错误), qB 静默忽略强制汇报"
 *         (commands.py::REANNOUNCE_INACTIVE_SKIP)
 *   组:   "未确认: 组内 N 个种子均非活跃, 已跳过"
 * 二者都含「非活跃」二字。web 回执没有错误码, 这是**文本**判据 —— 后端常量与本函数关键词由
 * 静态守阵 test_frontend_reannounce_inactive_gate_wiring 双向钉住, 防悄悄漂移。 */
function _reannounceWarnInactive(err) {
  return typeof err === "string" && err.includes("非活跃");
}

/* 删除确认框文案单点(计划 26-12-12-1431 §3.4): 全部文案收在本对象, 测试断言它而非散落字面量。
 * 模板**不得直读**本常量(Vue 模板只解析组件实例字段) —— 需要进模板的文案经 computed 暴露
 * (delExpandBtnText / delLockTitle), 需要进选项标题的经 _confirmDelete 写进 modal.checks[].label。
 * 用户可控的名字/路径一律不进本对象。 */
const DEL_TXT = {
  optReport: "删除前强制重新汇报",
  optNote: "等待 tracker 确认；失败或未确认则不删除",
  optFiles: "同时删除磁盘文件",
  optFilesNote: "不可恢复",
  lockOn: "锁定为默认：当前为勾选 · 点击锁定",
  lockOff: "已锁定默认：勾选 · 点击解除",  // 标题按锁定值动态替换「勾选」->「不勾选」
  lockToast: {
    on: (label) => `已锁定默认：${label}`,
    off: "已解除锁定，恢复内置默认",
  },
  expandBtn: (n) => `整组一起删除（补入 ${n} 个）`,
  unexpandBtn: "撤销补全",
  hintPartial: "部分组共享文件：先「整组一起删除」，或取消「同时删除磁盘文件」",
  blockPartial: {
    title: "部分组",
    note: (n) => `${n} 个成员缺文件`,
    foot: "组内共享同一份文件，删文件会破坏未选中的成员。",
  },
  blockHr: {
    title: "H&R 风险",
    note: (n) => `${n} 个仍在管束`,
    foot: "删除可能触发站点 H&R 惩罚。",
  },
  blockOk: {
    title: "已补全",
    note: (n) => `整组 · 已补入 ${n} 个成员`,
    foot: "补进来的成员共享同一份物理文件，实际占用不变。",
  },
  toastReject: "删除被拒绝（未执行）",
  // (n, m, g): review F1 —— g = 组键缺失数, 纯组缺失不能说成「0 个不在列表」
  toastMissing: (n, m, g = 0) => g
    ? (m ? `已删除 ${n} 个，${m} 个种子与 ${g} 个组不在列表` : `已删除 ${n} 个，${g} 个组不在列表`)
    : `已删除 ${n} 个，${m} 个不在列表`,
  toastFail: "删除失败",
  toastOk: (n, files) => `已删除 ${n} 个种子（${files ? "含文件" : "保留文件"}）`,
};

window.AQB_DELETE = {
  methods: {
    /* DLG-02: 批量删除文案按选择构成计数(仅辅种=N 个辅种 / 仅种子=N 个种子)。
     * 用 _bulkTargets 的有效口径 —— 虚拟行(未归组命中)无真实组 key、按种子投递, 计入"种子"
     * 而非"辅种", 保证确认框标题/提交体/回执三处一致; 空串 = 选中项均已失效。
     * 消费点 = bulkDelete(右键批量删除菜单项)的确认框标题; 计数随**权威选择**而非当前视图漂移
     * (在种子页看"N 个辅种"不变, 这正是"三视图打通"的直观体现)。
     * WARN: 方法名不得以 `_` 开头: Vue 模板编译器不解析下划线前缀标识符
     *   (会报 "_xxx is not defined" 且整块渲染失败 —— 2026-09-17 浏览器冒烟实测)。
     */
    bulkCountText() {
      const { groupKeys, memberHashes } = this._bulkTargets();
      const parts = [];
      if (groupKeys.length) parts.push(`${groupKeys.length} 个${L10N_GROUP}`);
      if (memberHashes.length) parts.push(`${memberHashes.length} 个种子`);
      return parts.join("、");
    },
    async bulkDelete() {
      const { groupKeys, memberHashes } = this._bulkTargets();
      if (!groupKeys.length && !memberHashes.length) return;
      const countText = this.bulkCountText();
      // 摘要计数(DLG-01 收缩: 确认框不再列逐条成员明细, 只保留目标摘要+计数):
      // 组展开到成员级, 与选中的种子并集去重 —— 与后端 bulk 组键展开(级联在册成员,
      // 与 hashes 合并去重)同口径; 成员大小经 memberByHash 解析(groups ∪ singles ∪ torrents 全量)。
      // R10-16: 确认框的详情行改由 _deleteFlow 统一派生, 这里只算 body 要用的**种子数**(seen.size)。
      const seen = new Set();
      const countMember = (m) => {
        if (!m || seen.has(m.hash)) return;
        seen.add(m.hash);
      };
      for (const k of groupKeys) {
        const g = this._findGroup(k);
        if (!g) continue;
        if (g.virtual) countMember(g.members[0]);
        else for (const m of g.members || []) countMember(m);
      }
      for (const h of memberHashes) countMember(this.memberByHash.get(h));
      // FX-16: 统一走 _deleteFlow(与右键同一套: 目标明细 + 汇报前置 + 等聚合回执 + 收尾清选择)
      // R10-16: 不再自传 details(由 _deleteFlow 从目标集合派生), 四个入口的窗口结构由此完全一致
      await this._deleteFlow({
        keys: groupKeys,
        hashes: memberHashes,
        title: `删除 ${countText}`,
        body: `将删除选中目标内的全部种子, 共 ${seen.size} 个。`,
        countText,
        label: countText,
      });
    },
    /* ---------------- FX-16 删除链统一 ----------------
     * 旧实现是**两条链**: 右键(逐目标专用端点, 不等回执)与 批量(bulk 单命令, 等聚合回执),
     * 确认框内容也分叉(逐目标详情 vs 纯计数)。统一成一条链, **以右键的行为为准**
     * (目标明细 + 汇报前置 + 汇报失败即中止保留), 并保留批量侧更稳的两点(单命令聚合回执、
     * 收尾清选择)。四个入口(delGroup / delTorrent / delEpisode / bulkDelete)只负责组织 targets。
     *
     * targets = { keys[], hashes[], title, body, details[], countText, label }
     * 注: /api/groups/{k}/delete 与 /api/torrents/{h}/delete 端点**保留不动**(旧 UI 与第三方脚本仍可用)。
     */
    /* R10-16 删除详情行统一派生: 四个入口(右键组/右键种子/批量/整集整剧)过去各自拼 details,
     * 结果"同壳不同构"(右键 5 行含站点/保存路径, 批量只有 2 行摘要) —— 用户看到的就是
     * "不是同一个删除窗口"。现在入口只交目标集合, 明细行一律由本函数算: 目标 -> 计数 ->
     * 站点集合 -> 保存路径集合 -> 总大小; 单目标自然退化成逐项明细(站点/路径回到单体值)。
     * 多目标走集合摘要(决策 D8-A): 避免几十个目标把弹窗撑爆。 */
    /* 目标 -> 成员集合(组展开到成员级, 与选中的种子并集去重): _deleteDetails 与 HR 风险统计
     * 共用这一份收集 —— "删除链与风险点名看到的必须是同一批种子" */
    _deleteMembers(keys, hashes) {
      const seen = new Map();  // hash -> member(组展开与 hashes 去重)
      const collect = (m) => {
        if (m && m.hash && !seen.has(m.hash)) seen.set(m.hash, m);
      };
      for (const k of keys || []) {
        const g = this._findGroup(k);
        if (!g) continue;
        if (g.virtual) collect(g.members[0]);
        else for (const m of g.members || []) collect(m);
      }
      for (const h of hashes || []) collect(this.memberByHash.get(h));
      return [...seen.values()];
    },
    /* HR 风险点名(P2, 2026-09-25): 目标里「不能删」(HR_NO_DELETE: danger)的种子 ——
     * 按来源短语去重, 名字最多列 3 个; count=0 返回 null(确认框不加风险行) */
    _hrRiskOf(members) {
      const risky = members.filter((m) => HR_NO_DELETE.has(m.hr_safety));
      if (!risky.length) return null;
      const srcs = [...new Set(risky.map((m) => m.hr_safety_text).filter(Boolean))].join(" / ");
      const names = risky.slice(0, 3).map((m) => m.name || m.hash.slice(0, 12)).join("、");
      return { count: risky.length, srcs, names, more: risky.length > 3 ? ` 等 ${risky.length} 个` : "" };
    },
    /* ---------- 删除框排版 helpers(计划 26-12-12-1431 §3.6) ----------
     * _delWbr: 长名只在分隔符后换行 —— 返回**段数组**(每段以分隔符收尾), 模板 v-for 逐段渲染
     *   并在段间插真实 <wbr>。禁止 v-html: 组名/种子名是用户可控内容, 插值进 HTML 即 XSS 面。
     * _delMid: 中段省略, 保头 head / 尾 tail; 路径与风险行组名共用(阈值 10/20 与 26/14)。
     * _delLockRead/_delLockWrite: 汇报项默认值的浏览器偏好(autoqb.ui.delReannounce, 已在
     *   ui_prefs.js::PREF_KEYS 登记); null = 未锁定, 用内置默认(勾选)。读写都吞隐私模式异常。 */
    _delWbr(s) {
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
    _delMid(s, head, tail) {
      const str = String(s == null ? "" : s);
      if (str.length <= head + tail + 1) return str;
      return str.slice(0, head) + "…" + str.slice(-tail);
    },
    _delLockRead() {
      let v = null;
      try { v = localStorage.getItem("autoqb.ui.delReannounce"); } catch (e) { v = null; }
      if (v === "on") return true;
      if (v === "off") return false;
      return null;
    },
    _delLockWrite(v) {
      try {
        if (v === null || v === undefined) localStorage.removeItem("autoqb.ui.delReannounce");
        else localStorage.setItem("autoqb.ui.delReannounce", v ? "on" : "off");
      } catch (e) { /* 隐私模式: 锁不住也不打断删除 */ }
    },
    /* 补全集合 = 各部分组在册成员的并集(减去已选); 判定单点仍是 selection.js::_partialGroupsOf。
     * 提交时并入 hashes(keys 仍为空), 后端看到 sel == total 即放行(前端出口 != 后端放宽)。 */
    _delExpandHashes(keys, hashes) {
      const sel = new Set(hashes || []);
      const out = [];
      for (const p of this._partialGroupsOf(keys, hashes) || []) {
        const g = this._findGroup(p.key);
        if (!g || g.virtual) continue;
        for (const m of g.members || []) {
          if (m && m.hash && !sel.has(m.hash)) { sel.add(m.hash); out.push(m.hash); }
        }
      }
      return out;
    },
    /* ---------- 视图模型(计划 §3.2): 目标集合 -> 三段式信息 ----------
     * 五个目标形态照 §3.2 表逐字段取值; 数值一律复用 selSizeSummaryOf / fmtSize, 不新写算法。
     * opts: {deleteFiles, expanded, gap0, gateDisabled} —— 前两项是交互态, gap0 是点左钮那刻
     * 的缺口快照, gateDisabled 来自 _deleteReannounceGate。 */
    _deleteView(keys, hashes, opts = {}) {
      keys = keys || [];
      hashes = hashes || [];
      const deleteFiles = !!opts.deleteFiles;
      const expanded = !!opts.expanded;
      const basePartials = (this._partialGroupsOf(keys, hashes) || []).map((p) => ({
        key: p.key, name: p.name || p.key, sel: p.sel, total: p.total,
      }));
      const baseGap = basePartials.reduce((n, p) => n + Math.max(0, p.total - p.sel), 0);
      const gap0 = opts.gap0 == null ? baseGap : opts.gap0;

      // 补全后把缺口成员并入 hashes(keys 保持不变), 成员/大小/站点/路径随之实时增长;
      // 实际占用不变(补进来的成员共享同一份物理文件)。
      const effHashes = expanded ? hashes.concat(this._delExpandHashes(keys, hashes)) : hashes.slice();
      const members = this._deleteMembers(keys, effHashes);
      const sites = [...new Set(members.map((m) => m.site).filter(Boolean))];
      const paths = [...new Set(members.map((m) => m.save_path).filter(Boolean))];
      const sizeSum = this.selSizeSummaryOf(members);
      const partials = expanded ? [] : basePartials;
      const gap = expanded ? 0 : baseGap;
      const hasPartial = partials.length > 0;
      const risk = this._hrRiskOf(members);

      // hero / strip / meta: 单目标显示名字, 多目标显示计数 + 构成。
      // 用 basePartials 判形态(不是补全后的 partials) —— 补全后 hero 仍是那个辅种的名字,
      // 构成也不会把刚补进来的成员误报成「未归组种子」。
      const onlyKey = keys.length === 1 && !hashes.length;
      const onlyHash = !keys.length && hashes.length === 1;
      // review F3: 单辅种 hero 只在「全部选中 hash 都属该部分组」时成立; 混了未归组种子时
      // 退回多目标计数, 否则主对象名只显示组名而 meta 又把散种子算进去, 严重误导。
      let singlePartial = false;
      if (!keys.length && basePartials.length === 1 && basePartials[0].total > 1 && hashes.length) {
        const g = this._findGroup(basePartials[0].key);
        const memberHashes = new Set(((g && g.members) || []).map((m) => m && m.hash).filter(Boolean));
        singlePartial = hashes.every((h) => memberHashes.has(h));
      }
      let hero, strip, meta;
      if (onlyKey || onlyHash || singlePartial) {
        let name;
        if (onlyKey) {
          const g = this._findGroup(keys[0]);
          name = (g && g.name) || (members[0] && (members[0].name || String(members[0].hash).slice(0, 12))) || keys[0];
        } else if (singlePartial) {
          name = basePartials[0].name;
        } else {
          name = (members[0] && (members[0].name || String(members[0].hash).slice(0, 12))) || String(hashes[0] || "").slice(0, 12);
        }
        hero = { kind: "name", text: String(name) };
        if (basePartials.length) {
          strip = `删除该${L10N_GROUP}`;
          meta = [expanded ? `${members.length} 个种子` : `已选 ${members.length} 个种子`, this.fmtSize(sizeSum.total)];
          if (expanded && sizeSum.occupy < sizeSum.total) meta.push(`实际占用 ${this.fmtSize(sizeSum.occupy)}`);
        } else if (onlyKey) {
          strip = `删除该${L10N_GROUP}`;
          meta = [`${members.length} 个种子`, this.fmtSize(sizeSum.total)];
          if (sizeSum.occupy < sizeSum.total) meta.push(`实际占用 ${this.fmtSize(sizeSum.occupy)}`);
        } else {
          strip = "删除该种子";
          meta = ["1 个种子", this.fmtSize(sizeSum.total)];
        }
      } else {
        hero = { kind: "count", text: `${members.length} 个种子` };
        strip = `删除 ${members.length} 个种子`;
        const covered = new Set();
        let groupCount = 0;
        for (const k of keys) {
          const g = this._findGroup(k);
          if (!g) continue;
          if (!g.virtual) groupCount++;
          for (const m of g.members || []) if (m && m.hash) covered.add(m.hash);
        }
        for (const p of basePartials) {
          groupCount++;
          const g = this._findGroup(p.key);
          if (g) for (const m of g.members || []) if (m && m.hash) covered.add(m.hash);
        }
        const ungrouped = effHashes.filter((h) => !covered.has(h)).length;
        meta = [];
        if (groupCount) meta.push(`${groupCount} 个${L10N_GROUP}`);
        if (ungrouped) meta.push(`${ungrouped} 个未归组种子`);
        meta.push(this.fmtSize(sizeSum.total));
        if (sizeSum.occupy < sizeSum.total) meta.push(`实际占用 ${this.fmtSize(sizeSum.occupy)}`);
      }

      // 风险区顺序固定: 部分组 -> H&R; 补全后部分组块换 tone:ok, 与红块同结构只换色族。
      const blocks = [];
      if (hasPartial) {
        const names = partials.slice(0, 3).map((p) => p.name);
        const more = partials.length > 3 ? `等 ${partials.length - 3} 个组` : "";
        const sel = partials.reduce((n, p) => n + p.sel, 0);
        const total = partials.reduce((n, p) => n + p.total, 0);
        blocks.push({
          tone: "error", title: DEL_TXT.blockPartial.title, note: DEL_TXT.blockPartial.note(gap),
          rows: [{ name: names.join("、") + (more ? ` ${more}` : ""), count: `已选 ${sel}/${total}` }],
          foot: DEL_TXT.blockPartial.foot,
        });
      } else if (expanded) {
        blocks.push({
          tone: "ok", title: DEL_TXT.blockOk.title, note: DEL_TXT.blockOk.note(gap0),
          rows: [], foot: DEL_TXT.blockOk.foot,
        });
      }
      if (risk) {
        blocks.push({
          tone: "error", title: DEL_TXT.blockHr.title, note: DEL_TXT.blockHr.note(risk.count),
          rows: [], foot: DEL_TXT.blockHr.foot,
        });
      }

      return {
        strip,
        hero,
        meta,
        chips: { sites, paths },
        chipMore: { sites: Math.max(0, sites.length - 3), paths: Math.max(0, paths.length - 2) },
        blocks,
        partials,
        gap,
        gap0,
        hr: { count: risk ? risk.count : 0 },
        hasPartial,
        expanded,
        canExpand: expanded || (hasPartial && deleteFiles),
        hint: hasPartial && deleteFiles && !expanded ? DEL_TXT.hintPartial : "",
        gateDisabled: !!opts.gateDisabled,
      };
    },
    async _deleteFlow(targets) {
      this._auditScope("delete", targets);  // S4 运行时审计(默认关, 只记账)
      const keys = targets.keys || [];
      const hashes = targets.hashes || [];
      if (!keys.length && !hashes.length) return false;
      const members = this._deleteMembers(keys, hashes);
      /* reannounce-inactive-gate 闸门层(issue 26-10-17-1703): 全非活跃目标时汇报项禁用 +
       * 取消勾选(D3); 混选的投递收敛见下方 reannouncePlan。闸门只判"允不允许", 且永远
       * **优先于**锁定的浏览器偏好(§3.5)。 */
      const reannounceGate = this._deleteReannounceGate(members);
      /* 视图模型单点: 信息区三段式由 _deleteView 派生, 六个入口只交目标集合; HR 风险点名
       * (2026-09-25)与部分组警示都在 blocks 里, 顺序固定(部分组 -> H&R), 空数组不渲染风险区。 */
      const view = this._deleteView(keys, hashes, { gateDisabled: !!reannounceGate.disabled });
      this._delExtraHashes = null;  // 关框/重开不残留上一次的补全集合
      const res = await this._confirmDelete({
        title: targets.title,
        body: targets.body,
        delView: view,
        delCtx: { keys, hashes, gap0: view.gap, gateDisabled: !!reannounceGate.disabled },
        reannounceGate,
      });
      if (!res) return false;
      const deleteFiles = !!(res.checks && res.checks.delete_files);
      /* 框内「整组一起删除」的补集记在实例字段: resolveModal 第一步就重置 this.modal,
       * 所以不能从 modal 里读; 提交时并入 hashes(keys 仍为空)让后端看到 sel == total。 */
      const extra = this._delExtraHashes || [];
      const submitHashes = extra.length ? [...new Set(hashes.concat(extra))] : hashes;
      this._delExtraHashes = null;
      if (res.checks && res.checks.reannounce) {
        /* 投递层(与右链同源单点 decorate.js::reannouncePlan, D1): 非活跃目标收敛掉再投 ——
         * 照发只会命中后端第二道闸回 warn, 而 warn 不放行删除 => 删除被中止(本 issue 的现象)。
         * 解析不出(组行已消失)的目标原样走组端点, 由后端给显式回执。 */
        // 未补全时走原形状(与守阵/其它消费点同口径), 补全后才把缺口成员并入 hashes 投递
        const plan = extra.length
          ? this.reannouncePlan({ keys, hashes: submitHashes })
          : this.reannouncePlan({ keys, hashes });
        /* 与右键强制汇报(_actCore)同形状 {url, hashes}: 站点 chip 图标按 hash 落, 组级 job
         * 带成员 hash 才能在 truth 缺失时兜底(坑档 overlays-tracker-api / 计划 26-10-19-2007 S6)。 */
        const jobs = [
          ...plan.keys.map((k) => ({ url: `/api/groups/${k}/reannounce`, hashes: this._jobHashes(k) })),
          ...plan.hashes.map((h) => ({ url: `/api/torrents/${h}/reannounce`, hashes: [h] })),
        ];
        if (!jobs.length) {
          /* 闸门放行但计划为空(渲染到点击之间全转为非活跃的竞态, D6): 汇报整体跳过, 不挡删除。 */
          if (plan.skipped) this.toast("跳过强制重新汇报", "ok", 3000, { detail: "目标均非活跃, 跳过强制重新汇报, 直接删除" });
        } else {
          const ok = await this._reannounceAll(jobs, targets.label, plan.skipped);
          if (!ok) return false;  // 活跃目标汇报失败/未确认: 已提示且保留未删除(失败不清选择)
        }
      }
      // 投递删除: 统一走 bulk 单命令并等聚合回执(比旧右键的"已投递"更可信: 失败可见)
      let ok = false;
      try {
        const resp = await this.api("/api/torrents/bulk", {
          method: "POST",
          body: JSON.stringify({ action: "delete", keys, hashes: submitHashes, delete_files: deleteFiles }),
        });
        const r = await this.waitCmd(resp.cmd_id);
        ok = !!(r && r.ok);
        if (ok) {
          const t = (r && r.truth) || {};
          const n = typeof t.deleted === "number" ? t.deleted : this._deleteMembers(keys, submitHashes).length;
          this.toast(DEL_TXT.toastOk(n, deleteFiles), "ok", 3000, {
            detail: `本次提交 ${submitHashes.length + keys.length} 个目标，列表交下一轮轮询刷新真实状态`,
          });
        } else {
          const rr = r || {};
          const code = rr.code || "";
          if (code === "partial_group") {
            // 整批被拒: 一句结论 + 一句原因 + 一句下一步。后端拒单文本自带「请改选整组后重试」,
            // 与本档给出的具体出口重复 —— 只削掉句尾那半句, 不解析组名、不影响其它错误。
            const reason = String(rr.error || "部分组未包含全部成员")
              .replace(/[,，]\s*请改选整组后重试。?$/, "");
            this.toast(DEL_TXT.toastReject, "error", null, {
              detail: `${reason}；改「整组一起删除」或取消「同时删除磁盘文件」后重试`,
            });
          } else if (code === "missing") {
            // 缺失档计数只从 truth 取, 禁止解析错误文本(组名是用户可控内容)
            const t = rr.truth || {};
            const hasCounts = typeof t.deleted === "number" && typeof t.missing === "number";
            const missingGroups = typeof t.missing_groups === "number" ? t.missing_groups : 0;
            this.toast(hasCounts ? DEL_TXT.toastMissing(t.deleted, t.missing, missingGroups) : "已删除部分目标，部分目标不在列表",
              "warn", null, { detail: "缺失的不影响已删部分，列表下一轮轮询刷新" });
          } else {
            this.toast(DEL_TXT.toastFail, "error", null, {
              detail: `${rr.error || "未知原因"}；种子可能仍在列表，下一轮轮询刷新真实状态`,
            });
          }
        }
      } catch (e) {
        if (!e.auth) this.toast("删除命令发送失败: " + e.message, "error", null, { detail: "删除 POST 在送达后端前抛错: " + e.message + "；未投递删除命令，选择已保留。" });
      }
      // D5: 失败保留选择(用户能就地改选重试), 只有成功才清空
      if (ok) this.clearSelection();
      return ok;
    },
    /* 汇报前置: 逐目标投递并**全部等回执**; 全部确认成功(ok)或跳过(非活跃)才返回 true。
     * 回执按 status 分流(计划 26-10-05-0923 D4=warn; issue 26-10-17-1703 增 skip 桶):
     *   ok    = tracker 已确认;
     *   skip  = 非活跃 warn(「种子非活跃…」/「组内均非活跃…」) —— libtorrent 对非活跃种子
     *           直接空转, 永远等不到回执, 既不算失败**也不挡删除**; 正常路径已被
     *           reannouncePlan 收敛, 走到这里=渲染到点击之间状态变化的竞态兜底(D6);
     *   warn  = 已受理·推迟/未确认·停止/超时 —— 不是失败但**仍不放行删除**(推迟中的汇报
     *           要等最小间隔过期才真正发出, 立即删除会随种子一并丢失, 正是汇报前置要避免的
     *           H&R 风险; 未确认则没有任何「tracker 已接受」的正证据; 删除不可逆, 按保守
     *           口径处理, 不借修 bug 之机放宽);
     *   error = tracker 明确拒绝(含投递失败/等待超时)。
     * 文案诚实区分「失败/未确认/跳过」; skipped = 投递前收敛掉的非活跃数(等待态就报, D5)。 */
    async _reannounceAll(jobs, label, skipped = 0) {
      if (!jobs.length) return true;
      /* 归档条文案(九轮统一收): 必须**归档后仍成立** —— 不写「进行中 / 等待 tracker 确认」,
       * 那是它结算前的状态; 结算后它要在队列里留 4s 与结果条并存(见 commands.js::_runningToast)。 */
      const run = this._runningToast(`强制重新汇报已投递: ${jobs.length} 个目标`
        + (skipped ? `, 跳过 ${skipped} 个非活跃` : ""), `已向 ${jobs.length} 个目标投递强制汇报并落"在途"标记；tracker 确认结果稍后另起结果条通知。`);
      /* 站点 chip 图标: 与右键 _actCore 同一套 —— 投递即落"进行中"(蓝呼吸, 兜底 45s),
       * 让用户在**行上**看到删除前置汇报在飞, 不再只有一条聚合 toast(本 issue 的现象)。 */
      for (const j of jobs) for (const h of j.hashes) this.setRowIcon(h, "pending", "强制重新汇报中…");
      const results = await Promise.allSettled(
        jobs.map((j) => this.api(j.url, { method: "POST" }).then((r) => this.waitCmd(r.cmd_id)))
      );
      const errs = [];
      const warns = [];
      let inactive = 0;  // 回执侧的非活跃 warn(D6 竞态): 与 skipped 同属"跳过", 末态合并计数
      results.forEach((r, i) => {
        /* 逐目标终态图标(与右键同源 commands_send.js::_actCore): truth.results 是后端 items
         * 的原样带出, 按 hash 落 ok/warn/error; 缺失(旧后端 / 等待超时)时整批兜底 warn ——
         * **不谎称成功**(本链删除不可逆, 没拿到 tracker 正证据就不能给绿勾)。 */
        const per = r.status === "fulfilled" && r.value && r.value.truth && r.value.truth.results;
        if (Array.isArray(per) && per.length) {
          for (const it of per) this.setRowIcon(it.hash, it.status, it.reason || "");
        } else {
          /* status/msg 逐字对齐 _actCore 的 if/else 链(不用 `||` 连写): rejected 时 r.value
           * 不存在, `||` 连写会读 r.value.ok 抛 TypeError -> _reannounceAll 整体 reject,
           * 在途条与 pending 图标都收不了口。 */
          let status = "error", msg = "";
          if (r.status === "rejected") msg = (r.reason && r.reason.message) || "投递失败";
          else if (r.value.ok) status = "ok";
          else if (r.value.status === "warn") { status = "warn"; msg = r.value.error || ""; }
          else msg = r.value.error || "";
          for (const h of jobs[i].hashes) this.setRowIcon(h, status === "ok" ? "warn" : status, msg || "未收到逐目标结果");
        }
        if (r.status === "rejected") errs.push((r.reason && r.reason.message) || "投递失败");
        else if (!r.value.ok && r.value.status === "warn" && _reannounceWarnInactive(r.value.error)) inactive += 1;
        else if (!r.value.ok) (r.value.status === "warn" ? warns : errs).push(r.value.error || "执行失败");
      });
      if (errs.length || warns.length) {
        const head = errs.length
          ? `${errs.length}/${jobs.length} 个目标汇报失败`
          : `${warns.length}/${jobs.length} 个目标汇报未确认`;
        const first = errs[0] || warns[0];
        await this._settleRunningToast(run, errs.length ? "error" : "timeout",
          `${head}: ${label ? `「${label}」` : ""}${first}, 已保留未删除`, 8000, 900,
          `首个失败/未确认原因: ${first}；按保守口径种子全部保留未删除，可重试汇报后再发起删除。`);
        return false;
      }
      const skipN = skipped + inactive;
      await this._settleRunningToast(run, "ok",
        `强制重新汇报完成: ${skipN ? `跳过 ${skipN} 个非活跃, ` : ""}开始删除…`, 2000, 900,
        `全部活跃目标的 tracker 已确认接收${skipN ? `，跳过 ${skipN} 个非活跃目标` : ""}；汇报前置通过，删除命令随后投递。`);
      return true;
    },
    /* 删除确认框「删除前强制重新汇报」的可用性(闸门层, issue 26-10-17-1703; 判据与右链
     * 同源 = decorate.js::reannounceBlocked, 全族 paused/stopped/queued/checking/error/
     * missingFiles 覆盖, 不新造「仅 paused」特例): 目标**全部**非活跃时该项不可能有回执
     * (后端第二道闸必回 warn, 而 _reannounceAll 保守口径 warn 不放行 => 删除被中止, 用户
     * 须手动取消勾选才能删), 故禁用并取消勾选(D3); 混选(任一活跃)放行, 只在 pill 上报
     * 将跳过的非活跃数(D5, 投递收敛由 _deleteFlow 内 reannouncePlan 执行); 解析不出
     * (成员为空)不误拦 —— 与 decorate.js::_reannounceVerdict「解析出不拦」同口径。 */
    _deleteReannounceGate(members) {
      const rows = members || [];
      if (!rows.length) return { disabled: false, title: "", note: "" };
      const blocked = rows.filter((m) => this.reannounceBlocked(m));
      if (blocked.length === rows.length) {
        return { disabled: true, title: "目标均非活跃(已停止/排队/校验中/错误), 无法强制重新汇报", note: "" };
      }
      if (blocked.length) {
        return { disabled: false, title: "", note: `${blocked.length} 个非活跃目标将跳过` };
      }
      return { disabled: false, title: "", note: "" };
    },
    /* ---------------- 删除确认框: 三段式信息 + 两选项 + 框内左钮(§3.5) ----------------
     * 唯一逻辑落点, 不改 _openModal 通用契约。checks 两项仍是 resolveModal 的返回源
     * (成功时 resolve {checked, checks:{reannounce, delete_files}}), _deleteFlow 契约不变。
     * 汇报项默认优先级: gate.disabled > 锁定偏好 > 内置默认(勾选)。 */
    _confirmDelete(opts) {
      const gate = opts.reannounceGate || {};
      const lock = this._delLockRead();
      const view = opts.delView || null;
      // 部分组 + 勾文件 + 未补全 = 整批必被后端硬拒; 开框即禁用删除钮(初始未勾文件故恒 false,
      // 选项切换由 refreshDelView 同步), 用户只能取消 / 取消勾文件 / 点左钮补全。
      const blocked = !!(view && view.hasPartial && view.canExpand && !view.expanded);
      return this._openModal({
        title: opts.title,
        body: opts.body,
        kind: "delete",
        delView: view,
        delCtx: opts.delCtx || null,
        delLocked: lock,
        delExpanded: false,
        delChipsOpen: false,
        cls: "del-compact",  // 原型定稿的紧凑档(540px), 覆盖 wide 的 920px
        wide: true,  // 删除类确认框沿用既有 wide 语义, 宽度由 .del-compact 覆盖
        okDisabled: blocked,
        okTitle: blocked && view ? view.hint : "",  // 禁用原因移到确认钮 tooltip(不再预留 hint 空行)
        checks: [
          {
            key: "reannounce",
            label: DEL_TXT.optReport,
            note: gate.disabled || !gate.note ? DEL_TXT.optNote : gate.note,
            // gate.disabled > 锁定偏好 > 内置默认(勾选); 闸门命中时恒不勾选
            checked: !gate.disabled && (lock === null ? true : lock),
            disabled: !!gate.disabled,
            title: gate.title || "",
          },
          { key: "delete_files", label: DEL_TXT.optFiles, note: DEL_TXT.optFilesNote, checked: false },
        ],
        okText: "删除",
        cancelText: "取消",
        danger: true,
        icon: "#i-trash-x",
        // 语义配色分级(计划 26-10-19-2341): 删除不可逆 -> error 档 + 标题区警示条。
        tone: "error",
        strip: true,
      });
    },
    /* ---------- 模板可调用的非下划线出口(Vue 模板不解析 _ 前缀方法) ---------- */
    delMid(s, head, tail) { return this._delMid(s, head, tail); },
    /* 汇报项锁定三态(§3.7): 未锁 -> 写当前勾选值; 已锁且同值 -> 删键; 已锁且异值 -> 改写。
     * 闸门命中时锁 disabled, 本方法再守一次(行为层不让绕过)。 */
    toggleDelLock() {
      const m = this.modal;
      if (!m || m.kind !== "delete" || !m.checks || !m.checks[0] || m.checks[0].disabled) return;
      const cur = this._delLockRead();
      const checked = !!m.checks[0].checked;
      let next;
      if (cur === null) next = checked;
      else if (cur === checked) next = null;
      else next = checked;
      this._delLockWrite(next);
      m.delLocked = next;
      const label = checked ? "勾选" : "不勾选";
      this.toast(next === null ? DEL_TXT.lockToast.off : DEL_TXT.lockToast.on(label), "info", 2500, {
        detail: "锁定值只保存在本机浏览器偏好，不影响其它用户；闸门命中时仍以闸门为准",
      });
    },
    /* 选项本体: 点 main 切勾选; 删文件项切换后重算视图(左钮/hint 随状态机出现或消失)。 */
    toggleDelCheck(i) {
      const m = this.modal;
      if (!m || m.kind !== "delete" || !m.checks || !m.checks[i]) return;
      const c = m.checks[i];
      if (c.disabled) return;
      c.checked = !c.checked;
      if (i === 1) this.refreshDelView();
    },
    refreshDelView() {
      const m = this.modal;
      if (!m || m.kind !== "delete" || !m.delCtx) return;
      const ctx = m.delCtx;
      m.delView = this._deleteView(ctx.keys, ctx.hashes, {
        deleteFiles: !!(m.checks && m.checks[1] && m.checks[1].checked),
        expanded: !!m.delExpanded,
        gap0: ctx.gap0,
        gateDisabled: !!ctx.gateDisabled,
      });
      // 与 _confirmDelete 的开框判据同一式: 部分组未补全且勾了文件时删除钮必须禁用。
      // 左钮补全 / 撤销 / 取消勾文件都经这里重算, 禁用态跟着视图走, 不留"看着能点实则被拒"的口。
      m.okDisabled = !!(m.delView.hasPartial && m.delView.canExpand && !m.delView.expanded);
      m.okTitle = m.okDisabled ? m.delView.hint : "";
    },
    /* 左钮是**框内切换**: 只改 modal.delExpanded + 重算 modal.delView, 绝不走 resolveModal
     * (后者第一步就关框并结算 Promise)。补集留实例字段供提交并入 hashes, 撤销即清空。 */
    /* !不叫 toggleExpand: AQB_MENU 已注册同名方法(组行展开明细, selection.js:277 调用),
     *   AQB_DELETE 在 app.js 里晚于 AQB_MENU 注册, 同名会把组行展开覆盖掉。 */
    delToggleExpand() {
      const m = this.modal;
      if (!m || m.kind !== "delete" || !m.delCtx || !m.delView) return;
      const ctx = m.delCtx;
      const next = !m.delExpanded;
      m.delExpanded = next;
      this._delExtraHashes = next ? this._delExpandHashes(ctx.keys, ctx.hashes) : null;
      this.refreshDelView();
    },
    toggleChips() {
      const m = this.modal;
      if (m && m.kind === "delete") m.delChipsOpen = !m.delChipsOpen;
    },
    /* 删除前汇报编排已被 _reannounceAll 取代(FX-16: 右键/批量/整集/整剧 四条入口统一走
     * _deleteFlow -> _reannounceAll 一套链), 旧单目标版本删除 —— 不再保留两条链。 */
    /* 删除该辅种(DLG-02: 旧"整组"叫法退役, 组删除一律计数语义): 单一菜单项 + 确认框显示目标信息
     * (辅种名/成员/站点/路径/总大小)与两个选项; FX-16 起删除动作本身交由 _deleteFlow 统一驱壳。 */
    async delGroup() {
      this.menu.visible = false;
      const key = this.menu.key;
      if (!key) return;
      const g = this._findGroup(key);
      if (!g) return;
      // R10-16: 详情行(辅种名/成员/站点/保存路径/总大小)改由 _deleteFlow 统一派生 ——
      // 单目标时自然退化成逐项明细, 与批量/整集入口结构一致
      await this._deleteFlow({
        keys: [key],
        hashes: [],
        title: `删除该${L10N_GROUP}`,
        body: `将删除"${g.name}"的全部 ${g.count} 个种子。`,
        countText: `该${L10N_GROUP}(${g.count} 个种子)`,
        label: `"${g.name}"`,
      });
    },
    /* 删除单个种子: 确认框显示种子名/站点/状态/路径/大小 + 两个选项。
     * !目标 hash 显式传入, 缺省回落 menu.hash(S3/M3, 2026-10-10): 抽屉路径 drawerDel 此前靠
     *   写 this.menu.hash 把目标"塞"进来, 现改为显式传参 —— menu 状态不再被当全局目标变量。 */
    async delTorrent(hash = "") {
      this.menu.visible = false;
      const target = hash || this.menu.hash;
      if (!target) return;
      let m = null;
      for (const g of this.filteredGroups) {
        const hit = (g.members || []).find((x) => x.hash === target);
        if (hit) {
          m = hit;
          break;
        }
      }
      // S4b: singles 是 hash 引用物化后的独立行拷贝; 仍按 hash 找明细, 活体守卫跳过占位。
      if (!m) m = this.singles.find((x) => x && x.hash === target) || null;  // 单种子视图里的未归组种子
      if (!m) m = this.torrents.find((x) => x.hash === target) || null;  // 种子页平铺数组(全量兑底)
      if (!m) return;
      // FX-16: 删除链统一 —— 走 _deleteFlow(目标明细 + 汇报前置 + 等聚合回执 + 收尾清选择)
      // R10-16: 不再自传 details(条目与右键/批量/整集同构); 返回删除回执 ok(R5#61 抽屉收口判据)
      return await this._deleteFlow({
        keys: [],
        hashes: [target],
        title: "删除该种子",
        body: "将删除该种子。",
        countText: "该种子",
        label: m.name || hash.slice(0, 12),
      });
    },
  },
  computed: {
    /* DEL_TXT 只经这里暴露给模板(R6 批): Vue 模板直读模块级 const 会未定义。 */
    delExpandBtnText() {
      const v = this.modal && this.modal.delView;
      if (!v) return "";
      return v.expanded ? DEL_TXT.unexpandBtn : DEL_TXT.expandBtn(v.gap);
    },
    delLockTitle() {
      const m = this.modal;
      if (!m || m.kind !== "delete") return "";
      if (m.checks && m.checks[0] && m.checks[0].disabled) return m.checks[0].title || "";
      if (m.delLocked === null || m.delLocked === undefined) return DEL_TXT.lockOn;
      return DEL_TXT.lockOff.replace("勾选", m.delLocked ? "勾选" : "不勾选");
    },
    /* 长名段数组: 段间由模板插真实 <wbr>, 不用 v-html(用户可控名 = XSS 面)。 */
    delNameSegs() {
      const v = this.modal && this.modal.delView;
      return v && v.hero && v.hero.kind === "name" ? this._delWbr(v.hero.text) : [];
    },
    shownSites() {
      const v = this.modal && this.modal.delView;
      if (!v) return [];
      const all = v.chips.sites || [];
      return this.modal.delChipsOpen ? all : all.slice(0, 3);
    },
    shownPaths() {
      const v = this.modal && this.modal.delView;
      if (!v) return [];
      const all = v.chips.paths || [];
      return this.modal.delChipsOpen ? all : all.slice(0, 2);
    },
    moreCount() {
      const v = this.modal && this.modal.delView;
      if (!v || !v.chipMore) return 0;
      // review F2: 展开态也返回隐藏数 —— 「+N」原地变「收起」, 否则折叠分支不可达。
      return (v.chipMore.sites || 0) + (v.chipMore.paths || 0);
    },
  },
};
