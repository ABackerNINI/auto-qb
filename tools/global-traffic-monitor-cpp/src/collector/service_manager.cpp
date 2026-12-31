#include "gtm/service_manager.hpp"

#include "gtm/pipe_auth.hpp"

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <string>
#include <vector>

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <aclapi.h>
#include <evntrace.h>
#include <sddl.h>

namespace gtm::collector {
namespace {

std::wstring error_text(std::string_view what, DWORD code) {
    return std::wstring(what.begin(), what.end()) + L", Win32=" + std::to_wstring(code);
}

bool sid_is_privileged(PSID sid) {
    for (const wchar_t* text : {L"S-1-5-18", L"S-1-5-32-544", L"S-1-5-19"}) {
        PSID allowed = nullptr;
        if (::ConvertStringSidToSidW(text, &allowed)) {
            const bool match = ::EqualSid(sid, allowed) != FALSE;
            ::LocalFree(allowed);
            if (match) {
                return true;
            }
        }
    }
    return false;
}

// 仅允许 SYSTEM / Administrators / LocalService 对该目录或文件写入。
constexpr ACCESS_MASK kPrivilegedWriteMask = FILE_ALL_ACCESS | GENERIC_ALL | GENERIC_WRITE;

DWORD set_named_security_real(const std::wstring& path, std::uint32_t security_info,
                              PSECURITY_DESCRIPTOR sd) {
    PSID owner = nullptr;
    PACL dacl = nullptr;
    BOOL defaulted = FALSE;
    if ((security_info & OWNER_SECURITY_INFORMATION) != 0) {
        ::GetSecurityDescriptorOwner(sd, &owner, &defaulted);
    }
    if ((security_info & (DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION)) != 0) {
        BOOL present = FALSE;
        ::GetSecurityDescriptorDacl(sd, &present, &dacl, &defaulted);
        if (present == FALSE) dacl = nullptr;
    }
    return ::SetNamedSecurityInfoW(const_cast<LPWSTR>(path.c_str()), SE_FILE_OBJECT,
                                   static_cast<SECURITY_INFORMATION>(security_info),
                                   owner, nullptr, dacl, nullptr);
}

DWORD create_directory_real(const std::wstring& path, PSECURITY_DESCRIPTOR sd) {
    SECURITY_ATTRIBUTES sa{};
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = FALSE;
    sa.lpSecurityDescriptor = sd;
    return ::CreateDirectoryW(path.c_str(), &sa) != FALSE ? ERROR_SUCCESS : ::GetLastError();
}

DWORD get_named_security_real(const std::wstring& path, std::uint32_t security_info,
                              PSECURITY_DESCRIPTOR* out) {
    PSID owner = nullptr;
    PACL dacl = nullptr;
    return ::GetNamedSecurityInfoW(
        path.c_str(), SE_FILE_OBJECT, static_cast<SECURITY_INFORMATION>(security_info),
        (security_info & OWNER_SECURITY_INFORMATION) != 0 ? &owner : nullptr, nullptr,
        (security_info & DACL_SECURITY_INFORMATION) != 0 ? &dacl : nullptr, nullptr, out);
}

InstallSecurityOps resolve_ops(const InstallSecurityOps& ops) {
    InstallSecurityOps resolved = ops;
    if (!resolved.set_named_security) resolved.set_named_security = set_named_security_real;
    if (!resolved.create_directory) resolved.create_directory = create_directory_real;
    if (!resolved.get_named_security) resolved.get_named_security = get_named_security_real;
    return resolved;
}

bool has_reparse_point(const std::wstring& path) {
    const DWORD attr = ::GetFileAttributesW(path.c_str());
    return attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_REPARSE_POINT) != 0;
}

PSECURITY_DESCRIPTOR descriptor_from_sddl(const wchar_t* sddl) {
    PSECURITY_DESCRIPTOR raw = nullptr;
    if (::ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, SDDL_REVISION_1, &raw, nullptr) == FALSE) {
        return nullptr;
    }
    return raw;
}

// 预拷贝只挡重解析点/目录: 旧版遗留 Owner=用户 SID 的 exe 允许覆盖,
// 由拷贝后的 apply_secure_file_dacl 收敛 Owner=BA + 受保护 DACL 并复验。
bool ensure_secure_destination(const std::wstring& destination, std::wstring& error) {
    if (has_reparse_point(destination)) {
        error = L"installed exe is a reparse point: " + destination;
        return false;
    }
    const DWORD attr = ::GetFileAttributesW(destination.c_str());
    if (attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY) != 0) {
        error = L"installed exe path is a directory: " + destination;
        return false;
    }
    return true;
}

}  // namespace

bool is_secure_file_object(const std::wstring& path, const InstallSecurityOps& ops) {
    const auto resolved = resolve_ops(ops);
    PSECURITY_DESCRIPTOR sd = nullptr;
    PACL dacl = nullptr;
    PSID owner = nullptr;
    if (resolved.get_named_security(path, OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
                                    &sd) != ERROR_SUCCESS) {
        return false;
    }
    // 注入的 get_named_security 可能只返回 sd, 不填充输出参数; 从 sd 中补齐。
    BOOL defaulted = FALSE;
    if (owner == nullptr) {
        ::GetSecurityDescriptorOwner(sd, &owner, &defaulted);
    }
    if (dacl == nullptr) {
        BOOL present = FALSE;
        ::GetSecurityDescriptorDacl(sd, &present, &dacl, &defaulted);
        if (present == FALSE) dacl = nullptr;
    }
    bool ok = owner != nullptr && sid_is_privileged(owner) && dacl != nullptr;
    if (ok) {
        for (WORD i = 0; i < dacl->AceCount; ++i) {
            ACCESS_ALLOWED_ACE* ace = nullptr;
            if (!::GetAce(dacl, i, reinterpret_cast<void**>(&ace))) {
                ok = false;
                break;
            }
            if (ace->Header.AceType != ACCESS_ALLOWED_ACE_TYPE) {
                continue;
            }
            if ((ace->Mask & kPrivilegedWriteMask) != 0 &&
                !sid_is_privileged(reinterpret_cast<PSID>(&ace->SidStart))) {
                ok = false;
                break;
            }
        }
    }
    ::LocalFree(sd);
    return ok;
}

