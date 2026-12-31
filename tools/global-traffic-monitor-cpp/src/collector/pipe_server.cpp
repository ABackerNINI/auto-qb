#include "gtm/pipe_server.hpp"

#include <algorithm>
#include <array>
#include <cstring>
#include <string>
#include <vector>

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <sddl.h>

namespace gtm::collector {
namespace {

constexpr DWORD kWaitSliceMs = 200;
// FILE_GENERIC_READ(0x120089) | FILE_WRITE_DATA(0x2): 客户端所需最小掩码, 不含 0x4(FILE_CREATE_PIPE_INSTANCE)。
constexpr DWORD kClientPipeAccess = FILE_GENERIC_READ | FILE_WRITE_DATA;

std::string last_error_text(const char* what) {
    return std::string(what) + ", Win32=" + std::to_string(::GetLastError());
}

std::string wide_to_utf8(std::wstring_view text) {
    if (text.empty()) {
        return {};
    }
    const int needed = ::WideCharToMultiByte(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                                              nullptr, 0, nullptr, nullptr);
    std::string out(static_cast<std::size_t>(needed > 0 ? needed : 0), '\0');
    if (needed > 0) {
        ::WideCharToMultiByte(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                              out.data(), needed, nullptr, nullptr);
    }
    return out;
}

// 当前进程身份(服务运行时为 LocalService/LocalSystem, 单测时为本机用户):
// 仅授客户端掩码, 创建后续实例的权利只给专用服务 SID 与 SY/BA。
std::wstring current_user_sid_string() {
    HANDLE token = nullptr;
    if (!::OpenProcessToken(::GetCurrentProcess(), TOKEN_QUERY, &token)) {
        return {};
    }
    DWORD needed = 0;
    ::GetTokenInformation(token, TokenUser, nullptr, 0, &needed);
    std::vector<std::uint8_t> buffer(needed);
    auto* info = reinterpret_cast<TOKEN_USER*>(buffer.data());
    std::wstring sid_text;
    if (needed > 0 && ::GetTokenInformation(token, TokenUser, info, needed, &needed)) {
        LPWSTR text = nullptr;
        if (::ConvertSidToStringSidW(info->User.Sid, &text)) {
            sid_text = text;
            ::LocalFree(text);
        }
    }
    ::CloseHandle(token);
    return sid_text;
}

// 读写权限拆分: 受保护 DACL(D:P), 不向 AU 开放; 下发内网表另做调用者令牌校验。
// 客户端 ACE 仅授具体掩码 0x12008b(FILE_GENERIC_READ | FILE_WRITE_DATA), 不含 0x4
// (FILE_CREATE_PIPE_INSTANCE), 防止授权客户端创建同名管道实例抢占服务。
constexpr const char* kClientPipeRights = "0x12008b";
// 仅 SY/BA 与专用服务 SID 保留 0x12019f(含 0x4), 其余主体(含 LS 与 orchestrator)不得建实例。
constexpr const char* kServerPipeRights = "0x12019f";

SECURITY_ATTRIBUTES make_security_attributes(const std::wstring& service_sid_override) {
    SECURITY_ATTRIBUTES sa{};
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = FALSE;
    PSECURITY_DESCRIPTOR raw = nullptr;
    const std::string sddl_utf8 = pipe_server_authorized_sddl(service_sid_override);
    const std::wstring sddl(sddl_utf8.begin(), sddl_utf8.end());
    if (::ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl.c_str(), SDDL_REVISION_1, &raw, nullptr) == FALSE) {
        return sa;  // 空 DACL -> 调用方 fail-fast
    }
    sa.lpSecurityDescriptor = raw;
    return sa;
}

bool token_has_sid(HANDLE token, const std::wstring& sid_text) {
    PSID sid = nullptr;
    if (!::ConvertStringSidToSidW(sid_text.c_str(), &sid)) {
        return false;
    }
    BOOL member = FALSE;
    const BOOL ok = ::CheckTokenMembership(token, sid, &member);
    ::LocalFree(sid);
    return ok != FALSE && member != FALSE;
}

bool token_is_privileged(HANDLE token, bool allow_orchestrator) {
    for (const wchar_t* sid : {L"S-1-5-18", L"S-1-5-19", L"S-1-5-32-544"}) {
        if (token_has_sid(token, sid)) {
            return true;
        }
    }
    if (allow_orchestrator) {
        const std::wstring orchestrator = orchestrator_sid_string();
        if (!orchestrator.empty() && token_has_sid(token, orchestrator)) {
            return true;
        }
    }
    return false;
}

// 服务端: ImpersonateNamedPipeClient 得到的线程令牌已是 impersonation token,
// CheckTokenMembership 要求 impersonation token, 不得转成 TokenPrimary。
bool verify_impersonated_token(HANDLE pipe, bool allow_orchestrator) {
    if (::ImpersonateNamedPipeClient(pipe) == FALSE) {
        return false;
    }
    bool authorized = false;
    HANDLE impersonation = nullptr;
    if (::OpenThreadToken(::GetCurrentThread(), TOKEN_QUERY, FALSE, &impersonation)) {
        authorized = token_is_privileged(impersonation, allow_orchestrator);
        ::CloseHandle(impersonation);
    }
    ::RevertToSelf();
    return authorized;
}

// 每次等待 kWaitSliceMs, 以便服务停止/连接超时信号能及时打断阻塞 I/O。
bool wait_overlapped(HANDLE handle, OVERLAPPED& overlapped, const StopPredicate& should_stop,
                     DWORD& transferred) {
    transferred = 0;
    for (;;) {
        const DWORD result = ::WaitForSingleObject(overlapped.hEvent, kWaitSliceMs);
        if (result == WAIT_OBJECT_0) {
            return ::GetOverlappedResult(handle, &overlapped, &transferred, FALSE) != FALSE;
        }
        if (result != WAIT_TIMEOUT) {
            return false;
        }
        if (should_stop && should_stop()) {
            ::CancelIoEx(handle, &overlapped);
            return false;
        }
    }
}

bool read_exact(HANDLE handle, std::uint8_t* buffer, std::size_t length, const StopPredicate& should_stop) {
    std::size_t done = 0;
    while (done < length) {
        OVERLAPPED ov{};
        ov.hEvent = ::CreateEventW(nullptr, TRUE, FALSE, nullptr);
        if (ov.hEvent == nullptr) {
            return false;
        }
        const DWORD chunk = static_cast<DWORD>(std::min<std::size_t>(length - done, 65536));
        DWORD bytes_read = 0;
        const BOOL ok = ::ReadFile(handle, buffer + done, chunk, &bytes_read, &ov);
        bool completed = false;
        DWORD transferred = 0;
        if (ok) {
            completed = true;
            transferred = bytes_read;
        } else if (::GetLastError() == ERROR_IO_PENDING) {
            completed = wait_overlapped(handle, ov, should_stop, transferred);
        }
        ::CloseHandle(ov.hEvent);
        if (!completed || transferred == 0) {
            return false;
        }
        done += transferred;
    }
    return true;
}

bool write_all(HANDLE handle, const std::uint8_t* buffer, std::size_t length,
               const StopPredicate& should_stop) {
    std::size_t done = 0;
    while (done < length) {
        OVERLAPPED ov{};
        ov.hEvent = ::CreateEventW(nullptr, TRUE, FALSE, nullptr);
        if (ov.hEvent == nullptr) {
            return false;
        }
        const DWORD chunk = static_cast<DWORD>(std::min<std::size_t>(length - done, 65536));
        DWORD bytes_written = 0;
        const BOOL ok = ::WriteFile(handle, buffer + done, chunk, &bytes_written, &ov);
        bool completed = false;
        DWORD transferred = 0;
        if (ok) {
            completed = true;
            transferred = bytes_written;
        } else if (::GetLastError() == ERROR_IO_PENDING) {
            completed = wait_overlapped(handle, ov, should_stop, transferred);
        }
        ::CloseHandle(ov.hEvent);
        if (!completed || transferred == 0) {
            return false;
        }
        done += transferred;
    }
    return true;
}

bool read_exact_sync(HANDLE handle, std::uint8_t* buffer, std::size_t length) {
    std::size_t done = 0;
    while (done < length) {
        DWORD got = 0;
        if (::ReadFile(handle, buffer + done, static_cast<DWORD>(length - done), &got, nullptr) == FALSE ||
            got == 0) {
            return false;
        }
        done += got;
    }
    return true;
}

std::vector<std::uint8_t> error_frame(const ErrorCode code, const std::string& message,
                                      const std::uint32_t request_id = 1) {
    return encode_frame(MessageType::Error, request_id, encode_error(code, message));
}

std::uint32_t frame_payload_length(const std::array<std::uint8_t, kPipeHeaderSize>& header) {
    std::uint32_t length = 0;
    for (int i = 0; i < 4; ++i) {
        length |= static_cast<std::uint32_t>(header[12 + i]) << (8 * i);
    }
    return length;
}

std::uint16_t frame_version(const std::array<std::uint8_t, kPipeHeaderSize>& header) {
    return static_cast<std::uint16_t>(header[4] | (header[5] << 8));
}

enum class FrameReadStatus { Ok, ProtocolError, Fatal };

// 服务端读一整帧: 协议错误填 response(I/O 中止不填), 致命 I/O 错误单独区分。
FrameReadStatus read_pipe_frame(HANDLE pipe, const StopPredicate& should_abort,
                                std::vector<std::uint8_t>& full,
                                std::vector<std::uint8_t>& response) {
    std::array<std::uint8_t, kPipeHeaderSize> header{};
    if (!read_exact(pipe, header.data(), header.size(), should_abort)) {
        return FrameReadStatus::Fatal;
    }
    const std::uint32_t payload_length = frame_payload_length(header);
    if (!std::equal(kPipeMagic.begin(), kPipeMagic.end(), header.begin())) {
        response = error_frame(ErrorCode::InvalidFrame, "frame magic mismatch");
        return FrameReadStatus::ProtocolError;
    }
    if (frame_version(header) != kPipeProtocolVersion) {
        response = error_frame(ErrorCode::UnsupportedVersion, "unsupported pipe protocol version");
        return FrameReadStatus::ProtocolError;
    }
    if (payload_length > kMaxPipePayloadBytes) {
        response = error_frame(ErrorCode::InvalidFrame, "frame payload exceeds limit");
        return FrameReadStatus::ProtocolError;
    }
    std::vector<std::uint8_t> payload(payload_length);
    if (payload_length > 0 && !read_exact(pipe, payload.data(), payload.size(), should_abort)) {
        return FrameReadStatus::Fatal;
    }
    full.assign(header.begin(), header.end());
    full.insert(full.end(), payload.begin(), payload.end());
    return FrameReadStatus::Ok;
}

// 客户端同步读一整帧: 协议错误填 error。
bool read_pipe_frame_sync(HANDLE pipe, std::vector<std::uint8_t>& full, std::string& error) {
    std::array<std::uint8_t, kPipeHeaderSize> header{};
    if (!read_exact_sync(pipe, header.data(), header.size())) {
        return false;
    }
    const std::uint32_t payload_length = frame_payload_length(header);
    if (!std::equal(kPipeMagic.begin(), kPipeMagic.end(), header.begin())) {
        error = "invalid response header: magic mismatch";
        return false;
    }
    if (frame_version(header) != kPipeProtocolVersion) {
        error = "invalid response header: unsupported version";
        return false;
    }
    if (payload_length > kMaxPipePayloadBytes) {
        error = "invalid response header: payload exceeds limit";
        return false;
    }
    std::vector<std::uint8_t> body(payload_length);
    if (payload_length > 0 && !read_exact_sync(pipe, body.data(), body.size())) {
        return false;
    }
    full.assign(header.begin(), header.end());
    full.insert(full.end(), body.begin(), body.end());
    return true;
}

bool write_frame_sync(HANDLE pipe, const std::vector<std::uint8_t>& frame) {
    DWORD written = 0;
    return ::WriteFile(pipe, frame.data(), static_cast<DWORD>(frame.size()), &written, nullptr) != FALSE &&
           written == frame.size();
}

}  // namespace

