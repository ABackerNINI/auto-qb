#include "test_framework.hpp"

#include <cmath>
#include <cstdlib>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <limits>
#include <memory>
#include <optional>
#include <string>
#include <vector>

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/platform/fs.hpp"
#include "auto_qb/traffic_monitor/module.hpp"

namespace {

using auto_qb::contracts::ConfigView;
using auto_qb::contracts::QbTrafficConfigView;
using auto_qb::contracts::RuntimeConfigView;
using auto_qb::contracts::TrafficLimitSegmentView;
using auto_qb::platform::Json;
using namespace auto_qb::traffic_monitor;

std::shared_ptr<ConfigView> make_config(bool enabled, int multiplier = 2, double raw_window = 3600.0,
                                        double flush_interval = 60.0, double main_tick = 2.0) {
    auto runtime = std::make_shared<RuntimeConfigView>();
    runtime->main_tick = main_tick;
    auto cfg = std::make_shared<ConfigView>();
    cfg->runtime = runtime;
    QbTrafficConfigView qt;
    qt.enabled = enabled;
    qt.sample_interval_multiplier = multiplier;
    qt.flush_interval = flush_interval;
    qt.raw_window = raw_window;
    qt.rollup_window = 7.0 * kDaySeconds;
    cfg->qb_traffic = qt;
    return cfg;
}

std::filesystem::path fresh_dir(const std::string& name) {
    return auto_qb::test::make_temp_dir("auto_qb_test_traffic_" + name);
}

void write_text(const std::filesystem::path& path, const std::string& text) {
    auto_qb::platform::atomic_write_file(path, text);
}

double local_ts(int year, int month, int day, int hour, int minute) {
    std::tm tm{};
    tm.tm_year = year - 1900;
    tm.tm_mon = month - 1;
    tm.tm_mday = day;
    tm.tm_hour = hour;
    tm.tm_min = minute;
    tm.tm_sec = 0;
    tm.tm_isdst = -1;
    return static_cast<double>(std::mktime(&tm));
}

void test_grid_and_aggregation() {
    CHECK_EQ(effective_sample_interval(3, 2.0), 6.0);
    {
        const auto valid = validate_qb_traffic_config(QbTrafficConfigView{}, 2.0);
        CHECK(valid.ok);
        QbTrafficConfigView bad;
        bad.sample_interval_multiplier = 301;  // 602s > 600s
        CHECK(!validate_qb_traffic_config(bad, 2.0).ok);
        bad = QbTrafficConfigView{};
        bad.flush_interval = 60.5;
        CHECK(!validate_qb_traffic_config(bad, 2.0).ok);
        bad = QbTrafficConfigView{};
        bad.raw_window = 3599.0;
        CHECK(!validate_qb_traffic_config(bad, 2.0).ok);
        bad = QbTrafficConfigView{};
        bad.rollup_window = 7.0 * kDaySeconds - 1.0;
        CHECK(!validate_qb_traffic_config(bad, 2.0).ok);
    }

    const double now = 1767225000.0;  // fixed epoch, far from local midnight
    const auto raw = build_grid("5m", now, 2.0);
    CHECK_EQ(raw.segment, std::string("raw"));
    CHECK_EQ(raw.t1, now);
    CHECK_EQ(raw.t0, now - 300.0);
    CHECK_EQ(raw.interval, 2.0);
    CHECK(raw.buckets.empty());

    const auto hour = build_grid("3d", now, 2.0);
    CHECK_EQ(hour.segment, std::string("hour"));
    CHECK_EQ(hour.interval, 3600.0);
    CHECK_EQ(hour.buckets.size(), static_cast<std::size_t>(73));
    CHECK(hour.buckets.front() <= hour.t0);
    CHECK(hour.buckets.front() + hour.interval > hour.t0);
    CHECK(hour.buckets.back() <= hour.t1);
    CHECK(hour.buckets.front() == std::floor(hour.t0 / 3600.0) * 3600.0);

    bool threw = false;
    try {
        (void)build_grid("nope", now, 2.0);
    } catch (const std::invalid_argument&) {
        threw = true;
    }
    CHECK(threw);
    threw = false;
    try {
        (void)build_grid("all", now, 2.0);
    } catch (const std::invalid_argument&) {
        threw = true;
    }
    CHECK(threw);
    threw = false;
    try {
        (void)build_grid("1m", now, 0.0);
    } catch (const std::invalid_argument&) {
        threw = true;
    }
    CHECK(threw);

    CHECK_EQ(bucket_delta(100, 40), std::optional<std::int64_t>(60));
    CHECK(!bucket_delta(40, 100).has_value());
    CHECK(!bucket_delta(std::nullopt, 100).has_value());

    const double h0 = hour.buckets[0];
    std::vector<TrafficSamplePoint> samples;
    TrafficSamplePoint a;
    a.ts = h0 + 10.0;
    a.dl_rate = 100;
    a.up_rate = 50;
    a.dl_total = 1000;
    a.up_total = 500;
    TrafficSamplePoint b = a;
    b.ts = h0 + 20.0;
    b.dl_rate = 300;
    b.up_rate = 150;
    b.dl_total = 1200;
    b.up_total = 600;
    TrafficSamplePoint c = b;
    c.ts = h0 + 3600.0 + 5.0;
    c.dl_rate = 50;
    c.up_rate = 25;
    c.dl_total = 1400;
    c.up_total = 700;
    samples = {a, b, c};

    TrafficGrid two;
    two.name = "x";
    two.segment = "hour";
    two.interval = 3600.0;
    two.t0 = h0;
    two.t1 = h0 + 7200.0;
    two.buckets = {h0, h0 + 3600.0};
    const auto obs = aggregate_samples_by_bucket(samples, two.buckets, 3600.0);
    CHECK_EQ(obs.at(h0).dl_rate, std::optional<std::int64_t>(200));
    CHECK_EQ(obs.at(h0).up_rate, std::optional<std::int64_t>(100));
    CHECK_EQ(obs.at(h0).dl_total, std::optional<std::int64_t>(1200));
    CHECK_EQ(obs.at(h0 + 3600.0).dl_total, std::optional<std::int64_t>(1400));

    const auto rates = rate_points(obs, two);
    CHECK_EQ(rates.size(), static_cast<std::size_t>(2));
    CHECK_EQ(rates[0].dl, std::optional<std::int64_t>(200));
    const auto totals = series_totals_points(obs, two);
    CHECK(!totals[0].dl.has_value());
    CHECK_EQ(totals[1].dl, std::optional<std::int64_t>(200));
    CHECK_EQ(totals[1].up, std::optional<std::int64_t>(100));

    // Group semantics: missing member contributes 0; reset contributes 0; all-missing bucket -> null.
    std::vector<std::map<double, TrafficBucketObs>> member_obs(2);
    TrafficBucketObs oa;
    oa.dl_rate = 100;
    oa.up_rate = 10;
    oa.dl_total = 1000;
    oa.up_total = 100;
    TrafficBucketObs ob;
    ob.dl_rate = 50;
    ob.up_rate = 5;
    ob.dl_total = 2000;
    ob.up_total = 200;
    member_obs[0][h0] = oa;
    member_obs[0][h0 + 3600.0] = ob;
    member_obs[1][h0 + 3600.0] = oa;  // member 1 starts in bucket 1, no bucket 0
    TrafficGrid three = two;
    three.buckets.push_back(h0 + 7200.0);
    const auto mask = group_null_mask(member_obs, three);
    CHECK(!mask[0]);
    CHECK(!mask[1]);
    CHECK(mask[2]);
    const auto gr = group_rate_points(member_obs, three, mask);
    CHECK_EQ(gr[0].dl, std::optional<std::int64_t>(100));
    CHECK_EQ(gr[1].dl, std::optional<std::int64_t>(150));
    const auto gt = group_totals_points(member_obs, three, mask);
    CHECK_EQ(gt[0].dl, std::optional<std::int64_t>(0));
    CHECK_EQ(gt[1].dl, std::optional<std::int64_t>(1000));
    CHECK(!gt[2].dl.has_value());

    // Reset in a group bucket contributes 0 instead of a negative total.
    member_obs[1][h0] = ob;
    member_obs[1][h0 + 3600.0] = oa;  // 1000 < 2000 => reset => contribution 0
    const auto gt2 = group_totals_points(member_obs, three, mask);
    CHECK_EQ(gt2[1].dl, std::optional<std::int64_t>(1000));

    // Group aggregation from member streams.
    const auto group = aggregate_group({std::vector<TrafficSamplePoint>{a, b}, {c}}, two);
    CHECK_EQ(group.rate_points.size(), static_cast<std::size_t>(2));
    CHECK_EQ(group.rate_points[0].dl, std::optional<std::int64_t>(200));
    CHECK(!group.null_mask[0]);
}

void test_sliding_and_limits() {
    std::vector<TrafficSamplePoint> samples;
    TrafficSamplePoint p;
    p.ts = 10.0;
    p.dl_rate = 100;
    p.up_rate = 10;
    p.dl_inc = 1000;
    p.up_inc = 100;
    samples.push_back(p);
    TrafficSamplePoint q = p;
    q.ts = 20.0;
    q.dl_rate = 300;
    q.up_rate = 30;
    q.dl_inc = 2000;
    q.up_inc = 200;
    samples.push_back(q);
    const auto stats = compute_sliding_stats(samples, 0.0, 25.0);
    CHECK_EQ(stats.sample_count, static_cast<std::size_t>(2));
    CHECK_EQ(stats.dl_bytes, std::optional<std::int64_t>(3000));
    CHECK_EQ(stats.up_bytes, std::optional<std::int64_t>(300));
    CHECK(stats.dl_rate_avg.has_value() && std::fabs(*stats.dl_rate_avg - 200.0) < 1e-9);
    CHECK_EQ(stats.dl_rate_max, std::optional<std::int64_t>(300));

    const std::string torn = "0,10,20\n# comment\n100,10,20\nbroken\n-1,2,3\n200,30,40";
    const auto parsed = parse_limits_day_text(torn);
    CHECK_EQ(parsed.size(), static_cast<std::size_t>(2));  // torn tail 200 discarded
    const auto parsed2 = parse_limits_day_text(torn + "\n");
    CHECK_EQ(parsed2.size(), static_cast<std::size_t>(3));

    std::vector<LimitEvent> events = {{0, 10, 20}, {100, 30, 40}, {150, 30, 40}, {200, 50, 60}};
    const auto segments = limits_for_window(events, 50.0, 250.0);
    CHECK_EQ(segments.size(), static_cast<std::size_t>(3));
    CHECK_EQ(segments[0].ts, 50.0);
    CHECK_EQ(segments[0].up, std::optional<std::int64_t>(10));
    CHECK_EQ(segments[1].ts, 100.0);
    CHECK_EQ(segments[2].ts, 200.0);
    CHECK_EQ(limits_for_window(events, 250.0, 200.0).size(), static_cast<std::size_t>(0));

    const auto limit_stats = compute_limit_stats(segments, 50.0, 250.0);
    CHECK_EQ(limit_stats.window_s, 200.0);
    CHECK_EQ(limit_stats.covered_s, 200.0);
    CHECK(limit_stats.up_avg.has_value() && std::fabs(*limit_stats.up_avg - 30.0) < 1e-9);
    CHECK(limit_stats.down_avg.has_value() && std::fabs(*limit_stats.down_avg - 40.0) < 1e-9);
    CHECK_EQ(limit_stats.up_max, static_cast<std::int64_t>(50));

    const auto dir = fresh_dir("limits");
    SpeedLimitRecorder rec(dir.string());
    TrafficServerState unknown;
    rec.observe(unknown, 100.0);
    CHECK(!std::filesystem::exists(dir / "qb-traffic-v4"));
    TrafficServerState st;
    st.up_rate_limit = 10;
    st.dl_rate_limit = 20;
    rec.observe(st, 100.0);
    CHECK_EQ(rec.appended_events(), static_cast<std::size_t>(1));
    rec.observe(st, 101.0, true);  // dry-run zero write
    CHECK_EQ(rec.appended_events(), static_cast<std::size_t>(1));
    rec.observe(st, 102.0);  // same value -> no new event
    CHECK_EQ(rec.appended_events(), static_cast<std::size_t>(1));
    st.up_rate_limit = 30;
    rec.observe(st, 103.0);
    CHECK_EQ(rec.appended_events(), static_cast<std::size_t>(2));
    const std::string day = local_date_string(100.0);
    const auto events_file = read_limits_day(dir.string(), day);
    CHECK_EQ(events_file.size(), static_cast<std::size_t>(2));
    CHECK_EQ(events_file[1].up, static_cast<std::int64_t>(30));
    const auto window = read_limits_for_window(dir.string(), 50.0, 101.0);
    CHECK_EQ(window.size(), static_cast<std::size_t>(1));
    CHECK_EQ(window[0].up, std::optional<std::int64_t>(10));

    // Restart dedup: same value as file tail does not append.
    SpeedLimitRecorder restarted(dir.string());
    restarted.observe(st, 104.0);
    CHECK_EQ(restarted.appended_events(), static_cast<std::size_t>(0));

    // Torn tail gets a newline prefix before the next append.
    const auto torn_dir = fresh_dir("torn");
    const auto path = std::filesystem::path(limit_day_path(torn_dir.string(), day));
    write_text(path, "100,1,2");
    SpeedLimitRecorder torn_rec(torn_dir.string());
    TrafficServerState ts;
    ts.up_rate_limit = 5;
    ts.dl_rate_limit = 6;
    torn_rec.observe(ts, 200.0);
    CHECK_EQ(read_limits_day(torn_dir.string(), day).size(), static_cast<std::size_t>(2));

    // Day rollover writes a baseline carry of the previous effective value.
    const auto carry_dir = fresh_dir("carry");
    SpeedLimitRecorder carry(carry_dir.string());
    carry.observe(st, 100.0);
    const std::string d1 = local_date_string(100.0);
    const double next_day_ts = 100.0 + 30.0 * 3600.0;
    const std::string d2 = local_date_string(next_day_ts);
    CHECK(d1 != d2);
    carry.observe(st, next_day_ts);
    const auto d2_events = read_limits_day(carry_dir.string(), d2);
    CHECK_EQ(d2_events.size(), static_cast<std::size_t>(1));
    CHECK_EQ(d2_events[0].up, st.up_rate_limit);
}

void test_sampling_and_persistence() {
    const auto base = fresh_dir("persist");
    const auto state_path = base / "qb-traffic-v4" / "traffic_state.json";

    // Disabled default module: zero directory / zero file.
    {
        TrafficMonitorModule module;
        CHECK(!module.enabled());
        CHECK(!module.due(1000.0));
        const auto result = module.sample(1000.0, TrafficServerState{});
        CHECK(result.status == SampleStatus::Disabled);
        CHECK(!std::filesystem::exists(state_path));
    }
    {
        const auto disabled_dir = fresh_dir("disabled");
        auto cfg = make_config(false);
        JsonTrafficStateSlice slice((disabled_dir / "qb-traffic-v4" / "traffic_state.json").string());
        TrafficMonitorModule module(cfg, disabled_dir.string());
        module.set_state_slice(&slice);
        const auto r = module.sample(1000.0, TrafficServerState{}, true);
        CHECK(r.status == SampleStatus::Disabled);
        TrafficServerState limit_state;
        limit_state.up_rate_limit = 1;
        limit_state.dl_rate_limit = 2;
        CHECK(!module.observe_limit(limit_state, 1000.0));
        CHECK(!module.observe_limit(limit_state, 1000.0, true));
        CHECK_EQ(module.write_count(), static_cast<std::size_t>(0));
        CHECK(!std::filesystem::exists(disabled_dir / "qb-traffic-v4"));
    }

    JsonTrafficStateSlice slice(state_path.string());
    TrafficMonitorModule module(make_config(true), base.string());
    module.set_state_slice(&slice);
    const auto missing = module.restore();
    CHECK(missing.status == TrafficLoadStatus::Missing);
    CHECK(module.samples().empty());

    // Dry-run: zero write, zero state advance.
    const auto dry = module.sample(1000.0, TrafficServerState{}, true);
    CHECK(dry.status == SampleStatus::DryRun);
    CHECK(module.samples().empty());
    CHECK(!std::filesystem::exists(state_path));
    CHECK_EQ(module.write_count(), static_cast<std::size_t>(0));

    TrafficServerState s1;
    s1.alltime_dl = 100;
    s1.alltime_ul = 200;
    s1.dl_info_speed = 10;
    s1.up_info_speed = 20;
    s1.dl_info_data = 7;
    s1.up_info_data = 8;
    const auto first = module.sample(1000.0, s1);
    CHECK(first.status == SampleStatus::Accepted);
    CHECK(first.point.has_value());
    CHECK(!first.point->dl_inc.has_value());  // first sample establishes baseline only
    CHECK_EQ(first.point->dl_total, std::optional<std::int64_t>(100));
    CHECK_EQ(first.point->dl_session, std::optional<std::int64_t>(7));
    CHECK(!std::filesystem::exists(state_path));  // buffered, not flushed yet

    // Interval = multiplier(2) * main_tick(2) = 4s.
    const auto early = module.sample(1001.0, s1);
    CHECK(early.status == SampleStatus::TooEarly);
    const auto duplicate = module.sample(1000.0, s1);
    CHECK(duplicate.status == SampleStatus::Duplicate);
    const auto backwards = module.sample(999.0, s1);
    CHECK(backwards.status == SampleStatus::OutOfOrder);

    TrafficServerState s2 = s1;
    s2.alltime_dl = 160;
    s2.alltime_ul = 260;
    const auto second = module.sample(1004.0, s2);
    CHECK(second.status == SampleStatus::Accepted);
    CHECK_EQ(second.point->dl_inc, std::optional<std::int64_t>(60));
    CHECK_EQ(second.point->up_inc, std::optional<std::int64_t>(60));

    TrafficServerState s3 = s2;
    s3.alltime_dl = 120;  // counter reset
    s3.alltime_ul = 270;
    const auto third = module.sample(1008.0, s3);
    CHECK(third.status == SampleStatus::Accepted);
    CHECK(!third.point->dl_inc.has_value());
    CHECK(third.point->dl_reset);
    CHECK_EQ(third.point->up_inc, std::optional<std::int64_t>(10));

    // Unknown totals neither guess nor advance baseline.
    TrafficServerState unknown_totals = s3;
    unknown_totals.alltime_dl.reset();
    unknown_totals.alltime_ul.reset();
    const auto fourth = module.sample(1012.0, unknown_totals);
    CHECK(fourth.status == SampleStatus::Accepted);
    CHECK(!fourth.point->dl_inc.has_value());
    CHECK(!fourth.point->dl_reset);

    CHECK(module.flush(1012.0));
    CHECK_EQ(module.write_count(), static_cast<std::size_t>(1));
    CHECK(std::filesystem::exists(state_path));
    const auto raw_json = auto_qb::platform::read_text_file(state_path);
    CHECK(raw_json.find("\"version\": 1") != std::string::npos);
    CHECK(raw_json.find("dl_session") == std::string::npos);  // session totals are memory-only

    // Restart recovery: baseline + samples loaded from atomic JSON file.
    TrafficMonitorModule restarted(make_config(true), base.string());
    JsonTrafficStateSlice slice2(state_path.string());
    restarted.set_state_slice(&slice2);
    const auto loaded = restarted.restore();
    CHECK(loaded.status == TrafficLoadStatus::Ok);
    CHECK_EQ(restarted.samples().size(), static_cast<std::size_t>(4));
    CHECK_EQ(restarted.samples().back().ts, 1012.0);
    TrafficServerState s5 = s3;
    s5.alltime_dl = 130;
    s5.alltime_ul = 280;
    // next_due after restart is last_ts + interval(4).
    const auto after_restart = restarted.sample(1016.0, s5);
    CHECK(after_restart.status == SampleStatus::Accepted);
    CHECK_EQ(after_restart.point->dl_inc, std::optional<std::int64_t>(10));
    CHECK_EQ(after_restart.point->up_inc, std::optional<std::int64_t>(10));

    // Save failure keeps in-memory samples and records diagnostic.
    {
        auto mem = std::make_unique<MemoryTrafficStateSlice>();
        mem->set_save_fails(true);
        TrafficMonitorModule failing(make_config(true), base.string());
        failing.set_state_slice(mem.get());
        CHECK(failing.sample(2000.0, s1).status == SampleStatus::Accepted);
        CHECK(!failing.flush(2000.0));
        CHECK(!failing.diagnostic().empty());
        CHECK_EQ(failing.samples().size(), static_cast<std::size_t>(1));
        CHECK_EQ(failing.write_count(), static_cast<std::size_t>(0));
    }

    // raw_window retention: old raw samples pruned, baseline kept.
    {
        const auto retention_dir = fresh_dir("retention");
        TrafficMonitorModule retaining(make_config(true, 2, 3600.0), retention_dir.string());
        CHECK(retaining.sample(10000.0, s1).status == SampleStatus::Accepted);
        CHECK(retaining.sample(20000.0, s2).status == SampleStatus::Accepted);  // gap 10000s > raw_window
        CHECK_EQ(retaining.samples().size(), static_cast<std::size_t>(1));
        CHECK_EQ(retaining.samples()[0].ts, 20000.0);
        CHECK(retaining.samples()[0].dl_inc.has_value());  // baseline survived pruning
    }
}

void test_corrupt_and_json_compat() {
    const std::string corrupt = "{not json";
    const auto result = deserialize_traffic_state_text(corrupt);
    CHECK(result.status == TrafficLoadStatus::Corrupt);
    CHECK(!result.diagnostic.empty());

    const auto dir = fresh_dir("corrupt");
    const auto path = dir / "qb-traffic-v4" / "traffic_state.json";
    write_text(path, corrupt);
    JsonTrafficStateSlice slice(path.string());
    TrafficMonitorModule module(make_config(true), dir.string());
    module.set_state_slice(&slice);
    const auto restored = module.restore();
    CHECK(restored.status == TrafficLoadStatus::Corrupt);
    CHECK(module.samples().empty());
    CHECK(!module.diagnostic().empty());
    CHECK_EQ(auto_qb::platform::read_text_file(path), corrupt);  // corruption preserved for diagnosis

    // Malformed rows are skipped; out-of-order and duplicate timestamps normalize.
    const std::string partial = R"({
      "version": 1,
      "samples": [
        {"ts": 20.0, "dl_total": 200},
        {"ts": "bad"},
        {"ts": 10.0, "dl_total": 100},
        {"ts": 20.0, "dl_total": 250},
        {"ts": 30.0, "dl_total": 300, "dl_rate": "oops"}
      ]
    })";
    const auto normalized = deserialize_traffic_state_text(partial);
    CHECK(normalized.status == TrafficLoadStatus::Ok);
    CHECK_EQ(normalized.state.samples.size(), static_cast<std::size_t>(2));
    CHECK_EQ(normalized.state.samples[0].ts, 10.0);
    CHECK_EQ(normalized.state.samples[1].ts, 20.0);
    CHECK_EQ(normalized.state.samples[1].dl_total, std::optional<std::int64_t>(250));
    CHECK(normalized.diagnostic.find("跳过") != std::string::npos);
    CHECK(normalized.diagnostic.find("去重") != std::string::npos);

    const auto future = deserialize_traffic_state_text(R"({"version": 99, "samples": []})");
    CHECK(future.status == TrafficLoadStatus::Corrupt);
}

