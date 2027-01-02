#include "web_routes.hpp"
#include "web_tool_bridge.hpp"
#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <limits>
#include <map>
#include <mutex>
#include <optional>
#include <regex>
#include <set>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

namespace auto_qb::app {
namespace {
using Json = contracts::WebJson;
using HttpResponse = contracts::HttpResponse;
namespace fs = std::filesystem;
constexpr const char* kNotifyPath = "/api/traffic/monitor/notify";
constexpr const char* kToolDisabled = "global_traffic_monitor 工具控制面未接入 C++ 构建，未执行写操作";
constexpr std::size_t kMaxDatBytes = 2 * 1024 * 1024;

std::string trim(std::string s) {
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.front()))) s.erase(s.begin());
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.back()))) s.pop_back();
    return s;
}
std::string join(const std::vector<std::string>& items, const char* sep = "; ") {
    std::string out;
    for (const auto& item : items) { if (!out.empty()) out += sep; out += item; }
    return out;
}
HttpResponse fail(int status, const std::string& detail, const std::string& code = {}) {
    return route_error_response(status, detail, code);
}
// Python `body: dict | None = None`: empty/null -> {}, array/scalar -> 422, bad JSON -> 400.
bool request_body(const std::string& raw, Json& body, HttpResponse& error) {
    if (raw.empty()) { body = Json::object(); return true; }
    Json parsed;
    try { parsed = Json::parse(raw); }
    catch (const std::exception&) { error = fail(400, "请求体必须是合法 JSON 对象", "invalid_json"); return false; }
    if (parsed.is_null()) { body = Json::object(); return true; }
    if (!parsed.is_object()) { error = fail(422, "请求体必须是 JSON 对象", "invalid_body"); return false; }
    body = std::move(parsed);
    return true;
}
std::string today_iso() {
    const std::time_t t = std::time(nullptr);
    struct tm tm {};
#ifdef _WIN32
    localtime_s(&tm, &t);
#else
    localtime_r(&t, &tm);
#endif
    char buf[32] {};
    std::strftime(buf, sizeof(buf), "%Y-%m-%d", &tm);
    return buf;
}
bool is_number_value(const Json& v) { return v.is_number() && !v.is_boolean() && std::isfinite(v.get<double>()); }
std::string error_text(const Json& payload, int code) {
    if (!payload.is_object())
        return payload.is_null() || (payload.is_string() && payload.get<std::string>().empty())
                   ? "工具返回 " + std::to_string(code) : payload.dump();
    if (payload.contains("errors") && payload.at("errors").is_array() && !payload.at("errors").empty()) {
        std::vector<std::string> parts;
        for (const auto& item : payload.at("errors"))
            parts.push_back(item.is_string() ? item.get<std::string>() : item.dump());
        return join(parts);
    }
    if (payload.contains("error") && payload.at("error").is_string() &&
        !payload.at("error").get<std::string>().empty())
        return payload.at("error").get<std::string>();
    return "工具返回 " + std::to_string(code);
}
bool is_tool_provider(const std::string& p) {
    return p == "global_traffic_monitor" || p == "global_traffic_monitor_cpp";
}
std::string provider_of(const WebRouteDeps& deps) {
    const auto cfg = current_config(deps);
    return cfg ? cfg->traffic_source.provider : "traffic_monitor";
}
// GET /status: 对齐 Python _source_status 载荷。agent 状态机给真值; 接缝缺失/空态回退既有静态
// 探测(诚实空态, 不伪造可达)。可达才附工具 /status 回显; 不可达/未就绪保持 200 + 结构化空态。
Json status_payload(const WebRouteDeps& deps, bool echo = true) {
    const auto cfg = current_config(deps);
    const std::string provider = provider_of(deps);
    const bool enabled = is_tool_provider(provider);

    Json agent = Json::object();
    if (deps.traffic_agent) agent = deps.traffic_agent->status(cfg ? *cfg : contracts::ConfigView{});
    const bool have_agent = agent.is_object() && agent.contains("state");

    // 让位/被拒注记(只读, D7): 缺/坏/非对象/schema≠1 -> null, 不落空串占位。
    Json claim_note = nullptr;
    if (const auto note = read_deferred_note(provider, deps.deferred_override_dir)) claim_note = *note;

    Json out = Json::object();
    out["enabled"] = enabled;
    out["provider"] = provider;

    if (!have_agent) {
        bool have_target = false;
        if (cfg) {
            const auto& g = cfg->traffic_source.global_traffic_monitor;
            std::error_code ec;
            if ((!g.tool_exe.empty() && fs::exists(g.tool_exe, ec)) ||
                (!g.tool_dir.empty() && fs::exists(g.tool_dir, ec))) have_target = true;
        }
        out["state"] = have_target ? "not_running" : "not_installed";
        out["reachable"] = false;
        out["tool_url"] = "";
        out["token_path"] = "";
        out["version"] = nullptr;
        out["pid"] = nullptr;
        out["data_dir"] = "";
        out["autostart_registered"] = false;
        out["autostart_error"] = "global_traffic_monitor 安装/自启控制面未接入 C++ 构建";
        out["error"] = "global_traffic_monitor agent 控制面未接入；当前仅暴露已有流量快照";
        out["retry_s"] = nullptr;
        out["claim_note"] = claim_note;
        out["status"] = nullptr;
        return out;
    }

    Json ep = agent.contains("endpoint") && agent.at("endpoint").is_object()
                  ? agent.at("endpoint") : Json::object();
    out["tool_url"] = ep.value("base_url", std::string());
    out["token_path"] = ep.value("token_path", std::string());
    out["version"] = agent.contains("version") ? agent.at("version") : nullptr;
    out["pid"] = agent.contains("pid") ? agent.at("pid") : nullptr;
    out["data_dir"] = agent.contains("data_dir") ? agent.at("data_dir") : "";
    out["autostart_registered"] = agent.value("autostart_registered", false);
    out["autostart_error"] = agent.contains("autostart_error") ? agent.at("autostart_error") : nullptr;
    out["error"] = agent.contains("error") ? agent.at("error") : "";
    out["retry_s"] = agent.contains("retry_s") ? agent.at("retry_s") : nullptr;
    out["claim_note"] = claim_note;
    out["state"] = agent.at("state");
    const bool reachable = agent.at("state") == "ready";
    out["reachable"] = reachable;
    out["status"] = nullptr;
    if (!reachable) return out;

    // 就绪先核密钥: 缺失/空 -> 降级 not_running(展示端点不抛 5xx), 不打 /status(对齐 _source_status)。
    const std::string tool_key = read_token_file(out["token_path"].get<std::string>());
    if (tool_key.empty()) {
        out["reachable"] = false;
        out["state"] = "not_running";
        out["error"] = "工具密钥文件不存在或为空: " + out["token_path"].get<std::string>() + "(工具未启动过?)";
        return out;
    }

    // 就绪: 附工具 /status 回显。控制面未接入 -> 保留 ready 空态(回显留 null), 不降级误报未运行。
    if (!echo) return out;
    if (!deps.tool_call) return out;
    HttpResponse resp;
    try {
        resp = deps.tool_call("GET", "/status", Json::object());
    } catch (const std::exception& e) {
        out["reachable"] = false; out["state"] = "not_running";
        out["error"] = std::string("工具控制面不可达: ") + e.what();
        return out;
    } catch (...) {
        out["reachable"] = false; out["state"] = "not_running";
        out["error"] = "工具控制面不可达";
        return out;
    }
    if (resp.status == 0 || !resp.error.empty()) {
        out["reachable"] = false; out["state"] = "not_running";
        out["error"] = "工具控制面不可达";
        return out;
    }
    if (resp.status == 200) {
        try { out["status"] = Json::parse(resp.body); } catch (const std::exception&) { out["status"] = nullptr; }
    } else {
        Json body;
        try { body = resp.body.empty() ? Json::object() : Json::parse(resp.body); } catch (const std::exception&) { body = Json::object(); }
        out["error"] = "工具 /status 返回 " + std::to_string(resp.status) + ": " + error_text(body, resp.status);
    }
    return out;
}