// 将对象 Owner 显式设为 BA(提权管理员令牌中 BA 带 SE_GROUP_OWNER, 无需 SeRestorePrivilege)。
bool ensure_ba_owner(const std::wstring& path, std::wstring& error,
                     const InstallSecurityOps& ops) {
    const auto resolved = resolve_ops(ops);
    PSECURITY_DESCRIPTOR sd = descriptor_from_sddl(kInstallSecuritySddl);
    if (sd == nullptr) {
        error = L"ConvertStringSecurityDescriptorToSecurityDescriptorW failed";
        return false;
    }
    const DWORD status = resolved.set_named_security(path, OWNER_SECURITY_INFORMATION, sd);
    ::LocalFree(sd);
    if (status != ERROR_SUCCESS) {
        error = error_text("SetNamedSecurityInfoW(OWNER) failed", status);
        return false;
    }
    return true;
}

bool ensure_secure_directory(const std::wstring& dir, std::wstring& error,
                             const InstallSecurityOps& ops) {
    const auto resolved = resolve_ops(ops);
    if (has_reparse_point(dir)) {
        error = L"install directory is a reparse point: " + dir;
        return false;
    }
    const DWORD attr = ::GetFileAttributesW(dir.c_str());
    if (attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY) == 0) {
        error = L"install path is not a directory: " + dir;
        return false;
    }
    if (attr == INVALID_FILE_ATTRIBUTES) {
        PSECURITY_DESCRIPTOR sd = descriptor_from_sddl(kInstallSecuritySddl);
        if (sd == nullptr) {
            error = L"ConvertStringSecurityDescriptorToSecurityDescriptorW failed";
            return false;
        }
        DWORD err = resolved.create_directory(dir, sd);
        ::LocalFree(sd);
        if (err == ERROR_INVALID_SECURITY_DESCR || err == ERROR_ACCESS_DENIED) {
            // 无 SeRestorePrivilege 时 CreateDirectoryW 可能拒绝描述符里的显式 Owner:
            // 先用仅含受保护 DACL 的描述符建目录, 再显式把 Owner 收敛到 BA。
            PSECURITY_DESCRIPTOR fallback_sd = descriptor_from_sddl(kInstallDaclOnlySddl);
            if (fallback_sd == nullptr) {
                error = L"ConvertStringSecurityDescriptorToSecurityDescriptorW failed";
                return false;
            }
            err = resolved.create_directory(dir, fallback_sd);
            ::LocalFree(fallback_sd);
            if (err == ERROR_SUCCESS && !ensure_ba_owner(dir, error, resolved)) {
                return false;
            }
        }
        if (err != ERROR_SUCCESS && err != ERROR_ALREADY_EXISTS) {
            error = error_text("CreateDirectoryW failed", err);
            return false;
        }
    }
    if (has_reparse_point(dir)) {
        error = L"install directory is a reparse point: " + dir;
        return false;
    }
    if (!is_secure_file_object(dir, resolved)) {
        // 兼容旧版本创建的目录(默认 Owner 为用户 SID): 收敛 Owner 到 BA 后重新校验 DACL。
        std::wstring owner_error;
        if (ensure_ba_owner(dir, owner_error, resolved) && is_secure_file_object(dir, resolved)) {
            return true;
        }
        error = L"install directory ACL or reparse point check failed: " + dir;
        return false;
    }
    return true;
}

bool apply_secure_file_dacl(const std::wstring& path, std::wstring& error,
                            const InstallSecurityOps& ops) {
    const auto resolved = resolve_ops(ops);
    PSECURITY_DESCRIPTOR sd = descriptor_from_sddl(kInstallSecuritySddl);
    if (sd == nullptr) {
        error = L"ConvertStringSecurityDescriptorToSecurityDescriptorW failed";
        return false;
    }
    BOOL dacl_present = FALSE;
    PACL dacl = nullptr;
    BOOL dacl_protected = FALSE;
    PSID owner = nullptr;
    BOOL owner_defaulted = FALSE;
    const BOOL has_dacl = ::GetSecurityDescriptorDacl(sd, &dacl_present, &dacl, &dacl_protected);
    const BOOL has_owner = ::GetSecurityDescriptorOwner(sd, &owner, &owner_defaulted);
    constexpr std::uint32_t kCombinedInfo = OWNER_SECURITY_INFORMATION |
                                            DACL_SECURITY_INFORMATION |
                                            PROTECTED_DACL_SECURITY_INFORMATION;
    constexpr std::uint32_t kDaclInfo = DACL_SECURITY_INFORMATION |
                                        PROTECTED_DACL_SECURITY_INFORMATION;
    DWORD status = ERROR_INVALID_SECURITY_DESCR;
    if (has_dacl != FALSE && dacl_present != FALSE && has_owner != FALSE && owner != nullptr) {
        status = resolved.set_named_security(path, kCombinedInfo, sd);
        if (status == ERROR_INVALID_SECURITY_DESCR || status == ERROR_ACCESS_DENIED) {
            // 部分系统不允许一次同时改 Owner + DACL, 分步收敛。
            status = resolved.set_named_security(path, kDaclInfo, sd);
            if (status == ERROR_SUCCESS) {
                status = resolved.set_named_security(path, OWNER_SECURITY_INFORMATION, sd);
            }
        }
    }
    ::LocalFree(sd);
    if (status != ERROR_SUCCESS) {
        error = error_text("SetNamedSecurityInfoW failed", status);
        return false;
    }
    return true;
}

