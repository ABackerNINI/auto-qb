#include "test_framework.hpp"

#include <atomic>
#include <chrono>
#include <memory>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/notify/module.hpp"
#include "auto_qb/platform/logging.hpp"

using namespace std::chrono_literals;

namespace {

using auto_qb::contracts::NotifyConfigView;
using auto_qb::notify::NotifyChannel;
using auto_qb::notify::NotifyLevel;
using auto_qb::notify::NotifyModule;
using auto_qb::notify::NotifyPlatformError;
using auto_qb::notify::NotifyRecord;

struct ChannelCounters {
    std::atomic<int> calls{0};
    std::string last_title;
    std::string last_body;
    bool last_urgent = false;
};

class FakeChannel final : public NotifyChannel {
public:
    explicit FakeChannel(bool fail = false,
                         std::shared_ptr<ChannelCounters> counters = nullptr,
                         bool throw_exception = false)
        : fail_(fail),
          throw_exception_(throw_exception),
          counters_(counters ? std::move(counters)
                             : std::make_shared<ChannelCounters>()) {}

    bool send(const std::string& title,
              const std::string& body,
              bool urgent) override {
        ++counters_->calls;
        counters_->last_title = title;
        counters_->last_body = body;
        counters_->last_urgent = urgent;
        if (throw_exception_) throw std::runtime_error("channel exploded");
        return !fail_;
    }

    std::shared_ptr<ChannelCounters> counters() const { return counters_; }

private:
    bool fail_;
    bool throw_exception_;
    std::shared_ptr<ChannelCounters> counters_;
};

NotifyConfigView enabled_config() {
    NotifyConfigView config;
    config.enabled = true;
    config.min_level = "INFO";
    config.max_per_hour = 20;
    config.dedup_window_seconds = 600.0;
    return config;
}

void wait_for_calls(const std::shared_ptr<ChannelCounters>& counters,
                    int expected) {
    for (int i = 0; i < 200 && counters->calls.load() < expected; ++i) {
        std::this_thread::sleep_for(10ms);
    }
}

void test_config_parse_and_validation() {
    const auto json = nlohmann::ordered_json::parse(R"({
        "enabled": true,
        "min_level": " warning ",
        "quiet_hours": " 23:00-08:00 ",
        "max_per_hour": 7,
        "dedup_window": "30s",
        "channels": [{"platform": {"sound": "default"}}]
    })");
    const NotifyConfigView parsed =
        auto_qb::config_runtime::parse_notify_config(json);

    CHECK(parsed.enabled);
    CHECK_EQ(parsed.min_level, std::string("WARNING"));
    CHECK_EQ(parsed.quiet_hours, std::string("23:00-08:00"));
    CHECK_EQ(parsed.max_per_hour, 7);
    CHECK_EQ(parsed.dedup_window_seconds, 30.0);
    CHECK_EQ(parsed.channels.size(), 1U);
    CHECK_EQ(parsed.channels[0].type, std::string("platform"));
    CHECK_EQ(parsed.channels[0].options.at("sound"), std::string("default"));

    // Runtime parsing keeps legacy levels from becoming user-visible
    // notification thresholds; configuration validation rejects them.
    CHECK(NotifyModule::parse_level("INFO") == NotifyLevel::Info);
    CHECK(NotifyModule::parse_level("WARNING") == NotifyLevel::Warning);
    CHECK(NotifyModule::parse_level("ERROR") == NotifyLevel::Error);
    CHECK(NotifyModule::parse_level("DEBUG") == NotifyLevel::Error);
    CHECK(NotifyModule::parse_level("CRITICAL") == NotifyLevel::Error);

    const auto invalid = nlohmann::ordered_json::parse(R"({
        "enabled": true,
        "min_level": "BOGUS",
        "max_per_hour": 0,
        "dedup_window": "not-a-duration",
        "channels": []
    })");
    const std::vector<std::string> errors =
        auto_qb::config_runtime::validate_config(
            nlohmann::ordered_json{{"config",
                                    nlohmann::ordered_json{{"notify", invalid}}}});
    CHECK(errors.size() >= 4U);

    bool saw_level = false;
    bool saw_max = false;
    bool saw_duration = false;
    bool saw_channels = false;
    for (const std::string& error : errors) {
        saw_level |= error.find("min_level") != std::string::npos;
        saw_max |= error.find("max_per_hour") != std::string::npos;
        saw_duration |= error.find("dedup_window") != std::string::npos;
        saw_channels |= error.find("channels") != std::string::npos;
    }
    CHECK(saw_level);
    CHECK(saw_max);
    CHECK(saw_duration);
    CHECK(saw_channels);
}

