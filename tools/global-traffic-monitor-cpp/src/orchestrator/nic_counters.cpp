// Win32 网卡读数(GetIfTable2 整表单次读 + AdapterFilter)与直连前缀(GetAdaptersAddresses)。
#include "gtm/orch_platform.hpp"

#include <array>
#include <cstdint>
#include <cstring>
#include <memory>
#include <mutex>
#include <regex>
#include <set>
#include <string>
#include <unordered_map>
#include <vector>

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <winsock2.h>
#include <ws2def.h>
#include <ws2ipdef.h>
#include <windows.h>
#include <iphlpapi.h>
#include <ws2tcpip.h>

namespace gtm::orch {
namespace {

bool is_loopback_name(const std::string& name) {
    static const std::regex kLoopback(R"(^(lo|lo\d+|loopback\b.*)$)", std::regex::icase);
    return std::regex_search(name, kLoopback);
}

const std::regex& compiled_pattern(const std::string& pattern) {
    static std::mutex mu;
    static std::unordered_map<std::string, std::regex> cache;
    std::lock_guard<std::mutex> lock(mu);
    auto [it, inserted] = cache.try_emplace(pattern);
    if (inserted) {
        try {
            it->second = std::regex(pattern);
        } catch (const std::regex_error&) {
            cache.erase(it);
            throw;
        }
    }
    return it->second;
}

bool match_any(const std::vector<std::string>& patterns, const std::string& name) {
    if (name.size() > 256) {
        return false;  // 异常超长网卡名 fail-closed
    }
    for (const auto& pattern : patterns) {
        // 仅允许线性安全子集; 不在每次采样时重编译正则。
        if (is_supported_adapter_regex(pattern) && std::regex_search(name, compiled_pattern(pattern))) {
            return true;
        }
    }
    return false;
}

std::wstring to_wide(const char* text) {
    const int needed = ::MultiByteToWideChar(CP_UTF8, 0, text, -1, nullptr, 0);
    std::wstring out(static_cast<std::size_t>(needed > 0 ? needed - 1 : 0), L'\0');
    if (needed > 1) {
        ::MultiByteToWideChar(CP_UTF8, 0, text, -1, out.data(), needed);
    }
    return out;
}

class NicCountersWin32 final : public INicCounters {
public:
    NicReadResult read(const Config& config) override {
        NicReadResult result;
        MIB_IF_TABLE2* table = nullptr;
        const NETIO_STATUS status = ::GetIfTable2(&table);
        if (status != NO_ERROR || table == nullptr) {
            result.ok = false;
            result.error = "GetIfTable2 failed, status=" + std::to_string(status);
            return result;
        }
        for (ULONG i = 0; i < table->NumEntries; ++i) {
            const MIB_IF_ROW2& row = table->Table[i];
            const std::string name = [&] {
                const std::wstring wide(row.Alias);
                const int needed = ::WideCharToMultiByte(CP_UTF8, 0, wide.data(),
                                                         static_cast<int>(wide.size()), nullptr, 0, nullptr, nullptr);
                std::string utf8(static_cast<std::size_t>(needed > 0 ? needed : 0), '\0');
                if (needed > 0) {
                    ::WideCharToMultiByte(CP_UTF8, 0, wide.data(), static_cast<int>(wide.size()),
                                          utf8.data(), needed, nullptr, nullptr);
                }
                return utf8;
            }();
            const bool up = row.OperStatus == IfOperStatusUp && row.AdminStatus == NET_IF_ADMIN_STATUS_UP;
            const bool loopback = row.Type == IF_TYPE_SOFTWARE_LOOPBACK || is_loopback_name(name);
            // 固定顺序: include -> exclude -> 排除回环 -> 排除 down; include 不能翻案后两者。
            if (!config.adapter_include.empty() && !match_any(config.adapter_include, name)) continue;
            if (!config.adapter_exclude.empty() && match_any(config.adapter_exclude, name)) continue;
            if (loopback) continue;
            if (!up) continue;
            result.counters[name] = {row.OutOctets, row.InOctets};
        }
        ::FreeMibTable(table);
        return result;
    }

