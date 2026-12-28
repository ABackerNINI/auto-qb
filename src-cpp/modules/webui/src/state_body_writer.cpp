#include "auto_qb/webui/state_body.hpp"

#include "state_redaction.hpp"

#include <cmath>
#include <cstdint>
#include <map>
#include <new>
#include <string_view>

#include <nlohmann/detail/conversions/to_chars.hpp>

// The amalgamated simdjson header is 11 MB; it stays inside this translation
// unit on purpose (the public header state_body.hpp does not include it).
// MSVC /W4 reports C4100/C4244 inside the header; third-party code is not
// ours to fix.
#if defined(_MSC_VER)
#pragma warning(push)
#pragma warning(disable : 4100 4244)
#endif
#include "simdjson.h"
#if defined(_MSC_VER)
#pragma warning(pop)
#endif

namespace auto_qb::webui {
namespace {

using contracts::WebJson;
using state_redaction::mask_member;
using state_redaction::mask_state_url;
using Builder = simdjson::builder::string_builder;

// Output-size hint for one 49-key row with typical names and paths (about
// 1370 bytes measured on the acceptance seeds).  Only a growth hint.
constexpr std::size_t kBytesPerRowHint = 1400;

// Byte-identity notes (batch 2, step-0 differential experiment against
// nlohmann's dump()):
//  - strings: escape_and_append_with_quotes matches nlohmann for valid UTF-8
//    (escapes " \ \b \t \n \f \r, lowercase \u00xx for the other control
//    bytes, leaves '/' 0x7F and non-ASCII as is);
//  - integers: append(int64_t / uint64_t) matches;
//  - doubles: simdjson's append(double) prints the shortest round-trip text
//    (Schubfach) while nlohmann uses Grisu2, which keeps an extra digit for
//    about 0.1% of doubles (0.42626 -> "0.42625999999999997").  The writer
//    therefore calls nlohmann's own formatter; NaN/inf become "null" as in
//    dump().
void append_double(Builder& sb, double value) {
    if (!std::isfinite(value)) {
        sb.append_null();
        return;
    }
    char buffer[64];
    char* const end =
        nlohmann::detail::to_chars(buffer, buffer + sizeof(buffer), value);
    sb.append_raw(buffer, static_cast<std::size_t>(end - buffer));
}

bool is_domain_key(std::string_view key) {
    return key == "groups" || key == "torrents" || key == "singles" ||
           key == "shows";
}

class BodyWriter {
public:
    BodyWriter(const StateBodyParts& parts, std::size_t initial_capacity)
        : parts_(parts), sb_(initial_capacity) {}

    std::optional<std::string> write();

private:
    // Literal key including quotes and colon, e.g. R"("size":)".
    template <std::size_t N>
    void key(const char (&literal)[N]) {
        sb_.append_raw_n<N - 1>(literal);
    }

    // Object member: string values pass the redaction rule, anything else is
    // written generically.
    void write_member(std::string_view key_text, const WebJson& value);
    // Generic DOM value with the redaction rule applied to string members.
    // String array elements are written verbatim (never masked).
    void write_node(const WebJson& value);
    // String member under a key known not to be sensitive: URL rule only.
    void mask_url(std::string_view key, std::string_view value);
    void write_torrents();
    void write_torrent_row(const contracts::Torrent& torrent);
    void write_groups();
    void write_full_arrays(std::string_view view);

