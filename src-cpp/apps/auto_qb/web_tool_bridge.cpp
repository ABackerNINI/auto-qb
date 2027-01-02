#include "web_tool_bridge.hpp"

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <map>
#include <optional>
#include <system_error>
#include <utility>
#include <vector>

#include "auto_qb/platform/http_client.hpp"

namespace auto_qb::app {

namespace fs = std::filesystem;

namespace {

constexpr int kEndpointSchema = 1;
constexpr const char* kPythonPointerDir = "global-traffic-monitor";
constexpr const char* kCppPointerDir = "global-traffic-monitor-cpp";

std::string trim(std::string s) {
    const auto not_space = [](unsigned char c) { return !std::isspace(c); };
    s.erase(s.begin(), std::find_if(s.begin(), s.end(), not_space));
    s.erase(std::find_if(s.rbegin(), s.rend(), not_space).base(), s.end());
    return s;
}

// IPv4 四段十进制 0-255 严格校验, 首段必须 127; 拒前导零与杂质。
bool ipv4_is_loopback(const std::string& s) {
    int parts = 0;
    int first = -1;
    size_t start = 0;
    while (true) {
        size_t dot = s.find('.', start);
        const std::string part = dot == std::string::npos ? s.substr(start) : s.substr(start, dot - start);
        if (part.empty() || part.size() > 3) return false;
        for (const char c : part) if (!std::isdigit(static_cast<unsigned char>(c))) return false;
        if (part.size() > 1 && part[0] == '0') return false;
        int value = 0;
        for (const char c : part) { value = value * 10 + (c - '0'); }
        if (value > 255) return false;
        if (parts == 0) first = value;
        ++parts;
        if (dot == std::string::npos) break;
        start = dot + 1;
    }
    return parts == 4 && first == 127;
}

bool has_only_host_chars(const std::string& s) {
    for (const char c : s) {
        const auto u = static_cast<unsigned char>(c);
        if (std::isalnum(u) || c == '.' || c == ':' || c == '-' || c == '[' || c == ']') continue;
        return false;  // 拒 @ \ / % 空格 CR LF 及其它控制字符
    }
    return true;
}

// 密钥/注记等小文件读取预算: 64 KiB; 超出按坏文件处理(不整包读入)。
constexpr std::size_t kSmallFileBytes = 64 * 1024;
bool read_small_file(const std::string& path, std::string& out) {
    std::ifstream in(path, std::ios::binary);
    if (!in) return false;
    char buf[kSmallFileBytes + 1];
    in.read(buf, static_cast<std::streamsize>(sizeof(buf)));
    const auto got = static_cast<std::size_t>(in.gcount());
    if (got > kSmallFileBytes) return false;
    out.assign(buf, got);
    return true;
}

}  // namespace

// 严格回环 host 校验: localhost / 127.0.0.0/8 / ::1 / ::ffff:127.x.x.x, 支持方括号包裹。
bool tool_bridge_is_loopback(const std::string& host_in) {
    std::string host = trim(host_in);
    if (!has_only_host_chars(host)) return false;
    std::transform(host.begin(), host.end(), host.begin(), [](unsigned char c) { return std::tolower(c); });
    if (host.size() >= 2 && host.front() == '[' && host.back() == ']')
        host = host.substr(1, host.size() - 2);
    if (host == "localhost" || host == "::1") return true;
    if (host.rfind("::ffff:", 0) == 0) return ipv4_is_loopback(host.substr(7));
    return ipv4_is_loopback(host);
}

std::string read_token_file(const std::string& path) {
    if (path.empty()) return "";
    std::string raw;
    if (!read_small_file(path, raw)) return "";
    return trim(raw);
}

namespace {

// token 不含 CR/LF 及其它 ASCII 控制字符(命中即视为指针不可用)。
bool token_is_safe(const std::string& token) {
    for (const unsigned char c : token) {
        if (c < 0x20 || c == 0x7f) return false;
    }
    return true;
}

std::string platform_data_home() {
#ifdef _WIN32
    if (const char* la = std::getenv("LOCALAPPDATA"); la && *la) return la;
    if (const char* up = std::getenv("USERPROFILE"); up && *up)
        return (fs::path(up) / "AppData" / "Local").string();
    return fs::temp_directory_path().string();
#elif defined(__APPLE__)
    if (const char* home = std::getenv("HOME"); home && *home)
        return (fs::path(home) / "Library" / "Application Support").string();
    return fs::temp_directory_path().string();
#else
    if (const char* xdg = std::getenv("XDG_DATA_HOME"); xdg && *xdg) return xdg;
    if (const char* home = std::getenv("HOME"); home && *home)
        return (fs::path(home) / ".local" / "share").string();
    return fs::temp_directory_path().string();
#endif
}

// token_path 必须钉在指针自报 data_dir 内(对齐 Python agent._token_path_confined):
// 真实路径前缀相等且密钥不是目录本身; 异盘 / 解析失败一律判失败。
bool token_confined(const fs::path& token_path, const fs::path& data_dir) {
    std::error_code ec;
    const auto tok = fs::weakly_canonical(token_path, ec);
    if (ec || tok.empty()) return false;
    const auto base = fs::weakly_canonical(data_dir, ec);
    if (ec || base.empty()) return false;
    const auto tok_s = tok.generic_string();
    const auto base_s = base.generic_string();
    if (tok_s == base_s || tok_s.size() <= base_s.size()) return false;
    if (tok_s.compare(0, base_s.size(), base_s) != 0 || tok_s[base_s.size()] != '/') return false;
    return true;
}

// provider -> 指针目录名; 非工具 provider 返回 nullptr(不走工具桥)。
const char* pointer_dir_for_provider(const std::string& provider) {
    if (provider == "global_traffic_monitor") return kPythonPointerDir;
    if (provider == "global_traffic_monitor_cpp") return kCppPointerDir;
    return nullptr;
}

}  // namespace

// 读指针 -> 端点; 任一闸失败返回 nullopt(不猜字段, 不发请求)。
std::optional<BridgeEndpoint> discover_tool_endpoint(const std::string& provider,
                                                     const std::string& override_dir) {
    std::vector<std::string> dirs;
    if (!override_dir.empty()) {
        dirs.emplace_back(override_dir);
    } else if (const char* dir = pointer_dir_for_provider(provider)) {
        dirs.emplace_back(dir);
    } else {
        return std::nullopt;
    }
    for (const auto& dir : dirs) {
        const fs::path file = fs::path(platform_data_home()) / dir / "endpoint.json";
        std::ifstream in(file, std::ios::binary);
        if (!in) continue;
        std::string text((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
        contracts::WebJson pointer;
        try {
            pointer = contracts::WebJson::parse(text);
        } catch (...) { continue; }
        if (!pointer.is_object()) continue;
        if (!pointer.contains("schema") || !pointer.at("schema").is_number_integer() ||
            pointer.at("schema").get<int>() != kEndpointSchema) continue;
        const auto host = pointer.contains("host") && pointer.at("host").is_string()
            ? trim(pointer.at("host").get<std::string>()) : "";
        const auto port = pointer.contains("port") && pointer.at("port").is_number_integer()
            ? pointer.at("port").get<int>() : 0;
        if (!tool_bridge_is_loopback(host) || port <= 0 || port > 65535) continue;
        const auto token_path = pointer.contains("token_path") && pointer.at("token_path").is_string()
            ? trim(pointer.at("token_path").get<std::string>()) : "";
        const auto data_dir = pointer.contains("data_dir") && pointer.at("data_dir").is_string()
            ? trim(pointer.at("data_dir").get<std::string>()) : "";
        if (token_path.empty() || data_dir.empty() || !fs::path(token_path).is_absolute()) continue;
        if (!token_confined(token_path, data_dir)) continue;
        std::ifstream tok_in(token_path, std::ios::binary);
        if (!tok_in) continue;
        const auto token = trim(std::string((std::istreambuf_iterator<char>(tok_in)),
                                            std::istreambuf_iterator<char>()));
        if (token.empty() || !token_is_safe(token)) continue;

        BridgeEndpoint ep;
        ep.base_url = "http://" + host + ":" + std::to_string(port);
        ep.token = token;
        ep.token_path = token_path;
        ep.data_dir = data_dir;
        ep.version = pointer.contains("version") && pointer.at("version").is_string()
            ? trim(pointer.at("version").get<std::string>()) : "";
        if (pointer.contains("pid") && pointer.at("pid").is_number_integer())
            ep.pid = pointer.at("pid").get<std::int64_t>();
        ep.autostart_registered = pointer.contains("autostart_registered") &&
                                  pointer.at("autostart_registered").is_boolean() &&
                                  pointer.at("autostart_registered").get<bool>();
        ep.autostart_error = pointer.contains("autostart_error") &&
                                     pointer.at("autostart_error").is_string()
            ? trim(pointer.at("autostart_error").get<std::string>()) : "";
        return ep;
    }
    return std::nullopt;
}

// provider 参数不参与寻址: 对齐 Python deferred_note_path(), 注记恒取本工具指针目录;
// 形参保留仅为接口对称, 不被读取。
std::optional<contracts::WebJson> read_deferred_note(const std::string&, const std::string& override_dir) {
    // 对齐 Python agent.read_deferred_note: 注记钉在 gtm 指针目录(非 cpp)下; 缺/坏/非对象/
    // schema≠1 一律 nullopt, 不猜字段。
    const fs::path dir = !override_dir.empty() ? fs::path(override_dir)
                                              : fs::path(platform_data_home()) / kPythonPointerDir;
    const fs::path file = dir / "deferred.json";
    std::string text;
    if (!read_small_file(file.string(), text)) return std::nullopt;
    contracts::WebJson payload;
    try {
        payload = contracts::WebJson::parse(text);
    } catch (...) {
        return std::nullopt;
    }
    if (!payload.is_object()) return std::nullopt;
    if (!payload.contains("schema") || !payload.at("schema").is_number_integer() ||
        payload.at("schema").get<int>() != 1) return std::nullopt;
    return payload;
}

ToolBridgeCall make_tool_bridge_call(std::function<std::string()> provider_of, std::string override_dir) {
    return [provider_of = std::move(provider_of), override_dir = std::move(override_dir)](
               const std::string& method, const std::string& path, const contracts::WebJson& payload)
        -> contracts::HttpResponse {
        const std::string provider = provider_of ? provider_of() : std::string("traffic_monitor");
        const auto ep = discover_tool_endpoint(provider, override_dir);
        if (!ep) return contracts::HttpResponse{0, {}, "工具控制面指针缺失或未就绪", {}, {}};
        platform::HttpClient client(ep->base_url);
        std::map<std::string, std::string> headers{
            {"Authorization", "Bearer " + ep->token},
            {"Content-Type", "application/json"}};
        const std::string body = payload.is_null() ? std::string() : payload.dump();
        auto response = client.request(method, path, body, headers);
        if (response.body.size() > kMaxBridgeResponseBytes) {
            return contracts::HttpResponse{
                502, R"({"error":"工具响应体超限, 已拒绝转发"})", "工具响应体超限", {}, {}};
        }
        return response;
    };
}

}  // namespace auto_qb::app
