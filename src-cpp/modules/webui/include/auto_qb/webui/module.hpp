#pragma once

#include <atomic>
#include <array>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <deque>
#include <functional>
#include <list>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <queue>
#include <regex>
#include <set>
#include <string>
#include <thread>
#include <vector>

#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/contracts/web_http_port.hpp"
#include "auto_qb/contracts/web_ports.hpp"
#include "auto_qb/webui/state_body.hpp"
#include "auto_qb/webui/state_protocol.hpp"
#include "auto_qb/webui/traffic_stream_hub.hpp"

namespace auto_qb::contracts {
class ErrorEventRing;
struct Torrent;
}

namespace auto_qb::webui {

// Virtual (DHT/PeX/LSD) tracker URLs; mirrors Python
// VIRTUAL_TRACKER_PREFIXES.  A URL matching any leading prefix is not a real
// tracker and must not trigger the no-site-config alert.
inline constexpr std::array<const char*, 4> kVirtualTrackerPrefixes = {
    "**", "[DHT]", "[PeX]", "[LSD]"};

inline bool is_virtual_tracker_url(const std::string& url) {
    for (const char* prefix : kVirtualTrackerPrefixes) {
        if (url.rfind(prefix, 0) == 0) return true;
    }
    return false;
}

// Builds the seed-row JSON for one typed record (the typed/light search path).
// Kept in parity with the app-layer projection; exercised directly by the unit
// tests so a divergence in kind/error_reason/quantum/round cannot go unnoticed.
contracts::WebJson torrent_web_json(const contracts::Torrent& torrent);

using JsonHttpRequestHandler =
    std::function<contracts::HttpResponse(const contracts::HttpRequest&)>;

struct WebRuntimeOptions {
    double event_keepalive_seconds = 5.0;
    double event_ticket_ttl_seconds = 30.0;
    std::size_t event_queue_max = 200;
    // Test-only bound for deterministic SSE EOF. Production uses zero (until
    // server shutdown), matching the long-lived browser event stream.
    double max_stream_lifetime_seconds = 0.0;
    std::size_t command_payload_limit = 16ULL * 1024 * 1024;
    bool qb_traffic_enabled = false;
    bool relocate_enabled = false;
    contracts::WebJson ctx_menu;
    std::function<double()> monotonic_clock;
    // /api/state body cache ceiling in bytes (plan cpp-acceptance-perf B2):
    // the sum of raw + gzip buffer capacities held by the cache.  Least
    // recently used entries are evicted above it.  Production keeps the 32 MiB
    // default; tests lower it to exercise eviction.
    std::size_t state_cache_byte_budget = 32ULL * 1024 * 1024;
    // Builds the gzip body of a cached /api/state entry (lazy gzip).  It runs
    // outside the cache lock; production keeps gzip_store.  Tests inject a
    // hook to act in that window, between the build and its mount.
    std::function<std::string(const std::string&)> gzip_builder = gzip_store;

    // HR 行投影 seam(issue cpp-search-hr-counts-unwired): 应用层注入, 对单条 typed
    // 记录返回 21 个 hr_* 字段片段, 复用 app 层 evaluate_member_hr + project_hr_fields
    // 同一口径, webui 不复制第二套判定/投影语义。空 hook = 保留旧的全空默认(测试 /
    // DOM-only 读模型)。片段只回写 hr_* 键, 其余成员段由 webui 自身构造。
    std::function<contracts::WebJson(const contracts::Torrent&)> hr_fragment_projection;

    // Tracker 健康行投影 seam(B1): 应用层注入, 对单条 typed 记录返回
    // error_reason / site_alert / site_alert_msg 片段(含 tracker_error 分支), 复用
    // app 层同一套 tracker 健康解析口径; webui 不复制第二套判定语义。空 hook = 保留
    // 本地投影旧的固定回落(测试 / DOM-only 读模型)。片段整体回写这三个键。
    std::function<contracts::WebJson(const contracts::Torrent&)>
        health_fragment_projection;

    // relocate 行投影 seam(R6b): 应用层注入, 对单条 typed 记录返回 relocate 标注片段
    // (job 成员优先, 未命中回落 foreign notified 账 B/mismatch); 复用 app 层同一
    // project_relocate_projection 口径。空 hook / 非对象 = 行基底 relocate 落 null
    // (测试 / DOM-only 读模型)。片段整体回写 relocate 键。
    std::function<contracts::WebJson(const contracts::Torrent&)>
        relocate_fragment_projection;

