/* visual_markers_menu.js — 行右键「标识」子菜单数据面 + 快捷切换动作(计划 26-12-16-0230 S3, 步骤 id: quickmark)
 *
 * 分工(与 ctx_menu.js / visual_markers_render.js 一致的分层):
 *   ctx_menu.js              注册表: 「标识」父项(kind:"submenu", subName: CTX_MARK_SUB) 挂在
 *                            multi / member / group 三支(与「标签/分类…」同支集同口径; episode 无 meta 亦不加);
 *                            布局(显隐/排序)照走 web.ctx_menu + 定制面板, 不新造平行机制
 *   本文件                   动态子项 vm 单点 ctxMarkMenuItems() + 切换动作 ctxMarkToggle(source, value)
 *   visual_markers_render.js 映射读侧缓存 vmkMap(编译后的 {source,value,name,slot,icon} 列表)
 *
 * 子菜单口径(D10 / D14 / D20):
 *   - 按当前映射序列出 **tag 源 + category 源** 两类标识(列表序 = 映射序), id 分别
 *     `vmk-tag:<value>` / `vmk-cat:<value>`; 每项图标取条目 icon(D20: 6 预置各配专属 symbol,
 *     自定义项未配 icon 时编译侧按色号槽位自动分配内置图标, 白名单同源四皮肤既有 67 个 SVG symbol);
 *   - 点击 = 对当前菜单作用域(多选选中集合 / 单种子 / 单组全部成员, 与「标签/分类…」同目标口径,
 *     走 selection.js::_ctxScope 单点)切换该标识:
 *       tag 源: 目标 **全部** 已带该 tag -> remove_tags(全部摘); 否则 -> add_tags(全部加);
 *       category 源: 目标 **全部** 已是该 category -> set_category category:"": 直接清除分类(不 POST 创建);
 *       否则 -> 先 POST /api/categories 建分类定义, 再 set_category 设为该分类(已存在时创建失败
 *       不阻断设置, 非 auth 失败给 warn toast, 对齐 metaSetCategory 口径);
 *     方向判据取「共同携带/共同分类」与元信息弹窗 metaToggleTag/metaSetCategory 同一口径(一次点击一条 bulk 命令);
 *   - 加方向先 POST /api/tags 或 /api/categories 建定义(已存在时创建失败不阻断), 再投 /api/torrents/bulk
 *     (add_tags/remove_tags/set_category) —— 与元信息弹窗同一条「先建后设」+ _cmd_tags / set_category 幂等链,
 *     不新开端点;
 *   - 幂等/重复点: 入口 busy 闸 ctxMarkBusy 同步占闸(创建 POST 在途窗口亦挡), 在途重复点击 = no-op;
 *     后端 add_tags/remove_tags/set_category 对重复/同值语义幂等;
 *   - 映射为空(无任何 tag/category 条目)时给一条空态灰项「未配置标识，去设置」(照「转移到」空态先例),
 *     子面板不空(点击 = 跳设置页「WebUI」卡, 同 transfer_flow.js::ctxTransferGoSettings 口径)。
 *
 * 装载序: 须排在 visual_markers_render.js / ctx_menu.js 之后、state.js / app.js 之前;
 * app.js 末尾 app.mixin(window.AQB_VMK_MENU) 注入。
 */
