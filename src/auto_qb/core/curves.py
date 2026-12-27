"""Traffic Monitor 流量数据处理与全局限速曲线计算(纯逻辑, 无项目内依赖, 便于单测)

数据源格式(history_traffic.dat):
    lines: "30"                      # 首行为行数说明, 跳过
    2026/09/04 64033621/104743685    # 每行: 日期 上传KB/下载KB(单位 KB, ×1024 转字节)
    2026/09/03 23295975/37857445
    ...
行序任意(样例为日期倒序); 每行是"某日已累计上传/下载量"(当天行随流量增长, 跨天重置)。

累计口径(period, 由 normalize_period 归一化):
    day    当天累计: 取日期 == today 的行(今天行缺失视为 0 -> 自动回落放宽)
    month  当月累计: 同年月所有行求和(缺某日不影响)
    Nd     最近 N 个自然日滚动累计: [today-N+1, today] 窗口内的行求和(窗口内缺失日期视为 0)

档位语义(全程分档覆盖, 方案B): 阈值升序 (t1,v1)..(tn,vn), 累计量 X:
    X < t1              -> v1   (首档覆盖低端区间, "低于指定值也按首档限速")
    t_{j-1} <= X < t_j  -> v_j  (尚未达到本档阈值前, 一直用本档速度限制)
    X >= tn             -> vn   (末档延续, 不再降速)
等价实现: 返回第一个 threshold > X 的档位速度; 不存在(超过末档)则返回末档速度。
档位速度 0 = 该档不限速(仅用于某档显式放开)。
"""
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

# dat 数值单位: KB, 按 1024 字节换算(与用户确认)
KB = 1024

# 历史行记录: (日期, 上传字节, 下载字节)
HistoryRow = Tuple[date, int, int]

# gtm-c++ 日序列(history_traffic.tsv, plan 26-12-20-2238 §03 D10/D11)
TSV_SCHEMA = 1
TSV_HEADER = "date\ttotal_up\ttotal_down\twan_up\twan_down\tlan_up\tlan_down\tgap_count\tgap_seconds\tflags"
SERIES_FAMILIES = ("total", "wan", "lan")
CALIBERS = ("wan", "total")


@dataclass(frozen=True)
class DayRow:
    """gtm-c++ 日行: 三个量各上下行 + 缺口与标记; None 表示 '-'(不可用)

    导入的历史日(`imported`)公网按总量计, 内网列为 None(对内网族不可用)。
    """
    date: date
    total_up: Optional[int] = None
    total_down: Optional[int] = None
    wan_up: Optional[int] = None
    wan_down: Optional[int] = None
    lan_up: Optional[int] = None
    lan_down: Optional[int] = None
    gap_count: int = 0
    gap_seconds: float = 0.0
    imported: bool = False
    wan_unavailable: bool = False

    def value(self, family: str, direction: str) -> Optional[int]:
        """按族(total/wan/lan)与方向(up/down)取该日字节数; 不可用 -> None"""
        if family not in SERIES_FAMILIES or direction not in ("up", "down"):
            raise ValueError(f"未知序列族或方向: {family}/{direction}")
        return getattr(self, f"{family}_{direction}")


@dataclass(frozen=True)
class SeriesAggregate:
    """按口径聚合结果: available=False 表示该窗口整窗不可用(指名变量报错跳过)

    fallback=True 表示跟随口径(wan)因窗口内有缺该序列而退回总量并提示。
    """
    up: Optional[int]
    down: Optional[int]
    available: bool = True
    fallback: bool = False
    family: str = "total"


def _window_dates(period: str, today: date) -> List[date]:
    """聚合窗口内全部自然日(按 period 归一化)"""
    if period == "day":
        return [today]
    if period == "month":
        # 严格窗口口径: 只到 today 当日, 不含当月未来自然日(评审 E r2 F17)
        return [date(today.year, today.month, d) for d in range(1, today.day + 1)]
    n = int(period[:-1])
    start = today - timedelta(days=n - 1)
    return [start + timedelta(days=i) for i in range(n)]


def normalize_period(value: Any) -> str:
    """period 配置归一化: day/1D/D -> "day"; month -> "month"; ND(N>=1) -> "ND"。非法抛 ValueError"""
    s = str(value).strip().upper()
    if s in ("DAY", "D", "1D"):
        return "day"
    if s == "MONTH":
        return "month"
    m = re.fullmatch(r"(\d+)D", s)
    if m and int(m.group(1)) >= 1:
        return f"{int(m.group(1))}D"
    raise ValueError(f"无效 period(支持: day/1D, month, ND 如 7D): {value}")


