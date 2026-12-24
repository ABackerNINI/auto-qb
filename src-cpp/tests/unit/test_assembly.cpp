#include "test_framework.hpp"

#include <memory>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/stages.hpp"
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
    return auto_qb::test::finish("assembly");
}