    const StateBodyParts& parts_;
    Builder sb_;
    std::string scratch_;  // reused masked-value buffer
};

void BodyWriter::mask_url(std::string_view key, std::string_view value) {
    if ((value.find('@') != std::string_view::npos ||
         value.find('?') != std::string_view::npos ||
         value.find('#') != std::string_view::npos) &&
        url_credentials::looks_like_url(value) &&
        mask_state_url(value, url_credentials::tracker_like_key(key), scratch_)) {
        value = scratch_;
    }
    sb_.escape_and_append_with_quotes(value);
}

void BodyWriter::write_member(std::string_view key_text,
                              const WebJson& value) {
    sb_.escape_and_append_with_quotes(key_text);
    sb_.append_colon();
    if (value.is_string()) {
        const std::string& text = value.get_ref<const std::string&>();
        sb_.escape_and_append_with_quotes(
            mask_member(key_text, text, scratch_));
    } else {
        write_node(value);
    }
}

void BodyWriter::write_node(const WebJson& value) {
    switch (value.type()) {
        case WebJson::value_t::object: {
            sb_.start_object();
            bool first = true;
            for (auto it = value.begin(); it != value.end(); ++it) {
                if (!first) sb_.append_comma();
                first = false;
                write_member(it.key(), *it);
            }
            sb_.end_object();
            return;
        }
        case WebJson::value_t::array: {
            sb_.start_array();
            bool first = true;
            for (const auto& item : value) {
                if (!first) sb_.append_comma();
                first = false;
                write_node(item);
            }
            sb_.end_array();
            return;
        }
        case WebJson::value_t::string:
            sb_.escape_and_append_with_quotes(
                std::string_view(value.get_ref<const std::string&>()));
            return;
        case WebJson::value_t::boolean:
            sb_.append_raw(value.get<bool>() ? "true" : "false");
            return;
        case WebJson::value_t::null:
            sb_.append_null();
            return;
        case WebJson::value_t::number_integer:
            sb_.append(value.get<std::int64_t>());
            return;
        case WebJson::value_t::number_unsigned:
            sb_.append(value.get<std::uint64_t>());
            return;
        case WebJson::value_t::number_float:
            append_double(sb_, value.get<double>());
            return;
        default:
            // binary / discarded: unreachable through the read models; let
            // nlohmann spell them so the bytes still match dump().
            sb_.append_raw(value.dump(-1, ' ', false));
            return;
    }
}

void BodyWriter::write_torrents() {
    sb_.start_array();
    bool first = true;
    for (const contracts::Torrent& torrent : parts_.rows) {
        if (!first) sb_.append_comma();
        first = false;
        write_torrent_row(torrent);
    }
    sb_.end_array();
}

void BodyWriter::write_torrent_row(const contracts::Torrent& t) {
    // Field names and order mirror torrent_to_web_json (apps/auto_qb/app.cpp):
    // 13 strings, 14 int64, 4 doubles, 9 ints, 8 bools, then tags.  None of
    // the keys holds a sensitive substring, so only the URL rule applies.
    sb_.start_object();
    bool first = true;
    const auto sep = [&] {
        if (!first) sb_.append_comma();
        first = false;
    };
    sep(); key(R"("id":)"); mask_url("id", t.id);
    sep(); key(R"("hash":)"); mask_url("hash", t.hash_v1.empty() ? t.hash_v2 : t.hash_v1);
    sep(); key(R"("hash_v1":)"); mask_url("hash_v1", t.hash_v1);
    sep(); key(R"("hash_v2":)"); mask_url("hash_v2", t.hash_v2);
    sep(); key(R"("name":)"); mask_url("name", t.name);
    sep(); key(R"("save_path":)"); mask_url("save_path", t.save_path);
    sep(); key(R"("content_path":)"); mask_url("content_path", t.content_path);
    sep(); key(R"("root_path":)"); mask_url("root_path", t.root_path);
    sep(); key(R"("category":)"); mask_url("category", t.category);
    sep(); key(R"("comment":)"); mask_url("comment", t.comment);
    sep(); key(R"("created_by":)"); mask_url("created_by", t.created_by);
    sep(); key(R"("state":)"); mask_url("state", t.state);
    sep(); key(R"("tracker":)"); mask_url("tracker", t.tracker);

    sep(); key(R"("size":)"); sb_.append(t.size);
    sep(); key(R"("total_size":)"); sb_.append(t.total_size);
    sep(); key(R"("total_wasted":)"); sb_.append(t.total_wasted);
    sep(); key(R"("amount_left":)"); sb_.append(t.amount_left);
    sep(); key(R"("downloaded":)"); sb_.append(t.downloaded);
    sep(); key(R"("uploaded":)"); sb_.append(t.uploaded);
    sep(); key(R"("download_speed":)"); sb_.append(t.download_speed);
    sep(); key(R"("dl_limit":)"); sb_.append(t.dl_limit);
    sep(); key(R"("up_limit":)"); sb_.append(t.up_limit);
    sep(); key(R"("added_on":)"); sb_.append(t.added_on);
    sep(); key(R"("completion_on":)"); sb_.append(t.completion_on);
    sep(); key(R"("seeding_time":)"); sb_.append(t.seeding_time);
    sep(); key(R"("eta":)"); sb_.append(t.eta);

    sep(); key(R"("progress":)"); append_double(sb_, t.progress);
    sep(); key(R"("ratio":)"); append_double(sb_, t.ratio);
    sep(); key(R"("ratio_limit":)"); append_double(sb_, t.ratio_limit);
    sep(); key(R"("seeding_time_limit":)"); sb_.append(t.seeding_time_limit);
    sep(); key(R"("availability":)"); append_double(sb_, t.availability);

    sep(); key(R"("priority":)"); sb_.append(static_cast<std::int64_t>(t.priority));
    sep(); key(R"("num_seeds":)"); sb_.append(static_cast<std::int64_t>(t.num_seeds));
    sep(); key(R"("num_complete":)"); sb_.append(static_cast<std::int64_t>(t.num_complete));
    sep(); key(R"("connections_count":)"); sb_.append(static_cast<std::int64_t>(t.connections_count));
    sep(); key(R"("connections_limit":)"); sb_.append(static_cast<std::int64_t>(t.connections_limit));
    sep(); key(R"("pieces_have":)"); sb_.append(static_cast<std::int64_t>(t.pieces_have));
    sep(); key(R"("pieces_num":)"); sb_.append(static_cast<std::int64_t>(t.pieces_num));
    sep(); key(R"("piece_size":)"); sb_.append(static_cast<std::int64_t>(t.piece_size));
    sep(); key(R"("trackers_count":)"); sb_.append(static_cast<std::int64_t>(t.trackers_count));

    sep(); key(R"("auto_tmm":)"); sb_.append_raw(t.auto_tmm ? "true" : "false");
    sep(); key(R"("seq_dl":)"); sb_.append_raw(t.seq_dl ? "true" : "false");
    sep(); key(R"("super_seeding":)"); sb_.append_raw(t.super_seeding ? "true" : "false");
    sep(); key(R"("force_start":)"); sb_.append_raw(t.force_start ? "true" : "false");
    sep(); key(R"("private":)"); sb_.append_raw(t.is_private ? "true" : "false");
    sep(); key(R"("has_metadata":)"); sb_.append_raw(t.has_metadata ? "true" : "false");
    sep(); key(R"("has_tracker_error":)"); sb_.append_raw(t.has_tracker_error ? "true" : "false");
    sep(); key(R"("has_tracker_warning":)"); sb_.append_raw(t.has_tracker_warning ? "true" : "false");

    sep(); key(R"("tags":)");
    sb_.start_array();
    bool first_tag = true;
    // Array elements are never masked; std::set keeps the byte order.
    for (const std::string& tag : t.tags) {
        if (!first_tag) sb_.append_comma();
        first_tag = false;
        sb_.escape_and_append_with_quotes(std::string_view(tag));
    }
    sb_.end_array();
    sb_.end_object();
}

void BodyWriter::write_groups() {
    key(R"("groups":)");
    sb_.start_array();
    // Mirrors make_store_deps: group by non-empty category, std::map byte
    // order, members in snapshot (id ascending) order.
    std::map<std::string, std::vector<const contracts::Torrent*>, std::less<>>
        members;
    for (const contracts::Torrent& torrent : parts_.rows) {
        if (!torrent.category.empty()) {
            members[torrent.category].push_back(&torrent);
        }
    }
    bool first = true;
    for (const auto& [name, rows] : members) {
        if (!first) sb_.append_comma();
        first = false;
        const std::int64_t count = static_cast<std::int64_t>(rows.size());
        sb_.start_object();
        key(R"("key":)"); mask_url("key", name);
        sb_.append_comma(); key(R"("name":)"); mask_url("name", name);
        sb_.append_comma(); key(R"("category":)"); mask_url("category", name);
        sb_.append_comma(); key(R"("count":)"); sb_.append(count);
        sb_.append_comma(); key(R"("members":)"); sb_.start_array();
        for (std::size_t i = 0; i < rows.size(); ++i) {
            if (i != 0) sb_.append_comma();
            sb_.escape_and_append_with_quotes(std::string_view(rows[i]->id));
        }
        sb_.end_array();
        sb_.append_comma(); key(R"("torrents":)"); sb_.append(count);
        sb_.end_object();
    }
    sb_.end_array();
}

void BodyWriter::write_full_arrays(std::string_view view) {
    // Same order as StateDeltaTracker::selected_keys: all -> groups, singles,
    // shows, torrents; group -> groups, singles, torrents; torrent ->
    // torrents, singles; show -> shows, groups, singles, torrents.  The head
    // (rid/updated/full) has already been written, so a comma leads.
    const auto singles = [&] {
        sb_.append_comma();
        key(R"("singles":[])");
    };
    const auto shows = [&] {
        sb_.append_comma();
        key(R"("shows":{"list":[],"unrecognized":[]})");
    };
    const auto groups = [&] {
        sb_.append_comma();
        write_groups();
    };
    const auto torrents = [&] {
        sb_.append_comma();
        key(R"("torrents":)");
        write_torrents();
    };
    if (view == "torrent") {
        torrents();
        singles();
    } else if (view == "group") {
        groups();
        singles();
        torrents();
    } else if (view == "show") {
        shows();
        groups();
        singles();
        torrents();
    } else {
        groups();
        singles();
        shows();
        torrents();
    }
}

std::optional<std::string> BodyWriter::write() {
    const WebJson& snapshot = parts_.snapshot;
    const WebJson& head = parts_.group_state;
    sb_.start_object();
    bool first = true;
    const auto sep = [&] {
        if (!first) sb_.append_comma();
        first = false;
    };
    bool status_written = false;
    bool rid_written = false;

    // The snapshot's own keys, domain arrays removed, `status` replaced in
    // place and `rid` overwritten by the tracker's revision.
    for (auto it = snapshot.begin(); it != snapshot.end(); ++it) {
        const std::string& key_text = it.key();
        if (is_domain_key(key_text)) continue;
        sep();
        if (key_text == "status") {
            status_written = true;
            key(R"("status":)");
            write_node(parts_.status);
        } else if (key_text == "rid") {
            rid_written = true;
            key(R"("rid":)");
            write_node(head.contains("rid") ? head.at("rid") : *it);
        } else {
            write_member(key_text, *it);
        }
    }
    if (!status_written) {
        sep();
        key(R"("status":)");
        write_node(parts_.status);
    }

    // Then the tracker keys in their order (rid, updated, full, delta,
    // removed); a rid missing from the snapshot lands here as in the DOM path.
    for (auto it = head.begin(); it != head.end(); ++it) {
        const std::string& key_text = it.key();
        if (key_text == "rid") {
            if (rid_written) continue;
            rid_written = true;
        }
        if (is_domain_key(key_text)) continue;
        sep();
        write_member(key_text, *it);
    }

    const auto full = head.find("full");
    if (full != head.end() && full->is_boolean() && full->get<bool>()) {
        write_full_arrays(parts_.view);
    }
    sb_.end_object();

    // One SIMD pass over the whole body equals nlohmann's per-string check:
    // structural bytes are ASCII, so multi-byte sequences are exactly the
    // string contents.  Invalid input takes the DOM path (see header).
    if (!sb_.validate_unicode()) return std::nullopt;
    std::string body;
    if (sb_.move_to(body) != simdjson::SUCCESS) throw std::bad_alloc();
    return body;
}

// Head room for everything but the rows: status, categories, tags, speed,
// server, totals and the tracker keys.
constexpr std::size_t kHeadBytesHint = 4096;

// Rows the response will carry: every row of a full response, the torrent
// patches of a delta, none of an unchanged one (review F7: the unchanged
// poll, the most frequent request, must not reserve a whole-snapshot
// buffer).
std::size_t serialized_rows(const StateBodyParts& parts) {
    const WebJson& head = parts.group_state;
    const auto full = head.find("full");
    if (full != head.end() && full->is_boolean() && full->get<bool>()) {
        return parts.rows.size();
    }
    const auto delta = head.find("delta");
    if (delta != head.end() && delta->is_object()) {
        const auto torrents = delta->find("torrents");
        if (torrents != delta->end() && torrents->is_array()) {
            return torrents->size();
        }
    }
    return 0;
}

// Initial buffer size of one write: head room plus a per-row hint for the
// rows the response carries.  Only a growth hint; the bytes never depend on
// it.  test_webui.cpp observes what write_state_body() really allocates.
std::size_t buffer_hint(const StateBodyParts& parts) {
    return kHeadBytesHint + serialized_rows(parts) * kBytesPerRowHint;
}

}  // namespace

bool state_body_direct_shape(const WebJson& snapshot) {
    if (!snapshot.is_object()) return false;
    // The writer keeps the snapshot's key order and overwrites `rid` and
    // `status` in place.  Any other tracker key already present would come
    // out twice (the DOM path overwrites it in place), and singles/shows are
    // fixed constants in the writer, so such shapes take the DOM path.
    for (const char* key :
         {"singles", "shows", "updated", "full", "delta", "removed"}) {
        if (snapshot.contains(key)) return false;
    }
    for (const char* key : {"groups", "torrents"}) {
        if (snapshot.contains(key) && !snapshot.at(key).is_array()) return false;
    }
    return true;
}

std::optional<std::string> write_state_body(const StateBodyParts& parts) {
    BodyWriter writer(parts, buffer_hint(parts));
    return writer.write();
}

}  // namespace auto_qb::webui
