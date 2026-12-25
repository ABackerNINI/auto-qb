#include "auto_qb/torrent_store/torrent_store.hpp"

#include <algorithm>

namespace auto_qb::torrent_store {

namespace {

bool has(const contracts::Torrent& patch, const char* key) { return patch.present_fields.contains(key); }

void merge_torrent(contracts::Torrent& target, const contracts::Torrent& patch) {
    if (has(patch, "name")) target.name = patch.name;
    if (has(patch, "hash")) target.hash_v1 = patch.hash_v1;
    if (has(patch, "infohash_v1")) target.hash_v1 = patch.hash_v1;
    if (has(patch, "infohash_v2")) target.hash_v2 = patch.hash_v2;
    if (has(patch, "save_path")) target.save_path = patch.save_path;
    if (has(patch, "content_path")) target.content_path = patch.content_path;
    if (has(patch, "root_path")) target.root_path = patch.root_path;
    if (has(patch, "category")) target.category = patch.category;
    if (has(patch, "comment")) target.comment = patch.comment;
    if (has(patch, "created_by")) target.created_by = patch.created_by;
    if (has(patch, "tags")) target.tags = patch.tags;
    if (has(patch, "state")) target.state = patch.state;
    if (has(patch, "tracker")) target.tracker = patch.tracker;
    if (has(patch, "size")) target.size = patch.size;
    if (has(patch, "total_size")) target.total_size = patch.total_size;
    if (has(patch, "total_wasted")) target.total_wasted = patch.total_wasted;
    if (has(patch, "amount_left")) target.amount_left = patch.amount_left;
    if (has(patch, "downloaded")) target.downloaded = patch.downloaded;
    if (has(patch, "uploaded")) target.uploaded = patch.uploaded;
    if (has(patch, "dlspeed")) target.download_speed = patch.download_speed;
    if (has(patch, "dl_limit")) target.dl_limit = patch.dl_limit;
    if (has(patch, "up_limit")) target.up_limit = patch.up_limit;
    if (has(patch, "added_on")) target.added_on = patch.added_on;
    if (has(patch, "completion_on")) target.completion_on = patch.completion_on;
    if (has(patch, "seeding_time")) target.seeding_time = patch.seeding_time;
    if (has(patch, "seeding_time_limit")) target.seeding_time_limit = patch.seeding_time_limit;
    if (has(patch, "eta")) target.eta = patch.eta;
    if (has(patch, "progress")) target.progress = patch.progress;
    if (has(patch, "ratio")) target.ratio = patch.ratio;
    if (has(patch, "ratio_limit")) target.ratio_limit = patch.ratio_limit;
    if (has(patch, "availability")) target.availability = patch.availability;
    if (has(patch, "priority")) target.priority = patch.priority;
    if (has(patch, "num_seeds")) target.num_seeds = patch.num_seeds;
    if (has(patch, "num_complete")) target.num_complete = patch.num_complete;
    if (has(patch, "connections_count")) target.connections_count = patch.connections_count;
    if (has(patch, "connections_limit")) target.connections_limit = patch.connections_limit;
    if (has(patch, "pieces_have")) target.pieces_have = patch.pieces_have;
    if (has(patch, "pieces_num")) target.pieces_num = patch.pieces_num;
    if (has(patch, "piece_size")) target.piece_size = patch.piece_size;
    if (has(patch, "trackers_count")) target.trackers_count = patch.trackers_count;
    if (has(patch, "auto_tmm")) target.auto_tmm = patch.auto_tmm;
    if (has(patch, "seq_dl")) target.seq_dl = patch.seq_dl;
    if (has(patch, "super_seeding")) target.super_seeding = patch.super_seeding;
    if (has(patch, "force_start")) target.force_start = patch.force_start;
    if (has(patch, "private")) target.is_private = patch.is_private;
    if (has(patch, "has_metadata")) target.has_metadata = patch.has_metadata;
    if (has(patch, "has_tracker_error")) target.has_tracker_error = patch.has_tracker_error;
    if (has(patch, "has_tracker_warning")) target.has_tracker_warning = patch.has_tracker_warning;
}

}  // namespace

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

std::set<std::string> TorrentStore::all_categories() const {
    std::lock_guard<std::mutex> lock(mutex_);
    std::set<std::string> out = categories_;
    for (const auto& [id, torrent] : *snapshot_) {
        if (!torrent.category.empty()) out.insert(torrent.category);
    }
    return out;
}

std::set<std::string> TorrentStore::all_tags() const {
    std::lock_guard<std::mutex> lock(mutex_);
    std::set<std::string> out = tags_;
    for (const auto& [id, torrent] : *snapshot_) out.insert(torrent.tags.begin(), torrent.tags.end());
    return out;
}

std::map<std::string, std::string> TorrentStore::category_paths() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return category_paths_;
}

