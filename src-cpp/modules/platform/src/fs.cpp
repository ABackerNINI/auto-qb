#include "auto_qb/platform/fs.hpp"

#include <algorithm>
#include <atomic>
#include <fstream>
#include <stdexcept>
#include <system_error>
#include <vector>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <aclapi.h>
#include <sddl.h>
#include <windows.h>
#else
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace auto_qb::platform {

namespace {

#ifdef _WIN32

// Owner-only protected DACL: only the file owner (current user) has access.
bool make_owner_only_sd(PSECURITY_DESCRIPTOR* sd) {
    *sd = nullptr;
    return ConvertStringSecurityDescriptorToSecurityDescriptorW(
               L"D:P(A;;FA;;;OW)", SDDL_REVISION_1, sd, nullptr) != 0;
}

void apply_owner_only_acl(const std::filesystem::path& path) {
    PSECURITY_DESCRIPTOR sd = nullptr;
    if (!make_owner_only_sd(&sd)) return;
    BOOL present = FALSE;
    BOOL defaulted = FALSE;
    PACL dacl = nullptr;
    if (GetSecurityDescriptorDacl(sd, &present, &dacl, &defaulted) && present && dacl) {
        SetNamedSecurityInfoW(const_cast<LPWSTR>(path.c_str()), SE_FILE_OBJECT,
                              DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                              nullptr, nullptr, dacl, nullptr);
    }
    LocalFree(sd);
}

#endif

}  // namespace

std::string read_text_file(const std::filesystem::path& path) {
    std::ifstream input(path, std::ios::binary);
    if (!input) throw std::runtime_error("read failed: " + path.string());
    std::string out((std::istreambuf_iterator<char>(input)), std::istreambuf_iterator<char>());
    return out;
}

bool file_exists(const std::filesystem::path& path) {
    std::error_code ec;
    return std::filesystem::exists(path, ec);
}

void ensure_directory(const std::filesystem::path& path) {
    if (path.empty()) return;
    std::error_code ec;
    // Tighten permissions only for directories truly created by this call. Existing directories
    // (e.g. /tmp, $HOME, or the parent passed by ensure_parent_directory) may be system/shared
    // locations and must not have their mode or DACL rewritten.
    std::vector<std::filesystem::path> created;
    if (!std::filesystem::exists(path, ec)) {
        std::filesystem::path current = path;
        while (!current.empty() && current != current.parent_path()) {
            if (std::filesystem::exists(current, ec)) break;
            created.push_back(current);
            current = current.parent_path();
        }
    }
    std::filesystem::create_directories(path, ec);
    if (ec) throw std::runtime_error("create_directories failed: " + path.string() + ": " + ec.message());
    for (const auto& dir : created) {
#ifdef _WIN32
        apply_owner_only_acl(dir);
#else
        // Local state can contain torrent paths / tracker URLs / rules: keep data dirs owner-only.
        ::chmod(dir.c_str(), 0700);
#endif
    }
}

void ensure_parent_directory(const std::filesystem::path& path) {
    if (path.has_parent_path()) ensure_directory(path.parent_path());
}

void atomic_write_file(const std::filesystem::path& path, const std::string& content) {
    ensure_parent_directory(path);
    static std::atomic<std::uint64_t> counter{0};
#ifdef _WIN32
    std::filesystem::path tmp_path;
    HANDLE handle = INVALID_HANDLE_VALUE;
    PSECURITY_DESCRIPTOR sd = nullptr;
    SECURITY_ATTRIBUTES sa{};
    sa.nLength = sizeof(sa);
    if (make_owner_only_sd(&sd)) sa.lpSecurityDescriptor = sd;
    // Wide path construction: std::filesystem::path keeps UTF-16 on Windows, unlike byte widening.
    for (int attempt = 0; attempt < 64; ++attempt) {
        tmp_path = path;
        tmp_path += L".tmp." + std::to_wstring(counter.fetch_add(1)) + L".tmp";
        handle = CreateFileW(tmp_path.c_str(), GENERIC_WRITE, 0, &sa, CREATE_NEW,
                             FILE_ATTRIBUTE_NORMAL, nullptr);
        if (handle != INVALID_HANDLE_VALUE) break;
        if (GetLastError() != ERROR_FILE_EXISTS && GetLastError() != ERROR_ALREADY_EXISTS) break;
    }
    if (sd) LocalFree(sd);
    if (handle == INVALID_HANDLE_VALUE) {
        const std::error_code ec(static_cast<int>(GetLastError()), std::system_category());
        throw std::runtime_error("open tmp failed: " + ec.message());
    }
    std::size_t written = 0;
    while (written < content.size()) {
        const DWORD chunk = static_cast<DWORD>(std::min<std::size_t>(content.size() - written, 1u << 20));
        DWORD wrote = 0;
        if (!WriteFile(handle, content.data() + written, chunk, &wrote, nullptr) || wrote == 0) {
            const std::error_code ec(static_cast<int>(GetLastError()), std::system_category());
            CloseHandle(handle);
            std::error_code ignored;
            std::filesystem::remove(tmp_path, ignored);
            throw std::runtime_error("write tmp failed: " + ec.message());
        }
        written += wrote;
    }
    if (!FlushFileBuffers(handle)) {
        const std::error_code ec(static_cast<int>(GetLastError()), std::system_category());
        CloseHandle(handle);
        std::error_code ignored;
        std::filesystem::remove(tmp_path, ignored);
        throw std::runtime_error("fsync tmp failed: " + ec.message());
    }
    CloseHandle(handle);
    const std::wstring wtmp = tmp_path.native();
    const std::wstring wpath = path.native();
    if (!MoveFileExW(wtmp.c_str(), wpath.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        const std::error_code ec(static_cast<int>(GetLastError()), std::system_category());
        std::error_code ignored;
        std::filesystem::remove(tmp_path, ignored);
        throw std::runtime_error("atomic replace failed: " + ec.message());
    }
    apply_owner_only_acl(path);
#else
    std::string tmpl = path.string() + ".tmp.XXXXXX";
    std::vector<char> buf(tmpl.begin(), tmpl.end());
    buf.push_back('\0');
    const int fd = ::mkstemp(buf.data());
    if (fd < 0) throw std::runtime_error(std::string("open tmp failed: ") + std::strerror(errno));
    const std::string tmp(buf.data());
    ::fchmod(fd, 0600);
    std::size_t written = 0;
    while (written < content.size()) {
        const auto n = ::write(fd, content.data() + written, content.size() - written);
        if (n < 0) {
            if (errno == EINTR) continue;
            const auto saved = errno;
            ::close(fd);
            ::unlink(tmp.c_str());
            throw std::runtime_error(std::string("write tmp failed: ") + std::strerror(saved));
        }
        written += static_cast<std::size_t>(n);
    }
    if (::fsync(fd) != 0) {
        const auto saved = errno;
        ::close(fd);
        ::unlink(tmp.c_str());
        throw std::runtime_error(std::string("fsync tmp failed: ") + std::strerror(saved));
    }
    if (::close(fd) != 0) {
        const auto saved = errno;
        ::unlink(tmp.c_str());
        throw std::runtime_error(std::string("close tmp failed: ") + std::strerror(saved));
    }
    if (::rename(tmp.c_str(), path.c_str()) != 0) {
        const auto saved = errno;
        ::unlink(tmp.c_str());
        throw std::runtime_error(std::string("atomic replace failed: ") + std::strerror(saved));
    }
    ::chmod(path.c_str(), 0600);
#endif
}

}  // namespace auto_qb::platform