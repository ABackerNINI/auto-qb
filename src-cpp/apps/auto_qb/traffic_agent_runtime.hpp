#pragma once

#include <chrono>
#include <filesystem>
#include <functional>
#include <mutex>
#include <optional>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "web_tool_bridge.hpp"

namespace auto_qb::app {

// 拉起目标(对齐 Python LaunchTarget): path = 可执行/启动器绝对路径; is_exe = 直接执行,
// 否则经 shell 启动器拉起; label = 人读标签(日志/失败文案用)。
struct LaunchTarget {
    std::string path;
    bool is_exe = false;
    std::string label;
};

// 拉起命令的纯逻辑拼装结果(平台无关描述, 便于单测): argv 序列 + 工作目录 +  detached 标志。
struct LaunchAssembly {
    std::vector<std::string> argv;
    std::string cwd;
    bool detached = true;
};

// 纯函数: 由拉起目标拼装 argv/cwd(不触进程/网络)。Win exe 直接执行; 否则 cmd /d /s /c;
// POSIX exe 直接执行; 否则 /bin/sh。
LaunchAssembly assemble_launch(const LaunchTarget& target);

#ifdef _WIN32
// Windows 命令行参数加引号: 整体双引号包裹, 内嵌 `"` 转义为 `\"`。
std::string win_quote_arg(const std::string& arg);

// 启动器命令行(launch_detached 与 claim 共用, 避免两路口径漂移):
// `cmd.exe /d /s /c ""<quoted>""`。/d 跳 AutoRun; /s 剥首尾引号; 内层双引号包裹路径,
// 抵御外层引号被剥离后路径含空格被拆词。路径内嵌 `"` 转义为 `\"`; 路径含 `%` 拒绝
// (cmd 先做变量展开, 未转义 `%` 会被误展开), 返回 nullopt。
std::optional<std::string> win_launcher_cmdline(const std::string& launcher_path);
#endif

#if !defined(_WIN32)
// 子进程 exec 前关闭 >2 的继承 fd(上限走 RLIMIT_NOFILE, best-effort, EBADF 忽略)。
void close_inherited_fds();
#endif

// 可注入单点(测试替换; 生产走真实现):
//   clock 单调秒数; probe 探活(发现指针 + GET /status 200 + 归属闸); resolver 拉起目标解析;
//   launcher detached 拉起; fetch 最近一轮越界记录(纯读, 不拉起不写状态)。
using AgentClock = std::function<double()>;
using AgentProbe = std::function<std::optional<BridgeEndpoint>(const std::string& provider)>;
using AgentResolver = std::function<std::optional<LaunchTarget>(const contracts::TrafficSourceConfigView&, bool cpp)>;
using AgentLauncher = std::function<void(const LaunchTarget&)>;
using AgentFetch = std::function<std::pair<bool, std::optional<contracts::WebJson>>()>;

// 对齐 Python TrafficSourceAgent 的状态机(agent.py:562-670)。单写者线程迁移状态;
// status 只读可由 UI 线程调用。时钟/探活/解析/拉起/取数全部可注入, 便于纯逻辑单测。
class TrafficSourceAgent {
public:
    TrafficSourceAgent(AgentClock clock, AgentProbe probe, AgentResolver resolver, AgentLauncher launcher,
                       AgentFetch fetch = {});

    // 保障可达(单写者线程): 可达 -> 端点; 不可达 -> 按窗口/退避/未安装/拉起失败迁移并返回 nullopt。
    // enabled=false 直接返回 nullopt(不探活不拉起), 与 Python `is not False` 同族。
    std::optional<BridgeEndpoint> ensure_running(const contracts::ConfigView& cfg, bool enabled);

    // 手动重拉: 清失败记忆与退避(下一轮 ensure_running 立刻重新拉起)。
    void request_relaunch();

    // 五态状态(只读): ready / launching / launch_failed / not_running / not_installed。
    contracts::WebJson status(const contracts::ConfigView& cfg) const;

    // 最近一轮越界记录(纯读): 不可达 -> nullopt; 可达无键 -> (true, nullopt)。
    std::optional<contracts::WebJson> fetch_last_spike();
    // 可达性感知版本: 首参 = 是否可达; 不可达时第二参为 nullopt(保留旧段)。
    std::pair<bool, std::optional<contracts::WebJson>> fetch_last_spike_reachable();

private:
    const AgentClock clock_;
    const AgentProbe probe_;
    const AgentResolver resolver_;
    const AgentLauncher launcher_;
    const AgentFetch fetch_;

    mutable std::mutex state_mutex_;
    double pending_until_ = 0.0;   // 已拉起等探活截止(0 = 不在等)
    double pending_window_ = 0.0;  // 本次等待窗口(秒), 失败文案用
    double retry_after_ = 0.0;     // 拉起失败退避截止
    std::string fail_reason_;      // 最近一次失败原因(空 = 无)
    bool launched_once_ = false;   // 本进程是否拉起过(定 120s 首启 / 10s 常态)
};

// 生产侧真实实现: 平台拉起目标解析 / detached 拉起 / 探活取数(可在装配面复用, 测试可注入假动作)。
// 对齐 Python resolve_launch_target / launch_tool / probe / fetch_last_spike。

// 当前可执行文件路径(仓库祖先链种子; 测试可经解析注入绕过)。
std::filesystem::path current_exe_path();
// 仓库内默认工具目录: 从 exe 种子祖先链(封顶 6 级)找含 tools/global-traffic-monitor[-cpp]
// 的仓库根, 返回该 tools 下工具目录; 找不到返回 nullopt(不猜 cwd 之外)。
std::optional<std::filesystem::path> default_tool_dir(bool cpp, const std::filesystem::path& exe_seed);

std::optional<LaunchTarget> resolve_launch_target(const contracts::TrafficSourceConfigView& view, bool cpp,
                                                 const std::filesystem::path& exe_seed = {});
// claim 启动器解析(对齐 resolve_claim_target): exe 同目录 -> 显式 tool_dir -> 默认目录;
// claim 只跑启动器, 不直接执行 exe。
std::optional<LaunchTarget> resolve_claim_target(const std::string& tool_exe, const std::string& tool_dir,
                                                  bool cpp, const std::filesystem::path& exe_seed);
void launch_detached(const LaunchTarget& target);
std::optional<BridgeEndpoint> probe_endpoint(const std::string& provider, double timeout_s,
                                             const std::string& override_dir = {});
std::pair<bool, std::optional<contracts::WebJson>> fetch_last_spike_impl(
    const std::string& provider, double timeout_s, const std::string& override_dir = {});

// 保活节拍纯判定: once=true(无事件循环)不触发; 距上次触发不足 interval_s 不重复触发;
// 到点则刷新 last 并返回 true。节流间隔对齐 tool_client._NOT_READY_POLL_S(3s)。
bool agent_tick_due(bool once, std::chrono::steady_clock::time_point now,
                    std::chrono::steady_clock::time_point& last, double interval_s);

}  // namespace auto_qb::app
