#include "auto_qb/torrent_store/torrent_store.hpp"

#include <algorithm>
#include <memory>
#include <utility>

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
    // issue 1038 P1: 增量合并的 qB sync 字段，键名与 qb_client::parse_torrent 的 present_fields 一致。
    if (has(patch, "upspeed")) target.upload_speed = patch.upload_speed;
    if (has(patch, "num_leechs")) target.num_leechs = patch.num_leechs;
    if (has(patch, "num_incomplete")) target.num_incomplete = patch.num_incomplete;
    if (has(patch, "last_activity")) target.last_activity = patch.last_activity;
    if (has(patch, "time_active")) target.time_active = patch.time_active;
    if (has(patch, "seen_complete")) target.seen_complete = patch.seen_complete;
    if (has(patch, "download_path")) target.download_path = patch.download_path;
    if (has(patch, "creation_date")) target.creation_date = patch.creation_date;
    if (has(patch, "f_l_piece_prio")) target.f_l_piece_prio = patch.f_l_piece_prio;
    if (has(patch, "max_ratio")) target.max_ratio = patch.max_ratio;
    if (has(patch, "max_seeding_time")) target.max_seeding_time = patch.max_seeding_time;
    if (has(patch, "max_inactive_seeding_time"))
        target.max_inactive_seeding_time = patch.max_inactive_seeding_time;
    if (has(patch, "inactive_seeding_time_limit"))
        target.inactive_seeding_time_limit = patch.inactive_seeding_time_limit;
    if (has(patch, "share_limit_action"))
        target.share_limit_action = patch.share_limit_action;
    if (has(patch, "share_limits_mode"))
        target.share_limits_mode = patch.share_limits_mode;
    if (has(patch, "reannounce")) target.reannounce = patch.reannounce;
    if (has(patch, "reannounce_in")) target.reannounce_in = patch.reannounce_in;
    if (has(patch, "has_other_announce_error"))
        target.has_other_announce_error = patch.has_other_announce_error;
    if (has(patch, "popularity")) target.popularity = patch.popularity;
    if (has(patch, "downloaded_session")) target.downloaded_session = patch.downloaded_session;
    if (has(patch, "uploaded_session")) target.uploaded_session = patch.uploaded_session;
}

using RowVec = std::vector<contracts::TorrentRef>;

RowVec::iterator row_lower_bound(RowVec& rows, const contracts::TorrentId& id) {
    return std::lower_bound(rows.begin(), rows.end(), id,
                            [](const contracts::TorrentRef& ref, const contracts::TorrentId& key) {
                                return ref->id < key;
                            });
}

// Incremental qB deltas only carry changed keys; merge into a private copy
// so the published record stays immutable.
contracts::Torrent merged_record(const contracts::Torrent& base, const contracts::Torrent& patch) {
    contracts::Torrent record = base.clone();
    merge_torrent(record, patch);
    return record;
}

// Shared records are born const (D23/A5).
contracts::TorrentRef make_record(contracts::Torrent&& record) {
    return std::make_shared<const contracts::Torrent>(std::move(record));
}

}  // namespace

TorrentStore::TorrentStore() : snapshot_(std::make_shared<contracts::Snapshot>()) {}

std::shared_ptr<const contracts::Snapshot> TorrentStore::snapshot() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return snapshot_;
}

contracts::TorrentRef TorrentStore::find(const contracts::TorrentId& id) const {
    std::lock_guard<std::mutex> lock(mutex_);
    return snapshot_->find(id);
}

std::set<std::string> TorrentStore::all_categories() const {
    std::lock_guard<std::mutex> lock(mutex_);
    std::set<std::string> out = categories_;
    for (const auto& torrent : *snapshot_) {
        if (!torrent.category.empty()) out.insert(torrent.category);
    }
    return out;
}

std::set<std::string> TorrentStore::all_tags() const {
    std::lock_guard<std::mutex> lock(mutex_);
    std::set<std::string> out = tags_;
    for (const auto& torrent : *snapshot_) out.insert(torrent.tags.begin(), torrent.tags.end());
    return out;
}

