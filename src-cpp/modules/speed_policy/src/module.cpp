#include "auto_qb/speed_policy/module.hpp"

#include <algorithm>
#include <cctype>
#include <chrono>
#include <cstdio>
#include <ctime>
#include <exception>
#include <limits>
#include <map>
#include <nlohmann/json.hpp>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace auto_qb::speed_policy {

using Json = nlohmann::ordered_json;
using contracts::TrafficHistoryRowView;

namespace {

constexpr double kManualReminderIntervalSeconds = 3600.0;
constexpr int kStateKeepDays = 7;

std::string trim_copy(std::string value) {
    auto is_space = [](unsigned char c) {
        return c == ' ' || c == '\t' || c == '\r' || c == '\n';
    };
    while (!value.empty() && is_space(static_cast<unsigned char>(value.front()))) value.erase(value.begin());
    while (!value.empty() && is_space(static_cast<unsigned char>(value.back()))) value.pop_back();
    return value;
}

bool parse_iso_date(const std::string& value, int& year, int& month, int& day) {
    if (value.size() != 10 || value[4] != '-' || value[7] != '-') return false;
    year = month = day = 0;
    if (std::sscanf(value.c_str(), "%d-%d-%d", &year, &month, &day) != 3) return false;
    if (year < 1970 || year > 9999 || month < 1 || month > 12 || day < 1 || day > 31) return false;
    const auto ymd = std::chrono::year_month_day{
        std::chrono::year{year}, std::chrono::month{static_cast<unsigned>(month)},
        std::chrono::day{static_cast<unsigned>(day)}};
    return ymd.ok();
}

std::string format_iso_date(const std::chrono::year_month_day& ymd) {
    char buffer[16]{};
    std::snprintf(buffer, sizeof(buffer), "%04d-%02u-%02u", static_cast<int>(ymd.year()),
                  static_cast<unsigned>(ymd.month()), static_cast<unsigned>(ymd.day()));
    return buffer;
}

std::int64_t normalize_non_negative_bytes(std::int64_t bytes) {
    return bytes < 0 ? 0 : bytes;
}

std::int64_t kib_to_bytes_impl(int kib) {
    return kib <= 0 ? 0 : static_cast<std::int64_t>(kib) * 1024;
}

int bytes_to_kib_floor(std::int64_t bytes_per_second) {
    const std::int64_t value = normalize_non_negative_bytes(bytes_per_second);
    return static_cast<int>(value / 1024);
}

}  // namespace

std::string normalize_period(const std::string& raw_period) {
    std::string value = trim_copy(raw_period);
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
    if (value == "DAY" || value == "D" || value == "1D") return "day";
    if (value == "MONTH") return "month";
    if (value.size() >= 2 && value.back() == 'D') {
        const std::string digits = value.substr(0, value.size() - 1);
        bool all_digits = !digits.empty();
        for (char c : digits) {
            if (!std::isdigit(static_cast<unsigned char>(c))) all_digits = false;
        }
        if (all_digits) {
            try {
                const auto n = std::stoll(digits);
                if (n >= 1) return std::to_string(n) + "D";
            } catch (...) {
            }
        }
    }
    return {};
}

std::optional<std::int64_t> curve_speed_bytes(const std::vector<SpeedCurvePointView>& points,
                                              std::int64_t traffic_bytes) {
    if (points.empty()) return std::nullopt;
    for (const auto& point : points) {
        if (traffic_bytes < point.threshold_bytes) return point.speed_bytes_per_second;
    }
    return points.back().speed_bytes_per_second;
}

std::optional<int> bytes_to_kib(std::int64_t bytes_per_second) {
    if (bytes_per_second <= 0) return 0;
    // Half-up rounding: a slightly stricter target when converting bytes/s to KiB/s.
    return static_cast<int>((bytes_per_second + 512) / 1024);
}

std::int64_t kib_to_bytes(int kib_per_second) {
    return kib_to_bytes_impl(kib_per_second);
}

bool is_manual_speed_limit_kib(int kib_per_second) {
    // Python's predicate is bytes > 0 and (bytes // 1024) odd.
    return kib_per_second > 0 && (kib_per_second & 1) == 1;
}

