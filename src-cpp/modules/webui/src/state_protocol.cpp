#include "auto_qb/webui/state_protocol.hpp"

#include "state_redaction.hpp"

#include <algorithm>
#include <array>
#include <cctype>
#include <charconv>
#include <cstdint>
#include <cstring>
#include <functional>
#include <limits>
#include <stdexcept>
#include <string_view>
#include <utility>

namespace auto_qb::webui {
namespace {

using contracts::WebJson;

constexpr std::size_t kStateCacheMaxGenerations = 300;
constexpr std::size_t kMaxViewLength = 64;
constexpr std::size_t kMaxRidLength = 32;

std::string lower_copy(std::string value) {
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char ch) { return static_cast<char>(std::tolower(ch)); });
    return value;
}

const WebJson& empty_array() {
    static const WebJson value = WebJson::array();
    return value;
}

WebJson normalized_shows(const WebJson& snapshot) {
    WebJson shows;
    if (snapshot.contains("shows") && snapshot.at("shows").is_object()) {
        shows = snapshot.at("shows");
    } else if (snapshot.contains("shows") && snapshot.at("shows").is_array()) {
        shows["list"] = snapshot.at("shows");
    } else {
        shows = WebJson::object();
    }
    if (!shows.contains("list") || !shows.at("list").is_array()) {
        shows["list"] = WebJson::array();
    }
    if (!shows.contains("unrecognized") ||
        !shows.at("unrecognized").is_array()) {
        shows["unrecognized"] = WebJson::array();
    }
    return shows;
}

// The rule itself lives in state_redaction.hpp so the DOM path and the direct
// writer (state_body_writer.cpp) mask the same bytes.
void redact_node(WebJson& node) {
    if (node.is_object()) {
        for (auto it = node.begin(); it != node.end(); ++it) {
            if (it->is_string()) {
                std::string masked;
                const std::string& value = it->get_ref<const std::string&>();
                const std::string_view result =
                    state_redaction::mask_member(it.key(), value, masked);
                if (result.data() != value.data()) *it = masked;
            } else {
                redact_node(*it);
            }
        }
    } else if (node.is_array()) {
        for (auto& item : node) redact_node(item);
    }
}

}  // namespace

bool parse_int64(const std::string& text, std::int64_t& value) {
    if (text.empty() || text.size() > kMaxRidLength) return false;
    std::size_t begin = 0;
    if (text[0] == '+' || text[0] == '-') begin = 1;
    if (begin >= text.size()) return false;
    for (std::size_t i = begin; i < text.size(); ++i) {
        if (text[i] < '0' || text[i] > '9') return false;
    }
    // std::from_chars accepts a leading '-' but rejects '+'.  Keep '-' in the
    // parsed range so the sign is preserved and INT64_MIN is range-checked;
    // strip '+' so Python's int("+1") spelling stays equivalent to "1".
    const char* first = text[0] == '-' ? text.data() : text.data() + begin;
    const char* last = text.data() + text.size();
    auto [ptr, ec] = std::from_chars(first, last, value, 10);
    return ec == std::errc() && ptr == last;
}

StateQuery parse_state_query(
    const std::map<std::string, std::string>& query) {
    StateQuery result;

    if (const auto it = query.find("rid"); it != query.end()) {
        std::int64_t parsed = 0;
        if (!parse_int64(it->second, parsed)) {
            result.valid = false;
            result.http_status = 422;
            result.error_code = "invalid_rid";
            result.error_message = "rid 必须是合法整数";
            return result;
        }
        result.rid = parsed;
    }

    if (const auto it = query.find("view"); it != query.end()) {
        result.view = it->second;
        if (result.view.size() > kMaxViewLength) {
            result.valid = false;
            result.http_status = 422;
            result.error_code = "invalid_view";
            result.error_message = "view 参数过长";
            return result;
        }
        if (!result.view.empty() && result.view != "group" &&
            result.view != "torrent" && result.view != "show") {
            // Python conservatively treats unknown views as "all arrays".
            // The current C++ contract explicitly rejects invalid enum values.
            result.valid = false;
            result.http_status = 400;
            result.error_code = "invalid_state_view";
            result.error_message =
                "view 仅支持 group、torrent、show 或空值";
            return result;
        }
    }

    if (const auto it = query.find("delta"); it != query.end()) {
        const std::string value = lower_copy(it->second);
        if (value != "0" && value != "1" && value != "true" &&
            value != "false") {
            result.valid = false;
            result.http_status = 422;
            result.error_code = "invalid_delta";
            result.error_message = "delta 仅支持 0、1、true 或 false";
            return result;
        }
    }

    return result;
}

