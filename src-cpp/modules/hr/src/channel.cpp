#include "auto_qb/hr/channel.hpp"

#include <httplib.h>

#include <algorithm>
#include <chrono>
#include <cctype>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <iomanip>
#include <sstream>
#include <stdexcept>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <bcrypt.h>
#else
#include <fcntl.h>
#include <sys/socket.h>
#include <unistd.h>
#endif

#include "auto_qb/hr/bencode.hpp"
#include "auto_qb/platform/fs.hpp"
#include "auto_qb/platform/logging.hpp"

namespace auto_qb::hr {
namespace {

std::string wall_now_iso() {
    const std::time_t t = std::time(nullptr);
    std::tm local{};
#ifdef _WIN32
    localtime_s(&local, &t);
#else
    localtime_r(&t, &local);
#endif
    std::ostringstream oss;
    oss << std::put_time(&local, "%Y-%m-%d");
    return oss.str();
}

double wall_epoch() {
    return static_cast<double>(std::chrono::duration_cast<std::chrono::seconds>(
        std::chrono::system_clock::now().time_since_epoch()).count());
}

double steady_epoch() {
    return std::chrono::duration<double>(
        std::chrono::steady_clock::now().time_since_epoch()).count();
}

std::string random_hex(std::size_t bytes) {
    std::string raw;
    raw.resize(bytes);
#ifdef _WIN32
    if (bytes > 0 && BCryptGenRandom(nullptr, reinterpret_cast<PUCHAR>(raw.data()),
                                     static_cast<ULONG>(raw.size()),
                                     BCRYPT_USE_SYSTEM_PREFERRED_RNG) != 0) {
        throw std::runtime_error("OS CSPRNG 失败, 拒绝生成 HR 凭据");
    }
#else
    int fd = ::open("/dev/urandom", O_RDONLY);
    if (fd < 0) throw std::runtime_error("无法打开 /dev/urandom, 拒绝生成 HR 凭据");
    std::size_t read_bytes = 0;
    while (read_bytes < bytes) {
        const ssize_t got = ::read(fd, raw.data() + read_bytes, bytes - read_bytes);
        if (got <= 0) {
            ::close(fd);
            throw std::runtime_error("读取 /dev/urandom 失败, 拒绝生成 HR 凭据");
        }
        read_bytes += static_cast<std::size_t>(got);
    }
    ::close(fd);
#endif
    static const char* digits = "0123456789abcdef";
    std::string out;
    out.reserve(bytes * 2);
    for (unsigned char b : raw) {
        out.push_back(digits[b >> 4]);
        out.push_back(digits[b & 0x0f]);
    }
    return out;
}

std::string trim_copy(const std::string& s) {
    std::size_t begin = 0;
    while (begin < s.size() && std::isspace(static_cast<unsigned char>(s[begin]))) ++begin;
    std::size_t end = s.size();
    while (end > begin && std::isspace(static_cast<unsigned char>(s[end - 1]))) --end;
    return s.substr(begin, end - begin);
}

std::string hex_to_bytes(const std::string& hex) {
    auto nibble = [](char c) -> unsigned char {
        if (c >= '0' && c <= '9') return static_cast<unsigned char>(c - '0');
        if (c >= 'a' && c <= 'f') return static_cast<unsigned char>(c - 'a' + 10);
        if (c >= 'A' && c <= 'F') return static_cast<unsigned char>(c - 'A' + 10);
        return 0;
    };
    std::string out;
    out.reserve(hex.size() / 2);
    for (std::size_t i = 0; i + 1 < hex.size(); i += 2) {
        out.push_back(static_cast<char>((nibble(hex[i]) << 4) | nibble(hex[i + 1])));
    }
    return out;
}

std::string hmac_sha256_hex(const std::string& secret, const std::string& message) {
    std::string key = secret;
    if (key.size() > 64) key = hex_to_bytes(sha256_hex(secret));
    key.resize(64, '\0');
    std::string inner(64, '\0'), outer(64, '\0');
    for (std::size_t i = 0; i < 64; ++i) {
        inner[i] = static_cast<char>(static_cast<unsigned char>(key[i]) ^ 0x36);
        outer[i] = static_cast<char>(static_cast<unsigned char>(key[i]) ^ 0x5c);
    }
    const std::string inner_digest = hex_to_bytes(sha256_hex(inner + message));
    return sha256_hex(outer + inner_digest);
}

std::string header_of(const std::map<std::string, std::string>& headers, const std::string& name) {
    std::string wanted = name;
    std::transform(wanted.begin(), wanted.end(), wanted.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    for (const auto& [key, value] : headers) {
        std::string lowered = key;
        std::transform(lowered.begin(), lowered.end(), lowered.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (lowered == wanted) return value;
    }
    return "";
}

std::map<std::string, std::string> lowercase_headers(const httplib::Headers& headers) {
    std::map<std::string, std::string> out;
    for (const auto& [raw_key, value] : headers) {
        std::string key = raw_key;
        std::transform(key.begin(), key.end(), key.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        out[key] = value;
    }
    return out;
}

std::string json_dump(const Json& value) {
    return value.dump(-1, ' ', false, Json::error_handler_t::replace);
}

HrChannelServer::RouteResult json_result(int status, const std::map<std::string, std::string>& cors,
                                         const Json& payload, const std::string& extra_header = "") {
    HrChannelServer::RouteResult out;
    out.status = status;
    out.headers = cors;
    if (!extra_header.empty()) out.headers["WWW-Authenticate"] = extra_header;
    out.body = json_dump(payload);
    return out;
}

}  // namespace

// ---- HrHttpServer: httplib 薄封装（端点每请求关闭连接，独占绑定不静默降级） ----

class HrHttpServer {
public:
    using Handler = std::function<void(const httplib::Request&, httplib::Response&)>;

    explicit HrHttpServer(std::string host, int port)
        : host_(std::move(host)), requested_port_(port) {}

    ~HrHttpServer() { stop(); }

    void add_route(const std::string& method, const std::string& pattern, Handler handler) {
        routes_.push_back({method, pattern, std::move(handler)});
    }

    bool start(std::string& error) {
        server_ = std::make_unique<httplib::Server>();
        // 独占绑定：禁止同机其它进程抢占已绑定端口(Windows SO_EXCLUSIVEADDRUSE / POSIX 不复用)。
        server_->set_socket_options([](socket_t sock) {
#ifdef _WIN32
            int exclusive = 1;
            ::setsockopt(sock, SOL_SOCKET, SO_EXCLUSIVEADDRUSE,
                         reinterpret_cast<const char*>(&exclusive), sizeof(exclusive));
#else
            int reuse = 0;
            ::setsockopt(sock, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse));
#endif
        });
        server_->set_payload_max_length(kMaxBodyBytes);
        server_->set_read_timeout(5, 0);
        server_->set_write_timeout(10, 0);
        server_->set_keep_alive_timeout(1);
        for (const auto& route : routes_) {
            if (route.method == "GET") server_->Get(route.pattern, route.handler);
            else if (route.method == "POST") server_->Post(route.pattern, route.handler);
            else if (route.method == "OPTIONS") server_->Options(route.pattern, route.handler);
        }
        int bound = -1;
        if (requested_port_ == 0) {
            bound = server_->bind_to_any_port(host_.c_str());
        } else if (server_->bind_to_port(host_.c_str(), requested_port_)) {
            bound = requested_port_;
        }
        if (bound <= 0) {
            error = "绑定失败 " + host_ + ":" + std::to_string(requested_port_);
            server_.reset();
            return false;
        }
        bound_port_ = bound;
        thread_ = std::thread([this] {
            server_->listen_after_bind();
            running_.store(false);
        });
        server_->wait_until_ready();
        if (!server_->is_running()) {
            error = "监听失败 " + host_ + ":" + std::to_string(bound);
            server_->stop();
            if (thread_.joinable()) thread_.join();
            server_.reset();
            running_.store(false);
            bound_port_ = 0;
            return false;
        }
        running_.store(true);
        return true;
    }

    void stop() {
        if (server_) server_->stop();
        if (thread_.joinable()) thread_.join();
        running_.store(false);
        server_.reset();
    }

    bool running() const { return running_.load(); }
    int port() const { return bound_port_.load(); }

private:
    struct Route {
        std::string method;
        std::string pattern;
        Handler handler;
    };
    std::string host_;
    int requested_port_ = 0;
    std::atomic<int> bound_port_{0};
    std::atomic<bool> running_{false};
    std::unique_ptr<httplib::Server> server_;
    std::thread thread_;
    std::vector<Route> routes_;
};

// ---- HrTaskQueue ----

Json HrChannelTask::to_json() const {
    Json out = {{"id", id}, {"kind", kind}, {"url", url}, {"site", site}};
    if (!scope.empty()) out["scope"] = scope;
    if (tid != 0) out["tid"] = tid;
    return out;
}

HrTaskQueue::HrTaskQueue(Clock clock) : clock_(std::move(clock)) {
    if (!clock_) clock_ = wall_epoch;
}

HrChannelTask HrTaskQueue::put(const std::string& site, const std::string& kind, const std::string& url,
                               const std::string& scope, int tid) {
    std::lock_guard<std::mutex> lock(mutex_);
    expire_locked();
    for (const auto& [id, entry] : outstanding_) {
        const auto& task = entry.first;
        if (task.site == site && task.kind == kind && task.url == url) return task;
    }
    HrChannelTask task;
    task.id = "t" + std::to_string(++seq_) + "-" + random_hex(8);
    task.kind = kind;
    task.url = url;
    task.site = site;
    task.scope = scope;
    task.tid = tid;
    outstanding_[task.id] = {task, 0.0};
    return task;
}

std::optional<HrChannelResult> HrTaskQueue::wait(const std::string& task_id, double timeout_s) {
    const double deadline = steady_epoch() + std::max(0.0, timeout_s);
    std::unique_lock<std::mutex> lock(mutex_);
    const std::uint64_t epoch = epoch_;
    while (true) {
        auto it = results_.find(task_id);
        if (it != results_.end()) {
            HrChannelResult out = it->second;
            results_.erase(it);
            return out;
        }
        if (!cancel_reason_.empty() || epoch_ != epoch) return std::nullopt;
        expire_locked();
        if (!outstanding_.count(task_id)) return std::nullopt;
        const double left = deadline - steady_epoch();
        if (left <= 0.0) {
            outstanding_.erase(task_id);
            return std::nullopt;
        }
        cv_.wait_for(lock, std::chrono::duration<double>(left));
    }
}

std::vector<HrChannelTask> HrTaskQueue::take_batch(int limit) {
    std::lock_guard<std::mutex> lock(mutex_);
    expire_locked();
    const double now = clock_();
    std::vector<HrChannelTask> out;
    for (auto& [id, entry] : outstanding_) {
        auto& [task, dispatched_at] = entry;
        if (dispatched_at > 0.0) continue;
        task.dispatched_at = now;
        dispatched_at = now;
        out.push_back(task);
        if (static_cast<int>(out.size()) >= std::max(1, limit)) break;
    }
    return out;
}

bool HrTaskQueue::submit(const HrChannelResult& result) {
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = outstanding_.find(result.task_id);
    if (it == outstanding_.end()) return false;
    const auto& [task, dispatched_at] = it->second;
    if (dispatched_at <= 0.0) return false;  // 未派发就回传：拒
    if (!result.url.empty() && HrUrlPolicy::host_of(result.url) != HrUrlPolicy::host_of(task.url)) return false;
    HrChannelResult accepted = result;
    accepted.received_at = clock_();
    if (accepted.url.empty()) accepted.url = task.url;
    outstanding_.erase(it);
    results_[accepted.task_id] = std::move(accepted);
    cv_.notify_all();
    return true;
}

void HrTaskQueue::cancel_all(const std::string& reason) {
    std::lock_guard<std::mutex> lock(mutex_);
    cancel_reason_ = reason.empty() ? "已停止" : reason;
    ++epoch_;
    outstanding_.clear();
    results_.clear();
    cv_.notify_all();
}

void HrTaskQueue::resume() {
    std::lock_guard<std::mutex> lock(mutex_);
    cancel_reason_.clear();
    ++epoch_;
    cv_.notify_all();
}

std::string HrTaskQueue::cancel_reason() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return cancel_reason_;
}

int HrTaskQueue::pending() {
    std::lock_guard<std::mutex> lock(mutex_);
    expire_locked();
    return static_cast<int>(outstanding_.size());
}

void HrTaskQueue::expire_locked() {
    const double now = clock_();
    for (auto it = outstanding_.begin(); it != outstanding_.end();) {
        if (it->second.second > 0.0 && now - it->second.second > kTaskTtlSeconds) it = outstanding_.erase(it);
        else ++it;
    }
    for (auto it = results_.begin(); it != results_.end();) {
        if (now - it->second.received_at > kTaskTtlSeconds) it = results_.erase(it);
        else ++it;
    }
}

// ---- HrUrlPolicy ----

std::string HrUrlPolicy::host_of(const std::string& url) {
    const auto pos = url.find("://");
    if (pos == std::string::npos) return "";
    const auto rest = url.substr(pos + 3);
    auto cut = rest.find_first_of("/?#");
    std::string authority = cut == std::string::npos ? rest : rest.substr(0, cut);
    const auto colon = authority.rfind(':');
    if (colon != std::string::npos && authority.find(']') == std::string::npos) {
        authority = authority.substr(0, colon);
    }
    std::transform(authority.begin(), authority.end(), authority.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return authority;
}

std::string HrUrlPolicy::path_of(const std::string& url) {
    const auto pos = url.find("://");
    if (pos == std::string::npos) return "";
    const auto rest = url.substr(pos + 3);
    const auto slash = rest.find('/');
    if (slash == std::string::npos) return "";
    auto end = rest.find_first_of("?#", slash);
    std::string path = end == std::string::npos ? rest.substr(slash) : rest.substr(slash, end - slash);
    return path.empty() ? "/" : path;
}

HrUrlPolicy::HrUrlPolicy(const std::map<std::string, contracts::HrSiteCheckConfigView>& sites) {
    for (const auto& [site, conf] : sites) {
        if (!conf.fetchable()) continue;
        const std::string host = host_of(conf.hr_page_url);
        if (host.empty()) continue;
        SiteRule rule;
        rule.host = host;
        rule.paths.insert(path_of(conf.hr_page_url));
        if (!conf.download_path.empty()) {
            const auto base = conf.hr_page_url;
            const auto scheme_end = base.find("://");
            std::string dl = conf.download_path;
            if (dl.find("://") == std::string::npos && scheme_end != std::string::npos) {
                const auto host_end = base.find('/', scheme_end + 3);
                std::string authority = host_end == std::string::npos
                                            ? base.substr(scheme_end + 3)
                                            : base.substr(scheme_end + 3, host_end - (scheme_end + 3));
                dl = base.substr(0, scheme_end + 3) + authority + dl;
            }
            rule.paths.insert(path_of(dl));
        }
        rules_[site] = std::move(rule);
    }
}

std::string HrUrlPolicy::site_of(const std::string& url) const {
    const std::string host = host_of(url);
    if (host.empty()) return "";
    for (const auto& [site, rule] : rules_) {
        if (rule.host == host) return site;
    }
    return "";
}

bool HrUrlPolicy::allows(const std::string& site, const std::string& url) const {
    const auto it = rules_.find(site);
    if (it == rules_.end()) return false;
    std::string scheme = url;
    const auto pos = scheme.find("://");
    if (pos == std::string::npos) return false;
    scheme = scheme.substr(0, pos);
    std::transform(scheme.begin(), scheme.end(), scheme.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    if (scheme != "http" && scheme != "https") return false;
    return it->second.host == host_of(url) && it->second.paths.count(path_of(url)) > 0;
}

std::string HrUrlPolicy::require(const std::string& url) const {
    const std::string site = site_of(url);
    if (site.empty() || !allows(site, url)) {
        throw std::runtime_error("URL 不在站点白名单内, 拒绝下发(SSRF 边界): " + url);
    }
    return site;
}

// ---- HrChannelFetcher ----

HrChannelFetcher::HrChannelFetcher(HrTaskQueue& queue, HrUrlPolicy policy, double request_timeout_s,
                                   ListeningFn listening, RequestFn on_request)
    : queue_(queue), policy_(std::move(policy)), request_timeout_s_(request_timeout_s),
      listening_(std::move(listening)), on_request_(std::move(on_request)) {}

HrFetchResponse HrChannelFetcher::fetch_text(const std::string& url) {
    std::string body;
    return fetch(url, "page", body);
}

HrFetchResponse HrChannelFetcher::fetch_bytes(const std::string& url, std::string& out_bytes) {
    return fetch(url, "torrent", out_bytes);
}

HrFetchResponse HrChannelFetcher::fetch(const std::string& url, const std::string& kind, std::string& out_body) {
    HrFetchResponse resp;
    if (!queue_.cancel_reason().empty()) {
        resp.stopped = true;
        resp.error = "取数通道已停止(" + queue_.cancel_reason() + "): " + url;
        return resp;
    }
    if (listening_ && !listening_()) {
        resp.channel_unavailable = true;
        resp.error = "HR 取数通道端点未在监听(本机端口未绑定): " + url;
        return resp;
    }
    std::string site;
    try {
        site = policy_.require(url);
    } catch (const std::exception& e) {
        resp.error = e.what();
        return resp;
    }
    std::string scope;
    int tid = 0;
    const auto qpos = url.find('?');
    if (qpos != std::string::npos) {
        std::istringstream query(url.substr(qpos + 1));
        std::string part;
        while (std::getline(query, part, '&')) {
            const auto eq = part.find('=');
            if (eq == std::string::npos) continue;
            const std::string key = part.substr(0, eq);
            const std::string value = part.substr(eq + 1);
            if (key == "hrtype" || key == "status") scope = value;
            else if (key == "id") {
                try { tid = std::stoi(value); } catch (...) {}
            }
        }
    }
    if (on_request_ && !on_request_()) {
        resp.budget_limited = true;
        resp.error = "本波请求预算已用尽(间隔/日额/Retry-After/时间窗), 不派发: " + url;
        return resp;
    }
    const HrChannelTask task = queue_.put(site, kind, url, scope, tid);
    ++requests_;
    const auto result = queue_.wait(task.id, request_timeout_s_);
    if (!result.has_value()) {
        const std::string reason = queue_.cancel_reason();
        if (!reason.empty()) {
            resp.stopped = true;
            resp.error = "取数通道已停止(" + reason + "), 本轮放弃: " + url;
        } else {
            resp.channel_unavailable = true;
            resp.error = "等待浏览器扩展取数超时(" + std::to_string(static_cast<int>(request_timeout_s_)) +
                         "s): " + url;
        }
        return resp;
    }
    resp.status = result->status;
    resp.retry_after = result->retry_after;
    if (result->kind == "login-page") {
        // 页面命中登录页：人工登录才会恢复，本轮让位且不推进档位失败计数、不覆盖既有波证据。
        // .torrent 拿回登录页则按页级失败处理。
        if (kind == "page") {
            resp.login_expired = true;
            resp.error = "扩展取到登录页而非内容(登录态失效, 需人工处理): " + url;
            return resp;
        }
        resp.error = "扩展取到登录页而非内容: " + url;
        return resp;
    }
    if (result->kind == "ext-quota") {
        resp.channel_unavailable = true;
        resp.error = "扩展侧硬上限挡下取数: " + (result->error.empty() ? url : result->error);
        return resp;
    }
    if (result->kind == "no-permission" || result->kind == "network") {
        resp.channel_unavailable = true;
        resp.error = std::string(result->kind == "no-permission" ? "扩展未授权该站点, 取数未发起" :
                                                                  "扩展到站点的网络请求失败") +
                     ": " + (result->error.empty() ? url : result->error);
        return resp;
    }
    if (!result->ok) {
        resp.error = "扩展取数失败: " + (result->error.empty() ? ("HTTP " + std::to_string(result->status))
                                                               : result->error);
        return resp;
    }
    if (result->body.empty()) {
        resp.error = "扩展回传内容为空: " + url;
        return resp;
    }
    resp.ok = true;
    resp.text = result->body;
    out_body = result->body;
    return resp;
}

// ---- token / pairing / 边界 ----

std::string hr_token_path(const std::string& data_dir) {
    return (std::filesystem::path(data_dir) / "hr.token").string();
}

std::string hr_pairing_path(const std::string& data_dir) {
    return (std::filesystem::path(data_dir) / "hr.pairing").string();
}

static std::string resolve_or_create_secret(const std::string& configured, const std::string& path) {
    if (!configured.empty()) return configured;
    if (platform::file_exists(path)) {
        const std::string existing = trim_copy(platform::read_text_file(path));
        if (!existing.empty()) return existing;
    }
    platform::ensure_parent_directory(path);
    const std::string generated = random_hex(32);
    platform::atomic_write_file(path, generated);
    return generated;
}

std::string resolve_hr_token(const std::string& configured, const std::string& data_dir) {
    return resolve_or_create_secret(configured, hr_token_path(data_dir));
}

std::string resolve_hr_pairing_secret(const std::string& data_dir) {
    return resolve_or_create_secret("", hr_pairing_path(data_dir));
}

std::string pairing_display_code(const std::string& secret) {
    const std::string digest = hex_to_bytes(hmac_sha256_hex(secret, "display"));
    std::uint64_t value = 0;
    for (std::size_t i = 0; i < std::min<std::size_t>(8, digest.size()); ++i) {
        value = (value << 8) | static_cast<unsigned char>(digest[i]);
    }
    std::ostringstream oss;
    oss << std::setw(6) << std::setfill('0') << (value % 1000000ULL);
    return oss.str();
}

std::string pairing_credential(const std::string& secret) {
    return hmac_sha256_hex(secret, "cred");
}

bool pairing_needed(const std::string& mode, const std::string& host) {
    if (mode == "on") return true;
    if (mode == "off") return false;
    return host != "127.0.0.1" && host != "localhost" && host != "::1";
}

bool origin_allowed(const std::string& origin, const std::string& extension_id) {
    if (origin.empty()) return true;
    if (origin.rfind(kExtensionOriginPrefix, 0) != 0) return false;
    if (extension_id.empty()) return true;
    return origin == std::string(kExtensionOriginPrefix) + extension_id;
}

bool constant_time_equal(const std::string& lhs, const std::string& rhs) {
    volatile unsigned char diff = static_cast<unsigned char>(lhs.size() ^ rhs.size());
    const std::size_t n = std::max(lhs.size(), rhs.size());
    for (std::size_t i = 0; i < n; ++i) {
        const unsigned char a = i < lhs.size() ? static_cast<unsigned char>(lhs[i]) : 0;
        const unsigned char b = i < rhs.size() ? static_cast<unsigned char>(rhs[i]) : 0;
        diff |= static_cast<unsigned char>(a ^ b);
    }
    return diff == 0;
}

bool decode_base64(const std::string& input, std::string& output) {
    static const std::string table =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    output.clear();
    if (input.size() % 4 != 0) return false;
    int accumulator = 0;
    int bits = 0;
    for (std::size_t i = 0; i < input.size(); ++i) {
        const char c = input[i];
        if (c == '=') {
            if (i + 1 < input.size() && input[i + 1] != '=') return false;
            break;
        }
        const std::size_t idx = table.find(c);
        if (idx == std::string::npos) return false;
        accumulator = (accumulator << 6) | static_cast<int>(idx);
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            output.push_back(static_cast<char>((accumulator >> bits) & 0xff));
        }
    }
    return true;
}

std::string encode_base64(const std::string& input) {
    static const char* table =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string out;
    out.reserve(((input.size() + 2) / 3) * 4);
    for (std::size_t i = 0; i < input.size(); i += 3) {
        const unsigned int a = static_cast<unsigned char>(input[i]);
        const unsigned int b = i + 1 < input.size() ? static_cast<unsigned char>(input[i + 1]) : 0;
        const unsigned int c = i + 2 < input.size() ? static_cast<unsigned char>(input[i + 2]) : 0;
        const unsigned int triple = (a << 16) | (b << 8) | c;
        out.push_back(table[(triple >> 18) & 0x3f]);
        out.push_back(table[(triple >> 12) & 0x3f]);
        out.push_back(i + 1 < input.size() ? table[(triple >> 6) & 0x3f] : '=');
        out.push_back(i + 2 < input.size() ? table[triple & 0x3f] : '=');
    }
    return out;
}

Json HrChannelStatus::to_json() const {
    Json origins = Json::array();
    for (const auto& o : extensions_seen) origins.push_back(o);
    return {{"enabled", enabled},
            {"listening", listening},
            {"port", port},
            {"endpoint", endpoint},
            {"token_source", token_source},
            {"last_contact_ts", last_contact_ts},
            {"silent_for", last_contact_ts > 0.0 ? std::max(0.0, wall_epoch() - last_contact_ts) : 0.0},
            {"pending", pending},
            {"extensions_seen", std::move(origins)},
            {"rejected_contacts", rejected_contacts},
            {"last_rejected_ts", last_rejected_ts},
            {"note", note}};
}

// ---- HrChannelServer ----

HrChannelServer::HrChannelServer(HrTaskQueue& queue, Options options)
    : queue_(queue), options_(std::move(options)) {}

HrChannelServer::~HrChannelServer() { stop(); }

bool HrChannelServer::start(std::string& error) {
    if (running_.load()) return true;
    if (options_.token.empty()) {
        error = "HR 取数通道 token 为空, 拒绝监听";
        return false;
    }
    http_ = std::make_unique<HrHttpServer>(options_.host, options_.port);
    auto route_fn = [this](const httplib::Request& req, httplib::Response& res) {
        HrChannelServer::RouteResult result;
        try {
            result = route(req.method, req.path, lowercase_headers(req.headers), req.body);
        } catch (const std::exception& e) {
            platform::log_error(std::string("HR 取数通道 | 请求处理异常: ") + e.what());
            result = json_result(500, {}, {{"error", "internal server error"}});
        } catch (...) {
            platform::log_error("HR 取数通道 | 请求处理未知异常");
            result = json_result(500, {}, {{"error", "internal server error"}});
        }
        res.status = result.status;
        for (const auto& [key, value] : result.headers) res.set_header(key, value);
        res.set_header("Content-Type", "application/json; charset=utf-8");
        res.set_header("Connection", "close");
        res.body = result.body;
    };
    http_->add_route("GET", kApiTasks, route_fn);
    http_->add_route("GET", kApiSites, route_fn);
    http_->add_route("POST", kApiResult, route_fn);
    http_->add_route("POST", kApiRefresh, route_fn);
    http_->add_route("OPTIONS", ".*", route_fn);
    if (!http_->start(error)) {
        http_.reset();
        return false;
    }
    bound_port_.store(http_->port());
    running_.store(true);
    platform::log_info("HR 取数通道端点已启动: http://" + options_.host + ":" +
                       std::to_string(bound_port_.load()) + " (需 token 鉴权)");
    return true;
}

void HrChannelServer::stop() {
    if (http_) http_->stop();
    running_.store(false);
    bound_port_.store(0);
}

bool HrChannelServer::running() const { return running_.load(); }
int HrChannelServer::port() const { return bound_port_.load(); }

HrChannelStatus HrChannelServer::status() const {
    HrChannelStatus out;
    out.enabled = true;
    out.listening = running_.load();
    out.port = bound_port_.load();
    out.endpoint = "http://" + options_.host + ":" + std::to_string(out.port) + kApiTasks;
    out.token_source = !out.listening ? "none" : (options_.config_token ? "config" : "file");
    out.pending = const_cast<HrTaskQueue&>(queue_).pending();
    std::lock_guard<std::mutex> lock(state_mutex_);
    out.last_contact_ts = last_contact_ts_;
    out.extensions_seen.assign(origins_.begin(), origins_.end());
    out.rejected_contacts = rejected_contacts_;
    out.last_rejected_ts = last_rejected_ts_;
    out.note = out.listening ? "端点监听中" : "端点未在监听";
    return out;
}

void HrChannelServer::note_contact(const std::string& origin) {
    std::lock_guard<std::mutex> lock(state_mutex_);
    last_contact_ts_ = wall_epoch();
    if (!origin.empty()) origins_.insert(origin);
}

void HrChannelServer::note_rejected(const std::string& kind, const std::string& detail) {
    std::lock_guard<std::mutex> lock(state_mutex_);
    const double now = wall_epoch();
    ++rejected_contacts_;
    last_rejected_ts_ = now;
    // 只记状态变化或长间隔拒绝，避免探测流量灌满 ErrorEventRing/通知。
    if (kind == "pairing" && last_pairing_source_ == detail &&
        now - last_pairing_fail_ts_ < 60.0) {
        return;
    }
    if (kind == "pairing") {
        last_pairing_source_ = detail;
        last_pairing_fail_ts_ = now;
    }
    if (last_log_kind_ == kind && now - last_log_ts_ < 60.0) return;
    last_log_kind_ = kind;
    last_log_ts_ = now;
    platform::log_warn("HR 取数通道 | " + kind + " 被拒: " + detail);
}

HrChannelServer::RouteResult HrChannelServer::route(
    const std::string& method, const std::string& path,
    const std::map<std::string, std::string>& headers, const std::string& body) {
    const std::string origin = header_of(headers, kOriginHeader);
    if (!origin_allowed(origin, options_.extension_id)) {
        note_rejected("origin", "拒绝非白名单 origin: " + (origin.empty() ? "(空)" : origin));
        return json_result(403, {}, {{"error", "origin not allowed"}});
    }
    std::map<std::string, std::string> cors;
    if (!origin.empty()) {
        cors["Access-Control-Allow-Origin"] = origin;
        cors["Vary"] = "Origin";
    }
    const auto qpos = path.find('?');
    const std::string route_path = qpos == std::string::npos ? path : path.substr(0, qpos);
    if (method == "OPTIONS") {
        cors["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS";
        cors["Access-Control-Allow-Headers"] = "X-Hr-Token, Content-Type";
        cors["Access-Control-Max-Age"] = "600";
        return {204, cors, ""};
    }
    if (!constant_time_equal(header_of(headers, kTokenHeader), options_.token)) {
        note_rejected("token", "鉴权失败(" + method + " " + route_path + "), 已拒绝");
        return json_result(401, cors, {{"error", "unauthorized"}}, "X-Hr-Token");
    }
    note_contact(origin);
    if (method == "GET" && route_path == kApiTasks) return tasks_response(cors);
    if (method == "GET" && route_path == kApiSites) return sites_response(cors);
    if (method == "POST" && route_path == kApiResult) return result_response(body, cors);
    if (method == "POST" && route_path == kApiRefresh) return refresh_response(cors);
    return json_result(404, cors, {{"error", "not found"}});
}

HrChannelServer::RouteResult HrChannelServer::tasks_response(
    const std::map<std::string, std::string>& cors) const {
    Json tasks = Json::array();
    for (const auto& task : queue_.take_batch()) tasks.push_back(task.to_json());
    return json_result(200, cors, {{"tasks", std::move(tasks)},
                                   {"next_poll_s", options_.poll_hint_s},
                                   {"server_time", wall_epoch()}});
}

HrChannelServer::RouteResult HrChannelServer::sites_response(
    const std::map<std::string, std::string>& cors) const {
    Json sites = Json::array();
    std::string error;
    if (options_.sites_fn) {
        try {
            for (const auto& [site, origin] : options_.sites_fn()) {
                if (!site.empty() && !origin.empty()) sites.push_back({{"site", site}, {"origin", origin}});
            }
        } catch (const std::exception& e) {
            error = std::string("站点清单生成失败: ") + e.what();
            platform::log_error("HR 取数通道 | " + error);
        }
    }
    return json_result(200, cors, {{"sites", std::move(sites)},
                                   {"error", error},
                                   {"server_time", wall_epoch()}});
}

HrChannelServer::RouteResult HrChannelServer::result_response(
    const std::string& body, const std::map<std::string, std::string>& cors) {
    if (body.size() > kMaxBodyBytes) return json_result(413, cors, {{"error", "body too large"}});
    Json payload;
    try {
        payload = Json::parse(body);
    } catch (const std::exception& e) {
        return json_result(400, cors, {{"error", std::string("请求体不是合法 JSON: ") + e.what()}});
    }
    std::vector<Json> items;
    if (payload.is_array()) {
        for (const auto& item : payload) items.push_back(item);
    } else if (payload.is_object() && payload.contains("results")) {
        if (!payload.at("results").is_array()) {
            return json_result(400, cors, {{"error", "results 必须是数组"}});
        }
        for (const auto& item : payload.at("results")) items.push_back(item);
    } else {
        items.push_back(payload);
    }
    int accepted = 0, rejected = 0;
    for (const auto& item : items) {
        try {
            HrChannelResult r;
            auto str_field = [&](const std::string& key, std::string& out) -> bool {
                if (!item.contains(key)) return true;
                if (!item.at(key).is_string()) return false;
                out = item.at(key).get<std::string>();
                return true;
            };
            auto num_field = [&](const std::string& key, double& out) -> bool {
                if (!item.contains(key)) return true;
                if (!item.at(key).is_number()) return false;
                out = item.at(key).get<double>();
                return true;
            };
            if (!item.is_object() || !item.contains("id") || !item.at("id").is_string() ||
                trim_copy(item.at("id").get<std::string>()).empty()) {
                ++rejected;
                continue;
            }
            r.task_id = trim_copy(item.at("id").get<std::string>());
            if (item.contains("ok") && !item.at("ok").is_boolean()) { ++rejected; continue; }
            if (item.contains("status") && !item.at("status").is_number()) { ++rejected; continue; }
            r.ok = item.value("ok", false);
            r.status = item.value("status", 0);
            if (!str_field("url", r.url) || !str_field("error", r.error) ||
                !str_field("kind", r.kind) || !num_field("retry_after", r.retry_after)) {
                ++rejected;
                continue;
            }
            if (item.contains("body_b64")) {
                if (!item.at("body_b64").is_string() ||
                    !decode_base64(item.at("body_b64").get<std::string>(), r.body)) {
                    ++rejected;
                    continue;
                }
            } else if (item.contains("text")) {
                if (!item.at("text").is_string()) {
                    ++rejected;
                    continue;
                }
                r.body = item.at("text").get<std::string>();
            } else if (r.ok) {
                ++rejected;
                continue;
            }
            if (queue_.submit(r)) ++accepted;
            else ++rejected;
        } catch (const std::exception&) {
            ++rejected;
        }
    }
    if (accepted == 0) {
        return json_result(400, cors, {{"accepted", 0}, {"rejected", rejected}, {"error", "no matching task"}});
    }
    return json_result(200, cors, {{"accepted", accepted}, {"rejected", rejected}});
}

HrChannelServer::RouteResult HrChannelServer::refresh_response(
    const std::map<std::string, std::string>& cors) {
    if (!options_.force_fn) return json_result(404, cors, {{"error", "refresh not available"}});
    try {
        const auto requested = options_.force_fn({});
        Json arr = Json::array();
        for (const auto& s : requested) arr.push_back(s);
        return json_result(200, cors, {{"requested", std::move(arr)},
                                       {"note", "已受理, 取数由取数线程执行"}});
    } catch (const std::exception& e) {
        return json_result(200, cors, {{"requested", Json::array()},
                                       {"error", std::string("受理失败: ") + e.what()}});
    }
}

// ---- HrDiscoveryServer ----

HrDiscoveryServer::HrDiscoveryServer(Options options) : options_(std::move(options)) {}

HrDiscoveryServer::~HrDiscoveryServer() { stop(); }

std::filesystem::path HrDiscoveryServer::registry_dir() const {
    if (!options_.registry_dir.empty()) return options_.registry_dir;
#ifdef _WIN32
    const char* local = std::getenv("LOCALAPPDATA");
    std::filesystem::path base = local && *local ? std::filesystem::path(local)
                                                 : std::filesystem::path(std::getenv("USERPROFILE") ? std::getenv("USERPROFILE") : ".") / "AppData" / "Local";
#else
    const char* xdg = std::getenv("XDG_DATA_HOME");
    std::filesystem::path base = xdg && *xdg ? std::filesystem::path(xdg)
                                             : std::filesystem::path(std::getenv("HOME") ? std::getenv("HOME") : ".") / ".local" / "share";
#endif
    return base / "auto-qb-hr";
}

std::filesystem::path HrDiscoveryServer::registry_path() const {
    return registry_dir() / (options_.instance_id + ".json");
}

std::string hr_registry_entry_id(const std::string& data_dir) {
    return auto_qb::hr::sha1_hex(data_dir).substr(0, 12);
}

std::string hr_writer_id() {
    return "cpp-" + random_hex(8);
}

bool HrDiscoveryServer::start(std::string& error) {
    if (running_.load()) return true;
    heartbeat();  // 先落本实例心跳，保证首个发现请求即能看到自己
    http_ = std::make_unique<HrHttpServer>(options_.host, options_.port);
    auto route_fn = [this](const httplib::Request& req, httplib::Response& res) {
        HrDiscoveryServer::RouteResult result;
        try {
            result = route(req.method, req.path, lowercase_headers(req.headers), req.body,
                           req.remote_addr);
        } catch (const std::exception& e) {
            platform::log_error(std::string("HR 发现端点 | 请求处理异常: ") + e.what());
            result = json_result(500, {}, {{"error", "internal server error"}});
        } catch (...) {
            platform::log_error("HR 发现端点 | 请求处理未知异常");
            result = json_result(500, {}, {{"error", "internal server error"}});
        }
        res.status = result.status;
        for (const auto& [key, value] : result.headers) res.set_header(key, value);
        res.set_header("Content-Type", "application/json; charset=utf-8");
        res.set_header("Connection", "close");
        res.body = result.body;
    };
    http_->add_route("GET", kApiDiscover, route_fn);
    http_->add_route("OPTIONS", ".*", route_fn);
    if (!http_->start(error)) {
        http_.reset();
        return false;
    }
    bound_port_.store(http_->port());
    running_.store(true);
    heartbeat_thread_ = std::thread([this] {
        std::unique_lock<std::mutex> lock(state_mutex_);
        while (!heartbeat_cv_.wait_for(lock, std::chrono::seconds(30), [this] { return !running_.load(); })) {
            lock.unlock();
            heartbeat();
            lock.lock();
        }
    });
    platform::log_info("HR 发现端点已启动: " + std::string(kApiDiscover) + " @ http://" +
                       options_.host + ":" + std::to_string(bound_port_.load()));
    return true;
}

void HrDiscoveryServer::stop() {
    {
        std::lock_guard<std::mutex> lock(state_mutex_);
        running_.store(false);
    }
    heartbeat_cv_.notify_all();
    if (heartbeat_thread_.joinable()) heartbeat_thread_.join();
    if (http_) http_->stop();
    bound_port_.store(0);
}

bool HrDiscoveryServer::running() const { return running_.load(); }
int HrDiscoveryServer::port() const { return bound_port_.load(); }

std::vector<Json> HrDiscoveryServer::alive_instances() const {
    const std::filesystem::path dir = registry_dir();
    std::error_code ec;
    if (!std::filesystem::exists(dir, ec)) return {};
    const double now = wall_epoch();
    std::vector<Json> out;
    for (const auto& entry : std::filesystem::directory_iterator(dir, ec)) {
        if (ec) break;
        if (!entry.is_regular_file() || entry.path().extension() != ".json") continue;
        try {
            const Json doc = Json::parse(platform::read_text_file(entry.path()));
            if (!doc.is_array()) continue;
            for (const auto& item : doc) {
                if (!item.is_object()) continue;
                if (!item.contains("ts") || !item.at("ts").is_number() ||
                    !item.contains("endpoint") || !item.at("endpoint").is_string() ||
                    !item.contains("token") || !item.at("token").is_string()) continue;
                const double ts = item.at("ts").get<double>();
                const std::string ep = item.at("endpoint").get<std::string>();
                const std::string token = item.at("token").get<std::string>();
                if (now - ts > kInstanceTtlSeconds || ep.empty() || token.empty()) continue;
                out.push_back({{"id", item.contains("id") && item.at("id").is_string()
                                        ? item.at("id").get<std::string>() : ""},
                               {"name", item.contains("name") && item.at("name").is_string()
                                        ? item.at("name").get<std::string>() : ""},
                               {"endpoint", ep},
                               {"token", token}});
            }
        } catch (const std::exception& e) {
            platform::log_warn("HR 发现端点 | 读取实例注册表失败: " + std::string(e.what()));
        }
    }
    return out;
}

void HrDiscoveryServer::heartbeat() {
    if (options_.instance_id.empty() || options_.endpoint.empty()) return;
    const auto path = registry_path();
    Json entries = Json::array();
    entries.push_back({{"id", options_.instance_id},
                       {"name", options_.instance_name},
                       {"endpoint", options_.endpoint},
                       {"token", options_.token},
                       {"ts", wall_epoch()}});
    try {
        platform::ensure_parent_directory(path);
        platform::atomic_write_file(path, json_dump(entries));
    } catch (const std::exception& e) {
        platform::log_warn("HR 发现端点 | 写入实例注册表失败: " + std::string(e.what()));
    }
}

bool HrDiscoveryServer::pairing_ok(const std::string& given) const {
    if (options_.pairing_secret.empty()) return false;
    return constant_time_equal(given, pairing_display_code(options_.pairing_secret)) ||
           constant_time_equal(given, pairing_credential(options_.pairing_secret));
}

void HrDiscoveryServer::note_rejected(const std::string& kind, const std::string& detail) {
    std::lock_guard<std::mutex> lock(state_mutex_);
    const double now = wall_epoch();
    ++rejected_contacts_;
    last_rejected_ts_ = now;
    // 配对码 6 位，按来源窗口抑制重复失败日志，防暴力试码灌日志/通知。
    if (kind == "pairing" && last_pairing_source_ == detail &&
        now - last_pairing_fail_ts_ < 60.0) {
        return;
    }
    if (kind == "pairing") {
        last_pairing_source_ = detail;
        last_pairing_fail_ts_ = now;
    }
    if (last_log_kind_ == kind && now - last_log_ts_ < 60.0) return;
    last_log_kind_ = kind;
    last_log_ts_ = now;
    platform::log_warn("HR 发现端点 | " + kind + " 被拒: " + detail);
}

HrDiscoveryServer::RouteResult HrDiscoveryServer::route(
    const std::string& method, const std::string& path,
    const std::map<std::string, std::string>& headers, const std::string&, const std::string& source) {
    const std::string origin = header_of(headers, kOriginHeader);
    if (!origin_allowed(origin, options_.extension_id)) {
        note_rejected("origin", "拒绝非白名单 origin: " + (origin.empty() ? "(空)" : origin));
        return json_result(403, {}, {{"error", "origin not allowed"}});
    }
    std::map<std::string, std::string> cors;
    if (!origin.empty()) {
        cors["Access-Control-Allow-Origin"] = origin;
        cors["Vary"] = "Origin";
    }
    const auto qpos = path.find('?');
    const std::string route_path = qpos == std::string::npos ? path : path.substr(0, qpos);
    if (method == "OPTIONS") {
        cors["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS";
        cors["Access-Control-Allow-Headers"] = "X-Hr-Pairing, Content-Type";
        cors["Access-Control-Max-Age"] = "600";
        return {204, cors, ""};
    }
    if (pairing_needed(options_.pairing, options_.host)) {
        const std::string given = trim_copy(header_of(headers, kPairingHeader));
        const double now = wall_epoch();
        // 每来源 60s 滑动窗口限速(对齐 Python PAIRING_FAIL_LIMIT_PER_MIN)：6 位展示码
        // 空间小，不设试码上限可被同源高速爆破后换取全部实例 token。
        auto bump_fail = [&](int& count, double& window_start) {
            if (now - window_start > 60.0) {
                count = 0;
                window_start = now;
            }
            ++count;
        };
        {
            std::lock_guard<std::mutex> lock(state_mutex_);
            auto& [count, window_start] = pairing_fails_[source];
            if (now - window_start > 60.0) {
                count = 0;
                window_start = now;
            }
            if (count >= 5) {
                ++rejected_contacts_;
                last_rejected_ts_ = now;
                if (!pairing_flood_warned_) {
                    pairing_flood_warned_ = true;
                    platform::log_warn("HR 发现端点 | pairing-flood: 来源 " + source +
                                       " 60s 内配对失败超限, 已限速(一次性告警)");
                }
                return json_result(401, cors, {{"error", "pairing_rate_limited"}});
            }
        }
        if (given.empty()) {
            {
                std::lock_guard<std::mutex> lock(state_mutex_);
                bump_fail(pairing_fails_[source].first, pairing_fails_[source].second);
            }
            note_rejected("pairing", "缺配对码(来源 " + source + ")");
            return json_result(401, cors, {{"error", "pairing_required"}});
        }
        if (!pairing_ok(given)) {
            {
                std::lock_guard<std::mutex> lock(state_mutex_);
                bump_fail(pairing_fails_[source].first, pairing_fails_[source].second);
            }
            note_rejected("pairing", "配对码不符(来源 " + source + ")");
            return json_result(401, cors, {{"error", "pairing_invalid"}});
        }
        {
            std::lock_guard<std::mutex> lock(state_mutex_);
            pairing_fails_.erase(source);
            pairing_flood_warned_ = false;
        }
    }
    if (method != "GET" || route_path != kApiDiscover) {
        return json_result(404, cors, {{"error", "not found"}});
    }
    cors["Cache-Control"] = "no-store";
    Json instances = Json::array();
    for (const auto& entry : alive_instances()) instances.push_back(entry);
    return json_result(200, cors, {{"instances", std::move(instances)}, {"server_time", wall_epoch()}});
}

}  // namespace auto_qb::hr
