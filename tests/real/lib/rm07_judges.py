"""RM07-12 可见拍四条真机判据的纯函数实现(无 I/O / 无 pytest / 无产品依赖)。

为什么抽出来: 三条旧判据测错了对象(§08-1 数状态行显示沿、§08-3 数 level>0 布尔沿、
§08-4 数 fxBeatAt 写戳), 取证报告 26-12-09-1707 已证实是口径问题而非画面症状。
本模块把修正后的判据写成"观测 dict 进、fails 列表出"的纯函数, 真机用例与单测共用同一份
判据实现 —— 单测注入合成坏数据能判红, 才证明判据可证伪、不是改成恒绿。

§08-2(一拍多变化 + 单调不减)是真通过的对照, 保持原样留在 test_rm07_visible_beat.py,
本模块不碰它。

判据口径(与报告 §04 一一对应):
  judge_visible_beat(§08-1): 新 store seq 到达后 <=1 拍内必须有 renderSeq 落地 —— 用
    seqLag 的 C/unconsumed/maxLagBeats 抓积压/丢拍; 无 beat 的 >=2B 窗内零落地(用 land
    时刻而非 visible 显示沿); 落地 seq 严格递增 + 一个 beat 窗内至多一次落地。
  judge_glow(§08-3): 数 grades 分级序列里完整"低位->高位(>=Lv.2)->低位"周期, 要求 >=2;
    静默拍 / 隐藏期 / 回场首拍的分级上升沿必须为 0(用分级上升而非 level>0 布尔沿)。
  judge_reentry(§08-4): 隐藏期 renderSeq 落地 0; 回场窗 C 类积压 0(seqLag 切片); 回场
    落地数不得多于新 seq 到达数(多才叫多拍追赶); 回场首拍 tail/xmax 对齐 <=1 采样间隔。
    基于 beatMirror 的 <=1 阈值是写戳数不是落地数, 已删除。
"""
from __future__ import annotations

# 判据常量单点: 真机用例与单测共用, 改一处即两处同步。
LAND_GRACE_MS = 500  # 拍后宽限: 前拍合法落地不计入"无 beat 窗"
QUIET_BEAT_FACTOR = 2  # 窗长 >=2 倍中位拍间隔才算"无 beat 窗"
HIGH_GRADE = 2  # 辉光高位阈值: Lv.2/Lv.3 算高位
MIN_GRADE_CYCLES = 2  # 至少两个完整进/出周期
ALIGN_TOL = 5  # tail/xmax 对齐容差, 与旧判据一致(约 1 个采样间隔 4s)


