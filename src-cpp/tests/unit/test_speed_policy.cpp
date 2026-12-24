#include "test_framework.hpp"

#include <cmath>
#include <filesystem>
#include <fstream>
#include <memory>
#include <optional>
#include <string>
#include <tuple>
#include <vector>

#include <nlohmann/json.hpp>

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/speed_policy/module.hpp"
#include "auto_qb/traffic_monitor/module.hpp"

namespace {

using auto_qb::contracts::ConfigView;
using auto_qb::contracts::GlobalSpeedLimits;
using auto_qb::contracts::GlobalSpeedWriteRequest;
using auto_qb::contracts::SpeedCurveLimitView;
using auto_qb::contracts::SpeedCurvePointView;
using auto_qb::contracts::SpeedLimitReadPort;
using auto_qb::contracts::SpeedPeriodCurveView;
using auto_qb::contracts::SpeedPolicyConfigView;
using auto_qb::contracts::TrafficHistoryRowView;
using auto_qb::contracts::TrafficSnapshotPort;
using auto_qb::contracts::TrafficSnapshotView;
using auto_qb::contracts::WriteActionsPort;
using auto_qb::contracts::WriteReceipt;
using auto_qb::speed_policy::SpeedCurveDayState;
using auto_qb::speed_policy::SpeedCurveState;
using auto_qb::speed_policy::SpeedCurveStateSlice;
using auto_qb::speed_policy::SpeedPolicyModule;
using auto_qb::speed_policy::SpeedPolicyResult;

constexpr double kFixedNow = 1767225600.0;  // 2026-01-01T00:00:00Z
constexpr const char* kFixedDate = "2026-01-01";

SpeedCurvePointView point(std::int64_t threshold, std::int64_t speed) {
    return {threshold, speed};
}

SpeedPeriodCurveView period_curve(std::string period,
                                  std::optional<std::vector<SpeedCurvePointView>> upload,
                                  std::optional<std::vector<SpeedCurvePointView>> download) {
    SpeedPeriodCurveView curve;
    curve.period = std::move(period);
    curve.upload_points = std::move(upload);
    curve.download_points = std::move(download);
    return curve;
}

std::shared_ptr<ConfigView> make_config(bool enabled = true,
                                        bool traffic_enabled = true,
                                        double interval = 30.0) {
    auto config = std::make_shared<ConfigView>();
    auto runtime = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
    runtime->interval = 60.0;
    config->runtime = runtime;
    config->traffic_source.enabled = traffic_enabled;
    config->traffic_source.provider = "traffic_monitor";
    config->traffic_source.refresh_interval = 60.0;
    config->traffic_source.traffic_monitor.dat_path = "/tmp/history_traffic.dat";

    SpeedPolicyConfigView policy;
    policy.enabled = enabled;
    policy.interval_seconds = interval;
    policy.curves.push_back(period_curve(
        "7D", std::vector<SpeedCurvePointView>{point(1024, 1024 * 1024)},
        std::vector<SpeedCurvePointView>{point(2048, 2 * 1024 * 1024)}));
    config->speed_policy = policy;
    return config;
}

TrafficSnapshotView snapshot_with_traffic(std::int64_t upload = 2048,
                                           std::int64_t download = 4096) {
    TrafficSnapshotView view;
    view.ts = kFixedNow;
    view.date = kFixedDate;
    view.source_state = "ok";
    view.state = "ok";
    view.day_up = upload;
    view.day_down = download;
    view.history = {
        {kFixedDate, upload, download},
        {"2025-12-31", 10, 20},
    };
    return view;
}

class FakeTrafficSnapshot final : public TrafficSnapshotPort {
public:
    std::optional<TrafficSnapshotView> snapshot_value;
    int source_publish_count = 0;
    int speed_publish_count = 0;
    std::vector<SpeedCurveLimitView> published_speed;

    void publish_source(const TrafficSnapshotView& view) override {
        ++source_publish_count;
        snapshot_value = view;
    }

    std::optional<TrafficSnapshotView> snapshot() const override { return snapshot_value; }

    void publish_speed_curve(const SpeedCurveLimitView& view) override {
        ++speed_publish_count;
        published_speed.push_back(view);
    }
};

class FakeWriteActions final : public WriteActionsPort {
public:
    int call_count = 0;
    bool fail = false;
    bool dry_run_seen = false;
    std::vector<GlobalSpeedWriteRequest> requests;

    WriteReceipt set_global_speed_limits(const GlobalSpeedWriteRequest& request,
                                         bool dry_run) override {
        ++call_count;
        dry_run_seen = dry_run;
        requests.push_back(request);
        if (fail) return {"error", "set_global_speed_limits", "injected qB failure"};
        return {"ok", "set_global_speed_limits", "ok"};
    }

    WriteReceipt add_tags(const std::vector<auto_qb::contracts::TorrentId>&,
                          const std::vector<std::string>&, bool) override {
        return {"ok", "add_tags", "noop"};
    }
    WriteReceipt remove_tags(const std::vector<auto_qb::contracts::TorrentId>&,
                             const std::vector<std::string>&, bool) override {
        return {"ok", "remove_tags", "noop"};
    }
    WriteReceipt delete_tags(const std::vector<std::string>&, bool) override {
        return {"ok", "delete_tags", "noop"};
    }
    WriteReceipt create_category(const std::string&, bool) override {
        return {"ok", "create_category", "noop"};
    }
    WriteReceipt set_category(const std::vector<auto_qb::contracts::TorrentId>&,
                              const std::string&, bool) override {
        return {"ok", "set_category", "noop"};
    }
    WriteReceipt pause_torrents(const std::vector<auto_qb::contracts::TorrentId>&,
                                bool) override {
        return {"ok", "pause", "noop"};
    }
    WriteReceipt resume_torrents(const std::vector<auto_qb::contracts::TorrentId>&, bool) override {
        return {"ok", "resume", "noop"};
    }
    WriteReceipt set_location(const std::vector<auto_qb::contracts::TorrentId>&,
                              const std::string&, bool) override {
        return {"ok", "set_location", "noop"};
    }
    WriteReceipt delete_torrents(const std::vector<auto_qb::contracts::TorrentId>&, bool,
                                 bool) override {
        return {"ok", "delete", "noop"};
    }
};

class FakeSpeedReader final : public SpeedLimitReadPort {
public:
    int call_count = 0;
    bool throw_on_read = false;
    bool throw_after_write_read = false;
    std::optional<GlobalSpeedLimits> current;

