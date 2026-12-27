"""取数读取与失败判定的**单点**(计划 26-10-18-0813 A2/A4).

为什么在这里而不是某个模块里: 快照的所有权移交 `traffic_snapshot` 之后, **两个**模块都要读同一份
dat —— 来源模块发布历史/累计(快照), 曲线模块按曲线聚合查档(限速)。模块之间不许互相 import
(见 core/module.py 契约), 于是「怎么读、读到什么算失败」必须落在共享的 core 层单点; 谁读谁调,
判据不许各实现一遍(同族先例 kb.pit show verdict-scope-parity)。

失败形状(调用方各自决定怎么用):
    {"code": stale 快照 reasons.code, "text": 快照文案, "log": 日志文案}
- 来源模块: 落 `source.state="stale"` + `source.reasons`
- 曲线模块: 落 `limit.state="stale"` + 一条 WARNING

边界: 本模块只管「读文件 + 解析 + 判定」, 不发布、不聚合、不碰 qB。
"""
from typing import List, Optional, Tuple

from .. import curves

#: 读不到文件 / 解析不出行时的原因码(快照 reasons.code 的契约面, 前端按码分流文案)
CODE_DAT_MISSING = "dat_missing"
CODE_DAT_EMPTY = "dat_empty"
#: 来源取不到(paths.dat_path 空串契约, issue 26-11-19-0052)的原因码 —— **不由
#: read_source_rows 产出**: 空路径在调用方特判(不读盘), 常量放这里是 reasons.code 取值
#: 契约的单点(与 dat_missing/dat_empty 同一面, 曲线等其它调用方将来复用同一字面量)。
CODE_SOURCE_MISSING = "source_missing"


def read_source_series(dat_path: str) -> Tuple[List[curves.DayRow], int, Optional[dict]]:
    """读流量数据源(dat 或 gtm-c++ 的 tsv) -> (按日 DayRow 列表, 坏行数, 失败 | None)

    格式由扩展名/首行模式判定: `.tsv` 或 `# schema=` 前缀走 parse_history_tsv, 其余走
    parse_history_dat(两列 dat 行转成仅总量可用的 DayRow)。失败判据: 读不到文件(OSError) /
    有文件但无有效记录 / 模式版本过高。两条都不抛异常 —— 调用方在数据不可用时一律
    「保留上一轮生效值 + 显式报不可用」, 不是崩溃退出。
    """
    try:
        with open(dat_path, "r", encoding="utf-8", errors="ignore") as f:
            text = f.read()
    except OSError as e:
        return [], 0, {
            "code": CODE_DAT_MISSING,
            "text": f"流量数据读取失败: {e}",
            "log": f"读取流量数据失败({dat_path}): {e}",
        }
    is_tsv = dat_path.lower().endswith(".tsv") or text.lstrip().startswith("# schema=")
    if is_tsv:
        rows, bad, meta = curves.parse_history_tsv(text)
        fail = None
        if meta["error"]:
            fail = {
                "code": CODE_DAT_EMPTY,
                "text": f"流量数据源格式不可用: {meta['error']}",
                "log": f"流量数据源格式不可用({dat_path}): {meta['error']}",
            }
    else:
        legacy, bad = curves.parse_history_dat(text)
        rows = curves.legacy_rows_to_day_rows(legacy)
        fail = None
    if not rows and fail is None:
        fail = {
            "code": CODE_DAT_EMPTY,
            "text": "流量数据无有效记录",
            "log": f"流量数据无有效记录({dat_path})",
        }
    return rows, bad, fail


def read_source_rows(dat_path: str) -> Tuple[List[curves.HistoryRow], int, Optional[dict]]:
    """读流量数据源 -> (按日 (date, up, down) 总字节行, 坏行数, 失败 | None)

    兼容既有两列调用方; 内容统一经 `read_source_series` 单点解析, 总量列按
    「缺失记 0」投影(口径判定请用 read_source_series + curves.aggregate_series)。
    """
    rows, bad, fail = read_source_series(dat_path)
    legacy = [(r.date, int(r.total_up or 0), int(r.total_down or 0)) for r in rows]
    return legacy, bad, fail


__all__ = ["CODE_DAT_EMPTY", "CODE_DAT_MISSING", "CODE_SOURCE_MISSING", "read_source_rows", "read_source_series"]
