#include "auto_qb/platform/http_server.hpp"

#include <atomic>
#include <cctype>
#include <chrono>
#include <condition_variable>
#include <functional>
#include <memory>
#include <mutex>
#include <queue>
#include <thread>
#include <utility>
#include <vector>

#include <httplib.h>

namespace auto_qb::platform {
namespace {

struct Route {
    std::string method;
    std::string pattern;
    bool regex = false;
    HttpHandler handler;
};

struct SseRoute {
    std::string pattern;
    SseAuthGuard auth;
    SseHandler handler;
};

HttpRequest make_request(const httplib::Request& req) {
    HttpRequest request;
    request.method = req.method;
    request.path = req.path;
    request.body = req.body;
    request.remote_address = req.remote_addr;
    for (const auto& [raw_key, value] : req.headers) {
        std::string key = raw_key;
        for (char& ch : key) {
            ch = static_cast<char>(std::tolower(static_cast<unsigned char>(ch)));
        }
        request.headers[key] = value;
    }
    for (const auto& [key, value] : req.params) request.query[key] = value;
    for (std::size_t i = 1; i < req.matches.size(); ++i) {
        request.path_params.push_back(req.matches[i]);
    }
    return request;
}

void apply_response(httplib::Response& res, const HttpServerResponse& response) {
    res.status = response.status;
    res.body = response.body;
    res.set_header("Content-Type", response.content_type);
    for (const auto& [key, value] : response.headers) res.set_header(key, value);
}

class SseConnectionImpl final : public SseConnection {
public:
    explicit SseConnectionImpl(std::function<void(SseConnection&)> handler)
        : handler_(std::move(handler)) {}

    void run(httplib::DataSink& sink) {
        sink_ = &sink;
        worker_ = std::thread([this] {
            try {
                handler_(*this);
            } catch (...) {
                // A handler failure is a disconnected stream; the provider
                // terminates the response below.
            }
            std::lock_guard<std::mutex> lock(mutex_);
            done_ = true;
            cv_.notify_all();
        });

        while (true) {
            std::string chunk;
            {
                std::unique_lock<std::mutex> lock(mutex_);
                cv_.wait(lock, [this] { return done_ || !chunks_.empty(); });
                if (!chunks_.empty()) {
                    chunk = std::move(chunks_.front());
                    chunks_.pop();
                } else if (done_) {
                    break;
                }
            }
            if (!chunk.empty() && sink_ &&
                !sink_->write(chunk.data(), chunk.size())) {
                client_gone_.store(true);
                std::lock_guard<std::mutex> lock(mutex_);
                done_ = true;
                cv_.notify_all();
                break;
            }
        }
        if (worker_.joinable()) worker_.join();
    }

    bool write_event(const std::string& event, const std::string& data) override {
        if (client_gone_.load()) return false;
        std::string frame;
        if (!event.empty()) frame += "event: " + event + "\n";
        frame += "data: " + data + "\n\n";
        {
            std::lock_guard<std::mutex> lock(mutex_);
            if (done_) return false;
            chunks_.push(std::move(frame));
        }
        cv_.notify_all();
        return true;
    }

    bool write_comment(const std::string& comment) override {
        if (client_gone_.load()) return false;
        std::string frame = ": " + comment + "\n\n";
        {
            std::lock_guard<std::mutex> lock(mutex_);
            if (done_) return false;
            chunks_.push(std::move(frame));
        }
        cv_.notify_all();
        return true;
    }

    bool wait_for_event(double timeout_seconds) override {
        std::unique_lock<std::mutex> lock(mutex_);
        cv_.wait_for(lock, std::chrono::duration<double>(timeout_seconds),
                     [this] { return done_ || !chunks_.empty(); });
        return !done_;
    }

