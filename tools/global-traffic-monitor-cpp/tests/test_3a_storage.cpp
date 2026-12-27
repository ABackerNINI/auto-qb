#include <fstream>
#include <string>

#include "doctest/doctest.h"

#include "gtm/day_series.hpp"
#include "gtm/file_io.hpp"
#include "gtm/state.hpp"
#include "test_3a_support.hpp"

TEST_CASE("day series writes schema, fixed header, newest first, exact bytes and flags") {
    gtm::test::TempDir dir("series");
    gtm::DaySeries series(dir.file("history_traffic.tsv"));
    gtm::DayRow older;
    older.date = "2026-12-25";
    older.total_up = 123456789012345ULL;
    older.total_down = 98765432109876ULL;
    older.wan_up = older.total_up;
    older.wan_down = older.total_down;
    older.lan_up = std::nullopt;
    older.lan_down = std::nullopt;
    older.imported = true;
    series.upsert(older);

    gtm::DayRow today;
    today.date = "2026-12-27";
    today.total_up = 42;
    today.total_down = 84;
    today.wan_unavailable = true;
    series.upsert(today);

    CHECK(series.flush().empty());
    gtm::DaySeries reloaded(dir.file("history_traffic.tsv"));
    const auto load = reloaded.load();
    REQUIRE(load.ok);
    CHECK(load.schema == 1);
    const auto text = reloaded.render();
    CHECK(text.rfind("# schema=1\n", 0) == 0);
    CHECK(text.find(gtm::kDaySeriesHeader) != std::string::npos);
    CHECK(text.find("2026-12-27") < text.find("2026-12-25"));
    CHECK(text.find("42\t84\t-\t-\t-\t-\t0\t0\twan_unavailable") != std::string::npos);
    CHECK(text.find("123456789012345\t98765432109876\t123456789012345\t98765432109876\t-\t-\t0\t0\timported") !=
          std::string::npos);
    const auto* row = reloaded.find("2026-12-25");
    REQUIRE(row != nullptr);
    CHECK(row->total_up == 123456789012345ULL);
    CHECK_FALSE(row->lan_up.has_value());
    CHECK(row->imported);
}

TEST_CASE("day series rejects higher schema and skips bad rows") {
    gtm::test::TempDir dir("schema");
    const auto path = dir.file("history_traffic.tsv");
    REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(path, "# schema=2\n" + std::string(gtm::kDaySeriesHeader) + "\n")));
    gtm::DaySeries series(path);
    const auto high = series.load();
    CHECK_FALSE(high.ok);
    CHECK(high.schema_too_new);

    REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(path,
                                   "# schema=1\n" + std::string(gtm::kDaySeriesHeader) +
                                       "\n2026-12-27\t10\t20\t-\t-\t-\t-\t0\t0\t"
                                       "\nbad-line\n2026-13-40\t1\t1\t1\t1\t0\t0\t0\t0\t\n")));
    const auto loaded = series.load();
    CHECK(loaded.ok);
    CHECK(loaded.warnings.size() == 2);
    CHECK(series.rows().size() == 1);
}

TEST_CASE("flush policy fires on first frame, delta or interval") {
    double now = 100.0;
    gtm::FlushPolicy policy(1024ULL * 1024ULL, 30.0, [&] { return now; });
    CHECK(policy.due(0));
    policy.mark_flushed(0);
    CHECK_FALSE(policy.due(100));
    now = 129.0;
    CHECK_FALSE(policy.due(100));
    now = 130.0;
    CHECK(policy.due(100));
    policy.mark_flushed(100);
    CHECK(policy.due(100 + 1024 * 1024));
    policy.reset(0);
    CHECK_FALSE(policy.due(0));
}

