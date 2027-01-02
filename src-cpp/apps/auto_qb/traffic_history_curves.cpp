#include "traffic_history_curves.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <map>
#include <regex>
#include <stdexcept>
#include <unordered_map>

namespace auto_qb::app {

const std::string TSV_HEADER =
    "date\ttotal_up\ttotal_down\twan_up\twan_down\tlan_up\tlan_down\tgap_count\tgap_seconds\tflags";

namespace {

struct CalDate {
    int y = 0;
    int m = 0;
    int d = 0;
};

bool is_leap(int y) { return (y % 4 == 0 && y % 100 != 0) || (y % 400 == 0); }

int days_in_month(int y, int m) {
    static const int days[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    if (m < 1 || m > 12) return 0;
    if (m == 2 && is_leap(y)) return 29;
    return days[m - 1];
}

bool valid_date(int y, int m, int d) {
    if (y < 1 || y > 9999 || m < 1 || m > 12) return false;
    return d >= 1 && d <= days_in_month(y, m);
}

bool parse_iso(const std::string& s, CalDate& out) {
    const std::regex re(R"(^(\d{4})-(\d{1,2})-(\d{1,2})$)");
    std::smatch m;
    if (!std::regex_match(s, m, re)) return false;
    out.y = std::stoi(m[1].str());
    out.m = std::stoi(m[2].str());
    out.d = std::stoi(m[3].str());
    return valid_date(out.y, out.m, out.d);
}

std::string to_iso(const CalDate& d) {
    char buf[16];
    std::snprintf(buf, sizeof(buf), "%04d-%02d-%02d", d.y, d.m, d.d);
    return buf;
}

// 简化公历天数序号(仅用于同纪元内比较与加减, 足够 day/month/Nd 窗口)。
long long days_abs(const CalDate& d) {
    long long y = d.y;
    long long days = (y - 1) * 365 + (y - 1) / 4 - (y - 1) / 100 + (y - 1) / 400;
    for (int m = 1; m < d.m; ++m) days += days_in_month(d.y, m);
    days += d.d - 1;
    return days;
}

CalDate add_days(CalDate d, int n) {
    long long target = days_abs(d) + n;
    // 二分定位年份(范围受限)。
    int y = 1;
    while (y < 9999) {
        long long year_days = is_leap(y) ? 366 : 365;
        if (target < year_days) break;
        target -= year_days;
        ++y;
    }
    int m = 1;
    while (m <= 12) {
        const int dm = days_in_month(y, m);
        if (target < dm) break;
        target -= dm;
        ++m;
    }
    return CalDate{y, m, static_cast<int>(target + 1)};
}

std::vector<std::string> split_lines(const std::string& text) {
    std::vector<std::string> out;
    std::string cur;
    for (char c : text) {
        if (c == '\n') {
            out.push_back(cur);
            cur.clear();
        } else {
            cur.push_back(c);
        }
    }
    out.push_back(cur);
    return out;
}

std::string trim(const std::string& s) {
    size_t a = s.find_first_not_of(" \t\r\n");
    if (a == std::string::npos) return "";
    size_t b = s.find_last_not_of(" \t\r\n");
    return s.substr(a, b - a + 1);
}

std::string strip_cr(const std::string& s) {
    if (!s.empty() && s.back() == '\r') return s.substr(0, s.size() - 1);
    return s;
}

std::optional<std::int64_t> parse_bytes(const std::string& cell) {
    const std::string s = trim(cell);
    if (s == "-") return std::nullopt;
    const std::regex re(R"(^\d+$)");
    if (!std::regex_match(s, re)) return std::nullopt;
    try {
        return std::stoll(s);
    } catch (...) {
        return std::nullopt;
    }
}

// dat 数值: 已由正则限定为纯数字, 这里再挡越界与乘法溢出。Python int 无界、坏行只计数;
// C++ 取「可表示就精确累计, 超出 int64 表示范围按坏行跳过」(不钳制、不 UB)。
bool parse_dat_bytes(const std::string& s, int scale, std::int64_t& out) {
    std::int64_t v = 0;
    try {
        v = std::stoll(s);
    } catch (...) {
        return false;
    }
    if (scale > 0 && v > std::numeric_limits<std::int64_t>::max() / scale) return false;
    out = v * scale;
    return true;
}

// gap_count / gap_seconds: 整格全匹配后再转换, 尾缀杂质(如 "12x"/"12.5abc")归坏行。
bool parse_gap_count(const std::string& s, int& out) {
    static const std::regex re(R"(^-?\d+$)");
    if (!std::regex_match(s, re)) return false;
    try {
        out = std::stoi(s);
        return true;
    } catch (...) {
        return false;
    }
}

bool parse_gap_seconds(const std::string& s, double& out) {
    static const std::regex re(R"(^-?\d+(\.\d+)?$)");
    if (!std::regex_match(s, re)) return false;
    try {
        out = std::stod(s);
        return true;
    } catch (...) {
        return false;
    }
}

// 去掉文本开头的 UTF-8 BOM(解码后 \ufeff), 便于首行 schema 判定。
std::string strip_bom(const std::string& text) {
    if (text.size() >= 3 && static_cast<unsigned char>(text[0]) == 0xEF &&
        static_cast<unsigned char>(text[1]) == 0xBB && static_cast<unsigned char>(text[2]) == 0xBF) {
        return text.substr(3);
    }
    return text;
}

std::vector<std::string> split_csv(const std::string& s) {
    std::vector<std::string> out;
    std::string cur;
    for (char c : s) {
        if (c == ',') {
            out.push_back(trim(cur));
            cur.clear();
        } else {
            cur.push_back(c);
        }
    }
    out.push_back(trim(cur));
    return out;
}

}  // namespace

std::optional<std::int64_t> DayRow::value(const std::string& family,
                                          const std::string& direction) const {
    if (family == "total") return direction == "up" ? total_up : (direction == "down" ? total_down : std::nullopt);
    if (family == "wan") return direction == "up" ? wan_up : (direction == "down" ? wan_down : std::nullopt);
    if (family == "lan") return direction == "up" ? lan_up : (direction == "down" ? lan_down : std::nullopt);
    return std::nullopt;
}

std::string normalize_period(const std::string& value) {
    std::string s = trim(value);
    std::transform(s.begin(), s.end(), s.begin(), [](unsigned char c) { return std::toupper(c); });
    if (s == "DAY" || s == "D" || s == "1D") return "day";
    if (s == "MONTH") return "month";
    const std::regex re(R"(^(\d+)D$)");
    std::smatch m;
    if (std::regex_match(s, m, re)) {
        const int n = std::stoi(m[1].str());
        if (n >= 1) return std::to_string(n) + "D";
    }
    throw std::invalid_argument("无效 period: " + value);
}

DatParseResult parse_history_dat(const std::string& raw_text, int scale) {
    DatParseResult result;
    const std::string text = strip_bom(raw_text);
    std::map<std::string, HistoryRow> by_date;
    static const std::regex re(R"(^(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d+)/(\d+)$)");
    for (const auto& raw : split_lines(text)) {
        const std::string line = trim(raw);
        if (line.empty()) continue;
        std::string lower = line;
        std::transform(lower.begin(), lower.end(), lower.begin(),
                       [](unsigned char c) { return std::tolower(c); });
        if (lower.rfind("lines:", 0) == 0) continue;
        std::smatch m;
        if (!std::regex_match(line, m, re)) {
            ++result.bad;
            continue;
        }
        const int y = std::stoi(m[1].str());
        const int mo = std::stoi(m[2].str());
        const int d = std::stoi(m[3].str());
        if (!valid_date(y, mo, d)) {
            ++result.bad;
            continue;
        }
        const CalDate day{y, mo, d};
        const std::string key = to_iso(day);
        std::int64_t up = 0;
        std::int64_t down = 0;
        if (!parse_dat_bytes(m[4].str(), scale, up) || !parse_dat_bytes(m[5].str(), scale, down)) {
            ++result.bad;
            continue;
        }
        by_date[key] = HistoryRow{key, up, down};  // 重复日期取最后一行
    }
    for (const auto& [key, row] : by_date) result.rows.push_back(row);
    return result;
}

TsvParseResult parse_history_tsv(const std::string& raw_text) {
    TsvParseResult result;
    const std::string text = strip_bom(raw_text);
    const auto lines = split_lines(text);
    if (lines.empty()) return result;

    static const std::regex schema_re(R"(^#\s*schema=(\d+)$)");
    std::smatch m;
    const std::string head = strip_cr(trim(lines[0]));
    if (!std::regex_match(head, m, schema_re)) {
        result.meta.error = "首行不是模式版本: " + lines[0];
        return result;
    }
    result.meta.schema = std::stoi(m[1].str());
    if (result.meta.schema > TSV_SCHEMA) {
        result.meta.schema_too_new = true;
        result.meta.error = "日序列模式版本高于本工具支持版本 (" + std::to_string(result.meta.schema) +
                            " > " + std::to_string(TSV_SCHEMA) + ")";
        return result;
    }
    if (lines.size() < 2 || strip_cr(lines[1]) != TSV_HEADER) {
        result.meta.error = "缺少固定列头或列头不匹配";
        return result;
    }

    std::map<std::string, DayRow> by_date;
    for (size_t i = 2; i < lines.size(); ++i) {
        const std::string line = strip_cr(lines[i]);
        if (trim(line).empty()) continue;
        std::vector<std::string> cells;
        std::string cur;
        for (char c : line) {
            if (c == '\t') {
                cells.push_back(cur);
                cur.clear();
            } else {
                cur.push_back(c);
            }
        }
        cells.push_back(cur);
        if (cells.size() != 10) {
            ++result.bad;
            continue;
        }
        CalDate day;
        if (!parse_iso(trim(cells[0]), day)) {
            ++result.bad;
            continue;
        }
        const std::string key = to_iso(day);
        std::optional<std::int64_t> vals[6];
        bool row_bad = false;
        for (int k = 0; k < 6; ++k) {
            const std::string s = trim(cells[k + 1]);
            if (s == "-") {
                vals[k] = std::nullopt;
                continue;
            }
            vals[k] = parse_bytes(cells[k + 1]);
            if (!vals[k]) {
                row_bad = true;
                break;
            }
        }
        if (row_bad) {
            ++result.bad;
            continue;
        }
        int gap_count = 0;
        double gap_seconds = 0.0;
        if (!parse_gap_count(trim(cells[7]), gap_count) ||
            !parse_gap_seconds(trim(cells[8]), gap_seconds)) {
            ++result.bad;
            continue;
        }
        {
            const auto flags = split_csv(cells[9]);
            bool imported = false;
            bool wan_unavailable = false;
            for (const auto& f : flags) {
                if (f == "imported") imported = true;
                if (f == "wan_unavailable") wan_unavailable = true;
            }
            DayRow row;
            row.date = key;
            row.total_up = vals[0];
            row.total_down = vals[1];
            row.wan_up = vals[2];
            row.wan_down = vals[3];
            row.lan_up = vals[4];
            row.lan_down = vals[5];
            row.gap_count = gap_count;
            row.gap_seconds = gap_seconds;
            row.imported = imported;
            row.wan_unavailable = wan_unavailable;
            by_date[key] = row;  // 重复日期取最后一行
        }
    }
    for (const auto& [key, row] : by_date) result.rows.push_back(row);
    return result;
}

std::vector<DayRow> legacy_rows_to_day_rows(const std::vector<HistoryRow>& rows) {
    std::vector<DayRow> out;
    out.reserve(rows.size());
    for (const auto& r : rows) {
        DayRow row;
        row.date = r.date;
        row.total_up = r.up;
        row.total_down = r.down;
        out.push_back(row);
    }
    return out;
}

namespace {

std::vector<std::string> window_dates(const std::string& period, const CalDate& today) {
    std::vector<std::string> out;
    if (period == "day") {
        out.push_back(to_iso(today));
    } else if (period == "month") {
        for (int d = 1; d <= today.d; ++d) out.push_back(to_iso(CalDate{today.y, today.m, d}));
    } else {
        const std::regex re(R"(^(\d+)D$)");
        std::smatch m;
        std::regex_match(period, m, re);
        const int n = std::stoi(m[1].str());
        const CalDate start = add_days(today, -(n - 1));
        for (int i = 0; i < n; ++i) out.push_back(to_iso(add_days(start, i)));
    }
    return out;
}

}  // namespace

SeriesAggregate aggregate_series(const std::vector<DayRow>& rows, const std::string& period_raw,
                                 const std::string& family, const std::string& today_iso,
                                 const std::string& caliber, bool follow_caliber) {
    const std::string period = normalize_period(period_raw);
    CalDate today{};
    if (!parse_iso(today_iso, today)) {
        throw std::invalid_argument("无效 today 日期: " + today_iso);
    }
    std::unordered_map<std::string, DayRow> by_day;
    for (const auto& r : rows) by_day[r.date] = r;

    const bool strict = family != "total";  // total 沿用「缺某日计 0」旧语义
    std::optional<std::int64_t> up_sum = 0;
    std::optional<std::int64_t> down_sum = 0;

    for (const auto& key : window_dates(period, today)) {
        const auto it = by_day.find(key);
        const DayRow* row = it == by_day.end() ? nullptr : &it->second;
        auto u = row ? row->value(family, "up") : std::nullopt;
        auto v = row ? row->value(family, "down") : std::nullopt;
        if (!u || !v) {
            if (strict) {
                up_sum.reset();
                down_sum.reset();
                break;
            }
            u = 0;
            v = 0;
        }
        up_sum = *up_sum + *u;
        down_sum = *down_sum + *v;
    }

    if (up_sum && down_sum) {
        return SeriesAggregate{*up_sum, *down_sum, true, false, family};
    }
    // 跟随口径退回总量并提示; 指名族不可用。
    if (follow_caliber && family == caliber && family != "total") {
        const auto total = aggregate_series(rows, period, "total", today_iso, "total", true);
        if (total.available) {
            return SeriesAggregate{total.up, total.down, true, true, "total"};
        }
    }
    return SeriesAggregate{std::nullopt, std::nullopt, false, false, family};
}

namespace {

void put_opt(WebJson& j, const char* key, const std::optional<std::int64_t>& v) {
    j[key] = v ? WebJson(*v) : WebJson(nullptr);
}

}  // namespace

WebJson caliber_bundle(const std::vector<DayRow>& rows, const std::string& today_iso,
                       const std::string& caliber) {
    std::unordered_map<std::string, DayRow> by_day;
    for (const auto& r : rows) by_day[r.date] = r;

    const auto today_it = by_day.find(today_iso);
    const DayRow* today_row = today_it == by_day.end() ? nullptr : &today_it->second;

    const auto day_agg = aggregate_series(rows, "day", caliber, today_iso, caliber);
    const auto month_agg = aggregate_series(rows, "month", caliber, today_iso, caliber);

    bool wan_available = false;
    for (const auto& r : rows) {
        if (r.wan_up && r.wan_down) {
            wan_available = true;
            break;
        }
    }

    WebJson series = WebJson::array();
    for (const auto& r : rows) {
        const auto agg = aggregate_series({r}, "day", caliber, r.date, caliber);
        WebJson item;
        item["date"] = r.date;
        put_opt(item, "up", agg.up);
        put_opt(item, "down", agg.down);
        put_opt(item, "total_up", r.total_up);
        put_opt(item, "total_down", r.total_down);
        put_opt(item, "wan_up", r.wan_up);
        put_opt(item, "wan_down", r.wan_down);
        put_opt(item, "lan_up", r.lan_up);
        put_opt(item, "lan_down", r.lan_down);
        item["gap_count"] = r.gap_count;
        item["gap_seconds"] = r.gap_seconds;
        item["imported"] = r.imported;
        item["wan_unavailable"] = r.wan_unavailable;
        series.push_back(std::move(item));
    }

    WebJson bundle;
    bundle["caliber"] = caliber;
    bundle["wan_available"] = wan_available;
    bundle["fallback"] = day_agg.fallback || month_agg.fallback;
    bundle["gap_count"] = today_row ? today_row->gap_count : 0;
    bundle["gap_seconds"] = today_row ? today_row->gap_seconds : 0.0;

    WebJson today;
    put_opt(today, "total_up", today_row ? today_row->total_up : std::nullopt);
    put_opt(today, "total_down", today_row ? today_row->total_down : std::nullopt);
    put_opt(today, "wan_up", today_row ? today_row->wan_up : std::nullopt);
    put_opt(today, "wan_down", today_row ? today_row->wan_down : std::nullopt);
    put_opt(today, "lan_up", today_row ? today_row->lan_up : std::nullopt);
    put_opt(today, "lan_down", today_row ? today_row->lan_down : std::nullopt);
    today["caliber"] = day_agg.family;
    today["fallback"] = day_agg.fallback;
    today["available"] = day_agg.available;
    bundle["today"] = std::move(today);

    bundle["series"] = std::move(series);
    return bundle;
}

WebJson project_poll_caliber(const WebJson& bundle) {
    if (!bundle.is_object()) return bundle;
    WebJson out = bundle;
    if (out.contains("series")) out.erase("series");
    return out;
}

}  // namespace auto_qb::app