    // /api/search typed 行文件清单 seam(B5): 应用层注入, 按 hash 返回归一化文件名
    // 清单(复用 shows/grouping 侧既有 files_for_hash 60s TTL 缓存 + 负缓存/单飞);
    // 缓存未命中仍由既有 provider 兜底拉取, 不在本模块另起同步 qB 链路。空 hook =
    // 不做文件名匹配(DOM-only / 测试)。拉取失败/空清单回空 vector, 不编造文件名。
    std::function<std::vector<std::string>(const std::string& hash)>
        search_files_for_hash;

    // site_provisional 代际标志 seam: 应用层注入(同源 sync 首代位), /api/search typed 行
    // 投影读取回写; 空 hook = false(后代正常发布口径, DOM-only / 测试)。
    std::function<bool()> site_provisional_provider;

    // Diagnostics and read-only configuration endpoints.  Production may
    // inject file/error sources; tests inject deterministic fixtures.
    std::string log_file_path;
    std::string log_format;
    std::function<contracts::HttpResponse(const contracts::HttpRequest&)>
        log_handler;
    std::function<contracts::HttpResponse(const contracts::HttpRequest&)>
        errlog_handler;
    std::shared_ptr<contracts::ErrorEventRing> error_events;
    bool traffic_source_enabled = false;
    std::string traffic_source_provider = "traffic_monitor";
    JsonHttpRequestHandler traffic_status_handler;
    JsonHttpRequestHandler traffic_history_handler;
    JsonHttpRequestHandler traffic_qb_handler;
    JsonHttpRequestHandler traffic_stream_handler;
    // S8b: traffic qb SSE stream seams.  When the stream handler is injected,
    // the route is registered as an SSE route (independent of the write bridge
    // and whitelist); otherwise the ordinary 501 fallback stays in place.
    contracts::WebHttpAuthGuard traffic_stream_scope_guard;
    contracts::WebSseHandler traffic_stream_sse_handler;
    JsonHttpRequestHandler transfer_targets_handler;
    JsonHttpRequestHandler transfer_state_handler;
    JsonHttpRequestHandler transfer_batches_handler;
    // Fallback handler for Python routes not yet implemented in C++.  Routes
    // registered in the extension manifest forward here when injected;
    // otherwise they return the honest 501 not-implemented contract.
    JsonHttpRequestHandler extension_handler;
    std::function<contracts::HttpResponse(const contracts::HttpRequest&)>
        config_schema_handler;
    std::function<contracts::HttpResponse(const contracts::HttpRequest&)>
        config_preview_handler;
    contracts::WebJson claimed_config_sections;

    // Static UI root.  Empty means the built-in frontend is unavailable and
    // non-API GETs receive a small 404 rather than crashing startup.
    std::string static_dir;
};

struct WebStartResult {
    bool ok = true;
    int port = 0;
    std::string error;
};

struct WebConfigApplyResult {
    bool changed = false;
    bool restart_required = false;
    std::string error;
};

class EventBus {
public:
    explicit EventBus(std::size_t max_queue = 200);

    using Event = contracts::WebJson;

    std::uint64_t subscribe();
    void unsubscribe(std::uint64_t id);
    std::size_t publish(const std::string& type, const contracts::WebJson& payload);
    std::optional<Event> wait_for(std::uint64_t id, double timeout_seconds);
    void close();
    void reset();
    std::size_t subscriber_count() const {
        std::lock_guard<std::mutex> lock(map_mutex_);
        return subscribers_.size();
    }
    std::size_t dropped_count() const { return dropped_.load(); }

private:
    struct Subscription {
        std::mutex mutex;
        std::condition_variable cv;
        std::queue<Event> events;
        bool closed = false;
    };

    std::size_t max_queue_;
    std::atomic<std::size_t> dropped_{0};
    mutable std::mutex map_mutex_;
    std::map<std::uint64_t, std::shared_ptr<Subscription>> subscribers_;
    std::atomic<std::uint64_t> next_id_{1};
};

class CommandQueue final : public contracts::WebCommandPort {
public:
    explicit CommandQueue(double now = 0.0);

    std::string submit(const std::string& type,
                       const contracts::WebJson& payload,
                       double now) override;
    std::optional<contracts::WebCommand> take_pending() override;
    void complete(const std::string& id,
                  const contracts::WebJson& result,
                  const std::string& error = {},
                  double now = 0.0) override;
    contracts::WebCommandResult result_for(const std::string& id) const override;
    bool wait_for(const std::string& id,
                  std::chrono::steady_clock::time_point deadline,
                  contracts::WebCommandResult& out) const override;
    bool cancel(const std::string& id,
                const std::string& error = {},
                const std::string& error_code = "command_timeout",
                int http_status = 504) override;

private:
    void prune_results_locked();