namespace {

struct ServiceWaitResult {
    bool reached = false;
    bool stopped = false;    // 等待非 STOPPED 目标时观察到 SERVICE_STOPPED
    DWORD last_error = ERROR_SUCCESS;  // QueryServiceStatus 失败时的 Win32 错误码
    DWORD stop_exit_code = 0;          // SERVICE_STATUS.dwWin32ExitCode
    DWORD service_specific_exit_code = 0;
};

// 等待服务进入目标状态, 超时返回 reached=false。
// 区分「QueryServiceStatus 失败(带真实错误码)」与「纯超时(last_error=0)」:
// 每次查询前清零 last error, 避免成功查询不清零导致调用方读到陈旧 Win32 错误码。
// 等待启动期间若服务直接进入 SERVICE_STOPPED, 立即返回并带出 dwWin32ExitCode,
// 避免 body 启动失败时空等满超时并误报 last Win32=0。
ServiceWaitResult wait_for_state_result(
    SC_HANDLE service, DWORD target, DWORD timeout_ms,
    const std::function<BOOL(SC_HANDLE, LPSERVICE_STATUS)>& query = {}) {
    ServiceWaitResult result;
    const auto query_status = query ? query
                                    : std::function<BOOL(SC_HANDLE, LPSERVICE_STATUS)>(
                                          ::QueryServiceStatus);
    const std::uint64_t deadline = ::GetTickCount64() + timeout_ms;
    for (;;) {
        ::SetLastError(ERROR_SUCCESS);
        SERVICE_STATUS status{};
        if (!query_status(service, &status)) {
            result.last_error = ::GetLastError();
            return result;
        }
        if (status.dwCurrentState == target) {
            result.reached = true;
            result.stop_exit_code = status.dwWin32ExitCode;
            result.service_specific_exit_code = status.dwServiceSpecificExitCode;
            return result;
        }
        if (status.dwCurrentState == SERVICE_STOPPED) {
            result.stopped = true;
            result.stop_exit_code = status.dwWin32ExitCode;
            result.service_specific_exit_code = status.dwServiceSpecificExitCode;
            return result;
        }
        if (::GetTickCount64() >= deadline) {
            return result;  // 纯超时: last_error 保持 0
        }
        ::Sleep(100);
    }
}

bool wait_for_state(SC_HANDLE service, DWORD target, DWORD timeout_ms) {
    return wait_for_state_result(service, target, timeout_ms).reached;
}

constexpr DWORD kServiceControls = SERVICE_ACCEPT_STOP | SERVICE_ACCEPT_SHUTDOWN;

SERVICE_STATUS make_service_status(DWORD state, DWORD controls_accepted, DWORD exit_code = 0) {
    SERVICE_STATUS status{};
    status.dwServiceType = SERVICE_WIN32_OWN_PROCESS;
    status.dwCurrentState = state;
    status.dwControlsAccepted = controls_accepted;
    status.dwWin32ExitCode = exit_code;
    status.dwCheckPoint = 0;
    status.dwWaitHint = 0;
    return status;
}

ServiceStartOps resolve_start_ops(const ServiceStartOps& ops) {
    ServiceStartOps resolved = ops;
    if (!resolved.open_sc_manager) {
        resolved.open_sc_manager = [](DWORD access) {
            return ::OpenSCManagerW(nullptr, nullptr, access);
        };
    }
    if (!resolved.open_service) {
        resolved.open_service = [](SC_HANDLE manager, const wchar_t* name, DWORD access) {
            return ::OpenServiceW(manager, name, access);
        };
    }
    if (!resolved.query_service_status) {
        resolved.query_service_status = ::QueryServiceStatus;
    }
    if (!resolved.start_service) {
        resolved.start_service = [](SC_HANDLE service, DWORD argc, LPCWSTR* argv) {
            return ::StartServiceW(service, argc, argv);
        };
    }
    if (!resolved.close_service_handle) {
        resolved.close_service_handle = [](SC_HANDLE handle) {
            return ::CloseServiceHandle(handle);
        };
    }
    return resolved;
}

// install()/start() 共用的 StartServiceW + wait_for_state(SERVICE_RUNNING) 分支:
// 严格区分 StartServiceW 失败与等待超时; 失败时由调用方关闭 SCM/服务句柄。
bool start_service_and_wait(SC_HANDLE service, DWORD wait_ms, std::wstring& error,
                            const ServiceStartOps& ops, bool already_running = false) {
    if (!already_running && !ops.start_service(service, 0, nullptr)) {
        error = error_text("StartServiceW failed", ::GetLastError());
        return false;
    }
    const ServiceWaitResult wait =
        wait_for_state_result(service, SERVICE_RUNNING, wait_ms, ops.query_service_status);
    if (!wait.reached) {
        if (wait.stopped) {
            error = install_start_stopped_error(wait.stop_exit_code,
                                                wait.service_specific_exit_code);
        } else {
            error = install_start_timeout_error(wait_ms, wait.last_error);
        }
        return false;
    }
    return true;
}

ServiceControlOps resolve_service_ops(const ServiceControlOps& ops) {
    ServiceControlOps resolved = ops;
    if (!resolved.register_handler) {
        resolved.register_handler = [](const wchar_t* name,
                                       void(WINAPI* handler)(DWORD)) -> SERVICE_STATUS_HANDLE {
            return ::RegisterServiceCtrlHandlerW(name, handler);
        };
    }
    if (!resolved.set_status) {
        resolved.set_status = [](SERVICE_STATUS_HANDLE handle, const SERVICE_STATUS& status) {
            return ::SetServiceStatus(handle, const_cast<LPSERVICE_STATUS>(&status)) != FALSE;
        };
    }
    if (!resolved.start_dispatcher) {
        resolved.start_dispatcher = [](const wchar_t* name,
                                       void(WINAPI* entry)(DWORD, LPWSTR*)) {
            SERVICE_TABLE_ENTRYW table[] = {
                {const_cast<LPWSTR>(name), entry},
                {nullptr, nullptr},
            };
            return ::StartServiceCtrlDispatcherW(table) != FALSE;
        };
    }
    return resolved;
}

// 服务入口的进程级状态(StartServiceCtrlDispatcherW 只在本进程调用一次)。
// status_handle / running_reported 由 service_main 线程写、SCM 控制线程 service_handler 读,
// 必须用原子, 避免跨线程数据竞争。
struct ServiceGlobals {
    std::atomic<SERVICE_STATUS_HANDLE> status_handle{nullptr};
    HANDLE stop_event = nullptr;
    // 用于 START_PENDING 阶段抑制 STOP_PENDING 非法状态回退
    std::atomic<bool> running_reported{false};
    std::function<void(StopPredicate, RunningReporter, StartFailureReporter)> body;
    ServiceControlOps ops;
};
ServiceGlobals g_service;

bool report_service_status(SERVICE_STATUS_HANDLE handle, DWORD state, DWORD controls_accepted,
                           DWORD exit_code = 0) {
    if (handle != nullptr && g_service.ops.set_status) {
        return g_service.ops.set_status(handle, make_service_status(state, controls_accepted,
                                                                   exit_code));
    }
    return false;
}

bool report_service_status(DWORD state, DWORD controls_accepted, DWORD exit_code = 0) {
    return report_service_status(g_service.status_handle.load(), state, controls_accepted,
                                 exit_code);
}

void WINAPI service_handler(DWORD control) {
    if (control == SERVICE_CONTROL_STOP || control == SERVICE_CONTROL_SHUTDOWN) {
        if (g_service.stop_event != nullptr) {
            ::SetEvent(g_service.stop_event);
        }
        // START_PENDING 阶段只置 stop_event; 此时报 STOP_PENDING 会被 body 后续
        // 上报 RUNNING 覆盖成非法状态回退(STOP_PENDING -> RUNNING)。
        if (g_service.running_reported.load()) {
            report_service_status(SERVICE_STOP_PENDING, 0);
        }
    }
}

void WINAPI service_main(DWORD, LPWSTR*) {
    g_service.status_handle.store(g_service.ops.register_handler(kServiceName, service_handler));
    if (g_service.status_handle.load() == nullptr) {
        return;
    }
    g_service.running_reported.store(false);
    // SCM 契约: 必须先报 START_PENDING; RUNNING 延后到 body 内采集就绪后由
    // RunningReporter 上报, 避免 install() 在 ETW 会话尚未创建时误判服务不可用。
    // START_PENDING 上报失败立即终止返回, 不进入 body, 避免安装侧空等 10s。
    if (!report_service_status(SERVICE_START_PENDING, kServiceControls)) {
        g_service.status_handle.store(nullptr);
        return;
    }

    const auto stop_requested = [&]() {
        return g_service.stop_event != nullptr &&
               ::WaitForSingleObject(g_service.stop_event, 0) == WAIT_OBJECT_0;
    };
    RunningReporter report_running;
    if (g_service.ops.report_running) {
        report_running = [&]() {
            if (stop_requested()) return false;
            const bool ok = g_service.ops.report_running();
            if (ok) g_service.running_reported.store(true);
            return ok;
        };
    } else {
        report_running = [&]() {
            if (stop_requested()) return false;
            const bool ok = report_service_status(SERVICE_RUNNING, kServiceControls);
            if (ok) g_service.running_reported.store(true);
            return ok;
        };
    }
    DWORD body_exit_code = ERROR_SUCCESS;
    const StartFailureReporter report_start_failure = [&](std::uint32_t code) {
        body_exit_code = static_cast<DWORD>(code);
    };
    if (g_service.body) {
        g_service.body(stop_requested, report_running, report_start_failure);
    }
    // 报 STOPPED 前清空全局句柄(用局部句柄上报 STOPPED), 防止 STOP/SHUTDOWN 控制到达时再报 STOP_PENDING。
    const SERVICE_STATUS_HANDLE handle = g_service.status_handle.load();
    g_service.running_reported.store(false);
    g_service.status_handle.store(nullptr);
    report_service_status(handle, SERVICE_STOPPED, 0, body_exit_code);
}

}  // namespace

