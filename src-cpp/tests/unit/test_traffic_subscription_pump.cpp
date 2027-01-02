#include "test_framework.hpp"

#include <cstdint>
#include <optional>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "traffic_subscription_pump.hpp"
#include "web_tool_bridge.hpp"

namespace {
using Json = auto_qb::contracts::WebJson;
namespace app = auto_qb::app;
namespace contracts = auto_qb::contracts;

contracts::ConfigView make_cfg(const std::string& provider, const std::string& token = "web-secret") {
    contracts::ConfigView c;
    c.traffic_source.enabled = true;
    c.traffic_source.provider = provider;
    c.web.enabled = true;
    c.web.port = 8080;
    c.web.token = token;
    return c;
}

app::BridgeEndpoint ep_at(const std::string& base_url) {
    app::BridgeEndpoint ep;
    ep.base_url = base_url;
    ep.token = "tool-secret";
    ep.token_path = "/data/monitor.token";
    ep.data_dir = "/data";
    ep.version = "1.2.3";
    ep.pid = 4242;
    return ep;
}

Json body_id(const std::string& id) {
    Json b;
    b["id"] = id;
    return b;
}

struct CallRec {
    std::string base_url;
    std::string method;
    std::string path;
    std::string tool_key;
    Json payload;
};

struct PumpHarness {
    double now = 0.0;
    bool force = false;
    bool last_force = false;
    std::optional<app::BridgeEndpoint> ensure_ep;
    int ensure_calls = 0;
    std::string token = "tool-secret";
    std::vector<CallRec> calls;
    std::vector<app::PumpCallResult> scripted;
    size_t script_idx = 0;

    app::TrafficSubscriptionPump build() {
        auto ensure = [&](const contracts::ConfigView&, bool f) -> std::optional<app::BridgeEndpoint> {
            ++ensure_calls;
            last_force = f;
            return ensure_ep;
        };
        auto take = [&]() {
            last_force = false;
            const bool f = force;
            force = false;
            return f;
        };
        auto call = [&](const std::string& base_url, const std::string& method, const std::string& path,
                        const std::string& tool_key, const Json& payload) -> app::PumpCallResult {
            calls.push_back({base_url, method, path, tool_key, payload});
            if (path == "/unsubscribe") {  // 注销结果不占脚本队列。
                app::PumpCallResult r; r.reachable = true; r.status = 200; return r;
            }
            if (script_idx < scripted.size()) return scripted[script_idx++];
            return app::PumpCallResult{};
        };
        auto read_token = [&](const std::string&) { return token; };
        auto clock = [&]() { return now; };
        return app::TrafficSubscriptionPump(std::move(ensure), std::move(take), std::move(call),
                                            std::move(read_token), std::move(clock));
    }

