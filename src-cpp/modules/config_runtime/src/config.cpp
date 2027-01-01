#include "auto_qb/config_runtime/config.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <regex>
#include <cstdint>
#include <cstdlib>
#include <functional>
#include <iomanip>
#include <limits>
#include <optional>
#include <set>
#include <sstream>

#include "auto_qb/contracts/expr.hpp"
#include "auto_qb/contracts/rule_parsing.hpp"
#include "auto_qb/platform/fs.hpp"

namespace auto_qb::config_runtime {

using platform::Json;
namespace {
namespace rp = contracts::rule_parsing;

const std::set<std::string> kKnownConfigKeys = {
    "add_episode_tags", "data_dir", "delete_tags", "delete_tags_if_has_no_torrents", "download_fuse", "fs",
    "global_speed_limit_curve", "grouping", "hr", "hr_check", "interval", "log", "main_tick", "maintenance_tag_mode",
    "max_tasks_per_tick", "notify", "qb_traffic", "qbittorrent", "relocate", "remove_similar_tags", "schema_version",
    "skip_checking_tag", "state_file", "state_save_interval", "sync_interval", "trackers", "traffic_source", "web"};
const std::set<std::string> kKnownLogKeys = {"file", "format", "level", "max_bytes"};
const std::set<std::string> kKnownQbKeys = {"api_key", "host", "password", "port", "username"};
const std::set<std::string> kKnownGroupingKeys = {"check_missing_files", "cross_group_conflict_check", "enabled",
                                                  "missing_tag"};
const std::set<std::string> kKnownWebKeys = {"ctx_menu", "enabled", "host", "port", "skip_check_menu",
                                             "skip_local_verify", "token", "transfer", "visual_markers"};
const std::set<std::string> kKnownNotifyKeys = {"channels", "dedup_window", "enabled", "max_per_hour", "min_level",
                                                "quiet_hours"};
const std::set<std::string> kNotifyLevels = {"INFO", "WARNING", "ERROR"};
const std::set<std::string> kNotifyChannelTypes = {"platform"};
const std::set<std::string> kKnownCtxMenuLayerKeys = {"order", "hidden"};
const std::set<std::string> kKnownCtxMenuBranchKeys = {"order", "hidden", "sub"};
const std::set<std::string> kKnownVisualMarkerKeys = {"markers"};
const std::set<std::string> kKnownVisualMarkerEntryKeys = {"source", "value", "name", "color", "effect", "icon"};
const std::set<std::string> kVisualMarkerSources = {"tag", "category"};
const std::set<std::string> kVisualMarkerEffects = {"background"};
const std::set<std::string> kVisualMarkerColors = {"1", "2", "3", "4", "5", "6"};
const std::set<std::string> kVisualMarkerIcons = {
    "i-arrow-down", "i-arrow-up", "i-bell", "i-bolt", "i-calendar", "i-cards", "i-caret",
    "i-chart", "i-check", "i-check-circle", "i-chevron", "i-chevron-up", "i-clock",
    "i-close", "i-columns", "i-copy", "i-download", "i-drag", "i-ellipsis", "i-external",
    "i-eye", "i-eye-off", "i-filter", "i-folder", "i-folder-open", "i-gauge", "i-globe",
    "i-hash", "i-hdd", "i-history", "i-hourglass", "i-hr", "i-inbox", "i-info", "i-layers",
    "i-link", "i-list", "i-lock", "i-monitor", "i-orbit", "i-panel", "i-pause", "i-pencil",
    "i-percent", "i-play", "i-plus", "i-prism", "i-pulse", "i-refresh", "i-search",
    "i-select-all", "i-settings", "i-shield", "i-sliders", "i-sort", "i-spark", "i-tag",
    "i-timer", "i-traffic", "i-trash", "i-trash-x", "i-turtle", "i-tv", "i-undo", "i-upload",
    "i-warn", "i-x-circle"};
const std::set<std::string> kKnownTrackerKeys = {"domains", "download_speed_limit", "groups", "hr", "hr_check",
                                                 "remove_similar_tags", "remove_tags", "rules", "tags",
                                                 "upload_speed_limit"};
const std::set<std::string> kKnownRuleKeys = {"actions", "conditions", "cooldown", "enabled", "evaluation",
                                              "execute_once", "interval", "stop_following_rules_if", "trigger",
                                              "watch_fields"};
const std::set<std::string> kKnownHrKeys = {"add_category", "add_category_for_satisfied", "add_tag",
                                            "add_tag_for_satisfied", "exclude_categories", "exclude_tags",
                                            "overwrite_category", "overwrite_category_for_satisfied"};
const std::set<std::string> kKnownTrackerHrKeys = {"condition", "extra_seeding_time", "required_seeding_time",
                                                    "required_share_ratio"};
const std::set<std::string> kKnownAddEpisodeKeys = {"enabled", "add_tag_single", "add_tag_multi"};
const std::set<std::string> kKnownFsKeys = {"path_map"};
const std::set<std::string> kKnownDownloadFuseKeys = {"confirm_ticks", "download_limit", "enabled", "fuse_tag"};
const std::set<std::string> kKnownRelocateKeys = {
    "alias_file_threshold", "allow_uac", "assume_shared", "bt_backup", "enabled", "foreign_torrent", "hard_max_links",
    "low_space_warn", "move_stall_timeout", "move_warn_after", "pending_tag", "verify"};
const std::set<std::string> kKnownQbTrafficKeys = {"enabled", "flush_interval", "raw_window", "rollup_window",
                                                   "sample_interval_multiplier"};
const std::set<std::string> kKnownTrafficSourceKeys = {"caliber", "enabled", "global_traffic_monitor",
                                                       "global_traffic_monitor_cpp", "provider",
                                                       "refresh_interval", "traffic_monitor"};
const std::set<std::string> kKnownTrafficSourceTmKeys = {"dat_path"};
const std::set<std::string> kKnownTrafficSourceToolKeys = {"notify_cooldown_s", "tool_dir", "tool_exe"};
const std::set<std::string> kKnownTrafficSourceCppKeys = {"tool_dir", "tool_exe"};
const std::set<std::string> kKnownHrCheckKeys = {"allow_window", "channel", "enabled", "max_pages_per_wave",
                                                 "max_requests_per_day", "min_interval", "reuse_window",
                                                 "shared_dir", "sites"};
const std::set<std::string> kKnownHrChannelKeys = {"discovery_port", "enabled", "extension_id", "host", "name",
                                                   "pairing", "port", "request_timeout", "token"};
const std::set<std::string> kKnownHrSiteCheckKeys = {
    "enabled", "tracker", "refresh_interval", "idle_refresh_interval"};

bool is_valid_hr_site_id(const std::string& site) {
    if (site.empty() || site.size() > 64 || site == "." || site == "..") return false;
    for (char ch : site) {
        const bool ok = (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9') ||
                        ch == '_' || ch == '-';
        if (!ok) return false;
    }
    return true;
}

// 内置 HR 站点档案(对齐 Python site_presets.SITE_PRESETS): 页面事实代码写死, 配置只点选启用。
struct HrSitePreset {
    std::string id;
    std::string adapter;
    std::string web_domain;
    std::string tracker_domain;
    std::string page_path;
    std::string download_path;
    std::string page_param;
    std::string listing;
};
const std::vector<HrSitePreset> kHrSitePresets = {
    {"btschool", "btschool", "pt.btschool.club", "pt.btschool.club", "/myhr.php",
     "/download.php?id={id}", "page", "list"},
    {"carpt", "carpt", "carpt.net", "tracker.carpt.net", "/myhr.php", "/download.php?id={id}", "page",
     "list"},
};

std::string preset_page_url(const HrSitePreset& p) { return "https://" + p.web_domain + p.page_path; }

std::optional<const HrSitePreset*> find_hr_preset(const std::string& preset_id) {
    std::string key = rp::trim_copy(preset_id);
    for (auto& ch : key) ch = static_cast<char>(std::tolower(ch));
    for (const auto& p : kHrSitePresets) {
        if (p.id == key) return &p;
    }
    return std::nullopt;
}

// announce 域双向子域容错匹配(对齐 match_trackers), 归一化后比较。
// 定义在匿名命名空间之外(见文件末尾), 头文件导出以供测试直连双向子域用例。

std::string py_str(const Json& value) {
    if (value.is_string()) return value.get<std::string>();
    if (value.is_boolean()) return value.get<bool>() ? "True" : "False";
    if (value.is_null()) return "None";
    if (value.is_number_integer()) return std::to_string(value.get<std::int64_t>());
    if (value.is_number_unsigned()) return std::to_string(value.get<std::uint64_t>());
    if (value.is_number_float()) {
        std::ostringstream os;
        os << value.get<double>();
        return os.str();
    }
    return value.dump();
}

std::string py_list(const std::set<std::string>& items) {
    std::string out = "[";
    bool first = true;
    for (const auto& item : items) {
        if (!first) out += ", ";
        first = false;
        out += "'" + item + "'";
    }
    out += "]";
    return out;
}

std::string py_list(const std::vector<std::string>& items) {
    return py_list(std::set<std::string>(items.begin(), items.end()));
}

std::string python_type_name(const Json& value);

std::string fmt_num(double value) {
    if (std::floor(value) == value) return std::to_string(static_cast<std::int64_t>(value));
    std::ostringstream os;
    os << std::setprecision(6) << value;
    return os.str();
}

bool parse_bool(const Json& value, bool& out) {
    if (value.is_boolean()) {
        out = value.get<bool>();
        return true;
    }
    std::string s = py_str(value);
    return rp::parse_bool_text(s, out);
}

bool parse_int(const Json& value, std::int64_t& out) {
    if (value.is_number_integer()) {
        out = value.get<std::int64_t>();
        return true;
    }
    const std::string s = py_str(value);
    if (s.empty()) return false;
    std::size_t idx = 0;
    try {
        const auto parsed = std::stoll(s, &idx, 10);
        while (idx < s.size() && std::isspace(static_cast<unsigned char>(s[idx]))) ++idx;
        if (idx != s.size()) return false;
        out = parsed;
        return true;
    } catch (...) {
        return false;
    }
}

bool parse_time_value(const std::string& raw, double& out) {
    std::string s = raw;
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.front()))) s.erase(s.begin());
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.back()))) s.pop_back();
    if (s.empty()) {
        out = 0.0;
        return true;
    }
    std::string up = s;
    std::transform(up.begin(), up.end(), up.begin(), [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
    if (up.size() < 2) return false;
    const char unit = up.back();
    double multiplier = 0.0;
    if (unit == 'S') multiplier = 1.0;
    else if (unit == 'M') multiplier = 60.0;
    else if (unit == 'H') multiplier = 3600.0;
    else if (unit == 'D') multiplier = 86400.0;
    else return false;
    std::string number = up.substr(0, up.size() - 1);
    while (!number.empty() && std::isspace(static_cast<unsigned char>(number.back()))) number.pop_back();
    if (number.empty()) return false;
    for (char c : number) {
        if (!(std::isdigit(static_cast<unsigned char>(c)) || c == '.')) return false;
    }
    try {
        std::size_t idx = 0;
        const double value = std::stod(number, &idx);
        if (idx != number.size()) return false;
        out = value * multiplier;
        return true;
    } catch (...) {
        return false;
    }
}

bool parse_quantity(const std::string& raw, const std::vector<std::string>& units,
                    const std::vector<double>& multipliers, bool empty_zero, double& out, bool& known_unit) {
    known_unit = false;
    std::string s = raw;
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.front()))) s.erase(s.begin());
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.back()))) s.pop_back();
    if (s.empty() && empty_zero) {
        out = 0.0;
        known_unit = true;
        return true;
    }
    std::string up = s;
    std::transform(up.begin(), up.end(), up.begin(), [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
    for (std::size_t i = 0; i < units.size(); ++i) {
        if (up.size() >= units[i].size() && up.compare(up.size() - units[i].size(), units[i].size(), units[i]) == 0) {
            known_unit = true;
            std::string number = up.substr(0, up.size() - units[i].size());
            while (!number.empty() && std::isspace(static_cast<unsigned char>(number.back()))) number.pop_back();
            if (number.empty()) return false;
            for (char c : number) {
                if (!(std::isdigit(static_cast<unsigned char>(c)) || c == '.')) return false;
            }
            try {
                std::size_t idx = 0;
                const double value = std::stod(number, &idx);
                if (idx != number.size()) return false;
                out = value * multipliers[i];
                return true;
            } catch (...) {
                return false;
            }
        }
    }
    return false;
}

bool parse_fsize(const std::string& raw, double& out) {
    bool known = false;
    const std::vector<std::string> units = {"PIB", "TIB", "GIB", "MIB", "KIB", "B"};
    const std::vector<double> mult = {std::pow(1024.0, 5), std::pow(1024.0, 4), std::pow(1024.0, 3),
                                      std::pow(1024.0, 2), 1024.0, 1.0};
    const bool ok = parse_quantity(raw, units, mult, false, out, known);
    return ok && known;
}

bool parse_speed(const std::string& raw, double& out);

contracts::DownloadFuseConfigView parse_download_fuse(const Json& spec) {
    contracts::DownloadFuseConfigView out;
    if (!spec.is_object()) return out;

    if (spec.contains("enabled")) {
        bool enabled = out.enabled;
        if (parse_bool(spec.at("enabled"), enabled)) out.enabled = enabled;
    }
    if (spec.contains("download_limit")) {
        double speed = 0.0;
        if (parse_speed(py_str(spec.at("download_limit")), speed)) {
            out.download_limit_bytes_per_second = static_cast<std::int64_t>(speed);
        }
    }
    if (spec.contains("confirm_ticks")) {
        std::int64_t ticks = out.confirm_ticks;
        if (parse_int(spec.at("confirm_ticks"), ticks)) {
            out.confirm_ticks = static_cast<int>(ticks);
        }
    }
    if (spec.contains("fuse_tag") && spec.at("fuse_tag").is_string()) {
        out.fuse_tag = spec.at("fuse_tag").get<std::string>();
    }
    return out;
}

bool parse_speed(const std::string& raw, double& out) {
    bool known = false;
    const std::vector<std::string> units = {"GIB/S", "MIB/S", "KIB/S", "B/S"};
    const std::vector<double> mult = {std::pow(1024.0, 3), std::pow(1024.0, 2), 1024.0, 1.0};
    const bool ok = parse_quantity(raw, units, mult, true, out, known);
    return ok && known;
}

void add_error(std::vector<std::string>& errors, const std::string& where, const std::string& message) {
    errors.push_back(where + ": " + message);
}

void check_unknown_keys(const Json& spec, const std::set<std::string>& known, const std::string& where,
                        std::vector<std::string>& errors) {
    if (!spec.is_object()) return;
    std::set<std::string> unknown;
    std::set<std::string> allowed = known;
    for (auto it = spec.begin(); it != spec.end(); ++it) {
        if (it.key().size() >= 6 && it.key().compare(it.key().size() - 6, 6, "_rules") == 0 &&
            where == "config") {
            allowed.insert(it.key());
        } else if (allowed.find(it.key()) == allowed.end()) {
            unknown.insert(it.key());
        }
    }
    if (!unknown.empty()) {
        add_error(errors, where, "未知键 " + py_list(unknown) + ", 可用键: " + py_list(allowed));
    }
}

void try_time(const Json& value, const std::string& where, std::vector<std::string>& errors, bool positive = false,
              double min_s = -1.0, double max_s = -1.0) {
    double seconds = 0.0;
    if (!parse_time_value(py_str(value), seconds)) {
        add_error(errors, where, "无效时间格式: " + py_str(value));
        return;
    }
    if (positive && seconds <= 0.0) add_error(errors, where, "必须为正时间: " + py_str(value));
    if (min_s >= 0.0 && seconds < min_s) add_error(errors, where, "须 >= " + fmt_num(min_s) + "s");
    if (max_s >= 0.0 && seconds > max_s) add_error(errors, where, "须 <= " + fmt_num(max_s) + "s");
}

bool parse_hr_time(const Json& value, double& out) {
    if (value.is_number()) {
        out = value.get<double>();
        return true;
    }
    if (!value.is_string()) return false;
    std::string s = value.get<std::string>();
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.front()))) s.erase(s.begin());
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.back()))) s.pop_back();
    if (s.empty()) return false;
    try {
        std::size_t idx = 0;
        double v = std::stod(s, &idx);
        if (idx == s.size()) { out = v; return true; }
    } catch (...) {
    }
    return parse_time_value(s, out);
}

// 对齐 Python parse_hr_condition: "80%" -> ("dlratio", 0.8); "10MiB" -> ("dlsize", bytes);
// 缺省/空串 -> ("dlratio", 0.8)。非法(非数字百分比、0%/>100%、0 下载量)返回 false。
bool parse_hr_condition(const std::string& raw, std::string& type, double& value) {
    std::string s = raw;
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.front()))) s.erase(s.begin());
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.back()))) s.pop_back();
    if (s.empty()) {
        type = "dlratio";
        value = 0.8;
        return true;
    }
    if (s.back() == '%') {
        double ratio = 0.0;
        try {
            std::size_t idx = 0;
            ratio = std::stod(s.substr(0, s.size() - 1), &idx) / 100.0;
            while (idx < s.size() - 1 && std::isspace(static_cast<unsigned char>(s[idx]))) ++idx;
            if (idx != s.size() - 1) return false;
        } catch (...) {
            return false;
        }
        if (!std::isfinite(ratio) || ratio <= 0.0 || ratio > 1.0) return false;
        type = "dlratio";
        value = ratio;
        return true;
    }
    double bytes = 0.0;
    if (!parse_fsize(s, bytes) || bytes <= 0.0) return false;
    type = "dlsize";
    value = bytes;
    return true;
}

void try_hr_time(const Json& value, const std::string& where, std::vector<std::string>& errors, bool positive = false,
                 double min_s = -1.0, double max_s = -1.0) {
    double seconds = 0.0;
    if (!parse_hr_time(value, seconds)) {
        add_error(errors, where, "无效时间格式: " + py_str(value));
        return;
    }
    if (positive && seconds <= 0.0) add_error(errors, where, "必须为正时间: " + py_str(value));
    if (min_s >= 0.0 && seconds < min_s) add_error(errors, where, "须 >= " + fmt_num(min_s) + "s");
    if (max_s >= 0.0 && seconds > max_s) add_error(errors, where, "须 <= " + fmt_num(max_s) + "s");
}

void try_bool(const Json& value, const std::string& where, std::vector<std::string>& errors) {
    bool parsed = false;
    if (!parse_bool(value, parsed)) add_error(errors, where, "无效布尔值: " + py_str(value));
}

bool is_bare_zero_duration(const Json& value) {
    if (value.is_boolean()) return false;
    if (value.is_number()) return value.get<double>() == 0.0;
    if (!value.is_string()) return false;
    std::string text = value.get<std::string>();
    while (!text.empty() && std::isspace(static_cast<unsigned char>(text.front()))) text.erase(text.begin());
    while (!text.empty() && std::isspace(static_cast<unsigned char>(text.back()))) text.pop_back();
    return text == "0";
}

bool parse_hhmm_window_bound(const std::string& text, int& minute) {
    static const std::regex kHhmm(R"(^([01]\d|2[0-3]):([0-5]\d)$)");
    std::smatch match;
    if (!std::regex_match(text, match, kHhmm)) return false;
    minute = std::stoi(match[1]) * 60 + std::stoi(match[2]);
    return true;
}

void validate_time_window(const Json& value, const std::string& where,
                          std::vector<std::string>& errors) {
    if (value.is_null()) return;
    if (!value.is_string()) {
        add_error(errors, where, "须为 'HH:MM-HH:MM'(可跨午夜)");
        return;
    }
    std::string text = rp::trim_copy(value.get<std::string>());
    if (text.empty()) return;
    const auto dash = text.find('-');
    if (dash == std::string::npos || dash == 0 || dash + 1 >= text.size()) {
        add_error(errors, where, "须为 'HH:MM-HH:MM'(可跨午夜): " + text);
        return;
    }
    int start = 0;
    int end = 0;
    if (!parse_hhmm_window_bound(text.substr(0, dash), start) ||
        !parse_hhmm_window_bound(text.substr(dash + 1), end)) {
        add_error(errors, where, "须为 'HH:MM-HH:MM'(可跨午夜): " + text);
    }
}

void validate_ctx_layer(const Json& layer, const std::string& where,
                        const std::set<std::string>& allowed_keys,
                        std::vector<std::string>& errors) {
    if (!layer.is_object()) {
        add_error(errors, where, "必须是字典");
        return;
    }
    check_unknown_keys(layer, allowed_keys, where, errors);
    for (const char* key : {"order", "hidden"}) {
        if (!layer.contains(key)) continue;
        const Json& value = layer.at(key);
        if (!value.is_array()) {
            add_error(errors, where + "." + key, "必须是字符串数组");
            continue;
        }
        for (std::size_t i = 0; i < value.size(); ++i) {
            const Json& item = value[i];
            if (!item.is_string() || item.get<std::string>().empty()) {
                add_error(errors, where + "." + key + "[" + std::to_string(i) + "]",
                          "必须是非空字符串");
                continue;
            }
            const std::string token = item.get<std::string>();
            if (std::string(key) == "order" && token.find(':') != std::string::npos &&
                token.rfind("sep:", 0) != 0) {
                add_error(errors, where + ".order[" + std::to_string(i) + "]",
                          "分隔线 token 须以 'sep:' 开头: '" + token + "'");
            }
        }
    }
}

