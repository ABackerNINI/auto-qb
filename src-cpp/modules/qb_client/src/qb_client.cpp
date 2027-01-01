#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/qb_client/parse.hpp"

#include <algorithm>
#include <cmath>
#include <condition_variable>
#include <cstdint>
#include <limits>
#include <set>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>

#include "auto_qb/platform/io_pool.hpp"

// The amalgamated simdjson header is large; keep it inside this translation
// unit on purpose (the public headers do not include it). MSVC /W4 reports
// C4100/C4244 inside the header; third-party code is not ours to fix.
#if defined(_MSC_VER)
#pragma warning(push)
#pragma warning(disable : 4100 4244)
#endif
#include "simdjson.h"
#if defined(_MSC_VER)
#pragma warning(pop)
#endif

namespace auto_qb::qb_client {

namespace od = simdjson::ondemand;

namespace {

std::string trim(std::string value) {
    auto is_space = [](unsigned char c) { return c == ' ' || c == '\t' || c == '\r' || c == '\n'; };
    while (!value.empty() && is_space(static_cast<unsigned char>(value.front()))) value.erase(value.begin());
    while (!value.empty() && is_space(static_cast<unsigned char>(value.back()))) value.pop_back();
    return value;
}

std::string trim_quotes(std::string value) {
    value = trim(std::move(value));
    if (value.size() >= 2 && value.front() == '"' && value.back() == '"') value = value.substr(1, value.size() - 2);
    return value;
}

contracts::HttpStatusError http_request_error(const platform::HttpResponse& response,
                                             const std::string& label) {
    const std::string detail = response.error.empty()
        ? label + " failed: HTTP " + std::to_string(response.status) +
              (response.body.empty() ? "" : " " + response.body)
        : label + " failed: " + response.error;
    return contracts::HttpStatusError(response.status, detail);
}

// RFC 3986 percent-encoding for query values coming from external qB responses.
std::string url_query_encode(const std::string& value) {
    static const char* kHex = "0123456789ABCDEF";
    std::string out;
    out.reserve(value.size());
    for (unsigned char c : value) {
        const bool unreserved = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
                                c == '-' || c == '_' || c == '.' || c == '~';
        if (unreserved) {
            out.push_back(static_cast<char>(c));
        } else {
            out.push_back('%');
            out.push_back(kHex[(c >> 4) & 0x0F]);
            out.push_back(kHex[c & 0x0F]);
        }
    }
    return out;
}

// Structural parse failure on the four eager JSON endpoints. The previous
// nlohmann implementation let `Json::parse` throw `nlohmann::json::parse_error`
// (an std::exception, not an std::runtime_error) for an unparseable body; all
// callers catch std::exception/..., so the parser swap surfaces that failure on
// this local std::exception-derived type to preserve the old exception-category
// split: parser-level failure (ParseFailure) vs. our own runtime_error raised
// for a wrong top-level shape. The parser-library internal message text is not
// part of the locked cross-parser contract.
struct ParseFailure : std::exception {
    std::string msg;
    explicit ParseFailure(std::string message) : msg(std::move(message)) {}
    const char* what() const noexcept override { return msg.c_str(); }
};

// ---- on-demand field coercion helpers -------------------------------------
//
// simdjson on-demand usage contract (plan cpp-acceptance-perf batch 6, E1):
//  - each body-level parser owns one local od::parser; the on-demand parser is
//    not thread-safe, must not be shared across threads, and must outlive the
//    document it produced;
//  - the document is read forward only: do not retain objects/values, and do not
//    revisit a field after moving on; repeated random-access lookups go through
//    find_field_unordered so scan position does not matter;
//  - every string borrowed from the parse buffer (get_string / unescaped_key)
//    points into the parser's buffer and is invalidated on the next parse, so it
//    is copied out to std::string before it escapes this layer;
//  - absent or wrongly typed fields fall back to their DTO default exactly like
//    the previous nlohmann implementation; field-level tolerance never throws.

bool lookup_field(od::object obj, std::string_view key, od::value& out) noexcept {
    auto res = obj.find_field_unordered(key);
    if (res.error() != simdjson::SUCCESS) return false;
    out = res.value();
    return true;
}

od::json_type value_type_of(od::value v) noexcept {
    od::json_type t = od::json_type::unknown;
    if (v.type().get(t) != simdjson::SUCCESS) return od::json_type::unknown;
    return t;
}

bool v_is_object(od::value v) noexcept { return value_type_of(v) == od::json_type::object; }
bool v_is_array(od::value v) noexcept { return value_type_of(v) == od::json_type::array; }
bool v_is_string(od::value v) noexcept { return value_type_of(v) == od::json_type::string; }
bool v_is_number(od::value v) noexcept { return value_type_of(v) == od::json_type::number; }
bool v_is_bool(od::value v) noexcept { return value_type_of(v) == od::json_type::boolean; }

std::string copy_string(od::value v) {
    auto sv = v.get_string();
    if (sv.error() != simdjson::SUCCESS) return {};
    return std::string(sv.value());
}

std::int64_t coerce_i64(od::value v, std::int64_t fallback) {
    if (v_is_number(v)) {
        auto i = v.get_int64();
        if (i.error() == simdjson::SUCCESS) return i.value();
        auto u = v.get_uint64();
        if (u.error() == simdjson::SUCCESS) return static_cast<std::int64_t>(u.value());
        auto d = v.get_double();
        if (d.error() == simdjson::SUCCESS) return static_cast<std::int64_t>(d.value());
        return fallback;
    }
    if (v_is_string(v)) {
        try {
            return std::stoll(copy_string(v));
        } catch (...) {
            return fallback;
        }
    }
    return fallback;
}

double coerce_double(od::value v, double fallback) {
    if (v_is_number(v)) {
        auto r = v.get_double();
        if (r.error() == simdjson::SUCCESS) return r.value();
        return fallback;
    }
    if (v_is_string(v)) {
        try {
            return std::stod(copy_string(v));
        } catch (...) {
            return fallback;
        }
    }
    return fallback;
}

bool coerce_bool(od::value v, bool fallback) {
    if (v_is_bool(v)) {
        auto r = v.get_bool();
        if (r.error() == simdjson::SUCCESS) return r.value();
    } else if (v_is_number(v)) {
        auto r = v.get_int64();
        if (r.error() == simdjson::SUCCESS) return r.value() != 0;
    } else if (v_is_string(v)) {
        const std::string s = copy_string(v);
        return s == "true" || s == "True" || s == "1";
    }
    return fallback;
}

std::string obj_str(od::object obj, const char* key, const std::string& fallback = "") {
    od::value v;
    if (!lookup_field(obj, key, v) || !v_is_string(v)) return fallback;
    return copy_string(v);
}

std::int64_t obj_i64(od::object obj, const char* key, std::int64_t fallback = 0) {
    od::value v;
    if (!lookup_field(obj, key, v)) return fallback;
    return coerce_i64(v, fallback);
}

double obj_double(od::object obj, const char* key, double fallback = 0.0) {
    od::value v;
    if (!lookup_field(obj, key, v)) return fallback;
    return coerce_double(v, fallback);
}

bool obj_bool(od::object obj, const char* key, bool fallback = false) {
    od::value v;
    if (!lookup_field(obj, key, v)) return fallback;
    return coerce_bool(v, fallback);
}

std::set<std::string> parse_tags(od::value v) {
    std::set<std::string> out;
    auto add = [&](const std::string& raw) {
        const std::string tag = trim(raw);
        if (!tag.empty()) out.insert(tag);
    };
    if (v_is_string(v)) {
        const std::string raw = copy_string(v);
        std::string current;
        for (char c : raw) {
            if (c == ',') {
                add(current);
                current.clear();
            } else {
                current.push_back(c);
            }
        }
        add(current);
    } else if (v_is_array(v)) {
        od::array arr = v.get_array().value();
        for (auto el_res : arr) {
            od::value tag = el_res.value();
            if (v_is_string(tag)) add(copy_string(tag));
        }
    }
    return out;
}

// A1: full-sync payloads never go through merge, so they skip building the
// patch key set; incremental deltas still build it for present_fields merges.
namespace {

// 期望类型：present_fields 只在「键存在且类型合法」时记入；错类型键回落 DTO
// 默认值且不进 present_fields（对齐缺键口径）。
enum class FieldType { Str, Num, Bool, Arr };

FieldType expected_type(std::string_view key) {
    static const std::set<std::string> strings = {
        "name", "hash", "infohash_v1", "infohash_v2", "save_path", "content_path",
        "root_path", "category", "comment", "created_by", "state", "tracker",
        "download_path", "share_limit_action", "share_limits_mode"};
    static const std::set<std::string> bools = {
        "auto_tmm", "seq_dl", "super_seeding", "force_start", "private",
        "has_metadata", "has_tracker_error", "has_tracker_warning",
        "f_l_piece_prio", "has_other_announce_error"};
    if (key == "tags") return FieldType::Arr;
    if (strings.count(std::string(key))) return FieldType::Str;
    if (bools.count(std::string(key))) return FieldType::Bool;
    return FieldType::Num;
}

bool type_matches(FieldType expected, od::value probe) noexcept {
    switch (expected) {
        case FieldType::Str: return v_is_string(probe);
        case FieldType::Bool: return v_is_bool(probe);
        case FieldType::Arr: return v_is_array(probe);
        case FieldType::Num: return v_is_number(probe);
    }
    return false;
}

}  // namespace

contracts::Torrent parse_torrent(std::string id, od::object obj, bool build_present_fields = true) {
    contracts::Torrent torrent;
    torrent.id = std::move(id);
    static constexpr const char* kPresentKeys[] = {
        "name", "hash", "infohash_v1", "infohash_v2", "save_path", "content_path", "root_path",
        "category", "comment", "created_by", "tags", "state", "tracker", "size", "total_size",
        "total_wasted", "amount_left", "downloaded", "uploaded", "dlspeed", "dl_limit", "up_limit",
        "added_on", "completion_on", "seeding_time", "seeding_time_limit", "eta", "progress",
        "ratio", "ratio_limit", "availability",
        "priority", "num_seeds", "num_complete", "connections_count", "connections_limit",
        "pieces_have", "pieces_num", "piece_size", "trackers_count", "auto_tmm", "seq_dl",
        "super_seeding", "force_start", "private", "has_metadata", "has_tracker_error",
        "has_tracker_warning", "upspeed", "num_leechs", "num_incomplete", "last_activity",
        "time_active", "seen_complete", "download_path", "creation_date", "f_l_piece_prio",
        "max_ratio", "max_seeding_time", "max_inactive_seeding_time", "reannounce",
        "reannounce_in", "has_other_announce_error", "popularity", "downloaded_session",
        "uploaded_session", "inactive_seeding_time_limit", "share_limit_action",
        "share_limits_mode"};
    // issue 1038 P1 新增字段：present_fields 按类型合法性记入；旧字段沿用
    // 「键存在即记入」的历史口径（错类型回落默认值但仍算 present）。
    static const std::set<std::string> kTypeGatedKeys = {
        "upspeed", "num_leechs", "num_incomplete", "last_activity",
        "time_active", "seen_complete", "download_path", "creation_date",
        "f_l_piece_prio", "max_ratio", "max_seeding_time",
        "max_inactive_seeding_time", "reannounce", "reannounce_in",
        "has_other_announce_error", "popularity", "downloaded_session",
        "uploaded_session", "inactive_seeding_time_limit"};
    for (const char* key : kPresentKeys) {
        od::value probe;
        if (!lookup_field(obj, key, probe) || !build_present_fields) continue;
        if (kTypeGatedKeys.count(key) && !type_matches(expected_type(key), probe)) {
            continue;
        }
        torrent.present_fields.insert(key);
    }
    torrent.name = obj_str(obj, "name");
    torrent.hash_v1 = obj_str(obj, "hash", obj_str(obj, "infohash_v1", torrent.id));
    torrent.hash_v2 = obj_str(obj, "infohash_v2");
    torrent.save_path = obj_str(obj, "save_path");
    torrent.content_path = obj_str(obj, "content_path");
    torrent.root_path = obj_str(obj, "root_path");
    torrent.category = obj_str(obj, "category");
    torrent.comment = obj_str(obj, "comment");
    torrent.created_by = obj_str(obj, "created_by");
    od::value tags;
    if (lookup_field(obj, "tags", tags)) torrent.tags = parse_tags(tags);
    torrent.state = obj_str(obj, "state");
    torrent.tracker = obj_str(obj, "tracker");
    torrent.size = obj_i64(obj, "size");
    torrent.total_size = obj_i64(obj, "total_size");
    torrent.total_wasted = obj_i64(obj, "total_wasted");
    torrent.amount_left = obj_i64(obj, "amount_left");
    torrent.downloaded = obj_i64(obj, "downloaded");
    torrent.uploaded = obj_i64(obj, "uploaded");
    torrent.download_speed = std::max<std::int64_t>(0, obj_i64(obj, "dlspeed"));
    torrent.dl_limit = obj_i64(obj, "dl_limit");
    torrent.up_limit = obj_i64(obj, "up_limit");
    torrent.added_on = obj_i64(obj, "added_on");
    torrent.completion_on = obj_i64(obj, "completion_on");
    torrent.seeding_time = obj_i64(obj, "seeding_time");
    torrent.seeding_time_limit = obj_i64(obj, "seeding_time_limit", -1);
    torrent.eta = obj_i64(obj, "eta");
    torrent.progress = obj_double(obj, "progress");
    torrent.ratio = obj_double(obj, "ratio");
    torrent.ratio_limit = obj_double(obj, "ratio_limit", -1.0);
    torrent.availability = obj_double(obj, "availability");
    torrent.priority = static_cast<int>(obj_i64(obj, "priority"));
    torrent.num_seeds = static_cast<int>(obj_i64(obj, "num_seeds"));
    torrent.num_complete = static_cast<int>(obj_i64(obj, "num_complete"));
    torrent.connections_count = static_cast<int>(obj_i64(obj, "connections_count"));
    torrent.connections_limit = static_cast<int>(obj_i64(obj, "connections_limit"));
    torrent.pieces_have = static_cast<int>(obj_i64(obj, "pieces_have"));
    torrent.pieces_num = static_cast<int>(obj_i64(obj, "pieces_num"));
    torrent.piece_size = static_cast<int>(obj_i64(obj, "piece_size"));
    torrent.trackers_count = static_cast<int>(obj_i64(obj, "trackers_count"));
    torrent.auto_tmm = obj_bool(obj, "auto_tmm");
    torrent.seq_dl = obj_bool(obj, "seq_dl");
    torrent.super_seeding = obj_bool(obj, "super_seeding");
    torrent.force_start = obj_bool(obj, "force_start");
    torrent.is_private = obj_bool(obj, "private");
    torrent.has_metadata = obj_bool(obj, "has_metadata");
    torrent.has_tracker_error = obj_bool(obj, "has_tracker_error");
    torrent.has_tracker_warning = obj_bool(obj, "has_tracker_warning");
    // issue 1038 P1: qB sync 增量字段（口径与既有字段一致：缺键/错类型回落 DTO 默认值）。
    torrent.upload_speed = std::max<std::int64_t>(0, obj_i64(obj, "upspeed"));
    torrent.num_leechs = static_cast<int>(obj_i64(obj, "num_leechs"));
    torrent.num_incomplete = static_cast<int>(obj_i64(obj, "num_incomplete"));
    torrent.last_activity = obj_i64(obj, "last_activity", -1);
    torrent.time_active = obj_i64(obj, "time_active");
    torrent.seen_complete = obj_i64(obj, "seen_complete", -1);
    torrent.download_path = obj_str(obj, "download_path");
    torrent.creation_date = obj_i64(obj, "creation_date", 0);
    torrent.f_l_piece_prio = obj_bool(obj, "f_l_piece_prio");
    torrent.max_ratio = obj_double(obj, "max_ratio", -1.0);
    torrent.max_seeding_time = obj_i64(obj, "max_seeding_time", -1);
    torrent.max_inactive_seeding_time = obj_i64(obj, "max_inactive_seeding_time", -1);
    torrent.inactive_seeding_time_limit = obj_i64(obj, "inactive_seeding_time_limit", -2);
    torrent.share_limit_action = obj_str(obj, "share_limit_action", "Default");
    torrent.share_limits_mode = obj_str(obj, "share_limits_mode");
    torrent.reannounce = obj_i64(obj, "reannounce");
    torrent.reannounce_in = obj_i64(obj, "reannounce_in");
    torrent.has_other_announce_error = obj_bool(obj, "has_other_announce_error");
    torrent.popularity = obj_double(obj, "popularity");
    torrent.downloaded_session = obj_i64(obj, "downloaded_session");
    torrent.uploaded_session = obj_i64(obj, "uploaded_session");
    return torrent;
}

contracts::TorrentFile parse_file(od::object obj) {
    contracts::TorrentFile file;
    file.index = static_cast<int>(obj_i64(obj, "index"));
    file.name = obj_str(obj, "name");
    file.size = obj_i64(obj, "size");
    file.progress = obj_double(obj, "progress");
    file.priority = static_cast<int>(obj_i64(obj, "priority"));
    file.is_seed = obj_bool(obj, "is_seed");
    return file;
}

contracts::TrackerEntry parse_tracker(od::object obj) {
    contracts::TrackerEntry entry;
    entry.url = obj_str(obj, "url");
    entry.msg = obj_str(obj, "msg");
    entry.tier = static_cast<int>(obj_i64(obj, "tier"));
    entry.status = static_cast<int>(obj_i64(obj, "status"));
    entry.num_downloaded = static_cast<int>(obj_i64(obj, "num_downloaded", -1));
    entry.num_leeches = static_cast<int>(obj_i64(obj, "num_leeches", -1));
    od::value updating;
    if (lookup_field(obj, "updating", updating)) {
        entry.has_updating = true;
        entry.updating = coerce_bool(updating, false);
    }
    od::value endpoints;
    if (lookup_field(obj, "endpoints", endpoints) && v_is_array(endpoints)) {
        od::array arr = endpoints.get_array().value();
        for (auto el_res : arr) {
            od::value ep = el_res.value();
            if (!v_is_object(ep)) continue;
            contracts::TrackerEndpoint endpoint;
            od::object ep_obj = ep.get_object().value();
            endpoint.name = obj_str(ep_obj, "name");
            endpoint.status = static_cast<int>(obj_i64(ep_obj, "status"));
            endpoint.bt_version = static_cast<int>(obj_i64(ep_obj, "bt_version"));
            endpoint.num_downloaded = static_cast<int>(obj_i64(ep_obj, "num_downloaded", -1));
            endpoint.num_leeches = static_cast<int>(obj_i64(ep_obj, "num_leeches", -1));
            endpoint.msg = obj_str(ep_obj, "msg");
            endpoint.updating = obj_bool(ep_obj, "updating");
            entry.endpoints.push_back(std::move(endpoint));
        }
    }
    return entry;
}

std::string field_key(od::field field) {
    auto key = field.unescaped_key();
    if (key.error() != simdjson::SUCCESS) return {};
    return std::string(key.value());
}

}  // namespace

namespace parse {

contracts::SyncResult sync_maindata(std::string_view body, bool full_update_fallback) {
    std::string text(body);
    od::parser parser;
    auto iter = parser.iterate(text);
    if (iter.error() != simdjson::SUCCESS) {
        throw ParseFailure(std::string("qB sync invalid payload: ") +
                           simdjson::error_message(iter.error()));
    }
    od::document doc = std::move(iter.value());
    auto obj_res = doc.get_object();
    if (obj_res.error() == simdjson::INCORRECT_TYPE) {
        throw std::runtime_error("qB sync invalid payload");
    }
    if (obj_res.error() != simdjson::SUCCESS) {
        throw ParseFailure(std::string("qB sync invalid payload: ") +
                           simdjson::error_message(obj_res.error()));
    }
    od::object obj = obj_res.value();

    contracts::SyncResult result;
    od::value rid;
    if (lookup_field(obj, "rid", rid)) {
        result.rid = coerce_i64(rid, result.rid);
    }
    result.full_update = obj_bool(obj, "full_update", full_update_fallback);

    od::value torrents;
    if (lookup_field(obj, "torrents", torrents) && v_is_object(torrents)) {
        od::object tobj = torrents.get_object().value();
        for (auto f_res : tobj) {
            if (f_res.error() != simdjson::SUCCESS) continue;
            od::field f = f_res.value_unsafe();
            od::value v = f.value();
            const std::string key = field_key(f);
            if (!v_is_object(v)) {
                // Old nlohmann: parse_torrent on a non-object value returns an
                // id-only Torrent; the empty entry stays in the map instead of
                // being dropped.
                contracts::Torrent empty;
                empty.id = key;
                result.torrents[key] = std::move(empty);
                continue;
            }
            od::object vobj = v.get_object().value();
            result.torrents[key] = parse_torrent(key, vobj, !result.full_update);
        }
    }
    od::value removed;
    if (lookup_field(obj, "torrents_removed", removed) && v_is_array(removed)) {
        od::array arr = removed.get_array().value();
        for (auto el_res : arr) {
            od::value id = el_res.value();
            if (v_is_string(id)) result.removed.push_back(copy_string(id));
        }
    }
    od::value trackers;
    if (lookup_field(obj, "trackers", trackers) && v_is_object(trackers)) {
        od::object tobj = trackers.get_object().value();
        for (auto f_res : tobj) {
            if (f_res.error() != simdjson::SUCCESS) continue;
            od::field f = f_res.value_unsafe();
            od::value v = f.value();
            if (!v_is_array(v)) continue;
            auto& ids = result.tracker_map[field_key(f)];
            od::array arr = v.get_array().value();
            for (auto el_res : arr) {
                od::value id = el_res.value();
                if (v_is_string(id)) ids.push_back(copy_string(id));
            }
        }
    }
    od::value categories;
    if (lookup_field(obj, "categories", categories) && v_is_object(categories)) {
        od::object tobj = categories.get_object().value();
        for (auto f_res : tobj) {
            if (f_res.error() != simdjson::SUCCESS) continue;
            od::field f = f_res.value_unsafe();
            od::value v = f.value();
            if (!v_is_object(v)) continue;
            od::object cat = v.get_object().value();
            result.categories[field_key(f)] = obj_str(cat, "savePath", obj_str(cat, "save_path"));
        }
    }
    od::value tags;
    if (lookup_field(obj, "tags", tags) && v_is_array(tags)) {
        od::array arr = tags.get_array().value();
        for (auto el_res : arr) {
            od::value tag = el_res.value();
            if (v_is_string(tag)) result.tags.push_back(copy_string(tag));
        }
    }
    od::value server_state;
    if (lookup_field(obj, "server_state", server_state) && v_is_object(server_state)) {
        auto raw = server_state.raw_json();
        if (raw.error() == simdjson::SUCCESS) {
            result.server_state_json.assign(raw.value().data(), raw.value().size());
        }
    }
    return result;
}

std::vector<contracts::Torrent> torrents_info(std::string_view body) {
    std::string text(body);
    od::parser parser;
    auto iter = parser.iterate(text);
    if (iter.error() != simdjson::SUCCESS) {
        throw ParseFailure(std::string("qB torrents_info invalid payload: ") +
                           simdjson::error_message(iter.error()));
    }
    od::document doc = std::move(iter.value());
    auto arr_res = doc.get_array();
    if (arr_res.error() == simdjson::INCORRECT_TYPE) {
        throw std::runtime_error("qB torrents_info invalid payload");
    }
    if (arr_res.error() != simdjson::SUCCESS) {
        throw ParseFailure(std::string("qB torrents_info invalid payload: ") +
                           simdjson::error_message(arr_res.error()));
    }
    od::array arr = arr_res.value();
    std::vector<contracts::Torrent> out;
    for (auto el_res : arr) {
        od::value item = el_res.value();
        if (!v_is_object(item)) continue;
        od::object item_obj = item.get_object().value();
        const std::string id = obj_str(item_obj, "hash", obj_str(item_obj, "infohash_v1"));
        out.push_back(parse_torrent(id, item_obj));
    }
    return out;
}

std::vector<contracts::TorrentFile> torrents_files(std::string_view body) {
    std::string text(body);
    od::parser parser;
    auto iter = parser.iterate(text);
    if (iter.error() != simdjson::SUCCESS) {
        throw ParseFailure(std::string("qB files invalid payload: ") +
                           simdjson::error_message(iter.error()));
    }
    od::document doc = std::move(iter.value());
    auto arr_res = doc.get_array();
    if (arr_res.error() == simdjson::INCORRECT_TYPE) {
        throw std::runtime_error("qB files invalid payload");
    }
    if (arr_res.error() != simdjson::SUCCESS) {
        throw ParseFailure(std::string("qB files invalid payload: ") +
                           simdjson::error_message(arr_res.error()));
    }
    od::array arr = arr_res.value();
    std::vector<contracts::TorrentFile> files;
    for (auto el_res : arr) {
        od::value item = el_res.value();
        if (!v_is_object(item)) {
            files.push_back(contracts::TorrentFile{});
            continue;
        }
        files.push_back(parse_file(item.get_object().value()));
    }
    return files;
}

std::vector<contracts::TrackerEntry> torrents_trackers(std::string_view body) {
    std::string text(body);
    od::parser parser;
    auto iter = parser.iterate(text);
    if (iter.error() != simdjson::SUCCESS) {
        throw ParseFailure(std::string("qB trackers invalid payload: ") +
                           simdjson::error_message(iter.error()));
    }
    od::document doc = std::move(iter.value());
    auto arr_res = doc.get_array();
    if (arr_res.error() == simdjson::INCORRECT_TYPE) {
        throw std::runtime_error("qB trackers invalid payload");
    }
    if (arr_res.error() != simdjson::SUCCESS) {
        throw ParseFailure(std::string("qB trackers invalid payload: ") +
                           simdjson::error_message(arr_res.error()));
    }
    od::array arr = arr_res.value();
    std::vector<contracts::TrackerEntry> entries;
    for (auto el_res : arr) {
        od::value item = el_res.value();
        if (!v_is_object(item)) {
            entries.push_back(contracts::TrackerEntry{});
            continue;
        }
        entries.push_back(parse_tracker(item.get_object().value()));
    }
    return entries;
}

contracts::GlobalSpeedLimits transfer_info(std::string_view body) {
    std::string text(body);
    od::parser parser;
    auto iter = parser.iterate(text);
    if (iter.error() != simdjson::SUCCESS) {
        throw std::runtime_error(std::string("qB transfer info JSON parse failed: ") +
                                 simdjson::error_message(iter.error()));
    }
    od::document doc = std::move(iter.value());
    auto obj_res = doc.get_object();
    const auto obj_err = obj_res.error();
    // A valid JSON scalar/array/object-of-wrong-type reports INCORRECT_TYPE and falls
    // through to the missing-field path; any other structural failure surfaces as a
    // parse failure, matching the eager nlohmann baseline.
    if (obj_err != simdjson::SUCCESS && obj_err != simdjson::INCORRECT_TYPE) {
        throw std::runtime_error(std::string("qB transfer info JSON parse failed: ") +
                                 simdjson::error_message(obj_err));
    }
    const bool have_info = obj_err == simdjson::SUCCESS;
    od::object info;
    if (have_info) info = obj_res.value();

    contracts::GlobalSpeedLimits limits;
    auto read_required_bytes = [&](const char* key) -> std::int64_t {
        od::value v;
        if (!have_info || !lookup_field(info, key, v) || !v_is_number(v)) {
            throw std::runtime_error(std::string("qB transfer info missing numeric field: ") + key);
        }
        auto r = v.get_double();
        const double value = r.error() == simdjson::SUCCESS ? r.value() : 0.0;
        return static_cast<std::int64_t>(value < 0.0 ? 0.0 : value);
    };
    limits.upload_bytes_per_second = read_required_bytes("up_rate_limit");
    limits.download_bytes_per_second = read_required_bytes("dl_rate_limit");
    return limits;
}

std::map<std::string, std::string> categories(std::string_view body) {
    std::string text(body);
    od::parser parser;
    auto iter = parser.iterate(text);
    if (iter.error() != simdjson::SUCCESS) throw ParseFailure("qB categories invalid payload");
    od::document doc = std::move(iter.value());
    auto obj_res = doc.get_object();
    if (obj_res.error() != simdjson::SUCCESS) throw std::runtime_error("qB categories invalid payload");
    std::map<std::string, std::string> out;
    for (auto f_res : obj_res.value()) {
        if (f_res.error() != simdjson::SUCCESS) continue;
        od::field f = f_res.value_unsafe();
        od::value v = f.value();
        if (!v_is_object(v)) continue;
        const od::object cat = v.get_object().value();
        out[field_key(f)] = obj_str(cat, "save_path", obj_str(cat, "savePath"));
    }
    return out;
}

std::vector<std::string> tags(std::string_view body) {
    std::string text(body);
    od::parser parser;
    auto iter = parser.iterate(text);
    if (iter.error() != simdjson::SUCCESS) throw ParseFailure("qB tags invalid payload");
    od::document doc = std::move(iter.value());
    auto arr_res = doc.get_array();
    if (arr_res.error() != simdjson::SUCCESS) throw std::runtime_error("qB tags invalid payload");
    std::vector<std::string> out;
    for (auto el_res : arr_res.value()) {
        if (el_res.error() != simdjson::SUCCESS) continue;
        od::value tag = el_res.value();
        if (v_is_string(tag)) {
            const std::string raw = copy_string(tag);
            if (!raw.empty()) out.push_back(raw);
        }
    }
    return out;
}

AltSpeedLimits alt_speed_limits(std::string_view body) {
    std::string text(body);
    od::parser parser;
    auto iter = parser.iterate(text);
    if (iter.error() != simdjson::SUCCESS) throw ParseFailure("qB preferences invalid payload");
    od::document doc = std::move(iter.value());
    auto obj_res = doc.get_object();
    if (obj_res.error() != simdjson::SUCCESS) throw std::runtime_error("qB preferences invalid payload");
    const od::object prefs = obj_res.value();
    auto kib = [&](const char* key) -> std::int64_t {
        od::value v;
        if (!lookup_field(prefs, key, v) || !v_is_number(v)) return 0;
        const double bps = coerce_double(v, 0.0);
        // Guard non-finite / out-of-int64-range remote values before casting.
        constexpr double kMaxBytes =
            static_cast<double>(std::numeric_limits<std::int64_t>::max()) - 1024.0;
        if (!std::isfinite(bps) || bps <= 0.0) return 0;
        if (bps >= kMaxBytes) return std::numeric_limits<std::int64_t>::max() / 1024;
        return static_cast<std::int64_t>(bps) / 1024;
    };
    return AltSpeedLimits{kib("alt_up_limit"), kib("alt_dl_limit")};
}

std::optional<int> speed_limits_mode(std::string_view body) {
    const std::string text = trim_quotes(std::string(body));
    if (text.empty()) return std::nullopt;
    try {
        std::size_t pos = 0;
        const int value = std::stoi(text, &pos);
        if (pos != text.size() || (value != 0 && value != 1)) return std::nullopt;
        return value;
    } catch (...) {
        return std::nullopt;
    }
}

// Plain decimal body of a transfer limit endpoint (bytes/s, -1 = unlimited).
std::optional<std::int64_t> plain_limit_bytes(std::string_view body) {
    const std::string text = trim_quotes(std::string(body));
    if (text.empty()) return std::nullopt;
    try {
        std::size_t pos = 0;
        const long long value = std::stoll(text, &pos);
        if (pos != text.size()) return std::nullopt;
        return static_cast<std::int64_t>(value);
    } catch (...) {
        return std::nullopt;
    }
}

}  // namespace parse

QbClient::QbClient(contracts::QbConfigView config)
    : config_(std::move(config)), http_(config_.base_url) {}

std::string QbClient::extract_cookie(const std::map<std::string, std::string>& headers) {
    auto it = headers.find("set-cookie");
    if (it == headers.end()) return {};
    const std::string& raw = it->second;
    const auto sid_pos = raw.find("SID=");
    if (sid_pos == std::string::npos) return raw;
    const auto end = raw.find(';', sid_pos);
    return raw.substr(sid_pos, end == std::string::npos ? std::string::npos : end - sid_pos);
}

std::map<std::string, std::string> QbClient::auth_headers() const {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    if (!config_.api_key.empty()) return {{"Authorization", "Bearer " + config_.api_key}};
    if (!cookie_.empty()) return {{"Cookie", cookie_}};
    return {};
}

void QbClient::authenticate() {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    // 重连/重新登录路径：回收本线程缓存的旧客户端与连接槽，下一次请求重建。
    platform::HttpClient::clear_thread_cache();
    if (!config_.api_key.empty()) {
        authenticated_ = true;
        return;
    }
    std::map<std::string, std::string> form;
    form["username"] = config_.username;
    form["password"] = config_.password;
    const auto response = http_.post_form("/api/v2/auth/login", form);
    ++request_count_;
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB login failed: HTTP " + std::to_string(response.status)
                                                       : "qB login failed: " + response.error);
    }
    const auto cookie = extract_cookie(response.headers);
    const bool explicit_failure =
        response.body.find("Fails.") != std::string::npos ||
        response.body.find("fail") != std::string::npos;
    if (explicit_failure) {
        throw std::runtime_error("qB login failed: " + response.body);
    }
    if (cookie.empty()) {
        // qB 5.x with local auth bypass returns exactly 204 with an empty body:
        // only that response is accepted when both credentials are omitted.
        if (response.status == 204 && response.body.empty() && config_.username.empty() &&
            config_.password.empty()) {
            authenticated_ = true;
            return;
        }
        throw std::runtime_error("qB login failed: missing SID cookie");
    }
    cookie_ = cookie;
    authenticated_ = true;
}