def period_sort_key(value: Any) -> Tuple[int, ...]:
    r"""period 排序键(计划 26-11-18-0801 D5): day=(0,) < {N}D=(1,N) 按 N 数值 < month=(2,) 恒最后

    - 输入先经 normalize_period 归一化(别名 DAY/1D/D 等归一后判同键); 非法 period 抛
      ValueError, 由调用方捕获决定放弃该次排序。
    - ND 的 N 按数值比较(2D < 10D), 非字典序; month 恒最后且不按当月实际天数参与比较
      (28-31 天波动会导致重排翻转, 破坏幂等)。
    - 已接受边界(详注在 JS 复刻版注释): 全角数字 Python \d + int() 可解析('７D' -> (1,7)
      合法)而 JS \d 仅 ASCII -> JS 返回 null 走 D11 放弃, JS 更保守只少排不错排; N 超 2^53
      的 float64 精度仅 JS 面存在, 超界 N 的草稿序可与后端规范序分叉, 保存一次被后端归一自愈。
    - 前端 JS 复刻版: webui/static/shared/config_editor_curve.js 的 _cfgCurvePeriodSortKey
      (注释互指, 计划 26-11-18-0801 S4 已落地)。
    """
    p = normalize_period(value)
    if p == "day":
        return (0, )
    if p == "month":
        return (2, )
    return (1, int(p[:-1]))


# TODO: Traffic Monitor的history_traffic.dat目前是每天一行倒序排列, 可以只读取 N 行, 比如31+5行
# TODO: 或者第一次读取N行, 剩下的只读取2行(除首行), 更新今天和昨天的数值就可以了
def parse_history_dat(text: str, scale: int = KB) -> Tuple[List[HistoryRow], int]:
    """解析 history_traffic.dat 文本 -> (行记录列表按日期升序, 坏行数)

    - 首行(lines: "N")与空行忽略
    - 坏行(格式不匹配/非法日期)跳过并计数
    - 重复日期取最后一行
    - 数值单位 KB, × scale 转字节
    """
    rows_by_date: dict = {}
    bad = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.lower().startswith("lines:"):
            continue
        m = re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d+)/(\d+)", line)
        if not m:
            bad += 1
            continue
        y, mo, d, up, down = m.groups()
        try:
            day = date(int(y), int(mo), int(d))
        except ValueError:  # 非法日期, 如 2026/13/40
            bad += 1
            continue
        rows_by_date[day] = (int(up) * scale, int(down) * scale)
    return [(d, up, down) for d, (up, down) in sorted(rows_by_date.items())], bad


def aggregate(rows: List[HistoryRow], period: str, today: date | None = None) -> Tuple[int, int]:
    """按 period 聚合历史行 -> (上传字节, 下载字节)

    today 可注入(测试); 窗口内缺失日期视为 0(不贡献流量)。
    """
    today = date.today() if today is None else today
    if period == "day":
        selected = [r for r in rows if r[0] == today]
    elif period == "month":
        selected = [r for r in rows if (r[0].year, r[0].month) == (today.year, today.month)]
    else:  # Nd: 最近 N 个自然日
        n = int(period[:-1])
        start = today - timedelta(days=n - 1)
        selected = [r for r in rows if start <= r[0] <= today]
    up = sum(r[1] for r in selected)
    down = sum(r[2] for r in selected)
    return up, down


def parse_history_tsv(text: str) -> Tuple[List[DayRow], int, Dict[str, Any]]:
    """解析 gtm-c++ 的 history_traffic.tsv -> (按日升序的 DayRow 列表, 坏行数, 元信息)

    契约(与 C++ src/common/day_series.cpp 同源): 首行 `# schema=1`, 第二行固定列头 TSV,
    之后新日在前; `-` 表示不可用; 标记逗号分隔(imported/wan_unavailable)。高 schema 或列头
    不匹配记入 meta['error'] 且不返回任何行(拒绝覆写/误读未知格式)。
    """
    meta: Dict[str, Any] = {"schema": 0, "error": "", "schema_too_new": False}
    lines = text.splitlines()
    if not lines:
        return [], 0, meta
    m = re.fullmatch(r"#\s*schema=(\d+)", lines[0].strip())
    if not m:
        meta["error"] = "首行不是模式版本: " + lines[0]
        return [], 0, meta
    schema = int(m.group(1))
    meta["schema"] = schema
    if schema > TSV_SCHEMA:
        meta["schema_too_new"] = True
        meta["error"] = f"日序列模式版本高于本工具支持版本 ({schema} > {TSV_SCHEMA})"
        return [], 0, meta
    if len(lines) < 2 or lines[1].rstrip("\r") != TSV_HEADER:
        meta["error"] = "缺少固定列头或列头不匹配"
        return [], 0, meta
    rows_by_date: Dict[date, DayRow] = {}
    bad = 0
    for raw in lines[2:]:
        line = raw.rstrip("\r")
        if not line.strip():
            continue
        cells = line.split("\t")
        if len(cells) != 10:
            bad += 1
            continue
        try:
            day = date.fromisoformat(cells[0].strip())
        except ValueError:
            bad += 1
            continue

        def _cell(s: str) -> Optional[int]:
            s = s.strip()
            if s == "-":
                return None
            if not re.fullmatch(r"\d+", s):
                raise ValueError("非法字节数")
            return int(s)

        try:
            vals = [_cell(cells[i]) for i in range(1, 7)]
            gap_count = int(cells[7].strip())
            gap_seconds = float(cells[8].strip())
        except ValueError:
            bad += 1
            continue
        flags = set(f.strip() for f in cells[9].split(",") if f.strip())
        rows_by_date[day] = DayRow(
            date=day,
            total_up=vals[0],
            total_down=vals[1],
            wan_up=vals[2],
            wan_down=vals[3],
            lan_up=vals[4],
            lan_down=vals[5],
            gap_count=gap_count,
            gap_seconds=gap_seconds,
            imported="imported" in flags,
            wan_unavailable="wan_unavailable" in flags,
        )
    return [rows_by_date[d] for d in sorted(rows_by_date)], bad, meta