void validate_ctx_menu(const Json& spec, const std::string& where,
                       std::vector<std::string>& errors) {
    if (!spec.is_object()) {
        add_error(errors, where, "必须是字典");
        return;
    }
    for (auto it = spec.begin(); it != spec.end(); ++it) {
        const std::string branch_where = where + "." + it.key();
        if (!it.value().is_object()) {
            add_error(errors, branch_where, "必须是字典");
            continue;
        }
        validate_ctx_layer(it.value(), branch_where, kKnownCtxMenuBranchKeys, errors);
        if (it.value().contains("sub")) {
            validate_ctx_layer(it.value().at("sub"), branch_where + ".sub",
                               kKnownCtxMenuLayerKeys, errors);
        }
    }
}

void validate_visual_markers(const Json& spec, const std::string& where,
                             std::vector<std::string>& errors) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, where, "必须是字典");
        return;
    }
    check_unknown_keys(spec, kKnownVisualMarkerKeys, where, errors);
    if (!spec.contains("markers") || spec.at("markers").is_null()) return;
    const Json& markers = spec.at("markers");
    if (!markers.is_array()) {
        add_error(errors, where + ".markers", "必须是列表");
        return;
    }

    std::set<std::pair<std::string, std::string>> seen;
    for (std::size_t i = 0; i < markers.size(); ++i) {
        const std::string item_where = where + ".markers[" + std::to_string(i) + "]";
        const Json& item = markers[i];
        if (!item.is_object()) {
            add_error(errors, item_where, "必须是字典");
            continue;
        }
        check_unknown_keys(item, kKnownVisualMarkerEntryKeys, item_where, errors);

        bool source_ok = false;
        if (!item.contains("source") || item.at("source").is_null() ||
            (item.at("source").is_string() &&
             rp::trim_copy(item.at("source").get<std::string>()).empty())) {
            add_error(errors, item_where + ".source",
                      "不能为空, 可选: " + py_list(kVisualMarkerSources));
        } else if (!item.at("source").is_string() ||
                   !kVisualMarkerSources.count(item.at("source").get<std::string>())) {
            add_error(errors, item_where + ".source",
                      "取值非法: '" + py_str(item.at("source")) + "', 可选: " +
                          py_list(kVisualMarkerSources));
        } else {
            source_ok = true;
        }

        for (const char* key : {"value", "name"}) {
            if (!item.contains(key) || item.at(key).is_null()) {
                add_error(errors, item_where + "." + key,
                          std::string("不能为空(") +
                              (std::string(key) == "value" ? "匹配值" : "显示名") + ")");
            } else if (!item.at(key).is_string()) {
                add_error(errors, item_where + "." + key,
                          "必须是字符串(当前为 " + python_type_name(item.at(key)) + ")");
            } else if (rp::trim_copy(item.at(key).get<std::string>()).empty()) {
                add_error(errors, item_where + "." + key, "不能为空");
            }
        }

        if (!item.contains("color") || item.at("color").is_null() ||
            (item.at("color").is_string() &&
             rp::trim_copy(item.at("color").get<std::string>()).empty())) {
            add_error(errors, item_where + ".color",
                      "不能为空, 可选色号: " + py_list(kVisualMarkerColors));
        } else if (item.at("color").is_boolean() || !item.at("color").is_string() ||
                   !kVisualMarkerColors.count(
                       rp::trim_copy(item.at("color").get<std::string>()))) {
            add_error(errors, item_where + ".color",
                      "色号非法: '" + py_str(item.at("color")) + "', 可选色号: " +
                          py_list(kVisualMarkerColors));
        }

        if (item.contains("effect") && !item.at("effect").is_null()) {
            const Json& effect = item.at("effect");
            if (effect.is_string() && rp::trim_copy(effect.get<std::string>()).empty()) {
                // Empty/whitespace falls back to background.
            } else if (!effect.is_string() ||
                       !kVisualMarkerEffects.count(
                           rp::trim_copy(effect.get<std::string>()))) {
                add_error(errors, item_where + ".effect",
                          "取值非法: '" + py_str(effect) + "', 可选: " +
                              py_list(kVisualMarkerEffects));
            }
        }

        if (item.contains("icon") && !item.at("icon").is_null()) {
            const Json& icon = item.at("icon");
            if (icon.is_string() && rp::trim_copy(icon.get<std::string>()).empty()) {
                // Empty icon falls back to the slot icon.
            } else if (!icon.is_string() ||
                       !kVisualMarkerIcons.count(rp::trim_copy(icon.get<std::string>()))) {
                add_error(errors, item_where + ".icon",
                          "图标非法: '" + py_str(icon) + "', 可选 symbol: " +
                              py_list(kVisualMarkerIcons));
            }
        }

        if (source_ok && item.contains("value") && item.at("value").is_string()) {
            const std::string source = item.at("source").get<std::string>();
            const std::string value =
                rp::trim_copy(item.at("value").get<std::string>());
            if (!value.empty()) {
                const auto identity = std::make_pair(source, value);
                if (seen.count(identity)) {
                    add_error(errors, item_where,
                              "重复(同一 源+值 只允许出现一次): " + source + "/" + value);
                } else {
                    seen.insert(identity);
                }
            }
        }
    }
}

void try_port(const Json& value, const std::string& where, std::vector<std::string>& errors) {
    std::int64_t port = 0;
    if (!parse_int(value, port)) {
        add_error(errors, where, "必须是整数: " + py_str(value));
        return;
    }
    if (port < 1 || port > 65535) add_error(errors, where, "超出范围 1-65535: " + std::to_string(port));
}

std::string python_type_name(const Json& value) {
    if (value.is_string()) return "str";
    if (value.is_number_integer() || value.is_number_unsigned() || value.is_number_float()) return "int";
    if (value.is_boolean()) return "bool";
    if (value.is_array()) return "list";
    if (value.is_object()) return "dict";
    return "NoneType";
}

void try_speed(const Json& value, const std::string& where, std::vector<std::string>& errors) {
    double speed = 0.0;
    const std::string raw = py_str(value);
    if (!parse_speed(raw, speed)) {
        // Distinguish malformed unit from malformed shape like Python parse_speed.
        std::string up = raw;
        std::transform(up.begin(), up.end(), up.begin(), [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
        if (up.find("B/S") != std::string::npos) {
            add_error(errors, where, "无效速度格式(需使用iB单位, 如 10MiB/s): " + raw);
        } else {
            add_error(errors, where, "无效速度格式: " + raw);
        }
    }
}

Json strip_none_impl(const Json& value, std::vector<std::string> path) {
    // Mirrors Python config.validation.core._strip_none: null/empty strings mean unset,
    // except tri_state HR fields at config.trackers.<name>.hr.<key> ("" = override to empty).
    static const std::set<std::string> kTriStateSiteKeys = {"add_category", "add_category_for_satisfied",
                                                             "add_tag", "add_tag_for_satisfied"};
    auto is_tri_state_site_leaf = [&](const std::string& key, const Json& v) {
        if (!(v.is_string() && v.get<std::string>().empty())) return false;
        return path.size() == 4 && path[0] == "config" && path[1] == "trackers" && path[3] == "hr" &&
               kTriStateSiteKeys.contains(key);
    };
    if (value.is_object()) {
        Json out = Json::object();
        for (auto it = value.begin(); it != value.end(); ++it) {
            if (it.value().is_null()) continue;
            if (it.value().is_string() && it.value().get<std::string>().empty() &&
                !is_tri_state_site_leaf(it.key(), it.value())) {
                continue;
            }
            auto next_path = path;
            next_path.push_back(it.key());
            out[it.key()] = strip_none_impl(it.value(), std::move(next_path));
        }
        return out;
    }
    if (value.is_array()) {
        Json out = Json::array();
        for (const auto& item : value) {
            if (item.is_null()) continue;
            if (item.is_string() && item.get<std::string>().empty()) continue;
            out.push_back(strip_none_impl(item, path));
        }
        return out;
    }
    return value;
}

void validate_log(const Json& spec, std::vector<std::string>& errors) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, "config.log", "必须是字典");
        return;
    }
    check_unknown_keys(spec, kKnownLogKeys, "config.log", errors);
    if (spec.contains("level")) {
        std::string level = py_str(spec.at("level"));
        std::transform(level.begin(), level.end(), level.begin(), [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
        if (level != "DEBUG" && level != "INFO" && level != "WARNING" && level != "ERROR" && level != "CRITICAL") {
            add_error(errors, "config.log.level",
                      "非法日志等级 '" + py_str(spec.at("level")) + "', 可选: DEBUG/INFO/WARNING/ERROR/CRITICAL");
        }
    }
    if (spec.contains("max_bytes")) {
        double bytes = 0.0;
        if (!parse_fsize(py_str(spec.at("max_bytes")), bytes)) {
            add_error(errors, "config.log.max_bytes", "无效大小格式: " + py_str(spec.at("max_bytes")));
        } else if (bytes < 1024.0 * 1024.0 || bytes > 1024.0 * 1024.0 * 1024.0) {
            add_error(errors, "config.log.max_bytes", "须在 1MiB-1GiB 范围内: " + py_str(spec.at("max_bytes")));
        }
    }
}

// Remove URL userinfo from a host value before placing it in an error message.
// e.g. ftp://user:secret@qb.example.com:21 -> ftp://qb.example.com:21
std::string redact_url_userinfo(const std::string& url) {
    const auto scheme_pos = url.find("://");
    if (scheme_pos == std::string::npos) return url;
    const auto authority_start = scheme_pos + 3;
    auto authority_end = url.find_first_of("/?#", authority_start);
    if (authority_end == std::string::npos) authority_end = url.size();
    if (authority_end <= authority_start) return url;
    const auto at = url.rfind('@', authority_end - 1);
    if (at == std::string::npos || at < authority_start) return url;
    return url.substr(0, authority_start) + url.substr(at + 1);
}

void validate_qbittorrent(const Json& spec, std::vector<std::string>& errors) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, "config.qbittorrent", "必须是字典");
        return;
    }
    check_unknown_keys(spec, kKnownQbKeys, "config.qbittorrent", errors);
    if (spec.contains("port")) try_port(spec.at("port"), "config.qbittorrent.port", errors);
    for (const auto& key : {"username", "password", "api_key"}) {
        if (spec.contains(key) && !spec.at(key).is_string()) {
            add_error(errors, std::string("config.qbittorrent.") + key, "必须是字符串");
        }
    }
    if (spec.contains("host") && spec.at("host").is_string()) {
        const std::string host = py_str(spec.at("host"));
        const auto pos = host.find("://");
        if (pos != std::string::npos) {
            std::string scheme = host.substr(0, pos);
            std::transform(scheme.begin(), scheme.end(), scheme.begin(),
                           [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            if (scheme != "http" && scheme != "https") {
                add_error(errors, "config.qbittorrent.host",
                          "仅支持 http:// 或 https:// scheme，且 https 启用证书校验: " +
                              redact_url_userinfo(host));
            }
        }
    }
}

void validate_grouping(const Json& spec, std::vector<std::string>& errors) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, "config.grouping", "必须是字典");
        return;
    }
    check_unknown_keys(spec, kKnownGroupingKeys, "config.grouping", errors);
    for (const auto& key : {"enabled", "check_missing_files", "cross_group_conflict_check"}) {
        if (spec.contains(key)) try_bool(spec.at(key), std::string("config.grouping.") + key, errors);
    }
    if (spec.contains("missing_tag")) {
        if (!spec.at("missing_tag").is_string() ||
            rp::trim_copy(spec.at("missing_tag").get<std::string>()).empty()) {
            add_error(errors, "config.grouping.missing_tag", "必须是非空字符串");
        }
    }
}

const std::set<std::string> kKnownTransferKeys = {"targets"};
const std::set<std::string> kKnownTransferTargetKeys = {
    "name", "type", "base_url", "username", "password", "api_key", "enabled", "fields",
    "after_state", "skip_check", "path_map"};
const std::set<std::string> kKnownTransferPathMapKeys = {"from", "to"};

// Match Python str() for the scalar values used in transfer enum diagnostics.
// Numeric/bool/null values are invalid enum values, not type errors.
std::string transfer_enum_display(const Json& value) {
    if (value.is_string()) return value.get<std::string>();
    if (value.is_boolean()) return value.get<bool>() ? "True" : "False";
    if (value.is_null()) return "None";
    return value.dump();
}

bool is_http_url_shape(const std::string& value) {
    const std::string trimmed = rp::trim_copy(value);
    const auto scheme_pos = trimmed.find("://");
    if (scheme_pos == std::string::npos || scheme_pos == 0) return false;
    std::string scheme = trimmed.substr(0, scheme_pos);
    std::transform(scheme.begin(), scheme.end(), scheme.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    if (scheme != "http" && scheme != "https") return false;
    const std::string rest = trimmed.substr(scheme_pos + 3);
    if (rest.empty() || rest.front() == '/' || rest.front() == '?' || rest.front() == '#') {
        return false;
    }
    return true;
}

contracts::TransferConfigView parse_transfer_config_impl(const Json& spec) {
    contracts::TransferConfigView out;
    if (!spec.is_object() || !spec.contains("targets") || !spec.at("targets").is_array()) {
        return out;
    }
    for (const auto& item : spec.at("targets")) {
        if (!item.is_object()) continue;
        contracts::TransferTargetView target;
        target.name = item.contains("name")
                          ? rp::trim_copy(py_str(item.at("name")))
                          : "";
        target.type = item.contains("type") && item.at("type").is_string()
                          ? item.at("type").get<std::string>()
                          : "qb";
        target.base_url = item.contains("base_url")
                              ? rp::trim_copy(py_str(item.at("base_url")))
                              : "";
        target.username = item.contains("username") ? py_str(item.at("username")) : "";
        target.password = item.contains("password") ? py_str(item.at("password")) : "";
        target.api_key = item.contains("api_key") ? py_str(item.at("api_key")) : "";
        if (item.contains("enabled")) parse_bool(item.at("enabled"), target.enabled);
        if (item.contains("skip_check")) parse_bool(item.at("skip_check"), target.skip_check);
        if (item.contains("after_state") && item.at("after_state").is_string()) {
            target.after_state = item.at("after_state").get<std::string>();
        }
        target.fields = contracts::default_transfer_fields();
        if (item.contains("fields") && item.at("fields").is_object()) {
            for (auto it = item.at("fields").begin(); it != item.at("fields").end(); ++it) {
                if (target.fields.find(it.key()) == target.fields.end()) continue;
                bool value = target.fields.at(it.key());
                if (parse_bool(it.value(), value)) target.fields[it.key()] = value;
            }
        }
        if (item.contains("path_map") && item.at("path_map").is_array()) {
            for (const auto& entry : item.at("path_map")) {
                if (!entry.is_object()) continue;
                contracts::TransferPathMapView mapping;
                mapping.from = entry.contains("from")
                                   ? rp::trim_copy(py_str(entry.at("from")))
                                   : "";
                mapping.to = entry.contains("to")
                                 ? rp::trim_copy(py_str(entry.at("to")))
                                 : "";
                target.path_map.push_back(std::move(mapping));
            }
        }
        out.targets.push_back(std::move(target));
    }
    return out;
}

contracts::WebConfigView parse_web_config_impl(const Json& spec) {
    contracts::WebConfigView out;
    if (!spec.is_object()) return out;
    if (spec.contains("enabled")) parse_bool(spec.at("enabled"), out.enabled);
    if (spec.contains("host") && spec.at("host").is_string()) {
        out.host = rp::trim_copy(py_str(spec.at("host")));
    }
    if (spec.contains("port")) {
        std::int64_t port = out.port;
        if (parse_int(spec.at("port"), port)) {
            out.port = static_cast<int>(port);
        }
    }
    if (spec.contains("token") && spec.at("token").is_string()) {
        out.token = spec.at("token").get<std::string>();
    }
    if (spec.contains("skip_local_verify")) {
        parse_bool(spec.at("skip_local_verify"), out.skip_local_verify);
    }
    if (spec.contains("skip_check_menu")) {
        parse_bool(spec.at("skip_check_menu"), out.skip_check_menu);
    }
    if (spec.contains("ctx_menu") && !spec.at("ctx_menu").is_null()) {
        out.ctx_menu_json = spec.at("ctx_menu").dump();
    }
    if (spec.contains("transfer")) {
        out.transfer = parse_transfer_config_impl(spec.at("transfer"));
    }
    return out;
}

contracts::NotifyConfigView parse_notify_config_impl(const Json& spec) {
    contracts::NotifyConfigView out;
    if (!spec.is_object()) return out;
    if (spec.contains("enabled")) parse_bool(spec.at("enabled"), out.enabled);
    if (spec.contains("min_level") && spec.at("min_level").is_string()) {
        out.min_level = rp::trim_copy(py_str(spec.at("min_level")));
        std::transform(out.min_level.begin(), out.min_level.end(),
                       out.min_level.begin(),
                       [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
    }
    if (spec.contains("quiet_hours") && spec.at("quiet_hours").is_string()) {
        out.quiet_hours = rp::trim_copy(py_str(spec.at("quiet_hours")));
    }
    if (spec.contains("max_per_hour") && spec.at("max_per_hour").is_number_integer()) {
        out.max_per_hour = static_cast<int>(spec.at("max_per_hour").get<std::int64_t>());
    }
    if (spec.contains("dedup_window")) {
        const Json& dedup = spec.at("dedup_window");
        double seconds = 0.0;
        if (is_bare_zero_duration(dedup)) {
            out.dedup_window_seconds = 0.0;
        } else if (parse_time_value(py_str(dedup), seconds)) {
            out.dedup_window_seconds = seconds;
        } else if (dedup.is_number()) {
            out.dedup_window_seconds = dedup.get<double>();
        }
    }
    if (spec.contains("channels") && spec.at("channels").is_array()) {
        out.channels.clear();
        for (const Json& item : spec.at("channels")) {
            if (!item.is_object()) continue;
            contracts::NotifyChannelView channel;
            bool valid = false;
            if (item.contains("type") && item.at("type").is_string()) {
                const std::string type = item.at("type").get<std::string>();
                const bool options_ok =
                    !item.contains("options") || item.at("options").is_object();
                if (kNotifyChannelTypes.count(type) && options_ok) {
                    valid = true;
                    channel.type = type;
                    if (item.contains("options")) {
                        for (auto opt = item.at("options").begin();
                             opt != item.at("options").end(); ++opt) {
                            channel.options[opt.key()] =
                                opt.value().is_string() ? opt.value().get<std::string>()
                                                        : opt.value().dump();
                        }
                    }
                }
            } else if (!item.contains("type") && item.size() == 1) {
                auto it = item.begin();
                if (kNotifyChannelTypes.count(it.key()) && it.value().is_object()) {
                    valid = true;
                    channel.type = it.key();
                    for (auto opt = it.value().begin(); opt != it.value().end(); ++opt) {
                        channel.options[opt.key()] =
                            opt.value().is_string() ? opt.value().get<std::string>()
                                                    : opt.value().dump();
                    }
                }
            }
            if (valid) out.channels.push_back(std::move(channel));
        }
    }
    return out;
}

void validate_transfer_fields(const Json& spec, const std::string& where,
                              std::vector<std::string>& errors) {
    if (!spec.is_object()) {
        add_error(errors, where,
                  "必须是字典(键: " + py_list(contracts::transfer_field_keys()) + ")");
        return;
    }
    check_unknown_keys(spec, std::set<std::string>(contracts::transfer_field_keys().begin(),
                                                  contracts::transfer_field_keys().end()),
                       where, errors);
    for (const auto& key : contracts::transfer_field_keys()) {
        if (!spec.contains(key)) continue;
        const Json& value = spec.at(key);
        if (!value.is_boolean()) {
            add_error(errors, where + "." + key,
                      "必须是布尔值(当前为 " + python_type_name(value) + ")");
            continue;
        }
        const bool parsed = value.get<bool>();
        if (key == "save_path" && !parsed) {
            add_error(errors, where + ".save_path",
                      "保存路径锁死必开(同机硬约束: 关掉 = 目标侧数据不可达, 违反转移底线)");
        }
    }
}

void validate_transfer_path_map(const Json& spec, const std::string& where,
                                std::vector<std::string>& errors) {
    if (!spec.is_array()) {
        add_error(errors, where, "必须是列表");
        return;
    }
    for (std::size_t i = 0; i < spec.size(); ++i) {
        const std::string entry_where = where + "[" + std::to_string(i) + "]";
        const auto& item = spec.at(i);
        if (!item.is_object()) {
            add_error(errors, entry_where, "必须是字典 {from, to}");
            continue;
        }
        check_unknown_keys(item, kKnownTransferPathMapKeys, entry_where, errors);
        for (const char* side : {"from", "to"}) {
            const std::string field_where = entry_where + "." + side;
            if (!item.contains(side) || item.at(side).is_null()) {
                add_error(errors, field_where, "不能为空");
            } else if (!item.at(side).is_string()) {
                add_error(errors, field_where,
                          "必须是字符串(当前为 " + python_type_name(item.at(side)) + ")");
            } else if (rp::trim_copy(item.at(side).get<std::string>()).empty()) {
                add_error(errors, field_where, "不能为空");
            }
        }
    }
}

void validate_transfer(const Json& spec, std::vector<std::string>& errors) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, "config.web.transfer", "必须是字典");
        return;
    }
    check_unknown_keys(spec, kKnownTransferKeys, "config.web.transfer", errors);
    if (!spec.contains("targets") || spec.at("targets").is_null()) return;
    const auto& raw = spec.at("targets");
    const std::string where = "config.web.transfer.targets";
    if (!raw.is_array()) {
        add_error(errors, where, "必须是列表");
        return;
    }

    std::map<std::string, std::size_t> seen_names;
    for (std::size_t i = 0; i < raw.size(); ++i) {
        const std::string item_where = where + "[" + std::to_string(i) + "]";
        const auto& item = raw.at(i);
        if (!item.is_object()) {
            add_error(errors, item_where, "必须是字典");
            continue;
        }
        check_unknown_keys(item, kKnownTransferTargetKeys, item_where, errors);

        const std::string name =
            item.contains("name") && item.at("name").is_string()
                ? rp::trim_copy(item.at("name").get<std::string>())
                : "";
        if (name.empty()) {
            add_error(errors, item_where + ".name", "不能为空");
        } else if (seen_names.count(name)) {
            add_error(errors, item_where + ".name",
                      "与 targets[" + std::to_string(seen_names.at(name)) + "] 重名: " + name);
        } else {
            seen_names[name] = i;
        }

        if (item.contains("type")) {
            const std::string type = transfer_enum_display(item.at("type"));
            if (type != "qb" && type != "tr") {
                add_error(errors, item_where + ".type",
                          "取值非法: '" + type + "', 可选: qb/tr");
            }
        }

        const std::string base_url =
            item.contains("base_url") ? rp::trim_copy(py_str(item.at("base_url"))) : "";
        if (!base_url.empty() && !is_http_url_shape(base_url)) {
            add_error(errors, item_where + ".base_url",
                      "须为 http(s) URL(如 http://127.0.0.1:8080): " +
                          redact_url_userinfo(base_url));
        }

        bool enabled = false;
        if (item.contains("enabled")) {
            if (parse_bool(item.at("enabled"), enabled)) {
                // try_bool records the same parse failure as Python's _try.
            } else {
                try_bool(item.at("enabled"), item_where + ".enabled", errors);
            }
        }
        if (enabled && base_url.empty()) {
            add_error(errors, item_where + ".base_url",
                      "目标启用时必须配置(须为 http(s) URL)");
        }

        if (item.contains("after_state")) {
            const std::string after_state = transfer_enum_display(item.at("after_state"));
            if (after_state != "keep" && after_state != "paused") {
                add_error(errors, item_where + ".after_state",
                          "取值非法: '" + after_state + "', 可选: keep/paused");
            }
        }
        if (item.contains("skip_check")) {
            bool parsed = false;
            if (!parse_bool(item.at("skip_check"), parsed)) {
                try_bool(item.at("skip_check"), item_where + ".skip_check", errors);
            }
        }
        if (item.contains("fields")) {
            validate_transfer_fields(item.at("fields"), item_where + ".fields", errors);
        }
        if (item.contains("path_map")) {
            validate_transfer_path_map(item.at("path_map"), item_where + ".path_map", errors);
        }
    }
}

