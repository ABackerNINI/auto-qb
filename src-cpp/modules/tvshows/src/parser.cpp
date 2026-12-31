#include "auto_qb/tvshows/parser.hpp"

#include <algorithm>
#include <cctype>
#include <list>
#include <mutex>
#include <regex>
#include <set>
#include <unordered_map>
#include <vector>

namespace auto_qb::tvshows {

namespace {

// --------------------------------------------------------------------------
// UTF-8 / character helpers
// --------------------------------------------------------------------------

bool is_ascii_alnum(char c) {
    const unsigned char u = static_cast<unsigned char>(c);
    return (u >= '0' && u <= '9') || (u >= 'A' && u <= 'Z') || (u >= 'a' && u <= 'z');
}

// Decode the codepoint of the UTF-8 sequence ending just before index `i`.
// Returns false when there is no preceding character.
bool prev_codepoint(const std::string& s, size_t i, int& cp) {
    if (i == 0) return false;
    size_t start = i - 1;
    const unsigned char b = static_cast<unsigned char>(s[start]);
    size_t seq = 1;
    if ((b & 0xE0) == 0xC0) seq = 2;
    else if ((b & 0xF0) == 0xE0) seq = 3;
    else if ((b & 0xF8) == 0xF0) seq = 4;
    if (seq > i) seq = i;
    start = i - seq;
    cp = 0;
    if (seq == 1) {
        cp = b;
    } else {
        cp = static_cast<unsigned char>(s[start]) & (seq == 2 ? 0x1F : seq == 3 ? 0x0F : 0x07);
        for (size_t k = start + 1; k < i; ++k) cp = (cp << 6) | (static_cast<unsigned char>(s[k]) & 0x3F);
    }
    return true;
}

bool in_cjk(int cp) { return cp >= 0x4E00 && cp <= 0x9FFF; }

struct DecodedCp {
    int cp = 0;
    size_t len = 1;
};

// Decode the UTF-8 sequence starting at index i.
bool decode_cp(const std::string& s, size_t i, DecodedCp& d) {
    if (i >= s.size()) return false;
    const unsigned char b = static_cast<unsigned char>(s[i]);
    size_t seq = 1;
    if ((b & 0xE0) == 0xC0) seq = 2;
    else if ((b & 0xF0) == 0xE0) seq = 3;
    else if ((b & 0xF8) == 0xF0) seq = 4;
    if (i + seq > s.size()) seq = s.size() - i;
    d.len = seq;
    d.cp = b & (seq == 1 ? 0xFF : seq == 2 ? 0x1F : seq == 3 ? 0x0F : 0x07);
    for (size_t k = i + 1; k < i + seq; ++k) d.cp = (d.cp << 6) | (static_cast<unsigned char>(s[k]) & 0x3F);
    return true;
}

bool decode_tail(const std::string& s, DecodedCp& d) {
    if (s.empty()) return false;
    const unsigned char b = static_cast<unsigned char>(s.back());
    size_t seq = 1;
    if ((b & 0xC0) == 0x80) {
        // Back up to the lead byte.
        size_t k = s.size() - 1;
        while (k > 0 && (static_cast<unsigned char>(s[k]) & 0xC0) == 0x80) --k;
        seq = s.size() - k;
    }
    return decode_cp(s, s.size() - seq, d);
}

// Last byte index of a codepoint in s; npos when absent.
size_t rfind_cp(const std::string& s, int cp) {
    size_t i = 0;
    size_t found = std::string::npos;
    while (i < s.size()) {
        DecodedCp d;
        if (!decode_cp(s, i, d)) break;
        if (d.cp == cp) found = i;
        i += d.len;
    }
    return found;
}

// Byte index of the next codepoint in `markers` at/after `pos`.
size_t next_cp_of(const std::string& s, size_t pos, std::initializer_list<int> markers) {
    size_t i = pos;
    while (i < s.size()) {
        DecodedCp d;
        if (!decode_cp(s, i, d)) break;
        for (int m : markers) if (d.cp == m) return i;
        i += d.len;
    }
    return std::string::npos;
}

// Byte index of the next codepoint equal to `cp` at/after `pos`.
size_t find_cp(const std::string& s, int cp, size_t pos) {
    return next_cp_of(s, pos, {cp});
}

// Split a numeral middle on the range separator (dash / ~ / 至 / 到).
bool split_range(const std::string& middle, std::string& left, std::string& right) {
    size_t i = 0, sep = std::string::npos, seplen = 1;
    while (i < middle.size()) {
        DecodedCp d;
        if (!decode_cp(middle, i, d)) break;
        if (d.cp == '-' || d.cp == '~' || d.cp == 0x81F3 || d.cp == 0x5230) {
            sep = i;
            seplen = d.len;
            break;
        }
        i += d.len;
    }
    if (sep == std::string::npos) { left = middle; right.clear(); return false; }
    left = middle.substr(0, sep);
    right = middle.substr(sep + seplen);
    return true;
}

// Python str.isdigit on the ASCII digits is enough for the Arabic branch.
bool is_ascii_digit(char c) {
    const unsigned char u = static_cast<unsigned char>(c);
    return u >= '0' && u <= '9';
}

// --------------------------------------------------------------------------
// Chinese numerals
// --------------------------------------------------------------------------

std::optional<int> cjk_int(const std::string& s) {
    std::string t;
    for (char c : s) if (!std::isspace(static_cast<unsigned char>(c))) t.push_back(c);
    if (t.empty()) return std::nullopt;
    bool all_digit = true;
    for (char c : t) if (!is_ascii_digit(c)) all_digit = false;
    if (all_digit) return std::stoi(t);

    static const std::set<int> digit_cp{0, 1, 2, 3, 4, 5, 6, 7, 8, 9};
    auto digit_of = [](int cp) -> std::optional<int> {
        switch (cp) {
            case 0x96F6: return 0;  // 零
            case 0x4E00: return 1;  // 一
            case 0x4E8C: return 2;  // 二
            case 0x4E24: return 2;  // 两
            case 0x4E09: return 3;  // 三
            case 0x56DB: return 4;  // 四
            case 0x4E94: return 5;  // 五
            case 0x516D: return 6;  // 六
            case 0x4E03: return 7;  // 七
            case 0x516B: return 8;  // 八
            case 0x4E5D: return 9;  // 九
            default: return std::nullopt;
        }
    };

    int total = 0, num = 0;
    size_t i = 0;
    bool consumed = false;
    while (i < t.size()) {
        const unsigned char b = static_cast<unsigned char>(t[i]);
        size_t seq = 1;
        if ((b & 0xE0) == 0xC0) seq = 2;
        else if ((b & 0xF0) == 0xE0) seq = 3;
        else if ((b & 0xF8) == 0xF0) seq = 4;
        if (i + seq > t.size()) seq = t.size() - i;
        int cp = b;
        if (seq > 1) {
            cp = b & 0x0F;
            for (size_t k = i + 1; k < i + seq; ++k) cp = (cp << 6) | (static_cast<unsigned char>(t[k]) & 0x3F);
        }
        consumed = true;
        if (auto d = digit_of(cp)) {
            num = *d;
        } else if (cp == 0x5341) {  // 十
            total += (num ? num : 1) * 10;
            num = 0;
        } else if (cp == 0x767E) {  // 百
            total += (num ? num : 1) * 100;
            num = 0;
        } else {
            return std::nullopt;
        }
        i += seq;
    }
    if (!consumed) return std::nullopt;
    return total + num;
}

// --------------------------------------------------------------------------
// Date validation
// --------------------------------------------------------------------------

bool valid_date(int y, int m, int d) {
    if (y < 1 || m < 1 || m > 12 || d < 1) return false;
    static const int days[13] = {0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    int max = days[m];
    if (m == 2 && ((y % 4 == 0 && y % 100 != 0) || y % 400 == 0)) max = 29;
    return d <= max;
}

// --------------------------------------------------------------------------
// Marker hits
// --------------------------------------------------------------------------

struct SeasonHit {
    int start = -1, end = -1, value = 0;
};

struct EpHit {
    int start = -1, end = -1;
    int start_ep = 0, end_ep = 0, embedded = 0;
    bool has_end = false;
    bool has_embedded = false;
};

struct DateHit {
    int start = -1;
    std::string iso;
};

const std::regex& re_season_s() {
    static const std::regex re{R"([Ss](\d{1,2}))"};
    return re;
}
const std::regex& re_season_word() {
    static const std::regex re{R"([Ss]eason[ ._-]?(\d{1,2}))", std::regex::icase};
    return re;
}
const std::regex& re_season_period() {
    static const std::regex re{R"(第\s*(\d{1,2})\s*期)"};
    return re;
}
const std::regex& re_season_nth() {
    static const std::regex re{R"((\d{1,2})(?:st|nd|rd|th)[ ._-]?Season)", std::regex::icase};
    return re;
}

bool left_boundary_alnum(const std::string& s, size_t start) {
    int cp = 0;
    return !prev_codepoint(s, start, cp) || !is_ascii_alnum(static_cast<char>(cp));
}

SeasonHit find_season(const std::string& name) {
    SeasonHit best;
    auto consider = [&](const std::regex& re, bool left_alnum, bool right_digit_only,
                        bool reject_sxe, bool right_not_alnum) {
        std::sregex_iterator it(name.begin(), name.end(), re), end;
        for (; it != end; ++it) {
            const std::smatch& m = *it;
            const int start = static_cast<int>(m.position());
            if (left_alnum && !left_boundary_alnum(name, start)) continue;
            const auto num = cjk_int(m[1].str());
            if (!num || *num < 1 || *num > 99) continue;
            // Right boundary for the S-pattern: reject S01E05 / S01x05 forms.
            if (reject_sxe) {
                size_t p = m.position() + m[0].str().size();
                if (p < name.size() && is_ascii_alnum(name[p])) continue;
                size_t q = p;
                while (q < name.size() && name[q] == ' ') ++q;
                if (q < name.size() && (name[q] == 'E' || name[q] == 'e' || name[q] == 'X' || name[q] == 'x')) {
                    size_t r = q + 1;
                    while (r < name.size() && name[r] == ' ') ++r;
                    if (r < name.size() && is_ascii_digit(name[r])) continue;
                }
            } else if (right_digit_only) {
                size_t p = m.position() + m[0].str().size();
                if (p < name.size() && is_ascii_digit(name[p])) continue;
            }
            if (right_not_alnum) {
                size_t p = m.position() + m[0].str().size();
                if (p < name.size() && is_ascii_alnum(name[p])) continue;
            }
            if (best.start == -1 || start < best.start) {
                best = {start, static_cast<int>(m.position() + m[0].str().size()), *num};
            }
        }
    };

    consider(re_season_s(), true, false, true, false);
    consider(re_season_word(), true, true, false, false);
    consider(re_season_period(), false, false, false, false);
    consider(re_season_nth(), true, false, false, true);

    // Hand-written 第N季: MSVC regex CJK classes are byte-based and cannot
    // reliably capture multibyte numerals, so scan codepoints directly.
    size_t p = 0;
    while ((p = find_cp(name, 0x7B2C, p)) != std::string::npos) {  // 第
        const size_t after = p + 3;
        const size_t mk = next_cp_of(name, after, {0x5B63});      // 季
        if (mk != std::string::npos) {
            const auto num = cjk_int(name.substr(after, mk - after));
            if (num && *num >= 1 && *num <= 99) {
                if (best.start == -1 || static_cast<int>(p) < best.start) {
                    best = {static_cast<int>(p), static_cast<int>(mk + 3), *num};
                }
            }
        }
        p = after;
    }
    return best;
}

const std::regex& re_ep_sxe() {
    static const std::regex re{
        R"([Ss](\d{1,2})\s*[EeXx]\s*(\d{1,4})(?:\s*[-~至到]\s*[Ee]?\s*(\d{1,4})|\s*[Ee](\d{1,4}))?)"};
    return re;
}
const std::regex& re_ep_x() {
    static const std::regex re{R"((\d{1,2})[Xx](\d{1,4}))"};
    return re;
}
const std::regex& re_ep_ep() {
    static const std::regex re{R"((?:EP|Episode)[ ._-]?(\d{1,4}))", std::regex::icase};
    return re;
}
const std::regex& re_ep_e() {
    static const std::regex re{R"(E(\d{1,4}))", std::regex::icase};
    return re;
}
const std::regex& re_ep_dash() {
    static const std::regex re{R"([-–—]\s*(\d{1,4})(?:[Vv]\d+)?)"};
    return re;
}
const std::regex& re_ep_bracket() {
    static const std::regex re{R"([\[(](\d{1,4})(?:[Vv]\d+)?[\])])"};
    return re;
}

const std::set<int> kBareResolution{480, 576, 720, 1080, 2160, 4320};

bool bare_ok(std::optional<int> n) {
    return n.has_value() && *n >= 1 && !kBareResolution.count(*n) && !(*n >= 1900 && *n <= 2099);
}

// Right after the dash, expect end-of-string or an opening bracket.
bool dash_lookahead_ok(const std::string& name, size_t after) {
    size_t q = after;
    while (q < name.size() && name[q] == ' ') ++q;
    if (q >= name.size()) return true;
    const char c = name[q];
    return c == '[' || c == '(' || c == '【';
}

EpHit find_episode(const std::string& name, int base) {
    EpHit best;
    auto consider = [&](const std::regex& re, bool left_alnum, bool right_digit, bool bare,
                        bool left_not_cjk) {
        std::sregex_iterator it(name.begin() + base, name.end(), re), end;
        for (; it != end; ++it) {
            const std::smatch& m = *it;
            const int start = base + static_cast<int>(m.position());
            if (left_alnum && !left_boundary_alnum(name, start)) continue;
            if (left_not_cjk) {
                int cp = 0;
                if (prev_codepoint(name, start, cp) && in_cjk(cp)) continue;
            }
            const bool is_sxe = (&re == &re_ep_sxe());
            const bool is_x = (&re == &re_ep_x());
            const auto g1 = cjk_int(m[1].str());
            // Real episode start: group2 for sxe / 1x05 (group1 is the embedded
            // season number), group1 for every other form. Mirrors the Python
            // extractor -> start tuple; the embedded season is not range-checked.
            std::optional<int> start_ep;
            if (is_sxe || is_x) start_ep = cjk_int(m[2].str());
            else start_ep = g1;
            if (!start_ep) continue;
            if (bare) {
                if (!bare_ok(*start_ep)) continue;
            } else if (*start_ep < 1 || *start_ep > 9999) {
                continue;
            }
            EpHit hit;
            hit.start = start;
            hit.end = base + static_cast<int>(m.position() + m[0].str().size());
            hit.start_ep = *start_ep;
            hit.has_embedded = false;

            if (is_sxe || is_x) {
                hit.has_embedded = true;
                hit.embedded = g1.value_or(0);
            }
            if (is_sxe) {
                auto end_dash = cjk_int(m[3].str());
                auto end_e = cjk_int(m[4].str());
                if (end_dash) hit.end_ep = *end_dash;
                else if (end_e) hit.end_ep = *end_e;
                hit.has_end = hit.end_ep != 0;
            }
            if (hit.has_end && (hit.end_ep < hit.start_ep || hit.end_ep > 999)) hit.has_end = false;
            if (right_digit) {
                size_t p = static_cast<size_t>(start) + m[0].str().size();
                if (p < name.size() && is_ascii_digit(name[p])) continue;
            }
            if (bare && &re == &re_ep_dash() && !dash_lookahead_ok(name, static_cast<size_t>(hit.end))) continue;
            if (best.start == -1 || start < best.start) best = hit;
        }
    };

    consider(re_ep_sxe(), true, false, false, false);
    consider(re_ep_x(), true, true, false, false);
    consider(re_ep_ep(), true, true, false, false);
    consider(re_ep_e(), true, true, false, false);
    consider(re_ep_dash(), false, false, true, true);
    consider(re_ep_bracket(), false, false, true, false);

    // Hand-written 第N集/话/話: MSVC regex CJK classes are byte-based and
    // cannot reliably capture multibyte numerals, so scan codepoints directly.
    size_t p = static_cast<size_t>(base);
    while ((p = find_cp(name, 0x7B2C, p)) != std::string::npos) {  // 第
        const size_t after = p + 3;
        const size_t mk = next_cp_of(name, after, {0x96C6, 0x8BDD, 0x8A71});  // 集 话 話
        if (mk != std::string::npos) {
            std::string left, right;
            split_range(name.substr(after, mk - after), left, right);
            const auto start = cjk_int(left);
            if (start && *start >= 1 && *start <= 9999) {
                EpHit hit;
                hit.start = static_cast<int>(p);
                hit.end = static_cast<int>(mk + 3);
                hit.start_ep = *start;
                const auto end_v = cjk_int(right);
                if (end_v) { hit.end_ep = *end_v; hit.has_end = true; }
                if (hit.has_end && (hit.end_ep < hit.start_ep || hit.end_ep > 999)) hit.has_end = false;
                if (best.start == -1 || static_cast<int>(p) < best.start) best = hit;
            }
        }
        p = after;
    }
    return best;
}

// The two-round scan in Python: after the season marker first, then globally.
// The lambda above returns the earliest hit of the whole round; fold that
// semantics here.
EpHit find_episode(const std::string& name, const SeasonHit& season) {
    EpHit after = find_episode(name, season.end);
    if (after.start != -1) return after;
    return find_episode(name, 0);
}

const std::regex& re_date() {
    static const std::regex re{R"((20\d{2})[ ._-](\d{1,2})[ ._-](\d{1,2}))"};
    return re;
}

DateHit find_date(const std::string& name) {
    DateHit best;
    auto it = std::sregex_iterator(name.begin(), name.end(), re_date());
    const auto end = std::sregex_iterator();
    for (; it != end; ++it) {
        const std::smatch& m = *it;
        int cp = 0;
        if (m.position() > 0 && prev_codepoint(name, m.position(), cp) && is_ascii_digit(static_cast<char>(cp))) continue;
        size_t after = m.position() + m[0].str().size();
        if (after < name.size() && is_ascii_digit(name[after])) continue;
        const int y = std::stoi(m[1].str());
        const int mo = std::stoi(m[2].str());
        const int d = std::stoi(m[3].str());
        if (!valid_date(y, mo, d)) continue;
        char buf[16];
        std::snprintf(buf, sizeof(buf), "%04d-%02d-%02d", y, mo, d);
        best = {static_cast<int>(m.position()), buf};
        return best;
    }
    return best;
}

bool multi_season(const std::string& name) {
    static const std::regex re1{R"([Ss]\d{1,2}[-~][Ss]?\d{1,2})"};
    static const std::regex re2{R"([Ss]\d{1,2}\s*[-~]\s*[Ss]\d{1,2})"};
    static const std::regex re3{R"(第\s*\d{1,2}\s*[-~至到]\s*\d{1,2}\s*季)"};
    // S-shaped forms carry the Python `(?<![A-Za-z0-9])` left boundary; the
    // CJK 第N-M季 form intentionally keeps none.
    auto clean_s = [&](const std::regex& re) {
        std::smatch m;
        if (!std::regex_search(name, m, re)) return false;
        if (!left_boundary_alnum(name, m.position())) return false;
        size_t after = m.position() + m[0].str().size();
        if (after < name.size() && is_ascii_digit(name[after])) return false;
        return true;
    };
    std::smatch m;
    return clean_s(re1) || clean_s(re2) || std::regex_search(name, m, re3);
}

// --------------------------------------------------------------------------
// File-list fallback (mirrors core.episodes / core.tvshows.parse_files)
// --------------------------------------------------------------------------

// Video file extensions, mirrors episodes._VIDEO_EXTENSIONS. Non-video files
// (screenshots, subtitles, fonts) are skipped even when they carry markers.
const std::set<std::string>& video_extensions() {
    static const std::set<std::string> kExtensions = {
        "mkv",  "mp4", "avi",  "mov",  "m4v",  "m4p", "wmv",  "flv", "webm",
        "mpg",  "mpeg", "mpe", "m2v",  "m2ts", "mts", "ts",   "vob", "rm",
        "rmvb", "3gp", "3g2",  "ogv",  "ogm",  "asf", "divx", "mpv", "f4v",
        "mxf",  "wtv",
    };
    return kExtensions;
}

std::string lower_ascii(std::string value) {
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return value;
}

// Episode markers of the episodes family (normalized file names): priority
// 第x集/第x-y集 > S01E05 > EP05 > E05. Bare numbers are intentionally not
// extracted (mirrors episodes._EPISODE_PATTERNS; this family accepts glued
// forms the name-side parser rejects).
std::vector<int> extract_episode_numbers(const std::vector<std::string>& names) {
    static const std::regex zh_range(R"(第\s*(\d{1,4})\s*(?:[-~至]\s*(\d{1,4}))?\s*集)",
                                     std::regex::ECMAScript | std::regex::icase);
    static const std::regex sxe(R"([Ss]\d{1,4}[Ee](\d{1,4}))",
                                std::regex::ECMAScript | std::regex::icase);
    static const std::regex ep(R"([Ee][Pp](\d{1,4}))", std::regex::ECMAScript | std::regex::icase);
    static const std::regex e(R"([Ee](\d{1,4}))", std::regex::ECMAScript | std::regex::icase);

    std::set<int> episodes;
    for (const std::string& raw : names) {
        if (raw.empty()) continue;
        std::string fname = raw;
        std::replace(fname.begin(), fname.end(), '\\', '/');
        const size_t slash = fname.rfind('/');
        if (slash != std::string::npos) fname = fname.substr(slash + 1);
        if (fname.empty()) continue;
        const size_t dot = fname.rfind('.');
        std::string ext;
        if (dot != std::string::npos) ext = lower_ascii(fname.substr(dot + 1));
        if (!video_extensions().count(ext)) continue;

        std::smatch m;
        if (std::regex_search(fname, m, zh_range)) {
            const int start = std::stoi(m[1].str());
            if (m[2].matched) {
                const int end = std::min(std::stoi(m[2].str()), 9999);
                for (int episode = start; episode <= end; ++episode) episodes.insert(episode);
            } else {
                episodes.insert(start);
            }
            continue;
        }
        if (std::regex_search(fname, m, sxe)) { episodes.insert(std::stoi(m[1].str())); continue; }
        if (std::regex_search(fname, m, ep)) { episodes.insert(std::stoi(m[1].str())); continue; }
        if (std::regex_search(fname, m, e)) { episodes.insert(std::stoi(m[1].str())); continue; }
    }
    return {episodes.begin(), episodes.end()};
}

// Release suffix whitelist allowed after a directory season marker, mirrors
// _DIR_SEASON_SUFFIX_RE. std::regex_match anchors both ends. The digit token
// carries a negative digit lookahead so a contiguous 6+ digit run cannot be
// split into two 3/4-digit tokens (the Python atomic-group lock the source
// relies on); MSVC regex has no atomic groups, so the lookahead is the
// equivalent guard.
const std::regex& dir_season_suffix_re() {
    static const std::regex re{
        R"([\s._()\[\]-]*(?:(?:\d{3,4}(?![0-9])[pPiI]?|Complete|全集|完结|全一季|中字|简繁|简体|繁体|"
        R"双语|国语|粤语|国粤|内封|内嵌|x26[45]|H\.?26[45]|10bit|8bit|[56]0fps|"
        R"HDR(?:10\+)?|DoVi|DV|SDR|BluRay|BDMV|Remux|WEB-?DL|WEBRip|WEB|HDTV|NF|AMZN|ATVP|"
        R"DSNP|HMAX|PMTP|TrueHD|Atmos|DDP?|[257]\.[01]|FLAC|AAC|MP3)[\s._()\[\]-]*)*)",
        std::regex::ECMAScript | std::regex::icase};
    return re;
}

// Season marker in a directory segment, mirrors _dir_season: whole segment must
// be a season marker plus an allowed release suffix; multi-season packs return
// None. Returns the season number in 1..99.
std::optional<int> dir_season(const std::string& part) {
    if (multi_season(part)) return std::nullopt;

    auto suffix_ok = [&](size_t end) {
        return std::regex_match(part.substr(end), dir_season_suffix_re());
    };
    auto try_re = [&](const std::regex& re, int group, bool left_boundary) -> std::optional<int> {
        std::smatch m;
        if (!std::regex_search(part, m, re)) return std::nullopt;
        if (left_boundary && !left_boundary_alnum(part, m.position())) return std::nullopt;
        const auto num = cjk_int(m[group].str());
        if (!num || *num < 1 || *num > 99) return std::nullopt;
        if (!suffix_ok(m.position() + m[0].str().size())) return std::nullopt;
        return *num;
    };

    if (auto s = try_re(re_season_s(), 1, true)) return s;
    if (auto s = try_re(re_season_word(), 1, true)) return s;
    if (auto s = try_re(re_season_period(), 1, false)) return s;
    if (auto s = try_re(re_season_nth(), 1, true)) return s;

    // Hand-written 第N季: MSVC regex CJK classes are byte-based, scan codepoints.
    size_t p = 0;
    while ((p = find_cp(part, 0x7B2C, p)) != std::string::npos) {
        const size_t after = p + 3;
        const size_t mk = next_cp_of(part, after, {0x5B63});  // 季
        if (mk != std::string::npos) {
            const auto num = cjk_int(part.substr(after, mk - after));
            if (num && *num >= 1 && *num <= 99 && suffix_ok(mk + 3)) return *num;
        }
        p = after;
    }
    return std::nullopt;
}

// One scan over the file list: (directory-segment season set, episode list).
// Directory segments are deduplicated across the list before the season regex
// runs, matching _files_seasons_eps.
std::pair<std::set<int>, std::vector<int>> collect_files(
    const std::vector<std::string>& names) {
    std::set<int> seasons;
    std::set<std::string> parts_seen;
    for (const std::string& raw : names) {
        std::string p = raw;
        std::replace(p.begin(), p.end(), '\\', '/');
        std::vector<std::string> parts;
        size_t start = 0;
        while (true) {
            const size_t slash = p.find('/', start);
            if (slash == std::string::npos) { parts.push_back(p.substr(start)); break; }
            parts.push_back(p.substr(start, slash - start));
            start = slash + 1;
        }
        for (size_t i = 0; i + 1 < parts.size(); ++i) {
            std::string part = parts[i];
            while (!part.empty() && (part.front() == ' ' || part.front() == '\t')) part.erase(part.begin());
            while (!part.empty() && (part.back() == ' ' || part.back() == '\t')) part.pop_back();
            if (!part.empty() && parts_seen.insert(part).second) {
                if (auto s = dir_season(part)) seasons.insert(*s);
            }
        }
    }
    return {seasons, extract_episode_numbers(names)};
}

// --------------------------------------------------------------------------
// Title cleaning
// --------------------------------------------------------------------------

const std::set<std::string> kExtraNoiseTokens{
    "dl", "rip", "hd", "sd", "chs", "cht", "tc", "sc", "eng", "chi", "jpn", "jp",
    "sub", "subs", "raw", "v1", "v2", "v3", "complete", "pack", "season",
};
const std::set<std::string> kExtraNoiseBigrams{"web dl", "dts hd", "dts hd ma", "dd plus",
                                                "dual audio", "hdr10 plus"};

const std::vector<std::string>& kEnglishNoise() {
    static const std::vector<std::string> v{
        R"(\d{3,4}[ip])",      R"(\d{1,2}bit)",    R"(\d+fps)",
        R"(4k|8k|uhd|fhd)",    R"(web[ ._-]?dl|web[ ._-]?rip)",
        R"(hdtv|pdtv|bdrip|brrip|blu[ ._-]?ray|dvd(?:rip|r|5|9)?|remux|bd[ ._-]?rip)",
        R"(x26[45]|h\.?26[45]|hevc|avc|xvid|divx|av1|vp9|mpeg-?[24])",
        R"(dd(?:p|\+)?(?:[ .]?\d(?:[ .]\d)?)?)",
        R"(ac-?3|eac-?3|dts(?:[ ._-]?h?d?(?:[ ._-]?ma)?)?|truehd|atmos)",
        R"(flac|aac(?:[ .]?\d(?:\.\d)?)?|opus|l?pcm|mp3)",
        R"(5[ .]1|7[ .]1|2[ .]0)",
        R"(hdr(?:10)?\+?|dolby[ ._-]?(?:vision|atmos)|dovi)",
        R"(proper|repack|remastered|extended|uncut|internal|retail|dual[ ._-]?audio)",
    };
    return v;
}

const std::regex& re_cjk_noise() {
    static const std::regex re{
        R"(全集|全一?季|完[结语篇]|中[文字]{1,2}|简[体繁]|繁[体體]|简繁|雙語|双语|内[嵌封]|內[嵌封])"
        R"(|熟肉|生肉|官[方中]|中配|国语|國語|普通话|粤语|粵語|台配|无字幕|無字幕|硬字幕|外挂)"
        R"(|特效字幕|字幕组|字幕社|简中|繁中|日配|压制|搬运)"};
    return re;
}

const std::vector<std::string> kGroupHints{
    "sub", "fansub", "raw", "group", "team", "release", "studio", "forum",
    "字幕", "汉化", "漢化", "翻译", "翻譯", "工坊", "制作", "製作",
};

bool is_groupish(const std::string& s) {
    std::string low;
    low.reserve(s.size());
    for (char c : s) low.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(c))));
    for (const auto& h : kGroupHints) {
        if (low.find(h) != std::string::npos) return true;
    }
    return false;
}