void test_snapshot_views_and_config() {
    CHECK_EQ(TrafficMonitorModule::derive_state("off", "ok"), std::string("off"));
    CHECK_EQ(TrafficMonitorModule::derive_state("ok", "stale"), std::string("stale"));
    CHECK_EQ(TrafficMonitorModule::derive_state("ok", "disabled"), std::string("disabled"));
    CHECK_EQ(TrafficMonitorModule::derive_state("ok", "dry_run"), std::string("dry_run"));
    CHECK_EQ(TrafficMonitorModule::derive_state("ok", "ok"), std::string("ok"));

    const auto base = fresh_dir("snapshot");
    const double now = 1767225000.0;
    auto cfg = make_config(true, 1, 86400.0);
    // Use a dedicated day so history assertions are deterministic.
    TrafficMonitorModule module(cfg, base.string());
    TrafficServerState s1;
    s1.alltime_dl = 100;
    s1.alltime_ul = 200;
    s1.dl_info_speed = 10;
    s1.up_info_speed = 20;
    TrafficServerState s2;
    s2.alltime_dl = 400;
    s2.alltime_ul = 500;
    s2.dl_info_speed = 30;
    s2.up_info_speed = 40;
    CHECK(module.sample(now, s1).status == SampleStatus::Accepted);
    CHECK(module.sample(now + 2.0, s2).status == SampleStatus::Accepted);

    const auto snap = module.build_snapshot(now + 2.0);
    CHECK_EQ(snap.source_state, std::string("ok"));
    CHECK_EQ(snap.state, std::string("disabled"));  // no speed-policy limit publisher yet
    CHECK_EQ(snap.sample_count, static_cast<std::size_t>(2));
    CHECK_EQ(snap.day_up, static_cast<std::int64_t>(300));
    CHECK_EQ(snap.day_down, static_cast<std::int64_t>(300));
    CHECK(!snap.history.empty());

    // Segment isolation: source publish keeps limit segment; limit publish keeps source history.
    module.publish_source(snap);
    CHECK(module.snapshot().has_value());
    module.publish_limit({TrafficLimitSegmentView{now, 111, 222}}, "ok");
    const auto with_limit = module.snapshot();
    CHECK(with_limit.has_value());
    CHECK_EQ(with_limit->state, std::string("ok"));
    CHECK_EQ(with_limit->limits.size(), static_cast<std::size_t>(1));
    CHECK_EQ(with_limit->day_up, static_cast<std::int64_t>(300));
    module.publish_source(snap);
    CHECK_EQ(module.snapshot()->limits.size(), static_cast<std::size_t>(1));
    CHECK_EQ(module.snapshot()->state, std::string("ok"));
    module.publish_limit({TrafficLimitSegmentView{now, 333, 444}}, "dry_run");
    CHECK_EQ(module.snapshot()->state, std::string("dry_run"));
    CHECK_EQ(module.snapshot()->history.size(), snap.history.size());

    // F10: speed-curve segment, source refresh and legacy limit segment are isolated.
    auto_qb::contracts::SpeedCurveLimitView speed_view;
    speed_view.ts = now + 1.0;
    speed_view.date = "2026-01-01";
    speed_view.state = "ok";
    speed_view.upload_kib = 123;
    speed_view.download_kib = 456;
    speed_view.actual_upload_kib = 120;
    speed_view.actual_download_kib = 450;
    speed_view.wrote = true;
    speed_view.state_saved = true;
    speed_view.error.clear();
    module.publish_speed_curve(speed_view);
    const auto with_speed = module.snapshot();
    CHECK(with_speed.has_value());
    CHECK_EQ(with_speed->speed_curve.upload_kib, std::optional<int>(123));
    CHECK_EQ(with_speed->speed_curve.download_kib, std::optional<int>(456));
    CHECK(with_speed->speed_curve.wrote);
    CHECK(with_speed->speed_curve.state_saved);
    CHECK_EQ(with_speed->limit_state, std::string("ok"));
    CHECK_EQ(with_speed->state, std::string("ok"));
    CHECK_EQ(module.execution_history().back().action, std::string("publish_speed_curve"));
    CHECK_EQ(module.execution_history().back().status, std::string("ok"));
    CHECK(module.execution_history().back().persisted);
    CHECK_EQ(module.execution_history().back().added_samples, static_cast<std::size_t>(1));

    module.publish_source(snap);
    const auto after_source = module.snapshot();
    CHECK_EQ(after_source->speed_curve.upload_kib, std::optional<int>(123));
    CHECK_EQ(after_source->speed_curve.download_kib, std::optional<int>(456));
    CHECK_EQ(after_source->history.size(), snap.history.size());
    CHECK_EQ(after_source->day_up, snap.day_up);
    CHECK_EQ(after_source->limit_state, std::string("ok"));
    CHECK_EQ(after_source->state, std::string("ok"));

    module.publish_limit({TrafficLimitSegmentView{now + 2.0, 777, 888}}, "dry_run");
    const auto after_legacy_limit = module.snapshot();
    CHECK_EQ(after_legacy_limit->speed_curve.upload_kib, std::optional<int>(123));
    CHECK_EQ(after_legacy_limit->speed_curve.download_kib, std::optional<int>(456));
    CHECK_EQ(after_legacy_limit->limits.size(), std::size_t(1));
    CHECK_EQ(after_legacy_limit->limit_state, std::string("dry_run"));
    CHECK_EQ(after_legacy_limit->state, std::string("dry_run"));
    CHECK_EQ(module.execution_history().back().action, std::string("publish_limit"));
    CHECK_EQ(module.execution_history().back().status, std::string("dry_run"));

    const auto rebuilt = module.build_snapshot(now + 3.0);
    CHECK_EQ(rebuilt.speed_curve.upload_kib, std::optional<int>(123));
    CHECK_EQ(rebuilt.speed_curve.download_kib, std::optional<int>(456));
    CHECK_EQ(rebuilt.limit_state, std::string("dry_run"));
    CHECK_EQ(rebuilt.history.size(), snap.history.size());

    // Read-only window view: raw has sample points, hour aggregates buckets, zero writes.
    const auto writes_before = module.write_count();
    const auto raw_view = module.view("1m", now + 10.0);
    CHECK_EQ(raw_view.sample_count, static_cast<std::size_t>(2));
    CHECK_EQ(raw_view.rate_points.size(), static_cast<std::size_t>(2));
    CHECK_EQ(raw_view.totals_points.size(), static_cast<std::size_t>(2));
    CHECK(!raw_view.empty);
    CHECK_EQ(raw_view.stats.dl_bytes, std::optional<std::int64_t>(300));
    const auto hour_view = module.view("3d", now + 10.0);
    CHECK_EQ(hour_view.grid.segment, std::string("hour"));
    CHECK_EQ(hour_view.rate_points.size(), hour_view.grid.buckets.size());
    CHECK_EQ(module.write_count(), writes_before);
    CHECK(module.view("30d", 0.0).empty);

    // Group view aggregation is also read-only.
    const auto group_view = module.view_group("3d", now + 10.0, {module.samples(), {}});
    CHECK(!group_view.null_mask.empty());
    CHECK_EQ(group_view.sample_count, static_cast<std::size_t>(2));

    // Disabled snapshot derives off.
    TrafficMonitorModule off_module(make_config(false), base.string());
    const auto off_snap = off_module.build_snapshot(now);
    CHECK_EQ(off_snap.state, std::string("off"));
    CHECK_EQ(off_snap.source_state, std::string("off"));

    // Config runtime validation + parse into ConfigView.
    using auto_qb::config_runtime::validate_config;
    CHECK(!validate_config(Json::parse(R"({"config":{"qb_traffic":{"sample_interval_multiplier":true}}})")).empty());
    CHECK(!validate_config(Json::parse(R"({"config":{"qb_traffic":{"sample_interval_multiplier":1.0}}})")).empty());
    CHECK(!validate_config(Json::parse(R"({"config":{"qb_traffic":{"sample_interval_multiplier":0}}})")).empty());
    CHECK(!validate_config(Json::parse(R"({"config":{"qb_traffic":{"sample_interval_multiplier":-1}}})")).empty());
    CHECK(validate_config(Json::parse(R"({"config":{"qb_traffic":{"sample_interval_multiplier":1}}})")).empty());
    CHECK(!validate_config(Json::parse(R"({"config":{"qb_traffic":{"sample_interval_multiplier":301},"main_tick":"2S"}})")).empty());
    CHECK(validate_config(Json::parse(R"({"config":{"qb_traffic":{"sample_interval_multiplier":300},"main_tick":"2S"}})")).empty());
    CHECK(!validate_config(Json::parse(R"({"config":{"qb_traffic":{"flush_interval":"90.5S"}}})")).empty());
    CHECK(!validate_config(Json::parse(R"({"config":{"qb_traffic":{"flush_interval":"59S"}}})")).empty());
    CHECK(!validate_config(Json::parse(R"({"config":{"qb_traffic":{"flush_interval":"3601S"}}})")).empty());
    CHECK(validate_config(Json::parse(R"({"config":{"qb_traffic":{"flush_interval":"3600S"}}})")).empty());
    CHECK(!validate_config(Json::parse(R"({"config":{"qb_traffic":{"raw_window":"91D"}}})")).empty());
    CHECK(validate_config(Json::parse(R"({"config":{"qb_traffic":{"raw_window":"90D"}}})")).empty());
    CHECK(!validate_config(Json::parse(R"({"config":{"qb_traffic":{"sample_interval":"30S"}}})")).empty());
    CHECK(!validate_config(Json::parse(R"({"config":{"traffic_source":{"provider":"traffic_monitor"}}})")).empty());
    CHECK(validate_config(Json::parse(
              R"({"config":{"traffic_source":{"enabled":false}}})")).empty());
    CHECK(!validate_config(Json::parse(
              R"({"config":{"traffic_source":{"traffic_monitor":{"dat_path":123}}}})")).empty());
    CHECK(validate_config(Json::parse(
              R"({"config":{"traffic_source":{"provider":"traffic_monitor","traffic_monitor":{"dat_path":"/tmp/t.dat"},"global_traffic_monitor":{"notify_cooldown_s":0}}}})"))
              .empty());
    CHECK(!validate_config(Json::parse(
              R"({"config":{"traffic_source":{"provider":"traffic_monitor","traffic_monitor":{"dat_path":"/tmp/t.dat"},"global_traffic_monitor":{"notify_cooldown_s":86401}}}})"))
              .empty());
    CHECK(!validate_config(Json::parse(
              R"({"config":{"traffic_source":{"provider":"traffic_monitor","traffic_monitor":{"dat_path":"/tmp/t.dat"},"global_traffic_monitor":{"tool_dir":123}}}})"))
              .empty());
    CHECK(!validate_config(Json::parse(
              R"({"config":{"traffic_source":{"provider":"traffic_monitor","traffic_monitor":{"dat_path":"/tmp/t.dat"},"global_traffic_monitor":{"tool_exe":true}}}})"))
              .empty());
    // provider 三值白名单: cpp provider 放行, 其余拒。
    CHECK(validate_config(Json::parse(
              R"({"config":{"traffic_source":{"enabled":false,"provider":"global_traffic_monitor_cpp"}}})"))
              .empty());
    CHECK(!validate_config(Json::parse(
              R"({"config":{"traffic_source":{"enabled":false,"provider":"global_traffic_monitor_x"}}})"))
              .empty());
    // caliber 白名单: total 放行, 其余拒。
    CHECK(validate_config(Json::parse(
              R"({"config":{"traffic_source":{"enabled":false,"caliber":"total"}}})")).empty());
    CHECK(!validate_config(Json::parse(
              R"({"config":{"traffic_source":{"enabled":false,"caliber":"lan"}}})")).empty());
    // caliber falsey 兜底 wan: null/false/0/空串 放行(对齐 Python `spec.get("caliber") or "wan"`)。
    CHECK(validate_config(Json::parse(
              R"({"config":{"traffic_source":{"enabled":false,"caliber":null}}})")).empty());
    CHECK(validate_config(Json::parse(
              R"({"config":{"traffic_source":{"enabled":false,"caliber":false}}})")).empty());
    CHECK(validate_config(Json::parse(
              R"({"config":{"traffic_source":{"enabled":false,"caliber":0}}})")).empty());
    CHECK(validate_config(Json::parse(
              R"({"config":{"traffic_source":{"enabled":false,"caliber":""}}})")).empty());
    CHECK(validate_config(Json::parse(
              R"({"config":{"traffic_source":{"enabled":false,"caliber":"wan"}}})")).empty());
    // cpp 子段: 仅认 tool_dir/tool_exe, 未知键/非字符串拒。
    {
        const Json probe = Json::parse(
            R"({"config":{"traffic_source":{"enabled":false,"global_traffic_monitor_cpp":{"tool_dir":"/opt/g","tool_exe":"g.exe"}}}})");
        CHECK(validate_config(probe).empty());
    }
    // cpp 子段: 未知键 / 非字符串值 拒。
    CHECK(!validate_config(Json::parse(
              R"({"config":{"traffic_source":{"enabled":false,"global_traffic_monitor_cpp":{"data_dir":"/x"}}}})"))
              .empty());
    CHECK(!validate_config(Json::parse(
              R"({"config":{"traffic_source":{"enabled":false,"global_traffic_monitor_cpp":{"tool_dir":123}}}})"))
              .empty());

    const auto cfg_dir = fresh_dir("config_file");
    std::filesystem::create_directories(cfg_dir);
    const auto yaml_path = cfg_dir / "config.yml";
    {
        std::ofstream out(yaml_path, std::ios::binary);
        out << "config:\n"
               "  main_tick: 2S\n"
               "  qb_traffic:\n"
               "    enabled: true\n"
               "    sample_interval_multiplier: 3\n"
               "    flush_interval: 120S\n"
               "    raw_window: 24H\n"
               "    rollup_window: 30D\n"
               "  traffic_source:\n"
               "    provider: traffic_monitor\n"
               "    refresh_interval: 600S\n"
               "    traffic_monitor:\n"
               "      dat_path: /tmp/traffic.dat\n"
               "    global_traffic_monitor:\n"
               "      tool_dir: /opt/qb-tool/bin\n"
               "      tool_exe: qb-speed-limit\n";
    }
    const auto loaded_cfg = auto_qb::config_runtime::load_config_file(yaml_path.string());
    CHECK(loaded_cfg.errors.empty());
    CHECK(loaded_cfg.config != nullptr);
    if (loaded_cfg.config) {
        CHECK(loaded_cfg.config->qb_traffic.has_value());
        if (loaded_cfg.config->qb_traffic) {
            CHECK(loaded_cfg.config->qb_traffic->enabled);
            CHECK_EQ(loaded_cfg.config->qb_traffic->sample_interval_multiplier, 3);
            CHECK_EQ(loaded_cfg.config->qb_traffic->flush_interval, 120.0);
            CHECK_EQ(loaded_cfg.config->qb_traffic->raw_window, 86400.0);
            CHECK_EQ(loaded_cfg.config->qb_traffic->rollup_window, 2592000.0);
        }
        CHECK_EQ(loaded_cfg.config->traffic_source.provider, std::string("traffic_monitor"));
        CHECK_EQ(loaded_cfg.config->traffic_source.refresh_interval, 600.0);
        CHECK_EQ(loaded_cfg.config->traffic_source.caliber, std::string("wan"));
        CHECK_EQ(loaded_cfg.config->traffic_source.traffic_monitor.dat_path, std::string("/tmp/traffic.dat"));
        CHECK_EQ(loaded_cfg.config->traffic_source.global_traffic_monitor.tool_dir,
                 std::string("/opt/qb-tool/bin"));
        CHECK_EQ(loaded_cfg.config->traffic_source.global_traffic_monitor.tool_exe,
                 std::string("qb-speed-limit"));
    }
    const auto cpp_yaml = cfg_dir / "cpp.yml";
    {
        std::ofstream out(cpp_yaml, std::ios::binary);
        out << "config:\n"
               "  traffic_source:\n"
               "    provider: global_traffic_monitor_cpp\n"
               "    caliber: total\n"
               "    global_traffic_monitor_cpp:\n"
               "      tool_dir: /opt/g-cpp\n"
               "      tool_exe: gtm-cpp.exe\n";
    }
    const auto cpp_cfg = auto_qb::config_runtime::load_config_file(cpp_yaml.string());
    CHECK(cpp_cfg.errors.empty());
    CHECK(cpp_cfg.config != nullptr);
    if (cpp_cfg.config) {
        CHECK_EQ(cpp_cfg.config->traffic_source.provider, std::string("global_traffic_monitor_cpp"));
        CHECK_EQ(cpp_cfg.config->traffic_source.caliber, std::string("total"));
        CHECK_EQ(cpp_cfg.config->traffic_source.global_traffic_monitor_cpp.tool_dir,
                 std::string("/opt/g-cpp"));
        CHECK_EQ(cpp_cfg.config->traffic_source.global_traffic_monitor_cpp.tool_exe,
                 std::string("gtm-cpp.exe"));
        CHECK_EQ(cpp_cfg.config->traffic_source.global_traffic_monitor.tool_dir, std::string(""));
    }
}

