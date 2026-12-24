#pragma once

#include <atomic>
#include <chrono>
#include <functional>
#include <memory>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"

namespace auto_qb::rules {

class RuleEngine : public contracts::StageVisitor {
public:
    using Clock = std::chrono::steady_clock;
    RuleEngine(std::shared_ptr<const contracts::ConfigView> config, contracts::TorrentReadModel& store,
               contracts::WriteActionsPort& writes);

    void on_torrent_added(const contracts::TorrentAdded& stage) override;
    void set_clock(std::function<Clock::time_point()> clock) { now_fn_ = std::move(clock); }

    [[nodiscard]] int applied_actions() const { return applied_actions_; }

    // Pure parsers exposed for table-driven tests.
    static bool matches_size(const std::string& condition, std::int64_t size);
    static bool matches_assignment(const std::string& expression, std::int64_t size);

private:
    std::shared_ptr<const contracts::ConfigView> config_;
    contracts::TorrentReadModel& store_;
    contracts::WriteActionsPort& writes_;
    std::function<Clock::time_point()> now_fn_;
    std::unordered_set<std::string> executed_;
    std::unordered_map<std::string, Clock::time_point> last_run_;
    int applied_actions_ = 0;
};

}  // namespace auto_qb::rules