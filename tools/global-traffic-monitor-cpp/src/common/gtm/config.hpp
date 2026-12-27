// 配置模型与全量聚合校验(黄金法则 4): 键名与默认值沿用 GTM, 新增 5 个内网判定键。
// 盘上与控制面只留复合串("5S"/"1MiB"/"1GiB/s"), 内存留物理量; 纯逻辑, 不含 Windows 头。
#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <vector>

#include <nlohmann/json.hpp>

namespace gtm {

struct Config {
    double sample_interval = 5.0;
    std::uint64_t flush_delta_bytes = 1024ULL * 1024ULL;
    double flush_interval_s = 30.0;
    std::uint64_t notify_threshold_bytes = 100ULL * 1024ULL * 1024ULL;
    std::string http_host = "127.0.0.1";
    int http_port = 0;
    double lease_ttl_s = 180.0;
    double heartbeat_interval_s = 60.0;
    double notify_timeout_s = 3.0;
    std::uint64_t sample_rate_warn_bps = 1024ULL * 1024ULL * 1024ULL;
    std::vector<std::string> adapter_include;
    std::vector<std::string> adapter_exclude;
    bool autostart = true;
    // 计划新增(§03)
    std::vector<std::string> lan_prefixes;
    std::vector<std::string> not_lan_prefixes;
    bool on_link_as_lan = true;
    int on_link_min_prefix_v4 = 8;
    int on_link_min_prefix_v6 = 16;

    bool operator==(const Config&) const = default;
};

struct ConfigValidation {
    bool ok = false;
    Config config{};
    std::vector<std::string> errors;
};

// 逐键独立校验, 错误一次报齐; 未知键与非法值均报错。
[[nodiscard]] ConfigValidation validate_config(const nlohmann::json& payload);

// Config -> 契约载荷(盘上 config.json 与 GET /status 的 config 回显共用); 只写复合串。
[[nodiscard]] nlohmann::json config_to_json(const Config& config);

// http_host 强制绑定回环地址(127.0.0.0/8 或 ::1 或 localhost)。
[[nodiscard]] bool is_loopback_host(std::string_view host) noexcept;

// 网卡适配器正则的线性安全子集: 限长、限量化符数量与重复上界、禁止嵌套量词, 防止采样线程回溯 DoS。
[[nodiscard]] bool is_supported_adapter_regex(std::string_view pattern);

}  // namespace gtm