// 对齐 Python _ready_endpoint: 写端点前置闸。非 ready -> 502(附 state/原因); ready 返 true。
bool ready_endpoint(const WebRouteDeps& deps, HttpResponse& error) {
    const Json st = status_payload(deps, false);
    if (!st.value("reachable", false)) {
        const std::string state = st.value("state", std::string());
        std::string reason = st.value("error", std::string());
        if (reason.empty()) reason = "先在卡片点「立即拉起」";
        error = fail(502, "工具未在运行(" + state + "): " + reason, "tool_not_ready");
        return false;
    }
    const std::string token_path = st.value("token_path", std::string());
    if (read_token_file(token_path).empty()) {
        error = fail(502, "工具密钥文件不存在或为空: " + token_path, "tool_token_missing");
        return false;
    }
    return true;
}
// Per-app-instance monotonic event-id dedup, no cooldown (Python NotifyGate).
// Mirrors the Python contract: only <= last_ is dropped as a duplicate; a
// larger id (even a large jump) is accepted and updates last_. No absolute
// upper bound or jump cap rejects an event at the receive gate.
class NotifyGate {
public:
    enum class Verdict { Accept, Duplicate };
    Verdict verdict(std::uint64_t id) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (last_ && id <= *last_) return Verdict::Duplicate;
        last_ = id;
        return Verdict::Accept;
    }