void test_all_window_and_irregular_buckets() {
    // 31-day month end: the last bucket must use the real next-month boundary, not
    // month_start + 30d; all-window stats must cover the whole last month.
    const auto dir = fresh_dir("all_window");
    auto cfg = make_config(true, 1, 90.0 * kDaySeconds, 60.0, 2.0);
    TrafficMonitorModule module(cfg, dir.string());
    TrafficServerState s1;
    s1.alltime_dl = 100;
    s1.alltime_ul = 200;
    s1.dl_info_speed = 10;
    s1.up_info_speed = 20;
    TrafficServerState s2 = s1;
    s2.alltime_dl = 160;
    s2.alltime_ul = 260;
    s2.dl_info_speed = 20;
    s2.up_info_speed = 30;
    TrafficServerState s3 = s1;
    s3.alltime_dl = 300;
    s3.alltime_ul = 400;
    s3.dl_info_speed = 40;
    s3.up_info_speed = 50;
    const double jan31 = local_ts(2025, 1, 31, 12, 0);
    const double feb1 = local_ts(2025, 2, 1, 12, 0);
    const double mar31 = local_ts(2025, 3, 31, 12, 0);
    CHECK(module.sample(jan31, s1).status == SampleStatus::Accepted);
    CHECK(module.sample(feb1, s2).status == SampleStatus::Accepted);
    const auto mar_sample = module.sample(mar31, s3);
    CHECK(mar_sample.status == SampleStatus::Accepted);
    CHECK_EQ(mar_sample.point->dl_inc, std::optional<std::int64_t>(140));
    CHECK_EQ(mar_sample.point->up_inc, std::optional<std::int64_t>(140));

    const auto all = module.view("all", mar31 + 10.0);
    CHECK_EQ(all.grid.segment, std::string("month"));
    CHECK_EQ(all.grid.buckets.size(), static_cast<std::size_t>(3));
    CHECK_EQ(all.grid.t0, local_ts(2025, 1, 1, 0, 0));
    CHECK_EQ(all.grid.t1, local_ts(2025, 4, 1, 0, 0));
    CHECK_EQ(all.sample_count, static_cast<std::size_t>(3));
    CHECK_EQ(all.stats.dl_bytes, std::optional<std::int64_t>(200));
    CHECK_EQ(all.stats.up_bytes, std::optional<std::int64_t>(200));
    CHECK_EQ(all.rate_points.size(), static_cast<std::size_t>(3));
    CHECK_EQ(all.rate_points[0].dl, std::optional<std::int64_t>(10));
    CHECK_EQ(all.rate_points[1].dl, std::optional<std::int64_t>(20));
    CHECK_EQ(all.rate_points[2].dl, std::optional<std::int64_t>(40));
    CHECK_EQ(all.rate_points[2].up, std::optional<std::int64_t>(50));
    CHECK_EQ(all.totals_points.size(), static_cast<std::size_t>(3));
    CHECK(!all.totals_points[0].dl.has_value());
    CHECK_EQ(all.totals_points[1].dl, std::optional<std::int64_t>(60));
    CHECK_EQ(all.totals_points[2].dl, std::optional<std::int64_t>(140));

    // Group all-window shares the same whole-month boundary and includes month-end rows.
    std::vector<TrafficSamplePoint> other;
    TrafficSamplePoint m2a;
    m2a.ts = jan31 + 3600.0;
    m2a.dl_rate = 5;
    m2a.up_rate = 6;
    m2a.dl_total = 200;
    m2a.up_total = 300;
    TrafficSamplePoint m2b = m2a;
    m2b.ts = feb1 + 3600.0;
    m2b.dl_rate = 7;
    m2b.up_rate = 8;
    m2b.dl_total = 230;
    m2b.up_total = 330;
    m2b.dl_inc = 30;
    m2b.up_inc = 30;
    TrafficSamplePoint m2c = m2b;
    m2c.ts = mar31 + 3600.0;
    m2c.dl_rate = 9;
    m2c.up_rate = 10;
    m2c.dl_total = 250;
    m2c.up_total = 350;
    m2c.dl_inc = 20;
    m2c.up_inc = 20;
    other = {m2a, m2b, m2c};
    const auto group_all = module.view_group("all", mar31 + 10.0, {module.samples(), other});
    CHECK_EQ(group_all.grid.buckets.size(), static_cast<std::size_t>(3));
    CHECK_EQ(group_all.sample_count, static_cast<std::size_t>(6));
    CHECK_EQ(group_all.stats.dl_bytes, std::optional<std::int64_t>(250));
    CHECK_EQ(group_all.stats.up_bytes, std::optional<std::int64_t>(250));
    CHECK_EQ(group_all.rate_points.size(), static_cast<std::size_t>(3));
    CHECK_EQ(group_all.null_mask.size(), static_cast<std::size_t>(3));
    CHECK(!group_all.null_mask[0] && !group_all.null_mask[1] && !group_all.null_mask[2]);
    CHECK_EQ(group_all.rate_points[0].dl, std::optional<std::int64_t>(15));
    CHECK_EQ(group_all.rate_points[1].dl, std::optional<std::int64_t>(27));
    CHECK_EQ(group_all.rate_points[2].dl, std::optional<std::int64_t>(49));
    CHECK_EQ(group_all.totals_points[1].dl, std::optional<std::int64_t>(90));
    CHECK_EQ(group_all.totals_points[2].dl, std::optional<std::int64_t>(160));

    // Synthetic irregular 25h day: last bucket right edge is the real 90000s boundary.
    std::vector<TrafficSamplePoint> late;
    TrafficSamplePoint late_sample;
    late_sample.ts = 86400.0 + 1800.0;  // 24.5h into a 25h day
    late_sample.dl_rate = 11;
    late_sample.up_rate = 12;
    late_sample.dl_total = 50;
    late_sample.up_total = 60;
    late = {late_sample};
    const auto late_obs = aggregate_samples_by_bucket(late, {0.0}, 86400.0, 90000.0);
    CHECK(late_obs.find(0.0) != late_obs.end());
    CHECK_EQ(late_obs.at(0.0).dl_rate, std::optional<std::int64_t>(11));

#ifndef _WIN32
    // Real DST fall-back day (25h) in America/New_York when tzdata is present.
    const char* old_tz = std::getenv("TZ");
    const std::string saved_tz = old_tz ? old_tz : "";
    setenv("TZ", "America/New_York", 1);
    tzset();
    const double dst_start = local_ts(2025, 11, 2, 0, 0);
    const double dst_end = local_ts(2025, 11, 3, 0, 0);
    if (dst_end - dst_start == 25.0 * 3600.0) {
        const double dst_now = local_ts(2025, 11, 2, 12, 0);
        const auto day_grid = build_grid("6mo", dst_now, 2.0);
        CHECK(!day_grid.buckets.empty());
        CHECK_EQ(day_grid.buckets.back(), dst_start);
        CHECK_EQ(bucket_series_end(day_grid), dst_end);
        TrafficSamplePoint dst_sample = late_sample;
        dst_sample.ts = local_ts(2025, 11, 2, 23, 30);
        const auto dst_obs =
            aggregate_samples_by_bucket({dst_sample}, day_grid.buckets, day_grid.interval, bucket_series_end(day_grid));
        CHECK(dst_obs.find(dst_start) != dst_obs.end());
        CHECK_EQ(dst_obs.at(dst_start).dl_rate, std::optional<std::int64_t>(11));
    }
    if (old_tz) setenv("TZ", saved_tz.c_str(), 1);
    else unsetenv("TZ");
    tzset();
#endif
}

