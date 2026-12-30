#pragma once

#include <cstdint>
#include <functional>
#include <memory>
#include <optional>
#include <string>
#include <utility>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/contracts/ports.hpp"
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
struct TransferBatchResult;
}  // namespace auto_qb::transfer

namespace auto_qb::contracts {
struct TransferTargetView;
struct TrafficSnapshotView;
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

namespace auto_qb::qb_client {
class QbClient;
}

namespace auto_qb::webui {
class WebuiModule;
}

namespace auto_qb::app {

// Injection seam for run_app's live qB alt-speed reads (app.cpp composition
// root wiring, covered by unit tests without a real qB server).
struct AppWebSpeedReadPort {
    virtual ~AppWebSpeedReadPort() = default;
    virtual std::optional<int> speed_limits_mode() = 0;
    virtual std::optional<std::pair<std::int64_t, std::int64_t>>
    alt_speed_limits_kib() = 0;
    // Live qB global (main) speed limits in KiB/s (upload, download).
    // Missing/unavailable yields nullopt; the read closure treats any missing
    // read as the whole group unavailable (Python all-or-nothing).
    virtual std::optional<std::pair<std::int64_t, std::int64_t>>
    global_speed_limits_kib() = 0;
};

// Composition-root adapters from a real QbClient; also exercised directly by
// tests against a local httplib stub so the wiring cannot silently drift.
std::unique_ptr<AppWebSpeedReadPort> make_qb_app_web_speed_port(
    qb_client::QbClient& qb);
std::function<contracts::WebJson()> make_qb_server_state_reader(
    qb_client::QbClient& qb);

// Fills alt_on / alt_current on a /api/speed/mode payload from live qB reads.
// Any failure or missing value leaves both fields null (never fabricated).
contracts::WebJson apply_live_alt_speed(contracts::WebJson speed,
                                        AppWebSpeedReadPort& qb);

// Projects the traffic snapshot onto the Python public_traffic_view shape for
// status.traffic (B8).  No usable snapshot / off source -> stale default tree.
contracts::WebJson project_traffic_view(
    const std::optional<contracts::TrafficSnapshotView>& snapshot,
    const contracts::ConfigView& config);

// B9: curve_enabled / curve_target from the traffic view (torrent_detail.py:
// traffic state non-empty/non-"disabled" counts as enabled; an explicitly
// disabled speed_policy config forces off).  Returns {enabled, target} where
// target is null when disabled, otherwise {upload_kib, download_kib} from the
// view's limit.target.
std::pair<bool, contracts::WebJson> speed_mode_curve(
    const contracts::WebJson& traffic_view,
    const contracts::ConfigView& config);

struct AppWebReadModelDeps {
    std::function<std::size_t()> torrent_count;
    std::function<std::int64_t()> search_revision;
    std::function<std::int64_t()> state_revision;
    std::function<contracts::WebJson()> groups;
    std::function<contracts::WebJson()> torrents;
    std::function<contracts::WebJson()> category_definitions;
    std::function<contracts::WebJson()> tag_definitions;
    std::function<contracts::WebJson()> speed_mode;
    std::function<contracts::WebJson()> server_state;
    // Projected traffic view (Python `public_traffic_view` shape) attached to
    // `status.traffic` on /api/status and every /api/state route.  Leave empty
    // for read-model-only tests: the status then keeps the legacy empty object
    // fallback instead of fabricating a snapshot.
    std::function<contracts::WebJson()> traffic_view;
    // Typed store rows behind the snapshot's `torrents`/`groups` (plan
    // cpp-acceptance-perf B1).  When set, every read takes one store
    // snapshot, derives `torrent_count`/`groups`/`torrents` from it (those
    // three hooks are then not consulted) and hands it out together with the
    // DOM.  Leave empty for DOM-only deps: the read model then publishes no
    // typed rows and /api/state takes the DOM path.
    std::function<std::shared_ptr<const contracts::Snapshot>()> store_snapshot;
};

std::shared_ptr<contracts::WebReadModelPort> create_app_web_read_model(
    std::string config_path,
    std::shared_ptr<const contracts::ConfigView> config,
    torrent_store::TorrentStore& store,
    sync_pipeline::SyncPipeline& sync,
    std::function<contracts::WebJson()> speed_mode = {});

std::shared_ptr<contracts::WebReadModelPort> create_app_web_read_model(
    std::string config_path,
    std::shared_ptr<const contracts::ConfigView> config,
    AppWebReadModelDeps deps);

struct WebCommandProcessResult {
    contracts::WebJson result;
    std::string error;
    int http_status = 200;
    std::string error_code;
};

contracts::WebJson torrent_to_web_json(const contracts::Torrent& torrent);

// 测试/参考实现复用：从存储快照派生 groups/singles/torrents 行（与 /api/state
// DOM 投影同一路径）。返回对象键：groups / singles / torrents。
contracts::WebJson project_web_rows(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs);

// 测试/参考实现复用：从存储快照派生追剧视图（与 build_snapshot 同一聚合路径）。
// 返回 {"list": [剧行], "unrecognized": [hash...]}；name-only 解析，文件兜底
// （refine_with_files）在 C++ typed 路径暂无数据源，本期不移植。
contracts::WebJson project_shows_view(
    const contracts::Snapshot& records,
    const std::vector<contracts::TrackerConfigView>& confs);

using ConfigUpdatedCallback =
    std::function<void(const std::shared_ptr<const contracts::ConfigView>&)>;

class WebCommandProcessor {
public:
    WebCommandProcessor(
        std::shared_ptr<const contracts::ConfigView> initial_config,
        notify::NotifyModule* notify,
        webui::WebuiModule* web,
        std::string config_path = {},
        std::string backup_dir = {});

