#include <array>
#include <atomic>
#include <cstdint>
#include <cstdio>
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

#include "doctest/doctest.h"

#include "gtm/pipe_auth.hpp"
#include "gtm/pipe_server.hpp"

namespace {

std::wstring sid_text(PSID sid) {
    LPWSTR text = nullptr;
    std::wstring out;
    if (::ConvertSidToStringSidW(sid, &text)) {
        out = text;
        ::LocalFree(text);
    }
    return out;
}

std::wstring unique_auth_test_subkey() {
    static std::atomic<std::uint32_t> counter{0};
    return L"Software\\GtmPipeAuthTest\\" + std::to_wstring(::GetCurrentProcessId()) + L"-" +
           std::to_wstring(counter.fetch_add(1));
}

struct TestSubkeyGuard {
    std::wstring subkey;
    explicit TestSubkeyGuard(std::wstring key) : subkey(std::move(key)) {
        (void)::RegDeleteTreeW(HKEY_CURRENT_USER, subkey.c_str());
    }
    ~TestSubkeyGuard() { (void)::RegDeleteTreeW(HKEY_CURRENT_USER, subkey.c_str()); }
};

struct EnvVarGuard {
    std::wstring name;
    std::wstring saved;
    explicit EnvVarGuard(std::wstring var) : name(std::move(var)) {
        const DWORD size = ::GetEnvironmentVariableW(name.c_str(), nullptr, 0);
        if (size > 0) {
            saved.resize(size - 1, L'\0');
            (void)::GetEnvironmentVariableW(name.c_str(), saved.data(), size);
        }
    }
    ~EnvVarGuard() { (void)::SetEnvironmentVariableW(name.c_str(), saved.empty() ? nullptr : saved.c_str()); }
};

std::wstring current_user_sid_string() {
    HANDLE token = nullptr;
    if (!::OpenProcessToken(::GetCurrentProcess(), TOKEN_QUERY, &token)) {
        return {};
    }
    DWORD needed = 0;
    ::GetTokenInformation(token, TokenUser, nullptr, 0, &needed);
    std::vector<std::uint8_t> buffer(needed);
    TOKEN_USER* user = reinterpret_cast<TOKEN_USER*>(buffer.data());
    std::wstring out;
    if (::GetTokenInformation(token, TokenUser, user, needed, &needed) != FALSE) {
        out = sid_text(user->User.Sid);
    }
    ::CloseHandle(token);
    return out;
}

// 为无提权重复安装用例放行当前测试身份: 模拟提权管理员在受保护 DACL 中拥有写权限。
LSTATUS allow_current_user_full_control(HKEY key, PACL) {
    const std::wstring sddl = L"D:P(A;;FA;;;" + current_user_sid_string() + L")";
    PSECURITY_DESCRIPTOR sd = nullptr;
    if (::ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl.c_str(), SDDL_REVISION_1, &sd, nullptr) == FALSE) {
        return ERROR_INVALID_SECURITY_DESCR;
    }
    BOOL present = FALSE;
    PACL dacl = nullptr;
    BOOL defaulted = FALSE;
    if (::GetSecurityDescriptorDacl(sd, &present, &dacl, &defaulted) == FALSE ||
        !present || dacl == nullptr) {
        ::LocalFree(sd);
        return ERROR_INVALID_SECURITY_DESCR;
    }
    const LSTATUS status = ::SetSecurityInfo(key, SE_REGISTRY_KEY,
                                             DACL_SECURITY_INFORMATION |
                                                 PROTECTED_DACL_SECURITY_INFORMATION,
                                             nullptr, nullptr, dacl, nullptr);
    ::LocalFree(sd);
    return status;
}

}  // namespace

