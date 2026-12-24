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
    std::string save_path;
    std::string category;
    std::set<std::string> tags;
    std::string state;
    std::string tracker;
    std::int64_t size = 0;
    double progress = 0.0;
};

struct SyncResult {
    std::int64_t rid = 0;
    bool full_update = false;
    std::map<TorrentId, Torrent> torrents;
    std::vector<TorrentId> removed;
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