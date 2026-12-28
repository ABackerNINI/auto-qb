#pragma once

// Single source of truth for URL credential masking, shared by /api/search
// (mask_search_credentials in module.cpp) and /api/state (state_redaction.hpp
// for the DOM path and state_body_writer.cpp for the direct writer).
// Extracted for issue 26-12-27-0305: /api/state used to mask only userinfo and
// left tracker query-string secrets (e.g. ?passkey=abc) in clear text while
// /api/search already masked them.

#include <algorithm>
#include <cctype>
#include <string>
#include <string_view>

namespace auto_qb::webui::url_credentials {

inline char lower_ascii(char c) noexcept {
    return static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
}

inline std::string lower_ascii(std::string value) {
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char ch) { return static_cast<char>(std::tolower(ch)); });
    return value;
}

inline std::size_t find_ascii_ci(std::string_view haystack,
                                 std::string_view needle) noexcept {
    if (needle.empty() || needle.size() > haystack.size())
        return std::string_view::npos;
    for (std::size_t i = 0; i + needle.size() <= haystack.size(); ++i) {
        std::size_t j = 0;
        while (j < needle.size() && lower_ascii(haystack[i + j]) == needle[j]) ++j;
        if (j == needle.size()) return i;
    }
    return std::string_view::npos;
}

inline bool contains_ascii_ci(std::string_view haystack,
                              std::string_view needle) noexcept {
    return find_ascii_ci(haystack, needle) != std::string_view::npos;
}

// Query keys carrying credentials.
inline bool query_key_is_credential(std::string_view key) noexcept {
    static constexpr std::string_view kFragments[] = {
        "passkey", "authkey", "authorization", "auth", "token", "secret",
        "password", "passwd", "pass", "pwd", "apikey", "api_key",
        "access_key", "secret_key", "credential", "session", "cookie",
        "signature", "sig", "uid", "sid", "key",
    };
    for (const std::string_view fragment : kFragments) {
        if (contains_ascii_ci(key, fragment)) return true;
    }
    return false;
}

// Tracker/announce/magnet fields mask every query value, not just keys that
// look like credentials (qB tracker URLs often use site-specific names).
inline bool tracker_like_key(std::string_view key) noexcept {
    return contains_ascii_ci(key, "tracker") ||
           contains_ascii_ci(key, "announce") ||
           contains_ascii_ci(key, "magnet");
}

inline bool is_magnet_url(std::string_view value) noexcept {
    return value.size() >= 7 && contains_ascii_ci(value.substr(0, 7), "magnet:");
}

inline bool url_is_tracker_like(std::string_view value) noexcept {
    return is_magnet_url(value) || contains_ascii_ci(value, "/announce") ||
           contains_ascii_ci(value, "tracker");
}

inline bool looks_like_url(std::string_view value) noexcept {
    return value.find("://") != std::string_view::npos || is_magnet_url(value);
}

// True when a query value hides a nested URL or a percent-encoded URL with
// credentials (e.g. ?redirect=https://host/announce?passkey=SECRET or tr=...%3Fpasskey%3D...).
inline bool query_value_hides_url(std::string_view value) noexcept {
    if (contains_ascii_ci(value, "%3f") || contains_ascii_ci(value, "%3a%2f%2f")) {
        return true;
    }
    return looks_like_url(value) &&
           (value.find('@') != std::string_view::npos ||
            value.find('?') != std::string_view::npos);
}

// True when a '&;'-delimited segment is itself a bare nested URL carrying
// userinfo or a query string; its '=' belongs to the nested URL, not to a
// fragment-level credential key (F22/F27).
inline bool segment_is_bare_url(std::string_view segment,
                                int depth = 2) noexcept {
    return depth > 0 && looks_like_url(segment) &&
           (segment.find('@') != std::string_view::npos ||
            segment.find('?') != std::string_view::npos);
}

// True for a segment without '=' that hides a percent-encoded URL/credential
// (F25/F31: %3d covers "?passkey%3DSECRET" and "#passkey%3DSECRET").
inline bool bare_segment_needs_masking(std::string_view segment) noexcept {
    return contains_ascii_ci(segment, "%3f") ||
           contains_ascii_ci(segment, "%3a%2f%2f") ||
           contains_ascii_ci(segment, "%3d") ||
           contains_ascii_ci(segment, "%40");
}

