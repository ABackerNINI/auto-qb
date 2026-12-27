#include "auto_qb/qb_client/qb_client.hpp"

#include <algorithm>
#include <condition_variable>
#include <nlohmann/json.hpp>
#include <stdexcept>
#include <utility>

#include "auto_qb/platform/io_pool.hpp"

namespace auto_qb::qb_client {

using Json = nlohmann::ordered_json;

namespace {

std::string trim(std::string value) {
    auto is_space = [](unsigned char c) { return c == ' ' || c == '\t' || c == '\r' || c == '\n'; };
    while (!value.empty() && is_space(static_cast<unsigned char>(value.front()))) value.erase(value.begin());
    while (!value.empty() && is_space(static_cast<unsigned char>(value.back()))) value.pop_back();
    return value;
}

std::string trim_quotes(std::string value) {
    value = trim(std::move(value));
    if (value.size() >= 2 && value.front() == '"' && value.back() == '"') value = value.substr(1, value.size() - 2);
    return value;
}

contracts::HttpStatusError http_request_error(const platform::HttpResponse& response,
                                             const std::string& label) {
    const std::string detail = response.error.empty()
        ? label + " failed: HTTP " + std::to_string(response.status) +
              (response.body.empty() ? "" : " " + response.body)
        : label + " failed: " + response.error;
    return contracts::HttpStatusError(response.status, detail);
}

// RFC 3986 percent-encoding for query values coming from external qB responses.
std::string url_query_encode(const std::string& value) {
    static const char* kHex = "0123456789ABCDEF";
    std::string out;
    out.reserve(value.size());
    for (unsigned char c : value) {
        const bool unreserved = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
                                c == '-' || c == '_' || c == '.' || c == '~';
        if (unreserved) {
            out.push_back(static_cast<char>(c));
        } else {
            out.push_back('%');
            out.push_back(kHex[(c >> 4) & 0x0F]);
            out.push_back(kHex[c & 0x0F]);
        }
    }
    return out;
}

std::set<std::string> parse_tags(const Json& value) {
    std::set<std::string> out;
    auto add = [&](const std::string& raw) {
        const std::string tag = trim(raw);
        if (!tag.empty()) out.insert(tag);
    };
    if (value.is_string()) {
        const std::string raw = value.get<std::string>();
        std::string current;
        for (char c : raw) {
            if (c == ',') {
                add(current);
                current.clear();
            } else {
                current.push_back(c);
            }
        }
        add(current);
    } else if (value.is_array()) {
        for (const auto& tag : value) {
            if (tag.is_string()) add(tag.get<std::string>());
        }
    }
    return out;
}

std::string json_str(const Json& value, const char* key, const std::string& fallback = "") {
    if (value.contains(key) && value.at(key).is_string()) return value.at(key).get<std::string>();
    return fallback;
}

std::int64_t json_i64(const Json& value, const char* key, std::int64_t fallback = 0) {
    if (!value.contains(key)) return fallback;
    const auto& v = value.at(key);
    if (v.is_number_integer()) return v.get<std::int64_t>();
    if (v.is_number_unsigned()) return static_cast<std::int64_t>(v.get<std::uint64_t>());
    if (v.is_number_float()) return static_cast<std::int64_t>(v.get<double>());
    if (v.is_string()) {
        try {
            return std::stoll(v.get<std::string>());
        } catch (...) {
            return fallback;
        }
    }
    return fallback;
}

double json_double(const Json& value, const char* key, double fallback = 0.0) {
    if (!value.contains(key)) return fallback;
    const auto& v = value.at(key);
    if (v.is_number()) return v.get<double>();
    if (v.is_string()) {
        try {
            return std::stod(v.get<std::string>());
        } catch (...) {
            return fallback;
        }
    }
    return fallback;
}

bool json_bool(const Json& value, const char* key, bool fallback = false) {
    if (!value.contains(key)) return fallback;
    const auto& v = value.at(key);
    if (v.is_boolean()) return v.get<bool>();
    if (v.is_number_integer()) return v.get<std::int64_t>() != 0;
    if (v.is_string()) {
        const std::string s = v.get<std::string>();
        return s == "true" || s == "True" || s == "1";
    }
    return fallback;
}

// A1: full-sync payloads never go through merge, so they skip building the
// patch key set; incremental deltas still build it for present_fields merges.
contracts::Torrent parse_torrent(const std::string& id, const Json& value, bool build_present_fields = true) {
    contracts::Torrent torrent;
    torrent.id = id;
    if (!value.is_object()) return torrent;
    auto mark = [&](const char* key) {
        if (build_present_fields && value.contains(key)) torrent.present_fields.insert(key);
    };
    for (const char* key : {"name", "hash", "infohash_v1", "infohash_v2", "save_path", "content_path", "root_path",
                            "category", "comment", "created_by", "tags", "state", "tracker", "size", "total_size",
                            "total_wasted", "amount_left", "downloaded", "uploaded", "dlspeed", "dl_limit", "up_limit",
                            "added_on", "completion_on", "seeding_time", "seeding_time_limit", "eta", "progress",
                            "ratio", "ratio_limit", "availability",
                            "priority", "num_seeds", "num_complete", "connections_count", "connections_limit",
                            "pieces_have", "pieces_num", "piece_size", "trackers_count", "auto_tmm", "seq_dl",
                            "super_seeding", "force_start", "private", "has_metadata", "has_tracker_error",
                            "has_tracker_warning"}) {
        mark(key);
    }
    torrent.name = json_str(value, "name");
    torrent.hash_v1 = json_str(value, "hash", json_str(value, "infohash_v1", id));
    torrent.hash_v2 = json_str(value, "infohash_v2");
    torrent.save_path = json_str(value, "save_path");
    torrent.content_path = json_str(value, "content_path");
    torrent.root_path = json_str(value, "root_path");
    torrent.category = json_str(value, "category");
    torrent.comment = json_str(value, "comment");
    torrent.created_by = json_str(value, "created_by");
    if (value.contains("tags")) torrent.tags = parse_tags(value.at("tags"));
    torrent.state = json_str(value, "state");
    torrent.tracker = json_str(value, "tracker");
    torrent.size = json_i64(value, "size");
    torrent.total_size = json_i64(value, "total_size");
    torrent.total_wasted = json_i64(value, "total_wasted");
    torrent.amount_left = json_i64(value, "amount_left");
    torrent.downloaded = json_i64(value, "downloaded");
    torrent.uploaded = json_i64(value, "uploaded");
    torrent.download_speed = std::max<std::int64_t>(0, json_i64(value, "dlspeed"));
    torrent.dl_limit = json_i64(value, "dl_limit");
    torrent.up_limit = json_i64(value, "up_limit");
    torrent.added_on = json_i64(value, "added_on");
    torrent.completion_on = json_i64(value, "completion_on");
    torrent.seeding_time = json_i64(value, "seeding_time");
    torrent.seeding_time_limit = json_i64(value, "seeding_time_limit", -1);
    torrent.eta = json_i64(value, "eta");
    torrent.progress = json_double(value, "progress");
    torrent.ratio = json_double(value, "ratio");
    torrent.ratio_limit = json_double(value, "ratio_limit", -1.0);
    torrent.availability = json_double(value, "availability");
    torrent.priority = static_cast<int>(json_i64(value, "priority"));
    torrent.num_seeds = static_cast<int>(json_i64(value, "num_seeds"));
    torrent.num_complete = static_cast<int>(json_i64(value, "num_complete"));
    torrent.connections_count = static_cast<int>(json_i64(value, "connections_count"));
    torrent.connections_limit = static_cast<int>(json_i64(value, "connections_limit"));
    torrent.pieces_have = static_cast<int>(json_i64(value, "pieces_have"));
    torrent.pieces_num = static_cast<int>(json_i64(value, "pieces_num"));
    torrent.piece_size = static_cast<int>(json_i64(value, "piece_size"));
    torrent.trackers_count = static_cast<int>(json_i64(value, "trackers_count"));
    torrent.auto_tmm = json_bool(value, "auto_tmm");
    torrent.seq_dl = json_bool(value, "seq_dl");
    torrent.super_seeding = json_bool(value, "super_seeding");
    torrent.force_start = json_bool(value, "force_start");
    torrent.is_private = json_bool(value, "private");
    torrent.has_metadata = json_bool(value, "has_metadata");
    torrent.has_tracker_error = json_bool(value, "has_tracker_error");
    torrent.has_tracker_warning = json_bool(value, "has_tracker_warning");
    return torrent;
}

contracts::TorrentFile parse_file(const Json& value) {
    contracts::TorrentFile file;
    if (!value.is_object()) return file;
    file.index = static_cast<int>(json_i64(value, "index"));
    file.name = json_str(value, "name");
    file.size = json_i64(value, "size");
    file.progress = json_double(value, "progress");
    file.priority = static_cast<int>(json_i64(value, "priority"));
    file.is_seed = json_bool(value, "is_seed");
    return file;
}

contracts::TrackerEntry parse_tracker(const Json& value) {
    contracts::TrackerEntry entry;
    if (!value.is_object()) return entry;
    entry.url = json_str(value, "url");
    entry.msg = json_str(value, "msg");
    entry.tier = static_cast<int>(json_i64(value, "tier"));
    entry.status = static_cast<int>(json_i64(value, "status"));
    entry.num_downloaded = static_cast<int>(json_i64(value, "num_downloaded", -1));
    entry.num_leeches = static_cast<int>(json_i64(value, "num_leeches", -1));
    if (value.contains("updating")) {
        entry.has_updating = true;
        entry.updating = json_bool(value, "updating");
    }
    if (value.contains("endpoints") && value.at("endpoints").is_array()) {
        for (const auto& ep : value.at("endpoints")) {
            if (!ep.is_object()) continue;
            contracts::TrackerEndpoint endpoint;
            endpoint.name = json_str(ep, "name");
            endpoint.status = static_cast<int>(json_i64(ep, "status"));
            endpoint.bt_version = static_cast<int>(json_i64(ep, "bt_version"));
            endpoint.num_downloaded = static_cast<int>(json_i64(ep, "num_downloaded", -1));
            endpoint.num_leeches = static_cast<int>(json_i64(ep, "num_leeches", -1));
            endpoint.msg = json_str(ep, "msg");
            endpoint.updating = json_bool(ep, "updating");
            entry.endpoints.push_back(std::move(endpoint));
        }
    }
    return entry;
}

}  // namespace

QbClient::QbClient(contracts::QbConfigView config)
    : config_(std::move(config)), http_(config_.base_url) {}

std::string QbClient::extract_cookie(const std::map<std::string, std::string>& headers) {
    auto it = headers.find("set-cookie");
    if (it == headers.end()) return {};
    const std::string& raw = it->second;
    const auto sid_pos = raw.find("SID=");
    if (sid_pos == std::string::npos) return raw;
    const auto end = raw.find(';', sid_pos);
    return raw.substr(sid_pos, end == std::string::npos ? std::string::npos : end - sid_pos);
}

std::map<std::string, std::string> QbClient::auth_headers() const {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    if (!config_.api_key.empty()) return {{"Authorization", "Bearer " + config_.api_key}};
    if (!cookie_.empty()) return {{"Cookie", cookie_}};
    return {};
}

void QbClient::authenticate() {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    // 重连/重新登录路径：回收本线程缓存的旧客户端与连接槽，下一次请求重建。
    platform::HttpClient::clear_thread_cache();
    if (!config_.api_key.empty()) {
        authenticated_ = true;
        return;
    }
    std::map<std::string, std::string> form;
    form["username"] = config_.username;
    form["password"] = config_.password;
    const auto response = http_.post_form("/api/v2/auth/login", form);
    ++request_count_;
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB login failed: HTTP " + std::to_string(response.status)
                                                       : "qB login failed: " + response.error);
    }
    const auto cookie = extract_cookie(response.headers);
    const bool explicit_failure =
        response.body.find("Fails.") != std::string::npos ||
        response.body.find("fail") != std::string::npos;
    if (explicit_failure) {
        throw std::runtime_error("qB login failed: " + response.body);
    }
    if (cookie.empty()) {
        // qB 5.x with local auth bypass returns exactly 204 with an empty body:
        // only that response is accepted when both credentials are omitted.
        if (response.status == 204 && response.body.empty() && config_.username.empty() &&
            config_.password.empty()) {
            authenticated_ = true;
            return;
        }
        throw std::runtime_error("qB login failed: missing SID cookie");
    }
    cookie_ = cookie;
    authenticated_ = true;
}

