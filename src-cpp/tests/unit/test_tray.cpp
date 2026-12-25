#include <memory>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/notify/module.hpp"
#include "auto_qb/platform/tray.hpp"
#include "auto_qb/platform/tray_app_controller.hpp"
#include "test_framework.hpp"

using auto_qb::platform::TrayEvent;
using auto_qb::platform::TrayMenuItem;
using auto_qb::platform::TrayService;
using auto_qb::platform::TrayState;
using auto_qb::platform::TrayBackend;
using namespace auto_qb;

namespace {

class FakeTrayBackend final : public TrayBackend {
public:
    explicit FakeTrayBackend(bool start_ok = true) : start_ok_(start_ok) {}

    bool start(const TrayState& state) override {
        ++starts;
        last_state = state;
        return start_ok_;
    }

    void stop() override { ++stops; }

    bool update_tooltip(const std::string& tooltip) override {
        ++tooltip_updates;
        last_tooltip = tooltip;
        return true;
    }

    void show_menu(const std::vector<TrayMenuItem>& items) override {
        ++menu_shows;
        last_menu = items;
    }

    void left_click() { emit(TrayEvent::LeftClick); }
    void double_click() { emit(TrayEvent::DoubleClick); }
    void command(int id) { TrayBackend::command(id); }

    int starts = 0;
    int stops = 0;
    int tooltip_updates = 0;
    int menu_shows = 0;
    bool start_ok_;
    TrayState last_state;
    std::string last_tooltip;
    std::vector<TrayMenuItem> last_menu;
};

class RecordingNotifyChannel final : public auto_qb::notify::NotifyChannel {
public:
    bool send(const std::string&, const std::string&, bool) override {
        ++sent;
        return true;
    }

