// 命名管道服务端与客户端(Win32 适配)。
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <string>
#include <string_view>

#include "gtm/pipe_auth.hpp"
#include "gtm/platform.hpp"

namespace gtm::collector {

// 已连接管道的 I/O 总超时默认值(仅约束已建立的连接, 空闲监听不受影响)。
inline constexpr std::uint64_t kDefaultConnectionIoTimeoutMs = 10000;
inline constexpr std::size_t kDefaultPipeBufferSize = kPipeHeaderSize + kMaxPipePayloadBytes;

// 安全边界说明(v3 互认证):
// 1. 受保护 DACL(D:P): 仅 SY/BA/专用服务 SID(NT SERVICE\<kServiceName>)持 0x12019f
//    (含 FILE_CREATE_PIPE_INSTANCE), 其余主体仅 0x12008b;
// 2. PIPE_REJECT_REMOTE_CLIENTS + FILE_FLAG_FIRST_PIPE_INSTANCE 拒绝远程与抢占实例;
// 3. 文档化挑战响应握手(AuthHello/AuthChallenge/AuthProof): 服务端以受专用服务 SID
//    保护的注册表密钥证明身份, 客户端以 HMAC 与受保护令牌证明身份;
// 4. 写操作边界 = 服务端 ImpersonateNamedPipeClient + verify_impersonated_token。
// 客户端句柄上不调用未文档化的 GetNamedPipeServerProcessId。

// 单测注入点: 替换 SetLanTable 的客户端模拟令牌特权判定; 生产路径为空。
using ClientTokenPredicate = std::function<bool()>;

// 构造管道监听句柄的受保护 DACL(service_sid_override 非空时覆盖服务 SID 解析); 纯函数。
[[nodiscard]] std::string pipe_server_authorized_sddl(std::wstring_view service_sid_override = {});

class PipeServer final : public IPipeServer {
public:
    explicit PipeServer(std::wstring name = std::wstring(kPipeName),
                        std::uint64_t connection_io_timeout_ms = kDefaultConnectionIoTimeoutMs,
                        std::size_t pipe_buffer_size = kDefaultPipeBufferSize,
                        ClientTokenPredicate client_token_predicate = nullptr,
                        PipeAuthKeyProvider key_provider = nullptr,
                        std::wstring service_sid_override = {});
    ~PipeServer() override;

    bool serve_one(FrameHandler handler, ErrorReporter on_error, StopPredicate should_stop) override;
    void cancel() override;

private:
    std::wstring name_;
    std::uint64_t connection_io_timeout_ms_;
    std::size_t pipe_buffer_size_;
    ClientTokenPredicate client_token_predicate_;
    PipeAuthKeyProvider key_provider_;
    std::wstring service_sid_override_;
    void* stop_event_ = nullptr;  // HANDLE, 避免本头引入 Windows 头
};

class PipeClient final : public IPipeClient {
public:
    // key_provider 为空时走生产默认 load_pipe_auth_key(); 密钥不可用则握手 fail-closed。
    explicit PipeClient(std::wstring name = std::wstring(kPipeName),
                        PipeAuthKeyProvider key_provider = nullptr);
    bool request_snapshot(Snapshot& out, std::string& error) override;
    bool set_lan_table(const LanTablePayload& table, std::string& error) override;

private:
    bool roundtrip(MessageType type, const std::vector<std::uint8_t>& payload,
                   MessageType expected_response, std::vector<std::uint8_t>& response_payload,
                   std::string& error);

    std::wstring name_;
    PipeAuthKeyProvider key_provider_;
};

}  // namespace gtm::collector
