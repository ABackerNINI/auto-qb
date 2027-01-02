#pragma once

#include <cstdint>
#include <ctime>
#include <functional>
#include <limits>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"

namespace auto_qb::speed_policy {

using contracts::GlobalSpeedLimits;
using contracts::GlobalSpeedWriteRequest;
using contracts::SpeedCurveLimitView;
using contracts::SpeedCurvePointView;
using contracts::SpeedLimitReadPort;
using contracts::SpeedLimitReasonView;
using contracts::SpeedPeriodCurveView;
using contracts::SpeedPolicyConfigView;
using contracts::TrafficSnapshotPort;
using contracts::TrafficSnapshotView;
using contracts::WriteActionsPort;
using contracts::WriteReceipt;

struct SpeedCurveDayState {
    std::optional<int> upload_kib;
    std::optional<int> download_kib;
    bool dry_run = false;
};

struct SpeedCurveState {
    // Key is YYYY-MM-DD, matching Python state["speed_limit_curve"].
    std::map<std::string, SpeedCurveDayState> days;
};

class SpeedCurveStateSlice : public contracts::StateSlice<SpeedCurveState> {
public:
    SpeedCurveState get() const override = 0;
    void set(const SpeedCurveState& value) override = 0;

    // State ledgers and tests can override save to surface persistence errors.
    // The default implementation preserves StateSlice's void write contract.
    virtual bool save(const SpeedCurveState& value, std::string* error = nullptr) {
        set(value);
        if (error) error->clear();
        return true;
    }
};

class MemorySpeedCurveStateSlice final : public SpeedCurveStateSlice {
public:
    SpeedCurveState get() const override { return state_; }
    void set(const SpeedCurveState& value) override { state_ = value; }
    bool save(const SpeedCurveState& value, std::string* error = nullptr) override {
        state_ = value;
        if (error) error->clear();
        return true;
    }

private:
    SpeedCurveState state_;
};

struct SpeedPeriodTraffic {
    std::string period;
    std::int64_t upload_bytes = 0;
    std::int64_t download_bytes = 0;
};

struct SpeedDirectionResult {
    std::string direction;  // upload/download
    std::optional<int> target_kib;
    std::optional<int> current_kib;
    std::optional<int> actual_kib;
    bool managed = false;
    bool written = false;
    bool idempotent = false;
    bool manual_protected = false;
    bool manual_reminder_due = false;
    bool dry_run = false;
    WriteReceipt receipt;
};

struct SpeedPolicyResult {
    // disabled | stopped | source_disabled | missing_snapshot | stale |
    // dry_run | ok | error
    std::string status = "disabled";
    std::string date;
    std::string period;
    std::int64_t traffic_bytes = 0;
    std::vector<SpeedPeriodTraffic> period_traffic;
    std::optional<int> upload_target_kib;
    std::optional<int> download_target_kib;
    std::optional<int> upload_actual_kib;
    std::optional<int> download_actual_kib;
    bool wrote = false;
    bool dry_run = false;
    bool state_saved = false;
    bool manual_skipped = false;
    std::string error;
    std::vector<SpeedLimitReasonView> reasons;
    std::vector<SpeedDirectionResult> directions;
};

struct ConfigApplyResult {
    bool ok = true;
    std::vector<std::string> errors;
};

// Pure Python-compatible curve semantics. All sizes are bytes/s internally;
// persisted and qB API values are KiB/s.
std::string normalize_period(const std::string& period);
std::optional<std::int64_t> curve_speed_bytes(const std::vector<SpeedCurvePointView>& points,
                                              std::int64_t traffic_bytes);
std::optional<int> bytes_to_kib(std::int64_t bytes_per_second);
std::int64_t kib_to_bytes(int kib_per_second);
bool is_manual_speed_limit_kib(int kib_per_second);
std::int64_t aggregate_period_traffic(const TrafficSnapshotView& snapshot,
                                     const std::string& period,
                                     const std::string& today);
std::string current_local_date(double epoch_seconds);
std::string date_days_ago(const std::string& date, int days);
SpeedCurveState prune_speed_curve_state(SpeedCurveState state, const std::string& today,
                                        int keep_days = 7);

// Python-compatible state["speed_limit_curve"] serialization.
std::string serialize_speed_curve_state(const SpeedCurveState& state);
SpeedCurveState parse_speed_curve_state(const std::string& json_text,
                                        std::vector<std::string>* errors = nullptr);

// Semantic validation used by hot reload. File loading additionally applies
// the central config schema validation.
ConfigApplyResult validate_speed_policy_config(const SpeedPolicyConfigView& config);
ConfigApplyResult validate_traffic_source_config(const contracts::TrafficSourceConfigView& config);

// Deterministic evaluation without writes, reads, clock, or state mutation.
SpeedPolicyResult evaluate_speed_curve(const SpeedPolicyConfigView& config,
                                       const TrafficSnapshotView& snapshot,
                                       const std::string& today,
                                       const GlobalSpeedLimits* current = nullptr,
                                       bool dry_run = false);

class SpeedPolicyModule {
public:
    SpeedPolicyModule(std::shared_ptr<const contracts::ConfigView> config,
                      TrafficSnapshotPort& traffic,
                      WriteActionsPort& write_actions,
                      SpeedLimitReadPort* speed_reader = nullptr);

