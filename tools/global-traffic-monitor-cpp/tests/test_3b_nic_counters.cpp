// 3c 真机缺陷回归: GetIfTable2 中 NDIS 过滤驱动 miniport 行与物理网卡共享计数,
// 必须按 GetAdaptersAddresses 真实适配器全集(LUID)去重后再走 AdapterFilter 固定顺序。
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <string>
#include <utility>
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

#include "doctest/doctest.h"

#include "gtm/nic_counters_win32.hpp"

namespace {

using namespace gtm;
using namespace gtm::orch;

constexpr std::uint64_t kPhysicalLuid = 0x1001;
constexpr std::uint64_t kLoopbackLuid = 0x2001;
constexpr std::uint32_t kIfTypeEthernet = 6;  // IF_TYPE_ETHERNET_CSMACD
constexpr std::uint64_t kPhysicalUp = 437068316;
constexpr std::uint64_t kPhysicalDown = 281065936;

IfTableRowView make_row(std::uint64_t luid, std::string alias, bool up = true,
                        std::uint32_t type = kIfTypeEthernet,
                        std::uint64_t out_octets = kPhysicalUp,
                        std::uint64_t in_octets = kPhysicalDown) {
    return IfTableRowView{luid, std::move(alias), type, up, out_octets, in_octets};
}

AdapterUniverseEntry make_entry(std::uint64_t luid, std::string friendly_name,
                                std::uint32_t if_index = 0,
                                std::uint32_t if_type = kIfTypeEthernet) {
    return AdapterUniverseEntry{luid, std::move(friendly_name), if_index, if_type};
}

// 本机 Windows 11 取证事实: GetIfTable2 的 4 行共享完全相同的计数, IsUp/AdminUp/Type 均通过旧过滤。
std::vector<IfTableRowView> forensic_rows() {
    return {
        make_row(kPhysicalLuid, "Ethernet0"),
        make_row(0x1002, "Ethernet0-QoS Packet Scheduler-0000"),
        make_row(0x1003, "Ethernet0-WFP 802.3 MAC Layer LightWeight Filter-0000"),
        make_row(0x1004, "Ethernet0-WFP Native MAC Layer LightWeight Filter-0000"),
        make_row(kLoopbackLuid, "Loopback Pseudo-Interface 1", true, kIfTypeSoftwareLoopback, 7, 7),
    };
}

// psutil.net_io_counters(pernic=True) / net_if_stats() 只暴露这两个键(同源 GetAdaptersAddresses)。
std::vector<AdapterUniverseEntry> forensic_universe() {
    return {
        make_entry(kPhysicalLuid, "Ethernet0", 4),
        make_entry(kLoopbackLuid, "Loopback Pseudo-Interface 1", 1, kIfTypeSoftwareLoopback),
    };
}

void check_only_physical(const NicReadResult& result) {
    CHECK(result.ok);
    CHECK(result.error.empty());
    REQUIRE(result.counters.size() == 1);
    CHECK(result.counters.at("Ethernet0").up == kPhysicalUp);
    CHECK(result.counters.at("Ethernet0").down == kPhysicalDown);
}

void check_expected_names(const NicReadResult& result, const std::vector<std::string>& expected) {
    CHECK(result.ok);
    CHECK(result.error.empty());
    REQUIRE(result.counters.size() == expected.size());
    for (const auto& name : expected) {
        CHECK(result.counters.count(name) == 1);
    }
}

// --- 可注入 Win32 系统调用替身: 逐分支验证缓冲探测、编码失败与真实字段映射 ---
struct FakeAdapter {
    std::uint64_t luid = 0;
    ULONG if_index = 0;
    IFTYPE if_type = IF_TYPE_ETHERNET_CSMACD;
    std::wstring friendly_name;
    bool friendly_name_null = false;
    bool has_v4 = false;
    std::uint8_t v4[4] = {};
    UINT8 prefix = 24;
};

struct FakeIfRow {
    std::uint64_t luid = 0;
    std::wstring alias;
    IFTYPE type = IF_TYPE_ETHERNET_CSMACD;
    IF_OPER_STATUS oper = IfOperStatusUp;
    NET_IF_ADMIN_STATUS admin = NET_IF_ADMIN_STATUS_UP;
    std::uint64_t in_octets = 0;
    std::uint64_t out_octets = 0;
};

struct FakeWin32 {
    std::vector<FakeAdapter> adapters;
    std::vector<FakeIfRow> if_rows;

    ULONG probe_status = ERROR_BUFFER_OVERFLOW;
    ULONG probe_size = 0;  // 0 -> 按 adapters 自动计算
    ULONG first_fill_status = NO_ERROR;
    ULONG second_fill_status = NO_ERROR;
    ULONG retry_size = 0;  // 0 -> 按 adapters 自动计算
    bool fail_wide_query = false;
    bool fail_wide_write = false;
    NETIO_STATUS if_table_status = NO_ERROR;
    bool if_table_null = false;