std::string pipe_server_authorized_sddl(const std::wstring_view service_sid_override) {
    std::string dacl = std::string("(A;;") + kServerPipeRights + ";;;SY)" +
                       "(A;;" + kServerPipeRights + ";;;BA)";
    const std::wstring service_sid = service_sid_override.empty()
                                         ? collector_service_sid_string()
                                         : std::wstring(service_sid_override);
    if (!service_sid.empty()) {
        dacl += std::string("(A;;") + kServerPipeRights + ";;;" + wide_to_utf8(service_sid) + ")";
    }
    const std::wstring self = current_user_sid_string();
    if (!self.empty() && self != service_sid) {
        dacl += std::string("(A;;") + kClientPipeRights + ";;;" + wide_to_utf8(self) + ")";
    }
    // LocalService 默认账户不再持有建实例权利, 仅可作为客户端连接。
    dacl += std::string("(A;;") + kClientPipeRights + ";;;LS)";
    const std::wstring orchestrator = orchestrator_sid_string();
    if (!orchestrator.empty() && orchestrator != service_sid && orchestrator != self) {
        dacl += std::string("(A;;") + kClientPipeRights + ";;;" + wide_to_utf8(orchestrator) + ")";
    }
    // 不在 SDDL 里指定 Owner(非 SeRestorePrivilege 进程指定 O:SY 会报 1307); 由系统设为调用者(BA/SY/LS)。
    return "D:P" + dacl;
}

