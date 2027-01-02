#pragma once

#include <functional>
#include <optional>
#include <string>
#include <tuple>

#include "auto_qb/contracts/config_views.hpp"
#include "web_tool_bridge.hpp"

namespace auto_qb::app {

// 订阅泵控制面调用结果(对齐 tool_client.call_tool): 网络层失败/非 JSON -> reachable=false。
struct PumpCallResult {
    bool reachable = false;
    int status = 0;
    std::string error;  // 网络层原因(不可达/超限/非 JSON), 对齐 ToolUnreachable detail
    contracts::WebJson body;  // 非 JSON -> null
};

// 全注入接缝(测试替换; 生产走真实现):
//   ensure: 保活一轮, 返回可达端点或 nullopt(未就绪); force 为泵唯一消费的待促意图(不再二次消费)。
//   take_relaunch: 取出并清位待促 force 标志(对齐 _force_relaunch exchange 语义)。
//   call: 控制面 HTTP(base_url, method, path, tool_key, payload)。
//   read_token: 读密钥文件(去空白, 缺/失败="")。
//   clock: 单调秒数。
using PumpEnsure = std::function<std::optional<BridgeEndpoint>(const contracts::ConfigView&, bool force)>;
using PumpTakeRelaunch = std::function<bool()>;
using PumpCall = std::function<PumpCallResult(const std::string& base_url, const std::string& method,
                                              const std::string& path, const std::string& tool_key,
                                              const contracts::WebJson& payload)>;
using PumpReadToken = std::function<std::string(const std::string& path)>;
using PumpClock = std::function<double()>;

// 对齐 Python TrafficMonitorSubscriber(tool_client.py:134-483)的订阅生命周期状态机。
// 单写者: 只在主循环任务线线程 tick; HTTP 线程经端口置 relaunch 意图, 不直接碰泵状态。
// 状态: sub_id / 注册键(工具基地址, 回调 endpoint, 回调凭证) / 注册寻址(旧基地址, 旧密钥路径) /
// 心跳周期 / 本轮后等待节拍 / 最近失败原因。时钟与全部 I/O 可注入, 便于纯逻辑单测。
class TrafficSubscriptionPump {
public:
    struct Snapshot {
        bool registered = false;
        std::string sub_id;
        bool reg_key_present = false;
        double heartbeat_s = 60.0;
        double wait_s = 60.0;
        std::string last_error;
    };

    TrafficSubscriptionPump(PumpEnsure ensure, PumpTakeRelaunch take_relaunch, PumpCall call,
                            PumpReadToken read_token, PumpClock clock = {});

    // 一轮收敛(对齐 _pass): 期望态假 -> 注销收线; 未就绪 -> 短轮询; 已注册且键未变 -> 心跳;
    // 其余 -> 注销再注册。返回是否继续订阅(false = 期望态为假, 已注销, 该收线)。
    // once=true(无事件循环)不投递, 直接返回 false。
    bool tick(const contracts::ConfigView& cfg, bool once);

    // 只读快照(测试断言/状态区)。
    Snapshot snapshot() const;

    // 期望态判定(对齐 _desired): 返回 (是否应订阅, 不订阅原因文案)。
    static std::pair<bool, std::string> desired(const contracts::ConfigView& cfg);

    // 生产默认控制面调用: platform::HttpClient, Bearer + application/json; 超时/非 JSON 归不可达。
    static PumpCall default_call();

private:
    bool due(double now) const;
    std::string notify_endpoint(const contracts::ConfigView& cfg) const;
    static std::string credential(const contracts::ConfigView& cfg);
    std::tuple<std::string, std::string, std::string> reg_key_now(const BridgeEndpoint& ep,
                                                                   const contracts::ConfigView& cfg) const;

    bool pass(const contracts::ConfigView& cfg, bool force);
    void register_sub(const BridgeEndpoint& ep, const contracts::ConfigView& cfg);
    bool heartbeat(const BridgeEndpoint& ep);
    void unregister(const std::string& reason);
    void note_error(const std::string& msg);
    void clear_error();

    const PumpEnsure ensure_;
    const PumpTakeRelaunch take_relaunch_;
    const PumpCall call_;
    const PumpReadToken read_token_;
    PumpClock clock_;

    std::string sub_id_;
    std::optional<std::tuple<std::string, std::string, std::string>> reg_key_;
    std::optional<std::tuple<std::string, std::string>> reg_tool_;
    double heartbeat_s_ = 60.0;
    double wait_s_ = 60.0;
    std::string last_error_;
    double last_run_ = -1.0;
};

}  // namespace auto_qb::app
