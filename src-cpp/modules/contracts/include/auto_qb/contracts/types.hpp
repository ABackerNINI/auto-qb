#pragma once

#include <algorithm>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <iterator>
#include <map>
#include <memory>
#include <set>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace auto_qb::contracts {

using TorrentId = std::string;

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
    // issue 1038 P1: qB sync 增量字段（数据底座；视图行对齐在 P2）。默认值沿用既有
    // 字段口径：计数/速度类 0，未知时间/限额类 -1，字符串空，布尔 false。
    std::int64_t upload_speed = 0;  // qB "upspeed"
    int num_leechs = 0;
    int num_incomplete = 0;
    std::int64_t last_activity = -1;  // -1 = 从未传输哨兵（对齐 Python TorrentRecord）
    std::int64_t time_active = 0;
    std::int64_t seen_complete = -1;
    std::string download_path;
    std::int64_t creation_date = 0;  // 0 = 未记录创建时间哨兵（对齐 Python TorrentRecord）
    bool f_l_piece_prio = false;
    double max_ratio = -1.0;
    std::int64_t max_seeding_time = -1;
    std::int64_t max_inactive_seeding_time = -1;
    std::int64_t reannounce = 0;
    std::int64_t reannounce_in = 0;
    bool has_other_announce_error = false;
    double popularity = 0.0;
    std::int64_t downloaded_session = 0;
    std::int64_t uploaded_session = 0;
    // 分享限制回传源字段(对齐 Python TorrentRecord; -2 = 使用全局默认, -1 = 不限;
    // share_limits_mode 空串 = Optional None, 重加时省略不发该键)。置于尾部, 不扰动既有结构顺序。
    std::int64_t inactive_seeding_time_limit = -2;
    std::string share_limit_action = "Default";
    std::string share_limits_mode;
    // qB sync incremental payloads are partial objects. Non-empty means only these
    // JSON field keys were present and should be merged into an existing record.
    // Empty preserves the historical "complete record" convention used by fakes.
    std::set<std::string> present_fields;

    Torrent() = default;
    Torrent(Torrent&&) noexcept = default;
    Torrent& operator=(Torrent&&) noexcept = default;
    Torrent& operator=(const Torrent&) = delete;

    // D23: records are shared as immutable TorrentRef; copies happen only
    // through clone() for a mutable working copy. The compiler-generated
    // copy constructor keeps every field in sync when Torrent grows.
    [[nodiscard]] Torrent clone() const { return Torrent(*this); }

private:
    // D23: private so implicit copies stay rejected at compile time
    // (is_copy_constructible_v<Torrent> is false); clone() is the only entry.
    Torrent(const Torrent&) = default;
};

using TorrentRef = std::shared_ptr<const Torrent>;

// Published snapshot (A2/D7): immutable, id-sorted array of shared record
// handles. Publishing copies only the pointer array; records are shared by
// reference count and never mutated in place.
class Snapshot {
public:
    class const_iterator {
    public:
        using iterator_category = std::forward_iterator_tag;
        using value_type = Torrent;
        using difference_type = std::ptrdiff_t;
        using pointer = const Torrent*;
        using reference = const Torrent&;

        const_iterator() = default;

        // D23: iteration yields const Torrent&; ref() keeps the shared handle.
        [[nodiscard]] reference operator*() const noexcept { return **it_; }
        [[nodiscard]] pointer operator->() const noexcept { return it_->get(); }
        [[nodiscard]] const TorrentRef& ref() const noexcept { return *it_; }
        const_iterator& operator++() noexcept {
            ++it_;
            return *this;
        }
        const_iterator operator++(int) noexcept {
            const_iterator previous = *this;
            ++it_;
            return previous;
        }
        [[nodiscard]] bool operator==(const const_iterator& other) const noexcept { return it_ == other.it_; }
        [[nodiscard]] bool operator!=(const const_iterator& other) const noexcept { return it_ != other.it_; }

    private:
        friend class Snapshot;
        explicit const_iterator(std::vector<TorrentRef>::const_iterator it) noexcept : it_(it) {}
        std::vector<TorrentRef>::const_iterator it_;
    };

