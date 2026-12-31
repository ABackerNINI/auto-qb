#include "test_framework.hpp"

#include <filesystem>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/maintenance/module.hpp"
#include "auto_qb/rules/rule_engine.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"

namespace {

auto_qb::contracts::Torrent make_torrent(const std::string& id, std::int64_t size, const std::string& name = "seed") {
    auto_qb::contracts::Torrent torrent;
    torrent.id = id;
    torrent.name = name;
    torrent.size = size;
    return torrent;
}

class FakeQb : public auto_qb::contracts::QbReadPort {
public:
    auto_qb::contracts::SyncResult sync_maindata(std::int64_t rid, bool full_update) override {
        auto_qb::contracts::SyncResult result;
        result.rid = rid + 1;
        result.full_update = full_update || mode == 0;
        if (mode == 0) {
            result.torrents["aaa"] = make_torrent("aaa", 4096);
        } else if (mode == 1) {
            // Incremental sync: existing aaa changes, bbb is new, ccc was removed.
            result.torrents["aaa"] = make_torrent("aaa", 8192, "seed-updated");
            result.torrents["bbb"] = make_torrent("bbb", 4096, "new-seed");
            result.removed = {"ccc"};
        } else {
            result.full_update = true;
            result.torrents["aaa"] = make_torrent("aaa", 4096);
            result.torrents["ddd"] = make_torrent("ddd", 4096);
        }
        return result;
    }
    std::string webapi_version() override { return "2.11.4"; }
    std::vector<auto_qb::contracts::TorrentFile> torrents_files(const auto_qb::contracts::TorrentId& id) override {
        files_requested.push_back(id);
        if (failing_files.count(id) != 0) throw std::runtime_error("files failed");
        return {};
    }
    std::vector<auto_qb::contracts::TrackerEntry> torrents_trackers(
        const auto_qb::contracts::TorrentId& id) override {
        trackers_requested.push_back(id);
        return {};
    }
    std::vector<auto_qb::contracts::Torrent> torrents_info() override { return {}; }
    int mode = 0;
    std::vector<std::string> files_requested;
    std::vector<std::string> trackers_requested;
    std::set<std::string> failing_files;
};

class FakeWrites : public auto_qb::contracts::WriteActionsPort {
public:
    explicit FakeWrites(auto_qb::contracts::TorrentMutations& store) : store_(store) {}
    auto_qb::contracts::WriteReceipt add_tags(const std::vector<auto_qb::contracts::TorrentId>& hashes,
                                              const std::vector<std::string>& tags, bool dry_run) override {
        if (!dry_run) {
            ++calls;
            last_hashes = hashes;
            last_tags = tags;
            store_.apply_add_tags(hashes, tags);
        }
        return auto_qb::contracts::WriteReceipt{"ok", "add_tags", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt remove_tags(const std::vector<auto_qb::contracts::TorrentId>&,
                                                const std::vector<std::string>&, bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "remove_tags", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt delete_tags(const std::vector<std::string>&, bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "delete_tags", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt create_category(const std::string&, bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "create_category", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt set_category(const std::vector<auto_qb::contracts::TorrentId>&, const std::string&,
                                                  bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "set_category", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt pause_torrents(const std::vector<auto_qb::contracts::TorrentId>&,
                                                    bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "pause", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt resume_torrents(const std::vector<auto_qb::contracts::TorrentId>&,
                                                     bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "resume", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt set_location(const std::vector<auto_qb::contracts::TorrentId>&, const std::string&,
                                                  bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "set_location", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt delete_torrents(const std::vector<auto_qb::contracts::TorrentId>&,
                                                    bool, bool) override {
        return auto_qb::contracts::WriteReceipt{"ok", "delete", ""};
    }
    int calls = 0;
    std::vector<std::string> last_hashes;
    std::vector<std::string> last_tags;

private:
    auto_qb::contracts::TorrentMutations& store_;
};

class ThrowingVisitor : public auto_qb::contracts::StageVisitor {
public:
    void on_torrent_added(const auto_qb::contracts::TorrentAdded&) override { throw std::runtime_error("subscriber boom"); }
};

class OrderVisitor : public auto_qb::contracts::StageVisitor {
public:
    void on_full_round(const auto_qb::contracts::FullRound&) override { stages.push_back("FullRound"); }
    void on_transitions(const auto_qb::contracts::Transitions&) override { stages.push_back("Transitions"); }
    void on_events_removed(const auto_qb::contracts::EventsRemoved& e) override {
        stages.push_back("EventsRemoved");
        removed = e.names;
    }
    void on_new_torrents_observed(const auto_qb::contracts::NewTorrentsObserved&) override {
        stages.push_back("NewTorrentsObserved");
    }
    void on_events_added(const auto_qb::contracts::EventsAdded&) override { stages.push_back("EventsAdded"); }
    void on_torrent_added(const auto_qb::contracts::TorrentAdded& e) override {
        stages.push_back("TorrentAdded");
        added.push_back(e.id);
    }
    void on_removed_scan(const auto_qb::contracts::RemovedScan&) override { stages.push_back("RemovedScan"); }
    void on_post(const auto_qb::contracts::Post&) override { stages.push_back("Post"); }
    std::vector<std::string> stages;
    std::vector<std::string> added;
    std::vector<std::string> removed;
};

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) {
        std::cerr << "usage: test_pipeline <minimal.yml>\n";
        return 2;
    }
    auto loaded = auto_qb::config_runtime::load_config_file(argv[1]);
    CHECK(loaded.config != nullptr);
    if (!loaded.config) {
        for (const auto& e : loaded.errors) std::cerr << "config error: " << e << "\n";
        return auto_qb::test::finish("pipeline");
    }
    FakeQb qb;
    auto_qb::torrent_store::TorrentStore store;
    auto_qb::sync_pipeline::StageBoard board;
    FakeWrites writes(store);
    auto_qb::rules::RuleEngine rules(loaded.config, store, writes);
    OrderVisitor order;
    board.subscribe(order);
    board.subscribe(rules);
    auto_qb::sync_pipeline::SyncPipeline pipeline(qb, store, board);
    pipeline.run_once(false);
    // F6: no unconditional detail prefetch when no consumer needs files/trackers.
    CHECK(qb.files_requested.empty());
    CHECK(qb.trackers_requested.empty());

    const std::vector<std::string> expected = {"FullRound", "Transitions", "EventsRemoved", "NewTorrentsObserved",
                                               "EventsAdded", "TorrentAdded", "RemovedScan", "Post"};
    CHECK(order.stages == expected);
    CHECK_EQ(writes.calls, 1);
    CHECK_EQ(writes.last_hashes.size(), static_cast<std::size_t>(1));
    if (!writes.last_tags.empty()) CHECK_EQ(writes.last_tags[0], std::string("cpp-baseline-rule"));
    const auto snap = store.snapshot();
    CHECK(snap->at("aaa")->tags.contains("cpp-baseline-rule"));

    // Incremental update: unchanged existing torrent (aaa) is not "added"; bbb is new; ccc removed.
    qb.mode = 1;
    order.stages.clear();
    order.added.clear();
    order.removed.clear();
    const int calls_before = writes.calls;
    pipeline.run_once(false);
    CHECK(qb.files_requested.empty());
    CHECK(qb.trackers_requested.empty());
    CHECK(order.added == std::vector<std::string>{"bbb"});
    CHECK(order.removed == std::vector<std::string>{"ccc"});
    CHECK_EQ(writes.calls, calls_before + 1);
    CHECK_EQ(store.snapshot()->at("bbb")->tags.contains("cpp-baseline-rule"), true);
    CHECK(!store.snapshot()->find("ccc"));

    // Full update snapshot: every torrent in the snapshot is processed as (re)discovered.
    qb.mode = 2;
    order.stages.clear();
    order.added.clear();
    order.removed.clear();
    pipeline.run_once(false);
    CHECK(qb.files_requested.empty());
    CHECK(qb.trackers_requested.empty());
    CHECK(order.added == (std::vector<std::string>{"aaa", "ddd"}));
    CHECK(!store.snapshot()->find("bbb"));
    CHECK_EQ(store.snapshot()->at("ddd")->tags.contains("cpp-baseline-rule"), true);

    // On-demand detail consumer: maintenance requests files only for new torrents, and a
    // detail failure is swallowed by maintenance itself. Per the stage contract
    // (ARCHITECTURE.md section 1, invariant 3) a throwing subscriber is NOT isolated:
    // the exception aborts the rest of the TorrentAdded stage and propagates unchanged
    // out of run_once, later subscribers are not called, rid is not advanced, and no
    // write is issued.
    auto episode_cfg = std::make_shared<auto_qb::contracts::ConfigView>(*loaded.config);
    episode_cfg->add_episode_tags.enabled = true;
    FakeQb detail_qb;
    detail_qb.failing_files.insert("aaa");
    auto_qb::torrent_store::TorrentStore detail_store;
    auto_qb::sync_pipeline::StageBoard detail_board;
    FakeWrites detail_writes(detail_store);
    auto_qb::maintenance::MaintenanceModule maintenance([&] { return episode_cfg; }, detail_qb, detail_store,
                                                         detail_writes);
    ThrowingVisitor throwing;
    OrderVisitor detail_order;
    detail_board.subscribe(maintenance);
    detail_board.subscribe(throwing);
    detail_board.subscribe(detail_order);
    auto_qb::sync_pipeline::SyncPipeline detail_pipeline(detail_qb, detail_store, detail_board);

    bool detail_threw = false;
    std::string detail_what;
    try {
        detail_pipeline.run_once(false);
    } catch (const std::runtime_error& e) {
        detail_threw = true;
        detail_what = e.what();
    }
    CHECK(detail_threw);
    CHECK(detail_what.find("subscriber boom") != std::string::npos);
    // The exception escaped before rid advancement and before any write.
    CHECK_EQ(detail_pipeline.rid(), static_cast<std::int64_t>(0));
    CHECK_EQ(detail_writes.calls, 0);
    // Maintenance runs before the throwing subscriber and still pulls files on demand;
    // its own files-fetch failure is swallowed by maintenance (maintenance-layer semantics).
    CHECK(detail_qb.files_requested == std::vector<std::string>({"aaa"}));
    CHECK(detail_qb.trackers_requested.empty());
    // The later subscriber never receives TorrentAdded; stages stop at EventsAdded,
    // while the earlier stages still ran.
    CHECK(detail_order.added.empty());
    const std::vector<std::string> before_throwing = {"FullRound", "Transitions", "EventsRemoved",
                                                      "NewTorrentsObserved", "EventsAdded"};
    CHECK(detail_order.stages == before_throwing);

    auto_qb::sync_pipeline::StageBoard dry_board;
    auto_qb::torrent_store::TorrentStore dry_store;
    FakeWrites dry_writes(dry_store);
    auto_qb::rules::RuleEngine dry_rules(loaded.config, dry_store, dry_writes);
    dry_board.subscribe(dry_rules);
    qb.mode = 0;
    auto_qb::sync_pipeline::SyncPipeline dry_pipeline(qb, dry_store, dry_board);
    dry_pipeline.run_once(true);
    CHECK_EQ(dry_writes.calls, 0);
    CHECK(dry_store.snapshot()->at("aaa")->tags.empty());
    return auto_qb::test::finish("pipeline");
}