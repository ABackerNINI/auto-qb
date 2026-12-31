#pragma once

#include <map>
#include <optional>
#include <string>
#include <vector>

#include "auto_qb/platform/yaml.hpp"

namespace auto_qb::hr {

using platform::Json;

constexpr int kHrSiteSchemaVersion = 2;
constexpr std::size_t kHrHistoryCap = 2000;
constexpr double kHrHistoryMaxAgeS = 183.0 * 86400.0;

inline const std::vector<std::string> kFetchLanes = {"A", "B", "C"};
inline const std::vector<std::string> kTerminalLanes = {"B", "C", "D"};

bool lane_is_satisfied(const std::string& lane);
bool lane_is_exempt(const std::string& lane);
bool lane_is_terminal(const std::string& lane);

struct HrEntry {
    int tid = 0;
    std::optional<int> dl_id;
    std::string name;
    std::string lane = "A";
    std::optional<long long> uploaded_bytes;
    std::optional<long long> downloaded_bytes;
    std::optional<double> ratio;
    std::optional<long long> need_seed_seconds;
    std::optional<std::string> done_iso;
    std::optional<long long> remain_seconds;
    std::string infohash_v1;
    std::string infohash_v2;
    double first_seen = 0.0;
    double last_seen = 0.0;
    bool active = true;
    int missing_streak = 0;

    // B -> true, A/C -> false, D/unknown -> nullopt
    std::optional<bool> satisfied_verdict() const;
    bool satisfied_by_site() const { return satisfied_verdict().value_or(false); }
    int download_id() const { return dl_id.value_or(tid); }
    Json to_json() const;
    static HrEntry from_json(const Json& raw);
};

struct HrDownloaded {
    int tid = 0;
    double ts = 0.0;
    std::string name;
    std::string infohash_v1;
    std::string infohash_v2;
    Json to_json() const;
    static HrDownloaded from_json(const Json& raw);
};

struct HrDlFail {
    int tid = 0;
    int count = 0;
    double last_ts = 0.0;
    Json to_json() const;
    static HrDlFail from_json(const Json& raw);
};

struct HrVerified {
    std::string infohash;
    int tid = 0;
    double verified_ts = 0.0;
    std::string source = "not-listed";
    long long anchor_added_on = 0;
    long long anchor_downloaded = 0;
    long long anchor_completion_on = -1;
    double anchor_progress = 0.0;
    // 是否带锚点快照(全零 = 无快照可比, 判定侧不据此作废放行)。
    bool has_anchor_snapshot() const;
    Json to_json() const;
    static HrVerified from_json(const Json& raw);
};

struct HrLaneState {
    std::string lane;
    double wave_ts = 0.0;
    std::string status;
    int pages = 0;
    int rows = 0;
    double cutoff_done = 0.0;
    bool full_depth = false;
    std::string detail;
    int fail_streak = 0;
    std::optional<int> count_claim;
    std::optional<bool> count_match;
    int count_mismatch_streak = 0;

    bool ok() const { return status == "ok"; }
    Json to_json() const;
    static HrLaneState from_json(const Json& raw);
};

struct HrWaveMeta {
    double wave_ts = 0.0;
    double healthy_ts = 0.0;
    bool idle_mode = false;
    std::map<std::string, HrLaneState> lanes;
    bool releases_enabled = false;
    bool zero_rows = false;
    double retention_ratio = -1.0;
    bool retention_ok = true;
    std::map<int, std::string> prev_a_tids;
    std::string notes;
    Json to_json() const;
    static HrWaveMeta from_json(const Json& raw);
};

struct HrRateLedger {
    std::string day_window;
    int day_count = 0;
    double last_fetch_ts = 0.0;
    Json to_json() const;
    static HrRateLedger from_json(const Json& raw);
};

struct HrHistoryEvent {
    double ts = 0.0;
    std::string kind;
    std::string trigger;
    std::string action;
    std::string reason;
    std::string reason_kind;
    int pages = 0;
    int rows = 0;
    int torrents_ok = 0;
    int torrents_fail = 0;
    int verified = 0;
    double elapsed_s = 0.0;
    std::vector<Json> lanes;
    std::vector<std::string> notes;
    std::string by;
    Json to_json() const;
    static HrHistoryEvent from_json(const Json& raw);
};

std::vector<HrHistoryEvent> prune_history(const std::vector<HrHistoryEvent>& events, double now);

struct HrSiteData {
    int schema_version = kHrSiteSchemaVersion;
    long long revision = 0;
    double fetched_at = 0.0;
    double expires_at = 0.0;
    std::string writer_instance;
    double writer_heartbeat = 0.0;
    std::map<int, HrEntry> index;
    std::map<int, HrDownloaded> downloaded;
    std::map<int, HrDlFail> fails;
    std::map<std::string, HrVerified> verified;
    HrWaveMeta wave;
    HrRateLedger rate;
    double empty_confirmed_at = 0.0;
    double retry_after_until = 0.0;
    std::vector<HrHistoryEvent> history;
    Json channel_last_error = Json::object();

    // 显式字段 schema_version（JSON 未带则默认当前版本）
    bool had_schema_version = false;
    int raw_schema_version = kHrSiteSchemaVersion;

    std::string infohash_of(int tid) const;
    Json to_json() const;
    static HrSiteData from_json(const Json& raw);
};

}  // namespace auto_qb::hr