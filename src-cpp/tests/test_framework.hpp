#pragma once

#include <iostream>
#include <optional>
#include <string>

namespace auto_qb::test {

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