std::int64_t aggregate_period_traffic(const TrafficSnapshotView& snapshot,
                                     const std::string& period,
                                     const std::string& today) {
    if (period == "month") {
        if (today.size() < 7) return 0;
        const std::string prefix = today.substr(0, 7);
        std::int64_t total = 0;
        bool found_today = false;
        for (const auto& row : snapshot.history) {
            if (row.date.size() >= 7 && row.date.compare(0, 7, prefix) == 0) {
                total += row.up + row.down;
                if (row.date == today) found_today = true;
            }
        }
        if (!found_today && snapshot.date == today) {
            total += snapshot.day_up + snapshot.day_down;
        }
        return total;
    }

    std::string start = today;
    if (period != "day") {
        if (period.size() < 2 || period.back() != 'D') return 0;
        try {
            const auto days = std::stoll(period.substr(0, period.size() - 1));
            if (days <= 0) return 0;
            start = date_days_ago(today, static_cast<int>(days - 1));
        } catch (...) {
            return 0;
        }
    }

    std::int64_t total = 0;
    bool found_today = false;
    for (const auto& row : snapshot.history) {
        int y = 0, m = 0, d = 0;
        if (!parse_iso_date(row.date, y, m, d)) continue;
        if (row.date < start || row.date > today) continue;
        total += row.up + row.down;
        if (row.date == today) found_today = true;
    }

    // The current daily sample can be published through day_* even when the
    // immutable history has not yet rolled that row into its vector. This applies
    // to every window containing today (day, N days, and month).
    if (!found_today && snapshot.date == today) {
        total += snapshot.day_up + snapshot.day_down;
    }
    return total;
}

std::string current_local_date(double epoch_seconds) {
    const std::time_t now = epoch_seconds > 0.0
                                ? static_cast<std::time_t>(epoch_seconds)
                                : std::time(nullptr);
    std::tm calendar{};
#ifdef _WIN32
    localtime_s(&calendar, &now);
#else
    localtime_r(&now, &calendar);
#endif
    char buffer[16]{};
    std::strftime(buffer, sizeof(buffer), "%Y-%m-%d", &calendar);
    return buffer;
}

std::string date_days_ago(const std::string& date, int days) {
    int y = 0, m = 0, d = 0;
    if (!parse_iso_date(date, y, m, d)) return date;
    const auto ymd = std::chrono::year_month_day{
        std::chrono::year{y}, std::chrono::month{static_cast<unsigned>(m)},
        std::chrono::day{static_cast<unsigned>(d)}};
    if (!ymd.ok()) return date;
    const auto days_since_epoch = std::chrono::sys_days{ymd} - std::chrono::days{days};
    return format_iso_date(std::chrono::year_month_day{days_since_epoch});
}

SpeedCurveState prune_speed_curve_state(SpeedCurveState state, const std::string& today,
                                        int keep_days) {
    if (keep_days < 1) keep_days = 1;
    const std::string cutoff = date_days_ago(today, keep_days);
    for (auto it = state.days.begin(); it != state.days.end();) {
        int y = 0, m = 0, d = 0;
        if (!parse_iso_date(it->first, y, m, d) || it->first < cutoff) {
            it = state.days.erase(it);
        } else {
            ++it;
        }
    }
    return state;
}

std::string serialize_speed_curve_state(const SpeedCurveState& state) {
    Json root = Json::object();
    for (const auto& [date, day] : state.days) {
        Json item = Json::object();
        item["upload_kib"] = day.upload_kib.has_value() ? Json(*day.upload_kib) : Json(nullptr);
        item["download_kib"] = day.download_kib.has_value() ? Json(*day.download_kib) : Json(nullptr);
        item["dry_run"] = day.dry_run;
        root[date] = std::move(item);
    }
    return root.dump(2) + "\n";
}