void test_auto_flush_and_invalid_time() {
    // F3: auto flush at flush_interval persists and records accepted_persisted.
    const auto flush_dir = fresh_dir("auto_flush");
    auto flush_cfg = make_config(true, 30, 3600.0, 60.0, 2.0);  // effective interval 60s
    TrafficMonitorModule auto_flusher(flush_cfg, flush_dir.string());
    const auto state_path = flush_dir / "qb-traffic-v4" / "traffic_state.json";
    JsonTrafficStateSlice flush_slice(state_path.string());
    auto_flusher.set_state_slice(&flush_slice);
    TrafficServerState s1;
    s1.alltime_dl = 100;
    s1.alltime_ul = 200;
    s1.dl_info_speed = 10;
    s1.up_info_speed = 20;
    TrafficServerState s2 = s1;
    s2.alltime_dl = 300;
    s2.alltime_ul = 400;
    s2.dl_info_speed = 30;
    s2.up_info_speed = 40;
    const auto first = auto_flusher.sample(1000.0, s1);
    CHECK(first.status == SampleStatus::Accepted);
    CHECK(!first.persisted);
    CHECK_EQ(auto_flusher.write_count(), static_cast<std::size_t>(0));
    const auto second = auto_flusher.sample(1060.0, s2);
    CHECK(second.status == SampleStatus::Accepted);
    CHECK(second.persisted);
    CHECK_EQ(auto_flusher.write_count(), static_cast<std::size_t>(1));
    CHECK(std::filesystem::exists(state_path));
    const auto restored = deserialize_traffic_state_text(auto_qb::platform::read_text_file(state_path));
    CHECK(restored.status == TrafficLoadStatus::Ok);
    CHECK(restored.state.has_last_sample);
    CHECK_EQ(restored.state.last_sample_ts, 1060.0);
    CHECK_EQ(restored.state.samples.size(), static_cast<std::size_t>(2));
    CHECK_EQ(restored.state.samples.back().dl_total, std::optional<std::int64_t>(300));
    CHECK_EQ(restored.state.samples.back().dl_inc, std::optional<std::int64_t>(200));
    const auto& history = auto_flusher.execution_history();
    CHECK(!history.empty());
    CHECK_EQ(history.back().action, std::string("sample"));
    CHECK_EQ(history.back().status, std::string("accepted_persisted"));
    CHECK(history.back().persisted);

    // F4: NaN / +Inf / negative sample times are rejected without advancing state.
    const auto invalid_dir = fresh_dir("invalid_time");
    TrafficMonitorModule guarded(make_config(true, 2, 3600.0, 60.0, 2.0), invalid_dir.string());
    CHECK(guarded.sample(2000.0, s1).status == SampleStatus::Accepted);
    const std::size_t size_before = guarded.samples().size();
    const double last_before = guarded.state().last_sample_ts;
    for (const double bad : {std::numeric_limits<double>::quiet_NaN(),
                             std::numeric_limits<double>::infinity(), -1.0}) {
        const auto rejected = guarded.sample(bad, s2);
        CHECK(rejected.status == SampleStatus::OutOfOrder);
        CHECK(!rejected.point.has_value());
        CHECK_EQ(guarded.samples().size(), size_before);
        CHECK_EQ(guarded.state().last_sample_ts, last_before);
        CHECK(guarded.execution_history().back().detail.find("采样时间非法") != std::string::npos);
    }
    // Original cadence (4s) still governs the next valid sample.
    CHECK(guarded.sample(2003.0, s2).status == SampleStatus::TooEarly);
    CHECK(guarded.sample(2004.0, s2).status == SampleStatus::Accepted);
}

