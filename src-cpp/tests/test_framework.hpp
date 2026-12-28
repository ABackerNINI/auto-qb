#pragma once

#include <atomic>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <iostream>
#include <mutex>
#include <optional>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

#if defined(_WIN32)
#include <process.h>
#else
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace auto_qb::test {

inline int current_process_id() {
#if defined(_WIN32)
    return static_cast<int>(_getpid());
#else
    return static_cast<int>(::getpid());
#endif
}

// Process-exit cleanup for temp directories returned as raw paths by test
// helpers (ScopedTempDir still removes its directory as soon as it goes out of
// scope; the registry is a safety net for helpers that outlive one scope).
class TempDirRegistry {
public:
    static TempDirRegistry& instance() {
        static TempDirRegistry registry;
        return registry;
    }
    void add(const std::filesystem::path& path) {
        std::lock_guard<std::mutex> lock(mutex_);
        paths_.push_back(path);
    }
    ~TempDirRegistry() {
        for (const auto& path : paths_) {
            std::error_code ec;
            std::filesystem::remove_all(path, ec);
        }
    }

private:
    std::mutex mutex_;
    std::vector<std::filesystem::path> paths_;
};

// Per-process unique temp directory root. The name mixes pid, an in-process
// monotonic sequence, a monotonic clock stamp and random bits so two ctest
// processes (e.g. two clones on the same machine) never share a path and can
// never remove each other's test state. Creation is exclusive (never reuses a
// pre-existing directory or symlink) and owner-only on POSIX.
inline std::filesystem::path make_temp_dir(const std::string& label) {
    static std::atomic<std::uint64_t> sequence{0};
    std::random_device rd;
    const auto base = std::filesystem::temp_directory_path();
    for (int attempt = 0; attempt < 16; ++attempt) {
        const auto nonce =
            (static_cast<std::uint64_t>(rd()) << 32) ^ static_cast<std::uint64_t>(rd());
        const auto stamp = static_cast<std::uint64_t>(
            std::chrono::steady_clock::now().time_since_epoch().count());
        const auto name = label + "-p" + std::to_string(current_process_id()) + "-" +
                          std::to_string(sequence.fetch_add(1, std::memory_order_relaxed)) +
                          "-" + std::to_string(stamp) + "-" + std::to_string(nonce);
        const auto path = base / name;
        std::error_code ec;
        if (!std::filesystem::create_directory(path, ec) || ec) continue;
#ifndef _WIN32
        ::chmod(path.c_str(), 0700);
#endif
        TempDirRegistry::instance().add(path);
        return path;
    }
    throw std::runtime_error("cannot create unique temp dir for " + label);
}

// RAII wrapper for a unique temp directory: cleans up on scope exit, including
// when a CHECK fails or an exception is thrown.
class ScopedTempDir {
public:
    explicit ScopedTempDir(const std::string& label) : path_(make_temp_dir(label)) {}
    ~ScopedTempDir() {
        std::error_code ec;
        std::filesystem::remove_all(path_, ec);
    }
    ScopedTempDir(const ScopedTempDir&) = delete;
    ScopedTempDir& operator=(const ScopedTempDir&) = delete;
    ScopedTempDir(ScopedTempDir&&) = delete;
    ScopedTempDir& operator=(ScopedTempDir&&) = delete;

    const std::filesystem::path& path() const { return path_; }
    std::string string() const { return path_.string(); }
    std::filesystem::path operator/(const std::filesystem::path& child) const {
        return path_ / child;
    }

private:
    std::filesystem::path path_;
};

template <typename T>
inline std::ostream& operator<<(std::ostream& os, const std::optional<T>& value) {
    if (value.has_value()) return os << *value;
    return os << "nullopt";
}

inline int& failures() {
    static int count = 0;
    return count;
}

inline void check(bool condition, const char* expr, const char* file, int line) {
    if (!condition) {
        std::cerr << "[FAIL] " << file << ":" << line << ": " << expr << "\n";
        ++failures();
    }
}

template <typename A, typename B>
inline void check_eq(const A& actual, const B& expected, const char* actual_expr, const char* expected_expr,
                     const char* file, int line) {
    if (!(actual == expected)) {
        std::cerr << "[FAIL] " << file << ":" << line << ": " << actual_expr << " == " << expected_expr << "\n";
        std::cerr << "       actual: " << actual << "\n       expected: " << expected << "\n";
        ++failures();
    }
}

inline int finish(const char* name) {
    if (failures() == 0) {
        std::cout << "[PASS] " << name << "\n";
        return 0;
    }
    std::cerr << "[FAIL] " << name << ": " << failures() << " assertion(s)\n";
    return 1;
}

}  // namespace auto_qb::test

#define CHECK(cond) ::auto_qb::test::check((cond), #cond, __FILE__, __LINE__)
#define CHECK_EQ(actual, expected) \
    ::auto_qb::test::check_eq((actual), (expected), #actual, #expected, __FILE__, __LINE__)