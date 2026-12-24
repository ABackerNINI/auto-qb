#include "test_framework.hpp"

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include <httplib.h>

#if defined(_WIN32)
#include <winsock2.h>
#include <ws2tcpip.h>
#else
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>
#endif

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/web_ports.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/webui/module.hpp"

using namespace std::chrono_literals;

namespace {

using auto_qb::contracts::HttpResponse;
using auto_qb::contracts::WebConfigView;
using auto_qb::contracts::WebHttpServer;
using auto_qb::contracts::WebJson;
using auto_qb::platform::HttpServer;
using auto_qb::webui::StaticWebReadModel;
using auto_qb::webui::WebRuntimeOptions;
using auto_qb::webui::WebuiModule;
namespace contracts = auto_qb::contracts;

struct ApiResponse {
    int status = 0;
    std::string body;
    WebJson json;
    bool parsed = false;
};

struct SseCapture {
    std::mutex mutex;
    std::condition_variable cv;
    std::string data;
    bool done = false;

    void append(const char* data, std::size_t size) {
        std::lock_guard<std::mutex> lock(mutex);
        this->data.append(data, size);
        cv.notify_all();
    }
};

WebJson state_fixture() {
    WebJson state;
    state["connected"] = true;
    state["paused"] = false;
    state["torrents"] = 3;
    state["groups"] = WebJson::array({WebJson::object({{"name", "g1"}})});
    state["search_rev"] = 42;
    state["server"] = {{"connection_status", "connected"}};
    state["totals"] = {{"dl_speed", 123}};
    return state;
}

std::unique_ptr<WebuiModule> make_module(
    int port = 0,
    const std::string& token = "secret-token",
    bool skip_local = true,
    std::shared_ptr<auto_qb::contracts::WebReadModelPort> model = nullptr,
    WebRuntimeOptions options = {}) {
    auto_qb::contracts::WebConfigView config;
    config.enabled = true;
    config.host = "127.0.0.1";
    config.port = port;
    config.token = token;
    config.skip_local_verify = skip_local;
    if (!model) {
        auto static_model = std::make_shared<StaticWebReadModel>(state_fixture());
        WebJson tree;
        tree["web"]["token"] = "plain-token";
        tree["qbittorrent"]["password"] = "plain-password";
        static_model->set_config_tree(tree);
        model = std::move(static_model);
    }
    if (options.max_stream_lifetime_seconds == 0.0) {
        options.max_stream_lifetime_seconds = 0.35;
        options.event_keepalive_seconds = 0.05;
    }
    auto module = std::make_unique<WebuiModule>(
        config,
        std::move(model),
        nullptr,
        std::move(options),
        [](const std::string& host, int bound_port) {
            return std::make_unique<HttpServer>(host, bound_port);
        });
    const auto started = module->start(false);
    if (!started.ok) {
        throw std::runtime_error("WebUI start failed: " + started.error);
    }
    return module;
}

ApiResponse request(WebuiModule& module,
                    const std::string& method,
                    const std::string& path,
                    const std::string& body = "",
                    const httplib::Headers& headers = {}) {
    httplib::Client client("127.0.0.1", module.port());
    client.set_connection_timeout(1, 0);
    client.set_read_timeout(3, 0);

    httplib::Result result;
    if (method == "GET") {
        result = client.Get(path, headers);
    } else if (method == "POST") {
        result = client.Post(path, headers, body, "application/json");
    } else if (method == "PUT") {
        result = client.Put(path, headers, body, "application/json");
    } else if (method == "DELETE") {
        result = client.Delete(path, headers);
    }

    ApiResponse response;
    if (!result) {
        response.status = 0;
        response.body = httplib::to_string(result.error());
        return response;
    }
    response.status = result->status;
    response.body = result->body;
    try {
        response.json = WebJson::parse(result->body);
        response.parsed = true;
    } catch (...) {
        response.parsed = false;
    }
    return response;
}

httplib::Headers bearer(const std::string& token) {
    return {{"Authorization", "Bearer " + token}};
}

std::string wait_for_sse(WebuiModule& module,
                         const std::string& path,
                         const httplib::Headers& headers,
                         std::size_t minimum_bytes) {
    SseCapture capture;
    std::thread reader([&] {
        httplib::Client client("127.0.0.1", module.port());
        client.set_connection_timeout(1, 0);
        client.set_read_timeout(3, 0);
        auto result = client.Get(
            path, headers,
            [&capture](const char* data, std::size_t size) {
                capture.append(data, size);
                return true;
            });
        std::lock_guard<std::mutex> lock(capture.mutex);
        capture.done = true;
        capture.cv.notify_all();
        (void)result;
    });

    {
        std::unique_lock<std::mutex> lock(capture.mutex);
        capture.cv.wait_for(lock, 2s, [&] {
            return capture.done || capture.data.size() >= minimum_bytes;
        });
    }
    reader.join();

    std::lock_guard<std::mutex> lock(capture.mutex);
    return capture.data;
}

struct ReservedPort {
    int port = 0;
    int fd = -1;
};

ReservedPort reserve_port() {
#if defined(_WIN32)
    WSADATA data;
    WSAStartup(MAKEWORD(2, 2), &data);
#endif
    ReservedPort result;
    result.fd = socket(AF_INET, SOCK_STREAM, 0);
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    address.sin_port = 0;
    bind(result.fd, reinterpret_cast<sockaddr*>(&address), sizeof(address));
    listen(result.fd, 1);
    socklen_t length = sizeof(address);
    getsockname(result.fd, reinterpret_cast<sockaddr*>(&address), &length);
    result.port = ntohs(address.sin_port);
    return result;
}

void close_reserved(ReservedPort& reserved) {
    if (reserved.fd < 0) return;
#if defined(_WIN32)
    closesocket(reserved.fd);
    WSACleanup();
#else
    close(reserved.fd);
#endif
    reserved.fd = -1;
}

void test_web_config_parsing() {
    const auto json = WebJson::parse(R"({
        "enabled": true,
        "host": " 127.0.0.1 ",
        "port": 8080,
        "token": "ascii-token",
        "skip_local_verify": true,
        "skip_check_menu": true,
        "ctx_menu": {"enabled": true}
    })");
    const auto config = auto_qb::config_runtime::parse_web_config(json);
    CHECK(config.enabled);
    CHECK_EQ(config.host, std::string("127.0.0.1"));
    CHECK_EQ(config.port, 8080);
    CHECK_EQ(config.token, std::string("ascii-token"));
    CHECK(config.skip_local_verify);
    CHECK(config.skip_check_menu);
    CHECK(config.ctx_menu_json.find("\"enabled\"") != std::string::npos);
}

