#pragma once

#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <deque>
#include <functional>
#include <map>
#include <mutex>
#include <optional>
#include <set>
#include <string>
#include <thread>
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
// 线程口径: 对齐 Python open_path_isolated daemon 隔离线程 —— 端口构造即起单条 worker
// 线程, enqueue_open 在请求线程只做入队立即返回 {queued, cmd_id}, 绝不在请求线程
// 触发 spawn / COM / ShellExecuteW; worker 串行执行真实打开(单条 COM STA 线程,
// 避免跨线程 COM 初始化竞争), 终态回执落 terminal_ 供主循环 drain 投影进命令注册表。
// 析构 stop() 置关闭位并 join worker(不 detach, 避免注入 opener 的局部引用悬垂);
// 与 Python daemon 线程「进程退出即终止」的差异仅在关机等待当前 spawn 收尾。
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
    ~LocalOpenPathPort() override;

    bool can_open_path() const override;
    // 请求线程仅入队(detached deferred receipt): 立即返回 {queued, cmd_id}, 终态由
    // 隔离 worker 落入 terminal_ 并经 drain_open_results 交付, 对齐 Python deferred receipt。
    contracts::WebJson enqueue_open(const std::string& path, bool select) override;
    void drain_open_results(
        const std::function<void(const std::string& cmd_id, const contracts::WebJson& result, const std::string& error)>& sink) override;

    // 幂等停机: 置关闭位、唤醒并 join worker; 析构自动调用。
    void stop();

    // 终态回执 id 查询(测试用): 未入队/未执行完返回 -1; 不进 web JSON。
    int exit_code_for(const std::string& cmd_id);
    // 待执行工作量(排队 + 在途, 测试用): 用于确定性等待 worker 排空。
    std::size_t pending_work_count() const;
#ifndef _WIN32
    // 测试用: 仍待回收的子进程数(防止回收表无限增长)。
    std::size_t pending_children_count() const;
#endif

private:
    struct Request {
        std::string id;
        std::string path;
        bool select = false;
    };
    struct Terminal {
        contracts::WebJson result;
        std::string error;
        int exit_code = -1;
    };

    void worker_loop();
    void execute_request(const Request& req);

    std::optional<bool> force_capable_;
    std::function<OpenPathAttempt(const std::string&, bool)> opener_;
    bool capable_;
    mutable std::mutex mu_;
    std::condition_variable cv_;
    std::deque<Request> queue_;
    std::mutex stop_mu_;
    bool stopped_ = false;
    std::atomic<bool> closing_{false};
    bool in_flight_ = false;
    std::thread worker_;
    std::map<std::string, Terminal> terminal_;
#ifndef _WIN32
    std::set<int> children_;
    std::map<int, std::string> child_cmd_;  // pid -> 回执 id(仅未回收子进程)
    void reap_children();
#endif
    std::atomic<std::uint64_t> next_id_{1};
};

}  // namespace auto_qb::app
