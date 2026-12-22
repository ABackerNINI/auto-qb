/* visual_markers_menu.js — 行右键「标识」子菜单数据面 + 快捷切换动作(计划 26-12-16-0230 S3, 步骤 id: quickmark)
 *
 * 分工(与 ctx_menu.js / visual_markers_render.js 一致的分层):
 *   ctx_menu.js              注册表: 「标识」父项(kind:"submenu", subName: CTX_MARK_SUB) 挂在
 *                            multi / member / group 三支(与「标签/分类…」同支集同口径; episode 无 meta 亦不加);
 *                            布局(显隐/排序)照走 web.ctx_menu + 定制面板, 不新造平行机制
 *   本文件                   动态子项 vm 单点 ctxMarkMenuItems() + 切换动作 ctxMarkToggle(tag)
 *   visual_markers_render.js 映射读侧缓存 vmkMap(编译后的 {source,value,name,slot} 列表)
 *
 * 子菜单口径(D10 / §03③):
 *   - 仅列当前映射里的 **tag 源** 标识(列表序 = 映射序); category 源标识不是 tag, 不走本子菜单
 *     (它们的视觉呈现不受影响, 分类改由「标签/分类…」或规则引擎管) —— 菜单保持短;
 *   - 点击 = 对当前菜单作用域(多选选中集合 / 单种子 / 单组全部成员, 与「标签/分类…」同目标口径,
 *     走 selection.js::_ctxScope 单点)切换该 tag:
 *       选中目标 **全部** 已带该 tag -> remove_tags(全部摘);
 *       否则(无人带 / 部分带)            -> add_tags(全部加, 已带的成员后端集合语义 no-op)。
 *     方向判据取「共同携带」与元信息弹窗 metaToggleTag 同一口径(一次点击一条 bulk 命令);
 *   - 加方向先 POST /api/tags 建标签定义(已存在时创建失败不阻断打标), 再投 /api/torrents/bulk
 *     (add_tags/remove_tags) —— 与元信息弹窗同一条「先建后设」+ _cmd_tags 幂等链, 不新开端点;
 *   - 幂等/重复点: 入口 busy 闸 ctxMarkBusy 同步占闸(创建 POST 在途窗口亦挡), 在途重复点击 = no-op;
 *     后端 add_tags/remove_tags 对已存在/重复标签集合语义幂等;
 *   - 映射为空(显式 markers: []) 时给一条空态灰项「未配置标识，去设置」(照「转移到」空态先例),
 *     子面板不空(点击 = 跳设置页「WebUI」卡, 同 transfer_flow.js::ctxTransferGoSettings 口径)。
 *
 * 装载序: 须排在 visual_markers_render.js / ctx_menu.js 之后、state.js / app.js 之前;
 * app.js 末尾 app.mixin(window.AQB_VMK_MENU) 注入。
 */
window.AQB_VMK_MENU = {
  methods: {
    /* 「标识」子面板子项(注册表 ctxRenderLayer 经 vm 调用; 与 ctxTransferMenuItems 同构):
     * 只列编译映射里 source === "tag" 的条目, label = 显示名(name), id = "vmk-tag:" + value;
     * 子项无 key 字段(动态子项一律无键帽)。空映射(无 tag 源条目)返回一条空态灰项(仍可点: 去设置)。 */
    ctxMarkMenuItems() {
      const comp = typeof this.vmkCompiled === "function" ? this.vmkCompiled() : { items: [] };
      const items = [];
      for (const it of (comp && Array.isArray(comp.items) ? comp.items : [])) {
        if (!it || it.source !== "tag") continue;
        items.push({
          id: "vmk-tag:" + it.value,
          kind: "item",
          label: it.name,
          note: "",
          icon: { cls: "ico-tag", use: "#i-layers" },
          cls: "",
          gated: false,
          title: "",
          act: (vm) => vm.ctxMarkToggle(it.value),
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
          cls: "",
          gated: true,  // 灰态(样式诉求), 仍可点: 点击跳设置卡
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

    /* 快捷切换 tag: 目标集合 = 当前菜单作用域(selection.js::_ctxScope 单点, 与 ctxSeedCount 同口径),
     * 方向 = 目标闭包是否**全员**已带该 tag(同 metaToggleTag 共同标签口径)。
     * 返回 Promise<boolean>(成功与否); 入参非法 / 无目标 / 在途重复点一律静默 no-op 返回 false。 */
    async ctxMarkToggle(tag) {
      this.menu.visible = false;  // 菜单根 @click.stop, 全局点空白关闭接不到 -> 入口先收菜单
      const value = String(tag == null ? "" : tag).trim();
      if (!value || this.ctxMarkBusy) return false;
      const d = typeof this._ctxScope === "function" ? this._ctxScope() : null;
      const keys = d && Array.isArray(d.keys) ? d.keys.slice() : [];
      const hashes = d && Array.isArray(d.hashes) ? d.hashes.slice() : [];
      const closure = d && d.closure ? Array.from(d.closure) : [];
      if (!keys.length && !hashes.length) return false;
      const map = this.memberByHash;
      const allHave = closure.length > 0 && closure.every((h) => {
        const m = map && typeof map.get === "function" ? map.get(h) : null;
        return !!(m && Array.isArray(m.tags) && m.tags.indexOf(value) !== -1);
      });
      const action = allHave ? "remove_tags" : "add_tags";
      /* 过闸即同步占闸: 加方向先 POST /api/tags(await 窗口内若只靠 _postWaitCmd 置 busy 会漏闸并发);
       * 复位归 _postWaitCmd finally + 本方法 finally(创建失败/提前异常也必复位)。 */
      this.ctxMarkBusy = true;
      try {
        if (action === "add_tags") {
          /* 新标签定义先入队创建(同 metaAddNewTags「先建后设」FIFO): 已存在时创建失败不影响后续打标 */
          try {
            await this.api("/api/tags", { method: "POST", body: JSON.stringify({ tags: [value] }) });
          } catch (e) {
            /* 已存在/创建失败不阻断打标(真正的成败看下方 bulk 回执); 非 auth 失败对齐 metaAddNewTags 给 warn 提示 */
            if (!e || !e.auth) this.toast("标签创建失败", "warn", 4000, { detail: "可能已存在，继续尝试打标" });
          }
        }
        const okText = (allHave ? "移除标签「" : "添加标签「") + value + "」";
        const body = { action: action, keys: keys, hashes: hashes, tags: [value] };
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
      }
    },
  },
};