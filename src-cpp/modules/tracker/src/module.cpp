#include "auto_qb/tracker/module.hpp"

#include <algorithm>
#include <cctype>

namespace auto_qb::tracker {

namespace {

std::string lower_trim(std::string value) {
    auto is_space = [](unsigned char c) { return c == ' ' || c == '\t' || c == '\r' || c == '\n'; };
    while (!value.empty() && is_space(static_cast<unsigned char>(value.front()))) value.erase(value.begin());
    while (!value.empty() && is_space(static_cast<unsigned char>(value.back()))) value.pop_back();
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return value;
}

std::string host_of(const std::string& raw_url) {
    std::string url = lower_trim(raw_url);
    if (url.empty()) return {};
    const auto scheme = url.find("://");
    if (scheme != std::string::npos) url = url.substr(scheme + 3);
    const auto slash = url.find('/');
    if (slash != std::string::npos) url = url.substr(0, slash);
    const auto at = url.rfind('@');
    if (at != std::string::npos) url = url.substr(at + 1);
    if (url.empty()) return {};
    if (url.front() == '[') {
        const auto close = url.find(']');
        // Match Python urlparse(...).hostname: IPv6 literal host is returned without brackets.
        return close == std::string::npos ? url.substr(1) : url.substr(1, close - 1);
    }
    const auto colon = url.find(':');
    if (colon != std::string::npos) url = url.substr(0, colon);
    return url;
}

}  // namespace

std::vector<std::string> tracker_hosts(const std::vector<std::string>& urls) {
    std::vector<std::string> hosts;
    for (const auto& url : urls) {
        const std::string host = host_of(url);
        if (!host.empty() && std::find(hosts.begin(), hosts.end(), host) == hosts.end()) hosts.push_back(host);
    }
    return hosts;
}

std::vector<contracts::TrackerConfigView> match_tracker_confs(
    const std::vector<contracts::TrackerConfigView>& trackers, const std::vector<std::string>& urls) {
    const auto hosts = tracker_hosts(urls);
    std::vector<contracts::TrackerConfigView> matched;
    for (const auto& conf : trackers) {
        bool hit = false;
        for (const auto& raw_domain : conf.domains) {
            std::string domain = lower_trim(raw_domain);
            if (domain.size() >= 2 && domain.front() == '[' && domain.back() == ']') {
                domain = domain.substr(1, domain.size() - 2);
            }
            if (domain.empty()) continue;
            for (const auto& host : hosts) {
                if (host == domain || host.ends_with("." + domain)) {
                    hit = true;
                    break;
                }
            }
            if (hit) break;
        }
        if (hit) matched.push_back(conf);
    }
    return matched;
}

bool is_manual_speed_limit(std::int64_t value_bytes) {
    return value_bytes > 0 && (value_bytes / 1024) % 2 == 1;
}

TrackerModule::TrackerModule(std::shared_ptr<const contracts::ConfigView> config,
                             contracts::TorrentReadModel& store,
                             contracts::WriteActionsPort& writes,
                             TrackerUrlsProvider urls_provider,
                             LogInfo log_info)
    : config_(std::move(config)),
      store_(&store),
      writes_(&writes),
      urls_provider_(std::move(urls_provider)),
      log_info_(std::move(log_info)) {}

const char* TrackerModule::module_name() { return "tracker"; }

void TrackerModule::set_config(std::shared_ptr<const contracts::ConfigView> config) {
    config_ = std::move(config);
}

void TrackerModule::on_torrent_added(const contracts::TorrentAdded& event) {
    if (!store_ || !writes_) return;
    const auto snap = store_->snapshot();
    if (!snap) return;
    const auto ref = snap->find(event.id);
    if (!ref) return;
    std::vector<std::string> urls;
    if (urls_provider_) {
        urls = urls_provider_(event.id);
    } else {
        urls.push_back(ref->tracker);
    }
    const std::vector<contracts::TrackerConfigView> empty;
    const auto matched = match_tracker_confs(config_ ? config_->trackers : empty, urls);
    if (matched.empty()) return;
    // Python TrackerModule.match returns the first match and warns on ambiguity.
    apply_speed_limit(*ref, matched.front(), event.dry_run);
}

void TrackerModule::apply_speed_limit(const contracts::Torrent& torrent,
                                      const contracts::TrackerConfigView& conf,
                                      bool dry_run) {
    apply_single_speed_limit(torrent, true, conf.upload_speed_limit, dry_run);
    apply_single_speed_limit(torrent, false, conf.download_speed_limit, dry_run);
}

void TrackerModule::apply_single_speed_limit(const contracts::Torrent& torrent,
                                             bool upload, int value, bool dry_run) {
    const std::int64_t current_limit = upload ? torrent.up_limit : torrent.dl_limit;
    if (current_limit == value) return;
    // Do not overwrite a user-set manual limit (odd KiB/s).
    if (is_manual_speed_limit(current_limit)) return;
    if (!dry_run) {
        const auto receipt = upload ? writes_->set_upload_limit({torrent.id}, value, false)
                                    : writes_->set_download_limit({torrent.id}, value, false);
        if (!receipt.ok()) return;
    }
    if (log_info_) {
        log_info_("维护 " + torrent.name + " | 设置" + (upload ? "上传" : "下载") +
                  "限速: " + std::to_string(value) + " B/s");
    }
}

}  // namespace auto_qb::tracker