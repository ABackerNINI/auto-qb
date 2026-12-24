#include "auto_qb/rules/rule_engine.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <stdexcept>

namespace auto_qb::rules {

namespace {

std::string trim(const std::string& input) {
    std::size_t begin = 0;
    std::size_t end = input.size();
    while (begin < end && std::isspace(static_cast<unsigned char>(input[begin]))) ++begin;
    while (end > begin && std::isspace(static_cast<unsigned char>(input[end - 1]))) --end;
    return input.substr(begin, end - begin);
}

}  // namespace

RuleEngine::RuleEngine(std::shared_ptr<const contracts::ConfigView> config, contracts::TorrentReadModel& store,
                       contracts::WriteActionsPort& writes)
    : config_(std::move(config)), store_(store), writes_(writes) {}

bool RuleEngine::matches_size(const std::string& condition, std::int64_t size) {
    const std::string s = trim(condition);
    if (s.empty()) return true;
    std::size_t op_len = 0;
    for (const auto* op : {">=", "<=", "==", "!=", ">", "<"}) {
        const std::string candidate(op);
        if (s.rfind(candidate, 0) == 0) {
            op_len = candidate.size();
            break;
        }
    }
    if (op_len == 0) return false;
    const std::string op = s.substr(0, op_len);
    const std::string number = trim(s.substr(op_len));
    if (number.empty()) return false;

    std::size_t idx = 0;
    double number_value = 0.0;
    try {
        number_value = std::stod(number, &idx);
    } catch (...) {
        return false;
    }
    if (idx == 0) return false;
    const std::string suffix = trim(number.substr(idx));
    double multiplier = 1.0;
    if (suffix.empty()) {
        multiplier = 1.0;
    } else {
        std::string up = suffix;
        std::transform(up.begin(), up.end(), up.begin(),
                       [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
        if (up == "KIB") multiplier = 1024.0;
        else if (up == "MIB") multiplier = std::pow(1024.0, 2);
        else if (up == "GIB") multiplier = std::pow(1024.0, 3);
        else if (up == "TIB") multiplier = std::pow(1024.0, 4);
        else return false;
    }
    const double value = number_value * multiplier;
    if (!std::isfinite(value)) return false;
    if (op == ">=") return static_cast<double>(size) >= value;
    if (op == "<=") return static_cast<double>(size) <= value;
    if (op == ">") return static_cast<double>(size) > value;
    if (op == "<") return static_cast<double>(size) < value;
    if (op == "==") return static_cast<double>(size) == value;
    return static_cast<double>(size) != value;
}

bool RuleEngine::matches_assignment(const std::string& expression, std::int64_t size) {
    return matches_size(expression, size);
}

void RuleEngine::on_torrent_added(const contracts::TorrentAdded& stage) {
    auto torrent = store_.find(stage.id);
    if (!torrent) return;
    const auto now = now_fn_ ? now_fn_() : Clock::now();
    for (const auto& rule : config_->rules) {
        // Stage-driven engine: only on_torrent_added rules run per added torrent.
        if (!rule.enabled || rule.trigger != "on_torrent_added") continue;
        if (!rule.size_condition.empty() && !matches_assignment(rule.size_condition, torrent->size)) continue;

        const std::string rule_key = rule.group + "." + rule.name;
        const bool per_state = rule.execute_once == "per_state";
        const bool once = rule.execute_once == "once";
        const std::string state_key = per_state ? rule_key + "|" + stage.id : rule_key;
        if ((once || per_state) && executed_.contains(state_key)) continue;
        if (rule.cooldown > 0.0) {
            const auto last = last_run_.find(state_key);
            if (last != last_run_.end() &&
                std::chrono::duration<double>(now - last->second).count() < rule.cooldown) {
                continue;
            }
        }

        bool changed = false;
        bool failed = false;
        for (const auto& action : rule.actions) {
            if (action.type != "add_tags" || action.tags.empty()) continue;
            bool missing = false;
            for (const auto& tag : action.tags) {
                if (!torrent->tags.contains(tag)) missing = true;
            }
            if (!missing) continue;
            const auto receipt = writes_.add_tags({stage.id}, action.tags, stage.dry_run);
            if (!receipt.ok()) {
                // Failed write must not count, update memory tags, or run follow-up actions.
                failed = true;
                break;
            }
            if (!stage.dry_run) {
                ++applied_actions_;
                changed = true;
                for (const auto& tag : action.tags) torrent->tags.insert(tag);
            }
        }
        if (changed && !failed) {
            executed_.insert(state_key);
            last_run_[state_key] = now;
        }
    }
}

}  // namespace auto_qb::rules