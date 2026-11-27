"""test_traffic_seam_s1b_battery 测试计划: S1b 对账等价电池(计划 26-11-26-2333 §04 S1,
INV-3 判据面)—— 同一批样本槽流 fixture(tests/unit/fixtures/traffic_seam_s1b_fixtures.json,
生成单点 gen_traffic_seam_s1b.py)喂两侧: 事件折叠参照(traffic_seam_s1b_support.
fold_reference, 前端 F1 公式 Python 复刻, 独立实现不 import 装配)与 GET 装配
(auto_qb.core.traffic_group_assembly.assemble_group_points)。断言口径(每窗):
1) 折叠脊柱 == GET 真值点列去末真值点, t/dl/up 逐位相等;
2) 折叠活尾组点 == GET 末真值点;
3) tail_open 两侧一致;
4) k=1 场景折叠逐样本恒等;
5) 摊配场景改写后两侧同改(带改写折叠 == GET 逐位), 改写幅度只影响值不改形状
   (无改写折叠同 t 列同 tail_open, 差异点集 == 改写目标点集)。
空值点为 GET 独有(事件流如实静默), 对账只对真值点集; stride 由 GET 装配给出后喂
折叠侧(生产流: 前端先 GET meta.stride 再折叠事件)。

## 测试计划(每个测试函数一条)
- test_steady_continuous_equivalence: 稳态连续 —— k=1 与 k>1 两窗逐位等价(脊柱/活尾/
  tail_open); 桶值语义抽查(桶 167 三样本均值 120/45 手推逐位)
- test_gap_reconnect_equivalence: 缺口断连恢复 —— n 游程显式空值点 @1020(GET 独有,
  折叠如实静默); 恢复样本诚实缩放(值 = 跨度均值速率 200/50, 非覆盖段高速率), 两侧同值
- test_counter_reset_equivalence: 台阶计数器重置 —— 重置样本差分 None: k=1 该向 0 线
  (up 正常), k>1 不污染同桶(桶 169 dl 150 / up 60 手推逐位), 两侧同判
- test_seam_spread_rewrite_equivalence: 摊配追溯改写 —— 改写记录非空, 带改写折叠 ==
  GET 逐位(两侧同改); 无改写折叠同 t 列同 tail_open, 差异点集 == 改写目标点集(幅度
  只影响值不改形状); 收口样本拿余额(dl 17 / up 9), z 槽点值被改写; k>1 改写落脊柱桶
- test_trailing_null_slots_tail_open: 尾随空值槽 —— 空值点 @1020 居末(GET 列尾非活尾),
  tail_open 两侧一致 False, 活尾组点仍 == GET 末真值点(t = 1018); k=1 窗恒 False 一致
- test_whole_window_reset_equivalence: 整窗重置 —— 全组 0 线 / totals 逐向全 None /
  tail_open 按尾点身份 True, 两侧一致(评审反例 2 形态)
- test_k1_passthrough_identity: k=1 直通窗 —— 折叠逐样本恒等: 点数 == 窗内样本数,
  t == 样本 ts 序列, 等值对出 delta 0 点, 链首 0 线
- test_kgt1_sliding_window_reconcile: k>1 长窗跨窗滑动对账 —— 两窗各自逐位等价; 脊柱
  跨窗逐位不动(共同脊柱桶相等), 仅窗首跨界桶(t = 1030)单点有界改写, 活尾桶两窗同值

线程/时钟纪律: 纯函数层无时钟无文件(除 fixture JSON 只读)—— 窗口由 fixture 给定固定
epoch, 输入 V4Slot 直构; 场景清洁链(dt_s = si)无写侧漂移, 期望值手工逐位推导可核对。
"""
import json
from pathlib import Path

from auto_qb.core.traffic_group_assembly import assemble_group_points

from traffic_seam_s1b_support import fold_reference, slots_from_fixture

_FIXTURE = Path(__file__).parent / "fixtures" / "traffic_seam_s1b_fixtures.json"
_SI = 2.0  # fixture 全场景统一采样间隔(与 JSON "si" 字段同源, 断言钉住)


def _fixture():
    with open(_FIXTURE, encoding="utf-8") as f:
        data = json.load(f)
    assert data["schema"] == "traffic-seam-s1b-fixture/1"
    assert data["si"] == _SI
    return data