    static constexpr const char* module_name() { return "speed_policy"; }
    static contracts::ConfigClaim config_claim() {
        // 曲线本体 + 来源段（dat 路径取自 traffic_source）; 对齐 Python speed_curve 模块。
        return {module_name(), {"global_speed_limit_curve", "traffic_source"}};
    }

    void configure(std::shared_ptr<const contracts::ConfigView> config);
    // Atomically replaces configuration only when the complete speed/traffic
    // section is valid. Invalid hot reload leaves the previous configuration.
    ConfigApplyResult apply_config(std::shared_ptr<const contracts::ConfigView> config);

    void set_clock(std::function<double()> clock);
    void set_state_slice(SpeedCurveStateSlice& state_slice);
    void set_dry_run(bool dry_run);

    void start();
    void stop();
    bool running() const { return running_; }
    std::shared_ptr<const contracts::ConfigView> config_view() const { return config_; }
    bool enabled() const;
    double interval_seconds() const;
    bool due(double now) const;

    // One policy tick. `now` is Unix seconds; zero uses the injected clock.
    SpeedPolicyResult handle_tick(double now = 0.0, bool dry_run_override = false);
    SpeedPolicyResult run(double now = 0.0, bool dry_run_override = false) {
        if (now <= 0.0 && clock_) now = clock_();
        if (now <= 0.0) now = static_cast<double>(std::time(nullptr));
        if (!due(now)) return last_result_;
        return handle_tick(now, dry_run_override);
    }

    const SpeedCurveState& state() const { return state_; }
    SpeedCurveLimitView last_limit_view() const { return last_view_; }
    const SpeedPolicyResult& last_result() const { return last_result_; }

private:
    struct ManualReminder {
        int kib = 0;
        double last_emitted = -std::numeric_limits<double>::infinity();
    };

    void publish(const SpeedPolicyResult& result);
    void record_manual_reminder(SpeedPolicyResult& result, const std::string& direction,
                                int kib, double now);
    void remember_manual(SpeedPolicyResult& result, const std::string& direction,
                        int kib, double now);
    void clear_manual(const std::string& direction);
    bool save_state(SpeedPolicyResult& result, const std::string& date, bool dry_run);
    void mark_due(double now);

    std::shared_ptr<const contracts::ConfigView> config_;
    TrafficSnapshotPort& traffic_;
    WriteActionsPort& writes_;
    SpeedLimitReadPort* reader_;
    SpeedCurveStateSlice* state_slice_ = nullptr;
    SpeedCurveState state_;
    std::map<std::string, ManualReminder> manual_;
    std::function<double()> clock_;
    SpeedCurveLimitView last_view_;
    SpeedPolicyResult last_result_;
    double next_run_at_ = 0.0;
    bool running_ = false;
    bool dry_run_ = false;
    bool has_run_ = false;
};

}  // namespace auto_qb::speed_policy
