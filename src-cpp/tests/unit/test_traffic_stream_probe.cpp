// E2E traffic probe state-machine and hub registry tests (Round3 E1).
//
// Test plan:
// - hub per-connection queues: two connections to one scope each receive a
//   full copy (no stealing); scope-separated counters; missing scope untouched.
// - hub seq: per-scope monotonic; resets to 1 after the last subscriber leaves.
// - hub counts: total/scope_subs reflect per-connection queues and clear on
//   unsubscribe.
// - hub backpressure: a full pending queue drops the overflow frame (hit 0),
//   seq still advances but the dropped frame never lands in the queue.
// - probe validation: bad scope / bad si / bad ttl rejected with ok:false.
// - probe steps self-stop with injected clock/sleeper: pushed grows, fields
//   readable, last_hit matches queue count, frame carries defaults, last_t and
//   last_push_at align with the injected clock.
// - probe no subscriber: last_hit == 0.
// - probe stop: status collapses to {running:false}.
// - probe ttl self-stop: ends on deadline without steps.
// - probe publish seam: a throwing first frame yields last_hit == -1 and a
//   non-empty last_err; a succeeding later frame restores last_hit == 1 and
//   clears the error.
// - probe single slot: a second start replaces and joins the previous worker.
// - probe concurrency: concurrent start/stop from multiple threads stays
//   crash-free and ends in a consistent idle state.

#include "test_framework.hpp"

#include <chrono>
#include <memory>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include "auto_qb/contracts/web_ports.hpp"
#include "auto_qb/webui/traffic_stream_hub.hpp"

