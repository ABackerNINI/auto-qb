#include "auto_qb/maintenance/module.hpp"

#include <algorithm>
#include <cctype>
#include <exception>
#include <regex>
#include <set>

namespace auto_qb::maintenance {

namespace {

const std::set<std::string>& video_extensions() {
    static const std::set<std::string> kExtensions = {
        "mkv", "mp4", "avi", "mov", "m4v", "m4p", "wmv", "flv", "webm", "mpg", "mpeg", "mpe", "m2v",
        "m2ts", "mts", "ts", "vob", "rm", "rmvb", "3gp", "3g2", "ogv", "ogm", "asf", "divx", "mpv",
        "f4v", "mxf", "wtv",
    };
    return kExtensions;
}

std::string lower_ascii(std::string value) {
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return value;
}

std::vector<int> expand_range(int start, int end) {
    std::vector<int> out;
    const int clamped_end = std::min(end, 9999);
    if (start < 1 || clamped_end < start) return out;
    for (int episode = start; episode <= clamped_end; ++episode) out.push_back(episode);
    return out;
}

std::vector<int> match_episode_pattern(const std::string& filename) {
    // Priority: 第x集/第x-y集 > SxxEyy > EPxx > Exx (first matching pattern wins).
    static const std::regex chinese_range(R"(第\s*(\d{1,4})\s*(?:[-~至]\s*(\d{1,4}))?\s*集)",
                                          std::regex::ECMAScript | std::regex::icase);
    static const std::regex season_episode(R"([Ss]\d{1,4}[Ee](\d{1,4}))",
                                           std::regex::ECMAScript | std::regex::icase);
    static const std::regex ep_marker(R"([Ee][Pp](\d{1,4}))", std::regex::ECMAScript | std::regex::icase);
    static const std::regex e_marker(R"([Ee](\d{1,4}))", std::regex::ECMAScript | std::regex::icase);
    std::smatch match;
    if (std::regex_search(filename, match, chinese_range)) {
        const int start = std::stoi(match[1].str());
        if (match[2].matched) return expand_range(start, std::stoi(match[2].str()));
        return {start};
    }
    if (std::regex_search(filename, match, season_episode)) return {std::stoi(match[1].str())};
    if (std::regex_search(filename, match, ep_marker)) return {std::stoi(match[1].str())};
    if (std::regex_search(filename, match, e_marker)) return {std::stoi(match[1].str())};
    return {};
}

std::string replace_all(std::string text, const std::string& needle, const std::string& value) {
    std::size_t pos = 0;
    while ((pos = text.find(needle, pos)) != std::string::npos) {
        text.replace(pos, needle.size(), value);
        pos += value.size();
    }
    return text;
}

}  // namespace

bool name_has_episode_marker(const std::string& name) {
    if (name.empty()) return false;
    return !match_episode_pattern(name).empty();
}

std::vector<int> extract_episodes_from_names(const std::vector<std::string>& names) {
    std::set<int> episodes;
    for (const auto& raw : names) {
        if (raw.empty()) continue;
        std::string fname = raw;
        std::replace(fname.begin(), fname.end(), '\\', '/');
        const auto slash = fname.rfind('/');
        if (slash != std::string::npos) fname = fname.substr(slash + 1);
        if (fname.empty()) continue;
        const auto dot = fname.rfind('.');
        std::string ext;
        if (dot != std::string::npos) ext = lower_ascii(fname.substr(dot + 1));
        if (!video_extensions().contains(ext)) continue;
        for (int episode : match_episode_pattern(fname)) episodes.insert(episode);
    }
    return {episodes.begin(), episodes.end()};
}

std::vector<int> extract_episodes_from_files(const std::vector<contracts::TorrentFile>& files) {
    std::vector<std::string> names;
    names.reserve(files.size());
    for (const auto& file : files) names.push_back(file.name);
    return extract_episodes_from_names(names);
}

std::string format_episode_tag(const std::vector<int>& episodes, const std::string& single_template,
                               const std::string& multi_template) {
    if (episodes.empty()) return "";
    const std::set<int> unique(episodes.begin(), episodes.end());
    std::vector<int> nums(unique.begin(), unique.end());
    for (std::size_t i = 1; i < nums.size(); ++i) {
        if (nums[i] != nums[i - 1] + 1) return "";  // missing episode => give up
    }
    const std::string first = std::to_string(nums.front());
    const std::string last = std::to_string(nums.back());
    const std::string& tmpl = nums.size() == 1 ? single_template : multi_template;
    return replace_all(replace_all(tmpl, "${episode_first}", first), "${episode_last}", last);
}

MaintenanceModule::MaintenanceModule(std::function<std::shared_ptr<const contracts::ConfigView>()> config,
                                     contracts::QbReadPort& qb, contracts::TorrentReadModel& torrents,
                                     contracts::WriteActionsPort& writes)
    : config_(std::move(config)), qb_(&qb), torrents_(&torrents), writes_(&writes) {}

const char* MaintenanceModule::module_name() { return "maintenance"; }

void MaintenanceModule::on_torrent_added(const contracts::TorrentAdded& event) {
    if (!config_ || qb_ == nullptr || torrents_ == nullptr || writes_ == nullptr) return;
    const auto cfg = config_();
    if (!cfg || !cfg->add_episode_tags.enabled) return;
    const auto torrent = torrents_->find(event.id);
    if (!torrent.has_value()) return;
    std::vector<contracts::TorrentFile> files;
    try {
        files = qb_->torrents_files(event.id);
    } catch (const std::exception&) {
        return;  // detail failure is non-fatal: skip episode tagging for this event
    } catch (...) {
        return;
    }
    const auto episodes = extract_episodes_from_files(files);
    const std::string tag = format_episode_tag(episodes, cfg->add_episode_tags.add_tag_single,
                                               cfg->add_episode_tags.add_tag_multi);
    if (tag.empty()) return;
    if (torrent->tags.contains(tag)) return;  // idempotent: do not issue duplicate writes
    (void)writes_->add_tags({event.id}, {tag}, event.dry_run);
}

}  // namespace auto_qb::maintenance