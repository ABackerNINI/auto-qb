#include "auto_qb/traffic_monitor/module.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <ctime>
#include <fstream>
#include <limits>
#include <map>
#include <sstream>
#include <stdexcept>
#include <tuple>

#include "auto_qb/platform/fs.hpp"

namespace auto_qb::traffic_monitor {

namespace {

using platform::Json;

const std::map<std::string, std::pair<int, std::string>>& window_specs() {
    static const std::map<std::string, std::pair<int, std::string>> specs = {
        {"1m", {60, "raw"}},        {"5m", {300, "raw"}},       {"30m", {1800, "raw"}},
        {"3h", {10800, "raw"}},     {"6h", {21600, "raw"}},     {"12h", {43200, "raw"}},
        {"24h", {86400, "raw"}},    {"3d", {259200, "hour"}},   {"7d", {604800, "hour"}},
        {"30d", {2592000, "hour"}}, {"6mo", {15724800, "day"}}, {"1y", {31536000, "day"}},
        {"all", {0, "month"}},
    };
    return specs;
}

std::tm local_tm(double ts) {
    const auto t = static_cast<std::time_t>(std::floor(ts));
    std::tm out{};
#ifdef _WIN32
    localtime_s(&out, &t);
#else
    localtime_r(&t, &out);
#endif
    return out;
}

double local_day_start_impl(double ts) {
    std::tm tm = local_tm(ts);
    tm.tm_hour = 0;
    tm.tm_min = 0;
    tm.tm_sec = 0;
    const auto t = std::mktime(&tm);
    if (t == static_cast<std::time_t>(-1)) return std::floor(ts / kDaySeconds) * kDaySeconds;
    return static_cast<double>(t);
}

double local_month_start_impl(double ts) {
    std::tm tm = local_tm(ts);
    tm.tm_mday = 1;
    tm.tm_hour = 0;
    tm.tm_min = 0;
    tm.tm_sec = 0;
    const auto t = std::mktime(&tm);
    if (t == static_cast<std::time_t>(-1)) return std::floor(ts / kMonthNominalSeconds) * kMonthNominalSeconds;
    return static_cast<double>(t);
}

bool is_valid_date_str(const std::string& s) {
    if (s.size() != 10 || s[4] != '-' || s[7] != '-') return false;
    for (std::size_t i = 0; i < s.size(); ++i) {
        if (i == 4 || i == 7) continue;
        if (s[i] < '0' || s[i] > '9') return false;
    }
    const int month = std::stoi(s.substr(5, 2));
    const int day = std::stoi(s.substr(8, 2));
    return month >= 1 && month <= 12 && day >= 1 && day <= 31;
}

Json opt_to_json(const std::optional<std::int64_t>& value) {
    if (value.has_value()) return Json(*value);
    return Json(nullptr);
}

bool read_optional_i64(const Json& obj, const char* key, std::optional<std::int64_t>& out, bool& malformed) {
    if (!obj.contains(key) || obj.at(key).is_null()) {
        out.reset();
        return true;
    }
    const auto& node = obj.at(key);
    if (node.is_number_integer()) {
        out = node.get<std::int64_t>();
        return true;
    }
    if (node.is_number_unsigned()) {
        const auto v = node.get<std::uint64_t>();
        if (v > static_cast<std::uint64_t>(std::numeric_limits<std::int64_t>::max())) {
            malformed = true;
            return false;
        }
        out = static_cast<std::int64_t>(v);
        return true;
    }
    malformed = true;
    return false;
}

void append_bad_note(std::string& diagnostic, std::size_t count) {
    if (count == 0) return;
    if (!diagnostic.empty()) diagnostic += "; ";
    diagnostic += "跳过 " + std::to_string(count) + " 条损坏样本记录";
}

}  // namespace

double effective_sample_interval(int multiplier, double main_tick) {
    return static_cast<double>(multiplier) * main_tick;
}

TrafficConfigValidation validate_qb_traffic_config(const contracts::QbTrafficConfigView& config,
                                                   double main_tick) {
    TrafficConfigValidation out;
    auto add = [&](const std::string& message) {
        out.ok = false;
        out.errors.push_back(message);
    };
    if (config.sample_interval_multiplier < 1) {
        add("config.qb_traffic.sample_interval_multiplier: 须 >= 1(1 = 1 倍 main_tick): " +
            std::to_string(config.sample_interval_multiplier));
    } else if (std::isfinite(main_tick) && main_tick > 0.0) {
        const double effective = effective_sample_interval(config.sample_interval_multiplier, main_tick);
        if (effective > kMaxSampleIntervalS) {
            std::ostringstream os;
            os << "config.qb_traffic.sample_interval_multiplier: 有效采样间隔 "
               << config.sample_interval_multiplier << " x main_tick(" << main_tick << "s) = " << effective
               << "s 超过上限 " << kMaxSampleIntervalS << "s";
            add(os.str());
        }
    }
    if (config.flush_interval < kFlushIntervalMinS || config.flush_interval > kFlushIntervalMaxS) {
        add("config.qb_traffic.flush_interval: 须在 60s-3600s 内");
    } else if (std::floor(config.flush_interval) != config.flush_interval) {
        add("config.qb_traffic.flush_interval: 须为整数秒");
    }
    if (!(config.raw_window > 0.0) || config.raw_window < kRawWindowMinS || config.raw_window > kRawWindowMaxS) {
        add("config.qb_traffic.raw_window: 须在 3600s-90d 内且为正时间");
    }
    if (!(config.rollup_window > 0.0) || config.rollup_window < kRollupWindowMinS) {
        add("config.qb_traffic.rollup_window: 须 >= 7d 且为正时间");
    }
    return out;
}

bool TrafficSamplePoint::operator==(const TrafficSamplePoint& other) const {
    return ts == other.ts && dl_rate == other.dl_rate && up_rate == other.up_rate && dl_total == other.dl_total &&
           up_total == other.up_total && dl_session == other.dl_session && up_session == other.up_session &&
           dl_inc == other.dl_inc && up_inc == other.up_inc && dl_reset == other.dl_reset &&
           up_reset == other.up_reset;
}

double floor_anchor(double t, double interval) {
    if (!(interval > 0.0)) throw std::invalid_argument("interval must be > 0");
    double i = std::floor(t / interval);
    double first = i * interval;
    while (first > t) {
        i -= 1.0;
        first = i * interval;
    }
    while (first + interval <= t) {
        i += 1.0;
        first = i * interval;
    }
    return first;
}

TrafficGrid build_grid(const std::string& window, double now, double sample_interval) {
    const auto& specs = window_specs();
    const auto it = specs.find(window);
    if (it == specs.end()) {
        throw std::invalid_argument("未知窗口: " + window + "(须为 1m|5m|30m|3h|6h|12h|24h|3d|7d|30d|6mo|1y|all)");
    }
    const int span = it->second.first;
    const std::string& segment = it->second.second;
    TrafficGrid grid;
    grid.name = window;
    grid.segment = segment;
    if (segment == "month") {
        throw std::invalid_argument("all 窗栅格由 agg month 行数据面定: 用 month 桶构建");
    }
    if (segment == "raw") {
        if (!(sample_interval > 0.0)) {
            throw std::invalid_argument("sample_interval 须 > 0(生效采样间隔 = multiplier x main_tick)");
        }
        grid.t1 = now;
        grid.t0 = grid.t1 - static_cast<double>(span);
        grid.interval = sample_interval;
        return grid;
    }
    grid.t1 = static_cast<double>(static_cast<std::int64_t>(now));
    grid.t0 = grid.t1 - static_cast<double>(span);
    if (segment == "day") {
        grid.interval = static_cast<double>(kDaySeconds);
        double cur = local_day_start_impl(grid.t0);
        const double last = grid.t1 - 1.0;
        while (cur <= last) {
            grid.buckets.push_back(cur);
            cur = local_day_start_impl(cur + kDaySeconds + 3600.0);
        }
        return grid;
    }
    grid.interval = static_cast<double>(kHourSeconds);
    const double first = floor_anchor(grid.t0, grid.interval);
    std::int64_t n = static_cast<std::int64_t>(std::floor((grid.t1 - first) / grid.interval)) + 1;
    while (n > 1 && first + static_cast<double>(n - 1) * grid.interval > grid.t1) --n;
    while (first + static_cast<double>(n) * grid.interval <= grid.t1) ++n;
    for (std::int64_t i = 0; i < n; ++i) grid.buckets.push_back(first + static_cast<double>(i) * grid.interval);
    return grid;
}

std::optional<std::int64_t> bucket_delta(const std::optional<std::int64_t>& cur,
                                         const std::optional<std::int64_t>& last) {
    if (!cur.has_value() || !last.has_value()) return std::nullopt;
    if (*cur < *last) return std::nullopt;
    return *cur - *last;
}

std::map<double, TrafficBucketObs> aggregate_samples_by_bucket(
    const std::vector<TrafficSamplePoint>& samples, const std::vector<double>& buckets, double bucket_width,
    double last_bucket_end) {
    struct Acc {
        std::size_t count = 0;
        double dl_sum = 0.0;
        double up_sum = 0.0;
        std::size_t dl_n = 0;
        std::size_t up_n = 0;
        std::optional<std::int64_t> dl_total;
        std::optional<std::int64_t> up_total;
    };
    std::map<double, Acc> acc;
    for (const auto& sample : samples) {
        if (!std::isfinite(sample.ts)) continue;
        const auto it = std::upper_bound(buckets.begin(), buckets.end(), sample.ts);
        if (it == buckets.begin()) continue;
        const auto pos = std::prev(it);
        const double b = *pos;
        const auto next_it = std::next(pos);
        double upper = 0.0;
        if (next_it != buckets.end()) {
            upper = *next_it;
        } else if (last_bucket_end > b) {
            upper = last_bucket_end;
        } else if (bucket_width > 0.0) {
            upper = b + bucket_width;
        } else {
            upper = std::numeric_limits<double>::infinity();
        }
        if (sample.ts >= upper) continue;
        auto& a = acc[b];
        a.count += 1;
        if (sample.dl_rate.has_value()) {
            a.dl_sum += static_cast<double>(*sample.dl_rate);
            a.dl_n += 1;
        }
        if (sample.up_rate.has_value()) {
            a.up_sum += static_cast<double>(*sample.up_rate);
            a.up_n += 1;
        }
        // Bucket-end all-time snapshot semantics: the last sample in the bucket wins.
        a.dl_total = sample.dl_total;
        a.up_total = sample.up_total;
    }
    std::map<double, TrafficBucketObs> out;
    for (const auto& [b, a] : acc) {
        TrafficBucketObs obs;
        if (a.dl_n > 0) obs.dl_rate = static_cast<std::int64_t>(std::llround(a.dl_sum / static_cast<double>(a.dl_n)));
        if (a.up_n > 0) obs.up_rate = static_cast<std::int64_t>(std::llround(a.up_sum / static_cast<double>(a.up_n)));
        obs.dl_total = a.dl_total;
        obs.up_total = a.up_total;
        out[b] = obs;
    }
    return out;
}

std::vector<TrafficRatePoint> rate_points(const std::map<double, TrafficBucketObs>& obs, const TrafficGrid& grid) {
    std::vector<TrafficRatePoint> out;
    out.reserve(grid.buckets.size());
    for (const double b : grid.buckets) {
        TrafficRatePoint point;
        point.t = b;
        const auto it = obs.find(b);
        if (it != obs.end()) {
            point.dl = it->second.dl_rate;
            point.up = it->second.up_rate;
        }
        out.push_back(point);
    }
    return out;
}

std::vector<TrafficTotalsPoint> series_totals_points(const std::map<double, TrafficBucketObs>& obs,
                                                      const TrafficGrid& grid) {
    std::vector<TrafficTotalsPoint> out;
    out.reserve(grid.buckets.size());
    std::optional<std::pair<std::optional<std::int64_t>, std::optional<std::int64_t>>> prev;
    for (const double b : grid.buckets) {
        TrafficTotalsPoint point;
        point.t = b;
        const auto it = obs.find(b);
        if (it == obs.end()) {
            out.push_back(point);
            prev.reset();
            continue;
        }
        if (prev.has_value()) {
            point.dl = bucket_delta(it->second.dl_total, prev->first);
            point.up = bucket_delta(it->second.up_total, prev->second);
        }
        out.push_back(point);
        prev = std::make_pair(it->second.dl_total, it->second.up_total);
    }
    return out;
}

std::vector<bool> group_null_mask(const std::vector<std::map<double, TrafficBucketObs>>& member_obs,
                                  const TrafficGrid& grid) {
    std::vector<bool> mask;
    mask.reserve(grid.buckets.size());
    for (const double b : grid.buckets) {
        bool any = false;
        for (const auto& obs : member_obs) {
            if (obs.find(b) != obs.end()) {
                any = true;
                break;
            }
        }
        mask.push_back(!any);
    }
    return mask;
}

std::vector<TrafficRatePoint> group_rate_points(const std::vector<std::map<double, TrafficBucketObs>>& member_obs,
                                                const TrafficGrid& grid, const std::vector<bool>& null_mask) {
    std::vector<TrafficRatePoint> out;
    out.reserve(grid.buckets.size());
    for (std::size_t i = 0; i < grid.buckets.size(); ++i) {
        TrafficRatePoint point;
        point.t = grid.buckets[i];
        if (i < null_mask.size() && null_mask[i]) {
            out.push_back(point);
            continue;
        }
        std::int64_t dl = 0;
        std::int64_t up = 0;
        bool has_obs = false;
        bool dl_known = false;
        bool up_known = false;
        for (const auto& obs : member_obs) {
            const auto it = obs.find(point.t);
            if (it == obs.end()) continue;
            has_obs = true;
            if (it->second.dl_rate.has_value()) {
                dl += *it->second.dl_rate;
                dl_known = true;
            }
            if (it->second.up_rate.has_value()) {
                up += *it->second.up_rate;
                up_known = true;
            }
        }
        if (dl_known) point.dl = dl;
        else if (!has_obs) point.dl = 0;
        if (up_known) point.up = up;
        else if (!has_obs) point.up = 0;
        out.push_back(point);
    }
    return out;
}

std::vector<TrafficTotalsPoint> group_totals_points(const std::vector<std::map<double, TrafficBucketObs>>& member_obs,
                                                     const TrafficGrid& grid, const std::vector<bool>& null_mask) {
    std::vector<std::optional<std::pair<std::optional<std::int64_t>, std::optional<std::int64_t>>>> prevs(
        member_obs.size());
    std::vector<TrafficTotalsPoint> out;
    out.reserve(grid.buckets.size());
    for (std::size_t i = 0; i < grid.buckets.size(); ++i) {
        TrafficTotalsPoint point;
        point.t = grid.buckets[i];
        if (i < null_mask.size() && null_mask[i]) {
            out.push_back(point);
            std::fill(prevs.begin(), prevs.end(), std::nullopt);
            continue;
        }
        std::int64_t dl = 0;
        std::int64_t up = 0;
        for (std::size_t j = 0; j < member_obs.size(); ++j) {
            const auto it = member_obs[j].find(point.t);
            if (it == member_obs[j].end()) {
                prevs[j].reset();
                continue;
            }
            if (prevs[j].has_value()) {
                if (it->second.dl_total.has_value() && prevs[j]->first.has_value() &&
                    *it->second.dl_total >= *prevs[j]->first) {
                    dl += *it->second.dl_total - *prevs[j]->first;
                }
                if (it->second.up_total.has_value() && prevs[j]->second.has_value() &&
                    *it->second.up_total >= *prevs[j]->second) {
                    up += *it->second.up_total - *prevs[j]->second;
                }
            }
            prevs[j] = std::make_pair(it->second.dl_total, it->second.up_total);
        }
        point.dl = dl;
        point.up = up;
        out.push_back(point);
    }
    return out;
}

double bucket_series_end(const TrafficGrid& grid) {
    if (grid.buckets.empty()) return grid.t1;
    const double last = grid.buckets.back();
    if (grid.segment == "month") return local_month_start_impl(last + 32.0 * kDaySeconds);
    if (grid.segment == "day") return local_day_start_impl(last + kDaySeconds + 3600.0);
    if (grid.interval > 0.0) return last + grid.interval;
    return grid.t1;
}

TrafficGroupPoints aggregate_group(const std::vector<std::vector<TrafficSamplePoint>>& member_samples,
                                   const TrafficGrid& grid) {
    const double last_end = bucket_series_end(grid);
    std::vector<std::map<double, TrafficBucketObs>> obs;
    obs.reserve(member_samples.size());
    for (const auto& samples : member_samples) {
        obs.push_back(aggregate_samples_by_bucket(samples, grid.buckets, grid.interval, last_end));
    }
    TrafficGroupPoints out;
    out.null_mask = group_null_mask(obs, grid);
    out.rate_points = group_rate_points(obs, grid, out.null_mask);
    out.totals_points = group_totals_points(obs, grid, out.null_mask);
    return out;
}

SlidingWindowStats compute_sliding_stats(const std::vector<TrafficSamplePoint>& samples, double t0, double t1) {
    SlidingWindowStats out;
    out.t0 = t0;
    out.t1 = t1;
    if (t1 <= t0) return out;
    std::int64_t dl_bytes = 0;
    std::int64_t up_bytes = 0;
    bool dl_inc_known = false;
    bool up_inc_known = false;
    double dl_rate_sum = 0.0;
    double up_rate_sum = 0.0;
    std::size_t dl_rate_n = 0;
    std::size_t up_rate_n = 0;
    for (const auto& sample : samples) {
        if (!(sample.ts >= t0 && sample.ts < t1)) continue;
        out.sample_count += 1;
        if (sample.dl_inc.has_value()) {
            dl_bytes += *sample.dl_inc;
            dl_inc_known = true;
        }
        if (sample.up_inc.has_value()) {
            up_bytes += *sample.up_inc;
            up_inc_known = true;
        }
        if (sample.dl_rate.has_value()) {
            dl_rate_sum += static_cast<double>(*sample.dl_rate);
            dl_rate_n += 1;
            if (!out.dl_rate_max.has_value() || *sample.dl_rate > *out.dl_rate_max) out.dl_rate_max = sample.dl_rate;
        }
        if (sample.up_rate.has_value()) {
            up_rate_sum += static_cast<double>(*sample.up_rate);
            up_rate_n += 1;
            if (!out.up_rate_max.has_value() || *sample.up_rate > *out.up_rate_max) out.up_rate_max = sample.up_rate;
        }
    }
    if (dl_inc_known) out.dl_bytes = dl_bytes;
    if (up_inc_known) out.up_bytes = up_bytes;
    if (dl_rate_n > 0) out.dl_rate_avg = dl_rate_sum / static_cast<double>(dl_rate_n);
    if (up_rate_n > 0) out.up_rate_avg = up_rate_sum / static_cast<double>(up_rate_n);
    return out;
}

std::string local_date_string(double ts) {
    const std::tm tm = local_tm(ts);
    char buf[32];
    std::snprintf(buf, sizeof(buf), "%04d-%02d-%02d", tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday);
    return std::string(buf);
}

std::string limit_day_path(const std::string& data_dir, const std::string& date_str) {
    if (!is_valid_date_str(date_str)) throw std::invalid_argument("非法日期: " + date_str);
    return data_dir + "/qb-traffic-v4/limits/" + date_str + ".dat";
}

std::vector<LimitEvent> parse_limits_day_text(const std::string& text) {
    std::vector<LimitEvent> events;
    if (text.empty()) return events;
    std::vector<std::string> lines;
    std::size_t start = 0;
    while (start <= text.size()) {
        const auto pos = text.find('\n', start);
        if (pos == std::string::npos) {
            lines.push_back(text.substr(start));
            break;
        }
        lines.push_back(text.substr(start, pos - start));
        start = pos + 1;
    }
    // Torn tail: final line without '\n' is a crash residue and is discarded.
    if (!text.empty() && text.back() != '\n' && !lines.empty()) lines.pop_back();
    for (std::string line : lines) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        while (!line.empty() && std::isspace(static_cast<unsigned char>(line.front()))) line.erase(line.begin());
        while (!line.empty() && std::isspace(static_cast<unsigned char>(line.back()))) line.pop_back();
        if (line.empty() || line.front() == '#') continue;
        const auto p1 = line.find(',');
        const auto p2 = p1 == std::string::npos ? std::string::npos : line.find(',', p1 + 1);
        if (p1 == std::string::npos || p2 == std::string::npos || line.find(',', p2 + 1) != std::string::npos) continue;
        try {
            const auto ts_str = line.substr(0, p1);
            const auto up_str = line.substr(p1 + 1, p2 - p1 - 1);
            const auto down_str = line.substr(p2 + 1);
            std::size_t idx = 0;
            const long long ts = std::stoll(ts_str, &idx, 10);
            if (idx != ts_str.size()) continue;
            idx = 0;
            const long long up = std::stoll(up_str, &idx, 10);
            if (idx != up_str.size()) continue;
            idx = 0;
            const long long down = std::stoll(down_str, &idx, 10);
            if (idx != down_str.size()) continue;
            if (ts < 0 || up < 0 || down < 0) continue;
            events.push_back(LimitEvent{static_cast<double>(ts), up, down});
        } catch (...) {
            continue;
        }
    }
    return events;
}

