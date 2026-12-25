#include "auto_qb/platform/tray.hpp"

#include <utility>

namespace auto_qb::platform {

TrayService::TrayService(TrayState state, std::unique_ptr<TrayBackend> backend)
    : state_(std::move(state)), backend_(std::move(backend)) {
    if (backend_) {
        backend_->set_event_sink([this](TrayEvent event) { post(event); });
        backend_->set_command_sink([this](int id) { activate(id); });
        backend_->set_menu_provider([this] { return menu(); });
    }
}

TrayService::~TrayService() { stop(); }

bool TrayService::start() {
    bool expected = false;
    if (!running_.compare_exchange_strong(expected, true)) return true;
    TrayState initial;
    {
        std::lock_guard<std::mutex> lock(state_mutex_);
        initial = state_;
    }
    if (!backend_ || !backend_->start(initial)) {
        running_.store(false);
        if (backend_) backend_->stop();
        return false;
    }
    return true;
}

void TrayService::stop() {
    if (!running_.exchange(false)) return;
    if (backend_) backend_->stop();
}

void TrayService::set_tooltip(std::string tooltip) {
    {
        std::lock_guard<std::mutex> lock(state_mutex_);
        state_.tooltip = tooltip;
    }
    if (backend_) backend_->update_tooltip(tooltip);
}

std::string TrayService::tooltip() const {
    std::lock_guard<std::mutex> lock(state_mutex_);
    return state_.tooltip;
}

void TrayService::set_notifications_enabled(bool enabled) {
    std::lock_guard<std::mutex> lock(state_mutex_);
    state_.notifications_enabled = enabled;
}

bool TrayService::notifications_enabled() const {
    std::lock_guard<std::mutex> lock(state_mutex_);
    return state_.notifications_enabled;
}

std::vector<TrayMenuItem> TrayService::menu() const {
    TrayState state;
    {
        std::lock_guard<std::mutex> lock(state_mutex_);
        state = state_;
    }
    return {
        {kToggleNotificationsId,
         state.notifications_enabled ? "关闭通知" : "开启通知",
         state.notifications_enabled, true, false},
        {0, {}, false, true, true},
        {kExitId, "退出", false, true, false},
    };
}

void TrayService::activate(int menu_id) {
    if (menu_id == kToggleNotificationsId) post(TrayEvent::ToggleNotifications);
    if (menu_id == kExitId) post(TrayEvent::Exit);
}

void TrayService::post(TrayEvent event) {
    std::lock_guard<std::mutex> lock(event_mutex_);
    events_.push_back(event);
}

std::size_t TrayService::drain(
    const std::function<void(TrayEvent)>& handler) {
    std::deque<TrayEvent> events;
    {
        std::lock_guard<std::mutex> lock(event_mutex_);
        events.swap(events_);
    }
    for (const TrayEvent event : events) {
        if (handler) handler(event);
    }
    return events.size();
}

#if !defined(_WIN32)

class NullTrayBackend final : public TrayBackend {
public:
    bool start(const TrayState&) override { return false; }
    void stop() override {}
};

std::unique_ptr<TrayBackend> make_tray_backend() {
    return std::make_unique<NullTrayBackend>();
}

#endif

}  // namespace auto_qb::platform
