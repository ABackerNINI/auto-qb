// 3a 纯逻辑单测共用夹具: 临时目录、可控时钟、序列注入。
#pragma once

#include <atomic>
#include <chrono>
#include <cstdint>
#include <ctime>
#include <filesystem>
#include <string>

#include "gtm/sampler.hpp"

namespace gtm::test {

struct TempDir {
    std::filesystem::path path;
    explicit TempDir(const char* tag) {
        static std::atomic<int> counter{0};
        path = std::filesystem::temp_directory_path() /
               ("gtm-cpp-" + std::string(tag) + "-" + std::to_string(counter.fetch_add(1)));
        std::filesystem::remove_all(path);
        std::filesystem::create_directories(path);
    }
    ~TempDir() { std::error_code ec; std::filesystem::remove_all(path, ec); }
    [[nodiscard]] std::string file(const char* name) const { return (path / name).string(); }
};

struct FakeClock {
    double wall = 1766860800.0;  // 可注入起点
    double mono = 1000.0;
    [[nodiscard]] Clock clock() {
        return Clock{[this] { return wall; }, [this] { return mono; }};
    }
    void advance(double seconds) {
        wall += seconds;
        mono += seconds;
    }
};

inline double epoch_for_local_date(const int year, const int month, const int day,
                                   const int hour = 12, const int minute = 0, const int second = 0) {
    std::tm tm{};
    tm.tm_year = year - 1900;
    tm.tm_mon = month - 1;
    tm.tm_mday = day;
    tm.tm_hour = hour;
    tm.tm_min = minute;
    tm.tm_sec = second;
    tm.tm_isdst = -1;
    return static_cast<double>(std::mktime(&tm));
}

inline Snapshot make_snapshot(std::string session_id, std::uint64_t lan_up, std::uint64_t lan_down,
                              std::uint64_t wan_up, std::uint64_t wan_down,
                              std::uint64_t events_lost = 0, std::uint64_t parse_failures = 0) {
    Snapshot s;
    s.session_id = std::move(session_id);
    s.lan_up_bytes = lan_up;
    s.lan_down_bytes = lan_down;
    s.wan_up_bytes = wan_up;
    s.wan_down_bytes = wan_down;
    s.events_lost = events_lost;
    s.parse_failures = parse_failures;
    return s;
}

}  // namespace gtm::test