SERVICE_SID_INFO make_service_sid_info() {
    SERVICE_SID_INFO info{};
    info.dwServiceSidType = SERVICE_SID_TYPE_UNRESTRICTED;
    return info;
}

// 为服务配置专用服务 SID(NT SERVICE\<name>), 使其进程令牌持有该 SID,
// 从而仅该 SID 可获得管道 FILE_CREATE_PIPE_INSTANCE 权利。
bool configure_service_sid_with(SC_HANDLE service,
                                const ChangeServiceSidInfoFn& change_config2) {
    const auto info = make_service_sid_info();
    if (change_config2) {
        return change_config2(service, SERVICE_CONFIG_SERVICE_SID_INFO, info) != FALSE;
    }
    return ::ChangeServiceConfig2W(service, SERVICE_CONFIG_SERVICE_SID_INFO,
                                   const_cast<LPSERVICE_SID_INFO>(&info)) != FALSE;
}

bool configure_service_sid_real(SC_HANDLE service) {
    return configure_service_sid_with(service);
}

std::wstring install_start_timeout_error(const std::uint32_t timeout_ms,
                                         const std::uint32_t last_error) {
    return L"service did not reach SERVICE_RUNNING within " + std::to_wstring(timeout_ms) +
           L" ms, last Win32=" + std::to_wstring(last_error);
}

