#include "gtm/lan_table.hpp"

#include <algorithm>
#include <array>

namespace gtm {
namespace {

constexpr std::array<std::string_view, 14> kBuiltinCidrs = {
    "10.0.0.0/8",     "172.16.0.0/12",  "192.168.0.0/16", "169.254.0.0/16",
    "100.64.0.0/10",  "127.0.0.0/8",    "fc00::/7",       "fe80::/10",
    "::1/128",        "224.0.0.0/4",    "ff00::/8",       "255.255.255.255/32",
    "0.0.0.0/32",     "::/128",
};

int origin_rank(const RuleOrigin origin) noexcept {
    switch (origin) {
    case RuleOrigin::Builtin:
        return 0;
    case RuleOrigin::OnLink:
        return 1;
    case RuleOrigin::User:
        return 2;
    }
    return 0;
}

}  // namespace

LanTable LanTable::built_in() {
    LanTable table;
    table.rules_.reserve(kBuiltinCidrs.size());
    for (const std::string_view text : kBuiltinCidrs) {
        const auto cidr = parse_cidr(text);
        if (cidr) {  // 全部内置串都是常量且已校验
            table.rules_.push_back(LanRule{*cidr, true, RuleOrigin::Builtin});
        }
    }
    return table;
}

std::vector<Cidr> filter_on_link_prefixes(const std::vector<Cidr>& prefixes,
                                          const int min_v4,
                                          const int min_v6) {
    std::vector<Cidr> out;
    out.reserve(prefixes.size());
    for (const Cidr& cidr : prefixes) {
        const int limit = min_on_link_prefix(cidr.network.version);
        const int threshold = cidr.network.version == IpVersion::V4 ? min_v4 : min_v6;
        if (cidr.prefix >= limit && cidr.prefix >= threshold) {
            out.push_back(make_cidr(cidr.network.normalize(), cidr.prefix));
        }
    }
    return out;
}

std::vector<std::string> LanTable::apply(const LanTableConfig& config) {
    std::vector<LanRule> built;
    built.reserve(kBuiltinCidrs.size() + config.on_link_prefixes.size() +
                  config.lan_prefixes.size() + config.not_lan_prefixes.size());
    for (const std::string_view text : kBuiltinCidrs) {
        const auto cidr = parse_cidr(text);
        if (cidr) {
            built.push_back(LanRule{*cidr, true, RuleOrigin::Builtin});
        }
    }
    std::vector<std::string> errors;
    if (config.on_link_as_lan) {
        for (const Cidr& cidr : filter_on_link_prefixes(config.on_link_prefixes,
                                                       config.min_prefix_v4, config.min_prefix_v6)) {
            built.push_back(LanRule{cidr, true, RuleOrigin::OnLink});
        }
    }
    for (const std::string& text : config.lan_prefixes) {
        const auto cidr = parse_cidr(text);
        if (cidr) {
            built.push_back(LanRule{*cidr, true, RuleOrigin::User});
        } else {
            errors.push_back("invalid lan_prefixes CIDR: " + text);
        }
    }
    for (const std::string& text : config.not_lan_prefixes) {
        const auto cidr = parse_cidr(text);
        if (cidr) {
            built.push_back(LanRule{*cidr, false, RuleOrigin::User});
        } else {
            errors.push_back("invalid not_lan_prefixes CIDR: " + text);
        }
    }
    if (!errors.empty()) {
        return errors;  // 不改当前表
    }
    rules_ = std::move(built);
    user_rule_count_ = config.lan_prefixes.size() + config.not_lan_prefixes.size();
    return {};
}

LanDecision LanTable::classify(const IpAddress& address) const noexcept {
    const IpAddress peer = address.normalize();
    const LanRule* best = nullptr;
    for (const LanRule& rule : rules_) {
        if (!rule.cidr.matches(peer)) {
            continue;
        }
        if (best == nullptr) {
            best = &rule;
            continue;
        }
        if (rule.cidr.prefix > best->cidr.prefix) {
            best = &rule;
            continue;
        }
        if (rule.cidr.prefix < best->cidr.prefix) {
            continue;
        }
        // 同前缀长度: 用户规则压过直连/内置; 用户层剔除压过追加。
        const int rank = origin_rank(rule.origin);
        const int best_rank = origin_rank(best->origin);
        if (rank > best_rank) {
            best = &rule;
        } else if (rank == best_rank && rank == static_cast<int>(RuleOrigin::User) &&
                   !rule.is_lan && best->is_lan) {
            best = &rule;
        }
    }
    return best != nullptr && best->is_lan ? LanDecision::Lan : LanDecision::Wan;
}

}  // namespace gtm
