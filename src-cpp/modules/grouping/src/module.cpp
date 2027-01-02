#include "auto_qb/grouping/module.hpp"

#include <algorithm>
#include <array>
#include <cctype>
#include <cstring>
#include <filesystem>
#include <limits>
#include <set>
#include <sstream>
#include <stdexcept>
#include <utility>

namespace auto_qb::grouping {

namespace {

constexpr std::int64_t kUnknownFileSize = -1;  // explicit file size unavailable from qB; skip size compare

constexpr std::array<std::uint64_t, 8> kB2bIv = {
    0x6a09e667f3bcc908ULL, 0xbb67ae8584caa73bULL, 0x3c6ef372fe94f82bULL, 0xa54ff53a5f1d36f1ULL,
    0x510e527fade682d1ULL, 0x9b05688c2b3e6c1fULL, 0x1f83d9abfb41bd6bULL, 0x5be0cd19137e2179ULL,
};

constexpr int kB2bSigma[12][16] = {
    {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15},
    {14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3},
    {11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4},
    {7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8},
    {9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13},
    {2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9},
    {12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11},
    {13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10},
    {6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5},
    {10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0},
    {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15},
    {14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3},
};

inline std::uint64_t rotr64(std::uint64_t x, int n) { return (x >> n) | (x << (64 - n)); }

void b2b_g(std::array<std::uint64_t, 16>& v, int a, int b, int c, int d, std::uint64_t x, std::uint64_t y) {
    v[a] = v[a] + v[b] + x;
    v[d] = rotr64(v[d] ^ v[a], 32);
    v[c] = v[c] + v[d];
    v[b] = rotr64(v[b] ^ v[c], 24);
    v[a] = v[a] + v[b] + y;
    v[d] = rotr64(v[d] ^ v[a], 16);
    v[c] = v[c] + v[d];
    v[b] = rotr64(v[b] ^ v[c], 63);
}

void b2b_compress(std::array<std::uint64_t, 8>& h, const std::uint8_t* block, std::uint64_t t_low,
                  std::uint64_t t_high, bool last) {
    std::uint64_t m[16];
    for (int i = 0; i < 16; ++i) {
        std::uint64_t word = 0;
        for (int j = 0; j < 8; ++j)
            word |= static_cast<std::uint64_t>(block[i * 8 + j]) << (8 * j);
        m[i] = word;
    }
    std::array<std::uint64_t, 16> v{};
    for (int i = 0; i < 8; ++i) v[i] = h[i];
    for (int i = 0; i < 8; ++i) v[8 + i] = kB2bIv[i];
    v[12] ^= t_low;
    v[13] ^= t_high;
    if (last) v[14] = ~v[14];
    for (int r = 0; r < 12; ++r) {
        const auto& s = kB2bSigma[r];
        b2b_g(v, 0, 4, 8, 12, m[s[0]], m[s[1]]);
        b2b_g(v, 1, 5, 9, 13, m[s[2]], m[s[3]]);
        b2b_g(v, 2, 6, 10, 14, m[s[4]], m[s[5]]);
        b2b_g(v, 3, 7, 11, 15, m[s[6]], m[s[7]]);
        b2b_g(v, 0, 5, 10, 15, m[s[8]], m[s[9]]);
        b2b_g(v, 1, 6, 11, 12, m[s[10]], m[s[11]]);
        b2b_g(v, 2, 7, 8, 13, m[s[12]], m[s[13]]);
        b2b_g(v, 3, 4, 9, 14, m[s[14]], m[s[15]]);
    }
    for (int i = 0; i < 8; ++i) h[i] ^= v[i] ^ v[i + 8];
}

std::string blake2b_128_hex(const std::string& input) {
    std::array<std::uint64_t, 8> h{};
    for (int i = 0; i < 8; ++i) h[i] = kB2bIv[i];
    h[0] ^= 0x01010010ULL;  // fanout=1, depth=1, keylen=0, outlen=16
    std::uint64_t t = 0;
    std::size_t offset = 0;
    std::uint8_t block[128];
    while (input.size() - offset > 128) {
        std::memcpy(block, input.data() + offset, 128);
        t += 128;
        b2b_compress(h, block, t, 0, false);
        offset += 128;
    }
    const std::size_t remain = input.size() - offset;
    std::memset(block, 0, sizeof(block));
    if (remain > 0) std::memcpy(block, input.data() + offset, remain);
    t += remain;
    b2b_compress(h, block, t, 0, true);
    static constexpr char kHex[] = "0123456789abcdef";
    std::string out;
    out.reserve(32);
    for (int i = 0; i < 2; ++i) {
        std::uint64_t word = h[static_cast<std::size_t>(i)];
        for (int j = 0; j < 8; ++j) {
            const unsigned byte = static_cast<unsigned>((word >> (8 * j)) & 0xffULL);
            out.push_back(kHex[byte >> 4]);
            out.push_back(kHex[byte & 0x0f]);
        }
    }
    return out;
}

std::string json_quote_utf8(const std::string& value) {
    static constexpr char kHex[] = "0123456789abcdef";
    std::string out;
    out.reserve(value.size() + 2);
    out.push_back('"');
    for (unsigned char c : value) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20) {
                    out += "\\u00";
                    out.push_back(kHex[c >> 4]);
                    out.push_back(kHex[c & 0x0f]);
                } else {
                    out.push_back(static_cast<char>(c));
                }
        }
    }
    out.push_back('"');
    return out;
}

std::string canonical_group_key_json(const GroupKey& key) {
    std::string out = "[" + json_quote_utf8(key.save_path) + ", [";
    for (std::size_t i = 0; i < key.files.size(); ++i) {
        if (i) out += ", ";
        out += json_quote_utf8(key.files[i]);
    }
    out += "]]";
    return out;
}