void test_mount_reload_tray_and_dry_run() {
    auto counters = std::make_shared<ChannelCounters>();
    NotifyModule module(enabled_config(),
                        [counters](const NotifyConfigView&) {
                            return std::make_unique<FakeChannel>(false, counters);
                        });

    module.start(true);
    CHECK(!module.mounted());
    CHECK(!module.enabled_state().has_value());
    CHECK(!module.is_enabled());

    module.start(false);
    CHECK(module.mounted());
    CHECK(module.enabled_state().has_value());
    CHECK(*module.enabled_state());

    // Tray switch while mounted flips the existing handler without remount.
    module.set_enabled(false);
    CHECK(module.mounted());
    CHECK_EQ(module.enabled_state().value_or(true), false);
    CHECK(!module.is_enabled());
    module.set_enabled(true);
    CHECK(module.is_enabled());

    // Unmounted explicit off is a no-op; explicit on force-mounts.
    module.stop();
    module.set_enabled(false);
    CHECK(!module.mounted());
    module.set_enabled(true);
    CHECK(module.mounted());
    CHECK(module.is_enabled());

    // Unchanged section short-circuits.
    const NotifyConfigView same = enabled_config();
    const auto unchanged = module.apply_config(same);
    CHECK(!unchanged.changed);
    CHECK(unchanged.ok);
    CHECK(unchanged.mounted);

    // Changed section force-remounts even when persistent enabled=false,
    // matching Python force=True reload semantics.
    NotifyConfigView disabled_next = enabled_config();
    disabled_next.enabled = false;
    disabled_next.max_per_hour = 3;
    const auto changed = module.apply_config(enabled_config(), disabled_next);
    CHECK(changed.changed);
    CHECK(changed.ok);
    CHECK(changed.mounted);
    CHECK(module.enabled_state().has_value());
}

void test_unsupported_platform_and_failed_channel() {
    NotifyModule unsupported(enabled_config(),
                             [](const NotifyConfigView&) -> std::unique_ptr<NotifyChannel> {
                                 throw NotifyPlatformError("unsupported platform");
                             });
    const auto result = unsupported.try_set_enabled(true);
    CHECK(!result.ok);
    CHECK(!result.mounted);
    CHECK(!result.error.empty());
    CHECK(!unsupported.mounted());

    auto failing = std::make_shared<FakeChannel>(true);
    NotifyModule failing_module(enabled_config(), [failing](const NotifyConfigView&) {
        return std::make_unique<FakeChannel>(true);
    });
    failing_module.start(false);
    NotifyRecord record;
    record.level = NotifyLevel::Error;
    record.message = "should fail";
    CHECK(failing_module.dispatch(record));
    std::this_thread::sleep_for(50ms);
    // The failed adapter is counted by the handler; no exception escapes the
    // worker and the module remains usable.
    CHECK(failing_module.mounted());
}

void test_quiet_hours_throttle_dedup_and_log_filter() {
    NotifyConfigView config = enabled_config();
    config.min_level = "WARNING";
    config.quiet_hours = "23:00-08:00";
    auto counters = std::make_shared<ChannelCounters>();
    NotifyModule module(config,
                        [counters](const NotifyConfigView&) {
                            return std::make_unique<FakeChannel>(false, counters);
                        });
    module.set_clock([] { return 12 * 60; });  // noon, outside quiet window
    module.set_enabled(true);

    NotifyRecord first;
    first.logger = "auto_qb.test";
    first.title = "title";
    first.message = "same message";
    first.level = NotifyLevel::Error;
    CHECK(module.dispatch(first));
    wait_for_calls(counters, 1);
    CHECK_EQ(counters->calls.load(), 1);
    CHECK_EQ(counters->last_title, std::string("title"));
    CHECK(counters->last_urgent);

    // Same logger/level/message is deduplicated.
    CHECK(!module.dispatch(first));

    // Self-generated notify logs never re-enter the notifier.
    CHECK(!module.dispatch_log("auto_qb.notify.handler", "ERROR", "loop"));

    // Quiet hours reject before queueing.
    module.set_clock([] { return 2 * 60; });
    NotifyRecord night;
    night.logger = "auto_qb.test";
    night.message = "night message";
    night.level = NotifyLevel::Error;
    CHECK(!module.dispatch(night));
    std::this_thread::sleep_for(30ms);
    CHECK_EQ(counters->calls.load(), 1);

    // Level filtering: INFO is below configured WARNING threshold.
    module.set_clock([] { return 12 * 60; });
    NotifyRecord info;
    info.logger = "auto_qb.test";
    info.message = "info message";
    info.level = NotifyLevel::Info;
    CHECK(!module.dispatch(info));
}

