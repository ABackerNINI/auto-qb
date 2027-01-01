#pragma once

#include <atomic>
#include <condition_variable>
#include <cstddef>
#include <filesystem>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/hr/wave.hpp"
#include "auto_qb/platform/yaml.hpp"

namespace auto_qb::hr {

constexpr const char* kApiTasks = "/api/hr/tasks";
constexpr const char* kApiResult = "/api/hr/result";
constexpr const char* kApiSites = "/api/hr/sites";
constexpr const char* kApiRefresh = "/api/hr/refresh";
constexpr const char* kApiDiscover = "/api/hr/discover";
constexpr const char* kTokenHeader = "X-Hr-Token";
constexpr const char* kPairingHeader = "X-Hr-Pairing";
constexpr const char* kOriginHeader = "Origin";
constexpr const char* kExtensionOriginPrefix = "chrome-extension://";
constexpr int kMaxBatch = 16;
constexpr std::size_t kMaxBodyBytes = 12 * 1024 * 1024;
constexpr double kDefaultPollHint = 60.0;
constexpr double kTaskTtlSeconds = 240.0;
constexpr double kInstanceTtlSeconds = 120.0;

using platform::Json;

struct HrChannelTask {
    std::string id;
    std::string kind;  // "page" | "torrent"
    std::string url;
    std::string site;
    std::string scope;
    int tid = 0;
    double dispatched_at = 0.0;

    Json to_json() const;
};

struct HrChannelResult {
    std::string task_id;
    bool ok = false;
    int status = 0;
    std::string url;
    std::string body;  // 原始字节（HTML 或 .torrent）
    std::string error;
    std::string kind;  // "" | "ext-quota" | "login-page" | "no-permission" | "network"
    double retry_after = 0.0;
    double received_at = 0.0;
};

// 端点线程与取数线程之间的唯一交接面：仅内存表 + 一把条件变量，零文件/网络 I/O。
// 只接受确实派发过且未过期的任务 id；回传带 URL 时域名必须与任务一致。
class HrTaskQueue {
public:
    using Clock = std::function<double()>;

    explicit HrTaskQueue(Clock clock = {});

    HrChannelTask put(const std::string& site, const std::string& kind, const std::string& url,
                      const std::string& scope = "", int tid = 0);
    std::optional<HrChannelResult> wait(const std::string& task_id, double timeout_s);
    std::vector<HrChannelTask> take_batch(int limit = kMaxBatch);
    bool submit(const HrChannelResult& result);
    void cancel_all(const std::string& reason = "已停止");
    void resume();
    std::string cancel_reason() const;
    int pending();

private:
    void expire_locked();

    Clock clock_;
    mutable std::mutex mutex_;
    std::condition_variable cv_;
    std::map<std::string, std::pair<HrChannelTask, double>> outstanding_;
    std::map<std::string, HrChannelResult> results_;
    std::string cancel_reason_;
    std::uint64_t epoch_ = 0;
    std::uint64_t seq_ = 0;
};

// URL 白名单（SSRF 边界）：后端不直连站点，扩展带登录态取数；下发的 URL 只能来自站点档案。
class HrUrlPolicy {
public:
    explicit HrUrlPolicy(const std::map<std::string, contracts::HrSiteCheckConfigView>& sites);

    std::string site_of(const std::string& url) const;
    bool allows(const std::string& site, const std::string& url) const;
    std::string require(const std::string& url) const;

    static std::string host_of(const std::string& url);
    static std::string path_of(const std::string& url);

private:
    struct SiteRule {
        std::string host;
        std::set<std::string> paths;
    };
    std::map<std::string, SiteRule> rules_;
};

// HrFetcherPort 的生产实现：把 URL 请求派发为扩展任务，阻塞等回传（有上限）。
class HrChannelFetcher final : public HrFetcherPort {
public:
    using ListeningFn = std::function<bool()>;
    using RequestFn = std::function<bool()>;  // 返回 false = 本波预算受限，不派发

    HrChannelFetcher(HrTaskQueue& queue, HrUrlPolicy policy, double request_timeout_s = 180.0,
                     ListeningFn listening = {}, RequestFn on_request = {});

    HrFetchResponse fetch_text(const std::string& url) override;
    HrFetchResponse fetch_bytes(const std::string& url, std::string& out_bytes);
    int requests() const { return requests_.load(); }

    void set_listening_fn(ListeningFn fn) { listening_ = std::move(fn); }
    void set_on_request(RequestFn fn) { on_request_ = std::move(fn); }

private:
    HrFetchResponse fetch(const std::string& url, const std::string& kind, std::string& out_body);

    HrTaskQueue& queue_;
    HrUrlPolicy policy_;
    double request_timeout_s_;
    ListeningFn listening_;
    RequestFn on_request_;
    std::atomic<int> requests_{0};
};

std::string hr_token_path(const std::string& data_dir);
std::string hr_pairing_path(const std::string& data_dir);
std::string resolve_hr_token(const std::string& configured, const std::string& data_dir);
std::string resolve_hr_pairing_secret(const std::string& data_dir);
std::string hr_registry_entry_id(const std::string& data_dir);
std::string hr_writer_id();
std::string pairing_display_code(const std::string& secret);
std::string pairing_credential(const std::string& secret);
bool pairing_needed(const std::string& mode, const std::string& host);
bool origin_allowed(const std::string& origin, const std::string& extension_id = "");
bool constant_time_equal(const std::string& lhs, const std::string& rhs);
bool decode_base64(const std::string& input, std::string& output);
std::string encode_base64(const std::string& input);

struct HrChannelStatus {
    bool enabled = false;
    bool listening = false;
    int port = 0;
    std::string endpoint;
    std::string token_source = "none";  // none | config | file
    double last_contact_ts = 0.0;
    int pending = 0;
    std::vector<std::string> extensions_seen;
    int rejected_contacts = 0;
    double last_rejected_ts = 0.0;
    std::string note;