// True when a bare nested URL hides percent-encoded userinfo in its authority
// (F32: #https://u%3Ap%40other/y?passkey=SECRET).
inline bool bare_url_hides_encoded_userinfo(
    std::string_view segment) noexcept {
    const std::size_t scheme = segment.find("://");
    if (scheme == std::string_view::npos) return false;
    const std::size_t authority = scheme + 3;
    const std::size_t end = segment.find_first_of("/?#", authority);
    const std::string_view host = segment.substr(
        authority,
        end == std::string_view::npos ? std::string_view::npos
                                      : end - authority);
    return contains_ascii_ci(host, "%40");
}

// True when a query string (without leading '?') contains any value that must
// be masked.  For tracker-like fields any non-empty query qualifies.
inline bool query_needs_masking(std::string_view query,
                                bool tracker_field) noexcept {
    if (query.empty()) return false;
    if (tracker_field) return true;
    std::size_t segment_start = 0;
    while (true) {
        const std::size_t separator = query.find_first_of("&;", segment_start);
        const std::size_t segment_end =
            separator == std::string_view::npos ? query.size() : separator;
        const std::string_view segment =
            query.substr(segment_start, segment_end - segment_start);
        if (segment_is_bare_url(segment)) return true;
        const std::size_t equals = segment.find('=');
        if (equals != std::string_view::npos) {
            const std::string_view key = segment.substr(0, equals);
            if (query_key_is_credential(key) ||
                query_value_hides_url(segment.substr(equals + 1))) {
                return true;
            }
        } else if (bare_segment_needs_masking(segment)) {
            return true;
        }
        if (separator == std::string_view::npos) break;
        segment_start = separator + 1;
    }
    return false;
}

inline std::string mask_search_url(const std::string& raw, bool tracker_field,
                                   int depth = 2);

// Masks credential values in a query string (without leading '?'), preserving
// key names, separators and non-credential values.  Each '&;'-delimited segment
// is classified independently (F24/F27), so a retained fragment can carry both
// credential keys and bare nested URLs.  Nested/percent-encoded URL values are
// masked too.
inline std::string mask_query(std::string_view query, bool tracker_field,
                              int depth = 2) {
    std::string masked_query;
    std::size_t segment_start = 0;
    bool first = true;
    while (true) {
        const std::size_t separator = query.find_first_of("&;", segment_start);
        const std::size_t segment_end =
            separator == std::string_view::npos ? query.size() : separator;
        const std::string_view segment =
            query.substr(segment_start, segment_end - segment_start);
        if (!first) masked_query.push_back(query[segment_start - 1]);
        first = false;
        const std::size_t equals = segment.find('=');
        if (equals == std::string_view::npos) {
            if (bare_segment_needs_masking(segment)) {
                masked_query += "***";
            } else if (segment_is_bare_url(segment, depth)) {
                // Bare nested URL in a retained fragment (F22/F27).
                masked_query += mask_search_url(
                    std::string(segment), url_is_tracker_like(segment),
                    depth - 1);
            } else {
                masked_query.append(segment);
            }
        } else {
            const std::string_view key = segment.substr(0, equals);
            const std::string_view val = segment.substr(equals + 1);
            const bool mask_value =
                tracker_field || query_key_is_credential(key);
            masked_query.append(key);
            masked_query.push_back('=');
            if (mask_value) {
                masked_query += "***";
            } else if (contains_ascii_ci(val, "%3f") ||
                       contains_ascii_ci(val, "%3a%2f%2f")) {
                masked_query += "***";
            } else if (depth > 0 && looks_like_url(val)) {
                masked_query += mask_search_url(std::string(val),
                                                url_is_tracker_like(val),
                                                depth - 1);
            } else {
                masked_query.append(val);
            }
        }
        if (separator == std::string_view::npos) break;
        segment_start = separator + 1;
    }
    return masked_query;
}