void validate_web(const Json& spec, std::vector<std::string>& errors) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, "config.web", "必须是字典");
        return;
    }
    check_unknown_keys(spec, kKnownWebKeys, "config.web", errors);
    if (spec.contains("enabled")) try_bool(spec.at("enabled"), "config.web.enabled", errors);
    if (spec.contains("host")) {
        if (!spec.at("host").is_string() || py_str(spec.at("host")).find_first_not_of(" \t\r\n") == std::string::npos) {
            add_error(errors, "config.web.host", "必须是非空字符串");
        }
    }
    if (spec.contains("port")) try_port(spec.at("port"), "config.web.port", errors);
    if (spec.contains("token")) {
        if (!spec.at("token").is_string()) {
            add_error(errors, "config.web.token", "必须是字符串");
        } else {
            bool ascii = true;
            for (unsigned char c : py_str(spec.at("token"))) {
                if (c > 0x7f) ascii = false;
            }
            if (!ascii) {
                add_error(errors, "config.web.token",
                          "含非 ASCII 字符 —— 请改用纯 ASCII 字符(字母/数字/符号; 留空 = 首次启动随机生成)");
            }
        }
    }
    for (const auto& key : {"skip_local_verify", "skip_check_menu"}) {
        if (spec.contains(key)) try_bool(spec.at(key), std::string("config.web.") + key, errors);
    }
    if (spec.contains("ctx_menu")) {
        validate_ctx_menu(spec.at("ctx_menu"), "config.web.ctx_menu", errors);
    }
    if (spec.contains("visual_markers")) {
        validate_visual_markers(spec.at("visual_markers"),
                                "config.web.visual_markers", errors);
    }
    if (spec.contains("transfer")) {
        validate_transfer(spec.at("transfer"), errors);
    }
}

bool normalize_period(const Json& value, std::string& out) {
    std::string s = py_str(value);
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.front()))) s.erase(s.begin());
    while (!s.empty() && std::isspace(static_cast<unsigned char>(s.back()))) s.pop_back();
    std::transform(s.begin(), s.end(), s.begin(), [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
    if (s == "DAY" || s == "D" || s == "1D") {
        out = "day";
        return true;
    }
    if (s == "MONTH") {
        out = "month";
        return true;
    }
    if (s.size() >= 2 && s.back() == 'D') {
        const std::string digits = s.substr(0, s.size() - 1);
        bool all_digits = !digits.empty();
        for (char c : digits) {
            if (!std::isdigit(static_cast<unsigned char>(c))) all_digits = false;
        }
        if (all_digits) {
            try {
                const auto n = std::stoll(digits);
                if (n >= 1) {
                    out = std::to_string(n) + "D";
                    return true;
                }
            } catch (...) {
            }
        }
    }
    return false;
}

void validate_curve_points(const Json& raw_list, const std::string& where, const std::string& direction_key,
                           std::vector<std::string>& errors) {
    if (!raw_list.is_array() || raw_list.empty()) {
        add_error(errors, where, "必须是非空列表");
        return;
    }
    double prev_threshold = 0.0;
    for (std::size_t j = 0; j < raw_list.size(); ++j) {
        const std::string pos = where + "[" + std::to_string(j) + "]";
        const auto& entry = raw_list[j];
        if (!entry.is_object() || entry.size() != 1) {
            add_error(errors, pos, "必须为单项映射: 阈值: {" + direction_key + ": 速度}");
            continue;
        }
        const auto threshold_key = entry.begin().key();
        const auto& speed_spec = entry.begin().value();
        double threshold = 0.0;
        if (!parse_fsize(threshold_key, threshold)) {
            add_error(errors, pos, "无效大小格式: " + threshold_key);
            continue;
        }
        if (threshold <= 0.0) {
            add_error(errors, pos, "阈值必须大于 0: " + threshold_key);
        } else if (threshold <= prev_threshold) {
            add_error(errors, pos, "阈值必须严格递增: " + threshold_key);
        } else {
            prev_threshold = threshold;
        }
        if (!speed_spec.is_object()) {
            add_error(errors, pos, "速度配置必须是字典");
        } else if (speed_spec.size() != 1) {
            std::set<std::string> extra;
            for (auto it = speed_spec.begin(); it != speed_spec.end(); ++it) {
                if (it.key() != direction_key) extra.insert(it.key());
            }
            add_error(errors, pos, "未知键: " + py_list(extra));
        } else if (!speed_spec.contains(direction_key)) {
            add_error(errors, pos, "缺少 " + direction_key);
        } else {
            double speed = 0.0;
            if (!parse_speed(py_str(speed_spec.at(direction_key)), speed)) {
                add_error(errors, pos, "无效速度格式: " + py_str(speed_spec.at(direction_key)));
            }
        }
    }
}

void validate_global_speed_limit_curve(const Json& spec, std::vector<std::string>& errors) {
    const std::string where = "config.global_speed_limit_curve";
    if (!spec.is_object()) {
        add_error(errors, where, "必须是字典");
        return;
    }
    std::set<std::string> unknown;
    for (auto it = spec.begin(); it != spec.end(); ++it) {
        if (it.key() != "curves" && it.key() != "interval" && it.key() != "enabled") unknown.insert(it.key());
    }
    if (!unknown.empty()) add_error(errors, where, "未知键: " + py_list(unknown));
    if (spec.contains("interval")) try_time(spec.at("interval"), where + ".interval", errors, true);
    if (spec.contains("enabled")) try_bool(spec.at("enabled"), where + ".enabled", errors);
    if (!spec.contains("curves") || !spec.at("curves").is_array() || spec.at("curves").empty()) {
        add_error(errors, where + ".curves", "必须是非空列表");
        return;
    }
    std::set<std::string> seen_periods;
    const auto& curves = spec.at("curves");
    for (std::size_t i = 0; i < curves.size(); ++i) {
        std::string cwhere = where + ".curves[" + std::to_string(i) + "]";
        const auto& item = curves[i];
        if (!item.is_object() || item.size() != 1 || !item.contains("curve")) {
            add_error(errors, cwhere, "必须为单项映射: curve: {period/upload_curve/download_curve}");
            continue;
        }
        const auto& curve_spec = item.at("curve");
        if (!curve_spec.is_object()) {
            add_error(errors, cwhere, "curve 必须是字典");
            continue;
        }
        cwhere += ".curve";
        std::set<std::string> curve_unknown;
        for (auto it = curve_spec.begin(); it != curve_spec.end(); ++it) {
            if (it.key() != "period" && it.key() != "upload_curve" && it.key() != "download_curve") {
                curve_unknown.insert(it.key());
            }
        }
        if (!curve_unknown.empty()) add_error(errors, cwhere, "未知键: " + py_list(curve_unknown));
        if (!curve_spec.contains("period")) {
            add_error(errors, cwhere, "缺少 period");
        } else {
            std::string period;
            if (!normalize_period(curve_spec.at("period"), period)) {
                add_error(errors, cwhere + ".period",
                          "无效 period(支持: day/1D, month, ND 如 7D): " + py_str(curve_spec.at("period")));
            } else if (!seen_periods.insert(period).second) {
                add_error(errors, cwhere, "重复 period: " + py_str(curve_spec.at("period")));
            }
        }
        if (!curve_spec.contains("upload_curve") && !curve_spec.contains("download_curve")) {
            add_error(errors, cwhere, "需配置 upload_curve 和/或 download_curve");
        }
        if (curve_spec.contains("upload_curve")) {
            validate_curve_points(curve_spec.at("upload_curve"), cwhere + ".upload_curve", "upload_speed_limit", errors);
        }
        if (curve_spec.contains("download_curve")) {
            validate_curve_points(curve_spec.at("download_curve"), cwhere + ".download_curve", "download_speed_limit", errors);
        }
    }
}

contracts::SpeedPolicyConfigView parse_speed_policy(const Json& spec) {
    contracts::SpeedPolicyConfigView out;
    if (!spec.is_object()) return out;

    if (spec.contains("enabled")) {
        bool enabled = true;
        if (parse_bool(spec.at("enabled"), enabled)) out.enabled = enabled;
    }
    if (spec.contains("interval")) {
        double interval = 0.0;
        if (parse_time_value(py_str(spec.at("interval")), interval) && interval > 0.0) {
            out.interval_seconds = interval;
        }
    }
    if (!spec.contains("curves") || !spec.at("curves").is_array()) return out;

    auto parse_points = [&](const Json& raw, const char* direction) {
        std::optional<std::vector<contracts::SpeedCurvePointView>> points;
        if (!raw.is_array()) return points;
        std::vector<contracts::SpeedCurvePointView> parsed;
        for (const auto& entry : raw) {
            if (!entry.is_object() || entry.empty()) continue;
            const auto threshold_key = entry.begin().key();
            const auto& speed_spec = entry.begin().value();
            double threshold = 0.0;
            double speed = 0.0;
            if (!parse_fsize(threshold_key, threshold) || threshold <= 0.0) continue;
            if (!speed_spec.is_object() || !speed_spec.contains(direction)) continue;
            if (!parse_speed(py_str(speed_spec.at(direction)), speed) || speed < 0.0) continue;
            contracts::SpeedCurvePointView point;
            point.threshold_bytes = static_cast<std::int64_t>(threshold);
            point.speed_bytes_per_second = static_cast<std::int64_t>(speed);
            parsed.push_back(point);
        }
        if (!parsed.empty()) points = std::move(parsed);
        return points;
    };

    for (const auto& item : spec.at("curves")) {
        if (!item.is_object() || !item.contains("curve") || !item.at("curve").is_object()) continue;
        const auto& curve_json = item.at("curve");
        contracts::SpeedPeriodCurveView curve;
        std::string period;
        if (curve_json.contains("period") &&
            normalize_period(curve_json.at("period"), period)) {
            curve.period = period;
        }
        if (curve_json.contains("upload_curve")) {
            curve.upload_points = parse_points(curve_json.at("upload_curve"), "upload_speed_limit");
        }
        if (curve_json.contains("download_curve")) {
            curve.download_points =
                parse_points(curve_json.at("download_curve"), "download_speed_limit");
        }
        if (!curve.period.empty() &&
            (curve.upload_points.has_value() || curve.download_points.has_value())) {
            out.curves.push_back(std::move(curve));
        }
    }
    return out;
}

void check_str_list(const Json& value, const std::string& where, std::vector<std::string>& errors);

void validate_hr(const Json& spec, std::vector<std::string>& errors) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, "config.hr", "必须是字典");
        return;
    }
    check_unknown_keys(spec, kKnownHrKeys, "config.hr", errors);
    for (const auto& key : {"overwrite_category", "overwrite_category_for_satisfied"}) {
        if (spec.contains(key)) try_bool(spec.at(key), "config.hr." + std::string(key), errors);
    }
    for (const auto& key : {"exclude_tags", "exclude_categories"}) {
        if (!spec.contains(key)) continue;
        check_str_list(spec.at(key), "config.hr." + std::string(key), errors);
        const auto& list = spec.at(key);
        if (list.is_array()) {
            for (std::size_t i = 0; i < list.size(); ++i) {
                const std::string pat = py_str(list[i]);
                if (pat.rfind("regex:", 0) != 0) continue;
                try {
                    std::string body = pat.substr(6);
                    bool ignore_case = false;
                    if (body.rfind("(?i)", 0) == 0) {
                        ignore_case = true;
                        body = body.substr(4);
                    }
                    (void)std::regex(body, ignore_case ? std::regex::icase : std::regex::ECMAScript);
                } catch (const std::regex_error& e) {
                    add_error(errors, "config.hr." + std::string(key) + "[" + std::to_string(i) + "]",
                              std::string("非法正则: ") + e.what());
                }
            }
        }
    }
    for (const auto& key : {"add_tag", "add_category", "add_tag_for_satisfied", "add_category_for_satisfied"}) {
        if (spec.contains(key) && !spec.at(key).is_string()) {
            add_error(errors, "config.hr." + std::string(key), "必须是字符串");
        }
    }
}

// 对齐 Python _validate_tracker_hr: 站点 hr 段的键面/必填/时间/比例/条件校验。
void validate_tracker_hr(const Json& spec, const std::string& where, std::vector<std::string>& errors) {
    if (!spec.is_object()) {
        add_error(errors, where, "必须是字典");
        return;
    }
    std::set<std::string> allowed = kKnownTrackerHrKeys;
    allowed.insert(kKnownHrKeys.begin(), kKnownHrKeys.end());
    check_unknown_keys(spec, allowed, where, errors);

    const bool has_req = spec.contains("required_seeding_time") &&
                         !py_str(spec.at("required_seeding_time")).empty();
    if (!has_req) {
        add_error(errors, where, "缺少必填键 required_seeding_time(要求做种时间, 如 3D)");
    } else {
        try_time(spec.at("required_seeding_time"), where + ".required_seeding_time", errors);
    }
    if (spec.contains("extra_seeding_time")) {
        try_time(spec.at("extra_seeding_time"), where + ".extra_seeding_time", errors);
    }
    if (spec.contains("required_share_ratio")) {
        double ratio = 0.0;
        bool ratio_ok = false;
        if (spec.at("required_share_ratio").is_number()) {
            ratio = spec.at("required_share_ratio").get<double>();
            ratio_ok = true;
        } else {
            const std::string rtext = rp::trim_copy(py_str(spec.at("required_share_ratio")));
            try {
                std::size_t idx = 0;
                const double parsed = std::stod(rtext, &idx);
                if (idx == rtext.size() && std::isfinite(parsed)) {
                    ratio = parsed;
                    ratio_ok = true;
                }
            } catch (...) {
                ratio_ok = false;
            }
        }
        if (!ratio_ok) {
            add_error(errors, where + ".required_share_ratio", "必须为数字");
            ratio = -1.0;
        } else if (ratio < 0.0 || ratio > 100.0) {
            add_error(errors, where + ".required_share_ratio", "须为 [0, 100] 的数字");
        }
    }
    if (spec.contains("condition")) {
        std::string type;
        double value = 0.0;
        if (!parse_hr_condition(py_str(spec.at("condition")), type, value)) {
            add_error(errors, where + ".condition", "无效条件(如 80% 或 10MiB): " + py_str(spec.at("condition")));
        }
    }
    for (const auto& key : {"overwrite_category", "overwrite_category_for_satisfied"}) {
        if (spec.contains(key)) try_bool(spec.at(key), where + "." + std::string(key), errors);
    }
    for (const auto& key : {"exclude_tags", "exclude_categories"}) {
        if (!spec.contains(key)) continue;
        check_str_list(spec.at(key), where + "." + std::string(key), errors);
        const auto& list = spec.at(key);
        if (list.is_array()) {
            for (std::size_t i = 0; i < list.size(); ++i) {
                const std::string pat = py_str(list[i]);
                if (pat.rfind("regex:", 0) != 0) continue;
                try {
                    std::string body = pat.substr(6);
                    bool ignore_case = false;
                    if (body.rfind("(?i)", 0) == 0) {
                        ignore_case = true;
                        body = body.substr(4);
                    }
                    (void)std::regex(body, ignore_case ? std::regex::icase : std::regex::ECMAScript);
                } catch (const std::regex_error& e) {
                    add_error(errors, where + "." + std::string(key) + "[" + std::to_string(i) + "]",
                              std::string("非法正则: ") + e.what());
                }
            }
        }
    }
}