std::vector<LimitEvent> read_limits_day(const std::string& data_dir, const std::string& date_str) {
    try {
        const auto path = limit_day_path(data_dir, date_str);
        if (!platform::file_exists(path)) return {};
        return parse_limits_day_text(platform::read_text_file(path));
    } catch (...) {
        return {};
    }
}

std::vector<contracts::TrafficLimitSegmentView> limits_for_window(
    const std::vector<LimitEvent>& events, double t0, double t1) {
    std::vector<contracts::TrafficLimitSegmentView> out;
    if (t1 <= t0) return out;
    std::vector<LimitEvent> sorted = events;
    std::stable_sort(sorted.begin(), sorted.end(),
                     [](const LimitEvent& a, const LimitEvent& b) { return a.ts < b.ts; });
    std::optional<std::pair<std::int64_t, std::int64_t>> pre;
    std::optional<std::pair<std::int64_t, std::int64_t>> dedup;
    for (const auto& event : sorted) {
        const auto val = std::make_pair(event.up, event.down);
        if (event.ts <= t0) {
            pre = val;
            dedup = val;
            continue;
        }
        if (event.ts >= t1) break;
        if (!dedup.has_value() || val != *dedup) {
            out.push_back(contracts::TrafficLimitSegmentView{event.ts, event.up, event.down});
        }
        dedup = val;
    }
    if (pre.has_value()) {
        out.insert(out.begin(),
                   contracts::TrafficLimitSegmentView{static_cast<double>(static_cast<std::int64_t>(t0)), pre->first,
                                                      pre->second});
    }
    return out;
}

