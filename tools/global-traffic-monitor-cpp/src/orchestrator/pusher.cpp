// 通知推送平台适配(cpp-httplib Client): POST JSON + Bearer token, 失败不重试。
#include "gtm/orch_platform.hpp"

#include <cctype>
#include <memory>
#include <string>

#include <httplib.h>

namespace gtm::orch {
namespace {

bool all_digits(std::string_view text) {
    if (text.empty() || text.size() > 5) {
        return false;
    }
    for (const char ch : text) {
        if (ch < '0' || ch > '9') {
            return false;
        }
    }
    return true;
}

bool parse_port(std::string_view text, int& port) {
    if (!all_digits(text)) {
        return false;
    }
    int value = 0;
    for (const char ch : text) {
        value = value * 10 + (ch - '0');
    }
    if (value < 1 || value > 65535) {
        return false;
    }
    port = value;
    return true;
}

bool valid_host(std::string_view host, bool bracketed) {
    if (host.empty()) {
        return false;
    }
    for (const char ch : host) {
        const unsigned char c = static_cast<unsigned char>(ch);
        if (std::isspace(c) || std::iscntrl(c)) {
            return false;
        }
        if (bracketed) {
            if (!std::isxdigit(c) && ch != ':' && ch != '.') {
                return false;
            }
        } else if (ch == ':' || ch == '[' || ch == ']' || ch == '\\' || ch == '/' || ch == '@') {
            return false;
        }
    }
    return true;
}

class HttpPusher final : public IPusher {
public:
    bool push(const std::string& endpoint, const std::string& token,
              const nlohmann::json& event, const double timeout_s, std::string& error) override {
        try {
            bool https = false;
            std::string host;
            int port = 0;
            std::string path;
            if (!parse_http_endpoint(endpoint, https, host, port, path, error)) {
                return false;
            }
            httplib::Client client(host, port);
            client.set_connection_timeout(0, static_cast<long>(timeout_s * 1000));
            client.set_read_timeout(0, static_cast<long>(timeout_s * 1000));
            client.set_write_timeout(0, static_cast<long>(timeout_s * 1000));
            const auto res = client.Post(path, {{"Authorization", "Bearer " + token}},
                                         event.dump(), "application/json; charset=utf-8");
            if (!res) {
                error = httplib::to_string(res.error());
                return false;
            }
            if (res->status < 200 || res->status >= 300) {
                error = "HTTP " + std::to_string(res->status);
                return false;
            }
            error.clear();
            return true;
        } catch (const std::exception& e) {
            error = std::string("通知推送异常: ") + e.what();
            return false;
        } catch (...) {
            error = "通知推送未知异常";
            return false;
        }
    }
};

}  // namespace

bool parse_http_endpoint(const std::string& endpoint, bool& https,
                         std::string& host, int& port, std::string& path,
                         std::string& error) {
    https = false;
    host.clear();
    port = 0;
    path.clear();
    if (endpoint.empty() || endpoint.size() > 2048) {
        error = "endpoint 非法";
        return false;
    }
    std::string lower;
    lower.reserve(endpoint.size());
    for (const char ch : endpoint) {
        lower.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(ch))));
    }
    if (lower.rfind("https://", 0) == 0) {
        https = true;
    } else if (lower.rfind("http://", 0) != 0) {
        error = "endpoint 必须是 http(s) URL";
        return false;
    }
    const std::size_t scheme_len = https ? 8 : 7;
    const std::size_t path_pos = endpoint.find_first_of("/?#", scheme_len);
    const std::string authority = endpoint.substr(
        scheme_len, path_pos == std::string::npos ? std::string::npos : path_pos - scheme_len);
    if (authority.empty() || authority.find('@') != std::string::npos) {
        error = "endpoint 主机名非法";
        return false;
    }
    std::string port_text;
    if (authority.front() == '[') {
        const std::size_t close = authority.find(']');
        if (close == std::string::npos) {
            error = "endpoint IPv6 字面量缺少右括号";
            return false;
        }
        host = authority.substr(1, close - 1);
        if (!valid_host(host, true)) {
            error = "endpoint IPv6 字面量非法";
            return false;
        }
        const std::string rest = authority.substr(close + 1);
        if (!rest.empty()) {
            if (rest.front() != ':') {
                error = "endpoint 权限段非法";
                return false;
            }
            port_text = rest.substr(1);
        }
    } else {
        const std::size_t colon = authority.rfind(':');
        host = colon == std::string::npos ? authority : authority.substr(0, colon);
        if (!valid_host(host, false)) {
            error = "endpoint 主机名非法";
            return false;
        }
        if (colon != std::string::npos) {
            port_text = authority.substr(colon + 1);
        }
    }
    if (port_text.empty()) {
        port = https ? 443 : 80;
    } else if (!parse_port(port_text, port)) {
        error = "endpoint 端口必须是 1-65535 的数字";
        return false;
    }
    path = path_pos == std::string::npos ? "/" : endpoint.substr(path_pos);
    error.clear();
    return true;
}

std::unique_ptr<IPusher> make_http_pusher() {
    return std::make_unique<HttpPusher>();
}

}  // namespace gtm::orch
