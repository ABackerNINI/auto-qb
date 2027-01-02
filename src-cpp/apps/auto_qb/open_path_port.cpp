#include "open_path_port.hpp"

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <system_error>
#include <tuple>
#include <vector>

#ifdef _WIN32
#include <windows.h>
#include <shlobj.h>
#include <shobjidl.h>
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
constexpr long kRpcEChangedMode = 0x80010106L;
constexpr std::size_t kWinMaxPath = 260;

std::wstring to_wide(const std::string& utf8) {
    const int len = MultiByteToWideChar(CP_UTF8, 0, utf8.c_str(), -1, nullptr, 0);
    if (len <= 0) return {};
    std::wstring out(static_cast<std::size_t>(len), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, utf8.c_str(), -1, out.data(), len);
    if (!out.empty() && out.back() == L'\0') out.pop_back();
    return out;
}

// PIDL 路线只认反斜杠, 且 \\\\?\\ 前缀与 PIDL 互斥(对齐 Python _win_shell_with_pidl)。
std::wstring pidl_target(const std::wstring& wide) {
    std::wstring t = wide;
    for (auto& ch : t) if (ch == L'/') ch = L'\\';
    const std::wstring prefix = L"\\\\?\\";
    if (t.size() >= prefix.size() && t.compare(0, prefix.size(), prefix) == 0) t.erase(0, prefix.size());
    return t;
}

// explorer /select,<path> 参数拼装(ShellExecuteW 自行处理宽字符/空格, 不需手工引号)。
std::wstring explorer_select_param(const std::wstring& wide) {
    return L"/select," + wide;
}

// 字符串兜底路径归一(对齐 Python _win_string_open): 剥 \\\\?\\ 前缀, 反斜杠归一;
// 长度 ≥ MAX_PATH 时逐级上溯到祖先, 直到宽字符长度 < 260 —— 否则 explorer /select
// 会静默打开"桌面"(误导性失败)。
std::wstring shell_fallback_candidate(const std::wstring& wide) {
    std::wstring t = wide;
    for (auto& ch : t) if (ch == L'/') ch = L'\\';
    const std::wstring prefix = L"\\\\?\\";
    if (t.size() >= prefix.size() && t.compare(0, prefix.size(), prefix) == 0) t.erase(0, prefix.size());
    while (t.size() >= kWinMaxPath) {
        const auto pos = t.find_last_of(L'\\');
        if (pos == std::wstring::npos || pos == 0) break;
        t.erase(pos);
    }
    return t;
}

// Shell PIDL: 在父目录中定位选中该条目。COM 初始化配对严格对齐 Python:
// S_OK/S_FALSE 配对 CoUninitialize; RPC_E_CHANGED_MODE 表示已被别处以 MTA 初始化,
// 不配对卸载; 未初始化成功时绝不调 SHParse。返回 false = 本路线不可用, 调用方降级。
bool win_pidl_reveal(const std::wstring& wide) {
    const std::wstring target = pidl_target(wide);
    HRESULT hr = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    if (FAILED(hr) && hr != kRpcEChangedMode) return false;
    LPITEMIDLIST pidl = nullptr;
    bool ok = false;
    try {
        SFGAOF sfgao = 0;
        if (SHParseDisplayName(target.c_str(), nullptr, &pidl, 0, &sfgao) != S_OK) {
            return false;
        }
        ok = SHOpenFolderAndSelectItems(pidl, 0, nullptr, 0) == S_OK;
    } catch (...) {
        ok = false;
    }
    if (pidl) ILFree(pidl);
    if (hr == S_OK || hr == S_FALSE) CoUninitialize();
    return ok;
}