TEST_CASE("pipe auth HMAC domain separation, nonce randomness and constant-time equality") {
    const std::vector<std::uint8_t> key(gtm::collector::kPipeAuthKeyBytes, 0x5A);
    std::array<std::uint8_t, gtm::collector::kPipeAuthNonceBytes> client_nonce{};
    std::array<std::uint8_t, gtm::collector::kPipeAuthNonceBytes> server_nonce{};
    for (std::size_t i = 0; i < client_nonce.size(); ++i) {
        client_nonce[i] = static_cast<std::uint8_t>(i);
        server_nonce[i] = static_cast<std::uint8_t>(i + 1);
    }
    const auto server_mac =
        gtm::collector::pipe_auth_mac(key, gtm::collector::kPipeAuthServerDomain,
                                      client_nonce, server_nonce);
    const auto client_mac =
        gtm::collector::pipe_auth_mac(key, gtm::collector::kPipeAuthClientDomain,
                                      client_nonce, server_nonce);
    REQUIRE(server_mac.size() == gtm::collector::kPipeAuthMacBytes);
    REQUIRE(client_mac.size() == gtm::collector::kPipeAuthMacBytes);
    // 域分离: 客户端 MAC 不能冒充服务端 MAC
    CHECK_FALSE(gtm::collector::pipe_auth_equal(server_mac, client_mac));
    CHECK(gtm::collector::pipe_auth_equal(
        server_mac,
        gtm::collector::pipe_auth_mac(key, gtm::collector::kPipeAuthServerDomain,
                                      client_nonce, server_nonce)));
    auto forged = server_mac;
    forged[0] ^= 1;
    CHECK_FALSE(gtm::collector::pipe_auth_equal(server_mac, forged));
    CHECK_FALSE(gtm::collector::pipe_auth_equal(server_mac, std::vector<std::uint8_t>{}));
    CHECK(gtm::collector::pipe_auth_mac(std::vector<std::uint8_t>(8, 0),
                                        gtm::collector::kPipeAuthServerDomain,
                                        client_nonce, server_nonce).empty());

    std::array<std::uint8_t, gtm::collector::kPipeAuthNonceBytes> nonce1{};
    std::array<std::uint8_t, gtm::collector::kPipeAuthNonceBytes> nonce2{};
    REQUIRE(gtm::collector::make_pipe_auth_nonce(nonce1));
    REQUIRE(gtm::collector::make_pipe_auth_nonce(nonce2));
    CHECK_FALSE(gtm::collector::pipe_auth_equal(nonce1, nonce2));
    // 默认密钥读取要么空(fail-closed), 要么恰为 32 字节
    const auto loaded = gtm::collector::load_pipe_auth_key();
    const bool valid_key = loaded.empty() || loaded.size() == gtm::collector::kPipeAuthKeyBytes;
    CHECK(valid_key);
}

TEST_CASE("pipe auth registry SDDL is protected and splits manager/reader rights") {
    const std::wstring service_sid = L"S-1-5-80-1234567890-1234567890-1234567890-1234567890";
    const std::string sddl = gtm::collector::pipe_auth_registry_sddl(service_sid, L"S-1-5-11");
    CHECK(sddl.rfind("D:P", 0) == 0);
    CHECK(sddl.find("(A;;0xF003F;;;SY)") != std::string::npos);
    CHECK(sddl.find("(A;;0xF003F;;;BA)") != std::string::npos);
    CHECK(sddl.find("(A;;0x20019;;;S-1-5-80-1234567890-1234567890-1234567890-1234567890)") !=
          std::string::npos);
    CHECK(sddl.find("(A;;0x20019;;;S-1-5-11)") != std::string::npos);
    CHECK(sddl.find("AU") == std::string::npos);
    // 仅 SY/BA 可写密钥; 服务 SID 与编排层 SID 只读
    CHECK(sddl.find("(A;;0xF003F;;;S-1-5-80-") == std::string::npos);
    // 同 SID 不重复加 ACE
    CHECK(gtm::collector::pipe_auth_registry_sddl(service_sid, service_sid) ==
          gtm::collector::pipe_auth_registry_sddl(service_sid));
}

