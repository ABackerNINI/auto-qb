#include "auto_qb/hr/model.hpp"
#include "auto_qb/hr/store.hpp"

#include <algorithm>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <sstream>

#ifdef _WIN32
#include <process.h>
#else
#include <unistd.h>
#endif

#include "auto_qb/platform/fs.hpp"

namespace auto_qb::hr {
namespace {

long long current_process_id() {
#ifdef _WIN32
    return static_cast<long long>(_getpid());
#else
    return static_cast<long long>(getpid());
#endif
}

double as_float(const Json& v, double def = 0.0) {
    if (v.is_number()) return v.get<double>();
    if (v.is_string()) { try { return std::stod(v.get<std::string>()); } catch (...) {} }
    if (v.is_boolean()) return v.get<bool>() ? 1.0 : 0.0;
    return def;
}
long long as_int(const Json& v, long long def = 0) {
    if (v.is_number_integer()) return v.get<long long>();
    if (v.is_number_unsigned()) return static_cast<long long>(v.get<unsigned long long>());
    if (v.is_number_float()) return static_cast<long long>(v.get<double>());
    if (v.is_string()) { try { return std::stoll(v.get<std::string>()); } catch (...) {} }
    if (v.is_boolean()) return v.get<bool>() ? 1 : 0;
    return def;
}
bool as_bool(const Json& v, bool def = false) {
    if (v.is_boolean()) return v.get<bool>();
    if (v.is_number()) return v.get<double>() != 0.0;
    if (v.is_string()) return !v.get<std::string>().empty();
    return def;
}
std::string as_str(const Json& v, const std::string& def = "") {
    if (v.is_string()) return v.get<std::string>();
    if (v.is_null()) return def;
    if (v.is_boolean()) return v.get<bool>() ? "true" : "false";
    if (v.is_number()) return v.dump();
    return def;
}
std::optional<long long> opt_long(const Json& raw, const char* key) {
    if (!raw.is_object() || !raw.contains(key) || raw.at(key).is_null()) return std::nullopt;
    return as_int(raw.at(key));
}
std::optional<int> opt_int(const Json& raw, const char* key) {
    auto v = opt_long(raw, key);
    if (!v) return std::nullopt;
    return static_cast<int>(*v);
}
std::optional<double> opt_double(const Json& raw, const char* key) {
    if (!raw.is_object() || !raw.contains(key) || raw.at(key).is_null()) return std::nullopt;
    return as_float(raw.at(key));
}
std::optional<std::string> opt_str(const Json& raw, const char* key) {
    if (!raw.is_object() || !raw.contains(key) || raw.at(key).is_null()) return std::nullopt;
    std::string s = as_str(raw.at(key));
    if (s.empty()) return std::nullopt;
    return s;
}
Json opt_num_json(const std::optional<long long>& v) { return v ? Json(*v) : Json(nullptr); }
Json opt_int_json(const std::optional<int>& v) { return v ? Json(*v) : Json(nullptr); }
Json opt_double_json(const std::optional<double>& v) { return v ? Json(*v) : Json(nullptr); }
Json opt_bool_json(const std::optional<bool>& v) { return v ? Json(*v) : Json(nullptr); }
Json opt_str_json(const std::optional<std::string>& v) { return v ? Json(*v) : Json(nullptr); }

}  // namespace

bool lane_is_satisfied(const std::string& lane) { return lane == "B"; }
bool lane_is_exempt(const std::string& lane) { return lane == "D"; }
bool lane_is_terminal(const std::string& lane) { return lane == "B" || lane == "C" || lane == "D"; }

std::optional<bool> HrEntry::satisfied_verdict() const {
    if (lane == "B") return true;
    if (lane == "A" || lane == "C") return false;
    return std::nullopt;
}

Json HrEntry::to_json() const {
    Json out = Json::object();
    out["tid"] = tid;
    out["dl_id"] = dl_id ? Json(*dl_id) : Json(nullptr);
    out["name"] = name;
    out["lane"] = lane;
    out["uploaded_bytes"] = opt_num_json(uploaded_bytes);
    out["downloaded_bytes"] = opt_num_json(downloaded_bytes);
    out["ratio"] = opt_double_json(ratio);
    out["need_seed_seconds"] = opt_num_json(need_seed_seconds);
    out["done_iso"] = opt_str_json(done_iso);
    out["remain_seconds"] = opt_num_json(remain_seconds);
    out["infohash_v1"] = infohash_v1;
    out["infohash_v2"] = infohash_v2;
    out["first_seen"] = first_seen;
    out["last_seen"] = last_seen;
    out["active"] = active;
    out["missing_streak"] = missing_streak;
    return out;
}

HrEntry HrEntry::from_json(const Json& raw) {
    HrEntry e;
    if (!raw.is_object()) return e;
    e.tid = static_cast<int>(as_int(raw.contains("tid") ? raw.at("tid") : Json(), 0));
    e.dl_id = opt_int(raw, "dl_id");
    e.name = raw.contains("name") ? as_str(raw.at("name")) : "";
    e.lane = raw.contains("lane") && !raw.at("lane").is_null() && !as_str(raw.at("lane")).empty() ? as_str(raw.at("lane")) : "A";
    e.uploaded_bytes = opt_long(raw, "uploaded_bytes");
    e.downloaded_bytes = opt_long(raw, "downloaded_bytes");
    e.ratio = opt_double(raw, "ratio");
    e.need_seed_seconds = opt_long(raw, "need_seed_seconds");
    e.done_iso = opt_str(raw, "done_iso");
    e.remain_seconds = opt_long(raw, "remain_seconds");
    e.infohash_v1 = raw.contains("infohash_v1") ? as_str(raw.at("infohash_v1")) : "";
    e.infohash_v2 = raw.contains("infohash_v2") ? as_str(raw.at("infohash_v2")) : "";
    e.first_seen = raw.contains("first_seen") ? as_float(raw.at("first_seen")) : 0.0;
    e.last_seen = raw.contains("last_seen") ? as_float(raw.at("last_seen")) : 0.0;
    e.active = raw.contains("active") ? as_bool(raw.at("active"), true) : true;
    e.missing_streak = raw.contains("missing_streak") ? static_cast<int>(as_int(raw.at("missing_streak"))) : 0;
    return e;
}

Json HrDownloaded::to_json() const {
    return Json{{"tid", tid}, {"ts", ts}, {"name", name}, {"infohash_v1", infohash_v1}, {"infohash_v2", infohash_v2}};
}
HrDownloaded HrDownloaded::from_json(const Json& raw) {
    HrDownloaded d;
    if (!raw.is_object()) return d;
    d.tid = raw.contains("tid") ? static_cast<int>(as_int(raw.at("tid"))) : 0;
    d.ts = raw.contains("ts") ? as_float(raw.at("ts")) : 0.0;
    d.name = raw.contains("name") ? as_str(raw.at("name")) : "";
    d.infohash_v1 = raw.contains("infohash_v1") ? as_str(raw.at("infohash_v1")) : "";
    d.infohash_v2 = raw.contains("infohash_v2") ? as_str(raw.at("infohash_v2")) : "";
    return d;
}

Json HrDlFail::to_json() const { return Json{{"tid", tid}, {"count", count}, {"last_ts", last_ts}}; }
HrDlFail HrDlFail::from_json(const Json& raw) {
    HrDlFail f;
    if (!raw.is_object()) return f;
    f.tid = raw.contains("tid") ? static_cast<int>(as_int(raw.at("tid"))) : 0;
    f.count = raw.contains("count") ? static_cast<int>(as_int(raw.at("count"))) : 0;
    f.last_ts = raw.contains("last_ts") ? as_float(raw.at("last_ts")) : 0.0;
    return f;
}

Json HrVerified::to_json() const {
    Json out = Json::object();
    out["infohash"] = infohash;
    out["tid"] = tid;
    out["verified_ts"] = verified_ts;
    out["source"] = source;
    out["anchor_added_on"] = anchor_added_on;
    out["anchor_downloaded"] = anchor_downloaded;
    out["anchor_completion_on"] = anchor_completion_on;
    out["anchor_progress"] = anchor_progress;
    return out;
}
HrVerified HrVerified::from_json(const Json& raw) {
    HrVerified v;
    if (!raw.is_object()) return v;
    v.infohash = raw.contains("infohash") ? as_str(raw.at("infohash")) : "";
    v.tid = raw.contains("tid") ? static_cast<int>(as_int(raw.at("tid"))) : 0;
    v.verified_ts = raw.contains("verified_ts") ? as_float(raw.at("verified_ts")) : 0.0;
    v.source = raw.contains("source") && !as_str(raw.at("source")).empty() ? as_str(raw.at("source")) : "not-listed";
    v.anchor_added_on = raw.contains("anchor_added_on") ? as_int(raw.at("anchor_added_on")) : 0;
    v.anchor_downloaded = raw.contains("anchor_downloaded") ? as_int(raw.at("anchor_downloaded")) : 0;
    v.anchor_completion_on = raw.contains("anchor_completion_on") ? as_int(raw.at("anchor_completion_on"), -1) : -1;
    v.anchor_progress = raw.contains("anchor_progress") ? as_float(raw.at("anchor_progress")) : 0.0;
    return v;
}

Json HrLaneState::to_json() const {
    Json out = Json::object();
    out["lane"] = lane;
    out["wave_ts"] = wave_ts;
    out["status"] = status;
    out["pages"] = pages;
    out["rows"] = rows;
    out["cutoff_done"] = cutoff_done;
    out["full_depth"] = full_depth;
    out["detail"] = detail;
    out["fail_streak"] = fail_streak;
    out["count_claim"] = opt_int_json(count_claim);
    out["count_match"] = opt_bool_json(count_match);
    out["count_mismatch_streak"] = count_mismatch_streak;
    return out;
}
HrLaneState HrLaneState::from_json(const Json& raw) {
    HrLaneState st;
    if (!raw.is_object()) return st;
    st.lane = raw.contains("lane") ? as_str(raw.at("lane")) : "";
    st.wave_ts = raw.contains("wave_ts") ? as_float(raw.at("wave_ts")) : 0.0;
    st.status = raw.contains("status") ? as_str(raw.at("status")) : "";
    st.pages = raw.contains("pages") ? static_cast<int>(as_int(raw.at("pages"))) : 0;
    st.rows = raw.contains("rows") ? static_cast<int>(as_int(raw.at("rows"))) : 0;
    st.cutoff_done = raw.contains("cutoff_done") ? as_float(raw.at("cutoff_done")) : 0.0;
    st.full_depth = raw.contains("full_depth") ? as_bool(raw.at("full_depth")) : false;
    st.detail = raw.contains("detail") ? as_str(raw.at("detail")) : "";
    st.fail_streak = raw.contains("fail_streak") ? static_cast<int>(as_int(raw.at("fail_streak"))) : 0;
    st.count_claim = opt_int(raw, "count_claim");
    if (raw.contains("count_match") && !raw.at("count_match").is_null()) st.count_match = as_bool(raw.at("count_match"));
    st.count_mismatch_streak = raw.contains("count_mismatch_streak") ? static_cast<int>(as_int(raw.at("count_mismatch_streak"))) : 0;
    return st;
}

Json HrWaveMeta::to_json() const {
    Json out = Json::object();
    out["wave_ts"] = wave_ts;
    out["healthy_ts"] = healthy_ts;
    out["idle_mode"] = idle_mode;
    Json lanes_json = Json::object();
    for (const auto& [k, v] : lanes) lanes_json[k] = v.to_json();
    out["lanes"] = std::move(lanes_json);
    out["releases_enabled"] = releases_enabled;
    out["zero_rows"] = zero_rows;
    out["retention_ratio"] = retention_ratio;
    out["retention_ok"] = retention_ok;
    Json prev = Json::object();
    for (const auto& [k, v] : prev_a_tids) prev[std::to_string(k)] = v;
    out["prev_a_tids"] = std::move(prev);
    out["notes"] = notes;
    return out;
}
HrWaveMeta HrWaveMeta::from_json(const Json& raw) {
    HrWaveMeta w;
    if (!raw.is_object()) return w;
    w.wave_ts = raw.contains("wave_ts") ? as_float(raw.at("wave_ts")) : 0.0;
    w.healthy_ts = raw.contains("healthy_ts") ? as_float(raw.at("healthy_ts")) : 0.0;
    w.idle_mode = raw.contains("idle_mode") ? as_bool(raw.at("idle_mode")) : false;
    if (raw.contains("lanes") && raw.at("lanes").is_object()) {
        for (auto it = raw.at("lanes").begin(); it != raw.at("lanes").end(); ++it) {
            if (!it.value().is_object()) continue;
            HrLaneState st = HrLaneState::from_json(it.value());
            if (st.lane.empty()) st.lane = it.key();
            w.lanes[it.key()] = st;
        }
    }
    w.releases_enabled = raw.contains("releases_enabled") ? as_bool(raw.at("releases_enabled")) : false;
    w.zero_rows = raw.contains("zero_rows") ? as_bool(raw.at("zero_rows")) : false;
    w.retention_ratio = raw.contains("retention_ratio") ? as_float(raw.at("retention_ratio"), -1.0) : -1.0;
    w.retention_ok = raw.contains("retention_ok") ? as_bool(raw.at("retention_ok"), true) : true;
    if (raw.contains("prev_a_tids") && raw.at("prev_a_tids").is_object()) {
        for (auto it = raw.at("prev_a_tids").begin(); it != raw.at("prev_a_tids").end(); ++it) {
            try { w.prev_a_tids[std::stoi(it.key())] = as_str(it.value()); } catch (...) {}
        }
    }
    w.notes = raw.contains("notes") ? as_str(raw.at("notes")) : "";
    return w;
}

Json HrRateLedger::to_json() const {
    return Json{{"day_window", day_window}, {"day_count", day_count}, {"last_fetch_ts", last_fetch_ts}};
}
HrRateLedger HrRateLedger::from_json(const Json& raw) {
    HrRateLedger r;
    if (!raw.is_object()) return r;
    r.day_window = raw.contains("day_window") ? as_str(raw.at("day_window")) : "";
    r.day_count = raw.contains("day_count") ? static_cast<int>(as_int(raw.at("day_count"))) : 0;
    r.last_fetch_ts = raw.contains("last_fetch_ts") ? as_float(raw.at("last_fetch_ts")) : 0.0;
    return r;
}

Json HrHistoryEvent::to_json() const {
    Json out = Json::object();
    out["ts"] = ts;
    out["kind"] = kind;
    out["trigger"] = trigger;
    out["action"] = action;
    out["reason"] = reason;
    out["reason_kind"] = reason_kind;
    out["pages"] = pages;
    out["rows"] = rows;
    out["torrents_ok"] = torrents_ok;
    out["torrents_fail"] = torrents_fail;
    out["verified"] = verified;
    out["elapsed_s"] = elapsed_s;
    Json lanes_json = Json::array();
    for (const auto& l : lanes) lanes_json.push_back(l);
    out["lanes"] = std::move(lanes_json);
    Json notes_json = Json::array();
    for (const auto& n : notes) notes_json.push_back(n);
    out["notes"] = std::move(notes_json);
    out["by"] = by;
    return out;
}
HrHistoryEvent HrHistoryEvent::from_json(const Json& raw) {
    HrHistoryEvent e;
    if (!raw.is_object()) return e;
    e.ts = raw.contains("ts") ? as_float(raw.at("ts")) : 0.0;
    e.kind = raw.contains("kind") ? as_str(raw.at("kind")) : "";
    e.trigger = raw.contains("trigger") ? as_str(raw.at("trigger")) : "";
    e.action = raw.contains("action") ? as_str(raw.at("action")) : "";
    e.reason = raw.contains("reason") ? as_str(raw.at("reason")) : "";
    e.reason_kind = raw.contains("reason_kind") ? as_str(raw.at("reason_kind")) : "";
    e.pages = raw.contains("pages") ? static_cast<int>(as_int(raw.at("pages"))) : 0;
    e.rows = raw.contains("rows") ? static_cast<int>(as_int(raw.at("rows"))) : 0;
    e.torrents_ok = raw.contains("torrents_ok") ? static_cast<int>(as_int(raw.at("torrents_ok"))) : 0;
    e.torrents_fail = raw.contains("torrents_fail") ? static_cast<int>(as_int(raw.at("torrents_fail"))) : 0;
    e.verified = raw.contains("verified") ? static_cast<int>(as_int(raw.at("verified"))) : 0;
    e.elapsed_s = raw.contains("elapsed_s") ? as_float(raw.at("elapsed_s")) : 0.0;
    if (raw.contains("lanes") && raw.at("lanes").is_array()) {
        for (const auto& item : raw.at("lanes")) if (item.is_object()) e.lanes.push_back(item);
    }
    if (raw.contains("notes") && raw.at("notes").is_array()) {
        for (const auto& item : raw.at("notes")) e.notes.push_back(as_str(item));
    }
    e.by = raw.contains("by") ? as_str(raw.at("by")) : "";
    return e;
}

std::vector<HrHistoryEvent> prune_history(const std::vector<HrHistoryEvent>& events, double now) {
    std::vector<HrHistoryEvent> kept;
    for (const auto& e : events) if (now - e.ts <= kHrHistoryMaxAgeS) kept.push_back(e);
    if (kept.size() > kHrHistoryCap) kept.erase(kept.begin(), kept.begin() + static_cast<long long>(kept.size() - kHrHistoryCap));
    return kept;
}

std::string HrSiteData::infohash_of(int tid) const {
    auto it = index.find(tid);
    if (it != index.end()) return !it->second.infohash_v1.empty() ? it->second.infohash_v1 : it->second.infohash_v2;
    auto dl = downloaded.find(tid);
    if (dl != downloaded.end()) return !dl->second.infohash_v1.empty() ? dl->second.infohash_v1 : dl->second.infohash_v2;
    return "";
}

Json HrSiteData::to_json() const {
    Json out = Json::object();
    out["schema_version"] = schema_version;
    out["revision"] = revision;
    out["fetched_at"] = fetched_at;
    out["expires_at"] = expires_at;
    out["writer"] = Json{{"instance_id", writer_instance}, {"heartbeat", writer_heartbeat}};
    Json idx = Json::array();
    for (const auto& [_, e] : index) idx.push_back(e.to_json());
    out["index"] = std::move(idx);
    Json dls = Json::array();
    for (const auto& [_, d] : downloaded) dls.push_back(d.to_json());
    out["downloaded"] = std::move(dls);
    Json fails_json = Json::array();
    for (const auto& [_, f] : fails) fails_json.push_back(f.to_json());
    out["fails"] = std::move(fails_json);
    Json ver = Json::array();
    for (const auto& [_, v] : verified) ver.push_back(v.to_json());
    out["verified"] = std::move(ver);
    out["wave"] = wave.to_json();
    out["rate"] = rate.to_json();
    out["empty_confirmed_at"] = empty_confirmed_at;
    out["retry_after_until"] = retry_after_until;
    Json hist = Json::array();
    for (const auto& h : history) hist.push_back(h.to_json());
    out["history"] = std::move(hist);
    out["channel_last_error"] = channel_last_error.is_object() ? channel_last_error : Json::object();
    return out;
}

HrSiteData HrSiteData::from_json(const Json& raw) {
    HrSiteData data;
    if (!raw.is_object()) return data;
    data.had_schema_version = raw.contains("schema_version");
    data.raw_schema_version = data.had_schema_version ? static_cast<int>(as_int(raw.at("schema_version"), kHrSiteSchemaVersion)) : kHrSiteSchemaVersion;
    data.schema_version = kHrSiteSchemaVersion;
    data.revision = raw.contains("revision") ? as_int(raw.at("revision")) : 0;
    data.fetched_at = raw.contains("fetched_at") ? as_float(raw.at("fetched_at")) : 0.0;
    data.expires_at = raw.contains("expires_at") ? as_float(raw.at("expires_at")) : 0.0;
    const Json* writer = raw.contains("writer") && raw.at("writer").is_object() ? &raw.at("writer") : nullptr;
    data.writer_instance = writer && writer->contains("instance_id") ? as_str(writer->at("instance_id"))
                         : (raw.contains("writer_instance") ? as_str(raw.at("writer_instance")) : "");
    data.writer_heartbeat = writer && writer->contains("heartbeat") ? as_float(writer->at("heartbeat"))
                          : (raw.contains("writer_heartbeat") ? as_float(raw.at("writer_heartbeat")) : 0.0);
    data.wave = HrWaveMeta::from_json(raw.contains("wave") && raw.at("wave").is_object() ? raw.at("wave") : Json::object());
    data.rate = HrRateLedger::from_json(raw.contains("rate") && raw.at("rate").is_object() ? raw.at("rate") : Json::object());
    data.empty_confirmed_at = raw.contains("empty_confirmed_at") ? as_float(raw.at("empty_confirmed_at")) : 0.0;
    data.retry_after_until = raw.contains("retry_after_until") ? as_float(raw.at("retry_after_until")) : 0.0;
    if (raw.contains("history") && raw.at("history").is_array()) {
        for (const auto& item : raw.at("history")) {
            if (item.is_object()) data.history.push_back(HrHistoryEvent::from_json(item));
        }
    }
    if (raw.contains("channel_last_error") && raw.at("channel_last_error").is_object()) {
        data.channel_last_error = raw.at("channel_last_error");
    }
    if (raw.contains("index") && raw.at("index").is_array()) {
        for (const auto& item : raw.at("index")) {
            if (!item.is_object()) continue;
            HrEntry e = HrEntry::from_json(item);
            data.index[e.tid] = e;
        }
    }
    if (raw.contains("downloaded") && raw.at("downloaded").is_array()) {
        for (const auto& item : raw.at("downloaded")) {
            if (!item.is_object()) continue;
            HrDownloaded d = HrDownloaded::from_json(item);
            data.downloaded[d.tid] = d;
        }
    }
    if (raw.contains("fails") && raw.at("fails").is_array()) {
        for (const auto& item : raw.at("fails")) {
            if (!item.is_object()) continue;
            HrDlFail f = HrDlFail::from_json(item);
            data.fails[f.tid] = f;
        }
    }
    if (raw.contains("verified") && raw.at("verified").is_array()) {
        for (const auto& item : raw.at("verified")) {
            if (!item.is_object()) continue;
            HrVerified v = HrVerified::from_json(item);
            if (!v.infohash.empty() && v.verified_ts > 0.0) data.verified[v.infohash] = v;
        }
    }
    return data;
}

// ---------------- store ----------------

std::filesystem::path hr_dir(const std::string& data_dir, const std::string& shared_dir) {
    std::string base = shared_dir.empty() ? data_dir : shared_dir;
    while (!base.empty() && (base.back() == '/' || base.back() == '\\')) base.pop_back();
    return std::filesystem::path(base) / "hr";
}

bool valid_hr_site_id(const std::string& site) {
    if (site.empty() || site.size() > 64) return false;
    if (site == "." || site == "..") return false;
    for (char ch : site) {
        const bool ok = (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9') ||
                        ch == '_' || ch == '-';
        if (!ok) return false;
    }
    return true;
}

HrSiteStore::HrSiteStore(std::string base_dir, std::string site)
    : dir_(hr_dir(base_dir)), site_(std::move(site)), valid_site_(valid_hr_site_id(site_)) {}
std::filesystem::path HrSiteStore::path() const {
    if (!valid_site_) return {};
    return dir_ / (site_ + ".json");
}
std::filesystem::path HrSiteStore::backup_path() const {
    if (!valid_site_) return {};
    return dir_ / (site_ + ".json.bak");
}
std::filesystem::path HrSiteStore::lock_path() const {
    if (!valid_site_) return {};
    return dir_ / (site_ + ".lock");
}

HrReadResult HrSiteStore::read() const {
    HrReadResult result;
    if (!valid_site_) {
        result.error = "非法站点 ID: 仅允许 [A-Za-z0-9_-]{1,64}";
        return result;
    }
    auto load_one = [&](const std::filesystem::path& p, bool& found) -> std::optional<HrSiteData> {
        if (!platform::file_exists(p)) return std::nullopt;
        found = true;
        std::string raw;
        try { raw = platform::read_text_file(p); }
        catch (const std::exception& e) { result.error = e.what(); return std::nullopt; }
        Json parsed;
        try { parsed = Json::parse(raw); }
        catch (const std::exception& e) { result.error = std::string("JSON 解析失败: ") + e.what(); return std::nullopt; }
        if (!parsed.is_object()) { result.error = "站点文件根节点不是字典"; return std::nullopt; }
        HrSiteData data = HrSiteData::from_json(parsed);
        if (data.had_schema_version && data.raw_schema_version != kHrSiteSchemaVersion) {
            result.error = "不支持的 hr_site schema_version: " + std::to_string(data.raw_schema_version);
            result.data = HrSiteData{};
            return std::nullopt;
        }
        return data;
    };
    bool found_main = false;
    auto main = load_one(path(), found_main);
    if (main) {
        result.found = true;
        result.data = *main;
        return result;
    }
    bool found_bak = false;
    auto bak = load_one(backup_path(), found_bak);
    if (bak) {
        result.found = true;
        result.corrupt = found_main;
        result.data = *bak;
        if (result.error.empty() && found_main) result.error = "主文件损坏，已回退 .bak";
        return result;
    }
    result.found = found_main || found_bak;
    result.corrupt = found_main || found_bak;
    if (result.corrupt && result.error.empty()) result.error = "站点文件损坏";
    return result;
}

bool HrSiteStore::locked_by_other(double now) const {
    if (!valid_site_) return false;
    std::error_code ec;
    const auto lock_dir = lock_path();
    if (!std::filesystem::exists(lock_dir, ec)) return false;
    const auto owner_file = lock_dir / "owner.json";
    double owner_ts = 0.0;
    bool has_owner = false;
    if (platform::file_exists(owner_file)) {
        try {
            const Json owner = Json::parse(platform::read_text_file(owner_file));
            if (owner.is_object()) {
                has_owner = true;
                if (owner.contains("ts") && owner.at("ts").is_number()) owner_ts = owner.at("ts").get<double>();
            }
        } catch (...) {
            has_owner = false;
        }
    }
    if (has_owner && owner_ts > 0.0 && now - owner_ts > kHrLockStaleSeconds) {
        std::filesystem::remove_all(lock_dir, ec);
        return false;
    }
    return true;
}

bool HrSiteStore::write(HrSiteData& data, double now, const std::string& writer_instance) {
    last_error_.clear();
    if (!valid_site_) {
        last_error_ = "非法站点 ID: 仅允许 [A-Za-z0-9_-]{1,64}";
        return false;
    }
    platform::ensure_directory(dir_);
    std::error_code dir_ec;
    const auto canonical_dir = std::filesystem::weakly_canonical(dir_, dir_ec);
    if (dir_ec) {
        last_error_ = "站点数据目录不可用: " + dir_ec.message();
        return false;
    }
    const auto canonical_file = std::filesystem::weakly_canonical(path(), dir_ec);
    if (dir_ec || canonical_file.parent_path() != canonical_dir) {
        last_error_ = "站点状态文件路径越界(不在预期 hr 目录下)";
        return false;
    }
    // 进程间锁：目录创建是原子的；owner.json 记录 pid/实例/时间戳，供陈旧锁回收与诊断。
    const auto lock_dir = lock_path();
    const auto owner_file = lock_dir / "owner.json";
    auto try_acquire = [&]() {
        try {
            std::error_code lock_ec;
            const bool ok = std::filesystem::create_directory(lock_dir, lock_ec);
            return ok && !lock_ec;
        } catch (...) {
            return false;
        }
    };
    bool locked = try_acquire();
    if (!locked) {
        Json owner = Json(nullptr);
        bool has_owner = false;
        if (platform::file_exists(owner_file)) {
            try {
                owner = Json::parse(platform::read_text_file(owner_file));
                has_owner = owner.is_object();
            } catch (...) {
                has_owner = false;
            }
        }
        double owner_ts = 0.0;
        std::string owner_desc = "unknown";
        if (has_owner) {
            if (owner.contains("ts") && owner.at("ts").is_number()) owner_ts = owner.at("ts").get<double>();
            const Json pid_json = owner.contains("pid") ? owner.at("pid") : Json(0);
            const long long pid = as_int(pid_json, 0);
            const std::string inst =
                owner.contains("instance") && owner.at("instance").is_string() ? owner.at("instance").get<std::string>() : "";
            owner_desc = "pid=" + std::to_string(pid) + ", instance=" + inst + ", ts=" + std::to_string(owner_ts);
        }
        const bool stale = has_owner && owner_ts > 0.0 && now - owner_ts > kHrLockStaleSeconds;
        if (stale) {
            std::error_code rec_ec;
            std::filesystem::remove_all(lock_dir, rec_ec);
            if (!rec_ec) locked = try_acquire();
        }
        if (!locked) {
            last_error_ = "取不到站点锁(只读退化): " + (has_owner ? owner_desc : std::string("锁目录缺少 owner 信息")) +
                          (stale ? " [陈旧锁回收失败]" : "");
            return false;
        }
    }
    struct LockGuard {
        std::filesystem::path p;
        ~LockGuard() {
            std::error_code ec;
            std::filesystem::remove_all(p, ec);
        }
    } guard{lock_dir};
    try {
        Json owner_out;
        owner_out["pid"] = current_process_id();
        owner_out["instance"] = writer_instance.empty() ? data.writer_instance : writer_instance;
        owner_out["ts"] = now;
        platform::atomic_write_file(owner_file, owner_out.dump());
    } catch (...) {
        // 持有者元数据写失败不阻断写盘；锁目录本身仍保证互斥。
    }

    bool main_exists = platform::file_exists(path());
    bool main_valid = false;
    long long disk_revision = 0;
    if (main_exists) {
        try {
            Json parsed = Json::parse(platform::read_text_file(path()));
            if (parsed.is_object() && parsed.contains("schema_version")) {
                if (static_cast<int>(as_int(parsed.at("schema_version"), 0)) != kHrSiteSchemaVersion) {
                    last_error_ = "站点状态文件 schema_version 不兼容，拒绝覆盖";
                    return false;  // 不同版本拒绝覆盖，不猜迁移
                }
                main_valid = true;
                const Json rev_json = parsed.contains("revision") ? parsed.at("revision") : Json(0);
                disk_revision = as_int(rev_json, 0);
            }
        } catch (...) {
            main_valid = false;  // 损坏文件允许原子覆盖（调用方显式写），但不动旧 .bak
        }
    }
    if (main_valid && disk_revision != data.revision) {
        last_error_ = "站点文件 revision 冲突(磁盘 " + std::to_string(disk_revision) + ", 内存 " +
                      std::to_string(data.revision) + "), 拒绝覆盖";
        return false;  // 乐观并发：内存基线已过时，拒绝覆盖
    }
    // 仅保留写前旧版本作为 .bak；主文件损坏/不合法时不覆盖唯一备份。
    if (main_exists && main_valid) {
        std::error_code ec;
        std::filesystem::copy_file(path(), backup_path(), std::filesystem::copy_options::overwrite_existing, ec);
    }
    data.schema_version = kHrSiteSchemaVersion;
    ++data.revision;
    if (!writer_instance.empty()) data.writer_instance = writer_instance;
    data.writer_heartbeat = now;
    data.history = prune_history(data.history, now);
    platform::atomic_write_file(path(), data.to_json().dump(2));
    return true;
}

}  // namespace auto_qb::hr