bool accepts_gzip(const std::string& header) {
    bool allowed = false;
    bool denied = false;
    std::size_t start = 0;
    while (start <= header.size()) {
        const std::size_t comma = header.find(',', start);
        std::string item = header.substr(
            start, comma == std::string::npos ? std::string::npos
                                             : comma - start);
        const std::size_t semicolon = item.find(';');
        std::string coding = lower_copy(item.substr(
            0, semicolon == std::string::npos ? item.size() : semicolon));
        coding.erase(
            std::remove_if(coding.begin(), coding.end(),
                            [](unsigned char ch) { return std::isspace(ch); }),
            coding.end());
        if (coding == "gzip") {
            bool has_q = false;
            double q = 1.0;
            if (semicolon != std::string::npos) {
                std::size_t param_start = semicolon + 1;
                while (param_start < item.size()) {
                    const std::size_t next = item.find(';', param_start);
                    std::string param = item.substr(
                        param_start,
                        next == std::string::npos ? std::string::npos
                                                  : next - param_start);
                    const std::size_t equal = param.find('=');
                    if (equal != std::string::npos) {
                        std::string name = lower_copy(param.substr(0, equal));
                        std::string value = param.substr(equal + 1);
                        name.erase(std::remove_if(
                                       name.begin(), name.end(),
                                       [](unsigned char ch) {
                                           return std::isspace(ch);
                                       }),
                                   name.end());
                        if (name == "q") {
                            has_q = true;
                            value.erase(std::remove_if(
                                            value.begin(), value.end(),
                                            [](unsigned char ch) {
                                                return std::isspace(ch) ||
                                                       ch == '"';
                                            }),
                                        value.end());
                            try {
                                std::size_t used = 0;
                                q = std::stod(value, &used);
                                if (used != value.size()) throw std::exception();
                            } catch (...) {
                                denied = true;
                                q = 0.0;
                            }
                        }
                    }
                    if (next == std::string::npos) break;
                    param_start = next + 1;
                }
            }
            if (!has_q || (q > 0.0 && q <= 1.0)) {
                if (!denied) allowed = true;
            } else {
                denied = true;
            }
        }
        if (comma == std::string::npos) break;
        start = comma + 1;
    }
    return allowed && !denied;
}

namespace {

// CRC-32 (IEEE 802.3, reflected) lookup table, built at compile time:
// gzip_store now runs outside state_mutex_ (lazy gzip, batch 2), so the
// table must not have a lazy runtime initializer (review F3).
constexpr std::array<std::uint32_t, 256> make_crc32_table() {
    std::array<std::uint32_t, 256> table{};
    for (std::uint32_t i = 0; i < 256; ++i) {
        std::uint32_t crc = i;
        for (int bit = 0; bit < 8; ++bit) {
            crc = (crc & 1U) ? (0xEDB88320U ^ (crc >> 1)) : (crc >> 1);
        }
        table[i] = crc;
    }
    return table;
}

constexpr std::array<std::uint32_t, 256> kCRC32Table = make_crc32_table();

std::uint32_t crc32(const std::string& data) {
    std::uint32_t crc = 0xFFFFFFFFU;
    for (unsigned char byte : data) {
        crc = kCRC32Table[(crc ^ byte) & 0xFFU] ^ (crc >> 8);
    }
    return crc ^ 0xFFFFFFFFU;
}

void append_u16_le(std::string& out, std::uint16_t value) {
    out.push_back(static_cast<char>(value & 0xFFU));
    out.push_back(static_cast<char>((value >> 8) & 0xFFU));
}

void append_u32_le(std::string& out, std::uint32_t value) {
    out.push_back(static_cast<char>(value & 0xFFU));
    out.push_back(static_cast<char>((value >> 8) & 0xFFU));
    out.push_back(static_cast<char>((value >> 16) & 0xFFU));
    out.push_back(static_cast<char>((value >> 24) & 0xFFU));
}

}  // namespace

std::string gzip_store(const std::string& input) {
    std::string output;
    output.reserve(input.size() + input.size() / 65535 * 5 + 18);
    output.append({static_cast<char>(0x1F), static_cast<char>(0x8B),
                   static_cast<char>(0x08), static_cast<char>(0x00),
                   static_cast<char>(0x00), static_cast<char>(0x00),
                   static_cast<char>(0x00), static_cast<char>(0x00),
                   static_cast<char>(0x02), static_cast<char>(0x03)});

    std::size_t offset = 0;
    do {
        const std::size_t block_size =
            std::min<std::size_t>(65535, input.size() - offset);
        const bool final_block = offset + block_size == input.size();
        output.push_back(final_block ? 0x01 : 0x00);
        append_u16_le(output, static_cast<std::uint16_t>(block_size));
        append_u16_le(output,
                      static_cast<std::uint16_t>(~block_size));
        output.append(input.data() + offset, block_size);
        offset += block_size;
    } while (offset < input.size());

    append_u32_le(output, crc32(input));
    append_u32_le(output, static_cast<std::uint32_t>(input.size()));
    return output;
}

std::string fnv1a_64_hex(const std::string& input) {
    std::uint64_t hash = 0xcbf29ce484222325ULL;
    for (unsigned char byte : input) {
        hash ^= byte;
        hash *= 0x100000001b3ULL;
    }
    static const char* digits = "0123456789abcdef";
    std::string result(16, '0');
    for (int i = 15; i >= 0; --i) {
        result[i] = digits[hash & 0xFU];
        hash >>= 4;
    }
    return result;
}

