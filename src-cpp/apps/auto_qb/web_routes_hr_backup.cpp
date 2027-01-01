#include "web_routes.hpp"
#include <algorithm>
#include <cctype>
#include <chrono>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <cstdio>
#include <functional>
#include <map>
#include <optional>
#include <regex>
#include <set>
#include <vector>
#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/config_runtime/config_persistence.hpp"
#include "auto_qb/contracts/error_event_ring.hpp"
#include "auto_qb/hr/bencode.hpp"
#include "auto_qb/hr/model.hpp"
#include "auto_qb/hr/module.hpp"
#include "auto_qb/hr/runtime.hpp"
#include "auto_qb/hr/store.hpp"
#include "auto_qb/platform/fs.hpp"
#include "auto_qb/platform/yaml.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/version.hpp"

namespace auto_qb::app {
namespace {
using Json = contracts::WebJson;
using HttpResponse = contracts::HttpResponse;
namespace fs = std::filesystem;
constexpr int kBundleVersion = 1, kSchemaVersion = 8, kHistoryCap = 2000;
constexpr std::size_t kMaxYamlChars = 1000000;
constexpr const char* kKnownSections[] = {"config_yaml", "webui_keys", "gtm"};
constexpr const char* kReadonlySections[] = {"data_dir", "fs", "state_file"};

std::string trim(std::string s) { auto ws = [](unsigned char c) { return std::isspace(c) != 0; };
    while (!s.empty() && ws(static_cast<unsigned char>(s.front()))) s.erase(s.begin());
    while (!s.empty() && ws(static_cast<unsigned char>(s.back()))) s.pop_back(); return s; }
std::string lower_ascii(std::string s) { for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c))); return s; }
std::string err_detail(const HttpResponse& r) { try { return Json::parse(r.body).value("detail", r.body); } catch (const std::exception&) { return r.body; } }
double wall_now() { return std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count(); }
std::string local_time(const char* fmt) { const std::time_t t = std::time(nullptr); struct tm tm{};
#ifdef _WIN32
    localtime_s(&tm, &t);
#else
    localtime_r(&t, &tm);
#endif
    char buf[64]{}; std::strftime(buf, sizeof(buf), fmt, &tm); return buf; }
std::string created_at() { std::string s = local_time("%Y-%m-%dT%H:%M:%S%z");
    if (s.size() >= 5 && (s[s.size() - 5] == '+' || s[s.size() - 5] == '-')) s.insert(s.size() - 2, ":"); return s; }
Json arr(const std::vector<std::string>& v) { Json a = Json::array(); for (const auto& x : v) a.push_back(x); return a; }
std::string join(const std::vector<std::string>& v, const char* sep = "\n") { std::string o;
    for (const auto& x : v) { if (!o.empty()) o += sep; o += x; } return o; }

std::vector<std::string> enabled_sites(const WebRouteDeps& d) {
    std::vector<std::string> out; auto cfg = current_config(d);
    if (!cfg || !cfg->hr_check.enabled) return out;
    for (const auto& [name, s] : cfg->hr_check.sites) if (s.enabled) out.push_back(name);
    std::sort(out.begin(), out.end()); return out; }
bool safe_site_name(const std::string& s) {
    if (s.empty() || s == "." || s == ".." || s.find("..") != std::string::npos) return false;
    for (unsigned char c : s) if (c <= 0x1f || c == 0x7f || c == '/' || c == '\\' || c == '%') return false;
    return true; }
bool check_site(const WebRouteDeps& d, const std::string& site, int missing_status, HttpResponse& err) {
    const auto sites = enabled_sites(d);
    if (safe_site_name(site) && std::find(sites.begin(), sites.end(), site) != sites.end()) return true;
    const std::string verb = missing_status == 404 ? "未接入" : "未启用";
    err = route_error_response(missing_status,
        "站点 " + site + " " + verb + " hr_check(已" + verb + ": [" + join(sites, ", ") + "])",
        missing_status == 404 ? "hr_site_not_found" : "hr_site_disabled");
    return false; }
bool require_hr_enabled(const WebRouteDeps& d, HttpResponse& err) {
    auto cfg = current_config(d);
    if (!cfg || !cfg->hr_check.enabled) { err = route_error_response(400, "HR 在线核实未启用", "hr_disabled"); return false; }
    return true; }
bool require_hr_runtime(const WebRouteDeps& d, HttpResponse& err) {
    if (!d.hr) { err = route_error_response(409, "HR 取数线程未启动", "hr_runtime_unavailable"); return false; }
    return true; }
bool body_object(const std::string& raw, Json& body, HttpResponse& err) {
    body = parse_body(raw);
    if (!body.is_object()) { err = route_error_response(400, "请求体必须是合法 JSON 对象", "invalid_json"); return false; }
    return true; }
bool site_field(const Json& body, std::string& site, HttpResponse& err) {
    if (!body.contains("site") || body.at("site").is_null() || (body.at("site").is_string() && trim(body.at("site").get<std::string>()).empty())) {
        err = route_error_response(400, "缺少 site 参数", "missing_site"); return false; }
    if (!body.at("site").is_string()) { err = route_error_response(400, "site 必须是字符串", "invalid_site"); return false; }
    site = trim(body.at("site").get<std::string>()); return true; }

// ---- HR display helpers: mirror hr.status text contracts from HrSiteData ----
std::string hr_base_dir(const WebRouteDeps& d) { auto c = current_config(d);
    if (c && !c->hr_check.shared_dir.empty()) return c->hr_check.shared_dir;
    if (c && c->runtime && !c->runtime->data_dir.empty()) return c->runtime->data_dir; return "auto-qb-data"; }
std::string stamp_text(double ts) { if (ts <= 0) return "-"; const std::time_t t = static_cast<std::time_t>(ts);
    struct tm tm{};
#ifdef _WIN32
    localtime_s(&tm, &t);
#else
    localtime_r(&t, &tm);
#endif
    char b[32]{}; std::strftime(b, sizeof(b), "%m-%d %H:%M:%S", &tm); return b; }
std::string duration_text(double sec) { const long long s = static_cast<long long>(std::max(0.0, sec));
    if (s >= 86400) return std::to_string(s / 86400) + "d" + std::to_string(s % 86400 / 3600) + "h";
    if (s >= 3600) return std::to_string(s / 3600) + "h" + std::to_string(s % 3600 / 60) + "m";
    if (s >= 60) return std::to_string(s / 60) + "m" + std::to_string(s % 60) + "s";
    return std::to_string(s) + "s"; }
