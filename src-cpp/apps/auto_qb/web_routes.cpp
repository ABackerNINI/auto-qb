#include "web_routes.hpp"

#include <algorithm>
#include <array>
#include <atomic>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <thread>
#include <utility>

#include "auto_qb/contracts/error_event_ring.hpp"
#include "auto_qb/hr/bencode.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/webui/module.hpp"

namespace auto_qb::app {
namespace {

using Json = contracts::WebJson;

constexpr const char* kVirtualTrackerPrefixes[] = {"**", "[DHT]", "[PeX]", "[LSD]"};

std::string trim(std::string value) {
    const auto is_space = [](unsigned char c) { return std::isspace(c) != 0; };
    while (!value.empty() && is_space(static_cast<unsigned char>(value.front())))
        value.erase(value.begin());
    while (!value.empty() && is_space(static_cast<unsigned char>(value.back())))
        value.pop_back();
    return value;
}

std::string lower_ascii(std::string value) {
    for (char& c : value)
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return value;
}

std::string sha16(const std::string& value) {
    return hr::sha256_hex(value).substr(0, 16);
}

bool high_entropy_segment(const std::string& segment) {
    if (segment.size() < 16) return false;
    const auto alnum = [](char c) {
        return std::isalnum(static_cast<unsigned char>(c)) != 0;
    };
    if (!alnum(segment.front())) return false;
    for (char c : segment) {
        if (!alnum(c) && c != '_' && c != '-') return false;
    }
    return true;
}

std::string json_string_field(const Json& body, const char* key) {
    if (!body.contains(key) || body.at(key).is_null()) return {};
    const Json& value = body.at(key);
    if (value.is_string()) return value.get<std::string>();
    if (value.is_number_integer()) return std::to_string(value.get<std::int64_t>());
    if (value.is_number_unsigned()) return std::to_string(value.get<std::uint64_t>());
    if (value.is_number_float()) return std::to_string(value.get<double>());
    return {};
}

bool optional_string_field(const Json& body, const char* key, std::string& out) {
    if (!body.contains(key) || body.at(key).is_null()) {
        out.clear();
        return true;
    }
    if (!body.at(key).is_string()) return false;
    out = trim(body.at(key).get<std::string>());
    return true;
}

std::optional<std::int64_t> int_param(const Json& body, const char* key) {
    if (!body.contains(key) || body.at(key).is_null()) return 0;
    const Json& value = body.at(key);
    if (value.is_boolean()) return std::nullopt;
    if (value.is_number_integer()) return value.get<std::int64_t>();
    if (value.is_number_unsigned()) {
        const auto v = value.get<std::uint64_t>();
        if (v > static_cast<std::uint64_t>(std::numeric_limits<std::int64_t>::max()))
            return std::nullopt;
        return static_cast<std::int64_t>(v);
    }
    if (value.is_number_float()) {
        const double d = value.get<double>();
        if (!std::isfinite(d) || d < -9223372036854775808.0 || d >= 9223372036854775808.0)
            return std::nullopt;
        return static_cast<std::int64_t>(d);
    }
    if (value.is_string()) {
        const std::string s = trim(value.get<std::string>());
        if (s.empty()) return std::nullopt;
        std::size_t pos = 0;
        try {
            const long long parsed = std::stoll(s, &pos, 10);
            if (pos != s.size()) return std::nullopt;
            return static_cast<std::int64_t>(parsed);
        } catch (const std::exception&) {
            return std::nullopt;
        }
    }
    return std::nullopt;
}

Json parse_body(const std::string& raw) {
    if (raw.empty()) return Json::object();
    try {
        Json body = Json::parse(raw);
        if (!body.is_object()) return Json(nullptr);
        return body;
    } catch (const std::exception&) {
        return Json(nullptr);
    }
}

bool has_forbidden_separator(const std::string& value, bool forbid_comma) {
    for (char c : value) {
        if (c == '\n' || c == '\r' || (forbid_comma && c == ',')) return true;
    }
    return false;
}

bool valid_category_name(const std::string& name) {
    return !name.empty() && !has_forbidden_separator(name, false);
}

bool valid_tag_name(const std::string& name) {
    return !name.empty() && !has_forbidden_separator(name, true);
}

std::optional<std::vector<std::string>> validated_string_list(
    const Json& payload, const char* key, bool forbid_comma) {
    if (!payload.contains(key) || !payload.at(key).is_array()) return std::nullopt;
    std::vector<std::string> out;
    for (const auto& item : payload.at(key)) {
        std::string text;
        if (item.is_string()) text = trim(item.get<std::string>());
        else if (item.is_number_integer()) text = std::to_string(item.get<std::int64_t>());
        else if (item.is_number_unsigned()) text = std::to_string(item.get<std::uint64_t>());
        else continue;
        if (text.empty()) continue;
        if (forbid_comma ? !valid_tag_name(text)
                         : !valid_category_name(text)) {
            return std::nullopt;
        }
        out.push_back(std::move(text));
    }
    if (out.empty()) return std::nullopt;
    return out;
}

Json json_string_array(const std::vector<std::string>& values) {
    Json arr = Json::array();
    for (const auto& value : values) arr.push_back(value);
    return arr;
}

WebCommandProcessResult domain_validation_error(const std::string& detail,
                                                const std::string& code) {
    WebCommandProcessResult outcome;
    outcome.http_status = 400;
    outcome.error_code = code;
    outcome.error = detail;
    outcome.result["detail"] = detail;
    outcome.result["http_status"] = 400;
    outcome.result["error_code"] = code;
    return outcome;
}

// Bounded concurrent waits keep stalled main-loop drains from exhausting the
// HTTP worker pool and taking down /healthz (F19).
constexpr int kMaxConcurrentBridgeWaits = 8;
std::atomic<int> g_bridge_waits{0};

struct BridgeWaitGuard {
    bool acquired = false;

