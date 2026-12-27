#include "gtm/http_server.hpp"

#include <chrono>
#include <cstring>
#include <memory>
#include <string>
#include <thread>

#include <httplib.h>

#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#endif

namespace gtm::orch {
namespace {

constexpr std::size_t kMaxBodyBytes = 1024ULL * 1024ULL;

bool constant_time_equal(const std::string& a, const std::string& b) {
    if (a.size() != b.size()) {
        return false;
    }
    volatile unsigned char diff = 0;
    for (std::size_t i = 0; i < a.size(); ++i) {
        diff |= static_cast<unsigned char>(a[i]) ^ static_cast<unsigned char>(b[i]);
    }
    return diff == 0;
}

void send_json(httplib::Response& res, const ControlResponse& reply) {
    res.status = reply.status;
    res.set_content(reply.body.dump(), "application/json; charset=utf-8");
}

}  // namespace

class ControlServer::Impl {
public:
    Impl(ControlApi& api, std::string token, std::string host)
        : api_(api), token_(std::move(token)), host_(std::move(host)) {
        server_.set_payload_max_length(kMaxBodyBytes);
        // Windows 上默认 SO_REUSEADDR 是抢占式, 端口被占时 bind 仍成功(静默双监听);
        // 必须关闭才能 fail-fast(与 GTM server.py:199-203 同口径)。
        server_.set_socket_options([](auto sock) {
#ifdef _WIN32
            char off = 0;
            ::setsockopt(sock, SOL_SOCKET, SO_REUSEADDR, &off, sizeof off);
#else
            int on = 1;
            ::setsockopt(sock, SOL_SOCKET, SO_REUSEADDR, &on, sizeof on);
#endif
        });
        server_.set_pre_routing_handler([this](const httplib::Request& req, httplib::Response& res) {
            return authenticate(req, res);
        });
        server_.set_exception_handler([](const httplib::Request&, httplib::Response& res, std::exception_ptr) {
            res.status = 500;
            res.set_content(R"({"error":"internal error"})", "application/json; charset=utf-8");
        });
        server_.Get("/status", [this](const httplib::Request&, httplib::Response& res) {
            send_json(res, api_.status());
        });
        server_.Put("/config", [this](const httplib::Request& req, httplib::Response& res) {
            send_json(res, api_.put_config(parse_json(req)));
        });
        server_.Post("/collector", [this](const httplib::Request& req, httplib::Response& res) {
            send_json(res, api_.collector_action(parse_json(req)));
        });
        server_.Post("/import", [this](const httplib::Request& req, httplib::Response& res) {
            send_json(res, api_.import_rows(parse_json(req)));
        });
        server_.Post("/subscribe", [this](const httplib::Request& req, httplib::Response& res) {
            send_json(res, api_.subscribe(parse_json(req)));
        });
        server_.Post("/heartbeat", [this](const httplib::Request& req, httplib::Response& res) {
            send_json(res, api_.heartbeat(parse_json(req)));
        });
        server_.Post("/unsubscribe", [this](const httplib::Request& req, httplib::Response& res) {
            send_json(res, api_.unsubscribe(parse_json(req)));
        });
        server_.Post("/autostart", [this](const httplib::Request& req, httplib::Response& res) {
            send_json(res, api_.autostart(parse_json(req)));
        });
        server_.Post("/shutdown", [this](const httplib::Request&, httplib::Response& res) {
            send_json(res, api_.shutdown());  // 先回 200 再置停止标志
        });
    }

    bool bind_and_listen(std::string& error, const int fixed_port) {
        const int bound = fixed_port > 0 ? (server_.bind_to_port(host_, fixed_port) ? fixed_port : -1)
                                         : server_.bind_to_any_port(host_);
        if (bound < 0) {
            error = "HTTP 控制面绑定失败: " + host_ + ":" + std::to_string(fixed_port);
            return false;
        }
        port_ = bound;
        // cpp-httplib 的 listen_after_bind() 在调用线程上跑 accept_loop, 必须放到独立线程,
        // 否则 start() 永不返回; wait_until_ready() 确保回到调用方时监听已就绪。
        listen_thread_ = std::thread([this] { server_.listen_after_bind(); });
        server_.wait_until_ready();
        if (!server_.is_running()) {
            error = "HTTP 控制面监听失败: " + host_ + ":" + std::to_string(port_);
            stop();
            return false;
        }
        return true;
    }

    void stop() {
        server_.stop();
        if (listen_thread_.joinable()) {
            listen_thread_.join();
        }
    }
    [[nodiscard]] int port() const { return port_; }

private:
    // 401 出口必须先排空请求体(≤1MiB): cpp-httplib 已在路由前读完 Content-Length,
    // 此处显式校验长度上限并拒绝超大请求, 防止未读字节触发 WinError 10053。
    httplib::Server::HandlerResponse authenticate(const httplib::Request& req, httplib::Response& res) {
        const auto it = req.headers.find("Authorization");
        std::string presented;
        if (it != req.headers.end() && it->second.rfind("Bearer ", 0) == 0) {
            presented = it->second.substr(7);
        }
        if (!constant_time_equal(presented, token_)) {
            // req.body 已被 httplib 按 Content-Length 排空(超过上限返回 413)。
            res.status = 401;
            res.set_content(R"({"error":"invalid token"})", "application/json; charset=utf-8");
            return httplib::Server::HandlerResponse::Handled;
        }
        api_.prune_leases();
        return httplib::Server::HandlerResponse::Unhandled;
    }

    static nlohmann::json parse_json(const httplib::Request& req) {
        if (req.body.empty()) {
            return nlohmann::json::object();
        }
        return nlohmann::json::parse(req.body, nullptr, false);
    }

    ControlApi& api_;
    std::string token_;
    std::string host_;
    int port_ = 0;
    httplib::Server server_;
    std::thread listen_thread_;
};

ControlServer::ControlServer(ControlApi& api, std::string token, std::string host, const int port)
    : impl_(std::make_unique<Impl>(api, token, host)),
      token_(std::move(token)),
      host_(std::move(host)),
      port_(port) {}

ControlServer::~ControlServer() {
    stop();
}

bool ControlServer::start(std::string& error) {
    if (!impl_->bind_and_listen(error, port_)) {
        return false;
    }
    port_ = impl_->port();
    return true;
}

void ControlServer::stop() {
    impl_->stop();
}

}  // namespace gtm::orch