    mutable std::mutex mutex_;
    mutable std::condition_variable cv_;
    std::atomic<std::uint64_t> next_id_{1};
    std::deque<std::string> pending_order_;
    std::map<std::string, contracts::WebCommand> pending_;
    std::set<std::string> in_flight_;
    std::map<std::string, contracts::WebCommandResult> results_;
    std::deque<std::string> result_order_;
    double fallback_now_;
};

class StaticWebReadModel : public contracts::WebReadModelPort {
public:
    explicit StaticWebReadModel(contracts::WebJson state = {},
                                contracts::WebJson config_tree = {},
                                contracts::WebJson system = {});

    contracts::WebJson state_snapshot() override;
    contracts::WebJson public_config() override;
    contracts::WebJson config_tree() override;
    contracts::WebJson system_info() override;
    std::int64_t state_revision() override;
    void invalidate_state() override;

    void set_state(contracts::WebJson state);
    void set_state_revision(std::int64_t revision);
    void set_config_tree(contracts::WebJson tree);
    void set_system_info(contracts::WebJson system);

private:
    contracts::WebJson state_;
    contracts::WebJson config_tree_;
    contracts::WebJson system_;
    std::int64_t revision_ = 0;
    bool revision_explicit_ = false;
};

class WebuiModule final : public contracts::StageVisitor {
public:
    WebuiModule(contracts::WebConfigView config = {},
                std::shared_ptr<contracts::WebReadModelPort> read_model = nullptr,
                std::shared_ptr<contracts::WebCommandPort> commands = nullptr,
                WebRuntimeOptions options = {},
                contracts::WebHttpServerFactory http_factory = {});
    ~WebuiModule();

    static const char* module_name();
    static contracts::ConfigClaim config_claim() {
        return {module_name(), {"web"}};
    }

    WebStartResult start(bool dry_run = false);
    void stop();
    bool running() const;
    int port() const;
    WebConfigApplyResult apply_config(const contracts::WebConfigView& next);
    void set_config_view(
        const std::shared_ptr<const contracts::ConfigView>& config);
    void set_runtime_flags(bool qb_traffic_enabled,
                           bool relocate_enabled,
                           const contracts::WebJson& ctx_menu);
    void set_monotonic_clock(std::function<double()> now);
    void set_config_preview_handler(
        std::function<contracts::HttpResponse(const contracts::HttpRequest&)>
            handler);
    void set_extension_handler(JsonHttpRequestHandler handler);
    void set_log_sources(std::string file_path, std::string format);
    void set_static_dir(std::string directory);
    std::string static_fingerprint() const { return static_version_; }
    void invalidate_read_model();
    // E2E traffic probe subscription registry; shared with the app-layer SSE
    // stream handler so pump frames fan out onto the real /api/traffic SSE line.
    std::shared_ptr<TrafficStreamHub> traffic_hub() const { return traffic_hub_; }
    const contracts::WebConfigView& config() const { return config_; }
    const contracts::WebJson& ctx_menu() const { return options_.ctx_menu; }
    std::size_t event_subscriber_count() const {
        return events_.subscriber_count();
    }
    // Bytes currently held by the /api/state body cache (raw + gzip buffers),
    // and the number of cached bodies (one LRU node each).
    std::size_t state_cache_bytes_used();
    std::size_t state_cache_entries();

    void publish_event(const std::string& type,
                       const contracts::WebJson& payload);
    std::string issue_event_ticket(double ttl_seconds = 30.0);
    bool consume_event_ticket(const std::string& ticket);

    std::optional<contracts::WebCommand> drain_command();
    void complete_command(const std::string& id,
                          const contracts::WebJson& result,
                          const std::string& error = {});
    contracts::WebCommandResult command_result(const std::string& id) const;

