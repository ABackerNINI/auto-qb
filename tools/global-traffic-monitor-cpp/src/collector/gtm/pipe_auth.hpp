// 命名管道互认证: 受保护注册表密钥材料 + HMAC-SHA256 挑战响应(Win32)。
// 服务端身份由「持有专用服务 SID 专属密钥」证明, 客户端身份由受保护令牌
// (ImpersonateNamedPipeClient) 与 HMAC 证明; 不再调用未文档化的客户端 PID API。
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

namespace gtm::collector {

inline constexpr std::size_t kPipeAuthKeyBytes = 32;
inline constexpr std::size_t kPipeAuthNonceBytes = 32;
inline constexpr std::size_t kPipeAuthMacBytes = 32;
inline constexpr char kPipeAuthServerDomain[] = "gtm-pipe-server-v3";
inline constexpr char kPipeAuthClientDomain[] = "gtm-pipe-client-v3";

// 密钥提供者: 返回空向量表示密钥不可用, 握手续 fail-closed。
using PipeAuthKeyProvider = std::function<std::vector<std::uint8_t>()>;

// 生产默认提供者: 读取 HKLM\SYSTEM\CurrentControlSet\Services\<kServiceName>\PipeAuth\Key。
[[nodiscard]] std::vector<std::uint8_t> load_pipe_auth_key();

// 注册表密钥操作的注入点(默认均走真实 HKLM 生产路径, 仅供无提权单测覆盖真实 DACL 与密钥流程):
// root/subkey 指定测试键位置; service_sid/orchestrator_sid 覆盖 SID 解析;
// generate_key 覆盖 32 字节随机源; apply_dacl 覆盖受保护 DACL 应用(返回 Win32 错误码)。
struct PipeAuthKeyOps {
    HKEY root = HKEY_LOCAL_MACHINE;
    std::wstring subkey;
    std::function<std::wstring()> service_sid;
    std::function<std::wstring()> orchestrator_sid;
    std::function<std::vector<std::uint8_t>()> generate_key;
    std::function<LSTATUS(HKEY, PACL)> apply_dacl;
};

[[nodiscard]] std::vector<std::uint8_t> load_pipe_auth_key_with_ops(const PipeAuthKeyOps& ops);

// 构造 PipeAuth 注册表键的受保护 SDDL(D:P: SY/BA 完全控制, 专用服务 SID 与
// 可选编排层 SID 只读); 纯函数, 供单测校验 ACL 口径。
[[nodiscard]] std::string pipe_auth_registry_sddl(std::wstring_view service_sid,
                                                  std::wstring_view orchestrator_sid = {});

// 安装期生成/收敛 32 字节密钥与受保护 DACL(D:P: SY/BA 完全控制, 专用服务 SID 与
// 可选编排层 SID 只读); 已存在合法密钥则保留, 可重复执行。
bool ensure_pipe_auth_key(std::wstring& error);
bool ensure_pipe_auth_key_with_ops(std::wstring& error, const PipeAuthKeyOps& ops);

// 已安装服务的 NT SERVICE\<service_name> 规范 SID 字符串; 未安装时返回空。
[[nodiscard]] std::wstring service_sid_string(std::wstring_view service_name);

// 已安装服务的 NT SERVICE\<kServiceName> 规范 SID 字符串; 未安装时返回空。
[[nodiscard]] std::wstring collector_service_sid_string();

// 编排层专用账号 SID(环境变量 GTM_PIPE_AUTHORIZED_SID, 非法配置 fail-closed 返回空)。
[[nodiscard]] std::wstring orchestrator_sid_string();

// HMAC-SHA256(key, domain || client_nonce || server_nonce); 参数非法返回空向量。
[[nodiscard]] std::vector<std::uint8_t> pipe_auth_mac(std::span<const std::uint8_t> key,
                                                      std::string_view domain,
                                                      std::span<const std::uint8_t> client_nonce,
                                                      std::span<const std::uint8_t> server_nonce);

// 常量时间比较, 用于校验 MAC。
[[nodiscard]] bool pipe_auth_equal(std::span<const std::uint8_t> lhs,
                                   std::span<const std::uint8_t> rhs);

// 生成 32 字节随机 nonce; 失败返回 false(调用方必须 fail-closed)。
[[nodiscard]] bool make_pipe_auth_nonce(std::array<std::uint8_t, kPipeAuthNonceBytes>& out);

}  // namespace gtm::collector