std::wstring install_start_stopped_error(const std::uint32_t exit_code,
                                         const std::uint32_t service_specific_exit_code) {
    std::wstring text = L"service stopped during startup, Win32=" + std::to_wstring(exit_code);
    if (exit_code == ERROR_SERVICE_SPECIFIC_ERROR && service_specific_exit_code != 0) {
        text += L", service-specific=" + std::to_wstring(service_specific_exit_code);
    }
    return text;
}

void* make_install_security_descriptor() {
    return descriptor_from_sddl(kInstallSecuritySddl);
}

bool read_self_module_path(std::wstring& path, std::wstring& error,
                           const ModuleFileNameReader& reader) {
    path.clear();
    ModuleFileNameReader read = [](wchar_t* buffer, std::uint32_t capacity,
                                   std::uint32_t& last_error) -> std::uint32_t {
        const DWORD len = ::GetModuleFileNameW(nullptr, buffer, static_cast<DWORD>(capacity));
        last_error = static_cast<std::uint32_t>(::GetLastError());
        return static_cast<std::uint32_t>(len);
    };
    if (reader) {
        read = reader;
    }
    // GetModuleFileNameW(nullptr, nullptr, 0) 在本机返回 0/ERROR_INSUFFICIENT_BUFFER,
    // 不能当"所需长度"用; 必须从真实缓冲区起按需扩容。
    constexpr std::uint32_t kInitialCapacity = MAX_PATH;
    constexpr std::uint32_t kMaxCapacity = 65536;
    std::uint32_t capacity = kInitialCapacity;
    for (;;) {
        std::vector<wchar_t> buffer(capacity, L'\0');
        std::uint32_t last_error = ERROR_SUCCESS;
        const std::uint32_t len = read(buffer.data(), capacity, last_error);
        if (len == 0) {
            error = error_text("GetModuleFileNameW failed", last_error);
            return false;
        }
        if (len >= capacity) {
            if (capacity >= kMaxCapacity) {
                error = error_text("GetModuleFileNameW failed", ERROR_INSUFFICIENT_BUFFER);
                return false;
            }
            capacity = std::min(capacity * 2, kMaxCapacity);
            continue;
        }
        path.assign(buffer.data(), len);
        return true;
    }
}

bool ensure_installed_exe_security(const std::wstring& destination,
                                   const std::wstring& self_path, std::wstring& error,
                                   const InstallAclOps& acl_ops) {
    if (!ensure_secure_destination(destination, error)) {
        return false;
    }
    if (self_path != destination) {
        if (!::CopyFileW(self_path.c_str(), destination.c_str(), FALSE)) {
            error = error_text("CopyFileW failed", ::GetLastError());
            return false;
        }
    }
    std::function<bool(const std::wstring&, std::wstring&)> apply_dacl =
        [](const std::wstring& path, std::wstring& err) {
            return apply_secure_file_dacl(path, err);
        };
    if (acl_ops.apply_dacl) {
        apply_dacl = acl_ops.apply_dacl;
    }
    std::function<bool(const std::wstring&)> is_secure = [](const std::wstring& path) {
        return is_secure_file_object(path);
    };
    if (acl_ops.is_secure) {
        is_secure = acl_ops.is_secure;
    }
    if (!apply_dacl(destination, error) || !is_secure(destination)) {
        if (error.empty()) {
            error = L"installed exe ACL check failed: " + destination;
        }
        return false;
    }
    return true;
}

std::wstring ServiceManager::install_dir() {
    // 取系统目录所在盘符, 忽略用户可改写的 %ProgramFiles% / %SystemDrive% 环境变量。
    WCHAR system_dir[MAX_PATH]{};
    const UINT len = ::GetSystemWindowsDirectoryW(system_dir, MAX_PATH);
    const std::wstring root = len > 2 && len < MAX_PATH ? std::wstring(system_dir, 3) : L"C:\\";
    return root + L"Program Files\\global-traffic-monitor-cpp";
}

std::wstring installed_exe_path() {
    return ServiceManager::install_dir() + L"\\global-traffic-monitor-cpp-collector.exe";
}

