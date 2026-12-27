// 真实 Win32 文件系统/ACL 加固用例: 私有临时文件、采集服务信任门禁、单实例锁。
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iterator>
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

#include "gtm/expected_binaries_generated.hpp"
#include "gtm/file_io.hpp"
#include "gtm/orch_platform.hpp"
#include "test_3a_support.hpp"

namespace {

namespace fs = std::filesystem;

std::string read_all(const fs::path& path) {
    std::ifstream in(path, std::ios::binary);
    return {std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>()};
}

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

bool apply_protected_dacl(const fs::path& path, const std::wstring& sddl) {
    PSECURITY_DESCRIPTOR sd = nullptr;
    if (::ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl.c_str(), SDDL_REVISION_1, &sd, nullptr) == FALSE) {
        return false;
    }
    BOOL present = FALSE;
    BOOL defaulted = FALSE;
    PACL dacl = nullptr;
    const bool ok = ::GetSecurityDescriptorDacl(sd, &present, &dacl, &defaulted) != FALSE &&
                    present && dacl != nullptr &&
                    ::SetNamedSecurityInfoW(const_cast<wchar_t*>(path.c_str()), SE_FILE_OBJECT,
                                            DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                                            nullptr, nullptr, dacl, nullptr) == ERROR_SUCCESS;
    ::LocalFree(sd);
    return ok;
}

bool make_symlink(const fs::path& link, const fs::path& target, bool directory = false) {
    const DWORD flags = SYMBOLIC_LINK_FLAG_ALLOW_UNPRIVILEGED_CREATE |
                        (directory ? SYMBOLIC_LINK_FLAG_DIRECTORY : 0u);
    return ::CreateSymbolicLinkW(link.c_str(), target.c_str(), flags) != FALSE;
}

bool is_private_dacl(const fs::path& path) {
    PSECURITY_DESCRIPTOR sd = nullptr;
    PACL dacl = nullptr;
    PSID owner = nullptr;
    if (::GetNamedSecurityInfoW(path.c_str(), SE_FILE_OBJECT,
                                OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
                                &owner, nullptr, &dacl, nullptr, &sd) != ERROR_SUCCESS) {
        return false;
    }
    SECURITY_DESCRIPTOR_CONTROL control = 0;
    DWORD revision = 0;
    bool ok = ::GetSecurityDescriptorControl(sd, &control, &revision) != FALSE &&
              (control & SE_DACL_PRESENT) != 0 && (control & SE_DACL_PROTECTED) != 0;
    for (WORD i = 0; ok && i < dacl->AceCount; ++i) {
        PACE_HEADER ace = nullptr;
        if (::GetAce(dacl, i, reinterpret_cast<LPVOID*>(&ace)) == FALSE) {
            ok = false;
            break;
        }
        if ((ace->AceFlags & INHERITED_ACE) != 0) {
            ok = false;
        }
    }
    ::LocalFree(sd);
    return ok;
}

fs::path source_root() {
    fs::path dir = fs::absolute(fs::path(__FILE__)).parent_path();
    while (!dir.empty()) {
        if (fs::is_regular_file(dir / "bin" / "win-x64" / "manifest.json")) {
            return dir;
        }
        if (dir == dir.parent_path()) {
            break;
        }
        dir = dir.parent_path();
    }
    return {};
}

}  // namespace

TEST_CASE("F33 atomic_write_text_private never follows a planted tmp symlink and keeps private DACL") {
    gtm::test::TempDir dir("f33-private");
    const fs::path target = dir.path / "monitor.token";
    const fs::path victim = dir.path / "victim.txt";
    const std::string secret = "DO_NOT_TRUNCATE";
    REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(victim.string(), secret)));
    // 旧可预测临时名被预置为指向任意文件的符号链接: 必须拒绝且不跟随截断。
    REQUIRE(make_symlink(target.wstring() + L".tmp.0", victim));

    const std::string token(43, 'A');
    REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text_private(target.wstring(), token + "\n")));
    CHECK(read_all(victim) == secret);
    CHECK(read_all(target) == token + "\n");
    CHECK(fs::exists(target.wstring() + L".tmp.0"));
    CHECK(is_private_dacl(target));
}

TEST_CASE("F35 kExpectedCollectorSha256 matches checked-in manifest and trust gate rejects tampered exe") {
    const fs::path root = source_root();
    REQUIRE_FALSE(root.empty());
    std::ifstream manifest_in(root / "bin" / "win-x64" / "manifest.json", std::ios::binary);
    REQUIRE(manifest_in.is_open());
    const auto manifest = nlohmann::json::parse(manifest_in);
    std::string manifest_sha;
    for (const auto& entry : manifest.at("files")) {
        if (entry.at("path") == "global-traffic-monitor-cpp-collector.exe") {
            manifest_sha = entry.at("sha256").get<std::string>();
        }
    }
    CHECK(manifest_sha.size() == 64);
    CHECK(manifest_sha == std::string(gtm::orch::kExpectedCollectorSha256));

    gtm::test::TempDir dir("f35-exe");
    const fs::path exe = dir.path / "global-traffic-monitor-cpp-collector.exe";
    REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(exe.string(), std::string(4096, 'X'))));
    std::string error;
    CHECK(gtm::orch::verify_collector_source_trusted(
        dir.path.wstring(), {dir.path.parent_path().wstring()}, std::string(gtm::orch::kExpectedCollectorSha256),
        error).empty());
    INFO(error);
    CHECK(error.find("拒绝提权") != std::string::npos);

    auto actions = gtm::orch::make_collector_actions(dir.path.wstring());
    CHECK(actions->exe_sha256().empty());
    error.clear();
    CHECK_FALSE(actions->install(error));
    CHECK(error.find("提权前信任校验失败") != std::string::npos);
    CHECK(actions->status().last_action_result == "failed");
    error.clear();
    CHECK_FALSE(actions->upgrade(error));
    CHECK(error.find("提权前信任校验失败") != std::string::npos);
}