    contracts::WebCommandPort& commands() { return *commands_; }
    EventBus& events() { return events_; }

private:
    void register_routes();
    void add_api_route(const std::string& method,
                       const std::string& pattern,
                       contracts::WebHttpHandler handler,
                       bool regex = false);
    std::optional<std::vector<std::string>> allowed_api_methods(
        const std::string& path) const;
    contracts::HttpResponse handle_status(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_state(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_groups(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_search(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_stats(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_categories(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_tags(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_speed_mode(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_unsupported_write(
        const contracts::HttpRequest& request,
        const std::string& command);
    contracts::HttpResponse handle_config_public(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_config_get(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_config_put(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_config_preview(
        const contracts::HttpRequest& request);
    contracts::HttpResponse handle_config_schema(
        const contracts::HttpRequest& request);
    contracts::HttpResponse handle_config_reload(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_commands_post(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_command_result(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_log(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_errlog(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_traffic_status(
        const contracts::HttpRequest& request);
    contracts::HttpResponse handle_traffic_history(
        const contracts::HttpRequest& request);
    contracts::HttpResponse handle_traffic_qb(
        const contracts::HttpRequest& request);
    contracts::HttpResponse handle_traffic_stream(
        const contracts::HttpRequest& request);
    contracts::HttpResponse handle_probe_traffic_stream(
        const contracts::HttpRequest& request);
    contracts::HttpResponse handle_transfer_targets(
        const contracts::HttpRequest& request);
    contracts::HttpResponse handle_transfer_state(
        const contracts::HttpRequest& request);
    contracts::HttpResponse handle_transfer_batches(
        const contracts::HttpRequest& request);
    contracts::HttpResponse handle_transfer_write(
        const contracts::HttpRequest& request, bool run_batch);
    contracts::HttpResponse handle_static(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_system(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_version() const;
    std::optional<contracts::HttpResponse> authorize(
        const contracts::HttpRequest& request);
    bool has_valid_bearer_token(const contracts::HttpRequest& request) const;
    bool is_loopback(const std::string& address) const;
    bool host_allowed(const std::string& host_header) const;
    static bool constant_time_equal(const std::string& a, const std::string& b);
    static std::string json_dump(const contracts::WebJson& json);
    static contracts::HttpResponse json_response(
        int status, const contracts::WebJson& body);
    static contracts::WebJson error_body(const std::string& error,
                                         const std::string& code);
    contracts::WebJson build_config_schema() const;
    static bool probe_enabled();
    static std::optional<double> parse_query_double(
        const std::map<std::string, std::string>& query,
        const std::string& key,
        double fallback);
    void record_http_failure(const contracts::HttpRequest& request,
                             const contracts::HttpResponse& response) const;
    void record_schema_warn(const std::string& detail) const;
    contracts::HttpResponse write_route_not_implemented(
        const std::string& command,
        const std::string& detail) const;
    contracts::HttpResponse handle_extension_route(
        const contracts::HttpRequest& request,
        const std::string& command,
        const std::string& detail = {});

    contracts::WebConfigView config_;
    std::shared_ptr<const contracts::ConfigView> full_config_;
    WebRuntimeOptions options_;
    std::function<double()> monotonic_now_;
    std::shared_ptr<contracts::WebReadModelPort> read_model_;
    std::shared_ptr<CommandQueue> owned_commands_;
    std::shared_ptr<contracts::WebCommandPort> commands_;
    contracts::WebHttpServerFactory http_factory_;
    std::unique_ptr<contracts::WebHttpServer> server_;
    EventBus events_;
    std::mutex ticket_mutex_;
    // pattern -> (is_regex, allowed methods); regex objects are compiled once
    // at registration time so authorize() never recompiles them per request.
    std::map<std::string, std::pair<bool, std::vector<std::string>>>
        api_route_methods_;
    std::map<std::string, std::regex> api_route_regex_cache_;
    std::map<std::string, double> tickets_;
    std::atomic<bool> stopping_{false};
    std::string version_;
    std::string static_version_;
    std::shared_ptr<TrafficStreamHub> traffic_hub_;
    std::unique_ptr<TrafficStreamProbe> probe_;

    struct StateCacheKey {
        std::int64_t revision = 0;
        std::string view;
        std::int64_t rid = -1;

        bool operator<(const StateCacheKey& other) const {
            if (revision != other.revision) return revision < other.revision;
            if (view != other.view) return view < other.view;
            return rid < other.rid;
        }
    };

    // One cached /api/state body (plan cpp-acceptance-perf B2).  Bodies are
    // shared immutable strings: a cache hit copies pointers only and
    // HttpResponse.body copies once on the way out.  gzip is built lazily on
    // the first request that accepts gzip (bodies of 1024 bytes or more) and
    // shared from then on; null before that.
    struct StateCacheEntry {
        std::shared_ptr<const std::string> raw;
        std::shared_ptr<const std::string> gzip;
        std::string etag;
        std::list<StateCacheKey>::iterator lru;  // this entry's node in state_lru_
    };

    std::mutex state_mutex_;
    std::map<StateCacheKey, StateCacheEntry> state_cache_;
    std::list<StateCacheKey> state_lru_;  // front = most recently used
    std::size_t state_cache_bytes_ = 0;   // sum of state_entry_bytes() over the map
    std::unique_ptr<StateDeltaTracker> state_tracker_;
    std::int64_t cached_state_revision_ = -1;

    // /api/state body cache bookkeeping; every helper takes state_mutex_ held.
    static std::size_t state_entry_bytes(const StateCacheEntry& entry);
    void touch_state_cache(std::map<StateCacheKey, StateCacheEntry>::iterator it);
    void insert_state_cache(const StateCacheKey& key, StateCacheEntry entry);
    void clear_state_cache();
};

}  // namespace auto_qb::webui
