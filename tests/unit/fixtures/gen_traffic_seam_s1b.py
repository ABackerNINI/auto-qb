"""gen_traffic_seam_s1b: S1b 对账等价电池 fixture 生成器(源单点, 计划 26-11-26-2333 §04 S1)

确定性生成(无随机, 重跑逐字节同值)一套样本槽流场景, 落 JSON 供两侧消费:
- Python 侧: tests/unit/test_traffic_seam_s1b_battery.py(事件折叠参照 vs GET 装配);
- 前端 S2 parity 电池(计划 F1/S2)复用同一 JSON —— 槽 dict 形态与窗口参数自足,
  期望语义注记内嵌, 折叠口径见 "contract" 字段。

运行: python tests/unit/fixtures/gen_traffic_seam_s1b.py
输出: tests/unit/fixtures/traffic_seam_s1b_fixtures.json

槽 dict 形态: {"ts": float 秒, "dt_s": float 声称覆盖秒, "obs": [dl_rate, up_rate,
dl_total, up_total] | None, "is_zero": bool} —— obs None = n 槽(断连), is_zero True =
z 槽(空闲观测, totals 冻结)。所有场景等节拍清洁链(dt_s = si = 2.0, 无写侧漂移槽),
事件源差分点口径与读侧装配在该形态下逐位同判(漂移链的有界偏差不在本电池覆盖面)。

场景对账口径(电池断言, INV-3):
1) 折叠脊柱 == GET 脊柱(GET 真值点列去末真值点)t/dl/up 逐位相等;
2) 折叠活尾组点 == GET 末真值点;
3) tail_open 两侧一致;
4) k=1 场景折叠逐样本恒等;
5) 摊配场景改写后两侧同改, 改写幅度只影响值不改形状。
"""
import json
import os

_SI = 2.0  # 采样间隔(秒), 全场景统一

_FIXTURE_VERSION = 1


def _r(ts, dl_rate, up_rate, dl_total, up_total, dt_s=_SI):
    """r 槽(观测采样)"""
    return {"ts": ts, "dt_s": dt_s, "obs": [dl_rate, up_rate, dl_total, up_total], "is_zero": False}


def _z(ts, dl_total, up_total, dt_s=_SI):
    """z 槽(空闲观测, totals 冻结)"""
    return {"ts": ts, "dt_s": dt_s, "obs": [0, 0, dl_total, up_total], "is_zero": True}


def _n(ts, dt_s=_SI):
    """n 槽(断连, 无观测)"""
    return {"ts": ts, "dt_s": dt_s, "obs": None, "is_zero": False}


def _steady():
    """稳态连续: 40 样本等节拍清洁链, 速率按 i%5 / i%3 确定性变化(桶均值有区分度)"""
    slots = []
    dl_t, up_t = 1000, 400
    for i in range(40):
        ts = 1000.0 + _SI * i
        dr, ur = 100 + 10 * (i % 5), 40 + 5 * (i % 3)
        if i:
            dl_t += dr * 2
            up_t += ur * 2
        slots.append(_r(ts, dr, ur, dl_t, up_t))
    return slots


def _gap_reconnect():
    """缺口(断连后恢复): 10 样本 -> 4 槽 n 游程(1020..1026) -> 10 样本恢复;
    缺口期字节按 200/50 B/s 真实流动(计数器继续), 恢复样本诚实缩放"""
    slots = []
    dl_t, up_t = 1000, 400
    for i in range(10):
        ts = 1000.0 + _SI * i
        dr, ur = 100 + 10 * (i % 4), 40
        if i:
            dl_t += dr * 2
            up_t += ur * 2
        slots.append(_r(ts, dr, ur, dl_t, up_t))
    for j in range(4):
        slots.append(_n(1020.0 + _SI * j))
    # 恢复样本 1028: 对跨 10s(1028-1018), 覆盖 2s -> dl delta 2000(200 B/s x 10s),
    # up delta 500(50 B/s x 10s); marked + 空游程 -> 诚实缩放 step x 覆盖 // 跨度
    dl_t += 2000
    up_t += 500
    for i in range(10):
        ts = 1028.0 + _SI * i
        dr, ur = 120 + 10 * (i % 3), 40
        if i:
            dl_t += dr * 2
            up_t += ur * 2
        slots.append(_r(ts, dr, ur, dl_t, up_t))
    return slots


