#include "traffic_agent_port.hpp"

namespace auto_qb::app {

namespace {
bool is_tool_provider(const std::string& p) {
    return p == "global_traffic_monitor" || p == "global_traffic_monitor_cpp";
}
}  // namespace

bool traffic_desired(const contracts::ConfigView& cfg) {
    return cfg.traffic_source.enabled &&
           is_tool_provider(cfg.traffic_source.provider) &&
           cfg.web.enabled &&
           !cfg.web.token.empty();
}

LocalTrafficAgentPort::LocalTrafficAgentPort(Predicate desired, Predicate alive)
    : desired_(std::move(desired)), alive_(std::move(alive)) {}

bool LocalTrafficAgentPort::request_relaunch() {
    const bool desired = !desired_ || desired_();
    const bool alive = !alive_ || alive_();
    return desired && alive;
}

}  // namespace auto_qb::app