void test_throttle_rolling_hour_and_dedup_expiry() {
    double quota_now = 0.0;
    auto_qb::notify::NotifyThrottle quota(2, 10.0, [&] { return quota_now; });

    CHECK(quota.allow("a"));
    CHECK(quota.allow("b"));
    CHECK(!quota.allow("c"));

    // The one-hour sliding window is inclusive at its boundary.
    quota_now = 3599.0;
    CHECK(!quota.allow("c"));
    quota_now = 3600.0;
    CHECK(quota.allow("c"));

    double dedup_now = 4000.0;
    auto_qb::notify::NotifyThrottle dedup(20, 10.0, [&] { return dedup_now; });
    CHECK(dedup.allow("same"));
    CHECK(!dedup.allow("same"));
    dedup_now = 4009.0;
    CHECK(!dedup.allow("same"));
    dedup_now = 4010.0;
    CHECK(dedup.allow("same"));
}

void test_quiet_hours_boundaries_and_invalid_runtime_window() {
    auto make_module = [](const std::string& window, int minute) {
        NotifyConfigView config = enabled_config();
        config.quiet_hours = window;
        auto counters = std::make_shared<ChannelCounters>();
        auto module = std::make_unique<NotifyModule>(
            config, [counters](const NotifyConfigView&) {
                return std::make_unique<FakeChannel>(false, counters);
            });
        module->set_clock([minute] { return minute; });
        module->set_enabled(true);
        return module;
    };
    auto enqueue = [](NotifyModule& module, const std::string& suffix) {
        NotifyRecord record;
        record.logger = "auto_qb.test";
        record.message = "boundary-" + suffix;
        record.level = NotifyLevel::Error;
        return module.dispatch(record);
    };

    {
        auto module = make_module("08:00-23:00", 8 * 60);
        CHECK(!enqueue(*module, "start-inclusive"));
        module->set_clock([] { return 23 * 60 - 1; });
        CHECK(!enqueue(*module, "before-end"));
        module->set_clock([] { return 23 * 60; });
        CHECK(enqueue(*module, "end-exclusive"));
    }
    {
        auto module = make_module("22:00-08:00", 22 * 60);
        CHECK(!enqueue(*module, "cross-start"));
        module->set_clock([] { return 7 * 60 + 59; });
        CHECK(!enqueue(*module, "cross-before-end"));
        module->set_clock([] { return 8 * 60; });
        CHECK(enqueue(*module, "cross-end"));
    }
    {
        // Validation rejects malformed windows, but the running handler keeps
        // its historical fail-open behavior for a direct in-memory config.
        auto module = make_module("not-a-window", 3 * 60);
        CHECK(enqueue(*module, "invalid-fail-open"));
    }
}

void test_failed_count_close_drain_and_post_close_drop() {
    auto counters = std::make_shared<ChannelCounters>();
    auto config = enabled_config();
    config.dedup_window_seconds = 0.0;

    {
        auto channel = std::make_unique<FakeChannel>(true, counters);
        auto handler = std::make_shared<auto_qb::notify::NotifyHandler>(
            config, std::move(channel), [] { return 12 * 60; });
        handler->set_monotonic_clock([] { return 0.0; });

        for (int i = 0; i < 3; ++i) {
            NotifyRecord record;
            record.logger = "auto_qb.test";
            record.message = "fail-" + std::to_string(i);
            record.level = NotifyLevel::Error;
            CHECK(handler->enqueue(record));
        }
        handler->close();
        CHECK_EQ(counters->calls.load(), 3);
        CHECK_EQ(handler->failed_count(), 3U);
        CHECK_EQ(handler->sent_count(), 0U);

        NotifyRecord after_close;
        after_close.logger = "auto_qb.test";
        after_close.message = "after-close";
        after_close.level = NotifyLevel::Error;
        CHECK(!handler->enqueue(after_close));
        CHECK(handler->dropped_count() >= 1U);
    }

    {
        auto success_counters = std::make_shared<ChannelCounters>();
        auto channel = std::make_unique<FakeChannel>(false, success_counters);
        auto handler = std::make_shared<auto_qb::notify::NotifyHandler>(
            config, std::move(channel), [] { return 12 * 60; });
        for (int i = 0; i < 4; ++i) {
            NotifyRecord record;
            record.logger = "auto_qb.test";
            record.message = "drain-" + std::to_string(i);
            record.level = NotifyLevel::Error;
            CHECK(handler->enqueue(record));
        }
        handler->close();
        CHECK_EQ(success_counters->calls.load(), 4);
        CHECK_EQ(handler->sent_count(), 4U);
        CHECK_EQ(handler->failed_count(), 0U);
    }

    {
        auto throwing_counters = std::make_shared<ChannelCounters>();
        auto channel =
            std::make_unique<FakeChannel>(false, throwing_counters, true);
        auto handler = std::make_shared<auto_qb::notify::NotifyHandler>(
            config, std::move(channel), [] { return 12 * 60; });
        NotifyRecord record;
        record.logger = "auto_qb.test";
        record.message = "exception";
        record.level = NotifyLevel::Error;
        CHECK(handler->enqueue(record));
        handler->close();
        CHECK_EQ(throwing_counters->calls.load(), 1);
        CHECK_EQ(handler->failed_count(), 1U);
    }
}

