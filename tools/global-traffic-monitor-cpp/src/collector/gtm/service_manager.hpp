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

class ServiceManager final : public IServiceManager {
public:
    explicit ServiceManager(std::wstring name = std::wstring(kServiceName));
    ~ServiceManager() override = default;

    [[nodiscard]] ServiceInfo status() const override;
    bool install(bool local_system, std::wstring& error) override;
    bool uninstall(std::wstring& error) override;
    bool start(std::wstring& error) override;
    bool stop(std::wstring& error) override;
    bool dispatch(std::function<void(StopPredicate)> body, std::wstring& error) override;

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