void QbClient::ensure_authenticated() {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    if (!authenticated_ && config_.api_key.empty()) authenticate();
}

platform::HttpResponse QbClient::request_get(const std::string& path) {
    return http_.get(path, auth_headers());
}

platform::HttpResponse QbClient::request_post(const std::string& path, const std::map<std::string, std::string>& form) {
    return http_.post_form(path, form, auth_headers());
}

platform::HttpResponse QbClient::get_with_reauth(const std::string& path) {
    ensure_authenticated();
    auto response = request_get(path);
    ++request_count_;
    if (response.status == 401 || response.status == 403) {
        invalidate_version_cache();
        authenticate();
        response = request_get(path);
        ++request_count_;
    }
    return response;
}

void QbClient::post_write(const std::string& path, const std::map<std::string, std::string>& form,
                          const std::string& label) {
    ensure_authenticated();
    auto response = request_post(path, form);
    ++request_count_;
    if (response.status == 401 || response.status == 403) {
        invalidate_version_cache();
        authenticate();
        response = request_post(path, form);
        ++request_count_;
    }
    if (!response.ok()) throw http_request_error(response, label);
}

std::string QbClient::join_hashes(const std::vector<std::string>& hashes) {
    std::vector<std::string> clean;
    for (const auto& h : hashes) {
        if (!h.empty()) clean.push_back(h);
    }
    std::string joined;
    for (std::size_t i = 0; i < clean.size(); ++i) {
        if (i) joined += "|";
        joined += clean[i];
    }
    return joined;
}

