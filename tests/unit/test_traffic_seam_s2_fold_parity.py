"""test_traffic_seam_s2_fold_parity 测试计划: S2 前端活尾组折叠 parity 电池(计划
26-11-26-2333 §04 S2, INV-1 单一粒度)—— 同一批 S1b fixture 槽流
(tests/unit/fixtures/traffic_seam_s1b_fixtures.json)喂两侧:
- Python 侧 = 生产事件源(_ev_process_obs 链 + 派发值台账无条件入账, 与 traffic_sample_events
  派发循环同构 —— 两处已名偏差见 _event_stream docstring: closed 恒 None 不可重建且 fixture
  域值中性 / n 槽标记按槽流直置)驱出 per-tick 派发点流(rate + 摊配修正点, 经 hub _abs_points
  同款换算), 前端 F1 公式的 Python 复刻(_fold_ingest/_fold_column/_k1_display, 与
  qb_traffic_store.js _qbStreamAppend 摄取面 / qb_traffic_store.js _qbFoldColumn 含种子分支逐字镜像);
- JS 侧 = node 真跑真模块(qb_traffic_store.js 摄取/折叠纯函数 + qb_traffic_chart.js 消费, 无桩无跳过)。
判据面:
1) JS 折叠列 == Python 复刻折叠列逐位(全部场景 x 全部 fixture 窗, k=1 与 k>1; 种子面 =
   非空基础列用例同钉)——「JS 活组公式与 Python 装配漂移」风险的对生钉(公式改动必须两侧
   同批改、同批评审);
2) 复刻折叠列 vs S1b 折叠参照(fold_reference, 槽流直折, 已由 S1b 电池钉 == GET 装配):
   真值点 t 列恒等(形状 parity); 值逐位相等, 唯一已知例外 = counter_reset k>1 桶 169
   (非断链计数器重置立点派发 0 值, 与空闲等值 0 值在点流不可辨, 折叠按 0 值入账其覆盖 ->
   桶均值稀释 150->100; 30s GET 对账校准 —— 事件源「已知有界偏差」同款纪律, 偏差本体
   逐位钉住非"任意差");
3) tail_open 折叠侧(末真值点身份)与参照一致, 唯一例外 = trailing_nulls k>1(尾随 n 游程
   事件流如实静默, 显式空值点 GET 独有 -> 折叠侧末真值点仍活尾, 对账 GET 落袋后纠正)。
k=1 窗直通: 折叠门关闭(stride=1 不折叠), 显示 = 逐样本点流, 与参照逐位恒等。
线程/时钟纪律: 纯函数层无时钟无文件(除 fixture JSON 只读与 node 子进程), 输入 V4Slot
直构, 期望值手工逐位可核对。

## 测试计划(每个测试函数一条)
- test_fold_parity_js_python_s1b_fixtures: 8 场景 x 14 窗四面断言: JS==Python 复刻逐位
  (主钉) / 真值点 t 列 == fold_reference(形状) / 值 == fold_reference 逐位(counter_reset
  k>1 桶 169 单点已知偏差逐位钉住) / tail_open 一致(trailing_nulls k>1 例外逐位钉住);
  k=1 窗走直通面(折叠门关), 逐样本恒等; 修正点流经 _abs_points 同款换算(修正点 dl/up =
  abs 双向绝对真值, 生产 hub 同构)。
- test_fold_seed_get_seam_parity: GET 缝合/桶种子面进 parity 主钉(B2 评审 r2#2): 非空
  基础列(生产 GET 落袋面 = 前缀槽流装配于显示窗, GET 活尾组点 {1004, 115, 48} 手推钉)
  两侧同喂, JS 种子分支 == Python 镜像种子分支逐位 + 折叠列 == fold_reference(全窗) 逐位
  (种子 v 舍入误差 up 48 vs 47.5 终值吸收); 红绿 = Python 镜像种子分支单侧变异(去 +si)
  本用例红。
- test_fold_seed_closure_and_compat_node_battery: node 行为级真跑真图模块: 兼容门四态(无
  stride/无 schema(agg 段窗)/stride=1 直通窗/si 非法回 null)+ 折叠门参数面(W = k x si,
  meta.interval_s 同源积) + 银行家舍入单点(0.5 边界 half-to-even 与 Python round 同式,
  Math.round 半值向上会分叉) + 桶种子(GET 活尾组点值 x seed_cov = min(t_pt - 桶起点 + si,
  W) 作 Sigma 基底, 清洁链 phi=0 逐位手推 143/43) + 组闭合(新样本落更高桶 -> 旧桶点冻结
  脊柱/新桶点活尾) + INV-1 单一形状(k>1 显示列无原始样本第二形态: 点数 = 脊柱 + 折叠桶,
  活尾值 = 组均值非原始速率) + 空值透传(缺口标记保留, 同刻空值在前)/全 null 桶(断链
  null 不造 0 值) + _qbStreamOnLoad 落袋面真跑(getPoints 基线落位 + 尾缓冲折叠派生)。
- test_fold_inv1_static_pins: INV-1 静态钉(qb_traffic_store.js 定义 / qb_traffic_chart.js 消费):
  折叠四件套 (_qbFoldParams/_qbRoundHalfEven/_qbFoldColumn/_qbRetainHistory) 定义只在 store 且
  chart 裸调用零处; S2c-GET 落袋面经 store.reconcileGet, S2c-SSE 帧面经 store.ingestFrame ——
  _qbStreamAppend/_qbFoldParams/_qbFoldColumn/_qbTrimStaleHead 在 chart 零消费, 数据变换整体
  钉在 store.ingestFrame 定义内(合并/折叠/修剪逐点语义不降级); chart._qbStreamFrame 钉住
  ingestFrame -> commit 落袋骨架(seq 判定/断档重拉/徽标/建图调度不动), chart._qbStreamOnLoad
  钉住 reconcileGet -> commit 落袋骨架(swap 置位不动); st.getPoints 生命周期三件(ensure 建
  字段 / start+stop 归置 / onload 落袋基线 rec.base); 折叠门 schema===2 且 stride>1(无
  stride/agg 段窗/k=1 回落现行为)由 chart 传 opts、store 同判; k>1 修正面 = 尾缓冲同位 entry
  (provenance 门语义保留: 首分支与中段分支两处); 合流点显示列写面(赋值形 + mutation 形
  push/splice/unshift, B2 评审 r2#3 扫描面)仅 commit 快照白名单 —— 无原始样本直写通道,
  chart cap 裁剪 splice 零处(裁剪在 store)。红绿 = 重建块后插入 push 形摄取口本钉红。
S2 守阵降级(26-12-09-0651): 旧路径断言仅为夹具/回归面, 非症状已修证明; 禁止清单见 test_webui_static_dom_panel_traffic_beat_gate._OLD_PATH_BAN。
"""
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path

