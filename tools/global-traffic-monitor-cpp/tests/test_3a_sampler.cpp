#include <memory>
#include <string>

#include "doctest/doctest.h"

#include "gtm/sampler.hpp"
#include "test_3a_support.hpp"

namespace {

// 用注入的计数序列驱动采样窗口算法, 不依赖任何真实时钟或系统计数器。
struct Harness {
    gtm::test::FakeClock clock;
    gtm::NicCounters nic;
    gtm::CollectorQuery collector;
    gtm::State state;
    std::unique_ptr<gtm::Sampler> sampler;

    Harness() {
        clock.wall = gtm::test::epoch_for_local_date(2026, 12, 27, 12);
        nic.ok = true;
        nic.counters["eth0"] = {1000, 2000};
        collector.installed = true;
        collector.ok = true;
        collector.snapshot = gtm::test::make_snapshot("sess-A", 0, 0, 0, 0);
        rebuild();
    }

    void rebuild() {
        sampler = std::make_unique<gtm::Sampler>(
            clock.clock(),
            [this] { return nic; },
            [this] { return collector; });
    }

    void set_nic(std::uint64_t up, std::uint64_t down) { nic.counters["eth0"] = {up, down}; }

    gtm::SampleOutcome tick(double seconds = 5.0, bool imported = false) {
        clock.advance(seconds);
        return sampler->sample_once(state, 5.0, 0, imported);
    }
};

}  // namespace

TEST_CASE("baseline first frame establishes baselines without inflating") {
    Harness h;
    auto out = h.tick();
    CHECK(out.delta_total_up == 0);
    CHECK(out.delta_total_down == 0);
    CHECK(out.day_row.total_up == 0);
    CHECK(out.wan_available);
    h.set_nic(1100, 2200);
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 30, 60, 70, 140);
    out = h.tick();
    CHECK(out.delta_total_up == 100);
    CHECK(out.delta_total_down == 200);
    CHECK(out.delta_wan_up == 70);
    CHECK(out.delta_lan_up == 30);
    CHECK(out.day_row.wan_up == 70);
    CHECK(out.day_row.lan_up == 30);
    CHECK(out.day_row.gap_count == 0);
}

TEST_CASE("scenario 1: machine reboot zeroes both counters without inflation") {
    Harness h;
    REQUIRE_FALSE(h.tick().gap_window);
    h.set_nic(1100, 2200);
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 30, 60, 70, 140);
    REQUIRE_FALSE(h.tick().gap_window);
    const auto before_up = h.state.day_up;
    const auto before_wan = h.state.day_wan_up.value();

    // 重启机器: 两个计数器同时归零, 服务给出新会话。
    h.set_nic(10, 20);
    h.collector.snapshot = gtm::test::make_snapshot("sess-B", 1, 2, 3, 4);
    auto out = h.tick();
    CHECK(out.gap_window);
    CHECK(out.gap_reason == "collector_session_changed");
    CHECK(out.delta_total_up == 0);  // 逐网卡回退记 0 + 告警
    CHECK(out.delta_total_down == 0);
    CHECK(h.state.day_up == before_up);
    CHECK(h.state.day_wan_up == before_wan);
    CHECK(h.state.collector.session_id == "sess-B");
    CHECK(h.state.day_gap_count == 1);

    h.set_nic(30, 50);
    h.collector.snapshot = gtm::test::make_snapshot("sess-B", 5, 10, 15, 20);
    out = h.tick();
    CHECK_FALSE(out.gap_window);
    CHECK(out.delta_total_up == 20);
    CHECK(out.delta_wan_up == 12);
    CHECK(out.delta_lan_up == 4);
}

TEST_CASE("scenario 2: collector restart counts total into WAN as gap and re-baselines") {
    Harness h;
    REQUIRE_FALSE(h.tick().gap_window);
    h.set_nic(1100, 2200);
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 30, 60, 70, 140);
    REQUIRE_FALSE(h.tick().gap_window);

    // 服务重启: 采集计数归零而网卡计数不归零。
    h.set_nic(1300, 2600);
    h.collector.snapshot = gtm::test::make_snapshot("sess-B", 1, 1, 2, 2);
    auto out = h.tick();
    CHECK(out.gap_window);
    CHECK(out.gap_reason == "collector_session_changed");
    CHECK(out.delta_total_up == 200);
    CHECK(out.delta_total_down == 400);
    CHECK(out.delta_wan_up == 200);  // 整个总量计入公网
    CHECK(out.delta_lan_up == 0);
    CHECK(h.state.day_gap_count == 1);
    CHECK(h.state.day_gap_seconds == doctest::Approx(5.0));

    h.set_nic(1400, 2800);
    h.collector.snapshot = gtm::test::make_snapshot("sess-B", 11, 21, 22, 42);
    out = h.tick();
    CHECK_FALSE(out.gap_window);
    CHECK(out.delta_wan_up == 20);
    CHECK(out.delta_lan_up == 10);
}

