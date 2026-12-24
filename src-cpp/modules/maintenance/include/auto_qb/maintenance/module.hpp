#pragma once

#include <functional>
#include <map>
#include <memory>
#include <set>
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

// Mirrors auto_qb.infra.utils.match_tag_patterns: exact match or regex: prefix,
// with optional :ignore_case suffix; invalid regex is silently skipped.
bool match_tag_patterns(const std::string& tag, const std::vector<std::string>& patterns);

struct MaintenanceState {
    // hash -> category last written by set_category (Python state.auto_categories).
    std::map<std::string, std::string> auto_categories;
};

struct MaintenanceUpdate {
    bool planned = false;
    bool acted = false;
};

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

    // Maintenance tag/category pipeline (mirrors maintenance_mod.py). High-risk writes are
    // additive only; dry_run forwards to WriteActionsPort and changes no local state.
    bool handle_maintenance(const contracts::TorrentId& id, bool dry_run, bool force_tags = false);
    bool add_tags(const contracts::Torrent& torrent, const std::vector<std::string>& tags, bool dry_run);
    bool remove_tags(const contracts::Torrent& torrent, const std::vector<std::string>& patterns, bool dry_run);
    bool remove_similar_tags(const contracts::Torrent& torrent, const std::vector<std::string>& tags, bool dry_run);
    bool set_category(const contracts::TorrentId& id, const std::string& category, bool overwrite, bool dry_run);
    std::size_t handle_delete_tags(bool dry_run);
    std::size_t handle_delete_tags_if_has_no_torrents(bool dry_run);
    std::size_t on_removed_scan(const std::vector<contracts::TorrentId>& removed);
    void mark_external_tag_change(const contracts::TorrentId& id) { external_tag_changes_.insert(id); }
    [[nodiscard]] const MaintenanceState& state() const { return state_; }
    void set_state(MaintenanceState state) { state_ = std::move(state); }

private:
    std::function<std::shared_ptr<const contracts::ConfigView>()> config_;
    contracts::QbReadPort* qb_ = nullptr;
    contracts::TorrentReadModel* torrents_ = nullptr;
    contracts::WriteActionsPort* writes_ = nullptr;
    MaintenanceState state_;
    std::set<contracts::TorrentId> external_tag_changes_;
};

}  // namespace auto_qb::maintenance