std::string QbClient::webapi_version() {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    if (!cached_version_.empty()) return cached_version_;
    ensure_authenticated();
    auto response = request_get("/api/v2/app/webapiVersion");
    ++request_count_;
    ++version_request_count_;
    if (response.status == 401 || response.status == 403) {
        invalidate_version_cache();
        authenticate();
        response = request_get("/api/v2/app/webapiVersion");
        ++request_count_;
        ++version_request_count_;
    }
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB version failed: HTTP " + std::to_string(response.status)
                                                       : "qB version failed: " + response.error);
    }
    cached_version_ = trim_quotes(response.body);
    return cached_version_;
}

void QbClient::invalidate_version_cache() {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    cached_version_.clear();
    authenticated_ = false;
    cookie_.clear();
}

void QbClient::invalidate_torrent_cache(const contracts::TorrentId& id) {
    std::lock_guard<std::mutex> lock(cache_mutex_);
    files_cache_.erase(id);
    trackers_cache_.erase(id);
}

contracts::SyncResult QbClient::sync_maindata(std::int64_t rid, bool full_update) {
    ensure_authenticated();
    // Golden request shape: POST /api/v2/sync/maindata form rid=N (qB returns full when rid=0).
    std::map<std::string, std::string> form{{"rid", std::to_string(rid)}};
    auto response = request_post("/api/v2/sync/maindata", form);
    ++request_count_;
    if (response.status == 401 || response.status == 403) {
        invalidate_version_cache();
        authenticate();
        response = request_post("/api/v2/sync/maindata", form);
        ++request_count_;
    }
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB sync failed: HTTP " + std::to_string(response.status)
                                                       : "qB sync failed: " + response.error);
    }
    const Json payload = Json::parse(response.body);
    if (!payload.is_object()) throw std::runtime_error("qB sync invalid payload");
    contracts::SyncResult result;
    if (payload.contains("rid") && payload.at("rid").is_number_integer()) {
        result.rid = payload.at("rid").get<std::int64_t>();
    } else if (payload.contains("rid")) {
        result.rid = json_i64(payload, "rid");
    }
    result.full_update = json_bool(payload, "full_update", full_update);
    if (payload.contains("torrents") && payload.at("torrents").is_object()) {
        for (auto it = payload.at("torrents").begin(); it != payload.at("torrents").end(); ++it) {
            result.torrents[it.key()] = parse_torrent(it.key(), it.value(), !result.full_update);
        }
    }
    if (payload.contains("torrents_removed") && payload.at("torrents_removed").is_array()) {
        for (const auto& id : payload.at("torrents_removed")) {
            if (id.is_string()) result.removed.push_back(id.get<std::string>());
        }
    }
    if (payload.contains("trackers") && payload.at("trackers").is_object()) {
        for (auto it = payload.at("trackers").begin(); it != payload.at("trackers").end(); ++it) {
            if (!it.value().is_array()) continue;
            auto& ids = result.tracker_map[it.key()];
            for (const auto& id : it.value()) {
                if (id.is_string()) ids.push_back(id.get<std::string>());
            }
        }
    }
    if (payload.contains("categories") && payload.at("categories").is_object()) {
        for (auto it = payload.at("categories").begin(); it != payload.at("categories").end(); ++it) {
            if (!it.value().is_object()) continue;
            result.categories[it.key()] = json_str(it.value(), "savePath", json_str(it.value(), "save_path"));
        }
    }
    if (payload.contains("tags") && payload.at("tags").is_array()) {
        for (const auto& tag : payload.at("tags")) {
            if (tag.is_string()) result.tags.push_back(tag.get<std::string>());
        }
    }
    return result;
}