window.AQB_VMK_MENU = {
  methods: {
    /* 当前菜单作用域下某枚标识的三态(D19): 全员已带 = all(实勾) / 部分已带 = partial(半透明勾) /
     * 未带 = none(留空)。打开菜单现算、命令回执后随 memberByHash 与 ctxMarkRefresh 刷新;
     * 判据与 ctxMarkToggle 同源(_ctxScope 闭包 + memberByHash), 不改点击方向语义。 */
    ctxMarkScopeState(source, value) {
      const d = typeof this._ctxScope === "function" ? this._ctxScope() : null;
      const closure = d && d.closure ? Array.from(d.closure) : [];
      if (!closure.length) return "none";
      const map = this.memberByHash;
      const isCat = source === "category";
      let hit = 0;
      for (const h of closure) {
        const m = map && typeof map.get === "function" ? map.get(h) : null;
        if (!m) continue;
        const has = isCat ? m.category === value : (Array.isArray(m.tags) && m.tags.indexOf(value) !== -1);
        if (has) hit++;
      }
      return hit === 0 ? "none" : (hit === closure.length ? "all" : "partial");
    },

    /* 「标识」子面板子项(注册表 ctxRenderLayer 经 vm 调用; 与 ctxTransferMenuItems 同构):
     * 按映射序列出 source 为 tag/category 的条目, label = 显示名(name), id = "vmk-tag:"/"vmk-cat:" + value;
     * 子项无 key 字段(动态子项一律无键帽, D17 标识子菜单不占 88px 键位槽);
     * D18/D19: vmkFill = vmkFillExpr(slot) 供色样消费 --vmk-fill, markState = ctxMarkScopeState 三态;
     * D20: icon.use = "#" + it.icon(白名单 symbol id, 编译侧已归一/槽位回落);
     * 在途 ctxMarkBusy 由模板转 is-gated 灰态(入口 ctxMarkToggle 仍同步占闸)。
     * 无任何条目返回一条空态灰项(仍可点: 去设置)。 */
    ctxMarkMenuItems() {
      const refresh = this.ctxMarkRefresh || 0; // 命令回执刷新响应式锚(打开现算 + 回执后重算)
      void refresh;
      const comp = typeof this.vmkCompiled === "function" ? this.vmkCompiled() : { items: [] };
      const items = [];
      for (const it of (comp && Array.isArray(comp.items) ? comp.items : [])) {
        if (!it || (it.source !== "tag" && it.source !== "category")) continue;
        const isCat = it.source === "category";
        const sym = typeof it.icon === "string" && /^i-[a-z0-9-]+$/.test(it.icon) ? it.icon : "i-layers";
        items.push({
          id: (isCat ? "vmk-cat:" : "vmk-tag:") + it.value,
          kind: "item",
          label: it.name,
          note: "",
          icon: { cls: "", use: "#" + sym },
          cls: "",
          gated: false,
          title: "",
          vmkFill: typeof this.vmkFillExpr === "function" ? this.vmkFillExpr(it.slot) : "",
          markState: this.ctxMarkScopeState(it.source, it.value),
          act: (vm) => vm.ctxMarkToggle(it.source, it.value),
          level: 1,
        });
      }
      if (!items.length) {
        items.push({
          id: "vmk-empty",
          kind: "item",
          label: "未配置标识，去设置",
          note: "",
          icon: { cls: "", use: "#i-settings" },
          cls: "muted",  // 灰态(样式诉求)但不禁用: gated 现专指完全禁用, 本项仍可点跳设置卡(照 transfer_flow.js 空态先例)
          gated: false,
          noKbd: true,  // D17 标识子菜单(含空态项)不占 88px 快捷键槽
          title: "",
          act: (vm) => {
            vm.menu.visible = false;
            vm.openSettings().then(() => vm.hubGo("webui"));
          },
          level: 1,
        });
      }
      return items;
    },

    /* 快捷切换标识: 目标集合 = 当前菜单作用域(selection.js::_ctxScope 单点, 与 ctxSeedCount 同口径),
     * source 只认 tag|category; 方向 = 目标闭包是否**全员**已带该 tag / 已设为该 category。
     * 返回 Promise<boolean>(成功与否); 入参非法 / 无目标 / 在途重复点一律静默 no-op 返回 false。 */
    async ctxMarkToggle(source, value) {
      this.menu.visible = false;  // 菜单根 @click.stop, 全局点空白关闭接不到 -> 入口先收菜单
      const src = String(source == null ? "" : source).trim();
      const val = String(value == null ? "" : value).trim();
      if ((src !== "tag" && src !== "category") || !val || this.ctxMarkBusy) return false;
      const d = typeof this._ctxScope === "function" ? this._ctxScope() : null;
      const keys = d && Array.isArray(d.keys) ? d.keys.slice() : [];
      const hashes = d && Array.isArray(d.hashes) ? d.hashes.slice() : [];
      const closure = d && d.closure ? Array.from(d.closure) : [];
      if (!keys.length && !hashes.length) return false;
      const map = this.memberByHash;
      const isCat = src === "category";
      const allHave = closure.length > 0 && closure.every((h) => {
        const m = map && typeof map.get === "function" ? map.get(h) : null;
        if (!m) return false;
        if (isCat) return m.category === val;
        return Array.isArray(m.tags) && m.tags.indexOf(val) !== -1;
      });
      /* 过闸即同步占闸: 加方向先 POST /api/tags 或 /api/categories(await 窗口内若只靠 _postWaitCmd
       * 置 busy 会漏闸并发); 复位归 _postWaitCmd finally + 本方法 finally(创建失败/提前异常也必复位)。 */
      this.ctxMarkBusy = true;
      try {
        if (!allHave) {
          if (isCat) {
            /* 新分类定义先入队创建(同 metaSetCategory「先建后设」FIFO): 已存在时创建失败不影响后续设置 */
            try {
              await this.api("/api/categories", { method: "POST", body: JSON.stringify({ name: val }) });
            } catch (e) {
              /* 已存在/创建失败不阻断设置(真正的成败看下方 bulk 回执); 非 auth 失败对齐 metaSetCategory 给 warn 提示 */
              if (!e || !e.auth) this.toast("分类创建失败", "warn", 4000, { detail: `「${val}」可能已存在, 继续尝试设置` });
            }
          } else {
            /* 新标签定义先入队创建(同 metaAddNewTags「先建后设」FIFO): 已存在时创建失败不影响后续打标 */
            try {
              await this.api("/api/tags", { method: "POST", body: JSON.stringify({ tags: [val] }) });
            } catch (e) {
              /* 已存在/创建失败不阻断打标(真正的成败看下方 bulk 回执); 非 auth 失败对齐 metaAddNewTags 给 warn 提示 */
              if (!e || !e.auth) this.toast("标签创建失败", "warn", 4000, { detail: "可能已存在，继续尝试打标" });
            }
          }
        }
        const action = isCat ? "set_category" : (allHave ? "remove_tags" : "add_tags");
        const okText = isCat
          ? (allHave ? "清除分类「" : "设置分类「") + val + "」"
          : (allHave ? "移除标签「" : "添加标签「") + val + "」";
        const body = isCat
          ? { action: action, keys: keys, hashes: hashes, category: allHave ? "" : val }
          : { action: action, keys: keys, hashes: hashes, tags: [val] };
        /* 单一出口审计/统计/回执: tag 与 category 共用同一条 _auditScope 调用点(守阵要求每出口恰 1 处) */
        this._auditScope("ctxmark:" + action, { keys: keys, hashes: hashes });
        const t0 = this._newCmdStats(action);
        this._markCmdPatch(t0);
        return await this._postWaitCmd(this, "ctxMarkBusy", "/api/torrents/bulk", body, {
          okMsg: `已执行: ${okText}`,
          okDetail: `${okText} 已由 qB 执行成功，行数据由 RESYNC 补刷新。`,
          cmdFail: `${okText}失败`,
          sendFail: "命令发送失败",
          onPost: () => this._markCmdPost(t0),
        });
      } finally {
        this.ctxMarkBusy = false;
        /* 命令回执(成功/失败/提前异常)统一刷新子菜单状态三态, 下次打开或仍在途时现算 */
        this.ctxMarkRefresh = (this.ctxMarkRefresh || 0) + 1;
      }
    },
  },
};