void QbClient::ensure_authenticated() {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    if (!authenticated_ && config_.api_key.empty()) authenticate();
}

platform::HttpResponse QbClient::request_get(const std::string& path) {
    return http_.get(path, auth_headers());
}

platform::HttpResponse QbClient::request_post(const std::string& path, const std::map<std::string, std::string>& form) {
    return http_.post_form(path, form, auth_headers());
}

platform::HttpResponse QbClient::get_with_reauth(const std::string& path) {
    ensure_authenticated();
    auto response = request_get(path);
    ++request_count_;
    if (response.status == 401 || response.status == 403) {
        invalidate_version_cache();
        authenticate();
        response = request_get(path);
        ++request_count_;
    }
    return response;
}

void QbClient::post_write(const std::string& path, const std::map<std::string, std::string>& form,
                          const std::string& label) {
    ensure_authenticated();
    auto response = request_post(path, form);
    ++request_count_;
    if (response.status == 401 || response.status == 403) {
        invalidate_version_cache();
        authenticate();
        response = request_post(path, form);
        ++request_count_;
    }
    if (!response.ok()) throw http_request_error(response, label);
}

std::string QbClient::join_hashes(const std::vector<std::string>& hashes) {
    std::vector<std::string> clean;
    for (const auto& h : hashes) {
        if (!h.empty()) clean.push_back(h);
    }
    std::string joined;
    for (std::size_t i = 0; i < clean.size(); ++i) {
        if (i) joined += "|";
        joined += clean[i];
    }
    return joined;
}

