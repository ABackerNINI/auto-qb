#pragma once

#include <cstdint>
#include <functional>
#include <map>
#include <string>
#include <vector>

#include "auto_qb/contracts/http_types.hpp"

namespace auto_qb::platform {

using HttpResponse = contracts::HttpResponse;

class HttpClient {
public:
    explicit HttpClient(std::string base_url);

    HttpResponse get(const std::string& path, const std::map<std::string, std::string>& headers = {});
    HttpResponse post_form(const std::string& path, const std::map<std::string, std::string>& form,
                           const std::map<std::string, std::string>& headers = {});
    HttpResponse post_multipart(
        const std::string& path,
        const std::map<std::string, std::string>& fields,
        const std::string& file_field,
        const std::string& file_name,
        const std::string& file_content_type,
        const std::vector<std::uint8_t>& file_bytes,
        const std::map<std::string, std::string>& headers = {});

    [[nodiscard]] const std::string& base_url() const { return base_url_; }

private:
    std::string base_url_;
};

}  // namespace auto_qb::platform