int query_etw_session_exists(const std::wstring& session_name, bool& exists) {
    struct PropertiesBuffer {
        EVENT_TRACE_PROPERTIES properties;
        WCHAR logger_name[512];
    } buffer{};
    buffer.properties.Wnode.BufferSize = sizeof(buffer);
    buffer.properties.Wnode.Flags = WNODE_FLAG_TRACED_GUID;
    buffer.properties.LoggerNameOffset = offsetof(PropertiesBuffer, logger_name);
    const ULONG status = ::ControlTraceW(NULL, session_name.c_str(), &buffer.properties,
                                         EVENT_TRACE_CONTROL_QUERY);
    exists = status == ERROR_SUCCESS;
    return static_cast<int>(status);
}

bool is_process_elevated() {
    HANDLE token = nullptr;
    if (!::OpenProcessToken(::GetCurrentProcess(), TOKEN_QUERY, &token)) {
        return false;
    }
    TOKEN_ELEVATION elevation{};
    DWORD returned = 0;
    const BOOL ok = ::GetTokenInformation(token, TokenElevation, &elevation, sizeof(elevation), &returned);
    ::CloseHandle(token);
    return ok != FALSE && elevation.TokenIsElevated != 0;
}

ServiceManager::ServiceManager(std::wstring name) : name_(std::move(name)) {}

ServiceInfo ServiceManager::status() const {
    ServiceInfo info;
    SC_HANDLE manager = ::OpenSCManagerW(nullptr, nullptr, SC_MANAGER_CONNECT);
    if (manager == nullptr) {
        info.last_error = error_text("OpenSCManagerW failed", ::GetLastError());
        return info;
    }
    SC_HANDLE service = ::OpenServiceW(manager, name_.c_str(), SERVICE_QUERY_STATUS | SERVICE_QUERY_CONFIG);
    if (service == nullptr) {
        const DWORD err = ::GetLastError();
        if (err != ERROR_SERVICE_DOES_NOT_EXIST) {
            info.last_error = error_text("OpenServiceW failed", err);
        }
        ::CloseServiceHandle(manager);
        return info;
    }
    info.installed = true;
    SERVICE_STATUS status{};
    if (::QueryServiceStatus(service, &status)) {
        info.running = status.dwCurrentState == SERVICE_RUNNING ||
                       status.dwCurrentState == SERVICE_START_PENDING;
    }
    DWORD needed = 0;
    ::QueryServiceConfigW(service, nullptr, 0, &needed);
    if (needed > 0) {
        std::vector<std::uint8_t> buffer(needed);
        auto* config = reinterpret_cast<QUERY_SERVICE_CONFIGW*>(buffer.data());
        if (::QueryServiceConfigW(service, config, static_cast<DWORD>(buffer.size()), &needed)) {
            if (config->lpServiceStartName != nullptr) {
                info.account = config->lpServiceStartName;
            }
            if (config->lpBinaryPathName != nullptr) {
                info.image_path = config->lpBinaryPathName;
            }
        }
    }
    ::CloseServiceHandle(service);
    ::CloseServiceHandle(manager);
    return info;
}

bool ServiceManager::install(const bool local_system, std::wstring& error) {
    return install_with_ops(local_system, error, {});
}

