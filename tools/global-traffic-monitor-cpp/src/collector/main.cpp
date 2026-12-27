// collector 可执行入口: 服务/安装/卸载/升级/快照/探针/构建信息。
#include "gtm/collector_cli.hpp"

int wmain(const int argc, wchar_t* argv[]) {
    return gtm::collector::run(argc, argv, "global-traffic-monitor-cpp-collector");
}
