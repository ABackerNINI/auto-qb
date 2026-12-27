// 内网前缀表: 内置前缀 + 特殊地址 + 直连前缀(阈值过滤) + 用户增删; 最长前缀优先。
#pragma once

#include <cstddef>
#include <string>
#include <string_view>
#include <vector>

#include "gtm/ip_address.hpp"

namespace gtm {

enum class LanDecision { Lan, Wan };
enum class RuleOrigin { Builtin, OnLink, User };

struct LanRule {
    Cidr cidr{};
    bool is_lan = true;
    RuleOrigin origin = RuleOrigin::Builtin;
};

struct LanTableConfig {
    std::vector<std::string> lan_prefixes;      // 用户追加 (config.json lan_prefixes)
    std::vector<std::string> not_lan_prefixes;  // 用户剔除 (config.json not_lan_prefixes)
    std::vector<Cidr> on_link_prefixes;         // 调用方传入的网卡直连前缀
    bool on_link_as_lan = true;
    int min_prefix_v4 = 8;  // P2: IPv4 短于 /8 忽略
    int min_prefix_v6 = 16; // P2: IPv6 短于 /16 忽略
};

class LanTable {
public:
    // 内置表: RFC1918 + 169.254/16 + 100.64/10 + fc00::/7 + fe80::/10 + 回环,
    // 加组播/广播/未指定地址; 与实验件不同(实验件缺 100.64/10、组播按 WAN)。
    static LanTable built_in();

    // 聚合返回全部 CIDR 形态错误; 有错时不改动当前表(fail-fast)。
    // 空输入等价于只保留内置表与直连前缀。
    [[nodiscard]] std::vector<std::string> apply(const LanTableConfig& config);

    // 最长前缀优先; 同长度用户规则压过内置/直连; 同层用户剔除压过用户追加; 未命中算公网。
    [[nodiscard]] LanDecision classify(const IpAddress& address) const noexcept;

    [[nodiscard]] const std::vector<LanRule>& rules() const noexcept { return rules_; }
    [[nodiscard]] std::size_t user_rule_count() const noexcept { return user_rule_count_; }

private:
    std::vector<LanRule> rules_;
    std::size_t user_rule_count_ = 0;
};

// 直连前缀阈值过滤: v4 < min_v4 / v6 < min_v6 忽略。
[[nodiscard]] std::vector<Cidr> filter_on_link_prefixes(const std::vector<Cidr>& prefixes,
                                                        int min_v4 = 8,
                                                        int min_v6 = 16);

}  // namespace gtm
