#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <vector>

#include "auto_qb/contracts/web_ports.hpp"

namespace auto_qb::app {

using WebJson = auto_qb::contracts::WebJson;

// 对齐 Python core/curves.py: 历史数值单位 KB, 按 1024 字节换算。
constexpr int HISTORY_KB = 1024;
// gtm-c++ 日序列 TSV schema 版本(高于本工具支持版本时拒读)。
constexpr int TSV_SCHEMA = 1;
// TSV 固定列头(十列), 与 Python TSV_HEADER 逐字一致。
extern const std::string TSV_HEADER;

// 两列 legacy dat 行: (ISO 日期, 上传字节, 下载字节)。
struct HistoryRow {
    std::string date;
    std::int64_t up = 0;
    std::int64_t down = 0;
};

// gtm-c++ 日行: 三个量各上下行 + 缺口与标记; nullopt 表示 '-' (不可用)。
struct DayRow {
    std::string date;  // ISO yyyy-mm-dd
    std::optional<std::int64_t> total_up;
    std::optional<std::int64_t> total_down;
    std::optional<std::int64_t> wan_up;
    std::optional<std::int64_t> wan_down;
    std::optional<std::int64_t> lan_up;
    std::optional<std::int64_t> lan_down;
    int gap_count = 0;
    double gap_seconds = 0.0;
    bool imported = false;
    bool wan_unavailable = false;

    // 按族(total/wan/lan)与方向(up/down)取该日字节数; 不可用/未知族方向 -> nullopt。
    std::optional<std::int64_t> value(const std::string& family, const std::string& direction) const;
};

// 按口径聚合结果: available=false 表示整窗不可用; fallback=true 表示跟随口径退回总量。
struct SeriesAggregate {
    std::optional<std::int64_t> up;
    std::optional<std::int64_t> down;
    bool available = true;
    bool fallback = false;
    std::string family = "total";
};

struct DatParseResult {
    std::vector<HistoryRow> rows;
    int bad = 0;
};

struct TsvMeta {
    int schema = 0;
    std::string error;
    bool schema_too_new = false;
};

struct TsvParseResult {
    std::vector<DayRow> rows;
    int bad = 0;
    TsvMeta meta;
};

// period 归一化: day/1D/D -> day; month -> month; ND(N>=1) -> ND; 非法抛 std::invalid_argument。
std::string normalize_period(const std::string& value);

// 解析 history_traffic.dat 文本 -> 按日升序行 + 坏行数。首行(lines: "N")/空行忽略; 坏行跳过;
// 重复日期取最后一行; 数值 KB × scale 转字节。
DatParseResult parse_history_dat(const std::string& text, int scale = HISTORY_KB);

// 解析 gtm-c++ history_traffic.tsv -> 按日升序 DayRow + 坏行数 + 元信息。高 schema / 列头不匹配
// 记 meta.error 且不返行(拒绝覆写/误读未知格式)。
TsvParseResult parse_history_tsv(const std::string& text);

// 两列 dat 行 -> DayRow(仅总量, wan/lan 不可用)。
std::vector<DayRow> legacy_rows_to_day_rows(const std::vector<HistoryRow>& rows);

// 按口径聚合日行: 窗口内任一天缺该序列(None 或整日缺席)整窗不可用; 跟随口径退回总量并标 fallback。
SeriesAggregate aggregate_series(const std::vector<DayRow>& rows, const std::string& period,
                                  const std::string& family, const std::string& today_iso,
                                  const std::string& caliber, bool follow_caliber = true);

// caliber 束(完整形状, 含 series)。today_iso 为当天 ISO 日期; caliber 为 wan/total。
WebJson caliber_bundle(const std::vector<DayRow>& rows, const std::string& today_iso,
                       const std::string& caliber);

// 轮询投影: 从 caliber 束摘掉 series(对齐 Python public_traffic_view), 其余标量段保留。
WebJson project_poll_caliber(const WebJson& bundle);

}  // namespace auto_qb::app
