#include "auto_qb/rules/rule_engine.hpp"

#include "auto_qb/contracts/rule_parsing.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <ctime>
#include <filesystem>
#include <limits>
#include <regex>
#include <sstream>
#include <stdexcept>

namespace auto_qb::rules {

namespace {

constexpr double kMinReannounceSeconds = 600.0;
constexpr std::size_t kTraceKeepPerDim = 5;
// 批次 4：单个批量写请求上限（与 qB addTags/removeTags 的 200 hash 分片对齐）。
constexpr std::size_t kBatchMaxHashes = 200;

std::string trim(const std::string& input) {
    std::size_t begin = 0;
    std::size_t end = input.size();
    while (begin < end && std::isspace(static_cast<unsigned char>(input[begin]))) ++begin;
    while (end > begin && std::isspace(static_cast<unsigned char>(input[end - 1]))) --end;
    return input.substr(begin, end - begin);
}

std::string lower_ascii(std::string value) {
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return value;
}

std::string upper_ascii(std::string value) {
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
    return value;
}

bool starts_with(const std::string& value, const std::string& prefix) {
    return value.rfind(prefix, 0) == 0;
}

bool ends_with(const std::string& value, const std::string& suffix) {
    return value.size() >= suffix.size() && value.compare(value.size() - suffix.size(), suffix.size(), suffix) == 0;
}

std::tm local_tm(double epoch) {
    const std::time_t seconds = static_cast<std::time_t>(epoch);
    std::tm tm{};
#ifdef _WIN32
    localtime_s(&tm, &seconds);
#else
    localtime_r(&seconds, &tm);
#endif
    return tm;
}

std::string local_date(double epoch) {
    const std::tm tm = local_tm(epoch);
    char buffer[32] = {0};
    std::strftime(buffer, sizeof(buffer), "%Y-%m-%d", &tm);
    return buffer;
}

int local_hour(double epoch) { return local_tm(epoch).tm_hour; }

namespace rp = contracts::rule_parsing;
using ValueKind = rp::ValueKind;
using rp::compare_values;
using rp::eval_compare_expr;
using rp::parse_clock_minutes;
using rp::parse_compare_expr;
using rp::parse_int_range;
using rp::parse_number_unit;
using rp::parse_rhs_value;

bool state_flag(const std::string& state, const std::string& flag) {
    static const std::set<std::string> kDownloading = {
        "downloading", "metaDL", "forcedMetaDL", "stalledDL", "checkingDL",
        "pausedDL", "stoppedDL", "queuedDL", "forcedDL",
    };
    static const std::set<std::string> kUploading = {"uploading", "stalledUP", "checkingUP", "queuedUP",
                                                     "forcedUP"};
    static const std::set<std::string> kComplete = {"uploading", "stalledUP", "checkingUP", "pausedUP",
                                                    "stoppedUP", "queuedUP",   "forcedUP"};
    static const std::set<std::string> kChecking = {"checkingUP", "checkingDL", "checkingResumeData"};
    static const std::set<std::string> kErrored = {"missingFiles", "error"};
    static const std::set<std::string> kStopped = {"pausedUP", "stoppedUP", "pausedDL", "stoppedDL"};
    if (flag == "is_downloading") return kDownloading.contains(state);
    if (flag == "is_uploading") return kUploading.contains(state);
    if (flag == "is_complete") return kComplete.contains(state);
    if (flag == "is_checking") return kChecking.contains(state);
    if (flag == "is_errored") return kErrored.contains(state);
    if (flag == "is_stopped" || flag == "is_paused") return kStopped.contains(state);
    return false;
}

bool is_stopped_state(const std::string& state) { return state_flag(state, "is_stopped"); }

std::string host_of(const std::string& raw_url) {
    std::string url = lower_ascii(trim(raw_url));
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

std::vector<std::string> as_list(const contracts::RuleConditionView& node) {
    if (!node.list.empty()) return node.list;
    if (!node.scalar.empty()) return {node.scalar};
    return {};
}

std::string rule_key_of(const contracts::RuleView& rule) { return rule.group + "." + rule.name; }

bool condition_equal(const contracts::RuleConditionView& a, const contracts::RuleConditionView& b) {
    if (a.kind != b.kind || a.scalar != b.scalar || a.list != b.list || a.fields != b.fields ||
        a.children.size() != b.children.size()) {
        return false;
    }
    for (std::size_t i = 0; i < a.children.size(); ++i) {
        if (!condition_equal(a.children[i], b.children[i])) return false;
    }
    return true;
}

bool action_equal(const contracts::RuleActionView& a, const contracts::RuleActionView& b) {
    return a.type == b.type && a.tags == b.tags && a.patterns == b.patterns && a.scalar == b.scalar &&
           a.params == b.params && a.policy == b.policy && a.retries == b.retries && a.backoff == b.backoff;
}

bool rule_equal(const contracts::RuleView& a, const contracts::RuleView& b) {
    if (a.group != b.group || a.name != b.name || a.trigger != b.trigger || a.enabled != b.enabled ||
        a.size_condition != b.size_condition || a.cooldown != b.cooldown || a.execute_once != b.execute_once ||
        a.interval != b.interval || a.evaluation != b.evaluation || a.watch_fields != b.watch_fields ||
        a.has_conditions != b.has_conditions || a.actions.size() != b.actions.size()) {
        return false;
    }
    if (a.has_conditions && !condition_equal(a.conditions, b.conditions)) return false;
    for (std::size_t i = 0; i < a.actions.size(); ++i) {
        if (!action_equal(a.actions[i], b.actions[i])) return false;
    }
    return true;
}

bool tracker_binding_equal(const contracts::TrackerConfigView& a, const contracts::TrackerConfigView& b) {
    return a.name == b.name && a.domains == b.domains && a.groups == b.groups && a.rules == b.rules;
}

contracts::RuleActionOutcome outcome_from_receipt(const contracts::WriteReceipt& receipt, const std::string& action) {
    if (receipt.ok()) return {contracts::RuleActionStatus::Ok, receipt.detail};
    if (receipt.status == "skipped") return {contracts::RuleActionStatus::Skipped, receipt.detail};
    std::string message = receipt.detail.empty() ? receipt.status : receipt.detail;
    if (message.empty()) message = action + " failed";
    return {contracts::RuleActionStatus::Failed, message};
}


const char* status_name(contracts::RuleActionStatus status) {
    switch (status) {
        case contracts::RuleActionStatus::Ok: return "ok";
        case contracts::RuleActionStatus::Skipped: return "skipped";
        case contracts::RuleActionStatus::Pending: return "pending";
        case contracts::RuleActionStatus::Failed: return "failed";
        case contracts::RuleActionStatus::Unsupported: return "failed";
    }
    return "failed";
}

// 本地 HR 判定共用口径（对齐 Python record._hr_guard / _local_satisfied / _local_hr_triggered
// 与 app.cpp evaluate_local_hr），供 hr 条件与表达式 tor.hr_* 名字共用。
struct HrLocalVerdict {
    bool excluded = false;
    bool local_satisfied = false;
    bool local_triggered = false;
};

bool hr_pattern_matches(const std::string& value, const std::vector<std::string>& patterns) {
    for (const auto& raw : patterns) {
        if (raw.empty()) continue;
        std::string core;
        bool ignore_case = false;
        bool is_regex = false;
        rp::split_pattern(raw, core, ignore_case, is_regex);
        if (is_regex) {
            if (rp::regex_search_cached(core, ignore_case, value)) return true;
        } else if (ignore_case ? lower_ascii(value) == lower_ascii(core) : value == core) {
            return true;
        }
    }
    return false;
}

HrLocalVerdict evaluate_local_hr(const contracts::Torrent& torrent, const contracts::HrRuleView& hr) {
    HrLocalVerdict out;
    for (const auto& tag : torrent.tags) {
        if (hr_pattern_matches(tag, hr.exclude_tags)) {
            out.excluded = true;
            break;
        }
    }
    if (!out.excluded) out.excluded = hr_pattern_matches(torrent.category, hr.exclude_categories);
    if (out.excluded) return out;
    const std::int64_t total = torrent.total_size;
    if (hr.condition_type == "dlratio") {
        if (total > 0 && torrent.downloaded >= 0 &&
            torrent.downloaded / static_cast<double>(total) >= hr.condition_value) {
            out.local_triggered = true;
        }
    } else if (hr.condition_type == "dlsize") {
        if (static_cast<double>(torrent.downloaded) >= hr.condition_value) out.local_triggered = true;
    }
    if (!out.local_triggered && total > 0 && torrent.downloaded >= total) out.local_triggered = true;
    out.local_satisfied = torrent.seeding_time >= hr.required_total_seeding_time() ||
                          (hr.required_share_ratio > 0.0 && torrent.ratio >= hr.required_share_ratio);
    return out;
}

}  // namespace

RuleEngine::RuleEngine(std::shared_ptr<const contracts::ConfigView> config, contracts::TorrentReadModel& store,
                       contracts::WriteActionsPort& writes)
    : config_(std::move(config)), store_(store), writes_(writes) {}

void RuleEngine::set_state_slice(contracts::StateSlice<RuleState>& slice) {
    state_slice_ = &slice;
    state_ = slice.get();
}

void RuleEngine::commit_state() {
    if (state_slice_) state_slice_->set(state_);
}

void RuleEngine::set_clock(std::function<Clock::time_point()> clock) {
    compat_clock_ = std::move(clock);
    wall_clock_ = nullptr;
}

void RuleEngine::set_wall_clock(std::function<double()> clock) { wall_clock_ = std::move(clock); }

double RuleEngine::now_seconds() const {
    if (wall_clock_) return wall_clock_();
    if (compat_clock_) return std::chrono::duration<double>(compat_clock_().time_since_epoch()).count();
    return std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
}

std::string RuleEngine::path_normalize(const std::string& path) {
    if (path.empty()) return path;
    std::string p = path;
    std::replace(p.begin(), p.end(), '\\', '/');
    const bool unc = p.size() >= 2 && p[0] == '/' && p[1] == '/';
    std::string out = unc ? "//" : "";
    for (std::size_t i = unc ? 2 : 0; i < p.size(); ++i) {
        if (p[i] == '/' && !out.empty() && out.back() == '/') continue;
        out.push_back(p[i]);
    }
    return out;
}

bool RuleEngine::match_pattern(const std::string& value, const std::string& raw_pattern, bool path_mode) {
    if (raw_pattern.empty()) return false;
    std::string core;
    bool ignore_case = false;
    bool is_regex = false;
    rp::split_pattern(raw_pattern, core, ignore_case, is_regex);
    std::string target = path_mode ? path_normalize(value) : value;
    if (is_regex) return rp::regex_search_cached(core, ignore_case, target);
    std::string normalized_core = path_mode ? path_normalize(core) : core;
    if (ignore_case) return lower_ascii(target) == lower_ascii(normalized_core);
    return target == normalized_core;
}

bool RuleEngine::match_patterns(const std::string& value, const std::vector<std::string>& patterns,
                                bool path_mode) {
    for (const auto& pattern : patterns) {
        if (pattern.empty()) continue;
        if (match_pattern(value, pattern, path_mode)) return true;
    }
    return false;
}

double RuleEngine::parse_time_seconds(const std::string& raw) {
    double value = 0.0;
    if (!parse_rhs_value(raw, ValueKind::Time, value)) return -1.0;
    return value;
}

double RuleEngine::parse_size_bytes(const std::string& raw) {
    double value = 0.0;
    if (!parse_number_unit(raw, false, value)) return -1.0;
    return value;
}

double RuleEngine::parse_speed_bytes(const std::string& raw) {
    double value = 0.0;
    if (!parse_number_unit(raw, true, value)) return -1.0;
    return value;
}

bool RuleEngine::is_manual_speed_limit(int value_bytes) {
    return value_bytes > 0 && (value_bytes / 1024) % 2 == 1;
}

bool RuleEngine::matches_state(const std::string& state, const std::vector<std::string>& groups) {
    std::string bad_token;
    if (!rp::validate_state_groups(groups, bad_token)) return false;
    for (const auto& group : groups) {
        std::stringstream ss(group);
        std::string token;
        bool ok = true;
        while (std::getline(ss, token, '&')) {
            token = trim(token);
            if (token.empty() || !state_flag(state, token)) {
                ok = false;
                break;
            }
        }
        if (ok) return true;
    }
    return false;
}

bool RuleEngine::matches_size(const std::string& condition, std::int64_t size) {
    const std::string s = trim(condition);
    if (s.empty()) return true;
    bool valid = false;
    const bool matched = eval_compare_expr(s, static_cast<double>(size), ValueKind::Size, valid);
    return valid && matched;
}

bool RuleEngine::matches_assignment(const std::string& expression, std::int64_t size) {
    return matches_size(expression, size);
}

std::optional<contracts::TrackerConfigView> RuleEngine::match_tracker(const std::string& tracker_url) const {
    if (!config_) return std::nullopt;
    const std::string host = host_of(tracker_url);
    if (host.empty()) return std::nullopt;
    for (const auto& conf : config_->trackers) {
        for (const auto& raw_domain : conf.domains) {
            std::string domain = lower_ascii(trim(raw_domain));
            if (domain.size() >= 2 && domain.front() == '[' && domain.back() == ']') {
                domain = domain.substr(1, domain.size() - 2);
            }
            if (!domain.empty() && (host == domain || ends_with(host, "." + domain))) return conf;
        }
    }
    return std::nullopt;
}

std::vector<std::string> RuleEngine::candidate_rules_for(const contracts::Torrent& torrent) const {
    std::vector<std::string> out;
    if (!config_) return out;
    bool any_binding = false;
    for (const auto& tracker : config_->trackers) {
        if (!tracker.rules.empty()) {
            any_binding = true;
            break;
        }
    }
    if (!any_binding) {
        for (const auto& rule : config_->rules) out.push_back(rule_key_of(rule));
        return out;
    }
    const auto conf = match_tracker(torrent.tracker);
    if (!conf) {
        // 过渡阶段：未匹配站点时按全局规则执行（与旧 C++ baseline 行为一致）。
        for (const auto& rule : config_->rules) out.push_back(rule_key_of(rule));
        return out;
    }
    if (conf->rules.empty()) return out;
    auto add_rule = [&](const std::string& key) {
        if (std::find(out.begin(), out.end(), key) == out.end()) out.push_back(key);
    };
    for (const auto& raw_ref : conf->rules) {
        if (raw_ref.size() < 2 || raw_ref.front() != '@') continue;
        const std::string ref = raw_ref.substr(1);
        auto resolve_group = [&](const std::string& base) {
            for (const auto& rule : config_->rules) {
                if (rule.group == base) return base;
            }
            return base + "_rules";
        };
        const auto dot = ref.find('.');
        if (dot != std::string::npos) {
            const std::string group = resolve_group(ref.substr(0, dot));
            const std::string rule_name = ref.substr(dot + 1);
            for (const auto& rule : config_->rules) {
                if (rule.group == group && rule.name == rule_name) add_rule(rule_key_of(rule));
            }
            continue;
        }
        const std::string group = resolve_group(ref);
        for (const auto& rule : config_->rules) {
            if (rule.group == group) add_rule(rule_key_of(rule));
        }
    }
    return out;
}

bool RuleEngine::rule_applicable(const contracts::RuleView& rule, const contracts::Torrent& /*torrent*/) const {
    return rule.enabled;
}

bool RuleEngine::date_time_match(const contracts::RuleConditionView& node, double now, std::string& error) const {
    const std::tm tm = local_tm(now);
    auto it_dom = node.fields.find("day_of_month");
    if (it_dom != node.fields.end()) {
        int lo = 1, hi = 31;
        if (!parse_int_range(it_dom->second, 1, 31, lo, hi)) {
            error = "date_time.day_of_month 区间非法: " + it_dom->second;
            return false;
        }
        if (tm.tm_mday < lo || tm.tm_mday > hi) return false;
    }
    auto it_dow = node.fields.find("day_of_week");
    if (it_dow != node.fields.end()) {
        int lo = 1, hi = 7;
        if (!parse_int_range(it_dow->second, 1, 7, lo, hi)) {
            error = "date_time.day_of_week 区间非法: " + it_dow->second;
            return false;
        }
        const int isoweekday = tm.tm_wday == 0 ? 7 : tm.tm_wday;
        if (isoweekday < lo || isoweekday > hi) return false;
    }
    auto it_time = node.fields.find("time");
    if (it_time != node.fields.end()) {
        const std::string spec = trim(it_time->second);
        if (!spec.empty()) {
            const int current = tm.tm_hour * 60 + tm.tm_min;
            const auto dash = spec.find('-');
            if (dash == std::string::npos) {
                int point = 0;
                if (!parse_clock_minutes(spec, point)) {
                    error = "date_time.time 非法: " + spec;
                    return false;
                }
                if (current != point) return false;
            } else {
                int start = 0, end = 0;
                if (!parse_clock_minutes(spec.substr(0, dash), start) ||
                    !parse_clock_minutes(spec.substr(dash + 1), end)) {
                    error = "date_time.time 区间非法: " + spec;
                    return false;
                }
                if (start <= end) {
                    if (current < start || current > end) return false;
                } else {
                    if (!(current >= start || current <= end)) return false;
                }
            }
        }
    }
    return true;
}

bool RuleEngine::condition_matches(const contracts::RuleConditionView& node, const contracts::Torrent& torrent,
                                   RuleTrace* trace) const {
    auto record = [&](const std::string& name, bool matched, bool error, const std::string& message) {
        if (trace) trace->conditions.push_back({name, matched, error, message});
    };
    if (node.kind == "all" || node.kind == "any" || node.kind == "not") {
        if (node.kind == "not") {
            const bool child = node.children.empty() ? true : condition_matches(node.children.front(), torrent, trace);
            return !child;
        }
        const bool want_all = node.kind == "all";
        if (node.children.empty()) return want_all;
        for (const auto& child : node.children) {
            const bool matched = condition_matches(child, torrent, trace);
            if (want_all && !matched) return false;
            if (!want_all && matched) return true;
        }
        return want_all;
    }

    const std::string& kind = node.kind;
    try {
        if (kind == "size") {
            bool valid = false;
            const bool matched = eval_compare_expr(node.scalar, static_cast<double>(torrent.size), ValueKind::Size, valid);
            record("size", matched, !valid, valid ? node.scalar : "size 表达式非法: " + node.scalar);
            return valid && matched;
        }
        if (kind == "path") {
            const auto patterns = as_list(node);
            const bool matched = match_patterns(torrent.save_path, patterns, true) ||
                                 match_patterns(torrent.content_path, patterns, true);
            record("path", matched, false, {});
            return matched;
        }
        if (kind == "tags") {
            const auto groups = as_list(node);
            for (const auto& group : groups) {
                std::stringstream ss(group);
                std::string pattern;
                bool ok = true;
                while (std::getline(ss, pattern, ',')) {
                    pattern = trim(pattern);
                    if (pattern.empty()) continue;
                    bool found = false;
                    for (const auto& tag : torrent.tags) {
                        if (match_pattern(tag, pattern, false)) {
                            found = true;
                            break;
                        }
                    }
                    if (!found) {
                        ok = false;
                        break;
                    }
                }
                if (ok) {
                    record("tags", true, false, group);
                    return true;
                }
            }
            record("tags", false, false, {});
            return false;
        }
        if (kind == "category") {
            const std::string category = trim(torrent.category);
            const bool matched = match_patterns(category, as_list(node), false);
            record("category", matched, false, category);
            return matched;
        }
        if (kind == "trackers") {
            const auto conf = match_tracker(torrent.tracker);
            if (!conf) {
                record("trackers", false, false, "未匹配站点配置");
                return false;
            }
            const bool matched = match_patterns(conf->name, as_list(node), false);
            record("trackers", matched, false, conf->name);
            return matched;
        }
        if (kind == "tracker_group") {
            const auto conf = match_tracker(torrent.tracker);
            if (!conf) {
                record("tracker_group", false, false, "未匹配站点配置");
                return false;
            }
            for (const auto& group : conf->groups) {
                if (match_patterns(group, as_list(node), false)) {
                    record("tracker_group", true, false, group);
                    return true;
                }
            }
            record("tracker_group", false, false, {});
            return false;
        }
        if (kind == "state") {
            const auto groups = as_list(node);
            std::string bad_token;
            if (!rp::validate_state_groups(groups, bad_token)) {
                record("state", false, true, "state 条件含空段或非法状态属性: '" + bad_token + "'");
                return false;
            }
            const bool matched = matches_state(torrent.state, groups);
            record("state", matched, false, torrent.state);
            return matched;
        }
        if (kind == "hr") {
            const std::string mode = trim(node.scalar);
            if (mode != "condition-met" && mode != "condition-not-met" && mode != "satisfied") {
                record("hr", false, true, "hr 条件 mode 非法: " + mode);
                return false;
            }
            const auto conf = match_tracker(torrent.tracker);
            if (!conf) {
                const bool matched = mode == "condition-not-met";
                record("hr", matched, false, "未匹配站点配置");
                return matched;
            }
            if (!conf->hr.present) {
                // 站点已匹配但无 HR 要求 => 未管束且已满足(对齐 Python HrCondition)。
                const bool matched = mode != "condition-met";
                record("hr", matched, false, "站点未配置 HR");
                return matched;
            }
            const auto verdict = evaluate_local_hr(torrent, conf->hr);
            // 排除优先(Python record._hr_guard): hr_managed / check_hr_condition /
            // check_hr_satisfied 全部短路为 false。
            if (verdict.excluded) {
                const bool matched = mode == "condition-not-met";
                record("hr", matched, false, "HR 排除表命中");
                return matched;
            }
            // 无站点在线视图接入时按本地判据兜底(Python record.hr_managed 行 4 / _local_satisfied)。
            const bool managed = !verdict.local_satisfied;
            const bool matched = mode == "condition-met" ? managed
                               : mode == "condition-not-met" ? !managed
                               : verdict.local_satisfied;
            record("hr", matched, false, verdict.local_satisfied ? "HR 已达标" : "HR 未达标");
            return matched;
        }
        if (kind == "date_time") {
            std::string error;
            const bool matched = date_time_match(node, now_seconds(), error);
            record("date_time", matched, !error.empty(), error);
            return error.empty() && matched;
        }
        if (kind == "seedtime") {
            bool valid = false;
            const bool matched = eval_compare_expr(node.scalar, static_cast<double>(torrent.seeding_time),
                                                   ValueKind::Time, valid);
            record("seedtime", matched, !valid, valid ? node.scalar : "seedtime 表达式非法: " + node.scalar);
            return valid && matched;
        }
        if (kind == "upload_ratio") {
            bool valid = false;
            const bool matched = eval_compare_expr(node.scalar, torrent.ratio, ValueKind::Plain, valid);
            record("upload_ratio", matched, !valid, valid ? node.scalar : "upload_ratio 表达式非法: " + node.scalar);
            return valid && matched;
        }
        if (kind == "freespace") {
            const auto it_path = node.fields.find("path");
            const auto it_amount = node.fields.find("amount");
            if (it_path == node.fields.end() || trim(it_path->second).empty() || it_amount == node.fields.end()) {
                record("freespace", false, true, "freespace 缺少 path/amount");
                return false;
            }
            std::error_code ec;
            const auto space = std::filesystem::space(it_path->second, ec);
            if (ec) {
                record("freespace", false, true, "freespace 不可读: " + ec.message());
                return false;
            }
            bool valid = false;
            const bool matched = eval_compare_expr(it_amount->second, static_cast<double>(space.available),
                                                   ValueKind::Size, valid);
            record("freespace", matched, !valid,
                   valid ? it_path->second : "freespace.amount 非法: " + it_amount->second);
            return valid && matched;
        }
        if (kind == "expr") {
            const auto it = expr_programs_.find(node.scalar);
            const contracts::expr::ExprProgram* program = nullptr;
            if (it != expr_programs_.end()) {
                program = &it->second;
            } else {
                std::string compile_error;
                auto compiled = contracts::expr::compile_expr(node.scalar, compile_error);
                if (!compiled) {
                    record("expr", false, true, "expr 表达式非法: " + compile_error);
                    return false;
                }
                program = &expr_programs_.emplace(node.scalar, std::move(*compiled)).first->second;
            }
            contracts::expr::ExprValue value;
            std::string eval_error;
            const auto name_resolver = [&](const std::string& name, contracts::expr::ExprValue& out,
                                           std::string& err) {
                return resolve_expr_name(name, torrent, out, err);
            };
            const auto call_resolver = [&](const std::string& name,
                                           const std::vector<contracts::expr::ExprValue>& args,
                                           contracts::expr::ExprValue& out, std::string& err) {
                return resolve_expr_call(name, args, out, err);
            };
            if (!contracts::expr::evaluate_expr(*program, name_resolver, call_resolver, value, eval_error)) {
                record("expr", false, true, "expr 求值失败: " + eval_error);
                return false;
            }
            if (value.kind != contracts::expr::ExprValue::Kind::Bool) {
                record("expr", false, true, "expr 结果必须是布尔");
                return false;
            }
            record("expr", value.boolean, false, contracts::expr::sanitize_text(node.scalar));
            return value.boolean;
        }
        record(kind, false, true, "未知条件: " + kind);
        return false;
    } catch (const std::exception& e) {
        record(kind, false, true, e.what());
        return false;
    }
}

bool RuleEngine::conditions_match(const contracts::RuleView& rule, const contracts::Torrent& torrent,
                                  RuleTrace* trace) const {
    if (!rule.has_conditions) {
        if (rule.size_condition.empty()) return true;
        bool valid = false;
        const bool matched = eval_compare_expr(rule.size_condition, static_cast<double>(torrent.size),
                                               ValueKind::Size, valid);
        if (trace) {
            trace->conditions.push_back(
                {"size", matched, !valid, valid ? rule.size_condition : "size 表达式非法: " + rule.size_condition});
        }
        return valid && matched;
    }
    return condition_matches(rule.conditions, torrent, trace);
}

bool RuleEngine::dedup_blocked(const contracts::RuleView& rule, const std::string& hash, double now,
                               RuleTrace* trace) const {
    const std::string key = rule_key_of(rule) + ":" + hash;
    const auto it = state_.exec_history.find(key);
    if (it == state_.exec_history.end()) return false;
    const auto& rec = it->second;
    if (rule.cooldown > 0.0 && now - rec.ts < rule.cooldown) {
        if (trace) trace->error = "cooldown 未到期";
        return true;
    }
    const std::string execute_once = rule.execute_once.empty() ? "never" : rule.execute_once;
    const std::string today = local_date(now);
    if (execute_once == "once" || execute_once == "per_state") {
        if (trace) trace->error = "execute_once=" + execute_once;
        return true;
    }
    if (execute_once == "daily" && rec.date == today) {
        if (trace) trace->error = "execute_once=daily";
        return true;
    }
    if (execute_once == "hourly" && rec.date == today && rec.hour == local_hour(now)) {
        if (trace) trace->error = "execute_once=hourly";
        return true;
    }
    return false;
}

void RuleEngine::record_execution(const contracts::RuleView& rule, const std::string& hash, double now) {
    RuleExecRecord rec;
    rec.ts = now;
    rec.date = local_date(now);
    rec.hour = local_hour(now);
    state_.exec_history[rule_key_of(rule) + ":" + hash] = rec;
}

void RuleEngine::push_trace(const std::string& rule_key, const std::string& hash, RuleTrace trace) {
    trace.rule = rule_key;
    trace.hash = hash;
    if (trace.date.empty()) trace.date = local_date(trace.ts);
    auto& dim = state_.rule_traces[rule_key + ":" + hash];
    dim.push_back(std::move(trace));
    if (dim.size() > kTraceKeepPerDim) {
        dim.erase(dim.begin(), dim.end() - static_cast<std::ptrdiff_t>(kTraceKeepPerDim));
    }
}

void RuleEngine::baseline_torrent(const std::string& hash, contracts::TorrentRef torrent) {
    if (!torrent) return;
    baseline_state_[hash] = torrent->state;
    baseline_tags_[hash] = torrent->tags;
    baseline_category_[hash] = torrent->category;
    known_torrents_[hash] = std::move(torrent);
}

void RuleEngine::cleanup_hash(const std::string& hash) {
    known_torrents_.erase(hash);
    baseline_state_.erase(hash);
    baseline_tags_.erase(hash);
    baseline_category_.erase(hash);
    const std::string suffix = "|" + hash;
    for (auto it = interval_due_.begin(); it != interval_due_.end();) {
        if (ends_with(it->first, suffix)) it = interval_due_.erase(it);
        else ++it;
    }
    for (auto it = retries_.begin(); it != retries_.end();) {
        if (ends_with(it->first, suffix)) it = retries_.erase(it);
        else ++it;
    }
    for (auto it = interval_task_registry_.begin(); it != interval_task_registry_.end();) {
        if (ends_with(it->first, suffix)) it = interval_task_registry_.erase(it);
        else ++it;
    }
    interval_queue_.remove_for_hash(hash);
    drop_batch_for_hash(hash);
}

void RuleEngine::schedule_interval(const std::string& rule_key, const std::string& hash, double due) {
    interval_due_[rule_key + "|" + hash] = due;
}

bool RuleEngine::interval_due_for(const contracts::RuleView& rule, const std::string& hash, double now) const {
    const auto it = interval_due_.find(rule_key_of(rule) + "|" + hash);
    return it == interval_due_.end() || now >= it->second;
}

const contracts::RuleView* RuleEngine::resolve_rule(const std::string& rule_key) const {
    if (!config_) return nullptr;
    for (const auto& rule : config_->rules) {
        if (rule_key_of(rule) == rule_key) return &rule;
    }
    return nullptr;
}

void RuleEngine::sync_interval_registry(const contracts::Snapshot& snapshot, double now) {
    std::set<std::string> alive;
    for (const auto& torrent : snapshot) {
        const auto keys = candidate_rules_for(torrent);
        for (const auto& key : keys) {
            const contracts::RuleView* rule = resolve_rule(key);
            if (!rule || !rule->enabled || rule->trigger != "interval") continue;
            const std::string full = key + "|" + torrent.id;
            alive.insert(full);
            if (interval_task_registry_.count(full)) continue;
            task_scheduler::Task task;
            task.kind = "rule";
            task.name = key;
            task.hash = torrent.id;
            task.interval = rule->interval;
            task.handler = [this](task_scheduler::Task& t, bool dry) { return execute_interval_task(t, dry); };
            interval_queue_.add_task(std::move(task), now, false);
            interval_task_registry_[full] = true;
            // 镜像：首轮立即到期（保留既有 interval_due 访问器语义）。
            interval_due_[full] = now;
        }
    }
    for (auto it = interval_task_registry_.begin(); it != interval_task_registry_.end();) {
        if (!alive.count(it->first)) {
            interval_task_registry_.erase(it++);
        } else {
            ++it;
        }
    }
}

bool RuleEngine::execute_interval_task(task_scheduler::Task& task, bool dry_run) {
    const std::string rule_key = task.name;
    const std::string hash = task.hash;
    const std::string retry_key = rule_key + "|" + hash;
    const auto found = store_.find(hash);
    if (!found) {
        // 种子已删：任务消亡（不重入队）。
        interval_task_registry_.erase(retry_key);
        interval_due_.erase(retry_key);
        return false;
    }
    const contracts::RuleView* rule = resolve_rule(rule_key);
    if (!rule || !rule->enabled) {
        interval_task_registry_.erase(retry_key);
        interval_due_.erase(retry_key);
        return false;
    }
    // tracker 绑定变化后 sync_interval_registry 只删 registry 条目，遗留堆内任务须在此确认
    // 规则仍是该种子的候选规则，否则清理调度状态并返回 false 让任务消亡（不重入队、不写）。
    const auto candidates = candidate_rules_for(*found);
    if (std::find(candidates.begin(), candidates.end(), rule_key) == candidates.end()) {
        interval_task_registry_.erase(retry_key);
        interval_due_.erase(retry_key);
        return false;
    }
    const double now = now_seconds();
    process_rule(*rule, hash, *found, dry_run);

    auto rit = retries_.find(retry_key);
    if (rit != retries_.end()) {
        // 重试退避：backoff 直接顶替 interval 到期时间，并保留断点（对齐 Python TaskQueue）。
        task.retry_delay = std::max(0.0, rit->second.due - now);
        task.resume_step = rit->second.next_step;
        task.attempt = rit->second.attempt;
        interval_due_[retry_key] = rit->second.due;
    } else {
        task.retry_delay = 0.0;
        task.resume_step.reset();
        task.attempt = 0;
        interval_due_[retry_key] = now + std::max(1.0, rule->interval);
    }
    return true;
}

int RuleEngine::run_interval_tasks(bool dry_run, std::optional<int> max_tasks) {
    if (!config_) return 0;
    int budget = max_tasks.has_value() ? *max_tasks
                                      : (config_->runtime ? config_->runtime->max_tasks_per_tick : 20);
    if (budget < 0) budget = 0;  // <=0 不限预算（内部语义）
    // 批次 4：批量写只在 interval 泵内置位；泵结束统一冲刷（含切片结束兜底）。
    batch_mode_ = true;
    batch_dry_run_ = dry_run;
    const int executed = interval_queue_.run_due(now_seconds(), dry_run, budget);
    flush_batches();
    batch_mode_ = false;
    return executed;
}

std::string RuleEngine::batch_key_of(const BatchIntent& intent) {
    std::string key = intent.port_action;
    if (intent.port_action == "add_tags" || intent.port_action == "remove_tags") {
        key += "|";
        for (const auto& tag : intent.tags) key += tag + ",";
    } else if (intent.port_action == "set_category") {
        key += "|" + intent.category;
    }
    return key;
}

void RuleEngine::batch_enqueue(BatchIntent intent) {
    // 冲突动作：种子已在待处理批次中 -> 先全量冲刷，保证同种子内动作顺序。
    if (batch_hashes_.count(intent.hash)) flush_batches();
    OpenBatch* target = nullptr;
    for (const auto& ob : open_batches_) {
        if (ob->key == batch_key_of(intent) && ob->hashes.size() < kBatchMaxHashes) {
            target = ob.get();
            break;
        }
    }
    if (target == nullptr) {
        auto ob = std::make_unique<OpenBatch>();
        ob->key = batch_key_of(intent);
        ob->port_action = intent.port_action;
        ob->tags = intent.tags;
        ob->category = intent.category;
        open_batches_.push_back(std::move(ob));
        target = open_batches_.back().get();
    }
    target->intent_ids.push_back(batch_intents_.size());
    target->hashes.push_back(intent.hash);
    batch_hashes_.insert(intent.hash);
    batch_intents_.push_back(std::move(intent));
}

void RuleEngine::flush_batches() {
    if (open_batches_.empty()) return;
    const std::vector<std::unique_ptr<OpenBatch>> batches = std::move(open_batches_);
    batch_hashes_.clear();
    for (const auto& ob : batches) {
        contracts::WriteReceipt receipt;
        if (ob->port_action == "add_tags") {
            receipt = writes_.add_tags(ob->hashes, ob->tags, batch_dry_run_);
        } else if (ob->port_action == "remove_tags") {
            receipt = writes_.remove_tags(ob->hashes, ob->tags, batch_dry_run_);
        } else if (ob->port_action == "set_category") {
            receipt = writes_.set_category(ob->hashes, ob->category, batch_dry_run_);
        } else if (ob->port_action == "pause") {
            receipt = writes_.pause_torrents(ob->hashes, batch_dry_run_);
        } else if (ob->port_action == "resume") {
            receipt = writes_.resume_torrents(ob->hashes, batch_dry_run_);
        }
        if (!receipt.ok()) {
            const std::string reason = receipt.detail.empty() ? receipt.status : receipt.detail;
            for (const auto id : ob->intent_ids) compensate_intent(batch_intents_[id], reason);
        }
    }
    batch_intents_.clear();
}

void RuleEngine::compensate_intent(const BatchIntent& intent, const std::string& reason) {
    // 整批视为失败：不套用本地预期状态、回滚本 run 覆盖的 exec_history，trace 按所属规则的
    // on_error 处置改写。已发布 store 未被端口套用（回执失败不写 store），无需回滚。
    const std::string exec_key = intent.rule_key + ":" + intent.hash;
    if (intent.exec_recorded) {
        const auto eit = state_.exec_history.find(exec_key);
        if (eit != state_.exec_history.end() && eit->second.ts == intent.exec_ts) {
            if (intent.had_prior_exec) state_.exec_history[exec_key] = intent.prior_exec;
            else state_.exec_history.erase(eit);
        }
    }
    if (intent.had_prior_auto) {
        state_.auto_categories[intent.hash] = intent.prior_auto_category;
    } else if (intent.apply_auto_category) {
        state_.auto_categories.erase(intent.hash);
    }
    if (!batch_dry_run_) --applied_actions_;

    const std::string dim_key = intent.rule_key + ":" + intent.hash;
    const auto dim_it = state_.rule_traces.find(dim_key);
    if (dim_it == state_.rule_traces.end() || dim_it->second.empty()) return;
    RuleTrace& trace = dim_it->second.back();
    for (auto& row : trace.actions) {
        if (row.step != intent.step) continue;
        row.status = "failed";
        row.message = reason;
        row.disposition = intent.policy.empty() ? "stop" : intent.policy;
    }
    const std::string policy = intent.policy.empty() ? "stop" : intent.policy;
    if (policy == "retry" && intent.attempt < intent.retries) {
        const std::string retry_key = intent.rule_key + "|" + intent.hash;
        PendingRetry retry;
        retry.next_step = intent.step;
        retry.attempt = intent.attempt + 1;
        retry.due = now_seconds() + std::max(0.0, intent.backoff);
        retry.prior_ok = intent.prior_ok;
        retries_[retry_key] = retry;
        interval_queue_.reschedule_retry(intent.rule_key, intent.hash, intent.backoff,
                                        intent.step, retry.attempt, now_seconds());
        trace.verdict = kKRetry;
        trace.retry = true;
        trace.retry_attempt = retry.attempt;
        trace.retry_delay = intent.backoff;
        for (auto& row : trace.actions) {
            if (row.step == intent.step) row.disposition = "retry";
        }
    } else if (policy == "stop") {
        trace.verdict = kKError;
        trace.error = "批次失败[" + std::to_string(intent.step) + "] " + intent.port_action + ": " + reason;
    }
}

void RuleEngine::drop_batch_for_hash(const std::string& hash) {
    batch_hashes_.erase(hash);
    std::vector<BatchIntent> kept;
    for (auto& intent : batch_intents_) {
        if (intent.hash != hash) kept.push_back(std::move(intent));
    }
    batch_intents_ = std::move(kept);
    open_batches_.clear();
    std::map<std::string, std::size_t> index;
    for (std::size_t i = 0; i < batch_intents_.size(); ++i) {
        const auto& intent = batch_intents_[i];
        const auto key = batch_key_of(intent);
        const auto it = index.find(key);
        if (it == index.end() || open_batches_[it->second]->hashes.size() >= kBatchMaxHashes) {
            auto ob = std::make_unique<OpenBatch>();
            ob->key = key;
            ob->port_action = intent.port_action;
            ob->tags = intent.tags;
            ob->category = intent.category;
            index[key] = open_batches_.size();
            open_batches_.push_back(std::move(ob));
        }
        auto* ob = open_batches_[index[key]].get();
        ob->hashes.push_back(intent.hash);
        ob->intent_ids.push_back(i);
        batch_hashes_.insert(intent.hash);
    }
}

contracts::RuleActionOutcome RuleEngine::execute_action(const contracts::RuleView& rule,
                                                        const contracts::RuleActionView& action,
                                                        contracts::Torrent& torrent, const std::string& hash,
                                                        bool dry_run, double now, int step, int attempt,
                                                        bool prior_ok_action) {
    const std::string& type = action.type;
    auto mark_applied = [&]() {
        if (!dry_run) ++applied_actions_;
    };
    auto call_write = [&](contracts::WriteReceipt receipt) {
        return outcome_from_receipt(receipt, type);
    };
    auto port_request = [&](const std::string& port_action) {
        contracts::RuleActionRequest req;
        req.action = port_action;
        req.hash = hash;
        req.params = action.params;
        req.list = action.tags.empty() ? action.patterns : action.tags;
        req.scalar = action.scalar;
        req.dry_run = dry_run;
        return req;
    };
    auto handle_port = [&](const contracts::RuleActionOutcome& outcome, bool mutating) -> contracts::RuleActionOutcome {
        if (!outcome.supported()) return outcome;
        if (outcome.status == contracts::RuleActionStatus::Ok && mutating) mark_applied();
        return outcome;
    };
    auto make_intent = [&](const std::string& port_action) {
        BatchIntent it;
        it.hash = hash;
        it.port_action = port_action;
        it.rule = &rule;
        it.rule_key = rule_key_of(rule);
        it.step = step;
        it.policy = action.policy.empty() ? "stop" : action.policy;
        it.retries = action.retries;
        it.attempt = attempt;
        it.backoff = action.backoff;
        it.prior_ok = prior_ok_action;
        return it;
    };

    if (type == "add_tags") {
        if (action.tags.empty()) return {contracts::RuleActionStatus::Skipped, "add_tags 标签列表为空"};
        std::vector<std::string> missing;
        for (const auto& tag : action.tags) {
            if (!tag.empty() && !torrent.tags.contains(tag)) missing.push_back(tag);
        }
        if (missing.empty()) return {contracts::RuleActionStatus::Skipped, "标签已全部存在"};
        if (ports_.maintenance) {
            auto req = port_request("add_tags");
            req.list = missing;
            const auto outcome = ports_.maintenance->run_action(req);
            if (outcome.supported()) {
                const auto handled = handle_port(outcome, true);
                if (handled.status == contracts::RuleActionStatus::Ok && !dry_run) {
                    for (const auto& tag : missing) torrent.tags.insert(tag);
                }
                return handled;
            }
        }
        if (batch_mode_) {
            auto it = make_intent("add_tags");
            it.tags = missing;
            batch_enqueue(std::move(it));
            mark_applied();
            if (!dry_run) {
                for (const auto& tag : missing) torrent.tags.insert(tag);
            }
            return {contracts::RuleActionStatus::Ok, "queued"};
        }
        const auto result = call_write(writes_.add_tags({hash}, missing, dry_run));
        if (result.status == contracts::RuleActionStatus::Ok) {
            mark_applied();
            if (!dry_run) {
                for (const auto& tag : missing) torrent.tags.insert(tag);
            }
        }
        return result;
    }
    if (type == "remove_tags") {
        if (action.patterns.empty()) return {contracts::RuleActionStatus::Skipped, "remove_tags 模式为空"};
        std::vector<std::string> matched;
        for (const auto& tag : torrent.tags) {
            if (match_patterns(tag, action.patterns, false)) matched.push_back(tag);
        }
        if (matched.empty()) return {contracts::RuleActionStatus::Skipped, "没有匹配标签可移除"};
        if (ports_.maintenance) {
            auto req = port_request("remove_tags");
            req.list = matched;
            const auto outcome = ports_.maintenance->run_action(req);
            if (outcome.supported()) {
                const auto handled = handle_port(outcome, true);
                if (handled.status == contracts::RuleActionStatus::Ok && !dry_run) {
                    for (const auto& tag : matched) torrent.tags.erase(tag);
                }
                return handled;
            }
        }
        if (batch_mode_) {
            auto it = make_intent("remove_tags");
            it.tags = matched;
            batch_enqueue(std::move(it));
            mark_applied();
            if (!dry_run) {
                for (const auto& tag : matched) torrent.tags.erase(tag);
            }
            return {contracts::RuleActionStatus::Ok, "queued"};
        }
        const auto result = call_write(writes_.remove_tags({hash}, matched, dry_run));
        if (result.status == contracts::RuleActionStatus::Ok) {
            mark_applied();
            if (!dry_run) {
                for (const auto& tag : matched) torrent.tags.erase(tag);
            }
        }
        return result;
    }
    if (type == "add_category") {
        const std::string target = trim(action.scalar);
        if (target.empty()) return {contracts::RuleActionStatus::Skipped, "add_category 缺少分类格式"};
        if (torrent.category == target) return {contracts::RuleActionStatus::Skipped, "分类已是目标值"};
        // Python schema: add_category.overwrite default="false"; only explicit truthy values overwrite.
        bool overwrite = false;
        const auto overwrite_it = action.params.find("overwrite");
        if (overwrite_it != action.params.end()) {
            bool parsed = false;
            if (rp::parse_bool_text(overwrite_it->second, parsed)) overwrite = parsed;
        }
        if (!overwrite && !torrent.category.empty()) {
            const auto auto_it = state_.auto_categories.find(hash);
            if (auto_it == state_.auto_categories.end() || auto_it->second != torrent.category) {
                return {contracts::RuleActionStatus::Skipped, "已有非自动分类且 overwrite=false"};
            }
        }
        if (ports_.maintenance) {
            auto req = port_request("add_category");
            req.scalar = target;
            req.params["overwrite"] = overwrite ? "true" : "false";
            const auto outcome = ports_.maintenance->run_action(req);
            if (outcome.supported()) {
                const auto handled = handle_port(outcome, true);
                if (handled.status == contracts::RuleActionStatus::Ok && !dry_run) {
                    torrent.category = target;
                    state_.auto_categories[hash] = target;
                }
                return handled;
            }
        }
        if (!store_.all_categories().contains(target)) {
            const auto create_result = call_write(writes_.create_category(target, dry_run));
            if (create_result.status == contracts::RuleActionStatus::Failed) return create_result;
        }
        if (batch_mode_) {
            auto it = make_intent("set_category");
            it.category = target;
            it.apply_auto_category = true;
            const auto auto_it = state_.auto_categories.find(hash);
            if (auto_it != state_.auto_categories.end()) {
                it.had_prior_auto = true;
                it.prior_auto_category = auto_it->second;
            }
            batch_enqueue(std::move(it));
            mark_applied();
            if (!dry_run) {
                torrent.category = target;
                state_.auto_categories[hash] = target;
            }
            return {contracts::RuleActionStatus::Ok, "queued"};
        }
        const auto result = call_write(writes_.set_category({hash}, target, dry_run));
        if (result.status == contracts::RuleActionStatus::Ok) {
            mark_applied();
            if (!dry_run) {
                torrent.category = target;
                state_.auto_categories[hash] = target;
            }
        }
        return result;
    }
    if (type == "remove_category") {
        if (torrent.category.empty()) return {contracts::RuleActionStatus::Skipped, "当前无分类"};
        if (ports_.maintenance) {
            const auto req = port_request("remove_category");
            const auto outcome = ports_.maintenance->run_action(req);
            if (outcome.supported()) {
                const auto handled = handle_port(outcome, true);
                if (handled.status == contracts::RuleActionStatus::Ok && !dry_run) {
                    torrent.category.clear();
                    state_.auto_categories.erase(hash);
                }
                return handled;
            }
        }
        if (batch_mode_) {
            auto it = make_intent("set_category");
            it.category = "";
            const auto auto_it = state_.auto_categories.find(hash);
            if (auto_it != state_.auto_categories.end()) {
                it.had_prior_auto = true;
                it.prior_auto_category = auto_it->second;
            }
            batch_enqueue(std::move(it));
            mark_applied();
            if (!dry_run) {
                torrent.category.clear();
                state_.auto_categories.erase(hash);
            }
            return {contracts::RuleActionStatus::Ok, "queued"};
        }
        const auto result = call_write(writes_.set_category({hash}, "", dry_run));
        if (result.status == contracts::RuleActionStatus::Ok) {
            mark_applied();
            if (!dry_run) {
                torrent.category.clear();
                state_.auto_categories.erase(hash);
            }
        }
        return result;
    }
    if (type == "start") {
        if (!is_stopped_state(torrent.state)) return {contracts::RuleActionStatus::Skipped, "种子已在运行"};
        if (batch_mode_) {
            auto it = make_intent("resume");
            batch_enqueue(std::move(it));
            mark_applied();
            if (!dry_run) torrent.state = "uploading";
            return {contracts::RuleActionStatus::Ok, "queued"};
        }
        const auto result = call_write(writes_.resume_torrents({hash}, dry_run));
        if (result.status == contracts::RuleActionStatus::Ok) {
            mark_applied();
            if (!dry_run) torrent.state = "uploading";
        }
        return result;
    }
    if (type == "stop") {
        if (is_stopped_state(torrent.state)) return {contracts::RuleActionStatus::Skipped, "种子已停止"};
        if (batch_mode_) {
            auto it = make_intent("pause");
            batch_enqueue(std::move(it));
            mark_applied();
            if (!dry_run) torrent.state = "stoppedUP";
            return {contracts::RuleActionStatus::Ok, "queued"};
        }
        const auto result = call_write(writes_.pause_torrents({hash}, dry_run));
        if (result.status == contracts::RuleActionStatus::Ok) {
            mark_applied();
            if (!dry_run) torrent.state = "stoppedUP";
        }
        return result;
    }
    if (type == "print_torrent_details") {
        std::string detail = "name=" + torrent.name + " size=" + std::to_string(torrent.size) +
                             " state=" + torrent.state;
        return {contracts::RuleActionStatus::Ok, detail};
    }
    if (type == "move_to") {
        const std::string path = trim(action.scalar);
        if (path.empty()) return {contracts::RuleActionStatus::Failed, "move_to 缺少路径"};
        if (torrent.save_path == path) return {contracts::RuleActionStatus::Skipped, "保存路径未变化"};
        if (ports_.relocate) {
            auto req = port_request("move_to");
            req.scalar = path;
            const auto outcome = ports_.relocate->run_action(req);
            if (outcome.supported()) {
                const auto handled = handle_port(outcome, true);
                if (handled.status == contracts::RuleActionStatus::Ok && !dry_run) torrent.save_path = path;
                return handled;
            }
        }
        const auto result = call_write(writes_.set_location({hash}, path, dry_run));
        if (result.status == contracts::RuleActionStatus::Ok) {
            mark_applied();
            if (!dry_run) torrent.save_path = path;
        }
        return result;
    }
    if (type == "reannounce") {
        if (is_stopped_state(torrent.state)) return {contracts::RuleActionStatus::Skipped, "停止状态不重新汇报"};
        const auto last = state_.reannounce_ts.find(hash);
        if (last != state_.reannounce_ts.end() && now - last->second < kMinReannounceSeconds) {
            return {contracts::RuleActionStatus::Skipped, "reannounce 冷却中"};
        }
        const auto result = call_write(writes_.reannounce_torrents({hash}, dry_run));
        if (result.status == contracts::RuleActionStatus::Ok) {
            mark_applied();
            if (!dry_run) state_.reannounce_ts[hash] = now;
        }
        return result;
    }
    if (type == "upload_speed_limit" || type == "download_speed_limit") {
        const bool upload = type == "upload_speed_limit";
        const double parsed = parse_speed_bytes(action.scalar);
        if (parsed < 0.0) return {contracts::RuleActionStatus::Failed, "限速值非法: " + action.scalar};
        const int desired = static_cast<int>(parsed);
        const int current = static_cast<int>(upload ? torrent.up_limit : torrent.dl_limit);
        if (current == desired && (desired != 0 || current == 0)) {
            return {contracts::RuleActionStatus::Skipped, "限速值未变化"};
        }
        if (current > 0 && is_manual_speed_limit(current) && current != desired) {
            return {contracts::RuleActionStatus::Skipped, "当前为手动限速(奇数 KiB/s)，不覆盖"};
        }
        const auto result = call_write(upload ? writes_.set_upload_limit({hash}, desired, dry_run)
                                              : writes_.set_download_limit({hash}, desired, dry_run));
        if (result.status == contracts::RuleActionStatus::Ok) {
            mark_applied();
            if (!dry_run) {
                if (upload) torrent.up_limit = desired;
                else torrent.dl_limit = desired;
            }
        }
        return result;
    }
    if (type == "checking") {
        if (!ports_.ops) return {contracts::RuleActionStatus::Failed, "OpsPort 未接入，无法执行 checking"};
        const auto req = port_request("checking");
        auto outcome = ports_.ops->run_action(req);
        if (!outcome.supported()) return {contracts::RuleActionStatus::Failed, "OpsPort 不支持 checking"};
        if (outcome.status == contracts::RuleActionStatus::Ok) mark_applied();
        return outcome;
    }

    // 其余动作按接口归属分派（Grouping/Transfer/Relocate/Maintenance/Ops 的通用动作面）。
    for (contracts::GroupingPort* port : {ports_.grouping}) {
        if (!port) continue;
        const auto outcome = port->run_action(port_request(type));
        if (outcome.supported()) return handle_port(outcome, true);
    }
    for (contracts::TransferPort* port : {ports_.transfer}) {
        if (!port) continue;
        const auto outcome = port->run_action(port_request(type));
        if (outcome.supported()) return handle_port(outcome, true);
    }
    for (contracts::RelocatePort* port : {ports_.relocate}) {
        if (!port) continue;
        const auto outcome = port->run_action(port_request(type));
        if (outcome.supported()) return handle_port(outcome, true);
    }
    for (contracts::MaintenancePort* port : {ports_.maintenance}) {
        if (!port) continue;
        const auto outcome = port->run_action(port_request(type));
        if (outcome.supported()) return handle_port(outcome, true);
    }
    return {contracts::RuleActionStatus::Failed, "未知动作或端口未实现: " + type};
}

bool RuleEngine::run_action_chain(const contracts::RuleView& rule, contracts::Torrent torrent, const std::string& hash,
                                  bool dry_run, double now, int start_step, int attempt, bool resumed,
                                  RuleTrace& trace) {
    bool ok_action = resumed;
    const std::string key = rule_key_of(rule) + "|" + hash;
    for (int i = std::max(0, start_step); i < static_cast<int>(rule.actions.size()); ++i) {
        const auto& action = rule.actions[static_cast<std::size_t>(i)];
        auto outcome = execute_action(rule, action, torrent, hash, dry_run, now, i, attempt, ok_action);
        RuleTraceAction trace_action;
        trace_action.step = i;
        trace_action.action = action.type;
        trace_action.status = status_name(outcome.status);
        trace_action.message = outcome.message;
        if (outcome.status == contracts::RuleActionStatus::Unsupported) {
            outcome.status = contracts::RuleActionStatus::Failed;
            outcome.message = outcome.message.empty() ? "action unsupported" : outcome.message;
        }
        if (outcome.status == contracts::RuleActionStatus::Ok ||
            outcome.status == contracts::RuleActionStatus::Pending) {
            ok_action = true;
            trace_action.disposition = "none";
            trace_action.status = status_name(outcome.status);
            trace.actions.push_back(std::move(trace_action));
            continue;
        }
        if (outcome.status == contracts::RuleActionStatus::Skipped) {
            trace_action.disposition = "none";
            trace.actions.push_back(std::move(trace_action));
            continue;
        }
        // Failed
        const std::string policy = action.policy.empty() ? "stop" : action.policy;
        if (policy == "retry" && !dry_run && attempt < action.retries) {
            PendingRetry retry;
            retry.next_step = i;
            retry.attempt = attempt + 1;
            retry.due = now + std::max(0.0, action.backoff);
            retry.prior_ok = ok_action;
            retries_[key] = retry;
            trace.verdict = kKRetry;
            trace.retry = true;
            trace.retry_attempt = retry.attempt;
            trace.retry_delay = action.backoff;
            trace_action.disposition = "retry";
            trace.actions.push_back(std::move(trace_action));
            return ok_action;
        }
        trace_action.disposition = policy;
        trace.actions.push_back(std::move(trace_action));
        if (policy == "continue") continue;
        trace.error = "动作失败[" + std::to_string(i) + "] " + action.type + ": " + outcome.message;
        trace.verdict = kKError;
        return ok_action;
    }
    return ok_action;
}

void RuleEngine::process_rule(const contracts::RuleView& rule, const std::string& hash,
                              const contracts::Torrent& torrent, bool dry_run) {
    if (!rule.enabled) return;
    // Explicit clone: the action chain mutates a private working copy.
    contracts::Torrent live = torrent.clone();
    if (const auto latest = store_.find(hash)) live = latest->clone();
    const std::string key = rule_key_of(rule);
    const std::string retry_key = key + "|" + hash;
    const double now = now_seconds();
    RuleTrace trace;
    trace.ts = now;
    trace.date = local_date(now);
    trace.rule = key;
    trace.hash = hash;
    trace.dry_run = dry_run;

    bool prior_ok = false;
    int start_step = 0;
    int attempt = 0;
    auto retry_it = retries_.find(retry_key);
    if (retry_it != retries_.end()) {
        if (now < retry_it->second.due) {
            // 退避期内：不运行、不记 trace（下一个 tick 再看）。
            return;
        }
        start_step = retry_it->second.next_step;
        prior_ok = retry_it->second.prior_ok;
        attempt = retry_it->second.attempt;
        trace.retry = true;
        trace.retry_attempt = attempt;
    } else {
        if (rule.has_conditions || !rule.size_condition.empty()) {
            const bool matched = conditions_match(rule, live, &trace);
            bool condition_error = false;
            std::string error_message;
            for (const auto& cond : trace.conditions) {
                if (cond.error) {
                    condition_error = true;
                    error_message = cond.condition + ": " + cond.message;
                    break;
                }
            }
            if (condition_error) {
                trace.verdict = kKError;
                trace.error = error_message;
                push_trace(key, hash, std::move(trace));
                commit_state();
                return;
            }
            if (!matched) {
                trace.verdict = kKNoMatch;
                push_trace(key, hash, std::move(trace));
                commit_state();
                return;
            }
        }
        if (dedup_blocked(rule, hash, now, &trace)) {
            trace.verdict = kKDeduped;
            push_trace(key, hash, std::move(trace));
            commit_state();
            return;
        }
    }

    const bool ok_action =
        run_action_chain(rule, std::move(live), hash, dry_run, now, start_step, attempt, prior_ok, trace);
    if (trace.verdict == kKRetry) {
        if (retry_it == retries_.end()) {
            // run_action_chain 已写入 retries_
        }
        push_trace(key, hash, std::move(trace));
        commit_state();
        return;
    }
    retries_.erase(retry_key);
    if (!dry_run && ok_action) {
        const std::string exec_key = key + ":" + hash;
        const auto eit = state_.exec_history.find(exec_key);
        const bool had_prior_exec = eit != state_.exec_history.end();
        const RuleExecRecord prior_exec = had_prior_exec ? eit->second : RuleExecRecord{};
        record_execution(rule, hash, now);
        for (auto& it : batch_intents_) {
            if (it.rule_key == key && it.hash == hash) {
                it.exec_recorded = true;
                it.exec_ts = now;
                it.had_prior_exec = had_prior_exec;
                it.prior_exec = prior_exec;
            }
        }
    }
    if (trace.verdict.empty()) {
        trace.verdict = ok_action ? kKExecuted : kKNoOp;
    } else if (trace.verdict == kKError && ok_action) {
        // 前序动作已成功但后续失败：Python 口径仍记录 execution；verdict 保留 error 供诊断。
    }
    push_trace(key, hash, std::move(trace));
    commit_state();
}

int RuleEngine::process_torrent(const std::string& hash, const std::string& trigger, bool dry_run) {
    if (!config_) return 0;
    const auto found = store_.find(hash);
    if (!found) return 0;
    known_torrents_[hash] = found;
    const contracts::Torrent& torrent = *found;
    const auto keys = candidate_rules_for(torrent);
    std::set<std::string> changed_fields;
    if (trigger == "on_torrent_field_changed") {
        const auto tags_it = baseline_tags_.find(hash);
        if (tags_it != baseline_tags_.end() && tags_it->second != torrent.tags) changed_fields.insert("tags");
        const auto cat_it = baseline_category_.find(hash);
        if (cat_it != baseline_category_.end() && cat_it->second != torrent.category) changed_fields.insert("category");
        if (changed_fields.empty()) return 0;
    }
    int executed_rules = 0;
    for (const auto& key : keys) {
        const contracts::RuleView* target = nullptr;
        for (const auto& rule : config_->rules) {
            if (rule_key_of(rule) == key) {
                target = &rule;
                break;
            }
        }
        if (!target) continue;
        if (!target->enabled || target->trigger != trigger) continue;
        if (trigger == "on_torrent_field_changed" && !target->watch_fields.empty()) {
            bool watched = false;
            for (const auto& field : target->watch_fields) {
                if (changed_fields.contains(field)) {
                    watched = true;
                    break;
                }
            }
            if (!watched) continue;
        }
        bool rule_dry = dry_run;
        process_rule(*target, hash, torrent, rule_dry);
        ++executed_rules;
    }
    if (const auto refreshed = store_.find(hash)) known_torrents_[hash] = refreshed;
    commit_state();
    return executed_rules;
}

bool RuleEngine::rebuild_needed(const contracts::ConfigView& old_cfg, const contracts::ConfigView& new_cfg) {
    if (old_cfg.rules.size() != new_cfg.rules.size()) return true;
    for (std::size_t i = 0; i < old_cfg.rules.size(); ++i) {
        if (!rule_equal(old_cfg.rules[i], new_cfg.rules[i])) return true;
    }
    if (old_cfg.trackers.size() != new_cfg.trackers.size()) return true;
    for (std::size_t i = 0; i < old_cfg.trackers.size(); ++i) {
        if (!tracker_binding_equal(old_cfg.trackers[i], new_cfg.trackers[i])) return true;
    }
    return false;
}

bool RuleEngine::apply_config(std::shared_ptr<const contracts::ConfigView> new_config) {
    if (!config_ || !new_config) {
        config_ = std::move(new_config);
        rebuild_runtime();
        return true;
    }
    const bool rebuild = rebuild_needed(*config_, *new_config);
    config_ = std::move(new_config);
    if (rebuild) rebuild_runtime();
    return rebuild;
}

void RuleEngine::rebuild_runtime() {
    // L2 结构重建：运行态内存对象保留（exec_history/traces/reannounce_ts），
    // 仅丢弃任务/间隔调度与重试挂起；下一次 full_round/post 按当前配置立即补建。
    interval_due_.clear();
    retries_.clear();
    interval_queue_.clear();
    interval_task_registry_.clear();
    batch_intents_.clear();
    open_batches_.clear();
    batch_hashes_.clear();
    rebuild_pending_ = true;
    bootstrap_pending_ = true;
}

void RuleEngine::on_full_round(const contracts::FullRound& /*stage*/) {
    if (rebuild_pending_ || bootstrap_pending_) {
        interval_due_.clear();
        rebuild_pending_ = false;
        bootstrap_pending_ = false;
    }
}

void RuleEngine::on_transitions(const contracts::Transitions& stage) {
    if (!config_) return;
    for (const auto& id : stage.ids) {
        const auto found = store_.find(id);
        if (!found) continue;
        const auto known_it = known_torrents_.find(id);
        if (known_it == known_torrents_.end()) continue;  // 新增种子走 TorrentAdded 事件
        const auto base_it = baseline_state_.find(id);
        if (base_it == baseline_state_.end() || base_it->second == found->state) continue;
        process_torrent(id, "on_torrent_state_enum_changed", false);
        baseline_state_[id] = found->state;
        baseline_tags_[id] = found->tags;
        baseline_category_[id] = found->category;
        known_torrents_[id] = found;
    }
    commit_state();
}

void RuleEngine::on_events_removed(const contracts::EventsRemoved& stage) {
    if (!config_) return;
    for (const auto& name : stage.names) {
        contracts::TorrentRef snapshot;
        const auto cached = known_torrents_.find(name);
        if (cached != known_torrents_.end()) snapshot = cached->second;
        if (snapshot) {
            const auto keys = candidate_rules_for(*snapshot);
            for (const auto& key : keys) {
                for (const auto& rule : config_->rules) {
                    if (rule_key_of(rule) != key) continue;
                    if (!rule.enabled || rule.trigger != "on_torrent_deleted") continue;
                    process_rule(rule, name, *snapshot, false);
                    break;
                }
            }
        }
        cleanup_hash(name);
    }
    commit_state();
}

void RuleEngine::on_new_torrents_observed(const contracts::NewTorrentsObserved& stage) {
    for (const auto& id : stage.ids) {
        if (known_torrents_.contains(id)) continue;
        if (const auto found = store_.find(id)) baseline_torrent(id, found);
    }
}

void RuleEngine::on_events_added(const contracts::EventsAdded& /*stage*/) {
    // 同步管线的 events_added 与逐种子 torrent_added 同轮成对广播；规则只在
    // on_torrent_added 单点触发，避免重复动作。
}

void RuleEngine::on_torrent_added(const contracts::TorrentAdded& stage) {
    if (!config_) return;
    if (!known_torrents_.contains(stage.id)) {
        if (const auto found = store_.find(stage.id)) known_torrents_[stage.id] = found;
    }
    process_torrent(stage.id, "on_torrent_added", stage.dry_run);
    if (const auto refreshed = store_.find(stage.id)) {
        baseline_torrent(stage.id, refreshed);
    }
    commit_state();
}

void RuleEngine::on_removed_scan(const contracts::RemovedScan& stage) {
    for (const auto& id : stage.ids) cleanup_hash(id);
}

void RuleEngine::on_post(const contracts::Post& /*stage*/) {
    if (!config_) return;
    if (rebuild_pending_) {
        interval_due_.clear();
        rebuild_pending_ = false;
        bootstrap_pending_ = true;
    }
    const auto snapshot = store_.snapshot();
    if (!snapshot) return;
    const double now = now_seconds();
    bool dry_run = config_->dry_run_configured;
    for (auto it = snapshot->begin(); it != snapshot->end(); ++it) {
        const contracts::Torrent& torrent = *it;
        const std::string& hash = torrent.id;
        bool is_new = !known_torrents_.contains(hash);
        if (is_new) {
            baseline_torrent(hash, it.ref());
        } else {
            if (baseline_state_[hash] != torrent.state) {
                process_torrent(hash, "on_torrent_state_enum_changed", dry_run);
                if (const auto refreshed = store_.find(hash)) {
                    baseline_state_[hash] = refreshed->state;
                    baseline_tags_[hash] = refreshed->tags;
                    baseline_category_[hash] = refreshed->category;
                    known_torrents_[hash] = refreshed;
                }
            }
            const bool fields_changed = baseline_tags_[hash] != torrent.tags || baseline_category_[hash] != torrent.category;
            if (fields_changed) {
                const contracts::TorrentRef before = it.ref();
                process_torrent(hash, "on_torrent_field_changed", dry_run);
                // 若规则动作本身改了字段，则基线以动作后为准（自写不触发下一轮变化事件）。
                if (const auto refreshed = store_.find(hash)) {
                    baseline_tags_[hash] = refreshed->tags;
                    baseline_category_[hash] = refreshed->category;
                    baseline_state_[hash] = refreshed->state;
                    known_torrents_[hash] = refreshed;
                } else {
                    baseline_torrent(hash, before);
                }
            }
        }
        if (const auto refreshed = store_.find(hash)) known_torrents_[hash] = refreshed;
    }
    // interval 规则任务补登进队列（不内联执行）；到期任务由任务线 run_interval_tasks 按预算驱动。
    sync_interval_registry(*snapshot, now);
    bootstrap_pending_ = false;
    commit_state();
}

// ---------- expr 条件取值面（对齐 Python rules/expr/env.py） ----------

using ExprValue = contracts::expr::ExprValue;

const std::map<std::string, std::function<ExprValue(const contracts::Torrent&)>>& expr_tor_fields() {
    static const std::map<std::string, std::function<ExprValue(const contracts::Torrent&)>> kTable = {
        {"tor.hash", [](const auto& t) { return ExprValue::make_str(t.id); }},
        {"tor.name", [](const auto& t) { return ExprValue::make_str(t.name); }},
        {"tor.save_path", [](const auto& t) { return ExprValue::make_str(t.save_path); }},
        {"tor.content_path", [](const auto& t) { return ExprValue::make_str(t.content_path); }},
        {"tor.size", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.size)); }},
        {"tor.total_size", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.total_size)); }},
        {"tor.tags_raw", [](const auto& t) {
            std::string raw;
            for (const auto& tag : t.tags) raw += (raw.empty() ? "" : ",") + tag;
            return ExprValue::make_str(raw);
        }},
        {"tor.tags", [](const auto& t) {
            return ExprValue::make_string_list(std::vector<std::string>(t.tags.begin(), t.tags.end()));
        }},
        {"tor.category", [](const auto& t) { return ExprValue::make_str(t.category); }},
        {"tor.state", [](const auto& t) { return ExprValue::make_str(t.state); }},
        {"tor.downloaded", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.downloaded)); }},
        {"tor.uploaded", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.uploaded)); }},
        {"tor.dlspeed", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.download_speed)); }},
        {"tor.upspeed", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.upload_speed)); }},
        {"tor.seeding_time", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.seeding_time)); }},
        {"tor.ratio", [](const auto& t) { return ExprValue::make_num(t.ratio); }},
        {"tor.amount_left", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.amount_left)); }},
        {"tor.completed", [](const auto&) { return ExprValue::make_num(0.0); }},
        {"tor.progress", [](const auto& t) { return ExprValue::make_num(t.progress); }},
        {"tor.dl_limit", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.dl_limit)); }},
        {"tor.up_limit", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.up_limit)); }},
        {"tor.added_on", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.added_on)); }},
        {"tor.seq_dl", [](const auto& t) { return ExprValue::make_bool(t.seq_dl); }},
        {"tor.f_l_piece_prio", [](const auto& t) { return ExprValue::make_bool(t.f_l_piece_prio); }},
        {"tor.ratio_limit", [](const auto& t) { return ExprValue::make_num(t.ratio_limit); }},
        {"tor.seeding_time_limit", [](const auto& t) {
            return ExprValue::make_num(static_cast<double>(t.seeding_time_limit));
        }},
        {"tor.inactive_seeding_time_limit", [](const auto&) { return ExprValue::make_num(-2.0); }},
        {"tor.share_limit_action", [](const auto&) { return ExprValue::make_str("Default"); }},
        {"tor.downloaded_session", [](const auto& t) {
            return ExprValue::make_num(static_cast<double>(t.downloaded_session));
        }},
        {"tor.uploaded_session", [](const auto& t) {
            return ExprValue::make_num(static_cast<double>(t.uploaded_session));
        }},
        {"tor.eta", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.eta)); }},
        {"tor.time_active", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.time_active)); }},
        {"tor.last_activity", [](const auto& t) {
            return ExprValue::make_num(static_cast<double>(t.last_activity));
        }},
        {"tor.availability", [](const auto& t) { return ExprValue::make_num(t.availability); }},
        {"tor.num_seeds", [](const auto& t) { return ExprValue::make_num(t.num_seeds); }},
        {"tor.num_leechs", [](const auto& t) { return ExprValue::make_num(t.num_leechs); }},
        {"tor.num_complete", [](const auto& t) { return ExprValue::make_num(t.num_complete); }},
        {"tor.num_incomplete", [](const auto& t) { return ExprValue::make_num(t.num_incomplete); }},
        {"tor.tracker", [](const auto& t) { return ExprValue::make_str(t.tracker); }},
        {"tor.trackers_count", [](const auto& t) { return ExprValue::make_num(t.trackers_count); }},
        {"tor.connections_count", [](const auto& t) { return ExprValue::make_num(t.connections_count); }},
        {"tor.connections_limit", [](const auto& t) { return ExprValue::make_num(t.connections_limit); }},
        {"tor.reannounce_in", [](const auto& t) {
            return ExprValue::make_num(static_cast<double>(t.reannounce_in));
        }},
        {"tor.reannounce", [](const auto& t) { return ExprValue::make_num(static_cast<double>(t.reannounce)); }},
        {"tor.max_ratio", [](const auto& t) { return ExprValue::make_num(t.max_ratio); }},
        {"tor.max_seeding_time", [](const auto& t) {
            return ExprValue::make_num(static_cast<double>(t.max_seeding_time));
        }},
        {"tor.max_inactive_seeding_time", [](const auto& t) {
            return ExprValue::make_num(static_cast<double>(t.max_inactive_seeding_time));
        }},
        {"tor.magnet_uri", [](const auto&) { return ExprValue::make_str(""); }},
        {"tor.infohash_v1", [](const auto& t) { return ExprValue::make_str(t.hash_v1); }},
        {"tor.infohash_v2", [](const auto& t) { return ExprValue::make_str(t.hash_v2); }},
        {"tor.private", [](const auto& t) { return ExprValue::make_bool(t.is_private); }},
        {"tor.comment", [](const auto& t) { return ExprValue::make_str(t.comment); }},
        {"tor.created_by", [](const auto& t) { return ExprValue::make_str(t.created_by); }},
        {"tor.creation_date", [](const auto& t) {
            return ExprValue::make_num(static_cast<double>(t.creation_date));
        }},
        {"tor.has_metadata", [](const auto& t) { return ExprValue::make_bool(t.has_metadata); }},
        {"tor.piece_size", [](const auto& t) { return ExprValue::make_num(t.piece_size); }},
        {"tor.pieces_have", [](const auto& t) { return ExprValue::make_num(t.pieces_have); }},
        {"tor.pieces_num", [](const auto& t) { return ExprValue::make_num(t.pieces_num); }},
        {"tor.auto_tmm", [](const auto& t) { return ExprValue::make_bool(t.auto_tmm); }},
        {"tor.download_path", [](const auto& t) { return ExprValue::make_str(t.download_path); }},
        {"tor.root_path", [](const auto& t) { return ExprValue::make_str(t.root_path); }},
        {"tor.force_start", [](const auto& t) { return ExprValue::make_bool(t.force_start); }},
        {"tor.super_seeding", [](const auto& t) { return ExprValue::make_bool(t.super_seeding); }},
        {"tor.priority", [](const auto& t) { return ExprValue::make_num(t.priority); }},
        {"tor.completion_on", [](const auto& t) {
            return ExprValue::make_num(static_cast<double>(t.completion_on));
        }},
        {"tor.seen_complete", [](const auto& t) {
            return ExprValue::make_num(static_cast<double>(t.seen_complete));
        }},
        {"tor.total_wasted", [](const auto& t) {
            return ExprValue::make_num(static_cast<double>(t.total_wasted));
        }},
        {"tor.popularity", [](const auto& t) { return ExprValue::make_num(t.popularity); }},
        {"tor.has_tracker_error", [](const auto& t) { return ExprValue::make_bool(t.has_tracker_error); }},
        {"tor.has_tracker_warning", [](const auto& t) { return ExprValue::make_bool(t.has_tracker_warning); }},
        {"tor.has_other_announce_error", [](const auto& t) {
            return ExprValue::make_bool(t.has_other_announce_error);
        }},
    };
    return kTable;
}