def aggregate_series(
    rows: Sequence[DayRow],
    period: str,
    family: str = "wan",
    today: date | None = None,
    caliber: str = "wan",
    follow_caliber: bool = True,
) -> SeriesAggregate:
    """按口径聚合 gtm-c++ 日行(plan 26-12-20-2238 §03 D11/D12)

    窗口内只要有一天缺该序列(None 或整日行缺席), 整个窗口按不可用处理:
    - 跟随口径(`family == caliber`, 如 caliber=wan 时取 wan): 退回总量并标 `fallback=True`;
    - 指名三族(total/wan/lan 显式指定): 返回 `available=False`, 由调用方报错跳过该规则。
    """
    today = date.today() if today is None else today
    period = normalize_period(period)
    by_day = {r.date: r for r in rows}
    dates = _window_dates(period, today)
    up_sum: Optional[int] = 0
    down_sum: Optional[int] = 0
    strict = family != "total"  # total 沿用「窗口内缺某日计 0」旧语义; 拆分序列任一天缺失整窗不可用
    for d in dates:
        row = by_day.get(d)
        u = row.value(family, "up") if row is not None else None
        v = row.value(family, "down") if row is not None else None
        if u is None or v is None:
            if strict:
                up_sum = down_sum = None
                break
            u, v = u or 0, v or 0
        assert up_sum is not None and down_sum is not None
        up_sum += u
        down_sum += v
    if up_sum is not None and down_sum is not None:
        return SeriesAggregate(up=up_sum, down=down_sum, available=True, fallback=False, family=family)
    # 跟随口径退回总量并提示; 指名族不可用
    if follow_caliber and family == caliber and family != "total":
        total = aggregate_series(rows, period, "total", today, caliber="total")
        if total.available:
            return SeriesAggregate(up=total.up, down=total.down, available=True, fallback=True, family="total")
    return SeriesAggregate(up=None, down=None, available=False, fallback=False, family=family)


def legacy_rows_to_day_rows(rows: Sequence[HistoryRow]) -> List[DayRow]:
    """Traffic Monitor 两列 dat 行 -> DayRow(仅总量, wan/lan 不可用)"""
    return [DayRow(date=d, total_up=up, total_down=down) for d, up, down in rows]


def curve_speed(x_bytes: int, points: Sequence[Any]) -> int:
    """全程分档覆盖(方案B): 累计量 x_bytes -> 档位限速(字节/秒, 0 = 不限速)

    points: 按阈值升序的档位序列, 每个元素需有 threshold_bytes / speed_bytes_per_s
    (鸭子类型, 接受 config.CurvePoint, 避免模块间依赖)。
    """
    for p in points:
        if x_bytes < p.threshold_bytes:
            return p.speed_bytes_per_s
    return points[-1].speed_bytes_per_s


def merge_direction(speeds: List[int]) -> Optional[int]:
    """同方向多条 period 曲线的档速(字节/秒)合并 -> 该方向最终限速

    - 取最小非零值 = 最严约束(各口径曲线都要满足)
    - 全为 0(所有曲线该方向均不限速) -> 0
    - 空列表(该方向无任何曲线) -> None(该方向不管理)
    """
    if not speeds:
        return None
    nonzero = [s for s in speeds if s > 0]
    return min(nonzero) if nonzero else 0


# ---------- 速度单位换算单点(issue 26-10-11-0207 R06/R07) ----------
# qB 速度限制的整数单位是 KiB/s, API 层是 bytes/s, 0 = 不限速(与 config UNLIMITED_SPEED
# 的 "0KiB/s" 三态口径对齐)。取整方向按用途显式选两个函数, 不共用一个换算:
#   曲线**目标**限速 -> 半值向上(bytes_to_kib, 略严);
#   **读回**qB 现值 -> 整除向下(bytes_to_kib_floor, 展示/比较不放大)。


def kib_to_bytes(v_kib: int) -> int:
    """KiB/s -> bytes/s; <=0 归 0(0 = 不限速, qB 5.0 transfer 端点口径)"""
    return 0 if v_kib <= 0 else int(v_kib) * 1024


def bytes_to_kib(v_bps: int) -> int:
    """字节/秒 -> KiB/s(半值向上取整 = 略严; 0/负数归 0)—— 曲线目标限速用"""
    if v_bps <= 0:
        return 0
    return int(v_bps / 1024 + 0.5)


def bytes_to_kib_floor(v_bps: Optional[int]) -> int:
    """字节/秒 -> KiB/s(整除向下; 0/负数归 0)—— 读回 qB 现值用(展示/比较, 不放大)"""
    b = int(v_bps or 0)
    return b // 1024 if b > 0 else 0
