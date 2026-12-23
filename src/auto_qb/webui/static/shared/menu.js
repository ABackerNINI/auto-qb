/* auto-qb WEB UI · 表头菜单 / 行右键菜单 / 展开收起
 *
 * app.js 按域拆分出的片段(2026-09-20)。约定与 config_editor.js / config_rules.js 同一范式:
 * 挂到 window.AQB_MENU, 由 app.js 末尾 app.mixin(window.AQB_MENU) 注入同一个 Vue 实例 ——
 * 方法体里的 this 仍是那个组件实例, 跨模块互调与拆分前完全等价。
 *
 * !本文件在 HTML 里必须排在 app.js **之前**(app.js 末尾要读 window.AQB_MENU);
 *   用到的列模型常量(TABLE_COLUMNS / MIN_COL_PX / STATE_RANK …)仍单点定义在 app.js 顶部。
 */
/* 次级菜单"移出后收起"的宽限时长(ms): 只用于让指针跨过父项与子面板之间的 4px 缝隙,
 * 与 --dur 无关 —— 太长会有"移开了还挂着"的粘滞感, 太短会进不去子面板。 */
const SUB_CLOSE_DELAY_MS = 180;

/* 打开目标文件夹: 超过这个时长还没拿到终态才亮 busy 条(<2s 完成全程零 toast)。
 * 与后端 shell_timeout(8s)无关 —— 这里只是"点了没反应"的用户感知阈值。 */
const OPEN_PATH_BUSY_AFTER_MS = 2000;

/* 列风格五维的中文标签表(计划 26-11-20-0009 S2): 只服务写链 headMenuStyle<Dim> 的 toast 回执
 * —— 菜单项可见文案与色样的单点在 ctx-menus.html(逐项手写, 不数据驱动), 值域单点 =
 * app.js COLSTYLE_ENUMS; 这里只是 dim/value -> 文案的查表, 不得长出第二份枚举或第二份菜单项集。 */
const CS_MENU_LABELS = {
  barstyle: { name: "进度条样式", opts: { skin: "跟随皮肤", plain: "常规条", led: "LED方块条" } },
  barramp: { name: "进度条颜色", opts: { status: "跟随状态", cool: "冷熟谱", theme: "主题谱", heat: "温度谱", rainbow: "彩虹谱" } },
  speedramp: { name: "速度色阶", opts: { current: "跟随现状", cool: "冷熟谱", theme: "主题谱", heat: "温度谱", rainbow: "彩虹谱", off: "关" } },
  numeric: { name: "数值色阶", opts: { off: "关", on: "开" } },
  units: { name: "单位色组", opts: { uniform: "统一", dim: "单位淡化", accent: "单位点缀", invert: "单位反转", family: "分族双色",
    "band-cool": "按档·冷熟", "band-heat": "按档·温度", "band-theme": "按档·主题" } },
};

