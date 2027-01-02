#include "test_framework.hpp"
#include <httplib.h>
#include <atomic>
#include <chrono>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <set>
#include <stdexcept>
#include <string>
#include <thread>
#include <utility>
#include <vector>
#include <cstdlib>
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/webui/module.hpp"
#include "web_routes.hpp"
#include "web_tool_bridge.hpp"
#include "claim_launcher_port.hpp"
#include "traffic_agent_port.hpp"

namespace {
using Json = auto_qb::contracts::WebJson;
using HttpResponse = auto_qb::contracts::HttpResponse;
namespace fs = std::filesystem;
namespace app = auto_qb::app;

struct TestTrafficAgent final : public app::TrafficAgentPort {
    std::atomic<bool> called{false};
    bool return_value = false;
    Json status_override = Json::object();
    bool request_relaunch() override { called.store(true); return return_value; }
    auto_qb::contracts::WebJson status(const auto_qb::contracts::ConfigView&) const override {
        return status_override;
    }
};
struct TestClaimLauncher final : public app::ClaimLauncherPort {
    std::string resolved_path;
    app::ClaimLaunchResult fixed;
    std::string last_run;
    std::string resolve_claim(const std::string&, const std::string&, bool) const override { return resolved_path; }
    app::ClaimLaunchResult run(const std::string& path) override { last_run = path; return fixed; }
};
// 记录被选中的 tool_exe/tool_dir, 用于按 provider 选段断言。
struct RecordingClaim final : public app::ClaimLauncherPort {
    mutable std::string last_exe, last_dir;
    std::string resolve_claim(const std::string& exe, const std::string& dir, bool) const override {
        last_exe = exe; last_dir = dir; return "/tools/claim.cmd";
    }
    app::ClaimLaunchResult run(const std::string&) override { return {true, 0, "ok", false}; }
};
// 环境变量 RAII: 测试期临时改写数据根 env, 退出时还原(含新增键的清除)。
struct EnvGuard {
    std::vector<std::pair<std::string, std::string>> saved;
    std::vector<std::string> added;
    void set(const char* k, const std::string& v) {
#ifdef _WIN32
        char* old = nullptr;
        size_t n = 0;
        if (_dupenv_s(&old, &n, k) == 0 && old) { saved.emplace_back(k, old); free(old); } else added.emplace_back(k);
        _putenv_s(k, v.c_str());
#else
        const char* old = std::getenv(k);
        if (old) saved.emplace_back(k, old); else added.emplace_back(k);
        setenv(k, v.c_str(), 1);
#endif
    }
    ~EnvGuard() {
        for (const auto& [k, v] : saved) {
#ifdef _WIN32
            _putenv_s(k.c_str(), v.c_str());
#else
            setenv(k.c_str(), v.c_str(), 1);
#endif
        }
        for (const auto& k : added) {
#ifdef _WIN32
            _putenv_s(k.c_str(), "");
#else
            unsetenv(k.c_str());
#endif
        }
    }
};
std::string today() {
    const std::time_t t = std::time(nullptr);
    struct tm tm {};
#ifdef _WIN32
    localtime_s(&tm, &t);
#else
    localtime_r(&t, &tm);
#endif
    char buf[32] {};
    std::strftime(buf, sizeof(buf), "%Y-%m-%d", &tm);
    return buf;
}
struct Fixture {
    auto_qb::test::ScopedTempDir temp{"auto-qb-web-routes-traffic-monitor"};
    fs::path tool_dir = temp / "gtm", dat_path = temp / "history_traffic.dat";
    auto_qb::webui::WebuiModule web;
    app::WebCommandProcessor proc;
    app::WebRouteDeps deps;
    app::WebRouteDispatcher disp;
    Fixture()
        : web(web_cfg(), read_model(), nullptr, web_opts(),
              [](const std::string& h, int p) { return std::make_unique<auto_qb::platform::HttpServer>(h, p); }),
          proc(cfg(), nullptr, &web, (temp / "config.yml").string(), temp.string()),
          deps(build_deps()), disp(deps) {
        app::wire_web_extension_routes(proc, disp, deps);
        if (!web.start(false).ok) throw std::runtime_error("WebUI start failed");
        deps.runtime_post = [this] { app::drain_web_commands(web, proc); };
        disp.set_deps(deps);
    }
    ~Fixture() { web.stop(); }
    std::shared_ptr<auto_qb::contracts::ConfigView> cfg() const {
        auto c = std::make_shared<auto_qb::contracts::ConfigView>();
        c->traffic_source.enabled = true;
        c->traffic_source.provider = "global_traffic_monitor";
        c->traffic_source.traffic_monitor.dat_path = dat_path.string();
        return c;
    }
    static auto_qb::contracts::WebConfigView web_cfg() {
        auto_qb::contracts::WebConfigView c;
        c.enabled = true; c.host = "127.0.0.1"; c.port = 0; c.skip_local_verify = true;
        return c;
    }
    static std::shared_ptr<auto_qb::contracts::WebReadModelPort> read_model() {
        auto m = std::make_shared<auto_qb::webui::StaticWebReadModel>();
        m->set_state(Json{{"status", Json::object()}});
        return m;
    }
    auto_qb::webui::WebRuntimeOptions web_opts() {
        auto_qb::webui::WebRuntimeOptions o; o.static_dir = temp.string(); return o;
    }
    app::WebRouteDeps build_deps() {
        app::WebRouteDeps d;
        d.web = &web; d.processor = &proc; d.config = cfg(); d.backup_dir = temp.string();
        d.deferred_override_dir = temp.string();
        d.live_config = std::make_shared<std::atomic<std::shared_ptr<const auto_qb::contracts::ConfigView>>>(d.config);
        d.monotonic_now = [] {
            return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
        };
        d.command_timeout = std::chrono::milliseconds(2000);
        return d;
    }
    void reload(std::shared_ptr<auto_qb::contracts::ConfigView> c) {
        deps.live_config->store(c);
        proc.notify_config_updated(c);
    }
    HttpResponse send(const std::string& method, const std::string& path, const std::string& body = "") {
        auto_qb::contracts::HttpRequest r;
        r.method = method; r.path = path; r.body = body;
        return disp.handle(r);
    }
    // Real HTTP hit through WebuiModule's native route table (extension_handler delegation).
    HttpResponse via_http(const std::string& method, const std::string& path,
                          const std::string& body = "") {
        httplib::Client client("127.0.0.1", web.port());
        client.set_connection_timeout(1, 0); client.set_read_timeout(3, 0);
        httplib::Result res;
        if (method == "GET") res = client.Get(path);
        else if (method == "PUT") res = client.Put(path, body, "application/json");
        else res = client.Post(path, body, "application/json");
        HttpResponse r;
        r.status = res ? res->status : 0;
        if (res) r.body = res->body;
        return r;
    }
    HttpResponse via_web(const std::string& path) { return via_http("GET", path); }
    static Json body(const HttpResponse& r) { return Json::parse(r.body); }
    // 就绪态 agent 接缝: 在夹具临时目录落一个可读 token 文件, token_path 指到它,
    // 避免 ready 态被新的密钥存在性检查打成 not_running。
    Json ready_status() {
        const fs::path tok = temp / "monitor.token";
        std::ofstream(tok) << "ready-token";
        return Json{{"state", "ready"},
                    {"endpoint", Json{{"base_url", "http://127.0.0.1:18081"}, {"token_path", tok.string()}}},
                    {"version", "1.0.0"}, {"pid", 123}, {"data_dir", "/x"},
                    {"autostart_registered", false}, {"autostart_error", nullptr},
                    {"error", ""}, {"retry_s", 0.0}};
    }
};
struct Case { std::string method, path, body; int status; std::string detail_part; };
std::string valid_event(std::int64_t id = 1, const std::string& day = "") {
    return Json{{"event_id", id}, {"day", day.empty() ? today() : day},
                {"up_bytes", 1024}, {"down_bytes", 2048}, {"total_bytes", 3072}, {"ts", 1766600000}}.dump();
}
void check_case(Fixture& f, const Case& c) {
    const auto r = f.send(c.method, c.path, c.body);
    CHECK_EQ(r.status, c.status);
    const auto detail = f.body(r).value("detail", std::string());
    if (detail.find(c.detail_part) == std::string::npos)
        std::cerr << "[CASE] " << c.method << " " << c.path << " " << c.body << " -> " << r.body << "\n";
    CHECK(detail.find(c.detail_part) != std::string::npos);
}

void test_status_python_parity() {
    Fixture f;
    const auto r = f.via_web("/api/traffic/monitor/status");
    CHECK_EQ(r.status, 200);
    const auto j = f.body(r);
    const std::set<std::string> expected = {
        "enabled", "provider", "state", "reachable", "tool_url", "token_path", "version", "pid",
        "data_dir", "autostart_registered", "autostart_error", "error", "retry_s", "claim_note", "status"};
    std::set<std::string> actual;
    for (auto it = j.begin(); it != j.end(); ++it) actual.insert(it.key());
    CHECK(actual == expected);
    CHECK_EQ(j["enabled"].get<bool>(), true);
    CHECK_EQ(j["provider"].get<std::string>(), std::string("global_traffic_monitor"));
    CHECK_EQ(j["state"].get<std::string>(), std::string("not_installed"));
    CHECK_EQ(j["reachable"].get<bool>(), false);
    CHECK(j["status"].is_null() && j["claim_note"].is_null() && j["error"].is_string());
    fs::create_directories(f.tool_dir);
    auto c = f.cfg(); c->traffic_source.global_traffic_monitor.tool_dir = f.tool_dir.string(); f.reload(c);
    CHECK_EQ(f.body(f.send("GET", "/api/traffic/monitor/status"))["state"].get<std::string>(), std::string("not_running"));
    c = f.cfg(); c->traffic_source.provider = "traffic_monitor"; f.reload(c);
    const auto off = f.body(f.send("GET", "/api/traffic/monitor/status"));
    CHECK_EQ(off["enabled"].get<bool>(), false);
    CHECK_EQ(off["provider"].get<std::string>(), std::string("traffic_monitor"));
    c = f.cfg(); c->traffic_source.provider = "global_traffic_monitor_cpp"; f.reload(c);
    CHECK_EQ(f.body(f.send("GET", "/api/traffic/monitor/status"))["enabled"].get<bool>(), true);
}

void test_validation_table() {
    Fixture f;
    const std::vector<Case> cases = {
        {"PUT", "/api/traffic/monitor/config", "{}", 400, "config 必须是对象"},
        {"PUT", "/api/traffic/monitor/config", R"({"config":[]})", 400, "config 必须是对象"},
        {"PUT", "/api/traffic/monitor/config", "[]", 422, "JSON 对象"},
        {"PUT", "/api/traffic/monitor/config", "{bad", 400, "合法 JSON"},
        {"POST", "/api/traffic/monitor/autostart", "{}", 400, "install 或 uninstall"},
        {"POST", "/api/traffic/monitor/autostart", R"({"action":"bogus"})", 400, "install 或 uninstall"},
        {"POST", "/api/traffic/monitor/autostart", R"({"action":123})", 400, "install 或 uninstall"},
        {"POST", "/api/traffic/monitor/autostart", "[]", 422, "JSON 对象"},
        {"POST", "/api/traffic/monitor/collector", "{}", 400, "install、upgrade 或 uninstall"},
        {"POST", "/api/traffic/monitor/collector", R"({"action":"install "})", 501, "未接入"},
        {"POST", "/api/traffic/monitor/collector", R"({"action":"bogus"})", 400, "install、upgrade 或 uninstall"},
        {"POST", "/api/traffic/monitor/collector", "1", 422, "JSON 对象"},
        {"POST", "/api/traffic/monitor/import", R"({"rows":"bad"})", 400, "rows 必须是"},
        {"POST", "/api/traffic/monitor/import", R"({"rows":[{"date":"x","up_bytes":-1,"down_bytes":0}]})", 400, "rows 必须是"},
        {"POST", "/api/traffic/monitor/import", R"({"rows":[{"date":"x","up_bytes":1.5,"down_bytes":0}]})", 400, "rows 必须是"},
        {"POST", "/api/traffic/monitor/import", R"({"rows":[{"date":"x","up_bytes":true,"down_bytes":0}]})", 400, "rows 必须是"},
        {"POST", "/api/traffic/monitor/import", R"({"rows":[{"date":"x","up_bytes":1}]})", 400, "rows 必须是"},
        {"POST", "/api/traffic/monitor/notify", "[]", 422, "JSON 对象"},
        {"POST", "/api/traffic/monitor/notify", "{bad", 400, "合法 JSON"},
        {"POST", "/api/traffic/monitor/notify", "null", 400, "事件体必须是 JSON 对象"},
        {"POST", "/api/traffic/monitor/notify", "{}", 400, "event_id"},
        {"POST", "/api/traffic/monitor/notify", valid_event(-1), 400, "event_id"},
        {"POST", "/api/traffic/monitor/notify", R"({"event_id":true,"day":"2026-12-30","up_bytes":0,"down_bytes":0,"total_bytes":0,"ts":1})", 400, "event_id"},
        {"POST", "/api/traffic/monitor/notify", R"({"event_id":1,"day":"","up_bytes":0,"down_bytes":0,"total_bytes":0,"ts":1})", 400, "day"},
        {"POST", "/api/traffic/monitor/notify", R"({"event_id":1,"day":"2026-12-30","up_bytes":"1","down_bytes":0,"total_bytes":0,"ts":1})", 400, "up_bytes"},
        {"POST", "/api/traffic/monitor/notify", R"({"event_id":1,"day":"2026-12-30","up_bytes":0,"down_bytes":0,"total_bytes":-5,"ts":1})", 400, "total_bytes"},
        {"POST", "/api/traffic/monitor/notify", R"({"event_id":1,"day":"2026-12-30","up_bytes":0,"down_bytes":0,"total_bytes":0,"ts":0})", 400, "ts"},
        {"POST", "/api/traffic/monitor/notify", R"({"event_id":1,"day":"2026-12-30","up_bytes":0,"down_bytes":0,"total_bytes":0,"ts":1,"wan_up_bytes":"x"})", 400, "wan_up_bytes"},
        {"POST", "/api/traffic/monitor/notify", R"({"event_id":1,"day":"2026-12-30","up_bytes":0,"down_bytes":0,"total_bytes":0,"ts":1,"wan_down_bytes":"x"})", 400, "wan_down_bytes"},
        {"POST", "/api/traffic/monitor/notify", R"({"event_id":1,"day":"2026-12-30","up_bytes":0,"down_bytes":0,"total_bytes":0,"ts":1,"lan_up_bytes":-1})", 400, "lan_up_bytes"},
        {"POST", "/api/traffic/monitor/notify", R"({"event_id":1,"day":"2026-12-30","up_bytes":0,"down_bytes":0,"total_bytes":0,"ts":1,"lan_down_bytes":true})", 400, "lan_down_bytes"},
        {"POST", "/api/traffic/monitor/notify", R"({"event_id":1,"day":"2026-12-30","up_bytes":0,"down_bytes":0,"total_bytes":0,"ts":1,"wan_available":1})", 400, "wan_available"}};
    for (const auto& c : cases) check_case(f, c);
    auto c = f.cfg(); c->traffic_source.traffic_monitor.dat_path.clear(); f.reload(c);
    CHECK_EQ(f.send("POST", "/api/traffic/monitor/import", "{}").status, 400);
    c = f.cfg(); c->traffic_source.traffic_monitor.dat_path = (f.temp / ".." / "escape.dat").string(); f.reload(c);
    CHECK_EQ(f.body(f.send("POST", "/api/traffic/monitor/import", "{}")).value("code", std::string()), std::string("invalid_dat_path"));
    c = f.cfg(); c->traffic_source.traffic_monitor.dat_path = (f.temp / "missing.dat").string(); f.reload(c);
    CHECK_EQ(f.send("POST", "/api/traffic/monitor/import", "{}").status, 502);
}

void test_honest_degradation_and_503() {
    Fixture f;
    const std::vector<Case> cases = {
        {"PUT", "/api/traffic/monitor/config", R"({"config":{"a":1}})", 501, "未接入"},
        {"POST", "/api/traffic/monitor/autostart", R"({"action":"install"})", 501, "未接入"},
        {"POST", "/api/traffic/monitor/relaunch", "", 409, "订阅线程"},
        {"POST", "/api/traffic/monitor/shutdown", "", 501, "未接入"},
        {"POST", "/api/traffic/monitor/claim", "", 502, "claim"},
        {"POST", "/api/traffic/monitor/collector", R"({"action":"upgrade"})", 501, "未接入"},
        {"POST", "/api/traffic/monitor/import", R"({"rows":[]})", 501, "未接入"}};
    for (const auto& c : cases) {
        const auto r = f.send(c.method, c.path, c.body);
        CHECK_EQ(r.status, c.status);
        CHECK_EQ(f.body(r).value("ok", true), false);
        CHECK(f.body(r).value("detail", std::string()).find(c.detail_part) != std::string::npos);
    }
    f.deps.runtime_post = nullptr;  // --once: bridge unavailable, no fabricating
    f.disp.set_deps(f.deps);
    const auto r = f.send("POST", "/api/traffic/monitor/shutdown");
    CHECK_EQ(r.status, 503);
    CHECK_EQ(f.body(r).value("code", std::string()), std::string("command_bridge_unavailable"));
}

void test_tool_proxy_table_and_202() {
    Fixture f;
    TestTrafficAgent agent;
    agent.status_override = f.ready_status();
    f.deps.traffic_agent = &agent;
    struct ToolCase { std::string method, path, body, call_method, call_path; int status; Json response; };
    const std::vector<ToolCase> cases = {
        {"PUT", "/api/traffic/monitor/config", R"({"config":{"sample_interval":2.5}})", "PUT", "/config", 200, Json{{"ok", true}}},
        {"POST", "/api/traffic/monitor/autostart", R"({"action":"install"})", "POST", "/autostart", 200, Json{{"action", "registered"}}},
        {"POST", "/api/traffic/monitor/autostart", R"({"action":"install"})", "POST", "/autostart", 501, Json{{"error", "当前平台不支持自启"}}},
        {"POST", "/api/traffic/monitor/shutdown", "", "POST", "/shutdown", 200, Json{{"ok", true}}},
        {"POST", "/api/traffic/monitor/collector", R"({"action":"install"})", "POST", "/collector", 202, Json{{"status", "accepted"}}},
        {"POST", "/api/traffic/monitor/collector", R"({"action":"upgrade"})", "POST", "/collector", 501, Json{{"error", "平台不支持"}}},
        {"POST", "/api/traffic/monitor/collector", R"({"action":"uninstall"})", "POST", "/collector", 400, Json{{"errors", Json::array({"bad"})}}},
        {"POST", "/api/traffic/monitor/import", R"({"rows":[{"date":"2026-12-01","up_bytes":1,"down_bytes":2}]})", "POST", "/import", 200, Json{{"added_days", 1}}},
        {"PUT", "/api/traffic/monitor/config", R"({"config":{}})", "PUT", "/config", 400, Json{{"errors", Json::array({"sample_interval: 期望正数"})}}},
        {"PUT", "/api/traffic/monitor/config", R"({"config":{}})", "PUT", "/config", 400, Json{{"errors", Json::array()}}},
        {"PUT", "/api/traffic/monitor/config", R"({"config":{}})", "PUT", "/config", 400, Json{{"message", "no error field"}}},
        {"PUT", "/api/traffic/monitor/config", R"({"config":{}})", "PUT", "/config", 400, Json("plain text")},
        {"PUT", "/api/traffic/monitor/config", R"({"config":{}})", "PUT", "/config", 500, Json{{"error", "internal"}}},
        {"POST", "/api/traffic/monitor/shutdown", "", "POST", "/shutdown", 400, Json{{"error", "bad shutdown"}}},
        {"POST", "/api/traffic/monitor/shutdown", "", "POST", "/shutdown", 404, Json{{"error", "no such tool"}}}};
    for (const auto& c : cases) {
        auto saved = f.deps.tool_call;
        std::string seen_method, seen_path; Json seen_payload;
        f.deps.tool_call = [&](const std::string& m, const std::string& p, const Json& payload) {
            seen_method = m; seen_path = p; seen_payload = payload;
            HttpResponse r; r.status = c.status; r.body = c.response.dump(); return r;
        };
        f.disp.set_deps(f.deps);
        const auto r = f.send(c.method, c.path, c.body);
        const int expected = (c.status == 501 && (c.call_path == "/autostart" || c.call_path == "/collector")) ? 501
            : (c.status == 400 && c.call_path != "/shutdown" ? 400
               : (c.status == 200 || c.status == 202 ? c.status : 502));
        CHECK_EQ(r.status, expected);
        if (c.status == 400 && c.call_path == "/config" && c.response.contains("errors"))
            CHECK_EQ(f.body(r).value("detail", std::string()),
                     c.response.at("errors").empty() ? std::string("工具返回 400")
                                                     : c.response.at("errors")[0].get<std::string>());
        if (c.status == 400 && c.call_path == "/shutdown")
            CHECK(f.body(r).value("detail", std::string()).find("工具返回 400: bad shutdown") != std::string::npos);
        CHECK_EQ(seen_method, c.call_method);
        CHECK_EQ(seen_path, c.call_path);
        if (c.call_path == "/config") CHECK_EQ(seen_payload, Json::parse(Json::parse(c.body).at("config").dump()));
        if (c.call_path == "/autostart" || c.call_path == "/collector")
            CHECK_EQ(seen_payload.value("action", std::string()), Json::parse(c.body).value("action", std::string()));
        if (c.call_path == "/import") {
            const Json expected_rows{{"rows", Json::parse(c.body).at("rows")}};
            CHECK_EQ(seen_payload, expected_rows);
        }
        f.deps.tool_call = saved;
    }
    f.deps.tool_call = [](const std::string&, const std::string&, const Json&) {
        HttpResponse r; r.status = 400; r.body = "{bad"; return r;
    };
    f.disp.set_deps(f.deps);
    CHECK_EQ(f.send("PUT", "/api/traffic/monitor/config", R"({"config":{}})").status, 400);
    f.deps.tool_call = [](const std::string&, const std::string&, const Json&) -> HttpResponse {
        throw 42;  // non-std exception must not crash
    };
    f.disp.set_deps(f.deps);
    CHECK_EQ(f.send("POST", "/api/traffic/monitor/shutdown").status, 502);
    f.deps.tool_call = [](const std::string&, const std::string&, const Json&) -> HttpResponse {
        throw std::runtime_error("connection refused");
    };
    f.disp.set_deps(f.deps);
    CHECK_EQ(f.send("POST", "/api/traffic/monitor/shutdown").status, 502);
}

void test_dat_and_rows_import() {
    Fixture f;
    TestTrafficAgent agent;
    agent.status_override = f.ready_status();
    f.deps.traffic_agent = &agent;
    std::ofstream(f.dat_path) << "lines: \"3\"\n2026/12/26 10/20\n2026/12/27 30/40\n"
                              << "2026/12/27 50/60\nbad line\n2026/13/40 1/1\n";
    Json forwarded;
    f.deps.tool_call = [&](const std::string&, const std::string&, const Json& payload) {
        forwarded = payload;
        HttpResponse r; r.status = 200; r.body = R"({"added_days":2})"; return r;
    };
    f.disp.set_deps(f.deps);
    const auto r = f.send("POST", "/api/traffic/monitor/import", "{}");
    CHECK_EQ(r.status, 200);
    CHECK_EQ(f.body(r).value("added_days", 0), 2);
    CHECK_EQ(forwarded.at("rows").size(), static_cast<std::size_t>(2));
    CHECK_EQ(forwarded.at("rows")[0], (Json{{"date", "2026-12-26"}, {"up_bytes", 10240}, {"down_bytes", 20480}}));
    CHECK_EQ(forwarded.at("rows")[1], (Json{{"date", "2026-12-27"}, {"up_bytes", 51200}, {"down_bytes", 61440}}));
    CHECK_EQ(f.send("POST", "/api/traffic/monitor/import",
                    R"({"rows":[{"date":"2026-12-01","up_bytes":1,"down_bytes":2}]})").status, 200);
    CHECK_EQ(forwarded.at("rows").size(), static_cast<std::size_t>(1));
    CHECK_EQ(forwarded.at("rows")[0].value("date", std::string()), std::string("2026-12-01"));
}

void test_notify_gate_and_command_truth() {
    Fixture f;
    Json captured;
    f.proc.set_domain_command_handler([&](const auto_qb::contracts::WebCommand& c) {
        CHECK_EQ(c.type, std::string("refresh_traffic"));
        captured = c.payload;
        return app::execute_traffic_monitor_command(c, f.deps);
    });
    const auto first = f.body(f.send("POST", "/api/traffic/monitor/notify", valid_event(5)));
    CHECK_EQ(first.value("action", std::string()), std::string("refresh_queued"));
    CHECK_EQ(first.value("event_id", 0LL), 5);
    CHECK(!first.value("cmd_id", std::string()).empty());
    CHECK_EQ(captured.value("event_id", 0LL), 5);
    CHECK_EQ(captured.value("day", std::string()), today());
    CHECK_EQ(captured.value("up_bytes", 0LL), 1024);
    CHECK_EQ(captured.value("down_bytes", 0LL), 2048);
    CHECK(captured.contains("wan_up_bytes") && captured.contains("wan_available"));
    const auto dup = f.body(f.send("POST", "/api/traffic/monitor/notify", valid_event(5)));
    CHECK_EQ(dup.value("action", std::string()), std::string("skipped"));
    CHECK_EQ(dup.value("reason", std::string()), std::string("duplicate"));
    const auto stale = f.body(f.send("POST", "/api/traffic/monitor/notify", valid_event(6, "1999-01-01")));
    CHECK_EQ(stale.value("action", std::string()), std::string("skipped"));
    CHECK_EQ(stale.value("reason", std::string()), std::string("stale_day"));
    CHECK_EQ(f.body(f.send("POST", "/api/traffic/monitor/notify", valid_event(7))).value("action", std::string()),
             std::string("refresh_queued"));
    auto c = f.cfg(); c->traffic_source.provider = "traffic_monitor"; f.reload(c);
    const auto off = f.body(f.send("POST", "/api/traffic/monitor/notify", valid_event(8)));
    CHECK_EQ(off.value("action", std::string()), std::string("disabled"));
    CHECK_EQ(off.value("reason", std::string()), std::string("traffic_source.provider != global_traffic_monitor"));
    c = f.cfg(); c->traffic_source.enabled = false; f.reload(c);
    CHECK_EQ(f.body(f.send("POST", "/api/traffic/monitor/notify", valid_event(9))).value("reason", std::string()),
             std::string("traffic_source.enabled=false: 流量来源已关闭"));
}

void test_command_whitelist() {
    Fixture f;
    auto make = [](const std::string& type, Json payload) {
        auto_qb::contracts::WebCommand c; c.type = type; c.payload = std::move(payload); return c;
    };
    for (const auto& name : app::traffic_monitor_command_names()) {
        CHECK(app::traffic_monitor_command_names().count(name) == 1);
        CHECK(f.proc.process(make(name, Json::object())).error_code != "unsupported_command");
    }
    const auto evil = f.proc.process(make("traffic_monitor_evil", Json::object()));
    CHECK_EQ(evil.http_status, 400);
    CHECK_EQ(evil.error_code, std::string("unsupported_command"));
    const auto bad = app::execute_traffic_monitor_command(make("refresh_traffic", Json::array()), f.deps);
    CHECK_EQ(bad.http_status, 400);
    CHECK_EQ(bad.error_code, std::string("invalid_payload"));
}

// F10: real HTTP entry (module.cpp native validation + extension_handler)
// must agree with the dispatcher on status, detail and code.
void test_http_entry_parity() {
    Fixture f;
    const std::vector<Case> cases = {
        {"PUT", "/api/traffic/monitor/config", "[]", 422, "JSON 对象"},
        {"PUT", "/api/traffic/monitor/config", "{bad", 400, "合法 JSON"},
        {"PUT", "/api/traffic/monitor/config", "null", 400, "config 必须是对象"},
        {"PUT", "/api/traffic/monitor/config", "{}", 400, "config 必须是对象"},
        {"POST", "/api/traffic/monitor/autostart", "[]", 422, "JSON 对象"},
        {"POST", "/api/traffic/monitor/autostart", "null", 400, "install 或 uninstall"},
        {"POST", "/api/traffic/monitor/autostart", R"({"action":"bogus"})", 400, "install 或 uninstall"},
        {"POST", "/api/traffic/monitor/notify", "[]", 422, "JSON 对象"},
        {"POST", "/api/traffic/monitor/notify", "{bad", 400, "合法 JSON"},
        {"POST", "/api/traffic/monitor/notify", "null", 400, "事件体必须是 JSON 对象"},
        {"POST", "/api/traffic/monitor/notify", "{}", 400, "event_id"},
        {"POST", "/api/traffic/monitor/collector", "[]", 422, "JSON 对象"},
        {"POST", "/api/traffic/monitor/import", "[]", 422, "JSON 对象"},
        {"POST", "/api/traffic/monitor/relaunch", "", 409, "订阅线程"},
        {"POST", "/api/traffic/monitor/shutdown", "", 501, "未接入"},
        {"POST", "/api/traffic/monitor/claim", "", 502, "claim"},
        {"GET", "/api/traffic/monitor/status", "", 200, ""}};
    for (const auto& c : cases) {
        const auto direct = f.send(c.method, c.path, c.body);
        const auto http = f.via_http(c.method, c.path, c.body);
        CHECK_EQ(http.status, direct.status);
        CHECK_EQ(http.status, c.status);
        const auto dj = f.body(direct), hj = f.body(http);
        CHECK_EQ(hj.value("detail", std::string()), dj.value("detail", std::string()));
        CHECK_EQ(hj.value("code", std::string()), dj.value("code", std::string()));
        if (!c.detail_part.empty())
            CHECK(hj.value("detail", std::string()).find(c.detail_part) != std::string::npos);
    }
}

// F11: dat_path confinement, size cap and overflowing numeric boundaries.
void test_dat_path_and_size_bounds() {
    Fixture f;
    TestTrafficAgent agent;
    agent.status_override = f.ready_status();
    f.deps.traffic_agent = &agent;
    const std::vector<std::string> bad = {
        (f.temp / ".." / "escape.dat").string(),
        (f.temp / "..\\escape.dat").string(),
        "C:..\\escape.dat",
        "\\\\server\\share\\history.dat",
        "/etc/passwd",
        "history\n.dat",
        std::string(4097, 'a'),
        f.temp.path().parent_path().string() + "/outside.dat"};
    for (const auto& dat : bad) {
        auto c = f.cfg(); c->traffic_source.traffic_monitor.dat_path = dat; f.reload(c);
        const auto r = f.send("POST", "/api/traffic/monitor/import", "{}");
        CHECK_EQ(r.status, 400);
        CHECK_EQ(f.body(r).value("code", std::string()), std::string("invalid_dat_path"));
        CHECK(f.body(r).value("detail", std::string()).find(dat) == std::string::npos);
    }
    f.reload(f.cfg());  // restore the valid dat_path before size checks
    { std::ofstream big(f.dat_path, std::ios::binary);
      big << std::string(2 * 1024 * 1024 + 1, 'x'); }
    const auto big_r = f.send("POST", "/api/traffic/monitor/import", "{}");
    CHECK_EQ(big_r.status, 502);
    CHECK_EQ(f.body(big_r).value("code", std::string()), std::string("dat_read_failed"));
    std::ofstream(f.dat_path) << "2026/12/26 99999999999999999999999/1\n2026/12/27 1/2\n";
    Json forwarded;
    f.deps.tool_call = [&](const std::string&, const std::string&, const Json& payload) {
        forwarded = payload; HttpResponse r; r.status = 200; r.body = R"({"added_days":1})"; return r;
    };
    f.disp.set_deps(f.deps);
    CHECK_EQ(f.send("POST", "/api/traffic/monitor/import", "{}").status, 200);
    CHECK_EQ(forwarded.at("rows").size(), static_cast<std::size_t>(1));
    CHECK_EQ(f.send("POST", "/api/traffic/monitor/import",
                    R"({"rows":[{"date":"2026-12-01","up_bytes":18446744073709551615,"down_bytes":0}]})").status, 200);
}

// F10: the optional wan/lan counters present in a legal event are forwarded to
// the refresh command unchanged (not just wan_up_bytes).
void test_notify_extras_forwarded() {
    Fixture f;
    Json captured;
    f.proc.set_domain_command_handler([&](const auto_qb::contracts::WebCommand& c) {
        captured = c.payload;
        return app::execute_traffic_monitor_command(c, f.deps);
    });
    const std::string body = Json{
        {"event_id", 11}, {"day", today()}, {"up_bytes", 1024}, {"down_bytes", 2048},
        {"total_bytes", 3072}, {"ts", 1766600000},
        {"wan_up_bytes", 11}, {"wan_down_bytes", 22},
        {"lan_up_bytes", 33}, {"lan_down_bytes", 44}, {"wan_available", true}}.dump();
    const auto r = f.body(f.send("POST", "/api/traffic/monitor/notify", body));
    CHECK_EQ(r.value("action", std::string()), std::string("refresh_queued"));
    CHECK_EQ(captured.value("wan_up_bytes", 0LL), 11);
    CHECK_EQ(captured.value("wan_down_bytes", 0LL), 22);
    CHECK_EQ(captured.value("lan_up_bytes", 0LL), 33);
    CHECK_EQ(captured.value("lan_down_bytes", 0LL), 44);
    CHECK_EQ(captured.value("wan_available", false), true);
}

// F12: monotonic id, concurrent dedup, anomalous jump and 503/504 propagation.
void test_notify_monotonic_concurrent_and_bridge() {
    Fixture f;
    auto send_id = [&](std::int64_t id) {
        return f.body(f.send("POST", "/api/traffic/monitor/notify", valid_event(id)));
    };
    CHECK_EQ(send_id(100).value("action", std::string()), std::string("refresh_queued"));
    CHECK_EQ(send_id(99).value("action", std::string()), std::string("skipped"));
    CHECK_EQ(send_id(99).value("reason", std::string()), std::string("duplicate"));
    CHECK_EQ(send_id(101).value("action", std::string()), std::string("refresh_queued"));
    // A very large id and a large jump are still accepted by the receive gate
    // (Python NotifyGate is monotonic-dedup only; no bound/jump 400).
    {
        Fixture g;
        CHECK_EQ(g.body(g.send("POST", "/api/traffic/monitor/notify",
                               valid_event(999999999999LL))).value("action", std::string()),
                 std::string("refresh_queued"));
    }
    {
        Fixture g;
        CHECK_EQ(g.body(g.send("POST", "/api/traffic/monitor/notify",
                               valid_event(302102))).value("action", std::string()),
                 std::string("refresh_queued"));
    }
    std::atomic<int> queued{0}, skipped{0};
    std::vector<std::thread> threads;
    for (int i = 0; i < 8; ++i) threads.emplace_back([&] {
        const auto action = send_id(200).value("action", std::string());
        if (action == "refresh_queued") ++queued;
        else if (action == "skipped") ++skipped;
    });
    for (auto& t : threads) t.join();
    CHECK_EQ(queued.load(), 1);
    CHECK_EQ(skipped.load(), 7);
    f.deps.runtime_post = nullptr;
    f.disp.set_deps(f.deps);
    const auto no_bridge = f.send("POST", "/api/traffic/monitor/notify", valid_event(300));
    CHECK_EQ(no_bridge.status, 503);
    CHECK_EQ(f.body(no_bridge).value("code", std::string()), std::string("command_bridge_unavailable"));
    f.deps.runtime_post = [] {};
    f.deps.command_timeout = std::chrono::milliseconds(60);
    f.disp.set_deps(f.deps);
    CHECK_EQ(f.send("POST", "/api/traffic/monitor/notify", valid_event(301)).status, 504);
}

// F9: production app.cpp wiring (command whitelist, domain dispatch, route registration).
void test_app_wiring_integration() {
    Fixture f;
    TestTrafficAgent agent;
    agent.status_override = f.ready_status();
    f.deps.traffic_agent = &agent;
    std::vector<std::string> seen_paths;
    f.deps.tool_call = [&](const std::string& m, const std::string& p, const Json&) {
        seen_paths.push_back(m + " " + p);
        HttpResponse r; r.status = p == "/collector" ? 202 : 200; r.body = R"({"ok":true})"; return r;
    };
    f.disp.set_deps(f.deps);
    auto make = [](const std::string& type, Json payload) {
        auto_qb::contracts::WebCommand c; c.type = type; c.payload = std::move(payload); return c;
    };
    const std::vector<std::pair<std::string, Json>> cmds = {
        {"traffic_monitor_config", Json{{"config", Json::object()}}},
        {"traffic_monitor_autostart", Json{{"action", "install"}}},
        {"traffic_monitor_relaunch", Json::object()},
        {"traffic_monitor_shutdown", Json::object()},
        {"traffic_monitor_claim", Json::object()},
        {"traffic_monitor_collector", Json{{"action", "install"}}},
        {"traffic_monitor_import", Json{{"rows", Json::array()}}},
        {"refresh_traffic", Json{{"event_id", 1}}}};
    CHECK_EQ(cmds.size(), app::traffic_monitor_command_names().size());
    for (const auto& [type, payload] : cmds) {
        CHECK(app::traffic_monitor_command_names().count(type) == 1);
        const auto out = f.proc.process(make(type, payload));
        CHECK(out.error_code != "unsupported_command");
        CHECK(out.error_code != "invalid_payload");
    }
    CHECK_EQ(seen_paths.size(), static_cast<std::size_t>(5));
    const std::vector<Case> routes = {
        {"GET", "/api/traffic/monitor/status", "", 200, ""},
        {"PUT", "/api/traffic/monitor/config", R"({"config":{}})", 200, ""},
        {"POST", "/api/traffic/monitor/autostart", R"({"action":"install"})", 200, ""},
        {"POST", "/api/traffic/monitor/relaunch", "", 409, "订阅线程"},
        {"POST", "/api/traffic/monitor/shutdown", "", 200, ""},
        {"POST", "/api/traffic/monitor/claim", "", 502, "claim"},
        {"POST", "/api/traffic/monitor/collector", R"({"action":"install"})", 202, ""},
        {"POST", "/api/traffic/monitor/import", R"({"rows":[]})", 200, ""},
        {"POST", "/api/traffic/monitor/notify", valid_event(900), 200, ""}};
    for (const auto& c : routes) {
        const auto r = f.via_http(c.method, c.path, c.body);
        CHECK_EQ(r.status, c.status);
        if (!c.detail_part.empty())
            CHECK(f.body(r).value("detail", std::string()).find(c.detail_part) != std::string::npos);
    }
}
void test_status_truth_and_ready_gate() {
    Fixture f;
    // 就绪态: 状态区真值镜像 agent 状态。
    const Json ready = f.ready_status();
    TestTrafficAgent ready_agent;
    ready_agent.status_override = ready;
    f.deps.traffic_agent = &ready_agent; f.disp.set_deps(f.deps);
    const Json st = f.body(f.send("GET", "/api/traffic/monitor/status"));
    CHECK_EQ(st.value("reachable", false), true);
    CHECK_EQ(st.value("tool_url", std::string()), "http://127.0.0.1:18081");
    CHECK_EQ(st.value("token_path", std::string()),
             ready["endpoint"]["token_path"].get<std::string>());
    CHECK_EQ(st.value("pid", 0), 123);
    CHECK_EQ(st.value("version", std::string()), "1.0.0");

    // 未就绪: 写端点 502 tool_not_ready, 不进工具代理。
    TestTrafficAgent down;
    Json down_status = ready;
    down_status["state"] = "launching";
    down_status["error"] = "拉起中";
    down_status["retry_s"] = 8.0;
    down.status_override = down_status;
    f.deps.traffic_agent = &down; f.disp.set_deps(f.deps);
    bool tool_called = false;
    f.deps.tool_call = [&](const std::string&, const std::string&, const Json&) {
        tool_called = true; HttpResponse r; r.status = 200; r.body = "{}"; return r;
    };
    const auto r = f.send("POST", "/api/traffic/monitor/shutdown");
    CHECK_EQ(r.status, 502);
    CHECK_EQ(f.body(r).value("code", std::string()), std::string("tool_not_ready"));
    CHECK(!tool_called);
    CHECK(f.body(r).value("detail", std::string()).find("launching") != std::string::npos);
}

// 状态区五态真值矩阵: ready(含密钥缺失降级 / /status 非 200 / 不可达)、launching、
// launch_failed、not_running, 逐态断言全集字段形状。
void test_status_state_matrix() {
    Fixture f;
    TestTrafficAgent agent;
    f.deps.traffic_agent = &agent;
    auto set_tool = [&](decltype(f.deps.tool_call) t) {
        f.deps.tool_call = std::move(t);
        f.disp.set_deps(f.deps);
    };
    f.disp.set_deps(f.deps);
    const fs::path tok = f.temp / "monitor.token";
    std::ofstream(tok) << "ready-token";

    Json ready;
    ready["state"] = "ready";
    Json ep;
    ep["base_url"] = "http://127.0.0.1:18081";
    ep["token_path"] = tok.string();
    ready["endpoint"] = ep;
    ready["version"] = "1.0.0"; ready["pid"] = 123; ready["data_dir"] = "/x";
    ready["autostart_registered"] = false; ready["autostart_error"] = nullptr;
    ready["error"] = ""; ready["retry_s"] = 0.0;

    // ready + 密钥可读 + /status 200: 状态区镜像 agent, 附工具回显。
    set_tool([](const std::string&, const std::string&, const Json&) {
        HttpResponse r; r.status = 200; r.body = R"({"uptime":5})"; return r;
    });
    agent.status_override = ready;
    Json st = f.body(f.send("GET", "/api/traffic/monitor/status"));
    CHECK_EQ(st.value("reachable", false), true);
    CHECK_EQ(st.value("state", std::string()), std::string("ready"));
    CHECK_EQ(st.value("tool_url", std::string()), std::string("http://127.0.0.1:18081"));
    CHECK_EQ(st.value("token_path", std::string()), tok.string());
    CHECK_EQ(st.value("pid", 0), 123);
    CHECK_EQ(st.value("version", std::string()), "1.0.0");
    CHECK_EQ(st.value("data_dir", std::string()), std::string("/x"));
    CHECK(st["autostart_registered"].is_boolean());
    CHECK(st["status"].is_object());
    CHECK_EQ(st["status"].value("uptime", 0), 5);
    CHECK(st["claim_note"].is_null());

    // ready 但密钥文件缺失: 降级 not_running, 不打 /status。
    bool status_call = false;
    set_tool([&](const std::string&, const std::string&, const Json&) {
        status_call = true; HttpResponse r; r.status = 200; r.body = "{}"; return r;
    });
    Json ready_no_tok = ready;
    ready_no_tok["endpoint"]["token_path"] = (f.temp / "ghost.token").string();
    agent.status_override = ready_no_tok;
    st = f.body(f.send("GET", "/api/traffic/monitor/status"));
    CHECK_EQ(st.value("reachable", false), false);
    CHECK_EQ(st.value("state", std::string()), std::string("not_running"));
    CHECK(st.value("error", std::string()).find("工具密钥文件不存在或为空") != std::string::npos);
    CHECK(st.value("error", std::string()).find("(工具未启动过?)") != std::string::npos);
    CHECK(!status_call);

    // ready + /status 非 200: 保留 reachable=true, error 带 code, status=null。
    agent.status_override = ready;
    set_tool([](const std::string&, const std::string&, const Json&) {
        HttpResponse r; r.status = 500; r.body = R"({"errors":["boom"]})"; return r;
    });
    st = f.body(f.send("GET", "/api/traffic/monitor/status"));
    CHECK_EQ(st.value("reachable", false), true);
    CHECK_EQ(st.value("state", std::string()), std::string("ready"));
    CHECK(st.value("error", std::string()).find("工具 /status 返回 500") != std::string::npos);
    CHECK(st.value("error", std::string()).find("boom") != std::string::npos);
    CHECK(st["status"].is_null());

    // ready + /status 不可达: 降级 not_running。
    set_tool([](const std::string&, const std::string&, const Json&) {
        HttpResponse r; r.status = 0; r.error = "connection refused"; return r;
    });
    st = f.body(f.send("GET", "/api/traffic/monitor/status"));
    CHECK_EQ(st.value("reachable", false), false);
    CHECK_EQ(st.value("state", std::string()), std::string("not_running"));
    CHECK(st.value("error", std::string()).find("不可达") != std::string::npos);

    // launching: retry_s>0, 未就绪。
    Json launching;
    launching["state"] = "launching"; launching["error"] = "拉起中"; launching["retry_s"] = 8.0;
    agent.status_override = launching;
    st = f.body(f.send("GET", "/api/traffic/monitor/status"));
    CHECK_EQ(st.value("reachable", false), false);
    CHECK_EQ(st.value("state", std::string()), std::string("launching"));
    CHECK_EQ(st["retry_s"].get<double>(), 8.0);
    CHECK_EQ(st.value("error", std::string()), std::string("拉起中"));
    CHECK(st["status"].is_null());

    // launch_failed: error + retry_s。
    Json failed;
    failed["state"] = "launch_failed"; failed["error"] = "拉起失败"; failed["retry_s"] = 3.0;
    agent.status_override = failed;
    st = f.body(f.send("GET", "/api/traffic/monitor/status"));
    CHECK_EQ(st.value("reachable", false), false);
    CHECK_EQ(st.value("state", std::string()), std::string("launch_failed"));
    CHECK_EQ(st["retry_s"].get<double>(), 3.0);
    CHECK_EQ(st.value("error", std::string()), std::string("拉起失败"));

    // not_running: 未就绪诚实空态。
    Json down;
    down["state"] = "not_running"; down["error"] = "未运行";
    agent.status_override = down;
    st = f.body(f.send("GET", "/api/traffic/monitor/status"));
    CHECK_EQ(st.value("reachable", false), false);
    CHECK_EQ(st.value("state", std::string()), std::string("not_running"));
    CHECK_EQ(st.value("error", std::string()), std::string("未运行"));
}

// ready 闸: reachable 但密钥文件缺失 -> 502 tool_token_missing, 不进工具代理。
void test_ready_gate_token_missing() {
    Fixture f;
    TestTrafficAgent agent;
    Json ready = f.ready_status();
    ready["endpoint"]["token_path"] = (f.temp / "ghost.token").string();
    agent.status_override = ready;
    f.deps.traffic_agent = &agent;
    f.disp.set_deps(f.deps);
    bool tool_called = false;
    f.deps.tool_call = [&](const std::string&, const std::string&, const Json&) {
        tool_called = true; HttpResponse r; r.status = 200; r.body = "{}"; return r;
    };
    f.disp.set_deps(f.deps);
    const auto r = f.send("POST", "/api/traffic/monitor/shutdown");
    CHECK_EQ(r.status, 502);
    CHECK(!tool_called);
    CHECK(f.body(r).value("detail", std::string()).find("工具密钥文件不存在或为空") != std::string::npos);
}

// F8: 五条写端点在 agent 非 ready 时各自 502 tool_not_ready, 不进工具代理。
void test_write_endpoints_gated_when_not_ready() {
    Fixture f;
    TestTrafficAgent agent;
    Json launching = f.ready_status();
    launching["state"] = "launching";
    launching["error"] = "拉起中";
    launching["retry_s"] = 8.0;
    agent.status_override = launching;
    f.deps.traffic_agent = &agent;
    f.disp.set_deps(f.deps);
    bool tool_called = false;
    f.deps.tool_call = [&](const std::string&, const std::string&, const Json&) {
        tool_called = true;
        HttpResponse r; r.status = 200; r.body = "{}"; return r;
    };
    f.disp.set_deps(f.deps);
    struct Endpoint { std::string method, path, body; };
    const std::vector<Endpoint> cases = {
        {"PUT", "/api/traffic/monitor/config", R"({"config":{}})"},
        {"POST", "/api/traffic/monitor/autostart", R"({"action":"install"})"},
        {"POST", "/api/traffic/monitor/shutdown", ""},
        {"POST", "/api/traffic/monitor/collector", R"({"action":"install"})"},
        {"POST", "/api/traffic/monitor/import", R"({"rows":[]})"},
    };
    for (const auto& e : cases) {
        tool_called = false;
        const auto r = f.send(e.method, e.path, e.body);
        CHECK_EQ(r.status, 502);
        CHECK_EQ(f.body(r).value("code", std::string()), std::string("tool_not_ready"));
        CHECK(!tool_called);
    }
}

// F12: ready 态 autostart_error 原样透传; /status 200 但响应体非 JSON -> status=null, reachable 仍 true。
void test_ready_autostart_passthrough_and_nonjson_status() {
    Fixture f;
    TestTrafficAgent agent;
    Json ready = f.ready_status();
    ready["autostart_error"] = "自启未注册";
    agent.status_override = ready;
    f.deps.traffic_agent = &agent;
    f.deps.tool_call = [](const std::string&, const std::string&, const Json&) {
        HttpResponse r; r.status = 200; r.body = "not-json{"; return r;
    };
    f.disp.set_deps(f.deps);
    const Json st = f.body(f.send("GET", "/api/traffic/monitor/status"));
    CHECK_EQ(st.value("reachable", false), true);
    CHECK_EQ(st.value("autostart_error", std::string()), std::string("自启未注册"));
    CHECK(st["status"].is_null());
}

void test_deferred_note() {
    Fixture f;
    const auto note_path = f.temp / "deferred.json";
    auto write = [&](const std::string& body) { std::ofstream(note_path) << body; };
    // 正常注记(schema=1, 对象) -> claim_note 透传, 不落空串。
    write(R"({"schema":1,"reason":"relayed","detail":"x"})");
    Json st = f.body(f.send("GET", "/api/traffic/monitor/status"));
    CHECK(st["claim_note"].is_object());
    CHECK_EQ(st["claim_note"].value("reason", std::string()), std::string("relayed"));
    // 坏 JSON / 顶层非对象 / schema≠1 -> null。
    write("{bad");
    CHECK(f.body(f.send("GET", "/api/traffic/monitor/status"))["claim_note"].is_null());
    write("[1,2]");
    CHECK(f.body(f.send("GET", "/api/traffic/monitor/status"))["claim_note"].is_null());
    write(R"({"schema":2})");
    CHECK(f.body(f.send("GET", "/api/traffic/monitor/status"))["claim_note"].is_null());
}
}  // namespace