std::string ago_text(double ts, double now) { return ts > 0 ? duration_text(now - ts) + "前" : "从未"; }
std::string need_seed_text(const std::optional<long long>& sec) { if (!sec) return "-";
    const long long v = std::max(0LL, *sec), d = v / 86400, h = v % 86400 / 3600, m = v % 3600 / 60;
    char b[64]{}; std::snprintf(b, sizeof(b), "%s%02lld:%02lld:%02lld",
        d ? (std::to_string(d) + "天").c_str() : "", h, m, v % 60); return b; }
std::string pick(const std::map<std::string, std::string>& m, const std::string& k) {
    const auto it = m.find(k); return it == m.end() ? k : it->second; }
std::string lane_text(const std::string& l) { static const std::map<std::string, std::string> m =
    {{"A", "考察中"}, {"B", "已达标"}, {"C", "未达标"}, {"D", "已免罪"}}; return pick(m, l); }
std::string lane_status_text(const std::string& s) { static const std::map<std::string, std::string> m =
    {{"ok", "有效"}, {"failed", "失效"}, {"", "-"}}; return pick(m, s); }
std::string source_text(const std::string& s) { static const std::map<std::string, std::string> m =
    {{"absent", "D 免罪"}, {"not-listed", "未列出"}, {"satisfied", "已达标"}}; return pick(m, s); }
std::string blocking_text(const std::string& reason) {
    static const std::map<std::string, std::string> m = {
        {"empty-unconfirmed", "结构完好但清单为 0: 不签发放行 —— 需 --hr-confirm-empty 人工对账一次"},
        {"no-wave", "索引里还没有任何可判数据(先让浏览器扩展跑一轮取数)"},
        {"retry-after", "数据已过复用窗(可点『立即拉取』提前)"},
        {"disabled", "HR 在线核实未启用"},
        {"corrupt-file", "站点文件损坏, 见诊断信息"}};
    return reason.empty() ? "" : pick(m, reason); }
std::pair<std::string, std::string> channel_status(
        const std::shared_ptr<const contracts::ConfigView>& cfg,
        const hr::HrSiteData& data, double now) {
    static const std::map<std::string, std::string> texts = {
        {"ok", "正常"}, {"silent", "静默(长期没有健康波)"}, {"disabled", "未启用"},
        {"no-permission", "扩展未授权该站点(去扩展选项页授权)"},
        {"network", "扩展连不上站点网络(查浏览器网络/代理)"}};
    if (!cfg || !cfg->hr_check.channel.enabled) return {"disabled", "未启用"};
    std::string state = "ok";
    const auto& last = data.channel_last_error;
    if (last.is_object()) {
        const std::string kind = last.value("kind", std::string());
        double ts = 0;
        try {
            if (last.at("ts").is_number()) ts = last.at("ts").get<double>();
            else if (last.at("ts").is_string()) ts = std::stod(last.at("ts").get<std::string>());
        } catch (const std::exception&) { ts = 0; }
        if ((kind == "no-permission" || kind == "network") && ts > data.wave.healthy_ts) state = kind;
    }
    if (state == "ok" && (data.wave.healthy_ts <= 0 || now - data.wave.healthy_ts > 6 * 3600.0))
        state = "silent";
    return {state, pick(texts, state)}; }
const std::pair<std::string, std::string>& history_badge(const hr::HrHistoryEvent& e) {
    static const std::map<std::string, std::pair<std::string, std::string>> m = {
        {"refreshed", {"完成", "ok"}}, {"partial", {"部分·截断", "warn"}},
        {"waiting", {"拦下·未到时刻", "dim"}}, {"no-channel", {"通道不可用", "err"}},
        {"error", {"失败", "err"}}, {"skipped-locked", {"锁忙", "dim"}}};
    static const std::pair<std::string, std::string> confirm{"对账", "blue"};
    if (e.kind == "confirm_empty") return confirm;
    const auto it = m.find(e.action);
    if (it != m.end()) return it->second;
    thread_local std::pair<std::string, std::string> unknown{"", "dim"};
    unknown.first = e.action; return unknown; }

