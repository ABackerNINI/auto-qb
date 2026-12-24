#include "test_framework.hpp"

#include <filesystem>
#include <fstream>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "app.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/state_ledger/state.hpp"
#include "auto_qb/fuse/module.hpp"
#include "auto_qb/grouping/module.hpp"
#include "auto_qb/hr/module.hpp"
#include "auto_qb/maintenance/module.hpp"
#include "auto_qb/notify/module.hpp"
#include "auto_qb/ops/module.hpp"
#include "auto_qb/relocate/module.hpp"
#include "auto_qb/tracker/module.hpp"
#include "auto_qb/traffic_monitor/module.hpp"
#include "auto_qb/transfer/module.hpp"
#include "auto_qb/webui/module.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"

namespace {

// Recording visitor verifies StageBoard broadcast order and subscriber de-duplication.
// The 11 sync-pipeline domain modules expose optional stage hooks; this test is a
// construction/subscription/broadcast smoke test, not a behavioral acceptance test.
// speed_policy is a periodic task-line module with required traffic/write ports and
// is covered directly by test_speed_policy rather than by a dependency-free constructor.
class RecordingVisitor : public auto_qb::contracts::StageVisitor {
public:
    void on_full_round(const auto_qb::contracts::FullRound&) override { stages.push_back("FullRound"); }
    void on_transitions(const auto_qb::contracts::Transitions&) override { stages.push_back("Transitions"); }
    void on_events_removed(const auto_qb::contracts::EventsRemoved&) override { stages.push_back("EventsRemoved"); }
    void on_new_torrents_observed(const auto_qb::contracts::NewTorrentsObserved&) override {
        stages.push_back("NewTorrentsObserved");
    }
    void on_events_added(const auto_qb::contracts::EventsAdded&) override { stages.push_back("EventsAdded"); }
    void on_torrent_added(const auto_qb::contracts::TorrentAdded&) override { stages.push_back("TorrentAdded"); }
    void on_removed_scan(const auto_qb::contracts::RemovedScan&) override { stages.push_back("RemovedScan"); }
    void on_post(const auto_qb::contracts::Post&) override { stages.push_back("Post"); }
    std::vector<std::string> stages;
};

class FuseAssemblyTorrents final : public auto_qb::contracts::TorrentReadModel {
public:
    std::shared_ptr<const auto_qb::contracts::Snapshot> snapshot() const override {
        return std::make_shared<const auto_qb::contracts::Snapshot>();
    }

    std::optional<auto_qb::contracts::Torrent> find(
        const auto_qb::contracts::TorrentId&) const override {
        return std::nullopt;
    }
};

class FuseAssemblyWrites final : public auto_qb::contracts::WriteActionsPort {
public:
    auto_qb::contracts::WriteReceipt ok() {
        auto_qb::contracts::WriteReceipt receipt;
        receipt.status = "ok";
        return receipt;
    }

    auto_qb::contracts::WriteReceipt add_tags(
        const std::vector<auto_qb::contracts::TorrentId>&,
        const std::vector<std::string>&, bool) override { return ok(); }
    auto_qb::contracts::WriteReceipt remove_tags(
        const std::vector<auto_qb::contracts::TorrentId>&,
        const std::vector<std::string>&, bool) override { return ok(); }
    auto_qb::contracts::WriteReceipt delete_tags(const std::vector<std::string>&, bool) override {
        return ok();
    }
    auto_qb::contracts::WriteReceipt create_category(const std::string&, bool) override {
        return ok();
    }
    auto_qb::contracts::WriteReceipt set_category(
        const std::vector<auto_qb::contracts::TorrentId>&, const std::string&, bool) override {
        return ok();
    }
    auto_qb::contracts::WriteReceipt pause_torrents(
        const std::vector<auto_qb::contracts::TorrentId>&, bool) override { return ok(); }
    auto_qb::contracts::WriteReceipt resume_torrents(
        const std::vector<auto_qb::contracts::TorrentId>&, bool) override { return ok(); }
    auto_qb::contracts::WriteReceipt set_location(
        const std::vector<auto_qb::contracts::TorrentId>&, const std::string&, bool) override {
        return ok();
    }
    auto_qb::contracts::WriteReceipt delete_torrents(
        const std::vector<auto_qb::contracts::TorrentId>&, bool, bool) override { return ok(); }
    auto_qb::contracts::WriteReceipt set_download_limit(
        const std::vector<auto_qb::contracts::TorrentId>&, int, bool) override { return ok(); }
    auto_qb::contracts::WriteReceipt set_global_speed_limits(
        const auto_qb::contracts::GlobalSpeedWriteRequest&, bool) override { return ok(); }
};

}  // namespace