void test_relaunch_seam() {
    Fixture f;
    TestTrafficAgent agent;
    f.deps.traffic_agent = &agent; f.disp.set_deps(f.deps);
    agent.return_value = false;
    CHECK_EQ(f.send("POST", "/api/traffic/monitor/relaunch").status, 409);
    CHECK(agent.called.load());
    agent.return_value = true;
    const auto r = f.send("POST", "/api/traffic/monitor/relaunch");
    CHECK_EQ(r.status, 200);
    const auto j = Json::parse(r.body);
    CHECK_EQ(j.value("accepted", false), true);
}

void test_claim_seam() {
    Fixture f;
    TestClaimLauncher claim;
    f.deps.claim_launcher = &claim; f.disp.set_deps(f.deps);
    // 启动器缺失 -> 502(对齐 Python D4)。
    claim.resolved_path = "";
    CHECK_EQ(f.send("POST", "/api/traffic/monitor/claim").status, 502);
    // 执行被拒 -> 409, 工具侧人话输出原样转述。
    claim.resolved_path = "/tools/claim.cmd";
    claim.fixed = {false, 3, "工具在跑", false};
    const auto rejected = f.send("POST", "/api/traffic/monitor/claim");
    CHECK_EQ(rejected.status, 409);
    CHECK(Json::parse(rejected.body).value("detail", "").find("工具在跑") != std::string::npos);
    // 成功 -> 200, 退出码 + 输出原样回传。
    claim.fixed = {true, 0, "已重登记", false};
    const auto ok = f.send("POST", "/api/traffic/monitor/claim");
    CHECK_EQ(ok.status, 200);
    const auto j = Json::parse(ok.body);
    CHECK_EQ(j.value("exit_code", -1), 0);
    CHECK_EQ(j.value("output", ""), std::string("已重登记"));
    CHECK_EQ(claim.last_run, std::string("/tools/claim.cmd"));
}

