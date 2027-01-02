#include "test_framework.hpp"

#include <cstdint>
#include <filesystem>
#include <fstream>
#include <functional>
#include <optional>
#include <string>

#include "auto_qb/contracts/config_views.hpp"
#include "app.hpp"
#include "traffic_history_curves.hpp"
#include "traffic_source_refresh.hpp"
#include "web_routes.hpp"

namespace {
using Json = auto_qb::contracts::WebJson;
namespace app = auto_qb::app;
namespace contracts = auto_qb::contracts;
namespace fs = std::filesystem;

contracts::ConfigView cfg_enabled(const std::string& provider, const std::string& dat_path = "",
                                  const std::string& caliber = "wan", double interval = 600.0) {
    contracts::ConfigView c;
    c.traffic_source.enabled = true;
    c.traffic_source.provider = provider;
    c.traffic_source.caliber = caliber;
    c.traffic_source.refresh_interval = interval;
    c.traffic_source.traffic_monitor.dat_path = dat_path;
    return c;
}

struct FakeSnapshotPort : contracts::TrafficSnapshotPort {
    std::optional<contracts::TrafficSnapshotView> last;
    std::optional<std::optional<Json>> anomaly;  // 外层缺省=未发布; 内层 nullopt=显式清空。
    int source_publish_count = 0;