bool ends_with(const std::string& s, const std::string& suffix) {
    return s.size() >= suffix.size() && s.compare(s.size() - suffix.size(), suffix.size(), suffix) == 0;
}

bool is_uploading_state_name(const std::string& state) {
    return state == "uploading" || state == "forcedUP" || state == "stalledUP" || state == "queuedUP";
}

std::string join_path(const std::string& dir, const std::string& relative) {
    std::string rel = relative;
    std::replace(rel.begin(), rel.end(), '\\', '/');
    while (!rel.empty() && rel.front() == '/') rel.erase(rel.begin());
    return GroupingModule::path_normalize(dir + "/" + rel);
}

std::vector<contracts::TorrentId> dedup_hashes(const std::vector<contracts::TorrentId>& input) {
    std::vector<contracts::TorrentId> out;
    std::set<contracts::TorrentId> seen;
    for (const auto& h : input) {
        if (h.empty()) continue;
        if (seen.insert(h).second) out.push_back(h);
    }
    return out;
}

const char* action_name(BulkGroupRequest::Action action) {
    switch (action) {
        case BulkGroupRequest::Action::Pause: return "pause";
        case BulkGroupRequest::Action::Resume: return "resume";
        case BulkGroupRequest::Action::Delete: return "delete";
        case BulkGroupRequest::Action::AddTags: return "add_tags";
        case BulkGroupRequest::Action::RemoveTags: return "remove_tags";
        case BulkGroupRequest::Action::SetCategory: return "set_category";
        case BulkGroupRequest::Action::SetLocation: return "location";
    }
    return "unknown";
}

}  // namespace

namespace {

class NullTorrentReadModel : public contracts::TorrentReadModel {
public:
    std::shared_ptr<const contracts::Snapshot> snapshot() const override { return nullptr; }
    contracts::TorrentRef find(const contracts::TorrentId&) const override { return nullptr; }
};

class NullWriteActions : public contracts::WriteActionsPort {
public:
    contracts::WriteReceipt add_tags(const std::vector<contracts::TorrentId>&, const std::vector<std::string>&,
                                     bool) override {
        return {"ok", "add_tags", "noop"};
    }
    contracts::WriteReceipt remove_tags(const std::vector<contracts::TorrentId>&, const std::vector<std::string>&,
                                        bool) override {
        return {"ok", "remove_tags", "noop"};
    }
    contracts::WriteReceipt delete_tags(const std::vector<std::string>&, bool) override {
        return {"ok", "delete_tags", "noop"};
    }
    contracts::WriteReceipt create_category(const std::string&, bool) override {
        return {"ok", "create_category", "noop"};
    }
    contracts::WriteReceipt set_category(const std::vector<contracts::TorrentId>&, const std::string&, bool) override {
        return {"ok", "set_category", "noop"};
    }
    contracts::WriteReceipt pause_torrents(const std::vector<contracts::TorrentId>&, bool) override {
        return {"ok", "pause", "noop"};
    }
    contracts::WriteReceipt resume_torrents(const std::vector<contracts::TorrentId>&, bool) override {
        return {"ok", "resume", "noop"};
    }
    contracts::WriteReceipt set_location(const std::vector<contracts::TorrentId>&, const std::string&, bool) override {
        return {"ok", "set_location", "noop"};
    }
    contracts::WriteReceipt delete_torrents(const std::vector<contracts::TorrentId>&, bool, bool) override {
        return {"ok", "delete", "noop"};
    }
};

NullTorrentReadModel& null_torrent_store() {
    static NullTorrentReadModel store;
    return store;
}

NullWriteActions& null_write_actions() {
    static NullWriteActions writes;
    return writes;
}

}  // namespace

GroupingModule::GroupingModule()
    : GroupingModule(std::make_shared<contracts::ConfigView>(), null_torrent_store(), null_write_actions()) {}

GroupingModule::GroupingModule(std::shared_ptr<const contracts::ConfigView> config,
                               contracts::TorrentReadModel& torrents, contracts::WriteActionsPort& writes,
                               contracts::QbReadPort* qb, contracts::MaintenancePort* maintenance)
    : config_(std::move(config)), torrents_(torrents), writes_(writes), qb_(qb), maintenance_(maintenance) {
    if (!config_) config_ = std::make_shared<contracts::ConfigView>();
    index_.store(std::make_shared<const Index>());
}

std::shared_ptr<const GroupingModule::Index> GroupingModule::load_index() const {
    return index_.load(std::memory_order_acquire);
}

void GroupingModule::publish_index() {
    auto idx = std::make_shared<Index>();
    idx->groups = groups_;
    idx->member_to_key = member_to_key_;
    idx->explicit_members = explicit_members_;
    index_.store(std::shared_ptr<const Index>(std::move(idx)), std::memory_order_release);
}

const contracts::GroupingConfigView& GroupingModule::config() const {
    if (config_) return config_->grouping;
    static const contracts::GroupingConfigView fallback;
    return fallback;
}

std::string GroupingModule::path_normalize(const std::string& path) {
    if (path.empty()) return path;
    std::string p = path;
    std::replace(p.begin(), p.end(), '\\', '/');
    const bool unc = p.size() >= 2 && p[0] == '/' && p[1] == '/';
    std::string out = unc ? "//" : "";
    for (std::size_t i = unc ? 2 : 0; i < p.size(); ++i) {
        if (p[i] == '/' && !out.empty() && out.back() == '/') continue;
        out.push_back(p[i]);
    }
    return out;
}

std::string GroupingModule::group_short_key(const GroupKey& key) {
    return blake2b_128_hex(canonical_group_key_json(key));
}

GroupKey GroupingModule::group_key_of(const std::string& save_path,
                                      const std::map<std::string, std::int64_t>& file_map) {
    GroupKey key;
    key.save_path = path_normalize(save_path);
    for (const auto& [name, _size] : file_map) key.files.push_back(name);
    std::sort(key.files.begin(), key.files.end());
    return key;
}

