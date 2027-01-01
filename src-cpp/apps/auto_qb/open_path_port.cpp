#include "open_path_port.hpp"

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <system_error>

#ifdef _WIN32
#include <windows.h>
#else
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#include <sys/utsname.h>
#endif

namespace fs = std::filesystem;

namespace auto_qb::app {

namespace {

#ifdef _WIN32
std::wstring to_wide(const std::string& utf8) {
    const int len = MultiByteToWideChar(CP_UTF8, 0, utf8.c_str(), -1, nullptr, 0);
    if (len <= 0) return {};
    std::wstring out(static_cast<std::size_t>(len), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, utf8.c_str(), -1, out.data(), len);
    if (!out.empty() && out.back() == L'\0') out.pop_back();
    return out;
}
#endif

#ifndef _WIN32
// 在 PATH 内按 X_OK 查找可执行名; 命中返回绝对路径, 否则空串。
std::string find_in_path(const std::string& name) {
    const char* path_env = ::getenv("PATH");
    if (!path_env || !*path_env) return {};
    std::string rest(path_env);
    while (!rest.empty()) {
        const auto sep = rest.find(':');
        const std::string dir = sep == std::string::npos ? rest : rest.substr(0, sep);
        if (sep != std::string::npos) rest = rest.substr(sep + 1);
        else rest.clear();
        if (dir.empty()) continue;
        const fs::path candidate = fs::path(dir) / name;
        if (::access(candidate.string().c_str(), X_OK) == 0) return candidate.string();
    }
    return {};
}

bool is_macos() {
    struct utsname u;
    return ::uname(&u) == 0 && std::strcmp(u.sysname, "Darwin") == 0;
}

const char* posix_opener_name() { return is_macos() ? "open" : "xdg-open"; }

OpenPathAttempt posix_real_open(const std::string& path, bool /*select*/) {
    const char* bin = posix_opener_name();
    if (find_in_path(bin).empty()) {
        return {false, "未找到系统打开器(" + std::string(bin) + "), 无法打开目标", -1};
    }
    pid_t pid = ::fork();
    if (pid < 0) return {false, std::string("fork 失败: ") + std::strerror(errno), -1};
    if (pid == 0) {
        // 子进程: 固定可执行名 + 单参数路径, 不经 shell; 失败直接退出。
        const char* argv[] = {bin, path.c_str(), nullptr};
        ::execvp(bin, const_cast<char* const*>(argv));
        ::_exit(127);
    }
    // 父进程不等待子进程(对齐 Python Popen 不阻塞); 子进程记入 children_, drain 回收。
    return {true, "", static_cast<int>(pid)};
}
#endif

OpenPathAttempt real_open(const std::string& path, bool select) {
#ifdef _WIN32
    const std::wstring wide = to_wide(path);
    if (wide.empty()) return {false, "路径编码无法转换为 Unicode"};
    // select=true 的"父目录高亮选中"属 Shell PIDL 语义(对齐 Python _win_shell_open);
    // C++ 本片用 ShellExecuteW open 默认动作打开条目本身, 选中交互列为边界。
    HINSTANCE handle = ShellExecuteW(
        nullptr, L"open", wide.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
    const auto code = reinterpret_cast<std::intptr_t>(handle);
    if (code > 32) return {true, ""};
    return {false, "ShellExecuteW 失败(code=" + std::to_string(code) + ")"};
#else
    return posix_real_open(path, select);
#endif
}

bool detect_capable() {
#ifdef _WIN32
    return true;
#else
    return !find_in_path(posix_opener_name()).empty();
#endif
}

std::string trim_copy(const std::string& s) {
    const auto first = std::find_if_not(s.begin(), s.end(), [](unsigned char c) {
        return std::isspace(c);
    });
    if (first == s.end()) return {};
    const auto last = std::find_if_not(s.rbegin(), s.rend(), [](unsigned char c) {
        return std::isspace(c);
    }).base();
    return std::string(first, last);
}

}  // namespace

LocalOpenPathPort::LocalOpenPathPort(
    std::optional<bool> force_capable,
    std::function<OpenPathAttempt(const std::string&, bool)> opener)
    : force_capable_(force_capable),
      opener_(std::move(opener)),
      capable_(force_capable.value_or(detect_capable())) {}

bool LocalOpenPathPort::can_open_path() const { return capable_; }

contracts::WebJson LocalOpenPathPort::enqueue_open(const std::string& path, bool select) {
    const std::string target = trim_copy(path);
    const std::string id = "open-" + std::to_string(next_id_.fetch_add(1));

    auto store = [&](const contracts::WebJson& result, const std::string& error) {
        std::lock_guard<std::mutex> lk(mu_);
        terminal_[id] = Terminal{result, error};
    };

    if (target.empty()) {
        const contracts::WebJson result = {{"ok", false}, {"error", "路径为空, 无法打开"}};
        store(result, "路径为空, 无法打开");
        return contracts::WebJson{{"queued", true}, {"cmd_id", id}, {"result", result}, {"error", "路径为空, 无法打开"}};
    }
    std::error_code ec;
    const fs::path fs_path(target);
    if (!fs::exists(fs_path, ec)) {
        const std::string msg = "目标不存在或不可访问: " + target;
        const contracts::WebJson result = {{"ok", false}, {"error", msg}};
        store(result, msg);
        return contracts::WebJson{{"queued", true}, {"cmd_id", id}, {"result", result}, {"error", msg}};
    }
    if (!fs::is_regular_file(fs_path, ec) && !fs::is_directory(fs_path, ec)) {
        const std::string msg = "目标既不是文件也不是目录: " + target;
        const contracts::WebJson result = {{"ok", false}, {"error", msg}};
        store(result, msg);
        return contracts::WebJson{{"queued", true}, {"cmd_id", id}, {"result", result}, {"error", msg}};
    }

    const OpenPathAttempt attempt = opener_ ? opener_(target, select) : real_open(target, select);
    contracts::WebJson result;
    std::string error;
    if (attempt.ok) {
        result = {{"ok", true}, {"truth", {{"opened", target}, {"select", select}}}};
    } else {
        error = attempt.detail.empty() ? "打开目标文件夹失败" : attempt.detail;
        result = {{"ok", false}, {"error", error}};
    }
#ifndef _WIN32
    if (attempt.child_pid >= 0) {
        std::lock_guard<std::mutex> lk(mu_);
        children_.insert(attempt.child_pid);
    }
#endif
    store(result, error);
    return contracts::WebJson{{"queued", true}, {"cmd_id", id}, {"result", result}, {"error", error}};
}

#ifndef _WIN32
void LocalOpenPathPort::reap_children() {
    std::lock_guard<std::mutex> lk(mu_);
    for (auto it = children_.begin(); it != children_.end();) {
        int status = 0;
        const pid_t rc = ::waitpid(*it, &status, WNOHANG);
        if (rc == *it || rc < 0) it = children_.erase(it);
        else ++it;
    }
}
#endif

void LocalOpenPathPort::drain_open_results(
    const std::function<void(const std::string& cmd_id, const contracts::WebJson& result, const std::string& error)>& sink) {
#ifndef _WIN32
    reap_children();
#endif
    if (!sink) return;
    std::lock_guard<std::mutex> lk(mu_);
    for (const auto& [id, entry] : terminal_) sink(id, entry.result, entry.error);
    terminal_.clear();
}

}  // namespace auto_qb::app
