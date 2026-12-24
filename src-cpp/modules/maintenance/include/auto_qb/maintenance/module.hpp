#pragma once

#include <functional>
#include <memory>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/contracts/types.hpp"

namespace auto_qb::maintenance {

// Mirrors auto_qb.core.episodes pure helpers (episode markers, video filter, contiguous formatting).
bool name_has_episode_marker(const std::string& name);
std::vector<int> extract_episodes_from_names(const std::vector<std::string>& names);
std::vector<int> extract_episodes_from_files(const std::vector<contracts::TorrentFile>& files);
std::string format_episode_tag(const std::vector<int>& episodes, const std::string& single_template,
                               const std::string& multi_template);

class MaintenanceModule : public contracts::StageVisitor {
public:
    MaintenanceModule() = default;
    MaintenanceModule(std::function<std::shared_ptr<const contracts::ConfigView>()> config,
                      contracts::QbReadPort& qb, contracts::TorrentReadModel& torrents,
                      contracts::WriteActionsPort& writes);

    static const char* module_name();

    // New-torrent path: parse files once and add a contiguous episode tag (conservative:
    // non-contiguous/missing files skip tagging). Existing refresh stages never tag.
    void on_torrent_added(const contracts::TorrentAdded& event) override;

private:
    std::function<std::shared_ptr<const contracts::ConfigView>()> config_;
    contracts::QbReadPort* qb_ = nullptr;
    contracts::TorrentReadModel* torrents_ = nullptr;
    contracts::WriteActionsPort* writes_ = nullptr;
};

}  // namespace auto_qb::maintenance