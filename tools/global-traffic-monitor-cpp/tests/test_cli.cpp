#include <algorithm>
#include <cstdio>
#include <string>
#include <vector>

#include "doctest/doctest.h"

#include "gtm/build_info.hpp"
#include "gtm/cli.hpp"

namespace {

constexpr const char* kProduct = "product-under-test";

std::string read_all(std::FILE* file) {
    std::string text;
    char buffer[256];
    std::size_t count = 0;
    while ((count = std::fread(buffer, 1, sizeof buffer, file)) > 0) {
        text.append(buffer, count);
    }
    return text;
}

// 用临时文件接住 stdout / stderr 两路输出。
struct Captured {
    int exit_code = -1;
    std::string out;
    std::string err;
};

Captured run_cli(std::vector<std::wstring> arguments) {
    std::vector<std::wstring> storage{L"program"};
    storage.insert(storage.end(), arguments.begin(), arguments.end());
    std::vector<wchar_t*> argv;
    for (std::wstring& item : storage) {
        argv.push_back(item.data());
    }
    std::FILE* out = nullptr;
    std::FILE* err = nullptr;
    REQUIRE(tmpfile_s(&out) == 0);
    REQUIRE(tmpfile_s(&err) == 0);
    REQUIRE(out != nullptr);
    REQUIRE(err != nullptr);
    Captured captured;
    captured.exit_code = gtm::cli::run(static_cast<int>(argv.size()), argv.data(), kProduct, out, err);
    std::rewind(out);
    captured.out = read_all(out);
    std::rewind(err);
    captured.err = read_all(err);
    std::fclose(out);
    std::fclose(err);
    return captured;
}

}  // namespace

TEST_CASE("--build-info prints the four contract lines and exits 0") {
    const Captured captured = run_cli({L"--build-info"});
    const gtm::BuildInfo info = gtm::build_info();
    CHECK(captured.exit_code == gtm::cli::kExitOk);
    CHECK(captured.err.empty());
    CHECK(captured.out == std::string("name=") + kProduct + "\n" +
                              "version=" + info.version + "\n" +
                              "fingerprint=" + info.fingerprint + "\n" +
                              "toolchain=" + info.toolchain + "\n");
}

TEST_CASE("--build-info output has exactly four lines and nothing on stderr") {
    const Captured captured = run_cli({L"--build-info"});
    CHECK(std::count(captured.out.begin(), captured.out.end(), '\n') == 4);
    CHECK(captured.err.empty());
}

TEST_CASE("--help and -h print usage to stdout and exit 0") {
    for (const wchar_t* flag : {L"--help", L"-h"}) {
        CAPTURE(flag);
        const Captured captured = run_cli({flag});
        CHECK(captured.exit_code == gtm::cli::kExitOk);
        CHECK(captured.err.empty());
        CHECK(captured.out.find("usage: ") != std::string::npos);
        CHECK(captured.out.find(kProduct) != std::string::npos);
        CHECK(captured.out.find("--build-info") != std::string::npos);
        CHECK(captured.out.find("exit codes: 0 ok, 1 failure, 2 usage") != std::string::npos);
    }
}

TEST_CASE("no arguments is a usage error") {
    const Captured captured = run_cli({});
    CHECK(captured.exit_code == gtm::cli::kExitUsage);
    CHECK(captured.out.empty());
    CHECK(captured.err.find("usage: ") != std::string::npos);
}

TEST_CASE("unknown option names the option and exits 2") {
    const Captured captured = run_cli({L"--nope"});
    CHECK(captured.exit_code == gtm::cli::kExitUsage);
    CHECK(captured.out.empty());
    CHECK(captured.err.find("error: unknown option: --nope") != std::string::npos);
    CHECK(captured.err.find("usage: ") != std::string::npos);
}

TEST_CASE("empty argument is an unknown option and exits 2") {
    const Captured captured = run_cli({L"--build-info", L""});
    CHECK(captured.exit_code == gtm::cli::kExitUsage);
    CHECK(captured.out.empty());
    CHECK(captured.err.find("error: unknown option: ") != std::string::npos);
    CHECK(captured.err.find("usage: ") != std::string::npos);
}

TEST_CASE("options cannot be combined or repeated") {
    CHECK(run_cli({L"--build-info", L"--help"}).exit_code == gtm::cli::kExitUsage);
    CHECK(run_cli({L"--build-info", L"--build-info"}).exit_code == gtm::cli::kExitUsage);
    CHECK(run_cli({L"--build-info", L"extra"}).exit_code == gtm::cli::kExitUsage);
    CHECK(run_cli({L"-h", L"-h"}).exit_code == gtm::cli::kExitUsage);
}

TEST_CASE("exit code convention is 0 / 1 / 2") {
    CHECK(gtm::cli::kExitOk == 0);
    CHECK(gtm::cli::kExitFailure == 1);
    CHECK(gtm::cli::kExitUsage == 2);
}