std::vector<contracts::TorrentFile> QbClient::torrents_files(const contracts::TorrentId& id) {
    if (id.empty()) return {};
    {
        std::lock_guard<std::mutex> lock(cache_mutex_);
        const auto it = files_cache_.find(id);
        if (it != files_cache_.end()) return it->second;
    }
    auto response = get_with_reauth("/api/v2/torrents/files?hash=" + url_query_encode(id));
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB files failed: HTTP " + std::to_string(response.status)
                                                       : "qB files failed: " + response.error);
    }
    const Json payload = Json::parse(response.body);
    if (!payload.is_array()) throw std::runtime_error("qB files invalid payload");
    std::vector<contracts::TorrentFile> files;
    files.reserve(payload.size());
    for (const auto& item : payload) files.push_back(parse_file(item));
    {
        std::lock_guard<std::mutex> lock(cache_mutex_);
        files_cache_[id] = files;
    }
    return files;
}

std::vector<contracts::TrackerEntry> QbClient::torrents_trackers(const contracts::TorrentId& id) {
    if (id.empty()) return {};
    {
        std::lock_guard<std::mutex> lock(cache_mutex_);
        const auto it = trackers_cache_.find(id);
        if (it != trackers_cache_.end()) return it->second;
    }
    auto response = get_with_reauth("/api/v2/torrents/trackers?hash=" + url_query_encode(id));
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB trackers failed: HTTP " + std::to_string(response.status)
                                                       : "qB trackers failed: " + response.error);
    }
    const Json payload = Json::parse(response.body);
    if (!payload.is_array()) throw std::runtime_error("qB trackers invalid payload");
    std::vector<contracts::TrackerEntry> entries;
    entries.reserve(payload.size());
    for (const auto& item : payload) entries.push_back(parse_tracker(item));
    {
        std::lock_guard<std::mutex> lock(cache_mutex_);
        trackers_cache_[id] = entries;
    }
    return entries;
}

