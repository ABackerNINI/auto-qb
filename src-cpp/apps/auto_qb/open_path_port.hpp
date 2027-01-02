#pragma once

#include <atomic>
#include <cstdint>
#include <functional>
#include <map>
#include <mutex>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "auto_qb/contracts/web_ports.hpp"
#include "web_routes.hpp"

namespace auto_qb::app {

// 纯函数接缝(测试用, 不属 OpenPathPort 接口): POSIX argv 拼装 / 退出码解码,
// Windows explorer 兜底候选路径归一与 /select 参数拼装。
#ifndef _WIN32
std::vector<std::string> open_path_posix_args(const std::string& path, bool select);
int open_path_posix_exit_code(int status);
#else
std::wstring open_path_win_fallback_candidate(const std::wstring& wide);
std::wstring open_path_explorer_select_param(const std::wstring& wide);
std::wstring open_path_pidl_target(const std::wstring& wide);
#endif

// open_path 真实执行端口(对齐 Python infra/utils.open_path + open_path_isolated)。
//
// 能力判定: Windows 桌面会话恒有 Shell; POSIX 按平台取对应打开器探测(Linux xdg-open /
// macOS open); 容器/无头探测不到打开器即能力 false, 路由层即时 501。
// 执行体: Windows select=true 走 Shell PIDL(SHOpenFolderAndSelectItems), 失败回退
// explorer.exe /select; select=false 走 ShellExecuteW open; POSIX fork+execvp 打开器,
// 固定可执行名 + 参数, 不经 shell 拼接。spawn 本身立即返回, 不等子进程退出。
//
// 终态回执对齐 Python: 成功 {ok:true, truth:{opened, select}}; 失败 {ok:false, error}。
// Python subprocess.run(check=False) 不按非零退出码判失败, 故退出码只在内部记录,
// 不进 web JSON 回执(不发明字段)。
// 回执入本端口内存表; drain_open_results 由主循环逐条交给 sink(单一写者口径)。
struct OpenPathAttempt {
    bool ok = false;
    std::string detail;  // 失败时的中文错误信息; 成功时为空
    int exit_code = -1;   // 子进程退出码; -1 = 未回收/未知(被信号终止同记 -1)
#ifndef _WIN32
    int child_pid = -1;   // POSIX 子进程 pid, 供 drain 回收, 避免僵尸
#endif
};

class LocalOpenPathPort final : public OpenPathPort {
public:
    // force_capable: nullopt = 平台自动探测; 显式 true/false 覆盖(once/无头构建)。
    // opener: 空 = 平台真实打开器; 测试注入替身断言参数/拒绝/失败分支, 不真弹窗。
    explicit LocalOpenPathPort(
        std::optional<bool> force_capable = std::nullopt,
        std::function<OpenPathAttempt(const std::string& path, bool select)> opener = {});

    bool can_open_path() const override;
    // 线程口径(已知偏差): 与 Python open_path_isolated 另起 daemon 隔离线程不同,
    // 当前实现在调用线程(HTTP 线程)内同步触发 shell 派生; spawn 本身非阻塞
    // (ShellExecuteW/fork 即返回), 终态回执立即落 terminal_ 供 drain 取。
    // 异步隔离线程改造待后续; 回执模型(enqueue 即终态)未变。
    contracts::WebJson enqueue_open(const std::string& path, bool select) override;
    void drain_open_results(
        const std::function<void(const std::string& cmd_id, const contracts::WebJson& result, const std::string& error)>& sink) override;

    // 终态回执 id 查询(测试用): 未入队/未回收返回 -1; 不进 web JSON。
    int exit_code_for(const std::string& cmd_id);
#ifndef _WIN32
    // 测试用: 仍待回收的子进程数(防止回收表无限增长)。
    std::size_t pending_children_count() const;
#endif

private:
    struct Terminal {
        contracts::WebJson result;
        std::string error;
        int exit_code = -1;
    };

    std::optional<bool> force_capable_;
    std::function<OpenPathAttempt(const std::string&, bool)> opener_;
    bool capable_;
    std::mutex mu_;
    std::map<std::string, Terminal> terminal_;
#ifndef _WIN32
    std::set<int> children_;
    std::map<int, std::string> child_cmd_;  // pid -> 回执 id(仅未回收子进程)
    void reap_children();
#endif
    std::atomic<std::uint64_t> next_id_{1};
};

}  // namespace auto_qb::app
