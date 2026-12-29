// 3c 真机缺陷修复: GetIfTable2 原始行 + GetAdaptersAddresses 真实适配器全集 -> 去重计数器映射。
// 纯逻辑(不含 Win32 头): 平台层只做两次系统读取与值视图转换, 映射/过滤/失败语义全在此处,
// 供单测以替身注入验证(NDIS 过滤驱动 miniport 重复计数、名单解析失败 fail-closed)。
#pragma once

#include <cstddef>
#include <cstdint>
#include <mutex>
#include <regex>
#include <set>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

#include "gtm/orch_platform.hpp"

namespace gtm::orch {

inline constexpr std::uint32_t kIfTypeSoftwareLoopback = 24;  // IF_TYPE_SOFTWARE_LOOPBACK
// Windows 允许 256 个 WCHAR 的 FriendlyName, UTF-8 每 WCHAR 最多 4 字节 -> 1024 字节上限。
inline constexpr std::size_t kMaxFriendlyNameUtf8Bytes = 256 * 4;

// MIB_IF_ROW2 值视图: luid = InterfaceLuid.Value, up = OperStatus==Up && AdminStatus==Up。
struct IfTableRowView {
    std::uint64_t luid = 0;
    std::string alias;
    std::uint32_t type = 0;
    bool up = false;
    std::uint64_t out_octets = 0;
    std::uint64_t in_octets = 0;
};

// IP_ADAPTER_ADDRESSES 真实适配器全集条目(来自 GetAdaptersAddresses(AF_UNSPEC, 0, ...))。
struct AdapterUniverseEntry {
    std::uint64_t luid = 0;
    std::string friendly_name;
    std::uint32_t if_index = 0;
    std::uint32_t if_type = 0;
};

inline bool is_loopback_adapter_name(const std::string& name) {
    static const std::regex kLoopback(R"(^(lo|lo\d+|loopback\b.*)$)", std::regex::icase);
    return std::regex_search(name, kLoopback);
}

inline const std::regex& compiled_adapter_pattern(const std::string& pattern) {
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

inline bool match_adapter_patterns(const std::vector<std::string>& patterns, const std::string& name) {
    if (name.size() > kMaxFriendlyNameUtf8Bytes) {
        return false;  // 异常超长网卡名 fail-closed
    }
    for (const auto& pattern : patterns) {
        // 仅允许线性安全子集; 不在每次采样时重编译正则。
        if (is_supported_adapter_regex(pattern) &&
            std::regex_search(name, compiled_adapter_pattern(pattern))) {
            return true;
        }
    }
    return false;
}

// 原始 GetIfTable2 行 + GetAdaptersAddresses 真实适配器全集 -> 去重后的计数器映射。
// NDIS 过滤驱动 miniport 行有独立 LUID 且计数与物理网卡完全相同; 不在真实全集内的行一律跳过,
// 以全集 FriendlyName 命名后再走 include -> exclude -> 排除回环 -> 排除 down 的固定顺序。
// 全集为空 / LUID 重复 / FriendlyName 缺失或撞车 / 同一全集 LUID 命中多行均 fail-closed,
// 绝不退回原始整表(否则计数被放大)。
inline NicReadResult fail_nic_read(std::string error) {
    NicReadResult result;
    result.ok = false;
    result.error = std::move(error);
    return result;
}

[[nodiscard]] inline NicReadResult map_if_table_rows(
    const std::vector<IfTableRowView>& rows,
    const std::vector<AdapterUniverseEntry>& universe,
    const Config& config) {
    NicReadResult result;
    if (universe.empty()) {
        return fail_nic_read("GetAdaptersAddresses returned empty adapter universe");
    }
    if (rows.empty()) {
        // GetIfTable2 成功但零行: 与 fail-closed 口径一致, 绝不静默当零流量。
        return fail_nic_read("GetIfTable2 returned empty interface table");
    }
    std::unordered_map<std::uint64_t, const AdapterUniverseEntry*> by_luid;
    by_luid.reserve(universe.size());
    for (const auto& entry : universe) {
        if (!by_luid.emplace(entry.luid, &entry).second) {
            return fail_nic_read("duplicate adapter LUID in GetAdaptersAddresses universe: " +
                                 std::to_string(entry.luid));
        }
    }
    std::set<std::uint64_t> matched_luids;
    std::set<std::string> emitted_names;
    for (const auto& row : rows) {
        const auto it = by_luid.find(row.luid);
        if (it == by_luid.end()) {
            // NDIS QoS/WFP filter miniport 行不在真实适配器全集内, 跳过以免重复累加。
            continue;
        }
        if (!matched_luids.insert(row.luid).second) {
            return fail_nic_read("duplicate GetIfTable2 row for adapter LUID: " + std::to_string(row.luid));
        }
        const std::string& name = it->second->friendly_name;
        if (name.size() > kMaxFriendlyNameUtf8Bytes) {
            // 超上限的 UTF-8 网卡名会让 include/exclude 静默失配(甚至放行本应排除的网卡), 必须 fail-closed。
            return fail_nic_read("overlong FriendlyName for adapter LUID: " + std::to_string(row.luid));
        }
        const bool loopback = row.type == kIfTypeSoftwareLoopback || is_loopback_adapter_name(name);
        // 固定顺序: include -> exclude -> 排除回环 -> 排除 down; include 不能翻案后两者。
        if (!config.adapter_include.empty() && !match_adapter_patterns(config.adapter_include, name)) continue;
        if (!config.adapter_exclude.empty() && match_adapter_patterns(config.adapter_exclude, name)) continue;
        if (loopback) continue;
        if (!row.up) continue;
        // 仅对实际要输出的适配器要求 FriendlyName 非空: 排除/down 的虚拟适配器空名不应毁掉整轮读数。
        if (name.empty()) {
            return fail_nic_read("empty FriendlyName for adapter LUID: " + std::to_string(row.luid));
        }
        if (!emitted_names.insert(name).second) {
            return fail_nic_read("duplicate FriendlyName in GetAdaptersAddresses universe: " + name);
        }
        result.counters[name] = {row.out_octets, row.in_octets};
    }
    return result;
}

// 两个系统读取 provider 的可注入封装: 名单读取失败时直接 fail-closed, 不调用表行 provider。
// provider 签名: bool(std::vector<...>& out, std::string& error)。
template <typename UniverseProvider, typename RowsProvider>
[[nodiscard]] inline NicReadResult read_nic_counters(
    const UniverseProvider& universe_provider,
    const RowsProvider& rows_provider,
    const Config& config) {
    std::vector<AdapterUniverseEntry> universe;
    std::string error;
    if (!universe_provider(universe, error)) {
        return fail_nic_read(error.empty() ? "GetAdaptersAddresses failed" : std::move(error));
    }
    if (universe.empty()) {
        return fail_nic_read("GetAdaptersAddresses returned empty adapter universe");
    }
    std::vector<IfTableRowView> rows;
    if (!rows_provider(rows, error)) {
        return fail_nic_read(error.empty() ? "GetIfTable2 failed" : std::move(error));
    }
    return map_if_table_rows(rows, universe, config);
}

}  // namespace gtm::orch
