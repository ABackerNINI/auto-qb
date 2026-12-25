#pragma once

#include <algorithm>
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
        out.reserve(std::min(text.size(), max_chars * 4));
        bool previous_space = false;
        std::size_t codepoint_count = 0;

        std::size_t index = 0;
        while (index < text.size() && codepoint_count < max_chars) {
            bool valid = true;
            const std::uint32_t codepoint =
                decode_utf8_codepoint(text, index, valid);
            const bool is_space =
                valid && is_unicode_whitespace(codepoint);

            if (is_space) {
                if (!previous_space && !out.empty()) {
                    out.push_back(' ');
                    ++codepoint_count;
                    previous_space = true;
                }
            } else {
                append_utf8_codepoint(out, codepoint);
                ++codepoint_count;
                previous_space = false;
            }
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
    static bool is_unicode_whitespace(std::uint32_t codepoint) {
        if (codepoint == 0x0020 || (codepoint >= 0x0009 && codepoint <= 0x000D)) {
            return true;
        }
        return (codepoint >= 0x2000 && codepoint <= 0x200A) ||
               codepoint == 0x2028 || codepoint == 0x2029 ||
               codepoint == 0x202F || codepoint == 0x205F ||
               codepoint == 0x3000;
    }

    static std::uint32_t decode_utf8_codepoint(
        const std::string& text, std::size_t& index, bool& valid) {
        valid = true;
        const auto first = static_cast<unsigned char>(text[index]);
        std::size_t length = 1;
        std::uint32_t codepoint = first;

        if (first < 0x80) {
            index += 1;
            return codepoint;
        }
        if ((first & 0xE0) == 0xC0) {
            length = 2;
            codepoint = first & 0x1F;
        } else if ((first & 0xF0) == 0xE0) {
            length = 3;
            codepoint = first & 0x0F;
        } else if ((first & 0xF8) == 0xF0) {
            length = 4;
            codepoint = first & 0x07;
        } else {
            valid = false;
            index += 1;
            return 0xFFFD;
        }

        if (index + length > text.size()) {
            valid = false;
            index = text.size();
            return 0xFFFD;
        }

        for (std::size_t offset = 1; offset < length; ++offset) {
            const auto continuation =
                static_cast<unsigned char>(text[index + offset]);
            if ((continuation & 0xC0) != 0x80) {
                valid = false;
                index += 1;
                return 0xFFFD;
            }
            codepoint = (codepoint << 6) | (continuation & 0x3F);
        }

        const std::uint32_t minimum =
            length == 2 ? 0x80U : length == 3 ? 0x800U : 0x10000U;
        if (codepoint < minimum || codepoint > 0x10FFFFU ||
            (codepoint >= 0xD800U && codepoint <= 0xDFFFU)) {
            valid = false;
            index += 1;
            return 0xFFFD;
        }

        index += length;
        return codepoint;
    }

    static void append_utf8_codepoint(
        std::string& output, std::uint32_t codepoint) {
        if (codepoint < 0x80) {
            output.push_back(static_cast<char>(codepoint));
        } else if (codepoint < 0x800) {
            output.push_back(static_cast<char>(0xC0 | (codepoint >> 6)));
            output.push_back(
                static_cast<char>(0x80 | (codepoint & 0x3F)));
        } else if (codepoint < 0x10000) {
            output.push_back(static_cast<char>(0xE0 | (codepoint >> 12)));
            output.push_back(
                static_cast<char>(0x80 | ((codepoint >> 6) & 0x3F)));
            output.push_back(
                static_cast<char>(0x80 | (codepoint & 0x3F)));
        } else {
            output.push_back(static_cast<char>(0xF0 | (codepoint >> 18)));
            output.push_back(
                static_cast<char>(0x80 | ((codepoint >> 12) & 0x3F)));
            output.push_back(
                static_cast<char>(0x80 | ((codepoint >> 6) & 0x3F)));
            output.push_back(
                static_cast<char>(0x80 | (codepoint & 0x3F)));
        }
    }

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
