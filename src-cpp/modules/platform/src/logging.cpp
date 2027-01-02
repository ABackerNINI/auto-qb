#include "auto_qb/platform/logging.hpp"

#include "auto_qb/contracts/error_event_ring.hpp"

#include <spdlog/sinks/base_sink.h>
#include <spdlog/sinks/stdout_color_sinks.h>
#include <spdlog/spdlog.h>

#include <algorithm>
#include <memory>
#include <string>

namespace auto_qb::platform {
namespace {

class ErrorLogSink final : public spdlog::sinks::base_sink<std::mutex> {
public:
    explicit ErrorLogSink(
        std::shared_ptr<contracts::ErrorEventRing> ring)
        : ring_(std::move(ring)) {
        set_level(spdlog::level::warn);
    }

protected:
    void sink_it_(const spdlog::details::log_msg& msg) override {
        if (!ring_ || msg.level < spdlog::level::warn) return;

        const std::string message(msg.payload.data(), msg.payload.size());
        const std::string source(msg.logger_name.data(),
                                 msg.logger_name.size());
        // spdlog records do not carry a structured title.  Keep the full
        // message as detail and use the logger/source as the compact title;
        // the ring applies its own fallback when source is empty.
        const std::string title = source;

        ring_->append(spdlog::level::to_string_view(msg.level).data(),
                      title, message, source);
    }

    void flush_() override {}

private:
    std::shared_ptr<contracts::ErrorEventRing> ring_;
};

}  // namespace

contracts::ConfigClaim config_claim() {
    return {"platform", {"logging"}};
}

void init_logging(
    const std::string& level,
    std::shared_ptr<contracts::ErrorEventRing> error_ring) {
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

    if (error_ring) {
        auto& sinks = logger->sinks();
        sinks.erase(
            std::remove_if(
                sinks.begin(), sinks.end(),
                [](const std::shared_ptr<spdlog::sinks::sink>& sink) {
                    return std::dynamic_pointer_cast<ErrorLogSink>(sink) !=
                           nullptr;
                }),
            sinks.end());
        sinks.push_back(std::make_shared<ErrorLogSink>(std::move(error_ring)));
    }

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
