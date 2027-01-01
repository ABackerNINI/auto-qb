#pragma once

#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <string>
#include <vector>

#include "auto_qb/contracts/http_types.hpp"

namespace httplib {
class Client;
}

namespace auto_qb::platform {

using HttpResponse = contracts::HttpResponse;

class HttpClient {
public:
    explicit HttpClient(std::string base_url);

    HttpResponse get(const std::string& path, const std::map<std::string, std::string>& headers = {});

    // 通用 JSON 请求: method ∈ GET/POST/PUT/DELETE; body 为空时不带请求体。
    // 超时按次可设: 连接 3s 保持, 读写默认收紧到 5s(对齐 Python 工具桥 _TOOL_TIMEOUT_S)。
    HttpResponse request(const std::string& method, const std::string& path, const std::string& body,
                         const std::map<std::string, std::string>& headers = {},
                         int connect_timeout_s = 3, int read_timeout_s = 5, int write_timeout_s = 5);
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

    // 连接复用观测点：本进程至今为各 base_url 创建底层 httplib::Client 的次数（不是请求计数）。
    // 同一线程、同一 base_url 的后续请求复用同一客户端，不新增计数。
    [[nodiscard]] static int client_creation_count();

    // 清空本线程缓存的长连接客户端（断线/换址/重连换新后回收旧 base_url 的客户端与连接槽）。
    static void clear_thread_cache();

private:
    // 线程局部长连接客户端（httplib::Client 非线程安全，不能跨线程共用），按 base_url 分桶。
    [[nodiscard]] std::shared_ptr<httplib::Client> cached_client() const;

    std::string base_url_;
};

}  // namespace auto_qb::platform
