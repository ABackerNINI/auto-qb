#include <limits>
#include <string>
#include <vector>

#include "doctest/doctest.h"

#include "gtm/day_series.hpp"
#include "gtm/import_merge.hpp"
#include "gtm/notify_event.hpp"
#include "test_3a_support.hpp"

TEST_CASE("import only fills missing historical dates and marks imported") {
    gtm::test::TempDir dir("import");
    gtm::DaySeries series(dir.file("history_traffic.tsv"));
    gtm::State state;
    state.day = "2026-12-27";
    state.day_up = 5000;
    state.day_down = 6000;
    state.day_wan_up = 5000;
    state.day_wan_down = 6000;
    state.wan_available = true;

    gtm::DayRow existing;
    existing.date = "2026-12-26";
    existing.total_up = 999;
    existing.total_down = 888;
    existing.wan_up = 999;
    existing.wan_down = 888;
    series.upsert(existing);

    const std::vector<gtm::ImportRow> rows{
        {"2026-12-26", 111, 222},  // 已有日期不动
        {"2026-12-25", 1000, 2000},
        {"2026-12-24", 300, 400},
        {"bad-date", 1, 1},
        {"2026-12-24", 5, 5},  // 重复日期
    };
    const auto result = gtm::merge_import(series, state, rows, "2026-12-27");
    CHECK(result.ok);
    CHECK(result.added_days == 2);
    CHECK(result.skipped_existing_days == 1);
    CHECK(result.rejected_rows == 2);
    CHECK(series.find("2026-12-26")->total_up == 999);
    const auto* old = series.find("2026-12-25");
    REQUIRE(old != nullptr);
    CHECK(old->total_up == 1000);
    CHECK(old->wan_up == 1000);
    CHECK_FALSE(old->lan_up.has_value());
    CHECK(old->imported);
}

TEST_CASE("import today tops up WAN once per natural day and is idempotent") {
    gtm::test::TempDir dir("import-today");
    gtm::DaySeries series(dir.file("history_traffic.tsv"));
    gtm::State state;
    state.day = "2026-12-27";
    state.day_up = 10000;
    state.day_down = 20000;
    state.day_wan_up = 10000;
    state.day_wan_down = 20000;
    state.day_lan_up = 0;
    state.day_lan_down = 0;
    state.wan_available = true;

    const std::vector<gtm::ImportRow> rows{{"2026-12-27", 15000, 23000}};
    auto result = gtm::merge_import(series, state, rows, "2026-12-27");
    CHECK(result.ok);
    CHECK(result.today_topup_applied);
    CHECK(result.today_topup_up == 5000);
    CHECK(result.today_topup_down == 3000);
    CHECK(state.day_wan_up == 15000);
    CHECK(state.day_wan_down == 23000);
    CHECK(state.import_day_topup["2026-12-27"]);
    CHECK(series.find("2026-12-27")->wan_up == 15000);
    CHECK(state.day_gap_count == 1);

    // 重复点击不重复累加。
    result = gtm::merge_import(series, state, rows, "2026-12-27");
    CHECK_FALSE(result.today_topup_applied);
    CHECK(state.day_wan_up == 15000);
    CHECK(state.day_gap_count == 1);

    // GTM 当日值小于本工具时差不小于 0。
    gtm::State other;
    other.day = "2026-12-27";
    other.day_up = 50000;
    other.day_down = 50000;
    gtm::DaySeries other_series(dir.file("history_traffic2.tsv"));
    const auto clamped = gtm::merge_import(other_series, other, rows, "2026-12-27");
    CHECK(clamped.today_topup_up == 0);
    CHECK(clamped.today_topup_down == 0);
}

TEST_CASE("notify event keeps six keys and appends four WAN/LAN keys plus availability") {
    gtm::NotifyContext ctx;
    ctx.event_id = 7;
    ctx.day = "2026-12-27";
    ctx.up_bytes = 100;
    ctx.down_bytes = 200;
    ctx.wan_up_bytes = 60;
    ctx.wan_down_bytes = 120;
    ctx.lan_up_bytes = 40;
    ctx.lan_down_bytes = 80;
    ctx.wan_available = true;
    ctx.ts = 1766860800.1234;
    const auto event = gtm::build_notify_event(ctx);
    CHECK(event["event_id"] == 7);
    CHECK(event["day"] == "2026-12-27");
    CHECK(event["up_bytes"] == 100);
    CHECK(event["down_bytes"] == 200);
    CHECK(event["total_bytes"] == 300);
    CHECK(event["ts"] == doctest::Approx(1766860800.123));
    CHECK(event["wan_up_bytes"] == 60);
    CHECK(event["wan_down_bytes"] == 120);
    CHECK(event["lan_up_bytes"] == 40);
    CHECK(event["lan_down_bytes"] == 80);
    CHECK(event["wan_available"] == true);

    ctx.wan_available = false;
    ctx.wan_up_bytes.reset();
    ctx.wan_down_bytes.reset();
    ctx.lan_up_bytes.reset();
    ctx.lan_down_bytes.reset();
    const auto unavailable = gtm::build_notify_event(ctx);
    CHECK(unavailable["wan_up_bytes"].is_null());
    CHECK(unavailable["lan_down_bytes"].is_null());
    CHECK(unavailable["wan_available"] == false);
}