std::map<std::string, std::int64_t> GroupingModule::files_to_map(const std::vector<contracts::TorrentFile>& files) {
    std::map<std::string, std::int64_t> out;
    for (const auto& f : files) {
        if (f.name.empty()) continue;
        out[path_normalize(f.name)] = f.size;
    }
    return out;
}

bool GroupingModule::is_complete_state(const contracts::Torrent& t) const {
    const std::string& s = t.state;
    return s == "uploading" || ends_with(s, "UP");
}

bool GroupingModule::is_errored_state(const contracts::Torrent& t) const {
    return t.state == "error" || t.state == "missingFiles";
}

bool GroupingModule::is_checking_state(const contracts::Torrent& t) const {
    return t.state.rfind("checking", 0) == 0;
}

bool GroupingModule::is_downloading_state(const contracts::Torrent& t) const {
    const std::string& s = t.state;
    return s == "downloading" || s == "metaDL" || ends_with(s, "DL");
}

bool GroupingModule::is_stopped_state(const contracts::Torrent& t) const {
    return t.state.rfind("paused", 0) == 0 || t.state.rfind("stopped", 0) == 0;
}

bool GroupingModule::is_active_download(const contracts::Torrent& t) const {
    return is_downloading_state(t) && !is_stopped_state(t) && !is_checking_state(t) && t.amount_left > 0;
}

bool GroupingModule::valid_for_representative(const contracts::Torrent& t) const {
    return (is_complete_state(t) || is_errored_state(t)) && !is_checking_state(t);
}

bool GroupingModule::has_missing_tag(const contracts::Torrent& t) const {
    return t.tags.contains(config().missing_tag);
}

std::vector<contracts::TorrentRef> GroupingModule::members_of(const GroupKey& key) const {
    std::vector<contracts::TorrentRef> out;
    auto it = groups_.find(key);
    if (it == groups_.end()) return out;
    auto snap = torrents_.snapshot();
    if (!snap) return out;
    for (const auto& h : it->second) {
        if (auto found = snap->find(h)) out.push_back(std::move(found));
    }
    return out;
}

std::map<GroupKey, std::vector<contracts::TorrentId>> GroupingModule::groups() const {
    return load_index()->groups;
}

std::vector<contracts::TorrentId> GroupingModule::members_of_key(const GroupKey& key) const {
    const auto idx = load_index();
    auto it = idx->groups.find(key);
    if (it == idx->groups.end()) return {};
    return it->second;
}

bool GroupingModule::size_mismatch(const GroupKey& key) const {
    auto it = groups_.find(key);
    if (it == groups_.end() || it->second.size() <= 1) return false;
    std::map<std::string, std::int64_t> reference;
    bool have_reference = false;
    for (const auto& h : it->second) {
        const auto data_it = member_data_.find(h);
        std::map<std::string, std::int64_t> current;
        if (data_it != member_data_.end()) current = data_it->second.file_map;
        if (!have_reference) {
            reference = std::move(current);
            have_reference = true;
            continue;
        }
        if (current.size() != reference.size()) return true;
        for (const auto& [name, size] : current) {
            auto ref = reference.find(name);
            if (ref == reference.end()) return true;
            if (size < 0 || ref->second < 0) continue;  // unknown size: cannot compare
            if (size != ref->second) return true;
        }
    }
    return false;
}

void GroupingModule::mark_dirty(const GroupKey& key) { dirty_groups_.insert(key); }

std::optional<GroupKey> GroupingModule::key_of_member(const contracts::TorrentId& hash) const {
    const auto idx = load_index();
    auto it = idx->member_to_key.find(hash);
    if (it == idx->member_to_key.end()) return std::nullopt;
    return it->second;
}

bool GroupingModule::fetch_files(const contracts::TorrentId& hash,
                                 std::map<std::string, std::int64_t>& out) {
    if (!qb_) return false;
    try {
        out = files_to_map(qb_->torrents_files(hash));
        return true;
    } catch (...) {
        return false;
    }
}

void GroupingModule::begin_round() {
    missing_scanned_keys_.clear();
    scan_changed_ = false;
    conflicts_scanned_ = false;
}

bool GroupingModule::assign_torrent(const contracts::TorrentId& hash,
                                    const std::map<std::string, std::int64_t>& file_map, bool dry_run) {
    if (file_map.empty()) return false;
    auto torrent = torrents_.find(hash);
    if (!torrent) return false;
    if (explicit_members_.contains(hash)) return true;  // explicit membership wins over automatic grouping
    const GroupKey key = group_key_of(torrent->save_path, file_map);
    auto current = member_to_key_.find(hash);
    if (current != member_to_key_.end() && current->second == key) {
        member_data_[hash] = MemberData{file_map, torrent->save_path};
        return true;
    }
    if (dry_run) return true;

    if (current != member_to_key_.end()) {
        const GroupKey old_key = current->second;
        auto old_it = groups_.find(old_key);
        if (old_it != groups_.end()) {
            auto& vec = old_it->second;
            vec.erase(std::remove(vec.begin(), vec.end(), hash), vec.end());
            mark_dirty(old_key);
            if (vec.empty()) {
                groups_.erase(old_it);
                state_.transitional_missing_skips.erase(group_short_key(old_key));
                commit_state();
            }
        }
    }
    groups_[key].push_back(hash);
    member_to_key_[hash] = key;
    member_data_[hash] = MemberData{file_map, torrent->save_path};
    mark_dirty(key);
    stats_.assignments++;

    if (groups_[key].size() > 1 && size_mismatch(key)) {
        stats_.size_mismatch_pauses++;
        std::vector<contracts::TorrentId> members = groups_[key];
        writes_.pause_torrents(members, false);
    }
    publish_index();
    return true;
}