void validate_download_fuse(const Json& spec, std::vector<std::string>& errors) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, "config.download_fuse", "必须是字典");
        return;
    }
    check_unknown_keys(spec, kKnownDownloadFuseKeys, "config.download_fuse", errors);
    if (spec.contains("enabled")) try_bool(spec.at("enabled"), "config.download_fuse.enabled", errors);
    if (spec.contains("download_limit")) {
        const auto& raw = spec.at("download_limit");
        double speed = 0.0;
        const std::string raw_text = py_str(raw);
        if (!parse_speed(raw_text, speed)) {
            std::string up = raw_text;
            std::transform(up.begin(), up.end(), up.begin(),
                           [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
            if (up.find("B/S") != std::string::npos) {
                add_error(errors, "config.download_fuse.download_limit",
                          "无效速度格式(需使用iB单位, 如 10MiB/s): " + raw_text);
            } else {
                add_error(errors, "config.download_fuse.download_limit",
                          "无效速度格式: " + raw_text);
            }
        } else {
            const auto bytes = static_cast<std::int64_t>(speed);
            if (bytes <= 0) {
                add_error(errors, "config.download_fuse.download_limit",
                          "必须 > 0(qB 语义 0 = 不限速)");
            } else if (bytes % 1024 != 0) {
                add_error(errors, "config.download_fuse.download_limit",
                          "须为整数 KiB: " + raw_text);
            } else {
                const std::int64_t kib = bytes / 1024;
                if (kib % 2 == 0) {
                    add_error(errors, "config.download_fuse.download_limit",
                              "KiB 数须为奇数: " + std::to_string(kib));
                } else if (kib > 1024) {
                    add_error(errors, "config.download_fuse.download_limit",
                              "须 <= 1024KiB: " + std::to_string(kib));
                }
            }
        }
    }
    if (spec.contains("confirm_ticks")) {
        std::int64_t n = 0;
        if (!parse_int(spec.at("confirm_ticks"), n)) {
            add_error(errors, "config.download_fuse.confirm_ticks", "必须是整数: " + py_str(spec.at("confirm_ticks")));
        } else if (n < 1 || n > 20) {
            add_error(errors, "config.download_fuse.confirm_ticks", "须在 1-20 范围内: " + std::to_string(n));
        }
    }
    if (spec.contains("fuse_tag")) {
        const auto& tag_value = spec.at("fuse_tag");
        if (!tag_value.is_string() || rp::trim_copy(tag_value.get<std::string>()).empty()) {
            add_error(errors, "config.download_fuse.fuse_tag", "必须是非空字符串");
        } else {
            const std::string tag = tag_value.get<std::string>();
            if (tag.find(',') != std::string::npos) {
                add_error(errors, "config.download_fuse.fuse_tag",
                          "不得包含逗号(qB 标签分隔符): " + tag);
            } else if (tag != rp::trim_copy(tag)) {
                add_error(errors, "config.download_fuse.fuse_tag",
                          "首尾不得含空白(qB 会裁剪): " + tag);
            }
        }
    }
}

void validate_fs(const Json& spec, std::vector<std::string>& errors) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, "config.fs", "必须是字典");
        return;
    }
    check_unknown_keys(spec, kKnownFsKeys, "config.fs", errors);
    if (!spec.contains("path_map") || spec.at("path_map").is_null()) return;
    const auto& raw = spec.at("path_map");
    const std::string where = "config.fs.path_map";
    if (!raw.is_array()) {
        add_error(errors, where, "必须是列表");
        return;
    }
    for (std::size_t i = 0; i < raw.size(); ++i) {
        const std::string w = where + "[" + std::to_string(i) + "]";
        const auto& item = raw[i];
        if (!item.is_object()) {
            add_error(errors, w, "必须是字典 {from, to}");
            continue;
        }
        for (const auto& key : {"from", "to"}) {
            if (!item.contains(key) || !item.at(key).is_string() || py_str(item.at(key)).empty()) {
                add_error(errors, w + "." + key, "不能为空");
            } else if (std::string(key) == "to" && py_str(item.at(key)).front() != '/') {
                add_error(errors, w + ".to", "必须是以 / 开头的容器挂载点(如 /mnt/downloads): " + py_str(item.at(key)));
            }
        }
    }
}

void validate_relocate(const Json& spec, std::vector<std::string>& errors) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, "config.relocate", "必须是字典");
        return;
    }
    check_unknown_keys(spec, kKnownRelocateKeys, "config.relocate", errors);
    for (const auto& key : {"enabled", "allow_uac", "assume_shared", "foreign_torrent"}) {
        if (spec.contains(key)) try_bool(spec.at(key), "config.relocate." + std::string(key), errors);
    }
    std::map<std::string, std::int64_t> parsed_ints;
    for (const auto& key : {"alias_file_threshold", "hard_max_links"}) {
        if (!spec.contains(key)) continue;
        std::int64_t n = 0;
        if (!parse_int(spec.at(key), n)) {
            add_error(errors, "config.relocate." + std::string(key) + "(须为整数)",
                      "invalid literal for int() with base 10: '" + py_str(spec.at(key)) + "'");
        } else {
            if (n < 1) add_error(errors, "config.relocate." + std::string(key), "须 >= 1: " + py_str(spec.at(key)));
            parsed_ints[key] = n;
        }
    }
    if (!parsed_ints.empty()) {
        const std::int64_t threshold = parsed_ints.count("alias_file_threshold")
                                           ? parsed_ints["alias_file_threshold"]
                                           : static_cast<std::int64_t>(contracts::RelocateConfigView{}.alias_file_threshold);
        const std::int64_t hard_max = parsed_ints.count("hard_max_links")
                                          ? parsed_ints["hard_max_links"]
                                          : static_cast<std::int64_t>(contracts::RelocateConfigView{}.hard_max_links);
        if (threshold > hard_max) {
            add_error(errors, "config.relocate",
                      "alias_file_threshold(" + std::to_string(threshold) + ") 不得大于 hard_max_links(" +
                          std::to_string(hard_max) +
                          "): 文件数 < 阈值的组走逐文件链接时不再受硬上限约束(链接爆炸防护失效)");
        }
    }
    for (const auto& key : {"move_stall_timeout", "move_warn_after"}) {
        if (spec.contains(key)) try_time(spec.at(key), "config.relocate." + std::string(key), errors, true);
    }
    if (spec.contains("low_space_warn")) {
        double bytes = 0.0;
        if (!parse_fsize(py_str(spec.at("low_space_warn")), bytes)) {
            add_error(errors, "config.relocate.low_space_warn", "无效大小格式: " + py_str(spec.at("low_space_warn")));
        } else if (bytes < 0.0) {
            add_error(errors, "config.relocate.low_space_warn", "不能为负数: " + py_str(spec.at("low_space_warn")));
        }
    }
    if (spec.contains("verify")) {
        if (!spec.at("verify").is_string()) {
            add_error(errors, "config.relocate.verify", "必须是字符串");
        } else {
            std::string mode = py_str(spec.at("verify"));
            mode.erase(0, mode.find_first_not_of(" \t\r\n"));
            if (!mode.empty()) mode.erase(mode.find_last_not_of(" \t\r\n") + 1);
            std::transform(mode.begin(), mode.end(), mode.begin(),
                           [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            if (mode != "size" && mode != "sample") {
                add_error(errors, "config.relocate.verify",
                          "取值非法: '" + py_str(spec.at("verify")) + "', 可选: size/sample");
            }
        }
    }
    if (spec.contains("pending_tag")) {
        const auto& raw = spec.at("pending_tag");
        if (!raw.is_null() && !raw.is_string()) {
            add_error(errors, "config.relocate.pending_tag", "须为字符串(留空 = 不打标签)");
        } else if (raw.is_string()) {
            const std::string tag = py_str(raw);
            std::string trimmed = tag;
            trimmed.erase(0, trimmed.find_first_not_of(" \t\r\n"));
            if (!trimmed.empty()) trimmed.erase(trimmed.find_last_not_of(" \t\r\n") + 1);
            if (!trimmed.empty()) {
                if (trimmed.rfind("zRelocate", 0) != 0) {
                    add_error(errors, "config.relocate.pending_tag",
                              "必须落在保留命名空间(以 zRelocate 开头): '" + tag + "'");
                }
                if (trimmed.find(',') != std::string::npos) {
                    add_error(errors, "config.relocate.pending_tag",
                              "不能含逗号(qB 标签分隔符): '" + tag + "'");
                }
            }
        }
    }
    if (spec.contains("bt_backup") && !spec.at("bt_backup").is_null() && !spec.at("bt_backup").is_string()) {
        add_error(errors, "config.relocate.bt_backup", "必须是字符串");
    }
}

void validate_notify_details(const Json& spec, std::vector<std::string>& errors) {
    if (spec.is_null() || !spec.is_object()) return;
    if (spec.contains("min_level")) {
        const Json& raw_level = spec.at("min_level");
        std::string level = py_str(raw_level);
        std::transform(level.begin(), level.end(), level.begin(),
                       [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
        if (!raw_level.is_string() || !kNotifyLevels.count(level)) {
            add_error(errors, "config.notify.min_level",
                      "须为 INFO/WARNING/ERROR 之一: '" + py_str(raw_level) + "'");
        }
    }
    if (spec.contains("quiet_hours")) {
        validate_time_window(spec.at("quiet_hours"), "config.notify.quiet_hours", errors);
    }
    if (spec.contains("max_per_hour")) {
        std::int64_t n = 0;
        if (!parse_int(spec.at("max_per_hour"), n)) {
            add_error(errors, "config.notify.max_per_hour", "必须为整数: " + py_str(spec.at("max_per_hour")));
        } else if (n <= 0) {
            add_error(errors, "config.notify.max_per_hour", "必须为正整数");
        } else if (n > 100) {
            add_error(errors, "config.notify.max_per_hour", "须 <= 100");
        }
    }
    if (spec.contains("dedup_window")) {
        const Json& dedup = spec.at("dedup_window");
        if (!is_bare_zero_duration(dedup)) {
            try_time(dedup, "config.notify.dedup_window", errors, false, -1.0, 86400.0);
        }
    }
    if (spec.contains("channels")) {
        const Json& ch = spec.at("channels");
        if (!ch.is_array() || ch.empty()) {
            add_error(errors, "config.notify.channels", "必须是非空列表");
            return;
        }
        for (std::size_t i = 0; i < ch.size(); ++i) {
            const std::string where = "config.notify.channels[" + std::to_string(i) + "]";
            const Json& item = ch[i];
            if (!item.is_object()) {
                add_error(errors, where, "必须是字典");
                continue;
            }

            const bool type_shape = item.contains("type");
            const bool legacy_map_shape = item.size() == 1 && !type_shape;
            if (type_shape) {
                static const std::set<std::string> kTypeOptionKeys = {"type", "options"};
                check_unknown_keys(item, kTypeOptionKeys, where, errors);
                if (!item.at("type").is_string() ||
                    !kNotifyChannelTypes.count(item.at("type").get<std::string>())) {
                    add_error(errors, where + ".type",
                              "未知渠道类型: '" + py_str(item.at("type")) +
                                  "', 可用: " + py_list(kNotifyChannelTypes));
                }
                if (item.contains("options") && !item.at("options").is_object()) {
                    add_error(errors, where + ".options", "必须是字典");
                }
            } else if (legacy_map_shape) {
                auto it = item.begin();
                if (!kNotifyChannelTypes.count(it.key())) {
                    add_error(errors, where,
                              "未知渠道 '" + it.key() + "', 可用: " +
                                  py_list(kNotifyChannelTypes));
                }
                if (!it.value().is_object()) {
                    add_error(errors, where + "." + it.key(), "必须是字典");
                }
            } else {
                add_error(errors, where,
                          "必须是单键渠道映射(如 - platform: {})或 {type: platform, options: {}}");
            }
        }
    }
}

void validate_qb_traffic(const Json& spec, std::vector<std::string>& errors,
                         std::optional<double> main_tick = std::nullopt) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, "config.qb_traffic", "必须是字典");
        return;
    }
    check_unknown_keys(spec, kKnownQbTrafficKeys, "config.qb_traffic", errors);
    if (spec.contains("enabled")) try_bool(spec.at("enabled"), "config.qb_traffic.enabled", errors);
    if (spec.contains("sample_interval_multiplier")) {
        const auto& raw = spec.at("sample_interval_multiplier");
        const std::string where = "config.qb_traffic.sample_interval_multiplier";
        std::int64_t n = 0;
        bool mult_ok = false;
        if (raw.is_boolean()) {
            add_error(errors, where, "须为整数倍数(int >= 1), 不接受布尔值: " + py_str(raw));
        } else if (raw.is_number_float()) {
            add_error(errors, where, "须为整数倍数(int >= 1), 不接受浮点值(写 1 而非 1.0): " + py_str(raw));
        } else if (!parse_int(raw, n)) {
            add_error(errors, where,
                      "须为整数倍数(int >= 1): " + py_str(raw) + "(旧秒值写法已退役, 如 main_tick=2s 时 30s 写 15)");
        } else if (n < 1) {
            add_error(errors, where, "须 >= 1(1 = 1 倍 main_tick): " + py_str(raw));
        } else {
            mult_ok = true;
        }
        if (mult_ok && main_tick.has_value() && std::isfinite(*main_tick) && *main_tick > 0.0) {
            const double effective = static_cast<double>(n) * *main_tick;
            constexpr double kSampleIntervalMaxS = 600.0;
            if (effective > kSampleIntervalMaxS) {
                add_error(errors, where,
                          "有效采样间隔 " + std::to_string(n) + " x main_tick(" + fmt_num(*main_tick) + "s) = " +
                              fmt_num(effective) + "s 超过上限 " + fmt_num(kSampleIntervalMaxS) + "s");
            }
        }
    }
    if (spec.contains("flush_interval")) {
        const auto& raw_value = spec.at("flush_interval");
        const std::string raw = py_str(raw_value);
        double seconds = 0.0;
        if (!parse_time_value(raw, seconds)) {
            add_error(errors, "config.qb_traffic.flush_interval", "无效时间格式: " + raw);
        } else if (seconds < 60.0) {
            add_error(errors, "config.qb_traffic.flush_interval", "须 >= 60s");
        } else if (seconds > 3600.0) {
            add_error(errors, "config.qb_traffic.flush_interval", "须 <= 3600s");
        } else if (seconds != std::floor(seconds)) {
            add_error(errors, "config.qb_traffic.flush_interval", "须为整数秒: " + raw);
        }
    }
    if (spec.contains("raw_window")) {
        try_time(spec.at("raw_window"), "config.qb_traffic.raw_window", errors, true, 3600.0, 90.0 * 86400.0);
    }
    if (spec.contains("rollup_window")) {
        try_time(spec.at("rollup_window"), "config.qb_traffic.rollup_window", errors, true, 7.0 * 86400.0);
    }
}

void validate_traffic_source(const Json& spec, std::vector<std::string>& errors) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, "config.traffic_source", "必须是字典");
        return;
    }
    const std::string where = "config.traffic_source";
    check_unknown_keys(spec, kKnownTrafficSourceKeys, where, errors);
    std::optional<bool> enabled_parsed;
    if (spec.contains("enabled")) {
        bool parsed = false;
        if (parse_bool(spec.at("enabled"), parsed)) enabled_parsed = parsed;
        try_bool(spec.at("enabled"), where + ".enabled", errors);
    }
    if (spec.contains("refresh_interval")) {
        try_time(spec.at("refresh_interval"), where + ".refresh_interval", errors, false, 10.0, 3600.0);
    }
    std::string provider = "traffic_monitor";
    if (spec.contains("provider") && !spec.at("provider").is_null()) {
        const auto& node = spec.at("provider");
        const bool falsey = (node.is_boolean() && !node.get<bool>()) ||
                            (node.is_number() && !node.is_boolean() && node.get<double>() == 0.0);
        if (!falsey) {
            std::string raw = py_str(node);
            while (!raw.empty() && std::isspace(static_cast<unsigned char>(raw.front()))) raw.erase(raw.begin());
            while (!raw.empty() && std::isspace(static_cast<unsigned char>(raw.back()))) raw.pop_back();
            if (!raw.empty()) provider = raw;
        }
    }
    if (provider != "traffic_monitor" && provider != "global_traffic_monitor" &&
        provider != "global_traffic_monitor_cpp") {
        add_error(errors, where + ".provider",
                  "取值非法: '" + (spec.contains("provider") ? py_str(spec.at("provider")) : std::string()) +
                      "', 可选: traffic_monitor/global_traffic_monitor/global_traffic_monitor_cpp");
    }
    // 自动化口径(对齐 Python validation._validate_traffic_source): wan(默认)/total;
    // null/False/0/空串等 falsey 兜底 wan 放行, 仅非空非白名单才报错。
    if (spec.contains("caliber")) {
        const auto& cal_node = spec.at("caliber");
        const bool falsey = cal_node.is_null() ||
                            (cal_node.is_boolean() && !cal_node.get<bool>()) ||
                            (cal_node.is_number() && !cal_node.is_boolean() && cal_node.get<double>() == 0.0);
        if (!falsey) {
            std::string caliber = py_str(cal_node);
            while (!caliber.empty() && std::isspace(static_cast<unsigned char>(caliber.front())))
                caliber.erase(caliber.begin());
            while (!caliber.empty() && std::isspace(static_cast<unsigned char>(caliber.back()))) caliber.pop_back();
            if (!caliber.empty() && caliber != "wan" && caliber != "total") {
                add_error(errors, where + ".caliber",
                          "取值非法: '" + py_str(cal_node) + "', 可选: wan/total");
            }
        }
    }
    const Json& tm = spec.contains("traffic_monitor") ? spec.at("traffic_monitor") : Json(nullptr);
    if (!tm.is_null()) {
        if (!tm.is_object()) {
            add_error(errors, where + ".traffic_monitor", "必须是字典");
        } else {
            check_unknown_keys(tm, kKnownTrafficSourceTmKeys, where + ".traffic_monitor", errors);
            if (tm.contains("dat_path") && !tm.at("dat_path").is_string()) {
                add_error(errors, where + ".traffic_monitor.dat_path", "必须是字符串(路径)");
            }
        }
    }
    const Json& tool = spec.contains("global_traffic_monitor") ? spec.at("global_traffic_monitor") : Json(nullptr);
    if (!tool.is_null()) {
        if (!tool.is_object()) {
            add_error(errors, where + ".global_traffic_monitor", "必须是字典");
        } else {
            check_unknown_keys(tool, kKnownTrafficSourceToolKeys, where + ".global_traffic_monitor", errors);
            for (const auto* key : {"tool_dir", "tool_exe"}) {
                if (tool.contains(key) && !tool.at(key).is_string()) {
                    add_error(errors, where + ".global_traffic_monitor." + key, "必须是字符串(路径)");
                }
            }
            if (tool.contains("notify_cooldown_s")) {
                const auto& value = tool.at("notify_cooldown_s");
                const std::string raw = py_str(value);
                bool bare_zero = (value.is_number() && !value.is_boolean() && value.get<double>() == 0.0) ||
                                 (value.is_string() && raw.find_first_not_of(" \t\r\n") != std::string::npos &&
                                  raw.substr(raw.find_first_not_of(" \t\r\n"),
                                             raw.find_last_not_of(" \t\r\n") -
                                                 raw.find_first_not_of(" \t\r\n") + 1) == "0");
                if (!bare_zero) {
                    try_time(value, where + ".global_traffic_monitor.notify_cooldown_s", errors, false, 0.0,
                             86400.0);
                }
            }
        }
    }
    const Json& cpp = spec.contains("global_traffic_monitor_cpp") ? spec.at("global_traffic_monitor_cpp") : Json(nullptr);
    if (!cpp.is_null()) {
        if (!cpp.is_object()) {
            add_error(errors, where + ".global_traffic_monitor_cpp", "必须是字典");
        } else {
            check_unknown_keys(cpp, kKnownTrafficSourceCppKeys, where + ".global_traffic_monitor_cpp", errors);
            for (const auto* key : {"tool_dir", "tool_exe"}) {
                if (cpp.contains(key) && !cpp.at(key).is_string()) {
                    add_error(errors, where + ".global_traffic_monitor_cpp." + key, "必须是字符串(路径)");
                }
            }
        }
    }
    const bool source_off = enabled_parsed.has_value() && !*enabled_parsed;
    if (provider == "traffic_monitor" && !source_off) {
        bool has_dat = false;
        if (tm.is_object() && tm.contains("dat_path") && tm.at("dat_path").is_string()) {
            const std::string dat = py_str(tm.at("dat_path"));
            has_dat = dat.find_first_not_of(" \t\r\n") != std::string::npos;
        }
        if (!has_dat) {
            add_error(errors, where + ".traffic_monitor.dat_path",
                      "provider=traffic_monitor 时必须配置非空的 dat 文件路径");
        }
    }
}

void validate_notify(const Json& spec, std::vector<std::string>& errors) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, "config.notify", "必须是字典");
        return;
    }
    check_unknown_keys(spec, kKnownNotifyKeys, "config.notify", errors);
    if (spec.contains("enabled")) try_bool(spec.at("enabled"), "config.notify.enabled", errors);
}

void validate_tags_lists(const Json& cfg, std::vector<std::string>& errors) {
    for (const auto& key : {"delete_tags", "delete_tags_if_has_no_torrents"}) {
        if (!cfg.contains(key)) continue;
        const auto& value = cfg.at(key);
        if (!value.is_array()) {
            add_error(errors, std::string("config.") + key, "必须是列表");
            continue;
        }
        for (std::size_t i = 0; i < value.size(); ++i) {
            if (!value[i].is_string() || py_str(value[i]).find_first_not_of(" \t\r\n") == std::string::npos) {
                add_error(errors, std::string("config.") + key + "[" + std::to_string(i) + "]", "必须是非空字符串");
            }
        }
    }
}

void check_rule_refs(const Json& refs, const Json& rules_config, const std::string& where,
                     std::vector<std::string>& errors) {
    if (!refs.is_array()) return;
    std::map<std::string, int> seen;
    for (std::size_t i = 0; i < refs.size(); ++i) {
        const std::string raw = py_str(refs[i]);
        std::string trimmed = raw;
        while (!trimmed.empty() && std::isspace(static_cast<unsigned char>(trimmed.front()))) trimmed.erase(trimmed.begin());
        while (!trimmed.empty() && std::isspace(static_cast<unsigned char>(trimmed.back()))) trimmed.pop_back();
        if (trimmed.empty() || trimmed[0] != '@' || trimmed.substr(1).find_first_not_of(" \t\r\n") == std::string::npos) {
            add_error(errors, where, "规则引用必须以 @ 开头: '" + raw + "' (如 '@规则集' 或 '@规则集.规则名')");
            continue;
        }
        const std::string target = trimmed.substr(1);
        if (target.find('.') != std::string::npos) {
            const auto dot = target.find('.');
            const std::string group = target.substr(0, dot);
            const std::string rule = target.substr(dot + 1);
            if (!rules_config.contains(group) || !rules_config.at(group).is_object() ||
                !rules_config.at(group).contains(rule)) {
                add_error(errors, where, "引用的规则不存在: @" + target);
            }
        } else if (!rules_config.contains(target)) {
            add_error(errors, where, "引用的规则集不存在: @" + target);
        }
        if (seen.contains(trimmed)) {
            add_error(errors, where + "[" + std::to_string(i) + "]",
                      "规则引用重复(与第 " + std::to_string(seen[trimmed]) + " 条相同): " + trimmed);
        } else {
            seen[trimmed] = static_cast<int>(i);
        }
    }
}