Json status_json(const std::string& site, const hr::HrSiteData& data,
                 const std::string& read_error, const WebRouteDeps& d, double now) {
    auto cfg = current_config(d); double refresh = 0, idle = 0; bool sc_enabled = false;
    if (cfg) { const auto it = cfg->hr_check.sites.find(site);
        if (it != cfg->hr_check.sites.end()) { sc_enabled = it->second.enabled;
            refresh = it->second.refresh_interval; idle = it->second.idle_refresh_interval; } }
    const bool enabled = cfg && cfg->hr_check.enabled && sc_enabled;
    const double interval = data.wave.idle_mode ? idle : refresh;
    const double next_at = data.wave.healthy_ts > 0 && interval > 0 ? data.wave.healthy_ts + interval : 0;
    const bool stale = data.expires_at > 0 && now > data.expires_at;
    Json lanes = Json::array(); std::string lanes_text;
    for (const char* ln : {"A", "B", "C"}) {
        const auto it = data.wave.lanes.find(ln);
        if (it == data.wave.lanes.end()) { lanes_text += std::string(ln) + ":无 "; continue; }
        const auto& st = it->second; const std::string lt = lane_text(ln), sst = lane_status_text(st.status);
        std::string text = lt + " " + sst + ": " + std::to_string(st.pages) + " 页 / " + std::to_string(st.rows) + " 行" +
            (st.full_depth ? "(全深度)" : "") + (st.count_claim ? " / 声明 " + std::to_string(*st.count_claim) + " 行" : "") +
            (st.count_match && !*st.count_match ? " 对不平" : "") + (st.detail.empty() ? "" : ", " + st.detail) +
            (st.fail_streak > 1 ? ", 连续失效 " + std::to_string(st.fail_streak) + " 波" : "");
        lanes.push_back({{"lane", ln}, {"status", st.status}, {"status_text", sst}, {"lane_text", lt},
            {"wave_ts", st.wave_ts}, {"pages", st.pages}, {"rows", st.rows}, {"cutoff_done", st.cutoff_done},
            {"full_depth", st.full_depth}, {"fail_streak", st.fail_streak},
            {"count_claim", st.count_claim ? Json(*st.count_claim) : Json(nullptr)},
            {"count_match", st.count_match ? Json(*st.count_match) : Json(nullptr)},
            {"detail", st.detail}, {"text", text}});
        lanes_text += std::string(ln) + ":" + (st.status == "ok" ? "[x]" : st.status == "failed" ? "x" : "-") +
            std::to_string(st.pages) + "页" + std::to_string(st.rows) + "行" +
            (st.full_depth ? "(全深度)" : "") + " "; }
    int active_count = 0, pending = 0, observing = 0;
    std::map<std::string, int> lc;
    for (const auto& [_, e] : data.index) {
        lc[e.lane]++; if (!e.active) continue; active_count++;
        if (e.infohash_v1.empty() && e.infohash_v2.empty()) pending++;
        if (e.lane == "A" && e.missing_streak > 0) observing++; }
    bool attested = data.wave.zero_rows;
    for (const auto& [_, st] : data.wave.lanes)
        if (!st.count_claim || *st.count_claim != 0) attested = false;
    const int day_max = cfg ? cfg->hr_check.max_requests_per_day : 0;
    const int day = data.rate.day_window == local_time("%Y-%m-%d") ? data.rate.day_count : 0;
    const int left = std::max(0, day_max - day);
    const double min_interval = cfg ? cfg->hr_check.min_interval : 0;
    const std::time_t t = static_cast<std::time_t>(now); struct tm tm{};
#ifdef _WIN32
    localtime_s(&tm, &t);
#else
    localtime_r(&t, &tm);
#endif
    struct tm day_start = tm; day_start.tm_hour = day_start.tm_min = day_start.tm_sec = 0;
    const std::time_t reset = static_cast<std::time_t>(std::mktime(&day_start)) + 86400;
    std::string fresh = "上次取波 " + ago_text(data.fetched_at, now) + " · 最近健康波 " + ago_text(data.wave.healthy_ts, now);
    if (data.expires_at > 0) fresh += " · 复用窗至 " + stamp_text(data.expires_at) + (stale ? "(已过)" : "");
    if (next_at > 0) fresh += " · 下次核对清单 " + stamp_text(next_at) + (data.wave.idle_mode ? "(稳态降频)" : "");
    std::string retention = data.wave.retention_ratio < 0 ? "不适用(上波无 A 档行)"
        : ("上波 A 档 " + std::to_string(data.wave.prev_a_tids.size()) + " 行, 本波留存率 " +
           std::to_string(static_cast<int>(data.wave.retention_ratio * 100)) + "%, " +
           (data.wave.retention_ok ? "正常" : "WARN: 不达标(批量未列出签发已冻结)"));
    std::string reason;
    if (d.hr && cfg && cfg->hr_check.sites.count(site))
        reason = d.hr->build_view(site, cfg->hr_check.sites.at(site), data, enabled, now).blocking_reason;
    Json lane_counts = Json::object(); for (const auto& [k, v] : lc) lane_counts[k] = v;
    const auto ch = channel_status(cfg, data, now);
    return {{"site", site}, {"enabled", enabled}, {"listing", sc_enabled && cfg ? cfg->hr_check.sites.at(site).listing : ""},
        {"now", now}, {"channel_state", ch.first}, {"channel_text", ch.second},
        {"revision", data.revision}, {"file_path", (hr::hr_dir(hr_base_dir(d)) / (site + ".json")).string()},
        {"read_error", read_error}, {"fetched_at", data.fetched_at}, {"healthy_ts", data.wave.healthy_ts},
        {"expires_at", data.expires_at}, {"next_wave_at", next_at}, {"refresh_interval", interval},
        {"idle_mode", data.wave.idle_mode}, {"stale", stale}, {"fresh_text", fresh},
        {"lanes", std::move(lanes)}, {"lanes_text", trim(lanes_text)},
        {"releases_enabled", data.wave.releases_enabled}, {"zero_rows", data.wave.zero_rows},
        {"empty_confirmed", data.empty_confirmed_at > 0}, {"count_attested_empty", attested},
        {"retention_text", retention}, {"notes", data.wave.notes},
        {"writer_instance", data.writer_instance}, {"writer_heartbeat", data.writer_heartbeat},
        {"index_total", static_cast<int>(data.index.size())}, {"index_active", active_count},
        {"lane_counts", std::move(lane_counts)}, {"pending_infohash", pending},
        {"backfill_ratio", active_count ? static_cast<double>(active_count - pending) / active_count : 0.0},
        {"managed", lc.count("A") ? lc.at("A") : 0},
        {"keys", static_cast<int>(data.index.size()) - (lc.count("A") ? lc.at("A") : 0)},
        {"downloaded", static_cast<int>(data.downloaded.size())}, {"fails", static_cast<int>(data.fails.size())},
        {"verified", static_cast<int>(data.verified.size())}, {"observing", observing},
        {"quota", {{"day", day}, {"day_max", day_max}, {"left", left}, {"last_fetch_ts", data.rate.last_fetch_ts},
                   {"min_interval", min_interval}, {"next_reset", static_cast<double>(reset)},
                   {"text", "今天 " + std::to_string(day) + "/" + std::to_string(day_max) + "(零点重置) · 还能取 " +
                            std::to_string(left) + " 次 · 最近请求 " + ago_text(data.rate.last_fetch_ts, now) +
                            " · 最小间隔 " + std::to_string(min_interval) + "s"}}},
        {"allow_window", cfg ? cfg->hr_check.allow_window : ""}, {"blocking", blocking_text(reason)}}; }
