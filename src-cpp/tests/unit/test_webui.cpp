#include "test_framework.hpp"

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iomanip>
#include <iterator>
#include <limits>
#include <memory>
#include <mutex>
#include <new>
#include <optional>
#include <regex>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <thread>
#include <tuple>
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
#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/types.hpp"
#include "auto_qb/contracts/web_ports.hpp"
#include "auto_qb/contracts/error_event_ring.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/webui/module.hpp"
#include "auto_qb/webui/state_body.hpp"
#include "auto_qb/webui/state_protocol.hpp"
#include "../../modules/webui/src/url_credential_redaction.hpp"
#include "../../modules/webui/src/config_schema_data.hpp"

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

}  // namespace

// ---------------- allocation observation (review F16) --------------------------
// The pattern of test_perf_probes.cpp (record_snapshot_size): this binary's
// global operator new.  Switched on only around a measured call, and only on
// the thread making it, it records the largest single allocation.

std::atomic<bool> g_count_alloc{false};
std::atomic<std::thread::id> g_count_thread;
std::atomic<std::size_t> g_largest_alloc{0};

void* operator new(std::size_t size) {
    if (g_count_alloc.load(std::memory_order_relaxed) &&
        std::this_thread::get_id() ==
            g_count_thread.load(std::memory_order_relaxed)) {
        std::size_t seen = g_largest_alloc.load(std::memory_order_relaxed);
        while (size > seen &&
               !g_largest_alloc.compare_exchange_weak(
                   seen, size, std::memory_order_relaxed)) {
        }
    }
    void* p = std::malloc(size == 0 ? 1 : size);
    if (!p) throw std::bad_alloc();
    return p;
}

