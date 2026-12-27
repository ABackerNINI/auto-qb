#include <cstdint>
#include <string>

#include "doctest/doctest.h"

#include "gtm/ip_address.hpp"

namespace {

gtm::IpAddress v4(const std::uint8_t a, const std::uint8_t b, const std::uint8_t c, const std::uint8_t d) {
    return gtm::IpAddress::from_v4_bytes({a, b, c, d});
}

}  // namespace

TEST_CASE("IPv4 and IPv6 CIDR parse and match") {
    const auto lan = gtm::parse_cidr("192.168.1.0/24");
    REQUIRE(lan.has_value());
    CHECK(lan->prefix == 24);
    CHECK(lan->to_string() == "192.168.1.0/24");
    CHECK(lan->matches(v4(192, 168, 1, 122)));
    CHECK_FALSE(lan->matches(v4(192, 168, 2, 1)));
    CHECK_FALSE(lan->matches(gtm::IpAddress::from_v6_bytes({0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 192, 168, 1, 1})));

    const auto v6 = gtm::parse_cidr("2409:8a63:f26:7100::/64");
    REQUIRE(v6.has_value());
    CHECK(v6->prefix == 64);
    CHECK(v6->matches(gtm::parse_cidr("2409:8a63:f26:7100::1234")->network));
    CHECK_FALSE(v6->matches(gtm::parse_cidr("2409:8a63:f26:7101::1")->network));
    CHECK_FALSE(v6->matches(v4(1, 1, 1, 1)));

    CHECK(gtm::parse_cidr("10.0.0.1")->to_string() == "10.0.0.1/32");
    CHECK(gtm::parse_cidr("::1")->to_string() == "::1/128");
    CHECK(gtm::parse_cidr("100.64.0.0/10")->matches(v4(100, 127, 255, 255)));
    CHECK_FALSE(gtm::parse_cidr("100.64.0.0/10")->matches(v4(100, 128, 0, 0)));
}

TEST_CASE("IPv4-mapped addresses normalize to IPv4") {
    const auto mapped = gtm::parse_cidr("::ffff:192.168.1.10");
    REQUIRE(mapped.has_value());
    CHECK(mapped->network.version == gtm::IpVersion::V4);
    CHECK(mapped->network.to_string() == "192.168.1.10");
    CHECK(gtm::parse_cidr("192.168.0.0/16")->matches(mapped->network));

    const auto raw_dword = gtm::IpAddress::from_v4_dword(0x0A000001u);
    CHECK(raw_dword.to_string() == "10.0.0.1");

    const auto mapped_v6 = gtm::IpAddress::from_v6_bytes(
        {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0xFF, 0xFF, 100, 64, 0, 7});
    CHECK(mapped_v6.version == gtm::IpVersion::V6);
    CHECK(mapped_v6.is_ipv4_mapped());
    CHECK(mapped_v6.normalize().to_string() == "100.64.0.7");
    CHECK(mapped_v6.normalize().version == gtm::IpVersion::V4);

    const auto mapped_cidr = gtm::parse_cidr("::ffff:192.168.1.0/120");
    REQUIRE(mapped_cidr.has_value());
    CHECK(mapped_cidr->to_string() == "192.168.1.0/24");
}

TEST_CASE("special addresses: multicast, broadcast, unspecified, loopback") {
    CHECK(v4(224, 0, 0, 251).is_multicast());
    CHECK(v4(239, 255, 255, 255).is_multicast());
    CHECK_FALSE(v4(223, 255, 255, 255).is_multicast());
    CHECK(v4(255, 255, 255, 255).is_broadcast());
    CHECK(v4(0, 0, 0, 0).is_unspecified());
    CHECK(gtm::parse_cidr("ff02::1")->network.is_multicast());
    CHECK(gtm::parse_cidr("::")->network.is_unspecified());
    CHECK(v4(127, 0, 0, 1).is_loopback());
    CHECK(gtm::parse_cidr("::1")->network.is_loopback());
    CHECK(gtm::IpAddress::from_v6_bytes({0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0xFF, 0xFF, 127, 0, 0, 1})
              .normalize()
              .is_loopback());
    CHECK_FALSE(v4(8, 8, 8, 8).is_special_lan());
    CHECK(v4(224, 0, 0, 251).is_special_lan());
}

