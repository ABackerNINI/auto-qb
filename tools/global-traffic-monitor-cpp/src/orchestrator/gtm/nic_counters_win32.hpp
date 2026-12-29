// Win32 网卡读取层的可注入系统调用入口(与 verify_collector_source_trusted 同类做法:
// 生产默认指向真实 Win32 API, 单测可注入替身逐分支验证缓冲探测、编码与字段映射)。
#pragma once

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

#include <memory>
#include <string>
#include <vector>

#include "gtm/nic_counters_pure.hpp"

namespace gtm::orch {

struct NicWin32Provider {
    ULONG(WINAPI* get_adapters_addresses)(ULONG, ULONG, PVOID, PIP_ADAPTER_ADDRESSES, PULONG) =
        &::GetAdaptersAddresses;
    NETIO_STATUS(WINAPI* get_if_table2)(PMIB_IF_TABLE2*) = &::GetIfTable2;
    void(WINAPI* free_mib_table)(PVOID) = &::FreeMibTable;
    int(WINAPI* wide_char_to_multi_byte)(UINT, DWORD, LPCWSTR, int, LPSTR, int, LPCSTR, LPBOOL) =
        &::WideCharToMultiByte;
};

[[nodiscard]] std::string utf8_from_wide(const wchar_t* wide, const NicWin32Provider& api = {});
bool read_adapter_universe(std::vector<AdapterUniverseEntry>& universe, std::string& error,
                           const NicWin32Provider& api = {});
bool read_if_table_rows(std::vector<IfTableRowView>& rows, std::string& error,
                        const NicWin32Provider& api = {});
[[nodiscard]] std::unique_ptr<INicCounters> make_nic_counters_with_provider(NicWin32Provider api);

}  // namespace gtm::orch
