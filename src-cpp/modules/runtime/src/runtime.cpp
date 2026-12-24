#include "auto_qb/runtime/runtime.hpp"

#include <algorithm>
#include <cmath>

#include "auto_qb/platform/event_loop.hpp"
#include "auto_qb/platform/logging.hpp"

namespace auto_qb::runtime {

Runtime::Runtime(std::shared_ptr<const contracts::ConfigView> config, sync_pipeline::SyncPipeline& sync,
                 state_ledger::StateLedger& state)
    : config_(std::move(config)), sync_(sync), state_(state) {}

Runtime::Clock::time_point Runtime::now() const {
    return now_fn_ ? now_fn_() : Clock::now();
}

Runtime::Clock::time_point Runtime::next_tick_due(Clock::time_point last_due, std::chrono::milliseconds period,
                                                  Clock::time_point now) {
    if (period.count() <= 0) period = std::chrono::milliseconds(1);
    auto next = last_due + period;
    if (next <= now) {
        // Missed at least one whole frame: skip past now instead of bursting catch-up ticks.
        const auto behind = now - next;
        const auto skipped = behind / period + 1;
        next += skipped * period;
    }
    return next;
}

void Runtime::run_once(bool dry_run) {
    if (stopped_) return;
    const auto current = now();
    try {
        if (hooks_.command_line) hooks_.command_line();

        const bool sync_due = first_tick_ ||
                              std::chrono::duration<double>(current - last_sync_).count() >= config_->runtime->sync_interval;
        if (sync_due) {
            sync_.run_once(dry_run || config_->dry_run_configured);
            last_sync_ = current;
        }

        if (hooks_.task_line) hooks_.task_line();
        if (hooks_.micro_line) hooks_.micro_line();
    } catch (...) {
        // Even when a line throws, persist due state so a crash/retry does not lose prior progress.
        if (config_->runtime->state_save_interval > 0.0 &&
            (first_tick_ || std::chrono::duration<double>(current - last_state_save_).count() >=
                                config_->runtime->state_save_interval)) {
            state_.data()["schema_version"] = state_.schema_version();
            try {
                state_.save();
                last_state_save_ = current;
            } catch (...) {
            }
        }
        first_tick_ = false;
        ++ticks_;
        throw;
    }

    if (config_->runtime->state_save_interval > 0.0 &&
        (first_tick_ || std::chrono::duration<double>(current - last_state_save_).count() >=
                            config_->runtime->state_save_interval)) {
        state_.data()["schema_version"] = state_.schema_version();
        state_.save();
        last_state_save_ = current;
    }
    first_tick_ = false;
    ++ticks_;
}

void Runtime::run(int max_ticks, bool dry_run) {
    if (max_ticks == 1) {
        run_once(dry_run);
        return;
    }
    platform::EventLoop loop;
    const auto period = std::chrono::milliseconds(std::max<std::int64_t>(
        1, static_cast<std::int64_t>(std::llround(config_->runtime->main_tick * 1000.0))));
    std::function<void(Clock::time_point)> tick = [&](Clock::time_point due) {
        if (stopped_ || (max_ticks > 0 && ticks_ >= max_ticks)) {
            loop.stop();
            return;
        }
        try {
            run_once(dry_run);
        } catch (const std::exception& e) {
            platform::log_error(std::string("runtime tick failed: ") + e.what());
        }
        if (stopped_ || (max_ticks > 0 && ticks_ >= max_ticks)) {
            loop.stop();
            return;
        }
        const auto next_due = next_tick_due(due, period, now());
        loop.schedule_at(next_due, [&tick, next_due] { tick(next_due); });
    };
    const auto start_due = now();
    loop.schedule_at(start_due, [&tick, start_due] { tick(start_due); });
    loop.run();
}

void Runtime::stop() {
    stopped_ = true;
}

}  // namespace auto_qb::runtime