std::string QbClient::webapi_version() {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    if (!cached_version_.empty()) return cached_version_;
    ensure_authenticated();
    auto response = request_get("/api/v2/app/webapiVersion");
    ++request_count_;
    ++version_request_count_;
    if (response.status == 401 || response.status == 403) {
        invalidate_version_cache();
        authenticate();
        response = request_get("/api/v2/app/webapiVersion");
        ++request_count_;
        ++version_request_count_;
    }
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB version failed: HTTP " + std::to_string(response.status)
                                                       : "qB version failed: " + response.error);
    }
    cached_version_ = trim_quotes(response.body);
    return cached_version_;
}

void QbClient::invalidate_version_cache() {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    cached_version_.clear();
    authenticated_ = false;
    cookie_.clear();
}

void QbClient::invalidate_torrent_cache(const contracts::TorrentId& id) {
    std::lock_guard<std::mutex> lock(cache_mutex_);
    files_cache_.erase(id);
    trackers_cache_.erase(id);
}

contracts::SyncResult QbClient::sync_maindata(std::int64_t rid, bool full_update) {
    ensure_authenticated();
    // Golden request shape: POST /api/v2/sync/maindata form rid=N (qB returns full when rid=0).
    std::map<std::string, std::string> form{{"rid", std::to_string(rid)}};
    auto response = request_post("/api/v2/sync/maindata", form);
    ++request_count_;
    if (response.status == 401 || response.status == 403) {
        invalidate_version_cache();
        authenticate();
        response = request_post("/api/v2/sync/maindata", form);
        ++request_count_;
    }
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB sync failed: HTTP " + std::to_string(response.status)
                                                       : "qB sync failed: " + response.error);
    }
    contracts::SyncResult result = parse::sync_maindata(response.body, full_update);
    if (!result.server_state_json.empty()) {
        // Python TorrentStore.apply_sync merges incremental server_state keys,
        // never drops keys omitted from a delta.  An unparseable payload leaves
        // the previous truth untouched rather than fabricating state.
        try {
            contracts::WebJson patch = contracts::WebJson::parse(result.server_state_json);
            std::lock_guard<std::recursive_mutex> lock(mutex_);
            if (patch.is_object() && server_state_.is_object()) {
                for (auto it = patch.begin(); it != patch.end(); ++it) {
                    server_state_[it.key()] = it.value();
                }
            } else if (patch.is_object()) {
                server_state_ = std::move(patch);
            }
        } catch (const std::exception&) {
        }
    }
    return result;
}