std::vector<contracts::Torrent> QbClient::torrents_info() {
    auto response = get_with_reauth("/api/v2/torrents/info");
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB torrents_info failed: HTTP " + std::to_string(response.status)
                                                       : "qB torrents_info failed: " + response.error);
    }
    const Json payload = Json::parse(response.body);
    if (!payload.is_array()) throw std::runtime_error("qB torrents_info invalid payload");
    std::vector<contracts::Torrent> out;
    out.reserve(payload.size());
    for (const auto& item : payload) {
        if (!item.is_object()) continue;
        std::string id = json_str(item, "hash", json_str(item, "infohash_v1"));
        out.push_back(parse_torrent(id, item));
    }
    return out;
}

std::vector<std::uint8_t> QbClient::export_torrent(const contracts::TorrentId& id) {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    const std::string path = "/api/v2/torrents/export?hashes=" + url_query_encode(id);
    auto response = get_with_reauth(path);
    if (!response.ok()) throw http_request_error(response, "qB export torrent");

    return {response.body.begin(), response.body.end()};
}

void QbClient::add_torrent_file(const std::vector<std::uint8_t>& torrent_bytes,
                               const std::map<std::string, std::string>& fields,
                               bool skip_check) {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    ensure_authenticated();
    std::map<std::string, std::string> form = fields;
    form["is_skip_checking"] = skip_check ? "true" : "false";
    const std::string file_name = "source.torrent";
    auto response = http_.post_multipart("/api/v2/torrents/add", form, "torrents", file_name,
                                         "application/x-bittorrent", torrent_bytes,
                                         auth_headers());
    ++request_count_;
    if (response.status == 401 || response.status == 403) {
        invalidate_version_cache();
        authenticate();
        response = http_.post_multipart("/api/v2/torrents/add", form, "torrents", file_name,
                                        "application/x-bittorrent", torrent_bytes,
                                        auth_headers());
        ++request_count_;
    }
    if (!response.ok()) throw http_request_error(response, "qB add torrent");

    // qB returns HTTP 200 with "Fails." when the torrent bytes are rejected.
    if (response.body.find("Fails.") != std::string::npos) {
        throw std::runtime_error("qB add torrent rejected: " + response.body);
    }
}