bool ServiceManager::install_with_ops(const bool local_system, std::wstring& error,
                                      const InstallOps& ops) {
    const auto elevated = ops.is_elevated ? ops.is_elevated : [] {
        return is_process_elevated();
    };
    if (!elevated()) {
        error = L"administrator privileges required to install the collector service";
        return false;
    }
    const std::wstring destination = installed_exe_path();
    std::wstring self_path;
    if (!read_self_module_path(self_path, error)) {
        return false;
    }
    const auto ensure_directory = ops.ensure_directory
                                      ? ops.ensure_directory
                                      : [this](const std::wstring& dir, std::wstring& err) {
                                            return ensure_secure_directory(dir, err);
                                        };
    if (!ensure_directory(install_dir(), error)) {
        return false;
    }

    const auto resolved = resolve_start_ops(ops);
    SC_HANDLE manager = resolved.open_sc_manager(SC_MANAGER_ALL_ACCESS);
    if (manager == nullptr) {
        error = error_text("OpenSCManagerW failed", ::GetLastError());
        return false;
    }
    SC_HANDLE service = resolved.open_service(manager, name_.c_str(), SERVICE_ALL_ACCESS);
    const DWORD open_err = ::GetLastError();
    if (service != nullptr) {
        // 先停止并等待现有服务进入 SERVICE_STOPPED, 再覆盖 exe, 避免镜像文件共享冲突。
        SERVICE_STATUS st{};
        if (resolved.query_service_status(service, &st) && st.dwCurrentState != SERVICE_STOPPED) {
            if (::ControlService(service, SERVICE_CONTROL_STOP, &st) == FALSE ||
                !wait_for_state(service, SERVICE_STOPPED, 10000)) {
                error = error_text("stop existing service failed", ::GetLastError());
                resolved.close_service_handle(service);
                resolved.close_service_handle(manager);
                return false;
            }
        }
    } else if (open_err != ERROR_SERVICE_DOES_NOT_EXIST) {
        error = error_text("OpenServiceW failed", open_err);
        resolved.close_service_handle(manager);
        return false;
    }

    const auto ensure_exe_security =
        ops.ensure_exe_security
            ? ops.ensure_exe_security
            : [](const std::wstring& dst, const std::wstring& self, std::wstring& err) {
                  return ensure_installed_exe_security(dst, self, err);
              };
    // 幂等路径不拷贝, 但仍然必须收敛 Owner=BA + 受保护 DACL 并复验。
    if (!ensure_exe_security(destination, self_path, error)) {
        if (service != nullptr) resolved.close_service_handle(service);
        resolved.close_service_handle(manager);
        return false;
    }
    const std::wstring command = L"\"" + destination + L"\" --service";
    bool created_new = false;

    if (service != nullptr) {
        // 已安装: 统一收敛到目标账户与镜像路径, 再重启;
        // ChangeServiceConfigW 的 NULL 表示不修改账户, 因此 LocalSystem 必须显式传名。
        const auto change_config = ops.change_service_config
                                       ? ops.change_service_config
                                       : [&] {
                                             return ::ChangeServiceConfigW(
                                                 service, SERVICE_WIN32_OWN_PROCESS, SERVICE_AUTO_START,
                                                 SERVICE_ERROR_NORMAL, command.c_str(), nullptr, nullptr,
                                                 nullptr, local_system ? L"LocalSystem" : L"NT AUTHORITY\\LocalService",
                                                 nullptr, nullptr);
                                         };
        if (!change_config()) {
            error = error_text("ChangeServiceConfigW failed", ::GetLastError());
            resolved.close_service_handle(service);
            resolved.close_service_handle(manager);
            return false;
        }
    } else {
        const auto create = ops.create_service
                                ? ops.create_service
                                : [&] {
                                      return ::CreateServiceW(
                                          manager, name_.c_str(), name_.c_str(), SERVICE_ALL_ACCESS,
                                          SERVICE_WIN32_OWN_PROCESS, SERVICE_AUTO_START, SERVICE_ERROR_NORMAL,
                                          command.c_str(), nullptr, nullptr, nullptr,
                                          local_system ? nullptr : L"NT AUTHORITY\\LocalService", nullptr);
                                  };
        service = create();
        if (service == nullptr) {
            error = error_text("CreateServiceW failed", ::GetLastError());
            resolved.close_service_handle(manager);
            return false;
        }
        created_new = true;
    }
    // 新建服务后任一新增步骤失败时回滚服务项, 避免残留缺少 SID/密钥配置的半成品。
    const auto cleanup = [&]() {
        if (created_new) {
            const auto delete_it = ops.delete_service
                                       ? ops.delete_service
                                       : std::function<BOOL(SC_HANDLE)>(::DeleteService);
            (void)delete_it(service);
        }
        resolved.close_service_handle(service);
        resolved.close_service_handle(manager);
    };
    const auto configure_sid =
        ops.configure_service_sid
            ? ops.configure_service_sid
            : std::function<bool(SC_HANDLE)>([&](SC_HANDLE service) {
                  return configure_service_sid_with(service, ops.change_service_sid_info);
              });
    if (!configure_sid(service)) {
        error = error_text("ChangeServiceConfig2W(SERVICE_CONFIG_SERVICE_SID_INFO) failed",
                           ::GetLastError());
        cleanup();
        return false;
    }
    const auto setup_auth = ops.setup_pipe_auth
                                ? ops.setup_pipe_auth
                                : std::function<bool(std::wstring&)>(ensure_pipe_auth_key);
    if (!setup_auth(error)) {
        if (error.empty()) {
            error = L"pipe mutual authentication key setup failed";
        }
        cleanup();
        return false;
    }

    SC_ACTION failure_action{};
    failure_action.Type = SC_ACTION_RESTART;
    failure_action.Delay = 1000;
    SERVICE_FAILURE_ACTIONS actions{};
    actions.dwResetPeriod = 86400;
    actions.cActions = 1;
    actions.lpsaActions = &failure_action;
    if (ops.set_failure_actions) {
        ops.set_failure_actions(service);
    } else {
        ::ChangeServiceConfig2W(service, SERVICE_CONFIG_FAILURE_ACTIONS, &actions);
    }

    const DWORD wait_ms = ops.start_wait_ms != 0 ? ops.start_wait_ms : kServiceStartWaitMs;
    if (!start_service_and_wait(service, wait_ms, error, resolved)) {
        cleanup();
        return false;
    }
    bool etw_exists = false;
    const auto query_etw = ops.query_etw_session ? ops.query_etw_session : query_etw_session_exists;
    const DWORD etw_timeout_ms =
        ops.etw_query_timeout_ms != 0 ? ops.etw_query_timeout_ms : kEtwQueryRetryMs;
    const DWORD etw_interval_ms =
        ops.etw_query_interval_ms != 0 ? ops.etw_query_interval_ms : kEtwQueryIntervalMs;
    // 容忍 StartTraceW 到 ControlTraceW QUERY 可见的极短延迟; 仅重试"会话不存在"(4201),
    // 其它 ControlTraceW 错误立即失败, 超时仍报最后一次 status。
    const std::uint64_t etw_deadline = ::GetTickCount64() + etw_timeout_ms;
    int query_status = ERROR_WMI_INSTANCE_NOT_FOUND;
    for (;;) {
        query_status = query_etw(kEtwSessionName, etw_exists);
        if (etw_exists || query_status != ERROR_WMI_INSTANCE_NOT_FOUND ||
            ::GetTickCount64() >= etw_deadline) {
            break;
        }
        ::Sleep(etw_interval_ms);
    }
    if (!etw_exists) {
        error = L"service started but ETW session is unavailable, ControlTraceW status=" +
                std::to_wstring(query_status) +
                (local_system ? L"" : L" (retry with LocalSystem)");
        cleanup();
        return false;
    }
    resolved.close_service_handle(service);
    resolved.close_service_handle(manager);
    return true;
}

