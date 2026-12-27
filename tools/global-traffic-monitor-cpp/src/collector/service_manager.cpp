#include "gtm/service_manager.hpp"

#include <cstddef>
#include <cstdint>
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

bool is_secure_file_object(const std::wstring& path) {
    PSECURITY_DESCRIPTOR sd = nullptr;
    PACL dacl = nullptr;
    PSID owner = nullptr;
    if (::GetNamedSecurityInfoW(path.c_str(), SE_FILE_OBJECT,
                                OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
                                &owner, nullptr, &dacl, nullptr, &sd) != ERROR_SUCCESS) {
        return false;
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

bool has_reparse_point(const std::wstring& path) {
    const DWORD attr = ::GetFileAttributesW(path.c_str());
    return attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_REPARSE_POINT) != 0;
}

SECURITY_ATTRIBUTES make_install_security_attributes() {
    SECURITY_ATTRIBUTES sa{};
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = FALSE;
    PSECURITY_DESCRIPTOR raw = nullptr;
    // 不指定 Owner(否则无 SeRestorePrivilege 时 CreateDirectoryW 报 ERROR_INVALID_SECURITY_DESCR);
    // 系统会把 Owner 设为调用者(提升后的管理员, 属于 BA), 仍满足 is_secure_file_object 校验。
    const wchar_t* sddl = L"D:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;LS)";
    if (::ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, SDDL_REVISION_1, &raw, nullptr) == FALSE) {
        return sa;  // 空 DACL -> 调用方 fail-fast
    }
    sa.lpSecurityDescriptor = raw;
    return sa;
}

bool ensure_secure_directory(const std::wstring& dir, std::wstring& error) {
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
        SECURITY_ATTRIBUTES sa = make_install_security_attributes();
        if (sa.lpSecurityDescriptor == nullptr) {
            error = L"ConvertStringSecurityDescriptorToSecurityDescriptorW failed";
            return false;
        }
        const BOOL created = ::CreateDirectoryW(dir.c_str(), &sa);
        const DWORD err = ::GetLastError();
        ::LocalFree(sa.lpSecurityDescriptor);
        if (!created && err != ERROR_ALREADY_EXISTS) {
            error = error_text("CreateDirectoryW failed", err);
            return false;
        }
    }
    if (has_reparse_point(dir) || !is_secure_file_object(dir)) {
        error = L"install directory ACL or reparse point check failed: " + dir;
        return false;
    }
    return true;
}

bool ensure_secure_destination(const std::wstring& destination, std::wstring& error) {
    if (has_reparse_point(destination)) {
        error = L"installed exe is a reparse point: " + destination;
        return false;
    }
    const DWORD attr = ::GetFileAttributesW(destination.c_str());
    if (attr != INVALID_FILE_ATTRIBUTES &&
        ((attr & FILE_ATTRIBUTE_DIRECTORY) != 0 || !is_secure_file_object(destination))) {
        error = L"installed exe ACL check failed: " + destination;
        return false;
    }
    return true;
}

bool apply_secure_file_dacl(const std::wstring& path, std::wstring& error) {
    PSECURITY_DESCRIPTOR sd = nullptr;
    const wchar_t* sddl = L"D:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;LS)";
    if (::ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, SDDL_REVISION_1, &sd, nullptr) == FALSE) {
        error = L"ConvertStringSecurityDescriptorToSecurityDescriptorW failed";
        return false;
    }
    BOOL dacl_present = FALSE;
    PACL dacl = nullptr;
    BOOL dacl_protected = FALSE;
    const BOOL has_dacl = ::GetSecurityDescriptorDacl(sd, &dacl_present, &dacl, &dacl_protected);
    const DWORD status = has_dacl != FALSE && dacl_present != FALSE
                             ? ::SetNamedSecurityInfoW(
                                   const_cast<LPWSTR>(path.c_str()), SE_FILE_OBJECT,
                                   DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                                   nullptr, nullptr, dacl, nullptr)
                             : ERROR_INVALID_SECURITY_DESCR;
    ::LocalFree(sd);
    if (status != ERROR_SUCCESS) {
        error = error_text("SetNamedSecurityInfoW failed", status);
        return false;
    }
    return true;
}

// 等待服务进入目标状态, 超时返回 false。
bool wait_for_state(SC_HANDLE service, DWORD target, DWORD timeout_ms) {
    const std::uint64_t deadline = ::GetTickCount64() + timeout_ms;
    for (;;) {
        SERVICE_STATUS status{};
        if (!::QueryServiceStatus(service, &status)) {
            return false;
        }
        if (status.dwCurrentState == target) {
            return true;
        }
        if (::GetTickCount64() >= deadline) {
            return false;
        }
        ::Sleep(100);
    }
}

