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

const char* TrackerModule::module_name() { return "tracker"; }

}  // namespace auto_qb::tracker