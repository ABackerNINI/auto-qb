#include "auto_qb/webui/traffic_stream_hub.hpp"

#include <algorithm>
#include <chrono>
#include <thread>
#include <typeinfo>
#include <utility>

namespace auto_qb::webui {

// ---------------------------------------------------------------------------
// TrafficStreamHub
// ---------------------------------------------------------------------------

std::shared_ptr<TrafficStreamHub::Subscription> TrafficStreamHub::subscribe(
    const std::string& scope) {
    auto channel = std::make_shared<Channel>(scope);
    {
        std::lock_guard<std::mutex> lock(mutex_);
        channels_[scope].push_back(channel);
    }
    auto subscription = std::make_shared<Subscription>();
    subscription->hub_ = weak_from_this();
    subscription->channel_ = channel;
    subscription->scope_ = scope;
    return subscription;
}

void TrafficStreamHub::unsubscribe(
    const std::string& scope, const std::shared_ptr<Channel>& channel) {
    if (!channel) return;
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = channels_.find(scope);
    if (it == channels_.end()) return;
    auto& queues = it->second;
    queues.erase(std::remove(queues.begin(), queues.end(), channel), queues.end());
    if (queues.empty()) {
        channels_.erase(it);
        seq_.erase(scope);  // next connection starts seq back at 1.
    }
}

std::size_t TrafficStreamHub::total_subs() const {
    std::lock_guard<std::mutex> lock(mutex_);
    std::size_t total = 0;
    for (const auto& [scope, queues] : channels_) total += queues.size();
    return total;
}

std::size_t TrafficStreamHub::scope_subs(const std::string& scope) const {
    std::lock_guard<std::mutex> lock(mutex_);
    auto it = channels_.find(scope);
    return it == channels_.end() ? 0 : it->second.size();
}

std::size_t TrafficStreamHub::publish(const WebJson& batch) {
    std::lock_guard<std::mutex> lock(mutex_);
    if (!batch.is_object()) return 0;
    std::size_t hit = 0;
    for (const auto& [scope, queues] : channels_) {
        if (!batch.contains(scope)) continue;
        const WebJson& points = batch.at(scope);
        if (!points.is_array()) continue;
        std::uint64_t& seq = seq_[scope];
        ++seq;
        for (const auto& channel : queues) {
            WebJson frame = WebJson::object(
                {{"seq", seq}, {"scope", scope}, {"points", points}});
            if (channel->push(std::move(frame))) ++hit;
        }
    }
    return hit;
}

// ---------------------------------------------------------------------------
// TrafficStreamProbe
// ---------------------------------------------------------------------------

bool TrafficStreamProbe::valid_scope(const std::string& scope) {
    return scope == "global" || scope.rfind("torrent:", 0) == 0;
}

TrafficStreamProbe::TrafficStreamProbe(
    std::shared_ptr<TrafficStreamHub> hub,
    std::function<double()> clock,
    std::function<int(const WebJson&)> publish,
    std::function<void(double)> sleeper)
    : hub_(std::move(hub)),
      clock_(std::move(clock)),
      publish_(std::move(publish)),
      sleeper_(std::move(sleeper)) {}

TrafficStreamProbe::~TrafficStreamProbe() { stop(); }

double TrafficStreamProbe::now() const {
    if (clock_) return clock_();
    // Wall-clock epoch seconds, aligned with Python time.time() (the e2e
    // harness multiplies this by 1000 to compare against Date.now()).
    return std::chrono::duration<double>(
               std::chrono::system_clock::now().time_since_epoch())
        .count();
}

TrafficStreamProbe::WebJson TrafficStreamProbe::start(const PumpConfig& cfg) {
    WebJson rejection;
    if (!valid_scope(cfg.scope)) {
        rejection = WebJson::object(
            {{"ok", false},
             {"error", "scope must be global|torrent:<hash>"}});
        return rejection;
    }
    if (cfg.si < 0.1 || cfg.si > 600.0 || cfg.ttl_s <= 0.0) {
        rejection = WebJson::object(
            {{"ok", false},
             {"error", "si must be in [0.1, 600] and ttl_s > 0"}});
        return rejection;
    }

    // The whole stop-old -> join -> swap-slot -> start-new sequence runs under
    // op_mutex_ so two concurrent HTTP callers cannot join worker_ twice (UB).
    // The pump worker never takes op_mutex_.
    std::lock_guard<std::mutex> op_lock(op_mutex_);
    {
        std::lock_guard<std::mutex> lock(mutex_);
        if (worker_.joinable()) stop_flag_.store(true);
    }
    wake_.notify_one();
    if (worker_.joinable()) worker_.join();

    {
        std::lock_guard<std::mutex> lock(mutex_);
        stop_flag_.store(false);
        State state;
        state.cfg = cfg;
        active_ = state;
        done_ = std::nullopt;
        worker_ = std::thread(&TrafficStreamProbe::run, this, state);
    }

    return WebJson::object({{"ok", true},
                            {"running", true},
                            {"scope", cfg.scope},
                            {"si", cfg.si},
                            {"steps", cfg.steps}});
}

void TrafficStreamProbe::stop() {
    std::lock_guard<std::mutex> op_lock(op_mutex_);
    {
        std::lock_guard<std::mutex> lock(mutex_);
        stop_flag_.store(true);
        active_.reset();
        done_.reset();
    }
    wake_.notify_one();
    if (worker_.joinable()) worker_.join();
}

void TrafficStreamProbe::run(State state) {
    const double deadline = now() + state.cfg.ttl_s;
    double t = state.cfg.t0;

    while (!stop_flag_.load()) {
        WebJson point = WebJson::object(
            {{"t", t}, {"dl", state.cfg.dl}, {"up", state.cfg.up}});
        WebJson batch = WebJson::object(
            {{state.cfg.scope, WebJson::array({std::move(point)})}});

        int hit = -1;
        std::string err;
        try {
            if (publish_) {
                hit = publish_(batch);
            } else {
                hit = static_cast<int>(hub_->publish(batch));
            }
        } catch (const std::exception& error) {
            err = std::string(typeid(error).name()) + ": " + error.what();
        } catch (...) {
            err = "unknown publish error";
        }

        ++state.pushed;
        state.last_t = t;
        state.last_push_at = now();
        state.last_hit = hit;
        state.last_err = err;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            active_ = state;
        }

        if (state.cfg.steps > 0 && state.pushed >= state.cfg.steps) break;
        if (now() >= deadline) break;

        if (sleeper_) {
            sleeper_(state.cfg.si);
        } else {
            std::unique_lock<std::mutex> lock(mutex_);
            wake_.wait_for(lock, std::chrono::duration<double>(state.cfg.si),
                           [&] { return stop_flag_.load(); });
        }
        t += state.cfg.si;
    }

    std::lock_guard<std::mutex> lock(mutex_);
    if (active_ && active_->cfg.scope == state.cfg.scope) {
        done_ = active_;
        active_.reset();
    }
}

TrafficStreamProbe::WebJson TrafficStreamProbe::status() const {
    std::optional<State> snapshot;
    bool running = false;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        if (active_) {
            snapshot = active_;
            running = true;
        } else if (done_) {
            snapshot = done_;
        }
    }
    if (!snapshot) {
        return WebJson::object({{"running", false}});
    }

    const PumpConfig& cfg = snapshot->cfg;
    const std::size_t subs = hub_ ? hub_->total_subs() : 0;
    const std::size_t scope_subs =
        hub_ ? hub_->scope_subs(cfg.scope) : 0;

    return WebJson::object({{"running", running},
                            {"scope", cfg.scope},
                            {"si", cfg.si},
                            {"steps", cfg.steps},
                            {"pushed", snapshot->pushed},
                            {"last_t", snapshot->last_t},
                            {"last_push_at", snapshot->last_push_at},
                            {"last_hit", snapshot->last_hit},
                            {"last_err", snapshot->last_err},
                            {"subs", subs},
                            {"scope_subs", scope_subs}});
}

}  // namespace auto_qb::webui
