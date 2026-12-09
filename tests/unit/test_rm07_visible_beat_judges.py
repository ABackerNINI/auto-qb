"""RM07-12 三条修正判据的可证伪单测(合成观测 -> 纯函数 fails)。

## 测试计划(每个测试函数一条)
- test_visible_beat_c_backlog_is_green_to_red: §08-1 正常 A/B 数据判绿; 注入 C 类积压(新 seq 多拍未消费)判红。
- test_visible_beat_quiet_window_landing_is_green_to_red: §08-1 无 beat 窗零落地判绿; 注入窗内落地判红。
- test_visible_beat_nonmonotonic_landing_is_green_to_red: §08-1 落地 seq 严格递增判绿; 注入回退判红。
- test_visible_beat_multi_landing_in_beat_is_green_to_red: §08-1 正常观测一拍一落地判绿; 同一 beat 窗注入两次 renderSeq 落地判红(补「一拍多落地」分支反向红验)。
- test_glow_no_high_grade_cycle_is_green_to_red: §08-3 两个 0->1->3->0 周期判绿; level 恒 1 / 无进出周期判红。
- test_glow_silent_window_rise_is_green_to_red: §08-3 静默拍零分级上升判绿; 注入静默拍分级上升判红。
- test_glow_hidden_and_reentry_rise_is_green_to_red: §08-3 隐藏期/回场首拍零上升判绿; 注入上升判红。
- test_reentry_hidden_landing_and_mirror_is_green_to_red: §08-4 隐藏期落地/提交 0 判绿; 注入 >0 判红。
- test_reentry_c_backlog_is_green_to_red: §08-4 回场窗 C 类积压 0 判绿; 注入积压判红。
- test_reentry_first_beat_misaligned_is_green_to_red: §08-4 首拍 tail/xmax 对齐判绿; 注入未对齐判红。
- test_reentry_landing_chasing_new_seq_is_green_to_red: §08-4 落地数=新 seq 数判绿; 落地数 > 新 seq 数判红。
- test_all_three_judges_green_on_realistic_observation: 三条判据吃同一份正常观测全部判绿(无隐藏假红)。

执行: commands run test.fix -- tests/unit/test_rm07_visible_beat_judges.py
判据实现单点: tests/real/lib/rm07_judges.py(真机用例与单测共用, 不存在两套口径)。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "real"))

from lib.rm07_judges import (  # noqa: E402
    grade_cycles, judge_glow, judge_reentry, judge_visible_beat, seq_lag,
)


def _good_visible_beat() -> dict:
    beats = [1000 + i * 900 for i in range(10)]
    land = [{"at": b, "seq": i + 1} for i, b in enumerate(beats)]
    trace = [{"storeSeq": i + 1, "renderSeq": i + 1} for i in range(7)]
    trace += [
        {
            "storeSeq": 8,
            "renderSeq": 7
        },  # B: 新 seq 下一拍消费
        {
            "storeSeq": 8,
            "renderSeq": 8
        },
        {
            "storeSeq": 9,
            "renderSeq": 9
        },
    ]
    return {"seqLag": seq_lag(trace), "beats": beats, "land": land}


def _good_glow() -> dict:
    grades = [
        {
            "at": 1000,
            "up": 0,
            "dl": 0
        },
        {
            "at": 2000,
            "up": 1,
            "dl": 1
        },
        {
            "at": 3000,
            "up": 3,
            "dl": 3
        },
        {
            "at": 4000,
            "up": 0,
            "dl": 0
        },
        {
            "at": 5000,
            "up": 1,
            "dl": 1
        },
        {
            "at": 6000,
            "up": 3,
            "dl": 3
        },
        {
            "at": 7000,
            "up": 0,
            "dl": 0
        },
    ]
    return {"grades": grades, "silentWindows": [], "hiddenWindow": None, "reentryWindow": None}


def _good_reentry() -> dict:
    frames = [{"t": 1000 + i * 100, "xmax": 5000, "tail": 5000} for i in range(30)]
    trace = [{"at": 2900, "storeSeq": 5, "renderSeq": 5}]
    trace += [
        {
            "at": 3100,
            "storeSeq": 6,
            "renderSeq": 6
        },
        {
            "at": 3200,
            "storeSeq": 7,
            "renderSeq": 7
        },
    ]
    return {
        "hidden":
            {
                "observed": True,
                "before": {
                    "frames": 10,
                    "land": 5,
                    "mirror": 5
                },
                "hiddenEnd": {
                    "frames": 20,
                    "land": 5,
                    "mirror": 5
                },
                "idx": 20,
            },
        "frames": frames,
        "land": [{
            "at": 3100,
            "seq": 6
        }, {
            "at": 3200,
            "seq": 7
        }],
        "seqTrace": trace,
        "reentryStart": frames[20]["t"],  # 3000
    }


def test_visible_beat_c_backlog_is_green_to_red():
    good = _good_visible_beat()
    assert judge_visible_beat(good) == [], "正常 A/B 观测必须判绿"
    bad = {
        **good,
        "seqLag":
            seq_lag(
                [
                    {
                        "storeSeq": 1,
                        "renderSeq": 1
                    },
                    {
                        "storeSeq": 2,
                        "renderSeq": 1
                    },
                    {
                        "storeSeq": 3,
                        "renderSeq": 1
                    },  # 新 seq 连续多拍未消费 -> C
                ]
            )
    }
    fails = judge_visible_beat(bad)
    assert fails and any("积压/丢拍" in f for f in fails), f"C 类积压必须判红, 实得 {fails}"


def test_visible_beat_quiet_window_landing_is_green_to_red():
    good = _good_visible_beat()
    assert judge_visible_beat(good) == []
    beats = [1000, 1900, 4000, 4900, 5800]  # 1900->4000 的 2100ms >= 2B(1800ms)
    land = [
        {
            "at": 1000,
            "seq": 1
        },
        {
            "at": 1900,
            "seq": 2
        },
        {
            "at": 3000,
            "seq": 3
        },  # 无 beat 窗内落地 -> 跳变
        {
            "at": 4000,
            "seq": 4
        },
        {
            "at": 4900,
            "seq": 5
        },
        {
            "at": 5800,
            "seq": 6
        },
    ]
    bad = {**good, "beats": beats, "land": land}
    fails = judge_visible_beat(bad)
    assert fails and any("无 beat" in f for f in fails), f"无 beat 窗落地必须判红, 实得 {fails}"


def test_visible_beat_nonmonotonic_landing_is_green_to_red():
    good = _good_visible_beat()
    assert judge_visible_beat(good) == []
    land = list(good["land"])
    land[4] = {"at": land[4]["at"], "seq": 2}  # seq 回退: 5 -> 2
    fails = judge_visible_beat({**good, "land": land})
    assert fails and any("非单调" in f for f in fails), f"落地 seq 回退必须判红, 实得 {fails}"


def test_visible_beat_multi_landing_in_beat_is_green_to_red():
    good = _good_visible_beat()
    assert judge_visible_beat(good) == [], "正常观测一拍一落地必须判绿"
    # 同一 beat 窗 [4600, 5500) 内塞两次 renderSeq 落地, 后续 seq 顺延保持严格递增
    land = list(good["land"])
    land.insert(5, {"at": land[4]["at"] + 200, "seq": 6})
    for i in range(6, len(land)):
        land[i] = {"at": land[i]["at"], "seq": land[i]["seq"] + 1}
    fails = judge_visible_beat({**good, "land": land})
    assert fails and any("一拍多落地" in f for f in fails), f"一拍多落地必须判红, 实得 {fails}"


def test_glow_no_high_grade_cycle_is_green_to_red():
    good = _good_glow()
    assert grade_cycles([g["up"] for g in good["grades"]]) == 2
    assert judge_glow(good) == []
    flat = [{"at": 1000 + i * 1000, "up": 1, "dl": 1} for i in range(6)]  # 恒 Lv.1
    fails = judge_glow({**good, "grades": flat})
    assert fails and any("周期不足" in f for f in fails), f"level 恒 1 必须判红, 实得 {fails}"
    no_cycle = [
        {
            "at": 1000,
            "up": 0,
            "dl": 0
        },
        {
            "at": 2000,
            "up": 1,
            "dl": 1
        },
        {
            "at": 3000,
            "up": 1,
            "dl": 1
        },  # 只升不降到高位, 无完整进出
    ]
    assert judge_glow({**good, "grades": no_cycle}), "无进出周期必须判红"


def test_glow_silent_window_rise_is_green_to_red():
    good = _good_glow()
    assert judge_glow(good) == []
    grades = list(good["grades"])
    grades.insert(3, {"at": 4250, "up": 3, "dl": 3})  # 静默窗 (4100,4400) 内 Lv.0 -> Lv.3
    bad = {**good, "grades": grades, "silentWindows": [(4100, 4400)]}
    fails = judge_glow(bad)
    assert fails and any("静默拍分级上升" in f for f in fails), f"静默拍分级上升必须判红, 实得 {fails}"


def test_glow_hidden_and_reentry_rise_is_green_to_red():
    good = _good_glow()
    assert judge_glow(good) == []
    grades = list(good["grades"]) + [
        {
            "at": 8500,
            "up": 1,
            "dl": 1
        },  # 隐藏窗 (8000,9000) 内 0 -> 1
        {
            "at": 10500,
            "up": 3,
            "dl": 3
        },  # 回场窗 (10000,11000) 内 1 -> 3
    ]
    bad = {**good, "grades": grades, "hiddenWindow": (8000, 9000), "reentryWindow": (10000, 11000)}
    fails = judge_glow(bad)
    assert any("隐藏期分级上升" in f for f in fails), f"隐藏期分级上升必须判红, 实得 {fails}"
    assert any("回场首拍分级上升" in f for f in fails), f"回场首拍分级上升必须判红, 实得 {fails}"


def test_reentry_hidden_landing_and_mirror_is_green_to_red():
    good = _good_reentry()
    assert judge_reentry(good) == []
    hidden = dict(good["hidden"])
    hidden["hiddenEnd"] = {**hidden["hiddenEnd"], "land": 6, "mirror": 6}
    fails = judge_reentry({**good, "hidden": hidden})
    assert any("隐藏期有落地" in f for f in fails), f"隐藏期落地 >0 必须判红, 实得 {fails}"
    assert any("隐藏期有提交" in f for f in fails), f"隐藏期提交 >0 必须判红, 实得 {fails}"


def test_reentry_c_backlog_is_green_to_red():
    good = _good_reentry()
    assert judge_reentry(good) == []
    trace = [
        {
            "at": 2900,
            "storeSeq": 5,
            "renderSeq": 5
        },
        {
            "at": 3100,
            "storeSeq": 6,
            "renderSeq": 5
        },  # C: 多拍未消费
        {
            "at": 3200,
            "storeSeq": 7,
            "renderSeq": 5
        },
    ]
    fails = judge_reentry({**good, "seqTrace": trace})
    assert fails and any("回场 C 类积压" in f for f in fails), f"回场 C 类积压必须判红, 实得 {fails}"


def test_reentry_first_beat_misaligned_is_green_to_red():
    good = _good_reentry()
    assert judge_reentry(good) == []
    frames = list(good["frames"])
    frames[20] = {"t": 3000, "xmax": 5000, "tail": 1000}  # 首拍差 4000 > 容差 5
    fails = judge_reentry({**good, "frames": frames})
    assert fails and any("首拍未一次对齐" in f for f in fails), f"首拍未对齐必须判红, 实得 {fails}"


def test_reentry_landing_chasing_new_seq_is_green_to_red():
    good = _good_reentry()
    assert judge_reentry(good) == []
    # 回场落地 5 次, 但新 seq 只到 2 个 -> 多拍追赶
    land = [{"at": 3000 + i * 100, "seq": 6 + i} for i in range(5)]
    fails = judge_reentry({**good, "land": land})
    assert fails and any("多拍追赶" in f for f in fails), f"落地数 > 新 seq 数必须判红, 实得 {fails}"


def test_all_three_judges_green_on_realistic_observation():
    """三条判据吃同一份正常观测应全绿 —— 否则说明判据本身假红。"""
    v, g, r = _good_visible_beat(), _good_glow(), _good_reentry()
    assert judge_visible_beat(v) == []
    assert judge_glow(g) == []
    assert judge_reentry(r) == []