    Snapshot() = default;
    // Published snapshots are immutable values: no copies, no assignment.
    Snapshot(const Snapshot&) = delete;
    Snapshot& operator=(const Snapshot&) = delete;

    // Sorts rows by record id and rejects null handles and duplicate ids
    // (std::invalid_argument). Store code that already keeps its row vector
    // sorted uses from_sorted to skip the sort.
    explicit Snapshot(std::vector<TorrentRef> rows);
    // Precondition, checked unconditionally (Release included): every row
    // handle is non-null and ids are strictly ascending; violations throw
    // std::invalid_argument instead of corrupting binary-search invariants.
    static std::shared_ptr<const Snapshot> from_sorted(std::vector<TorrentRef> sorted_rows);

    [[nodiscard]] std::size_t size() const noexcept { return rows_.size(); }
    [[nodiscard]] bool empty() const noexcept { return rows_.empty(); }
    // A3: find returns the shared read-only handle (nullptr when absent).
    // Both lookups rely on the constructor-enforced invariant that every
    // stored row handle is non-null.
    [[nodiscard]] TorrentRef find(const TorrentId& id) const noexcept;
    [[nodiscard]] bool contains(const TorrentId& id) const noexcept { return find(id) != nullptr; }
    // Returns the shared handle (never a bare reference into the snapshot),
    // mirroring find(); missing ids throw std::out_of_range.
    [[nodiscard]] TorrentRef at(const TorrentId& id) const;

    [[nodiscard]] const std::vector<TorrentRef>& rows() const noexcept { return rows_; }
    [[nodiscard]] const_iterator begin() const noexcept { return const_iterator(rows_.begin()); }
    [[nodiscard]] const_iterator end() const noexcept { return const_iterator(rows_.end()); }

private:
    static void require_non_null(const std::vector<TorrentRef>& rows);
    std::vector<TorrentRef> rows_;
};

inline void Snapshot::require_non_null(const std::vector<TorrentRef>& rows) {
    for (const auto& ref : rows) {
        if (!ref) throw std::invalid_argument("snapshot has a null torrent row");
    }
}

inline Snapshot::Snapshot(std::vector<TorrentRef> rows) : rows_(std::move(rows)) {
    require_non_null(rows_);
    std::sort(rows_.begin(), rows_.end(),
              [](const TorrentRef& lhs, const TorrentRef& rhs) { return lhs->id < rhs->id; });
    for (std::size_t i = 1; i < rows_.size(); ++i) {
        if (rows_[i - 1]->id == rows_[i]->id) {
            throw std::invalid_argument("snapshot has duplicate torrent id: " + rows_[i]->id);
        }
    }
}

inline std::shared_ptr<const Snapshot> Snapshot::from_sorted(std::vector<TorrentRef> sorted_rows) {
    require_non_null(sorted_rows);
    for (std::size_t i = 1; i < sorted_rows.size(); ++i) {
        const TorrentId& previous = sorted_rows[i - 1]->id;
        const TorrentId& current = sorted_rows[i]->id;
        if (previous == current) {
            throw std::invalid_argument("snapshot has duplicate torrent id: " + current);
        }
        if (!(previous < current)) {
            throw std::invalid_argument("snapshot rows are not sorted by id: " + previous + " before " + current);
        }
    }
    auto snapshot = std::make_shared<Snapshot>();
    snapshot->rows_ = std::move(sorted_rows);
    return snapshot;
}

inline TorrentRef Snapshot::find(const TorrentId& id) const noexcept {
    const auto it = std::lower_bound(rows_.begin(), rows_.end(), id,
                                     [](const TorrentRef& ref, const TorrentId& key) { return ref->id < key; });
    if (it == rows_.end() || (*it)->id != id) return nullptr;
    return *it;
}

inline TorrentRef Snapshot::at(const TorrentId& id) const {
    TorrentRef ref = find(id);
    if (!ref) throw std::out_of_range("snapshot has no torrent " + id);
    return ref;
}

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
    // Raw qB server_state JSON object (empty when absent from this sync payload).
    // Incremental syncs only carry changed keys; consumers merge by key.
    std::string server_state_json;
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