#include "gtm/pipe_auth.hpp"

#include <algorithm>
#include <cstring>
#include <vector>

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <aclapi.h>
#include <bcrypt.h>
#include <sddl.h>

#include "gtm/pipe_protocol.hpp"

namespace gtm::collector {
namespace {

constexpr wchar_t kOrchestratorSidVar[] = L"GTM_PIPE_AUTHORIZED_SID";
constexpr wchar_t kAuthValueName[] = L"Key";
// SY/BA 完全控制, 专用服务 SID/编排层 SID 只读(0x20019 = KEY_READ)。
constexpr const char* kRegistryManagerRights = "0xF003F";
constexpr const char* kRegistryReaderRights = "0x20019";

std::wstring utf8_to_wide(std::string_view text) {
    std::wstring out(text.size(), L'\0');
    for (std::size_t i = 0; i < text.size(); ++i) {
        out[i] = static_cast<wchar_t>(static_cast<unsigned char>(text[i]));
    }
    return out;
}

std::string wide_to_utf8(std::wstring_view text) {
    if (text.empty()) {
        return {};
    }
    const int needed = ::WideCharToMultiByte(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                                              nullptr, 0, nullptr, nullptr);
    std::string out(static_cast<std::size_t>(needed > 0 ? needed : 0), '\0');
    if (needed > 0) {
        ::WideCharToMultiByte(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                              out.data(), needed, nullptr, nullptr);
    }
    return out;
}

std::wstring auth_key_subkey() {
    return std::wstring(L"SYSTEM\\CurrentControlSet\\Services\\") + kServiceName + L"\\PipeAuth";
}

std::string registry_error(std::string_view what, LSTATUS status) {
    return std::string(what) + ", Win32=" + std::to_string(status);
}

}  // namespace

std::wstring service_sid_string(const std::wstring_view service_name) {
    const std::wstring account = std::wstring(L"NT SERVICE\\") + std::wstring(service_name);
    DWORD sid_size = 0;
    DWORD domain_size = 0;
    SID_NAME_USE sid_type = SidTypeUnknown;
    if (::LookupAccountNameW(nullptr, account.c_str(), nullptr, &sid_size, nullptr, &domain_size,
                             &sid_type) != FALSE ||
        ::GetLastError() != ERROR_INSUFFICIENT_BUFFER) {
        return {};
    }
    std::vector<std::uint8_t> sid_buffer(sid_size);
    std::vector<wchar_t> domain(domain_size);
    PSID sid = sid_buffer.data();
    if (::LookupAccountNameW(nullptr, account.c_str(), sid, &sid_size, domain.data(), &domain_size,
                             &sid_type) == FALSE) {
        return {};
    }
    LPWSTR text = nullptr;
    std::wstring out;
    if (::ConvertSidToStringSidW(sid, &text)) {
        out = text;
        ::LocalFree(text);
    }
    return out;
}

std::wstring collector_service_sid_string() {
    return service_sid_string(kServiceName);
}

std::wstring orchestrator_sid_string() {
    const DWORD size = ::GetEnvironmentVariableW(kOrchestratorSidVar, nullptr, 0);
    if (size == 0 || size > 256) {
        return {};
    }
    std::wstring sid(size - 1, L'\0');
    if (::GetEnvironmentVariableW(kOrchestratorSidVar, sid.data(), size) != size - 1) {
        return {};
    }
    PSID psid = nullptr;
    if (!::ConvertStringSidToSidW(sid.c_str(), &psid)) {
        return {};  // 非法配置 fail-closed
    }
    LPWSTR canonical = nullptr;
    std::wstring out;
    if (::ConvertSidToStringSidW(psid, &canonical)) {
        out = canonical;
        ::LocalFree(canonical);
    }
    ::LocalFree(psid);
    return out;
}

std::wstring resolve_key_subkey(const PipeAuthKeyOps& ops) {
    return ops.subkey.empty() ? auth_key_subkey() : ops.subkey;
}

std::vector<std::uint8_t> load_pipe_auth_key_with_ops(const PipeAuthKeyOps& ops) {
    HKEY key = nullptr;
    if (::RegOpenKeyExW(ops.root, resolve_key_subkey(ops).c_str(), 0, KEY_READ, &key) !=
        ERROR_SUCCESS) {
        return {};
    }
    DWORD type = 0;
    DWORD size = 0;
    LSTATUS status = ::RegQueryValueExW(key, kAuthValueName, nullptr, &type, nullptr, &size);
    std::vector<std::uint8_t> out;
    if (status == ERROR_SUCCESS && type == REG_BINARY && size == kPipeAuthKeyBytes) {
        out.resize(size);
        status = ::RegQueryValueExW(key, kAuthValueName, nullptr, &type, out.data(), &size);
        if (status != ERROR_SUCCESS || type != REG_BINARY || size != kPipeAuthKeyBytes) {
            out.clear();
        }
    }
    ::RegCloseKey(key);
    return out;
}

std::vector<std::uint8_t> load_pipe_auth_key() {
    return load_pipe_auth_key_with_ops({});
}

LSTATUS apply_registry_protected_dacl(HKEY key, PACL dacl) {
    // 句柄版设置: 不拼 "HKLM\..." / "MACHINE\..." 对象名, 避免 SE_REGISTRY_KEY 字面量坑。
    return ::SetSecurityInfo(key, SE_REGISTRY_KEY,
                             DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                             nullptr, nullptr, dacl, nullptr);
}

std::string pipe_auth_registry_sddl(const std::wstring_view service_sid,
                                    const std::wstring_view orchestrator_sid) {
    std::string sddl = std::string("D:P(A;;") + kRegistryManagerRights + ";;;SY)" +
                       "(A;;" + kRegistryManagerRights + ";;;BA)" +
                       "(A;;" + kRegistryReaderRights + ";;;" + wide_to_utf8(service_sid) + ")";
    if (!orchestrator_sid.empty() && orchestrator_sid != service_sid) {
        sddl += std::string("(A;;") + kRegistryReaderRights + ";;;" +
                wide_to_utf8(orchestrator_sid) + ")";
    }
    return sddl;
}

bool ensure_pipe_auth_key(std::wstring& error) {
    return ensure_pipe_auth_key_with_ops(error, {});
}

bool ensure_pipe_auth_key_with_ops(std::wstring& error, const PipeAuthKeyOps& ops) {
    const std::wstring service_sid =
        ops.service_sid ? ops.service_sid() : collector_service_sid_string();
    if (service_sid.empty()) {
        error = L"collector service SID is unavailable (install service SID info first)";
        return false;
    }
    const std::wstring subkey = resolve_key_subkey(ops);
    DWORD disposition = 0;
    HKEY key = nullptr;
    LSTATUS status = ::RegCreateKeyExW(ops.root, subkey.c_str(), 0, nullptr,
                                       REG_OPTION_NON_VOLATILE, KEY_ALL_ACCESS, nullptr, &key,
                                       &disposition);
    if (status != ERROR_SUCCESS) {
        error = utf8_to_wide(registry_error("RegCreateKeyExW failed", status));
        return false;
    }
    const bool created = disposition == REG_CREATED_NEW_KEY;
    const auto rollback = [&]() {
        ::RegCloseKey(key);
        if (created) {
            (void)::RegDeleteTreeW(ops.root, subkey.c_str());
        }
    };

    // 先以受保护 DACL 收窄键, 再写入共享密钥; 避免 DACL 失败时残留宽松 ACL 的密钥。
    const std::wstring orchestrator =
        ops.orchestrator_sid ? ops.orchestrator_sid() : orchestrator_sid_string();
    PSECURITY_DESCRIPTOR sd = nullptr;
    if (::ConvertStringSecurityDescriptorToSecurityDescriptorW(
            utf8_to_wide(pipe_auth_registry_sddl(service_sid, orchestrator)).c_str(),
            SDDL_REVISION_1, &sd, nullptr) == FALSE) {
        rollback();
        error = L"ConvertStringSecurityDescriptorToSecurityDescriptorW failed for pipe auth key";
        return false;
    }
    BOOL dacl_present = FALSE;
    PACL dacl = nullptr;
    BOOL defaulted = FALSE;
    if (::GetSecurityDescriptorDacl(sd, &dacl_present, &dacl, &defaulted) == FALSE ||
        dacl_present == FALSE || dacl == nullptr) {
        ::LocalFree(sd);
        rollback();
        error = L"pipe auth security descriptor has no DACL";
        return false;
    }
    const auto apply_dacl = ops.apply_dacl
                                ? ops.apply_dacl
                                : std::function<LSTATUS(HKEY, PACL)>(apply_registry_protected_dacl);
    status = apply_dacl ? apply_dacl(key, dacl) : apply_registry_protected_dacl(key, dacl);
    ::LocalFree(sd);
    if (status != ERROR_SUCCESS) {
        rollback();
        error = utf8_to_wide(registry_error("SetSecurityInfo(SE_REGISTRY_KEY) failed", status));
        return false;
    }

    DWORD type = 0;
    DWORD size = 0;
    status = ::RegQueryValueExW(key, kAuthValueName, nullptr, &type, nullptr, &size);
    if (status != ERROR_SUCCESS || type != REG_BINARY || size != kPipeAuthKeyBytes) {
        std::vector<std::uint8_t> fresh;
        if (ops.generate_key) {
            fresh = ops.generate_key();
            if (fresh.size() != kPipeAuthKeyBytes) {
                rollback();
                error = L"injected pipe auth key generator returned invalid size";
                return false;
            }
        } else {
            fresh.resize(kPipeAuthKeyBytes);
            if (FAILED(::BCryptGenRandom(nullptr, fresh.data(), static_cast<ULONG>(fresh.size()),
                                         BCRYPT_USE_SYSTEM_PREFERRED_RNG))) {
                rollback();
                error = L"BCryptGenRandom failed for pipe auth key";
                return false;
            }
        }
        status = ::RegSetValueExW(key, kAuthValueName, 0, REG_BINARY, fresh.data(),
                                  static_cast<DWORD>(fresh.size()));
        if (status != ERROR_SUCCESS) {
            rollback();
            error = utf8_to_wide(registry_error("RegSetValueExW failed", status));
            return false;
        }
    }
    ::RegCloseKey(key);
    return true;
}

std::vector<std::uint8_t> pipe_auth_mac(const std::span<const std::uint8_t> key,
                                        const std::string_view domain,
                                        const std::span<const std::uint8_t> client_nonce,
                                        const std::span<const std::uint8_t> server_nonce) {
    if (key.size() != kPipeAuthKeyBytes || client_nonce.size() != kPipeAuthNonceBytes ||
        server_nonce.size() != kPipeAuthNonceBytes) {
        return {};
    }
    BCRYPT_ALG_HANDLE alg = nullptr;
    if (FAILED(::BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, nullptr,
                                             BCRYPT_ALG_HANDLE_HMAC_FLAG))) {
        return {};
    }
    BCRYPT_HASH_HANDLE hash = nullptr;
    std::vector<std::uint8_t> mac(kPipeAuthMacBytes);
    bool ok = false;
    if (SUCCEEDED(::BCryptCreateHash(alg, &hash, nullptr, 0,
                                     const_cast<PUCHAR>(key.data()),
                                     static_cast<ULONG>(key.size()), 0))) {
        const auto feed = [&](const void* data, const std::size_t length) {
            return SUCCEEDED(::BCryptHashData(
                hash, const_cast<PUCHAR>(static_cast<const std::uint8_t*>(data)),
                static_cast<ULONG>(length), 0));
        };
        ok = feed(domain.data(), domain.size()) && feed(client_nonce.data(), client_nonce.size()) &&
             feed(server_nonce.data(), server_nonce.size()) &&
             SUCCEEDED(::BCryptFinishHash(hash, mac.data(), static_cast<ULONG>(mac.size()), 0));
        ::BCryptDestroyHash(hash);
    }
    ::BCryptCloseAlgorithmProvider(alg, 0);
    return ok ? mac : std::vector<std::uint8_t>{};
}

bool pipe_auth_equal(const std::span<const std::uint8_t> lhs,
                     const std::span<const std::uint8_t> rhs) {
    if (lhs.size() != rhs.size()) {
        return false;
    }
    std::uint8_t diff = 0;
    for (std::size_t i = 0; i < lhs.size(); ++i) {
        diff |= static_cast<std::uint8_t>(lhs[i] ^ rhs[i]);
    }
    return diff == 0;
}

bool make_pipe_auth_nonce(std::array<std::uint8_t, kPipeAuthNonceBytes>& out) {
    return SUCCEEDED(::BCryptGenRandom(nullptr, out.data(), static_cast<ULONG>(out.size()),
                                       BCRYPT_USE_SYSTEM_PREFERRED_RNG));
}

}  // namespace gtm::collector
