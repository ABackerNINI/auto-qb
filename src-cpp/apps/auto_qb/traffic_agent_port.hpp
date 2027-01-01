#pragma once

#include <functional>
#include <string>

#include "auto_qb/contracts/config_views.hpp"
#include "web_routes.hpp"

namespace auto_qb::app {

// 期望订阅态纯函数(对齐 Python TrafficMonitorSubscriber._desired):
// 来源开启 + provider 属 global_traffic_monitor* + web.enabled + WEB 凭证非空。
// 抽成纯函数便于四条件真假组合单测。
bool traffic_desired(const contracts::ConfigView& cfg);

// 真实 relaunch 端口(对齐 Python TrafficMonitorSubscriber.request_relaunch 的守卫口径):
// 只有「期望订阅态成立」且「订阅线程存活」时才促一轮重跑; 任一不满足 -> false,
// 路由层诚实 409 relaunch_conflict, 不伪造 accepted。
//
// C++ 本构建无 gtm 订阅线程(探活/拉起/心跳/注销全在 Python agent), 生产装配的
// alive 谓词恒 false; desired 谓词由装配方按 live 配置注入。
class LocalTrafficAgentPort final : public TrafficAgentPort {
public:
    using Predicate = std::function<bool()>;

    explicit LocalTrafficAgentPort(Predicate desired = {}, Predicate alive = {});

    bool request_relaunch() override;

private:
    Predicate desired_;
    Predicate alive_;
};

}  // namespace auto_qb::app