private:
    std::mutex mutex_;
    std::optional<std::uint64_t> last_;
};
bool parse_notify_event(const Json& body, Json& event, std::string& error) {
    if (!body.is_object()) { error = "事件体必须是 JSON 对象"; return false; }
    std::vector<std::string> bad;
    std::uint64_t event_id = 0;
    if (!body.contains("event_id") ||
        (!body.at("event_id").is_number_integer() && !body.at("event_id").is_number_unsigned())) {
        bad.push_back("event_id: 期望非负整数");
    } else if (body.at("event_id").is_number_unsigned()) {
        event_id = body.at("event_id").get<std::uint64_t>();
    } else if (body.at("event_id").get<std::int64_t>() < 0) {
        bad.push_back("event_id: 期望非负整数");
    } else {
        event_id = static_cast<std::uint64_t>(body.at("event_id").get<std::int64_t>());
    }
    std::string day;
    if (!body.contains("day") || !body.at("day").is_string() ||
        trim(body.at("day").get<std::string>()).empty()) bad.push_back("day: 期望非空字符串(YYYY-MM-DD)");
    else day = trim(body.at("day").get<std::string>());
    for (const char* key : {"up_bytes", "down_bytes", "total_bytes"})
        if (!body.contains(key) || !is_number_value(body.at(key)) || body.at(key).get<double>() < 0)
            bad.push_back(std::string(key) + ": 期望非负数字");
    if (!body.contains("ts") || !is_number_value(body.at("ts")) || body.at("ts").get<double>() <= 0)
        bad.push_back("ts: 期望正数(epoch 秒)");
    Json extras = Json::object();
    for (const char* key : {"wan_up_bytes", "wan_down_bytes", "lan_up_bytes", "lan_down_bytes"}) {
        if (!body.contains(key) || body.at(key).is_null()) extras[key] = nullptr;
        else if (!is_number_value(body.at(key)) || body.at(key).get<double>() < 0)
            bad.push_back(std::string(key) + ": 期望非负数字或 null");
        else extras[key] = body.at(key);
    }
    if (body.contains("wan_available")) {
        if (!body.at("wan_available").is_boolean()) bad.push_back("wan_available: 期望布尔");
        else extras["wan_available"] = body.at("wan_available");
    } else extras["wan_available"] = nullptr;
    if (!bad.empty()) { error = join(bad); return false; }
    event = {{"event_id", event_id}, {"day", day}, {"ts", body.at("ts")},
             {"up_bytes", body.at("up_bytes")}, {"down_bytes", body.at("down_bytes")},
             {"total_bytes", body.at("total_bytes")},
             {"wan_up_bytes", extras.at("wan_up_bytes")}, {"wan_down_bytes", extras.at("wan_down_bytes")},
             {"lan_up_bytes", extras.at("lan_up_bytes")}, {"lan_down_bytes", extras.at("lan_down_bytes")},
             {"wan_available", extras.at("wan_available")}};
    return true;
}
bool bad_dat_component(const std::string& c) {
    if (c == ".." || (c.size() >= 3 && c[1] == ':' &&
                      c.compare(2, std::string::npos, "..") == 0)) return true;
    // Windows strips trailing dots/spaces from path components (".. " -> "..").
    if (!c.empty() && (c.back() == '.' || c.back() == ' ')) return true;
    return false;
}
// Reject UNC/drive-relative markers, '..' (both separators and C:..), control
// chars and anything escaping the configured data directory; a POSIX absolute
// path is allowed only when it stays inside the data directory (containment below).
bool safe_dat_path(const std::string& raw, const std::string& data_dir) {
    if (raw.empty() || raw.size() > 4096) return false;
    for (unsigned char c : raw) if (c <= 0x1f || c == 0x7f) return false;
    // Reject UNC separators and drive-relative markers. A POSIX absolute path
    // ('/...') is kept only when a non-empty root will contain it (checked below);
    // without a data directory an absolute path cannot be contained against.
    if (raw.front() == '\\' || raw.front() == ':') return false;
    if (raw.front() == '/' && data_dir.empty()) return false;
    if (raw.size() >= 2 && std::isalpha(static_cast<unsigned char>(raw.front())) &&
        raw[1] == ':') {
        const bool drive_relative = raw.size() < 3 || (raw[2] != '/' && raw[2] != '\\');
        if (drive_relative) return false;  // C:foo
        // An absolute drive path has no reliable root to contain against when
        // data_dir is empty; do not let it through unchecked.
        if (data_dir.empty()) return false;
    }
    std::string component;
    for (char c : raw) {
        if (c == '/' || c == '\\') {
            if (bad_dat_component(component)) return false;
            component.clear();
        } else component.push_back(c);
    }
    if (bad_dat_component(component)) return false;
    if (!data_dir.empty()) {
        std::error_code ec;
        const fs::path abs_root = fs::absolute(fs::path(data_dir), ec).lexically_normal();
        if (ec) return false;
        // Resolve symlinks/junctions on both sides so a link inside data_dir
        // cannot redirect a lexically-contained path outside the root.
        const fs::path root = fs::weakly_canonical(abs_root, ec);
        if (ec) return false;
        const fs::path target = fs::weakly_canonical(abs_root / fs::path(raw), ec);
        if (ec) return false;
        const std::string r = root.string(), t = target.string();
        if (t.rfind(r, 0) != 0 ||
            (t.size() > r.size() && t[r.size()] != '/' && t[r.size()] != '\\')) return false;
    }
    return true;
}
bool valid_date(int y, int m, int d) {
    if (y < 1 || m < 1 || m > 12 || d < 1) return false;
    static constexpr int kDays[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    int max_day = kDays[m - 1];
    if (m == 2 && (y % 4 == 0 && (y % 100 != 0 || y % 400 == 0))) max_day = 29;
    return d <= max_day;
}
// Mirrors curves.parse_history_dat(scale=KB): KiB*1024 -> bytes, last duplicate wins, sorted.
bool read_legacy_dat(const std::string& path, Json& rows, std::string& error) {
    std::ifstream file(path, std::ios::binary);
    if (!file) { error = "读取 GTM 历史失败: 无法打开文件"; return false; }
    // Check size before allocating; never read an unbounded file into memory.
    std::error_code ec;
    const auto size = fs::file_size(path, ec);
    if (ec || size > kMaxDatBytes) {
        error = "读取 GTM 历史失败: 文件超过大小上限或无法读取"; return false;
    }
    std::string text(static_cast<std::size_t>(size), '\0');
    file.read(text.data(), static_cast<std::streamsize>(text.size()));
    text.resize(static_cast<std::size_t>(file.gcount()));
    static const std::regex kLine(R"(^(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d+)/(\d+)$)");
    std::map<std::string, std::pair<std::int64_t, std::int64_t>> by_date;
    std::smatch match;
    std::istringstream lines(text);
    std::string raw;
    while (std::getline(lines, raw)) {
        std::string line = trim(raw);
        if (line.empty()) continue;
        std::string prefix = line.substr(0, 6);
        for (char& c : prefix) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
        if (prefix == "lines:") continue;
        if (!std::regex_match(line, match, kLine)) continue;
        const int y = std::stoi(match[1].str()), m = std::stoi(match[2].str()), d = std::stoi(match[3].str());
        if (!valid_date(y, m, d)) continue;
        char key[32] {};
        std::snprintf(key, sizeof(key), "%04d-%02d-%02d", y, m, d);
        try {
            const std::int64_t up = std::stoll(match[4].str()), down = std::stoll(match[5].str());
            if (up > std::numeric_limits<std::int64_t>::max() / 1024 ||
                down > std::numeric_limits<std::int64_t>::max() / 1024) continue;
            by_date[key] = {up * 1024, down * 1024};
        } catch (const std::exception&) { continue; }
    }
    rows = Json::array();
    for (const auto& [day, values] : by_date)
        rows.push_back({{"date", day}, {"up_bytes", values.first}, {"down_bytes", values.second}});
    return true;
}
bool valid_rows(const Json& rows) {
    if (!rows.is_array()) return false;
    for (const auto& row : rows) {
        if (!row.is_object() || !row.contains("date") || !row.at("date").is_string() ||
            !row.contains("up_bytes") || !row.contains("down_bytes")) return false;
        for (const char* key : {"up_bytes", "down_bytes"}) {
            const auto& v = row.at(key);
            if (v.is_boolean() || (!v.is_number_integer() && !v.is_number_unsigned()) ||
                (v.is_number_integer() && !v.is_number_unsigned() &&
                 v.get<std::int64_t>() < 0)) return false;
        }
    }
    return true;
}
WebCommandProcessResult cmd_fail(int status, const std::string& detail, const std::string& code) {
    WebCommandProcessResult out;
    out.http_status = status; out.error = detail; out.error_code = code;
    out.result = {{"detail", detail}, {"http_status", status}, {"error_code", code}, {"ok", false}};
    return out;
}
}  // namespace