    void publish_source(const contracts::TrafficSnapshotView& v) override {
        last = v;
        ++source_publish_count;
    }
    void publish_anomaly(std::optional<Json> a) override { anomaly = a; }
    std::optional<contracts::TrafficSnapshotView> snapshot() const override { return last; }
};

struct FakeAgentPort : app::TrafficAgentPort {
    bool reachable = true;
    std::optional<Json> spike;
    bool request_relaunch() override { return false; }
    std::pair<bool, std::optional<Json>> fetch_last_spike_reachable() override {
        return {reachable, spike};
    }
};

app::TrafficSourceRefresh make_refresh(const contracts::ConfigView& cfg,
                                       FakeSnapshotPort& snap, FakeAgentPort& agent,
                                       const std::string& dir = "", double clock_now = 0.0,
                                       const std::string& today_iso = "1970-01-01") {
    auto config_provider = [cfg] { return cfg; };
    auto endpoint_dir = [dir](const std::string&) { return dir; };
    return app::TrafficSourceRefresh(std::move(config_provider), std::move(endpoint_dir),
                                     &snap, &agent, [clock_now] { return clock_now; },
                                     [today_iso] { return today_iso; });
}

void write_file(const fs::path& p, const std::string& text) {
    std::ofstream out(p);
    out << text;
}

void test_resolve_dat_path() {
    // 关源 -> 空路径。
    contracts::ConfigView off;
    off.traffic_source.enabled = false;
    CHECK(app::resolve_dat_path(off, [](const std::string&) { return "/data"; }).empty());

    // global_traffic_monitor -> data_dir/history_traffic.dat。
    auto gtm = cfg_enabled("global_traffic_monitor");
    const auto p1 = app::resolve_dat_path(gtm, [](const std::string&) { return "/data"; });
    CHECK_EQ(p1, (fs::path("/data") / app::kHistoryDatFileName).string());

    // global_traffic_monitor_cpp -> data_dir/history_traffic.tsv。
    auto cpp = cfg_enabled("global_traffic_monitor_cpp");
    const auto p2 = app::resolve_dat_path(cpp, [](const std::string&) { return "/data"; });
    CHECK_EQ(p2, (fs::path("/data") / app::kHistoryTsvFileName).string());

    // 工具指针缺席 -> 空路径(不落任意默认)。
    CHECK(app::resolve_dat_path(gtm, [](const std::string&) { return ""; }).empty());

    // traffic_monitor -> 配置 dat_path 原样。
    auto tm = cfg_enabled("traffic_monitor", "/var/log/history.dat");
    CHECK_EQ(app::resolve_dat_path(tm, [](const std::string&) { return "/data"; }),
             std::string("/var/log/history.dat"));
}

void test_off_when_disabled() {
    contracts::ConfigView off;
    off.traffic_source.enabled = false;
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    auto refresh = make_refresh(off, snap, agent);
    refresh.refresh_now(off);

    CHECK(snap.last.has_value());
    CHECK_EQ(snap.last->source_state, std::string("off"));
    CHECK(snap.last->caliber.has_value() && snap.last->caliber->is_null());
    CHECK_EQ(snap.last->date, std::string("1970-01-01"));
    CHECK_EQ(snap.last->reason_code, std::string("source_off"));
    // off 分支显式清空异常段。
    CHECK(snap.anomaly.has_value() && (*snap.anomaly)->is_null());
}

void test_stale_empty_path_source_missing() {
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    auto cfg = cfg_enabled("traffic_monitor", "");
    auto refresh = make_refresh(cfg, snap, agent);
    refresh.refresh_now(cfg);

    CHECK(snap.last.has_value());
    CHECK_EQ(snap.last->source_state, std::string("stale"));
    CHECK_EQ(snap.last->reason_code, std::string("source_missing"));
    CHECK(!snap.last->reason_text.empty());
    CHECK(snap.last->caliber.has_value() && snap.last->caliber->is_null());
    CHECK_EQ(snap.last->date, std::string("1970-01-01"));
    CHECK(snap.last->history.empty());
}

void test_stale_missing_file_dat_missing() {
    auto_qb::test::ScopedTempDir temp{"gtm-refresh-missing"};
    const fs::path p = temp.path() / "no-such.dat";
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    auto cfg = cfg_enabled("traffic_monitor", p.string());
    auto refresh = make_refresh(cfg, snap, agent);
    refresh.refresh_now(cfg);

    CHECK(snap.last.has_value());
    CHECK_EQ(snap.last->source_state, std::string("stale"));
    CHECK_EQ(snap.last->reason_code, std::string("dat_missing"));
    CHECK(snap.last->reason_text.find("流量数据读取失败") != std::string::npos);
}

void test_stale_empty_file_dat_empty() {
    auto_qb::test::ScopedTempDir temp{"gtm-refresh-empty"};
    const fs::path p = temp.path() / "empty.dat";
    write_file(p, "");
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    auto cfg = cfg_enabled("traffic_monitor", p.string());
    auto refresh = make_refresh(cfg, snap, agent);
    refresh.refresh_now(cfg);

    CHECK(snap.last.has_value());
    CHECK_EQ(snap.last->source_state, std::string("stale"));
    CHECK_EQ(snap.last->reason_code, std::string("dat_empty"));
    CHECK(snap.last->reason_text.find("无有效记录") != std::string::npos);
}

void test_ok_dat_bundle() {
    auto_qb::test::ScopedTempDir temp{"gtm-refresh-ok"};
    const fs::path p = temp.path() / "history.dat";
    write_file(p, "lines: 1\n1970/01/01 100/200\n");
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    agent.reachable = true;
    agent.spike = Json{{"up_bytes", 1}};
    auto cfg = cfg_enabled("traffic_monitor", p.string());
    auto refresh = make_refresh(cfg, snap, agent);
    refresh.refresh_now(cfg);

    CHECK(snap.last.has_value());
    CHECK_EQ(snap.last->source_state, std::string("ok"));
    CHECK_EQ(snap.last->date, std::string("1970-01-01"));
    CHECK_EQ(snap.last->history.size(), static_cast<size_t>(1));

    // 100/200 KiB 按 KB×1024 换算成字节。
    CHECK_EQ(snap.last->day_up, static_cast<std::int64_t>(100 * 1024));
    CHECK_EQ(snap.last->day_down, static_cast<std::int64_t>(200 * 1024));
    CHECK_EQ(snap.last->month_up, static_cast<std::int64_t>(100 * 1024));
    CHECK_EQ(snap.last->month_down, static_cast<std::int64_t>(200 * 1024));
    CHECK_EQ(snap.last->history[0].up, static_cast<std::int64_t>(100 * 1024));
    CHECK_EQ(snap.last->history[0].down, static_cast<std::int64_t>(200 * 1024));

    CHECK(snap.last->caliber.has_value());
    const Json& bundle = *snap.last->caliber;
    CHECK(bundle.is_object());
    CHECK_EQ(bundle.value("caliber", std::string("")), std::string("wan"));
    CHECK(bundle.contains("series"));
    CHECK(bundle["series"].is_array());
    CHECK(!bundle["series"].empty());
    CHECK(bundle.contains("today"));
    CHECK(bundle.contains("wan_available"));
    CHECK(bundle.contains("fallback"));
    CHECK(bundle.contains("gap_count"));
    CHECK(bundle.contains("gap_seconds"));
    const Json& today = bundle["today"];
    CHECK_EQ(today.value("total_up", 0), static_cast<std::int64_t>(100 * 1024));
    CHECK_EQ(today.value("total_down", 0), static_cast<std::int64_t>(200 * 1024));
    // 两列 dat 无公网/局域网分项: wan/lan 均为 null; 口径回落总量, fallback=true, 总量本身可用。
    CHECK(today["wan_up"].is_null());
    CHECK(today["wan_down"].is_null());
    CHECK(today["lan_up"].is_null());
    CHECK(today["lan_down"].is_null());
    CHECK_EQ(today.value("available", false), true);
    CHECK_EQ(today.value("fallback", false), true);
    CHECK_EQ(bundle.value("fallback", false), true);
    CHECK_EQ(bundle.value("wan_available", false), false);

    // 轮询投影摘掉 series, 其余标量段逐键保留。
    const Json poll = app::project_poll_caliber(bundle);
    CHECK(!poll.contains("series"));
    for (const auto& key : {"caliber", "wan_available", "fallback", "gap_count",
                            "gap_seconds", "today"}) {
        CHECK(poll.contains(key));
    }

    // 异常段随可达对象发布。
    CHECK(snap.anomaly.has_value() && snap.anomaly->has_value());
    const Json& spike_obj = **snap.anomaly;
    CHECK(spike_obj.contains("up_bytes"));
}

void test_anomaly_published_object() {
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    agent.reachable = true;
    agent.spike = Json{{"up_bytes", 7}, {"down_bytes", 9}};
    auto cfg = cfg_enabled("traffic_monitor", "");
    auto refresh = make_refresh(cfg, snap, agent);
    refresh.refresh_now(cfg);
    CHECK(snap.anomaly.has_value() && snap.anomaly->has_value());
    const Json& sp = **snap.anomaly;
    CHECK_EQ(sp.value("up_bytes", 0), static_cast<std::int64_t>(7));
}

void test_anomaly_published_null_when_reachable_no_key() {
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    agent.reachable = true;
    agent.spike = std::nullopt;  // 可达无键 -> 显式清空段。
    auto cfg = cfg_enabled("traffic_monitor", "");
    auto refresh = make_refresh(cfg, snap, agent);
    refresh.refresh_now(cfg);
    CHECK(snap.anomaly.has_value() && (*snap.anomaly)->is_null());
}

void test_anomaly_unreachable_keeps_old() {
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    agent.reachable = true;
    agent.spike = Json{{"up_bytes", 3}};
    auto cfg = cfg_enabled("traffic_monitor", "");
    auto refresh = make_refresh(cfg, snap, agent);
    refresh.refresh_now(cfg);  // 先发布旧段。
    CHECK(snap.anomaly.has_value());

    agent.reachable = false;  // 不可达 -> 保留旧段, 不覆盖。
    refresh.refresh_now(cfg);
    CHECK(snap.anomaly.has_value() && snap.anomaly->has_value());
    const Json& sp_old = **snap.anomaly;
    CHECK_EQ(sp_old.value("up_bytes", 0), static_cast<std::int64_t>(3));
}

void test_off_clears_anomaly() {
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    agent.reachable = true;
    agent.spike = Json{{"up_bytes", 3}};
    auto cfg = cfg_enabled("traffic_monitor", "");
    auto refresh = make_refresh(cfg, snap, agent);
    refresh.refresh_now(cfg);
    CHECK(snap.anomaly.has_value() && snap.anomaly->has_value());

    contracts::ConfigView off;
    off.traffic_source.enabled = false;
    refresh.refresh_now(off);
    CHECK(snap.anomaly.has_value() && (*snap.anomaly)->is_null());
}

void test_high_water_clamp() {
    auto_qb::test::ScopedTempDir temp{"gtm-refresh-hw"};
    const fs::path p = temp.path() / "history.dat";
    write_file(p, "lines: 1\n1970/01/01 100/200\n");
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    auto cfg = cfg_enabled("traffic_monitor", p.string());
    auto refresh = make_refresh(cfg, snap, agent);
    refresh.refresh_now(cfg);
    const std::int64_t first_up = snap.last->day_up;
    CHECK(first_up > 0);

    // 第二轮回退到更小值: day 行高水位不刷回。
    write_file(p, "lines: 1\n1970/01/01 50/10\n");
    refresh.refresh_now(cfg);
    CHECK_EQ(snap.last->day_up, first_up);
}

void test_cross_day_not_clamped() {
    auto_qb::test::ScopedTempDir temp{"gtm-refresh-crossday"};
    const fs::path p = temp.path() / "history.dat";
    write_file(p, "lines: 1\n1970/01/01 100/200\n");
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    auto cfg = cfg_enabled("traffic_monitor", p.string());
    // 单实例: 注入可切换的 wall 日期(节流单调钟与日期源分离)。首日高位。
    std::string today = "1970-01-01";
    app::TrafficSourceRefresh refresh(
        [cfg] { return cfg; }, [](const std::string&) { return ""; }, &snap, &agent,
        [] { return 0.0; }, [&today] { return today; });
    refresh.refresh_now(cfg);
    CHECK_EQ(snap.last->day_up, static_cast<std::int64_t>(100 * 1024));
    CHECK_EQ(snap.last->date, std::string("1970-01-01"));

    // 拨到次日, 读低值; 昨日水位不得钳住今日 day 行, 水位键随新日期切换。
    today = "1970-01-02";
    write_file(p, "lines: 1\n1970/01/02 20/10\n");
    refresh.refresh_now(cfg);
    CHECK_EQ(snap.last->day_up, static_cast<std::int64_t>(20 * 1024));
    CHECK_EQ(snap.last->date, std::string("1970-01-02"));
}

void test_today_row_matches_injected_wall_date() {
    auto_qb::test::ScopedTempDir temp{"gtm-refresh-today"};
    const fs::path p = temp.path() / "history.dat";
    // 两行: 旧日 40/40, 当日 100/200。
    write_file(p, "lines: 2\n1970/01/01 40/40\n1970/01/02 100/200\n");
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    auto cfg = cfg_enabled("traffic_monitor", p.string());
    std::string today = "1970-01-02";
    app::TrafficSourceRefresh refresh(
        [cfg] { return cfg; }, [](const std::string&) { return ""; }, &snap, &agent,
        [] { return 0.0; }, [&today] { return today; });
    refresh.refresh_now(cfg);

    CHECK(snap.last.has_value());
    CHECK_EQ(snap.last->date, std::string("1970-01-02"));
    CHECK_EQ(snap.last->day_up, static_cast<std::int64_t>(100 * 1024));
    CHECK_EQ(snap.last->day_down, static_cast<std::int64_t>(200 * 1024));
    CHECK(snap.last->caliber.has_value());
    const Json& t = (*snap.last->caliber)["today"];
    CHECK_EQ(t.value("total_up", 0), static_cast<std::int64_t>(100 * 1024));
    CHECK_EQ(t.value("total_down", 0), static_cast<std::int64_t>(200 * 1024));
}

void test_tick_throttle_and_once() {
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    auto cfg = cfg_enabled("traffic_monitor", "", "wan", 600.0);
    app::TrafficSourceRefresh refresh(
        [cfg] { return cfg; }, [](const std::string&) { return ""; }, &snap, &agent,
        [] { return 0.0; });

    refresh.tick(0.0, false);
    CHECK_EQ(snap.source_publish_count, 1);
    // interval 内再 tick: 不产生第二次读盘/发布。
    refresh.tick(10.0, false);
    CHECK_EQ(snap.source_publish_count, 1);
    // 越过 interval: 再刷一轮。
    refresh.tick(700.0, false);
    CHECK_EQ(snap.source_publish_count, 2);
    // once=true: 到点也不发布。
    refresh.tick(700.0, true);
    CHECK_EQ(snap.source_publish_count, 2);
}

void test_tick_refresh_interval_nonpositive_fallback() {
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    auto cfg = cfg_enabled("traffic_monitor", "", "wan", 0.0);  // <=0 回退 600s。
    app::TrafficSourceRefresh refresh(
        [cfg] { return cfg; }, [](const std::string&) { return ""; }, &snap, &agent,
        [] { return 0.0; });
    refresh.tick(0.0, false);
    CHECK_EQ(snap.source_publish_count, 1);
    refresh.tick(10.0, false);  // 10s < 600s 回退阈值, 不刷。
    CHECK_EQ(snap.source_publish_count, 1);
}

void test_tick_signature_change_immediate() {
    FakeSnapshotPort snap;
    FakeAgentPort agent;
    // 可变配置, 供签名变更断言。
    contracts::ConfigView cfg = cfg_enabled("traffic_monitor", "a.dat", "wan", 600.0);
    app::TrafficSourceRefresh refresh(
        [&cfg] { return cfg; }, [](const std::string&) { return ""; }, &snap, &agent,
        [] { return 0.0; });

    refresh.tick(0.0, false);
    CHECK_EQ(snap.source_publish_count, 1);

    // 路径变更 -> 指纹变化, interval 内也立即刷新。
    cfg.traffic_source.traffic_monitor.dat_path = "b.dat";
    refresh.tick(10.0, false);
    CHECK_EQ(snap.source_publish_count, 2);

    // 口径变更 -> 立即刷新。
    cfg.traffic_source.caliber = "total";
    refresh.tick(20.0, false);
    CHECK_EQ(snap.source_publish_count, 3);

    // 切 provider -> 立即刷新。
    cfg.traffic_source.provider = "global_traffic_monitor";
    refresh.tick(30.0, false);
    CHECK_EQ(snap.source_publish_count, 4);

    // 总开关变更 -> 立即刷新。
    cfg.traffic_source.enabled = false;
    refresh.tick(40.0, false);
    CHECK_EQ(snap.source_publish_count, 5);
}

std::vector<app::DayRow> rows_from_dat(const std::string& text) {
    const auto parsed = app::parse_history_dat(text);
    return app::legacy_rows_to_day_rows(parsed.rows);
}

void test_projection_off_branch() {
    contracts::ConfigView cfg;
    cfg.traffic_source.enabled = false;
    const Json view = app::project_traffic_view(std::nullopt, cfg);
    CHECK_EQ(view.value("state", ""), std::string("off"));
    CHECK(view.contains("gtm_anomaly") && view["gtm_anomaly"].is_null());
    CHECK(view.contains("caliber") && view["caliber"].is_null());
    CHECK(view["date"].is_string() && view["date"].get<std::string>().empty());
}

void test_projection_stale_branch() {
    contracts::TrafficSnapshotView snap;
    snap.source_state = "stale";
    snap.state = "stale";
    snap.anomaly = Json{{"up_bytes", 5}};
    contracts::ConfigView cfg = cfg_enabled("traffic_monitor");
    const Json view = app::project_traffic_view(snap, cfg);
    CHECK_EQ(view.value("state", ""), std::string("stale"));
    CHECK(view.contains("caliber") && view["caliber"].is_null());
    CHECK(view.contains("gtm_anomaly"));
    CHECK_EQ(view["gtm_anomaly"].value("up_bytes", 0), static_cast<std::int64_t>(5));
}

void test_projection_stale_reason_codes() {
    const std::string codes[3] = {"source_missing", "dat_missing", "dat_empty"};
    for (const auto& code : codes) {
        contracts::TrafficSnapshotView snap;
        snap.source_state = "stale";
        snap.state = "stale";
        snap.reason_code = code;
        snap.reason_text = "测试文案:" + code;
        contracts::ConfigView cfg = cfg_enabled("traffic_monitor");
        const Json view = app::project_traffic_view(snap, cfg);
        const Json& reasons = view["source"]["reasons"];
        CHECK_EQ(reasons.size(), static_cast<size_t>(1));
        CHECK_EQ(reasons[0].value("code", ""), code);
        CHECK_EQ(reasons[0].value("text", ""), std::string("测试文案:") + code);
    }
}

void test_projection_ok_branch_strips_series() {
    const auto rows = rows_from_dat("lines: 1\n1970/01/01 100/200\n");
    auto snap = app::build_source_view(rows, "1970-01-01", "wan", "ok", "", "", "1970-01-01");
    snap.state = "ok";
    snap.anomaly = Json{{"up_bytes", 11}};
    contracts::ConfigView cfg = cfg_enabled("traffic_monitor");
    const Json view = app::project_traffic_view(snap, cfg);

    CHECK_EQ(view.value("state", ""), std::string("ok"));
    CHECK(view.contains("caliber"));
    CHECK(view["caliber"].is_object());
    CHECK(!view["caliber"].contains("series"));  // 轮询载荷禁带 series。
    CHECK(view["caliber"].contains("today"));
    CHECK(view.contains("gtm_anomaly"));
    CHECK_EQ(view["gtm_anomaly"].value("up_bytes", 0), static_cast<std::int64_t>(11));
}

void test_history_json_shape() {
    // 无快照: caliber 缺省 wan, series 空。
    const Json empty = app::traffic_history_json(nullptr);
    CHECK_EQ(empty.value("caliber", ""), std::string("wan"));
    CHECK(empty["series"].is_array() && empty["series"].empty());

    const auto rows = rows_from_dat("lines: 1\n1970/01/01 100/200\n");
    auto snap = app::build_source_view(rows, "1970-01-01", "wan", "ok", "", "", "1970-01-01");
    const Json body = app::traffic_history_json(&snap);
    CHECK_EQ(body.value("caliber", ""), std::string("wan"));
    CHECK(body["series"].is_array() && !body["series"].empty());
    CHECK_EQ(body["history"].size(), static_cast<size_t>(1));
    const Json& h = body["history"][0];
    CHECK_EQ(h.value("date", ""), std::string("1970-01-01"));
}

}  // namespace

int main() {
    test_resolve_dat_path();
    test_off_when_disabled();
    test_stale_empty_path_source_missing();
    test_stale_missing_file_dat_missing();
    test_stale_empty_file_dat_empty();
    test_ok_dat_bundle();
    test_anomaly_published_object();
    test_anomaly_published_null_when_reachable_no_key();
    test_anomaly_unreachable_keeps_old();
    test_off_clears_anomaly();
    test_high_water_clamp();
    test_cross_day_not_clamped();
    test_today_row_matches_injected_wall_date();
    test_tick_throttle_and_once();
    test_tick_refresh_interval_nonpositive_fallback();
    test_tick_signature_change_immediate();
    test_projection_off_branch();
    test_projection_stale_branch();
    test_projection_stale_reason_codes();
    test_projection_ok_branch_strips_series();
    test_history_json_shape();
    return auto_qb::test::finish("traffic_source_refresh");
}
