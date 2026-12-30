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

// End of the primary authority.  With no literal '@', or when the first '@'
// precedes the first '?', the authority stops at the first '/?#' — a '?' after
// the host starts the query even if the query carries '/' (F1/F2) or '@' (F5).
// When '?' precedes the first '@', it belongs to userinfo (F26 q_in_userinfo);
// scanning resumes after that '@' for the next '/?#' so embedded '@' in an
// unencoded password is covered without treating a query '@' as the host (F9).
inline std::size_t authority_limit(std::string_view value,
                                   std::size_t authority) noexcept {
    if (authority >= value.size()) return value.size();
    const std::size_t base_end = value.find_first_of("/#", authority);
    const std::size_t limit =
        base_end == std::string_view::npos ? value.size() : base_end;
    const std::string_view auth = value.substr(authority, limit - authority);
    const std::size_t at = auth.find('@');
    const std::size_t question = auth.find('?');
    if (at == std::string_view::npos || question == std::string_view::npos ||
        at < question) {
        return question == std::string_view::npos ? limit
                                                  : authority + question;
    }
    const std::size_t after_at =
        value.find_first_of("/?#", authority + at + 1);
    return after_at == std::string_view::npos ? value.size() : after_at;
}

// Last '@' inside the primary authority [authority, limit) — RFC 3986's host
// separator when an unencoded password embeds literal '@' (issue
// 26-12-31-0446 F2).  The first '@' would leave credential bytes behind in
// "***@ssword@host".
inline std::size_t find_last_at_in_authority(std::string_view value,
                                             std::size_t authority,
                                             std::size_t limit) noexcept {
    if (limit <= authority) return std::string_view::npos;
    const std::size_t rel =
        value.substr(authority, limit - authority).rfind('@');
    return rel == std::string_view::npos ? std::string_view::npos
                                         : authority + rel;
}

// Start of the hostname after percent-encoded userinfo (last "%40" in the
// authority), matching infra.utils._split_url's rsplit("%40", 1).  Encoded
// userinfo is masked as "***@host" rather than "***" so Python's ingestion
// (mask_tracker_url), site binding and both response maskers agree (F11).
inline std::size_t encoded_userinfo_host_start(std::string_view value,
                                               std::size_t authority,
                                               std::size_t end) noexcept {
    if (end <= authority) return std::string_view::npos;
    std::size_t last = std::string_view::npos;
    for (std::size_t i = authority; i + 3 <= end; ++i) {
        if (lower_ascii(value[i]) == '%' && value[i + 1] == '4' &&
            value[i + 2] == '0') {
            last = i;
        }
    }
    return last == std::string_view::npos ? std::string_view::npos : last + 3;
}

// Cheap pre-gate for /api/state URL redaction (DOM path and direct writer).
// A primary authority with percent-encoded userinfo may carry no literal
// '@', '?' or '#', so '%40' must also route the value through mask_state_url.
inline bool value_needs_url_redaction(std::string_view value) noexcept {
    return value.find('@') != std::string_view::npos ||
           value.find('?') != std::string_view::npos ||
           value.find('#') != std::string_view::npos ||
           contains_ascii_ci(value, "%40");
}