    std::vector<std::pair<ULONG, ULONG>> adapters_call_args;  // (Family, Flags)
    ULONG last_family = 0;
    ULONG last_flags = 0;
    int adapters_calls = 0;
    int adapters_probe_calls = 0;
    int adapters_fill_calls = 0;
    int if_table_calls = 0;
    int free_mib_calls = 0;
    int wide_calls = 0;
};

FakeWin32* g_fake = nullptr;

struct FakeWin32Scope {
    explicit FakeWin32Scope(FakeWin32* state) { g_fake = state; }
    ~FakeWin32Scope() { g_fake = nullptr; }
};

std::size_t align8(std::size_t value) { return (value + 7) & ~std::size_t{7}; }

std::size_t fake_adapters_bytes(const std::vector<FakeAdapter>& adapters) {
    std::size_t bytes = align8(adapters.size() * sizeof(IP_ADAPTER_ADDRESSES));
    for (const auto& a : adapters) {
        bytes = align8(bytes + (a.friendly_name.size() + 1) * sizeof(wchar_t));
        if (a.has_v4) {
            bytes = align8(bytes + sizeof(IP_ADAPTER_UNICAST_ADDRESS) + sizeof(sockaddr_in));
        }
    }
    return bytes;
}

ULONG WINAPI fake_get_adapters_addresses(ULONG family, ULONG flags, PVOID,
                                         PIP_ADAPTER_ADDRESSES addresses, PULONG size) {
    auto* f = g_fake;
    f->adapters_call_args.emplace_back(family, flags);
    f->last_family = family;
    f->last_flags = flags;
    // 每次读序列的第一次调用是 size query; 后续(含重试)均为填充。
    if (++f->adapters_calls == 1) {
        ++f->adapters_probe_calls;
        if (size != nullptr) {
            *size = f->probe_size != 0 ? f->probe_size
                                       : static_cast<ULONG>(fake_adapters_bytes(f->adapters));
        }
        return f->probe_status;
    }
    ++f->adapters_fill_calls;
    const ULONG status =
        f->adapters_fill_calls == 1 ? f->first_fill_status : f->second_fill_status;
    if (status != NO_ERROR) {
        if (size != nullptr && status == ERROR_BUFFER_OVERFLOW) {
            *size = f->retry_size != 0 ? f->retry_size
                                       : static_cast<ULONG>(fake_adapters_bytes(f->adapters));
        }
        return status;
    }
    const auto required = static_cast<ULONG>(fake_adapters_bytes(f->adapters));
    if (size == nullptr || *size < required) {
        if (size != nullptr) *size = required;
        return ERROR_BUFFER_OVERFLOW;
    }
    auto* base = reinterpret_cast<unsigned char*>(addresses);
    std::size_t offset = align8(f->adapters.size() * sizeof(IP_ADAPTER_ADDRESSES));
    for (std::size_t i = 0; i < f->adapters.size(); ++i) {
        const auto& desc = f->adapters[i];
        auto* adapter = &addresses[i];
        std::memset(adapter, 0, sizeof(*adapter));
        adapter->Length = sizeof(IP_ADAPTER_ADDRESSES);
        adapter->IfIndex = desc.if_index;
        adapter->IfType = desc.if_type;
        adapter->Luid.Value = desc.luid;
        adapter->Next = (i + 1 < f->adapters.size()) ? &addresses[i + 1] : nullptr;
        if (!desc.friendly_name_null) {
            auto* name = reinterpret_cast<wchar_t*>(base + offset);
            const auto name_bytes = (desc.friendly_name.size() + 1) * sizeof(wchar_t);
            offset = align8(offset + name_bytes);
            std::memcpy(name, desc.friendly_name.c_str(), name_bytes);
            adapter->FriendlyName = name;
        }
        if (desc.has_v4) {
            auto* ua = reinterpret_cast<PIP_ADAPTER_UNICAST_ADDRESS>(base + offset);
            offset += sizeof(IP_ADAPTER_UNICAST_ADDRESS);
            auto* sin = reinterpret_cast<sockaddr_in*>(base + offset);
            offset = align8(offset + sizeof(sockaddr_in));
            std::memset(ua, 0, sizeof(*ua));
            std::memset(sin, 0, sizeof(*sin));
            sin->sin_family = AF_INET;
            std::memcpy(&sin->sin_addr, desc.v4, 4);
            ua->Address.lpSockaddr = reinterpret_cast<sockaddr*>(sin);
            ua->Address.iSockaddrLength = sizeof(sockaddr_in);
            ua->OnLinkPrefixLength = desc.prefix;
            adapter->FirstUnicastAddress = ua;
        }
    }
    if (size != nullptr) *size = required;
    return NO_ERROR;
}

NETIO_STATUS WINAPI fake_get_if_table2(PMIB_IF_TABLE2* table) {
    auto* f = g_fake;
    ++f->if_table_calls;
    if (f->if_table_status != NO_ERROR || f->if_table_null || table == nullptr) {
        if (table != nullptr) *table = nullptr;
        return f->if_table_status;
    }
    const std::size_t bytes =
        sizeof(MIB_IF_TABLE2) +
        (f->if_rows.empty() ? 0 : (f->if_rows.size() - 1) * sizeof(MIB_IF_ROW2));
    auto* mem = static_cast<unsigned char*>(std::malloc(bytes));
    if (mem == nullptr) return ERROR_NOT_ENOUGH_MEMORY;
    std::memset(mem, 0, bytes);
    auto* t = reinterpret_cast<PMIB_IF_TABLE2>(mem);
    t->NumEntries = static_cast<ULONG>(f->if_rows.size());
    for (std::size_t i = 0; i < f->if_rows.size(); ++i) {
        const auto& desc = f->if_rows[i];
        auto& row = t->Table[i];
        row.InterfaceLuid.Value = desc.luid;
        std::memcpy(row.Alias, desc.alias.c_str(), (desc.alias.size() + 1) * sizeof(wchar_t));
        row.Type = desc.type;
        row.OperStatus = desc.oper;
        row.AdminStatus = desc.admin;
        row.InOctets = desc.in_octets;
        row.OutOctets = desc.out_octets;
    }
    *table = t;
    return NO_ERROR;
}

void WINAPI fake_free_mib_table(PVOID memory) {
    ++g_fake->free_mib_calls;
    std::free(memory);
}

int WINAPI fake_wide_char_to_multi_byte(UINT code_page, DWORD flags, LPCWSTR wide, int cch,
                                        LPSTR out, int cb, LPCSTR def, LPBOOL used) {
    auto* f = g_fake;
    ++f->wide_calls;
    if ((out == nullptr && f->fail_wide_query) || (out != nullptr && f->fail_wide_write)) {
        return 0;
    }
    return ::WideCharToMultiByte(code_page, flags, wide, cch, out, cb, def, used);
}

NicWin32Provider make_fake_provider() {
    NicWin32Provider api;
    api.get_adapters_addresses = &fake_get_adapters_addresses;
    api.get_if_table2 = &fake_get_if_table2;
    api.free_mib_table = &fake_free_mib_table;
    api.wide_char_to_multi_byte = &fake_wide_char_to_multi_byte;
    return api;
}

FakeAdapter fake_adapter(std::uint64_t luid, const wchar_t* name,
                         IFTYPE type = IF_TYPE_ETHERNET_CSMACD) {
    FakeAdapter a;
    a.luid = luid;
    a.if_index = static_cast<ULONG>(luid & 0xff);
    a.if_type = type;
    a.friendly_name = name;
    return a;
}

FakeIfRow fake_if_row(std::uint64_t luid, const wchar_t* alias, std::uint64_t out_octets,
                      std::uint64_t in_octets, IFTYPE type = IF_TYPE_ETHERNET_CSMACD,
                      IF_OPER_STATUS oper = IfOperStatusUp,
                      NET_IF_ADMIN_STATUS admin = NET_IF_ADMIN_STATUS_UP) {
    FakeIfRow r;
    r.luid = luid;
    r.alias = alias;
    r.type = type;
    r.oper = oper;
    r.admin = admin;
    r.out_octets = out_octets;
    r.in_octets = in_octets;
    return r;
}

}  // namespace

TEST_CASE("3c one physical NIC plus three NDIS filter miniport rows sharing counters are counted once") {
    const auto result = map_if_table_rows(forensic_rows(), forensic_universe(), Config{});
    check_only_physical(result);
    CHECK(result.counters.count("Ethernet0-QoS Packet Scheduler-0000") == 0);
    CHECK(result.counters.count("Ethernet0-WFP 802.3 MAC Layer LightWeight Filter-0000") == 0);
    CHECK(result.counters.count("Ethernet0-WFP Native MAC Layer LightWeight Filter-0000") == 0);
    CHECK(result.counters.count("Loopback Pseudo-Interface 1") == 0);

    // 同一口径经 provider 注入(read_nic_counters)验证, 两次系统读取各一次。
    int universe_calls = 0;
    int rows_calls = 0;
    const auto via_providers = read_nic_counters(
        [&](std::vector<AdapterUniverseEntry>& out, std::string& err) {
            ++universe_calls;
            out = forensic_universe();
            err.clear();
            return true;
        },
        [&](std::vector<IfTableRowView>& out, std::string& err) {
            ++rows_calls;
            out = forensic_rows();
            err.clear();
            return true;
        },
        Config{});
    check_only_physical(via_providers);
    CHECK(universe_calls == 1);
    CHECK(rows_calls == 1);
}