    std::optional<GlobalSpeedLimits> global_speed_limits() override {
        ++call_count;
        if (throw_on_read || (throw_after_write_read && call_count >= 2)) {
            throw std::runtime_error("injected read failure");
        }
        return current;
    }
};

class FailingSpeedStateSlice final : public SpeedCurveStateSlice {
public:
    int save_count = 0;
    bool fail_save = false;
    SpeedCurveState state;

    SpeedCurveState get() const override { return state; }
    void set(SpeedCurveState value) override { state = std::move(value); }
    bool save(const SpeedCurveState& value, std::string* error) override {
        ++save_count;
        if (fail_save) {
            if (error) *error = "injected state persistence failure";
            return false;
        }
        state = value;
        return true;
    }
};

std::unique_ptr<SpeedPolicyModule> make_module(
    const std::shared_ptr<ConfigView>& config, FakeTrafficSnapshot& traffic,
    FakeWriteActions& writes, FakeSpeedReader& reader,
    SpeedCurveStateSlice* state_slice = nullptr) {
    auto module = std::make_unique<SpeedPolicyModule>(config, traffic, writes, &reader);
    if (state_slice) module->set_state_slice(*state_slice);
    module->set_clock([] { return kFixedNow; });
    module->start();
    return module;
}

void test_curve_parsing_and_merge() {
    CHECK_EQ(auto_qb::speed_policy::normalize_period(" 7D "), std::string("7D"));
    CHECK_EQ(auto_qb::speed_policy::normalize_period("day"), std::string("day"));
    CHECK_EQ(auto_qb::speed_policy::normalize_period("month"), std::string("month"));
    CHECK(auto_qb::speed_policy::normalize_period("week").empty());
    CHECK(auto_qb::speed_policy::normalize_period("0D").empty());

    const std::vector<SpeedCurvePointView> points = {point(1024, 0), point(2048, 1048576)};
    CHECK_EQ(auto_qb::speed_policy::curve_speed_bytes(points, 1023),
             std::optional<std::int64_t>(0));
    CHECK_EQ(auto_qb::speed_policy::curve_speed_bytes(points, 1024),
             std::optional<std::int64_t>(1048576));
    CHECK_EQ(auto_qb::speed_policy::curve_speed_bytes(points, 999999),
             std::optional<std::int64_t>(1048576));

    CHECK_EQ(auto_qb::speed_policy::bytes_to_kib(0), std::optional<int>(0));
    CHECK_EQ(auto_qb::speed_policy::bytes_to_kib(1024), std::optional<int>(1));
    CHECK_EQ(auto_qb::speed_policy::bytes_to_kib(1025), std::optional<int>(1));
    CHECK_EQ(auto_qb::speed_policy::bytes_to_kib(1535), std::optional<int>(1));
    CHECK_EQ(auto_qb::speed_policy::bytes_to_kib(1536), std::optional<int>(2));  // half-up tie
    CHECK_EQ(auto_qb::speed_policy::bytes_to_kib(-5), std::optional<int>(0));
    CHECK_EQ(auto_qb::speed_policy::kib_to_bytes(3), std::int64_t(3072));
    CHECK(auto_qb::speed_policy::is_manual_speed_limit_kib(2001));
    CHECK(!auto_qb::speed_policy::is_manual_speed_limit_kib(2000));
    CHECK(!auto_qb::speed_policy::is_manual_speed_limit_kib(0));

    // Strictest positive value wins; all-zero means unlimited and empty is unmanaged.
    SpeedPolicyConfigView merge_config;
    merge_config.curves.push_back(period_curve(
        "day", std::vector<SpeedCurvePointView>{point(1, 2 * 1024 * 1024)}, std::nullopt));
    merge_config.curves.push_back(period_curve(
        "7D", std::vector<SpeedCurvePointView>{point(1, 1024 * 1024)}, std::nullopt));
    TrafficSnapshotView snap = snapshot_with_traffic(10, 10);
    const auto merged =
        auto_qb::speed_policy::evaluate_speed_curve(merge_config, snap, kFixedDate, nullptr, false);
    CHECK_EQ(merged.upload_target_kib, std::optional<int>(1024));
    CHECK(!merged.download_target_kib.has_value());

    SpeedPolicyConfigView zero_config;
    zero_config.curves.push_back(period_curve(
        "day", std::vector<SpeedCurvePointView>{point(1, 0)}, std::nullopt));
    const auto zero =
        auto_qb::speed_policy::evaluate_speed_curve(zero_config, snap, kFixedDate, nullptr, false);
    CHECK_EQ(zero.upload_target_kib, std::optional<int>(0));

    SpeedPolicyConfigView empty_config;
    const auto empty =
        auto_qb::speed_policy::evaluate_speed_curve(empty_config, snap, kFixedDate, nullptr, false);
    CHECK(empty.upload_target_kib == std::nullopt);
}

void test_aggregation_windows() {
    TrafficSnapshotView snap;
    snap.date = kFixedDate;
    snap.history = {
        {"2025-12-31", 100, 200},
        {"2026-01-01", 1000, 2000},
        {"2025-12-25", 10, 20},
        {"2025-12-30", 30, 40},
    };
    CHECK_EQ(auto_qb::speed_policy::aggregate_period_traffic(snap, "day", kFixedDate),
             std::int64_t(3000));
    CHECK_EQ(auto_qb::speed_policy::aggregate_period_traffic(snap, "month", kFixedDate),
             std::int64_t(3000));
    // 7D includes 2025-12-26..2026-01-01: Dec30/31 and Jan1 are inside, Dec25 is not.
    CHECK_EQ(auto_qb::speed_policy::aggregate_period_traffic(snap, "7D", kFixedDate),
             std::int64_t(3370));
    CHECK_EQ(auto_qb::speed_policy::date_days_ago(kFixedDate, 6), std::string("2025-12-26"));

    TrafficSnapshotView current_only;
    current_only.date = kFixedDate;
    current_only.day_up = 50;
    current_only.day_down = 60;
    CHECK_EQ(auto_qb::speed_policy::aggregate_period_traffic(current_only, "day", kFixedDate),
             std::int64_t(110));
    CHECK_EQ(auto_qb::speed_policy::aggregate_period_traffic(current_only, "7D", kFixedDate),
             std::int64_t(110));
    CHECK_EQ(auto_qb::speed_policy::aggregate_period_traffic(current_only, "month", kFixedDate),
             std::int64_t(110));
}

void test_state_roundtrip_and_prune() {
    SpeedCurveState state;
    SpeedCurveDayState first;
    first.upload_kib = 1024;
    first.download_kib = 0;
    first.dry_run = false;
    SpeedCurveDayState dry;
    dry.upload_kib = std::nullopt;
    dry.download_kib = 512;
    dry.dry_run = true;
    state.days["2026-01-01"] = first;
    state.days["2026-01-02"] = dry;

    const std::string json = auto_qb::speed_policy::serialize_speed_curve_state(state);
    CHECK(json.find("\"upload_kib\": 1024") != std::string::npos);
    CHECK(json.find("\"dry_run\": true") != std::string::npos);

    std::vector<std::string> errors;
    const auto parsed = auto_qb::speed_policy::parse_speed_curve_state(json, &errors);
    CHECK(errors.empty());
    CHECK_EQ(parsed.days.size(), std::size_t(2));
    CHECK_EQ(parsed.days.at("2026-01-01").upload_kib, std::optional<int>(1024));
    CHECK_EQ(parsed.days.at("2026-01-01").download_kib, std::optional<int>(0));
    CHECK(!parsed.days.at("2026-01-01").dry_run);
    CHECK(!parsed.days.at("2026-01-02").upload_kib.has_value());
    CHECK_EQ(parsed.days.at("2026-01-02").download_kib, std::optional<int>(512));
    CHECK(parsed.days.at("2026-01-02").dry_run);

    SpeedCurveState old;
    old.days["2025-12-20"] = first;  // older than cutoff 2025-12-25
    old.days["2025-12-25"] = first;  // retained exactly seven days before
    old.days["2026-01-01"] = first;
    const auto pruned =
        auto_qb::speed_policy::prune_speed_curve_state(std::move(old), kFixedDate, 7);
    CHECK_EQ(pruned.days.size(), std::size_t(2));
    CHECK(pruned.days.contains("2025-12-25"));
    CHECK(!pruned.days.contains("2025-12-20"));
}

void test_successful_write_idempotence_and_state() {
    auto config = make_config();
    FakeTrafficSnapshot traffic;
    traffic.snapshot_value = snapshot_with_traffic();
    FakeWriteActions writes;
    FakeSpeedReader reader;
    reader.current = GlobalSpeedLimits{512 * 1024, 1024 * 1024};
    auto state_slice = std::make_unique<FailingSpeedStateSlice>();
    auto* state_ptr = state_slice.get();
    auto module = make_module(config, traffic, writes, reader, state_slice.get());

    const auto first = module->handle_tick(kFixedNow);
    CHECK_EQ(first.status, std::string("ok"));
    CHECK(first.wrote);
    CHECK_EQ(writes.call_count, 1);
    CHECK_EQ(writes.requests.size(), std::size_t(1));
    CHECK_EQ(writes.requests[0].upload_kib_per_second, std::optional<int>(1024));
    CHECK_EQ(writes.requests[0].download_kib_per_second, std::optional<int>(2048));
    CHECK_EQ(reader.call_count, 2);  // pre-read and post-write readback
    CHECK(first.state_saved);
    CHECK_EQ(state_ptr->save_count, 1);
    CHECK_EQ(state_ptr->state.days.size(), std::size_t(1));
    CHECK_EQ(state_ptr->state.days.at(kFixedDate).upload_kib, std::optional<int>(1024));
    CHECK_EQ(state_ptr->state.days.at(kFixedDate).download_kib, std::optional<int>(2048));
    CHECK(!state_ptr->state.days.at(kFixedDate).dry_run);
    CHECK_EQ(traffic.speed_publish_count, 1);
    CHECK_EQ(traffic.published_speed.back().state, std::string("ok"));

    // qB now matches targets: second tick performs no write and no duplicate day key.
    reader.current = GlobalSpeedLimits{1024 * 1024, 2048 * 1024};
    const auto second = module->handle_tick(kFixedNow + 60.0);
    CHECK_EQ(second.status, std::string("ok"));
    CHECK(!second.wrote);
    CHECK_EQ(writes.call_count, 1);
    CHECK_EQ(state_ptr->state.days.size(), std::size_t(1));
    CHECK_EQ(state_ptr->save_count, 2);
}

void test_scheduled_run_uses_interval_gate() {
    auto config = make_config();
    FakeTrafficSnapshot traffic;
    traffic.snapshot_value = snapshot_with_traffic();
    FakeWriteActions writes;
    FakeSpeedReader reader;
    reader.current = GlobalSpeedLimits{512 * 1024, 1024 * 1024};
    auto state_slice = std::make_unique<FailingSpeedStateSlice>();
    auto module = make_module(config, traffic, writes, reader, state_slice.get());

    const auto first = module->run(kFixedNow);
    CHECK_EQ(first.status, std::string("ok"));
    CHECK_EQ(writes.call_count, 1);
    CHECK_EQ(reader.call_count, 2);
    CHECK_EQ(state_slice->save_count, 1);

    const auto skipped = module->run(kFixedNow + 10.0);
    CHECK_EQ(skipped.status, first.status);
    CHECK_EQ(writes.call_count, 1);
    CHECK_EQ(reader.call_count, 2);
    CHECK_EQ(state_slice->save_count, 1);
    CHECK_EQ(traffic.speed_publish_count, 1);

    reader.current = GlobalSpeedLimits{1024 * 1024, 2048 * 1024};
    const auto due = module->run(kFixedNow + 31.0);
    CHECK_EQ(due.status, std::string("ok"));
    CHECK_EQ(writes.call_count, 1);  // Idempotent readback still causes no write.
    CHECK_EQ(reader.call_count, 3);
    CHECK_EQ(state_slice->save_count, 2);
    CHECK_EQ(traffic.speed_publish_count, 2);
}

void test_manual_protection_throttle_and_state() {
    auto config = make_config();
    FakeTrafficSnapshot traffic;
    traffic.snapshot_value = snapshot_with_traffic();
    FakeWriteActions writes;
    FakeSpeedReader reader;
    reader.current = GlobalSpeedLimits{2001 * 1024, 2048 * 1024};
    auto state_slice = std::make_unique<FailingSpeedStateSlice>();
    auto module = make_module(config, traffic, writes, reader, state_slice.get());

    const auto first = module->handle_tick(kFixedNow);
    CHECK_EQ(first.status, std::string("ok"));
    CHECK(!first.wrote);
    CHECK_EQ(writes.call_count, 0);
    CHECK(first.manual_skipped);
    CHECK_EQ(first.directions.size(), std::size_t(2));
    CHECK(first.directions[0].manual_protected);
    CHECK(first.directions[0].manual_reminder_due);
    CHECK_EQ(state_slice->state.days.at(kFixedDate).upload_kib, std::optional<int>(1024));

    const auto throttled = module->handle_tick(kFixedNow + 1800.0);
    CHECK(throttled.manual_skipped);
    CHECK(!throttled.directions[0].manual_reminder_due);
    CHECK_EQ(writes.call_count, 0);

    const auto reminded = module->handle_tick(kFixedNow + 3601.0);
    CHECK(reminded.directions[0].manual_reminder_due);

    // Exiting manual protection clears the throttle memory and permits writes.
    reader.current = GlobalSpeedLimits{512 * 1024, 2048 * 1024};
    const auto released = module->handle_tick(kFixedNow + 3602.0);
    CHECK(!released.manual_skipped);
    CHECK(!released.directions[0].manual_protected);
    CHECK(released.wrote);
    CHECK_EQ(writes.call_count, 1);
}

void test_mixed_manual_direction_excluded_from_write() {
    auto config = make_config();
    FakeTrafficSnapshot traffic;
    traffic.snapshot_value = snapshot_with_traffic();
    FakeWriteActions writes;
    FakeSpeedReader reader;
    reader.current = GlobalSpeedLimits{2001 * 1024, 1024 * 1024};
    auto state_slice = std::make_unique<FailingSpeedStateSlice>();
    auto module = make_module(config, traffic, writes, reader, state_slice.get());

    const auto result = module->handle_tick(kFixedNow);
    CHECK_EQ(result.status, std::string("ok"));
    CHECK_EQ(writes.call_count, 1);
    CHECK_EQ(writes.requests.size(), std::size_t(1));
    CHECK(!writes.requests.front().upload_kib_per_second.has_value());
    CHECK_EQ(writes.requests.front().download_kib_per_second, std::optional<int>(2048));
    CHECK(result.directions.at(0).manual_protected);
    CHECK(!result.directions.at(0).written);
    CHECK(!result.directions.at(1).manual_protected);
    CHECK(result.directions.at(1).written);
    CHECK_EQ(reader.current->upload_bytes_per_second, std::int64_t(2001 * 1024));
    CHECK_EQ(state_slice->state.days.at(kFixedDate).upload_kib, std::optional<int>(1024));
    CHECK_EQ(state_slice->state.days.at(kFixedDate).download_kib, std::optional<int>(2048));
}

void test_zero_speed_write_idempotence_and_state() {
    auto config = make_config();
    config->speed_policy->curves.front().upload_points->front().speed_bytes_per_second = 0;
    config->speed_policy->curves.front().download_points.reset();
    FakeTrafficSnapshot traffic;
    traffic.snapshot_value = snapshot_with_traffic();
    FakeWriteActions writes;
    FakeSpeedReader reader;
    reader.current = GlobalSpeedLimits{1024 * 1024, 0};
    auto state_slice = std::make_unique<FailingSpeedStateSlice>();
    auto module = make_module(config, traffic, writes, reader, state_slice.get());

    const auto first = module->handle_tick(kFixedNow);
    CHECK_EQ(first.status, std::string("ok"));
    CHECK(first.wrote);
    CHECK_EQ(writes.call_count, 1);
    CHECK_EQ(writes.requests.front().upload_kib_per_second, std::optional<int>(0));
    CHECK(first.directions.front().written);
    CHECK_EQ(state_slice->save_count, 1);
    CHECK_EQ(state_slice->state.days.at(kFixedDate).upload_kib, std::optional<int>(0));

    reader.current->upload_bytes_per_second = 0;
    const auto second = module->handle_tick(kFixedNow + 30.0);
    CHECK_EQ(second.status, std::string("ok"));
    CHECK(!second.wrote);
    CHECK_EQ(writes.call_count, 1);
    CHECK(second.directions.front().idempotent);
    CHECK_EQ(state_slice->save_count, 2);
    CHECK_EQ(state_slice->state.days.at(kFixedDate).upload_kib, std::optional<int>(0));
}

void test_read_failures_and_post_write_read_failure() {
    {
        auto config = make_config();
        FakeTrafficSnapshot traffic;
        traffic.snapshot_value = snapshot_with_traffic();
        FakeWriteActions writes;
        FakeSpeedReader reader;
        reader.throw_on_read = true;
        auto state_slice = std::make_unique<FailingSpeedStateSlice>();
        auto module = make_module(config, traffic, writes, reader, state_slice.get());

        const auto result = module->handle_tick(kFixedNow);
        CHECK_EQ(result.status, std::string("error"));
        CHECK(!result.state_saved);
        CHECK_EQ(writes.call_count, 0);
        CHECK_EQ(state_slice->save_count, 0);
        CHECK_EQ(traffic.speed_publish_count, 1);
        CHECK(!traffic.published_speed.back().error.empty());
    }

    {
        auto config = make_config();
        FakeTrafficSnapshot traffic;
        traffic.snapshot_value = snapshot_with_traffic();
        FakeWriteActions writes;
        FakeSpeedReader reader;
        reader.current.reset();
        auto state_slice = std::make_unique<FailingSpeedStateSlice>();
        auto module = make_module(config, traffic, writes, reader, state_slice.get());

        const auto result = module->handle_tick(kFixedNow);
        CHECK_EQ(result.status, std::string("error"));
        CHECK_EQ(writes.call_count, 0);
        CHECK_EQ(state_slice->save_count, 0);
        CHECK_EQ(traffic.speed_publish_count, 1);
        CHECK_EQ(traffic.published_speed.back().state, std::string("error"));
    }

    {
        auto config = make_config();
        FakeTrafficSnapshot traffic;
        traffic.snapshot_value = snapshot_with_traffic();
        FakeWriteActions writes;
        FakeSpeedReader reader;
        reader.current = GlobalSpeedLimits{512 * 1024, 1024 * 1024};
        reader.throw_after_write_read = true;
        auto state_slice = std::make_unique<FailingSpeedStateSlice>();
        auto module = make_module(config, traffic, writes, reader, state_slice.get());

        const auto result = module->handle_tick(kFixedNow);
        CHECK(result.wrote);
        CHECK_EQ(result.status, std::string("ok"));
        CHECK_EQ(writes.call_count, 1);
        CHECK_EQ(state_slice->save_count, 1);
        CHECK(result.state_saved);
        CHECK_EQ(state_slice->state.days.at(kFixedDate).upload_kib, std::optional<int>(1024));
        CHECK_EQ(result.upload_actual_kib, std::optional<int>(512));
        CHECK_EQ(result.download_actual_kib, std::optional<int>(1024));
        CHECK_EQ(result.directions.front().actual_kib, std::optional<int>(512));
        CHECK_EQ(result.directions.back().actual_kib, std::optional<int>(1024));
        CHECK(!result.reasons.empty());
        CHECK_EQ(result.reasons.back().code, std::string("read_failed"));
        CHECK(result.directions.front().written);
        CHECK(result.directions.back().written);

        // The traffic snapshot port must receive the pre-write actual values,
        // write/state persistence flags and the readback failure reason.
        CHECK_EQ(traffic.speed_publish_count, 1);
        const auto& published = traffic.published_speed.back();
        CHECK_EQ(published.actual_upload_kib, std::optional<int>(512));
        CHECK_EQ(published.actual_download_kib, std::optional<int>(1024));
        CHECK(published.wrote);
        CHECK(published.state_saved);
        CHECK(!published.reasons.empty());
        CHECK_EQ(published.reasons.back().code, std::string("read_failed"));
    }
}

void test_invalid_hot_reload_keeps_previous_config() {
    enum class InvalidKind {
        DuplicatePeriod,
        MissingDirections,
        EmptyPoints,
        NegativeSpeed,
        LowRefresh,
        HighRefresh,
    };

    for (int kind = 0; kind < 6; ++kind) {
        auto initial = make_config(true, true, 30.0);
        FakeTrafficSnapshot traffic;
        traffic.snapshot_value = snapshot_with_traffic();
        FakeWriteActions writes;
        FakeSpeedReader reader;
        reader.current = GlobalSpeedLimits{0, 0};
        auto state_slice = std::make_unique<FailingSpeedStateSlice>();
        auto module = make_module(initial, traffic, writes, reader, state_slice.get());

        auto invalid = make_config(true, true, 30.0);
        std::string expected_needle;
        switch (static_cast<InvalidKind>(kind)) {
            case InvalidKind::DuplicatePeriod:
                invalid->speed_policy->curves.push_back(invalid->speed_policy->curves.front());
                expected_needle = "period 重复";
                break;
            case InvalidKind::MissingDirections:
                invalid->speed_policy->curves.front().upload_points.reset();
                invalid->speed_policy->curves.front().download_points.reset();
                expected_needle = "需配置 upload_curve";
                break;
            case InvalidKind::EmptyPoints:
                invalid->speed_policy->curves.front().upload_points->clear();
                expected_needle = "必须是非空列表";
                break;
            case InvalidKind::NegativeSpeed:
                invalid->speed_policy->curves.front().upload_points->front().speed_bytes_per_second = -1;
                expected_needle = "不能为负";
                break;
            case InvalidKind::LowRefresh:
                invalid->traffic_source.refresh_interval = 1.0;
                expected_needle = "refresh_interval";
                break;
            case InvalidKind::HighRefresh:
                invalid->traffic_source.refresh_interval = 4000.0;
                expected_needle = "refresh_interval";
                break;
        }

        const auto applied = module->apply_config(invalid);
        CHECK(!applied.ok);
        bool found = false;
        for (const auto& error : applied.errors) {
            if (error.find(expected_needle) != std::string::npos) found = true;
        }
        CHECK(found);
        CHECK_EQ(module->interval_seconds(), 30.0);
        CHECK_EQ(module->config_view()->speed_policy->curves.size(), std::size_t(1));
        CHECK_EQ(module->config_view()->traffic_source.provider, std::string("traffic_monitor"));
        CHECK_EQ(module->config_view()->traffic_source.refresh_interval, 60.0);

        const auto tick = module->handle_tick(kFixedNow);
        CHECK_EQ(tick.status, std::string("ok"));
        // One combined WriteActions call carries both managed directions.
        CHECK_EQ(writes.call_count, 1);
        CHECK_EQ(writes.requests.front().upload_kib_per_second, std::optional<int>(1024));
        CHECK_EQ(writes.requests.front().download_kib_per_second, std::optional<int>(2048));
    }
}

void test_source_and_aggregate_stale_snapshots() {
    auto make_stale_module = [](TrafficSnapshotView snapshot) {
        auto config = make_config(true, true);
        auto traffic = std::make_unique<FakeTrafficSnapshot>();
        traffic->snapshot_value = std::move(snapshot);
        auto writes = std::make_unique<FakeWriteActions>();
        auto reader = std::make_unique<FakeSpeedReader>();
        auto module = make_module(config, *traffic, *writes, *reader);
        return std::tuple<std::unique_ptr<SpeedPolicyModule>, std::unique_ptr<FakeTrafficSnapshot>,
                          std::unique_ptr<FakeWriteActions>, std::unique_ptr<FakeSpeedReader>>(
            std::move(module), std::move(traffic), std::move(writes), std::move(reader));
    };

    {
        TrafficSnapshotView snapshot;
        snapshot.source_state = "off";
        snapshot.state = "off";
        snapshot.date = "2025-12-31";
        snapshot.diagnostic = "dat source disabled";
        auto [module, traffic, writes, reader] = make_stale_module(std::move(snapshot));
        const auto result = module->handle_tick(kFixedNow);
        CHECK_EQ(result.status, std::string("stale"));
        CHECK_EQ(result.date, std::string("2025-12-31"));
        CHECK_EQ(result.reasons.front().code, std::string("source_unavailable"));
        CHECK_EQ(writes->call_count, 0);
        CHECK_EQ(reader->call_count, 0);
        CHECK_EQ(traffic->speed_publish_count, 1);
        CHECK_EQ(traffic->published_speed.back().error, std::string("dat source disabled"));
    }

    {
        TrafficSnapshotView snapshot;
        snapshot.source_state = "stale";
        snapshot.state = "stale";
        snapshot.date = "2025-12-30";
        snapshot.diagnostic = "traffic data expired";
        auto [module, traffic, writes, reader] = make_stale_module(std::move(snapshot));
        const auto result = module->handle_tick(kFixedNow);
        CHECK_EQ(result.status, std::string("stale"));
        CHECK_EQ(result.date, std::string("2025-12-30"));
        CHECK_EQ(result.error, std::string("traffic data expired"));
        CHECK_EQ(result.reasons.front().code, std::string("source_stale"));
        CHECK_EQ(writes->call_count, 0);
        CHECK_EQ(reader->call_count, 0);
        CHECK_EQ(traffic->speed_publish_count, 1);
    }

    {
        TrafficSnapshotView snapshot;
        snapshot.source_state = "ok";
        snapshot.state = "stale";
        snapshot.date = kFixedDate;
        snapshot.diagnostic = "aggregated window stale";
        auto [module, traffic, writes, reader] = make_stale_module(std::move(snapshot));
        const auto result = module->handle_tick(kFixedNow);
        CHECK_EQ(result.status, std::string("stale"));
        CHECK_EQ(result.error, std::string("aggregated window stale"));
        CHECK_EQ(result.reasons.front().code, std::string("source_stale"));
        CHECK_EQ(writes->call_count, 0);
        CHECK_EQ(reader->call_count, 0);
        CHECK_EQ(traffic->speed_publish_count, 1);
    }

    {
        auto config = make_config(false, false);
        FakeTrafficSnapshot traffic;
        traffic.snapshot_value = snapshot_with_traffic();
        FakeWriteActions writes;
        FakeSpeedReader reader;
        auto module = make_module(config, traffic, writes, reader);
        const auto result = module->handle_tick(kFixedNow);
        CHECK_EQ(result.status, std::string("source_disabled"));
        CHECK_EQ(traffic.speed_publish_count, 0);
        CHECK_EQ(writes.call_count, 0);
        CHECK_EQ(reader.call_count, 0);
    }
}

void test_dry_run_zero_write_and_zero_state() {
    auto config = make_config();
    FakeTrafficSnapshot traffic;
    traffic.snapshot_value = snapshot_with_traffic();
    FakeWriteActions writes;
    FakeSpeedReader reader;
    reader.current = GlobalSpeedLimits{1024 * 1024, 2048 * 1024};
    auto state_slice = std::make_unique<FailingSpeedStateSlice>();
    auto module = make_module(config, traffic, writes, reader, state_slice.get());

    const auto result = module->handle_tick(kFixedNow, true);
    CHECK_EQ(result.status, std::string("dry_run"));
    CHECK(result.dry_run);
    CHECK(result.upload_target_kib.has_value());
    CHECK(!result.upload_actual_kib.has_value());
    CHECK(!result.state_saved);
    CHECK_EQ(writes.call_count, 0);
    CHECK_EQ(reader.call_count, 0);
    CHECK_EQ(state_slice->save_count, 0);
    CHECK(state_slice->state.days.empty());
    CHECK_EQ(traffic.speed_publish_count, 1);
    CHECK(traffic.published_speed.back().dry_run);
    CHECK_EQ(traffic.published_speed.back().upload_kib, std::optional<int>(1024));

    module->set_dry_run(true);
    const auto configured = module->handle_tick(kFixedNow + 1.0);
    CHECK_EQ(configured.status, std::string("dry_run"));
    CHECK_EQ(writes.call_count, 0);
    CHECK_EQ(state_slice->save_count, 0);
}

void test_stopped_missing_source_disabled_and_stale() {
    {
        auto config = make_config();
        FakeTrafficSnapshot traffic;
        traffic.snapshot_value = snapshot_with_traffic();
        FakeWriteActions writes;
        FakeSpeedReader reader;
        auto module = make_module(config, traffic, writes, reader);
        module->stop();
        const auto result = module->handle_tick(kFixedNow);
        CHECK_EQ(result.status, std::string("stopped"));
        CHECK_EQ(writes.call_count, 0);
        CHECK_EQ(reader.call_count, 0);
        CHECK_EQ(traffic.speed_publish_count, 1);
    }

    {
        auto config = make_config(true);
        config->speed_policy.reset();
        FakeTrafficSnapshot traffic;
        traffic.snapshot_value = snapshot_with_traffic();
        FakeWriteActions writes;
        FakeSpeedReader reader;
        auto module = make_module(config, traffic, writes, reader);
        const auto result = module->handle_tick(kFixedNow);
        CHECK_EQ(result.status, std::string("disabled"));
        CHECK_EQ(writes.call_count, 0);
        CHECK_EQ(reader.call_count, 0);
    }

    {
        auto config = make_config(true, false);
        FakeTrafficSnapshot traffic;
        traffic.snapshot_value = snapshot_with_traffic();
        FakeWriteActions writes;
        FakeSpeedReader reader;
        auto module = make_module(config, traffic, writes, reader);
        const auto result = module->handle_tick(kFixedNow);
        CHECK_EQ(result.status, std::string("source_disabled"));
        CHECK_EQ(writes.call_count, 0);
        CHECK_EQ(reader.call_count, 0);
        CHECK_EQ(traffic.speed_publish_count, 0);  // source segment owns this state
    }

    {
        auto config = make_config();
        FakeTrafficSnapshot traffic;
        FakeWriteActions writes;
        FakeSpeedReader reader;
        auto module = make_module(config, traffic, writes, reader);
        const auto result = module->handle_tick(kFixedNow);
        CHECK_EQ(result.status, std::string("stale"));
        CHECK(!result.reasons.empty());
        CHECK_EQ(result.reasons.front().code, std::string("source_missing"));
        CHECK_EQ(writes.call_count, 0);
        CHECK_EQ(reader.call_count, 0);
        CHECK_EQ(traffic.speed_publish_count, 1);
    }
}

void test_write_failure_and_state_failure_rollback_memory() {
    {
        auto config = make_config();
        FakeTrafficSnapshot traffic;
        traffic.snapshot_value = snapshot_with_traffic();
        FakeWriteActions writes;
        writes.fail = true;
        FakeSpeedReader reader;
        reader.current = GlobalSpeedLimits{0, 0};
        auto state_slice = std::make_unique<FailingSpeedStateSlice>();
        auto module = make_module(config, traffic, writes, reader, state_slice.get());

        const auto result = module->handle_tick(kFixedNow);
        CHECK_EQ(result.status, std::string("error"));
        CHECK(!result.state_saved);
        CHECK_EQ(state_slice->save_count, 0);
        CHECK(state_slice->state.days.empty());
        CHECK_EQ(module->state().days.size(), std::size_t(0));
    }

    {
        auto config = make_config();
        FakeTrafficSnapshot traffic;
        traffic.snapshot_value = snapshot_with_traffic();
        FakeWriteActions writes;
        FakeSpeedReader reader;
        reader.current = GlobalSpeedLimits{0, 0};
        auto state_slice = std::make_unique<FailingSpeedStateSlice>();
        state_slice->fail_save = true;
        auto module = make_module(config, traffic, writes, reader, state_slice.get());

        const auto result = module->handle_tick(kFixedNow);
        CHECK_EQ(writes.call_count, 1);
        CHECK_EQ(result.status, std::string("error"));
        CHECK(!result.state_saved);
        CHECK_EQ(state_slice->save_count, 1);
        CHECK(module->state().days.empty());
    }
}

void test_hot_reload_atomic_and_traffic_sampling_independent() {
    auto config = make_config(true, true, 30.0);
    FakeTrafficSnapshot traffic;
    traffic.snapshot_value = snapshot_with_traffic();
    FakeWriteActions writes;
    FakeSpeedReader reader;
    reader.current = GlobalSpeedLimits{1024 * 1024, 2048 * 1024};
    SpeedCurveStateSlice* no_state = nullptr;
    auto module = make_module(config, traffic, writes, reader, no_state);

    const std::string old_period = config->speed_policy->curves.front().period;
    const std::string old_provider = config->traffic_source.provider;
    const std::string old_dat_path = config->traffic_source.traffic_monitor.dat_path;
    auto bad = make_config();
    bad->speed_policy->curves.clear();
    const auto invalid = module->apply_config(bad);
    CHECK(!invalid.ok);
    CHECK(!invalid.errors.empty());
    CHECK_EQ(module->interval_seconds(), 30.0);
    CHECK_EQ(module->config_view()->speed_policy->curves.size(), std::size_t(1));
    CHECK_EQ(module->config_view()->speed_policy->curves.front().period, old_period);
    CHECK_EQ(module->config_view()->traffic_source.provider, old_provider);
    CHECK_EQ(module->config_view()->traffic_source.traffic_monitor.dat_path, old_dat_path);

    auto valid = make_config(true, true, 45.0);
    valid->speed_policy->curves.front().period = "day";
    valid->speed_policy->curves.front().upload_points->front().speed_bytes_per_second =
        2 * 1024 * 1024;
    valid->speed_policy->curves.front().download_points->front().speed_bytes_per_second =
        3 * 1024 * 1024;
    const auto applied = module->apply_config(valid);
    CHECK(applied.ok);
    CHECK_EQ(module->interval_seconds(), 45.0);
    CHECK_EQ(module->config_view()->speed_policy->curves.front().period, std::string("day"));
    CHECK_EQ(module->config_view()->traffic_source.provider, old_provider);
    CHECK_EQ(module->config_view()->traffic_source.traffic_monitor.dat_path, old_dat_path);
    const auto result = module->handle_tick(kFixedNow + 100.0);
    CHECK_EQ(result.status, std::string("ok"));
    CHECK(result.wrote);
    CHECK_EQ(writes.call_count, 1);
    CHECK_EQ(writes.requests.front().upload_kib_per_second, std::optional<int>(2048));
    CHECK_EQ(writes.requests.front().download_kib_per_second, std::optional<int>(3072));

    // A real traffic monitor continues accepting samples while speed is stopped
    // and while invalid/valid hot reloads are applied. Speed never controls it.
    const auto dir = std::filesystem::temp_directory_path() / "auto_qb_speed_traffic_independent";
    std::error_code ec;
    std::filesystem::remove_all(dir, ec);
    std::filesystem::create_directories(dir);

    auto traffic_config = std::make_shared<ConfigView>();
    auto traffic_runtime = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
    traffic_runtime->main_tick = 2.0;
    traffic_config->runtime = traffic_runtime;
    auto qb_traffic = auto_qb::contracts::QbTrafficConfigView{};
    qb_traffic.enabled = true;
    qb_traffic.sample_interval_multiplier = 2;
    qb_traffic.flush_interval = 60.0;
    traffic_config->qb_traffic = qb_traffic;
    auto monitor = std::make_unique<auto_qb::traffic_monitor::TrafficMonitorModule>(
        traffic_config, dir.string());

    auto first_state = auto_qb::traffic_monitor::TrafficServerState{};
    first_state.alltime_dl = 100;
    first_state.alltime_ul = 200;
    first_state.dl_info_data = 7;
    first_state.up_info_data = 8;
    const auto first = monitor->sample(1000.0, first_state);
    CHECK(first.status == auto_qb::traffic_monitor::SampleStatus::Accepted);

    module->stop();
    const auto stopped_speed = module->handle_tick(kFixedNow + 200.0);
    CHECK_EQ(stopped_speed.status, std::string("stopped"));

    auto second_state = first_state;
    second_state.alltime_dl = 160;
    second_state.alltime_ul = 260;
    const auto second = monitor->sample(1004.0, second_state);
    CHECK(second.status == auto_qb::traffic_monitor::SampleStatus::Accepted);
    CHECK_EQ(monitor->samples().size(), std::size_t(2));

    auto invalid_hot = make_config();
    invalid_hot->speed_policy->interval_seconds = -1.0;
    CHECK(!module->apply_config(invalid_hot).ok);
    auto valid_hot = make_config(true, true, 50.0);
    CHECK(module->apply_config(valid_hot).ok);

    auto third_state = second_state;
    third_state.alltime_dl = 220;
    third_state.alltime_ul = 320;
    const auto third = monitor->sample(1008.0, third_state);
    CHECK(third.status == auto_qb::traffic_monitor::SampleStatus::Accepted);
    CHECK_EQ(monitor->samples().size(), std::size_t(3));

    std::filesystem::remove_all(dir, ec);
}

void test_config_yaml_parse_and_validation() {
    const auto dir = std::filesystem::temp_directory_path() / "auto_qb_speed_config";
    std::error_code ec;
    std::filesystem::remove_all(dir, ec);
    std::filesystem::create_directories(dir);
    const auto path = dir / "speed.yml";
    {
        std::ofstream out(path);
        out << R"YAML(
config:
  data_dir: /tmp/auto-qb-speed-data
  interval: 10s
  traffic_source:
    enabled: true
    provider: traffic_monitor
    refresh_interval: 60s
    traffic_monitor:
      dat_path: /tmp/history_traffic.dat
  global_speed_limit_curve:
    enabled: true
    interval: 30s
    curves:
      - curve:
          period: 7D
          upload_curve:
            - "1KiB":
                upload_speed_limit: "1MiB/s"
          download_curve:
            - "2KiB":
                download_speed_limit: "2MiB/s"
)YAML";
    }