int main() {
    auto_qb::tracker::TrackerModule tracker;
    auto_qb::maintenance::MaintenanceModule maintenance;
    auto_qb::ops::OpsModule ops;
    auto_qb::grouping::GroupingModule grouping;
    auto_qb::hr::HrModule hr;
    auto_qb::relocate::RelocateModule relocate;
    auto_qb::traffic_monitor::TrafficMonitorModule traffic_monitor;
    auto fuse_config = std::make_shared<auto_qb::contracts::ConfigView>();
    FuseAssemblyTorrents fuse_torrents;
    FuseAssemblyWrites fuse_writes;
    auto_qb::fuse::FuseModule fuse(fuse_config, fuse_torrents, fuse_writes);
    auto_qb::transfer::TransferModule transfer;
    auto_qb::webui::WebuiModule webui;
    auto_qb::notify::NotifyModule notify;

    const std::set<std::string> names = {
        tracker.module_name(),     maintenance.module_name(), ops.module_name(),       grouping.module_name(),
        hr.module_name(),          relocate.module_name(),    traffic_monitor.module_name(),
        fuse.module_name(),        transfer.module_name(),    webui.module_name(),    notify.module_name(),
    };
    CHECK_EQ(names.size(), static_cast<std::size_t>(11));

    // Construction and subscription smoke: all sync-stage modules construct, have unique names,
    // and can be wired onto the same stage board without interference.
    auto_qb::sync_pipeline::StageBoard board;
    RecordingVisitor recorder;
    board.subscribe(recorder);
    board.subscribe(recorder);  // duplicate subscription must be ignored
    board.subscribe(tracker);
    board.subscribe(maintenance);
    board.subscribe(ops);
    board.subscribe(grouping);
    board.subscribe(hr);
    board.subscribe(relocate);
    board.subscribe(traffic_monitor);
    board.subscribe(fuse);
    board.subscribe(transfer);
    board.subscribe(webui);
    board.subscribe(notify);
    board.emit_full_round(false);
    board.emit_transitions({"a"});
    board.emit_events_removed({"r"});
    board.emit_new_torrents_observed({"a"});
    board.emit_events_added({"r"});
    board.emit_torrent_added("a", false);
    board.emit_removed_scan({"r"});
    board.emit_post();
    const std::vector<std::string> expected = {"FullRound",       "Transitions",    "EventsRemoved",
                                               "NewTorrentsObserved", "EventsAdded", "TorrentAdded",
                                               "RemovedScan",     "Post"};
    CHECK(recorder.stages == expected);

    // LedgerTransferStateSlice rollback: first save has no old key, and a later
    // failed atomic write restores the previous transfer projection while other
    // ledger keys remain untouched.
    {
        namespace fs = std::filesystem;
        const fs::path root =
            fs::temp_directory_path() / "auto-qb-transfer-ledger-rollback";
        std::error_code ec;
        fs::remove_all(root, ec);
        fs::create_directories(root, ec);

        {
            const fs::path blocker = root / "state-file-is-not-dir";
            std::ofstream out(blocker, std::ios::binary);
            out << "blocker";
            out.close();

            auto ledger = std::make_unique<auto_qb::state_ledger::StateLedger>(
                blocker / "state.json");
            auto slice = auto_qb::app::make_transfer_state_slice(*ledger);
            auto_qb::transfer::TransferState state;
            state.updated_at = 1.0;
            auto_qb::transfer::TransferRecord record;
            record.hash = "first";
            record.status = "success";
            state.results["first"] = record;

            std::string error;
            CHECK(!slice->save(state, &error));
            CHECK(!error.empty());
            CHECK(!ledger->data().contains(auto_qb::transfer::kStateKey));
            CHECK(slice->get().results.empty());
        }

        {
            const fs::path state_path = root / "good" / "state.json";
            fs::create_directories(state_path.parent_path(), ec);
            auto ledger = std::make_unique<auto_qb::state_ledger::StateLedger>(state_path);
            CHECK(ledger->load());

            auto slice = auto_qb::app::make_transfer_state_slice(*ledger);
            auto_qb::transfer::TransferState old_state;
            old_state.updated_at = 11.0;
            auto_qb::transfer::TransferRecord old_record;
            old_record.hash = "old-hash";
            old_record.status = "success";
            old_state.results["old-hash"] = old_record;
            std::string error;
            CHECK(slice->save(old_state, &error));
            CHECK(error.empty());

            ledger->data()["other"] = auto_qb::state_ledger::Json{{"enabled", true}};

            // Turn the existing misc shard into a directory so atomic replacement
            // fails after the in-memory transfer projection was overwritten.
            const fs::path misc_shard = ledger->shard_dir() / "misc.v2.json";
            fs::remove(misc_shard, ec);
            fs::create_directories(misc_shard, ec);
            CHECK(fs::is_directory(misc_shard));

            auto_qb::transfer::TransferState new_state;
            new_state.updated_at = 22.0;
            auto_qb::transfer::TransferRecord new_record;
            new_record.hash = "new-hash";
            new_record.status = "failed";
            new_state.results["new-hash"] = new_record;

            CHECK(!slice->save(new_state, &error));
            CHECK(!error.empty());
            CHECK(ledger->data().contains(auto_qb::transfer::kStateKey));

            const auto rolled_back = slice->get();
            CHECK_EQ(rolled_back.updated_at, 11.0);
            CHECK_EQ(rolled_back.results.size(), 1U);
            CHECK_EQ(rolled_back.results.at("old-hash").hash,
                     std::string("old-hash"));
            CHECK(rolled_back.results.find("new-hash") ==
                  rolled_back.results.end());
            CHECK(ledger->data().contains("other"));
            CHECK(ledger->data()["other"]["enabled"].get<bool>());
        }

        fs::remove_all(root, ec);
    }

    return auto_qb::test::finish("assembly");
}