void QbClient::set_super_seeding(const std::vector<std::string>& hashes, bool enabled) {
    post_write("/api/v2/torrents/setSuperSeeding",
               {{"hashes", join_hashes(hashes)}, {"value", enabled ? "true" : "false"}},
               "setSuperSeeding");
}

void QbClient::prefetch_details(const std::vector<contracts::TorrentId>& ids) {
    if (ids.empty()) return;
    const std::size_t task_count = ids.size() * 2;
    platform::IoPool pool(std::min<std::size_t>(2, task_count), task_count);
    std::mutex done_mutex;
    std::condition_variable done_cv;
    std::size_t remaining = task_count;
    auto finish = [&] {
        std::lock_guard<std::mutex> lock(done_mutex);
        --remaining;
        done_cv.notify_all();
    };
    for (const auto& id : ids) {
        if (!pool.submit([this, id, &finish] {
                try {
                    (void)torrents_files(id);
                } catch (...) {
                }
                finish();
            })) {
            finish();
        }
        if (!pool.submit([this, id, &finish] {
                try {
                    (void)torrents_trackers(id);
                } catch (...) {
                }
                finish();
            })) {
            finish();
        }
    }
    {
        std::unique_lock<std::mutex> lock(done_mutex);
        done_cv.wait(lock, [&] { return remaining == 0; });
    }
    pool.shutdown();
}