Json entry_rows_json(const hr::HrSiteData& data, const WebRouteDeps& d) {
    std::set<std::string> local;
    if (d.store) for (const auto& t : *d.store->snapshot())
        for (const auto& h : {t.hash_v1, t.hash_v2}) if (!h.empty()) local.insert(lower_ascii(h));
    std::vector<const hr::HrEntry*> entries; for (const auto& [_, e] : data.index) entries.push_back(&e);
    std::sort(entries.begin(), entries.end(), [](const hr::HrEntry* a, const hr::HrEntry* b) {
        if (a->lane != b->lane) return a->lane < b->lane;
        return a->downloaded_bytes.value_or(0) > b->downloaded_bytes.value_or(0); });
    Json rows = Json::array();
    for (const auto* e : entries) {
        const hr::HrVerified* ver = nullptr;
        for (const auto& h : {e->infohash_v1, e->infohash_v2})
            if (!h.empty() && data.verified.count(h)) { ver = &data.verified.at(h); break; }
        const bool present = (!e->infohash_v1.empty() && local.count(lower_ascii(e->infohash_v1))) ||
                             (!e->infohash_v2.empty() && local.count(lower_ascii(e->infohash_v2)));
        rows.push_back({{"tid", e->tid}, {"dl_id", e->dl_id ? Json(*e->dl_id) : Json(nullptr)},
            {"name", e->name}, {"lane", e->lane}, {"lane_text", lane_text(e->lane)},
            {"uploaded_bytes", e->uploaded_bytes ? Json(*e->uploaded_bytes) : Json(nullptr)},
            {"downloaded_bytes", e->downloaded_bytes ? Json(*e->downloaded_bytes) : Json(nullptr)},
            {"ratio", e->ratio ? Json(*e->ratio) : Json(nullptr)},
            {"need_seed_seconds", e->need_seed_seconds ? Json(*e->need_seed_seconds) : Json(nullptr)},
            {"need_seed_text", need_seed_text(e->need_seed_seconds)},
            {"infohash_v1", e->infohash_v1}, {"infohash_v2", e->infohash_v2},
            {"verified_ts", ver ? Json(ver->verified_ts) : Json(0.0)},
            {"verified_source", ver ? Json(ver->source) : Json("")},
            {"verified_source_text", ver ? source_text(ver->source) : "未核实"},
            {"done_iso", e->done_iso ? Json(*e->done_iso) : Json(nullptr)},
            {"active", e->active}, {"missing_streak", e->missing_streak},
            {"first_seen", e->first_seen}, {"last_seen", e->last_seen},
            {"local_present", present}}); }
    return rows; }
Json history_row_json(const hr::HrHistoryEvent& e, const std::string& site) {
    static const std::map<std::string, std::string> kinds =
        {{"wave", "取数波"}, {"defer", "立即拉取被拦"}, {"confirm_empty", "人工对账"}};
    static const std::map<std::string, std::string> triggers =
        {{"auto", "自动"}, {"manual", "立即"}, {"confirm", "对账"}};
    const auto& badge = history_badge(e);
    Json lanes = Json::array();
    for (const auto& raw : e.lanes) if (raw.is_object()) {
        const std::string ln = raw.value("lane", std::string()), st = raw.value("status", std::string());
        lanes.push_back({{"lane", ln}, {"lane_text", lane_text(ln)}, {"status", st},
            {"status_text", lane_status_text(st)}, {"pages", raw.value("pages", 0)},
            {"rows", raw.value("rows", 0)}, {"detail", raw.value("detail", std::string())}}); }
    return {{"ts", e.ts}, {"ts_text", stamp_text(e.ts)}, {"site", site},
        {"kind", e.kind}, {"kind_text", pick(kinds, e.kind)},
        {"trigger", e.trigger}, {"trigger_text", pick(triggers, e.trigger)},
        {"action", e.action}, {"result_text", badge.first}, {"result_tone", badge.second},
        {"reason", e.reason}, {"reason_kind", e.reason_kind},
        {"pages", e.pages}, {"rows", e.rows}, {"torrents_ok", e.torrents_ok},
        {"torrents_fail", e.torrents_fail}, {"verified", e.verified},
        {"elapsed_s", e.elapsed_s}, {"elapsed_text", duration_text(e.elapsed_s)},
        {"lanes", std::move(lanes)}, {"notes", e.notes}, {"by", e.by}}; }

std::string keys_path(const WebRouteDeps& d) {
    auto cfg = current_config(d);
    const std::string sf = cfg && cfg->runtime ? cfg->runtime->state_file : "auto-qb-data/state.json";
    const auto pos = sf.find_last_of("/\\");
    return (pos == std::string::npos ? std::string(".") : sf.substr(0, pos)) + "/webui-keys.json"; }
Json keys_doc(const WebRouteDeps& d) {
    const std::string p = keys_path(d);
    for (const std::string& c : {p, p + ".bak"}) { std::ifstream in(c); if (!in) continue;
        try { Json j = Json::parse(in);
            if (j.is_object() && j.contains("schema_version") && j.at("schema_version").is_number_integer() &&
                j.at("schema_version").get<std::int64_t>() == 1 && j.contains("template") &&
                j.at("template").is_string() && !j.at("template").get<std::string>().empty() &&
                j.contains("overrides") && j.at("overrides").is_object())
                return {{"schema_version", 1}, {"template", j.at("template")}, {"overrides", j.at("overrides")}};
        } catch (const std::exception&) {} }
    return {{"schema_version", 1}, {"template", "aqb-default"}, {"overrides", Json::object()}}; }
bool valid_keys_doc(const Json& doc, Json& clean) {
    static const std::regex kKeyRe(R"(^(Ctrl\+)?(Alt\+)?(Shift\+)?(Meta\+)?[A-Z][A-Za-z0-9]*$)");
    if (!doc.is_object()) return false;
    auto sv = doc.find("schema_version"), tp = doc.find("template"), ov = doc.find("overrides");
    if (sv == doc.end() || !sv->is_number_integer() || sv->get<std::int64_t>() != 1 ||
        tp == doc.end() || !tp->is_string() || tp->get<std::string>().empty() ||
        ov == doc.end() || !ov->is_object()) return false;
    Json out = Json::object();
    for (auto it = ov->begin(); it != ov->end(); ++it) { if (!it->is_string()) return false;
        const std::string v = it->get<std::string>();
        if (!v.empty() && !std::regex_match(v, kKeyRe)) return false; out[it.key()] = v; }
    clean = {{"schema_version", 1}, {"template", *tp}, {"overrides", std::move(out)}}; return true; }
// F2/F20/F23: shared normalized schema-sensitive key predicate (app.cpp).
bool export_sensitive_key(const std::string& key) { return is_sensitive_config_key(key); }
bool looks_like_secret_token(const std::string& s) {
    if (s.size() < 16) return false;
    int alnum = 0, letters = 0, digits = 0;
    for (unsigned char c : s) {
        if (std::isalnum(c)) ++alnum;
        if (std::isalpha(c)) ++letters;
        if (std::isdigit(c)) ++digits;
        else if (c != '-' && c != '_' && c != '.' && c != '+' && c != '/' && c != '=') return false; }
    return alnum >= 16 && letters > 0 && digits > 0; }