std::vector<contracts::TrafficLimitSegmentView> read_limits_for_window(
    const std::string& data_dir, double t0, double t1) {
    if (data_dir.empty() || t1 <= t0) return {};
    std::vector<LimitEvent> events;
    const auto dir = std::filesystem::path(data_dir) / "qb-traffic-v4" / "limits";
    std::error_code ec;
    if (std::filesystem::exists(dir, ec) && std::filesystem::is_directory(dir, ec)) {
        for (const auto& entry : std::filesystem::directory_iterator(dir, ec)) {
            if (ec) break;
            if (!entry.is_regular_file(ec)) continue;
            if (entry.path().extension() != ".dat") continue;
            try {
                auto parsed = parse_limits_day_text(platform::read_text_file(entry.path().string()));
                events.insert(events.end(), parsed.begin(), parsed.end());
            } catch (...) {
            }
        }
    }
    return limits_for_window(events, t0, t1);
}

LimitStats compute_limit_stats(const std::vector<contracts::TrafficLimitSegmentView>& segments,
                               double t0, double t1) {
    LimitStats out;
    out.window_s = std::max(0.0, t1 - t0);
    if (t1 <= t0 || segments.empty()) return out;
    auto sorted = segments;
    std::stable_sort(sorted.begin(), sorted.end(),
                     [](const contracts::TrafficLimitSegmentView& a, const contracts::TrafficLimitSegmentView& b) {
                         return a.ts < b.ts;
                     });
    double up_num = 0.0;
    double down_num = 0.0;
    double up_den = 0.0;
    double down_den = 0.0;
    for (std::size_t i = 0; i < sorted.size(); ++i) {
        const double seg_start = std::max(t0, sorted[i].ts);
        const double seg_end = std::min(t1, i + 1 < sorted.size() ? sorted[i + 1].ts : t1);
        if (seg_end <= seg_start) continue;
        const double len = seg_end - seg_start;
        bool any = false;
        if (sorted[i].up.has_value()) {
            any = true;
            up_num += static_cast<double>(*sorted[i].up) * len;
            up_den += len;
            out.up_max = std::max(out.up_max, *sorted[i].up);
        }
        if (sorted[i].down.has_value()) {
            any = true;
            down_num += static_cast<double>(*sorted[i].down) * len;
            down_den += len;
            out.down_max = std::max(out.down_max, *sorted[i].down);
        }
        if (any) out.covered_s += len;
    }
    if (up_den > 0.0) out.up_avg = up_num / up_den;
    if (down_den > 0.0) out.down_avg = down_num / down_den;
    return out;
}

