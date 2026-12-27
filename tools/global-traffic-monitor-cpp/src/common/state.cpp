#include "gtm/state.hpp"

#include <filesystem>
#include <fstream>
#include <sstream>
#include <string>
#include <type_traits>
#include <utility>

#include "gtm/file_io.hpp"

namespace gtm {
namespace {

template <typename T>
void put_opt(nlohmann::json& out, const char* key, const std::optional<T>& value) {
    if (value.has_value()) {
        out[key] = *value;
    } else {
        out[key] = nullptr;
    }
}

template <typename T>
std::optional<T> get_opt(const nlohmann::json& in, const char* key) {
    const auto it = in.find(key);
    if (it == in.end() || it->is_null()) {
        return std::nullopt;
    }
    if constexpr (std::is_same_v<T, std::uint64_t>) {
        if (!it->is_number_unsigned() && !it->is_number_integer()) {
            return std::nullopt;
        }
        return it->get<std::uint64_t>();
    } else {
        return it->get<T>();
    }
}

std::uint64_t u64(const nlohmann::json& in, const char* key, std::uint64_t fallback = 0) {
    const auto it = in.find(key);
    if (it == in.end() || (!it->is_number_unsigned() && !it->is_number_integer())) {
        return fallback;
    }
    return it->get<std::uint64_t>();
}

double dbl(const nlohmann::json& in, const char* key, double fallback = 0.0) {
    const auto it = in.find(key);
    if (it == in.end() || !it->is_number()) {
        return fallback;
    }
    return it->get<double>();
}

bool boolean(const nlohmann::json& in, const char* key, bool fallback = false) {
    const auto it = in.find(key);
    if (it == in.end() || !it->is_boolean()) {
        return fallback;
    }
    return it->get<bool>();
}

std::string text(const nlohmann::json& in, const char* key) {
    const auto it = in.find(key);
    if (it == in.end() || !it->is_string()) {
        return {};
    }
    return it->get<std::string>();
}

}  // namespace

nlohmann::json state_to_json(const State& state) {
    nlohmann::json out;
    out["schema"] = state.schema;
    out["day"] = state.day;
    out["day_up_bytes"] = state.day_up;
    out["day_down_bytes"] = state.day_down;
    put_opt(out, "day_wan_up_bytes", state.day_wan_up);
    put_opt(out, "day_wan_down_bytes", state.day_wan_down);
    put_opt(out, "day_lan_up_bytes", state.day_lan_up);
    put_opt(out, "day_lan_down_bytes", state.day_lan_down);
    out["wan_available"] = state.wan_available;
    out["wan_unavailable_reason"] = state.wan_unavailable_reason;
    out["day_gap_count"] = state.day_gap_count;
    out["day_gap_seconds"] = state.day_gap_seconds;
    out["prev_window_gap"] = state.prev_window_gap;
    out["last_event_id"] = state.last_event_id;
    out["last_sample_wall"] = state.last_sample_wall;
    out["last_sample_mono"] = state.last_sample_mono;

    nlohmann::json nics = nlohmann::json::object();
    for (const auto& [name, counter] : state.nic_baseline) {
        nics[name] = {{"up", counter.up}, {"down", counter.down}};
    }
    out["nic_baseline"] = std::move(nics);

    nlohmann::json seen = nlohmann::json::object();
    for (const auto& [name, at] : state.nic_seen) {
        seen[name] = at;
    }
    out["nic_seen"] = std::move(seen);

    const auto& c = state.collector;
    out["collector"] = {
        {"installed", c.installed},
        {"running", c.running},
        {"session_id", c.session_id},
        {"service_start_epoch_s", c.service_start_epoch_s},
        {"protocol_version", c.protocol_version},
        {"lan_up_bytes", c.lan_up},
        {"lan_down_bytes", c.lan_down},
        {"wan_up_bytes", c.wan_up},
        {"wan_down_bytes", c.wan_down},
        {"events_lost", c.events_lost},
        {"buffers_lost", c.buffers_lost},
        {"parse_failures", c.parse_failures},
        {"event_count", c.event_count},
        {"last_error", c.last_error},
    };

    nlohmann::json subs = nlohmann::json::object();
    for (const auto& [id, sub] : state.subscribers) {
        subs[id] = {{"endpoint", sub.endpoint}, {"token", sub.token}, {"last_heartbeat", sub.last_heartbeat}};
    }
    out["subscribers"] = std::move(subs);

    nlohmann::json markers = nlohmann::json::object();
    for (const auto& [day, done] : state.import_day_topup) {
        markers[day] = done;
    }
    out["import_day_topup"] = std::move(markers);
    return out;
}

StateLoad state_from_json(const nlohmann::json& payload) {
    StateLoad result;
    if (!payload.is_object()) {
        result.error = "state.json 顶层不是对象";
        return result;
    }
    const int schema = static_cast<int>(u64(payload, "schema", 0));
    result.schema = schema;
    if (schema > kStateSchema) {
        result.schema_too_new = true;
        result.error = "state.json 模式版本高于本工具支持版本 (" + std::to_string(schema) + " > " +
                       std::to_string(kStateSchema) + ")";
        return result;
    }
    State state;
    state.day = text(payload, "day");
    state.day_up = u64(payload, "day_up_bytes");
    state.day_down = u64(payload, "day_down_bytes");
    state.day_wan_up = get_opt<std::uint64_t>(payload, "day_wan_up_bytes");
    state.day_wan_down = get_opt<std::uint64_t>(payload, "day_wan_down_bytes");
    state.day_lan_up = get_opt<std::uint64_t>(payload, "day_lan_up_bytes");
    state.day_lan_down = get_opt<std::uint64_t>(payload, "day_lan_down_bytes");
    state.wan_available = boolean(payload, "wan_available");
    state.wan_unavailable_reason = text(payload, "wan_unavailable_reason");
    state.day_gap_count = u64(payload, "day_gap_count");
    state.day_gap_seconds = dbl(payload, "day_gap_seconds");
    state.prev_window_gap = boolean(payload, "prev_window_gap");
    state.last_event_id = u64(payload, "last_event_id");
    state.last_sample_wall = dbl(payload, "last_sample_wall");
    state.last_sample_mono = dbl(payload, "last_sample_mono");

    if (const auto nics = payload.find("nic_baseline"); nics != payload.end() && nics->is_object()) {
        for (const auto& [name, value] : nics->items()) {
            if (!value.is_object()) continue;
            NicCounter counter;
            counter.up = u64(value, "up");
            counter.down = u64(value, "down");
            state.nic_baseline[name] = counter;
        }
    }
    if (const auto seen = payload.find("nic_seen"); seen != payload.end() && seen->is_object()) {
        for (const auto& [name, value] : seen->items()) {
            if (!value.is_number()) continue;
            state.nic_seen[name] = value.get<double>();
        }
    }
    if (const auto col = payload.find("collector"); col != payload.end() && col->is_object()) {
        state.collector.installed = boolean(*col, "installed");
        state.collector.running = boolean(*col, "running");
        state.collector.session_id = text(*col, "session_id");
        state.collector.service_start_epoch_s = u64(*col, "service_start_epoch_s");
        state.collector.protocol_version = static_cast<std::uint32_t>(u64(*col, "protocol_version"));
        state.collector.lan_up = u64(*col, "lan_up_bytes");
        state.collector.lan_down = u64(*col, "lan_down_bytes");
        state.collector.wan_up = u64(*col, "wan_up_bytes");
        state.collector.wan_down = u64(*col, "wan_down_bytes");
        state.collector.events_lost = u64(*col, "events_lost");
        state.collector.buffers_lost = u64(*col, "buffers_lost");
        state.collector.parse_failures = u64(*col, "parse_failures");
        state.collector.event_count = u64(*col, "event_count");
        state.collector.last_error = text(*col, "last_error");
    }
    if (const auto subs = payload.find("subscribers"); subs != payload.end() && subs->is_object()) {
        for (const auto& [id, value] : subs->items()) {
            if (!value.is_object()) continue;
            Subscriber sub;
            sub.endpoint = text(value, "endpoint");
            sub.token = text(value, "token");
            sub.last_heartbeat = dbl(value, "last_heartbeat");
            if (!sub.endpoint.empty() && !sub.token.empty()) {
                state.subscribers[id] = std::move(sub);
            }
        }
    }
    if (const auto markers = payload.find("import_day_topup"); markers != payload.end() && markers->is_object()) {
        for (const auto& [day, value] : markers->items()) {
            if (value.is_boolean()) {
                state.import_day_topup[day] = value.get<bool>();
            }
        }
    }
    result.ok = true;
    result.state = std::move(state);
    return result;
}

StateLoad load_state(std::string_view path) {
    return load_state(std::filesystem::path{std::string(path)}.wstring());
}

StateLoad load_state(std::wstring_view path) {
    std::ifstream in(std::wstring(path), std::ios::binary);
    if (!in.is_open()) {
        StateLoad empty;
        empty.ok = true;
        return empty;
    }
    std::ostringstream buffer;
    buffer << in.rdbuf();
    try {
        return state_from_json(nlohmann::json::parse(buffer.str()));
    } catch (const nlohmann::json::parse_error& e) {
        StateLoad result;
        result.error = std::string("state.json 解析失败: ") + e.what();
        return result;
    }
}

std::string save_state(std::string_view path, const State& state) {
    return save_state(std::filesystem::path{std::string(path)}.wstring(), state);
}

std::string save_state(std::wstring_view path, const State& state) {
    const auto ec = atomic_write_text_private(path, state_to_json(state).dump(2, ' ', false) + "\n");
    return ec ? ec.message() : std::string{};
}

std::vector<std::string> prune_expired_subscribers(State& state, const double now, const double lease_ttl_s) {
    std::vector<std::string> expired;
    for (auto it = state.subscribers.begin(); it != state.subscribers.end();) {
        if (now - it->second.last_heartbeat > lease_ttl_s) {
            expired.push_back(it->first);
            it = state.subscribers.erase(it);
        } else {
            ++it;
        }
    }
    return expired;
}

CollectorBaseline baseline_from_snapshot(const Snapshot& snapshot) {
    CollectorBaseline c;
    c.running = true;
    c.session_id = snapshot.session_id;
    c.service_start_epoch_s = snapshot.service_start_epoch_s;
    c.protocol_version = snapshot.protocol_version;
    c.lan_up = snapshot.lan_up_bytes;
    c.lan_down = snapshot.lan_down_bytes;
    c.wan_up = snapshot.wan_up_bytes;
    c.wan_down = snapshot.wan_down_bytes;
    c.events_lost = snapshot.events_lost;
    c.buffers_lost = snapshot.buffers_lost;
    c.parse_failures = snapshot.parse_failures;
    c.event_count = snapshot.event_count;
    return c;
}

}  // namespace gtm
