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
constexpr wchar_t kOrchestratorSidVar[] = L"GTM_PIPE_AUTHORIZED_SID";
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
// 不向 AU 开放, 仅给系统主体与服务端自身运行身份(编排层专用账号另由环境变量显式指定)。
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

// 可选: 由管理员在服务进程环境中配置的编排层专用账号 SID(SDDL 形式, 如 S-1-5-21-...)。
std::wstring orchestrator_sid_string() {
    const DWORD size = ::GetEnvironmentVariableW(kOrchestratorSidVar, nullptr, 0);
    if (size == 0 || size > 256) {
        return {};
    }
    std::wstring sid(size - 1, L'\0');
    if (::GetEnvironmentVariableW(kOrchestratorSidVar, sid.data(), size) != size - 1) {
        return {};
    }
    PSID psid = nullptr;
    if (!::ConvertStringSidToSidW(sid.c_str(), &psid)) {
        return {};  // 非法配置 fail-closed
    }
    LPWSTR canonical = nullptr;
    std::wstring out;
    if (::ConvertSidToStringSidW(psid, &canonical)) {
        out = canonical;
        ::LocalFree(canonical);
    }
    ::LocalFree(psid);
    return out;
}

// 读写权限拆分: 受保护 DACL(D:P), 不向 AU 开放; 下发内网表另做调用者令牌校验。
// 客户端 ACE 仅授具体掩码 0x12008b(FILE_GENERIC_READ | FILE_WRITE_DATA), 不含 0x4
// (FILE_CREATE_PIPE_INSTANCE), 防止授权客户端创建同名管道实例抢占服务。
constexpr const char* kClientPipeRights = "0x12008b";
// 服务端主体保留创建后续管道实例所需权限(FILE_GENERIC_READ | FILE_GENERIC_WRITE = 0x12019f, 含 0x4);
// 编排层专用账号只拿客户端掩码, 不得创建同名管道实例。
constexpr const char* kServerPipeRights = "0x12019f";

std::string authorized_sddl() {
    std::string dacl = std::string("(A;;") + kServerPipeRights + ";;;SY)"
                       "(A;;" + kServerPipeRights + ";;;BA)"
                       "(A;;" + kServerPipeRights + ";;;LS)";
    const std::wstring self = current_user_sid_string();
    if (!self.empty()) {
        dacl += std::string("(A;;") + kServerPipeRights + ";;;" + wide_to_utf8(self) + ")";
    }
    const std::wstring orchestrator = orchestrator_sid_string();
    if (!orchestrator.empty()) {
        dacl += std::string("(A;;") + kClientPipeRights + ";;;" + wide_to_utf8(orchestrator) + ")";
    }
    // 不在 SDDL 里指定 Owner(非 SeRestorePrivilege 进程指定 O:SY 会报 1307); 由系统设为调用者(BA/SY/LS)。
    return "D:P" + dacl;
}

SECURITY_ATTRIBUTES make_security_attributes() {
    SECURITY_ATTRIBUTES sa{};
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = FALSE;
    PSECURITY_DESCRIPTOR raw = nullptr;
    const std::string sddl_utf8 = authorized_sddl();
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

// 仅用于单测注入的 best-effort 诊断: 通过 GetNamedPipeServerProcessId 读取服务端进程令牌。
// MSDN 要求该 API 的句柄必须由 CreateNamedPipe 创建(服务端句柄), 客户端句柄上的调用属
// 未文档化行为, 真机 LocalService 服务端下会误判, 因此生产路径绝不调用它, 其结果也永不
// 作为拒绝理由; 真正的防抢占边界是受保护 DACL + PIPE_REJECT_REMOTE_CLIENTS
// + FILE_FLAG_FIRST_PIPE_INSTANCE, 写操作边界是服务端 verify_impersonated_token。
// 主令牌需复制为 SecurityIdentification 级别的 impersonation token 才能交给 CheckTokenMembership。
bool verify_server_process_token(HANDLE pipe, const ServerTokenPredicate& predicate,
                                 const ServerTokenCheck& token_check) {
    DWORD server_pid = 0;
    if (::GetNamedPipeServerProcessId(pipe, &server_pid) == FALSE || server_pid == 0) {
        return false;
    }
    HANDLE process = ::OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, server_pid);
    if (process == nullptr) {
        return false;
    }
    bool authorized = false;
    HANDLE token = nullptr;
    // DuplicateTokenEx 需要 TOKEN_DUPLICATE, 同时保留 TOKEN_QUERY 供后续检查。
    if (::OpenProcessToken(process, TOKEN_QUERY | TOKEN_DUPLICATE, &token)) {
        if (predicate) {
            authorized = predicate(static_cast<std::uint32_t>(server_pid));
        } else {
            HANDLE impersonation = nullptr;
            if (::DuplicateTokenEx(token, TOKEN_QUERY, nullptr, SecurityIdentification,
                                   TokenImpersonation, &impersonation)) {
                authorized = token_check ? token_check(impersonation)
                                         : token_is_privileged(impersonation, false);
                ::CloseHandle(impersonation);
            }
        }
        ::CloseHandle(token);
    }
    ::CloseHandle(process);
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

std::vector<std::uint8_t> error_frame(const ErrorCode code, const std::string& message) {
    return encode_frame(MessageType::Error, 0, encode_error(code, message));
}

}  // namespace