void check_str_list(const Json& value, const std::string& where, std::vector<std::string>& errors) {
    if (!value.is_array()) {
        add_error(errors, where, "必须是列表");
        return;
    }
    std::vector<std::size_t> bad;
    for (std::size_t i = 0; i < value.size(); ++i) {
        if (!value[i].is_string() || py_str(value[i]).find_first_not_of(" \t\r\n") == std::string::npos) bad.push_back(i);
    }
    if (!bad.empty()) {
        std::string list = "[";
        for (std::size_t i = 0; i < bad.size(); ++i) {
            if (i) list += ", ";
            list += std::to_string(bad[i]);
        }
        list += "]";
        add_error(errors, where, "第 " + list + " 项必须是非空字符串");
    }
}

void validate_trackers(const Json& spec, const Json& rules_config, std::vector<std::string>& errors) {
    if (spec.is_null()) return;
    if (!spec.is_object()) {
        add_error(errors, "config.trackers", "必须是字典(留空表示未配置任何站点)");
        return;
    }
    for (auto it = spec.begin(); it != spec.end(); ++it) {
        const std::string where = "config.trackers." + it.key();
        const auto& tdata = it.value();
        if (!tdata.is_object()) {
            add_error(errors, where, "必须是字典");
            continue;
        }
        check_unknown_keys(tdata, kKnownTrackerKeys, where, errors);
        if (!tdata.contains("domains")) {
            add_error(errors, where, "缺少必填键 domains(站点域名列表)");
        } else {
            const auto& domains = tdata.at("domains");
            bool ok = domains.is_array() && !domains.empty();
            if (ok) {
                for (const auto& d : domains) {
                    if (!d.is_string() || py_str(d).find_first_not_of(" \t\r\n") == std::string::npos) ok = false;
                }
            }
            if (!ok) add_error(errors, where + ".domains", "必须是非空字符串列表");
        }
        for (const auto& key : {"tags", "remove_tags", "groups"}) {
            if (tdata.contains(key)) check_str_list(tdata.at(key), where + "." + key, errors);
        }
        for (const auto& key : {"upload_speed_limit", "download_speed_limit"}) {
            if (tdata.contains(key)) try_speed(tdata.at(key), where + "." + key, errors);
        }
        if (tdata.contains("remove_similar_tags")) {
            try_bool(tdata.at("remove_similar_tags"), where + ".remove_similar_tags", errors);
        }
        if (tdata.contains("rules")) {
            check_str_list(tdata.at("rules"), where + ".rules", errors);
            check_rule_refs(tdata.at("rules"), rules_config, where + ".rules", errors);
        }
        if (tdata.contains("hr")) {
            validate_tracker_hr(tdata.at("hr"), where + ".hr", errors);
        }
        if (tdata.contains("hr_check")) {
            add_error(errors, where + ".hr_check",
                      "该键已于 schema v2 废除 —— 存量配置应由迁移链自动改写; 出现本错误说明文件被手改过版本号或迁移无法定位档案, "
                      "请在 config.hr_check.sites.<档案 id> 重新配置");
        }
    }
}

// 站点绑定类校验(对齐 Python _validate_hr_site_bindings): 显式 tracker 直取 > 档案域
// 默认交集; 未命中/多命中/重复绑定/绑定站点缺 hr 段全部聚合报错。读 YAML spec 独立判定,
// 与加载器 _resolve_hr_site_bindings 同口径。
void validate_hr_site_bindings(const Json& cfg, std::vector<std::string>& errors) {
    Json trackers = cfg.contains("trackers") && cfg.at("trackers").is_object() ? cfg.at("trackers") : Json(nullptr);
    if (!trackers.is_object()) return;
    std::set<std::string> tracker_names;
    std::map<std::string, std::vector<std::string>> domains_by;
    std::set<std::string> hr_sections;
    for (auto it = trackers.begin(); it != trackers.end(); ++it) {
        tracker_names.insert(it.key());
        const Json& td = it.value();
        if (!td.is_object()) continue;
        if (td.contains("domains") && td.at("domains").is_array()) {
            for (const auto& d : td.at("domains")) {
                if (d.is_string()) domains_by[it.key()].push_back(py_str(d));
            }
        }
        if (td.contains("hr")) hr_sections.insert(it.key());
    }
    Json hr_check = cfg.contains("hr_check") && cfg.at("hr_check").is_object() ? cfg.at("hr_check") : Json(nullptr);
    Json sites = hr_check.is_object() && hr_check.contains("sites") && hr_check.at("sites").is_object()
                    ? hr_check.at("sites")
                    : Json(nullptr);
    if (!sites.is_object()) return;

    std::map<std::string, std::string> claimed;  // tracker 条目名 -> 档案 id(唯一性)
    for (auto it = sites.begin(); it != sites.end(); ++it) {
        const std::string preset_id = it.key();
        const auto preset = find_hr_preset(preset_id);
        if (!preset.has_value() || !it.value().is_object()) continue;
        const Json& entry = it.value();
        bool enabled = false;
        if (entry.contains("enabled")) {
            if (!parse_bool(entry.at("enabled"), enabled)) continue;
        }
        if (!enabled) continue;
        const std::string where = "config.hr_check.sites." + preset_id;

        std::string explicit_name =
            entry.contains("tracker") && entry.at("tracker").is_string() ? py_str(entry.at("tracker")) : "";
        explicit_name = rp::trim_copy(explicit_name);
        std::string bound;
        if (!explicit_name.empty()) {
            if (!tracker_names.count(explicit_name)) {
                add_error(errors, where + ".tracker",
                          "站点配置 '" + explicit_name + "' 不存在 —— 须为 trackers 下的条目名");
                continue;
            }
            bound = explicit_name;
        } else {
            std::vector<std::string> matched;
            for (const auto& [name, domains] : domains_by) {
                for (const auto& d : domains) {
                    if (domain_matches(d, (*preset)->tracker_domain)) {
                        matched.push_back(name);
                        break;
                    }
                }
            }
            if (matched.empty()) {
                add_error(errors, where,
                          "已启用但档案默认映射未命中 —— 档案已知该站 announce 域为 " +
                              (*preset)->tracker_domain +
                              ", 请确认目标站点的 domains 含该域(或其子域); 也可在该条目显式填 tracker 指定");
                continue;
            }
            if (matched.size() > 1) {
                std::string joined;
                for (std::size_t i = 0; i < matched.size(); ++i) joined += (i ? "、" : "") + matched[i];
                add_error(errors, where, "默认映射命中多个站点(" + joined + ") —— 请在该条目显式填 tracker 指定其一");
                continue;
            }
            bound = matched.front();
        }
        if (claimed.count(bound)) {
            add_error(errors, where, "站点配置 " + bound + " 已被条目 " + claimed[bound] +
                                        " 绑定 —— 一个站点配置只能服务一个站点档案");
            continue;
        }
        claimed[bound] = preset_id;
        if (!hr_sections.count(bound)) {
            add_error(errors, where,
                      "已绑定站点 " + bound + ", 但该站点未配置 hr 段(要求做种时长等参数) —— 请在「站点」分区的 HR 规则里补齐, 否则该站保护会静默失效");
        }
    }
}

const std::set<std::string>& known_rule_action_names() {
    static const std::set<std::string> kActions = {
        "add_tags", "remove_tags", "add_category", "remove_category", "start", "stop",
        "move_to", "reannounce", "checking", "print_torrent_details",
        "upload_speed_limit", "download_speed_limit",
    };
    return kActions;
}

std::string rule_action_name_of(const Json& entry) {
    if (!entry.is_object()) return {};
    if (entry.contains("type")) return py_str(entry.at("type"));
    std::string name;
    for (auto it = entry.begin(); it != entry.end(); ++it) {
        if (it.key() == "on_error") continue;
        if (!name.empty()) return {};
        name = it.key();
    }
    return name;
}

bool parse_backoff_value(const Json& value, double& out) {
    if (value.is_number()) {
        out = value.get<double>();
        return std::isfinite(out);
    }
    if (!value.is_string()) return false;
    const std::string raw = rp::trim_copy(value.get<std::string>());
    if (raw.empty()) return false;
    try {
        std::size_t idx = 0;
        const double number = std::stod(raw, &idx);
        if (idx == raw.size() && std::isfinite(number)) {
            out = number;
            return true;
        }
    } catch (...) {
    }
    const double seconds = rp::parse_time_seconds(raw);
    if (seconds >= 0.0) {
        out = seconds;
        return true;
    }
    return false;
}

void validate_reg_pattern(const std::string& pattern, const std::string& where, std::vector<std::string>& errors) {
    std::string error;
    if (!rp::validate_regex_pattern(pattern, &error)) {
        if (error.rfind("C++ 正则引擎不支持", 0) == 0) {
            add_error(errors, where, "正则语法与 Python re 不兼容（加载期拒绝）: " + pattern + " (" + error + ")");
        } else {
            add_error(errors, where, "非法正则: " + pattern + " (" + error + ")");
        }
    }
}

void validate_reg_pattern_json(const Json& value, const std::string& where, std::vector<std::string>& errors) {
    if (value.is_string()) {
        validate_reg_pattern(value.get<std::string>(), where, errors);
    } else if (value.is_array()) {
        for (std::size_t i = 0; i < value.size(); ++i) {
            if (value[i].is_string()) {
                validate_reg_pattern(value[i].get<std::string>(), where + "[" + std::to_string(i) + "]", errors);
            }
        }
    }
}

void validate_tags_condition(const Json& value, const std::string& where, std::vector<std::string>& errors) {
    const std::vector<Json> groups = value.is_array() ? std::vector<Json>(value.begin(), value.end())
                                                      : std::vector<Json>{value};
    for (std::size_t gi = 0; gi < groups.size(); ++gi) {
        if (!groups[gi].is_string()) continue;
        const std::string group = groups[gi].get<std::string>();
        std::stringstream ss(group);
        std::string pattern;
        while (std::getline(ss, pattern, ',')) {
            validate_reg_pattern(rp::trim_copy(pattern), where, errors);
        }
    }
}

void validate_state_condition(const Json& value, const std::string& where, std::vector<std::string>& errors) {
    std::vector<std::string> groups;
    if (value.is_string()) {
        groups.push_back(value.get<std::string>());
    } else if (value.is_array()) {
        for (const auto& item : value) groups.push_back(py_str(item));
    }
    std::string bad_token;
    if (!rp::validate_state_groups(groups, bad_token)) {
        add_error(errors, where, "非法状态属性或空状态段: '" + bad_token + "', 可选: [" +
                                     [&] {
                                         std::string opts;
                                         for (std::size_t i = 0; i < rp::state_attrs().size(); ++i) {
                                             if (i) opts += ", ";
                                             opts += "'" + rp::state_attrs()[i] + "'";
                                         }
                                         return opts;
                                     }() +
                                     "]");
    }
}

void validate_time_spec(const std::string& raw, const std::string& where, std::vector<std::string>& errors) {
    const std::string spec = rp::trim_copy(raw);
    if (spec.empty()) return;
    const auto dash = spec.find('-');
    int start = 0, end = 0;
    if (dash == std::string::npos) {
        if (!rp::parse_clock_minutes(spec, start)) add_error(errors, where, "time 时段串非法: " + spec);
        return;
    }
    if (!rp::parse_clock_minutes(spec.substr(0, dash), start) ||
        !rp::parse_clock_minutes(spec.substr(dash + 1), end)) {
        add_error(errors, where, "time 时段串非法: " + spec);
    }
}

void validate_date_time_condition(const Json& value, const std::string& where, std::vector<std::string>& errors) {
    if (!value.is_object()) {
        add_error(errors, where, "必须是字典");
        return;
    }
    for (const auto& key : {"day_of_month", "day_of_week", "time"}) {
        if (!value.contains(key)) continue;
        const auto& field = value.at(key);
        if (field.is_null()) continue;
        if (std::string(key) == "time") {
            if (!field.is_string() && !field.is_number()) {
                add_error(errors, where + ".time", "必须是字符串");
            } else {
                validate_time_spec(py_str(field), where + ".time", errors);
            }
            continue;
        }
        if (!field.is_string() && !field.is_number()) {
            add_error(errors, where + "." + key, "必须是字符串或数字");
            continue;
        }
        const std::string raw = rp::trim_copy(py_str(field));
        if (raw.empty() || raw == "*") continue;
        int lo = 0, hi = 0;
        const int min_value = std::string(key) == "day_of_month" ? 1 : 1;
        const int max_value = std::string(key) == "day_of_month" ? 31 : 7;
        if (!rp::parse_int_range(raw, min_value, max_value, lo, hi)) {
            add_error(errors, where + "." + key, "区间非法: " + raw);
        }
    }
}

void validate_compare_condition(const std::string& key, const Json& value, const std::string& where,
                                std::vector<std::string>& errors) {
    if (!value.is_string() && !value.is_number()) {
        add_error(errors, where, "必须是字符串");
        return;
    }
    const std::string expr = py_str(value);
    rp::ValueKind kind = rp::ValueKind::Plain;
    if (key == "size") kind = rp::ValueKind::Size;
    else if (key == "seedtime") kind = rp::ValueKind::Time;
    std::string op, rhs;
    double parsed = 0.0;
    if (!rp::parse_compare_expr(expr, op, rhs) || !rp::parse_rhs_value(rhs, kind, parsed)) {
        add_error(errors, where, "表达式或单位非法: " + expr);
    }
}

void validate_freespace_condition(const Json& value, const std::string& where, std::vector<std::string>& errors) {
    if (!value.is_object()) {
        add_error(errors, where, "必须是字典");
        return;
    }
    if (!value.contains("path") || !value.at("path").is_string() ||
        rp::trim_copy(value.at("path").get<std::string>()).empty()) {
        add_error(errors, where + ".path", "必须是非空字符串");
    }
    if (!value.contains("amount") || (!value.at("amount").is_string() && !value.at("amount").is_number())) {
        add_error(errors, where + ".amount", "必须是大小比较表达式");
    } else {
        const std::string expr = py_str(value.at("amount"));
        std::string op, rhs;
        double parsed = 0.0;
        if (!rp::parse_compare_expr(expr, op, rhs) || !rp::parse_rhs_value(rhs, rp::ValueKind::Size, parsed)) {
            add_error(errors, where + ".amount", "表达式或单位非法: " + expr);
        }
    }
}

void validate_remove_tags_patterns(const Json& params, const std::string& where, std::vector<std::string>& errors) {
    if (params.is_string() || params.is_array()) {
        validate_reg_pattern_json(params, where, errors);
    } else if (params.is_object()) {
        for (const auto& key : {"tags", "patterns"}) {
            if (params.contains(key)) validate_reg_pattern_json(params.at(key), where + "." + key, errors);
        }
    }
}

void validate_checking_action_spec(const Json& params, const std::string& where, std::vector<std::string>& errors) {
    if (!params.is_object()) {
        add_error(errors, where, "checking 动作只接受 dict 配置");
        return;
    }
    static const std::set<std::string> kKnown = {"basic_check", "custom_basic_check_program_path",
                                                 "custom_basic_check_timeout", "recheck_fail_cooldown",
                                                 "with_reference", "without_reference"};
    check_unknown_keys(params, kKnown, where, errors);
    if (!params.contains("basic_check")) {
        add_error(errors, where, "必须配置 basic_check");
    } else {
        const std::string basic = py_str(params.at("basic_check"));
        if (basic != "filelist" && basic != "piecehashes" && basic != "custom") {
            add_error(errors, where, "basic_check 取值非法: '" + basic + "', 可选: filelist/piecehashes/custom");
        } else if (basic == "custom") {
            const std::string program = params.contains("custom_basic_check_program_path")
                                            ? rp::trim_copy(py_str(params.at("custom_basic_check_program_path")))
                                            : std::string();
            if (program.empty()) {
                add_error(errors, where, "basic_check=custom 时必须配置 custom_basic_check_program_path");
            }
        }
    }
    for (const auto& key : {"custom_basic_check_timeout", "recheck_fail_cooldown"}) {
        if (!params.contains(key)) continue;
        double seconds = 0.0;
        if (!parse_time_value(py_str(params.at(key)), seconds)) {
            add_error(errors, where + "." + key, "无效时间格式: " + py_str(params.at(key)));
        } else if (seconds <= 0.0) {
            add_error(errors, where + "." + key, "必须为正时间: " + py_str(params.at(key)));
        }
    }
    for (const auto& seg : {"with_reference", "without_reference"}) {
        if (!params.contains(seg)) continue;
        const auto& sub = params.at(seg);
        const std::string seg_where = where + "." + seg;
        if (!sub.is_object()) {
            add_error(errors, seg_where, "必须是字典");
            continue;
        }
        check_unknown_keys(sub, {"enabled", "mode", "auto_start"}, seg_where, errors);
        if (sub.contains("enabled")) try_bool(sub.at("enabled"), seg_where + ".enabled", errors);
        if (sub.contains("auto_start")) try_bool(sub.at("auto_start"), seg_where + ".auto_start", errors);
        if (sub.contains("mode")) {
            const std::string mode = py_str(sub.at("mode"));
            if (mode != "skip-checking" && mode != "full-checking") {
                add_error(errors, seg_where + ".mode", "取值非法: '" + mode + "', 可选: skip-checking/full-checking");
            }
        }
    }
}

void validate_on_error(const Json& oe, const std::string& where, std::vector<std::string>& errors) {
    if (!oe.is_object()) {
        add_error(errors, where, "必须是字典");
        return;
    }
    check_unknown_keys(oe, {"policy", "retries", "backoff"}, where, errors);
    if (oe.contains("policy")) {
        const std::string policy = py_str(oe.at("policy"));
        if (policy != "stop" && policy != "continue" && policy != "retry") {
            add_error(errors, where, "policy 取值非法: '" + policy + "'");
        }
    }
    if (oe.contains("retries")) {
        std::int64_t retries = 0;
        if (!parse_int(oe.at("retries"), retries)) {
            add_error(errors, where + ".retries", "retries 必须是整数: " + py_str(oe.at("retries")));
        } else if (retries < 0) {
            add_error(errors, where + ".retries", "retries 必须 >= 0: " + std::to_string(retries));
        }
    }
    if (oe.contains("backoff")) {
        double backoff = 0.0;
        if (!parse_backoff_value(oe.at("backoff"), backoff)) {
            add_error(errors, where + ".backoff", "backoff 必须是数字(秒): " + py_str(oe.at("backoff")));
        } else if (backoff <= 0.0) {
            add_error(errors, where + ".backoff", "backoff 必须 > 0(秒): " + py_str(oe.at("backoff")));
        }
    }
}

void validate_rule_action_entry(const Json& entry, const std::string& item_where, std::vector<std::string>& errors) {
    if (!entry.is_object()) {
        add_error(errors, item_where, "必须是字典");
        return;
    }
    if (entry.contains("type")) {
        check_unknown_keys(entry, {"type", "params", "on_error"}, item_where, errors);
    }
    std::string name;
    Json params;
    if (entry.contains("type")) {
        name = py_str(entry.at("type"));
        if (entry.contains("params")) params = entry.at("params");
    } else {
        for (auto it = entry.begin(); it != entry.end(); ++it) {
            if (it.key() == "on_error") continue;
            if (!name.empty()) {
                name.clear();
                break;
            }
            name = it.key();
            params = it.value();
        }
    }
    if (name.empty()) {
        add_error(errors, item_where, "缺少 type");
        return;
    }
    if (!known_rule_action_names().contains(name)) {
        add_error(errors, item_where, "未知动作: '" + name + "'");
        return;
    }
    if (entry.contains("on_error")) validate_on_error(entry.at("on_error"), item_where + ".on_error", errors);
    if (name == "add_tags") {
        if (params.is_array()) return;
        if (params.is_object() && params.contains("tags") && params.at("tags").is_array()) return;
        add_error(errors, item_where + ".add_tags", "params.tags 必须是列表");
    } else if (name == "remove_tags") {
        if (!params.is_array() && !params.is_string() && !params.is_object()) {
            add_error(errors, item_where + ".remove_tags", "必须是列表或字符串");
        } else {
            validate_remove_tags_patterns(params, item_where + ".remove_tags", errors);
        }
    } else if (name == "add_category") {
        if (!params.is_object() && !params.is_string()) {
            add_error(errors, item_where + ".add_category", "必须是字典或字符串");
        } else if (params.is_object()) {
            if (params.contains("format") && !params.at("format").is_string()) {
                add_error(errors, item_where + ".add_category.format", "必须是字符串");
            }
            if (params.contains("overwrite")) try_bool(params.at("overwrite"), item_where + ".add_category.overwrite", errors);
        }
    } else if (name == "move_to") {
        if (params.is_object() && params.contains("path") && !params.at("path").is_string()) {
            add_error(errors, item_where + ".move_to.path", "必须是字符串");
        } else if (!params.is_object() && !params.is_string()) {
            add_error(errors, item_where + ".move_to", "必须是字典或字符串");
        }
    } else if (name == "upload_speed_limit" || name == "download_speed_limit") {
        if (!params.is_string() && !params.is_number()) {
            add_error(errors, item_where + "." + name, "必须是速度字符串");
        } else if (rp::parse_speed_bytes(py_str(params)) < 0.0) {
            add_error(errors, item_where + "." + name, "速度格式非法: " + py_str(params));
        }
    } else if (name == "checking") {
        validate_checking_action_spec(params, item_where + ".checking", errors);
    }
}