bool GroupingModule::explicit_group(const contracts::TorrentId& hash, const GroupKey& key,
                                    const std::map<std::string, std::int64_t>& file_map, bool dry_run) {
    if (hash.empty()) return false;
    if (dry_run) return true;
    auto existing = member_to_key_.find(hash);
    if (existing != member_to_key_.end()) {
        const GroupKey old_key = existing->second;
        auto old_it = groups_.find(old_key);
        if (old_it != groups_.end()) {
            auto& vec = old_it->second;
            vec.erase(std::remove(vec.begin(), vec.end(), hash), vec.end());
            mark_dirty(old_key);
            if (vec.empty()) {
                groups_.erase(old_it);
                state_.transitional_missing_skips.erase(group_short_key(old_key));
            }
        }
        member_to_key_.erase(existing);
    }
    explicit_members_.insert(hash);
    if (std::find(groups_[key].begin(), groups_[key].end(), hash) == groups_[key].end())
        groups_[key].push_back(hash);
    member_to_key_[hash] = key;
    member_data_[hash] = MemberData{file_map, key.save_path};
    last_save_path_[hash] = key.save_path;
    mark_dirty(key);
    stats_.explicit_groups++;
    commit_state();
    publish_index();
    return true;
}

bool GroupingModule::explicit_leave(const contracts::TorrentId& hash, bool dry_run) {
    auto it = member_to_key_.find(hash);
    if (it == member_to_key_.end()) return false;
    if (dry_run) return true;
    const GroupKey key = it->second;
    explicit_members_.erase(hash);
    member_to_key_.erase(it);
    member_data_.erase(hash);
    last_save_path_.erase(hash);
    auto group_it = groups_.find(key);
    if (group_it != groups_.end()) {
        auto& vec = group_it->second;
        vec.erase(std::remove(vec.begin(), vec.end(), hash), vec.end());
        mark_dirty(key);
        if (vec.empty()) {
            groups_.erase(group_it);
            state_.transitional_missing_skips.erase(group_short_key(key));
            commit_state();
        }
    }
    stats_.explicit_leaves++;
    publish_index();
    return true;
}

void GroupingModule::set_state_slice(GroupingStatePort& slice) {
    state_slice_ = &slice;
    state_ = slice.load();
}

void GroupingModule::commit_state() {
    if (state_slice_) state_slice_->save(state_);
}

GroupExpansion GroupingModule::expand_group_keys(const std::vector<GroupKey>& keys,
                                                 const std::vector<contracts::TorrentId>& explicit_hashes) const {
    GroupExpansion out;
    const auto idx = load_index();
    auto snap = torrents_.snapshot();
    std::set<contracts::TorrentId> seen;
    auto push_hash = [&](const contracts::TorrentId& h) {
        if (h.empty()) return;
        if (!snap || !snap->contains(h)) {
            if (!h.empty()) out.missing_hashes++;
            return;
        }
        if (seen.insert(h).second) out.hashes.push_back(h);
    };
    for (const auto& key : keys) {
        auto it = idx->groups.find(key);
        if (it == idx->groups.end() || it->second.empty()) {
            out.missing_groups.push_back(key);
            continue;
        }
        for (const auto& h : it->second) push_hash(h);
    }
    // explicit hashes outside known groups: only active snapshot hashes are actionable.
    std::set<contracts::TorrentId> explicit_seen;
    for (const auto& h : explicit_hashes) {
        if (h.empty()) continue;
        if (!explicit_seen.insert(h).second) continue;
        bool covered = false;
        for (const auto& key : keys) {
            auto it = idx->groups.find(key);
            if (it != idx->groups.end() && std::find(it->second.begin(), it->second.end(), h) != it->second.end()) {
                covered = true;
                break;
            }
        }
        if (!covered) push_hash(h);
    }
    if (!snap) out.missing_hashes = explicit_hashes.size();
    return out;
}

std::vector<PartialGroupInfo> GroupingModule::partial_groups_of(
    const std::vector<contracts::TorrentId>& selected) const {
    const std::set<contracts::TorrentId> selected_set(selected.begin(), selected.end());
    std::vector<PartialGroupInfo> out;
    const auto idx = load_index();
    auto snap = torrents_.snapshot();
    for (const auto& [key, members] : idx->groups) {
        std::vector<contracts::TorrentId> active;
        for (const auto& h : members) {
            if (snap && snap->contains(h)) active.push_back(h);
        }
        if (active.size() <= 1) continue;
        std::size_t chosen = 0;
        std::size_t gap = 0;
        for (const auto& h : active) {
            if (selected_set.contains(h)) ++chosen;
            else ++gap;
        }
        if (chosen == 0 || gap == 0) continue;
        PartialGroupInfo info;
        info.key = key;
        info.gap = gap;
        info.name = key.save_path;
        if (snap) {
            if (auto first = snap->find(active.front()); first && !first->name.empty()) info.name = first->name;
        }
        out.push_back(std::move(info));
    }
    std::sort(out.begin(), out.end(), [](const PartialGroupInfo& a, const PartialGroupInfo& b) {
        if (a.gap != b.gap) return a.gap > b.gap;
        return a.name < b.name;
    });
    return out;
}

std::string GroupingModule::partial_group_reject_message(const std::vector<PartialGroupInfo>& partials,
                                                         const std::string& verb) {
    std::ostringstream oss;
    oss << "辅种组";
    const std::size_t shown = std::min<std::size_t>(3, partials.size());
    for (std::size_t i = 0; i < shown; ++i) {
        if (i) oss << "; ";
        oss << "「" << partials[i].name << "」还有 " << partials[i].gap << " 个成员未包含";
    }
    if (partials.size() > 3) oss << " 等 " << partials.size() << " 个组";
    oss << ": " << verb << ", 请改选整组后重试";
    return oss.str();
}