    const auto loaded = auto_qb::config_runtime::load_config_file(path.string());
    CHECK(loaded.config != nullptr);
    if (loaded.config) {
        CHECK(loaded.config->speed_policy.has_value());
        if (loaded.config->speed_policy) {
            const auto& policy = *loaded.config->speed_policy;
            CHECK(policy.enabled);
            CHECK_EQ(policy.interval_seconds, 30.0);
            CHECK_EQ(policy.curves.size(), std::size_t(1));
            CHECK_EQ(policy.curves[0].period, std::string("7D"));
            CHECK(policy.curves[0].upload_points.has_value());
            CHECK(policy.curves[0].download_points.has_value());
            if (policy.curves[0].upload_points) {
                CHECK_EQ((*policy.curves[0].upload_points)[0].threshold_bytes,
                          std::int64_t(1024));
                CHECK_EQ((*policy.curves[0].upload_points)[0].speed_bytes_per_second,
                          std::int64_t(1024 * 1024));
            }
        }
        CHECK(loaded.config->traffic_source.enabled);
        CHECK_EQ(loaded.config->traffic_source.provider, std::string("traffic_monitor"));
        CHECK_EQ(loaded.config->traffic_source.traffic_monitor.dat_path,
                 std::string("/tmp/history_traffic.dat"));
    }