void QbClient::add_tags(const std::vector<std::string>& hashes, const std::vector<std::string>& tags) {
    std::vector<std::string> clean_hashes;
    for (const auto& h : hashes) {
        if (!h.empty()) clean_hashes.push_back(h);
    }
    std::vector<std::string> clean_tags;
    for (const auto& t : tags) {
        const std::string trimmed = trim_quotes(t);
        if (!trimmed.empty()) clean_tags.push_back(trimmed);
    }
    if (clean_hashes.empty() || clean_tags.empty()) return;
    std::string tag_join;
    for (std::size_t i = 0; i < clean_tags.size(); ++i) {
        if (i) tag_join += ",";
        tag_join += clean_tags[i];
    }
    // qB addTags batches at 200 hashes per request (ARCHITECTURE W5).
    for (std::size_t start = 0; start < clean_hashes.size(); start += 200) {
        std::string batch;
        const auto end = std::min(clean_hashes.size(), start + 200);
        for (std::size_t i = start; i < end; ++i) {
            if (!batch.empty()) batch += "|";
            batch += clean_hashes[i];
        }
        post_write("/api/v2/torrents/addTags", {{"hashes", batch}, {"tags", tag_join}}, "qB addTags");
    }
}

void QbClient::remove_tags(const std::vector<std::string>& hashes, const std::vector<std::string>& tags) {
    std::vector<std::string> clean_hashes;
    for (const auto& h : hashes) {
        if (!h.empty()) clean_hashes.push_back(h);
    }
    std::vector<std::string> clean_tags;
    for (const auto& t : tags) {
        const std::string trimmed = trim_quotes(t);
        if (!trimmed.empty()) clean_tags.push_back(trimmed);
    }
    if (clean_hashes.empty() || clean_tags.empty()) return;
    std::string tag_join;
    for (std::size_t i = 0; i < clean_tags.size(); ++i) {
        if (i) tag_join += ",";
        tag_join += clean_tags[i];
    }
    for (std::size_t start = 0; start < clean_hashes.size(); start += 200) {
        std::string batch;
        const auto end = std::min(clean_hashes.size(), start + 200);
        for (std::size_t i = start; i < end; ++i) {
            if (!batch.empty()) batch += "|";
            batch += clean_hashes[i];
        }
        post_write("/api/v2/torrents/removeTags", {{"hashes", batch}, {"tags", tag_join}}, "qB removeTags");
    }
}

void QbClient::delete_tags(const std::vector<std::string>& tags) {
    std::string tag_join;
    for (const auto& t : tags) {
        const std::string trimmed = trim_quotes(t);
        if (trimmed.empty()) continue;
        if (!tag_join.empty()) tag_join += ",";
        tag_join += trimmed;
    }
    if (tag_join.empty()) return;
    post_write("/api/v2/torrents/deleteTags", {{"tags", tag_join}}, "qB deleteTags");
}

void QbClient::create_category(const std::string& category) {
    if (category.empty()) return;
    post_write("/api/v2/torrents/createCategory", {{"category", category}}, "qB createCategory");
}

void QbClient::set_category(const std::vector<std::string>& hashes, const std::string& category) {
    const std::string joined = join_hashes(hashes);
    if (joined.empty()) return;
    post_write("/api/v2/torrents/setCategory", {{"hashes", joined}, {"category", category}}, "qB setCategory");
}

void QbClient::pause_torrents(const std::vector<std::string>& hashes) {
    const std::string joined = join_hashes(hashes);
    if (joined.empty()) return;
    // qB 5.x Web API endpoint for pausing is /torrents/stop (golden write_sequence confirms).
    post_write("/api/v2/torrents/stop", {{"hashes", joined}}, "qB stop");
}