    WebCommandProcessResult process(const contracts::WebCommand& command);

    // Read-only configuration preview.  It reuses merge/mask/validation/diff
    // logic but never writes disk, backs up, reloads, or mutates in-memory
    // processor state.
    WebCommandProcessResult preview_config(
        const contracts::WebJson& request_body);

    void set_persistence_paths(std::string config_path,
                               std::string backup_dir) {
        config_path_ = std::move(config_path);
        backup_dir_ = std::move(backup_dir);
    }

    void set_config_updated_callback(ConfigUpdatedCallback callback) {
        config_updated_ = std::move(callback);
    }

    // Hot-apply an externally committed config (e.g. backup import) so live
    // views and the WebUI read model refresh without a process restart.
    void notify_config_updated(
        const std::shared_ptr<const contracts::ConfigView>& updated);

    // Main-loop executor for domain write commands submitted by extension
    // routes (categories/tags/speed/...).  Set by the composition root.
    using DomainCommandHandler =
        std::function<WebCommandProcessResult(const contracts::WebCommand&)>;
    void set_domain_command_handler(DomainCommandHandler handler) {
        domain_handler_ = std::move(handler);
    }

    const contracts::NotifyConfigView& notify_config() const {
        return current_notify_;
    }
    const contracts::WebConfigView& web_config() const {
        return current_web_;
    }
    const std::shared_ptr<const contracts::ConfigView>& full_config() const {
        return current_full_config_;
    }

private:
    WebCommandProcessResult process_config_command(
        const contracts::WebCommand& command,
        const std::string& command_type);

    std::shared_ptr<const contracts::ConfigView> initial_config_;
    std::shared_ptr<const contracts::ConfigView> current_full_config_;
    notify::NotifyModule* notify_;
    webui::WebuiModule* web_;
    std::string config_path_;
    std::string backup_dir_;
    ConfigUpdatedCallback config_updated_;
    DomainCommandHandler domain_handler_;
    contracts::NotifyConfigView current_notify_;
    contracts::WebConfigView current_web_;
};

void drain_web_commands(webui::WebuiModule& web,
                         WebCommandProcessor& processor);

contracts::HttpResponse make_json_http_response(
    int status, contracts::WebJson body);

contracts::WebJson transfer_batch_json(
    const transfer::TransferBatchResult& batch);
contracts::WebJson transfer_progress_json(
    const transfer::TransferBatchResult& batch);
contracts::WebJson transfer_state_body(
    contracts::WebJson state,
    const transfer::TransferBatchResult& batch);
contracts::WebJson transfer_batches_body(
    const transfer::TransferBatchResult& batch);

contracts::WebJson traffic_history_json(
    const contracts::TrafficSnapshotView* snapshot);
contracts::HttpResponse traffic_history_response(
    std::function<std::optional<contracts::TrafficSnapshotView>()> read);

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