void test_state_health_version_and_config() {
    auto web = make_module();

    const auto health = request(*web, "GET", "/healthz");
    if (health.status != 200) {
        std::cerr << "[WEBUI-DEBUG] /healthz status=" << health.status
                  << " body=" << health.body << "\n";
    }
    CHECK_EQ(health.status, 200);
    CHECK(health.json.contains("version"));
    CHECK(health.json["version"].is_string());

    const auto version = request(*web, "GET", "/api/version");
    CHECK_EQ(version.status, 200);
    CHECK_EQ(version.json.value("schema_version", 0), 1);

    const auto status = request(*web, "GET", "/api/status");
    CHECK_EQ(status.status, 200);
    CHECK(status.json.contains("connected"));
    CHECK(status.json.contains("paused"));
    CHECK(status.json.contains("torrents"));
    CHECK(status.json.contains("groups"));
    CHECK(status.json.contains("version"));
    CHECK(status.json.contains("traffic"));
    CHECK(status.json.contains("search_rev"));
    CHECK_EQ(status.json.value("torrents", -1), 3);
    CHECK_EQ(status.json.value("groups", -1), 1);
    CHECK_EQ(status.json.value("search_rev", -1), 42);

    const auto state = request(*web, "GET", "/api/state");
    CHECK_EQ(state.status, 200);
    CHECK(state.json.contains("status"));
    CHECK(state.json["status"].is_object());
    CHECK_EQ(state.json["status"].value("torrents", -1), 3);
    CHECK(state.json.contains("groups"));
    CHECK(state.json["groups"].is_array());
    CHECK_EQ(state.json["groups"].size(), 1U);
    CHECK(state.json.contains("server"));
    CHECK(state.json["server"].is_object());
    CHECK(state.json.contains("totals"));
    CHECK(state.json["totals"].is_object());
    CHECK_EQ(state.json["totals"].value("dl_speed", 0), 123);

    const auto config = request(*web, "GET", "/api/config", "", bearer("secret-token"));
    CHECK_EQ(config.status, 200);
    CHECK(config.json.contains("tree"));
    CHECK_EQ(config.json["tree"]["web"].value("token", std::string()), "********");
    CHECK_EQ(config.json["tree"]["qbittorrent"].value("password", std::string()),
             "********");
    CHECK_EQ(config.json.value("mask_sentinel", std::string()), "********");

    const auto flags = request(*web, "GET", "/api/webui/flags", "", bearer("secret-token"));
    CHECK_EQ(flags.status, 200);
    CHECK(flags.json.contains("skip_check_menu"));
    CHECK(flags.json.contains("qb_traffic_enabled"));
    CHECK(flags.json.contains("relocate_enabled"));
    CHECK(flags.json.contains("ctx_menu"));
}

