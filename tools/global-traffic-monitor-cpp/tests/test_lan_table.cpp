#include <cstdint>
#include <string>
#include <vector>

#include "doctest/doctest.h"

#include "gtm/ip_address.hpp"
#include "gtm/lan_table.hpp"

namespace {

gtm::IpAddress ip(const char* text) {
    const auto cidr = gtm::parse_cidr(text);
    REQUIRE(cidr.has_value());
    return cidr->network;
}

gtm::LanDecision decide(const gtm::LanTable& table, const char* text) {
    return table.classify(ip(text));
}

}  // namespace

TEST_CASE("built-in table covers RFC1918, link-local, CGNAT, ULA and special addresses") {
    const auto table = gtm::LanTable::built_in();
    CHECK(decide(table, "10.1.2.3") == gtm::LanDecision::Lan);
    CHECK(decide(table, "172.16.0.1") == gtm::LanDecision::Lan);
    CHECK(decide(table, "172.31.255.254") == gtm::LanDecision::Lan);
    CHECK(decide(table, "172.32.0.1") == gtm::LanDecision::Wan);
    CHECK(decide(table, "192.168.1.1") == gtm::LanDecision::Lan);
    CHECK(decide(table, "169.254.1.1") == gtm::LanDecision::Lan);
    CHECK(decide(table, "100.64.0.1") == gtm::LanDecision::Lan);   // 实验件缺这一条
    CHECK(decide(table, "100.127.255.255") == gtm::LanDecision::Lan);
    CHECK(decide(table, "100.128.0.1") == gtm::LanDecision::Wan);
    CHECK(decide(table, "fc00::1") == gtm::LanDecision::Lan);
    CHECK(decide(table, "fd12:3456::1") == gtm::LanDecision::Lan);
    CHECK(decide(table, "fe80::1") == gtm::LanDecision::Lan);
    CHECK(decide(table, "224.0.0.251") == gtm::LanDecision::Lan);  // 组播按计划算内网
    CHECK(decide(table, "ff02::1") == gtm::LanDecision::Lan);
    CHECK(decide(table, "255.255.255.255") == gtm::LanDecision::Lan);
    CHECK(decide(table, "0.0.0.0") == gtm::LanDecision::Lan);
    CHECK(decide(table, "::") == gtm::LanDecision::Lan);
    CHECK(decide(table, "127.0.0.1") == gtm::LanDecision::Lan);
    CHECK(decide(table, "8.8.8.8") == gtm::LanDecision::Wan);
    CHECK(decide(table, "2409:8a63:f26:7100::1") == gtm::LanDecision::Wan);
    CHECK(decide(table, "::ffff:100.64.0.9") == gtm::LanDecision::Lan);
}

TEST_CASE("longest prefix wins over flat first-match order") {
    gtm::LanTable table = gtm::LanTable::built_in();
    gtm::LanTableConfig config;
    config.lan_prefixes = {"203.0.113.0/24", "203.0.113.128/25"};
    config.not_lan_prefixes = {"203.0.113.130/32"};
    CHECK(table.apply(config).empty());
    CHECK(decide(table, "203.0.113.10") == gtm::LanDecision::Lan);
    CHECK(decide(table, "203.0.113.129") == gtm::LanDecision::Lan);
    CHECK(decide(table, "203.0.113.130") == gtm::LanDecision::Wan);
    CHECK(decide(table, "203.0.113.131") == gtm::LanDecision::Lan);
    CHECK(decide(table, "203.0.114.1") == gtm::LanDecision::Wan);
}

TEST_CASE("same-length user rules override built-in and on-link rules") {
    gtm::LanTable table = gtm::LanTable::built_in();
    gtm::LanTableConfig config;
    config.lan_prefixes = {"100.64.0.0/10"};  // 与内置同长 -> 仍为内网
    config.not_lan_prefixes = {"192.168.0.0/16", "10.0.0.0/8"};
    CHECK(table.apply(config).empty());
    CHECK(decide(table, "100.64.0.9") == gtm::LanDecision::Lan);
    CHECK(decide(table, "192.168.1.1") == gtm::LanDecision::Wan);
    CHECK(decide(table, "10.1.1.1") == gtm::LanDecision::Wan);
    CHECK(decide(table, "172.16.0.1") == gtm::LanDecision::Lan);

    // 用户追加与用户剔除同长同网络: 剔除优先。
    gtm::LanTableConfig conflict;
    conflict.lan_prefixes = {"198.51.100.0/24"};
    conflict.not_lan_prefixes = {"198.51.100.0/24"};
    CHECK(table.apply(conflict).empty());
    CHECK(decide(table, "198.51.100.7") == gtm::LanDecision::Wan);
}

