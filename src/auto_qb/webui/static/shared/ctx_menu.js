/* auto-qb WEB UI · 行右键菜单注册表 + 用户布局解析(计划 26-10-20-0024 W2)
 *
 * 背景: ctx-menus.html 四支菜单此前是**静态模板直写**(每支一项一行 HTML), 项集奇偶靠人肉
 * (kb.pit show ctx-menu-branch-parity-23520b73b1: 2026-10-09 用户报「辅种页单组右键菜单缺选项」——
 * 给批量支补项漏了单组支, 两条路径静默分叉)。本文件把四支项集收敛到**注册表单点**:
 *   - CTX_ITEM_DEFS / CTX_SUB_ITEM_DEFS: (分支, id) -> 静态描述 + 运行时钩子, 定义序 = 默认布局
 *   - DEFAULT_CTX_LAYOUT: 从定义序生成 —— 与静态模板逐位一致(守阵钉, 见 W2 node 电池)
 *   - ctxMergeLayout / ctxRenderLayer: 用户布局(web.ctx_menu, 经 /api/webui/flags 下发)与
 *     注册表的合并语义(补尾/显隐槽位/跨层/分隔线一等公民), 与列偏好 colOrder/colHidden 双轨同款
 * 消费面(模板 v-for + menu.js 适配)在 W3; 本文件先行落地, 无人消费时零行为变化。
 *
 * 挂载面(与 drawer_templates.js 同范式——数据/纯函数与 mixin 分离):
 *   window.AQB_CTX_MENU_REG —— 注册表 + 默认布局 + 纯函数(node 单测电池与定制块共用)
 *   window.AQB_CTX_MENU     —— Vue mixin(app.js 末尾 app.mixin(window.AQB_CTX_MENU))
 * !本文件在 HTML 里必须排在 app.js **之前**; 排在 menu.js 之后(子菜单展开交互
 *   openSub/keepSub/scheduleSubClose 与钳位仍在 menu.js, 本文件只产出数据与分派)。
 */