SpeedCurveState parse_speed_curve_state(const std::string& json_text,
                                        std::vector<std::string>* errors) {
    SpeedCurveState state;
    Json root;
    try {
        root = Json::parse(json_text);
    } catch (const std::exception& e) {
        if (errors) errors->push_back(std::string("speed_limit_curve JSON 解析失败: ") + e.what());
        return state;
    }
    if (!root.is_object()) {
        if (errors) errors->push_back("speed_limit_curve 必须是日期映射对象");
        return state;
    }

    for (auto it = root.begin(); it != root.end(); ++it) {
        int y = 0, m = 0, d = 0;
        if (!parse_iso_date(it.key(), y, m, d)) {
            if (errors) errors->push_back("speed_limit_curve 非法日期键: " + it.key());
            continue;
        }
        if (!it.value().is_object()) {
            if (errors) errors->push_back("speed_limit_curve." + it.key() + " 必须是对象");
            continue;
        }
        const Json& item = it.value();
        SpeedCurveDayState day;
        auto read_optional_int = [&](const char* key, std::optional<int>& target) {
            if (!item.contains(key) || item.at(key).is_null()) {
                target.reset();
                return;
            }
            const Json& value = item.at(key);
            if (value.is_boolean() || !value.is_number_integer()) {
                if (errors) errors->push_back(std::string("speed_limit_curve.") + it.key() + "." +
                                              key + " 必须是整数或 null");
                return;
            }
            const auto number = value.get<std::int64_t>();
            if (number < 0 || number > std::numeric_limits<int>::max()) {
                if (errors) errors->push_back(std::string("speed_limit_curve.") + it.key() + "." +
                                              key + " 超出 int 范围");
                return;
            }
            target = static_cast<int>(number);
        };
        read_optional_int("upload_kib", day.upload_kib);
        read_optional_int("download_kib", day.download_kib);
        if (item.contains("dry_run") && item.at("dry_run").is_boolean()) {
            day.dry_run = item.at("dry_run").get<bool>();
        }
        state.days[it.key()] = std::move(day);
    }
    return state;
}

ConfigApplyResult validate_speed_policy_config(const SpeedPolicyConfigView& config) {
    ConfigApplyResult result;
    if (config.interval_seconds != 0.0 && config.interval_seconds <= 0.0) {
        result.errors.push_back("config.global_speed_limit_curve.interval 须为正数");
    }
    // enabled=false only gates runtime evaluation. Structural validation must still
    // run so hot reload cannot persist an invalid disabled policy.
    if (config.curves.empty()) {
        result.errors.push_back("config.global_speed_limit_curve.curves 必须是非空列表");
        return result;
    }

    std::set<std::string> periods;
    for (std::size_t i = 0; i < config.curves.size(); ++i) {
        const auto& curve = config.curves[i];
        const std::string where = "config.global_speed_limit_curve.curves[" + std::to_string(i) + "].curve";
        const std::string period = normalize_period(curve.period);
        if (period.empty()) {
            result.errors.push_back(where + ".period 无效(支持 day/month/Nd)");
        } else if (!periods.insert(period).second) {
            result.errors.push_back(where + ".period 重复: " + period);
        }
        if (!curve.upload_points.has_value() && !curve.download_points.has_value()) {
            result.errors.push_back(where + " 需配置 upload_curve 和/或 download_curve");
        }
        auto validate_points = [&](const std::optional<std::vector<SpeedCurvePointView>>& points,
                                  const char* field) {
            if (!points.has_value()) return;
            if (points->empty()) {
                result.errors.push_back(where + "." + field + " 必须是非空列表");
                return;
            }
            std::int64_t previous = -1;
            for (std::size_t j = 0; j < points->size(); ++j) {
                const auto& point = (*points)[j];
                if (point.threshold_bytes <= 0) {
                    result.errors.push_back(where + "." + field + "[" + std::to_string(j) +
                                             "].threshold 必须大于 0");
                } else if (point.threshold_bytes <= previous) {
                    result.errors.push_back(where + "." + field + "[" + std::to_string(j) +
                                             "].threshold 必须严格递增");
                }
                previous = point.threshold_bytes;
                if (point.speed_bytes_per_second < 0) {
                    result.errors.push_back(where + "." + field + "[" + std::to_string(j) +
                                             "].speed 不能为负");
                }
            }
        };
        validate_points(curve.upload_points, "upload_curve");
        validate_points(curve.download_points, "download_curve");
    }
    result.ok = result.errors.empty();
    return result;
}

ConfigApplyResult validate_traffic_source_config(const contracts::TrafficSourceConfigView& config) {
    ConfigApplyResult result;
    if (config.refresh_interval < 10.0 || config.refresh_interval > 3600.0) {
        result.errors.push_back("config.traffic_source.refresh_interval 须在 10s-3600s 之间");
    }
    if (config.provider != "traffic_monitor" && config.provider != "global_traffic_monitor" &&
        config.provider != "global_traffic_monitor_cpp") {
        result.errors.push_back("config.traffic_source.provider 仅支持 "
                                "traffic_monitor/global_traffic_monitor/global_traffic_monitor_cpp");
    }
    if (config.enabled && config.provider == "traffic_monitor" &&
        trim_copy(config.traffic_monitor.dat_path).empty()) {
        result.errors.push_back("config.traffic_source.traffic_monitor.dat_path "
                                "在数据源启用且使用 traffic_monitor 时不能为空");
    }
    result.ok = result.errors.empty();
    return result;
}

