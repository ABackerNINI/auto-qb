#pragma once

#include <cstdint>
#include <functional>
#include <memory>
#include <string>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/web_ports.hpp"

namespace auto_qb::state_ledger {
class StateLedger;
}

namespace auto_qb::speed_policy {
class SpeedCurveStateSlice;
}

namespace auto_qb::fuse {
class FuseStateSlice;
}

namespace auto_qb::transfer {
class TransferDownloaderPort;
class TransferStateSlice;
}  // namespace auto_qb::transfer

namespace auto_qb::contracts {
struct TransferTargetView;
}

namespace auto_qb::torrent_store {
class TorrentStore;
}

namespace auto_qb::sync_pipeline {
class SyncPipeline;
}

namespace auto_qb::notify {
class NotifyModule;
}

namespace auto_qb::webui {
class WebuiModule;
}

namespace auto_qb::app {

struct AppWebReadModelDeps {
    std::function<std::size_t()> torrent_count;
    std::function<std::int64_t()> search_revision;
    std::function<contracts::WebJson()> groups;
};

std::shared_ptr<contracts::WebReadModelPort> create_app_web_read_model(
    std::string config_path,
    std::shared_ptr<const contracts::ConfigView> config,
    torrent_store::TorrentStore& store,
    sync_pipeline::SyncPipeline& sync);

std::shared_ptr<contracts::WebReadModelPort> create_app_web_read_model(
    std::string config_path,
    std::shared_ptr<const contracts::ConfigView> config,
    AppWebReadModelDeps deps);

struct WebCommandProcessResult {
    contracts::WebJson result;
    std::string error;
};

class WebCommandProcessor {
public:
    WebCommandProcessor(
        std::shared_ptr<const contracts::ConfigView> initial_config,
        notify::NotifyModule* notify,
        webui::WebuiModule* web);

    WebCommandProcessResult process(const contracts::WebCommand& command);

    const contracts::NotifyConfigView& notify_config() const {
        return current_notify_;
    }
    const contracts::WebConfigView& web_config() const {
        return current_web_;
    }

private:
    WebCommandProcessResult process_config_command(
        const contracts::WebCommand& command,
        const std::string& command_type);

    std::shared_ptr<const contracts::ConfigView> initial_config_;
    notify::NotifyModule* notify_;
    webui::WebuiModule* web_;
    contracts::NotifyConfigView current_notify_;
    contracts::WebConfigView current_web_;
};

void drain_web_commands(webui::WebuiModule& web,
                         WebCommandProcessor& processor);

int run_app(int argc, char** argv);

std::shared_ptr<transfer::TransferDownloaderPort> make_qb_transfer_target_adapter(
    const contracts::TransferTargetView& target);

std::unique_ptr<speed_policy::SpeedCurveStateSlice> make_speed_curve_slice(
    state_ledger::StateLedger& ledger);

std::unique_ptr<fuse::FuseStateSlice> make_fuse_state_slice(
    state_ledger::StateLedger& ledger);

std::unique_ptr<transfer::TransferStateSlice> make_transfer_state_slice(
    state_ledger::StateLedger& ledger);

}  // namespace auto_qb::app