const char* kTrimChars = " \t-–—_.·";

std::string trim_right(const std::string& s, const char* chars) {
    size_t end = s.size();
    while (end > 0) {
        const char c = s[end - 1];
        bool hit = false;
        for (const char* p = chars; *p; ++p) if (c == *p) { hit = true; break; }
        if (!hit) break;
        --end;
    }
    return s.substr(0, end);
}

std::string trim_left(const std::string& s, const char* chars) {
    size_t start = 0;
    while (start < s.size()) {
        bool hit = false;
        for (const char* p = chars; *p; ++p) if (s[start] == *p) { hit = true; break; }
        if (!hit) break;
        ++start;
    }
    return s.substr(start);
}

bool all_digits(const std::string& s) {
    if (s.empty()) return false;
    for (char c : s) if (!is_ascii_digit(c)) return false;
    return true;
}

std::string strip_group_prefixes(const std::string& seg) {
    std::vector<std::string> stripped;
    std::string rest = seg;
    while (!rest.empty()) {
        DecodedCp opener;
        if (!decode_cp(rest, 0, opener)) break;
        if (opener.cp != '[' && opener.cp != '(') break;
        // Python `^[\[(]([^\[\]()]{1,64})[\])]\s*`: opener and closer are
        // independent classes, so mismatched forms like `[foo)` / `(foo]`
        // still strip; the content must be 1..64 codepoints free of any
        // bracket, followed by a `]` or `)`, then optional whitespace.
        size_t i = opener.len;
        size_t close = std::string::npos;
        size_t close_len = 1;
        size_t content_cps = 0;
        bool content_ok = true;
        while (i < rest.size()) {
            DecodedCp d;
            if (!decode_cp(rest, i, d)) break;
            if (d.cp == ']' || d.cp == ')') { close = i; close_len = d.len; break; }
            if (d.cp == '[' || d.cp == '(') { content_ok = false; break; }
            ++content_cps;
            if (content_cps > 64) { content_ok = false; break; }
            i += d.len;
        }
        if (!content_ok || close == std::string::npos || content_cps < 1) break;
        std::string content = rest.substr(opener.len, close - opener.len);
        stripped.push_back(trim_right(content, kTrimChars));
        rest = rest.substr(close + close_len);
        // Consume the regex's trailing \s* before the next prefix loop.
        size_t ws = 0;
        while (ws < rest.size()) {
            DecodedCp w;
            if (!decode_cp(rest, ws, w)) break;
            if (w.cp == ' ' || w.cp == '\t' || w.cp == 0x3000) ws += w.len;
            else break;
        }
        rest = rest.substr(ws);
    }
    if (!trim_right(rest, kTrimChars).empty()) return rest;
    std::vector<std::string> cands;
    for (const auto& c : stripped) if (!c.empty() && !all_digits(c)) cands.push_back(c);
    if (cands.empty()) return seg;
    std::vector<std::string> non_group;
    for (const auto& c : cands) if (!is_groupish(c)) non_group.push_back(c);
    const auto& pick = non_group.empty() ? cands : non_group;
    return pick.back();
}