contracts::WebJson QbClient::server_state() const {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    return server_state_;
}

std::vector<contracts::TorrentFile> QbClient::torrents_files(const contracts::TorrentId& id) {
    if (id.empty()) return {};
    {
        std::lock_guard<std::mutex> lock(cache_mutex_);
        const auto it = files_cache_.find(id);
        if (it != files_cache_.end()) return it->second;
    }
    auto response = get_with_reauth("/api/v2/torrents/files?hash=" + url_query_encode(id));
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB files failed: HTTP " + std::to_string(response.status)
                                                       : "qB files failed: " + response.error);
    }
    std::vector<contracts::TorrentFile> files = parse::torrents_files(response.body);
    {
        std::lock_guard<std::mutex> lock(cache_mutex_);
        files_cache_[id] = files;
    }
    return files;
}

std::vector<contracts::TrackerEntry> QbClient::torrents_trackers(const contracts::TorrentId& id) {
    if (id.empty()) return {};
    {
        std::lock_guard<std::mutex> lock(cache_mutex_);
        const auto it = trackers_cache_.find(id);
        if (it != trackers_cache_.end()) return it->second;
    }
    auto response = get_with_reauth("/api/v2/torrents/trackers?hash=" + url_query_encode(id));
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB trackers failed: HTTP " + std::to_string(response.status)
                                                       : "qB trackers failed: " + response.error);
    }
    std::vector<contracts::TrackerEntry> entries = parse::torrents_trackers(response.body);
    {
        std::lock_guard<std::mutex> lock(cache_mutex_);
        trackers_cache_[id] = entries;
    }
    return entries;
}