TEST_CASE("pipe auth key setup writes 32-byte key under protected DACL and is idempotent") {
    const TestSubkeyGuard guard(unique_auth_test_subkey());
    const std::wstring service_sid = L"S-1-5-80-1234567890-1234567890-1234567890-1234567890";
    const std::vector<std::uint8_t> fixed_key(gtm::collector::kPipeAuthKeyBytes, 0x5A);
    gtm::collector::PipeAuthKeyOps ops;
    ops.root = HKEY_CURRENT_USER;
    ops.subkey = guard.subkey;
    ops.service_sid = [service_sid] { return service_sid; };
    ops.orchestrator_sid = [] { return std::wstring(L"S-1-5-11"); };
    ops.generate_key = [fixed_key] { return fixed_key; };

    std::wstring error;
    REQUIRE(gtm::collector::ensure_pipe_auth_key_with_ops(error, ops));
    CHECK(error.empty());
    CHECK(gtm::collector::load_pipe_auth_key_with_ops(ops) == fixed_key);

    // 非提权无 BA 环境对受保护键仅隐式持有 READ_CONTROL(对象 Owner), 不足 KEY_READ。
    HKEY key = nullptr;
    REQUIRE(::RegOpenKeyExW(HKEY_CURRENT_USER, guard.subkey.c_str(), 0, READ_CONTROL, &key) ==
            ERROR_SUCCESS);
    PACL dacl = nullptr;
    PSECURITY_DESCRIPTOR sd = nullptr;
    REQUIRE(::GetSecurityInfo(key, SE_REGISTRY_KEY, DACL_SECURITY_INFORMATION, nullptr, nullptr,
                              &dacl, nullptr, &sd) == ERROR_SUCCESS);
    SECURITY_DESCRIPTOR_CONTROL control = 0;
    DWORD revision = 0;
    REQUIRE(::GetSecurityDescriptorControl(sd, &control, &revision) != FALSE);
    CHECK((control & SE_DACL_PROTECTED) != 0);
    REQUIRE(dacl != nullptr);
    bool sy_manager = false;
    bool ba_manager = false;
    bool service_reader = false;
    bool orchestrator_reader = false;
    for (WORD i = 0; i < dacl->AceCount; ++i) {
        PACE_HEADER ace = nullptr;
        REQUIRE(::GetAce(dacl, i, reinterpret_cast<LPVOID*>(&ace)) != FALSE);
        if (ace->AceType != ACCESS_ALLOWED_ACE_TYPE) {
            continue;
        }
        auto* allowed = reinterpret_cast<PACCESS_ALLOWED_ACE>(ace);
        const std::wstring sid = sid_text(reinterpret_cast<PSID>(&allowed->SidStart));
        if (sid == L"S-1-5-18") {
            sy_manager = allowed->Mask == 0xF003F;
        } else if (sid == L"S-1-5-32-544") {
            ba_manager = allowed->Mask == 0xF003F;
        } else if (sid == service_sid) {
            service_reader = allowed->Mask == 0x20019;
        } else if (sid == L"S-1-5-11") {
            orchestrator_reader = allowed->Mask == 0x20019;
        }
    }
    CHECK(sy_manager);
    CHECK(ba_manager);
    CHECK(service_reader);
    CHECK(orchestrator_reader);
    ::LocalFree(sd);
    ::RegCloseKey(key);

}

TEST_CASE("pipe auth key setup preserves existing key on repeat install") {
    const TestSubkeyGuard guard(unique_auth_test_subkey());
    const std::vector<std::uint8_t> fixed_key(gtm::collector::kPipeAuthKeyBytes, 0x5A);
    gtm::collector::PipeAuthKeyOps ops;
    ops.root = HKEY_CURRENT_USER;
    ops.subkey = guard.subkey;
    ops.service_sid = [] { return current_user_sid_string(); };
    ops.generate_key = [fixed_key] { return fixed_key; };
    // 无提权单测用测试身份替换 BA 写权限, 其余流程(32 字节密钥 + 受保护 DACL)完全走生产实现
    ops.apply_dacl = allow_current_user_full_control;

    std::wstring error;
    REQUIRE(gtm::collector::ensure_pipe_auth_key_with_ops(error, ops));
    CHECK(gtm::collector::load_pipe_auth_key_with_ops(ops) == fixed_key);

    ops.generate_key = [] { return std::vector<std::uint8_t>(gtm::collector::kPipeAuthKeyBytes, 0xA5); };
    REQUIRE(gtm::collector::ensure_pipe_auth_key_with_ops(error, ops));
    CHECK(gtm::collector::load_pipe_auth_key_with_ops(ops) == fixed_key);
}