from auto_qb.core.modules.traffic_sample_events import (
    _EV_CORRECTION_SLOT_CAP,
    _EvChain,
    _ev_process_obs,
)
from auto_qb.core.traffic_group_assembly import assemble_group_points

from traffic_seam_s1b_support import fold_reference, slots_from_fixture
from webui_helpers import STATIC_ROOT

_FIXTURE = Path(__file__).parent / "fixtures" / "traffic_seam_s1b_fixtures.json"
_SI = 2.0  # fixture 全场景统一采样间隔(与 JSON "si" 字段同源, 断言钉住)

_CHART_NAME = "qb_traffic_chart.js"
_STORE_NAME = "qb_traffic_store.js"
_NODE_STDIN = "eval(require('fs').readFileSync(0,'utf8'))"


def _fixture():
    with open(_FIXTURE, encoding="utf-8") as f:
        data = json.load(f)
    assert data["schema"] == "traffic-seam-s1b-fixture/1"
    assert data["si"] == _SI
    return data


def _event_stream(slots, si):
    """生产事件源驱动(与 _publish_traffic_events 派发循环同构): 逐槽 _ev_process_obs +
    派发值台账无条件入账(chain.ledger[ts] = 本槽已派发真值 —— 修正点 abs 合成的前向基准,
    评审轮4 单点, 容量裁剪同式)+ 修正点在前新点在末(升序单帧多点, F2)。

    与生产循环的两处已名偏差(claim 校准, B2 评审 r2#1): 其一, closed 恒 None —— r 型观测的
    写侧封口游程快照(closed_snap, 锚龄超界回退面的合成项原料)不在槽流契约里不可重建;
    fixture 全场景游程均在回看界内(_V4_SEAM_LOOKBACK_S), 回退分支不可达, 值中性(评审
    实证 8 场景含 30 修正点逐位零差); 其二, n 槽标记面按槽流直置(chain.marked = True), 与
    _ev_capture_zn 的 n 形捕获同判。未来 fixture 若跨回看界须先补 closed 重建面。"""
    chain = _EvChain()
    prev = None
    pts = []
    for s in slots:
        if s.obs is None:
            chain.marked = True  # n 槽: 置标记, 无数据点(断连语义, 读侧同判)
            continue
        corrections = []
        p = _ev_process_obs(chain, "z" if s.is_zero else "r", s.ts, s.obs[2], s.obs[3], prev, si, None, corrections)
        prev = (s.ts, s.obs[2], s.obs[3])
        # 派发值台账无条件入账(生产 _publish_traffic_events 同款: 含 None 分量原样透传,
        # 容量裁剪同式 —— 后续修正点 abs 合成的前向基准, 缺位即 [0,0] 误合成)
        chain.ledger[s.ts] = [p["dl"], p["up"]]
        if len(chain.ledger) > _EV_CORRECTION_SLOT_CAP * 2:
            del chain.ledger[next(iter(chain.ledger))]
        pts.extend(corrections)
        pts.append(p)
    return pts


def _frontend_stream(pts):
    """hub 直取面换算(_abs_points 同款): 修正点 dl/up 换成 abs 双向绝对真值, 新点原样 ——
    前端改写是绝对值替换, 喂 JS 侧的流必须与生产载荷同构。"""
    out = []
    for p in pts:
        ab = p.get("abs")
        out.append(
            {
                "t": p["t"],
                "dl": ab[0],
                "up": ab[1]
            } if ab is not None else {
                "t": p["t"],
                "dl": p["dl"],
                "up": p["up"]
            }
        )
    return out


def _round_banker(x):
    return round(x)  # Python round = half-to-even, 与 JS _qbRoundHalfEven 同式(parity 钉)


def _fold_ingest(tail, p):
    """k>1 尾摄取面复刻(_qbStreamAppend 折叠面同构): 同 t 改写(修正帧 provenance 门)/
    新样本追加/乱序旧点丢弃(不回退)。"""
    q = {"t": float(p["t"]), "dl": p["dl"], "up": p["up"]}
    j = len(tail) - 1
    while j >= 0 and tail[j]["t"] > q["t"]:
        j -= 1
    if j >= 0 and tail[j]["t"] == q["t"]:
        if tail[j]["dl"] == q["dl"] and tail[j]["up"] == q["up"]:
            return False
        tail[j] = q
        return True
    if tail and q["t"] < tail[-1]["t"]:
        return False
    tail.append(q)
    return True


def _k1_display(stream):
    """k=1 直通面复刻: 逐样本点流即组点(同 t 替代 / allowMid 中段同 t 原位改写(F2 修正帧
    契约)/追加/乱序无同位丢弃) —— 与 _qbStreamAppend k=1 分支的 points 面同构(同一摄取
    入口, 折叠门关闭)。"""
    pts = []
    for p in stream:
        q = {"t": float(p["t"]), "dl": p["dl"], "up": p["up"]}
        if pts and q["t"] == pts[-1]["t"]:
            pts[-1] = q
        elif not pts or q["t"] > pts[-1]["t"]:
            pts.append(q)
        else:
            # 中段: allowMid(schema=2 流)同 t 原位改写, 无同位点丢弃(不得回退不插入)
            i = len(pts) - 1
            while i >= 0 and pts[i]["t"] > q["t"]:
                i -= 1
            if i >= 0 and pts[i]["t"] == q["t"]:
                pts[i] = q
    return pts