void test_auth_host_origin_and_tickets() {
    auto token_web = make_module(0, "secret-token", false);

    CHECK_EQ(request(*token_web, "GET", "/api/state").status, 401);
    CHECK_EQ(request(*token_web, "GET", "/api/state", "", bearer("wrong")).status, 401);
    CHECK_EQ(request(*token_web, "GET", "/api/state", "", bearer("secret-token")).status,
             200);

    const auto public_config = request(*token_web, "GET", "/api/config/public");
    CHECK_EQ(public_config.status, 200);
    CHECK_EQ(public_config.json["web"].value("skip_local_verify", true), false);

    auto local_web = make_module(0, "", true);
    const httplib::Headers evil_host{{"Host", "evil.example"}};
    CHECK_EQ(request(*local_web, "GET", "/api/state", "", evil_host).status, 403);

    const httplib::Headers cross_origin{
        {"Host", "127.0.0.1:" + std::to_string(local_web->port())},
        {"Origin", "https://evil.example"}};
    CHECK_EQ(request(*local_web, "POST", "/api/commands", "{}", cross_origin).status,
             403);

    const httplib::Headers same_origin{
        {"Host", "127.0.0.1:" + std::to_string(local_web->port())},
        {"Origin", "http://127.0.0.1:" + std::to_string(local_web->port())}};
    CHECK_EQ(request(*local_web, "POST", "/api/commands",
                     R"({"type":"ping"})", same_origin).status, 202);

    // Credentials bypass Host/Origin CSRF gate.
    const httplib::Headers token_evil_host{
        {"Host", "evil.example"}, {"Authorization", "Bearer secret-token"}};
    CHECK_EQ(request(*token_web, "GET", "/api/state", "", token_evil_host).status, 200);

    const auto ticket_response =
        request(*token_web, "POST", "/api/events/ticket", "", bearer("secret-token"));
    CHECK_EQ(ticket_response.status, 200);
    CHECK(ticket_response.json.contains("ticket"));
    const std::string ticket = ticket_response.json.value("ticket", "");
    CHECK(!ticket.empty());

    const std::string stream = wait_for_sse(
        *token_web, "/api/events?ticket=" + ticket, {}, 20);
    CHECK(stream.find("event: hello") != std::string::npos);
    CHECK(stream.find("data: {\"ok\":true}") != std::string::npos);

    // Ticket is single-use and the stream route does not accept a reused one.
    const auto reused = request(*token_web, "GET", "/api/events?ticket=" + ticket);
    CHECK_EQ(reused.status, 401);
}