namespace {
using Json = auto_qb::contracts::WebJson;
using auto_qb::webui::PumpConfig;
using auto_qb::webui::TrafficStreamHub;
using auto_qb::webui::TrafficStreamProbe;

Json point(double t, int dl, int up) {
    return Json::object({{"t", t}, {"dl", dl}, {"up", up}});
}

void test_hub_per_connection_queues() {
    auto hub = std::make_shared<TrafficStreamHub>();

    auto sub1 = hub->subscribe("global");
    auto sub2 = hub->subscribe("global");
    CHECK_EQ(hub->scope_subs("global"), std::size_t(2));
    CHECK_EQ(hub->total_subs(), std::size_t(2));

    Json batch = Json::object(
        {{"global", Json::array({point(0.0, 2000, 1000)})}});
    CHECK_EQ(hub->publish(batch), std::size_t(2));

    // Each connection keeps its own copy; neither queue steals from the other.
    auto frame1 = sub1->channel()->pop();
    auto frame2 = sub2->channel()->pop();
    CHECK(frame1.has_value());
    CHECK(frame2.has_value());
    CHECK_EQ(frame1->at("seq").get<std::uint64_t>(), std::uint64_t(1));
    CHECK_EQ(frame2->at("seq").get<std::uint64_t>(), std::uint64_t(1));
    CHECK_EQ(frame1->at("points").at(0).at("up").get<int>(), 1000);
    CHECK_EQ(frame2->at("points").at(0).at("dl").get<int>(), 2000);

    // Independent scope counter: a torrent scope does not share global's seq.
    auto other = hub->subscribe("torrent:abc");
    Json torrent_batch =
        Json::object({{"torrent:abc", Json::array({point(1.0, 1, 1)})}});
    CHECK_EQ(hub->publish(torrent_batch), std::size_t(1));
    auto torrent_frame = other->channel()->pop();
    CHECK(torrent_frame.has_value());
    CHECK_EQ(torrent_frame->at("seq").get<std::uint64_t>(), std::uint64_t(1));

    // Missing scope key is untouched.
    Json global_only = Json::object({{"global", Json::array({point(1.0, 1, 1)})}});
    CHECK_EQ(hub->publish(global_only), std::size_t(2));

    sub1.reset();
    sub2.reset();
    other.reset();
    CHECK_EQ(hub->total_subs(), std::size_t(0));
    CHECK_EQ(hub->scope_subs("global"), std::size_t(0));
}

void test_hub_seq_resets_after_unsubscribe() {
    auto hub = std::make_shared<TrafficStreamHub>();

    auto sub_a = hub->subscribe("global");
    Json batch = Json::object({{"global", Json::array({point(0.0, 1, 1)})}});
    CHECK_EQ(hub->publish(batch), std::size_t(1));
    CHECK_EQ(sub_a->channel()->pop()->at("seq").get<std::uint64_t>(),
             std::uint64_t(1));
    sub_a.reset();
    CHECK_EQ(hub->scope_subs("global"), std::size_t(0));

    // A fresh connection starts the per-scope seq back at 1.
    auto sub_b = hub->subscribe("global");
    CHECK_EQ(hub->publish(batch), std::size_t(1));
    CHECK_EQ(sub_b->channel()->pop()->at("seq").get<std::uint64_t>(),
             std::uint64_t(1));
    sub_b.reset();
}

void test_hub_counts_separated_by_scope() {
    auto hub = std::make_shared<TrafficStreamHub>();
    auto global = hub->subscribe("global");
    auto torrent = hub->subscribe("torrent:abc");

    CHECK_EQ(hub->total_subs(), std::size_t(2));
    CHECK_EQ(hub->scope_subs("global"), std::size_t(1));
    CHECK_EQ(hub->scope_subs("torrent:abc"), std::size_t(1));

    global.reset();
    CHECK_EQ(hub->total_subs(), std::size_t(1));
    CHECK_EQ(hub->scope_subs("global"), std::size_t(0));
    torrent.reset();
    CHECK_EQ(hub->total_subs(), std::size_t(0));
}

void test_hub_queue_full_drops_overflow() {
    auto hub = std::make_shared<TrafficStreamHub>();
    auto sub = hub->subscribe("global");

    // Fill the 200-entry pending queue (Channel::kMaxPending). The per-call hit
    // is the number of queues accepting this batch, so one subscribed queue
    // returns 1 while it has room.
    for (int i = 0; i < 200; ++i) {
        Json batch = Json::object({{"global", Json::array({point(1.0, 2000, 1000)})}});
        CHECK_EQ(hub->publish(batch), std::size_t(1));
    }
    // Full: the overflow frame is dropped, the full queue contributes 0.
    Json overflow = Json::object({{"global", Json::array({point(2.0, 1, 1)})}});
    CHECK_EQ(hub->publish(overflow), std::size_t(0));

    // Drain the 200 accepted frames; seq runs 1..200, the dropped seq 201 never
    // lands in the queue (slow-consumer backpressure branch covered).
    for (int i = 0; i < 200; ++i) {
        auto frame = sub->channel()->pop();
        CHECK(frame.has_value());
        CHECK_EQ(frame->at("seq").get<std::uint64_t>(), std::uint64_t(i + 1));
    }
    CHECK(!sub->channel()->pop().has_value());
    sub.reset();
    CHECK_EQ(hub->total_subs(), std::size_t(0));
}

void test_probe_rejects_bad_input() {
    auto hub = std::make_shared<TrafficStreamHub>();
    TrafficStreamProbe probe(hub);

    PumpConfig bad_scope;
    bad_scope.scope = "group:movies";
    auto rejected = probe.start(bad_scope);
    CHECK_EQ(rejected.at("ok").get<bool>(), false);
    CHECK(rejected.at("error").get<std::string>().find("scope") != std::string::npos);

    PumpConfig bad_si;
    bad_si.si = 1000.0;
    rejected = probe.start(bad_si);
    CHECK_EQ(rejected.at("ok").get<bool>(), false);

    PumpConfig bad_ttl;
    bad_ttl.ttl_s = 0.0;
    rejected = probe.start(bad_ttl);
    CHECK_EQ(rejected.at("ok").get<bool>(), false);

    probe.stop();
}

// Deterministic probe: fake clock advanced by the injected sleeper, so the
// pump never depends on wall-clock sleeps.
struct DeterministicClock {
    // Start off epoch base 1.0 so last_push_at reads > 0 like the wall-clock
    // default (the harness multiplies it by 1000 to compare against Date.now()).
    double now = 1.0;
    double operator()() { return now; }
    void advance(double si) { now += si; }
};

Json wait_idle(TrafficStreamProbe& probe, int timeout_ms = 3000) {
    const auto deadline = std::chrono::steady_clock::now() +
                          std::chrono::milliseconds(timeout_ms);
    Json status;
    while (std::chrono::steady_clock::now() < deadline) {
        status = probe.status();
        if (!status.at("running").get<bool>()) return status;
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    return status;
}

void test_probe_steps_self_stop_with_subscriber() {
    auto hub = std::make_shared<TrafficStreamHub>();
    DeterministicClock clock;
    TrafficStreamProbe probe(
        hub, [&] { return clock.now; }, {},
        [&](double si) { clock.advance(si); });
    auto sub = hub->subscribe("torrent:hash123");

    PumpConfig cfg;
    cfg.scope = "torrent:hash123";
    cfg.steps = 2;
    cfg.si = 0.1;
    cfg.ttl_s = 5.0;
    auto started = probe.start(cfg);
    CHECK_EQ(started.at("ok").get<bool>(), true);
    CHECK_EQ(started.at("running").get<bool>(), true);
    CHECK_EQ(started.at("scope").get<std::string>(), std::string("torrent:hash123"));
    CHECK_EQ(started.at("steps").get<int>(), 2);

    const Json status = wait_idle(probe);
    CHECK_EQ(status.at("running").get<bool>(), false);
    CHECK_EQ(status.at("pushed").get<int>(), 2);
    CHECK_EQ(status.at("last_hit").get<int>(), 1);
    CHECK_EQ(status.at("subs").get<std::size_t>(), std::size_t(1));
    CHECK_EQ(status.at("scope_subs").get<std::size_t>(), std::size_t(1));
    CHECK(status.at("last_err").get<std::string>().empty());
    CHECK(status.at("last_push_at").get<double>() > 0.0);
    const int expected_tick = status.at("pushed").get<int>() - 1;
    CHECK_EQ(status.at("last_t").get<double>(),
             cfg.t0 + expected_tick * cfg.si);

    // Both frames carried the default up/dl values on the per-connection queue.
    auto frame1 = sub->channel()->pop();
    auto frame2 = sub->channel()->pop();
    CHECK(frame1.has_value());
    CHECK(frame2.has_value());
    CHECK_EQ(frame1->at("points").at(0).at("up").get<int>(), 1000);
    CHECK_EQ(frame1->at("points").at(0).at("dl").get<int>(), 2000);

    sub.reset();
    probe.stop();
}

void test_probe_no_subscriber_last_hit_zero() {
    auto hub = std::make_shared<TrafficStreamHub>();
    DeterministicClock clock;
    TrafficStreamProbe probe(
        hub, [&] { return clock.now; }, {},
        [&](double si) { clock.advance(si); });

    PumpConfig cfg;
    cfg.scope = "global";
    cfg.steps = 1;
    cfg.si = 0.1;
    probe.start(cfg);

    const Json status = wait_idle(probe);
    CHECK_EQ(status.at("running").get<bool>(), false);
    CHECK_EQ(status.at("last_hit").get<int>(), 0);
    CHECK_EQ(status.at("subs").get<std::size_t>(), std::size_t(0));
    probe.stop();
}

void test_probe_stop_clears_state() {
    auto hub = std::make_shared<TrafficStreamHub>();
    TrafficStreamProbe probe(hub, [] { return 0.0; }, {}, {});
    PumpConfig cfg;
    cfg.steps = 100;
    cfg.si = 0.1;
    probe.start(cfg);
    probe.stop();
    const Json status = probe.status();
    CHECK(status.size() == 1);
    CHECK_EQ(status.at("running").get<bool>(), false);
}

void test_probe_ttl_self_stop() {
    auto hub = std::make_shared<TrafficStreamHub>();
    DeterministicClock clock;
    TrafficStreamProbe probe(
        hub, [&] { return clock.now; }, {},
        [&](double si) { clock.advance(si); });
    PumpConfig cfg;
    cfg.scope = "global";
    cfg.steps = 0;  // unlimited, must end on ttl.
    cfg.si = 0.1;
    cfg.ttl_s = 0.2;
    probe.start(cfg);
    const Json status = wait_idle(probe);
    CHECK_EQ(status.at("running").get<bool>(), false);
    CHECK(status.at("pushed").get<int>() >= 1);
    probe.stop();
}

void test_probe_publish_failure_seam() {
    auto hub = std::make_shared<TrafficStreamHub>();
    DeterministicClock clock;
    int calls = 0;
    auto publish_fn = [&](const Json&) -> int {
        ++calls;
        if (calls == 1) throw std::runtime_error("boom");
        return 1;
    };
    TrafficStreamProbe probe(
        hub, [&] { return clock.now; }, publish_fn,
        [&](double si) { clock.advance(si); });

    PumpConfig cfg;
    cfg.scope = "global";
    cfg.steps = 1;
    cfg.si = 0.1;
    probe.start(cfg);
    Json status = wait_idle(probe);
    CHECK_EQ(status.at("last_hit").get<int>(), -1);
    CHECK(!status.at("last_err").get<std::string>().empty());
    CHECK(status.at("last_err").get<std::string>().find("boom") !=
          std::string::npos);

    // A succeeding later frame restores the hit count and clears the error.
    PumpConfig second;
    second.scope = "global";
    second.steps = 1;
    second.si = 0.1;
    probe.start(second);
    status = wait_idle(probe);
    CHECK_EQ(status.at("last_hit").get<int>(), 1);
    CHECK(status.at("last_err").get<std::string>().empty());
    probe.stop();
}

void test_probe_single_slot_replaces_previous() {
    auto hub = std::make_shared<TrafficStreamHub>();
    TrafficStreamProbe probe(hub, [] { return 0.0; }, {}, {});

    PumpConfig first;
    first.scope = "global";
    first.steps = 100;
    first.si = 0.1;
    probe.start(first);

    PumpConfig second;
    second.scope = "torrent:second";
    second.steps = 1;
    second.si = 0.1;
    probe.start(second);

    const Json status = wait_idle(probe);
    CHECK_EQ(status.at("scope").get<std::string>(), std::string("torrent:second"));
    probe.stop();
}

void test_probe_concurrent_start_stop() {
    auto hub = std::make_shared<TrafficStreamHub>();
    TrafficStreamProbe probe(hub, [] { return 0.0; }, {}, [](double) {});

    std::vector<std::thread> threads;
    for (int t = 0; t < 4; ++t) {
        threads.emplace_back([&probe] {
            for (int round = 0; round < 20; ++round) {
                PumpConfig cfg;
                cfg.scope = "global";
                cfg.steps = 1;
                cfg.si = 0.1;
                probe.start(cfg);
                probe.stop();
            }
        });
    }
    for (auto& thread : threads) thread.join();

    const Json status = probe.status();
    CHECK_EQ(status.at("running").get<bool>(), false);
    probe.stop();
}

}  // namespace

int main() {
    test_hub_per_connection_queues();
    test_hub_seq_resets_after_unsubscribe();
    test_hub_counts_separated_by_scope();
    test_hub_queue_full_drops_overflow();
    test_probe_rejects_bad_input();
    test_probe_steps_self_stop_with_subscriber();
    test_probe_no_subscriber_last_hit_zero();
    test_probe_stop_clears_state();
    test_probe_ttl_self_stop();
    test_probe_publish_failure_seam();
    test_probe_single_slot_replaces_previous();
    test_probe_concurrent_start_stop();
    return auto_qb::test::finish("traffic_stream_probe");
}
