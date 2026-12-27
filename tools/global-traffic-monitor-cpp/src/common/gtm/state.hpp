// state.json: 当日累计与缺口、逐网卡基线、采集服务累计基线与会话标识、末事件号、订阅注册表、导入标记。
// 纯逻辑, 不含 Windows 头; 每次采样原子写盘。
#pragma once

#include <cstdint>
#include <map>
#include <optional>
#include <string>
#include <vector>

#include <nlohmann/json.hpp>

#include "gtm/events.hpp"

namespace gtm {

inline constexpr int kStateSchema = 1;

struct NicCounter {
    std::uint64_t up = 0;
    std::uint64_t down = 0;
};

struct CollectorBaseline {
    bool installed = false;
    bool running = false;
    std::string session_id;
    std::uint64_t service_start_epoch_s = 0;
    std::uint32_t protocol_version = 0;
    std::uint64_t lan_up = 0;
    std::uint64_t lan_down = 0;
    std::uint64_t wan_up = 0;
    std::uint64_t wan_down = 0;
    std::uint64_t events_lost = 0;
    std::uint64_t buffers_lost = 0;
    std::uint64_t parse_failures = 0;
    std::uint64_t event_count = 0;
    std::string last_error;
};

struct Subscriber {
    std::string endpoint;
    std::string token;
    double last_heartbeat = 0.0;
};

struct State {
    int schema = kStateSchema;
    std::string day;
    std::uint64_t day_up = 0;
    std::uint64_t day_down = 0;
    std::optional<std::uint64_t> day_wan_up;
    std::optional<std::uint64_t> day_wan_down;
    std::optional<std::uint64_t> day_lan_up;
    std::optional<std::uint64_t> day_lan_down;
    bool wan_available = false;
    std::string wan_unavailable_reason;
    std::uint64_t day_gap_count = 0;
    double day_gap_seconds = 0.0;
    std::map<std::string, NicCounter> nic_baseline;
    std::map<std::string, double> nic_seen;  // epoch 秒, 7 天未见清理
    CollectorBaseline collector;
    bool prev_window_gap = false;
    std::uint64_t last_event_id = 0;
    std::map<std::string, Subscriber> subscribers;
    std::map<std::string, bool> import_day_topup;  // date -> 当日补记已做过
    double last_sample_wall = 0.0;
    double last_sample_mono = 0.0;
};

struct StateLoad {
    bool ok = false;
    bool schema_too_new = false;
    int schema = 0;
    std::string error;
    State state{};
};

[[nodiscard]] nlohmann::json state_to_json(const State& state);
[[nodiscard]] StateLoad state_from_json(const nlohmann::json& payload);
[[nodiscard]] StateLoad load_state(std::string_view path);
[[nodiscard]] StateLoad load_state(std::wstring_view path);
[[nodiscard]] std::string save_state(std::string_view path, const State& state);
[[nodiscard]] std::string save_state(std::wstring_view path, const State& state);

// 订阅租约懒清理(无后台清扫线程); 返回被剔除的 id。
[[nodiscard]] std::vector<std::string> prune_expired_subscribers(State& state, double now, double lease_ttl_s);

[[nodiscard]] CollectorBaseline baseline_from_snapshot(const Snapshot& snapshot);

}  // namespace gtm
