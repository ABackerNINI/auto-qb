#pragma once

// Redaction rule for /api/state payloads.  Single source of truth for the DOM
// path (redact_node in state_protocol.cpp) and the direct writer
// (state_body_writer.cpp): both must mask the same bytes.
//
// Rule:
//  - an object member that is a string gets masked when its key contains one of
//    the sensitive substrings (case-insensitive): a non-empty value other than
//    "********" becomes "********";
//  - otherwise, URL values are masked: the userinfo of the first "://" URL
//    authority (after the first "://", up to the next '/' or '#', ending at the
//    last literal '@' or after the last "%40") is replaced by "***" / "***@"
//    plus hostname (unless already "***"), and query/fragment credentials are
//    masked with the same rule /api/search uses
//    (url_credential_redaction.hpp: tracker-like fields and magnet URLs mask
//    every query value, other fields mask keys matching passkey/token/...);
//    benign fragments are preserved (unlike /api/search, which drops them);
//  - nested objects/arrays are walked; string *array elements* (tags, members)
//    are never masked.
// The functions work on views and reuse a caller-owned scratch string so the
// writer pays no allocation for the common "unchanged" case.

#include <cctype>
#include <string>
#include <string_view>

#include "url_credential_redaction.hpp"

namespace auto_qb::webui::state_redaction {

inline char lower_ascii(char c) noexcept {
    return static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
}

inline bool is_alnum(char c) noexcept {
    const char low = lower_ascii(c);
    return (low >= 'a' && low <= 'z') || (low >= '0' && low <= '9');
}

// Case-insensitive substring match requiring ASCII alphanumeric boundaries on
// both sides, so "auth" matches "auth"/"user_auth" but not "authority".
inline bool contains_ascii_ci_with_boundary(std::string_view key,
                                            std::string_view part) noexcept {
    if (part.empty() || part.size() > key.size()) return false;
    for (std::size_t i = 0; i + part.size() <= key.size(); ++i) {
        if (url_credentials::find_ascii_ci(key.substr(i, part.size()), part) !=
            0) {
            continue;
        }
        if (i > 0 && is_alnum(key[i - 1])) continue;
        const std::size_t end = i + part.size();
        if (end < key.size() && is_alnum(key[end])) continue;
        return true;
    }
    return false;
}

// True when `key` contains a sensitive substring, ignoring ASCII case.
// Equivalent to matching against a lower-cased copy of the key.
inline bool key_is_sensitive(std::string_view key) noexcept {
    static constexpr std::string_view kParts[] = {
        "password", "passwd", "passkey", "token", "secret", "cookie",
        "authkey", "api_key", "apikey", "authorization", "session", "pwd",
        "credential", "access_key", "secret_key", "signature"};
    for (const std::string_view part : kParts) {
        if (url_credentials::contains_ascii_ci(key, part)) return true;
    }
    // Generic credential fragments require ASCII alphanumeric word boundaries
    // so benign keys like "authority" / "author" / "passport" stay intact.
    static constexpr std::string_view kBoundaryParts[] = {"auth", "pass"};
    for (const std::string_view part : kBoundaryParts) {
        if (contains_ascii_ci_with_boundary(key, part)) return true;
    }
    return false;
}

// Applies the /api/state URL rule (userinfo + /api/search query credentials,
// including credentials inside retained fragments) in one pass into
// caller-owned `out`.  Returns true and fills `out` only when something is
// masked; the caller then keeps using `value` unchanged.
inline bool mask_state_url(std::string_view value, bool tracker_field,
                           std::string& out) {
    static constexpr std::string_view kMarker = "://";
    const std::size_t scheme = value.find(kMarker);
    const bool magnet_url = url_credentials::is_magnet_url(value);
    const std::size_t authority =
        scheme == std::string_view::npos ? 0 : scheme + kMarker.size();
    const std::size_t fragment = value.find('#', authority);
    const std::size_t fragment_end =
        fragment == std::string_view::npos ? value.size() : fragment;
    const std::size_t authority_mark =
        scheme == std::string_view::npos ? std::string_view::npos
                                         : value.find_first_of("/?#", authority);

    // Only the primary "://" authority carries userinfo.  Magnet URIs have no
    // authority, so a nested "tr=http://u:p@host" inside their query must not
    // be mistaken for one.  '?' inside userinfo stays part of the authority.
    // The last literal '@' bounds the host when an unencoded password contains
    // '@' (F2); encoded userinfo keeps "***@host" to match mask_tracker_url
    // ingestion and site binding (F11).
    std::size_t at = std::string_view::npos;
    std::size_t encoded_end = std::string_view::npos;
    bool mask_userinfo = false;
    bool encoded_userinfo = false;
    if (scheme != std::string_view::npos && !magnet_url) {
        const std::size_t primary_limit =
            url_credentials::authority_limit(value, authority);
        at = url_credentials::find_last_at_in_authority(value, authority,
                                                        primary_limit);
        if (at != std::string_view::npos && at > authority &&
            at < primary_limit &&
            value.compare(authority, at - authority, "***") != 0) {
            mask_userinfo = true;
        } else if (at == std::string_view::npos &&
                   url_credentials::bare_url_hides_encoded_userinfo(value)) {
            // Percent-encoded userinfo has no literal '@'; mask through the
            // last "%40" and retain the hostname, matching mask_search_url.
            mask_userinfo = true;
            encoded_userinfo = true;
            // End the encoded authority at '/', '?' or '#' so a query without
            // a slash is preserved rather than swallowed (matches /api/search).
            encoded_end = value.find_first_of("/?#", authority);
            const std::size_t end =
                encoded_end == std::string_view::npos ? value.size()
                                                      : encoded_end;
            at = url_credentials::encoded_userinfo_host_start(value, authority,
                                                              end);
        }
    }

    // Query start never precedes the primary '@' (F1) or the 'magnet:' prefix
    // (F14); 'magnet:' is only recognized as a prefix, never searched inside
    // another URL's query or fragment (F21).
    std::size_t query_start = std::string_view::npos;
    std::size_t query_from = std::string_view::npos;
    if (magnet_url) {
        query_from = 7;
    } else if (scheme != std::string_view::npos) {
        query_from = encoded_userinfo
                         ? encoded_end
                         : (mask_userinfo
                                ? at + 1
                                : (authority_mark != std::string_view::npos &&
                                           authority_mark < fragment_end
                                       ? authority_mark
                                       : authority));
    }
    if (query_from != std::string_view::npos && query_from < fragment_end) {
        const std::size_t rel =
            value.substr(query_from, fragment_end - query_from).find('?');
        if (rel != std::string_view::npos) query_start = query_from + rel;
    }
    if (!encoded_userinfo && mask_userinfo &&
        query_start != std::string_view::npos && at >= query_start) {
        mask_userinfo = false;
    }
    const std::size_t query_end = fragment_end;
    const std::string_view query =
        query_start == std::string_view::npos
            ? std::string_view()
            : value.substr(query_start + 1, query_end - query_start - 1);
    const std::string_view fragment_text =
        fragment == std::string_view::npos ? std::string_view()
                                           : value.substr(fragment + 1);
    // Magnet URIs often carry site-specific tracker query params even under
    // generic JSON keys; treat them like tracker fields.
    const bool mask_all =
        tracker_field || url_credentials::url_is_tracker_like(value);

    std::string masked_query;
    bool mask_query = false;
    if (url_credentials::query_needs_masking(query, mask_all)) {
        masked_query = url_credentials::mask_query(query, mask_all);
        mask_query = masked_query != query;
    }
    // One shared pass over the retained fragment (F24/F25/F27): credential
    // keys, bare nested URLs with userinfo, percent-encoded URLs and
    // '&;'-separated combinations are all masked without short-circuiting.
    std::string masked_fragment;
    bool mask_fragment = false;
    if (url_credentials::query_needs_masking(fragment_text, mask_all)) {
        masked_fragment =
            url_credentials::mask_fragment(fragment_text, mask_all);
        mask_fragment = masked_fragment != fragment_text;
    }
    if (!mask_userinfo && !mask_query && !mask_fragment) return false;

    // Assemble disjoint slices exactly once so no part of `value` is ever
    // copied verbatim after masking.
    const std::size_t head_end =
        query_start != std::string_view::npos
            ? query_start
            : (fragment != std::string_view::npos ? fragment : value.size());
    out.clear();
    if (mask_userinfo) {
        out.append(value.substr(0, authority));
        out += encoded_userinfo ? "***@" : "***";
        if (head_end > at) out.append(value.substr(at, head_end - at));
    } else {
        out.append(value.substr(0, head_end));
    }
    if (query_start != std::string_view::npos) {
        out.push_back('?');
        if (mask_query) {
            out += masked_query;
        } else {
            out.append(value.substr(query_start + 1,
                                    query_end - query_start - 1));
        }
    }
    if (fragment != std::string_view::npos) {
        out.push_back('#');
        if (mask_fragment) {
            out += masked_fragment;
        } else {
            out.append(fragment_text);
        }
    }
    return true;
}

// A string object-member `value` stored under `key` after the redaction rule.
// The returned view aliases `value` when nothing is masked, otherwise `out`.
inline std::string_view mask_member(std::string_view key,
                                    std::string_view value,
                                    std::string& out) {
    static constexpr std::string_view kMask = "********";
    if (key_is_sensitive(key)) {
        if (!value.empty() && value != kMask) {
            out.assign(kMask);
            return out;
        }
        return value;
    }
    // Cheap rejection first: the URL rules need a URL shape plus a credential
    // marker ('@', '?', '#' or encoded userinfo '%40').
    if (url_credentials::value_needs_url_redaction(value) &&
        url_credentials::looks_like_url(value) &&
        mask_state_url(value, url_credentials::tracker_like_key(key), out)) {
        return out;
    }
    return value;
}

}  // namespace auto_qb::webui::state_redaction
