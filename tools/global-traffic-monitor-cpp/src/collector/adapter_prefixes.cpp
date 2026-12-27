#include "gtm/adapter_prefixes.hpp"

#include <array>
#include <cstring>
#include <optional>
#include <vector>

#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0601  // GetAdaptersAddresses / IP_ADAPTER_UNICAST_ADDRESS
#endif
#include <iphlpapi.h>

namespace gtm::collector {

std::optional<Cidr> to_cidr(const SOCKET_ADDRESS& socket_address, const ULONG prefix_length) {
    if (socket_address.lpSockaddr == nullptr) {
        return std::nullopt;
    }
    const auto* sa = socket_address.lpSockaddr;
    if (sa->sa_family == AF_INET) {
        if (socket_address.iSockaddrLength < sizeof(sockaddr_in) || prefix_length > 32) {
            return std::nullopt;
        }
        const auto* in = reinterpret_cast<const sockaddr_in*>(sa);
        std::array<std::uint8_t, 4> bytes{};
        std::memcpy(bytes.data(), &in->sin_addr, bytes.size());
        return make_cidr(IpAddress::from_v4_bytes(bytes).normalize(), static_cast<int>(prefix_length));
    }
    if (sa->sa_family == AF_INET6) {
        if (socket_address.iSockaddrLength < sizeof(sockaddr_in6) || prefix_length > 128) {
            return std::nullopt;
        }
        const auto* in6 = reinterpret_cast<const sockaddr_in6*>(sa);
        std::array<std::uint8_t, 16> bytes{};
        std::memcpy(bytes.data(), &in6->sin6_addr, bytes.size());
        const IpAddress address = IpAddress::from_v6_bytes(bytes).normalize();
        int prefix = static_cast<int>(prefix_length);
        if (address.version == IpVersion::V4) {
            // IPv4-mapped 归一到 IPv4 后, 前缀需减去映射的 96 位。
            if (prefix < 96 || prefix > 128) {
                return std::nullopt;
            }
            prefix -= 96;
        }
        return make_cidr(address, prefix);
    }
    return std::nullopt;
}

AdapterPrefixReport AdapterPrefixes::read() {
    AdapterPrefixReport report;
    std::vector<std::uint8_t> buffer(16 * 1024);
    ULONG status = ERROR_SUCCESS;
    for (int attempt = 0; attempt < 3; ++attempt) {
        ULONG size = static_cast<ULONG>(buffer.size());
        status = ::GetAdaptersAddresses(AF_UNSPEC, 0, nullptr,
                                        reinterpret_cast<PIP_ADAPTER_ADDRESSES>(buffer.data()), &size);
        if (status != ERROR_BUFFER_OVERFLOW) {
            break;
        }
        buffer.resize(size);
    }
    report.status = static_cast<int>(status);
    if (status != NO_ERROR) {
        return report;
    }
    // 遍历所有适配器的整个 FirstUnicastAddress 链表: 临时 IPv6 地址常报 /128,
    // 只取第一个地址会丢掉同一网卡稳定地址的 /64。
    for (auto* adapter = reinterpret_cast<PIP_ADAPTER_ADDRESSES>(buffer.data());
         adapter != nullptr; adapter = adapter->Next) {
        for (auto* unicast = adapter->FirstUnicastAddress; unicast != nullptr; unicast = unicast->Next) {
            ++report.unicast_address_count;
            const auto cidr = to_cidr(unicast->Address, unicast->OnLinkPrefixLength);
            if (!cidr) {
                continue;
            }
            if (cidr->prefix >= min_on_link_prefix(cidr->network.version)) {
                report.prefixes.push_back(*cidr);
            } else {
                report.ignored_short.push_back(*cidr);
            }
        }
    }
    return report;
}

}  // namespace gtm::collector
