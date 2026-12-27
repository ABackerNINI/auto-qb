#include <string>

#include "doctest/doctest.h"

#include "gtm/config.hpp"
#include "gtm/pipe_protocol.hpp"
#include "gtm/units.hpp"

namespace {

using json = nlohmann::json;

}  // namespace

TEST_CASE("compound strings use binary ladder only and round-trip") {
    CHECK(gtm::units::parse_duration("5S") == 5.0);
    CHECK(gtm::units::parse_duration("5M") == 300.0);
    CHECK(gtm::units::parse_duration("2H") == 7200.0);
    CHECK(gtm::units::parse_duration("1D") == 86400.0);
    CHECK(gtm::units::parse_duration("5") == 5.0);
    CHECK_FALSE(gtm::units::parse_duration("5X").has_value());
    CHECK_FALSE(gtm::units::parse_duration("nanS").has_value());

    CHECK(gtm::units::parse_size("1MiB") == 1048576ULL);
    CHECK(gtm::units::parse_size("100MiB") == 100ULL * 1024 * 1024);
    CHECK(gtm::units::parse_size("1024") == 1024ULL);
    CHECK_FALSE(gtm::units::parse_size("10MB").has_value());  // 十进制 MB 拒绝
    CHECK_FALSE(gtm::units::parse_size("1.5B").has_value());  // 非整字节拒绝
    CHECK_FALSE(gtm::units::parse_size("1PiB").has_value());

    CHECK(gtm::units::parse_speed("1GiB/s") == 1024ULL * 1024 * 1024);
    CHECK_FALSE(gtm::units::parse_speed("1073741824").has_value());  // 裸数值拒绝
    CHECK_FALSE(gtm::units::parse_speed("1GB/s").has_value());

    CHECK(gtm::units::format_duration(30.0) == "30S");
    CHECK(gtm::units::format_duration(5400.0) == "90M");
    CHECK(gtm::units::format_size(1048576ULL) == "1MiB");
    CHECK(gtm::units::format_speed(1024ULL * 1024 * 1024) == "1GiB/s");
    CHECK(gtm::units::parse_size(gtm::units::format_size(1234567ULL)) == 1234567ULL);
}

TEST_CASE("config defaults mirror GTM plus the five new LAN keys") {
    const gtm::Config cfg;
    CHECK(cfg.sample_interval == 5.0);
    CHECK(cfg.flush_delta_bytes == 1024ULL * 1024ULL);
    CHECK(cfg.flush_interval_s == 30.0);
    CHECK(cfg.notify_threshold_bytes == 100ULL * 1024 * 1024);
    CHECK(cfg.http_host == "127.0.0.1");
    CHECK(cfg.http_port == 0);
    CHECK(cfg.lease_ttl_s == 180.0);
    CHECK(cfg.heartbeat_interval_s == 60.0);
    CHECK(cfg.notify_timeout_s == 3.0);
    CHECK(cfg.sample_rate_warn_bps == 1024ULL * 1024 * 1024);
    CHECK(cfg.adapter_include.empty());
    CHECK(cfg.adapter_exclude.empty());
    CHECK(cfg.autostart);
    CHECK(cfg.lan_prefixes.empty());
    CHECK(cfg.not_lan_prefixes.empty());
    CHECK(cfg.on_link_as_lan);
    CHECK(cfg.on_link_min_prefix_v4 == 8);
    CHECK(cfg.on_link_min_prefix_v6 == 16);
}

TEST_CASE("config validation aggregates every error including unknown keys") {
    const auto result = gtm::validate_config(json{
        {"typo_key", "x"},
        {"other_unknown", 1},
        {"sample_interval", "10MB"},
        {"flush_delta_bytes", "1MB"},
        {"sample_rate_warn_bps", 1073741824},
        {"http_host", "0.0.0.0"},
        {"http_port", 70000},
        {"autostart", "true"},
        {"lan_prefixes", {"192.168.0.0/16", "not-a-cidr"}},
    });
    CHECK_FALSE(result.ok);
    CHECK(result.errors.size() >= 9);
    bool unknown = false, host = false, size = false, speed = false, port = false, cidr = false;
    for (const auto& err : result.errors) {
        if (err.find("未知配置键") != std::string::npos) unknown = true;
        if (err.find("回环") != std::string::npos) host = true;
        if (err.find("flush_delta_bytes") != std::string::npos) size = true;
        if (err.find("sample_rate_warn_bps") != std::string::npos) speed = true;
        if (err.find("http_port") != std::string::npos) port = true;
        if (err.find("非法 CIDR") != std::string::npos) cidr = true;
    }
    CHECK(unknown);
    CHECK(host);
    CHECK(size);
    CHECK(speed);
    CHECK(port);
    CHECK(cidr);
}

