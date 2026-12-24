#pragma once

#include <chrono>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "auto_qb/contracts/types.hpp"

namespace auto_qb::contracts {

class TorrentReadModel {
public:
    virtual ~TorrentReadModel() = default;
    [[nodiscard]] virtual std::shared_ptr<const Snapshot> snapshot() const = 0;
    [[nodiscard]] virtual std::optional<Torrent> find(const TorrentId& id) const = 0;
    // Definition lists observed from qB sync; fakes may omit them (conservative empty set).
    [[nodiscard]] virtual std::set<std::string> all_categories() const { return {}; }
    [[nodiscard]] virtual std::set<std::string> all_tags() const { return {}; }
};

class TorrentMutations {
public:
    virtual ~TorrentMutations() = default;
    [[nodiscard]] virtual std::shared_ptr<const Snapshot> snapshot() const = 0;
    virtual void apply_sync(const SyncResult& result) = 0;
    virtual void apply_add_tags(const std::vector<TorrentId>& ids, const std::vector<std::string>& tags) = 0;
    virtual void apply_remove_tags(const std::vector<TorrentId>& ids, const std::vector<std::string>& tags) = 0;
    virtual void apply_set_category(const std::vector<TorrentId>& ids, const std::string& category) = 0;
    virtual void apply_add_category(const std::string& category) = 0;
    virtual void apply_delete_tags(const std::vector<std::string>& tags) {
        (void)tags;
    }
    virtual void apply_remove(const std::vector<TorrentId>& ids) = 0;
};

class QbReadPort {
public:
    virtual ~QbReadPort() = default;
    virtual SyncResult sync_maindata(std::int64_t rid, bool full_update) = 0;
    virtual std::string webapi_version() = 0;
    virtual std::vector<TorrentFile> torrents_files(const TorrentId& id) = 0;
    virtual std::vector<TrackerEntry> torrents_trackers(const TorrentId& id) = 0;
    virtual std::vector<Torrent> torrents_info() = 0;
    // W5 governance: warm files/trackers caches concurrently for a batch of torrents.
    virtual void prefetch_details(const std::vector<TorrentId>& ids) {
        for (const auto& id : ids) {
            try {
                (void)torrents_files(id);
            } catch (...) {
            }
            try {
                (void)torrents_trackers(id);
            } catch (...) {
            }
        }
    }
};

class WriteActionsPort {
public:
    virtual ~WriteActionsPort() = default;
    virtual WriteReceipt add_tags(const std::vector<TorrentId>& hashes, const std::vector<std::string>& tags,
                                  bool dry_run) = 0;
    virtual WriteReceipt remove_tags(const std::vector<TorrentId>& hashes, const std::vector<std::string>& tags,
                                     bool dry_run) = 0;
    virtual WriteReceipt delete_tags(const std::vector<std::string>& tags, bool dry_run) = 0;
    virtual WriteReceipt create_category(const std::string& category, bool dry_run) = 0;
    virtual WriteReceipt set_category(const std::vector<TorrentId>& hashes, const std::string& category,
                                      bool dry_run) = 0;
    virtual WriteReceipt pause_torrents(const std::vector<TorrentId>& hashes, bool dry_run) = 0;
    virtual WriteReceipt resume_torrents(const std::vector<TorrentId>& hashes, bool dry_run) = 0;
    virtual WriteReceipt set_location(const std::vector<TorrentId>& hashes, const std::string& location,
                                      bool dry_run) = 0;
    virtual WriteReceipt delete_torrents(const std::vector<TorrentId>& hashes, bool delete_files, bool dry_run) = 0;
};

class RelocateDeleteGuard {
public:
    virtual ~RelocateDeleteGuard() = default;
    virtual std::vector<TorrentId> expand_delete_hashes(const std::vector<TorrentId>& requested) = 0;
};

class OpsPort {
public:
    virtual ~OpsPort() = default;
};

class MaintenancePort {
public:
    virtual ~MaintenancePort() = default;
};

class GroupingPort {
public:
    virtual ~GroupingPort() = default;
};

class RelocatePort {
public:
    virtual ~RelocatePort() = default;
};

struct HrLaneStatusView {
    std::string lane;
    std::string status;
    int pages = 0;
    int rows = 0;
    bool full_depth = false;
    int fail_streak = 0;
    std::string detail;
};

struct HrEntryStatusView {
    int tid = 0;
    int dl_id = 0;
    std::string name;
    std::string lane;
    double ratio = 0.0;
    bool active = true;
    std::string done_iso;
    std::optional<long long> remain_seconds;
    std::string infohash_v1;
    std::string infohash_v2;
};

struct HrHistoryEventView {
    double ts = 0.0;
    std::string kind;
    std::string trigger;
    std::string action;
    std::string reason;
    std::string reason_kind;
    int pages = 0;
    int rows = 0;
    std::string by;
};

struct HrSiteStatusView {
    std::string site;
    bool enabled = false;
    std::string listing;
    int entries = 0;
    int active_count = 0;
    double wave_ts = 0.0;
    double healthy_ts = 0.0;
    bool zero_rows = false;
    bool releases_enabled = false;
    double empty_confirmed_at = 0.0;
    double retry_after_until = 0.0;
    double expires_at = 0.0;
    double fetched_at = 0.0;
    std::string blocking_reason;
    std::string diagnostic;  // 损坏/回退诊断（例如主文件损坏已回退 .bak）；无异常为空
    std::vector<HrLaneStatusView> lanes;
    std::vector<HrEntryStatusView> entry_list;
};

class HrPort {
public:
    virtual ~HrPort() = default;
    // 写站点空核实标记（幂等）；失败/未知站点返回 false。
    virtual bool confirm_empty(const std::string& site) = 0;
    // 置 force 请求（不直接写站点文件，不进行网络抓取）；返回是否被接受。
    virtual bool refresh(const std::vector<std::string>& sites) = 0;
    // 只读查询（零写）。
    virtual std::vector<HrSiteStatusView> site_statuses() const = 0;
    virtual std::optional<HrSiteStatusView> site_status(const std::string& site) const = 0;
    virtual std::vector<HrHistoryEventView> history(const std::string& site, std::size_t limit) const = 0;
    // 最近一次写盘只读退化原因（如取不到站点锁）；无异常为空。
    virtual std::string readonly_reason() const { return {}; }
};

class TrafficSnapshotPort {
public:
    virtual ~TrafficSnapshotPort() = default;
};

class TaskQueuePort {
public:
    virtual ~TaskQueuePort() = default;
};

template <typename T>
class StateSlice {
public:
    virtual ~StateSlice() = default;
    virtual T get() const = 0;
    virtual void set(T value) = 0;
};

}  // namespace auto_qb::contracts