void test_commands_and_invalid_json() {
    auto web = make_module();

    const auto invalid = request(*web, "POST", "/api/commands", "{not-json",
                                 bearer("secret-token"));
    CHECK_EQ(invalid.status, 400);

    const auto missing_type = request(*web, "POST", "/api/commands",
                                      R"({"payload":{}})", bearer("secret-token"));
    CHECK_EQ(missing_type.status, 400);

    const auto accepted = request(
        *web, "PUT", "/api/config",
        R"({"tree":{"web":{"port":8080,"token":"abc"}}})", bearer("secret-token"));
    CHECK_EQ(accepted.status, 202);
    CHECK(accepted.json.contains("command_id"));
    const std::string config_id = accepted.json.value("command_id", "");
    CHECK(!config_id.empty());

    auto command = web->drain_command();
    CHECK(command.has_value());
    CHECK_EQ(command->type, std::string("save_config"));
    CHECK(command->payload.contains("tree"));
    web->complete_command(command->id, {{"applied", true}}, "");

    const auto result = request(*web, "GET", "/api/cmd/" + command->id, "",
                                bearer("secret-token"));
    CHECK_EQ(result.status, 200);
    CHECK_EQ(result.json.value("status", std::string()), std::string("completed"));
    CHECK(result.json["result"].value("applied", false));

    const auto pending = request(*web, "GET", "/api/cmd/does-not-exist", "",
                                bearer("secret-token"));
    CHECK_EQ(pending.status, 200);
    CHECK_EQ(pending.json.value("status", std::string()), std::string("pending"));

    const auto generic = request(
        *web, "POST", "/api/commands", R"({"type":"ping","payload":{}})",
        bearer("secret-token"));
    CHECK_EQ(generic.status, 202);
    auto ping = web->drain_command();
    CHECK(ping.has_value());
    web->complete_command(ping->id, {{"pong", true}}, "");
}

void test_sse_event_frame_and_keepalive() {
    WebRuntimeOptions options;
    options.event_keepalive_seconds = 0.03;
    options.max_stream_lifetime_seconds = 0.25;
    auto web = make_module(0, "secret-token", false, nullptr, options);

    std::thread publisher([&] {
        std::this_thread::sleep_for(80ms);
        web->publish_event("custom", {{"answer", 42}});
    });

    const std::string stream = wait_for_sse(
        *web, "/api/events?ticket=" +
                  request(*web, "POST", "/api/events/ticket", "",
                          bearer("secret-token"))
                      .json.value("ticket", ""),
        {}, 40);
    publisher.join();

    CHECK(stream.find("event: hello") != std::string::npos);
    CHECK(stream.find(": keepalive") != std::string::npos);
    CHECK(stream.find("event: custom") != std::string::npos);
    CHECK(stream.find("data: {\"answer\":42}") != std::string::npos);
}

auto_qb::contracts::WebHttpServerFactory test_http_factory() {
    return [](const std::string& host, int port) {
        return std::make_unique<HttpServer>(host, port);
    };
}

void test_bind_failure_and_stop_restart() {
    const auto http_factory = test_http_factory();
    ReservedPort occupied = reserve_port();
    auto_qb::contracts::WebConfigView config;
    config.enabled = true;
    config.host = "127.0.0.1";
    config.port = occupied.port;
    config.token = "x";

    WebuiModule first(config, nullptr, nullptr, {}, http_factory);
    const auto failed = first.start(false);
    CHECK(!failed.ok);
    CHECK_EQ(failed.port, 0);
    CHECK(!failed.error.empty());
    close_reserved(occupied);

    ReservedPort free_port = reserve_port();
    const int free_port_number = free_port.port;
    close_reserved(free_port);
    config.port = free_port_number;
    WebuiModule second(config, nullptr, nullptr, {}, http_factory);
    const auto started = second.start(false);
    if (!started.ok) {
        std::cerr << "[WEBUI-DEBUG] restart failed: " << started.error << "\n";
    }
    CHECK(started.ok);
    CHECK(second.running());
    CHECK_EQ(second.port(), free_port_number);
    second.stop();
    CHECK(!second.running());

    const auto restarted = second.start(false);
    CHECK(restarted.ok);
    CHECK(second.running());
}

class FailingHttpServer final : public WebHttpServer {
public:
    explicit FailingHttpServer(std::string error) : error_(std::move(error)) {}

