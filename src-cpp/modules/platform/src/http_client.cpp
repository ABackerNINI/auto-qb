#include "auto_qb/platform/http_client.hpp"

#include <httplib.h>

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <memory>
#include <string>
#include <utility>
#include <vector>

namespace auto_qb::platform {

namespace {

std::unique_ptr<httplib::Client> make_client(const std::string& base_url) {
    auto client = std::make_unique<httplib::Client>(base_url);
    client->set_connection_timeout(3, 0);
    client->set_read_timeout(10, 0);
    client->set_write_timeout(10, 0);
    client->set_follow_location(false);
#ifdef CPPHTTPLIB_OPENSSL_SUPPORT
    // HTTPS endpoints always verify the server certificate and hostname.
    client->enable_server_certificate_verification(true);
#endif
    return client;
}

}  // namespace

HttpClient::HttpClient(std::string base_url) : base_url_(std::move(base_url)) {}

HttpResponse HttpClient::get(const std::string& path, const std::map<std::string, std::string>& headers) {
    auto client = make_client(base_url_);
    httplib::Headers hdrs;
    for (const auto& [k, v] : headers) hdrs.emplace(k, v);
    auto result = client->Get(path, hdrs);
    if (!result) {
        return HttpResponse{0, {}, httplib::to_string(result.error()), {}, {}};
    }
    std::map<std::string, std::string> response_headers;
    for (const auto& [k, v] : result->headers) {
        std::string lower = k;
        std::transform(lower.begin(), lower.end(), lower.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (lower == "set-cookie") {
            auto& current = response_headers[lower];
            if (!current.empty()) current += "; ";
            current += v;
        }
    }
    return HttpResponse{result->status, result->body, {}, {}, std::move(response_headers)};
}

HttpResponse HttpClient::post_form(const std::string& path, const std::map<std::string, std::string>& form,
                                   const std::map<std::string, std::string>& headers) {
    auto client = make_client(base_url_);
    httplib::Headers hdrs;
    for (const auto& [k, v] : headers) hdrs.emplace(k, v);
    httplib::Params params;
    for (const auto& [k, v] : form) params.emplace(k, v);
    auto result = client->Post(path, hdrs, params);
    if (!result) {
        return HttpResponse{0, {}, httplib::to_string(result.error()), {}, {}};
    }
    std::map<std::string, std::string> response_headers;
    for (const auto& [k, v] : result->headers) {
        std::string lower = k;
        std::transform(lower.begin(), lower.end(), lower.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (lower == "set-cookie") {
            auto& current = response_headers[lower];
            if (!current.empty()) current += "; ";
            current += v;
        }
    }
    return HttpResponse{result->status, result->body, {}, {}, std::move(response_headers)};
}

HttpResponse HttpClient::post_multipart(
    const std::string& path,
    const std::map<std::string, std::string>& fields,
    const std::string& file_field,
    const std::string& file_name,
    const std::string& file_content_type,
    const std::vector<std::uint8_t>& file_bytes,
    const std::map<std::string, std::string>& headers) {
    auto client = make_client(base_url_);
    httplib::Headers hdrs;
    for (const auto& [k, v] : headers) hdrs.emplace(k, v);

    httplib::UploadFormDataItems items;
    items.reserve(fields.size() + 1);
    for (const auto& [name, value] : fields) {
        items.push_back({name, value, "", ""});
    }
    std::string bytes(reinterpret_cast<const char*>(file_bytes.data()), file_bytes.size());
    items.push_back({file_field, bytes, file_name, file_content_type});

    auto result = client->Post(path, hdrs, items);
    if (!result) {
        return HttpResponse{0, {}, httplib::to_string(result.error()), {}, {}};
    }
    std::map<std::string, std::string> response_headers;
    for (const auto& [k, v] : result->headers) {
        std::string lower = k;
        std::transform(lower.begin(), lower.end(), lower.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (lower == "set-cookie") {
            auto& current = response_headers[lower];
            if (!current.empty()) current += "; ";
            current += v;
        }
    }
    return HttpResponse{result->status, result->body, {}, {}, std::move(response_headers)};
}

}  // namespace auto_qb::platform