void test_claim_provider_segment() {
    Fixture f;
    RecordingClaim claim;
    f.deps.claim_launcher = &claim; f.disp.set_deps(f.deps);

    // python provider -> 选 global_traffic_monitor 子段。
    auto py = f.cfg();
    py->traffic_source.provider = "global_traffic_monitor";
    py->traffic_source.global_traffic_monitor.tool_exe = "py-exe";
    py->traffic_source.global_traffic_monitor.tool_dir = "py-dir";
    f.reload(py);
    CHECK_EQ(f.send("POST", "/api/traffic/monitor/claim").status, 200);
    CHECK_EQ(claim.last_exe, std::string("py-exe"));
    CHECK_EQ(claim.last_dir, std::string("py-dir"));

    // cpp provider -> 选 global_traffic_monitor_cpp 子段。
    auto cpp = f.cfg();
    cpp->traffic_source.provider = "global_traffic_monitor_cpp";
    cpp->traffic_source.global_traffic_monitor_cpp.tool_exe = "cpp-exe";
    cpp->traffic_source.global_traffic_monitor_cpp.tool_dir = "cpp-dir";
    f.reload(cpp);
    CHECK_EQ(f.send("POST", "/api/traffic/monitor/claim").status, 200);
    CHECK_EQ(claim.last_exe, std::string("cpp-exe"));
    CHECK_EQ(claim.last_dir, std::string("cpp-dir"));
}

