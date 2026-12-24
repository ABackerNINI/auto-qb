#pragma once

#include <chrono>
#include <functional>
#include <memory>
#include <optional>
#include <string>
#include <vector>

#include "auto_qb/contracts/types.hpp"

namespace auto_qb::contracts {

class TorrentReadModel {
public:
    virtual ~TorrentReadModel() = default;
    [[nodiscard]] virtual std::shared_ptr<const Snapshot> snapshot() const = 0;
    [[nodiscard]] virtual std::optional<Torrent> find(const TorrentId& id) const = 0;
};

class TorrentMutations {
public:
    virtual ~TorrentMutations() = default;
    [[nodiscard]] virtual std::shared_ptr<const Snapshot> snapshot() const = 0;
    virtual void apply_sync(const SyncResult& result) = 0;
    virtual void apply_add_tags(const std::vector<TorrentId>& ids, const std::vector<std::string>& tags) = 0;
    virtual void apply_set_category(const std::vector<TorrentId>& ids, const std::string& category) = 0;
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

class HrPort {
public:
    virtual ~HrPort() = default;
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