    Json to_json() const;
};

// 扩展 ⇄ 后端数据端点（GET /api/hr/tasks、GET /api/hr/sites、POST /api/hr/result、POST /api/hr/refresh）。
// 端点线程只入队与置一次性 force 旗标，不碰站点文件 / state_file / 任务队列结构。
class HrChannelServer {
public:
    struct Options {
        std::string host = "127.0.0.1";
        int port = 0;
        std::string token;
        std::string extension_id;
        std::string data_dir;
        bool config_token = false;  // token 来自配置(true) 或文件(false)
        double poll_hint_s = kDefaultPollHint;
        std::function<std::vector<std::pair<std::string, std::string>>()> sites_fn;
        std::function<std::vector<std::string>(const std::vector<std::string>&)> force_fn;
    };
    struct RouteResult {
        int status = 200;
        std::map<std::string, std::string> headers;
        std::string body;
    };

    HrChannelServer(HrTaskQueue& queue, Options options);
    ~HrChannelServer();

    HrChannelServer(const HrChannelServer&) = delete;
    HrChannelServer& operator=(const HrChannelServer&) = delete;

    bool start(std::string& error);
    void stop();
    bool running() const;
    int port() const;
    HrChannelStatus status() const;
    RouteResult route(const std::string& method, const std::string& path,
                      const std::map<std::string, std::string>& headers, const std::string& body);

private:
    RouteResult tasks_response(const std::map<std::string, std::string>& cors) const;
    RouteResult sites_response(const std::map<std::string, std::string>& cors) const;
    RouteResult result_response(const std::string& body, const std::map<std::string, std::string>& cors);
    RouteResult refresh_response(const std::map<std::string, std::string>& cors);
    void note_contact(const std::string& origin);
    void note_rejected(const std::string& kind, const std::string& detail);

    HrTaskQueue& queue_;
    Options options_;
    std::atomic<bool> running_{false};
    std::atomic<int> bound_port_{0};
    std::unique_ptr<class HrHttpServer> http_;
    mutable std::mutex state_mutex_;
    double last_contact_ts_ = 0.0;
    int rejected_contacts_ = 0;
    double last_rejected_ts_ = 0.0;
    std::string last_log_kind_;
    double last_log_ts_ = 0.0;
    std::string last_pairing_source_;
    double last_pairing_fail_ts_ = 0.0;
    std::set<std::string> origins_;
};

// 发现端点：GET /api/hr/discover，免 token，靠 origin 白名单 + 配对码守卫；
// 通过 <data_dir>/hr.instances.json 聚合同机存活实例，供扩展一处配置拿到全部端点与 token。
class HrDiscoveryServer {
public:
    struct Options {
        std::string host = "127.0.0.1";
        int port = 18788;
        std::string pairing = "auto";
        std::string pairing_secret;
        std::string extension_id;
        std::string data_dir;
        std::string registry_dir;  // 留空 = 平台 app-data/auto-qb-hr（与 Python 发现注册表同址）
        std::string instance_id;   // entry_id = sha1(data_dir)[:12]
        std::string instance_name;
        std::string endpoint;
        std::string token;
    };
    using RouteResult = HrChannelServer::RouteResult;

    explicit HrDiscoveryServer(Options options);
    ~HrDiscoveryServer();

    HrDiscoveryServer(const HrDiscoveryServer&) = delete;
    HrDiscoveryServer& operator=(const HrDiscoveryServer&) = delete;

    bool start(std::string& error);
    void stop();
    bool running() const;
    int port() const;
    void set_candidate_port(int port) { options_.port = port; }
    const std::string& pairing_secret() const { return options_.pairing_secret; }
    RouteResult route(const std::string& method, const std::string& path,
                      const std::map<std::string, std::string>& headers, const std::string& body,
                      const std::string& source = "");

private:
    std::filesystem::path registry_dir() const;
    std::filesystem::path registry_path() const;
    std::vector<Json> alive_instances() const;
    void heartbeat();
    bool pairing_ok(const std::string& given) const;
    void note_rejected(const std::string& kind, const std::string& detail);

    Options options_;
    std::atomic<bool> running_{false};
    std::atomic<int> bound_port_{0};
    std::unique_ptr<HrHttpServer> http_;
    mutable std::mutex state_mutex_;
    std::thread heartbeat_thread_;
    std::condition_variable heartbeat_cv_;
    int rejected_contacts_ = 0;
    double last_rejected_ts_ = 0.0;
    std::string last_log_kind_;
    double last_log_ts_ = 0.0;
    std::string last_pairing_source_;
    double last_pairing_fail_ts_ = 0.0;
    std::map<std::string, std::pair<int, double>> pairing_fails_;  // source -> (次数, 窗口起点)
    bool pairing_flood_warned_ = false;
};

}  // namespace auto_qb::hr
