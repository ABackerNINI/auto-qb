// Real main-loop tick drift probe (5000 seeds): drives Runtime's main_tick
// loop with the real SyncPipeline + QbClient against a fake qB HTTP server,
// plus the RuleEngine interval pump via task_line and batch writes back to
// fake qB.  Reports main-tick drift and the sync/rule-pump sub-durations so a
// regression can be attributed instead of replaying apply_sync on an empty
// EventLoop.
#include "test_framework.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <memory>
#include <string>
#include <thread>
#include <vector>

#include <httplib.h>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/rules/rule_engine.hpp"
#include "auto_qb/runtime/runtime.hpp"
#include "auto_qb/state_ledger/state.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/write_actions/write_actions.hpp"

namespace {

namespace contracts = auto_qb::contracts;
using Clock = std::chrono::steady_clock;

struct TickSample {
    double expected_ms = 0.0;
    double actual_ms = 0.0;
    double drift_ms = 0.0;
    double sync_ms = 0.0;
    double rule_ms = 0.0;
    int rule_tasks = 0;
};

double ms_since(Clock::time_point start) {
    return std::chrono::duration<double, std::milli>(Clock::now() - start).count();
}

std::string make_sync_payload(int count, int rid, bool full_update) {
    std::string payload;
    payload.reserve(full_update ? 8 * 1024 * 1024 : 256 * 1024);
    payload += "{\"rid\":" + std::to_string(rid) + ",\"full_update\":" +
               (full_update ? "true" : "false") + ",\"torrents\":{";
    for (int i = 0; i < count; ++i) {
        if (i > 0) payload += ",";
        const std::string id = "seed-" + std::to_string(i);
        const std::string name = "Synthetic Torrent With A Long Display Name " + std::to_string(i) +
                                 " 2160p HDR HEVC DTS-HD MA 7.1";
        payload += "\"" + id + "\":{";
        payload += "\"name\":\"" + name + "\",";
        payload += "\"hash\":\"" + id + "\",\"infohash_v1\":\"" + id + "\",\"infohash_v2\":\"\",";
        payload += "\"save_path\":\"/downloads/movies/2026/collection/season-" + std::to_string(i % 12) + "\",";
        payload += "\"content_path\":\"/downloads/movies/2026/collection/" + id + "/video.mkv\",";
        payload += "\"root_path\":\"/downloads/movies/2026/collection/" + id + "\",";
        payload += "\"category\":\"" + std::string(i % 5 == 0 ? "movies" : (i % 7 == 0 ? "tv" : "")) + "\",";
        payload += "\"comment\":\"\",\"created_by\":\"perf-probe 0.2.0\",";
        payload += "\"tags\":\"tag-" + std::to_string(i % 10) + ",tracked\",";
        payload += "\"state\":\"" + std::string(i % 3 == 0 ? "uploading" : "pausedUP") + "\",";
        payload += "\"tracker\":\"https://tracker.example/announce?passkey=00000000000000000000000000000000\",";
        payload += "\"size\":" + std::to_string(1024LL * 1024 * 1024 + i) + ",";
        payload += "\"total_size\":" + std::to_string(1024LL * 1024 * 1024 + i + 128) + ",";
        payload += "\"total_wasted\":0,\"amount_left\":0,";
        payload += "\"downloaded\":" + std::to_string(1024LL * 1024 * 1024 + i) + ",";
        payload += "\"uploaded\":" + std::to_string(1024LL * 1000 * (i % 4)) + ",";
        payload += "\"dlspeed\":0,\"dl_limit\":0,\"up_limit\":0,";
        payload += "\"added_on\":" + std::to_string(1700000000 + i) + ",";
        payload += "\"completion_on\":" + std::to_string(1700000100 + i) + ",";
        payload += "\"seeding_time\":" + std::to_string(3600 + i) + ",";
        payload += "\"seeding_time_limit\":-1,\"eta\":0,";
        payload += "\"progress\":1.0,\"ratio\":1.5,\"ratio_limit\":-1.0,\"availability\":1.0,";
        payload += "\"priority\":1,\"num_seeds\":3,\"num_complete\":7,";
        payload += "\"connections_count\":5,\"connections_limit\":100,";
        payload += "\"pieces_have\":10,\"pieces_num\":10,\"piece_size\":1048576,\"trackers_count\":1,";
        payload += "\"auto_tmm\":false,\"seq_dl\":false,\"super_seeding\":false,\"force_start\":false,";
        payload += "\"private\":false,\"has_metadata\":true,\"has_tracker_error\":false,\"has_tracker_warning\":false";
        payload += "}";
    }
    payload += "},\"categories\":{\"movies\":{\"savePath\":\"/downloads/movies\"},"
               "\"tv\":{\"savePath\":\"/downloads/tv\"}},\"tags\":[\"tag-0\",\"tag-1\"]}";
    return payload;
}

}  // namespace

