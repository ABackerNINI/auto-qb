#include "auto_qb/torrent_store/torrent_store.hpp"

#include <algorithm>

namespace auto_qb::torrent_store {

TorrentStore::TorrentStore() : snapshot_(std::make_shared<contracts::Snapshot>()) {}

std::shared_ptr<const contracts::Snapshot> TorrentStore::snapshot() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return snapshot_;
}

std::optional<contracts::Torrent> TorrentStore::find(const contracts::TorrentId& id) const {
    std::lock_guard<std::mutex> lock(mutex_);
    const auto it = snapshot_->find(id);
    if (it == snapshot_->end()) return std::nullopt;
    return it->second;
}

void TorrentStore::apply_sync(const contracts::SyncResult& result) {
    std::lock_guard<std::mutex> lock(mutex_);
    auto next = std::make_shared<contracts::Snapshot>(result.full_update ? contracts::Snapshot{} : *snapshot_);
    for (const auto& id : result.removed) next->erase(id);
    for (const auto& [id, torrent] : result.torrents) (*next)[id] = torrent;
    snapshot_ = std::move(next);
}

void TorrentStore::apply_add_tags(const std::vector<contracts::TorrentId>& ids,
                                  const std::vector<std::string>& tags) {
    std::lock_guard<std::mutex> lock(mutex_);
    auto next = std::make_shared<contracts::Snapshot>(*snapshot_);
    for (const auto& id : ids) {
        auto it = next->find(id);
        if (it == next->end()) continue;
        for (const auto& tag : tags) it->second.tags.insert(tag);
    }
    snapshot_ = std::move(next);
}

void TorrentStore::clear() {
    std::lock_guard<std::mutex> lock(mutex_);
    snapshot_ = std::make_shared<contracts::Snapshot>();
}

}  // namespace auto_qb::torrent_store