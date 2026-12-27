// 采集服务安装/升级/卸载动作: 带外执行、单次 runas 提权、提权前核对受保护源目录与固定期望 SHA-256。
// 目录创建与 exe 复制全部落在提权后的 collector.exe --install/--upgrade 流程中(标准用户亦可触发)。
#include "gtm/orch_platform.hpp"

#include <algorithm>
#include <array>
#include <cctype>
#include <cstdint>
#include <cwctype>
#include <filesystem>
#include <fstream>
#include <memory>
#include <mutex>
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
#include <bcrypt.h>
#include <sddl.h>
#include <shellapi.h>
#include <shlobj.h>
#include <winsvc.h>

#include "gtm/build_info.hpp"
#include "gtm/file_io.hpp"
#include "gtm/pipe_protocol.hpp"
#include "gtm/service_manager.hpp"
#include "gtm/expected_binaries_generated.hpp"

namespace gtm::orch {
namespace {

namespace fs = std::filesystem;

std::string to_utf8(const std::wstring& wide) {
    const int needed = ::WideCharToMultiByte(CP_UTF8, 0, wide.data(), static_cast<int>(wide.size()),
                                             nullptr, 0, nullptr, nullptr);
    std::string out(static_cast<std::size_t>(needed > 0 ? needed : 0), '\0');
    if (needed > 0) {
        ::WideCharToMultiByte(CP_UTF8, 0, wide.data(), static_cast<int>(wide.size()),
                              out.data(), needed, nullptr, nullptr);
    }
    return out;
}

std::wstring trim_trailing_sep(std::wstring path) {
    while (path.size() > 3 && (path.back() == L'\\' || path.back() == L'/')) {
        path.pop_back();
    }
    return path;
}

std::wstring lower_wide(std::wstring text) {
    for (wchar_t& ch : text) {
        ch = static_cast<wchar_t>(std::towlower(ch));
    }
    return text;
}

std::wstring known_folder(const GUID& folder_id) {
    PWSTR raw = nullptr;
    if (::SHGetKnownFolderPath(folder_id, KF_FLAG_DEFAULT, nullptr, &raw) != S_OK || raw == nullptr) {
        return {};
    }
    std::wstring out(raw);
    ::CoTaskMemFree(raw);
    return trim_trailing_sep(out);
}

std::vector<std::wstring> protected_system_dirs() {
    std::vector<std::wstring> dirs;
    for (const GUID* id : {&FOLDERID_ProgramFiles, &FOLDERID_ProgramFilesX86,
                           &FOLDERID_Windows, &FOLDERID_System, &FOLDERID_SystemX86}) {
        const std::wstring dir = known_folder(*id);
        if (!dir.empty()) {
            dirs.push_back(dir);
        }
    }
    std::sort(dirs.begin(), dirs.end());
    dirs.erase(std::unique(dirs.begin(), dirs.end()), dirs.end());
    return dirs;
}

bool sid_is_privileged(PSID sid) {
    if (sid == nullptr) {
        return false;
    }
    for (const wchar_t* text : {L"S-1-5-18", L"S-1-5-32-544", L"S-1-5-19"}) {
        PSID allowed = nullptr;
        if (::ConvertStringSidToSidW(text, &allowed) != FALSE) {
            const bool match = ::EqualSid(sid, allowed) != FALSE;
            ::LocalFree(allowed);
            if (match) {
                return true;
            }
        }
    }
    return false;
}

bool has_reparse_point(const fs::path& path) {
    const DWORD attr = ::GetFileAttributesW(path.c_str());
    return attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_REPARSE_POINT) != 0;
}

bool is_under_protected_dir(const fs::path& path, const std::vector<std::wstring>& dirs) {
    const std::wstring normalized = lower_wide(path.lexically_normal().wstring());
    for (const std::wstring& dir : dirs) {
        const std::wstring prefix = lower_wide(dir) + L"\\";
        if (normalized.size() > prefix.size() && normalized.rfind(prefix, 0) == 0) {
            // 逐段确认路径内没有重解析点, 防止经交接点逃出受保护目录。
            fs::path cursor;
            for (const auto& part : path.lexically_normal()) {
                if (part.empty()) {
                    continue;
                }
                cursor /= part;
                if (has_reparse_point(cursor)) {
                    return false;
                }
            }
            return true;
        }
    }
    return false;
}

// 校验目录属主可信、DACL 受保护且不存在对非特权主体的写 ACE(拒绝继承或显式用户可写)。
bool directory_has_no_user_writable_ace(const fs::path& dir) {
    PSECURITY_DESCRIPTOR sd = nullptr;
    PACL dacl = nullptr;
    PSID owner = nullptr;
    if (::GetNamedSecurityInfoW(dir.c_str(), SE_FILE_OBJECT,
                                OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
                                &owner, nullptr, &dacl, nullptr, &sd) != ERROR_SUCCESS) {
        return false;
    }
    bool ok = sid_is_privileged(owner) && dacl != nullptr;
    if (ok) {
        SECURITY_DESCRIPTOR_CONTROL control = 0;
        DWORD revision = 0;
        ok = ::GetSecurityDescriptorControl(sd, &control, &revision) != FALSE &&
             (control & SE_DACL_PRESENT) != 0 && (control & SE_DACL_PROTECTED) != 0;
    }
    constexpr ACCESS_MASK kWriteBits =
        FILE_WRITE_DATA | FILE_APPEND_DATA | FILE_WRITE_ATTRIBUTES | FILE_WRITE_EA |
        DELETE | WRITE_DAC | WRITE_OWNER | GENERIC_WRITE | GENERIC_ALL;
    if (ok) {
        for (WORD i = 0; i < dacl->AceCount && ok; ++i) {
            PACE_HEADER ace = nullptr;
            if (::GetAce(dacl, i, reinterpret_cast<LPVOID*>(&ace)) == FALSE) {
                ok = false;
                break;
            }
            if (ace->AceFlags & INHERIT_ONLY_ACE) {
                continue;
            }
            if (ace->AceType == ACCESS_DENIED_ACE_TYPE) {
                continue;
            }
            if (ace->AceType != ACCESS_ALLOWED_ACE_TYPE) {
                ok = false;  // 审计/对象 ACE 一律不信任
                break;
            }
            auto* allowed = reinterpret_cast<PACCESS_ALLOWED_ACE>(ace);
            if ((allowed->Mask & kWriteBits) != 0 &&
                !sid_is_privileged(reinterpret_cast<PSID>(&allowed->SidStart))) {
                ok = false;
            }
        }
    }
    if (sd != nullptr) {
        ::LocalFree(sd);
    }
    return ok;
}

std::string sha256_hex(const fs::path& file) {
    std::ifstream in(file, std::ios::binary);
    if (!in.is_open()) {
        return {};
    }
    BCRYPT_ALG_HANDLE alg = nullptr;
    BCRYPT_HASH_HANDLE hash = nullptr;
    if (::BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, nullptr, 0) != 0) {
        return {};
    }
    DWORD hash_len = 0;
    DWORD bytes_copied = 0;
    if (::BCryptGetProperty(alg, BCRYPT_HASH_LENGTH, reinterpret_cast<PBYTE>(&hash_len),
                            sizeof hash_len, &bytes_copied, 0) != 0 ||
        ::BCryptCreateHash(alg, &hash, nullptr, 0, nullptr, 0, 0) != 0) {
        ::BCryptCloseAlgorithmProvider(alg, 0);
        return {};
    }
    std::array<char, 65536> buffer{};
    while (in.good()) {
        in.read(buffer.data(), static_cast<std::streamsize>(buffer.size()));
        const auto got = in.gcount();
        if (got > 0 && ::BCryptHashData(hash, reinterpret_cast<PUCHAR>(buffer.data()),
                                        static_cast<ULONG>(got), 0) != 0) {
            ::BCryptDestroyHash(hash);
            ::BCryptCloseAlgorithmProvider(alg, 0);
            return {};
        }
    }
    std::vector<unsigned char> digest(hash_len);
    const bool ok = ::BCryptFinishHash(hash, digest.data(), hash_len, 0) == 0;
    ::BCryptDestroyHash(hash);
    ::BCryptCloseAlgorithmProvider(alg, 0);
    if (!ok) {
        return {};
    }
    static constexpr char kHex[] = "0123456789abcdef";
    std::string out;
    out.reserve(digest.size() * 2);
    for (const unsigned char byte : digest) {
        out.push_back(kHex[byte >> 4]);
        out.push_back(kHex[byte & 0xF]);
    }
    return out;
}