const std::vector<std::regex>& noise_regexes() {
    static const std::vector<std::regex> v = [] {
        std::vector<std::regex> r;
        r.reserve(kEnglishNoise().size());
        for (const auto& alt : kEnglishNoise()) r.emplace_back(alt, std::regex::icase);
        return r;
    }();
    return v;
}

// Replace every English noise match (with alnum boundaries) with spaces.
std::string strip_english_noise(const std::string& in) {
    std::string out = in;
    bool changed = true;
    while (changed) {
        changed = false;
        size_t best_start = std::string::npos;
        size_t best_end = std::string::npos;
        for (const auto& re : noise_regexes()) {
            auto it = std::sregex_iterator(out.begin(), out.end(), re);
            const auto end = std::sregex_iterator();
            for (; it != end; ++it) {
                const std::smatch& m = *it;
                if (!left_boundary_alnum(out, m.position())) continue;
                size_t after = m.position() + m[0].str().size();
                if (after < out.size() && is_ascii_alnum(out[after])) continue;
                if (best_start == std::string::npos || m.position() < best_start) {
                    best_start = m.position();
                    best_end = after;
                }
            }
        }
        if (best_start != std::string::npos) {
            out.replace(best_start, best_end - best_start, best_end - best_start, ' ');
            changed = true;
        }
    }
    return out;
}

