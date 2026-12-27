#pragma once

#include <cstddef>
#include <optional>
#include <string>
#include <string_view>

#include "auto_qb/contracts/types.hpp"
#include "auto_qb/contracts/web_ports.hpp"

namespace auto_qb::webui {

// Inputs of the /api/state direct writer (plan cpp-acceptance-perf, B1).
// Every member is borrowed for the duration of write_state_body().
struct StateBodyParts {
    // Read-model DOM.  Only its keys other than groups/torrents/singles/shows
    // are serialized, in its own key order; the rows come from `rows`.
    const contracts::WebJson& snapshot;
    // build_state_status(snapshot, version): replaces `status` in place.
    const contracts::WebJson& status;
    // StateDeltaTracker::apply(..., include_full_arrays = false): rid, updated
    // and full, plus delta/removed for a delta response.
    const contracts::WebJson& group_state;
    // Typed store rows: the source of the full `groups` and `torrents` arrays.
    const contracts::Snapshot& rows;
    // "" (all), "group", "torrent" or "show".
    std::string_view view;
};

// True when the direct writer models this snapshot's DOM shape, which is
// what the real read model publishes: no singles/shows members, no tracker
// keys (updated/full/delta/removed) and array-valued groups/torrents.
// Anything else takes the DOM path, which overwrites those keys in place.
bool state_body_direct_shape(const contracts::WebJson& snapshot);

// Serializes the /api/state body with the same bytes as the DOM path
// (build_state_response + dump(-1, ' ', false)): no merged DOM and no whole
// copy, the redaction rule inlined, rows written straight from the typed
// snapshot.  Full and delta responses both go through here.  The output
// buffer is sized for the rows the response carries, so an unchanged
// response starts small.
//
// Returns nullopt when some string is not valid UTF-8.  The DOM path throws
// nlohmann's type_error.316 for that input itself, so the caller falls back to
// it and the pre-batch-2 observable behaviour (a 500 from the route wrapper)
// is kept.
//
// Throws std::bad_alloc when the output buffer cannot grow.
std::optional<std::string> write_state_body(const StateBodyParts& parts);

}  // namespace auto_qb::webui
