#pragma once

#include <atomic>
#include <cstdint>
#include <functional>
#include <map>
#include <mutex>
#include <optional>
#include <set>
#include <string>

#include "auto_qb/contracts/web_ports.hpp"
#include "web_routes.hpp"

namespace auto_qb::app {

// open_path 真实执行端口(对齐 Python infra/utils.open_path + open_path_isolated)。
//
// 能力判定: Windows 桌面会话恒有 Shell; POSIX 按平台取对应打开器探测(Linux xdg-open /
// macOS open); 容器/无头探测不到打开器即能力 false, 路由层即时 501。
// 执行体: Windows ShellExecuteW(open) 打开文件/目录; POSIX fork+execvp 打开器,
// 固定可执行名 + 单参数路径, 不经 shell 拼接。spawn 本身立即返回, 不等子进程退出。
//
// 终态回执对齐 Python: 成功 {ok:true, truth:{opened, select}}; 失败 {ok:false, error}。
// 回执入本端口内存表; drain_open_results 由主循环逐条交给 sink(单一写者口径)。
struct OpenPathAttempt {
    bool ok = false;
    std::string detail;  // 失败时的中文错误信息; 成功时为空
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
    contracts::WebJson enqueue_open(const std::string& path, bool select) override;
    void drain_open_results(
        const std::function<void(const std::string& cmd_id, const contracts::WebJson& result, const std::string& error)>& sink) override;

private:
    struct Terminal {
        contracts::WebJson result;
        std::string error;
    };

    std::optional<bool> force_capable_;
    std::function<OpenPathAttempt(const std::string&, bool)> opener_;
    bool capable_;
    std::mutex mu_;
    std::map<std::string, Terminal> terminal_;
#ifndef _WIN32
    std::set<int> children_;
    void reap_children();
#endif
    std::atomic<std::uint64_t> next_id_{1};
};

}  // namespace auto_qb::app