std::string strip_cjk_noise(const std::string& in) {
    return std::regex_replace(in, re_cjk_noise(), " ");
}

std::string collapse_spaces(const std::string& in) {
    std::string out;
    bool in_space = false;
    for (char c : in) {
        if (c == ' ' || c == '\t') {
            if (!in_space) out.push_back(' ');
            in_space = true;
        } else {
            out.push_back(c);
            in_space = false;
        }
    }
    return out;
}

std::string normalize_key_impl(const std::string& title) {
    std::string s = internal::nfkc_normalize(title);
    std::string kept;
    for (char c : s) {
        const unsigned char u = static_cast<unsigned char>(c);
        if (std::isalnum(u) || c == '_' || c == ' ' || c == '\t' || u >= 0x80) {
            kept.push_back(c);
        } else {
            kept.push_back(' ');
        }
    }
    // lowercase ASCII
    for (char& c : kept) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));

    std::vector<std::string> tokens;
    std::string cur;
    for (char c : kept) {
        if (c == ' ' || c == '\t') {
            if (!cur.empty()) { tokens.push_back(cur); cur.clear(); }
        } else {
            cur.push_back(c);
        }
    }
    if (!cur.empty()) tokens.push_back(cur);

    std::vector<std::string> out;
    bool skip_next = false;
    for (size_t i = 0; i < tokens.size(); ++i) {
        if (skip_next) { skip_next = false; continue; }
        const auto& tok = tokens[i];
        if (kExtraNoiseTokens.count(tok)) continue;
        if (i + 1 < tokens.size()) {
            const std::string bigram = tok + " " + tokens[i + 1];
            if (kExtraNoiseBigrams.count(bigram)) { skip_next = true; continue; }
        }
        out.push_back(tok);
    }
    std::string key;
    for (size_t i = 0; i < out.size(); ++i) {
        if (i) key.push_back(' ');
        key += out[i];
    }
    return key;
}

