#include "gtm/orch_platform.hpp"

#include <array>
#include <string>

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <bcrypt.h>

namespace gtm::orch {

std::string generate_control_token_with_rng(
    const std::function<bool(unsigned char*, std::size_t)>& rng) {
    static constexpr char kAlphabet[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    std::array<unsigned char, 32> bytes{};
    if (!rng || !rng(bytes.data(), bytes.size())) {
        // 加密随机不可用时 fail-fast 由调用方处理; 返回空串让启动报错而非弱密钥。
        return {};
    }
    std::string out;
    out.reserve(43);
    std::size_t buffer = 0;
    int bits = 0;
    for (const unsigned char byte : bytes) {
        buffer = (buffer << 8) | byte;
        bits += 8;
        while (bits >= 6) {
            bits -= 6;
            out.push_back(kAlphabet[(buffer >> bits) & 0x3F]);
        }
    }
    if (bits > 0) {
        out.push_back(kAlphabet[(buffer << (6 - bits)) & 0x3F]);
    }
    return out;
}

std::string generate_control_token() {
    return generate_control_token_with_rng([](unsigned char* data, std::size_t size) {
        return ::BCryptGenRandom(nullptr, data, static_cast<ULONG>(size),
                                 BCRYPT_USE_SYSTEM_PREFERRED_RNG) == 0;
    });
}

}  // namespace gtm::orch