TEST_CASE("pipe auth key setup fails closed before writing key when DACL or SID fails") {
    {
        const TestSubkeyGuard guard(unique_auth_test_subkey());
        int key_generations = 0;
        gtm::collector::PipeAuthKeyOps ops;
        ops.root = HKEY_CURRENT_USER;
        ops.subkey = guard.subkey;
        ops.service_sid = [] { return std::wstring(L"S-1-5-80-1234567890-1234567890-1234567890-1234567890"); };
        ops.generate_key = [&] {
            ++key_generations;
            return std::vector<std::uint8_t>(gtm::collector::kPipeAuthKeyBytes, 0x5A);
        };
        ops.apply_dacl = [](HKEY, PACL) { return ERROR_ACCESS_DENIED; };
        std::wstring error;
        CHECK_FALSE(gtm::collector::ensure_pipe_auth_key_with_ops(error, ops));
        CHECK(error.find(L"SetSecurityInfo") != std::wstring::npos);
        CHECK(key_generations == 0);
        CHECK(gtm::collector::load_pipe_auth_key_with_ops(ops).empty());
        HKEY probe = nullptr;
        CHECK(::RegOpenKeyExW(HKEY_CURRENT_USER, guard.subkey.c_str(), 0, KEY_READ, &probe) ==
              ERROR_FILE_NOT_FOUND);
    }
    {
        const TestSubkeyGuard guard(unique_auth_test_subkey());
        gtm::collector::PipeAuthKeyOps ops;
        ops.root = HKEY_CURRENT_USER;
        ops.subkey = guard.subkey;
        ops.service_sid = [] { return std::wstring{}; };
        std::wstring error;
        CHECK_FALSE(gtm::collector::ensure_pipe_auth_key_with_ops(error, ops));
        CHECK(error.find(L"collector service SID is unavailable") != std::wstring::npos);
        HKEY probe = nullptr;
        CHECK(::RegOpenKeyExW(HKEY_CURRENT_USER, guard.subkey.c_str(), 0, KEY_READ, &probe) ==
              ERROR_FILE_NOT_FOUND);
    }
}

TEST_CASE("orchestrator SID env fails closed on invalid SID") {
    EnvVarGuard guard(L"GTM_PIPE_AUTHORIZED_SID");
    REQUIRE(::SetEnvironmentVariableW(L"GTM_PIPE_AUTHORIZED_SID", L"not-a-valid-sid") != FALSE);
    CHECK(gtm::collector::orchestrator_sid_string().empty());
    const std::wstring service_sid = L"S-1-5-80-1234567890-1234567890-1234567890-1234567890";
    const std::string sddl = gtm::collector::pipe_auth_registry_sddl(
        service_sid, gtm::collector::orchestrator_sid_string());
    CHECK(sddl.find("(A;;0x20019;;;S-1-5-11)") == std::string::npos);
    CHECK(sddl.find("not-a-valid-sid") == std::string::npos);
}

TEST_CASE("real NT SERVICE SID resolution and pipe server DACL mask") {
    const std::wstring trusted_installer = gtm::collector::service_sid_string(L"TrustedInstaller");
    // 与 collector_service_sid_string() 同一条 LookupAccountNameW + ConvertSidToStringSidW 路径
    REQUIRE(trusted_installer ==
            L"S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464");
    const std::string sddl =
        gtm::collector::pipe_server_authorized_sddl(trusted_installer);
    CHECK(sddl.rfind("D:P", 0) == 0);
    CHECK(sddl.find("(A;;0x12019f;;;SY)") != std::string::npos);
    CHECK(sddl.find("(A;;0x12019f;;;BA)") != std::string::npos);
    CHECK(sddl.find("(A;;0x12019f;;;S-1-5-80-956008885-3418522649-1831038044-1853292631-"
                    "2271478464)") != std::string::npos);
    CHECK(sddl.find("(A;;0x12008b;;;LS)") != std::string::npos);
    CHECK(sddl.find("(A;;0x12019f;;;S-1-5-11)") == std::string::npos);

    const std::wstring installed_sid = gtm::collector::collector_service_sid_string();
    const std::string production_sddl = gtm::collector::pipe_server_authorized_sddl({});
    if (!installed_sid.empty()) {
        std::string sid_utf8;
        for (const wchar_t ch : installed_sid) {
            sid_utf8.push_back(static_cast<char>(ch));
        }
        const std::string expected_ace = "(A;;0x12019f;;;" + sid_utf8 + ")";
        CHECK(production_sddl.find(expected_ace) != std::string::npos);
    } else {
        // 服务未安装时不能凭空构造服务 SID ACE, fail-closed 只留 SY/BA
        CHECK(production_sddl.find("(A;;0x12019f;;;S-1-5-80-") == std::string::npos);
    }
}