void QbClient::resume_torrents(const std::vector<std::string>& hashes) {
    const std::string joined = join_hashes(hashes);
    if (joined.empty()) return;
    post_write("/api/v2/torrents/start", {{"hashes", joined}}, "qB start");
}

void QbClient::set_location(const std::vector<std::string>& hashes, const std::string& location) {
    const std::string joined = join_hashes(hashes);
    if (joined.empty() || location.empty()) return;
    post_write("/api/v2/torrents/setLocation", {{"hashes", joined}, {"location", location}}, "qB setLocation");
}

void QbClient::delete_torrents(const std::vector<std::string>& hashes, bool delete_files) {
    std::vector<std::string> clean_hashes;
    for (const auto& h : hashes) {
        if (!h.empty()) clean_hashes.push_back(h);
    }
    if (clean_hashes.empty()) return;
    const std::string joined = join_hashes(clean_hashes);
    // Python/golden form encoding uses capitalized booleans ("True"/"False").
    post_write("/api/v2/torrents/delete",
               {{"hashes", joined}, {"deleteFiles", delete_files ? "True" : "False"}}, "qB delete");
    for (const auto& h : clean_hashes) invalidate_torrent_cache(h);
}

void QbClient::set_download_limit(const std::vector<std::string>& hashes,
                                 std::int64_t bytes_per_second) {
    std::vector<std::string> clean_hashes;
    for (const auto& h : hashes) {
        if (!h.empty()) clean_hashes.push_back(h);
    }
    if (clean_hashes.empty()) return;
    const std::string joined = join_hashes(clean_hashes);
    const std::int64_t limit = bytes_per_second < 0 ? 0 : bytes_per_second;
    post_write("/api/v2/torrents/setDownloadLimit",
               {{"hashes", joined}, {"limit", std::to_string(limit)}},
               "qB set torrent download limit");
    for (const auto& h : clean_hashes) invalidate_torrent_cache(h);
}

std::optional<contracts::GlobalSpeedLimits> QbClient::global_speed_limits() {
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    auto response = get_with_reauth("/api/v2/transfer/info");
    ++request_count_;
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty()
                                     ? "qB transfer info failed: HTTP " +
                                           std::to_string(response.status)
                                     : "qB transfer info failed: " + response.error);
    }

    Json info;
    try {
        info = Json::parse(response.body);
    } catch (const std::exception& e) {
        throw std::runtime_error(std::string("qB transfer info JSON parse failed: ") + e.what());
    }

    contracts::GlobalSpeedLimits limits;
    auto read_required_bytes = [&](const char* key) -> std::int64_t {
        if (!info.contains(key) || !info.at(key).is_number()) {
            throw std::runtime_error(std::string("qB transfer info missing numeric field: ") + key);
        }
        const double value = info.at(key).get<double>();
        return static_cast<std::int64_t>(value < 0.0 ? 0.0 : value);
    };
    limits.upload_bytes_per_second = read_required_bytes("up_rate_limit");
    limits.download_bytes_per_second = read_required_bytes("dl_rate_limit");
    return limits;
}

void QbClient::set_global_speed_limits(std::optional<int> upload_kib_per_second,
                                       std::optional<int> download_kib_per_second) {
    if (upload_kib_per_second.has_value()) {
        const std::int64_t bytes = *upload_kib_per_second <= 0
                                       ? 0
                                       : static_cast<std::int64_t>(*upload_kib_per_second) * 1024;
        post_write("/api/v2/transfer/setUploadLimit", {{"limit", std::to_string(bytes)}},
                   "qB setUploadLimit");
    }
    if (download_kib_per_second.has_value()) {
        const std::int64_t bytes = *download_kib_per_second <= 0
                                       ? 0
                                       : static_cast<std::int64_t>(*download_kib_per_second) * 1024;
        post_write("/api/v2/transfer/setDownloadLimit", {{"limit", std::to_string(bytes)}},
                   "qB setDownloadLimit");
    }
}

}  // namespace auto_qb::qb_client