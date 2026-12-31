// Windows 服务管理器适配: 安装/卸载/启停/状态与 StartServiceCtrlDispatcherW。
#pragma once

#include <cstdint>
#include <functional>
#include <string>

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <aclapi.h>

#include "gtm/platform.hpp"

namespace gtm::collector {

// 安装目录与 exe 的统一安全描述符: Owner/Group=BA, 受保护 DACL 仅授 SY/BA/LS 完全控制。
// 提权管理员新建对象的默认 Owner 是用户 SID(非特权白名单), 因此必须显式收敛到 BA。
constexpr const wchar_t* kInstallSecuritySddl =
    L"O:BAG:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;LS)";
// 仅在 CreateDirectoryW 拒绝描述符内显式 Owner(无 SeRestorePrivilege)时作为回退, 随后显式设置 Owner=BA。
constexpr const wchar_t* kInstallDaclOnlySddl =
    L"D:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;LS)";

// 构造 kInstallSecuritySddl 对应的自相对安全描述符, 调用方负责 LocalFree; 失败返回 nullptr。
void* make_install_security_descriptor();

// GetModuleFileNameW 读取回调: 写 buffer(capacity 个字符), 返回写入字符数(不含结尾 NUL);
// 0 表示失败(错误码经 last_error 输出), >= capacity 表示缓冲区不足需扩容。
using ModuleFileNameReader =
    std::function<std::uint32_t(wchar_t*, std::uint32_t, std::uint32_t&)>;

// 读取当前 exe 绝对路径: 从 MAX_PATH 起按需扩容, 失败时 error 带 Win32 错误码。
// reader 为空时走真实 GetModuleFileNameW(nullptr, ...)。
bool read_self_module_path(std::wstring& path, std::wstring& error,
                           const ModuleFileNameReader& reader = {});

// 安装目标 exe 的 ACL 收敛步骤注入点(空则走真实 Win32), 供无提权单测验证收敛流程。
struct InstallAclOps {
    std::function<bool(const std::wstring&, std::wstring&)> apply_dacl;
    std::function<bool(const std::wstring&)> is_secure;
};

// 安装目标 exe 的安全收敛(不触碰 SCM/服务):
// 1) 预检仅挡重解析点/目录, 不预拒旧版 Owner=用户 SID 的 exe;
// 2) self_path != destination 时拷贝; 3) 两条路径都无条件收敛 Owner=BA + 受保护 DACL 并复验。
bool ensure_installed_exe_security(const std::wstring& destination,
                                   const std::wstring& self_path, std::wstring& error,
                                   const InstallAclOps& acl_ops = {});

// 真实 Win32 安全收敛的最小注入点(空函数走真实 Win32), 供无提权单测覆盖 Owner/DACL 收敛路径:
// set_named_security 按 security_info(SECURITY_INFORMATION 位掩码)从 sd 取 Owner/DACL 应用到 path;
// create_directory 以 sd 作为 SECURITY_ATTRIBUTES.lpSecurityDescriptor 建目录;
// get_named_security 按 security_info 读取 path 的安全描述符(调用方负责 LocalFree)。
// 三者均返回 Win32 错误码(ERROR_SUCCESS=0)。
struct InstallSecurityOps {
    std::function<std::uint32_t(const std::wstring&, std::uint32_t, PSECURITY_DESCRIPTOR)>
        set_named_security;
    std::function<std::uint32_t(const std::wstring&, PSECURITY_DESCRIPTOR)> create_directory;
    std::function<std::uint32_t(const std::wstring&, std::uint32_t, PSECURITY_DESCRIPTOR*)>
        get_named_security;
};

// 以下安全收敛步骤暴露可注入 ops(默认真实 Win32), 仅用于单测, 生产入口不传 ops。
bool is_secure_file_object(const std::wstring& path, const InstallSecurityOps& ops = {});
bool ensure_ba_owner(const std::wstring& path, std::wstring& error,
                     const InstallSecurityOps& ops = {});
bool ensure_secure_directory(const std::wstring& dir, std::wstring& error,
                             const InstallSecurityOps& ops = {});
bool apply_secure_file_dacl(const std::wstring& path, std::wstring& error,
                            const InstallSecurityOps& ops = {});

// 构造启用专用服务 SID 的 SERVICE_SID_INFO(SERVICE_SID_TYPE_UNRESTRICTED), 供单测校验口径。
[[nodiscard]] SERVICE_SID_INFO make_service_sid_info();

// ChangeServiceConfig2W 的最小注入签名(为空则走真实 Win32), 供无提权单测覆盖服务 SID 配置。
using ChangeServiceSidInfoFn =
    std::function<BOOL(SC_HANDLE, DWORD, const SERVICE_SID_INFO&)>;

// 以 SERVICE_CONFIG_SERVICE_SID_INFO 配置专用服务 SID; change_config2 为空走真实 Win32。
bool configure_service_sid_with(SC_HANDLE service,
                                const ChangeServiceSidInfoFn& change_config2 = {});

// install() 等待服务进入 SERVICE_RUNNING 的超时上限(ms)。
constexpr std::uint32_t kServiceStartWaitMs = 10000;

// install() 等待 ETW 会话对 ControlTraceW QUERY 可见的超时与轮询间隔(ms)。
constexpr std::uint32_t kEtwQueryRetryMs = 3000;
constexpr std::uint32_t kEtwQueryIntervalMs = 200;

// install()/start() 等待 SERVICE_RUNNING 超时时的诊断文案: 此时 GetLastError() 可能为 0,
// 不能把超时误报成 StartServiceW 系统调用失败。
std::wstring install_start_timeout_error(std::uint32_t timeout_ms, std::uint32_t last_error);

// 等待 SERVICE_RUNNING 期间服务直接进入 SERVICE_STOPPED 时的诊断文案:
// 带出 SERVICE_STATUS.dwWin32ExitCode(以及 ERROR_SERVICE_SPECIFIC_ERROR 时的服务特定码)。
std::wstring install_start_stopped_error(std::uint32_t exit_code,
                                         std::uint32_t service_specific_exit_code = 0);

// start() 的 SCM 调用注入点(成员为空走真实 Win32), 供无提权单测验证超时与错误分支;
// start_wait_ms 非 0 时覆盖默认等待上限, 便于单测快速触发超时。
struct ServiceStartOps {
    std::uint32_t start_wait_ms = 0;
    std::function<SC_HANDLE(DWORD)> open_sc_manager;
    std::function<SC_HANDLE(SC_HANDLE, const wchar_t*, DWORD)> open_service;
    std::function<BOOL(SC_HANDLE, LPSERVICE_STATUS)> query_service_status;
    std::function<BOOL(SC_HANDLE, DWORD, LPCWSTR*)> start_service;
    std::function<BOOL(SC_HANDLE)> close_service_handle;
};

// install() 前置步骤的注入点(成员为空走真实 Win32), 继承 ServiceStartOps 以便与 start()
// 共用同一套 StartServiceW + wait_for_state(SERVICE_RUNNING) 分支; 供无提权单测覆盖接线。
struct InstallOps : ServiceStartOps {
    std::function<bool()> is_elevated;
    std::function<bool(const std::wstring&, std::wstring&)> ensure_directory;
    std::function<bool(const std::wstring&, const std::wstring&, std::wstring&)> ensure_exe_security;
    std::function<SC_HANDLE()> create_service;
    std::function<BOOL()> change_service_config;
    std::function<BOOL(SC_HANDLE)> delete_service;
    std::function<BOOL(SC_HANDLE, DWORD, const SERVICE_SID_INFO&)> change_service_sid_info;
    std::function<bool(SC_HANDLE)> configure_service_sid;
    std::function<bool(std::wstring&)> setup_pipe_auth;
    std::function<void(SC_HANDLE)> set_failure_actions;
    std::function<int(const std::wstring&, bool&)> query_etw_session;
    std::uint32_t etw_query_timeout_ms = 0;   // 非 0 覆盖 kEtwQueryRetryMs, 便于单测快速耗尽重试
    std::uint32_t etw_query_interval_ms = 0;  // 非 0 覆盖 kEtwQueryIntervalMs
};

// SCM 状态上报的最小注入点(成员为空走真实 Win32), 供无 SCM 单测验证 service_main 状态序列:
// register_handler 返回非 0 句柄并记录控制处理器; set_status 收到完整 SERVICE_STATUS;
// start_dispatcher 收到服务名与 service_main 入口(替身需调用一次入口);
// report_running 为空时 body 收到默认上报器(经 set_status 报 SERVICE_RUNNING)。
struct ServiceControlOps {
    std::function<SERVICE_STATUS_HANDLE(const wchar_t*, void(WINAPI*)(DWORD))> register_handler;
    std::function<bool(SERVICE_STATUS_HANDLE, const SERVICE_STATUS&)> set_status;
    std::function<bool(const wchar_t*, void(WINAPI*)(DWORD, LPWSTR*))> start_dispatcher;
    RunningReporter report_running;
};

class ServiceManager final : public IServiceManager {
public:
    explicit ServiceManager(std::wstring name = std::wstring(kServiceName));
    ~ServiceManager() override = default;