TEST_CASE("on-link prefixes are LAN and respect P2 minimum length thresholds") {
    gtm::LanTableConfig config;
    config.on_link_prefixes = {
        *gtm::parse_cidr("192.168.1.122/24"),      // v4 /24 -> 生效
        *gtm::parse_cidr("2409:8a63:f26:7100::1/64"),  // v6 /64 -> 生效
        *gtm::parse_cidr("2409:8a63:f26:7100::abcd/128"),  // 临时地址 /128 -> 同 /64
        *gtm::parse_cidr("0.0.0.0/0"),             // v4 /0 -> 忽略
        *gtm::parse_cidr("1.2.3.4/7"),             // v4 /7 -> 忽略
        *gtm::parse_cidr("2001:db8::1/15"),        // v6 /15 -> 忽略
    };
    gtm::LanTable table = gtm::LanTable::built_in();
    CHECK(table.apply(config).empty());
    CHECK(decide(table, "2409:8a63:f26:7100::99") == gtm::LanDecision::Lan);  // IPv6 局域网全球单播
    CHECK(decide(table, "2409:8a63:f26:7101::1") == gtm::LanDecision::Wan);
    CHECK(decide(table, "1.2.4.5") == gtm::LanDecision::Wan);
    CHECK(decide(table, "2001:db9::1") == gtm::LanDecision::Wan);

    CHECK(gtm::filter_on_link_prefixes(config.on_link_prefixes).size() == 3);
    CHECK(gtm::filter_on_link_prefixes(config.on_link_prefixes, 8, 64).size() == 3);
    CHECK(gtm::filter_on_link_prefixes(config.on_link_prefixes, 8, 128).size() == 2);
    // 用户剔除同长压过直连前缀
    config.not_lan_prefixes = {"2409:8a63:f26:7100::/64"};
    CHECK(table.apply(config).empty());
    CHECK(decide(table, "2409:8a63:f26:7100::99") == gtm::LanDecision::Wan);
}

TEST_CASE("LanTable::apply respects on_link_as_lan and custom prefix thresholds") {
    gtm::LanTableConfig config;
    config.on_link_prefixes = {
        *gtm::parse_cidr("192.168.1.122/24"),
        *gtm::parse_cidr("2409:8a63:f26:7100::1/64"),
        *gtm::parse_cidr("203.0.113.9/20"),
        *gtm::parse_cidr("2001:db8::1/32"),
    };
    gtm::LanTable table = gtm::LanTable::built_in();
    CHECK(table.apply(config).empty());
    CHECK(decide(table, "2409:8a63:f26:7100::99") == gtm::LanDecision::Lan);
    CHECK(decide(table, "203.0.113.9") == gtm::LanDecision::Lan);  // /20 >= 默认 v4 阈值 8
    CHECK(decide(table, "2001:db8::1") == gtm::LanDecision::Lan);  // /32 >= 默认 v6 阈值 16

    // on_link_as_lan=false: 直连前缀不注入, 203.0.113.9 / 2001:db8::1 回落为公网
    config.on_link_as_lan = false;
    CHECK(table.apply(config).empty());
    CHECK(decide(table, "2409:8a63:f26:7100::99") == gtm::LanDecision::Wan);
    CHECK(decide(table, "203.0.113.9") == gtm::LanDecision::Wan);
    CHECK(decide(table, "2001:db8::1") == gtm::LanDecision::Wan);
    CHECK(decide(table, "192.168.1.1") == gtm::LanDecision::Lan);  // 内置表仍在

    // 自定义阈值: 仅 /24 与 /64 生效
    config.on_link_as_lan = true;
    config.min_prefix_v4 = 24;
    config.min_prefix_v6 = 64;
    CHECK(table.apply(config).empty());
    CHECK(decide(table, "192.168.1.122") == gtm::LanDecision::Lan);
    CHECK(decide(table, "2409:8a63:f26:7100::99") == gtm::LanDecision::Lan);
    CHECK(decide(table, "203.0.113.9") == gtm::LanDecision::Wan);
    CHECK(decide(table, "2001:db8::1") == gtm::LanDecision::Wan);
}

TEST_CASE("LanTable::apply aggregates CIDR errors and keeps previous rules") {
    gtm::LanTable table = gtm::LanTable::built_in();
    gtm::LanTableConfig bad;
    bad.lan_prefixes = {"192.168.0.0/16", "not-a-cidr"};
    bad.not_lan_prefixes = {"10.0.0.0/99", "172.16.0.0/12"};
    const auto errors = table.apply(bad);
    CHECK(errors.size() == 2);
    CHECK(errors[0].find("not-a-cidr") != std::string::npos);
    CHECK(errors[1].find("10.0.0.0/99") != std::string::npos);
    CHECK(decide(table, "192.168.1.1") == gtm::LanDecision::Lan);
    CHECK(decide(table, "10.0.0.1") == gtm::LanDecision::Lan);
}
