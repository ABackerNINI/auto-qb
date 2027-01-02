#pragma once

#include <atomic>
#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <utility>
#include <vector>

#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/contracts/types.hpp"

namespace auto_qb::grouping {

constexpr int kTransitionalSkipLimit = 3;
constexpr const char* kQbIncompleteSuffix = ".!qB";

struct GroupKey {
    std::string save_path;
    std::vector<std::string> files;

    bool operator==(const GroupKey& other) const {
        return save_path == other.save_path && files == other.files;
    }
    bool operator!=(const GroupKey& other) const { return !(*this == other); }
    bool operator<(const GroupKey& other) const {
        if (save_path != other.save_path) return save_path < other.save_path;
        return files < other.files;
    }
};

struct GroupingState {
    // Keyed by the same 32-hex BLAKE2b-128 fingerprint as Python
    // TransitionalSkipCounts; persisted under state.json transitional_missing_skips.
    std::map<std::string, int> transitional_missing_skips;

    bool operator==(const GroupingState& other) const {
        return transitional_missing_skips == other.transitional_missing_skips;
    }
};

class GroupingStatePort {
public:
    virtual ~GroupingStatePort() = default;
    virtual GroupingState load() const = 0;
    virtual void save(const GroupingState& state) = 0;
};

class MemoryGroupingStateSlice : public GroupingStatePort {
public:
    GroupingState load() const override { return state_; }
    void save(const GroupingState& state) override { state_ = state; }
    const GroupingState& peek() const { return state_; }

private:
    GroupingState state_;
};

enum class PathState { Missing, Present, Undetermined };

struct PartialGroupInfo {
    GroupKey key;
    std::string name;
    std::size_t gap = 0;
};

struct GroupExpansion {
    std::vector<contracts::TorrentId> hashes;
    std::vector<GroupKey> missing_groups;
    std::size_t missing_hashes = 0;
};

struct BulkGroupRequest {
    enum class Action {
        Pause,
        Resume,
        Delete,
        AddTags,
        RemoveTags,
        SetCategory,
        SetLocation,
    };
    Action action = Action::Pause;
    std::vector<contracts::TorrentId> hashes;
    std::vector<GroupKey> group_keys;
    std::vector<std::string> tags;
    std::string category;
    std::string location;
    bool delete_files = false;
    bool confirm = false;
    bool relocate_armed = false;  // Relocation execution body is a later slice; only the gate flag exists here.
    bool dry_run = false;
};

struct BulkGroupResult {
    bool ok = false;
    std::string status = "error";
    std::string code;
    std::string message;
    std::vector<contracts::TorrentId> expanded_hashes;
    std::vector<PartialGroupInfo> partial_groups;
    contracts::WriteReceipt receipt;
};

enum class MissingScanStatus {
    Disabled,
    NoRepresentative,
    Deduplicated,
    Undetermined,
    TransitionalDeferred,
    MissingActioned,
    Healthy,
};

struct MissingScanResult {
    MissingScanStatus status = MissingScanStatus::Disabled;
    bool missing = false;
    bool size_mismatch = false;
    bool transitional = false;
    bool dry_run = false;
    int skip_count = 0;
    std::string detail;
    std::vector<contracts::TorrentId> members;
};

struct GroupView {
    GroupKey key;
    std::string short_key;
    std::string name;
    std::vector<contracts::TorrentId> members;
    bool has_missing_tag = false;
    bool explicit_only = false;
};

struct GroupingStats {
    std::size_t groups = 0;
    std::size_t members = 0;
    std::size_t assignments = 0;
    std::size_t explicit_groups = 0;
    std::size_t explicit_leaves = 0;
    std::size_t size_mismatch_pauses = 0;
    std::size_t missing_scans = 0;
    std::size_t missing_pauses = 0;
    std::size_t transitional_deferred = 0;
    std::size_t download_conflicts = 0;
    std::size_t cross_group_conflicts = 0;
    std::size_t bulk_actions = 0;
    std::size_t bulk_dry_runs = 0;
    std::size_t bulk_rejected = 0;
};

struct BulkGroupRecord {
    std::string action;
    std::string status;
    std::string code;
    std::string message;
    bool dry_run = false;
    std::size_t expanded_count = 0;
};

struct GroupingView {
    std::vector<GroupView> groups;
    GroupingStats stats;
    std::vector<BulkGroupRecord> recent_actions;
};

class GroupingModule : public contracts::StageVisitor, public contracts::GroupingPort {
public:
    GroupingModule();
    GroupingModule(std::shared_ptr<const contracts::ConfigView> config,
                   contracts::TorrentReadModel& torrents, contracts::WriteActionsPort& writes,
                   contracts::QbReadPort* qb = nullptr,
                   contracts::MaintenancePort* maintenance = nullptr);
    static const char* module_name() { return "grouping"; }
    static contracts::ConfigClaim config_claim() {
        return {module_name(), {"grouping"}};
    }

    // ---- StageVisitor ----
    void on_transitions(const contracts::Transitions& ev) override;
    void on_torrent_added(const contracts::TorrentAdded& ev) override;
    void on_removed_scan(const contracts::RemovedScan& ev) override;
    void on_post(const contracts::Post& ev) override;

    // ---- GroupingPort ----
    contracts::RuleActionOutcome run_action(const contracts::RuleActionRequest& request) override;

    // ---- Pure/key helpers ----
    static std::string path_normalize(const std::string& path);
    static std::string group_short_key(const GroupKey& key);
    static GroupKey group_key_of(const std::string& save_path,
                                 const std::map<std::string, std::int64_t>& file_map);
    static std::map<std::string, std::int64_t> files_to_map(const std::vector<contracts::TorrentFile>& files);

