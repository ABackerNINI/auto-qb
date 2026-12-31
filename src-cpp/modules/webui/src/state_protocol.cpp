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
                                 bool include_full_arrays) {
    if (current_revision_ == -1 || revision < current_revision_) {
        reset(revision, snapshot);
    } else if (revision > current_revision_) {
        Generation generation;
        generation.revision = revision;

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

    auto emit_patch = [&](const std::string& bucket, const std::string& key,
                          const std::set<std::string>& names) -> WebJson {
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
                current_rows_["singles"].count(key) != 0;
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