TEST_CASE("scenario 3: single pipe timeout then recovery with unchanged session") {
    Harness h;
    REQUIRE_FALSE(h.tick().gap_window);
    h.set_nic(1100, 2200);
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 30, 60, 70, 140);
    REQUIRE_FALSE(h.tick().gap_window);

    // 一次超时: 已装但要不到快照 = 缺口窗口。
    h.set_nic(1300, 2600);
    h.collector.ok = false;
    h.collector.error = "WaitNamedPipeW failed";
    auto out = h.tick();
    CHECK(out.gap_window);
    CHECK(out.gap_reason == "snapshot_unavailable");
    CHECK(out.delta_wan_up == 200);
    CHECK(h.state.day_gap_count == 1);

    // 恢复: 会话标识不变, 上一窗口是缺口 => 本窗口只重立基线, 不重复补记。
    h.collector.ok = true;
    h.collector.error.clear();
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 31, 61, 271, 341);
    out = h.tick();
    CHECK(out.gap_window);
    CHECK(out.gap_reason == "previous_window_gap");
    CHECK(out.delta_total_up == 0);  // 网卡未增长
    CHECK(out.delta_wan_up == 0);
    CHECK(h.state.day_gap_count == 2);

    h.set_nic(1400, 2800);
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 41, 71, 281, 351);
    out = h.tick();
    CHECK_FALSE(out.gap_window);
    CHECK(out.delta_wan_up == 10);
    CHECK(out.delta_lan_up == 10);
}

TEST_CASE("scenario 4: orchestrator restart diffs downtime normally despite persisted gap flag") {
    Harness h;
    REQUIRE_FALSE(h.tick().gap_window);
    h.set_nic(1100, 2200);
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 30, 60, 70, 140);
    REQUIRE_FALSE(h.tick().gap_window);
    const auto saved = h.state;
    REQUIRE(saved.prev_window_gap == false);
    // 编排层停机前最后一次为缺口, 停机期间服务累计继续增长。
    h.collector.ok = false;
    h.tick();
    REQUIRE(h.state.prev_window_gap);
    h.state.last_sample_wall = gtm::test::epoch_for_local_date(2026, 12, 27, 13);
    h.state.last_sample_mono += 3600.0;
    const auto persisted = h.state;
    const auto day_up_before = persisted.day_up;
    const auto day_wan_before = persisted.day_wan_up.value();

    // 新进程读回 state.json, 注入新时钟与计数器(停机期间 +1000 / +2000)。
    Harness restarted;
    restarted.state = persisted;
    restarted.clock = h.clock;
    restarted.clock.advance(3600.0);
    restarted.set_nic(2300, 4600);
    restarted.collector.snapshot = gtm::test::make_snapshot("sess-A", 130, 260, 1070, 2140);
    restarted.rebuild();
    auto out = restarted.tick(5.0);
    CHECK_FALSE(out.gap_window);  // 编排层自身停机时段照常差分
    CHECK(out.delta_total_up == 1200);
    CHECK(out.delta_wan_up == 1000);
    CHECK(out.delta_lan_up == 100);
    CHECK(restarted.state.day_up == day_up_before + 1200);
    CHECK(restarted.state.day_wan_up == day_wan_before + 1000);
    CHECK_FALSE(restarted.state.prev_window_gap);
}