std::map<std::string, std::string> TorrentStore::category_paths() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return category_paths_;
}

void TorrentStore::apply_sync(const contracts::SyncResult& result) {
    std::lock_guard<std::mutex> lock(mutex_);
    RowVec rows;
    if (result.full_update) {
        rows.reserve(result.torrents.size());
    } else {
        // Pointer-array copy; unchanged records keep their shared handle.
        rows = snapshot_->rows();
        rows.reserve(rows.size() + result.torrents.size());
    }
    bool rows_changed = result.full_update;
    for (const auto& id : result.removed) {
        auto it = row_lower_bound(rows, id);
        if (it != rows.end() && (*it)->id == id) {
            rows.erase(it);
            rows_changed = true;
        }
    }
    for (const auto& [id, torrent] : result.torrents) {
        auto it = row_lower_bound(rows, id);
        const bool exists = it != rows.end() && (*it)->id == id;
        // Single clone, constructed in place: default-construct + move-assign
        // would add two more std::set head allocations per record on MSVC.
        contracts::Torrent record = (!exists || result.full_update || torrent.present_fields.empty())
                                        ? torrent.clone()
                                        : merged_record(**it, torrent);
        // A1: the stored record never carries the patch key set, whichever
        // ingest path built it.
        record.present_fields.clear();
        record.id = id;
        contracts::TorrentRef next = make_record(std::move(record));
        if (exists) {
            *it = std::move(next);
        } else {
            rows.insert(it, std::move(next));
        }
        rows_changed = true;
    }

    // Everything that can allocate or throw is built into locals first; the
    // projections and the snapshot are swapped in only after all of it
    // succeeded, so a throw can never leave the store half-updated.
    std::shared_ptr<const contracts::Snapshot> next_snapshot;
    if (rows_changed) next_snapshot = contracts::Snapshot::from_sorted(std::move(rows));

    std::set<std::string> next_categories;
    std::map<std::string, std::string> next_category_paths;
    std::set<std::string> next_tags;
    bool side_changed = result.full_update;
    if (result.full_update) {
        for (const auto& [name, path] : result.categories) {
            if (name.empty()) continue;
            next_categories.insert(name);
            // An explicit empty qB save path is distinct from an unknown path
            // and must remain an empty string in the category projection.
            next_category_paths[name] = path;
        }
        for (const auto& tag : result.tags) {
            if (!tag.empty()) next_tags.insert(tag);
        }
    } else if (!result.categories.empty() || !result.tags.empty()) {
        next_categories = categories_;
        next_category_paths = category_paths_;
        next_tags = tags_;
        for (const auto& [name, path] : result.categories) {
            if (name.empty()) continue;
            next_categories.insert(name);
            next_category_paths[name] = path;
        }
        for (const auto& tag : result.tags) {
            if (!tag.empty()) next_tags.insert(tag);
        }
        side_changed = true;
    }

    // A delta that carries nothing new is a no-op: the published snapshot
    // pointer stays as is, matching the other apply_* writers.
    if (!rows_changed && !side_changed) return;
    if (rows_changed) snapshot_ = std::move(next_snapshot);
    if (side_changed) {
        categories_ = std::move(next_categories);
        category_paths_ = std::move(next_category_paths);
        tags_ = std::move(next_tags);
    }
}

void TorrentStore::apply_add_tags(const std::vector<contracts::TorrentId>& ids,
                                  const std::vector<std::string>& tags) {
    std::lock_guard<std::mutex> lock(mutex_);
    RowVec rows = snapshot_->rows();
    bool changed = false;
    std::set<std::string> added_tags;
    for (const auto& id : ids) {
        auto it = row_lower_bound(rows, id);
        if (it == rows.end() || (*it)->id != id) continue;
        bool touched = false;
        for (const auto& tag : tags) {
            if (tag.empty()) continue;
            added_tags.insert(tag);
            if (!(*it)->tags.contains(tag)) touched = true;
        }
        if (!touched) continue;
        contracts::Torrent copy = (*it)->clone();
        for (const auto& tag : tags) {
            if (!tag.empty()) copy.tags.insert(tag);
        }
        *it = make_record(std::move(copy));
        changed = true;
    }
    // Snapshot and tag projection are prepared locally, then committed
    // together so a failed allocation cannot split them.
    std::shared_ptr<const contracts::Snapshot> next_snapshot;
    if (changed) next_snapshot = contracts::Snapshot::from_sorted(std::move(rows));
    std::set<std::string> next_tags;
    if (!added_tags.empty()) {
        next_tags = tags_;
        next_tags.insert(added_tags.begin(), added_tags.end());
    }
    if (changed) snapshot_ = std::move(next_snapshot);
    if (!added_tags.empty()) tags_ = std::move(next_tags);
}

