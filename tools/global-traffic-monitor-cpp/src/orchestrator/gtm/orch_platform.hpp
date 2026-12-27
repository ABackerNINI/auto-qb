// 编排层平台依赖注入面(网卡读数、管道、HTTP、注册表、锁、时钟、采集服务动作、推送、日志)。
// 真实实现全在 src/orchestrator/*.cpp, 平台代码不进 src/common 覆盖率分母。
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <string>
#include <vector>

#include <nlohmann/json.hpp>

#include "gtm/config.hpp"
#include "gtm/ip_address.hpp"
#include "gtm/sampler.hpp"

namespace gtm::collector {
class IPipeClient;
}

namespace gtm::orch {

inline constexpr wchar_t kPointerDirName[] = L"global-traffic-monitor-cpp";
inline constexpr wchar_t kEndpointFileName[] = L"endpoint.json";
inline constexpr wchar_t kInstanceLockFileName[] = L"instance.lock";
inline constexpr wchar_t kAutostartValueName[] = L"global-traffic-monitor-cpp";
inline constexpr wchar_t kRunKeyPath[] = L"Software\\Microsoft\\Windows\\CurrentVersion\\Run";
inline constexpr std::size_t kAutostartCommandMax = 260;
inline constexpr int kEndpointSchema = 1;

struct OrchestratorPaths {
    std::wstring data_dir;
    std::wstring pointer_dir;
    std::wstring endpoint_file;
    std::wstring lock_file;
    std::wstring log_file;
    std::wstring exe_path;
};

struct NicReadResult {
    std::map<std::string, NicCounter> counters;
    bool ok = true;
    std::string error;
};

struct OnLinkResult {
    std::vector<Cidr> prefixes;          // 按 P2 阈值过滤后的直连前缀
    std::vector<Cidr> ignored_short;     // 诊断
    std::vector<std::string> ignored_invalid;  // 前缀长度越界等文本诊断(不构造非法 Cidr)
    std::size_t unicast_address_count = 0;
    int status = 0;  // Win32 错误码
};

class INicCounters {
public:
    virtual ~INicCounters() = default;
    // GetIfTable2 整表单次读 + AdapterFilter(include -> exclude -> 排除回环与 down)
    virtual NicReadResult read(const Config& config) = 0;
    // GetAdaptersAddresses 全部单播地址汇总 + P2 最短前缀阈值
    virtual OnLinkResult on_link_prefixes(const Config& config) = 0;
};

class IRegistry {
public:
    virtual ~IRegistry() = default;
    virtual bool is_registered(std::wstring& error) const = 0;
    virtual bool write(const std::wstring& command, std::wstring& error) = 0;
    virtual bool remove(std::wstring& error) = 0;
};

class IInstanceLock {
public:
    virtual ~IInstanceLock() = default;
    virtual bool acquire(std::string& error) = 0;
    virtual void release() = 0;
};

struct CollectorRuntimeStatus {
    bool installed = false;
    bool running = false;
    std::string version;
    std::uint32_t protocol_version = 0;
    std::uint64_t events_lost = 0;
    std::uint64_t parse_failures = 0;
    std::string last_action;
    std::string last_action_result;
    std::string last_action_error;
    std::string last_error;
};

class ICollectorActions {
public:
    virtual ~ICollectorActions() = default;
    [[nodiscard]] virtual CollectorRuntimeStatus status() const = 0;
    // 提权前信任门禁: 仅当源位于受保护系统目录且匹配构建期固定期望哈希时返回期望 SHA-256, 否则空串。
    [[nodiscard]] virtual std::string exe_sha256() const = 0;
    virtual bool install(std::string& error) = 0;
    virtual bool upgrade(std::string& error) = 0;
    virtual bool uninstall(std::string& error) = 0;
    // 提权前门禁失败时记录动作结果, 保证 GET /status 能轮询到失败原因。
    virtual void record_action_failure(const std::string& action, const std::string& error) = 0;
};

class IPusher {
public:
    virtual ~IPusher() = default;
    virtual bool push(const std::string& endpoint, const std::string& token,
                      const nlohmann::json& event, double timeout_s, std::string& error) = 0;
};

class ILogger {
public:
    virtual ~ILogger() = default;
    virtual void log(const std::string& level, const std::string& message) = 0;
};

// Win32 真实实现工厂(平台代码, 不进覆盖率分母)。
[[nodiscard]] OrchestratorPaths resolve_paths(const std::wstring& data_dir_override = {});
[[nodiscard]] std::unique_ptr<INicCounters> make_nic_counters();
[[nodiscard]] std::unique_ptr<IRegistry> make_autostart_registry();
[[nodiscard]] std::unique_ptr<IInstanceLock> make_instance_lock(std::wstring path);
[[nodiscard]] std::unique_ptr<ICollectorActions> make_collector_actions(std::wstring exe_dir);
// 提权前采集服务源目录信任门禁(供单测以真实 Win32 文件系统逐分支验证)。
[[nodiscard]] std::string verify_collector_source_trusted(
    const std::wstring& source_dir, const std::vector<std::wstring>& trusted_dirs,
    const std::string& expected_sha256, std::string& error);
[[nodiscard]] std::unique_ptr<IPusher> make_http_pusher();
[[nodiscard]] std::unique_ptr<ILogger> make_file_logger(std::wstring path);

// 32 字节加密随机 -> URL-safe base64(无填充), 供控制面 token 与订阅 id 使用。
[[nodiscard]] std::string generate_control_token();
// 可注入随机源(rng 返回 false 时 fail-fast 返回空串), 供单测覆盖 RNG 失败路径。
[[nodiscard]] std::string generate_control_token_with_rng(
    const std::function<bool(unsigned char*, std::size_t)>& rng);

// 严格拆解 http(s)://host[:port][/path], 端口必须是 1-65535 的十进制数字。
[[nodiscard]] bool parse_http_endpoint(const std::string& endpoint, bool& https,
                                       std::string& host, int& port, std::string& path,
                                       std::string& error);

// 非拥有依赖集合: 生命周期由生产入口或测试夹具持有。
struct OrchestratorDeps {
    INicCounters* nic = nullptr;
    gtm::collector::IPipeClient* pipe = nullptr;
    IRegistry* registry = nullptr;
    IInstanceLock* lock = nullptr;
    ICollectorActions* collector_actions = nullptr;
    IPusher* pusher = nullptr;
    ILogger* logger = nullptr;
    Clock clock{};
    std::function<std::string()> token_generator{};
    // D13/D19: 本次拉起是否携带 --autostart 意图(自启项自己那条 run --data-dir 不带)。
    bool autostart_intent = true;
};

}  // namespace gtm::orch