void* operator new[](std::size_t size) { return ::operator new(size); }
void operator delete(void* p) noexcept { std::free(p); }
void operator delete[](void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
void operator delete[](void* p, std::size_t) noexcept { std::free(p); }

namespace {

// Runs `call` with the allocation observation on and returns the largest
// single allocation it made on this thread (0 when it made none).
template <typename Call>
std::size_t largest_allocation(Call&& call) {
    g_largest_alloc.store(0, std::memory_order_relaxed);
    g_count_thread.store(std::this_thread::get_id(), std::memory_order_relaxed);
    g_count_alloc.store(true, std::memory_order_relaxed);
    std::forward<Call>(call)();
    g_count_alloc.store(false, std::memory_order_relaxed);
    return g_largest_alloc.load(std::memory_order_relaxed);
}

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
    CHECK(state.json["status"].contains("totals"));
    CHECK(state.json["status"]["totals"].is_object());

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

    // Only *valid* credentials bypass Host/Origin CSRF gate.  A forged
    // Authorization header or bogus ticket must not bypass it on the
    // loopback + skip_local_verify path (review F1).
    const httplib::Headers forged_auth_evil_host{
        {"Host", "evil.example"}, {"Authorization", "Bearer not-the-token"}};
    CHECK_EQ(request(*local_web, "GET", "/api/state", "",
                     forged_auth_evil_host).status, 403);
    CHECK_EQ(request(*local_web, "POST", "/api/keys", "{}",
                     forged_auth_evil_host).status, 403);
    CHECK_EQ(request(*local_web, "GET", "/api/state?ticket=deadbeef",
                     {}, evil_host).status, 403);
    CHECK_EQ(request(*local_web, "POST", "/api/keys?ticket=deadbeef", "{}",
                     evil_host).status, 403);
    const httplib::Headers token_evil_host{
        {"Host", "evil.example"}, {"Authorization", "Bearer secret-token"}};
    CHECK_EQ(request(*token_web, "GET", "/api/state", "", token_evil_host).status, 200);
    auto local_token_web = make_module(0, "secret-token", true);
    CHECK_EQ(request(*local_token_web, "GET", "/api/state", "",
                     token_evil_host).status, 200);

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
    // Mixed-case sensitive keys (review F8): the match is case-insensitive.
    initial["Password"] = "plain-mixed-password";
    initial["API_KEY"] = "plain-mixed-key";
    initial["Tracker_Token"] = "plain-mixed-token";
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
    CHECK(full.body.find("plain-mixed") == std::string::npos);
    CHECK_EQ(full.json.value("Password", std::string()), std::string("********"));
    CHECK_EQ(full.json.value("API_KEY", std::string()), std::string("********"));
    CHECK_EQ(full.json.value("Tracker_Token", std::string()), std::string("********"));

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

// ---- plan cpp-acceptance-perf batch 2: direct writer + shared body cache ------

// 49-key row in the published order and shape (what the DOM read model emits).
WebJson writer_row(const contracts::Torrent& t) {
    WebJson item;
    item["id"] = t.id;
    item["hash"] = t.hash_v1.empty() ? t.hash_v2 : t.hash_v1;
    item["hash_v1"] = t.hash_v1;
    item["hash_v2"] = t.hash_v2;
    item["name"] = t.name;
    item["save_path"] = t.save_path;
    item["content_path"] = t.content_path;
    item["root_path"] = t.root_path;
    item["category"] = t.category;
    item["comment"] = t.comment;
    item["created_by"] = t.created_by;
    item["state"] = t.state;
    item["tracker"] = t.tracker;
    item["size"] = t.size;
    item["total_size"] = t.total_size;
    item["total_wasted"] = t.total_wasted;
    item["amount_left"] = t.amount_left;
    item["downloaded"] = t.downloaded;
    item["uploaded"] = t.uploaded;
    item["download_speed"] = t.download_speed;
    item["dl_limit"] = t.dl_limit;
    item["up_limit"] = t.up_limit;
    item["added_on"] = t.added_on;
    item["completion_on"] = t.completion_on;
    item["seeding_time"] = t.seeding_time;
    item["eta"] = t.eta;
    item["progress"] = t.progress;
    item["ratio"] = t.ratio;
    item["ratio_limit"] = t.ratio_limit;
    item["seeding_time_limit"] = t.seeding_time_limit;
    item["availability"] = t.availability;
    item["priority"] = t.priority;
    item["num_seeds"] = t.num_seeds;
    item["num_complete"] = t.num_complete;
    item["connections_count"] = t.connections_count;
    item["connections_limit"] = t.connections_limit;
    item["pieces_have"] = t.pieces_have;
    item["pieces_num"] = t.pieces_num;
    item["piece_size"] = t.piece_size;
    item["trackers_count"] = t.trackers_count;
    item["auto_tmm"] = t.auto_tmm;
    item["seq_dl"] = t.seq_dl;
    item["super_seeding"] = t.super_seeding;
    item["force_start"] = t.force_start;
    item["private"] = t.is_private;
    item["has_metadata"] = t.has_metadata;
    item["has_tracker_error"] = t.has_tracker_error;
    item["has_tracker_warning"] = t.has_tracker_warning;
    WebJson tags = WebJson::array();
    for (const std::string& tag : t.tags) tags.push_back(tag);
    item["tags"] = std::move(tags);
    return item;
}

WebJson writer_groups(const std::vector<const contracts::Torrent*>& rows) {
    std::map<std::string, std::vector<std::string>> members;
    for (const contracts::Torrent* t : rows) {
        if (!t->category.empty()) members[t->category].push_back(t->id);
    }
    WebJson groups = WebJson::array();
    for (const auto& [name, ids] : members) {
        WebJson item;
        item["key"] = name;
        item["name"] = name;
        item["category"] = name;
        item["count"] = static_cast<int>(ids.size());
        WebJson list = WebJson::array();
        for (const auto& id : ids) list.push_back(id);
        item["members"] = std::move(list);
        item["torrents"] = static_cast<int>(ids.size());
        groups.push_back(std::move(item));
    }
    return groups;
}

// The read model's DOM snapshot for a row set: rows in store order (by id).
WebJson writer_snapshot(const std::vector<contracts::Torrent>& rows,
                        std::int64_t rid) {
    std::vector<const contracts::Torrent*> ordered;
    for (const auto& t : rows) ordered.push_back(&t);
    std::sort(ordered.begin(), ordered.end(),
              [](const contracts::Torrent* a, const contracts::Torrent* b) {
                  return a->id < b->id;
              });
    const WebJson groups = writer_groups(ordered);
    WebJson torrents = WebJson::array();
    for (const auto* t : ordered) torrents.push_back(writer_row(*t));
    WebJson status;
    status["connected"] = true;
    status["paused"] = 0;
    status["torrents"] = static_cast<int>(rows.size());
    status["groups"] = static_cast<int>(groups.size());
    status["version"] = "0.2.0";
    status["traffic"] = WebJson::object();
    status["search_rev"] = rid;
    WebJson snapshot;
    snapshot["status"] = std::move(status);
    snapshot["groups"] = groups;
    snapshot["torrents"] = std::move(torrents);
    snapshot["categories"] = WebJson::object();
    snapshot["tags"] = WebJson::array();
    snapshot["speed"] = nullptr;
    snapshot["server"] = nullptr;
    snapshot["totals"] = WebJson::object();
    snapshot["rid"] = rid;
    snapshot["state_version"] = rid;
    return snapshot;
}

std::shared_ptr<const contracts::Snapshot> typed_rows(
    const std::vector<contracts::Torrent>& rows) {
    std::vector<contracts::TorrentRef> refs;
    for (const auto& t : rows) {
        refs.push_back(std::make_shared<const contracts::Torrent>(t.clone()));
    }
    return std::make_shared<const contracts::Snapshot>(std::move(refs));
}

constexpr const char* kWriterVersion = "0.2.0";

// The pre-batch-2 DOM path.
std::string dom_body(const WebJson& snapshot, const WebJson& group_state) {
    return auto_qb::webui::build_state_response(snapshot, group_state, kWriterVersion)
        .dump(-1, ' ', false);
}

// The direct writer fed the tracker result without full arrays.
std::string writer_body(const WebJson& snapshot, const WebJson& head,
                        const contracts::Snapshot& rows,
                        const std::string& view) {
    const auto body = auto_qb::webui::write_state_body(
        auto_qb::webui::StateBodyParts{snapshot,
                                       auto_qb::webui::build_state_status(
                                           snapshot, kWriterVersion),
                                       head, rows, view});
    CHECK(body.has_value());
    return body.value_or(std::string());
}

// Rows covering every branch of the URL rule, the Grisu2 double class,
// integer extremes and non-finite doubles.
std::vector<contracts::Torrent> writer_rows_v1() {
    std::vector<contracts::Torrent> rows;
    {
        contracts::Torrent t;
        t.id = "row-a";
        t.hash_v2 = "https://u:p@h.example/v2";  // hash_v1 empty: hash = hash_v2
        t.name = "quote\" backslash\\ slash/ ctrl:\x01\x1f\x7f\x1b \t\n\r\b\f end";
        t.save_path = "https://***@already.example/x";      // already masked
        t.content_path = "https://@empty-user.example/x";   // '@' next to "://"
        t.root_path = "https://host.example/@after-slash";  // '@' past authority
        t.category = "https://u:p@cat.example/c";           // URL category
        t.comment = "mailto:a@b.example?x=https://y";       // no '@' after "://"
        t.created_by = "a@b://c@d";                          // masked
        t.tracker = "udp://user:pw@tracker.example:80/announce?passkey=abc";
        t.tags = {"https://u:p@tag.example/1", "", "plain"};  // verbatim
        t.progress = 0.42626;          // Grisu2: 0.42625999999999997
        t.ratio = 1.8075454229834509;  // Grisu2 keeps the last digit
        t.ratio_limit = -0.0;
        t.availability = 9.999999999999999e+22;
        t.eta = std::numeric_limits<std::int64_t>::min();
        t.size = std::numeric_limits<std::int64_t>::max();
        t.priority = -7;
        t.piece_size = (std::numeric_limits<int>::max)();
        t.seeding_time_limit = -1;
        t.completion_on = -1;
        t.auto_tmm = true;
        t.is_private = true;
        t.has_tracker_warning = true;
        rows.push_back(std::move(t));
    }
    {
        // Every other field empty.  Rows carry a hash: the delta tracker keys
        // rows by the DOM `hash` member and skips rows without one, exactly
        // like the qB rows behind the real read model.
        contracts::Torrent t;
        t.id = "row-b";
        t.hash_v1 = "row-b";
        t.category = "TV";
        rows.push_back(std::move(t));
    }
    {
        contracts::Torrent t;  // non-finite doubles print null; no category
        t.id = "row-c";
        t.hash_v1 = "row-c";
        t.name = "中文 — 种子 € 😀";
        t.state = "uploading";
        t.progress = std::numeric_limits<double>::quiet_NaN();
        t.ratio = std::numeric_limits<double>::infinity();
        t.availability = -std::numeric_limits<double>::infinity();
        rows.push_back(std::move(t));
    }
    {
        contracts::Torrent t;  // lowercase category after uppercase; URL id
        t.id = "https://u:p@id.example/row-d";
        t.hash_v1 = t.id;
        t.category = "movies";
        t.tags = {"z", "a", "é"};
        rows.push_back(std::move(t));
    }
    return rows;
}

// Full and unchanged responses for every view on a prepared snapshot:
// writer bytes == DOM bytes.
void check_writer_matches_dom_snapshot(const WebJson& snapshot,
                                       const contracts::Snapshot& typed) {
    for (const std::string& view : {std::string(), std::string("group"),
                                    std::string("torrent"), std::string("show")}) {
        auto_qb::webui::StateDeltaTracker dom_tracker;
        auto_qb::webui::StateDeltaTracker writer_tracker;
        CHECK_EQ(writer_body(snapshot, writer_tracker.apply(1, snapshot, view, 0, false),
                            typed, view),
                 dom_body(snapshot, dom_tracker.apply(1, snapshot, view, 0)));
        CHECK_EQ(writer_body(snapshot, writer_tracker.apply(1, snapshot, view, 1, false),
                            typed, view),
                 dom_body(snapshot, dom_tracker.apply(1, snapshot, view, 1)));
    }
}

// `extra` appends top-level members after state_version (generic DOM values:
// parsed unsigned integers, nested objects, sensitive keys, extra keys).
void check_writer_matches_dom_full(const std::vector<contracts::Torrent>& rows,
                                   std::int64_t rid,
                                   const WebJson& extra = WebJson::object()) {
    WebJson snapshot = writer_snapshot(rows, rid);
    for (auto it = extra.begin(); it != extra.end(); ++it) {
        snapshot[it.key()] = it.value();
    }
    check_writer_matches_dom_snapshot(snapshot, *typed_rows(rows));
}

std::size_t count_occurrences(const std::string& text, const std::string& needle) {
    std::size_t count = 0;
    for (auto pos = text.find(needle); pos != std::string::npos;
         pos = text.find(needle, pos + needle.size())) {
        ++count;
    }
    return count;
}

void test_state_body_writer_matches_dom_path() {
    const auto rows_v1 = writer_rows_v1();
    check_writer_matches_dom_full(rows_v1, 1);

    // Empty store and a single seed: the 4-row and 5000-row seeds above miss
    // the empty torrents/groups arrays and the one-group serialization.  The
    // writer and the DOM path have to agree byte-for-byte there too.
    {
        const std::vector<contracts::Torrent> empty_rows;
        check_writer_matches_dom_full(empty_rows, 1);

        contracts::Torrent one;
        one.id = "row-one";
        one.hash_v1 = "row-one";
        one.name = "Single seed";
        one.category = "TV";
        std::vector<contracts::Torrent> one_rows;
        one_rows.push_back(std::move(one));
        check_writer_matches_dom_full(one_rows, 1);
    }

    // Generic DOM parts: a parsed object (unsigned integers, nested object,
    // sensitive keys, string array with an object) and extra top-level keys.
    // Review F8: the sensitive-key match is case-insensitive; the two values
    // it leaves alone (empty, already masked) are pinned as literals.
    {
        WebJson extra;
        extra["api_token"] = "plain-token";  // sensitive key -> ********
        extra["Password"] = "plain-password";
        extra["API_KEY"] = "plain-api-key";
        extra["Tracker_Token"] = "plain-tracker-token";
        extra["Secret_Empty"] = "";
        extra["Cookie_Set"] = "********";
        extra["note"] = "https://u:p@n.example/x";
        // Issue 26-12-27-0305: query-string credentials share /api/search's rule.
        extra["note_query"] =
            "https://u:p@n.example/x?passkey=secret-pk&keep=ok#frag";
        extra["tracker_url"] = "https://host.example/announce?site_key=xyz&plain=1";
        extra["magnet_uri"] =
            "magnet:?xt=urn:btih:abc&custom=site-secret";
        // Review r1 F1/F2/F9/F10: '?' before '@', '?' inside userinfo, mixed
        // case keys, empty credential values, fragment credentials, ';'
        // separators, nested URL values and uppercase MAGNET:.
        extra["pre_url_query"] = "why? https://u:p@h.example/x?passkey=abc";
        extra["q_in_userinfo"] = "https://u?p@h.example/x?passkey=abc";
        extra["mixed_case_query"] =
            "https://u:p@m.example/x?PASSKEY=upper-secret&ToKeN=mixed-token&empty=&passkey=&token=";
        extra["fragment_cred"] = "https://f.example/x#keep?passkey=frag-secret";
        extra["semicolon_query"] = "https://s.example/x?keep=1;passkey=semi-secret";
        extra["nested_query"] =
            "https://n.example/x?redirect=https://host.example/announce?passkey=nested-secret";
        extra["upper_magnet"] = "MAGNET:?xt=urn:btih:abc&custom=upper-magnet-secret";
        // Review r2 F12/F13/F14/F16/F17/F18/F19: no-slash authority, generic
        // keys carrying magnet URIs, empty credential values, full key table,
        // percent-encoded nested URL and magnet with a nested '://'.
        extra["no_slash_query"] = "https://host?passkey=noslash-secret#frag";
        extra["url"] =
            "magnet:?xt=urn:btih:abc&tr=https%3A%2F%2Ftracker.example%2Fannounce%3Fpasskey%3DMAGNET-SECRET";
        extra["uri"] = "MAGNET:?xt=urn:btih:abc&custom=GENERIC-UPPER-MAGNET";
        extra["key_table"] =
            "https://k.example/x?auth=AUTH-V&authorization=AUTHZ-V&pwd=PWD-V"
            "&pass=PASS-V&sig=SIG-V&signature=SIG2-V&apikey=APIKEY-V"
            "&api_key=APIKEY2-V&access_key=ACCESS-V&secret_key=SECRETKEY-V"
            "&credential=CRED-V&session=SESS-V&cookie=COOK-V&uid=UID-V&sid=SID-V#frag";
        extra["encoded_nested"] =
            "https://e.example/x?redirect=https%3A%2F%2Fhost.example%2Ffile%3Fpasskey%3DENCODED-SECRET";
        extra["uri_with_nested_scheme"] =
            "magnet:?xt=urn:btih:abc&passkey=NESTED-MAGNET&tr=http://tracker.example/announce";
        // Review r3 F21/F22/F23: 'magnet:' inside query/fragment must not
        // hijack query_start; bare nested URLs in fragments and nested
        // userinfo inside magnet query values must still be masked.
        extra["magnet_in_fragment"] = "https://host.example/x?passkey=abc#magnet:";
        extra["magnet_in_value"] = "https://host/x?passkey=LEAK&ref=magnet:?xt=1";
        // Review r4 F28/F29: generic-key nested magnet and bare nested URL
        // fragment carrying a query credential.
        extra["comment_nested"] =
            "https://host/x?ref=magnet:?xt=GENERIC-NESTED-MAGNET&custom=keep";
        extra["fragment_nested_url"] =
            "https://host/x#https://u:p@other/y?passkey=FRAG-NESTED-SECRET";
        extra["fragment_mixed"] =
            "https://host/x#passkey=FRAG-MIXED&ref=https://u:p@mixed.example/y";
        extra["fragment_encoded"] =
            "https://host/x#https%3A%2F%2Fhost.example%2Fannounce"
            "%3Fpasskey%3DFRAG-ENCODED";
        extra["fragment_encoded_userinfo"] =
            "https://host/x#keep=1&https://u%3Ap%40other/y";
        // Review r5 F31/F32/F35/F36: encoded credential separators, encoded
        // userinfo on a bare nested URL with a query, ';' fragment separators
        // and mask_all propagation to tracker-like retained fragments.
        extra["encoded_cred_query"] =
            "https://host/x?keep=1&passkey%3DENC-QUERY-SECRET";
        extra["fragment_encoded_cred"] = "https://host/x#passkey%3DFRAG-ENCODED";
        extra["fragment_encoded_userinfo_query"] =
            "https://host/x#https://u%3Ap%40other/y?passkey=F32-SECRET";
        extra["fragment_semicolon"] =
            "https://host/x#passkey=FRAG-SEMI;ref=https://u:p@other/y?passkey=SEMI-PASS";
        extra["tracker_fragment"] =
            "https://host/announce?passkey=abc#keep=TRACKER-FRAG";
        extra["uri_userinfo_nested"] =
            "magnet:?xt=urn:btih:abc&tr=http://u:p@tracker.example/announce"
            "&passkey=NESTED-USERINFO";
        // Security #1-#3: encoded credential pairs under benign keys, deep
        // nested URL chains, percent-encoded userinfo in nested/main authority,
        // and benign percent-encoded values that must stay verbatim.
        extra["encoded_cred_value"] =
            "https://host/x?redirect=passkey%3DSECRET-1&keep=ok";
        extra["deep_nested_query"] =
            "https://h/?a=https://h/?b=https://h/?c=https://h/?passkey=DEEP-SECRET";
        extra["encoded_userinfo_nested"] =
            "https://host/x?ref=https://u%3Ap%40other/y?passkey=NESTED-ENC-USER";
        extra["encoded_userinfo_authority"] =
            "https://u%3Ap%40other/y?passkey=MAIN-ENC-USER";
        extra["encoded_userinfo_authority_bare"] =
            "https://u%3Ap%40other/y";
        extra["encoded_userinfo_authority_no_slash"] =
            "https://u%3Ap%40other?keep=1&passkey=BARE-ENC-SECRET";
        // Issue 26-12-31-0446 F2/F11: last literal '@' bounds the host when an
        // unencoded password embeds '@'; encoded userinfo keeps "***@host".
        extra["multiple_at_userinfo"] =
            "https://user:p@ssword@host/announce?passkey=MULTI-AT-SECRET";
        extra["multiple_at_userinfo_q"] =
            "https://u?p@ss@h.example/x?passkey=MULTI-AT-Q-SECRET";
        extra["encoded_userinfo_multi_at"] =
            "https://u%3Ap%40other%40deep/y?passkey=ENC-MULTI-AT-SECRET";
        // Review r1 F1/F2/F5/F6: no-path query with '/' or '@', and already
        // masked userinfo whose host contains encoded '%40' (idempotency).
        extra["query_slash_no_path"] =
            "https://tracker.example?passkey=MYSECRET&redirect=/foo";
        extra["query_at_no_path"] =
            "https://u:p@host?email=a@example.com";
        extra["masked_userinfo_encoded_host"] =
            "https://***@ss%40host.example/announce?passkey=MASKED-ENC-HOST";
        extra["Session_Plain"] = "SESSION-PLAIN-SECRET";
        extra["Access_Key"] = "ACCESS-PLAIN-SECRET";
        extra["ApiKey_Plain"] = "APIKEY-PLAIN-SECRET";
        extra["Pwd_Plain"] = "PWD-PLAIN-SECRET";
        extra["Credential_Plain"] = "CREDENTIAL-PLAIN-SECRET";
        extra["Secret_Key"] = "SECRETKEY-PLAIN-SECRET";
        extra["Signature"] = "SIGNATURE-PLAIN-SECRET";
        extra["Auth"] = "Bearer AUTH-PLAIN-SECRET";
        extra["Pass"] = "PASS-PLAIN-SECRET";
        extra["Authority_Url"] = "https://u:p@h/x?keep=1";
        extra["query_userinfo_at"] =
            "https://u?p@ss@h.example?email=a@example.com&passkey=SECRET";
        extra["benign_encoded_value"] =
            "https://host/x?title=a%3Db&email=user%40example";
        extra["counter"] = WebJson::parse("18446744073709551615");  // uint64 max
        extra["speed"] = WebJson::parse(R"({"curve_enabled":true,"upload_kib":1024,"neg":-5,"ratio":0.42626,"name":"x\"y","nested":{"token":"plain","url":"https://u:p@h/x","Passwd":"plain-nested-pw","list":["a",{"k":"v","Api_Key":"plain-deep-key"},null]},"n":null})");
        check_writer_matches_dom_full(rows_v1, 1, extra);
        WebJson snapshot = writer_snapshot(rows_v1, 1);
        for (auto it = extra.begin(); it != extra.end(); ++it) {
            snapshot[it.key()] = it.value();
        }
        const auto typed = typed_rows(rows_v1);
        const std::string body = writer_body(
            snapshot, auto_qb::webui::StateDeltaTracker().apply(1, snapshot, "", 0, false),
            *typed, "");
        CHECK(body.find("\"api_token\":\"********\"") != std::string::npos);
        CHECK(body.find("\"Password\":\"********\"") != std::string::npos);
        CHECK(body.find("\"API_KEY\":\"********\"") != std::string::npos);
        CHECK(body.find("\"Tracker_Token\":\"********\"") != std::string::npos);
        CHECK(body.find("\"Secret_Empty\":\"\"") != std::string::npos);
        CHECK(body.find("\"Cookie_Set\":\"********\"") != std::string::npos);
        CHECK(body.find("\"counter\":18446744073709551615") != std::string::npos);
        CHECK(body.find("\"note\":\"https://***@n.example/x\"") != std::string::npos);
        CHECK(body.find("\"note_query\":\"https://***@n.example/x"
                        "?passkey=***&keep=ok#frag\"") != std::string::npos);
        CHECK(body.find("\"tracker_url\":\"https://host.example/announce"
                        "?site_key=***&plain=***\"") != std::string::npos);
        CHECK(body.find("\"magnet_uri\":\"magnet:?xt=***&custom=***\"") !=
              std::string::npos);
        CHECK(body.find("\"pre_url_query\":\"why? https://***@h.example/x?passkey=***\"") !=
              std::string::npos);
        CHECK(body.find("\"q_in_userinfo\":\"https://***@h.example/x?passkey=***\"") !=
              std::string::npos);
        CHECK(body.find("\"mixed_case_query\":\"https://***@m.example/x"
                        "?PASSKEY=***&ToKeN=***&empty=&passkey=***&token=***\"") !=
              std::string::npos);
        CHECK(body.find("\"fragment_cred\":\"https://f.example/x#keep?passkey=***\"") !=
              std::string::npos);
        CHECK(body.find("\"semicolon_query\":\"https://s.example/x?keep=1;passkey=***\"") !=
              std::string::npos);
        CHECK(body.find("\"nested_query\":\"https://n.example/x?redirect=***\"") !=
              std::string::npos);
        CHECK(body.find("\"upper_magnet\":\"MAGNET:?xt=***&custom=***\"") !=
              std::string::npos);
        CHECK(body.find("\"no_slash_query\":\"https://host?passkey=***#frag\"") !=
              std::string::npos);
        CHECK(body.find("\"url\":\"magnet:?xt=***&tr=***\"") != std::string::npos);
        CHECK(body.find("\"uri\":\"MAGNET:?xt=***&custom=***\"") != std::string::npos);
        CHECK(body.find("\"key_table\":\"https://k.example/x?auth=***&authorization=***"
                        "&pwd=***&pass=***&sig=***&signature=***&apikey=***"
                        "&api_key=***&access_key=***&secret_key=***"
                        "&credential=***&session=***&cookie=***&uid=***&sid=***#frag\"") !=
              std::string::npos);
        CHECK(body.find("\"encoded_nested\":\"https://e.example/x?redirect=***\"") !=
              std::string::npos);
        CHECK(body.find("\"uri_with_nested_scheme\":\"magnet:?xt=***&passkey=***&tr=***\"") !=
              std::string::npos);
        CHECK(body.find("\"magnet_in_fragment\":\"https://host.example/x"
                        "?passkey=***#magnet:\"") != std::string::npos);
        CHECK(body.find("\"magnet_in_value\":\"https://host/x"
                        "?passkey=***&ref=***\"") != std::string::npos);
        CHECK(body.find("\"comment_nested\":\"https://host/x"
                        "?ref=magnet:?xt=***&custom=keep\"") != std::string::npos);
        CHECK(body.find("\"fragment_nested_url\":\"https://host/x"
                        "#https://***@other/y?passkey=***\"") != std::string::npos);
        CHECK(body.find("\"fragment_mixed\":\"https://host/x"
                        "#passkey=***&ref=https://***@mixed.example/y\"") !=
              std::string::npos);
        CHECK(body.find("\"fragment_encoded\":\"https://host/x#***\"") !=
              std::string::npos);
        CHECK(body.find("\"fragment_encoded_userinfo\":\"https://host/x"
                        "#keep=1&***\"") != std::string::npos);
        CHECK(body.find("\"encoded_cred_query\":\"https://host/x"
                        "?keep=1&***\"") != std::string::npos);
        CHECK(body.find("\"fragment_encoded_cred\":\"https://host/x#***\"") !=
              std::string::npos);
        CHECK(body.find("\"fragment_encoded_userinfo_query\":\"https://host/x#***\"") !=
              std::string::npos);
        CHECK(body.find("\"fragment_semicolon\":\"https://host/x"
                        "#passkey=***;ref=https://***@other/y?passkey=***\"") !=
              std::string::npos);
        CHECK(body.find("\"tracker_fragment\":\"https://host/announce"
                        "?passkey=***#keep=***\"") != std::string::npos);
        CHECK(body.find("\"uri_userinfo_nested\":\"magnet:?xt=***&tr=***&passkey=***\"") !=
              std::string::npos);
        CHECK(body.find("\"encoded_cred_value\":\"https://host/x"
                        "?redirect=***&keep=ok\"") != std::string::npos);
        CHECK(body.find("\"deep_nested_query\":\"https://h/?a=https://h/"
                        "?b=https://h/?c=https://h/?passkey=***\"") !=
              std::string::npos);
        CHECK(body.find("\"encoded_userinfo_nested\":\"https://host/x?ref=***\"") !=
              std::string::npos);
        CHECK(body.find("\"encoded_userinfo_authority\":\"https://***@other/y"
                        "?passkey=***\"") != std::string::npos);
        CHECK(body.find("\"encoded_userinfo_authority_bare\":\"https://***@other/y\"") !=
              std::string::npos);
        CHECK(body.find("\"encoded_userinfo_authority_no_slash\":\"https://***@other"
                        "?keep=1&passkey=***\"") != std::string::npos);
        CHECK(body.find("\"multiple_at_userinfo\":\"https://***@host/announce"
                        "?passkey=***\"") != std::string::npos);
        CHECK(body.find("\"multiple_at_userinfo_q\":\"https://***@h.example/x"
                        "?passkey=***\"") != std::string::npos);
        CHECK(body.find("\"encoded_userinfo_multi_at\":\"https://***@deep/y"
                        "?passkey=***\"") != std::string::npos);
        CHECK(body.find("\"query_slash_no_path\":\"https://tracker.example"
                        "?passkey=***&redirect=***\"") != std::string::npos);
        CHECK(body.find("\"query_at_no_path\":\"https://***@host"
                        "?email=a@example.com\"") != std::string::npos);
        CHECK(body.find("\"masked_userinfo_encoded_host\":\"https://***@ss%40host.example"
                        "/announce?passkey=***\"") != std::string::npos);
        CHECK(body.find("\"Session_Plain\":\"********\"") != std::string::npos);
        CHECK(body.find("\"Access_Key\":\"********\"") != std::string::npos);
        CHECK(body.find("\"ApiKey_Plain\":\"********\"") != std::string::npos);
        CHECK(body.find("\"Pwd_Plain\":\"********\"") != std::string::npos);
        CHECK(body.find("\"Credential_Plain\":\"********\"") != std::string::npos);
        CHECK(body.find("\"Secret_Key\":\"********\"") != std::string::npos);
        CHECK(body.find("\"Signature\":\"********\"") != std::string::npos);
        CHECK(body.find("\"Auth\":\"********\"") != std::string::npos);
        CHECK(body.find("\"Pass\":\"********\"") != std::string::npos);
        CHECK(body.find("\"Authority_Url\":\"https://***@h/x?keep=1\"") !=
              std::string::npos);
        CHECK(body.find("\"query_userinfo_at\":\"https://***@h.example"
                        "?email=a@example.com&passkey=***\"") != std::string::npos);
        CHECK(body.find("u%3Ap%40other") == std::string::npos);
        CHECK(body.find("BARE-ENC-SECRET") == std::string::npos);
        CHECK(body.find("\"benign_encoded_value\":\"https://host/x"
                        "?title=a%3Db&email=user%40example\"") !=
              std::string::npos);
        CHECK(body.find("\"api_token\"") != std::string::npos);
        for (const char* plain : {"plain-token", "plain-password", "plain-api-key",
                                  "plain-tracker-token", "plain-nested-pw",
                                  "plain-deep-key", "secret-pk", "xyz",
                                  "site-secret", "upper-secret", "mixed-token",
                                  "frag-secret", "semi-secret", "nested-secret",
                                  "upper-magnet-secret", "u?p@h.example",
                                  "noslash-secret", "MAGNET-SECRET",
                                  "GENERIC-UPPER-MAGNET", "AUTH-V", "AUTHZ-V",
                                  "PWD-V", "PASS-V", "SIG-V", "SIG2-V",
                                  "APIKEY-V", "APIKEY2-V", "ACCESS-V",
                                  "SECRETKEY-V", "CRED-V", "SESS-V", "COOK-V",
                                  "UID-V", "SID-V", "ENCODED-SECRET",
                                  "NESTED-MAGNET", "LEAK", "u:p@other",
                                  "GENERIC-NESTED-MAGNET",
                                  "FRAG-NESTED-SECRET", "FRAG-MIXED",
                                  "u:p@mixed.example", "FRAG-ENCODED",
                                  "u%3Ap%40other", "ENC-QUERY-SECRET",
                                  "FRAG-ENCODED", "F32-SECRET", "FRAG-SEMI",
                                  "SEMI-PASS", "TRACKER-FRAG",
                                  "NESTED-USERINFO", "SECRET-1",
                                  "DEEP-SECRET", "NESTED-ENC-USER",
                                  "MAIN-ENC-USER", "MULTI-AT-SECRET",
                                  "MULTI-AT-Q-SECRET", "ENC-MULTI-AT-SECRET",
                                  "ssword@host", "MYSECRET", "MASKED-ENC-HOST",
                                  "SESSION-PLAIN-SECRET", "ACCESS-PLAIN-SECRET",
                                  "APIKEY-PLAIN-SECRET", "PWD-PLAIN-SECRET",
                                  "CREDENTIAL-PLAIN-SECRET",
                                  "SECRETKEY-PLAIN-SECRET",
                                  "SIGNATURE-PLAIN-SECRET",
                                  "AUTH-PLAIN-SECRET", "PASS-PLAIN-SECRET"}) {
            CHECK(body.find(plain) == std::string::npos);
        }
    }

    // Review F12: snapshots without `status` or `rid`, and one whose rid is
    // not an integer, are still writer-shaped; its bytes equal the DOM path's
    // (`status` lands after the snapshot's keys, `rid` after the tracker's).
    {
        const auto typed = typed_rows(rows_v1);
        const WebJson base = writer_snapshot(rows_v1, 1);
        std::vector<WebJson> variants(4, base);
        variants[0].erase("status");
        variants[1].erase("rid");
        variants[2]["rid"] = "stale-rid";
        variants[3].erase("status");
        variants[3].erase("rid");
        for (const WebJson& variant : variants) {
            CHECK(auto_qb::webui::state_body_direct_shape(variant));
            check_writer_matches_dom_snapshot(variant, *typed);
        }
        const std::string no_status = writer_body(
            variants[0], auto_qb::webui::StateDeltaTracker().apply(1, variants[0], "", 0, false),
            *typed, "");
        // Without a status member build_state_status starts from the whole
        // snapshot, so the rebuilt status leads with the recomputed counts.
        CHECK(no_status.find("\"status\":{\"groups\":3,\"torrents\":4,") !=
              std::string::npos);
        CHECK_EQ(count_occurrences(no_status, "\"status\":"), 1U);
        const std::string no_rid = writer_body(
            variants[1], auto_qb::webui::StateDeltaTracker().apply(1, variants[1], "", 0, false),
            *typed, "");
        CHECK(no_rid.find("\"rid\":1,\"updated\":true,\"full\":true,") !=
              std::string::npos);
        CHECK_EQ(count_occurrences(no_rid, "\"rid\":"), 1U);
        const std::string stale_rid = writer_body(
            variants[2], auto_qb::webui::StateDeltaTracker().apply(1, variants[2], "", 0, false),
            *typed, "");
        CHECK(stale_rid.find("\"rid\":1,") != std::string::npos);
        CHECK_EQ(count_occurrences(stale_rid, "\"rid\":"), 1U);
    }

    // Grisu2 text really is what the body carries (not the shortest form).
    {
        const WebJson snapshot = writer_snapshot(rows_v1, 1);
        const auto typed = typed_rows(rows_v1);
        const std::string body = writer_body(
            snapshot, auto_qb::webui::StateDeltaTracker().apply(1, snapshot, "", 0, false),
            *typed, "");
        CHECK(body.find("\"progress\":0.42625999999999997") != std::string::npos);
        CHECK(body.find("\"ratio\":1.8075454229834509") != std::string::npos);
        CHECK(body.find("\"ratio_limit\":-0.0") != std::string::npos);
        CHECK(body.find("\"availability\":9.999999999999999e+22") != std::string::npos);
        CHECK(body.find("\"progress\":null") != std::string::npos);
        CHECK(body.find("\"ratio\":null") != std::string::npos);
        CHECK(body.find("\"eta\":-9223372036854775808") != std::string::npos);
        CHECK(body.find("\"size\":9223372036854775807") != std::string::npos);
        CHECK(body.find("\"priority\":-7") != std::string::npos);
        // URL-rule edge cases: only the userinfo of the first URL authority.
        CHECK(body.find("\"save_path\":\"https://***@already.example/x\"") != std::string::npos);
        CHECK(body.find("\"content_path\":\"https://@empty-user.example/x\"") != std::string::npos);
        CHECK(body.find("\"root_path\":\"https://host.example/@after-slash\"") != std::string::npos);
        // The '@' itself stays: only the text between "://" and '@' goes.
        CHECK(body.find("\"created_by\":\"a@b://***@d\"") != std::string::npos);
        CHECK(body.find("\"comment\":\"mailto:a@b.example?x=https://y\"") != std::string::npos);
        CHECK(body.find("\"tracker\":\"udp://***@tracker.example:80/announce?passkey=***\"") != std::string::npos);
        // Group rows mask their category; the categories map key is not a value.
        CHECK(body.find("\"key\":\"https://***@cat.example/c\"") != std::string::npos);
        CHECK(body.find("\"tracker\":\"udp://user:pw@") == std::string::npos);
        CHECK(body.find("passkey=abc") == std::string::npos);
    }

    // Delta: changed row, new row, removed row; patch rows are written from
    // the tracker's DOM with the same redaction as the DOM path.
    {
        auto rows_v2 = writer_rows_v1();
        rows_v2[0].tracker =
            "https://changed:pw@t.example/announce?passkey=delta-secret";
        rows_v2[0].comment = "https://changed:pw@c.example/x";
        rows_v2[0].progress = 0.39501;
        rows_v2[1].category = "movies";
        rows_v2.erase(rows_v2.begin() + 2);  // row-c removed
        contracts::Torrent added;
        added.id = "row-e";
        added.hash_v1 = "row-e";
        added.category = "TV";
        added.name = "new https://n:pw@n.example/x";
        added.tracker = "https://n:pw@tr.example/a?passkey=added-secret";
        added.tags = {"https://n:pw@tag.example/t"};
        rows_v2.push_back(std::move(added));
        const WebJson snapshot_v1 = writer_snapshot(rows_v1, 1);
        const WebJson snapshot_v2 = writer_snapshot(rows_v2, 2);
        const auto typed_v1 = typed_rows(rows_v1);
        const auto typed_v2 = typed_rows(rows_v2);
        for (const std::string& view : {std::string("group"), std::string("torrent"),
                                        std::string("show")}) {
            auto_qb::webui::StateDeltaTracker dom_tracker;
            auto_qb::webui::StateDeltaTracker writer_tracker;
            (void)dom_tracker.apply(1, snapshot_v1, view, 0);
            (void)writer_tracker.apply(1, snapshot_v1, view, 0, false);
            const std::string dom = dom_body(
                snapshot_v2, dom_tracker.apply(2, snapshot_v2, view, 1));
            const std::string written = writer_body(
                snapshot_v2, writer_tracker.apply(2, snapshot_v2, view, 1, false),
                *typed_v2, view);
            CHECK_EQ(written, dom);
            if (view == "torrent") {
                CHECK(dom.find("\"removed\":{\"torrents\":[\"row-c\"]") != std::string::npos);
                CHECK(dom.find("\"comment\":\"https://***@c.example/x\"") != std::string::npos);
                CHECK(dom.find("changed:pw@") == std::string::npos);
                CHECK(dom.find("\"tracker\":\"https://***@t.example/announce?passkey=***\"") !=
                      std::string::npos);
                CHECK(dom.find("\"tracker\":\"https://***@tr.example/a?passkey=***\"") !=
                      std::string::npos);
                CHECK(dom.find("delta-secret") == std::string::npos);
                CHECK(dom.find("added-secret") == std::string::npos);
                CHECK(dom.find("\"name\":\"new https://***@n.example/x\"") != std::string::npos);
                CHECK(dom.find("\"tags\":[\"https://n:pw@tag.example/t\"]") != std::string::npos);
            }
        }
    }

    // Review F7: the output buffer is sized for the rows the response
    // carries.  Over a large store the unchanged poll asks for head room
    // only, a delta for its patches, a full response for every row.
    {
        std::vector<contracts::Torrent> many;
        for (int i = 0; i < 5000; ++i) {
            contracts::Torrent t;
            t.id = "bulk-" + std::to_string(i);
            t.hash_v1 = t.id;
            t.name = "Torrent " + std::to_string(i);
            many.push_back(std::move(t));
        }
        const WebJson snapshot = writer_snapshot(many, 1);
        const auto typed = typed_rows(many);
        std::vector<contracts::Torrent> many_v2;  // Torrent is move-only
        for (const auto& t : many) many_v2.push_back(t.clone());
        many_v2[0].name = "renamed-0";
        many_v2[1].name = "renamed-1";
        const WebJson snapshot_v2 = writer_snapshot(many_v2, 2);
        const auto typed_v2 = typed_rows(many_v2);
        auto_qb::webui::StateDeltaTracker tracker;
        const WebJson full_head = tracker.apply(1, snapshot, "torrent", 0, false);
        const WebJson unchanged_head = tracker.apply(1, snapshot, "torrent", 1, false);
        const WebJson delta_head = tracker.apply(2, snapshot_v2, "torrent", 1, false);
        CHECK_EQ(full_head.value("full", false), true);
        CHECK_EQ(unchanged_head.value("updated", true), false);
        CHECK_EQ(delta_head.value("full", true), false);
        CHECK_EQ(delta_head.at("delta").at("torrents").size(), 2U);

        // What write_state_body() really allocates (review r2 F16), observed
        // through this binary's operator new: one writer call per response
        // kind, nothing else inside the window.
        const auto write_observed = [&](const WebJson& snap, const WebJson& head,
                                        const contracts::Snapshot& rows,
                                        std::size_t& largest) {
            std::optional<std::string> body;
            largest = largest_allocation([&] {
                body = auto_qb::webui::write_state_body(
                    auto_qb::webui::StateBodyParts{
                        snap,
                        auto_qb::webui::build_state_status(snap, kWriterVersion),
                        head, rows, "torrent"});
            });
            CHECK(body.has_value());
            return body.value_or(std::string());
        };
        std::size_t unchanged_largest = 0;
        std::size_t full_largest = 0;
        std::size_t delta_largest = 0;
        const std::string unchanged_text =
            write_observed(snapshot, unchanged_head, *typed, unchanged_largest);
        const std::string full_text =
            write_observed(snapshot, full_head, *typed, full_largest);
        const std::string delta_text =
            write_observed(snapshot_v2, delta_head, *typed_v2, delta_largest);
        // The bodies are the three kinds they claim to be.
        CHECK(unchanged_text.find("\"updated\":false,\"full\":false}") !=
              std::string::npos);
        CHECK(unchanged_text.find("\"torrents\":[") == std::string::npos);
        CHECK(full_text.size() > 1024U * 1024U);
        CHECK(full_text.find("\"name\":\"Torrent 4999\"") != std::string::npos);
        CHECK(delta_text.find("\"name\":\"renamed-0\"") != std::string::npos);
        CHECK(delta_text.find("\"name\":\"Torrent 4999\"") == std::string::npos);
        // Over 5000 rows the unchanged poll and the two-patch delta make no
        // single allocation of 64 KiB or more; the full response asks for its
        // whole buffer up front, in one allocation.
        CHECK(unchanged_largest > 0U);
        CHECK(unchanged_largest < 64U * 1024U);
        CHECK(delta_largest > 0U);
        CHECK(delta_largest < 64U * 1024U);
        CHECK(full_largest >= many.size() * 1000U);
    }

    // Invalid UTF-8: the writer declines and the DOM path keeps raising the
    // historical nlohmann error (the route wrapper turns it into a 500).
    {
        auto rows = writer_rows_v1();
        rows[1].name = std::string("bad\x80 utf8");
        const WebJson snapshot = writer_snapshot(rows, 1);
        const auto typed = typed_rows(rows);
        auto_qb::webui::StateDeltaTracker tracker;
        const WebJson head = tracker.apply(1, snapshot, "", 0, false);
        const auto body = auto_qb::webui::write_state_body(
            auto_qb::webui::StateBodyParts{snapshot,
                                           auto_qb::webui::build_state_status(snapshot, kWriterVersion),
                                           head, *typed, ""});
        CHECK(!body.has_value());
        bool threw = false;
        try {
            (void)dom_body(snapshot, auto_qb::webui::StateDeltaTracker().apply(1, snapshot, "", 0));
        } catch (const nlohmann::json::type_error&) {
            threw = true;
        }
        CHECK(threw);
    }
}

// Read model with typed rows on top of a synthetic DOM snapshot (the rows
// are static, so publishing them next to a fresh copy of the DOM is sound).
class TypedStateModel final : public StaticWebReadModel {
public:
    TypedStateModel(WebJson state, std::shared_ptr<const contracts::Snapshot> rows)
        : StaticWebReadModel(std::move(state)), rows_(std::move(rows)) {}

    contracts::WebStateView state_view() override {
        return {StaticWebReadModel::state_snapshot(), rows_};
    }

private:
    std::shared_ptr<const contracts::Snapshot> rows_;
};

// The typed model against the plain model over HTTP (review F12): both must
// answer 200 with the same bytes.  The typed reply comes back for literal
// checks.
ApiResponse typed_matches_untyped(const WebJson& state,
                                  const std::string& path) {
    const auto typed_model = std::make_shared<TypedStateModel>(
        state, typed_rows(writer_rows_v1()));
    const auto untyped_model = std::make_shared<StaticWebReadModel>(state);
    typed_model->set_state_revision(1);
    untyped_model->set_state_revision(1);
    auto typed_web = make_module(0, "", true, typed_model);
    auto untyped_web = make_module(0, "", true, untyped_model);
    const httplib::Headers identity{{"Accept-Encoding", "identity"}};
    const auto typed = request(*typed_web, "GET", path, "", identity);
    const auto untyped = request(*untyped_web, "GET", path, "", identity);
    CHECK_EQ(typed.status, 200);
    CHECK_EQ(untyped.status, 200);
    CHECK_EQ(typed.body, untyped.body);
    return typed;
}

// Same model without typed rows: the DOM path (plain StaticWebReadModel).
void test_state_typed_model_takes_writer_and_falls_back() {
    const auto rows = writer_rows_v1();
    const WebJson state = writer_snapshot(rows, 1);
    auto typed_model = std::make_shared<TypedStateModel>(state, typed_rows(rows));
    auto untyped_model = std::make_shared<StaticWebReadModel>(state);
    typed_model->set_state_revision(1);
    untyped_model->set_state_revision(1);
    auto typed_web = make_module(0, "", true, typed_model);
    auto untyped_web = make_module(0, "", true, untyped_model);
    for (const std::string& view : {std::string(), std::string("group"),
                                    std::string("torrent"), std::string("show")}) {
        const std::string path = "/api/state?rid=0" + (view.empty() ? std::string() : "&view=" + view);
        const auto typed = request(*typed_web, "GET", path, "", {{"Accept-Encoding", "identity"}});
        const auto untyped = request(*untyped_web, "GET", path, "", {{"Accept-Encoding", "identity"}});
        CHECK_EQ(typed.status, 200);
        CHECK_EQ(typed.body, untyped.body);
        CHECK_EQ(response_header(typed.headers, "ETag"), response_header(untyped.headers, "ETag"));
    }
    // Cache hit on the shared body, then 304.
    const auto again = request(*typed_web, "GET", "/api/state?rid=0", "",
                               {{"Accept-Encoding", "identity"}});
    CHECK_EQ(again.body, request(*untyped_web, "GET", "/api/state?rid=0", "",
                                 {{"Accept-Encoding", "identity"}}).body);
    CHECK_EQ(response_header(again.headers, "Server-Timing"), std::string("state;dur=0.000"));

    // A DOM shape the writer does not model (singles/shows present) keeps the
    // DOM path even though typed rows exist.
    auto rows_v2 = writer_rows_v1();
    rows_v2[0].name = "changed after shows appeared";
    WebJson with_shows = writer_snapshot(rows_v2, 2);
    with_shows["shows"] = {{"list", WebJson::array()}, {"unrecognized", WebJson::array()}};
    typed_model->set_state(with_shows);
    typed_model->set_state_revision(2);
    untyped_model->set_state(with_shows);
    untyped_model->set_state_revision(2);
    const auto shows_typed = request(*typed_web, "GET", "/api/state?rid=0&view=show", "",
                                     {{"Accept-Encoding", "identity"}});
    const auto shows_untyped = request(*untyped_web, "GET", "/api/state?rid=0&view=show", "",
                                       {{"Accept-Encoding", "identity"}});
    CHECK(shows_typed.body.find("\"shows\":{\"list\":[],\"unrecognized\":[]}") != std::string::npos);
    CHECK(shows_typed.body.find("changed after shows appeared") != std::string::npos);
    CHECK_EQ(shows_typed.body, shows_untyped.body);

    // Review F11: the version advance (1 -> 2) cleared the cache before the
    // new entry went in, so the footprint is that one entry alone (not the
    // four version-1 entries plus it) and a single LRU node is left.
    // invalidate_read_model() empties it and the next request refills it.
    {
        auto fresh_model = std::make_shared<StaticWebReadModel>(with_shows);
        fresh_model->set_state_revision(2);
        auto fresh_web = make_module(0, "", true, fresh_model);
        CHECK_EQ(request(*fresh_web, "GET", "/api/state?rid=0&view=show", "",
                         {{"Accept-Encoding", "identity"}}).status, 200);
        const std::size_t single = fresh_web->state_cache_bytes_used();
        CHECK(single > 0);
        CHECK_EQ(typed_web->state_cache_bytes_used(), single);
        CHECK_EQ(typed_web->state_cache_entries(), 1U);
        typed_web->invalidate_read_model();
        CHECK_EQ(typed_web->state_cache_bytes_used(), 0U);
        CHECK_EQ(typed_web->state_cache_entries(), 0U);
        const auto refilled = request(*typed_web, "GET", "/api/state?rid=0&view=show", "",
                                      {{"Accept-Encoding", "identity"}});
        CHECK_EQ(refilled.status, 200);
        CHECK_EQ(refilled.body, shows_typed.body);
        CHECK_EQ(typed_web->state_cache_bytes_used(), single);
        CHECK_EQ(typed_web->state_cache_entries(), 1U);
    }

    // Review F12 / F5: shapes the writer does not model keep the DOM path
    // although typed rows are present, and the bytes equal the plain model's.
    {
        const WebJson base = writer_snapshot(writer_rows_v1(), 1);

        // Non-array groups: the tracker emits [], never the store's groups.
        WebJson object_groups = base;
        object_groups["groups"] = WebJson::object();
        CHECK(!auto_qb::webui::state_body_direct_shape(object_groups));
        const auto groups_reply = typed_matches_untyped(object_groups, "/api/state?rid=0");
        CHECK(groups_reply.body.find("\"groups\":[]") != std::string::npos);
        CHECK(groups_reply.body.find("\"key\":") == std::string::npos);

        // Null torrents: likewise.
        WebJson null_torrents = base;
        null_torrents["torrents"] = nullptr;
        CHECK(!auto_qb::webui::state_body_direct_shape(null_torrents));
        const auto torrents_reply = typed_matches_untyped(null_torrents, "/api/state?rid=0");
        CHECK(torrents_reply.body.find("\"torrents\":[]") != std::string::npos);
        CHECK(torrents_reply.body.find("\"progress\":") == std::string::npos);

        // Tracker keys already in the snapshot (F5): the DOM path overwrites
        // them in place, so every key appears once and no stale text stays.
        WebJson clash = base;
        clash["updated"] = "stale-updated";
        clash["full"] = "stale-full";
        clash["delta"] = WebJson::object();
        clash["removed"] = WebJson::object();
        CHECK(!auto_qb::webui::state_body_direct_shape(clash));
        const auto clash_reply = typed_matches_untyped(clash, "/api/state?rid=0");
        CHECK(clash_reply.body.find("stale-") == std::string::npos);
        for (const char* key : {"\"updated\":", "\"full\":", "\"delta\":", "\"removed\":"}) {
            CHECK_EQ(count_occurrences(clash_reply.body, key), 1U);
        }
        CHECK(clash_reply.body.find(
                  "\"updated\":true,\"full\":true,\"delta\":{},"
                  "\"removed\":{},\"groups\":[") != std::string::npos);
    }

    // Invalid UTF-8 in a typed row: the fallback keeps the historical 500.
    auto bad_rows = writer_rows_v1();
    bad_rows[0].comment = std::string("bad\x80 utf8");
    auto bad_model = std::make_shared<TypedStateModel>(writer_snapshot(bad_rows, 1), typed_rows(bad_rows));
    bad_model->set_state_revision(1);
    auto untyped_bad = std::make_shared<StaticWebReadModel>(writer_snapshot(bad_rows, 1));
    untyped_bad->set_state_revision(1);
    auto bad_web = make_module(0, "", true, bad_model);
    auto bad_untyped_web = make_module(0, "", true, untyped_bad);
    const auto bad = request(*bad_web, "GET", "/api/state?rid=0", "", {{"Accept-Encoding", "identity"}});
    const auto bad_untyped = request(*bad_untyped_web, "GET", "/api/state?rid=0", "", {{"Accept-Encoding", "identity"}});
    CHECK_EQ(bad.status, 500);
    CHECK_EQ(bad_untyped.status, 500);
    CHECK_EQ(bad.body, bad_untyped.body);
    CHECK(bad.body.find("internal server error") != std::string::npos);
}

// Independent FNV-1a 64-bit (the ETag algorithm: over the raw body).
std::string test_fnv1a_64_hex(const std::string& input) {
    std::uint64_t hash = 0xcbf29ce484222325ULL;
    for (unsigned char byte : input) {
        hash ^= byte;
        hash *= 0x100000001b3ULL;
    }
    std::ostringstream out;
    out << std::hex << std::setw(16) << std::setfill('0') << hash;
    return out.str();
}

void test_state_cache_etag_budget_and_304_gzip() {
    // Known FNV-1a vectors first, so the ETag check below is independent.
    CHECK_EQ(test_fnv1a_64_hex(""), std::string("cbf29ce484222325"));
    CHECK_EQ(test_fnv1a_64_hex("a"), std::string("af63dc4c8601ec8c"));
    CHECK_EQ(test_fnv1a_64_hex("foobar"), std::string("85944171f73967e8"));

    auto model = std::make_shared<CountingStateModel>();
    WebJson state;
    state["rid"] = 1;
    state["status"] = {{"groups", 120}};
    state["groups"] = WebJson::array();
    for (int i = 0; i < 120; ++i) {
        state["groups"].push_back(WebJson::object(
            {{"key", "group-" + std::to_string(i)},
             {"name", std::string(120, 'x')},
             {"count", 1},
             {"members", WebJson::array({"t-" + std::to_string(i)})}}));
    }
    state["torrents"] = WebJson::array();
    for (int i = 0; i < 40; ++i) {
        state["torrents"].push_back(WebJson::object(
            {{"hash", "t-" + std::to_string(i)},
             {"name", "Torrent " + std::to_string(i)},
             {"size", i},
             {"tracker", "https://u:p@t.example/announce"}}));
    }
    model->set_state(state);
    model->set_state_revision(1);

    const std::string paths[] = {
        "/api/state?rid=0",
        "/api/state?rid=0&view=group",
        "/api/state?rid=0&view=torrent",
        "/api/state?rid=0&view=show",
    };
    const httplib::Headers identity{{"Accept-Encoding", "identity"}};

    // Pass 1 (default budget): ETag of a fixed body == FNV-1a of the raw
    // body; also records each entry's footprint.
    std::vector<std::string> bodies;
    std::vector<std::size_t> bytes_after;
    std::string first_etag;
    std::size_t bytes_after_gzip = 0;
    std::string gzip_of_first;
    {
        auto web = make_module(0, "", true, model);
        for (const std::string& path : paths) {
            const auto reply = request(*web, "GET", path, "", identity);
            CHECK_EQ(reply.status, 200);
            bodies.push_back(reply.body);
            bytes_after.push_back(web->state_cache_bytes_used());
        }
        const std::string etag = response_header(
            request(*web, "GET", paths[0], "", identity).headers, "ETag");
        CHECK_EQ(etag, "W/\"" + test_fnv1a_64_hex(bodies[0]) + "\"");
        first_etag = etag;
        // Lazy gzip: nothing compressed until a client accepts it; the cached
        // entry then grows by the gzip buffer.
        const std::size_t before_gzip = web->state_cache_bytes_used();
        const auto compressed = request(*web, "GET", paths[0], "",
                                        {{"Accept-Encoding", "gzip"}}, false);
        CHECK_EQ(compressed.status, 200);
        CHECK_EQ(response_header(compressed.headers, "Content-Encoding"), std::string("gzip"));
        CHECK_EQ(response_header(compressed.headers, "ETag"), first_etag);
        CHECK_EQ(response_header(compressed.headers, "Content-Length"),
                 std::to_string(compressed.body.size()));
        CHECK_EQ(gzip_decompress(compressed.body), bodies[0]);
        bytes_after_gzip = web->state_cache_bytes_used();
        CHECK(bytes_after_gzip > before_gzip);
        gzip_of_first = compressed.body;
        // The second gzip request is served from the shared gzip body.
        const auto again = request(*web, "GET", paths[0], "",
                                   {{"Accept-Encoding", "gzip"}}, false);
        CHECK_EQ(again.body, gzip_of_first);
        CHECK_EQ(web->state_cache_bytes_used(), bytes_after_gzip);
    }

    const std::size_t total = bytes_after.back();
    CHECK(total > 0);

    // Pass 2: one byte short of holding all four entries -> the least
    // recently used entry is evicted, the newest stay.
    {
        WebRuntimeOptions options;
        options.state_cache_byte_budget = total - 1;
        auto web = make_module(0, "", true, model, options);
        const int before = model->snapshots.load();
        for (std::size_t i = 0; i < 4; ++i) {
            const auto reply = request(*web, "GET", paths[i], "", identity);
            CHECK_EQ(reply.body, bodies[i]);
        }
        CHECK_EQ(model->snapshots.load(), before + 4);
        // Evicting the first entry leaves exactly its footprint free.
        CHECK_EQ(web->state_cache_bytes_used(), total - bytes_after[0]);
        // Recomputed body == the uncached one.
        const auto evicted = request(*web, "GET", paths[0], "", identity);
        CHECK_EQ(evicted.body, bodies[0]);
        CHECK_EQ(model->snapshots.load(), before + 5);
        // Its re-insertion evicts the next LRU entry (paths[1], footprint
        // bytes_after[1] - bytes_after[0]); the newest ones stay cached.
        CHECK_EQ(web->state_cache_bytes_used(),
                 total - (bytes_after[1] - bytes_after[0]));
        const auto newest = request(*web, "GET", paths[3], "", identity);
        CHECK_EQ(newest.body, bodies[3]);
        CHECK_EQ(model->snapshots.load(), before + 5);
        const auto third = request(*web, "GET", paths[2], "", identity);
        CHECK_EQ(third.body, bodies[2]);
        CHECK_EQ(model->snapshots.load(), before + 5);
        const auto second = request(*web, "GET", paths[1], "", identity);
        CHECK_EQ(second.body, bodies[1]);
        CHECK_EQ(model->snapshots.load(), before + 6);
        // A gzip that would not fit the budget is served but not cached; the
        // budget invariant holds either way.
        const auto compressed = request(*web, "GET", paths[1], "",
                                        {{"Accept-Encoding", "gzip"}}, false);
        CHECK_EQ(response_header(compressed.headers, "Content-Encoding"), std::string("gzip"));
        CHECK(web->state_cache_bytes_used() <= options.state_cache_byte_budget);
    }

    // Pass 3: a budget that fits all four keeps them all.
    {
        WebRuntimeOptions options;
        options.state_cache_byte_budget = total;
        auto web = make_module(0, "", true, model, options);
        for (std::size_t i = 0; i < 4; ++i) {
            CHECK_EQ(request(*web, "GET", paths[i], "", identity).body, bodies[i]);
        }
        CHECK_EQ(web->state_cache_bytes_used(), total);
        const int before = model->snapshots.load();
        for (std::size_t i = 0; i < 4; ++i) {
            CHECK_EQ(request(*web, "GET", paths[i], "", identity).body, bodies[i]);
        }
        CHECK_EQ(model->snapshots.load(), before);
        // Gzip is not cached when it would exceed the budget.
        const auto compressed = request(*web, "GET", paths[0], "",
                                        {{"Accept-Encoding", "gzip"}}, false);
        CHECK_EQ(response_header(compressed.headers, "Content-Encoding"), std::string("gzip"));
        CHECK_EQ(web->state_cache_bytes_used(), total);
    }

    // 304 with Accept-Encoding: gzip keeps the pre-batch-2 headers.
    {
        auto web = make_module(0, "", true, model);
        const auto warm = request(*web, "GET", paths[0], "",
                                  {{"Accept-Encoding", "gzip"}}, false);
        CHECK_EQ(warm.status, 200);
        const std::string etag = response_header(warm.headers, "ETag");
        CHECK_EQ(etag, first_etag);
        httplib::Headers headers{{"Accept-Encoding", "gzip"}, {"If-None-Match", etag}};
        const auto not_modified = request(*web, "GET", paths[0], "", headers, false);
        CHECK_EQ(not_modified.status, 304);
        CHECK(not_modified.body.empty());
        CHECK_EQ(response_header(not_modified.headers, "ETag"), etag);
        CHECK_EQ(response_header(not_modified.headers, "Vary"),
                 std::string("Accept-Encoding"));
        CHECK_EQ(response_header(not_modified.headers, "Server-Timing"),
                 std::string("state;dur=0.000"));
        CHECK(not_modified.headers.count("Content-Encoding") == 0);
        CHECK_EQ(response_header(not_modified.headers, "Content-Type"), std::string());
        // RFC 7232 weak comparison for If-None-Match: the response ETag is a
        // weak validator (W/"..."). Both the identical weak tag and the strong
        // ("...") form of the same opaque tag must match with 304; unrelated
        // weak/strong tags must not.
        CHECK(etag.rfind("W/\"", 0) == 0);
        const std::string strong_etag = etag.substr(2);
        httplib::Headers weak{{"Accept-Encoding", "gzip"},
                              {"If-None-Match", etag}};
        const auto not_modified_weak = request(*web, "GET", paths[0], "", weak, false);
        CHECK_EQ(not_modified_weak.status, 304);
        CHECK_EQ(response_header(not_modified_weak.headers, "ETag"), etag);
        httplib::Headers strong{{"Accept-Encoding", "gzip"},
                                {"If-None-Match", strong_etag}};
        const auto not_modified_strong = request(*web, "GET", paths[0], "", strong, false);
        CHECK_EQ(not_modified_strong.status, 304);
        CHECK_EQ(response_header(not_modified_strong.headers, "ETag"), etag);
        httplib::Headers mixed{{"Accept-Encoding", "gzip"},
                               {"If-None-Match", "\"unrelated\", " + strong_etag}};
        CHECK_EQ(request(*web, "GET", paths[0], "", mixed, false).status, 304);
        httplib::Headers unrelated{{"Accept-Encoding", "gzip"},
                                   {"If-None-Match", "W/\"unrelated\""}};
        CHECK_EQ(request(*web, "GET", paths[0], "", unrelated, false).status, 200);
    }
}

// A synthetic state with `count` groups and `count` torrents spread over
// them: big enough for the full bodies (all view, group view) and the
// unchanged poll to have different footprints.
WebJson bulk_state(int count, std::int64_t rid) {
    WebJson state;
    state["rid"] = rid;
    state["status"] = {
        {"connected", true}, {"search_rev", rid}, {"groups", count}};
    state["groups"] = WebJson::array();
    state["torrents"] = WebJson::array();
    for (int i = 0; i < count; ++i) {
        const std::string n = std::to_string(i);
        state["groups"].push_back(WebJson::object(
            {{"key", "group-" + n}, {"name", "Group " + n}, {"count", 1},
             {"members", WebJson::array({"t-" + n})}}));
        state["torrents"].push_back(WebJson::object(
            {{"hash", "t-" + n}, {"name", "Torrent " + n}, {"size", i},
             {"category", "group-" + n},
             {"tracker", "https://u:p@t.example/announce"}}));
    }
    state["singles"] = WebJson::array();
    state["shows"] = {{"list", WebJson::array()}, {"unrecognized", WebJson::array()}};
    state["server"] = {{"connection_status", "connected"}};
    state["totals"] = {{"dl_speed", 123}};
    return state;
}

// Review F9 / F10: the same-key replacement in insert_state_cache, and
// budgets that cannot hold a single entry.
void test_state_cache_replace_branch_and_tight_budget() {
    const httplib::Headers identity{{"Accept-Encoding", "identity"}};
    const std::string all = "/api/state?rid=0";
    const std::string group = "/api/state?rid=0&view=group";
    const std::string unchanged = "/api/state?rid=1";
    const WebJson state = bulk_state(40, 1);

    // Reference bodies and the footprint of each entry alone (cold module,
    // sequential requests: the differences are the single entries).
    std::string all_body;
    std::size_t all_entry = 0;
    std::size_t group_entry = 0;
    std::size_t small_entry = 0;
    {
        auto reference_model = std::make_shared<CountingStateModel>();
        reference_model->set_state(state);
        reference_model->set_state_revision(1);
        auto reference = make_module(0, "", true, reference_model);
        all_body = request(*reference, "GET", all, "", identity).body;
        all_entry = reference->state_cache_bytes_used();
        CHECK_EQ(request(*reference, "GET", group, "", identity).status, 200);
        group_entry = reference->state_cache_bytes_used() - all_entry;
        CHECK_EQ(request(*reference, "GET", unchanged, "", identity).status, 200);
        small_entry = reference->state_cache_bytes_used() - all_entry - group_entry;
        CHECK(all_entry > small_entry);
        CHECK(group_entry > small_entry);
        CHECK(small_entry > 0);
    }

    // F9: the port's revision (5) differs from the snapshot's rid (1).  Every
    // request looks the key up under 5, misses, and inserts under 1, where it
    // replaces the previous entry of that same key: one node, one footprint,
    // and a model read per request.
    {
        auto mismatch = std::make_shared<CountingStateModel>();
        mismatch->set_state(state);
        mismatch->set_state_revision(5);
        auto web = make_module(0, "", true, mismatch);
        for (int i = 1; i <= 3; ++i) {
            const auto reply = request(*web, "GET", all, "", identity);
            CHECK_EQ(reply.status, 200);
            CHECK_EQ(reply.body, all_body);
            CHECK_EQ(mismatch->snapshots.load(), i);
            CHECK_EQ(web->state_cache_entries(), 1U);
            CHECK_EQ(web->state_cache_bytes_used(), all_entry);
        }
        // Under a budget below the entry that replacement path still leaves
        // nothing behind.
        WebRuntimeOptions tight;
        tight.state_cache_byte_budget = all_entry - 1;
        auto evicting_model = std::make_shared<CountingStateModel>();
        evicting_model->set_state(state);
        evicting_model->set_state_revision(5);
        auto evicting = make_module(0, "", true, evicting_model, tight);
        for (int i = 1; i <= 2; ++i) {
            CHECK_EQ(request(*evicting, "GET", all, "", identity).body, all_body);
            CHECK_EQ(evicting_model->snapshots.load(), i);
            CHECK_EQ(evicting->state_cache_entries(), 0U);
            CHECK_EQ(evicting->state_cache_bytes_used(), 0U);
        }
    }

    // F10: a budget that cannot hold one entry.  The oversized entry is
    // rejected before it enters the cache (it never ejects every other entry
    // and stays as the sole survivor), so every request recomputes and
    // nothing is accounted.
    for (const std::size_t budget : {std::size_t{0}, std::size_t{1}, all_entry - 1}) {
        WebRuntimeOptions options;
        options.state_cache_byte_budget = budget;
        auto model = std::make_shared<CountingStateModel>();
        model->set_state(state);
        model->set_state_revision(1);
        auto web = make_module(0, "", true, model, options);
        for (int i = 1; i <= 2; ++i) {
            const auto reply = request(*web, "GET", all, "", identity);
            CHECK_EQ(reply.status, 200);
            CHECK_EQ(reply.body, all_body);
            CHECK_EQ(model->snapshots.load(), i);
            CHECK_EQ(web->state_cache_entries(), 0U);
            CHECK_EQ(web->state_cache_bytes_used(), 0U);
        }
    }

    // A budget equal to the entry holds it.  The group view does not fit and
    // evicts it (LRU); the all view evicts the group view in turn.
    {
        WebRuntimeOptions options;
        options.state_cache_byte_budget = all_entry;
        auto model = std::make_shared<CountingStateModel>();
        model->set_state(state);
        model->set_state_revision(1);
        auto web = make_module(0, "", true, model, options);
        CHECK_EQ(request(*web, "GET", all, "", identity).body, all_body);
        CHECK_EQ(request(*web, "GET", all, "", identity).body, all_body);
        CHECK_EQ(model->snapshots.load(), 1);
        CHECK_EQ(web->state_cache_entries(), 1U);
        CHECK_EQ(web->state_cache_bytes_used(), all_entry);
        CHECK_EQ(request(*web, "GET", group, "", identity).status, 200);
        CHECK_EQ(model->snapshots.load(), 2);
        CHECK_EQ(web->state_cache_entries(), 1U);
        CHECK_EQ(web->state_cache_bytes_used(), group_entry);
        CHECK_EQ(request(*web, "GET", all, "", identity).body, all_body);
        CHECK_EQ(model->snapshots.load(), 3);
        CHECK_EQ(web->state_cache_entries(), 1U);
        CHECK_EQ(web->state_cache_bytes_used(), all_entry);
    }

    // A body that fits is still cached after bodies that did not: under a
    // budget of the unchanged poll's footprint the full bodies never stay,
    // the poll does and is then served from the cache.
    {
        WebRuntimeOptions options;
        options.state_cache_byte_budget = small_entry;
        auto model = std::make_shared<CountingStateModel>();
        model->set_state(state);
        model->set_state_revision(1);
        auto web = make_module(0, "", true, model, options);
        for (int i = 1; i <= 2; ++i) {
            CHECK_EQ(request(*web, "GET", all, "", identity).body, all_body);
            CHECK_EQ(model->snapshots.load(), i);
        }
        CHECK_EQ(web->state_cache_entries(), 0U);
        CHECK_EQ(web->state_cache_bytes_used(), 0U);
        const auto poll = request(*web, "GET", unchanged, "", identity);
        CHECK_EQ(poll.status, 200);
        CHECK_EQ(poll.json.value("updated", true), false);
        CHECK_EQ(model->snapshots.load(), 3);
        CHECK_EQ(web->state_cache_entries(), 1U);
        CHECK_EQ(web->state_cache_bytes_used(), small_entry);
        // (`small` is a macro in the Windows RPC headers: poll, not small.)
        const auto poll_again = request(*web, "GET", unchanged, "", identity);
        CHECK_EQ(poll_again.status, 200);
        CHECK_EQ(poll_again.body, poll.body);
        CHECK_EQ(response_header(poll_again.headers, "Server-Timing"),
                 std::string("state;dur=0.000"));
        CHECK_EQ(model->snapshots.load(), 3);
    }
}

// Review F15: a cold cache hit by many requests at once.  state_mutex_ is
// held across the whole miss, so one generation serves every request; gzip
// is built outside that lock and mounted once.
void test_state_cache_concurrent_first_access() {
    constexpr int kThreads = 16;
    const std::string path = "/api/state?rid=0";
    const httplib::Headers identity{{"Accept-Encoding", "identity"}};
    const httplib::Headers gzip_headers{{"Accept-Encoding", "gzip"}};

    const auto cold_module = [&](const WebJson& state) {
        auto model = std::make_shared<CountingStateModel>();
        model->set_state(state);
        model->set_state_revision(1);
        return std::make_pair(model, make_module(0, "", true, model));
    };

    // kThreads requests released together must all get `expected`, with
    // exactly one model read, one LRU node and `expected_bytes` accounted.
    const auto race = [&](const WebJson& state, const httplib::Headers& headers,
                         bool decompress, const std::string& expected,
                         std::size_t expected_bytes) {
        auto pair = cold_module(state);
        std::atomic<int> parked{0};
        std::atomic<bool> go{false};
        std::atomic<int> failures{0};
        std::vector<std::thread> threads;
        for (int i = 0; i < kThreads; ++i) {
            threads.emplace_back([&] {
                parked.fetch_add(1, std::memory_order_seq_cst);
                // Gate: no request leaves before the main thread lets go.
                while (!go.load(std::memory_order_seq_cst)) {
                    std::this_thread::yield();
                }
                const auto reply =
                    request(*pair.second, "GET", path, "", headers, decompress);
                if (reply.status != 200 || reply.body != expected) {
                    failures.fetch_add(1);
                }
            });
        }
        // Unbounded on purpose: every thread parks on the gate before the
        // release, so a loaded machine only delays the release, it can never
        // let a thread through early or leave one unscheduled.
        while (parked.load(std::memory_order_seq_cst) < kThreads) {
            std::this_thread::yield();
        }
        go.store(true, std::memory_order_seq_cst);
        for (auto& thread : threads) thread.join();
        CHECK_EQ(failures.load(), 0);
        CHECK_EQ(pair.first->snapshots.load(), 1);
        CHECK_EQ(pair.second->state_cache_entries(), 1U);
        CHECK_EQ(pair.second->state_cache_bytes_used(), expected_bytes);
    };

    // Plain: reference body and footprint from a sequential cold run.
    {
        const WebJson state = bulk_state(1500, 1);
        auto reference = cold_module(state);
        const auto plain = request(*reference.second, "GET", path, "", identity);
        CHECK_EQ(plain.status, 200);
        const std::size_t plain_entry =
            reference.second->state_cache_bytes_used();
        CHECK(plain_entry > 0);
        CHECK_EQ(reference.second->state_cache_entries(), 1U);
        CHECK_EQ(reference.first->snapshots.load(), 1);
        race(state, identity, true, plain.body, plain_entry);
    }

    // Gzip: every racer accepts gzip, so all of them build a copy outside
    // the lock and exactly one is mounted next to the raw body.
    {
        const WebJson state = bulk_state(400, 1);
        auto reference = cold_module(state);
        const auto plain = request(*reference.second, "GET", path, "", identity);
        CHECK_EQ(plain.status, 200);
        CHECK(plain.body.size() >= 1024);
        const std::size_t plain_entry =
            reference.second->state_cache_bytes_used();
        const auto compressed =
            request(*reference.second, "GET", path, "", gzip_headers, false);
        CHECK_EQ(compressed.status, 200);
        CHECK_EQ(response_header(compressed.headers, "Content-Encoding"),
                 std::string("gzip"));
        const std::size_t gzip_entry =
            reference.second->state_cache_bytes_used();
        CHECK(gzip_entry > plain_entry);
        CHECK_EQ(reference.first->snapshots.load(), 1);
        race(state, gzip_headers, false, compressed.body, gzip_entry);
    }
}

// Read model whose revision never moves (review F17): invalidate_state() is
// a no-op, so after an invalidation the same request maps to the same cache
// key again and a fresh body lands under that key.
class FixedRevisionStateModel final : public StaticWebReadModel {
public:
    using StaticWebReadModel::StaticWebReadModel;
    void invalidate_state() override {}
};

// Review F17 (the mount check of F2): the gzip built outside the lock is
// mounted only next to the very body this response sends.  The builder hook
// acts in that window: it swaps the model's body, invalidates the cache and
// serves the same path once more, so the same key now holds another body.
// The stale gzip must not be mounted next to it.
void test_state_gzip_mount_requires_same_body() {
    const std::string path = "/api/state?rid=0";
    const httplib::Headers identity{{"Accept-Encoding", "identity"}};
    const httplib::Headers gzip_headers{{"Accept-Encoding", "gzip"}};
    const WebJson first = bulk_state(40, 1);
    const WebJson second = bulk_state(60, 1);

    struct Reference {
        std::string body;
        std::string etag;
        std::size_t entry = 0;
    };
    // Each body on its own cold module: the text, its ETag, its footprint.
    const auto reference_of = [&](const WebJson& state) {
        auto reference_model = std::make_shared<FixedRevisionStateModel>(state);
        reference_model->set_state_revision(1);
        auto reference_web = make_module(0, "", true, reference_model);
        const auto reply = request(*reference_web, "GET", path, "", identity);
        CHECK_EQ(reply.status, 200);
        CHECK(reply.body.size() >= 1024);
        Reference reference;
        reference.body = reply.body;
        reference.etag = response_header(reply.headers, "ETag");
        reference.entry = reference_web->state_cache_bytes_used();
        CHECK(reference.entry > 0);
        return reference;
    };
    const Reference first_reference = reference_of(first);
    const Reference second_reference = reference_of(second);
    CHECK(first_reference.body != second_reference.body);

    auto model = std::make_shared<FixedRevisionStateModel>(first);
    model->set_state_revision(1);
    std::atomic<bool> swap_pending{true};
    std::atomic<int> builds{0};
    std::atomic<int> swapped_status{0};
    std::string swapped_body;
    auto* model_raw = model.get();
    WebuiModule* mounted = nullptr;  // the module under test, set once up
    WebRuntimeOptions options;
    options.gzip_builder = [&](const std::string& raw) {
        builds.fetch_add(1);
        if (swap_pending.exchange(false)) {
            // On the request's server thread, outside state_mutex_: the entry
            // this gzip belongs to goes away and the same key is refilled by
            // another server thread before the build returns.
            model_raw->set_state(second);
            mounted->invalidate_read_model();
            const auto refill = request(*mounted, "GET", path, "", identity);
            swapped_status.store(refill.status);
            swapped_body = refill.body;
        }
        return auto_qb::webui::gzip_store(raw);
    };
    auto web = make_module(0, "", true, model, options);
    mounted = web.get();

    const auto stale = request(*web, "GET", path, "", gzip_headers, false);
    CHECK_EQ(stale.status, 200);
    CHECK_EQ(response_header(stale.headers, "Content-Encoding"),
             std::string("gzip"));
    CHECK_EQ(builds.load(), 1);
    CHECK_EQ(swapped_status.load(), 200);
    CHECK_EQ(swapped_body, second_reference.body);
    // The response that built the gzip stays self-consistent: old gzip under
    // the old body's ETag.
    CHECK_EQ(response_header(stale.headers, "ETag"), first_reference.etag);
    CHECK_EQ(gzip_decompress(stale.body), first_reference.body);
    // The stale gzip was not mounted: the key holds the new body alone, and
    // the next gzip request gets that body under its own ETag.
    CHECK_EQ(web->state_cache_entries(), 1U);
    CHECK_EQ(web->state_cache_bytes_used(), second_reference.entry);
    const auto fresh = request(*web, "GET", path, "", gzip_headers, false);
    CHECK_EQ(fresh.status, 200);
    CHECK_EQ(response_header(fresh.headers, "ETag"), second_reference.etag);
    CHECK_EQ(gzip_decompress(fresh.body), second_reference.body);
    CHECK_EQ(web->state_cache_entries(), 1U);
    CHECK_EQ(builds.load(), 2);
}

void test_log_err_schema_preview_and_static_files() {
    namespace fs = std::filesystem;

    const auto_qb::test::ScopedTempDir temp_root("auto-qb-webui-parity");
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

    // Schema projection — declarative parity with Python schema_payload().
    // The embedded golden is config_schema_data.hpp (generated by
    // tools/gen_config_schema.py from the Python schema_payload()).
    auto schema_model = std::make_shared<StaticWebReadModel>();
    schema_model->set_config_tree(WebJson::object());

    WebRuntimeOptions schema_options;
    schema_options.claimed_config_sections =
        auto_qb::contracts::aggregate_config_claims({
            {"hr", {"hr_check", "trackers"}},
            {"tracker", {"trackers"}},
            {"webui", {"web"}},
        });
    auto schema_web =
        make_module(0, "secret-token", true, schema_model, schema_options);
    const auto schema = request(*schema_web, "GET", "/api/config/schema");
    CHECK_EQ(schema.status, 200);
    CHECK(schema.body.find("plain-secret-token") == std::string::npos);

    const WebJson& payload = schema.json;
    CHECK(payload.is_object());

    // Top-level keys: schema_payload() groups/tracker_fields/rule_fields/
    // plugins/constants plus the levels merge the Python route adds.
    const std::vector<std::string> top_keys = {"groups", "tracker_fields",
                                              "rule_fields", "plugins", "constants",
                                              "levels"};
    CHECK_EQ(payload.size(), top_keys.size());
    for (const auto& k : top_keys) CHECK(payload.contains(k));

    // Groups: fixed declaration order, six cards.
    CHECK_EQ(payload["groups"].size(), 6U);
    const std::vector<std::string> group_keys = {"basic", "trackers", "maintenance",
                                                "traffic_limit", "rules",
                                                "hr_check"};
    for (std::size_t i = 0; i < group_keys.size(); ++i) {
        const auto& group = payload["groups"][i];
        CHECK_EQ(group.at("key").get<std::string>(), group_keys[i]);
        CHECK(group.contains("label"));
        CHECK(group.contains("help"));
        CHECK(group.contains("icon"));
        CHECK(group.at("fields").is_array());
    }

    // tracker_fields / rule_fields / plugin counts (13 conditions, 12 actions).
    CHECK_EQ(payload["tracker_fields"].size(), 9U);
    CHECK_EQ(payload["rule_fields"].size(), 8U);
    CHECK_EQ(payload["plugins"].at("condition").size(), 13U);
    CHECK_EQ(payload["plugins"].at("action").size(), 12U);

    // Constants key set matches the Python schema_payload() constants table.
    const std::set<std::string> constants_keys = {
        "log_levels",        "notify_levels",
        "notify_channels",   "execute_once",
        "on_error_policies", "on_error_defaults",
        "triggers",          "checking_basic",
        "checking_modes",    "hr_modes",
        "state_attrs",       "deleted_allowed_actions",
        "visual_marker_sources", "visual_marker_effects",
        "visual_marker_color_slots", "visual_marker_icons",
        "visual_marker_slot_icons", "visual_marker_presets",
        "hr_check_site_presets"};
    CHECK_EQ(payload["constants"].size(), constants_keys.size());
    for (const auto& k : constants_keys) CHECK(payload["constants"].contains(k));

    // Spot values matching the Python declaration.
    CHECK(payload["constants"]["notify_levels"].is_array());
    CHECK_EQ(payload["constants"]["notify_levels"][0].get<std::string>(), "INFO");
    CHECK_EQ(payload["constants"]["on_error_defaults"]["policy"].get<std::string>(),
             "stop");
    CHECK_EQ(payload["constants"]["on_error_defaults"]["retries"].get<int>(), 3);
    CHECK_EQ(payload["constants"]["on_error_defaults"]["backoff"].get<int>(), 60);
    CHECK_EQ(payload["constants"]["hr_check_site_presets"].size(), 2U);

    // traffic_limit card carries the traffic_source field; the rules card is a
    // single ui_only field (rule rows are authored from the rule editor).
    const WebJson* traffic_group = nullptr;
    const WebJson* rules_group = nullptr;
    for (const auto& group : payload["groups"]) {
        const auto key = group.at("key").get<std::string>();
        if (key == "traffic_limit") traffic_group = &group;
        if (key == "rules") rules_group = &group;
    }
    CHECK(traffic_group != nullptr);
    CHECK(rules_group != nullptr);
    bool has_traffic_source = false;
    for (const auto& field : traffic_group->at("fields")) {
        if (field.at("key").get<std::string>() == "traffic_source") {
            has_traffic_source = true;
        }
    }
    CHECK(has_traffic_source);
    CHECK_EQ(rules_group->at("fields")[0].at("key").get<std::string>(), "rules");
    CHECK(rules_group->at("fields")[0].at("ui_only").get<bool>());

    // Claimed sections survive the schema merge; the value keeps its
    // string-array shape and multi-module claims on one section are appended
    // in claim order (same contract as Python routes/config.py).
    const auto& claimed = payload["levels"].at("claimed_sections");
    CHECK(claimed.is_object());
    CHECK_EQ(claimed.size(), 3U);
    CHECK(claimed.contains("web"));
    CHECK(claimed.at("web").is_array());
    CHECK_EQ(claimed.at("web")[0].get<std::string>(), "webui");
    CHECK(claimed.contains("hr_check"));
    CHECK_EQ(claimed.at("hr_check")[0].get<std::string>(), "hr");
    CHECK(claimed.contains("trackers"));
    CHECK(claimed.at("trackers").is_array());
    CHECK_EQ(claimed.at("trackers").size(), 2U);
    CHECK_EQ(claimed.at("trackers")[0].get<std::string>(), "hr");
    CHECK_EQ(claimed.at("trackers")[1].get<std::string>(), "tracker");

    // Deep equality against the embedded golden. The only runtime-side merge
    // is levels.claimed_sections; every other top-level value mirrors the golden.
    // The parse-fallback branch (invalid/non-object embedded JSON -> empty object
    // + WARN event) cannot be driven from a unit test: the header is committed
    // valid and the static cache cannot be re-pointed; it would only fire if a
    // generator rewrite produced a corrupt header, which the Python parity
    // guard (test_cpp_config_schema_parity.py) catches before this builds.
    WebJson golden = WebJson::parse(auto_qb::webui::kConfigSchemaPayloadJson);
    CHECK_EQ(golden.size(), payload.size() - 1);
    for (auto it = golden.begin(); it != golden.end(); ++it) {
        CHECK(payload.contains(it.key()));
        CHECK(payload.at(it.key()) == it.value());
    }

    // Non-object claimed values (array / scalar) collapse to an empty object
    // at the defensive merge, mirroring the Python route fallback.
    auto schema_module_with = [&](WebJson claimed_value) {
        WebRuntimeOptions opts;
        opts.claimed_config_sections = std::move(claimed_value);
        return make_module(0, "secret-token", true, schema_model, opts);
    };
    for (const auto& fallback : {WebJson::array(), WebJson("webui")}) {
        auto fallback_module = schema_module_with(fallback);
        const auto fallback_res =
            request(*fallback_module, "GET", "/api/config/schema");
        CHECK_EQ(fallback_res.status, 200);
        CHECK(fallback_res.json["levels"].at("claimed_sections").is_object());
        CHECK_EQ(fallback_res.json["levels"].at("claimed_sections").size(), 0U);
    }
    // Unset options (module constructed without claim wiring) keep the
    // defensive empty-object shape instead of null/500.
    {
        auto default_module = make_module(0, "secret-token", true, schema_model,
                                          WebRuntimeOptions{});
        const auto default_res =
            request(*default_module, "GET", "/api/config/schema");
        CHECK_EQ(default_res.status, 200);
        CHECK(default_res.json["levels"].at("claimed_sections").is_object());
        CHECK_EQ(default_res.json["levels"].at("claimed_sections").size(), 0U);
    }

    // Per-request copy: mutating one served payload must not pollute the next.
    const_cast<WebJson&>(schema.json)["groups"] = WebJson::array();
    const auto schema_again = request(*schema_web, "GET", "/api/config/schema");
    CHECK_EQ(schema_again.json["groups"].size(), 6U);

    // Field-level spot checks against the golden declaration. NOTE: the old
    // C++ derived shape carried a `sensitive: true` flag; that derivation is
    // retired — the Python Field model has no `sensitive` key, and secret
    // inputs keep masking through kind="password" plus the redaction layer.
    std::function<const WebJson*(const WebJson&, const std::string&)> find_field;
    find_field = [&](const WebJson& node,
                     const std::string& wanted) -> const WebJson* {
        if (node.is_object()) {
            if (node.value("key", std::string()) == wanted) return &node;
            if (node.contains("fields")) {
                for (const auto& child : node.at("fields")) {
                    if (const auto* hit = find_field(child, wanted)) return hit;
                }
            }
        }
        return nullptr;
    };
    const WebJson* basic_group = nullptr;
    for (const auto& group : schema_again.json["groups"]) {
        if (group.at("key").get<std::string>() == "basic") basic_group = &group;
    }
    CHECK(basic_group != nullptr);
    const WebJson* data_dir = find_field(*basic_group, "data_dir");
    CHECK(data_dir != nullptr);
    CHECK(data_dir->at("readonly").get<bool>());
    const WebJson* state_file = find_field(*basic_group, "state_file");
    CHECK(state_file != nullptr);
    CHECK(state_file->at("readonly").get<bool>());
    const WebJson* token = find_field(*basic_group, "token");
    CHECK(token != nullptr);
    CHECK_EQ(token->at("kind").get<std::string>(), "password");
    const WebJson* log_level = find_field(*basic_group, "level");
    CHECK(log_level != nullptr);
    CHECK_EQ(log_level->at("kind").get<std::string>(), "enum");
    CHECK_EQ(log_level->at("options").size(), 5U);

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
                    "comment": "https://u?p@comment.example/x?passkey=COMMENT-SECRET&keep=1",
                    "url": "MAGNET:?xt=urn:btih:comment&custom=GENERIC-MAGNET-SECRET",
                    "semi_nested": "https://s.example/x?keep=1;PaSsWoRd=SEMI-SECRET;ref=https://u:p@nested.example/y?token=NESTED-TOKEN",
                    "key_table": "https://k.example/x?auth=SEARCH-AUTH&sig=SEARCH-SIG&redirect=https%3A%2F%2Fhost.example%2Fannounce%3Fpasskey%3DSEARCH-ENCODED",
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
    // B3: search 结果行只回 _member_view 成员段；comment/url/semi_nested/
    // key_table/magnet_uri 等 seed 扩展段不得出现在结果行。
    CHECK(!alpha.json["results"][0].contains("comment"));
    CHECK(!alpha.json["results"][0].contains("url"));
    CHECK(!alpha.json["results"][0].contains("semi_nested"));
    CHECK(!alpha.json["results"][0].contains("key_table"));
    CHECK(!alpha.json["results"][0].contains("magnet_uri"));
    for (const char* plain : {"u?p@comment.example", "COMMENT-SECRET",
                              "GENERIC-MAGNET-SECRET", "SEMI-SECRET",
                              "u:p@nested.example", "NESTED-TOKEN",
                              "SEARCH-AUTH", "SEARCH-SIG", "SEARCH-ENCODED"}) {
        CHECK(alpha.body.find(plain) == std::string::npos);
    }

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

    // 默认 /api/stats 对齐 Python 契约: 仅回 {server}, 不含聚合块(防回归)。
    const auto stats_default = request(*web, "GET", "/api/stats");
    CHECK_EQ(stats_default.status, 200);
    CHECK_EQ(stats_default.json.size(), 1U);
    CHECK(stats_default.json.contains("server"));
    CHECK(!stats_default.json.contains("torrents"));
    CHECK(!stats_default.json.contains("paused"));
    CHECK(!stats_default.json.contains("paused_torrents"));
    CHECK(!stats_default.json.contains("tag_counts"));
    CHECK(!stats_default.json.contains("category_counts"));
    CHECK(!stats_default.json.contains("traffic"));

    // 聚合块是 C++ 内部观测扩展, 需显式 ?detail=1 才输出。
    const auto stats = request(*web, "GET", "/api/stats?detail=1");
    CHECK_EQ(stats.status, 200);
    CHECK_EQ(stats.json["torrents"].get<long long>(), 4LL);
    // paused 与 Python 契约同口径: 全局暂停开关布尔 (与 /api/status 同源投影),
    // 暂停种子计数走 paused_torrents, 不得再占用契约键名。
    CHECK(stats.json["paused"].is_boolean());
    CHECK_EQ(stats.json["paused"].get<bool>(), false);
    CHECK_EQ(stats.json["paused_torrents"].get<long long>(), 1LL);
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

    bool cancel(const std::string&,
                const std::string& = {},
                const std::string& = {},
                int = 504) override {
        return false;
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

    // cpp 工具 provider 同样命中兜底闸(与 web_routes 层 is_tool_provider 同族);
    // traffic_monitor 等非工具 provider 仍判 disabled。
    {
        WebRuntimeOptions cpp_options;
        cpp_options.traffic_source_enabled = true;
        cpp_options.traffic_source_provider = "global_traffic_monitor_cpp";
        auto cpp_web = make_module(0, "secret-token", true, model, cpp_options, commands);
        auto cpp_status = request(*cpp_web, "GET", "/api/traffic/monitor/status", "", auth);
        CHECK_EQ(cpp_status.status, 200);
        CHECK_EQ(cpp_status.json["enabled"].get<bool>(), true);
        CHECK_EQ(cpp_status.json["state"].get<std::string>(), std::string("not_running"));
    }
    {
        WebRuntimeOptions tm_options;
        tm_options.traffic_source_enabled = true;
        tm_options.traffic_source_provider = "traffic_monitor";
        auto tm_web = make_module(0, "secret-token", true, model, tm_options, commands);
        auto tm_status = request(*tm_web, "GET", "/api/traffic/monitor/status", "", auth);
        CHECK_EQ(tm_status.status, 200);
        CHECK_EQ(tm_status.json["enabled"].get<bool>(), false);
    }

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
    const auto missing_action = request(
        *web, "POST", "/api/traffic/monitor/autostart", "{}", auth);
    CHECK_EQ(missing_action.status, 400);
    CHECK_EQ(missing_action.json.value("code", std::string()),
             std::string("invalid_traffic_action"));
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

void test_parse_int64_sign_and_bounds() {
    using auto_qb::webui::parse_int64;
    const std::vector<std::pair<std::string, std::int64_t>> valid = {
        {"0", 0},
        {"-0", 0},
        {"+0", 0},
        {"1", 1},
        {"-1", -1},
        {"+1", 1},
        {"12345", 12345},
        {"-12345", -12345},
        {"+12345", 12345},
        {"9223372036854775807", std::numeric_limits<std::int64_t>::max()},
        {"-9223372036854775808", std::numeric_limits<std::int64_t>::min()},
        {"-" + std::string(30, '0') + "1", -1},  // 32 chars == kMaxRidLength
    };
    for (const auto& [text, expected] : valid) {
        std::int64_t value = 0;
        CHECK(parse_int64(text, value));
        CHECK_EQ(value, expected);
    }
    const std::vector<std::string> invalid = {
        "",
        "+",
        "-",
        "abc",
        "1a",
        " 1",
        "1 ",
        "--1",
        "+-1",
        "-+1",
        "1-2",
        "1.5",
        "9223372036854775808",
        "-9223372036854775809",
        "99999999999999999999999999999999",
        "-" + std::string(31, '0') + "1",  // 33 chars > kMaxRidLength
    };
    for (const auto& text : invalid) {
        std::int64_t value = 777;
        CHECK(!parse_int64(text, value));
        CHECK_EQ(value, 777);
    }
}

std::string concrete_route_path(const std::string& pattern) {
    std::string path = pattern;
    const std::vector<std::pair<const char*, const char*>> placeholders = {
        {"{cmd_id}", "missing-command"},
        {"{hash}", "deadbeef"},
        {"{key}", "Movies"},
        {"{site}", "ExampleSite"},
        {"{rest:path}", "index.html"},
    };
    for (const auto& [from, to] : placeholders) {
        const std::string needle(from);
        const std::size_t pos = path.find(needle);
        if (pos != std::string::npos) {
            path.replace(pos, needle.size(), to);
        }
    }
    return path;
}

std::string body_for_route(const std::string& method,
                           const std::string& path) {
    if (method == "PUT" && path == "/api/traffic/monitor/config") {
        return R"({"config":{}})";
    }
    if (method != "POST") return "{}";
    if (path == "/api/traffic/monitor/config") return R"({"config":{}})";
    if (path == "/api/traffic/monitor/autostart") {
        return R"({"action":"install"})";
    }
    if (path == "/api/traffic/monitor/notify") {
        return R"({"event_id":1,"day":"2026-01-01","up_bytes":1,)"
               R"("down_bytes":1,"total_bytes":2,"ts":1.0})";
    }
    if (path == "/api/transfer/run") {
        return R"({"target_id":"dst","hashes":["h"]})";
    }
    if (path == "/api/transfer/test") return R"({"target_id":"dst"})";
    return "{}";
}

std::set<std::pair<std::string, std::string>>
load_python_golden_routes() {
    std::filesystem::path dir = std::filesystem::current_path();
    std::filesystem::path manifest;
    for (int i = 0; i < 8; ++i) {
        const auto candidate =
            dir / "tests" / "unit" / "test_web_route_manifest.py";
        if (std::filesystem::is_regular_file(candidate)) {
            manifest = candidate;
            break;
        }
        if (!dir.has_parent_path() || dir == dir.parent_path()) break;
        dir = dir.parent_path();
    }
    std::ifstream in(manifest);
    if (!in) return {};
    const std::string text((std::istreambuf_iterator<char>(in)),
                           std::istreambuf_iterator<char>());
    const std::size_t start = text.find("_GOLDEN_ROUTES = {");
    if (start == std::string::npos) return {};
    const std::size_t end = text.find("\n}", start);
    if (end == std::string::npos) return {};
    std::string block = text.substr(start, end - start);
    for (std::size_t pos = block.find('#'); pos != std::string::npos;
         pos = block.find('#', pos)) {
        const std::size_t eol = block.find('\n', pos);
        block.erase(pos, eol == std::string::npos
                             ? std::string::npos
                             : eol - pos);
    }
    static const std::regex pair_re(
        R"RX("(GET|POST|PUT|DELETE|PATCH)"\s*,\s*"([^"]+)")RX");
    std::set<std::pair<std::string, std::string>> result;
    for (auto it = std::sregex_iterator(block.begin(), block.end(), pair_re);
         it != std::sregex_iterator(); ++it) {
        result.emplace((*it)[1].str(), (*it)[2].str());
    }
    return result;
}

void test_python_route_manifest_coverage() {
    // Mirrors tests/unit/test_web_route_manifest.py::_GOLDEN_ROUTES (98 pairs).
    const std::vector<std::pair<const char*, const char*>> golden = {
        {"GET", "/"},
        {"GET", "/api/backup/export"},
        {"GET", "/api/categories"},
        {"GET", "/api/cmd/{cmd_id}"},
        {"GET", "/api/config"},
        {"GET", "/api/config/public"},
        {"GET", "/api/config/schema"},
        {"GET", "/api/errlog"},
        {"GET", "/api/events"},
        {"GET", "/api/fs/dirs"},
        {"GET", "/api/groups"},
        {"GET", "/api/hr/history"},
        {"GET", "/api/hr/sites/{site}/entries"},
        {"GET", "/api/hr/status"},
        {"GET", "/api/keys"},
        {"GET", "/api/log"},
        {"GET", "/api/paths"},
        {"GET", "/api/relocate/chain"},
        {"GET", "/api/search"},
        {"GET", "/api/sites/missing"},
        {"GET", "/api/speed/mode"},
        {"GET", "/api/state"},
        {"GET", "/api/stats"},
        {"GET", "/api/status"},
        {"GET", "/api/tags"},
        {"GET", "/api/torrents/{hash}"},
        {"GET", "/api/torrents/{hash}/export"},
        {"GET", "/api/torrents/{hash}/files"},
        {"GET", "/api/torrents/{hash}/peers"},
        {"GET", "/api/torrents/{hash}/trackers"},
        {"GET", "/api/traffic/history"},
        {"GET", "/api/traffic/monitor/status"},
        {"GET", "/api/traffic/qb/global"},
        {"GET", "/api/traffic/qb/group/{key}"},
        {"GET", "/api/traffic/qb/stream"},
        {"GET", "/api/traffic/qb/torrent/{hash}"},
        {"GET", "/api/webui/flags"},
        {"GET", "/newui"},
        {"GET", "/newui/{rest:path}"},
        {"POST", "/api/backup/import"},
        {"POST", "/api/categories"},
        {"POST", "/api/categories/edit"},
        {"POST", "/api/categories/remove"},
        {"POST", "/api/config/preview"},
        {"POST", "/api/events/ticket"},
        {"POST", "/api/expr/eval"},
        {"POST", "/api/fs/mkdir"},
        {"POST", "/api/groups/{key}/delete"},
        {"POST", "/api/groups/{key}/pause"},
        {"POST", "/api/groups/{key}/reannounce"},
        {"POST", "/api/groups/{key}/resume"},
        {"POST", "/api/hr/confirm-empty"},
        {"POST", "/api/hr/refresh"},
        {"POST", "/api/open-path"},
        {"POST", "/api/relocate/bt_backup_probe"},
        {"POST", "/api/relocate/cancel"},
        {"POST", "/api/relocate/finalize-now"},
        {"POST", "/api/relocate/history/clear"},
        {"POST", "/api/relocate/precheck-add"},
        {"POST", "/api/speed/alt"},
        {"POST", "/api/speed/alt/toggle"},
        {"POST", "/api/speed/override"},
        {"POST", "/api/tags"},
        {"POST", "/api/tags/remove"},
        {"POST", "/api/torrents/add"},
        {"POST", "/api/torrents/bulk"},
        {"POST", "/api/torrents/relocate/precheck"},
        {"POST", "/api/torrents/skip-check/precheck"},
        {"POST", "/api/torrents/{hash}/auto-tmm"},
        {"POST", "/api/torrents/{hash}/delete"},
        {"POST", "/api/torrents/{hash}/files/priority"},
        {"POST", "/api/torrents/{hash}/force-start"},
        {"POST", "/api/torrents/{hash}/limits"},
        {"POST", "/api/torrents/{hash}/location"},
        {"POST", "/api/torrents/{hash}/pause"},
        {"POST", "/api/torrents/{hash}/queue"},
        {"POST", "/api/torrents/{hash}/reannounce"},
        {"POST", "/api/torrents/{hash}/recheck"},
        {"POST", "/api/torrents/{hash}/rename"},
        {"POST", "/api/torrents/{hash}/rename-fs"},
        {"POST", "/api/torrents/{hash}/resume"},
        {"POST", "/api/torrents/{hash}/share-limits"},
        {"POST", "/api/torrents/{hash}/skip-check"},
        {"POST", "/api/torrents/{hash}/super-seeding"},
        {"POST", "/api/torrents/{hash}/trackers/add"},
        {"POST", "/api/torrents/{hash}/trackers/remove"},
        {"POST", "/api/traffic/monitor/autostart"},
        {"POST", "/api/traffic/monitor/claim"},
        {"POST", "/api/traffic/monitor/collector"},
        {"POST", "/api/traffic/monitor/import"},
        {"POST", "/api/traffic/monitor/notify"},
        {"POST", "/api/traffic/monitor/relaunch"},
        {"POST", "/api/traffic/monitor/shutdown"},
        {"POST", "/api/transfer/run"},
        {"POST", "/api/transfer/test"},
        {"PUT", "/api/config"},
        {"PUT", "/api/keys"},
        {"PUT", "/api/traffic/monitor/config"},
    };
    CHECK_EQ(golden.size(), 98U);
    // Guard against silent drift against the Python route manifest (review F11).
    const std::set<std::pair<std::string, std::string>> cpp_golden(
        golden.begin(), golden.end());
    const auto python_golden = load_python_golden_routes();
    CHECK_EQ(python_golden.size(), cpp_golden.size());
    CHECK(python_golden == cpp_golden);

    // Expected `command` field for every non-native route in the 501 contract
    // (review F7).  Keyed by concrete method + path.
    const std::vector<std::tuple<const char*, const char*, const char*>>
        expected_commands = {
            {"GET", "/api/backup/export", "backup_export"},
            {"POST", "/api/backup/import", "backup_import"},
            {"POST", "/api/expr/eval", "expr_eval"},
            {"GET", "/api/fs/dirs", "fs_dirs"},
            {"POST", "/api/fs/mkdir", "fs_mkdir"},
            {"POST", "/api/open-path", "open_path"},
            {"GET", "/api/paths", "paths_get"},
            {"GET", "/api/keys", "keys_get"},
            {"PUT", "/api/keys", "keys_put"},
            {"GET", "/api/sites/missing", "sites_missing"},
            {"GET", "/api/relocate/chain", "relocate_chain"},
            {"POST", "/api/relocate/finalize-now", "relocate_finalize_now"},
            {"POST", "/api/relocate/bt_backup_probe", "relocate_bt_backup_probe"},
            {"POST", "/api/relocate/precheck-add", "relocate_precheck_add"},
            {"POST", "/api/relocate/cancel", "relocate_cancel"},
            {"POST", "/api/relocate/history/clear", "relocate_history_clear"},
            {"POST", "/api/hr/confirm-empty", "hr_confirm_empty"},
            {"POST", "/api/hr/refresh", "hr_refresh"},
            {"GET", "/api/hr/status", "hr_status"},
            {"GET", "/api/hr/sites/ExampleSite/entries", "hr_site_entries"},
            {"GET", "/api/hr/history", "hr_history"},
            {"POST", "/api/traffic/monitor/collector", "traffic_monitor_collector"},
            {"POST", "/api/traffic/monitor/import", "traffic_monitor_import"},
            {"POST", "/api/torrents/add", "torrents_add"},
            {"POST", "/api/torrents/bulk", "torrents_bulk"},
            {"POST", "/api/torrents/skip-check/precheck",
             "torrents_skip_check_precheck"},
            {"POST", "/api/torrents/relocate/precheck",
             "torrents_relocate_precheck"},
            {"GET", "/api/torrents/deadbeef", "torrent_detail"},
            {"GET", "/api/torrents/deadbeef/trackers", "torrent_trackers"},
            {"GET", "/api/torrents/deadbeef/files", "torrent_files"},
            {"GET", "/api/torrents/deadbeef/peers", "torrent_peers"},
            {"GET", "/api/torrents/deadbeef/export", "torrent_export"},
            {"POST", "/api/torrents/deadbeef/pause", "torrent_pause"},
            {"POST", "/api/torrents/deadbeef/resume", "torrent_resume"},
            {"POST", "/api/torrents/deadbeef/reannounce", "torrent_reannounce"},
            {"POST", "/api/torrents/deadbeef/delete", "torrent_delete"},
            {"POST", "/api/torrents/deadbeef/recheck", "torrent_recheck"},
            {"POST", "/api/torrents/deadbeef/skip-check", "torrent_skip_check"},
            {"POST", "/api/torrents/deadbeef/super-seeding",
             "torrent_super_seeding"},
            {"POST", "/api/torrents/deadbeef/force-start", "torrent_force_start"},
            {"POST", "/api/torrents/deadbeef/limits", "torrent_limits"},
            {"POST", "/api/torrents/deadbeef/share-limits",
             "torrent_share_limits"},
            {"POST", "/api/torrents/deadbeef/location", "torrent_location"},
            {"POST", "/api/torrents/deadbeef/rename", "torrent_rename"},
            {"POST", "/api/torrents/deadbeef/queue", "torrent_queue"},
            {"POST", "/api/torrents/deadbeef/auto-tmm", "torrent_auto_tmm"},
            {"POST", "/api/torrents/deadbeef/trackers/add",
             "torrent_trackers_add"},
            {"POST", "/api/torrents/deadbeef/trackers/remove",
             "torrent_trackers_remove"},
            {"POST", "/api/torrents/deadbeef/files/priority",
             "torrent_files_priority"},
            {"POST", "/api/torrents/deadbeef/rename-fs", "torrent_rename_fs"},
            {"POST", "/api/categories", "create_category"},
            {"POST", "/api/categories/edit", "edit_category"},
            {"POST", "/api/categories/remove", "remove_categories"},
            {"POST", "/api/tags", "create_tags"},
            {"POST", "/api/tags/remove", "delete_tags"},
            {"POST", "/api/speed/override", "speed_override"},
            {"POST", "/api/speed/alt", "speed_alt_set"},
            {"POST", "/api/speed/alt/toggle", "speed_alt_toggle"},
            {"POST", "/api/groups/Movies/pause", "pause_group"},
            {"POST", "/api/groups/Movies/resume", "resume_group"},
            {"POST", "/api/groups/Movies/reannounce", "reannounce_group"},
            {"POST", "/api/groups/Movies/delete", "delete_group"},
            {"PUT", "/api/traffic/monitor/config", "traffic_monitor_config"},
            {"POST", "/api/traffic/monitor/autostart",
             "traffic_monitor_autostart"},
            {"POST", "/api/traffic/monitor/relaunch",
             "traffic_monitor_relaunch"},
            {"POST", "/api/traffic/monitor/shutdown",
             "traffic_monitor_shutdown"},
            {"POST", "/api/traffic/monitor/claim", "traffic_monitor_claim"},
            {"POST", "/api/traffic/monitor/notify", "refresh_traffic"},
            {"POST", "/api/transfer/run", "transfer_run"},
            {"POST", "/api/transfer/test", "transfer_test"},
        };
    std::map<std::pair<std::string, std::string>, std::string>
        command_by_route;
    for (const auto& [method, path, command] : expected_commands) {
        command_by_route[{method, path}] = command;
    }
    CHECK_EQ(command_by_route.size(), 70U);

    const auto_qb::test::ScopedTempDir temp_root(
        "auto-qb-webui-route-manifest");
    const std::filesystem::path static_root = temp_root / "static";
    std::filesystem::create_directories(static_root);
    {
        std::ofstream out(static_root / "index.html",
                          std::ios::binary | std::ios::trunc);
        out << "<html>spa</html>";
    }

    // Routes natively implemented in C++ (not delegated to extension_handler).
    const auto is_native_route = [](const std::string& method,
                                    const std::string& path) {
        if (method == "GET") {
            return path == "/" || path == "/newui" ||
                   path.find("/newui/") == 0 || path == "/api/events" ||
                   path == "/api/categories" ||
                   path == "/api/cmd/missing-command" ||
                   path == "/api/config" || path == "/api/config/public" ||
                   path == "/api/config/schema" || path == "/api/errlog" ||
                   path == "/api/groups" || path == "/api/log" ||
                   path == "/api/search" || path == "/api/speed/mode" ||
                   path == "/api/state" || path == "/api/stats" ||
                   path == "/api/status" || path == "/api/tags" ||
                   path == "/api/traffic/history" ||
                   path == "/api/traffic/monitor/status" ||
                   path == "/api/traffic/qb/global" ||
                   path.find("/api/traffic/qb/group/") == 0 ||
                   path.find("/api/traffic/qb/torrent/") == 0 ||
                   path == "/api/webui/flags";
        }
        return (method == "POST" && path == "/api/events/ticket") ||
               (method == "PUT" && path == "/api/config");
    };

    WebRuntimeOptions options;
    options.static_dir = static_root.string();
    auto web = make_module(0, "secret-token", true, nullptr, options);
    auto ext_config = std::make_shared<auto_qb::contracts::ConfigView>();
    ext_config->web.enabled = true;
    ext_config->web.host = "127.0.0.1";
    ext_config->web.token = "secret-token";
    ext_config->web.skip_local_verify = true;
    auto_qb::contracts::TransferTargetView transfer_target;
    transfer_target.name = "dst";
    transfer_target.enabled = true;
    ext_config->web.transfer.targets.push_back(std::move(transfer_target));
    web->set_config_view(ext_config);
    for (const auto& [method, pattern] : golden) {
        const std::string path = concrete_route_path(pattern);
        if (method == std::string("GET") && path == "/api/events") {
            const std::string stream = wait_for_sse(*web, path, {}, 20);
            CHECK(stream.find("event: hello") != std::string::npos);
            continue;
        }
        const auto response =
            request(*web, method, path, body_for_route(method, path));
        CHECK(response.status != 0);
        CHECK(response.status != 404);
        if (!is_native_route(method, path)) {
            CHECK_EQ(response.status, 501);
            if (method == std::string("POST") &&
                path == "/api/config/preview") {
                CHECK_EQ(response.json.value("code", std::string()),
                         std::string("config_preview_unavailable"));
            } else if (method == std::string("GET") &&
                       path == "/api/traffic/qb/stream") {
                CHECK_EQ(response.json.value("code", std::string()),
                         std::string("traffic_stream_not_implemented"));
                CHECK_EQ(response.json.value("command", std::string()),
                         std::string("traffic_qb_stream"));
            } else {
                const auto it = command_by_route.find({method, path});
                CHECK(it != command_by_route.end());
                if (it != command_by_route.end()) {
                    CHECK_EQ(response.json.value("code", std::string()),
                             std::string("write_route_not_implemented"));
                    CHECK_EQ(response.json.value("supported", true), false);
                    CHECK_EQ(response.json.value("command", std::string()),
                             it->second);
                }
            }
        }
    }

    // 405 + Allow stays intact across registered and extension routes.
    const auto config_wrong = request(*web, "POST", "/api/config", "{}");
    CHECK_EQ(config_wrong.status, 405);
    const auto config_allow = config_wrong.headers.find("allow");
    CHECK(config_allow != config_wrong.headers.end());
    CHECK(config_allow->second.find("PUT") != std::string::npos);
    CHECK(config_allow->second.find("POST") == std::string::npos);
    const auto keys_wrong = request(*web, "DELETE", "/api/keys");
    CHECK_EQ(keys_wrong.status, 405);
    const auto keys_allow = keys_wrong.headers.find("allow");
    CHECK(keys_allow != keys_wrong.headers.end());
    CHECK(keys_allow->second.find("GET") != std::string::npos);
    CHECK(keys_allow->second.find("PUT") != std::string::npos);
    // Overlapping exact POST and parameterised GET regex (review F10).
    const auto overlap_wrong = request(*web, "DELETE", "/api/torrents/add");
    CHECK_EQ(overlap_wrong.status, 405);
    const auto overlap_allow = overlap_wrong.headers.find("allow");
    CHECK(overlap_allow != overlap_wrong.headers.end());
    CHECK(overlap_allow->second.find("GET") != std::string::npos);
    CHECK(overlap_allow->second.find("POST") != std::string::npos);
    // Regex route without parentheses must still be treated as regex (F4).
    const auto group_wrong =
        request(*web, "GET", "/api/groups/Movies/pause");
    CHECK_EQ(group_wrong.status, 405);
    const auto group_allow = group_wrong.headers.find("allow");
    CHECK(group_allow != group_wrong.headers.end());
    CHECK(group_allow->second.find("POST") != std::string::npos);
    const auto stream_missing = request(*web, "GET", "/api/traffic/qb/stream");
    CHECK_EQ(stream_missing.status, 501);
    CHECK_EQ(stream_missing.json.value("code", std::string()),
             std::string("traffic_stream_not_implemented"));
    const auto bad_action = request(
        *web, "POST", "/api/traffic/monitor/autostart", R"({"action":123})");
    CHECK_EQ(bad_action.status, 400);
    CHECK_EQ(bad_action.json.value("code", std::string()),
             std::string("invalid_traffic_action"));

    // With an extension_handler injected, every pending Python route reaches
    // it; natively implemented routes keep their own C++ handlers.
    std::vector<std::pair<std::string, std::string>> seen;
    WebRuntimeOptions ext_options;
    ext_options.static_dir = static_root.string();
    ext_options.extension_handler = [&](const contracts::HttpRequest& req) {
        seen.emplace_back(req.method, req.path);
        contracts::HttpResponse response;
        response.status = 202;
        response.content_type = "application/json; charset=utf-8";
        response.body = WebJson({{"method", req.method},
                                 {"path", req.path}}).dump();
        return response;
    };
    ext_options.config_preview_handler = ext_options.extension_handler;
    auto ext_web = make_module(0, "secret-token", true, nullptr, ext_options);
    ext_web->set_config_view(ext_config);
    std::size_t forwarded = 0;
    for (const auto& [method, pattern] : golden) {
        const std::string path = concrete_route_path(pattern);
        if (is_native_route(method, path)) continue;
        const auto response = request(
            *ext_web, method, path, body_for_route(method, path));
        CHECK_EQ(response.status, 202);
        ++forwarded;
    }
    CHECK_EQ(forwarded, 72U);
    CHECK_EQ(seen.size(), forwarded);
    bool saw_torrent_pause = false;
    bool saw_keys_put = false;
    for (const auto& [seen_method, seen_path] : seen) {
        if (seen_method == "POST" && seen_path == "/api/torrents/deadbeef/pause") {
            saw_torrent_pause = true;
        }
        if (seen_method == "PUT" && seen_path == "/api/keys") {
            saw_keys_put = true;
        }
    }
    CHECK(saw_torrent_pause);
    CHECK(saw_keys_put);

    // Token auth covers new extension routes; handler stays unreachable on 401
    // (reviews F3 and F8).
    std::size_t guarded_calls = 0;
    WebRuntimeOptions auth_options;
    auth_options.static_dir = static_root.string();
    auth_options.extension_handler = [&](const contracts::HttpRequest&) {
        ++guarded_calls;
        contracts::HttpResponse response;
        response.status = 202;
        response.body = "{}";
        return response;
    };
    auto auth_web =
        make_module(0, "secret-token", false, nullptr, auth_options);
    const std::vector<std::pair<const char*, const char*>> guarded_routes = {
        {"GET", "/api/backup/export"},
        {"GET", "/api/keys"},
        {"POST", "/api/backup/import"},
        {"POST", "/api/torrents/add"},
        {"POST", "/api/torrents/deadbeef/pause"},
        {"PUT", "/api/keys"},
    };
    for (const auto& [method, path] : guarded_routes) {
        CHECK_EQ(request(
                     *auth_web, method, path, body_for_route(method, path))
                     .status,
                 401);
        CHECK_EQ(request(*auth_web, method, path,
                         body_for_route(method, path), bearer("wrong"))
                     .status,
                 401);
    }
    CHECK_EQ(guarded_calls, 0U);
    CHECK_EQ(request(*auth_web, "POST", "/api/backup/import", "{}",
                     bearer("secret-token")).status, 202);
    CHECK_EQ(guarded_calls, 1U);

    // post-construction setter injection (review F9).
    std::vector<std::string> setter_seen;
    auto setter_web = make_module(0, "secret-token", true, nullptr, options);
    setter_web->set_extension_handler(
        [&](const contracts::HttpRequest& req) {
            setter_seen.push_back(req.method + " " + req.path);
            contracts::HttpResponse response;
            response.status = 202;
            response.body = "{}";
            return response;
        });
    CHECK_EQ(request(*setter_web, "POST", "/api/torrents/deadbeef/pause", "{}")
                 .status, 202);
    CHECK_EQ(request(*setter_web, "GET", "/api/keys").status, 202);
    CHECK_EQ(request(*setter_web, "PUT", "/api/keys", "{}").status, 202);
    CHECK_EQ(setter_seen.size(), 3U);
}

void test_command_queue_cancel_race_and_bounded_receipts() {
    auto_qb::webui::CommandQueue queue(100.0);

    // Queued cancel + late drain: receipt stays failed/timeout/504 (F24).
    const std::string queued =
        queue.submit("create_category", {{"name", "Queued"}}, 100.0);
    CHECK(queue.cancel(queued, "command timed out waiting for main loop",
                       "command_timeout", 504));
    auto receipt = queue.result_for(queued);
    CHECK_EQ(receipt.status, std::string("failed"));
    CHECK_EQ(receipt.result.value("error_code", ""),
             std::string("command_timeout"));
    CHECK_EQ(receipt.result.value("http_status", 0), 504);
    queue.complete(queued, {{"created", "Queued"}}, "", 101.0);
    receipt = queue.result_for(queued);
    CHECK_EQ(receipt.status, std::string("failed"));
    CHECK_EQ(receipt.result.value("error_code", ""),
             std::string("command_timeout"));
    CHECK_EQ(receipt.result.value("http_status", 0), 504);
    CHECK(!queue.take_pending().has_value());

    // In-flight cancel must not discard the real completion (F17/F22).
    const std::string inflight =
        queue.submit("create_category", {{"name", "Running"}}, 102.0);
    const auto taken = queue.take_pending();
    CHECK(taken.has_value());
    CHECK_EQ(taken->id, inflight);
    CHECK(!queue.cancel(inflight, "command timed out waiting for main loop",
                        "command_timeout", 504));
    CHECK_EQ(queue.result_for(inflight).status, std::string("queued"));
    queue.complete(inflight, {{"created", "Running"}}, "", 103.0);
    receipt = queue.result_for(inflight);
    CHECK_EQ(receipt.status, std::string("completed"));
    CHECK_EQ(receipt.result.value("created", ""), std::string("Running"));

    // A distinct cancel reason keeps its own error code and HTTP status (F23).
    const std::string wake_failed =
        queue.submit("create_category", {{"name", "Wake"}}, 104.0);
    CHECK(queue.cancel(wake_failed, "main loop wake failed",
                       "command_bridge_unavailable", 503));
    receipt = queue.result_for(wake_failed);
    CHECK_EQ(receipt.status, std::string("failed"));
    CHECK_EQ(receipt.result.value("error_code", ""),
             std::string("command_bridge_unavailable"));
    CHECK_EQ(receipt.result.value("http_status", 0), 503);

    // Condition-variable wait returns promptly on terminal receipts (F19).
    CHECK(queue.wait_for(
        inflight,
        std::chrono::steady_clock::now() + std::chrono::milliseconds(50),
        receipt));
    CHECK_EQ(receipt.status, std::string("completed"));

    // Receipts are bounded under sustained submissions while fresh receipts
    // remain available (F18).
    for (int i = 0; i < 600; ++i) {
        queue.submit("ping", auto_qb::contracts::WebJson::object(), 200.0 + i);
    }
    CHECK_EQ(queue.result_for(queued).status, std::string("pending"));
    const std::string fresh =
        queue.submit("ping", auto_qb::contracts::WebJson::object(), 900.0);
    CHECK_EQ(queue.result_for(fresh).status, std::string("queued"));
}

// issue 1038 P1 r1-F3: build_state_status 必须把非布尔的 paused 残留（旧计数/字符串）
// 归一成布尔 false，缺键也落布尔 false；正常布尔 true 原样保留。
void test_state_status_paused_normalization() {
    const auto snapshot_with_paused = [](auto value, bool present) {
        WebJson status = WebJson::object();
        status["connected"] = true;
        status["torrents"] = 1;
        status["groups"] = 0;
        status["version"] = "0.2.0";
        status["traffic"] = WebJson::object();
        if (present) status["paused"] = std::move(value);
        WebJson snap = WebJson::object();
        snap["status"] = std::move(status);
        return snap;
    };
    for (const WebJson& residual : {WebJson(3), WebJson("true"), WebJson(nullptr)}) {
        const WebJson out = auto_qb::webui::build_state_status(
            snapshot_with_paused(residual, true), kWriterVersion);
        CHECK(out.at("paused").is_boolean());
        CHECK_EQ(out.at("paused").get<bool>(), false);
    }
    const WebJson absent = auto_qb::webui::build_state_status(
        snapshot_with_paused(WebJson(), false), kWriterVersion);
    CHECK(absent.at("paused").is_boolean());
    CHECK_EQ(absent.at("paused").get<bool>(), false);
    const WebJson kept = auto_qb::webui::build_state_status(
        snapshot_with_paused(WebJson(true), true), kWriterVersion);
    CHECK(kept.at("paused").is_boolean());
    CHECK_EQ(kept.at("paused").get<bool>(), true);
}

// Review F4 (module.cpp 路径)：typed 行构造器的 kind/error_reason 与量子化、
// 取整口径与 app.cpp 投影保持一致。
void test_typed_torrent_row_derivation() {
    auto make = [](const char* state) {
        contracts::Torrent t;
        t.id = "typed";
        t.hash_v1 = "typed";
        t.name = "typed";
        t.state = state;
        t.seeding_time = 125;
        t.eta = 59;
        t.ratio = 1.234567;
        t.availability = 2.3456;
        return t;
    };

    contracts::Torrent err = make("error");
    const WebJson err_row = auto_qb::webui::torrent_web_json(err);
    CHECK_EQ(err_row.at("kind").get<std::string>(), "error");
    CHECK_EQ(err_row.at("error_reason").get<std::string>(), "错误");

    contracts::Torrent missing = make("missingFiles");
    const WebJson missing_row = auto_qb::webui::torrent_web_json(missing);
    CHECK_EQ(missing_row.at("kind").get<std::string>(), "error");
    CHECK_EQ(missing_row.at("error_reason").get<std::string>(), "文件丢失");

    contracts::Torrent uploading = make("uploading");
    const WebJson up_row = auto_qb::webui::torrent_web_json(uploading);
    CHECK_EQ(up_row.at("kind").get<std::string>(), "seeding");
    CHECK_EQ(up_row.at("error_reason").get<std::string>(), "");

    // 量子化与取整：module.cpp 副本必须与投影同口径。
    CHECK_EQ(err_row.at("seeding_time").get<std::int64_t>(), 120);
    CHECK_EQ(err_row.at("eta").get<std::int64_t>(), 0);
    CHECK_EQ(err_row.at("ratio").get<double>(), 1.235);
    CHECK_EQ(err_row.at("availability").get<double>(), 2.35);

    // 虚拟 tracker 不触发 no_site_conf（review F1，与 app.cpp 同口径）。
    contracts::Torrent virt = make("[DHT] swarm");
    virt.tracker = "[DHT] swarm";
    const WebJson virt_row = auto_qb::webui::torrent_web_json(virt);
    CHECK(virt_row.at("site_alert").get<std::string>().empty());

    contracts::Torrent plain_tracker = make("uploading");
    plain_tracker.tracker = "udp://plain.tracker.example/announce";
    const WebJson plain_row = auto_qb::webui::torrent_web_json(plain_tracker);
    CHECK_EQ(plain_row.at("site_alert").get<std::string>(), "no_site_conf");
}

// Review r2 F11: direct /api/search URL rule assertions for the branches added
// by issue 26-12-31-0446 (multiple literal '@', encoded userinfo, '?' inside
// userinfo crossed with '@' in the query, and no-path query containing '/').
void test_url_credential_redaction_search_paths() {
    using auto_qb::webui::url_credentials::mask_search_url;
    using auto_qb::webui::url_credentials::search_url_needs_masking;
    const std::pair<const char*, const char*> cases[] = {
        {"https://user:p@ssword@host/announce?passkey=x",
         "https://***@host/announce?passkey=***"},
        {"https://u?p@ss@h.example?email=a@example.com&passkey=SECRET",
         "https://***@h.example?email=a@example.com&passkey=***"},
        {"https://u%3Ap%40other/y?passkey=MAIN-ENC-USER",
         "https://***@other/y?passkey=***"},
        {"https://***@ss%40host.example/announce?passkey=abc",
         "https://***@ss%40host.example/announce?passkey=***"},
        {"https://tracker.example?passkey=MYSECRET&redirect=/foo",
         "https://tracker.example?passkey=***&redirect=***"},
    };
    for (const auto& item : cases) {
        CHECK(search_url_needs_masking(item.first, false));
        CHECK_EQ(mask_search_url(item.first, false), item.second);
        CHECK_EQ(mask_search_url(item.second, false), item.second);
    }
    CHECK(!search_url_needs_masking("https://host/x?keep=1", false));
}

// Round3 E1: probe route gate + validation parity with the Python harness
// probe. The POST /__harness__/traffic_stream route is registered solely when
// AQB_E2E_PROBE=1 is read at module construction; without the gate it must
// 404, and with it the validation body mirrors the Python stub.
struct ProbeEnvGuard {
    explicit ProbeEnvGuard(bool on) {
        const char* original = std::getenv("AQB_E2E_PROBE");
        was_present_ = original != nullptr;
        original_ = original ? original : "";
        apply(on);
    }
    ~ProbeEnvGuard() { restore(); }
    ProbeEnvGuard(const ProbeEnvGuard&) = delete;
    ProbeEnvGuard& operator=(const ProbeEnvGuard&) = delete;

private:
    bool was_present_ = false;
    std::string original_;

    static void apply(bool on) {
#if defined(_WIN32)
        _putenv_s("AQB_E2E_PROBE", on ? "1" : "");
#else
        if (on) {
            setenv("AQB_E2E_PROBE", "1", 1);
        } else {
            unsetenv("AQB_E2E_PROBE");
        }
#endif
    }
    void restore() const {
#if defined(_WIN32)
        if (was_present_) {
            _putenv_s("AQB_E2E_PROBE", original_.c_str());
        } else {
            _putenv_s("AQB_E2E_PROBE", "");
        }
#else
        if (was_present_) {
            setenv("AQB_E2E_PROBE", original_.c_str(), 1);
        } else {
            unsetenv("AQB_E2E_PROBE");
        }
#endif
    }
};

void test_probe_traffic_stream_route_gate() {
    // Gate off at construction: the route is absent. An unmatched non-API POST
    // degrades to the static catch-all, which only allows GET/HEAD (405); the
    // important gate assertion is that the probe handler is never reached.
    ProbeEnvGuard env_off(false);
    auto gated_off = make_module();
    CHECK_EQ(request(*gated_off, "POST", "/__harness__/traffic_stream").status, 405);
    gated_off.reset();

    ProbeEnvGuard env_on(true);
    auto gated_on = make_module();

    // Default mode is status; explicit status also returns {running:false}.
    ApiResponse resp = request(*gated_on, "POST", "/__harness__/traffic_stream");
    CHECK_EQ(resp.status, 200);
    CHECK(resp.parsed);
    CHECK_EQ(resp.json.at("running").get<bool>(), false);

    resp = request(*gated_on, "POST", "/__harness__/traffic_stream?mode=status");
    CHECK_EQ(resp.json.at("running").get<bool>(), false);

    // stop is idempotent and collapses to {running:false}.
    resp = request(*gated_on, "POST", "/__harness__/traffic_stream?mode=stop");
    CHECK_EQ(resp.status, 200);
    CHECK_EQ(resp.json.at("running").get<bool>(), false);

    // Unknown mode rejected with ok:false + error.
    resp = request(*gated_on, "POST", "/__harness__/traffic_stream?mode=explode");
    CHECK_EQ(resp.json.at("ok").get<bool>(), false);
    CHECK(resp.json.at("error").get<std::string>().find("mode") !=
          std::string::npos);

    auto expect_reject = [&](const std::string& query) {
        const ApiResponse r =
            request(*gated_on, "POST", "/__harness__/traffic_stream" + query);
        CHECK(r.parsed);
        CHECK_EQ(r.json.at("ok").get<bool>(), false);
    };
    expect_reject("?mode=start&si=abc&scope=global");
    expect_reject("?mode=start&ttl_s=0&scope=global");
    expect_reject("?mode=start&ttl_s=-1&scope=global");
    expect_reject("?mode=start&steps=x&scope=global");
    expect_reject("?mode=start");                 // scope missing entirely
    expect_reject("?mode=start&scope=");           // empty scope
    expect_reject("?mode=start&scope=group:x");    // illegal scope shape

    // Valid start: ack carries ok/running/scope/si/steps.
    resp = request(*gated_on, "POST",
                   "/__harness__/traffic_stream?mode=start&scope=global&steps=1&si=0.1");
    CHECK_EQ(resp.status, 200);
    CHECK_EQ(resp.json.at("ok").get<bool>(), true);
    CHECK_EQ(resp.json.at("running").get<bool>(), true);
    CHECK_EQ(resp.json.at("scope").get<std::string>(), std::string("global"));
    CHECK_EQ(resp.json.at("steps").get<int>(), 1);
    request(*gated_on, "POST", "/__harness__/traffic_stream?mode=stop");

    // Valid torrent scope (40 lower-case hex) echoes back verbatim.
    const std::string torrent_scope = "torrent:" + std::string(40, 'a');
    resp = request(*gated_on, "POST",
                   "/__harness__/traffic_stream?mode=start&scope=" + torrent_scope +
                       "&steps=1&si=0.1");
    CHECK_EQ(resp.status, 200);
    CHECK_EQ(resp.json.at("ok").get<bool>(), true);
    CHECK_EQ(resp.json.at("running").get<bool>(), true);
    CHECK_EQ(resp.json.at("scope").get<std::string>(), torrent_scope);
    CHECK_EQ(resp.json.at("steps").get<int>(), 1);
    request(*gated_on, "POST", "/__harness__/traffic_stream?mode=stop");
}

}  // namespace

int main() {
    test_web_config_parsing();
    test_url_credential_redaction_search_paths();
    test_state_health_version_and_config();
    test_auth_host_origin_and_tickets();
    test_commands_and_invalid_json();
    test_sse_event_frame_and_keepalive();
    test_bind_failure_and_stop_restart();
    test_apply_config_hot_reload_and_bind_failure();
    test_event_bus_backpressure_and_subscriber_cleanup();
    test_ticket_ttl_quota_and_credential_fallback();
    test_state_rid_view_delta_cache_gzip_and_validation();
    test_state_body_writer_matches_dom_path();
    test_state_typed_model_takes_writer_and_falls_back();
    test_state_cache_etag_budget_and_304_gzip();
    test_state_cache_replace_branch_and_tight_budget();
    test_state_cache_concurrent_first_access();
    test_state_gzip_mount_requires_same_body();
    test_readonly_parity_routes();
    test_registered_route_matrix();
    test_log_err_schema_preview_and_static_files();
    test_traffic_transfer_errlog_routes();
    test_parse_int64_sign_and_bounds();
    test_python_route_manifest_coverage();
    test_command_queue_cancel_race_and_bounded_receipts();
    test_state_status_paused_normalization();
    test_typed_torrent_row_derivation();
    test_probe_traffic_stream_route_gate();
    return auto_qb::test::finish("webui");
}