void TorrentStore::apply_remove_tags(const std::vector<contracts::TorrentId>& ids,
                                     const std::vector<std::string>& tags) {
    std::lock_guard<std::mutex> lock(mutex_);
    RowVec rows = snapshot_->rows();
    bool changed = false;
    for (const auto& id : ids) {
        auto it = row_lower_bound(rows, id);
        if (it == rows.end() || (*it)->id != id) continue;
        bool touched = false;
        for (const auto& tag : tags) {
            if ((*it)->tags.contains(tag)) touched = true;
        }
        if (!touched) continue;
        contracts::Torrent copy = (*it)->clone();
        for (const auto& tag : tags) copy.tags.erase(tag);
        *it = make_record(std::move(copy));
        changed = true;
    }
    if (changed) snapshot_ = contracts::Snapshot::from_sorted(std::move(rows));
}

void TorrentStore::apply_set_category(const std::vector<contracts::TorrentId>& ids, const std::string& category) {
    std::lock_guard<std::mutex> lock(mutex_);
    RowVec rows = snapshot_->rows();
    bool changed = false;
    for (const auto& id : ids) {
        auto it = row_lower_bound(rows, id);
        if (it == rows.end() || (*it)->id != id) continue;
        if ((*it)->category == category) continue;
        contracts::Torrent copy = (*it)->clone();
        copy.category = category;
        *it = make_record(std::move(copy));
        changed = true;
    }
    // Prepare snapshot and category projection locally before committing
    // either one (strong exception safety).
    std::shared_ptr<const contracts::Snapshot> next_snapshot;
    if (changed) next_snapshot = contracts::Snapshot::from_sorted(std::move(rows));
    std::set<std::string> next_categories;
    const bool add_category = !category.empty() && !categories_.contains(category);
    if (add_category) {
        next_categories = categories_;
        next_categories.insert(category);
    }
    if (changed) snapshot_ = std::move(next_snapshot);
    if (add_category) categories_ = std::move(next_categories);
}

void TorrentStore::apply_set_download_limit(const std::vector<contracts::TorrentId>& ids,
                                             std::int64_t bytes_per_second) {
    std::lock_guard<std::mutex> lock(mutex_);
    RowVec rows = snapshot_->rows();
    const std::int64_t limit = bytes_per_second < 0 ? 0 : bytes_per_second;
    bool changed = false;
    for (const auto& id : ids) {
        auto it = row_lower_bound(rows, id);
        if (it == rows.end() || (*it)->id != id) continue;
        if ((*it)->dl_limit == limit) continue;
        contracts::Torrent copy = (*it)->clone();
        copy.dl_limit = limit;
        *it = make_record(std::move(copy));
        changed = true;
    }
    if (changed) snapshot_ = contracts::Snapshot::from_sorted(std::move(rows));
}

void TorrentStore::apply_set_upload_limit(const std::vector<contracts::TorrentId>& ids,
                                          std::int64_t bytes_per_second) {
    std::lock_guard<std::mutex> lock(mutex_);
    RowVec rows = snapshot_->rows();
    const std::int64_t limit = bytes_per_second < 0 ? 0 : bytes_per_second;
    bool changed = false;
    for (const auto& id : ids) {
        auto it = row_lower_bound(rows, id);
        if (it == rows.end() || (*it)->id != id) continue;
        if ((*it)->up_limit == limit) continue;
        contracts::Torrent copy = (*it)->clone();
        copy.up_limit = limit;
        *it = make_record(std::move(copy));
        changed = true;
    }
    if (changed) snapshot_ = contracts::Snapshot::from_sorted(std::move(rows));
}

