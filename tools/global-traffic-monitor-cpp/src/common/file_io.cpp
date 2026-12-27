#include "gtm/file_io.hpp"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <ctime>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <random>
#include <string>
#include <thread>
#include <vector>

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <aclapi.h>
#include <sddl.h>
#endif

namespace gtm {
namespace {

namespace fs = std::filesystem;

std::tm local_tm(std::chrono::system_clock::time_point tp) {
    const auto seconds = std::chrono::duration_cast<std::chrono::seconds>(tp.time_since_epoch()).count();
    std::time_t raw = static_cast<std::time_t>(seconds);
    std::tm result{};
#ifdef _WIN32
    localtime_s(&result, &raw);
#else
    localtime_r(&raw, &result);
#endif
    return result;
}

bool is_leap(int year) noexcept {
    return (year % 4 == 0 && year % 100 != 0) || (year % 400 == 0);
}

int days_in_month(int year, int month) noexcept {
    static constexpr int kDays[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    if (month == 2 && is_leap(year)) {
        return 29;
    }
    return kDays[month - 1];
}

}  // namespace

std::error_code atomic_write_text(std::string_view path, std::string_view text) {
    if (path.empty()) {
        return std::make_error_code(std::errc::invalid_argument);
    }
    return atomic_write_text(fs::path{std::string(path)}.wstring(), text);
}

std::error_code atomic_write_text(std::wstring_view path, std::string_view text) {
    if (path.empty()) {
        return std::make_error_code(std::errc::invalid_argument);
    }
    const fs::path target{std::wstring(path)};
    std::error_code ec;
    const fs::path dir = target.parent_path();
    if (!dir.empty()) {
        fs::create_directories(dir, ec);
        if (ec) {
            return ec;
        }
    }
    static constexpr int kAttempts = 5;
    for (int attempt = 0; attempt < kAttempts; ++attempt) {
        const fs::path tmp = target.wstring() + L".tmp." + std::to_wstring(attempt);
        {
            std::ofstream out(tmp, std::ios::binary | std::ios::trunc);
            if (!out.is_open()) {
                return std::make_error_code(std::errc::io_error);
            }
            out.write(text.data(), static_cast<std::streamsize>(text.size()));
            out.flush();
            if (!out.good()) {
                return std::make_error_code(std::errc::io_error);
            }
        }
        // Windows 读者持句柄时 rename 可能短暂失败(WinError 5), 退避重试。
        fs::rename(tmp, target, ec);
        if (!ec) {
            return {};
        }
        std::error_code cleanup;
        fs::remove(tmp, cleanup);
        if (attempt + 1 < kAttempts) {
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
        }
    }
    return ec;
}

#ifdef _WIN32
std::wstring current_user_sid() {
    HANDLE token = nullptr;
    if (::OpenProcessToken(::GetCurrentProcess(), TOKEN_QUERY, &token) == FALSE) {
        return {};
    }
    DWORD needed = 0;
    ::GetTokenInformation(token, TokenUser, nullptr, 0, &needed);
    std::vector<std::uint8_t> buffer(needed);
    std::wstring sid_text;
    if (needed > 0 && ::GetTokenInformation(token, TokenUser, buffer.data(), needed, &needed) != FALSE) {
        auto* info = reinterpret_cast<TOKEN_USER*>(buffer.data());
        LPWSTR text = nullptr;
        if (::ConvertSidToStringSidW(info->User.Sid, &text) != FALSE) {
            sid_text = text;
            ::LocalFree(text);
        }
    }
    ::CloseHandle(token);
    return sid_text;
}

PSECURITY_DESCRIPTOR private_sd() {
    const std::wstring self = current_user_sid();
    if (self.empty()) {
        return nullptr;  // 取不到当前用户 SID 时 fail-closed
    }
    // D:P: 非继承 DACL, 仅当前用户 + SYSTEM + Administrators 完全控制。
    const std::wstring sddl = L"D:P(A;;FA;;;" + self + L")(A;;FA;;;SY)(A;;FA;;;BA)";
    PSECURITY_DESCRIPTOR raw = nullptr;
    if (::ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl.c_str(), SDDL_REVISION_1, &raw, nullptr) == FALSE) {
        return nullptr;
    }
    return raw;
}

std::error_code write_all_handle(HANDLE handle, std::string_view text) {
    std::size_t done = 0;
    while (done < text.size()) {
        DWORD written = 0;
        const DWORD chunk = static_cast<DWORD>(std::min<std::size_t>(text.size() - done, 1 << 20));
        if (::WriteFile(handle, text.data() + done, chunk, &written, nullptr) == FALSE || written == 0) {
            return std::make_error_code(std::errc::io_error);
        }
        done += written;
    }
    return {};
}

std::wstring random_tmp_token() {
    std::random_device rd;
    static constexpr wchar_t kHex[] = L"0123456789abcdef";
    std::wstring out = L"r";
    for (int i = 0; i < 3; ++i) {
        const std::uint64_t value = (static_cast<std::uint64_t>(rd()) << 32) ^ rd() ^
                                    ::GetTickCount64() ^
                                    (static_cast<std::uint64_t>(::GetCurrentProcessId()) << 16) ^
                                    static_cast<std::uint64_t>(::GetCurrentThreadId());
        for (int shift = 60; shift >= 0; shift -= 4) {
            out.push_back(kHex[(value >> shift) & 0xF]);
        }
    }
    return out;
}

bool handle_owner_trusted(HANDLE handle) {
    PSID owner = nullptr;
    PSECURITY_DESCRIPTOR sd = nullptr;
    const DWORD rc = ::GetSecurityInfo(handle, SE_FILE_OBJECT, OWNER_SECURITY_INFORMATION,
                                       &owner, nullptr, nullptr, nullptr, &sd);
    bool trusted = false;
    if (rc == ERROR_SUCCESS && owner != nullptr) {
        const std::wstring self = current_user_sid();
        for (const wchar_t* sid_text : {self.c_str(), L"S-1-5-18", L"S-1-5-32-544"}) {
            PSID allowed = nullptr;
            if (sid_text[0] != L'\0' && ::ConvertStringSidToSidW(sid_text, &allowed) != FALSE) {
                const bool match = ::EqualSid(owner, allowed) != FALSE;
                ::LocalFree(allowed);
                if (match) {
                    trusted = true;
                    break;
                }
            }
        }
    }
    if (sd != nullptr) {
        ::LocalFree(sd);
    }
    return trusted;
}
#endif

std::error_code atomic_write_text_private(std::wstring_view path, std::string_view text) {
#ifdef _WIN32
    if (path.empty()) {
        return std::make_error_code(std::errc::invalid_argument);
    }
    const fs::path target{std::wstring(path)};
    std::error_code ec;
    const fs::path dir = target.parent_path();
    if (!dir.empty()) {
        fs::create_directories(dir, ec);
        if (ec) {
            return ec;
        }
    }
    PSECURITY_DESCRIPTOR sd = private_sd();
    if (sd == nullptr) {
        return std::make_error_code(std::errc::permission_denied);
    }
    SECURITY_ATTRIBUTES sa{};
    sa.nLength = sizeof sa;
    sa.bInheritHandle = FALSE;
    sa.lpSecurityDescriptor = sd;
    std::error_code last;
    static constexpr int kAttempts = 5;
    for (int attempt = 0; attempt < kAttempts; ++attempt) {
        // 随机临时名 + 新建语义 + 不跟随重解析点: 共享目录下预置符号链接无法劫持写穿。
        const fs::path tmp =
            target.wstring() + L".tmp." + random_tmp_token() + L"." + std::to_wstring(attempt);
        const DWORD pre_attr = ::GetFileAttributesW(tmp.c_str());
        if (pre_attr != INVALID_FILE_ATTRIBUTES) {
            last = (pre_attr & FILE_ATTRIBUTE_REPARSE_POINT) != 0
                       ? std::make_error_code(std::errc::permission_denied)
                       : std::make_error_code(std::errc::file_exists);
            continue;
        }
        HANDLE handle = ::CreateFileW(tmp.c_str(), GENERIC_WRITE, 0, &sa, CREATE_NEW,
                                      FILE_ATTRIBUTE_NORMAL | FILE_FLAG_WRITE_THROUGH |
                                          FILE_FLAG_OPEN_REPARSE_POINT,
                                      nullptr);
        if (handle == INVALID_HANDLE_VALUE) {
            last = std::make_error_code(std::errc::io_error);
        } else {
            BY_HANDLE_FILE_INFORMATION info{};
            const bool safe = ::GetFileInformationByHandle(handle, &info) != FALSE &&
                              (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) == 0 &&
                              (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) == 0 &&
                              info.nNumberOfLinks == 1 && handle_owner_trusted(handle);
            if (!safe) {
                ::CloseHandle(handle);
                std::error_code cleanup;
                fs::remove(tmp, cleanup);
                last = std::make_error_code(std::errc::permission_denied);
                continue;
            }
            last = write_all_handle(handle, text);
            ::CloseHandle(handle);
            if (!last) {
                fs::rename(tmp, target, last);
            }
            if (last) {
                std::error_code cleanup;
                fs::remove(tmp, cleanup);
            }
        }
        if (!last) {
            ::LocalFree(sd);
            return {};
        }
        if (attempt + 1 < kAttempts) {
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
        }
    }
    ::LocalFree(sd);
    return last;
#else
    return atomic_write_text(path, text);
#endif
}

std::string format_local_date(std::chrono::system_clock::time_point tp) {
    const std::tm tm = local_tm(tp);
    char buffer[32];
    std::snprintf(buffer, sizeof buffer, "%04d-%02d-%02d", tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday);
    return buffer;
}

std::string format_local_iso(std::chrono::system_clock::time_point tp) {
    const std::tm tm = local_tm(tp);
    char buffer[64];
    std::snprintf(buffer, sizeof buffer, "%04d-%02d-%02dT%02d:%02d:%02d",
                  tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday,
                  tm.tm_hour, tm.tm_min, tm.tm_sec);
    return buffer;
}

std::optional<std::int64_t> parse_date_ordinal(std::string_view text) {
    if (text.size() != 10 || text[4] != '-' || text[7] != '-') {
        return std::nullopt;
    }
    for (const std::size_t i : {0u, 1u, 2u, 3u, 5u, 6u, 8u, 9u}) {
        if (text[i] < '0' || text[i] > '9') {
            return std::nullopt;
        }
    }
    const int year = (text[0] - '0') * 1000 + (text[1] - '0') * 100 + (text[2] - '0') * 10 + (text[3] - '0');
    const int month = (text[5] - '0') * 10 + (text[6] - '0');
    const int day = (text[8] - '0') * 10 + (text[9] - '0');
    if (year < 1970 || month < 1 || month > 12 || day < 1 || day > days_in_month(year, month)) {
        return std::nullopt;
    }
    std::int64_t days = 0;
    for (int y = 1970; y < year; ++y) {
        days += is_leap(y) ? 366 : 365;
    }
    for (int m = 1; m < month; ++m) {
        days += days_in_month(year, m);
    }
    return days + day - 1;
}

}  // namespace gtm
