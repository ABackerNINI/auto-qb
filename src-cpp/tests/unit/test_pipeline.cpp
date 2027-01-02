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
        if (mode == 3) throw std::runtime_error("maindata boom");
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

// 探针: 在相位期间读 pipeline.site_provisional(), 验证首代窗口内为 true、后代翻假。
class ProbeVisitor : public auto_qb::contracts::StageVisitor {
public:
    const auto_qb::sync_pipeline::SyncPipeline* pipeline = nullptr;
    bool transitions_provisional = false;
    bool post_provisional = false;
    void on_transitions(const auto_qb::contracts::Transitions&) override {
        if (pipeline) transitions_provisional = pipeline->site_provisional();
    }
    void on_post(const auto_qb::contracts::Post&) override {
        if (pipeline) post_provisional = pipeline->site_provisional();
    }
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

    // site_provisional 首代位: 首轮相位窗口内 true, run_once 返回后 false; 第二轮全程 false。
    {
        auto_qb::torrent_store::TorrentStore prov_store;
        auto_qb::sync_pipeline::StageBoard prov_board;
        ProbeVisitor probe;
        prov_board.subscribe(probe);
        auto_qb::sync_pipeline::SyncPipeline prov_pipeline(qb, prov_store, prov_board);
        probe.pipeline = &prov_pipeline;
        CHECK_EQ(prov_pipeline.site_provisional(), false);

        qb.mode = 0;
        prov_pipeline.run_once(false);
        CHECK_EQ(probe.transitions_provisional, true);  // 首轮中段可见
        CHECK_EQ(probe.post_provisional, true);         // emit_post 之前仍可见
        CHECK_EQ(prov_pipeline.site_provisional(), false);  // 返回后翻假

        qb.mode = 1;
        probe.transitions_provisional = false;
        probe.post_provisional = false;
        prov_pipeline.run_once(false);
        CHECK_EQ(probe.transitions_provisional, false);  // 第二轮全程 false
        CHECK_EQ(probe.post_provisional, false);
        CHECK_EQ(prov_pipeline.site_provisional(), false);
    }

    // apply 失败: 不计成功轮、不残留 true; 随后成功轮仍按首代 provisional=true。
    {
        FakeQb fail_qb;
        auto_qb::torrent_store::TorrentStore fail_store;
        auto_qb::sync_pipeline::StageBoard fail_board;
        ProbeVisitor fail_probe;
        fail_board.subscribe(fail_probe);
        auto_qb::sync_pipeline::SyncPipeline fail_pipeline(fail_qb, fail_store, fail_board);
        fail_probe.pipeline = &fail_pipeline;

        fail_qb.mode = 3;
        bool threw = false;
        try {
            fail_pipeline.run_once(false);
        } catch (const std::runtime_error&) {
            threw = true;
        }
        CHECK(threw);
        CHECK_EQ(fail_pipeline.site_provisional(), false);

        fail_qb.mode = 0;
        fail_pipeline.run_once(false);  // 失败未占轮次, 此轮仍是首代
        CHECK_EQ(fail_probe.transitions_provisional, true);
        CHECK_EQ(fail_pipeline.site_provisional(), false);
    }

    // 相位 visitor 抛异常: 异常原样传播, 但首代位翻回 false 不 sticky; rounds_ 已计轮, 下一轮非首代。
    {
        auto_qb::torrent_store::TorrentStore ex_store;
        auto_qb::sync_pipeline::StageBoard ex_board;
        ThrowingVisitor ex_thrower;
        ProbeVisitor ex_probe;
        ex_board.subscribe(ex_thrower);
        ex_board.subscribe(ex_probe);
        auto_qb::sync_pipeline::SyncPipeline ex_pipeline(qb, ex_store, ex_board);
        ex_probe.pipeline = &ex_pipeline;

        qb.mode = 0;
        bool threw = false;
        try {
            ex_pipeline.run_once(false);
        } catch (const std::runtime_error&) {
            threw = true;
        }
        CHECK(threw);
        CHECK_EQ(ex_pipeline.site_provisional(), false);  // 不残留 true

        qb.mode = 1;
        ex_probe.transitions_provisional = false;
        bool second_threw = false;
        try {
            ex_pipeline.run_once(false);  // 已计轮, 下一轮非首代; 抛者仍订阅会再抛, 不影响探针
        } catch (const std::runtime_error&) {
            second_threw = true;
        }
        CHECK(second_threw);
        CHECK_EQ(ex_probe.transitions_provisional, false);
        CHECK_EQ(ex_pipeline.site_provisional(), false);
    }

    // dry_run 首轮同样计为成功应用轮(对齐 Python apply_sync 无条件 rounds_applied += 1, dry_run
    // 只是写门禁): 首轮相位窗口 provisional=true, 第二轮全程 false。
    {
        auto_qb::torrent_store::TorrentStore dr_store;
        auto_qb::sync_pipeline::StageBoard dr_board;
        ProbeVisitor dr_probe;
        dr_board.subscribe(dr_probe);
        auto_qb::sync_pipeline::SyncPipeline dr_pipeline(qb, dr_store, dr_board);
        dr_probe.pipeline = &dr_pipeline;

        qb.mode = 0;
        dr_pipeline.run_once(true);
        CHECK_EQ(dr_probe.transitions_provisional, true);
        CHECK_EQ(dr_pipeline.site_provisional(), false);

        qb.mode = 1;
        dr_probe.transitions_provisional = false;
        dr_pipeline.run_once(true);
        CHECK_EQ(dr_probe.transitions_provisional, false);
        CHECK_EQ(dr_pipeline.site_provisional(), false);
    }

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