TEST_CASE("3c include -> exclude -> loopback -> down filter order is unchanged on FriendlyName") {
    std::vector<AdapterUniverseEntry> universe{
        make_entry(kPhysicalLuid, "Ethernet0", 4),
        make_entry(0x1002, "Ethernet1", 5),
        make_entry(0x1003, "Ethernet2", 6),
        make_entry(kLoopbackLuid, "Loopback Pseudo-Interface 1", 1, kIfTypeSoftwareLoopback),
    };
    std::vector<IfTableRowView> rows{
        make_row(kPhysicalLuid, "Ethernet0", true, kIfTypeEthernet, 100, 200),
        make_row(0x1011, "Ethernet0-QoS Packet Scheduler-0000", true, kIfTypeEthernet, 100, 200),
        make_row(0x1012, "Ethernet0-WFP 802.3 MAC Layer LightWeight Filter-0000", true, kIfTypeEthernet, 100, 200),
        make_row(0x1013, "Ethernet0-WFP Native MAC Layer LightWeight Filter-0000", true, kIfTypeEthernet, 100, 200),
        make_row(0x1002, "Ethernet1", true, kIfTypeEthernet, 300, 400),
        make_row(0x1003, "Ethernet2", false, kIfTypeEthernet, 500, 600),
        make_row(kLoopbackLuid, "Loopback Pseudo-Interface 1", true, kIfTypeSoftwareLoopback, 7, 7),
    };

    {
        Config cfg;
        const auto r = map_if_table_rows(rows, universe, cfg);
        check_expected_names(r, {"Ethernet0", "Ethernet1"});
        CHECK(r.counters.at("Ethernet0").up == 100);
        CHECK(r.counters.at("Ethernet0").down == 200);
        CHECK(r.counters.at("Ethernet1").up == 300);
        CHECK(r.counters.at("Ethernet1").down == 400);
    }
    {
        // include 命中全集全部网卡(含 exclude/loopback/down), 不能翻案后三步。
        Config cfg;
        cfg.adapter_include = {".*"};
        cfg.adapter_exclude = {"^Ethernet1$"};
        const auto r = map_if_table_rows(rows, universe, cfg);
        check_expected_names(r, {"Ethernet0"});
        CHECK(r.counters.at("Ethernet0").up == 100);
        CHECK(r.counters.at("Ethernet0").down == 200);
    }
    {
        // 名单按 FriendlyName 匹配: include 命中物理网卡 FriendlyName, 不命中过滤驱动别名。
        Config cfg;
        cfg.adapter_include = {"^Ethernet0$"};
        const auto r = map_if_table_rows(rows, universe, cfg);
        check_expected_names(r, {"Ethernet0"});
        CHECK(r.counters.at("Ethernet0").up == 100);
        CHECK(r.counters.at("Ethernet0").down == 200);
    }
    {
        // include 不能把回环网卡拉回来。
        Config cfg;
        cfg.adapter_include = {"^Loopback"};
        const auto r = map_if_table_rows(rows, universe, cfg);
        CHECK(r.ok);
        CHECK(r.counters.empty());
    }
    {
        // include 不能把 down 网卡拉回来; exclude 命中物理网卡后为空。
        Config cfg;
        cfg.adapter_include = {"^Ethernet2$"};
        CHECK(map_if_table_rows(rows, universe, cfg).counters.empty());
        cfg.adapter_include.clear();
        cfg.adapter_exclude = {"^Ethernet0$"};
        check_expected_names(map_if_table_rows(rows, universe, cfg), {"Ethernet1"});
    }
    {
        // 非法 include 正则 fail-closed(不放大、不误放行)。
        Config cfg;
        cfg.adapter_include = {"("};
        const auto r = map_if_table_rows(rows, universe, cfg);
        CHECK(r.ok);
        CHECK(r.counters.empty());
    }
}

TEST_CASE("3c adapter universe resolution failure fails closed instead of amplifying table rows") {
    int rows_calls = 0;
    const auto failed_universe = read_nic_counters(
        [](std::vector<AdapterUniverseEntry>&, std::string& err) {
            err = "GetAdaptersAddresses failed, status=1113";
            return false;
        },
        [&](std::vector<IfTableRowView>& out, std::string& err) {
            ++rows_calls;
            out = forensic_rows();
            err.clear();
            return true;
        },
        Config{});
    CHECK_FALSE(failed_universe.ok);
    CHECK(failed_universe.error == "GetAdaptersAddresses failed, status=1113");
    CHECK(failed_universe.counters.empty());
    CHECK(rows_calls == 0);  // 名单失败即停, 绝不退回原始 GetIfTable2 整表

    rows_calls = 0;
    const auto empty_universe = read_nic_counters(
        [](std::vector<AdapterUniverseEntry>&, std::string& err) {
            err.clear();
            return true;
        },
        [&](std::vector<IfTableRowView>& out, std::string& err) {
            ++rows_calls;
            out = forensic_rows();
            err.clear();
            return true;
        },
        Config{});
    CHECK_FALSE(empty_universe.ok);
    CHECK(empty_universe.error.find("empty adapter universe") != std::string::npos);
    CHECK(empty_universe.counters.empty());
    CHECK(rows_calls == 0);

    int universe_calls = 0;
    const auto failed_table = read_nic_counters(
        [&](std::vector<AdapterUniverseEntry>& out, std::string& err) {
            ++universe_calls;
            out = forensic_universe();
            err.clear();
            return true;
        },
        [](std::vector<IfTableRowView>&, std::string& err) {
            err = "GetIfTable2 failed, status=50";
            return false;
        },
        Config{});
    CHECK_FALSE(failed_table.ok);
    CHECK(failed_table.error == "GetIfTable2 failed, status=50");
    CHECK(failed_table.counters.empty());
    CHECK(universe_calls == 1);

    // 映射层的歧义输入同样 fail-closed。
    {
        auto dup_universe = forensic_universe();
        dup_universe.push_back(make_entry(kPhysicalLuid, "Ethernet0-Dup", 7));
        const auto r = map_if_table_rows(forensic_rows(), dup_universe, Config{});
        CHECK_FALSE(r.ok);
        CHECK(r.error.find("duplicate adapter LUID") != std::string::npos);
        CHECK(r.counters.empty());
    }
    {
        auto dup_rows = forensic_rows();
        dup_rows.push_back(make_row(kPhysicalLuid, "Ethernet0"));
        const auto r = map_if_table_rows(dup_rows, forensic_universe(), Config{});
        CHECK_FALSE(r.ok);
        CHECK(r.error.find("duplicate GetIfTable2 row") != std::string::npos);
        CHECK(r.counters.empty());
    }
    {
        auto blank_name = forensic_universe();
        blank_name[0].friendly_name.clear();
        const auto r = map_if_table_rows(forensic_rows(), blank_name, Config{});
        CHECK_FALSE(r.ok);
        CHECK(r.error.find("empty FriendlyName") != std::string::npos);
        CHECK(r.counters.empty());
    }
    {
        auto same_name = forensic_universe();
        auto rows = forensic_rows();
        same_name.push_back(make_entry(0x1005, "Ethernet0", 8));
        rows.push_back(make_row(0x1005, "Ethernet0-WFP 802.3 MAC Layer LightWeight Filter-0001",
                                true, kIfTypeEthernet, 999, 999));
        const auto r = map_if_table_rows(rows, same_name, Config{});
        CHECK_FALSE(r.ok);
        CHECK(r.error.find("duplicate FriendlyName") != std::string::npos);
        CHECK(r.counters.empty());
    }
}