SpeedLimitRecorder::SpeedLimitRecorder(std::string data_dir) : data_dir_(std::move(data_dir)) {}

void SpeedLimitRecorder::observe(const TrafficServerState& server_state, double ts, bool dry_run) {
    if (data_dir_.empty() || dry_run) return;
    if (!server_state.up_rate_limit.has_value() || !server_state.dl_rate_limit.has_value()) return;
    const std::pair<std::int64_t, std::int64_t> cur{*server_state.up_rate_limit, *server_state.dl_rate_limit};
    const std::string date_str = local_date_string(ts);
    if (!bootstrapped_) {
        bootstrapped_ = true;
        const auto events = read_limits_day(data_dir_, date_str);
        if (!events.empty() && events.back().up == cur.first && events.back().down == cur.second) {
            last_ = cur;
            last_date_ = date_str;
            return;
        }
        if (append(date_str, ts, cur.first, cur.second)) {
            last_ = cur;
            last_date_ = date_str;
        }
        return;
    }
    if (!last_date_.has_value() || date_str != *last_date_) {
        if (last_.has_value() && append(date_str, ts, last_->first, last_->second)) {
            last_date_ = date_str;
        }
    }
    if (!last_.has_value() || cur != *last_) {
        if (append(date_str, ts, cur.first, cur.second)) {
            last_ = cur;
            last_date_ = date_str;
        }
    }
}