// Closer codepoint -> opener codepoint; -1 when the codepoint is not a closer.
int paired_opener(int closer) {
    switch (closer) {
        case 0x29: return 0x28;  // ) (
        case 0x5D: return 0x5B;  // ] [
        case 0x3011: return 0x3010;  // 】 【
        default: return -1;
    }
}

bool is_tail_trim(int cp) {
    switch (cp) {
        case 0x20: case 0x09: case 0x2D: case 0x2013: case 0x2014: case 0x5F:
        case 0x2E: case 0xB7: case 0x5B: case 0x5D: case 0x28: case 0x29:
        case 0x3010: case 0x3011:
            return true;
        default:
            return false;
    }
}

// Title tail trim: keep a closing bracket that has an opener earlier in the
// string; peel otherwise-unbalanced closing punctuation.
std::string trim_title_tail(std::string title) {
    while (!title.empty()) {
        DecodedCp d;
        if (!decode_tail(title, d)) break;
        if (!is_tail_trim(d.cp)) break;
        const int opener = paired_opener(d.cp);
        if (opener >= 0) {
            const size_t close_pos = rfind_cp(title, d.cp);
            const size_t open_pos = rfind_cp(title, opener);
            if (open_pos < close_pos) break;  // paired: keep
        }
        title.erase(title.size() - d.len);
    }
    return trim_right(title, kTrimChars);
}

