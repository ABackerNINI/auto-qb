#include "gtm/orchestrator_cli.hpp"

#include <cstdio>
#include <string>
#include <string_view>

namespace gtm::orch {

OrchestratorCliOptions parse_orchestrator_cli(int argc, wchar_t* argv[]) {
    OrchestratorCliOptions opt;
    for (int i = 1; i < argc; ++i) {
        const std::wstring_view arg = argv[i] != nullptr ? argv[i] : L"";
        if (arg == L"--build-info") {
            opt.build_info = true;
        } else if (arg == L"--help" || arg == L"-h") {
            opt.help = true;
        } else if (arg == L"--autostart") {
            opt.autostart = true;
        } else if (arg == L"run") {
            opt.run = true;
        } else if (arg == L"--data-dir") {
            if (i + 1 >= argc || argv[i + 1] == nullptr || argv[i + 1][0] == L'\0') {
                opt.bad = true;
                opt.error = "--data-dir 需要一个目录参数";
                break;
            }
            opt.data_dir = argv[++i];
        } else {
            opt.bad = true;
            std::string narrow;
            for (const wchar_t ch : arg) {
                narrow.push_back(ch < 128 ? static_cast<char>(ch) : '?');
            }
            opt.error = "unknown option: " + narrow;
            break;
        }
    }
    if (!opt.bad && opt.build_info + opt.help > 1) {
        opt.bad = true;
        opt.error = "options cannot be combined";
    }
    return opt;
}

void print_orchestrator_help(std::FILE* out) {
    std::fputs("usage: global-traffic-monitor-cpp [--data-dir DIR] [--autostart] [run]\n"
               "       global-traffic-monitor-cpp --build-info | --help\n\n"
               "options:\n"
               "  --data-dir DIR   override data directory (env GLOBAL_TRAFFIC_MONITOR_CPP_DATA_DIR)\n"
               "  --autostart      carry launch intent to register HKCU Run when config.autostart=true\n"
               "  run              run the sampling loop (default)\n"
               "  --build-info     print name, version, source fingerprint and toolchain\n"
               "  --help, -h       show this help\n\n"
               "exit codes: 0 ok, 1 failure, 2 usage\n", out);
}

int run_orchestrator_cli(int argc, wchar_t* argv[], const gtm::BuildInfo& info,
                         std::FILE* out, std::FILE* err,
                         const std::function<int(const OrchestratorCliOptions&)>& on_run) {
    const auto opt = parse_orchestrator_cli(argc, argv);
    if (opt.bad) {
        std::fprintf(err, "error: %s\n", opt.error.c_str());
        print_orchestrator_help(err);
        return gtm::cli::kExitUsage;
    }
    if (opt.build_info) {
        gtm::cli::print_build_info(out, info, "global-traffic-monitor-cpp");
        return gtm::cli::kExitOk;
    }
    if (opt.help) {
        print_orchestrator_help(out);
        return gtm::cli::kExitOk;
    }
    return on_run ? on_run(opt) : gtm::cli::kExitFailure;
}

}  // namespace gtm::orch