bool SpeedLimitRecorder::append(const std::string& date_str, double ts, std::int64_t up, std::int64_t down) {
    try {
        const std::string path = limit_day_path(data_dir_, date_str);
        platform::ensure_parent_directory(path);
        std::string prefix;
        if (platform::file_exists(path)) {
            std::ifstream existing(path, std::ios::binary);
            if (existing) {
                existing.seekg(0, std::ios::end);
                const auto size = existing.tellg();
                if (size > 0) {
                    existing.seekg(-1, std::ios::end);
                    char last = 0;
                    existing.get(last);
                    if (last != '\n') prefix = "\n";
                }
            }
        }
        std::ofstream out(path, std::ios::binary | std::ios::app);
        if (!out) {
            diagnostic_ = "限速历史追加失败: " + path;
            return false;
        }
        out << prefix << static_cast<long long>(ts) << ',' << static_cast<long long>(up) << ','
            << static_cast<long long>(down) << '\n';
        out.flush();
        if (!out.good()) {
            diagnostic_ = "限速历史写入失败: " + path;
            return false;
        }
        appended_events_ += 1;
        return true;
    } catch (const std::exception& e) {
        diagnostic_ = std::string("限速历史追加异常: ") + e.what();
        return false;
    }
}

Json serialize_traffic_state(const TrafficDurableState& state) {
    Json root = Json::object();
    root["version"] = 1;
    root["has_last_sample"] = state.has_last_sample;
    root["last_sample_ts"] = state.last_sample_ts;
    root["last_dl_total"] = opt_to_json(state.last_dl_total);
    root["last_up_total"] = opt_to_json(state.last_up_total);
    Json samples = Json::array();
    for (const auto& sample : state.samples) {
        // dl_session/up_session are deliberately not persisted (Python: 不落盘).
        Json row = Json::object();
        row["ts"] = sample.ts;
        row["dl_rate"] = opt_to_json(sample.dl_rate);
        row["up_rate"] = opt_to_json(sample.up_rate);
        row["dl_total"] = opt_to_json(sample.dl_total);
        row["up_total"] = opt_to_json(sample.up_total);
        row["dl_inc"] = opt_to_json(sample.dl_inc);
        row["up_inc"] = opt_to_json(sample.up_inc);
        row["dl_reset"] = sample.dl_reset;
        row["up_reset"] = sample.up_reset;
        samples.push_back(std::move(row));
    }
    root["samples"] = std::move(samples);
    return root;
}

