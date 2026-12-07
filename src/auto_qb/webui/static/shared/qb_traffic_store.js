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

  function makeSnapshot(points, tail, changes, seq) {
    return Object.freeze({
      points: _qbFrozenCopy(points),
      tail: _qbFrozenCopy(tail),
      changes: _qbFrozenCopy(changes),
      seq: seq,
    });
  }

  /* commit 增量面: points 走 _qbStreamAppend 唯一摄取通道(目标列/尾缓冲取自当前快照);
   * cap/book/allowMid/stride 与摄取函数同口径; replacePoints/replaceTail = GET 整列落地;
   * changes = 外部变化事件(追加到快照 changes 面); 每次 commit 产出新快照且 seq 严格 +1。 */
  function create(initial) {
    const init = initial || {};
    let snap = makeSnapshot(
      Array.isArray(init.points) ? init.points : [],
      Array.isArray(init.tail) ? init.tail : [],
      Array.isArray(init.changes) ? init.changes : [],
      Number(init.seq) > 0 ? Math.floor(Number(init.seq)) : 0
    );
    const subscribers = [];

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
      if (Array.isArray(d.replacePoints)) points.splice(0, points.length, ...d.replacePoints);
      if (Array.isArray(d.replaceTail)) tail.splice(0, tail.length, ...d.replaceTail);
      if (Array.isArray(d.points)) {
        for (const p of d.points) {
          _qbStreamAppend(points, tail, p, cap, book, allowMid, stride);
        }
      }
      snap = makeSnapshot(points, tail,
        snap.changes.concat(Array.isArray(d.changes) ? d.changes : []), snap.seq + 1);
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

    function getSnapshot() {
      return snap;
    }

    return { commit: commit, subscribe: subscribe, getSnapshot: getSnapshot };
  }

  return {
    create: create,
    _qbPointEq: _qbPointEq,
    _qbStreamAppend: _qbStreamAppend,
    _qbTrimStaleHead: _qbTrimStaleHead,
  };
})();

// 脚本级别名: 浏览器 script 标签与 node eval 均在顶层可见(chart.js 经 QBTrafficStore.xxx 调用,
// 旧 node 电池直接裸调同名纯函数 —— 两者指向同一函数对象, 无第二份实现)。
var _qbPointEq = QBTrafficStore._qbPointEq;
var _qbStreamAppend = QBTrafficStore._qbStreamAppend;
var _qbTrimStaleHead = QBTrafficStore._qbTrimStaleHead;
