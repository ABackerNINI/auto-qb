#pragma once

#include <cstdint>
#include <filesystem>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/contracts/web_ports.hpp"
#include "auto_qb/platform/yaml.hpp"

namespace auto_qb::traffic_monitor {

constexpr int kHourSeconds = 3600;
constexpr int kDaySeconds = 86400;
constexpr int kMonthNominalSeconds = 30 * kDaySeconds;
constexpr double kDefaultSampleIntervalS = 30.0;
constexpr double kMaxSampleIntervalS = 600.0;
constexpr double kRawWindowMinS = 3600.0;
constexpr double kRawWindowMaxS = 90.0 * kDaySeconds;
constexpr double kRollupWindowMinS = 7.0 * kDaySeconds;
constexpr double kFlushIntervalMinS = 60.0;
constexpr double kFlushIntervalMaxS = 3600.0;

// Python traffic_grid.effective_sample_interval: multiplier * main_tick (no rounding).
double effective_sample_interval(int multiplier, double main_tick);

struct TrafficConfigValidation {
    bool ok = true;
    std::vector<std::string> errors;
};

// Mirrors the qb_traffic section invariants without duplicating raw YAML parsing.
TrafficConfigValidation validate_qb_traffic_config(const contracts::QbTrafficConfigView& config,
                                                   double main_tick);

// Fields mirror qB server_state / traffic_sample_mod._GLOBAL_FIELDS.
struct TrafficServerState {
    std::optional<std::int64_t> dl_info_speed;
    std::optional<std::int64_t> up_info_speed;
    std::optional<std::int64_t> alltime_dl;
    std::optional<std::int64_t> alltime_ul;
    std::optional<std::int64_t> dl_info_data;
    std::optional<std::int64_t> up_info_data;
    std::optional<std::int64_t> up_rate_limit;
    std::optional<std::int64_t> dl_rate_limit;
};

// Maps qB sync server_state JSON onto the sampler's observed fields; absent or
// malformed values stay nullopt rather than guessing counters.
TrafficServerState parse_server_state(const contracts::WebJson& server_state);

struct TrafficSamplePoint {
    double ts = 0.0;
    std::optional<std::int64_t> dl_rate;
    std::optional<std::int64_t> up_rate;
    std::optional<std::int64_t> dl_total;
    std::optional<std::int64_t> up_total;
    std::optional<std::int64_t> dl_session;
    std::optional<std::int64_t> up_session;
    std::optional<std::int64_t> dl_inc;
    std::optional<std::int64_t> up_inc;
    bool dl_reset = false;
    bool up_reset = false;

