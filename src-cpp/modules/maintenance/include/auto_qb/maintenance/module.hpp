#pragma once

#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_claims.hpp"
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

// HR write-chain gate verdict supplied by the app-layer verdict provider
// (evaluate_member_hr mirrors Python TorrentRecord judgement). The provider
// returns nullopt when no verdict is available; the chain then conservatively
// skips writing. Excluded status is computed inside the module from the rule's
// exclude tables, so it is not part of this verdict.
struct HrWriteVerdict {
    bool satisfied = false;       // final satisfied flag (site conclusion prioritized)
    bool has_judgement = false;   // site judgement present
    bool judged_released = false;  // released/terminal/exempt record: leave as-is
    bool judged_is_hr = false;      // passive HR hit under site authority: still tag
};
using HrVerdictProvider = std::function<std::optional<HrWriteVerdict>(const contracts::Torrent&)>;

class MaintenanceModule : public contracts::StageVisitor {
public:
    MaintenanceModule() = default;
    MaintenanceModule(std::function<std::shared_ptr<const contracts::ConfigView>()> config,
                      contracts::QbReadPort& qb, contracts::TorrentReadModel& torrents,
                      contracts::WriteActionsPort& writes);

    static const char* module_name();
    static contracts::ConfigClaim config_claim() {
        return {module_name(),
                {"delete_tags", "delete_tags_if_has_no_torrents", "add_episode_tags",
                 "maintenance_tag_mode", "remove_similar_tags", "hr"}};
    }

    // New-torrent path: parse files once and add a contiguous episode tag (conservative:
    // non-contiguous/missing files skip tagging). Existing refresh stages never tag.
    void on_torrent_added(const contracts::TorrentAdded& event) override;

    // L2 配置重建(queue_rebuilt 相位): 重新登记全局清理任务的模块侧等价物。C++ 无独立任务队列,
    // 全局清理由 MaintenancePump 按 interval 节流调度; 本回调记录重建事件并经 rebuild_hook_
    // 通知泵重置节流/游标, 使下一拍按新配置重跑全局清理(对齐 Python _on_queue_rebuilt ->
    // _register_global_tasks, 幂等; dry-run 门禁仍在各写动作链内)。
    void on_queue_rebuilt(const contracts::QueueRebuilt& event) override;
    using RebuildHook = std::function<void()>;
    void set_rebuild_hook(RebuildHook hook) { rebuild_hook_ = std::move(hook); }
    [[nodiscard]] std::size_t queue_rebuilt_count() const { return queue_rebuilt_; }

    // Maintenance tag/category pipeline (mirrors maintenance_mod.py). High-risk writes are
    // additive only; dry_run forwards to WriteActionsPort and changes no local state.
    bool handle_maintenance(const contracts::TorrentId& id, bool dry_run, bool force_tags = false);
    // Mirrors maintenance_mod.add_hr_tag_or_category: gates (hr config present ->
    // excluded table -> released/terminal -> exempt old seed), then writes the
    // satisfied tag/category or the HR tag/category through the existing write paths.
    bool add_hr_tag_or_category(const contracts::TorrentId& id, bool dry_run);
    // App-layer seam: supplies the per-torrent site judgement and final satisfied
    // flag. Empty by default: HR write chain then skips conservatively.
    void set_hr_verdict_provider(HrVerdictProvider provider) { hr_verdict_ = std::move(provider); }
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
    HrVerdictProvider hr_verdict_;
    std::size_t queue_rebuilt_ = 0;
    RebuildHook rebuild_hook_;
};

}  // namespace auto_qb::maintenance