std::string mask_url_segment(const std::string& s) {
    static const std::vector<std::string> words = {
        "token", "secret", "key", "apikey", "password", "passwd", "passkey",
        "auth", "sig", "webhook", "credential"};
    const auto lower = lower_ascii(s);
    for (const auto& w : words) if (lower.find(w) != std::string::npos) return "***";
    return looks_like_secret_token(s) ? "***" : s; }
std::string sanitize_export_url(const std::string& value) {
    const auto scheme = value.find("://");
    if (scheme == std::string::npos) return value;
    const auto start = scheme + 3;
    const auto end = value.find_first_of("/?#", start);
    const std::size_t auth_end = end == std::string::npos ? value.size() : end;
    const auto at = value.rfind('@', auth_end);
    std::string out = value.substr(0, scheme + 3);
    if (at != std::string::npos && at > start) out += "***@" + value.substr(at + 1, auth_end - at - 1);
    else out += value.substr(start, auth_end - start);
    const std::string tail = end == std::string::npos ? "" : value.substr(end);
    std::string out_tail, cur;
    auto flush = [&]() {
        if (cur.empty()) return;
        const auto eq = cur.find('=');
        if (eq != std::string::npos) {
            const std::string val = cur.substr(eq + 1);
            if (!val.empty() && val != "***" &&
                (export_sensitive_key(lower_ascii(cur.substr(0, eq))) || mask_url_segment(val) == "***"))
                out_tail += cur.substr(0, eq + 1) + "***";
            else out_tail += cur;
        } else out_tail += mask_url_segment(cur);
        cur.clear(); };
    for (char c : tail) {
        if (c == '/' || c == '?' || c == '&' || c == '#') { flush(); out_tail += c; }
        else cur += c; }
    flush();
    return out + out_tail; }
// F21: propagate sensitivity into nested objects/arrays so credential subtrees
// never leak scalar leaves; URLs under a sensitive key are URL-sanitized.
void mask_export_node(Json& node, bool sensitive = false) {
    if (node.is_object()) {
        for (auto it = node.begin(); it != node.end(); ++it) {
            const bool child_sensitive = sensitive || export_sensitive_key(it.key());
            if (it->is_string()) {
                const std::string v = it->get<std::string>();
                if (child_sensitive && !v.empty())
                    *it = v.find("://") != std::string::npos ? Json(sanitize_export_url(v)) : Json("********");
                else if (v.find("://") != std::string::npos) *it = sanitize_export_url(v);
            } else mask_export_node(*it, child_sensitive); }
    } else if (node.is_array()) for (auto& item : node) mask_export_node(item, sensitive); }
Json export_config_yaml(const WebRouteDeps& d, HttpResponse& err) {
    err.status = 0;
    std::error_code ec;
    if (d.config_path.empty() || !fs::is_regular_file(d.config_path, ec)) return "";
    try { Json tree = platform::parse_yaml_file(d.config_path); mask_sensitive_config(tree);
        mask_export_node(tree, false); return tree.dump(2, ' ', false);
    } catch (const std::exception& e) {
        err = route_error_response(500, std::string("配置文件掩码化失败(bundle 导出中止): ") +
                                           contracts::ErrorEventRing::sanitize(e.what()), "config_mask_failed");
        return nullptr; } }

// Pure-memory precheck of submitted sections; fatal=400/500, errors aggregate into 422 without disk writes.
void precheck_sections(const WebRouteDeps& d, const Json& body, Json& config_doc, Json& keys_clean,
                       std::vector<std::string>& errors, std::vector<Json>& skipped,
                       std::vector<std::string>& warnings, HttpResponse& fatal) {
    if (!body.is_object()) { fatal = route_error_response(400, "body 必须是对象", "invalid_json"); return; }
    if (body.contains("bundle_version") && !body.at("bundle_version").is_null()) {
        const auto& v = body.at("bundle_version");
        if (v.is_boolean() || !v.is_number_integer()) {
            fatal = route_error_response(400, "bundle_version 必须是整数", "invalid_bundle_version"); return; }
        if (v.get<std::int64_t>() > kBundleVersion) {
            fatal = route_error_response(422, "bundle 版本(v" + std::to_string(v.get<std::int64_t>()) +
                ")高于本机(v1) —— 请先升级本机程序后再导入", "bundle_version_too_new"); return; } }
    const auto sections = body.find("sections");
    const char* bad_sections = "sections 必须是对象且至少勾选一个已知段(config_yaml/webui_keys/gtm)";
    if (sections == body.end() || !sections->is_object()) {
        fatal = route_error_response(400, bad_sections, "invalid_sections"); return; }
    bool known = false;
    for (const char* k : kKnownSections) if (sections->contains(k)) known = true;
    if (!known) { fatal = route_error_response(400, bad_sections, "invalid_sections"); return; }
    std::vector<std::string> unknown;
    for (auto it = sections->begin(); it != sections->end(); ++it) {
        bool hit = false; for (const char* k : kKnownSections) if (it.key() == k) hit = true;
        if (!hit) unknown.push_back(it.key()); }
    if (!unknown.empty()) { std::sort(unknown.begin(), unknown.end());
        warnings.push_back("未知 section 已忽略(向前兼容): " + join(unknown, ", ")); }
    if (sections->contains("config_yaml")) {
        const auto& text = sections->at("config_yaml");
        if (!text.is_string()) errors.push_back("config_yaml: 段必须是字符串");
        else if (trim(text.get<std::string>()).empty()) {
            const std::string reason = "config_yaml 段为空串(bundle 不含该面), 已跳过";
            skipped.push_back({{"section", "config_yaml"}, {"reason", reason}}); warnings.push_back(reason);
        } else if (text.get<std::string>().size() > kMaxYamlChars) {
            errors.push_back("config_yaml: 文本超长(上限 1000000 字符), 已拒");
        } else {
            try { config_doc = platform::parse_yaml_string(text.get<std::string>()); }
            catch (const std::exception&) { fatal = route_error_response(500, "bundle config_yaml 解析失败: YamlError",
                                                                       "bundle_yaml_parse_failed"); return; }
            if (!config_doc.is_object()) { errors.push_back("config_yaml: bundle 段不是映射文档, 无可导入内容"); config_doc = nullptr; }
            else if (!config_doc.contains("config") || !config_doc.at("config").is_object() || config_doc.at("config").empty()) {
                errors.push_back("config_yaml: bundle 段缺 config(或为空映射/非映射), 无可导入内容 —— 整份替换语义下拒绝, 以免静默重置本机配置");
                config_doc = nullptr;
            } else if (config_doc.at("config").contains("schema_version")) {
                const auto sv = json_int_param(config_doc.at("config").at("schema_version"));
                if (sv && *sv > kSchemaVersion) {
                    errors.push_back("config_yaml: config schema_version 高于本机(v8), 请先升级本机程序"); config_doc = nullptr; } } } }
    if (sections->contains("webui_keys") && !valid_keys_doc(sections->at("webui_keys"), keys_clean)) {
        errors.push_back("webui_keys: 结构不符 —— 需要 {schema_version: 1, template: 非空串, overrides: {action_id: 归一化串或空串}}");
        keys_clean = nullptr; }
}
bool has_residual_sentinel(const Json& node, std::vector<std::string>& found, const std::string& path = {}) {
    if (node.is_string()) { const std::string v = node.get<std::string>();
        if (v == "********" || v.find("***@") != std::string::npos ||
            (v.find("://") != std::string::npos && v.find("***") != std::string::npos)) {
            found.push_back(path); return true; } return false; }
    bool any = false;
    if (node.is_object()) {
        for (auto it = node.begin(); it != node.end(); ++it)
            if (has_residual_sentinel(*it, found, path.empty() ? it.key() : path + "." + it.key())) any = true;
    } else if (node.is_array()) {
        for (std::size_t i = 0; i < node.size(); ++i)
            if (has_residual_sentinel(node[i], found, path + "[" + std::to_string(i) + "]")) any = true;
    }
    return any; }