inline int hex_digit(char c) noexcept {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

// Percent-decodes `%XX` escapes (malformed escapes stay verbatim) so encoded
// nested credentials can be checked with the same query rules.
inline std::string percent_decode(std::string_view value) {
    std::string decoded;
    decoded.reserve(value.size());
    for (std::size_t i = 0; i < value.size(); ++i) {
        if (value[i] == '%' && i + 2 < value.size()) {
            const int hi = hex_digit(value[i + 1]);
            const int lo = hex_digit(value[i + 2]);
            if (hi >= 0 && lo >= 0) {
                decoded.push_back(static_cast<char>(hi * 16 + lo));
                i += 2;
                continue;
            }
        }
        decoded.push_back(value[i]);
    }
    return decoded;
}

inline bool query_needs_masking(std::string_view query, bool tracker_field);

// True when a query value itself hides an encoded credential pair, encoded
// nested URL or percent-encoded userinfo (e.g. ?redirect=passkey%3DSECRET).
// Decoding and re-running the query rules keeps this aligned with bare
// segments (F25/F31) without masking benign percent-encoded text.
inline bool query_value_hides_encoded_secret(std::string_view value) {
    if (contains_ascii_ci(value, "%3f") ||
        contains_ascii_ci(value, "%3a%2f%2f") ||
        bare_url_hides_encoded_userinfo(value)) {
        return true;
    }
    if (contains_ascii_ci(value, "%3d") || contains_ascii_ci(value, "%26")) {
        return query_needs_masking(percent_decode(value), false);
    }
    return false;
}

// True when a query value hides a nested URL, percent-encoded userinfo, or a
// percent-encoded credential pair (e.g. ?redirect=passkey%3DSECRET).
inline bool query_value_hides_url(std::string_view value) {
    return query_value_hides_encoded_secret(value) ||
           (looks_like_url(value) &&
            (value.find('@') != std::string_view::npos ||
             value.find('?') != std::string_view::npos));
}

// True when a '&;'-delimited segment is itself a bare nested URL carrying
// userinfo or a query string; its '=' belongs to the nested URL, not to a
// fragment-level credential key (F22/F27).
inline bool segment_is_bare_url(std::string_view segment) noexcept {
    return looks_like_url(segment) &&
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

// True when a query string (without leading '?') contains any value that must
// be masked.  For tracker-like fields any non-empty query qualifies.
inline bool query_needs_masking(std::string_view query,
                                bool tracker_field) {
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

// Recursion budget for nested URLs.  Every nested step consumes input, so a
// high cap covers deep nesting; reaching it masks unparsed nested values as
// "***" instead of leaking them.
inline constexpr int kMaxNestingDepth = 32;

inline std::string mask_search_url(const std::string& raw, bool tracker_field,
                                   int depth = kMaxNestingDepth);

// Masks credential values in a query string (without leading '?'), preserving
// key names, separators and non-credential values.  Each '&;'-delimited segment
// is classified independently (F24/F27), so a retained fragment can carry both
// credential keys and bare nested URLs.  Nested/percent-encoded URL values are
// masked too.
inline std::string mask_query(std::string_view query, bool tracker_field,
                              int depth = kMaxNestingDepth) {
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
            } else if (segment_is_bare_url(segment)) {
                // Bare nested URL in a retained fragment (F22/F27).
                if (depth > 0) {
                    masked_query += mask_search_url(
                        std::string(segment), url_is_tracker_like(segment),
                        depth - 1);
                } else {
                    masked_query += "***";
                }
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
            if (mask_value || query_value_hides_encoded_secret(val)) {
                masked_query += "***";
            } else if (looks_like_url(val)) {
                if (depth > 0) {
                    masked_query += mask_search_url(std::string(val),
                                                    url_is_tracker_like(val),
                                                    depth - 1);
                } else {
                    masked_query += "***";
                }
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
        // '?' inside userinfo stays in the authority (F26), but a query
        // without a path must not extend it (F1/F2/F5); encoded userinfo only
        // applies when no literal '@' is present (F6).
        const std::size_t authority =
            authority_limit(value, scheme_end + 3);
        const std::size_t at =
            find_last_at_in_authority(value, scheme_end + 3, authority);
        if (at != std::string_view::npos) {
            value.replace(scheme_end + 3, at - scheme_end - 3, "***");
        } else if (bare_url_hides_encoded_userinfo(value)) {
            // Percent-encoded userinfo in the authority has no literal '@';
            // keep the hostname after the last "%40" as "***@host" (F11).
            const std::size_t encoded_end =
                value.find_first_of("/?#", scheme_end + 3);
            const std::size_t end = encoded_end == std::string::npos
                                        ? value.size()
                                        : encoded_end;
            const std::size_t host_start =
                encoded_userinfo_host_start(value, scheme_end + 3, end);
            value.replace(scheme_end + 3, host_start - scheme_end - 3, "***@");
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
                                 bool mask_all,
                                 int depth = kMaxNestingDepth) {
    if (fragment_text.empty()) return std::string(fragment_text);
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
        } else if (segment_is_bare_url(segment)) {
            if (depth > 0) {
                pre += mask_search_url(std::string(segment),
                                       mask_all || url_is_tracker_like(segment),
                                       depth - 1);
            } else {
                pre += "***";
            }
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
        const std::size_t authority =
            authority_limit(raw, scheme_end + 3);
        if (find_last_at_in_authority(raw, scheme_end + 3, authority) !=
            std::string_view::npos)
            return true;
        if (bare_url_hides_encoded_userinfo(raw)) return true;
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
