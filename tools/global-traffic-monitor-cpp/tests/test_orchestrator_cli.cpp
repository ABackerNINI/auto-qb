#include <cstdio>
#include <string>
#include <vector>

#include "doctest/doctest.h"

#include "gtm/cli.hpp"
#include "gtm/orchestrator_cli.hpp"

namespace {

struct CliResult {
    int code = -1;
    std::string out;
    std::string err;
    gtm::orch::OrchestratorCliOptions received;
    bool ran = false;
};

std::string capture(std::FILE* file) {
    std::rewind(file);
    std::string text;
    char buffer[256];
    std::size_t n = 0;
    while ((n = std::fread(buffer, 1, sizeof buffer, file)) > 0) {
        text.append(buffer, n);
    }
    return text;
}

CliResult run_cli(std::vector<std::wstring> args) {
    std::vector<std::wstring> storage{L"global-traffic-monitor-cpp"};
    storage.insert(storage.end(), args.begin(), args.end());
    std::vector<wchar_t*> argv;
    for (auto& item : storage) {
        argv.push_back(item.data());
    }
    std::FILE* out = nullptr;
    std::FILE* err = nullptr;
    REQUIRE(tmpfile_s(&out) == 0);
    REQUIRE(tmpfile_s(&err) == 0);
    const gtm::BuildInfo info{"0.1.0", "abc123", "MSVC 19.52.37032"};
    CliResult result;
    result.code = gtm::orch::run_orchestrator_cli(
        static_cast<int>(argv.size()), argv.data(), info, out, err,
        [&](const gtm::orch::OrchestratorCliOptions& opt) {
            result.ran = true;
            result.received = opt;
            return gtm::cli::kExitOk;
        });
    result.out = capture(out);
    result.err = capture(err);
    std::fclose(out);
    std::fclose(err);
    return result;
}

}  // namespace

TEST_CASE("orchestrator CLI parse rejects missing/empty --data-dir, unknown options and mutual exclusion") {
    const auto missing = run_cli({L"--data-dir"});
    CHECK(missing.code == gtm::cli::kExitUsage);
    CHECK(missing.err.find("--data-dir 需要一个目录参数") != std::string::npos);
    CHECK_FALSE(missing.ran);

    const auto empty = run_cli({L"--data-dir", L""});
    CHECK(empty.code == gtm::cli::kExitUsage);
    CHECK(empty.err.find("--data-dir 需要一个目录参数") != std::string::npos);

    const auto unknown = run_cli({L"--nope"});
    CHECK(unknown.code == gtm::cli::kExitUsage);
    CHECK(unknown.err.find("unknown option: --nope") != std::string::npos);

    const auto combined = run_cli({L"--build-info", L"--help"});
    CHECK(combined.code == gtm::cli::kExitUsage);
    CHECK(combined.err.find("options cannot be combined") != std::string::npos);
    CHECK(combined.err.find("usage: global-traffic-monitor-cpp") != std::string::npos);
}

TEST_CASE("orchestrator CLI --build-info and --help return kExitOk") {
    const auto info = run_cli({L"--build-info"});
    CHECK(info.code == gtm::cli::kExitOk);
    CHECK(info.err.empty());
    CHECK(info.out.find("name=global-traffic-monitor-cpp\n") == 0);
    CHECK(info.out.find("version=0.1.0\n") != std::string::npos);
    CHECK_FALSE(info.ran);

    const auto help = run_cli({L"--help"});
    CHECK(help.code == gtm::cli::kExitOk);
    CHECK(help.out.find("--autostart") != std::string::npos);
    CHECK(help.out.find("exit codes: 0 ok, 1 failure, 2 usage") != std::string::npos);
    CHECK(run_cli({L"-h"}).code == gtm::cli::kExitOk);
}

TEST_CASE("orchestrator CLI --autostart / run / --data-dir reach injected entry point") {
    const auto with_intent = run_cli({L"run", L"--autostart", L"--data-dir", L"D:\\gtm-data"});
    CHECK(with_intent.code == gtm::cli::kExitOk);
    REQUIRE(with_intent.ran);
    CHECK(with_intent.received.run);
    CHECK(with_intent.received.autostart);
    CHECK(with_intent.received.data_dir == L"D:\\gtm-data");

    const auto without_intent = run_cli({L"run", L"--data-dir", L"D:\\gtm-data"});
    CHECK(without_intent.code == gtm::cli::kExitOk);
    REQUIRE(without_intent.ran);
    CHECK(without_intent.received.run);
    CHECK_FALSE(without_intent.received.autostart);

    const auto bare = run_cli({});
    CHECK(bare.code == gtm::cli::kExitOk);
    REQUIRE(bare.ran);
    CHECK_FALSE(bare.received.bad);
    CHECK_FALSE(bare.received.autostart);
}
