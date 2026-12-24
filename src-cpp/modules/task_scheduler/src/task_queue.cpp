#include "auto_qb/task_scheduler/task_queue.hpp"

namespace auto_qb::task_scheduler {

void TaskQueue::push(ScheduledTask task) {
    tasks_.push(std::move(task));
}

std::vector<ScheduledTask> TaskQueue::pop_due(std::chrono::steady_clock::time_point now, std::size_t limit) {
    std::vector<ScheduledTask> out;
    while (!tasks_.empty() && out.size() < limit && tasks_.top().due <= now) {
        out.push_back(std::move(const_cast<ScheduledTask&>(tasks_.top())));
        tasks_.pop();
    }
    return out;
}

}  // namespace auto_qb::task_scheduler