TEST_CASE("3c empty FriendlyName fails closed only for adapters that would be emitted") {
    const auto rows = std::vector<IfTableRowView>{
        make_row(kPhysicalLuid, "Ethernet0", true, kIfTypeEthernet, 100, 200),
        make_row(0x1011, "", true, kIfTypeEthernet, 1, 1),
        make_row(0x1012, "", false, kIfTypeEthernet, 2, 2),
        make_row(0x1013, "", true, kIfTypeSoftwareLoopback, 3, 3),
    };
    {
        // 被 exclude 排除的空名适配器: 不毁掉整轮读数。
        std::vector<AdapterUniverseEntry> universe{make_entry(0x1011, "", 5)};
        Config cfg;
        cfg.adapter_exclude = {".*"};
        const auto r = map_if_table_rows(rows, universe, cfg);
        INFO(r.error);
        CHECK(r.ok);
        CHECK(r.counters.empty());
    }
    {
        // 被 include 排除的空名虚拟适配器: 正常网卡读数保留。
        std::vector<AdapterUniverseEntry> universe{
            make_entry(kPhysicalLuid, "Ethernet0", 4),
            make_entry(0x1011, "", 5),
            make_entry(0x1012, "", 6),
            make_entry(0x1013, "", 7),
        };
        Config cfg;
        cfg.adapter_include = {"^Ethernet0$"};
        const auto r = map_if_table_rows(rows, universe, cfg);
        INFO(r.error);
        CHECK(r.ok);
        CHECK(r.error.empty());
        REQUIRE(r.counters.size() == 1);
        CHECK(r.counters.at("Ethernet0").up == 100);
        CHECK(r.counters.at("Ethernet0").down == 200);
    }
    {
        // down 与回环的空名虚拟适配器: 无名单配置时也不影响正常网卡读数。
        std::vector<AdapterUniverseEntry> universe{
            make_entry(kPhysicalLuid, "Ethernet0", 4),
            make_entry(0x1012, "", 6),
            make_entry(0x1013, "", 7),
        };
        const auto r = map_if_table_rows(rows, universe, Config{});
        INFO(r.error);
        CHECK(r.ok);
        CHECK(r.error.empty());
        REQUIRE(r.counters.size() == 1);
        CHECK(r.counters.at("Ethernet0").up == 100);
        CHECK(r.counters.at("Ethernet0").down == 200);
    }

    // 实际要输出的适配器空名仍 fail-closed: 即使 include 为 ".*" 也不能静默放行。
    std::vector<AdapterUniverseEntry> blank_emitted{make_entry(kPhysicalLuid, "", 4)};
    Config include_all;
    include_all.adapter_include = {".*"};
    const auto failed = map_if_table_rows(rows, blank_emitted, include_all);
    CHECK_FALSE(failed.ok);
    CHECK(failed.error.find("empty FriendlyName") != std::string::npos);
    CHECK(failed.counters.empty());
}

TEST_CASE("3c GetIfTable2 returning zero rows fails closed instead of reporting zero traffic") {
    const auto r = read_nic_counters(
        [](std::vector<AdapterUniverseEntry>& out, std::string& err) {
            out = forensic_universe();
            err.clear();
            return true;
        },
        [](std::vector<IfTableRowView>&, std::string& err) {
            err.clear();
            return true;
        },
        Config{});
    CHECK_FALSE(r.ok);
    CHECK(r.error == "GetIfTable2 returned empty interface table");
    CHECK(r.counters.empty());

    // 全集为空优先报 GetAdaptersAddresses, 不把 GetIfTable2 空表当作原因。
    const auto both_empty = read_nic_counters(
        [](std::vector<AdapterUniverseEntry>&, std::string& err) {
            err.clear();
            return true;
        },
        [](std::vector<IfTableRowView>&, std::string& err) {
            err.clear();
            return true;
        },
        Config{});
    CHECK_FALSE(both_empty.ok);
    CHECK(both_empty.error == "GetAdaptersAddresses returned empty adapter universe");
    CHECK(both_empty.counters.empty());
}

TEST_CASE("3c FriendlyName over 256 WCHAR UTF-8 limit fails closed instead of bypassing regexes") {
    const std::string overlong_name(kMaxFriendlyNameUtf8Bytes + 1, 'x');
    CHECK(overlong_name.size() > kMaxFriendlyNameUtf8Bytes);
    CHECK_FALSE(match_adapter_patterns({".*"}, overlong_name));
    CHECK_FALSE(match_adapter_patterns({"^Ethernet0"}, overlong_name));
    CHECK_FALSE(match_adapter_patterns({"Ethernet"}, overlong_name));
    CHECK(match_adapter_patterns({".*"}, "Ethernet0"));

    std::vector<AdapterUniverseEntry> universe{
        make_entry(kPhysicalLuid, "Ethernet0", 4),
        make_entry(0x1005, overlong_name, 5),
    };
    std::vector<IfTableRowView> rows{
        make_row(kPhysicalLuid, "Ethernet0", true, kIfTypeEthernet, 100, 200),
        make_row(0x1005, "Ethernet0-Filter", true, kIfTypeEthernet, 999, 999),
    };
    Config cfg;
    cfg.adapter_include = {".*"};
    cfg.adapter_exclude = {"^Ethernet0$"};
    const auto r = map_if_table_rows(rows, universe, cfg);
    CHECK_FALSE(r.ok);
    CHECK(r.error.find("overlong FriendlyName") != std::string::npos);
    CHECK(r.counters.empty());
}

TEST_CASE("3c Chinese FriendlyName over 256 UTF-8 bytes still matches include/exclude regexes") {
    // 90 个中文字符 = 270 UTF-8 字节(旧 256 字节上限会令 include/exclude 同时失配)。
    const std::string chinese_prefix = "\xe7\xbd\x91";  // "网"
    std::string chinese_name;
    for (int i = 0; i < 90; ++i) chinese_name += chinese_prefix;
    chinese_name += " 1";
    CHECK(chinese_name.size() > 256);
    CHECK(chinese_name.size() <= kMaxFriendlyNameUtf8Bytes);
    CHECK(match_adapter_patterns({"^" + chinese_prefix}, chinese_name));
    CHECK(match_adapter_patterns({".*"}, chinese_name));
    CHECK_FALSE(match_adapter_patterns({"^Ethernet0$"}, chinese_name));

    std::vector<AdapterUniverseEntry> universe{
        make_entry(kPhysicalLuid, "Ethernet0", 4),
        make_entry(0x1005, chinese_name, 5),
    };
    std::vector<IfTableRowView> rows{
        make_row(kPhysicalLuid, "Ethernet0", true, kIfTypeEthernet, 100, 200),
        make_row(0x1005, "Chinese-Filter", true, kIfTypeEthernet, 999, 999),
    };
    {
        // exclude 必须命中中文名, 不能静默放行本应排除的网卡。
        Config cfg;
        cfg.adapter_exclude = {"^" + chinese_prefix};
        const auto r = map_if_table_rows(rows, universe, cfg);
        check_expected_names(r, {"Ethernet0"});
        CHECK(r.counters.at("Ethernet0").up == 100);
        CHECK(r.counters.at("Ethernet0").down == 200);
    }
    {
        Config cfg;
        cfg.adapter_include = {".*"};
        cfg.adapter_exclude = {"^" + chinese_prefix};
        const auto r = map_if_table_rows(rows, universe, cfg);
        check_expected_names(r, {"Ethernet0"});
    }
    {
        Config cfg;
        cfg.adapter_include = {"^" + chinese_prefix};
        const auto r = map_if_table_rows(rows, universe, cfg);
        check_expected_names(r, {chinese_name});
        CHECK(r.counters.at(chinese_name).up == 999);
        CHECK(r.counters.at(chinese_name).down == 999);
    }
}

