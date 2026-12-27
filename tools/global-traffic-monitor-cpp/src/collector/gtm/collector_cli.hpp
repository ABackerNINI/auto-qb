// collector 命令行入口: --service / --install / --uninstall / --upgrade / --dump / --probe / --build-info / --help。
#pragma once

#include <cstdio>

#include "gtm/build_info.hpp"
#include "gtm/platform.hpp"

namespace gtm::collector {

void print_usage(std::FILE* out, const char* product) noexcept;

// 生产入口: 构造真实平台适配后转交 run_with_deps。
int run(int argc, wchar_t* argv[], const char* product) noexcept;

// 可注入替身的入口, 供单测隔离 ETW / 管道 / 服务管理器。
int run_with_deps(int argc, wchar_t* argv[],
                  const CollectorDeps& deps,
                  const BuildInfo& info,
                  const char* product,
                  std::FILE* out,
                  std::FILE* err) noexcept;

}  // namespace gtm::collector
