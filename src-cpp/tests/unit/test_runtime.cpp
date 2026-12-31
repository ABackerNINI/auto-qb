#include "test_framework.hpp"

#include <atomic>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <memory>
#include <stdexcept>
#include <string>
#include <thread>
#include <utility>

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/contracts/error_event_ring.hpp"
#include "auto_qb/platform/fs.hpp"
#include "auto_qb/platform/logging.hpp"
#include "auto_qb/runtime/runtime.hpp"
#include "auto_qb/state_ledger/state.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"

namespace {

class FakeQb : public auto_qb::contracts::QbReadPort {
public:
    auto_qb::contracts::SyncResult sync_maindata(std::int64_t rid, bool full_update) override {
        ++calls;
        auto_qb::contracts::SyncResult result;
        result.rid = rid + 1;
        result.full_update = full_update || calls == 1;
        return result;
    }
    std::string webapi_version() override { return "2.11.4"; }
    std::vector<auto_qb::contracts::TorrentFile> torrents_files(const auto_qb::contracts::TorrentId&) override {
        return {};
    }
    std::vector<auto_qb::contracts::TrackerEntry> torrents_trackers(
        const auto_qb::contracts::TorrentId&) override {
        return {};
    }
    std::vector<auto_qb::contracts::Torrent> torrents_info() override { return {}; }
    int calls = 0;
};

std::shared_ptr<auto_qb::contracts::ConfigView> make_config(double sync_interval = 1.5,
                                                            double state_interval = 120.0,
                                                            double main_tick = 2.0) {
    auto config = std::make_shared<auto_qb::contracts::ConfigView>();
    auto runtime = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
    runtime->sync_interval = sync_interval;
    runtime->state_save_interval = state_interval;
    runtime->main_tick = main_tick;
    config->runtime = runtime;
    return config;
}

// Returns one torrent so the TorrentAdded stage fires; used by the recovery test.
class RecoveryQb : public auto_qb::contracts::QbReadPort {
public:
    auto_qb::contracts::SyncResult sync_maindata(std::int64_t rid, bool full_update) override {
        ++calls;
        auto_qb::contracts::SyncResult result;
        result.rid = rid + 1;
        result.full_update = full_update || calls == 1;
        auto_qb::contracts::Torrent torrent;
        torrent.id = "aaa";
        torrent.name = "seed";
        torrent.size = 4096;
        result.torrents.emplace("aaa", std::move(torrent));
        return result;
    }
    std::string webapi_version() override { return "2.11.4"; }
    std::vector<auto_qb::contracts::TorrentFile> torrents_files(const auto_qb::contracts::TorrentId&) override {
        return {};
    }
    std::vector<auto_qb::contracts::TrackerEntry> torrents_trackers(
        const auto_qb::contracts::TorrentId&) override {
        return {};
    }
    std::vector<auto_qb::contracts::Torrent> torrents_info() override { return {}; }
    int calls = 0;
};

// Throws once on the first TorrentAdded event, then stays quiet, so the second
// runtime tick can recover.
class OneShotThrowingVisitor : public auto_qb::contracts::StageVisitor {
public:
    void on_torrent_added(const auto_qb::contracts::TorrentAdded&) override {
        if (throw_once) {
            throw_once = false;
            throw std::runtime_error("subscriber boom");
        }
    }
    bool throw_once = true;
};

class RecoveryRecorder : public auto_qb::contracts::StageVisitor {
public:
    void on_full_round(const auto_qb::contracts::FullRound&) override { ++full_rounds; }
    void on_torrent_added(const auto_qb::contracts::TorrentAdded&) override { ++torrent_added; }
    void on_post(const auto_qb::contracts::Post&) override { ++posts; }
    int full_rounds = 0;
    int torrent_added = 0;
    int posts = 0;
};

}  // namespace

