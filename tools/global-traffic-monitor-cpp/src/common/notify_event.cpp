#include "gtm/notify_event.hpp"

#include <cmath>

namespace gtm {

nlohmann::json build_notify_event(const NotifyContext& ctx) {
    nlohmann::json event;
    event["event_id"] = ctx.event_id;
    event["day"] = ctx.day;
    event["up_bytes"] = ctx.up_bytes;
    event["down_bytes"] = ctx.down_bytes;
    event["total_bytes"] = ctx.up_bytes + ctx.down_bytes;
    event["ts"] = std::round(ctx.ts * 1000.0) / 1000.0;
    auto put = [&](const char* key, const std::optional<std::uint64_t>& value) {
        if (value.has_value()) {
            event[key] = *value;
        } else {
            event[key] = nullptr;
        }
    };
    put("wan_up_bytes", ctx.wan_up_bytes);
    put("wan_down_bytes", ctx.wan_down_bytes);
    put("lan_up_bytes", ctx.lan_up_bytes);
    put("lan_down_bytes", ctx.lan_down_bytes);
    event["wan_available"] = ctx.wan_available;
    return event;
}

bool NotifyGate::should_emit(const std::uint64_t day_total, const bool day_rolled, const bool catch_up) {
    const bool baseline_reset = !last_total_.has_value() || day_rolled || day_total < *last_total_;
    if (baseline_reset) {
        last_total_ = day_total;
    }
    if (catch_up) {
        return true;
    }
    if (baseline_reset) {
        return false;
    }
    return day_total - *last_total_ >= threshold_bytes_;
}

void NotifyGate::mark_emitted(const std::uint64_t day_total) {
    last_total_ = day_total;
}

void NotifyGate::reset(const std::uint64_t day_total) {
    last_total_ = day_total;
}

}  // namespace gtm
