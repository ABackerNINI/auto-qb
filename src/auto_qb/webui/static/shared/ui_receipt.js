/* auto-qb WEB UI · 结构化回执文案单点(计划 26-12-13-1656 §3.7, D8 四规则; S1b)
 *
 * 四规则: 一句结论一句原因(同一句不出现两遍); 失败固定为「{动作}失败」+「{动作}未生效，
 * 目标保持原状态」; 超时不当失败, 说「结果未知, 可能仍在执行」; 分流只认结构化字段
 * (r.timeout / r.code), 不认文案关键词。
 *
 * 三个 helper 只拼句式, 业务词由各流程常量对象提供:
 *   verb  动作短语(如「更新限速」)  done 完成态短语(如「限速已更新」)
 *   extra 可选: { seconds, known: {code: {title, detail}}, reason, detail }
 *     known 命中 -> 该流程自己的两句(如跳检被闸门拒绝), 不再走通用失败档;
 *     reason    -> 覆盖通用失败档的原因句(缺省取 r.error);
 *     detail    -> 覆盖部分档的下一步句(缺省走 PARTIAL_DETAIL_DEFAULT)。
 * 签名纯加法: 第三/四参缺省即可, 投递层 S1c 再逐个改调用点。
 *
 * !声明形态照 shared/wording.js: `const AQB_RECEIPT = {...}; window.AQB_RECEIPT = AQB_RECEIPT;`
 *   (避开 _scan_mixin_wiring 的 `window.X = {` 注册正则 —— 回执模块不是 Vue mixin)。
 * !装载序: 与 structured_dialog.js 同批排在 app.js 之前(四皮肤 tpl-manifest 已登记)。
 */
const AQB_RECEIPT = {
  /* 通用文案常量(句式碎片单点, 不在方法内拼业务句) */
  WORD: {
    OK_TAIL: "，目标状态以本轮回执为准。",
    TIMEOUT_TITLE_TAIL: "结果未知",
    TIMEOUT_PREFIX: "等待回执超时（",
    TIMEOUT_SUFFIX: " 秒），命令可能仍在执行；列表下一轮轮询会反映真实状态。",
    TIMEOUT_SECONDS: 40,
    FAIL_TITLE_TAIL: "失败",
    FAIL_SEMI: "；",
    FAIL_TAIL: "未生效，目标保持原状态。",
    PARTIAL_HEAD: "完成 ",
    PARTIAL_MID: " 个，失败 ",
    PARTIAL_TAIL: " 个",
    PARTIAL_DETAIL_DEFAULT: "失败的仍保持选中，可以就地重试。",
    FAIL_REASON_DEFAULT: "qB 拒绝了请求",
  },

  /* 成功档: 标题与明细都用 done, 明细再补一句「以本轮回执为准」, 同一句不重复两遍。 */
  _rcOk(verb, done, extra) {
    const w = AQB_RECEIPT.WORD;
    return { title: done, detail: String(done == null ? "" : done) + w.OK_TAIL };
  },

  /* 失败档三档(只认结构化字段):
   *   1. r.timeout        -> 结果未知(不当失败); 秒数取 extra.seconds / r.seconds / 常量缺省
   *   2. r.code 命中 known -> 流程自己的两句
   *   3. 其余             -> {动作}失败; 原因一句 + 固定尾句 */
  _rcFail(verb, done, r, extra) {
    const w = AQB_RECEIPT.WORD;
    const rr = r || {};
    const ex = extra || {};
    const v = String(verb == null ? "" : verb);
    if (rr.timeout) {
      const secs = ex.seconds != null ? ex.seconds : (rr.seconds != null ? rr.seconds : w.TIMEOUT_SECONDS);
      return {
        title: v + w.TIMEOUT_TITLE_TAIL,
        detail: w.TIMEOUT_PREFIX + secs + w.TIMEOUT_SUFFIX,
      };
    }
    if (rr.code && ex.known && ex.known[rr.code]) {
      const k = ex.known[rr.code];
      return { title: k.title, detail: k.detail };
    }
    const reason = ex.reason || rr.error || w.FAIL_REASON_DEFAULT;
    return {
      title: v + w.FAIL_TITLE_TAIL,
      detail: reason + w.FAIL_SEMI + v + w.FAIL_TAIL,
    };
  },

  /* 部分档: 标题给完成/失败个数, 明细给该流程的下一步(extra.detail, 缺省走通用句)。 */
  _rcPartial(verb, ok, fail, extra) {
    const w = AQB_RECEIPT.WORD;
    const v = String(verb == null ? "" : verb);
    const ex = extra || {};
    return {
      title: v + w.PARTIAL_HEAD + ok + w.PARTIAL_MID + fail + w.PARTIAL_TAIL,
      detail: ex.detail || w.PARTIAL_DETAIL_DEFAULT,
    };
  },
};

window.AQB_RECEIPT = AQB_RECEIPT;
