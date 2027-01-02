#pragma once

#include <atomic>
#include <cctype>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <functional>
#include <limits>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <regex>
#include <set>
#include <string>
#include <vector>

#include "app.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/web_http_port.hpp"
#include "auto_qb/contracts/web_ports.hpp"
#include "web_tool_bridge.hpp"

namespace auto_qb::qb_client {
class QbClient;
}
namespace auto_qb::torrent_store {
class TorrentStore;
}
namespace auto_qb::sync_pipeline {
class SyncPipeline;
}
namespace auto_qb::ops {
class OpsModule;
}
namespace auto_qb::grouping {
class GroupingModule;
}
namespace auto_qb::webui {
class WebuiModule;
}
namespace auto_qb::hr {
class HrModule;
class HrRuntime;
}
namespace auto_qb::transfer {
class TransferModule;
}
namespace auto_qb::relocate {
class RelocateModule;
}
namespace auto_qb::app {
class SkipBulkTracker;
}

namespace auto_qb::app {

// S3 open-path seam.  The real shell/explorer spawn runs in the external desktop
// session; this slice fixes only the capability-query + deferred-enqueue face.
// A nullptr deps.open_path is equivalent to capability=false.
class OpenPathPort {
public:
    virtual ~OpenPathPort() = default;
    // Pure capability check: false in container / headless / --once builds.
    virtual bool can_open_path() const = 0;
    // Submit a snapshot-derived absolute path for isolated execution.  Must
    // return immediately without blocking the request thread on the shell.
    // 回执含 cmd_id; result 为终态报文, error 非空即失败(对齐 Python open_path 回执)。
    virtual contracts::WebJson enqueue_open(const std::string& path, bool select) = 0;
    // Main-loop drain: pop terminal receipts and hand each to sink.  sink 收到
    // (cmd_id, result, error), error 非空 = failed.  Test double 可为空实现。
    virtual void drain_open_results(
        const std::function<void(const std::string& cmd_id, const contracts::WebJson& result, const std::string& error)>& sink) = 0;
};

// S4b claim 执行接缝: 安装内第二启动器(claim.cmd/claim.sh)的定位 + 有界前台执行。
// 真实子进程 spawn 属外部宿主桌面会话, 本片只落接缝; 执行纪律(30s 有界前台, 合并
// stdout/stderr, 超时原样转述)与 Python agent.run_claim 对齐。
struct ClaimLaunchResult {
    bool ok = false;
    int exit_code = -1;
    std::string output;
    bool timed_out = false;
};

class ClaimLauncherPort {
public:
    virtual ~ClaimLauncherPort() = default;
    // 候选路径解析: tool_exe 同目录 -> tool_dir; 都找不到启动器返回空串。
    // 仓库内默认目录兜底与真实文件存在性探测在实现面, 路由层不拼路径。
    virtual std::string resolve_claim(const std::string& tool_exe, const std::string& tool_dir,
                                      bool cpp = false) const = 0;
    // 有界前台执行(30s 语义); 退出码 + 合并输出原样转述, 调用方不解释。
    virtual ClaimLaunchResult run(const std::string& launcher_path) = 0;
};

// S4b relaunch 接缝: 促订阅线程立刻重跑一轮并忽略失败退避。false = 无订阅线程可促,
// 路由层诚实 409 降级, 不伪造 accepted。
class TrafficAgentPort {
public:
    virtual ~TrafficAgentPort() = default;
    virtual bool request_relaunch() = 0;
    // G2: 主循环任务线保活一轮(单写者线程); 返回可达端点或 nullopt(非期望态/未就绪)。
    // force = 泵唯一消费并传下的待促意图; 默认空实现, 测试接缝可不接。
    virtual std::optional<BridgeEndpoint> ensure_running(const contracts::ConfigView&, bool /*force*/ = false) {
        return std::nullopt;
    }
    // G3: 是否有待促的 relaunch 意图(HTTP 线程置位, 任务线消费); 默认 false。
    virtual bool relaunch_pending() const { return false; }
    // G2: 五态状态(只读, 可由 UI 线程调用); 默认空对象。
    virtual contracts::WebJson status(const contracts::ConfigView&) const { return {}; }
    // G2: 最近一轮越界记录(纯读); 不可达 -> nullopt。
    virtual std::optional<contracts::WebJson> fetch_last_spike() { return std::nullopt; }
    // 可达性感知版本: 首参 false = 不可达(保留旧段); 可达且无键 -> (true, nullopt) 清空段。
    virtual std::pair<bool, std::optional<contracts::WebJson>> fetch_last_spike_reachable() {
        return {false, std::nullopt};
    }
};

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
    contracts::WriteActionsPort* writes = nullptr;
    ops::OpsModule* ops = nullptr;
    grouping::GroupingModule* grouping = nullptr;
    webui::WebuiModule* web = nullptr;
    hr::HrModule* hr = nullptr;
    hr::HrRuntime* hr_runtime = nullptr;
    transfer::TransferModule* transfer = nullptr;
    relocate::RelocateModule* relocate = nullptr;
    OpenPathPort* open_path = nullptr;
    ClaimLauncherPort* claim_launcher = nullptr;
    TrafficAgentPort* traffic_agent = nullptr;
    // 批量跳检终态聚合映射(bulk_id ↔ cmd_id); 空 = 未装配。
    SkipBulkTracker* skip_bulk_tracker = nullptr;
    WebCommandProcessor* processor = nullptr;
    std::string config_path;
    std::string backup_dir;
    // Wakes the main loop so drain_web_commands runs immediately.  Empty in
    // --once mode (no event loop): dispatch_web_write then returns 503
    // command_bridge_unavailable instead of waiting for a 504 timeout.
    std::function<void()> runtime_post;
    std::shared_ptr<const contracts::ConfigView> config;
    std::shared_ptr<std::atomic<std::shared_ptr<const contracts::ConfigView>>> live_config;
    std::shared_ptr<WebRouteCache> cache = std::make_shared<WebRouteCache>();
    // 测试/装配覆盖: 让位注记(deferred.json)所在指针目录; 空 = 平台默认用户目录。
    std::string deferred_override_dir;
    // B4 分类/标签定义缓存写后失效回调; 空 = 无缓存可清。
    std::function<void()> invalidate_definition_caches;
    std::function<double()> monotonic_now;
    std::chrono::milliseconds command_timeout{3000};
    // Optional bridge to the external gtm tool control plane; empty in C++-only
    // builds so proxy routes degrade honestly (501/502) instead of faking success.
    std::function<contracts::HttpResponse(const std::string& method,
                                          const std::string& path,
                                          const contracts::WebJson& payload)> tool_call;
    // B6 维护定时泵状态投影(上次运行时间/结果/跳过原因); 空 = 未装配。
    std::function<contracts::WebJson()> maintenance_pump_status;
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
void mask_sensitive_config(contracts::WebJson& node);
bool is_sensitive_config_key(const std::string& key);
std::string content_disposition(const std::string& filename,
                                const std::string& fallback,
                                const std::string& ext);

contracts::TorrentRef require_torrent_param(
    const contracts::HttpRequest& request,
    const WebRouteDeps& deps,
    std::string& hash,
    contracts::HttpResponse& error);

inline contracts::WebJson parse_body(const std::string& raw) {
    if (raw.empty()) return contracts::WebJson::object();
    try {
        contracts::WebJson body = contracts::WebJson::parse(raw);
        return body.is_object() ? std::move(body) : contracts::WebJson(nullptr);
    } catch (const std::exception&) {
        return contracts::WebJson(nullptr);
    }
}

inline std::shared_ptr<const contracts::ConfigView> current_config(const WebRouteDeps& deps) {
    return deps.live_config ? deps.live_config->load() : deps.config;
}

inline bool has_forbidden_separator(const std::string& value, bool forbid_comma) {
    for (unsigned char c : value) {
        if (c <= 0x1f || c == 0x7f || (forbid_comma && c == ',')) return true;
    }
    return false;
}
inline bool valid_category_name(const std::string& name) {
    return !name.empty() && !has_forbidden_separator(name, false);
}
inline bool valid_tag_name(const std::string& name) {
    return !name.empty() && !has_forbidden_separator(name, true);
}

inline bool bool_field(const contracts::WebJson& body, const char* key, bool& out) {
    if (!body.contains(key) || body.at(key).is_null()) return true;
    if (!body.at(key).is_boolean()) return false;
    out = body.at(key).get<bool>();
    return true;
}

inline bool string_field(const contracts::WebJson& body, const char* key, std::string& out) {
    if (!body.contains(key) || body.at(key).is_null()) return true;
    if (!body.at(key).is_string()) return false;
    out = body.at(key).get<std::string>();
    return true;
}

inline bool list_field(const contracts::WebJson& body, const char* key,
                       const contracts::WebJson*& out) {
    if (!body.contains(key) || body.at(key).is_null()) {
        out = nullptr;
        return true;
    }
    if (!body.at(key).is_array()) return false;
    out = &body.at(key);
    return true;
}

inline std::optional<std::int64_t> json_int_param(const contracts::WebJson& v) {
    if (v.is_null() || v.is_boolean()) return std::nullopt;
    if (v.is_number_integer()) return v.get<std::int64_t>();
    if (v.is_number_unsigned()) {
        const auto u = v.get<std::uint64_t>();
        return u > static_cast<std::uint64_t>(std::numeric_limits<std::int64_t>::max())
                   ? std::nullopt : std::optional<std::int64_t>(static_cast<std::int64_t>(u));
    }
    if (v.is_number_float()) {
        const double d = v.get<double>();
        return !std::isfinite(d) || d < -9223372036854775808.0 || d >= 9223372036854775808.0
                   ? std::nullopt : std::optional<std::int64_t>(static_cast<std::int64_t>(d));
    }
    if (!v.is_string()) return std::nullopt;
    const std::string s = v.get<std::string>();
    std::size_t first = 0, last = s.size();
    while (first < last && std::isspace(static_cast<unsigned char>(s[first]))) ++first;
    while (last > first && std::isspace(static_cast<unsigned char>(s[last - 1]))) --last;
    if (first == last) return std::nullopt;
    try {
        std::size_t pos = 0;
        const long long parsed = std::stoll(s.substr(first, last - first), &pos, 10);
        return pos == last - first ? std::optional<std::int64_t>(static_cast<std::int64_t>(parsed))
                                   : std::nullopt;
    } catch (const std::exception&) { return std::nullopt; }
}

inline std::optional<std::int64_t> int_param(const contracts::WebJson& body, const char* key) {
    if (!body.contains(key) || body.at(key).is_null()) return 0;
    return json_int_param(body.at(key));
}

inline std::optional<double> float_param(const contracts::WebJson& body, const char* key) {
    if (!body.contains(key) || body.at(key).is_null() || body.at(key).is_boolean()) return std::nullopt;
    const auto& v = body.at(key);
    if (v.is_number()) {
        const double d = v.get<double>();
        return std::isfinite(d) ? std::optional<double>(d) : std::nullopt;
    }
    if (!v.is_string()) return std::nullopt;
    const std::string s = v.get<std::string>();
    std::size_t first = 0, last = s.size();
    while (first < last && std::isspace(static_cast<unsigned char>(s[first]))) ++first;
    while (last > first && std::isspace(static_cast<unsigned char>(s[last - 1]))) --last;
    if (first == last) return std::nullopt;
    try {
        std::size_t pos = 0;
        const double d = std::stod(s.substr(first, last - first), &pos);
        return pos == last - first && std::isfinite(d) ? std::optional<double>(d) : std::nullopt;
    } catch (const std::exception&) { return std::nullopt; }
}

inline WebCommandProcessResult domain_validation_error(const std::string& detail,
                                                       const std::string& code) {
    WebCommandProcessResult outcome;
    outcome.http_status = 400; outcome.error_code = code; outcome.error = detail;
    outcome.result = {{"detail", detail}, {"http_status", 400},
                      {"error_code", code}, {"code", code}};
    return outcome;
}

// S4 torrent_cmds.py routes and command executor.
void register_torrent_cmds_routes(WebRouteDispatcher& dispatcher);
WebCommandProcessResult execute_torrent_cmds_command(
    const contracts::WebCommand& command, const WebRouteDeps& deps);
const std::set<std::string>& torrent_cmds_command_names();
bool is_active_download_state(const std::string& state);
std::vector<std::string> snapshot_group_members(
    const contracts::Snapshot& snapshot, const std::string& hash,
    grouping::GroupingModule* grouping = nullptr);
bool same_group_mapping(const contracts::Snapshot& snapshot,
                        const std::string& lhs, const std::string& rhs,
                        grouping::GroupingModule* grouping = nullptr);

// S5 torrent_cmds.py / relocate_chain.py / groups.py routes and command executor.
void register_torrent_bulk_routes(WebRouteDispatcher& dispatcher);
WebCommandProcessResult execute_torrent_bulk_command(
    const contracts::WebCommand& command, const WebRouteDeps& deps);
const std::set<std::string>& torrent_bulk_command_names();

// S6 fs.py / keys.py / sites.py / config.py / relocate_chain.py routes.
void register_misc_routes(WebRouteDispatcher& dispatcher);
WebCommandProcessResult execute_misc_command(
    const contracts::WebCommand& command, const WebRouteDeps& deps);
const std::set<std::string>& misc_command_names();

// S7 hr.py / backup.py routes and command executor.
void register_hr_backup_routes(WebRouteDispatcher& dispatcher);
WebCommandProcessResult execute_hr_backup_command(
    const contracts::WebCommand& command, const WebRouteDeps& deps);
const std::set<std::string>& hr_backup_command_names();

// S8a traffic_monitor.py routes and command executor.
void register_traffic_monitor_routes(WebRouteDispatcher& dispatcher);
WebCommandProcessResult execute_traffic_monitor_command(
    const contracts::WebCommand& command, const WebRouteDeps& deps);
const std::set<std::string>& traffic_monitor_command_names();

// S8b transfer.py routes and command executor.
void register_transfer_routes(WebRouteDispatcher& dispatcher);
WebCommandProcessResult execute_transfer_command(
    const contracts::WebCommand& command, const WebRouteDeps& deps);
const std::set<std::string>& transfer_command_names();

// S8b traffic qb SSE stream: pre-stream scope guard (400/404) and the stream
// handler itself.  The SSE route is independent of the synchronous write bridge
// and the write whitelist; it polls the existing snapshot and stops on disconnect.
contracts::WebHttpAuthGuard make_traffic_stream_scope_guard(const WebRouteDeps& deps);
contracts::WebSseHandler make_traffic_stream_sse_handler(const WebRouteDeps& deps);

// Composition-root wiring used by run_app(); also exercised by route tests so
// command whitelist, domain dispatch and route registration cannot drift.
void wire_web_extension_routes(WebCommandProcessor& processor,
                               WebRouteDispatcher& dispatcher,
                               const WebRouteDeps& deps);

}  // namespace auto_qb::app
