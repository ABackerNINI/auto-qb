#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <functional>
#include <fstream>
#include <iterator>
#include <map>
#include <memory>
#include <mutex>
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
#include "gtm/pipe_auth.hpp"
#include "gtm/pipe_protocol.hpp"
#include "gtm/pipe_server.hpp"
#include "gtm/platform.hpp"
#include "gtm/service_manager.hpp"
#include "test_3a_support.hpp"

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
    std::function<void()> on_start;

    bool start() override {
        started = start_ok;
        if (on_start) on_start();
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
    bool stop_after_serve = true;
    bool serve_one(FrameHandler, ErrorReporter, StopPredicate should_stop) override {
        ++calls;
        return !stop_after_serve && !should_stop();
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
    bool stop_requested = false;  // START_PENDING 期间已收到 STOP/SHUTDOWN
    bool report_running_ok = true;
    int running_reports = 0;
    std::uint32_t last_start_failure_code = 0;
    bool etw_started_at_report = false;
    std::function<bool()> etw_started_provider;
    std::function<void()> etw_start_hook;  // FakeEtw::start() 内触发, 用于翻转 stop_requested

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
    bool dispatch(std::function<void(StopPredicate, RunningReporter, StartFailureReporter)> body,
                  std::wstring& error) override {
        if (!dispatch_ok) {
            error = L"StartServiceCtrlDispatcherW failed";
            return false;
        }
        if (run_body) {
            body([this]() { return stop_requested; },
                 [this]() {
                     ++running_reports;
                     etw_started_at_report = etw_started_provider && etw_started_provider();
                     return report_running_ok;
                 },
                 [this](std::uint32_t code) { last_start_failure_code = code; });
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

    CollectorDeps make() {
        service.etw_started_provider = [this]() { return etw.started; };
        etw.on_start = [this]() {
            if (service.etw_start_hook) service.etw_start_hook();
        };
        return CollectorDeps{&etw, &adapters, &pipe, &client, &service};
    }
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

// 单测固定互认证密钥(生产密钥由安装期生成并受专用服务 SID DACL 保护)。
const std::vector<std::uint8_t> kTestAuthKey(gtm::collector::kPipeAuthKeyBytes, 0x5A);
PipeAuthKeyProvider test_key_provider() {
    return [] { return kTestAuthKey; };
}

bool write_raw_frame(HANDLE pipe, const std::vector<std::uint8_t>& frame) {
    DWORD written = 0;
    return ::WriteFile(pipe, frame.data(), static_cast<DWORD>(frame.size()), &written, nullptr) != FALSE &&
           written == frame.size();
}

bool read_raw_frame(HANDLE pipe, std::vector<std::uint8_t>& full) {
    std::array<std::uint8_t, gtm::kPipeHeaderSize> header{};
    DWORD got = 0;
    if (::ReadFile(pipe, header.data(), static_cast<DWORD>(header.size()), &got, nullptr) == FALSE ||
        got != header.size()) {
        return false;
    }
    std::uint32_t payload_length = 0;
    for (int i = 0; i < 4; ++i) {
        payload_length |= static_cast<std::uint32_t>(header[12 + i]) << (8 * i);
    }
    if (payload_length > gtm::kMaxPipePayloadBytes) {
        return false;
    }
    std::vector<std::uint8_t> payload(payload_length);
    if (payload_length > 0) {
        DWORD payload_got = 0;
        if (::ReadFile(pipe, payload.data(), payload_length, &payload_got, nullptr) == FALSE ||
            payload_got != payload_length) {
            return false;
        }
    }
    full.assign(header.begin(), header.end());
    full.insert(full.end(), payload.begin(), payload.end());
    return true;
}

bool raw_auth_handshake(HANDLE pipe, const std::vector<std::uint8_t>& key, std::string& error) {
    std::array<std::uint8_t, gtm::collector::kPipeAuthNonceBytes> client_nonce{};
    REQUIRE(make_pipe_auth_nonce(client_nonce));
    REQUIRE(write_raw_frame(
        pipe, gtm::encode_frame(gtm::MessageType::AuthHello, 1, gtm::encode_auth_hello(client_nonce))));
    std::vector<std::uint8_t> challenge_frame;
    if (!read_raw_frame(pipe, challenge_frame)) {
        error = "challenge read failed";
        return false;
    }
    const auto decoded = gtm::decode_frame(challenge_frame);
    std::array<std::uint8_t, gtm::collector::kPipeAuthNonceBytes> server_nonce{};
    std::array<std::uint8_t, gtm::collector::kPipeAuthMacBytes> server_mac{};
    if (!decoded.ok || decoded.frame.type != gtm::MessageType::AuthChallenge ||
        decoded.frame.request_id != 1 ||
        !gtm::decode_auth_challenge(decoded.frame.payload, server_nonce, server_mac)) {
        error = "invalid auth challenge frame";
        return false;
    }
    const auto expected = pipe_auth_mac(key, kPipeAuthServerDomain, client_nonce, server_nonce);
    if (expected.size() != gtm::collector::kPipeAuthMacBytes || !pipe_auth_equal(expected, server_mac)) {
        error = "server mac mismatch";
        return false;
    }
    const auto client_mac = pipe_auth_mac(key, kPipeAuthClientDomain, client_nonce, server_nonce);
    REQUIRE(client_mac.size() == gtm::collector::kPipeAuthMacBytes);
    REQUIRE(write_raw_frame(
        pipe, gtm::encode_frame(gtm::MessageType::AuthProof, 1, gtm::encode_auth_proof(client_mac))));
    return true;
}

// 不经 PipeClient 直接完成握手并收发一帧, 用于验证服务端 DACL、握手与 magic/version 错误回包。
std::vector<std::uint8_t> raw_exchange(const std::wstring& name,
                                       const std::vector<std::uint8_t>& request) {
    REQUIRE(wait_for_pipe(name));
    HANDLE pipe = ::CreateFileW(name.c_str(), kTestClientPipeAccess, 0, nullptr,
                                OPEN_EXISTING, 0, nullptr);
    REQUIRE(pipe != INVALID_HANDLE_VALUE);
    std::string auth_error;
    REQUIRE_MESSAGE(raw_auth_handshake(pipe, kTestAuthKey, auth_error), auth_error);
    REQUIRE(write_raw_frame(pipe, request));
    std::vector<std::uint8_t> response;
    (void)read_raw_frame(pipe, response);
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
    CHECK(fakes.service.running_reports == 1);
    CHECK(fakes.service.etw_started_at_report);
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
    CHECK(start_fakes.service.running_reports == 0);
}

TEST_CASE("collector CLI --service cleans up when RUNNING status report fails") {
    FakeDeps fakes;
    fakes.service.run_body = true;
    fakes.service.report_running_ok = false;
    const auto failed = run_cli({L"--service"}, fakes.make());
    CHECK(failed.code == gtm::cli::kExitFailure);
    CHECK(failed.err.find("collector RUNNING status report failed") != std::string::npos);
    CHECK(fakes.service.running_reports == 1);
    CHECK(fakes.service.etw_started_at_report);
    CHECK(fakes.service.last_start_failure_code == ERROR_GEN_FAILURE);
    CHECK(fakes.etw.started);
    CHECK(fakes.etw.stopped);
    CHECK(fakes.pipe.cancelled);
}

TEST_CASE("collector CLI --service maps duplicate ETW session errors to ERROR_ALREADY_EXISTS") {
    // EtwSession::start() 预检文本
    {
        FakeDeps fakes;
        fakes.service.run_body = true;
        fakes.etw.start_ok = false;
        fakes.etw.error = "ETW session already exists: GlobalTrafficMonitorCpp; stop it explicitly before retrying";
        const auto failed = run_cli({L"--service"}, fakes.make());
        CHECK(failed.code == gtm::cli::kExitFailure);
        CHECK(failed.err.find("already exists") != std::string::npos);
        CHECK(fakes.service.last_start_failure_code == ERROR_ALREADY_EXISTS);
        CHECK(fakes.service.running_reports == 0);
    }
    // krabsetw 抛出的重复注册文本
    {
        FakeDeps fakes;
        fakes.service.run_body = true;
        fakes.etw.start_ok = false;
        fakes.etw.error = "ETW start failed: The trace session has already been registered";
        const auto failed = run_cli({L"--service"}, fakes.make());
        CHECK(failed.code == gtm::cli::kExitFailure);
        CHECK(failed.err.find("already been registered") != std::string::npos);
        CHECK(fakes.service.last_start_failure_code == ERROR_ALREADY_EXISTS);
        CHECK(fakes.service.running_reports == 0);
    }
}

TEST_CASE("collector CLI --service restores status codes and falls back to ERROR_GEN_FAILURE") {
    {
        FakeDeps fakes;
        fakes.service.run_body = true;
        fakes.etw.start_ok = false;
        fakes.etw.error = "ETW start failed: unexpected error occurred: status=1450";
        CHECK(run_cli({L"--service"}, fakes.make()).code == gtm::cli::kExitFailure);
        CHECK(fakes.service.last_start_failure_code == ERROR_NO_SYSTEM_RESOURCES);
    }
    {
        FakeDeps fakes;
        fakes.service.run_body = true;
        fakes.etw.start_ok = false;
        fakes.etw.error = "ETW start failed: unexpected error occurred: status_code=0";
        CHECK(run_cli({L"--service"}, fakes.make()).code == gtm::cli::kExitFailure);
        CHECK(fakes.service.last_start_failure_code == ERROR_GEN_FAILURE);
    }
    {
        FakeDeps fakes;
        fakes.service.run_body = true;
        fakes.etw.start_ok = false;
        fakes.etw.error = "ETW start failed: status_code=5, status_code=0";
        CHECK(run_cli({L"--service"}, fakes.make()).code == gtm::cli::kExitFailure);
        CHECK(fakes.service.last_start_failure_code == ERROR_GEN_FAILURE);
    }
    {
        FakeDeps fakes;
        fakes.service.run_body = true;
        fakes.etw.start_ok = false;
        fakes.etw.error = "ETW start failed: status_code=5, status_code=1450";
        CHECK(run_cli({L"--service"}, fakes.make()).code == gtm::cli::kExitFailure);
        CHECK(fakes.service.last_start_failure_code == ERROR_NO_SYSTEM_RESOURCES);
    }
}

TEST_CASE("collector CLI --service cleans up when STOP arrives after service.start succeeds") {
    FakeDeps fakes;
    fakes.service.run_body = true;
    fakes.service.etw_start_hook = [&fakes]() { fakes.service.stop_requested = true; };
    const auto result = run_cli({L"--service"}, fakes.make());
    CHECK(result.code == gtm::cli::kExitOk);
    CHECK(result.err.empty());
    CHECK(fakes.etw.started);
    CHECK(fakes.etw.stopped);
    CHECK(fakes.pipe.cancelled);
    CHECK(fakes.pipe.calls == 0);
    CHECK(fakes.service.running_reports == 0);
    CHECK(fakes.service.last_start_failure_code == 0);
}

TEST_CASE("collector CLI --service maps ETW startup failure to SERVICE_STOPPED exit code") {
    {
        FakeDeps fakes;
        fakes.service.run_body = true;
        fakes.etw.start_ok = false;
        fakes.etw.error = "ETW start failed: Need to be an admin";
        const auto failed = run_cli({L"--service"}, fakes.make());
        CHECK(failed.code == gtm::cli::kExitFailure);
        CHECK(failed.err.find("collector start failed") != std::string::npos);
        CHECK(failed.err.find("Need to be an admin") != std::string::npos);
        CHECK(fakes.service.last_start_failure_code == ERROR_ACCESS_DENIED);
        CHECK(fakes.service.running_reports == 0);
        CHECK_FALSE(fakes.etw.started);
        CHECK_FALSE(fakes.pipe.cancelled);
    }
    {
        FakeDeps fakes;
        fakes.service.run_body = true;
        fakes.etw.start_ok = false;
        fakes.etw.error = "ETW start failed: An unexpected error occurred: status_code=1450";
        CHECK(run_cli({L"--service"}, fakes.make()).code == gtm::cli::kExitFailure);
        CHECK(fakes.service.last_start_failure_code == ERROR_NO_SYSTEM_RESOURCES);
    }
    {
        FakeDeps fakes;
        fakes.service.run_body = true;
        fakes.etw.start_ok = false;
        fakes.etw.error = "ETW start failed: unknown failure";
        CHECK(run_cli({L"--service"}, fakes.make()).code == gtm::cli::kExitFailure);
        CHECK(fakes.service.last_start_failure_code == ERROR_GEN_FAILURE);
    }
}

TEST_CASE("collector CLI --service skips ETW start and RUNNING when STOP arrives before body ready") {
    FakeDeps fakes;
    fakes.service.run_body = true;
    fakes.service.stop_requested = true;
    const auto result = run_cli({L"--service"}, fakes.make());
    CHECK(result.code == gtm::cli::kExitOk);
    CHECK(result.err.empty());
    CHECK_FALSE(fakes.etw.started);
    CHECK(fakes.service.running_reports == 0);
    CHECK(fakes.service.last_start_failure_code == 0);
    CHECK(fakes.pipe.calls == 0);
}

TEST_CASE("collector CLI --install fallback surfaces SERVICE_STOPPED startup exit code") {
    FakeDeps fakes;
    fakes.service.install_results = {false, true};
    fakes.service.install_error = install_start_stopped_error(ERROR_ACCESS_DENIED);
    const auto ok = run_cli({L"--install"}, fakes.make());
    CHECK(ok.code == gtm::cli::kExitOk);
    CHECK(ok.err.empty());
    CHECK(ok.out.find("account=local_system\n") != std::string::npos);
    CHECK(ok.out.find("fallback=1\n") != std::string::npos);
    CHECK(ok.out.find("fallback_reason=service stopped during startup, Win32=5\n") !=
          std::string::npos);
    CHECK(fakes.service.install_accounts == std::vector<bool>{false, true});
}

TEST_CASE("real named pipe: mutual authentication, lan table auth, bad frames and stop cancellation") {
    const auto name = unique_pipe_name();
    EnvVarGuard orchestrator_guard(L"GTM_PIPE_AUTHORIZED_SID");
    REQUIRE(::SetEnvironmentVariableW(L"GTM_PIPE_AUTHORIZED_SID", nullptr) != FALSE);

    // 1) 文档化挑战响应握手成功, 完整快照往返(校验整帧解码与请求 ID)
    {
        PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize, nullptr,
                          test_key_provider());
        PipeClient client(name, test_key_provider());
        gtm::Snapshot expected;
        expected.session_id = "real-pipe-session";
        expected.service_start_epoch_s = 1700000123;
        expected.wan_up_bytes = 9876;
        expected.lan_down_bytes = 5432;
        std::atomic<int> seen_type{0};
        std::atomic<std::uint32_t> seen_request_id{0};
        std::atomic<int> handler_calls{0};
        std::atomic<bool> served{false};
        std::string server_error;
        std::thread worker([&]() {
            served.store(server.serve_one(
                [&](const gtm::Frame& frame) {
                    seen_type.store(static_cast<int>(frame.type));
                    seen_request_id.store(frame.request_id);
                    handler_calls.fetch_add(1);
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
        CHECK(handler_calls.load() == 1);
        CHECK(seen_type.load() == static_cast<int>(gtm::MessageType::RequestSnapshot));
        CHECK(seen_request_id.load() == 1);
    }

    // 1a) 客户端密钥与服务端不一致 -> 客户端在发送 SetLanTable 前就拒绝服务端身份
    {
        PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize, nullptr,
                          test_key_provider());
        std::vector<std::uint8_t> wrong_key = kTestAuthKey;
        wrong_key[0] ^= 0xFF;
        PipeClient client(name, [wrong_key] { return wrong_key; });
        std::atomic<int> handler_calls{0};
        std::atomic<bool> served{false};
        std::thread worker([&]() {
            served.store(server.serve_one(
                [&](const gtm::Frame&) {
                    handler_calls.fetch_add(1);
                    return gtm::encode_frame(gtm::MessageType::Ack, 1, gtm::encode_ack());
                },
                nullptr, []() { return false; }));
        });
        REQUIRE(wait_for_pipe(name));
        std::string error;
        CHECK_FALSE(client.set_lan_table(gtm::LanTablePayload{{"10.0.0.0/8"}, {}}, error));
        CHECK(error == "pipe server authentication failed");
        worker.join();
        CHECK(served.load());
        CHECK(handler_calls.load() == 0);
    }

    // 1b) 服务端密钥不可用 -> fail-closed 返回 AuthenticationFailed
    {
        PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize, nullptr,
                          [] { return std::vector<std::uint8_t>{}; });
        PipeClient client(name, test_key_provider());
        std::atomic<int> handler_calls{0};
        std::atomic<bool> served{false};
        std::thread worker([&]() {
            served.store(server.serve_one(
                [&](const gtm::Frame&) {
                    handler_calls.fetch_add(1);
                    return gtm::encode_frame(gtm::MessageType::Ack, 1, gtm::encode_ack());
                },
                nullptr, []() { return false; }));
        });
        REQUIRE(wait_for_pipe(name));
        gtm::Snapshot actual;
        std::string error;
        CHECK_FALSE(client.request_snapshot(actual, error));
        CHECK(error == "pipe auth key unavailable");
        worker.join();
        CHECK(served.load());
        CHECK(handler_calls.load() == 0);
    }

    // 1b2) 客户端密钥缺失 -> 在连接服务端前 fail-closed, 不发送任何业务帧
    {
        PipeClient client(name, [] { return std::vector<std::uint8_t>{}; });
        gtm::Snapshot actual;
        std::string error;
        CHECK_FALSE(client.request_snapshot(actual, error));
        CHECK(error == "pipe auth key unavailable");
        error.clear();
        CHECK_FALSE(client.set_lan_table(gtm::LanTablePayload{{"10.0.0.0/8"}, {}}, error));
        CHECK(error == "pipe auth key unavailable");
    }

    // 1c) 跳过握手直接发业务帧 -> Error(AuthenticationFailed, "pipe handshake required")
    {
        PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize, nullptr,
                          test_key_provider());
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
        REQUIRE(wait_for_pipe(name));
        HANDLE pipe = ::CreateFileW(name.c_str(), kTestClientPipeAccess, 0, nullptr,
                                    OPEN_EXISTING, 0, nullptr);
        REQUIRE(pipe != INVALID_HANDLE_VALUE);
        const auto request = make_frame(gtm::MessageType::RequestSnapshot, 1, {});
        REQUIRE(write_raw_frame(pipe, request));
        std::vector<std::uint8_t> response;
        REQUIRE(read_raw_frame(pipe, response));
        ::CloseHandle(pipe);
        worker.join();
        CHECK(served.load());
        CHECK(handler_calls.load() == 0);
        const auto decoded = gtm::decode_frame(response);
        REQUIRE(decoded.ok);
        CHECK(decoded.frame.type == gtm::MessageType::Error);
        gtm::ErrorCode code = gtm::ErrorCode::Ok;
        std::string message;
        REQUIRE(gtm::decode_error(decoded.frame.payload, code, message));
        CHECK(code == gtm::ErrorCode::AuthenticationFailed);
        CHECK(message == "pipe handshake required");
    }

    // 1d) 客户端 proof MAC 错误 -> 服务端拒绝业务帧
    {
        PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize, nullptr,
                          test_key_provider());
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
        REQUIRE(wait_for_pipe(name));
        HANDLE pipe = ::CreateFileW(name.c_str(), kTestClientPipeAccess, 0, nullptr,
                                    OPEN_EXISTING, 0, nullptr);
        REQUIRE(pipe != INVALID_HANDLE_VALUE);
        std::array<std::uint8_t, gtm::collector::kPipeAuthNonceBytes> client_nonce{};
        REQUIRE(make_pipe_auth_nonce(client_nonce));
        REQUIRE(write_raw_frame(
            pipe, gtm::encode_frame(gtm::MessageType::AuthHello, 1,
                                    gtm::encode_auth_hello(client_nonce))));
        std::vector<std::uint8_t> challenge_frame;
        REQUIRE(read_raw_frame(pipe, challenge_frame));
        const auto decoded_challenge = gtm::decode_frame(challenge_frame);
        REQUIRE(decoded_challenge.ok);
        CHECK(decoded_challenge.frame.type == gtm::MessageType::AuthChallenge);
        std::array<std::uint8_t, gtm::collector::kPipeAuthNonceBytes> server_nonce{};
        std::array<std::uint8_t, gtm::collector::kPipeAuthMacBytes> server_mac{};
        REQUIRE(gtm::decode_auth_challenge(decoded_challenge.frame.payload, server_nonce, server_mac));
        REQUIRE(write_raw_frame(
            pipe, gtm::encode_frame(gtm::MessageType::AuthProof, 1,
                                    gtm::encode_auth_proof(std::vector<std::uint8_t>(
                                        gtm::collector::kPipeAuthMacBytes, 0x00)))));
        std::vector<std::uint8_t> response;
        REQUIRE(read_raw_frame(pipe, response));
        ::CloseHandle(pipe);
        worker.join();
        CHECK(served.load());
        CHECK(handler_calls.load() == 0);
        const auto decoded = gtm::decode_frame(response);
        REQUIRE(decoded.ok);
        CHECK(decoded.frame.type == gtm::MessageType::Error);
        gtm::ErrorCode code = gtm::ErrorCode::Ok;
        std::string message;
        REQUIRE(gtm::decode_error(decoded.frame.payload, code, message));
        CHECK(code == gtm::ErrorCode::AuthenticationFailed);
        CHECK(message == "pipe mutual authentication failed");
    }

    // 1f) 畸形握手帧: 短 AuthHello / proof request_id 不匹配 / 超长 payload -> Error 且不调 handler
    {
        const auto expect_handshake_error = [&](const std::vector<std::uint8_t>& hello,
                                                const std::function<bool(HANDLE)>& proof_step,
                                                const gtm::ErrorCode expected_code,
                                                const std::string& expected_message) {
            PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize, nullptr,
                              test_key_provider());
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
            REQUIRE(wait_for_pipe(name));
            HANDLE pipe = ::CreateFileW(name.c_str(), kTestClientPipeAccess, 0, nullptr,
                                        OPEN_EXISTING, 0, nullptr);
            REQUIRE(pipe != INVALID_HANDLE_VALUE);
            REQUIRE(write_raw_frame(pipe, hello));
            if (proof_step) {
                std::vector<std::uint8_t> challenge_frame;
                REQUIRE(read_raw_frame(pipe, challenge_frame));
                REQUIRE(proof_step(pipe));
            }
            std::vector<std::uint8_t> response;
            REQUIRE(read_raw_frame(pipe, response));
            ::CloseHandle(pipe);
            worker.join();
            CHECK(served.load());
            CHECK(handler_calls.load() == 0);
            const auto decoded = gtm::decode_frame(response);
            REQUIRE(decoded.ok);
            CHECK(decoded.frame.type == gtm::MessageType::Error);
            gtm::ErrorCode code = gtm::ErrorCode::Ok;
            std::string message;
            REQUIRE(gtm::decode_error(decoded.frame.payload, code, message));
            CHECK(code == expected_code);
            CHECK(message == expected_message);
        };

        // 短 AuthHello
        expect_handshake_error(
            gtm::encode_frame(gtm::MessageType::AuthHello, 1,
                              std::vector<std::uint8_t>{0x01, 0x02}),
            nullptr,
            gtm::ErrorCode::AuthenticationFailed, "invalid pipe auth hello frame");

        // AuthProof request_id 与 AuthHello 不匹配
        std::array<std::uint8_t, gtm::collector::kPipeAuthNonceBytes> nonce{};
        REQUIRE(make_pipe_auth_nonce(nonce));
        expect_handshake_error(
            gtm::encode_frame(gtm::MessageType::AuthHello, 1, gtm::encode_auth_hello(nonce)),
            [](HANDLE pipe) {
                return write_raw_frame(
                    pipe, gtm::encode_frame(gtm::MessageType::AuthProof, 2,
                                            gtm::encode_auth_proof(std::vector<std::uint8_t>(
                                                gtm::collector::kPipeAuthMacBytes, 0x00))));
            },
            gtm::ErrorCode::AuthenticationFailed, "invalid pipe auth proof frame");

        // 超长 payload 在帧头阶段即拒绝
        const std::vector<std::uint8_t> oversized(gtm::kMaxPipePayloadBytes + 1, 0x00);
        expect_handshake_error(
            gtm::encode_frame(gtm::MessageType::AuthHello, 1, oversized), nullptr,
            gtm::ErrorCode::InvalidFrame, "frame payload exceeds limit");
    }

    // 1e) 若宿主本身含特权 SID, 再跑一次正向校验(覆盖真实 CheckTokenMembership)
    if (current_token_has_privileged_sid()) {
        PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize, nullptr,
                          test_key_provider());
        PipeClient client(name, test_key_provider());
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
            PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize, nullptr,
                              test_key_provider());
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
                          client_predicate, test_key_provider());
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
        PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize, nullptr,
                          test_key_provider());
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

TEST_CASE("real named pipe: client rejects malformed auth challenge frames") {
    const auto name = unique_pipe_name();
    const std::pair<std::vector<std::uint8_t>, std::string> cases[] = {
        {gtm::encode_frame(gtm::MessageType::AuthProof, 1,
                           gtm::encode_auth_proof(std::vector<std::uint8_t>(
                               gtm::collector::kPipeAuthMacBytes, 0x00))),
         "invalid pipe auth challenge frame"},
        {gtm::encode_frame(gtm::MessageType::AuthChallenge, 2,
                           gtm::encode_auth_challenge(std::array<std::uint8_t,
                                                                 gtm::collector::kPipeAuthNonceBytes>{},
                                                      std::array<std::uint8_t,
                                                                 gtm::collector::kPipeAuthMacBytes>{})),
         "invalid pipe auth challenge frame"},
        {gtm::encode_frame(gtm::MessageType::AuthChallenge, 1,
                           std::vector<std::uint8_t>{0x01, 0x02}),
         "invalid pipe auth challenge frame"},
    };
    for (const auto& item : cases) {
        std::atomic<bool> served{false};
        std::thread worker([&]() {
            HANDLE pipe = ::CreateNamedPipeW(
                name.c_str(), PIPE_ACCESS_DUPLEX,
                PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT, 1, 1024, 1024, 0, nullptr);
            if (pipe == INVALID_HANDLE_VALUE) {
                return;
            }
            if (::ConnectNamedPipe(pipe, nullptr) != FALSE ||
                ::GetLastError() == ERROR_PIPE_CONNECTED) {
                std::vector<std::uint8_t> hello;
                if (read_raw_frame(pipe, hello)) {
                    (void)write_raw_frame(pipe, item.first);
                }
            }
            ::FlushFileBuffers(pipe);
            ::DisconnectNamedPipe(pipe);
            ::CloseHandle(pipe);
            served.store(true);
        });
        REQUIRE(wait_for_pipe(name));
        PipeClient client(name, test_key_provider());
        gtm::Snapshot actual;
        std::string error;
        CHECK_FALSE(client.request_snapshot(actual, error));
        CHECK(error == item.second);
        worker.join();
        CHECK(served.load());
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

    // 2) 受保护 DACL(D:P): 只有 SY/BA/专用服务 SID 持 0x12019f(含 0x4),
    //    LS 与当前运行身份仅 0x12008b, 不能抢占建实例
    {
        const std::wstring self_sid = current_user_sid_string();
        REQUIRE_FALSE(self_sid.empty());
        const std::wstring service_sid = L"S-1-5-80-1234567890-1234567890-1234567890-1234567890";
        PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize, nullptr,
                          test_key_provider(), service_sid);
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
        bool ls_present = false;
        bool service_present = false;
        DWORD self_mask = 0;
        DWORD ls_mask = 0;
        DWORD service_mask = 0;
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
            } else if (sid_text == L"S-1-5-19") {
                ls_present = true;
                ls_mask = allowed->Mask;
            } else if (sid_text == service_sid) {
                service_present = true;
                service_mask = allowed->Mask;
            } else if (sid_text == self_sid) {
                self_present = true;
                self_mask = allowed->Mask;
            }
        }
        REQUIRE_FALSE(au_present);
        REQUIRE(self_present);
        REQUIRE(ls_present);
        REQUIRE(service_present);
        CHECK(self_mask == 0x12008b);
        CHECK(ls_mask == 0x12008b);
        CHECK((self_mask & 0x4) == 0);
        CHECK((ls_mask & 0x4) == 0);
        CHECK(service_mask == 0x12019f);
        CHECK((service_mask & 0x4) != 0);

        // 提权宿主(SY/BA)仍可创建后续实例; 普通宿主仅持客户端掩码, 不应允许建实例
        HANDLE next = ::CreateNamedPipeW(
            name.c_str(), PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED,
            PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS,
            8, 1024, 1024, 0, nullptr);
        if (current_token_has_privileged_sid()) {
            CHECK_MESSAGE(next != INVALID_HANDLE_VALUE, "Win32=" << ::GetLastError());
        } else {
            CHECK(next == INVALID_HANDLE_VALUE);
        }
        if (next != INVALID_HANDLE_VALUE) {
            ::CloseHandle(next);
        }
        ::LocalFree(sd);
        ::CloseHandle(pipe);
        server.cancel();
        worker.join();
    }

    // 3) 编排层专用账号 ACE 仅授客户端掩码 0x12008b(不含 0x4), 且客户端可用该掩码连通
    {
        REQUIRE(::SetEnvironmentVariableW(L"GTM_PIPE_AUTHORIZED_SID", L"S-1-5-11") != FALSE);
        PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize, nullptr,
                          test_key_provider());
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
        PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize, nullptr,
                          test_key_provider());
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

    // 1) 已连接客户端不发帧 -> should_abort 中止读, serve_one 告警并返回 true(继续监听)
    {
        PipeServer server(name, 200);
        std::atomic<bool> served{false};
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
        CHECK(served.load());
        CHECK(server_error.find("pipe I/O aborted") != std::string::npos);
        ::CloseHandle(pipe);
    }

    // 2) 已连接客户端完成握手并发帧但不读响应 -> write_all 被 should_abort 中止, serve_one 仍返回 true
    {
        PipeServer server(name, 200, 64, nullptr, test_key_provider());
        std::atomic<bool> served{false};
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
        std::string auth_error;
        REQUIRE_MESSAGE(raw_auth_handshake(pipe, kTestAuthKey, auth_error), auth_error);
        const auto request = make_frame(gtm::MessageType::RequestSnapshot, 1, {});
        REQUIRE(write_raw_frame(pipe, request));
        // 故意不读响应
        worker.join();
        CHECK(served.load());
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

TEST_CASE("real named pipe: client disconnect keeps listening, stop signal exits") {
    const auto name = unique_pipe_name();
    EnvVarGuard orchestrator_guard(L"GTM_PIPE_AUTHORIZED_SID");
    REQUIRE(::SetEnvironmentVariableW(L"GTM_PIPE_AUTHORIZED_SID", nullptr) != FALSE);

    // 1) 现场缺陷 5: 客户端在读请求前关闭管道 -> serve_one 告警并返回 true,
    //    服务继续监听并处理下一条请求, 不因单个客户端断开退出
    {
        PipeServer server(name, kDefaultConnectionIoTimeoutMs, kDefaultPipeBufferSize, nullptr,
                          test_key_provider());
        std::atomic<int> rounds{0};
        std::atomic<int> handler_calls{0};
        std::atomic<bool> stopped{false};
        std::string server_error;
        std::mutex error_mutex;
        std::thread worker([&]() {
            while (!stopped.load()) {
                if (!server.serve_one(
                        [&](const gtm::Frame& frame) {
                            handler_calls.fetch_add(1);
                            return gtm::encode_frame(gtm::MessageType::Snapshot, frame.request_id,
                                                     gtm::encode_snapshot({}));
                        },
                        [&](const std::string& message) {
                            std::lock_guard<std::mutex> lock(error_mutex);
                            server_error = message;
                        },
                        [&]() { return stopped.load(); })) {
                    break;
                }
                rounds.fetch_add(1);
            }
        });
        REQUIRE(wait_for_pipe(name));
        HANDLE pipe = ::CreateFileW(name.c_str(), kTestClientPipeAccess, 0, nullptr,
                                    OPEN_EXISTING, 0, nullptr);
        REQUIRE(pipe != INVALID_HANDLE_VALUE);
        ::CloseHandle(pipe);  // 客户端在读请求前断开
        REQUIRE_MESSAGE(wait_for_pipe(name), "server stopped listening after client disconnect");
        {
            std::lock_guard<std::mutex> lock(error_mutex);
            // 客户端立即断开时 ConnectNamedPipe 可能以 ERROR_NO_DATA(232) 完成,
            // 连接阶段与请求 I/O 阶段都会产生合法的断开告警, 不对单一文案硬断言
            const bool aborted = server_error.find("pipe connection aborted") != std::string::npos ||
                                 server_error.find("pipe I/O aborted") != std::string::npos;
            CHECK(aborted);
        }
        PipeClient client(name, test_key_provider());
        gtm::Snapshot actual;
        std::string error;
        CHECK(client.request_snapshot(actual, error));
        CHECK(error.empty());
        const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(3);
        while (rounds.load() < 2 && std::chrono::steady_clock::now() < deadline) {
            std::this_thread::sleep_for(std::chrono::milliseconds(10));
        }
        CHECK(rounds.load() >= 2);
        CHECK(handler_calls.load() == 1);
        stopped.store(true);
        server.cancel();
        worker.join();
    }

    // 2) 服务停止信号仍令 serve_one 返回 false, 监听循环正常退出
    {
        PipeServer server(name);
        std::atomic<bool> stop{false};
        std::atomic<bool> served{true};
        std::thread worker([&]() {
            served.store(server.serve_one(nullptr, nullptr, [&]() { return stop.load(); }));
        });
        REQUIRE(wait_for_pipe(name));
        HANDLE pipe = ::CreateFileW(name.c_str(), kTestClientPipeAccess, 0, nullptr,
                                    OPEN_EXISTING, 0, nullptr);
        REQUIRE(pipe != INVALID_HANDLE_VALUE);
        stop.store(true);
        worker.join();
        CHECK_FALSE(served.load());
        ::CloseHandle(pipe);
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
                          []() { return true; }, test_key_provider());
    };
    auto make_client = [&]() {
        return PipeClient(name, test_key_provider());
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

TEST_CASE("read_self_module_path handles 0/122, buffer growth, success and cap") {
    const std::wstring expected =
        L"C:\\Program Files\\global-traffic-monitor-cpp\\global-traffic-monitor-cpp-collector.exe";

    // 1) 复现现场: 返回 0 + ERROR_INSUFFICIENT_BUFFER(122), 必须带出 Win32 错误码。
    {
        std::wstring path = L"stale";
        std::wstring error;
        int calls = 0;
        const bool ok = read_self_module_path(
            path, error, [&](wchar_t* buf, std::uint32_t, std::uint32_t& last_error) {
                ++calls;
                buf[0] = L'\0';
                last_error = 122;
                return 0u;
            });
        CHECK_FALSE(ok);
        CHECK(path.empty());
        CHECK(calls == 1);
        CHECK(error.find(L"GetModuleFileNameW failed") != std::wstring::npos);
        CHECK(error.find(L"Win32=122") != std::wstring::npos);
    }

    // 2) 首次缓冲区不足(返回 cap, Win32 截断语义), 翻倍扩容后成功。
    {
        std::vector<std::uint32_t> capacities;
        std::wstring path;
        std::wstring error;
        const bool ok = read_self_module_path(
            path, error, [&](wchar_t* buf, std::uint32_t cap, std::uint32_t& last_error) {
                capacities.push_back(cap);
                last_error = ERROR_SUCCESS;
                if (capacities.size() == 1) {
                    return cap;
                }
                std::memcpy(buf, expected.c_str(), (expected.size() + 1) * sizeof(wchar_t));
                return static_cast<std::uint32_t>(expected.size());
            });
        REQUIRE(ok);
        CHECK(error.empty());
        CHECK(path == expected);
        REQUIRE(capacities.size() == 2);
        CHECK(capacities[0] == MAX_PATH);
        CHECK(capacities[1] == MAX_PATH * 2);
    }

    // 3) 首次即成功, 不额外扩容。
    {
        std::wstring path;
        std::wstring error;
        int calls = 0;
        const bool ok = read_self_module_path(
            path, error, [&](wchar_t* buf, std::uint32_t cap, std::uint32_t& last_error) {
                ++calls;
                last_error = ERROR_SUCCESS;
                CHECK(cap >= expected.size() + 1);
                std::memcpy(buf, expected.c_str(), (expected.size() + 1) * sizeof(wchar_t));
                return static_cast<std::uint32_t>(expected.size());
            });
        CHECK(ok);
        CHECK(calls == 1);
        CHECK(path == expected);
    }

    // 4) 始终截断: 到达上限即失败, 不死循环。
    {
        std::wstring path;
        std::wstring error;
        int calls = 0;
        const bool ok = read_self_module_path(
            path, error, [&](wchar_t*, std::uint32_t cap, std::uint32_t& last_error) {
                ++calls;
                last_error = ERROR_INSUFFICIENT_BUFFER;
                return cap;
            });
        CHECK_FALSE(ok);
        CHECK(error.find(L"Win32=122") != std::wstring::npos);
        CHECK(calls > 1);
        CHECK(calls < 20);
    }
}

TEST_CASE("read_self_module_path default reader resolves the current test executable") {
    std::wstring path;
    std::wstring error;
    REQUIRE(read_self_module_path(path, error));
    CHECK(error.empty());
    CHECK(path.find(L"gtm_cpp_tests.exe") != std::wstring::npos);
    CHECK(::GetFileAttributesW(path.c_str()) != INVALID_FILE_ATTRIBUTES);
}

TEST_CASE("install security descriptor sets BA owner, BA group and protected SY/BA/LS DACL") {
    auto* sd = static_cast<PSECURITY_DESCRIPTOR>(make_install_security_descriptor());
    REQUIRE(sd != nullptr);
    PSID owner = nullptr;
    PSID group = nullptr;
    PACL dacl = nullptr;
    BOOL owner_defaulted = FALSE;
    BOOL group_defaulted = FALSE;
    BOOL dacl_present = FALSE;
    BOOL dacl_protected = FALSE;
    REQUIRE(::GetSecurityDescriptorOwner(sd, &owner, &owner_defaulted) != FALSE);
    REQUIRE(::GetSecurityDescriptorGroup(sd, &group, &group_defaulted) != FALSE);
    REQUIRE(::GetSecurityDescriptorDacl(sd, &dacl_present, &dacl, &dacl_protected) != FALSE);
    SECURITY_DESCRIPTOR_CONTROL control = 0;
    DWORD revision = 0;
    REQUIRE(::GetSecurityDescriptorControl(sd, &control, &revision) != FALSE);
    CHECK((control & SE_SELF_RELATIVE) != 0);
    CHECK((control & SE_DACL_PROTECTED) != 0);
    CHECK(owner_defaulted == FALSE);
    CHECK(group_defaulted == FALSE);
    CHECK(dacl_present != FALSE);
    CHECK(sid_to_text(owner) == L"S-1-5-32-544");
    CHECK(sid_to_text(group) == L"S-1-5-32-544");
    REQUIRE(dacl != nullptr);
    CHECK(dacl->AceCount == 3);
    std::vector<std::wstring> ace_sids;
    for (WORD i = 0; i < dacl->AceCount; ++i) {
        PACE_HEADER header = nullptr;
        REQUIRE(::GetAce(dacl, i, reinterpret_cast<LPVOID*>(&header)) != FALSE);
        CHECK(header->AceType == ACCESS_ALLOWED_ACE_TYPE);
        auto* allowed = reinterpret_cast<PACCESS_ALLOWED_ACE>(header);
        CHECK((allowed->Mask & (FILE_ALL_ACCESS | GENERIC_ALL | GENERIC_WRITE)) != 0);
        ace_sids.push_back(sid_to_text(reinterpret_cast<PSID>(&allowed->SidStart)));
    }
    std::sort(ace_sids.begin(), ace_sids.end());
    CHECK(ace_sids == std::vector<std::wstring>{L"S-1-5-18", L"S-1-5-19", L"S-1-5-32-544"});
    ::LocalFree(sd);

    // 回退描述符只含受保护 DACL, 不指定 Owner。
    PSECURITY_DESCRIPTOR fallback = nullptr;
    REQUIRE(::ConvertStringSecurityDescriptorToSecurityDescriptorW(
                kInstallDaclOnlySddl, SDDL_REVISION_1, &fallback, nullptr) != FALSE);
    PSID fallback_owner = nullptr;
    BOOL fallback_owner_defaulted = FALSE;
    CHECK(::GetSecurityDescriptorOwner(fallback, &fallback_owner, &fallback_owner_defaulted) != FALSE);
    CHECK(fallback_owner == nullptr);
    ::LocalFree(fallback);
}

std::wstring file_owner_sid(const std::wstring& path, const InstallSecurityOps& ops = {}) {
    PSECURITY_DESCRIPTOR sd = nullptr;
    PSID owner = nullptr;
    const DWORD status =
        ops.get_named_security
            ? ops.get_named_security(path, OWNER_SECURITY_INFORMATION, &sd)
            : ::GetNamedSecurityInfoW(path.c_str(), SE_FILE_OBJECT, OWNER_SECURITY_INFORMATION,
                                      &owner, nullptr, nullptr, nullptr, &sd);
    if (status != ERROR_SUCCESS) {
        return {};
    }
    BOOL defaulted = FALSE;
    if (owner == nullptr && sd != nullptr) {
        ::GetSecurityDescriptorOwner(sd, &owner, &defaulted);
    }
    std::wstring sid = owner != nullptr ? sid_to_text(owner) : std::wstring{};
    ::LocalFree(sd);
    return sid;
}

std::wstring current_user_sid_text() {
    HANDLE token = nullptr;
    if (::OpenProcessToken(::GetCurrentProcess(), TOKEN_QUERY, &token) == FALSE) {
        return {};
    }
    DWORD needed = 0;
    ::GetTokenInformation(token, TokenUser, nullptr, 0, &needed);
    std::vector<std::uint8_t> buffer(needed);
    std::wstring sid;
    if (needed > 0 && ::GetTokenInformation(token, TokenUser, buffer.data(), needed, &needed) != FALSE) {
        sid = sid_to_text(reinterpret_cast<TOKEN_USER*>(buffer.data())->User.Sid);
    }
    ::CloseHandle(token);
    return sid;
}

// 无提权环境的安全 ops 替身: 在 Win32 边界(GetNamedSecurityInfoW / SetNamedSecurityInfoW /
// CreateDirectoryW)用真实自相对安全描述符与真实 SID 维护对象 Owner/DACL 状态,
// 不依赖自制布尔标志; 可脚本化注入 Win32 错误码覆盖回退路径。
struct FakeSecurityState {
    std::wstring owner_sid = L"S-1-5-21-1-2-3-1001";  // 非特权用户 SID(旧版遗留 Owner)
    std::wstring dacl_aces = L"(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;LS)";
    bool dacl_protected = false;
    bool exists = false;
};

struct FakeSecuritySetCall {
    std::uint32_t security_info = 0;
    std::wstring owner_sid;  // 从传入 SD 真实解析出的 Owner SID
    std::uint32_t result = ERROR_SUCCESS;
};

struct FakeSecurityCreateCall {
    bool explicit_owner = false;
    std::wstring owner_sid;
    std::uint32_t result = ERROR_SUCCESS;
};

struct FakeSecurityOps {
    std::map<std::wstring, FakeSecurityState> states;
    std::vector<FakeSecuritySetCall> set_calls;
    std::vector<FakeSecurityCreateCall> create_calls;
    std::vector<std::uint32_t> set_results;     // 按序注入 set_named_security 返回码
    std::vector<std::uint32_t> create_results;  // 按序注入 create_directory 返回码

    static std::wstring owner_from_sd(PSECURITY_DESCRIPTOR sd) {
        PSID owner = nullptr;
        BOOL defaulted = FALSE;
        return ::GetSecurityDescriptorOwner(sd, &owner, &defaulted) != FALSE && owner != nullptr
                   ? sid_to_text(owner)
                   : std::wstring{};
    }

    PSECURITY_DESCRIPTOR build_sd(const FakeSecurityState& st) const {
        PSECURITY_DESCRIPTOR sd = nullptr;
        const std::wstring sddl = L"O:" + st.owner_sid + L"G:BA" +
                                  (st.dacl_protected ? L"D:P" : L"D:") + st.dacl_aces;
        if (::ConvertStringSecurityDescriptorToSecurityDescriptorW(
                sddl.c_str(), SDDL_REVISION_1, &sd, nullptr) == FALSE) {
            return nullptr;
        }
        return sd;
    }

    void seed(const std::wstring& path, const std::wstring& owner_sid, bool protected_dacl = false) {
        auto& st = states[path];
        st.owner_sid = owner_sid;
        st.dacl_protected = protected_dacl;
        st.exists = true;
    }

    void mark_protected_dacl(const std::wstring& path) {
        auto& st = states[path];
        st.dacl_aces = L"(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;LS)";
        st.dacl_protected = true;
        st.exists = true;
    }

    InstallSecurityOps make_ops() {
        return InstallSecurityOps{
            [this](const std::wstring& path, std::uint32_t info, PSECURITY_DESCRIPTOR sd)
                -> std::uint32_t {
                const std::uint32_t result = set_results.empty() ? ERROR_SUCCESS : take(set_results);
                const std::wstring owner = owner_from_sd(sd);
                set_calls.push_back({info, owner, result});
                if (result != ERROR_SUCCESS) {
                    return result;
                }
                auto& st = states[path];
                st.exists = true;
                if ((info & OWNER_SECURITY_INFORMATION) != 0) {
                    if (owner.empty()) {
                        return ERROR_INVALID_SECURITY_DESCR;
                    }
                    st.owner_sid = owner;
                }
                if ((info & DACL_SECURITY_INFORMATION) != 0) {
                    st.dacl_aces = L"(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;LS)";
                    st.dacl_protected = (info & PROTECTED_DACL_SECURITY_INFORMATION) != 0;
                }
                return ERROR_SUCCESS;
            },
            [this](const std::wstring& path, PSECURITY_DESCRIPTOR sd) -> std::uint32_t {
                const std::uint32_t result =
                    create_results.empty() ? ERROR_SUCCESS : take(create_results);
                const std::wstring owner = owner_from_sd(sd);
                create_calls.push_back({!owner.empty(), owner, result});
                if (result != ERROR_SUCCESS) {
                    return result;
                }
                // 无 SeRestorePrivilege 时 CreateDirectoryW 忽略 SD 里的显式 Owner, 默认 Owner=用户 SID。
                auto& st = states[path];
                st.exists = true;
                st.owner_sid = owner.empty() ? L"S-1-5-21-1-2-3-1001" : owner;
                st.dacl_aces = L"(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;LS)";
                st.dacl_protected = true;
                return ERROR_SUCCESS;
            },
            [this](const std::wstring& path, std::uint32_t, PSECURITY_DESCRIPTOR* out)
                -> std::uint32_t {
                const auto it = states.find(path);
                if (it == states.end()) {
                    return ERROR_FILE_NOT_FOUND;
                }
                *out = build_sd(it->second);
                return *out != nullptr ? ERROR_SUCCESS : ERROR_INVALID_SECURITY_DESCR;
            }};
    }

private:
    static std::uint32_t take(std::vector<std::uint32_t>& values) {
        const std::uint32_t value = values.front();
        values.erase(values.begin());
        return value;
    }
};

bool restore_deletable_dacl(const std::wstring& path) {
    const std::wstring sddl = L"D:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;LS)(A;;FA;;;" +
                              current_user_sid_text() + L")";
    PSECURITY_DESCRIPTOR sd = nullptr;
    if (::ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl.c_str(), SDDL_REVISION_1, &sd, nullptr) == FALSE) {
        return false;
    }
    BOOL present = FALSE;
    BOOL defaulted = FALSE;
    PACL dacl = nullptr;
    const bool ok = ::GetSecurityDescriptorDacl(sd, &present, &dacl, &defaulted) != FALSE &&
                    present && dacl != nullptr &&
                    ::SetNamedSecurityInfoW(const_cast<wchar_t*>(path.c_str()), SE_FILE_OBJECT,
                                            DACL_SECURITY_INFORMATION |
                                                PROTECTED_DACL_SECURITY_INFORMATION,
                                            nullptr, nullptr, dacl, nullptr) == ERROR_SUCCESS;
    ::LocalFree(sd);
    return ok;
}

// 模拟旧版遗留 exe: Owner=当前用户 SID(非特权白名单) + 非受保护 DACL。
bool seed_legacy_owner_exe(const std::wstring& path, const char* content) {
    {
        std::ofstream out(path, std::ios::binary | std::ios::trunc);
        out << content;
        if (!out) {
            return false;
        }
    }
    HANDLE token = nullptr;
    if (::OpenProcessToken(::GetCurrentProcess(), TOKEN_QUERY, &token) == FALSE) {
        return false;
    }
    DWORD needed = 0;
    ::GetTokenInformation(token, TokenUser, nullptr, 0, &needed);
    std::vector<std::uint8_t> buffer(needed);
    bool ok = false;
    if (needed > 0 && ::GetTokenInformation(token, TokenUser, buffer.data(), needed, &needed) != FALSE) {
        PSID user_sid = reinterpret_cast<TOKEN_USER*>(buffer.data())->User.Sid;
        // 先给当前用户 DACL 完全控制(Owner 隐式有 WRITE_DAC), 再显式设 Owner:
        // 否则在仅继承 Modify 的临时卷上改 Owner 会报 ERROR_ACCESS_DENIED。
        const std::wstring sddl = L"D:(A;;FA;;;" + sid_to_text(user_sid) + L")";
        PSECURITY_DESCRIPTOR sd = nullptr;
        if (::ConvertStringSecurityDescriptorToSecurityDescriptorW(
                sddl.c_str(), SDDL_REVISION_1, &sd, nullptr) != FALSE) {
            BOOL present = FALSE;
            BOOL defaulted = FALSE;
            PACL dacl = nullptr;
            ok = ::GetSecurityDescriptorDacl(sd, &present, &dacl, &defaulted) != FALSE &&
                 present && dacl != nullptr &&
                 ::SetNamedSecurityInfoW(const_cast<wchar_t*>(path.c_str()), SE_FILE_OBJECT,
                                         DACL_SECURITY_INFORMATION, nullptr, nullptr, dacl,
                                         nullptr) == ERROR_SUCCESS;
            ::LocalFree(sd);
        }
        if (ok) {
            ok = ::SetNamedSecurityInfoW(const_cast<wchar_t*>(path.c_str()), SE_FILE_OBJECT,
                                         OWNER_SECURITY_INFORMATION, user_sid, nullptr, nullptr,
                                         nullptr) == ERROR_SUCCESS;
        }
    }
    ::CloseHandle(token);
    return ok;
}

bool apply_protected_privileged_dacl(const std::wstring& path) {
    PSECURITY_DESCRIPTOR sd = nullptr;
    if (::ConvertStringSecurityDescriptorToSecurityDescriptorW(
            kInstallDaclOnlySddl, SDDL_REVISION_1, &sd, nullptr) == FALSE) {
        return false;
    }
    BOOL present = FALSE;
    BOOL defaulted = FALSE;
    PACL dacl = nullptr;
    const bool ok = ::GetSecurityDescriptorDacl(sd, &present, &dacl, &defaulted) != FALSE &&
                    present && dacl != nullptr &&
                    ::SetNamedSecurityInfoW(const_cast<wchar_t*>(path.c_str()), SE_FILE_OBJECT,
                                            DACL_SECURITY_INFORMATION |
                                                PROTECTED_DACL_SECURITY_INFORMATION,
                                            nullptr, nullptr, dacl, nullptr) == ERROR_SUCCESS;
    ::LocalFree(sd);
    return ok;
}

bool has_protected_privileged_dacl(const std::wstring& path, const InstallSecurityOps& ops = {}) {
    PSECURITY_DESCRIPTOR sd = nullptr;
    PACL dacl = nullptr;
    const DWORD status =
        ops.get_named_security
            ? ops.get_named_security(path, DACL_SECURITY_INFORMATION, &sd)
            : ::GetNamedSecurityInfoW(path.c_str(), SE_FILE_OBJECT, DACL_SECURITY_INFORMATION,
                                      nullptr, nullptr, &dacl, nullptr, &sd);
    if (status != ERROR_SUCCESS) {
        return false;
    }
    BOOL dacl_defaulted = FALSE;
    if (dacl == nullptr && sd != nullptr) {
        BOOL present = FALSE;
        ::GetSecurityDescriptorDacl(sd, &present, &dacl, &dacl_defaulted);
        if (present == FALSE) dacl = nullptr;
    }
    SECURITY_DESCRIPTOR_CONTROL control = 0;
    DWORD revision = 0;
    bool ok = ::GetSecurityDescriptorControl(sd, &control, &revision) != FALSE &&
              (control & SE_DACL_PROTECTED) != 0 && dacl != nullptr;
    constexpr ACCESS_MASK kMask = FILE_ALL_ACCESS | GENERIC_ALL | GENERIC_WRITE;
    for (WORD i = 0; ok && i < dacl->AceCount; ++i) {
        ACCESS_ALLOWED_ACE* ace = nullptr;
        if (::GetAce(dacl, i, reinterpret_cast<void**>(&ace)) == FALSE) {
            ok = false;
            break;
        }
        const std::wstring sid = ace->Header.AceType == ACCESS_ALLOWED_ACE_TYPE
                                     ? sid_to_text(reinterpret_cast<PSID>(&ace->SidStart))
                                     : std::wstring{};
        if ((ace->Mask & kMask) != 0 && sid != L"S-1-5-18" && sid != L"S-1-5-19" &&
            sid != L"S-1-5-32-544") {
            ok = false;
        }
    }
    ::LocalFree(sd);
    return ok;
}

// 无提权环境下模拟提权进程收敛 Owner=BA + 受保护 DACL 的替身:
// apply_dacl 真实调用生产 ensure_ba_owner, is_secure 真实读取 Owner SID 与受保护 DACL,
// 不依赖任何自制布尔标志。
struct FakeInstallAclOps {
    int apply_calls = 0;
    int verify_calls = 0;
    bool apply_should_fail = false;
    bool verify_should_fail = false;
    std::string converged_content;  // 收敛前读取, 之后 DACL 仅授特权组, 普通用户不再可读
    std::vector<std::wstring> hardened_paths;
    FakeSecurityOps security;  // 在 Win32 边界维护真实 Owner/DACL 状态

    // 先于 TempDir 析构: 恢复当前用户可删的 DACL, 避免临时目录残留。
    ~FakeInstallAclOps() {
        for (const auto& path : hardened_paths) {
            restore_deletable_dacl(path);
        }
    }

    InstallAclOps make_ops() {
        const InstallSecurityOps ops = security.make_ops();
        return InstallAclOps{
            [this, ops](const std::wstring& path, std::wstring& error) {
                ++apply_calls;
                if (apply_should_fail) {
                    error = L"SetNamedSecurityInfoW failed, Win32=5";
                    return false;
                }
                {
                    std::ifstream in(path, std::ios::binary);
                    converged_content.assign(std::istreambuf_iterator<char>(in),
                                             std::istreambuf_iterator<char>());
                }
                if (!apply_protected_privileged_dacl(path)) {
                    error = L"apply_protected_privileged_dacl failed";
                    return false;
                }
                hardened_paths.push_back(path);
                security.mark_protected_dacl(path);
                std::wstring owner_error;
                if (!ensure_ba_owner(path, owner_error, ops)) {
                    error = L"ensure_ba_owner failed: " + owner_error;
                    return false;
                }
                if (file_owner_sid(path, ops) != L"S-1-5-32-544") {
                    error = L"owner did not converge to BA";
                    return false;
                }
                return true;
            },
            [this, ops](const std::wstring& path) {
                ++verify_calls;
                return !verify_should_fail &&
                       file_owner_sid(path, ops) == L"S-1-5-32-544" &&
                       has_protected_privileged_dacl(path, ops);
            }};
    }
};

TEST_CASE("ensure_installed_exe_security converges legacy non-privileged owner exe before copy") {
    gtm::test::TempDir dir("svc-legacy-copy");
    const std::wstring source = (dir.path / L"source.exe").wstring();
    const std::wstring destination = (dir.path / L"collector.exe").wstring();
    REQUIRE(seed_legacy_owner_exe(source, "new"));
    REQUIRE(seed_legacy_owner_exe(destination, "old"));
    // 旧 exe 的 Owner 是非特权用户 SID, 且 DACL 非受保护。
    const std::wstring legacy_owner = file_owner_sid(destination);
    CHECK(legacy_owner != L"S-1-5-32-544");
    CHECK(legacy_owner != L"S-1-5-18");
    CHECK_FALSE(has_protected_privileged_dacl(destination));

    FakeInstallAclOps fake;
    fake.security.seed(destination, legacy_owner);
    const InstallSecurityOps security_ops = fake.security.make_ops();
    CHECK(file_owner_sid(destination, security_ops) == legacy_owner);
    CHECK_FALSE(has_protected_privileged_dacl(destination, security_ops));

    std::wstring error;
    CHECK(ensure_installed_exe_security(destination, source, error, fake.make_ops()));
    CHECK(error.empty());
    CHECK(fake.apply_calls == 1);
    CHECK(fake.verify_calls == 1);
    CHECK(fake.converged_content == "new");
    CHECK(file_owner_sid(destination, security_ops) == L"S-1-5-32-544");
    CHECK(has_protected_privileged_dacl(destination, security_ops));
    // 提权令牌下真实 OS 文件 Owner 亦必须为 BA(非提权令牌受 Win32=1307 限制, 不触发 UAC)。
    if (is_process_elevated()) {
        CHECK(file_owner_sid(destination) == L"S-1-5-32-544");
    }
}

TEST_CASE("ensure_installed_exe_security converges idempotent exe without copy") {
    gtm::test::TempDir dir("svc-legacy-idempotent");
    const std::wstring destination = (dir.path / L"collector.exe").wstring();
    REQUIRE(seed_legacy_owner_exe(destination, "installed"));
    CHECK(file_owner_sid(destination) != L"S-1-5-32-544");

    FakeInstallAclOps fake;
    fake.security.seed(destination, file_owner_sid(destination));
    const InstallSecurityOps security_ops = fake.security.make_ops();
    std::wstring error;
    CHECK(ensure_installed_exe_security(destination, destination, error, fake.make_ops()));
    CHECK(error.empty());
    CHECK(fake.apply_calls == 1);
    CHECK(fake.verify_calls == 1);
    CHECK(fake.converged_content == "installed");
    CHECK(file_owner_sid(destination, security_ops) == L"S-1-5-32-544");
    CHECK(has_protected_privileged_dacl(destination, security_ops));
    if (is_process_elevated()) {
        CHECK(file_owner_sid(destination) == L"S-1-5-32-544");
    }

    // 收敛失败或复验失败都不得视为安装成功。
    FakeInstallAclOps apply_failed;
    apply_failed.apply_should_fail = true;
    std::wstring apply_error;
    CHECK_FALSE(ensure_installed_exe_security(destination, destination, apply_error,
                                              apply_failed.make_ops()));
    CHECK(apply_failed.apply_calls == 1);
    CHECK(apply_failed.verify_calls == 0);
    CHECK(apply_error.find(L"SetNamedSecurityInfoW failed") != std::wstring::npos);

    FakeInstallAclOps verify_failed;
    verify_failed.security.seed(destination, current_user_sid_text(), true);
    verify_failed.verify_should_fail = true;
    std::wstring verify_error;
    CHECK_FALSE(ensure_installed_exe_security(destination, destination, verify_error,
                                              verify_failed.make_ops()));
    CHECK(verify_failed.apply_calls == 1);
    CHECK(verify_failed.verify_calls == 1);
    CHECK(verify_error.find(L"installed exe ACL check failed") != std::wstring::npos);
}

TEST_CASE("ensure_installed_exe_security rejects reparse point and directory before convergence") {
    gtm::test::TempDir dir("svc-dest-guard");
    const std::wstring source = (dir.path / L"source.exe").wstring();
    REQUIRE(seed_legacy_owner_exe(source, "new"));
    const std::wstring link = (dir.path / L"link.exe").wstring();
    REQUIRE(::CreateSymbolicLinkW(link.c_str(), source.c_str(),
                                  SYMBOLIC_LINK_FLAG_ALLOW_UNPRIVILEGED_CREATE) != FALSE);

    FakeInstallAclOps symlink_ops;
    std::wstring symlink_error;
    CHECK_FALSE(ensure_installed_exe_security(link, source, symlink_error, symlink_ops.make_ops()));
    CHECK(symlink_error.find(L"reparse point") != std::wstring::npos);
    CHECK(symlink_ops.apply_calls == 0);
    CHECK(symlink_ops.verify_calls == 0);

    const std::wstring subdir = (dir.path / L"dir.exe").wstring();
    REQUIRE(::CreateDirectoryW(subdir.c_str(), nullptr) != FALSE);
    FakeInstallAclOps dir_ops;
    std::wstring dir_error;
    CHECK_FALSE(ensure_installed_exe_security(subdir, source, dir_error, dir_ops.make_ops()));
    CHECK(dir_error.find(L"directory") != std::wstring::npos);
    CHECK(dir_ops.apply_calls == 0);
    CHECK(dir_ops.verify_calls == 0);
}

TEST_CASE("apply_secure_file_dacl converges owner and protected DACL in one call") {
    constexpr std::uint32_t kCombinedInfo = OWNER_SECURITY_INFORMATION |
                                            DACL_SECURITY_INFORMATION |
                                            PROTECTED_DACL_SECURITY_INFORMATION;
    const std::wstring path = L"C:\\Program Files\\global-traffic-monitor-cpp\\collector.exe";
    FakeSecurityOps fake;
    fake.seed(path, L"S-1-5-21-1-2-3-1001");
    const InstallSecurityOps ops = fake.make_ops();
    CHECK_FALSE(is_secure_file_object(path, ops));

    std::wstring error;
    CHECK(apply_secure_file_dacl(path, error, ops));
    CHECK(error.empty());
    REQUIRE(fake.set_calls.size() == 1);
    CHECK(fake.set_calls[0].security_info == kCombinedInfo);
    CHECK(fake.set_calls[0].owner_sid == L"S-1-5-32-544");
    CHECK(fake.set_calls[0].result == ERROR_SUCCESS);
    CHECK(file_owner_sid(path, ops) == L"S-1-5-32-544");
    CHECK(has_protected_privileged_dacl(path, ops));
    CHECK(is_secure_file_object(path, ops));
}

TEST_CASE("apply_secure_file_dacl falls back to stepwise DACL then OWNER on Win32 errors") {
    constexpr std::uint32_t kCombinedInfo = OWNER_SECURITY_INFORMATION |
                                            DACL_SECURITY_INFORMATION |
                                            PROTECTED_DACL_SECURITY_INFORMATION;
    constexpr std::uint32_t kDaclInfo =
        DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION;
    const std::wstring path = L"C:\\Program Files\\global-traffic-monitor-cpp\\collector.exe";
    const std::wstring user_sid = L"S-1-5-21-1-2-3-1001";

    for (const DWORD combined_error : {static_cast<DWORD>(ERROR_ACCESS_DENIED),
                                       static_cast<DWORD>(ERROR_INVALID_SECURITY_DESCR)}) {
        FakeSecurityOps fake;
        fake.seed(path, user_sid);
        fake.set_results = {combined_error, ERROR_SUCCESS, ERROR_SUCCESS};
        const InstallSecurityOps ops = fake.make_ops();
        std::wstring error;
        CHECK(apply_secure_file_dacl(path, error, ops));
        CHECK(error.empty());
        REQUIRE(fake.set_calls.size() == 3);
        CHECK(fake.set_calls[0].security_info == kCombinedInfo);
        CHECK(fake.set_calls[0].result == combined_error);
        CHECK(fake.set_calls[1].security_info == kDaclInfo);
        CHECK((fake.set_calls[1].security_info & OWNER_SECURITY_INFORMATION) == 0);
        CHECK(fake.set_calls[2].security_info == OWNER_SECURITY_INFORMATION);
        CHECK(fake.set_calls[2].owner_sid == L"S-1-5-32-544");
        CHECK(fake.set_calls[2].result == ERROR_SUCCESS);
        CHECK(file_owner_sid(path, ops) == L"S-1-5-32-544");
        CHECK(has_protected_privileged_dacl(path, ops));
        CHECK(is_secure_file_object(path, ops));
    }

    // 分步 DACL 失败: 错误冒泡到调用方, 不继续设 Owner。
    {
        FakeSecurityOps fake;
        fake.seed(path, user_sid);
        fake.set_results = {ERROR_ACCESS_DENIED, ERROR_ACCESS_DENIED};
        std::wstring error;
        CHECK_FALSE(apply_secure_file_dacl(path, error, fake.make_ops()));
        CHECK(error.find(L"SetNamedSecurityInfoW failed, Win32=5") != std::wstring::npos);
        REQUIRE(fake.set_calls.size() == 2);
        CHECK(fake.set_calls[1].security_info == kDaclInfo);
        CHECK(file_owner_sid(path, fake.make_ops()) == user_sid);
    }
    // 分步 OWNER 失败: DACL 已收敛但 Owner 未收敛, 整体失败。
    {
        FakeSecurityOps fake;
        fake.seed(path, user_sid);
        fake.set_results = {ERROR_INVALID_SECURITY_DESCR, ERROR_SUCCESS, ERROR_ACCESS_DENIED};
        const InstallSecurityOps ops = fake.make_ops();
        std::wstring error;
        CHECK_FALSE(apply_secure_file_dacl(path, error, ops));
        CHECK(error.find(L"SetNamedSecurityInfoW failed, Win32=5") != std::wstring::npos);
        REQUIRE(fake.set_calls.size() == 3);
        CHECK(file_owner_sid(path, ops) == user_sid);
        CHECK(has_protected_privileged_dacl(path, ops));
        CHECK_FALSE(is_secure_file_object(path, ops));
    }
}

TEST_CASE("ensure_ba_owner converges BA owner and fails closed on Win32 error") {
    const std::wstring path = L"C:\\Program Files\\global-traffic-monitor-cpp\\collector.exe";
    const std::wstring user_sid = L"S-1-5-21-1-2-3-1001";

    {
        FakeSecurityOps fake;
        fake.seed(path, user_sid);
        const InstallSecurityOps ops = fake.make_ops();
        std::wstring error;
        CHECK(ensure_ba_owner(path, error, ops));
        CHECK(error.empty());
        REQUIRE(fake.set_calls.size() == 1);
        CHECK(fake.set_calls[0].security_info == OWNER_SECURITY_INFORMATION);
        CHECK(fake.set_calls[0].owner_sid == L"S-1-5-32-544");
        CHECK(file_owner_sid(path, ops) == L"S-1-5-32-544");
    }
    {
        FakeSecurityOps fake;
        fake.seed(path, user_sid);
        fake.set_results = {ERROR_ACCESS_DENIED};
        std::wstring error;
        CHECK_FALSE(ensure_ba_owner(path, error, fake.make_ops()));
        CHECK(error.find(L"SetNamedSecurityInfoW(OWNER) failed, Win32=5") != std::wstring::npos);
        REQUIRE(fake.set_calls.size() == 1);
        CHECK(fake.set_calls[0].owner_sid == L"S-1-5-32-544");
        CHECK(file_owner_sid(path, fake.make_ops()) == user_sid);
    }
}

TEST_CASE("ensure_secure_directory falls back to DACL-only create then BA owner") {
    gtm::test::TempDir dir("svc-dir-fallback");
    const std::wstring target = (dir.path / L"install").wstring();

    for (const DWORD create_error : {static_cast<DWORD>(ERROR_INVALID_SECURITY_DESCR),
                                     static_cast<DWORD>(ERROR_ACCESS_DENIED)}) {
        FakeSecurityOps fake;
        fake.create_results = {create_error, ERROR_SUCCESS};
        const InstallSecurityOps ops = fake.make_ops();
        std::wstring error;
        CHECK(ensure_secure_directory(target, error, ops));
        CHECK(error.empty());
        REQUIRE(fake.create_calls.size() == 2);
        CHECK(fake.create_calls[0].explicit_owner);
        CHECK(fake.create_calls[0].owner_sid == L"S-1-5-32-544");
        CHECK(fake.create_calls[0].result == create_error);
        CHECK_FALSE(fake.create_calls[1].explicit_owner);
        CHECK(fake.create_calls[1].result == ERROR_SUCCESS);
        REQUIRE(fake.set_calls.size() == 1);
        CHECK(fake.set_calls[0].security_info == OWNER_SECURITY_INFORMATION);
        CHECK(fake.set_calls[0].owner_sid == L"S-1-5-32-544");
        CHECK(file_owner_sid(target, ops) == L"S-1-5-32-544");
        CHECK(has_protected_privileged_dacl(target, ops));
        CHECK(is_secure_file_object(target, ops));
    }

    // 回退建目录后 ensure_ba_owner 失败: fail-closed。
    {
        FakeSecurityOps fake;
        fake.create_results = {ERROR_INVALID_SECURITY_DESCR, ERROR_SUCCESS};
        fake.set_results = {ERROR_ACCESS_DENIED};
        std::wstring error;
        CHECK_FALSE(ensure_secure_directory(target, error, fake.make_ops()));
        CHECK(error.find(L"SetNamedSecurityInfoW(OWNER) failed, Win32=5") != std::wstring::npos);
        CHECK(fake.create_calls.size() == 2);
        CHECK(fake.set_calls.size() == 1);
    }
}

TEST_CASE("ensure_secure_directory converges legacy user-owner directory and re-verifies") {
    gtm::test::TempDir dir("svc-dir-legacy");
    const std::wstring target = dir.path.wstring();
    const std::wstring user_sid = current_user_sid_text();
    REQUIRE_FALSE(user_sid.empty());

    {
        FakeSecurityOps fake;
        fake.seed(target, user_sid, true);  // 旧目录有受保护特权 DACL, 但 Owner=用户 SID
        const InstallSecurityOps ops = fake.make_ops();
        CHECK(file_owner_sid(target, ops) == user_sid);
        CHECK_FALSE(is_secure_file_object(target, ops));
        std::wstring error;
        CHECK(ensure_secure_directory(target, error, ops));
        CHECK(error.empty());
        CHECK(fake.create_calls.empty());
        REQUIRE(fake.set_calls.size() == 1);
        CHECK(fake.set_calls[0].security_info == OWNER_SECURITY_INFORMATION);
        CHECK(fake.set_calls[0].owner_sid == L"S-1-5-32-544");
        CHECK(file_owner_sid(target, ops) == L"S-1-5-32-544");
        CHECK(is_secure_file_object(target, ops));
        CHECK(has_protected_privileged_dacl(target, ops));
    }
    {
        FakeSecurityOps fake;
        fake.seed(target, user_sid, true);
        fake.set_results = {ERROR_ACCESS_DENIED};
        std::wstring error;
        CHECK_FALSE(ensure_secure_directory(target, error, fake.make_ops()));
        CHECK(error.find(L"install directory ACL or reparse point check failed") !=
              std::wstring::npos);
        CHECK(file_owner_sid(target, fake.make_ops()) == user_sid);
        CHECK_FALSE(is_secure_file_object(target, fake.make_ops()));
    }
}

struct FakeServiceControl {
    static constexpr std::uintptr_t kHandle = 0x1234;
    std::wstring registered_name;
    std::wstring dispatched_name;
    void(WINAPI* handler)(DWORD) = nullptr;
    std::vector<SERVICE_STATUS> statuses;
    int register_calls = 0;
    int dispatch_calls = 0;
    DWORD fail_status_on = 0;
    bool shutdown_during_stopped = false;
    RunningReporter custom_report_running;

    ServiceControlOps make_ops() {
        return ServiceControlOps{
            [this](const wchar_t* name, void(WINAPI* cb)(DWORD)) -> SERVICE_STATUS_HANDLE {
                ++register_calls;
                registered_name = name;
                handler = cb;
                return reinterpret_cast<SERVICE_STATUS_HANDLE>(kHandle);
            },
            [this](SERVICE_STATUS_HANDLE handle, const SERVICE_STATUS& status) {
                CHECK(handle == reinterpret_cast<SERVICE_STATUS_HANDLE>(kHandle));
                if (shutdown_during_stopped && status.dwCurrentState == SERVICE_STOPPED &&
                    handler != nullptr) {
                    handler(SERVICE_CONTROL_SHUTDOWN);
                }
                statuses.push_back(status);
                if (fail_status_on != 0 && status.dwCurrentState == fail_status_on) {
                    return false;
                }
                return true;
            },
            [this](const wchar_t* name, void(WINAPI* entry)(DWORD, LPWSTR*)) {
                ++dispatch_calls;
                dispatched_name = name;
                entry(0, nullptr);
                return true;
            },
            custom_report_running};
    }
};

TEST_CASE("service_main reports START_PENDING then RUNNING only after body reports ready") {
    FakeServiceControl fake;
    ServiceManager manager;
    std::wstring error;
    int body_calls = 0;
    const bool ok = manager.dispatch_with_ops(
        [&](StopPredicate should_stop, RunningReporter report_running, StartFailureReporter) {
            ++body_calls;
            CHECK_FALSE(should_stop());
            // RUNNING 不得在进入 body 前上报, 否则 install() 在 ETW 就绪前误判会话不存在。
            REQUIRE(fake.statuses.size() == 1);
            CHECK(fake.statuses[0].dwCurrentState == SERVICE_START_PENDING);
            REQUIRE(report_running != nullptr);
            CHECK(report_running());
            REQUIRE(fake.statuses.size() == 2);
            CHECK(fake.statuses[1].dwCurrentState == SERVICE_RUNNING);
        },
        error, fake.make_ops());
    CHECK(ok);
    CHECK(error.empty());
    CHECK(body_calls == 1);
    CHECK(fake.register_calls == 1);
    CHECK(fake.dispatch_calls == 1);
    CHECK(fake.registered_name == gtm::kServiceName);
    CHECK(fake.dispatched_name == gtm::kServiceName);
    REQUIRE(fake.statuses.size() == 3);
    CHECK(fake.statuses[0].dwCurrentState == SERVICE_START_PENDING);
    CHECK(fake.statuses[1].dwCurrentState == SERVICE_RUNNING);
    CHECK(fake.statuses[2].dwCurrentState == SERVICE_STOPPED);
    for (const auto& status : fake.statuses) {
        CHECK(status.dwServiceType == SERVICE_WIN32_OWN_PROCESS);
        CHECK(status.dwWin32ExitCode == 0);
        CHECK(status.dwCheckPoint == 0);
        CHECK(status.dwWaitHint == 0);
    }
    constexpr DWORD kControls = SERVICE_ACCEPT_STOP | SERVICE_ACCEPT_SHUTDOWN;
    CHECK(fake.statuses[0].dwControlsAccepted == kControls);
    CHECK(fake.statuses[1].dwControlsAccepted == kControls);
    CHECK(fake.statuses[2].dwControlsAccepted == 0);
}

TEST_CASE("service stop control reports STOP_PENDING and signals body to stop") {
    FakeServiceControl fake;
    ServiceManager manager;
    std::wstring error;
    int body_calls = 0;
    bool observed_stop = false;
    const bool ok = manager.dispatch_with_ops(
        [&](StopPredicate should_stop, RunningReporter report_running, StartFailureReporter) {
            ++body_calls;
            REQUIRE(report_running != nullptr);
            CHECK(report_running());
            REQUIRE(fake.handler != nullptr);
            fake.handler(SERVICE_CONTROL_STOP);
            observed_stop = should_stop();
        },
        error, fake.make_ops());
    CHECK(ok);
    CHECK(error.empty());
    CHECK(body_calls == 1);
    CHECK(observed_stop);
    REQUIRE(fake.statuses.size() == 4);
    CHECK(fake.statuses[0].dwCurrentState == SERVICE_START_PENDING);
    CHECK(fake.statuses[1].dwCurrentState == SERVICE_RUNNING);
    CHECK(fake.statuses[2].dwCurrentState == SERVICE_STOP_PENDING);
    CHECK(fake.statuses[3].dwCurrentState == SERVICE_STOPPED);
    CHECK(fake.statuses[2].dwControlsAccepted == 0);
    CHECK(fake.statuses[3].dwControlsAccepted == 0);
}

TEST_CASE("install_start_timeout_error diagnoses SERVICE_RUNNING timeout with last Win32") {
    CHECK(kServiceStartWaitMs == 10000);
    const std::wstring zero_error = install_start_timeout_error(kServiceStartWaitMs, 0);
    CHECK(zero_error ==
          L"service did not reach SERVICE_RUNNING within 10000 ms, last Win32=0");
    CHECK(zero_error.find(L"StartServiceW failed") == std::wstring::npos);

    const std::wstring win32_error =
        install_start_timeout_error(kServiceStartWaitMs, ERROR_SERVICE_NOT_ACTIVE);
    CHECK(win32_error ==
          L"service did not reach SERVICE_RUNNING within 10000 ms, last Win32=1062");
    CHECK(win32_error.find(L"StartServiceW failed") == std::wstring::npos);
}

TEST_CASE("install_start_stopped_error carries Win32 exit code and optional service-specific code") {
    const std::wstring denied = install_start_stopped_error(ERROR_ACCESS_DENIED);
    CHECK(denied == L"service stopped during startup, Win32=5");
    CHECK(denied.find(L"did not reach SERVICE_RUNNING") == std::wstring::npos);
    CHECK(install_start_stopped_error(ERROR_SERVICE_SPECIFIC_ERROR, 42) ==
          L"service stopped during startup, Win32=1066, service-specific=42");
    CHECK(install_start_stopped_error(ERROR_SERVICE_SPECIFIC_ERROR, 0) ==
          L"service stopped during startup, Win32=1066");
}

struct FakeServiceStart {
    static constexpr std::uintptr_t kManager = 0x1001;
    static constexpr std::uintptr_t kService = 0x2002;
    DWORD reported_state = SERVICE_START_PENDING;
    DWORD stop_exit_code = ERROR_SUCCESS;
    DWORD service_specific_exit_code = 0;
    bool start_ok = true;
    bool query_ok = true;
    DWORD query_error = ERROR_SUCCESS;
    std::uint32_t timeout_ms = 100;
    int start_calls = 0;
    int query_calls = 0;
    int close_calls = 0;

    ServiceStartOps make_ops() {
        return ServiceStartOps{
            timeout_ms,
            [this](DWORD access) {
                CHECK(access == SC_MANAGER_CONNECT);
                return reinterpret_cast<SC_HANDLE>(kManager);
            },
            [this](SC_HANDLE manager, const wchar_t*, DWORD access) {
                CHECK(manager == reinterpret_cast<SC_HANDLE>(kManager));
                CHECK(access == (SERVICE_START | SERVICE_QUERY_STATUS));
                return reinterpret_cast<SC_HANDLE>(kService);
            },
            [this](SC_HANDLE service, LPSERVICE_STATUS status) {
                CHECK(service == reinterpret_cast<SC_HANDLE>(kService));
                ++query_calls;
                if (!query_ok) {
                    ::SetLastError(query_error);
                    return FALSE;
                }
                status->dwCurrentState = reported_state;
                status->dwWin32ExitCode =
                    reported_state == SERVICE_STOPPED ? stop_exit_code : ERROR_SUCCESS;
                status->dwServiceSpecificExitCode =
                    reported_state == SERVICE_STOPPED ? service_specific_exit_code : 0;
                return TRUE;
            },
            [this](SC_HANDLE service, DWORD argc, LPCWSTR*) {
                CHECK(service == reinterpret_cast<SC_HANDLE>(kService));
                CHECK(argc == 0);
                ++start_calls;
                if (!start_ok) ::SetLastError(ERROR_SERVICE_ALREADY_RUNNING);
                return start_ok ? TRUE : FALSE;
            },
            [this](SC_HANDLE) {
                ++close_calls;
                return TRUE;
            }};
    }
};

TEST_CASE("start returns false with timeout diagnosis when SERVICE_RUNNING wait times out") {
    FakeServiceStart fake;
    ServiceManager manager;
    std::wstring error;
    // 陈旧的 last Win32 不得渗入纯超时诊断。
    ::SetLastError(ERROR_ACCESS_DENIED);
    const bool ok = manager.start_with_ops(error, fake.make_ops());
    CHECK_FALSE(ok);
    CHECK(error == install_start_timeout_error(fake.timeout_ms, 0));
    CHECK(error.find(L"StartServiceW failed") == std::wstring::npos);
    CHECK(error.find(L"last Win32=0") != std::wstring::npos);
    CHECK(fake.start_calls == 1);
    CHECK(fake.query_calls >= 2);
    CHECK(fake.close_calls == 2);
}

TEST_CASE("start fails fast on SERVICE_STOPPED with non-zero exit code instead of waiting for timeout") {
    FakeServiceStart fake;
    fake.reported_state = SERVICE_STOPPED;
    fake.stop_exit_code = ERROR_ACCESS_DENIED;
    fake.timeout_ms = 10000;  // 若空等超时, 本单测会挂 10s
    ServiceManager manager;
    std::wstring error;
    // 陈旧 last Win32 不得渗入 STOPPED 诊断, 应取 SERVICE_STATUS.dwWin32ExitCode。
    ::SetLastError(ERROR_INVALID_HANDLE);
    CHECK_FALSE(manager.start_with_ops(error, fake.make_ops()));
    CHECK(error == install_start_stopped_error(ERROR_ACCESS_DENIED));
    CHECK(error.find(L"Win32=5") != std::string::npos);
    CHECK(error.find(L"last Win32=0") == std::wstring::npos);
    CHECK(error.find(L"did not reach SERVICE_RUNNING") == std::wstring::npos);
    CHECK(fake.start_calls == 1);
    // start_with_ops 先查一次 already_running, 再在 wait_for_state 首次查询即见到 STOPPED 返回。
    CHECK(fake.query_calls == 2);
    CHECK(fake.close_calls == 2);
}

TEST_CASE("start surfaces service-specific exit code when SERVICE_STOPPED reports 1066") {
    FakeServiceStart fake;
    fake.reported_state = SERVICE_STOPPED;
    fake.stop_exit_code = ERROR_SERVICE_SPECIFIC_ERROR;
    fake.service_specific_exit_code = 42;
    fake.timeout_ms = 10000;
    ServiceManager manager;
    std::wstring error;
    CHECK_FALSE(manager.start_with_ops(error, fake.make_ops()));
    CHECK(error == install_start_stopped_error(ERROR_SERVICE_SPECIFIC_ERROR, 42));
    CHECK(error.find(L"service-specific=42") != std::string::npos);
    CHECK(fake.query_calls == 2);
}

TEST_CASE("start separates StartServiceW failure and QueryServiceStatus failure from timeout") {
    {
        FakeServiceStart fake;
        fake.start_ok = false;
        ServiceManager manager;
        std::wstring error;
        CHECK_FALSE(manager.start_with_ops(error, fake.make_ops()));
        CHECK(error == L"StartServiceW failed, Win32=1056");
        CHECK(fake.start_calls == 1);
        CHECK(fake.query_calls == 1);
        CHECK(fake.close_calls == 2);
    }
    {
        FakeServiceStart fake;
        fake.query_ok = false;
        fake.query_error = ERROR_INVALID_HANDLE;
        ServiceManager manager;
        std::wstring error;
        CHECK_FALSE(manager.start_with_ops(error, fake.make_ops()));
        CHECK(error == install_start_timeout_error(fake.timeout_ms, ERROR_INVALID_HANDLE));
        CHECK(error.find(L"last Win32=6") != std::wstring::npos);
        CHECK(error.find(L"StartServiceW failed") == std::wstring::npos);
        CHECK(fake.start_calls == 1);
        CHECK(fake.close_calls == 2);
    }
    {
        FakeServiceStart fake;
        fake.reported_state = SERVICE_RUNNING;
        ServiceManager manager;
        std::wstring error;
        CHECK(manager.start_with_ops(error, fake.make_ops()));
        CHECK(error.empty());
        CHECK(fake.start_calls == 0);
        CHECK(fake.close_calls == 2);
    }
}

struct FakeServiceInstall {
    static constexpr std::uintptr_t kManager = 0x3001;
    static constexpr std::uintptr_t kService = 0x4002;
    DWORD reported_state = SERVICE_START_PENDING;
    DWORD stop_exit_code = ERROR_SUCCESS;
    DWORD service_specific_exit_code = 0;
    bool start_ok = true;
    std::uint32_t timeout_ms = 100;
    int create_calls = 0;
    int sid_calls = 0;
    int auth_key_calls = 0;
    int delete_calls = 0;
    int start_calls = 0;
    int query_calls = 0;
    int etw_calls = 0;
    int etw_status = ERROR_SUCCESS;
    std::vector<int> etw_status_sequence;
    bool etw_exists_result = true;
    std::vector<std::uintptr_t> closed_handles;

    InstallOps make_ops() {
        InstallOps ops;
        ops.start_wait_ms = timeout_ms;
        ops.is_elevated = [] { return true; };
        ops.ensure_directory = [](const std::wstring&, std::wstring&) { return true; };
        ops.ensure_exe_security = [](const std::wstring&, const std::wstring&, std::wstring&) {
            return true;
        };
        ops.open_sc_manager = [this](DWORD access) {
            CHECK(access == SC_MANAGER_ALL_ACCESS);
            return reinterpret_cast<SC_HANDLE>(kManager);
        };
        ops.open_service = [this](SC_HANDLE manager, const wchar_t*, DWORD access) {
            CHECK(manager == reinterpret_cast<SC_HANDLE>(kManager));
            CHECK(access == SERVICE_ALL_ACCESS);
            ::SetLastError(ERROR_SERVICE_DOES_NOT_EXIST);
            return static_cast<SC_HANDLE>(nullptr);
        };
        ops.create_service = [this]() {
            ++create_calls;
            return reinterpret_cast<SC_HANDLE>(kService);
        };
        ops.configure_service_sid = [this](SC_HANDLE service) {
            CHECK(service == reinterpret_cast<SC_HANDLE>(kService));
            ++sid_calls;
            return true;
        };
        ops.setup_pipe_auth = [this](std::wstring&) {
            ++auth_key_calls;
            return true;
        };
        ops.delete_service = [this](SC_HANDLE service) {
            CHECK(service == reinterpret_cast<SC_HANDLE>(kService));
            ++delete_calls;
            return TRUE;
        };
        ops.set_failure_actions = [](SC_HANDLE) {};
        ops.query_service_status = [this](SC_HANDLE service, LPSERVICE_STATUS status) {
            CHECK(service == reinterpret_cast<SC_HANDLE>(kService));
            ++query_calls;
            status->dwCurrentState = reported_state;
            status->dwWin32ExitCode =
                reported_state == SERVICE_STOPPED ? stop_exit_code : ERROR_SUCCESS;
            status->dwServiceSpecificExitCode =
                reported_state == SERVICE_STOPPED ? service_specific_exit_code : 0;
            return TRUE;
        };
        ops.start_service = [this](SC_HANDLE service, DWORD argc, LPCWSTR*) {
            CHECK(service == reinterpret_cast<SC_HANDLE>(kService));
            CHECK(argc == 0);
            ++start_calls;
            if (!start_ok) ::SetLastError(ERROR_SERVICE_ALREADY_RUNNING);
            return start_ok ? TRUE : FALSE;
        };
        ops.close_service_handle = [this](SC_HANDLE handle) {
            closed_handles.push_back(reinterpret_cast<std::uintptr_t>(handle));
            return TRUE;
        };
        ops.query_etw_session = [this](const std::wstring&, bool& exists) {
            ++etw_calls;
            int status = etw_status;
            if (!etw_status_sequence.empty()) {
                status = etw_status_sequence.front();
                etw_status_sequence.erase(etw_status_sequence.begin());
            }
            exists = status == ERROR_SUCCESS && etw_exists_result;
            return status;
        };
        return ops;
    }
};

TEST_CASE("install reports StartServiceW failure with Win32 code and closes SCM and service handles") {
    FakeServiceInstall fake;
    fake.start_ok = false;
    ServiceManager manager;
    std::wstring error;
    CHECK_FALSE(manager.install_with_ops(false, error, fake.make_ops()));
    CHECK(error == L"StartServiceW failed, Win32=1056");
    CHECK(error.find(L"Win32=1056") != std::wstring::npos);
    CHECK(fake.create_calls == 1);
    CHECK(fake.start_calls == 1);
    CHECK(fake.query_calls == 0);
    CHECK(fake.etw_calls == 0);
    CHECK(fake.delete_calls == 1);
    REQUIRE(fake.closed_handles.size() == 2);
    CHECK(fake.closed_handles[0] == FakeServiceInstall::kService);
    CHECK(fake.closed_handles[1] == FakeServiceInstall::kManager);
}

TEST_CASE("install diagnoses SERVICE_RUNNING wait timeout and closes SCM and service handles") {
    FakeServiceInstall fake;
    ServiceManager manager;
    std::wstring error;
    // 陈旧 last Win32 不得渗入纯超时诊断。
    ::SetLastError(ERROR_ACCESS_DENIED);
    CHECK_FALSE(manager.install_with_ops(false, error, fake.make_ops()));
    CHECK(error == install_start_timeout_error(fake.timeout_ms, 0));
    CHECK(error.find(L"100 ms") != std::wstring::npos);
    CHECK(error.find(L"last Win32=0") != std::wstring::npos);
    CHECK(error.find(L"StartServiceW failed") == std::wstring::npos);
    CHECK(fake.create_calls == 1);
    CHECK(fake.start_calls == 1);
    CHECK(fake.query_calls >= 2);
    CHECK(fake.etw_calls == 0);
    CHECK(fake.delete_calls == 1);
    REQUIRE(fake.closed_handles.size() == 2);
    CHECK(fake.closed_handles[0] == FakeServiceInstall::kService);
    CHECK(fake.closed_handles[1] == FakeServiceInstall::kManager);
}

TEST_CASE("install fails fast on SERVICE_STOPPED with exit code and closes SCM and service handles") {
    FakeServiceInstall fake;
    fake.reported_state = SERVICE_STOPPED;
    fake.stop_exit_code = ERROR_ACCESS_DENIED;
    fake.timeout_ms = 10000;  // 真实 ETW 启动失败必须立即透出, 不空等满 10s
    ServiceManager manager;
    std::wstring error;
    ::SetLastError(ERROR_INVALID_HANDLE);
    CHECK_FALSE(manager.install_with_ops(false, error, fake.make_ops()));
    CHECK(error == install_start_stopped_error(ERROR_ACCESS_DENIED));
    CHECK(error.find(L"Win32=5") != std::string::npos);
    CHECK(error.find(L"did not reach SERVICE_RUNNING") == std::wstring::npos);
    CHECK(fake.create_calls == 1);
    CHECK(fake.start_calls == 1);
    CHECK(fake.query_calls == 1);
    CHECK(fake.etw_calls == 0);
    CHECK(fake.delete_calls == 1);
    REQUIRE(fake.closed_handles.size() == 2);
    CHECK(fake.closed_handles[0] == FakeServiceInstall::kService);
    CHECK(fake.closed_handles[1] == FakeServiceInstall::kManager);
}

TEST_CASE("install retries ETW query after transient ControlTraceW 4201 and succeeds") {
    FakeServiceInstall fake;
    fake.reported_state = SERVICE_RUNNING;
    fake.etw_status_sequence = {ERROR_WMI_INSTANCE_NOT_FOUND, ERROR_WMI_INSTANCE_NOT_FOUND,
                                ERROR_SUCCESS};
    auto ops = fake.make_ops();
    ops.etw_query_timeout_ms = 500;
    ops.etw_query_interval_ms = 1;
    ServiceManager manager;
    std::wstring error;
    CHECK(manager.install_with_ops(false, error, ops));
    CHECK(error.empty());
    CHECK(fake.etw_calls == 3);
    CHECK(fake.sid_calls == 1);
    CHECK(fake.auth_key_calls == 1);
    CHECK(fake.delete_calls == 0);
    CHECK(fake.closed_handles.size() == 2);
    CHECK(kEtwQueryRetryMs == 3000);
    CHECK(kEtwQueryIntervalMs == 200);
}

TEST_CASE("install fails fast when service SID or pipe auth key setup fails") {
    {
        FakeServiceInstall fake;
        fake.reported_state = SERVICE_RUNNING;
        auto ops = fake.make_ops();
        ops.configure_service_sid = [](SC_HANDLE) {
            ::SetLastError(ERROR_ACCESS_DENIED);
            return false;
        };
        ServiceManager manager;
        std::wstring error;
        CHECK_FALSE(manager.install_with_ops(false, error, ops));
        CHECK(error ==
              L"ChangeServiceConfig2W(SERVICE_CONFIG_SERVICE_SID_INFO) failed, Win32=5");
        CHECK(fake.start_calls == 0);
        CHECK(fake.delete_calls == 1);
        REQUIRE(fake.closed_handles.size() == 2);
        CHECK(fake.closed_handles[0] == FakeServiceInstall::kService);
        CHECK(fake.closed_handles[1] == FakeServiceInstall::kManager);
    }
    {
        FakeServiceInstall fake;
        fake.reported_state = SERVICE_RUNNING;
        auto ops = fake.make_ops();
        ops.setup_pipe_auth = [](std::wstring& err) {
            err = L"pipe auth key unavailable";
            return false;
        };
        ServiceManager manager;
        std::wstring error;
        CHECK_FALSE(manager.install_with_ops(false, error, ops));
        CHECK(error == L"pipe auth key unavailable");
        CHECK(fake.sid_calls == 1);
        CHECK(fake.start_calls == 0);
        CHECK(fake.delete_calls == 1);
        REQUIRE(fake.closed_handles.size() == 2);
        CHECK(fake.closed_handles[0] == FakeServiceInstall::kService);
        CHECK(fake.closed_handles[1] == FakeServiceInstall::kManager);
    }
    {
        // 已存在服务失败路径: 只重配不删除服务项
        FakeServiceInstall fake;
        fake.reported_state = SERVICE_STOPPED;
        auto ops = fake.make_ops();
        ops.open_service = [](SC_HANDLE manager, const wchar_t*, DWORD access) {
            CHECK(manager == reinterpret_cast<SC_HANDLE>(FakeServiceInstall::kManager));
            CHECK(access == SERVICE_ALL_ACCESS);
            return reinterpret_cast<SC_HANDLE>(FakeServiceInstall::kService);
        };
        ops.change_service_config = [] { return TRUE; };
        ops.setup_pipe_auth = [](std::wstring& err) {
            err = L"pipe auth key unavailable";
            return false;
        };
        ServiceManager manager;
        std::wstring error;
        CHECK_FALSE(manager.install_with_ops(false, error, ops));
        CHECK(error == L"pipe auth key unavailable");
        CHECK(fake.create_calls == 0);
        CHECK(fake.sid_calls == 1);
        CHECK(fake.start_calls == 0);
        CHECK(fake.delete_calls == 0);
        REQUIRE(fake.closed_handles.size() == 2);
        CHECK(fake.closed_handles[0] == FakeServiceInstall::kService);
        CHECK(fake.closed_handles[1] == FakeServiceInstall::kManager);
    }
}

TEST_CASE("configure_service_sid_with passes SERVICE_SID_TYPE_UNRESTRICTED and propagates errors") {
    const auto info = make_service_sid_info();
    CHECK(info.dwServiceSidType == SERVICE_SID_TYPE_UNRESTRICTED);

    int calls = 0;
    const auto fake = configure_service_sid_with(
        reinterpret_cast<SC_HANDLE>(0x5001),
        [&](SC_HANDLE service, DWORD info_level, const SERVICE_SID_INFO& passed) {
            ++calls;
            CHECK(service == reinterpret_cast<SC_HANDLE>(0x5001));
            CHECK(info_level == SERVICE_CONFIG_SERVICE_SID_INFO);
            CHECK(passed.dwServiceSidType == SERVICE_SID_TYPE_UNRESTRICTED);
            return TRUE;
        });
    CHECK(fake);
    CHECK(calls == 1);

    // 通过 install_with_ops 注入真实配置函数, 验证失败时 DeleteService 回滚
    FakeServiceInstall install_fake;
    install_fake.reported_state = SERVICE_RUNNING;
    auto ops = install_fake.make_ops();
    ops.configure_service_sid = nullptr;
    ops.change_service_sid_info = [](SC_HANDLE, DWORD, const SERVICE_SID_INFO&) {
        ::SetLastError(ERROR_ACCESS_DENIED);
        return FALSE;
    };
    ServiceManager manager;
    std::wstring error;
    CHECK_FALSE(manager.install_with_ops(false, error, ops));
    CHECK(error.find(L"Win32=5") != std::wstring::npos);
    CHECK(install_fake.auth_key_calls == 0);
    CHECK(install_fake.start_calls == 0);
    CHECK(install_fake.delete_calls == 1);
}

TEST_CASE("install fails with last ControlTraceW status after ETW query retry exhaustion") {
    FakeServiceInstall fake;
    fake.reported_state = SERVICE_RUNNING;
    fake.etw_status = ERROR_WMI_INSTANCE_NOT_FOUND;
    fake.etw_exists_result = false;
    auto ops = fake.make_ops();
    ops.etw_query_timeout_ms = 20;
    ops.etw_query_interval_ms = 2;
    ServiceManager manager;
    std::wstring error;
    CHECK_FALSE(manager.install_with_ops(false, error, ops));
    CHECK(error ==
          L"service started but ETW session is unavailable, ControlTraceW status=4201 "
          L"(retry with LocalSystem)");
    CHECK(fake.etw_calls >= 2);
    CHECK(fake.delete_calls == 1);
    REQUIRE(fake.closed_handles.size() == 2);
    CHECK(fake.closed_handles[0] == FakeServiceInstall::kService);
    CHECK(fake.closed_handles[1] == FakeServiceInstall::kManager);
}

TEST_CASE("install does not retry ETW query on non-4201 ControlTraceW error") {
    FakeServiceInstall fake;
    fake.reported_state = SERVICE_RUNNING;
    fake.etw_status = ERROR_ACCESS_DENIED;
    fake.etw_exists_result = false;
    auto ops = fake.make_ops();
    ops.etw_query_timeout_ms = 200;
    ops.etw_query_interval_ms = 1;
    ServiceManager manager;
    std::wstring error;
    CHECK_FALSE(manager.install_with_ops(true, error, ops));
    CHECK(error == L"service started but ETW session is unavailable, ControlTraceW status=5");
    CHECK(fake.etw_calls == 1);
    CHECK(fake.delete_calls == 1);
    CHECK(fake.closed_handles.size() == 2);
}

TEST_CASE("service control after STOPPED does not emit STOP_PENDING and ops do not leak") {
    FakeServiceControl fake;
    fake.shutdown_during_stopped = true;
    ServiceManager manager;
    std::wstring error;
    int body_calls = 0;
    CHECK(manager.dispatch_with_ops(
        [&](StopPredicate, RunningReporter report_running, StartFailureReporter) {
            ++body_calls;
            CHECK(report_running());
        },
        error, fake.make_ops()));
    CHECK(error.empty());
    CHECK(body_calls == 1);
    REQUIRE(fake.statuses.size() == 3);
    CHECK(fake.statuses[0].dwCurrentState == SERVICE_START_PENDING);
    CHECK(fake.statuses[1].dwCurrentState == SERVICE_RUNNING);
    CHECK(fake.statuses[2].dwCurrentState == SERVICE_STOPPED);
    REQUIRE(fake.handler != nullptr);
    fake.handler(SERVICE_CONTROL_SHUTDOWN);
    fake.handler(SERVICE_CONTROL_STOP);
    CHECK(fake.statuses.size() == 3);  // STOPPED 之后不得再报 STOP_PENDING

    // dispatch_with_ops 结束时清空 ops, 后续 dispatch 不再复用注入替身。
    const int dispatch_calls = fake.dispatch_calls;
    std::wstring plain_error;
    CHECK_FALSE(manager.dispatch([](StopPredicate, RunningReporter, StartFailureReporter) {}, plain_error));
    CHECK(plain_error.find(L"StartServiceCtrlDispatcherW failed") != std::wstring::npos);
    CHECK(fake.dispatch_calls == dispatch_calls);
    CHECK(fake.statuses.size() == 3);
}

TEST_CASE("service_main aborts before body when START_PENDING report fails") {
    FakeServiceControl fake;
    fake.fail_status_on = SERVICE_START_PENDING;
    ServiceManager manager;
    std::wstring error;
    int body_calls = 0;
    CHECK(manager.dispatch_with_ops([&](StopPredicate, RunningReporter, StartFailureReporter) { ++body_calls; }, error,
                                    fake.make_ops()));
    CHECK(error.empty());
    CHECK(body_calls == 0);
    REQUIRE(fake.statuses.size() == 1);
    CHECK(fake.statuses[0].dwCurrentState == SERVICE_START_PENDING);
    REQUIRE(fake.handler != nullptr);
    fake.handler(SERVICE_CONTROL_STOP);
    CHECK(fake.statuses.size() == 1);  // 失败终止后不得再报 STOP_PENDING
}

TEST_CASE("service_main reports STOPPED without RUNNING when body fails to become ready") {
    FakeServiceControl fake;
    ServiceManager manager;
    std::wstring error;
    int body_calls = 0;
    CHECK(manager.dispatch_with_ops(
        [&](StopPredicate, RunningReporter report_running, StartFailureReporter) {
            ++body_calls;
            CHECK(report_running != nullptr);
            // 模拟 CollectorService::start() 失败: 不调用 reporter, 直接返回。
        },
        error, fake.make_ops()));
    CHECK(error.empty());
    CHECK(body_calls == 1);
    REQUIRE(fake.statuses.size() == 2);
    CHECK(fake.statuses[0].dwCurrentState == SERVICE_START_PENDING);
    CHECK(fake.statuses[1].dwCurrentState == SERVICE_STOPPED);
    REQUIRE(fake.handler != nullptr);
    fake.handler(SERVICE_CONTROL_STOP);
    CHECK(fake.statuses.size() == 2);  // STOPPED 后不得再报 STOP_PENDING
}

TEST_CASE("service_main reports STOPPED after RUNNING report fails") {
    FakeServiceControl fake;
    fake.fail_status_on = SERVICE_RUNNING;
    ServiceManager manager;
    std::wstring error;
    int body_calls = 0;
    CHECK(manager.dispatch_with_ops(
        [&](StopPredicate, RunningReporter report_running, StartFailureReporter) {
            ++body_calls;
            CHECK_FALSE(report_running());
        },
        error, fake.make_ops()));
    CHECK(error.empty());
    CHECK(body_calls == 1);
    REQUIRE(fake.statuses.size() == 3);
    CHECK(fake.statuses[0].dwCurrentState == SERVICE_START_PENDING);
    CHECK(fake.statuses[1].dwCurrentState == SERVICE_RUNNING);
    CHECK(fake.statuses[2].dwCurrentState == SERVICE_STOPPED);
    REQUIRE(fake.handler != nullptr);
    fake.handler(SERVICE_CONTROL_STOP);
    CHECK(fake.statuses.size() == 3);
}

TEST_CASE("service_main uses injected RunningReporter instead of default status report") {
    FakeServiceControl fake;
    int reporter_calls = 0;
    fake.custom_report_running = [&]() {
        ++reporter_calls;
        return false;
    };
    ServiceManager manager;
    std::wstring error;
    CHECK(manager.dispatch_with_ops(
        [&](StopPredicate, RunningReporter report_running, StartFailureReporter) {
            REQUIRE(report_running != nullptr);
            CHECK_FALSE(report_running());
        },
        error, fake.make_ops()));
    CHECK(error.empty());
    CHECK(reporter_calls == 1);
    REQUIRE(fake.statuses.size() == 2);
    CHECK(fake.statuses[0].dwCurrentState == SERVICE_START_PENDING);
    CHECK(fake.statuses[1].dwCurrentState == SERVICE_STOPPED);
}

TEST_CASE("service_main reports STOPPED with body startup error code in dwWin32ExitCode") {
    FakeServiceControl fake;
    ServiceManager manager;
    std::wstring error;
    int body_calls = 0;
    CHECK(manager.dispatch_with_ops(
        [&](StopPredicate, RunningReporter report_running,
            StartFailureReporter report_start_failure) {
            ++body_calls;
            REQUIRE(report_start_failure != nullptr);
            // 模拟 LocalService ETW 启动失败: 不报 RUNNING, 写入真实 Win32 错误码。
            report_start_failure(ERROR_ACCESS_DENIED);
            CHECK(report_running != nullptr);
        },
        error, fake.make_ops()));
    CHECK(error.empty());
    CHECK(body_calls == 1);
    REQUIRE(fake.statuses.size() == 2);
    CHECK(fake.statuses[0].dwCurrentState == SERVICE_START_PENDING);
    CHECK(fake.statuses[0].dwWin32ExitCode == 0);
    CHECK(fake.statuses[1].dwCurrentState == SERVICE_STOPPED);
    CHECK(fake.statuses[1].dwWin32ExitCode == ERROR_ACCESS_DENIED);
    REQUIRE(fake.handler != nullptr);
    fake.handler(SERVICE_CONTROL_STOP);
    CHECK(fake.statuses.size() == 2);
}

TEST_CASE("service stop control during START_PENDING suppresses STOP_PENDING and RUNNING") {
    {
        FakeServiceControl fake;
        ServiceManager manager;
        std::wstring error;
        bool observed_stop = false;
        CHECK(manager.dispatch_with_ops(
            [&](StopPredicate should_stop, RunningReporter report_running, StartFailureReporter) {
                CHECK_FALSE(should_stop());
                REQUIRE(fake.handler != nullptr);
                fake.handler(SERVICE_CONTROL_STOP);
                observed_stop = should_stop();
                // 默认 RunningReporter 在 stop_event 已置位时拒绝上报 RUNNING。
                CHECK_FALSE(report_running());
            },
            error, fake.make_ops()));
        CHECK(error.empty());
        CHECK(observed_stop);
        REQUIRE(fake.statuses.size() == 2);
        CHECK(fake.statuses[0].dwCurrentState == SERVICE_START_PENDING);
        CHECK(fake.statuses[1].dwCurrentState == SERVICE_STOPPED);
        CHECK(fake.statuses[1].dwWin32ExitCode == 0);
    }
    {
        FakeServiceControl fake;
        int custom_calls = 0;
        fake.custom_report_running = [&]() {
            ++custom_calls;
            return true;
        };
        ServiceManager manager;
        std::wstring error;
        CHECK(manager.dispatch_with_ops(
            [&](StopPredicate should_stop, RunningReporter report_running, StartFailureReporter) {
                REQUIRE(fake.handler != nullptr);
                fake.handler(SERVICE_CONTROL_SHUTDOWN);
                CHECK(should_stop());
                // 注入的 reporter 也不得在 stop_event 置位后被调用。
                CHECK_FALSE(report_running());
            },
            error, fake.make_ops()));
        CHECK(error.empty());
        CHECK(custom_calls == 0);
        REQUIRE(fake.statuses.size() == 2);
        CHECK(fake.statuses[0].dwCurrentState == SERVICE_START_PENDING);
        CHECK(fake.statuses[1].dwCurrentState == SERVICE_STOPPED);
    }
}
