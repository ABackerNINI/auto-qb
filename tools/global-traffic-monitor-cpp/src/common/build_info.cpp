#include "gtm/build_info.hpp"

#include <array>
#include <cstddef>
#include <string_view>

// 构建时生成的头: GTM_BUILD_VERSION / GTM_BUILD_FINGERPRINT(scripts/build_info.py header)。
#include "gtm/build_info_generated.hpp"

#define GTM_STR_(x) #x
#define GTM_STR(x) GTM_STR_(x)

namespace gtm {
namespace {

// _MSC_FULL_VER 自 VS2017 起固定 9 位: MMmmppppp, 拆成 "MM.mm.ppppp"。
template <std::size_t VerLen>
consteval auto make_toolchain() noexcept {
    constexpr std::string_view ver = GTM_STR(_MSC_FULL_VER);
    static_assert(VerLen == 9, "_MSC_FULL_VER 位数变了, 需要更新这里");
    constexpr std::string_view prefix = "MSVC ";
    std::array<char, prefix.size() + VerLen + 2 + 1> out{};  // 两个点 + 结尾 NUL
    std::size_t n = 0;
    for (const char c : prefix) {
        out[n++] = c;
    }
    for (std::size_t i = 0; i < VerLen; ++i) {
        if (i == 2 || i == 4) {
            out[n++] = '.';
        }
        out[n++] = ver[i];
    }
    return out;
}

constexpr auto kToolchain = make_toolchain<sizeof(GTM_STR(_MSC_FULL_VER)) - 1>();

}  // namespace

BuildInfo build_info() noexcept {
    return BuildInfo{GTM_BUILD_VERSION, GTM_BUILD_FINGERPRINT, kToolchain.data()};
}

}  // namespace gtm