    bool operator==(const TrafficSamplePoint& other) const;
};

struct TrafficBucketObs {
    std::optional<std::int64_t> dl_rate;
    std::optional<std::int64_t> up_rate;
    std::optional<std::int64_t> dl_total;
    std::optional<std::int64_t> up_total;
};

struct TrafficGrid {
    std::string name;
    double t0 = 0.0;
    double t1 = 0.0;
    double interval = kDefaultSampleIntervalS;
    std::string segment;  // raw/hour/day/month
    std::vector<double> buckets;
};

struct TrafficRatePoint {
    double t = 0.0;
    std::optional<std::int64_t> dl;
    std::optional<std::int64_t> up;
};

struct TrafficTotalsPoint {
    double t = 0.0;
    std::optional<std::int64_t> dl;
    std::optional<std::int64_t> up;
};

struct TrafficGroupPoints {
    std::vector<TrafficRatePoint> rate_points;
    std::vector<TrafficTotalsPoint> totals_points;
    std::vector<bool> null_mask;
};

struct SlidingWindowStats {
    double t0 = 0.0;
    double t1 = 0.0;
    std::size_t sample_count = 0;
    std::optional<std::int64_t> dl_bytes;
    std::optional<std::int64_t> up_bytes;
    std::optional<double> dl_rate_avg;
    std::optional<double> up_rate_avg;
    std::optional<std::int64_t> dl_rate_max;
    std::optional<std::int64_t> up_rate_max;
};

struct LimitEvent {
    double ts = 0.0;
    std::int64_t up = 0;
    std::int64_t down = 0;
};

struct LimitStats {
    double window_s = 0.0;
    double covered_s = 0.0;
    std::optional<double> up_avg;
    std::optional<double> down_avg;
    std::int64_t up_max = 0;
    std::int64_t down_max = 0;
};

struct TrafficWindowView {
    TrafficGrid grid;
    std::vector<TrafficRatePoint> rate_points;
    std::vector<TrafficTotalsPoint> totals_points;
    std::vector<bool> null_mask;
    std::vector<contracts::TrafficLimitSegmentView> limits;
    LimitStats limit_stats;
    SlidingWindowStats stats;
    std::size_t sample_count = 0;
    bool empty = true;
};

// ---- Grid / aggregation / limit-history pure helpers (mirror Python core/traffic_grid.py) ----
double floor_anchor(double t, double interval);
TrafficGrid build_grid(const std::string& window, double now,
                       double sample_interval = kDefaultSampleIntervalS);
std::optional<std::int64_t> bucket_delta(const std::optional<std::int64_t>& cur,
                                         const std::optional<std::int64_t>& last);
std::map<double, TrafficBucketObs> aggregate_samples_by_bucket(
    const std::vector<TrafficSamplePoint>& samples, const std::vector<double>& buckets, double bucket_width,
    double last_bucket_end = 0.0);
// Real (irregular) right boundary of the aggregate bucket series: next natural local
// month/day boundary or next fixed hour boundary, never a nominal 30d/86400s width.
double bucket_series_end(const TrafficGrid& grid);
std::vector<TrafficRatePoint> rate_points(const std::map<double, TrafficBucketObs>& obs, const TrafficGrid& grid);
std::vector<TrafficTotalsPoint> series_totals_points(const std::map<double, TrafficBucketObs>& obs,
                                                      const TrafficGrid& grid);
std::vector<bool> group_null_mask(const std::vector<std::map<double, TrafficBucketObs>>& member_obs,
                                  const TrafficGrid& grid);
std::vector<TrafficRatePoint> group_rate_points(const std::vector<std::map<double, TrafficBucketObs>>& member_obs,
                                                const TrafficGrid& grid, const std::vector<bool>& null_mask);
std::vector<TrafficTotalsPoint> group_totals_points(const std::vector<std::map<double, TrafficBucketObs>>& member_obs,
                                                     const TrafficGrid& grid, const std::vector<bool>& null_mask);
TrafficGroupPoints aggregate_group(const std::vector<std::vector<TrafficSamplePoint>>& member_samples,
                                   const TrafficGrid& grid);
SlidingWindowStats compute_sliding_stats(const std::vector<TrafficSamplePoint>& samples, double t0, double t1);

// ---- Limits history (per-day CSV under qb-traffic-v4/limits) ----
std::string local_date_string(double ts);
std::string limit_day_path(const std::string& data_dir, const std::string& date_str);
std::vector<LimitEvent> parse_limits_day_text(const std::string& text);
std::vector<LimitEvent> read_limits_day(const std::string& data_dir, const std::string& date_str);
std::vector<contracts::TrafficLimitSegmentView> limits_for_window(
    const std::vector<LimitEvent>& events, double t0, double t1);
std::vector<contracts::TrafficLimitSegmentView> read_limits_for_window(
    const std::string& data_dir, double t0, double t1);
LimitStats compute_limit_stats(const std::vector<contracts::TrafficLimitSegmentView>& segments, double t0, double t1);

class SpeedLimitRecorder {
public:
    explicit SpeedLimitRecorder(std::string data_dir = {});
    void observe(const TrafficServerState& server_state, double ts, bool dry_run = false);
    const std::optional<std::pair<std::int64_t, std::int64_t>>& last() const { return last_; }
    const std::string& diagnostic() const { return diagnostic_; }
    std::size_t appended_events() const { return appended_events_; }

private:
    bool append(const std::string& date_str, double ts, std::int64_t up, std::int64_t down);
    std::string data_dir_;
    std::optional<std::pair<std::int64_t, std::int64_t>> last_;
    std::optional<std::string> last_date_;
    bool bootstrapped_ = false;
    std::size_t appended_events_ = 0;
    std::string diagnostic_;
};

// ---- Durable state slice + JSON persistence ----
struct TrafficDurableState {
    bool has_last_sample = false;
    double last_sample_ts = 0.0;
    std::optional<std::int64_t> last_dl_total;
    std::optional<std::int64_t> last_up_total;
    std::vector<TrafficSamplePoint> samples;
};

enum class TrafficLoadStatus { Ok, Missing, Corrupt };

struct TrafficLoadResult {
    TrafficLoadStatus status = TrafficLoadStatus::Missing;
    TrafficDurableState state;
    std::string diagnostic;
};

platform::Json serialize_traffic_state(const TrafficDurableState& state);
TrafficLoadResult deserialize_traffic_state_text(const std::string& text);
std::string traffic_state_file(const std::string& data_dir);

class TrafficStateSlice {
public:
    virtual ~TrafficStateSlice() = default;
    virtual TrafficLoadResult load() const = 0;
    virtual bool save(const TrafficDurableState& state, std::string* error = nullptr) = 0;
};

class MemoryTrafficStateSlice : public TrafficStateSlice {
public:
    TrafficLoadResult load() const override;
    bool save(const TrafficDurableState& state, std::string* error = nullptr) override;
    const TrafficDurableState& peek() const { return state_; }
    void seed(TrafficDurableState state) { state_ = std::move(state); }
    void set_load_status(TrafficLoadStatus status, std::string diagnostic = {});

private:
    TrafficDurableState state_;
    TrafficLoadStatus load_status_ = TrafficLoadStatus::Missing;
    std::string diagnostic_;
    bool save_fails_ = false;
    bool has_saved_ = false;

public:
    void set_save_fails(bool value) { save_fails_ = value; }
    bool has_saved() const { return has_saved_; }
};

// Atomic temp+rename JSON file slice (platform::atomic_write_file).
class JsonTrafficStateSlice : public TrafficStateSlice {
public:
    explicit JsonTrafficStateSlice(std::string path) : path_(std::move(path)) {}
    TrafficLoadResult load() const override;
    bool save(const TrafficDurableState& state, std::string* error = nullptr) override;
    const std::string& path() const { return path_; }

private:
    std::string path_;
};

// ---- Execution history / sampling ----
enum class SampleStatus { Accepted, Disabled, DryRun, TooEarly, Duplicate, OutOfOrder, PersistFailed };

struct SampleResult {
    SampleStatus status = SampleStatus::Disabled;
    std::optional<TrafficSamplePoint> point;
    bool persisted = false;
    std::string detail;
    bool accepted() const { return status == SampleStatus::Accepted; }
};

struct TrafficExecutionRecord {
    double ts = 0.0;
    std::string action;
    std::string status;
    bool dry_run = false;
    bool persisted = false;
    std::size_t added_samples = 0;
    std::string detail;
};

class TrafficMonitorModule : public contracts::StageVisitor, public contracts::TrafficSnapshotPort {
public:
    TrafficMonitorModule();
    TrafficMonitorModule(std::shared_ptr<const contracts::ConfigView> config, std::string data_dir);
    static const char* module_name() { return "traffic_monitor"; }
    static contracts::ConfigClaim config_claim() {
        // 合并承接 Python traffic_snapshot(traffic_source) 与 qb_traffic(qb_traffic) 两角色。
        return {module_name(), {"traffic_source", "qb_traffic"}};
    }