namespace {

// Shared snapshot status segment: connected/paused/torrents/groups/version/
// traffic/search_rev.  Neither the /api/state-only `server` nor `totals`
// extensions are attached here; the callers add them as needed.
WebJson build_shared_status(const WebJson& snapshot,
                           const std::string& application_version) {
    WebJson status;
    if (snapshot.contains("status") && snapshot.at("status").is_object()) {
        status = snapshot.at("status");
    } else {
        status = snapshot;
    }

    if (!status.contains("connected")) status["connected"] = false;
    // issue 1038 P1: paused 形状对齐 Python bool；缺省或非布尔（旧计数/字符串残留）一律落 false。
    if (!status.contains("paused") || !status.at("paused").is_boolean()) {
        status["paused"] = false;
    }
    if (!status.contains("version") || !status.at("version").is_string()) {
        status["version"] = application_version;
    }
    if (!status.contains("traffic") ||
        !status.at("traffic").is_object()) {
        status["traffic"] = WebJson::object();
    } else if (status.at("traffic").contains("history")) {
        status["traffic"].erase("history");
    }
    if (!status.contains("search_rev") ||
        !status.at("search_rev").is_number_integer()) {
        status["search_rev"] = 0;
    }

    if (!status.contains("groups") ||
        !status.at("groups").is_number_integer()) {
        if (snapshot.contains("groups") &&
            snapshot.at("groups").is_array()) {
            status["groups"] =
                static_cast<int>(snapshot.at("groups").size());
        } else if (status.contains("groups") &&
                   status.at("groups").is_array()) {
            status["groups"] =
                static_cast<int>(status.at("groups").size());
        } else {
            status["groups"] = 0;
        }
    }
    if ((!status.contains("torrents") ||
         !status.at("torrents").is_number_integer()) &&
        snapshot.contains("torrents") &&
        snapshot.at("torrents").is_array()) {
        status["torrents"] =
            static_cast<int>(snapshot.at("torrents").size());
    }
    return status;
}

}  // namespace

WebJson build_state_status(const WebJson& snapshot,
                           const std::string& application_version) {
    WebJson status = build_shared_status(snapshot, application_version);

    if (snapshot.contains("server") && snapshot.at("server").is_object()) {
        status["server"] = snapshot.at("server");
    } else if (!status.contains("server")) {
        status["server"] = nullptr;
    }
    if (snapshot.contains("totals") && snapshot.at("totals").is_object()) {
        status["totals"] = snapshot.at("totals");
    } else if (!status.contains("totals") ||
               !status.at("totals").is_object()) {
        status["totals"] = WebJson::object();
    }
    return status;
}

WebJson build_status_payload(const WebJson& snapshot,
                             const std::string& application_version) {
    WebJson status = build_shared_status(snapshot, application_version);
    // /api/status 顶层不回传 state-only 的 server/totals（B1）；若快照兜底把
    // 整棵 snapshot 当成 status 带了进来，显式剥掉这两个扩展段。
    status.erase("server");
    status.erase("totals");
    return status;
}

void redact_state_secrets(WebJson& node) {
    redact_node(node);
}

contracts::WebJson build_state_response(
    const WebJson& snapshot,
    const WebJson& group_state,
    const std::string& application_version) {
    WebJson response = snapshot;
    response["status"] = build_state_status(snapshot, application_version);
    for (const char* domain_key : {"groups", "torrents", "singles", "shows"}) {
        response.erase(domain_key);
    }
    // Python /api/state 顶层只保留 status + rid/updated/full/groups/singles/
    // shows/torrents/(delta/removed)；server/totals 已归入 status，其余键
    // （categories/tags/speed/server/totals/state_version）不在 Python 形状内，剥离。
    for (const char* extra_key :
         {"categories", "tags", "speed", "server", "totals", "state_version"}) {
        response.erase(extra_key);
    }
    for (auto it = group_state.begin(); it != group_state.end(); ++it) {
        response[it.key()] = it.value();
    }
    redact_state_secrets(response);
    return response;
}

StateDeltaTracker::StateDeltaTracker(std::size_t max_generations)
    : max_generations_(max_generations == 0 ? 1 : max_generations) {}

std::string StateDeltaTracker::row_identity(const WebJson& row,
                                            const std::string& bucket) {
    if (row.is_string()) return row.get<std::string>();
    if (!row.is_object()) return {};

    const std::vector<std::string> preferred =
        bucket == "torrent" || bucket == "singles"
            ? std::vector<std::string>{"hash", "id"}
            : bucket == "show"
                  ? std::vector<std::string>{"key", "id", "name"}
                  : std::vector<std::string>{"key", "name", "hash", "id"};
    for (const auto& key : preferred) {
        if (row.contains(key) && row.at(key).is_string()) {
            return row.at(key).get<std::string>();
        }
    }
    return {};
}

std::vector<std::string> StateDeltaTracker::selected_keys(
    const std::string& view) {
    if (view == "group") {
        return {"groups", "singles", "torrents"};
    }
    if (view == "torrent") {
        return {"torrents", "singles"};
    }
    if (view == "show") {
        return {"shows", "groups", "singles", "torrents"};
    }
    return {"groups", "singles", "shows", "torrents"};
}

