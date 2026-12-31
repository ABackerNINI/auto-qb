// Full NFKC normalization for the tvshows module.
//
// Mirrors Python `unicodedata.normalize("NFKC", title)` with zero third-party
// runtime dependencies. The pipeline follows UTS #15:
//   1. NFKD decomposition (compatibility + canonical) via the pre-expanded
//      mapping dumped by the generator;
//   2. canonical reordering of combining marks (stable sort by combining class);
//   3. canonical composition, including the Hangul jamo <-> syllable algorithm.
//
// Static Unicode facts are dumped by src-cpp/tools/gen_nfkc_data.py into
// nfkc_data.hpp; Hangul composition is derived algorithmically here.

#include "auto_qb/tvshows/parser.hpp"

#include <algorithm>
#include <cstdint>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include "nfkc_data.hpp"

namespace auto_qb::tvshows::internal {

namespace {

// --------------------------------------------------------------------------
// UTF-8 helpers
// --------------------------------------------------------------------------

bool decode_cp(const std::string& s, size_t i, std::uint32_t& cp, size_t& len) {
    if (i >= s.size()) return false;
    const unsigned char b = static_cast<unsigned char>(s[i]);
    size_t seq = 1;
    if ((b & 0xE0) == 0xC0) seq = 2;
    else if ((b & 0xF0) == 0xE0) seq = 3;
    else if ((b & 0xF8) == 0xF0) seq = 4;
    if (i + seq > s.size()) seq = 1;  // truncated lead byte: pass the byte through
    cp = b;
    if (seq > 1) {
        cp = b & (seq == 2 ? 0x1F : seq == 3 ? 0x0F : 0x07);
        for (size_t k = i + 1; k < i + seq; ++k) {
            cp = (cp << 6) | (static_cast<unsigned char>(s[k]) & 0x3F);
        }
    }
    len = seq;
    return true;
}

void append_utf8(std::string& out, std::uint32_t cp) {
    if (cp < 0x80) {
        out.push_back(static_cast<char>(cp));
    } else if (cp < 0x800) {
        out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else if (cp < 0x10000) {
        out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else {
        out.push_back(static_cast<char>(0xF0 | (cp >> 18)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    }
}

// --------------------------------------------------------------------------
// Lookups over the generated tables
// --------------------------------------------------------------------------

const nfkc_data::NfkdEntry* find_decomp(std::uint32_t cp) {
    const auto* begin = nfkc_data::kNfkdEntries;
    const auto* end = begin + nfkc_data::kNfkdCount;
    const auto* it = std::lower_bound(begin, end, cp,
        [](const nfkc_data::NfkdEntry& e, std::uint32_t v) { return e.cp < v; });
    return (it != end && it->cp == cp) ? it : nullptr;
}

int combining_class(std::uint32_t cp) {
    const auto* begin = nfkc_data::kCccEntries;
    const auto* end = begin + nfkc_data::kCccCount;
    const auto* it = std::lower_bound(begin, end, cp,
        [](const nfkc_data::CccEntry& e, std::uint32_t v) { return e.cp < v; });
    return (it != end && it->cp == cp) ? it->ccc : 0;
}

std::optional<std::uint32_t> compose_pair(std::uint32_t a, std::uint32_t b) {
    const auto* begin = nfkc_data::kPairEntries;
    const auto* end = begin + nfkc_data::kPairCount;
    const auto* it = std::lower_bound(begin, end, std::make_pair(a, b),
        [](const nfkc_data::PairEntry& e, std::pair<std::uint32_t, std::uint32_t> v) {
            return e.a < v.first || (e.a == v.first && e.b < v.second);
        });
    if (it != end && it->a == a && it->b == b) return it->composed;
    return std::nullopt;
}

// --------------------------------------------------------------------------
// Hangul algorithm (UTS #15: Hangul Syllable Composition)
// --------------------------------------------------------------------------

constexpr std::uint32_t kHangulBase = 0xAC00;
constexpr std::uint32_t kLBase = 0x1100;
constexpr std::uint32_t kVBase = 0x1161;
constexpr std::uint32_t kTBase = 0x11A7;  // T filler; consonants start at 0x11A8
constexpr int kVCount = 21;
constexpr int kTCount = 28;

bool is_l_jamo(std::uint32_t c) { return c >= 0x1100 && c <= 0x1112; }
bool is_v_jamo(std::uint32_t c) { return c >= 0x1161 && c <= 0x1175; }
bool is_t_jamo(std::uint32_t c) { return c >= 0x11A8 && c <= 0x11C2; }

bool is_hangul_syllable(std::uint32_t c) { return c >= kHangulBase && c <= 0xD7A3; }

// LV syllables have a trailing consonant offset of 0; LVT have offset 1..27.
bool is_lv_syllable(std::uint32_t c) {
    return is_hangul_syllable(c) && (c - kHangulBase) % kTCount == 0;
}

// Hangul-specific composition. Returns true when `c` combined with the last
// result codepoint (L+V -> LV, LV+T -> LVT).
bool hangul_compose(std::vector<std::uint32_t>& result, std::uint32_t c) {
    const std::uint32_t last = result.back();
    if (is_l_jamo(last) && is_v_jamo(c)) {
        const int li = static_cast<int>(last - kLBase);
        const int vi = static_cast<int>(c - kVBase);
        result.back() = kHangulBase + (li * kVCount + vi) * kTCount;
        return true;
    }
    if (is_lv_syllable(last) && is_t_jamo(c)) {
        result.back() = last + (c - kTBase);
        return true;
    }
    return false;
}

}  // namespace

std::string nfkc_normalize(const std::string& title) {
    // 1. NFKD decomposition.
    std::vector<std::uint32_t> seq;
    seq.reserve(title.size());
    size_t i = 0;
    while (i < title.size()) {
        std::uint32_t cp;
        size_t len;
        if (!decode_cp(title, i, cp, len)) break;
        if (const nfkc_data::NfkdEntry* e = find_decomp(cp)) {
            for (std::uint32_t k = 0; k < e->len; ++k) {
                seq.push_back(nfkc_data::kNfkdBlob[e->offset + k]);
            }
        } else {
            seq.push_back(cp);
        }
        i += len;
    }

    // 2. Canonical reorder: within each starter-delimited block, sort combining
    //    marks by combining class (stable to preserve source order for ties).
    size_t block_start = 0;
    for (size_t k = 0; k <= seq.size(); ++k) {
        if (k == seq.size() || combining_class(seq[k]) == 0) {
            if (k > block_start) {
                std::stable_sort(seq.begin() + static_cast<std::ptrdiff_t>(block_start),
                                 seq.begin() + static_cast<std::ptrdiff_t>(k),
                                 [](std::uint32_t a, std::uint32_t b) {
                                     return combining_class(a) < combining_class(b);
                                 });
            }
            block_start = k + 1;
        }
    }

    // 3. Canonical composition.
    std::vector<std::uint32_t> result;
    result.reserve(seq.size());
    for (std::uint32_t c : seq) {
        if (result.empty()) {
            result.push_back(c);
            continue;
        }
        if (hangul_compose(result, c)) continue;

        // Locate the last starter (combining class 0) in the result.
        int starter = -1;
        for (int j = static_cast<int>(result.size()) - 1; j >= 0; --j) {
            if (combining_class(result[static_cast<size_t>(j)]) == 0) {
                starter = j;
                break;
            }
        }
        bool blocked = false;
        const int cc_c = combining_class(c);
        for (int j = starter + 1; j < static_cast<int>(result.size()); ++j) {
            if (combining_class(result[static_cast<size_t>(j)]) >= cc_c) {
                blocked = true;
                break;
            }
        }
        if (!blocked && starter >= 0) {
            const auto composed = compose_pair(result[static_cast<size_t>(starter)], c);
            if (composed) {
                result[static_cast<size_t>(starter)] = *composed;
                continue;
            }
        }
        result.push_back(c);
    }

    std::string out;
    out.reserve(title.size());
    for (std::uint32_t cp : result) append_utf8(out, cp);
    return out;
}

}  // namespace auto_qb::tvshows::internal