PipeServer::PipeServer(std::wstring name, const std::uint64_t connection_io_timeout_ms,
                       const std::size_t pipe_buffer_size,
                       ClientTokenPredicate client_token_predicate)
    : name_(std::move(name)), connection_io_timeout_ms_(connection_io_timeout_ms),
      pipe_buffer_size_(pipe_buffer_size),
      client_token_predicate_(std::move(client_token_predicate)) {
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

    SECURITY_ATTRIBUTES sa = make_security_attributes();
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
    std::array<std::uint8_t, kPipeHeaderSize> header{};
    bool fatal = false;
    std::vector<std::uint8_t> response;
    if (!read_exact(pipe, header.data(), header.size(), should_abort)) {
        fatal = true;
    } else {
        std::uint32_t payload_length = 0;
        for (int i = 0; i < 4; ++i) {
            payload_length |= static_cast<std::uint32_t>(header[12 + i]) << (8 * i);
        }
        const std::uint16_t version = static_cast<std::uint16_t>(header[4] | (header[5] << 8));
        if (!std::equal(kPipeMagic.begin(), kPipeMagic.end(), header.begin())) {
            response = error_frame(ErrorCode::InvalidFrame, "frame magic mismatch");
        } else if (version != kPipeProtocolVersion) {
            response = error_frame(ErrorCode::UnsupportedVersion, "unsupported pipe protocol version");
        } else if (payload_length > kMaxPipePayloadBytes) {
            response = error_frame(ErrorCode::InvalidFrame, "frame payload exceeds limit");
        } else {
            std::vector<std::uint8_t> payload(payload_length);
            if (payload_length > 0 && !read_exact(pipe, payload.data(), payload.size(), should_abort)) {
                fatal = true;
            } else {
                std::vector<std::uint8_t> full(header.begin(), header.end());
                full.insert(full.end(), payload.begin(), payload.end());
                const auto decoded = decode_frame(full);
                if (!decoded.ok) {
                    response = error_frame(decoded.error, decoded.message);
                } else if (decoded.frame.type == MessageType::SetLanTable &&
                           !(client_token_predicate_
                                 ? client_token_predicate_()
                                 : verify_impersonated_token(pipe, true))) {
                    // 下发内网表属于写操作: 校验调用者令牌属于授权主体。
                    response = error_frame(ErrorCode::InternalError, "client token not authorized for lan table update");
                } else {
                    response = handler ? handler(decoded.frame)
                                       : error_frame(ErrorCode::InternalError, "no handler");
                }
            }
        }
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

PipeClient::PipeClient(std::wstring name, const bool verify_server_identity,
                       ServerTokenPredicate server_token_predicate,
                       ServerTokenCheck server_token_check)
    : name_(std::move(name)), verify_server_identity_(verify_server_identity),
      server_token_predicate_(std::move(server_token_predicate)),
      server_token_check_(std::move(server_token_check)) {}

bool PipeClient::roundtrip(const MessageType type, const std::vector<std::uint8_t>& payload,
                           const MessageType expected_response, std::vector<std::uint8_t>& response_payload,
                           std::string& error) {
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
    // 生产路径不对客户端句柄调用未文档化的 GetNamedPipeServerProcessId:
    // 主边界是受保护 DACL + PIPE_REJECT_REMOTE_CLIENTS + FILE_FLAG_FIRST_PIPE_INSTANCE。
    // 仅在单测显式注入钩子时执行 best-effort 诊断, 且诊断结果永不作为拒绝理由。
    if (verify_server_identity_ && (server_token_predicate_ || server_token_check_)) {
        (void)verify_server_process_token(pipe, server_token_predicate_, server_token_check_);
    }
    const auto request = encode_frame(type, 1, payload);
    DWORD written = 0;
    bool ok = ::WriteFile(pipe, request.data(), static_cast<DWORD>(request.size()), &written, nullptr) != FALSE &&
              written == request.size();
    std::vector<std::uint8_t> frame;
    if (ok) {
        std::array<std::uint8_t, kPipeHeaderSize> header{};
        ok = read_exact_sync(pipe, header.data(), header.size());
        frame.assign(header.begin(), header.end());
        if (ok) {
            const std::uint16_t version = static_cast<std::uint16_t>(header[4] | (header[5] << 8));
            std::uint32_t payload_length = 0;
            for (int i = 0; i < 4; ++i) {
                payload_length |= static_cast<std::uint32_t>(header[12 + i]) << (8 * i);
            }
            if (!std::equal(kPipeMagic.begin(), kPipeMagic.end(), header.begin())) {
                ok = false;
                error = "invalid response header: magic mismatch";
            } else if (version != kPipeProtocolVersion) {
                ok = false;
                error = "invalid response header: unsupported version";
            } else if (payload_length > kMaxPipePayloadBytes) {
                ok = false;
                error = "invalid response header: payload exceeds limit";
            } else {
                std::vector<std::uint8_t> body(payload_length);
                ok = body.empty() || read_exact_sync(pipe, body.data(), body.size());
                frame.insert(frame.end(), body.begin(), body.end());
                if (ok) {
                    // 整帧解码: decode_frame 要求 bytes.size() == kPipeHeaderSize + payload_length。
                    const auto decoded = decode_frame(frame);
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
            }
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