// 服务入口的进程级状态(StartServiceCtrlDispatcherW 只在本进程调用一次)。
struct ServiceGlobals {
    SERVICE_STATUS_HANDLE status_handle = nullptr;
    HANDLE stop_event = nullptr;
    std::function<void(StopPredicate)> body;
};
ServiceGlobals g_service;

void WINAPI service_handler(DWORD control) {
    if (control == SERVICE_CONTROL_STOP || control == SERVICE_CONTROL_SHUTDOWN) {
        if (g_service.stop_event != nullptr) {
            ::SetEvent(g_service.stop_event);
        }
        if (g_service.status_handle != nullptr) {
            SERVICE_STATUS status{};
            status.dwServiceType = SERVICE_WIN32_OWN_PROCESS;
            status.dwCurrentState = SERVICE_STOP_PENDING;
            status.dwControlsAccepted = 0;
            ::SetServiceStatus(g_service.status_handle, &status);
        }
    }
}

void WINAPI service_main(DWORD, LPWSTR*) {
    g_service.status_handle = ::RegisterServiceCtrlHandlerW(kServiceName, service_handler);
    if (g_service.status_handle == nullptr) {
        return;
    }
    SERVICE_STATUS status{};
    status.dwServiceType = SERVICE_WIN32_OWN_PROCESS;
    status.dwCurrentState = SERVICE_START_PENDING;
    status.dwControlsAccepted = SERVICE_ACCEPT_STOP | SERVICE_ACCEPT_SHUTDOWN;
    ::SetServiceStatus(g_service.status_handle, &status);

    if (g_service.body) {
        g_service.body([&]() {
            return g_service.stop_event != nullptr &&
                   ::WaitForSingleObject(g_service.stop_event, 0) == WAIT_OBJECT_0;
        });
    }
    status.dwCurrentState = SERVICE_STOPPED;
    status.dwControlsAccepted = 0;
    ::SetServiceStatus(g_service.status_handle, &status);
}

}  // namespace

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
    if (!is_process_elevated()) {
        error = L"administrator privileges required to install the collector service";
        return false;
    }
    const std::wstring destination = installed_exe_path();
    std::wstring self_path;
    DWORD size = ::GetModuleFileNameW(nullptr, nullptr, 0);
    if (size > 0) {
        self_path.resize(size - 1);
        ::GetModuleFileNameW(nullptr, self_path.data(), size);
    }
    if (self_path.empty()) {
        error = L"GetModuleFileNameW failed";
        return false;
    }
    if (!ensure_secure_directory(install_dir(), error)) {
        return false;
    }

    SC_HANDLE manager = ::OpenSCManagerW(nullptr, nullptr, SC_MANAGER_ALL_ACCESS);
    if (manager == nullptr) {
        error = error_text("OpenSCManagerW failed", ::GetLastError());
        return false;
    }
    SC_HANDLE service = ::OpenServiceW(manager, name_.c_str(), SERVICE_ALL_ACCESS);
    const DWORD open_err = ::GetLastError();
    if (service != nullptr) {
        // 先停止并等待现有服务进入 SERVICE_STOPPED, 再覆盖 exe, 避免镜像文件共享冲突。
        SERVICE_STATUS st{};
        if (::QueryServiceStatus(service, &st) && st.dwCurrentState != SERVICE_STOPPED) {
            if (::ControlService(service, SERVICE_CONTROL_STOP, &st) == FALSE ||
                !wait_for_state(service, SERVICE_STOPPED, 10000)) {
                error = error_text("stop existing service failed", ::GetLastError());
                ::CloseServiceHandle(service);
                ::CloseServiceHandle(manager);
                return false;
            }
        }
    } else if (open_err != ERROR_SERVICE_DOES_NOT_EXIST) {
        error = error_text("OpenServiceW failed", open_err);
        ::CloseServiceHandle(manager);
        return false;
    }

    // 幂等: 已安装且目标 exe 就是当前 exe 时不再重复拷贝。
    if (self_path != destination) {
        if (!ensure_secure_destination(destination, error) ||
            !::CopyFileW(self_path.c_str(), destination.c_str(), FALSE)) {
            if (error.empty()) {
                error = error_text("CopyFileW failed", ::GetLastError());
            }
            if (service != nullptr) ::CloseServiceHandle(service);
            ::CloseServiceHandle(manager);
            return false;
        }
        if (!apply_secure_file_dacl(destination, error)) {
            if (service != nullptr) ::CloseServiceHandle(service);
            ::CloseServiceHandle(manager);
            return false;
        }
    }
    const std::wstring command = L"\"" + destination + L"\" --service";

    if (service != nullptr) {
        // 已安装: 统一收敛到目标账户与镜像路径, 再重启;
        // ChangeServiceConfigW 的 NULL 表示不修改账户, 因此 LocalSystem 必须显式传名。
        if (!::ChangeServiceConfigW(service, SERVICE_WIN32_OWN_PROCESS, SERVICE_AUTO_START,
                                    SERVICE_ERROR_NORMAL, command.c_str(), nullptr, nullptr,
                                    nullptr, local_system ? L"LocalSystem" : L"NT AUTHORITY\\LocalService",
                                    nullptr, nullptr)) {
            error = error_text("ChangeServiceConfigW failed", ::GetLastError());
            ::CloseServiceHandle(service);
            ::CloseServiceHandle(manager);
            return false;
        }
    } else {
        service = ::CreateServiceW(manager, name_.c_str(), name_.c_str(), SERVICE_ALL_ACCESS,
                                   SERVICE_WIN32_OWN_PROCESS, SERVICE_AUTO_START, SERVICE_ERROR_NORMAL,
                                   command.c_str(), nullptr, nullptr, nullptr,
                                   local_system ? nullptr : L"NT AUTHORITY\\LocalService", nullptr);
        if (service == nullptr) {
            error = error_text("CreateServiceW failed", ::GetLastError());
            ::CloseServiceHandle(manager);
            return false;
        }
    }
    SC_ACTION failure_action{};
    failure_action.Type = SC_ACTION_RESTART;
    failure_action.Delay = 1000;
    SERVICE_FAILURE_ACTIONS actions{};
    actions.dwResetPeriod = 86400;
    actions.cActions = 1;
    actions.lpsaActions = &failure_action;
    ::ChangeServiceConfig2W(service, SERVICE_CONFIG_FAILURE_ACTIONS, &actions);

    if (!::StartServiceW(service, 0, nullptr) || !wait_for_state(service, SERVICE_RUNNING, 10000)) {
        error = error_text("StartServiceW failed", ::GetLastError());
        ::CloseServiceHandle(service);
        ::CloseServiceHandle(manager);
        return false;
    }
    bool etw_exists = false;
    const int query_status = query_etw_session_exists(kEtwSessionName, etw_exists);
    if (!etw_exists) {
        error = L"service started but ETW session is unavailable, ControlTraceW status=" +
                std::to_wstring(query_status) +
                (local_system ? L"" : L" (retry with LocalSystem)");
        ::CloseServiceHandle(service);
        ::CloseServiceHandle(manager);
        return false;
    }
    ::CloseServiceHandle(service);
    ::CloseServiceHandle(manager);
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
    SC_HANDLE manager = ::OpenSCManagerW(nullptr, nullptr, SC_MANAGER_CONNECT);
    SC_HANDLE service = manager != nullptr
                            ? ::OpenServiceW(manager, name_.c_str(), SERVICE_START | SERVICE_QUERY_STATUS)
                            : nullptr;
    if (service == nullptr) {
        error = error_text("OpenServiceW failed", ::GetLastError());
        if (manager != nullptr) ::CloseServiceHandle(manager);
        return false;
    }
    SERVICE_STATUS status{};
    const BOOL ok = (::QueryServiceStatus(service, &status) &&
                     status.dwCurrentState == SERVICE_RUNNING) ||
                    ::StartServiceW(service, 0, nullptr);
    if (!ok || !wait_for_state(service, SERVICE_RUNNING, 10000)) {
        error = error_text("StartServiceW failed", ::GetLastError());
    }
    ::CloseServiceHandle(service);
    ::CloseServiceHandle(manager);
    return ok != FALSE;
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

bool ServiceManager::dispatch(std::function<void(StopPredicate)> body, std::wstring& error) {
    g_service.stop_event = ::CreateEventW(nullptr, TRUE, FALSE, nullptr);
    if (g_service.stop_event == nullptr) {
        error = error_text("CreateEventW failed", ::GetLastError());
        return false;
    }
    g_service.body = std::move(body);
    SERVICE_TABLE_ENTRYW table[] = {
        {const_cast<LPWSTR>(name_.c_str()), service_main},
        {nullptr, nullptr},
    };
    const BOOL ok = ::StartServiceCtrlDispatcherW(table);
    ::CloseHandle(g_service.stop_event);
    g_service.stop_event = nullptr;
    g_service.body = nullptr;
    if (!ok) {
        error = error_text("StartServiceCtrlDispatcherW failed", ::GetLastError());
        return false;
    }
    return true;
}

}  // namespace gtm::collector
