/* auto-qb WEB UI · 跨维度文案词表单点(方案 26-12-04 §04 S4)
 *
 * 权威来源:
 *   - D8 qB 桌面 GUI 权威词条 + issue 26-12-03-1305 留痕(qB 红线, 审计"下载者/做种中"是误报):
 *       num_leechs = "用户", stalledUP = "做种", moving = "移动中" —— 三个词值一字不改。
 *   - issue hr-term-source: H&R 全大写; D8: Tracker 统一词(全库无「追踪器」)。
 *   - 项目自有"整组迁移"概念(plan 26-11-04-1042/26-11-21-1600): RELOCATE_* 词值被
 *     tests/unit/test_webui_relocate_visibility.py + backend relocate_units.py + e2e 硬钉, 原样收口。
 *
 * 收口的 12 类概念(键名按概念分命名空间, 禁止跨概念合并):
 *   1  STATE_TEXT / SEEDING_STATES   qB 原始 state -> 徽章展示词(17 键, 三份 general 变体共用)
 *   2  RELOCATE_STATE_TEXT / RELOCATE_FINALIZE_TEXT  项目整组迁移展示词(与 1 的 qB state 不同概念!)
 *   3  HR                            H&R 统一词(全大写)
 *   4  TRACKER                       Tracker 统一词(D8 权威, 不新造「追踪器」)
 *   5  TIER_LABEL                    tier 列头(qB 字段名, 不擅自换「层级」)
 *   6  UPLOADED_LABEL                uploaded /「已上传」族
 *   7  STATE_WORDS                   已暂停/已停止/排队/校验中 等状态词(各消费点原词值, 互不统一)
 *   8  QB_PEER_WORDS                 用户 / 做种数(qB 权威词, 原样)
 *   9  PUNCT                         界面文案半角 -> 全角标点口径
 *   10 STATE_CN                     内部 state token -> 中文显示映射(消除 token 直出)
 *   11 TAG_SPLIT_RE                 标签输入分隔符口径(中英文逗号兼容)
 *   12 BIZ_NOUNS                    分组 / 辅种 业务名词(吸收 app.js 的 L10N_GROUP 单点)
 *
 * !声明形态: 必须是 `const AQB_WORDING = {...}; window.AQB_WORDING = AQB_WORDING;`
 *  (不用 `window.AQB_WORDING = {` 开头, 避开 _scan_mixin_wiring 的 mixin 注册正则)。
 * !本文件只收口词, 不收口判据/状态集: transfer_flow 的 TR_GATE_* / 三份 STATE_TEXT 键 /
 *  CSS class / data-* 属性都是内部标识, 不因文案收敛而改名。
 * !装载序: 在四份 index.html 的 tpl-manifest.scripts 里排在三条 drawer_tpl 之前(Vue vendor 之后)。
 */
const AQB_WORDING = {
  /* 1. qB 原始 state -> 展示文案(17 键; 与经典链 stateText 的成员视图口径独立, 只覆盖常见值)
   *    三份 general 变体 local const 已删, 消费点变量名 STATE_TEXT 保持不变(零改)。 */
  STATE_TEXT: {
    uploading: "做种", stalledUP: "做种", forcedUP: "强制做种",
    downloading: "下载", stalledDL: "等待", forcedDL: "强制下载", metaDL: "下载元数据",
    pausedUP: "已完成", pausedDL: "已停止",
    queuedUP: "排队", queuedDL: "排队",
    checkingUP: "校验", checkingDL: "校验", checkingResumeData: "校验恢复数据",
    allocating: "分配中", moving: "移动中", errored: "错误",
  },
  SEEDING_STATES: ["uploading", "stalledUP", "forcedUP"],

  /* 2. 项目"整组迁移"命名空间 —— 与上面 qB state 的 moving:"移动中" 是两个不同概念:
   *    这里是本程序自己发起的整组迁移(迁移中/待收尾/迁移失败...), 不因同 token 合并。
   *    词值逐字照抄 decorate.js:48-53/61-64, 不改(单测/backend/e2e 硬钉)。 */
  RELOCATE_STATE_TEXT: {
    moving: "迁移中", pending_finalize: "待收尾", failed: "迁移失败",
    mixed: "迁移多任务", done: "已完成", cancelled: "已撤销",
    superseded: "被接管(历史)",
    foreign: "旧路径外部种子",
  },
  RELOCATE_FINALIZE_TEXT: {
    await_window: "qB 下线等改写窗",
    await_recheck: "已改写待回连核验",
  },

  /* 3~6. 全局统一词: 权威词条, 消费点原文案不变 */
  HR: "H&R",                    // issue hr-term-source: 全大写, 不写 HR / H&r
  TRACKER: "Tracker",           // D8: 全库无「追踪器」
  TIER_LABEL: "tier",           // qB 字段名, 不擅自改「层级」
  UPLOADED_LABEL: "已上传",      // app.js 5 处列头 + drawer_rows.js 等, 词值原样

  /* 7. 状态词族: 保留各消费点现有词值, 只在词表集中定义 —— 「已暂停」与「已停止」是不同状态语义,
   *    不借本批统一成一个词; 校验中/排队同理。 */
  STATE_WORDS: {
    paused: "已暂停", stopped: "已停止", queued: "排队", checking: "校验中",
    error: "错误", seeding: "做种", downloading: "下载",
  },

  /* 8. qB 权威词(issue 26-12-03-1305 红线): num_leechs「用户」/ 做种数「做种数」, 一字不改 */
  QB_PEER_WORDS: {
    num_leechs: "用户",
    num_seeds: "做种数",
  },

  /* 9. 界面文案标点口径: 中文文案里的半角 ( ) , ; : 改全角(代码语法/列名/路径/正则不动) */
  PUNCT: {
    COMMA: "，", SEMICOLON: "；", COLON: "：", LPAREN: "（", RPAREN: "）",
  },

  /* 10. 内部 token -> 中文显示映射: 消除 transfer_flow 的三处 token 直出;
   *     missingFiles 复用 decorate.js:147 的既有权威词「丢失文件」, 其余取 STATE_TEXT 同口径。
   *     映射不到时消费点保留原 code 兜底(内部 code, 非英文直出文案)。 */
  STATE_CN: {
    missingFiles: "丢失文件",
    metaDL: "下载元数据", downloading: "下载", stalledDL: "等待",
    queuedDL: "排队", checkingDL: "校验", allocating: "分配中", forcedDL: "强制下载",
    uploading: "做种", stalledUP: "做种", forcedUP: "强制做种",
    pausedUP: "已完成", stoppedUP: "已停止", queuedUP: "排队",
    checkingUP: "校验", checkingResumeData: "校验恢复数据",
    pausedDL: "已停止", stoppedDL: "已停止", error: "错误", errored: "错误",
    moving: "移动中",
  },

  /* 11. 标签分隔符口径: 与 dialogs.js:238/394 同款, 中英文逗号都拆 */
  TAG_SPLIT_RE: /[,\uFF0C]/,

  /* 12. 业务名词: 吸收 app.js:723 的 L10N_GROUP 单点到本表, 消费点仍读同名常量 */
  BIZ_NOUNS: {
    GROUP: "分组",
    SEED_GROUP: "辅种",
  },
};

window.AQB_WORDING = AQB_WORDING;