void test_tool_bridge_adapter() {
    httplib::Server stub;
    std::string got_auth, got_body;
    stub.Put("/config", [&](const httplib::Request& req, httplib::Response& res) {
        got_auth = req.get_header_value("Authorization");
        got_body = req.body;
        res.status = 200;
        res.set_content(R"({"ok":true})", "application/json");
    });
    const int port = stub.bind_to_any_port("127.0.0.1");
    CHECK(port > 0);
    std::thread stub_thread([&] { stub.listen_after_bind(); });

    auto_qb::test::ScopedTempDir temp{"auto-qb-tool-bridge"};
    const fs::path pointer = temp.path() / "pointer";
    const fs::path data = pointer / "data";
    fs::create_directories(data);
    std::ofstream(data / "monitor.token") << "secret-123";
    auto write_pointer = [&](const std::string& host) {
        std::ofstream(pointer / "endpoint.json") << Json{
            {"schema", 1}, {"host", host}, {"port", port},
            {"data_dir", data.string()}, {"token_path", (data / "monitor.token").string()}}.dump();
    };
    write_pointer("127.0.0.1");

    auto call = app::make_tool_bridge_call([] { return std::string("global_traffic_monitor_cpp"); },
                                           pointer.string());
    const auto resp = call("PUT", "/config", Json{{"sample_interval", 3}});
    CHECK_EQ(resp.status, 200);
    CHECK(got_auth.find("Bearer secret-123") != std::string::npos);
    CHECK(got_body.find("sample_interval") != std::string::npos);

    // 非回环 host: 指针被闸拦下, 不发请求 -> 空响应(路由收口 502 tool_unreachable)。
    write_pointer("10.0.0.1");
    const auto denied = call("PUT", "/config", Json::object());
    CHECK_EQ(denied.status, 0);

    // CRLF token: 控制字符闸拦下, 指针视为不可用, 不发请求。
    write_pointer("127.0.0.1");
    std::ofstream(data / "monitor.token") << "bad\r\ntoken";
    const auto bad_token = call("PUT", "/config", Json::object());
    CHECK_EQ(bad_token.status, 0);

    stub.stop();
    stub_thread.join();
}

