// D12 采样窗口算法(纯逻辑, 可注入序列单测): 逐网卡差分、采集服务快照差分、缺口/不完整窗口、
// 日界只进不退、睡眠、日内由无到有/由有到无、7 天网卡记忆。不含 Windows 头。
#pragma once

#include <cstdint>
#include <functional>
#include <map>
#include <string>
#include <vector>

#include "gtm/day_series.hpp"
#include "gtm/events.hpp"
#include "gtm/state.hpp"

namespace gtm {

struct NicCounters {
    std::map<std::string, NicCounter> counters;
    bool ok = true;
    std::string error;
};

struct CollectorQuery {
    bool installed = false;
    bool ok = false;
    Snapshot snapshot{};
    std::string error;
};

struct Clock {
    std::function<double()> wall;  // Unix epoch 秒
    std::function<double()> mono;  // 单调秒
};

struct SampleOutcome {
    std::uint64_t delta_total_up = 0;
    std::uint64_t delta_total_down = 0;
    std::uint64_t delta_wan_up = 0;
    std::uint64_t delta_wan_down = 0;
    std::uint64_t delta_lan_up = 0;
    std::uint64_t delta_lan_down = 0;
    bool gap_window = false;
    std::string gap_reason;
    bool incomplete_window = false;
    bool day_rolled = false;
    bool clock_rollback = false;
    double dt_seconds = 0.0;
    bool wan_available = false;
    std::vector<std::string> warnings;
    DayRow day_row;
};

class Sampler {
public:
    using NicProvider = std::function<NicCounters()>;
    using CollectorProvider = std::function<CollectorQuery()>;
    using Logger = std::function<void(const std::string&)>;

    Sampler(Clock clock, NicProvider nic_provider, CollectorProvider collector_provider,
            Logger logger = nullptr);

    // 执行一次采样窗口, 更新 state, 返回本窗口增量与当日行。
    // imported = 当日行是否带 imported 标记(由存储层透传, 避免采样层读盘)。
    SampleOutcome sample_once(State& state, double interval_hint_s = 5.0,
                              std::uint64_t rate_warn_bps = 1024ULL * 1024ULL * 1024ULL,
                              bool imported = false);

private:
    Clock clock_;
    NicProvider nic_provider_;
    CollectorProvider collector_provider_;
    Logger logger_;
    bool first_sample_in_process_ = true;

    void log(const std::string& message) const;
    double monotonic_now() const;
    double wall_now() const;
    double compute_dt(const State& state, double wall, double mono) const;
    bool day_transition(State& state, double wall, SampleOutcome& outcome) const;
    void diff_nic_counters(State& state, const NicCounters& counters, double wall,
                           double interval_hint_s, std::uint64_t rate_warn_bps,
                           SampleOutcome& outcome) const;
};

}  // namespace gtm
