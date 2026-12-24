#pragma once

#include <chrono>
#include <functional>
#include <queue>
#include <string>
#include <vector>

#include "auto_qb/contracts/ports.hpp"

namespace auto_qb::task_scheduler {

struct ScheduledTask {
    std::string id;
    std::chrono::steady_clock::time_point due;
    std::function<void()> fn;
};

class TaskQueue : public contracts::TaskQueuePort {
public:
    void push(ScheduledTask task);
    std::vector<ScheduledTask> pop_due(std::chrono::steady_clock::time_point now, std::size_t limit);
    [[nodiscard]] std::size_t size() const { return tasks_.size(); }

private:
    struct Compare {
        bool operator()(const ScheduledTask& a, const ScheduledTask& b) const { return a.due > b.due; }
    };
    std::priority_queue<ScheduledTask, std::vector<ScheduledTask>, Compare> tasks_;
};

}  // namespace auto_qb::task_scheduler