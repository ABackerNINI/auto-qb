#pragma once

#include <cstddef>
#include <functional>
#include <memory>
#include <mutex>
#include <string>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"

namespace auto_qb::maintenance {

class MaintenanceModule;

// 定时泵一次轮询的可观测结果(只读快照)。
struct MaintenancePumpStatus {
    double last_run_at = 0.0;        // 最近一次到期轮询的时钟秒; 0 = 从未运行
    double last_duration_ms = 0.0;   // 最近一轮处理耗时(毫秒)
    std::size_t evaluated = 0;      // 最近一轮处理的种子数
    std::size_t acted = 0;          // 最近一轮至少触发一次写动作的种子数
    std::size_t skipped = 0;        // 最近一轮被门禁/去重跳过的种子数
    std::size_t global_tasks = 0;   // 最近一轮触发的全局清理 handler 数
    std::size_t cleaned = 0;         // 最近一轮全局清理移除/命中的标签数
    std::size_t rebuilt = 0;         // queue_rebuilt 通知次数(泵节流/游标被重置)
    std::string last_reason;        // 最近一次 tick 的结论: ok / interval_not_elapsed / no_snapshot
    bool running = false;           // 当前是否在一轮处理中(单写线程内恒 false, 留作观测位)
};

// HR/标签自动维护的主循环定时泵(对齐 Python maintenance 模块的 interval 节奏)。
//
// 主循环 task_line 每 tick 调用一次 tick(); 泵自带节流: 未到 runtime.interval 不触发;
// 到期后按 runtime.max_tasks_per_tick 预算分批遍历快照, 不阻塞主循环。逐种子维护仍走
// 既有 MaintenanceModule::handle_maintenance(dry-run 零写与四段门禁原样沿用, 泵不新增写路径)。
// 同批到期还会按配置触发两个全局清理 handler(delete_tags /
// delete_tags_if_has_no_torrents), 节奏同为 runtime.interval。
//
// 时钟可注入(测试推进假时钟); 生产用单调时钟。状态经 mutex 出快照, 供 HTTP worker 只读。
class MaintenancePump {
public:
    using Clock = std::function<double()>;

    MaintenancePump(std::function<std::shared_ptr<const contracts::ConfigView>()> config,
                    contracts::TorrentReadModel& torrents, MaintenanceModule& module,
                    Clock clock = {});

    // 主循环 tick: 到期则按预算推进一轮; 未到点直接返回(记 interval_not_elapsed)。
    void tick(bool dry_run);
    // 订阅/手动触发: 忽略节流立即推进一轮(对齐 Python on_change / 显式重检)。
    void trigger_once(bool dry_run);

    // queue_rebuilt 通知: 配置 L2 重建后重置节流与种子游标, 使下一拍按新配置重跑全局清理
    // (对齐 Python 泵任务重入队); 不改写任何种子状态, dry-run 门禁仍在写动作链内。
    void note_queue_rebuilt();

    // 线程安全: 返回状态快照拷贝, 调用方不持有跨线程引用。
    [[nodiscard]] MaintenancePumpStatus status() const;

private:
    void run_round(bool dry_run, bool forced);

    std::function<std::shared_ptr<const contracts::ConfigView>()> config_;
    contracts::TorrentReadModel& torrents_;
    MaintenanceModule& module_;
    Clock clock_;

    mutable std::mutex mutex_;
    MaintenancePumpStatus status_;
    std::string cursor_id_;   // 按种子 id 定位游标: 快照增删不漂移
    double last_run_at_ = 0.0;
};

}  // namespace auto_qb::maintenance
