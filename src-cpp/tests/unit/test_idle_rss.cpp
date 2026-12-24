#include "test_framework.hpp"

#include <filesystem>
#include <string>

#ifdef __linux__
#include <sys/resource.h>
#include <unistd.h>
#endif

#include "auto_qb/runtime/runtime.hpp"
#include "auto_qb/state_ledger/state.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"

int main() {
#ifdef __linux__
    // ru_maxrss is KiB on Linux; idle skeleton process is expected <= 15 MiB.
    struct rusage usage {};
    getrusage(RUSAGE_SELF, &usage);
    const long rss_kib = usage.ru_maxrss;
    std::cout << "idle maxrss_kib=" << rss_kib << "\n";
    CHECK(rss_kib <= 15 * 1024);
#else
    std::cout << "idle RSS check skipped on non-Linux host\n";
#endif
    return auto_qb::test::finish("idle_rss");
}