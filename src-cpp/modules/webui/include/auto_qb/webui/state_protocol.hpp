#pragma once

#include <cstdint>
#include <deque>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "auto_qb/contracts/web_ports.hpp"

namespace auto_qb::webui {

struct StateQuery {
    std::int64_t rid = -1;
    std::string view;
    bool valid = true;
    int http_status = 422;
    std::string error_code;
    std::string error_message;
};

struct StateDeltaResult {
    contracts::WebJson body;
};

// Parses the C++ state query contract.  Empty view means all arrays.  Unknown
// views are rejected by the current C++ API; Python instead conservatively
// returns all arrays.  This intentional difference is recorded in the task
// report.
StateQuery parse_state_query(const std::map<std::string, std::string>& query);

// Strict signed decimal integer parser used for `rid` and integer query
// parameters: accepts optional leading '+' or '-', rejects whitespace,
// trailing junk and int64 overflow.
bool parse_int64(const std::string& text, std::int64_t& value);

bool accepts_gzip(const std::string& accept_encoding);

// Valid gzip stream using the stored (uncompressed) DEFLATE block format.  It
// is intentionally dependency-free and preserves byte-for-byte JSON output,
// but does not provide DEFLATE compression ratio.
std::string gzip_store(const std::string& input);

std::string fnv1a_64_hex(const std::string& input);

contracts::WebJson build_state_status(
    const contracts::WebJson& snapshot,
    const std::string& application_version);

// /api/status payload: the shared snapshot status segment only
// (connected/paused/torrents/groups/version/traffic/search_rev), without the
// state-only `server`/`totals` extensions that /api/state keeps nested under
// `status`. Parity with Python `_status_payload` (routes/state.py).
contracts::WebJson build_status_payload(
    const contracts::WebJson& snapshot,
    const std::string& application_version);

// DOM path of the /api/state body (read models without typed rows): the
// snapshot's key order minus the domain arrays, `status` rebuilt in place,
// the tracker keys appended, then the recursive redaction.  Dump the result
// with dump(-1, ' ', false); it throws nlohmann's type_error.316 when a
// string holds invalid UTF-8.
contracts::WebJson build_state_response(
    const contracts::WebJson& snapshot,
    const contracts::WebJson& group_state,
    const std::string& application_version);

// Recursively removes credentials from state payloads.  Domain rows normally
// do not carry secrets, but generic snapshot publishers can embed tracker URLs
// or user-configured auth fields.  The rule itself is state_redaction.hpp.
void redact_state_secrets(contracts::WebJson& node);

// Maintains the bounded per-generation field/key timeline used by delta
// responses.  Values are read from the latest published row index, matching
// Python's "keys and changed field names only" timeline.
//
// Plan cpp-acceptance-perf B3 (batch 5): when the read model publishes typed
// store rows (`rows != nullptr`), the torrent/group/singles baselines are
// shared TorrentRef handles plus small derived group structs, not copied DOM
// rows.  A pointer equal to the previous generation means the whole record is
// unchanged; only pointers that differ are compared field by field.  Read
// models without typed rows keep the original DOM row diff.
class StateDeltaTracker {
public:
    explicit StateDeltaTracker(std::size_t max_generations = 300);

    void reset(std::int64_t revision,
               const contracts::WebJson& snapshot);

    // Returns the Python-compatible group-state fragment:
    // rid/updated/full plus selected full arrays or delta/removed objects.
    //
    // include_full_arrays = false leaves the arrays out of a *full* response
    // (rid/updated/full only): the direct writer serializes them from the
    // typed rows instead.  Delta and unchanged responses are not affected.
    // Calling apply() again for the same revision repeats the same result
    // without ingesting the snapshot twice.
    //
    // `rows` pins the typed store snapshot for this generation; nullptr keeps
    // the DOM row diff (synthetic read models).
    contracts::WebJson apply(std::int64_t revision,
                             const contracts::WebJson& snapshot,
                             const std::string& view,
                             std::int64_t requested_rid,
                             bool include_full_arrays = true,
                             const contracts::Snapshot* rows = nullptr);

    std::int64_t current_revision() const { return current_revision_; }

private:
    struct Generation {
        std::int64_t revision = 0;
        std::map<std::string, std::map<std::string, std::set<std::string>>>
            changed_fields;
        std::map<std::string, std::set<std::string>> removed;
        bool unrecognized_changed = false;
    };

    using RowMap = std::map<std::string, contracts::WebJson>;

    // Derived group baseline (B3): category -> member ids in snapshot order.
    struct TypedGroup {
        std::int64_t count = 0;
        std::vector<std::string> members;
    };

    static std::string row_identity(const contracts::WebJson& row,
                                    const std::string& bucket);
    static std::vector<std::string> selected_keys(const std::string& view);
    static contracts::WebJson normalize_singles(
        const contracts::WebJson& value);
    static const contracts::WebJson& shows_list(
        const contracts::WebJson& snapshot);
    static contracts::WebJson changed_fields_of(
        const contracts::WebJson& old_row,
        const contracts::WebJson& new_row);
    static void diff_bucket(
        const std::string& bucket,
        const contracts::WebJson& new_array,
        RowMap& old_rows,
        Generation& generation);
    static contracts::WebJson patch_row(
        const std::string& bucket,
        const std::string& key,
        const std::set<std::string>& fields,
        const RowMap& rows);

    // ---- B3 typed fast path -------------------------------------------------
    static std::string torrent_hash(const contracts::Torrent& torrent);
    static std::set<std::string> torrent_fields_all();
    static std::set<std::string> torrent_changed_fields(
        const contracts::Torrent& old_row,
        const contracts::Torrent& next_row);
    static contracts::WebJson torrent_field_value(
        const contracts::Torrent& torrent, const std::string& field);
    static contracts::WebJson torrent_patch(
        const contracts::Torrent& torrent, const std::string& key,
        const std::set<std::string>& fields);
    static contracts::WebJson group_patch(
        const TypedGroup& group, const std::string& key,
        const std::set<std::string>& fields);
    void ingest_typed(const contracts::Snapshot& rows);
    void diff_typed(const contracts::Snapshot& rows, Generation& generation);

    std::size_t max_generations_;
    std::int64_t current_revision_ = -1;
    std::deque<Generation> timeline_;
    // DOM fallback baselines (rows == nullptr).
    std::map<std::string, RowMap> current_rows_;
    // Typed baselines (rows != nullptr).
    std::map<std::string, contracts::TorrentRef> torrent_baseline_;
    std::map<std::string, TypedGroup> group_baseline_;
    std::set<std::string> singles_baseline_;
    bool unrecognized_changed_ = false;
    contracts::WebJson current_shows_;
};

}  // namespace auto_qb::webui