// PIDL 不可用时的字符串兜底: explorer.exe /select,<上溯后的候选路径>; explorer 收到
// 请求后常转发已运行实例并立即退出, 不按其存活/退出码判成功(对齐 Python _win_string_open)。
bool win_explorer_select(const std::wstring& wide) {
    const std::wstring candidate = shell_fallback_candidate(wide);
    const std::wstring params = explorer_select_param(candidate);
    HINSTANCE handle = ShellExecuteW(nullptr, L"open", L"explorer.exe", params.c_str(),
                                    nullptr, SW_SHOWNORMAL);
    return reinterpret_cast<std::intptr_t>(handle) > 32;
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

OpenPathAttempt posix_real_open(const std::string& path, bool select) {
    const char* bin = posix_opener_name();
    if (find_in_path(bin).empty()) {
        return {false, "未找到系统打开器(" + std::string(bin) + "), 无法打开目标", -1};
    }
    // 父进程先拼好定长 argv 向量(子进程 fork 后不得做任何堆分配 —— 非 async-signal-safe,
    // 父进程可能正持分配器锁导致死锁); 子进程只 execvp + _exit。
    const std::vector<std::string> args = open_path_posix_args(path, select);
    std::vector<const char*> argv;
    argv.reserve(args.size() + 2);
    argv.push_back(bin);
    for (const auto& a : args) argv.push_back(a.c_str());
    argv.push_back(nullptr);

    pid_t pid = ::fork();
    if (pid < 0) return {false, std::string("fork 失败: ") + std::strerror(errno), -1};
    if (pid == 0) {
        ::execvp(bin, const_cast<char* const*>(argv.data()));
        ::_exit(127);
    }
    // 父进程不等待子进程(对齐 Python Popen 不阻塞); 子进程记入 children_, drain 回收。
    return {true, "", -1, static_cast<int>(pid)};
}
#endif

OpenPathAttempt real_open(const std::string& path, bool select) {
#ifdef _WIN32
    const std::wstring wide = to_wide(path);
    if (wide.empty()) return {false, "路径编码无法转换为 Unicode", -1};
    if (select) {
        // PIDL 路线优先(对齐 Python); 失败回退 explorer /select, 不伪造成功。
        if (win_pidl_reveal(wide)) return {true, "", -1};
        if (win_explorer_select(wide)) return {true, "", -1};
        return {false, "Shell 选中目标失败", -1};
    }
    HINSTANCE handle = ShellExecuteW(
        nullptr, L"open", wide.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
    const auto code = reinterpret_cast<std::intptr_t>(handle);
    if (code > 32) return {true, "", -1};
    return {false, "ShellExecuteW 失败(code=" + std::to_string(code) + ")", -1};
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

#ifdef _WIN32
std::wstring open_path_pidl_target(const std::wstring& wide) { return pidl_target(wide); }
std::wstring open_path_explorer_select_param(const std::wstring& wide) { return explorer_select_param(wide); }
std::wstring open_path_win_fallback_candidate(const std::wstring& wide) { return shell_fallback_candidate(wide); }
#else
std::vector<std::string> open_path_posix_args(const std::string& path, bool select) {
    if (is_macos()) {
        if (select) return {"-R", path};
        return {path};
    }
    if (select) {
        const std::string parent = fs::path(path).parent_path().string();
        return {parent.empty() ? path : parent};
    }
    return {path};
}

int open_path_posix_exit_code(int status) {
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    return -1;
}
#endif

LocalOpenPathPort::LocalOpenPathPort(
    std::optional<bool> force_capable,
    std::function<OpenPathAttempt(const std::string&, bool)> opener)
    : force_capable_(force_capable),
      opener_(std::move(opener)),
      capable_(force_capable.value_or(detect_capable())) {
    // Python open_path_isolated 起 daemon 工作线程后立即返回; C++ 对应为单条隔离
    // worker + 队列, 请求线程只入队, spawn/COM/ShellExecuteW 一律在此线程执行。
    worker_ = std::thread([this] { worker_loop(); });
}

LocalOpenPathPort::~LocalOpenPathPort() { stop(); }

void LocalOpenPathPort::stop() {
    std::lock_guard<std::mutex> stop_lk(stop_mu_);
    if (stopped_) return;
    stopped_ = true;
    {
        std::lock_guard<std::mutex> lk(mu_);
        closing_.store(true);
        // 排队项不在关机阶段弹新窗口; 直接落失败终态, 不留悬挂 cmd_id。
        const std::string msg = "打开器已停止, 队列未执行";
        for (const auto& req : queue_) {
            terminal_[req.id] = Terminal{
                {{"ok", false}, {"error", msg}}, msg, -1};
        }
        queue_.clear();
    }
    cv_.notify_all();
    if (worker_.joinable()) worker_.join();
}

bool LocalOpenPathPort::can_open_path() const {
    return capable_ && !closing_.load();
}

contracts::WebJson LocalOpenPathPort::enqueue_open(const std::string& path, bool select) {
    const std::string target = trim_copy(path);
    const std::string id = "open-" + std::to_string(next_id_.fetch_add(1));
    {
        std::lock_guard<std::mutex> lk(mu_);
        if (closing_.load()) {
            const std::string msg = "打开器已停止, 无法入队";
            return contracts::WebJson{{"queued", false}, {"cmd_id", id}, {"error", msg}};
        }
        queue_.push_back(Request{id, target, select});
    }
    cv_.notify_one();
    // 对齐 Python dispatch: 只回受理态, 终态由 worker 落 terminal_ 经 drain 交付。
    return contracts::WebJson{{"queued", true}, {"cmd_id", id}};
}

void LocalOpenPathPort::execute_request(const Request& req) {
    const std::string& target = req.path;
    const bool select = req.select;
    OpenPathAttempt attempt{false, "", -1};
    if (target.empty()) {
        attempt.detail = "路径为空, 无法打开";
    } else {
        std::error_code ec;
        const fs::path fs_path(target);
        if (!fs::exists(fs_path, ec)) {
            attempt.detail = "目标不存在或不可访问: " + target;
        } else if (!fs::is_regular_file(fs_path, ec) && !fs::is_directory(fs_path, ec)) {
            attempt.detail = "目标既不是文件也不是目录: " + target;
        } else {
            attempt = opener_ ? opener_(target, select) : real_open(target, select);
        }
    }
    contracts::WebJson result;
    std::string error;
    if (attempt.ok) {
        result = {{"ok", true}, {"truth", {{"opened", target}, {"select", select}}}};
    } else {
        error = attempt.detail.empty() ? "打开目标文件夹失败" : attempt.detail;
        result = {{"ok", false}, {"error", error}};
    }
    std::lock_guard<std::mutex> lk(mu_);
#ifndef _WIN32
    if (attempt.child_pid >= 0) {
        children_.insert(attempt.child_pid);
        child_cmd_[attempt.child_pid] = req.id;
    }
#endif
    terminal_[req.id] = Terminal{result, error, attempt.exit_code};
}

void LocalOpenPathPort::worker_loop() {
    while (true) {
        Request req;
        {
            std::unique_lock<std::mutex> lk(mu_);
            cv_.wait(lk, [this] { return closing_.load() || !queue_.empty(); });
            if (closing_.load()) break;  // 排队项已在 stop() 落失败终态, 关机只等当前 spawn
            req = std::move(queue_.front());
            queue_.pop_front();
            in_flight_ = true;
        }
        try {
            execute_request(req);
        } catch (const std::exception& e) {
            const std::string msg = std::string("打开目标文件夹失败: ") + e.what();
            std::lock_guard<std::mutex> lk(mu_);
            terminal_[req.id] = Terminal{
                {{"ok", false}, {"error", msg}}, msg, -1};
        } catch (...) {
            const std::string msg = "打开目标文件夹失败: 未知异常";
            std::lock_guard<std::mutex> lk(mu_);
            terminal_[req.id] = Terminal{
                {{"ok", false}, {"error", msg}}, msg, -1};
        }
        {
            std::lock_guard<std::mutex> lk(mu_);
            in_flight_ = false;
        }
    }
}

int LocalOpenPathPort::exit_code_for(const std::string& cmd_id) {
    std::lock_guard<std::mutex> lk(mu_);
    const auto it = terminal_.find(cmd_id);
    return it == terminal_.end() ? -1 : it->second.exit_code;
}

std::size_t LocalOpenPathPort::pending_work_count() const {
    std::lock_guard<std::mutex> lk(mu_);
    return queue_.size() + (in_flight_ ? 1U : 0U);
}

#ifndef _WIN32
void LocalOpenPathPort::reap_children() {
    std::lock_guard<std::mutex> lk(mu_);
    for (auto it = children_.begin(); it != children_.end();) {
        int status = 0;
        const pid_t rc = ::waitpid(*it, &status, WNOHANG);
        if (rc == 0) { ++it; continue; }
        const int pid = *it;
        it = children_.erase(it);
        // 回收后即清痕: 退出码回填到对应回执(若仍在表内), pid→cmd 映射一并 erase,
        // 防止多轮回收后表项无限堆积; 被信号终止记 -1。
        auto cmd = child_cmd_.find(pid);
        if (cmd != child_cmd_.end()) {
            const auto term = terminal_.find(cmd->second);
            if (term != terminal_.end()) {
                term->second.exit_code = (rc < 0) ? -1 : open_path_posix_exit_code(status);
            }
            child_cmd_.erase(cmd);
        }
    }
}

std::size_t LocalOpenPathPort::pending_children_count() const {
    std::lock_guard<std::mutex> lk(mu_);
    return children_.size();
}
#endif

void LocalOpenPathPort::drain_open_results(
    const std::function<void(const std::string& cmd_id, const contracts::WebJson& result, const std::string& error)>& sink) {
#ifndef _WIN32
    reap_children();
#endif
    if (!sink) return;
    std::vector<std::tuple<std::string, contracts::WebJson, std::string>> batch;
    {
        std::lock_guard<std::mutex> lk(mu_);
        batch.reserve(terminal_.size());
        for (const auto& [id, entry] : terminal_) {
            batch.emplace_back(id, entry.result, entry.error);
        }
        terminal_.clear();
#ifndef _WIN32
        // 终态已投递: 残留的 pid→cmd 映射(子进程尚未回收但回执已出)一并清痕。
        child_cmd_.clear();
#endif
    }
    // 在锁外回调 sink(主循环写命令注册表), 避免与请求线程入队互锁。
    for (const auto& [id, result, error] : batch) sink(id, result, error);
}

}  // namespace auto_qb::app
