/* ---------------- qb_traffic_store.js: 流量图数据层(快照缝 S1, plan 26-12-07-1911) ----------------
 * 唯一写入口: 产出 Object.freeze 快照(points/tail/changes/seq), 浏览器 script 标签与
 * node eval(fs.readFileSync(...)) 直读均可见; 摄取纯函数逐字迁自 chart.js, 语义零改动。 */

var QBTrafficStore = (function () {
  "use strict";

  /* ---------------- SSE 事件合并(T4a, plan 26-11-18-0037; 模块级纯函数供 node 电池) ----------------
   * 数据合并语义(D9/任务钉面): 事件点 = per-tick 样本真值 -> 显示列**尾点更新/追加** ——
   * 显示列 = GET 组点列 + 事件样本点作为「最新测量」尾点; 每 tick 尾点被新事件点替代推进
   * (这就是「步进」); 事件点不折叠组, 由 30s 对账 GET 与断档重拉把列折叠归位到组粒度。
   * F1(INV-1, plan 26-11-26-2333)换代: k>1 窗(schema=2 + stride>1)显示列由折叠派生重建
   * (_qbFoldColumn, 原始点不入列), 本函数的 points 面只服务 k=1/无 stride 回落 —— k>1 时
   * points 面写入被同帧折叠重建整体顶替, 尾缓冲面(tail)是唯一长效产物(折叠输入)。
   * _qbStreamAppend 的四条分支:
   *   t === 列末 t  -> 尾点替代(同 tick 重发/尾组刷新); 同值重发 = 零变化(返回 false, 不触发重画);
   *                    k>1 = 折叠面: 尾缓冲同位 entry 才改写(provenance 门), 不触显示列;
   *   t >  列末 t   -> 追加「最新测量」尾点(步进); 超预算从头截断(见常量注 —— 防御面);
   *   t <  列末 t   -> allowMid(schema=2 流)时**中段同 t 原位改写**(F2 修正帧, plan
   *                    26-11-26-2333: 修正点 = 后端对已派发点的追溯改写, 同 t 异值 —— 无同
   *                    位点(GET 已折叠区间/列头外)仍丢弃, 不回退不插入); k>1 = 折叠面: 落点
   *                    判据 = 尾缓冲同位 entry(显示列恒组粒度无逐样本同位), 命中改写尾缓冲;
   *                    否则丢弃(GET 竞态纪律: 快照晚于事件时按 ts 归并, 不得回退)。
   * tail = 未折叠事件尾点缓冲(k>1 = 折叠输入面: 显示列 = fold(基础列, 本缓冲); k=1 = GET
   * 落袋时按 t > GET 列末 t 归并回显示列的未折叠尾点); 缓冲与显示列同容量界。空值点
   * (dl/up = null)照事件原样透传(缺口真值)。
   * 修正帧幂等面(F2): 修正点携绝对值(非增量), 重复到达的同 t 修正点原位改写一次 —— 同值
   * 即零变化返回 false, 不叠加不重画。
   * !本函数只增尾不剪头 —— 头部陈旧点由调用面(_qbStreamFrame)按保留窗剪(修剪线 = 视口锚 −
   * (span_s + 2×组距), 锚缺/无效回落尾点, _qbTrimStaleHead 单点 —— 尾锚显式视口不变量(2):
   * 余量由数据层承担, GET 落地经 _qbStreamOnLoad 历史保留合并回填); 降级 GET 轮询/对账落袋
   * 整列替换 + 保留合并, 不经修剪面。 */
  function _qbPointEq(a, b) {
    return a.t === b.t
      && (a.dl == null ? b.dl == null : a.dl === b.dl)
      && (a.up == null ? b.up == null : a.up === b.up);
  }
  function _qbStreamAppend(points, tail, p, cap, book, allowMid, stride) {
    const q = {
      t: Number(p && p.t),
      dl: p && p.dl == null ? null : Number(p.dl),
      up: p && p.up == null ? null : Number(p.up),
    };
    if (!(q.t > 0)) return false;
    const n = points.length;
    const last = n ? points[n - 1] : null;
    // k>1 落点 provenance 门(评审轮3#2): 列末同 t 分支同受门 —— GET 活尾组点 t = cut,
    // 「GET 后 si 内步进收口/短断连重连帧」的修正点 t 恰 == cut 时会把 k 样本聚合覆写成
    // 单槽值; 只准改写尾缓冲有同位 entry 的点(事件派发面)。新样本 t 恒 > cut(同 tick
    // 重发面尾缓冲必有同位项, 不误伤既有尾组刷新); k=1 列每点恒单样本, 不设门。
    let tailSame = -1;
    if (stride > 1) {
      let j = tail.length - 1;
      while (j >= 0 && tail[j].t > q.t) j--;
      if (j >= 0 && tail[j].t === q.t) tailSame = j;
    }
    if (last && q.t === last.t) {
      if (stride > 1) {
        // F1 折叠面(k>1): 列末 = 活尾组点(组粒度聚合), 同 t 修正点不准单槽覆写聚合 ——
        // 尾缓冲有同位 entry(上方 provenance 门)才改写尾缓冲, 显示列由折叠重建拾取; 无
        // 同位丢弃走 30s 对账。k=1 列每点恒单样本, 不设门(逐样本直通)。
        if (tailSame < 0) return false;
        if (_qbPointEq(tail[tailSame], q)) return false;
        tail[tailSame] = q;
        return true;
      }
      if (_qbPointEq(last, q)) return false;
      points[n - 1] = q;
    } else if (!last || q.t > last.t) {
      points.push(q);
      if (points.length > cap) points.splice(0, points.length - cap);  // 预算防御(常量注)
    } else if (allowMid) {
      if (stride > 1) {
        // F1 折叠面(k>1)中段修正: 显示列恒组粒度(折叠派生, 无逐样本同位点), 落点判据 =
        // 尾缓冲同位 entry(事件派发面, B1 评审 r1#5 门语义) —— 命中改写尾缓冲(折叠重建
        // 拾取), 未命中丢弃不回退不插入走 GET 对账; 同值幂等零变化。
        let j = tail.length - 1;
        while (j >= 0 && tail[j].t > q.t) j--;
        if (j < 0 || tail[j].t < q.t) return false;
        if (_qbPointEq(tail[j], q)) return false;
        tail[j] = q;
        return true;
      }
      // k=1 逐样本列(既有面): F2 修正帧中段同 t 原位改写(降序倒扫: 修正点目标恒在近期
      // 尾部区域, 扫描有界); 无同位点丢弃 —— 不得回退不得插入, 同值幂等零变化。
      let i = n - 1;
      while (i >= 0 && points[i].t > q.t) i--;
      if (i < 0 || points[i].t < q.t) return false;
      if (_qbPointEq(points[i], q)) return false;
      points[i] = q;
      if (book !== false) {
        // 尾缓冲同位改写(未折叠事件真值随改写同步 —— GET 落袋归并取缓冲值); 无同位
        // entry(t <= GET cut 已折叠 / 缓冲已截断)不入 —— 修正点不外溢缓冲界。
        let j = tail.length - 1;
        while (j >= 0 && tail[j].t > q.t) j--;
        if (j >= 0 && tail[j].t === q.t) tail[j] = q;
      }
      return true;
    } else {
      return false;  // 乱序旧点: 不得回退(旧 schema/agg 段窗 allowMid 缺省 false 回落现行为)
    }
    if (book !== false) {
      const lt = tail.length ? tail[tail.length - 1] : null;
      if (lt && q.t === lt.t) tail[tail.length - 1] = q;
      else if (tailSame >= 0) tail[tailSame] = q;  // k>1 门面: 同位 entry 未必居末
      else if (!lt || q.t > lt.t) {
        tail.push(q);
        if (tail.length > cap) tail.splice(0, tail.length - cap);
      }
    }
    return true;
  }

  // 保留窗头部修剪: 节注留在 qb_traffic_chart.js 消费侧(逐字迁移函数体), 纯函数面不读 meta。
  function _qbTrimStaleHead(points, keepS, anchorT) {
    const s = Number(keepS);
    if (!(s > 0) || !points || points.length < 2) return points;
    const tailT = Number(points[points.length - 1] && points[points.length - 1].t);
    if (!(tailT > 0)) return points;  // 尾点无 t(旧契约形): 修剪线无处锚, 不剪(调用方门已滤)
    // 修剪线锚 = 显示视口锚(anchorT, 单调)优先, 尾点回落 —— 单列恒等的列不变量实为
    // [anchor − (span + margin), anchor]: 锚领先尾时(旧窗响应落袋后重放尾滞后), 尾锚修剪会
    // 把列头剪到视口左缘右侧 = G-B 左缺口回潮(e2e A2-24h 实证); 锚=尾时两者同形。F5-4 起锚
    // 语义 = 显示视口锚(在途滑动取 _qbAnimAnchorAt 在途位, S4-6: 目标锚领先显示位会吃掉左缘
    // 余量 —— delta=2 形态恰压线), 调用面换算传入(本函数纯函数面不读图记录)。
    const line = (Number(anchorT) > 0 ? Number(anchorT) : tailT) - s;
    let cut = 0;
    for (let i = 0; i < points.length - 1; i++) {
      const t = Number(points[i] && points[i].t);
      if (!(t > 0) || t >= line) break;  // 无 t 点(防御)与首个窗内点即停 —— 其后一概保留
      cut = i + 1;
    }
    return cut > 0 ? points.slice(cut) : points;
  }

/* GET 落地历史保留合并(左缘裁剪数据面; 模块级纯函数供 node 电池):
 * GET 整列替换会把余量列清空(后端响应 = 名义窗 [t0, t1], 窗外前缀不产组点), 下一笔滑动若恰
 * 被本 GET 打断在途, 视口左缘落在列首左侧 -> 左缺口(G-B)。保留: 旧 store 列中小于新列头且
 * >= 余量线的真值点(真实历史观测, 与后端窗首回看同源, 不造数)并入列头 —— 数据层等价替代
 * 补点携带(F5 退役), 无状态无门; 未打断(锚已收敛)时新列头 == 视口左缘, 保留集恒空(零成本)。
 * 返回保留点数组(引用旧列点对象 —— 点 dict 只读共享); 调用方 concat 在新列头部(保留点 t 全
 * 小于新列头, 升序不破)。 */
function _qbRetainHistory(oldPts, newPts, keepLine) {
  if (!oldPts || !oldPts.length || !newPts || !newPts.length) return [];
  const head = Number(newPts[0] && newPts[0].t);
  if (!(head > 0)) return [];
  const out = [];
  for (const p of oldPts) {
    const t = Number(p && p.t);
    if (t > 0 && t < head && t >= keepLine) out.push(p);
  }
  return out;
}

/* ---------------- F1 活尾组折叠(INV-1, plan 26-11-26-2333 §03 F1 / §04 S2) ----------------
 * 不变量 INV-1: 显示列任意时刻 = 组脊柱点列 + 至多一个「活尾组」点(组距粒度), 原始样本
 * 永不直接入列; 活尾组值 = 组内已落样本真实均值(Sigma delta / Sigma dt), 组闭合即落为脊柱点。
 *
 * 折叠形态 = **派生式**(无跨帧累加状态): 显示列 = fold(基础列, 尾缓冲) 纯函数重建 ——
 *   - 基础列(st.getPoints)= GET 落袋基准(历史保留合并后的 pristine 点列 = 脊柱 + GET
 *     活尾组点), 只读不改;
 *   - 尾缓冲(st.tail)= GET cut 之后的未对账事件原始样本(B1 修正帧同位改写面 —— 修正点
 *     改写尾缓冲同位 entry, 折叠重建即拾取);
 *   - 每帧事件点入尾缓冲后整列重建, 原始点永不进入显示列(入列口之后无第二形态)。
 * 前端首次消费 meta.stride(F1, 第二消费点 = B1 provenance 门之后的折叠口径消费, 同源同判):
 * schema===2 且 stride>1 才折叠; 无 stride / agg 段窗回落既有追加面; stride=1(1m/5m 窗)
 * 组粒度 = 逐样本, 事件点直通即组点 —— 直通语义走同一合流入口, 由本门分流(k=1 折叠会按
 * floor(t/si) 并桶合并抖动样本, 违背读侧 k=1「抖动不合并」逐样本契约, 故显式分流)。
 *
 * 折叠口径(与 S1a GET 装配 group_bucket / S1b fold_reference 同源, parity 电池钉住 ——
 * 公式改动必须两侧同批改、同批评审):
 *   - 桶键 = Math.floor(t / W), W = stride x si(meta.interval_s 同源积, floor(ts/(k*si))
 *     同式, IEEE 754 double 逐位一致);
 *   - 桶值 = 逐向 Sigma(rate x cov) / Sigma(cov), cov = round(min(对跨, si) x 1000)
 *     (对跨 = 流内相邻样本 t 差; 首样本对跨基准 = 基础列末点 t —— GET 活尾组点 t = 组末
 *     样本 ts, 清洁链下恰差 si; 无基础列回落 si 标称); rate = 事件派发点值(该槽差分真值
 *     速率), null(断链立点)该向不入账 —— 与读侧 fold 的 delta None 跳过同判; 舍入 =
 *     银行家(_qbRoundHalfEven, Python round 同式);
 *   - Sigma(cov)==0 的桶: 该向见过 null -> null(缺口/断链), 否则 0(整窗重置 0 线);
 *   - 组闭合 = 新样本落入更高桶: 旧桶点冻结为脊柱(数组位置不动), 新桶点为活尾组点
 *    (t = 组末样本 ts); 显示列末真值点即活尾(至多一个);
 *   - 桶种子: 尾缓冲首样本落基础列已有真值点的桶(GET 活尾组点 / 断缝后续样本回落的脊柱
 *     桶)时, 该桶以种子值 v 与 seed_cov = min(t_pt - 桶起点 + si, W) 作基底 —— 后继样本
 *     加权收敛于 GET 真值(清洁链桶相位 phi=0 逐位等价, phi in [0,si) 有界差)。
 * 已知有界偏差(30s GET 对账校准, 事件源「已知有界偏差」同款纪律):
 *   - 常规样本派发值本身逐槽舍入(round(delta x 1000 / 覆盖毫秒)): rate x cov = delta x 1000
 *     仅在整除流(fixture 清洁链)逐位成立, 生产奇数 delta 下桶值与读侧精确份额和差 <= 0.5
 *    (终值可差 1), 30s 对账吸收;
 *   - 非断链计数器重置(无 n 槽无真空)的立点派发 0 值, 与空闲等值 0 值在点流不可辨 ——
 *     折叠按 0 值入账其覆盖(读侧 fold 对 delta None 不入账), 桶均值被稀释;
 *   - 摊配修正点值 = round(份额 x 1000 / 覆盖) 逐槽舍入, 同上式(并入首条口径);
 *   - 种子值 v 带 GET 舍入误差, seed_cov 是组内覆盖和的估计: 抖动相位(phi in [0,si))下差
 *     <= si; 组首样本不在桶起点(进程重启/桶内 n 缝)时 seed_cov 高估组内真实覆盖和
 *    (差 = 组内缺覆盖, 上界 W - si), 折叠值向 GET 种子过权 —— 有界, 30s 对账吸收;
 *   - 尾缓冲超容量淘汰最老样本后, 其桶在重建中失成员(值漂移)—— 30s 对账周期下不可达
 *    (564 容量 vs 对账周期 ~20 样本), 可达面 = 长距 GET 失败病理面与对账停摆的长隐藏
 *    (隐藏期对账 poll 被 hidden 守卫停拍而摄取照常, > 尾容量 x si 约 19 分钟@si=2 触顶;
 *    回场静默沿 GET 落地自愈)。
 * !纯函数不 mutate 入参(基础列/尾缓冲只读, 输出新数组 —— node 电池真跑)。 */
function _qbFoldParams(meta) {
  if (!meta || meta.schema !== 2) return null;
  const k = Number(meta.stride);
  const si = Number(meta.sample_interval_s);
  if (!(k > 1) || !(si > 0)) return null;  // k=1 直通 / 无 stride(旧 schema/agg 段窗)不折叠
  return { k: k, si: si, w: k * si };
}
/* 银行家舍入(half-to-even)= Python round 同式: 桶值与覆盖毫秒和读侧装配(fold_reference/
 * group_bucket 电池面)逐位对齐的舍入单点 —— Math.round 半值向上会与读侧分叉。 */
function _qbRoundHalfEven(x) {
  const f = Math.floor(x);
  const d = x - f;
  if (d > 0.5) return f + 1;
  if (d < 0.5) return f;
  return f % 2 === 0 ? f : f + 1;
}
function _qbFoldColumn(base, tail, fp) {
  const w = fp.w, si = fp.si;
  // 单遍折叠尾缓冲: 桶累加(逐向 bytes x 毫秒 / cov 毫秒) + 桶末样本 ts(组点 t)
  const folds = new Map();
  let prevT = base && base.length ? Number(base[base.length - 1].t) : 0;
  // 桶种子(F1): 首样本(尾缓冲头)所在桶在基础列已有真值点 -> 该桶以种子值为基底, prevT
  // 接种子 t(其后样本对跨基准 = 种子组末样本 ts —— 与读侧差分链前槽同位)。
  if (tail.length && base && base.length) {
    const t0 = Number(tail[0].t);
    if (t0 > 0) {
      const b0 = Math.floor(t0 / w);
      let seed = null;
      for (let i = 0; i < base.length; i++) {
        const p = base[i];
        const pt = Number(p && p.t);
        if (pt > 0 && Math.floor(pt / w) === b0 && !(p.dl == null && p.up == null)) seed = p;
      }
      if (seed) {
        const tPt = Number(seed.t);
        const sc = _qbRoundHalfEven(Math.min(tPt - b0 * w + si, w) * 1000);
        folds.set(b0, {
          dlB: seed.dl == null ? 0 : seed.dl * sc, dlC: seed.dl == null ? 0 : sc, dlN: seed.dl == null,
          upB: seed.up == null ? 0 : seed.up * sc, upC: seed.up == null ? 0 : sc, upN: seed.up == null,
          t: tPt,
        });
        prevT = tPt;
      }
    }
  }
  for (let i = 0; i < tail.length; i++) {
    const p = tail[i];
    const t = Number(p && p.t);
    if (!(t > 0)) continue;
    const dt = prevT > 0 ? t - prevT : si;  // 首样本无任何基准回落标称 si(订阅沿)
    const cov = _qbRoundHalfEven(Math.min(Math.max(dt, 0), si) * 1000);
    prevT = t;
    const b = Math.floor(t / w);
    let e = folds.get(b);
    if (!e) {
      e = { dlB: 0, dlC: 0, upB: 0, upC: 0, dlN: false, upN: false, t: t };
      folds.set(b, e);  // 尾缓冲升序 -> 桶键升序(Map 插入序; 修正点原位改写不重插)
    } else if (t > e.t) {
      e.t = t;
    }
    if (p.dl == null) e.dlN = true; else { e.dlB += p.dl * cov; e.dlC += cov; }
    if (p.up == null) e.upN = true; else { e.upB += p.up * cov; e.upC += cov; }
  }
  // 桶点值定影: Sigma(cov)>0 -> 均值(银行家舍入); ==0 -> 见过 null 为 null 否则 0
  for (const e of folds.values()) {
    e.dl = e.dlC > 0 ? _qbRoundHalfEven(e.dlB / e.dlC) : (e.dlN ? null : 0);
    e.up = e.upC > 0 ? _qbRoundHalfEven(e.upB / e.upC) : (e.upN ? null : 0);
  }
  // 输出归并: 基础列点(其桶有折叠的真值点被桶点替代 —— 值经种子计入; 空值点 = 缺口标记
  // 保留) + 桶点, 按 t 升序归并, 同刻空值点在前(GET 装配同刻契约同形)。
  const folded = [];
  for (const [b, e] of folds) folded.push([b, e]);
  folded.sort((a, b) => a[0] - b[0]);  // 防御: 桶键序稳定(尾缓冲升序下恒已序)
  let fi = 0;
  const out = [];
  const pushFold = () => {
    const e = folded[fi][1];
    out.push({ t: e.t, dl: e.dl, up: e.up });
    fi++;
  };
  if (base && base.length) {
    for (let i = 0; i < base.length; i++) {
      const p = base[i];
      const t = Number(p && p.t);
      const isNull = !!(p && p.dl == null && p.up == null);
      const hasFold = t > 0 && folds.has(Math.floor(t / w));
      if (hasFold && !isNull) {
        // 真值点被桶点替代: 先出 t 更小的桶点(含同刻 —— 桶点顶替本位), 本点弃
        while (fi < folded.length && folded[fi][1].t <= t) pushFold();
      } else {
        while (fi < folded.length && folded[fi][1].t < t) pushFold();
        out.push(p);  // 未折叠桶真值点 / 空值点(缺口标记)原样透传(引用共享, 只读)
      }
    }
  }
  while (fi < folded.length) pushFold();
  return out;
}

  /* ---------------- y 档峰值(S2d, plan 26-12-07-1911): 快照字段 yMax 的纯计算 ----------------
   * 默认 [0, peak*1.05](无数据回落 1); cap>0 取 max(cap, top) —— 固定上限只保底, 峰值超出
   * 按峰值显示(用户拍板口径)。S2d r1-F2: 本函数是**全库唯一定义** —— chart 建图 range 回调
   * 直调 QBTrafficStore._qbYRange(拿 uPlot 传入的可视 dmax), 快照 yMax 走 _qbYMaxOf 复用它;
   * chart 副本已删, 1.05/cap 口径改动只落这里一处。 */
  function _qbYRange(dmax, cap) {
    const peak = dmax > 0 ? dmax : 0;
    const top = peak > 0 ? peak * 1.05 : 1;
    return [0, cap > 0 ? Math.max(cap, top) : top];
  }
  /* 全列真值峰 -> yMax(与 chart 判定帧旧扫描同口径: up/dl 两列逐点 v != null && v > dmax,
   * 非数/负不入; scan 域 = 全部 points, 不是锚窗可视列 —— "y 档成对钉/不得按锚窗重推")。
   * cap 由 commit 入参传入(配置依赖不在此读 DOM/this)。 */
  function _qbYMaxOf(points, cap) {
    let dmax = 0;
    if (Array.isArray(points)) {
      for (const p of points) {
        if (!p) continue;
        const up = p.up, dl = p.dl;
        if (up != null && up > dmax) dmax = up;
        if (dl != null && dl > dmax) dmax = dl;
      }
    }
    return _qbYRange(dmax, cap)[1];
  }

  /* 快照不可变契约(r1#1): 数组与逐元素(点/变化事件, 含嵌套对象)全部深拷贝后冻结 ——
   * 快照面绝不与入参数组、入参子对象或旧快照共享任何可变子对象; 已冻结对象同样复制。 */
  function _qbFrozenCopy(v) {
    if (v === null || typeof v !== "object") return v;
    if (Array.isArray(v)) {
      const out = [];
      for (const x of v) out.push(_qbFrozenCopy(x));
      return Object.freeze(out);
    }
    const out = {};
    for (const k of Object.keys(v)) out[k] = _qbFrozenCopy(v[k]);
    return Object.freeze(out);
  }

  /* S5 辉光派生: 变化等级(纯函数, chart 判定帧与 node 电池同口径)。真 0/负值静默;
   * prev 非正(缺口/复活)只给 Lv.1 下限, 不造 0->大 的假尖峰; 阈值与 chart _qbFxLevel 同档。 */
  function _qbFxChangeLevel(prev, next) {
    if (!(next > 0)) return 0;
    if (!(prev > 0)) return 1;
    const d = Math.abs(next - prev) / Math.max(prev, next * 0.02);
    if (d >= 0.30) return 3;
    if (d >= 0.05) return 2;
    return 1;
  }

  /* F8: changes 有界裁剪。每新 t 约派生两轨事件, 无界 append 会让快照内存/双过滤扫描线性膨胀。
   * 阈值: 时间窗 W = 600000ms(10min, 覆盖 chart 注释里 600s 合法采样间隔); 条数 N = 64
   * (30s tick 约 32 拍, 1s tick 约 32s —— 先到哪个界就按哪个界裁剪)。只有 fx 事件带墙钟语义,
   * 非 fx 事件(at 可能是任意调用方时间戳)不按窗丢, 但仍受 N 条上限约束。真正的「是否已消费」
   * 仍由 chart 的 seq 消费柄判定 —— 这里只保留可能是新鲜的候选, 窗内已消费事件照旧被 seq 过滤,
   * 尖峰进/出成对与回场过期的派生语义不改。 */
  const _QB_FX_CHANGES_MAX = 64;
  const _QB_FX_CHANGES_WINDOW_MS = 600000;
  function _qbTrimChanges(changes, now) {
    const src = Array.isArray(changes) ? changes : [];
    if (!src.length) return src;
    const nowMs = Number(now) > 0 ? Number(now) : Date.now();
    const cutoff = nowMs - _QB_FX_CHANGES_WINDOW_MS;
    const kept = [];
    for (const e of src) {
      if (e && e.fx === true) {
        const at = Number(e.at);
        if (Number.isFinite(at) && at > 0 && at < cutoff) continue;
      }
      kept.push(e);
    }
    return kept.length > _QB_FX_CHANGES_MAX
      ? kept.slice(kept.length - _QB_FX_CHANGES_MAX) : kept;
  }

  function makeSnapshot(points, tail, changes, seq, yMax) {
    return Object.freeze({
      points: _qbFrozenCopy(points),
      tail: _qbFrozenCopy(tail),
      changes: _qbFrozenCopy(changes),
      seq: seq,
      yMax: yMax,   // S2d: y 档峰值随快照冻结, 帧面只读不现算
    });
  }

  /* commit 增量面: points 走 _qbStreamAppend 唯一摄取通道(目标列/尾缓冲取自当前快照);
   * cap/book/allowMid/stride 与摄取函数同口径; replacePoints/replaceTail = GET 整列落地;
   * changes = 外部变化事件(追加到快照 changes 面); 每次 commit 产出新快照且 seq 严格 +1。 */
  function create(initial) {
    const init = initial || {};
    let yCap = Number(init.yCap) > 0 ? Number(init.yCap) : 0;  // S2d: 配置依赖经 create/commit 入参传入, 不在 store 读 DOM/this
    const initPoints = Array.isArray(init.points) ? init.points : [];
    let snap = makeSnapshot(
      initPoints,
      Array.isArray(init.tail) ? init.tail : [],
      Array.isArray(init.changes) ? init.changes : [],
      Number(init.seq) > 0 ? Math.floor(Number(init.seq)) : 0,
      Number(init.yMax) > 0 ? Number(init.yMax) : _qbYMaxOf(initPoints, yCap)
    );
    const subscribers = [];
    // S5: 变化事件派生账(唯一跨 commit 状态)。同 t 只派生一次 —— 同 t 改写不二次触发;
    // 尖峰进/出按 level>=2 跃迁判定, 各恰一次; at = 提交墙钟, chart 过期丢弃用。
    let fxTrack = { t: 0, up: null, dl: null, lvUp: 0, lvDl: 0 };

    function fxChanges(nextPoints, at) {
      const np = Array.isArray(nextPoints) ? nextPoints : [];
      if (!np.length) return [];
      const last = np[np.length - 1];
      if (!(last && last.t > fxTrack.t)) return [];   // 同 t / 回退一律零事件
      const stamp = Number(at) > 0 ? Number(at) : Date.now();
      const events = [];
      for (const k of ["up", "dl"]) {
        const v = last[k] == null ? null : Number(last[k]);
        const prevV = fxTrack[k];
        const prevLv = k === "up" ? fxTrack.lvUp : fxTrack.lvDl;
        const lv = _qbFxChangeLevel(prevV, v);
        let kind = "value";
        if (lv >= 2 && prevLv < 2) kind = "spike-enter";
        else if (lv < 2 && prevLv >= 2) kind = "spike-exit";
        events.push({ fx: true, kind: kind, track: k, t: last.t, at: stamp,
          up: last.up, dl: last.dl, level: lv });
        fxTrack[k] = v;
        if (k === "up") fxTrack.lvUp = lv;
        else fxTrack.lvDl = lv;
      }
      fxTrack.t = last.t;
      return events;
    }

    function subscribe(fn) {
      if (typeof fn === "function") subscribers.push(fn);
    }

    function commit(delta) {
      const d = delta || {};
      const points = snap.points.slice();
      const tail = snap.tail.slice();
      const cap = Number(d.cap) > 0 ? Number(d.cap) : Infinity;
      const book = d.book !== false;
      const allowMid = !!d.allowMid;
      const stride = Number(d.stride) > 1 ? Number(d.stride) : 1;
      // S2d: yCap 粘性落袋(换档/限速变更时调用面显式传入, 无传入沿用上次), commit 时基于
      // 落袋后的 points 按 _qbYRange × cap 口径算 yMax 并存进快照(帧面只读)。
      if (d.yCap !== undefined) yCap = Number(d.yCap) > 0 ? Number(d.yCap) : 0;
      if (Array.isArray(d.replacePoints)) points.splice(0, points.length, ...d.replacePoints);
      if (Array.isArray(d.replaceTail)) tail.splice(0, tail.length, ...d.replaceTail);
      if (Array.isArray(d.points)) {
        for (const p of d.points) {
          _qbStreamAppend(points, tail, p, cap, book, allowMid, stride);
        }
      }
      // S5: 变化事件随 commit 落袋(fx 事件加盖本次 seq, chart 按 seq 消费恰一次);
      // 非 fx 事件保持原样(契约电池逐位断言不变)。
      const extra = Array.isArray(d.changes) ? d.changes.map((e) =>
        (e && e.fx === true ? Object.assign({}, e, { seq: snap.seq + 1 }) : e)) : [];
      // F8: 裁剪基准优先取本批 fx 事件的提交墙钟(测试桩可用合成 at), 无 fx 事件才读 Date.now。
      // seq 仍严格 +1 且不被裁剪改写 —— 消费柄前移只由 chart 判定帧负责。
      let changeNow = 0;
      for (const e of extra) {
        if (e && e.fx === true && Number(e.at) > changeNow) changeNow = Number(e.at);
      }
      snap = makeSnapshot(points, tail,
        _qbTrimChanges(snap.changes.concat(extra), changeNow || Date.now()), snap.seq + 1,
        _qbYMaxOf(points, yCap));
      // 订阅派发异常隔离(r1#2): 单个订阅者抛错不得中断后续订阅, 也不得让已落袋的 commit 抛出 ——
      // 逐个 try/catch 收集, 派发完毕后统一交给 console.error(无 console 时静默)。
      const errors = [];
      for (const fn of subscribers.slice()) {
        try {
          fn(snap);
        } catch (e) {
          errors.push(e);
        }
      }
      if (errors.length && typeof console !== "undefined" && console.error) {
        console.error("[QBTrafficStore] subscriber error(s)", errors);
      }
      return snap;
    }

    /* S2d r1-F1: 配置依赖(yCap)是派生字段, 不属于数据版本 —— 换档/限速变化只重算快照 yMax,
     * **seq 保持不变**(批次5「同 seq 幂等/一拍一次渲染」正是拿 seq 当数据版本钥匙)。产出仍是
     * 新冻结快照(旧快照不被改写), 但 seq 沿用旧值 —— 调用面无需同步 renderSeq; 若有待渲染
     * 数据(renderSeq < seq)由下一拍 beat 按原 seq 照常渲染, 不会被误标已渲染而留陈旧显示窗。
     * 不派发订阅: 配置变化不是数据事件(beat 每拍现取 getSnapshot 读 yMax)。 */
    function updateConfig(config) {
      const c = config || {};
      if (c.yCap !== undefined) yCap = Number(c.yCap) > 0 ? Number(c.yCap) : 0;
      snap = makeSnapshot(snap.points, snap.tail, snap.changes, snap.seq,
        _qbYMaxOf(snap.points, yCap));
      return snap;
    }

    /* GET 整列对账(S2c-GET): 原 chart._qbStreamOnLoad 的数据变换逐字迁入 —— 按 ts 裁尾缓冲
     * (t > cut 才保留)、k>1 折叠派生(base = 历史保留合并 + GET 新列)、k=1 尾点回并
     * (book=false 迭代源不回写)、余量线历史保留。返回 points/tail/base/cut, 由调用面经
     * commit 落袋(本函数只读入参, 不触碰快照与 st.swap 拍调度标记)。 */
    function reconcileGet(oldPoints, data, meta, opts) {
      const o = opts || {};
      const pts = (data && Array.isArray(data.points)) ? data.points : [];
      const cut = pts.length ? Number(pts[pts.length - 1].t) : 0;
      const cap = Number(o.cap) > 0 ? Number(o.cap) : Infinity;
      const anchorT = Number(o.anchorT) > 0 ? Number(o.anchorT) : 0;
      const tail = (Array.isArray(o.tail) ? o.tail : []).filter((p) => p.t > cut);
      const fp = _qbFoldParams(meta);
      if (fp) {
        let base = pts;
        if (pts.length && oldPoints && oldPoints.length) {
          const spanS = Number(meta && meta.span_s);
          const stepS = Number(meta && meta.interval_s);
          if (spanS > 0) {
            // 余量线 = 视口锚 − (span + margin), 锚领先尾时按锚(调用面传入记账锚)
            const tailT = Number(pts[pts.length - 1] && pts[pts.length - 1].t);
            const aT = anchorT > 0 ? Math.max(anchorT, tailT) : tailT;
            const keepLine = aT - spanS - (stepS > 0 ? stepS * 2 : 0);
            const retained = _qbRetainHistory(oldPoints, pts, keepLine);
            if (retained.length) base = retained.concat(pts);
          }
        }
        const points = _qbFoldColumn(base, tail, fp);
        if (points.length > cap) points.splice(0, points.length - cap);
        return { points: points, tail: tail, base: base, cut: cut };
      }
      let points = pts.slice();
      for (const p of tail) {
        // 缓冲升序且恒 > cut, 逐点严格前推(不折叠组); book=false: 缓冲就是迭代源, 不回写
        if (_qbStreamAppend(points, tail, p, cap, false) && points.length > cap) {
          points.splice(0, points.length - cap);
        }
      }
      if (points.length && oldPoints && oldPoints.length) {
        const spanS = Number(meta && meta.span_s);
        const stepS = Number(meta && meta.interval_s);
        if (spanS > 0) {
          const tailT = Number(points[points.length - 1] && points[points.length - 1].t);
          const aT = anchorT > 0 ? Math.max(anchorT, tailT) : tailT;
          const keepLine = aT - spanS - (stepS > 0 ? stepS * 2 : 0);
          const retained = _qbRetainHistory(oldPoints, points, keepLine);
          if (retained.length) points = retained.concat(points);
        }
      }
      return { points: points, tail: tail, base: null, cut: cut };
    }

    /* SSE 帧数据变换(S2c-SSE): 原 chart._qbStreamFrame 的纯数据面逐字迁入 —— 事件点合并进
     * 显示列/尾缓冲(_qbStreamAppend 四分支/provenance 门/allowMid/空值透传)、k>1 折叠面重建
     * (d.points = fold(base, tail) 整体顶替)、保留窗修剪(_qbTrimStaleHead, 视口锚由调用面换算)。
     * 入参只读(复制后摄取), 返回 points/tail 交调用面经 commit 落袋; advanced = 事件点确有
     * 有效变化(徽标/建图调度沿用), changed = 含折叠/修剪的列变化(决定是否 commit)。本函数不
     * 读 document/seq/徽标/swap, 只做数据变换。 */
    function ingestFrame(points, tail, pts, opts) {
      const o = opts || {};
      const cap = Number(o.cap) > 0 ? Number(o.cap) : Infinity;
      const book = o.book !== false;
      const allowMid = !!o.allowMid;
      const stride = Number(o.stride) > 1 ? Number(o.stride) : 1;
      let outPoints = Array.isArray(points) ? points.slice() : [];
      const outTail = Array.isArray(tail) ? tail.slice() : [];
      let advanced = false;
      let changed = false;
      if (Array.isArray(pts)) {
        for (const p of pts) {
          if (_qbStreamAppend(outPoints, outTail, p, cap, book, allowMid, stride)) {
            advanced = true;
            changed = true;
          }
        }
      }
      const fp = _qbFoldParams(o.meta);
      if (fp && advanced && o.base) {
        // 折叠输入 = GET 基准列(st.getPoints) + 本帧摄取后的尾缓冲; 原始点不入显示列。
        outPoints = _qbFoldColumn(o.base, outTail, fp);
        if (outPoints.length > cap) outPoints.splice(0, outPoints.length - cap);
        changed = true;
      }
      const trimS = Number(o.trimS);
      if (trimS > 0) {
        const trimmed = _qbTrimStaleHead(outPoints, trimS, o.anchorT);
        if (trimmed !== outPoints) {
          outPoints = trimmed;
          changed = true;
        }
      }
      return { points: outPoints, tail: outTail, advanced: advanced, changed: changed };
    }

    function getSnapshot() {
      return snap;
    }

    return { commit: commit, updateConfig: updateConfig, subscribe: subscribe,
      getSnapshot: getSnapshot, reconcileGet: reconcileGet, ingestFrame: ingestFrame,
      fxChanges: fxChanges };
  }

  return {
    create: create,
    _qbPointEq: _qbPointEq,
    _qbStreamAppend: _qbStreamAppend,
    _qbTrimStaleHead: _qbTrimStaleHead,
    _qbRetainHistory: _qbRetainHistory,
    _qbFoldParams: _qbFoldParams,
    _qbRoundHalfEven: _qbRoundHalfEven,
    _qbFoldColumn: _qbFoldColumn,
    _qbYRange: _qbYRange,
    _qbYMaxOf: _qbYMaxOf,
    _qbFxChangeLevel: _qbFxChangeLevel,
  };
})();

// 脚本级别名: 浏览器 script 标签与 node eval 均在顶层可见(chart.js 经 QBTrafficStore.xxx 调用,
// 旧 node 电池直接裸调同名纯函数 —— 两者指向同一函数对象, 无第二份实现)。
var _qbPointEq = QBTrafficStore._qbPointEq;
var _qbStreamAppend = QBTrafficStore._qbStreamAppend;
var _qbTrimStaleHead = QBTrafficStore._qbTrimStaleHead;
var _qbRetainHistory = QBTrafficStore._qbRetainHistory;
var _qbFoldParams = QBTrafficStore._qbFoldParams;
var _qbRoundHalfEven = QBTrafficStore._qbRoundHalfEven;
var _qbFoldColumn = QBTrafficStore._qbFoldColumn;
var _qbYRange = QBTrafficStore._qbYRange;
var _qbYMaxOf = QBTrafficStore._qbYMaxOf;