TEST_CASE("F35 trust gate rejects symlink reparse point and user-writable ACL without elevation") {
    {
        gtm::test::TempDir dir("f35-symlink");
        const fs::path victim = dir.path / "victim.bin";
        const std::string secret = "KEEP_ME";
        REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(victim.string(), secret)));
        REQUIRE(make_symlink(dir.path / L"global-traffic-monitor-cpp-collector.exe", victim));
        std::string error;
        CHECK(gtm::orch::verify_collector_source_trusted(
            dir.path.wstring(), {dir.path.parent_path().wstring()}, std::string(gtm::orch::kExpectedCollectorSha256), error).empty());
        CHECK(error.find("重解析点") != std::string::npos);
        CHECK(read_all(victim) == secret);
        auto actions = gtm::orch::make_collector_actions(dir.path.wstring());
        CHECK(actions->exe_sha256().empty());
        CHECK_FALSE(actions->install(error));
        CHECK(error.find("提权前信任校验失败") != std::string::npos);
    }
    {
        gtm::test::TempDir dir("f35-acl");
        const fs::path exe = dir.path / "global-traffic-monitor-cpp-collector.exe";
        REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(exe.string(), "tampered")));
        const std::wstring self = current_user_sid();
        REQUIRE_FALSE(self.empty());
        // 受保护且向子对象继承当前用户完全控制: 既能触发非特权属主/用户可写拒绝, 又保证临时目录可清理。
        const std::wstring sddl = L"D:P(A;OICI;FA;;;" + self + L")";
        REQUIRE(apply_protected_dacl(dir.path, sddl));
        std::string error;
        CHECK(gtm::orch::verify_collector_source_trusted(
            dir.path.wstring(), {dir.path.parent_path().wstring()}, std::string(gtm::orch::kExpectedCollectorSha256), error).empty());
        CHECK(error.find("ACL") != std::string::npos);
        auto actions = gtm::orch::make_collector_actions(dir.path.wstring());
        CHECK(actions->exe_sha256().empty());
        error.clear();
        CHECK_FALSE(actions->upgrade(error));
        CHECK(error.find("提权前信任校验失败") != std::string::npos);
    }
}

TEST_CASE("F38 instance lock accepts normal private-DACL lock and refuses symlinks, directories and hard links") {
    {
        gtm::test::TempDir dir("f38-normal");
        const fs::path lock = dir.path / "instance.lock";
        const std::wstring self = current_user_sid();
        REQUIRE_FALSE(self.empty());
        REQUIRE_FALSE(static_cast<bool>(
            gtm::atomic_write_text(lock.string(), "seed")));
        REQUIRE(apply_protected_dacl(lock, L"D:P(A;;FA;;;" + self + L")(A;;FA;;;SY)(A;;FA;;;BA)"));
        auto instance = gtm::orch::make_instance_lock(lock.wstring());
        std::string error;
        REQUIRE(instance->acquire(error));
        CHECK(error.empty());
        CHECK(is_private_dacl(lock));
        instance->release();
        CHECK(read_all(lock) == std::to_string(::GetCurrentProcessId()));
        REQUIRE(instance->acquire(error));
        instance->release();
    }
    {
        gtm::test::TempDir dir("f38-symlink");
        const fs::path victim = dir.path / "victim.txt";
        const std::string secret = "DO_NOT_TRUNCATE";
        REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(victim.string(), secret)));
        const fs::path lock = dir.path / "instance.lock";
        REQUIRE(make_symlink(lock, victim));
        auto instance = gtm::orch::make_instance_lock(lock.wstring());
        std::string error;
        CHECK_FALSE(instance->acquire(error));
        CHECK(error.find("可疑单实例锁文件") != std::string::npos);
        CHECK(read_all(victim) == secret);
    }
    {
        gtm::test::TempDir dir("f38-dir");
        const fs::path lock = dir.path / "instance.lock";
        REQUIRE(fs::create_directories(lock));
        auto instance = gtm::orch::make_instance_lock(lock.wstring());
        std::string error;
        CHECK_FALSE(instance->acquire(error));
        CHECK_FALSE(error.empty());
    }
    {
        gtm::test::TempDir dir("f38-hardlink");
        const fs::path lock = dir.path / "instance.lock";
        const fs::path alias = dir.path / "alias.lock";
        REQUIRE_FALSE(static_cast<bool>(gtm::atomic_write_text(lock.string(), "seed")));
        REQUIRE(::CreateHardLinkW(alias.c_str(), lock.c_str(), nullptr) != FALSE);
        auto instance = gtm::orch::make_instance_lock(lock.wstring());
        std::string error;
        CHECK_FALSE(instance->acquire(error));
        CHECK(error.find("多硬链接") != std::string::npos);
        CHECK(read_all(alias) == "seed");
    }
}