void validate_rule_actions(const Json& actions, const std::string& where, std::vector<std::string>& errors) {
    if (!actions.is_array()) {
        add_error(errors, where, "必须是列表");
        return;
    }
    for (std::size_t i = 0; i < actions.size(); ++i) {
        validate_rule_action_entry(actions[i], where + "[" + std::to_string(i) + "]", errors);
    }
}

constexpr int kRuleConditionMaxDepth = 16;

void validate_rule_condition_node(const Json& node, const std::string& where, std::vector<std::string>& errors,
                                  bool expr_traffic_configured, int depth = 1) {
    if (depth > kRuleConditionMaxDepth) {
        add_error(errors, where, "组合树嵌套超过上限 " + std::to_string(kRuleConditionMaxDepth) + " 层");
        return;
    }
    if (!node.is_object() || node.empty()) {
        add_error(errors, where, "条件节点必须是非空字典");
        return;
    }
    if (node.size() > 1) {
        add_error(errors, where, "条件节点必须是单键字典");
        return;
    }
    const std::string key = node.begin().key();
    const auto& value = node.begin().value();
    if (key == "all" || key == "any") {
        if (!value.is_array()) {
            add_error(errors, where + "." + key, "必须是列表");
            return;
        }
        for (std::size_t i = 0; i < value.size(); ++i) {
            validate_rule_condition_node(value[i], where + "." + key + "[" + std::to_string(i) + "]", errors,
                                         expr_traffic_configured, depth + 1);
        }
        return;
    }
    if (key == "not") {
        validate_rule_condition_node(value, where + ".not", errors, expr_traffic_configured, depth + 1);
        return;
    }
    static const std::set<std::string> kStringConds = {"size", "seedtime", "upload_ratio", "hr", "expr"};
    static const std::set<std::string> kListOrStringConds = {"path", "tags", "category", "trackers", "tracker_group",
                                                             "state"};
    static const std::set<std::string> kObjectConds = {"date_time", "freespace"};
    const std::string leaf_where = where + "." + key;
    if (key == "size" || key == "seedtime" || key == "upload_ratio") {
        validate_compare_condition(key, value, leaf_where, errors);
    } else if (key == "expr") {
        if (!value.is_string()) {
            add_error(errors, leaf_where, "expr 条件必须是字符串");
        } else {
            const std::string text = value.get<std::string>();
            if (rp::trim_copy(text).empty()) {
                add_error(errors, leaf_where, "expr 条件需要一个非空字符串表达式");
            } else {
                std::string expr_error;
                const auto program = contracts::expr::compile_expr(text, expr_error);
                if (!program) {
                    add_error(errors, leaf_where, "expr 条件非法: " + expr_error);
                } else if (!expr_traffic_configured) {
                    const auto gated = contracts::expr::gated_names(*program);
                    if (!gated.empty()) {
                        add_error(errors, leaf_where,
                                  "expr 取值当前无数据源，名字不可用: " + gated.front() +
                                      " (请先配置 traffic_source.dat_path)");
                    }
                }
            }
        }
    } else if (key == "hr") {
        if (!value.is_string() && !value.is_number()) {
            add_error(errors, leaf_where, "必须是字符串");
        } else {
            const std::string mode = rp::trim_copy(py_str(value));
            if (mode != "condition-met" && mode != "condition-not-met" && mode != "satisfied") {
                add_error(errors, leaf_where, "hr 条件 mode 非法: '" + mode + "'");
            }
        }
    } else if (key == "tags") {
        if (!value.is_string() && !value.is_array()) add_error(errors, leaf_where, "必须是列表或字符串");
        else validate_tags_condition(value, leaf_where, errors);
    } else if (key == "path") {
        if (!value.is_string() && !value.is_array()) add_error(errors, leaf_where, "必须是列表或字符串");
        else validate_reg_pattern_json(value, leaf_where, errors);
    } else if (key == "category" || key == "trackers" || key == "tracker_group") {
        if (!value.is_string() && !value.is_array()) add_error(errors, leaf_where, "必须是列表或字符串");
        else validate_reg_pattern_json(value, leaf_where, errors);
    } else if (key == "state") {
        if (!value.is_string() && !value.is_array()) add_error(errors, leaf_where, "必须是列表或字符串");
        else validate_state_condition(value, leaf_where, errors);
    } else if (key == "date_time") {
        if (!value.is_object()) add_error(errors, leaf_where, "必须是字典");
        else validate_date_time_condition(value, leaf_where, errors);
    } else if (key == "freespace") {
        validate_freespace_condition(value, leaf_where, errors);
    } else if (!kStringConds.contains(key) && !kListOrStringConds.contains(key) && !kObjectConds.contains(key)) {
        add_error(errors, leaf_where, "未知条件: '" + key + "'");
    }
}

// 与 Python config/validation/rules.py::_expr_gate 同口径：数据源是否可用的配置期判定。
// enabled=false 表示关来源是合法使用态（恒 true）；global_traffic_monitor 的路径是运行期事实（恒 true）。
bool expr_traffic_configured(const Json& root) {
    // Python validate_config 把 data["config"] 传给 _validate_rules/_expr_gate，
    // 因此 traffic_source 位于 config 段内（而非 JSON 顶层）。
    const Json* target = &root;
    if (root.is_object() && root.contains("config") && root.at("config").is_object()) {
        target = &root.at("config");
    }
    if (!target->is_object() || !target->contains("traffic_source") ||
        !target->at("traffic_source").is_object()) {
        return false;
    }
    const auto& ts = target->at("traffic_source");
    if (ts.contains("enabled")) {
        bool enabled = true;
        if (rp::parse_bool_text(py_str(ts.at("enabled")), enabled) && !enabled) return true;
    }
    const std::string provider =
        ts.contains("provider") ? rp::trim_copy(py_str(ts.at("provider"))) : std::string("traffic_monitor");
    if (provider == "global_traffic_monitor") return true;
    if (ts.contains("traffic_monitor") && ts.at("traffic_monitor").is_object()) {
        const auto& tm = ts.at("traffic_monitor");
        return tm.contains("dat_path") && !rp::trim_copy(py_str(tm.at("dat_path"))).empty();
    }
    return false;
}

void validate_rules(const Json& root, std::vector<std::string>& errors) {
    const bool traffic_gate = expr_traffic_configured(root);
    const auto& cfg = root.at("config");
    for (auto group_it = cfg.begin(); group_it != cfg.end(); ++group_it) {
        if (group_it.key().size() < 6 || group_it.key().compare(group_it.key().size() - 6, 6, "_rules") != 0) continue;
        const std::string gwhere = "config." + group_it.key();
        if (!group_it.value().is_object()) {
            add_error(errors, gwhere, "必须是字典(规则名 -> 规则spec)");
            continue;
        }
        for (auto rule_it = group_it.value().begin(); rule_it != group_it.value().end(); ++rule_it) {
            const std::string where = gwhere + "." + rule_it.key();
            const auto& spec = rule_it.value();
            if (!spec.is_object()) {
                add_error(errors, where, "必须是字典");
                continue;
            }
            check_unknown_keys(spec, kKnownRuleKeys, where, errors);
            if (spec.contains("enabled")) try_bool(spec.at("enabled"), where + ".enabled", errors);
            if (spec.contains("interval")) try_time(spec.at("interval"), where + ".interval", errors, true);
            if (spec.contains("cooldown")) {
                const std::string raw = py_str(spec.at("cooldown"));
                const bool bare_zero = (spec.at("cooldown").is_number() && spec.at("cooldown").get<double>() == 0.0) ||
                                       (spec.at("cooldown").is_string() && raw.find_first_not_of(" \t\r\n") != std::string::npos &&
                                        raw.substr(raw.find_first_not_of(" \t\r\n"), raw.find_last_not_of(" \t\r\n") - raw.find_first_not_of(" \t\r\n") + 1) == "0");
                if (!bare_zero) try_time(spec.at("cooldown"), where + ".cooldown", errors);
            }
            if (spec.contains("execute_once")) {
                const std::string v = py_str(spec.at("execute_once"));
                if (v != "never" && v != "once" && v != "daily" && v != "hourly" && v != "per_state") {
                    add_error(errors, where, "execute_once 取值非法: '" + v + "', 可选: never/once/daily/hourly/per_state");
                }
            }
            if (spec.contains("evaluation")) {
                const std::string v = py_str(spec.at("evaluation"));
                if (v != "all" && v != "first_match") {
                    add_error(errors, where + ".evaluation", "取值非法: '" + v + "', 可选: all/first_match");
                }
            }
            if (spec.contains("watch_fields")) {
                const std::string trigger = spec.contains("trigger") ? py_str(spec.at("trigger")) : "interval";
                if (trigger != "on_torrent_field_changed") {
                    add_error(errors, where,
                              "watch_fields 仅在 trigger: on_torrent_field_changed 下允许配置(当前 trigger: '" +
                                  trigger + "')");
                }
                const auto& wf = spec.at("watch_fields");
                bool ok = wf.is_array() && !wf.empty();
                if (ok) {
                    for (const auto& item : wf) {
                        if (!item.is_string()) {
                            ok = false;
                            break;
                        }
                        const std::string field = rp::trim_copy(item.get<std::string>());
                        if (field != "tags" && field != "category") {
                            ok = false;
                            break;
                        }
                    }
                }
                if (!ok) {
                    add_error(errors, where + ".watch_fields", "watch_fields 必须是非空列表, 取值限: tags/category");
                }
            }
            if (spec.contains("trigger")) {
                const std::string v = py_str(spec.at("trigger"));
                static const std::vector<std::string> triggers = {"interval", "on_torrent_added", "on_torrent_deleted",
                                                                  "on_torrent_state_enum_changed", "on_torrent_field_changed"};
                if (std::find(triggers.begin(), triggers.end(), v) == triggers.end()) {
                    std::string opts;
                    for (std::size_t i = 0; i < triggers.size(); ++i) {
                        if (i) opts += "/";
                        opts += triggers[i];
                    }
                    add_error(errors, where, "trigger 取值非法: '" + v + "', 可选: " + opts);
                }
            }
            if (spec.contains("conditions")) {
                const auto& conds = spec.at("conditions");
                if (!conds.is_object()) {
                    add_error(errors, where + ".conditions", "必须是字典(组合键 all/any/not 或单键条件)");
                } else {
                    validate_rule_condition_node(conds, where + ".conditions", errors, traffic_gate);
                }
            }
            if (spec.contains("actions")) validate_rule_actions(spec.at("actions"), where + ".actions", errors);
            const std::string trigger = spec.contains("trigger") ? py_str(spec.at("trigger")) : "interval";
            if (trigger == "on_torrent_deleted" && spec.contains("actions") && spec.at("actions").is_array()) {
                const auto& acts = spec.at("actions");
                for (std::size_t i = 0; i < acts.size(); ++i) {
                    const std::string name = rule_action_name_of(acts[i]);
                    if (!name.empty() && name != "print_torrent_details") {
                        add_error(errors, where + ".actions[" + std::to_string(i) + "]",
                                  "动作 '" + name + "' 不适用于 trigger 'on_torrent_deleted'(删除后种子无活现场), 允许: "
                                  "['print_torrent_details']");
                    }
                }
            }
        }
    }
}

void flatten_rule_params(const Json& value, const std::string& prefix,
                         std::map<std::string, std::string>& out) {
    if (value.is_object()) {
        for (auto it = value.begin(); it != value.end(); ++it) {
            const std::string key = prefix.empty() ? it.key() : prefix + "." + it.key();
            flatten_rule_params(it.value(), key, out);
        }
        return;
    }
    if (value.is_array()) {
        std::string joined;
        for (const auto& item : value) {
            std::string part;
            if (item.is_string() || item.is_boolean() || item.is_number()) {
                part = py_str(item);
            } else if (!item.is_null()) {
                part = item.dump();
            }
            if (!joined.empty()) joined += ",";
            joined += part;
        }
        if (!prefix.empty()) out[prefix] = joined;
        return;
    }
    if (!prefix.empty() && !value.is_null()) out[prefix] = py_str(value);
}

contracts::RuleConditionView parse_rule_condition_node(const Json& node) {
    contracts::RuleConditionView view;
    if (!node.is_object()) return view;
    if (node.contains("all") && node.at("all").is_array()) {
        view.kind = "all";
        for (const auto& child : node.at("all")) view.children.push_back(parse_rule_condition_node(child));
        return view;
    }
    if (node.contains("any") && node.at("any").is_array()) {
        view.kind = "any";
        for (const auto& child : node.at("any")) view.children.push_back(parse_rule_condition_node(child));
        return view;
    }
    if (node.contains("not") && node.at("not").is_object()) {
        view.kind = "not";
        view.children.push_back(parse_rule_condition_node(node.at("not")));
        return view;
    }
    if (node.empty()) return view;
    const auto it = node.begin();
    view.kind = it.key();
    const Json& value = it.value();
    if (value.is_array()) {
        for (const auto& item : value) view.list.push_back(py_str(item));
    } else if (value.is_object()) {
        for (auto field = value.begin(); field != value.end(); ++field) {
            if (field.value().is_string() || field.value().is_boolean() || field.value().is_number()) {
                view.fields[field.key()] = py_str(field.value());
            } else {
                flatten_rule_params(field.value(), field.key(), view.fields);
            }
        }
    } else if (!value.is_null()) {
        view.scalar = py_str(value);
    }
    return view;
}

contracts::RuleActionView parse_rule_action_view(const Json& action) {
    contracts::RuleActionView view;
    if (!action.is_object()) return view;
    std::string name;
    Json raw;
    const Json* on_error = nullptr;
    if (action.contains("type")) {
        name = py_str(action.at("type"));
        if (action.contains("params")) raw = action.at("params");
        if (action.contains("on_error") && action.at("on_error").is_object()) on_error = &action.at("on_error");
    } else {
        for (auto it = action.begin(); it != action.end(); ++it) {
            if (it.key() == "on_error") {
                if (it.value().is_object()) on_error = &it.value();
                continue;
            }
            if (!name.empty()) {
                name.clear();
                break;
            }
            name = it.key();
            raw = it.value();
        }
    }
    view.type = name;
    if (on_error) {
        if (on_error->contains("policy")) view.policy = py_str(on_error->at("policy"));
        if (on_error->contains("retries")) {
            std::int64_t retries = 0;
            if (parse_int(on_error->at("retries"), retries) && retries >= 0) {
                view.retries = static_cast<int>(retries);
            } else {
                view.retries = 3;
            }
        }
        if (on_error->contains("backoff")) {
            double backoff = 0.0;
            if (parse_backoff_value(on_error->at("backoff"), backoff) && backoff > 0.0) {
                view.backoff = backoff;
            } else {
                view.backoff = 60.0;
            }
        }
    }
    if (name == "add_tags") {
        if (raw.is_array()) {
            for (const auto& tag : raw) view.tags.push_back(py_str(tag));
        } else if (raw.is_object() && raw.contains("tags") && raw.at("tags").is_array()) {
            for (const auto& tag : raw.at("tags")) view.tags.push_back(py_str(tag));
        } else if (raw.is_string()) {
            view.tags.push_back(py_str(raw));
        }
    } else if (name == "remove_tags") {
        if (raw.is_array()) {
            for (const auto& item : raw) view.patterns.push_back(py_str(item));
        } else if (raw.is_object() && raw.contains("tags") && raw.at("tags").is_array()) {
            for (const auto& item : raw.at("tags")) view.patterns.push_back(py_str(item));
        } else if (raw.is_object() && raw.contains("patterns") && raw.at("patterns").is_array()) {
            for (const auto& item : raw.at("patterns")) view.patterns.push_back(py_str(item));
        } else if (raw.is_string()) {
            view.patterns.push_back(py_str(raw));
        }
    } else if (name == "add_category") {
        if (raw.is_object()) {
            if (raw.contains("format") && !raw.at("format").is_null()) view.scalar = py_str(raw.at("format"));
            if (raw.contains("category") && !raw.at("category").is_null()) view.scalar = py_str(raw.at("category"));
            if (raw.contains("overwrite")) view.params["overwrite"] = py_str(raw.at("overwrite"));
        } else if (raw.is_string()) {
            view.scalar = py_str(raw);
        }
    } else if (name == "move_to") {
        if (raw.is_object() && raw.contains("path") && !raw.at("path").is_null()) {
            view.scalar = py_str(raw.at("path"));
            for (auto it = raw.begin(); it != raw.end(); ++it) {
                if (it.key() != "path") view.params[it.key()] = py_str(it.value());
            }
        } else if (raw.is_string()) {
            view.scalar = py_str(raw);
        }
    } else if (name == "upload_speed_limit" || name == "download_speed_limit") {
        view.scalar = py_str(raw);
    } else if (raw.is_object()) {
        flatten_rule_params(raw, "", view.params);
    } else if (raw.is_string() || raw.is_number() || raw.is_boolean()) {
        view.scalar = py_str(raw);
    }
    return view;
}

Json find_rules_config(const Json& cfg) {
    Json rules = Json::object();
    for (auto it = cfg.begin(); it != cfg.end(); ++it) {
        if (it.key().size() >= 6 && it.key().compare(it.key().size() - 6, 6, "_rules") == 0) {
            rules[it.key()] = it.value();
        }
    }
    return rules;
}

}  // namespace

// announce 域双向子域容错匹配(对齐 match_trackers), 归一化后比较。
bool domain_matches(const std::string& domain, const std::string& preset_domain) {
    std::string t = contracts::rule_parsing::trim_copy(domain);
    std::string d = contracts::rule_parsing::trim_copy(preset_domain);
    for (auto& ch : t) ch = static_cast<char>(std::tolower(ch));
    for (auto& ch : d) ch = static_cast<char>(std::tolower(ch));
    if (t.empty() || d.empty()) return false;
    return t == d || t.size() > d.size() && t.substr(t.size() - d.size() - 1) == "." + d ||
           d.size() > t.size() && d.substr(d.size() - t.size() - 1) == "." + t;
}

Json strip_none(const Json& value, std::vector<std::string> path) {
    return strip_none_impl(value, std::move(path));
}

contracts::WebConfigView parse_web_config(const Json& spec) {
    return parse_web_config_impl(spec);
}

contracts::NotifyConfigView parse_notify_config(const Json& spec) {
    return parse_notify_config_impl(spec);
}

contracts::TransferConfigView parse_transfer_config(const Json& spec) {
    return parse_transfer_config_impl(spec);
}