bool ServiceManager::uninstall(std::wstring& error) {
    if (!is_process_elevated()) {
        error = L"administrator privileges required to uninstall the collector service";
        return false;
    }
    SC_HANDLE manager = ::OpenSCManagerW(nullptr, nullptr, SC_MANAGER_ALL_ACCESS);
    if (manager == nullptr) {
        error = error_text("OpenSCManagerW failed", ::GetLastError());
        return false;
    }
    SC_HANDLE service = ::OpenServiceW(manager, name_.c_str(), SERVICE_ALL_ACCESS);
    if (service == nullptr) {
        const DWORD err = ::GetLastError();  // 必须在 CloseServiceHandle 之前保存
        ::CloseServiceHandle(manager);
        if (err == ERROR_SERVICE_DOES_NOT_EXIST) {
            return true;  // 幂等: 未安装视为已卸载
        }
        error = error_text("OpenServiceW failed", err);
        return false;
    }
    SERVICE_STATUS status{};
    if (::QueryServiceStatus(service, &status) && status.dwCurrentState != SERVICE_STOPPED) {
        ::ControlService(service, SERVICE_CONTROL_STOP, &status);
        wait_for_state(service, SERVICE_STOPPED, 10000);
    }
    const BOOL deleted = ::DeleteService(service);
    if (!deleted) {
        error = error_text("DeleteService failed", ::GetLastError());
    }
    ::CloseServiceHandle(service);
    ::CloseServiceHandle(manager);
    // 尽力删除安装目录里的 exe(服务已停, 通常成功); 删不掉不影响卸载结果。
    if (deleted) {
        ::DeleteFileW(installed_exe_path().c_str());
        ::RemoveDirectoryW(install_dir().c_str());
    }
    return deleted != FALSE;
}

bool ServiceManager::start(std::wstring& error) {
    return start_with_ops(error, {});
}

bool ServiceManager::start_with_ops(std::wstring& error, const ServiceStartOps& ops) {
    const auto resolved = resolve_start_ops(ops);
    SC_HANDLE manager = resolved.open_sc_manager(SC_MANAGER_CONNECT);
    SC_HANDLE service = manager != nullptr
                            ? resolved.open_service(manager, name_.c_str(),
                                                    SERVICE_START | SERVICE_QUERY_STATUS)
                            : nullptr;
    if (service == nullptr) {
        error = error_text("OpenServiceW failed", ::GetLastError());
        if (manager != nullptr) resolved.close_service_handle(manager);
        return false;
    }
    SERVICE_STATUS status{};
    const bool already_running = resolved.query_service_status(service, &status) &&
                                 status.dwCurrentState == SERVICE_RUNNING;
    const DWORD wait_ms = ops.start_wait_ms != 0 ? ops.start_wait_ms : kServiceStartWaitMs;
    if (!start_service_and_wait(service, wait_ms, error, resolved, already_running)) {
        resolved.close_service_handle(service);
        resolved.close_service_handle(manager);
        return false;
    }
    resolved.close_service_handle(service);
    resolved.close_service_handle(manager);
    return true;
}

bool ServiceManager::stop(std::wstring& error) {
    SC_HANDLE manager = ::OpenSCManagerW(nullptr, nullptr, SC_MANAGER_CONNECT);
    SC_HANDLE service = manager != nullptr
                            ? ::OpenServiceW(manager, name_.c_str(), SERVICE_STOP | SERVICE_QUERY_STATUS)
                            : nullptr;
    if (service == nullptr) {
        error = error_text("OpenServiceW failed", ::GetLastError());
        if (manager != nullptr) ::CloseServiceHandle(manager);
        return false;
    }
    SERVICE_STATUS status{};
    const BOOL ok = (::QueryServiceStatus(service, &status) &&
                     status.dwCurrentState == SERVICE_STOPPED) ||
                    (::ControlService(service, SERVICE_CONTROL_STOP, &status) != FALSE &&
                     wait_for_state(service, SERVICE_STOPPED, 10000));
    if (!ok) {
        error = error_text("ControlService failed", ::GetLastError());
    }
    ::CloseServiceHandle(service);
    ::CloseServiceHandle(manager);
    return ok != FALSE;
}

bool ServiceManager::dispatch(
    std::function<void(StopPredicate, RunningReporter, StartFailureReporter)> body,
    std::wstring& error) {
    return dispatch_with_ops(std::move(body), error, {});
}

bool ServiceManager::dispatch_with_ops(
    std::function<void(StopPredicate, RunningReporter, StartFailureReporter)> body,
    std::wstring& error, const ServiceControlOps& ops) {
    g_service.stop_event = ::CreateEventW(nullptr, TRUE, FALSE, nullptr);
    if (g_service.stop_event == nullptr) {
        error = error_text("CreateEventW failed", ::GetLastError());
        return false;
    }
    g_service.body = std::move(body);
    g_service.status_handle.store(nullptr);
    g_service.running_reported.store(false);
    g_service.ops = resolve_service_ops(ops);
    const bool ok = g_service.ops.start_dispatcher(name_.c_str(), service_main);
    ::CloseHandle(g_service.stop_event);
    g_service.stop_event = nullptr;
    g_service.body = nullptr;
    g_service.status_handle.store(nullptr);
    g_service.running_reported.store(false);
    g_service.ops = {};
    if (!ok) {
        error = error_text("StartServiceCtrlDispatcherW failed", ::GetLastError());
        return false;
    }
    return true;
}

}  // namespace gtm::collector