    auto has_error = [](const std::vector<std::string>& errors, const std::string& needle) {
        for (const auto& error : errors) {
            if (error.find(needle) != std::string::npos) return true;
        }
        return false;
    };

    const auto missing_curves = auto_qb::config_runtime::validate_config(
        nlohmann::json::parse(R"({"config":{"global_speed_limit_curve":{"enabled":true}}})"));
    CHECK(has_error(missing_curves, "curves"));

    // Runtime enablement must not mask structural validation during hot reload.
    const auto disabled_missing_curves = auto_qb::config_runtime::validate_config(
        nlohmann::json::parse(R"({"config":{"global_speed_limit_curve":{"enabled":false}}})"));
    CHECK(has_error(disabled_missing_curves, "curves"));
    const auto disabled_valid = auto_qb::config_runtime::validate_config(
        nlohmann::json::parse(
            R"({"config":{"global_speed_limit_curve":{"enabled":false,"curves":[{"curve":{"period":"day","upload_curve":[{"1KiB":{"upload_speed_limit":"1MiB/s"}}]}}]}}})"));
    CHECK(disabled_valid.empty());

    const auto bad_period = auto_qb::config_runtime::validate_config(
        nlohmann::json::parse(R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"week","upload_curve":[{"1KiB":{"upload_speed_limit":"1MiB/s"}}]}}]}}})"));
    CHECK(has_error(bad_period, "period"));

    const auto bad_order = auto_qb::config_runtime::validate_config(
        nlohmann::json::parse(R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"day","upload_curve":[{"2KiB":{"upload_speed_limit":"1MiB/s"}},{"1KiB":{"upload_speed_limit":"1MiB/s"}}]}}]}}})"));
    CHECK(has_error(bad_order, "严格递增"));

    const auto wrong_direction = auto_qb::config_runtime::validate_config(
        nlohmann::json::parse(R"({"config":{"global_speed_limit_curve":{"curves":[{"curve":{"period":"day","upload_curve":[{"1KiB":{"download_speed_limit":"1MiB/s"}}]}}]}}})"));
    CHECK(has_error(wrong_direction, "upload_speed_limit"));

    const auto bad_provider = auto_qb::config_runtime::validate_config(
        nlohmann::json::parse(R"({"config":{"traffic_source":{"enabled":true,"provider":"nope","refresh_interval":"60s"}}})"));
    CHECK(has_error(bad_provider, "provider"));

    const auto missing_dat = auto_qb::config_runtime::validate_config(
        nlohmann::json::parse(R"({"config":{"traffic_source":{"enabled":true,"provider":"traffic_monitor","refresh_interval":"60s"}}})"));
    CHECK(has_error(missing_dat, "dat_path"));

    std::error_code remove_ec;
    std::filesystem::remove_all(dir, remove_ec);
}

}  // namespace

int main() {
    test_curve_parsing_and_merge();
    test_aggregation_windows();
    test_state_roundtrip_and_prune();
    test_successful_write_idempotence_and_state();
    test_scheduled_run_uses_interval_gate();
    test_manual_protection_throttle_and_state();
    test_mixed_manual_direction_excluded_from_write();
    test_zero_speed_write_idempotence_and_state();
    test_read_failures_and_post_write_read_failure();
    test_invalid_hot_reload_keeps_previous_config();
    test_source_and_aggregate_stale_snapshots();
    test_dry_run_zero_write_and_zero_state();
    test_stopped_missing_source_disabled_and_stale();
    test_write_failure_and_state_failure_rollback_memory();
    test_hot_reload_atomic_and_traffic_sampling_independent();
    test_config_yaml_parse_and_validation();
    return auto_qb::test::finish("speed_policy");
}