BulkGroupResult GroupingModule::execute_bulk(const BulkGroupRequest& request) {
    BulkGroupResult result;
    GroupExpansion expansion = expand_group_keys(request.group_keys, request.hashes);
    result.expanded_hashes = dedup_hashes(expansion.hashes);
    result.partial_groups = partial_groups_of(result.expanded_hashes);
    const std::string act = action_name(request.action);

    std::string reject_verb;
    if (request.action == BulkGroupRequest::Action::Delete && request.delete_files && !result.partial_groups.empty()) {
        reject_verb = "删除文件会破坏它们共享的文件(不可逆)";
    } else if (request.action == BulkGroupRequest::Action::SetLocation && !request.confirm &&
               !request.relocate_armed && !result.partial_groups.empty()) {
        reject_verb = "移动位置会破坏它们共享的文件路径";
    }
    if (!reject_verb.empty()) {
        result.ok = false;
        result.status = "rejected";
        result.code = "partial_group";
        result.message = partial_group_reject_message(result.partial_groups, reject_verb);
        stats_.bulk_rejected++;
        recent_actions_.push_back(
            BulkGroupRecord{act, result.status, result.code, result.message, request.dry_run, result.expanded_hashes.size()});
        return result;
    }

    if (result.expanded_hashes.empty()) {
        result.ok = true;
        result.status = "ok";
        result.code = "empty";
        result.message = "没有可操作的种子";
        result.receipt.action = act;
        result.receipt.status = "ok";
        result.receipt.detail = result.message;
        recent_actions_.push_back(
            BulkGroupRecord{act, result.status, result.code, result.message, request.dry_run, 0});
        return result;
    }

    const auto& hashes = result.expanded_hashes;
    switch (request.action) {
        case BulkGroupRequest::Action::Pause:
            result.receipt = writes_.pause_torrents(hashes, request.dry_run);
            break;
        case BulkGroupRequest::Action::Resume:
            result.receipt = writes_.resume_torrents(hashes, request.dry_run);
            break;
        case BulkGroupRequest::Action::Delete:
            result.receipt = writes_.delete_torrents(hashes, request.delete_files, request.dry_run);
            break;
        case BulkGroupRequest::Action::AddTags:
            result.receipt = writes_.add_tags(hashes, request.tags, request.dry_run);
            break;
        case BulkGroupRequest::Action::RemoveTags:
            result.receipt = writes_.remove_tags(hashes, request.tags, request.dry_run);
            break;
        case BulkGroupRequest::Action::SetCategory:
            result.receipt = writes_.set_category(hashes, request.category, request.dry_run);
            break;
        case BulkGroupRequest::Action::SetLocation:
            result.receipt = writes_.set_location(hashes, request.location, request.dry_run);
            break;
    }
    result.ok = result.receipt.ok();
    result.status = result.receipt.ok() ? "ok" : "error";
    result.code = result.receipt.status;
    result.message = result.receipt.detail;
    if (result.receipt.action.empty()) result.receipt.action = act;
    if (request.dry_run) stats_.bulk_dry_runs++;
    else if (result.ok) stats_.bulk_actions++;
    recent_actions_.push_back(BulkGroupRecord{act, result.status, result.code, result.message, request.dry_run,
                                              result.expanded_hashes.size()});
    return result;
}

void GroupingModule::set_path_probe(std::function<PathState(const std::string&)> probe) {
    path_probe_ = std::move(probe);
}

MissingScanResult GroupingModule::scan_group_missing(const GroupKey& key, bool dry_run) {
    MissingScanResult result;
    result.dry_run = dry_run;
    auto group_it = groups_.find(key);
    if (group_it == groups_.end() || group_it->second.empty()) return result;
    for (const auto& h : group_it->second) result.members.push_back(h);

    if (!config().enabled || !config().check_missing_files) {
        result.status = MissingScanStatus::Disabled;
        return result;
    }
    auto snap = torrents_.snapshot();
    if (!snap) {
        result.status = MissingScanStatus::NoRepresentative;
        return result;
    }
    const contracts::Torrent* rep = nullptr;
    for (const auto& h : group_it->second) {
        auto it = snap->find(h);
        if (it && valid_for_representative(*it)) {
            rep = it.get();
            break;
        }
    }
    if (!rep) {
        result.status = MissingScanStatus::NoRepresentative;
        return result;
    }
    if (missing_scanned_keys_.contains(key)) {
        result.status = MissingScanStatus::Deduplicated;
        return result;
    }
    missing_scanned_keys_.insert(key);
    stats_.missing_scans++;

    const auto data_it = member_data_.find(rep->id);
    std::map<std::string, std::int64_t> sizes;
    if (data_it != member_data_.end()) sizes = data_it->second.file_map;

    auto probe = [&](const std::string& path) {
        if (path_probe_) return path_probe_(path);
        std::error_code ec;
        const bool exists = std::filesystem::exists(path, ec);
        if (ec) return PathState::Undetermined;
        return exists ? PathState::Present : PathState::Missing;
    };

    bool missing = false;
    bool transitional = false;
    bool size_mismatch_flag = false;
    for (const auto& [fname, fsize] : sizes) {
        const std::string full = join_path(rep->save_path, fname);
        const PathState st = probe(full);
        if (st == PathState::Undetermined) {
            result.status = MissingScanStatus::Undetermined;
            result.detail = "路径不可判定: " + full;
            return result;
        }
        if (st == PathState::Missing) {
            if (probe(full + kQbIncompleteSuffix) == PathState::Present) {
                transitional = true;
                break;
            }
            missing = true;
            result.detail = "文件缺失: " + full;
            break;
        }
        if (fsize < 0) continue;  // unknown expected size: presence check only, skip size compare
        std::error_code ec;
        const auto actual = std::filesystem::file_size(full, ec);
        if (ec) {
            missing = true;
            result.detail = "文件无法读取: " + full;
            break;
        }
        if (static_cast<std::int64_t>(actual) != fsize) {
            missing = true;
            size_mismatch_flag = true;
            result.detail = "文件大小不一致: " + full;
            break;
        }
    }

    const std::string short_key = group_short_key(key);
    if (transitional) {
        result.transitional = true;
        const int stored = state_.transitional_missing_skips.contains(short_key)
                               ? state_.transitional_missing_skips.at(short_key)
                               : 0;
        const int n = stored + 1;
        result.skip_count = n;
        if (n < kTransitionalSkipLimit) {
            if (!dry_run) {
                state_.transitional_missing_skips[short_key] = n;
                commit_state();
            }
            stats_.transitional_deferred++;
            result.status = MissingScanStatus::TransitionalDeferred;
            result.detail = "疑似 qB 搬运过渡态(" + std::string(kQbIncompleteSuffix) + "), 本轮不判缺文件(第" +
                            std::to_string(n) + "次)";
            return result;
        }
        missing = true;  // continuous transitional remnants: fall through to conservative real-missing action
    } else if (!dry_run && state_.transitional_missing_skips.erase(short_key) > 0) {
        commit_state();
    }

    result.missing = missing;
    result.size_mismatch = size_mismatch_flag;
    if (missing) {
        if (!dry_run) {
            writes_.pause_torrents(result.members, false);
            const std::string tag = config().missing_tag;
            bool handled = false;
            if (maintenance_) {
                contracts::RuleActionRequest req;
                req.action = "add_tags";
                req.list = result.members;
                req.params["tag"] = tag;
                const auto outcome = maintenance_->run_action(req);
                if (outcome.supported()) handled = true;
            }
            if (!handled) writes_.add_tags(result.members, {tag}, false);
            if (transitional) state_.transitional_missing_skips[short_key] = result.skip_count;
            else state_.transitional_missing_skips.erase(short_key);
            commit_state();
            stats_.missing_pauses++;
        }
        result.status = MissingScanStatus::MissingActioned;
        if (!size_mismatch_flag && !transitional) result.detail = "文件缺失";
        return result;
    }
    result.status = MissingScanStatus::Healthy;
    result.detail = "文件齐全";
    return result;
}