const std::set<std::string>& traffic_monitor_command_names() {
    static const std::set<std::string> names = {
        "traffic_monitor_config", "traffic_monitor_autostart", "traffic_monitor_relaunch",
        "traffic_monitor_shutdown", "traffic_monitor_claim", "traffic_monitor_collector",
        "traffic_monitor_import", "refresh_traffic"};
    return names;
}

WebCommandProcessResult execute_traffic_monitor_command(
    const contracts::WebCommand& command, const WebRouteDeps& deps) {
    const auto& type = command.type;
    const auto& payload = command.payload;
    if (!payload.is_object()) return domain_validation_error("payload 必须是 JSON 对象", "invalid_payload");
    if (type == "traffic_monitor_config" &&
        (!payload.contains("config") || !payload.at("config").is_object()))
        return domain_validation_error("config 必须是对象(工具配置全量载荷)", "invalid_traffic_config");
    if (type == "traffic_monitor_autostart" &&
        (!payload.contains("action") || !payload.at("action").is_string() ||
         (trim(payload.at("action").get<std::string>()) != "install" &&
          trim(payload.at("action").get<std::string>()) != "uninstall")))
        return domain_validation_error("action 必须是 install 或 uninstall", "invalid_traffic_action");
    if (type == "traffic_monitor_collector" &&
        (!payload.contains("action") || !payload.at("action").is_string() ||
         (trim(payload.at("action").get<std::string>()) != "install" &&
          trim(payload.at("action").get<std::string>()) != "upgrade" &&
          trim(payload.at("action").get<std::string>()) != "uninstall")))
        return domain_validation_error("action 必须是 install、upgrade 或 uninstall", "invalid_traffic_action");
    if (type == "traffic_monitor_import" &&
        (!payload.contains("rows") || !valid_rows(payload.at("rows"))))
        return domain_validation_error("rows 必须是 [{date, up_bytes, down_bytes}] 非负整数数组", "invalid_rows");
    if (type == "refresh_traffic") {
        WebCommandProcessResult out;
        out.result = {{"ok", true}, {"action", "refresh_queued"},
                      {"event_id", payload.value("event_id", std::uint64_t(0))},
                      {"reason", ""}, {"http_status", 200}};
        return out;
    }
    if (type == "traffic_monitor_relaunch") {
        // 经 TrafficAgentPort 促订阅线程重跑一轮; 无接缝 / 无订阅线程 -> 诚实 409 降级, 不伪造 accepted。
        if (!deps.traffic_agent || !deps.traffic_agent->request_relaunch())
            return cmd_fail(409, "当前来源不是工具或 WEB 未就绪, 无订阅线程可促拉起", "relaunch_conflict");
        WebCommandProcessResult out;
        out.result = {{"ok", true}, {"accepted", true}, {"http_status", 200}};
        return out;
    }
    if (type == "traffic_monitor_claim") {
        // 经 ClaimLauncherPort 定位 + 有界前台执行; 不经工具 HTTP 控制面(对齐 Python D4/D5)。
        const char* kMissing = "未找到 claim 启动器(claim.cmd/claim.sh): 当前工具安装缺人工易主入口, 请升级工具后重试";
        if (!deps.claim_launcher) return cmd_fail(502, kMissing, "claim_launcher_missing");
        const auto cfg = current_config(deps);
        const bool cpp = provider_of(deps) == "global_traffic_monitor_cpp";
        std::string tool_exe, tool_dir;
        if (cfg) {
            if (cpp) {
                tool_exe = cfg->traffic_source.global_traffic_monitor_cpp.tool_exe;
                tool_dir = cfg->traffic_source.global_traffic_monitor_cpp.tool_dir;
            } else {
                tool_exe = cfg->traffic_source.global_traffic_monitor.tool_exe;
                tool_dir = cfg->traffic_source.global_traffic_monitor.tool_dir;
            }
        }
        const std::string launcher = deps.claim_launcher->resolve_claim(tool_exe, tool_dir, cpp);
        if (launcher.empty()) return cmd_fail(502, kMissing, "claim_launcher_missing");
        const ClaimLaunchResult result = deps.claim_launcher->run(launcher);
        if (!result.ok) {
            const std::string detail = result.output.empty()
                ? "重登记被拒绝(退出码 " + std::to_string(result.exit_code) + ")" : result.output;
            return cmd_fail(409, detail, "claim_rejected");
        }
        WebCommandProcessResult out;
        out.result = {{"ok", true}, {"exit_code", result.exit_code}, {"output", result.output}, {"http_status", 200}};
        return out;
    }
    if (!deps.tool_call) return cmd_fail(501, kToolDisabled, "traffic_monitor_tool_unavailable");
    // 写端点前置闸(对齐 Python _ready_endpoint): 工具未就绪 -> 502 附 state/原因, 不进工具代理。
    {
        HttpResponse gate_error;
        if (!ready_endpoint(deps, gate_error)) {
            const Json body = parse_body(gate_error.body);
            return cmd_fail(gate_error.status, body.value("detail", std::string()), "tool_not_ready");
        }
    }
    std::string method = "POST", path;
    Json tool_payload = Json::object();
    if (type == "traffic_monitor_config") { method = "PUT"; path = "/config"; tool_payload = payload.at("config"); }
    else if (type == "traffic_monitor_autostart") { path = "/autostart"; tool_payload = {{"action", trim(payload.value("action", std::string()))}}; }
    else if (type == "traffic_monitor_shutdown") path = "/shutdown";
    else if (type == "traffic_monitor_collector") { path = "/collector"; tool_payload = {{"action", trim(payload.value("action", std::string()))}}; }
    else if (type == "traffic_monitor_import") { path = "/import"; tool_payload = {{"rows", payload.at("rows")}}; }
    else return cmd_fail(400, "暂不支持的 Web 命令类型: " + type, "unsupported_command");
    HttpResponse response;
    try { response = deps.tool_call(method, path, tool_payload); }
    catch (const std::exception& e) { return cmd_fail(502, std::string("工具控制面不可达: ") + e.what(), "tool_unreachable"); }
    catch (...) { return cmd_fail(502, "工具控制面不可达", "tool_unreachable"); }
    Json body = parse_body(response.body);
    if (!body.is_object()) body = Json::object();
    const int code = response.status;
    if ((type == "traffic_monitor_collector") ? code == 202 : code == 200) {
        WebCommandProcessResult out;
        out.http_status = code; out.result = std::move(body); out.result["http_status"] = code;
        return out;
    }
    const bool p400 = code == 400 && type != "traffic_monitor_shutdown";
    const bool p501 = code == 501 && (type == "traffic_monitor_autostart" || type == "traffic_monitor_collector");
    const int status = p400 ? 400 : (p501 ? 501 : 502);
    const std::string err_code = p400 ? "tool_validation_error" : (p501 ? "tool_platform_unsupported" : "tool_proxy_failed");
    std::string detail = error_text(body, code);
    if (status == 502) detail = "工具返回 " + std::to_string(code) + ": " + detail;
    return cmd_fail(status, detail, err_code);
}

