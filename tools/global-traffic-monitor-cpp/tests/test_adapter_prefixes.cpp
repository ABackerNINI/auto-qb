#include "gtm/adapter_prefixes.hpp"

#include <array>
#include <cstdint>
#include <cstring>

#include "doctest/doctest.h"

namespace {

using gtm::collector::to_cidr;

SOCKET_ADDRESS as_socket_address(sockaddr_storage& storage, const int length) {
    return SOCKET_ADDRESS{reinterpret_cast<LPSOCKADDR>(&storage), length};
}

sockaddr_storage make_v4(const std::uint8_t a, const std::uint8_t b, const std::uint8_t c,
                         const std::uint8_t d) {
    sockaddr_storage storage{};
    auto& in = reinterpret_cast<sockaddr_in&>(storage);
    in.sin_family = AF_INET;
    const std::array<std::uint8_t, 4> bytes{a, b, c, d};
    std::memcpy(&in.sin_addr, bytes.data(), bytes.size());
    return storage;
}

sockaddr_storage make_v6(const std::array<std::uint8_t, 16>& bytes) {
    sockaddr_storage storage{};
    auto& in6 = reinterpret_cast<sockaddr_in6&>(storage);
    in6.sin6_family = AF_INET6;
    std::memcpy(&in6.sin6_addr, bytes.data(), bytes.size());
    return storage;
}

}  // namespace

TEST_CASE("to_cidr converts AF_INET and AF_INET6 SOCKET_ADDRESS with prefix bounds") {
    auto v4_storage = make_v4(192, 168, 1, 122);
    const auto v4 = to_cidr(as_socket_address(v4_storage, sizeof(sockaddr_in)), 24);
    REQUIRE(v4.has_value());
    CHECK(v4->to_string() == "192.168.1.0/24");
    CHECK(v4->network.version == gtm::IpVersion::V4);

    const auto v4_host = to_cidr(as_socket_address(v4_storage, sizeof(sockaddr_in)), 32);
    REQUIRE(v4_host.has_value());
    CHECK(v4_host->to_string() == "192.168.1.122/32");

    std::array<std::uint8_t, 16> v6_bytes{};
    v6_bytes[0] = 0x20;
    v6_bytes[1] = 0x01;
    v6_bytes[2] = 0x0d;
    v6_bytes[3] = 0xb8;
    v6_bytes[15] = 0x01;
    auto v6_storage = make_v6(v6_bytes);
    const auto v6 = to_cidr(as_socket_address(v6_storage, sizeof(sockaddr_in6)), 64);
    REQUIRE(v6.has_value());
    CHECK(v6->to_string() == "2001:db8::/64");
    CHECK(v6->network.version == gtm::IpVersion::V6);

    // 非法长度 / 前缀上限 / 空指针 / 未知协议族
    CHECK_FALSE(to_cidr(as_socket_address(v4_storage, sizeof(sockaddr_in) - 1), 24).has_value());
    CHECK_FALSE(to_cidr(as_socket_address(v6_storage, sizeof(sockaddr_in6) - 1), 64).has_value());
    CHECK_FALSE(to_cidr(as_socket_address(v4_storage, sizeof(sockaddr_in)), 33).has_value());
    CHECK_FALSE(to_cidr(as_socket_address(v6_storage, sizeof(sockaddr_in6)), 129).has_value());
    CHECK_FALSE(to_cidr(SOCKET_ADDRESS{nullptr, 0}, 24).has_value());
    sockaddr_storage unknown{};
    unknown.ss_family = AF_UNSPEC;
    CHECK_FALSE(to_cidr(as_socket_address(unknown, sizeof(unknown)), 24).has_value());
}

TEST_CASE("to_cidr normalizes IPv4-mapped AF_INET6 addresses") {
    std::array<std::uint8_t, 16> bytes{};
    bytes[10] = 0xFF;
    bytes[11] = 0xFF;
    bytes[12] = 100;
    bytes[13] = 64;
    bytes[14] = 0;
    bytes[15] = 7;
    auto storage = make_v6(bytes);
    const auto mapped = to_cidr(as_socket_address(storage, sizeof(sockaddr_in6)), 120);
    REQUIRE(mapped.has_value());
    CHECK(mapped->network.version == gtm::IpVersion::V4);
    CHECK(mapped->to_string() == "100.64.0.0/24");

    const auto mapped_host = to_cidr(as_socket_address(storage, sizeof(sockaddr_in6)), 128);
    REQUIRE(mapped_host.has_value());
    CHECK(mapped_host->to_string() == "100.64.0.7/32");
}
