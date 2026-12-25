#pragma once

#include <exception>
#include <functional>
#include <string>
#include <utility>

#include "auto_qb/platform/tray.hpp"

namespace auto_qb::platform {

struct TrayNotificationSwitchResult {
    bool ok = false;
    bool enabled = false;
    std::string error;
};

struct TrayEventActions {
    // Returns the authoritative notification state after a successful switch.
    // Exceptions are treated as failed switches and must not propagate into
    // the runtime command loop.
    std::function<TrayNotificationSwitchResult(bool)> set_notifications_enabled;
    std::function<void()> request_exit;
    // Optional authoritative state reader.  When absent, the requested value
    // is used only after the switch reports success.
    std::function<bool()> current_notifications_enabled;
};

// Application-layer tray event policy.  The tray backend only enqueues UI
// intents; this controller owns the state transition and is safe to invoke
// after a failed tray startup because it only mutates the in-memory model and
// never starts a backend or touches qB.
inline bool handle_tray_event(TrayService& tray,
                              TrayEvent event,
                              const TrayEventActions& actions,
                              const std::string& tooltip_base) {
    if (event == TrayEvent::ToggleNotifications) {
        const bool wanted = !tray.notifications_enabled();
        TrayNotificationSwitchResult result;
        try {
            if (actions.set_notifications_enabled) {
                result = actions.set_notifications_enabled(wanted);
            } else {
                result.ok = true;
                result.enabled = wanted;
            }
        } catch (const std::exception& error) {
            result.ok = false;
            result.error = error.what();
        } catch (...) {
            result.ok = false;
            result.error = "notification switch failed";
        }

        if (!result.ok) return false;

        bool enabled = result.enabled;
        if (actions.current_notifications_enabled) {
            try {
                enabled = actions.current_notifications_enabled();
            } catch (...) {
                // A failing state reader must not make a successful command
                // look failed or leave the tray checkbox at a stale value.
                enabled = wanted;
            }
        }

        tray.set_notifications_enabled(enabled);
        tray.set_tooltip(tooltip_base +
                         (enabled ? " · 通知已开启" : " · 通知已关闭"));
        return true;
    }

    if (event == TrayEvent::Exit) {
        try {
            if (actions.request_exit) actions.request_exit();
        } catch (...) {
            return false;
        }
        return true;
    }

    return false;
}

inline bool tray_should_start(bool tray_enabled, bool run_once) {
    return tray_enabled && !run_once;
}

}  // namespace auto_qb::platform