PipeServer::PipeServer(std::wstring name, const std::uint64_t connection_io_timeout_ms,
                       const std::size_t pipe_buffer_size,
                       ClientTokenPredicate client_token_predicate,
                       PipeAuthKeyProvider key_provider, std::wstring service_sid_override)
    : name_(std::move(name)), connection_io_timeout_ms_(connection_io_timeout_ms),
      pipe_buffer_size_(pipe_buffer_size),
      client_token_predicate_(std::move(client_token_predicate)),
      key_provider_(std::move(key_provider)),
      service_sid_override_(std::move(service_sid_override)) {
    stop_event_ = ::CreateEventW(nullptr, TRUE, FALSE, nullptr);
}

PipeServer::~PipeServer() {
    cancel();
    if (stop_event_ != nullptr) {
        ::CloseHandle(static_cast<HANDLE>(stop_event_));
        stop_event_ = nullptr;
    }
}

void PipeServer::cancel() {
    if (stop_event_ != nullptr) {
        ::SetEvent(static_cast<HANDLE>(stop_event_));
    }
}

bool PipeServer::serve_one(FrameHandler handler, ErrorReporter on_error, StopPredicate should_stop) {
    HANDLE stop_event = static_cast<HANDLE>(stop_event_);
    if (stop_event == nullptr) {
        return false;
    }
    ::ResetEvent(stop_event);
    // 仅 stop_event/should_stop 终止监听; 连接 I/O 超时只约束已建立的连接。
    const auto should_stop_service = [&]() {
        return ::WaitForSingleObject(stop_event, 0) == WAIT_OBJECT_0 ||
               (should_stop && should_stop());
    };

    SECURITY_ATTRIBUTES sa = make_security_attributes(service_sid_override_);
    if (sa.lpSecurityDescriptor == nullptr) {
        if (on_error) {
            on_error("ConvertStringSecurityDescriptorToSecurityDescriptorW failed");
        }
        return false;
    }
    const DWORD buffer_size = static_cast<DWORD>(pipe_buffer_size_);
    HANDLE pipe = ::CreateNamedPipeW(
        name_.c_str(),
        PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED | FILE_FLAG_FIRST_PIPE_INSTANCE,
        PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS, 8,
        buffer_size, buffer_size, 0, &sa);
    ::LocalFree(sa.lpSecurityDescriptor);
    if (pipe == INVALID_HANDLE_VALUE) {
        if (on_error) {
            on_error(last_error_text("CreateNamedPipeW failed"));
        }
        return false;
    }

    OVERLAPPED connect_ov{};
    connect_ov.hEvent = ::CreateEventW(nullptr, TRUE, FALSE, nullptr);
    bool connected = false;
    DWORD connect_error = 0;
    if (connect_ov.hEvent == nullptr) {
        if (on_error) {
            on_error(last_error_text("CreateEventW failed"));
        }
        ::CloseHandle(pipe);
        return false;
    }
    if (::ConnectNamedPipe(pipe, &connect_ov)) {
        connected = true;
    } else {
        const DWORD err = ::GetLastError();
        if (err == ERROR_PIPE_CONNECTED) {
            connected = true;
        } else if (err == ERROR_IO_PENDING) {
            for (;;) {
                const DWORD wait = ::WaitForSingleObject(connect_ov.hEvent, kWaitSliceMs);
                if (wait == WAIT_OBJECT_0) {
                    DWORD transferred = 0;
                    connected = ::GetOverlappedResult(pipe, &connect_ov, &transferred, FALSE) != FALSE;
                    if (!connected) {
                        connect_error = ::GetLastError();
                    }
                    break;
                }
                if (wait != WAIT_TIMEOUT) {
                    connect_error = wait;
                    break;
                }
                if (should_stop_service()) {
                    connected = false;
                    ::CancelIoEx(pipe, &connect_ov);
                    break;
                }
            }
        } else {
            connect_error = err;
        }
    }
    ::CloseHandle(connect_ov.hEvent);
    if (!connected) {
        ::DisconnectNamedPipe(pipe);
        ::CloseHandle(pipe);
        if (should_stop_service()) {
            return false;
        }
        if (on_error) {
            on_error("pipe connection aborted, Win32=" + std::to_string(connect_error));
        }
        return true;
    }

    const std::uint64_t deadline = ::GetTickCount64() + connection_io_timeout_ms_;
    const auto should_abort = [&]() {
        return should_stop_service() || ::GetTickCount64() >= deadline;
    };
    bool fatal = false;
    bool authenticated = false;
    std::vector<std::uint8_t> response;
    for (;;) {
        std::vector<std::uint8_t> full;
        std::vector<std::uint8_t> frame_error;
        const FrameReadStatus status = read_pipe_frame(pipe, should_abort, full, frame_error);
        if (status == FrameReadStatus::Fatal) {
            fatal = true;
            break;
        }
        if (status == FrameReadStatus::ProtocolError) {
            response = std::move(frame_error);
            break;
        }
        const auto decoded = decode_frame(full);
        if (!decoded.ok) {
            response = error_frame(decoded.error, decoded.message);
            break;
        }
        if (!authenticated) {
            if (decoded.frame.type != MessageType::AuthHello) {
                response = error_frame(ErrorCode::AuthenticationFailed, "pipe handshake required");
                break;
            }
            std::array<std::uint8_t, kPipeAuthNonceBytes> client_nonce{};
            if (!decode_auth_hello(decoded.frame.payload, client_nonce)) {
                response = error_frame(ErrorCode::AuthenticationFailed, "invalid pipe auth hello frame");
                break;
            }
            const auto key = key_provider_ ? key_provider_() : load_pipe_auth_key();
            if (key.size() != kPipeAuthKeyBytes) {
                response = error_frame(ErrorCode::AuthenticationFailed, "pipe auth key unavailable");
                break;
            }
            std::array<std::uint8_t, kPipeAuthNonceBytes> server_nonce{};
            if (!make_pipe_auth_nonce(server_nonce)) {
                response = error_frame(ErrorCode::InternalError, "pipe auth nonce generation failed");
                break;
            }
            const auto server_mac = pipe_auth_mac(key, kPipeAuthServerDomain, client_nonce, server_nonce);
            if (server_mac.size() != kPipeAuthMacBytes) {
                response = error_frame(ErrorCode::InternalError, "pipe auth server mac failed");
                break;
            }
            const auto challenge = encode_frame(
                MessageType::AuthChallenge, decoded.frame.request_id,
                encode_auth_challenge(server_nonce, server_mac));
            if (!write_all(pipe, challenge.data(), challenge.size(), should_abort)) {
                fatal = true;
                break;
            }
            std::vector<std::uint8_t> proof_frame;
            std::vector<std::uint8_t> proof_error;
            const FrameReadStatus proof_status =
                read_pipe_frame(pipe, should_abort, proof_frame, proof_error);
            if (proof_status == FrameReadStatus::Fatal) {
                fatal = true;
                break;
            }
            if (proof_status == FrameReadStatus::ProtocolError) {
                response = std::move(proof_error);
                break;
            }
            const auto proof_decoded = decode_frame(proof_frame);
            std::array<std::uint8_t, kPipeAuthMacBytes> client_mac{};
            if (!proof_decoded.ok || proof_decoded.frame.type != MessageType::AuthProof ||
                proof_decoded.frame.request_id != decoded.frame.request_id ||
                !decode_auth_proof(proof_decoded.frame.payload, client_mac)) {
                response = error_frame(ErrorCode::AuthenticationFailed, "invalid pipe auth proof frame");
                break;
            }
            const auto expected_mac =
                pipe_auth_mac(key, kPipeAuthClientDomain, client_nonce, server_nonce);
            if (expected_mac.size() != kPipeAuthMacBytes ||
                !pipe_auth_equal(expected_mac, client_mac)) {
                response = error_frame(ErrorCode::AuthenticationFailed, "pipe mutual authentication failed");
                break;
            }
            authenticated = true;
            continue;
        }
        if (decoded.frame.type == MessageType::SetLanTable &&
            !(client_token_predicate_
                  ? client_token_predicate_()
                  : verify_impersonated_token(pipe, true))) {
            // 下发内网表属于写操作: 校验调用者令牌属于授权主体。
            response = error_frame(ErrorCode::InternalError, "client token not authorized for lan table update");
        } else {
            response = handler ? handler(decoded.frame)
                               : error_frame(ErrorCode::InternalError, "no handler");
        }
        break;
    }
    if (!fatal && !response.empty()) {
        if (!write_all(pipe, response.data(), response.size(), should_abort)) {
            fatal = true;
        } else {
            ::FlushFileBuffers(pipe);
        }
    }
    ::DisconnectNamedPipe(pipe);
    ::CloseHandle(pipe);
    if (fatal && on_error) {
        on_error("pipe I/O aborted");
    }
    // 只有服务停止信号才结束监听循环; 客户端中途断开或单连接 I/O 中止仅告警,
    // 继续监听下一次连接, 避免单个客户端异常断开杀掉整个采集服务。
    return !should_stop_service();
}