    OnLinkResult on_link_prefixes(const Config& config) override {
        OnLinkResult result;
        ULONG size = 0;
        // 第一次调用取所需缓冲大小(ERROR_BUFFER_OVERFLOW 为预期)。
        if (::GetAdaptersAddresses(AF_UNSPEC, GAA_FLAG_INCLUDE_PREFIX, nullptr, nullptr, &size) !=
            ERROR_BUFFER_OVERFLOW) {
            result.status = static_cast<int>(::GetLastError());
            return result;
        }
        std::vector<unsigned char> buffer(size);
        auto* addresses = reinterpret_cast<IP_ADAPTER_ADDRESSES*>(buffer.data());
        const ULONG status = ::GetAdaptersAddresses(AF_UNSPEC, GAA_FLAG_INCLUDE_PREFIX, nullptr, addresses, &size);
        if (status != NO_ERROR) {
            result.status = static_cast<int>(status);
            return result;
        }
        std::set<std::string> seen;
        for (auto* adapter = addresses; adapter != nullptr; adapter = adapter->Next) {
            const std::string name = [&] {
                const std::wstring wide(adapter->FriendlyName ? adapter->FriendlyName : L"");
                const int needed = ::WideCharToMultiByte(CP_UTF8, 0, wide.data(),
                                                         static_cast<int>(wide.size()), nullptr, 0, nullptr, nullptr);
                std::string utf8(static_cast<std::size_t>(needed > 0 ? needed : 0), '\0');
                if (needed > 0) {
                    ::WideCharToMultiByte(CP_UTF8, 0, wide.data(), static_cast<int>(wide.size()),
                                          utf8.data(), needed, nullptr, nullptr);
                }
                return utf8;
            }();
            if (adapter->IfType == IF_TYPE_SOFTWARE_LOOPBACK || is_loopback_name(name)) {
                continue;
            }
            for (auto* ua = adapter->FirstUnicastAddress; ua != nullptr; ua = ua->Next) {
                ++result.unicast_address_count;
                const auto* sa = ua->Address.lpSockaddr;
                if (sa == nullptr) continue;
                IpAddress address{};
                int min_prefix = 0;
                if (sa->sa_family == AF_INET) {
                    const auto* in = reinterpret_cast<const sockaddr_in*>(sa);
                    std::array<std::uint8_t, 4> bytes{};
                    std::memcpy(bytes.data(), &in->sin_addr, 4);
                    address = IpAddress::from_v4_bytes(bytes);
                    min_prefix = config.on_link_min_prefix_v4;
                } else if (sa->sa_family == AF_INET6) {
                    const auto* in6 = reinterpret_cast<const sockaddr_in6*>(sa);
                    std::array<std::uint8_t, 16> bytes{};
                    std::memcpy(bytes.data(), &in6->sin6_addr, 16);
                    address = IpAddress::from_v6_bytes(bytes).normalize();
                    min_prefix = config.on_link_min_prefix_v6;
                } else {
                    continue;
                }
                if (address.is_loopback() || address.is_unspecified()) continue;
                const int prefix = static_cast<int>(ua->OnLinkPrefixLength);
                if (prefix > address.bit_length()) {
                    // Windows 可能返回大于地址位宽的 OnLinkPrefixLength(如 255):
                    // 只记文本诊断, 绝不构造非法 Cidr(避免后续 matches 越界读)。
                    result.ignored_invalid.push_back("OnLinkPrefixLength=" + std::to_string(prefix) +
                                                     " > " + std::to_string(address.bit_length()) +
                                                     " for " + address.to_string());
                    continue;
                }
                if (prefix < min_prefix) {
                    result.ignored_short.push_back(make_cidr(address, prefix));
                    continue;
                }
                const auto cidr = make_cidr(address, prefix);
                if (seen.insert(cidr.to_string()).second) {
                    result.prefixes.push_back(cidr);
                }
            }
        }
        return result;
    }
};

}  // namespace

std::unique_ptr<INicCounters> make_nic_counters() {
    return std::make_unique<NicCountersWin32>();
}

}  // namespace gtm::orch