std::vector<std::string> validate_config(const Json& root) {
    std::vector<std::string> errors;
    if (!root.is_object()) {
        errors.push_back("配置文件为空或根节点不是字典");
        return errors;
    }
    check_unknown_keys(root, {"config"}, "根节点", errors);
    if (!root.contains("config") || root.at("config").is_null()) return errors;
    const auto& cfg = root.at("config");
    if (!cfg.is_object()) {
        errors.push_back("config: 必须是字典");
        return errors;
    }
    check_unknown_keys(cfg, kKnownConfigKeys, "config", errors);
    if (cfg.contains("main_tick")) try_time(cfg.at("main_tick"), "config.main_tick", errors, true, 0.5, 3600.0);
    std::optional<double> validation_main_tick = 2.0;
    if (cfg.contains("main_tick")) {
        double parsed_tick = 0.0;
        if (parse_time_value(py_str(cfg.at("main_tick")), parsed_tick)) validation_main_tick = parsed_tick;
        else validation_main_tick.reset();
    }
    if (cfg.contains("sync_interval")) try_time(cfg.at("sync_interval"), "config.sync_interval", errors, true, 1.0, 600.0);
    if (cfg.contains("state_save_interval")) {
        const auto& v = cfg.at("state_save_interval");
        const std::string raw = py_str(v);
        bool bare_zero = (v.is_number() && v.get<double>() == 0.0) ||
                         (v.is_string() && raw.find_first_not_of(" \t\r\n") != std::string::npos &&
                          raw.substr(raw.find_first_not_of(" \t\r\n"),
                                     raw.find_last_not_of(" \t\r\n") - raw.find_first_not_of(" \t\r\n") + 1) == "0");
        if (!bare_zero) {
            double seconds = 0.0;
            if (!parse_time_value(raw, seconds)) {
                add_error(errors, "config.state_save_interval", "无效时间格式: " + raw);
            } else if (seconds != 0.0 && seconds < 30.0) {
                add_error(errors, "config.state_save_interval",
                          "须为 0(关闭)或 >= 30S(防误配置写放大): " + raw);
            }
        }
    }
    if (cfg.contains("max_tasks_per_tick")) {
        std::int64_t n = 0;
        if (!parse_int(cfg.at("max_tasks_per_tick"), n)) {
            add_error(errors, "config.max_tasks_per_tick(须为整数)", "invalid literal for int() with base 10: '" +
                                                                        py_str(cfg.at("max_tasks_per_tick")) + "'");
        } else if (n < 1) {
            errors.push_back("config.max_tasks_per_tick: 须 >= 1");
        } else if (n > 500) {
            errors.push_back("config.max_tasks_per_tick: 须 <= 500");
        }
    }
    if (cfg.contains("interval")) try_time(cfg.at("interval"), "config.interval", errors, false, 1.0, 86400.0);
    if (cfg.contains("state_file") && py_str(cfg.at("state_file")).find_first_not_of(" \t\r\n") == std::string::npos) {
        errors.push_back("config.state_file: 不能为空");
    }
    if (cfg.contains("schema_version")) {
        std::int64_t version = 0;
        if (!parse_int(cfg.at("schema_version"), version)) {
            add_error(errors, "config.schema_version(须为整数)",
                      "invalid literal for int() with base 10: '" + py_str(cfg.at("schema_version")) + "'");
        } else if (version < 1) {
            errors.push_back("config.schema_version: 须 >= 1");
        }
    }
    if (cfg.contains("remove_similar_tags")) try_bool(cfg.at("remove_similar_tags"), "config.remove_similar_tags", errors);
    if (cfg.contains("maintenance_tag_mode")) {
        std::string mode = py_str(cfg.at("maintenance_tag_mode"));
        std::transform(mode.begin(), mode.end(), mode.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (mode != "interval" && mode != "on_change") {
            add_error(errors, "config.maintenance_tag_mode",
                      "取值非法: '" + py_str(cfg.at("maintenance_tag_mode")) + "', 可选: interval/on_change");
        }
    }
    if (cfg.contains("add_episode_tags")) {
        const auto& spec = cfg.at("add_episode_tags");
        if (!spec.is_object()) {
            add_error(errors, "config.add_episode_tags", "必须是字典");
        } else {
            check_unknown_keys(spec, kKnownAddEpisodeKeys, "config.add_episode_tags", errors);
            if (spec.contains("enabled")) try_bool(spec.at("enabled"), "config.add_episode_tags.enabled", errors);
            for (const auto& key : {"add_tag_single", "add_tag_multi"}) {
                if (spec.contains(key) && (!spec.at(key).is_string() || py_str(spec.at(key)).find_first_not_of(" \t\r\n") == std::string::npos)) {
                    add_error(errors, std::string("config.add_episode_tags.") + key, "必须是非空字符串");
                }
            }
        }
    }
    validate_log(cfg.contains("log") ? cfg.at("log") : Json(nullptr), errors);
    validate_qbittorrent(cfg.contains("qbittorrent") ? cfg.at("qbittorrent") : Json(nullptr), errors);
    validate_hr(cfg.contains("hr") ? cfg.at("hr") : Json(nullptr), errors);
    validate_grouping(cfg.contains("grouping") ? cfg.at("grouping") : Json(nullptr), errors);
    validate_download_fuse(cfg.contains("download_fuse") ? cfg.at("download_fuse") : Json(nullptr), errors);
    validate_fs(cfg.contains("fs") ? cfg.at("fs") : Json(nullptr), errors);
    validate_relocate(cfg.contains("relocate") ? cfg.at("relocate") : Json(nullptr), errors);
    validate_notify(cfg.contains("notify") ? cfg.at("notify") : Json(nullptr), errors);
    if (cfg.contains("notify")) validate_notify_details(cfg.at("notify"), errors);
    validate_web(cfg.contains("web") ? cfg.at("web") : Json(nullptr), errors);
    validate_qb_traffic(cfg.contains("qb_traffic") ? cfg.at("qb_traffic") : Json(nullptr), errors,
                        validation_main_tick);
    if (cfg.contains("traffic_source")) validate_traffic_source(cfg.at("traffic_source"), errors);
    if (cfg.contains("global_speed_limit_curve")) {
        validate_global_speed_limit_curve(cfg.at("global_speed_limit_curve"), errors);
    }
    if (cfg.contains("hr_check")) {
        const auto& hr = cfg.at("hr_check");
        if (!hr.is_object()) {
            add_error(errors, "config.hr_check", "必须是字典");
        } else {
            check_unknown_keys(hr, kKnownHrCheckKeys, "config.hr_check", errors);
            if (hr.contains("enabled")) try_bool(hr.at("enabled"), "config.hr_check.enabled", errors);
            if (hr.contains("min_interval")) try_hr_time(hr.at("min_interval"), "config.hr_check.min_interval", errors, true);
            if (hr.contains("max_requests_per_day")) {
                std::int64_t n = 0;
                if (!parse_int(hr.at("max_requests_per_day"), n)) add_error(errors, "config.hr_check.max_requests_per_day", "必须是整数");
                else if (n < 1) add_error(errors, "config.hr_check.max_requests_per_day", "须 >= 1");
            }
            if (hr.contains("max_pages_per_wave")) {
                std::int64_t n = 0;
                if (!parse_int(hr.at("max_pages_per_wave"), n)) add_error(errors, "config.hr_check.max_pages_per_wave", "必须是整数");
                else if (n < 1) add_error(errors, "config.hr_check.max_pages_per_wave", "须 >= 1");
            }
            if (hr.contains("reuse_window")) try_hr_time(hr.at("reuse_window"), "config.hr_check.reuse_window", errors, false, 0.0);
            if (hr.contains("shared_dir") && !hr.at("shared_dir").is_string()) {
                add_error(errors, "config.hr_check.shared_dir", "必须是字符串");
            }
            if (hr.contains("allow_window") && !hr.at("allow_window").is_null()) {
                const std::string aw = py_str(hr.at("allow_window"));
                if (!aw.empty()) {
                    static const std::regex window_re(R"(^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$)");
                    if (!std::regex_match(aw, window_re)) {
                        add_error(errors, "config.hr_check.allow_window", "须为 HH:MM-HH:MM: " + aw);
                    }
                }
            }
            if (hr.contains("channel")) {
                const auto& ch = hr.at("channel");
                if (!ch.is_object()) {
                    add_error(errors, "config.hr_check.channel", "必须是字典");
                } else {
                    check_unknown_keys(ch, kKnownHrChannelKeys, "config.hr_check.channel", errors);
                    if (ch.contains("enabled")) try_bool(ch.at("enabled"), "config.hr_check.channel.enabled", errors);
                    if (ch.contains("request_timeout")) {
                        try_hr_time(ch.at("request_timeout"), "config.hr_check.channel.request_timeout", errors, true);
                    }
                    if (ch.contains("port")) {
                        std::int64_t port = 0;
                        if (!parse_int(ch.at("port"), port)) add_error(errors, "config.hr_check.channel.port", "必须是整数");
                        else if (port < 0 || port > 65535) add_error(errors, "config.hr_check.channel.port", "超出范围 0-65535");
                    }
                    if (ch.contains("discovery_port")) {
                        std::int64_t port = 0;
                        if (!parse_int(ch.at("discovery_port"), port)) add_error(errors, "config.hr_check.channel.discovery_port", "必须是整数");
                        else if (port < 1 || port > 65535) add_error(errors, "config.hr_check.channel.discovery_port", "超出范围 1-65535");
                    }
                }
            }
            if (hr.contains("sites")) {
                const auto& sites = hr.at("sites");
                if (!sites.is_object()) {
                    add_error(errors, "config.hr_check.sites", "必须是字典");
                } else {
                    for (auto it = sites.begin(); it != sites.end(); ++it) {
                        const std::string where = "config.hr_check.sites." + it.key();
                        if (!is_valid_hr_site_id(it.key())) {
                            add_error(errors, where, "站点 ID 非法: 仅允许 [A-Za-z0-9_-]{1,64}");
                            continue;
                        }
                        if (!find_hr_preset(it.key()).has_value()) {
                            add_error(errors, where,
                                      "未支持的站点档案 '" + it.key() + "'(已支持: btschool / carpt); "
                                      "未入档案的站点不允许启用 HR 在线核实");
                            continue;
                        }
                        if (!it.value().is_object()) {
                            add_error(errors, where, "必须是字典");
                            continue;
                        }
                        const auto& sc = it.value();
                        check_unknown_keys(sc, kKnownHrSiteCheckKeys, where, errors);
                        if (sc.contains("enabled")) try_bool(sc.at("enabled"), where + ".enabled", errors);
                        if (sc.contains("tracker") && !sc.at("tracker").is_null() &&
                            !sc.at("tracker").is_string()) {
                            add_error(errors, where + ".tracker",
                                      "必须是字符串(trackers 下的条目名; 留空 = 用档案默认映射)");
                        }
                        double refresh = 43200.0, idle = 86400.0;
                        if (sc.contains("refresh_interval")) {
                            try_hr_time(sc.at("refresh_interval"), where + ".refresh_interval", errors, true, 60.0, 30.0 * 86400.0);
                            double v = 0.0;
                            if (parse_hr_time(sc.at("refresh_interval"), v)) refresh = v;
                        }
                        if (sc.contains("idle_refresh_interval")) {
                            try_hr_time(sc.at("idle_refresh_interval"), where + ".idle_refresh_interval", errors, true, 60.0, 30.0 * 86400.0);
                            double v = 0.0;
                            if (parse_hr_time(sc.at("idle_refresh_interval"), v)) idle = v;
                        }
                        if (idle < refresh) {
                            add_error(errors, where + ".idle_refresh_interval", "须 >= refresh_interval");
                        }
                    }
                }
            }
        }
    }
    validate_tags_lists(cfg, errors);
    const Json rules_config = find_rules_config(cfg);
    validate_trackers(cfg.contains("trackers") ? cfg.at("trackers") : Json(nullptr), rules_config, errors);
    validate_hr_site_bindings(cfg, errors);
    validate_rules(root, errors);
    return errors;
}

Json normalize_rules_config(const Json& root) {
    if (!root.is_object() || !root.contains("config") || !root.at("config").is_object()) return root;
    Json out = root;
    Json& cfg = out["config"];
    for (auto it = cfg.begin(); it != cfg.end(); ++it) {
        if (it.key().size() < 6 || it.key().compare(it.key().size() - 6, 6, "_rules") != 0 || !it.value().is_object()) continue;
        for (auto rule = it.value().begin(); rule != it.value().end(); ++rule) {
            if (!rule.value().is_object()) continue;
            auto& spec = rule.value();
            if (spec.contains("conditions") && spec.at("conditions").is_array()) {
                spec["conditions"] = Json{{"all", spec.at("conditions")}};
            }
            if (spec.contains("actions") && spec.at("actions").is_array()) {
                Json normalized = Json::array();
                for (const auto& entry : spec.at("actions")) {
                    if (entry.is_object() && !entry.contains("type")) {
                        std::vector<std::string> keys;
                        for (auto k = entry.begin(); k != entry.end(); ++k) {
                            if (k.key() != "on_error") keys.push_back(k.key());
                        }
                        if (keys.size() == 1) {
                            const std::string& name = keys[0];
                            Json normalized_entry = Json{{"type", name}};
                            if (name == "add_tags") {
                                normalized_entry["params"] = Json{{"tags", entry.at(name)}};
                            } else {
                                normalized_entry["params"] = entry.at(name);
                            }
                            if (entry.contains("on_error")) normalized_entry["on_error"] = entry.at("on_error");
                            normalized.push_back(std::move(normalized_entry));
                            continue;
                        }
                    }
                    normalized.push_back(entry);
                }
                spec["actions"] = normalized;
            }
        }
    }
    return out;
}

ConfigLoadResult load_config_file(const std::string& path) {
    ConfigLoadResult result;
    result.path = path;
    Json root;
    try {
        root = platform::parse_yaml_file(path);
    } catch (const std::exception& e) {
        result.errors.push_back(e.what());
        return result;
    }
    root = strip_none(root);
    root = normalize_rules_config(root);
    result.document = root;
    result.errors = validate_config(root);
    if (!result.errors.empty()) return result;

    const Json cfg = (root.is_object() && root.contains("config") && root.at("config").is_object())
                         ? root.at("config")
                         : Json::object();
    auto runtime = std::make_shared<contracts::RuntimeConfigView>();
    auto qb = std::make_shared<contracts::QbConfigView>();
    auto config = std::make_shared<contracts::ConfigView>();
    config->runtime = runtime;
    config->qb = qb;

    auto parse_time_or = [&](const char* key, double fallback) {
        if (!cfg.contains(key)) return fallback;
        double value = 0.0;
        if (!parse_time_value(py_str(cfg.at(key)), value)) return fallback;
        return value;
    };
    runtime->main_tick = parse_time_or("main_tick", 2.0);
    runtime->sync_interval = parse_time_or("sync_interval", 1.5);
    runtime->state_save_interval = parse_time_or("state_save_interval", 120.0);
    runtime->interval = parse_time_or("interval", 60.0);
    if (cfg.contains("max_tasks_per_tick")) {
        std::int64_t n = 20;
        if (parse_int(cfg.at("max_tasks_per_tick"), n)) runtime->max_tasks_per_tick = static_cast<int>(n);
    }
    if (cfg.contains("data_dir") && cfg.at("data_dir").is_string() && !py_str(cfg.at("data_dir")).empty()) {
        runtime->data_dir = py_str(cfg.at("data_dir"));
    }
    if (cfg.contains("state_file") && cfg.at("state_file").is_string() && !py_str(cfg.at("state_file")).empty()) {
        runtime->state_file = py_str(cfg.at("state_file"));
    } else {
        std::string dir = runtime->data_dir;
        while (!dir.empty() && (dir.back() == '/' || dir.back() == '\\')) dir.pop_back();
        runtime->state_file = dir + "/state.json";
    }

    if (cfg.contains("fs") && cfg.at("fs").is_object() && cfg.at("fs").contains("path_map") &&
        cfg.at("fs").at("path_map").is_array()) {
        for (const auto& entry : cfg.at("fs").at("path_map")) {
            if (!entry.is_object()) continue;
            if (entry.contains("from") && entry.at("from").is_string() && entry.contains("to") &&
                entry.at("to").is_string()) {
                config->fs.path_map.push_back(
                    {py_str(entry.at("from")), py_str(entry.at("to"))});
            }
        }
    }

    if (cfg.contains("qbittorrent") && cfg.at("qbittorrent").is_object()) {
        const auto& spec = cfg.at("qbittorrent");
        if (spec.contains("host") && spec.at("host").is_string() && !py_str(spec.at("host")).empty()) qb->host = py_str(spec.at("host"));
        if (spec.contains("port")) {
            std::int64_t port = 8080;
            if (parse_int(spec.at("port"), port)) qb->port = static_cast<int>(port);
        }
        for (const auto* key : {"username", "password", "api_key"}) {
            if (spec.contains(key) && spec.at(key).is_string()) {
                if (std::string(key) == "username") qb->username = py_str(spec.at(key));
                if (std::string(key) == "password") qb->password = py_str(spec.at(key));
                if (std::string(key) == "api_key") qb->api_key = py_str(spec.at(key));
            }
        }
    }
    std::string scheme = "http";
    std::string host = qb->host;
    const auto scheme_pos = host.find("://");
    if (scheme_pos != std::string::npos) {
        scheme = host.substr(0, scheme_pos);
        std::transform(scheme.begin(), scheme.end(), scheme.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        host = host.substr(scheme_pos + 3);
        if (scheme != "http" && scheme != "https") scheme = "http";
    }
    qb->base_url = scheme + "://" + host + ":" + std::to_string(qb->port);

    if (cfg.contains("remove_similar_tags")) {
        bool value = false;
        if (parse_bool(cfg.at("remove_similar_tags"), value)) config->remove_similar_tags = value;
    }
    if (cfg.contains("maintenance_tag_mode") && cfg.at("maintenance_tag_mode").is_string()) {
        const std::string mode = py_str(cfg.at("maintenance_tag_mode"));
        if (mode == "interval" || mode == "on_change") config->maintenance_tag_mode = mode;
    }
    auto read_string_list = [&](const char* key, std::vector<std::string>& out) {
        if (!cfg.contains(key) || !cfg.at(key).is_array()) return;
        for (const auto& item : cfg.at(key)) {
            if (item.is_string()) out.push_back(py_str(item));
        }
    };
    read_string_list("delete_tags", config->delete_tags);
    read_string_list("delete_tags_if_has_no_torrents", config->delete_tags_if_has_no_torrents);
    if (cfg.contains("skip_checking_tag") && cfg.at("skip_checking_tag").is_string()) {
        config->skip_checking_tag = py_str(cfg.at("skip_checking_tag"));
    }
    if (cfg.contains("grouping") && cfg.at("grouping").is_object()) {
        const auto& g = cfg.at("grouping");
        bool b = false;
        if (g.contains("enabled") && parse_bool(g.at("enabled"), b)) config->grouping.enabled = b;
        if (g.contains("check_missing_files") && parse_bool(g.at("check_missing_files"), b))
            config->grouping.check_missing_files = b;
        if (g.contains("cross_group_conflict_check") && parse_bool(g.at("cross_group_conflict_check"), b))
            config->grouping.cross_group_conflict_check = b;
        if (g.contains("missing_tag") && g.at("missing_tag").is_string()) {
            const std::string tag = py_str(g.at("missing_tag"));
            if (!rp::trim_copy(tag).empty()) config->grouping.missing_tag = tag;
        }
    }
    if (cfg.contains("relocate") && cfg.at("relocate").is_object()) {
        const auto& r = cfg.at("relocate");
        auto& out = config->relocate;
        bool b = false;
        for (const char* key : {"enabled", "allow_uac", "assume_shared", "foreign_torrent"}) {
            if (!r.contains(key) || !parse_bool(r.at(key), b)) continue;
            if (std::string(key) == "enabled") out.enabled = b;
            if (std::string(key) == "allow_uac") out.allow_uac = b;
            if (std::string(key) == "assume_shared") out.assume_shared = b;
            if (std::string(key) == "foreign_torrent") out.foreign_torrent = b;
        }
        std::int64_t n = 0;
        if (r.contains("alias_file_threshold") && parse_int(r.at("alias_file_threshold"), n))
            out.alias_file_threshold = static_cast<int>(n);
        if (r.contains("hard_max_links") && parse_int(r.at("hard_max_links"), n))
            out.hard_max_links = static_cast<int>(n);
        if (r.contains("verify") && r.at("verify").is_string()) {
            std::string mode = rp::trim_copy(py_str(r.at("verify")));
            std::transform(mode.begin(), mode.end(), mode.begin(),
                           [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            if (!mode.empty()) out.verify = mode;
        }
        double seconds = 0.0;
        if (r.contains("move_stall_timeout") && parse_time_value(py_str(r.at("move_stall_timeout")), seconds))
            out.move_stall_timeout = seconds;
        if (r.contains("move_warn_after") && parse_time_value(py_str(r.at("move_warn_after")), seconds))
            out.move_warn_after = seconds;
        double fsize = 0.0;
        if (r.contains("low_space_warn") && parse_fsize(py_str(r.at("low_space_warn")), fsize))
            out.low_space_warn = static_cast<std::int64_t>(fsize);
        if (r.contains("pending_tag") && r.at("pending_tag").is_string())
            out.pending_tag = rp::trim_copy(py_str(r.at("pending_tag")));
        if (r.contains("bt_backup") && r.at("bt_backup").is_string())
            out.bt_backup = rp::trim_copy(py_str(r.at("bt_backup")));
    }

    // 全局 hr 段: 排除表(对齐 Python load_global_hr, 站点段并集追加) + 输出字段兜底(站点段缺失时回退全局)。
    std::vector<std::string> global_hr_exclude_tags;
    std::vector<std::string> global_hr_exclude_categories;
    contracts::HrRuleView global_hr_out;  // 仅取输出字段作为站点 hr 的回退中段
    if (cfg.contains("hr") && cfg.at("hr").is_object()) {
        const auto& g = cfg.at("hr");
        auto read_global_list = [](const Json& src, const char* key, std::vector<std::string>& out) {
            if (!src.contains(key) || !src.at(key).is_array()) return;
            for (const auto& item : src.at(key)) {
                if (item.is_string()) out.push_back(py_str(item));
            }
        };
        read_global_list(g, "exclude_tags", global_hr_exclude_tags);
        read_global_list(g, "exclude_categories", global_hr_exclude_categories);
        auto read_str_field = [](const Json& src, const char* key, std::string& out) {
            if (src.contains(key) && src.at(key).is_string()) out = py_str(src.at(key));
        };
        read_str_field(g, "add_tag", global_hr_out.add_tag);
        read_str_field(g, "add_category", global_hr_out.add_category);
        read_str_field(g, "add_tag_for_satisfied", global_hr_out.add_tag_for_satisfied);
        read_str_field(g, "add_category_for_satisfied", global_hr_out.add_category_for_satisfied);
        for (const char* key : {"overwrite_category", "overwrite_category_for_satisfied"}) {
            if (g.contains(key)) {
                bool b = false;
                if (parse_bool(g.at(key), b)) {
                    if (std::string(key) == "overwrite_category") global_hr_out.overwrite_category = b;
                    else global_hr_out.overwrite_category_for_satisfied = b;
                }
            }
        }
    }
    // 排除表并集(去重保序, 剔除空项): 全局在前, 站点追加(Python _hr_exclude_union)。
    auto merge_exclude_list = [](const std::vector<std::string>& global, const Json& src,
                                 const char* key, std::vector<std::string>& out) {
        std::set<std::string> seen;
        auto push = [&](const std::string& v) {
            if (!v.empty() && seen.insert(v).second) out.push_back(v);
        };
        for (const auto& v : global) push(v);
        if (src.contains(key) && src.at(key).is_array()) {
            for (const auto& item : src.at(key)) {
                if (item.is_string()) push(py_str(item));
            }
        }
    };

    if (cfg.contains("trackers") && cfg.at("trackers").is_object()) {
        for (auto it = cfg.at("trackers").begin(); it != cfg.at("trackers").end(); ++it) {
            if (!it.value().is_object()) continue;
            contracts::TrackerConfigView tracker;
            tracker.name = it.key();
            tracker.remove_similar_tags = config->remove_similar_tags;
            const auto& t = it.value();
            auto read_list = [&](const char* key, std::vector<std::string>& out) {
                if (!t.contains(key) || !t.at(key).is_array()) return;
                for (const auto& item : t.at(key)) {
                    if (item.is_string()) out.push_back(py_str(item));
                }
            };
            read_list("domains", tracker.domains);
            read_list("tags", tracker.tags);
            read_list("remove_tags", tracker.remove_tags);
            if (t.contains("remove_similar_tags")) {
                bool value = false;
                if (parse_bool(t.at("remove_similar_tags"), value)) tracker.remove_similar_tags = value;
            }
            read_list("groups", tracker.groups);
            read_list("rules", tracker.rules);
            auto read_speed = [&](const char* key) {
                if (!t.contains(key)) return 0;
                double value = 0.0;
                if (parse_speed(py_str(t.at(key)), value)) return static_cast<int>(value);
                return 0;
            };
            tracker.upload_speed_limit = read_speed("upload_speed_limit");
            tracker.download_speed_limit = read_speed("download_speed_limit");

            // 站点 hr 段存在才生成 HRRule(Python tracker_conf.hr is None 守卫)。
            if (t.contains("hr") && t.at("hr").is_object()) {
                const auto& h = t.at("hr");
                contracts::HrRuleView hr;
                hr.present = true;
                double req = 0.0;
                if (h.contains("required_seeding_time")) {
                    parse_time_value(py_str(h.at("required_seeding_time")), req);
                }
                double extra = 0.0;
                if (h.contains("extra_seeding_time")) {
                    parse_time_value(py_str(h.at("extra_seeding_time")), extra);
                }
                hr.required_seeding_time = static_cast<std::int64_t>(req);
                hr.extra_seeding_time = static_cast<std::int64_t>(extra);
                if (h.contains("required_share_ratio")) {
                    double ratio_val = 0.0;
                    if (h.at("required_share_ratio").is_number()) {
                        ratio_val = h.at("required_share_ratio").get<double>();
                    } else {
                        const std::string rtext = rp::trim_copy(py_str(h.at("required_share_ratio")));
                        try {
                            std::size_t ridx = 0;
                            const double parsed = std::stod(rtext, &ridx);
                            if (ridx == rtext.size() && std::isfinite(parsed)) ratio_val = parsed;
                        } catch (...) {
                            ratio_val = 0.0;
                        }
                    }
                    hr.required_share_ratio = ratio_val;
                }
                std::string cond_raw = "80%";
                if (h.contains("condition") && h.at("condition").is_string()) {
                    cond_raw = py_str(h.at("condition"));
                }
                parse_hr_condition(cond_raw, hr.condition_type, hr.condition_value);
                // 原始时间字符串(用于 ${required_seeding_time} 变量替换), 对齐 Python load_tracker_hr。
                if (h.contains("required_seeding_time")) {
                    hr.required_seeding_time_raw = rp::trim_copy(py_str(h.at("required_seeding_time")));
                    for (auto& ch : hr.required_seeding_time_raw) ch = static_cast<char>(std::toupper(ch));
                }
                // 输出字段: 站点段 -> 全局兜底 -> 字段默认(按存在性取值, 空串即覆盖为空)。
                auto resolve_str = [&](const Json& node, const char* key, const std::string& fallback,
                                       std::string& out) {
                    if (node.contains(key) && node.at(key).is_string()) out = py_str(node.at(key));
                    else if (!fallback.empty()) out = fallback;
                };
                resolve_str(h, "add_tag", global_hr_out.add_tag, hr.add_tag);
                resolve_str(h, "add_category", global_hr_out.add_category, hr.add_category);
                resolve_str(h, "add_tag_for_satisfied", global_hr_out.add_tag_for_satisfied,
                            hr.add_tag_for_satisfied);
                resolve_str(h, "add_category_for_satisfied", global_hr_out.add_category_for_satisfied,
                            hr.add_category_for_satisfied);
                auto resolve_bool = [&](const Json& node, const char* key, bool fallback, bool& out) {
                    if (node.contains(key)) {
                        bool b = false;
                        if (parse_bool(node.at(key), b)) out = b;
                    } else {
                        out = fallback;
                    }
                };
                resolve_bool(h, "overwrite_category", global_hr_out.overwrite_category,
                             hr.overwrite_category);
                resolve_bool(h, "overwrite_category_for_satisfied",
                             global_hr_out.overwrite_category_for_satisfied,
                             hr.overwrite_category_for_satisfied);
                merge_exclude_list(global_hr_exclude_tags, h, "exclude_tags", hr.exclude_tags);
                merge_exclude_list(global_hr_exclude_categories, h, "exclude_categories",
                                   hr.exclude_categories);
                tracker.hr = std::move(hr);
            }
            config->trackers.push_back(std::move(tracker));
        }
    }

    if (cfg.contains("add_episode_tags") && cfg.at("add_episode_tags").is_object()) {
        const auto& episode = cfg.at("add_episode_tags");
        if (episode.contains("enabled")) {
            bool enabled = false;
            if (parse_bool(episode.at("enabled"), enabled)) config->add_episode_tags.enabled = enabled;
        }
        if (episode.contains("add_tag_single") && episode.at("add_tag_single").is_string()) {
            config->add_episode_tags.add_tag_single = py_str(episode.at("add_tag_single"));
        }
        if (episode.contains("add_tag_multi") && episode.at("add_tag_multi").is_string()) {
            config->add_episode_tags.add_tag_multi = py_str(episode.at("add_tag_multi"));
        }
    }

    if (cfg.contains("qb_traffic") && cfg.at("qb_traffic").is_object()) {
        const auto& spec = cfg.at("qb_traffic");
        contracts::QbTrafficConfigView out;
        bool b = false;
        if (spec.contains("enabled") && parse_bool(spec.at("enabled"), b)) out.enabled = b;
        std::int64_t n = 0;
        if (spec.contains("sample_interval_multiplier") && parse_int(spec.at("sample_interval_multiplier"), n) &&
            n >= 1) {
            out.sample_interval_multiplier = static_cast<int>(n);
        }
        double seconds = 0.0;
        if (spec.contains("flush_interval") && parse_time_value(py_str(spec.at("flush_interval")), seconds) &&
            seconds > 0.0) {
            out.flush_interval = seconds;
        }
        if (spec.contains("raw_window") && parse_time_value(py_str(spec.at("raw_window")), seconds) &&
            seconds > 0.0) {
            out.raw_window = seconds;
        }
        if (spec.contains("rollup_window") && parse_time_value(py_str(spec.at("rollup_window")), seconds) &&
            seconds > 0.0) {
            out.rollup_window = seconds;
        }
        config->qb_traffic = out;
    }
    if (cfg.contains("traffic_source") && cfg.at("traffic_source").is_object()) {
        const auto& spec = cfg.at("traffic_source");
        contracts::TrafficSourceConfigView out;
        bool b = false;
        if (spec.contains("enabled") && parse_bool(spec.at("enabled"), b)) out.enabled = b;
        if (spec.contains("provider") && spec.at("provider").is_string()) {
            std::string provider = py_str(spec.at("provider"));
            while (!provider.empty() && std::isspace(static_cast<unsigned char>(provider.front())))
                provider.erase(provider.begin());
            while (!provider.empty() && std::isspace(static_cast<unsigned char>(provider.back()))) provider.pop_back();
            if (!provider.empty()) out.provider = provider;
        }
        if (spec.contains("caliber") && spec.at("caliber").is_string()) {
            std::string caliber = py_str(spec.at("caliber"));
            while (!caliber.empty() && std::isspace(static_cast<unsigned char>(caliber.front())))
                caliber.erase(caliber.begin());
            while (!caliber.empty() && std::isspace(static_cast<unsigned char>(caliber.back()))) caliber.pop_back();
            if (!caliber.empty()) out.caliber = caliber;
        }
        double seconds = 0.0;
        if (spec.contains("refresh_interval") && parse_time_value(py_str(spec.at("refresh_interval")), seconds) &&
            seconds > 0.0) {
            out.refresh_interval = seconds;
        }
        if (spec.contains("traffic_monitor") && spec.at("traffic_monitor").is_object()) {
            const auto& tm = spec.at("traffic_monitor");
            if (tm.contains("dat_path") && tm.at("dat_path").is_string()) {
                out.traffic_monitor.dat_path = py_str(tm.at("dat_path"));
            }
        }
        if (spec.contains("global_traffic_monitor") && spec.at("global_traffic_monitor").is_object()) {
            const auto& tool = spec.at("global_traffic_monitor");
            if (tool.contains("tool_dir") && tool.at("tool_dir").is_string()) {
                out.global_traffic_monitor.tool_dir = py_str(tool.at("tool_dir"));
            }
            if (tool.contains("tool_exe") && tool.at("tool_exe").is_string()) {
                out.global_traffic_monitor.tool_exe = py_str(tool.at("tool_exe"));
            }
            if (tool.contains("notify_cooldown_s") &&
                parse_time_value(py_str(tool.at("notify_cooldown_s")), seconds) && seconds >= 0.0) {
                out.global_traffic_monitor.notify_cooldown_s = seconds;
            }
        }
        if (spec.contains("global_traffic_monitor_cpp") &&
            spec.at("global_traffic_monitor_cpp").is_object()) {
            const auto& cpp = spec.at("global_traffic_monitor_cpp");
            if (cpp.contains("tool_dir") && cpp.at("tool_dir").is_string()) {
                out.global_traffic_monitor_cpp.tool_dir = py_str(cpp.at("tool_dir"));
            }
            if (cpp.contains("tool_exe") && cpp.at("tool_exe").is_string()) {
                out.global_traffic_monitor_cpp.tool_exe = py_str(cpp.at("tool_exe"));
            }
        }
        config->traffic_source = out;
    }

    if (cfg.contains("global_speed_limit_curve") &&
        cfg.at("global_speed_limit_curve").is_object()) {
        config->speed_policy = parse_speed_policy(cfg.at("global_speed_limit_curve"));
    }

    if (cfg.contains("download_fuse")) {
        config->download_fuse = parse_download_fuse(cfg.at("download_fuse"));
    }

    if (cfg.contains("web") && cfg.at("web").is_object()) {
        config->web = parse_web_config(cfg.at("web"));
    }

    if (cfg.contains("notify") && cfg.at("notify").is_object()) {
        config->notify = parse_notify_config(cfg.at("notify"));
    }

    if (cfg.contains("hr_check") && cfg.at("hr_check").is_object()) {
        const auto& hr = cfg.at("hr_check");
        auto& out = config->hr_check;
        if (hr.contains("enabled")) { bool b = false; if (parse_bool(hr.at("enabled"), b)) out.enabled = b; }
        auto read_time = [&](const Json& node, const char* key, double& target) {
            if (!node.contains(key)) return;
            double v = 0.0;
            if (parse_hr_time(node.at(key), v)) target = v;
        };
        auto read_int = [&](const Json& node, const char* key, int& target) {
            if (!node.contains(key)) return;
            std::int64_t n = 0;
            if (parse_int(node.at(key), n)) target = static_cast<int>(n);
        };
        read_time(hr, "min_interval", out.min_interval);
        read_int(hr, "max_requests_per_day", out.max_requests_per_day);
        read_int(hr, "max_pages_per_wave", out.max_pages_per_wave);
        read_time(hr, "reuse_window", out.reuse_window);
        if (hr.contains("allow_window") && hr.at("allow_window").is_string()) out.allow_window = py_str(hr.at("allow_window"));
        if (hr.contains("shared_dir") && hr.at("shared_dir").is_string()) out.shared_dir = py_str(hr.at("shared_dir"));
        if (hr.contains("channel") && hr.at("channel").is_object()) {
            const auto& ch = hr.at("channel");
            auto& c = out.channel;
            if (ch.contains("enabled")) { bool b = false; if (parse_bool(ch.at("enabled"), b)) c.enabled = b; }
            if (ch.contains("name") && ch.at("name").is_string()) c.name = py_str(ch.at("name"));
            if (ch.contains("host") && ch.at("host").is_string()) c.host = py_str(ch.at("host"));
            if (ch.contains("pairing") && ch.at("pairing").is_string()) c.pairing = py_str(ch.at("pairing"));
            if (ch.contains("token") && ch.at("token").is_string()) c.token = py_str(ch.at("token"));
            if (ch.contains("extension_id") && ch.at("extension_id").is_string()) c.extension_id = py_str(ch.at("extension_id"));
            read_int(ch, "port", c.port);
            read_int(ch, "discovery_port", c.discovery_port);
            read_time(ch, "request_timeout", c.request_timeout);
        }
        if (hr.contains("sites") && hr.at("sites").is_object()) {
            for (auto it = hr.at("sites").begin(); it != hr.at("sites").end(); ++it) {
                if (!it.value().is_object() || !is_valid_hr_site_id(it.key())) continue;
                const auto& sc = it.value();
                contracts::HrSiteCheckConfigView site;
                if (sc.contains("enabled")) { bool b = false; if (parse_bool(sc.at("enabled"), b)) site.enabled = b; }
                for (const char* key : {"tracker", "adapter", "hr_page_url", "download_path", "page_param", "listing"}) {
                    if (sc.contains(key) && sc.at(key).is_string()) {
                        const std::string v = py_str(sc.at(key));
                        if (std::string(key) == "tracker") site.tracker = v;
                        else if (std::string(key) == "adapter") site.adapter = v;
                        else if (std::string(key) == "hr_page_url") site.hr_page_url = v;
                        else if (std::string(key) == "download_path") site.download_path = v;
                        else if (std::string(key) == "page_param") site.page_param = v;
                        else if (std::string(key) == "listing") site.listing = v;
                    }
                }
                read_time(sc, "refresh_interval", site.refresh_interval);
                read_time(sc, "idle_refresh_interval", site.idle_refresh_interval);
                read_time(sc, "required_seeding_time", site.required_seeding_time);
                out.sites[it.key()] = std::move(site);
            }
        }
    }

    // HR 站点绑定派生(对齐 _resolve_hr_site_bindings): 显式 tracker 直取 > announce 域唯一交集;
    // 派生视图页面事实来自档案, required_seeding_time 来自绑定站点 hr 规则基准。
    {
        std::map<std::string, std::size_t> tracker_by_name;
        for (std::size_t i = 0; i < config->trackers.size(); ++i) {
            tracker_by_name[config->trackers[i].name] = i;
        }
        for (auto& [preset_id, site_conf] : config->hr_check.sites) {
            if (!site_conf.enabled) continue;
            const auto preset = find_hr_preset(preset_id);
            if (!preset) continue;  // 未登记档案: 校验层报错(本层假定配置合法)
            const HrSitePreset& p = **preset;
            std::string explicit_name = rp::trim_copy(site_conf.tracker);
            std::size_t target = static_cast<std::size_t>(-1);
            if (!explicit_name.empty()) {
                const auto it = tracker_by_name.find(explicit_name);
                if (it == tracker_by_name.end()) continue;  // 显式键不存在: 校验层报错
                target = it->second;
            } else {
                std::vector<std::string> matched;
                for (std::size_t i = 0; i < config->trackers.size(); ++i) {
                    const auto& domains = config->trackers[i].domains;
                    const bool hit = std::any_of(domains.begin(), domains.end(),
                        [&](const std::string& d) { return domain_matches(d, p.tracker_domain); });
                    if (hit) matched.push_back(config->trackers[i].name);
                }
                if (matched.size() != 1) continue;  // 绑不上/绑多个: 校验层报错
                target = tracker_by_name[matched[0]];
            }
            auto& tracker = config->trackers[target];
            contracts::HrSiteCheckConfigView bound;
            bound.enabled = true;
            bound.tracker = tracker.name;
            bound.refresh_interval = site_conf.refresh_interval;
            bound.idle_refresh_interval = site_conf.idle_refresh_interval;
            bound.adapter = p.adapter;
            bound.hr_page_url = preset_page_url(p);
            bound.download_path = p.download_path;
            bound.page_param = p.page_param;
            bound.listing = p.listing;
            bound.required_seeding_time =
                tracker.hr.present ? static_cast<double>(tracker.hr.required_total_seeding_time()) : 0.0;
            tracker.hr_check = std::move(bound);
        }
    }

    if (cfg.contains("rules_config") && cfg.at("rules_config").is_object()) {
        // Future schema key: not part of Python config today; ignored intentionally.
    }
    for (auto group_it = cfg.begin(); group_it != cfg.end(); ++group_it) {
        if (group_it.key().size() < 6 || group_it.key().compare(group_it.key().size() - 6, 6, "_rules") != 0 ||
            !group_it.value().is_object()) {
            continue;
        }
        for (auto rule_it = group_it.value().begin(); rule_it != group_it.value().end(); ++rule_it) {
            if (!rule_it.value().is_object()) continue;
            const auto& spec = rule_it.value();
            contracts::RuleView rule;
            rule.group = group_it.key();
            rule.name = rule_it.key();
            if (spec.contains("trigger")) rule.trigger = py_str(spec.at("trigger"));
            if (spec.contains("interval")) {
                double interval = 0.0;
                if (spec.at("interval").is_number()) {
                    interval = spec.at("interval").get<double>();
                } else {
                    (void)parse_time_value(py_str(spec.at("interval")), interval);
                }
                if (interval >= 0.0) rule.interval = interval;
            }
            if (spec.contains("cooldown")) {
                double cd = 0.0;
                if (parse_time_value(py_str(spec.at("cooldown")), cd)) rule.cooldown = cd;
            }
            if (spec.contains("execute_once")) rule.execute_once = py_str(spec.at("execute_once"));
            if (spec.contains("evaluation")) rule.evaluation = py_str(spec.at("evaluation"));
            if (spec.contains("watch_fields") && spec.at("watch_fields").is_array()) {
                for (const auto& field : spec.at("watch_fields")) rule.watch_fields.push_back(py_str(field));
            }
            if (spec.contains("enabled")) {
                bool enabled = true;
                if (parse_bool(spec.at("enabled"), enabled)) rule.enabled = enabled;
            }
            if (spec.contains("conditions") && spec.at("conditions").is_object()) {
                const auto& conds = spec.at("conditions");
                if (!conds.empty()) {
                    rule.conditions = parse_rule_condition_node(conds);
                    rule.has_conditions = !rule.conditions.kind.empty();
                    // 兼容消费方：保留首个 size 叶子的文本镜像。
                    std::function<void(const contracts::RuleConditionView&)> collect_size =
                        [&](const contracts::RuleConditionView& node) {
                            if (node.kind == "size" && rule.size_condition.empty()) rule.size_condition = node.scalar;
                            for (const auto& child : node.children) collect_size(child);
                        };
                    collect_size(rule.conditions);
                }
            }
            if (spec.contains("actions") && spec.at("actions").is_array()) {
                for (const auto& action : spec.at("actions")) {
                    auto view = parse_rule_action_view(action);
                    if (!view.type.empty()) rule.actions.push_back(std::move(view));
                }
            }
            config->rules.push_back(std::move(rule));
        }
    }
    result.config = config;
    return result;
}

}  // namespace auto_qb::config_runtime