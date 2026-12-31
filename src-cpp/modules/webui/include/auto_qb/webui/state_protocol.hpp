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
// Python's "keys and changed field names only" timeline.  The retained diff
// path is the DOM row diff (current_rows_); the direct writer serializes full
// arrays itself and does not go through this tracker's baseline.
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
    contracts::WebJson apply(std::int64_t revision,
                             const contracts::WebJson& snapshot,
                             const std::string& view,
                             std::int64_t requested_rid,
                             bool include_full_arrays = true);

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

    std::size_t max_generations_;
    std::int64_t current_revision_ = -1;
    std::deque<Generation> timeline_;
    // DOM row baselines (the only retained diff path).
    std::map<std::string, RowMap> current_rows_;
    bool unrecognized_changed_ = false;
    contracts::WebJson current_shows_;
};

}  // namespace auto_qb::webui
