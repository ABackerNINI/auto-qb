/* auto-qb WEB UI · 筛选器(状态/标签/分类/站点/路径)
 *
 * app.js 按域拆分出的片段(2026-09-20)。约定与 config_editor.js / config_rules.js 同一范式:
 * 挂到 window.AQB_FILTERS, 由 app.js 末尾 app.mixin(window.AQB_FILTERS) 注入同一个 Vue 实例 ——
 * 方法体里的 this 仍是那个组件实例, 跨模块互调与拆分前完全等价。
 *
 * !本文件在 HTML 里必须排在 app.js **之前**(app.js 末尾要读 window.AQB_FILTERS);
 *   用到的列模型常量(TABLE_COLUMNS / MIN_COL_PX / STATE_RANK …)仍单点定义在 app.js 顶部。
 */
window.AQB_FILTERS = {
  methods: {
    /* -------------------------------- 列表空态文案单点(收敛 issue 26-10-20-2231 / R23-A-05) --------------------------------
     * 三张主列表(辅种 / 种子 / 追剧)的空态此前各写一份**三或四层嵌套三元**, 且分支集合已经漂移:
     * 种子页缺「正在构建文件索引…」一支。三者共用同一套服务端搜索(searchHits / searchBuilding
     * 是 **全局** 搜索态), 所以索引构建期在种子页会显示「无匹配种子」—— 把中间态说成终态。
     * 现在**先对齐分支集合, 再参数化**, 三个名词位各视图给:
     *   hitNoun   搜索分支的名词(「无匹配<X>」)。刻意保留辅种页的分歧: 服务端匹配裁决落在
     *             **成员种子**上, 不落在组上 —— 故这里仍是「种子」而不是「辅种」。
     *   noun      面筛分支的名词(「当前筛选下没有<X>」): 该视图行的自然单位(辅种页 = l10nGroup)。
     *   noneText  既无搜索也无面筛时的空态(「暂无…」): 三视图字面各不同(追剧页是「暂无剧集可展示」),
     *             整体传入而不是拼字符串 —— 拼会让「可展示」这类口径在合并时静默丢掉。
     * !位置不能挪: 这是**带参 method**, 不能落进 computed —— Vue 3 的 computed 是无参 getter,
     *   带参调用会 TypeError(同源事故见守阵 test_frontend_computed_not_invoked_as_function)。
     */
    listEmptyText(hitNoun, noun, noneText) {
      if ((this.searchQuery || "").trim()) {
        if (this.searchNegativeOnly) return "只有排除词 — 请补一个要包含的词";
        if (this.searchBuilding) return "正在构建文件索引…";
        return `无匹配${hitNoun}`;
      }
      return this.filtersActive ? `当前筛选下没有${noun}` : noneText;
    },
    /* ------------------------------------------- 筛选(状态/路径/标签/分类/站点)与搜索清除 */
    /* 一行的候选值(标签/分类/站点/路径) —— 组行取**全体成员值**, 种子行取自身。
     * 组内同一值只算一次(计数口径见 _facetOptions: 组视图 = 含该值的**组数**, 不是成员总数)。
     * 空值(未设分类/站点)不计入选项 —— 与改造前 `_memberValueOptions` 的口径一致。
     * 路径 = 位置集单点 _pathPositions(plan 26-11-07-2344 R3 D17: save_path + 进行中三态
     * 的迁移 src/dst), 与匹配谓词同源 —— 选项里存在的值, 谓词必能筛出来。 */
    _facetPick(row, kind) {
      const rows = row.members || [row];
      const out = [];
      for (const r of rows) {
        if (kind === "tag") out.push(...(r.tags || []));
        else if (kind === "category" && r.category) out.push(r.category);
        else if (kind === "site" && r.site) out.push(r.site);
        else if (kind === "path") out.push(...this._pathPositions(r));
        else if (kind === "relocate") out.push(...this._relocatePick(r));
      }
      return out;
    },
    /* 选项(带计数, 按出现行数降序, 同数按值排序): 各筛选器共用一份实现 */
    _facetOptions(kind) {
      const counts = new Map();
      for (const row of this.facetRows) {
        const seen = new Set();
        for (const v of this._facetPick(row, kind)) {
          if (seen.has(v)) continue;
          seen.add(v);
          counts.set(v, (counts.get(v) || 0) + 1);
        }
      }
      return [...counts.entries()]
        .map(([value, count]) => ({ value, count }))
        .sort((a, b) => b.count - a.count || a.value.localeCompare(b.value));
    },
    toggleFilterValue(field, value) {
      const cur = this[field] || [];
      this[field] = cur.includes(value) ? cur.filter((v) => v !== value) : [...cur, value];
      this.expandedKey = null;  // 筛选后组集合变化, 复位展开态
    },
    isFilterOn(field, value) {
      return (this[field] || []).includes(value);
    },
    /* 挂件点击即筛选(2026-09-29): 表格里点 站点/标签/分类/路径 挂件 = 切换顶栏筛选弹层里的对应值 ——
     * 复用 toggleFilterValue(再点一次取消, 与弹层同一多选语义); kind->field 单点取自 filterDefs, 不另抄映射。
     * 挂件 @click.stop 会一并拦掉 window 级「点空白收浮层」(lifecycle), 这里镜像补上收浮层动作。
     * 空值(未设分类/空路径)没有可指的值, 直接忽略 —— 筛「(空)」走顶栏弹层(那里有专门的空值选项)。 */
    filterFromChip(kind, value) {
      this.menu.visible = false;
      this.filterMenu = "";
      if (value === null || value === undefined || value === "") return;
      const def = this.filterDefs.find((d) => d.kind === kind);
      if (def) this.toggleFilterValue(def.field, value);
    },
    clearFilter(field) {
      this[field] = [];
      this.expandedKey = null;
    },
    toggleKindFilter(kind) {
      this.kindFilter = this.kindFilter === kind ? "" : kind;
      this.expandedKey = null;  // 筛选后组集合变化, 复位展开态
    },
    /* 筛选弹层互斥展开(同一时刻只开一个: 避免多个浮层叠在一起);
     * 打开时测量锚点位置: 靠右(左对齐会伸出视口)则翻转成右对齐 —— 消除横向滚动条 */
    toggleFilterMenu(kind, ev) {
      if (this.filterMenu === kind) { this.filterMenu = ""; return; }
      this.filterMenu = kind;
      this.popFlip = this._menuOverflowsRight(ev && ev.currentTarget, 260);
    },
    clearFilters() {
      this.kindFilter = "";
      this.pathFilter = [];
      this.tagFilter = [];
      this.categoryFilter = [];
      this.siteFilter = [];
      this.hrFilter = [];
      this.hrSrcFilter = [];
      this.relocateFilter = [];
      this.filterMenu = "";
      this.expandedKey = null;
    },
    clearSearch() {
      if (this.searchTimer) clearTimeout(this.searchTimer);
      this.searchTimer = null;
      this.searchQuery = "";
      this.resetSearch();
    },
    /* !本文件**不得**再出现任何搜索文本匹配实现(归一/解析/行匹配): 26-09-26 起搜索匹配
     * 收敛为服务端单点(views.py::search_torrents, 候选行 = 名字/站点/分类/路径/标签/文件名),
     * 三页(辅种/种子/追剧)统一消费 searchHits。此前客户端自持 _searchNorm/_parseSearchQuery/
     * _torrentTextMatch 与服务端平行演化, 同一语义(恶女 10 / 季包"cat 12")前后端修了三遍;
     * 语法升级只改服务端一处, 前端删了旧实现防其复活。 */
    /* 文本命中门是否生效: 待响应期且命中集尚未落袋(空集)时**不生效** —— 此刻的空集是
     * "还没有裁决", 不是"服务端判了 0 命中"; 若照常按命中集过滤, 首词的整个待响应窗
     * (防抖 400ms + 请求往返)里列表被塌成 0 行: 文档高塌掉 -> 滚动位置被钳回 0
     * (列表中部搜一次整页跳顶), 底部停靠面板失去 sticky 锚点跟着弹。待响应期沿用输入前的
     * 列表(命中集非空时仍按旧命中集过滤, 渐进输入不跳), 响应落袋(_searchPending 翻回)
     * 后一次性换成真结果。 */
    _searchGateActive(q) {
      return !!(q && !(this.searchPending && !this.searchHits.size));
    },
  },
  computed: {
    /* 筛选器选项的取数面(**单点**): 必须与当前视图真正在筛的那一行集合一致 ——
     * 组视图 / 追剧视图按**组**(计数 = 含该值的组数), 种子页按**种子**(计数 = 含该值的种子数)。
     *
     * !不能一律按组算: 种子页按视图分片**不回 groups**(`VIEW_ARRAYS["torrent"] = ("torrents",)`),
     *   而筛选弹层的选项原先只遍历 groups => 四个筛选器恒空、弹层显示"暂无数据"
     *   (2026-09-21 用户报「种子页筛选器无数据」)。
     * !也不能一律按种子算: 组视图同理不回 torrents, 且组级筛选的语义是"含该值的组"。
     * · 追剧视图回传 groups(VIEW_ARRAYS), 明细成员就在组里 => 与组视图同源, 不必单列一支。
     * · 种子页平铺数组还没到时回落组视图口径(首轮/旧服务端): 那时两处都是空, 不会给出错的计数。 */
    facetRows() {
      if (this.viewMode === "torrents" && this.torrents.length) return this.torrents;
      return this.decoratedGroups;
    },
    filtersActive() {
      return !!(this.kindFilter || this.pathFilter.length || this.tagFilter.length || this.categoryFilter.length ||
        this.siteFilter.length || this.hrFilter.length || this.hrSrcFilter.length || this.relocateFilter.length ||
        (this.searchQuery || "").trim());
    },
    /* 面筛(不含搜索词)是否有值: Esc 退栈链「清筛选」兜底的门 —— 与 clearFilters 字段清单
     * 同源, 新增面筛字段时两处同步; 搜索词不算(归 clearSearch, Esc 兜底不动它) */
    facetsActive() {
      return !!(this.kindFilter || this.pathFilter.length || this.tagFilter.length ||
        this.categoryFilter.length || this.siteFilter.length || this.hrFilter.length || this.hrSrcFilter.length ||
        this.relocateFilter.length);
    },
    /* 四个筛选器的定义(模板只遍历这一份, 不再手写四块相同结构)
     * 路径筛选器与其它三个同形(多选数组): 选中项存 field 指向的数组, 计数口径见 facetRows
     */
    filterDefs() {
      return [
        { kind: "tag", label: "标签", icon: "i-tag", options: this.tagOptions, selected: this.tagFilter, field: "tagFilter" },
        { kind: "category", label: "分类", icon: "i-folder", options: this.categoryOptions, selected: this.categoryFilter, field: "categoryFilter" },
        { kind: "site", label: "站点", icon: "i-globe", options: this.siteOptions, selected: this.siteFilter, field: "siteFilter" },
        // H&R 筛选(四档: 不能删/考核未通过/可删/疑似辅种, 口径见 hr.js hrOptions); 三个视图共用同一条筛选状态
        { kind: "hr", label: "H&R", icon: "i-hr", options: this.hrOptions, selected: this.hrFilter, field: "hrFilter" },
        // HR 来源副筛选(在线核实/本地兜底/策略): 结论来自优先级链哪一档 —— "只看本地兜底"
        // 正是最需要等在线核实结果的一批种子(计划 webui-hr-safety-display §5 P3)
        { kind: "hr-src", label: "H&R 来源", icon: "i-hr", options: this.hrSrcOptions, selected: this.hrSrcFilter, field: "hrSrcFilter" },
        // 迁移状态(plan 26-11-04-1042 P1): 与路径筛**维度独立** —— 路径筛的匹配面已并入
        // 进行中迁移 src/dst(位置集单点 decorate.js::_pathPositions, plan 26-11-07-2344 R3 D17)
        { kind: "relocate", label: "迁移状态", icon: "i-refresh", options: this.relocateOptions, selected: this.relocateFilter, field: "relocateFilter" },
        { kind: "path", label: "路径", icon: "i-folder-open", options: this.pathOptions, selected: this.pathFilter, field: "pathFilter" },
      ];
    },
    /* 标签/分类/站点/路径四个筛选器的选项 —— 一律走 _facetOptions(单点), 不各自遍历集合:
     * 分头遍历正是"种子页筛选器无数据"的成因(见 facetRows)。 */
    tagOptions() {
      return this._facetOptions("tag");
    },
    categoryOptions() {
      return this._facetOptions("category");
    },
    siteOptions() {
      return this._facetOptions("site");
    },
    pathOptions() {
      return this._facetOptions("path");
    },
    // 迁移状态选项: 与其它筛选器同一取数单点(facetRows + _facetOptions), 计数 = 含该状态的组/种子数
    relocateOptions() {
      return this._facetOptions("relocate");
    },
    // 搜索是辅种管理的筛选: 在真实辅种组上筛选——组内任一成员命中即保留整组(组行沿用真实 key,
    // 组级操作可用), 仅命中成员 search-hit 高亮; 未归组的命中种子(分组未启用/文件列表不可读等)
    // 以单种子虚拟行兜底展示(虚拟行无组级操作, 右键退化为该种子的单种子菜单)。
    // !26-10-07: 行级高亮只保留"仅命中成员才亮"的明细成员行 —— 组行/集行/种子页行/未识别行
    //   都是"保留即命中"(显示了就必命中), 全亮反而无区分, 已移除(组对象不再带 hit 字段)。
    // 状态筛选(kindFilter)与之叠加: 先按成员状态筛组(组内任一成员为该状态即保留), 再做搜索匹配。
    filteredGroups() {
      const q = (this.searchQuery || "").trim();
      let base = this.sortedGroups;
      if (this.kindFilter) base = base.filter((g) => g.members.some((m) => m.kind === this.kindFilter));
      // 多选筛选: 同一筛选器内为"或"(任一命中), 不同筛选器之间为"且";
      // H&R 见 _hrBuckets 口径(组内任一成员落该档即保留整组)
      if (this.hrFilter.length) {
        base = base.filter((g) => this.hrFilter.some((b) => this._hrBuckets(g).includes(b)));
      }
      if (this.hrSrcFilter.length) {
        base = base.filter((g) => this.hrSrcFilter.some((b) => this._hrSrcBuckets(g).includes(b)));
      }
      // 迁移状态筛选独立于路径筛选: 组内任一成员落某档即保留整组(与 H&R 组级桶同语义)
      if (this.relocateFilter.length) {
        base = base.filter((g) => this.relocateFilter.some((b) => this._relocateBuckets(g).includes(b)));
      }
      if (this.pathFilter.length) {
        // 谓词与选项计数**同侧成员级**(R4 存量评审 R5#36), 且同走位置集单点 _pathPositions
        // (plan 26-11-07-2344 R3 D17: save_path + 进行中三态的迁移 src/dst, 与行内 A/B 排
        // chip 点击同一口径; done/cancelled 历史位置不参与): 组内任一成员位置命中即保留整组;
        // 空值兜 "" 在单点内保证, 与选项/虚拟行分支一致
        base = base.filter((g) => g.members.some((m) => this.pathFilter.some((v) => this._pathPositions(m).includes(v))));
      }
      if (this.tagFilter.length) {
        base = base.filter((g) => g.members.some((m) => (m.tags || []).some((t) => this.tagFilter.includes(t))));
      }
      if (this.categoryFilter.length) {
        base = base.filter((g) => g.members.some((m) => this.categoryFilter.includes(m.category || "")));
      }
      if (this.siteFilter.length) {
        base = base.filter((g) => g.members.some((m) => this.siteFilter.includes(m.site)));
      }
      if (!this._searchGateActive(q)) return base;
      const hits = this.searchHits;
      /* 归组判据按**渲染时**的未过滤 groups 现算(与 doSearch 的 grouped 口径一致): searchUncovered
       * 只是搜索落袋时的快照 —— 归组关系(配置开关 / 跨视图 / 新成员并入)或命中集变化后它不会自动
       * 重算, 直接追加会把同一 hash 画成"真实组行 + 虚拟行"两遍(2026-11-03 issue 26-11-03-0254)。
       * 两道闸: 已不在命中集(删除/字段不再命中) / 已在当前真实组内(组行已展示) 都跳过。 */
      let groupedNow = null;
      if (this.searchUncovered.length) {
        groupedNow = new Set();
        for (const g of this.groups) {
          for (const m of g.members) groupedNow.add(m.hash);
        }
      }
      const kept = [];
      for (const g of base) {
        let hit = false;
        const members = g.members.map((m) => {
          const isHit = hits.has(m.hash);
          if (isHit) hit = true;
          return { ...m, hit: isHit };
        });
        if (hit) kept.push({ ...g, members: members, virtual: false });
      }
      for (const r of this.searchUncovered) {
        if (!hits.has(r.hash)) continue;
        if (groupedNow.has(r.hash)) continue;
        if (this.kindFilter && r.kind !== this.kindFilter) continue;
        if (this.hrFilter.length && !this.hrFilter.includes(this._hrBucketMember(r))) continue;
        if (this.hrSrcFilter.length && !this.hrSrcFilter.includes(this._hrSrcBucketMember(r))) continue;
        if (this.relocateFilter.length && !this.relocateFilter.some((b) => this._relocateBuckets(r).includes(b))) continue;
        if (this.pathFilter.length && !this.pathFilter.some((v) => this._pathPositions(r).includes(v))) continue;
        if (this.tagFilter.length && !(r.tags || []).some((t) => this.tagFilter.includes(t))) continue;
        if (this.categoryFilter.length && !this.categoryFilter.includes(r.category || "")) continue;
        if (this.siteFilter.length && !this.siteFilter.includes(r.site)) continue;
        kept.push({
          key: "u-" + r.hash, name: r.name, count: 1, virtual: true,
          dlspeed: r.dlspeed, upspeed: r.upspeed, uploaded: r.uploaded, size: r.size,
          total_size: r.size, save_path: r.save_path || "",
          // 未归组种子同样携带排序与 HR 字段, 保证搜索视图内排序/列显示与真实组一致
          added_on: r.added_on || 0,
          hr_triggered: r.hr_triggered ? 1 : 0,
          hr_pending: r.hr_triggered && !r.hr_satisfied ? 1 : 0,
          status: { primary: r.kind, text: this.kindText(r.kind) },
          relocate: r.relocate || null,  // 未归组命中行保留迁移标注(筛选桶不丢历史)
          commonTags: { list: this.mTags(r), diff: false },
          commonCategory: { value: r.category || "", diff: false },
          sizeMismatch: false,
          // 跨组文件交叉标记恒 false: 单种子无组 key, 不存在跨组交叉(26-10-04-0107 D4)
          cross_group_conflict: false,
          members: [{ ...r, hit: true }],
        });
      }
      return kept;
    },
    /* 种子页(R1A, 原 R08 单种子视图升级): 数据源 = state.torrents 全量平铺数组(SEED_ITEM),
     * 每个种子独立过同一套筛选(与分组视图的"组内任一命中保留整组"语义不同: 这里逐种子判定);
     * 搜索命中 = 服务端裁决 searchHits(与辅种/追剧页同一套, 见 views.py::search_torrents 的
     * 匹配口径), 前端不持有文本匹配实现 —— 输入新词到响应返回之间沿用上一查询的命中集
     * (标准 search-as-you-type, 与 filteredGroups 同节奏); 待响应且命中集未落袋时命中门不生效
     * (_searchGateActive: 首词待响应窗不得把列表塌成 0 行); 仅负词/无命中服务端返回空 => 空列表。
     * facets(状态/标签/分类/站点/路径下拉)仍是纯客户端即时过滤(_memberPass), 与文本搜索叠加。
     * 排序独立(三态同分组表)。 */
    filteredTorrents() {
      const q = (this.searchQuery || "").trim();
      const hits = this.searchHits;
      const gate = this._searchGateActive(q);
      const out = [];
      for (const r of this.torrents) {
        if (!this._memberPass(r)) continue;
        if (gate && !hits.has(r.hash)) continue;
        /* !刻意**不复制**成 { ...r, hit }: 每条 74 个字段, 复制要经一遍响应式代理的 get 陷阱
         * (3000 条 = 22 万次), 实测**仅这一句就 68ms** —— 比整个窗口渲染还贵。
         * 顺带每轮少建 3000 个临时对象(种子页行已不做命中高亮, 见 26-10-07)。 */
        out.push(r);
      }
      const key = this.torrentSortKey;
      const dir = this.torrentSortDir;
      out.sort((a, b) => {
        const va = a[key];
        const vb = b[key];
        let r;
        if (typeof va === "string") r = (va || "").localeCompare(vb || "");
        else r = (va || 0) - (vb || 0);
        if (r === 0 && key !== "name") r = (a.name || "").localeCompare(b.name || "");
        return dir * r;
      });
      return out;
    },
    /* 三张主列表的空态文案 —— 每张表一行, 只负责给 listEmptyText 递自己的三个名词
     * (含**刻意保留**的分歧: 辅种页的搜索分支说「种子」、面筛分支说 l10nGroup,
     *  追剧页的空态是「暂无剧集可展示」)。给 <aq-empty> 的 :text —— 空态块 12 处已收敛为
     *  同一份组件(issue 26-10-20-2231), 文案共计一处: 改口径改本单点即可。 */
    groupsEmptyText() {
      return this.listEmptyText("种子", this.l10nGroup, `暂无${this.l10nGroup}`);
    },
    torrentsEmptyText() {
      return this.listEmptyText("种子", "种子", "暂无种子");
    },
    showsEmptyText() {
      return this.listEmptyText("剧集", "剧集", "暂无剧集可展示");
    },
  },
};
