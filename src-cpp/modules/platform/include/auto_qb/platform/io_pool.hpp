#pragma once

#include <condition_variable>
#include <cstddef>
#include <deque>
#include <functional>
#include <mutex>
#include <thread>
#include <vector>

namespace auto_qb::platform {

// Bounded concurrency pool: fixed worker count, bounded queue, no unbounded growth.
class IoPool {
public:
    explicit IoPool(std::size_t threads = 2, std::size_t queue_capacity = 64);
    ~IoPool();

    IoPool(const IoPool&) = delete;
    IoPool& operator=(const IoPool&) = delete;

    bool submit(std::function<void()> task);
    void shutdown();

    [[nodiscard]] std::size_t thread_count() const { return workers_.size(); }
    [[nodiscard]] std::size_t capacity() const { return capacity_; }
    [[nodiscard]] std::size_t pending() const;

private:
    void worker_loop();

    std::vector<std::thread> workers_;
    std::size_t capacity_;
    mutable std::mutex mutex_;
    std::condition_variable cv_;
    std::deque<std::function<void()>> queue_;
    bool stopping_ = false;
};

}  // namespace auto_qb::platform