bool RuleEngine::resolve_expr_name(const std::string& name, const contracts::Torrent& torrent,
                                   ExprValue& out, std::string& error) const {
    if (name.rfind("tor.", 0) == 0) {
        const auto& fields = expr_tor_fields();
        const auto it = fields.find(name);
        if (it != fields.end()) {
            out = it->second(torrent);
            return true;
        }
        const double now = now_seconds();
        if (name.rfind("tor.is_", 0) == 0) {
            const auto attr = name.substr(4);
            for (const auto& known : rp::state_attrs()) {
                if (attr == known) {
                    out = ExprValue::make_bool(state_flag(torrent.state, attr));
                    return true;
                }
            }
        }
        if (name == "tor.progress_pct") {
            out = ExprValue::make_num(torrent.progress * 100.0);
            return true;
        }
        if (name == "tor.tags_count") {
            out = ExprValue::make_num(static_cast<double>(torrent.tags.size()));
            return true;
        }
        if (name == "tor.age") {
            out = ExprValue::make_num(now - static_cast<double>(torrent.added_on));
            return true;
        }
        if (name == "tor.idle") {
            out = ExprValue::make_num(torrent.last_activity < 0
                                          ? std::numeric_limits<double>::infinity()
                                          : now - static_cast<double>(torrent.last_activity));
            return true;
        }
        if (name == "tor.hr_condition_met" || name == "tor.hr_local_triggered" ||
            name == "tor.hr_satisfied") {
            // Python env._hr：无 tracker_conf 或未配 HR 时恒 false（达标语义单点）。
            const auto conf = match_tracker(torrent.tracker);
            if (!conf || !conf->hr.present) {
                out = ExprValue::make_bool(false);
                return true;
            }
            const auto verdict = evaluate_local_hr(torrent, conf->hr);
            // Python record._hr_guard：排除表命中时三个 HR 取值入口全部短路为 false。
            if (verdict.excluded) {
                out = ExprValue::make_bool(false);
                return true;
            }
            const bool value = name == "tor.hr_condition_met" ? !verdict.local_satisfied
                             : name == "tor.hr_local_triggered" ? verdict.local_triggered
                                                                : verdict.local_satisfied;
            out = ExprValue::make_bool(value);
            return true;
        }
        error = "未知取值 '" + name + "'";
        return false;
    }
    if (name.rfind("tracker.", 0) == 0) {
        const auto conf = match_tracker(torrent.tracker);
        if (name == "tracker.name") {
            out = ExprValue::make_str(conf ? conf->name : std::string("Unknown"));
            return true;
        }
        if (name == "tracker.groups") {
            out = ExprValue::make_string_list(conf ? conf->groups : std::vector<std::string>{});
            return true;
        }
        if (name == "tracker.url") {
            out = ExprValue::make_str(torrent.tracker);
            return true;
        }
        if (name == "tracker.names") {
            std::vector<std::string> names;
            if (config_) {
                const std::string host = host_of(torrent.tracker);
                for (const auto& c : config_->trackers) {
                    for (const auto& raw_domain : c.domains) {
                        std::string domain = lower_ascii(trim(raw_domain));
                        if (domain.size() >= 2 && domain.front() == '[' && domain.back() == ']') {
                            domain = domain.substr(1, domain.size() - 2);
                        }
                        if (!host.empty() && !domain.empty() &&
                            (host == domain || ends_with(host, "." + domain))) {
                            names.push_back(c.name);
                            break;
                        }
                    }
                }
            }
            out = ExprValue::make_string_list(names);
            return true;
        }
        error = "未知取值 '" + name + "'";
        return false;
    }
    if (name.rfind("sys.", 0) == 0) {
        const std::tm tm = local_tm(now_seconds());
        if (name == "sys.now") {
            out = ExprValue::make_num(now_seconds());
            return true;
        }
        if (name == "sys.hour") { out = ExprValue::make_num(tm.tm_hour); return true; }
        if (name == "sys.minute") { out = ExprValue::make_num(tm.tm_min); return true; }
        if (name == "sys.time_of_day") {
            out = ExprValue::make_num(tm.tm_hour * 60 + tm.tm_min);
            return true;
        }
        if (name == "sys.dow") { out = ExprValue::make_num(tm.tm_wday == 0 ? 7 : tm.tm_wday); return true; }
        if (name == "sys.dom") { out = ExprValue::make_num(tm.tm_mday); return true; }
        if (name == "sys.torrent_count" || name == "sys.downloading_count" ||
            name == "sys.seeding_count") {
            const auto snap = store_.snapshot();
            std::size_t count = 0;
            if (snap) {
                for (const auto& rec : *snap) {
                    if (name == "sys.torrent_count" ||
                        (name == "sys.downloading_count" && state_flag(rec.state, "is_downloading")) ||
                        (name == "sys.seeding_count" && state_flag(rec.state, "is_uploading"))) {
                        ++count;
                    }
                }
            }
            out = ExprValue::make_num(static_cast<double>(count));
            return true;
        }
        error = "数据源不可用: '" + name + "' 需要流量数据源或 qB server_state, 当前 C++ 规则引擎未接入";
        return false;
    }
    error = "未知取值 '" + name + "'";
    return false;
}

