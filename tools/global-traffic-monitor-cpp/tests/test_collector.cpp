#include <array>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <memory>
#include <string>
#include <thread>
#include <vector>

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <aclapi.h>
#include <sddl.h>

#include "doctest/doctest.h"

#include "gtm/cli.hpp"
#include "gtm/collector_cli.hpp"
#include "gtm/collector_service.hpp"
#include "gtm/etw_session.hpp"
#include "gtm/pipe_protocol.hpp"
#include "gtm/pipe_server.hpp"
#include "gtm/platform.hpp"
#include "gtm/service_manager.hpp"

namespace {

using namespace gtm::collector;
using gtm::Accumulator;
using gtm::Snapshot;

class FakeEtw final : public IEtwSession {
public:
    Accumulator acc;
    bool start_ok = true;
    std::string error = "LocalService cannot create ETW session";
    SessionStatus status{false, 0, 0, 1168};
    bool started = false;
    bool stopped = false;
    bool processed = false;

    bool start() override {
        started = start_ok;
        return start_ok;
    }
    void stop() override { stopped = true; }
    void process() override { processed = true; }
    [[nodiscard]] Accumulator& accumulator() noexcept override { return acc; }
    [[nodiscard]] SessionStatus query_status() const override { return status; }
    [[nodiscard]] std::string last_error() const override { return error; }
};

class FakeAdapters final : public IAdapterPrefixes {
public:
    AdapterPrefixReport report;
    AdapterPrefixReport read() override { return report; }
};

class FakePipeServer final : public IPipeServer {
public:
    int calls = 0;
    bool cancelled = false;
    bool serve_one(FrameHandler, ErrorReporter, StopPredicate) override {
        ++calls;
        return true;
    }
    void cancel() override { cancelled = true; }
};

class FakePipeClient final : public IPipeClient {
public:
    Snapshot snapshot;
    bool ok = true;
    std::string error;
    bool request_snapshot(Snapshot& out, std::string& err) override {
        if (!ok) {
            err = error.empty() ? "pipe unavailable" : error;
            return false;
        }
        out = snapshot;
        return true;
    }
    bool set_lan_table(const gtm::LanTablePayload&, std::string& err) override {
        if (!ok) {
            err = error.empty() ? "pipe unavailable" : error;
            return false;
        }
        return true;
    }
};

class FakeServiceManager final : public IServiceManager {
public:
    ServiceInfo info;
    bool install_ok = true;
    bool uninstall_ok = true;
    bool dispatch_ok = true;
    std::vector<bool> install_accounts;  // true = LocalSystem
    std::vector<bool> install_results;   // 非空时按调用顺序消费, 用完回落到 install_ok
    std::wstring install_error = L"CreateServiceW failed";
    bool stop_called = false;
    bool run_body = false;

    [[nodiscard]] ServiceInfo status() const override { return info; }
    bool install(bool local_system, std::wstring& error) override {
        install_accounts.push_back(local_system);
        bool result = install_ok;
        if (!install_results.empty()) {
            result = install_results.front();
            install_results.erase(install_results.begin());
        }
        if (!result) {
            error = install_error;
            return false;
        }
        info.installed = true;
        info.account = local_system ? L"LocalSystem" : L"NT AUTHORITY\\LocalService";
        return true;
    }
    bool uninstall(std::wstring& error) override {
        if (!uninstall_ok) {
            error = L"DeleteService failed";
            return false;
        }
        info.installed = false;
        info.running = false;
        info.account.clear();
        return true;
    }
    bool start(std::wstring&) override { return true; }
    bool stop(std::wstring&) override {
        stop_called = true;
        return true;
    }
    bool dispatch(std::function<void(StopPredicate)> body, std::wstring& error) override {
        if (!dispatch_ok) {
            error = L"StartServiceCtrlDispatcherW failed";
            return false;
        }
        if (run_body) {
            body([]() { return true; });
        }
        return true;
    }
};

struct FakeDeps {
    FakeEtw etw;
    FakeAdapters adapters;
    FakePipeServer pipe;
    FakePipeClient client;
    FakeServiceManager service;

    CollectorDeps make() { return CollectorDeps{&etw, &adapters, &pipe, &client, &service}; }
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

struct CliResult {
    int code = -1;
    std::string out;
    std::string err;
};

CliResult run_cli(std::vector<std::wstring> args, const CollectorDeps& deps) {
    std::vector<std::wstring> storage{L"collector"};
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
    result.code = run_with_deps(static_cast<int>(argv.size()), argv.data(), deps, info,
                                "global-traffic-monitor-cpp-collector", out, err);
    result.out = capture(out);
    result.err = capture(err);
    std::fclose(out);
    std::fclose(err);
    return result;
}

std::vector<std::uint8_t> make_frame(const gtm::MessageType type,
                                     const std::uint32_t request_id,
                                     const std::vector<std::uint8_t>& payload) {
    return gtm::encode_frame(type, request_id, payload);
}

std::wstring unique_pipe_name() {
    static std::atomic<int> counter{0};
    return L"\\\\.\\pipe\\gtm-cpp-test-" + std::to_wstring(::GetCurrentProcessId()) + L"-" +
           std::to_wstring(counter.fetch_add(1));
}

std::wstring current_user_sid_string() {
    HANDLE token = nullptr;
    if (!::OpenProcessToken(::GetCurrentProcess(), TOKEN_QUERY, &token)) {
        return {};
    }
    DWORD needed = 0;
    ::GetTokenInformation(token, TokenUser, nullptr, 0, &needed);
    std::vector<std::uint8_t> buffer(needed);
    std::wstring sid_text;
    if (needed > 0 && ::GetTokenInformation(token, TokenUser, buffer.data(), needed, &needed)) {
        auto* info = reinterpret_cast<TOKEN_USER*>(buffer.data());
        LPWSTR text = nullptr;
        if (::ConvertSidToStringSidW(info->User.Sid, &text)) {
            sid_text = text;
            ::LocalFree(text);
        }
    }
    ::CloseHandle(token);
    return sid_text;
}

struct EnvVarGuard {
    std::wstring name;
    std::wstring original;
    bool had_original = false;