    bool closing() const override {
        return client_gone_.load() || done_.load();
    }

private:
    std::function<void(SseConnection&)> handler_;
    httplib::DataSink* sink_ = nullptr;
    std::thread worker_;
    std::mutex mutex_;
    std::condition_variable cv_;
    std::queue<std::string> chunks_;
    std::atomic<bool> done_{false};
    std::atomic<bool> client_gone_{false};
};

}  // namespace

struct HttpServer::Impl {
    std::string host;
    int requested_port;
    int bound_port = 0;
    std::unique_ptr<httplib::Server> server;
    std::thread thread;
    std::atomic<bool> running{false};
    std::size_t payload_limit = 16ULL * 1024 * 1024;
    double read_timeout = 30.0;
    AuthGuard auth_guard;
    std::vector<Route> routes;
    std::vector<SseRoute> sse_routes;
    std::vector<std::pair<std::string, std::string>> mounts;
};

HttpServer::HttpServer(std::string host, int port)
    : impl_(std::make_unique<Impl>()) {
    impl_->host = std::move(host);
    impl_->requested_port = port;
}

HttpServer::~HttpServer() { stop(); }

bool HttpServer::start(std::string& error) {
    if (impl_->running.load()) return true;
    impl_->server = std::make_unique<httplib::Server>();
    impl_->server->set_payload_max_length(impl_->payload_limit);
    impl_->server->set_read_timeout(static_cast<time_t>(impl_->read_timeout), 0);

    for (const auto& [prefix, directory] : impl_->mounts) {
        impl_->server->set_mount_point(prefix.c_str(), directory.c_str());
    }

    // SSE handlers are registered after ordinary routes in WebuiModule, but
    // cpp-httplib matches registered handlers in insertion order.  Build SSE
    // routes first so a terminal wildcard fallback cannot shadow /api/events.
    for (const SseRoute& route : impl_->sse_routes) {
        impl_->server->Get(route.pattern,
            [auth = route.auth, handler = route.handler](
                const httplib::Request& req, httplib::Response& res) {
                const HttpRequest request = make_request(req);
                if (const auto denied = auth(request); denied.has_value()) {
                    apply_response(res, *denied);
                    return;
                }
                res.status = 200;
                res.set_header("Cache-Control", "no-cache");
                res.set_header("Connection", "keep-alive");
                res.set_header("X-Accel-Buffering", "no");
                res.set_chunked_content_provider(
                    "text/event-stream; charset=utf-8",
                    [request, handler](std::size_t, httplib::DataSink& sink) {
                        SseConnectionImpl connection(
                            [&request, &handler](SseConnection& conn) {
                                handler(request, conn);
                            });
                        connection.run(sink);
                        return false;
                    },
                    [](bool) {});
            });
    }

    for (const Route& route : impl_->routes) {
        auto handle = [handler = route.handler, auth_guard = impl_->auth_guard](
                          const httplib::Request& req, httplib::Response& res) {
            const HttpRequest request = make_request(req);
            if (auth_guard) {
                if (const auto denied = auth_guard(request); denied.has_value()) {
                    apply_response(res, *denied);
                    return;
                }
            }
            apply_response(res, handler(request));
        };

        // cpp-httplib compiles route patterns as ECMAScript regular
        // expressions internally. Literal paths are valid regexes.
        const std::string& pattern = route.pattern;
        if (route.method == "GET") {
            impl_->server->Get(pattern, handle);
        } else if (route.method == "POST") {
            impl_->server->Post(pattern, handle);
        } else if (route.method == "PUT") {
            impl_->server->Put(pattern, handle);
        } else if (route.method == "PATCH") {
            impl_->server->Patch(pattern, handle);
        } else if (route.method == "DELETE") {
            impl_->server->Delete(pattern, handle);
        }
    }

    int bound = -1;
    if (impl_->requested_port == 0) {
        bound = impl_->server->bind_to_any_port(impl_->host.c_str());
    } else if (impl_->server->bind_to_port(impl_->host.c_str(),
                                           impl_->requested_port)) {
        bound = impl_->requested_port;
    }
    if (bound <= 0) {
        error = "WebUI 绑定失败: " + impl_->host + ":" +
                std::to_string(impl_->requested_port);
        impl_->server.reset();
        return false;
    }
    impl_->bound_port = bound;
    impl_->thread = std::thread([this] {
        impl_->server->listen_after_bind();
        impl_->running.store(false);
    });
    impl_->server->wait_until_ready();
    if (!impl_->server->is_running()) {
        error = "WebUI 监听失败: " + impl_->host + ":" +
                std::to_string(bound);
        impl_->server->stop();
        if (impl_->thread.joinable()) impl_->thread.join();
        impl_->running.store(false);
        impl_->server.reset();
        impl_->bound_port = 0;
        return false;
    }
    impl_->running.store(true);
    return true;
}

void HttpServer::stop() {
    if (!impl_->server) return;
    impl_->server->stop();
    if (impl_->thread.joinable()) impl_->thread.join();
    impl_->running.store(false);
    impl_->server.reset();
}

bool HttpServer::running() const { return impl_->running.load(); }
int HttpServer::port() const { return impl_->bound_port; }

void HttpServer::add_route(const std::string& method,
                           const std::string& pattern,
                           HttpHandler handler,
                           bool regex) {
    impl_->routes.push_back({method, pattern, regex, std::move(handler)});
}

void HttpServer::add_sse_route(const std::string& pattern,
                              SseAuthGuard auth,
                              SseHandler handler) {
    impl_->sse_routes.push_back(
        {pattern, std::move(auth), std::move(handler)});
}

void HttpServer::mount_static(const std::string& url_prefix,
                               const std::string& directory) {
    impl_->mounts.emplace_back(url_prefix, directory);
}

void HttpServer::set_auth_guard(AuthGuard guard) {
    impl_->auth_guard = std::move(guard);
}

void HttpServer::set_payload_limit(std::size_t bytes) {
    impl_->payload_limit = bytes;
}

void HttpServer::set_read_timeout_seconds(double seconds) {
    impl_->read_timeout = seconds;
}

}  // namespace auto_qb::platform