bool RuleEngine::resolve_expr_call(const std::string& name, const std::vector<ExprValue>& args,
                                   ExprValue& out, std::string& error) const {
    auto require_num = [&](const ExprValue& v) -> bool {
        if (v.kind == ExprValue::Kind::Num) return true;
        error = "该函数的参数必须是数值";
        return false;
    };
    // fs.path_map 映射单点(对齐 Python infra/file_access.MappedFileAccess):
    // 空表 = Local 语义(原样直探, 恒可探测); 非空 = Mapped 语义, casefold 前缀 +
    // '/' 边界匹配 + realpath 逃逸校验, miss/逃逸返回 nullopt —— 存在性与取值
    // 调用方都报「不可判定」, 绝不降级成假值(SEC-1 口径)。
    auto map_expr_path = [this, &error](const std::string& path,
                                        std::optional<std::string>& mapped) -> bool {
        if (!config_) {  // apply_config 可置空 config_, 与同文件其它入口的空指针防御对齐
            error = "配置不可用, 路径不可判定";
            return false;
        }
        const auto& table = config_->fs.path_map;
        if (table.empty()) {
            mapped = path;
            return true;
        }
        auto norm = [](std::string p) {
            std::replace(p.begin(), p.end(), '\\', '/');
            while (p.size() > 1 && p.back() == '/') p.pop_back();
            return p;
        };
        const std::string lp = norm(path);
        for (const auto& entry : table) {
            const std::string src = norm(entry.from);
            std::string src_folded;
            src_folded.reserve(src.size());
            for (const char c : src) src_folded.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(c))));
            if (lp.size() < src_folded.size()) continue;
            bool prefix_hit = true;
            for (std::size_t i = 0; i < src_folded.size(); ++i) {
                if (std::tolower(static_cast<unsigned char>(lp[i])) !=
                    static_cast<unsigned char>(src_folded[i])) {
                    prefix_hit = false;
                    break;
                }
            }
            if (!prefix_hit) continue;
            if (lp.size() == src_folded.size()) {
                mapped = entry.to;  // 根本身命中(目录浏览首屏允许根 = save_path 本身)
                return true;
            }
            if (lp[src_folded.size()] != '/') continue;  // D:/Downloads 不得命中 D:/Downloads2
            const std::string cp = entry.to + lp.substr(src_folded.size());
            // 逃逸加固: 容器路径经 realpath 解析后必须仍落在挂载根真实路径内
            std::error_code ec;
            const auto cp_real = std::filesystem::weakly_canonical(std::filesystem::path(cp), ec);
            if (ec) continue;
            const auto root_real =
                std::filesystem::weakly_canonical(std::filesystem::path(entry.to), ec);
            if (ec) continue;
            const auto rel = cp_real.lexically_relative(root_real);
            if (rel.empty()) continue;
            // 首分量为 .. 即逃逸(挂载根之外)
            if (*rel.begin() == std::filesystem::path("..")) continue;
            mapped = cp;
            return true;
        }
        return false;  // miss(含逃逸)
    };
    auto require_mapped = [&](const std::string& path, std::string& probe) -> bool {
        std::optional<std::string> mapped;
        if (!map_expr_path(path, mapped)) {
            error = "路径不可判定(未命中 fs.path_map 映射): '" + path + "'";
            return false;
        }
        probe = *mapped;
        return true;
    };
    if (name == "freespace" || name == "disk_total" || name == "disk_used") {
        if (args[0].kind != ExprValue::Kind::Str) {
            error = "函数 '" + name + "' 的参数类型应为字符串";
            return false;
        }
        std::string probe;
        if (!require_mapped(args[0].str, probe)) return false;
        std::error_code ec;
        const auto space = std::filesystem::space(std::filesystem::path(probe), ec);
        if (ec) {
            error = "磁盘不可用: '" + args[0].str + "': " + ec.message();
            return false;
        }
        const double value = name == "freespace"   ? static_cast<double>(space.available)
                           : name == "disk_total" ? static_cast<double>(space.capacity)
                                                  : static_cast<double>(space.capacity - space.available);
        out = ExprValue::make_num(value);
        return true;
    }
    if (name == "exists") {
        if (args[0].kind != ExprValue::Kind::Str) {
            error = "函数 'exists' 的参数类型应为字符串";
            return false;
        }
        // 错误码重载：权限拒绝/非法路径返回显式求值错误，不让 filesystem_error 外泄中断整轮。
        std::string probe;
        if (!require_mapped(args[0].str, probe)) return false;
        std::error_code ec;
        const bool exists = std::filesystem::exists(std::filesystem::path(probe), ec);
        if (ec) {
            error = "路径不可判定: '" + args[0].str + "': " + ec.message();
            return false;
        }
        out = ExprValue::make_bool(exists);
        return true;
    }
    if (name == "len") {
        if (args[0].kind != ExprValue::Kind::Str && args[0].kind != ExprValue::Kind::List) {
            error = "'len' 的参数不可计长: " + std::string(args[0].type_name());
            return false;
        }
        std::size_t n = args[0].list.size();
        if (args[0].kind == ExprValue::Kind::Str) {
            // Python len(str) 按 Unicode 码点计数，而非 UTF-8 字节数。
            const auto& s = args[0].str;
            for (std::size_t i = 0; i < s.size(); ++i) {
                const auto c = static_cast<unsigned char>(s[i]);
                if ((c & 0xC0) != 0x80) ++n;
            }
        }
        out = ExprValue::make_num(static_cast<double>(n));
        return true;
    }
    if (name == "abs") {
        if (!require_num(args[0])) return false;
        out = ExprValue::make_num(std::abs(args[0].num));
        return true;
    }
    if (name == "round") {
        if (!require_num(args[0])) return false;
        out = ExprValue::make_num(std::nearbyint(args[0].num));
        return true;
    }
    if (name == "min" || name == "max") {
        if (!require_num(args[0]) || !require_num(args[1])) return false;
        out = ExprValue::make_num(name == "min" ? std::min(args[0].num, args[1].num)
                                                : std::max(args[0].num, args[1].num));
        return true;
    }
    if (name == "days" || name == "hours") {
        if (!require_num(args[0])) return false;
        out = ExprValue::make_num(args[0].num * (name == "days" ? 86400.0 : 3600.0));
        return true;
    }
    // file_count 需 qB torrents/files API；raw 需动态字段（C++ Torrent 为固定结构）。
    error = "数据源不可用: 函数 '" + name + "' 当前 C++ 规则引擎未接入";
    return false;
}

}  // namespace auto_qb::rules