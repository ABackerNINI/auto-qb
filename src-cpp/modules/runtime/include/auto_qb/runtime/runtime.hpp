#pragma once

#include <chrono>
#include <functional>
#include <memory>

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/platform/event_loop.hpp"
#include "auto_qb/state_ledger/state.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"

namespace auto_qb::runtime {

struct RuntimeHooks {
    std::function<void()> command_line;
    std::function<void()> task_line;
    std::function<void()> micro_line;
};

class Runtime {
public:
    using Clock = std::chrono::steady_clock;
    Runtime(std::shared_ptr<const contracts::ConfigView> config, sync_pipeline::SyncPipeline& sync,
            state_ledger::StateLedger& state);

    RuntimeHooks& hooks() { return hooks_; }
    void set_clock(std::function<Clock::time_point()> clock) { now_fn_ = std::move(clock); }

    void run_once(bool dry_run);
    // max_ticks < 0 means run until stop()/signal; max_ticks == 1 is the --once path.
    void run(int max_ticks, bool dry_run);
    void stop();
    // Wake the main-loop event loop from HTTP threads. Callbacks run only on
    // the main loop thread, preserving the single-writer invariant.
    void post(std::function<void()> fn) { loop_.post(std::move(fn)); }

    // Fixed-cadence helper: next due = last due + period, skipping missed frames.
    static Clock::time_point next_tick_due(Clock::time_point last_due, std::chrono::milliseconds period,
                                           Clock::time_point now);
    [[nodiscard]] int ticks() const { return ticks_; }

private:
    Clock::time_point now() const;

    std::shared_ptr<const contracts::ConfigView> config_;
    sync_pipeline::SyncPipeline& sync_;
    state_ledger::StateLedger& state_;
    RuntimeHooks hooks_;
    std::function<Clock::time_point()> now_fn_;
    platform::EventLoop loop_;
    Clock::time_point last_sync_{};
    Clock::time_point last_state_save_{};
    bool first_tick_ = true;
    bool stopped_ = false;
    int ticks_ = 0;
};

}  // namespace auto_qb::runtime