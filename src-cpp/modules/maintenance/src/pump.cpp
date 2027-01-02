#include "auto_qb/maintenance/pump.hpp"

#include <chrono>
#include <iterator>

#include "auto_qb/maintenance/module.hpp"

namespace auto_qb::maintenance {

namespace {
constexpr std::size_t kDefaultBudget = 20;
constexpr std::size_t kMaxBudget = 100;

double steady_now_seconds() {
    const auto now = std::chrono::steady_clock::now();
    return std::chrono::duration<double>(now.time_since_epoch()).count();
}
}  // namespace

MaintenancePump::MaintenancePump(std::function<std::shared_ptr<const contracts::ConfigView>()> config,
                                 contracts::TorrentReadModel& torrents, MaintenanceModule& module,
                                 Clock clock)
    : config_(std::move(config)), torrents_(torrents), module_(module), clock_(std::move(clock)) {}

MaintenancePumpStatus MaintenancePump::status() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return status_;
}

void MaintenancePump::run_round(bool dry_run, bool forced) {
    (void)forced;
    const double started = clock_ ? clock_() : steady_now_seconds();

    std::lock_guard<std::mutex> lock(mutex_);
    status_.running = true;
    status_.evaluated = status_.acted = status_.skipped = 0;
    status_.global_tasks = status_.cleaned = 0;

    const auto cfg = config_ ? config_() : nullptr;
    const auto snap = torrents_.snapshot();
    if (!cfg || !snap || snap->empty()) {
        status_.last_reason = (!snap || snap->empty()) ? "no_snapshot" : "no_config";
        status_.last_duration_ms = 0.0;
        status_.running = false;
        status_.last_run_at = started;
        last_run_at_ = started;
        return;
    }

    std::size_t budget = kDefaultBudget;
    if (cfg->runtime) {
        const int raw = cfg->runtime->max_tasks_per_tick;
        if (raw >= 1 && static_cast<std::size_t>(raw) <= kMaxBudget) {
            budget = static_cast<std::size_t>(raw);
        }
    }

    // 游标按种子 id 定位: 快照增删不按行号漂移; id 已删除则回到起点。
    auto it = snap->begin();
    if (!cursor_id_.empty()) {
        for (; it != snap->end(); ++it) {
            if (it->id == cursor_id_) break;
        }
        if (it == snap->end()) it = snap->begin();
    }

    std::size_t processed = 0;
    while (processed < budget && it != snap->end()) {
        const auto& id = it->id;
        // 既有维护链: dry-run 零写与四段门禁原样在内部分支, 泵只做节流/分批/计数。
        const bool acted = module_.handle_maintenance(id, dry_run, false);
        ++status_.evaluated;
        if (acted) ++status_.acted; else ++status_.skipped;
        ++it;
        ++processed;
    }
    if (it == snap->end()) {
        cursor_id_.clear();
    } else {
        cursor_id_ = it->id;
    }

    // 全局标签清理: 同 interval 节奏, 配置非空才注册(对齐 Python _register_global_tasks)。
    if (!cfg->delete_tags.empty()) {
        ++status_.global_tasks;
        status_.cleaned += module_.handle_delete_tags(dry_run);
    }
    if (!cfg->delete_tags_if_has_no_torrents.empty()) {
        ++status_.global_tasks;
        status_.cleaned += module_.handle_delete_tags_if_has_no_torrents(dry_run);
    }

    const double finished = clock_ ? clock_() : steady_now_seconds();
    status_.last_duration_ms = (finished - started) * 1000.0;
    status_.last_reason = "ok";
    status_.running = false;
    status_.last_run_at = started;
    last_run_at_ = started;
}

void MaintenancePump::tick(bool dry_run) {
    const double now = clock_ ? clock_() : steady_now_seconds();
    const auto cfg = config_ ? config_() : nullptr;
    double interval = 60.0;
    if (cfg && cfg->runtime) interval = cfg->runtime->interval;
    if (interval <= 0.0) interval = 60.0;

    if (last_run_at_ > 0.0 && now - last_run_at_ < interval) {
        std::lock_guard<std::mutex> lock(mutex_);
        status_.last_reason = "interval_not_elapsed";
        status_.evaluated = status_.acted = status_.skipped = 0;
        status_.global_tasks = status_.cleaned = 0;
        return;
    }
    run_round(dry_run, false);
}

void MaintenancePump::trigger_once(bool dry_run) {
    run_round(dry_run, true);
}

void MaintenancePump::note_queue_rebuilt() {
    std::lock_guard<std::mutex> lock(mutex_);
    ++status_.rebuilt;
    last_run_at_ = 0.0;   // 解除 interval 节流: 下一拍立即到期重跑全局清理
    cursor_id_.clear();   // 游标回到起点, 按新配置重扫
}

}  // namespace auto_qb::maintenance