std::vector<contracts::Torrent> QbClient::torrents_info() {
    auto response = get_with_reauth("/api/v2/torrents/info");
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB torrents_info failed: HTTP " + std::to_string(response.status)
                                                       : "qB torrents_info failed: " + response.error);
    }
    return parse::torrents_info(response.body);
}

std::optional<bool> QbClient::torrent_present(const contracts::TorrentId& id) {
    if (id.empty()) return std::nullopt;
    std::vector<contracts::Torrent> listed;
    try {
        auto response = get_with_reauth("/api/v2/torrents/info?hashes=" + url_query_encode(id));
        if (!response.ok()) return std::nullopt;
        listed = parse::torrents_info(response.body);
    } catch (...) {
        return std::nullopt;
    }
    for (const auto& t : listed) {
        if (t.id == id || t.hash_v1 == id || t.hash_v2 == id) return true;
    }
    return false;
}

std::vector<std::uint8_t> QbClient::export_torrent(const contracts::TorrentId& id) {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    const std::string path = "/api/v2/torrents/export?hashes=" + url_query_encode(id);
    auto response = get_with_reauth(path);
    if (!response.ok()) throw http_request_error(response, "qB export torrent");

    return {response.body.begin(), response.body.end()};
}

contracts::WebJson QbClient::torrents_files_json(const contracts::TorrentId& id) {
    auto response = get_with_reauth("/api/v2/torrents/files?hash=" + url_query_encode(id));
    if (!response.ok()) throw http_request_error(response, "qB files");
    try {
        return contracts::WebJson::parse(response.body);
    } catch (const std::exception&) {
        throw std::runtime_error("qB files: invalid JSON response");
    }
}

