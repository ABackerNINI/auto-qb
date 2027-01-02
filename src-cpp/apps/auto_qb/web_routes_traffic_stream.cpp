#include "web_routes.hpp"

#include <chrono>
#include <cctype>
#include <ctime>
#include <optional>
#include <set>
#include <string>

#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/webui/module.hpp"
#include "auto_qb/webui/traffic_stream_hub.hpp"

namespace auto_qb::app {
namespace {

using Json = contracts::WebJson;
using HttpResponse = contracts::HttpResponse;

constexpr double kPollIntervalSeconds = 1.0;

bool is_lower_hex(const std::string& value, std::size_t length) {
    if (value.size() != length) return false;
    return std::all_of(value.begin(), value.end(), [](char ch) {
        return (ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f');
    });
}

struct ParsedScope {
    std::string raw;
    std::string kind;  // global | torrent | group
    std::string key;
};

// Mirrors traffic_stream.py `_parse_scope`: global | torrent:<hash> | group:<key>.
// Bad format -> 400; a syntactically valid group that the web layer cannot
// resolve through the group registry -> 404 (same degraded path as the GET
// /api/traffic/qb/group/<key> route).
std::optional<ParsedScope> parse_scope(const contracts::HttpRequest& request,
                                        HttpResponse& error) {
    std::string scope = request.query.count("scope") ? request.query.at("scope") : "global";
    if (scope.empty()) scope = "global";

    ParsedScope parsed;
    parsed.raw = scope;
    if (scope == "global") {
        parsed.kind = "global";
        return parsed;
    }
    if (scope.rfind("torrent:", 0) == 0) {
        parsed.key = scope.substr(std::string("torrent:").size());
        if (!is_lower_hex(parsed.key, 40)) {
            error = route_error_response(400, "种子哈希非法", "invalid_infohash");
            return std::nullopt;
        }
        parsed.kind = "torrent";
        return parsed;
    }
    if (scope.rfind("group:", 0) == 0) {
        parsed.key = scope.substr(std::string("group:").size());
        if (!is_lower_hex(parsed.key, 32)) {
            error = route_error_response(400, "分组标识无效", "invalid_group_key");
            return std::nullopt;
        }
        // The web layer has no short-key reverse registry; a syntactically
        // valid group cannot be proven present, so do not fabricate a series.
        error = route_error_response(404, "分组已变更或分组流量数据源未接入，请刷新页面",
                                     "group_not_found");
        return std::nullopt;
    }
    error = route_error_response(400, "scope 须为 global | torrent:<hash> | group:<key>",
                                 "invalid_scope");
    return std::nullopt;
}

// Aggregate the current snapshot into one point {t, dl, up}.  The typed store
// rows expose download_speed; a real-time upload speed is not parsed, so `up`
// is reported as null rather than a fabricated zero.  Returns null when the
// scope matches no torrent (the stream then sends a keepalive instead).
Json snapshot_point(const WebRouteDeps& deps, const ParsedScope& scope, double now) {
    if (!deps.store) return nullptr;
    const auto snapshot = deps.store->snapshot();
    if (!snapshot) return nullptr;

    std::int64_t dl = 0;
    bool matched = false;

    if (scope.kind == "global") {
        matched = true;
        for (const auto& torrent : *snapshot) {
            dl += torrent.download_speed;
        }
    } else if (scope.kind == "torrent") {
        for (const auto& torrent : *snapshot) {
            if (torrent.id == scope.key || torrent.hash_v1 == scope.key ||
                torrent.hash_v2 == scope.key) {
                dl = torrent.download_speed;
                matched = true;
                break;
            }
        }
    }

    if (!matched) return nullptr;
    return {{"t", now}, {"dl", dl}, {"up", nullptr}};
}

}  // namespace

contracts::WebHttpAuthGuard make_traffic_stream_scope_guard(const WebRouteDeps& deps) {
    // Capture by reference: route_deps is filled after these factories are
    // constructed; the handler must read the populated fields at request time.
    return [&deps](const contracts::HttpRequest& request) -> std::optional<HttpResponse> {
        HttpResponse error;
        const auto scope = parse_scope(request, error);
        if (!scope) return error;
        return std::nullopt;
    };
}

contracts::WebSseHandler make_traffic_stream_sse_handler(const WebRouteDeps& deps) {
    // Reference capture: see the note on the scope guard above.
    return [&deps](const contracts::HttpRequest& request,
                  contracts::WebSseConnection& stream) {
        HttpResponse error;
        const auto scope = parse_scope(request, error);
        if (!scope) return;

        if (!stream.write_event("hello",
                                Json{{"ok", true}, {"scope", scope->raw}}.dump())) {
            return;
        }

        // Hold the per-scope subscription for the whole connection lifetime so
        // the probe registry counts this SSE client and pump frames fan out to
        // this queue; released when the connection closes.
        auto hub = deps.web ? deps.web->traffic_hub() : nullptr;
        std::shared_ptr<webui::TrafficStreamHub::Subscription> subscription;
        std::shared_ptr<webui::TrafficStreamHub::Channel> channel;
        if (hub) {
            subscription = hub->subscribe(scope->raw);
            channel = subscription->channel();
        }

        std::uint64_t seq = 0;
        try {
            while (!stream.closing()) {
                // Poll the existing snapshot; an empty sample yields a keepalive
                // comment instead of a fabricated data point.
                if (!stream.wait_for_event(kPollIntervalSeconds)) break;

                if (channel) {
                    if (auto frame = channel->pop()) {
                        if (!stream.write_event("traffic", frame->dump())) break;
                        continue;
                    }
                }

                const double now = static_cast<double>(std::time(nullptr));
                Json point = snapshot_point(deps, *scope, now);
                if (point.is_null()) {
                    if (!stream.write_comment("keepalive")) break;
                    continue;
                }

                Json points = Json::array();
                points.push_back(std::move(point));
                Json frame = {{"seq", ++seq}, {"scope", scope->raw},
                              {"points", std::move(points)}};
                if (!stream.write_event("traffic", frame.dump())) break;
            }
        } catch (...) {
            // A disconnected client is the normal termination path.
        }
    };
}

}  // namespace auto_qb::app
