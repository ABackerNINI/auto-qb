#include <regex>
#include <string>

#include "doctest/doctest.h"

#include "gtm/build_info.hpp"

namespace {

bool matches(const char* value, const char* pattern) {
    return value != nullptr && std::regex_match(std::string(value), std::regex(pattern));
}

}  // namespace

TEST_CASE("build_info fields follow the --build-info contract") {
    const gtm::BuildInfo info = gtm::build_info();
    CHECK(matches(info.version, R"([0-9]+\.[0-9]+\.[0-9]+)"));
    CHECK(matches(info.fingerprint, R"([0-9a-f]{64})"));
    CHECK(matches(info.toolchain, R"(MSVC [0-9]+\.[0-9]+\.[0-9]+)"));
}

TEST_CASE("build_info returns the same compile-time constants on every call") {
    const gtm::BuildInfo first = gtm::build_info();
    const gtm::BuildInfo second = gtm::build_info();
    CHECK(first.version == second.version);
    CHECK(first.fingerprint == second.fingerprint);
    CHECK(first.toolchain == second.toolchain);
}

TEST_CASE("build_info version is not the placeholder empty value") {
    REQUIRE(gtm::build_info().version != nullptr);
    CHECK(gtm::build_info().version[0] != '\0');
}