    void configure(std::shared_ptr<const contracts::ConfigView> config);
    void set_data_dir(std::string data_dir);
    void set_state_slice(TrafficStateSlice* slice);
    TrafficLoadResult restore();
    const std::string& data_dir() const { return data_dir_; }
    const contracts::QbTrafficConfigView& traffic_config() const { return traffic_config_; }
    bool enabled() const { return enabled_; }
    double sample_interval() const { return sample_interval_; }
    bool due(double now) const;

    // Live sampler: bounds/dedup/out-of-order; dry-run and disabled perform zero writes.
    SampleResult sample(double now, const TrafficServerState& observed, bool dry_run = false);
    bool flush(double now, bool dry_run = false);
    bool observe_limit(const TrafficServerState& server_state, double ts, bool dry_run = false);

    // Source snapshot publisher (segment-scoped, no disk reads).
    contracts::TrafficSnapshotView build_snapshot(double now) const;
    void publish_source(const contracts::TrafficSnapshotView& view) override;
    std::optional<contracts::TrafficSnapshotView> snapshot() const override;
    void publish_limit(const std::vector<contracts::TrafficLimitSegmentView>& limits,
                       const std::string& state) override;
    void publish_anomaly(std::optional<contracts::WebJson> anomaly) override;
    void publish_speed_curve(const contracts::SpeedCurveLimitView& view) override;

    // Read-only views (const, zero writes).
    TrafficWindowView view(const std::string& window, double now) const;
    TrafficWindowView view_group(const std::string& window, double now,
                                 const std::vector<std::vector<TrafficSamplePoint>>& members) const;
    const std::vector<TrafficSamplePoint>& samples() const { return state_.samples; }
    const TrafficDurableState& state() const { return state_; }
    const std::vector<TrafficExecutionRecord>& execution_history() const { return execution_history_; }
    const std::string& diagnostic() const { return diagnostic_; }
    std::size_t write_count() const { return write_count_; }
    const SpeedLimitRecorder& limit_recorder() const { return limit_recorder_; }

    static std::string derive_state(const std::string& source_state, const std::string& limit_state);

private:
    void load_initial_state();
    void sync_totals_from_samples();
    void prune_samples(double now);
    void record(const TrafficExecutionRecord& item);
    double local_day_start(double ts) const;
    double local_month_start(double ts) const;
    std::vector<double> day_buckets(double t0, double t1) const;
    std::vector<double> month_buckets(double t0, double t1) const;

    std::shared_ptr<const contracts::ConfigView> config_;
    std::string data_dir_;
    bool enabled_ = false;
    contracts::QbTrafficConfigView traffic_config_;
    double sample_interval_ = kDefaultSampleIntervalS;
    TrafficDurableState state_;
    TrafficStateSlice* state_slice_ = nullptr;
    std::unique_ptr<MemoryTrafficStateSlice> owned_memory_slice_;
    std::optional<double> next_due_;
    double last_flush_ts_ = 0.0;
    bool has_flushed_ = false;
    std::size_t write_count_ = 0;
    std::size_t persisted_samples_ = 0;
    std::string diagnostic_;
    mutable std::mutex snapshot_mutex_;
    std::optional<contracts::TrafficSnapshotView> snapshot_;
    std::vector<TrafficExecutionRecord> execution_history_;
    SpeedLimitRecorder limit_recorder_;
    std::string limit_state_ = "disabled";
    contracts::SpeedCurveLimitView speed_curve_;
};

}  // namespace auto_qb::traffic_monitor