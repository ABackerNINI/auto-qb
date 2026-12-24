#pragma once

#include <map>
#include <memory>
#include <string>
#include <vector>

namespace auto_qb::contracts {

struct QbConfigView {
    std::string host = "127.0.0.1";
    std::string base_url = "http://127.0.0.1:8080";
    int port = 8080;
    std::string username;
    std::string password;
    std::string api_key;
};

struct RuntimeConfigView {
    double main_tick = 2.0;
    double sync_interval = 1.5;
    double state_save_interval = 120.0;
    int max_tasks_per_tick = 20;
    double interval = 60.0;
    std::string data_dir = "auto-qb-data";
    std::string state_file = "auto-qb-data/state.json";
};

struct TrackerConfigView {
    std::string name;
    std::vector<std::string> domains;
    std::vector<std::string> tags;
    std::vector<std::string> remove_tags;
    bool remove_similar_tags = false;
    std::vector<std::string> groups;
    std::vector<std::string> rules;
    int upload_speed_limit = 0;
    int download_speed_limit = 0;
};

struct RuleActionView {
    std::string type;
    std::vector<std::string> tags;
};

struct EpisodeTagsConfigView {
    bool enabled = false;
    std::string add_tag_single = "zE${episode_first}";
    std::string add_tag_multi = "zE${episode_first}-${episode_last}";
};

struct RuleView {
    std::string group;
    std::string name;
    std::string trigger = "interval";
    bool enabled = true;
    std::string size_condition;  // minimal skeleton: optional `size` comparator
    double cooldown = 0.0;
    std::string execute_once;    // "once" / "per_state" / empty
    std::vector<RuleActionView> actions;
};

struct HrChannelConfigView {
    bool enabled = false;
    std::string name;
    std::string host = "127.0.0.1";
    int port = 0;
    int discovery_port = 18788;
    std::string pairing = "auto";
    double request_timeout = 180.0;
};

struct HrSiteCheckConfigView {
    bool enabled = false;
    std::string tracker;
    double refresh_interval = 43200.0;
    double idle_refresh_interval = 86400.0;
    std::string adapter;
    std::string hr_page_url;
    std::string download_path;
    std::string page_param = "page";
    std::string listing;
    double required_seeding_time = 0.0;
    bool fetchable() const { return enabled && listing == "list"; }
};

struct HrCheckConfigView {
    bool enabled = false;
    double min_interval = 90.0;
    int max_requests_per_day = 240;
    int max_pages_per_wave = 30;
    std::string allow_window;
    std::string shared_dir;
    double reuse_window = 7200.0;
    HrChannelConfigView channel;
    std::map<std::string, HrSiteCheckConfigView> sites;
};

struct ConfigView {
    std::shared_ptr<const QbConfigView> qb;
    std::shared_ptr<const RuntimeConfigView> runtime;
    std::vector<TrackerConfigView> trackers;
    std::vector<RuleView> rules;
    EpisodeTagsConfigView add_episode_tags;
    bool remove_similar_tags = false;
    std::string maintenance_tag_mode = "interval";
    std::vector<std::string> delete_tags;
    std::vector<std::string> delete_tags_if_has_no_torrents;
    std::string skip_checking_tag = "zSkipChecked";
    bool dry_run_configured = false;
    HrCheckConfigView hr_check;
};

}  // namespace auto_qb::contracts