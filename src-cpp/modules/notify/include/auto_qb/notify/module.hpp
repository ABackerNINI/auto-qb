#pragma once

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <queue>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include <spdlog/sinks/base_sink.h>
#include <spdlog/spdlog.h>

#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/stages.hpp"

namespace auto_qb::notify {

enum class NotifyLevel {
    Debug = 0,
    Info = 1,
    Warning = 2,
    Error = 3,
    Critical = 4,
};

struct NotifyRecord {
    std::string logger;
    std::string title;
    std::string message;
    NotifyLevel level = NotifyLevel::Error;
    bool urgent = true;
};

struct NotifyApplyResult {
    bool changed = false;
    bool mounted = false;
    bool ok = true;
    std::string error;
};

class NotifyPlatformError : public std::runtime_error {
public:
    explicit NotifyPlatformError(const std::string& message)
        : std::runtime_error(message) {}
};

class NotifyChannel {
public:
    virtual ~NotifyChannel() = default;
    virtual bool send(const std::string& title,
                      const std::string& body,
                      bool urgent) = 0;
};

using NotifyChannelFactory =
    std::function<std::unique_ptr<NotifyChannel>(const contracts::NotifyConfigView&)>;

class NotifyThrottle {
public:
    explicit NotifyThrottle(int max_per_hour,
                            double dedup_window_seconds,
                            std::function<double()> now = {});

    void set_clock(std::function<double()> now) { now_ = std::move(now); }
    bool allow(const std::string& key);

private:
    int max_per_hour_;
    double dedup_window_seconds_;
    std::function<double()> now_;
    std::mutex mutex_;
    std::vector<double> sent_at_;
    std::map<std::string, double> dedup_at_;
};

class NotifyHandler {
public:
    NotifyHandler(contracts::NotifyConfigView config,
                  std::unique_ptr<NotifyChannel> channel,
                  std::function<int()> minute_of_day = {});
    ~NotifyHandler();

    NotifyHandler(const NotifyHandler&) = delete;
    NotifyHandler& operator=(const NotifyHandler&) = delete;

    void set_enabled(bool enabled) { enabled_.store(enabled); }
    void set_minute_of_day(std::function<int()> minute_of_day) {
        minute_of_day_ = std::move(minute_of_day);
    }
    void set_monotonic_clock(std::function<double()> now) {
        throttle_.set_clock(std::move(now));
    }
    bool enabled() const { return enabled_.load(); }
    std::size_t sent_count() const { return sent_count_.load(); }
    std::size_t failed_count() const { return failed_count_.load(); }
    std::size_t dropped_count() const { return dropped_count_.load(); }

    bool enqueue(const NotifyRecord& record);
    void close();

private:
    void worker_loop();
    bool level_allowed(NotifyLevel level) const;
    bool quiet_hours_allowed() const;
    static std::string dedup_key(const NotifyRecord& record);

    contracts::NotifyConfigView config_;
    std::unique_ptr<NotifyChannel> channel_;
    NotifyThrottle throttle_;
    std::function<int()> minute_of_day_;
    std::atomic<bool> enabled_{true};
    std::atomic<bool> closing_{false};
    std::atomic<std::size_t> sent_count_{0};
    std::atomic<std::size_t> failed_count_{0};
    std::atomic<std::size_t> dropped_count_{0};

    std::mutex queue_mutex_;
    std::condition_variable queue_cv_;
    std::queue<NotifyRecord> queue_;
    std::thread worker_;
};

class NotifyModule final : public contracts::StageVisitor {
public:
    explicit NotifyModule(contracts::NotifyConfigView config = {},
                         NotifyChannelFactory channel_factory = {});
    ~NotifyModule();

    static const char* module_name();
    static contracts::ConfigClaim config_claim() {
        return {module_name(), {"notify"}};
    }
    static NotifyLevel parse_level(const std::string& text);

    void start(bool dry_run = false);
    void stop();
    NotifyApplyResult apply_config(const contracts::NotifyConfigView& next);
    NotifyApplyResult apply_config(const contracts::NotifyConfigView& old,
                                   const contracts::NotifyConfigView& next);

    std::optional<bool> enabled_state() const;
    bool is_enabled() const;
    void set_enabled(bool on);
    NotifyApplyResult try_set_enabled(bool on);

    bool dispatch(const NotifyRecord& record);
    bool dispatch_log(const std::string& logger,
                      const std::string& level,
                      const std::string& message);
    const std::string& last_error() const { return last_error_; }
    bool mounted() const { return handler_ != nullptr; }

    void set_clock(std::function<int()> minute_of_day) {
        minute_of_day_ = minute_of_day;
        if (handler_) handler_->set_minute_of_day(std::move(minute_of_day));
    }
    void set_monotonic_clock(std::function<double()> now) {
        monotonic_now_ = now;
        if (handler_) handler_->set_monotonic_clock(now);
    }

private:
    void mount(bool force);
    void unmount();
    static bool configs_equal(const contracts::NotifyConfigView& lhs,
                              const contracts::NotifyConfigView& rhs);

    contracts::NotifyConfigView config_;
    NotifyChannelFactory factory_;
    std::shared_ptr<NotifyHandler> handler_;
    std::string last_error_;
    std::function<int()> minute_of_day_;
    std::function<double()> monotonic_now_;
};

// Platform native notification adapter. The command builder is separated so
// tests can verify injection/escaping without spawning a real process.
class ProcessNotifyChannel final : public NotifyChannel {
public:
    explicit ProcessNotifyChannel(std::string platform = {});
    bool send(const std::string& title,
              const std::string& body,
              bool urgent) override;

    static std::string build_command(const std::string& platform,
                                    const std::string& title,
                                    const std::string& body,
                                    bool urgent);

private:
    std::string platform_;
};

NotifyChannelFactory default_notify_channel_factory();

// Bridges the "auto_qb" spdlog logger to NotifyModule::dispatch_log, mirroring
// Python infra.notify.NotifyHandler(logging.Handler) attached to the "auto_qb"
// logger.  Install at the composition root and destroy before NotifyModule::stop()
// so no sink can reference a destroyed module.
class NotifyLogBridge final {
public:
    explicit NotifyLogBridge(NotifyModule& module);
    ~NotifyLogBridge();
    NotifyLogBridge(const NotifyLogBridge&) = delete;
    NotifyLogBridge& operator=(const NotifyLogBridge&) = delete;

private:
    class Sink final : public spdlog::sinks::base_sink<std::mutex> {
    public:
        explicit Sink(NotifyModule& module) : module_(module) {
            // NotifyHandler performs its own min_level/quiet_hours/throttle
            // filtering, so let every logger record reach dispatch_log.
            set_level(spdlog::level::trace);
        }

    protected:
        void sink_it_(const spdlog::details::log_msg& msg) override;
        void flush_() override {}

    private:
        NotifyModule& module_;
    };

    std::shared_ptr<Sink> sink_;
    std::weak_ptr<spdlog::logger> logger_;
};

}  // namespace auto_qb::notify