TEST_CASE("3c Ethernet-typed FriendlyName loopback row is excluded and include cannot override") {
    CHECK(is_loopback_adapter_name("lo"));
    CHECK(is_loopback_adapter_name("lo0"));
    CHECK(is_loopback_adapter_name("Loopback Pseudo-Interface 1"));
    CHECK_FALSE(is_loopback_adapter_name("Ethernet0"));

    std::vector<AdapterUniverseEntry> universe{
        make_entry(kPhysicalLuid, "Ethernet0", 4),
        make_entry(0x1005, "lo0", 5, kIfTypeEthernet),  // 类型以太网但名字命中回环正则
        make_entry(0x1006, "Loopback Virtual 1", 6, kIfTypeEthernet),
    };
    std::vector<IfTableRowView> rows{
        make_row(kPhysicalLuid, "Ethernet0", true, kIfTypeEthernet, 100, 200),
        make_row(0x1005, "lo0", true, kIfTypeEthernet, 7, 7),
        make_row(0x1006, "Loopback Virtual 1", true, kIfTypeEthernet, 8, 8),
    };
    {
        const auto r = map_if_table_rows(rows, universe, Config{});
        check_expected_names(r, {"Ethernet0"});
        CHECK(r.counters.at("Ethernet0").up == 100);
        CHECK(r.counters.at("Ethernet0").down == 200);
    }
    {
        Config cfg;
        cfg.adapter_include = {".*"};
        const auto r = map_if_table_rows(rows, universe, cfg);
        check_expected_names(r, {"Ethernet0"});
    }
    {
        Config cfg;
        cfg.adapter_include = {"^lo0$", "^Loopback", "^Ethernet0$"};
        const auto r = map_if_table_rows(rows, universe, cfg);
        check_expected_names(r, {"Ethernet0"});
    }
}

TEST_CASE("3c colliding FriendlyName is deduplicated after filters, fail-closed only when both emitted") {
    std::vector<AdapterUniverseEntry> collision{
        make_entry(kPhysicalLuid, "Ethernet0", 4),
        make_entry(0x1005, "Ethernet0", 5),
    };
    {
        // 其中一条 down: 过滤后只剩唯一输出, 不触发重名 fail-closed。
        std::vector<IfTableRowView> rows{
            make_row(kPhysicalLuid, "Ethernet0", true, kIfTypeEthernet, 100, 200),
            make_row(0x1005, "Ethernet0-Filter", false, kIfTypeEthernet, 999, 999),
        };
        const auto r = map_if_table_rows(rows, collision, Config{});
        CHECK(r.ok);
        REQUIRE(r.counters.size() == 1);
        CHECK(r.counters.at("Ethernet0").up == 100);
        CHECK(r.counters.at("Ethernet0").down == 200);
    }
    {
        // 其中一条按回环类型排除: 同样只剩唯一输出。
        std::vector<IfTableRowView> rows{
            make_row(kPhysicalLuid, "Ethernet0", true, kIfTypeEthernet, 100, 200),
            make_row(0x1005, "Ethernet0-Loopback", true, kIfTypeSoftwareLoopback, 999, 999),
        };
        const auto r = map_if_table_rows(rows, collision, Config{});
        CHECK(r.ok);
        REQUIRE(r.counters.size() == 1);
        CHECK(r.counters.at("Ethernet0").up == 100);
        CHECK(r.counters.at("Ethernet0").down == 200);
    }
    {
        // 两条都被 exclude 排除: 无输出, 不算歧义。
        std::vector<IfTableRowView> rows{
            make_row(kPhysicalLuid, "Ethernet0", true, kIfTypeEthernet, 100, 200),
            make_row(0x1005, "Ethernet0-Filter", true, kIfTypeEthernet, 999, 999),
        };
        Config cfg;
        cfg.adapter_exclude = {"^Ethernet0$"};
        const auto r = map_if_table_rows(rows, collision, cfg);
        CHECK(r.ok);
        CHECK(r.counters.empty());
    }
    {
        // 两条同名且都进入输出: 歧义 fail-closed。
        std::vector<IfTableRowView> rows{
            make_row(kPhysicalLuid, "Ethernet0", true, kIfTypeEthernet, 100, 200),
            make_row(0x1005, "Ethernet0-Filter", true, kIfTypeEthernet, 999, 999),
        };
        const auto r = map_if_table_rows(rows, collision, Config{});
        CHECK_FALSE(r.ok);
        CHECK(r.error.find("duplicate FriendlyName") != std::string::npos);
        CHECK(r.counters.empty());
    }
}

TEST_CASE("3c providers returning false with empty error report default failure messages") {
    int rows_calls = 0;
    const auto failed_universe = read_nic_counters(
        [](std::vector<AdapterUniverseEntry>&, std::string& err) {
            err.clear();
            return false;
        },
        [&](std::vector<IfTableRowView>& out, std::string& err) {
            ++rows_calls;
            out = forensic_rows();
            err.clear();
            return true;
        },
        Config{});
    CHECK_FALSE(failed_universe.ok);
    CHECK(failed_universe.error == "GetAdaptersAddresses failed");
    CHECK(failed_universe.counters.empty());
    CHECK(rows_calls == 0);

    int universe_calls = 0;
    const auto failed_table = read_nic_counters(
        [&](std::vector<AdapterUniverseEntry>& out, std::string& err) {
            ++universe_calls;
            out = forensic_universe();
            err.clear();
            return true;
        },
        [](std::vector<IfTableRowView>&, std::string& err) {
            err.clear();
            return false;
        },
        Config{});
    CHECK_FALSE(failed_table.ok);
    CHECK(failed_table.error == "GetIfTable2 failed");
    CHECK(failed_table.counters.empty());
    CHECK(universe_calls == 1);
}