void test_tool_bridge_loopback_validator() {
    CHECK(app::tool_bridge_is_loopback("localhost"));
    CHECK(app::tool_bridge_is_loopback("127.0.0.1"));
    CHECK(app::tool_bridge_is_loopback("[127.0.0.1]"));
    CHECK(app::tool_bridge_is_loopback("::1"));
    CHECK(app::tool_bridge_is_loopback("::ffff:127.0.0.1"));
    CHECK(!app::tool_bridge_is_loopback("127.evil.com"));
    CHECK(!app::tool_bridge_is_loopback("127.0.0.1.evil.com"));
    CHECK(!app::tool_bridge_is_loopback("127.0.0.1@evil"));
    CHECK(!app::tool_bridge_is_loopback("127.0.0.1\\evil"));
    CHECK(!app::tool_bridge_is_loopback("127.0.0.1\r\nevil"));
    CHECK(!app::tool_bridge_is_loopback("10.0.0.1"));
    CHECK(!app::tool_bridge_is_loopback(""));
}

void test_local_claim_launcher() {
    Fixture f;
#ifdef _WIN32
    const char* launcher = "claim.cmd";
#else
    const char* launcher = "claim.sh";
#endif
    const fs::path tool_dir = f.temp / "tools";
    fs::create_directories(tool_dir);
    std::ofstream(tool_dir / launcher) << "#!/bin/sh\n";

    app::LocalClaimLauncherPort port;
    // 隔离真实仓库的 tools 默认目录兜底: 种子钉在临时目录, 祖先链找不到仓库根。
    port.set_exe_seed(f.temp.string());
    // tool_dir 候选命中平台启动器。
    CHECK_EQ(port.resolve_claim("", tool_dir.string()), (tool_dir / launcher).string());

    // tool_exe 同目录优先于 tool_dir(同目录存在启动器时)。
    const fs::path exe_dir = f.temp / "exe";
    fs::create_directories(exe_dir);
    const fs::path exe = exe_dir / "tool.exe";
    std::ofstream(exe) << "x";
    std::ofstream(exe_dir / launcher) << "#!/bin/sh\n";
    CHECK_EQ(port.resolve_claim(exe.string(), tool_dir.string()), (exe_dir / launcher).string());
    // 同目录无启动器 -> 回落 tool_dir。
    fs::remove(exe_dir / launcher);
    CHECK_EQ(port.resolve_claim(exe.string(), tool_dir.string()), (tool_dir / launcher).string());

    // 无候选 / 无启动器 -> 空串(旧安装缺 claim 入口)。
    CHECK(port.resolve_claim("", "").empty());
    CHECK(port.resolve_claim(exe.string(), f.temp.string() + "/nope").empty());

    // tool_exe 本身是目录(不是规则文件) -> 该候选跳过。
    const fs::path dir_exe = f.temp / "dir_exe.exe";
    fs::create_directories(dir_exe);
    CHECK(port.resolve_claim(dir_exe.string(), tool_dir.string()) == (tool_dir / launcher).string());
    // 候选目录里 launcher 同名条目是目录(不是规则文件) -> 空串。
    const fs::path launcher_as_dir = f.temp / "dir_launcher" / launcher;
    fs::create_directories(launcher_as_dir);
    CHECK(port.resolve_claim("", launcher_as_dir.parent_path().string()).empty());

    // 注入 spawner: 透传路径, 成功/被拒/超时结果字段原样回传, 不真起进程。
    std::string last;
    app::LocalClaimLauncherPort spawn([&](const std::string& p) {
        last = p;
        return app::ClaimLaunchResult{true, 0, "已重登记", false};
    });
    const auto r = spawn.run("/x/claim.sh");
    CHECK_EQ(last, std::string("/x/claim.sh"));
    CHECK(r.ok && r.exit_code == 0 && r.output == "已重登记" && !r.timed_out);

    // 非 0 退出: ok=false, 退出码与人读输出透传。
    app::LocalClaimLauncherPort rejected([](const std::string&) {
        return app::ClaimLaunchResult{false, 3, "工具在跑", false};
    });
    const auto rj = rejected.run("/x/claim.sh");
    CHECK(!rj.ok && rj.exit_code == 3 && rj.output == "工具在跑" && !rj.timed_out);

    // 超时: ok=false, timed_out=true, 超时文案透传。
    app::LocalClaimLauncherPort timedout([](const std::string&) {
        return app::ClaimLaunchResult{false, -1, "重登记超时(30s 未结束)", true};
    });
    const auto rt = timedout.run("/x/claim.sh");
    CHECK(!rt.ok && rt.exit_code == -1 && rt.timed_out);
    CHECK(rt.output.find("超时") != std::string::npos);
}