contracts::WebJson QbClient::torrents_trackers_json(const contracts::TorrentId& id) {
    auto response = get_with_reauth("/api/v2/torrents/trackers?hash=" + url_query_encode(id));
    if (!response.ok()) throw http_request_error(response, "qB trackers");
    try {
        return contracts::WebJson::parse(response.body);
    } catch (const std::exception&) {
        throw std::runtime_error("qB trackers: invalid JSON response");
    }
}

contracts::WebJson QbClient::app_preferences_json() {
    auto response = get_with_reauth("/api/v2/app/preferences");
    if (!response.ok()) throw http_request_error(response, "qB app preferences");
    try {
        return contracts::WebJson::parse(response.body);
    } catch (const std::exception&) {
        throw std::runtime_error("qB app preferences: invalid JSON response");
    }
}

contracts::WebJson QbClient::sync_torrent_peers(const contracts::TorrentId& id) {
    auto response = get_with_reauth("/api/v2/sync/torrentPeers?hash=" + url_query_encode(id));
    if (!response.ok()) throw http_request_error(response, "qB torrentPeers");
    try {
        return contracts::WebJson::parse(response.body);
    } catch (const std::exception&) {
        throw std::runtime_error("qB torrentPeers: invalid JSON response");
    }
}

void QbClient::add_torrent_file(const std::vector<std::uint8_t>& torrent_bytes,
                               const std::map<std::string, std::string>& fields,
                               bool skip_check) {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    ensure_authenticated();
    std::map<std::string, std::string> form = fields;
    form["is_skip_checking"] = skip_check ? "true" : "false";
    const std::string file_name = "source.torrent";
    auto response = http_.post_multipart("/api/v2/torrents/add", form, "torrents", file_name,
                                         "application/x-bittorrent", torrent_bytes,
                                         auth_headers());
    ++request_count_;
    if (response.status == 401 || response.status == 403) {
        invalidate_version_cache();
        authenticate();
        response = http_.post_multipart("/api/v2/torrents/add", form, "torrents", file_name,
                                        "application/x-bittorrent", torrent_bytes,
                                        auth_headers());
        ++request_count_;
    }
    if (!response.ok()) throw http_request_error(response, "qB add torrent");

    // qB returns HTTP 200 with "Fails." when the torrent bytes are rejected.
    if (response.body.find("Fails.") != std::string::npos) {
        throw std::runtime_error("qB add torrent rejected: " + response.body);
    }
}

void QbClient::set_super_seeding(const std::vector<std::string>& hashes, bool enabled) {
    post_write("/api/v2/torrents/setSuperSeeding",
               {{"hashes", join_hashes(hashes)}, {"value", enabled ? "true" : "false"}},
               "setSuperSeeding");
}

void QbClient::prefetch_details(const std::vector<contracts::TorrentId>& ids) {
    if (ids.empty()) return;
    const std::size_t task_count = ids.size() * 2;
    platform::IoPool pool(std::min<std::size_t>(2, task_count), task_count);
    std::mutex done_mutex;
    std::condition_variable done_cv;
    std::size_t remaining = task_count;
    auto finish = [&] {
        std::lock_guard<std::mutex> lock(done_mutex);
        --remaining;
        done_cv.notify_all();
    };
    for (const auto& id : ids) {
        if (!pool.submit([this, id, &finish] {
                try {
                    (void)torrents_files(id);
                } catch (...) {
                }
                finish();
            })) {
            finish();
        }
        if (!pool.submit([this, id, &finish] {
                try {
                    (void)torrents_trackers(id);
                } catch (...) {
                }
                finish();
            })) {
            finish();
        }
    }
    {
        std::unique_lock<std::mutex> lock(done_mutex);
        done_cv.wait(lock, [&] { return remaining == 0; });
    }
    pool.shutdown();
}

void QbClient::add_tags(const std::vector<std::string>& hashes, const std::vector<std::string>& tags) {
    std::vector<std::string> clean_hashes;
    for (const auto& h : hashes) {
        if (!h.empty()) clean_hashes.push_back(h);
    }
    std::vector<std::string> clean_tags;
    for (const auto& t : tags) {
        const std::string trimmed = trim_quotes(t);
        if (!trimmed.empty()) clean_tags.push_back(trimmed);
    }
    if (clean_hashes.empty() || clean_tags.empty()) return;
    std::string tag_join;
    for (std::size_t i = 0; i < clean_tags.size(); ++i) {
        if (i) tag_join += ",";
        tag_join += clean_tags[i];
    }
    // qB addTags batches at 200 hashes per request (ARCHITECTURE W5).
    for (std::size_t start = 0; start < clean_hashes.size(); start += 200) {
        std::string batch;
        const auto end = std::min(clean_hashes.size(), start + 200);
        for (std::size_t i = start; i < end; ++i) {
            if (!batch.empty()) batch += "|";
            batch += clean_hashes[i];
        }
        post_write("/api/v2/torrents/addTags", {{"hashes", batch}, {"tags", tag_join}}, "qB addTags");
    }
}