SpeedPolicyResult evaluate_speed_curve(const SpeedPolicyConfigView& config,
                                      const TrafficSnapshotView& snapshot,
                                      const std::string& today,
                                      const GlobalSpeedLimits* current,
                                      bool dry_run) {
    SpeedPolicyResult result;
    result.date = today;
    result.dry_run = dry_run;

    if (!config.enabled) {
        result.status = "disabled";
        return result;
    }
    if (config.curves.empty()) {
        result.status = "disabled";
        result.error = "speed curve configuration has no periods";
        return result;
    }

    std::vector<std::int64_t> upload_speeds;
    std::vector<std::int64_t> download_speeds;
    for (const auto& curve : config.curves) {
        const std::string period = normalize_period(curve.period);
        SpeedPeriodTraffic stats;
        stats.period = period;
        stats.upload_bytes = aggregate_period_traffic(snapshot, period, today);
        stats.download_bytes = aggregate_period_traffic(snapshot, period, today);
        result.period_traffic.push_back(stats);
        if (curve.upload_points.has_value()) {
            const auto speed = curve_speed_bytes(*curve.upload_points, stats.upload_bytes);
            if (speed.has_value()) upload_speeds.push_back(*speed);
        }
        if (curve.download_points.has_value()) {
            const auto speed = curve_speed_bytes(*curve.download_points, stats.download_bytes);
            if (speed.has_value()) download_speeds.push_back(*speed);
        }
    }

    auto merge = [](const std::vector<std::int64_t>& speeds) -> std::optional<std::int64_t> {
        if (speeds.empty()) return std::nullopt;
        std::optional<std::int64_t> strictest;
        for (const auto value : speeds) {
            if (value > 0 && (!strictest.has_value() || value < *strictest)) strictest = value;
        }
        return strictest.value_or(0);
    };

    const auto upload_bytes = merge(upload_speeds);
    const auto download_bytes = merge(download_speeds);
    result.upload_target_kib = upload_bytes.has_value() ? bytes_to_kib(*upload_bytes) : std::nullopt;
    result.download_target_kib =
        download_bytes.has_value() ? bytes_to_kib(*download_bytes) : std::nullopt;
    if (!result.period_traffic.empty()) {
        result.period = result.period_traffic.front().period;
        result.traffic_bytes = result.period_traffic.front().upload_bytes +
                               result.period_traffic.front().download_bytes;
    }

    if (dry_run) {
        result.status = "dry_run";
        if (result.upload_target_kib.has_value()) {
            SpeedDirectionResult dir;
            dir.direction = "upload";
            dir.target_kib = result.upload_target_kib;
            dir.managed = true;
            dir.dry_run = true;
            result.directions.push_back(dir);
        }
        if (result.download_target_kib.has_value()) {
            SpeedDirectionResult dir;
            dir.direction = "download";
            dir.target_kib = result.download_target_kib;
            dir.managed = true;
            dir.dry_run = true;
            result.directions.push_back(dir);
        }
        return result;
    }

    if (current == nullptr) {
        result.status = "error";
        result.error = "qB current global speed limit read is unavailable";
        return result;
    }

    const int upload_current = bytes_to_kib_floor(current->upload_bytes_per_second.value_or(0));
    const int download_current =
        bytes_to_kib_floor(current->download_bytes_per_second.value_or(0));

    auto add_direction = [&](const std::string& direction, int current_kib,
                              const std::optional<int>& target_kib) {
        if (!target_kib.has_value()) return;
        SpeedDirectionResult dir;
        dir.direction = direction;
        dir.managed = true;
        dir.target_kib = target_kib;
        dir.current_kib = current_kib;
        dir.actual_kib = current_kib;

        if (is_manual_speed_limit_kib(current_kib)) {
            dir.manual_protected = true;
            result.manual_skipped = true;
            SpeedLimitReasonView reason;
            reason.direction = direction;
            reason.code = "manual";
            reason.message = direction == "upload"
                                ? "上传限速为奇数 KiB/s，疑似手动设置，本轮不覆盖"
                                : "下载限速为奇数 KiB/s，疑似手动设置，本轮不覆盖";
            result.reasons.push_back(reason);
        } else if (current_kib == *target_kib) {
            dir.idempotent = true;
        }
        result.directions.push_back(std::move(dir));
    };

    add_direction("upload", upload_current, result.upload_target_kib);
    add_direction("download", download_current, result.download_target_kib);
    result.status = "ok";
    return result;
}

