// 单实例锁: Windows LockFileEx 独占字节锁(进程退出由 OS 释放, 无残留锁阻断重启)。
#include "gtm/orch_platform.hpp"

#include <memory>
#include <string>
#include <vector>

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <aclapi.h>
#include <sddl.h>

namespace gtm::orch {
namespace {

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

bool sid_is_trusted_owner(PSID owner) {
    if (owner == nullptr) {
        return false;
    }
    const std::wstring self = current_user_sid();
    for (const wchar_t* sid_text : {self.c_str(), L"S-1-5-18", L"S-1-5-32-544", L"S-1-5-19"}) {
        PSID allowed = nullptr;
        if (sid_text[0] != L'\0' && ::ConvertStringSidToSidW(sid_text, &allowed) != FALSE) {
            const bool match = ::EqualSid(owner, allowed) != FALSE;
            ::LocalFree(allowed);
            if (match) {
                return true;
            }
        }
    }
    return false;
}

PSECURITY_DESCRIPTOR lock_sd() {
    const std::wstring self = current_user_sid();
    if (self.empty()) {
        return nullptr;
    }
    const std::wstring sddl = L"D:P(A;;FA;;;" + self + L")(A;;FA;;;SY)(A;;FA;;;BA)";
    PSECURITY_DESCRIPTOR raw = nullptr;
    if (::ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl.c_str(), SDDL_REVISION_1, &raw, nullptr) == FALSE) {
        return nullptr;
    }
    return raw;
}

bool verify_regular_lock_file(HANDLE handle, std::string& error) {
    BY_HANDLE_FILE_INFORMATION info{};
    if (::GetFileInformationByHandle(handle, &info) == FALSE) {
        error = "单实例锁文件信息校验失败, Win32 error " + std::to_string(::GetLastError());
        return false;
    }
    if ((info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0 ||
        (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0 || info.nNumberOfLinks != 1) {
        error = "拒绝可疑单实例锁文件 (重解析点/目录/多硬链接)";
        return false;
    }
    PSID owner = nullptr;
    PSECURITY_DESCRIPTOR sd = nullptr;
    const DWORD rc = ::GetSecurityInfo(handle, SE_FILE_OBJECT, OWNER_SECURITY_INFORMATION,
                                       &owner, nullptr, nullptr, nullptr, &sd);
    const bool trusted = rc == ERROR_SUCCESS && sid_is_trusted_owner(owner);
    if (sd != nullptr) {
        ::LocalFree(sd);
    }
    if (!trusted) {
        error = "单实例锁文件属主不可信, 拒绝打开";
        return false;
    }
    return true;
}

class InstanceLockWin32 final : public IInstanceLock {
public:
    explicit InstanceLockWin32(std::wstring path) : path_(std::move(path)) {}

    bool acquire(std::string& error) override {
        if (handle_ != INVALID_HANDLE_VALUE) {
            return true;
        }
        PSECURITY_DESCRIPTOR sd = lock_sd();
        if (sd == nullptr) {
            error = "单实例锁安全描述符创建失败";
            return false;
        }
        SECURITY_ATTRIBUTES sa{};
        sa.nLength = sizeof sa;
        sa.bInheritHandle = FALSE;
        sa.lpSecurityDescriptor = sd;
        // FILE_FLAG_OPEN_REPARSE_POINT: 绝不跟随符号链接/交接点写穿到任意目标文件。
        handle_ = ::CreateFileW(path_.c_str(), GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ,
                                &sa, OPEN_ALWAYS,
                                FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
        ::LocalFree(sd);
        if (handle_ == INVALID_HANDLE_VALUE) {
            error = "单实例锁打开失败, Win32 error " + std::to_string(::GetLastError());
            return false;
        }
        if (!verify_regular_lock_file(handle_, error)) {
            ::CloseHandle(handle_);
            handle_ = INVALID_HANDLE_VALUE;
            return false;
        }
        OVERLAPPED overlapped{};
        if (::LockFileEx(handle_, LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY, 0, 1, 0,
                         &overlapped) == FALSE) {
            const DWORD rc = ::GetLastError();
            ::CloseHandle(handle_);
            handle_ = INVALID_HANDLE_VALUE;
            error = rc == ERROR_LOCK_VIOLATION
                        ? "已有 global-traffic-monitor-cpp 实例在运行 (单实例锁)"
                        : "单实例锁获取失败, Win32 error " + std::to_string(rc);
            return false;
        }
        const std::string pid = std::to_string(::GetCurrentProcessId());
        DWORD written = 0;
        ::WriteFile(handle_, pid.data(), static_cast<DWORD>(pid.size()), &written, nullptr);
        ::SetEndOfFile(handle_);
        error.clear();
        return true;
    }

    void release() override {
        if (handle_ == INVALID_HANDLE_VALUE) {
            return;
        }
        OVERLAPPED overlapped{};
        ::UnlockFileEx(handle_, 0, 1, 0, &overlapped);
        ::CloseHandle(handle_);
        handle_ = INVALID_HANDLE_VALUE;
    }

private:
    std::wstring path_;
    HANDLE handle_ = INVALID_HANDLE_VALUE;
};

}  // namespace

std::unique_ptr<IInstanceLock> make_instance_lock(std::wstring path) {
    return std::make_unique<InstanceLockWin32>(std::move(path));
}

}  // namespace gtm::orch