TEST_CASE("IPv6 to_string and parse_cidr roundtrip cover zero-run compression") {
    struct Case {
        const char* text;
        const char* expected;
    };
    const Case cases[] = {
        {"::1", "::1/128"},
        {"2001:db8::1", "2001:db8::1/128"},
        {"fe80::", "fe80::/128"},
        {"::", "::/128"},
        {"0:0:0:0:0:0:0:1", "::1/128"},
        {"2001:0:0:0:1:0:0:1", "2001::1:0:0:1/128"},       // 最长零段胜出
        {"2001:0:0:1:0:0:1:1", "2001::1:0:0:1:1/128"},     // 等长零段取最前
        {"1:2:3:4:5:6:7:8", "1:2:3:4:5:6:7:8/128"},        // 无连续零组不压缩
        {"1:0:2:3:4:5:6:7", "1:0:2:3:4:5:6:7/128"},        // 单个零组不压缩
        {"2001:db8::/32", "2001:db8::/32"},
        {"::192.168.1.1", "::c0a8:101/128"},               // F10: 内嵌 IPv4 紧跟 "::"
        {"1:2:3:4:5::192.168.1.1", "1:2:3:4:5:0:c0a8:101/128"},
        {"1:2:3:4:5:6:192.168.1.1", "1:2:3:4:5:6:c0a8:101/128"},
    };
    for (const Case& item : cases) {
        CAPTURE(item.text);
        const auto cidr = gtm::parse_cidr(item.text);
        REQUIRE(cidr.has_value());
        CHECK(cidr->to_string() == item.expected);
        const auto again = gtm::parse_cidr(cidr->to_string());
        REQUIRE(again.has_value());
        CHECK(again->network.bytes == cidr->network.bytes);
        CHECK(again->prefix == cidr->prefix);
    }
}

TEST_CASE("CIDR parser rejects malformed inputs and overlong compressed IPv6") {
    for (const char* bad : {"", "10.0.0.256/8", "10.0.0.1/33", "10.00.0.1/8", "10.0.0.1/-1",
                            "10.0.0.1/8/8", " 10.0.0.1/8", "10.0.0.1/8 ", "[::1]/128",
                            "fe80::1%3/64", "fe80:::1/64", "1:2:3:4:5:6:7/128", "::1/129",
                            "2001:db8::1::2/64", "abcd:12345::1/64", "10.0.0/8",
                            // F1: 压缩写法两侧组数超过 8, 曾导致 8 - parsed.size() 下溢并越界写
                            "1:2:3:4:5:6:7::8", "1:2:3:4:5:6:7:8::",
                            "1:2:3:4:5:6:7:8:9::1", "1:2:3:4:5:6:7::1.2.3.4",
                            "1:2:3:4:5:6::7:8:9", "1:2:3:4::5:6:7:8:9",
                            "1:2:3:4:5:6:7:8:9", "::1:2:3:4:5:6:7:8:9",
                            "1:2:3:4:5:6:7:8:9::192.168.1.1"}) {
        CAPTURE(bad);
        CHECK_FALSE(gtm::is_valid_cidr(bad));
    }
    CHECK(gtm::is_valid_cidr("::ffff:192.168.0.1/128"));
    CHECK(gtm::is_valid_cidr("1:2:3:4:5::192.168.1.1/128"));
    CHECK(gtm::min_on_link_prefix(gtm::IpVersion::V4) == 8);
    CHECK(gtm::min_on_link_prefix(gtm::IpVersion::V6) == 16);
}