TEST_CASE("3c Win32 provider covers size query failure, overflow retry, empty universe and UTF-8 failures") {
    FakeWin32 state;
    FakeWin32Scope scope(&state);
    const auto api = make_fake_provider();

    {
        // size query 失败(非 ERROR_BUFFER_OVERFLOW)直接 fail-closed, 不发第二次调用。
        state.probe_status = NO_ERROR;
        state.adapters = {fake_adapter(kPhysicalLuid, L"Ethernet0")};
        std::string error;
        std::vector<AdapterUniverseEntry> universe;
        CHECK_FALSE(read_adapter_universe(universe, error, api));
        CHECK(error == "GetAdaptersAddresses size query failed, status=0");
        CHECK(universe.empty());
        CHECK(state.adapters_probe_calls == 1);
        CHECK(state.adapters_fill_calls == 0);
        REQUIRE(state.adapters_call_args.size() == 1);
        CHECK(state.adapters_call_args[0] == std::make_pair(AF_UNSPEC, 0UL));
        CHECK(state.last_family == AF_UNSPEC);
        CHECK(state.last_flags == 0);
    }
    {
        // 二次 ERROR_BUFFER_OVERFLOW: 按返回 size 重分配并重试一次后成功。
        state = FakeWin32{};
        state.adapters = {fake_adapter(kPhysicalLuid, L"Ethernet0", IF_TYPE_ETHERNET_CSMACD),
                          fake_adapter(kLoopbackLuid, L"Loopback Pseudo-Interface 1",
                                       IF_TYPE_SOFTWARE_LOOPBACK)};
        state.adapters[0].if_index = 4;
        state.adapters[1].if_index = 1;
        state.first_fill_status = ERROR_BUFFER_OVERFLOW;
        state.retry_size = static_cast<ULONG>(fake_adapters_bytes(state.adapters) + 64);
        std::string error;
        std::vector<AdapterUniverseEntry> universe;
        REQUIRE(read_adapter_universe(universe, error, api));
        CHECK(error.empty());
        CHECK(state.adapters_probe_calls == 1);
        CHECK(state.adapters_fill_calls == 2);
        REQUIRE(state.adapters_call_args.size() == 3);
        for (const auto& [family, flags] : state.adapters_call_args) {
            CHECK(family == AF_UNSPEC);
            CHECK(flags == 0);
        }
        CHECK(state.last_family == AF_UNSPEC);
        CHECK(state.last_flags == 0);
        REQUIRE(universe.size() == 2);
        CHECK(universe[0].luid == kPhysicalLuid);
        CHECK(universe[0].friendly_name == "Ethernet0");
        CHECK(universe[0].if_index == 4);
        CHECK(universe[0].if_type == kIfTypeEthernet);
        CHECK(universe[1].luid == kLoopbackLuid);
        CHECK(universe[1].friendly_name == "Loopback Pseudo-Interface 1");
        CHECK(universe[1].if_index == 1);
        CHECK(universe[1].if_type == kIfTypeSoftwareLoopback);
    }
    {
        // 重试仍失败: fail-closed, 且只重试一次。
        state = FakeWin32{};
        state.adapters = {fake_adapter(kPhysicalLuid, L"Ethernet0")};
        state.first_fill_status = ERROR_BUFFER_OVERFLOW;
        state.second_fill_status = ERROR_NO_DATA;
        std::string error;
        std::vector<AdapterUniverseEntry> universe;
        CHECK_FALSE(read_adapter_universe(universe, error, api));
        CHECK(error == "GetAdaptersAddresses failed, status=" + std::to_string(ERROR_NO_DATA));
        CHECK(universe.empty());
        CHECK(state.adapters_fill_calls == 2);
    }
    {
        // 空全集直接 fail-closed。
        state = FakeWin32{};
        std::string error;
        std::vector<AdapterUniverseEntry> universe;
        CHECK_FALSE(read_adapter_universe(universe, error, api));
        CHECK(error == "GetAdaptersAddresses returned empty adapter universe");
        CHECK(universe.empty());
    }
    {
        // FriendlyName 为 nullptr -> 空串; 参与输出时 fail-closed, 被排除时不影响正常网卡。
        state = FakeWin32{};
        state.adapters = {fake_adapter(kPhysicalLuid, L"Ethernet0"),
                          fake_adapter(0x1005, L"")};
        state.adapters[1].friendly_name_null = true;
        state.if_rows = {fake_if_row(kPhysicalLuid, L"Ethernet0", 100, 200),
                         fake_if_row(0x1005, L"Null-Name", 999, 999, kIfTypeEthernet,
                                     IfOperStatusDown, NET_IF_ADMIN_STATUS_UP)};
        Config cfg;
        auto counters = make_nic_counters_with_provider(api);
        const auto ok_result = counters->read(cfg);
        CHECK(ok_result.ok);
        REQUIRE(ok_result.counters.size() == 1);
        CHECK(ok_result.counters.at("Ethernet0").up == 100);
        CHECK(ok_result.counters.at("Ethernet0").down == 200);

        state.if_rows[1].oper = IfOperStatusUp;
        const auto failed_result = counters->read(cfg);
        CHECK_FALSE(failed_result.ok);
        CHECK(failed_result.error.find("empty FriendlyName") != std::string::npos);
        CHECK(failed_result.counters.empty());
    }
    {
        // WideCharToMultiByte 第一次/第二次失败均返回空串交由 fail-closed。
        state = FakeWin32{};
        CHECK(utf8_from_wide(nullptr, api).empty());
        CHECK(utf8_from_wide(L"", api).empty());  // 空宽串 needed==1
        CHECK(utf8_from_wide(L"以太网 1", api) == "\xe4\xbb\xa5\xe5\xa4\xaa\xe7\xbd\x91 1");
        CHECK(utf8_from_wide(L"Ethernet0", api) == "Ethernet0");
        CHECK(state.wide_calls == 5);  // 空串 1 次 needed 查询 + 两个非空串各 2 次

        state.fail_wide_query = true;
        CHECK(utf8_from_wide(L"Ethernet0", api).empty());
        CHECK(state.wide_calls == 6);

        state.fail_wide_query = false;
        state.fail_wide_write = true;
        CHECK(utf8_from_wide(L"Ethernet0", api).empty());
        CHECK(state.wide_calls == 8);

        state.adapters = {fake_adapter(kPhysicalLuid, L"Ethernet0")};
        state.if_rows = {fake_if_row(kPhysicalLuid, L"Ethernet0", 100, 200)};
        const auto failed = make_nic_counters_with_provider(api)->read(Config{});
        CHECK_FALSE(failed.ok);
        CHECK(failed.error.find("empty FriendlyName") != std::string::npos);
        CHECK(failed.counters.empty());
    }
}