(function () {
  "use strict";

  /* 四支分支名(与 triggers.js variant 口径一致; 支名单点 = menu.js::ctxMenuKind(), 模板的
   * ctxItems(ctxMenuKind()) 与容器 :data-kind 都读它, 静态守阵 T3 的比对面 = 该方法的四个返回值)。 */
  const CTX_BRANCHES = ["multi", "episode", "member", "group"];
  /* 次级菜单名(state.js subMenu: "" | "advanced"; 四支共用) */
  const CTX_SUB_NAME = "advanced";
  /* 动态 submenu 名(子项不在注册表里, 由 vm 单点提供):
   *   转移(计划 26-10-31-0306 D5): 子项来源 = transfer_flow.js::ctxTransferMenuItems(启用目标列表 /
   *     无目标时空态灰项);
   *   标识(S3 计划 26-12-16-0230 D10/D14): 子项来源 = visual_markers_menu.js::ctxMarkMenuItems(按映射序
   *     列 web.visual_markers 里的 tag 源与 category 源标识, 一键切换该 tag/分类; 无条目时给空态灰项)。
   * 父项仍走本注册表(布局可经 web.ctx_menu 定制/隐藏), 与「更多操作」共用同一套 submenu
   * 骨架与展开交互(openSub/keepSub/scheduleSubClose 在 menu.js, 名字进 state.js subMenu)。 */
  const CTX_DYN_SUB = "transfer";
  const CTX_MARK_SUB = "quickmark";
  /* 门控键 -> flags 真值(与模板 v-if 逐字同径):
   *   skip_check_menu = web.skip_check_menu(fail-closed, 后端端点同步拒单)
   *   qb_traffic      = flags.qb_traffic_enabled(流量图入口, 无入口即无请求) */
  const CTX_GATE_FLAG = { skip_check_menu: "skip_check_menu", qb_traffic: "qb_traffic_enabled" };

  /* ---------------- 统一动词族: 「动词 + 灰色种子数」(计划 26-10-20-0145 D1/D3/D11) ----------------
   * 四支菜单的 启动/停止/删除 一律 label = 动词本身(scope 词「批量/该种子/整组/整剧/整集」退场 ——
   * 右键位置已经说明作用范围, 作用对象终究是 N 个种子), N 由 note 渲染成行内灰色小字
   * (.ctx-note), 与标签同处一项。语义: N = **实际受作用的种子总数**(组/剧/批量全展开)。
   * 计数单点 = menu.js::ctxSeedCount() -> selection.js::_seedCountOf; 打开菜单时求值(D5 快照)。
   * !别把 N 拼进 label: 灰色小字是样式诉求(.ctx-note), 拼进去就只能整串一个色。
   * !2026-10-10 webui-wording-unify 已把动词对齐到 qB(开始/暂停 -> 启动/停止), 本轮是其下半场:
   *   统一动词**后面**的 scope 修饰词。 */
  const CTX_SEED_NOTE = (vm) => `${vm.ctxSeedCount()} 个种子`;


  /* ---------------- 一级(level 0)注册表 ----------------
   * 每项字段:
   *   id    支内唯一(分隔线 token 亦占 id); label = 串或 (vm) => 串(动态文案)
   *   note  串或 (vm) => 串 —— 标签后的行内灰色小字(模板渲染成 .ctx-note); 动词族(启动/停止/
   *         删除)统一用它承载「N 个种子」(计划 26-10-20-0145 D1/D3), 其余项不给 = 无后缀
   *   labelText 定制面板(W4)用的静态名: label 为函数时**必须**给(面板没有菜单上下文,
   *         求不出「超级做种 / 关闭超级做种」这类随目标状态变的文案; 守阵钉这条成对关系)
   *   icon  { cls, use } —— cls 为 "" 时渲染 class="ico ico-sm"(危险项原样); use 如 "#i-play"
   *   act   (vm) => void —— 点击分派, 原方法调用逐字平移(动作链一行不动, 只改"渲染哪些项")
   *   gate  flags 门控键: 关时**不渲染**(v-if 语义), 布局槽位保留(用户开开关即归位)
   *   dyn   "reannounce" —— 运行时置灰钩子(reannounceMenuGate, qB 口径; 判据单点
   *         decorate.js::REANNOUNCE_BLOCKED_STATES, 目标全部非活跃时置灰不可用)。
   *         置灰项 = 完全禁用: CSS pointer-events:none 真禁点击与悬浮提示(不挂 title),
   *         ctxRun 再短路 act(零动作/零 toast), 行为层 _guardReannounce 兜底其它入口。
   *   danger true —— .ctx-item.danger 样式
   *   kind  "item"(缺省) | "sep" | "submenu"; submenu = 「更多操作」父项(次级内容见 CTX_SUB_ITEM_DEFS)
   *   key   引用 shortcuts.js 注册表(AQB_SHORTCUT_DEFS)的 shortcut id(计划 26-11-12-0344 §05 映射表,
   *         逐条审计单点): 渲染层经 kbShortcutDisplay 现算键帽显示串(kbSerialWithDraft ⊕ kbDisplayName,
   *         I1 现算不手抄) —— 用户改绑/清空, 菜单键帽即时跟随/隐藏(G2 键位零二次维护)。「不映射」项
   *         (limits/skip_check/transfer/sub-more)一律不给 key 字段; 「空位」项(super-seeding/share-limits,
   *         注册表 def:"")key 照填 —— 默认不显示, 用户绑键后自动出现; qb-traffic 的 scope 口径差
   *         (菜单开组口径 openQbGroup, Ctrl+\ 开全局口径 openQbHistory)键帽仍标, 见计划 §05 备注。
   */
  const CTX_ITEM_DEFS = {
    /* 批量(多选升级, CTX-03): 目标 = 整个选中集合, 动作走 ctxAct/bulk 链 */
    multi: [
      { id: "resume", label: "启动", key: "act-resume", note: CTX_SEED_NOTE, icon: { cls: "ico-play", use: "#i-play" }, act: (vm) => vm.ctxAct("resume") },
      { id: "pause", label: "停止", key: "act-pause", note: CTX_SEED_NOTE, icon: { cls: "ico-pause", use: "#i-pause" }, act: (vm) => vm.ctxAct("pause") },
      { id: "reannounce", label: "强制重新汇报", key: "act-reannounce", icon: { cls: "ico-sync", use: "#i-refresh" }, dyn: "reannounce", act: (vm) => vm.ctxAct("reannounce") },
      { id: "sep:d1", kind: "sep" },
      { id: "recheck", label: "强制重新检查", key: "act-recheck", icon: { cls: "ico-recheck", use: "#i-refresh" }, act: (vm) => vm.ctxAct("recheck") },
      /* limits/skip_check 不映射(计划 §05): 注册表 speed-down(KeyL)是全局限速浮层, 菜单开的是
       * per-hash 限速弹窗 —— 界面与端点均不同; 跳检注册表无键 */
      { id: "skip_check", label: "跳过哈希校验…", icon: { cls: "ico-recheck", use: "#i-bolt" }, gate: "skip_check_menu", act: (vm) => vm.ctxAct("skip_check") },
      { id: "limits", label: "速度限制…", icon: { cls: "ico-gauge", use: "#i-gauge" }, act: (vm) => vm.ctxAct("limits") },
      { id: "move", label: "设定位置…", key: "edit-move", icon: { cls: "ico-move", use: "#i-folder-open" }, act: (vm) => vm.ctxAct("location") },
      { id: "meta", label: "标签/分类…", key: "act-meta", icon: { cls: "ico-tag", use: "#i-tag" }, act: (vm) => vm.ctxMeta() },
      /* 「标识」父项(S3 计划 26-12-16-0230 D10/D14): 子项 = 当前映射序列出的 tag 源 + category 源标识(动态, 见 CTX_MARK_SUB);
       * tag 切换 = remove_tags/add_tags, category 切换 = set_category 清除(全员同分类)/先 POST /api/categories 后 set_category 设值;
       * 仅 multi/member/group 三支有(与「标签/分类…」项同口径, episode 支无 meta 亦不加) */
      { id: "quickmark", label: "标识", icon: { cls: "ico-tag", use: "#i-layers" }, kind: "submenu", subName: CTX_MARK_SUB },
      { id: "export", label: "导出 .torrent", key: "export-torrent", icon: { cls: "ico-export", use: "#i-download" }, act: (vm) => vm.ctxAct("export") },
      /* 「转移到」父项(计划 26-10-31-0306 D5): 子项 = 启用转移目标列表(动态, 不在本注册表 ——
       * 来源与空态见 CTX_DYN_SUB 注释); 四支各一项, 同位次(删除线前)。动态子项无 key 字段,
       * 键帽自然留白 */
      { id: "transfer", label: "转移到", icon: { cls: "", use: "#i-external" }, kind: "submenu", subName: CTX_DYN_SUB },
      { id: "sep:d2", kind: "sep" },
      { id: "delete", label: "删除…", key: "act-delete", note: CTX_SEED_NOTE, icon: { cls: "", use: "#i-trash" }, danger: true, act: (vm) => vm.ctxDelete() },
    ],
    /* 整集整剧(shows.js openShowEpMenu/openShowMenu): 2026-10-20 起文案与 scope 无关
     * (整集/整剧统一成「启动 N 个种子」), scope 只剩目标集合的意义(在 menu.episode.hashes) */
    episode: [
      { id: "resume", label: "启动", key: "act-resume", note: CTX_SEED_NOTE, icon: { cls: "ico-play", use: "#i-play" }, act: (vm) => vm.actEpisode("resume") },
      { id: "pause", label: "停止", key: "act-pause", note: CTX_SEED_NOTE, icon: { cls: "ico-pause", use: "#i-pause" }, act: (vm) => vm.actEpisode("pause") },
      { id: "reannounce", label: "强制重新汇报", key: "act-reannounce", icon: { cls: "ico-sync", use: "#i-refresh" }, dyn: "reannounce", act: (vm) => vm.actEpisode("reannounce") },
      { id: "sep:d1", kind: "sep" },
      { id: "open-path", label: "打开目标文件夹", key: "act-open-folder", icon: { cls: "ico-folder", use: "#i-folder-open" }, act: (vm) => vm.openTargetPath("torrent", vm.menu.episode.hashes[0]) },
      { id: "transfer", label: "转移到", icon: { cls: "", use: "#i-external" }, kind: "submenu", subName: CTX_DYN_SUB },
      { id: "sep:d2", kind: "sep" },
      { id: "delete", label: "删除…", key: "act-delete", note: CTX_SEED_NOTE, icon: { cls: "", use: "#i-trash" }, danger: true, act: (vm) => vm.delEpisode() },
    ],
    /* 单种子(menu.hash): 一级 15 项(含「更多操作」「转移到」两个父项) + 5 线; 次级 10 项 + 2 线见 CTX_SUB_ITEM_DEFS */
    member: [
      { id: "resume", label: "启动", key: "act-resume", note: CTX_SEED_NOTE, icon: { cls: "ico-play", use: "#i-play" }, act: (vm) => vm.actTorrent("resume") },
      { id: "pause", label: "停止", key: "act-pause", note: CTX_SEED_NOTE, icon: { cls: "ico-pause", use: "#i-pause" }, act: (vm) => vm.actTorrent("pause") },
      { id: "reannounce", label: "强制重新汇报", key: "act-reannounce", icon: { cls: "ico-sync", use: "#i-refresh" }, dyn: "reannounce", act: (vm) => vm.actTorrent("reannounce") },
      { id: "sep:d1", kind: "sep" },
      { id: "info", label: "详细信息", key: "act-detail", icon: { cls: "ico-info", use: "#i-info" }, act: (vm) => vm.openTorrentDrawer(vm.menu.hash) },
      { id: "sep:d2", kind: "sep" },
      /* limits/skip_check 不映射(计划 §05, 同 multi 支口径) */
      { id: "limits", label: "速度限制…", icon: { cls: "ico-gauge", use: "#i-gauge" }, act: (vm) => vm.editLimits() },
      { id: "move", label: "设定位置…", key: "edit-move", icon: { cls: "ico-move", use: "#i-folder-open" }, act: (vm) => vm.editMove() },
      { id: "rename", label: "重命名…", key: "edit-rename", icon: { cls: "ico-rename", use: "#i-pencil" }, act: (vm) => vm.editRename() },
      { id: "meta", label: "标签/分类…", key: "act-meta", icon: { cls: "ico-tag", use: "#i-tag" }, act: (vm) => vm.openMetaDialog(vm.menu.hash) },
      /* 「标识」父项(S3/D14): 子项 = 当前映射序列出的 tag 源 + category 源标识(tag=remove_tags/add_tags, category=set_category 清除/先建后设; 动态, 见 CTX_MARK_SUB) */
      { id: "quickmark", label: "标识", icon: { cls: "ico-tag", use: "#i-layers" }, kind: "submenu", subName: CTX_MARK_SUB },
      { id: "sep:d3", kind: "sep" },
      { id: "recheck", label: "强制重新检查", key: "act-recheck", icon: { cls: "ico-recheck", use: "#i-refresh" }, act: (vm) => vm.torrentCmd("recheck", null, "强制重新检查") },
      { id: "skip_check", label: "跳过哈希校验…", icon: { cls: "ico-recheck", use: "#i-bolt" }, gate: "skip_check_menu", act: (vm) => vm.skipCheckTorrent() },
      { id: "export", label: "导出 .torrent", key: "export-torrent", icon: { cls: "ico-export", use: "#i-download" }, act: (vm) => vm.exportTorrent() },
      { id: "open-path", label: "打开目标文件夹", key: "act-open-folder", icon: { cls: "ico-folder", use: "#i-folder-open" }, act: (vm) => vm.openTargetPath("torrent", vm.menu.hash) },
      { id: "transfer", label: "转移到", icon: { cls: "", use: "#i-external" }, kind: "submenu", subName: CTX_DYN_SUB },
      { id: "sep:d4", kind: "sep" },
      /* 「更多操作」父项: 次级内容 = CTX_SUB_ITEM_DEFS.member; D7 次级无可见项时不渲染父项 */
      { id: "sub-more", label: "更多操作", icon: { cls: "ico-tune", use: "#i-sliders" }, kind: "submenu" },
      { id: "sep:d5", kind: "sep" },
      { id: "delete", label: "删除…", key: "act-delete", note: CTX_SEED_NOTE, icon: { cls: "", use: "#i-trash" }, danger: true, act: (vm) => vm.delTorrent() },
    ],
    /* 单组(ctxMenuKind() 兜底支): 目标 = 该组全部成员(组级六入口复用批量链, commands.js;
     * 2026-10-09 用户报「单组右键菜单缺选项」后按批量菜单同序同图标补齐) */
    group: [
      { id: "resume", label: "启动", key: "act-resume", note: CTX_SEED_NOTE, icon: { cls: "ico-play", use: "#i-play" }, act: (vm) => vm.act("resume") },
      { id: "pause", label: "停止", key: "act-pause", note: CTX_SEED_NOTE, icon: { cls: "ico-pause", use: "#i-pause" }, act: (vm) => vm.act("pause") },
      { id: "reannounce", label: "强制重新汇报", key: "act-reannounce", icon: { cls: "ico-sync", use: "#i-refresh" }, dyn: "reannounce", act: (vm) => vm.act("reannounce") },
      { id: "sep:d1", kind: "sep" },
      { id: "recheck", label: "强制重新检查", key: "act-recheck", icon: { cls: "ico-recheck", use: "#i-refresh" }, act: (vm) => vm.recheckGroup() },
      { id: "skip_check", label: "跳过哈希校验…", icon: { cls: "ico-recheck", use: "#i-bolt" }, gate: "skip_check_menu", act: (vm) => vm.skipCheckGroup() },
      /* limits 不映射(计划 §05, 同 multi/member 支口径) */
      { id: "limits", label: "速度限制…", icon: { cls: "ico-gauge", use: "#i-gauge" }, act: (vm) => vm.editLimitsGroup() },
      { id: "move", label: "设定位置…", key: "edit-move", icon: { cls: "ico-move", use: "#i-folder-open" }, act: (vm) => vm.editMoveGroup() },
      { id: "meta", label: "标签/分类…", key: "act-meta", icon: { cls: "ico-tag", use: "#i-tag" }, act: (vm) => vm.metaGroup() },
      /* 「标识」父项(S3/D14): 子项 = 当前映射序列出的 tag 源 + category 源标识(tag=remove_tags/add_tags, category=set_category 清除/先建后设; 动态, 见 CTX_MARK_SUB) */
      { id: "quickmark", label: "标识", icon: { cls: "ico-tag", use: "#i-layers" }, kind: "submenu", subName: CTX_MARK_SUB },
      { id: "export", label: "导出 .torrent", key: "export-torrent", icon: { cls: "ico-export", use: "#i-download" }, act: (vm) => vm.exportGroup() },
      { id: "sep:d2", kind: "sep" },
      { id: "open-path", label: "打开目标文件夹", key: "act-open-folder", icon: { cls: "ico-folder", use: "#i-folder-open" }, act: (vm) => vm.openTargetPath("group", vm.menu.key) },
      /* qb-traffic scope 口径差声明(计划 §05): 菜单项开该组口径(openQbGroup), Ctrl+\ 开全局口径
       * (openQbHistory) —— 同族抽屉不同范围, 动作族相同故键帽仍标; gate 关时整项不渲染, 键帽随行 */
      { id: "qb-traffic", label: "qB 口径流量图", key: "open-qb-traffic", icon: { cls: "", use: "#i-chart" }, gate: "qb_traffic", act: (vm) => vm.openQbGroup(vm.menu.key) },
      { id: "transfer", label: "转移到", icon: { cls: "", use: "#i-external" }, kind: "submenu", subName: CTX_DYN_SUB },
      { id: "sep:d3", kind: "sep" },
      { id: "delete", label: "删除…", key: "act-delete", note: CTX_SEED_NOTE, icon: { cls: "", use: "#i-trash" }, danger: true, act: (vm) => vm.delGroup() },
    ],
  };

  /* ---------------- 次级(level 1, 「更多操作」)注册表 ----------------
   * 现状仅 member 支有默认内容(FX-15 分层: qB 通用低频项); D7 四支统一次级 —— 其余三支次级
   * 默认为空, 用户可把任意支的项移入(移入即创建入口, 为空不显示)。 */
  const CTX_SUB_ITEM_DEFS = {
    member: [
      { id: "queue-top", label: "队列顶部", key: "queue-top", icon: { cls: "ico-queue", use: "#i-sort" }, act: (vm) => vm.torrentCmd("queue", { action: "top" }, "队列顶部") },
      { id: "queue-up", label: "向上移动队列", key: "queue-up", icon: { cls: "ico-queue", use: "#i-sort" }, act: (vm) => vm.torrentCmd("queue", { action: "up" }, "向上移动队列") },
      { id: "queue-down", label: "向下移动队列", key: "queue-down", icon: { cls: "ico-queue", use: "#i-sort" }, act: (vm) => vm.torrentCmd("queue", { action: "down" }, "向下移动队列") },
      { id: "queue-bottom", label: "队列底部", key: "queue-bottom", icon: { cls: "ico-queue", use: "#i-sort" }, act: (vm) => vm.torrentCmd("queue", { action: "bottom" }, "队列底部") },
      /* 次级默认线 token 用 s 前缀(sep:s1/s2): 与一级 d 前缀错开 —— 同支两层 token 恒唯一,
       * 跨层拖分隔线才不会被「目标层已有同名 token」的去重规则吞掉 */
      { id: "sep:s1", kind: "sep" },
      /* super-seeding/share-limits 是注册表空位(def:""): key 照填 —— 默认无键帽, 用户绑键后
       * 自动出现(计划 §05「空位」口径, G2) */
      { id: "super-seeding", labelText: "超级做种", key: "super-seeding", label: (vm) => (vm.menuTorrent().super_seeding ? "关闭超级做种" : "开启超级做种"), icon: { cls: "ico-super", use: "#i-shield" }, act: (vm) => vm.torrentCmd("super-seeding", { enable: !vm.menuTorrent().super_seeding }, vm.menuTorrent().super_seeding ? "关闭超级做种" : "开启超级做种") },
      { id: "force-start", labelText: "强制启动", key: "force-start", label: (vm) => (vm.menuTorrent().force_start ? "取消强制启动" : "强制启动"), icon: { cls: "ico-force", use: "#i-bolt" }, act: (vm) => vm.torrentCmd("force-start", { enable: !vm.menuTorrent().force_start }, vm.menuTorrent().force_start ? "取消强制启动" : "强制启动") },
      { id: "auto-tmm", labelText: "自动种子管理", key: "auto-tmm", label: (vm) => (vm.menuTorrent().auto_tmm ? "关闭自动种子管理" : "开启自动种子管理"), icon: { cls: "ico-tmm", use: "#i-shield" }, act: (vm) => vm.autoTmmToggle() },
      { id: "share-limits", label: "分享率限制…", key: "share-limits", icon: { cls: "ico-percent", use: "#i-percent" }, act: (vm) => vm.editShareLimits() },
      { id: "sep:s2", kind: "sep" },
      { id: "copy-name", label: "复制名称", key: "copy-name", icon: { cls: "ico-copy", use: "#i-copy" }, act: (vm) => vm.copyTorrentInfo("name") },
      { id: "copy-hash", label: "复制哈希", key: "copy-hash", icon: { cls: "ico-copy", use: "#i-copy" }, act: (vm) => vm.copyTorrentInfo("hash") },
      // copy-magnet 已退役(issue 26-11-09-0639): magnet_uri 入库即掩码(26-11-08-0043), 复制出的
      // 是 tr= 已掩的废链接; 用户拍板移除入口而非加端点回原文。存量布局里的 copy-magnet id 由
      // ctxMergeLayout 当未知 id 忽略(换版本不丢布局)。
    ],
  };

  /* 默认布局: 从定义序生成 —— 不写 web.ctx_menu 时四支与静态模板逐位一致(零漂移验收) */
  const DEFAULT_CTX_LAYOUT = {};
  for (const branch of CTX_BRANCHES) {
    DEFAULT_CTX_LAYOUT[branch] = {
      order: (CTX_ITEM_DEFS[branch] || []).map((d) => d.id),
      hidden: [],
      sub: { order: (CTX_SUB_ITEM_DEFS[branch] || []).map((d) => d.id), hidden: [] },
    };
  }

  /* ---------------- 纯函数面(注册表查询 / 布局合并 / 渲染解析) ----------------
   * 全部不碰 DOM 与 Vue —— node 单测电池(W2 守阵钉)与 W4 定制块共用同一份语义。 */

  function ctxIsSepToken(token) {
    return typeof token === "string" && token.indexOf("sep:") === 0;
  }

  function ctxDefsOf(branch, level) {
    return (level === 1 ? CTX_SUB_ITEM_DEFS[branch] : CTX_ITEM_DEFS[branch]) || [];
  }

  /* (分支, token) -> 定义; 两层合查(跨层移动后项的"家"在另一层, 同支两层 token 恒唯一) */
  function ctxDefById(branch, id) {
    const defs = (CTX_ITEM_DEFS[branch] || []).concat(CTX_SUB_ITEM_DEFS[branch] || []);
    for (const d of defs) if (d.id === id) return d;
    return null;
  }

  /* 一层布局合并(支级或次级): 用户序优先, 未入序项按定义序补尾, 隐藏集独立。
   *   - 接受 token = 本层定义 | 对层定义(跨层移动的落点) | sep token(用户添加的线)
   *   - 用户序里的未知 id(注册表没有/已退役)忽略 —— 换版本不丢布局(列偏好同款韧性)
   *   - 补尾跳过 claimedElsewhere(对层用户序已认领的 id): 跨层移走 ≠ 缺省补回原层
   *   - 隐藏项(含 sep token)仍在 order 占位: 勾选恢复即归位(与 colHidden 同款)
   */
  function ctxMergeLayer(branch, level, layerCfg, claimedElsewhere) {
    const defs = ctxDefsOf(branch, level);
    const hidden = new Set(
      layerCfg && Array.isArray(layerCfg.hidden) ? layerCfg.hidden.filter((t) => typeof t === "string") : []
    );
    const byId = new Map();
    for (const d of defs) byId.set(d.id, d);
    const order = [];
    const seen = new Set();
    const userOrder = layerCfg && Array.isArray(layerCfg.order) ? layerCfg.order : null;
    if (userOrder) {
      for (const token of userOrder) {
        if (typeof token !== "string" || !token || seen.has(token)) continue;
        if (byId.has(token) || ctxDefById(branch, token) || ctxIsSepToken(token)) {
          order.push(token);
          seen.add(token);
        }
      }
    }
    for (const d of defs) {
      if (!seen.has(d.id) && !(claimedElsewhere && claimedElsewhere.has(d.id))) {
        order.push(d.id);
        seen.add(d.id);
      }
    }
    return { order, hidden };
  }

  /* 一支的完整合并布局: { order, hidden, sub: { order, hidden } }; cfg 缺省/畸形 = 默认布局。
   * 两层必须一起合: 补尾的"claimedElsewhere"取自对层用户序, 否则跨层移走的项会被补回原层。 */
  function ctxMergeLayout(branch, cfg) {
    const branchCfg = cfg && typeof cfg === "object" && !Array.isArray(cfg) ? cfg[branch] : null;
    const subCfg = branchCfg && typeof branchCfg === "object" && !Array.isArray(branchCfg) ? branchCfg.sub : null;
    const topUser = branchCfg && Array.isArray(branchCfg.order) ? branchCfg.order : null;
    const subUser = subCfg && Array.isArray(subCfg.order) ? subCfg.order : null;
    const topClaimed = new Set((subUser || []).filter((t) => typeof t === "string"));
    const subClaimed = new Set((topUser || []).filter((t) => typeof t === "string"));
    const top = ctxMergeLayer(branch, 0, branchCfg, topClaimed);
    const sub = ctxMergeLayer(branch, 1, subCfg, subClaimed);
    return { branch, order: top.order, hidden: top.hidden, sub: { order: sub.order, hidden: sub.hidden } };
  }

  /* 一层可执行项数(隐藏 + 门控之后; 供 D7「次级为空不显示入口」判定)。
   * 分隔线(默认线/用户线)与结构项都不占数: 只剩线的次级 = 空次级 —— 空面板拖两条线比
   * 单选项更残(D7 初衷), 不渲染「更多操作」父项; 线在配置里休眠, W4 定制块可见可恢复。 */
  function ctxLayerVisibleCount(branch, level, layer, flags) {
    let n = 0;
    for (const token of layer.order) {
      if (layer.hidden.has(token)) continue;
      if (ctxIsSepToken(token)) continue; // 线是结构不是项(默认线 id 亦以 sep: 开头, 先行滤)
      const def = ctxDefById(branch, token);
      if (!def) continue; // 未知 token: 渲染层容忍(照常渲染线), 计数层不计
      if (def.kind === "submenu") continue; // 结构项不占可见数
      if (def.gate && !ctxGateOk(def.gate, flags)) continue;
      n += 1;
    }
    return n;
  }

  function ctxGateOk(gate, flags) {
    const key = CTX_GATE_FLAG[gate];
    return key ? !!(flags && flags[key]) : true;
  }

  /* 动态 submenu 子项解析(名字 -> vm 单点; 无供给方/未知名字回落空数组, 父项仍由注册表渲染):
   *   CTX_DYN_SUB  -> transfer_flow.js::ctxTransferMenuItems
   *   CTX_MARK_SUB -> visual_markers_menu.js::ctxMarkMenuItems */
  function ctxDynSubItems(sub, vm) {
    if (!vm) return [];
    if (sub === CTX_DYN_SUB && typeof vm.ctxTransferMenuItems === "function") return vm.ctxTransferMenuItems();
    if (sub === CTX_MARK_SUB && typeof vm.ctxMarkMenuItems === "function") return vm.ctxMarkMenuItems();
    return [];
  }

  /* 渲染解析: 合并布局 -> 可见渲染项数组(顺序即渲染序)。
   *   - hidden 滤除(槽位在 order 里保留, 不重排)
   *   - gate 滤除(flags 关 = v-if 不渲染; 与模板 v-if 语义逐字同径)
 *   - submenu 父项: 注册表次级(advanced)无可见项时不渲染(D7, 单选项菜单 = 半残 UI); 动态
 *     submenu(CTX_DYN_SUB / CTX_MARK_SUB)无注册表次级, 父项恒渲染(子项由 vm 单点供给, 含空态); 次级层
 *     itself 不渲染 submenu(结构项不可嵌套, 定制块亦不提供它的跨层移动)
 *   - 动态 label / 置灰态(gated)在此就地求值(vm = Vue 实例, 响应式依赖随渲染收集);
 *     submenu 父项就地解析出 subName + subItems(模板一个骨架消费两种质料)
   */
  function ctxRenderLayer(branch, level, flags, vm) {
    /* 键帽草稿快照(计划 26-11-12-0344 S2, I1): 一层渲染一取 —— 与设置键位面板同源
     * window.AQB_KEYS.load() 同步快照(菜单是低频开层渲染, 不缓存); 用户在设置页改绑/清空后
     * 重开菜单即跟随。沙箱无 AQB_KEYS 时(未 eval shortcuts.js 的其它沙箱)回 null,
     * kbSerialWithDraft 回落模板基准键位。 */
    const draft = window.AQB_KEYS && typeof window.AQB_KEYS.load === "function" ? window.AQB_KEYS.load() : null;
    const merged = ctxMergeLayout(branch, flags && flags.ctx_menu);
    const layer = level === 1 ? merged.sub : merged;
    const out = [];
    for (const token of layer.order) {
      if (layer.hidden.has(token)) continue;
      const def = ctxDefById(branch, token);
      if (!def) {
        if (ctxIsSepToken(token)) out.push({ id: token, kind: "sep", label: "", note: "", icon: null, cls: "", gated: false, title: "", act: null, level });
        continue;
      }
      if (def.kind === "submenu") {
        if (level === 1) continue; // 次级里不渲染 submenu 父项(不可嵌套)
        if ((def.subName || CTX_SUB_NAME) === CTX_SUB_NAME
          && ctxLayerVisibleCount(branch, 1, merged.sub, flags) === 0) continue; // D7: 注册表次级空不显示入口
        // 动态 submenu(CTX_DYN_SUB/CTX_MARK_SUB)无注册表次级: 子项恒由 vm 单点供给(含空态), 父项恒渲染
      }
      if (def.gate && !ctxGateOk(def.gate, flags)) continue;
      const item = ctxRenderItem(def, vm, level, draft);
      if (def.kind === "submenu") {
        const sub = def.subName || CTX_SUB_NAME;
        item.subName = sub;
        item.subItems = sub === CTX_SUB_NAME
          ? ctxRenderLayer(branch, 1, flags, vm)  // 注册表次级 = 「更多操作」内容
          : ctxDynSubItems(sub, vm);              // 动态子项(转移目标/标识列表), 各自 vm 单点
      }
      out.push(item);
    }
    return out;
  }

  /* 菜单项键帽取数(计划 26-11-12-0344 S2, I1 单点链): key 字段 -> AQB_SHORTCUT_DEFS 条目 ->
   * kbShortcutDisplay(kbSerialWithDraft(模板基准 def ⊕ 用户草稿 overrides) 空串判定 ⊕
   * kbDisplayName) —— 与设置键位面板/Shift+/ 帮助浮层同一条取数链, 不许第二套逻辑。
   * 无 key 字段(四条不映射项/动态子项)与未绑定(含注册表空位 def:"" 与用户显式清空)一律空串,
   * 消费方据此不产出键帽字段(I5 留白)。加载序上 ctx_menu.js 在 shortcuts.js 之前, 故注册表
   * 与取数链都是**渲染时**解引用(全局词法域, 与 shortcuts_panel.js 裸引用同范式); 沙箱里
   * shortcuts.js 未 eval 时静默回空串 —— 键帽渲染面由 eval 两侧文件的扩展电池守。
   * danger 项键帽照常显示(D5: 动作有确认框兜底)。 */
  function ctxKeycapOf(def, draft) {
    if (!def.key) return "";
    const table = typeof AQB_SHORTCUT_DEFS === "undefined" ? null : AQB_SHORTCUT_DEFS;
    const entry = table && Array.isArray(table) ? table.find((it) => it.id === def.key) : null;
    return typeof kbShortcutDisplay === "function" ? kbShortcutDisplay(entry, draft) : "";
  }

  function ctxRenderItem(def, vm, level, draft) {
    const item = {
      id: def.id,
      kind: def.kind || "item",
      label: typeof def.label === "function" ? def.label(vm) : def.label,
      /* 灰色后缀(如「42 个种子」): 与 label 同一次渲染求值 —— 菜单对象替换才换作用域(D5) */
      note: typeof def.note === "function" ? def.note(vm) : (def.note || ""),
      icon: def.icon || null,
      cls: def.danger ? "danger" : "",
      gated: false,
      title: "",
      act: def.act || null,
      level,
    };
    if (def.dyn === "reannounce" && vm && typeof vm.reannounceMenuGate === "function") {
      const gate = vm.reannounceMenuGate();
      item.gated = !gate.ok;
      /* title 保留为原因数据(测试/行为层口径), 但模板不绑定 :title —— 置灰项完全禁用,
       * 不弹 tooltip; 行为层 _guardReannounce 另给 toast 兜底其它入口(键盘/面板)。 */
      item.title = gate.title || "";
    }
    /* 键帽字段(S2, I1 现算): 有键位才产出 —— 只增字段不改既有字段, 既有消费方兼容;
     * 空串(未绑定/无 key)不产出该字段, 模板 v-if 不渲染键帽但 .ctx-text flex 吃满整行,
     * 右缘对齐位保留(I5)。 */
    const kbd = ctxKeycapOf(def, draft);
    if (kbd) item.kbd = kbd;
    return item;
  }

  /* 下一个用户分隔线 token(sep:uN, N = 当前层最大 + 1, 不复用已删 id) —— W4 定制块「+ 添加分隔线」 */
  function ctxNextSepToken(tokens) {
    let max = 0;
    for (const t of tokens || []) {
      const m = /^sep:u(\d+)$/.exec(t || "");
      if (m) max = Math.max(max, parseInt(m[1], 10));
    }
    return "sep:u" + (max + 1);
  }

  window.AQB_CTX_MENU_REG = {
    CTX_BRANCHES,
    CTX_SUB_NAME,
    CTX_DYN_SUB,
    CTX_MARK_SUB,
    CTX_ITEM_DEFS,
    CTX_SUB_ITEM_DEFS,
    DEFAULT_CTX_LAYOUT,
    ctxIsSepToken,
    ctxDefsOf,
    ctxDefById,
    ctxMergeLayer,
    ctxMergeLayout,
    ctxLayerVisibleCount,
    ctxRenderLayer,
    ctxNextSepToken,
  };

  /* ---------------- Vue mixin(app.js 末尾 app.mixin(window.AQB_CTX_MENU)) ----------------
   * 模板(W3)消费: ctxItems(branch) / ctxSubItems(branch) / ctxRun(it)。
   * 方法而非 computed: 带分支参数; 列表 ≤15 项, 无缓存必要, 响应式依赖(flags/menu)随渲染收集。 */
  window.AQB_CTX_MENU = {
    methods: {
      /* 一级可见项(含 sep 与「更多操作」父项); 支名由模板侧的 ctxMenuKind() 传入, 这里只按支取名 */
      ctxItems(branch) {
        return window.AQB_CTX_MENU_REG.ctxRenderLayer(branch, 0, this.flags, this);
      },
      /* 次级可见项(「更多操作」子面板); 空数组时模板不渲染父项(D7) */
      ctxSubItems(branch) {
        return window.AQB_CTX_MENU_REG.ctxRenderLayer(branch, 1, this.flags, this);
      },
      /* 点击分派: 原方法调用逐字平移(act 闭包捕获 vm), 关闭菜单等行为仍在各原方法内。
       * 置灰项(gated)完全禁用 —— 样式层 pointer-events:none 真禁点击, 这里再短路 act
       * (零动作/零 toast, 即使经程序或辅助技术触发), 与 popovers.html c.disabled 同款双保险。 */
      ctxRun(it) {
        if (!it || it.gated) return;
        if (typeof it.act === "function") it.act(this);
      },
    },
  };
})();