TEST_CASE("state.json round-trips every field and rejects higher schema") {
    gtm::test::TempDir dir("state");
    gtm::State state;
    state.day = "2026-12-27";
    state.day_up = 1000;
    state.day_down = 2000;
    state.day_wan_up = 600;
    state.day_wan_down = 1200;
    state.day_lan_up = 400;
    state.day_lan_down = 800;
    state.wan_available = true;
    state.day_gap_count = 2;
    state.day_gap_seconds = 12.5;
    state.nic_baseline["eth0"] = {111, 222};
    state.nic_seen["eth0"] = 1766860800.0;
    state.collector.session_id = "sess-1";
    state.collector.wan_up = 600;
    state.collector.lan_up = 400;
    state.collector.protocol_version = 1;
    state.prev_window_gap = true;
    state.last_event_id = 7;
    state.subscribers["sub1"] = {"http://127.0.0.1:9999/notify", "tok", 1766860790.0};
    state.import_day_topup["2026-12-27"] = true;
    state.last_sample_wall = 1766860800.0;
    state.last_sample_mono = 1000.0;

    REQUIRE(gtm::save_state(dir.file("state.json"), state).empty());
    auto loaded = gtm::load_state(dir.file("state.json"));
    REQUIRE(loaded.ok);
    CHECK(loaded.state.day == "2026-12-27");
    CHECK(loaded.state.day_wan_up == 600);
    CHECK(loaded.state.day_lan_down == 800);
    CHECK(loaded.state.collector.session_id == "sess-1");
    CHECK(loaded.state.prev_window_gap);
    CHECK(loaded.state.last_event_id == 7);
    CHECK(loaded.state.subscribers.size() == 1);
    CHECK(loaded.state.import_day_topup["2026-12-27"]);
    CHECK(loaded.state.nic_baseline["eth0"].down == 222);

    auto& subs = loaded.state.subscribers;
    const auto expired = gtm::prune_expired_subscribers(loaded.state, 1766860790.0 + 181.0, 180.0);
    CHECK(expired.size() == 1);
    CHECK(subs.empty());

    REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(dir.file("state.json"), R"({"schema":9})")));
    const auto too_new = gtm::load_state(dir.file("state.json"));
    CHECK_FALSE(too_new.ok);
    CHECK(too_new.schema_too_new);
}

TEST_CASE("file_io date ordinal handles leap years, invalid dates, empty paths and local formatting") {
    CHECK(gtm::parse_date_ordinal("2024-02-29").has_value());
    CHECK_FALSE(gtm::parse_date_ordinal("2026-02-29").has_value());
    CHECK_FALSE(gtm::parse_date_ordinal("1969-12-31").has_value());
    CHECK_FALSE(gtm::parse_date_ordinal("2026-12-27 ").has_value());
    CHECK_FALSE(gtm::parse_date_ordinal("2026-13-01").has_value());
    CHECK(gtm::parse_date_ordinal("2024-03-01") == *gtm::parse_date_ordinal("2024-02-29") + 1);

    CHECK(gtm::atomic_write_text("", "x") == std::errc::invalid_argument);
    CHECK(gtm::atomic_write_text_private(L"", "x") == std::errc::invalid_argument);

    const auto tp = std::chrono::system_clock::time_point(
        std::chrono::duration_cast<std::chrono::system_clock::duration>(
            std::chrono::duration<double>(gtm::test::epoch_for_local_date(2026, 12, 27, 8, 9, 10))));
    CHECK(gtm::format_local_date(tp) == "2026-12-27");
    CHECK(gtm::format_local_iso(tp) == "2026-12-27T08:09:10");
}