    [[nodiscard]] ServiceInfo status() const override;
    bool install(bool local_system, std::wstring& error) override;
    // 仅供单测: 注入安装前置步骤与 ServiceStartOps, 执行与生产 install 完全相同的流程。
    bool install_with_ops(bool local_system, std::wstring& error, const InstallOps& ops);
    bool uninstall(std::wstring& error) override;
    bool start(std::wstring& error) override;
    // 仅供单测: 注入 SCM 调用替身, 执行与生产 start 完全相同的流程。
    bool start_with_ops(std::wstring& error, const ServiceStartOps& ops);
    bool stop(std::wstring& error) override;
    bool dispatch(std::function<void(StopPredicate, RunningReporter, StartFailureReporter)> body,
                  std::wstring& error) override;
    // 仅供单测: 注入 SCM 状态上报替身, 执行与生产 dispatch 完全相同的 service_main 流程。
    bool dispatch_with_ops(
        std::function<void(StopPredicate, RunningReporter, StartFailureReporter)> body,
        std::wstring& error, const ServiceControlOps& ops);

    // 安装目录(系统 Program Files\global-traffic-monitor-cpp\), 忽略用户环境变量, 供 --probe 输出。
    static std::wstring install_dir();

private:
    std::wstring name_;
};

// 只读探测: 查询 ETW 会话是否存在(ControlTraceW QUERY, 不提权、不停会话)。
int query_etw_session_exists(const std::wstring& session_name, bool& exists);

// 只读探测: 当前进程是否已提升(管理员令牌)。
bool is_process_elevated();

}  // namespace gtm::collector