def _scenario(name):
    sc = next(s for s in _fixture()["scenarios"] if s["name"] == name)
    return sc, slots_from_fixture(sc["slots"])


def _null_points(res):
    """GET 点列中的显式空值点(totals 项 None —— 缺口标记; 断链组点的 totals 仍是 dict)"""
    return [p for p, tt in zip(res.points, res.totals) if tt is None]


def _assert_window_equivalence(slots, win, si, ctx):
    """单窗两侧对账(断言 1/2/3): 先 GET 装配(取 stride), 后折叠参照(生产流同序);
    逐位比较真值点集: 折叠脊柱 == GET 真值点列去末点, 折叠活尾 == GET 末真值点,
    tail_open 一致。返回 (GET 结果, 折叠结果, GET 真值点列)。"""
    res = assemble_group_points(slots, win["t0"], win["t1"], si)
    folded = fold_reference(slots, win["t0"], win["t1"], si, res.stride)
    real = [p for p, tt in zip(res.points, res.totals) if tt is not None]
    tag = f"{ctx} / 窗 [{win['t0']},{win['t1']})({win['note']})"
    assert folded.spine == tuple(real[:-1]), f"脊柱逐位失配: {tag}"
    assert folded.live_tail == (real[-1] if real else None), f"活尾逐位失配: {tag}"
    assert folded.tail_open == res.tail_open, f"tail_open 失配: {tag}(GET={res.tail_open})"
    return res, folded, real


def _by_t(points, t):
    """按 t 取点(场景流无同刻真值点同 t 冲突面 —— 空值点同 t 共存形态在断言面单独处理)"""
    hits = [p for p in points if p["t"] == t]
    assert len(hits) == 1, f"t={t} 非唯一点: {hits}"
    return hits[0]


def test_steady_continuous_equivalence():
    """稳态连续: k=1 与 k>1 两窗逐位等价; 桶值语义抽查: 桶 167 = {1002,1004,1006}
    均值 dl 120 / up 45 手推逐位(220+240+260)/6s 与 (90+100+80)/6s"""
    sc, slots = _scenario("steady_continuous")
    res1, _f1, real1 = _assert_window_equivalence(slots, sc["windows"][0], _SI, sc["name"])
    assert res1.stride == 1 and len(real1) == 30  # k=1 直通: 窗内 30 样本每样本一点
    res3, f3, real3 = _assert_window_equivalence(slots, sc["windows"][1], _SI, sc["name"])
    assert res3.stride == 3 and f3.tail_open is True  # k>1: 活尾 = 最高时间桶组点
    b167 = _by_t(real3, 1006.0)
    assert b167 == {"t": 1006.0, "dl": 120, "up": 45}  # 桶值 = Sigma delta x 1000 / Sigma 覆盖毫秒


def test_gap_reconnect_equivalence():
    """缺口断连恢复: n 游程显式空值点 @1020(GET 独有, 折叠无空值点面); 恢复样本 1028
    诚实缩放: delta 2000 / 覆盖 2000ms / 跨度 10000ms -> 值 200(= 跨度均值速率, 非覆盖段
    高速率 1000 不冒充); k=1/k>1 两窗两侧逐位等价"""
    sc, slots = _scenario("gap_reconnect")
    res1, _f1, real1 = _assert_window_equivalence(slots, sc["windows"][0], _SI, sc["name"])
    res3, _f3, real3 = _assert_window_equivalence(slots, sc["windows"][1], _SI, sc["name"])
    assert [p["t"] for p in _null_points(res3)] == [1020.0]  # 4 槽 n 游程折叠一点
    resume = _by_t(real1, 1028.0)
    assert resume == {"t": 1028.0, "dl": 200, "up": 50}  # 诚实缩放: step x 覆盖 // 跨度
    # 字节真值不被速率缩放传染: 恢复样本 totals 含跨缺口全量快照差分(2000/500)
    # (k=1 组点 t = 样本 ts, 逐样本直读; k>1 面该差分并入桶 171 的组 totals)
    tt = next(t for t in res1.totals if t is not None and t["t"] == 1028.0)
    assert tt["dl"] == 2000 and tt["up"] == 500


