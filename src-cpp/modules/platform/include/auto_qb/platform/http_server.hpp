#pragma once

#include <atomic>
#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <thread>
#include <vector>

#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/contracts/web_http_port.hpp"

namespace auto_qb::platform {

using contracts::HttpRequest;
using contracts::HttpResponse;
using HttpServerResponse = contracts::HttpResponse;

using HttpHandler = contracts::WebHttpHandler;

class SseConnection : public contracts::WebSseConnection {
public:
    bool write_event(const std::string& event,
                     const std::string& data) override = 0;
    bool write_comment(const std::string& comment) override = 0;
    bool wait_for_event(double timeout_seconds) override = 0;
    bool closing() const override = 0;
};

using AuthGuard = contracts::WebHttpAuthGuard;
using SseAuthGuard = AuthGuard;
using SseHandler = contracts::WebSseHandler;

class HttpServer final : public contracts::WebHttpServer {
public:
    HttpServer(std::string host, int port);
    ~HttpServer() override;

    HttpServer(const HttpServer&) = delete;
    HttpServer& operator=(const HttpServer&) = delete;

    bool start(std::string& error) override;
    void stop() override;
    bool running() const override;
    int port() const override;

    void add_route(const std::string& method,
                   const std::string& pattern,
                   HttpHandler handler,
                   bool regex = false) override;
    void add_sse_route(const std::string& pattern,
                       SseAuthGuard auth,
                       SseHandler handler) override;
    void mount_static(const std::string& url_prefix,
                      const std::string& directory);
    void set_auth_guard(AuthGuard guard) override;
    void set_payload_limit(std::size_t bytes) override;
    void set_read_timeout_seconds(double seconds) override;

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

}  // namespace auto_qb::platform
