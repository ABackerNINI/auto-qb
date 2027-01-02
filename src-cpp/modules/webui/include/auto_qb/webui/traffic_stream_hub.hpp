#pragma once

#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <deque>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <thread>
#include <vector>

#include "auto_qb/contracts/web_ports.hpp"

namespace auto_qb::webui {

// Per-scope SSE subscription registry and frame fanout for the E2E traffic
// probe. Mirrors Python runtime_stream.py `_traffic_subs`,
// `subscribe_traffic_stream`, `unsubscribe_traffic_stream`,
// `publish_traffic_batch` and the two subscriber-count accessors. The hub only
// touches its own mutex-protected state; it never queues tasks or touches the
// main-loop state file (golden rule 5).
class TrafficStreamHub : public std::enable_shared_from_this<TrafficStreamHub> {
public:
    using WebJson = contracts::WebJson;

    // One per-connection queue. Multiple connections to the same scope each
    // hold their own Channel; frames are copied into every queue (no stealing).
    class Channel {
    public:
        explicit Channel(std::string scope) : scope_(std::move(scope)) {}

        // Returns false when the queue is full and the frame is dropped (the
        // caller does not count the queue as hit in that case).
        bool push(WebJson frame) {
            std::lock_guard<std::mutex> lock(mutex_);
            if (queue_.size() >= kMaxPending) return false;
            queue_.push_back(std::move(frame));
            return true;
        }

        std::optional<WebJson> pop() {
            std::lock_guard<std::mutex> lock(mutex_);
            if (queue_.empty()) return std::nullopt;
            WebJson frame = std::move(queue_.front());
            queue_.pop_front();
            return frame;
        }

    private:
        static constexpr std::size_t kMaxPending = 200;
        std::mutex mutex_;
        std::deque<WebJson> queue_;
        std::string scope_;
    };

    class Subscription {
    public:
        Subscription() = default;
        Subscription(const Subscription&) = delete;
        Subscription& operator=(const Subscription&) = delete;
        ~Subscription() {
            if (auto hub = hub_.lock()) {
                hub->unsubscribe(scope_, channel_.lock());
            }
        }

        std::shared_ptr<Channel> channel() const { return channel_.lock(); }

    private:
        friend class TrafficStreamHub;
        std::weak_ptr<TrafficStreamHub> hub_;
        std::weak_ptr<Channel> channel_;
        std::string scope_;
    };

    std::shared_ptr<Subscription> subscribe(const std::string& scope);
    void unsubscribe(const std::string& scope,
                     const std::shared_ptr<Channel>& channel);

    std::size_t total_subs() const;
    std::size_t scope_subs(const std::string& scope) const;

    // Batch shape: {scope: [ {t, dl, up}, ... ]}. Claims a per-scope monotonic
    // seq on dispatch and returns the number of queues that accepted the
    // batch. Missing scope keys are untouched; a non-array value for a known
    // scope is dropped rather than thrown.
    std::size_t publish(const WebJson& batch);

private:
    mutable std::mutex mutex_;
    std::map<std::string, std::vector<std::shared_ptr<Channel>>> channels_;
    std::map<std::string, std::uint64_t> seq_;
};

// Pump configuration accepted by the probe start mode. Defaults mirror the
// Python ui_harness probe (PUMP_UP_DEFAULT=1000, PUMP_DL_DEFAULT=2000,
// si=1.5, t0=0.0, steps=0, ttl_s=45.0).
struct PumpConfig {
    std::string scope = "global";
    double si = 1.5;
    double t0 = 0.0;
    int steps = 0;
    int up = 1000;
    int dl = 2000;
    double ttl_s = 45.0;
};

// Harness-only single-slot pump state machine. One active pump at a time; a
// fresh start stops and joins the previous worker. The worker only writes the
// hub and its own probe state; it never touches the main task queue or state
// file. The worker is always joined on stop / replacement / destruction (no
// detached thread left behind).
class TrafficStreamProbe {
public:
    using WebJson = contracts::WebJson;

    // publish seam: returns the number of queues accepted; throw to signal a
    // publish failure (mirrors a hub exception). sleeper seam: blocks for one
    // cadence; injectable so tests do not depend on wall-clock sleeps.
    TrafficStreamProbe(
        std::shared_ptr<TrafficStreamHub> hub,
        std::function<double()> clock = {},
        std::function<int(const WebJson&)> publish = {},
        std::function<void(double)> sleeper = {});
    ~TrafficStreamProbe();
    TrafficStreamProbe(const TrafficStreamProbe&) = delete;
    TrafficStreamProbe& operator=(const TrafficStreamProbe&) = delete;

    static bool valid_scope(const std::string& scope);

    // Validates and starts a pump. Returns the Python-aligned response body:
    // {ok:false, error: ...} on rejection or
    // {ok:true, running:true, scope, si, steps} on acceptance.
    WebJson start(const PumpConfig& cfg);
    void stop();
    WebJson status() const;

private:
    struct State {
        PumpConfig cfg;
        int pushed = 0;
        double last_t = 0.0;
        double last_push_at = 0.0;
        int last_hit = -1;
        std::string last_err;
    };

    void run(State state);
    double now() const;

    std::shared_ptr<TrafficStreamHub> hub_;
    std::function<double()> clock_;
    std::function<int(const WebJson&)> publish_;
    std::function<void(double)> sleeper_;
    // Serializes the whole "stop old worker -> join -> swap slot -> start new"
    // sequence across concurrent start/stop callers. The pump worker never
    // takes this lock (it only touches mutex_-protected state), so no deadlock.
    std::mutex op_mutex_;
    mutable std::mutex mutex_;
    std::optional<State> active_;
    std::optional<State> done_;
    std::thread worker_;
    std::atomic<bool> stop_flag_{false};
    std::condition_variable wake_;
};

}  // namespace auto_qb::webui
