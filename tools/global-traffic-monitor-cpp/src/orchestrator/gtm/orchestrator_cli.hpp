// 编排层可执行入口的 CLI 解析与帮助文案(可链接, 供单测注入)。
#pragma once

#include <cstdio>
#include <functional>
#include <string>

#include "gtm/build_info.hpp"
#include "gtm/cli.hpp"

namespace gtm::orch {

struct OrchestratorCliOptions {
    bool build_info = false;
    bool help = false;
    bool autostart = false;
    bool run = false;
    bool bad = false;
    std::wstring data_dir;
    std::string error;
};

[[nodiscard]] OrchestratorCliOptions parse_orchestrator_cli(int argc, wchar_t* argv[]);
void print_orchestrator_help(std::FILE* out);

// 注入式入口: 处理 --build-info/--help/用法错误, 运行分支交给 on_run。
[[nodiscard]] int run_orchestrator_cli(
    int argc, wchar_t* argv[], const gtm::BuildInfo& info,
    std::FILE* out, std::FILE* err,
    const std::function<int(const OrchestratorCliOptions&)>& on_run);

}  // namespace gtm::orch
