// 纯逻辑地址模型: IPv4/IPv6 统一表示、IPv4-mapped 归一、CIDR 解析与最长前缀匹配。
// 本目录不包含任何 Windows 头, 以便纯逻辑单测与覆盖率统计。
#pragma once

#include <array>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

namespace gtm {

enum class IpVersion { V4, V6 };

struct IpAddress {
    IpVersion version = IpVersion::V4;
    // 网络字节序(大端): V4 用 bytes[0..3], V6 用 bytes[0..15], V4 的其余字节恒为 0。
    std::array<std::uint8_t, 16> bytes{};

    friend bool operator==(const IpAddress&, const IpAddress&) = default;

    static IpAddress from_v4_bytes(std::array<std::uint8_t, 4> v4) noexcept;
    static IpAddress from_v6_bytes(std::array<std::uint8_t, 16> v6) noexcept;
    // 主机顺序数值形式的 IPv4(最高字节为第一段)。
    static IpAddress from_v4_dword(std::uint32_t value) noexcept;

    [[nodiscard]] int bit_length() const noexcept { return version == IpVersion::V4 ? 32 : 128; }
    [[nodiscard]] bool is_ipv4_mapped() const noexcept;
    [[nodiscard]] IpAddress normalize() const noexcept;  // ::ffff:a.b.c.d -> a.b.c.d

    [[nodiscard]] bool is_loopback() const noexcept;
    [[nodiscard]] bool is_multicast() const noexcept;
    [[nodiscard]] bool is_broadcast() const noexcept;
    [[nodiscard]] bool is_unspecified() const noexcept;
    // 组播、广播、未指定地址按计划一律算内网。
    [[nodiscard]] bool is_special_lan() const noexcept;

    [[nodiscard]] std::string to_string() const;
};

struct Cidr {
    IpAddress network{};  // 已按 prefix 掩码清零
    int prefix = 0;

    [[nodiscard]] bool matches(const IpAddress& address) const noexcept;
    [[nodiscard]] std::string to_string() const;
};

// 严格解析 CIDR(允许不带 /prefix, 默认 32 / 128); 拒绝空白、方括号、zone id、前导零的十进制八位组。
[[nodiscard]] std::optional<Cidr> parse_cidr(std::string_view text);
[[nodiscard]] bool is_valid_cidr(std::string_view text) noexcept;

// 用给定前缀长度对地址做掩码, 得到网络地址。
[[nodiscard]] Cidr make_cidr(const IpAddress& address, int prefix) noexcept;

// P2 拍板: 直连前缀 IPv4 短于 /8、IPv6 短于 /16 忽略。
[[nodiscard]] int min_on_link_prefix(IpVersion version) noexcept;

}  // namespace gtm
