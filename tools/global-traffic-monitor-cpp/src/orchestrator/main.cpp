// orchestrator 可执行入口。骨架阶段只有 --build-info 与用法, 没有 ETW / 管道 / HTTP / 服务逻辑。
#include "gtm/cli.hpp"

int wmain(const int argc, wchar_t* argv[]) {
    return gtm::cli::run(argc, argv, "global-traffic-monitor-cpp");
}
