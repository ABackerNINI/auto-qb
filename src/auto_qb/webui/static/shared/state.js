/* state.js — 根组件状态单点(data/computed/watch): 26-09-27 W2b 自 app.js 拆出。
 * WARN: 不是 app.mixin!经 app.js 的 `...window.AQB_STATE` 展开进**根组件选项** ——
 * 全局 mixin 会波及 hub-field 等组件实例(watch/mounted 双份执行), 根选项只命中根。
 * 成员逐行原样搬运, 语义与拆分前一致; 接线形态4.由 _scan_mixin_wiring 钉住。 */
/* 皮肤判定单点: URL 首段路径 == 皮肤目录名(static/<名>/index.html, 目录即 UI, 后端零注册表)。
 * 未识别段回落 atlas(如直接以 / 访问时的边缘路径)。加新 UI 在这里扩一档。 */
function _aqbDetectUi() {
  const seg = location.pathname.split("/")[1];
  return seg === "prism" ? "prism" : seg === "console" ? "console"
    : seg === "flux" ? "flux" : "atlas";
}

/* 界面切换下拉的选项表(单一语义模板参数化差异的数据面): 各套 UI 全列, 键序即菜单序。
 * 加新 UI = 这里加一档 + _aqbDetectUi 加一档判定, 模板零改动(旧「环形互切」已废, 2026-09-27)。
 * flux 图标复用 sprite 既有 i-spark(flux 不新增 symbol —— sprite 段四皮肤逐字相等, 守阵钉)。 */
const UI_HOME = {
  atlas: { icon: "#i-orbit", label: "星图", desc: "经典深色仪表盘" },
  prism: { icon: "#i-prism", label: "棱镜", desc: "工程仪器 · 五主题" },
  console: { icon: "#i-gauge", label: "控制台", desc: "Console Hub 仪表台" },
  flux: { icon: "#i-spark", label: "flux", desc: "glass 层叠 · 动效皮肤" },
};