void test_anomaly_segment_isolation() {
    auto cfg = make_config(true);
    TrafficMonitorModule module(cfg, fresh_dir("anomaly-isolation").string());

    auto_qb::contracts::TrafficSnapshotView source;
    source.source_state = "ok";
    source.state = "ok";
    source.day_up = 111;
    source.day_down = 222;
    auto_qb::contracts::TrafficHistoryRowView h;
    h.date = "2026-01-01";
    h.up = 111;
    h.down = 222;
    source.history.push_back(h);

    // 先发布旧异常段, 再整份替换来源段: anomaly 不得被擦除(C1 段隔离)。
    module.publish_anomaly(auto_qb::contracts::WebJson{{"up_bytes", 42}});
    module.publish_source(source);
    const auto after_source = module.snapshot();
    CHECK(after_source.has_value());
    CHECK(after_source->anomaly.has_value());
    CHECK_EQ(after_source->anomaly->value("up_bytes", 0), 42);
    // source/history 段由来源发布持有, 不被异常段发布反擦。
    CHECK_EQ(after_source->history.size(), static_cast<std::size_t>(1));
    CHECK_EQ(after_source->day_up, static_cast<std::int64_t>(111));

    // publish_anomaly 不动 source/history/limit。
    module.publish_anomaly(auto_qb::contracts::WebJson{{"up_bytes", 55}});
    const auto after_anomaly = module.snapshot();
    CHECK_EQ(after_anomaly->history.size(), static_cast<std::size_t>(1));
    CHECK_EQ(after_anomaly->day_up, static_cast<std::int64_t>(111));
    CHECK_EQ(after_anomaly->anomaly->value("up_bytes", 0), 55);

    // 显式发布 null 清空异常段。
    module.publish_anomaly(std::optional<auto_qb::contracts::WebJson>(
        auto_qb::contracts::WebJson(nullptr)));
    const auto after_clear = module.snapshot();
    CHECK(after_clear->anomaly.has_value() && after_clear->anomaly->is_null());
}

