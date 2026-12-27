// 事件分桶与一致快照: 8 个 ETW 事件号的协议/方向映射、对端字段规则、回环跳过、size 解析。
// 平台层负责把 ETW 原始属性填进 EventRecord, 本文件只做纯逻辑。
#pragma once

#include <cstdint>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>

#include "gtm/ip_address.hpp"
#include "gtm/lan_table.hpp"

namespace gtm {

inline constexpr std::uint32_t kSnapshotProtocolVersion = 1;

enum class Transport { Tcp, Udp };
enum class Direction { Transmit, Receive };

struct EventKind {
    Transport transport = Transport::Tcp;
    Direction direction = Direction::Transmit;
};

struct EventRecord {
    std::uint16_t event_id = 0;
    IpAddress peer{};  // 已按对端字段规则读出
    bool has_size_u32 = false;
    std::uint32_t size_u32 = 0;
    bool has_size_u64 = false;
    std::uint64_t size_u64 = 0;
};

enum class EventOutcome { Counted, IgnoredEventId, LoopbackSkipped, ParseFailed };

struct Snapshot {
    std::uint32_t protocol_version = kSnapshotProtocolVersion;
    std::string session_id;
    std::uint64_t service_start_epoch_s = 0;
    std::uint64_t lan_up_bytes = 0;   // 内网上行(发送)
    std::uint64_t lan_down_bytes = 0; // 内网下行(接收)
    std::uint64_t wan_up_bytes = 0;   // 公网上行(发送)
    std::uint64_t wan_down_bytes = 0; // 公网下行(接收)
    std::uint64_t event_count = 0;    // 成功入桶的事件数
    std::uint64_t events_lost = 0;    // ETW EventsLost(自服务启动累计)
    std::uint64_t buffers_lost = 0;   // ETW RealTimeBuffersLost(自服务启动累计)
    std::uint64_t parse_failures = 0; // 属性解析失败数
    std::uint64_t loopback_skipped_events = 0;
};

[[nodiscard]] std::optional<EventKind> map_event_id(std::uint16_t event_id) noexcept;

// 实验件实测(Windows 事件文案有误): TCP 两个方向都取 daddr; UDP 发送取 daddr、接收取 saddr。
[[nodiscard]] std::string_view peer_field_name(Transport transport, Direction direction) noexcept;

// size 属性先 uint32 再 uint64, 两者都没有则解析失败。
[[nodiscard]] std::optional<std::uint64_t> resolve_event_size(const EventRecord& event) noexcept;

class Accumulator {
public:
    explicit Accumulator(LanTable table = LanTable::built_in());

    EventOutcome record(const EventRecord& event);
    void set_lan_table(LanTable table);
    void set_session(std::string session_id, std::uint64_t start_epoch_s);
    void set_lost(std::uint64_t events_lost, std::uint64_t buffers_lost);
    void add_parse_failures(std::uint64_t count);

    // 同一把锁下取出全部字段, 保证快照一致。
    [[nodiscard]] Snapshot snapshot() const;

private:
    mutable std::mutex mutex_;
    LanTable table_;
    std::string session_id_;
    std::uint64_t start_epoch_s_ = 0;
    std::uint64_t lan_up_ = 0;
    std::uint64_t lan_down_ = 0;
    std::uint64_t wan_up_ = 0;
    std::uint64_t wan_down_ = 0;
    std::uint64_t event_count_ = 0;
    std::uint64_t events_lost_ = 0;
    std::uint64_t buffers_lost_ = 0;
    std::uint64_t parse_failures_ = 0;
    std::uint64_t loopback_skipped_ = 0;
};

}  // namespace gtm