WebJson StateDeltaTracker::normalize_singles(const WebJson& value) {
    if (!value.is_array()) return WebJson::array();
    WebJson result = WebJson::array();
    for (const auto& item : value) {
        if (item.is_string()) {
            result.push_back(item);
        } else if (item.is_object()) {
            const std::string id = row_identity(item, "singles");
            result.push_back(id.empty() ? item : WebJson(id));
        } else {
            result.push_back(item);
        }
    }
    return result;
}

const WebJson& StateDeltaTracker::shows_list(const WebJson& snapshot) {
    static const WebJson empty = WebJson::array();
    if (snapshot.contains("shows") &&
        snapshot.at("shows").is_object() &&
        snapshot.at("shows").contains("list") &&
        snapshot.at("shows").at("list").is_array()) {
        return snapshot.at("shows").at("list");
    }
    if (snapshot.contains("shows") && snapshot.at("shows").is_array()) {
        return snapshot.at("shows");
    }
    return empty;
}

WebJson StateDeltaTracker::changed_fields_of(const WebJson& old_row,
                                             const WebJson& new_row) {
    // Field-level diff is at top-level row fields.  A changed nested object or
    // scalar array is therefore carried as the whole replacement value; an
    // explicit null is a field-clearing patch.
    WebJson fields = WebJson::object();
    if (!new_row.is_object()) return fields;
    for (auto it = new_row.begin(); it != new_row.end(); ++it) {
        const bool changed =
            !old_row.is_object() || !old_row.contains(it.key()) ||
            old_row.at(it.key()) != *it;
        if (changed) fields[it.key()] = true;
    }
    return fields;
}

std::string StateDeltaTracker::torrent_hash(const contracts::Torrent& torrent) {
    return torrent.hash_v1.empty() ? torrent.hash_v2 : torrent.hash_v1;
}

std::set<std::string> StateDeltaTracker::torrent_fields_all() {
    // Key order mirrors torrent_to_web_json (app.cpp): 13 strings, 14 int64,
    // 4 doubles, 9 ints, 8 bools, then tags.
    return {
        "id",          "hash",        "hash_v1",      "hash_v2",
        "name",        "save_path",   "content_path", "root_path",
        "category",    "comment",     "created_by",   "state",
        "tracker",     "size",        "total_size",   "total_wasted",
        "amount_left", "downloaded",  "uploaded",     "download_speed",
        "dl_limit",    "up_limit",    "added_on",     "completion_on",
        "seeding_time", "eta",        "progress",     "ratio",
        "ratio_limit", "seeding_time_limit", "availability",
        "priority",    "num_seeds",   "num_complete", "connections_count",
        "connections_limit", "pieces_have", "pieces_num", "piece_size",
        "trackers_count", "auto_tmm",  "seq_dl",       "super_seeding",
        "force_start", "private",     "has_metadata", "has_tracker_error",
        "has_tracker_warning", "tags"};
}

std::set<std::string> StateDeltaTracker::torrent_changed_fields(
    const contracts::Torrent& old_row,
    const contracts::Torrent& next_row) {
    std::set<std::string> fields;
    if (old_row.id != next_row.id) fields.insert("id");
    if (torrent_hash(old_row) != torrent_hash(next_row)) fields.insert("hash");
    if (old_row.hash_v1 != next_row.hash_v1) fields.insert("hash_v1");
    if (old_row.hash_v2 != next_row.hash_v2) fields.insert("hash_v2");
    if (old_row.name != next_row.name) fields.insert("name");
    if (old_row.save_path != next_row.save_path) fields.insert("save_path");
    if (old_row.content_path != next_row.content_path) fields.insert("content_path");
    if (old_row.root_path != next_row.root_path) fields.insert("root_path");
    if (old_row.category != next_row.category) fields.insert("category");
    if (old_row.comment != next_row.comment) fields.insert("comment");
    if (old_row.created_by != next_row.created_by) fields.insert("created_by");
    if (old_row.state != next_row.state) fields.insert("state");
    if (old_row.tracker != next_row.tracker) fields.insert("tracker");
    if (old_row.size != next_row.size) fields.insert("size");
    if (old_row.total_size != next_row.total_size) fields.insert("total_size");
    if (old_row.total_wasted != next_row.total_wasted) fields.insert("total_wasted");
    if (old_row.amount_left != next_row.amount_left) fields.insert("amount_left");
    if (old_row.downloaded != next_row.downloaded) fields.insert("downloaded");
    if (old_row.uploaded != next_row.uploaded) fields.insert("uploaded");
    if (old_row.download_speed != next_row.download_speed)
        fields.insert("download_speed");
    if (old_row.dl_limit != next_row.dl_limit) fields.insert("dl_limit");
    if (old_row.up_limit != next_row.up_limit) fields.insert("up_limit");
    if (old_row.added_on != next_row.added_on) fields.insert("added_on");
    if (old_row.completion_on != next_row.completion_on)
        fields.insert("completion_on");
    if (old_row.seeding_time != next_row.seeding_time)
        fields.insert("seeding_time");
    if (old_row.eta != next_row.eta) fields.insert("eta");
    if (old_row.progress != next_row.progress) fields.insert("progress");
    if (old_row.ratio != next_row.ratio) fields.insert("ratio");
    if (old_row.ratio_limit != next_row.ratio_limit) fields.insert("ratio_limit");
    if (old_row.seeding_time_limit != next_row.seeding_time_limit)
        fields.insert("seeding_time_limit");
    if (old_row.availability != next_row.availability)
        fields.insert("availability");
    if (old_row.priority != next_row.priority) fields.insert("priority");
    if (old_row.num_seeds != next_row.num_seeds) fields.insert("num_seeds");
    if (old_row.num_complete != next_row.num_complete)
        fields.insert("num_complete");
    if (old_row.connections_count != next_row.connections_count)
        fields.insert("connections_count");
    if (old_row.connections_limit != next_row.connections_limit)
        fields.insert("connections_limit");
    if (old_row.pieces_have != next_row.pieces_have) fields.insert("pieces_have");
    if (old_row.pieces_num != next_row.pieces_num) fields.insert("pieces_num");
    if (old_row.piece_size != next_row.piece_size) fields.insert("piece_size");
    if (old_row.trackers_count != next_row.trackers_count)
        fields.insert("trackers_count");
    if (old_row.auto_tmm != next_row.auto_tmm) fields.insert("auto_tmm");
    if (old_row.seq_dl != next_row.seq_dl) fields.insert("seq_dl");
    if (old_row.super_seeding != next_row.super_seeding)
        fields.insert("super_seeding");
    if (old_row.force_start != next_row.force_start)
        fields.insert("force_start");
    if (old_row.is_private != next_row.is_private) fields.insert("private");
    if (old_row.has_metadata != next_row.has_metadata)
        fields.insert("has_metadata");
    if (old_row.has_tracker_error != next_row.has_tracker_error)
        fields.insert("has_tracker_error");
    if (old_row.has_tracker_warning != next_row.has_tracker_warning)
        fields.insert("has_tracker_warning");
    if (old_row.tags != next_row.tags) fields.insert("tags");
    return fields;
}