def _fold_column(base, tail, stride, si):
    """前端 F1 折叠 Python 复刻(_qbFoldColumn 逐字镜像, 公式改动两侧同批改):
    桶键 floor(ts/W), cov = round(min(对跨, si) x 1000)(首样本对跨基准 = 基础列末点 t,
    无基准回落 si), 桶种子 = 基础列同桶真值点值 x min(t_pt - 桶起点 + si, W), 桶值 =
    逐向 Sigma(rate x cov)/Sigma(cov) 银行家舍入, Sigma(cov)==0 见过 None 为 null 否则 0;
    输出 = 基础列点(折叠桶真值点被桶点替代, 空值点保留) + 桶点按 t 升序归并(同刻空值在前)。"""
    w = stride * si
    folds = {}
    prev_t = float(base[-1]["t"]) if base else 0.0
    if tail and base:
        t0 = float(tail[0]["t"])
        b0 = math.floor(t0 / w)
        seed = None
        for p in base:
            pt = float(p["t"])
            if pt > 0 and math.floor(pt / w) == b0 and not (p["dl"] is None and p["up"] is None):
                seed = p
        if seed is not None:
            t_pt = float(seed["t"])
            sc = _round_banker(min(t_pt - b0 * w + si, w) * 1000)
            e = folds.setdefault(b0, [0, 0, 0, 0, False, False, t_pt])
            if seed["dl"] is None:
                e[4] = True
            else:
                e[0] += seed["dl"] * sc
                e[1] += sc
            if seed["up"] is None:
                e[5] = True
            else:
                e[2] += seed["up"] * sc
                e[3] += sc
            prev_t = t_pt
    for p in tail:
        t = float(p["t"])
        dt = (t - prev_t) if prev_t > 0 else si
        cov = _round_banker(min(max(dt, 0.0), si) * 1000)
        prev_t = t
        b = math.floor(t / w)
        e = folds.get(b)
        if e is None:
            e = folds[b] = [0, 0, 0, 0, False, False, t]
        elif t > e[6]:
            e[6] = t
        if p["dl"] is None:
            e[4] = True
        else:
            e[0] += p["dl"] * cov
            e[1] += cov
        if p["up"] is None:
            e[5] = True
        else:
            e[2] += p["up"] * cov
            e[3] += cov
    folded = []
    for b in sorted(folds):
        dl_b, dl_c, up_b, up_c, dl_n, up_n, t_end = folds[b]
        dl = _round_banker(dl_b / dl_c) if dl_c > 0 else (None if dl_n else 0)
        up = _round_banker(up_b / up_c) if up_c > 0 else (None if up_n else 0)
        folded.append({"t": t_end, "dl": dl, "up": up})
    merged = []
    fi = 0
    for p in base:
        t = float(p["t"])
        is_null = p["dl"] is None and p["up"] is None
        has_fold = t > 0 and math.floor(t / w) in folds
        if has_fold and not is_null:
            while fi < len(folded) and folded[fi]["t"] <= t:
                merged.append(folded[fi])
                fi += 1
        else:
            while fi < len(folded) and folded[fi]["t"] < t:
                merged.append(folded[fi])
                fi += 1
            merged.append(p)
    while fi < len(folded):
        merged.append(folded[fi])
        fi += 1
    return merged


def _replica_display(case):
    """Python 侧显示列(与生产摄取+折叠同构): k>1 = 摄取进尾缓冲后折叠(空基础列 ——
    fixture 窗自足, 无 GET 缝); k=1 = 直通面。"""
    if case["stride"] > 1:
        tail = []
        for p in case["stream"]:
            _fold_ingest(tail, p)
        return _fold_column([], tail, case["stride"], case["si"])
    return _k1_display(case["stream"])


def _tail_open(display, stride):
    """折叠侧活尾身份(末真值点, k>1 才有活尾语义 —— 与 GET 装配 tail_open 推导同构)"""
    if stride == 1 or not display:
        return False
    last = display[-1]
    return not (last["dl"] is None and last["up"] is None)


# 已知偏差面(计划 §07「JS 活组公式与 Python 装配漂移」的已钉例外, 非漂移):
# 非断链计数器重置立点(派发 0 值)与空闲等值 0 值在点流不可辨 -> 折叠入账其覆盖, 桶均值
# 稀释: counter_reset k>1 桶(t=1018) dl 150(参照) -> 100(折叠), up 不受影响。
_KNOWN_VALUE_DIFF = {("counter_reset", 1): {(1018.0, "dl")}}
# 显式空值点 GET 独有(事件流如实静默) -> 尾随 n 游程的活尾身份对账 GET 落袋后纠正:
# trailing_nulls k>1 折叠侧末真值点仍活尾(True), 参照 False(空值点居末)。
_KNOWN_TAIL_OPEN_DIFF = {("trailing_nulls", 1)}


def _parity_cases():
    """全部 parity 用例(场景 x fixture 窗): 派发点流 -> 前端载荷流 -> 窗内摄取+折叠输入"""
    data = _fixture()
    si = data["si"]
    cases = []
    for sc in data["scenarios"]:
        slots = slots_from_fixture(sc["slots"])
        stream = _frontend_stream(_event_stream(slots, si))
        for widx, win in enumerate(sc["windows"]):
            t0, t1 = float(win["t0"]), float(win["t1"])
            res = assemble_group_points(slots, t0, t1, si)
            ref = fold_reference(slots, t0, t1, si, res.stride)
            ref_col = list(ref.spine) + ([ref.live_tail] if ref.live_tail else [])
            in_win = [p for p in stream if t0 <= p["t"] < t1]
            cases.append(
                {
                    "name": sc["name"],
                    "widx": widx,
                    "win": win,
                    "stride": res.stride,
                    "si": si,
                    "stream": in_win,
                    "ref_col": ref_col,
                    "ref_tail_open": ref.tail_open,
                }
            )
    return cases


def _run_node_fold(cases, tmp_path):
    """node 真跑真图模块(无桩无跳过): 每用例 摄取(_qbStreamAppend 折叠面) + 折叠
    (_qbFoldColumn)/k=1 直通面, 返回逐用例显示列 JSON。"""
    shared = os.path.join(STATIC_ROOT, "shared")
    js_path = os.path.join(shared, _CHART_NAME)
    store_path = os.path.join(shared, _STORE_NAME)
    node = shutil.which("node")
    assert node, "node 不可用: JS/Python parity 电池无静默跳过口径"
    payload = {
        "cases":
            [
                {
                    "name": c["name"],
                    "widx": c["widx"],
                    "stride": c["stride"],
                    "si": c["si"],
                    "points": c["stream"],
                    **({
                        "base": c["base"]
                    } if c.get("base") else {}),
                } for c in cases
            ]
    }
    json_path = tmp_path / "s2_parity_input.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    probe = r"""
