#include "test_framework.hpp"

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iomanip>
#include <memory>
#include <mutex>
#include <optional>
#include <stdexcept>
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
#include "auto_qb/contracts/error_event_ring.hpp"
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
    httplib::Headers headers;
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
    WebRuntimeOptions options = {},
    std::shared_ptr<auto_qb::contracts::WebCommandPort> commands = nullptr) {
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
        std::move(commands),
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
                    const httplib::Headers& headers = {},
                    bool decompress = true) {
    httplib::Client client("127.0.0.1", module.port());
    client.set_connection_timeout(1, 0);
    client.set_read_timeout(3, 0);
    client.set_compress(false);
    client.set_decompress(decompress);

    httplib::Result result;
    if (method == "GET") {
        result = client.Get(path, headers);
    } else if (method == "POST") {
        result = client.Post(path, headers, body, "application/json");
    } else if (method == "PUT") {
        result = client.Put(path, headers, body, "application/json");
    } else if (method == "HEAD") {
        result = client.Head(path, headers);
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
    response.headers = result->headers;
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

class CountingStateModel final : public StaticWebReadModel {
public:
    WebJson state_snapshot() override {
        snapshots.fetch_add(1, std::memory_order_relaxed);
        return StaticWebReadModel::state_snapshot();
    }

    std::atomic<int> snapshots{0};
};

std::string gzip_decompress(const std::string& input) {
    // The production encoder uses valid gzip stored blocks (BTYPE=00).
    // Keeping this decoder test-only avoids an extra zlib build dependency.
    if (input.size() < 18 ||
        static_cast<unsigned char>(input[0]) != 0x1F ||
        static_cast<unsigned char>(input[1]) != 0x8B ||
        static_cast<unsigned char>(input[2]) != 8) {
        throw std::runtime_error("invalid gzip header");
    }

    std::size_t pos = 10;
    const unsigned char flags =
        static_cast<unsigned char>(input[3]);
    if (flags & 0x04) {
        const std::uint16_t extra_len =
            static_cast<std::uint16_t>(
                static_cast<unsigned char>(input[pos]) |
                (static_cast<unsigned char>(input[pos + 1]) << 8));
        pos += 2 + extra_len;
    }
    if (flags & 0x08) {
        while (pos < input.size() && input[pos] != '\0') ++pos;
        ++pos;
    }
    if (flags & 0x10) {
        while (pos < input.size() && input[pos] != '\0') ++pos;
        ++pos;
    }
    if (flags & 0x02) pos += 2;

    std::string output;
    bool final_block = false;
    while (!final_block) {
        if (pos + 4 > input.size()) {
            throw std::runtime_error("truncated gzip block header");
        }
        const unsigned char header =
            static_cast<unsigned char>(input[pos++]);
        final_block = (header & 0x01) != 0;
        if ((header >> 1) & 0x03) {
            throw std::runtime_error("expected stored gzip block");
        }
        const std::uint16_t length =
            static_cast<std::uint16_t>(
                static_cast<unsigned char>(input[pos]) |
                (static_cast<unsigned char>(input[pos + 1]) << 8));
        pos += 2;
        const std::uint16_t inverse =
            static_cast<std::uint16_t>(
                static_cast<unsigned char>(input[pos]) |
                (static_cast<unsigned char>(input[pos + 1]) << 8));
        pos += 2;
        if (static_cast<std::uint16_t>(~length) != inverse ||
            pos + length > input.size()) {
            throw std::runtime_error("invalid gzip block length");
        }
        output.append(input.data() + pos, length);
        pos += length;
    }
    return output;
}

std::string response_header(const httplib::Headers& headers,
                            const std::string& name) {
    const auto it = headers.find(name);
    return it == headers.end() ? std::string() : it->second;
}

const WebJson* find_json_row(const WebJson& rows,
                             const std::string& key,
                             const std::string& value) {
    if (!rows.is_array()) return nullptr;
    for (const auto& row : rows) {
        if (row.is_object() && row.contains(key) &&
            row.at(key).is_string() &&
            row.at(key).get<std::string>() == value) {
            return &row;
        }
    }
    return nullptr;
}

void test_state_rid_view_delta_cache_gzip_and_validation() {
    auto model = std::make_shared<CountingStateModel>();
    WebJson initial;
    initial["rid"] = 10;
    initial["status"] = {
        {"connected", true}, {"search_rev", 10}, {"groups", 1}};
    initial["groups"] = WebJson::array({WebJson::object(
        {{"key", "g1"}, {"name", "Group One"}, {"count", 1}})});
    initial["torrents"] = WebJson::array({WebJson::object(
        {{"hash", "h1"}, {"name", "old-name"}, {"size", 1},
         {"category", "movie"},
         {"metadata", WebJson::object({{"a", 1}, {"b", 2}})},
         {"tags", WebJson::array({"a", "b"})},
         {"cleared", "old-value"}})});
    initial["singles"] = WebJson::array({"h1"});
    initial["shows"] = {
        {"list", WebJson::array({WebJson::object(
             {{"key", "s1"}, {"title", "Show One"}})})},
        {"unrecognized", WebJson::array()}};
    initial["server"] = {{"connection_status", "connected"}};
    initial["totals"] = {{"dl_speed", 123}};
    initial["password"] = "plain-secret";
    initial["tracker_url"] = "http://user:plain-url-secret@tracker.example/x";
    model->set_state(initial);
    model->set_state_revision(10);

    auto web = make_module(0, "", true, model);

    const auto full = request(
        *web, "GET", "/api/state?view=group");
    CHECK_EQ(full.status, 200);
    CHECK(full.json.value("full", false));
    CHECK_EQ(full.json.value("rid", -1LL), 10LL);
    CHECK(full.json.contains("groups"));
    CHECK(full.json.contains("torrents"));
    CHECK(full.json.contains("singles"));
    CHECK(!full.json.contains("shows"));
    CHECK(full.json.contains("status"));
    CHECK_EQ(full.json["status"].value("torrents", -1), 1);
    CHECK(full.body.find("plain-secret") == std::string::npos);
    CHECK(full.body.find("plain-url-secret") == std::string::npos);
    CHECK(full.body.find("********") != std::string::npos);

    const auto current = request(
        *web, "GET", "/api/state?rid=10&view=group");
    CHECK_EQ(current.status, 200);
    CHECK_EQ(current.json.value("updated", true), false);
    CHECK_EQ(current.json.value("full", true), false);
    CHECK(!current.json.contains("groups"));
    CHECK(!current.json.contains("delta"));
    CHECK(!current.json.contains("removed"));

    WebJson revised;
    revised["rid"] = 11;
    revised["status"] = {
        {"connected", true}, {"search_rev", 11}, {"groups", 1}};
    revised["groups"] = initial["groups"];
    revised["torrents"] = WebJson::array({
        WebJson::object({
            {"hash", "h1"}, {"name", "new-name"}, {"size", 2},
            {"category", "movie"},
            {"metadata", WebJson::object({{"a", 1}, {"b", 3}})},
            {"tags", WebJson::array({"a", "c"})},
            {"cleared", nullptr}}),
        WebJson::object({{"hash", "h2"}, {"name", "added"}, {"size", 3}})});
    revised["singles"] = WebJson::array({"h1", "h2"});
    revised["shows"] = initial["shows"];
    revised["server"] = initial["server"];
    revised["totals"] = initial["totals"];
    model->set_state(revised);
    model->set_state_revision(11);

    const auto delta = request(
        *web, "GET", "/api/state?rid=10&view=torrent");
    CHECK_EQ(delta.status, 200);
    CHECK_EQ(delta.json.value("full", true), false);
    CHECK(delta.json.contains("delta"));
    CHECK(delta.json["delta"].contains("torrents"));
    CHECK(delta.json["delta"].contains("singles"));
    CHECK(!delta.json["delta"].contains("groups"));
    const WebJson* h1 = find_json_row(
        delta.json["delta"]["torrents"], "hash", "h1");
    CHECK(h1 != nullptr);
    if (h1) {
        CHECK_EQ(h1->value("name", std::string()), std::string("new-name"));
        CHECK_EQ(h1->value("size", -1), 2);
        // Unchanged mutable fields must not be emitted as patch fields.
        CHECK(!h1->contains("category"));
        // Nested objects and scalar arrays are replaced as whole top-level
        // values; explicit JSON null clears a field.
        CHECK(h1->contains("metadata"));
        CHECK_EQ(h1->at("metadata").at("b").get<int>(), 3);
        CHECK(h1->contains("tags"));
        CHECK_EQ(h1->at("tags").size(), 2U);
        CHECK_EQ(h1->at("tags")[1].get<std::string>(), std::string("c"));
        CHECK(h1->contains("cleared"));
        CHECK(h1->at("cleared").is_null());
    }
    const WebJson* h2 = find_json_row(
        delta.json["delta"]["torrents"], "hash", "h2");
    CHECK(h2 != nullptr);
    CHECK(delta.json["delta"]["singles"].is_array());
    bool saw_h2_single = false;
    for (const auto& value : delta.json["delta"]["singles"]) {
        saw_h2_single |= value.is_string() && value.get<std::string>() == "h2";
    }
    CHECK(saw_h2_single);

    WebJson removed_state;
    removed_state["rid"] = 12;
    removed_state["status"] = revised["status"];
    removed_state["groups"] = revised["groups"];
    removed_state["torrents"] = WebJson::array({
        WebJson::object({{"hash", "h2"}, {"name", "added"}, {"size", 3}})});
    removed_state["singles"] = WebJson::array({"h2"});
    removed_state["shows"] = revised["shows"];
    removed_state["server"] = revised["server"];
    removed_state["totals"] = revised["totals"];
    model->set_state(removed_state);
    model->set_state_revision(12);

    const auto removed_delta = request(
        *web, "GET", "/api/state?rid=10&view=torrent");
    CHECK_EQ(removed_delta.status, 200);
    CHECK(removed_delta.json.contains("removed"));
    bool removed_h1_torrent = false;
    bool removed_h1_single = false;
    for (const auto& value : removed_delta.json["removed"]["torrents"]) {
        removed_h1_torrent |= value.is_string() &&
                             value.get<std::string>() == "h1";
    }
    for (const auto& value : removed_delta.json["removed"]["singles"]) {
        removed_h1_single |= value.is_string() &&
                             value.get<std::string>() == "h1";
    }
    CHECK(removed_h1_torrent);
    CHECK(removed_h1_single);
    CHECK(find_json_row(removed_delta.json["delta"]["torrents"],
                        "hash", "h2") != nullptr);

    const auto show_full = request(
        *web, "GET", "/api/state?rid=0&view=show");
    CHECK_EQ(show_full.status, 200);
    CHECK(show_full.json.value("full", false));
    CHECK(show_full.json.contains("shows"));
    CHECK(show_full.json.contains("groups"));
    CHECK(show_full.json.contains("singles"));
    CHECK(show_full.json.contains("torrents"));

    const auto future = request(
        *web, "GET", "/api/state?rid=999&view=group");
    CHECK_EQ(future.status, 200);
    CHECK(future.json.value("full", false));

    const int snapshots_before = model->snapshots.load();
    const auto cache1 = request(
        *web, "GET", "/api/state?rid=12&view=group");
    const auto cache2 = request(
        *web, "GET", "/api/state?rid=12&view=group");
    CHECK_EQ(cache1.status, 200);
    CHECK_EQ(cache2.status, 200);
    CHECK_EQ(cache1.body, cache2.body);
    CHECK_EQ(model->snapshots.load(), snapshots_before + 1);

    const std::string etag = response_header(cache1.headers, "ETag");
    CHECK(!etag.empty());
    const auto not_modified = request(
        *web, "GET", "/api/state?rid=12&view=group", "",
        {{"If-None-Match", etag}});
    CHECK_EQ(not_modified.status, 304);
    CHECK(not_modified.body.empty());
    // Server-Timing diagnostic: miss reports generation time, hit/304 report 0.000.
    const std::string miss_timing =
        response_header(cache1.headers, "Server-Timing");
    CHECK(miss_timing.rfind("state;dur=", 0) == 0);
    const double miss_dur_ms =
        std::stod(miss_timing.substr(std::string("state;dur=").size()));
    CHECK(miss_dur_ms >= 0.0);
    // Format is pinned to three decimals: state;dur=<digits>.<3 digits>.
    {
        const std::string dur =
            miss_timing.substr(std::string("state;dur=").size());
        const auto dot = dur.find('.');
        bool format_ok = dot != std::string::npos && dot > 0 &&
                         dot + 4 == dur.size();
        if (format_ok) {
            for (std::size_t i = 0; i < dur.size(); ++i) {
                if (i == dot) continue;
                if (dur[i] < '0' || dur[i] > '9') format_ok = false;
            }
        }
        CHECK(format_ok);
    }
    CHECK_EQ(response_header(cache2.headers, "Server-Timing"),
             std::string("state;dur=0.000"));
    CHECK_EQ(response_header(not_modified.headers, "Server-Timing"),
             std::string("state;dur=0.000"));

    const auto invalid_rid = request(*web, "GET", "/api/state?rid=abc");
    CHECK_EQ(invalid_rid.status, 422);
    CHECK_EQ(invalid_rid.json.value("code", std::string()),
             std::string("invalid_rid"));
    const auto invalid_view = request(*web, "GET", "/api/state?view=bogus");
    CHECK_EQ(invalid_view.status, 400);
    CHECK_EQ(invalid_view.json.value("code", std::string()),
             std::string("invalid_state_view"));
    const auto invalid_delta =
        request(*web, "GET", "/api/state?delta=maybe");
    CHECK_EQ(invalid_delta.status, 422);
    const auto huge_rid = request(
        *web, "GET",
        "/api/state?rid=999999999999999999999999");
    CHECK_EQ(huge_rid.status, 422);

    std::atomic<int> concurrency_failures{0};
    std::vector<std::thread> threads;
    for (int i = 0; i < 16; ++i) {
        threads.emplace_back([&] {
            for (int j = 0; j < 20; ++j) {
                const auto response = request(
                    *web, "GET",
                    "/api/state?rid=12&view=group");
                if (response.status != 200 ||
                    !response.json.contains("status")) {
                    concurrency_failures.fetch_add(1);
                }
            }
        });
    }
    for (auto& thread : threads) thread.join();
    CHECK_EQ(concurrency_failures.load(), 0);

    auto gzip_model = std::make_shared<StaticWebReadModel>();
    WebJson large;
    large["rid"] = 1;
    large["status"] = {{"groups", 200}};
    large["groups"] = WebJson::array();
    for (int i = 0; i < 200; ++i) {
        large["groups"].push_back(WebJson::object(
            {{"key", "group-" + std::to_string(i)},
             {"name", std::string(120, 'x')}}));
    }
    gzip_model->set_state(large);
    gzip_model->set_state_revision(1);
    auto gzip_web = make_module(0, "", true, gzip_model);

    const auto plain = request(
        *gzip_web, "GET", "/api/state?rid=0", "",
        {{"Accept-Encoding", "identity"}});
    CHECK_EQ(plain.status, 200);
    CHECK(plain.headers.count("Content-Encoding") == 0);
    const auto compressed = request(
        *gzip_web, "GET", "/api/state?rid=0", "",
        {{"Accept-Encoding", "gzip"}}, false);
    CHECK_EQ(compressed.status, 200);
    CHECK_EQ(response_header(compressed.headers, "Content-Encoding"),
             std::string("gzip"));
    CHECK_EQ(response_header(compressed.headers, "Vary"),
             std::string("Accept-Encoding"));
    CHECK(compressed.body.size() >= 10);
    CHECK_EQ(static_cast<unsigned char>(compressed.body[0]), 0x1F);
    CHECK_EQ(static_cast<unsigned char>(compressed.body[1]), 0x8B);
    const std::string decompressed = gzip_decompress(compressed.body);
    CHECK_EQ(decompressed, plain.body);

    const auto small_gzip = request(
        *web, "GET", "/api/state?rid=12&view=group", "",
        {{"Accept-Encoding", "gzip"}});
    CHECK_EQ(small_gzip.status, 200);
    CHECK(small_gzip.headers.count("Content-Encoding") == 0);
}

void test_log_err_schema_preview_and_static_files() {
    namespace fs = std::filesystem;

    const fs::path temp_root =
        fs::temp_directory_path() /
        ("auto-qb-webui-parity-" +
         std::to_string(
             std::chrono::steady_clock::now().time_since_epoch().count()));
    fs::create_directories(temp_root);
    const fs::path log_path = temp_root / "auto-qb.log";
    {
        std::ofstream out(log_path, std::ios::binary | std::ios::trunc);
        out << "2026-12-25 10:00:00 [INFO] auto_qb: start\n"
               "2026-12-25 10:00:01 [ERROR] auto_qb: something failed\n"
               "Traceback (most recent call last):\n"
               "  File x.py line 1\n"
               "2026-12-25 10:00:02 [WARNING] auto_qb: later\n";
    }

    WebRuntimeOptions options;
    options.log_file_path = log_path.string();
    options.log_format =
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s";
    options.errlog_handler =
        [](const contracts::HttpRequest& request) -> HttpResponse {
            int after = 0;
            if (request.query.count("after")) {
                after = std::stoi(request.query.at("after"));
            }
            WebJson items = WebJson::array();
            for (int seq = 1; seq <= 2; ++seq) {
                if (seq > after) {
                    items.push_back({
                        {"seq", seq},
                        {"ts", "2026-12-25T10:00:0" + std::to_string(seq)},
                        {"level", seq == 1 ? "ERROR" : "WARNING"},
                        {"title", "title-" + std::to_string(seq)},
                        {"detail", "detail-" + std::to_string(seq)},
                        {"src", "test"},
                    });
                }
            }
            WebJson body;
            body["items"] = std::move(items);
            body["last"] = 2;
            HttpResponse response;
            response.status = 200;
            response.content_type = "application/json; charset=utf-8";
            response.body = body.dump();
            return response;
        };

    auto web = make_module(0, "secret-token", true, nullptr, options);

    const auto log_all = request(*web, "GET", "/api/log");
    CHECK_EQ(log_all.status, 200);
    CHECK(log_all.json["lines"].is_array());
    // Python filters blank lines; the exception's physical continuation
    // lines remain separate entries and follow the matching ERROR record.
    CHECK_EQ(log_all.json["lines"].size(), 5U);
    CHECK_EQ(log_all.json.value("file", std::string()), log_path.string());

    const auto log_error =
        request(*web, "GET", "/api/log?level=ERROR&lines=200");
    CHECK_EQ(log_error.status, 200);
    CHECK_EQ(log_error.json["lines"].size(), 3U);
    const auto log_line = [&](std::size_t index) -> std::string {
        const auto& lines = log_error.json["lines"];
        if (index >= lines.size()) return "<missing>";
        const auto& value = lines[index];
        return value.is_string() ? value.get<std::string>()
                                 : "<non-string>";
    };
    CHECK(log_line(0).find("ERROR") != std::string::npos);
    CHECK(log_line(1).find("Traceback") != std::string::npos);
    CHECK(log_line(2).find("File x.py") != std::string::npos);

    const auto zero_lines = request(*web, "GET", "/api/log?lines=0");
    CHECK_EQ(zero_lines.status, 200);
    CHECK_EQ(zero_lines.json["lines"].size(), 5U);

    const auto negative_lines =
        request(*web, "GET", "/api/log?lines=-10");
    CHECK_EQ(negative_lines.status, 200);
    CHECK_EQ(negative_lines.json["lines"].size(), 5U);

    const auto bad_lines = request(*web, "GET", "/api/log?lines=abc");
    CHECK_EQ(bad_lines.status, 400);
    CHECK_EQ(bad_lines.json.value("code", std::string()),
             std::string("invalid_lines"));

    const fs::path boundary_log = temp_root / "log-boundary.log";
    {
        std::ofstream out(boundary_log,
                          std::ios::binary | std::ios::trunc);
        for (int i = 1; i <= 2005; ++i) {
            out << "2026-12-25 10:00:" << std::setw(2) << std::setfill('0')
                << (i % 60) << " [INFO] app: boundary-" << i << '\n';
        }
    }
    web->set_log_sources(
        boundary_log.string(),
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s");

    const auto min_lines = request(*web, "GET", "/api/log?lines=10");
    CHECK_EQ(min_lines.status, 200);
    CHECK_EQ(min_lines.json["lines"].size(), 10U);

    const auto max_lines =
        request(*web, "GET", "/api/log?lines=2000");
    CHECK_EQ(max_lines.status, 200);
    CHECK_EQ(max_lines.json["lines"].size(), 2000U);
    CHECK(max_lines.json["lines"].front().get<std::string>()
              .find("boundary-6") != std::string::npos);
    CHECK(max_lines.json["lines"].back().get<std::string>()
              .find("boundary-2005") != std::string::npos);

    const auto huge_lines =
        request(*web, "GET", "/api/log?lines=999999999");
    CHECK_EQ(huge_lines.status, 200);
    CHECK_EQ(huge_lines.json["lines"].size(), 2000U);

    web->set_log_sources(
        boundary_log.string(),
        "%(asctime)s %(name)s: %(message)s");
    const auto missing_level_format = request(
        *web, "GET", "/api/log?level=INFO&lines=2000");
    CHECK_EQ(missing_level_format.status, 200);
    CHECK_EQ(missing_level_format.json["lines"].size(), 2000U);
    CHECK(!missing_level_format.json.value("note", std::string()).empty());

    web->set_log_sources(boundary_log.string(), "[");
    const auto invalid_regex_format = request(
        *web, "GET", "/api/log?level=INFO&lines=2000");
    CHECK_EQ(invalid_regex_format.status, 200);
    CHECK_EQ(invalid_regex_format.json["lines"].size(), 2000U);
    CHECK(!invalid_regex_format.json.value("note", std::string()).empty());

    web->set_log_sources(
        log_path.string(),
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s");

    const auto err_all = request(*web, "GET", "/api/errlog");
    CHECK_EQ(err_all.status, 200);
    CHECK_EQ(err_all.json["items"].size(), 2U);
    CHECK_EQ(err_all.json.value("last", 0), 2);

    const auto err_after = request(*web, "GET", "/api/errlog?after=1");
    CHECK_EQ(err_after.status, 200);
    CHECK_EQ(err_after.json["items"].size(), 1U);
    CHECK_EQ(err_after.json["items"][0].value("seq", 0), 2);

    const auto negative_after =
        request(*web, "GET", "/api/errlog?after=-1");
    CHECK_EQ(negative_after.status, 200);
    CHECK_EQ(negative_after.json["items"].size(), 2U);

    const auto bad_after = request(*web, "GET", "/api/errlog?after=abc");
    CHECK_EQ(bad_after.status, 400);
    CHECK_EQ(bad_after.json.value("code", std::string()),
             std::string("invalid_after"));

    const auto preview_unavailable = request(
        *web, "POST", "/api/config/preview",
        R"({"tree":{"config":{"web":{"port":8081}}}})");
    CHECK_EQ(preview_unavailable.status, 501);
    CHECK_EQ(preview_unavailable.json.value("code", std::string()),
             std::string("config_preview_unavailable"));

    // Schema projection.
    auto schema_model = std::make_shared<StaticWebReadModel>();
    WebJson schema_tree = WebJson::parse(R"({
      "schema_version": 8,
      "data_dir": "/var/lib/auto-qb",
      "logging": {"level": "INFO"},
      "notify": {
        "min_level": "INFO",
        "channels": [{"type": "platform", "enabled": true}]
      },
      "web": {
        "host": "127.0.0.1",
        "token": "plain-secret-token",
        "transfer": {"targets": [{
          "name": "qbit",
          "password": "target-password",
          "api_key": "target-api-key",
          "path_map": [{"from": "/downloads", "to": "/data/downloads"}]
        }]}
      },
      "add_episode_tags": ["episode", "shorts"]
    })");
    schema_model->set_config_tree(schema_tree);

    WebRuntimeOptions schema_options;
    schema_options.claimed_config_sections = {
        {"webui", WebJson::array({"webui"})}};
    auto schema_web =
        make_module(0, "secret-token", true, schema_model, schema_options);
    const auto schema = request(*schema_web, "GET", "/api/config/schema");
    CHECK_EQ(schema.status, 200);
    CHECK(schema.json["groups"].is_array());
    CHECK(schema.json["levels"]["claimed_sections"].contains("webui"));
    CHECK(schema.body.find("plain-secret-token") == std::string::npos);

    auto json_string = [](const WebJson& object, const char* key) {
        if (!object.contains(key) || !object.at(key).is_string()) {
            return std::string();
        }
        return object.at(key).get<std::string>();
    };
    const WebJson* web_group = nullptr;
    for (const auto& group : schema.json["groups"]) {
        if (json_string(group, "key") == "web") web_group = &group;
    }
    CHECK(web_group != nullptr);
    const WebJson* token_field = nullptr;
    const WebJson* host_field = nullptr;
    std::function<void(const WebJson&)> find_schema_fields =
        [&](const WebJson& fields) {
            if (!fields.is_array()) return;
            for (const auto& field : fields) {
                const std::string path = json_string(field, "path");
                if (path == "web.token") token_field = &field;
                if (path == "web.host") host_field = &field;
                if (field.contains("fields")) find_schema_fields(field["fields"]);
            }
        };
    if (web_group) find_schema_fields((*web_group)["fields"]);
    CHECK(token_field != nullptr);
    CHECK(host_field != nullptr);
    if (token_field) {
        CHECK(token_field->value("sensitive", false));
        CHECK_EQ(json_string(*token_field, "default"),
                 std::string(""));
    }
    if (host_field) {
        CHECK_EQ(json_string(*host_field, "type"),
                 std::string("string"));
        CHECK_EQ(json_string(*host_field, "default"),
                 std::string("127.0.0.1"));
    }

    std::vector<const WebJson*> grouped_fields;
    std::function<void(const WebJson&)> collect_group_fields =
        [&](const WebJson& fields) {
            if (!fields.is_array()) return;
            for (const auto& field : fields) {
                grouped_fields.push_back(&field);
                if (field.contains("fields")) {
                    collect_group_fields(field["fields"]);
                }
            }
        };
    collect_group_fields(schema.json["groups"]);

    auto find_group_field = [&](const std::string& wanted) -> const WebJson* {
        for (const WebJson* field : grouped_fields) {
            if (json_string(*field, "path") == wanted) return field;
        }
        return nullptr;
    };
    auto find_flat_field = [&](const std::string& wanted) -> const WebJson* {
        if (!schema.json["fields"].is_array()) return nullptr;
        for (const auto& field : schema.json["fields"]) {
            if (json_string(field, "path") == wanted) return &field;
        }
        return nullptr;
    };
    auto enum_contains = [](const WebJson& field,
                           const std::string& value) {
        if (!field.contains("enum") || !field["enum"].is_array()) return false;
        for (const auto& item : field["enum"]) {
            if (item.is_string() && item.get<std::string>() == value) {
                return true;
            }
        }
        return false;
    };

    CHECK(find_group_field("data_dir") != nullptr);
    CHECK(find_group_field("data_dir")->value("readonly", false));
    CHECK(find_group_field("schema_version") != nullptr);
    CHECK(find_group_field("schema_version")->value("readonly", false));

    const WebJson* log_level = find_group_field("logging.level");
    CHECK(log_level != nullptr);
    CHECK(log_level->contains("enum"));
    CHECK_EQ(log_level->at("enum").size(), 5U);
    CHECK(enum_contains(*log_level, "DEBUG"));
    CHECK(enum_contains(*log_level, "CRITICAL"));

    const WebJson* notify_level =
        find_group_field("notify.min_level");
    CHECK(notify_level != nullptr);
    CHECK_EQ(notify_level->at("enum").size(), 3U);
    CHECK(enum_contains(*notify_level, "INFO"));
    CHECK(enum_contains(*notify_level, "WARNING"));
    CHECK(enum_contains(*notify_level, "ERROR"));
    CHECK(!enum_contains(*notify_level, "DEBUG"));
    CHECK(!enum_contains(*notify_level, "CRITICAL"));

    CHECK(schema.json["constants"]["notify_levels"].is_array());
    CHECK_EQ(schema.json["constants"]["notify_levels"].size(), 3U);
    CHECK_EQ(
        schema.json["constants"]["notify_levels"][0].get<std::string>(),
        std::string("INFO"));
    CHECK(schema.json["constants"]["notify_channels"].is_array());
    CHECK_EQ(schema.json["constants"]["notify_channels"].size(), 1U);
    CHECK_EQ(
        schema.json["constants"]["notify_channels"][0].get<std::string>(),
        std::string("platform"));

    const WebJson* channels = find_group_field("notify.channels");
    CHECK(channels != nullptr);
    CHECK_EQ(json_string(*channels, "type"), std::string("array"));
    CHECK_EQ(json_string(*channels, "items_type"),
             std::string("object"));
    const WebJson* channel_type =
        find_group_field("notify.channels[].type");
    CHECK(channel_type != nullptr);
    CHECK_EQ(channel_type->at("enum").size(), 1U);
    CHECK(enum_contains(*channel_type, "platform"));

    const WebJson* targets =
        find_group_field("web.transfer.targets");
    CHECK(targets != nullptr);
    CHECK_EQ(json_string(*targets, "type"), std::string("array"));
    CHECK_EQ(json_string(*targets, "items_type"),
             std::string("object"));

    const WebJson* target_name =
        find_group_field("web.transfer.targets[].name");
    CHECK(target_name != nullptr);
    const WebJson* target_password =
        find_group_field("web.transfer.targets[].password");
    CHECK(target_password != nullptr);
    CHECK(target_password->value("sensitive", false));
    const WebJson* target_api_key =
        find_group_field("web.transfer.targets[].api_key");
    CHECK(target_api_key != nullptr);
    CHECK(target_api_key->value("sensitive", false));

    const WebJson* path_map =
        find_group_field("web.transfer.targets[].path_map");
    CHECK(path_map != nullptr);
    CHECK_EQ(json_string(*path_map, "type"), std::string("array"));
    CHECK_EQ(json_string(*path_map, "items_type"),
             std::string("object"));
    const WebJson* path_from =
        find_group_field("web.transfer.targets[].path_map[].from");
    CHECK(path_from != nullptr);
    const WebJson* path_to =
        find_group_field("web.transfer.targets[].path_map[].to");
    CHECK(path_to != nullptr);

    const WebJson* tags = find_group_field("add_episode_tags");
    CHECK(tags != nullptr);
    CHECK_EQ(json_string(*tags, "items_type"), std::string("string"));

    for (const std::string path : {
             "web.transfer.targets[].password",
             "web.transfer.targets[].api_key",
             "web.transfer.targets[].path_map[].from",
             "notify.channels[].type",
             "notify.min_level",
             "schema_version"}) {
        const WebJson* flat = find_flat_field(path);
        CHECK(flat != nullptr);
        if (!flat) continue;
        CHECK(flat->contains("path"));
        CHECK_EQ(json_string(*flat, "path"), path);
    }
    const WebJson* flat_password =
        find_flat_field("web.transfer.targets[].password");
    CHECK(flat_password != nullptr);
    CHECK(flat_password->value("sensitive", false));
    const WebJson* flat_channel_type =
        find_flat_field("notify.channels[].type");
    CHECK(flat_channel_type != nullptr);
    CHECK(flat_channel_type->contains("enum"));
    CHECK_EQ(flat_channel_type->at("enum").size(), 1U);
    const WebJson* flat_path_map =
        find_flat_field("web.transfer.targets[].path_map");
    CHECK(flat_path_map != nullptr);
    CHECK_EQ(json_string(*flat_path_map, "items_type"),
             std::string("object"));

    // Static files, SPA fallback, traversal and HEAD.
    const fs::path static_root = temp_root / "static";
    const fs::path atlas = static_root / "atlas";
    fs::create_directories(atlas / "assets");
    {
        std::ofstream out(static_root / "index.html",
                         std::ios::binary | std::ios::trunc);
        out << "<html>root spa</html>";
    }
    {
        std::ofstream out(atlas / "index.html",
                         std::ios::binary | std::ios::trunc);
        out << "<html>atlas __AQB_V__</html>";
    }
    {
        std::ofstream out(atlas / "assets" / "app.js",
                         std::ios::binary | std::ios::trunc);
        out << "console.log('atlas');";
    }
    {
        std::ofstream out(static_root / ".hidden",
                         std::ios::binary | std::ios::trunc);
        out << "hidden";
    }
    const fs::path outside_file = temp_root / "outside.txt";
    {
        std::ofstream out(outside_file,
                         std::ios::binary | std::ios::trunc);
        out << "outside secret";
    }

    WebRuntimeOptions static_options;
    static_options.static_dir = static_root.string();
    auto static_web =
        make_module(0, "secret-token", true, nullptr, static_options);

    const auto root_redirect = request(*static_web, "GET", "/");
    CHECK_EQ(root_redirect.status, 307);
    CHECK_EQ(response_header(root_redirect.headers, "Location"),
             std::string("/atlas/"));

    const std::string static_version =
        static_web->static_fingerprint();
    CHECK(!static_version.empty());

    const auto atlas_index = request(*static_web, "GET", "/atlas/");
    CHECK_EQ(atlas_index.status, 200);
    CHECK(atlas_index.body.find("atlas") != std::string::npos);
    CHECK(atlas_index.body.find("__AQB_V__") == std::string::npos);
    CHECK(atlas_index.body.find(static_version) != std::string::npos);
    CHECK_EQ(response_header(atlas_index.headers, "Cache-Control"),
             std::string("no-cache"));

    const auto atlas_nested_route =
        request(*static_web, "GET", "/atlas/client/route");
    CHECK_EQ(atlas_nested_route.status, 200);
    CHECK(atlas_nested_route.body.find("atlas") != std::string::npos);
    CHECK(atlas_nested_route.body.find("root spa") ==
          std::string::npos);

    const fs::path app_asset_path = atlas / "assets" / "app.js";
    const auto asset =
        request(*static_web, "GET",
                "/atlas/assets/app.js?v=" + static_version);
    CHECK_EQ(asset.status, 200);
    CHECK(asset.body.find("atlas") != std::string::npos);
    CHECK(response_header(asset.headers, "Content-Type")
              .find("javascript") != std::string::npos);
    CHECK(!response_header(asset.headers, "ETag").empty());
    CHECK_EQ(response_header(asset.headers, "Cache-Control"),
             std::string("public, max-age=31536000, immutable"));
    const std::string original_asset_body = asset.body;

    const auto stale_version_asset =
        request(*static_web, "GET", "/atlas/assets/app.js?v=stale");
    CHECK_EQ(stale_version_asset.status, 200);
    CHECK_EQ(response_header(stale_version_asset.headers,
                             "Cache-Control"),
             std::string("no-cache"));

    const std::string asset_etag =
        response_header(asset.headers, "ETag");
    const auto conditional_asset = request(
        *static_web, "GET",
        "/atlas/assets/app.js?v=" + static_version, "",
        {{"If-None-Match", asset_etag}});
    CHECK_EQ(conditional_asset.status, 304);
    CHECK(conditional_asset.body.empty());

    const auto head_asset =
        request(*static_web, "HEAD", "/atlas/assets/app.js");
    CHECK_EQ(head_asset.status, 200);
    CHECK(head_asset.body.empty());
    CHECK_EQ(response_header(head_asset.headers, "Content-Length"),
             std::to_string(asset.body.size()));
    CHECK_EQ(response_header(head_asset.headers, "ETag"), asset_etag);
    CHECK(!response_header(head_asset.headers, "Last-Modified").empty());

    // F13: changing the contents of an existing hashed asset must change
    // the fingerprint; a constant/name-only version would fail the new
    // immutable URL and HTML substitution assertions.  The production
    // mount computes once, so the test explicitly exercises rescan/reload.
    {
        std::ofstream changed(app_asset_path,
                              std::ios::binary | std::ios::trunc);
        changed << "console.log('content-changed-after-r2');";
    }
    static_web->set_static_dir(static_root.string());
    const std::string changed_version =
        static_web->static_fingerprint();
    CHECK(!changed_version.empty());
    CHECK(changed_version != static_version);

    const auto changed_asset = request(
        *static_web, "GET",
        "/atlas/assets/app.js?v=" + changed_version);
    CHECK_EQ(changed_asset.status, 200);
    CHECK(changed_asset.body != original_asset_body);
    CHECK(changed_asset.body.find("content-changed-after-r2") !=
          std::string::npos);
    CHECK_EQ(response_header(changed_asset.headers, "Cache-Control"),
             std::string("public, max-age=31536000, immutable"));

    const auto previous_version_asset = request(
        *static_web, "GET",
        "/atlas/assets/app.js?v=" + static_version);
    CHECK_EQ(previous_version_asset.status, 200);
    CHECK(previous_version_asset.body.find(
              "content-changed-after-r2") != std::string::npos);
    CHECK_EQ(response_header(previous_version_asset.headers,
                             "Cache-Control"),
             std::string("no-cache"));

    const auto changed_index = request(*static_web, "GET", "/atlas/");
    CHECK_EQ(changed_index.status, 200);
    CHECK(changed_index.body.find("__AQB_V__") ==
          std::string::npos);
    CHECK(changed_index.body.find(changed_version) !=
          std::string::npos);
    CHECK(changed_index.body.find(static_version) ==
          std::string::npos);

    const auto spa = request(*static_web, "GET", "/some/client/route");
    CHECK_EQ(spa.status, 200);
    CHECK(spa.body.find("root spa") != std::string::npos);
    CHECK(spa.body.find("atlas __AQB_V__") == std::string::npos);

    const auto encoded_traversal =
        request(*static_web, "GET", "/%2e%2e/outside.txt");
    CHECK(encoded_traversal.status == 403 ||
          encoded_traversal.status == 404);

    const auto dotfile = request(*static_web, "GET", "/.hidden");
    CHECK(dotfile.status == 403 || dotfile.status == 404);

    const auto unknown_api = request(*static_web, "GET", "/api/does-not-exist");
    CHECK_EQ(unknown_api.status, 404);
    CHECK_EQ(unknown_api.json.value("code", std::string()),
             std::string("not_found"));

    const auto unknown_api_post = request(
        *static_web, "POST", "/api/does-not-exist", "{}");
    CHECK_EQ(unknown_api_post.status, 404);
    CHECK_EQ(unknown_api_post.json.value("code", std::string()),
             std::string("not_found"));

    const auto static_post =
        request(*static_web, "POST", "/atlas/assets/app.js", "{}");
    CHECK_EQ(static_post.status, 405);

    std::error_code symlink_error;
    fs::create_symlink(outside_file, static_root / "escape-link",
                       symlink_error);
    if (!symlink_error) {
        const auto symlink_escape =
            request(*static_web, "GET", "/escape-link");
        CHECK(symlink_escape.status == 403 ||
              symlink_escape.status == 404);
    }

    WebRuntimeOptions missing_options;
    missing_options.static_dir = (temp_root / "missing-frontend").string();
    auto missing_web =
        make_module(0, "secret-token", true, nullptr, missing_options);
    const auto missing_static = request(*missing_web, "GET", "/anything");
    CHECK_EQ(missing_static.status, 404);

    std::error_code remove_error;
    fs::remove_all(temp_root, remove_error);
}

void test_readonly_parity_routes() {
    auto model = std::make_shared<StaticWebReadModel>(
        WebJson::parse(R"JSON({
            "search_rev": 42,
            "server": {"connection_status": "connected", "dl_info_speed": 100},
            "groups": [{"name": "Movies", "count": 2, "torrents": 2}],
            "category_paths": {
                "Movies": "/movies",
                "TV": "/tv",
                "Unknown": "/unknown",
                "EmptyPath": ""
            },
            "categories": {
                "Movies": {"save_path": "/movies"},
                "TV": {"save_path": "/tv"},
                "EmptyPath": {"save_path": ""},
                "MissingPath": {}
            },
            "tags": ["movies", "site-x", "tv", "zE01", "zE01-02"],
            "auto_managed_tags": {
                "exact": ["site-x"],
                "patterns": ["zE\\d+(?:-\\d+)?"]
            },
            "speed": {
                "curve_enabled": true,
                "curve_target": {"upload_kib": 10, "download_kib": 20},
                "current": {"upload_limit": 11, "download_limit": 22},
                "alt_on": null,
                "alt_current": null
            },
            "torrents": [
                {
                    "hash": "hash-alpha",
                    "name": "Alpha Movie",
                    "category": "Movies",
                    "tags": ["movies", "site-x"],
                    "save_path": "/data/alpha",
                    "tracker": "https://tracker-user:tracker-pass@tracker.example/announce?passkey=alpha-passkey&token=alpha-token&authkey=alpha-auth",
                    "magnet_uri": "magnet:?xt=urn:btih:alpha-hash&tr=https%3A%2F%2Ftracker.example%2Fannounce%3Fpasskey%3Dencoded-passkey",
                    "state": "downloading",
                    "downloaded": 100,
                    "uploaded": 10,
                    "download_speed": 5,
                    "upload_speed": 1,
                    "dl_limit": 0,
                    "up_limit": 0
                },
                {
                    "hash": "hash-beta",
                    "name": "Beta Show",
                    "category": "TV",
                    "tags": ["tv", "zE01"],
                    "save_path": "/data/beta",
                    "state": "pausedDL",
                    "downloaded": 200,
                    "uploaded": 20,
                    "download_speed": 0,
                    "upload_speed": 0
                },
                {
                    "hash": "hash-gamma",
                    "name": "Gamma.Delta 中文测试",
                    "category": "Movies",
                    "tags": ["movies", "zE01-02"],
                    "save_path": "/data/gamma",
                    "files": [
                        "/data/gamma/Season 01/Episode.03.mkv",
                        {"path": "/data/gamma/path-object/Part.04.mkv"},
                        {"name": "NameOnly.05.mkv"},
                        {"file_name": "FileNameOnly.06.mkv"},
                        {"path": "", "name": "", "file_name": ""},
                        ""
                    ],
                    "state": "uploading",
                    "downloaded": 300,
                    "uploaded": 30,
                    "download_speed": 0,
                    "upload_speed": 7
                },
                {
                    "hash": "hash-unknown",
                    "name": "Unknown Category",
                    "category": "Unknown",
                    "tags": [],
                    "save_path": "/data/unknown",
                    "state": "error"
                }
            ]
        })JSON"));
    auto web = make_module(0, "secret-token", true, model, {});

    const auto groups = request(*web, "GET", "/api/groups");
    CHECK_EQ(groups.status, 200);
    CHECK(groups.json.contains("groups"));
    CHECK_EQ(groups.json["groups"].size(), 1U);
    CHECK_EQ(groups.json["groups"][0]["name"], std::string("Movies"));

    const auto empty_search = request(*web, "GET", "/api/search");
    CHECK_EQ(empty_search.status, 200);
    CHECK_EQ(empty_search.json["results"].size(), 0U);
    CHECK_EQ(empty_search.json["building"].get<bool>(), false);
    CHECK_EQ(empty_search.json["negative_only"].get<bool>(), false);
    CHECK_EQ(empty_search.json["rev"].get<long long>(), 42LL);

    const auto negative_only =
        request(*web, "GET", "/api/search?q=%2Doops");
    CHECK_EQ(negative_only.status, 200);
    CHECK_EQ(negative_only.json["results"].size(), 0U);
    CHECK_EQ(negative_only.json["negative_only"].get<bool>(), true);

    const auto alpha = request(*web, "GET", "/api/search?q=alpha");
    CHECK_EQ(alpha.status, 200);
    CHECK_EQ(alpha.json["results"].size(), 1U);
    CHECK_EQ(alpha.json["results"][0]["hash"], std::string("hash-alpha"));
    CHECK_EQ(alpha.json["results"][0]["by"], std::string("name"));
    CHECK_EQ(alpha.json["results"][0]["tracker"],
             std::string("https://***@tracker.example/announce"
                          "?passkey=***&token=***&authkey=***"));
    CHECK(alpha.body.find("tracker-pass") == std::string::npos);
    CHECK(alpha.body.find("alpha-passkey") == std::string::npos);
    CHECK(alpha.body.find("alpha-token") == std::string::npos);
    CHECK(alpha.body.find("alpha-auth") == std::string::npos);
    CHECK(alpha.body.find("encoded-passkey") == std::string::npos);
    CHECK(alpha.json["results"][0]["magnet_uri"].is_string());
    CHECK(alpha.json["results"][0]["magnet_uri"].get<std::string>()
              .find("passkey") == std::string::npos);

    const auto cross_field =
        request(*web, "GET", "/api/search?q=alpha%20movies");
    CHECK_EQ(cross_field.status, 200);
    CHECK_EQ(cross_field.json["results"].size(), 1U);

    // F2: one positive term is satisfied by the name and another by a file
    // path, without requiring both terms to hit the same candidate family.
    const auto mixed_name_file =
        request(*web, "GET", "/api/search?q=delta%2003");
    CHECK_EQ(mixed_name_file.status, 200);
    CHECK_EQ(mixed_name_file.json["results"].size(), 1U);
    CHECK_EQ(mixed_name_file.json["results"][0]["hash"],
             std::string("hash-gamma"));
    CHECK_EQ(mixed_name_file.json["results"][0]["by"], std::string("file"));

    // F4: strings, path/name/file_name objects and empty paths all follow
    // the file projection contract.  Empty candidates must not crash or
    // shadow name-based search.
    for (const char* query : {"04", "05", "06"}) {
        const auto file_form = request(
            *web, "GET", std::string("/api/search?q=") + query);
        CHECK_EQ(file_form.status, 200);
        CHECK_EQ(file_form.json["results"].size(), 1U);
        CHECK_EQ(file_form.json["results"][0]["hash"],
                 std::string("hash-gamma"));
        CHECK_EQ(file_form.json["results"][0]["by"], std::string("file"));
    }
    const auto name_after_empty_files =
        request(*web, "GET", "/api/search?q=gamma");
    CHECK_EQ(name_after_empty_files.status, 200);
    CHECK_EQ(name_after_empty_files.json["results"].size(), 1U);
    CHECK_EQ(name_after_empty_files.json["results"][0]["by"],
             std::string("name"));

    // F3: U+3000 is a query separator and fullwidth punctuation is folded
    // into a normalized term separator.
    const auto unicode_separated = request(
        *web, "GET",
        "/api/search?q=%E4%B8%AD%E6%96%87%E3%80%80%E6%B5%8B%E8%AF%95");
    CHECK_EQ(unicode_separated.status, 200);
    CHECK_EQ(unicode_separated.json["results"].size(), 1U);
    CHECK_EQ(unicode_separated.json["results"][0]["hash"],
             std::string("hash-gamma"));
    const auto unicode_punctuation = request(
        *web, "GET", "/api/search?q=%EF%BC%88delta");
    CHECK_EQ(unicode_punctuation.status, 200);
    CHECK_EQ(unicode_punctuation.json["results"].size(), 1U);
    CHECK_EQ(unicode_punctuation.json["results"][0]["hash"],
             std::string("hash-gamma"));

    const auto phrase =
        request(*web, "GET", "/api/search?q=%22alpha%20movie%22");
    CHECK_EQ(phrase.status, 200);
    CHECK_EQ(phrase.json["results"].size(), 1U);

    const auto negative_query =
        request(*web, "GET", "/api/search?q=movies%20-alpha");
    CHECK_EQ(negative_query.status, 200);
    CHECK_EQ(negative_query.json["results"].size(), 1U);
    CHECK_EQ(negative_query.json["results"][0]["hash"],
             std::string("hash-gamma"));

    const auto hash_search =
        request(*web, "GET", "/api/search?q=hash-beta");
    CHECK_EQ(hash_search.status, 200);
    CHECK_EQ(hash_search.json["results"].size(), 1U);

    const auto limited =
        request(*web, "GET", "/api/search?q=movie&limit=1");
    CHECK_EQ(limited.status, 200);
    CHECK_EQ(limited.json["results"].size(), 1U);

    const auto zero_limit =
        request(*web, "GET", "/api/search?q=movie&limit=0");
    CHECK_EQ(zero_limit.status, 200);
    CHECK_EQ(zero_limit.json["results"].size(), 0U);

    // F5: non-numeric values, negative values and integer overflow all use
    // the same FastAPI-like 400 validation contract and must not truncate
    // the parsed integer.
    for (const char* raw_limit :
         {"abc", "-1", "9223372036854775808", "18446744073709551616"}) {
        const auto bad_limit = request(
            *web, "GET",
            std::string("/api/search?q=movie&limit=") + raw_limit);
        CHECK_EQ(bad_limit.status, 400);
        CHECK_EQ(bad_limit.json["code"], std::string("invalid_limit"));
        CHECK(bad_limit.json.contains("detail"));
        CHECK(bad_limit.json["detail"].is_array());
        CHECK_EQ(bad_limit.json["detail"].size(), 1U);
        const auto& error_detail = bad_limit.json["detail"][0];
        CHECK_EQ(error_detail["type"], std::string("int_parsing"));
        CHECK(error_detail["loc"].is_array());
        CHECK_EQ(error_detail["loc"].size(), 2U);
        CHECK_EQ(error_detail["loc"][0], std::string("query"));
        CHECK_EQ(error_detail["loc"][1], std::string("limit"));
    }

    const auto max_limit = request(
        *web, "GET",
        "/api/search?q=movie&limit=9223372036854775807");
    CHECK_EQ(max_limit.status, 200);
    CHECK(max_limit.json["results"].size() >= 1U);

    const auto stats = request(*web, "GET", "/api/stats");
    CHECK_EQ(stats.status, 200);
    CHECK_EQ(stats.json["torrents"].get<long long>(), 4LL);
    CHECK_EQ(stats.json["paused"].get<long long>(), 1LL);
    CHECK_EQ(stats.json["active"].get<long long>(), 3LL);
    CHECK_EQ(stats.json["downloading"].get<long long>(), 1LL);
    // A torrent whose qB state is "downloading" remains in the download state
    // bucket even when it is also uploading; upload byte counters are summed
    // separately below.
    CHECK_EQ(stats.json["uploading"].get<long long>(), 1LL);
    CHECK_EQ(stats.json["errors"].get<long long>(), 1LL);
    CHECK_EQ(stats.json["category_counts"]["Movies"].get<long long>(), 2LL);
    CHECK_EQ(stats.json["category_counts"]["TV"].get<long long>(), 1LL);
    CHECK_EQ(stats.json["category_counts"]["Unknown"].get<long long>(), 1LL);
    CHECK_EQ(stats.json["tag_counts"]["movies"].get<long long>(), 2LL);
    CHECK_EQ(stats.json["tag_counts"]["zE01"].get<long long>(), 1LL);
    CHECK_EQ(stats.json["traffic"]["download_speed"].get<long long>(), 5LL);
    CHECK_EQ(stats.json["traffic"]["upload_speed"].get<long long>(), 8LL);
    CHECK(stats.json["server"].is_object());
    CHECK_EQ(stats.json["server"]["connection_status"],
             std::string("connected"));

    const auto categories = request(*web, "GET", "/api/categories");
    CHECK_EQ(categories.status, 200);
    CHECK(categories.json.contains("categories"));
    CHECK_EQ(categories.json["categories"]["Movies"]["save_path"],
             std::string("/movies"));
    CHECK_EQ(categories.json["categories"]["TV"]["save_path"],
             std::string("/tv"));
    CHECK_EQ(categories.json["categories"]["Unknown"]["save_path"],
             std::string("/unknown"));
    // F6: an explicitly reported empty qB path serializes as "".  A category
    // without a path field remains null; the two states are not conflated.
    CHECK(categories.json["categories"]["EmptyPath"]["save_path"].is_string());
    CHECK_EQ(categories.json["categories"]["EmptyPath"]["save_path"],
             std::string(""));
    CHECK(categories.json["categories"]["MissingPath"]["save_path"].is_null());
    CHECK_EQ(categories.json["categories"].size(), 5U);

    const auto tags = request(*web, "GET", "/api/tags");
    CHECK_EQ(tags.status, 200);
    CHECK_EQ(tags.json["tags"].size(), 5U);
    CHECK_EQ(tags.json["tags"][0], std::string("movies"));

    const auto manual_tags =
        request(*web, "GET", "/api/tags?exclude_auto=true");
    CHECK_EQ(manual_tags.status, 200);
    CHECK_EQ(manual_tags.json["tags"].size(), 2U);
    CHECK_EQ(manual_tags.json["tags"][0], std::string("movies"));
    CHECK_EQ(manual_tags.json["tags"][1], std::string("tv"));

    const auto bad_bool =
        request(*web, "GET", "/api/tags?exclude_auto=maybe");
    CHECK_EQ(bad_bool.status, 422);
    CHECK_EQ(bad_bool.json["code"], std::string("bool_parsing"));
    CHECK(bad_bool.json["detail"].is_array());

    const auto speed = request(*web, "GET", "/api/speed/mode");
    CHECK_EQ(speed.status, 200);
    CHECK_EQ(speed.json.size(), 5U);
    CHECK_EQ(speed.json["curve_enabled"].get<bool>(), true);
    CHECK_EQ(speed.json["curve_target"]["upload_kib"].get<long long>(), 10LL);
    CHECK_EQ(speed.json["curve_target"]["download_kib"].get<long long>(), 20LL);
    CHECK_EQ(speed.json["current"]["upload_limit"].get<long long>(), 11LL);
    CHECK_EQ(speed.json["current"]["download_limit"].get<long long>(), 22LL);
    CHECK(speed.json["alt_on"].is_null());
    CHECK(speed.json["alt_current"].is_null());

    const std::vector<std::pair<std::string, std::string>> unsupported_writes = {
        {"/api/categories", "create_category"},
        {"/api/categories/edit", "edit_category"},
        {"/api/categories/remove", "remove_categories"},
        {"/api/tags", "create_tags"},
        {"/api/tags/remove", "delete_tags"},
        {"/api/speed/override", "speed_override"},
        {"/api/speed/alt", "speed_alt_set"},
        {"/api/speed/alt/toggle", "speed_alt_toggle"},
        {"/api/groups/movies/pause", "pause_group"},
        {"/api/groups/movies/resume", "resume_group"},
        {"/api/groups/movies/reannounce", "reannounce_group"},
        {"/api/groups/movies/delete", "delete_group"},
    };
    for (const auto& [path, command] : unsupported_writes) {
        const auto response = request(*web, "POST", path, "{}");
        CHECK_EQ(response.status, 501);
        CHECK_EQ(response.json["code"],
                 std::string("write_route_not_implemented"));
        CHECK_EQ(response.json["supported"].get<bool>(), false);
        CHECK_EQ(response.json["command"], command);
    }

    auto auth_web = make_module(0, "secret-token", false, model, {});
    const std::vector<std::string> protected_gets = {
        "/api/groups", "/api/search?q=a", "/api/stats",
        "/api/categories", "/api/tags", "/api/speed/mode"};
    for (const std::string& path : protected_gets) {
        CHECK_EQ(request(*auth_web, "GET", path).status, 401);
        CHECK_EQ(request(*auth_web, "GET", path, "",
                         bearer("secret-token")).status, 200);
    }
}

void test_registered_route_matrix() {
    auto web = make_module(0, "secret-token", true, nullptr, {});

    const std::vector<std::string> get_routes = {
        "/healthz",
        "/api/health",
        "/api/version",
        "/api/status",
        "/api/state",
        "/api/groups",
        "/api/search?q=test",
        "/api/stats",
        "/api/categories",
        "/api/tags",
        "/api/speed/mode",
        "/api/system",
        "/api/config/public",
        "/api/webui/flags",
        "/api/config",
        "/api/config/schema",
        "/api/log",
        "/api/errlog",
        "/api/cmd/missing-command",
    };
    for (const std::string& path : get_routes) {
        const auto response = request(*web, "GET", path);
        CHECK(response.status != 0);
        CHECK(response.status != 404);
    }

    // Registered write routes reject malformed input through their own
    // contract; they must not fall through to the unknown-API 404 handler.
    const struct WriteCase {
        const char* method;
        const char* path;
        const char* body;
        int expected_status;
    } write_cases[] = {
        {"POST", "/api/commands", "{not json", 400},
        {"PUT", "/api/config", "{not json", 400},
        {"POST", "/api/config/reload", "{not json", 400},
        {"POST", "/api/config/preview", "{not json", 501},
        {"POST", "/api/categories", "{}", 501},
        {"POST", "/api/tags/remove", "{}", 501},
        {"POST", "/api/speed/alt/toggle", "{}", 501},
        {"POST", "/api/groups/g1/pause", "{}", 501},
        {"POST", "/api/events/ticket", "{}", 200},
    };
    for (const auto& item : write_cases) {
        const auto response =
            request(*web, item.method, item.path, item.body);
        CHECK_EQ(response.status, item.expected_status);
    }

    const auto wrong_method_post =
        request(*web, "POST", "/api/config", "{}");
    CHECK_EQ(wrong_method_post.status, 405);
    const auto allow_header = wrong_method_post.headers.find("allow");
    CHECK(allow_header != wrong_method_post.headers.end());
    CHECK(allow_header->second.find("PUT") != std::string::npos);

    const auto wrong_method_get =
        request(*web, "GET", "/api/config/preview");
    CHECK_EQ(wrong_method_get.status, 405);

    const auto unknown_get =
        request(*web, "GET", "/api/route-does-not-exist");
    CHECK_EQ(unknown_get.status, 404);
    const auto unknown_post =
        request(*web, "POST", "/api/route-does-not-exist", "{}");
    CHECK_EQ(unknown_post.status, 404);
}

struct CountingCommandPort final : auto_qb::contracts::WebCommandPort {
    int submissions = 0;

    std::string submit(const std::string&,
                       const auto_qb::contracts::WebJson&,
                       double = 0.0) override {
        ++submissions;
        return "cmd-counted";
    }

    std::optional<auto_qb::contracts::WebCommand> take_pending() override {
        return std::nullopt;
    }

    void complete(const std::string&,
                  const auto_qb::contracts::WebJson&,
                  const std::string& = {},
                  double = 0.0) override {}

    auto_qb::contracts::WebCommandResult result_for(
        const std::string&) const override {
        return {};
    }
};

void test_traffic_transfer_errlog_routes() {
    auto ring =
        std::make_shared<auto_qb::contracts::ErrorEventRing>(200);
    auto commands = std::make_shared<CountingCommandPort>();

    auto model = std::make_shared<StaticWebReadModel>(state_fixture());
    WebJson transfer_tree;
    WebJson path_map = WebJson::array();
    path_map.push_back(
        {{"from", "/downloads"}, {"to", "/data"}});
    WebJson target_json;
    target_json["name"] = "dst";
    target_json["type"] = "qb";
    target_json["enabled"] = true;
    target_json["base_url"] = "http://127.0.0.1:8080";
    target_json["username"] = "u";
    target_json["password"] = "target-secret";
    target_json["api_key"] = "target-api-secret";
    target_json["path_map"] = std::move(path_map);
    transfer_tree["web"]["transfer"]["targets"] = WebJson::array();
    transfer_tree["web"]["transfer"]["targets"].push_back(
        std::move(target_json));
    model->set_config_tree(transfer_tree);

    WebRuntimeOptions options;
    options.error_events = ring;
    options.traffic_source_enabled = true;
    options.traffic_source_provider = "global_traffic_monitor";

    auto web = make_module(0, "secret-token", true, model, options, commands);
    const auto auth = bearer("secret-token");

    auto empty_errlog = request(*web, "GET", "/api/errlog", "", auth);
    CHECK_EQ(empty_errlog.status, 200);
    CHECK(empty_errlog.json["items"].is_array());
    CHECK_EQ(empty_errlog.json["items"].size(), 0U);
    CHECK_EQ(empty_errlog.json["last"].get<std::uint64_t>(), 0U);

    ring->append("ERROR", "HTTP 500",
                 "login password=errlog-secret token=errlog-token", "webui");
    auto first_page = request(*web, "GET", "/api/errlog?after=0", "", auth);
    CHECK_EQ(first_page.status, 200);
    CHECK_EQ(first_page.json["items"].size(), 1U);
    CHECK_EQ(first_page.json["items"][0]["seq"].get<std::uint64_t>(), 1U);
    CHECK(first_page.json["items"][0]["detail"].get<std::string>().find(
               "errlog-secret") == std::string::npos);
    CHECK(first_page.json["items"][0]["detail"].get<std::string>().find(
               "errlog-token") == std::string::npos);
    CHECK(first_page.json["items"][0]["detail"].get<std::string>().find(
               "***") != std::string::npos);
    const std::uint64_t last_seq =
        first_page.json["last"].get<std::uint64_t>();

    ring->append("WARNING", "second", "detail", "src");
    auto cursor = request(
        *web, "GET", "/api/errlog?after=" + std::to_string(last_seq), "", auth);
    CHECK_EQ(cursor.status, 200);
    CHECK_EQ(cursor.json["items"].size(), 1U);
    CHECK_EQ(cursor.json["items"][0]["seq"].get<std::uint64_t>(), 2U);

    auto last_alias =
        request(*web, "GET", "/api/errlog?last=1", "", auth);
    CHECK_EQ(last_alias.status, 200);
    CHECK_EQ(last_alias.json["items"].size(), 1U);
    CHECK_EQ(last_alias.json["items"][0]["seq"].get<std::uint64_t>(), 2U);

    auto negative_cursor =
        request(*web, "GET", "/api/errlog?after=-1", "", auth);
    CHECK_EQ(negative_cursor.status, 200);
    CHECK_EQ(negative_cursor.json["items"].size(), 2U);
    CHECK_EQ(negative_cursor.json["last"].get<std::uint64_t>(), 2U);

    auto bad_cursor =
        request(*web, "GET", "/api/errlog?after=abc", "", auth);
    CHECK_EQ(bad_cursor.status, 400);
    CHECK_EQ(bad_cursor.json["code"].get<std::string>(), "invalid_after");
    auto bad_last =
        request(*web, "GET", "/api/errlog?last=abc", "", auth);
    CHECK_EQ(bad_last.status, 400);
    CHECK_EQ(bad_last.json["code"].get<std::string>(), "invalid_last");

    auto unauth = make_module(0, "secret-token", false);
    auto unauthorized = request(*unauth, "GET", "/api/errlog");
    CHECK_EQ(unauthorized.status, 401);

    {
        auto failure_ring =
            std::make_shared<auto_qb::contracts::ErrorEventRing>(200);
        WebRuntimeOptions failure_options;
        failure_options.error_events = failure_ring;
        failure_options.traffic_history_handler =
            [](const contracts::HttpRequest&) -> HttpResponse {
                throw std::runtime_error(
                    "traffic read password=history-secret "
                    "token=history-token");
            };
        auto failure_web = make_module(
            0, "secret-token", true, nullptr, failure_options);
        const auto failure_auth = bearer("secret-token");

        const auto failure_response = request(
            *failure_web,
            "GET",
            "/api/traffic/history?debug=1&token=query-token",
            "",
            failure_auth);
        CHECK_EQ(failure_response.status, 500);
        CHECK_EQ(failure_response.json.value("code", std::string()),
                 std::string("internal_error"));
        CHECK(failure_response.body.find("history-secret") ==
              std::string::npos);
        CHECK(failure_response.body.find("history-token") ==
              std::string::npos);
        CHECK(failure_response.body.find("query-token") ==
              std::string::npos);

        CHECK_EQ(failure_ring->size(), static_cast<std::size_t>(1));
        const auto failure_event = failure_ring->latest(1).front();
        CHECK_EQ(failure_event.level, std::string("ERROR"));
        CHECK_EQ(failure_event.title, std::string("HTTP 500"));
        CHECK_EQ(failure_event.src, std::string("webui"));
        CHECK(failure_event.detail.find("GET /api/traffic/history") !=
              std::string::npos);
        CHECK(failure_event.detail.find("debug=1") !=
              std::string::npos);
        CHECK(failure_event.detail.find("token=***") !=
              std::string::npos);
        CHECK(failure_event.detail.find("history-secret") ==
              std::string::npos);
        CHECK(failure_event.detail.find("history-token") ==
              std::string::npos);
        CHECK(failure_event.detail.find("query-token") ==
              std::string::npos);
        CHECK(failure_event.detail.find("internal_error") !=
              std::string::npos);

        const auto client_error = request(
            *failure_web,
            "POST",
            "/api/transfer/run",
            "{not-json",
            failure_auth);
        CHECK_EQ(client_error.status, 400);
        CHECK_EQ(failure_ring->size(), static_cast<std::size_t>(1));
    }

    auto status = request(*web, "GET", "/api/traffic/monitor/status", "", auth);
    CHECK_EQ(status.status, 200);
    CHECK_EQ(status.json["enabled"].get<bool>(), true);
    CHECK_EQ(status.json["state"].get<std::string>(), "not_running");
    CHECK(status.json.contains("data_source"));
    CHECK(status.json["status"].is_null());

    auto history = request(*web, "GET", "/api/traffic/history", "", auth);
    CHECK_EQ(history.status, 200);
    CHECK_EQ(history.json["state"].get<std::string>(), "stale");
    CHECK(history.json["history"].is_array());

    auto global_series =
        request(*web, "GET", "/api/traffic/qb/global?window=24h", "", auth);
    CHECK_EQ(global_series.status, 200);
    CHECK(global_series.json["points"].is_array());
    CHECK(global_series.json["totals"].is_array());
    CHECK(global_series.json["limits"].is_array());
    CHECK_EQ(global_series.json["meta"]["window"].get<std::string>(), "24h");
    CHECK_EQ(global_series.json["meta"]["source"].get<std::string>(), "qb");

    auto bad_window =
        request(*web, "GET", "/api/traffic/qb/global?window=90d", "", auth);
    CHECK_EQ(bad_window.status, 400);
    CHECK_EQ(bad_window.json["code"].get<std::string>(), "invalid_window");

    auto bad_torrent = request(
        *web, "GET", "/api/traffic/qb/torrent/not-a-hash?window=3h", "", auth);
    CHECK_EQ(bad_torrent.status, 400);
    CHECK_EQ(bad_torrent.json["code"].get<std::string>(),
             "invalid_infohash");

    const std::string hash40(40, 'a');
    auto torrent = request(
        *web, "GET", "/api/traffic/qb/torrent/" + hash40 + "?window=3h",
        "", auth);
    CHECK_EQ(torrent.status, 200);
    CHECK(torrent.json["points"].is_array());
    CHECK_EQ(torrent.json["meta"]["available"].get<bool>(), false);

    auto bad_group = request(
        *web, "GET", "/api/traffic/qb/group/short?window=3h", "", auth);
    CHECK_EQ(bad_group.status, 400);
    CHECK_EQ(bad_group.json["code"].get<std::string>(),
             "invalid_group_key");

    const std::string group32(32, 'b');
    auto unknown_group = request(
        *web, "GET", "/api/traffic/qb/group/" + group32 + "?window=3h",
        "", auth);
    CHECK_EQ(unknown_group.status, 404);
    CHECK_EQ(unknown_group.json["code"].get<std::string>(),
             "group_not_found");

    auto stream =
        request(*web, "GET", "/api/traffic/qb/stream?scope=global", "", auth);
    CHECK_EQ(stream.status, 501);
    CHECK_EQ(stream.json["code"].get<std::string>(),
             "traffic_stream_not_implemented");

    auto traffic_bad_json = request(
        *web, "PUT", "/api/traffic/monitor/config", "{not-json", auth);
    CHECK_EQ(traffic_bad_json.status, 400);
    auto traffic_write = request(
        *web, "PUT", "/api/traffic/monitor/config",
        R"({"config": {"enabled": true}})", auth);
    CHECK_EQ(traffic_write.status, 501);
    CHECK_EQ(traffic_write.json["code"].get<std::string>(),
             "write_route_not_implemented");
    CHECK_EQ(traffic_write.json["enqueued"].get<bool>(), false);
    CHECK(traffic_write.json["command_id"].is_null());

    auto bad_action = request(
        *web, "POST", "/api/traffic/monitor/autostart",
        R"({"action":"start"})", auth);
    CHECK_EQ(bad_action.status, 400);
    auto autostart = request(
        *web, "POST", "/api/traffic/monitor/autostart",
        R"({"action":"install"})", auth);
    CHECK_EQ(autostart.status, 501);
    CHECK_EQ(autostart.json["command"].get<std::string>(),
             "traffic_monitor_autostart");

    auto bad_notify = request(
        *web, "POST", "/api/traffic/monitor/notify",
        R"({"event_id":"x","day":"","up_bytes":-1})", auth);
    CHECK_EQ(bad_notify.status, 400);
    CHECK(bad_notify.json["detail"].is_array());
    auto notify = request(
        *web, "POST", "/api/traffic/monitor/notify",
        R"({"event_id":1,"day":"2026-12-25","up_bytes":1,"down_bytes":2,
            "total_bytes":3,"ts":1766600000})",
        auth);
    CHECK_EQ(notify.status, 501);
    CHECK_EQ(notify.json["command"].get<std::string>(), "refresh_traffic");
    CHECK_EQ(commands->submissions, 0);

    auto targets = request(*web, "GET", "/api/transfer/targets", "", auth);
    CHECK_EQ(targets.status, 200);
    CHECK_EQ(targets.json["targets"].size(), 1U);
    CHECK_EQ(targets.json["targets"][0]["password"].get<std::string>(),
             "********");
    CHECK_EQ(targets.json["targets"][0]["api_key"].get<std::string>(),
             "********");
    CHECK(targets.json["targets"][0]["path_map"][0]["from"].is_string());

    auto transfer_state =
        request(*web, "GET", "/api/transfer/state", "", auth);
    CHECK_EQ(transfer_state.status, 200);
    CHECK(transfer_state.json["results"].is_object());
    CHECK(transfer_state.json["last_batch"].is_null());
    CHECK(transfer_state.json["progress"].is_null());

    auto batches =
        request(*web, "GET", "/api/transfer/batches", "", auth);
    CHECK_EQ(batches.status, 200);
    CHECK(batches.json["batches"].is_array());
    CHECK_EQ(batches.json["batches"].size(), 0U);

    auto run_bad_json =
        request(*web, "POST", "/api/transfer/run", "{", auth);
    CHECK_EQ(run_bad_json.status, 400);
    auto run_missing_hashes = request(
        *web, "POST", "/api/transfer/run",
        R"({"target_id":"dst"})", auth);
    CHECK_EQ(run_missing_hashes.status, 400);
    auto run_empty_hashes = request(
        *web, "POST", "/api/transfer/run",
        R"({"target_id":"dst","hashes":["  "]})", auth);
    CHECK_EQ(run_empty_hashes.status, 400);
    auto run_unknown_target = request(
        *web, "POST", "/api/transfer/run",
        R"({"target_id":"missing","hashes":["abc"]})", auth);
    CHECK_EQ(run_unknown_target.status, 400);

    auto config_view = std::make_shared<auto_qb::contracts::ConfigView>();
    config_view->web.token = "secret-token";
    auto_qb::contracts::TransferTargetView target;
    target.name = "dst";
    target.enabled = true;
    config_view->web.transfer.targets.push_back(std::move(target));
    web->set_config_view(config_view);

    const std::string state_before =
        request(*web, "GET", "/api/transfer/state", "", auth).body;
    auto run_valid = request(
        *web, "POST", "/api/transfer/run",
        R"({"target_id":"dst","hashes":["abc"," abc "],"keep_source":false})",
        auth);
    CHECK_EQ(run_valid.status, 501);
    CHECK_EQ(run_valid.json["code"].get<std::string>(),
             "write_route_not_implemented");
    CHECK_EQ(run_valid.json["command"].get<std::string>(),
             "transfer_run");
    CHECK_EQ(run_valid.json["enqueued"].get<bool>(), false);
    CHECK(run_valid.json["command_id"].is_null());
    CHECK_EQ(commands->submissions, 0);

    auto test_valid = request(
        *web, "POST", "/api/transfer/test",
        R"({"target_id":"dst"})", auth);
    CHECK_EQ(test_valid.status, 501);
    CHECK_EQ(test_valid.json["command"].get<std::string>(),
             "transfer_test");
    CHECK_EQ(commands->submissions, 0);

    const std::string state_after =
        request(*web, "GET", "/api/transfer/state", "", auth).body;
    CHECK_EQ(state_before, state_after);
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
    test_state_rid_view_delta_cache_gzip_and_validation();
    test_readonly_parity_routes();
    test_registered_route_matrix();
    test_log_err_schema_preview_and_static_files();
    test_traffic_transfer_errlog_routes();
    return auto_qb::test::finish("webui");
}