int main() {
    using namespace std::chrono;
    constexpr int kSeeds = 5000;
    constexpr int kTicks = 6;
    constexpr double kPeriodMs = 200.0;
    constexpr double kMaxDriftBudgetMs = 1000.0;  // same as acceptance TICK_DRIFT_THRESHOLDS

    const auto_qb::test::ScopedTempDir base("auto_qb_test_tick_drift");
    const std::string full_payload = make_sync_payload(kSeeds, 1, true);
    std::atomic<int> sync_http_calls{0};
    std::atomic<int> write_http_calls{0};

    httplib::Server server;
    server.Post("/api/v2/sync/maindata", [&](const httplib::Request&, httplib::Response& res) {
        const int call = ++sync_http_calls;
        // First call is a real 5000-seed full sync; later ticks carry a 200-seed
        // incremental delta (advancing rid), matching normal qB traffic so the
        // stage bus does not replay 5000 on_torrent_added events every tick.
        if (call == 1) {
            res.set_content(full_payload, "application/json");
        } else {
            res.set_content(make_sync_payload(200, call, false), "application/json");
        }
    });
    server.Post("/api/v2/torrents/addTags", [&](const httplib::Request&, httplib::Response& res) {
        ++write_http_calls;
        res.set_content("Ok.", "text/plain");
    });
    const int port = server.bind_to_any_port("127.0.0.1");
    if (port <= 0) {
        std::cerr << "fake qB bind failed\n";
        return 1;
    }
    std::thread server_thread([&] { server.listen_after_bind(); });

    contracts::QbConfigView qb_config;
    qb_config.host = "127.0.0.1";
    qb_config.port = port;
    qb_config.base_url = "http://127.0.0.1:" + std::to_string(port);
    qb_config.api_key = "tick-drift-key";
    auto_qb::qb_client::QbClient qb(qb_config);

    auto_qb::torrent_store::TorrentStore store;
    auto_qb::sync_pipeline::StageBoard board;
    auto_qb::sync_pipeline::SyncPipeline sync(qb, store, board);
    auto_qb::write_actions::WriteActions writes(qb, store);

    auto config = std::make_shared<contracts::ConfigView>();
    auto runtime_cfg = std::make_shared<contracts::RuntimeConfigView>();
    runtime_cfg->main_tick = kPeriodMs / 1000.0;
    runtime_cfg->sync_interval = kPeriodMs / 1000.0;
    runtime_cfg->state_save_interval = 0.0;  // no disk state saves inside the drift window
    runtime_cfg->max_tasks_per_tick = 20;    // D1 default budget
    config->runtime = runtime_cfg;
    contracts::RuleView interval_rule;
    interval_rule.group = "tick_drift";
    interval_rule.name = "tag_all";
    interval_rule.trigger = "interval";
    interval_rule.interval = 60.0;
    contracts::RuleActionView action;
    action.type = "add_tags";
    action.tags = {"tick_drift_applied"};  // not in the fake qB payload, so writes actually fire
    interval_rule.actions.push_back(action);
    config->rules.push_back(interval_rule);

    auto_qb::rules::RuleEngine rules(config, store, writes);
    board.subscribe(rules);
    auto_qb::state_ledger::StateLedger state(base / "state.json");
    auto_qb::runtime::Runtime runtime(config, sync, state);

    std::vector<TickSample> samples;
    Clock::time_point first_tick{};
    Clock::time_point tick_start{};
    int rule_tasks_total = 0;
    runtime.hooks().command_line = [&] {
        tick_start = Clock::now();
        if (samples.empty()) first_tick = tick_start;
    };
    runtime.hooks().task_line = [&] {
        // command_line -> task_line covers command_line + SyncPipeline
        // (fake qB HTTP full sync, parse+extract, 5000-seed store apply, stages).
        const double sync_ms = ms_since(tick_start);
        const auto rule_start = Clock::now();
        const int executed = rules.run_interval_tasks(false);
        const double rule_ms = ms_since(rule_start);
        rule_tasks_total += executed;
        const double expected_ms = static_cast<double>(samples.size()) * kPeriodMs;
        const double actual_ms = ms_since(first_tick);
        samples.push_back({expected_ms, actual_ms, actual_ms - expected_ms,
                           sync_ms, rule_ms, executed});
    };

    runtime.run(kTicks, false);
    server.stop();
    server_thread.join();

    std::vector<double> drifts;
    double sync_max_ms = 0.0, sync_total_ms = 0.0;
    double rule_max_ms = 0.0, rule_total_ms = 0.0;
    for (const auto& s : samples) {
        drifts.push_back(std::abs(s.drift_ms));
        sync_max_ms = std::max(sync_max_ms, s.sync_ms);
        sync_total_ms += s.sync_ms;
        rule_max_ms = std::max(rule_max_ms, s.rule_ms);
        rule_total_ms += s.rule_ms;
    }
    std::sort(drifts.begin(), drifts.end());
    const double max_drift_ms = drifts.empty() ? 0.0 : drifts.back();
    const double median_drift_ms = drifts.empty() ? 0.0 : drifts[drifts.size() / 2];
    const double p95_drift_ms = drifts.empty()
        ? 0.0 : drifts[std::min(drifts.size() - 1,
                                static_cast<std::size_t>(0.95 * drifts.size() + 0.999999) - 1)];

    std::cout << "5000-seed Runtime main_tick drift: ticks=" << samples.size()
              << " period_ms=" << kPeriodMs
              << " max_drift_ms=" << max_drift_ms
              << " median_drift_ms=" << median_drift_ms
              << " p95_drift_ms=" << p95_drift_ms
              << " sync_max_ms=" << sync_max_ms << " sync_total_ms=" << sync_total_ms
              << " rule_max_ms=" << rule_max_ms << " rule_total_ms=" << rule_total_ms
              << " rule_tasks=" << rule_tasks_total
              << " sync_http=" << sync_http_calls.load()
              << " write_http=" << write_http_calls.load() << "\n";
    for (std::size_t i = 0; i < samples.size(); ++i) {
        const auto& s = samples[i];
        std::cout << "  tick=" << (i + 1)
                  << " expected_ms=" << s.expected_ms
                  << " actual_ms=" << s.actual_ms
                  << " drift_ms=" << s.drift_ms
                  << " sync_ms=" << s.sync_ms
                  << " rule_ms=" << s.rule_ms
                  << " rule_tasks=" << s.rule_tasks << "\n";
    }

    // Non-vacuous checks: the real loop, 5000-seed sync, interval pump and qB
    // writes all ran, and the main-tick drift stays within the acceptance budget.
    CHECK_EQ(runtime.ticks(), kTicks);
    CHECK_EQ(static_cast<int>(samples.size()), kTicks);
    CHECK_EQ(store.snapshot()->size(), static_cast<std::size_t>(kSeeds));
    CHECK(sync_http_calls.load() >= kTicks / 2);
    CHECK(write_http_calls.load() >= 1);
    CHECK(rule_tasks_total >= 20);
    CHECK(sync_max_ms > 0.0);
    CHECK(rule_max_ms > 0.0);
    CHECK(max_drift_ms <= kMaxDriftBudgetMs);
    return auto_qb::test::finish("tick_drift");
}
