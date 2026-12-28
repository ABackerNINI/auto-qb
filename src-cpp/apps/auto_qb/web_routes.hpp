#pragma once

#include <chrono>
#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <regex>
#include <string>
#include <vector>

#include "app.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/contracts/web_ports.hpp"

namespace auto_qb::qb_client {
class QbClient;
}
namespace auto_qb::torrent_store {
class TorrentStore;
}
namespace auto_qb::sync_pipeline {
class SyncPipeline;
}
namespace auto_qb::write_actions {
class WriteActions;
}
namespace auto_qb::webui {
class WebuiModule;
}

namespace auto_qb::app {

// Shared dependencies for every extension route batch (S3-S8).  HTTP threads
// only read pointers / immutable config; all domain writes are submitted via
// WebuiModule::commands() and executed on the main loop by WebCommandProcessor.
struct WebRouteDeps;

struct WebRouteCacheEntry {
    std::chrono::steady_clock::time_point at;
    contracts::WebJson value;
};

struct WebRouteCache {
    std::mutex mutex;
    std::map<std::string, WebRouteCacheEntry> entries;
    std::uint64_t write_seq = 0;

    bool get(const std::string& key, double ttl, contracts::WebJson& out);
    void put(const std::string& key, contracts::WebJson value);
    void invalidate();
};

struct WebRouteDeps {
    qb_client::QbClient* qb = nullptr;
    torrent_store::TorrentStore* store = nullptr;
    sync_pipeline::SyncPipeline* sync = nullptr;
    write_actions::WriteActions* writes = nullptr;
    webui::WebuiModule* web = nullptr;
    WebCommandProcessor* processor = nullptr;
    // Wakes the main loop so drain_web_commands runs immediately.  Empty in
    // --once mode (no event loop): dispatch_web_write then returns 503
    // command_bridge_unavailable instead of waiting for a 504 timeout.
    std::function<void()> runtime_post;
    std::shared_ptr<const contracts::ConfigView> config;
    std::shared_ptr<WebRouteCache> cache = std::make_shared<WebRouteCache>();
    std::function<double()> monotonic_now;
    std::chrono::milliseconds command_timeout{3000};
};

using WebRouteHandler = std::function<contracts::HttpResponse(
    const contracts::HttpRequest&, const WebRouteDeps&)>;

contracts::HttpResponse route_json_response(int status,
                                            const contracts::WebJson& body);
contracts::HttpResponse route_error_response(int status,
                                             const std::string& detail,
                                             const std::string& code = {});
contracts::HttpResponse route_not_implemented(const std::string& command);

class WebRouteDispatcher {
public:
    explicit WebRouteDispatcher(WebRouteDeps deps) : deps_(std::move(deps)) {}

    void add(const std::string& method,
             const std::string& pattern,
             WebRouteHandler handler,
             bool regex = false);
    contracts::HttpResponse handle(const contracts::HttpRequest& request) const;
    void set_deps(WebRouteDeps deps) { deps_ = std::move(deps); }
    std::size_t size() const { return routes_.size(); }

private:
    struct Route {
        std::string method;
        std::string pattern;
        bool regex = false;
        std::regex compiled;
        WebRouteHandler handler;
    };

    WebRouteDeps deps_;
    std::vector<Route> routes_;
};

// Synchronous command bridge: HTTP thread submits + wakes main loop, then waits
// for the command receipt (bounded).  Timeout / unavailable bridge returns an
// honest 503/504, never a fabricated 202 or success.
contracts::HttpResponse dispatch_web_write(const WebRouteDeps& deps,
                                           const std::string& command,
                                           const contracts::WebJson& payload);

// Executed on the main loop by WebCommandProcessor::process().
WebCommandProcessResult execute_webui_domain_command(
    const contracts::WebCommand& command, const WebRouteDeps& deps);

// Registers the Python torrent_detail.py routes (5 GET subresources + 8 POST).
void register_torrent_detail_routes(WebRouteDispatcher& dispatcher);

// Shared helpers reusable by S4-S8 extensions.
std::string mask_tracker_url(const std::string& url);
std::string content_disposition(const std::string& filename,
                                const std::string& fallback,
                                const std::string& ext);

}  // namespace auto_qb::app
