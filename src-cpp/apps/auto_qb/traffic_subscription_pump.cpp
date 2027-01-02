#include "traffic_subscription_pump.hpp"

#include <algorithm>
#include <chrono>
#include <cctype>
#include <cmath>
#include <string>
#include <system_error>
#include <vector>

#include "auto_qb/platform/http_client.hpp"

namespace auto_qb::app {

namespace {

constexpr double kDefaultHeartbeatS = 60.0;   // _DEFAULT_HEARTBEAT_S
constexpr double kNotReadyPollS = 3.0;        // _NOT_READY_POLL_S
constexpr double kToolTimeoutS = 5.0;         // _TOOL_TIMEOUT_S
constexpr const char* kNotifyPath = "/api/traffic/monitor/notify";

bool is_tool_provider(const std::string& p) {
    return p == "global_traffic_monitor" || p == "global_traffic_monitor_cpp";
}

std::string error_text(const contracts::WebJson& payload, int code) {
    if (!payload.is_object()) {
        if (payload.is_null() || (payload.is_string() && payload.get<std::string>().empty()))
            return "工具返回 " + std::to_string(code);
        return payload.dump();
    }
    if (payload.contains("errors") && payload.at("errors").is_array() && !payload.at("errors").empty()) {
        std::vector<std::string> parts;
        for (const auto& item : payload.at("errors"))
            parts.push_back(item.is_string() ? item.get<std::string>() : item.dump());
        std::string out;
        for (size_t i = 0; i < parts.size(); ++i) {
            if (i) out += "; ";
            out += parts[i];
        }
        return out;
    }
    if (payload.contains("error") && payload.at("error").is_string() &&
        !payload.at("error").get<std::string>().empty())
        return payload.at("error").get<std::string>();
    return "工具返回 " + std::to_string(code);
}

// 不可达人话(对齐 ToolUnreachable): `工具控制面不可达: <base_url><path> (<detail>)`; detail 空不带括号。
std::string unreachable_msg(const std::string& base_url, const std::string& path, const std::string& detail) {
    std::string out = "工具控制面不可达: " + base_url + path;
    if (!detail.empty()) out += " (" + detail + ")";
    return out;
}

double heartbeat_interval(const contracts::WebJson& resp) {
    if (!resp.is_object() || !resp.contains("heartbeat_interval_s")) return kDefaultHeartbeatS;
    const auto& v = resp.at("heartbeat_interval_s");
    double value = kDefaultHeartbeatS;
    try {
        if (v.is_number_integer()) value = static_cast<double>(v.get<std::int64_t>());
        else if (v.is_number_unsigned()) value = static_cast<double>(v.get<std::uint64_t>());
        else if (v.is_number_float()) value = v.get<double>();
        else return kDefaultHeartbeatS;
    } catch (...) {
        return kDefaultHeartbeatS;
    }
    return value > 1.0 ? value : kDefaultHeartbeatS;
}

}  // namespace

TrafficSubscriptionPump::TrafficSubscriptionPump(PumpEnsure ensure, PumpTakeRelaunch take_relaunch,
                                                 PumpCall call, PumpReadToken read_token, PumpClock clock)
    : ensure_(std::move(ensure)),
      take_relaunch_(std::move(take_relaunch)),
      call_(std::move(call)),
      read_token_(std::move(read_token)),
      clock_(std::move(clock)) {
    if (!clock_) clock_ = [] {
        const auto now = std::chrono::steady_clock::now();
        return std::chrono::duration<double>(now.time_since_epoch()).count();
    };
}

std::pair<bool, std::string> TrafficSubscriptionPump::desired(const contracts::ConfigView& cfg) {
    if (!cfg.traffic_source.enabled)
        return {false, "流量来源已关闭(traffic_source.enabled=false): 已停止取数与订阅"};
    if (!is_tool_provider(cfg.traffic_source.provider))
        return {false, "当前流量来源不是全局流量监视器(traffic_source.provider != "
                        "global_traffic_monitor / global_traffic_monitor_cpp)"};
    if (!cfg.web.enabled) return {false, "WEB UI 未启用(通知端点不存在)"};
    if (cfg.web.token.empty()) return {false, "WEB 访问密钥未就绪"};
    return {true, ""};
}

std::string TrafficSubscriptionPump::credential(const contracts::ConfigView& cfg) {
    return cfg.web.token;
}

std::string TrafficSubscriptionPump::notify_endpoint(const contracts::ConfigView& cfg) const {
    return "http://127.0.0.1:" + std::to_string(cfg.web.port) + kNotifyPath;
}

std::tuple<std::string, std::string, std::string> TrafficSubscriptionPump::reg_key_now(
    const BridgeEndpoint& ep, const contracts::ConfigView& cfg) const {
    return {ep.base_url, notify_endpoint(cfg), credential(cfg)};
}

bool TrafficSubscriptionPump::due(double now) const {
    if (last_run_ < 0.0) return true;
    return now - last_run_ >= wait_s_;
}

bool TrafficSubscriptionPump::tick(const contracts::ConfigView& cfg, bool once) {
    if (once) return false;  // --once 无事件循环: 不投递订阅轮次。
    const double now = clock_();
    const auto [want, why] = desired(cfg);
    bool force = false;
    if (take_relaunch_) force = take_relaunch_();
    // 期望态复判很便宜: 不受心跳节流挡住, 每拍先复判 desired(对齐 _pass 首步)。
    if (!want || !force) {
        if (!want) {
            last_run_ = now;
            return pass(cfg, force);
        }
        if (!due(now)) return true;  // 节流: 未到节拍本轮不发控制面请求。
    }
    last_run_ = now;
    return pass(cfg, force);
}

bool TrafficSubscriptionPump::pass(const contracts::ConfigView& cfg, bool force) {
    const auto [want, why] = desired(cfg);
    if (!want) {
        wait_s_ = kDefaultHeartbeatS;
        unregister(why);
        return false;
    }
    const auto ep = ensure_(cfg, force);
    if (!ep) {
        wait_s_ = kNotReadyPollS;  // 未就绪短轮询, 本轮不发控制面请求。
        return true;
    }
    const auto now_key = reg_key_now(*ep, cfg);
    if (!sub_id_.empty() && reg_key_.has_value() && *reg_key_ == now_key) {
        if (heartbeat(*ep)) {
            wait_s_ = heartbeat_s_;
            return true;
        }
        // 心跳判定注册在工具侧已失效 -> 清本地登记, 走注销(此时 sub_id 已空, 不发 /unsubscribe)后重注册。
        sub_id_.clear();
        reg_key_.reset();
    }
    unregister("重新注册");
    register_sub(*ep, cfg);
    wait_s_ = heartbeat_s_;
    return true;
}

void TrafficSubscriptionPump::register_sub(const BridgeEndpoint& ep, const contracts::ConfigView& cfg) {
    const std::string tool_key = read_token_ ? read_token_(ep.token_path) : std::string();
    if (tool_key.empty()) {
        note_error("工具密钥文件不存在或为空: " + ep.token_path + "(工具刚拉起还没写出密钥?)");
        return;
    }
    const contracts::WebJson payload{{"endpoint", notify_endpoint(cfg)}, {"token", credential(cfg)}};
    const PumpCallResult resp = call_(ep.base_url, "POST", "/subscribe", tool_key, payload);
    if (!resp.reachable) {
        note_error("注册订阅失败: " + unreachable_msg(ep.base_url, "/subscribe", resp.error));
        return;
    }
    if (resp.status != 200) {
        note_error("注册订阅被拒: 工具返回 " + std::to_string(resp.status) + ": " +
                   error_text(resp.body, resp.status));
        return;
    }
    std::string id;
    if (resp.body.is_object() && resp.body.contains("id")) {
        const auto& idv = resp.body.at("id");
        if (idv.is_string()) id = idv.get<std::string>();
        else if (idv.is_number_integer()) {
            const auto n = idv.get<std::int64_t>();
            if (n != 0) id = std::to_string(n);
        } else if (idv.is_number_unsigned()) {
            const auto n = idv.get<std::uint64_t>();
            if (n != 0) id = std::to_string(n);
        } else if (idv.is_number_float()) {
            const auto n = idv.get<double>();
            if (n != 0.0) id = std::to_string(n);
        }
        // 布尔不算数字; 整数/浮点 0(0.0) 视为缺 id(对齐 str(resp.get("id") or ""))。
    }
    if (id.empty()) {
        note_error("注册订阅响应缺 id: " + resp.body.dump());
        return;
    }
    sub_id_ = id;
    reg_key_ = reg_key_now(ep, cfg);
    reg_tool_ = std::make_tuple(ep.base_url, ep.token_path);
    heartbeat_s_ = heartbeat_interval(resp.body);
    clear_error();
}

bool TrafficSubscriptionPump::heartbeat(const BridgeEndpoint& ep) {
    const std::string tool_key = read_token_ ? read_token_(ep.token_path) : std::string();
    if (tool_key.empty()) {
        note_error("工具密钥文件不存在或为空: " + ep.token_path + "(心跳跳过)");
        return true;
    }
    const PumpCallResult resp =
        call_(ep.base_url, "POST", "/heartbeat", tool_key, contracts::WebJson{{"id", sub_id_}});
    if (!resp.reachable) {
        // 工具不可达不算失效: 租约兜底, 订阅仍可能有效。
        note_error("心跳失败(工具不可达, 订阅由租约兜底): " +
                   unreachable_msg(ep.base_url, "/heartbeat", resp.error));
        return true;
    }
    if (resp.status == 200) {
        clear_error();
        return true;
    }
    if (resp.status == 404) return false;  // 未知 id -> 调用方重注册。
    note_error("心跳被拒: 工具返回 " + std::to_string(resp.status) + ": " +
               error_text(resp.body, resp.status));
    return true;
}

void TrafficSubscriptionPump::unregister(const std::string& reason) {
    const std::string sub_id = sub_id_;
    const auto reg_tool = reg_tool_;
    sub_id_.clear();
    reg_key_.reset();
    reg_tool_.reset();
    if (sub_id.empty()) return;
    if (!reg_tool.has_value()) return;  // 纯防御: sub_id 与 reg_tool 同生同灭。
    const auto [base_url, token_path] = *reg_tool;
    const std::string tool_key = read_token_ ? read_token_(token_path) : std::string();
    if (tool_key.empty()) return;  // 密钥不可读: 租约兜底。
    const PumpCallResult resp =
        call_(base_url, "POST", "/unsubscribe", tool_key, contracts::WebJson{{"id", sub_id}});
    // 200/404 都算已注销; 不可达/其余只记 info, 不影响本地收线状态。
    (void)reason;
    (void)resp;
}

void TrafficSubscriptionPump::note_error(const std::string& msg) {
    last_error_ = msg;  // 节流: 同一原因只在快照/日志层去重; 状态层只记最新原因。
}

void TrafficSubscriptionPump::clear_error() {
    last_error_.clear();
}

TrafficSubscriptionPump::Snapshot TrafficSubscriptionPump::snapshot() const {
    Snapshot s;
    s.registered = !sub_id_.empty();
    s.sub_id = sub_id_;
    s.reg_key_present = reg_key_.has_value();
    s.heartbeat_s = heartbeat_s_;
    s.wait_s = wait_s_;
    s.last_error = last_error_;
    return s;
}

PumpCall TrafficSubscriptionPump::default_call() {
    return [](const std::string& base_url, const std::string& method, const std::string& path,
              const std::string& tool_key, const contracts::WebJson& payload) -> PumpCallResult {
        PumpCallResult out;
        try {
            platform::HttpClient client(base_url);
            std::map<std::string, std::string> headers{
                {"Authorization", "Bearer " + tool_key}, {"Content-Type", "application/json"}};
            const std::string body = payload.is_null() ? std::string() : payload.dump();
            const auto resp = client.request(method, path, body, headers, 3,
                                             static_cast<int>(kToolTimeoutS), static_cast<int>(kToolTimeoutS));
            if (!resp.error.empty() || resp.status == 0) {
                // 网络层失败 -> 不可达; 保留底层原因供人话串。
                out.error = resp.error.empty() ? "连接失败或超时" : resp.error;
                return out;
            }
            if (resp.body.size() > kMaxBridgeResponseBytes) {
                out.error = "工具响应体超限";  // 与 probe/fetch 同 1MiB 口径, 不整包解析。
                return out;
            }
            out.reachable = true;
            out.status = resp.status;
            try {
                out.body = resp.body.empty() ? contracts::WebJson::object() : contracts::WebJson::parse(resp.body);
            } catch (...) {
                out.reachable = false;  // 非 JSON 归不可达(对齐 call_tool ToolUnreachable)。
                out.error = "响应体非 JSON";
            }
        } catch (const std::exception& e) {
            out.error = e.what();
        } catch (...) {
            out.error = "未知网络错误";
        }
        return out;
    };
}

}  // namespace auto_qb::app