    explicit BridgeWaitGuard(int limit) {
        int current = g_bridge_waits.load();
        while (current < limit) {
            if (g_bridge_waits.compare_exchange_weak(current, current + 1)) {
                acquired = true;
                return;
            }
        }
    }

    ~BridgeWaitGuard() {
        if (acquired) --g_bridge_waits;
    }
};

// Single snapshot lookup: returns the shared record handle or a ready-made
// 400/404/503 error, avoiding a second find() and null dereference.
contracts::TorrentRef require_torrent_param(
    const contracts::HttpRequest& request,
    const WebRouteDeps& deps,
    std::string& hash,
    contracts::HttpResponse& error) {
    if (request.path_params.empty() || request.path_params.front().empty()) {
        error = route_error_response(400, "缺少种子哈希参数", "missing_hash");
        return nullptr;
    }
    hash = request.path_params.front();
    if (!deps.store) {
        error = route_error_response(503, "qB 未连接", "qb_unavailable");
        return nullptr;
    }
    const auto snapshot = deps.store->snapshot();
    const auto record = snapshot->find(hash);
    if (!record) {
        error = route_error_response(404, "种子不存在", "torrent_not_found");
        return nullptr;
    }
    return record;
}

contracts::HttpResponse cached_read(const WebRouteDeps& deps,
                                    const std::string& key,
                                    double ttl,
                                    const std::function<Json()>& load) {
    Json cached;
    if (deps.cache && deps.cache->get(key, ttl, cached)) {
        return route_json_response(200, cached);
    }
    try {
        Json value = load();
        if (deps.cache) deps.cache->put(key, value);
        return route_json_response(200, value);
    } catch (const std::exception&) {
        return route_error_response(503, "qB 未连接", "qb_unavailable");
    }
}

Json mask_tracker_entry(Json entry) {
    if (!entry.is_object() || !entry.contains("url") ||
        !entry.at("url").is_string()) {
        return entry;
    }
    const std::string url = entry.at("url").get<std::string>();
    if (url.empty()) return entry;
    for (const char* prefix : kVirtualTrackerPrefixes) {
        if (url.rfind(prefix, 0) == 0) return entry;
    }
    entry["url"] = mask_tracker_url(url);
    return entry;
}

Json detail_torrent_payload(const contracts::Torrent& record,
                            const Json& row) {
    Json torrent = row;
    // Python injects site (tracker_name) + HR display fields + relocate
    // projection.  HR evaluation is owned by the HrModule batch; defaults here
    // keep the Python key surface without fabricating HR verdicts.
    torrent["site"] = "Unknown";
    torrent["relocate"] = nullptr;
    for (const char* key : {"hr_tag", "hr_tag_done", "hr_category",
                            "hr_category_done", "hr_excluded_by", "hr_state",
                            "hr_state_text", "hr_reason", "hr_safety",
                            "hr_safety_text", "hr_safety_src", "hr_site_lane",
                            "hr_site_need", "hr_site_remain", "hr_site_ratio",
                            "hr_site_dl"}) {
        torrent[key] = "";
    }
    torrent["hr_triggered"] = false;
    torrent["hr_satisfied"] = false;
    torrent["hr_excluded"] = false;
    torrent["hr_req_time"] = 0;
    torrent["hr_req_ratio"] = 0;
    torrent["infohash_v1"] = record.hash_v1;
    torrent["infohash_v2"] = record.hash_v2;
    return torrent;
}

contracts::HttpResponse handle_torrent_detail(
    const contracts::HttpRequest& request, const WebRouteDeps& deps) {
    std::string hash;
    contracts::HttpResponse error;
    const auto record = require_torrent_param(request, deps, hash, error);
    if (!error.body.empty() || !record) return error;
    return route_json_response(
        200, {{"torrent", detail_torrent_payload(*record, torrent_to_web_json(*record))}});
}

contracts::HttpResponse handle_torrent_trackers(
    const contracts::HttpRequest& request, const WebRouteDeps& deps) {
    std::string hash;
    contracts::HttpResponse error;
    const auto record = require_torrent_param(request, deps, hash, error);
    if (!error.body.empty() || !record) return error;
    if (!deps.qb) return route_error_response(503, "qB 未连接", "qb_unavailable");
    return cached_read(deps, "trackers:" + hash, 2.0, [&]() -> Json {
        try {
            Json payload = deps.qb->torrents_trackers_json(hash);
            if (!payload.is_array()) return Json::array();
            Json result = Json::array();
            for (auto& entry : payload) result.push_back(mask_tracker_entry(std::move(entry)));
            return result;
        } catch (const std::exception& e) {
            throw std::runtime_error("qB 未连接: " +
                                     contracts::ErrorEventRing::sanitize(e.what()));
        }
    });
}

contracts::HttpResponse handle_torrent_files(
    const contracts::HttpRequest& request, const WebRouteDeps& deps) {
    std::string hash;
    contracts::HttpResponse error;
    const auto record = require_torrent_param(request, deps, hash, error);
    if (!error.body.empty() || !record) return error;
    if (!deps.qb) return route_error_response(503, "qB 未连接", "qb_unavailable");
    return cached_read(deps, "files:" + hash, 2.0, [&]() -> Json {
        try {
            Json payload = deps.qb->torrents_files_json(hash);
            return payload.is_array() ? std::move(payload) : Json::array();
        } catch (const std::exception& e) {
            throw std::runtime_error("qB 未连接: " +
                                     contracts::ErrorEventRing::sanitize(e.what()));
        }
    });
}

contracts::HttpResponse handle_torrent_peers(
    const contracts::HttpRequest& request, const WebRouteDeps& deps) {
    std::string hash;
    contracts::HttpResponse error;
    const auto record = require_torrent_param(request, deps, hash, error);
    if (!error.body.empty() || !record) return error;
    if (!deps.qb) return route_error_response(503, "qB 未连接", "qb_unavailable");
    return cached_read(deps, "peers:" + hash, 1.0, [&]() -> Json {
        try {
            Json payload = deps.qb->sync_torrent_peers(hash);
            return payload.is_object() ? std::move(payload) : Json::object();
        } catch (const std::exception& e) {
            throw std::runtime_error("qB 未连接: " +
                                     contracts::ErrorEventRing::sanitize(e.what()));
        }
    });
}

contracts::HttpResponse handle_torrent_export(
    const contracts::HttpRequest& request, const WebRouteDeps& deps) {
    std::string hash;
    contracts::HttpResponse error;
    const auto record = require_torrent_param(request, deps, hash, error);
    if (!error.body.empty() || !record) return error;
    if (!deps.qb) return route_error_response(503, "qB 未连接", "qb_unavailable");
    try {
        const auto bytes = deps.qb->export_torrent(hash);
        contracts::HttpResponse response;
        response.status = 200;
        response.content_type = "application/x-bittorrent";
        response.body.assign(bytes.begin(), bytes.end());
        response.headers["Content-Disposition"] = content_disposition(
            record->name, hash, "torrent");
        return response;
    } catch (const std::exception&) {
        return route_error_response(503, "qB 未连接", "qb_unavailable");
    }
}

contracts::HttpResponse write_category(const contracts::HttpRequest& request,
                                       const WebRouteDeps& deps,
                                       const std::string& command) {
    const Json body = parse_body(request.body);
    if (body.is_null())
        return route_error_response(400, "请求体必须是合法 JSON 对象", "invalid_json");
    const std::string name = trim(json_string_field(body, "name"));
    if (name.empty())
        return route_error_response(400, "分类名不能为空", "invalid_category_name");
    if (!valid_category_name(name))
        return route_error_response(400, "分类名不能包含换行符", "invalid_category_name");
    const std::string save_path = trim(json_string_field(body, "save_path"));
    if (has_forbidden_separator(save_path, false))
        return route_error_response(400, "保存路径不能包含换行符", "invalid_save_path");
    const Json payload = {{"name", name}, {"save_path", save_path}};
    return dispatch_web_write(deps, command, payload);
}

contracts::HttpResponse write_remove_categories(
    const contracts::HttpRequest& request, const WebRouteDeps& deps) {
    const Json body = parse_body(request.body);
    if (body.is_null())
        return route_error_response(400, "请求体必须是合法 JSON 对象", "invalid_json");
    const auto names = validated_string_list(body, "names", false);
    if (!names || names->empty())
        return route_error_response(400, "未提供要删除的分类或名称含换行符",
                                    "missing_names");
    return dispatch_web_write(deps, "remove_categories",
                              {{"names", json_string_array(*names)}});
}

contracts::HttpResponse write_tags(const contracts::HttpRequest& request,
                                   const WebRouteDeps& deps,
                                   const std::string& command,
                                   const char* empty_detail) {
    const Json body = parse_body(request.body);
    if (body.is_null())
        return route_error_response(400, "请求体必须是合法 JSON 对象", "invalid_json");
    const auto tags = validated_string_list(body, "tags", true);
    if (!tags || tags->empty())
        return route_error_response(400, empty_detail, "missing_tags");
    return dispatch_web_write(deps, command,
                              {{"tags", json_string_array(*tags)}});
}

contracts::HttpResponse write_speed_limits(const contracts::HttpRequest& request,
                                           const WebRouteDeps& deps,
                                           const std::string& command) {
    const Json body = parse_body(request.body);
    if (body.is_null())
        return route_error_response(400, "请求体必须是合法 JSON 对象", "invalid_json");
    const auto upload = int_param(body, "upload_kib");
    const auto download = int_param(body, "download_kib");
    if (!upload || !download || *upload > std::numeric_limits<int>::max() ||
        *download > std::numeric_limits<int>::max())
        return route_error_response(400, "数值字段非法", "invalid_number");
    if (*upload < 0)
        return route_error_response(400, "upload_kib 不能为负数(0 = 不限速)",
                                    "negative_speed_limit");
    if (*download < 0)
        return route_error_response(400, "download_kib 不能为负数(0 = 不限速)",
                                    "negative_speed_limit");
    return dispatch_web_write(
        deps, command, {{"upload_kib", *upload}, {"download_kib", *download}});
}

}  // namespace

bool WebRouteCache::get(const std::string& key, double ttl, Json& out) {
    std::lock_guard<std::mutex> lock(mutex);
    const std::string full_key = std::to_string(write_seq) + "|" + key;
    const auto it = entries.find(full_key);
    if (it == entries.end()) return false;
    const double elapsed = std::chrono::duration<double>(
        std::chrono::steady_clock::now() - it->second.at).count();
    if (elapsed < ttl) {
        out = it->second.value;
        return true;
    }
    entries.erase(it);
    return false;
}

void WebRouteCache::put(const std::string& key, Json value) {
    std::lock_guard<std::mutex> lock(mutex);
    if (entries.size() > 128) entries.clear();
    entries[std::to_string(write_seq) + "|" + key] =
        WebRouteCacheEntry{std::chrono::steady_clock::now(), std::move(value)};
}

void WebRouteCache::invalidate() {
    std::lock_guard<std::mutex> lock(mutex);
    ++write_seq;
    entries.clear();
}

contracts::HttpResponse route_json_response(int status, const Json& body) {
    contracts::HttpResponse response;
    response.status = status;
    response.content_type = "application/json; charset=utf-8";
    response.body = body.dump();
    return response;
}

contracts::HttpResponse route_error_response(int status,
                                             const std::string& detail,
                                             const std::string& code) {
    Json body = {{"detail", detail}};
    if (!code.empty()) {
        body["ok"] = false;
        body["code"] = code;
    }
    return route_json_response(status, body);
}

contracts::HttpResponse route_not_implemented(const std::string& command) {
    return route_json_response(
        501,
        Json{{"ok", false},
             {"error", "this route is not implemented by the C++ build yet"},
             {"code", "write_route_not_implemented"},
             {"supported", false},
             {"enqueued", false},
             {"command_id", nullptr},
             {"command", command}});
}

void WebRouteDispatcher::add(const std::string& method,
                             const std::string& pattern,
                             WebRouteHandler handler,
                             bool regex) {
    Route route;
    route.method = method;
    route.pattern = pattern;
    route.regex = regex;
    if (regex) route.compiled = std::regex(pattern);
    route.handler = std::move(handler);
    routes_.push_back(std::move(route));
}

contracts::HttpResponse WebRouteDispatcher::handle(
    const contracts::HttpRequest& request) const {
    for (const auto& route : routes_) {
        if (route.method != request.method) continue;
        contracts::HttpRequest effective = request;
        effective.path_params.clear();
        if (route.regex) {
            std::smatch match;
            if (!std::regex_match(request.path, match, route.compiled)) continue;
            for (std::size_t i = 1; i < match.size(); ++i) {
                effective.path_params.push_back(match[i].str());
            }
        } else if (request.path != route.pattern) {
            continue;
        }
        try {
            return route.handler(effective, deps_);
        } catch (const std::exception& e) {
            return route_error_response(
                500,
                "internal server error: " +
                    contracts::ErrorEventRing::sanitize(e.what()),
                "internal_error");
        } catch (...) {
            return route_error_response(500, "internal server error",
                                        "internal_error");
        }
    }
    return route_not_implemented(request.method + " " + request.path);
}

struct SplitUrl {
    std::string scheme;
    std::string netloc;
    std::string path;
    std::string query;
};

std::optional<SplitUrl> split_url(const std::string& url) {
    std::string raw = trim(url);
    if (raw.empty()) return std::nullopt;
    const std::size_t fragment = raw.find('#');
    if (fragment != std::string::npos) raw = raw.substr(0, fragment);

    std::string scheme;
    std::size_t authority = 0;
    const std::size_t sep = raw.find("://");
    if (sep != std::string::npos) {
        scheme = lower_ascii(raw.substr(0, sep));
        authority = sep + 3;
    }
    const std::size_t query_pos = raw.find('?', authority);
    const std::string authority_path =
        raw.substr(authority, query_pos == std::string::npos
                                 ? std::string::npos
                                 : query_pos - authority);
    const std::string query = query_pos == std::string::npos
                                  ? std::string()
                                  : raw.substr(query_pos + 1);
    const std::size_t slash = authority_path.find('/');
    std::string netloc = lower_ascii(
        slash == std::string::npos ? authority_path
                                   : authority_path.substr(0, slash));
    std::string path = slash == std::string::npos
                           ? std::string()
                           : authority_path.substr(slash);
    const std::size_t at = netloc.rfind('@');
    if (at != std::string::npos) netloc = netloc.substr(at + 1);
    if (netloc.empty() && !path.empty()) {
        const std::size_t next_slash = path.find('/');
        std::string first = lower_ascii(
            next_slash == std::string::npos ? path : path.substr(0, next_slash));
        const std::size_t first_at = first.rfind('@');
        if (first_at != std::string::npos) first = first.substr(first_at + 1);
        netloc = first;
        path = next_slash == std::string::npos ? std::string()
                                               : path.substr(next_slash);
    }
    if (netloc.empty()) return std::nullopt;
    return SplitUrl{std::move(scheme), std::move(netloc), std::move(path), query};
}

std::string mask_tracker_url(const std::string& url) {
    for (const char* prefix : kVirtualTrackerPrefixes) {
        if (url.rfind(prefix, 0) == 0) return url;
    }
    const auto parts = split_url(url);
    if (!parts) return "<invalid-url>";

    std::string path = parts->path;
    if (!path.empty()) {
        const std::size_t last_slash = path.rfind('/');
        const std::string last =
            last_slash == std::string::npos ? path : path.substr(last_slash + 1);
        if (high_entropy_segment(last)) {
            path = (last_slash == std::string::npos ? std::string()
                                                    : path.substr(0, last_slash + 1)) +
                   sha16(last);
        }
    }

    std::string masked_query;
    if (!parts->query.empty()) {
        std::size_t pos = 0;
        while (pos <= parts->query.size()) {
            const std::size_t amp = parts->query.find('&', pos);
            const std::string seg = parts->query.substr(
                pos, amp == std::string::npos ? std::string::npos : amp - pos);
            const std::size_t eq = seg.find('=');
            if (eq != std::string::npos) {
                masked_query += seg.substr(0, eq) + "=" + sha16(seg.substr(eq + 1));
            } else {
                masked_query += seg;
            }
            if (amp == std::string::npos) break;
            masked_query += "&";
            pos = amp + 1;
        }
    }
    return (parts->scheme.empty() ? std::string() : parts->scheme + "://") +
           parts->netloc + path +
           (masked_query.empty() ? std::string() : "?" + masked_query);
}

std::string content_disposition(const std::string& filename,
                                const std::string& fallback,
                                const std::string& ext) {
    std::string name;
    for (unsigned char ch : filename) {
        if (ch < 0x20 || ch == 0x7f) continue;
        if (ch == '"') continue;
        if (ch == '\\' || ch == '/') name += '_';
        else name += static_cast<char>(ch);
    }
    name = trim(std::move(name));
    std::string ascii;
    for (unsigned char ch : name) {
        if (ch >= 0x20 && ch < 0x7f) ascii += static_cast<char>(ch);
    }
    ascii = trim(std::move(ascii));
    const auto has_alnum = [](const std::string& s) {
        return std::any_of(s.begin(), s.end(), [](unsigned char c) {
            return std::isalnum(c) != 0;
        });
    };
    if (!has_alnum(ascii)) ascii = fallback;
    const std::string suffix = ext.empty() ? std::string() : "." + ext;

    std::string quoted;
    static constexpr char kHex[] = "0123456789ABCDEF";
    for (unsigned char ch : name) {
        const bool unreserved =
            std::isalnum(ch) || ch == '_' || ch == '.' || ch == '-' || ch == '~';
        if (unreserved) {
            quoted += static_cast<char>(ch);
        } else {
            quoted += '%';
            quoted += kHex[ch >> 4];
            quoted += kHex[ch & 0x0f];
        }
    }
    return "attachment; filename=\"" + ascii + suffix +
           "\"; filename*=UTF-8''" + quoted + suffix;
}

contracts::HttpResponse dispatch_web_write(const WebRouteDeps& deps,
                                           const std::string& command,
                                           const Json& payload) {
    if (!deps.web || !deps.runtime_post || !deps.processor) {
        return route_error_response(
            503, "web command bridge unavailable", "command_bridge_unavailable");
    }
    BridgeWaitGuard wait_guard(kMaxConcurrentBridgeWaits);
    if (!wait_guard.acquired) {
        return route_error_response(
            503, "too many concurrent web writes", "command_bridge_busy");
    }
    const double now = deps.monotonic_now ? deps.monotonic_now() : 0.0;
    const std::string id = deps.web->commands().submit(command, payload, now);
    try {
        deps.runtime_post();
    } catch (const std::exception&) {
        deps.web->commands().cancel(
            id, "main loop wake failed", "command_bridge_unavailable", 503);
        return route_error_response(
            503, "main loop wake failed", "command_bridge_unavailable");
    } catch (...) {
        deps.web->commands().cancel(
            id, "main loop wake failed", "command_bridge_unavailable", 503);
        return route_error_response(
            503, "main loop wake failed", "command_bridge_unavailable");
    }

    const auto deadline = std::chrono::steady_clock::now() + deps.command_timeout;
    contracts::WebCommandResult receipt;
    bool uncertain = false;
    bool timed_out = false;
    if (!deps.web->commands().wait_for(id, deadline, receipt)) {
        // cancel() only aborts a still-queued command. If the main loop already
        // took the command, the write may still commit: report an indeterminate
        // result and invalidate cached reads instead of a false 504 (F17/F22).
        if (deps.web->commands().cancel(
                id, "command timed out waiting for main loop",
                "command_timeout", 504)) {
            timed_out = true;
        } else {
            const auto settled = deps.web->commands().result_for(id);
            if (settled.status == "completed" || settled.status == "failed") {
                receipt = settled;
            } else {
                uncertain = true;
            }
        }
    }
    if (timed_out) {
        return route_error_response(
            504, "command timed out waiting for main loop", "command_timeout");
    }
    if (uncertain) {
        if (deps.cache) deps.cache->invalidate();
        return route_error_response(
            503, "command result unknown; write may have been applied",
            "command_write_uncertain");
    }

    const bool failed = receipt.status == "failed";
    const Json receipt_json =
        receipt.result.is_object() ? receipt.result : Json::object();
    int status = receipt_json.value("http_status", failed ? 500 : 200);
    if (status < 200 || status >= 600) status = failed ? 500 : 200;
    Json body = receipt_json;
    body["queued"] = true;
    body["cmd_id"] = id;
    if (failed) {
        if (!receipt.error.empty() && !body.contains("detail"))
            body["detail"] = receipt.error;
        if (!body.contains("error_code"))
            body["error_code"] =
                receipt.result.value("error_code", "command_failed");
        body["ok"] = false;
    } else {
        body["ok"] = true;
        if (deps.cache) deps.cache->invalidate();
    }
    return route_json_response(status, body);
}

WebCommandProcessResult execute_webui_domain_command(
    const contracts::WebCommand& command, const WebRouteDeps& deps) {
    WebCommandProcessResult outcome;
    const auto& type = command.type;
    const auto& payload = command.payload;
    if (!deps.qb || !deps.store) {
        outcome.http_status = 503;
        outcome.error_code = "qb_unavailable";
        outcome.error = "qB 未连接";
        outcome.result["detail"] = outcome.error;
        outcome.result["http_status"] = 503;
        outcome.result["error_code"] = outcome.error_code;
        return outcome;
    }
    try {
        // Shared command queue (/api/commands) can submit arbitrary payloads:
        // reject non-object payloads as 400 rather than letting json.value()
        // throw type_error (502) or silently default speed limits to 0 (F20/F21).
        if (!payload.is_object()) {
            return domain_validation_error("payload 必须是 JSON 对象",
                                           "invalid_payload");
        }
        if (type == "create_category" || type == "edit_category") {
            std::string name;
            std::string path;
            if (!optional_string_field(payload, "name", name) ||
                !optional_string_field(payload, "save_path", path)) {
                return domain_validation_error("分类名与保存路径必须是字符串",
                                               "invalid_payload");
            }
            if (!valid_category_name(name)) {
                return domain_validation_error(
                    name.empty() ? "分类名不能为空" : "分类名不能包含换行符",
                    "invalid_category_name");
            }
            if (has_forbidden_separator(path, false)) {
                return domain_validation_error("保存路径不能包含换行符",
                                               "invalid_save_path");
            }
            if (type == "create_category") {
                deps.qb->create_category(name, path);
                deps.store->apply_set_category_path(name, path);
                outcome.result["created"] = name;
            } else {
                deps.qb->edit_category(name, path);
                deps.store->apply_set_category_path(name, path);
                outcome.result["edited"] = name;
            }
            outcome.result["save_path"] = path;
        } else if (type == "remove_categories") {
            const auto names = validated_string_list(payload, "names", false);
            if (!names) {
                return domain_validation_error("未提供要删除的分类或名称含换行符",
                                               "missing_names");
            }
            deps.qb->remove_categories(*names);
            deps.store->apply_remove_categories(*names);
            outcome.result["removed"] = json_string_array(*names);
        } else if (type == "create_tags" || type == "delete_tags") {
            const auto tags = validated_string_list(payload, "tags", true);
            if (!tags) {
                return domain_validation_error(
                    type == "create_tags" ? "未提供要新建的标签或标签含分隔符"
                                          : "未提供要删除的标签或标签含分隔符",
                    "missing_tags");
            }
            if (type == "create_tags") {
                deps.qb->create_tags(*tags);
                deps.store->apply_add_tags(*tags);
                outcome.result["created"] = json_string_array(*tags);
            } else {
                deps.qb->delete_tags(*tags);
                deps.store->apply_delete_tags(*tags);
                outcome.result["deleted"] = json_string_array(*tags);
            }
        } else if (type == "speed_override" || type == "speed_alt_set") {
            // Missing speed fields must never be treated as an explicit 0
            // (0 = unlimited): /api/commands requires both keys (F21).
            if (!payload.contains("upload_kib") ||
                payload.at("upload_kib").is_null() ||
                !payload.contains("download_kib") ||
                payload.at("download_kib").is_null()) {
                return domain_validation_error("缺少 upload_kib 或 download_kib",
                                               "missing_speed_limit");
            }
            auto parse_speed = [](const Json& body, const char* key, int& out) -> bool {
                const auto parsed = int_param(body, key);
                if (!parsed || *parsed < 0 ||
                    *parsed > std::numeric_limits<int>::max()) {
                    return false;
                }
                out = static_cast<int>(*parsed);
                return true;
            };
            int up = 0;
            int down = 0;
            if (!parse_speed(payload, "upload_kib", up) ||
                !parse_speed(payload, "download_kib", down)) {
                return domain_validation_error("数值字段非法或超出有效范围",
                                               "invalid_number");
            }
            if (type == "speed_override") {
                deps.qb->set_global_speed_limits(up, down);
            } else {
                deps.qb->set_alt_speed_limits(up, down);
            }
            outcome.result["upload_kib"] = up;
            outcome.result["download_kib"] = down;
        } else if (type == "speed_alt_toggle") {
            deps.qb->toggle_alt_speed();
            outcome.result["toggled"] = true;
        } else {
            return domain_validation_error("暂不支持的 Web 命令类型: " + type,
                                           "unsupported_command");
        }
    } catch (const std::exception& e) {
        outcome.http_status = 502;
        outcome.error_code = "qb_command_failed";
        outcome.error = contracts::ErrorEventRing::sanitize(e.what());
        outcome.result["detail"] = outcome.error;
        outcome.result["http_status"] = 502;
        outcome.result["error_code"] = outcome.error_code;
    } catch (...) {
        outcome.http_status = 502;
        outcome.error_code = "qb_command_failed";
        outcome.error = "qB command failed";
        outcome.result["detail"] = outcome.error;
        outcome.result["http_status"] = 502;
        outcome.result["error_code"] = outcome.error_code;
    }
    return outcome;
}

void register_torrent_detail_routes(WebRouteDispatcher& dispatcher) {
    // Four GET routes are already native in WebuiModule (and must not be
    // duplicated here): /api/categories, /api/tags, /api/speed/mode and
    // /api/traffic/qb/torrent/{hash}.
    dispatcher.add("GET", R"(/api/torrents/([^/]+))", handle_torrent_detail, true);
    dispatcher.add("GET", R"(/api/torrents/([^/]+)/trackers)",
                   handle_torrent_trackers, true);
    dispatcher.add("GET", R"(/api/torrents/([^/]+)/files)",
                   handle_torrent_files, true);
    dispatcher.add("GET", R"(/api/torrents/([^/]+)/peers)",
                   handle_torrent_peers, true);
    dispatcher.add("GET", R"(/api/torrents/([^/]+)/export)",
                   handle_torrent_export, true);

    dispatcher.add("POST", "/api/categories", [](const auto& req, const auto& deps) {
        return write_category(req, deps, "create_category");
    });
    dispatcher.add("POST", "/api/categories/edit", [](const auto& req, const auto& deps) {
        return write_category(req, deps, "edit_category");
    });
    dispatcher.add("POST", "/api/categories/remove", write_remove_categories);
    dispatcher.add("POST", "/api/tags", [](const auto& req, const auto& deps) {
        return write_tags(req, deps, "create_tags", "未提供要新建的标签");
    });
    dispatcher.add("POST", "/api/tags/remove", [](const auto& req, const auto& deps) {
        return write_tags(req, deps, "delete_tags", "未提供要删除的标签");
    });
    dispatcher.add("POST", "/api/speed/override", [](const auto& req, const auto& deps) {
        return write_speed_limits(req, deps, "speed_override");
    });
    dispatcher.add("POST", "/api/speed/alt", [](const auto& req, const auto& deps) {
        return write_speed_limits(req, deps, "speed_alt_set");
    });
    dispatcher.add("POST", "/api/speed/alt/toggle", [](const auto&, const auto& deps) {
        return dispatch_web_write(deps, "speed_alt_toggle", Json::object());
    });
}

}  // namespace auto_qb::app