    static app::PumpCallResult ok200(const Json& body) {
        app::PumpCallResult r;
        r.reachable = true;
        r.status = 200;
        r.body = body;
        return r;
    }
    static app::PumpCallResult resp(int status, const Json& body) {
        app::PumpCallResult r;
        r.reachable = true;
        r.status = status;
        r.body = body;
        return r;
    }
    static app::PumpCallResult unreachable(const std::string& detail = {}) {
        app::PumpCallResult r;
        r.error = detail;
        return r;
    }
};

void test_desired_four_states() {
    auto [want, why] = app::TrafficSubscriptionPump::desired(make_cfg("global_traffic_monitor"));
    CHECK(want);
    CHECK(why.empty());

    auto off = make_cfg("global_traffic_monitor");
    off.traffic_source.enabled = false;
    std::tie(want, why) = app::TrafficSubscriptionPump::desired(off);
    CHECK(!want);
    CHECK(why.find("流量来源已关闭") != std::string::npos);

    auto other = make_cfg("traffic_monitor");
    std::tie(want, why) = app::TrafficSubscriptionPump::desired(other);
    CHECK(!want);
    CHECK(why.find("不是全局") != std::string::npos);

    auto web_off = make_cfg("global_traffic_monitor");
    web_off.web.enabled = false;
    std::tie(want, why) = app::TrafficSubscriptionPump::desired(web_off);
    CHECK(!want);
    CHECK(why.find("WEB UI 未启用") != std::string::npos);

    auto no_token = make_cfg("global_traffic_monitor", "");
    std::tie(want, why) = app::TrafficSubscriptionPump::desired(no_token);
    CHECK(!want);
    CHECK(why.find("WEB 访问密钥") != std::string::npos);
}

void test_register_200_sets_state() {
    PumpHarness h;
    h.ensure_ep = ep_at("http://127.0.0.1:9123");
    h.scripted = {PumpHarness::ok200(Json{{"id", "sub-1"}, {"heartbeat_interval_s", 30}})};
    auto pump = h.build();
    CHECK(pump.tick(make_cfg("global_traffic_monitor"), false));
    const auto s = pump.snapshot();
    CHECK(s.registered);
    CHECK_EQ(s.sub_id, std::string("sub-1"));
    CHECK_EQ(s.heartbeat_s, 30.0);
    CHECK(s.last_error.empty());
    CHECK_EQ(h.calls.size(), std::size_t(1));
    const auto& c = h.calls.front();
    CHECK_EQ(c.method, std::string("POST"));
    CHECK_EQ(c.path, std::string("/subscribe"));
    CHECK_EQ(c.base_url, std::string("http://127.0.0.1:9123"));
    CHECK_EQ(c.tool_key, std::string("tool-secret"));
    CHECK_EQ(c.payload.value("endpoint", std::string()),
             std::string("http://127.0.0.1:8080/api/traffic/monitor/notify"));
    CHECK_EQ(c.payload.value("token", std::string()), std::string("web-secret"));
}

void test_heartbeat_interval_defaults() {
    auto check = [](const contracts::WebJson& body, double expect) {
        PumpHarness h;
        h.ensure_ep = ep_at("http://127.0.0.1:9123");
        h.scripted = {PumpHarness::ok200(body)};
        auto pump = h.build();
        pump.tick(make_cfg("global_traffic_monitor"), false);
        CHECK_EQ(pump.snapshot().heartbeat_s, expect);
    };
    Json b0; b0["id"] = "x"; check(b0, 60.0);
    Json b1; b1["id"] = "x"; b1["heartbeat_interval_s"] = "n/a"; check(b1, 60.0);
    Json b2; b2["id"] = "x"; b2["heartbeat_interval_s"] = 0.5; check(b2, 60.0);
    Json b3; b3["id"] = "x"; b3["heartbeat_interval_s"] = 30; check(b3, 30.0);
    Json b4; b4["id"] = "x"; b4["heartbeat_interval_s"] = 30.0; check(b4, 30.0);
}

void test_heartbeat_200_keeps_registration() {
    PumpHarness h;
    h.ensure_ep = ep_at("http://127.0.0.1:9123");
    h.scripted = {PumpHarness::ok200(Json{{"id", "sub-1"}, {"heartbeat_interval_s", 30}}),
                  PumpHarness::ok200(Json::object())};
    auto pump = h.build();
    pump.tick(make_cfg("global_traffic_monitor"), false);
    h.now = 30.0;  // 到心跳周期
    CHECK(pump.tick(make_cfg("global_traffic_monitor"), false));
    CHECK(pump.snapshot().registered);
    CHECK_EQ(h.calls.size(), std::size_t(2));
    CHECK_EQ(h.calls[1].path, std::string("/heartbeat"));
    CHECK_EQ(h.calls[1].payload.value("id", std::string()), std::string("sub-1"));
}

void test_heartbeat_404_re_registers_no_unsubscribe() {
    PumpHarness h;
    h.ensure_ep = ep_at("http://127.0.0.1:9123");
    h.scripted = {PumpHarness::ok200(body_id("sub-1")), PumpHarness::resp(404, Json::object()),
                  PumpHarness::ok200(body_id("sub-2"))};
    auto pump = h.build();
    pump.tick(make_cfg("global_traffic_monitor"), false);
    h.now = 60.0;
    pump.tick(make_cfg("global_traffic_monitor"), false);
    CHECK_EQ(h.calls.size(), std::size_t(3));
    CHECK_EQ(h.calls[0].path, std::string("/subscribe"));
    CHECK_EQ(h.calls[1].path, std::string("/heartbeat"));
    CHECK_EQ(h.calls[2].path, std::string("/subscribe"));
    for (const auto& c : h.calls) CHECK(c.path != "/unsubscribe");
    CHECK_EQ(pump.snapshot().sub_id, std::string("sub-2"));
}

void test_heartbeat_unreachable_keeps_registration() {
    PumpHarness h;
    h.ensure_ep = ep_at("http://127.0.0.1:9123");
    h.scripted = {PumpHarness::ok200(body_id("sub-1")), PumpHarness::unreachable()};
    auto pump = h.build();
    pump.tick(make_cfg("global_traffic_monitor"), false);
    h.now = 60.0;
    pump.tick(make_cfg("global_traffic_monitor"), false);
    CHECK(pump.snapshot().registered);  // 不可达由租约兜底, 不清注册
    CHECK_EQ(h.calls.size(), std::size_t(2));
    CHECK_EQ(h.calls[1].path, std::string("/heartbeat"));
}

void test_reg_key_change_unregisters_old_endpoint() {
    PumpHarness h;
    h.ensure_ep = ep_at("http://127.0.0.1:9123");
    h.scripted = {PumpHarness::ok200(body_id("sub-1")), PumpHarness::ok200(body_id("sub-2"))};
    auto pump = h.build();
    pump.tick(make_cfg("global_traffic_monitor"), false);
    // 工具重启换随机端口: 新端点基地址变了。
    h.ensure_ep = ep_at("http://127.0.0.1:9999");
    h.now = 60.0;
    pump.tick(make_cfg("global_traffic_monitor"), false);
    CHECK_EQ(h.calls.size(), std::size_t(3));
    CHECK_EQ(h.calls[1].path, std::string("/unsubscribe"));
    CHECK_EQ(h.calls[1].base_url, std::string("http://127.0.0.1:9123"));  // 用注册时旧端点注销
    CHECK_EQ(h.calls[2].path, std::string("/subscribe"));
    CHECK_EQ(h.calls[2].base_url, std::string("http://127.0.0.1:9999"));
}

void test_ensure_nullopt_throttles_three_seconds() {
    PumpHarness h;
    h.ensure_ep = std::nullopt;
    auto pump = h.build();
    pump.tick(make_cfg("global_traffic_monitor"), false);
    CHECK_EQ(h.ensure_calls, 1);
    CHECK(h.calls.empty());
    h.now = 2.0;  // 未满 3s 短轮询
    pump.tick(make_cfg("global_traffic_monitor"), false);
    CHECK_EQ(h.ensure_calls, 1);
    h.now = 3.0;
    pump.tick(make_cfg("global_traffic_monitor"), false);
    CHECK_EQ(h.ensure_calls, 2);
}

void test_force_bypasses_throttle() {
    PumpHarness h;
    h.ensure_ep = std::nullopt;
    auto pump = h.build();
    h.force = true;
    pump.tick(make_cfg("global_traffic_monitor"), false);
    CHECK_EQ(h.ensure_calls, 1);
    CHECK(h.last_force);  // 泵唯一消费标志后, force 透传到 ensure。
    pump.tick(make_cfg("global_traffic_monitor"), false);  // 无 force, 节流挡住
    CHECK_EQ(h.ensure_calls, 1);
    CHECK(!h.last_force);
    h.force = true;
    pump.tick(make_cfg("global_traffic_monitor"), false);  // force 绕过节流
    CHECK_EQ(h.ensure_calls, 2);
    CHECK(h.last_force);
}

void test_register_failures_stay_unregistered() {
    // 不可达 / 500(聚合 errors) / 响应缺 id / 密钥缺失, 四类都保持未注册且下轮重试。
    {
        PumpHarness h;
        h.ensure_ep = ep_at("http://127.0.0.1:9123");
        h.scripted = {PumpHarness::unreachable()};
        auto pump = h.build();
        pump.tick(make_cfg("global_traffic_monitor"), false);
        CHECK(!pump.snapshot().registered);
        CHECK(!pump.snapshot().last_error.empty());
    }
    {
        PumpHarness h;
        h.ensure_ep = ep_at("http://127.0.0.1:9123");
        Json body; body["errors"] = Json::array({"e1", "e2"});
        h.scripted = {PumpHarness::resp(500, body)};
        auto pump = h.build();
        pump.tick(make_cfg("global_traffic_monitor"), false);
        CHECK(!pump.snapshot().registered);
        CHECK(pump.snapshot().last_error.find("e1; e2") != std::string::npos);
    }
    {
        PumpHarness h;
        h.ensure_ep = ep_at("http://127.0.0.1:9123");
        Json body; body["id"] = "";
        h.scripted = {PumpHarness::ok200(body)};
        auto pump = h.build();
        pump.tick(make_cfg("global_traffic_monitor"), false);
        CHECK(!pump.snapshot().registered);
        CHECK(pump.snapshot().last_error.find("缺 id") != std::string::npos);
    }
    {
        PumpHarness h;
        h.ensure_ep = ep_at("http://127.0.0.1:9123");
        h.token = "";
        h.scripted = {};
        auto pump = h.build();
        pump.tick(make_cfg("global_traffic_monitor"), false);
        CHECK(!pump.snapshot().registered);
        CHECK(pump.snapshot().last_error.find("密钥文件不存在或为空") != std::string::npos);
    }
}

void test_once_skips() {
    PumpHarness h;
    h.ensure_ep = ep_at("http://127.0.0.1:9123");
    auto pump = h.build();
    CHECK(!pump.tick(make_cfg("global_traffic_monitor"), true));
    CHECK_EQ(h.ensure_calls, 0);
    CHECK(h.calls.empty());
}

// F6: 期望态翻假 -> 向注册时旧端点注销收线; 再 tick 空闲, 不重复发注销。
void test_desired_false_unregisters_old_endpoint() {
    PumpHarness h;
    h.ensure_ep = ep_at("http://127.0.0.1:9123");
    h.scripted = {PumpHarness::ok200(body_id("sub-1"))};
    auto pump = h.build();
    pump.tick(make_cfg("global_traffic_monitor"), false);
    CHECK(pump.snapshot().registered);

    auto off = make_cfg("global_traffic_monitor");
    off.traffic_source.enabled = false;
    pump.tick(off, false);
    CHECK(!pump.snapshot().registered);
    CHECK_EQ(h.calls.size(), std::size_t(2));
    CHECK_EQ(h.calls[1].path, std::string("/unsubscribe"));
    CHECK_EQ(h.calls[1].base_url, std::string("http://127.0.0.1:9123"));
    CHECK_EQ(h.calls[1].payload.value("id", std::string()), std::string("sub-1"));

    pump.tick(off, false);  // 空闲收线: 不再发请求。
    CHECK_EQ(h.calls.size(), std::size_t(2));
}

// F7: 回调端口 / 凭证变化(基地址不变)同样判注册键变: 先旧端点注销再注册。
void test_reg_key_change_port_and_token() {
    // web.port 变 -> 回调 endpoint 变。
    {
        PumpHarness h;
        h.ensure_ep = ep_at("http://127.0.0.1:9123");
        h.scripted = {PumpHarness::ok200(body_id("sub-1")), PumpHarness::ok200(body_id("sub-2"))};
        auto pump = h.build();
        auto c1 = make_cfg("global_traffic_monitor");
        c1.web.port = 8080;
        pump.tick(c1, false);
        auto c2 = make_cfg("global_traffic_monitor");
        c2.web.port = 9090;
        h.now = 60.0;
        pump.tick(c2, false);
        CHECK_EQ(h.calls.size(), std::size_t(3));
        CHECK_EQ(h.calls[1].path, std::string("/unsubscribe"));
        CHECK_EQ(h.calls[2].path, std::string("/subscribe"));
        CHECK(h.calls[2].payload.value("endpoint", std::string()).find("9090") != std::string::npos);
        CHECK_EQ(pump.snapshot().sub_id, std::string("sub-2"));
    }
    // web.token 变 -> 凭证变。
    {
        PumpHarness h;
        h.ensure_ep = ep_at("http://127.0.0.1:9123");
        h.scripted = {PumpHarness::ok200(body_id("sub-1")), PumpHarness::ok200(body_id("sub-2"))};
        auto pump = h.build();
        pump.tick(make_cfg("global_traffic_monitor", "web-secret-a"), false);
        h.now = 60.0;
        pump.tick(make_cfg("global_traffic_monitor", "web-secret-b"), false);
        CHECK_EQ(h.calls.size(), std::size_t(3));
        CHECK_EQ(h.calls[1].path, std::string("/unsubscribe"));
        CHECK_EQ(h.calls[2].path, std::string("/subscribe"));
        CHECK_EQ(h.calls[2].payload.value("token", std::string()), std::string("web-secret-b"));
    }
}

// F9: 心跳 500(非 200/404)保注册, 记「心跳被拒」; 心跳轮密钥不可读保注册, 记「心跳跳过」。
void test_heartbeat_reject_and_token_empty() {
    // 500: 保注册 + 错误文案。
    {
        PumpHarness h;
        h.ensure_ep = ep_at("http://127.0.0.1:9123");
        Json body; body["errors"] = Json::array({Json("boom")});
        h.scripted = {PumpHarness::ok200(body_id("sub-1")), PumpHarness::resp(500, body)};
        auto pump = h.build();
        pump.tick(make_cfg("global_traffic_monitor"), false);
        h.now = 60.0;
        pump.tick(make_cfg("global_traffic_monitor"), false);
        CHECK(pump.snapshot().registered);
        CHECK_EQ(h.calls.size(), std::size_t(2));
        CHECK_EQ(h.calls[1].path, std::string("/heartbeat"));
        CHECK(pump.snapshot().last_error.find("心跳被拒") != std::string::npos);
        CHECK(pump.snapshot().last_error.find("boom") != std::string::npos);
    }
    // 密钥空: 心跳前早退, 不发请求, 保注册。
    {
        PumpHarness h;
        h.ensure_ep = ep_at("http://127.0.0.1:9123");
        h.scripted = {PumpHarness::ok200(body_id("sub-1"))};
        auto pump = h.build();
        pump.tick(make_cfg("global_traffic_monitor"), false);
        h.token = "";
        h.now = 60.0;
        pump.tick(make_cfg("global_traffic_monitor"), false);
        CHECK(pump.snapshot().registered);
        CHECK_EQ(h.calls.size(), std::size_t(1));
        CHECK(pump.snapshot().last_error.find("心跳跳过") != std::string::npos);
    }
}

// F10: id 整数/浮点字符串化; 0/0.0 视为缺 id; error_text 三态 + 非对象兜底。
void test_id_coercion_and_error_text() {
    auto reg = [&](const Json& body) {
        PumpHarness h;
        h.ensure_ep = ep_at("http://127.0.0.1:9123");
        h.scripted = {PumpHarness::ok200(body)};
        auto pump = h.build();
        pump.tick(make_cfg("global_traffic_monitor"), false);
        return pump.snapshot();
    };
    Json int_body; int_body["id"] = 7;
    CHECK_EQ(reg(int_body).sub_id, std::string("7"));
    Json float_body; float_body["id"] = 3.0;
    CHECK(!reg(float_body).sub_id.empty());  // 浮点字符串化即可, 不卡格式。
    Json zero_body; zero_body["id"] = 0;
    CHECK(reg(zero_body).sub_id.empty());
    Json zero_float; zero_float["id"] = 0.0;
    CHECK(reg(zero_float).sub_id.empty());

    // error_text: error 字符串字段透传; 空对象 -> 兜底「工具返回 <code>」; 非对象字符串 -> dump。
    auto reject = [&](const app::PumpCallResult& r) {
        PumpHarness h;
        h.ensure_ep = ep_at("http://127.0.0.1:9123");
        h.scripted = {r};
        auto pump = h.build();
        pump.tick(make_cfg("global_traffic_monitor"), false);
        return pump.snapshot().last_error;
    };
    Json err_body; err_body["error"] = "自定义失败";
    CHECK(reject(PumpHarness::resp(500, err_body)).find("自定义失败") != std::string::npos);
    CHECK(reject(PumpHarness::resp(500, Json::object())).find("工具返回 500") != std::string::npos);
    CHECK(reject(PumpHarness::resp(500, Json("plain"))).find("plain") != std::string::npos);
}

// F2: 不可达人话串带 base_url + path + detail。
void test_unreachable_message_carries_target() {
    PumpHarness h;
    h.ensure_ep = ep_at("http://127.0.0.1:9123");
    h.scripted = {PumpHarness::unreachable("connection refused")};
    auto pump = h.build();
    pump.tick(make_cfg("global_traffic_monitor"), false);
    const auto err = pump.snapshot().last_error;
    CHECK(err.find("注册订阅失败") != std::string::npos);
    CHECK(err.find("http://127.0.0.1:9123/subscribe") != std::string::npos);
    CHECK(err.find("connection refused") != std::string::npos);
}

}  // namespace

int main() {
    test_desired_four_states();
    test_register_200_sets_state();
    test_heartbeat_interval_defaults();
    test_heartbeat_200_keeps_registration();
    test_heartbeat_404_re_registers_no_unsubscribe();
    test_heartbeat_unreachable_keeps_registration();
    test_reg_key_change_unregisters_old_endpoint();
    test_ensure_nullopt_throttles_three_seconds();
    test_force_bypasses_throttle();
    test_register_failures_stay_unregistered();
    test_once_skips();
    test_desired_false_unregisters_old_endpoint();
    test_reg_key_change_port_and_token();
    test_heartbeat_reject_and_token_empty();
    test_id_coercion_and_error_text();
    test_unreachable_message_carries_target();
    return auto_qb::test::finish("traffic_subscription_pump");
}
