#include <array>
#include <set>
#include <string>

#include "doctest/doctest.h"

#include "gtm/orch_platform.hpp"

namespace {

bool is_url_safe_base64(const std::string& text) {
    if (text.size() != 43) {
        return false;
    }
    for (const char ch : text) {
        const bool ok = (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') ||
                        (ch >= '0' && ch <= '9') || ch == '-' || ch == '_';
        if (!ok) {
            return false;
        }
    }
    return text.find('=') == std::string::npos;
}

}  // namespace

TEST_CASE("generate_control_token produces 43-char URL-safe base64 and is unique") {
    std::set<std::string> seen;
    for (int i = 0; i < 100; ++i) {
        const auto token = gtm::orch::generate_control_token();
        REQUIRE_MESSAGE(is_url_safe_base64(token), "invalid token: " << token);
        CHECK(seen.insert(token).second);
    }
}

TEST_CASE("generate_control_token_with_rng fails closed on RNG failure and encodes deterministically") {
    CHECK(gtm::orch::generate_control_token_with_rng(nullptr).empty());
    CHECK(gtm::orch::generate_control_token_with_rng([](unsigned char*, std::size_t) { return false; }).empty());

    std::array<unsigned char, 32> zeros{};
    const auto encoded = gtm::orch::generate_control_token_with_rng(
        [&](unsigned char* out, std::size_t size) {
            if (size != zeros.size()) return false;
            for (std::size_t i = 0; i < size; ++i) out[i] = zeros[i];
            return true;
        });
    CHECK(encoded == std::string(43, 'A'));
    CHECK(is_url_safe_base64(encoded));
}