def test_counter_reset_equivalence():
    """台阶计数器重置: 重置样本 1016 dl 差分 None —— k=1 该向 0 线(D4)且 up 正常(60);
    k>1 同桶 169(t = 1018)不被污染: dl = (300+300)/4s = 150, up = 60 手推逐位; 两侧逐位等价"""
    sc, slots = _scenario("counter_reset")
    res1, _f1, real1 = _assert_window_equivalence(slots, sc["windows"][0], _SI, sc["name"])
    res3, _f3, real3 = _assert_window_equivalence(slots, sc["windows"][1], _SI, sc["name"])
    assert _by_t(real1, 1016.0) == {"t": 1016.0, "dl": 0, "up": 60}  # 重置向 0 线, 另一向真值
    assert _by_t(real3, 1018.0) == {"t": 1018.0, "dl": 150, "up": 60}  # 同桶混合: 重置仅失己差分
    # totals 逐向独立: 重置向 None / 另一向真值(k=1 组点 t = 样本 ts 逐样本直读)
    tt = next(t for t in res1.totals if t is not None and t["t"] == 1016.0)
    assert tt["dl"] is None and tt["up"] == 120


def test_seam_spread_rewrite_equivalence():
    """摊配追溯改写: 改写记录非空(k=1 逐 z 样本点 / k>1 落脊柱桶); 带改写折叠 == GET
    逐位(两侧同改, 已由逐位断言覆盖); 无改写折叠(apply_shares=False, 现行事件流 INV-2
    静默吸收形态)同 t 列同 tail_open, 差异点集 == 改写目标点集(幅度只影响值不改形状);
    收口样本拿余额(dl step_w 523 - 摊回 506 = 17 / up 261 - 252 = 9), 首 z 槽点值被改写
    (0 -> 份额/覆盖)"""
    sc, slots = _scenario("seam_spread")
    res1, f1, real1 = _assert_window_equivalence(slots, sc["windows"][0], _SI, sc["name"])
    res3, f3, real3 = _assert_window_equivalence(slots, sc["windows"][1], _SI, sc["name"])
    assert f1.corrections and f3.corrections  # 改写记录非空(两侧同改的改写清单)
    # 收口余额 = step_w - 末项累计目标(末项 cum = Sigma 游程项覆盖 60000, 分母含收口对
    # 覆盖 62000): dl 523 - 523x60000//62000 = 17 -> round(8.5) = 8(银行家舍入);
    # up 261 - 252 = 9 -> round(4.5) = 4
    assert _by_t(real1, 1073.0) == {"t": 1073.0, "dl": 8, "up": 4}  # 收口拿余额(非零)
    assert _by_t(real1, 1004.0)["dl"] > 0  # 首 z 槽点值被改写(原等值 delta 0 点)
    assert [p["t"] for p in _null_points(res3)] == [1062.0]  # 重启缝真空标记(GET 独有)
    for res, folded, stride, t0, t1 in (
        (res1, f1, res1.stride, 1000.0, 1100.0),
        (res3, f3, res3.stride, 1000.0, 4000.0),
    ):
        plain = fold_reference(slots, t0, t1, _SI, stride, apply_shares=False)
        assert plain.corrections == folded.corrections  # 记录面不随落值开关变化
        with_tail = folded.spine + ((folded.live_tail, ) if folded.live_tail else ())
        with_tail_plain = plain.spine + ((plain.live_tail, ) if plain.live_tail else ())
        assert [p["t"] for p in with_tail_plain] == [p["t"] for p in with_tail]  # 形状不改
        assert plain.tail_open == folded.tail_open
        diff_t = {p["t"] for p, q in zip(with_tail, with_tail_plain) if p != q}
        assert diff_t == {c["t"] for c in folded.corrections}  # 差异恰为改写目标点集
        assert diff_t  # 改写幅度非零
    assert all(c["t"] != 1073.0 for c in f3.corrections)  # k>1: 改写落脊柱桶(活尾不在改写集)


def test_trailing_null_slots_tail_open():
    """尾随空值槽: 空值点 @1020 居末(GET 列尾是空值点非活尾组点) -> tail_open 两侧一致
    False; 活尾组点仍 == GET 末真值点(t = 1018); k=1 窗 tail_open 恒 False 两侧一致"""
    sc, slots = _scenario("trailing_nulls")
    res1, f1, real1 = _assert_window_equivalence(slots, sc["windows"][0], _SI, sc["name"])
    res3, f3, real3 = _assert_window_equivalence(slots, sc["windows"][1], _SI, sc["name"])
    assert [p["t"] for p in _null_points(res3)] == [1020.0]  # 尾随 n 游程折叠一点
    assert res3.points[-1]["t"] == 1020.0 and res3.points[-1]["dl"] is None  # 空值点居列末
    assert res3.tail_open is False and f3.tail_open is False
    assert f3.live_tail["t"] == 1018.0 and real3[-1]["t"] == 1018.0  # 活尾 = 末真值点
    assert res1.tail_open is False and f1.tail_open is False  # k=1 直通窗恒 False