int main() {
    using Clock = std::chrono::steady_clock;
    const auto_qb::test::ScopedTempDir base("auto_qb_test_runtime");

    // Injectable clock: first tick saves + syncs; periods gate subsequent sync/state work.
    {
        auto config = make_config();
        FakeQb qb;
        auto_qb::torrent_store::TorrentStore store;
        auto_qb::sync_pipeline::StageBoard board;
        auto_qb::sync_pipeline::SyncPipeline pipeline(qb, store, board);
        const auto state_file = base / "clock" / "state.json";
        auto_qb::state_ledger::StateLedger state(state_file);
        auto_qb::runtime::Runtime runtime(config, pipeline, state);
        Clock::time_point now = Clock::time_point{} + std::chrono::seconds(1000);
        runtime.set_clock([&] { return now; });
        state.data()["marker"] = "v1";
        runtime.run_once(false);
        CHECK_EQ(qb.calls, 1);
        CHECK(auto_qb::platform::file_exists(state_file.string() + ".d/manifest.json"));
        auto persisted = auto_qb::platform::read_text_file(state_file.string() + ".d/misc.v2.json");
        CHECK(persisted.find("v1") != std::string::npos);

        // Not due yet: no sync and no state save.
        state.data()["marker"] = "v2";
        now += std::chrono::milliseconds(500);
        runtime.run_once(false);
        CHECK_EQ(qb.calls, 1);
        CHECK(auto_qb::platform::read_text_file(state_file.string() + ".d/misc.v2.json").find("v1") !=
              std::string::npos);

        // sync_interval reached, state interval not reached yet.
        now += std::chrono::seconds(1);
        runtime.run_once(false);
        CHECK_EQ(qb.calls, 2);
        CHECK(auto_qb::platform::read_text_file(state_file.string() + ".d/misc.v2.json").find("v1") !=
              std::string::npos);

        // state_save_interval reached -> v2 persisted.
        now += std::chrono::seconds(120);
        runtime.run_once(false);
        CHECK_EQ(qb.calls, 3);
        CHECK(auto_qb::platform::read_text_file(state_file.string() + ".d/misc.v2.json").find("v2") !=
              std::string::npos);

        runtime.stop();
        const int calls_at_stop = qb.calls;
        now += std::chrono::seconds(1000);
        runtime.run_once(false);
        CHECK_EQ(qb.calls, calls_at_stop);
    }

    // state_save_interval == 0 disables periodic saves (config semantics "0 = off").
    {
        auto config = make_config(1.0, 0.0);
        FakeQb qb;
        auto_qb::torrent_store::TorrentStore store;
        auto_qb::sync_pipeline::StageBoard board;
        auto_qb::sync_pipeline::SyncPipeline pipeline(qb, store, board);
        const auto state_file = base / "disabled" / "state.json";
        auto_qb::state_ledger::StateLedger state(state_file);
        auto_qb::runtime::Runtime runtime(config, pipeline, state);
        Clock::time_point now = Clock::time_point{} + std::chrono::seconds(1000);
        runtime.set_clock([&] { return now; });
        state.data()["marker"] = "off";
        runtime.run_once(false);
        CHECK_EQ(qb.calls, 1);
        CHECK(!auto_qb::platform::file_exists(state_file.string() + ".d/manifest.json"));
    }

    // Exception after sync still persists due state, then propagates.
    {
        auto config = make_config(1.0, 120.0);
        FakeQb qb;
        auto_qb::torrent_store::TorrentStore store;
        auto_qb::sync_pipeline::StageBoard board;
        auto_qb::sync_pipeline::SyncPipeline pipeline(qb, store, board);
        const auto state_file = base / "exception" / "state.json";
        auto_qb::state_ledger::StateLedger state(state_file);
        auto_qb::runtime::Runtime runtime(config, pipeline, state);
        Clock::time_point now = Clock::time_point{} + std::chrono::seconds(1000);
        runtime.set_clock([&] { return now; });
        state.data()["marker"] = "before-crash";
        runtime.hooks().task_line = [] { throw std::runtime_error("task boom"); };
        bool threw = false;
        try {
            runtime.run_once(false);
        } catch (const std::exception&) {
            threw = true;
        }
        CHECK(threw);
        CHECK_EQ(qb.calls, 1);
        CHECK(auto_qb::platform::file_exists(state_file.string() + ".d/manifest.json"));
        CHECK(auto_qb::platform::read_text_file(state_file.string() + ".d/misc.v2.json").find("before-crash") !=
              std::string::npos);
    }

    // Fixed cadence helper skips missed frames across the period boundary.
    const Clock::time_point t0{};
    CHECK(auto_qb::runtime::Runtime::next_tick_due(t0, std::chrono::milliseconds(100),
                                                   t0 + std::chrono::milliseconds(50)) ==
          t0 + std::chrono::milliseconds(100));
    CHECK(auto_qb::runtime::Runtime::next_tick_due(t0, std::chrono::milliseconds(100),
                                                   t0 + std::chrono::milliseconds(100)) ==
          t0 + std::chrono::milliseconds(200));
    CHECK(auto_qb::runtime::Runtime::next_tick_due(t0, std::chrono::milliseconds(100),
                                                   t0 + std::chrono::milliseconds(250)) ==
          t0 + std::chrono::milliseconds(300));

    // max_ticks == 1 executes exactly one tick; run(3) drives real EventLoop and stops.
    {
        auto config = make_config(0.001, 0.0, 0.02);
        FakeQb qb;
        auto_qb::torrent_store::TorrentStore store;
        auto_qb::sync_pipeline::StageBoard board;
        auto_qb::sync_pipeline::SyncPipeline pipeline(qb, store, board);
        const auto state_file = base / "loop" / "state.json";
        auto_qb::state_ledger::StateLedger state(state_file);
        auto_qb::runtime::Runtime runtime(config, pipeline, state);
        runtime.run(1, false);
        CHECK_EQ(runtime.ticks(), 1);
        CHECK_EQ(qb.calls, 1);
        const auto started = std::chrono::steady_clock::now();
        runtime.run(6, false);
        const auto elapsed = std::chrono::steady_clock::now() - started;
        CHECK_EQ(runtime.ticks(), 6);  // max_ticks is absolute across calls
        CHECK(elapsed >= std::chrono::milliseconds(60));
        CHECK(elapsed < std::chrono::seconds(2));
    }

    // A throwing subscriber aborts the tick: the runtime main loop catches and logs
    // the exception ("runtime tick failed"), then the next tick recovers and finishes
    // the pipeline (rid advances, the Post stage runs).
    {
        auto config = make_config(0.001, 0.0, 0.01);
        RecoveryQb qb;
        auto_qb::torrent_store::TorrentStore store;
        auto_qb::sync_pipeline::StageBoard board;
        OneShotThrowingVisitor throwing;
        RecoveryRecorder recorder;
        board.subscribe(throwing);
        board.subscribe(recorder);
        auto_qb::sync_pipeline::SyncPipeline pipeline(qb, store, board);
        const auto state_file = base / "recovery" / "state.json";
        auto_qb::state_ledger::StateLedger state(state_file);
        auto_qb::runtime::Runtime runtime(config, pipeline, state);

        auto ring = std::make_shared<auto_qb::contracts::ErrorEventRing>(10);
        auto_qb::platform::init_logging("error", ring);

        runtime.run(2, false);

        CHECK(ring->size() >= 1);
        bool logged_tick_failure = false;
        for (const auto& event : ring->latest(ring->size())) {
            if (event.detail.find("runtime tick failed") != std::string::npos) logged_tick_failure = true;
        }
        CHECK(logged_tick_failure);

        // Second tick recovered: the recorder receives TorrentAdded once, Post runs
        // once, both syncs ran, and rid advances once the second tick completes.
        CHECK_EQ(recorder.posts, 1);
        CHECK_EQ(recorder.torrent_added, 1);
        CHECK_EQ(qb.calls, 2);
        CHECK_EQ(pipeline.rid(), static_cast<std::int64_t>(1));
        CHECK_EQ(runtime.ticks(), 2);

        auto_qb::platform::init_logging("info", nullptr);
    }

    // Runtime::post executes callbacks queued from other threads on the main
    // loop thread (the single-writer guarantee for the web command bridge).
    {
        auto config = make_config(0.001, 0.0, 0.01);
        FakeQb qb;
        auto_qb::torrent_store::TorrentStore store;
        auto_qb::sync_pipeline::StageBoard board;
        auto_qb::sync_pipeline::SyncPipeline pipeline(qb, store, board);
        const auto state_file = base / "post" / "state.json";
        auto_qb::state_ledger::StateLedger state(state_file);
        auto_qb::runtime::Runtime runtime(config, pipeline, state);

        std::atomic<bool> ready{false};
        std::atomic<int> posted_calls{0};
        std::thread::id loop_thread;
        std::thread::id posted_thread;
        const auto caller_thread = std::this_thread::get_id();
        std::thread runner([&] {
            runtime.post([&] {
                loop_thread = std::this_thread::get_id();
                ready.store(true);
            });
            runtime.run(-1, false);
        });
        for (int i = 0; i < 200 && !ready.load(); ++i) {
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
        if (!ready.load()) runtime.stop();
        runtime.post([&] {
            posted_thread = std::this_thread::get_id();
            ++posted_calls;
            runtime.stop();
        });
        runner.join();
        CHECK(ready.load());
        CHECK_EQ(posted_calls.load(), 1);
        CHECK(posted_thread != std::thread::id{});
        CHECK_EQ(posted_thread, loop_thread);
        CHECK(posted_thread != caller_thread);
    }

    return auto_qb::test::finish("runtime");
}