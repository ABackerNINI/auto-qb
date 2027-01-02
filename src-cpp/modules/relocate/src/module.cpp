#include "auto_qb/relocate/module.hpp"
#include "auto_qb/relocate/fastresume.hpp"

#include <algorithm>
#include <cctype>
#include <chrono>
#include <cstddef>
#include <cwchar>
#include <filesystem>
#include <iomanip>
#include <nlohmann/json.hpp>
#include <sstream>
#include <stdexcept>
#include <system_error>
#include <vector>
#ifdef _WIN32
#include <windows.h>
#include <winioctl.h>
#else
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace auto_qb::relocate {

using Json = nlohmann::ordered_json;

namespace {

constexpr std::size_t kHistoryLimit = 100;

std::string ascii_lower(std::string value) {
    std::transform(value.begin(), value.end(), value.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return value;
}

std::string trim_copy(std::string value) {
    value.erase(0, value.find_first_not_of(" \t\r\n"));
    if (!value.empty()) value.erase(value.find_last_not_of(" \t\r\n") + 1);
    return value;
}

bool parse_flag(const std::string& raw) {
    const std::string v = ascii_lower(trim_copy(raw));
    return v == "1" || v == "true" || v == "yes" || v == "on";
}

std::string normalize_relative(std::string raw) {
    std::replace(raw.begin(), raw.end(), '\\', '/');
    while (!raw.empty() && raw.front() == '/') raw.erase(raw.begin());
    std::string norm = trim_copy(raw);
    // Collapse duplicate slashes and dot segments without resolving above the relative root.
    const std::string marker = "/__rel__/";
    std::string full = RelocateModule::normalize_path("/__rel__/" + norm, false);
    if (full.rfind(marker, 0) == 0) return full.substr(marker.size());
    if (full == "/__rel__") return "";
    return norm;
}

std::string join_path(const std::string& base, const std::string& rel) {
    const std::string b = RelocateModule::normalize_path(base, false);
    const std::string r = normalize_relative(rel);
    if (r.empty()) return b;
    if (b.empty() || b == "/") return b + r;
    return b + "/" + r;
}

std::string fnv1a_hex(const std::string& raw) {
    std::uint64_t hash = 1469598103934665603ULL;
    for (unsigned char c : raw) {
        hash ^= c;
        hash *= 1099511628211ULL;
    }
    std::ostringstream out;
    out << std::hex << std::setfill('0') << std::setw(16) << hash;
    return out.str().substr(0, 12);
}

std::string first_3_join(const std::vector<std::string>& items) {
    std::string out;
    for (std::size_t i = 0; i < items.size() && i < 3; ++i) {
        if (!out.empty()) out += ", ";
        out += items[i];
    }
    if (items.size() > 3) out += " 等共 " + std::to_string(items.size()) + " 个";
    return out;
}

// Resolve a raw link target against the link's own directory, then weakly canonicalize.
std::string normalize_link_target(const std::string& link_path, const std::string& raw_target) {
    if (raw_target.empty()) return {};
    std::filesystem::path raw(raw_target);
    if (raw.is_relative()) raw = std::filesystem::path(link_path).parent_path() / raw;
    std::error_code ec;
    const auto canon = std::filesystem::weakly_canonical(raw, ec);
    return ec ? raw.lexically_normal().string() : canon.string();
}

}  // namespace

// ---------------------------------------------------------------- path helpers

std::string RelocateModule::normalize_path(const std::string& path, bool fold_case) {
    if (path.empty()) return "";
    std::string s = path;
    std::replace(s.begin(), s.end(), '\\', '/');
    const bool unc = s.size() >= 2 && s[0] == '/' && s[1] == '/';
    const bool absolute = !s.empty() && s[0] == '/';
    std::vector<std::string> segments;
    std::size_t i = 0;
    while (i < s.size()) {
        while (i < s.size() && s[i] == '/') ++i;
        const std::size_t start = i;
        while (i < s.size() && s[i] != '/') ++i;
        if (start == i) break;
        std::string seg = s.substr(start, i - start);
        if (seg == ".") continue;
        if (seg == "..") {
            const std::size_t floor = unc ? 2 : 0;
            if (segments.size() > floor && segments.back() != "..") {
                segments.pop_back();
            } else if (!absolute) {
                segments.push_back(seg);
            }
            continue;
        }
        segments.push_back(std::move(seg));
    }
    if (!segments.empty() && segments.front().size() == 2 && segments.front()[1] == ':' &&
        std::isalpha(static_cast<unsigned char>(segments.front()[0]))) {
        segments.front()[0] = static_cast<char>(std::toupper(static_cast<unsigned char>(segments.front()[0])));
    }
    std::string out;
    if (unc) {
        out = "//";
        for (std::size_t k = 0; k < segments.size(); ++k) {
            if (k) out += "/";
            out += segments[k];
        }
        if (segments.empty()) out = "//";
    } else {
        if (absolute) out = "/";
        for (std::size_t k = 0; k < segments.size(); ++k) {
            if (k) out += "/";
            out += segments[k];
        }
        if (out.empty()) out = absolute ? "/" : ".";
    }
    if (fold_case) out = ascii_lower(out);
    return out;
}

bool RelocateModule::is_windows_style(const std::string& normalized) {
    if (normalized.size() >= 2 && normalized[0] == '/' && normalized[1] == '/') return true;
    return normalized.size() >= 2 && normalized[1] == ':' &&
           std::isalpha(static_cast<unsigned char>(normalized[0]));
}

bool RelocateModule::is_unc_path(const std::string& normalized) {
    return normalized.size() > 2 && normalized[0] == '/' && normalized[1] == '/';
}

std::string RelocateModule::normalize_for_compare(const std::string& path) {
    // Case folding applies to Windows-style paths (drive letter or UNC) on
    // every platform; POSIX-style paths remain case-sensitive everywhere.
    const std::string raw_norm = normalize_path(path, false);
    const bool fold = is_windows_style(raw_norm);
    return normalize_path(path, fold);
}

bool RelocateModule::paths_equal(const std::string& a, const std::string& b) {
    return normalize_for_compare(a) == normalize_for_compare(b);
}

std::string RelocateModule::volume_of(const std::string& path) {
    std::string norm = normalize_path(path, false);
    if (norm.size() >= 2 && norm[1] == ':' && std::isalpha(static_cast<unsigned char>(norm[0]))) {
        return ascii_lower(norm.substr(0, 2));
    }
    if (norm.size() >= 2 && norm[0] == '/' && norm[1] == '/') {
        const std::size_t first = 2;
        const std::size_t second_slash = norm.find('/', first);
        if (second_slash == std::string::npos) return ascii_lower(norm);
        const std::size_t third_slash = norm.find('/', second_slash + 1);
        return ascii_lower(norm.substr(0, third_slash == std::string::npos ? norm.size() : third_slash));
    }
    if (!norm.empty() && norm[0] == '/') return "/";
    return "";
}

bool RelocateModule::same_volume(const std::string& a, const std::string& b) {
    const std::string va = volume_of(a);
    const std::string vb = volume_of(b);
    if (va.empty() && vb.empty()) return true;
    return ascii_lower(va) == ascii_lower(vb);
}

bool RelocateModule::within(const std::string& scope, const std::string& path) {
    const std::string s = normalize_for_compare(scope);
    const std::string p = normalize_for_compare(path);
    if (s.empty() || s == ".") return false;
    if (p == s) return true;
    if (s == "/") return !p.empty() && p[0] == '/';
    return p.rfind(s + "/", 0) == 0;
}

std::string RelocateModule::content_root_rel(const std::vector<std::string>& files) {
    std::vector<std::string> rels;
    for (const auto& f : files) {
        const std::string r = normalize_relative(f);
        if (!r.empty()) rels.push_back(r);
    }
    if (rels.empty()) return "";
    bool all_flat = true;
    for (const auto& r : rels) {
        if (r.find('/') != std::string::npos) {
            all_flat = false;
            break;
        }
    }
    if (all_flat) return "";
    std::set<std::string> firsts;
    for (const auto& r : rels) firsts.insert(r.substr(0, r.find('/')));
    if (firsts.size() == 1) return *firsts.begin();
    return "";
}

std::string RelocateModule::job_id_for(const std::string& mover, const std::string& source, const std::string& target) {
    return "jr-" + fnv1a_hex(mover + "|" + normalize_for_compare(source) + "|" + normalize_for_compare(target));
}

std::string RelocateModule::phase_name(RelocateJobPhase phase) {
    switch (phase) {
        case RelocateJobPhase::Pending: return "pending";
        case RelocateJobPhase::Moving: return "moving";
        case RelocateJobPhase::Completed: return "completed";
        case RelocateJobPhase::Failed: return "failed";
        case RelocateJobPhase::Cancelled: return "cancelled";
    }
    return "unknown";
}

std::string RelocateModule::form_name(RelocateForm form) {
    switch (form) {
        case RelocateForm::Direct: return "direct";
        case RelocateForm::FileLinks: return "file_links";
        case RelocateForm::DirAlias: return "dir_alias";
        case RelocateForm::Reject: return "reject";
    }
    return "unknown";
}

std::string RelocateModule::alias_kind_of_form(const std::string& form) {
    if (form == "dir_alias") return "dir";
    if (form == "file_links") return "file";
    return "direct";
}

std::string RelocateModule::verdict_name(RelocateVerdict verdict) {
    switch (verdict) {
        case RelocateVerdict::Ok: return "ok";
        case RelocateVerdict::Confirm: return "confirm";
        case RelocateVerdict::Blocked: return "blocked";
    }
    return "unknown";
}

bool RelocateModule::job_linked(const RelocateJob& job) {
    if (job.form == "file_links" || job.form == "dir_alias") return true;
    return std::any_of(job.alias_paths.begin(), job.alias_paths.end(),
                       [](const std::string& p) { return !p.empty(); });
}

// ---------------------------------------------------------------- local filesystem port

PathKind LocalRelocateFs::probe(const std::string& path) {
    if (path.empty()) return PathKind::Unknown;
    std::error_code ec;
    const auto st = std::filesystem::symlink_status(path, ec);
    if (ec) {
        if (ec == std::errc::no_such_file_or_directory || ec == std::errc::not_a_directory) return PathKind::Missing;
        return PathKind::Unknown;
    }
    if (st.type() == std::filesystem::file_type::not_found) return PathKind::Missing;
    if (st.type() == std::filesystem::file_type::directory) return PathKind::Directory;
    return PathKind::File;
}

std::vector<DirEntry> LocalRelocateFs::list(const std::string& path) {
    std::vector<DirEntry> out;
    std::error_code ec;
    std::filesystem::directory_iterator it(path, std::filesystem::directory_options::skip_permission_denied, ec);
    if (ec) return out;
    for (const auto& entry : it) {
        DirEntry d;
        d.name = entry.path().filename().string();
        std::error_code stat_ec;
        const auto st = entry.symlink_status(stat_ec);
        if (!stat_ec) {
            d.is_symlink = std::filesystem::is_symlink(st);
            d.is_dir = std::filesystem::is_directory(st);
            if (!d.is_dir && !d.is_symlink) {
                std::error_code size_ec;
                const auto sz = entry.file_size(size_ec);
                if (!size_ec) d.size = static_cast<std::int64_t>(sz);
            }
        }
        out.push_back(std::move(d));
    }
    return out;
}

std::optional<std::int64_t> LocalRelocateFs::free_space(const std::string& path) {
    if (path.empty()) return std::nullopt;
    std::filesystem::path current(path);
    std::error_code ec;
    while (!current.empty()) {
        const auto st = std::filesystem::symlink_status(current, ec);
        if (!ec && st.type() != std::filesystem::file_type::not_found) break;
        const auto parent = current.parent_path();
        if (parent == current) break;
        current = parent;
    }
    if (current.empty()) return std::nullopt;
    const auto info = std::filesystem::space(current, ec);
    if (ec) return std::nullopt;
    return static_cast<std::int64_t>(info.available);
}

LinkInfo LocalRelocateFs::link_info(const std::string& path) const {
    LinkInfo out;
    if (path.empty()) return out;
#ifdef _WIN32
    constexpr DWORD kMountPoint = 0xA0000003UL;  // IO_REPARSE_TAG_MOUNT_POINT (junction)
    constexpr DWORD kSymlink = 0xA000000CUL;     // IO_REPARSE_TAG_SYMLINK
    const int wlen = MultiByteToWideChar(CP_UTF8, 0, path.c_str(), -1, nullptr, 0);
    if (wlen <= 0) return out;
    std::wstring wpath(static_cast<std::size_t>(wlen), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, path.c_str(), -1, wpath.data(), wlen);
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(wpath.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return out;
    CloseHandle(h);
    if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT)) return out;
    const DWORD tag = fd.dwReserved0;
    if (tag == kMountPoint) out.kind = "junction";
    else if (tag == kSymlink) out.kind = "symlink";
    else return out;  // 其它重解析点(非别名)不视为链接。
    out.is_link = true;
#else
    struct stat st;
    if (lstat(path.c_str(), &st) != 0) return out;
    if (S_ISLNK(st.st_mode)) {
        out.kind = "symlink";
        out.is_link = true;
        char buf[4096];
        const ssize_t n = readlink(path.c_str(), buf, sizeof(buf) - 1);
        if (n > 0) {
            buf[n] = '\0';
            out.target = normalize_link_target(path, buf);
        }
        return out;
    }
    if (!S_ISDIR(st.st_mode) && st.st_nlink >= 2) {
        out.is_link = true;
        out.kind = "hardlink";  // 硬链接无独立链接对象, 目标留空。
    }
    return out;
#endif
    // 目标解析: symlink/junction 走 read_symlink; 失败则目标留空。
    std::error_code target_ec;
    const auto target = std::filesystem::read_symlink(path, target_ec);
    if (!target_ec) out.target = normalize_link_target(path, target.string());
    return out;
}

bool LocalRelocateFs::move_tree(const std::string& source, const std::string& target, std::string& error) {
    const std::filesystem::path src(source);
    const std::filesystem::path dst(target);
    std::error_code ec;
    if (!std::filesystem::exists(src, ec)) {
        error = "源路径不存在: " + source;
        return false;
    }
    if (std::filesystem::exists(dst, ec)) {
        error = "目标路径已存在: " + target;
        return false;
    }
    if (src == dst) {
        error = "源与目标相同: " + source;
        return false;
    }
    std::filesystem::create_directories(dst.parent_path(), ec);
    if (ec) {
        error = "创建目标父目录失败: " + ec.message();
        return false;
    }
    std::filesystem::rename(src, dst, ec);
    if (!ec) return true;
    ec.clear();
    const bool copy_ok = std::filesystem::is_directory(src, ec)
                             ? (std::filesystem::copy(src, dst,
                                                      std::filesystem::copy_options::recursive |
                                                          std::filesystem::copy_options::copy_symlinks,
                                                      ec),
                                !ec)
                             : (std::filesystem::copy_file(src, dst, std::filesystem::copy_options::none, ec), !ec);
    if (!copy_ok) {
        std::error_code cleanup_ec;
        std::filesystem::remove_all(dst, cleanup_ec);
        error = "跨盘复制失败: " + ec.message();
        return false;
    }
    std::error_code remove_ec;
    std::filesystem::remove_all(src, remove_ec);
    if (remove_ec) {
        std::error_code cleanup_ec;
        std::filesystem::remove_all(dst, cleanup_ec);
        error = "移除源路径失败: " + remove_ec.message();
        return false;
    }
    return true;
}

bool LocalRelocateFs::remove_empty_dirs(const std::string& root) {
    std::error_code ec;
    const std::filesystem::path root_path(root);
    if (!std::filesystem::is_directory(root_path, ec)) return true;
    std::vector<std::filesystem::path> dirs;
    for (std::filesystem::recursive_directory_iterator it(
             root_path, std::filesystem::directory_options::skip_permission_denied, ec),
         end;
         !ec && it != end; it.increment(ec)) {
        std::error_code st_ec;
        if (it->is_directory(st_ec) && !it->is_symlink(st_ec)) dirs.push_back(it->path());
    }
    std::sort(dirs.begin(), dirs.end(), [](const auto& a, const auto& b) {
        return a.string().size() > b.string().size();
    });
    bool ok = true;
    for (const auto& dir : dirs) {
        std::error_code dir_ec;
        if (std::filesystem::is_empty(dir, dir_ec) && !dir_ec) {
            std::error_code rem_ec;
            std::filesystem::remove(dir, rem_ec);
            if (rem_ec) ok = false;
        }
    }
    return ok;
}

std::optional<std::int64_t> LocalRelocateFs::dir_size(const std::string& path) const {
    if (path.empty()) return std::nullopt;
    std::error_code ec;
    const std::filesystem::path root_path(path);
    const auto root_st = std::filesystem::symlink_status(root_path, ec);
    if (ec) return std::nullopt;
    if (root_st.type() == std::filesystem::file_type::not_found) return std::int64_t{0};
    // 根路径本身是 symlink/junction => 不跟随, 返回 nullopt(避免别名重复计盘/跨根误判)。
    if (std::filesystem::is_symlink(root_st)) return std::nullopt;
    std::int64_t total = 0;
    for (std::filesystem::recursive_directory_iterator it(
             root_path, std::filesystem::directory_options::skip_permission_denied, ec),
         end;
         !ec && it != end; it.increment(ec)) {
        std::error_code st_ec;
        const auto st = it->symlink_status(st_ec);
        if (st_ec) continue;
        if (std::filesystem::is_symlink(st)) continue;  // 不跟随别名/链接, 避免重复计盘。
        if (std::filesystem::is_regular_file(st)) {
            std::error_code size_ec;
            const auto sz = it->file_size(size_ec);
            if (!size_ec) total += static_cast<std::int64_t>(sz);
        }
    }
    if (ec) return std::nullopt;
    return total;
}

#ifdef _WIN32
namespace {

#ifndef IO_REPARSE_TAG_MOUNT_POINT
#define IO_REPARSE_TAG_MOUNT_POINT 0xA0000003UL
#endif

// MountPoint reparse data buffer(SDK ntifs 结构的本地等价布局, 避免内核头依赖)。
// 注意: MountPoint 形态没有 Flags 字段(那是 SymbolicLink 形态才有的), PathBuffer 从偏移 16 起。
struct JunctionReparseBuffer {
    ULONG ReparseTag;
    USHORT ReparseDataLength;
    USHORT Reserved;
    USHORT SubstituteNameOffset;
    USHORT SubstituteNameLength;
    USHORT PrintNameOffset;
    USHORT PrintNameLength;
    WCHAR PathBuffer[1];
};

// 给已打开的空目录挂 MountPoint reparse point(目录 junction); 目标用 \??\ 绝对路径前缀。
bool set_junction_reparse(HANDLE h, const std::wstring& target_abs, std::string& error) {
    const std::wstring sub = L"\\??\\" + target_abs;
    const std::wstring print = target_abs;
    const USHORT sub_bytes = static_cast<USHORT>(sub.size() * sizeof(wchar_t));
    const USHORT print_bytes = static_cast<USHORT>(print.size() * sizeof(wchar_t));
    const USHORT null_bytes = static_cast<USHORT>(sizeof(wchar_t));
    // PathBuffer: substitute + NUL + printable + NUL; 头部四字段 8 字节。
    const ULONG path_bytes = sub_bytes + null_bytes + print_bytes + null_bytes;
    const ULONG data_len = 8 + path_bytes;
    const std::size_t buf_size = offsetof(JunctionReparseBuffer, PathBuffer) + path_bytes;
    std::vector<unsigned char> buf(buf_size, 0);
    auto* rdb = reinterpret_cast<JunctionReparseBuffer*>(buf.data());
    rdb->ReparseTag = IO_REPARSE_TAG_MOUNT_POINT;
    rdb->ReparseDataLength = data_len;
    rdb->Reserved = 0;
    rdb->SubstituteNameOffset = 0;
    rdb->SubstituteNameLength = sub_bytes;
    rdb->PrintNameOffset = sub_bytes + null_bytes;
    rdb->PrintNameLength = print_bytes;
    wmemcpy(rdb->PathBuffer, sub.c_str(), sub.size());
    wmemcpy(rdb->PathBuffer + sub.size() + 1, print.c_str(), print.size());
    DWORD bytes_ret = 0;
    const BOOL ok = DeviceIoControl(h, FSCTL_SET_REPARSE_POINT, rdb, static_cast<DWORD>(buf_size),
                                     nullptr, 0, &bytes_ret, nullptr);
    if (!ok) {
        error = "FSCTL_SET_REPARSE_POINT 失败, err=" + std::to_string(GetLastError());
        return false;
    }
    return true;
}

}  // namespace
#endif

bool LocalRelocateFs::create_dir_alias(const std::string& link, const std::string& target,
                                       std::string& error) {
    const std::filesystem::path l(link);
    std::error_code ec;
    if (std::filesystem::exists(l, ec)) {
        // qB 搬走文件后留下的空真目录: 清空后让位给链接; 非空/已占链接位保守报错。
        if (std::filesystem::is_directory(l, ec) && !std::filesystem::is_symlink(l, ec)) {
            if (!std::filesystem::is_empty(l, ec)) {
                error = "内容根目录非空: " + link;
                return false;
            }
            std::filesystem::remove(l, ec);
        } else {
            error = "链接位已存在: " + link;
            return false;
        }
    }
    std::filesystem::create_directories(l.parent_path(), ec);
    if (ec) {
        error = "创建父目录失败: " + ec.message();
        return false;
    }
#ifdef _WIN32
    // junction: 先建空目录, 再挂 reparse point; 挂不上回落目录符号链接。
    std::filesystem::create_directory(l, ec);
    if (ec) {
        error = "创建目录失败: " + ec.message();
        return false;
    }
    const int wlen = MultiByteToWideChar(CP_UTF8, 0, link.c_str(), -1, nullptr, 0);
    if (wlen <= 0) {
        std::filesystem::remove(l, ec);
        error = "路径编码失败";
        return false;
    }
    std::wstring wlink(static_cast<std::size_t>(wlen), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, link.c_str(), -1, wlink.data(), wlen);
    HANDLE h = CreateFileW(wlink.c_str(), GENERIC_WRITE, 0, nullptr, OPEN_EXISTING,
                           FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS, nullptr);
    if (h == INVALID_HANDLE_VALUE) {
        std::filesystem::remove(l, ec);
        error = "打开目录失败, err=" + std::to_string(GetLastError());
        return false;
    }
    std::filesystem::path target_path(target);
    std::error_code abs_ec;
    std::wstring wtarget = std::filesystem::absolute(target_path, abs_ec).wstring();
    if (abs_ec) wtarget = target_path.wstring();
    std::replace(wtarget.begin(), wtarget.end(), L'/', L'\\');
    std::string junction_err;
    if (!set_junction_reparse(h, wtarget, junction_err)) {
        CloseHandle(h);
        std::filesystem::remove(l, ec);
        std::filesystem::create_directory_symlink(target, l, ec);
        if (ec) {
            error = "junction 与 symlink 均失败: " + junction_err + "; " + ec.message();
            return false;
        }
        return true;
    }
    CloseHandle(h);
    return true;
#else
    std::filesystem::create_directory_symlink(target, l, ec);
    if (ec) {
        error = ec.message();
        return false;
    }
    return true;
#endif
}

bool LocalRelocateFs::create_file_alias(const std::string& link, const std::string& target,
                                        const std::string& kind, std::string& error) {
    const std::filesystem::path l(link);
    std::error_code ec;
    std::filesystem::create_directories(l.parent_path(), ec);
    if (ec) {
        error = "创建父目录失败: " + ec.message();
        return false;
    }
    // 硬链接同卷约束在 C++ 侧未建模; 别名统一建符号链接(可跨卷), hardlink 形态留待后续切片。
    (void)kind;
    std::filesystem::create_symlink(target, l, ec);
    if (ec) {
        error = ec.message();
        return false;
    }
    return true;
}

bool LocalRelocateFs::remove_link(const std::string& link, std::string& error) {
#ifdef _WIN32
    const int wlen = MultiByteToWideChar(CP_UTF8, 0, link.c_str(), -1, nullptr, 0);
    if (wlen <= 0) {
        error = "路径编码失败";
        return false;
    }
    std::wstring wlink(static_cast<std::size_t>(wlen), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, link.c_str(), -1, wlink.data(), wlen);
    const DWORD attr = GetFileAttributesW(wlink.c_str());
    if (attr == INVALID_FILE_ATTRIBUTES) return true;  // 已不存在, 幂等。
    // 目录 junction/目录符号链接用 RemoveDirectoryW(只删链接名, 不穿透目标); 文件链接用 DeleteFileW。
    const BOOL ok = (attr & FILE_ATTRIBUTE_DIRECTORY) ? RemoveDirectoryW(wlink.c_str())
                                                      : DeleteFileW(wlink.c_str());
    if (!ok) {
        error = "删除链接失败, err=" + std::to_string(GetLastError());
        return false;
    }
    return true;
#else
    std::error_code ec;
    std::filesystem::remove(link, ec);  // 只删链接名, 不穿透目标内容。
    if (ec) {
        error = ec.message();
        return false;
    }
    return true;
#endif
}

// ---------------------------------------------------------------- module wiring

RelocateModule::RelocateModule() {
    owned_fs_ = std::make_unique<LocalRelocateFs>();
    fs_ = owned_fs_.get();
}

RelocateModule::RelocateModule(std::shared_ptr<const contracts::ConfigView> config,
                               contracts::TorrentReadModel& torrents,
                               contracts::WriteActionsPort& writes,
                               contracts::QbReadPort* qb,
                               RelocateFsPort* fs,
                               contracts::TransferPort* transfer,
                               contracts::OpsPort* ops,
                               contracts::GroupingPort* grouping)
    : config_(std::move(config)),
      torrents_(&torrents),
      writes_(&writes),
      qb_(qb),
      fs_(fs),
      transfer_(transfer),
      ops_(ops),
      grouping_(grouping) {
    if (!fs_) {
        owned_fs_ = std::make_unique<LocalRelocateFs>();
        fs_ = owned_fs_.get();
    }
}

const char* RelocateModule::module_name() { return "relocate"; }

const contracts::RelocateConfigView& RelocateModule::config() const {
    static const contracts::RelocateConfigView kDefault;
    return config_ ? config_->relocate : kDefault;
}

double RelocateModule::now() const {
    if (clock_) return clock_();
    return std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
}

void RelocateModule::set_clock(std::function<double()> clock) { clock_ = std::move(clock); }

void RelocateModule::set_state_slice(RelocateStatePort& slice) {
    slice_ = &slice;
    apply_state(slice.get());
}

void RelocateModule::set_group_members_provider(GroupMembersProvider provider) {
    group_members_ = std::move(provider);
}

void RelocateModule::apply_state(const RelocateState& state) {
    state_ = state;
    size_samples_.clear();  // 内存态采样基线不落盘, 重启后首拍重建。
    // 账重载: 候选池与记录级文件表缓存一并失效(对齐 Python 重启清空候选池; 缓存随快照代际重建)。
    foreign_pending_.clear();
    foreign_file_cache_.clear();
}

void RelocateModule::commit_state() {
    if (slice_) slice_->save(state_);
}

PathKind RelocateModule::probe_kind(const std::string& path) const {
    if (!fs_) return PathKind::Unknown;
    return fs_->probe(path);
}

std::vector<DirEntry> RelocateModule::list_dir(const std::string& path) const {
    if (!fs_) return {};
    return fs_->list(path);
}

std::optional<std::int64_t> RelocateModule::free_space_of(const std::string& path) const {
    if (!fs_) return std::nullopt;
    return fs_->free_space(path);
}

std::optional<std::int64_t> RelocateModule::sample_dst_size(const std::string& path) const {
    if (!fs_ || path.empty()) return std::nullopt;
    return fs_->dir_size(path);
}

namespace {

bool state_moving(const std::string& state) {
    return state.rfind("moving", 0) == 0 || state == "allocating";
}

}  // namespace

void RelocateModule::retarget_fastresume(const RelocatePlan& plan, RelocateJob& job) {
    const std::string backup = trim_copy(config().bt_backup);
    if (backup.empty()) {
        job.fastresume = "disabled";
        return;
    }
    const std::string old_root = plan.content_source.empty() ? plan.source : plan.content_source;
    const std::string new_root = plan.content_target.empty() ? plan.target : plan.content_target;
    if (old_root.empty() || new_root.empty()) {
        job.fastresume = "skipped: 旧根/新根缺失";
        return;
    }

    fr::LocalFastresumeFs local_fs;
    fr::FastresumeFsPort& fs_port = fr_fs_ ? *fr_fs_ : local_fs;
    std::size_t written = 0, unchanged = 0, not_found = 0, error = 0;
    std::string last_error;
    for (const auto& h : plan.hashes) {
        std::string v1, v2;
        const auto rep = torrents_ ? torrents_->find(h) : nullptr;
        if (rep) {
            v1 = rep->hash_v1;
            v2 = rep->hash_v2;
        }
        // 身份兜底: 读模型只带 id 时用 id 尝试(白名单在 fr::retarget 内过滤, 非法 hash 直拒)。
        if (v1.empty() && v2.empty()) v1 = h;
        const auto report = fr::retarget(backup, v1, v2, old_root, new_root, fs_port);
        if (report.status == "written") ++written;
        else if (report.status == "unchanged") ++unchanged;
        else if (report.status == "not_found") ++not_found;
        else {
            ++error;
            last_error = report.error;
        }
    }
    std::string summary = "written=" + std::to_string(written) + " unchanged=" + std::to_string(unchanged) +
                          " not_found=" + std::to_string(not_found) + " error=" + std::to_string(error);
    if (error > 0 && !last_error.empty()) summary += " last=" + last_error;
    job.fastresume = summary;
}

// ---------------------------------------------------------------- precheck / plan

bool RelocateModule::source_files(const RelocateRequest& request, const contracts::Torrent& rep,
                                  std::vector<std::string>& files,
                                  std::map<std::string, std::int64_t>& sizes,
                                  std::vector<std::string>& unknown_sizes) const {
    files.clear();
    sizes.clear();
    unknown_sizes.clear();
    auto load_remote = [&](std::map<std::string, std::int64_t>& out) {
        if (!qb_) return false;
        try {
            const auto remote = qb_->torrents_files(rep.id);
            for (const auto& f : remote) {
                const std::string rel = normalize_relative(f.name);
                if (rel.empty()) continue;
                out[rel] = f.size;
            }
        } catch (...) {
            return false;
        }
        return true;
    };
    if (!request.files.empty() || !request.file_sizes.empty()) {
        // Normalize caller-supplied size keys (backslashes/trailing slashes collapse to the same key).
        std::map<std::string, std::int64_t> supplied;
        for (const auto& [raw, size] : request.file_sizes) {
            const std::string rel = normalize_relative(raw);
            if (!rel.empty()) supplied[rel] = size;
        }
        std::vector<std::string> requested = request.files;
        if (requested.empty()) {
            for (const auto& [rel, _size] : supplied) requested.push_back(rel);
        }
        std::set<std::string> requested_norm;
        for (const auto& raw : requested) {
            const std::string rel = normalize_relative(raw);
            if (!rel.empty()) requested_norm.insert(rel);
        }
        // A partial/mismatched size map must not silently pass as complete metadata.
        if (!request.files.empty() && !supplied.empty()) {
            for (const auto& [rel, _size] : supplied) {
                if (!requested_norm.contains(rel)) return false;
            }
        }
        std::set<std::string> seen;
        bool need_remote = false;
        for (const auto& raw : requested) {
            const std::string rel = normalize_relative(raw);
            if (rel.empty() || !seen.insert(rel).second) continue;
            files.push_back(rel);
            if (auto it = supplied.find(rel); it != supplied.end()) {
                sizes[rel] = it->second;
            } else {
                sizes[rel] = 0;
                need_remote = true;
            }
        }
        if (files.empty()) return false;
        if (need_remote) {
            std::map<std::string, std::int64_t> remote_sizes;
            load_remote(remote_sizes);
            for (const auto& rel : files) {
                if (supplied.contains(rel)) continue;
                auto it = remote_sizes.find(rel);
                if (it != remote_sizes.end()) {
                    sizes[rel] = it->second;
                } else {
                    unknown_sizes.push_back(rel);
                }
            }
        }
        std::sort(files.begin(), files.end());
        return true;
    }
    if (!qb_) return false;
    std::vector<contracts::TorrentFile> remote;
    try {
        remote = qb_->torrents_files(rep.id);
    } catch (...) {
        return false;
    }
    std::set<std::string> seen;
    for (const auto& f : remote) {
        const std::string rel = normalize_relative(f.name);
        if (rel.empty() || !seen.insert(rel).second) continue;
        files.push_back(rel);
        sizes[rel] = f.size;
    }
    std::sort(files.begin(), files.end());
    return !files.empty();
}

bool RelocateModule::active_job_conflict(const RelocatePlan& plan) const {
    for (const auto& [job_id, job] : state_.jobs) {
        if (job.phase != RelocateJobPhase::Pending && job.phase != RelocateJobPhase::Moving) continue;
        for (const auto& h : plan.hashes) {
            if (std::find(job.hashes.begin(), job.hashes.end(), h) != job.hashes.end()) return true;
        }
        for (const auto& a : {job.source, job.target}) {
            for (const auto& b : {plan.source, plan.target}) {
                if (a.empty() || b.empty()) continue;
                if (paths_equal(a, b) || within(a, b) || within(b, a)) return true;
            }
        }
    }
    return false;
}

RelocatePlan RelocateModule::build_plan(const RelocateRequest& request, bool& files_ok) const {
    files_ok = false;
    RelocatePlan plan;
    plan.target = request.target.empty() ? "" : normalize_path(request.target, false);
    for (const auto& h : request.hashes) {
        if (h.empty()) continue;
        if (std::find(plan.hashes.begin(), plan.hashes.end(), h) == plan.hashes.end()) plan.hashes.push_back(h);
    }
    plan.member_count = plan.hashes.size();
    auto add_reason = [&](const std::string& gate, RelocateVerdict cls, const std::string& text) {
        plan.reasons.push_back(RelocateReason{gate, cls, text});
        if (cls == RelocateVerdict::Confirm) plan.needs_confirm = true;
    };

    if (!config().enabled) {
        add_reason("disabled", RelocateVerdict::Blocked, "整组迁移未启用(config.relocate.enabled=false)");
        plan.verdict = RelocateVerdict::Blocked;
        return plan;
    }
    if (plan.hashes.empty()) {
        add_reason("empty_hashes", RelocateVerdict::Blocked, "迁移请求未指定任何种子");
        plan.verdict = RelocateVerdict::Blocked;
        return plan;
    }
    if (plan.target.empty()) {
        add_reason("invalid_target", RelocateVerdict::Blocked, "目标路径为空");
        plan.verdict = RelocateVerdict::Blocked;
        return plan;
    }
    if (!torrents_) {
        add_reason("gone", RelocateVerdict::Blocked, "TorrentReadModel 未接入");
        plan.verdict = RelocateVerdict::Blocked;
        return plan;
    }
    contracts::TorrentRef rep;
    for (const auto& h : plan.hashes) {
        auto found = torrents_->find(h);
        if (!found) {
            add_reason("gone", RelocateVerdict::Blocked, "种子已不在客户端: " + h);
            plan.verdict = RelocateVerdict::Blocked;
            return plan;
        }
        if (!rep) rep = found;
        const std::string state = ascii_lower(found->state);
        if (state.find("moving") != std::string::npos) {
            add_reason("moving", RelocateVerdict::Blocked, "成员正处于 qB 搬迁态: " + h);
        }
        if (found->auto_tmm) {
            add_reason("auto_tmm", RelocateVerdict::Blocked, "成员由 qB 自动管理(AutoTMM): " + h);
        }
        if (found->progress < 1.0) {
            add_reason("incomplete", RelocateVerdict::Blocked, "成员尚未完成(progress<1): " + h);
        }
    }
    plan.mover = plan.hashes.front();
    std::string source_raw = request.save_path.empty() ? rep->save_path : request.save_path;
    plan.source = normalize_path(source_raw, false);
    if (plan.source.empty()) {
        add_reason("source_unknown", RelocateVerdict::Blocked, "源保存路径为空");
    }
    for (const auto& h : plan.hashes) {
        auto found = torrents_->find(h);
        if (found && !paths_equal(found->save_path, source_raw)) {
            add_reason("source_mismatch", RelocateVerdict::Blocked,
                       "所选成员保存路径不一致, 不能作为同一迁移组: " + h);
            break;
        }
    }

    if (active_job_conflict(plan)) {
        add_reason("unfinished", RelocateVerdict::Blocked, "该组或路径存在未收尾迁移作业, 请等待或先取消");
    }

    // Partial-group detection via the grouping read provider.
    plan.group_members = plan.hashes;
    if (group_members_) {
        std::set<std::string> all;
        for (const auto& h : plan.hashes) {
            auto members = group_members_(h);
            for (const auto& m : members) {
                if (!m.empty()) all.insert(m);
            }
            all.insert(h);
        }
        plan.group_members.assign(all.begin(), all.end());
        std::set<std::string> selected(plan.hashes.begin(), plan.hashes.end());
        for (const auto& m : plan.group_members) {
            if (!selected.contains(m)) plan.partial_missing_hashes.push_back(m);
        }
        if (!plan.partial_missing_hashes.empty()) {
            plan.partial_group = true;
            add_reason("partial_group", RelocateVerdict::Confirm,
                       "仅选择了组内 " + std::to_string(plan.hashes.size()) + "/" +
                           std::to_string(plan.group_members.size()) + " 个成员, 缺失: " +
                           first_3_join(plan.partial_missing_hashes) + " —— 部分组迁移需显式确认");
            plan.notes.push_back("部分组迁移不会移动未选成员, 可能造成同组路径分裂");
        }
    }

    // Idempotent branch: already at target.
    if (!plan.source.empty() && paths_equal(plan.source, plan.target)) {
        plan.already_at_target = true;
        plan.notes.push_back("所有成员已在目标位置(幂等): 无需迁移");
        plan.verdict = plan.needs_confirm ? RelocateVerdict::Confirm : RelocateVerdict::Ok;
        return plan;
    }
    if (!plan.source.empty() &&
        (within(plan.source, plan.target) || within(plan.target, plan.source))) {
        add_reason("target_nested", RelocateVerdict::Blocked,
                   "目标与源路径互相嵌套(含父子目录), 迁移会造成路径递归或数据覆盖");
    }

    plan.overwrite_requested = request.overwrite;
    std::vector<std::string> files;
    std::map<std::string, std::int64_t> sizes;
    std::vector<std::string> unknown_sizes;
    if (!source_files(request, *rep, files, sizes, unknown_sizes)) {
        add_reason("files_unknown", RelocateVerdict::Blocked, "无法读取文件列表或文件/大小映射不一致, 不能判定迁移内容");
        plan.verdict = RelocateVerdict::Blocked;
        return plan;
    }
    files_ok = true;
    plan.files = std::move(files);
    plan.file_sizes = std::move(sizes);
    plan.unknown_size_files = std::move(unknown_sizes);
    plan.size_unknown = !plan.unknown_size_files.empty();
    plan.file_count = plan.files.size();
    for (const auto& [name, size] : plan.file_sizes) {
        if (size > 0) plan.total_bytes += size;
    }
    plan.needed_bytes = plan.total_bytes;
    plan.content_rel = content_root_rel(plan.files);
    plan.content_source = plan.content_rel.empty() ? plan.source : join_path(plan.source, plan.content_rel);
    plan.content_target = plan.content_rel.empty() ? plan.target : join_path(plan.target, plan.content_rel);

    // Source side three states: declared file or .!qB twin.
    const PathKind source_root_kind = probe_kind(plan.content_source);
    if (source_root_kind == PathKind::Unknown) {
        plan.source_unknown = true;
        add_reason("source_unknown", RelocateVerdict::Blocked, "源路径存在性不可判定: " + plan.content_source);
    } else if (source_root_kind == PathKind::File && !plan.content_rel.empty()) {
        add_reason("source_type", RelocateVerdict::Blocked, "源内容根应为目录但实际是文件: " + plan.content_source);
    }
    for (const auto& file : plan.files) {
        const std::string full = join_path(plan.source, file);
        const PathKind kind = probe_kind(full);
        if (kind == PathKind::Missing) {
            const PathKind twin = probe_kind(full + ".!qB");
            if (twin == PathKind::File || twin == PathKind::Directory) {
                plan.qb_temp = true;
                plan.notes.push_back("文件处于 .!qB 未落定态: " + file);
            } else if (twin == PathKind::Unknown) {
                plan.source_unknown = true;
                plan.unknown_files.push_back(file);
            } else {
                plan.source_missing = true;
                plan.missing_files.push_back(file);
            }
        } else if (kind == PathKind::Unknown) {
            plan.source_unknown = true;
            plan.unknown_files.push_back(file);
        }
    }
    if (plan.qb_temp) {
        add_reason("qb_temp", RelocateVerdict::Blocked, "存在 .!qB 未落定文件, 数据尚未落定不能迁移");
    }
    if (!plan.unknown_files.empty()) {
        add_reason("source_unknown", RelocateVerdict::Blocked,
                   "源文件存在性不可判定: " + first_3_join(plan.unknown_files));
    }
    if (!plan.missing_files.empty()) {
        add_reason("source_missing", RelocateVerdict::Blocked,
                   "源文件缺失(原名与 .!qB 孪生均不存在): " + first_3_join(plan.missing_files) +
                       " —— qB 对读不到的源文件会忽略并算成功, 保守拒绝零搬移假成功");
    }

    // Target side: type, existence, conflict, overwrite protection.
    const PathKind target_kind = probe_kind(plan.target);
    if (target_kind == PathKind::Unknown) {
        add_reason("target_unknown", RelocateVerdict::Blocked, "目标路径存在性不可判定: " + plan.target);
    } else if (target_kind == PathKind::File) {
        add_reason("target_type", RelocateVerdict::Blocked, "目标路径已存在但不是目录: " + plan.target);
    } else if (target_kind == PathKind::Directory) {
        plan.target_exists = true;
        const auto entries = list_dir(plan.target);
        if (!entries.empty()) plan.target_conflict = true;
        for (const auto& file : plan.files) {
            const PathKind child = probe_kind(join_path(plan.target, file));
            if (child != PathKind::Missing) {
                plan.target_conflict = true;
                break;
            }
        }
        if (plan.target_conflict) {
            // Python semantics: target_conflict is always a hard block. Overwrite is not
            // executable through the filesystem/transfer contract (move_tree never overwrites),
            // so accepting overwrite+confirm here would fail mid-move; keep it blocked.
            add_reason("target_conflict", RelocateVerdict::Blocked,
                       "目标已存在同名内容或非空目录, 覆盖保护默认拒绝: " + plan.target);
        } else if (!entries.empty() || plan.target_exists) {
            plan.notes.push_back("目标目录已存在但为空, 可继续迁移");
        }
    }

    // Volume/space protection.
    plan.cross_drive = !same_volume(plan.source, plan.target);
    plan.target_free = free_space_of(plan.target);
    if (plan.cross_drive) {
        if (plan.size_unknown) {
            plan.space_ok = false;
            add_reason("space", RelocateVerdict::Blocked,
                       "跨盘迁移存在无法确认大小的文件(保守拒绝, 不按 0 字节放行): " +
                           first_3_join(plan.unknown_size_files));
        } else if (!plan.target_free.has_value()) {
            plan.space_ok = false;
            add_reason("space", RelocateVerdict::Blocked, "跨盘迁移目标卷剩余空间不可判定");
        } else if (*plan.target_free < plan.total_bytes) {
            plan.space_ok = false;
            add_reason("space", RelocateVerdict::Blocked,
                       "目标卷剩余 " + std::to_string(*plan.target_free) + " 字节 < 本组数据 " +
                           std::to_string(plan.total_bytes) + " 字节, 空间不足");
        } else {
            plan.notes.push_back("源与目标跨盘: 走复制并校验目标卷剩余空间");
        }
    } else {
        plan.notes.push_back("源与目标同卷: rename 不占额外空间, 空间预检不适用");
    }

    // Form planning (threshold/hard_max). Alias link building itself is a later slice.
    const bool multi = plan.hashes.size() > 1;
    const std::size_t threshold = static_cast<std::size_t>(std::max(1, config().alias_file_threshold));
    const std::size_t hard_max = static_cast<std::size_t>(std::max(1, config().hard_max_links));
    const bool exclusive = !plan.content_rel.empty();
    if (!multi) {
        plan.form = RelocateForm::Direct;
        plan.notes.push_back("单成员组: 直接迁移, 不需要别名");
    } else if (plan.file_count >= threshold && exclusive) {
        plan.form = RelocateForm::DirAlias;
        add_reason("form_confirm", RelocateVerdict::Confirm,
                   "文件数 " + std::to_string(plan.file_count) + " >= 阈值 " + std::to_string(threshold) +
                       " 且内容根目录专属: 目录别名形态需确认");
        plan.notes.push_back("alias link build/finalize is deferred to a later slice; core move uses direct transfer");
    } else if (plan.file_count > hard_max) {
        plan.form = RelocateForm::Reject;
        add_reason("form_limit", RelocateVerdict::Blocked,
                   "文件数 " + std::to_string(plan.file_count) + " 超过逐文件链接硬上限 " +
                       std::to_string(hard_max));
    } else {
        plan.form = RelocateForm::FileLinks;
        plan.notes.push_back("多成员组: 逐文件链接形态规划(别名本体留待后续切片), 核心执行直接搬移内容根");
    }

    plan.verdict = RelocateVerdict::Ok;
    for (const auto& r : plan.reasons) {
        if (r.cls == RelocateVerdict::Blocked) {
            plan.verdict = RelocateVerdict::Blocked;
            break;
        }
        if (r.cls == RelocateVerdict::Confirm) plan.verdict = RelocateVerdict::Confirm;
    }
    if (plan.verdict == RelocateVerdict::Confirm) plan.needs_confirm = true;
    return plan;
}

RelocatePlan RelocateModule::precheck(const RelocateRequest& request) const {
    bool files_ok = false;
    return build_plan(request, files_ok);
}

namespace {

// Tail of `path` relative to `scope` (empty when equal); nullopt when outside.
std::optional<std::string> rel_under(const std::string& scope, const std::string& path) {
    const std::string s = RelocateModule::normalize_for_compare(scope);
    const std::string p = RelocateModule::normalize_for_compare(path);
    if (s.empty() || p.empty()) return std::nullopt;
    if (s == p) return "";
    if (p.rfind(s + "/", 0) == 0) return p.substr(s.size() + 1);
    return std::nullopt;
}

}  // namespace

PrecheckAddResult RelocateModule::precheck_add(const std::string& save_path_in,
                                               const std::string& name_in) const {
    PrecheckAddResult out;
    const std::string sp = trim_copy(save_path_in);
    const std::string nm = trim_copy(name_in);
    out.save_path = sp;
    out.name = nm;
    if (sp.empty() || nm.empty()) {
        out.cls = "blocked";
        out.reasons.push_back({"param", "blocked", "save_path 与 name 均不能为空"});
        return out;
    }
    const std::string landing = normalize_path(join_path(sp, nm), false);
    out.requested_path = landing;

    LinkInfo link;
    if (fs_) link = fs_->link_info(landing);

    // Active non-terminal job whose alias scope covers the landing (mirrors Python
    // scope_hit / evaluate_add sections 2-3; direct form has no alias, never hits).
    const RelocateJob* scope_job = nullptr;
    std::string scope_kind;
    for (const auto& [id, job] : state_.jobs) {
        if (job.phase != RelocateJobPhase::Pending && job.phase != RelocateJobPhase::Moving) continue;
        const std::string kind = alias_kind_of_form(job.form);
        if (kind == "direct") continue;
        if (!paths_equal(sp, job.source)) continue;
        const std::string scope_root = job.content_source.empty() ? job.source : job.content_source;
        if (!within(scope_root, landing)) continue;
        scope_job = &job;
        scope_kind = kind;
        break;
    }

    std::optional<std::int64_t> target_free;
    if (scope_job) {
        const std::string dst =
            scope_job->content_target.empty() ? scope_job->target : scope_job->content_target;
        target_free = free_space_of(dst);
    }

    if (scope_job && scope_kind == "dir") {
        const std::string scope_root =
            scope_job->content_source.empty() ? scope_job->source : scope_job->content_source;
        const std::string dst_root =
            scope_job->content_target.empty() ? scope_job->target : scope_job->content_target;
        const auto rel = rel_under(scope_root, landing);
        std::string actual = dst_root;
        if (rel && !rel->empty()) actual = join_path(dst_root, *rel);
        out.actual_path = actual;
        out.volume_free = target_free;
        out.cls = "confirm";
        out.reasons.push_back({"alias_scope", "confirm",
            "该目录已迁移到 " + dst_root + "(目录别名): 新种子将落到 " + actual +
                " 而非请求路径 —— 如这是有意的请确认继续; 取消则不改动落点"});
        out.notes.push_back(target_free.has_value() ? "目标卷剩余 " + std::to_string(*target_free) + " 字节"
                                                    : "目标卷剩余不可判定");
        return out;
    }
    if (scope_job && scope_kind == "file") {
        if (link.is_link) {
            if (!link.target.empty()) out.actual_path = link.target;
            out.volume_free = target_free;
            out.cls = "confirm";
            out.reasons.push_back({"alias_file", "confirm",
                "该路径当前是迁移别名链接: 写入将直接覆盖已迁到新位置的数据(同名不同内容会损坏原组数据) "
                "—— 确认是同内容辅种再继续"});
            return out;
        }
        out.notes.push_back("落在原盘真实目录, 与别名作用域无交叉");
        return out;
    }
    if (link.is_link) {
        if (!link.target.empty()) out.actual_path = link.target;
        out.cls = "confirm";
        out.reasons.push_back({"alias_path", "confirm",
            "该路径当前是一条链接(" + link.kind + " -> " + link.target +
                "): 添加将写入链接目标而非请求路径"});
        return out;
    }
    out.cls = "ok";
    return out;
}

// ---------------------------------------------------------------- execution ports

bool RelocateModule::transfer_move(const RelocatePlan& plan, const std::string& job_id, bool rollback,
                                   bool dry_run, std::string& error) const {
    if (dry_run) return true;
    if (transfer_) {
        contracts::RuleActionRequest req;
        req.action = rollback ? "relocate_rollback" : "relocate_move";
        req.hash = plan.mover;
        req.scalar = plan.target;
        req.params["src"] = plan.content_source;
        req.params["dst"] = plan.content_target;
        req.params["save_path"] = plan.source;
        req.params["target"] = plan.target;
        req.params["job_id"] = job_id;
        req.list = plan.files;
        req.dry_run = false;
        const auto outcome = transfer_->run_action(req);
        if (outcome.supported()) {
            if (outcome.ok()) return true;
            error = outcome.message.empty() ? "TransferPort 返回未成功" : outcome.message;
            return false;
        }
    }
    if (!fs_) {
        error = "RelocateFsPort 未接入";
        return false;
    }
    if (rollback) {
        if (!plan.content_rel.empty()) {
            return fs_->move_tree(plan.content_target, plan.content_source, error);
        }
        bool ok = true;
        for (const auto& file : plan.files) {
            const std::string from = join_path(plan.target, file);
            const std::string to = join_path(plan.source, file);
            if (fs_->probe(from) == PathKind::Missing) continue;
            std::string one_error;
            if (!fs_->move_tree(from, to, one_error)) {
                ok = false;
                error = one_error;
            }
        }
        return ok;
    }
    if (!plan.content_rel.empty()) {
        return fs_->move_tree(plan.content_source, plan.content_target, error);
    }
    bool ok = true;
    for (const auto& file : plan.files) {
        const std::string from = join_path(plan.source, file);
        const std::string to = join_path(plan.target, file);
        std::string one_error;
        if (!fs_->move_tree(from, to, one_error)) {
            ok = false;
            error = one_error;
            break;
        }
    }
    return ok;
}

bool RelocateModule::cleanup_empty_dirs(const RelocatePlan& plan) {
    if (ops_) {
        contracts::RuleActionRequest req;
        req.action = "relocate_cleanup_empty_dirs";
        req.scalar = plan.source;
        req.params["path"] = plan.source;
        req.dry_run = false;
        const auto outcome = ops_->run_action(req);
        if (outcome.supported()) return outcome.ok();
    }
    if (!fs_) return false;
    return fs_->remove_empty_dirs(plan.source);
}

std::size_t RelocateModule::regroup_members(const std::vector<std::string>& hashes) {
    if (!grouping_) return 0;
    std::size_t count = 0;
    for (const auto& h : hashes) {
        contracts::RuleActionRequest req;
        req.action = "regroup";
        req.hash = h;
        const auto outcome = grouping_->run_action(req);
        if (outcome.supported() && outcome.ok()) ++count;
    }
    return count;
}

bool RelocateModule::build_alias_links(const RelocatePlan& plan, std::vector<std::string>& built,
                                      std::string& error) {
    if (!fs_) {
        error = "RelocateFsPort 未接入";
        return false;
    }
    auto already_points = [&](const std::string& link, const std::string& target) {
        const LinkInfo info = fs_->link_info(link);
        return info.is_link && paths_equal(info.target, target);
    };
    if (plan.form == RelocateForm::DirAlias) {
        const std::string& link = plan.content_source;
        const std::string& target = plan.content_target;
        if (link.empty() || target.empty()) {
            error = "目录别名缺少内容根路径";
            return false;
        }
        if (paths_equal(link, target)) {
            error = "拒绝自链接: " + link;
            return false;
        }
        if (already_points(link, target)) {
            // 孤儿别名(盘上已指向目标, 账上没落): 入账去重, 幂等跳过重建。
            if (std::find(built.begin(), built.end(), link) == built.end()) built.push_back(link);
            return true;
        }
        std::string one_error;
        if (!fs_->create_dir_alias(link, target, one_error)) {
            error = one_error;
            return false;
        }
        built.push_back(link);
        return true;
    }
    if (plan.form == RelocateForm::FileLinks) {
        for (const auto& file : plan.files) {
            const std::string link = join_path(plan.source, file);
            const std::string target = join_path(plan.target, file);
            if (paths_equal(link, target)) {
                error = "拒绝自链接: " + link;
                return false;
            }
            if (already_points(link, target)) {
                // 孤儿别名(盘上已指向目标, 账上没落): 入账去重, 幂等跳过重建。
                if (std::find(built.begin(), built.end(), link) == built.end()) built.push_back(link);
                continue;
            }
            std::string one_error;
            if (!fs_->create_file_alias(link, target, "symlink", one_error)) {
                error = one_error;
                return false;
            }
            built.push_back(link);
        }
        return true;
    }
    return true;  // direct / reject: 无别名可建。
}

void RelocateModule::rollback_links(const std::vector<std::string>& built, std::string& rollback_error) {
    if (!fs_) return;
    for (const auto& link : built) {
        std::string one_error;
        if (!fs_->remove_link(link, one_error)) {
            if (!rollback_error.empty()) rollback_error += "; ";
            rollback_error += "删链失败 " + link + ": " + one_error;
        }
    }
}

void RelocateModule::append_history(RelocateHistoryEntry entry) {
    state_.history.push_back(std::move(entry));
    if (state_.history.size() > kHistoryLimit) {
        state_.history.erase(state_.history.begin(), state_.history.begin() +
                                                           static_cast<std::ptrdiff_t>(state_.history.size() - kHistoryLimit));
    }
}

RelocateOutcome RelocateModule::execute(const RelocateRequest& request) {
    RelocateOutcome out;
    if (!config().enabled) {
        out.ok = false;
        out.status = "error";
        out.code = "relocate_disabled";
        out.message = "整组迁移未启用(config.relocate.enabled=false)";
        return out;
    }
    bool files_ok = false;
    RelocatePlan plan = build_plan(request, files_ok);
    out.plan = plan;
    out.needs_confirm = plan.needs_confirm;
    if (plan.already_at_target) {
        out.ok = true;
        out.status = "skipped";
        out.code = "already_at_target";
        out.message = "所有成员已在目标位置(幂等)";
        return out;
    }
    if (plan.verdict == RelocateVerdict::Blocked) {
        out.ok = false;
        out.status = "error";
        for (const auto& r : plan.reasons) {
            if (r.cls == RelocateVerdict::Blocked) {
                out.code = r.gate;
                out.message = r.text;
                break;
            }
        }
        return out;
    }
    const std::string job_id = job_id_for(plan.mover, plan.source, plan.target);
    out.job_id = job_id;
    if (plan.partial_group || plan.needs_confirm) out.needs_confirm = true;

    if (request.dry_run) {
        out.ok = true;
        out.status = "dry_run";
        out.code = "dry_run";
        out.message = "dry_run: 零写入; verdict=" + verdict_name(plan.verdict) +
                      " form=" + form_name(plan.form) + "; target=" + plan.target +
                      " source=" + plan.source + " overwrite=" + (plan.overwrite_requested ? "1" : "0");
        return out;
    }
    if (plan.needs_confirm && !request.confirm) {
        out.ok = false;
        out.status = "error";
        if (plan.partial_group) {
            out.code = "partial_group";
        } else if (plan.overwrite_requires_confirm) {
            out.code = "overwrite";
        } else {
            out.code = "needs_confirm";
        }
        for (const auto& r : plan.reasons) {
            if (r.cls == RelocateVerdict::Confirm) {
                out.message = r.text;
                break;
            }
        }
        if (out.message.empty()) out.message = "迁移需要显式确认";
        return out;
    }
    if (!writes_) {
        out.ok = false;
        out.status = "error";
        out.code = "port_missing";
        out.message = "WriteActionsPort 未接入";
        return out;
    }

    auto existing = state_.jobs.find(job_id);
    if (existing != state_.jobs.end() && existing->second.phase == RelocateJobPhase::Completed &&
        !request.force_rerun) {
        out.ok = true;
        out.status = "skipped";
        out.code = "already_completed";
        out.message = "同一迁移已完成(幂等去重): " + job_id;
        return out;
    }

    const double started = now();
    RelocateJob job;
    if (existing != state_.jobs.end()) job = existing->second;
    job.job_id = job_id;
    job.hashes = plan.hashes;
    job.mover = plan.mover;
    job.source = plan.source;
    job.target = plan.target;
    job.content_source = plan.content_source;
    job.content_target = plan.content_target;
    job.form = form_name(plan.form);
    job.files = plan.files;
    job.file_sizes = plan.file_sizes;
    job.overwrite = request.overwrite;
    job.attempts = (existing != state_.jobs.end() ? existing->second.attempts : 0) + 1;
    job.phase = RelocateJobPhase::Pending;
    job.rolled_back = false;
    job.save_path_updated = false;
    job.cleanup_done = false;
    job.regrouped = false;
    job.alias_paths.clear();
    job.last_error.clear();
    job.created_at = existing != state_.jobs.end() && existing->second.created_at > 0 ? existing->second.created_at : started;
    job.updated_at = started;
    state_.jobs[job_id] = job;
    commit_state();

    const int attempt = job.attempts;
    std::string move_error;
    if (!transfer_move(plan, job_id, false, false, move_error)) {
        std::string rollback_error;
        const bool rolled_back = transfer_move(plan, job_id, true, false, rollback_error);
        job.phase = RelocateJobPhase::Failed;
        job.rolled_back = rolled_back;
        job.last_error = "移动失败: " + move_error;
        if (!rolled_back && !rollback_error.empty()) job.last_error += "; 回滚失败: " + rollback_error;
        job.updated_at = now();
        state_.jobs[job_id] = job;
        RelocateHistoryEntry hist;
        hist.job_id = job_id;
        hist.hashes = plan.hashes;
        hist.source = plan.source;
        hist.target = plan.target;
        hist.form = job.form;
        hist.attempt = attempt;
        hist.status = rolled_back ? "rolled_back" : "failed";
        hist.rolled_back = rolled_back;
        hist.error = job.last_error;
        hist.created_at = started;
        hist.finished_at = job.updated_at;
        append_history(std::move(hist));
        commit_state();
        out.ok = false;
        out.status = "error";
        out.code = "move_failed";
        out.message = job.last_error;
        out.rolled_back = rolled_back;
        return out;
    }

    job.phase = RelocateJobPhase::Moving;
    job.updated_at = now();
    state_.jobs[job_id] = job;
    commit_state();

    // 别名建链: 数据已落到 dst, 在 src 侧建目录/逐文件别名指向 dst; 失败零成本回滚(删已建链接, 不搬回数据)。
    std::vector<std::string> built_links;
    std::string link_error;
    if (!build_alias_links(plan, built_links, link_error)) {
        std::string link_rollback_err;
        rollback_links(built_links, link_rollback_err);
        job.phase = RelocateJobPhase::Failed;
        job.rolled_back = false;
        job.last_error = "建链失败: " + link_error;
        if (!link_rollback_err.empty()) job.last_error += "; 回滚删链: " + link_rollback_err;
        job.updated_at = now();
        state_.jobs[job_id] = job;
        RelocateHistoryEntry hist;
        hist.job_id = job_id;
        hist.hashes = plan.hashes;
        hist.source = plan.source;
        hist.target = plan.target;
        hist.form = job.form;
        hist.attempt = attempt;
        hist.status = "failed";
        hist.rolled_back = false;
        hist.error = job.last_error;
        hist.created_at = started;
        hist.finished_at = job.updated_at;
        append_history(std::move(hist));
        commit_state();
        out.ok = false;
        out.status = "error";
        out.code = "link_failed";
        out.message = job.last_error;
        return out;
    }
    job.alias_paths = built_links;

    const auto receipt = writes_->set_location(plan.hashes, plan.target, false);
    if (!receipt.ok()) {
        std::string rollback_error;
        const bool rolled_back = transfer_move(plan, job_id, true, false, rollback_error);
        std::string link_rollback_err;
        rollback_links(built_links, link_rollback_err);
        job.alias_paths.clear();
        job.phase = RelocateJobPhase::Failed;
        job.rolled_back = rolled_back;
        job.last_error = "更新保存路径失败: " + receipt.detail;
        if (receipt.status.empty()) job.last_error = "更新保存路径失败";
        if (!rolled_back && !rollback_error.empty()) job.last_error += "; 回滚失败: " + rollback_error;
        if (!link_rollback_err.empty()) job.last_error += "; 回滚删链: " + link_rollback_err;
        job.updated_at = now();
        state_.jobs[job_id] = job;
        RelocateHistoryEntry hist;
        hist.job_id = job_id;
        hist.hashes = plan.hashes;
        hist.source = plan.source;
        hist.target = plan.target;
        hist.form = job.form;
        hist.attempt = attempt;
        hist.status = rolled_back ? "rolled_back" : "failed";
        hist.rolled_back = rolled_back;
        hist.error = job.last_error;
        hist.created_at = started;
        hist.finished_at = job.updated_at;
        append_history(std::move(hist));
        commit_state();
        out.ok = false;
        out.status = "error";
        out.code = "set_location_failed";
        out.message = job.last_error;
        out.rolled_back = rolled_back;
        return out;
    }
    job.save_path_updated = true;

    // fastresume 收尾: setLocation 成功后按成员双 hash 改写 BT_backup 下的 .fastresume。
    // 对齐 Python 口径(改写在 qB 下线窗口/收尾; C++ 无离线窗口 daemon, 此处收尾链同步记账,
    // 失败只记 job 账, 不使搬移失败)。
    retarget_fastresume(plan, job);

    const bool cleanup_ok = cleanup_empty_dirs(plan);
    job.cleanup_done = cleanup_ok;
    const std::size_t regrouped = regroup_members(plan.hashes);
    job.regrouped = regrouped > 0;
    job.phase = RelocateJobPhase::Completed;
    job.updated_at = now();
    state_.jobs[job_id] = job;

    RelocateHistoryEntry hist;
    hist.job_id = job_id;
    hist.hashes = plan.hashes;
    hist.source = plan.source;
    hist.target = plan.target;
    hist.form = job.form;
    hist.attempt = attempt;
    hist.status = "completed";
    hist.rolled_back = false;
    hist.save_path_updated = true;
    hist.cleanup_done = cleanup_ok;
    hist.created_at = started;
    hist.finished_at = job.updated_at;
    append_history(std::move(hist));
    commit_state();

    out.ok = true;
    out.status = "ok";
    out.code = "ok";
    out.job_id = job_id;
    out.cleanup_done = cleanup_ok;
    out.regrouped = regrouped > 0;
    out.regrouped_count = regrouped;
    out.message = cleanup_ok ? "" : "迁移完成但存在未清理的空目录";
    if (!cleanup_ok) out.plan.notes.push_back(out.message);
    return out;
}

RelocateOutcome RelocateModule::retry_job(const std::string& job_id, bool confirm) {
    RelocateOutcome out;
    auto it = state_.jobs.find(job_id);
    if (it == state_.jobs.end()) {
        out.ok = false;
        out.status = "error";
        out.code = "job_not_found";
        out.message = "未找到迁移作业: " + job_id;
        return out;
    }
    const RelocateJob& job = it->second;
    if (job.phase == RelocateJobPhase::Completed) {
        out.ok = false;
        out.status = "error";
        out.code = "job_not_retryable";
        out.message = "迁移作业已完成, 不可重试";
        return out;
    }
    if (job.phase == RelocateJobPhase::Pending || job.phase == RelocateJobPhase::Moving) {
        out.ok = false;
        out.status = "error";
        out.code = "job_active";
        out.message = "迁移作业正在执行中";
        return out;
    }
    RelocateRequest req;
    req.hashes = job.hashes;
    req.target = job.target;
    req.save_path = job.source;
    req.files = job.files;
    req.file_sizes = job.file_sizes;
    req.overwrite = job.overwrite;
    req.confirm = confirm;
    return execute(req);
}

RelocateOutcome RelocateModule::cancel_job(const std::string& job_id, bool confirm) {
    RelocateOutcome out;
    if (!confirm) {
        out.ok = false;
        out.status = "error";
        out.code = "needs_confirm";
        out.message = "取消迁移作业需要显式确认";
        return out;
    }
    auto it = state_.jobs.find(job_id);
    if (it == state_.jobs.end()) {
        out.ok = false;
        out.status = "error";
        out.code = "job_not_found";
        out.message = "未找到迁移作业: " + job_id;
        return out;
    }
    RelocateJob& job = it->second;
    // 终态守卫: Completed/Failed 与 Python DONE/FAILED/CANCELLED 口径一致, 终态作业不可再撤销。
    if (job.phase == RelocateJobPhase::Completed || job.phase == RelocateJobPhase::Failed) {
        out.ok = false;
        out.status = "error";
        out.code = "job_not_retryable";
        out.message = job.phase == RelocateJobPhase::Failed ? "迁移作业已失败, 不可取消" : "迁移作业已完成, 不可取消";
        return out;
    }
    if (job.phase == RelocateJobPhase::Cancelled) {
        out.ok = true;
        out.status = "skipped";
        out.code = "already_cancelled";
        out.message = "迁移作业已取消";
        return out;
    }
    const double ts = now();
    job.phase = RelocateJobPhase::Cancelled;
    job.last_error = "cancelled";
    job.updated_at = ts;
    RelocateHistoryEntry hist;
    hist.job_id = job.job_id;
    hist.hashes = job.hashes;
    hist.source = job.source;
    hist.target = job.target;
    hist.form = job.form;
    hist.attempt = job.attempts;
    hist.status = "cancelled";
    hist.rolled_back = job.rolled_back;
    hist.save_path_updated = job.save_path_updated;
    hist.cleanup_done = job.cleanup_done;
    hist.error = "cancelled";
    hist.created_at = job.created_at;
    hist.finished_at = ts;
    append_history(std::move(hist));
    commit_state();
    out.ok = true;
    out.status = "ok";
    out.code = "cancelled";
    out.job_id = job_id;
    out.message = "迁移作业已取消";
    return out;
}

void RelocateModule::clear_history() {
    state_.history.clear();
    commit_state();
}

std::vector<RelocateHistoryEntry> RelocateModule::history(std::size_t limit) const {
    if (limit == 0 || state_.history.size() <= limit) return state_.history;
    return std::vector<RelocateHistoryEntry>(state_.history.end() - static_cast<std::ptrdiff_t>(limit),
                                             state_.history.end());
}

std::vector<RelocateJob> RelocateModule::active_jobs() const {
    std::vector<RelocateJob> out;
    for (const auto& [id, job] : state_.jobs) {
        if (job.phase == RelocateJobPhase::Pending || job.phase == RelocateJobPhase::Moving) {
            out.push_back(job);
        }
    }
    return out;
}

std::size_t RelocateModule::finalize_pending() {
    if (!config().enabled || dry_run_) return 0;
    const double deadline = std::max(0.0, config().move_stall_timeout);
    // 采样节流: 非 moving 成员 5s 一拍; moving 成员放宽 30s(在途下载不频繁重扫目录)。
    constexpr double kSampleIntervalSec = 5.0;
    constexpr double kSampleIntervalMovingSec = 30.0;
    const double t = now();
    std::size_t advanced = 0;
    for (auto& [id, job] : state_.jobs) {
        if (job.phase != RelocateJobPhase::Pending && job.phase != RelocateJobPhase::Moving) continue;

        // 判据对齐 Python: dst 体积不增 且 qB 非 moving 连续 move_stall_timeout 才判失败; 任一条件不满足保守留活。
        // 1) moving 豁免: 任一成员仍在 moving/allocating => 在途, 清停滞基线继续等。
        bool any_moving = false;
        for (const auto& h : job.hashes) {
            const auto rep = torrents_ ? torrents_->find(h) : nullptr;
            if (rep && state_moving(rep->state)) { any_moving = true; break; }
        }
        if (any_moving) {
            size_samples_.erase(id);
            continue;
        }

        // 2) dst 体积采样: 端口不可采样(legacy fake / IO 失败) => 不杀, 保守留活。
        const auto sample = sample_dst_size(job.target);
        if (!sample) continue;

        const auto prev = size_samples_.find(id);
        const double interval = any_moving ? kSampleIntervalMovingSec : kSampleIntervalSec;
        if (prev != size_samples_.end() && t - prev->second.first < interval) {
            continue;  // 节流: 距上次采样不足间隔, 本拍跳过重扫, 不动基线。
        }
        if (prev == size_samples_.end()) {
            size_samples_[id] = {t, *sample};  // 首拍以当前时刻建基线, 不判终态。
            continue;
        }
        if (*sample > prev->second.second) {
            prev->second = {t, *sample};  // 体积增长 => 在途, 基线重置。
            continue;
        }
        // 3) 体积不增 + 非 moving, 累计停滞超窗才 Failed。
        if (t - prev->second.first <= deadline) continue;

        size_samples_.erase(id);
        // 对齐其它失败路径: 回滚已建别名链接, 清别名账与回滚标记(本路径未执行数据回滚)。
        std::string rb_err;
        rollback_links(job.alias_paths, rb_err);
        job.alias_paths.clear();
        job.rolled_back = false;
        job.phase = RelocateJobPhase::Failed;
        job.last_error = "迁移停滞超过收尾窗口(dst 体积无增长且 qB 非 moving), 自动收尾为失败";
        if (!rb_err.empty()) job.last_error += "; 回滚删链: " + rb_err;
        job.updated_at = t;
        RelocateHistoryEntry hist;
        hist.job_id = job.job_id;
        hist.hashes = job.hashes;
        hist.source = job.source;
        hist.target = job.target;
        hist.form = job.form;
        hist.attempt = job.attempts;
        hist.status = "failed";
        hist.rolled_back = job.rolled_back;
        hist.save_path_updated = job.save_path_updated;
        hist.cleanup_done = job.cleanup_done;
        hist.error = job.last_error;
        hist.created_at = job.created_at;
        hist.finished_at = t;
        append_history(std::move(hist));
        ++advanced;
    }
    if (advanced > 0) commit_state();
    return advanced;
}

std::optional<RelocateJob> RelocateModule::job_for_hash(const std::string& hash) const {
    if (hash.empty()) return std::nullopt;
    for (const auto& [id, job] : state_.jobs) {
        if (std::find(job.hashes.begin(), job.hashes.end(), hash) != job.hashes.end()) {
            return job;
        }
    }
    return std::nullopt;
}

std::optional<bool> RelocateModule::foreign_files_match(const RelocateJob& job,
                                                        const contracts::Torrent& torrent) const {
    if (!qb_) return std::nullopt;
    // 账面清单恒需带大小(对齐 Python _plan_files): 缺 file_sizes 即不可判定, 不以文件名清单
    // 回退、不把大小记 -1 跳校验(评审 minor: 不误判一致)。
    if (job.file_sizes.empty()) return std::nullopt;
    std::map<std::string, std::int64_t> want;
    for (const auto& [name, sz] : job.file_sizes) want[normalize_path(name, false)] = sz;
    if (want.empty()) return std::nullopt;

    // 记录级惰性文件表缓存(对齐 Python TorrentRecord.files): 同种子重复时机零 qB 请求;
    // 拉取失败 / 读空不记负缓存, 下次时机兜底重扫。
    std::map<std::string, std::int64_t> got;
    if (const auto cache_it = foreign_file_cache_.find(torrent.id);
        cache_it != foreign_file_cache_.end()) {
        got = cache_it->second;
    } else {
        std::vector<contracts::TorrentFile> remote;
        try {
            remote = qb_->torrents_files(torrent.id);
        } catch (...) {
            return std::nullopt;  // qB 文件表拉取失败 -> 时机兜底重扫
        }
        if (remote.empty()) return std::nullopt;  // 种子文件表读空而账面非空 -> 不误判不一致
        for (const auto& f : remote) got[normalize_path(f.name, false)] = f.size;
        foreign_file_cache_.emplace(torrent.id, got);
    }
    if (got.size() != want.size()) return false;
    for (const auto& [name, sz] : want) {
        const auto it = got.find(name);
        if (it == got.end()) return false;
        if (it->second != sz) return false;  // got==want 含大小全等(Python D4 口径)
    }
    return true;
}

std::optional<ForeignHit> RelocateModule::classify_foreign(const contracts::Torrent& torrent) const {
    if (torrent.save_path.empty()) return std::nullopt;
    // 场景 A: 活跃(非终态) job 旧根; 建链锚 + 归一后恰等(对齐 Python :268)。
    for (const auto& [jid, job] : state_.jobs) {
        if (job.phase != RelocateJobPhase::Pending && job.phase != RelocateJobPhase::Moving) continue;
        if (!job_linked(job)) continue;
        if (paths_equal(job.source, torrent.save_path)) return ForeignHit{&job, "A", job.source};
    }
    // 场景 B: 终态边只由 Completed(done) 且 target 非空 + 建链 job 产出(对齐 Python :380);
    // Failed/Cancelled 不产边直接 skip。
    for (const auto& [jid, job] : state_.jobs) {
        if (job.phase != RelocateJobPhase::Completed) continue;
        if (job.target.empty()) continue;
        if (!job_linked(job)) continue;
        if (paths_equal(job.source, torrent.save_path)) return ForeignHit{&job, "B", job.source};
    }
    return std::nullopt;
}

std::set<std::string> RelocateModule::known_member_hashes() const {
    std::set<std::string> out;
    for (const auto& [jid, job] : state_.jobs) {
        for (const auto& h : job.hashes) if (!h.empty()) out.insert(h);
    }
    // C++ RelocateJob 无 resume_hashes / plan.extra_members / deferred 字段, 对应并集面后置。
    return out;
}

std::size_t RelocateModule::scan_foreign() {
    const bool active = config().enabled && config().foreign_torrent;
    // 闸口翻转观测(对齐 Python _foreign_seen_active / _foreign_need_first_scan): 激活边沿置待扫,
    // 关->开不漏首轮; 闸门关时只做内存记账早退。
    if (!foreign_seen_active_ && active) foreign_need_first_scan_ = true;
    foreign_seen_active_ = active;
    if (!active || dry_run_ || !torrents_) return 0;
    const auto snap = torrents_->snapshot();
    if (!snap) return 0;

    std::set<std::string> live_hashes;
    std::set<std::string> live_ids;
    for (const auto& ref : snap->rows()) {
        const std::string h = !ref->hash_v1.empty() ? ref->hash_v1 : ref->hash_v2;
        if (!h.empty()) live_hashes.insert(h);
        live_ids.insert(ref->id);
    }

    // 时机观测: 时机 1(启动/闸口激活首轮, 基线快照在位才扫); 时机 3(job arm 进窗, 新非终态
    // job 入窗 => 全量兜底)。时机 2(翻闸)由 active 边沿覆盖; 时机 4(qB 重连)在 C++ 读模型
    // 无 sync_epoch 事件源, 本片不可观测, 后置。
    bool full_scan = foreign_need_first_scan_;
    foreign_need_first_scan_ = false;
    // 时机 3(job arm 进窗)。口径偏差: Python FINALIZE_WINDOW_PHASES=armed/rewritten, C++ 相位模型
    // 无这两态, 现以非终态集合 {Pending,Moving} 等价近似; 待 C++ 相位模型补齐 armed/rewritten 后
    // 再对齐(依据: 收尾窗成员即尚未收官的在途 job, 与非终态集合同外延)。
    std::set<std::string> window;
    for (const auto& [jid, job] : state_.jobs) {
        if (job.phase == RelocateJobPhase::Pending || job.phase == RelocateJobPhase::Moving)
            window.insert(jid);
    }
    if (!foreign_window_.empty() &&
        !std::includes(foreign_window_.begin(), foreign_window_.end(), window.begin(), window.end())) {
        full_scan = true;
    }
    foreign_window_ = window;

    // 全量兜底扫: 纯路径判定入候选池(零 qB 请求); 已在账 / 已知成员不入池。
    if (full_scan) {
        const std::set<std::string> members = known_member_hashes();
        for (const auto& h : live_hashes) {
            if (state_.foreign_notified.count(h) || members.count(h)) continue;
            if (std::find(foreign_pending_.begin(), foreign_pending_.end(), h) == foreign_pending_.end())
                foreign_pending_.push_back(h);
            // 超上限丢最老(队首); 漏消费边界由下次时机全量扫自愈。
            while (foreign_pending_.size() > kForeignPendingMax) foreign_pending_.pop_front();
        }
    }

    const std::set<std::string> members = known_member_hashes();
    std::size_t budget = kForeignTickBudget;
    std::size_t recorded = 0;
    for (auto it = foreign_pending_.begin(); it != foreign_pending_.end(); ) {
        if (budget == 0) break;  // 预算尽: 余量按 FIFO 序留池下拍续。
        const std::string h = *it;
        it = foreign_pending_.erase(it);  // 处理成功 / 不可判定均出队; 异常留池面本片无异常源。
        if (!live_hashes.count(h)) continue;  // 排队期间消失: 出队。
        const contracts::Torrent* t = nullptr;
        for (const auto& ref : snap->rows()) {
            const std::string th = !ref->hash_v1.empty() ? ref->hash_v1 : ref->hash_v2;
            if (th == h) { t = &*ref; break; }
        }
        if (!t) continue;
        if (members.count(h) || state_.foreign_notified.count(h)) continue;
        const auto hit = classify_foreign(*t);
        if (!hit) continue;
        --budget;  // 预算只定界真文件表比对(qB files API); 纯路径判定不出预算。
        const auto match = foreign_files_match(*hit->job, *t);
        if (!match) continue;  // 不可判定不记账, 重试靠时机兜底扫。
        ForeignNotifiedEntry entry;
        entry.root = normalize_path(hit->old_root, false);
        entry.kind = *match ? hit->kind : "mismatch";
        entry.job_id = hit->job->job_id;
        entry.phase = phase_name(hit->job->phase);
        entry.location = hit->job->target;
        entry.first_seen = now();
        state_.foreign_notified[h] = std::move(entry);
        ++recorded;
    }

    // 清理分流(对齐 Python): 种子消失 => 摘任意 kind; A/mismatch 的 job 不在账或已终态 => 摘;
    // kind=B 一律保留到种子消失(_foreign_cleanup_stale_notified / _cleanup_job_terminal)。
    std::vector<std::string> stale;
    for (const auto& [h, entry] : state_.foreign_notified) {
        if (!live_hashes.count(h)) { stale.push_back(h); continue; }
        if (entry.kind == "B") continue;
        const auto jit = state_.jobs.find(entry.job_id);
        if (jit == state_.jobs.end() ||
            (jit->second.phase != RelocateJobPhase::Pending && jit->second.phase != RelocateJobPhase::Moving)) {
            stale.push_back(h);
        }
    }
    for (const auto& h : stale) state_.foreign_notified.erase(h);
    // 种子离开快照: 同步清记录级缓存条目(防删除后重加且清单变更复用陈旧缓存误记 A/B)。
    for (auto cit = foreign_file_cache_.begin(); cit != foreign_file_cache_.end(); ) {
        if (!live_ids.count(cit->first)) cit = foreign_file_cache_.erase(cit);
        else ++cit;
    }

    if (recorded > 0 || !stale.empty()) commit_state();
    return recorded;
}

std::vector<ForeignNotifiedEntry> RelocateModule::foreign_notified_view() const {
    std::vector<ForeignNotifiedEntry> out;
    out.reserve(state_.foreign_notified.size());
    for (const auto& [h, e] : state_.foreign_notified) out.push_back(e);
    return out;
}

std::optional<ForeignNotifiedEntry> RelocateModule::foreign_entry(const std::string& hash) const {
    const auto it = state_.foreign_notified.find(hash);
    if (it == state_.foreign_notified.end()) return std::nullopt;
    return it->second;
}

std::vector<std::string> RelocateModule::expand_delete_hashes(const std::vector<std::string>& requested,
                                                             bool delete_files) {
    std::vector<std::string> out;
    std::set<std::string> seen;
    for (const auto& h : requested) {
        if (!h.empty() && seen.insert(h).second) out.push_back(h);
    }
    // anchor 补删仅在带文件删(delete_files=true)时进行(对齐 Python torrents_delete:241);
    // 不带文件删保持原请求集, 零追加。
    if (!delete_files) return out;
    for (const auto& [id, job] : state_.jobs) {
        if (job.phase != RelocateJobPhase::Pending && job.phase != RelocateJobPhase::Moving) continue;
        bool touches = false;
        for (const auto& h : out) {
            if (std::find(job.hashes.begin(), job.hashes.end(), h) != job.hashes.end()) {
                touches = true;
                break;
            }
        }
        if (!touches) continue;
        // 仅追加该 job 的 mover(非空、未入集、仍在册); 同 job 其它成员不随删除集下发。
        const std::string& mover = job.mover;
        if (mover.empty() || seen.count(mover)) continue;
        if (!torrents_ || !torrents_->find(mover)) continue;
        seen.insert(mover);
        out.push_back(mover);
    }
    return out;
}

// ---------------------------------------------------------------- RelocatePort

contracts::RuleActionOutcome RelocateModule::run_action(const contracts::RuleActionRequest& request) {
    contracts::RuleActionOutcome out;
    if (request.action == "relocate_clear_history") {
        if (!config().enabled) return out;
        clear_history();
        out.status = contracts::RuleActionStatus::Ok;
        out.message = "迁移历史已清空";
        return out;
    }
    if (request.action == "relocate_cancel") {
        if (!config().enabled) return out;
        std::string job_id = request.params.contains("job_id") ? request.params.at("job_id") : request.scalar;
        bool confirm = false;
        if (request.params.contains("confirm")) confirm = parse_flag(request.params.at("confirm"));
        const auto result = cancel_job(job_id, confirm);
        out.status = result.ok ? contracts::RuleActionStatus::Ok : contracts::RuleActionStatus::Failed;
        out.message = result.message;
        return out;
    }
    if (request.action != "move_to" && request.action != "relocate_execute") return out;
    if (!config().enabled) return out;  // Unsupported -> rules keeps legacy WriteActions fallback
    if (request.hash.empty()) {
        out.status = contracts::RuleActionStatus::Failed;
        out.message = "move_to 缺少种子 hash";
        return out;
    }
    RelocateRequest req;
    req.hashes = {request.hash};
    req.target = request.scalar;
    req.dry_run = request.dry_run;
    if (request.params.contains("target")) req.target = request.params.at("target");
    if (request.params.contains("save_path")) req.save_path = request.params.at("save_path");
    bool confirm = false;
    bool armed = false;
    if (request.params.contains("confirm")) confirm = parse_flag(request.params.at("confirm"));
    if (request.params.contains("relocate_armed")) armed = parse_flag(request.params.at("relocate_armed"));
    // Both keys are authorization aliases; OR keeps an earlier grant from being revoked by
    // a later false alias (confirm=true + relocate_armed=false still counts as confirmed).
    req.confirm = confirm || armed;
    if (request.params.contains("overwrite")) req.overwrite = parse_flag(request.params.at("overwrite"));
    const auto result = execute(req);
    if (result.ok) {
        out.status = contracts::RuleActionStatus::Ok;
        out.message = result.message;
        return out;
    }
    if (result.status == "skipped") {
        out.status = contracts::RuleActionStatus::Skipped;
        out.message = result.message;
        return out;
    }
    out.status = contracts::RuleActionStatus::Failed;
    out.message = result.message.empty() ? result.code : result.message;
    return out;
}

namespace {

Json str_array(const std::vector<std::string>& items) {
    Json arr = Json::array();
    for (const auto& s : items) arr.push_back(s);
    return arr;
}

RelocateJobPhase phase_from_name(const std::string& name) {
    if (name == "moving") return RelocateJobPhase::Moving;
    if (name == "completed") return RelocateJobPhase::Completed;
    if (name == "failed") return RelocateJobPhase::Failed;
    if (name == "cancelled") return RelocateJobPhase::Cancelled;
    return RelocateJobPhase::Pending;
}

std::string phase_label(RelocateJobPhase phase) {
    switch (phase) {
        case RelocateJobPhase::Pending: return "pending";
        case RelocateJobPhase::Moving: return "moving";
        case RelocateJobPhase::Completed: return "completed";
        case RelocateJobPhase::Failed: return "failed";
        case RelocateJobPhase::Cancelled: return "cancelled";
    }
    return "unknown";
}

std::vector<std::string> str_array(const Json& v) {
    std::vector<std::string> out;
    if (!v.is_array()) return out;
    for (const auto& item : v) if (item.is_string()) out.push_back(item.get<std::string>());
    return out;
}

// 逐型守卫: 坏类型(手改/旧版 ledger)回落默认, 不抛 nlohmann type_error 冒泡到启动恢复。
std::string str_field(const Json& v, const char* key, const std::string& def = "") {
    if (v.contains(key) && v.at(key).is_string()) return v.at(key).get<std::string>();
    return def;
}
int int_field(const Json& v, const char* key, int def = 0) {
    if (v.contains(key) && v.at(key).is_number_integer()) return v.at(key).get<int>();
    return def;
}
double num_field(const Json& v, const char* key, double def = 0.0) {
    if (v.contains(key) && v.at(key).is_number()) return v.at(key).get<double>();
    return def;
}
bool bool_field(const Json& v, const char* key, bool def = false) {
    if (v.contains(key) && v.at(key).is_boolean()) return v.at(key).get<bool>();
    return def;
}

}  // namespace

std::string serialize_relocate_state(const RelocateState& state) {
    Json jobs = Json::object();
    for (const auto& [id, job] : state.jobs) {
        Json item;
        item["job_id"] = job.job_id;
        item["hashes"] = str_array(job.hashes);
        item["mover"] = job.mover;
        item["source"] = job.source;
        item["target"] = job.target;
        item["content_source"] = job.content_source;
        item["content_target"] = job.content_target;
        item["form"] = job.form;
        item["files"] = str_array(job.files);
        Json sizes = Json::object();
        for (const auto& [f, sz] : job.file_sizes) sizes[f] = sz;
        item["file_sizes"] = std::move(sizes);
        item["overwrite"] = job.overwrite;
        item["phase"] = phase_label(job.phase);
        item["attempts"] = job.attempts;
        item["rolled_back"] = job.rolled_back;
        item["save_path_updated"] = job.save_path_updated;
        item["cleanup_done"] = job.cleanup_done;
        item["regrouped"] = job.regrouped;
        item["alias_paths"] = str_array(job.alias_paths);
        item["fastresume"] = job.fastresume;
        item["last_error"] = job.last_error;
        item["created_at"] = job.created_at;
        item["updated_at"] = job.updated_at;
        jobs[id] = std::move(item);
    }
    Json history = Json::array();
    for (const auto& e : state.history) {
        Json item;
        item["job_id"] = e.job_id;
        item["hashes"] = str_array(e.hashes);
        item["source"] = e.source;
        item["target"] = e.target;
        item["form"] = e.form;
        item["attempt"] = e.attempt;
        item["status"] = e.status;
        item["rolled_back"] = e.rolled_back;
        item["save_path_updated"] = e.save_path_updated;
        item["cleanup_done"] = e.cleanup_done;
        item["error"] = e.error;
        item["created_at"] = e.created_at;
        item["finished_at"] = e.finished_at;
        history.push_back(std::move(item));
    }
    Json foreign = Json::object();
    for (const auto& [h, e] : state.foreign_notified) {
        Json item;
        item["root"] = e.root;
        item["kind"] = e.kind;
        item["job_id"] = e.job_id;
        item["phase"] = e.phase;
        item["location"] = e.location;
        item["first_seen"] = e.first_seen;
        foreign[h] = std::move(item);
    }
    Json root{{"version", 1}, {"jobs", std::move(jobs)}, {"history", std::move(history)},
              {"foreign", std::move(foreign)}};
    return root.dump();
}

RelocateState parse_relocate_state(const std::string& json_text) {
    RelocateState state;
    Json root = Json::object();
    if (!json_text.empty()) {
        try {
            root = Json::parse(json_text);
        } catch (const Json::exception&) {
            return state;  // 损坏状态回退空态, 不阻断启动(对齐其它模块容错)。
        }
    }
    if (!root.is_object()) return state;

    if (root.contains("jobs") && root.at("jobs").is_object()) {
        for (const auto& [id, v] : root.at("jobs").items()) {
            if (!v.is_object()) continue;
            RelocateJob job;
            job.job_id = str_field(v, "job_id", id);
            if (v.contains("hashes")) job.hashes = str_array(v.at("hashes"));
            job.mover = str_field(v, "mover");
            job.source = str_field(v, "source");
            job.target = str_field(v, "target");
            job.content_source = str_field(v, "content_source");
            job.content_target = str_field(v, "content_target");
            job.form = str_field(v, "form");
            if (v.contains("files")) job.files = str_array(v.at("files"));
            if (v.contains("file_sizes") && v.at("file_sizes").is_object()) {
                for (const auto& [f, sz] : v.at("file_sizes").items()) {
                    if (sz.is_number_integer()) job.file_sizes[f] = sz.get<std::int64_t>();
                }
            }
            job.overwrite = bool_field(v, "overwrite");
            job.phase = phase_from_name(str_field(v, "phase", "pending"));
            job.attempts = int_field(v, "attempts");
            job.rolled_back = bool_field(v, "rolled_back");
            job.save_path_updated = bool_field(v, "save_path_updated");
            job.cleanup_done = bool_field(v, "cleanup_done");
            job.regrouped = bool_field(v, "regrouped");
            if (v.contains("alias_paths")) job.alias_paths = str_array(v.at("alias_paths"));
            job.fastresume = str_field(v, "fastresume");
            job.last_error = str_field(v, "last_error");
            job.created_at = num_field(v, "created_at");
            job.updated_at = num_field(v, "updated_at");
            state.jobs[id] = std::move(job);
        }
    }
    if (root.contains("history") && root.at("history").is_array()) {
        for (const auto& v : root.at("history")) {
            if (!v.is_object()) continue;
            RelocateHistoryEntry e;
            e.job_id = str_field(v, "job_id");
            if (v.contains("hashes")) e.hashes = str_array(v.at("hashes"));
            e.source = str_field(v, "source");
            e.target = str_field(v, "target");
            e.form = str_field(v, "form");
            e.attempt = int_field(v, "attempt");
            e.status = str_field(v, "status");
            e.rolled_back = bool_field(v, "rolled_back");
            e.save_path_updated = bool_field(v, "save_path_updated");
            e.cleanup_done = bool_field(v, "cleanup_done");
            e.error = str_field(v, "error");
            e.created_at = num_field(v, "created_at");
            e.finished_at = num_field(v, "finished_at");
            state.history.push_back(std::move(e));
        }
    }
    if (root.contains("foreign") && root.at("foreign").is_object()) {
        for (const auto& [id, v] : root.at("foreign").items()) {
            if (!v.is_object()) continue;
            ForeignNotifiedEntry e;
            e.root = str_field(v, "root");
            e.kind = str_field(v, "kind");
            e.job_id = str_field(v, "job_id");
            e.phase = str_field(v, "phase");
            e.location = str_field(v, "location");
            e.first_seen = num_field(v, "first_seen");
            state.foreign_notified[id] = std::move(e);
        }
    }
    return state;
}

}  // namespace auto_qb::relocate