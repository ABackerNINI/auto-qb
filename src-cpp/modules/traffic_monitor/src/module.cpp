#include "auto_qb/traffic_monitor/module.hpp"

#include <algorithm>
#include <cmath>
#include <ctime>
#include <limits>
#include <map>
#include <utility>

namespace auto_qb::traffic_monitor {

namespace {

constexpr std::size_t kExecutionHistoryCap = 200;

double configured_main_tick(const std::shared_ptr<const contracts::ConfigView>& config) {
    if (config && config->runtime) return config->runtime->main_tick;
    return 2.0;
}

}  // namespace

TrafficMonitorModule::TrafficMonitorModule()
    : owned_memory_slice_(std::make_unique<MemoryTrafficStateSlice>()) {
    state_slice_ = owned_memory_slice_.get();
    limit_recorder_ = SpeedLimitRecorder();
}

TrafficMonitorModule::TrafficMonitorModule(std::shared_ptr<const contracts::ConfigView> config,
                                           std::string data_dir)
    : owned_memory_slice_(std::make_unique<MemoryTrafficStateSlice>()) {
    state_slice_ = owned_memory_slice_.get();
    if (!data_dir.empty()) set_data_dir(std::move(data_dir));
    configure(std::move(config));
}

void TrafficMonitorModule::configure(std::shared_ptr<const contracts::ConfigView> config) {
    config_ = std::move(config);
    traffic_config_ = contracts::QbTrafficConfigView{};
    if (config_ && config_->qb_traffic.has_value()) {
        traffic_config_ = *config_->qb_traffic;
    }
    enabled_ = traffic_config_.enabled && config_ != nullptr;
    const double main_tick = configured_main_tick(config_);
    if (traffic_config_.sample_interval_multiplier < 1 || !(main_tick > 0.0) || !std::isfinite(main_tick)) {
        sample_interval_ = kDefaultSampleIntervalS;
    } else {
        const double effective = effective_sample_interval(traffic_config_.sample_interval_multiplier, main_tick);
        sample_interval_ = std::clamp(effective, 0.001, kMaxSampleIntervalS);
    }
    if (data_dir_.empty() && config_ && config_->runtime && !config_->runtime->data_dir.empty()) {
        set_data_dir(config_->runtime->data_dir);
    }
    snapshot_.reset();
    speed_curve_ = contracts::SpeedCurveLimitView{};
    limit_state_ = "disabled";
    next_due_.reset();
    last_flush_ts_ = 0.0;
    has_flushed_ = false;
    persisted_samples_ = 0;
    state_ = TrafficDurableState{};
    diagnostic_.clear();
    if (enabled_) {
        restore();
    } else {
        record({0.0, "configure", "disabled", false, false, 0, "qb_traffic 未启用: 零建目录零写"});
    }
}

void TrafficMonitorModule::set_data_dir(std::string data_dir) {
    data_dir_ = std::move(data_dir);
    limit_recorder_ = SpeedLimitRecorder(data_dir_);
}

void TrafficMonitorModule::set_state_slice(TrafficStateSlice* slice) {
    state_slice_ = slice ? slice : owned_memory_slice_.get();
}

TrafficLoadResult TrafficMonitorModule::restore() {
    TrafficLoadResult result;
    if (!state_slice_) state_slice_ = owned_memory_slice_.get();
    result = state_slice_->load();
    if (result.status == TrafficLoadStatus::Ok) {
        state_ = std::move(result.state);
        sync_totals_from_samples();
        if (state_.has_last_sample) {
            next_due_ = state_.last_sample_ts + sample_interval_;
            last_flush_ts_ = state_.last_sample_ts;
            has_flushed_ = true;
            prune_samples(state_.last_sample_ts);
        } else {
            next_due_.reset();
            has_flushed_ = false;
        }
        persisted_samples_ = state_.samples.size();
        diagnostic_ = result.diagnostic;
        record({state_.has_last_sample ? state_.last_sample_ts : 0.0, "restore", "ok", false, false, state_.samples.size(),
                result.diagnostic});
    } else if (result.status == TrafficLoadStatus::Missing) {
        state_ = TrafficDurableState{};
        next_due_.reset();
        persisted_samples_ = 0;
        diagnostic_.clear();
        record({0.0, "restore", "missing", false, false, 0, "状态文件不存在"});
    } else {
        state_ = TrafficDurableState{};
        next_due_.reset();
        persisted_samples_ = 0;
        diagnostic_ = result.diagnostic;
        record({0.0, "restore", "corrupt", false, false, 0, result.diagnostic});
    }
    return result;
}

void TrafficMonitorModule::sync_totals_from_samples() {
    if (state_.samples.empty()) return;
    if (!state_.has_last_sample) {
        state_.has_last_sample = true;
        state_.last_sample_ts = state_.samples.back().ts;
    } else {
        state_.last_sample_ts = std::max(state_.last_sample_ts, state_.samples.back().ts);
    }
    if (!state_.last_dl_total.has_value()) {
        for (auto it = state_.samples.rbegin(); it != state_.samples.rend(); ++it) {
            if (it->dl_total.has_value()) {
                state_.last_dl_total = it->dl_total;
                break;
            }
        }
    }
    if (!state_.last_up_total.has_value()) {
        for (auto it = state_.samples.rbegin(); it != state_.samples.rend(); ++it) {
            if (it->up_total.has_value()) {
                state_.last_up_total = it->up_total;
                break;
            }
        }
    }
}

void TrafficMonitorModule::prune_samples(double now) {
    if (!(traffic_config_.raw_window > 0.0)) return;
    const double cutoff = now - traffic_config_.raw_window;
    if (cutoff <= 0.0) return;
    auto it = std::remove_if(state_.samples.begin(), state_.samples.end(),
                             [&](const TrafficSamplePoint& sample) { return sample.ts < cutoff; });
    state_.samples.erase(it, state_.samples.end());
}

void TrafficMonitorModule::record(const TrafficExecutionRecord& item) {
    execution_history_.push_back(item);
    if (execution_history_.size() > kExecutionHistoryCap) {
        execution_history_.erase(execution_history_.begin(),
                                 execution_history_.begin() +
                                     static_cast<std::ptrdiff_t>(execution_history_.size() - kExecutionHistoryCap));
    }
}

double TrafficMonitorModule::local_day_start(double ts) const {
    const auto t = static_cast<std::time_t>(std::floor(ts));
    std::tm tm{};
#ifdef _WIN32
    localtime_s(&tm, &t);
#else
    localtime_r(&t, &tm);
#endif
    tm.tm_hour = 0;
    tm.tm_min = 0;
    tm.tm_sec = 0;
    const auto out = std::mktime(&tm);
    if (out == static_cast<std::time_t>(-1)) return std::floor(ts / kDaySeconds) * kDaySeconds;
    return static_cast<double>(out);
}

double TrafficMonitorModule::local_month_start(double ts) const {
    const auto t = static_cast<std::time_t>(std::floor(ts));
    std::tm tm{};
#ifdef _WIN32
    localtime_s(&tm, &t);
#else
    localtime_r(&t, &tm);
#endif
    tm.tm_mday = 1;
    tm.tm_hour = 0;
    tm.tm_min = 0;
    tm.tm_sec = 0;
    const auto out = std::mktime(&tm);
    if (out == static_cast<std::time_t>(-1)) return std::floor(ts / kMonthNominalSeconds) * kMonthNominalSeconds;
    return static_cast<double>(out);
}

std::vector<double> TrafficMonitorModule::day_buckets(double t0, double t1) const {
    std::vector<double> buckets;
    if (t1 <= t0) return buckets;
    double cur = local_day_start(t0);
    const double last = t1 - 1.0;
    while (cur <= last) {
        buckets.push_back(cur);
        cur = local_day_start(cur + kDaySeconds + 3600.0);
    }
    return buckets;
}

std::vector<double> TrafficMonitorModule::month_buckets(double t0, double t1) const {
    std::vector<double> buckets;
    if (t1 <= t0) return buckets;
    double cur = local_month_start(t0);
    while (cur < t1) {
        buckets.push_back(cur);
        cur = local_month_start(cur + 32.0 * kDaySeconds);
    }
    return buckets;
}

bool TrafficMonitorModule::due(double now) const {
    if (!enabled_) return false;
    if (!next_due_.has_value()) return true;
    return now + 1e-9 >= *next_due_;
}

SampleResult TrafficMonitorModule::sample(double now, const TrafficServerState& observed, bool dry_run) {
    SampleResult result;
    if (!enabled_) {
        result.status = SampleStatus::Disabled;
        result.detail = "qb_traffic 未启用";
        record({now, "sample", "disabled", dry_run, false, 0, result.detail});
        return result;
    }
    if (dry_run) {
        result.status = SampleStatus::DryRun;
        result.detail = "dry-run: 零写零状态推进";
        record({now, "sample", "dry_run", true, false, 0, result.detail});
        return result;
    }
    if (!std::isfinite(now) || now < 0.0) {
        result.status = SampleStatus::OutOfOrder;
        result.detail = "采样时间非法";
        record({now, "sample", "out_of_order", false, false, 0, result.detail});
        return result;
    }
    if (state_.has_last_sample) {
        if (now == state_.last_sample_ts) {
            result.status = SampleStatus::Duplicate;
            result.detail = "重复时间戳样本已去重";
            record({now, "sample", "duplicate", false, false, 0, result.detail});
            return result;
        }
        if (now < state_.last_sample_ts) {
            result.status = SampleStatus::OutOfOrder;
            result.detail = "乱序/时钟回拨样本已拒绝";
            record({now, "sample", "out_of_order", false, false, 0, result.detail});
            return result;
        }
    }
    if (next_due_.has_value() && now + 1e-9 < *next_due_) {
        result.status = SampleStatus::TooEarly;
        result.detail = "未到采样间隔";
        record({now, "sample", "too_early", false, false, 0, result.detail});
        return result;
    }

    TrafficSamplePoint point;
    point.ts = now;
    point.dl_rate = observed.dl_info_speed;
    point.up_rate = observed.up_info_speed;
    point.dl_session = observed.dl_info_data;
    point.up_session = observed.up_info_data;
    point.dl_total = observed.alltime_dl;
    point.up_total = observed.alltime_ul;

    auto step_counter = [](const std::optional<std::int64_t>& cur, std::optional<std::int64_t>& last,
                           std::optional<std::int64_t>& inc, bool& reset) {
        inc.reset();
        reset = false;
        if (!cur.has_value()) return;  // unknown field: do not guess / do not advance baseline
        if (!last.has_value()) {
            last = cur;  // first sample establishes baseline only
            return;
        }
        if (*cur < *last) {
            reset = true;  // counter reset: inc stays null, baseline moves to cur
            last = cur;
            return;
        }
        inc = *cur - *last;
        last = cur;
    };
    step_counter(observed.alltime_dl, state_.last_dl_total, point.dl_inc, point.dl_reset);
    step_counter(observed.alltime_ul, state_.last_up_total, point.up_inc, point.up_reset);

    state_.has_last_sample = true;
    state_.last_sample_ts = now;
    state_.samples.push_back(point);
    prune_samples(now);
    next_due_ = now + sample_interval_;

    bool persisted = false;
    if (!has_flushed_) {
        has_flushed_ = true;
        last_flush_ts_ = now;
    } else if (now - last_flush_ts_ >= traffic_config_.flush_interval) {
        persisted = flush(now, false);
    }

    result.status = SampleStatus::Accepted;
    result.point = point;
    result.persisted = persisted;
    if (point.dl_reset || point.up_reset) result.detail = "counter_reset";
    else if (!point.dl_inc.has_value() && !point.up_inc.has_value()) result.detail = "baseline";
    record({now, "sample", persisted ? "accepted_persisted" : "accepted", false, persisted, 1, result.detail});
    return result;
}

bool TrafficMonitorModule::flush(double now, bool dry_run) {
    if (!enabled_) {
        record({now, "flush", "disabled", dry_run, false, 0, "qb_traffic 未启用"});
        return false;
    }
    if (dry_run) {
        record({now, "flush", "dry_run", true, false, 0, "dry-run: 零写"});
        return false;
    }
    if (!state_slice_) state_slice_ = owned_memory_slice_.get();
    std::string error;
    if (!state_slice_->save(state_, &error)) {
        diagnostic_ = error.empty() ? "状态持久化失败" : error;
        record({now, "flush", "save_failed", false, false, 0, diagnostic_});
        return false;
    }
    write_count_ += 1;
    persisted_samples_ = state_.samples.size();
    has_flushed_ = true;
    last_flush_ts_ = now;
    record({now, "flush", "ok", false, true, 0, ""});
    return true;
}

bool TrafficMonitorModule::observe_limit(const TrafficServerState& server_state, double ts, bool dry_run) {
    if (!enabled_) {
        record({ts, "observe_limit", "disabled", dry_run, false, 0, "qb_traffic 未启用: 零写"});
        return false;
    }
    if (dry_run) {
        record({ts, "observe_limit", "dry_run", true, false, 0, "dry-run: 零写"});
        return false;
    }
    const std::size_t before = limit_recorder_.appended_events();
    limit_recorder_.observe(server_state, ts, dry_run);
    const std::size_t added = limit_recorder_.appended_events() - before;
    if (added > 0) write_count_ += added;
    const std::string status = dry_run ? "dry_run" : (added > 0 ? "appended" : "skipped");
    record({ts, "observe_limit", status, dry_run, added > 0, added, limit_recorder_.diagnostic()});
    return added > 0;
}

std::string TrafficMonitorModule::derive_state(const std::string& source_state, const std::string& limit_state) {
    if (source_state == "off") return "off";
    if (source_state == "stale" || limit_state == "stale" || limit_state == "error") return "stale";
    if (limit_state == "disabled" || limit_state == "stopped" ||
        limit_state == "source_disabled") {
        return "disabled";
    }
    if (limit_state == "dry_run") return "dry_run";
    return "ok";
}

contracts::TrafficSnapshotView TrafficMonitorModule::build_snapshot(double now) const {
    contracts::TrafficSnapshotView view;
    view.ts = now;
    view.date = local_date_string(now);
    const std::string month_prefix = view.date.substr(0, 7);
    std::map<std::string, std::pair<std::int64_t, std::int64_t>> by_day;
    for (const auto& sample : state_.samples) {
        const std::string day = local_date_string(sample.ts);
        auto& row = by_day[day];
        if (sample.dl_inc.has_value()) row.first += *sample.dl_inc;
        if (sample.up_inc.has_value()) row.second += *sample.up_inc;
    }
    for (const auto& [day, totals] : by_day) {
        view.history.push_back(contracts::TrafficHistoryRowView{day, totals.first, totals.second});
        if (day == view.date) {
            view.day_up = totals.first;
            view.day_down = totals.second;
        }
        if (day.size() >= 7 && day.substr(0, 7) == month_prefix) {
            view.month_up += totals.first;
            view.month_down += totals.second;
        }
    }
    if (!enabled_) view.source_state = "off";
    else if (state_.samples.empty()) view.source_state = "stale";
    else view.source_state = "ok";
    view.limit_state = limit_state_;
    view.speed_curve = speed_curve_;
    if (snapshot_.has_value()) view.limits = snapshot_->limits;
    view.state = derive_state(view.source_state, view.limit_state);
    view.sample_count = state_.samples.size();
    view.persisted_sample_count = persisted_samples_;
    view.diagnostic = diagnostic_;
    return view;
}

void TrafficMonitorModule::publish_source(const contracts::TrafficSnapshotView& view) {
    std::lock_guard<std::mutex> lock(snapshot_mutex_);
    contracts::TrafficSnapshotView merged = view;
    // Segment isolation: limit state/limits are owned by publish_limit, never by source publishes.
    merged.limit_state = limit_state_;
    merged.speed_curve = speed_curve_;
    if (snapshot_.has_value()) {
        merged.limits = snapshot_->limits;
        // anomaly 段由 publish_anomaly 单独持有: 来源整份替换不擦除旧告警段(不可达保留旧段)。
        merged.anomaly = snapshot_->anomaly;
    }
    merged.state = derive_state(merged.source_state, limit_state_);
    snapshot_ = std::move(merged);
    record({snapshot_->ts, "publish_source", snapshot_->state, false, false, 0, ""});
}

std::optional<contracts::TrafficSnapshotView> TrafficMonitorModule::snapshot() const {
    std::lock_guard<std::mutex> lock(snapshot_mutex_);
    return snapshot_;
}

void TrafficMonitorModule::publish_limit(const std::vector<contracts::TrafficLimitSegmentView>& limits,
                                         const std::string& state) {
    std::lock_guard<std::mutex> lock(snapshot_mutex_);
    if (!snapshot_.has_value()) {
        contracts::TrafficSnapshotView initial;
        initial.source_state = enabled_ ? "ok" : "off";
        initial.date = "";
        snapshot_ = std::move(initial);
    }
    snapshot_->limits = limits;
    snapshot_->limit_state = state;
    limit_state_ = state;
    snapshot_->speed_curve = speed_curve_;
    snapshot_->state = derive_state(snapshot_->source_state, limit_state_);
    record({snapshot_->ts, "publish_limit", limit_state_, false, false, 0, ""});
}

void TrafficMonitorModule::publish_anomaly(std::optional<contracts::WebJson> anomaly) {
    std::lock_guard<std::mutex> lock(snapshot_mutex_);
    if (!snapshot_.has_value()) {
        contracts::TrafficSnapshotView initial;
        initial.source_state = enabled_ ? "ok" : "off";
        initial.date = "";
        snapshot_ = std::move(initial);
    }
    snapshot_->anomaly = std::move(anomaly);
    record({snapshot_->ts, "publish_anomaly", snapshot_->state, false, false, 0, ""});
}

void TrafficMonitorModule::publish_speed_curve(const contracts::SpeedCurveLimitView& view) {
    std::lock_guard<std::mutex> lock(snapshot_mutex_);
    if (!snapshot_.has_value()) {
        contracts::TrafficSnapshotView initial;
        initial.source_state = enabled_ ? "ok" : "off";
        initial.date = "";
        snapshot_ = std::move(initial);
    }
    speed_curve_ = view;
    limit_state_ = view.state;
    snapshot_->speed_curve = view;
    snapshot_->limit_state = view.state;
    snapshot_->state = derive_state(snapshot_->source_state, limit_state_);
    record({snapshot_->ts, "publish_speed_curve", view.state, view.dry_run, view.wrote,
            static_cast<std::size_t>(view.state_saved ? 1 : 0), view.error});
}

TrafficWindowView TrafficMonitorModule::view(const std::string& window, double now) const {
    TrafficWindowView out;
    if (window == "all") {
        out.grid.name = "all";
        out.grid.segment = "month";
        out.grid.interval = kMonthNominalSeconds;
        out.grid.t1 = static_cast<double>(static_cast<std::int64_t>(now));
        out.grid.t0 = out.grid.t1;
        if (!state_.samples.empty()) {
            double lo = local_month_start(state_.samples.front().ts);
            double hi = lo;
            for (const auto& sample : state_.samples) {
                const double month = local_month_start(sample.ts);
                lo = std::min(lo, month);
                hi = std::max(hi, month);
            }
            out.grid.t0 = lo;
            // Whole-month aggregation: [first month start, next month start) includes the
            // entire last month (28-31 days), never truncating at month start + 1s.
            out.grid.t1 = local_month_start(hi + 32.0 * kDaySeconds);
            out.grid.buckets = month_buckets(lo, out.grid.t1);
        }
    } else {
        out.grid = build_grid(window, now, sample_interval_);
    }
    if (!data_dir_.empty()) {
        out.limits = read_limits_for_window(data_dir_, out.grid.t0, out.grid.t1);
    }
    out.limit_stats = compute_limit_stats(out.limits, out.grid.t0, out.grid.t1);
    out.stats = compute_sliding_stats(state_.samples, out.grid.t0, out.grid.t1);
    out.sample_count = out.stats.sample_count;
    if (out.grid.segment == "raw") {
        for (const auto& sample : state_.samples) {
            if (!(sample.ts >= out.grid.t0 && sample.ts < out.grid.t1)) continue;
            out.rate_points.push_back(TrafficRatePoint{sample.ts, sample.dl_rate, sample.up_rate});
            out.totals_points.push_back(TrafficTotalsPoint{sample.ts, sample.dl_inc, sample.up_inc});
        }
    } else if (!out.grid.buckets.empty()) {
        const auto obs = aggregate_samples_by_bucket(state_.samples, out.grid.buckets, out.grid.interval,
                                                     bucket_series_end(out.grid));
        out.rate_points = rate_points(obs, out.grid);
        out.totals_points = series_totals_points(obs, out.grid);
    }
    out.empty = out.sample_count == 0;
    return out;
}

TrafficWindowView TrafficMonitorModule::view_group(const std::string& window, double now,
                                                   const std::vector<std::vector<TrafficSamplePoint>>& members) const {
    TrafficWindowView out;
    if (window == "all") {
        out.grid.name = "all";
        out.grid.segment = "month";
        out.grid.interval = kMonthNominalSeconds;
        out.grid.t1 = static_cast<double>(static_cast<std::int64_t>(now));
        out.grid.t0 = out.grid.t1;
        bool any = false;
        double lo = 0.0;
        double hi = 0.0;
        for (const auto& samples : members) {
            for (const auto& sample : samples) {
                const double month = local_month_start(sample.ts);
                if (!any) {
                    lo = hi = month;
                    any = true;
                } else {
                    lo = std::min(lo, month);
                    hi = std::max(hi, month);
                }
            }
        }
        if (any) {
            out.grid.t0 = lo;
            out.grid.t1 = local_month_start(hi + 32.0 * kDaySeconds);
            out.grid.buckets = month_buckets(lo, out.grid.t1);
        }
    } else {
        out.grid = build_grid(window, now, sample_interval_);
    }
    if (!out.grid.buckets.empty()) {
        const auto points = aggregate_group(members, out.grid);
        out.rate_points = points.rate_points;
        out.totals_points = points.totals_points;
        out.null_mask = points.null_mask;
    }
    std::size_t count = 0;
    std::vector<TrafficSamplePoint> all_samples;
    for (const auto& samples : members) {
        for (const auto& sample : samples) {
            if (sample.ts >= out.grid.t0 && sample.ts < out.grid.t1) {
                ++count;
                all_samples.push_back(sample);
            }
        }
    }
    out.sample_count = count;
    out.stats = compute_sliding_stats(all_samples, out.grid.t0, out.grid.t1);
    if (!data_dir_.empty()) out.limits = read_limits_for_window(data_dir_, out.grid.t0, out.grid.t1);
    out.limit_stats = compute_limit_stats(out.limits, out.grid.t0, out.grid.t1);
    out.empty = count == 0;
    return out;
}

}  // namespace auto_qb::traffic_monitor