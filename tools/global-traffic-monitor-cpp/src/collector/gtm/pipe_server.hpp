// 命名管道服务端与客户端(Win32 适配)。
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <string>

#include "gtm/platform.hpp"

namespace gtm::collector {

// 已连接管道的 I/O 总超时默认值(仅约束已建立的连接, 空闲监听不受影响)。
inline constexpr std::uint64_t kDefaultConnectionIoTimeoutMs = 10000;
inline constexpr std::size_t kDefaultPipeBufferSize = kPipeHeaderSize + kMaxPipePayloadBytes;

// 安全边界说明(F33/F34):
// 主边界 = 受保护 DACL(D:P, 不向 AU 开放) + PIPE_REJECT_REMOTE_CLIENTS(拒绝远程 SMB)
//          + FILE_FLAG_FIRST_PIPE_INSTANCE(拒绝接入已存在的同名管道);
// 客户端句柄上的 GetNamedPipeServerProcessId 属未文档化行为, 只作 best-effort 辅助校验,
// 不作为唯一安全边界(严格实现可能 fail-closed, 但不影响主边界的防抢占能力)。

// 单测注入点: 替换“服务端进程 pid”的最终判定; 生产路径为空。
using ServerTokenPredicate = std::function<bool(std::uint32_t)>;
// 单测注入点: 替换服务端进程令牌(已复制为 impersonation token)的特权判定; 生产路径为空。
using ServerTokenCheck = std::function<bool(void*)>;
// 单测注入点: 替换 SetLanTable 的客户端模拟令牌特权判定; 生产路径为空。
using ClientTokenPredicate = std::function<bool()>;

class PipeServer final : public IPipeServer {
public:
    explicit PipeServer(std::wstring name = std::wstring(kPipeName),
                        std::uint64_t connection_io_timeout_ms = kDefaultConnectionIoTimeoutMs,
                        std::size_t pipe_buffer_size = kDefaultPipeBufferSize,
                        ClientTokenPredicate client_token_predicate = nullptr);
    ~PipeServer() override;

    bool serve_one(FrameHandler handler, ErrorReporter on_error, StopPredicate should_stop) override;
    void cancel() override;

private:
    std::wstring name_;
    std::uint64_t connection_io_timeout_ms_;
    std::size_t pipe_buffer_size_;
    ClientTokenPredicate client_token_predicate_;
    void* stop_event_ = nullptr;  // HANDLE, 避免本头引入 Windows 头
};

class PipeClient final : public IPipeClient {
public:
    // verify_server_identity 默认开启: best-effort 辅助校验服务端进程令牌属于
    // SYSTEM/LocalService/Administrators; server_token_predicate / server_token_check
    // 仅供本地回环单测注入, 生产路径保持默认空值。
    explicit PipeClient(std::wstring name = std::wstring(kPipeName),
                        bool verify_server_identity = true,
                        ServerTokenPredicate server_token_predicate = nullptr,
                        ServerTokenCheck server_token_check = nullptr);
    bool request_snapshot(Snapshot& out, std::string& error) override;
    bool set_lan_table(const LanTablePayload& table, std::string& error) override;

private:
    bool roundtrip(MessageType type, const std::vector<std::uint8_t>& payload,
                   MessageType expected_response, std::vector<std::uint8_t>& response_payload,
                   std::string& error);

    std::wstring name_;
    bool verify_server_identity_ = true;
    ServerTokenPredicate server_token_predicate_;
    ServerTokenCheck server_token_check_;
};

}  // namespace gtm::collector
