#include "gtm/config.hpp"

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <regex>
#include <string_view>

#include "gtm/ip_address.hpp"
#include "gtm/pipe_protocol.hpp"
#include "gtm/units.hpp"

namespace gtm {
namespace {

constexpr std::array<std::string_view, 18> kKnownKeys{{
    "sample_interval", "flush_delta_bytes", "flush_interval_s", "notify_threshold_bytes",
    "http_host", "http_port", "lease_ttl_s", "heartbeat_interval_s", "notify_timeout_s",
    "sample_rate_warn_bps", "adapter_include", "adapter_exclude", "autostart",
    "lan_prefixes", "not_lan_prefixes", "on_link_as_lan", "on_link_min_prefix_v4",
    "on_link_min_prefix_v6",
}};

std::string quote(const nlohmann::json& value) {
    return value.is_string() ? value.get<std::string>() : value.dump();
}

std::string type_name(const nlohmann::json& value) {
    if (value.is_null()) return "null";
    if (value.is_boolean()) return "bool";
    if (value.is_number_integer() || value.is_number_unsigned()) return "int";
    if (value.is_number_float()) return "float";
    if (value.is_string()) return "str";
    if (value.is_array()) return "array";
    if (value.is_object()) return "object";
    return "unknown";
}

bool check_duration(const nlohmann::json& value, const std::string& key,
                    double& out, std::vector<std::string>& errors) {
    if (value.is_boolean()) {
        errors.push_back(key + ": 期望时间串 (如 30S / 5M), 收到布尔 " + quote(value));
        return false;
    }
    if (!value.is_string() && !value.is_number()) {
        errors.push_back(key + ": 期望时间串, 收到 " + type_name(value) + " " + quote(value));
        return false;
    }
    const auto parsed = value.is_number() ? units::parse_duration(value.dump())
                                          : units::parse_duration(value.get_ref<const std::string&>());
    if (!parsed.has_value() || !std::isfinite(*parsed) || *parsed <= 0.0) {
        errors.push_back(key + ": 期望正数时间串 (>0, 如 5S / 30S), 收到 " + quote(value));
        return false;
    }
    out = *parsed;
    return true;
}

bool check_size(const nlohmann::json& value, const std::string& key,
                std::uint64_t& out, std::vector<std::string>& errors) {
    if (value.is_boolean()) {
        errors.push_back(key + ": 期望大小串 (如 1MiB), 收到布尔 " + quote(value));
        return false;
    }
    if (!value.is_string() && !value.is_number()) {
        errors.push_back(key + ": 期望大小串, 收到 " + type_name(value) + " " + quote(value));
        return false;
    }
    const auto parsed = value.is_number() ? units::parse_size(value.dump())
                                          : units::parse_size(value.get_ref<const std::string&>());
    if (!parsed.has_value() || *parsed == 0) {
        errors.push_back(key + ": 期望正数大小串 (>0, 二进制单位 B/KiB/MiB/GiB/TiB), 收到 " + quote(value));
        return false;
    }
    out = *parsed;
    return true;
}

bool check_speed(const nlohmann::json& value, const std::string& key,
                 std::uint64_t& out, std::vector<std::string>& errors) {
    if (!value.is_string()) {
        errors.push_back(key + ": 速率须为复合串 (如 1GiB/s), 收到 " + type_name(value) + " " + quote(value));
        return false;
    }
    const auto parsed = units::parse_speed(value.get_ref<const std::string&>());
    if (!parsed.has_value() || *parsed == 0) {
        errors.push_back(key + ": 期望正数速率串 (如 1GiB/s), 收到 " + quote(value));
        return false;
    }
    out = *parsed;
    return true;
}

bool check_int(const nlohmann::json& value, const std::string& key,
               int low, int high, int& out, std::vector<std::string>& errors) {
    if (value.is_boolean() || !value.is_number_integer() || value.is_number_float()) {
        errors.push_back(key + ": 期望整数, 收到 " + type_name(value) + " " + quote(value));
        return false;
    }
    const auto v = value.get<std::int64_t>();
    if (v < low || v > high) {
        errors.push_back(key + ": 期望区间 [" + std::to_string(low) + "," + std::to_string(high) +
                         "], 收到 " + std::to_string(v));
        return false;
    }
    out = static_cast<int>(v);
    return true;
}

bool check_bool(const nlohmann::json& value, const std::string& key,
                bool& out, std::vector<std::string>& errors) {
    if (!value.is_boolean()) {
        errors.push_back(key + ": 期望布尔 true/false, 收到 " + type_name(value) + " " + quote(value));
        return false;
    }
    out = value.get<bool>();
    return true;
}

bool is_supported_adapter_regex_impl(const std::string_view pattern) {
    if (pattern.empty() || pattern.size() > 96) {
        return false;
    }
    try {
        const std::regex compiled{std::string(pattern)};
        (void)compiled;
    } catch (const std::regex_error&) {
        return false;
    }
    // 线性扫描: 限量化符总数/重复上界, 并拒绝任何嵌套量词(如 (a+)+、(a*){2})。
    std::vector<bool> group_has_quant;
    bool after_group_close = false;
    bool closed_group_quantified = false;
    int quantifiers = 0;
    for (std::size_t i = 0; i < pattern.size(); ++i) {
        const char ch = pattern[i];
        if (ch == '\\') {
            if (i + 1 >= pattern.size()) return false;
            ++i;
            after_group_close = false;
            continue;
        }
        if (ch == '[') {
            ++i;
            bool closed = false;
            while (i < pattern.size()) {
                if (pattern[i] == '\\') {
                    ++i;
                    if (i >= pattern.size()) return false;
                    ++i;
                    continue;
                }
                if (pattern[i] == ']') {
                    closed = true;
                    ++i;
                    break;
                }
                ++i;
            }
            if (!closed) return false;
            --i;
            after_group_close = false;
            continue;
        }
        if (ch == '(') {
            if (i + 1 < pattern.size() && pattern[i + 1] == '?') {
                return false;  // 拒绝环视等复杂断言
            }
            group_has_quant.push_back(false);
            after_group_close = false;
            continue;
        }
        if (ch == ')') {
            if (group_has_quant.empty()) return false;
            const bool inner = group_has_quant.back();
            group_has_quant.pop_back();
            if (!group_has_quant.empty() && inner) {
                group_has_quant.back() = true;
            }
            after_group_close = true;
            closed_group_quantified = inner;
            continue;
        }
        bool is_quantifier = false;
        if (ch == '*' || ch == '+' || ch == '?') {
            is_quantifier = true;
        } else if (ch == '{') {
            std::size_t j = i + 1;
            std::size_t low = 0;
            bool has_digit = false;
            while (j < pattern.size() && pattern[j] >= '0' && pattern[j] <= '9') {
                low = low * 10 + static_cast<std::size_t>(pattern[j] - '0');
                if (low > 16) return false;
                has_digit = true;
                ++j;
            }
            if (!has_digit) return false;
            std::size_t high = low;
            if (j < pattern.size() && pattern[j] == ',') {
                ++j;
                high = 0;
                bool has_high = false;
                while (j < pattern.size() && pattern[j] >= '0' && pattern[j] <= '9') {
                    high = high * 10 + static_cast<std::size_t>(pattern[j] - '0');
                    if (high > 16) return false;
                    has_high = true;
                    ++j;
                }
                if (!has_high) return false;
            }
            if (j >= pattern.size() || pattern[j] != '}' || high < low) {
                return false;
            }
            i = j;
            is_quantifier = true;
        }
        if (is_quantifier) {
            if (++quantifiers > 4) {
                return false;
            }
            if (after_group_close && closed_group_quantified) {
                return false;  // 嵌套量词: 对已含量词子表达式的分组再量化
            }
            if (!group_has_quant.empty()) {
                group_has_quant.back() = true;
            }
        }
        after_group_close = false;
    }
    return group_has_quant.empty();
}

bool check_string_list(const nlohmann::json& value, const std::string& key,
                       bool as_regex, std::vector<std::string>& out,
                       std::vector<std::string>& errors) {
    if (!value.is_array()) {
        errors.push_back(key + ": 期望字符串数组, 收到 " + type_name(value) + " " + quote(value));
        return false;
    }
    bool valid = true;
    std::vector<std::string> cleaned;
    for (const auto& item : value) {
        if (!item.is_string()) {
            errors.push_back(key + ": 数组元素必须是字符串, 收到 " + type_name(item) + " " + quote(item));
            valid = false;
            continue;
        }
        const auto& text = item.get_ref<const std::string&>();
        if (text.empty()) {
            continue;
        }
        if (as_regex) {
            if (!is_supported_adapter_regex_impl(text)) {
                errors.push_back(key + ": 非法正则或超出线性安全子集 " + text);
                valid = false;
                continue;
            }
        } else if (!is_valid_cidr(text)) {
            errors.push_back(key + ": 非法 CIDR " + text);
            valid = false;
            continue;
        }
        cleaned.push_back(text);
    }
    if (cleaned.size() > kMaxCidrEntries) {
        errors.push_back(key + ": 条目数超过上限 " + std::to_string(kMaxCidrEntries));
        valid = false;
    }
    if (valid) {
        out = std::move(cleaned);
    }
    return valid;
}

}  // namespace

bool is_supported_adapter_regex(std::string_view pattern) {
    return is_supported_adapter_regex_impl(pattern);
}

bool is_loopback_host(std::string_view host) noexcept {
    if (host.empty()) {
        return false;
    }
    std::string lower;
    lower.reserve(host.size());
    for (const char ch : host) {
        lower.push_back(static_cast<char>(std::tolower(static_cast<unsigned char>(ch))));
    }
    if (lower == "localhost") {
        return true;
    }
    const auto cidr = parse_cidr(lower);
    if (!cidr.has_value()) {
        return false;
    }
    return cidr->network.is_loopback();
}

ConfigValidation validate_config(const nlohmann::json& payload) {
    ConfigValidation result;
    if (!payload.is_object()) {
        result.errors.push_back("配置载荷必须是 JSON 对象");
        return result;
    }
    for (auto it = payload.begin(); it != payload.end(); ++it) {
        const auto found = std::find(kKnownKeys.begin(), kKnownKeys.end(), std::string_view(it.key()));
        if (found == kKnownKeys.end()) {
            result.errors.push_back("未知配置键: " + it.key());
        }
    }
    Config cfg;
    for (const auto& [key, value] : payload.items()) {
        if (key == "sample_interval") {
            check_duration(value, key, cfg.sample_interval, result.errors);
        } else if (key == "flush_interval_s") {
            check_duration(value, key, cfg.flush_interval_s, result.errors);
        } else if (key == "lease_ttl_s") {
            check_duration(value, key, cfg.lease_ttl_s, result.errors);
        } else if (key == "heartbeat_interval_s") {
            check_duration(value, key, cfg.heartbeat_interval_s, result.errors);
        } else if (key == "notify_timeout_s") {
            check_duration(value, key, cfg.notify_timeout_s, result.errors);
        } else if (key == "flush_delta_bytes") {
            check_size(value, key, cfg.flush_delta_bytes, result.errors);
        } else if (key == "notify_threshold_bytes") {
            check_size(value, key, cfg.notify_threshold_bytes, result.errors);
        } else if (key == "sample_rate_warn_bps") {
            check_speed(value, key, cfg.sample_rate_warn_bps, result.errors);
        } else if (key == "http_port") {
            check_int(value, key, 0, 65535, cfg.http_port, result.errors);
        } else if (key == "on_link_min_prefix_v4") {
            check_int(value, key, 0, 32, cfg.on_link_min_prefix_v4, result.errors);
        } else if (key == "on_link_min_prefix_v6") {
            check_int(value, key, 0, 128, cfg.on_link_min_prefix_v6, result.errors);
        } else if (key == "http_host") {
            if (!value.is_string()) {
                result.errors.push_back(key + ": 期望非空字符串, 收到 " + type_name(value));
            } else {
                std::string host = value.get<std::string>();
                const auto trimmed = host.find_first_not_of(" \t\r\n");
                if (trimmed != std::string::npos) {
                    const auto end = host.find_last_not_of(" \t\r\n");
                    host = host.substr(trimmed, end - trimmed + 1);
                }
                if (!is_loopback_host(host)) {
                    result.errors.push_back(key + ": 控制面强制绑定回环地址 (127.0.0.0/8 或 ::1), 收到 " + quote(value));
                } else {
                    cfg.http_host = host;
                }
            }
        } else if (key == "adapter_include") {
            check_string_list(value, key, true, cfg.adapter_include, result.errors);
        } else if (key == "adapter_exclude") {
            check_string_list(value, key, true, cfg.adapter_exclude, result.errors);
        } else if (key == "lan_prefixes") {
            check_string_list(value, key, false, cfg.lan_prefixes, result.errors);
        } else if (key == "not_lan_prefixes") {
            check_string_list(value, key, false, cfg.not_lan_prefixes, result.errors);
        } else if (key == "autostart") {
            check_bool(value, key, cfg.autostart, result.errors);
        } else if (key == "on_link_as_lan") {
            check_bool(value, key, cfg.on_link_as_lan, result.errors);
        }
    }
    result.ok = result.errors.empty();
    if (result.ok) {
        result.config = std::move(cfg);
    }
    return result;
}

nlohmann::json config_to_json(const Config& config) {
    nlohmann::json payload;
    payload["sample_interval"] = units::format_duration(config.sample_interval);
    payload["flush_delta_bytes"] = units::format_size(config.flush_delta_bytes);
    payload["flush_interval_s"] = units::format_duration(config.flush_interval_s);
    payload["notify_threshold_bytes"] = units::format_size(config.notify_threshold_bytes);
    payload["http_host"] = config.http_host;
    payload["http_port"] = config.http_port;
    payload["lease_ttl_s"] = units::format_duration(config.lease_ttl_s);
    payload["heartbeat_interval_s"] = units::format_duration(config.heartbeat_interval_s);
    payload["notify_timeout_s"] = units::format_duration(config.notify_timeout_s);
    payload["sample_rate_warn_bps"] = units::format_speed(config.sample_rate_warn_bps);
    payload["adapter_include"] = config.adapter_include;
    payload["adapter_exclude"] = config.adapter_exclude;
    payload["autostart"] = config.autostart;
    payload["lan_prefixes"] = config.lan_prefixes;
    payload["not_lan_prefixes"] = config.not_lan_prefixes;
    payload["on_link_as_lan"] = config.on_link_as_lan;
    payload["on_link_min_prefix_v4"] = config.on_link_min_prefix_v4;
    payload["on_link_min_prefix_v6"] = config.on_link_min_prefix_v6;
    return payload;
}

}  // namespace gtm
