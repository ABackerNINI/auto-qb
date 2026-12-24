#pragma once

#include <cstdint>
#include <map>
#include <set>
#include <string>
#include <vector>

namespace auto_qb::contracts {

using TorrentId = std::string;
using Snapshot = std::map<TorrentId, struct Torrent>;

struct Torrent {
    TorrentId id;
    std::string name;
    std::string hash_v1;
    std::string hash_v2;
    std::string save_path;
    std::string content_path;
    std::string root_path;
    std::string category;
    std::string comment;
    std::string created_by;
    std::set<std::string> tags;
    std::string state;
    std::string tracker;
    std::int64_t size = 0;
    std::int64_t total_size = 0;
    std::int64_t total_wasted = 0;
    std::int64_t amount_left = 0;
    std::int64_t downloaded = 0;
    std::int64_t uploaded = 0;
    std::int64_t download_speed = 0;
    std::int64_t dl_limit = 0;
    std::int64_t up_limit = 0;
    std::int64_t added_on = 0;
    std::int64_t completion_on = 0;
    std::int64_t seeding_time = 0;
    std::int64_t eta = 0;
    double progress = 0.0;
    double ratio = 0.0;
    double ratio_limit = -1.0;
    std::int64_t seeding_time_limit = -1;
    double availability = 0.0;
    int priority = 0;
    int num_seeds = 0;
    int num_complete = 0;
    int connections_count = 0;
    int connections_limit = 0;
    int pieces_have = 0;
    int pieces_num = 0;
    int piece_size = 0;
    int trackers_count = 0;
    bool auto_tmm = false;
    bool seq_dl = false;
    bool super_seeding = false;
    bool force_start = false;
    bool is_private = false;
    bool has_metadata = false;
    bool has_tracker_error = false;
    bool has_tracker_warning = false;
    // qB sync incremental payloads are partial objects. Non-empty means only these
    // JSON field keys were present and should be merged into an existing record.
    // Empty preserves the historical "complete record" convention used by fakes.
    std::set<std::string> present_fields;
};

struct TorrentFile {
    int index = 0;
    std::string name;
    std::int64_t size = 0;
    double progress = 0.0;
    int priority = 0;
    bool is_seed = false;
};

struct TrackerEndpoint {
    std::string name;
    int status = 0;
    int bt_version = 0;
    int num_downloaded = -1;
    int num_leeches = -1;
    std::string msg;
    bool updating = false;
};

struct TrackerEntry {
    std::string url;
    std::string msg;
    int tier = 0;
    int status = 0;
    int num_downloaded = -1;
    int num_leeches = -1;
    bool updating = false;
    bool has_updating = false;
    std::vector<TrackerEndpoint> endpoints;
};

struct SyncResult {
    std::int64_t rid = 0;
    bool full_update = false;
    std::map<TorrentId, Torrent> torrents;
    std::vector<TorrentId> removed;
    // Incremental qB delta metadata (not part of torrent records).
    std::map<std::string, std::vector<TorrentId>> tracker_map;
    std::map<std::string, std::string> categories;
    std::vector<std::string> tags;
};

struct WriteReceipt {
    std::string status = "error";
    std::string action;
    std::string detail;

    [[nodiscard]] bool ok() const { return status == "ok"; }
};

struct Error {
    std::string code;
    std::string message;
    bool retryable = false;
};

}  // namespace auto_qb::contracts