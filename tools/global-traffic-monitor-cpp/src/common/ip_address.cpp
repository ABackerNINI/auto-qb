#include "gtm/ip_address.hpp"

#include <algorithm>
#include <cstddef>
#include <cstring>
#include <vector>

namespace gtm {
namespace {

std::optional<std::uint8_t> parse_dec_octet(std::string_view text) {
    if (text.empty() || text.size() > 3) {
        return std::nullopt;
    }
    if (text.size() > 1 && text.front() == '0') {
        return std::nullopt;
    }
    int value = 0;
    for (const char c : text) {
        if (c < '0' || c > '9') {
            return std::nullopt;
        }
        value = value * 10 + (c - '0');
    }
    if (value > 255) {
        return std::nullopt;
    }
    return static_cast<std::uint8_t>(value);
}

std::optional<std::array<std::uint8_t, 4>> parse_ipv4(std::string_view text) {
    std::array<std::uint8_t, 4> out{};
    std::size_t start = 0;
    for (std::size_t part = 0; part < 4; ++part) {
        const std::size_t dot = text.find('.', start);
        const std::string_view token = dot == std::string_view::npos
                                           ? text.substr(start)
                                           : text.substr(start, dot - start);
        const auto octet = parse_dec_octet(token);
        if (!octet) {
            return std::nullopt;
        }
        out[part] = *octet;
        if (dot == std::string_view::npos) {
            if (part != 3) {
                return std::nullopt;
            }
            return out;
        }
        start = dot + 1;
    }
    return std::nullopt;
}

int hex_digit(const char c) noexcept {
    if (c >= '0' && c <= '9') {
        return c - '0';
    }
    if (c >= 'a' && c <= 'f') {
        return 10 + (c - 'a');
    }
    if (c >= 'A' && c <= 'F') {
        return 10 + (c - 'A');
    }
    return -1;
}

std::optional<std::uint16_t> parse_hex_group(std::string_view text) {
    if (text.empty() || text.size() > 4) {
        return std::nullopt;
    }
    int value = 0;
    for (const char c : text) {
        const int digit = hex_digit(c);
        if (digit < 0) {
            return std::nullopt;
        }
        value = (value << 4) | digit;
    }
    return static_cast<std::uint16_t>(value);
}

bool parse_group_list(std::string_view text, std::vector<std::uint16_t>& groups) {
    if (text.empty()) {
        return true;
    }
    std::size_t start = 0;
    for (;;) {
        const std::size_t colon = text.find(':', start);
        const std::string_view token = colon == std::string_view::npos
                                           ? text.substr(start)
                                           : text.substr(start, colon - start);
        const auto group = parse_hex_group(token);
        if (!group) {
            return false;
        }
        if (groups.size() >= 8) {
            return false;  // IPv6 最多 8 组, 避免超长输入无限增长
        }
        groups.push_back(*group);
        if (colon == std::string_view::npos) {
            return true;
        }
        start = colon + 1;
    }
}

std::optional<std::array<std::uint8_t, 16>> parse_ipv6(std::string_view text) {
    std::array<std::uint16_t, 8> groups{};
    std::vector<std::uint16_t> parsed;
    parsed.reserve(8);

    // 末尾允许 IPv4 点分十进制写法, 例如 ::ffff:192.168.1.1 / ::192.168.1.1; 它占两组。
    std::optional<std::array<std::uint8_t, 4>> embedded_v4;
    if (text.find('.') != std::string_view::npos) {
        const std::size_t colon = text.rfind(':');
        if (colon == std::string_view::npos) {
            return std::nullopt;
        }
        embedded_v4 = parse_ipv4(text.substr(colon + 1));
        if (!embedded_v4) {
            return std::nullopt;
        }
        // 若 IPv4 紧跟在 "::" 后, rfind(':') 命中第二个冒号: 必须保留完整 "::"。
        text = colon > 0 && text[colon - 1] == ':' ? text.substr(0, colon + 1) : text.substr(0, colon);
    }

    const std::size_t compress = text.find("::");
    bool compressed = compress != std::string_view::npos;
    std::size_t left_end = compressed ? compress : text.size();
    std::size_t right_start = compressed ? compress + 2 : text.size();
    if (compressed && text.find("::", right_start) != std::string_view::npos) {
        return std::nullopt;  // "::" 只能出现一次
    }
    if (compressed && compress == 0) {
        left_end = 0;  // 以 "::" 开头, 左侧为空
    }
    const std::string_view left = text.substr(0, left_end);
    const std::string_view right = compressed ? text.substr(right_start) : std::string_view{};
    if (!parse_group_list(left, parsed)) {
        return std::nullopt;
    }
    const std::size_t before_right = parsed.size();
    if (!parse_group_list(right, parsed)) {
        return std::nullopt;
    }
    const std::size_t embedded_groups = embedded_v4 ? 2 : 0;
    if (before_right + embedded_groups > 8 || parsed.size() - before_right + embedded_groups > 8) {
        return std::nullopt;  // 压缩标记左右两侧(含内嵌 IPv4 两组)都不能超过 8 组
    }
    if (embedded_v4) {
        parsed.push_back(static_cast<std::uint16_t>((*embedded_v4)[0] << 8 | (*embedded_v4)[1]));
        parsed.push_back(static_cast<std::uint16_t>((*embedded_v4)[2] << 8 | (*embedded_v4)[3]));
    }
    if (compressed) {
        if (parsed.size() >= 8) {
            return std::nullopt;  // 压缩必须至少代表一个全零组, 且杜绝 8 - parsed.size() 下溢
        }
        const std::vector<std::uint16_t> right_groups(parsed.begin() + static_cast<std::ptrdiff_t>(before_right),
                                                     parsed.end());
        std::fill(groups.begin(), groups.end(), std::uint16_t{0});
        std::copy(parsed.begin(), parsed.begin() + static_cast<std::ptrdiff_t>(before_right), groups.begin());
        std::copy(right_groups.begin(), right_groups.end(), groups.begin() + (8 - right_groups.size()));
    } else {
        if (parsed.size() != 8) {
            return std::nullopt;
        }
        std::copy(parsed.begin(), parsed.end(), groups.begin());
    }
    std::array<std::uint8_t, 16> out{};
    for (std::size_t i = 0; i < 8; ++i) {
        out[2 * i] = static_cast<std::uint8_t>(groups[i] >> 8);
        out[2 * i + 1] = static_cast<std::uint8_t>(groups[i] & 0xFF);
    }
    return out;
}

std::optional<int> parse_prefix(std::string_view text, int max_prefix) {
    if (text.empty() || text.size() > 3 || (text.size() > 1 && text.front() == '0')) {
        return std::nullopt;
    }
    int value = 0;
    for (const char c : text) {
        if (c < '0' || c > '9') {
            return std::nullopt;
        }
        value = value * 10 + (c - '0');
    }
    if (value > max_prefix) {
        return std::nullopt;
    }
    return value;
}

std::string format_hex(std::uint16_t value) {
    static constexpr char kDigits[] = "0123456789abcdef";
    std::string out;
    bool leading = true;
    for (int shift = 12; shift >= 0; shift -= 4) {
        const int digit = (value >> shift) & 0xF;
        if (digit != 0 || !leading) {
            out.push_back(kDigits[digit]);
            leading = false;
        }
    }
    return out.empty() ? std::string("0") : out;
}

}  // namespace

IpAddress IpAddress::from_v4_bytes(std::array<std::uint8_t, 4> v4) noexcept {
    IpAddress out;
    out.version = IpVersion::V4;
    std::copy(v4.begin(), v4.end(), out.bytes.begin());
    return out;
}

IpAddress IpAddress::from_v6_bytes(std::array<std::uint8_t, 16> v6) noexcept {
    IpAddress out;
    out.version = IpVersion::V6;
    out.bytes = v6;
    return out;  // 保留原样, 由调用方按需 normalize()
}

IpAddress IpAddress::from_v4_dword(std::uint32_t value) noexcept {
    // 主机顺序数值: 最高字节为第一段, 0x0A000001 -> 10.0.0.1。
    return from_v4_bytes({static_cast<std::uint8_t>((value >> 24) & 0xFF),
                          static_cast<std::uint8_t>((value >> 16) & 0xFF),
                          static_cast<std::uint8_t>((value >> 8) & 0xFF),
                          static_cast<std::uint8_t>(value & 0xFF)});
}

bool IpAddress::is_ipv4_mapped() const noexcept {
    if (version != IpVersion::V6) {
        return false;
    }
    for (std::size_t i = 0; i < 10; ++i) {
        if (bytes[i] != 0) {
            return false;
        }
    }
    return bytes[10] == 0xFF && bytes[11] == 0xFF;
}

IpAddress IpAddress::normalize() const noexcept {
    if (is_ipv4_mapped()) {
        std::array<std::uint8_t, 4> v4{};
        std::copy(bytes.begin() + 12, bytes.begin() + 16, v4.begin());
        return from_v4_bytes(v4);
    }
    return *this;
}

bool IpAddress::is_loopback() const noexcept {
    if (version == IpVersion::V4) {
        return bytes[0] == 127;
    }
    for (std::size_t i = 0; i < 15; ++i) {
        if (bytes[i] != 0) {
            return false;
        }
    }
    return bytes[15] == 1;
}

bool IpAddress::is_multicast() const noexcept {
    if (version == IpVersion::V4) {
        return (bytes[0] & 0xF0) == 0xE0;
    }
    return bytes[0] == 0xFF;
}

bool IpAddress::is_broadcast() const noexcept {
    if (version == IpVersion::V4) {
        return bytes[0] == 255 && bytes[1] == 255 && bytes[2] == 255 && bytes[3] == 255;
    }
    return false;
}

bool IpAddress::is_unspecified() const noexcept {
    const std::size_t length = version == IpVersion::V4 ? 4 : 16;
    for (std::size_t i = 0; i < length; ++i) {
        if (bytes[i] != 0) {
            return false;
        }
    }
    return true;
}

bool IpAddress::is_special_lan() const noexcept {
    return is_multicast() || is_broadcast() || is_unspecified();
}

std::string IpAddress::to_string() const {
    if (version == IpVersion::V4) {
        return std::to_string(bytes[0]) + "." + std::to_string(bytes[1]) + "." +
               std::to_string(bytes[2]) + "." + std::to_string(bytes[3]);
    }
    if (is_ipv4_mapped()) {
        std::array<std::uint8_t, 4> v4{};
        std::copy(bytes.begin() + 12, bytes.begin() + 16, v4.begin());
        return "::ffff:" + from_v4_bytes(v4).to_string();
    }
    std::uint16_t groups[8]{};
    for (std::size_t i = 0; i < 8; ++i) {
        groups[i] = static_cast<std::uint16_t>((bytes[2 * i] << 8) | bytes[2 * i + 1]);
    }
    std::size_t best_start = 0;
    std::size_t best_len = 0;
    for (std::size_t i = 0; i < 8;) {
        std::size_t j = i;
        while (j < 8 && groups[j] == 0) {
            ++j;
        }
        if (j - i > best_len) {
            best_len = j - i;
            best_start = i;
        }
        i = j == i ? i + 1 : j;
    }
    if (best_len < 2) {
        best_len = 0;
    }
    std::string out;
    for (std::size_t i = 0; i < 8;) {
        if (best_len > 0 && i == best_start) {
            out += "::";
            i += best_len;
            continue;
        }
        if (i != 0 && !(best_len > 0 && i == best_start + best_len)) {
            out.push_back(':');
        } else if (best_len > 0 && i == best_start + best_len) {
            // "::" 已经给出了分隔符
        }
        out += format_hex(groups[i]);
        ++i;
    }
    if (best_len > 0 && best_start + best_len == 8) {
        // 尾部零组压缩时 "::" 已在循环里追加
    }
    return out;
}

bool Cidr::matches(const IpAddress& address) const noexcept {
    if (network.version != address.version) {
        return false;
    }
    const int length = network.bit_length();
    const int whole_bytes = prefix / 8;
    if (whole_bytes > 0 &&
        std::memcmp(network.bytes.data(), address.bytes.data(), static_cast<std::size_t>(whole_bytes)) != 0) {
        return false;
    }
    const int remaining = prefix % 8;
    if (remaining == 0 || whole_bytes >= length) {
        return true;
    }
    const std::uint8_t mask = static_cast<std::uint8_t>(0xFF << (8 - remaining));
    return (network.bytes[static_cast<std::size_t>(whole_bytes)] & mask) ==
           (address.bytes[static_cast<std::size_t>(whole_bytes)] & mask);
}

std::string Cidr::to_string() const {
    return network.to_string() + "/" + std::to_string(prefix);
}

Cidr make_cidr(const IpAddress& address, int prefix) noexcept {
    Cidr out{address, prefix};
    const int length = out.network.bit_length();
    if (prefix >= length) {
        return out;
    }
    const int whole_bytes = prefix / 8;
    const int remaining = prefix % 8;
    if (remaining != 0) {
        // 部分字节先掩码, 再清零它之后的全部字节(不能先清掉部分字节)。
        const std::uint8_t mask = static_cast<std::uint8_t>(0xFF << (8 - remaining));
        out.network.bytes[static_cast<std::size_t>(whole_bytes)] &= mask;
        std::fill(out.network.bytes.begin() + whole_bytes + 1, out.network.bytes.end(), std::uint8_t{0});
    } else if (whole_bytes < 16) {
        std::fill(out.network.bytes.begin() + whole_bytes, out.network.bytes.end(), std::uint8_t{0});
    }
    return out;
}

std::optional<Cidr> parse_cidr(std::string_view text) {
    const std::size_t slash = text.find('/');
    std::string_view address_text = text;
    std::string_view prefix_text;
    bool has_prefix = slash != std::string_view::npos;
    if (has_prefix) {
        address_text = text.substr(0, slash);
        prefix_text = text.substr(slash + 1);
        if (prefix_text.find('/') != std::string_view::npos) {
            return std::nullopt;
        }
    }
    IpAddress address;
    bool mapped_v6 = false;
    if (address_text.find(':') != std::string_view::npos) {
        const auto v6 = parse_ipv6(address_text);
        if (!v6) {
            return std::nullopt;
        }
        address = IpAddress::from_v6_bytes(*v6);
        mapped_v6 = address.is_ipv4_mapped();
    } else {
        const auto v4 = parse_ipv4(address_text);
        if (!v4) {
            return std::nullopt;
        }
        address = IpAddress::from_v4_bytes(*v4);
    }
    const int default_prefix = address.bit_length();
    int prefix = default_prefix;
    if (has_prefix) {
        const auto parsed = parse_prefix(prefix_text, 128);
        if (!parsed) {
            return std::nullopt;
        }
        prefix = *parsed;
        if (!mapped_v6 && prefix > default_prefix) {
            return std::nullopt;
        }
    }
    if (mapped_v6 && prefix >= 96) {
        return make_cidr(address.normalize(), prefix - 96);
    }
    return make_cidr(address, prefix);
}

bool is_valid_cidr(std::string_view text) noexcept {
    return parse_cidr(text).has_value();
}

int min_on_link_prefix(IpVersion version) noexcept {
    return version == IpVersion::V4 ? 8 : 16;
}

}  // namespace gtm