#ifndef _WIN32
// POSIX 真实起进程用例: 成功退出 0 / 非 0 退出码与人读输出(含 stderr 合并)透传。
void test_real_claim_process_posix() {
    Fixture f;
    const fs::path dir = f.temp / "real_claim";
    fs::create_directories(dir);
    const fs::path ok = dir / "claim.sh";
    std::ofstream(ok) << "#!/bin/sh\necho 已重登记\n";
    const auto r = app::run_claim_process(ok.string());
    CHECK(r.ok);
    CHECK_EQ(r.exit_code, 0);
    CHECK(r.output.find("已重登记") != std::string::npos);

    const fs::path bad = dir / "fail.sh";
    std::ofstream(bad) << "#!/bin/sh\necho 工具在跑 >&2\nexit 3\n";
    const auto rj = app::run_claim_process(bad.string());
    CHECK(!rj.ok);
    CHECK_EQ(rj.exit_code, 3);
    CHECK(rj.output.find("工具在跑") != std::string::npos);
}
#endif

void test_local_traffic_agent() {
    bool desired = true, alive = true;
    app::LocalTrafficAgentPort agent([&] { return desired; }, [&] { return alive; });
    CHECK(agent.request_relaunch());
    desired = false;
    CHECK(!agent.request_relaunch());
    desired = true;
    alive = false;
    CHECK(!agent.request_relaunch());

    // 默认构造: 两个谓词缺省视为 true, 不伪造 false。
    app::LocalTrafficAgentPort default_agent;
    CHECK(default_agent.request_relaunch());
}