WebJson StateDeltaTracker::torrent_field_value(const contracts::Torrent& torrent,
                                               const std::string& field) {
    if (field == "id") return torrent.id;
    if (field == "hash") return torrent_hash(torrent);
    if (field == "hash_v1") return torrent.hash_v1;
    if (field == "hash_v2") return torrent.hash_v2;
    if (field == "name") return torrent.name;
    if (field == "save_path") return torrent.save_path;
    if (field == "content_path") return torrent.content_path;
    if (field == "root_path") return torrent.root_path;
    if (field == "category") return torrent.category;
    if (field == "comment") return torrent.comment;
    if (field == "created_by") return torrent.created_by;
    if (field == "state") return torrent.state;
    if (field == "tracker") return torrent.tracker;
    if (field == "size") return torrent.size;
    if (field == "total_size") return torrent.total_size;
    if (field == "total_wasted") return torrent.total_wasted;
    if (field == "amount_left") return torrent.amount_left;
    if (field == "downloaded") return torrent.downloaded;
    if (field == "uploaded") return torrent.uploaded;
    if (field == "download_speed") return torrent.download_speed;
    if (field == "dl_limit") return torrent.dl_limit;
    if (field == "up_limit") return torrent.up_limit;
    if (field == "added_on") return torrent.added_on;
    if (field == "completion_on") return torrent.completion_on;
    if (field == "seeding_time") return torrent.seeding_time;
    if (field == "eta") return torrent.eta;
    if (field == "progress") return torrent.progress;
    if (field == "ratio") return torrent.ratio;
    if (field == "ratio_limit") return torrent.ratio_limit;
    if (field == "seeding_time_limit") return torrent.seeding_time_limit;
    if (field == "availability") return torrent.availability;
    if (field == "priority") return torrent.priority;
    if (field == "num_seeds") return torrent.num_seeds;
    if (field == "num_complete") return torrent.num_complete;
    if (field == "connections_count") return torrent.connections_count;
    if (field == "connections_limit") return torrent.connections_limit;
    if (field == "pieces_have") return torrent.pieces_have;
    if (field == "pieces_num") return torrent.pieces_num;
    if (field == "piece_size") return torrent.piece_size;
    if (field == "trackers_count") return torrent.trackers_count;
    if (field == "auto_tmm") return torrent.auto_tmm;
    if (field == "seq_dl") return torrent.seq_dl;
    if (field == "super_seeding") return torrent.super_seeding;
    if (field == "force_start") return torrent.force_start;
    if (field == "private") return torrent.is_private;
    if (field == "has_metadata") return torrent.has_metadata;
    if (field == "has_tracker_error") return torrent.has_tracker_error;
    if (field == "has_tracker_warning") return torrent.has_tracker_warning;
    if (field == "tags") {
        WebJson tags = WebJson::array();
        for (const std::string& tag : torrent.tags) tags.push_back(tag);
        return tags;
    }
    return nullptr;
}

