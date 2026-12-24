#pragma once

#include <string>

namespace auto_qb::platform {

void init_logging(const std::string& level = "info");
void log_info(const std::string& message);
void log_warn(const std::string& message);
void log_error(const std::string& message);

}  // namespace auto_qb::platform