#include "auto_qb/platform/io_pool.hpp"

#include <condition_variable>
#include <deque>
#include <mutex>

namespace auto_qb::platform {

IoPool::IoPool(std::size_t threads, std::size_t queue_capacity)
    : capacity_(queue_capacity == 0 ? 1 : queue_capacity) {
    workers_.reserve(threads == 0 ? 1 : threads);
    for (std::size_t i = 0; i < (threads == 0 ? 1 : threads); ++i) {
        workers_.emplace_back([this] { worker_loop(); });
    }
}

IoPool::~IoPool() {
    shutdown();
}

bool IoPool::submit(std::function<void()> task) {
    {
        std::lock_guard<std::mutex> lock(mutex_);
        if (stopping_ || queue_.size() >= capacity_) return false;
        queue_.push_back(std::move(task));
    }
    cv_.notify_one();
    return true;
}

void IoPool::shutdown() {
    {
        std::lock_guard<std::mutex> lock(mutex_);
        if (stopping_) return;
        stopping_ = true;
    }
    cv_.notify_all();
    for (auto& worker : workers_) {
        if (worker.joinable()) worker.join();
    }
    workers_.clear();
}

std::size_t IoPool::pending() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return queue_.size();
}

void IoPool::worker_loop() {
    for (;;) {
        std::function<void()> task;
        {
            std::unique_lock<std::mutex> lock(mutex_);
            cv_.wait(lock, [this] { return stopping_ || !queue_.empty(); });
            if (stopping_ && queue_.empty()) return;
            task = std::move(queue_.front());
            queue_.pop_front();
        }
        if (!task) continue;
        try {
            task();
        } catch (...) {
            // One failing task must not terminate the worker or poison shutdown.
        }
    }
}

}  // namespace auto_qb::platform