// desired 纯函数四条件真假组合: 全真才 true, 任一不满足 false。
void test_traffic_desired_pure() {
    auto make = [] {
        auto c = std::make_shared<auto_qb::contracts::ConfigView>();
        c->traffic_source.enabled = true;
        c->traffic_source.provider = "global_traffic_monitor";
        c->web.enabled = true;
        c->web.token = "secret";
        return c;
    };
    CHECK(app::traffic_desired(*make()));

    auto off_source = make(); off_source->traffic_source.enabled = false;
    CHECK(!app::traffic_desired(*off_source));
    auto bad_provider = make(); bad_provider->traffic_source.provider = "traffic_monitor";
    CHECK(!app::traffic_desired(*bad_provider));
    auto cpp_provider = make(); cpp_provider->traffic_source.provider = "global_traffic_monitor_cpp";
    CHECK(app::traffic_desired(*cpp_provider));
    auto off_web = make(); off_web->web.enabled = false;
    CHECK(!app::traffic_desired(*off_web));
    auto no_token = make(); no_token->web.token = "";
    CHECK(!app::traffic_desired(*no_token));
}

void test_tool_bridge_response_cap() {
    std::atomic<int> calls{0};
    httplib::Server stub;
    stub.Put("/config", [&](const httplib::Request&, httplib::Response& res) {
        ++calls;
        // 第 1 次超限; 第 2 次恰好等于上限, 应放行。
        const std::size_t n = calls == 1 ? app::kMaxBridgeResponseBytes + 1 : app::kMaxBridgeResponseBytes;
        res.status = 200;
        res.set_content(std::string(n, 'x'), "application/json");
    });
    const int port = stub.bind_to_any_port("127.0.0.1");
    CHECK(port > 0);
    std::thread stub_thread([&] { stub.listen_after_bind(); });

    auto_qb::test::ScopedTempDir temp{"auto-qb-tool-bridge-cap"};
    const fs::path pointer = temp.path() / "pointer";
    const fs::path data = pointer / "data";
    fs::create_directories(data);
    std::ofstream(data / "monitor.token") << "secret-123";
    std::ofstream(pointer / "endpoint.json") << Json{
        {"schema", 1}, {"host", "127.0.0.1"}, {"port", port},
        {"data_dir", data.string()}, {"token_path", (data / "monitor.token").string()}}.dump();

    auto call = app::make_tool_bridge_call([] { return std::string("global_traffic_monitor_cpp"); },
                                           pointer.string());
    const auto over = call("PUT", "/config", Json::object());
    // 超限拒绝转发, 不静默截断。
    CHECK_EQ(over.status, 502);
    CHECK(over.body.find("超限") != std::string::npos);

    const auto within = call("PUT", "/config", Json::object());
    // 恰好等于上限: 放行透传 200。
    CHECK_EQ(within.status, 200);
    CHECK_EQ(within.body.size(), app::kMaxBridgeResponseBytes);

    stub.stop();
    stub_thread.join();
}