std::pair<std::string, std::string> title_and_key(const std::string& seg_in) {
    std::string seg = trim_right(seg_in, kTrimChars);
    seg = trim_left(seg, kTrimChars);
    if (seg.empty()) return {"", ""};
    seg = strip_group_prefixes(seg);
    seg = strip_english_noise(seg);
    seg = strip_cjk_noise(seg);

    std::string title;
    for (char c : seg) title.push_back((c == '.' || c == '_') ? ' ' : c);
    title = collapse_spaces(title);
    {
        size_t i = 0;
        while (i < title.size()) {
            DecodedCp d;
            if (!decode_cp(title, i, d)) break;
            if (!is_tail_trim(d.cp)) break;
            i += d.len;
        }
        title = title.substr(i);
    }
    title = trim_title_tail(title);
    return {title, normalize_key_impl(title)};
}

// --------------------------------------------------------------------------
// LRU cache
// --------------------------------------------------------------------------

class ParseCache {
public:
    bool get(const std::string& name, ParsedRelease& out) {
        std::lock_guard<std::mutex> lock(mtx_);
        auto it = map_.find(name);
        if (it == map_.end()) return false;
        lru_.splice(lru_.begin(), lru_, it->second);
        out = it->second->second;
        return true;
    }

    void put(const std::string& name, const ParsedRelease& release) {
        std::lock_guard<std::mutex> lock(mtx_);
        auto it = map_.find(name);
        if (it != map_.end()) {
            lru_.splice(lru_.begin(), lru_, it->second);
            it->second->second = release;
            return;
        }
        lru_.emplace_front(name, release);
        map_.emplace(name, lru_.begin());
        if (lru_.size() > kCapacity) {
            const auto& old = lru_.back();
            map_.erase(old.first);
            lru_.pop_back();
        }
    }

private:
    static constexpr size_t kCapacity = 4096;
    std::mutex mtx_;
    std::list<std::pair<std::string, ParsedRelease>> lru_;
    std::unordered_map<std::string, decltype(lru_.begin())> map_;
};