std::wstring program_files_dir() {
    // 首选 KnownFolder(不受 ProgramFiles 环境变量影响); 失败时退回忽略环境变量的固定系统路径。
    std::wstring known = known_folder(FOLDERID_ProgramFiles);
    if (!known.empty()) {
        return known;
    }
    const std::wstring install_dir = collector::ServiceManager::install_dir();
    return fs::path(install_dir).parent_path().wstring();
}

class CollectorActionsWin32 final : public ICollectorActions {
public:
    explicit CollectorActionsWin32(std::wstring exe_dir) : source_dir_(std::move(exe_dir)) {}

    CollectorRuntimeStatus status() const override {
        CollectorRuntimeStatus st;
        st.version = build_info().version;
        st.protocol_version = gtm::kPipeProtocolVersion;
        SC_HANDLE scm = ::OpenSCManagerW(nullptr, nullptr, SC_MANAGER_CONNECT);
        if (scm != nullptr) {
            SC_HANDLE svc = ::OpenServiceW(scm, gtm::kServiceName, SERVICE_QUERY_STATUS);
            if (svc != nullptr) {
                SERVICE_STATUS_PROCESS info{};
                DWORD needed = 0;
                if (::QueryServiceStatusEx(svc, SC_STATUS_PROCESS_INFO, reinterpret_cast<LPBYTE>(&info),
                                           sizeof info, &needed)) {
                    st.installed = true;
                    st.running = info.dwCurrentState == SERVICE_RUNNING;
                }
                ::CloseServiceHandle(svc);
            }
            ::CloseServiceHandle(scm);
        }
        std::lock_guard<std::mutex> lock(mutex_);
        st.last_action = last_action_;
        st.last_action_result = last_action_result_;
        st.last_action_error = last_action_error_;
        st.last_error = last_error_;
        return st;
    }