// 发现按 provider 选指针目录: python provider 只读 global-traffic-monitor, cpp provider 只读
// global-traffic-monitor-cpp; traffic_monitor/其余 provider 不走工具桥。
void test_tool_bridge_discover_by_provider() {
    EnvGuard env;
    auto_qb::test::ScopedTempDir temp{"auto-qb-tool-bridge-home"};
    const fs::path home = temp.path();
#ifdef _WIN32
    env.set("LOCALAPPDATA", home.string());
#else
    env.set("XDG_DATA_HOME", home.string());
    env.set("HOME", home.string());
#endif
    auto write_pointer = [&](const fs::path& dir, int port, const std::string& secret) {
        const fs::path data = dir / "data";
        fs::create_directories(data);
        std::ofstream(data / "monitor.token") << secret;
        std::ofstream(dir / "endpoint.json") << Json{
            {"schema", 1}, {"host", "127.0.0.1"}, {"port", port},
            {"data_dir", data.string()}, {"token_path", (data / "monitor.token").string()}}.dump();
    };
    const fs::path py_dir = home / "global-traffic-monitor";
    const fs::path cpp_dir = home / "global-traffic-monitor-cpp";
    write_pointer(py_dir, 18081, "secret-py");
    write_pointer(cpp_dir, 18082, "secret-cpp");

    const auto py = app::discover_tool_endpoint("global_traffic_monitor", "");
    CHECK(py.has_value());
    if (py) {
        CHECK_EQ(py->base_url, std::string("http://127.0.0.1:18081"));
        CHECK_EQ(py->token, std::string("secret-py"));
    }
    const auto cpp = app::discover_tool_endpoint("global_traffic_monitor_cpp", "");
    CHECK(cpp.has_value());
    if (cpp) {
        CHECK_EQ(cpp->base_url, std::string("http://127.0.0.1:18082"));
        CHECK_EQ(cpp->token, std::string("secret-cpp"));
    }
    CHECK(!app::discover_tool_endpoint("traffic_monitor", "").has_value());
    CHECK(!app::discover_tool_endpoint("", "").has_value());
}

// 指针全字段(version/pid/autostart_registered/autostart_error/data_dir/token_path)原样保留。
void test_tool_bridge_endpoint_full_fields() {
    auto_qb::test::ScopedTempDir temp{"auto-qb-tool-bridge-fields"};
    const fs::path pointer = temp.path() / "pointer";
    const fs::path data = pointer / "data";
    fs::create_directories(data);
    std::ofstream(data / "monitor.token") << "secret-123";
    std::ofstream(pointer / "endpoint.json") << Json{
        {"schema", 1}, {"host", "127.0.0.1"}, {"port", 18090},
        {"data_dir", data.string()}, {"token_path", (data / "monitor.token").string()},
        {"version", "1.2.3"}, {"pid", 4321},
        {"autostart_registered", true}, {"autostart_error", "launch failed: boom"}}.dump();

    const auto ep = app::discover_tool_endpoint("global_traffic_monitor", pointer.string());
    CHECK(ep.has_value());
    if (ep) {
        CHECK_EQ(ep->base_url, std::string("http://127.0.0.1:18090"));
        CHECK_EQ(ep->token, std::string("secret-123"));
        CHECK_EQ(ep->token_path, (data / "monitor.token").string());
        CHECK_EQ(ep->data_dir, data.string());
        CHECK_EQ(ep->version, std::string("1.2.3"));
        CHECK_EQ(ep->pid, std::int64_t(4321));
        CHECK(ep->autostart_registered);
        CHECK_EQ(ep->autostart_error, std::string("launch failed: boom"));
    }
}

int main() {
    test_status_python_parity();
    test_validation_table();
    test_honest_degradation_and_503();
    test_tool_proxy_table_and_202();
    test_dat_and_rows_import();
    test_notify_gate_and_command_truth();
    test_notify_extras_forwarded();
    test_command_whitelist();
    test_http_entry_parity();
    test_dat_path_and_size_bounds();
    test_notify_monotonic_concurrent_and_bridge();
    test_app_wiring_integration();
    test_status_truth_and_ready_gate();
    test_status_state_matrix();
    test_ready_gate_token_missing();
    test_write_endpoints_gated_when_not_ready();
    test_ready_autostart_passthrough_and_nonjson_status();
    test_deferred_note();
    test_relaunch_seam();
    test_claim_seam();
    test_claim_provider_segment();
    test_tool_bridge_adapter();
    test_tool_bridge_loopback_validator();
    test_local_claim_launcher();
#ifndef _WIN32
    test_real_claim_process_posix();
#endif
    test_local_traffic_agent();
    test_traffic_desired_pure();
    test_tool_bridge_response_cap();
    test_tool_bridge_discover_by_provider();
    test_tool_bridge_endpoint_full_fields();
    return auto_qb::test::finish("web_routes_traffic_monitor");
}
