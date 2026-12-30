#pragma once

#include <optional>
#include <string>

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

// Test-facing only: mirrors Python `_normalize_key` (NFKC fold, punctuation
// strip, lowercase, residual token / bigram noise removal). Not part of the
// module's app-facing API.
namespace internal {
std::string normalize_key(const std::string& title);
}

}  // namespace auto_qb::tvshows
