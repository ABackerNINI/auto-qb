#include "auto_qb/platform/http_client.hpp"

#include <httplib.h>

#include <algorithm>
#include <atomic>
#include <cctype>
#include <cstdint>
#include <memory>
#include <string>
#include <utility>
#include <vector>

namespace auto_qb::platform {

namespace {

// httplib::Client 非线程安全、不能跨线程共用；客户端按线程持有，再按 base_url 分桶。
// 同一线程、同一 base_url 的后续请求复用同一长连接客户端（keep-alive）。
thread_local std::map<std::string, std::shared_ptr<httplib::Client>> tls_clients;

// 底层客户端创建计数（连接复用观测点，非请求计数）。
std::atomic<int> g_client_creations{0};

std::shared_ptr<httplib::Client> make_shared_client(const std::string& base_url) {
    auto client = std::make_shared<httplib::Client>(base_url);
    client->set_connection_timeout(3, 0);
    client->set_read_timeout(10, 0);
    client->set_write_timeout(10, 0);
    client->set_follow_location(false);
#ifdef CPPHTTPLIB_OPENSSL_SUPPORT
    // HTTPS endpoints always verify the server certificate and hostname.
    client->enable_server_certificate_verification(true);
#endif
    ++g_client_creations;
    return client;
}

std::map<std::string, std::string> collect_response_headers(const httplib::Result& result) {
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
    return response_headers;
}

}  // namespace

HttpClient::HttpClient(std::string base_url) : base_url_(std::move(base_url)) {}

int HttpClient::client_creation_count() {
    return g_client_creations.load();
}

void HttpClient::clear_thread_cache() {
    tls_clients.clear();
}

std::shared_ptr<httplib::Client> HttpClient::cached_client() const {
    auto it = tls_clients.find(base_url_);
    if (it != tls_clients.end()) return it->second;
    auto client = make_shared_client(base_url_);
    tls_clients.emplace(base_url_, client);
    return client;
}

HttpResponse HttpClient::get(const std::string& path, const std::map<std::string, std::string>& headers) {
    auto client = cached_client();
    httplib::Headers hdrs;
    for (const auto& [k, v] : headers) hdrs.emplace(k, v);
    auto result = client->Get(path, hdrs);
    if (!result) {
        return HttpResponse{0, {}, httplib::to_string(result.error()), {}, {}};
    }
    return HttpResponse{result->status, result->body, {}, {}, collect_response_headers(result)};
}

HttpResponse HttpClient::request(const std::string& method, const std::string& path, const std::string& body,
                                 const std::map<std::string, std::string>& headers,
                                 int connect_timeout_s, int read_timeout_s, int write_timeout_s) {
    auto client = cached_client();
    client->set_connection_timeout(connect_timeout_s, 0);
    client->set_read_timeout(read_timeout_s, 0);
    client->set_write_timeout(write_timeout_s, 0);
    httplib::Headers hdrs;
    for (const auto& [k, v] : headers) hdrs.emplace(k, v);
    httplib::Result result;
    const std::string ct = "application/json";
    if (method == "GET") result = client->Get(path, hdrs);
    else if (method == "POST") result = body.empty() ? client->Post(path, hdrs) : client->Post(path, hdrs, body, ct);
    else if (method == "PUT") result = body.empty() ? client->Put(path, hdrs) : client->Put(path, hdrs, body, ct);
    else if (method == "DELETE") result = client->Delete(path, hdrs);
    else return HttpResponse{0, {}, "unsupported method: " + method, {}, {}};
    if (!result) return HttpResponse{0, {}, httplib::to_string(result.error()), {}, {}};
    return HttpResponse{result->status, result->body, {}, {}, collect_response_headers(result)};
}

HttpResponse HttpClient::post_form(const std::string& path, const std::map<std::string, std::string>& form,
                                   const std::map<std::string, std::string>& headers) {
    auto client = cached_client();
    httplib::Headers hdrs;
    for (const auto& [k, v] : headers) hdrs.emplace(k, v);
    httplib::Params params;
    for (const auto& [k, v] : form) params.emplace(k, v);
    auto result = client->Post(path, hdrs, params);
    if (!result) {
        return HttpResponse{0, {}, httplib::to_string(result.error()), {}, {}};
    }
    return HttpResponse{result->status, result->body, {}, {}, collect_response_headers(result)};
}

HttpResponse HttpClient::post_multipart(
    const std::string& path,
    const std::map<std::string, std::string>& fields,
    const std::string& file_field,
    const std::string& file_name,
    const std::string& file_content_type,
    const std::vector<std::uint8_t>& file_bytes,
    const std::map<std::string, std::string>& headers) {
    auto client = cached_client();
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
    return HttpResponse{result->status, result->body, {}, {}, collect_response_headers(result)};
}

}  // namespace auto_qb::platform
