#pragma once

#include <atomic>
#include <functional>
#include <memory>
#include <string>

#include "auto_qb/contracts/config_views.hpp"
#include "traffic_agent_runtime.hpp"
#include "web_routes.hpp"

namespace auto_qb::app {

// 期望订阅态纯函数(对齐 Python TrafficMonitorSubscriber._desired):
// 来源开启 + provider 属 global_traffic_monitor* + web.enabled + WEB 凭证非空。
// 抽成纯函数便于四条件真假组合单测。
bool traffic_desired(const contracts::ConfigView& cfg);

// 测试接缝端口(对齐 Python TrafficMonitorSubscriber.request_relaunch 的守卫口径):
// 只有「期望订阅态成立」且「订阅线程存活」时才促一轮重跑; 任一不满足 -> false,
// 路由层诚实 409 relaunch_conflict, 不伪造 accepted。
class LocalTrafficAgentPort final : public TrafficAgentPort {
public:
    using Predicate = std::function<bool()>;

    explicit LocalTrafficAgentPort(Predicate desired = {}, Predicate alive = {});

    bool request_relaunch() override;

private:
    Predicate desired_;
    Predicate alive_;
};

// G2 生产真实端口: 装配 TrafficSourceAgent 状态机。HTTP 线程(request_relaunch)只置 atomic
// 意图标志; 状态机迁移(清退避/ensure_running)只在主循环任务线线程(ensure_running)发生。
class RealTrafficAgentPort final : public TrafficAgentPort {
public:
    RealTrafficAgentPort(std::function<contracts::ConfigView()> load_config,
                         AgentClock clock = {}, AgentProbe probe = {}, AgentResolver resolver = {},
                         AgentLauncher launcher = {}, AgentFetch fetch = {});

    bool request_relaunch() override;
    std::optional<BridgeEndpoint> ensure_running(const contracts::ConfigView& cfg, bool force = false) override;
    bool relaunch_pending() const override;
    contracts::WebJson status(const contracts::ConfigView& cfg) const override;
    std::optional<contracts::WebJson> fetch_last_spike() override;
    std::pair<bool, std::optional<contracts::WebJson>> fetch_last_spike_reachable() override;

    // 任务线消费待促意图标志(取出并清位); 泵节拍绕过节流用。
    bool consume_relaunch();

private:
    std::function<contracts::ConfigView()> load_config_;
    std::unique_ptr<TrafficSourceAgent> agent_;
    std::atomic<bool> relaunch_requested_{false};
};

}  // namespace auto_qb::app