TEST_CASE("config accepts valid overrides and echoes compound strings") {
    const auto result = gtm::validate_config(json{
        {"sample_interval", "10S"},
        {"flush_delta_bytes", "2MiB"},
        {"sample_rate_warn_bps", "500MiB/s"},
        {"http_host", "localhost"},
        {"lan_prefixes", {"10.10.0.0/16"}},
        {"not_lan_prefixes", {"fc00::/7"}},
        {"on_link_min_prefix_v4", 12},
        {"on_link_min_prefix_v6", 24},
        {"adapter_include", {"^以太"}},
    });
    REQUIRE(result.ok);
    CHECK(result.config.sample_interval == 10.0);
    CHECK(result.config.flush_delta_bytes == 2ULL * 1024 * 1024);
    CHECK(result.config.http_host == "localhost");
    CHECK(result.config.on_link_min_prefix_v4 == 12);
    const auto echo = gtm::config_to_json(result.config);
    CHECK(echo["sample_interval"] == "10S");
    CHECK(echo["flush_delta_bytes"] == "2MiB");
    CHECK(echo["sample_rate_warn_bps"] == "500MiB/s");
    CHECK(echo["http_host"] == "localhost");
}

TEST_CASE("http_host only allows loopback addresses") {
    CHECK(gtm::is_loopback_host("127.0.0.1"));
    CHECK(gtm::is_loopback_host("127.42.1.9"));
    CHECK(gtm::is_loopback_host("::1"));
    CHECK(gtm::is_loopback_host("LOCALHOST"));
    CHECK_FALSE(gtm::is_loopback_host("0.0.0.0"));
    CHECK_FALSE(gtm::is_loopback_host("192.168.1.122"));
    CHECK_FALSE(gtm::is_loopback_host("::"));
}

TEST_CASE("config rejects unsafe regex, non-string arrays, oversized lists and wrong scalar types") {
    CHECK_FALSE(gtm::is_supported_adapter_regex("("));
    CHECK_FALSE(gtm::is_supported_adapter_regex("(a+)+"));
    CHECK_FALSE(gtm::is_supported_adapter_regex("(a*){2}"));
    CHECK_FALSE(gtm::is_supported_adapter_regex(std::string(100, 'a')));
    CHECK(gtm::is_supported_adapter_regex("^eth[0-9]+$"));

    const auto regex_result = gtm::validate_config(json{
        {"adapter_include", {"("}},
        {"adapter_exclude", {"(a+)+"}},
    });
    CHECK_FALSE(regex_result.ok);
    CHECK(regex_result.errors.size() >= 2);
    for (const auto& err : regex_result.errors) {
        CHECK(err.find("非法正则") != std::string::npos);
    }

    const auto non_string = gtm::validate_config(json{{"adapter_include", {"^eth", 123}}});
    CHECK_FALSE(non_string.ok);
    CHECK(non_string.errors[0].find("数组元素必须是字符串") != std::string::npos);

    json too_many = json::array();
    for (std::size_t i = 0; i <= gtm::kMaxCidrEntries; ++i) {
        too_many.push_back("10.0.0.0/8");
    }
    const auto capped = gtm::validate_config(json{{"lan_prefixes", too_many}});
    CHECK_FALSE(capped.ok);
    CHECK(capped.errors[0].find("条目数超过上限") != std::string::npos);

    const auto scalars = gtm::validate_config(json{
        {"autostart", 1},
        {"on_link_as_lan", "true"},
        {"http_port", true},
        {"on_link_min_prefix_v4", 4.5},
    });
    CHECK_FALSE(scalars.ok);
    CHECK(scalars.errors.size() == 4);
    for (const auto& err : scalars.errors) {
        const bool bool_error = err.find("期望布尔") != std::string::npos;
        const bool int_error = err.find("期望整数") != std::string::npos;
        CHECK(bool_error != int_error);
    }

    for (const auto& payload : {json::array(), json("text"), json(nullptr)}) {
        CHECK_FALSE(gtm::validate_config(payload).ok);
    }
}

TEST_CASE("config trims http_host and round-trips all 18 keys") {
    const auto trimmed = gtm::validate_config(json{{"http_host", "  127.0.0.1 \t"}});
    REQUIRE(trimmed.ok);
    CHECK(trimmed.config.http_host == "127.0.0.1");

    const json full = {
        {"sample_interval", "10S"},
        {"flush_delta_bytes", "2MiB"},
        {"flush_interval_s", "45S"},
        {"notify_threshold_bytes", "50MiB"},
        {"http_host", "127.0.0.2"},
        {"http_port", 18080},
        {"lease_ttl_s", "5M"},
        {"heartbeat_interval_s", "30S"},
        {"notify_timeout_s", "2S"},
        {"sample_rate_warn_bps", "1GiB/s"},
        {"adapter_include", {"^eth"}},
        {"adapter_exclude", {"^veth"}},
        {"autostart", false},
        {"lan_prefixes", {"10.0.0.0/8"}},
        {"not_lan_prefixes", {"192.168.0.0/16"}},
        {"on_link_as_lan", false},
        {"on_link_min_prefix_v4", 12},
        {"on_link_min_prefix_v6", 24},
    };
    CHECK(full.size() == 18);
    const auto first = gtm::validate_config(full);
    REQUIRE(first.ok);
    const auto echoed = gtm::config_to_json(first.config);
    CHECK(echoed.size() == 18);
    const auto second = gtm::validate_config(echoed);
    REQUIRE(second.ok);
    CHECK(second.config == first.config);
    CHECK(echoed == full);
}