void test_native_command_escaping_and_utf8_boundary() {
    using auto_qb::notify::ProcessNotifyChannel;

    const std::string linux = ProcessNotifyChannel::build_command(
        "linux", "a'b", R"($();`x`"'\)", true);
    CHECK(linux.rfind("notify-send -a auto-qb -u critical ", 0) == 0);
    CHECK_EQ(
        linux,
        R"(notify-send -a auto-qb -u critical 'a'\''b' '$();`x`"'\''\')");

    const std::string linux_normal = ProcessNotifyChannel::build_command(
        "linux", "title", "body", false);
    CHECK(linux_normal.find("-u normal") != std::string::npos);

    const std::string darwin = ProcessNotifyChannel::build_command(
        "darwin", "a\"b\\", "x\"y\\", true);
    CHECK(darwin.find("a\\\"b\\\\") != std::string::npos);
    CHECK(darwin.find("x\\\"y\\\\") != std::string::npos);
    CHECK(darwin.find("osascript -e ") == 0);

    const std::string control_chars = ProcessNotifyChannel::build_command(
        "linux", "title\nwith\tcontrol", "body\nline\tend", false);
    CHECK(control_chars.find("title\nwith\tcontrol") != std::string::npos);
    CHECK(control_chars.find("body\nline\tend") != std::string::npos);

    const std::string windows = ProcessNotifyChannel::build_command(
        "win32", "a'; Stop-Process", "body`$()", true);
    CHECK(windows.rfind("powershell -NoProfile -NonInteractive -EncodedCommand ", 0) == 0);
    CHECK(windows.find(';') == std::string::npos);
    CHECK(windows.find("Stop-Process") == std::string::npos);

    std::string utf8_full;
    for (int i = 0; i < 141; ++i) utf8_full += "\xC3\xA9";  // 282 bytes
    std::string utf8_expected;
    for (int i = 0; i < 140; ++i) utf8_expected += "\xC3\xA9";  // 280 bytes
    const std::string truncated = ProcessNotifyChannel::build_command(
        "linux", "title", utf8_full, true);
    CHECK(truncated.find(utf8_expected) != std::string::npos);
    CHECK(truncated.find(utf8_full) == std::string::npos);
}

void test_log_bridge_dispatches_and_uninstalls() {
    auto counters = std::make_shared<ChannelCounters>();
    NotifyConfigView config = enabled_config();
    config.dedup_window_seconds = 0.0;
    NotifyModule module(config, [counters](const NotifyConfigView&) {
        return std::make_unique<FakeChannel>(false, counters);
    });
    module.set_enabled(true);

    auto_qb::platform::init_logging("info", nullptr);
    {
        auto_qb::notify::NotifyLogBridge bridge(module);
        auto_qb::platform::log_error("disk full");
        wait_for_calls(counters, 1);
        CHECK_EQ(counters->calls.load(), 1);
        CHECK_EQ(counters->last_title, std::string("auto-qb ERROR"));
        CHECK_EQ(counters->last_body, std::string("disk full"));
        CHECK(counters->last_urgent);

        // Self-loop prevention: notify's own logger records are ignored.
        spdlog::logger self_logger("auto_qb.notify.handler",
                                   spdlog::default_logger()->sinks().back());
        self_logger.error("loop");
        std::this_thread::sleep_for(30ms);
        CHECK_EQ(counters->calls.load(), 1);
    }
    // Destroying the bridge removes the sink before the module stops.
    auto_qb::platform::log_error("after bridge removed");
    std::this_thread::sleep_for(30ms);
    CHECK_EQ(counters->calls.load(), 1);
}

}  // namespace

int main() {
    test_config_parse_and_validation();
    test_mount_reload_tray_and_dry_run();
    test_unsupported_platform_and_failed_channel();
    test_quiet_hours_throttle_dedup_and_log_filter();
    test_throttle_rolling_hour_and_dedup_expiry();
    test_quiet_hours_boundaries_and_invalid_runtime_window();
    test_failed_count_close_drain_and_post_close_drop();
    test_native_command_escaping_and_utf8_boundary();
    test_log_bridge_dispatches_and_uninstalls();
    return auto_qb::test::finish("notify");
}