void QbClient::remove_tags(const std::vector<std::string>& hashes, const std::vector<std::string>& tags) {
    std::vector<std::string> clean_hashes;
    for (const auto& h : hashes) {
        if (!h.empty()) clean_hashes.push_back(h);
    }
    std::vector<std::string> clean_tags;
    for (const auto& t : tags) {
        const std::string trimmed = trim_quotes(t);
        if (!trimmed.empty()) clean_tags.push_back(trimmed);
    }
    if (clean_hashes.empty() || clean_tags.empty()) return;
    std::string tag_join;
    for (std::size_t i = 0; i < clean_tags.size(); ++i) {
        if (i) tag_join += ",";
        tag_join += clean_tags[i];
    }
    for (std::size_t start = 0; start < clean_hashes.size(); start += 200) {
        std::string batch;
        const auto end = std::min(clean_hashes.size(), start + 200);
        for (std::size_t i = start; i < end; ++i) {
            if (!batch.empty()) batch += "|";
            batch += clean_hashes[i];
        }
        post_write("/api/v2/torrents/removeTags", {{"hashes", batch}, {"tags", tag_join}}, "qB removeTags");
    }
}

void QbClient::delete_tags(const std::vector<std::string>& tags) {
    std::string tag_join;
    for (const auto& t : tags) {
        const std::string trimmed = trim_quotes(t);
        if (trimmed.empty()) continue;
        if (!tag_join.empty()) tag_join += ",";
        tag_join += trimmed;
    }
    if (tag_join.empty()) return;
    post_write("/api/v2/torrents/deleteTags", {{"tags", tag_join}}, "qB deleteTags");
}

void QbClient::create_category(const std::string& category, const std::string& save_path) {
    if (category.empty()) return;
    std::map<std::string, std::string> form{{"category", category}};
    if (!save_path.empty()) form["save_path"] = save_path;
    post_write("/api/v2/torrents/createCategory", form, "qB createCategory");
}

void QbClient::edit_category(const std::string& name, const std::string& save_path) {
    if (name.empty()) return;
    post_write("/api/v2/torrents/editCategory",
               {{"category", name}, {"save_path", save_path}}, "qB editCategory");
}

void QbClient::remove_categories(const std::vector<std::string>& names) {
    std::string joined;
    for (const auto& name : names) {
        if (name.empty()) continue;
        if (!joined.empty()) joined += "\n";
        joined += name;
    }
    if (joined.empty()) return;
    post_write("/api/v2/torrents/removeCategories", {{"categories", joined}},
               "qB removeCategories");
}

void QbClient::create_tags(const std::vector<std::string>& tags) {
    std::string joined;
    for (const auto& tag : tags) {
        if (tag.empty()) continue;
        if (!joined.empty()) joined += ",";
        joined += tag;
    }
    if (joined.empty()) return;
    post_write("/api/v2/torrents/createTags", {{"tags", joined}}, "qB createTags");
}

void QbClient::set_category(const std::vector<std::string>& hashes, const std::string& category) {
    const std::string joined = join_hashes(hashes);
    if (joined.empty()) return;
    post_write("/api/v2/torrents/setCategory", {{"hashes", joined}, {"category", category}}, "qB setCategory");
}

void QbClient::pause_torrents(const std::vector<std::string>& hashes) {
    const std::string joined = join_hashes(hashes);
    if (joined.empty()) return;
    // qB 5.x Web API endpoint for pausing is /torrents/stop (golden write_sequence confirms).
    post_write("/api/v2/torrents/stop", {{"hashes", joined}}, "qB stop");
}

void QbClient::resume_torrents(const std::vector<std::string>& hashes) {
    const std::string joined = join_hashes(hashes);
    if (joined.empty()) return;
    post_write("/api/v2/torrents/start", {{"hashes", joined}}, "qB start");
}

void QbClient::set_location(const std::vector<std::string>& hashes, const std::string& location) {
    const std::string joined = join_hashes(hashes);
    if (joined.empty() || location.empty()) return;
    post_write("/api/v2/torrents/setLocation", {{"hashes", joined}, {"location", location}}, "qB setLocation");
}

void QbClient::delete_torrents(const std::vector<std::string>& hashes, bool delete_files) {
    std::vector<std::string> clean_hashes;
    for (const auto& h : hashes) {
        if (!h.empty()) clean_hashes.push_back(h);
    }
    if (clean_hashes.empty()) return;
    const std::string joined = join_hashes(clean_hashes);
    // Python/golden form encoding uses capitalized booleans ("True"/"False").
    post_write("/api/v2/torrents/delete",
               {{"hashes", joined}, {"deleteFiles", delete_files ? "True" : "False"}}, "qB delete");
    for (const auto& h : clean_hashes) invalidate_torrent_cache(h);
}

void QbClient::set_download_limit(const std::vector<std::string>& hashes,
                                 std::int64_t bytes_per_second) {
    std::vector<std::string> clean_hashes;
    for (const auto& h : hashes) {
        if (!h.empty()) clean_hashes.push_back(h);
    }
    if (clean_hashes.empty()) return;
    const std::string joined = join_hashes(clean_hashes);
    const std::int64_t limit = bytes_per_second < 0 ? 0 : bytes_per_second;
    post_write("/api/v2/torrents/setDownloadLimit",
               {{"hashes", joined}, {"limit", std::to_string(limit)}},
               "qB set torrent download limit");
    for (const auto& h : clean_hashes) invalidate_torrent_cache(h);
}

std::optional<contracts::GlobalSpeedLimits> QbClient::global_speed_limits() {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    auto response = get_with_reauth("/api/v2/transfer/info");
    ++request_count_;
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty()
                                     ? "qB transfer info failed: HTTP " +
                                           std::to_string(response.status)
                                     : "qB transfer info failed: " + response.error);
    }

    return parse::transfer_info(response.body);
}

void QbClient::set_global_speed_limits(std::optional<int> upload_kib_per_second,
                                       std::optional<int> download_kib_per_second) {
    if (upload_kib_per_second.has_value()) {
        const std::int64_t bytes = *upload_kib_per_second <= 0
                                       ? 0
                                       : static_cast<std::int64_t>(*upload_kib_per_second) * 1024;
        post_write("/api/v2/transfer/setUploadLimit", {{"limit", std::to_string(bytes)}},
                   "qB setUploadLimit");
    }
    if (download_kib_per_second.has_value()) {
        const std::int64_t bytes = *download_kib_per_second <= 0
                                       ? 0
                                       : static_cast<std::int64_t>(*download_kib_per_second) * 1024;
        post_write("/api/v2/transfer/setDownloadLimit", {{"limit", std::to_string(bytes)}},
                   "qB setDownloadLimit");
    }
}

std::map<std::string, std::string> QbClient::categories() {
    auto response = get_with_reauth("/api/v2/torrents/categories");
    if (!response.ok()) throw http_request_error(response, "qB categories");
    return parse::categories(response.body);
}

std::vector<std::string> QbClient::tags() {
    auto response = get_with_reauth("/api/v2/torrents/tags");
    if (!response.ok()) throw http_request_error(response, "qB tags");
    return parse::tags(response.body);
}

std::optional<int> QbClient::speed_limits_mode() {
    auto response = get_with_reauth("/api/v2/transfer/speedLimitsMode");
    if (!response.ok()) throw http_request_error(response, "qB speedLimitsMode");
    return parse::speed_limits_mode(response.body);
}

std::optional<AltSpeedLimits> QbClient::alt_speed_limits() {
    auto response = get_with_reauth("/api/v2/app/preferences");
    if (!response.ok()) throw http_request_error(response, "qB app preferences");
    return parse::alt_speed_limits(response.body);
}

