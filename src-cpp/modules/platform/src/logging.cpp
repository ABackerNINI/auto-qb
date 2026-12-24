#include "auto_qb/platform/logging.hpp"

#include <spdlog/sinks/stdout_color_sinks.h>
#include <spdlog/spdlog.h>

#include <algorithm>
#include <memory>

namespace auto_qb::platform {

void init_logging(const std::string& level) {
    // Idempotent: repeated run_app calls in one process must not throw duplicate-logger errors.
    std::shared_ptr<spdlog::logger> logger = spdlog::get("auto_qb");
    if (!logger) {
        try {
            logger = spdlog::stdout_color_mt("auto_qb");
        } catch (const spdlog::spdlog_ex&) {
            logger = spdlog::get("auto_qb");
        }
    }
    if (!logger) return;
    logger->set_level(spdlog::level::info);
    if (level == "debug" || level == "DEBUG") logger->set_level(spdlog::level::debug);
    if (level == "warn" || level == "WARN" || level == "WARNING") logger->set_level(spdlog::level::warn);
    if (level == "error" || level == "ERROR") logger->set_level(spdlog::level::err);
    spdlog::set_default_logger(logger);
}

void log_info(const std::string& message) {
    if (auto logger = spdlog::default_logger()) logger->info(message);
}

void log_warn(const std::string& message) {
    if (auto logger = spdlog::default_logger()) logger->warn(message);
}

void log_error(const std::string& message) {
    if (auto logger = spdlog::default_logger()) logger->error(message);
}

}  // namespace auto_qb::platform