void TorrentStore::apply_sync(const contracts::SyncResult& result) {
    std::lock_guard<std::mutex> lock(mutex_);
    auto next = std::make_shared<contracts::Snapshot>(result.full_update ? contracts::Snapshot{} : *snapshot_);
    for (const auto& id : result.removed) next->erase(id);
    for (const auto& [id, torrent] : result.torrents) {
        auto it = next->find(id);
        if (it == next->end()) {
            (*next)[id] = torrent;
        } else if (result.full_update || torrent.present_fields.empty()) {
            // Complete-object convention (fakes/full snapshots replace the record).
            it->second = torrent;
        } else {
            // Incremental qB deltas only carry changed keys; merge without losing the baseline.
            merge_torrent(it->second, torrent);
        }
    }
    if (result.full_update) {
        categories_.clear();
        category_paths_.clear();
        tags_.clear();
    }
    for (const auto& [name, path] : result.categories) {
        if (name.empty()) continue;
        categories_.insert(name);
        // An explicit empty qB save path is distinct from an unknown path
        // and must remain an empty string in the category projection.
        category_paths_[name] = path;
    }
    for (const auto& tag : result.tags) {
        if (!tag.empty()) tags_.insert(tag);
    }
    snapshot_ = std::move(next);
}

void TorrentStore::apply_add_tags(const std::vector<contracts::TorrentId>& ids,
                                  const std::vector<std::string>& tags) {
    std::lock_guard<std::mutex> lock(mutex_);
    auto next = std::make_shared<contracts::Snapshot>(*snapshot_);
    for (const auto& id : ids) {
        auto it = next->find(id);
        if (it == next->end()) continue;
        for (const auto& tag : tags) {
            if (tag.empty()) continue;
            it->second.tags.insert(tag);
            tags_.insert(tag);
        }
    }
    snapshot_ = std::move(next);
}

void TorrentStore::apply_remove_tags(const std::vector<contracts::TorrentId>& ids,
                                     const std::vector<std::string>& tags) {
    std::lock_guard<std::mutex> lock(mutex_);
    auto next = std::make_shared<contracts::Snapshot>(*snapshot_);
    for (const auto& id : ids) {
        auto it = next->find(id);
        if (it == next->end()) continue;
        for (const auto& tag : tags) it->second.tags.erase(tag);
    }
    snapshot_ = std::move(next);
}

void TorrentStore::apply_set_category(const std::vector<contracts::TorrentId>& ids, const std::string& category) {
    std::lock_guard<std::mutex> lock(mutex_);
    auto next = std::make_shared<contracts::Snapshot>(*snapshot_);
    for (const auto& id : ids) {
        auto it = next->find(id);
        if (it != next->end()) it->second.category = category;
    }
    if (!category.empty()) categories_.insert(category);
    snapshot_ = std::move(next);
}

void TorrentStore::apply_set_download_limit(const std::vector<contracts::TorrentId>& ids,
                                             std::int64_t bytes_per_second) {
    std::lock_guard<std::mutex> lock(mutex_);
    auto next = std::make_shared<contracts::Snapshot>(*snapshot_);
    const std::int64_t limit = bytes_per_second < 0 ? 0 : bytes_per_second;
    for (const auto& id : ids) {
        auto it = next->find(id);
        if (it != next->end()) it->second.dl_limit = limit;
    }
    snapshot_ = std::move(next);
}

void TorrentStore::apply_add_category(const std::string& category) {
    if (category.empty()) return;
    std::lock_guard<std::mutex> lock(mutex_);
    categories_.insert(category);
}

void TorrentStore::apply_delete_tags(const std::vector<std::string>& tags) {
    if (tags.empty()) return;
    std::lock_guard<std::mutex> lock(mutex_);
    auto next = std::make_shared<contracts::Snapshot>(*snapshot_);
    for (const auto& tag : tags) {
        if (tag.empty()) continue;
        tags_.erase(tag);
        for (auto& [id, torrent] : *next) {
            (void)id;
            torrent.tags.erase(tag);
        }
    }
    snapshot_ = std::move(next);
}

void TorrentStore::apply_remove(const std::vector<contracts::TorrentId>& ids) {
    std::lock_guard<std::mutex> lock(mutex_);
    auto next = std::make_shared<contracts::Snapshot>(*snapshot_);
    for (const auto& id : ids) next->erase(id);
    snapshot_ = std::move(next);
}

void TorrentStore::clear() {
    std::lock_guard<std::mutex> lock(mutex_);
    snapshot_ = std::make_shared<contracts::Snapshot>();
    categories_.clear();
    category_paths_.clear();
    tags_.clear();
}

}  // namespace auto_qb::torrent_store