TEST_CASE("day series load keeps rows on high schema, checks headers, CRLF, duplicates and double flags") {
    gtm::test::TempDir dir("series-edge");
    const auto path = dir.file("history_traffic.tsv");
    gtm::DaySeries series(path);
    gtm::DayRow keep;
    keep.date = "2026-12-20";
    keep.total_up = 77;
    series.upsert(keep);
    REQUIRE(series.flush().empty());

    // 高 schema: rows_ 保持不变且 flush 被禁止, 原文件内容不被覆写。
    REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(path, "# schema=9\n" +
                                   std::string(gtm::kDaySeriesHeader) + "\n")));
    const auto high = series.load();
    CHECK(high.schema_too_new);
    CHECK(series.rows().size() == 1);
    CHECK(series.find("2026-12-20")->total_up == 77);
    CHECK_FALSE(series.flush().empty());
    {
        std::ifstream check(path, std::ios::binary);
        std::string original((std::istreambuf_iterator<char>(check)), std::istreambuf_iterator<char>());
        CHECK(original.rfind("# schema=9\n", 0) == 0);
    }

    // 列头缺失 / 不匹配
    for (const std::string& body : {std::string("# schema=1\n"),
                                    std::string("# schema=1\nwrong\theader\n")}) {
        REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(path, body)));
        const auto bad = series.load();
        CHECK_FALSE(bad.ok);
        CHECK(series.rows().size() == 1);
        CHECK_FALSE(series.flush().empty());
    }

    // CRLF、重复日期、缺口非法、未知 flag、双标记
    const std::string header(gtm::kDaySeriesHeader);
    const std::string content =
        "# schema=1\r\n" + header + "\r\n"
        "2026-12-27\t10\t20\t5\t5\t3\t3\t0\t0\timported,wan_unavailable\r\n"
        "2026-12-27\t99\t88\t-\t-\t-\t-\t1\t1.5\tbogus,imported\r\n"
        "2026-12-26\t1\t2\t1\t2\t-\t-\tx\t0\t\r\n";
    REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(path, content)));
    const auto loaded = series.load();
    REQUIRE(loaded.ok);
    CHECK(loaded.warnings.size() == 2);  // 缺口字段非法 + 未知标记
    CHECK(series.rows().size() == 1);    // 重复日期后者覆盖前者, 缺口非法行跳过
    CHECK(series.flush().empty());       // 校验成功后解除 flush 禁令
    const auto* today = series.find("2026-12-27");
    REQUIRE(today != nullptr);
    CHECK(today->total_up == 99);
    CHECK(today->imported);
    CHECK_FALSE(today->wan_unavailable);
    CHECK(today->gap_count == 1);
    CHECK(today->gap_seconds == doctest::Approx(1.5));
    CHECK(series.render().find("2026-12-27\t99\t88\t-\t-\t-\t-\t1\t1.5\timported") != std::string::npos);

    // 双标记渲染
    gtm::DayRow both;
    both.date = "2026-12-25";
    both.imported = true;
    both.wan_unavailable = true;
    series.upsert(both);
    CHECK(series.render().find("2026-12-25\t-\t-\t-\t-\t-\t-\t0\t0\timported,wan_unavailable") !=
          std::string::npos);
}

TEST_CASE("state load tolerates corrupt JSON and validates subscribers, markers and baseline mapping") {
    gtm::test::TempDir dir("state-edge");
    const auto path = dir.file("state.json");

    REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(path, "{not json")));
    const auto broken = gtm::load_state(path);
    CHECK_FALSE(broken.ok);
    CHECK(broken.error.find("解析失败") != std::string::npos);

    REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(path, "[]")));
    CHECK(gtm::load_state(path).error.find("顶层不是对象") != std::string::npos);

    REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(path, R"({
        "schema": 1,
        "subscribers": {
            "ok": {"endpoint":"http://127.0.0.1:9999/n","token":"tok","last_heartbeat":10},
            "no_endpoint": {"token":"tok","last_heartbeat":10},
            "no_token": {"endpoint":"http://127.0.0.1:9999/n","last_heartbeat":10}
        },
        "import_day_topup": {"2026-12-27": true, "2026-12-26": "yes"}
    })")));
    const auto loaded = gtm::load_state(path);
    REQUIRE(loaded.ok);
    REQUIRE(loaded.state.subscribers.size() == 1);
    CHECK(loaded.state.subscribers.count("ok") == 1);
    CHECK(loaded.state.import_day_topup.size() == 1);
    CHECK(loaded.state.import_day_topup.at("2026-12-27"));

    gtm::Snapshot snap;
    snap.session_id = "sess-xyz";
    snap.service_start_epoch_s = 1700000123;
    snap.protocol_version = gtm::kSnapshotProtocolVersion;
    snap.lan_up_bytes = 11;
    snap.lan_down_bytes = 22;
    snap.wan_up_bytes = 33;
    snap.wan_down_bytes = 44;
    snap.events_lost = 1;
    snap.buffers_lost = 2;
    snap.parse_failures = 3;
    snap.event_count = 9;
    const auto baseline = gtm::baseline_from_snapshot(snap);
    CHECK(baseline.running);
    CHECK(baseline.session_id == "sess-xyz");
    CHECK(baseline.service_start_epoch_s == 1700000123);
    CHECK(baseline.protocol_version == gtm::kSnapshotProtocolVersion);
    CHECK(baseline.lan_up == 11);
    CHECK(baseline.lan_down == 22);
    CHECK(baseline.wan_up == 33);
    CHECK(baseline.wan_down == 44);
    CHECK(baseline.events_lost == 1);
    CHECK(baseline.buffers_lost == 2);
    CHECK(baseline.parse_failures == 3);
    CHECK(baseline.event_count == 9);
}