TrafficLoadResult deserialize_traffic_state_text(const std::string& text) {
    TrafficLoadResult result;
    Json root;
    try {
        root = Json::parse(text);
    } catch (const std::exception& e) {
        result.status = TrafficLoadStatus::Corrupt;
        result.diagnostic = std::string("状态 JSON 解析失败: ") + e.what();
        return result;
    }
    if (!root.is_object()) {
        result.status = TrafficLoadStatus::Corrupt;
        result.diagnostic = "状态 JSON 根节点必须是对象";
        return result;
    }
    if (root.contains("version")) {
        if (!root.at("version").is_number_integer()) {
            result.status = TrafficLoadStatus::Corrupt;
            result.diagnostic = "状态 JSON version 非法";
            return result;
        }
        const auto version = root.at("version").get<std::int64_t>();
        if (version > 1) {
            result.status = TrafficLoadStatus::Corrupt;
            result.diagnostic = "不支持的状态 JSON 版本: " + std::to_string(version);
            return result;
        }
    }
    TrafficDurableState state;
    std::string diagnostic;
    bool malformed = false;
    if (root.contains("has_last_sample")) {
        if (!root.at("has_last_sample").is_boolean()) {
            result.status = TrafficLoadStatus::Corrupt;
            result.diagnostic = "状态 JSON has_last_sample 非法";
            return result;
        }
        state.has_last_sample = root.at("has_last_sample").get<bool>();
    }
    if (root.contains("last_sample_ts")) {
        if (!root.at("last_sample_ts").is_number()) {
            result.status = TrafficLoadStatus::Corrupt;
            result.diagnostic = "状态 JSON last_sample_ts 非法";
            return result;
        }
        state.last_sample_ts = root.at("last_sample_ts").get<double>();
        state.has_last_sample = true;
    }
    read_optional_i64(root, "last_dl_total", state.last_dl_total, malformed);
    read_optional_i64(root, "last_up_total", state.last_up_total, malformed);

    if (root.contains("samples")) {
        if (!root.at("samples").is_array()) {
            result.status = TrafficLoadStatus::Corrupt;
            result.diagnostic = "状态 JSON samples 必须是数组";
            return result;
        }
        std::size_t bad = 0;
        for (const auto& row : root.at("samples")) {
            if (!row.is_object() || !row.contains("ts") || !row.at("ts").is_number()) {
                ++bad;
                continue;
            }
            TrafficSamplePoint sample;
            sample.ts = row.at("ts").get<double>();
            if (!std::isfinite(sample.ts)) {
                ++bad;
                continue;
            }
            bool row_bad = false;
            read_optional_i64(row, "dl_rate", sample.dl_rate, row_bad);
            read_optional_i64(row, "up_rate", sample.up_rate, row_bad);
            read_optional_i64(row, "dl_total", sample.dl_total, row_bad);
            read_optional_i64(row, "up_total", sample.up_total, row_bad);
            read_optional_i64(row, "dl_inc", sample.dl_inc, row_bad);
            read_optional_i64(row, "up_inc", sample.up_inc, row_bad);
            if (row.contains("dl_reset") && row.at("dl_reset").is_boolean())
                sample.dl_reset = row.at("dl_reset").get<bool>();
            if (row.contains("up_reset") && row.at("up_reset").is_boolean())
                sample.up_reset = row.at("up_reset").get<bool>();
            if (row_bad) {
                ++bad;
                continue;
            }
            state.samples.push_back(std::move(sample));
        }
        append_bad_note(diagnostic, bad);
    }

    // Persisted rows are normalized: sort by timestamp, dedup exact ts keeping last occurrence.
    std::stable_sort(state.samples.begin(), state.samples.end(),
                     [](const TrafficSamplePoint& a, const TrafficSamplePoint& b) { return a.ts < b.ts; });
    std::vector<TrafficSamplePoint> deduped;
    std::size_t dupes = 0;
    for (const auto& sample : state.samples) {
        if (!deduped.empty() && deduped.back().ts == sample.ts) {
            deduped.back() = sample;
            ++dupes;
        } else {
            deduped.push_back(sample);
        }
    }
    state.samples = std::move(deduped);
    if (dupes > 0) {
        if (!diagnostic.empty()) diagnostic += "; ";
        diagnostic += "去重 " + std::to_string(dupes) + " 条重复时间戳样本";
    }
    if (!state.samples.empty()) {
        if (!state.has_last_sample) {
            state.has_last_sample = true;
            state.last_sample_ts = state.samples.back().ts;
        }
    }
    if (!state.has_last_sample) state.samples.clear();
    result.status = TrafficLoadStatus::Ok;
    result.state = std::move(state);
    result.diagnostic = std::move(diagnostic);
    return result;
}