WebCommandProcessResult import_error(int status, const std::string& code, const std::string& detail) {
    WebCommandProcessResult o; o.http_status = status; o.error_code = code; o.error = detail;
    o.result = {{"detail", detail}, {"http_status", status}, {"error_code", code}, {"code", code}}; return o; }

struct SiteRead { hr::HrSiteData data; std::string error; };
SiteRead read_site(const WebRouteDeps& d, const std::string& site) {
    hr::HrSiteStore store(hr_base_dir(d), site);
    auto r = store.read();
    return {std::move(r.data), r.error}; }

HttpResponse handle_status(const contracts::HttpRequest&, const WebRouteDeps& d) {
    auto cfg = current_config(d); const double now = wall_now();
    Json pump = d.maintenance_pump_status ? d.maintenance_pump_status() : Json::object();
    if (!cfg || !cfg->hr_check.enabled || !d.hr) return route_json_response(200,
        {{"enabled", false}, {"sites", Json::array()}, {"channel", Json::object()},
         {"pump", pump},
         {"note", !cfg || !cfg->hr_check.enabled ? "HR 在线核实未启用(config.hr_check.enabled=false)" : "取数线程未启动"},
         {"now", now}});
    Json sites = Json::array();
    for (const auto& name : enabled_sites(d)) {
        auto r = read_site(d, name);
        sites.push_back(status_json(name, r.data, r.error, d, now)); }
    Json results = Json::array();
    if (!d.hr_runtime) {
        // 无运行时接线（单测夹具）时维持既有读侧展示口径。
        const auto& ch = cfg->hr_check.channel;
        return route_json_response(200, {{"enabled", true}, {"sites", std::move(sites)}, {"note", ""},
            {"pump", std::move(pump)},
            {"now", now}, {"fetch_enabled", true}, {"worker_running", true},
            {"poll_interval", cfg->hr_check.min_interval}, {"sites_dir", d.hr->hr_data_dir().string()},
            {"shared_dir", cfg->hr_check.shared_dir}, {"writer", ""}, {"view_revision", 0},
            {"channel", {{"enabled", ch.enabled}, {"listening", false}, {"port", ch.port}, {"endpoint", ""},
                         {"token_source", ""}, {"last_contact_ts", 0}, {"silent_for", 0},
                         {"pending", 0}, {"extensions_seen", Json::array()}, {"note", ""}}}}); }
    const auto rt = d.hr_runtime->status();
    for (const auto& r : rt.last_results) results.push_back(r.to_json());
    return route_json_response(200, {{"enabled", true}, {"sites", std::move(sites)}, {"note", rt.note},
        {"pump", std::move(pump)},
        {"now", now}, {"fetch_enabled", rt.fetch_enabled}, {"worker_running", rt.worker_running},
        {"poll_interval", rt.poll_interval > 0 ? rt.poll_interval : cfg->hr_check.min_interval},
        {"sites_dir", d.hr->hr_data_dir().string()},
        {"shared_dir", cfg->hr_check.shared_dir}, {"writer", ""}, {"view_revision", rt.rounds},
        {"rounds", rt.rounds}, {"last_run_ts", rt.last_run_ts}, {"last_results", std::move(results)},
        {"channel", rt.channel.to_json()}}); }
HttpResponse handle_entries(const contracts::HttpRequest& q, const WebRouteDeps& d) {
    HttpResponse err; if (!require_hr_enabled(d, err)) return err;
    const std::string site = q.path_params.empty() ? "" : q.path_params.front();
    if (!check_site(d, site, 404, err)) return err;
    if (!require_hr_runtime(d, err)) return err;
    auto r = read_site(d, site);
    return route_json_response(200, {{"site", site}, {"entries", entry_rows_json(r.data, d)},
        {"read_error", r.error}, {"now", wall_now()}}); }
HttpResponse handle_history(const contracts::HttpRequest& q, const WebRouteDeps& d) {
    HttpResponse err; if (!require_hr_enabled(d, err)) return err;
    if (!require_hr_runtime(d, err)) return err;
    int limit = 300;
    if (q.query.count("limit")) {
        const auto parsed = json_int_param(Json(q.query.at("limit")));
        if (!parsed) return route_error_response(400, "limit 必须是整数", "invalid_limit");
        limit = static_cast<int>(std::max<std::int64_t>(1, std::min<std::int64_t>(*parsed, kHistoryCap))); }
    const std::string site = q.query.count("site") ? trim(q.query.at("site")) : "";
    std::vector<std::string> names;
    if (!site.empty()) { if (!check_site(d, site, 404, err)) return err; names.push_back(site); }
    else names = enabled_sites(d);
    Json rows = Json::array(), read_errors = Json::object();
    for (const auto& name : names) {
        auto r = read_site(d, name);
        if (!r.error.empty()) { read_errors[name] = r.error; continue; }
        for (const auto& ev : r.data.history) rows.push_back(history_row_json(ev, name)); }
    std::sort(rows.begin(), rows.end(), [](const Json& a, const Json& b) { return a.at("ts") > b.at("ts"); });
    if (rows.size() > static_cast<std::size_t>(limit)) rows.erase(rows.begin() + limit, rows.end());
    return route_json_response(200, {{"enabled", true}, {"rows", std::move(rows)},
        {"read_errors", std::move(read_errors)}, {"now", wall_now()}}); }