def median_gap(beats: list) -> int:
    """服务端 beat 中位间隔; 不足两拍返回 0(调用方据此跳过窗类判据)。"""
    gaps = [z - a for a, z in zip(beats, beats[1:])]
    return sorted(gaps)[len(gaps) // 2] if gaps else 0


def seq_lag(trace: list[dict]) -> dict:
    """每个 beat 处 storeSeq vs renderSeq -> A/B/C 三类 + 最大滞后拍数。

    A = 同 seq(storeSeq<=renderSeq): 无待落地新 seq, 合法静默, 零渲染本就正常。
    B = 新 seq 但下一拍内被消费(storeSeq>renderSeq, 且 r[k+1]>=s[k]): 滞后 <=1 拍, 可接受。
    C = 新 seq 且持续多拍未被消费(r[k+1]<s[k], 或本轮结束仍未追上): 真实积压/丢拍嫌疑。
    maxLagBeats 只在 C 类里算; unconsumed = 到窗口结束 renderSeq 仍未追上 s[k] 的拍数。
    """
    base = {
        "beats": len(trace),
        "available": False,
        "A": 0,
        "B": 0,
        "C": 0,
        "maxLagBeats": 0,
        "unconsumed": 0,
        "pendingSample": []
    }
    if not trace:
        return base
    pairs = [(x.get("storeSeq"), x.get("renderSeq")) for x in trace]
    if any(s is None or r is None for s, r in pairs):
        return {**base, "blocked": "storeSeq/renderSeq 读面缺失"}
    a = b = c = 0
    lags: list[int | None] = []
    pending = []
    for k, (s, r) in enumerate(pairs):
        if s <= r:
            a += 1
            continue
        lag = None
        for j in range(k + 1, len(pairs)):
            if pairs[j][1] >= s:
                lag = j - k
                break
        if lag is not None and lag <= 1:
            b += 1
            cls = "B"
        else:
            c += 1
            cls = "C"
            lags.append(lag)
        if len(pending) < 8:
            pending.append({"i": k, "storeSeq": s, "renderSeq": r, "lagBeats": lag, "class": cls})
    return {
        **base, "available": True,
        "A": a,
        "B": b,
        "C": c,
        "maxLagBeats": max((v for v in lags if v is not None), default=0),
        "unconsumed": sum(1 for v in lags if v is None),
        "pendingSample": pending
    }


def grade_levels(grades: list[dict]) -> list[int]:
    """分级序列: 每帧取 up/dl 的较高者作为当前辉光级。"""
    return [max(int(g.get("up") or 0), int(g.get("dl") or 0)) for g in grades]


def grade_cycles(levels: list[int]) -> int:
    """完整"低位(<Lv.2)->高位(>=Lv.2)->低位"周期数。

    0->1->3->0 算 1 个; 0->1->3->0->1->3->0 算 2 个; 恒 Lv.1 或只升不降算 0。
    """
    cycles = 0
    armed = False
    for lv in levels:
        if lv >= HIGH_GRADE:
            armed = True
        elif armed:
            cycles += 1
            armed = False
    return cycles


def grade_rises(grades: list[dict], lo: int, hi: int) -> int:
    """窗 [lo, hi) 内分级上升沿次数(窗前最后一级作基线, 防漏掉窗首上升)。"""
    baseline = 0
    for g in grades:
        if g["at"] < lo:
            baseline = max(int(g.get("up") or 0), int(g.get("dl") or 0))
    prev = baseline
    rises = 0
    for g in grades:
        if lo <= g["at"] < hi:
            lv = max(int(g.get("up") or 0), int(g.get("dl") or 0))
            if lv > prev:
                rises += 1
            prev = lv
    return rises


def judge_visible_beat(o: dict) -> list[str]:
    """§08-1 判据: renderSeq 落地 vs store seq 对账(修正口径)。

    o = {"seqLag": seq_lag(...) 结果, "beats": [时间戳], "land": [{"at","seq"}]}
    """
    fails: list[str] = []
    lag = o.get("seqLag") or {}
    beats = o.get("beats") or []
    land = o.get("land") or []

    if not lag.get("available"):
        fails.append("§08-1 seqLag 观测不可用(拿不到 storeSeq/renderSeq 读面)")
    else:
        c = lag.get("C", 0)
        unconsumed = lag.get("unconsumed", 0)
        max_lag = lag.get("maxLagBeats", 0)
        if c or unconsumed or max_lag > 1:
            fails.append(f"§08-1 新 seq 积压/丢拍: C={c}, 未消费={unconsumed}, "
                         f"最大滞后={max_lag}拍 (要求 0/0/<=1)")

    b = median_gap(beats)
    if b > 0:
        quiet_wins = quiet_hits = 0
        for g0, g1 in zip(beats, beats[1:]):
            if g1 - g0 >= QUIET_BEAT_FACTOR * b:
                quiet_wins += 1
                quiet_hits += sum(1 for x in land if g0 + LAND_GRACE_MS < x["at"] < g1)
        if quiet_hits:
            fails.append(f"§08-1 无 beat 的 >=2B 窗落地: {quiet_hits} 次 / {quiet_wins} 窗")

    seqs = [x["seq"] for x in land]
    back = sum(1 for a, z in zip(seqs, seqs[1:]) if z < a)
    if back:
        fails.append(f"§08-1 落地序列非单调: {back} 处回退")

    multi = 0
    for g0, g1 in zip(beats, beats[1:]):
        n = sum(1 for x in land if g0 <= x["at"] < g1)
        if n > 1:
            multi += 1
    if multi:
        fails.append(f"§08-1 一拍多落地: {multi} 个拍窗落地 >1 次")
    return fails


def judge_glow(o: dict) -> list[str]:
    """§08-3 判据: 分级进出周期 + 静默/隐藏/回场首拍零分级上升(修正口径)。

    o = {"grades": [{"at","up","dl"}], "silentWindows": [(lo,hi)],
         "hiddenWindow": (lo,hi) or None, "reentryWindow": (lo,hi) or None}
    """
    fails: list[str] = []
    grades = o.get("grades") or []
    levels = grade_levels(grades)
    cycles = grade_cycles(levels)
    gmax = max(levels, default=0)
    if cycles < MIN_GRADE_CYCLES:
        fails.append(f"§08-3 辉光进/出周期不足: {cycles} < {MIN_GRADE_CYCLES} "
                     f"(最高级 Lv.{gmax}, 需低位->Lv.>=2->低位)")

    for label, key in (("静默拍", "silentWindows"), ("隐藏期", "hiddenWindow"), ("回场首拍", "reentryWindow")):
        win = o.get(key)
        if not win:
            continue
        wins = list(win) if isinstance(win, list) else [win]
        total = sum(grade_rises(grades, lo, hi) for lo, hi in wins)
        if total:
            fails.append(f"§08-3 {label}分级上升: {total} 次 / {len(wins)} 窗")
    return fails


def judge_reentry(o: dict) -> list[str]:
    """§08-4 判据: 隐藏落地 0 + 回场 C 积压 0 + 不追赶 + 首拍对齐(修正口径)。

    o = {"hidden": {"observed","before","hiddenEnd","idx"}, "frames": [...],
         "land": [{"at"}], "seqTrace": [{"at","storeSeq","renderSeq"}],
         "reentryStart": t0}
    """
    fails: list[str] = []
    h = o.get("hidden") or {}
    frames = o.get("frames") or []
    land = o.get("land") or []
    trace = o.get("seqTrace") or []
    t0 = o.get("reentryStart")

    if not h.get("observed"):
        fails.append("§08-4 前置: hidden 未生效")

    hidden_land = (h.get("hiddenEnd", {}).get("land") or 0) - (h.get("before", {}).get("land") or 0)
    hidden_mirror = (h.get("hiddenEnd", {}).get("mirror") or 0) - (h.get("before", {}).get("mirror") or 0)
    if hidden_land:
        fails.append(f"§08-4 隐藏期有落地: land+{hidden_land}")
    if hidden_mirror:
        fails.append(f"§08-4 隐藏期有提交: mirror+{hidden_mirror}")

    if t0 is None:
        fails.append("§08-4 前置: 回场帧位缺失")
        return fails

    re_land = sum(1 for x in land if x["at"] >= t0)
    lag = seq_lag([x for x in trace if x["at"] >= t0])
    if lag["C"] or lag["unconsumed"]:
        fails.append(f"§08-4 回场 C 类积压: C={lag['C']}, 未消费={lag['unconsumed']}")

    prev = None
    for x in trace:
        if x["at"] < t0:
            prev = x["storeSeq"]
    new_seq = 0
    for x in trace:
        if x["at"] >= t0:
            s = x["storeSeq"]
            if prev is not None and s > prev:
                new_seq += 1
            prev = s
    if re_land > new_seq:
        fails.append(f"§08-4 回场多拍追赶: 落地 {re_land} > 新 seq 到达 {new_seq}")

    idx = h.get("idx")
    first = None
    if idx is not None and idx < len(frames):
        first = next((f for f in frames[idx:] if f.get("xmax") is not None and f.get("tail") is not None), None)
    if first is None or abs(first["xmax"] - first["tail"]) > ALIGN_TOL:
        fails.append(f"§08-4 回场首拍未一次对齐: {first}")
    return fails