ParseCache& cache() {
    static ParseCache instance;
    return instance;
}

ParsedRelease parse_impl(const std::string& name_in) {
    std::string name = trim_right(name_in, kTrimChars);
    name = trim_left(name, kTrimChars);
    ParsedRelease unknown;
    unknown.kind = KIND_UNKNOWN;
    if (name.empty()) return unknown;
    if (multi_season(name)) return unknown;

    const SeasonHit season = find_season(name);
    const EpHit ep = find_episode(name, season);
    const DateHit date = find_date(name);

    std::vector<int> cuts;
    if (season.start != -1) cuts.push_back(season.start);
    if (ep.start != -1) cuts.push_back(ep.start);
    if (date.start != -1) cuts.push_back(date.start);
    int cut = static_cast<int>(name.size());
    for (int c : cuts) if (c < cut) cut = c;

    ParsedRelease out;
    if (ep.start != -1) {
        int s;
        bool inferred;
        if (ep.has_embedded) {
            // Embedded season (S01E05 / 1x05) is carried verbatim, 0 included,
            // mirroring Python `embedded if embedded is not None`.
            s = ep.embedded;
            inferred = false;
        } else {
            s = season.start != -1 ? season.value : 0;
            inferred = (season.start == -1);
            if (s == 0) s = 1;
        }
        auto [title, key] = title_and_key(name.substr(0, static_cast<size_t>(cut)));
        out.key = key;
        out.title = title;
        out.kind = KIND_EPISODE;
        out.season = s;
        out.ep_start = ep.start_ep;
        if (ep.has_end) out.ep_end = ep.end_ep;
        out.season_inferred = inferred;
        return out;
    }
    if (date.start != -1) {
        auto [title, key] = title_and_key(name.substr(0, static_cast<size_t>(cut)));
        out.key = key;
        out.title = title;
        out.kind = KIND_DATE;
        out.date = date.iso;
        return out;
    }
    if (season.start != -1) {
        auto [title, key] = title_and_key(name.substr(0, static_cast<size_t>(cut)));
        out.key = key;
        out.title = title;
        out.kind = KIND_SEASON_PACK;
        out.season = season.value;
        return out;
    }
    auto [title, key] = title_and_key(name);
    out.key = key;
    out.title = title;
    out.kind = KIND_UNKNOWN;
    return out;
}

}  // namespace

