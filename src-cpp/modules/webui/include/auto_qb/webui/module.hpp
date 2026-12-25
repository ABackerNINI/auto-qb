#pragma once

#include <atomic>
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
#include <string>
#include <thread>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/contracts/web_http_port.hpp"
#include "auto_qb/contracts/web_ports.hpp"
#include "auto_qb/webui/state_protocol.hpp"

namespace auto_qb::webui {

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

private:
    mutable std::mutex mutex_;
    std::condition_variable cv_;
    std::atomic<std::uint64_t> next_id_{1};
    std::deque<std::string> pending_order_;
    std::map<std::string, contracts::WebCommand> pending_;
    std::map<std::string, contracts::WebCommandResult> results_;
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
    void invalidate_read_model();
    const contracts::WebConfigView& config() const { return config_; }
    const contracts::WebJson& ctx_menu() const { return options_.ctx_menu; }
    std::size_t event_subscriber_count() const {
        return events_.subscriber_count();
    }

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
    contracts::HttpResponse handle_status(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_state(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_config_public(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_config_get(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_config_put(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_config_reload(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_commands_post(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_command_result(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_system(const contracts::HttpRequest& request);
    contracts::HttpResponse handle_version() const;
    std::optional<contracts::HttpResponse> authorize(
        const contracts::HttpRequest& request);
    bool is_loopback(const std::string& address) const;
    bool host_allowed(const std::string& host_header) const;
    static bool constant_time_equal(const std::string& a, const std::string& b);
    static std::string json_dump(const contracts::WebJson& json);
    static contracts::HttpResponse json_response(
        int status, const contracts::WebJson& body);
    static contracts::WebJson error_body(const std::string& error,
                                         const std::string& code);

    contracts::WebConfigView config_;
    WebRuntimeOptions options_;
    std::function<double()> monotonic_now_;
    std::shared_ptr<contracts::WebReadModelPort> read_model_;
    std::shared_ptr<CommandQueue> owned_commands_;
    std::shared_ptr<contracts::WebCommandPort> commands_;
    contracts::WebHttpServerFactory http_factory_;
    std::unique_ptr<contracts::WebHttpServer> server_;
    EventBus events_;
    std::mutex ticket_mutex_;
    std::map<std::string, double> tickets_;
    std::atomic<bool> stopping_{false};
    std::string version_;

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

    struct StateCacheEntry {
        std::string raw;
        std::string gzip;
        std::string etag;
    };

    std::mutex state_mutex_;
    std::map<StateCacheKey, StateCacheEntry> state_cache_;
    std::list<StateCacheKey> state_lru_;
    std::unique_ptr<StateDeltaTracker> state_tracker_;
    std::int64_t cached_state_revision_ = -1;
    static constexpr std::size_t kStateCacheMaxEntries = 16;
};

}  // namespace auto_qb::webui