    std::string exe_sha256() const override {
        // 仅返回构建期固定期望值; 源目录/哈希不可信时返回空串让编排层 fail-closed 拒绝提权。
        std::string error;
        return !verify_source_trusted(error).empty() ? std::string(kExpectedCollectorSha256) : std::string{};
    }

    bool install(std::string& error) override { return run_action("install", L"--install", true, error); }
    bool upgrade(std::string& error) override { return run_action("upgrade", L"--upgrade", true, error); }
    bool uninstall(std::string& error) override { return run_action("uninstall", L"--uninstall", false, error); }

    void record_action_failure(const std::string& action, const std::string& error) override {
        std::lock_guard<std::mutex> lock(mutex_);
        last_action_ = action;
        last_action_result_ = "failed";
        last_action_error_ = error;
        last_error_ = error;
    }

private:
    std::string verify_source_trusted(std::string& error) const {
        return gtm::orch::verify_collector_source_trusted(
            source_dir_, protected_system_dirs(), std::string(kExpectedCollectorSha256), error);
    }

    bool run_action(const std::string& action, const wchar_t* flag, const bool deploy, std::string& error) {
        std::lock_guard<std::mutex> lock(mutex_);
        last_action_ = action;
        last_action_result_.clear();
        last_action_error_.clear();
        auto fail = [&](const std::string& message) {
            error = message;
            last_error_ = message;
            last_action_result_ = "failed";
            last_action_error_ = message;
            return false;
        };

        // 提权前信任门禁: 源目录受保护 + 固定期望哈希; 失败即 fail-closed, 不触发 runas。
        std::string trust_error;
        if (verify_source_trusted(trust_error).empty()) {
            return fail("提权前信任校验失败: " + trust_error);
        }

        const auto dirs = protected_system_dirs();
        const fs::path source = fs::path(source_dir_).lexically_normal() /
                                L"global-traffic-monitor-cpp-collector.exe";
        const fs::path target_dir = fs::path(program_files_dir()) / L"global-traffic-monitor-cpp";
        const fs::path target = target_dir / L"global-traffic-monitor-cpp-collector.exe";
        if (!is_under_protected_dir(target_dir, dirs)) {
            return fail("拒绝提权: 部署目录不在受保护系统目录");
        }
        // 写入前校验目录(已存在则查自身, 否则查其父目录)不含用户可写 ACE。
        const fs::path acl_check_dir = fs::exists(target_dir) ? target_dir : target_dir.parent_path();
        if (!directory_has_no_user_writable_ace(acl_check_dir)) {
            return fail("拒绝提权: 部署目录 ACL 存在用户可写权限: " + to_utf8(acl_check_dir.wstring()));
        }
        // 不在此处创建目录或复制 exe: 标准用户无 %ProgramFiles% 写权限,
        // 目录创建/复制/服务安装统一由提权后的 collector.exe 完成(D30/F12)。
        const fs::path elevate_exe = deploy ? source : (fs::exists(target) ? target : source);
        if (!deploy && fs::exists(target) &&
            (!is_under_protected_dir(target, dirs) || has_reparse_point(target))) {
            return fail("拒绝提权: 已安装采集服务 exe 不在受保护系统目录或存在重解析点");
        }
        std::wstring elevate_path = elevate_exe.wstring();

        SHELLEXECUTEINFOW sei{};
        sei.cbSize = sizeof sei;
        sei.fMask = SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC;
        sei.lpVerb = L"runas";
        sei.lpFile = elevate_path.c_str();
        sei.lpParameters = flag;
        sei.nShow = SW_HIDE;
        if (::ShellExecuteExW(&sei) == FALSE) {
            return fail("管理员确认或提权启动失败, Win32 error " + std::to_string(::GetLastError()));
        }
        bool ok = true;
        if (sei.hProcess != nullptr) {
            const DWORD wait = ::WaitForSingleObject(sei.hProcess, 120000);
            DWORD exit_code = 1;
            if (wait == WAIT_OBJECT_0 && ::GetExitCodeProcess(sei.hProcess, &exit_code) && exit_code == 0) {
                ok = true;
            } else {
                ok = false;
                error = "采集服务 " + action + " 失败 (exit=" + std::to_string(exit_code) + ")";
            }
            ::CloseHandle(sei.hProcess);
        }
        last_error_ = ok ? std::string{} : error;
        last_action_result_ = ok ? "succeeded" : "failed";
        last_action_error_ = ok ? std::string{} : error;
        if (ok) error.clear();
        return ok;
    }