void TorrentStore::apply_add_category(const std::string& category) {
    if (category.empty()) return;
    std::lock_guard<std::mutex> lock(mutex_);
    categories_.insert(category);
}

void TorrentStore::apply_set_category_path(const std::string& category,
                                           const std::string& path) {
    if (category.empty()) return;
    std::lock_guard<std::mutex> lock(mutex_);
    categories_.insert(category);
    category_paths_[category] = path;
}

void TorrentStore::apply_remove_categories(const std::vector<std::string>& names) {
    if (names.empty()) return;
    std::lock_guard<std::mutex> lock(mutex_);
    std::set<std::string> erased;
    for (const auto& name : names) {
        if (name.empty()) continue;
        erased.insert(name);
    }
    if (erased.empty()) return;
    RowVec rows = snapshot_->rows();
    bool changed = false;
    for (auto& ref : rows) {
        if (!erased.contains(ref->category)) continue;
        contracts::Torrent copy = ref->clone();
        copy.category.clear();
        ref = make_record(std::move(copy));
        changed = true;
    }
    std::shared_ptr<const contracts::Snapshot> next_snapshot;
    if (changed) next_snapshot = contracts::Snapshot::from_sorted(std::move(rows));
    for (const auto& name : erased) {
        categories_.erase(name);
        category_paths_.erase(name);
    }
    if (changed) snapshot_ = std::move(next_snapshot);
}

void TorrentStore::apply_add_tags(const std::vector<std::string>& tags) {
    if (tags.empty()) return;
    std::lock_guard<std::mutex> lock(mutex_);
    for (const auto& tag : tags) {
        if (!tag.empty()) tags_.insert(tag);
    }
}

void TorrentStore::apply_delete_tags(const std::vector<std::string>& tags) {
    if (tags.empty()) return;
    std::lock_guard<std::mutex> lock(mutex_);
    std::set<std::string> erased;
    for (const auto& tag : tags) {
        if (!tag.empty()) erased.insert(tag);
    }
    if (erased.empty()) return;
    RowVec rows = snapshot_->rows();
    bool changed = false;
    for (auto& ref : rows) {
        bool hit = false;
        for (const auto& tag : erased) {
            if (ref->tags.contains(tag)) {
                hit = true;
                break;
            }
        }
        if (!hit) continue;
        contracts::Torrent copy = ref->clone();
        for (const auto& tag : erased) copy.tags.erase(tag);
        ref = make_record(std::move(copy));
        changed = true;
    }
    // Rows and the tag projection are prepared locally, then committed
    // together; a call that hits no record publishes nothing.
    std::shared_ptr<const contracts::Snapshot> next_snapshot;
    if (changed) next_snapshot = contracts::Snapshot::from_sorted(std::move(rows));
    bool tags_changed = false;
    for (const auto& tag : erased) {
        if (tags_.contains(tag)) {
            tags_changed = true;
            break;
        }
    }
    std::set<std::string> next_tags;
    if (tags_changed) {
        next_tags = tags_;
        for (const auto& tag : erased) next_tags.erase(tag);
    }
    if (changed) snapshot_ = std::move(next_snapshot);
    if (tags_changed) tags_ = std::move(next_tags);
}

void TorrentStore::apply_remove(const std::vector<contracts::TorrentId>& ids) {
    std::lock_guard<std::mutex> lock(mutex_);
    RowVec rows = snapshot_->rows();
    bool changed = false;
    for (const auto& id : ids) {
        auto it = row_lower_bound(rows, id);
        if (it != rows.end() && (*it)->id == id) {
            rows.erase(it);
            changed = true;
        }
    }
    if (changed) snapshot_ = contracts::Snapshot::from_sorted(std::move(rows));
}

void TorrentStore::clear() {
    std::lock_guard<std::mutex> lock(mutex_);
    snapshot_ = std::make_shared<contracts::Snapshot>();
    categories_.clear();
    category_paths_.clear();
    tags_.clear();
}

}  // namespace auto_qb::torrent_store