SpeedPolicyModule::SpeedPolicyModule(
    std::shared_ptr<const contracts::ConfigView> config, TrafficSnapshotPort& traffic,
    WriteActionsPort& write_actions, SpeedLimitReadPort* speed_reader)
    : config_(std::move(config)),
      traffic_(traffic),
      writes_(write_actions),
      reader_(speed_reader) {
    if (config_ && config_->speed_policy.has_value()) {
        state_ = {};
    }
}

void SpeedPolicyModule::configure(std::shared_ptr<const contracts::ConfigView> config) {
    config_ = std::move(config);
    next_run_at_ = 0.0;
}

ConfigApplyResult SpeedPolicyModule::apply_config(
    std::shared_ptr<const contracts::ConfigView> config) {
    if (!config) {
        ConfigApplyResult result;
        result.ok = false;
        result.errors.push_back("speed_policy hot reload rejected empty configuration");
        return result;
    }

    ConfigApplyResult speed_result;
    if (config->speed_policy.has_value()) {
        speed_result = validate_speed_policy_config(*config->speed_policy);
    }
    const auto source_result = validate_traffic_source_config(config->traffic_source);
    ConfigApplyResult combined;
    combined.errors.insert(combined.errors.end(), speed_result.errors.begin(),
                           speed_result.errors.end());
    combined.errors.insert(combined.errors.end(), source_result.errors.begin(),
                           source_result.errors.end());
    combined.ok = combined.errors.empty();
    if (!combined.ok) return combined;

    configure(std::move(config));
    return combined;
}

void SpeedPolicyModule::set_clock(std::function<double()> clock) {
    clock_ = std::move(clock);
}

void SpeedPolicyModule::set_state_slice(SpeedCurveStateSlice& state_slice) {
    state_slice_ = &state_slice;
    state_ = state_slice.get();
}

void SpeedPolicyModule::set_dry_run(bool dry_run) {
    dry_run_ = dry_run;
}

void SpeedPolicyModule::start() {
    running_ = true;
    next_run_at_ = 0.0;
}

void SpeedPolicyModule::stop() {
    running_ = false;
    // Stopping only gates this module's writes. It never calls traffic_monitor
    // lifecycle/control methods, so sampling and history persistence continue.
}

bool SpeedPolicyModule::enabled() const {
    return config_ && config_->speed_policy.has_value() && config_->speed_policy->enabled;
}

double SpeedPolicyModule::interval_seconds() const {
    if (config_ && config_->speed_policy.has_value() &&
        config_->speed_policy->interval_seconds > 0.0) {
        return config_->speed_policy->interval_seconds;
    }
    if (config_ && config_->runtime && config_->runtime->interval > 0.0) {
        return config_->runtime->interval;
    }
    return 60.0;
}

bool SpeedPolicyModule::due(double now) const {
    if (!has_run_) return true;
    return now >= next_run_at_;
}

void SpeedPolicyModule::mark_due(double now) {
    has_run_ = true;
    next_run_at_ = now + interval_seconds();
}

void SpeedPolicyModule::clear_manual(const std::string& direction) {
    manual_.erase(direction);
}

void SpeedPolicyModule::remember_manual(SpeedPolicyResult& result,
                                         const std::string& direction, int kib, double now) {
    auto it = manual_.find(direction);
    bool due = false;
    if (it == manual_.end() || it->second.kib != kib ||
        now - it->second.last_emitted >= kManualReminderIntervalSeconds) {
        due = true;
        manual_[direction] = ManualReminder{kib, now};
    }
    for (auto& dir : result.directions) {
        if (dir.direction == direction && dir.manual_protected) {
            dir.manual_reminder_due = due;
        }
    }
}

