#pragma once

#include <chrono>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

#include "auto_qb/contracts/types.hpp"
#include "auto_qb/contracts/web_ports.hpp"

namespace auto_qb::contracts {

class HttpStatusError final : public std::runtime_error {
public:
    HttpStatusError(int status, const std::string& message)
        : std::runtime_error(message), status_(status) {}

    [[nodiscard]] int http_status() const noexcept { return status_; }

private:
    int status_;
};

class TorrentReadModel {
public:
    virtual ~TorrentReadModel() = default;
    [[nodiscard]] virtual std::shared_ptr<const Snapshot> snapshot() const = 0;
    // A3: read lookups hand out the shared read-only record (nullptr = absent).
    [[nodiscard]] virtual TorrentRef find(const TorrentId& id) const = 0;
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
    // Successful per-torrent limit writes update the expected snapshot immediately.
    virtual void apply_set_download_limit(const std::vector<TorrentId>& ids,
                                          std::int64_t bytes_per_second) {
        (void)ids;
        (void)bytes_per_second;
    }
    virtual void apply_set_upload_limit(const std::vector<TorrentId>& ids,
                                        std::int64_t bytes_per_second) {
        (void)ids;
        (void)bytes_per_second;
    }
};

class QbReadPort {
public:
    virtual ~QbReadPort() = default;
    virtual SyncResult sync_maindata(std::int64_t rid, bool full_update) = 0;
    virtual std::string webapi_version() = 0;
    virtual std::vector<TorrentFile> torrents_files(const TorrentId& id) = 0;
    virtual std::vector<TrackerEntry> torrents_trackers(const TorrentId& id) = 0;
    virtual std::vector<Torrent> torrents_info() = 0;
    // On-demand qB definition lists (B4). qB endpoint returns name -> save_path;
    // failures throw, mirrors the Python store lazy cache seam. Default empty so
    // stubs / DOM-only read models stay zero-change.
    virtual std::map<std::string, std::string> categories() { return {}; }
    virtual std::vector<std::string> tags() { return {}; }
    // Read-only .torrent export. Transport/auth failures are reported by
    // throwing; transfer classifies them as export_failed.
    virtual std::vector<std::uint8_t> export_torrent(const TorrentId& id) {
        (void)id;
        throw std::runtime_error("qb export_torrent is not implemented");
    }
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

struct GlobalSpeedLimits {
    // qB transfer endpoint values are bytes/s; -1/negative is normalized to 0.
    std::optional<std::int64_t> upload_bytes_per_second;
    std::optional<std::int64_t> download_bytes_per_second;
};

// Narrow read port used by the global curve policy. The full torrent read port
// is intentionally not required by speed_policy.
class SpeedLimitReadPort {
public:
    virtual ~SpeedLimitReadPort() = default;
    virtual std::optional<GlobalSpeedLimits> global_speed_limits() = 0;
};

struct GlobalSpeedWriteRequest {
    // KiB/s; nullopt means "do not manage this direction"; 0 means unlimited.
    std::optional<int> upload_kib_per_second;
    std::optional<int> download_kib_per_second;
};

enum class RuleActionStatus { Ok, Skipped, Failed, Pending, Unsupported };

struct RuleActionOutcome {
    RuleActionStatus status = RuleActionStatus::Unsupported;
    std::string message;
    bool ok() const { return status == RuleActionStatus::Ok; }
    bool supported() const { return status != RuleActionStatus::Unsupported; }
};

struct RuleActionRequest {
    std::string action;
    TorrentId hash;
    std::map<std::string, std::string> params;
    std::vector<std::string> list;
    std::string scalar;
    bool dry_run = false;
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
    // 规则动作扩展：默认不支持（保持既有实现零改动）；具体写入实现可按需覆盖。
    virtual WriteReceipt reannounce_torrents(const std::vector<TorrentId>& hashes, bool dry_run) {
        (void)hashes;
        (void)dry_run;
        return WriteReceipt{"unsupported", "reannounce", "port method not implemented"};
    }
    virtual WriteReceipt set_upload_limit(const std::vector<TorrentId>& hashes, int bytes_per_second, bool dry_run) {
        (void)hashes;
        (void)bytes_per_second;
        (void)dry_run;
        return WriteReceipt{"unsupported", "set_upload_limit", "port method not implemented"};
    }
    virtual WriteReceipt set_download_limit(const std::vector<TorrentId>& hashes, int bytes_per_second, bool dry_run) {
        (void)hashes;
        (void)bytes_per_second;
        (void)dry_run;
        return WriteReceipt{"unsupported", "set_download_limit", "port method not implemented"};
    }
    // Global qB transfer limits. Only explicitly present directions are written.
    virtual WriteReceipt set_global_speed_limits(const GlobalSpeedWriteRequest& request, bool dry_run) {
        (void)request;
        (void)dry_run;
        return WriteReceipt{"unsupported", "set_global_speed_limits", "port method not implemented"};
    }
};

class RelocateDeleteGuard {
public:
    virtual ~RelocateDeleteGuard() = default;
    virtual std::vector<TorrentId> expand_delete_hashes(const std::vector<TorrentId>& requested,
                                                       bool delete_files) = 0;
};

class OpsPort {
public:
    virtual ~OpsPort() = default;
    // 规则 checking 等动作分派入口；默认不支持，具体实现只需覆盖所需动作。
    virtual RuleActionOutcome run_action(const RuleActionRequest& request) {
        (void)request;
        return RuleActionOutcome{};
    }
};

class MaintenancePort {
public:
    virtual ~MaintenancePort() = default;
    // 规则标签/分类等维护动作分派入口。
    virtual RuleActionOutcome run_action(const RuleActionRequest& request) {
        (void)request;
        return RuleActionOutcome{};
    }
};

class GroupingPort {
public:
    virtual ~GroupingPort() = default;
    virtual RuleActionOutcome run_action(const RuleActionRequest& request) {
        (void)request;
        return RuleActionOutcome{};
    }
};

class RelocatePort {
public:
    virtual ~RelocatePort() = default;
    // 规则 move_to 动作分派入口；返回 Unsupported 时规则引擎回退到 WriteActionsPort。
    virtual RuleActionOutcome run_action(const RuleActionRequest& request) {
        (void)request;
        return RuleActionOutcome{};
    }
};

class TransferPort {
public:
    virtual ~TransferPort() = default;
    virtual RuleActionOutcome run_action(const RuleActionRequest& request) {
        (void)request;
        return RuleActionOutcome{};
    }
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

struct TrafficHistoryRowView {
    std::string date;
    std::int64_t up = 0;
    std::int64_t down = 0;
};

struct TrafficLimitSegmentView {
    double ts = 0.0;
    std::optional<std::int64_t> up;
    std::optional<std::int64_t> down;
};

struct SpeedLimitReasonView {
    std::string direction;  // upload/download/global
    std::string code;
    std::string message;
};

struct SpeedCurveLimitView {
    double ts = 0.0;
    std::string date;
    // ok/dry_run/disabled/stopped/stale/source_disabled/error
    std::string state = "disabled";
    std::optional<int> upload_kib;
    std::optional<int> download_kib;
    std::optional<int> actual_upload_kib;
    std::optional<int> actual_download_kib;
    bool wrote = false;
    bool dry_run = false;
    bool state_saved = false;
    std::string error;
    std::vector<SpeedLimitReasonView> reasons;
};

struct TrafficSnapshotView {
    double ts = 0.0;
    std::string date;
    // Derived state: off > stale > disabled > dry_run > ok (mirrors Python derive_state).
    std::string state = "off";
    std::string source_state = "off";  // ok/stale/off
    std::string limit_state = "disabled";  // ok/dry_run/disabled/stale
    std::int64_t day_up = 0;
    std::int64_t day_down = 0;
    std::int64_t month_up = 0;
    std::int64_t month_down = 0;
    std::size_t sample_count = 0;
    std::size_t persisted_sample_count = 0;
    std::string diagnostic;
    // 来源段不可用原因(stale): code 对齐 reader fail.code / source_missing; text 对齐 fail.text。
    // ok/off 分支留空; 投影 source.reasons 据此取码与文案。
    std::string reason_code;
    std::string reason_text;
    std::vector<TrafficHistoryRowView> history;
    std::vector<TrafficLimitSegmentView> limits;
    SpeedCurveLimitView speed_curve;
    // caliber 束(完整含 series; 轮询投影摘 series)。nullopt = 尚未发布(投影省略);
    // 显式 null = stale/off 清空。ok 分支由来源刷新生产者产出。
    std::optional<WebJson> caliber;
    // gtm_anomaly 段: 发布过才在; 对象或 null(可达但无异常)。不参与 derive_state。
    std::optional<WebJson> anomaly;
};

class TrafficSnapshotPort {
public:
    virtual ~TrafficSnapshotPort() = default;
    // Source publisher owns ts/date/source/periods/history; zero filesystem reads.
    virtual void publish_source(const TrafficSnapshotView& view) { (void)view; }
    // Read-only immutable snapshot; nullopt when nothing has been published yet.
    virtual std::optional<TrafficSnapshotView> snapshot() const { return std::nullopt; }
    // Segment-scoped qB historical limit publisher: writes only the limit section.
    virtual void publish_limit(const std::vector<TrafficLimitSegmentView>& limits, const std::string& state) {
        (void)limits;
        (void)state;
    }
    // Segment-scoped anomaly publisher: writes only the gtm_anomaly section.
    // nullopt = 未发布(保留旧段/省略); 显式 null = 清空段(可达无异常 / off)。
    virtual void publish_anomaly(std::optional<WebJson> anomaly) { (void)anomaly; }
    // Current global speed-curve conclusion. Speed policy owns this nested
    // segment; traffic_monitor must not derive or overwrite its targets.
    virtual void publish_speed_curve(const SpeedCurveLimitView& view) {
        (void)view;
    }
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
    // C4: commit_state passes the state by reference; slices copy only if
    // they keep it.
    virtual void set(const T& value) = 0;
};

}  // namespace auto_qb::contracts