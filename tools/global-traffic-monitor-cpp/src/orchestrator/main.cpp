// 编排层可执行入口: CLI、依赖装配、采样循环与控制面生命周期。
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <memory>
#include <string>
#include <thread>
#include <vector>

#include "gtm/build_info.hpp"
#include "gtm/cli.hpp"
#include "gtm/pipe_server.hpp"
#include "gtm/http_server.hpp"
#include "gtm/orchestrator.hpp"
#include "gtm/orchestrator_cli.hpp"
#include "gtm/orch_platform.hpp"

int wmain(const int argc, wchar_t* argv[]) {
    return gtm::orch::run_orchestrator_cli(
        argc, argv, gtm::build_info(), stdout, stderr,
        [](const gtm::orch::OrchestratorCliOptions& opt) {
            const auto paths = gtm::orch::resolve_paths(opt.data_dir);
            gtm::orch::OrchestratorDeps deps;
            deps.autostart_intent = opt.autostart;  // D13/D19: --autostart 只是本次拉起的注册意图
            deps.nic = gtm::orch::make_nic_counters().release();
            deps.pipe = new gtm::collector::PipeClient();
            deps.registry = gtm::orch::make_autostart_registry().release();
            deps.lock = gtm::orch::make_instance_lock(paths.lock_file).release();
            deps.collector_actions = gtm::orch::make_collector_actions(
                std::wstring(paths.exe_path.substr(0, paths.exe_path.find_last_of(L"\\/")))).release();
            deps.pusher = gtm::orch::make_http_pusher().release();
            deps.logger = gtm::orch::make_file_logger(paths.log_file).release();
            deps.clock = gtm::Clock{
                [] { return std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count(); },
                [] { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); },
            };

            // 所有权转交 RAII 指针集合, 保证任意退出路径释放。
            std::vector<std::unique_ptr<gtm::orch::INicCounters>> nic_owners;
            std::vector<std::unique_ptr<gtm::collector::IPipeClient>> pipe_owners;
            std::vector<std::unique_ptr<gtm::orch::IRegistry>> registry_owners;
            std::vector<std::unique_ptr<gtm::orch::IInstanceLock>> lock_owners;
            std::vector<std::unique_ptr<gtm::orch::ICollectorActions>> collector_owners;
            std::vector<std::unique_ptr<gtm::orch::IPusher>> pusher_owners;
            std::vector<std::unique_ptr<gtm::orch::ILogger>> logger_owners;
            nic_owners.emplace_back(deps.nic);
            pipe_owners.emplace_back(deps.pipe);
            registry_owners.emplace_back(deps.registry);
            lock_owners.emplace_back(deps.lock);
            collector_owners.emplace_back(deps.collector_actions);
            pusher_owners.emplace_back(deps.pusher);
            logger_owners.emplace_back(deps.logger);

            gtm::orch::OrchestratorCore core(paths, deps);
            std::string error;
            if (!core.initialize(error)) {
                std::fprintf(stderr, "error: %s\n", error.c_str());
                // close() 仅在 initialize 成功后才 remove_endpoint/forced_flush;
                // 锁失败时绝不删除运行中实例的 endpoint.json(F9/F10)。
                core.close();
                return gtm::cli::kExitFailure;
            }
            gtm::orch::ControlServer server(core, core.token(), core.config().http_host, core.config().http_port);
            if (!server.start(error)) {
                std::fprintf(stderr, "error: %s\n", error.c_str());
                core.close();
                return gtm::cli::kExitFailure;
            }
            core.set_http_port(server.port());

            while (!core.stop_requested()) {
                core.sample_once();
                const double interval = core.config().sample_interval;
                const auto deadline = std::chrono::steady_clock::now() + std::chrono::duration<double>(interval);
                while (!core.stop_requested() && std::chrono::steady_clock::now() < deadline) {
                    const auto remaining = std::chrono::duration_cast<std::chrono::milliseconds>(
                        deadline - std::chrono::steady_clock::now());
                    if (remaining <= std::chrono::milliseconds(0)) break;
                    std::this_thread::sleep_for(std::min(remaining, std::chrono::milliseconds(200)));
                }
            }
            server.stop();
            core.close();
            return gtm::cli::kExitOk;
        });
}
