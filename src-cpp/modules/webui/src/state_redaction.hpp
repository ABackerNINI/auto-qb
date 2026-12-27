#pragma once

// Redaction rule for /api/state payloads.  Single source of truth for the DOM
// path (redact_node in state_protocol.cpp) and the direct writer
// (state_body_writer.cpp): both must mask the same bytes.
//
// Rule (unchanged since the DOM implementation):
//  - an object member that is a string gets masked when its key contains one of
//    the sensitive substrings (case-insensitive): a non-empty value other than
//    "********" becomes "********";
//  - otherwise, a value holding "://" and an '@' inside the authority (after
//    the first "://", up to the next '/', '?' or '#') has the userinfo
//    replaced by "***" (unless it already is "***");
//  - nested objects/arrays are walked; string *array elements* (tags, members)
//    are never masked.
// The functions work on views and reuse a caller-owned scratch string so the
// writer pays no allocation for the common "unchanged" case.

#include <cctype>
#include <string>
#include <string_view>

namespace auto_qb::webui::state_redaction {

inline char lower_ascii(char c) noexcept {
    return static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
}

// True when `key` contains a sensitive substring, ignoring ASCII case.
// Equivalent to matching against a lower-cased copy of the key.
inline bool key_is_sensitive(std::string_view key) noexcept {
    static constexpr std::string_view kParts[] = {
        "password", "passwd", "passkey", "token", "secret", "cookie",
        "authkey", "api_key", "authorization"};
    for (const std::string_view part : kParts) {
        if (part.size() > key.size()) continue;
        for (std::size_t i = 0; i + part.size() <= key.size(); ++i) {
            std::size_t j = 0;
            while (j < part.size() && lower_ascii(key[i + j]) == part[j]) ++j;
            if (j == part.size()) return true;
        }
    }
    return false;
}

// Masks the userinfo of the first "://" URL in `value`.  Returns true and
// fills `out` with the rewritten text only when something is masked; the
// caller then keeps using `value` unchanged.
inline bool mask_url_userinfo(std::string_view value, std::string& out) {
    static constexpr std::string_view kMarker = "://";
    const auto scheme = value.find(kMarker);
    if (scheme == std::string_view::npos) return false;
    const auto authority = scheme + kMarker.size();
    const auto end = value.find_first_of("/?#", authority);
    const std::size_t authority_end =
        end == std::string_view::npos ? value.size() : end;
    const auto at = value.find('@', authority);
    if (at == std::string_view::npos || at >= authority_end ||
        at <= authority) {
        return false;
    }
    if (value.compare(authority, at - authority, "***") == 0) return false;
    out.assign(value.data(), authority);
    out += "***";
    out.append(value.data() + at, value.size() - at);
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
    // Cheap rejection first: the URL rule needs an '@' somewhere.
    if (value.find('@') != std::string_view::npos &&
        value.find("://") != std::string_view::npos &&
        mask_url_userinfo(value, out)) {
        return out;
    }
    return value;
}

}  // namespace auto_qb::webui::state_redaction
