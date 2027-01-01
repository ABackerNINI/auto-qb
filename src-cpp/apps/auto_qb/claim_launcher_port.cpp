#include "claim_launcher_port.hpp"

#include <algorithm>
#include <atomic>
#include <cerrno>
#include <chrono>
#include <cctype>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <mutex>
#include <string>
#include <system_error>
#include <thread>
#include <vector>

#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#else
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

namespace fs = std::filesystem;

namespace auto_qb::app {

namespace {

constexpr int kClaimTimeoutMs = 30'000;  // 对齐 Python CLAIM_TIMEOUT_S=30.0
constexpr std::size_t kMaxClaimOutput = 16 * 1024;

std::string trim(std::string s) {
    const auto not_space = [](unsigned char c) { return !std::isspace(c); };
    s.erase(s.begin(), std::find_if(s.begin(), s.end(), not_space));
    s.erase(std::find_if(s.rbegin(), s.rend(), not_space).base(), s.end());
    return s;
}

const char* launcher_name() {
#ifdef _WIN32
    return "claim.cmd";
#else
    return "claim.sh";
#endif
}

void append_truncation(std::string& out) {
    out.append("\n...[输出超限已截断]");
}

// 展开首段 ~ 到 HOME / USERPROFILE; 其余原样返回。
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

}  // namespace

LocalClaimLauncherPort::LocalClaimLauncherPort(Spawner spawner) : spawner_(std::move(spawner)) {}

std::string LocalClaimLauncherPort::resolve_claim(const std::string& tool_exe, const std::string& tool_dir) const {
    std::vector<fs::path> candidates;
    std::error_code ec;
    const std::string exe = trim(tool_exe);
    if (!exe.empty()) {
        const fs::path exe_abs = fs::absolute(expand_home(fs::path(exe)), ec);
        if (!ec && fs::is_regular_file(exe_abs, ec)) candidates.push_back(exe_abs.parent_path());
    }
    const std::string dir = trim(tool_dir);
    if (!dir.empty()) candidates.emplace_back(expand_home(fs::path(dir)));
    // Python 另有仓库内默认工具目录兜底; C++ 构建不绑定源码 cwd, 不臆造相对目录。
    const fs::path name = launcher_name();
    for (const auto& base : candidates) {
        const fs::path launcher = base / name;
        // 同名目录 / 符号链接破损等都不是规则文件, 跳过(空候选回 空串)。
        if (fs::is_regular_file(launcher, ec)) return launcher.string();
    }
    return {};
}

ClaimLaunchResult LocalClaimLauncherPort::run(const std::string& launcher_path) {
    if (spawner_) return spawner_(launcher_path);
    return run_claim_process(launcher_path);
}

#ifdef _WIN32
ClaimLaunchResult run_claim_process(const std::string& launcher_path) {
    const fs::path launcher = fs::path(launcher_path);
    const fs::path work_dir = launcher.parent_path();
    std::error_code ec;
    const fs::path work_abs = fs::absolute(work_dir, ec);

    SECURITY_ATTRIBUTES sa{sizeof(SECURITY_ATTRIBUTES), nullptr, TRUE};
    HANDLE hRead = nullptr, hWrite = nullptr;
    if (!CreatePipe(&hRead, &hWrite, &sa, 0)) return {false, -1, "claim 启动器管道创建失败", false};
    SetHandleInformation(hRead, HANDLE_FLAG_INHERIT, 0);

    STARTUPINFOW si{};
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = nullptr;
    si.hStdOutput = hWrite;
    si.hStdError = hWrite;  // stderr 并入 stdout(对齐 Python stderr=STDOUT)

    // /d 关注册表 AutoRun; /s 启用标准引号规则: /c 后整条命令被一对双引号包裹,
    // 启动器自身路径再包一层, 避免 /c 外层引号被剥离导致路径含空格/特殊字符时起不来。
    const std::wstring wide = to_wide(launcher_path);
    std::wstring cmd = L"cmd.exe /d /s /c \"\"" + wide + L"\"\"";
    const std::wstring work_wide = to_wide(work_abs.string());

    PROCESS_INFORMATION pi{};
    const BOOL created = CreateProcessW(
        nullptr, cmd.data(), nullptr, nullptr, TRUE, CREATE_NO_WINDOW,
        nullptr, work_wide.empty() ? nullptr : work_wide.c_str(), &si, &pi);
    CloseHandle(hWrite);
    if (!created) {
        CloseHandle(hRead);
        return {false, -1, "claim 启动器进程起不来: " + std::to_string(GetLastError()), false};
    }

    // 读取与等待重叠: reader 线程持续抽干管道, 主线程按 30s 截止等进程;
    // 避免子进程挂起 / 孙进程持写端时同步 ReadFile 永久阻塞冻结主循环。
    std::mutex output_mutex;
    std::string output;
    auto reader = std::thread([&] {
        char buf[4096];
        while (true) {
            DWORD n = 0;
            if (!ReadFile(hRead, buf, sizeof(buf), &n, nullptr) || n == 0) break;
            std::lock_guard<std::mutex> lock(output_mutex);
            if (output.size() < kMaxClaimOutput) {
                output.append(buf, static_cast<std::size_t>(n));
                if (output.size() > kMaxClaimOutput) append_truncation(output);
            }
        }
    });

    const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(kClaimTimeoutMs);
    bool timed_out = false;
    DWORD exit_code = -1;
    while (true) {
        const auto remain = std::chrono::duration_cast<std::chrono::milliseconds>(
            deadline - std::chrono::steady_clock::now()).count();
        const DWORD wait = WaitForSingleObject(pi.hProcess, remain > 0 ? static_cast<DWORD>(remain) : 0);
        if (wait == WAIT_TIMEOUT) {
            timed_out = true;
            TerminateProcess(pi.hProcess, 1);
            WaitForSingleObject(pi.hProcess, 1000);
            break;
        }
        if (wait == WAIT_OBJECT_0) {
            GetExitCodeProcess(pi.hProcess, &exit_code);
            break;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    // 先关读端强制 reader 的 ReadFile 返回(孙进程可能仍持写端, 不关掉 join 会挂住), 再 join。
    CloseHandle(hRead);
    if (reader.joinable()) reader.join();

    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);

    std::string out;
    {
        std::lock_guard<std::mutex> lock(output_mutex);
        out = trim(output);
    }
    if (timed_out) return {false, -1, "重登记超时(30s 未结束): 可重试; 若反复超时请检查安装目录", true};
    return {exit_code == 0, static_cast<int>(exit_code), out, false};
}
#else
ClaimLaunchResult run_claim_process(const std::string& launcher_path) {
    const fs::path launcher = fs::path(launcher_path);
    std::error_code ec;
    const fs::path work_abs = fs::absolute(launcher.parent_path(), ec);

    int fds[2] = {-1, -1};
    if (pipe(fds) != 0) return {false, -1, "claim 启动器管道创建失败", false};
    pid_t pid = fork();
    if (pid < 0) {
        ::close(fds[0]); ::close(fds[1]);
        return {false, -1, std::string("claim 启动器 fork 失败: ") + std::strerror(errno), false};
    }
    if (pid == 0) {
        ::close(fds[0]);
        ::dup2(fds[1], STDOUT_FILENO);
        ::dup2(fds[1], STDERR_FILENO);
        ::close(fds[1]);
        // 子进程工作目录 = 启动器所在目录(对齐 Windows cwd 口径); chdir 失败直接退出 127。
        if (::chdir(work_abs.string().c_str()) != 0) ::_exit(127);
        ::execl("/bin/sh", "/bin/sh", launcher_path.c_str(), nullptr);
        ::_exit(127);
    }
    ::close(fds[1]);

    // 读取与等待重叠: poll 带截止时间抽干管道, 穿插 waitpid(WNOHANG) 收尸;
    // 到点 SIGKILL, 保证 run() 在 ≤30s 返回 timed_out=true。
    std::string output;
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(kClaimTimeoutMs);
    int status = 0;
    bool reaped = false;
    bool timed_out = false;
    while (true) {
        const auto remain = std::chrono::duration_cast<std::chrono::milliseconds>(
            deadline - std::chrono::steady_clock::now()).count();
        if (remain <= 0) {
            timed_out = true;
            ::kill(pid, SIGKILL);
            ::waitpid(pid, &status, 0);
            reaped = true;
            break;
        }
        struct pollfd pfd{fds[0], POLLIN, 0};
        const int pr = ::poll(&pfd, 1, static_cast<int>(remain));
        if (pr > 0 && (pfd.revents & (POLLIN | POLLHUP))) {
            char buf[4096];
            const ssize_t n = ::read(fds[0], buf, sizeof(buf));
            if (n == 0) {
                // EOF 只置标志, 不 break: 仍要走到 waitpid 收尸, 不能误报「等待失败」。
            } else if (n > 0) {
                if (output.size() < kMaxClaimOutput) {
                    output.append(buf, static_cast<std::size_t>(n));
                    if (output.size() > kMaxClaimOutput) append_truncation(output);
                }
            }
        }
        const pid_t rc = ::waitpid(pid, &status, WNOHANG);
        if (rc == pid) { reaped = true; break; }
        if (rc < 0) break;  // waitpid 出错: 退出循环, 下方如实报等待失败
        std::this_thread::sleep_for(std::chrono::milliseconds(5));  // 非忙等
    }
    ::close(fds[0]);

    if (timed_out) return {false, -1, "重登记超时(30s 未结束): 可重试; 若反复超时请检查安装目录", true};
    if (!reaped) return {false, -1, std::string("claim 启动器等待失败: ") + std::strerror(errno), false};
    const int exit_code = WIFEXITED(status) ? WEXITSTATUS(status) : -1;
    return {exit_code == 0, exit_code, trim(output), false};
}
#endif

}  // namespace auto_qb::app
