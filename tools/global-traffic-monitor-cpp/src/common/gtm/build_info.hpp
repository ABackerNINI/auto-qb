// 构建信息: 版本号、源码指纹、工具链。数值在构建时由 scripts/build_info.py 生成。
#pragma once

namespace gtm {

struct BuildInfo {
    const char* version;      // 来自 version.txt, 形如 "0.1.0"
    const char* fingerprint;  // 源码指纹, 64 位小写十六进制
    const char* toolchain;    // 形如 "MSVC 19.38.33130"
};

// 全是编译期常量, 没有动态初始化。
BuildInfo build_info() noexcept;

}  // namespace gtm
