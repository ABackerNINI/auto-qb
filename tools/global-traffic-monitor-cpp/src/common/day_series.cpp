#include "gtm/day_series.hpp"

#include <charconv>
#include <chrono>
#include <cstdio>
#include <fstream>
#include <limits>
#include <string>
#include <utility>

#include "gtm/file_io.hpp"

namespace gtm {
namespace {

std::optional<std::uint64_t> parse_u64(std::string_view text) {
    if (text.empty() || text[0] < '0' || text[0] > '9') {
        return std::nullopt;
    }
    std::uint64_t value = 0;
    const auto result = std::from_chars(text.data(), text.data() + text.size(), value);
    if (result.ec != std::errc{} || result.ptr != text.data() + text.size()) {
        return std::nullopt;
    }
    return value;
}

std::optional<double> parse_double(std::string_view text) {
    if (text.empty() || text[0] < '0' || text[0] > '9') {
        return std::nullopt;
    }
    double value = 0.0;
    const auto result = std::from_chars(text.data(), text.data() + text.size(), value);
    if (result.ec != std::errc{} || result.ptr != text.data() + text.size()) {
        return std::nullopt;
    }
    return value;
}

std::optional<std::uint64_t> parse_cell(std::string_view text) {
    if (text == "-") {
        return std::nullopt;
    }
    return parse_u64(text);
}

std::string format_opt(const std::optional<std::uint64_t>& value) {
    return value.has_value() ? std::to_string(*value) : "-";
}

std::string format_seconds(double seconds) {
    if (seconds == 0.0) {
        return "0";
    }
    char buffer[64];
    std::snprintf(buffer, sizeof buffer, "%.3f", seconds);
    std::string text(buffer);
    while (!text.empty() && text.back() == '0') {
        text.pop_back();
    }
    if (!text.empty() && text.back() == '.') {
        text.pop_back();
    }
    return text;
}

std::vector<std::string> split_tabs(std::string_view line) {
    std::vector<std::string> cells;
    std::size_t start = 0;
    while (true) {
        const std::size_t pos = line.find('\t', start);
        if (pos == std::string_view::npos) {
            cells.emplace_back(line.substr(start));
            break;
        }
        cells.emplace_back(line.substr(start, pos - start));
        start = pos + 1;
    }
    return cells;
}

}  // namespace

DayRow* DaySeries::find(std::string_view date) {
    const auto it = rows_.find(std::string(date));
    return it == rows_.end() ? nullptr : &it->second;
}

const DayRow* DaySeries::find(std::string_view date) const {
    const auto it = rows_.find(std::string(date));
    return it == rows_.end() ? nullptr : &it->second;
}

void DaySeries::upsert(DayRow row) {
    rows_[row.date] = std::move(row);
}

std::string DaySeries::render() const {
    std::string text = "# schema=" + std::to_string(kDaySeriesSchema) + "\n";
    text.append(kDaySeriesHeader);
    text.push_back('\n');
    for (const auto& [date, row] : rows_) {
        std::string flags;
        if (row.imported) {
            flags += "imported";
        }
        if (row.wan_unavailable) {
            if (!flags.empty()) flags.push_back(',');
            flags += "wan_unavailable";
        }
        text.append(date);
        text.push_back('\t');
        text.append(format_opt(row.total_up));
        text.push_back('\t');
        text.append(format_opt(row.total_down));
        text.push_back('\t');
        text.append(format_opt(row.wan_up));
        text.push_back('\t');
        text.append(format_opt(row.wan_down));
        text.push_back('\t');
        text.append(format_opt(row.lan_up));
        text.push_back('\t');
        text.append(format_opt(row.lan_down));
        text.push_back('\t');
        text.append(std::to_string(row.gap_count));
        text.push_back('\t');
        text.append(format_seconds(row.gap_seconds));
        text.push_back('\t');
        text.append(flags);
        text.push_back('\n');
    }
    return text;
}

DaySeriesLoad DaySeries::load() {
    DaySeriesLoad result;
    std::map<std::string, DayRow, std::greater<std::string>> parsed;
    std::ifstream in(path_, std::ios::binary);  // filesystem::path 在 Windows 走宽路径
    if (!in.is_open()) {
        flush_blocked_ = false;
        result.ok = true;
        return result;
    }
    std::string line;
    if (!std::getline(in, line)) {
        flush_blocked_ = false;
        result.ok = true;
        return result;
    }
    if (!line.empty() && line.back() == '\r') line.pop_back();
    constexpr std::string_view kSchemaPrefix = "# schema=";
    if (line.rfind(kSchemaPrefix, 0) != 0) {
        flush_blocked_ = true;
        result.error = "首行不是模式版本: " + line;
        return result;
    }
    const auto parsed_schema = parse_u64(std::string_view(line).substr(kSchemaPrefix.size()));
    if (!parsed_schema.has_value() || *parsed_schema > static_cast<std::uint64_t>(std::numeric_limits<int>::max())) {
        flush_blocked_ = true;
        result.error = "非法模式版本: " + line;
        return result;
    }
    result.schema = static_cast<int>(*parsed_schema);
    if (result.schema > kDaySeriesSchema) {
        flush_blocked_ = true;
        result.schema_too_new = true;
        result.error = "日序列模式版本高于本工具支持版本 (" + std::to_string(result.schema) + " > " +
                       std::to_string(kDaySeriesSchema) + ")";
        return result;
    }
    if (!std::getline(in, line)) {
        flush_blocked_ = true;
        result.error = "缺少固定列头";
        return result;
    }
    if (!line.empty() && line.back() == '\r') line.pop_back();
    if (line != kDaySeriesHeader) {
        flush_blocked_ = true;
        result.error = "列头不匹配";
        return result;
    }
    // schema 与列头校验通过后才提交内存行; 失败时 rows_ 完全不动。
    flush_blocked_ = false;
    int line_no = 2;
    while (std::getline(in, line)) {
        ++line_no;
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.empty()) {
            continue;
        }
        const auto cells = split_tabs(line);
        if (cells.size() != 10) {
            result.warnings.push_back("第 " + std::to_string(line_no) + " 行列数不对, 跳过");
            continue;
        }
        if (!parse_date_ordinal(cells[0]).has_value()) {
            result.warnings.push_back("第 " + std::to_string(line_no) + " 日期非法, 跳过: " + cells[0]);
            continue;
        }
        DayRow row;
        row.date = cells[0];
        row.total_up = parse_cell(cells[1]);
        row.total_down = parse_cell(cells[2]);
        row.wan_up = parse_cell(cells[3]);
        row.wan_down = parse_cell(cells[4]);
        row.lan_up = parse_cell(cells[5]);
        row.lan_down = parse_cell(cells[6]);
        const auto gaps = parse_u64(cells[7]);
        const auto seconds = parse_double(cells[8]);
        if (!gaps.has_value() || !seconds.has_value()) {
            result.warnings.push_back("第 " + std::to_string(line_no) + " 缺口字段非法, 跳过");
            continue;
        }
        row.gap_count = *gaps;
        row.gap_seconds = *seconds;
        if (!cells[9].empty()) {
            std::size_t start = 0;
            while (true) {
                const std::size_t pos = cells[9].find(',', start);
                const std::string flag = pos == std::string::npos ? cells[9].substr(start)
                                                                  : cells[9].substr(start, pos - start);
                if (flag == "imported") {
                    row.imported = true;
                } else if (flag == "wan_unavailable") {
                    row.wan_unavailable = true;
                } else {
                    result.warnings.push_back("第 " + std::to_string(line_no) + " 未知标记: " + flag);
                }
                if (pos == std::string::npos) break;
                start = pos + 1;
            }
        }
        parsed[row.date] = std::move(row);
    }
    rows_ = std::move(parsed);
    result.ok = true;
    return result;
}

std::string DaySeries::flush() const {
    if (flush_blocked_) {
        return "日序列模式版本不受支持, 禁止覆写原文件";
    }
    const std::string text = render();
    const auto ec = atomic_write_text(path_.wstring(), text);
    if (ec) {
        return ec.message();
    }
    return {};
}

double FlushPolicy::now() const {
    if (clock_) {
        return clock_();
    }
    return std::chrono::duration<double>(
               std::chrono::steady_clock::now().time_since_epoch()).count();
}

bool FlushPolicy::due(std::uint64_t day_total) const {
    if (!last_at_.has_value()) {
        return true;
    }
    if (day_total >= last_total_.value_or(0) && day_total - last_total_.value_or(0) >= delta_bytes_) {
        return true;
    }
    return now() - *last_at_ >= interval_s_;
}

void FlushPolicy::mark_flushed(std::uint64_t day_total) {
    last_total_ = day_total;
    last_at_ = now();
}

void FlushPolicy::reset(std::uint64_t day_total) {
    last_total_ = day_total;
    last_at_ = now();
}

}  // namespace gtm