def _counter_reset():
    """台阶(计数器重置): 8 样本上升 -> 重置样本 1016(dl 回落 300, up 继续) -> 5 样本新链恢复"""
    slots = []
    dl_t, up_t = 800, 400
    for i in range(8):
        ts = 1000.0 + _SI * i
        if i:
            dl_t += 300
            up_t += 120
        slots.append(_r(ts, 150, 60, dl_t, up_t))
    dl_t = 300  # dl 计数器回落(qB 非优雅重启形态), up 不受影响
    up_t += 120
    slots.append(_r(1016.0, 150, 60, dl_t, up_t))
    for i in range(5):
        ts = 1018.0 + _SI * i
        dl_t += 300
        up_t += 120
        slots.append(_r(ts, 150, 60, dl_t, up_t))
    return slots


def _seam_spread():
    """摊配(对已派发点追溯改写): 2 r 样本 -> 30 槽 z 形冻结游程(1004..1062) ->
    重启缝收口样本 1073(dt_s 2, 对跨 11s, 9s 真空 < 60s 停机洞): 真空标记 marked 触发
    摊配, step_w = step x 覆盖 // 跨度(dl 523 / up 261)按累计覆盖份额摊回各 z 槽所在组
    (摊回 dl 506 / up 252), 余额归收口样本(dl 17 / up 9 -> 点值 8/4, 银行家舍入)"""
    slots = []
    dl_t, up_t = 1000, 500
    slots.append(_r(1000.0, 200, 100, dl_t, up_t))
    dl_t += 400
    up_t += 200
    slots.append(_r(1002.0, 200, 100, dl_t, up_t))  # 台阶后立锚: 游程值 = 冻结值 1400/700
    for j in range(30):
        slots.append(_z(1004.0 + _SI * j, dl_t, up_t))
    dl_t += 600
    up_t += 300
    slots.append(_r(1073.0, 300, 150, dl_t, up_t))  # 收口台阶: z 游程闭合, 摊配触发
    return slots


def _trailing_nulls():
    """尾随空值槽: 10 样本(1000..1018) -> 5 槽尾随 n 游程(1020..1028):
    空值点 t = floor(1020) = 1020 大于活尾组点 t = 1018 -> 列尾是空值点, tail_open False"""
    slots = []
    dl_t, up_t = 600, 300
    for i in range(10):
        ts = 1000.0 + _SI * i
        if i:
            dl_t += 260
            up_t += 110
        slots.append(_r(ts, 130, 55, dl_t, up_t))
    for j in range(5):
        slots.append(_n(1020.0 + _SI * j))
    return slots


def _whole_window_reset():
    """整窗重置: 每对快照差分回落(计数器逐样本重置) -> 全部差分 None ->
    全组 0 线(连续链无 broke), totals 逐向全 None, tail_open 按尾点身份 = True"""
    slots = []
    dl_t, up_t = 2000, 1000
    for i in range(10):
        ts = 1000.0 + _SI * i
        dl_t -= 200
        up_t -= 100
        slots.append(_r(ts, 0, 0, dl_t, up_t))
    return slots


def _k1_passthrough():
    """k=1 直通窗: 12 样本(1000..1022), 两处等值对(1006/1008 与 1014/1016 totals 持平)
    -> delta 0 点; 折叠逐样本恒等(每样本恒一点, t = 样本 ts)"""
    dl_totals = [500, 680, 900, 1120, 1120, 1420, 1700, 1980, 1980, 2400, 2860, 3360]
    up_totals = [200 + 60 * i for i in range(12)]
    slots = []
    prev_dl = None
    for i in range(12):
        ts = 1000.0 + _SI * i
        dl_d = 0 if prev_dl is None or dl_totals[i] == prev_dl else dl_totals[i] - prev_dl
        dl_rate = dl_d // 2
        prev_dl = dl_totals[i]
        slots.append(_r(ts, dl_rate, 30, dl_totals[i], up_totals[i]))
    return slots


def _kgt1_sliding():
    """k>1 长窗跨窗滑动对账: 60 样本(1000..1118), 交替差分(偶 300 / 奇 900)让桶均值
    对成员集敏感; 两窗 [1000,4000) 与 [1030,4030)(窗沿平移 30s = 一次对账)"""
    slots = []
    dl_t, up_t = 100, 50
    for i in range(60):
        ts = 1000.0 + _SI * i
        dr = 150 if i % 2 == 0 else 450
        if i:
            dl_t += 300 if i % 2 == 0 else 900
            up_t += 100
        slots.append(_r(ts, dr, 50, dl_t, up_t))
    return slots