def test_whole_window_reset_equivalence():
    """整窗重置: 每对差分回落 -> 全组 0 线(连续链无 broke)/ totals 逐向全 None /
    tail_open 按尾点身份 True(不看 totals), 两侧一致 —— 26-11-27 评审反例 2 形态"""
    sc, slots = _scenario("whole_window_reset")
    res, f, real = _assert_window_equivalence(slots, sc["windows"][0], _SI, sc["name"])
    assert res.stride == 4 and len(real) == 3  # 桶宽 8s: 桶 125/126/127
    assert all(p["dl"] == 0 and p["up"] == 0 for p in real)
    assert all(t is not None and t["dl"] is None and t["up"] is None for t in res.totals)
    assert res.tail_open is True and f.tail_open is True  # 尾点身份判定
    assert f.live_tail["t"] == 1018.0


def test_k1_passthrough_identity():
    """k=1 直通窗逐样本恒等: 点数 == 窗内样本数(12), t == 样本 ts 序列; 等值对出 delta 0
    点(t = 1008 / 1016), 链首无基线 0 线(t = 1000); 两侧逐位等价"""
    sc, slots = _scenario("k1_passthrough")
    res, f, real = _assert_window_equivalence(slots, sc["windows"][0], _SI, sc["name"])
    assert res.stride == 1
    n_in = sum(1 for s in slots if s.obs is not None and 1000.0 <= s.ts < 1060.0)
    assert len(real) == n_in == 12  # 每样本恒一点(抖动/等值不合并)
    assert [p["t"] for p in real] == [1000.0 + _SI * i for i in range(12)]  # t == 样本 ts
    assert _by_t(real, 1000.0) == {"t": 1000.0, "dl": 0, "up": 0}  # 链首无基线 0 线
    assert _by_t(real, 1008.0)["dl"] == 0 and _by_t(real, 1016.0)["dl"] == 0  # 等值对 delta 0


def test_kgt1_sliding_window_reconcile():
    """k>1 长窗跨窗滑动对账: 两窗(窗沿平移 30s)各自与折叠参照逐位等价; 脊柱跨窗逐位
    不动(共同脊柱桶 t/值相等), 仅窗首跨界桶(t = 1030)单点有界改写(W1 三成员 vs W2 只收
    窗内单成员), 活尾桶(t = 1118)两窗同值; 左缘桶随窗滑出即丢"""
    sc, slots = _scenario("kgt1_sliding")
    res1, f1, real1 = _assert_window_equivalence(slots, sc["windows"][0], _SI, sc["name"])
    res2, f2, real2 = _assert_window_equivalence(slots, sc["windows"][1], _SI, sc["name"])
    assert res1.stride == 3 and res2.stride == 3  # 滑动不换窗(k 由窗长决定, 与窗沿无关)
    assert f1.tail_open is True and f2.tail_open is True
    s1 = {p["t"]: p for p in f1.spine}
    s2 = {p["t"]: p for p in f2.spine}
    win2 = sc["windows"][1]
    head_t = min(s.ts for s in slots if s.ts >= win2["t0"])  # W2 窗首样本 ts = 1030.0(窗首跨界桶组点 t)
    common = set(s1) & set(s2)
    assert head_t in common and len(common) > 10  # 共同脊柱桶充分存在
    for t in common:
        if t == head_t:
            continue
        assert s1[t] == s2[t], f"脊柱桶 {t} 跨窗改写: {s1[t]} != {s2[t]}"
    assert s1[head_t] != s2[head_t]  # 窗首跨界桶单点有界改写(窗沿左移重写一次)
    assert f1.live_tail == f2.live_tail  # 活尾桶两窗同值(t = 1118, 槽流未变)
    assert {p["t"] for p in real1} - {p["t"] for p in real2}  # 左缘桶滑出即丢(W1 独有)