ParsedRelease::EpisodeKey ParsedRelease::episode_key() const {
    EpisodeKey k;
    if (kind == KIND_DATE) {
        k.type = EpisodeKey::Type::Date;
        k.date = date.value_or("");
        return k;
    }
    if (!ep_start.has_value()) {
        k.type = EpisodeKey::Type::Pack;
        return k;
    }
    if (ep_end.has_value() && *ep_end != *ep_start) {
        k.type = EpisodeKey::Type::Range;
        k.a = *ep_start;
        k.b = *ep_end;
        return k;
    }
    k.type = EpisodeKey::Type::Ep;
    k.a = *ep_start;
    return k;
}

std::string internal::normalize_key(const std::string& title) {
    return normalize_key_impl(title);
}

namespace {
// Seed names longer than this are parsed directly and never cached, so a flood
// of distinct oversized names cannot pile long strings into the LRU.
constexpr size_t kCacheNameLimit = 4096;

ParsedRelease compute(const std::string& name) {
    ParsedRelease result;
    try {
        result = parse_impl(name);
    } catch (const std::exception&) {
        result.kind = KIND_UNKNOWN;
    }
    return result;
}
}  // namespace

ParsedRelease parse_release(const std::string& name) {
    if (name.size() > kCacheNameLimit) return compute(name);
    ParsedRelease cached;
    if (cache().get(name, cached)) return cached;
    ParsedRelease result = compute(name);
    cache().put(name, result);
    return result;
}

ParsedFiles parse_files(const std::vector<std::string>& names) {
    const auto [seasons, episodes] = collect_files(names);
    ParsedFiles out;
    out.episodes = episodes;
    if (seasons.size() == 1) out.season = *seasons.begin();
    return out;
}

ParsedRelease refine_with_files(const ParsedRelease& parsed,
                                const std::vector<std::string>& files) {
    // Name markers win over file inference: explicit episode / date results and
    // keyless releases are never rewritten.
    if (parsed.kind == KIND_EPISODE || parsed.kind == KIND_DATE || parsed.key.empty()) {
        return parsed;
    }
    const auto [seasons, episodes] = collect_files(files);
    if (episodes.empty()) return parsed;
    // Cross-directory multi-season pack: do not collapse into one season.
    if (seasons.size() > 1) return parsed;

    ParsedRelease out = parsed;
    out.kind = KIND_EPISODE;
    const int start = episodes.front();
    const int end = episodes.back();
    out.ep_start = start;
    out.ep_end = (end != start) ? std::optional<int>{end} : std::nullopt;
    if (parsed.season.has_value()) {
        // Name-side season marker is kept; inferred flag stays as the name-side
        // parse set it.
    } else {
        out.season = seasons.empty() ? std::optional<int>{1}
                                   : std::optional<int>{*seasons.begin()};
        out.season_inferred = true;
    }
    return out;
}

}  // namespace auto_qb::tvshows