    // ---- Membership/explicit grouping ----
    bool assign_torrent(const contracts::TorrentId& hash,
                        const std::map<std::string, std::int64_t>& file_map, bool dry_run = false);
    bool explicit_group(const contracts::TorrentId& hash, const GroupKey& key,
                        const std::map<std::string, std::int64_t>& file_map, bool dry_run = false);
    bool explicit_leave(const contracts::TorrentId& hash, bool dry_run = false);

    // ---- Expansion / conservative gates ----
    GroupExpansion expand_group_keys(const std::vector<GroupKey>& keys,
                                     const std::vector<contracts::TorrentId>& explicit_hashes) const;
    std::vector<PartialGroupInfo> partial_groups_of(const std::vector<contracts::TorrentId>& selected) const;
    static std::string partial_group_reject_message(const std::vector<PartialGroupInfo>& partials,
                                                    const std::string& verb);
    BulkGroupResult execute_bulk(const BulkGroupRequest& request);

    // ---- Missing-file conservative scan ----
    void begin_round();
    MissingScanResult scan_group_missing(const GroupKey& key, bool dry_run = false);
    void handle_state_transition(const contracts::TorrentId& hash, const std::string& previous_state,
                                 const std::string& current_state, bool dry_run = false);
    void set_path_probe(std::function<PathState(const std::string&)> probe);

    // ---- Conflict scans (post phase; also callable directly) ----
    void check_download_conflicts(bool dry_run = false);
    void check_cross_group_conflicts(bool dry_run = false);

    // ---- State slice & visibility ----
    void set_state_slice(GroupingStatePort& slice);
    const GroupingState& state() const { return state_; }
    GroupingView view() const;
    // 返回已登记分组的快照副本(不可变索引的一份拷贝); 读侧路由/投影可跨线程安全调用。
    std::map<GroupKey, std::vector<contracts::TorrentId>> groups() const;
    std::optional<GroupKey> key_of_member(const contracts::TorrentId& hash) const;
    // 按已登记 GroupKey 取成员 hash 列表; 键未登记返回空向量。读侧路由/投影的模块事实源。
    std::vector<contracts::TorrentId> members_of_key(const GroupKey& key) const;

private:
    // 不可变读侧索引快照: 每次可变成员变更(相位结束/assign/explicit_group/leave/删除等)后由
    // publish_index() 整体发布; 读接口一次请求内只加载一份, 保证同一请求内看到同一代, 不撕裂。
    struct Index {
        std::map<GroupKey, std::vector<contracts::TorrentId>> groups;
        std::map<contracts::TorrentId, GroupKey> member_to_key;
        std::set<contracts::TorrentId> explicit_members;
    };

    std::shared_ptr<const Index> load_index() const;
    void publish_index();

    struct MemberData {
        std::map<std::string, std::int64_t> file_map;
        std::string save_path;
    };

    const contracts::GroupingConfigView& config() const;
    bool is_complete_state(const contracts::Torrent& torrent) const;
    bool is_errored_state(const contracts::Torrent& torrent) const;
    bool is_checking_state(const contracts::Torrent& torrent) const;
    bool is_downloading_state(const contracts::Torrent& torrent) const;
    bool is_stopped_state(const contracts::Torrent& torrent) const;
    bool is_active_download(const contracts::Torrent& torrent) const;
    bool valid_for_representative(const contracts::Torrent& torrent) const;
    bool has_missing_tag(const contracts::Torrent& torrent) const;
    std::vector<contracts::TorrentRef> members_of(const GroupKey& key) const;
    bool size_mismatch(const GroupKey& key) const;
    void mark_dirty(const GroupKey& key);
    void record_stats_for_assignment(const GroupKey& key, bool was_auto, bool dry_run);
    bool fetch_files(const contracts::TorrentId& hash, std::map<std::string, std::int64_t>& out);
    void retry_pending_assigns(bool dry_run);
    void handle_removed_torrents(const std::vector<contracts::TorrentId>& hashes, bool dry_run);
    void handle_save_path_changes(bool dry_run);
    void update_state_snapshot();
    void commit_state();

    std::shared_ptr<const contracts::ConfigView> config_;
    contracts::TorrentReadModel& torrents_;
    contracts::WriteActionsPort& writes_;
    contracts::QbReadPort* qb_ = nullptr;
    contracts::MaintenancePort* maintenance_ = nullptr;

    GroupKey empty_key_{};
    GroupingState state_;
    GroupingStatePort* state_slice_ = nullptr;

    std::map<GroupKey, std::vector<contracts::TorrentId>> groups_;
    std::map<contracts::TorrentId, GroupKey> member_to_key_;
    std::map<contracts::TorrentId, MemberData> member_data_;
    std::set<contracts::TorrentId> explicit_members_;
    // 发布出去的不可变索引快照(读侧事实源); 可变 maps 仅主循环相位/命令线程写, 读侧走此快照。
    std::atomic<std::shared_ptr<const Index>> index_{};

    std::set<GroupKey> missing_scanned_keys_;
    std::set<contracts::TorrentId> pending_assign_;
    std::map<contracts::TorrentId, std::string> state_snapshot_;
    std::map<contracts::TorrentId, std::string> last_save_path_;
    std::set<GroupKey> dirty_groups_;
    std::set<std::pair<GroupKey, std::string>> download_conflict_warned_;
    std::set<std::pair<GroupKey, GroupKey>> cross_group_conflict_warned_;
    bool conflicts_scanned_ = false;
    bool scan_changed_ = false;

    std::function<PathState(const std::string&)> path_probe_;
    GroupingStats stats_;
    std::vector<BulkGroupRecord> recent_actions_;
};

}  // namespace auto_qb::grouping