HttpResponse handle_export(const contracts::HttpRequest&, const WebRouteDeps& d) {
    HttpResponse err; const Json config_yaml = export_config_yaml(d, err); if (err.status != 0) return err;
    Json bundle = {{"format", "auto-qb-config-bundle"}, {"bundle_version", kBundleVersion},
        {"created_at", created_at()}, {"app_version", auto_qb::kVersion},
        {"config_yaml", config_yaml}, {"webui_keys", keys_doc(d)}, {"gtm", nullptr}};
    HttpResponse resp; resp.status = 200; resp.content_type = "application/json";
    resp.body = bundle.dump(2, ' ', false);
    resp.headers["Content-Disposition"] = content_disposition(
        "auto-qb-backup-" + local_time("%Y%m%d-%H%M%S"), "auto-qb-backup", "json");
    return resp; }
HttpResponse handle_import(const contracts::HttpRequest& q, const WebRouteDeps& d) {
    Json config_doc, keys_clean; std::vector<std::string> errors, warnings; std::vector<Json> skipped;
    HttpResponse fatal; fatal.status = 0; const Json body = parse_body(q.body);
    precheck_sections(d, body, config_doc, keys_clean, errors, skipped, warnings, fatal);
    if (fatal.status != 0) return fatal;
    if (!errors.empty()) return route_error_response(422, join(errors), "backup_import_validation_failed");
    return dispatch_web_write(d, "backup_import", {{"sections", body.at("sections")},
        {"warnings", arr(warnings)}, {"skipped", std::move(skipped)}}); }
}  // namespace

const std::set<std::string>& hr_backup_command_names() {
    static const std::set<std::string> names = {"hr_confirm_empty", "hr_refresh", "backup_import"};
    return names; }

