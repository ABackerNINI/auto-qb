// 平台依赖的接口面(ETW / 管道 / 网卡前缀 / 服务管理器), 供真实适配与单测替身注入。
// 真实实现全在 src/collector/*.cpp, 不计入 src/common 覆盖率分母。
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <vector>

#include "gtm/events.hpp"
#include "gtm/ip_address.hpp"
#include "gtm/pipe_protocol.hpp"

namespace gtm::collector {

using StopPredicate = std::function<bool()>;  // 返回 true 表示请求停止
using RunningReporter = std::function<bool()>;  // body 就绪后上报 SERVICE_RUNNING, false 表示上报失败
using StartFailureReporter =
    std::function<void(std::uint32_t)>;  // body 启动失败时写入 SERVICE_STATUS.dwWin32ExitCode
using FrameHandler = std::function<std::vector<std::uint8_t>(const Frame&)>;
using ErrorReporter = std::function<void(const std::string&)>;

struct SessionStatus {
    bool exists = false;
    std::uint32_t events_lost = 0;
    std::uint32_t buffers_lost = 0;
    int query_status = 0;  // Win32 错误码; 0 = ERROR_SUCCESS, 1168 = ERROR_WMI_INSTANCE_NOT_FOUND
};

class IEtwSession {
public:
    virtual ~IEtwSession() = default;
    virtual bool start() = 0;                       // 查重名会话 -> 配置 -> 打开, 返回是否成功
    virtual void stop() = 0;
    virtual void process() = 0;                     // 阻塞消费事件
    [[nodiscard]] virtual Accumulator& accumulator() noexcept = 0;
    [[nodiscard]] virtual SessionStatus query_status() const = 0;
    [[nodiscard]] virtual std::string last_error() const = 0;
};

struct AdapterPrefixReport {
    std::vector<Cidr> prefixes;       // 全部单播地址汇总后按 P2 阈值过滤
    std::vector<Cidr> ignored_short;  // 被阈值忽略的前缀(诊断)
    std::size_t unicast_address_count = 0;
    int status = 0;  // Win32 错误码
};

class IAdapterPrefixes {
public:
    virtual ~IAdapterPrefixes() = default;
    virtual AdapterPrefixReport read() = 0;
};

class IPipeServer {
public:
    virtual ~IPipeServer() = default;
    // 阻塞处理一个连接; 返回 false 表示收到停止信号或不可恢复错误。
    virtual bool serve_one(FrameHandler handler, ErrorReporter on_error, StopPredicate should_stop) = 0;
    virtual void cancel() = 0;
};

class IPipeClient {
public:
    virtual ~IPipeClient() = default;
    virtual bool request_snapshot(Snapshot& out, std::string& error) = 0;
    // 启动与配置变更时下发内网表(用户 lan_prefixes / not_lan_prefixes)。
    virtual bool set_lan_table(const LanTablePayload& table, std::string& error) = 0;
};

struct ServiceInfo {
    bool installed = false;
    bool running = false;
    std::wstring account;
    std::wstring image_path;
    std::wstring last_error;
};

class IServiceManager {
public:
    virtual ~IServiceManager() = default;
    [[nodiscard]] virtual ServiceInfo status() const = 0;
    virtual bool install(bool local_system, std::wstring& error) = 0;
    virtual bool uninstall(std::wstring& error) = 0;
    virtual bool start(std::wstring& error) = 0;
    virtual bool stop(std::wstring& error) = 0;
    // 真实实现调用 StartServiceCtrlDispatcherW; 替身可直接执行 body。
    // body 收到 RunningReporter(仅采集就绪后上报 SERVICE_RUNNING)与
    // StartFailureReporter(启动失败时写入 SERVICE_STATUS.dwWin32ExitCode)。
    virtual bool dispatch(std::function<void(StopPredicate, RunningReporter, StartFailureReporter)>
                              body,
                          std::wstring& error) = 0;
};

// 非拥有依赖集合: 生命周期由调用方(生产入口或测试夹具)持有。
struct CollectorDeps {
    IEtwSession* etw = nullptr;
    IAdapterPrefixes* adapters = nullptr;
    IPipeServer* pipe = nullptr;
    IPipeClient* pipe_client = nullptr;
    IServiceManager* service = nullptr;
};

}  // namespace gtm::collector