WebJson StateDeltaTracker::torrent_patch(
    const contracts::Torrent& torrent, const std::string& key,
    const std::set<std::string>& fields) {
    WebJson patch = WebJson::object();
    patch["hash"] = key;
    for (const std::string& field : fields) {
        if (field == "hash") continue;
        patch[field] = torrent_field_value(torrent, field);
    }
    return patch;
}

WebJson StateDeltaTracker::group_patch(
    const TypedGroup& group, const std::string& key,
    const std::set<std::string>& fields) {
    WebJson patch = WebJson::object();
    patch["key"] = key;
    for (const std::string& field : fields) {
        if (field == "key") continue;
        if (field == "name" || field == "category") {
            patch[field] = key;
        } else if (field == "count" || field == "torrents") {
            patch[field] = group.count;
        } else if (field == "members") {
            WebJson members = WebJson::array();
            for (const std::string& id : group.members) members.push_back(id);
            patch[field] = std::move(members);
        }
    }
    return patch;
}

void StateDeltaTracker::ingest_typed(const contracts::Snapshot& rows) {
    torrent_baseline_.clear();
    group_baseline_.clear();
    singles_baseline_.clear();
    std::map<std::string, std::vector<std::string>> group_members;
    for (auto it = rows.begin(); it != rows.end(); ++it) {
        const contracts::TorrentRef& ref = it.ref();
        const contracts::Torrent& torrent = *ref;
        torrent_baseline_[torrent_hash(torrent)] = ref;
        if (!torrent.category.empty()) {
            group_members[torrent.category].push_back(torrent.id);
        }
    }
    for (auto& [cat, ids] : group_members) {
        TypedGroup group;
        group.count = static_cast<std::int64_t>(ids.size());
        group.members = std::move(ids);
        group_baseline_[cat] = std::move(group);
    }
}

void StateDeltaTracker::diff_typed(const contracts::Snapshot& rows,
                                   Generation& generation) {
    std::set<std::string> new_torrent_keys;
    std::map<std::string, std::vector<std::string>> group_members;

    for (auto it = rows.begin(); it != rows.end(); ++it) {
        const contracts::TorrentRef& ref = it.ref();
        const contracts::Torrent& torrent = *ref;
        const std::string key = torrent_hash(torrent);
        new_torrent_keys.insert(key);

        const auto old_it = torrent_baseline_.find(key);
        const bool is_new = old_it == torrent_baseline_.end();
        std::set<std::string> fields;
        if (is_new) {
            fields = torrent_fields_all();
        } else if (old_it->second.get() != ref.get()) {
            fields = torrent_changed_fields(*old_it->second, torrent);
        }
        if (!fields.empty()) {
            auto& target = generation.changed_fields["torrent"][key];
            target.insert(fields.begin(), fields.end());
        }
        torrent_baseline_[key] = ref;

        if (!torrent.category.empty()) {
            group_members[torrent.category].push_back(torrent.id);
        }
    }

    // Removed torrents: keys present in the old baseline but not the new set.
    for (auto it = torrent_baseline_.begin(); it != torrent_baseline_.end();) {
        if (!new_torrent_keys.count(it->first)) {
            generation.removed["torrent"].insert(it->first);
            it = torrent_baseline_.erase(it);
        } else {
            ++it;
        }
    }

    std::map<std::string, TypedGroup> new_groups;
    for (auto& [category, ids] : group_members) {
        TypedGroup group;
        group.count = static_cast<std::int64_t>(ids.size());
        group.members = std::move(ids);
        const auto old_it = group_baseline_.find(category);
        std::set<std::string> fields;
        if (old_it == group_baseline_.end()) {
            fields = {"key", "name", "category", "count", "members", "torrents"};
        } else {
            // Match the DOM path's per-key changed-field collection: only put a
            // field in the patch when it actually differs.  members alone
            // changing (same count) does not carry count/torrents aliases.
            if (old_it->second.members != group.members) {
                fields.insert("members");
            }
            if (old_it->second.count != group.count) {
                fields.insert("count");
                fields.insert("torrents");
            }
        }
        if (!fields.empty()) {
            auto& target = generation.changed_fields["group"][category];
            target.insert(fields.begin(), fields.end());
        }
        new_groups[category] = std::move(group);
    }
    for (auto it = group_baseline_.begin(); it != group_baseline_.end();) {
        if (!new_groups.count(it->first)) {
            generation.removed["group"].insert(it->first);
            it = group_baseline_.erase(it);
        } else {
            ++it;
        }
    }
    group_baseline_ = std::move(new_groups);

    // The real read model publishes no singles array in the state snapshot
    // (the direct writer derives them from the typed rows); the DOM tracker's
    // singles bucket was therefore always empty on this path.  Keep it empty
    // here too so the delta output stays byte-for-byte identical.
}

