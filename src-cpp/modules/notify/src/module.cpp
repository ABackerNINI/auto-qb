#include "auto_qb/notify/module.hpp"

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <ctime>
#include <iomanip>
#include <sstream>
#include <utility>

#if defined(_WIN32)
#include <windows.h>
#endif

namespace auto_qb::notify {
namespace {

double default_monotonic_seconds() {
    using namespace std::chrono;
    return duration_cast<duration<double>>(steady_clock::now().time_since_epoch()).count();
}

int current_minute_of_day() {
    const std::time_t now = std::time(nullptr);
    std::tm local{};
#if defined(_WIN32)
    localtime_s(&local, &now);
#else
    localtime_r(&now, &local);
#endif
    return local.tm_hour * 60 + local.tm_min;
}

std::string base64_encode(const std::string& input) {
    static const char alphabet[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string output;
    output.reserve((input.size() + 2) / 3 * 4);
    for (std::size_t i = 0; i < input.size(); i += 3) {
        const std::uint32_t value =
            (static_cast<std::uint32_t>(static_cast<unsigned char>(input[i])) << 16) |
            (i + 1 < input.size()
                 ? (static_cast<std::uint32_t>(static_cast<unsigned char>(input[i + 1])) << 8)
                 : 0) |
            (i + 2 < input.size()
                 ? static_cast<std::uint32_t>(static_cast<unsigned char>(input[i + 2]))
                 : 0);
        output.push_back(alphabet[(value >> 18) & 63]);
        output.push_back(alphabet[(value >> 12) & 63]);
        output.push_back(i + 1 < input.size() ? alphabet[(value >> 6) & 63] : '=');
        output.push_back(i + 2 < input.size() ? alphabet[value & 63] : '=');
    }
    return output;
}

std::string xml_escape(std::string value) {
    for (char& ch : value) {
        if (ch == '&') ch = '\1';
    }
    // Replacement by token avoids re-escaping inserted entities.
    std::string result;
    result.reserve(value.size() + 16);
    for (char ch : value) {
        switch (ch) {
            case '\1': result += "&amp;"; break;
            case '<': result += "&lt;"; break;
            case '>': result += "&gt;"; break;
            case '"': result += "&quot;"; break;
            case '\'': result += "&apos;"; break;
            default: result.push_back(ch);
        }
    }
    return result;
}

std::string shell_single_quote(const std::string& value) {
    std::string quoted = "'";
    for (char ch : value) {
        if (ch == '\'') quoted += "'\\''";
        else quoted.push_back(ch);
    }
    quoted.push_back('\'');
    return quoted;
}

std::string truncate_utf8_bytes(const std::string& value, std::size_t max_bytes) {
    if (value.size() <= max_bytes) return value;
    std::size_t cut = max_bytes;
    // Do not split a multibyte UTF-8 sequence at the truncation boundary.
    while (cut > 0 &&
           (static_cast<unsigned char>(value[cut]) & 0xC0U) == 0x80U) {
        --cut;
    }
    return value.substr(0, cut);
}

bool parse_hhmm(const std::string& text, int& minutes) {
    if (text.size() != 5 || text[2] != ':') return false;
    for (std::size_t i = 0; i < text.size(); ++i) {
        if (i == 2) continue;
        if (!std::isdigit(static_cast<unsigned char>(text[i]))) return false;
    }
    const int hour = std::stoi(text.substr(0, 2));
    const int minute = std::stoi(text.substr(3, 2));
    if (hour > 23 || minute > 59) return false;
    minutes = hour * 60 + minute;
    return true;
}

}  // namespace

NotifyThrottle::NotifyThrottle(int max_per_hour,
                               double dedup_window_seconds,
                               std::function<double()> now)
    : max_per_hour_(std::max(1, max_per_hour)),
      dedup_window_seconds_(std::max(0.0, dedup_window_seconds)),
      now_(std::move(now) ? std::move(now) : default_monotonic_seconds) {}

bool NotifyThrottle::allow(const std::string& key) {
    const double now = now_();
    std::lock_guard<std::mutex> lock(mutex_);
    sent_at_.erase(std::remove_if(sent_at_.begin(), sent_at_.end(),
                                  [&](double at) { return now - at >= 3600.0; }),
                   sent_at_.end());
    if (dedup_window_seconds_ > 0.0 && !dedup_at_.empty()) {
        for (auto it = dedup_at_.begin(); it != dedup_at_.end();) {
            if (now - it->second >= dedup_window_seconds_) it = dedup_at_.erase(it);
            else ++it;
        }
    }
    if (static_cast<int>(sent_at_.size()) >= max_per_hour_) return false;
    if (dedup_window_seconds_ > 0.0) {
        auto found = dedup_at_.find(key);
        if (found != dedup_at_.end() && now - found->second < dedup_window_seconds_) {
            return false;
        }
        dedup_at_[key] = now;
    }
    sent_at_.push_back(now);
    return true;
}

NotifyHandler::NotifyHandler(contracts::NotifyConfigView config,
                             std::unique_ptr<NotifyChannel> channel,
                             std::function<int()> minute_of_day)
    : config_(std::move(config)),
      channel_(std::move(channel)),
      throttle_(config_.max_per_hour, config_.dedup_window_seconds),
      minute_of_day_(std::move(minute_of_day)) {
    if (!channel_) throw NotifyPlatformError("通知渠道不可用");
    worker_ = std::thread([this] { worker_loop(); });
}

NotifyHandler::~NotifyHandler() { close(); }

bool NotifyHandler::level_allowed(NotifyLevel level) const {
    NotifyLevel threshold = NotifyModule::parse_level(config_.min_level);
    return static_cast<int>(level) >= static_cast<int>(threshold);
}

bool NotifyHandler::quiet_hours_allowed() const {
    const std::string range = config_.quiet_hours;
    if (range.empty()) return true;
    const auto separator = range.find('-');
    if (separator == std::string::npos) return true;
    int start = 0;
    int end = 0;
    if (!parse_hhmm(range.substr(0, separator), start) ||
        !parse_hhmm(range.substr(separator + 1), end)) {
        return true;  // Configuration validation rejects invalid windows; fail open.
    }
    const int now = minute_of_day_ ? minute_of_day_() : current_minute_of_day();
    if (now < 0) return true;
    const bool in_quiet_window =
        (start <= end) ? (now >= start && now < end)
                       : (now >= start || now < end);  // crosses midnight
    return !in_quiet_window;
}

std::string NotifyHandler::dedup_key(const NotifyRecord& record) {
    std::string message = record.message;
    if (message.size() > 80) message.resize(80);
    return record.logger + ":" + std::to_string(static_cast<int>(record.level)) + ":" + message;
}

bool NotifyHandler::enqueue(const NotifyRecord& record) {
    if (!enabled_.load() || !level_allowed(record.level)) return false;
    if (!quiet_hours_allowed()) {
        ++dropped_count_;
        return false;
    }
    if (!throttle_.allow(dedup_key(record))) {
        ++dropped_count_;
        return false;
    }
    {
        std::lock_guard<std::mutex> lock(queue_mutex_);
        if (closing_.load()) {
            ++dropped_count_;
            return false;
        }
        queue_.push(record);
    }
    queue_cv_.notify_one();
    return true;
}

void NotifyHandler::close() {
    if (closing_.exchange(true)) return;
    {
        std::lock_guard<std::mutex> lock(queue_mutex_);
    }
    queue_cv_.notify_all();
    if (worker_.joinable()) worker_.join();
}

void NotifyHandler::worker_loop() {
    while (true) {
        NotifyRecord record;
        {
            std::unique_lock<std::mutex> lock(queue_mutex_);
            queue_cv_.wait(lock, [this] {
                return closing_.load() || !queue_.empty();
            });
            if (closing_.load() && queue_.empty()) return;
            record = std::move(queue_.front());
            queue_.pop();
        }
        try {
            if (channel_->send(record.title, record.message, record.urgent)) {
                ++sent_count_;
            } else {
                ++failed_count_;
            }
        } catch (...) {
            ++failed_count_;
        }
    }
}

ProcessNotifyChannel::ProcessNotifyChannel(std::string platform)
    : platform_(std::move(platform)) {
    if (platform_.empty()) {
#if defined(_WIN32)
        platform_ = "win32";
#elif defined(__APPLE__)
        platform_ = "darwin";
#else
        platform_ = "linux";
#endif
    }
    const bool supported =
        platform_.starts_with("win") || platform_.starts_with("linux") ||
        platform_.starts_with("darwin");
    if (!supported) {
        throw NotifyPlatformError("不支持的平台原生通知: " + platform_);
    }
}

bool ProcessNotifyChannel::send(const std::string& title,
                                const std::string& body,
                                bool urgent) {
    const std::string command = build_command(platform_, title, body, urgent);
    return std::system(command.c_str()) == 0;
}

std::string ProcessNotifyChannel::build_command(const std::string& platform,
                                               const std::string& title,
                                               const std::string& body,
                                               bool urgent) {
    const std::string safe_title = title.empty() ? "auto-qb" : title;
    const std::string safe_body = truncate_utf8_bytes(body, 280);
    if (platform.starts_with("win")) {
        const std::string xml =
            "<toast><visual><binding template=\"ToastText02\">"
            "<text id=\"1\">" + xml_escape(safe_title) + "</text>"
            "<text id=\"2\">" + xml_escape(safe_body) + "</text>"
            "</binding></visual></toast>";
        const std::string xml_b64 = base64_encode(xml);
        std::string script =
            "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
            "ContentType = WindowsRuntime] | Out-Null; "
            "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, "
            "ContentType = WindowsRuntime] | Out-Null; "
            "$Xml = New-Object Windows.Data.Xml.Dom.XmlDocument; "
            "$Xml.LoadXml([System.Text.Encoding]::UTF8.GetString("
            "[System.Convert]::FromBase64String('" + xml_b64 + "'))); "
            "$Toast = New-Object Windows.UI.Notifications.ToastNotification $Xml; "
            "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
            "'AutoQB.UI').Show($Toast)";
        // The PowerShell script is ASCII; encode each character as UTF-16LE.
        std::string encoded_input;
        encoded_input.reserve(script.size() * 2);
        for (char ch : script) {
            encoded_input.push_back(ch);
            encoded_input.push_back('\0');
        }
        return "powershell -NoProfile -NonInteractive -EncodedCommand " +
               base64_encode(encoded_input);
    }
    if (platform.starts_with("darwin")) {
        std::string apple_body;
        for (char ch : safe_body) {
            if (ch == '\\') apple_body += "\\\\";
            else if (ch == '"') apple_body += "\\\"";
            else apple_body.push_back(ch);
        }
        std::string apple_title;
        for (char ch : safe_title) {
            if (ch == '\\') apple_title += "\\\\";
            else if (ch == '"') apple_title += "\\\"";
            else apple_title.push_back(ch);
        }
        return "osascript -e " + shell_single_quote(
            "display notification \"" + apple_body + "\" with title \"" + apple_title + "\"");
    }
    return "notify-send -a auto-qb -u " + std::string(urgent ? "critical" : "normal") +
           " " + shell_single_quote(safe_title) + " " + shell_single_quote(safe_body);
}

NotifyChannelFactory default_notify_channel_factory() {
    return [](const contracts::NotifyConfigView&) {
        return std::make_unique<ProcessNotifyChannel>();
    };
}

void NotifyLogBridge::Sink::sink_it_(const spdlog::details::log_msg& msg) {
    const std::string logger(msg.logger_name.data(), msg.logger_name.size());
    const auto level_view = spdlog::level::to_string_view(msg.level);
    std::string level(level_view.data(), level_view.size());
    std::transform(level.begin(), level.end(), level.begin(),
                   [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
    const std::string message(msg.payload.data(), msg.payload.size());
    try {
        module_.dispatch_log(logger, level, message);
    } catch (...) {
        // A notification failure must never break the logging path.
    }
}

NotifyLogBridge::NotifyLogBridge(NotifyModule& module)
    : sink_(std::make_shared<Sink>(module)) {
    logger_ = spdlog::default_logger();
    // This spdlog build exposes sinks() directly (same seam as platform::init_logging).
    if (auto logger = logger_.lock()) logger->sinks().push_back(sink_);
}

NotifyLogBridge::~NotifyLogBridge() {
    auto logger = logger_.lock();
    if (!logger) return;
    auto& sinks = logger->sinks();
    sinks.erase(std::remove(sinks.begin(), sinks.end(), sink_), sinks.end());
}

NotifyModule::NotifyModule(contracts::NotifyConfigView config,
                           NotifyChannelFactory channel_factory)
    : config_(std::move(config)),
      factory_(std::move(channel_factory) ? std::move(channel_factory)
                                         : default_notify_channel_factory()) {}

NotifyModule::~NotifyModule() { stop(); }

const char* NotifyModule::module_name() { return "notify"; }

void NotifyModule::start(bool dry_run) {
    if (dry_run || handler_) return;
    mount(false);
}

void NotifyModule::stop() { unmount(); }

void NotifyModule::mount(bool force) {
    if (!config_.enabled && !force) return;
    try {
        auto channel = factory_(config_);
        if (!channel) throw NotifyPlatformError("通知渠道工厂返回空渠道");
        auto handler = std::make_shared<NotifyHandler>(
            config_, std::move(channel), minute_of_day_);
        if (monotonic_now_) handler->set_monotonic_clock(monotonic_now_);
        handler_ = std::move(handler);
        last_error_.clear();
    } catch (const std::exception& error) {
        handler_.reset();
        last_error_ = error.what();
        throw;
    }
}

void NotifyModule::unmount() {
    if (!handler_) return;
    handler_->close();
    handler_.reset();
}

NotifyApplyResult NotifyModule::apply_config(const contracts::NotifyConfigView& next) {
    return apply_config(config_, next);
}

NotifyApplyResult NotifyModule::apply_config(
    const contracts::NotifyConfigView& old_config,
    const contracts::NotifyConfigView& next) {
    NotifyApplyResult result;
    result.changed = !configs_equal(old_config, next);
    config_ = next;
    if (!result.changed) {
        result.mounted = handler_ != nullptr;
        return result;
    }

    unmount();
    try {
        // Python parity: a changed section is remounted with force=True, so a
        // session tray switch survives the configuration apply boundary until
        // restart. Disabled persistent config still does not mount on start().
        mount(true);
        result.mounted = handler_ != nullptr;
        result.ok = true;
    } catch (const std::exception& error) {
        result.ok = false;
        result.error = error.what();
        last_error_ = result.error;
    }
    return result;
}

std::optional<bool> NotifyModule::enabled_state() const {
    if (!handler_) return std::nullopt;
    return handler_->enabled();
}

bool NotifyModule::is_enabled() const {
    return handler_ && handler_->enabled();
}

void NotifyModule::set_enabled(bool on) {
    if (handler_) {
        handler_->set_enabled(on);
        return;
    }
    if (!on) return;
    mount(true);
    if (handler_) handler_->set_enabled(true);
}

NotifyApplyResult NotifyModule::try_set_enabled(bool on) {
    try {
        set_enabled(on);
        return {true, handler_ != nullptr, true, {}};
    } catch (const std::exception& error) {
        return {false, false, false, error.what()};
    }
}

bool NotifyModule::dispatch(const NotifyRecord& record) {
    return handler_ && handler_->enqueue(record);
}

bool NotifyModule::dispatch_log(const std::string& logger,
                                const std::string& level,
                                const std::string& message) {
    if (logger.rfind("auto_qb.notify", 0) == 0) return false;
    NotifyRecord record;
    record.logger = logger;
    record.message = message;
    record.level = parse_level(level);
    record.urgent = record.level >= NotifyLevel::Error;
    record.title = "auto-qb " + level;
    return dispatch(record);
}

NotifyLevel NotifyModule::parse_level(const std::string& text) {
    std::string upper = text;
    std::transform(upper.begin(), upper.end(), upper.begin(),
                   [](unsigned char c) { return static_cast<char>(std::toupper(c)); });
    if (upper == "INFO") return NotifyLevel::Info;
    if (upper == "WARNING" || upper == "WARN") return NotifyLevel::Warning;
    // Only INFO/WARNING/ERROR are user-configurable. Unknown, legacy DEBUG and
    // CRITICAL values fail closed to ERROR at the runtime boundary; config
    // validation rejects them before this parser is used by the app.
    return NotifyLevel::Error;
}

bool NotifyModule::configs_equal(const contracts::NotifyConfigView& lhs,
                                 const contracts::NotifyConfigView& rhs) {
    if (lhs.enabled != rhs.enabled || lhs.min_level != rhs.min_level ||
        lhs.quiet_hours != rhs.quiet_hours ||
        lhs.max_per_hour != rhs.max_per_hour ||
        lhs.dedup_window_seconds != rhs.dedup_window_seconds ||
        lhs.channels.size() != rhs.channels.size()) {
        return false;
    }
    for (std::size_t i = 0; i < lhs.channels.size(); ++i) {
        const auto& a = lhs.channels[i];
        const auto& b = rhs.channels[i];
        if (a.type != b.type || a.options != b.options) return false;
    }
    return true;
}

}  // namespace auto_qb::notify