    bool start(std::string& error) override {
        error = error_;
        return false;
    }
    void stop() override {}
    bool running() const override { return false; }
    int port() const override { return 0; }
    void add_route(const std::string&, const std::string&,
                   contracts::WebHttpHandler, bool) override {}
    void add_sse_route(const std::string&, contracts::WebHttpAuthGuard,
                       contracts::WebSseHandler) override {}
    void set_auth_guard(contracts::WebHttpAuthGuard) override {}
    void set_payload_limit(std::size_t) override {}
    void set_read_timeout_seconds(double) override {}

private:
    std::string error_;
};

void test_apply_config_hot_reload_and_bind_failure() {
    auto model = std::make_shared<StaticWebReadModel>();
    WebConfigView initial;
    initial.enabled = false;
    initial.host = "127.0.0.1";
    initial.port = 0;
    initial.token = "old-token";

    WebRuntimeOptions options;
    auto web = std::make_unique<WebuiModule>(
        initial, model, nullptr, options, test_http_factory());
    CHECK(!web->running());

    WebConfigView token_change = initial;
    token_change.token = "new-token";
    const auto token_result = web->apply_config(token_change);
    CHECK(token_result.changed);
    CHECK(!token_result.restart_required);
    CHECK(token_result.error.empty());
    CHECK_EQ(web->config().token, std::string("new-token"));
    CHECK(!web->running());

    // Invalid ctx JSON is isolated from the other live settings.
    token_change.ctx_menu_json = "{not-json";
    const auto bad_ctx_result = web->apply_config(token_change);
    CHECK(bad_ctx_result.changed);
    CHECK(!bad_ctx_result.restart_required);
    CHECK(bad_ctx_result.error.empty());
    CHECK(web->ctx_menu().is_null());

    ReservedPort first_port = reserve_port();
    const int first_port_number = first_port.port;
    close_reserved(first_port);
    WebConfigView enable = token_change;
    enable.ctx_menu_json = R"({"main":{"order":["a"]}})";
    enable.enabled = true;
    enable.port = first_port_number;
    const auto enable_result = web->apply_config(enable);
    if (!enable_result.error.empty()) {
        std::cerr << "[WEBUI-DEBUG] enable failed: " << enable_result.error << "\n";
    }
    CHECK(enable_result.changed);
    CHECK(enable_result.restart_required);
    CHECK(enable_result.error.empty());
    CHECK(web->running());
    CHECK_EQ(web->port(), first_port_number);
    CHECK(web->ctx_menu().is_object());

    const auto old_auth = request(
        *web, "GET", "/api/state", "", bearer("old-token"));
    CHECK_EQ(old_auth.status, 401);
    const auto new_auth = request(
        *web, "GET", "/api/state", "", bearer("new-token"));
    CHECK_EQ(new_auth.status, 200);

    ReservedPort second_port = reserve_port();
    const int second_port_number = second_port.port;
    close_reserved(second_port);
    WebConfigView port_change = enable;
    port_change.port = second_port_number;
    const auto port_result = web->apply_config(port_change);
    CHECK(port_result.restart_required);
    CHECK(port_result.error.empty());
    CHECK(web->running());
    CHECK_EQ(web->port(), second_port_number);

    ReservedPort occupied = reserve_port();
    WebConfigView bind_failure = port_change;
    bind_failure.port = occupied.port;
    const auto failed_result = web->apply_config(bind_failure);
    CHECK(failed_result.restart_required);
    CHECK(!failed_result.error.empty());
    CHECK(!web->running());
    close_reserved(occupied);
}

