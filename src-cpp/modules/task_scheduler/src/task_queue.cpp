#include "auto_qb/task_scheduler/task_queue.hpp"

#include <algorithm>
#include <cmath>

namespace auto_qb::task_scheduler {

namespace {
// 让位扫描上界系数（对齐 Python taskqueue._DEFER_SCAN_FACTOR）：让位是跳过不是执行，
// 扫描面以 max_tasks 的倍数封顶，免得整组让位时一轮 tick 把整条队列扫穿。
constexpr int kDeferScanFactor = 5;
}  // namespace

double TaskQueue::normalize_interval(double interval) {
    return std::max(1.0, interval);
}

void TaskQueue::add_task(Task task, double now, bool keep_progress) {
    if (!keep_progress) {
        task.resume_step.reset();
        task.retry_delay = 0.0;
    }
    task.interval = normalize_interval(task.interval);
    task.next_run = now;
    task.seq = next_seq_++;
    heap_.push_back(std::move(task));
    std::push_heap(heap_.begin(), heap_.end(), Compare{});
}

void TaskQueue::remove_for_hash(const std::string& hash) {
    heap_.erase(std::remove_if(heap_.begin(), heap_.end(),
                               [&](const Task& t) { return t.hash == hash; }),
                heap_.end());
    std::make_heap(heap_.begin(), heap_.end(), Compare{});
}

void TaskQueue::reschedule_retry(const std::string& name, const std::string& hash, double delay,
                                 std::optional<int> resume_step, int attempt, double now) {
    for (Task& task : heap_) {
        if (task.name != name || task.hash != hash) continue;
        task.next_run = now + std::max(0.0, delay);
        task.resume_step = resume_step;
        task.attempt = attempt;
        task.retry_delay = 0.0;
        break;
    }
    std::make_heap(heap_.begin(), heap_.end(), Compare{});
}

void TaskQueue::requeue(Task& task, double now) {
    const double delay = task.retry_delay;
    task.retry_delay = 0.0;
    if (delay > 0.0) {
        // 重试退避：按 backoff 推迟下次到期，保留断点（从失败动作续跑）。
        task.next_run = now + delay;
    } else {
        // 周期收尾：重置断点，按任务内置 interval 排期（下一轮从头执行）。
        task.resume_step.reset();
        task.next_run = now + task.interval;
    }
    ++task.run_count;
    heap_.push_back(std::move(task));
    std::push_heap(heap_.begin(), heap_.end(), Compare{});
}

int TaskQueue::run_due(double now, bool dry_run, int max_tasks,
                        std::function<std::optional<std::string>(const Task&)> defer_gate) {
    std::vector<Task> due;
    std::vector<Task> deferred;
    const int scan_cap = max_tasks <= 0 ? 0 : max_tasks * kDeferScanFactor;

    // 先快照到期批次：执行中途新入队的任务留到下一次 run_due。
    while (!heap_.empty()) {
        const Task& top = heap_.front();
        if (top.next_run > now) break;
        if (max_tasks > 0 && static_cast<int>(due.size()) >= max_tasks) break;
        if (scan_cap > 0 && static_cast<int>(due.size() + deferred.size()) >= scan_cap) break;

        std::pop_heap(heap_.begin(), heap_.end(), Compare{});
        Task task = std::move(heap_.back());
        heap_.pop_back();

        if (defer_gate) {
            const auto reason = defer_gate(task);
            if (reason.has_value() && !reason->empty()) {
                // 让位：本轮不执行、不占预算，以 next_run=now 回填（下一 run_due 再判）。
                task.next_run = now;
                deferred.push_back(std::move(task));
                continue;
            }
        }
        due.push_back(std::move(task));
    }

    for (Task& task : due) {
        bool keep = true;
        try {
            if (task.handler) keep = task.handler(task, dry_run);
        } catch (...) {
            // 任务级隔离：handler 抛异常等同于 REQUEUE（对齐 Python _run_one）。
            keep = true;
        }
        if (keep) {
            requeue(task, now);
        }
        // FINISHED：消亡，不再入队。
    }

    for (Task& task : deferred) {
        heap_.push_back(std::move(task));
        std::push_heap(heap_.begin(), heap_.end(), Compare{});
    }
    return static_cast<int>(due.size());
}

}  // namespace auto_qb::task_scheduler