void StateDeltaTracker::diff_bucket(
    const std::string& bucket,
    const WebJson& new_array,
    RowMap& old_rows,
    Generation& generation) {
    if (!new_array.is_array()) return;

    std::set<std::string> new_keys;
    for (const auto& row : new_array) {
        const std::string key = row_identity(row, bucket);
        if (key.empty()) continue;
        new_keys.insert(key);

        const auto old_it = old_rows.find(key);
        const bool is_new = old_it == old_rows.end();
        WebJson field_names = changed_fields_of(
            is_new ? WebJson::object() : old_it->second, row);
        bool scalar_changed = false;
        if (!row.is_object()) {
            scalar_changed =
                is_new || old_it->second != row;
        }
        if (!field_names.empty() || scalar_changed) {
            auto& target = generation.changed_fields[bucket][key];
            for (auto field_it = field_names.begin();
                 field_it != field_names.end(); ++field_it) {
                target.insert(field_it.key());
            }
            if (scalar_changed) target.insert("hash");
        }
        old_rows[key] = row;
    }

    for (auto it = old_rows.begin(); it != old_rows.end();) {
        if (!new_keys.count(it->first)) {
            generation.removed[bucket].insert(it->first);
            it = old_rows.erase(it);
        } else {
            ++it;
        }
    }
}

void StateDeltaTracker::reset(std::int64_t revision,
                              const WebJson& snapshot) {
    current_revision_ = revision;
    timeline_.clear();
    current_rows_.clear();
    torrent_baseline_.clear();
    group_baseline_.clear();
    singles_baseline_.clear();
    unrecognized_changed_ = false;
    current_shows_ = normalized_shows(snapshot);

    Generation baseline;
    baseline.revision = revision;
    timeline_.push_back(std::move(baseline));

    const auto ingest = [&](const std::string& bucket,
                            const WebJson& array) {
        if (!array.is_array()) return;
        for (const auto& row : array) {
            const std::string key = row_identity(row, bucket);
            if (!key.empty()) current_rows_[bucket][key] = row;
        }
    };
    ingest("group",
           snapshot.contains("groups") && snapshot.at("groups").is_array()
               ? snapshot.at("groups")
               : empty_array());
    ingest("torrent",
           snapshot.contains("torrents") &&
                   snapshot.at("torrents").is_array()
               ? snapshot.at("torrents")
               : empty_array());
    ingest("singles", normalize_singles(
                          snapshot.contains("singles")
                              ? snapshot.at("singles")
                              : empty_array()));
    ingest("show", shows_list(snapshot));
}

WebJson StateDeltaTracker::patch_row(
    const std::string& bucket,
    const std::string& key,
    const std::set<std::string>& fields,
    const RowMap& rows) {
    WebJson patch = WebJson::object();
    const std::string key_field =
        bucket == "torrent" || bucket == "singles" ? "hash" : "key";
    patch[key_field] = key;

    const auto row_it = rows.find(key);
    if (row_it == rows.end()) {
        patch["__missing__"] = true;
        return patch;
    }

    const WebJson& row = row_it->second;
    for (const auto& field : fields) {
        if (field == key_field) continue;
        if (row.is_object() && row.contains(field)) {
            patch[field] = row.at(field);
        } else {
            patch[field] = nullptr;
        }
    }
    return patch;
}