TEST_CASE("3c Win32 provider maps real adapter and interface table fields") {
    FakeWin32 state;
    FakeWin32Scope scope(&state);
    const auto api = make_fake_provider();
    state.adapters = {fake_adapter(kPhysicalLuid, L"Ethernet0", IF_TYPE_ETHERNET_CSMACD),
                      fake_adapter(0x1012, L"Ethernet1", IF_TYPE_ETHERNET_CSMACD),
                      fake_adapter(kLoopbackLuid, L"Loopback Pseudo-Interface 1",
                                   IF_TYPE_SOFTWARE_LOOPBACK)};
    state.adapters[0].if_index = 4;
    state.adapters[1].if_index = 5;
    state.adapters[2].if_index = 1;
    state.if_rows = {
        fake_if_row(kPhysicalLuid, L"Ethernet0", kPhysicalUp, kPhysicalDown),
        fake_if_row(0x1002, L"Ethernet0-QoS Packet Scheduler-0000", kPhysicalUp, kPhysicalDown),
        fake_if_row(0x1012, L"Ethernet1", 300, 400, kIfTypeEthernet, IfOperStatusUp,
                    NET_IF_ADMIN_STATUS_DOWN),
        fake_if_row(kLoopbackLuid, L"Loopback Pseudo-Interface 1", 7, 7,
                    kIfTypeSoftwareLoopback),
    };

    std::vector<AdapterUniverseEntry> universe;
    std::string error;
    REQUIRE(read_adapter_universe(universe, error, api));
    REQUIRE(universe.size() == 3);
    CHECK(universe[0].luid == kPhysicalLuid);
    CHECK(universe[0].friendly_name == "Ethernet0");
    CHECK(universe[0].if_index == 4);
    CHECK(universe[1].luid == 0x1012);
    CHECK(universe[1].friendly_name == "Ethernet1");
    CHECK(universe[1].if_index == 5);
    CHECK(universe[2].luid == kLoopbackLuid);
    CHECK(universe[2].friendly_name == "Loopback Pseudo-Interface 1");
    CHECK(universe[2].if_type == kIfTypeSoftwareLoopback);

    std::vector<IfTableRowView> rows;
    REQUIRE(read_if_table_rows(rows, error, api));
    REQUIRE(rows.size() == 4);
    CHECK(rows[0].luid == kPhysicalLuid);
    CHECK(rows[0].alias == "Ethernet0");
    CHECK(rows[0].type == kIfTypeEthernet);
    CHECK(rows[0].up);  // OperStatusUp + AdminUp
    CHECK(rows[0].out_octets == kPhysicalUp);
    CHECK(rows[0].in_octets == kPhysicalDown);
    CHECK(rows[1].alias == "Ethernet0-QoS Packet Scheduler-0000");
    CHECK_FALSE(rows[2].up);  // OperStatusUp + AdminDown
    CHECK(rows[2].out_octets == 300);
    CHECK(rows[2].in_octets == 400);
    CHECK(rows[3].luid == kLoopbackLuid);
    CHECK(rows[3].type == kIfTypeSoftwareLoopback);
    CHECK(state.if_table_calls == 1);
    CHECK(state.free_mib_calls == 1);

    // 重置替身计数, 单独验证 NIC 读数入口的探测/填充/释放次数。
    state.adapters_calls = 0;
    state.adapters_probe_calls = 0;
    state.adapters_fill_calls = 0;
    state.if_table_calls = 0;
    state.free_mib_calls = 0;
    const auto result = make_nic_counters_with_provider(api)->read(Config{});
    check_only_physical(result);
    CHECK(state.adapters_probe_calls == 1);
    CHECK(state.adapters_fill_calls == 1);
    CHECK(state.if_table_calls == 1);
    CHECK(state.free_mib_calls == 1);
}

TEST_CASE("3c on_link_prefixes filters FriendlyName loopback even when IfType is Ethernet") {
    FakeWin32 state;
    FakeWin32Scope scope(&state);
    const auto api = make_fake_provider();
    const auto make_v4_adapter = [](std::uint64_t luid, const wchar_t* name) {
        auto a = fake_adapter(luid, name, IF_TYPE_ETHERNET_CSMACD);
        a.has_v4 = true;
        a.v4[0] = 192;
        a.v4[1] = 168;
        a.v4[2] = 10;
        a.v4[3] = 7;
        a.prefix = 24;
        return a;
    };

    {
        state.adapters = {make_v4_adapter(0x1005, L"lo0"),
                          make_v4_adapter(kPhysicalLuid, L"Ethernet0")};
        const auto result = make_nic_counters_with_provider(api)->on_link_prefixes(Config{});
        CHECK(result.status == 0);
        CHECK(state.last_family == AF_UNSPEC);
        CHECK(state.last_flags == GAA_FLAG_INCLUDE_PREFIX);
        REQUIRE(state.adapters_call_args.size() == 2);
        for (const auto& [family, flags] : state.adapters_call_args) {
            CHECK(family == AF_UNSPEC);
            CHECK(flags == GAA_FLAG_INCLUDE_PREFIX);
        }
        CHECK(result.unicast_address_count == 1);  // lo0 在遍历单播地址前就被过滤
        REQUIRE(result.prefixes.size() == 1);
        CHECK(result.prefixes[0].to_string() == "192.168.10.0/24");
    }
    {
        state = FakeWin32{};
        state.adapters = {make_v4_adapter(0x1005, L"Loopback Pseudo-Interface 1")};
        const auto result = make_nic_counters_with_provider(api)->on_link_prefixes(Config{});
        CHECK(result.status == 0);
        CHECK(result.unicast_address_count == 0);
        CHECK(result.prefixes.empty());
    }
}

TEST_CASE("3c GetIfTable2 failure or null table fails closed in read_if_table_rows and read") {
    FakeWin32 state;
    FakeWin32Scope scope(&state);
    const auto api = make_fake_provider();
    state.adapters = {fake_adapter(kPhysicalLuid, L"Ethernet0")};
    state.if_rows = {fake_if_row(kPhysicalLuid, L"Ethernet0", 100, 200)};
    state.if_table_status = ERROR_GEN_FAILURE;
    {
        std::string error;
        std::vector<IfTableRowView> rows;
        CHECK_FALSE(read_if_table_rows(rows, error, api));
        CHECK(error == "GetIfTable2 failed, status=" + std::to_string(ERROR_GEN_FAILURE));
        CHECK(rows.empty());
        CHECK(state.if_table_calls == 1);
        CHECK(state.free_mib_calls == 0);

        const auto result = make_nic_counters_with_provider(api)->read(Config{});
        CHECK_FALSE(result.ok);
        CHECK(result.error.find("GetIfTable2 failed") != std::string::npos);
        CHECK(result.counters.empty());
        CHECK(state.if_table_calls == 2);
        CHECK(state.free_mib_calls == 0);
    }
    {
        // status==NO_ERROR 但 table==nullptr 同样 fail-closed。
        state = FakeWin32{};
        state.adapters = {fake_adapter(kPhysicalLuid, L"Ethernet0")};
        state.if_rows = {fake_if_row(kPhysicalLuid, L"Ethernet0", 100, 200)};
        state.if_table_null = true;
        std::string error;
        std::vector<IfTableRowView> rows;
        CHECK_FALSE(read_if_table_rows(rows, error, api));
        CHECK(error == "GetIfTable2 failed, status=0");
        CHECK(rows.empty());
        CHECK(state.if_table_calls == 1);
        CHECK(state.free_mib_calls == 0);

        const auto result = make_nic_counters_with_provider(api)->read(Config{});
        CHECK_FALSE(result.ok);
        CHECK(result.error.find("GetIfTable2 failed") != std::string::npos);
        CHECK(result.counters.empty());
    }
}

