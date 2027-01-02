#include "traffic_agent_runtime.hpp"

#include <cerrno>
#include <chrono>
#include <cctype>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <optional>
#include <stdexcept>
#include <system_error>
#include <vector>

#include "auto_qb/platform/http_client.hpp"

#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#else
#include <fcntl.h>
#include <signal.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
#endif

namespace fs = std::filesystem;

namespace auto_qb::app {

namespace {

constexpr double kFirstBootWindowS = 120.0;   // 对齐 Python FIRST_BOOT_WINDOW_S
constexpr double kSteadyWindowS = 10.0;       // 对齐 Python STEADY_WINDOW_S
constexpr double kBackoffS = 30.0;           // 对齐 Python RELAUNCH_BACKOFF_S
constexpr double kProbeTimeoutS = 10.0;       // 对齐 Python PROBE_TIMEOUT_S
constexpr double kSpikeTimeoutS = 3.0;       // 对齐 Python SPIKE_TIMEOUT_S

bool is_cpp_provider(const std::string& provider) {
    return provider == "global_traffic_monitor_cpp";
}

std::string trim(std::string s) {
    const auto not_space = [](unsigned char c) { return !std::isspace(c); };
    s.erase(s.begin(), std::find_if(s.begin(), s.end(), not_space));
    s.erase(std::find_if(s.rbegin(), s.rend(), not_space).base(), s.end());
    return s;
}

const char* launcher_name() {
#ifdef _WIN32
    return "launch.cmd";
#else
    return "launch.sh";
#endif
}

const char* claim_name() {
#ifdef _WIN32
    return "claim.cmd";
#else
    return "claim.sh";
#endif
}

fs::path expand_home(const fs::path& in) {
    const std::string s = in.string();
    if (s.empty() || s[0] != '~') return in;
    const char* home = std::getenv("HOME");
#ifdef _WIN32
    if ((!home || !*home)) home = std::getenv("USERPROFILE");
#endif
    if (!home || !*home) return in;
    if (s.size() == 1 || s[1] == '/' || s[1] == '\\') return fs::path(home) / fs::path(s.substr(1));
    return in;
}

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

// 探活 GET /status: 200 才算 alive。失败(指针缺失/归属闸/密钥/连接/非 200/响应超限)返回 nullopt。
std::optional<BridgeEndpoint> probe_against(const BridgeEndpoint& ep, double timeout_s) {
    platform::HttpClient client(ep.base_url);
    std::map<std::string, std::string> headers{{"Authorization", "Bearer " + ep.token}};
    const auto response = client.request("GET", "/status", {}, headers,
                                         static_cast<int>(timeout_s), static_cast<int>(timeout_s), 5);
    if (response.status != 200) return std::nullopt;
    if (response.body.size() > kMaxBridgeResponseBytes) return std::nullopt;
    return ep;
}

contracts::WebJson endpoint_json(const std::optional<BridgeEndpoint>& ep) {
    if (!ep) return nullptr;
    contracts::WebJson j;
    j["base_url"] = ep->base_url;
    j["token_path"] = ep->token_path;
    j["data_dir"] = ep->data_dir;
    j["version"] = ep->version;
    j["pid"] = ep->pid;
    j["autostart_registered"] = ep->autostart_registered;
    j["autostart_error"] = ep->autostart_error.empty() ? contracts::WebJson(nullptr)
                                                      : contracts::WebJson(ep->autostart_error);
    return j;
}

}  // namespace

// ---------------- 生产侧: 目标解析 / 拉起 / 探活 / 取数 ----------------

#ifdef _WIN32
std::string win_quote_arg(const std::string& arg) {
    std::string out = "\"";
    for (const char c : arg) {
        if (c == '"') out += "\\\"";
        else out += c;
    }
    out += "\"";
    return out;
}

std::optional<std::string> win_launcher_cmdline(const std::string& path) {
    if (path.find('%') != std::string::npos) return std::nullopt;  // cmd 变量展开风险, 拒绝
    std::string esc;
    esc.reserve(path.size());
    for (const char c : path) {
        if (c == '"') esc += "\\\"";
        else esc += c;
    }
    // /s 剥首尾引号: 路径两侧各留一对引号, 抵御外层被剥离后含空格路径被拆词(对齐 claim 口径)。
    return "cmd.exe /d /s /c \"\"" + esc + "\"\"";
}
#else
void close_inherited_fds() {
    struct rlimit rl;
    const int maxfd = ::getrlimit(RLIMIT_NOFILE, &rl) == 0 ? static_cast<int>(rl.rlim_cur) : 64;
    for (int fd = 3; fd < maxfd; ++fd) ::close(fd);  // best-effort, EBADF 忽略
}
#endif

LaunchAssembly assemble_launch(const LaunchTarget& target) {
    LaunchAssembly out;
    out.cwd = fs::path(target.path).parent_path().string();
    out.detached = true;
#ifdef _WIN32
    if (target.is_exe) {
        out.argv = {target.path};
    } else {
        out.argv = {"cmd.exe", "/d", "/s", "/c", target.path};
    }
#else
    if (target.is_exe) {
        out.argv = {target.path};
    } else {
        out.argv = {"/bin/sh", target.path};
    }
#endif
    return out;
}

fs::path current_exe_path() {
#ifdef _WIN32
    wchar_t buf[MAX_PATH];
    const DWORD n = GetModuleFileNameW(nullptr, buf, MAX_PATH);
    if (n == 0) return {};
    return fs::path(std::wstring(buf, static_cast<std::size_t>(n)));
#else
    char buf[4096];
    const ssize_t n = ::readlink("/proc/self/exe", buf, sizeof(buf));
    if (n <= 0) return {};
    return fs::path(std::string(buf, static_cast<std::size_t>(n)));
#endif
}

std::optional<fs::path> default_tool_dir(bool cpp, const fs::path& exe_seed) {
    if (exe_seed.empty()) return std::nullopt;
    const fs::path leaf = cpp ? "global-traffic-monitor-cpp" : "global-traffic-monitor";
    std::error_code ec;
    fs::path cur = exe_seed.parent_path();
    for (int i = 0; i < 6 && !cur.empty(); ++i) {
        // 源码态仓库根标记: 同时含 src-cpp 目录与 tools/<leaf> 工具目录; 启动器文件由各解析
        // 器自行判定。防止任意祖先目录预置同名布局被误判为仓库根。
        const fs::path tool_dir = cur / "tools" / leaf;
        const bool repo_mark = fs::is_directory(cur / "src-cpp", ec) && fs::is_directory(tool_dir, ec);
        if (repo_mark) return tool_dir;
        const fs::path parent = cur.parent_path();
        if (parent == cur) break;
        cur = parent;
    }
    return std::nullopt;
}

std::vector<fs::path> candidate_bases(const std::string& tool_exe, const std::string& tool_dir,
                                      bool cpp, const fs::path& exe_seed) {
    std::vector<fs::path> bases;
    std::error_code ec;
    const std::string exe = trim(tool_exe);
    if (!exe.empty()) {
        const fs::path exe_abs = fs::absolute(expand_home(fs::path(exe)), ec);
        if (!ec && fs::is_regular_file(exe_abs, ec)) bases.push_back(exe_abs.parent_path());
    }
    const std::string dir = trim(tool_dir);
    if (!dir.empty()) {
        bases.push_back(expand_home(fs::path(dir)));
    } else if (const auto def = default_tool_dir(cpp, exe_seed)) {
        bases.push_back(*def);
    }
    return bases;
}

std::optional<LaunchTarget> resolve_launch_target(const contracts::TrafficSourceConfigView& view, bool cpp,
                                                   const fs::path& exe_seed) {
#ifdef _WIN32
    const bool windows = true;
#else
    const bool windows = false;
#endif
    // gtm-c++ Windows-only: 非 Windows 上按未安装降级, 不拉起任何进程。
    if (cpp && !windows) return std::nullopt;

    std::error_code ec;
    const std::string exe = trim(cpp ? view.global_traffic_monitor_cpp.tool_exe : view.global_traffic_monitor.tool_exe);
    if (!exe.empty()) {
        const fs::path exe_abs = fs::absolute(expand_home(fs::path(exe)), ec);
        if (!ec && fs::is_regular_file(exe_abs, ec)) {
            return LaunchTarget{exe_abs.string(), true, "tool_exe 指定的可执行文件"};
        }
    }
    const std::string dir = trim(cpp ? view.global_traffic_monitor_cpp.tool_dir : view.global_traffic_monitor.tool_dir);
    const fs::path seed = exe_seed.empty() ? current_exe_path() : exe_seed;
    const auto bases = candidate_bases(exe, dir, cpp, seed);
    for (const auto& b : bases) {
        const fs::path launcher = b / launcher_name();
        if (fs::is_regular_file(launcher, ec)) {
            return LaunchTarget{launcher.string(), false, "工具侧启动器(" + std::string(launcher_name()) + ")"};
        }
    }
    return std::nullopt;
}

std::optional<LaunchTarget> resolve_claim_target(const std::string& tool_exe, const std::string& tool_dir,
                                                 bool cpp, const fs::path& exe_seed) {
    std::error_code ec;
    const auto bases = candidate_bases(tool_exe, tool_dir, cpp, exe_seed);
    for (const auto& b : bases) {
        const fs::path launcher = b / claim_name();
        if (fs::is_regular_file(launcher, ec)) {
            return LaunchTarget{launcher.string(), false, "claim 启动器(" + std::string(claim_name()) + ")"};
        }
    }
    return std::nullopt;
}

void launch_detached(const LaunchTarget& target) {
    const auto asm_out = assemble_launch(target);
    std::error_code ec;
    const fs::path work_abs = fs::absolute(fs::path(asm_out.cwd), ec);

#ifdef _WIN32
    SECURITY_ATTRIBUTES sa{sizeof(SECURITY_ATTRIBUTES), nullptr, TRUE};
    auto open_nul = [&](DWORD access) -> HANDLE {
        return CreateFileW(L"NUL", access, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa,
                           OPEN_EXISTING, 0, nullptr);
    };
    HANDLE hIn = open_nul(GENERIC_READ);
    HANDLE hOut = open_nul(GENERIC_WRITE);
    HANDLE hErr = open_nul(GENERIC_WRITE);

    STARTUPINFOW si{};
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = hIn;
    si.hStdOutput = hOut;
    si.hStdError = hErr;

    std::wstring cmd;
    if (target.is_exe) {
        cmd = to_wide(win_quote_arg(target.path));
    } else {
        const auto line = win_launcher_cmdline(target.path);
        if (!line) {
            CloseHandle(hIn); CloseHandle(hOut); CloseHandle(hErr);
            throw std::runtime_error("拉起进程失败: 启动器路径含非法字符(%)");
        }
        cmd = to_wide(*line);
    }
    const std::wstring work_wide = to_wide(work_abs.string());

    PROCESS_INFORMATION pi{};
    const BOOL created = CreateProcessW(
        nullptr, cmd.data(), nullptr, nullptr, TRUE, CREATE_NO_WINDOW,
        nullptr, work_wide.empty() ? nullptr : work_wide.c_str(), &si, &pi);
    CloseHandle(hIn);
    CloseHandle(hOut);
    CloseHandle(hErr);
    if (!created) {
        throw std::runtime_error("拉起进程失败(CreateProcessW=" + std::to_string(GetLastError()) + ")");
    }
    // detached: 不看退出码, 不等待; 就绪判据是探活 200。
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
#else
    const pid_t pid = fork();
    if (pid < 0) throw std::runtime_error(std::string("拉起进程 fork 失败: ") + std::strerror(errno));
    if (pid == 0) {
        // 子进程: 新会话(脱离 auto-qb 控制终端), 三标准流 DEVNULL, close_fds 关闭继承 fd。
        setsid();
        const int devnull = ::open("/dev/null", O_RDWR);
        if (devnull >= 0) {
            ::dup2(devnull, STDIN_FILENO);
            ::dup2(devnull, STDOUT_FILENO);
            ::dup2(devnull, STDERR_FILENO);
        }
        close_inherited_fds();
        if (devnull > STDERR_FILENO) ::close(devnull);
        if (!ec && !work_abs.empty()) ::chdir(work_abs.string().c_str());
        if (target.is_exe) {
            ::execl(target.path.c_str(), target.path.c_str(), nullptr);
        } else {
            ::execl("/bin/sh", "/bin/sh", target.path.c_str(), nullptr);
        }
        ::_exit(127);
    }
    // 父进程: detached, 不 waitpid; 就绪判据是探活 200。
#endif
}

std::optional<BridgeEndpoint> probe_endpoint(const std::string& provider, double timeout_s,
                                              const std::string& override_dir) {
    const auto ep = discover_tool_endpoint(provider, override_dir);
    if (!ep) return std::nullopt;
    return probe_against(*ep, timeout_s);
}

std::pair<bool, std::optional<contracts::WebJson>> fetch_last_spike_impl(const std::string& provider,
                                                                          double timeout_s,
                                                                          const std::string& override_dir) {
    const auto ep = discover_tool_endpoint(provider, override_dir);
    if (!ep) return {false, std::nullopt};
    platform::HttpClient client(ep->base_url);
    std::map<std::string, std::string> headers{{"Authorization", "Bearer " + ep->token}};
    const auto response = client.request("GET", "/status", {}, headers,
                                         static_cast<int>(timeout_s), static_cast<int>(timeout_s), 5);
    if (response.status != 200) return {false, std::nullopt};
    if (response.body.size() > kMaxBridgeResponseBytes) return {false, std::nullopt};
    contracts::WebJson body;
    try {
        body = contracts::WebJson::parse(response.body);
    } catch (...) {
        return {false, std::nullopt};
    }
    if (!body.is_object()) return {false, std::nullopt};
    if (!body.contains("last_spike") || !body.at("last_spike").is_object()) {
        return {true, std::nullopt};
    }
    return {true, body.at("last_spike")};
}

// ---------------- 状态机 ----------------

TrafficSourceAgent::TrafficSourceAgent(AgentClock clock, AgentProbe probe, AgentResolver resolver,
                                       AgentLauncher launcher, AgentFetch fetch)
    : clock_(std::move(clock)),
      probe_(std::move(probe)),
      resolver_(std::move(resolver)),
      launcher_(std::move(launcher)),
      fetch_(std::move(fetch)) {}

std::optional<BridgeEndpoint> TrafficSourceAgent::ensure_running(const contracts::ConfigView& cfg, bool enabled) {
    if (!enabled) return std::nullopt;  // 显式关闭: 不探活不拉起
    const double now = clock_();
    const std::string provider = cfg.traffic_source.provider;
    const bool cpp = is_cpp_provider(provider);

    // 探活在锁外(注入回调不持锁)。
    const auto ep = probe_ ? probe_(provider) : std::nullopt;

    // 锁内快照 + 可达分支回写; resolver_/launcher_ 不在持锁时调用。
    double pending_until, pending_window, retry_after;
    bool launched_once;
    std::string fail_reason;
    {
        std::lock_guard<std::mutex> lock(state_mutex_);
        if (ep) {
            pending_until_ = 0.0;
            fail_reason_.clear();
            return ep;
        }
        pending_until = pending_until_;
        pending_window = pending_window_;
        retry_after = retry_after_;
        launched_once = launched_once_;
        fail_reason = fail_reason_;
    }

    if (now < pending_until) return std::nullopt;  // 已拉起, 探活窗口内继续等

    if (pending_until != 0.0) {
        // 窗口耗尽仍不可达 -> 记拉起失败并退避 30s。
        std::lock_guard<std::mutex> lock(state_mutex_);
        pending_until_ = 0.0;
        fail_reason_ = "拉起后 " + std::to_string(pending_window) + "s 内未探活成功";
        retry_after_ = now + kBackoffS;
        return std::nullopt;
    }

    if (now < retry_after) return std::nullopt;  // 退避中

    // 解析目标(锁外回调)。
    const auto target = resolver_ ? resolver_(cfg.traffic_source, cpp) : std::nullopt;
    if (!target) {
        std::lock_guard<std::mutex> lock(state_mutex_);
        fail_reason_ = "未安装: 工具目录与可执行文件都解析不到";
        retry_after_ = now + kBackoffS;
        return std::nullopt;
    }

    const double window = launched_once ? kSteadyWindowS : kFirstBootWindowS;
    bool launch_failed = false;
    std::string err = "未知错误";
    try {
        if (launcher_) launcher_(*target);
    } catch (const std::exception& e) {
        launch_failed = true;
        err = e.what();
    } catch (...) {
        launch_failed = true;
    }

    std::lock_guard<std::mutex> lock(state_mutex_);
    if (launch_failed) {
        fail_reason_ = "拉起失败: " + err;
        retry_after_ = now + kBackoffS;
        return std::nullopt;
    }

    launched_once_ = true;
    pending_until_ = now + window;
    pending_window_ = window;
    fail_reason_.clear();
    return std::nullopt;
}

void TrafficSourceAgent::request_relaunch() {
    std::lock_guard<std::mutex> lock(state_mutex_);
    pending_until_ = 0.0;
    retry_after_ = 0.0;
    fail_reason_.clear();
}

contracts::WebJson TrafficSourceAgent::status(const contracts::ConfigView& cfg) const {
    const std::string provider = cfg.traffic_source.provider;
    const bool cpp = is_cpp_provider(provider);
    const auto ep = probe_ ? probe_(provider) : std::nullopt;
    const double now = clock_();

    // 锁内取状态快照; 探活/解析在锁外, 不在持锁时调注入回调。
    double pending_until, retry_after;
    std::string fail_reason;
    {
        std::lock_guard<std::mutex> lock(state_mutex_);
        pending_until = pending_until_;
        retry_after = retry_after_;
        fail_reason = fail_reason_;
    }

    contracts::WebJson base;
    base["endpoint"] = endpoint_json(ep);
    base["version"] = ep ? ep->version : "";
    base["pid"] = ep ? ep->pid : 0;
    base["data_dir"] = ep ? ep->data_dir : "";
    base["autostart_registered"] = ep ? ep->autostart_registered : false;
    base["autostart_error"] = ep && !ep->autostart_error.empty() ? contracts::WebJson(ep->autostart_error)
                                                                  : contracts::WebJson(nullptr);
    base["error"] = "";
    base["retry_s"] = 0.0;
    // G3 接 deferred.json 让位/被拒注记: 当前缺注记落 null, 不空串占位。
    base["claim_note"] = contracts::WebJson(nullptr);

    if (ep) {
        base["state"] = "ready";
        return base;
    }

    const auto target = resolver_ ? resolver_(cfg.traffic_source, cpp) : std::nullopt;
    if (!target) {
        base["state"] = "not_installed";
        std::string err = fail_reason;
#ifdef _WIN32
#else
        if (cpp) err = "gtm-c++ 仅支持 Windows x64; 当前平台按未安装降级";
#endif
        base["error"] = err;
        return base;
    }

    if (now < pending_until) {
        base["state"] = "launching";
        base["retry_s"] = pending_until - now;
        return base;
    }

    if (!fail_reason.empty() && now < retry_after) {
        base["state"] = "launch_failed";
        base["error"] = fail_reason;
        base["retry_s"] = retry_after - now;
        return base;
    }

    base["state"] = "not_running";
    return base;
}

std::optional<contracts::WebJson> TrafficSourceAgent::fetch_last_spike() {
    if (!fetch_) return std::nullopt;
    const auto [reachable, spike] = fetch_();
    if (!reachable) return std::nullopt;
    return spike;
}

std::pair<bool, std::optional<contracts::WebJson>> TrafficSourceAgent::fetch_last_spike_reachable() {
    if (!fetch_) return {false, std::nullopt};
    return fetch_();
}

bool agent_tick_due(bool once, std::chrono::steady_clock::time_point now,
                    std::chrono::steady_clock::time_point& last, double interval_s) {
    if (once) return false;
    const auto elapsed = std::chrono::duration<double>(now - last).count();
    if (last.time_since_epoch().count() != 0.0 && elapsed < interval_s) return false;
    last = now;
    return true;
}

}  // namespace auto_qb::app