TrafficServerState parse_server_state(const contracts::WebJson& server_state) {
    TrafficServerState out;
    if (!server_state.is_object()) return out;
    bool malformed = false;
    read_optional_i64(server_state, "dl_info_speed", out.dl_info_speed, malformed);
    read_optional_i64(server_state, "up_info_speed", out.up_info_speed, malformed);
    read_optional_i64(server_state, "alltime_dl", out.alltime_dl, malformed);
    read_optional_i64(server_state, "alltime_ul", out.alltime_ul, malformed);
    read_optional_i64(server_state, "dl_info_data", out.dl_info_data, malformed);
    read_optional_i64(server_state, "up_info_data", out.up_info_data, malformed);
    read_optional_i64(server_state, "up_rate_limit", out.up_rate_limit, malformed);
    read_optional_i64(server_state, "dl_rate_limit", out.dl_rate_limit, malformed);
    return out;
}

std::string traffic_state_file(const std::string& data_dir) {
    if (data_dir.empty()) return {};
    return data_dir + "/qb-traffic-v4/traffic_state.json";
}

TrafficLoadResult MemoryTrafficStateSlice::load() const {
    TrafficLoadResult result;
    result.status = load_status_;
    result.state = state_;
    result.diagnostic = diagnostic_;
    return result;
}