TEST_CASE("notify gate measures cumulative change since last event") {
    gtm::NotifyGate gate(1000);
    CHECK_FALSE(gate.should_emit(100, false, false));
    CHECK_FALSE(gate.should_emit(900, false, false));
    CHECK(gate.should_emit(1100, false, false));
    gate.mark_emitted(1100);
    CHECK_FALSE(gate.should_emit(1900, false, false));
    CHECK(gate.should_emit(2100, false, false));
    CHECK_FALSE(gate.should_emit(0, true, false));  // 跨天重置基数后不产生伪事件
    CHECK(gate.should_emit(0, false, true));  // 首帧 catch_up 补发
}

TEST_CASE("import validates today, handles state.day != today, saturates and preserves imported flag") {
    gtm::test::TempDir dir("import-edge");
    gtm::DaySeries series(dir.file("history_traffic.tsv"));
    gtm::State state;
    state.day = "2026-12-26";
    state.day_up = 100;
    state.day_down = 200;

    const auto bad_today = gtm::merge_import(series, state, {{"2026-12-27", 10, 20}}, "2026-99-99");
    CHECK_FALSE(bad_today.ok);
    CHECK(bad_today.errors.size() == 1);

    // state.day != today: 当日补记不读 state.day_up/down, 行 totals 为 0、lan 为空。
    const auto other_day = gtm::merge_import(series, state, {{"2026-12-27", 500, 600}}, "2026-12-27");
    CHECK(other_day.ok);
    CHECK(other_day.today_topup_up == 500);
    CHECK(other_day.today_topup_down == 600);
    const auto* row = series.find("2026-12-27");
    REQUIRE(row != nullptr);
    CHECK(row->total_up == 0);
    CHECK(row->total_down == 0);
    CHECK(row->wan_up == 500);
    CHECK_FALSE(row->lan_up.has_value());
    CHECK(row->imported);

    // 已存在当日行: 保留 imported 并同步 total 为 state.day_up/down, 仅 same_day 写 lan 列。
    gtm::DaySeries same_series(dir.file("same_day.tsv"));
    gtm::State same;
    same.day = "2026-12-27";
    same.day_up = 1000;
    same.day_down = 2000;
    same.day_lan_up = 50;
    same.day_lan_down = 60;
    gtm::DayRow existing;
    existing.date = "2026-12-27";
    existing.total_up = 10;
    existing.total_down = 20;
    same_series.upsert(existing);
    const auto topup = gtm::merge_import(same_series, same, {{"2026-12-27", 5000, 6000}}, "2026-12-27");
    CHECK(topup.ok);
    const auto* updated = same_series.find("2026-12-27");
    REQUIRE(updated != nullptr);
    CHECK(updated->imported);
    CHECK(updated->total_up == 1000);
    CHECK(updated->total_down == 2000);
    CHECK(updated->lan_up == 50);
    CHECK(updated->lan_down == 60);
    CHECK(updated->wan_up == 4000);

    // 饱和加法: UINT64_MAX 不再溢出。
    gtm::DaySeries sat_series(dir.file("sat.tsv"));
    gtm::State sat;
    sat.day = "2026-12-27";
    sat.day_up = 100;
    sat.day_down = 100;
    sat.day_wan_up = std::numeric_limits<std::uint64_t>::max();
    sat.day_wan_down = std::numeric_limits<std::uint64_t>::max();
    const auto saturated = gtm::merge_import(sat_series, sat, {{"2026-12-27", 1000, 1000}}, "2026-12-27");
    CHECK(saturated.ok);
    CHECK(sat.day_wan_up == std::numeric_limits<std::uint64_t>::max());
    CHECK(sat.day_wan_down == std::numeric_limits<std::uint64_t>::max());
}

TEST_CASE("notify gate threshold hot update, reset and build_notify_event millisecond precision") {
    gtm::NotifyGate gate(1000);
    CHECK_FALSE(gate.has_baseline());
    CHECK_FALSE(gate.should_emit(500, false, false));
    CHECK(gate.has_baseline());
    gate.set_threshold(100);
    CHECK(gate.should_emit(600, false, false));  // 100 <= 600-500
    gate.mark_emitted(600);
    CHECK_FALSE(gate.should_emit(650, false, false));
    gate.reset(10000);
    CHECK(gate.has_baseline());
    CHECK_FALSE(gate.should_emit(10050, false, false));  // 新阈值 100 仍生效
    CHECK(gate.should_emit(10100, false, false));

    gtm::NotifyContext ctx;
    ctx.day = "2026-12-27";
    ctx.ts = 1766860800.1236;
    const auto event = gtm::build_notify_event(ctx);
    CHECK(event["ts"] == doctest::Approx(1766860800.124));
    ctx.ts = 1766860800.1234;
    CHECK(gtm::build_notify_event(ctx)["ts"] == doctest::Approx(1766860800.123));
}