    explicit EnvVarGuard(const wchar_t* var) : name(var) {
        const DWORD len = ::GetEnvironmentVariableW(name.c_str(), nullptr, 0);
        if (len > 0) {
            original.resize(len - 1);
            had_original = ::GetEnvironmentVariableW(name.c_str(), original.data(), len) == len - 1;
        }
    }
    ~EnvVarGuard() {
        if (had_original) {
            ::SetEnvironmentVariableW(name.c_str(), original.c_str());
        } else {
            ::SetEnvironmentVariableW(name.c_str(), nullptr);
        }
    }
};

bool wait_for_pipe(const std::wstring& name) {
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(3000);
    while (std::chrono::steady_clock::now() < deadline) {
        if (::WaitNamedPipeW(name.c_str(), 100) != FALSE) {
            return true;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    return false;
}

// 与服务端客户端 ACE 掩码 0x12008b 一致(FILE_GENERIC_READ | FILE_WRITE_DATA)。
constexpr DWORD kTestClientPipeAccess = FILE_GENERIC_READ | FILE_WRITE_DATA;

std::wstring sid_to_text(PSID sid) {
    LPWSTR text = nullptr;
    std::wstring out;
    if (::ConvertSidToStringSidW(sid, &text)) {
        out = text;
        ::LocalFree(text);
    }
    return out;
}

bool current_token_has_privileged_sid() {
    for (const wchar_t* sid_text : {L"S-1-5-18", L"S-1-5-19", L"S-1-5-32-544"}) {
        PSID sid = nullptr;
        if (!::ConvertStringSidToSidW(sid_text, &sid)) {
            continue;
        }
        BOOL member = FALSE;
        const BOOL ok = ::CheckTokenMembership(nullptr, sid, &member);
        ::LocalFree(sid);
        if (ok != FALSE && member != FALSE) {
            return true;
        }
    }
    return false;
}

struct ThreadImpersonationGuard {
    HANDLE token = nullptr;
    ~ThreadImpersonationGuard() {
        if (token != nullptr) {
            ::RevertToSelf();
            ::CloseHandle(token);
        }
    }
};

// 若当前进程令牌含已启用 BA/SY/LS, 构造屏蔽这些 SID 的受限模拟令牌并挂到当前线程,
// 使服务端 ImpersonateNamedPipeClient 看到确定的非特权调用者, 与宿主是否提权无关。
bool restrict_current_thread_token(ThreadImpersonationGuard& guard) {
    const wchar_t* priv_sids[] = {L"S-1-5-18", L"S-1-5-19", L"S-1-5-32-544"};
    std::vector<PSID> sids;
    for (const wchar_t* text : priv_sids) {
        PSID sid = nullptr;
        if (!::ConvertStringSidToSidW(text, &sid)) {
            continue;
        }
        BOOL member = FALSE;
        const BOOL ok = ::CheckTokenMembership(nullptr, sid, &member);
        if (ok != FALSE && member != FALSE) {
            sids.push_back(sid);
        } else {
            ::LocalFree(sid);
        }
    }
    auto cleanup_sids = [&]() {
        for (PSID sid : sids) {
            ::LocalFree(sid);
        }
        sids.clear();
    };
    if (sids.empty()) {
        return false;  // 当前令牌本就无特权 SID
    }
    HANDLE process_token = nullptr;
    if (!::OpenProcessToken(::GetCurrentProcess(), TOKEN_QUERY | TOKEN_DUPLICATE, &process_token)) {
        cleanup_sids();
        return false;
    }
    HANDLE impersonation = nullptr;
    const BOOL duplicated = ::DuplicateTokenEx(process_token, TOKEN_ALL_ACCESS, nullptr,
                                               SecurityImpersonation, TokenImpersonation,
                                               &impersonation);
    ::CloseHandle(process_token);
    if (duplicated == FALSE) {
        cleanup_sids();
        return false;
    }
    std::vector<SID_AND_ATTRIBUTES> to_disable;
    for (PSID sid : sids) {
        to_disable.push_back(SID_AND_ATTRIBUTES{sid, 0});
    }
    HANDLE restricted = nullptr;
    const BOOL created = ::CreateRestrictedToken(impersonation, DISABLE_MAX_PRIVILEGE,
                                                 static_cast<DWORD>(to_disable.size()),
                                                 to_disable.data(), 0, nullptr, 0, nullptr,
                                                 &restricted);
    ::CloseHandle(impersonation);
    cleanup_sids();
    if (created == FALSE || ::SetThreadToken(nullptr, restricted) == FALSE) {
        if (created != FALSE) {
            ::CloseHandle(restricted);
        }
        return false;
    }
    guard.token = restricted;
    return true;
}

// 不经 PipeClient 直接收发一帧, 用于验证服务端 DACL 与 magic/version 错误回包。
std::vector<std::uint8_t> raw_exchange(const std::wstring& name,
                                       const std::vector<std::uint8_t>& request) {
    REQUIRE(wait_for_pipe(name));
    HANDLE pipe = ::CreateFileW(name.c_str(), kTestClientPipeAccess, 0, nullptr,
                                OPEN_EXISTING, 0, nullptr);
    REQUIRE(pipe != INVALID_HANDLE_VALUE);
    DWORD written = 0;
    REQUIRE(::WriteFile(pipe, request.data(), static_cast<DWORD>(request.size()), &written, nullptr) != FALSE);
    REQUIRE(written == request.size());
    std::array<std::uint8_t, gtm::kPipeHeaderSize> header{};
    DWORD got = 0;
    std::vector<std::uint8_t> response;
    if (::ReadFile(pipe, header.data(), static_cast<DWORD>(header.size()), &got, nullptr) != FALSE &&
        got == header.size()) {
        response.assign(header.begin(), header.end());
        std::uint32_t payload_length = 0;
        for (int i = 0; i < 4; ++i) {
            payload_length |= static_cast<std::uint32_t>(header[12 + i]) << (8 * i);
        }
        if (payload_length > 0 && payload_length <= gtm::kMaxPipePayloadBytes) {
            std::vector<std::uint8_t> payload(payload_length);
            DWORD payload_got = 0;
            if (::ReadFile(pipe, payload.data(), payload_length, &payload_got, nullptr) != FALSE &&
                payload_got == payload_length) {
                response.insert(response.end(), payload.begin(), payload.end());
            }
        }
    }
    ::CloseHandle(pipe);
    return response;
}

class FakePropertyReader final : public IEventPropertyReader {
public:
    bool has_u32 = false;
    std::uint32_t u32 = 0;
    bool has_u64 = false;
    std::uint64_t u64 = 0;
    std::wstring peer_field;
    gtm::IpAddress peer;
    mutable std::wstring last_ip_field;

    [[nodiscard]] bool try_get_u32(const std::wstring_view name, std::uint32_t& out) const override {
        CHECK(name == L"size");
        if (!has_u32) return false;
        out = u32;
        return true;
    }
    [[nodiscard]] bool try_get_u64(const std::wstring_view name, std::uint64_t& out) const override {
        CHECK(name == L"size");
        if (!has_u64) return false;
        out = u64;
        return true;
    }
    [[nodiscard]] bool try_get_ip(const std::wstring_view name, gtm::IpAddress& out) const override {
        last_ip_field = name;
        if (peer_field.empty()) return false;
        out = peer;
        return true;
    }
};

}  // namespace

TEST_CASE("CollectorService start combines on-link prefixes, session and ETW") {
    FakeEtw etw;
    FakeAdapters adapters;
    FakePipeServer pipe;
    std::vector<std::uint8_t> ignored;
    etw.status = SessionStatus{false, 7, 3, 0};
    const auto on_link = gtm::parse_cidr("2409:8a63:f26:7100::/64");
    REQUIRE(on_link.has_value());
    adapters.report.prefixes.push_back(*on_link);

    CollectorService service(etw, adapters, pipe, etw.acc, "session-1", 1700000000);
    std::string error;
    CHECK(service.start(error));
    CHECK(error.empty());
    CHECK(etw.started);
    CHECK(etw.acc.snapshot().session_id == "session-1");
    CHECK(etw.acc.snapshot().events_lost == 7);
    CHECK(etw.acc.snapshot().buffers_lost == 3);
    CHECK(service.lan_table().classify(gtm::parse_cidr("2409:8a63:f26:7100::99")->network) ==
          gtm::LanDecision::Lan);
}

TEST_CASE("CollectorService start fails fast on adapter or ETW failure") {
    FakeEtw etw;
    FakeAdapters adapters;
    FakePipeServer pipe;
    adapters.report.status = 50;
    CollectorService service(etw, adapters, pipe, etw.acc, "s", 1);
    std::string error;
    CHECK_FALSE(service.start(error));
    CHECK(error.find("GetAdaptersAddresses failed") != std::string::npos);
    CHECK_FALSE(etw.started);

    adapters.report.status = 0;
    etw.start_ok = false;
    etw.error = "ETW session already exists";
    CHECK_FALSE(service.start(error));
    CHECK(error == "ETW session already exists");
}

TEST_CASE("CollectorService handles lan table push, snapshot and malformed frames") {
    FakeEtw etw;
    FakeAdapters adapters;
    FakePipeServer pipe;
    CollectorService service(etw, adapters, pipe, etw.acc, "s", 1700000000);
    std::string error;
    REQUIRE(service.start(error));

    gtm::EventRecord event;
    event.event_id = 10;
    event.peer = gtm::parse_cidr("203.0.113.9")->network;
    event.has_size_u32 = true;
    event.size_u32 = 123;
    CHECK(etw.acc.record(event) == gtm::EventOutcome::Counted);
    CHECK(etw.acc.snapshot().wan_up_bytes == 123);

    const auto push = make_frame(gtm::MessageType::SetLanTable, 9,
                                 gtm::encode_set_lan_table({{"203.0.113.0/24"}, {}}));
    const auto ack = gtm::decode_frame(service.handle_frame(gtm::decode_frame(push).frame));
    REQUIRE(ack.ok);
    CHECK(ack.frame.type == gtm::MessageType::Ack);
    CHECK(ack.frame.request_id == 9);
    CHECK(service.lan_table().classify(event.peer) == gtm::LanDecision::Lan);
    CHECK(etw.acc.record(event) == gtm::EventOutcome::Counted);

    const auto req = make_frame(gtm::MessageType::RequestSnapshot, 10, gtm::encode_request_snapshot());
    const auto resp = gtm::decode_frame(service.handle_frame(gtm::decode_frame(req).frame));
    REQUIRE(resp.ok);
    gtm::Snapshot snap;
    REQUIRE(gtm::decode_snapshot(resp.frame.payload, snap));
    CHECK(snap.session_id == "s");
    CHECK(snap.wan_up_bytes == 123);
    CHECK(snap.lan_up_bytes == 123);
    CHECK(snap.event_count == 2);

    const auto bad = make_frame(gtm::MessageType::SetLanTable, 11,
                                gtm::encode_set_lan_table({{"not-a-cidr"}, {}}));
    const auto bad_resp = gtm::decode_frame(service.handle_frame(gtm::decode_frame(bad).frame));
    REQUIRE(bad_resp.ok);
    CHECK(bad_resp.frame.type == gtm::MessageType::Error);
    gtm::ErrorCode code = gtm::ErrorCode::Ok;
    std::string message;
    REQUIRE(gtm::decode_error(bad_resp.frame.payload, code, message));
    CHECK(code == gtm::ErrorCode::InvalidCidr);
    // 非法下发不改当前表
    CHECK(service.lan_table().classify(event.peer) == gtm::LanDecision::Lan);
}

TEST_CASE("CollectorService rejects non-empty snapshot requests and unknown message types") {
    FakeEtw etw;
    FakeAdapters adapters;
    FakePipeServer pipe;
    CollectorService service(etw, adapters, pipe, etw.acc, "s", 1700000000);
    std::string error;
    REQUIRE(service.start(error));

    const auto with_payload = make_frame(gtm::MessageType::RequestSnapshot, 77, {0x01, 0x02});
    const auto bad_req = gtm::decode_frame(
        service.handle_frame(gtm::decode_frame(with_payload).frame));
    REQUIRE(bad_req.ok);
    CHECK(bad_req.frame.type == gtm::MessageType::Error);
    CHECK(bad_req.frame.request_id == 77);
    gtm::ErrorCode code = gtm::ErrorCode::Ok;
    std::string message;
    REQUIRE(gtm::decode_error(bad_req.frame.payload, code, message));
    CHECK(code == gtm::ErrorCode::InvalidFrame);
    CHECK(message.find("empty payload") != std::string::npos);

    const auto unknown = make_frame(static_cast<gtm::MessageType>(99), 88, {});
    const auto unknown_resp = gtm::decode_frame(
        service.handle_frame(gtm::decode_frame(unknown).frame));
    REQUIRE(unknown_resp.ok);
    CHECK(unknown_resp.frame.type == gtm::MessageType::Error);
    CHECK(unknown_resp.frame.request_id == 88);
    REQUIRE(gtm::decode_error(unknown_resp.frame.payload, code, message));
    CHECK(code == gtm::ErrorCode::UnexpectedType);
    CHECK(message == "unexpected message type");
}

TEST_CASE("collector CLI --build-info, --help and usage errors") {
    FakeDeps fakes;
    const auto deps = fakes.make();
    const auto info = run_cli({L"--build-info"}, deps);
    CHECK(info.code == gtm::cli::kExitOk);
    CHECK(info.err.empty());
    CHECK(info.out.find("name=global-traffic-monitor-cpp-collector\n") == 0);
    CHECK(info.out.find("version=0.1.0\n") != std::string::npos);
    CHECK(info.out.find("fingerprint=abc123\n") != std::string::npos);

    const auto help = run_cli({L"--help"}, deps);
    CHECK(help.code == gtm::cli::kExitOk);
    CHECK(help.out.find("--install") != std::string::npos);
    CHECK(help.out.find("--probe") != std::string::npos);

    CHECK(run_cli({}, deps).code == gtm::cli::kExitUsage);
    const auto unknown = run_cli({L"--nope"}, deps);
    CHECK(unknown.code == gtm::cli::kExitUsage);
    CHECK(unknown.err.find("unknown option: --nope") != std::string::npos);
    CHECK(run_cli({L"--probe", L"extra"}, deps).code == gtm::cli::kExitUsage);
}

TEST_CASE("collector CLI --probe is read-only and records fallback status") {
    FakeDeps fakes;
    fakes.service.info.installed = true;
    fakes.service.info.running = true;
    fakes.service.info.account = L"LocalSystem";
    fakes.adapters.report.unicast_address_count = 3;
    fakes.adapters.report.prefixes.push_back(*gtm::parse_cidr("192.168.1.0/24"));
    fakes.adapters.report.ignored_short.push_back(*gtm::parse_cidr("0.0.0.0/0"));
    const auto deps = fakes.make();
    const auto probe = run_cli({L"--probe"}, deps);
    CHECK(probe.code == gtm::cli::kExitOk);
    CHECK(probe.err.empty());
    CHECK(probe.out.find("service_installed=1\n") != std::string::npos);
    CHECK(probe.out.find("service_running=1\n") != std::string::npos);
    CHECK(probe.out.find("local_service_etw_fallback=local_system\n") != std::string::npos);
    CHECK(probe.out.find("on_link_prefixes=192.168.1.0/24\n") != std::string::npos);
    CHECK(probe.out.find("on_link_ignored_short=0.0.0.0/0\n") != std::string::npos);
    CHECK(fakes.service.install_accounts.empty());
    CHECK_FALSE(fakes.service.stop_called);
}

TEST_CASE("collector CLI --dump prints one consistent snapshot") {
    FakeDeps fakes;
    fakes.client.snapshot.session_id = "session-xyz";
    fakes.client.snapshot.lan_up_bytes = 11;
    fakes.client.snapshot.wan_down_bytes = 44;
    fakes.client.snapshot.events_lost = 2;
    const auto deps = fakes.make();
    const auto dump = run_cli({L"--dump"}, deps);
    CHECK(dump.code == gtm::cli::kExitOk);
    CHECK(dump.out.find("session_id=session-xyz\n") != std::string::npos);
    CHECK(dump.out.find("lan_up_bytes=11\n") != std::string::npos);
    CHECK(dump.out.find("wan_down_bytes=44\n") != std::string::npos);
    CHECK(dump.out.find("events_lost=2\n") != std::string::npos);

    fakes.client.ok = false;
    const auto failed = run_cli({L"--dump"}, deps);
    CHECK(failed.code == gtm::cli::kExitFailure);
    CHECK(failed.err.find("snapshot request failed") != std::string::npos);
}

TEST_CASE("collector CLI --install falls back to LocalSystem and --uninstall is idempotent") {
    FakeDeps fakes;
    fakes.service.install_ok = false;
    const auto deps = fakes.make();
    const auto failed = run_cli({L"--install"}, deps);
    CHECK(failed.code == gtm::cli::kExitFailure);
    CHECK(fakes.service.install_accounts == std::vector<bool>{false, true});
    CHECK(failed.err.find("LocalService install failed") != std::string::npos);
    CHECK(failed.err.find("LocalSystem fallback failed") != std::string::npos);

    fakes.service.install_ok = true;
    const auto ok = run_cli({L"--install"}, deps);
    CHECK(ok.code == gtm::cli::kExitOk);
    CHECK(ok.out.find("account=local_service\n") != std::string::npos);
    CHECK(fakes.service.install_accounts == std::vector<bool>{false, true, false});

    const auto removed = run_cli({L"--uninstall"}, deps);
    CHECK(removed.code == gtm::cli::kExitOk);
    CHECK(removed.out.find("uninstalled=1\n") != std::string::npos);
}

TEST_CASE("collector CLI --upgrade preserves LocalSystem and --service dispatches") {
    FakeDeps fakes;
    fakes.service.info.installed = true;
    fakes.service.info.account = L"LocalSystem";
    fakes.service.run_body = true;
    const auto deps = fakes.make();
    const auto upgrade = run_cli({L"--upgrade"}, deps);
    CHECK(upgrade.code == gtm::cli::kExitOk);
    CHECK(upgrade.out.find("account=local_system\n") != std::string::npos);
    CHECK(fakes.service.install_accounts == std::vector<bool>{true});

    const auto service = run_cli({L"--service"}, deps);
    CHECK(service.err.empty());
    CHECK(service.code == gtm::cli::kExitOk);
    CHECK(fakes.etw.started);
    CHECK(fakes.etw.stopped);
    CHECK(fakes.pipe.cancelled);
}

TEST_CASE("collector CLI --install falls back to LocalSystem after LocalService ETW failure") {
    FakeDeps fakes;
    fakes.service.install_results = {false, true};
    fakes.service.install_error =
        L"service started but ETW session is unavailable, ControlTraceW status=1168 (retry with LocalSystem)";
    const auto deps = fakes.make();
    const auto ok = run_cli({L"--install"}, deps);
    CHECK(ok.code == gtm::cli::kExitOk);
    CHECK(ok.err.empty());
    CHECK(ok.out.find("account=local_system\n") != std::string::npos);
    CHECK(ok.out.find("fallback=1\n") != std::string::npos);
    CHECK(ok.out.find("fallback_reason=service started but ETW session is unavailable") != std::string::npos);
    CHECK(fakes.service.install_accounts == std::vector<bool>{false, true});
}

TEST_CASE("collector CLI --upgrade covers uninstall failure and install fallback paths") {
    // 1) uninstall 失败: 不进入安装阶段
    {
        FakeDeps fakes;
        fakes.service.info.installed = true;
        fakes.service.info.account = L"NT AUTHORITY\\LocalService";
        fakes.service.uninstall_ok = false;
        const auto failed = run_cli({L"--upgrade"}, fakes.make());
        CHECK(failed.code == gtm::cli::kExitFailure);
        CHECK(failed.err.find("upgrade stop/uninstall failed") != std::string::npos);
        CHECK(failed.err.find("DeleteService failed") != std::string::npos);
        CHECK(fakes.service.install_accounts.empty());
    }
    // 2) LocalService 安装失败后回退 LocalSystem 成功
    {
        FakeDeps fakes;
        fakes.service.info.installed = true;
        fakes.service.info.account = L"NT AUTHORITY\\LocalService";
        fakes.service.install_results = {false, true};
        fakes.service.install_error = L"service started but ETW session is unavailable";
        const auto ok = run_cli({L"--upgrade"}, fakes.make());
        CHECK(ok.code == gtm::cli::kExitOk);
        CHECK(ok.out.find("account=local_system\n") != std::string::npos);
        CHECK(ok.out.find("fallback=1\n") != std::string::npos);
        CHECK(ok.out.find("fallback_reason=service started but ETW session is unavailable") != std::string::npos);
        CHECK(fakes.service.install_accounts == std::vector<bool>{false, true});
    }
    // 3) 两次安装均失败
    {
        FakeDeps fakes;
        fakes.service.info.installed = true;
        fakes.service.info.account = L"NT AUTHORITY\\LocalService";
        fakes.service.install_results = {false, false};
        fakes.service.install_error = L"CreateServiceW failed";
        const auto failed = run_cli({L"--upgrade"}, fakes.make());
        CHECK(failed.code == gtm::cli::kExitFailure);
        CHECK(failed.err.find("upgrade install failed") != std::string::npos);
        CHECK(failed.err.find("CreateServiceW failed") != std::string::npos);
        CHECK(fakes.service.install_accounts == std::vector<bool>{false, true});
    }
}

TEST_CASE("collector CLI --service propagates dispatch and start failures") {
    FakeDeps fakes;
    fakes.service.dispatch_ok = false;
    const auto dispatch_failed = run_cli({L"--service"}, fakes.make());
    CHECK(dispatch_failed.code == gtm::cli::kExitFailure);
    CHECK(dispatch_failed.err.find("StartServiceCtrlDispatcherW failed") != std::string::npos);
    CHECK_FALSE(fakes.etw.started);

    FakeDeps start_fakes;
    start_fakes.adapters.report.status = 50;
    start_fakes.service.run_body = true;
    const auto start_failed = run_cli({L"--service"}, start_fakes.make());
    CHECK(start_failed.code == gtm::cli::kExitFailure);
    CHECK(start_failed.err.find("collector start failed") != std::string::npos);
    CHECK(start_failed.err.find("GetAdaptersAddresses failed, status=50") != std::string::npos);
    CHECK_FALSE(start_fakes.etw.started);
}

TEST_CASE("real named pipe: default server identity, lan table auth, bad frames and stop cancellation") {
    const auto name = unique_pipe_name();
    EnvVarGuard orchestrator_guard(L"GTM_PIPE_AUTHORIZED_SID");
    REQUIRE(::SetEnvironmentVariableW(L"GTM_PIPE_AUTHORIZED_SID", nullptr) != FALSE);

    // 1) 默认开启的服务端身份校验: 拒绝分支固定 false 令牌判定, 不依赖宿主是否提权
    {
        PipeServer server(name);
        PipeClient client(name, true, nullptr, [](void*) { return false; });
        std::atomic<int> handler_calls{0};
        std::atomic<bool> served{true};
        std::string server_error;
        std::thread worker([&]() {
            served.store(server.serve_one(
                [&](const gtm::Frame&) {
                    handler_calls.fetch_add(1);
                    return gtm::encode_frame(gtm::MessageType::Snapshot, 1, gtm::encode_snapshot({}));
                },
                [&](const std::string& message) { server_error = message; },
                []() { return false; }));
        });
        REQUIRE_MESSAGE(wait_for_pipe(name), "server error: " << server_error);
        gtm::Snapshot actual;
        std::string error;
        CHECK_FALSE(client.request_snapshot(actual, error));
        CHECK(error.find("pipe server identity verification failed") != std::string::npos);
        worker.join();
        CHECK_FALSE(served.load());
        CHECK(handler_calls.load() == 0);
    }

    // 1b) 默认服务端令牌校验的正向路径: 真实取服务端 PID/进程令牌并复制为
    //     SecurityIdentification impersonation token, 注入最终 SID 判定保证提权/非提权均确定性通过
    {
        PipeServer server(name);
        std::atomic<int> token_checks{0};
        PipeClient client(name, true, nullptr, [&](void* raw) {
            token_checks.fetch_add(1);
            HANDLE token = static_cast<HANDLE>(raw);
            DWORD type = 0;
            DWORD needed = 0;
            return ::GetTokenInformation(token, TokenType, &type, sizeof(type), &needed) != FALSE &&
                   type == TokenImpersonation;
        });
        std::atomic<int> handler_calls{0};
        std::atomic<bool> served{false};
        std::string server_error;
        std::thread worker([&]() {
            served.store(server.serve_one(
                [&](const gtm::Frame& frame) {
                    handler_calls.fetch_add(1);
                    return gtm::encode_frame(gtm::MessageType::Snapshot, frame.request_id,
                                             gtm::encode_snapshot({}));
                },
                [&](const std::string& message) { server_error = message; },
                []() { return false; }));
        });
        REQUIRE_MESSAGE(wait_for_pipe(name), "server error: " << server_error);
        gtm::Snapshot actual;
        std::string error;
        CHECK(client.request_snapshot(actual, error));
        CHECK(error.empty());
        worker.join();
        CHECK(served.load());
        CHECK(token_checks.load() == 1);
        CHECK(handler_calls.load() == 1);
    }

    // 1c) 若宿主本身含特权 SID, 再跑一次完全未注入的默认正向校验(覆盖真实 CheckTokenMembership)
    if (current_token_has_privileged_sid()) {
        PipeServer server(name);
        PipeClient client(name);
        std::atomic<bool> served{false};
        std::thread worker([&]() {
            served.store(server.serve_one(
                [](const gtm::Frame& frame) {
                    return gtm::encode_frame(gtm::MessageType::Snapshot, frame.request_id,
                                             gtm::encode_snapshot({}));
                },
                nullptr, []() { return false; }));
        });
        REQUIRE(wait_for_pipe(name));
        gtm::Snapshot actual;
        std::string error;
        CHECK(client.request_snapshot(actual, error));
        CHECK(error.empty());
        worker.join();
        CHECK(served.load());
    }

    // 2) 默认开启的服务端身份校验: 真实管道取服务端进程 pid, 完整快照往返(校验整帧解码)
    {
        PipeServer server(name);
        std::atomic<std::uint32_t> checked_pid{0};
        PipeClient client(name, true, [&](const std::uint32_t pid) {
            checked_pid.store(pid);
            return pid == static_cast<std::uint32_t>(::GetCurrentProcessId());
        });
        gtm::Snapshot expected;
        expected.session_id = "real-pipe-session";
        expected.service_start_epoch_s = 1700000123;
        expected.wan_up_bytes = 9876;
        expected.lan_down_bytes = 5432;
        std::atomic<int> seen_type{0};
        std::atomic<std::uint32_t> seen_request_id{0};
        std::atomic<bool> served{false};
        std::string server_error;
        std::thread worker([&]() {
            served.store(server.serve_one(
                [&](const gtm::Frame& frame) {
                    seen_type.store(static_cast<int>(frame.type));
                    seen_request_id.store(frame.request_id);
                    return gtm::encode_frame(gtm::MessageType::Snapshot, frame.request_id,
                                             gtm::encode_snapshot(expected));
                },
                [&](const std::string& message) { server_error = message; },
                []() { return false; }));
        });
        REQUIRE_MESSAGE(wait_for_pipe(name), "server error: " << server_error);
        gtm::Snapshot actual;
        std::string error;
        CHECK(client.request_snapshot(actual, error));
        CHECK(error.empty());
        CHECK(actual.session_id == expected.session_id);
        CHECK(actual.service_start_epoch_s == expected.service_start_epoch_s);
        CHECK(actual.wan_up_bytes == expected.wan_up_bytes);
        CHECK(actual.lan_down_bytes == expected.lan_down_bytes);
        worker.join();
        CHECK(served.load());
        CHECK(checked_pid.load() == static_cast<std::uint32_t>(::GetCurrentProcessId()));
        CHECK(seen_type.load() == static_cast<int>(gtm::MessageType::RequestSnapshot));
        CHECK(seen_request_id.load() == 1);
    }

    // 3) 非法 magic / 版本 -> Error 帧回包
    {
        auto bad_magic = make_frame(gtm::MessageType::RequestSnapshot, 1, {});
        bad_magic[0] = 'X';
        auto bad_version = make_frame(gtm::MessageType::RequestSnapshot, 1, {});
        bad_version[4] = static_cast<std::uint8_t>(gtm::kPipeProtocolVersion + 1);
        const std::pair<std::vector<std::uint8_t>, gtm::ErrorCode> cases[] = {
            {bad_magic, gtm::ErrorCode::InvalidFrame},
            {bad_version, gtm::ErrorCode::UnsupportedVersion},
        };
        for (const auto& item : cases) {
            PipeServer server(name);
            std::atomic<bool> served{false};
            std::thread worker([&]() {
                served.store(server.serve_one(
                    [](const gtm::Frame&) { return std::vector<std::uint8_t>{}; },
                    nullptr, []() { return false; }));
            });
            const auto response = raw_exchange(name, item.first);
            worker.join();
            CHECK(served.load());
            const auto decoded = gtm::decode_frame(response);
            REQUIRE(decoded.ok);
            CHECK(decoded.frame.type == gtm::MessageType::Error);
            gtm::ErrorCode code = gtm::ErrorCode::Ok;
            std::string message;
            REQUIRE(gtm::decode_error(decoded.frame.payload, code, message));
            CHECK(code == item.second);
        }
    }

    // 4) 非特权客户端下发 SetLanTable -> Error 帧, 服务端 handler 未被调用
    {
        // 提权宿主下用受限模拟令牌屏蔽 BA/SY/LS; 若受限令牌不可用则固定 false 谓词,
        // 保证拒绝分支在提权 CI 下同样稳定断言。
        ThreadImpersonationGuard restricted_guard;
        const bool host_privileged = current_token_has_privileged_sid();
        const bool restricted = host_privileged && restrict_current_thread_token(restricted_guard);
        ClientTokenPredicate client_predicate =
            (host_privileged && !restricted) ? ClientTokenPredicate([]() { return false; }) : nullptr;
        PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize,
                          client_predicate);
        std::atomic<int> handler_calls{0};
        std::atomic<bool> served{false};
        std::thread worker([&]() {
            served.store(server.serve_one(
                [&](const gtm::Frame&) {
                    handler_calls.fetch_add(1);
                    return std::vector<std::uint8_t>{};
                },
                nullptr, []() { return false; }));
        });
        const auto request = make_frame(
            gtm::MessageType::SetLanTable, 7,
            gtm::encode_set_lan_table(gtm::LanTablePayload{{"10.0.0.0/8"}, {}}));
        const auto response = raw_exchange(name, request);
        worker.join();
        CHECK(served.load());
        const auto decoded = gtm::decode_frame(response);
        REQUIRE(decoded.ok);
        CHECK(decoded.frame.type == gtm::MessageType::Error);
        gtm::ErrorCode code = gtm::ErrorCode::Ok;
        std::string message;
        REQUIRE(gtm::decode_error(decoded.frame.payload, code, message));
        CHECK(code == gtm::ErrorCode::InternalError);
        CHECK(message.find("client token not authorized") != std::string::npos);
        CHECK(handler_calls.load() == 0);
    }

    // 5) 配置授权 SID 后, 模拟令牌(impersonation token)校验通过并调用 handler
    {
        const std::wstring self_sid = current_user_sid_string();
        REQUIRE_FALSE(self_sid.empty());
        REQUIRE(::SetEnvironmentVariableW(L"GTM_PIPE_AUTHORIZED_SID", self_sid.c_str()) != FALSE);
        PipeServer server(name);
        std::atomic<int> handler_calls{0};
        std::atomic<bool> served{false};
        std::thread worker([&]() {
            served.store(server.serve_one(
                [&](const gtm::Frame&) {
                    handler_calls.fetch_add(1);
                    return gtm::encode_frame(gtm::MessageType::Ack, 9, gtm::encode_ack());
                },
                nullptr, []() { return false; }));
        });
        const auto request = make_frame(
            gtm::MessageType::SetLanTable, 9,
            gtm::encode_set_lan_table(gtm::LanTablePayload{{"10.0.0.0/8"}, {}}));
        const auto response = raw_exchange(name, request);
        worker.join();
        CHECK(served.load());
        CHECK(handler_calls.load() == 1);
        const auto decoded = gtm::decode_frame(response);
        REQUIRE(decoded.ok);
        CHECK(decoded.frame.type == gtm::MessageType::Ack);
        REQUIRE(::SetEnvironmentVariableW(L"GTM_PIPE_AUTHORIZED_SID", nullptr) != FALSE);
    }

    // 6) 停止信号打断阻塞读
    {
        PipeServer server(name);
        std::atomic<bool> served{true};
        std::thread worker([&]() {
            served.store(server.serve_one(nullptr, nullptr, []() { return false; }));
        });
        REQUIRE(wait_for_pipe(name));
        HANDLE pipe = ::CreateFileW(name.c_str(), kTestClientPipeAccess, 0, nullptr,
                                    OPEN_EXISTING, 0, nullptr);
        REQUIRE(pipe != INVALID_HANDLE_VALUE);
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
        server.cancel();
        worker.join();
        CHECK_FALSE(served.load());
        ::CloseHandle(pipe);
    }
}

TEST_CASE("real named pipe: protected DACL, rights split and first-instance guard") {
    const auto name = unique_pipe_name();
    EnvVarGuard orchestrator_guard(L"GTM_PIPE_AUTHORIZED_SID");
    REQUIRE(::SetEnvironmentVariableW(L"GTM_PIPE_AUTHORIZED_SID", nullptr) != FALSE);

    // 1) FILE_FLAG_FIRST_PIPE_INSTANCE: 已存在同名管道时服务端拒绝接入抢占者管道
    {
        HANDLE squatter = ::CreateNamedPipeW(
            name.c_str(), PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED,
            PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT, 1, 1024, 1024, 0, nullptr);
        REQUIRE(squatter != INVALID_HANDLE_VALUE);
        PipeServer server(name, 100);
        std::atomic<bool> served{true};
        std::string server_error;
        std::thread worker([&]() {
            served.store(server.serve_one(
                nullptr, [&](const std::string& message) { server_error = message; },
                []() { return false; }));
        });
        worker.join();
        CHECK_FALSE(served.load());
        CHECK(server_error.find("CreateNamedPipeW failed") != std::string::npos);
        ::CloseHandle(squatter);
    }

    // 2) 受保护 DACL(D:P): AU 被拒, 服务端主体有 0x4, 后续实例仍可创建
    {
        const std::wstring self_sid = current_user_sid_string();
        REQUIRE_FALSE(self_sid.empty());
        PipeServer server(name);
        std::atomic<bool> served{false};
        std::string server_error;
        std::thread worker([&]() {
            served.store(server.serve_one(
                nullptr, [&](const std::string& message) { server_error = message; },
                []() { return false; }));
        });
        REQUIRE_MESSAGE(wait_for_pipe(name), "server error: " << server_error);
        HANDLE pipe = ::CreateFileW(name.c_str(), READ_CONTROL, 0, nullptr,
                                    OPEN_EXISTING, 0, nullptr);
        REQUIRE_MESSAGE(pipe != INVALID_HANDLE_VALUE, "server error: " << server_error);
        PACL dacl = nullptr;
        PSECURITY_DESCRIPTOR sd = nullptr;
        REQUIRE(::GetSecurityInfo(pipe, SE_FILE_OBJECT, DACL_SECURITY_INFORMATION,
                                  nullptr, nullptr, &dacl, nullptr, &sd) == ERROR_SUCCESS);
        SECURITY_DESCRIPTOR_CONTROL control = 0;
        DWORD revision = 0;
        REQUIRE(::GetSecurityDescriptorControl(sd, &control, &revision) != FALSE);
        CHECK((control & SE_DACL_PROTECTED) != 0);
        REQUIRE(dacl != nullptr);
        bool au_present = false;
        bool self_present = false;
        DWORD self_mask = 0;
        for (WORD i = 0; i < dacl->AceCount; ++i) {
            PACE_HEADER ace = nullptr;
            REQUIRE(::GetAce(dacl, i, reinterpret_cast<LPVOID*>(&ace)) != FALSE);
            if (ace->AceType != ACCESS_ALLOWED_ACE_TYPE) {
                continue;
            }
            auto* allowed = reinterpret_cast<PACCESS_ALLOWED_ACE>(ace);
            const std::wstring sid_text = sid_to_text(reinterpret_cast<PSID>(&allowed->SidStart));
            if (sid_text == L"S-1-5-11") {
                au_present = true;
            } else if (sid_text == self_sid) {
                self_present = true;
                self_mask = allowed->Mask;
            }
        }
        REQUIRE_FALSE(au_present);
        REQUIRE(self_present);
        CHECK(self_mask == (FILE_GENERIC_READ | FILE_GENERIC_WRITE));
        CHECK(self_mask == 0x12019f);

        // 后续实例仍可创建(服务端主体持有 0x4 = FILE_CREATE_PIPE_INSTANCE)
        HANDLE next = ::CreateNamedPipeW(
            name.c_str(), PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED,
            PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS,
            8, 1024, 1024, 0, nullptr);
        CHECK_MESSAGE(next != INVALID_HANDLE_VALUE, "Win32=" << ::GetLastError());
        if (next != INVALID_HANDLE_VALUE) {
            ::CloseHandle(next);
        }
        ::LocalFree(sd);
        ::CloseHandle(pipe);
        if (next != INVALID_HANDLE_VALUE) {
            ::CloseHandle(next);
        }
        server.cancel();
        worker.join();
    }

    // 3) 编排层专用账号 ACE 仅授客户端掩码 0x12008b(不含 0x4), 且客户端可用该掩码连通
    {
        REQUIRE(::SetEnvironmentVariableW(L"GTM_PIPE_AUTHORIZED_SID", L"S-1-5-11") != FALSE);
        PipeServer server(name);
        std::atomic<bool> served{false};
        std::string server_error;
        std::thread worker([&]() {
            served.store(server.serve_one(
                [](const gtm::Frame&) { return std::vector<std::uint8_t>{}; },
                [&](const std::string& message) { server_error = message; },
                []() { return false; }));
        });
        REQUIRE_MESSAGE(wait_for_pipe(name), "server error: " << server_error);
        HANDLE pipe = ::CreateFileW(name.c_str(), READ_CONTROL, 0, nullptr,
                                    OPEN_EXISTING, 0, nullptr);
        REQUIRE_MESSAGE(pipe != INVALID_HANDLE_VALUE, "server error: " << server_error);
        PACL dacl = nullptr;
        PSECURITY_DESCRIPTOR sd = nullptr;
        REQUIRE(::GetSecurityInfo(pipe, SE_FILE_OBJECT, DACL_SECURITY_INFORMATION,
                                  nullptr, nullptr, &dacl, nullptr, &sd) == ERROR_SUCCESS);
        REQUIRE(dacl != nullptr);
        bool au_present = false;
        DWORD au_mask = 0;
        for (WORD i = 0; i < dacl->AceCount; ++i) {
            PACE_HEADER ace = nullptr;
            REQUIRE(::GetAce(dacl, i, reinterpret_cast<LPVOID*>(&ace)) != FALSE);
            if (ace->AceType != ACCESS_ALLOWED_ACE_TYPE) {
                continue;
            }
            auto* allowed = reinterpret_cast<PACCESS_ALLOWED_ACE>(ace);
            if (sid_to_text(reinterpret_cast<PSID>(&allowed->SidStart)) == L"S-1-5-11") {
                au_present = true;
                au_mask = allowed->Mask;
            }
        }
        REQUIRE(au_present);
        CHECK(au_mask == 0x12008b);
        CHECK((au_mask & 0x4) == 0);
        ::LocalFree(sd);
        ::CloseHandle(pipe);
        server.cancel();
        worker.join();
    }

    // 4) 客户端仅用 0x12008b 掩码即可与服务端连通(与编排层 ACE 一致)
    {
        PipeServer server(name);
        std::atomic<int> handler_calls{0};
        std::thread worker([&]() {
            server.serve_one(
                [&](const gtm::Frame&) {
                    handler_calls.fetch_add(1);
                    return gtm::encode_frame(gtm::MessageType::Ack, 1, gtm::encode_ack());
                },
                nullptr, []() { return false; });
        });
        const auto response = raw_exchange(name, make_frame(gtm::MessageType::RequestSnapshot, 1, {}));
        worker.join();
        const auto decoded = gtm::decode_frame(response);
        REQUIRE(decoded.ok);
        CHECK(decoded.frame.type == gtm::MessageType::Ack);
        CHECK(handler_calls.load() == 1);
    }
}

TEST_CASE("real named pipe: connection I/O timeout aborts stalled clients while idle listen persists") {
    const auto name = unique_pipe_name();

    // 1) 已连接客户端不发帧 -> should_abort 中止读, serve_one 返回 false 并报告 pipe I/O aborted
    {
        PipeServer server(name, 200);
        std::atomic<bool> served{true};
        std::string server_error;
        std::thread worker([&]() {
            served.store(server.serve_one(
                nullptr, [&](const std::string& message) { server_error = message; },
                []() { return false; }));
        });
        REQUIRE(wait_for_pipe(name));
        HANDLE pipe = ::CreateFileW(name.c_str(), kTestClientPipeAccess, 0, nullptr,
                                    OPEN_EXISTING, 0, nullptr);
        REQUIRE(pipe != INVALID_HANDLE_VALUE);
        worker.join();
        CHECK_FALSE(served.load());
        CHECK(server_error.find("pipe I/O aborted") != std::string::npos);
        ::CloseHandle(pipe);
    }

    // 2) 已连接客户端发帧但不读响应 -> write_all 被 should_abort 中止
    {
        PipeServer server(name, 200, 64);
        std::atomic<bool> served{true};
        std::string server_error;
        std::atomic<int> handler_calls{0};
        std::thread worker([&]() {
            served.store(server.serve_one(
                [&](const gtm::Frame&) {
                    handler_calls.fetch_add(1);
                    std::vector<std::uint8_t> payload(512, 0x41);
                    return gtm::encode_frame(gtm::MessageType::Snapshot, 1, payload);
                },
                [&](const std::string& message) { server_error = message; },
                []() { return false; }));
        });
        REQUIRE(wait_for_pipe(name));
        HANDLE pipe = ::CreateFileW(name.c_str(), kTestClientPipeAccess, 0, nullptr,
                                    OPEN_EXISTING, 0, nullptr);
        REQUIRE(pipe != INVALID_HANDLE_VALUE);
        const auto request = make_frame(gtm::MessageType::RequestSnapshot, 1, {});
        DWORD written = 0;
        REQUIRE(::WriteFile(pipe, request.data(), static_cast<DWORD>(request.size()), &written,
                            nullptr) != FALSE);
        REQUIRE(written == request.size());
        // 故意不读响应
        worker.join();
        CHECK_FALSE(served.load());
        CHECK(handler_calls.load() == 1);
        CHECK(server_error.find("pipe I/O aborted") != std::string::npos);
        ::CloseHandle(pipe);
    }

    // 3) 空闲(无连接)超过超时阈值, serve_one 仍持续监听不退出
    {
        PipeServer server(name, 150);
        std::atomic<bool> finished{false};
        std::atomic<bool> served{true};
        std::string server_error;
        std::thread worker([&]() {
            served.store(server.serve_one(
                nullptr, [&](const std::string& message) { server_error = message; },
                []() { return false; }));
            finished.store(true);
        });
        REQUIRE(wait_for_pipe(name));
        std::this_thread::sleep_for(std::chrono::milliseconds(400));
        CHECK_FALSE(finished.load());
        CHECK(wait_for_pipe(name));
        CHECK(server_error.empty());
        server.cancel();
        worker.join();
        CHECK_FALSE(served.load());
    }
}

TEST_CASE("ServiceManager::install_dir ignores ProgramFiles and SystemDrive overrides") {
    WCHAR system_dir[MAX_PATH]{};
    const UINT len = ::GetSystemWindowsDirectoryW(system_dir, MAX_PATH);
    REQUIRE(len > 2);
    REQUIRE(len < MAX_PATH);
    const std::wstring expected = std::wstring(system_dir, 3) + L"Program Files\\global-traffic-monitor-cpp";
    CHECK(ServiceManager::install_dir() == expected);

    EnvVarGuard program_files(L"ProgramFiles");
    EnvVarGuard system_drive(L"SystemDrive");
    REQUIRE(::SetEnvironmentVariableW(L"ProgramFiles", L"X:\\FakeProgramFiles") != FALSE);
    REQUIRE(::SetEnvironmentVariableW(L"SystemDrive", L"X:") != FALSE);
    CHECK(ServiceManager::install_dir() == expected);
}

TEST_CASE("parse_event_record resolves size u32/u64 and peer field per event id") {
    FakePropertyReader reader;
    reader.has_u32 = true;
    reader.u32 = 1234;
    reader.peer = gtm::parse_cidr("203.0.113.9")->network;
    reader.peer_field = L"daddr";  // try_get_ip 总是返回同一下游地址, 只校验字段名选择

    struct Case {
        std::uint16_t event_id;
        const wchar_t* expected_field;
    };
    const Case cases[] = {
        {10, L"daddr"},  // TCP IPv4 发送
        {11, L"daddr"},  // TCP IPv4 接收
        {27, L"daddr"},  // TCP IPv6 接收
        {42, L"daddr"},  // UDP IPv4 发送
        {43, L"saddr"},  // UDP IPv4 接收
        {59, L"saddr"},  // UDP IPv6 接收
    };
    for (const Case& item : cases) {
        reader.last_ip_field.clear();
        const auto event = parse_event_record(item.event_id, reader);
        REQUIRE(event.has_value());
        CHECK(event->event_id == item.event_id);
        CHECK(event->has_size_u32);
        CHECK(event->size_u32 == 1234);
        CHECK_FALSE(event->has_size_u64);
        CHECK(event->peer.to_string() == "203.0.113.9");
        CHECK(reader.last_ip_field == item.expected_field);
    }

    // size 先 u32 后 u64
    reader.has_u32 = false;
    reader.has_u64 = true;
    reader.u64 = 0x1'0000'0000ULL;
    const auto wide = parse_event_record(10, reader);
    REQUIRE(wide.has_value());
    CHECK(wide->has_size_u64);
    CHECK(wide->size_u64 == reader.u64);
    CHECK_FALSE(wide->has_size_u32);

    // 缺失 size / 缺失对端 / 未知事件号
    reader.has_u64 = false;
    CHECK_FALSE(parse_event_record(10, reader).has_value());
    reader.has_u32 = true;
    reader.peer_field = L"daddr";
    reader.peer_field.clear();
    CHECK_FALSE(parse_event_record(10, reader).has_value());
    CHECK_FALSE(parse_event_record(999, reader).has_value());
}

TEST_CASE("CollectorService hot-reloads on_link_as_lan and min prefix thresholds from SetLanTable") {
    FakeEtw etw;
    FakeAdapters adapters;
    FakePipeServer pipe;
    const auto on_link = gtm::parse_cidr("2409:8a63:f26:7100::/64");
    REQUIRE(on_link.has_value());
    adapters.report.prefixes.push_back(*on_link);
    CollectorService service(etw, adapters, pipe, etw.acc, "s", 1700000000);
    std::string error;
    REQUIRE(service.start(error));
    const auto peer = gtm::parse_cidr("2409:8a63:f26:7100::99")->network;
    CHECK(service.lan_table().classify(peer) == gtm::LanDecision::Lan);

    gtm::LanTablePayload table;
    table.has_on_link_prefixes = true;
    table.on_link_as_lan = false;
    table.on_link_min_prefix_v4 = 8;
    table.on_link_min_prefix_v6 = 16;
    table.on_link_prefixes = {"2409:8a63:f26:7100::/64"};
    const auto disable = make_frame(gtm::MessageType::SetLanTable, 31, gtm::encode_set_lan_table(table));
    const auto disabled = gtm::decode_frame(service.handle_frame(gtm::decode_frame(disable).frame));
    REQUIRE(disabled.ok);
    CHECK(disabled.frame.type == gtm::MessageType::Ack);
    CHECK(service.lan_table().classify(peer) == gtm::LanDecision::Wan);

    // 阈值提高后, 同一 /64 不再进入内网表。
    table.on_link_as_lan = true;
    table.on_link_min_prefix_v6 = 96;
    const auto tighten = make_frame(gtm::MessageType::SetLanTable, 32, gtm::encode_set_lan_table(table));
    const auto tightened = gtm::decode_frame(service.handle_frame(gtm::decode_frame(tighten).frame));
    REQUIRE(tightened.ok);
    CHECK(tightened.frame.type == gtm::MessageType::Ack);
    CHECK(service.lan_table().classify(peer) == gtm::LanDecision::Wan);

    table.on_link_min_prefix_v6 = 16;
    const auto relax = make_frame(gtm::MessageType::SetLanTable, 33, gtm::encode_set_lan_table(table));
    const auto relaxed = gtm::decode_frame(service.handle_frame(gtm::decode_frame(relax).frame));
    REQUIRE(relaxed.ok);
    CHECK(relaxed.frame.type == gtm::MessageType::Ack);
    CHECK(service.lan_table().classify(peer) == gtm::LanDecision::Lan);
}

TEST_CASE("real named pipe: PipeClient::set_lan_table Ack and Error/wrong-type/wrong-id responses") {
    const auto name = unique_pipe_name();
    EnvVarGuard orchestrator_guard(L"GTM_PIPE_AUTHORIZED_SID");
    REQUIRE(::SetEnvironmentVariableW(L"GTM_PIPE_AUTHORIZED_SID", nullptr) != FALSE);
    auto make_server = [&]() {
        return PipeServer(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize,
                          []() { return true; });
    };
    auto make_client = [&]() {
        return PipeClient(name, true, [](const std::uint32_t pid) {
            return pid == static_cast<std::uint32_t>(::GetCurrentProcessId());
        });
    };
    const gtm::LanTablePayload sent{{"10.0.0.0/8"}, {}, true, 8, 16, true, {"192.168.0.0/24"}};

    // 1) Ack 成功, 服务端收到的帧载荷与客户端编码一致
    {
        auto server = make_server();
        std::atomic<bool> served{false};
        std::atomic<int> calls{0};
        std::vector<std::uint8_t> expected = gtm::encode_set_lan_table(sent);
        std::thread worker([&]() {
            served.store(server.serve_one(
                [&](const gtm::Frame& frame) {
                    calls.fetch_add(1);
                    if (frame.type != gtm::MessageType::SetLanTable || frame.request_id != 1 ||
                        frame.payload != expected) {
                        return gtm::encode_frame(gtm::MessageType::Error, frame.request_id,
                                                 encode_error(gtm::ErrorCode::InvalidFrame, "payload mismatch"));
                    }
                    return gtm::encode_frame(gtm::MessageType::Ack, frame.request_id, gtm::encode_ack());
                },
                nullptr, []() { return false; }));
        });
        REQUIRE_MESSAGE(wait_for_pipe(name), "pipe server failed to listen");
        auto client = make_client();
        std::string error;
        CHECK(client.set_lan_table(sent, error));
        CHECK(error.empty());
        worker.join();
        CHECK(served.load());
        CHECK(calls.load() == 1);
    }

    // 2) Error 帧 / 错类型 / 错 request_id 一律返回 false 并给出预期 error
    struct Case {
        std::vector<std::uint8_t> response;
        const char* expected_error;
    };
    const Case cases[] = {
        {gtm::encode_frame(gtm::MessageType::Error, 1,
                           gtm::encode_error(gtm::ErrorCode::InvalidCidr, "lan table rejected")),
         "lan table rejected"},
        {gtm::encode_frame(gtm::MessageType::Snapshot, 1, gtm::encode_snapshot({})),
         "unexpected response message type"},
        {gtm::encode_frame(gtm::MessageType::Ack, 999, gtm::encode_ack()),
         "invalid response request_id"},
    };
    for (const auto& item : cases) {
        auto server = make_server();
        std::atomic<bool> served{false};
        std::thread worker([&]() {
            served.store(server.serve_one(
                [&](const gtm::Frame&) { return item.response; },
                nullptr, []() { return false; }));
        });
        REQUIRE(wait_for_pipe(name));
        auto client = make_client();
        std::string error;
        CHECK_FALSE(client.set_lan_table(sent, error));
        CHECK(error == item.expected_error);
        worker.join();
        CHECK(served.load());
    }
}