window.AQB_STATE = {
  data() {
    return {
      token: "",  // 已验证通过的密钥(唯一可信身份); 仅 bootstrap 验证成功后提交
      l10nGroup: L10N_GROUP,  // FX-10: 模板里的业务名词(单点, 见文件顶部常量)
      pendingToken: "",  // 验证中的候选密钥(不参与渲染门控/请求头); 服务不可达时供"重试连接"复用
      tokenInput: "",
      authRequired: true,  // 遮罩唯一开关: 仅在密钥验证成功后置 false —— 与 token 赋值解耦, 防错误密钥瞬间主界面闪现
      authPending: false,  // 密钥验证中: 禁用提交、按钮显示"验证中…", 防重复提交
      authError: "",
      authErrorKind: "",   // "auth" = 密钥被拒(401); "unavailable" = 服务不可达(保留候选密钥供重试)
      // R10-01: 鉴权模式显式化 —— 旧实现把"有身份"与"有密钥串"绑死, 本机免鉴权时 token 为空串,
      // 于是进主界面后首个请求就被自己的守卫判成无凭证 -> 登出回密钥页("必须先输一次才进得去")。
      // 现在守卫一律看 authMode: "local" = 本机免鉴权(直接放行, 且不发空 Bearer), "token" = 密钥流程。
      authMode: "token",
      page: initialPage(),  // 顶层页面: "groups" | "settings"(持久化, 见 initialPage)
      // 单一语义模板的皮肤开关(26-09-27 收敛, plans/26-09-26-2233 W3): 各套 UI 共用 shared/tpl 一份分片,
      // 模板级差异只允许 `v-if="ui === '...'"` 条件块(带 ui-diff 注释, 守阵收集为活差异清单)。
      // 皮肤判定: URL 首段路径(目录即 UI); 2026-09-27 起第三套 console(控制台)并列, 未识别段回落 atlas。
      ui: _aqbDetectUi(),
      uiMenuOpen: false,  // 顶栏界面切换下拉的展开态(点空白/Esc 收起, 挂在 lifecycle.js 既有浮层关闭链)
      // 全局流量来源卡(计划 26-10-17-0339 S17/D15): provider 单选 + 工具状态区(五态) + 拉起/自启;
      // 工具控制面经 /api/traffic/monitor/* 代理; 表单「读后写」(工具 PUT /config 是全量覆盖)。
      // 方法域在 config_hub.js。
      tm: {
        loaded: false,
        loading: false,
        state: "not_running",   // 五态: ready / launching / launch_failed / not_running / not_installed
        reachable: false,
        enabled: false,         // 联动是否启用(由 provider 派生, 非独立配置键)
        error: "",
        retryS: 0,              // 拉起剩余超时 / 失败退避剩余(秒)
        toolUrl: "",
        tokenPath: "",
        version: "",
        pid: 0,
        dataDir: "",
        autostartRegistered: false,
        autostartError: "",      // 启动期自启注册失败原因(指针可选字段, 与 autoErr 的临时态分开)
        status: null,
        form: {},
        saving: false,
        saveMsg: "",
        saveErr: "",
        autoBusy: false,
        autoMsg: "",
        autoErr: "",
        relaunching: false,
        shutting: false,           // 「关闭工具」在途(保存 enabled=false -> 停工具 -> 轮询收敛)
        shutdownMsg: "",           // 关闭结果反馈(成功一句话)
        shutdownErr: "",           // 关闭失败原因(来源已保存但工具没停下等)
        claiming: false,           // 「以本安装重登记」在途(有界前台跑 claim 启动器, D4/D5)
        claimMsg: "",              // 重登记成功反馈(工具侧人话输出)
        claimErr: "",              // 重登记被拒/失败原因(工具侧输出原样转述)
        claimNote: null,           // 让位/被拒注记(deferred.json; D7 工具侧书写, auto-qb 只读展示)
        advancedOpen: false,    // 「工具参数(高级)」折叠态
        provider: "",           // 当前 traffic_source.provider(状态端点回显, 驱动 gtm-c++ 卡片)
        collectorBusy: "",      // gtm-c++ 采集服务动作在途(install/upgrade/uninstall)
        collectorMsg: "",       // gtm-c++ 采集服务动作回执
        collectorErr: "",       // gtm-c++ 采集服务动作失败原因
        importBusy: false,      // 从 GTM 导入历史日在途
        importMsg: "",          // 导入回执
        importErr: "",          // 导入失败原因
        // (有界轮询的代际守卫已随轮询骨架上提: polling.js 句柄表 _polls, 同名先停后起)
        pick: { open: false, loading: false, error: "", path: "", parent: "", dirs: [], name: "" },
      },
      groups: [],
      singles: [],            // 未归组种子(后端与 groups 同快照同门控回传, 供搜索兜底/总数回退)
      torrents: [],           // 种子页数据源: 全量种子平铺数组(SEED_ITEM, 与 groups 同门控回传)
      shows: { list: [], unrecognized: [] },  // 追剧视图(剧->季->集聚合, 与 groups 同门控回传)
      // 辅种页视图: groups(分组表) | torrents(单种子平铺) | shows(追剧); 列模型/列宽/排序独立, 筛选与搜索共用
      viewMode: initialViewMode(),
      status: {},
      // WARN: 轮询间隔不在这里 —— 见 computed.basePollMs(): 前端是服务端状态的**封顶**
      // (后端数据再快也要等下一轮轮询才可见), P1 落地后改成按种子量分档。
      // P0-0 埋点(排查用, 不参与渲染): 单次命令端到端耗时与单轮视图赋值耗时
      cmdStats: null,  // { cmdId, totalMs, waitMs, execMs } —— waitMs 排队等主循环, execMs 执行
      renderMs: 0,  // 单轮 refresh() 中"赋值 + 多选交集"的耗时(不含网络)
      /* FX-28: 各**时间点列**的显示口径 { 列key: "rel" | "abs" } —— 由该列表头右键菜单切换并持久化
       * (见 TIME_FMT_STORE_KEY); 键集合 = TIME_FMT_KEYS, 未登记的列不受影响 */
      timeFmt: loadTimeFmt(),
      /* 列风格引擎(计划 26-11-20-0009 S1/D4): 主种子表五维「列风格」选择 { barstyle, barramp,
       * speedramp, numeric, units } —— 键集合 = COLSTYLE_FIELDS, 值域/默认档/容错读在 app.js
       * COLSTYLE_* 单点; 表头右键菜单写链(S2)经 setColStyle 改这里并落盘, <html> 五枚 data-cs-*
       * 属性由 colstyle.js 同步单点跟随(见 watch.colStyle)。初值即存储真值(load 先于首渲染,
       * 无 FOUC, theme/timeFmt 同判据); 默认值 = 现状, 用户不选 = 零视觉变化。 */
      colStyle: loadColStyle(),
      /* 相对时间时钟(FX-27): 只喂"最近活动"这类相对时间显示(fmtRelTime), 30s 一跳 ——
       * 为什么必须有: 后端 last_activity 按分钟量化且只在**活动发生时**才变, 暂停的种子行对象
       * 长期不变 => Vue 不重渲染 => 相对值会永久停在渲染那一刻("刚刚"挂一整天)。粒度只到分钟,
       * 不必比 30s 更密(更密只会白付整表 patch, 与 P1-2 的窗口化成果相抵)。 */
      nowSec: Math.floor(Date.now() / 1000),
      pendingOps: {},  // P0-3 乐观 UI: hash -> { patch, prev, ts }, 见 isPending/applyOptimistic
      /* 本轮 /api/state 的**真值快照**: hash -> { 补丁键: 服务端原始值 }。
       * 判"真值是否已对齐"必须比这个, 不能比行上的当前值 —— 见 _snapshotTruth。 */
      truthSnapshot: null,
      /* P0-3 组行乐观: 组 key -> { primary, ts }。与 pendingOps 同一套语义, 但**只存"结果"**
       * 不存 prev —— 组对象是 decoratedGroups 的**拷贝**(非响应式), 直接改 g.status 不会触发
       * 重渲染, 所以补丁走这个响应式覆盖表, 由 groupPrimary(g) 现问现用; 回滚 = 删掉覆盖,
       * 真值本来就没被改过(比成员行的 prev 回滚更不容易留假状态)。 */
      pendingGroupOps: {},
      /* 站点 chip 图标槽: 命令结果图标(计划 26-10-19-2206 D1/D10 —— 站点问题已改走 chip 底色,
       * 图标通道只剩这一种)。hash -> { kind, msg, until }。
       * kind ∈ pending / ok / warn / error(图标与颜色见 commands.js ALERT_ICON)。
       * !必须挂在 hash 键 map 上, **不能挂在行对象上**: 服务端每次发布都是新 dict,
       *   行对象一换图标就丢(R4)。
       * 写入口单点 = commands.js::setRowIcon(每 hash 一个定时器, 覆盖时清旧定时器);
       * until = 0 表示不自动过期(进行中, 由回执改写)。 */
      alertIcons: {},
      // P1-2 行窗口化(常量与原理见文件顶部 ROW_WIN_* 注释)
      rowWin: true,          // 总开关(诊断用): 关掉即全量渲染。窗口的"退避"不走这里 ——
                             // 展开分组/行数不足阈值时由 _rowWindow 直接返回 inactive(见其注释)
      _winScrollY: 0,        // 最近一次窗口滚动位置(rAF 合帧写入; 响应式 -> 触发窗口重算)
      _winViewH: 0,          // 视口高度
      _winResize: 0,         // resize 计数(签名里带上它, 让窗口/列宽变化后重算)
      // 实测行高**均值**(未量过的行的兜底值; 逐行真值在 _rowHs); 响应式 —— 变了要重排窗口
      _rowH: { torrent: 0, group: 0, member: 0 },
      _rowHVer: 0,       // 行高表版本: 每量到新高度就 +1, 触发窗口重算(逐行真值是非响应式的)
      expandedKey: null,
      // 展开态的**跨视图记忆**(切走收进桶 / 切回还回去, 见 stashExpandState·restoreExpandState):
      // 只有分组(单键)与追剧(剧键列表 + 集键)两个视图有展开态; 种子视图没有展开概念, 不占桶。
      // 纯内存 —— 刷新后不还原(展开是临时意图, 与 page/view 这类"停在哪"的意图不同, 不落盘)。
      expandMemo: { groups: null, shows: null },
      // 排序: 默认 = 组内最近添加时间降序(见 DEFAULT_SORT); 点击列头按 降序->升序->恢复默认 三态循环
      sortKey: DEFAULT_SORT.key,
      sortDir: DEFAULT_SORT.dir,
      // 展开明细表排序(与三视图正交, 三个视图的明细共用): 空键 = 后端原序
      detailSortKey: "",
      detailSortDir: -1,
      // 单种子视图独立排序键(与分组表互不干扰, 同三态语义)
      torrentSortKey: DEFAULT_SORT.key,
      torrentSortDir: DEFAULT_SORT.dir,
      // 追剧视图: 默认按最近动静降序(后端同序); 剧展开列表与集明细展开键(Vue 内存态)
      showSortKey: "latest",
      showSortDir: -1,
      // 详情面板四页签的排序: 自 2026-10-14(经典渲染链移除)起**全部走变体表的 dyn 排序**
      // (dtSortState 映射, 按 table-id 通用存取 —— 见 sort.js 的 dyn 分支), 不再每表两个字段。
      expandedShows: [],
      expandedShowEp: null,
      unrecognizedOpen: false,  // 未识别折叠区展开态(追剧视图)
      // 列选择器的列定义不再各存一份: 计划 26-10-11-1722 P4 起按表注册表 TABLE_DEFS 派生
      // (columns.js computed `tableDefs`), 四段硬编码标题 + v-for 收敛为一段。
      // 底部详情抽屉(R1B): 各 tab 数据与加载态; 页签轮询句柄随骨架挂 _polls["drawer"](非响应式)
      // kind(2026-10-04 双形态): "seed" = 种子详情(五页签) / "traffic" = qB 口径流量图(全局/分组,
      //   scope 记挂点); 两形态共用同一抽屉壳与同一拖拽高度(drawerHeightPx) —— 原模态弹层已并入。
      drawer: {
        open: false, hash: "", tab: "general", loading: false, error: "",
        detail: null, trackers: [], files: [], peers: { peers: [] },
        trackersLoading: false, filesLoading: false, peersLoading: false,
        // FX-29 切换目标期的遮罩态: 保留旧内容撑住面板几何, 遮罩盖住旧值防误读, 新数据到手才撤
        switching: false,
        kind: "seed", scope: "",  // scope ∈ "" | "global" | "group"(kind === "traffic" 时有效)
      },
      drawerLastTab: initialDrawerTab(),  // 记住上次停留的 tab(跨种子打开 + 刷新保持); 见 initialDrawerTab()
      // 面板高度记忆(W3 方案A): 用户拖拽调高后的 px; null = 未拖拽过, 走 CSS 默认上限 42vh。
      // D1 拍板: 首屏默认关闭(drawer.open 初值 false 不回读 drawerOpen 键), 高度记忆仍生效
      drawerHeightPx: initialDrawerHeight(),
      // 详情面板模板选择(plan 26-10-06-0838 S1, P-01 初装全 classic): 按页签记模板 id;
      // 读侧白名单在核心层 readSel, 脏值/缺失/写失败一律回落 classic —— 字段必须显式建(vue-reactivity 坑)
      drawerTplSel: initialDrawerTpl(),
      /* 变体表格体 Teleport 锚代数(计划 26-10-12-0527 U1, D1 桥): tableId -> { gen, on }。
       * gen **单调自增**(挂载机械每见一次锚 +1, 永不回落): :key 含 gen, 宿主重建后锚是新
       * 元素, Teleport 必须重挂进当前锚 —— 不重挂会残留进游离节点; 若 gen 回落(卸载清零
       * 再挂回 1), :key 净零变化会让 Vue 原地补丁、内容写进游离旧锚(e2e 路径C 实测)。
       * on = 锚当前在 DOM(v-if 口径): 卸载置 false 摘内容, 防死锚泄漏。 */
      dtBridge: {},
      /* 变体表格体排序状态(按 table-id 通用存取, sort.js dyn 分支消费):
       * tableId -> { key, dir }。经典表不走这里(各自 data 字段, 描述符 sort.gk 指名)。 */
      dtSortState: {},
      // 页签合并开关(R2 计划 26-10-09-2219 S2 · R3 名单模型): "off" | "on"。开启且宽度门内时
      // 页签栏收敛为两对合并页签[常规&内容][Tracker&用户], 正文双列并排(列组按当前页签所属对)。
      // 抽屉级布局意图, 不随页签/种子/开关面板丢失; 独立于 drawerTplSel(模板选择 × 合并两个
      // 自由度解耦)。读侧白名单同族: 脏值一律回落 "off"; R2 旧值 gc/tp 迁移为 "on"。
      // 生效还受宽度门约束(dtSplitOn/dtMergeTabsOn 单点判据)。
      drawerMerge: initialDrawerMerge(),
      // 视口宽回写(核心层 resize 防抖 150ms): 门是暂态遮蔽 —— 缩窗过门双列回落单栏(标志不动),
      // 拉宽自动恢复。显式建字段供 dtSplitOn computed 响应式消费。
      dtWinW: typeof window !== "undefined" ? window.innerWidth : 0,
      // 抽屉右键菜单(R2 S3 · 2026-10-10 模板选择迁右键): 正文/页签栏 @contextmenu 入口;
      // 菜单 = 目标页签(右键命中区域)模板选项 + 合并开关(仅种子详情形态)。tab 显式建字段
      // (undefined 是非响应式盲区, 呼应 vue-reactivity 静默坑; openDrawerMenu 整体替换时落真值)
      drawerMenu: { visible: false, x: 0, y: 0, tab: "" },
      // 列状态双轨(plan 26-09-21-1551): 意图态(唯一持久化对象)与生效态(易变, 绝不落盘)分开
      colHidden: initialColState.hidden,  // 意图: {page: [列key]}
      colOrder: initialColState.order,    // 意图: {page: [列key]} (TBL-05 表头拖动重排; 空 = 定义顺序)
      colW: initialColState.w,            // 意图: {page: null | {列key: "Npx"}} —— null/缺失 = 全自动页
      colWidths: initialEffectiveWidths,  // 生效: 固化页 = 意图, 全自动页 = recomputeEffective 现算
      colMenuOpen: false,                 // 列选择器弹层开关
      colMenuAt: null,                    // 列选择器 fixed 锚点(表头右键路径 {x,y,mh}; null = 按钮路径走 CSS 定位)
      colDrag: null,                      // 表头拖动重排进行中(TBL-05): {page, key, idx, x} — idx=可视列插入边界, x=指示线位置
      // FX-25: 拖动虚影(跟随光标的列名胶囊)。刻意不用 HTML5 draggable 的原生拖影 —— 它会与
      // "点击排序"与"列宽拖拽"互相干扰; 自绘虚影与现有 mousedown 阈值手势完全解耦。
      colGhost: null,                     // {label, x, y} | null
      menu: { visible: false, x: 0, y: 0, key: null, hash: null, multi: false },
      // R2 跳检菜单开关(计划 26-10-02-1955 W1, 默认 false = fail-closed): 字段必须显式建
      // (v-if 对 undefined 恰好也隐藏, 但 undefined 是非响应式盲区, 呼应 vue-reactivity 静默坑);
      // 登录后 loadWebFlags 从 /api/webui/flags 取真值, 设置页保存配置后同步刷新(免重登)。
      // qb_traffic_enabled(P5a, plan 26-10-03-0946 §07): qB 口径流量图入口旗标, 同一 fail-closed 口径
      // relocate_enabled(计划 26-11-07-1300 R6a): 整组迁移入口旗标(relocate.enabled, /api/webui/flags
      //   下发), 同一 fail-closed 口径 —— false 时设定位置对话框不出「整组迁移已启用」提示
      // ctx_menu(计划 26-10-20-0024 W2): 行右键菜单四支用户布局(web.ctx_menu 原样下发;
      //   null = 默认布局 = 注册表定义序, 零漂移); 菜单渲染消费面在 shared/ctx_menu.js)
      flags: { skip_check_menu: false, qb_traffic_enabled: false, relocate_enabled: false, ctx_menu: null },
      // issue 26-11-11-0633: flags 是否成功取到过(/api/webui/flags 至少一次成功)。
      // false = "未取到"(boot 期请求失败或在途) —— 惰性补拉(ensureWebFlags)的闸与入口侧
      // "没取到 != 没启用"的判据读它; true 后惰性补拉停止(真未启用不再重复探测)。
      // fail-closed 语义不变: 未取到时 flags 恒 false/null。显式建字段(同上, 防非响应式盲区)。
      flagsLoaded: false,
      // FX-15: 右键菜单的次级菜单(flyout)展开态与翻转态 —— 一级只有一个「更多操作」子面板,
      // 队列/TMM/超级做种/强制启动/分享率限制/复制族 都在它里面(见 conventions/webui.md)
      // S2(计划 26-11-20-0009)起表头菜单的五维 flyout 也走这一组两层状态(D12 不加第三层):
      // 面板名仍单值互斥, 同一时刻全页面至多开一个子面板(行菜单/表头菜单共用一套收起链)
      subMenu: "",        // "" | "advanced" | "transfer"(「转移到」动态子面板, 计划 26-10-31-0306 T6) | "quickmark"(「标识」动态子面板, S3 计划 26-12-16-0230)
                          // | "cs-*"(列风格五维 flyout: cs-barstyle/cs-barramp/cs-speedramp/cs-numeric/cs-units)
      subFlip: false,     // 子面板向左翻(父项靠右, 右展会伸出视口)
      // 子面板垂直位移(相对父项顶的 top 内联值, px): 子面板高(~12 项 ≈ 440px)锚在父项顶
      // - 6px, 父项靠视口下部时底会整段探出屏幕外 —— openSub 展开后实测上移收进视口
      // (menu.js _subFitViewport); 不裁剪时恒为 -6 = .ctx-sub 的 CSS 默认 top
      subTop: -6,
      // CTX-05: 移出后延迟收起的定时器句柄(0 = 无挂起); 延迟只用于跨过父项与子面板之间的缝隙
      _subCloseTimer: 0,
      // 表头右键菜单(TBL-05): 针对**该列**的操作 —— 隐藏「列名」(隐藏单列)/升序/降序/打开列选择器
      headMenu: { visible: false, x: 0, y: 0, page: "", key: "", label: "", sortable: false, locked: false },
      // 内容页签文件优先级小菜单(复用 .ctx-menu 视觉): 锚定单元格, 视口吸附; index = 文件在种子内的原始下标
      filePrio: { visible: false, x: 0, y: 0, index: -1 },
      serviceDown: false,  // 服务不可达(程序退出): 显示全局横幅, 轮询继续以便恢复后自动接上
      pollFails: 0,        // 连续失败次数(轮询退避: 2s->4s->8s->15s 上限)
      // (主轮轮询句柄 pollTimer 已随轮询骨架上提: polling.js 句柄表 _polls["main"])
      // S6/D11(plan 26-12-05-0050): 每个视图各记一枚游标(服务端 rid), 互不覆盖;
      // null = 该视图尚未取到/已重置(强制全量)。对外的 lastRid 是下列 computed 代理,
      // 读写恒落在当前 viewMode 这一格 —— 轮询请求串/采纳守卫/窗口签名无需改口径。
      lastRids: { torrents: null, groups: null, shows: null },
      // S3 version-reload 自愈基线(polling.js _versionSelfHeal 读写): 本页 incarnation 首见的
      // 服务端包版本; null = 尚未记基线。初值必须在 data(): Vue3 生产构建对 methods 里的非函数
      // 条目静默跳过(polling.js 里声明恒无效), 下划线字段先例 _searchRefreshAt(下方搜索域)。
      _versionSeen: null,
      searchQuery: "",       // 搜索关键字
      searchHits: new Set(),  // 命中种子 hash 集合(服务端匹配裁决: 名字/站点/分类/路径/标签/文件)
      searchUncovered: [],    // 未归组的命中种子(分组未启用/文件列表不可读), 以虚拟行兜底展示
      searchBuilding: false,  // 文件索引构建中(增量限流可能多轮, 需稍后重查)
      searchNegativeOnly: false,  // 查询只含排除词(无正判据, 服务端返回空, 前端据此提示)
      searchError: "",        // 搜索请求失败提示(不再静默)
      searchPending: false,   // 搜索待响应(防抖武装起/请求在途, 落袋或复位即翻回): 待响应期空命中集不得接管列表
      searchTimer: null,      // 输入防抖定时器(只负责「停手 400ms 后再发一次搜索」)
      // 搜索自动刷新(plan 26-11-03-0120): 服务端 search_rev 一变(增删/名称/分类/路径/标签),
      // 前端在下一轮 /api/state 发现落后就静默重查一次, 整集替换命中集, 不塌列表、不闪全列表。
      searchRevApplied: -1,   // 已落袋结果对应的服务端 search_rev(-1 = 尚无结果)
      searchRefreshNotice: false,  // 「结果已更新(+N)」提示可见(3s 窗口, 查询变更/清空/切视图/手动搜索即收)
      searchRefreshDelta: 0,       // 窗口内累计新增命中数(按 hash 去重, 以窗口起点命中集为基准)
      _searchRefreshAt: 0,         // 最近一次静默重查时刻(冷却锚点; 下划线字段不进模板代理)
      _searchRefreshBusy: false,   // 静默重查在途(防重入; 与 searchPending 分开, 后者只代表手动搜索)
      _searchRefreshTimer: null,   // 索引构建续查定时器(与输入防抖 searchTimer 分开, 互不取消)
      _searchHintTimer: null,      // 提示消失定时器(每轮刷新重新计时)
      _searchHintBase: null,       // 提示窗口起点的命中 hash 集(窗口内累计计数不重复)
      searchHelpOpen: false,  // 搜索语法浮卡开合(计划 26-09-28-0201 方案A; 临时浮层, 点空白/Esc/导航收起)
      kindFilter: "",         // 状态筛选(seeding/downloading/... ; 空 = 不筛选)
      // 多选筛选(组内任一成员命中任一选中值即保留该组; 同一筛选器内多选为"或")
      // pathFilter 与其它筛选器同形(数组多选) —— 各筛选器共用一份 filterDefs 与渲染模板
      pathFilter: [],
      tagFilter: [],
      categoryFilter: [],
      siteFilter: [],
      hrFilter: [],          // H&R 筛选(不能删/考核未通过/可删/疑似辅种; 与其它多选筛选器同形, 口径见 _hrBuckets)
      hrSrcFilter: [],       // HR 来源筛选(在线核实/本地兜底/策略; 口径见 hr.js hrSrcOptions)
      // 迁移状态筛选(plan 26-11-04-1042 P1): 与路径筛**维度独立** —— 路径筛匹配面 = 位置集
      // (save_path + 进行中三态 src/dst, 单点 decorate.js::_pathPositions, R3 D17);
      // 本筛选只读 relocate 标注(moving/pending_finalize/failed/有过迁移; 口径见 decorate.js _relocateBuckets)
      relocateFilter: [],
      filterMenu: "",         // 当前展开的筛选弹层: "" | "tag" | "category" | "site" | "hr" | "hr-src" | "relocate" | "path"
      popFlip: false,         // 筛选弹层视口翻转(锚点靠右时改为右对齐, 避免伸出屏幕)
      colFlip: false,         // 列选择器弹层视口翻转(同上)
      toasts: [],             // 站内提示条(替代 alert)
      modal: {                // 站内确认/输入框(替代 confirm/prompt); 结构见 _modalInit
        visible: false, title: "", body: "", okText: "", cancelText: "",
        danger: false, input: false, value: "", placeholder: "",
        dlg: null,              // structured 框视图模型, 与 _modalInit 对齐(模板根 v-if 按此短路)
      },
      _toastSeq: 0,           // 提示条自增 id
      // 通知(会话内环形缓冲, WEBUI 通知 S1 数据层; 收集钩子在 ui_feedback.js):
      // error/timeout 类 toast **发出即收**(不是退场时收 —— auth.js 登录/重连的 this.toasts = []
      // 整表清空绕过 _dropToast, 退场钩子会漏)。纯内存不持久化(零 localStorage / 不进 state_file);
      // auth 清 toasts 不清历史 —— 历史跨重连存活(既定设计)。面板 UI 与后端条目合并是后续步骤。
      _errHistory: [],        // 新在上; 条目 { id, seq, ts, kind, title, detail, src, source }, source: 'toast' | 'backend'
      _errSeq: 0,             // toast 条目自增序号(展示排序兜底; 后端条目用后端环的 seq)
      _errUnread: 0,          // 面板关闭期新增的错误数(徽标); 打开面板时清零(见下方 watch.errPanelOpen)
      errPanelOpen: false,    // 通知面板开合(S4b: chip/搜索/展开/水位/确认全部接上)
      /* 面板交互态(S4b): 纯会话内视图态 —— 禁止进 persistUiPage / config PUT /
       * localStorage / sessionStorage / state_file 任何写入面, 刷新即失。 */
      _ntFilter: "all",       // chip: all | error | warn | info
      _ntQuery: "",           // 搜索关键词(匹配 title/detail/src)
      _ntOpen: {},            // 展开行 id -> true
      _ntConfirm: false,      // 清空二次确认可见
      _ntWatermarkIds: null,  // 开面板时的 id 快照(Set); 关面板清空, 再开重记
      _modalResolve: null,    // 模态 Promise 的 resolve(单例, 关闭时结算)
      _colAlignCss: "",       // 已注入的列对齐 CSS(值未变不重写 <style>)
      _headH: 0,              // 顶栏+状态条实测高度(写 :root --head-h, 供左栏吸顶定位; 含批量段, FIX-06)
      // P1-3 顶栏尺寸观察器: 元素引用 / 观察器 / rAF 句柄(字段名避开同名方法 _headEl)
      _headObsEl: null,
      _headObs: null,
      _headRaf: 0,
      // 多选(分组表/明细表): Ctrl/Cmd+点击切换, Shift+点击锚点范围; 普通点击行为不变(组=展开)
      // 双向联动(2026-10-09, 取代 FX-11 互斥): 组选中 <=> 该组成员全选 —— 两者可同时非空,
      // 写入口单点在 selection.js 的 _selAddGroup/_selDropGroup/_selSyncGroups。
      selGroups: [],          // 选中组 key(其成员必在 selMembers 内)
      selMembers: [],         // 选中成员 hash(含"组选中"带来的那部分)
      // 键盘光标行(计划 26-09-28-0354 W2; 26-09-30 方案 B 起鼠标点击同样落光标 —— 键鼠衔接):
      // {kind, id} —— kind ∈ group|torrent|show|ep, 按身份不按下标(轮询整表替换/排序后由
      // _kbMove 按身份重定位); 视觉为虚线描边, 与选中底色是两套语义, 不合并(0822 §04)
      kbCursor: null,
      // 键盘快捷键 W6(计划 26-09-28-0354): 帮助浮层 + 设置页自定义面板/录制器(方法在 shortcuts.js)
      kbHelpOpen: false,      // ? 帮助浮层(只读速查, Shift+Slash 打开; Esc/导航关闭 —— 归退栈链)
      kbFullOpen: false,      // 键位编辑全屏覆盖层(2026-11-03 改版: WebUI 卡折叠块的「展开」态,
                              // hrsOpen 同款先例; 不持久化, 进 webui 分区回折叠 —— hubGo 复位)
      kbDraft: null,          // 面板工作副本 {schema_version, template, overrides}(null = 未初始化)
      kbSaved: null,          // 最近一次保存的服务端真值副本(面板脏检测基准)
      kbRecId: "",            // 正在录制的 action id("" = 不在录制态)
      kbConflict: null,       // 录制冲突待决 {id, serial, other, otherLabel}(三选一: 交换/覆盖/取消)
      kbKeysLoading: false,   // 面板打开/重载时拉取服务端真值中
      kbKeysLoadFailed: false, // 最近一次面板装载失败(R5#235): 失败时 kbSaved/kbDraft 落在默认表上,
                              // 此时保存会以「默认+本次改动」整份覆盖服务端, 静默丢掉其它浏览器
                              // 已保存的 overrides —— 置位后保存钮禁用, 「重新加载」成功即复位
      kbKeysRev: 0,           // 键位真值代次(计划 26-11-12-0344 S3/S4): 键位草稿源 AQB_KEYS 适配器
                              // 快照非响应式, 常驻键帽面(顶栏/页签徽标)的取数方法在渲染期读本字段
                              // 注册依赖 —— 适配器每次变更(重载/试用/保存/回滚)由变更点 +1, 触发
                              // 这些面重渲染重取(改绑即时跟随; 只做通知, 不碰键位行为)
      // 行右键菜单定制面板(计划 26-10-20-0024 W4; 方法在 ctx_menu_custom.js): 草稿不在前端
      // 另存 —— 每次编辑整对象替换写回 cfg.tree.web.ctx_menu(cfgDirty 自动接管脏标记, 保存走
      // 全局 cfgSave), 本处只放面板**视图态**(当前 tab / 拖拽中的行), 不持久化。
      ctxCust: {
        branch: "member",     // 当前编辑的支(multi|episode|member|group; D15 tab 切换)
        drag: null,           // 拖拽源 { branch, level, idx, id }; null = 无拖拽
        over: null,           // 拖拽悬停落点 { level, idx }; null = 未落在行上
        open: false,          // 布局编辑体展开态(2026-11-03 起默认折叠, 运行日志同款; 不持久化,
                              // 进 webui 分区回折叠 —— cmPanelEnter 复位)
      },
      // 种子转移目标编辑器(计划 26-10-31-0306 W1/T5; 方法在 transfer_targets.js): 与 ctxCust
      // 同款 —— 编辑直接落在 cfg.tree.config.web.transfer(整对象替换写回, 脏标记/保存/放弃全走
      // 全局 actbar), 本处只放**视图态**(展开编辑器的目标下标 / 测试连接回执), 不持久化。
      trTgt: {
        edit: -1,       // 展开编辑器的目标下标; -1 = 全部收起
        test: null,     // 最近一次「测试连接」回执 { name, ok, text }; null = 无
        testing: "",    // 正在测试的目标名("" = 空闲; 防重复点击)
      },
      // WEBUI 视觉标识映射编辑器(计划 26-12-16-0230 S1; 方法在 visual_markers.js): 与 trTgt 同款 ——
      // 编辑直接落 cfg.tree.config.web.visual_markers(整对象替换写回, 脏标记/保存/放弃全走全局
      // actbar), 本处只放**视图态**(展开编辑器/拖拽中/悬停落点), 不持久化也不进 localStorage。
      vmk: {
        edit: -1,       // 展开编辑器的条目下标; -1 = 全部收起
        drag: null,     // 拖拽中的条目下标(null = 无拖拽)
        over: null,     // 拖拽悬停落点下标(null = 未落在行上)
      },
      // WEBUI 视觉标识渲染引擎(计划 26-12-16-0230 S2; 方法在 visual_markers_render.js):
      // vmkMap = 读侧缓存(登录后/本机免鉴权入页/设置页保存后 vmkMapReload 拉 GET /api/config +
      // /api/config/schema 编译后整份替换; 渲染只读这里, 与 trTargets 同款)。未加载/失败 = 空映射 = 零视觉变化。
      vmkMap: { sig: "", items: [] },
      // 多标识呈现偏好(single|band; localStorage["autoqb.ui.vmkRender"] 镜像, 默认 single 保守档;
      // 初值取 AQB_VMK_RENDER_PREF.get(), 与 html[data-vmk-render] 同源)
      vmkRender: window.AQB_VMK_RENDER_PREF ? window.AQB_VMK_RENDER_PREF.get() : "single",
      // 种子转移目标缓存(计划 26-10-31-0306 T6; 方法在 transfer_flow.js): 菜单「转移到」
      // 子项的读侧 —— GET /api/config 的 web.transfer.targets 原样缓存(整表替换), 登录后/
      // 设置页保存后/展开子面板时刷新(transferTargetsReload), 渲染只读这里不另拉。
      trTargets: [],
      // 区间起点(anchor)三字段(计划 26-10-02-0608 方案 B 起与光标同属键鼠统一模型):
      // 由鼠标普通/Ctrl(Cmd)点击或键盘 Shift 手势原点落定(落起点 ≠ 选中, 只写这里);
      // **Shift 扩展期间不更新**(便于同一起点多次扩段)。解析/写入单点在 selection.js
      // (_selAnchor 兜底链: 显式锚点 -> 当前光标 -> [group: 展开的组] -> 列表首行 / _selSetAnchor)
      selAnchorGroup: null,   // 分组表 Shift 锚点(组 key)
      selAnchorMember: null,  // 明细表/平铺种子表 Shift 锚点(成员 hash)
      selAnchorUnit: null,    // FX-12: 追剧页 Shift 锚点(剧/集单元 id)
      // 历史流量弹层(今日流量面板入口; 数据源 /api/traffic/history, 按日原始行)
      historyOpen: false,
      historyGran: "day",     // day | month | year
      historyFamily: "wan",   // wan | total | lan(默认公网; gtm-c++ 三族逐日行可用时切换)
      historyData: [],
      historySeries: [],      // gtm-c++ 三族逐日行(来自 /api/traffic/history.series)
      historyCaliber: "wan",  // 后端快照的配置口径
      historyState: "disabled",  // 后端快照态(26-10-17-1737 S1): off = 来源总开关关闭(空态文案据此区分)
      historyLoading: false,
      historyError: "",
      histHoverIdx: -1,       // 悬停柱桶索引(-1 = 无)
      todayCaliberFamily: "wan", // 顶栏今日流量口径轮换: wan(默认) | total | lan
      caliberHintAck: false,  // 状态栏「当前按总量口径」本机已关闭(localStorage, 不弹模态框)
      // qB 口径流量图 · 全局挂点(P5a, plan 26-10-03-0946 §07; 数据源 /api/traffic/qb/global,
      // 时序速率, 响应三域同形 { points, totals, meta }; 组件在 qb_traffic_chart.js)。
      // 2026-10-04: 三挂点并入底部详情抽屉(开合 = drawer.open + drawer.kind === "traffic"
      // + drawer.scope), 不再各持独立 open 字段。
      qbHistWindow: qbInitialWindow("global"),  // 十三档; 持久化 autoqb.ui.qbWinGlobal(全局单独一份)
      qbHistData: null,       // 最近一次成功响应(null = 无数据/失败, 空态分支接管)
      qbHistLoading: false,
      qbHistError: "",
      qbHistHoverIdx: -1,     // 悬停桶索引(-1 = 无; uPlot setCursor 钩子写回)
      qbHistHoverLeft: 0,     // 悬停十字线 px(tooltip 水平定位)
      // 纵轴固定模式(2026-10-08): {mode: auto|limit|manual, manual: MiB/s}; 三作用域各自独立
      // 落盘(autoqb.ui.qbYAxisGlobal), 初值函数 qbInitialYAxis 在 qb_traffic_chart.js
      qbHistYAxis: qbInitialYAxis("global"),
      // qB 口径流量图 · 单种挂点(S5b, plan §07 表(2)): 种子详情抽屉「流量」页签; 开合由
      // drawer.kind === "seed" + drawer.tab === "traffic" 表达, 不设独立 open 字段(正文块在 drawer.html)
      qbTorrentWindow: qbInitialWindow("torrent"), // 十三档; 持久化 autoqb.ui.qbWinShared(与组共用)
      qbTorrentData: null,    // 最近一次成功响应(null = 无数据/失败, 空态分支接管)
      qbTorrentLoading: false,
      qbTorrentError: "",
      qbTorrentHoverIdx: -1,  // 悬停桶索引(-1 = 无; uPlot setCursor 钩子写回)
      qbTorrentHoverLeft: 0,  // 悬停十字线 px(tooltip 水平定位)
      qbTorrentYAxis: qbInitialYAxis("torrent"),  // 纵轴固定模式(三作用域各自独立: autoqb.ui.qbYAxisTorrent)
      // qB 口径流量图 · 分组挂点(S5b, §07 表(3)): 分组形态(与全局同挂抽屉, scope="group"),
      // 入口 = 组右键菜单「qB 口径流量图」; key = 分组视图 g.key(encode_group_key 通道)
      qbGroupKey: "",         // 打开时刻锁定的组 key(慢响应不污染下一次打开)
      qbGroupName: "",        // 弹层标题用(经 _findGroup 取, 找不到留空)
      qbGroupWindow: qbInitialWindow("group"),  // 十三档; 持久化 autoqb.ui.qbWinShared(与种子共用)
      qbGroupData: null,      // 最近一次成功响应(null = 无数据/失败, 空态分支接管)
      qbGroupLoading: false,
      qbGroupError: "",
      qbGroupHoverIdx: -1,    // 悬停桶索引(-1 = 无; uPlot setCursor 钩子写回)
      qbGroupHoverLeft: 0,    // 悬停十字线 px(tooltip 水平定位)
      qbGroupYAxis: qbInitialYAxis("group"),  // 纵轴固定模式(三作用域各自独立: autoqb.ui.qbYAxisGroup)
      // 数值面板(R8, plan 26-11-12-1139 §05.3): 图区右键非模态浮层的视图态 + 动效参数值。字段
      // 显式建(vue-reactivity 坑: undefined 是非响应式盲区); fx 的默认值/逐字段校验/键单点在
      // qb_traffic_chart.js(QB_FX_DEFAULTS / qbInitialFx 读 autoqb.ui.qbFx —— 四皮肤共用一份,
      // 不分 scope, 见 §05.5); alt = 按住 Alt 的「看穿」态(opacity 0.22 + pointer-events:none)。
      // watch.fx 把整对象 JSON 克隆进 window.AQB_FX_CFG —— 绘制热路径只读普通对象, 不逐帧读 Vue。
      fxPanel: { visible: false, x: 0, y: 0, alt: false },
      fx: qbInitialFx(),
      // reduced-motion 判定镜像(R8, plan 26-11-12-1139 §05.6): 系统级 prefers-reduced-motion
      // 的响应式镜像(初值 qbInitialFxReduce 函数体内取 BOM; 运行期由 qb_traffic_chart.js
      // mounted 的 matchMedia change 监听跟随) —— 有效值单点 fxOn = fx.enabled && !fxReduce
      // (qb_traffic_chart.js computed), 面板总开关置灰/说明行/AQB_FX_CFG.on 三处消费面都吃它;
      // enabled 字段本身只存用户意图, reduce 态不回写 store。
      fxReduce: qbInitialFxReduce(),
      // 面板状态行镜像(S3, plan 26-11-12-1139 §05.3 状态行格式): 动画态本体在图记录
      // (u._qbBeat.anim.preview), 这里只显式建显示镜像字段 —— vue-reactivity 坑: undefined
      // 是非响应式盲区。fxPreviewing = 「· 预览中」后缀(翻转沿写: _qbPreviewBeat/_qbBeatCancel/
      // _qbPreviewRestore, 绘制热路径零读); fxBeatAt = 最近真实拍墙钟(_qbBeatStart 判定帧写,
      // qbCurScope 对齐); fxNow = 1s 步进时钟(仅面板开着走, _qbFxListen 装/摘)供「Xs 前」重估。
      fxPreviewing: false,
      fxBeatAt: 0,
      fxNow: 0,
      // 登录"验证中"加载态(本地密钥 bootstrap 期间 true): 修复刷新时闪现输入密钥界面。
      // FX-01: 初值必须为 true —— 首帧状态**未知**, 不能当作"未授权"渲染密钥表单。
      // 离开该状态只有三条明确路径(见 mounted/bootstrap): 本机免鉴权 / 密钥验证通过 / 无密钥或验证被拒。
      bootstrapping: true,
      // 添加种子对话框(R1B): 来源 = .torrent 多选 + magnet/URL 文本域混合; 提交走 JSON(base64 文件)
      addOpen: false,
      addDragOver: false,     // 全局拖拽遮罩(拖 .torrent 文件/链接进页面任意位置时点亮, drop/拖离即灭)
      addSubmitting: false,   // 提交中(按钮 loading, 阻止重复提交与误关闭)
      addFiles: [],           // 已选 .torrent File 对象(展示用元信息; 前端读为 base64 随 JSON 上送)
      addUrls: "",            // magnet / http(s) 链接, 每行一条
      addShowUrls: false,     // DLG-03: 链接输入框展开态(默认隐藏, 「添加链接」按钮切换)
      addSavePath: "",        // 保存路径(空 = qB 默认)
      addCategory: "",        // 分类(可空; combobox = 下拉候选 + 自由输入)
      addTags: "",            // 标签(逗号分隔, 可空; combobox)
      addStart: false,        // DLG-03: 添加后开始(勾选 = 立即开始; 默认不勾 = paused 添加)
      addSkipCheck: false,    // 跳过校验(危险选项: 勾选后选项区下出警告行)
      addSequential: false,   // 按顺序下载
      addFirstLast: false,    // 首末块优先
      addTmm: false,          // 自动种子管理(TMM)
      addCatOptions: [],      // DLG-03: 分类候选(GET /api/categories, 打开窗口时拉取)
      addTagOptions: [],      // DLG-03: 标签候选(GET /api/tags?exclude_auto=1 剔程序标签, 打开窗口时拉取)
      addCatMenu: false,      // 分类下拉展开态
      addTagMenu: false,      // 标签下拉展开态
      addCatHi: -1,           // 分类下拉键盘高亮
      addTagHi: -1,           // 标签下拉键盘高亮
      addCatMouseAt: null,    // 悬停接管门限坐标(comboHoverIdx, 治上下键选中项闪烁 26-09-29-2142)
      addTagMouseAt: null,    // 同上(标签下拉)
      addPathOptions: [],     // DLG-04: 保存路径候选(GET /api/paths, 已排序去重)
      addPathPop: false,      // DLG-04: 选择位置面板展开态
      addPathHi: -1,          // 位置面板键盘高亮
      // R10-11 路径选择器(决策 D2-A): 服务端目录浏览 —— 浏览器拿不到本地绝对路径
      // (目录上传控件只暴露相对路径), 所以"像选 .torrent 那样"只能由服务端给路径。
      // 只列目录 + 上遒 + 新建文件夹; 安全边界(允许根白名单/.. 穿越/符号链接逃逸)在后端。
      dirBrowse: {
        open: false, path: "", parent: "", roots: [], dirs: [],
        loading: false, error: "", newName: "", busy: false,
      },
      // 统计面板(FE-2C): /api/stats -> {server: qB server_state | null}; 打开时取一次, 卡内可手动刷新
      statsOpen: false,
      statsLoading: false,
      statsError: "",
      statsServer: null,
      // 日志页(FE-2C): /api/log 只读 tail; 无自动轮询(等级/行数变更与刷新按钮均手动触发)
      logs: {
        loading: false, error: "", loaded: false,
        lines: [], file: "",
        open: false,          // 「常规」页尾运行日志块默认折叠(2026-09-28), 首次展开才拉数据
        note: "",             // 后端"筛不了"的说明(格式无等级字段 / 已存行与格式不符)
        level: "",            // ""=全部 | INFO | WARNING | ERROR(后端按配置格式串定位等级字段)
        num: 300,             // tail 行数(后端钳制 10..2000)
      },
      // 「站点状态」块折叠态(计划 26-10-02-1936 阶段2): 默认折叠, 「展开」即打开覆盖式全屏弹窗
      // (两态之间无内嵌展开); 不持久化、每次进分区回折叠(同上 logs.open 先例); 取数时机在
      // hr_status.js hrsToggle(首次展开才拉, 决策点(5)a)。数据本体 hrs 在 hr_status.js mixin data
      hrsOpen: false,
      // 限速托管状态(FE-2C D2): /api/speed/mode 展示 + /api/speed/override 临时覆盖
      // ALT-01: altOn/altCurrent 随同一端点回传(备用速度模式 + 备用限速值 KiB/s)
      speedMode: { loaded: false, curveEnabled: false, target: null, current: null, altOn: false, altCurrent: null, error: "" },
      speedOverride: { up: "", down: "", busy: false },  // 两方向都必填数字(后端语义: 两方向都设置, 0=不限)
      // ALT-01(计划 26-09-28-0037): 备用速度 —— 弹窗第二组输入(与主速 speedOverride 平行, 0=不限);
      // altToggling = 状态栏乌龟按钮切换进行中(防重复点击 + 图标旋转)
      speedAlt: { up: "", down: "", busy: false },
      altToggling: false,
      // S2 速度切乐观预翻转(计划 26-10-30-0610 §04 S2 / D8): { value, prev, ts, hold } | null。
      // 与 pendingOps 同语义的单布尔覆盖态 —— value = 预翻转后的显示值, prev = 点击时刻的
      // server 值(回滚目标), hold = 回执 ok 后转真(值保持到轮询确认, 防弹回)。
      // 写入口单点 = dialogs.js::toggleAltSpeed; 对账/清除单点 = polling.js statsServer 赋值处
      // 调 _altOverrideReconcile; 失败/未知绝不留永久假状态(3s 无回执 / 8s 未确认兜底)。
      altOverride: null,
      speedOpen: false,  // SPD-04: 限速修改浮层(qB 式「点击限速 -> 弹窗」, 表单从信息栏收进窗内)
      // FX-08: 浮层锚点 —— left 由点击坐标算出(状态栏"限制速度"按钮左缘 - 12), dir 为预聚焦方向
      speedAt: { left: 0, dir: "up" },
      // 分类/标签管理对话框(FE-2C2): GET /api/categories|tags 拉列表 + 新建行; 行级改路径/删除走既有确认/输入原语
      mgrOpen: "",           // "" | "category" | "tag"(同一时刻只开一个)
      mgrLoading: false,
      mgrError: "",
      mgrCategories: [],     // [{name, save_path}](GET /api/categories 的 map 展平)
      mgrTags: [],           // [名字...](GET /api/tags 原样)
      mgrNew: {              // 新建行草稿(表驱动字段键: tags / catName / catPath, mgrDef.fields 引用;
        tags: "",            //  issue 26-10-20-2231: 三个散属性收成对象, v-model 走 mgrNew[f.key])
        catName: "",         // 新建分类行: 名称
        catPath: "",         // 新建分类行: 保存路径(可空)
      },
      mgrBusy: false,        // 写操作回执等待中(防重复提交 + 关闭窗口误触)
      // 标签/分类编辑对话框: 对选中集合(或单种子)**即时**增删标签/改分类
      // 写操作走 /api/torrents/bulk(add_tags/remove_tags/set_category), 每次点击独立命令独立回执;
      // 目标集合在打开时刻锁定(对话框有遮罩, 期间选择不会变化), 打开时另拉一次分类/标签候选。
      metaOpen: false,
      metaTargets: { groupKeys: [], memberHashes: [] },  // 打开时刻锁定的目标(groupKeys 为 URL 编码态)
      metaCount: 0,          // 打开时刻的目标种子数(展示用)
      metaCategories: [],    // 分类候选(GET /api/categories, 打开时拉)
      metaTags: [],          // 标签候选(GET /api/tags?exclude_auto=1 剔程序标签 + 共同携带的并回 + 输入的新标签并入)
      metaCommonTags: [],    // 打开时刻选中集合的**共同标签**(胶囊勾选态基准; 不过滤站点同名标签)
      metaCat: "",           // 打开时刻的共同分类("" = 无分类)
      metaCatDiff: false,    // 选中集合分类不一致(混合态: 输入框置空 + 提示覆盖语义)
      metaCatInput: "",      // 分类输入框(自由输入 + 下拉候选; 回车/候选点击应用)
      metaCatMenu: false,    // 分类下拉展开态
      metaCatHi: -1,         // 分类下拉键盘高亮
      metaCatMouseAt: null,  // 悬停接管门限坐标(comboHoverIdx, 同 addCatMouseAt)
      metaNewTags: "",       // 新标签输入(逗号分隔可批量)
      metaBusy: false,       // 有命令在飞(防误关 + 防重复投递)
      ctxMarkBusy: false,    // 行右键「标识」快捷切换在途(S3 计划 26-12-16-0230; 重复点 no-op 闸)
      ctxMarkRefresh: 0,     // 标识子菜单状态三态(D19): 命令回执后递增触发现算刷新
      // 设定位置对话框(2026-10-13): 单种子/单组/多选批量三入口统一改, 保存路径下拉候选
      // 按「最近使用」排序(与添加种子保存路径同口径, 复用 add_torrent.js 的 _addRecencyMaps/
      // _addOrderByRecent/_addNormPath 单点)。下拉候选 = /api/paths 已知保存路径; 单种子预填
      // 当前 save_path, 批量/单组无预填(各值不同, 预填误导)。目标集合打开时刻锁定(与 meta 同口径)。
      moveOpen: false,
      moveTargets: { groupKeys: [], memberHashes: [] },  // 打开时刻锁定的目标(URL 编码态, 与 meta 同)
      moveCount: 0,          // 打开时刻目标种子数(展示用)
      moveSingleHash: "",    // 单种子模式该 hash("" = 批量/单组); 提交按此分 _editPost / _bulkEditPost
      moveScope: "",         // 文案 scope("" = 多选"选中的" / "该组的" / 单种子无)
      movePathOptions: [],   // 保存路径候选(GET /api/paths, 按最近使用排序)
      movePathInput: "",     // 新保存路径输入框(自由输入 + 下拉候选; 回车/候选点击应用)
      movePathMenu: false,   // 保存路径下拉展开态
      moveSuppressOpen: false,  // 打开对话框即聚焦时抑制自动展开(2026-10-29: 打开只聚焦, 点输入框/方向键才展开)
      movePathHi: -1,        // 保存路径下拉键盘高亮
      movePathMouseAt: null, // 悬停接管门限坐标(comboHoverIdx, 同 addCatMouseAt)
      moveBusy: false,       // 有命令在飞(防误关 + 防重复投递)
      movePartialDisclosure: null,  // 部分组扩张披露条数据(S4/D4, 计划 26-11-11-0820): openMoveDialog 开框瞬间算得的聚合({names, sel, total, gap}), null = 无条(非部分组/迁移关/旗标解析不出); 模板消费面, 不得改 _ 前缀(R2)
    };
  },
  computed: {
    /* S6/D11: 分视图游标的对外代理。读 = 当前视图那一格; 写 = 回写当前视图那一格。
     * 切视图只换 viewMode, 不置空: 旧格留在 lastRids 里, 切回来仍带自己的游标走增量;
     * 滑出 300 代窗口由服务端 _reduce_delta 的 rid < timeline[0]["ver"] 判据回全量。
     * node 电池直接驱动这两个函数真跑(见 tests/unit/test_webui_s6_view_cursor.py)。 */
    lastRid: {
      get() {
        const v = this.lastRids ? this.lastRids[this.viewMode] : null;
        return typeof v === "number" ? v : null;
      },
      set(v) {
        if (!this.lastRids) return;
        this.lastRids[this.viewMode] = v;
      },
    },
    /* 对话框行式明细单份(issue 26-10-20-2231): 跳检预检 verdict 区(固定警示区+三分流, 不出复制钮)
     * 与删除确认框 details 区(目标信息行, 出复制钮)此前两套同构渲染, 现拼成一份行表供 popovers
     * 单一渲染块消费 —— verdict 在前(key "v"+i 保索引序), details 在后(key=label 与原 :key 同口径);
     * copy 标志决定复制钮, title 口径统一 d.hint || String(d.value)(verdict 行无 hint = 原行为)。 */
    modalDetailRows() {
      const vs = this.modal.verdict || [];
      const ds = this.modal.details || [];
      return [
        ...vs.map((d, i) => ({ ...d, key: "v" + i, copy: false })),
        ...ds.map((d) => ({ ...d, key: d.label, copy: true })),
      ];
    },
    /* 标签/分类管理对话框的数据表(issue 26-10-20-2231 双胞胎合并): 两态差异全部表驱动,
     * popovers.html 只剩一份模板 —— 图标/标题/aria-label/加载与空态文案/行(名字+可选副列+行内动作)/
     * 新建字段表/添加钮禁用判据/提示行按 kind 给出; 行内动作闭包直调既有 CRUD 单点
     * (mgrDeleteTag/mgrEditCatPath/mgrDeleteCategory), 不另派。null = 两态都没开(调用点 v-if)。 */
    mgrDef() {
      if (this.mgrOpen === "tag") {
        return {
          label: "管理标签", icon: "#i-tag", title: "管理标签",
          loading: "正在加载标签…", empty: "暂无标签, 在下方新建",
          rows: this.mgrTags.map((t) => ({
            key: t, name: t, sub: null, subDim: false,
            acts: [{ label: "删除", cls: "danger sm", go: () => this.mgrDeleteTag(t) }],
          })),
          fields: [{ key: "tags", ph: "新标签（逗号分隔可批量，如 H&R，Keep）" }],
          addDisabled: !this.mgrNew.tags.trim() || this.mgrBusy,
          hint: "H&R / 集数 / MISSING 等标签由自动规则管理, 手动删除后可能被重新打上",
        };
      }
      if (this.mgrOpen === "category") {
        return {
          label: "管理分类", icon: "#i-folder", title: "管理分类",
          loading: "正在加载分类…", empty: "暂无分类, 在下方新建",
          rows: this.mgrCategories.map((c) => ({
            key: c.name, name: c.name,
            sub: c.save_path || "未设置保存路径", subDim: !c.save_path,
            acts: [
              { label: "改路径…", cls: "ghost sm", go: () => this.mgrEditCatPath(c.name) },
              { label: "删除", cls: "danger sm", go: () => this.mgrDeleteCategory(c.name) },
            ],
          })),
          fields: [{ key: "catName", ph: "分类名称" }, { key: "catPath", ph: "保存路径(可空)" }],
          addDisabled: !this.mgrNew.catName.trim() || this.mgrBusy,
          hint: "",
        };
      }
      return null;
    },
    /* 界面切换下拉(单一语义模板的参数化差异): 按钮档 uiCurrent + 菜单全档 uiOptions,
     * 数据面 = UI_HOME 单点 —— 三套 UI 直选, 不再环切。 */
    uiCurrent() {
      return { id: this.ui, href: `/${this.ui}/`, ...(UI_HOME[this.ui] || UI_HOME.atlas) };
    },
    uiOptions() {
      return Object.entries(UI_HOME).map(([id, o]) => ({ id, href: `/${id}/`, ...o }));
    },
    pollLabel() {
      // 顶栏展示当前轮询间隔(自适应: 按种子量分档 + 服务不可达时退避)
      return Math.round(this.currentPollMs() / 1000);
    },
    statusBadge() {
      if (this.status.paused) return { text: "已暂停", kind: "warn" };
      if (this.status.connected === false) return { text: "qB 断开", kind: "error" };
      if (this.status.connected === true) return { text: "运行中", kind: "ok" };
      return { text: "连接中…", kind: "warn" };
    },
    /* R10-01 鉴权判据单点: 所有"能不能发请求"的守卫(api/轮询续排/标签页可见性)都用它,
     * 避免"改两处漏一处"导致轮询静默停摆。本机免鉴权下 token 为空是合法状态。 */
    authOk() {
      return this.authMode === "local" || !!this.token;
    },
    /* 通知模板别名(S4): `_` 前缀 data 字段不对模板代理暴露(Vue 保留域,
     * issue 26-10-03-1412), 面板与徽标经这两个无前缀 computed 读; 写入仍走
     * ui_feedback.js 的下划线单点(_recordErrorToast / _clearErrorHistory)。 */
    errHistory() {
      return this._errHistory;
    },
    errUnread() {
      return this._errUnread;
    },
    /* 面板视图态的只读别名: 模板代理不认 `_` 前缀, 写入一律走 ui_feedback.js 的公开方法 */
    ntFilter() { return this._ntFilter; },
    ntQuery() { return this._ntQuery; },
    ntConfirm() { return this._ntConfirm; },
  },
  watch: {
    // 切回辅种页时表格 DOM 是新建的, 需要重新实体化列宽(设置页期间表格不存在)
    page() {
      this.persistUiPage();  // 位置即用户意图: 落盘后才经得起 F5(见 initialPage)
      // fx(S6 后半, plan 26-10-31-2316): 页签方向感知滑动的消费点(主内容页 <-> 设置页),
      // flux 专属(flux/fx-mount.js::tabDir), 其它皮肤零调用; 无参 watcher 现读 this.page
      if (this.ui === "flux" && window.AQB_FX_MOUNT) window.AQB_FX_MOUNT.tabDir(this.page);
      this.$nextTick(() => {
        this._syncHeadHeight();
        this.recomputeEffective();
      });
    },
    /* fx(S6 后半, plan 26-10-31-2316): 行插入/退场动效的数据差分消费点(flux 专属,
     * flux/fx-mount.js::rows) —— watch 默认 flush pre: 赋值后、Vue 重渲前, 旧行仍在
     * DOM, 退场幽灵此刻抓取; 行窗口化(滚动虚拟化)不动数据数组, 天然不误触发。
     * 其它皮肤零调用(window.AQB_FX_MOUNT 只在 flux shell 挂)。 */
    "torrents"(v) { if (this.ui === "flux" && window.AQB_FX_MOUNT) window.AQB_FX_MOUNT.rows(v, "hash"); },
    "groups"(v) { if (this.ui === "flux" && window.AQB_FX_MOUNT) window.AQB_FX_MOUNT.rows(v, "key"); },
    /* fx(S7, plan 26-10-31-2316): 数字滚动(状态栏速度/今日体积实时数据)的消费点
     * (flux 专属, flux/fx-mount.js::numRoll) —— computed 值变化才触发(轮询同值
     * 在 watch 层天然短路), $nextTick 等 Vue 文本落地后再读新值补间。其它皮肤
     * 零调用(window.AQB_FX_MOUNT 只在 flux shell 挂)。 */
    totalDl() { if (this.ui === "flux" && window.AQB_FX_MOUNT) this.$nextTick(() => window.AQB_FX_MOUNT.numRoll()); },
    totalUl() { if (this.ui === "flux" && window.AQB_FX_MOUNT) this.$nextTick(() => window.AQB_FX_MOUNT.numRoll()); },
    /* 未保存改动防护(U1-b, 报告 26-10-02-0508): 原生 beforeunload 兜底**随脏态**挂载 / 摘除 ——
     * 常驻挂载会让 Firefox 放弃 bfcache, 且没改动也弹框 = 弹框疲劳(报告 §6)。判据与挂载点
     * 都在 config_editor.js(cfgGuardSync), 这里只负责把脏态变化喂过去。
     * 2026-11-03 起判据是双脏源(cfgGuardActive = 配置树 || 键位草稿), 两个 watcher 都传 true
     * 让 cfgGuardActive 重算 —— 不能传各自的新值: 一源变净而另一源仍脏时, 传 false 会把还
     * 需要的兜底摘掉。 */
    cfgDirty() {
      this.cfgGuardSync(true);
    },
    kbDirtyView() {
      this.cfgGuardSync(true);  // 键位草稿脏态并入刷新兜底(计算属性在 config_hub.js)
    },
    /* 停靠面板 DOM 出入门(drawerVisible: 两形态都限主内容页, 种子详情另限种子视图) ——
     * Vue 的 v-if 拆装会**换掉建图宿主**: uPlot 的 root/canvas 挂在被拆走的旧 .qb-chart-host 上,
     * 回来时 body 重建的是另一个空宿主 —— 旧实例既不可见也不自愈(要到下一次轮询落袋才重画,
     * 而轮询间隔可能是夹取上限 600s), 症状就是「回页后面板里有文字没图」。故在这里显式接管:
     *   退场 -> _qbChartDestroy(拆野引用, ResizeObserver 一并断开);
     *   进场 -> 补拉一发(_qbReloadOnEnter -> _qbLoad 内含 $nextTick 建图): 隐藏期轮询被 active
     *           守卫跳过, 数据与宿主都已陈旧, 这一发同时刷新数据并对新宿主重建图。
     * 流量形态认 qbCurScope 非空。种子详情形态(2026-10-07 报障)的变体宿主(dt-host)同样被拆装
     * 换掉 —— 旧插件持有的是被拆走的旧节点, 变体不会自愈: .dt-host:empty 藏住空宿主 = 整幅
     * 正文空白, 故进场补一发重挂(_dtSync)。
     * W7(计划 26-10-11-2106 恢复注): W5 曾随变体退役删掉本补挂(Vue 组件随 aside 重建自渲染,
     * 无此缺口) —— 变体层原样恢复, 补挂同批恢复(选「经典」时 _dtSync 无宿主可挂 = 空转, 无害)。 */
    drawerVisible(v) {
      // fx(S6 后半, plan 26-10-31-2316): 面板 push-content 的消费点(flux 专属,
      // flux/fx-mount.js::dock) —— 开/合与切页回来的唯一出入门口, 早于下方既有
      // 早退分支(本钩子对每次可见性翻转都要跑到)
      if (this.ui === "flux" && window.AQB_FX_MOUNT) {
        window.AQB_FX_MOUNT.dock(v, () => {
          // fx 面板入场落定回执(R5 精修 F7e; F7d 机制保留、语义换锚): push 位移本体
          // 已弃用(F7e, fx-mount.js dock 段注), 回执锚点从 push 过渡落定换到面板入场
          // 过渡落定。此刻重入**原版**可视区单点把「打开面板的那一行」算回可见带
          // (顶: 吸顶列头下 8px / 底: 面板顶缘上 8px, 两界公式与键盘跟随同源) ——
          // 行目标取 drawer.hash(显式打开的入参, 双击/右键/Enter/Alt+数字共用),
          // 与输入模态无关。几何与滚动全在原版单点, 这里只做重入 + 触发形态守卫
          // (照 drawer_store.js:398 双守卫 + drawer.js:1277 种子形态门): 面板已关/
          // 流量形态/行不在链上都不滚。flux 门控 = 外层 ui 判断(dock 只在 flux
          // 消费), 其它皮肤零重入。
          if (!this.drawer.open || !this.drawerIsSeed) return;
          const h = this.drawer.hash;
          const rows = this._kbRows();
          const idx = rows.findIndex((r) => r.kind === "torrent" && r.id === h);
          if (idx >= 0) this._kbScrollRowIntoView(rows, idx);
        });
      }
      const s = this.qbCurScope;
      if (!s) {
        if (v) this.$nextTick(() => this._dtSync());  // 进场补挂: 等 aside 补进 DOM 再定位宿主(经典档空转)
        return;
      }
      if (!v) {
        this._qbChartDestroy(s);
        return;
      }
      this._qbReloadOnEnter(s);  // 内含在途不叠加守卫(打开路径首发的那一发不被翻倍)
    },
    // CTX-02: 任一浮层菜单关闭 -> 撤掉触发源强调(浮层可以多种方式关闭: Esc/点空白/执行动作)
    "menu.visible"(v) {
      if (!v) {
        this._clearCtxSource();
        this.keepSub();     // CTX-05: 撤掉挂起的延迟收起(否则一级关了之后还会再触发一次)
        this.subMenu = "";  // FX-15: 一级菜单关闭时子面板一并收起
      }
    },
    "headMenu.visible"(v) {
      if (!v) {
        this._clearCtxSource();
        this.keepSub();     // CTX-05: 撤掉挂起的延迟收起(与 menu.visible 关层同款, 否则还会再触发一次)
        this.subMenu = "";  // S2(计划 26-11-20-0009): 表头菜单也有五维 flyout, 关层一并收起
      }
    },
    "filePrio.visible"(v) {
      if (!v) this._clearCtxSource();
    },
    /* 开层后按实测尺寸重钳位(issue 26-10-06-1717): 三个浮层菜单的开层初值都来自 _menuPos 的
     * 常量估算, 而菜单真实高度随分支差一倍以上(批量菜单实测 393px vs 估算 222)—— 锚点落在
     * 视口下部时菜单底越过下缘, 底部项(导出/批量删除)真实点击不可达。
     * 判据用**对象替换**而不是 visible 翻转: 三个菜单的开层入口一律写 `this.X = {…}`
     * (menu.js 的 openMenu/openMemberMenu/openHeadMenu · shows.js 的整集/整剧两入口 ·
     * drawer.js 的 openFilePrio), 关层与执行动作只改字段(X.visible = false) => 每次开层恰好
     * 触发一次, 连"菜单还开着又右键另一行"(visible 不变、只是换了对象)也覆盖; 钳位回写的是
     * x/y 字段而非整个对象, 不会自触发。量测在 $nextTick(见 ui_feedback.js::_menuFitRefit)。 */
    menu() {
      this.$nextTick(() => this._menuFitRefit("menu", "ctxMenu"));
    },
    headMenu() {
      this.$nextTick(() => this._menuFitRefit("headMenu", "headMenuEl"));
    },
    filePrio() {
      this.$nextTick(() => this._menuFitRefit("filePrio", "filePrioEl"));
    },
    // 抽屉右键菜单(R2 S3): 与三浮层同范式 —— 开层对象替换触发重钳位
    drawerMenu() {
      this.$nextTick(() => this._menuFitRefit("drawerMenu", "drawerMenuEl"));
    },
    // 数值面板(R8 §05.1): 与四浮层同范式 —— 开层对象整体替换触发 $nextTick 实测重钳位(开层
    // 初值走常量估算, 真实盒高随内容差一截)。开层/关层都走整对象替换(openFxPanel/fxClose),
    // 关层那次替换靠本 watcher 的 visible=false 分支跳过钳位; 只有 Alt 看穿翻转是只改 alt 字段
    // (不整替), 不触发本 watcher。
    fxPanel() {
      if (this.fxPanel.visible) this.$nextTick(() => this._qbFxRefit());
    },
    // 数值面板收层的监听/IO 断开兜底(R8 S0-b, plan 26-11-12-1139 §05.7): 七处登记(lifecycle
    // 点空白与 Esc 退栈链 / closeDrawer / drawerTab / drawer_store 换 kind 收口)都直接写
    // fxPanel.visible = false(与 drawerMenu 同组的既有收层形态, 不经 fxClose) —— 窗口级监听与
    // IO 的装卸不能只挂 fxClose 一处, visible 一翻 false 统一在这汇到 _qbFxListen(false)
    // (开面板建、关面板断, 装卸对称防泄漏; _qbFxListen 幂等, fxClose 自身的显式断开重入无副作用)。
    "fxPanel.visible"(v) {
      if (!v) this._qbFxListen(false);
    },
    // fx / fxReduce -> window.AQB_FX_CFG(§05.3: 绘制热路径只读普通对象, 不逐帧读 Vue): JSON
    // 往返斩断响应式代理, 附加有效值 on(= fxOn = enabled && !reduce, §05.6 引擎消费面) ——
    // 两个 watcher 都汇到 _qbFxCfgSync 单点(reduce 翻转时 on 必须立即跟着翻, 只挂 fx watcher
    // 会漏); immediate 兜首帧(建图先于任何用户操作, 读取面要有初值), deep 兜滑杆 @input
    // 逐值写与 layers.* 深层改动。
    fx: {
      handler() { this._qbFxCfgSync(); },
      deep: true,
      immediate: true,
    },
    // fxReduce 拆双 watcher(S4-b 评审轮 2 minor): pre 沿只管 CFG 同步(on 必须立即跟着翻);
    // 重钳沿必须 flush post —— pre 沿在 DOM 重渲染前触发, fxRefitSoon 的 leading 分支同步读
    // 旧高且单次调用不排 trailing(节流器只在 60ms 窗内重复调用才排), reduce 说明行
    // ≈21.75px > 钳位余量 8px -> 贴底面板底边越出钳位线且无后续触发面兜底。
    fxReduce: [
      { handler() { this._qbFxCfgSync(); } },
      {
        handler() {
          // reduce 说明行(v-if fxReduce)翻转改变面板实高 -> 贴底钳位过的面板重钳(§05.9 底边
          // 不出视口; 与 fxRefitSoon 的 details @toggle 同一缺陷族 —— 高度变化而 refit 触发面
          // 不含它)。flush post: DOM 更新后测高, 首钳即准(与 fxPreviewing 同款)。
          this.fxRefitSoon();
        },
        flush: "post",
      },
    ],
    // 状态行「· 预览中」后缀(v-if fxPreviewing)翻转改变面板实高 —— 写入面散在 chart 多处
    // (_qbPreviewBeat 起沿 / _qbPreviewRestore 收沿 / _qbBeatCancel 与令牌门兜底清沿), 收口
    // 在此翻转沿单点: 未来新写入点自动被覆盖, 不逐处补调。flush post = DOM 更新后再测高,
    // 首钳即准 —— 重钳沿一律 flush post, 不用默认 pre(pre 在重渲染前触发, leading 分支读
    // 旧高且单次调用不排 trailing, 旧高带进钳位即失效)。
    fxPreviewing: {
      handler() { this.fxRefitSoon(); },
      flush: "post",
    },
    // 通知(S1/S4b): 打开面板即视为已读, 未读徽标清零; 同时按**条目 id 快照**水位线 ——
    // 不用裸 seq 的 Math.max: toast/notice 用 _errSeq, backend 用后端环 seq, 两尺不同。
    // 关面板即弃快照, 再开重新记; 视图态一并复位, 避免上次筛选把新通知藏掉。
    // 写入单点在 ui_feedback.js 的 _recordErrorToast / _clearErrorHistory; watcher 放根组件选项
    // 而非 AQB_FEEDBACK mixin —— 见文件顶部 WARN(watch 进全局 mixin 会波及子组件实例)。
    errPanelOpen(v) {
      if (v) {
        this._errUnread = 0;
        this._ntWatermarkIds = new Set(this._errHistory.map((e) => e.id));
        this._ntFilter = "all";
        this._ntQuery = "";
        this._ntOpen = {};
        this._ntConfirm = false;
      } else {
        this._ntWatermarkIds = null;
        this._ntConfirm = false;
      }
    },
    // 列风格引擎(计划 26-11-20-0009 S1): 五维任一变更 -> <html> data-cs-* 属性即时跟随(免刷新;
    // CSS 消费面 S3-S5 落)。deep 兜 setColStyle 的逐维赋值(对象身份不变), 整份替换(adoptColStyle,
    // 跨标签/可见性补对齐)同样命中; 写面幂等, 同值重放零视觉副作用。首帧由 lifecycle.js created()
    // 显式同步(data 初值即存储真值, 不用 immediate 免双写)。
    colStyle: {
      handler() { this._colStyleSyncAttrs(); },
      deep: true,
    },
  },
};
