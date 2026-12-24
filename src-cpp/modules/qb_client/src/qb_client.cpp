#include "auto_qb/qb_client/qb_client.hpp"

#include <algorithm>
#include <nlohmann/json.hpp>
#include <stdexcept>
#include <utility>

namespace auto_qb::qb_client {

using Json = nlohmann::ordered_json;

namespace {

std::string trim_quotes(std::string value) {
    while (!value.empty() && (value.front() == ' ' || value.front() == '\r' || value.front() == '\n')) value.erase(value.begin());
    while (!value.empty() && (value.back() == ' ' || value.back() == '\r' || value.back() == '\n')) value.pop_back();
    if (value.size() >= 2 && value.front() == '"' && value.back() == '"') value = value.substr(1, value.size() - 2);
    return value;
}

std::set<std::string> parse_tags(const Json& value) {
    std::set<std::string> out;
    if (value.is_string()) {
        const std::string raw = value.get<std::string>();
        std::string current;
        for (char c : raw) {
            if (c == ',') {
                if (!current.empty()) out.insert(current);
                current.clear();
            } else {
                current.push_back(c);
            }
        }
        if (!current.empty()) out.insert(current);
    } else if (value.is_array()) {
        for (const auto& tag : value) {
            if (tag.is_string()) out.insert(tag.get<std::string>());
        }
    }
    return out;
}

contracts::Torrent parse_torrent(const std::string& id, const Json& value) {
    contracts::Torrent torrent;
    torrent.id = id;
    if (!value.is_object()) return torrent;
    auto str = [&](const char* key, const std::string& fallback = "") {
        if (value.contains(key) && value.at(key).is_string()) return value.at(key).get<std::string>();
        return fallback;
    };
    torrent.name = str("name");
    torrent.hash_v1 = str("hash", id);
    torrent.save_path = str("save_path");
    torrent.category = str("category");
    torrent.state = str("state");
    torrent.tracker = str("tracker");
    if (value.contains("tags")) torrent.tags = parse_tags(value.at("tags"));
    if (value.contains("size") && value.at("size").is_number_integer()) torrent.size = value.at("size").get<std::int64_t>();
    if (value.contains("size") && value.at("size").is_number_unsigned()) torrent.size = static_cast<std::int64_t>(value.at("size").get<std::uint64_t>());
    if (value.contains("progress") && value.at("progress").is_number()) torrent.progress = value.at("progress").get<double>();
    return torrent;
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
    if (!config_.api_key.empty()) return {{"Authorization", "Bearer " + config_.api_key}};
    if (!cookie_.empty()) return {{"Cookie", cookie_}};
    return {};
}

void QbClient::authenticate() {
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
    if (response.body.find("Ok.") == std::string::npos && response.body.find("ok") == std::string::npos) {
        throw std::runtime_error("qB login failed: " + response.body);
    }
    const auto cookie = extract_cookie(response.headers);
    if (cookie.empty()) throw std::runtime_error("qB login failed: missing SID cookie");
    cookie_ = cookie;
    authenticated_ = true;
}

platform::HttpResponse QbClient::request_get(const std::string& path) {
    return http_.get(path, auth_headers());
}

platform::HttpResponse QbClient::request_post(const std::string& path, const std::map<std::string, std::string>& form) {
    return http_.post_form(path, form, auth_headers());
}

std::string QbClient::webapi_version() {
    std::lock_guard<std::mutex> lock(mutex_);
    if (!cached_version_.empty()) return cached_version_;
    if (!authenticated_ && config_.api_key.empty()) authenticate();
    auto response = request_get("/api/v2/app/webapiVersion");
    ++request_count_;
    ++version_request_count_;
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB version failed: HTTP " + std::to_string(response.status)
                                                       : "qB version failed: " + response.error);
    }
    cached_version_ = trim_quotes(response.body);
    return cached_version_;
}

void QbClient::invalidate_version_cache() {
    std::lock_guard<std::mutex> lock(mutex_);
    cached_version_.clear();
    authenticated_ = false;
    cookie_.clear();
}

