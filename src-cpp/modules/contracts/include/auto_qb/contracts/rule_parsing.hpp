#pragma once

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstddef>
#include <memory>
#include <mutex>
#include <regex>
#include <string>
#include <unordered_map>
#include <vector>

// Shared rule parsing/matching primitives used by config validation and the
// rule engine so both sides agree on expression, state and regex semantics.
namespace auto_qb::contracts::rule_parsing {

constexpr std::size_t kMaxRegexTargetBytes = 16 * 1024;

inline std::string trim_copy(const std::string& input) {
    std::size_t begin = 0;
    std::size_t end = input.size();
    while (begin < end && std::isspace(static_cast<unsigned char>(input[begin]))) ++begin;
    while (end > begin && std::isspace(static_cast<unsigned char>(input[end - 1]))) --end;
    return input.substr(begin, end - begin);
}

inline std::string lower_copy(std::string value) {
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return value;
}

inline std::string upper_copy(std::string value) {
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
    return value;
}

inline bool parse_bool_text(const std::string& raw, bool& out) {
    const std::string s = lower_copy(trim_copy(raw));
    if (s == "true" || s == "1" || s == "yes" || s == "on" || s == "y" || s == "t") {
        out = true;
        return true;
    }
    if (s == "false" || s == "0" || s == "no" || s == "off" || s == "n" || s == "f") {
        out = false;
        return true;
    }
    return false;
}

inline bool parse_number_unit(const std::string& raw, bool speed, double& out) {
    std::string s = trim_copy(raw);
    if (s.empty()) return false;
    if (speed) {
        const auto slash = s.find('/');
        if (slash != std::string::npos) s = s.substr(0, slash);
    }
    std::size_t idx = 0;
    double number = 0.0;
    try {
        number = std::stod(s, &idx);
    } catch (...) {
        return false;
    }
    if (idx == 0 || !std::isfinite(number)) return false;
    const std::string suffix = upper_copy(trim_copy(s.substr(idx)));
    double multiplier = 1.0;
    if (suffix.empty() || suffix == "B") {
        multiplier = 1.0;
    } else if (suffix == "K" || suffix == "KIB" || suffix == "KB") {
        multiplier = 1024.0;
    } else if (suffix == "M" || suffix == "MIB" || suffix == "MB") {
        multiplier = std::pow(1024.0, 2);
    } else if (suffix == "G" || suffix == "GIB" || suffix == "GB") {
        multiplier = std::pow(1024.0, 3);
    } else if (suffix == "T" || suffix == "TIB" || suffix == "TB") {
        multiplier = std::pow(1024.0, 4);
    } else if (suffix == "P" || suffix == "PIB" || suffix == "PB") {
        multiplier = std::pow(1024.0, 5);
    } else {
        return false;
    }
    out = number * multiplier;
    return std::isfinite(out);
}

inline bool parse_compare_expr(const std::string& input, std::string& op, std::string& rhs) {
    const std::string s = trim_copy(input);
    if (s.empty()) return false;
    for (const auto* candidate : {">=", "<=", "==", "!=", ">", "<"}) {
        const std::string c(candidate);
        if (s.rfind(c, 0) == 0) {
            op = c;
            rhs = trim_copy(s.substr(c.size()));
            return !rhs.empty();
        }
    }
    if (s[0] == '=') {
        op = "==";
        rhs = trim_copy(s.substr(1));
        return !rhs.empty();
    }
    op = "==";
    rhs = s;
    return true;
}

enum class ValueKind { Plain, Size, Speed, Time };

inline bool parse_rhs_value(const std::string& raw, ValueKind kind, double& value) {
    switch (kind) {
        case ValueKind::Plain: {
            std::string s = trim_copy(raw);
            if (s.empty()) return false;
            std::size_t idx = 0;
            try {
                value = std::stod(s, &idx);
            } catch (...) {
                return false;
            }
            return idx > 0 && idx == s.size() && std::isfinite(value);
        }
        case ValueKind::Size: return parse_number_unit(raw, false, value);
        case ValueKind::Speed: return parse_number_unit(raw, true, value);
        case ValueKind::Time: {
            std::string s = lower_copy(trim_copy(raw));
            if (s.empty()) return false;
            double total = 0.0;
            std::size_t pos = 0;
            bool any = false;
            while (pos < s.size()) {
                std::size_t end = pos;
                while (end < s.size() && (std::isdigit(static_cast<unsigned char>(s[end])) || s[end] == '.')) ++end;
                if (end == pos) return false;
                double number = 0.0;
                try {
                    number = std::stod(s.substr(pos, end - pos));
                } catch (...) {
                    return false;
                }
                if (end < s.size()) {
                    const char unit = s[end];
                    double mult = 1.0;
                    if (unit == 's') mult = 1.0;
                    else if (unit == 'm') mult = 60.0;
                    else if (unit == 'h') mult = 3600.0;
                    else if (unit == 'd') mult = 86400.0;
                    else if (unit == 'w') mult = 604800.0;
                    else return false;
                    total += number * mult;
                    ++end;
                } else {
                    total += number;
                }
                any = true;
                pos = end;
            }
            if (!any) return false;
            value = total;
            return true;
        }
    }
    return false;
}

inline bool compare_values(const std::string& op, double lhs, double rhs) {
    if (op == ">=") return lhs >= rhs;
    if (op == "<=") return lhs <= rhs;
    if (op == ">") return lhs > rhs;
    if (op == "<") return lhs < rhs;
    if (op == "==") return lhs == rhs;
    if (op == "!=") return lhs != rhs;
    return false;
}

inline bool eval_compare_expr(const std::string& expr, double lhs, ValueKind kind, bool& valid) {
    valid = false;
    std::string op;
    std::string rhs;
    if (!parse_compare_expr(expr, op, rhs)) return false;
    double value = 0.0;
    if (!parse_rhs_value(rhs, kind, value)) return false;
    valid = true;
    return compare_values(op, lhs, value);
}

inline double parse_time_seconds(const std::string& raw) {
    double value = 0.0;
    if (!parse_rhs_value(raw, ValueKind::Time, value)) return -1.0;
    return value;
}

inline double parse_size_bytes(const std::string& raw) {
    double value = 0.0;
    if (!parse_number_unit(raw, false, value)) return -1.0;
    return value;
}

inline double parse_speed_bytes(const std::string& raw) {
    double value = 0.0;
    if (!parse_number_unit(raw, true, value)) return -1.0;
    return value;
}

inline bool parse_int_range(const std::string& raw, int min_value, int max_value, int& lo, int& hi) {
    const std::string s = trim_copy(raw);
    if (s.empty() || s == "*") {
        lo = min_value;
        hi = max_value;
        return true;
    }
    const auto dash = s.find('-');
    try {
        if (dash == std::string::npos) {
            std::size_t idx = 0;
            const int value = std::stoi(s, &idx);
            if (idx != s.size() || value < min_value || value > max_value) return false;
            lo = hi = value;
            return true;
        }
        const std::string left = trim_copy(s.substr(0, dash));
        const std::string right = trim_copy(s.substr(dash + 1));
        std::size_t li = 0, ri = 0;
        const int a = std::stoi(left, &li);
        const int b = std::stoi(right, &ri);
        if (li != left.size() || ri != right.size() || a < min_value || b > max_value || a > b) return false;
        lo = a;
        hi = b;
        return true;
    } catch (...) {
        return false;
    }
}

inline bool parse_clock_minutes(const std::string& raw, int& minutes) {
    const std::string s = trim_copy(raw);
    const auto colon = s.find(':');
    if (colon == std::string::npos) return false;
    const std::string left = trim_copy(s.substr(0, colon));
    const std::string right = trim_copy(s.substr(colon + 1));
    if (left.empty() || right.empty()) return false;
    try {
        std::size_t li = 0, ri = 0;
        const int hour = std::stoi(left, &li);
        const int minute = std::stoi(right, &ri);
        if (li != left.size() || ri != right.size() || hour < 0 || hour > 23 || minute < 0 || minute > 59) return false;
        minutes = hour * 60 + minute;
        return true;
    } catch (...) {
        return false;
    }
}

inline const std::vector<std::string>& state_attrs() {
    static const std::vector<std::string> kAttrs = {"is_downloading", "is_uploading", "is_complete", "is_checking",
                                                    "is_stopped", "is_paused", "is_errored"};
    return kAttrs;
}

inline bool is_known_state_attr(const std::string& attr) {
    for (const auto& known : state_attrs()) {
        if (attr == known) return true;
    }
    return false;
}

// Returns false and sets bad_token when a group is empty or contains an empty
// / unknown token. Empty group list itself is valid (matches nothing).
inline bool validate_state_groups(const std::vector<std::string>& groups, std::string& bad_token) {
    for (const auto& raw_group : groups) {
        const std::string group = trim_copy(raw_group);
        if (group.empty()) {
            bad_token.clear();
            return false;
        }
        std::size_t pos = 0;
        while (pos <= group.size()) {
            const std::size_t amp = group.find('&', pos);
            const std::string token = trim_copy(group.substr(pos, amp == std::string::npos ? std::string::npos : amp - pos));
            if (token.empty() || !is_known_state_attr(token)) {
                bad_token = token;
                return false;
            }
            if (amp == std::string::npos) break;
            pos = amp + 1;
        }
    }
    return true;
}

// Translate the common Python re constructs that std::regex ECMAScript does
// not understand. Unsupported constructs return false with an explicit reason
// so validation can report a compatibility error instead of a generic parse error.
inline bool translate_python_regex(const std::string& core, std::string& out, std::string& unsupported,
                                   bool& inline_ignore_case) {
    inline_ignore_case = false;
    std::unordered_map<std::string, int> named_groups;
    int group_count = 0;
    bool in_class = false;
    out.clear();
    out.reserve(core.size() + 8);
    for (std::size_t i = 0; i < core.size();) {
        const char ch = core[i];
        if (ch == '\\') {
            if (i + 1 < core.size()) {
                const char next = core[i + 1];
                if (next == 'A') {
                    out.push_back('^');
                    i += 2;
                    continue;
                }
                if (next == 'Z') {
                    out.push_back('$');
                    i += 2;
                    continue;
                }
                out.push_back(ch);
                out.push_back(next);
                i += 2;
                continue;
            }
            out.push_back(ch);
            ++i;
            continue;
        }
        if (in_class) {
            out.push_back(ch);
            if (ch == ']') in_class = false;
            ++i;
            continue;
        }
        if (ch == '[') {
            in_class = true;
            out.push_back(ch);
            ++i;
            continue;
        }
        if (ch == '(') {
            if (i + 2 < core.size() && core[i + 1] == '?') {
                const std::string tail = core.substr(i);
                if (tail.rfind("(?P<", 0) == 0) {
                    const auto close = core.find('>', i + 4);
                    if (close == std::string::npos) {
                        unsupported = "命名组 (?P<name>...) 缺少 '>'";
                        return false;
                    }
                    const std::string name = core.substr(i + 4, close - (i + 4));
                    if (name.empty()) {
                        unsupported = "命名组 (?P<name>...) 缺少组名";
                        return false;
                    }
                    ++group_count;
                    named_groups[name] = group_count;
                    // ECMAScript std::regex has no named capture; keep it as a plain group.
                    out.push_back('(');
                    i = close + 1;
                    continue;
                }
                if (tail.rfind("(?P=", 0) == 0) {
                    const auto close = core.find(')', i + 4);
                    if (close == std::string::npos) {
                        unsupported = "命名反向引用 (?P=name) 缺少 ')'";
                        return false;
                    }
                    const std::string name = core.substr(i + 4, close - (i + 4));
                    const auto it = named_groups.find(name);
                    if (it == named_groups.end()) {
                        unsupported = "命名反向引用 (?P=" + name + ") 引用了未定义或后置的命名组";
                        return false;
                    }
                    out.push_back('\\');
                    out += std::to_string(it->second);
                    i = close + 1;
                    continue;
                }
                if (tail.rfind("(?<=", 0) == 0 || tail.rfind("(?<!", 0) == 0) {
                    unsupported = "后行断言 (?<=...) / (?<!...)";
                    return false;
                }
                if (tail.rfind("(?>", 0) == 0) {
                    unsupported = "原子组 (?>...)";
                    return false;
                }
                if (tail.rfind("(?", 0) == 0) {
                    // Global or scoped inline flags, e.g. (?i), (?iu), (?i:...).
                    std::size_t j = i + 2;
                    std::string flags;
                    while (j < core.size() && std::isalpha(static_cast<unsigned char>(core[j]))) {
                        flags.push_back(core[j]);
                        ++j;
                    }
                    if (!flags.empty() && j < core.size() && (core[j] == ')' || core[j] == ':')) {
                        const bool scoped = core[j] == ':';
                        bool bad = false;
                        for (char f : flags) {
                            if (f == 'i') {
                                if (scoped) bad = true;
                                else inline_ignore_case = true;
                            } else if (f == 'a' || f == 'u' || f == 'L') {
                                // ASCII/Unicode/locale modes have no ECMAScript equivalent; matching is unchanged.
                            } else if (f == 's' || f == 'm' || f == 'x') {
                                bad = true;
                            } else {
                                bad = true;
                            }
                        }
                        if (bad) {
                            unsupported = scoped ? "作用域内联标志 (?i:...)"
                                                 : "内联标志组合 (?m)/(?s)/(?x)";
                            return false;
                        }
                        if (scoped) out += "(?:";
                        i = j + 1;
                        continue;
                    }
                }
                // Ordinary non-capturing group / lookahead supported by ECMAScript.
                out.push_back(ch);
                out.push_back('?');
                ++i;
                i += 1;
                continue;
            }
            ++group_count;
            out.push_back(ch);
            ++i;
            continue;
        }
        out.push_back(ch);
        ++i;
    }
    return true;
}

struct CachedRegex {
    std::shared_ptr<std::regex> compiled;
    std::string error;
};

inline std::shared_ptr<std::regex> compiled_regex(const std::string& core, bool ignore_case, std::string* error,
                                                  std::string* cached_error) {
    static std::mutex mutex;
    static std::unordered_map<std::string, CachedRegex> cache;
    const std::string key = (ignore_case ? "i:" : "s:") + core;
    {
        std::lock_guard<std::mutex> lock(mutex);
        const auto it = cache.find(key);
        if (it != cache.end()) {
            if (error) *error = it->second.error;
            if (cached_error) *cached_error = it->second.error;
            return it->second.compiled;
        }
    }
    std::string compile_error;
    std::shared_ptr<std::regex> compiled;
    std::string translated;
    std::string unsupported;
    bool inline_ignore_case = false;
    if (!translate_python_regex(core, translated, unsupported, inline_ignore_case)) {
        compile_error = "C++ 正则引擎不支持: " + unsupported;
    } else {
        try {
            std::regex::flag_type flags = std::regex::ECMAScript;
            if (ignore_case || inline_ignore_case) flags |= std::regex::icase;
            compiled = std::make_shared<std::regex>(translated, flags);
        } catch (const std::regex_error& e) {
            compile_error = e.what();
        } catch (const std::exception& e) {
            compile_error = e.what();
        }
    }
    CachedRegex entry{compiled, compile_error};
    {
        std::lock_guard<std::mutex> lock(mutex);
        auto [it, inserted] = cache.emplace(key, entry);
        if (!inserted) {
            if (error) *error = it->second.error;
            if (cached_error) *cached_error = it->second.error;
            return it->second.compiled;
        }
    }
    if (error) *error = compile_error;
    if (cached_error) *cached_error = compile_error;
    return compiled;
}

// Splits a rule pattern into (regex core, ignore_case, is_regex).
inline bool split_pattern(const std::string& raw, std::string& core, bool& ignore_case, bool& is_regex) {
    std::string pattern = raw;
    ignore_case = false;
    if (pattern.size() >= 12 && pattern.compare(pattern.size() - 12, 12, ":ignore_case") == 0) {
        ignore_case = true;
        pattern.erase(pattern.size() - 12);
    }
    is_regex = pattern.rfind("regex:", 0) == 0;
    core = is_regex ? pattern.substr(6) : pattern;
    return true;
}

inline bool validate_regex_pattern(const std::string& raw_pattern, std::string* error) {
    std::string core;
    bool ignore_case = false;
    bool is_regex = false;
    split_pattern(raw_pattern, core, ignore_case, is_regex);
    if (!is_regex) return true;
    std::string compile_error;
    const auto compiled = compiled_regex(core, ignore_case, &compile_error, nullptr);
    if (!compiled) {
        if (error) *error = compile_error.empty() ? "invalid regex" : compile_error;
        return false;
    }
    return true;
}

inline bool regex_search_cached(const std::string& core, bool ignore_case, const std::string& target) {
    if (target.size() > kMaxRegexTargetBytes) return false;
    const auto compiled = compiled_regex(core, ignore_case, nullptr, nullptr);
    if (!compiled) return false;
    try {
        return std::regex_search(target, *compiled);
    } catch (...) {
        return false;
    }
}

}  // namespace auto_qb::contracts::rule_parsing