#include "gtm/events.hpp"

#include <utility>

namespace gtm {

std::optional<EventKind> map_event_id(const std::uint16_t event_id) noexcept {
    switch (event_id) {
    case 10:  // TCP IPv4 发送
    case 26:  // TCP IPv6 发送
        return EventKind{Transport::Tcp, Direction::Transmit};
    case 11:  // TCP IPv4 接收
    case 27:  // TCP IPv6 接收
        return EventKind{Transport::Tcp, Direction::Receive};
    case 42:  // UDP IPv4 发送
    case 58:  // UDP IPv6 发送
        return EventKind{Transport::Udp, Direction::Transmit};
    case 43:  // UDP IPv4 接收
    case 59:  // UDP IPv6 接收
        return EventKind{Transport::Udp, Direction::Receive};
    default:
        return std::nullopt;
    }
}

std::string_view peer_field_name(const Transport transport, const Direction direction) noexcept {
    return (transport == Transport::Tcp || direction == Direction::Transmit) ? "daddr" : "saddr";
}

std::optional<std::uint64_t> resolve_event_size(const EventRecord& event) noexcept {
    if (event.has_size_u32) {
        return static_cast<std::uint64_t>(event.size_u32);
    }
    if (event.has_size_u64) {
        return event.size_u64;
    }
    return std::nullopt;
}

Accumulator::Accumulator(LanTable table) : table_(std::move(table)) {}

EventOutcome Accumulator::record(const EventRecord& event) {
    const auto kind = map_event_id(event.event_id);
    if (!kind) {
        return EventOutcome::IgnoredEventId;
    }
    const auto size = resolve_event_size(event);
    if (!size) {
        std::lock_guard<std::mutex> lock(mutex_);
        ++parse_failures_;
        return EventOutcome::ParseFailed;
    }
    const IpAddress peer = event.peer.normalize();
    if (peer.is_loopback()) {
        std::lock_guard<std::mutex> lock(mutex_);
        ++loopback_skipped_;
        return EventOutcome::LoopbackSkipped;
    }
    std::lock_guard<std::mutex> lock(mutex_);
    const bool lan = table_.classify(peer) == LanDecision::Lan;
    const bool up = kind->direction == Direction::Transmit;
    if (lan) {
        if (up) {
            lan_up_ += *size;
        } else {
            lan_down_ += *size;
        }
    } else {
        if (up) {
            wan_up_ += *size;
        } else {
            wan_down_ += *size;
        }
    }
    ++event_count_;
    return EventOutcome::Counted;
}

void Accumulator::set_lan_table(LanTable table) {
    std::lock_guard<std::mutex> lock(mutex_);
    table_ = std::move(table);
}

void Accumulator::set_session(std::string session_id, const std::uint64_t start_epoch_s) {
    std::lock_guard<std::mutex> lock(mutex_);
    session_id_ = std::move(session_id);
    start_epoch_s_ = start_epoch_s;
}

void Accumulator::set_lost(const std::uint64_t events_lost, const std::uint64_t buffers_lost) {
    std::lock_guard<std::mutex> lock(mutex_);
    events_lost_ = events_lost;
    buffers_lost_ = buffers_lost;
}

void Accumulator::add_parse_failures(const std::uint64_t count) {
    std::lock_guard<std::mutex> lock(mutex_);
    parse_failures_ += count;
}

Snapshot Accumulator::snapshot() const {
    std::lock_guard<std::mutex> lock(mutex_);
    return Snapshot{kSnapshotProtocolVersion,
                    session_id_,
                    start_epoch_s_,
                    lan_up_,
                    lan_down_,
                    wan_up_,
                    wan_down_,
                    event_count_,
                    events_lost_,
                    buffers_lost_,
                    parse_failures_,
                    loopback_skipped_};
}

}  // namespace gtm
