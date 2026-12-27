// GetAdaptersAddresses 直连前缀适配: 汇总全部单播地址, 不能只取每张网卡的第一个地址。
#pragma once

#include <optional>

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
// winsock2.h 必须先于 windows.h, 否则 iphlpapi.h 里依赖 _WINSOCK2API_ 的声明会被跳过。
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>

#include "gtm/platform.hpp"

namespace gtm::collector {

// 把 GAA 返回的单播地址 + OnLinkPrefixLength 转成 Cidr; 非法地址长度或前缀返回 nullopt。
[[nodiscard]] std::optional<Cidr> to_cidr(const SOCKET_ADDRESS& socket_address, ULONG prefix_length);

class AdapterPrefixes final : public IAdapterPrefixes {
public:
    AdapterPrefixReport read() override;
};

}  // namespace gtm::collector
