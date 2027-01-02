#include "auto_qb/maintenance/module.hpp"

#include <algorithm>
#include <cctype>
#include <exception>
#include <optional>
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

std::string lower_trim(std::string value) {
    auto is_space = [](unsigned char c) { return c == ' ' || c == '\t' || c == '\r' || c == '\n'; };
    while (!value.empty() && is_space(static_cast<unsigned char>(value.front()))) value.erase(value.begin());
    while (!value.empty() && is_space(static_cast<unsigned char>(value.back()))) value.pop_back();
    return lower_ascii(std::move(value));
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
        return close == std::string::npos ? url.substr(1) : url.substr(1, close - 1);
    }
    const auto colon = url.find(':');
    if (colon != std::string::npos) url = url.substr(0, colon);
    return url;
}

std::optional<contracts::TrackerConfigView> match_tracker(const contracts::ConfigView& cfg,
                                                          const std::string& tracker_url) {
    const std::string host = host_of(tracker_url);
    if (host.empty()) return std::nullopt;
    for (const auto& conf : cfg.trackers) {
        for (const auto& raw_domain : conf.domains) {
            std::string domain = lower_trim(raw_domain);
            if (domain.size() >= 2 && domain.front() == '[' && domain.back() == ']') {
                domain = domain.substr(1, domain.size() - 2);
            }
            if (!domain.empty() && (host == domain || host.ends_with("." + domain))) return conf;
        }
    }
    return std::nullopt;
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

// Aligns hr/service_common.SEED_EXEMPT_RATIO: an old seed past 3x its baseline
// is exempt from tagging unless the site still marks it under HR scrutiny.
constexpr double kSeedExemptRatio = 3.0;

// Aligns infra/utils_paths.replace_vars: the only HR template variable so far.
std::string replace_hr_vars(const std::string& text, const contracts::HrRuleView& hr) {
    static const std::string token = "${required_seeding_time}";
    std::string out = text;
    std::size_t pos = 0;
    while ((pos = out.find(token, pos)) != std::string::npos) {
        out.replace(pos, token.size(), hr.required_seeding_time_raw);
        pos += hr.required_seeding_time_raw.size();
    }
    return out;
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

bool match_tag_patterns(const std::string& tag, const std::vector<std::string>& patterns) {
    for (const auto& raw : patterns) {
        if (raw.empty()) continue;
        bool ignore_case = raw.size() >= 12 && raw.compare(raw.size() - 12, 12, ":ignore_case") == 0;
        std::string body = ignore_case ? raw.substr(0, raw.size() - 12) : raw;
        const bool is_regex = body.rfind("regex:", 0) == 0;
        const std::string core = is_regex ? body.substr(6) : body;
        try {
            if (is_regex) {
                auto flags = std::regex::ECMAScript;
                if (ignore_case) flags |= std::regex::icase;
                if (std::regex_search(tag, std::regex(core, flags))) return true;
            } else if (ignore_case ? lower_ascii(tag) == lower_ascii(core) : tag == core) {
                return true;
            }
        } catch (const std::regex_error&) {
            continue;  // invalid regex is silently skipped, matching Python match_value
        }
    }
    return false;
}

MaintenanceModule::MaintenanceModule(std::function<std::shared_ptr<const contracts::ConfigView>()> config,
                                     contracts::QbReadPort& qb, contracts::TorrentReadModel& torrents,
                                     contracts::WriteActionsPort& writes)
    : config_(std::move(config)), qb_(&qb), torrents_(&torrents), writes_(&writes) {}

const char* MaintenanceModule::module_name() { return "maintenance"; }

bool MaintenanceModule::add_tags(const contracts::Torrent& torrent, const std::vector<std::string>& tags,
                                 bool dry_run) {
    if (writes_ == nullptr) return false;
    std::set<std::string> seen;
    std::vector<std::string> missing;
    for (const auto& raw : tags) {
        if (raw.empty() || torrent.tags.contains(raw) || !seen.insert(raw).second) continue;
        missing.push_back(raw);
    }
    if (missing.empty()) return false;
    const auto receipt = writes_->add_tags({torrent.id}, missing, dry_run);
    return receipt.ok();
}

bool MaintenanceModule::remove_tags(const contracts::Torrent& torrent, const std::vector<std::string>& patterns,
                                    bool dry_run) {
    if (writes_ == nullptr) return false;
    std::vector<std::string> matched;
    for (const auto& tag : torrent.tags) {
        if (match_tag_patterns(tag, patterns)) matched.push_back(tag);
    }
    if (matched.empty()) return false;
    const auto receipt = writes_->remove_tags({torrent.id}, matched, dry_run);
    return receipt.ok();
}

bool MaintenanceModule::remove_similar_tags(const contracts::Torrent& torrent,
                                            const std::vector<std::string>& tags, bool dry_run) {
    if (writes_ == nullptr) return false;
    std::set<std::string> wanted;
    std::set<std::string> wanted_lower;
    for (const auto& tag : tags) {
        if (tag.empty()) continue;
        wanted.insert(tag);
        wanted_lower.insert(lower_ascii(tag));
    }
    std::vector<std::string> similar;
    for (const auto& tag : torrent.tags) {
        if (!wanted.contains(tag) && wanted_lower.contains(lower_ascii(tag))) similar.push_back(tag);
    }
    if (similar.empty()) return false;
    const auto receipt = writes_->remove_tags({torrent.id}, similar, dry_run);
    return receipt.ok();
}

bool MaintenanceModule::set_category(const contracts::TorrentId& id, const std::string& category, bool overwrite,
                                     bool dry_run) {
    if (torrents_ == nullptr || writes_ == nullptr) return false;
    const auto torrent = torrents_->find(id);
    if (!torrent) return false;
    const std::string old_category = torrent->category;
    if (old_category == category) return false;
    bool can_update_previous = false;
    const auto auto_it = state_.auto_categories.find(id);
    if (auto_it != state_.auto_categories.end() && old_category == auto_it->second) can_update_previous = true;
    if (old_category.empty() || overwrite || can_update_previous) {
        bool exists = false;
        try {
            exists = torrents_->all_categories().contains(category);
        } catch (...) {
            exists = false;
        }
        if (!exists && !category.empty()) {
            const auto create_receipt = writes_->create_category(category, dry_run);
            if (!create_receipt.ok()) return false;
        }
        const auto set_receipt = writes_->set_category({id}, category, dry_run);
        if (!dry_run && set_receipt.ok()) state_.auto_categories[id] = category;
        return set_receipt.ok();
    }
    // Existing category not owned by this program and overwrite is disabled: no write.
    return true;
}

bool MaintenanceModule::add_hr_tag_or_category(const contracts::TorrentId& id, bool dry_run) {
    if (!config_ || torrents_ == nullptr || writes_ == nullptr) return false;
    const auto cfg = config_();
    if (!cfg) return false;
    const auto torrent = torrents_->find(id);
    if (!torrent) return false;
    const auto tracker_conf = match_tracker(*cfg, torrent->tracker);
    // Gate 1: tracker has no HR rule configured (Python `hr is None`).
    if (!tracker_conf.has_value() || !tracker_conf->hr.present) return false;
    const contracts::HrRuleView& hr = tracker_conf->hr;

    // Gate 2: excluded table early exit; existing local marks are not withdrawn.
    bool tag_hit = false;
    for (const std::string& tag : torrent->tags) {
        if (match_tag_patterns(tag, hr.exclude_tags)) {
            tag_hit = true;
            break;
        }
    }
    const bool cat_hit = match_tag_patterns(torrent->category, hr.exclude_categories);
    if (tag_hit || cat_hit) return false;

    // Site judgement and final satisfied flag arrive through the app-layer seam.
    // Without the seam there is no site evidence to gate on: skip conservatively.
    if (!hr_verdict_) return false;
    const auto verdict = hr_verdict_(*torrent);
    if (!verdict.has_value()) return false;

    // Gate 3: released / terminal / exempt / released record: leave as-is.
    if (verdict->has_judgement && verdict->judged_released) return false;

    // Gate 4: exempt old seed. Baseline prefers the bound site preset, falls back
    // to the local req+extra; passive HR hits (site authority) are still tagged.
    double baseline = 0.0;
    if (tracker_conf->hr_check.has_value() && tracker_conf->hr_check->enabled) {
        baseline = tracker_conf->hr_check->required_seeding_time;
    } else {
        baseline = static_cast<double>(hr.required_total_seeding_time());
    }
    if (baseline > 0 && torrent->seeding_time >= kSeedExemptRatio * baseline && !verdict->judged_is_hr) {
        return false;
    }

    bool added = false;
    if (verdict->satisfied) {
        if (!hr.add_tag_for_satisfied.empty()) {
            added |= add_tags(*torrent, {replace_hr_vars(hr.add_tag_for_satisfied, hr)}, dry_run);
        }
        if (!hr.add_category_for_satisfied.empty()) {
            added |= set_category(id, replace_hr_vars(hr.add_category_for_satisfied, hr),
                                   hr.overwrite_category_for_satisfied, dry_run);
        }
    } else {
        if (!hr.add_tag.empty()) {
            added |= add_tags(*torrent, {replace_hr_vars(hr.add_tag, hr)}, dry_run);
        }
        if (!hr.add_category.empty()) {
            added |= set_category(id, replace_hr_vars(hr.add_category, hr), hr.overwrite_category, dry_run);
        }
    }
    return added;
}

bool MaintenanceModule::handle_maintenance(const contracts::TorrentId& id, bool dry_run, bool force_tags) {
    if (!config_ || torrents_ == nullptr || writes_ == nullptr) return false;
    const auto cfg = config_();
    if (!cfg) return false;
    const auto torrent = torrents_->find(id);
    if (!torrent) return false;
    const auto tracker_conf = match_tracker(*cfg, torrent->tracker);
    if (!tracker_conf.has_value()) return false;
    bool acted = false;
    const bool on_change = cfg->maintenance_tag_mode == "on_change";
    const bool recheck_tags = force_tags || !on_change || external_tag_changes_.contains(id);
    if (recheck_tags && on_change) external_tag_changes_.erase(id);
    if (recheck_tags) {
        // Re-read before each phase so prior local store mutations are reflected.
        if (const auto fresh = torrents_->find(id)) {
            acted |= add_tags(*fresh, tracker_conf->tags, dry_run);
        }
        if (const auto fresh = torrents_->find(id)) {
            acted |= remove_tags(*fresh, tracker_conf->remove_tags, dry_run);
        }
        if (tracker_conf->remove_similar_tags) {
            if (const auto fresh = torrents_->find(id)) {
                acted |= remove_similar_tags(*fresh, tracker_conf->tags, dry_run);
            }
        }
    }
    // HR write chain runs independent of the site-tag on_change gating (Python:
    // HR portion stays on the interval cadence).
    acted |= add_hr_tag_or_category(id, dry_run);
    return acted;
}

std::size_t MaintenanceModule::handle_delete_tags(bool dry_run) {
    if (writes_ == nullptr || torrents_ == nullptr || !config_) return 0;
    const auto cfg = config_();
    if (!cfg || cfg->delete_tags.empty()) return 0;
    std::set<std::string> matched;
    try {
        for (const auto& tag : torrents_->all_tags()) {
            if (match_tag_patterns(tag, cfg->delete_tags)) matched.insert(tag);
        }
    } catch (...) {
        return 0;  // tag list failure is isolated to this round
    }
    if (matched.empty()) return 0;
    const std::vector<std::string> tags(matched.begin(), matched.end());
    const auto receipt = writes_->delete_tags(tags, dry_run);
    return receipt.ok() ? tags.size() : 0;
}

std::size_t MaintenanceModule::handle_delete_tags_if_has_no_torrents(bool dry_run) {
    if (writes_ == nullptr || torrents_ == nullptr || !config_) return 0;
    const auto cfg = config_();
    if (!cfg || cfg->delete_tags_if_has_no_torrents.empty()) return 0;
    std::map<std::string, std::size_t> usage;
    std::set<std::string> all;
    try {
        const auto snap = torrents_->snapshot();
        if (snap) {
            for (const auto& torrent : *snap) {
                for (const auto& tag : torrent.tags) {
                    ++usage[tag];
                    all.insert(tag);
                }
            }
        }
        const auto known = torrents_->all_tags();
        all.insert(known.begin(), known.end());
    } catch (...) {
        return 0;
    }
    std::set<std::string> matched;
    for (const auto& tag : all) {
        if (usage[tag] == 0 && match_tag_patterns(tag, cfg->delete_tags_if_has_no_torrents)) matched.insert(tag);
    }
    if (matched.empty()) return 0;
    const std::vector<std::string> tags(matched.begin(), matched.end());
    const auto receipt = writes_->delete_tags(tags, dry_run);
    return receipt.ok() ? tags.size() : 0;
}

std::size_t MaintenanceModule::on_removed_scan(const std::vector<contracts::TorrentId>& removed) {
    std::size_t pruned = 0;
    for (const auto& id : removed) {
        if (state_.auto_categories.erase(id) > 0) ++pruned;
    }
    return pruned;
}

void MaintenanceModule::on_torrent_added(const contracts::TorrentAdded& event) {
    if (!config_ || torrents_ == nullptr || writes_ == nullptr) return;
    const auto cfg = config_();
    if (!cfg) return;
    // New torrents always force a site tag refresh regardless of maintenance_tag_mode.
    (void)handle_maintenance(event.id, event.dry_run, true);
    if (!cfg->add_episode_tags.enabled) return;
    if (qb_ == nullptr) return;
    const auto torrent = torrents_->find(event.id);
    if (!torrent) return;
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

void MaintenanceModule::on_queue_rebuilt(const contracts::QueueRebuilt&) {
    ++queue_rebuilt_;
    if (rebuild_hook_) rebuild_hook_();
}

}  // namespace auto_qb::maintenance