WebJson StateDeltaTracker::apply(std::int64_t revision,
                                 const WebJson& snapshot,
                                 const std::string& view,
                                 std::int64_t requested_rid,
                                 bool include_full_arrays,
                                 const contracts::Snapshot* rows) {
    if (current_revision_ == -1 || revision < current_revision_) {
        reset(revision, snapshot);
        if (rows) ingest_typed(*rows);
    } else if (revision > current_revision_) {
        Generation generation;
        generation.revision = revision;

        if (rows) {
            diff_typed(*rows, generation);
        } else {
            const WebJson groups =
                snapshot.contains("groups") && snapshot.at("groups").is_array()
                    ? snapshot.at("groups")
                    : empty_array();
            const WebJson torrents =
                snapshot.contains("torrents") &&
                        snapshot.at("torrents").is_array()
                    ? snapshot.at("torrents")
                    : empty_array();
            const WebJson singles = normalize_singles(
                snapshot.contains("singles") ? snapshot.at("singles")
                                             : empty_array());

            diff_bucket("group", groups, current_rows_["group"], generation);
            diff_bucket("torrent", torrents, current_rows_["torrent"],
                        generation);
            diff_bucket("singles", singles, current_rows_["singles"],
                        generation);
            diff_bucket("show", shows_list(snapshot), current_rows_["show"],
                        generation);
        }

        const WebJson shows = normalized_shows(snapshot);
        const WebJson old_shows = current_shows_;
        generation.unrecognized_changed =
            old_shows.value("unrecognized", WebJson::array()) !=
            shows.value("unrecognized", WebJson::array());
        current_shows_ = shows;

        timeline_.push_back(std::move(generation));
        while (timeline_.size() > max_generations_) timeline_.pop_front();
        current_revision_ = revision;
    }

    WebJson result;
    result["rid"] = revision;
    const bool updated = requested_rid != revision;
    result["updated"] = updated;
    result["full"] = false;
    if (!updated) return result;

    const bool delta_view =
        view == "group" || view == "torrent" || view == "show";
    const bool can_delta =
        delta_view && requested_rid > 0 && requested_rid <= revision &&
        !timeline_.empty() &&
        requested_rid >= timeline_.front().revision;

    if (!can_delta) {
        result["full"] = true;
        // With include_full_arrays = false the caller serializes the selected
        // arrays itself (direct writer, typed rows); copying the DOM arrays
        // here would only be thrown away.
        if (!include_full_arrays) return result;
        const auto keys = selected_keys(view);
        for (const auto& key : keys) {
            if (key == "groups") {
                result[key] =
                    snapshot.contains("groups") &&
                            snapshot.at("groups").is_array()
                        ? snapshot.at("groups")
                        : WebJson::array();
            } else if (key == "torrents") {
                result[key] =
                    snapshot.contains("torrents") &&
                            snapshot.at("torrents").is_array()
                        ? snapshot.at("torrents")
                        : WebJson::array();
            } else if (key == "singles") {
                result[key] = normalize_singles(
                    snapshot.contains("singles") ? snapshot.at("singles")
                                                 : WebJson::array());
            } else if (key == "shows") {
                result[key] = normalized_shows(snapshot);
            }
        }
        return result;
    }

    std::map<std::string, std::map<std::string, std::set<std::string>>>
        fields;
    std::map<std::string, std::set<std::string>> removed;
    bool unrecognized_changed = false;

    for (const auto& generation : timeline_) {
        if (generation.revision <= requested_rid) continue;
        for (const auto& [bucket, key_fields] : generation.changed_fields) {
            for (const auto& [key, names] : key_fields) {
                removed[bucket].erase(key);
                fields[bucket][key].insert(names.begin(), names.end());
            }
        }
        for (const auto& [bucket, keys] : generation.removed) {
            for (const auto& key : keys) {
                fields[bucket].erase(key);
                removed[bucket].insert(key);
            }
        }
        unrecognized_changed =
            unrecognized_changed || generation.unrecognized_changed;
    }

    const auto keys = selected_keys(view);
    WebJson delta = WebJson::object();
    WebJson removed_out = WebJson::object();

    const bool typed = rows != nullptr;

    auto emit_patch = [&](const std::string& bucket, const std::string& key,
                          const std::set<std::string>& names) -> WebJson {
        if (typed && bucket == "torrent") {
            const auto old_it = torrent_baseline_.find(key);
            if (old_it == torrent_baseline_.end()) {
                WebJson missing;
                missing["__missing__"] = true;
                return missing;
            }
            return torrent_patch(*old_it->second, key, names);
        }
        if (typed && bucket == "group") {
            const auto old_it = group_baseline_.find(key);
            if (old_it == group_baseline_.end()) {
                WebJson missing;
                missing["__missing__"] = true;
                return missing;
            }
            return group_patch(old_it->second, key, names);
        }
        return patch_row(bucket, key, names, current_rows_[bucket]);
    };

    auto emit_rows = [&](const std::string& response_key,
                         const std::string& bucket) {
        WebJson rows_out = WebJson::array();
        std::vector<std::string> removed_keys;
        for (auto& [key, names] : fields[bucket]) {
            auto patch = emit_patch(bucket, key, names);
            if (patch.contains("__missing__")) {
                patch.erase("__missing__");
                removed[bucket].insert(key);
                continue;
            }
            rows_out.push_back(std::move(patch));
        }
        delta[response_key] = std::move(rows_out);

        for (const auto& key : removed[bucket]) {
            removed_keys.push_back(key);
        }
        std::sort(removed_keys.begin(), removed_keys.end());
        WebJson removed_array = WebJson::array();
        for (const auto& key : removed_keys) removed_array.push_back(key);
        removed_out[response_key] = std::move(removed_array);
    };

    if (std::find(keys.begin(), keys.end(), "torrents") != keys.end()) {
        emit_rows("torrents", "torrent");
    }
    if (std::find(keys.begin(), keys.end(), "groups") != keys.end()) {
        emit_rows("groups", "group");
    }
    if (std::find(keys.begin(), keys.end(), "shows") != keys.end()) {
        emit_rows("shows", "show");
        if (unrecognized_changed) {
            delta["unrecognized"] =
                current_shows_.value("unrecognized", WebJson::array());
        }
    }
    if (std::find(keys.begin(), keys.end(), "singles") != keys.end()) {
        WebJson singles = WebJson::array();
        std::vector<std::string> removed_keys;
        for (const auto& [key, names] : fields["singles"]) {
            (void)names;
            const bool present =
                typed ? singles_baseline_.count(key) != 0
                      : current_rows_["singles"].count(key) != 0;
            if (present) {
                singles.push_back(key);
            } else {
                removed["singles"].insert(key);
            }
        }
        std::sort(singles.begin(), singles.end(),
                  [](const WebJson& a, const WebJson& b) {
                      return a.get<std::string>() < b.get<std::string>();
                  });
        delta["singles"] = std::move(singles);
        for (const auto& key : removed["singles"]) {
            removed_keys.push_back(key);
        }
        std::sort(removed_keys.begin(), removed_keys.end());
        WebJson removed_array = WebJson::array();
        for (const auto& key : removed_keys) removed_array.push_back(key);
        removed_out["singles"] = std::move(removed_array);
    }

    result["full"] = false;
    result["delta"] = std::move(delta);
    result["removed"] = std::move(removed_out);
    return result;
}

}  // namespace auto_qb::webui
