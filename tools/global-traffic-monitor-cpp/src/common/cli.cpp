#include "gtm/cli.hpp"

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include <fcntl.h>
#include <io.h>

#include <string>
#include <string_view>

#include "gtm/build_info.hpp"

namespace gtm::cli {
namespace {

constexpr wchar_t kBuildInfo[] = L"--build-info";
constexpr wchar_t kHelpLong[] = L"--help";
constexpr wchar_t kHelpShort[] = L"-h";

std::string to_utf8(const std::wstring_view text) noexcept {
    if (text.empty()) {
        return {};
    }
    const int size = static_cast<int>(text.size());
    const int needed = WideCharToMultiByte(CP_UTF8, 0, text.data(), size, nullptr, 0, nullptr, nullptr);
    std::string out(static_cast<std::size_t>(needed > 0 ? needed : 0), '\0');
    if (needed > 0) {
        WideCharToMultiByte(CP_UTF8, 0, text.data(), size, out.data(), needed, nullptr, nullptr);
    }
    return out;
}

struct Request {
    int build_info = 0;
    int help = 0;
    bool has_unknown = false;
    std::wstring_view first_unknown{};
};

Request parse(const int argc, wchar_t* argv[]) noexcept {
    Request request;
    for (int i = 1; i < argc; ++i) {
        const std::wstring_view arg = argv[i] != nullptr ? argv[i] : L"";
        if (arg == kBuildInfo) {
            ++request.build_info;
        } else if (arg == kHelpLong || arg == kHelpShort) {
            ++request.help;
        } else if (!request.has_unknown) {
            request.has_unknown = true;
            request.first_unknown = arg;
        }
    }
    return request;
}

int usage_error(std::FILE* err, const char* product, const std::string& reason) noexcept {
    std::fprintf(err, "error: %s\n", reason.c_str());
    print_usage(err, product);
    return kExitUsage;
}

}  // namespace

void print_usage(std::FILE* out, const char* product) noexcept {
    std::fprintf(out, "usage: %s --build-info | --help\n", product);
    std::fputs("\n", out);
    std::fputs("options:\n", out);
    std::fputs("  --build-info   print name, version, source fingerprint and toolchain\n", out);
    std::fputs("  --help, -h     show this help\n", out);
    std::fputs("\n", out);
    std::fputs("exit codes: 0 ok, 1 failure, 2 usage\n", out);
}

void print_build_info(std::FILE* out, const BuildInfo& info, const char* product) noexcept {
    if (out == stdout) {
        // 机器读的输出: 不管 stdout 重定向到哪里, 行尾固定为 LF(Windows 文本模式会写成 CRLF)。
        _setmode(_fileno(stdout), _O_BINARY);
    }
    std::fprintf(out, "name=%s\n", product);
    std::fprintf(out, "version=%s\n", info.version);
    std::fprintf(out, "fingerprint=%s\n", info.fingerprint);
    std::fprintf(out, "toolchain=%s\n", info.toolchain);
}

int run(const int argc, wchar_t* argv[], const char* product, std::FILE* out, std::FILE* err) noexcept {
    const Request request = parse(argc, argv);
    if (request.has_unknown) {
        return usage_error(err, product, "unknown option: " + to_utf8(request.first_unknown));
    }
    if (request.build_info + request.help > 1) {
        return usage_error(err, product, "options cannot be combined");
    }
    if (request.build_info == 1) {
        print_build_info(out, gtm::build_info(), product);
        return kExitOk;
    }
    if (request.help == 1) {
        print_usage(out, product);
        return kExitOk;
    }
    // 没给参数: 运行模式还没实现, 先当用法错误。
    print_usage(err, product);
    return kExitUsage;
}

int run(const int argc, wchar_t* argv[], const char* product) noexcept {
    return run(argc, argv, product, stdout, stderr);
}

}  // namespace gtm::cli