def build():
    """fixture 全量(确定性; 字段顺序即 JSON 键序, 重跑稳定)"""
    return {
        "schema":
            "traffic-seam-s1b-fixture/1",
        "version":
            _FIXTURE_VERSION,
        "generator":
            "tests/unit/fixtures/gen_traffic_seam_s1b.py",
        "si":
            _SI,
        "contract":
            (
                "槽 dict = {ts, dt_s, obs: [dl_rate, up_rate, dl_total, up_total] | None, is_zero}; "
                "折叠口径(前端 F1 / S1a notes 第 6 节): 桶宽 W = stride x si(meta.interval_s 同源积), "
                "桶键 = floor(ts / W)(Math.floor 同式), 桶值 = Sigma delta x 1000 / Sigma 覆盖毫秒, "
                "k=1 逐样本直通; stride 由 GET 装配给出(_pick_stride), 折叠侧消费 —— 生产流: "
                "前端先 GET 拿 meta.stride 再折叠事件; 对账断言: 折叠脊柱 == GET 真值点列去末点, "
                "折叠活尾 == GET 末真值点, tail_open 一致, 摊配改写只影响值不改形状"
            ),
        "scenarios":
            [
                {
                    "name":
                        "steady_continuous",
                    "note":
                        (
                            "稳态连续: 等节拍清洁链, 无缺口无重置; 期望语义 = 每样本差分真值点, "
                            "k>1 桶值 = 组内样本均值(Sigma delta / Sigma 覆盖), 脊柱跨请求逐位不动, "
                            "活尾 = 最高时间桶组点(tail_open True)"
                        ),
                    "slots":
                        _steady(),
                    "windows":
                        [
                            {
                                "t0": 1000.0,
                                "t1": 1060.0,
                                "note": "k=1 直通窗(预期 30 样本)"
                            },
                            {
                                "t0": 1000.0,
                                "t1": 4000.0,
                                "note": "k>1 长窗(预期 1500 样本 -> k=3, 桶宽 6s)"
                            },
                        ],
                },
                {
                    "name":
                        "gap_reconnect",
                    "note":
                        (
                            "缺口(断连后恢复): 4 槽 n 游程折叠一个显式空值点(t = floor(1020) = 1020, "
                            "GET 独有, 事件流如实静默); 恢复样本 1028 对跨 10s 含 8s 未观测段, 断连面 "
                            "marked 触发诚实缩放(delta x 覆盖 // 跨度, 值 = 跨度均值速率, 不冒充覆盖段 "
                            "高速率), totals 含跨缺口全量快照差分(字节真值)"
                        ),
                    "slots":
                        _gap_reconnect(),
                    "windows":
                        [
                            {
                                "t0": 1000.0,
                                "t1": 1060.0,
                                "note": "k=1 窗(恢复样本在窗内, 诚实缩放可直读)"
                            },
                            {
                                "t0": 1000.0,
                                "t1": 4000.0,
                                "note": "k>1 长窗(k=3)"
                            },
                        ],
                },
                {
                    "name":
                        "counter_reset",
                    "note":
                        (
                            "台阶(计数器重置): 重置样本 1016 dl 快照回落 -> 差分 None(绝不产负增量), "
                            "k=1 该向 0 线(D4) / k>1 不污染同桶他样本(仅失其差分与覆盖), totals 该向 "
                            "None; up 向不受影响继续真值; 重启后新链恢复"
                        ),
                    "slots":
                        _counter_reset(),
                    "windows":
                        [
                            {
                                "t0": 1000.0,
                                "t1": 1060.0,
                                "note": "k=1 窗(重置样本单点 0 线)"
                            },
                            {
                                "t0": 1000.0,
                                "t1": 4000.0,
                                "note": "k>1 长窗(k=3, 重置样本与前后样本同桶 169)"
                            },
                        ],
                },
                {
                    "name":
                        "seam_spread",
                    "note":
                        (
                            "摊配(对已派发点追溯改写): 30 槽 z 形冻结游程 + 重启缝(9s 真空标记 @1062, "
                            "marked)收口台阶 @1073 -> 摊配触发: dl step_w 523 / up 261 按累计覆盖份额"
                            "摊回各 z 槽所在组(摊回 dl 506 / up 252; 对已派发点的追溯改写, F2 修正帧"
                            "语义), 余额归收口样本(dl 17 / up 9); 改写幅度只影响值不改形状(电池断言: "
                            "t 列同 tail_open, 差异点集 == 改写目标点集); 真空标记出显式空值点(GET 独有)"
                        ),
                    "slots":
                        _seam_spread(),
                    "windows":
                        [
                            {
                                "t0": 1000.0,
                                "t1": 1100.0,
                                "note": "k=1 窗含收口(每 z 样本点被追溯改写)"
                            },
                            {
                                "t0": 1000.0,
                                "t1": 4000.0,
                                "note": "k>1 长窗含收口(k=3, 改写落脊柱桶值)"
                            },
                        ],
                },
                {
                    "name":
                        "trailing_nulls",
                    "note":
                        (
                            "尾随空值槽: 末真值样本 1018 之后 5 槽 n 游程 -> 显式空值点 t = 1020 居末 "
                            "(空值点 t 大于活尾组点 t) -> tail_open 两侧一致 False(列尾是空值点非活尾 "
                            "组点); 活尾组点仍 = GET 末真值点(t = 1018); 空值点 GET 独有(事件流静默)"
                        ),
                    "slots":
                        _trailing_nulls(),
                    "windows":
                        [
                            {
                                "t0": 1000.0,
                                "t1": 1060.0,
                                "note": "k=1 窗(tail_open 恒 False 两侧一致)"
                            },
                            {
                                "t0": 1000.0,
                                "t1": 4000.0,
                                "note": "k>1 长窗(k=3, 尾随空值点居末 -> tail_open False)"
                            },
                        ],
                },
                {
                    "name": "whole_window_reset",
                    "note":
                        (
                            "整窗重置: 每对差分回落 -> 全部差分 None -> 全组 0 线(连续链无 broke, 非 "
                            "断链 None), totals 逐向全 None; tail_open 按尾点身份 = True(k>1 活尾组点, "
                            "不看 totals) —— 26-11-27 评审反例 2 形态; 折叠参照同判(逐向无差分 -> 桶值 0)"
                        ),
                    "slots": _whole_window_reset(),
                    "windows": [{
                        "t0": 1000.0,
                        "t1": 5000.0,
                        "note": "k=4(桶宽 8s)整窗重置形态"
                    }, ],
                },
                {
                    "name": "k1_passthrough",
                    "note":
                        (
                            "k=1 直通窗: 预期 30 样本 -> k=1 逐样本直通, 每样本恒一点(抖动不合并); "
                            "折叠逐样本恒等(点数 == 窗内样本数, t == 样本 ts, 值 == round(delta x 1000 "
                            "/ 覆盖毫秒)); 两处等值对出 delta 0 点(t = 1008 / 1016); 链首无基线 0 线"
                        ),
                    "slots": _k1_passthrough(),
                    "windows": [{
                        "t0": 1000.0,
                        "t1": 1060.0,
                        "note": "k=1 直通窗"
                    }, ],
                },
                {
                    "name":
                        "kgt1_sliding",
                    "note":
                        (
                            "k>1 长窗跨窗滑动对账: 交替差分(偶 300 / 奇 900)让桶均值对成员集敏感; "
                            "两窗各自与折叠参照逐位等价; 脊柱跨窗逐位不动(共同脊柱桶 t/值相等), 仅窗首 "
                            "跨界桶(floor(1030/6) = 171: W1 成员 {1026,1028,1030} / W2 只收窗内 {1030}) "
                            "单点有界改写, 左缘桶随窗滑出即丢; 活尾桶(186, t = 1118)两窗同值"
                        ),
                    "slots":
                        _kgt1_sliding(),
                    "windows":
                        [
                            {
                                "t0": 1000.0,
                                "t1": 4000.0,
                                "note": "W1: k=3(桶宽 6s)"
                            },
                            {
                                "t0": 1030.0,
                                "t1": 4030.0,
                                "note": "W2: 窗沿平移 30s(一次对账)"
                            },
                        ],
                },
            ],
    }


def main():
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "traffic_seam_s1b_fixtures.json")
    data = build()
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    n_slots = sum(len(sc["slots"]) for sc in data["scenarios"])
    print(f"written {out}: {len(data['scenarios'])} scenarios, {n_slots} slots")


if __name__ == "__main__":
    main()
