#include <cstdint>
#include <limits>
#include <ostream>

#include "doctest/doctest.h"

#include "gtm/events.hpp"

namespace {

gtm::EventRecord make_event(const std::uint16_t id,
                            const char* peer_cidr,
                            const std::uint64_t bytes,
                            const bool as_u64 = false) {
    const auto parsed = gtm::parse_cidr(peer_cidr);
    REQUIRE(parsed.has_value());
    gtm::EventRecord event;
    event.event_id = id;
    event.peer = parsed->network;
    if (as_u64) {
        event.has_size_u64 = true;
        event.size_u64 = bytes;
    } else {
        event.has_size_u32 = true;
        event.size_u32 = static_cast<std::uint32_t>(bytes);
    }
    return event;
}

}  // namespace

TEST_CASE("eight event IDs map to protocol and direction with correct peer field") {
    for (const int raw : {10, 26}) {
        const auto kind = gtm::map_event_id(static_cast<std::uint16_t>(raw));
        REQUIRE(kind.has_value());
        CHECK(kind->transport == gtm::Transport::Tcp);
        CHECK(kind->direction == gtm::Direction::Transmit);
        CHECK(gtm::peer_field_name(kind->transport, kind->direction) == "daddr");
    }
    for (const int raw : {11, 27}) {
        const auto kind = gtm::map_event_id(static_cast<std::uint16_t>(raw));
        REQUIRE(kind.has_value());
        CHECK(kind->transport == gtm::Transport::Tcp);
        CHECK(kind->direction == gtm::Direction::Receive);
        CHECK(gtm::peer_field_name(kind->transport, kind->direction) == "daddr");
    }
    for (const int raw : {42, 58}) {
        const auto kind = gtm::map_event_id(static_cast<std::uint16_t>(raw));
        REQUIRE(kind.has_value());
        CHECK(kind->transport == gtm::Transport::Udp);
        CHECK(kind->direction == gtm::Direction::Transmit);
        CHECK(gtm::peer_field_name(kind->transport, kind->direction) == "daddr");
    }
    for (const int raw : {43, 59}) {
        const auto kind = gtm::map_event_id(static_cast<std::uint16_t>(raw));
        REQUIRE(kind.has_value());
        CHECK(kind->transport == gtm::Transport::Udp);
        CHECK(kind->direction == gtm::Direction::Receive);
        CHECK(gtm::peer_field_name(kind->transport, kind->direction) == "saddr");
    }
    CHECK_FALSE(gtm::map_event_id(0).has_value());
    CHECK_FALSE(gtm::map_event_id(14).has_value());  // TCP 重传, 按设计排除
    CHECK_FALSE(gtm::map_event_id(30).has_value());
    CHECK_FALSE(gtm::map_event_id(60).has_value());
}

TEST_CASE("size resolves uint32 first then uint64, otherwise parse failure") {
    gtm::EventRecord event = make_event(10, "8.8.8.8", 100);
    event.has_size_u64 = true;
    event.size_u64 = 9999999999ull;
    CHECK(gtm::resolve_event_size(event) == 100u);

    gtm::EventRecord u64_only = make_event(10, "8.8.8.8", 9999999999ull, true);
    CHECK(gtm::resolve_event_size(u64_only) == 9999999999ull);

    gtm::Accumulator accumulator;
    CHECK(accumulator.record(u64_only) == gtm::EventOutcome::Counted);
    CHECK(accumulator.snapshot().wan_up_bytes == 9999999999ull);

    gtm::EventRecord no_size = make_event(10, "8.8.8.8", 0);
    no_size.has_size_u32 = false;
    CHECK(gtm::resolve_event_size(no_size) == std::nullopt);
    CHECK(accumulator.record(no_size) == gtm::EventOutcome::ParseFailed);
    CHECK(accumulator.snapshot().parse_failures == 1);
    CHECK(accumulator.snapshot().event_count == 1);
}

TEST_CASE("accumulator buckets LAN/WAN up/down and skips loopback") {
    gtm::LanTableConfig config;
    config.on_link_prefixes = {*gtm::parse_cidr("2409:8a63:f26:7100::/64")};
    auto table = gtm::LanTable::built_in();
    CHECK(table.apply(config).empty());
    gtm::Accumulator accumulator(std::move(table));
    accumulator.set_session("session-1", 1700000000);

    CHECK(accumulator.record(make_event(10, "192.168.1.50", 100)) == gtm::EventOutcome::Counted);   // LAN up
    CHECK(accumulator.record(make_event(11, "10.0.0.5", 200)) == gtm::EventOutcome::Counted);       // LAN down
    CHECK(accumulator.record(make_event(26, "2409:8a63:f26:7100::5", 300)) == gtm::EventOutcome::Counted); // LAN up v6
    CHECK(accumulator.record(make_event(42, "223.5.5.5", 40)) == gtm::EventOutcome::Counted);       // WAN up
    CHECK(accumulator.record(make_event(43, "8.8.8.8", 400)) == gtm::EventOutcome::Counted);        // WAN down
    CHECK(accumulator.record(make_event(58, "2400:3200::1", 50)) == gtm::EventOutcome::Counted);   // WAN up v6
    CHECK(accumulator.record(make_event(59, "224.0.0.251", 60)) == gtm::EventOutcome::Counted);    // LAN down mcast
    CHECK(accumulator.record(make_event(10, "127.0.0.1", 700)) == gtm::EventOutcome::LoopbackSkipped);
    CHECK(accumulator.record(make_event(43, "::1", 800, true)) == gtm::EventOutcome::LoopbackSkipped);
    CHECK(accumulator.record(make_event(99, "8.8.8.8", 900)) == gtm::EventOutcome::IgnoredEventId);

    const auto snap = accumulator.snapshot();
    CHECK(snap.protocol_version == gtm::kSnapshotProtocolVersion);
    CHECK(snap.session_id == "session-1");
    CHECK(snap.service_start_epoch_s == 1700000000);
    CHECK(snap.lan_up_bytes == 400);
    CHECK(snap.lan_down_bytes == 260);
    CHECK(snap.wan_up_bytes == 90);
    CHECK(snap.wan_down_bytes == 400);
    CHECK(snap.event_count == 7);
    CHECK(snap.loopback_skipped_events == 2);
    CHECK(snap.parse_failures == 0);

    accumulator.set_lost(3, 1);
    accumulator.add_parse_failures(2);
    const auto next = accumulator.snapshot();
    CHECK(next.events_lost == 3);
    CHECK(next.buffers_lost == 1);
    CHECK(next.parse_failures == 2);
    CHECK(next.event_count == 7);
}

TEST_CASE("hot-swapping LAN table affects subsequent events only") {
    gtm::Accumulator accumulator;
    CHECK(accumulator.record(make_event(10, "203.0.113.9", 10)) == gtm::EventOutcome::Counted);
    gtm::LanTableConfig config;
    config.lan_prefixes = {"203.0.113.0/24"};
    auto table = gtm::LanTable::built_in();
    CHECK(table.apply(config).empty());
    accumulator.set_lan_table(std::move(table));
    CHECK(accumulator.record(make_event(10, "203.0.113.9", 20)) == gtm::EventOutcome::Counted);
    const auto snap = accumulator.snapshot();
    CHECK(snap.wan_up_bytes == 10);
    CHECK(snap.lan_up_bytes == 20);
}
