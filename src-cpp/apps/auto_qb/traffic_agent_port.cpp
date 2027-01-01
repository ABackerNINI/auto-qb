#include "traffic_agent_port.hpp"

#include <chrono>

namespace auto_qb::app {

namespace {
bool is_tool_provider(const std::string& p) {
    return p == "global_traffic_monitor" || p == "global_traffic_monitor_cpp";
}

double steady_seconds() {
    const auto now = std::chrono::steady_clock::now();
    return std::chrono::duration<double>(now.time_since_epoch()).count();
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

// ---------------- 生产真实端口 ----------------

RealTrafficAgentPort::RealTrafficAgentPort(std::function<contracts::ConfigView()> load_config,
                                           AgentClock clock, AgentProbe probe, AgentResolver resolver,
                                           AgentLauncher launcher, AgentFetch fetch)
    : load_config_(std::move(load_config)) {
    if (!clock) clock = steady_seconds;
    if (!probe) probe = [](const std::string& provider) { return probe_endpoint(provider, 10.0); };
    if (!resolver) resolver = [](const contracts::TrafficSourceConfigView& view, bool cpp) {
        return resolve_launch_target(view, cpp);
    };
    if (!launcher) launcher = [](const LaunchTarget& target) { launch_detached(target); };
    if (!fetch) {
        fetch = [load_config = load_config_]() {
            const auto cfg = load_config();
            return fetch_last_spike_impl(cfg.traffic_source.provider, 3.0);
        };
    }
    agent_ = std::make_unique<TrafficSourceAgent>(
        std::move(clock), std::move(probe), std::move(resolver), std::move(launcher), std::move(fetch));
}

bool RealTrafficAgentPort::request_relaunch() {
    if (!load_config_) return false;
    const auto cfg = load_config_();
    if (!traffic_desired(cfg)) return false;  // desired 假 -> 路由诚实 409
    relaunch_requested_.store(true);         // HTTP 线程只置意图标志
    return true;
}

void RealTrafficAgentPort::ensure_running(const contracts::ConfigView& cfg) {
    // 与 request_relaunch 同闸门: 非期望态直接返回, 不探活/不解析/不拉起。
    if (!traffic_desired(cfg)) return;
    if (relaunch_requested_.exchange(false)) agent_->request_relaunch();  // 单写者线程清退避
    agent_->ensure_running(cfg, cfg.traffic_source.enabled);
}

contracts::WebJson RealTrafficAgentPort::status(const contracts::ConfigView& cfg) const {
    return agent_->status(cfg);
}

std::optional<contracts::WebJson> RealTrafficAgentPort::fetch_last_spike() {
    return agent_->fetch_last_spike();
}

}  // namespace auto_qb::app