TEST_CASE("scenario 5: day roll only advances; rollback pins day and keeps accumulation") {
    Harness h;
    h.clock.wall = gtm::test::epoch_for_local_date(2026, 12, 27, 23, 59, 45);
    REQUIRE_FALSE(h.tick().gap_window);
    h.set_nic(1100, 2200);
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 30, 60, 70, 140);
    REQUIRE_FALSE(h.tick().gap_window);

    // 跨零点: 整笔采样归新的一天。
    h.clock.wall = gtm::test::epoch_for_local_date(2026, 12, 28, 0, 0, 0);
    h.clock.mono += 5.0;
    h.set_nic(1200, 2400);
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 40, 80, 80, 160);
    auto out = h.tick(5.0);
    CHECK(out.day_rolled);
    CHECK(h.state.day == "2026-12-28");
    CHECK(h.state.day_up == 100);
    CHECK(h.state.day_wan_up == 10);
    CHECK(h.state.day_lan_up == 10);

    // 挂钟回跳跨日界: 告警, 钉住原日界, 累计不清零。
    h.clock.wall = gtm::test::epoch_for_local_date(2026, 12, 27, 20, 0, 0);
    h.clock.mono += 5.0;
    h.set_nic(1300, 2600);
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 50, 100, 90, 180);
    out = h.tick(5.0);
    CHECK(out.clock_rollback);
    CHECK(h.state.day == "2026-12-28");
    CHECK(h.state.day_up == 200);
    CHECK(h.state.day_wan_up == 20);
    CHECK(h.state.day == "2026-12-28");
}

TEST_CASE("scenario 6: WAN unavailable -> available mid-day -> unavailable again") {
    Harness h;
    h.collector.installed = false;
    h.collector.ok = false;
    auto out = h.tick();
    CHECK_FALSE(out.wan_available);
    CHECK_FALSE(out.day_row.wan_up.has_value());
    CHECK_FALSE(out.day_row.lan_up.has_value());
    CHECK(out.day_row.wan_unavailable);
    CHECK(h.state.day_gap_count == 0);

    h.set_nic(1100, 2200);
    out = h.tick();
    CHECK(h.state.day_up == 100);
    CHECK(h.state.day_gap_count == 0);  // 无公网数据状态不产生缺口

    // 日内由无到有: 此前总量一次性补记进公网。
    h.collector.installed = true;
    h.collector.ok = true;
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 10, 20, 30, 40);
    out = h.tick();
    CHECK(out.wan_available);
    CHECK(out.gap_window);
    CHECK(out.gap_reason == "wan_became_available");
    CHECK(out.day_row.wan_up == 100);
    CHECK(out.day_row.wan_down == 200);
    CHECK(out.day_row.lan_up == 0);
    CHECK_FALSE(out.day_row.wan_unavailable);
    CHECK(h.state.day_gap_count == 1);

    h.set_nic(1200, 2400);
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 20, 40, 50, 80);
    out = h.tick();
    CHECK_FALSE(out.gap_window);
    CHECK(out.day_row.wan_up == 120);
    CHECK(out.day_row.lan_up == 10);

    // 日内由有到无: 保留已累计值, 后续窗口按缺口处理, 不回写 '-'。
    h.collector.installed = false;
    h.collector.ok = false;
    h.set_nic(1300, 2600);
    out = h.tick();
    CHECK(out.gap_window);
    CHECK(out.gap_reason == "collector_removed");
    CHECK(out.wan_available);
    CHECK(out.day_row.wan_up == 220);
    CHECK(out.day_row.lan_up == 10);
    CHECK(h.state.day_gap_count == 2);
}

TEST_CASE("incomplete window adds unaccounted total to WAN and leaves a trace") {
    Harness h;
    REQUIRE_FALSE(h.tick().gap_window);
    h.set_nic(1100, 2200);
    // 总量 100/200, 内网 10/10, 公网 20/20, 丢事件 1 => 未解释 70/170 计入公网。
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 10, 10, 20, 20, 1, 0);
    const auto out = h.tick();
    CHECK_FALSE(out.gap_window);
    CHECK(out.incomplete_window);
    CHECK(out.delta_wan_up == 90);
    CHECK(out.delta_wan_down == 190);
    CHECK(out.delta_lan_up == 10);
    CHECK(h.state.day_gap_count == 0);
}