// /api/search's URL rule (behaviour preserved verbatim except hardening):
// drop the '#' fragment, replace the first "://" authority userinfo with
// "***", then mask query values via mask_query.
inline std::string mask_search_url(const std::string& raw, bool tracker_field,
                                   int depth) {
    const bool mask_all = tracker_field || url_is_tracker_like(raw);
    if (raw.empty() || !looks_like_url(raw)) return raw;

    std::string value = raw;
    const std::size_t fragment = value.find('#');
    if (fragment != std::string::npos) value.resize(fragment);

    const std::size_t scheme_end = value.find("://");
    if (scheme_end != std::string::npos) {
        // Bound the authority by '/#' (not '/?') so '?' inside userinfo does
        // not end it; matches state_redaction.hpp (F26).
        const std::size_t authority_end =
            value.find_first_of("/#", scheme_end + 3);
        const std::size_t authority =
            authority_end == std::string::npos ? value.size() : authority_end;
        const std::size_t at = value.find('@', scheme_end + 3);
        if (at != std::string::npos && at < authority) {
            value.replace(scheme_end + 3, at - scheme_end - 3, "***");
        }
    }

    const std::size_t query_start = value.find('?');
    if (query_start == std::string::npos) return value;
    return value.substr(0, query_start + 1) +
           mask_query(std::string_view(value).substr(query_start + 1),
                      mask_all, depth);
}

// Masks a retained /api/state URL fragment (F24/F25/F27).  Each '&;'-delimited
// segment that is itself a bare nested URL is first masked as a URL (so its
// userinfo and query credentials are covered before '=' splitting), then the
// whole fragment goes through mask_query for credential keys and encoded URLs.
inline std::string mask_fragment(std::string_view fragment_text,
                                 bool mask_all, int depth = 2) {
    if (fragment_text.empty() || depth <= 0)
        return std::string(fragment_text);
    std::string pre;
    pre.reserve(fragment_text.size());
    std::size_t segment_start = 0;
    bool first = true;
    while (true) {
        const std::size_t separator =
            fragment_text.find_first_of("&;", segment_start);
        const std::size_t segment_end =
            separator == std::string_view::npos ? fragment_text.size()
                                                : separator;
        const std::string_view segment = fragment_text.substr(
            segment_start, segment_end - segment_start);
        if (!first) pre.push_back(fragment_text[segment_start - 1]);
        first = false;
        if (bare_url_hides_encoded_userinfo(segment)) {
            // Literal '@' is absent, so mask_search_url cannot see encoded
            // userinfo; mask the whole nested URL (F32).
            pre += "***";
        } else if (segment_is_bare_url(segment, depth)) {
            pre += mask_search_url(std::string(segment),
                                   mask_all || url_is_tracker_like(segment),
                                   depth - 1);
        } else {
            pre.append(segment);
        }
        if (separator == std::string_view::npos) break;
        segment_start = separator + 1;
    }
    return mask_query(pre, mask_all, depth);
}

// True when /api/search's URL masker would change `raw`.
inline bool search_url_needs_masking(const std::string& raw,
                                     bool tracker_field) {
    const bool mask_all = tracker_field || url_is_tracker_like(raw);
    if (raw.empty() || !looks_like_url(raw)) return false;

    const std::size_t scheme_end = raw.find("://");
    if (scheme_end != std::string::npos) {
        const std::size_t authority_end =
            raw.find_first_of("/#", scheme_end + 3);
        const std::size_t authority =
            authority_end == std::string::npos ? raw.size() : authority_end;
        const std::size_t at = raw.find('@', scheme_end + 3);
        if (at != std::string::npos && at < authority) return true;
    }

    const std::size_t query_start = raw.find('?');
    if (query_start == std::string::npos) return false;
    const std::size_t query_end = raw.find('#', query_start);
    const std::string_view query = std::string_view(raw).substr(
        query_start + 1,
        query_end == std::string_view::npos ? std::string_view::npos
                                            : query_end - query_start - 1);
    return query_needs_masking(query, mask_all);
}

}  // namespace auto_qb::webui::url_credentials