bool MemoryTrafficStateSlice::save(const TrafficDurableState& state, std::string* error) {
    if (save_fails_) {
        if (error) *error = "injected memory slice save failure";
        return false;
    }
    state_ = state;
    load_status_ = TrafficLoadStatus::Ok;
    has_saved_ = true;
    return true;
}

void MemoryTrafficStateSlice::set_load_status(TrafficLoadStatus status, std::string diagnostic) {
    load_status_ = status;
    diagnostic_ = std::move(diagnostic);
}

TrafficLoadResult JsonTrafficStateSlice::load() const {
    TrafficLoadResult result;
    if (path_.empty() || !platform::file_exists(path_)) {
        result.status = TrafficLoadStatus::Missing;
        return result;
    }
    try {
        const std::string text = platform::read_text_file(path_);
        return deserialize_traffic_state_text(text);
    } catch (const std::exception& e) {
        result.status = TrafficLoadStatus::Corrupt;
        result.diagnostic = std::string("读取状态文件失败: ") + e.what();
        return result;
    }
}

bool JsonTrafficStateSlice::save(const TrafficDurableState& state, std::string* error) {
    try {
        const std::string payload = serialize_traffic_state(state).dump(2) + "\n";
        platform::atomic_write_file(path_, payload);
        return true;
    } catch (const std::exception& e) {
        if (error) *error = e.what();
        return false;
    }
}

}  // namespace auto_qb::traffic_monitor