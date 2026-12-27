#pragma once

#include <string_view>
#include <vector>

#include "auto_qb/contracts/ports.hpp"

namespace auto_qb::qb_client::parse {

// Body-level qB response parsers (plan cpp-acceptance-perf batch 6, E1).
//
// Each entry point owns its on-demand parser for the duration of the call and
// returns plain contracts DTOs. A structurally unparseable body on the eager
// JSON endpoints surfaces as a qb_client-local std::exception-derived ParseFailure
// (the old nlohmann code let json::parse_error escape); a wrong top-level shape
// throws std::runtime_error with the stable label the old implementation used.
// Field-level missing/type-mismatch tolerance matches the historical behavior:
// absent or wrongly typed fields fall back to their DTO default and are never
// raised.
//
// On-demand usage contract (see module .cpp header comment): the parser is
// thread-local, documents are read forward only, and any string borrowed
// from the parse buffer must be copied out before the next parse.
contracts::SyncResult sync_maindata(std::string_view body, bool full_update_fallback);

std::vector<contracts::Torrent> torrents_info(std::string_view body);

std::vector<contracts::TorrentFile> torrents_files(std::string_view body);

std::vector<contracts::TrackerEntry> torrents_trackers(std::string_view body);

contracts::GlobalSpeedLimits transfer_info(std::string_view body);

}  // namespace auto_qb::qb_client::parse