TEST_CASE("sleep wake lands whole difference in current day and vanished NIC memory lasts 7 days") {
    Harness h;
    REQUIRE_FALSE(h.tick().gap_window);
    h.nic.counters["vmnet1"] = {500, 500};
    h.tick();
    // 睡 2 小时, 网卡计数大幅增长, 单调钟一起前进。
    h.clock.advance(7200.0);
    h.set_nic(10100, 20200);
    h.nic.counters["vmnet1"] = {600, 600};
    h.collector.snapshot = gtm::test::make_snapshot("sess-A", 100, 200, 9000, 18000);
    auto out = h.sampler->sample_once(h.state, 5.0, 0, false);
    CHECK(out.dt_seconds == doctest::Approx(7200.0));
    CHECK(out.delta_total_up == 9200);  // eth0 9100 + 消失又回来的 vmnet1 100
    CHECK(h.state.nic_baseline.count("vmnet1") == 1);

    // 超过 7 天未见清理记忆。
    h.nic.counters.erase("vmnet1");
    h.clock.advance(8.0 * 86400.0);
    out = h.sampler->sample_once(h.state, 5.0, 0, false);
    CHECK(h.state.nic_baseline.count("vmnet1") == 0);
}

TEST_CASE("sampler covers counter reset with same session, NIC failure, empty adapters and rate warning") {
    // 会话不变但快照计数回退 -> collector_counter_reset, 不重复累加。
    {
        Harness h;
        REQUIRE_FALSE(h.tick().gap_window);
        h.set_nic(1100, 2200);
        h.collector.snapshot = gtm::test::make_snapshot("sess-A", 30, 60, 70, 140);
        REQUIRE_FALSE(h.tick().gap_window);
        h.set_nic(1200, 2400);
        h.collector.snapshot = gtm::test::make_snapshot("sess-A", 1, 2, 3, 4);
        const auto out = h.tick();
        CHECK(out.gap_window);
        CHECK(out.gap_reason == "collector_counter_reset");
        CHECK(out.delta_total_up == 100);
        CHECK(out.delta_wan_up == 100);
        CHECK(out.delta_lan_up == 0);
        CHECK(h.state.day_gap_count == 1);
    }
    // NicCounters.ok=false: 总量按 0 计, 基线不动。
    {
        Harness h;
        REQUIRE_FALSE(h.tick().gap_window);
        h.set_nic(9999, 9999);
        h.nic.ok = false;
        h.nic.error = "GetIfTable2 failed";
        const auto out = h.tick();
        CHECK_FALSE(out.gap_window);
        CHECK(out.delta_total_up == 0);
        CHECK(out.delta_total_down == 0);
        CHECK(out.warnings.size() == 1);
        CHECK(out.warnings[0].find("网卡读数失败") != std::string::npos);
        CHECK(h.state.nic_baseline["eth0"].up == 1000);
    }
    // 空适配器列表
    {
        Harness h;
        h.nic.counters.clear();
        const auto out = h.tick();
        CHECK(out.delta_total_up == 0);
        CHECK(out.warnings.size() == 1);
        CHECK(out.warnings[0].find("无适配器通过过滤") != std::string::npos);
    }
    // 单卡速率告警
    {
        Harness h;
        REQUIRE_FALSE(h.tick().gap_window);
        h.set_nic(110000, 2200);
        h.collector.snapshot = gtm::test::make_snapshot("sess-A", 0, 0, 0, 0);
        h.clock.advance(5.0);
        const auto out = h.sampler->sample_once(h.state, 5.0, 1000, false);
        CHECK(out.delta_total_up == 109000);
        bool warned = false;
        for (const auto& w : out.warnings) {
            if (w.find("单卡速率告警") != std::string::npos) warned = true;
        }
        CHECK(warned);
    }
}

TEST_CASE("sampler compute_dt falls back to wall clock on monotonic rollback and clamps to 7 days") {
    Harness h;
    h.sampler->sample_once(h.state, 5.0, 0, false);
    const double saved_wall = h.state.last_sample_wall;
    // 单调钟回退, 挂钟前进 12 秒 -> dt 走挂钟差分。
    h.clock.wall += 12.0;
    h.clock.mono -= 50.0;
    const auto fallback = h.sampler->sample_once(h.state, 5.0, 0, false);
    CHECK(fallback.dt_seconds == doctest::Approx(12.0));
    CHECK(h.state.last_sample_wall >= saved_wall);

    // 超过 7 天上限钳制到 7*86400。
    Harness capped;
    capped.sampler->sample_once(capped.state, 5.0, 0, false);
    capped.clock.advance(10.0 * 86400.0);
    const auto out = capped.sampler->sample_once(capped.state, 5.0, 0, false);
    CHECK(out.dt_seconds == doctest::Approx(7.0 * 86400.0));
}
