#pragma once

#include <cstddef>
#include <functional>
#include <optional>
#include <string>
#include <vector>

namespace auto_qb::task_scheduler {

// 与 Python `auto_qb.core.taskqueue.Task` 对齐的调度任务（批次 3：仅 interval 规则任务所需字段）。
//
// handler 返回 true = REQUEUE（周期任务继续）；false = FINISHED（本轮消亡，不再入队）。
struct Task {
    std::string kind;
    std::string name;
    std::string hash;
    double next_run = 0.0;    // epoch 秒，到期才执行
    double interval = 0.0;    // 周期（秒）；<=0 归一化为 1（每 tick 级别）
    std::optional<int> resume_step;  // 断点（Python resume_index）；nullopt = 下次从头执行
    int attempt = 0;
    double retry_delay = 0.0;  // 本次 requeue 的推迟秒数；>0 时下一次到期 = now + delay 并保留断点
    int run_count = 0;
    std::function<bool(Task&, bool /*dry_run*/)> handler;
    long long seq = 0;  // 入队序号：同 next_run 时按 FIFO 兜底（仅内部排程用）。
};

// 单写线程时间优先最小堆队列，对齐 Python `TaskQueue`：生命周期只有 入队(add_task) 与
// 到期执行收尾(run_due) 两个动词。无锁：仅主循环线程修改队列结构（黄金法则 5）。
class TaskQueue {
public:
    // 入队：next_run=now；interval 归一化 max(1.0, interval)；默认重置断点/retry_delay，
    // keep_progress=true 时保留断点（仅供等待异步完成的子任务恢复 origin）。
    void add_task(Task task, double now, bool keep_progress = false);

    // 弹出到期批次并逐个执行；返回**实际执行**的任务数。
    //   - max_tasks<=0 不限预算（内部语义，与配置侧 >=1 校验无关）。
    //   - defer_gate 可选钩子：返回非空原因串 = 本轮让位（不执行、不占预算），以 next_run=now 回填。
    //     批次 3 未接线（调用方传 nullptr）；对齐缺口见 ARCHITECTURE.md。
    //   - 执行中途新入队的任务留到下一次 run_due（先快照到期批次再逐个跑）。
    int run_due(double now, bool dry_run = false, int max_tasks = 0,
                std::function<std::optional<std::string>(const Task&)> defer_gate = nullptr);

    [[nodiscard]] std::size_t size() const { return heap_.size(); }

    // 清空队列（L2 重建/配置更换时丢弃调度与重试挂起）。
    void clear() { heap_.clear(); }

    // 按身份（任务 hash）移除堆内任务（种子删除/规则失效时清理；避免 registry 与堆脱节后重复入队）。
    void remove_for_hash(const std::string& hash);

    // 按 name+hash 定位堆内任务，按重试退避重排（next_run=now+delay，保留断点/attempt）；
    // 供规则引擎在批量回执失败后，把已按周期重入队的任务改回退避排期。
    void reschedule_retry(const std::string& name, const std::string& hash, double delay,
                          std::optional<int> resume_step, int attempt, double now);

    // 堆内任务快照（测试/诊断用；顺序为堆序，不保证到期时间有序）。
    [[nodiscard]] const std::vector<Task>& tasks() const { return heap_; }

private:
    struct Compare {
        bool operator()(const Task& a, const Task& b) const {
            if (a.next_run != b.next_run) return a.next_run > b.next_run;
            return a.seq > b.seq;
        }
    };
    std::vector<Task> heap_;
    long long next_seq_ = 0;

    static double normalize_interval(double interval);
    // 周期任务收尾：retry_delay>0 按 backoff 推迟并保留断点；否则按 interval 排期并重置断点。
    void requeue(Task& task, double now);
};

}  // namespace auto_qb::task_scheduler
