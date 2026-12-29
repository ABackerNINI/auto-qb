#include "gtm/collector_cli.hpp"

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <string>
#include <thread>
#include <vector>

#include <fcntl.h>
#include <io.h>

#include "gtm/adapter_prefixes.hpp"
#include "gtm/cli.hpp"
#include "gtm/collector_service.hpp"
#include "gtm/etw_session.hpp"
#include "gtm/pipe_server.hpp"
#include "gtm/service_manager.hpp"

namespace gtm::collector {
namespace {

std::string to_utf8(const std::wstring_view text) noexcept {
    if (text.empty()) {
        return {};
    }
    const int needed = ::WideCharToMultiByte(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                                              nullptr, 0, nullptr, nullptr);
    std::string out(static_cast<std::size_t>(needed > 0 ? needed : 0), '\0');
    if (needed > 0) {
        ::WideCharToMultiByte(CP_UTF8, 0, text.data(), static_cast<int>(text.size()),
                              out.data(), needed, nullptr, nullptr);
    }
    return out;
}

std::uint64_t epoch_seconds() noexcept {
    return static_cast<std::uint64_t>(
        std::chrono::duration_cast<std::chrono::seconds>(
            std::chrono::system_clock::now().time_since_epoch()).count());
}

void set_binary_output(std::FILE* out) noexcept {
    if (out == stdout) {
        _setmode(_fileno(stdout), _O_BINARY);
    }
}

enum class Command {
    None,
    BuildInfo,
    Help,
    Service,
    Install,
    Uninstall,
    Upgrade,
    Dump,
    Probe,
};

Command parse_command(const int argc, wchar_t* argv[], std::wstring& unknown) noexcept {
    if (argc < 2) {
        return Command::None;
    }
    const std::wstring_view arg = argv[1] != nullptr ? argv[1] : L"";
    if (arg == L"--build-info") return Command::BuildInfo;
    if (arg == L"--help" || arg == L"-h") return Command::Help;
    if (arg == L"--service") return Command::Service;
    if (arg == L"--install") return Command::Install;
    if (arg == L"--uninstall") return Command::Uninstall;
    if (arg == L"--upgrade") return Command::Upgrade;
    if (arg == L"--dump") return Command::Dump;
    if (arg == L"--probe") return Command::Probe;
    unknown = arg;
    return Command::None;
}

int usage_error(std::FILE* err, const char* product, const std::string& reason) noexcept {
    std::fprintf(err, "error: %s\n", reason.c_str());
    print_usage(err, product);
    return cli::kExitUsage;
}

int check_extra_args(const int argc, wchar_t* argv[], std::FILE* err, const char* product) noexcept {
    for (int i = 2; i < argc; ++i) {
        return usage_error(err, product, "unexpected argument: " +
                                             to_utf8(argv[i] != nullptr ? argv[i] : L""));
    }
    return cli::kExitOk;
}

// 从 ETW / 采集启动错误文本还原真实 Win32 退出码, 写入 SERVICE_STATUS.dwWin32ExitCode;
// 供 install() 在 SERVICE_STOPPED 时快速拿到真实失败原因(LocalService ETW 权限失败等)。
std::uint32_t startup_exit_code(const std::string& error) noexcept {
    if (error.find("Need to be an admin") != std::string::npos) {
        return ERROR_ACCESS_DENIED;
    }
    if (error.find("No more trace sessions available") != std::string::npos) {
        return ERROR_NO_SYSTEM_RESOURCES;
    }
    // EtwSession::start() 预检抛 "ETW session already exists",
    // krabsetw 则抛 "The trace session has already been registered"。
    if (error.find("already exists") != std::string::npos ||
        error.find("already been registered") != std::string::npos) {
        return ERROR_ALREADY_EXISTS;
    }
    constexpr const char* kKeys[] = {"status_code=", "status="};
    for (const char* key : kKeys) {
        const std::size_t pos = error.rfind(key);
        if (pos == std::string::npos) continue;
        const std::size_t digits = pos + std::char_traits<char>::length(key);
        std::uint32_t code = 0;
        std::size_t i = digits;
        for (; i < error.size() && error[i] >= '0' && error[i] <= '9'; ++i) {
            code = code * 10 + static_cast<std::uint32_t>(error[i] - '0');
        }
        if (i > digits && code != 0) return code;
    }
    return ERROR_GEN_FAILURE;
}

int cmd_service(const CollectorDeps& deps, std::FILE* err) noexcept {
    std::wstring error;
    bool body_ok = true;
    const bool ok = deps.service->dispatch([&](StopPredicate should_stop,
                                               RunningReporter report_running,
                                               StartFailureReporter report_start_failure) {
        // START_PENDING 期间已收到 STOP/SHUTDOWN: 不启动 ETW 采集, 也不报 RUNNING。
        if (should_stop()) {
            return;
        }
        Accumulator& accumulator = deps.etw->accumulator();
        CollectorService service(*deps.etw, *deps.adapters, *deps.pipe, accumulator,
                                 make_session_uuid(), epoch_seconds());
        std::string start_error;
        if (!service.start(start_error)) {
            std::fprintf(err, "error: collector start failed: %s\n", start_error.c_str());
            if (report_start_failure) {
                report_start_failure(startup_exit_code(start_error));
            }
            body_ok = false;
            return;
        }
        // 采集启动期间收到停止请求: 不报 RUNNING, 直接清理返回。
        if (should_stop()) {
            deps.etw->stop();
            deps.pipe->cancel();
            return;
        }
        // 采集与 ETW 会话就绪后才上报 SERVICE_RUNNING; 失败则不报 RUNNING, 由 body 结束报 STOPPED。
        if (!report_running || !report_running()) {
            std::fprintf(err, "error: collector RUNNING status report failed\n");
            if (report_start_failure) {
                report_start_failure(ERROR_GEN_FAILURE);
            }
            deps.etw->stop();
            deps.pipe->cancel();
            body_ok = false;
            return;
        }
        std::thread consumer([&]() { deps.etw->process(); });
        int ticks = 0;
        while (!should_stop()) {
            if ((++ticks % 5) == 0) {
                service.refresh_lost();
            }
            const bool served = service.serve_one(
                [](const std::string& message) {
                    std::fprintf(stderr, "warn: pipe: %s\n", message.c_str());
                },
                should_stop);
            if (!served) {
                break;
            }
        }
        deps.etw->stop();
        deps.pipe->cancel();
        consumer.join();
    }, error);
    if (!ok) {
        std::fprintf(err, "error: %s\n", to_utf8(error).c_str());
        return cli::kExitFailure;
    }
    return body_ok ? cli::kExitOk : cli::kExitFailure;
}

int install_with_fallback(IServiceManager& manager, std::FILE* out, std::FILE* err) noexcept {
    std::wstring first_error;
    if (manager.install(false, first_error)) {
        std::fprintf(out, "account=local_service\n");
        std::fprintf(out, "fallback=0\n");
        return cli::kExitOk;
    }
    // LocalService 建不了 ETW 会话时退 LocalSystem(D26), 并把原因写进状态输出。
    std::wstring fallback_error;
    if (manager.install(true, fallback_error)) {
        std::fprintf(out, "account=local_system\n");
        std::fprintf(out, "fallback=1\n");
        std::fprintf(out, "fallback_reason=%s\n", to_utf8(first_error).c_str());
        return cli::kExitOk;
    }
    std::fprintf(err, "error: LocalService install failed: %s\n", to_utf8(first_error).c_str());
    std::fprintf(err, "error: LocalSystem fallback failed: %s\n", to_utf8(fallback_error).c_str());
    return cli::kExitFailure;
}

int cmd_install(const CollectorDeps& deps, std::FILE* out, std::FILE* err) noexcept {
    return install_with_fallback(*deps.service, out, err);
}

int cmd_uninstall(const CollectorDeps& deps, std::FILE* out, std::FILE* err) noexcept {
    std::wstring error;
    if (!deps.service->uninstall(error)) {
        std::fprintf(err, "error: uninstall failed: %s\n", to_utf8(error).c_str());
        return cli::kExitFailure;
    }
    std::fprintf(out, "uninstalled=1\n");
    return cli::kExitOk;
}

int cmd_dump(const CollectorDeps& deps, std::FILE* out, std::FILE* err) noexcept {
    Snapshot snapshot;
    std::string error;
    if (!deps.pipe_client->request_snapshot(snapshot, error)) {
        std::fprintf(err, "error: snapshot request failed: %s\n", error.c_str());
        return cli::kExitFailure;
    }
    std::fprintf(out,
                 "protocol_version=%u\n"
                 "session_id=%s\n"
                 "service_start_epoch_s=%llu\n"
                 "lan_up_bytes=%llu\n"
                 "lan_down_bytes=%llu\n"
                 "wan_up_bytes=%llu\n"
                 "wan_down_bytes=%llu\n"
                 "event_count=%llu\n"
                 "events_lost=%llu\n"
                 "buffers_lost=%llu\n"
                 "parse_failures=%llu\n"
                 "loopback_skipped_events=%llu\n",
                 snapshot.protocol_version, snapshot.session_id.c_str(),
                 static_cast<unsigned long long>(snapshot.service_start_epoch_s),
                 static_cast<unsigned long long>(snapshot.lan_up_bytes),
                 static_cast<unsigned long long>(snapshot.lan_down_bytes),
                 static_cast<unsigned long long>(snapshot.wan_up_bytes),
                 static_cast<unsigned long long>(snapshot.wan_down_bytes),
                 static_cast<unsigned long long>(snapshot.event_count),
                 static_cast<unsigned long long>(snapshot.events_lost),
                 static_cast<unsigned long long>(snapshot.buffers_lost),
                 static_cast<unsigned long long>(snapshot.parse_failures),
                 static_cast<unsigned long long>(snapshot.loopback_skipped_events));
    return cli::kExitOk;
}

int cmd_probe(const CollectorDeps& deps, const BuildInfo& info, std::FILE* out) noexcept {
    const auto service = deps.service->status();
    bool etw_exists = false;
    const int etw_status = query_etw_session_exists(kEtwSessionName, etw_exists);
    const auto adapters = deps.adapters->read();
    std::string prefixes;
    for (const Cidr& cidr : adapters.prefixes) {
        if (!prefixes.empty()) prefixes += ",";
        prefixes += cidr.to_string();
    }
    std::string ignored;
    for (const Cidr& cidr : adapters.ignored_short) {
        if (!ignored.empty()) ignored += ",";
        ignored += cidr.to_string();
    }
    std::string fallback = "unverified";
    if (service.installed && service.account == L"LocalSystem") {
        fallback = "local_system";
    } else if (service.installed && service.account == L"NT AUTHORITY\\LocalService") {
        fallback = "not_needed";
    }
    std::fprintf(out,
                 "name=global-traffic-monitor-cpp-collector\n"
                 "version=%s\n"
                 "fingerprint=%s\n"
                 "toolchain=%s\n"
                 "elevated=%d\n"
                 "service_installed=%d\n"
                 "service_running=%d\n"
                 "service_account=%s\n"
                 "service_image_path=%s\n"
                 "etw_session_name=%s\n"
                 "etw_session_exists=%d\n"
                 "etw_session_query_status=%d\n"
                 "pipe_name=%s\n"
                 "install_dir=%s\n"
                 "adapters_status=%d\n"
                 "unicast_address_count=%llu\n"
                 "on_link_prefixes=%s\n"
                 "on_link_ignored_short=%s\n"
                 "local_service_etw_fallback=%s\n",
                 info.version, info.fingerprint, info.toolchain,
                 is_process_elevated() ? 1 : 0,
                 service.installed ? 1 : 0, service.running ? 1 : 0,
                 to_utf8(service.account).c_str(), to_utf8(service.image_path).c_str(),
                 to_utf8(kEtwSessionName).c_str(), etw_exists ? 1 : 0, etw_status,
                 to_utf8(kPipeName).c_str(), to_utf8(ServiceManager::install_dir()).c_str(),
                 adapters.status, static_cast<unsigned long long>(adapters.unicast_address_count),
                 prefixes.c_str(), ignored.c_str(), fallback.c_str());
    return cli::kExitOk;
}

}  // namespace

void print_usage(std::FILE* out, const char* product) noexcept {
    std::fprintf(out, "usage: %s --service | --install | --uninstall | --upgrade | --dump | --probe | "
                      "--build-info | --help\n",
                 product);
    std::fputs("\n", out);
    std::fputs("options:\n", out);
    std::fputs("  --service     Windows service entry (ETW + pipe), launched by SCM\n", out);
    std::fputs("  --install     install collector service (LocalService, fallback LocalSystem; needs elevation)\n", out);
    std::fputs("  --uninstall   stop and remove collector service (idempotent; needs elevation)\n", out);
    std::fputs("  --upgrade     replace installed service binary, preserving account (needs elevation)\n", out);
    std::fputs("  --dump        read one consistent snapshot over the named pipe\n", out);
    std::fputs("  --probe       read-only local environment probe (no elevation, no UAC)\n", out);
    std::fputs("  --build-info  print name, version, source fingerprint and toolchain\n", out);
    std::fputs("  --help, -h    show this help\n", out);
    std::fputs("\n", out);
    std::fputs("exit codes: 0 ok, 1 failure, 2 usage\n", out);
}

int run(int argc, wchar_t* argv[], const char* product) noexcept {
    std::wstring unknown;
    const Command cmd = parse_command(argc, argv, unknown);
    const bool needs_deps = cmd != Command::BuildInfo && cmd != Command::Help && cmd != Command::None;
    if (!needs_deps) {
        CollectorDeps empty;
        return run_with_deps(argc, argv, empty, gtm::build_info(), product, stdout, stderr);
    }
    EtwSession etw;
    AdapterPrefixes adapters;
    PipeServer pipe;
    PipeClient client;
    ServiceManager manager;
    CollectorDeps deps{&etw, &adapters, &pipe, &client, &manager};
    return run_with_deps(argc, argv, deps, gtm::build_info(), product, stdout, stderr);
}

int run_with_deps(const int argc, wchar_t* argv[], const CollectorDeps& deps,
                  const BuildInfo& info, const char* product,
                  std::FILE* out, std::FILE* err) noexcept {
    std::wstring unknown;
    const Command cmd = parse_command(argc, argv, unknown);
    if (cmd == Command::None) {
        if (argc >= 2) {
            return usage_error(err, product, "unknown option: " + to_utf8(unknown));
        }
        print_usage(err, product);
        return cli::kExitUsage;
    }
    const int extra = check_extra_args(argc, argv, err, product);
    if (extra != cli::kExitOk) {
        return extra;
    }
    set_binary_output(out);
    switch (cmd) {
    case Command::BuildInfo:
        cli::print_build_info(out, info, product);
        return cli::kExitOk;
    case Command::Help:
        print_usage(out, product);
        return cli::kExitOk;
    case Command::Service:
        return cmd_service(deps, err);
    case Command::Install:
        return cmd_install(deps, out, err);
    case Command::Uninstall:
        return cmd_uninstall(deps, out, err);
    case Command::Upgrade: {
        const auto before = deps.service->status();
        const bool was_local_system = before.account == L"LocalSystem";
        std::wstring error;
        if (before.installed && !deps.service->uninstall(error)) {
            std::fprintf(err, "error: upgrade stop/uninstall failed: %s\n", to_utf8(error).c_str());
            return cli::kExitFailure;
        }
        std::wstring install_error;
        if (deps.service->install(was_local_system, install_error)) {
            std::fprintf(out, "account=%s\n", was_local_system ? "local_system" : "local_service");
            std::fprintf(out, "fallback=0\n");
            return cli::kExitOk;
        }
        if (!was_local_system && deps.service->install(true, install_error)) {
            std::fprintf(out, "account=local_system\n");
            std::fprintf(out, "fallback=1\n");
            std::fprintf(out, "fallback_reason=%s\n", to_utf8(install_error).c_str());
            return cli::kExitOk;
        }
        std::fprintf(err, "error: upgrade install failed: %s\n", to_utf8(install_error).c_str());
        return cli::kExitFailure;
    }
    case Command::Dump:
        return cmd_dump(deps, out, err);
    case Command::Probe:
        return cmd_probe(deps, info, out);
    }
    return cli::kExitFailure;
}

}  // namespace gtm::collector