window.AQB_MENU = {
  methods: {
    /* ---------------- 表头右键菜单(TBL-05): 按列操作 ----------------
     * 用户明确该菜单指的是"隐藏xxx"(隐藏**这一列**), 而不是笼统的列选择器;
     * 排序项直接从表头一键指定方向(与表头左键的三态循环互补)。
     */
    openHeadMenu(event, page, col) {
      event.preventDefault();
      this._markCtxSource(event);
      const pos = this._menuPos(event);
      /* S2(计划 26-11-20-0009)起表头菜单也挂五维 flyout(与行菜单共用 subMenu 两层状态):
       * 菜单开着时右键另一列表头 = visible true->true 的对象替换, "headMenu.visible" 关层
       * watcher 不触发 —— 不在这里清链, 旧 flyout 会原样挂进新菜单(subMenu 残留 = 新菜单
       * 直接展开着旧面板, subFlip/subTop 残留 = 钳位按旧父项位置算)。开层即收干净(keepSub
       * 先撤挂起收起, 与 state.js menu.visible 关层清链对偶); 行菜单 openMenu/openMemberMenu
       * 的同范式残留已按 issue 26-11-20-0321 同款补齐, 三处开层共用这一口径。 */
      this.keepSub();
      this.subMenu = "";
      this.subFlip = false;
      this.subTop = -6;
      this.headMenu = {
        visible: true,
        x: pos.x,
        y: pos.y,
        page,
        key: col.key,
        label: col.label,
        sortable: !!col.sortable,
        locked: !!col.locked,
      };
    },
    headMenuHide() {
      const m = this.headMenu;
      this.headMenu.visible = false;
      if (!m.page || !m.key) return;
      if (m.locked) {
        this.toast("该列必显", "info", null, { detail: `「${m.label}」承载展开/标识, 不可隐藏` });
        return;
      }
      this.toggleColumn(m.page, m.key);
      this.toast(`已隐藏「${m.label}」列`, "info", null, { detail: `右键表头或"列"按钮可恢复` });
    },
    headMenuSort(dir) {
      const m = this.headMenu;
      this.headMenu.visible = false;
      if (!m.sortable) return;
      /* 排序 scope 单点直传(m.page 已是列所属的表名)。曾写死 `m.page === "detail" ? "detail" :
       * undefined` —— 非 detail 回落"当前视图的表", HR 明细表(26-11-17-0059 W1(3) 接入右键面)
       * 的列键会写进主视图排序态(评审 major; 抽屉变体头同族隐患)。
       * 直传后: 经典表(gk/gd 形态)行为逐位不变 —— 右键面在哪个表 m.page 就是那个表, 与旧
       * "undefined -> VIEW_TABLE[viewMode]" 同解(表头在场 ⇒ 该表必是当前视图表; detail 特判
       * 被直传天然覆盖); dyn 表(dtSortState 面: hrDetail + 抽屉变体)走 dtSortSet 直设单点
       * (U3 先例: 04 卡片分段钮) —— 右键排序是"指定方向"语义, 不是三态循环, 不复用 setSort。 */
      const k = this._sortKeys(m.page);
      if (k.dyn) {
        this.dtSortSet(k.id, m.key, dir);
        return;
      }
      this[k.gk] = m.key;
      this[k.gd] = dir;
    },
    headMenuPicker() {
      const m = this.headMenu;
      this.headMenu.visible = false;
      // 在右键处就地展开完整列选择器(复用 openColMenuAt 的视口钳位)
      this.openColMenuAt({ clientX: m.x, clientY: m.y }, m.page);
    },
    /* FX-28: 时间点列(见 TIME_FMT_KEYS)的显示口径切换 —— 挂在**该列表头**右键菜单里,
     * 因为"怎么显示"是这一列的属性而非全局设置。新增可切换列: 往 TIME_FMT_KEYS +
     * TIME_FMT_DEFAULT 各加一条即可, 菜单与单元格按 key 自动生效。 */
    headMenuTimeFmt(mode) {
      const m = this.headMenu;
      this.headMenu.visible = false;
      if (!this.headTimeFmtAble()) return;
      if (this.timeFmt[m.key] === mode) return;   // 点当前值: 静默关闭(不给"已切换"的假反馈)
      this.timeFmt[m.key] = mode;                 // 整键替换属性(Vue 3 的响应式能接到)
      try {
        localStorage.setItem(TIME_FMT_STORE_KEY, JSON.stringify(this.timeFmt));
      } catch (e) {
        /* 隐私模式/配额满: 本轮仍生效, 只是刷新后回落默认 —— 偏好类写入失败不该打断操作 */
      }
      this.toast("时间口径已切换", "info", null, { detail: mode === "rel"
        ? `「${m.label}」改按相对时间显示(3天前)`
        : `「${m.label}」改按绝对时间显示(09-20 21:25)` });
    },
    /* 该列是否支持口径切换(模板 v-if 用; 常量在 app.js, 模板读不到顶层 const) */
    headTimeFmtAble() {
      return TIME_FMT_KEYS.indexOf(this.headMenu.key) >= 0;
    },
    /* ---------------- 列风格五维写链(计划 26-11-20-0009 S2, D12 radio flyout) ----------------
     * 表头菜单尾部五个维度项的 flyout radio 写链 —— 范式照抄 headMenuTimeFmt, 两处刻意差异:
     * 1. **不关菜单**: 五维是"挑完一维还有下一维"的调参面(headMenuTimeFmt 点完即关), 关了就得
     *    重右键五次; 菜单开着可连续切, 收起走既有路径(点空白/Esc/关层, state.js
     *    watch headMenu.visible 统一收 subMenu)。
     * 2. **不自己碰 localStorage**: setColStyle(colstyle.js) 是引擎写入口单点(校验 + 改
     *    state.colStyle + 落盘 + watch 派发 <html> data-cs-* 属性), 写链只调它。
     * 点当前值静默返回(不给"已切换"的假反馈, headMenuTimeFmt 同款); 勾选态判据模板直读
     * colStyle[dim](headMenuTimeFmt 读 timeFmt[key] 同范式, 菜单开着响应式跟手)。 */
    headMenuStyleBarstyle(value) {
      this._headMenuStyleSet("barstyle", value);
    },
    headMenuStyleBarramp(value) {
      this._headMenuStyleSet("barramp", value);
    },
    headMenuStyleSpeedramp(value) {
      this._headMenuStyleSet("speedramp", value);
    },
    headMenuStyleNumeric(value) {
      this._headMenuStyleSet("numeric", value);
    },
    headMenuStyleUnits(value) {
      this._headMenuStyleSet("units", value);
    },
    /* 五维共用写面。!下划线方法不对模板暴露(Vue 模板编译器不解析下划线前缀标识符) ——
     * 模板只调上面五个无下划线包装; 回执文案查表 CS_MENU_LABELS(文件顶部)。 */
    _headMenuStyleSet(dim, value) {
      if (this.colStyle[dim] === value) return;   // 点当前值: 静默(菜单保持开)
      if (!this.setColStyle(dim, value)) return;  // 非法 dim/value: 引擎静默拒绝(模板只产枚举值, 理论不可达)
      const lb = CS_MENU_LABELS[dim];
      this.toast(`${lb.name}已切换`, "info", null, { detail: `${lb.opts[value]}` });
    },
    /* 排序箭头已图标化(i-arrow-up/down sprite), 直接在模板按 sortKey/sortDir 渲染 */
    /* 表头横滚同步自计划 26-10-11-1722 P4 起收敛为 columns.js::syncHeadScroll(ev, page) 单点
     * (三个视图共用一份) —— 本文件不再持有 syncGroupHeadScroll。 */
    toggleExpand(key, event) {
      // 仅左键触发展开: 右键菜单不应连带展开明细(旧实现在 openMenu 里主动展开, 已移除)
      if (event && event.button !== 0) return;
      const next = this.expandedKey === key ? null : key;
      this.expandedKey = next;
      // 展开的组作为 Shift 多选默认起点(用户要求); 收起不改锚点(保留上一次起点)
      if (next) this.selAnchorGroup = next;
      this.menu.visible = false;
    },
    /* ---------------- CTX-02 触发源强调 ----------------
     * 右键菜单弹出期间把"是在操作谁"标出来(被点的行/按钮挂 .ctx-src)。
     * 用 DOM 标记而不是状态字段: 触发点分布在 组行/种子行/整集行/文件优先级单元格 以及
     * 若干按钮, 逐个加模板绑定既啰嗦又容易漏; 直接标记事件目标所在的行, 双 UI 模板零改动即生效。
     * 清理走 watch(menu.visible/filePrio.visible), 覆盖 Esc/点空白/执行动作全部关闭路径。
     */
    _markCtxSource(event) {
      this._clearCtxSource();
      const t = event && event.target;
      if (!t || typeof t.closest !== "function") return;
      const el = t.closest(".group-row, .member-row, .ep-row, .show-row, .tb-row, .ctx-anchor") || t;
      if (el && el.classList) el.classList.add("ctx-src");
    },
    _clearCtxSource() {
      document.querySelectorAll(".ctx-src").forEach((el) => el.classList.remove("ctx-src"));
    },
    /* ---------------- CTX-03 多选右键: 目标升级为整个选中集合 ----------------
     * 症状: 选中 N 行后右键, 菜单动作只作用于**被点的那一行**(用户报"多选时右键菜单应该对
     * 所有选择的种子生效, 当前仅对鼠标指向的种子生效")。
     * 语义: 被点的这一行**属于当前选中集合**时, 菜单升级为批量菜单(动作走 bulkAct / bulkDelete,
     * 与批量动作**同一条链路**); 不属于时保持原来的单种子/整组/整集菜单。
     *
     * !判据是"选中集合是否**等同于**这一行自身的范围", 不是"选中数 > 1":
     *   选中 1 个辅种 + 右键它自己       -> 等同   -> 普通组菜单("暂停整组"才是对的文案)
     *   选中 1 个辅种 + 右键它的成员行   -> 不等同 -> 批量菜单(否则文案说"该种子"、实际动整组)
     * 成员/集/剧行按 **some** 判"属于": 行可能只是**半选**(由组选择派生命中的, 见 selHashSet),
     * 那时它仍应被视为"在选中集合里", 否则用户右键自己刚选中的行却拿到单行菜单。
     */
    _ctxScopeKey(scope) {
      const g = [...(scope.groupKeys || [])].sort();
      const h = [...(scope.hashes || [])].sort();
      return g.join("\u0001") + "\u0002" + h.join("\u0001");
    },
    /* !C2(计划 26-10-10-2001 S3): 本判定**由作用域描述符派生**, 不再自己拆一遍选中集合 ——
     *   anchor 形态与 selection.js::_scopeResolve 的 anchor 描述同构:
     *     {kind:"group", id} / {kind:"member", id} / {kind:"episode"|"show", hashes}
     *   「集合范围」与「这一行范围」两侧都取自同一次解析, 于是变体与动作目标不会各算一套。 */
    _ctxMulti(anchor) {
      const sel = this._scopeResolve("sel");            // 选中集合(keys + hashes + closure)
      if (!sel.keys.length && !sel.hashes.length) return false;
      const a = this._scopeResolve("anchor", anchor);   // 被点的那一行的范围
      const inSel = a.keys.length
        ? a.keys.every((k) => this.selGroups.includes(k))
        : a.hashes.some((h) => sel.closure.has(h));
      if (!inSel) return false;
      // 集合与该行范围一致 = 只选中了它自己 -> 仍是单目标菜单(文案/项目集不该变成批量)
      return this._ctxScopeKey({ groupKeys: sel.keys, hashes: sel.hashes }) !==
        this._ctxScopeKey({ groupKeys: a.keys, hashes: a.hashes });
    },
    /* ---------------- 菜单作用域: 分支 + 目标种子数(计划 26-10-20-0145) ----------------
     * 菜单项文案统一成「动词 + 灰色 N 个种子」后, 三件事必须同源:
     *   (1) 菜单灰色后缀的 N; (2) 容器 data-count(e2e 挂点, D9); (3) toast 回执的 (N 个种子)。
     * 这里只做一件事: 把当前菜单状态翻成 **C1 锚点描述**, 交 selection.js::_scopeResolve 解析
     * (唯一作用域产出点, 不另立一套判据) —— 于是四支菜单的 N 与动作实际投递的目标集合恒等。
     *
     * !计数时机 = 打开时快照(D5): 菜单开层一律 `this.menu = {…}` 对象替换(state.js 的 watcher
     *   按对象替换重钳位同款), 渲染时求值即等价于"开层那一刻的选择态"; 菜单存活期间点行会先关
     *   菜单(见 onGroupClick/onMemberClick 的 menu.visible = false), 不存在选择态漂移。
     * !模板可见: 这两个方法名不得以 `_` 开头(Vue 模板编译器不解析下划线前缀标识符)。 */
    _ctxScope() {
      const m = this.menu || {};
      if (m.multi) return this._scopeResolve("sel");          // 批量: 整个选中集合
      if (m.episode) {
        return this._scopeResolve("anchor", {
          kind: "episode",
          hashes: m.episode.hashes || [],
        });
      }
      if (m.hash) return this._scopeResolve("anchor", { kind: "member", id: m.hash });
      return this._scopeResolve("anchor", { kind: "group", id: m.key });
    },
    /* 当前菜单作用对象的分支名(与注册表 CTX_BRANCHES 同一套词: multi/episode/member/group)
     * —— 容器 :data-kind 的取值, e2e 用它区分四支(文案统一后可见文案已趋同, D9);
     * 也是模板 v-for 的支名来源(ctxItems(ctxMenuKind()), 2026-10-22 起四支共用一条渲染骨架)。 */
    ctxMenuKind() {
      const m = this.menu || {};
      if (m.multi) return "multi";
      if (m.episode) return "episode";
      if (m.hash) return "member";
      return "group";
    },
    /* 当前菜单作用对象的**种子总数**(D3: 组/剧/批量全展开, 不按"目标条目数"计) */
    ctxSeedCount() {
      const d = this._ctxScope();
      return this._seedCountOf(d.keys, d.hashes);
    },
    openMenu(event, group) {
      event.preventDefault();
      this._markCtxSource(event);
      if (group.virtual) {
        // 虚拟行(未归组命中种子): 无真实组 key(组级路由会解析失败), 退化为该种子的单种子菜单
        // (清链在 openMemberMenu 里做, 这条委派路径同款覆盖)
        this.openMemberMenu(event, group.members[0]);
        return;
      }
      /* 菜单已开且 flyout 展开时右键另一行 = visible true->true 的对象替换, menu.visible
       * 关层 watcher 不触发 —— 与 openHeadMenu 同款开层清链(issue 26-11-20-0321):
       * keepSub 先撤挂起的收起计时器, 再清 subMenu/subFlip/subTop, 次序承重。 */
      this.keepSub();
      this.subMenu = "";
      this.subFlip = false;
      this.subTop = -6;
      // 仅弹菜单, **不展开明细**(用户需要看明细时自己左键点行)
      this.menu = {
        visible: true,
        ...this._menuPos(event),
        key: group.key,
        hash: null,
        multi: this._ctxMulti({ kind: "group", id: group.key }),
      };
    },
    openMemberMenu(event, member) {
      event.preventDefault();
      event.stopPropagation();
      this._markCtxSource(event);
      /* 与 openMenu / openHeadMenu 同款开层清链(issue 26-11-20-0321): true->true 重开
       * 时 watcher 不触发, 不清就把旧 flyout 和按旧父项算的钳位带进新菜单。 */
      this.keepSub();
      this.subMenu = "";
      this.subFlip = false;
      this.subTop = -6;
      this.menu = {
        visible: true,
        ...this._menuPos(event),
        key: null,
        hash: member.hash,
        multi: this._ctxMulti({ kind: "member", id: member.hash }),
      };
    },
    /* 抽屉右键菜单(R2 S3 计划 26-10-09-2219 · 2026-10-10 模板选择迁右键):
     * 用户动议「模板选择改为右键选择, 在对应的区域弹右键」—— 头部 .dt-select 下拉退役, 右键
     * 命中区域决定菜单目标页签: 命中合并双列(列头/列空白, data-dt-tab)取其列页签, 否则回落
     * 当前页签(W5 起无 data-dt-host 挂载宿主, 单栏正文恒回落当前页签)。菜单内容 = 该页签
     * 档位选项(带勾) + 分隔线 + 合并开关(仅种子详情形态)。种子详情与流量形态都可弹(流量
     * 形态只出流量档位选项, 无合并项)。对象整体替换(与三浮层同范式, state.js watch 按「对象替换」
     * 触发 _menuFitRefit 重钳位)。 */
    openDrawerMenu(event) {
      if (!this.drawer || !this.drawer.open) return;
      if (!this.drawerIsSeed && !this.drawerIsTraffic) return;
      /* 2026-10-14: 流量页签变体(13/14/15)移除后只剩经典一档 —— 该页签已无可挑模板, 模板菜单
       * 不弹(单选项菜单 = 半残 UI); 种子详情四页签恒有变体候选, 合并开关另计(dtMenuMergeOn)。 */
      var tab = this._drawerMenuTab(event);
      if (window.AQB_DRAWER_TPL_REG.choices(tab).length < 2 && !this.dtMenuMergeOn) return;
      event.preventDefault();
      this._markCtxSource(event);
      this.drawerMenu = {
        visible: true,
        ...this._menuPos(event),
        tab: tab,
      };
    },
    /* 右键命中区域 -> 目标页签: 变体宿主 data-dt-host 优先, 合并列 data-dt-tab 次之, 否则当前页签。
     * 2026-10-14: 流量变体(13/14/15)与图前/图后双宿主移除后, 宿主 id 恒等于页签名 ——
     * 原先的 `-(pre|post)` 去后缀改写随之退役(无宿主再用带后缀的 id)。
     * !2026-10-10 用户报「合并后右侧右键弹左列模板」: 合并双列的**列间 24px 间隙**与分栏两侧
     * 留白(drawer-split 居中封顶 2400, 宽屏两侧可各空出数百 px)都不属于任何 .dt-col 元素 ——
     * 命不中时若直接回落当前页签, x 明明在右半区却拿到(常为左列的)当前页签模板选项。正文区内
     * 补一道按指针 x 归列的兜底(见 _drawerMenuColByX); 页签栏/头部不在此限, 仍回落当前页签。 */
    _drawerMenuTab(event) {
      var el = event && event.target;
      if (el && el.closest) {
        var host = el.closest("[data-dt-host]");
        if (host) {
          var t = String(host.getAttribute("data-dt-host") || "");
          if (t) return t;
        }
        var col = el.closest("[data-dt-tab]");
        if (col) {
          var c = col.getAttribute("data-dt-tab");
          if (c) return c;
        }
        if (this.dtSplitOn && el.closest(".drawer-body")) {
          var byX = this._drawerMenuColByX(event);
          if (byX) return byX;
        }
      }
      return this._dtCurTab();
    },
    /* 合并双列: 按指针 x 归属列页签(只拦列间隙/分栏两侧留白这类「不落在列元素上」的命中)。
     * 只判水平 —— 列按渲染序排序, 取首个右缘不早于 x 的列; 落在最右列之右(右侧留白)取最右列,
     * 落在最左列之左取最左列(视觉上的「左右半区」语义)。无列(未合并/流量形态)返回 ""。
     * !W4 复核(计划 26-10-11-2106 改动面「若新架构下不再需要则退役」): **保留**。根因仍在 ——
     *   `.drawer-split` 的 `align-items:start`(列不互相撑高) + 居中封顶 2400 + 列间 24px gap
     *   三条几何事实与列的渲染技术无关(W5 起列内正文恒为 Vue 组件, 列容器 .dt-col 仍由
     *   drawer.html 渲染, 短列下方/间隙/两侧留白照旧不属于任何 .dt-col 元素); 退役它 = 右侧
     *   空白右键回落左列的 R6 回归复发(e2e「右列空白右键必须仍弹右列」守着这条)。 */
    _drawerMenuColByX(event) {
      var x = event && typeof event.clientX === "number" ? event.clientX : null;
      if (x === null || typeof document === "undefined") return "";
      var nodes = document.querySelectorAll(".drawer .drawer-split .dt-col[data-dt-tab]");
      if (!nodes.length) return "";
      var cols = Array.prototype.slice.call(nodes).sort(function (a, b) {
        return a.getBoundingClientRect().left - b.getBoundingClientRect().left;
      });
      var pick = cols[cols.length - 1];
      for (var i = 0; i < cols.length; i++) {
        if (x <= cols[i].getBoundingClientRect().right) {
          pick = cols[i];
          break;
        }
      }
      return pick.getAttribute("data-dt-tab") || "";
    },
    /* ---------------- FX-15 次级菜单(flyout) ----------------
     * 入口按"PT 日常高频"与"qB 通用能力"分层: 一级只放高频动作, 队列/TMM/超级做种/
     * 强制启动/分享率限制/复制族 一律进「更多操作」(原则已写入 memory-bank conventions.md)。
     * hover 与点击都能展开(键盘走 Enter/Space); 子面板按父项右缘判定是否需要向左翻。
     *
     * CTX-05 收起: 只靠 mouseenter 展开的话, 鼠标移到别的菜单项上子面板会一直挂着
     * (用户报"二级菜单在鼠标移出时不会消失")。收起挂在**父项**的 mouseleave 上 —— 子面板是
     * 父项的 DOM 后代, mouseleave 只在"指针离开父项**及其全部后代**"时触发, 所以
     * 父项 -> 面板 / 面板 -> 父项 都不会误收起, 面板上再挂一条 mouseleave 反而会在
     * "从面板回到父项"时把面板收掉(而父项不会再收一次 mouseenter)。面板自身只挂
     * mouseenter 撤销挂起的收起。
     * 延迟时长只为一件事: 让指针跨过父项与面板之间那 4px 缝隙(.ctx-sub 的
     * left: calc(100% + 4px))—— 同步收起会在过缝瞬间关掉面板, 表现为"鼠标进不去子面板"。
     */
    /* hostRef = 所在菜单容器的 ref 名(S2 参数化, 计划 26-11-20-0009, 见 _subFitViewport):
     * 行菜单调用点传 "ctxMenu"(旧值, 行为零变化), 表头菜单五维 flyout 传 "headMenuEl"。 */
    openSub(name, ev, hostRef) {
      /* 动态子面板展开即对齐最新目标(计划 26-10-31-0306 T6): 缓存刷新是异步且渲染只读缓存
       * (transfer_flow.js), 面板先按上次缓存显形、拉回后即时更新 —— 不阻塞展开, 失败保持旧值 */
      if (name === "transfer" && typeof this.transferTargetsReload === "function") this.transferTargetsReload();
      this.keepSub();
      this.subMenu = name;
      this.subTop = -6; /* 每次展开现算垂直位移, 先复位回 CSS 默认基准 */
      /* currentTarget 只在事件派发同步期内有效, 派发后再读(timer/rAF 里)已是 null
       * (hr.js hrPopEnter 同款纪律): 量测回调一律用这里同步捕获的锚点元素 */
      const anchor = ev && ev.currentTarget;
      this.subFlip = this._subOverflowsRight(anchor);
      /* 渲染后按**实测**尺寸复核水平方向并钳垂直方向(估宽只管首帧方向,
       * 精确收口在实测 + 二次收口; 机理同主菜单 _menuPos 估 + _menuFit 实测 + _menuFitRefit 收口) */
      this.$nextTick(() => this._subFitRefit(anchor, name, hostRef));
    },
    /* 子面板水平方向初判: .ctx-sub 锚在**父项右缘** + 4px 缝(left: calc(100% + 4px)),
     * 判据必须从父项右缘起算 —— 旧实现 _menuOverflowsRight(currentTarget, 200) 从父项
     * **左缘** + 200 估算, 少算一个父项宽(~190px): 主菜单右缘离视口 200~390px 时判
     * "不用翻", 子面板实际已整条探出视口右缘(用户报"二级菜单部分出现在屏幕外")。
     * 估宽 = min-width 196 + 内边距 12 ≈ 208(D17 收紧, 196 与四皮肤 .ctx-sub min-width 同源, 改宽度
     * 四处 components.css + 本处同步); 长名自然撑开的实际宽由 _subFitViewport / _subFitRefit 实测复核。 */
    _subOverflowsRight(anchor) {
      if (!anchor || !anchor.getBoundingClientRect) return false;
      const FIT = window.AQB_OVERLAY_FIT; /* 几何单点(issue 26-10-20-2231), 方法内取别名 */
      return FIT.probeRight(anchor.getBoundingClientRect().right, 208, 4);
    },
    /* 子面板展开后按实测尺寸重钳位(单次; 有界复核循环见 _subFitRefit)。子面板不能搬出父项
     * —— 它是父项的 DOM 后代(CTX-05 的 mouseleave 收起语义依赖这一点), 故钳位只做两件事:
     * 1) 水平: 实测宽复核 subFlip(估宽判错的两头都纠: 该翻没翻/不该翻翻了);
     * 2) 垂直: 理想顶 = 父项顶 - 6(.ctx-sub top 基准), 底越视口下缘则整体上移收进
     *    视口(顶再钳回上缘留白) —— 位移写成相对父项的 top 内联值, 不动 DOM 结构。
     * hostRef = 钳位锚的容器 ref 名(S2 参数化, 计划 26-11-20-0009): 子面板在**哪个菜单容器**
     * 里就查哪个 —— 行菜单传 "ctxMenu"(旧值, 行为逐位不变); 表头菜单的五维 flyout(S2)传
     * "headMenuEl"。写死 ctxMenu 时表头菜单的子面板查不到(.ctx-sub 不在其子树, host 为另一
     * 容器), 钳位静默早退 = 探出视口不收 —— 参数化是复用 openSub 族的硬前提(R1)。 */
    _subFitViewport(anchor, hostRef) {
      if (!anchor || !anchor.getBoundingClientRect) return;
      const FIT = window.AQB_OVERLAY_FIT; /* 几何单点(issue 26-10-20-2231), 方法内取别名 */
      const host = this.$refs[hostRef || "ctxMenu"];
      const el = host && host.querySelector ? host.querySelector(".ctx-sub") : null;
      if (!el) return; // 子面板已收起(v-if): 无可钳位
      const rect = anchor.getBoundingClientRect();
      if (!rect.width && !rect.height) return; // 锚点已脱离文档(整帧被换): 放弃
      const EDGE = FIT.EDGE; // 视口边缘留白(单点 overlay_fit.js)
      const GAP = 4;  // 与 .ctx-sub left/right 的 4px 缝同口径
      const w = el.offsetWidth, h = el.offsetHeight;
      const roomRight = !FIT.probeRight(rect.right, w, GAP, EDGE);
      const roomLeft = !FIT.probeLeft(rect.left, w, GAP, EDGE);
      if (!this.subFlip && !roomRight && roomLeft) this.subFlip = true;
      else if (this.subFlip && !roomLeft && roomRight) this.subFlip = false;
      /* 视口系理想顶 = 父项顶 - 6; 收进视口的最高顶 = vh - EDGE - h; 取小再钳回上缘,
       * 换算成相对父项的 top(CSS top 基准 = 父项顶)。不裁剪时结果恒为 -6 = CSS 默认。 */
      const want = FIT.clampAxis(rect.top - 6, h, window.innerHeight, EDGE);
      this.subTop = want - rect.top;
    },
    /* 子面板二次收口(复核循环形态同 _menuFitRefit, 触发源不同): 主菜单的 _menuFitRefit
     * 二次收口会在子面板单次 $nextTick 钳位**之后**再修正一次菜单 x/y(其首钳用的分数像素
     * 尺寸未落定, ~2px) —— 锚点(父项)随之移动, 子面板不跟随就溢出 vh-8 契约(issue
     * 26-11-13-0443: 首行右键悬停「更多操作」时末项「复制哈希」贴视口下缘被裁, 四皮肤一致;
     * instrument 实测钳位时刻 want=495 精确、主菜单 settle 搬移锚点后渲染底缘 893.95>893)。
     * 钳位回写后再排帧按**当前**锚点实测复核; 已对齐时复核幂等(不写回、不重排), 锚点若再动
     * 则最多再补两帧, 有界收敛。rAF 在后台页签不触发 —— 子面板只在可见页签展开, 无此场景。 */
    _subFitRefit(anchor, name, hostRef) {
      this._subFitViewport(anchor, hostRef);
      let retries = 2;
      const settle = () => {
        /* 只复核本轮展开的这个子面板: 已收起/已切到别的父项(本轮 rAF 挂起期间 openSub 又跑过)
         * 都作废 —— 否则会把新子面板按旧锚点误钳一帧(下一轮循环自纠, 但没必要付这一帧) */
        if (this.subMenu !== name) return;
        const flip = this.subFlip, top = this.subTop;
        this._subFitViewport(anchor, hostRef);
        if (flip !== this.subFlip || top !== this.subTop) {
          if (retries-- > 0) requestAnimationFrame(settle);
        }
      };
      requestAnimationFrame(settle);
    },
    /* 指针落在父项或子面板上: 撤销挂起的收起(子面板上不要再算 flip —— 锚点是父项不是面板) */
    keepSub() {
      if (this._subCloseTimer) {
        clearTimeout(this._subCloseTimer);
        this._subCloseTimer = 0;
      }
    },
    scheduleSubClose() {
      this.keepSub();
      this._subCloseTimer = setTimeout(() => {
        this._subCloseTimer = 0;
        this.subMenu = "";
      }, SUB_CLOSE_DELAY_MS);
    },
    toggleSub(name, ev, hostRef) {
      if (this.subMenu === name) {
        this.keepSub();   // 点开又点关: 撤销可能挂着的收起, 否则 180ms 后又被收一次
        this.subMenu = "";
        return;
      }
      this.openSub(name, ev, hostRef);
    },
    /* FX-14 / S1.2: 打开目标文件夹 —— 路径由**服务端**从自己的快照派生(/api/open-path),
     * 前端只传 kind + 标识: 后端绝不接受客户端传路径(防"任意文件执行"), 且只允许目录/单文件种子的文件。
     * R10-10: 单文件种子返回 `select: true`(打开所在目录并**定位选中**该文件) —— 文案随之区分,
     * 否则用户会以为"只是打开了文件夹"。
     * S1.2 两段式三态: POST 即时回 {queued, cmd_id} -> waitCmd 等 deferred 终态;
     *   <2s 完成全程零 toast; >2s 亮 busy 条; 终态先清定时器再归档 busy 另起结果条。
     * 按 kind+id 幂等闸: 过闸即占闸, 唯一复位点在最外层 finally —— POST 慢 / 2s timer /
     *   错误结算的空窗里连点都直接返回, 不新起第二条命令(dialogs_meta.js:7-15 纪律)。 */
    async openTargetPath(kind, id) {
      this.menu.visible = false;
      if (!id) return;
      const gate = `${kind}:${id}`;
      if (!this._openPathInflight) this._openPathInflight = new Set();
      if (this._openPathInflight.has(gate)) return;
      this._openPathInflight.add(gate);

      let busyTimer = 0;
      let busyRef = null;
      /* 两段式收口: 先清 2s 定时器(<2s 完成时绝不让 busy 冒出来), 再归档 busy 另起结果条 */
      const settle = async (toastKind, text, ms = null, detail) => {
        if (busyTimer) { clearTimeout(busyTimer); busyTimer = 0; }
        if (busyRef) {
          await this._settleRunningToast(busyRef, toastKind, text, ms, 900, detail);
          busyRef = null;
        } else if (text) {
          this.toast(text, toastKind, ms, { detail });
        }
      };
      const fail = async (msg) => {
        await settle("error", `打开目标文件夹失败: ${msg}`, null,
          `后端回执或请求失败: ${msg}；目标目录未打开，候选路径已复制到剪贴板备用。`);
        /* 兜底在 busy 结算**之后**: copyText 自带 toast, 先发会叠在结果条前面 */
        const path = this._openPathCandidate(kind, id);
        if (path) this.copyText(path, "目标路径");
      };
      try {
        busyTimer = setTimeout(() => {
          busyTimer = 0;
          if (!busyRef) busyRef = this._runningToast("打开目标文件夹…", "已向后端请求目标路径，稍后按回执另起结果条通知。");
        }, OPEN_PATH_BUSY_AFTER_MS);
        try {
          const r = await this.api("/api/open-path", {
            method: "POST",
            body: JSON.stringify(kind === "group" ? { kind: "group", key: id } : { kind: "torrent", hash: id }),
          });
          if (!r || !r.cmd_id) throw new Error("受理回执缺少 cmd_id");
          const res = await this.waitCmd(r.cmd_id);
          if (res.ok) {
            const truth = res.truth || {};
            const how = truth.select ? "已在文件夹中选中该文件" : "已打开目标文件夹";
            await settle("ok", `${how}: ${truth.opened}`, 3000, `后端已按 ${kind}=${id} 派生目标路径 ${truth.opened}，打开动作完成。`);
          } else {
            await fail(res.error || "执行失败");
          }
        } catch (e) {
          if (e.auth) {
            // 鉴权由统一收口处理(回登录): 不留假 busy, 也不叠第二条错误
            if (busyTimer) { clearTimeout(busyTimer); busyTimer = 0; }
            if (busyRef) await this._settleRunningToast(busyRef, "info", "", null, 900, "会话鉴权已失效，打开目标文件夹请求未送达；in-flight busy 条按中性信息结算。");
          } else {
            await fail(e.message || "网络异常");
          }
        }
      } finally {
        if (busyTimer) clearTimeout(busyTimer);
        this._openPathInflight.delete(gate);  // 唯一复位点
      }
    },
    /* 失败兜底复制的候选路径: 后端出于安全只收 kind+id, 目标路径取本地快照里与后端
     * 同款优先级(content_path > root_path > save_path), 复制不触执行链路故安全。 */
    _openPathCandidate(kind, id) {
      const pick = (m) => m && (m.content_path || m.root_path || m.save_path || m.download_path || "");
      if (kind === "group") {
        const g = this._findGroup ? this._findGroup(id) : null;
        const hashes = g ? (g.members || []).map((m) => m.hash) : [];
        for (const h of hashes) {
          const p = pick(this.memberByHash && this.memberByHash.get(h));
          if (p) return p;
        }
        return (g && (g.save_path || g.key)) || "";
      }
      return pick(this.memberByHash && this.memberByHash.get(id));
    },
  },
};