void SpeedPolicyModule::publish(const SpeedPolicyResult& result) {
    SpeedCurveLimitView view;
    view.ts = 0.0;
    view.date = result.date;
    view.state = result.status;
    view.upload_kib = result.upload_target_kib;
    view.download_kib = result.download_target_kib;
    view.actual_upload_kib = result.upload_actual_kib;
    view.actual_download_kib = result.download_actual_kib;
    view.wrote = result.wrote;
    view.dry_run = result.dry_run;
    view.state_saved = result.state_saved;
    view.error = result.error;
    view.reasons = result.reasons;
    if (auto snapshot = traffic_.snapshot()) view.ts = snapshot->ts;
    traffic_.publish_speed_curve(view);
    last_view_ = std::move(view);
}

bool SpeedPolicyModule::save_state(SpeedPolicyResult& result,
                                   const std::string& date, bool dry_run) {
    if (dry_run || date.empty()) return false;

    SpeedCurveState next = prune_speed_curve_state(state_, date, kStateKeepDays);
    SpeedCurveDayState day;
    day.upload_kib = result.upload_target_kib;
    day.download_kib = result.download_target_kib;
    day.dry_run = false;
    next.days[date] = std::move(day);

    if (state_slice_) {
        std::string error;
        if (!state_slice_->save(next, &error)) {
            result.error = "speed_limit_curve state save failed: " + error;
            result.state_saved = false;
            return false;
        }
    }
    state_ = std::move(next);
    result.state_saved = true;
    return true;
}

