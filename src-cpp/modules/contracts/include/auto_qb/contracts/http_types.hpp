#pragma once

#include <map>
#include <string>
#include <vector>

namespace auto_qb::contracts {

struct HttpRequest {
    std::string method;
    std::string path;
    std::string body;
    std::string remote_address;
    std::map<std::string, std::string> headers;
    std::map<std::string, std::string> query;
    std::vector<std::string> path_params;
};

struct HttpResponse {
    int status = 200;
    std::string body;
    std::string error;
    std::string content_type = "application/json; charset=utf-8";
    std::map<std::string, std::string> headers;

    [[nodiscard]] bool ok() const {
        return error.empty() && status >= 200 && status < 300;
    }
};

}  // namespace auto_qb::contracts
