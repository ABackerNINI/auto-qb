#include "gtm/sampler.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <limits>
#include <utility>

#include "gtm/file_io.hpp"

namespace gtm {
namespace {

constexpr double kNicBaseTtlDays = 7.0;
constexpr double kMaxRestartWallFallbackS = 7.0 * 86400.0;
constexpr double kRateWarnDtClampFactor = 3.0;

std::chrono::system_clock::time_point from_epoch(double seconds) {
    return std::chrono::system_clock::time_point(std::chrono::duration_cast<std::chrono::system_clock::duration>(
        std::chrono::duration<double>(seconds)));
}

std::uint64_t sub_clamped(std::uint64_t cur, std::uint64_t prev) {
    return cur >= prev ? cur - prev : 0;
}

std::uint64_t saturating_add(std::uint64_t a, std::uint64_t b) {
    return a > std::numeric_limits<std::uint64_t>::max() - b ? std::numeric_limits<std::uint64_t>::max() : a + b;
}

}  // namespace

Sampler::Sampler(Clock clock, NicProvider nic_provider, CollectorProvider collector_provider, Logger logger)
    : clock_(std::move(clock)),
      nic_provider_(std::move(nic_provider)),
      collector_provider_(std::move(collector_provider)),
      logger_(std::move(logger)) {}

void Sampler::log(const std::string& message) const {
    if (logger_) {
        logger_(message);
    }
}

double Sampler::monotonic_now() const {
    if (clock_.mono) return clock_.mono();
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

double Sampler::wall_now() const {
    if (clock_.wall) return clock_.wall();
    return std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
}

double Sampler::compute_dt(const State& state, const double wall, const double mono) const {
    if (state.last_sample_wall <= 0.0) {
        return 0.0;
    }
    double dt = 0.0;
    // 单调钟优先(不受对时和挂钟回跳影响); 重启后单调钟epoch不同或倒退时退回挂钟。
    if (state.last_sample_mono > 0.0 && mono >= state.last_sample_mono &&
        mono - state.last_sample_mono <= kMaxRestartWallFallbackS) {
        dt = mono - state.last_sample_mono;
    } else if (wall >= state.last_sample_wall) {
        dt = wall - state.last_sample_wall;
    }
    return std::clamp(dt, 0.0, kMaxRestartWallFallbackS);
}

bool Sampler::day_transition(State& state, const double wall, SampleOutcome& outcome) const {
    const std::string observed_day = format_local_date(from_epoch(wall));
    const auto observed_ord = parse_date_ordinal(observed_day);
    if (!observed_ord.has_value()) {
        return false;
    }
    if (state.day.empty()) {
        state.day = observed_day;
        return false;
    }
    const auto pinned_ord = parse_date_ordinal(state.day);
    if (!pinned_ord.has_value()) {
        state.day = observed_day;
        return false;
    }
    if (*observed_ord > *pinned_ord) {
        // 只认日期前进才切日; 跨零点的整笔采样归新的一天。
        outcome.day_rolled = true;
        const std::string previous_day = state.day;
        state.day_up = 0;
        state.day_down = 0;
        state.day_wan_up.reset();
        state.day_wan_down.reset();
        state.day_lan_up.reset();
        state.day_lan_down.reset();
        state.day_gap_count = 0;
        state.day_gap_seconds = 0.0;
        state.wan_available = false;
        state.wan_unavailable_reason.clear();
        state.prev_window_gap = false;
        state.day = observed_day;
        log("跨天切换 | " + previous_day + " -> " + state.day + ", 当日累计清零");
        return true;
    }
    if (*observed_ord < *pinned_ord) {
        // 挂钟回跳: 告警并钉住原日界, 当日累计不清零; 时钟追平后自愈。
        outcome.clock_rollback = true;
        outcome.warnings.push_back("挂钟回跳: " + observed_day + " -> " + state.day +
                                   ", 当日累计不清零 (继续按 " + state.day + " 累计)");
        log(outcome.warnings.back());
        return false;
    }
    return false;
}

void Sampler::diff_nic_counters(State& state, const NicCounters& counters, const double wall,
                                const double interval_hint_s, const std::uint64_t rate_warn_bps,
                                SampleOutcome& outcome) const {
    if (!counters.ok) {
        outcome.warnings.push_back("网卡读数失败: " + counters.error + " (总量按 0 计, 基线不动)");
        log(outcome.warnings.back());
        return;
    }
    if (counters.counters.empty()) {
        outcome.warnings.push_back("无适配器通过过滤: 合计按 0 计");
        log(outcome.warnings.back());
    }
    const double eff_dt = std::min(outcome.dt_seconds, std::max(1e-6, interval_hint_s * kRateWarnDtClampFactor));
    std::map<std::string, NicCounter> next_base;
    for (const auto& [name, current] : counters.counters) {
        const auto prev = state.nic_baseline.find(name);
        if (prev == state.nic_baseline.end()) {
            // 新卡(或 7 天未见后回归): 只立基线, 历史累计不入账。
            next_base[name] = current;
            state.nic_seen[name] = wall;
            continue;
        }
        std::uint64_t du = 0;
        std::uint64_t dd = 0;
        if (current.up < prev->second.up) {
            outcome.warnings.push_back("上行计数器重置 | nic=" + name + " cur=" + std::to_string(current.up) +
                                       " last=" + std::to_string(prev->second.up) + " delta 记 0");
            log(outcome.warnings.back());
        } else {
            du = current.up - prev->second.up;
        }
        if (current.down < prev->second.down) {
            outcome.warnings.push_back("下行计数器重置 | nic=" + name + " cur=" + std::to_string(current.down) +
                                       " last=" + std::to_string(prev->second.down) + " delta 记 0");
            log(outcome.warnings.back());
        } else {
            dd = current.down - prev->second.down;
        }
        outcome.delta_total_up = saturating_add(outcome.delta_total_up, du);
        outcome.delta_total_down = saturating_add(outcome.delta_total_down, dd);
        if (rate_warn_bps > 0 && eff_dt > 0.0) {
            const double up_bps = static_cast<double>(du) / eff_dt;
            const double down_bps = static_cast<double>(dd) / eff_dt;
            if (up_bps > static_cast<double>(rate_warn_bps) || down_bps > static_cast<double>(rate_warn_bps)) {
                outcome.warnings.push_back("单卡速率告警 | nic=" + name + " up=" + std::to_string(du) +
                                           " down=" + std::to_string(dd) + " dt=" + std::to_string(eff_dt));
                log(outcome.warnings.back());
            }
        }
        next_base[name] = current;
        state.nic_seen[name] = wall;
    }
    // 合并而非替换: 消失网卡的记忆保留, 仅清 7 天未见条目。
    for (const auto& [name, current] : next_base) {
        state.nic_baseline[name] = current;
    }
    for (auto it = state.nic_seen.begin(); it != state.nic_seen.end();) {
        if (wall - it->second > kNicBaseTtlDays * 86400.0) {
            state.nic_baseline.erase(it->first);
            it = state.nic_seen.erase(it);
        } else {
            ++it;
        }
    }
}

SampleOutcome Sampler::sample_once(State& state, const double interval_hint_s,
                                   const std::uint64_t rate_warn_bps, const bool imported) {
    SampleOutcome outcome;
    const double wall = wall_now();
    const double mono = monotonic_now();
    outcome.dt_seconds = compute_dt(state, wall, mono);
    const bool wan_available_before_roll = state.wan_available;
    day_transition(state, wall, outcome);
    if (outcome.day_rolled) {
        // 跨零点时采集服务仍在运行, 可用性延续, 整笔采样按快照差分落新的一天。
        state.wan_available = wan_available_before_roll;
    }

    const NicCounters counters = nic_provider_ ? nic_provider_() : NicCounters{};
    diff_nic_counters(state, counters, wall, interval_hint_s, rate_warn_bps, outcome);

    const CollectorQuery cq = collector_provider_ ? collector_provider_() : CollectorQuery{};
    state.collector.installed = cq.installed;
    state.collector.running = cq.ok;
    state.collector.last_error = cq.ok ? std::string{} : cq.error;

    const bool had_wan_today = state.wan_available;
    const bool baseline_exists = !state.collector.session_id.empty() || state.collector.protocol_version != 0 ||
                                 state.collector.lan_up != 0 || state.collector.wan_up != 0;

    bool gap = false;
    std::string gap_reason;
    bool incomplete = false;
    bool baseline_fresh = false;  // 本窗口是否用有效快照重立了采集服务基线
    std::uint64_t d_wan_up = 0;
    std::uint64_t d_wan_down = 0;
    std::uint64_t d_lan_up = 0;
    std::uint64_t d_lan_down = 0;

    if (cq.ok) {
        state.wan_available = true;
        state.wan_unavailable_reason.clear();
        const Snapshot& snap = cq.snapshot;
        const bool session_changed = baseline_exists && !state.collector.session_id.empty() &&
                                     snap.session_id != state.collector.session_id;
        const bool counter_decreased = baseline_exists &&
                                       (snap.lan_up_bytes < state.collector.lan_up ||
                                        snap.lan_down_bytes < state.collector.lan_down ||
                                        snap.wan_up_bytes < state.collector.wan_up ||
                                        snap.wan_down_bytes < state.collector.wan_down);
        const bool prev_gap = state.prev_window_gap && !first_sample_in_process_;

        if (!had_wan_today && !baseline_exists && state.day_up == 0 && state.day_down == 0) {
            // 全新启动且采集服务立即可用: 首帧只立基线, 不制造缺口;
            // 同步把四列当日累计初始化为 0, 避免宣称 wan_available=true 却全为 null。
            state.wan_available = true;
            state.wan_unavailable_reason.clear();
            state.day_wan_up = 0;
            state.day_wan_down = 0;
            state.day_lan_up = 0;
            state.day_lan_down = 0;
        } else if (!had_wan_today) {
            // 日内由无到有: 当日此前累计的总量一次性按缺口补记进公网并留痕, 本窗口只重立基线。
            gap = true;
            gap_reason = "wan_became_available";
            const std::uint64_t prior_up = saturating_add(state.day_up, outcome.delta_total_up);
            const std::uint64_t prior_down = saturating_add(state.day_down, outcome.delta_total_down);
            d_wan_up = prior_up;
            d_wan_down = prior_down;
            state.wan_available = true;
            state.wan_unavailable_reason.clear();
            state.day_wan_up = prior_up;
            state.day_wan_down = prior_down;
            state.day_lan_up = d_lan_up;
            state.day_lan_down = d_lan_down;
            if (prior_up > 0 || prior_down > 0) {
                state.day_gap_count += 1;
                state.day_gap_seconds += outcome.dt_seconds;
            }
            outcome.warnings.push_back("日内由无到有: 此前总量一次性补记公网 | up=" + std::to_string(prior_up) +
                                       " down=" + std::to_string(prior_down));
            log(outcome.warnings.back());
        } else if (session_changed || counter_decreased || prev_gap) {
            gap = true;
            if (session_changed) gap_reason = "collector_session_changed";
            else if (counter_decreased) gap_reason = "collector_counter_reset";
            else gap_reason = "previous_window_gap";
            outcome.warnings.push_back("缺口窗口 (快照只重立基线): " + gap_reason);
            log(outcome.warnings.back());
        } else {
            d_wan_up = sub_clamped(snap.wan_up_bytes, state.collector.wan_up);
            d_wan_down = sub_clamped(snap.wan_down_bytes, state.collector.wan_down);
            d_lan_up = sub_clamped(snap.lan_up_bytes, state.collector.lan_up);
            d_lan_down = sub_clamped(snap.lan_down_bytes, state.collector.lan_down);
            const std::uint64_t lost_delta =
                sub_clamped(snap.events_lost, state.collector.events_lost) +
                sub_clamped(snap.buffers_lost, state.collector.buffers_lost) +
                sub_clamped(snap.parse_failures, state.collector.parse_failures);
            incomplete = lost_delta > 0;
            if (incomplete) {
                outcome.warnings.push_back("不完整窗口: 丢事件/解析失败增量为 " + std::to_string(lost_delta));
                log(outcome.warnings.back());
            }
        }
        state.collector = baseline_from_snapshot(snap);
        state.collector.installed = true;
        state.collector.running = true;
        baseline_fresh = true;
        if (!had_wan_today) {
            state.wan_available = true;
        }
    } else if (cq.installed) {
        // 服务已安装但要不到快照 = 缺口窗口。
        gap = true;
        gap_reason = "snapshot_unavailable";
        state.wan_available = true;  // 有缺口补记, 公网列写补记值而非 '-'
        state.wan_unavailable_reason = cq.error;
        outcome.warnings.push_back("缺口窗口 (快照不可用): " + cq.error);
        log(outcome.warnings.back());
    } else if (had_wan_today) {
        // 日内由有到无: 保留已累计的公网与内网, 之后每个窗口按缺口处理, 不回写 '-'。
        gap = true;
        gap_reason = "collector_removed";
        state.wan_unavailable_reason = "collector_not_installed";
        outcome.warnings.push_back("缺口窗口 (日内由有到无): 采集服务不可用, 总量计入公网");
        log(outcome.warnings.back());
    } else {
        // 整机没有公网数据且当日至今从未有过: 两列写 '-', 标记 wan_unavailable, 不产生缺口。
        state.wan_available = false;
        state.wan_unavailable_reason = "collector_not_installed";
        state.prev_window_gap = false;
    }

    state.day_up = saturating_add(state.day_up, outcome.delta_total_up);
    state.day_down = saturating_add(state.day_down, outcome.delta_total_down);

    if (gap) {
        // 日内由无到有已经把此前总量补记完并留痕, 不能重复累计本窗口总量。
        if (gap_reason != "wan_became_available") {
            d_wan_up = outcome.delta_total_up;
            d_wan_down = outcome.delta_total_down;
            d_lan_up = 0;
            d_lan_down = 0;
            state.day_wan_up = saturating_add(state.day_wan_up.value_or(0), d_wan_up);
            state.day_wan_down = saturating_add(state.day_wan_down.value_or(0), d_wan_down);
            // 缺口窗口保留当天已累计的内网, 不回写 '-' 也不清零。
            if (!state.day_lan_up.has_value()) state.day_lan_up = 0;
            if (!state.day_lan_down.has_value()) state.day_lan_down = 0;
            state.day_gap_count += 1;
            state.day_gap_seconds += outcome.dt_seconds;
        }
    } else if (incomplete) {
        // 不完整窗口: 把未解释部分 max(0, 总量 - 内网 - 公网) 计入公网并留痕。
        const std::uint64_t unaccounted_up = outcome.delta_total_up > d_lan_up + d_wan_up
                                                 ? outcome.delta_total_up - d_lan_up - d_wan_up : 0;
        const std::uint64_t unaccounted_down = outcome.delta_total_down > d_lan_down + d_wan_down
                                                   ? outcome.delta_total_down - d_lan_down - d_wan_down : 0;
        d_wan_up = saturating_add(d_wan_up, unaccounted_up);
        d_wan_down = saturating_add(d_wan_down, unaccounted_down);
        state.day_wan_up = saturating_add(state.day_wan_up.value_or(0), d_wan_up);
        state.day_wan_down = saturating_add(state.day_wan_down.value_or(0), d_wan_down);
        state.day_lan_up = saturating_add(state.day_lan_up.value_or(0), d_lan_up);
        state.day_lan_down = saturating_add(state.day_lan_down.value_or(0), d_lan_down);
    } else if (state.wan_available) {
        state.day_wan_up = saturating_add(state.day_wan_up.value_or(0), d_wan_up);
        state.day_wan_down = saturating_add(state.day_wan_down.value_or(0), d_wan_down);
        state.day_lan_up = saturating_add(state.day_lan_up.value_or(0), d_lan_up);
        state.day_lan_down = saturating_add(state.day_lan_down.value_or(0), d_lan_down);
    }

    outcome.delta_wan_up = d_wan_up;
    outcome.delta_wan_down = d_wan_down;
    outcome.delta_lan_up = d_lan_up;
    outcome.delta_lan_down = d_lan_down;
    outcome.gap_window = gap;
    outcome.gap_reason = gap_reason;
    outcome.incomplete_window = incomplete;
    outcome.wan_available = state.wan_available;
    // 只有「缺口且未用快照重立基线」的窗口会让下一窗口仍需重立基线, 避免重复补记。
    state.prev_window_gap = gap && !baseline_fresh;
    state.last_sample_wall = wall;
    state.last_sample_mono = mono;
    first_sample_in_process_ = false;

    DayRow& row = outcome.day_row;
    row.date = state.day;
    row.total_up = state.day_up;
    row.total_down = state.day_down;
    row.wan_up = state.wan_available ? state.day_wan_up : std::nullopt;
    row.wan_down = state.wan_available ? state.day_wan_down : std::nullopt;
    row.lan_up = state.wan_available ? state.day_lan_up : std::nullopt;
    row.lan_down = state.wan_available ? state.day_lan_down : std::nullopt;
    row.gap_count = state.day_gap_count;
    row.gap_seconds = state.day_gap_seconds;
    row.imported = imported;
    row.wan_unavailable = !state.wan_available;
    return outcome;
}

}  // namespace gtm
