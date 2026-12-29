// Win32 网卡读数(GetAdaptersAddresses 真实适配器全集 + GetIfTable2 整表一次读)与直连前缀。
#include "gtm/nic_counters_win32.hpp"

#include <array>
#include <cstdint>
#include <cstring>
#include <memory>
#include <set>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

namespace gtm::orch {

std::string utf8_from_wide(const wchar_t* wide, const NicWin32Provider& api) {
    if (wide == nullptr) return {};
    const int needed = api.wide_char_to_multi_byte(CP_UTF8, 0, wide, -1, nullptr, 0, nullptr, nullptr);
    if (needed <= 1) return {};  // 0 = 转换失败, 1 = 空串
    std::string utf8(static_cast<std::size_t>(needed - 1), '\0');
    const int written = api.wide_char_to_multi_byte(CP_UTF8, 0, wide, -1, utf8.data(), needed,
                                                    nullptr, nullptr);
    if (written != needed) return {};  // 第二次转换失败 -> 空串交由 fail-closed
    utf8[static_cast<std::size_t>(needed - 1)] = '\0';  // 显式置末尾 NUL
    return utf8;
}

// 真实适配器全集: 与 GTM 原版 nic.py 的 NicMapper 同源(GetAdaptersAddresses)。
// 只保留此全集内的 LUID 对应的 GetIfTable2 行, 以 FriendlyName 命名, 剔除 NDIS 过滤驱动 miniport 重复行。
bool read_adapter_universe(std::vector<AdapterUniverseEntry>& universe, std::string& error,
                           const NicWin32Provider& api) {
    ULONG size = 0;
    // 第一次调用取所需缓冲大小(ERROR_BUFFER_OVERFLOW 为预期)。
    const ULONG probe = api.get_adapters_addresses(AF_UNSPEC, 0, nullptr, nullptr, &size);
    if (probe != ERROR_BUFFER_OVERFLOW) {
        error = "GetAdaptersAddresses size query failed, status=" + std::to_string(probe);
        return false;
    }
    std::vector<unsigned char> buffer(size);
    auto* addresses = reinterpret_cast<PIP_ADAPTER_ADDRESSES>(buffer.data());
    ULONG status = api.get_adapters_addresses(AF_UNSPEC, 0, nullptr, addresses, &size);
    if (status == ERROR_BUFFER_OVERFLOW) {
        // 两次读取之间拓扑变化使所需缓冲变大: 按返回 size 重分配后重试一次。
        buffer.assign(size, 0);
        addresses = reinterpret_cast<PIP_ADAPTER_ADDRESSES>(buffer.data());
        status = api.get_adapters_addresses(AF_UNSPEC, 0, nullptr, addresses, &size);
    }
    if (status != NO_ERROR) {
        error = "GetAdaptersAddresses failed, status=" + std::to_string(status);
        return false;
    }
    for (auto* adapter = addresses; adapter != nullptr; adapter = adapter->Next) {
        AdapterUniverseEntry entry;
        entry.luid = adapter->Luid.Value;
        entry.if_index = adapter->IfIndex;
        entry.if_type = static_cast<std::uint32_t>(adapter->IfType);
        entry.friendly_name = utf8_from_wide(adapter->FriendlyName, api);
        universe.push_back(std::move(entry));
    }
    if (universe.empty()) {
        error = "GetAdaptersAddresses returned empty adapter universe";
        return false;
    }
    return true;
}

bool read_if_table_rows(std::vector<IfTableRowView>& rows, std::string& error,
                        const NicWin32Provider& api) {
    MIB_IF_TABLE2* table = nullptr;
    const NETIO_STATUS status = api.get_if_table2(&table);
    if (status != NO_ERROR || table == nullptr) {
        error = "GetIfTable2 failed, status=" + std::to_string(status);
        return false;
    }
    static_assert(IF_TYPE_SOFTWARE_LOOPBACK == kIfTypeSoftwareLoopback, "loopback iftype drift");
    for (ULONG i = 0; i < table->NumEntries; ++i) {
        const MIB_IF_ROW2& row = table->Table[i];
        IfTableRowView view;
        view.luid = row.InterfaceLuid.Value;
        view.alias = utf8_from_wide(row.Alias, api);
        view.type = row.Type;
        view.up = row.OperStatus == IfOperStatusUp && row.AdminStatus == NET_IF_ADMIN_STATUS_UP;
        view.out_octets = row.OutOctets;
        view.in_octets = row.InOctets;
        rows.push_back(std::move(view));
    }
    api.free_mib_table(table);
    return true;
}

class NicCountersWin32 final : public INicCounters {
public:
    explicit NicCountersWin32(NicWin32Provider api = {}) : api_(std::move(api)) {}

    NicReadResult read(const Config& config) override {
        return read_nic_counters(
            [this](std::vector<AdapterUniverseEntry>& universe, std::string& error) {
                return read_adapter_universe(universe, error, api_);
            },
            [this](std::vector<IfTableRowView>& rows, std::string& error) {
                return read_if_table_rows(rows, error, api_);
            },
            config);
    }

    OnLinkResult on_link_prefixes(const Config& config) override {
        OnLinkResult result;
        ULONG size = 0;
        // 第一次调用取所需缓冲大小(ERROR_BUFFER_OVERFLOW 为预期)。
        const ULONG probe =
            api_.get_adapters_addresses(AF_UNSPEC, GAA_FLAG_INCLUDE_PREFIX, nullptr, nullptr, &size);
        if (probe != ERROR_BUFFER_OVERFLOW) {
            // Win32 不保证设置 LastError, 必须取本次探测调用返回的状态码(可能为 0)。
            result.status = static_cast<int>(probe);
            return result;
        }
        std::vector<unsigned char> buffer(size);
        auto* addresses = reinterpret_cast<PIP_ADAPTER_ADDRESSES>(buffer.data());
        ULONG status =
            api_.get_adapters_addresses(AF_UNSPEC, GAA_FLAG_INCLUDE_PREFIX, nullptr, addresses, &size);
        if (status == ERROR_BUFFER_OVERFLOW) {
            // 两次读取之间拓扑变化使所需缓冲变大: 按返回 size 重分配后重试一次(与 read_adapter_universe 同口径)。
            buffer.assign(size, 0);
            addresses = reinterpret_cast<PIP_ADAPTER_ADDRESSES>(buffer.data());
            status = api_.get_adapters_addresses(AF_UNSPEC, GAA_FLAG_INCLUDE_PREFIX, nullptr, addresses, &size);
        }
        if (status != NO_ERROR) {
            result.status = static_cast<int>(status);
            return result;
        }
        std::set<std::string> seen;
        for (auto* adapter = addresses; adapter != nullptr; adapter = adapter->Next) {
            const std::string name = utf8_from_wide(adapter->FriendlyName, api_);
            if (adapter->IfType == IF_TYPE_SOFTWARE_LOOPBACK || is_loopback_adapter_name(name)) {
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

private:
    NicWin32Provider api_;
};

std::unique_ptr<INicCounters> make_nic_counters_with_provider(NicWin32Provider api) {
    return std::make_unique<NicCountersWin32>(std::move(api));
}

std::unique_ptr<INicCounters> make_nic_counters() {
    return make_nic_counters_with_provider({});
}

}  // namespace gtm::orch
