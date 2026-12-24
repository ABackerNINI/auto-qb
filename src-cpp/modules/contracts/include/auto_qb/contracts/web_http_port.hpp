#pragma once

#include <cstddef>
#include <functional>
#include <memory>
#include <optional>
#include <string>

#include "auto_qb/contracts/http_types.hpp"

namespace auto_qb::contracts {

using WebHttpHandler = std::function<HttpResponse(const HttpRequest&)>;
using WebHttpAuthGuard =
    std::function<std::optional<HttpResponse>(const HttpRequest&)>;

class WebSseConnection {
public:
    virtual ~WebSseConnection() = default;

    virtual bool write_event(const std::string& event,
                             const std::string& data) = 0;
    virtual bool write_comment(const std::string& comment) = 0;
    virtual bool wait_for_event(double timeout_seconds) = 0;
    virtual bool closing() const = 0;
};

using WebSseHandler =
    std::function<void(const HttpRequest&, WebSseConnection&)>;

class WebHttpServer {
public:
    virtual ~WebHttpServer() = default;

    virtual bool start(std::string& error) = 0;
    virtual void stop() = 0;
    virtual bool running() const = 0;
    virtual int port() const = 0;

    virtual void add_route(const std::string& method,
                           const std::string& pattern,
                           WebHttpHandler handler,
                           bool regex = false) = 0;
    virtual void add_sse_route(const std::string& pattern,
                               WebHttpAuthGuard auth,
                               WebSseHandler handler) = 0;
    virtual void set_auth_guard(WebHttpAuthGuard guard) = 0;
    virtual void set_payload_limit(std::size_t bytes) = 0;
    virtual void set_read_timeout_seconds(double seconds) = 0;
};

using WebHttpServerFactory =
    std::function<std::unique_ptr<WebHttpServer>(const std::string& host,
                                                 int port)>;

}  // namespace auto_qb::contracts
