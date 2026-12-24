#include "auto_qb/platform/event_loop.hpp"

#include <utility>

namespace auto_qb::platform {

EventLoop::~EventLoop() {
    stop();
}

void EventLoop::post(std::function<void()> fn) {
    schedule_at(std::chrono::steady_clock::now(), std::move(fn));
}

void EventLoop::schedule_after(std::chrono::milliseconds delay, std::function<void()> fn) {
    schedule_at(std::chrono::steady_clock::now() + delay, std::move(fn));
}

void EventLoop::schedule_at(std::chrono::steady_clock::time_point due, std::function<void()> fn) {
    {
        std::lock_guard<std::mutex> lock(mutex_);
        if (stopping_) return;
        queue_.push(Item{due, seq_++, std::move(fn)});
    }
    cv_.notify_one();
}

void EventLoop::run() {
    {
        std::lock_guard<std::mutex> lock(mutex_);
        if (running_) return;
        running_ = true;
        stopping_ = false;
    }

    for (;;) {
        Item item;
        {
            std::unique_lock<std::mutex> lock(mutex_);
            for (;;) {
                // stop() is terminal for queued work: pending tasks are discarded, never run after stop.
                if (stopping_) {
                    queue_ = {};
                    running_ = false;
                    return;
                }
                if (queue_.empty()) {
                    cv_.wait(lock, [this] { return stopping_ || !queue_.empty(); });
                    continue;
                }
                const auto due = queue_.top().due;
                const auto now = std::chrono::steady_clock::now();
                if (due <= now) {
                    item = queue_.top();
                    queue_.pop();
                    break;
                }
                cv_.wait_until(lock, due, [this, due] {
                    return stopping_ || (!queue_.empty() && queue_.top().due < due);
                });
            }
        }
        if (item.fn) item.fn();
    }
}

void EventLoop::stop() {
    {
        std::lock_guard<std::mutex> lock(mutex_);
        stopping_ = true;
        queue_ = {};
    }
    cv_.notify_all();
}

bool EventLoop::running() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return running_;
}

}  // namespace auto_qb::platform