const fs = require("fs");
global.window = {};
global.document = { hidden: false };
eval(fs.readFileSync(process.argv[1], "utf8"));   // qb_traffic_store.js(摄取纯函数单点)
eval(fs.readFileSync(process.argv[2], "utf8"));   // qb_traffic_chart.js(真模块, 折叠经 store 消费)
const inBox = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const CAP = 500 + 64;
const out = [];
for (const c of inBox.cases) {
  const scratch = [];   // k=1 显示面(折叠面下为过渡写入, 由 _qbFoldColumn 顶替)
  const tail = [];      // 尾缓冲(原始样本真值面, k>1 折叠输入)
  for (const p of c.points) _qbStreamAppend(scratch, tail, p, CAP, true, true, c.stride);
  let pts;
  if (c.stride > 1) {
    const fp = _qbFoldParams({ schema: 2, stride: c.stride, sample_interval_s: c.si });
    pts = _qbFoldColumn(c.base || [], tail, fp);   // 非空基础列 = GET 缝合/桶种子面(r2#2)
    if (pts.length > CAP) pts = pts.slice(pts.length - CAP);
  } else {
    pts = scratch;      // k=1 直通: 逐样本点流即组点(折叠门关闭, 同一摄取入口)
  }
  out.push({ name: c.name, widx: c.widx,
    pts: pts.map((p) => ({ t: p.t, dl: p.dl, up: p.up })) });
}
console.log(JSON.stringify({ cases: out }));
"""
    proc = subprocess.run(
        [node, "-e", _NODE_STDIN, store_path, js_path, str(json_path)],
        input=probe,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"parity node 电池跑挂: {proc.stderr.strip()}"
    return json.loads(proc.stdout.strip().splitlines()[-1])["cases"]


def test_fold_parity_js_python_s1b_fixtures(tmp_path):
    """S1b fixture 8 场景 x 14 窗四面 parity: JS(真模块真跑) == Python 复刻逐位(主钉,
    「JS 活组公式与 Python 装配漂移」对生钉); 真值点 t 列 == fold_reference(形状 parity,
    已由 S1b 钉 == GET 装配); 值 == fold_reference 逐位(counter_reset k>1 桶 169 单点已知
    偏差逐位钉住, 30s GET 对账校准); tail_open 一致(trailing_nulls k>1 例外: 尾随 n 游程
    事件流静默, 空值点 GET 独有)"""
    cases = _parity_cases()
    assert len(cases) == 14, f"fixture 窗数漂移: {len(cases)}(8 场景 14 窗, 同步本电池)"
    js_cases = _run_node_fold(cases, tmp_path)
    assert len(js_cases) == len(cases)
    for c, jc in zip(cases, js_cases):
        assert (jc["name"], jc["widx"]) == (c["name"], c["widx"])
        tag = f"{c['name']} 窗{c['widx']} [{c['win']['t0']},{c['win']['t1']}) k={c['stride']}"
        # 面一(主钉): JS 真模块 == Python 复刻逐位
        assert jc["pts"] == _replica_display(c), f"JS/Python 复刻失配: {tag}"
        # 面二: 真值点 t 列 == fold_reference(形状 parity)
        ref_col = c["ref_col"]
        assert [p["t"] for p in jc["pts"]] == [p["t"] for p in ref_col], \
            f"折叠 t 列 != 参照(形状漂移): {tag}: {[p['t'] for p in jc['pts']]} vs {[p['t'] for p in ref_col]}"
        # 面三: 值 == fold_reference 逐位(已知偏差单点钉住)
        for jp, rp in zip(jc["pts"], ref_col):
            for key in ("dl", "up"):
                if jp[key] != rp[key]:
                    known = _KNOWN_VALUE_DIFF.get((c["name"], c["widx"]), set())
                    assert (rp["t"], key) in known, \
                        f"折叠值漂移(未钉例外): {tag} t={rp['t']} {key}: {jp[key]} != 参照 {rp[key]}"
        # 面四: tail_open 一致(已知例外钉住)
        fto = _tail_open(jc["pts"], c["stride"])
        if fto != c["ref_tail_open"]:
            assert (c["name"], c["widx"]) in _KNOWN_TAIL_OPEN_DIFF, \
                f"tail_open 漂移(未钉例外): {tag}: {fto} != 参照 {c['ref_tail_open']}"
        # 逐位钉住已知例外本体(偏差是确定值, 不是"任意差")
        if (c["name"], c["widx"]) in _KNOWN_VALUE_DIFF:
            b169 = next(p for p in jc["pts"] if p["t"] == 1018.0)
            assert b169["dl"] == 100 and b169["up"] == 60, \
                f"已知偏差面漂移(立点覆盖稀释 150->100): {tag}: {b169}"
        if (c["name"], c["widx"]) in _KNOWN_TAIL_OPEN_DIFF:
            assert fto is True and c["ref_tail_open"] is False, \
                f"已知例外面漂移(n 游程静默): {tag}"


def _seed_get_seam_case():
    """GET 缝合/桶种子 parity 用例构造(B2 评审 r2#2; steady_continuous 场景):
    - 显示窗 = fixture k>1 窗 [1000, 4000)(k=3, W=6);GET cut = 1004(桶 167 = [1002,1008)
      中段: 前 3 槽 1000/1002/1004 已落, 1006 仍同桶, 1008+ 新桶 = 组闭合面);
    - 基础列 = 生产 GET 落袋面: assemble_group_points(前缀槽流, [1000, 4000))(窗长驱动
      _pick_stride 恒 k=3, 与显示窗同桶几何 —— 生产 GET 即此形);手推: 脊柱 {1000, 0, 0}
      (链首立点 0 线) + GET 活尾组点 {1004, dl 115, up 48}(桶 167 两样本 Sigma delta
      460/190 bytes over 4000ms;up 47.5 银行家舍入 48 —— 种子 v 舍入误差的生产形态);
    - 尾缓冲 = 事件流 t ∈ [1006, 4000)(cut 后样本: 1006 同桶(种子合并面)+ 1008+ 跨桶
      (闭合面));种子 seed_cov = min(1004-1002+2, 6) = 4s = 组内真实覆盖和(phi=0 逐位)。
    """
    data = _fixture()
    si = data["si"]
    sc = next(s for s in data["scenarios"] if s["name"] == "steady_continuous")
    win = next(w for w in sc["windows"] if w["t1"] == 4000.0)
    slots_all = slots_from_fixture(sc["slots"])
    res_full = assemble_group_points(slots_all, win["t0"], win["t1"], si)
    assert res_full.stride == 3, f"显示窗 stride 漂移: {res_full.stride}"
    ref = fold_reference(slots_all, win["t0"], win["t1"], si, res_full.stride)
    ref_col = list(ref.spine) + ([ref.live_tail] if ref.live_tail else [])
    # GET 落袋面: 前缀槽流(ts <= cut)装配于显示窗(生产形: 窗长定 k, 已落样本定列)
    cut = 1004.0
    slots_pre = tuple(s for s in slots_all if s.ts <= cut)
    res_pre = assemble_group_points(slots_pre, win["t0"], win["t1"], si)
    assert res_pre.stride == 3 and res_pre.tail_open is True, \
        f"GET 前缀装配面漂移: stride={res_pre.stride} tail_open={res_pre.tail_open}"
    base = [dict(p) for p in res_pre.points]
    assert base[-1] == {"t": 1004.0, "dl": 115, "up": 48}, \
        f"GET 活尾组点手推漂移(桶 167 两样本 460/190 over 4s): {base[-1]}"
    # 尾缓冲 = cut 后事件流(生产载荷形态: _abs_points 换算后)
    stream = _frontend_stream(_event_stream(slots_all, si))
    tail = [dict(p) for p in stream if p["t"] > cut]
    assert tail[0]["t"] == 1006.0, f"尾缓冲首样本漂移(1006 同桶落位): {tail[0]['t']}"
    return {
        "name": "steady_continuous_seed",
        "widx": 99,
        "win": win,
        "stride": res_full.stride,
        "si": si,
        "stream": tail,
        "base": base,
        "ref_col": ref_col,
    }


def test_fold_seed_get_seam_parity(tmp_path):
    """GET 缝合/桶种子面进 parity 主钉(B2 评审 r2#2): 非空基础列(生产 GET 落袋面 =
    前缀槽流装配于显示窗)两侧同喂 —— JS 真模块 _qbFoldColumn(base, tail) == Python 镜像
    _fold_column(base, tail) 逐位(种子分支从死代码变主钉面); 语义对齐: 折叠列 ==
    fold_reference(全窗) 逐位(phi=0 清洁链种子逐位, 种子 v 舍入误差(48 vs 47.5)终值
    吸收 —— up 桶 167: 45 = (47.5x4000 + 40x2000)/6000 与 (48x4000 + 40x2000)/6000 同舍,
    40 = 1006 槽派发 up 速率(80 bytes over 2000ms;rate x cov 与种子项 v x seed_cov 同
    量纲 bytes x ms));
    组闭合面(1008+ 新桶)与种子合并面(1006 同桶)同用例覆盖。红绿双验: Python 镜像种子
    分支单侧变异(去 +si)→ 本用例红"""
    case = _seed_get_seam_case()
    js_cases = _run_node_fold([case], tmp_path)
    jc = js_cases[0]
    tag = f"seed-case [{case['win']['t0']},{case['win']['t1']}) k={case['stride']}"
    # 主钉: JS 真模块(种子分支) == Python 镜像(种子分支)逐位
    replica = _fold_column(
        [dict(p) for p in case["base"]], [dict(p) for p in case["stream"]], case["stride"], case["si"]
    )
    assert jc["pts"] == replica, f"JS/Python 种子面复刻失配: {tag}"
    # 语义对齐: 折叠列 == fold_reference(全窗) 逐位(种子面无已知偏差的实证钉)
    assert jc["pts"] == case["ref_col"], \
        f"种子面折叠列 != 参照: {tag}: {jc['pts']} vs {case['ref_col']}"


_NODE_SEED_PROBE = r"""
const fs = require("fs");
global.window = {};
global.document = { hidden: false };
eval(fs.readFileSync(process.argv[1], "utf8"));   // qb_traffic_store.js(摄取纯函数单点)
eval(fs.readFileSync(process.argv[2], "utf8"));   // qb_traffic_chart.js(真模块, 折叠经 store 消费)
const checks = [];
const ok = (name, cond) => checks.push([name, !!cond]);
// —— 兼容门(前端首次消费 meta.stride 的回落面) ——
ok("兼容门: 无 stride(旧 schema)回 null", _qbFoldParams({ interval_s: 30, sample_interval_s: 1.5 }) === null);
ok("兼容门: 无 schema 键(agg 段窗)回 null", _qbFoldParams({ stride: 3, sample_interval_s: 1.5 }) === null);
ok("兼容门: stride=1(k=1 直通窗)回 null", _qbFoldParams({ schema: 2, stride: 1, sample_interval_s: 1.5 }) === null);
ok("兼容门: si 非法回 null", _qbFoldParams({ schema: 2, stride: 3, sample_interval_s: 0 }) === null);
const fp = _qbFoldParams({ schema: 2, stride: 3, sample_interval_s: 2 });  // W = 6, 桶 167 = [1002,1008)
ok("折叠门参数面: W = k x si(meta.interval_s 同源积)", !!fp && fp.w === 6 && fp.k === 3 && fp.si === 2);
// —— 银行家舍入单点(Python round 同式; Math.round 半值向上会与读侧分叉) ——
ok("舍入: 0.5 边界 half-to-even(8.5->8, 9.5->10, -8.5->-8)",
  _qbRoundHalfEven(8.5) === 8 && _qbRoundHalfEven(9.5) === 10 && _qbRoundHalfEven(-8.5) === -8);
ok("舍入: 非半值最近邻", _qbRoundHalfEven(2.4) === 2 && _qbRoundHalfEven(2.6) === 3);
// —— 桶种子(INV-1 GET 缝合流面, 清洁链 phi=0 逐位手推) ——
// 基础列 = GET 落袋列: 脊柱(桶 166: 996/1000) + GET 活尾组点(桶 167, t=1004, 两样本
// Sigma delta 600/200 bytes over 4000ms -> v = 150/50); 尾缓冲 = GET cut(1004) 后样本
// 1006(rate 130/30) -> seed_cov = min(1004-1002+2, 6) = 4s, 折叠值 = (600x1000 +
// 130x2000)/6000 = 143.33 -> 143, up (200x1000 + 30x2000)/6000 = 43.33 -> 43(逐位)。
const base = [
  { t: 996, dl: 100, up: 40 }, { t: 1000, dl: 110, up: 45 },
  { t: 1004, dl: 150, up: 50 },   // GET 活尾组点(t = 组末样本 ts = cut)
];
const tail = [{ t: 1006, dl: 130, up: 30 }];
const out1 = _qbFoldColumn(base, tail, fp);
ok("桶种子: 活尾组点值为 Sigma 基底, 后继样本加权收敛(143 = (600+260)/6s 逐位), 活尾 t 推进",
  out1.length === 3 && out1[2].t === 1006 && out1[2].dl === 143 && out1[2].up === 43
  && out1[0].t === 996 && out1[1].t === 1000);
ok("种子入参零 mutate(纯函数面)", base.length === 3 && base[2].dl === 150 && tail.length === 1);
// 组闭合: 样本 1008 落更高桶(168) -> 桶 167 点冻结为脊柱(t=1006 值不变), 新桶点 = 活尾
// (无种子, cov = min(1008-1006, 2) = 2s -> 值 = 速率 140/35)
const tail2 = [{ t: 1006, dl: 130, up: 30 }, { t: 1008, dl: 140, up: 35 }];
const out2 = _qbFoldColumn(base, tail2, fp);
ok("组闭合: 旧桶点冻结为脊柱(值/t 不变), 新桶点为活尾(至多一个)",
  out2.length === 4 && out2[2].t === 1006 && out2[2].dl === 143 && out2[2].up === 43
  && out2[3].t === 1008 && out2[3].dl === 140 && out2[3].up === 35);
ok("INV-1: 显示列点数 = 脊柱 + 折叠桶(原始样本未直入), 活尾值 = 组均值非原始速率",
  out2.length === 4 && out2[2].dl === 143 && !out2.some((p) => p.dl === 130 && p.up === 30));
// —— 空值透传与同刻序: 基础列空值点(缺口标记)保留, 折叠桶点同刻居后(GET 同刻契约) ——
const baseN = [{ t: 1000, dl: 100, up: 40 }, { t: 1004, dl: 150, up: 50 }, { t: 1006, dl: null, up: null }];
const outN2 = _qbFoldColumn(baseN, tail, fp);
ok("空值点透传(缺口标记)与折叠桶点共存, 同刻空值在前",
  outN2.length === 3 && outN2[1].t === 1006 && outN2[1].dl === null
  && outN2[2].t === 1006 && outN2[2].dl === 143);
// 全 null 桶(断链): Sigma(cov)==0 见过 None -> null(不造 0 值孤点)
const outNN = _qbFoldColumn([], [{ t: 1006, dl: null, up: null }], fp);
ok("全 null 样本桶 = null(断链)", outNN.length === 1 && outNN[0].dl === null && outNN[0].up === null);
// —— _qbStreamOnLoad 落袋面真跑(getPoints 基线落位 + 尾缓冲折叠派生, 原始点不入列) ——
const methods = window.AQB_QB_TRAFFIC.methods;
const meta = { interval_s: 6, sample_interval_s: 2, schema: 2, stride: 3, span_s: 60 };
const col = { points: [{ t: 996, dl: 100, up: 40 }, { t: 1000, dl: 110, up: 45 }, { t: 1004, dl: 150, up: 50 }],
  totals: [], limits: [], meta: meta };
const vm = Object.assign({}, methods, {
  qbTrafficOn: true,
  _qbStreams: { global: { want: true, tail: [], seq: null, lastT: 0, getPoints: null } },
  _qbCharts: null, qbHistData: col,
});
vm._qbStallBadgeSyncChart = () => {};
vm._qbStreamOnLoad("global", col, null);
const st = vm._qbStreams.global;
ok("落袋面: getPoints 基线落位(折叠基准单点) + 空尾缓冲显示列 = 基础列原样(逐位)",
  st.getPoints.length === 3 && st.getPoints[2].t === 1004 && st.getPoints[2].dl === 150
  && st.store.getSnapshot().points.length === 3 && st.store.getSnapshot().points[2].dl === 150);
ok("落袋面: 尾缓冲折叠派生(样本 1006/1008 折进活尾, 原始点不入列)", (() => {
  // S7: 尾缓冲唯一真值在 store 快照(不再镜像 st.tail / d.points)
  vm._qbStreams.global.store = QBTrafficStore.create({
    tail: [{ t: 1006, dl: 130, up: 30 }, { t: 1008, dl: 140, up: 35 }] });
  vm._qbStreamOnLoad("global", col, null);
  const dp = vm._qbStreams.global.store.getSnapshot().points;
  return dp.length === 4 && dp[2].t === 1006 && dp[2].dl === 143 && dp[3].t === 1008 && dp[3].dl === 140;
})());
console.log(JSON.stringify({ ok: checks.filter((c) => c[1]).length, total: checks.length,
  failed: checks.filter((c) => !c[1]).map((c) => c[0]) }));
"""


def test_fold_seed_closure_and_compat_node_battery():
    """node 行为级真跑真图模块(无桩无跳过): 兼容门四态(无 stride/无 schema(agg 段窗)/
    stride=1 直通窗/si 非法回 null)+ 折叠门参数面(W = k x si) + 银行家舍入单点 + 桶种子
    (GET 活尾组点值为 Sigma 基底, 清洁链 phi=0 逐位手推 143/43) + 组闭合(旧桶点冻结脊柱/
    新桶点活尾) + INV-1 单一形状(k>1 无原始样本第二形态) + 空值透传/同刻空值在前/全 null
    桶 + _qbStreamOnLoad 落袋面真跑(getPoints 基线落位 + 尾缓冲折叠派生)"""
    shared = os.path.join(STATIC_ROOT, "shared")
    js_path = os.path.join(shared, _CHART_NAME)
    store_path = os.path.join(shared, _STORE_NAME)
    node = shutil.which("node")
    assert node, "node 不可用: 折叠行为电池无静默跳过口径"
    proc = subprocess.run(
        [node, "-e", _NODE_STDIN, store_path, js_path],
        input=_NODE_SEED_PROBE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, f"折叠行为 node 电池跑挂: {proc.stderr.strip()}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["failed"] == [], \
        f"折叠行为电池 {report['ok']}/{report['total']} 过, 失败: {report['failed']}"


def test_fold_inv1_static_pins():
    """INV-1 静态钉(chart/store 双源面): 折叠/摄取/修剪数据变换只在 store.ingestFrame 与
    store.reconcileGet 定义内, chart 帧面/落袋面只经 store.commit 落袋(store 定义 + chart 调用
    双钉); st.getPoints 生命周期三件; 折叠门 schema===2 且 stride>1(无 stride/agg 段窗/k=1
    回落现行为)由 chart 传 opts、store 同判; k>1 修正面 = 尾缓冲同位 entry(provenance 门语义
    保留); 合流点显示列写面仅 commit 快照(无原始样本直写通道)"""
    js_path = os.path.join(STATIC_ROOT, "shared", _CHART_NAME)
    js = open(js_path, encoding="utf-8").read()
    store = open(os.path.join(STATIC_ROOT, "shared", _STORE_NAME), encoding="utf-8").read()
    # 折叠单点与合流处消费(INV-1: 入列口之后无原始点第二形态的唯一保证面)
    js_code = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    js_code = re.sub(r"//[^\n]*", "", js_code)
    for name in ("_qbRetainHistory", "_qbFoldParams", "_qbRoundHalfEven", "_qbFoldColumn"):
        assert f"function {name}(" not in js_code and not re.search(rf"(?<![\w.]){name}\(", js_code) and store.count(
            f"function {name}("
        ) == 1 and f"var {name} = QBTrafficStore.{name};" in store, f"{name} 定义/裸调用/导出面漂移"
    # S2c-SSE: 帧面数据变换整体迁 store.ingestFrame —— chart 对四件套零直接消费
    for name in ("_qbFoldColumn", "_qbFoldParams", "_qbRetainHistory", "_qbStreamAppend", "_qbTrimStaleHead"):
        assert js_code.count("QBTrafficStore." + name + "(") == 0, \
            f"chart 残留 {name} 直接消费(S2c 后数据变换只在 store.ingestFrame/reconcileGet)"
    # S2c-GET 数据变换整体在 store.reconcileGet 定义, chart 只留调用+commit 落袋骨架
    rg = re.search(r"function reconcileGet\(oldPoints, data, meta, opts\) \{\n(.*?)\n    \}", store, re.S)
    assert rg and "reconcileGet: reconcileGet" in store, "store.reconcileGet 定义/导出面漂移"
    rb = rg.group(1)
    assert "_qbFoldParams(meta)" in rb and "_qbFoldColumn(base, tail, fp)" in rb \
        and "_qbRetainHistory(oldPoints, pts, keepLine)" in rb \
        and "_qbRetainHistory(oldPoints, points, keepLine)" in rb \
        and "_qbStreamAppend(points, tail, p, cap, false)" in rb \
        and "tail = (Array.isArray(o.tail) ? o.tail : []).filter((p) => p.t > cut);" in rb \
        and rb.count("aT = anchorT > 0 ? Math.max(anchorT, tailT) : tailT;") == 2, \
        "store.reconcileGet 缺落袋数据变换(裁尾/折叠/历史保留/k=1 尾归并/余量线锚判据)"
    assert rb.count("points.splice(0, points.length - cap);") == 2, \
        "store.reconcileGet cap 裁剪面漂移(k>1 折叠/k=1 尾归并各一处)"
    # S2c-SSE 帧数据变换整体在 store.ingestFrame 定义内, 钉住四分支/折叠/修剪的调用字面量
    ig = re.search(r"function ingestFrame\(points, tail, pts, opts\) \{\n(.*?)\n    \}", store, re.S)
    assert ig and "ingestFrame: ingestFrame" in store, "store.ingestFrame 定义/导出面漂移"
    ib = ig.group(1)
    assert "_qbStreamAppend(outPoints, outTail, p, cap, book, allowMid, stride)" in ib \
        and "_qbFoldParams(o.meta)" in ib \
        and "outPoints = _qbFoldColumn(o.base, outTail, fp);" in ib \
        and "const trimmed = _qbTrimStaleHead(outPoints, trimS, o.anchorT);" in ib \
        and "return { points: outPoints, tail: outTail, advanced: advanced, changed: changed };" in ib, \
        "store.ingestFrame 缺帧数据变换(摄取/折叠重建/保留窗修剪/变化回执)"
    frm = re.search(r"_qbStreamFrame\(scope, fr\) \{\n(.*?)\n    \},", js, re.S)
    assert frm, "_qbStreamFrame 函数体定位失败(签名漂移? 同步本守阵)"
    # r1#1: 帧面 opts 字面量逐项钉死 —— 折叠基线必须 = st.getPoints(误传 d.points/漏传须红),
    # meta/allowMid/stride/trimS/anchorT/cap 任一漂移守阵须红(旧钉只覆盖调用前缀)。
    for lit in (
        "base: st.getPoints",
        "meta: meta",
        "allowMid: allowMid",
        "stride: stride",
        "trimS: spanS > 0 ? spanS + (stepS > 0 ? stepS * 2 : 0) : 0",
        "anchorT: aT",
        "cap: _QB_RAW_POINTS_MAX + _QB_STREAM_TAIL_HEADROOM",
    ):
        assert lit in frm.group(1), f"_qbStreamFrame ingestFrame opts 字面量漂移: {lit}"
    assert "const rec = st.store.ingestFrame(this._qbPointsOf(scope), this._qbTailOf(scope), pts, {" \
        in frm.group(1) \
        and "advanced = rec.advanced;" in frm.group(1) \
        and "st.store.commit({ replacePoints: rec.points, replaceTail: rec.tail," in frm.group(1) \
        and "yCap: this._qbYCapOf(scope)" in frm.group(1) \
        and "st.tail.splice" not in frm.group(1) \
        and "d.points = snap.points.slice()" not in frm.group(1), \
        "_qbStreamFrame 缺 ingestFrame -> commit(yCap) 落袋骨架(S7 快照无回写镜像)"
    ol = re.search(r"_qbStreamOnLoad\(scope, data, oldPoints\) \{\n(.*?)\n    \},", js, re.S)
    assert ol, "_qbStreamOnLoad 函数体定位失败(签名漂移? 同步本守阵)"
    ol_body = ol.group(1)
    assert "const rec = st.store.reconcileGet(" in ol_body \
        and "st.store.commit({ replacePoints: rec.points, replaceTail: rec.tail," in ol_body \
        and "yCap: this._qbYCapOf(scope)" in ol_body \
        and "st.swap = true;" in ol_body \
        and "st.getPoints = rec.base;" in ol_body \
        and "d.points = snap.points.slice()" not in ol_body, \
        "_qbStreamOnLoad 缺 store.reconcileGet -> commit 落袋骨架(S7 快照无回写镜像)"
    for lit in (
        "QBTrafficStore._qbFoldParams(d && d.meta)", "QBTrafficStore._qbFoldColumn(base, st.tail, fp)",
        "QBTrafficStore._qbRetainHistory(", "QBTrafficStore._qbStreamAppend("
    ):
        assert lit not in ol_body, f"chart 落袋面残留已迁走的数据变换字面量: {lit}"
    # 原始样本唯一摄取通道: 定义单点在 store, chart 只经 store.ingestFrame 消费
    assert "function _qbStreamAppend(" not in js, \
        "chart 侧残留摄取函数定义(S1 快照缝: 纯函数只在 store 单点维护)"
    assert store.count("function _qbStreamAppend(") == 1, \
        f"store 摄取定义漂移: {store.count('function _qbStreamAppend(')}(恰一处)"
    # r1#3: 剥注释后钉「裸别名通道零处 + chart 直调零处」—— 只数带前缀调用会漏掉
    # 裸 _qbStreamAppend( 回潮(旧 script 别名通道), 别名一复活本守阵必须红。
    n_bare = len(re.findall(r"(?<![\w.])_qbStreamAppend\(", js_code))
    n_append = len(re.findall(r"_qbStreamAppend\(", js_code))
    assert n_bare == 0 and n_append == 0, \
        f"_qbStreamAppend 调用面漂移: 裸别名 {n_bare} / chart 总调用 {n_append}" \
        "(零裸别名 + 帧面零直调; 摄取只在 store.ingestFrame 单点)"
    assert js_code.count("st.store.ingestFrame(") == 1, \
        "chart 帧面摄取消费点漂移(须恰一处 store.ingestFrame)"
    # st.getPoints 生命周期(折叠基线随会话归置 / 落袋重建)
    assert "getPoints: null," in js and js.count("st.getPoints = null;") == 2 \
        and js.count("st.getPoints = rec.base;") == 1, \
        "st.getPoints 生命周期漂移(ensure 建字段 / start+stop 归置 / onload 落袋基线)"
    # 折叠门兼容面(schema===2 且 stride>1; k=1 直通/agg 段窗回落现行为)
    assert "if (!(k > 1) || !(si > 0)) return null;" in store, \
        "折叠门缺兼容判据(stride=1 直通窗 / si 非法回 null —— 无 stride/agg 段窗回落现行为)"
    # k>1 修正面 = 尾缓冲同位 entry(provenance 门语义保留: 中段分支 + 列末首分支) ——
    # 中段分支结构钉: 尾缓冲降序倒扫同位查找 -> 无同位丢弃 -> 同值幂等 -> 原位改写
    k1_mid = re.search(
        r"if \(stride > 1\) \{\n(?:[^}]|\n)*?let j = tail\.length - 1;\n"
        r"(?:[^}]|\n)*?if \(j < 0 \|\| tail\[j\]\.t < q\.t\) return false;\n"
        r"(?:[^}]|\n)*?if \(_qbPointEq\(tail\[j\], q\)\) return false;\n"
        r"(?:[^}]|\n)*?tail\[j\] = q;", store
    )
    assert k1_mid, "k>1 中段修正面漂移(尾缓冲同位 entry 才改写, 显示列由折叠重建拾取)"
    assert "if (tailSame < 0) return false;" in store and "tail[tailSame] = q;" in store, \
        "k>1 列末同 t 门漂移(首分支同受尾缓冲 provenance 门)"
    # 合流点显示列写面仅 commit 快照, 无原始样本直写通道 —— 扫赋值形 + mutation 形
    # (push/splice/unshift, B2 评审 r2#3: 新插 push 形摄取口不得绕钉; 折叠/修剪/cap 裁剪
    # 已整体迁 store.ingestFrame/store.reconcileGet, chart 侧零写面)。
    allowed_assign = ("snap.points.slice()", )
    allowed_mutate = ()
    for body, tag in ((frm.group(1), "frame"), (ol_body, "onload")):
        for w in re.findall(r"d\.points = ([^;]+);", body):
            assert w in allowed_assign, \
                f"{tag} 合流点出现显示列直写面(违 INV-1 单一形状): d.points = {w}"
        for w in re.findall(r"d\.points\.(push|splice|unshift)\(([^;]+)\)", body):
            assert f"d.points.{w[0]}({w[1]})" in allowed_mutate, \
                f"{tag} 合流点出现显示列 mutation 形直写面(违 INV-1 单一形状): " \
                f"d.points.{w[0]}({w[1]})"
    n_splice = sum(len(re.findall(r"d\.points\.splice\(0, d\.points\.length - cap\)", b.group(1))) for b in (frm, ol))
    assert n_splice == 0, \
        f"cap 裁剪 splice 出现面漂移: {n_splice}(帧面/落袋面两处均迁 store)"
