#pragma once

#include <memory>
#include <string>

#include "auto_qb/contracts/config_claims.hpp"

namespace auto_qb::contracts {
class ErrorEventRing;
}

namespace auto_qb::platform {

// 配置段认领声明（只读）: platform 负责 logging 段（init_logging 消费）。
contracts::ConfigClaim config_claim();

void init_logging(
    const std::string& level = "info",
    std::shared_ptr<contracts::ErrorEventRing> error_ring = nullptr);
void log_info(const std::string& message);
void log_warn(const std::string& message);
void log_error(const std::string& message);

}  // namespace auto_qb::platform