PipeClient::PipeClient(std::wstring name, PipeAuthKeyProvider key_provider)
    : name_(std::move(name)), key_provider_(std::move(key_provider)) {}

bool PipeClient::roundtrip(const MessageType type, const std::vector<std::uint8_t>& payload,
                           const MessageType expected_response, std::vector<std::uint8_t>& response_payload,
                           std::string& error) {
    const auto key = key_provider_ ? key_provider_() : load_pipe_auth_key();
    if (key.size() != kPipeAuthKeyBytes) {
        error = "pipe auth key unavailable";
        return false;
    }
    std::array<std::uint8_t, kPipeAuthNonceBytes> client_nonce{};
    if (!make_pipe_auth_nonce(client_nonce)) {
        error = "pipe auth nonce generation failed";
        return false;
    }
    if (::WaitNamedPipeW(name_.c_str(), 2000) == FALSE) {
        error = last_error_text("WaitNamedPipeW failed");
        return false;
    }
    // 与服务端客户端 ACE 掩码 0x12008b 一致, 不请求 GENERIC_WRITE(含 0x4)。
    HANDLE pipe = ::CreateFileW(name_.c_str(), kClientPipeAccess, 0, nullptr,
                                OPEN_EXISTING, 0, nullptr);
    if (pipe == INVALID_HANDLE_VALUE) {
        error = last_error_text("CreateFileW failed");
        return false;
    }
    bool ok = write_frame_sync(
        pipe, encode_frame(MessageType::AuthHello, 1, encode_auth_hello(client_nonce)));
    std::vector<std::uint8_t> challenge_frame;
    std::array<std::uint8_t, kPipeAuthNonceBytes> server_nonce{};
    std::array<std::uint8_t, kPipeAuthMacBytes> server_mac{};
    if (ok && (!read_pipe_frame_sync(pipe, challenge_frame, error))) {
        ok = false;
    }
    if (ok) {
        const auto decoded = decode_frame(challenge_frame);
        if (decoded.ok && decoded.frame.type == MessageType::Error) {
            ErrorCode code = ErrorCode::Ok;
            std::string message;
            if (decode_error(decoded.frame.payload, code, message)) {
                error = message;
            }
            if (error.empty()) {
                error = error_code_name(code);
            }
            ok = false;
        } else if (!decoded.ok || decoded.frame.type != MessageType::AuthChallenge ||
                   decoded.frame.request_id != 1 ||
                   !decode_auth_challenge(decoded.frame.payload, server_nonce, server_mac)) {
            ok = false;
            error = "invalid pipe auth challenge frame";
        }
    }
    if (ok) {
        const auto expected_mac =
            pipe_auth_mac(key, kPipeAuthServerDomain, client_nonce, server_nonce);
        if (expected_mac.size() != kPipeAuthMacBytes || !pipe_auth_equal(expected_mac, server_mac)) {
            ok = false;
            error = "pipe server authentication failed";
        }
    }
    if (ok) {
        const auto client_mac = pipe_auth_mac(key, kPipeAuthClientDomain, client_nonce, server_nonce);
        if (client_mac.size() != kPipeAuthMacBytes) {
            ok = false;
            error = "pipe auth client mac failed";
        } else {
            ok = write_frame_sync(
                pipe, encode_frame(MessageType::AuthProof, 1, encode_auth_proof(client_mac)));
        }
    }
    if (ok) {
        ok = write_frame_sync(pipe, encode_frame(type, 1, payload));
    }
    std::vector<std::uint8_t> response_frame;
    if (ok && !read_pipe_frame_sync(pipe, response_frame, error)) {
        ok = false;
    }
    if (ok) {
        const auto decoded = decode_frame(response_frame);
        if (!decoded.ok) {
            ok = false;
            error = "invalid response frame: " + decoded.message;
        } else if (decoded.frame.request_id != 1) {
            ok = false;
            error = "invalid response request_id";
        } else if (decoded.frame.type == MessageType::Error) {
            ok = false;
            ErrorCode code = ErrorCode::Ok;
            std::string message;
            if (decode_error(decoded.frame.payload, code, message)) {
                error = message;
            }
            if (error.empty()) {
                error = error_code_name(code);
            }
        } else if (decoded.frame.type != expected_response) {
            ok = false;
            error = "unexpected response message type";
        } else {
            response_payload = decoded.frame.payload;
        }
    }
    if (!ok && error.empty()) {
        error = last_error_text("pipe read/write failed");
    }
    ::CloseHandle(pipe);
    return ok;
}

bool PipeClient::request_snapshot(Snapshot& out, std::string& error) {
    std::vector<std::uint8_t> payload;
    if (!roundtrip(MessageType::RequestSnapshot, encode_request_snapshot(),
                   MessageType::Snapshot, payload, error)) {
        return false;
    }
    if (!decode_snapshot(payload, out)) {
        error = "invalid snapshot response payload";
        return false;
    }
    return true;
}

bool PipeClient::set_lan_table(const LanTablePayload& table, std::string& error) {
    std::vector<std::uint8_t> payload;
    return roundtrip(MessageType::SetLanTable, encode_set_lan_table(table),
                     MessageType::Ack, payload, error);
}

}  // namespace gtm::collector