void register_traffic_monitor_routes(WebRouteDispatcher& dispatcher) {
    auto gate = std::make_shared<NotifyGate>();
    dispatcher.add("GET", "/api/traffic/monitor/status",
                   [](const contracts::HttpRequest&, const WebRouteDeps& deps) {
                       return route_json_response(200, status_payload(deps));
                   });
    dispatcher.add("PUT", "/api/traffic/monitor/config",
                   [](const contracts::HttpRequest& request, const WebRouteDeps& deps) {
                       Json body; HttpResponse error;
                       if (!request_body(request.body, body, error)) return error;
                       if (!body.contains("config") || !body.at("config").is_object())
                           return fail(400, "config 必须是对象(工具配置全量载荷)", "invalid_traffic_config");
                       return dispatch_web_write(deps, "traffic_monitor_config", {{"config", body.at("config")}});
                   });
    dispatcher.add("POST", "/api/traffic/monitor/autostart",
                   [](const contracts::HttpRequest& request, const WebRouteDeps& deps) {
                       Json body; HttpResponse error;
                       if (!request_body(request.body, body, error)) return error;
                       const std::string action = body.contains("action") && body.at("action").is_string()
                                                      ? trim(body.at("action").get<std::string>()) : "";
                       if (action != "install" && action != "uninstall")
                           return fail(400, "action 必须是 install 或 uninstall", "invalid_traffic_action");
                       return dispatch_web_write(deps, "traffic_monitor_autostart", {{"action", action}});
                   });
    for (const char* path : {"/api/traffic/monitor/relaunch", "/api/traffic/monitor/shutdown",
                             "/api/traffic/monitor/claim"}) {
        const std::string command = std::string("traffic_monitor_") + (std::string(path).find("relaunch") != std::string::npos
            ? "relaunch" : std::string(path).find("shutdown") != std::string::npos ? "shutdown" : "claim");
        dispatcher.add("POST", path, [command](const contracts::HttpRequest&, const WebRouteDeps& deps) {
            return dispatch_web_write(deps, command, Json::object());
        });
    }
    dispatcher.add("POST", "/api/traffic/monitor/collector",
                   [](const contracts::HttpRequest& request, const WebRouteDeps& deps) {
                       Json body; HttpResponse error;
                       if (!request_body(request.body, body, error)) return error;
                       const std::string action = body.contains("action") && body.at("action").is_string()
                                                      ? trim(body.at("action").get<std::string>()) : "";
                       if (action != "install" && action != "upgrade" && action != "uninstall")
                           return fail(400, "action 必须是 install、upgrade 或 uninstall", "invalid_traffic_action");
                       return dispatch_web_write(deps, "traffic_monitor_collector", {{"action", action}});
                   });
    dispatcher.add("POST", "/api/traffic/monitor/import",
                   [](const contracts::HttpRequest& request, const WebRouteDeps& deps) {
                       Json body; HttpResponse error;
                       if (!request_body(request.body, body, error)) return error;
                       Json rows = Json::array();
                       if (!body.contains("rows") || body.at("rows").is_null()) {
                           const auto cfg = current_config(deps);
                           const std::string dat = cfg ? trim(cfg->traffic_source.traffic_monitor.dat_path) : "";
                           if (dat.empty())
                               return fail(400, "未配置 traffic_source.traffic_monitor.dat_path, 无法读取 GTM 历史", "missing_dat_path");
                           const std::string data_dir =
                               cfg && cfg->runtime ? cfg->runtime->data_dir : deps.backup_dir;
                           if (!safe_dat_path(dat, data_dir))
                               return fail(400, "dat_path 含非法路径穿越或控制字符", "invalid_dat_path");
                           std::string read_error;
                           if (!read_legacy_dat(dat, rows, read_error))
                               return fail(502, read_error, "dat_read_failed");
                       } else rows = body.at("rows");
                       if (!valid_rows(rows))
                           return fail(400, "rows 必须是 [{date, up_bytes, down_bytes}] 非负整数数组", "invalid_rows");
                       return dispatch_web_write(deps, "traffic_monitor_import", {{"rows", rows}});
                   });
    dispatcher.add("POST", kNotifyPath,
                   [gate](const contracts::HttpRequest& request, const WebRouteDeps& deps) {
                       if (request.body.empty() || trim(request.body) == "null")
                           return fail(400, "事件体必须是 JSON 对象", "invalid_traffic_event");
                       Json body; HttpResponse error;
                       if (!request_body(request.body, body, error)) return error;
                       Json event; std::string invalid;
                       if (!parse_notify_event(body, event, invalid))
                           return fail(400, invalid, "invalid_traffic_event");
                       const auto cfg = current_config(deps);
                       const std::uint64_t event_id = event.at("event_id").get<std::uint64_t>();
                       if (!cfg || !cfg->traffic_source.enabled)
                           return route_json_response(200, {{"ok", true}, {"action", "disabled"}, {"event_id", event_id},
                               {"reason", "traffic_source.enabled=false: 流量来源已关闭"}});
                       if (!is_tool_provider(provider_of(deps)))
                           return route_json_response(200, {{"ok", true}, {"action", "disabled"}, {"event_id", event_id},
                               {"reason", "traffic_source.provider != global_traffic_monitor"}});
                       const auto verdict = gate->verdict(event_id);
                       if (verdict == NotifyGate::Verdict::Duplicate)
                           return route_json_response(200, {{"ok", true}, {"action", "skipped"},
                               {"event_id", event_id}, {"reason", "duplicate"}});
                       if (event.at("day").get<std::string>() != today_iso())
                           return route_json_response(200, {{"ok", true}, {"action", "skipped"},
                               {"event_id", event_id}, {"reason", "stale_day"}});
                       const Json payload = {
                           {"event_id", event_id}, {"day", event.at("day")},
                           {"up_bytes", event.at("up_bytes")}, {"down_bytes", event.at("down_bytes")},
                           {"wan_up_bytes", event.at("wan_up_bytes")}, {"wan_down_bytes", event.at("wan_down_bytes")},
                           {"lan_up_bytes", event.at("lan_up_bytes")}, {"lan_down_bytes", event.at("lan_down_bytes")},
                           {"wan_available", event.at("wan_available")}};
                       HttpResponse response = dispatch_web_write(deps, "refresh_traffic", payload);
                       if (response.status != 200) return response;
                       return route_json_response(200, {{"ok", true}, {"action", "refresh_queued"},
                           {"event_id", event_id}, {"reason", ""},
                           {"cmd_id", parse_body(response.body).value("cmd_id", "")}});
                   });
}
}  // namespace auto_qb::app
