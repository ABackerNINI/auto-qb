#pragma once

#include <algorithm>
#include <cctype>
#include <cstddef>
#include <cstdint>
#include <chrono>
#include <deque>
#include <functional>
#include <mutex>
#include <regex>
#include <string>
#include <utility>
#include <vector>

namespace auto_qb::contracts {

struct ErrorEvent {
    std::uint64_t seq = 0;
    double ts = 0.0;
    std::string level;
    std::string title;
    std::string detail;
    std::string src;
};

// Thread-safe bounded warning/error ring. Sequence is monotonic for the
// process lifetime; overflow drops the oldest event. Free-text fields are
// sanitized before storage so credentials cannot reach the Web API.
class ErrorEventRing {
public:
    static constexpr std::size_t kDefaultCapacity = 200;
    static constexpr std::size_t kTitleMax = 80;
    static constexpr std::size_t kDetailMax = 500;
    static constexpr std::size_t kSourceMax = 120;

    explicit ErrorEventRing(
        std::size_t capacity = kDefaultCapacity,
        std::function<double()> clock = {})
        : capacity_(capacity == 0 ? kDefaultCapacity : capacity),
          clock_(std::move(clock)) {}

    std::uint64_t append(const std::string& level,
                         const std::string& title,
                         const std::string& detail,
                         const std::string& src) {
        ErrorEvent event;
        event.level = compact(sanitize(level), kSourceMax);
        event.src = compact(sanitize(src), kSourceMax);
        event.title = compact(sanitize(title), kTitleMax);
        event.detail = compact(sanitize(detail), kDetailMax);

        if (event.title.empty()) {
            event.title = event.src.empty() ? "error" : event.src;
        }
        if (event.detail.empty()) event.detail = event.title;
        if (event.level.empty()) event.level = "ERROR";
        std::transform(event.level.begin(), event.level.end(),
                       event.level.begin(),
                       [](unsigned char ch) {
                           return static_cast<char>(std::toupper(ch));
                       });

        std::lock_guard<std::mutex> lock(mutex_);
        event.seq = next_seq_++;
        event.ts = clock_ ? clock_() : default_clock();
        events_.push_back(std::move(event));
        while (events_.size() > capacity_) events_.pop_front();
        return event.seq;
    }

    std::pair<std::vector<ErrorEvent>, std::uint64_t> since(
        std::uint64_t after) const {
        std::vector<ErrorEvent> result;
        std::uint64_t last = 0;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            last = next_seq_ - 1;
            result.reserve(events_.size());
            for (const ErrorEvent& event : events_) {
                if (event.seq > after) result.push_back(event);
            }
        }
        return {std::move(result), last};
    }

    std::vector<ErrorEvent> latest(std::size_t limit) const {
        if (limit == 0) return {};
        std::vector<ErrorEvent> result;
        std::lock_guard<std::mutex> lock(mutex_);
        const std::size_t count = std::min(limit, events_.size());
        result.reserve(count);
        auto begin = events_.end() - static_cast<std::ptrdiff_t>(count);
        for (auto it = begin; it != events_.end(); ++it) {
            result.push_back(*it);
        }
        return result;
    }

    std::size_t size() const {
        std::lock_guard<std::mutex> lock(mutex_);
        return events_.size();
    }

    std::uint64_t last_seq() const {
        std::lock_guard<std::mutex> lock(mutex_);
        return next_seq_ - 1;
    }

    static std::string compact(std::string text, std::size_t max_chars) {
        std::string out;
        out.reserve(std::min(text.size(), max_chars));
        bool previous_space = false;
        for (char raw : text) {
            const unsigned char ch = static_cast<unsigned char>(raw);
            if (std::isspace(ch)) {
                if (!previous_space && !out.empty()) out.push_back(' ');
                previous_space = true;
            } else {
                out.push_back(raw);
                previous_space = false;
            }
            if (out.size() >= max_chars) break;
        }
        while (!out.empty() && out.back() == ' ') out.pop_back();
        return out;
    }

    static std::string sanitize(std::string text) {
        static const std::regex credential_value(
            R"((password|passwd|pwd|token|secret|api[_-]?key|access[_-]?key|authorization|auth|cookie|sessionid|passkey|authkey)(\s*[:=]\s*(Bearer\s+)?["']?)([^"'\s,&}]+))",
            std::regex::icase);
        static const std::regex url_userinfo(
            R"(://[^/\s:@]+:[^/\s@]+@)",
            std::regex::icase);

        text = std::regex_replace(text, credential_value, "$1$2***");
        text = std::regex_replace(text, url_userinfo, "://***:***@");
        return text;
    }

private:
    static double default_clock() {
        return std::chrono::duration<double>(
                   std::chrono::system_clock::now().time_since_epoch())
            .count();
    }

    std::size_t capacity_;
    std::function<double()> clock_;
    mutable std::mutex mutex_;
    std::deque<ErrorEvent> events_;
    std::uint64_t next_seq_ = 1;
};

}  // namespace auto_qb::contracts