void test_event_bus_backpressure_and_subscriber_cleanup() {
    WebRuntimeOptions options;
    options.event_queue_max = 2;
    options.event_keepalive_seconds = 0.03;
    options.max_stream_lifetime_seconds = 0.25;
    auto web = make_module(0, "", true, nullptr, options);

    auto& events = web->events();
    const auto first = events.subscribe();
    const auto second = events.subscribe();
    CHECK_EQ(events.subscriber_count(), 2U);

    events.publish("a", {{"n", 1}});
    events.publish("b", {{"n", 2}});
    events.publish("c", {{"n", 3}});
    events.publish("d", {{"n", 4}});
    events.publish("e", {{"n", 5}});
    // The bounded queue is per subscriber; each slow consumer drops its own
    // three newest events after the first two queued events.
    CHECK_EQ(events.dropped_count(), 6U);

    const auto first_event = events.wait_for(first, 0.1);
    CHECK(first_event.has_value());
    CHECK_EQ(first_event->value("type", std::string()), std::string("a"));
    const auto second_event = events.wait_for(second, 0.1);
    CHECK(second_event.has_value());
    CHECK_EQ(second_event->value("type", std::string()), std::string("a"));
    events.unsubscribe(first);
    events.unsubscribe(second);
    CHECK_EQ(events.subscriber_count(), 0U);

    const std::string ticket1 =
        request(*web, "POST", "/api/events/ticket").json.value("ticket", "");
    const std::string ticket2 =
        request(*web, "POST", "/api/events/ticket").json.value("ticket", "");
    CHECK(!ticket1.empty());
    CHECK(!ticket2.empty());

    std::string stream1;
    std::string stream2;
    std::thread reader1([&] {
        stream1 = wait_for_sse(*web, "/api/events?ticket=" + ticket1, {}, 45);
    });
    std::thread reader2([&] {
        stream2 = wait_for_sse(*web, "/api/events?ticket=" + ticket2, {}, 45);
    });

    for (int i = 0; i < 100 && web->event_subscriber_count() < 2; ++i) {
        std::this_thread::sleep_for(10ms);
    }
    CHECK_EQ(web->event_subscriber_count(), 2U);
    web->publish_event("broadcast", {{"ok", true}});
    reader1.join();
    reader2.join();

    CHECK(stream1.find("event: broadcast") != std::string::npos);
    CHECK(stream1.find("\"ok\":true") != std::string::npos);
    CHECK(stream2.find("event: broadcast") != std::string::npos);
    CHECK(stream2.find("\"ok\":true") != std::string::npos);

    for (int i = 0; i < 100 && web->event_subscriber_count() != 0; ++i) {
        std::this_thread::sleep_for(10ms);
    }
    CHECK_EQ(web->event_subscriber_count(), 0U);
}

void test_ticket_ttl_quota_and_credential_fallback() {
    WebRuntimeOptions options;
    options.event_ticket_ttl_seconds = 0.08;
    options.event_keepalive_seconds = 0.02;
    options.max_stream_lifetime_seconds = 0.18;
    auto token_web = make_module(0, "secret-token", false, nullptr, options);

    double now = 100.0;
    token_web->set_monotonic_clock([&] { return now; });
    const std::string ticket = token_web->issue_event_ticket(0.08);
    CHECK(!ticket.empty());
    now += 0.09;
    CHECK(!token_web->consume_event_ticket(ticket));

    const std::string expired_stream = wait_for_sse(
        *token_web, "/api/events?ticket=" + ticket, bearer("secret-token"), 20);
    CHECK(expired_stream.find("event: hello") != std::string::npos);

    auto local_web = make_module(0, "", true, nullptr, options);
    local_web->set_monotonic_clock([&] { return now; });
    const std::string local_ticket = local_web->issue_event_ticket(0.08);
    now += 0.09;
    const std::string local_fallback = wait_for_sse(
        *local_web, "/api/events?ticket=" + local_ticket, {}, 20);
    CHECK(local_fallback.find("event: hello") != std::string::npos);

    WebRuntimeOptions quota_options;
    quota_options.event_ticket_ttl_seconds = 30.0;
    auto quota_web = make_module(0, "", true, nullptr, quota_options);
    std::vector<std::string> tickets;
    for (int i = 0; i < 64; ++i) {
        tickets.push_back(quota_web->issue_event_ticket(30.0));
        CHECK(!tickets.back().empty());
    }
    CHECK(quota_web->issue_event_ticket(30.0).empty());
}

}  // namespace

int main() {
    test_web_config_parsing();
    test_state_health_version_and_config();
    test_auth_host_origin_and_tickets();
    test_commands_and_invalid_json();
    test_sse_event_frame_and_keepalive();
    test_bind_failure_and_stop_restart();
    test_apply_config_hot_reload_and_bind_failure();
    test_event_bus_backpressure_and_subscriber_cleanup();
    test_ticket_ttl_quota_and_credential_fallback();
    return auto_qb::test::finish("webui");
}
