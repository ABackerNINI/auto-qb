#include "gtm/units.hpp"

#include <algorithm>
#include <array>
#include <cctype>
#include <charconv>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <string_view>
#include <utility>

namespace gtm::units {
namespace {

constexpr std::array<std::pair<std::string_view, std::uint64_t>, 5> kSizeScale{{
    {"B", 1ULL},
    {"KIB", 1024ULL},
    {"MIB", 1024ULL * 1024ULL},
    {"GIB", 1024ULL * 1024ULL * 1024ULL},
    {"TIB", 1024ULL * 1024ULL * 1024ULL * 1024ULL},
}};

constexpr std::array<std::pair<char, double>, 4> kDurationScale{{
    {'S', 1.0}, {'M', 60.0}, {'H', 3600.0}, {'D', 86400.0},
}};

std::string_view trim(std::string_view text) {
    while (!text.empty() && std::isspace(static_cast<unsigned char>(text.front())) != 0) {
        text.remove_prefix(1);
    }
    while (!text.empty() && std::isspace(static_cast<unsigned char>(text.back())) != 0) {
        text.remove_suffix(1);
    }
    return text;
}

// 只放行 [\d.]+, 防 "nan"/"inf"/"1e3" 等, 再自行做有限性检查。
bool is_plain_number(std::string_view text) {
    if (text.empty()) {
        return false;
    }
    bool dot = false;
    for (const char ch : text) {
        if (ch == '.') {
            if (dot) {
                return false;
            }
            dot = true;
        } else if (ch < '0' || ch > '9') {
            return false;
        }
    }
    return true;
}

std::optional<double> number(std::string_view text) {
    if (!is_plain_number(text)) {
        return std::nullopt;
    }
    // std::from_chars 对 double 在 MSVC 上可用; 不用 strtod 免受 locale 影响。
    double value = 0.0;
    const char* begin = text.data();
    const char* end = text.data() + text.size();
    const auto result = std::from_chars(begin, end, value);
    if (result.ec != std::errc{} || result.ptr != end || !std::isfinite(value)) {
        return std::nullopt;
    }
    return value;
}

std::optional<std::uint64_t> whole_bytes(double raw) {
    if (!std::isfinite(raw) || raw < 0.0 || raw > static_cast<double>(std::numeric_limits<std::uint64_t>::max())) {
        return std::nullopt;
    }
    const double rounded = std::floor(raw);
    if (rounded != raw) {
        return std::nullopt;  // 非整字节拒绝, 不静默截断 (GTM units._as_int_bytes)
    }
    return static_cast<std::uint64_t>(rounded);
}

// 允许 [KMGTP]?i?B 但查表只允许二进制阶梯; 十进制 MB 等查不到即拒。
std::optional<std::uint64_t> size_unit_scale(std::string_view unit) {
    std::string upper;
    upper.reserve(unit.size());
    for (const char ch : unit) {
        upper.push_back(static_cast<char>(std::toupper(static_cast<unsigned char>(ch))));
    }
    for (const auto& [name, scale] : kSizeScale) {
        if (name == upper) {
            return scale;
        }
    }
    return std::nullopt;
}

// 拆 "1.5MiB" / "1MiB/s": 返回数值串与单位串。
bool split_compound(std::string_view text, std::string_view suffix,
                    std::string_view& number_part, std::string_view& unit_part) {
    if (!suffix.empty()) {
        if (text.size() <= suffix.size()) {
            return false;
        }
        std::string_view body = text.substr(0, text.size() - suffix.size());
        if (text.substr(text.size() - suffix.size()) != suffix) {
            return false;
        }
        text = body;
    }
    std::size_t i = 0;
    while (i < text.size() && ((text[i] >= '0' && text[i] <= '9') || text[i] == '.')) {
        ++i;
    }
    if (i == 0 || i >= text.size()) {
        return false;
    }
    number_part = text.substr(0, i);
    unit_part = text.substr(i);
    return true;
}

std::string fmt_double(double value) {
    if (std::floor(value) == value) {
        return std::to_string(static_cast<std::int64_t>(value));
    }
    char buffer[64];
    std::snprintf(buffer, sizeof buffer, "%.6f", value);
    std::string out(buffer);
    while (!out.empty() && out.back() == '0') {
        out.pop_back();
    }
    if (!out.empty() && out.back() == '.') {
        out.pop_back();
    }
    return out;
}

}  // namespace

std::optional<double> parse_duration(std::string_view text) {
    text = trim(text);
    if (text.empty()) {
        return std::nullopt;
    }
    if (is_plain_number(text)) {
        return number(text);
    }
    std::string_view num;
    std::string_view unit;
    if (!split_compound(text, {}, num, unit) || unit.size() != 1) {
        return std::nullopt;
    }
    const char upper = static_cast<char>(std::toupper(static_cast<unsigned char>(unit[0])));
    for (const auto& [tag, scale] : kDurationScale) {
        if (tag == upper) {
            const auto value = number(num);
            if (!value.has_value()) {
                return std::nullopt;
            }
            return *value * scale;
        }
    }
    return std::nullopt;
}

std::optional<std::uint64_t> parse_size(std::string_view text) {
    text = trim(text);
    if (text.empty()) {
        return std::nullopt;
    }
    if (is_plain_number(text)) {
        const auto raw = number(text);
        return raw ? whole_bytes(*raw) : std::nullopt;
    }
    std::string_view num;
    std::string_view unit;
    if (!split_compound(text, {}, num, unit)) {
        return std::nullopt;
    }
    const auto scale = size_unit_scale(unit);
    const auto raw = number(num);
    if (!scale.has_value() || !raw.has_value()) {
        return std::nullopt;
    }
    return whole_bytes(*raw * static_cast<double>(*scale));
}

std::optional<std::uint64_t> parse_speed(std::string_view text) {
    text = trim(text);
    std::string_view num;
    std::string_view unit;
    if (!split_compound(text, "/s", num, unit)) {
        return std::nullopt;  // 速率必须复合串, 裸数值拒绝
    }
    const auto scale = size_unit_scale(unit);
    const auto raw = number(num);
    if (!scale.has_value() || !raw.has_value()) {
        return std::nullopt;
    }
    return whole_bytes(*raw * static_cast<double>(*scale));
}

std::string format_duration(double seconds) {
    for (const auto& [tag, scale] : kDurationScale) {
        if (tag == 'S') {
            continue;
        }
        if (seconds >= scale && std::fmod(seconds, scale) == 0.0) {
            return fmt_double(seconds / scale) + tag;
        }
    }
    return fmt_double(seconds) + "S";
}

std::string format_size(std::uint64_t bytes) {
    for (std::size_t i = kSizeScale.size(); i-- > 1;) {
        const auto [name, scale] = kSizeScale[i];
        if (bytes >= scale && bytes % scale == 0) {
            return std::to_string(bytes / scale) + std::string(1, name[0]) + "iB";
        }
    }
    return std::to_string(bytes) + "B";
}

std::string format_speed(std::uint64_t bps) {
    for (std::size_t i = kSizeScale.size(); i-- > 1;) {
        const auto [name, scale] = kSizeScale[i];
        if (bps >= scale && bps % scale == 0) {
            return std::to_string(bps / scale) + std::string(1, name[0]) + "iB/s";
        }
    }
    return std::to_string(bps) + "B/s";
}

}  // namespace gtm::units
