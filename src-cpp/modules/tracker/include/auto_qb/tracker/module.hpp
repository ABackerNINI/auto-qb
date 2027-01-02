#pragma once

#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"

namespace auto_qb::tracker {

// Mirrors auto_qb.infra.utils.match_tracker_confs: hostname exact-or-subdomain matching.
std::vector<std::string> tracker_hosts(const std::vector<std::string>& urls);
std::vector<contracts::TrackerConfigView> match_tracker_confs(
    const std::vector<contracts::TrackerConfigView>& trackers, const std::vector<std::string>& urls);

// Odd KiB/s is a user-set manual limit (Python infra.utils.is_manual_speed_limit).
bool is_manual_speed_limit(std::int64_t value_bytes);

class TrackerModule final : public contracts::StageVisitor {
public:
    using TrackerUrlsProvider =
        std::function<std::vector<std::string>(const contracts::TorrentId&)>;
    using LogInfo = std::function<void(const std::string&)>;

    TrackerModule() = default;
    TrackerModule(std::shared_ptr<const contracts::ConfigView> config,
                  contracts::TorrentReadModel& store,
                  contracts::WriteActionsPort& writes,
                  TrackerUrlsProvider urls_provider = {},
                  LogInfo log_info = {});

    static const char* module_name();
    static contracts::ConfigClaim config_claim() {
        return {module_name(), {"trackers"}};
    }

    void set_config(std::shared_ptr<const contracts::ConfigView> config);

    // Python TrackerModule.subscribe("torrents_added"): apply per-torrent
    // upload/download speed limits from the matched tracker configuration.
    void on_torrent_added(const contracts::TorrentAdded& event) override;
    void apply_speed_limit(const contracts::Torrent& torrent,
                           const contracts::TrackerConfigView& conf, bool dry_run);

private:
    void apply_single_speed_limit(const contracts::Torrent& torrent, bool upload,
                                  int value, bool dry_run);

    std::shared_ptr<const contracts::ConfigView> config_;
    contracts::TorrentReadModel* store_ = nullptr;
    contracts::WriteActionsPort* writes_ = nullptr;
    TrackerUrlsProvider urls_provider_;
    LogInfo log_info_;
};

}  // namespace auto_qb::tracker