void test_parse_server_state() {
    const Json state = Json::parse(R"({
        "dl_info_speed": 1024, "up_info_speed": 2048,
        "alltime_dl": 100000, "alltime_ul": 200000,
        "dl_info_data": 300, "up_info_data": 400,
        "up_rate_limit": 0, "dl_rate_limit": -1,
        "dht_nodes": 42
    })");
    const auto parsed = parse_server_state(state);
    CHECK_EQ(parsed.dl_info_speed.value_or(-1), 1024);
    CHECK_EQ(parsed.up_info_speed.value_or(-1), 2048);
    CHECK_EQ(parsed.alltime_dl.value_or(-1), 100000);
    CHECK_EQ(parsed.alltime_ul.value_or(-1), 200000);
    CHECK_EQ(parsed.dl_info_data.value_or(-1), 300);
    CHECK_EQ(parsed.up_info_data.value_or(-1), 400);
    CHECK_EQ(parsed.up_rate_limit.value_or(-1), 0);
    CHECK_EQ(parsed.dl_rate_limit.value_or(-1), -1);

    const auto partial = parse_server_state(Json::parse(R"({"dl_info_speed":null,"alltime_dl":"bad"})"));
    CHECK(!partial.dl_info_speed.has_value());
    CHECK(!partial.alltime_dl.has_value());
    CHECK(!partial.up_info_speed.has_value());
    CHECK(parse_server_state(Json::array()).dl_info_speed.has_value() == false);
}

}  // namespace

int main() {
    test_parse_server_state();
    test_grid_and_aggregation();
    test_sliding_and_limits();
    test_sampling_and_persistence();
    test_corrupt_and_json_compat();
    test_snapshot_views_and_config();
    test_all_window_and_irregular_buckets();
    test_auto_flush_and_invalid_time();
    test_anomaly_segment_isolation();
    return auto_qb::test::finish("traffic_monitor");
}