WebCommandProcessResult execute_hr_backup_command(
    const contracts::WebCommand& command, const WebRouteDeps& d) {
    WebCommandProcessResult out; const auto& type = command.type; const auto& payload = command.payload;
    if (!hr_backup_command_names().count(type)) return import_error(400, "unsupported_command", "暂不支持的 Web 命令类型: " + type);
    if (!payload.is_object()) return import_error(400, "invalid_payload", "payload 必须是 JSON 对象");
    try {
        if (type == "hr_confirm_empty" || type == "hr_refresh") {
            HttpResponse err; if (!require_hr_runtime(d, err)) return import_error(err.status, "hr_runtime_unavailable", err_detail(err));
            std::vector<std::string> targets;
            if (type == "hr_confirm_empty") {
                std::string site;
                if (!site_field(payload, site, err)) return import_error(err.status, "invalid_site", err_detail(err));
                if (!check_site(d, site, 400, err)) return import_error(err.status, "hr_site_disabled", err_detail(err));
                if (!d.hr->confirm_empty(site)) return import_error(409, "hr_confirm_empty_failed",
                    "写入失败(站点锁被占用或锁自检失败), 稍后再试");
                out.result = {{"ok", true}, {"site", site}}; return out; }
            if (payload.contains("site") && !payload.at("site").is_null()) {
                if (!payload.at("site").is_string()) return import_error(400, "invalid_site", "site 必须是字符串");
                const std::string site = trim(payload.at("site").get<std::string>());
                if (!site.empty()) { if (!check_site(d, site, 400, err))
                    return import_error(err.status, "hr_site_disabled", err_detail(err)); targets.push_back(site); } }
            if (targets.empty()) targets = enabled_sites(d);
            if (d.hr_runtime) {
                if (!d.hr_runtime->running()) return import_error(409, "hr_runtime_unavailable", "取数线程未启动");
                const auto requested = d.hr_runtime->request_refresh(targets);
                if (requested.empty()) return import_error(409, "hr_runtime_unavailable", "无可取数站点");
                out.result = {{"ok", true}, {"requested", arr(requested)},
                              {"note", "已受理, 取数由取数线程执行"}};
                return out; }
            if (!d.hr->refresh(targets) || targets.empty()) return import_error(409, "hr_runtime_unavailable", "取数线程未启动");
            out.result = {{"ok", true}, {"requested", arr(targets)}, {"note", ""}}; return out; }
        Json config_doc, keys_clean; std::vector<std::string> errors, warnings; std::vector<Json> skipped;
        HttpResponse fatal; fatal.status = 0;
        precheck_sections(d, payload, config_doc, keys_clean, errors, skipped, warnings, fatal);
        if (fatal.status != 0) {
            std::string code;
            try { code = Json::parse(fatal.body).value("error_code", std::string()); } catch (...) {}
            return import_error(fatal.status, code.empty() ? "backup_import_validation_failed" : code,
                                err_detail(fatal)); }
        if (!errors.empty()) return import_error(422, "backup_import_validation_failed", join(errors));
        std::vector<std::string> applied; const bool has_config = config_doc.is_object(), has_keys = keys_clean.is_object();
        // F1/F8/F10: snapshot all pre-import bytes (including .bak) so any later failure fully rolls back.
        std::error_code ec;
        const bool config_existed = !d.config_path.empty() && fs::exists(d.config_path, ec);
        const std::string original_config = config_existed ? platform::read_text_file(d.config_path) : "";
        const std::string backup_dir = !d.backup_dir.empty() ? d.backup_dir
            : (current_config(d) && current_config(d)->runtime ? current_config(d)->runtime->data_dir : "");
        const fs::path config_bak = config_runtime::config_backup_path(d.config_path, backup_dir);
        const bool bak_existed = !config_bak.empty() && fs::exists(config_bak, ec);
        const std::string original_bak = bak_existed ? platform::read_text_file(config_bak.string()) : "";
        std::shared_ptr<const contracts::ConfigView> reloaded_config;
        if (has_config) {
            Json disk_tree = Json::object();
            if (config_existed) {
                try { disk_tree = platform::parse_yaml_file(d.config_path); }
                catch (const std::exception&) { return import_error(500, "local_config_parse_failed", "本机配置文件解析失败: YamlError"); } }
            Json& cfg = config_doc.at("config");
            const Json old_cfg = disk_tree.is_object() && disk_tree.contains("config") && disk_tree.at("config").is_object()
                ? disk_tree.at("config") : Json::object();
            for (const char* key : kReadonlySections) {
                if (old_cfg.contains(key) && !old_cfg.at(key).is_null()) cfg[key] = old_cfg.at(key);
                else cfg.erase(key); }
            const auto masked = config_runtime::restore_masked_values(config_doc, disk_tree);
            if (!masked.ok) { std::string detail = "config_yaml: 掩码值无法还原为本机现值, 共 " +
                    std::to_string(masked.missing.size()) + " 处:\n";
                for (std::size_t i = 0; i < masked.missing.size(); ++i)
                    detail += "  [" + std::to_string(i + 1) + "] " + masked.missing[i] + "\n";
                return import_error(422, "mask_restore_failed", detail); }
            std::vector<std::string> residual;
            if (has_residual_sentinel(config_doc, residual)) return import_error(422, "residual_sentinel",
                "config_yaml: 存在未还原的掩码哨兵: " + join(residual, "; "));
            config_doc = config_runtime::strip_none(config_doc);
            const auto validation = config_runtime::validate_config(config_doc);
            if (!validation.empty()) return import_error(422, "config_validation_failed", "config_yaml: " + join(validation, "; "));
            const auto written = config_runtime::write_config_document(d.config_path, backup_dir, config_doc);
            if (!written.ok) return import_error(written.http_status, written.error_code, written.error);
            reloaded_config = written.reloaded.config;
            applied.push_back("config_yaml"); }
        if (has_keys) {
            const std::string path = keys_path(d);
            const bool keys_existed = fs::exists(path, ec);
            const bool keys_bak_existed = fs::exists(path + ".bak", ec);
            const std::string original_keys = keys_existed ? platform::read_text_file(path) : "";
            const std::string original_keys_bak = keys_bak_existed ? platform::read_text_file(path + ".bak") : "";
            auto rollback = [&]() {
                std::vector<std::string> errs;
                auto step = [&](const std::string& label, const std::function<void()>& fn) {
                    try { fn(); } catch (const std::exception& e) {
                        errs.push_back(label + ": " + contracts::ErrorEventRing::sanitize(e.what())); }
                    catch (...) { errs.push_back(label + ": unknown"); } };
                step("config", [&]() {
                    std::error_code ignore;
                    if (config_existed) config_runtime::atomic_write_file(d.config_path, original_config, &ignore);
                    else if (!d.config_path.empty()) fs::remove(d.config_path, ignore); });
                step("config.bak", [&]() {
                    std::error_code ignore;
                    if (bak_existed) config_runtime::atomic_write_file(config_bak, original_bak, &ignore);
                    else if (!config_bak.empty()) fs::remove(config_bak, ignore); });
                step("webui-keys.json", [&]() {
                    std::error_code ignore;
                    if (keys_existed) config_runtime::atomic_write_file(fs::path(path), original_keys, &ignore);
                    else fs::remove(fs::path(path), ignore); });
                step("webui-keys.json.bak", [&]() {
                    std::error_code ignore;
                    if (keys_bak_existed) config_runtime::atomic_write_file(fs::path(path + ".bak"), original_keys_bak, &ignore);
                    else fs::remove(fs::path(path + ".bak"), ignore); });
                return errs; };
            try {
                if (keys_existed) config_runtime::atomic_write_file(fs::path(path + ".bak"), original_keys);
                config_runtime::atomic_write_file(path, keys_clean.dump(2, ' ') + "\n"); }
            catch (const std::exception&) {
                const auto rb_errors = rollback();
                std::string detail = "快捷键配置文件不可写";
                if (!rb_errors.empty()) detail += "; 回滚失败: " + join(rb_errors, "; ");
                return import_error(500, "keys_write_failed", detail); }
            applied.push_back("webui_keys"); }
        // F3: hot-apply imported config to live_config / WebUI / read model (Python _enqueue_reload).
        if (reloaded_config) {
            if (d.live_config) d.live_config->store(reloaded_config);
            if (d.processor) d.processor->notify_config_updated(reloaded_config); }
        if (payload.at("sections").contains("gtm")) skipped.push_back({{"section", "gtm"},
            {"reason", "bundle gtm 段无可用工具代理(C++ 构建离线跳过), 不含该面"}});
        out.result = {{"applied", arr(applied)}, {"skipped", std::move(skipped)}, {"warnings", arr(warnings)}};
        return out;
    } catch (const std::exception& e) {
        return import_error(500, "backup_import_failed", contracts::ErrorEventRing::sanitize(e.what()));
    } catch (...) { return import_error(500, "backup_import_failed", "backup import failed"); }
}

void register_hr_backup_routes(WebRouteDispatcher& d) {
    d.add("POST", "/api/hr/confirm-empty", [](const auto& q, const auto& dep) {
        Json body; HttpResponse err; if (!body_object(q.body, body, err)) return err;
        std::string site; if (!site_field(body, site, err)) return err;
        HttpResponse guard; if (!require_hr_enabled(dep, guard)) return guard;
        if (!check_site(dep, site, 400, guard)) return guard;
        return dispatch_web_write(dep, "hr_confirm_empty", {{"site", site}}); });
    d.add("POST", "/api/hr/refresh", [](const auto& q, const auto& dep) {
        HttpResponse guard; if (!require_hr_runtime(dep, guard)) return guard;  // Python order: 409 before 400
        if (!require_hr_enabled(dep, guard)) return guard;
        Json body; if (!body_object(q.body, body, guard)) return guard;
        std::string site;
        if (body.contains("site") && !body.at("site").is_null()) {
            if (!body.at("site").is_string()) return route_error_response(400, "site 必须是字符串", "invalid_site");
            site = trim(body.at("site").get<std::string>());
            if (!site.empty() && !check_site(dep, site, 400, guard)) return guard; }
        return dispatch_web_write(dep, "hr_refresh", site.empty() ? Json::object() : Json{{"site", site}}); });
    d.add("GET", "/api/hr/status", handle_status);
    d.add("GET", R"(/api/hr/sites/([^/]+)/entries)", handle_entries, true);
    d.add("GET", "/api/hr/history", handle_history);
    d.add("GET", "/api/backup/export", handle_export);
    d.add("POST", "/api/backup/import", handle_import);
}
}  // namespace auto_qb::app