void GroupingModule::handle_state_transition(const contracts::TorrentId& hash, const std::string& previous_state,
                                             const std::string& current_state, bool dry_run) {
    if (!config().enabled || !config().check_missing_files) return;
    auto key = key_of_member(hash);
    if (!key) return;
    auto cur = torrents_.find(hash);
    if (!cur) return;
    const bool prev_uploading = is_uploading_state_name(previous_state);
    const bool cur_complete = is_complete_state(*cur);
    bool cur_stopped = is_stopped_state(*cur);
    if (current_state.rfind("paused", 0) == 0 || current_state.rfind("stopped", 0) == 0) cur_stopped = true;
    const bool cur_errored = current_state == "error" || current_state == "missingFiles";
    const bool prev_errored = previous_state == "error" || previous_state == "missingFiles";
    const bool trigger = (cur_complete && cur_stopped && prev_uploading) || (cur_errored && !prev_errored);
    if (!trigger) return;
    (void)scan_group_missing(*key, dry_run);
}

void GroupingModule::retry_pending_assigns(bool dry_run) {
    if (pending_assign_.empty()) return;
    for (const auto& hash : std::vector<contracts::TorrentId>(pending_assign_.begin(), pending_assign_.end())) {
        if (!torrents_.find(hash)) {
            pending_assign_.erase(hash);
            continue;
        }
        std::map<std::string, std::int64_t> files;
        if (!fetch_files(hash, files)) continue;
        if (assign_torrent(hash, files, dry_run)) pending_assign_.erase(hash);
        else pending_assign_.erase(hash);
    }
}

void GroupingModule::on_torrent_added(const contracts::TorrentAdded& ev) {
    if (!config().enabled || ev.id.empty()) return;
    if (explicit_members_.contains(ev.id)) return;
    std::map<std::string, std::int64_t> files;
    if (!fetch_files(ev.id, files)) {
        pending_assign_.insert(ev.id);
        return;
    }
    if (assign_torrent(ev.id, files, ev.dry_run)) pending_assign_.erase(ev.id);
    else pending_assign_.erase(ev.id);
}

void GroupingModule::on_removed_scan(const contracts::RemovedScan& ev) {
    if (!config().enabled) return;
    handle_removed_torrents(ev.ids, false);
}

void GroupingModule::handle_removed_torrents(const std::vector<contracts::TorrentId>& hashes, bool dry_run) {
    if (dry_run) return;
    std::set<GroupKey> triggered;
    for (const auto& hash : hashes) {
        auto it = member_to_key_.find(hash);
        if (it == member_to_key_.end()) continue;
        const GroupKey key = it->second;
        explicit_members_.erase(hash);
        member_to_key_.erase(it);
        member_data_.erase(hash);
        last_save_path_.erase(hash);
        auto group_it = groups_.find(key);
        if (group_it != groups_.end()) {
            auto& vec = group_it->second;
            vec.erase(std::remove(vec.begin(), vec.end(), hash), vec.end());
            mark_dirty(key);
            if (vec.empty()) {
                groups_.erase(group_it);
                state_.transitional_missing_skips.erase(group_short_key(key));
                commit_state();
            } else {
                triggered.insert(key);
            }
        }
    }
    for (const auto& key : triggered) (void)scan_group_missing(key, dry_run);
    publish_index();
}

void GroupingModule::on_transitions(const contracts::Transitions& ev) {
    begin_round();
    if (!config().enabled || !config().check_missing_files) return;
    for (const auto& id : ev.ids) {
        auto prev_it = state_snapshot_.find(id);
        auto cur = torrents_.find(id);
        if (prev_it == state_snapshot_.end() || !cur) continue;
        handle_state_transition(id, prev_it->second, cur->state, false);
    }
}

