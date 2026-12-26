#include "test_framework.hpp"

#include <chrono>
#include <cmath>
#include <string>

#include "auto_qb/platform/event_loop.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"

int main() {
    using namespace std::chrono;
    constexpr int kSeeds = 5000;
    auto_qb::contracts::SyncResult full;
    full.rid = 1;
    full.full_update = true;
    for (int i = 0; i < kSeeds; ++i) {
        auto_qb::contracts::Torrent t;
        t.id = "seed-" + std::to_string(i);
        t.name = t.id;
        t.size = 4096;
        full.torrents[t.id] = t.clone();
    }
    auto_qb::torrent_store::TorrentStore store;
    auto_qb::platform::EventLoop loop;
    const auto start = steady_clock::now();
    double max_drift_ms = 0.0;
    int ticks = 0;
    for (int k = 1; k <= 3; ++k) {
        const auto expected = start + milliseconds(2000 * k);
        loop.schedule_after(milliseconds(2000 * k), [&, k, expected] {
            store.apply_sync(full);
            const auto actual = steady_clock::now();
            const double drift = std::chrono::duration<double, std::milli>(actual - expected).count();
            max_drift_ms = std::max(max_drift_ms, std::abs(drift));
            ++ticks;
            if (k == 3) loop.stop();
        });
    }
    loop.run();
    CHECK_EQ(ticks, 3);
    CHECK_EQ(store.snapshot()->size(), static_cast<std::size_t>(kSeeds));
    CHECK(max_drift_ms <= 1000.0);
    std::cout << "5000-seed tick replay: ticks=" << ticks << " max_drift_ms=" << max_drift_ms << "\n";
    return auto_qb::test::finish("tick_drift");
}