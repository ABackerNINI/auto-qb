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

// issue 1038 P2: /api/state 顶层只保留 Python 契约里的键；下列快照级键在
// build_state_response 中被剥离，direct writer 必须同步省略，否则 direct 与
// DOM 两路输出字节不一致。
bool is_dropped_top_key(std::string_view key) {
    return key == "categories" || key == "tags" || key == "speed" ||
           key == "server" || key == "totals" || key == "state_version";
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
    // Domain arrays are serialized straight from the already-built snapshot
    // DOM (groups/singles/shows/torrents); the typed rows are retained for
    // status counts and the delta tracker.  This keeps the direct writer
    // byte-for-byte identical to the DOM path without re-deriving rows here.
    void write_array_key(std::string_view key, const WebJson& fallback);
    void write_full_arrays(std::string_view view);

    const StateBodyParts& parts_;
    Builder sb_;
    std::string scratch_;  // reused masked-value buffer
};

void BodyWriter::mask_url(std::string_view key, std::string_view value) {
    if (url_credentials::value_needs_url_redaction(value) &&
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

void BodyWriter::write_array_key(std::string_view key, const WebJson& fallback) {
    sb_.escape_and_append_with_quotes(key);
    sb_.append_colon();
    const auto it = parts_.snapshot.find(std::string(key));
    if (it != parts_.snapshot.end() &&
        (it->is_array() || it->is_object())) {
        write_node(*it);
    } else {
        write_node(fallback);
    }
}

void BodyWriter::write_full_arrays(std::string_view view) {
    // Same order as StateDeltaTracker::selected_keys: all -> groups, singles,
    // shows, torrents; group -> groups, singles, torrents; torrent ->
    // torrents, singles; show -> shows, groups, singles, torrents.  The head
    // (rid/updated/full) has already been written, so a comma leads.
    WebJson empty_shows = WebJson::object();
    empty_shows["list"] = WebJson::array();
    empty_shows["unrecognized"] = WebJson::array();

    const auto singles = [&] {
        sb_.append_comma();
        write_array_key("singles", WebJson::array());
    };
    const auto shows = [&] {
        sb_.append_comma();
        write_array_key("shows", empty_shows);
    };
    const auto groups = [&] {
        sb_.append_comma();
        write_array_key("groups", WebJson::array());
    };
    const auto torrents = [&] {
        sb_.append_comma();
        write_array_key("torrents", WebJson::array());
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
        if (is_dropped_top_key(key_text)) continue;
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
        if (is_dropped_top_key(key_text)) continue;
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