void GroupingModule::handle_save_path_changes(bool dry_run) {
    if (dry_run) return;
    auto snap = torrents_.snapshot();
    if (!snap) return;
    std::set<GroupKey> triggered;
    for (const auto& [hash, old_path] : last_save_path_) {
        auto member_it = member_to_key_.find(hash);
        auto found = snap->find(hash);
        if (member_it == member_to_key_.end() || !found) continue;
        if (explicit_members_.contains(hash)) {
            last_save_path_[hash] = found->save_path;
            continue;  // explicit membership is only changed by explicit_leave
        }
        if (path_normalize(found->save_path) == path_normalize(old_path)) continue;
        const GroupKey old_key = member_it->second;
        const auto data_it = member_data_.find(hash);
        const auto old_map = data_it != member_data_.end() ? data_it->second.file_map : std::map<std::string, std::int64_t>{};
        if (old_map.empty()) continue;
        last_save_path_[hash] = found->save_path;
        auto group_it = groups_.find(old_key);
        if (group_it != groups_.end()) {
            auto& vec = group_it->second;
            vec.erase(std::remove(vec.begin(), vec.end(), hash), vec.end());
            mark_dirty(old_key);
            if (vec.empty()) {
                groups_.erase(group_it);
                state_.transitional_missing_skips.erase(group_short_key(old_key));
            } else {
                triggered.insert(old_key);
            }
        }
        member_to_key_.erase(hash);
        (void)assign_torrent(hash, old_map, false);
        auto new_key = key_of_member(hash);
        if (new_key) {
            auto ng = groups_.find(*new_key);
            if (ng != groups_.end() && ng->second.size() > 1) triggered.insert(*new_key);
        }
    }
    if (!config().check_missing_files) { publish_index(); return; }
    for (const auto& key : triggered) (void)scan_group_missing(key, false);
    publish_index();
}

void GroupingModule::check_download_conflicts(bool dry_run) {
    if (!config().enabled) return;
    const std::string missing_tag = config().missing_tag;
    std::set<std::pair<GroupKey, std::string>> active;
    for (const auto& [key, members] : groups_) {
        int n_dl = 0;
        int n_done = 0;
        for (const auto& h : members) {
            auto t = torrents_.find(h);
            if (!t) continue;
            if (is_active_download(*t)) ++n_dl;
            if (is_complete_state(*t) && t->amount_left <= 0 && !t->tags.contains(missing_tag)) ++n_done;
        }
        if (n_dl >= 2) active.insert({key, "multi-dl"});
        else if (n_dl == 1 && n_done >= 1) active.insert({key, "mixed"});
    }
    for (auto it = download_conflict_warned_.begin(); it != download_conflict_warned_.end();) {
        if (!active.contains(*it)) it = download_conflict_warned_.erase(it);
        else ++it;
    }
    for (const auto& entry : active) {
        if (download_conflict_warned_.contains(entry)) continue;
        stats_.download_conflicts++;
        if (dry_run) continue;
        download_conflict_warned_.insert(entry);
        auto it = groups_.find(entry.first);
        if (it != groups_.end()) writes_.pause_torrents(it->second, false);
    }
}