contracts::SyncResult QbClient::sync_maindata(std::int64_t rid, bool full_update) {
    if (!authenticated_ && config_.api_key.empty()) authenticate();
    const std::string path = "/api/v2/sync/maindata?rid=" + std::to_string(rid) + "&full_update=" +
                             (full_update ? "true" : "false");
    auto response = request_get(path);
    ++request_count_;
    if (response.status == 401 || response.status == 403) {
        invalidate_version_cache();
        authenticate();
        response = request_get(path);
        ++request_count_;
    }
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB sync failed: HTTP " + std::to_string(response.status)
                                                       : "qB sync failed: " + response.error);
    }
    const Json payload = Json::parse(response.body);
    if (!payload.is_object()) throw std::runtime_error("qB sync invalid payload");
    contracts::SyncResult result;
    if (payload.contains("rid") && payload.at("rid").is_number_integer()) result.rid = payload.at("rid").get<std::int64_t>();
    result.full_update = payload.value("full_update", full_update);
    if (payload.contains("torrents") && payload.at("torrents").is_object()) {
        for (auto it = payload.at("torrents").begin(); it != payload.at("torrents").end(); ++it) {
            result.torrents[it.key()] = parse_torrent(it.key(), it.value());
        }
    }
    if (payload.contains("torrents_removed") && payload.at("torrents_removed").is_array()) {
        for (const auto& id : payload.at("torrents_removed")) {
            if (id.is_string()) result.removed.push_back(id.get<std::string>());
        }
    }
    return result;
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
    if (!authenticated_ && config_.api_key.empty()) authenticate();
    // First batch is 200 hashes per request as required by W5/ARCH §4.2.
    for (std::size_t start = 0; start < clean_hashes.size(); start += 200) {
        std::string batch;
        const auto end = std::min(clean_hashes.size(), start + 200);
        for (std::size_t i = start; i < end; ++i) {
            if (!batch.empty()) batch += "|";
            batch += clean_hashes[i];
        }
        std::map<std::string, std::string> form;
        form["hashes"] = batch;
        std::string tag_join;
        for (std::size_t i = 0; i < clean_tags.size(); ++i) {
            if (i) tag_join += ",";
            tag_join += clean_tags[i];
        }
        form["tags"] = tag_join;
        auto response = request_post("/api/v2/torrents/addTags", form);
        ++request_count_;
        if (response.status == 401 || response.status == 403) {
            invalidate_version_cache();
            authenticate();
            response = request_post("/api/v2/torrents/addTags", form);
            ++request_count_;
        }
        if (!response.ok()) {
            throw std::runtime_error(response.error.empty() ? "qB addTags failed: HTTP " + std::to_string(response.status)
                                                           : "qB addTags failed: " + response.error);
        }
    }
}

void QbClient::delete_torrents(const std::vector<std::string>& hashes, bool delete_files) {
    std::vector<std::string> clean_hashes;
    for (const auto& h : hashes) {
        if (!h.empty()) clean_hashes.push_back(h);
    }
    if (clean_hashes.empty()) return;
    if (!authenticated_ && config_.api_key.empty()) authenticate();
    std::string joined;
    for (std::size_t i = 0; i < clean_hashes.size(); ++i) {
        if (i) joined += "|";
        joined += clean_hashes[i];
    }
    std::map<std::string, std::string> form{{"hashes", joined}, {"deleteFiles", delete_files ? "true" : "false"}};
    auto response = request_post("/api/v2/torrents/delete", form);
    ++request_count_;
    if (response.status == 401 || response.status == 403) {
        invalidate_version_cache();
        authenticate();
        response = request_post("/api/v2/torrents/delete", form);
        ++request_count_;
    }
    if (!response.ok()) {
        throw std::runtime_error(response.error.empty() ? "qB delete failed: HTTP " + std::to_string(response.status)
                                                       : "qB delete failed: " + response.error);
    }
}

}  // namespace auto_qb::qb_client