#pragma once

#include <chrono>
#include <condition_variable>
#include <functional>
#include <mutex>
#include <queue>
#include <thread>
#include <vector>

namespace auto_qb::platform {

class EventLoop {
public:
    EventLoop() = default;
    ~EventLoop();

    EventLoop(const EventLoop&) = delete;
    EventLoop& operator=(const EventLoop&) = delete;

    void post(std::function<void()> fn);
    void schedule_after(std::chrono::milliseconds delay, std::function<void()> fn);
    void schedule_at(std::chrono::steady_clock::time_point due, std::function<void()> fn);
    void run();
    void stop();
    [[nodiscard]] bool running() const;

private:
    struct Item {
        std::chrono::steady_clock::time_point due;
        std::uint64_t seq = 0;
        std::function<void()> fn;
    };
    struct Compare {
        bool operator()(const Item& a, const Item& b) const {
            if (a.due != b.due) return a.due > b.due;
            return a.seq > b.seq;
        }
    };

    mutable std::mutex mutex_;
    std::condition_variable cv_;
    std::priority_queue<Item, std::vector<Item>, Compare> queue_;
    std::uint64_t seq_ = 0;
    bool running_ = false;
    bool stopping_ = false;
};

}  // namespace auto_qb::platform