void GroupingModule::check_cross_group_conflicts(bool dry_run) {
    if (!config().enabled || !config().cross_group_conflict_check) return;
    auto snap = torrents_.snapshot();
    if (!snap) return;
    std::map<std::string, std::vector<std::pair<GroupKey, contracts::TorrentId>>> loc;
    const std::string missing_tag = config().missing_tag;
    std::map<GroupKey, std::vector<contracts::TorrentId>> group_dl;
    std::map<GroupKey, bool> group_missing;
    for (const auto& [key, members] : groups_) {
        std::vector<contracts::TorrentId> dl;
        bool has_missing = false;
        for (const auto& h : members) {
            auto t_it = snap->find(h);
            if (!t_it) continue;
            const auto& t = *t_it;
            if (t.tags.contains(missing_tag)) has_missing = true;
            if (is_active_download(t)) dl.push_back(h);
            const auto data_it = member_data_.find(h);
            if (data_it == member_data_.end()) continue;
            for (const auto& [rel, _sz] : data_it->second.file_map) {
                std::string physical = join_path(t.save_path, rel);
#ifdef _WIN32
                std::transform(physical.begin(), physical.end(), physical.begin(),
                               [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
#endif
                loc[physical].emplace_back(key, h);
            }
        }
        group_dl[key] = dl;
        group_missing[key] = has_missing;
    }
    std::map<std::pair<GroupKey, GroupKey>, std::vector<std::string>> pair_paths;
    for (const auto& [physical, hits] : loc) {
        std::set<GroupKey> keys;
        for (const auto& hit : hits) keys.insert(hit.first);
        if (keys.size() < 2) continue;
        std::vector<GroupKey> ordered(keys.begin(), keys.end());
        for (std::size_t i = 0; i < ordered.size(); ++i) {
            for (std::size_t j = i + 1; j < ordered.size(); ++j) {
                const auto& ka = ordered[i];
                const auto& kb = ordered[j];
                if (group_missing[ka] || group_missing[kb]) continue;
                if (group_dl[ka].empty() && group_dl[kb].empty()) continue;
                pair_paths[{ka, kb}].push_back(physical);
            }
        }
    }
    std::set<std::pair<GroupKey, GroupKey>> active;
    for (const auto& [pair, _paths] : pair_paths) active.insert(pair);
    for (auto it = cross_group_conflict_warned_.begin(); it != cross_group_conflict_warned_.end();) {
        if (!active.contains(*it)) it = cross_group_conflict_warned_.erase(it);
        else ++it;
    }
    for (const auto& entry : active) {
        if (cross_group_conflict_warned_.contains(entry)) continue;
        stats_.cross_group_conflicts++;
        if (dry_run) continue;
        cross_group_conflict_warned_.insert(entry);
        std::vector<contracts::TorrentId> dl;
        dl.insert(dl.end(), group_dl[entry.first].begin(), group_dl[entry.first].end());
        dl.insert(dl.end(), group_dl[entry.second].begin(), group_dl[entry.second].end());
        dl = dedup_hashes(dl);
        if (!dl.empty()) writes_.pause_torrents(dl, false);
    }
}

void GroupingModule::update_state_snapshot() {
    auto snap = torrents_.snapshot();
    state_snapshot_.clear();
    last_save_path_.clear();
    if (!snap) return;
    for (const auto& t : *snap) {
        state_snapshot_[t.id] = t.state;
        if (member_to_key_.contains(t.id)) last_save_path_[t.id] = t.save_path;
    }
}

void GroupingModule::on_post(const contracts::Post&) {
    if (!config().enabled) return;
    retry_pending_assigns(false);
    handle_save_path_changes(false);
    check_cross_group_conflicts(false);
    check_download_conflicts(false);
    update_state_snapshot();
}

contracts::RuleActionOutcome GroupingModule::run_action(const contracts::RuleActionRequest& request) {
    contracts::RuleActionOutcome outcome;
    if (!config().enabled) {
        outcome.status = contracts::RuleActionStatus::Skipped;
        outcome.message = "分组模块未启用";
        return outcome;
    }
    if (request.action == "group" || request.action == "explicit_group" || request.action == "regroup") {
        if (request.action == "group" || request.action == "explicit_group") {
            if (!request.params.contains("save_path")) {
                outcome.status = contracts::RuleActionStatus::Skipped;
                outcome.message = "显式分组缺少 save_path";
                return outcome;
            }
            if (request.hash.empty()) {
                outcome.status = contracts::RuleActionStatus::Skipped;
                outcome.message = "显式分组缺少 hash";
                return outcome;
            }
            GroupKey key;
            key.save_path = path_normalize(request.params.at("save_path"));
            // Normalize and deduplicate requested filenames with the same key口径 as auto grouping.
            std::map<std::string, std::int64_t> file_map;
            for (const auto& f : request.list) {
                if (f.empty()) continue;
                file_map[path_normalize(f)] = kUnknownFileSize;
            }
            if (file_map.empty()) {
                outcome.status = contracts::RuleActionStatus::Skipped;
                outcome.message = "显式分组缺少文件列表";
                return outcome;
            }
            // Fetch real sizes from qB and restrict them to the requested file set. Missing entries stay
            // explicitly unknown and only skip size comparison, never masquerade as size 0.
            if (qb_) {
                try {
                    const auto remote = files_to_map(qb_->torrents_files(request.hash));
                    for (auto& [name, size] : file_map) {
                        auto it = remote.find(name);
                        if (it != remote.end()) size = it->second;
                    }
                } catch (...) {
                }
            }
            for (const auto& [name, _size] : file_map) key.files.push_back(name);
            const bool ok = explicit_group(request.hash, key, file_map, request.dry_run);
            outcome.status = ok ? contracts::RuleActionStatus::Ok : contracts::RuleActionStatus::Skipped;
            outcome.message = ok ? (request.dry_run ? "dry_run" : "explicit_group") : "显式分组失败";
            return outcome;
        }
        std::map<std::string, std::int64_t> file_map;
        auto existing_key = key_of_member(request.hash);
        if (existing_key) {
            auto data = member_data_.find(request.hash);
            if (data != member_data_.end()) file_map = data->second.file_map;
        }
        if (file_map.empty() && !fetch_files(request.hash, file_map)) {
            outcome.status = contracts::RuleActionStatus::Skipped;
            outcome.message = "无法读取文件列表";
            return outcome;
        }
        const bool ok = assign_torrent(request.hash, file_map, request.dry_run);
        outcome.status = ok ? contracts::RuleActionStatus::Ok : contracts::RuleActionStatus::Skipped;
        outcome.message = ok ? (request.dry_run ? "dry_run" : "regroup") : "重归组失败";
        return outcome;
    }
    if (request.action == "ungroup" || request.action == "leave_group") {
        const bool ok = explicit_leave(request.hash, request.dry_run);
        outcome.status = ok ? contracts::RuleActionStatus::Ok : contracts::RuleActionStatus::Skipped;
        outcome.message = ok ? (request.dry_run ? "dry_run" : "leave_group") : "种子不在任何分组";
        return outcome;
    }
    return outcome;  // Unsupported
}

GroupingView GroupingModule::view() const {
    GroupingView out;
    const auto idx = load_index();
    auto snap = torrents_.snapshot();
    for (const auto& [key, members] : idx->groups) {
        GroupView gv;
        gv.key = key;
        gv.short_key = group_short_key(key);
        gv.name = key.save_path;
        gv.members = members;
        gv.explicit_only = !members.empty();
        for (const auto& h : members) {
            if (!idx->explicit_members.contains(h)) gv.explicit_only = false;
            if (snap) {
                auto it = snap->find(h);
                if (it) {
                    if (gv.name == key.save_path && !it->name.empty()) gv.name = it->name;
                    if (it->tags.contains(config().missing_tag)) gv.has_missing_tag = true;
                }
            }
        }
        out.groups.push_back(std::move(gv));
    }
    out.stats = stats_;
    out.stats.groups = idx->groups.size();
    std::size_t member_count = 0;
    for (const auto& [_, members] : idx->groups) member_count += members.size();
    out.stats.members = member_count;
    out.recent_actions = recent_actions_;
    if (out.recent_actions.size() > 32)
        out.recent_actions.erase(out.recent_actions.begin(), out.recent_actions.end() - 32);
    return out;
}

}  // namespace auto_qb::grouping