std::optional<std::pair<std::int64_t, std::int64_t>>
QbClient::global_speed_limits_kib() {
    const auto up = get_with_reauth("/api/v2/transfer/uploadLimit");
    if (!up.ok()) throw http_request_error(up, "qB uploadLimit");
    const auto down = get_with_reauth("/api/v2/transfer/downloadLimit");
    if (!down.ok()) throw http_request_error(down, "qB downloadLimit");
    const auto up_bytes = parse::plain_limit_bytes(up.body);
    const auto down_bytes = parse::plain_limit_bytes(down.body);
    if (!up_bytes || !down_bytes) return std::nullopt;
    const auto to_kib = [](std::int64_t bytes) -> std::int64_t {
        return bytes <= 0 ? 0 : bytes / 1024;
    };
    return std::make_pair(to_kib(*up_bytes), to_kib(*down_bytes));
}

void QbClient::reannounce(const std::vector<std::string>& hashes) {
    const std::string joined = join_hashes(hashes);
    if (joined.empty()) return;
    post_write("/api/v2/torrents/reannounce", {{"hashes", joined}}, "qB reannounce");
}

void QbClient::recheck(const std::vector<std::string>& hashes) {
    const std::string joined = join_hashes(hashes);
    if (joined.empty()) return;
    post_write("/api/v2/torrents/recheck", {{"hashes", joined}}, "qB recheck");
}

void QbClient::set_upload_limit(const std::vector<std::string>& hashes,
                                std::int64_t bytes_per_second) {
    std::vector<std::string> clean_hashes;
    for (const auto& h : hashes) {
        if (!h.empty()) clean_hashes.push_back(h);
    }
    if (clean_hashes.empty()) return;
    const std::int64_t limit = bytes_per_second < 0 ? 0 : bytes_per_second;
    post_write("/api/v2/torrents/setUploadLimit",
               {{"hashes", join_hashes(clean_hashes)}, {"limit", std::to_string(limit)}},
               "qB set torrent upload limit");
    for (const auto& h : clean_hashes) invalidate_torrent_cache(h);
}

void QbClient::rename(const std::string& hash, const std::string& name) {
    if (hash.empty() || name.empty()) return;
    post_write("/api/v2/torrents/rename", {{"hash", hash}, {"name", name}}, "qB rename");
}

void QbClient::queue(const std::vector<std::string>& hashes, const std::string& action) {
    static const std::map<std::string, std::string> kPaths = {
        {"top", "/api/v2/torrents/topPrio"},
        {"up", "/api/v2/torrents/increasePrio"},
        {"down", "/api/v2/torrents/decreasePrio"},
        {"bottom", "/api/v2/torrents/bottomPrio"}};
    const auto it = kPaths.find(action);
    if (it == kPaths.end()) throw std::invalid_argument("未知队列动作: " + action);
    const std::string joined = join_hashes(hashes);
    if (joined.empty()) return;
    post_write(it->second, {{"hashes", joined}}, "qB " + action + " priority");
}

void QbClient::toggle_force_start(const std::vector<std::string>& hashes, bool enabled) {
    const std::string joined = join_hashes(hashes);
    if (joined.empty()) return;
    post_write("/api/v2/torrents/setForceStart",
               {{"hashes", joined}, {"value", enabled ? "true" : "false"}},
               "qB setForceStart");
}

void QbClient::set_auto_tmm(const std::vector<std::string>& hashes, bool enabled) {
    const std::string joined = join_hashes(hashes);
    if (joined.empty()) return;
    post_write("/api/v2/torrents/setAutoManagement",
               {{"hashes", joined}, {"enable", enabled ? "true" : "false"}},
               "qB setAutoManagement");
}

void QbClient::add_trackers(const std::string& hash, const std::vector<std::string>& urls) {
    if (hash.empty() || urls.empty()) return;
    std::string joined;
    for (const auto& url : urls) {
        if (url.empty()) continue;
        if (!joined.empty()) joined += "\n";
        joined += url;
    }
    if (joined.empty()) return;
    post_write("/api/v2/torrents/addTrackers", {{"hash", hash}, {"urls", joined}}, "qB addTrackers");
    invalidate_torrent_cache(hash);
}

void QbClient::remove_trackers(const std::string& hash, const std::vector<std::string>& urls) {
    if (hash.empty() || urls.empty()) return;
    std::string joined;
    for (const auto& url : urls) {
        if (url.empty()) continue;
        if (!joined.empty()) joined += "|";
        joined += url;
    }
    if (joined.empty()) return;
    post_write("/api/v2/torrents/removeTrackers", {{"hash", hash}, {"urls", joined}},
               "qB removeTrackers");
    invalidate_torrent_cache(hash);
}

void QbClient::file_priority(const std::string& hash, const std::vector<int>& indices, int priority) {
    if (hash.empty() || indices.empty()) return;
    std::string joined;
    for (int index : indices) {
        if (!joined.empty()) joined += "|";
        joined += std::to_string(index);
    }
    post_write("/api/v2/torrents/filePrio",
               {{"hash", hash}, {"id", joined}, {"priority", std::to_string(priority)}},
               "qB filePrio");
    invalidate_torrent_cache(hash);
}

void QbClient::rename_file(const std::string& hash, const std::string& old_path,
                           const std::string& new_path) {
    if (hash.empty() || old_path.empty() || new_path.empty()) return;
    post_write("/api/v2/torrents/renameFile",
               {{"hash", hash}, {"oldPath", old_path}, {"newPath", new_path}},
               "qB renameFile");
    invalidate_torrent_cache(hash);
}

void QbClient::rename_folder(const std::string& hash, const std::string& old_path,
                             const std::string& new_path) {
    if (hash.empty() || old_path.empty() || new_path.empty()) return;
    post_write("/api/v2/torrents/renameFolder",
               {{"hash", hash}, {"oldPath", old_path}, {"newPath", new_path}},
               "qB renameFolder");
    invalidate_torrent_cache(hash);
}

void QbClient::set_share_limits(const std::vector<std::string>& hashes, double ratio_limit,
                                std::int64_t seeding_time_limit,
                                std::int64_t inactive_seeding_time_limit,
                                const std::string& share_limits_mode,
                                const std::string& share_limit_action) {
    const std::string joined = join_hashes(hashes);
    if (joined.empty()) return;
    post_write("/api/v2/torrents/setShareLimits",
               {{"hashes", joined},
                {"ratioLimit", contracts::WebJson(ratio_limit).dump()},
                {"seedingTimeLimit", std::to_string(seeding_time_limit)},
                {"inactiveSeedingTimeLimit", std::to_string(inactive_seeding_time_limit)},
                {"shareLimitsMode", share_limits_mode},
                {"shareLimitAction", share_limit_action}},
               "qB setShareLimits");
}

void QbClient::toggle_alt_speed() {
    post_write("/api/v2/transfer/toggleSpeedLimitsMode", {}, "qB toggleSpeedLimitsMode");
}

void QbClient::set_alt_speed_limits(std::optional<int> upload_kib,
                                    std::optional<int> download_kib) {
    contracts::WebJson prefs = contracts::WebJson::object();
    if (upload_kib.has_value()) {
        prefs["alt_up_limit"] = *upload_kib <= 0
                                    ? 0
                                    : static_cast<std::int64_t>(*upload_kib) * 1024;
    }
    if (download_kib.has_value()) {
        prefs["alt_dl_limit"] = *download_kib <= 0
                                    ? 0
                                    : static_cast<std::int64_t>(*download_kib) * 1024;
    }
    if (prefs.empty()) return;
    post_write("/api/v2/app/setPreferences", {{"json", prefs.dump()}}, "qB setPreferences");
}

void QbClient::app_shutdown() {
    post_write("/api/v2/app/shutdown", {}, "qB shutdown");
}

}  // namespace auto_qb::qb_client