    std::wstring source_dir_;
    mutable std::mutex mutex_;
    std::string last_action_;
    std::string last_action_result_;
    std::string last_action_error_;
    std::string last_error_;
};

}  // namespace

std::string verify_collector_source_trusted(const std::wstring& source_dir,
                                            const std::vector<std::wstring>& trusted_dirs,
                                            const std::string& expected_sha256, std::string& error) {
    error.clear();
    const fs::path dir = fs::path(source_dir).lexically_normal();
    const fs::path source = dir / L"global-traffic-monitor-cpp-collector.exe";
    if (trusted_dirs.empty() || !is_under_protected_dir(dir, trusted_dirs) ||
        !is_under_protected_dir(source, trusted_dirs) || has_reparse_point(source)) {
        error = "拒绝提权: 采集服务 exe 不在受保护系统目录或存在重解析点";
        return {};
    }
    if (!directory_has_no_user_writable_ace(dir)) {
        error = "拒绝提权: exe 所在目录 ACL 存在用户可写权限";
        return {};
    }
    // 与构建期/入库 manifest.json 固定的期望 SHA-256 比对, 不采信待部署文件的自算哈希。
    const std::string actual = sha256_hex(source);
    if (expected_sha256.size() != 64 || actual != expected_sha256) {
        error = "拒绝提权: exe 与构建期固定期望 SHA-256 不一致";
        return {};
    }
    return to_utf8(source.wstring());
}

std::unique_ptr<ICollectorActions> make_collector_actions(std::wstring exe_dir) {
    return std::make_unique<CollectorActionsWin32>(std::move(exe_dir));
}

}  // namespace gtm::orch