TEST_CASE("3c on_link_prefixes probe, fill, overflow retry and encoding failures") {
    FakeWin32 state;
    FakeWin32Scope scope(&state);
    const auto api = make_fake_provider();
    const auto make_v4_adapter = [](std::uint64_t luid, const wchar_t* name) {
        auto a = fake_adapter(luid, name, IF_TYPE_ETHERNET_CSMACD);
        a.has_v4 = true;
        a.v4[0] = 192;
        a.v4[1] = 168;
        a.v4[2] = 10;
        a.v4[3] = 7;
        a.prefix = 24;
        return a;
    };

    {
        // 探针失败必须返回 api 的 ULONG 状态码, 不能取 ::GetLastError()(可能为 0 被当成功)。
        state.probe_status = ERROR_ACCESS_DENIED;
        state.adapters = {make_v4_adapter(kPhysicalLuid, L"Ethernet0")};
        const auto result = make_nic_counters_with_provider(api)->on_link_prefixes(Config{});
        CHECK(result.status == static_cast<int>(ERROR_ACCESS_DENIED));
        CHECK(result.unicast_address_count == 0);
        CHECK(result.prefixes.empty());
        CHECK(state.adapters_probe_calls == 1);
        CHECK(state.adapters_fill_calls == 0);
        CHECK(state.last_family == AF_UNSPEC);
        CHECK(state.last_flags == GAA_FLAG_INCLUDE_PREFIX);
    }
    {
        // 探针返回 NO_ERROR(非 ERROR_BUFFER_OVERFLOW): status=0 但绝不产出前缀。
        state = FakeWin32{};
        state.probe_status = NO_ERROR;
        state.adapters = {make_v4_adapter(kPhysicalLuid, L"Ethernet0")};
        const auto result = make_nic_counters_with_provider(api)->on_link_prefixes(Config{});
        CHECK(result.status == 0);
        CHECK(result.unicast_address_count == 0);
        CHECK(result.prefixes.empty());
        CHECK(state.adapters_fill_calls == 0);
    }
    {
        // 填充失败直接返回状态码, 不重试。
        state = FakeWin32{};
        state.first_fill_status = ERROR_NO_DATA;
        state.adapters = {make_v4_adapter(kPhysicalLuid, L"Ethernet0")};
        const auto result = make_nic_counters_with_provider(api)->on_link_prefixes(Config{});
        CHECK(result.status == static_cast<int>(ERROR_NO_DATA));
        CHECK(result.unicast_address_count == 0);
        CHECK(result.prefixes.empty());
        CHECK(state.adapters_probe_calls == 1);
        CHECK(state.adapters_fill_calls == 1);
    }
    {
        // 填充 ERROR_BUFFER_OVERFLOW: 按返回 size 重分配并重试一次后成功。
        state = FakeWin32{};
        state.first_fill_status = ERROR_BUFFER_OVERFLOW;
        state.retry_size = static_cast<ULONG>(
            fake_adapters_bytes({make_v4_adapter(kPhysicalLuid, L"Ethernet0")}) + 64);
        state.adapters = {make_v4_adapter(kPhysicalLuid, L"Ethernet0")};
        const auto result = make_nic_counters_with_provider(api)->on_link_prefixes(Config{});
        CHECK(result.status == 0);
        CHECK(result.unicast_address_count == 1);
        REQUIRE(result.prefixes.size() == 1);
        CHECK(result.prefixes[0].to_string() == "192.168.10.0/24");
        CHECK(state.adapters_fill_calls == 2);
        REQUIRE(state.adapters_call_args.size() == 3);
        for (const auto& [family, flags] : state.adapters_call_args) {
            CHECK(family == AF_UNSPEC);
            CHECK(flags == GAA_FLAG_INCLUDE_PREFIX);
        }
    }
    {
        // 重试仍失败: 返回最后一次状态码, 只重试一次。
        state = FakeWin32{};
        state.first_fill_status = ERROR_BUFFER_OVERFLOW;
        state.second_fill_status = ERROR_NO_DATA;
        state.adapters = {make_v4_adapter(kPhysicalLuid, L"Ethernet0")};
        const auto result = make_nic_counters_with_provider(api)->on_link_prefixes(Config{});
        CHECK(result.status == static_cast<int>(ERROR_NO_DATA));
        CHECK(result.unicast_address_count == 0);
        CHECK(result.prefixes.empty());
        CHECK(state.adapters_fill_calls == 2);
    }
    {
        // FriendlyName 为 nullptr: utf8_from_wide 返回空串, 不按名字判回环, 前缀照常采集。
        state = FakeWin32{};
        state.adapters = {make_v4_adapter(kPhysicalLuid, L"Ethernet0")};
        state.adapters[0].friendly_name_null = true;
        const auto result = make_nic_counters_with_provider(api)->on_link_prefixes(Config{});
        CHECK(result.status == 0);
        CHECK(result.unicast_address_count == 1);
        REQUIRE(result.prefixes.size() == 1);
        CHECK(result.prefixes[0].to_string() == "192.168.10.0/24");
    }
    {
        // WideCharToMultiByte 查询失败: utf8_from_wide 返回空串, 前缀仍按单播地址采集。
        state = FakeWin32{};
        state.fail_wide_query = true;
        state.adapters = {make_v4_adapter(kPhysicalLuid, L"Ethernet0")};
        const auto result = make_nic_counters_with_provider(api)->on_link_prefixes(Config{});
        CHECK(result.status == 0);
        CHECK(result.unicast_address_count == 1);
        REQUIRE(result.prefixes.size() == 1);
        CHECK(result.prefixes[0].to_string() == "192.168.10.0/24");
        CHECK(state.wide_calls >= 1);
    }
}

TEST_CASE("3c Win32 provider UTF-8 Chinese FriendlyName flows into include/exclude regexes") {
    FakeWin32 state;
    FakeWin32Scope scope(&state);
    const auto api = make_fake_provider();
    const std::string chinese_prefix = "\xe7\xbd\x91";  // "网" (U+7F51)
    std::wstring chinese_wide;
    std::string chinese_utf8;
    for (int i = 0; i < 90; ++i) {
        chinese_wide += L'\x7f51';
        chinese_utf8 += chinese_prefix;
    }
    chinese_wide += L" 1";
    chinese_utf8 += " 1";
    CHECK(chinese_utf8.size() > 256);
    CHECK(chinese_utf8.size() <= kMaxFriendlyNameUtf8Bytes);
    state.adapters = {fake_adapter(kPhysicalLuid, L"Ethernet0"),
                      fake_adapter(0x1005, chinese_wide.c_str())};
    state.if_rows = {fake_if_row(kPhysicalLuid, L"Ethernet0", 100, 200),
                     fake_if_row(0x1005, L"Chinese-Filter", 999, 999)};

    {
        Config cfg;
        cfg.adapter_exclude = {"^" + chinese_prefix};
        const auto r = make_nic_counters_with_provider(api)->read(cfg);
        check_expected_names(r, {"Ethernet0"});
        CHECK(r.counters.at("Ethernet0").up == 100);
        CHECK(r.counters.at("Ethernet0").down == 200);
    }
    {
        state.adapters_calls = 0;
        state.adapters_probe_calls = 0;
        state.adapters_fill_calls = 0;
        Config cfg;
        cfg.adapter_include = {"^" + chinese_prefix};
        const auto r = make_nic_counters_with_provider(api)->read(cfg);
        check_expected_names(r, {chinese_utf8});
        CHECK(r.counters.at(chinese_utf8).up == 999);
        CHECK(r.counters.at(chinese_utf8).down == 999);
    }
}
