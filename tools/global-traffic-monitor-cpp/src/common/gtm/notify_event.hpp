// 通知事件体(纯逻辑): 保留 GTM 原六键, 追加 wan/lan 四键(不可用时 null)与 wan_available。
#pragma once

#include <cstdint>
#include <optional>
#include <string>

#include <nlohmann/json.hpp>

#include "gtm/state.hpp"

namespace gtm {

struct NotifyContext {
    std::string day;
    std::uint64_t event_id = 0;
    std::uint64_t up_bytes = 0;
    std::uint64_t down_bytes = 0;
    std::optional<std::uint64_t> wan_up_bytes;
    std::optional<std::uint64_t> wan_down_bytes;
    std::optional<std::uint64_t> lan_up_bytes;
    std::optional<std::uint64_t> lan_down_bytes;
    bool wan_available = false;
    double ts = 0.0;
};

[[nodiscard]] nlohmann::json build_notify_event(const NotifyContext& ctx);

class NotifyGate {
public:
    explicit NotifyGate(std::uint64_t threshold_bytes) : threshold_bytes_(threshold_bytes) {}

    // 返回是否应发事件; 基数只在派发成功后推进。
    bool should_emit(std::uint64_t day_total, bool day_rolled, bool catch_up);
    void mark_emitted(std::uint64_t day_total);
    void reset(std::uint64_t day_total);
    void set_threshold(std::uint64_t threshold_bytes) { threshold_bytes_ = threshold_bytes; }
    [[nodiscard]] bool has_baseline() const { return last_total_.has_value(); }

private:
    std::uint64_t threshold_bytes_;
    std::optional<std::uint64_t> last_total_;
};

}  // namespace gtm
