// Windows 服务管理器适配: 安装/卸载/启停/状态与 StartServiceCtrlDispatcherW。
#pragma once

#include <string>

#include "gtm/platform.hpp"

namespace gtm::collector {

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
