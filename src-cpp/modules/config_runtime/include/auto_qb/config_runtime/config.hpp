#pragma once

#include <memory>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/platform/yaml.hpp"

namespace auto_qb::config_runtime {

using platform::Json;

struct ConfigLoadResult {
    std::string path;
    Json document;
    std::shared_ptr<const contracts::ConfigView> config;
    std::vector<std::string> errors;
};

// Parses config.web.transfer; mirrors the Python transfer loader's scalar normalization.
contracts::TransferConfigView parse_transfer_config(const Json& transfer);

// Parses config.web; mirrors the Python web loader defaults and normalization.
contracts::WebConfigView parse_web_config(const Json& web);

// Parses config.notify; mirrors the Python notify loader defaults and scalar normalization.
contracts::NotifyConfigView parse_notify_config(const Json& notify);

// Mirrors auto_qb.config.validation.validate_config: aggregate all errors, fail-fast.
std::vector<std::string> validate_config(const Json& root);

// announce 域双向子域后缀匹配(归一化后比较); 供配置绑定校验与测试直连使用。
bool domain_matches(const std::string& domain, const std::string& preset_domain);

// Mirrors config.validation.core._strip_none, including tri_state site HR exceptions.
Json strip_none(const Json& value, std::vector<std::string> path = {});

// Mirrors config.compat.normalize_legacy_rules for flat conditions/actions at load time.
Json normalize_rules_config(const Json& root);

ConfigLoadResult load_config_file(const std::string& path);

}  // namespace auto_qb::config_runtime