SpeedPolicyResult SpeedPolicyModule::handle_tick(double now, bool dry_run_override) {
    if (now <= 0.0 && clock_) now = clock_();
    if (now <= 0.0) now = static_cast<double>(std::time(nullptr));
    const bool dry_run = dry_run_ || dry_run_override;

    SpeedPolicyResult result;
    result.date = current_local_date(now);
    result.dry_run = dry_run;

    if (!running_) {
        result.status = "stopped";
        result.error = "speed_policy is stopped";
        last_result_ = result;
        publish(result);
        mark_due(now);
        return result;
    }

    // Source disable is owned by traffic_monitor. It has precedence over the
    // speed policy's missing/disabled states: update scheduling memory but do
    // not publish a competing speed_curve segment or read a stale snapshot.
    if (!config_ || !config_->traffic_source.enabled) {
        result.status = "source_disabled";
        result.error = "traffic_source.enabled=false";
        last_result_ = result;
        mark_due(now);
        return result;
    }
    if (!config_->speed_policy.has_value()) {
        result.status = "disabled";
        last_result_ = result;
        publish(result);
        mark_due(now);
        return result;
    }
    if (!config_->speed_policy->enabled) {
        result.status = "disabled";
        last_result_ = result;
        publish(result);
        mark_due(now);
        return result;
    }

    const auto snapshot_opt = traffic_.snapshot();
    if (!snapshot_opt.has_value()) {
        result.status = "stale";
        result.error = "traffic snapshot is unavailable";
        SpeedLimitReasonView reason;
        reason.code = "source_missing";
        reason.message = "流量来源尚未发布快照";
        result.reasons.push_back(reason);
        last_result_ = result;
        publish(result);
        mark_due(now);
        return result;
    }

    const TrafficSnapshotView& snapshot = *snapshot_opt;
    if (snapshot.source_state == "off") {
        result.status = "stale";
        result.date = !snapshot.date.empty() ? snapshot.date : result.date;
        result.error = snapshot.diagnostic.empty() ? "traffic source is off" : snapshot.diagnostic;
        SpeedLimitReasonView reason;
        reason.code = "source_unavailable";
        reason.message = result.error;
        result.reasons.push_back(reason);
        last_result_ = result;
        publish(result);
        mark_due(now);
        return result;
    }
    if (snapshot.source_state == "stale" || snapshot.state == "stale") {
        result.status = "stale";
        result.date = !snapshot.date.empty() ? snapshot.date : result.date;
        result.error = snapshot.diagnostic.empty() ? "traffic source is stale" : snapshot.diagnostic;
        SpeedLimitReasonView reason;
        reason.code = "source_stale";
        reason.message = result.error;
        result.reasons.push_back(reason);
        last_result_ = result;
        publish(result);
        mark_due(now);
        return result;
    }

    const std::string today = !snapshot.date.empty() ? snapshot.date : result.date;
    result.date = today;

    if (dry_run) {
        result = evaluate_speed_curve(*config_->speed_policy, snapshot, today, nullptr, true);
        result.dry_run = true;
        last_result_ = result;
        publish(result);
        mark_due(now);
        return result;
    }

    std::optional<GlobalSpeedLimits> current;
    if (reader_) {
        try {
            current = reader_->global_speed_limits();
        } catch (const std::exception& e) {
            result.status = "error";
            result.error = std::string("读取 qB 全局限速失败: ") + e.what();
            last_result_ = result;
            publish(result);
            mark_due(now);
            return result;
        }
    }
    if (!current.has_value()) {
        result.status = "error";
        result.error = "qB global speed limit read returned no value";
        last_result_ = result;
        publish(result);
        mark_due(now);
        return result;
    }

    result = evaluate_speed_curve(*config_->speed_policy, snapshot, today, &*current, false);
    result.dry_run = false;

    // Preserve the pre-write readback when the post-write read fails. Successful
    // readback below overwrites these values with qB's actual post-write state.
    result.upload_actual_kib =
        bytes_to_kib_floor(current->upload_bytes_per_second.value_or(0));
    result.download_actual_kib =
        bytes_to_kib_floor(current->download_bytes_per_second.value_or(0));

    for (const auto& dir : result.directions) {
        if (dir.manual_protected) {
            remember_manual(result, dir.direction, *dir.current_kib, now);
        } else {
            clear_manual(dir.direction);
        }
    }

    GlobalSpeedWriteRequest write_request;
    bool has_write = false;
    for (const auto& dir : result.directions) {
        if (dir.manual_protected || dir.idempotent || !dir.target_kib.has_value()) continue;
        has_write = true;
        if (dir.direction == "upload") {
            write_request.upload_kib_per_second = *dir.target_kib;
        } else if (dir.direction == "download") {
            write_request.download_kib_per_second = *dir.target_kib;
        }
    }

    if (has_write) {
        WriteReceipt receipt;
        try {
            receipt = writes_.set_global_speed_limits(write_request, false);
        } catch (const std::exception& e) {
            receipt.status = "error";
            receipt.action = "set_global_speed_limits";
            receipt.detail = e.what();
        }
        if (receipt.status != "ok") {
            result.status = "error";
            result.error = receipt.detail.empty() ? "qB global speed write failed" : receipt.detail;
            for (auto& dir : result.directions) {
                if (!dir.manual_protected && !dir.idempotent) dir.receipt = receipt;
            }
            last_result_ = result;
            publish(result);
            mark_due(now);
            return result;
        }

        result.wrote = true;
        for (auto& dir : result.directions) {
            if (!dir.manual_protected && !dir.idempotent && dir.target_kib.has_value()) {
                dir.written = true;
                dir.receipt = receipt;
            }
        }

        try {
            const auto actual = reader_ ? reader_->global_speed_limits() : std::nullopt;
            if (actual.has_value()) {
                result.upload_actual_kib =
                    bytes_to_kib_floor(actual->upload_bytes_per_second.value_or(0));
                result.download_actual_kib =
                    bytes_to_kib_floor(actual->download_bytes_per_second.value_or(0));
                for (auto& dir : result.directions) {
                    dir.actual_kib = dir.direction == "upload"
                                         ? result.upload_actual_kib
                                         : result.download_actual_kib;
                }
            }
        } catch (const std::exception& e) {
            SpeedLimitReasonView reason;
            reason.direction = "";
            reason.code = "read_failed";
            reason.message = std::string("回读实际限速失败: ") + e.what();
            result.reasons.push_back(reason);
        }
    } else {
        result.upload_actual_kib =
            bytes_to_kib_floor(current->upload_bytes_per_second.value_or(0));
        result.download_actual_kib =
            bytes_to_kib_floor(current->download_bytes_per_second.value_or(0));
        for (auto& dir : result.directions) {
            dir.actual_kib = dir.direction == "upload"
                                 ? result.upload_actual_kib
                                 : result.download_actual_kib;
        }
    }

    if (!save_state(result, today, false)) {
        result.status = "error";
        last_result_ = result;
        publish(result);
        mark_due(now);
        return result;
    }

    last_result_ = result;
    publish(result);
    mark_due(now);
    return result;
}

}  // namespace auto_qb::speed_policy
