// HKCU Run 开机自启: 零提权, 命令超 260 字符 fail-fast(不写截断值)。
#include "gtm/orch_platform.hpp"

#include <memory>
#include <string>

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

namespace gtm::orch {
namespace {

std::wstring win_error(DWORD code) {
    return L"Win32 error " + std::to_wstring(code);
}

class RegistryAutostart final : public IRegistry {
public:
    bool is_registered(std::wstring& error) const override {
        HKEY key = nullptr;
        const DWORD rc = ::RegOpenKeyExW(HKEY_CURRENT_USER, kRunKeyPath, 0, KEY_QUERY_VALUE, &key);
        if (rc != ERROR_SUCCESS) {
            error = win_error(rc);
            return false;
        }
        const DWORD type = ::RegQueryValueExW(key, kAutostartValueName, nullptr, nullptr, nullptr, nullptr);
        ::RegCloseKey(key);
        if (type == ERROR_FILE_NOT_FOUND) {
            error.clear();
            return false;
        }
        if (type != ERROR_SUCCESS) {
            error = win_error(type);
        } else {
            error.clear();
        }
        return type == ERROR_SUCCESS;
    }

    bool write(const std::wstring& command, std::wstring& error) override {
        // GTM installer.py: 超长命令必然被截断成不可执行值, 写前直接拒绝。
        if (command.size() > kAutostartCommandMax) {
            error = L"自启命令超过 " + std::to_wstring(kAutostartCommandMax) + L" 字符上限, 拒绝写入";
            return false;
        }
        HKEY key = nullptr;
        DWORD disposition = 0;
        DWORD rc = ::RegCreateKeyExW(HKEY_CURRENT_USER, kRunKeyPath, 0, nullptr, 0,
                                     KEY_SET_VALUE, nullptr, &key, &disposition);
        if (rc != ERROR_SUCCESS) {
            error = win_error(rc);
            return false;
        }
        rc = ::RegSetValueExW(key, kAutostartValueName, 0, REG_SZ,
                              reinterpret_cast<const BYTE*>(command.c_str()),
                              static_cast<DWORD>((command.size() + 1) * sizeof(wchar_t)));
        ::RegCloseKey(key);
        if (rc != ERROR_SUCCESS) {
            error = win_error(rc);
            return false;
        }
        error.clear();
        return true;
    }

    bool remove(std::wstring& error) override {
        HKEY key = nullptr;
        const DWORD rc = ::RegOpenKeyExW(HKEY_CURRENT_USER, kRunKeyPath, 0, KEY_SET_VALUE, &key);
        if (rc == ERROR_FILE_NOT_FOUND) {
            error.clear();
            return true;  // 幂等 no-op
        }
        if (rc != ERROR_SUCCESS) {
            error = win_error(rc);
            return false;
        }
        const DWORD del = ::RegDeleteValueW(key, kAutostartValueName);
        ::RegCloseKey(key);
        if (del != ERROR_SUCCESS && del != ERROR_FILE_NOT_FOUND) {
            error = win_error(del);
            return false;
        }
        error.clear();
        return true;
    }
};

}  // namespace

std::unique_ptr<IRegistry> make_autostart_registry() {
    return std::make_unique<RegistryAutostart>();
}

}  // namespace gtm::orch
