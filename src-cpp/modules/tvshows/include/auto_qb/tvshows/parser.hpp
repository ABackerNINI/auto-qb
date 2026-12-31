#pragma once

#include <optional>
#include <string>
#include <vector>

namespace auto_qb::tvshows {

// Kind labels mirror auto_qb.core.tvshows (episode / season_pack / date / unknown).
constexpr const char* KIND_EPISODE = "episode";
constexpr const char* KIND_SEASON_PACK = "season_pack";
constexpr const char* KIND_DATE = "date";
constexpr const char* KIND_UNKNOWN = "unknown";

// Resolution of a release name into the aggregated show/season/episode key.
// Mirrors auto_qb.core.tvshows.ParsedRelease (name-side parse only; the
// file-list fallback refine_with_files is a separate read-model concern).
struct ParsedRelease {
    std::string key;                 // normalized aggregation key; "" = unrecognized
    std::string title;               // cleaned display title (original case kept)
    std::string kind = KIND_UNKNOWN;
    std::optional<int> season;        // None = unrecognized / date kind
    std::optional<int> ep_start;     // inclusive start; None = non-episode
    std::optional<int> ep_end;       // inclusive end; None = single episode
    std::optional<std::string> date;  // ISO YYYY-MM-DD, date kind only
    bool season_inferred = false;     // season did not come from a name marker

    // Episode key four forms, mirroring the Python tuple:
    //   Pack  ("pack",)
    //   Ep    ("ep", n)
    //   Range ("range", a, b)
    //   Date  ("date", "YYYY-MM-DD")
    struct EpisodeKey {
        enum class Type { Pack, Ep, Range, Date };
        Type type = Type::Pack;
        int a = 0;
        int b = 0;
        std::string date;
    };

    EpisodeKey episode_key() const;
};

// Pure name-side parse. Result is cached internally (read-only LRU, capacity
// 4096, mutex-protected); the function is safe to call from reader threads.
// ParsedRelease is an immutable value, so cached results cannot alias-mutate.
ParsedRelease parse_release(const std::string& name);

// Result of parsing a torrent's relative file list: the season collected from
// directory segments (None = no season marker, or a cross-directory multi-season
// conflict that must not be collapsed to one season) and the de-duplicated,
// sorted episode numbers extracted from video file names.
struct ParsedFiles {
    std::optional<int> season;
    std::vector<int> episodes;
};

// File-list fallback, mirrors auto_qb.core.tvshows.parse_files.
// Season numbers are collected from directory segments only (Season 01 / S01 /
// 第1季 / 第N期 / Nth Season, optional release suffix allowed); file basenames
// do not participate. Two or more distinct seasons across directories yield a
// None season. Episode numbers reuse the episodes family (video files only,
// explicit markers; bare numbers are intentionally not extracted).
ParsedFiles parse_files(const std::vector<std::string>& names);

// File-list fallback, mirrors auto_qb.core.tvshows.refine_with_files.
// Enriches a name-side parse from the file list: season packs / keyless
// unknowns with episode files are expanded to an episode range. KIND_EPISODE /
// KIND_DATE / empty-key results, and results with no usable episode files, are
// returned unchanged. A name-side season marker is kept; without one the season
// comes from the directory list or defaults to 1, with season_inferred set.
// A cross-directory multi-season conflict is not expanded.
ParsedRelease refine_with_files(const ParsedRelease& parsed,
                                const std::vector<std::string>& files);

// Test-facing only: mirrors Python `_normalize_key` (NFKC fold, punctuation
// strip, lowercase, residual token / bigram noise removal). Not part of the
// module's app-facing API.
namespace internal {
std::string normalize_key(const std::string& title);

// Full NFKC normalization, mirrors Python `unicodedata.normalize("NFKC", title)`.
// Test-facing; the module entry points go through normalize_key only.
std::string nfkc_normalize(const std::string& title);
}

}  // namespace auto_qb::tvshows
