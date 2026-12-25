#pragma once

#include <memory>
#include <string>

namespace auto_qb::contracts {
class ErrorEventRing;
}

namespace auto_qb::platform {

void init_logging(
    const std::string& level = "info",
    std::shared_ptr<contracts::ErrorEventRing> error_ring = nullptr);
void log_info(const std::string& message);
void log_warn(const std::string& message);
void log_error(const std::string& message);

}  // namespace auto_qb::platform
