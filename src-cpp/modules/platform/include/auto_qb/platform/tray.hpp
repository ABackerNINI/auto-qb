#pragma once

#include <atomic>
#include <cstddef>
#include <deque>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

namespace auto_qb::platform {

enum class TrayEvent { LeftClick, DoubleClick, ToggleNotifications, Exit };

struct TrayMenuItem {
    int id = 0;
    std::string label;
    bool checked = false;
    bool enabled = true;
    bool separator = false;
};

struct TrayState {
    std::string tooltip = "auto-qb";
    std::string icon_path;
    bool notifications_enabled = false;
};

class TrayBackend {
public:
    virtual ~TrayBackend() = default;
    virtual bool start(const TrayState& state) = 0;
    virtual void stop() = 0;
    virtual bool update_tooltip(const std::string&) { return true; }
    virtual void show_menu(const std::vector<TrayMenuItem>&) {}

    void set_event_sink(std::function<void(TrayEvent)> sink) {
        event_sink_ = std::move(sink);
    }
    void set_command_sink(std::function<void(int)> sink) {
        command_sink_ = std::move(sink);
    }
    void set_menu_provider(std::function<std::vector<TrayMenuItem>()> provider) {
        menu_provider_ = std::move(provider);
    }

protected:
    void emit(TrayEvent event) {
        if (event_sink_) event_sink_(event);
    }
    void command(int id) {
        if (command_sink_) command_sink_(id);
    }
    std::vector<TrayMenuItem> menu_items() {
        return menu_provider_ ? menu_provider_() : std::vector<TrayMenuItem>{};
    }

private:
    std::function<void(TrayEvent)> event_sink_;
    std::function<void(int)> command_sink_;
    std::function<std::vector<TrayMenuItem>()> menu_provider_;
};

class TrayService {
public:
    static constexpr int kToggleNotificationsId = 1001;
    static constexpr int kExitId = 1002;

    TrayService(TrayState state, std::unique_ptr<TrayBackend> backend);
    ~TrayService();

    bool start();
    void stop();
    bool running() const { return running_.load(); }

    void set_tooltip(std::string tooltip);
    std::string tooltip() const;
    void set_notifications_enabled(bool enabled);
    bool notifications_enabled() const;

    std::vector<TrayMenuItem> menu() const;
    void activate(int menu_id);
    void post(TrayEvent event);
    std::size_t drain(const std::function<void(TrayEvent)>& handler);

private:
    TrayState state_;
    mutable std::mutex state_mutex_;
    std::deque<TrayEvent> events_;
    std::mutex event_mutex_;
    std::atomic<bool> running_{false};
    std::unique_ptr<TrayBackend> backend_;
};

std::unique_ptr<TrayBackend> make_tray_backend();

}  // namespace auto_qb::platform