    int sent = 0;
};

void test_event_queue_and_idempotent_lifecycle() {
    auto* backend = new FakeTrayBackend();
    TrayService service(TrayState{}, std::unique_ptr<TrayBackend>(backend));

    CHECK(service.start());
    CHECK(service.running());
    CHECK_EQ(backend->starts, 1);

    CHECK(service.start());
    CHECK_EQ(backend->starts, 1);

    backend->left_click();
    backend->double_click();

    std::vector<TrayEvent> events;
    const std::size_t drained = service.drain(
        [&](TrayEvent event) { events.push_back(event); });
    CHECK_EQ(drained, 2U);
    CHECK_EQ(events.size(), 2U);
    CHECK(events[0] == TrayEvent::LeftClick);
    CHECK(events[1] == TrayEvent::DoubleClick);
    CHECK_EQ(service.drain([](TrayEvent) {}), 0U);

    service.set_tooltip("auto-qb test");
    CHECK_EQ(backend->tooltip_updates, 1);
    CHECK_EQ(backend->last_tooltip, std::string("auto-qb test"));

    service.stop();
    service.stop();
    CHECK_EQ(backend->stops, 1);
    CHECK(!service.running());
}

void test_failed_start_is_cleaned_up() {
    auto* backend = new FakeTrayBackend(false);
    TrayService service(TrayState{}, std::unique_ptr<TrayBackend>(backend));

    CHECK(!service.start());
    CHECK(!service.running());
    CHECK_EQ(backend->starts, 1);
    CHECK_EQ(backend->stops, 1);
}

void test_menu_state_and_actions_only_enqueue_events() {
    TrayState initial;
    initial.tooltip = "auto-qb";
    TrayService service(initial, std::make_unique<FakeTrayBackend>());

    std::vector<TrayMenuItem> items = service.menu();
    CHECK_EQ(items.size(), 3U);
    CHECK_EQ(items[0].id, TrayService::kToggleNotificationsId);
    CHECK_EQ(items[0].checked, false);
    CHECK(items[0].label.find("开启通知") != std::string::npos);
    CHECK(items[1].separator);
    CHECK_EQ(items[2].id, TrayService::kExitId);
    CHECK(items[2].label.find("退出") != std::string::npos);

    service.set_notifications_enabled(true);
    items = service.menu();
    CHECK(items[0].checked);
    CHECK(items[0].label.find("关闭通知") != std::string::npos);

    service.activate(TrayService::kToggleNotificationsId);
    service.activate(TrayService::kExitId);

    // The tray thread only enqueues intent.  The main-thread drain is the
    // sole place that changes notification/session state.
    CHECK(service.notifications_enabled());
    std::vector<TrayEvent> events;
    service.drain([&](TrayEvent event) { events.push_back(event); });
    CHECK_EQ(events.size(), 2U);
    CHECK(events[0] == TrayEvent::ToggleNotifications);
    CHECK(events[1] == TrayEvent::Exit);
    CHECK(service.notifications_enabled());
}

void test_notify_session_toggle_is_main_thread_only() {
    auto_qb::contracts::NotifyConfigView config;
    config.enabled = false;
    auto_qb::notify::NotifyModule notify(
        config,
        [](const auto_qb::contracts::NotifyConfigView&) {
            return std::make_unique<RecordingNotifyChannel>();
        });

    CHECK(!notify.enabled_state().has_value());

    TrayState tray_state;
    tray_state.notifications_enabled = false;
    TrayService tray(tray_state, std::make_unique<FakeTrayBackend>());

    auto toggle_once = [&]() {
        tray.activate(TrayService::kToggleNotificationsId);
        tray.drain([&](TrayEvent event) {
            if (event != TrayEvent::ToggleNotifications) return;
            const bool wanted = !tray.notifications_enabled();
            const auto result = notify.try_set_enabled(wanted);
            CHECK(result.ok);
            const bool enabled = notify.enabled_state().value_or(wanted);
            tray.set_notifications_enabled(enabled);
        });
    };

    toggle_once();
    CHECK(notify.enabled_state().has_value());
    CHECK(*notify.enabled_state());
    CHECK(tray.notifications_enabled());
    CHECK(tray.menu()[0].checked);

    toggle_once();
    CHECK(notify.enabled_state().has_value());
    CHECK(!*notify.enabled_state());
    CHECK(!tray.notifications_enabled());
    CHECK(!tray.menu()[0].checked);

    notify.stop();
}

void test_application_controller_keeps_menu_state_on_failure() {
    auto* backend = new FakeTrayBackend(false);
    TrayState initial;
    initial.tooltip = "auto-qb 1.0 · 通知已开启";
    initial.notifications_enabled = true;
    TrayService tray(initial, std::unique_ptr<TrayBackend>(backend));
    CHECK(!tray.start());

    bool stop_called = false;
    int switch_calls = 0;
    platform::TrayEventActions actions;
    actions.set_notifications_enabled = [&](bool wanted) {
        ++switch_calls;
        platform::TrayNotificationSwitchResult result;
        result.ok = false;
        result.enabled = wanted;
        result.error = "notify backend unavailable";
        return result;
    };
    actions.request_exit = [&] { stop_called = true; };

    tray.activate(TrayService::kToggleNotificationsId);
    const std::size_t drained = tray.drain([&](TrayEvent event) {
        CHECK(platform::handle_tray_event(
                  tray, event, actions, "auto-qb 1.0") == false);
    });

    CHECK_EQ(drained, 1U);
    CHECK_EQ(switch_calls, 1);
    CHECK(tray.notifications_enabled());
    CHECK(tray.menu()[0].checked);
    CHECK_EQ(tray.menu()[0].label, std::string("关闭通知"));
    CHECK_EQ(tray.tooltip(), std::string("auto-qb 1.0 · 通知已开启"));
    CHECK_EQ(backend->tooltip_updates, 0);

    tray.activate(TrayService::kExitId);
    tray.drain([&](TrayEvent event) {
        CHECK(platform::handle_tray_event(
                  tray, event, actions, "auto-qb 1.0"));
    });
    CHECK(stop_called);
}

void test_application_controller_success_and_cli_predicate() {
    TrayState initial;
    initial.tooltip = "auto-qb 1.0";
    TrayService tray(initial, std::make_unique<FakeTrayBackend>());
    CHECK(tray.start());

    int stop_called = 0;
    bool authoritative_enabled = false;
    platform::TrayEventActions actions;
    actions.set_notifications_enabled = [&](bool wanted) {
        authoritative_enabled = wanted;
        platform::TrayNotificationSwitchResult result;
        result.ok = true;
        result.enabled = wanted;
        return result;
    };
    actions.current_notifications_enabled = [&] {
        return authoritative_enabled;
    };
    actions.request_exit = [&] { ++stop_called; };

    tray.activate(TrayService::kToggleNotificationsId);
    tray.drain([&](TrayEvent event) {
        CHECK(platform::handle_tray_event(
                  tray, event, actions, "auto-qb 1.0"));
    });

    CHECK(tray.notifications_enabled());
    CHECK(tray.menu()[0].checked);
    CHECK_EQ(tray.tooltip(), std::string("auto-qb 1.0 · 通知已开启"));

    tray.activate(TrayService::kToggleNotificationsId);
    tray.drain([&](TrayEvent event) {
        CHECK(platform::handle_tray_event(
                  tray, event, actions, "auto-qb 1.0"));
    });
    CHECK(!tray.notifications_enabled());
    CHECK_EQ(tray.tooltip(), std::string("auto-qb 1.0 · 通知已关闭"));

    tray.activate(TrayService::kExitId);
    tray.drain([&](TrayEvent event) {
        CHECK(platform::handle_tray_event(
                  tray, event, actions, "auto-qb 1.0"));
    });
    CHECK_EQ(stop_called, 1);

    CHECK(platform::tray_should_start(true, false));
    CHECK(!platform::tray_should_start(false, false));
    CHECK(!platform::tray_should_start(true, true));
    CHECK(!platform::tray_should_start(false, true));
}

void test_application_controller_uses_wanted_when_state_reader_throws() {
    TrayState initial;
    initial.tooltip = "auto-qb 1.0";
    TrayService tray(initial, std::make_unique<FakeTrayBackend>());
    CHECK(tray.start());
    tray.set_notifications_enabled(false);

    int state_reads = 0;
    platform::TrayEventActions actions;
    actions.set_notifications_enabled = [](bool wanted) {
        platform::TrayNotificationSwitchResult result;
        result.ok = true;
        result.enabled = wanted;
        return result;
    };
    actions.current_notifications_enabled = [&]() -> bool {
        ++state_reads;
        throw std::runtime_error("authoritative state unavailable");
    };

    CHECK(platform::handle_tray_event(
        tray, TrayEvent::ToggleNotifications, actions, "auto-qb 1.0"));
    CHECK_EQ(state_reads, 1);
    CHECK(tray.notifications_enabled());
    CHECK(tray.menu()[0].checked);
    CHECK_EQ(tray.menu()[0].label, std::string("关闭通知"));
    CHECK_EQ(tray.tooltip(),
             std::string("auto-qb 1.0 · 通知已开启"));

    CHECK(platform::handle_tray_event(
        tray, TrayEvent::ToggleNotifications, actions, "auto-qb 1.0"));
    CHECK_EQ(state_reads, 2);
    CHECK(!tray.notifications_enabled());
    CHECK(!tray.menu()[0].checked);
    CHECK_EQ(tray.menu()[0].label, std::string("开启通知"));
    CHECK_EQ(tray.tooltip(),
             std::string("auto-qb 1.0 · 通知已关闭"));
}

void test_application_controller_swallows_throwing_dependencies() {
    TrayService tray(TrayState{}, std::make_unique<FakeTrayBackend>());
    tray.set_notifications_enabled(false);

    platform::TrayEventActions actions;
    actions.set_notifications_enabled = [](bool) -> platform::TrayNotificationSwitchResult {
        throw std::runtime_error("boom");
    };
    actions.request_exit = [] { throw std::runtime_error("stop failed"); };

    CHECK(!platform::handle_tray_event(
        tray, TrayEvent::ToggleNotifications, actions, "base"));
    CHECK(!tray.notifications_enabled());
    CHECK_EQ(tray.tooltip(), std::string(""));

    CHECK(!platform::handle_tray_event(
        tray, TrayEvent::Exit, actions, "base"));
}

void test_disabled_and_platform_backend() {
    TrayService disabled(TrayState{}, nullptr);
    CHECK(!disabled.start());
    CHECK(!disabled.running());
    CHECK_EQ(disabled.drain([](TrayEvent) {}), 0U);

    TrayState state;
    auto backend = auto_qb::platform::make_tray_backend();
    CHECK(backend != nullptr);

#if defined(_WIN32)
    // Real Shell_NotifyIcon runs only in an interactive Windows session.  Do
    // not assert success in a service/CI context; the compile guard below is
    // the portable verification boundary for this slice.
    if (backend->start(state)) {
        CHECK(backend->update_tooltip("auto-qb"));
        backend->show_menu({});
        backend->stop();
    }
#else
    CHECK(!backend->start(state));
#endif
}

}  // namespace

int main() {
    test_event_queue_and_idempotent_lifecycle();
    test_failed_start_is_cleaned_up();
    test_menu_state_and_actions_only_enqueue_events();
    test_notify_session_toggle_is_main_thread_only();
    test_application_controller_keeps_menu_state_on_failure();
    test_application_controller_success_and_cli_predicate();
    test_application_controller_uses_wanted_when_state_reader_throws();
    test_application_controller_swallows_throwing_dependencies();
    test_disabled_and_platform_backend();
    return 0;
}
