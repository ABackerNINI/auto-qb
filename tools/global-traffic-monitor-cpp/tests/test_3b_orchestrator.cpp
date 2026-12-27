#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iterator>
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
#include <httplib.h>

#include "gtm/file_io.hpp"
#include "gtm/http_server.hpp"
#include "gtm/orchestrator.hpp"
#include "gtm/platform.hpp"
#include "test_3a_support.hpp"

namespace {

using namespace gtm;
using namespace gtm::orch;

struct FakeNic final : INicCounters {
    NicReadResult counters;
    OnLinkResult on_link;
    NicReadResult read(const Config&) override { return counters; }
    OnLinkResult on_link_prefixes(const Config&) override { return on_link; }
};

struct FakePipe final : collector::IPipeClient {
    Snapshot snapshot;
    bool ok = true;
    std::string error;
    int table_pushes = 0;
    LanTablePayload last_table;
    bool request_snapshot(Snapshot& out, std::string& err) override {
        if (!ok) {
            err = error.empty() ? "pipe unavailable" : error;
            return false;
        }
        out = snapshot;
        return true;
    }
    bool set_lan_table(const LanTablePayload& table, std::string& err) override {
        if (!ok) {
            err = error.empty() ? "pipe unavailable" : error;
            return false;
        }
        ++table_pushes;
        last_table = table;
        return true;
    }
};

struct FakeRegistry final : IRegistry {
    std::wstring command;
    std::size_t command_limit = kAutostartCommandMax;
    bool write_fail = false;
    std::wstring write_error = L"registry write denied";
    bool is_registered(std::wstring&) const override { return !command.empty(); }
    bool write(const std::wstring& cmd, std::wstring& error) override {
        if (write_fail) {
            error = write_error;
            return false;
        }
        if (cmd.size() > command_limit) {
            error = L"command too long";
            return false;
        }
        command = cmd;
        error.clear();
        return true;
    }
    bool remove(std::wstring& error) override {
        command.clear();
        error.clear();
        return true;
    }
};

struct FakeLock final : IInstanceLock {
    int acquires = 0;
    int releases = 0;
    bool ok = true;
    bool acquire(std::string& error) override {
        ++acquires;
        if (!ok) {
            error = "locked by another instance";
            return false;
        }
        return true;
    }
    void release() override { ++releases; }
};

struct FakeCollectorActions final : ICollectorActions {
    CollectorRuntimeStatus st;
    std::string hash = "0123456789abcdef";
    bool action_ok = true;
    std::string action_error;
    mutable std::mutex mutex;
    CollectorRuntimeStatus status() const override {
        std::lock_guard<std::mutex> lock(mutex);
        return st;
    }
    std::string exe_sha256() const override { return hash; }
    bool install(std::string& error) override { return run("install", error); }
    bool upgrade(std::string& error) override { return run("upgrade", error); }
    bool uninstall(std::string& error) override { return run("uninstall", error); }
    bool run(const std::string& action, std::string& error) {
        std::lock_guard<std::mutex> lock(mutex);
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
        st.last_action = action;
        if (!action_ok) {
            error = action_error.empty() ? "elevation denied" : action_error;
            st.last_action_result = "failed";
            st.last_action_error = error;
            return false;
        }
        st.last_action_result = "succeeded";
        st.last_action_error.clear();
        return true;
    }
    void record_action_failure(const std::string& action, const std::string& error) override {
        std::lock_guard<std::mutex> lock(mutex);
        st.last_action = action;
        st.last_action_result = "failed";
        st.last_action_error = error;
    }
};

struct FakePusher final : IPusher {
    std::mutex mutex;
    std::vector<nlohmann::json> events;
    bool push(const std::string&, const std::string&, const nlohmann::json& event,
              double, std::string&) override {
        std::lock_guard<std::mutex> lock(mutex);
        events.push_back(event);
        return true;
    }
};

struct FakeLogger final : ILogger {
    std::vector<std::string> lines;
    void log(const std::string& level, const std::string& message) override {
        lines.push_back(level + " " + message);
    }
};

struct Fixture {
    gtm::test::TempDir dir{"orch"};
    std::unique_ptr<FakeNic> nic = std::make_unique<FakeNic>();
    std::unique_ptr<FakePipe> pipe = std::make_unique<FakePipe>();
    std::unique_ptr<FakeRegistry> registry = std::make_unique<FakeRegistry>();
    std::unique_ptr<FakeLock> lock = std::make_unique<FakeLock>();
    std::unique_ptr<FakeCollectorActions> collector = std::make_unique<FakeCollectorActions>();
    std::unique_ptr<FakePusher> pusher = std::make_unique<FakePusher>();
    std::unique_ptr<FakeLogger> logger = std::make_unique<FakeLogger>();
    std::shared_ptr<gtm::test::FakeClock> clock = std::make_shared<gtm::test::FakeClock>();
    OrchestratorPaths paths;
    OrchestratorDeps deps;
    std::unique_ptr<OrchestratorCore> core;

    Fixture() {
        clock->wall = gtm::test::epoch_for_local_date(2026, 12, 27, 12);
        paths.data_dir = dir.path.wstring();
        paths.pointer_dir = (dir.path / "pointer").wstring();
        paths.endpoint_file = (dir.path / "pointer" / L"endpoint.json").wstring();
        paths.lock_file = (dir.path / "pointer" / L"instance.lock").wstring();
        paths.log_file = (dir.path / L"gtm-cpp.log").wstring();
        paths.exe_path = L"C:\\Program Files\\global-traffic-monitor-cpp\\global-traffic-monitor-cpp.exe";
        nic->counters.counters["eth0"] = {1000, 2000};
        nic->on_link.status = 0;
        nic->on_link.prefixes.push_back(*parse_cidr("192.168.0.0/24"));
        collector->st.installed = true;
        collector->st.running = true;
        collector->st.version = "0.1.0";
        collector->st.protocol_version = kPipeProtocolVersion;
        pipe->snapshot = gtm::test::make_snapshot("sess-1", 0, 0, 0, 0);
        deps.nic = nic.get();
        deps.pipe = pipe.get();
        deps.registry = registry.get();
        deps.lock = lock.get();
        deps.collector_actions = collector.get();
        deps.pusher = pusher.get();
        deps.logger = logger.get();
        deps.clock = Clock{[this] { return clock->wall; }, [this] { return clock->mono; }};
        deps.token_generator = [] { return std::string(43, 'A'); };
        core = std::make_unique<OrchestratorCore>(paths, deps);
    }

    bool init() {
        std::string error;
        const bool ok = core->initialize(error);
        if (!ok) logger->log("ERROR", error);
        return ok;
    }
};

std::wstring test_user_sid() {
    HANDLE token = nullptr;
    if (::OpenProcessToken(::GetCurrentProcess(), TOKEN_QUERY, &token) == FALSE) {
        return {};
    }
    DWORD needed = 0;
    ::GetTokenInformation(token, TokenUser, nullptr, 0, &needed);
    std::vector<std::uint8_t> buffer(needed);
    std::wstring sid_text;
    if (needed > 0 && ::GetTokenInformation(token, TokenUser, buffer.data(), needed, &needed) != FALSE) {
        auto* info = reinterpret_cast<TOKEN_USER*>(buffer.data());
        LPWSTR text = nullptr;
        if (::ConvertSidToStringSidW(info->User.Sid, &text) != FALSE) {
            sid_text = text;
            ::LocalFree(text);
        }
    }
    ::CloseHandle(token);
    return sid_text;
}

bool set_protected_dacl(const std::filesystem::path& path, const std::wstring& sddl) {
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
                                            DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                                            nullptr, nullptr, dacl, nullptr) == ERROR_SUCCESS;
    ::LocalFree(sd);
    return ok;
}

bool has_private_token_dacl(const std::filesystem::path& path) {
    PSECURITY_DESCRIPTOR sd = nullptr;
    PACL dacl = nullptr;
    PSID owner = nullptr;
    if (::GetNamedSecurityInfoW(path.c_str(), SE_FILE_OBJECT,
                                OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
                                &owner, nullptr, &dacl, nullptr, &sd) != ERROR_SUCCESS) {
        return false;
    }
    SECURITY_DESCRIPTOR_CONTROL control = 0;
    DWORD revision = 0;
    bool ok = ::GetSecurityDescriptorControl(sd, &control, &revision) != FALSE &&
              (control & SE_DACL_PRESENT) != 0 && (control & SE_DACL_PROTECTED) != 0 &&
              dacl != nullptr;
    const std::wstring self = test_user_sid();
    PSID self_sid = nullptr;
    if (ok && !self.empty() && ::ConvertStringSidToSidW(self.c_str(), &self_sid) != FALSE) {
        ok = ::EqualSid(owner, self_sid) != FALSE;
        ::LocalFree(self_sid);
    } else {
        ok = false;
    }
    constexpr ACCESS_MASK kWriteBits =
        FILE_WRITE_DATA | FILE_APPEND_DATA | FILE_WRITE_ATTRIBUTES | FILE_WRITE_EA |
        DELETE | WRITE_DAC | WRITE_OWNER | GENERIC_WRITE | GENERIC_ALL;
    for (WORD i = 0; ok && i < dacl->AceCount; ++i) {
        PACE_HEADER ace = nullptr;
        if (::GetAce(dacl, i, reinterpret_cast<LPVOID*>(&ace)) == FALSE) {
            ok = false;
            break;
        }
        if ((ace->AceFlags & INHERITED_ACE) != 0) {
            ok = false;  // 不得含继承 ACE(尤其继承写 ACE)
            break;
        }
        if ((ace->AceFlags & INHERIT_ONLY_ACE) != 0 || ace->AceType == ACCESS_DENIED_ACE_TYPE) {
            continue;
        }
        if (ace->AceType != ACCESS_ALLOWED_ACE_TYPE) {
            ok = false;
            break;
        }
        auto* allowed = reinterpret_cast<PACCESS_ALLOWED_ACE>(ace);
        PSID ace_sid = reinterpret_cast<PSID>(&allowed->SidStart);
        if ((allowed->Mask & kWriteBits) != 0 && !::EqualSid(ace_sid, owner)) {
            bool privileged = false;
            for (const wchar_t* sid_text : {L"S-1-5-18", L"S-1-5-32-544"}) {
                PSID expected = nullptr;
                if (::ConvertStringSidToSidW(sid_text, &expected) != FALSE) {
                    privileged = privileged || ::EqualSid(ace_sid, expected) != FALSE;
                    ::LocalFree(expected);
                }
            }
            if (!privileged) {
                ok = false;
            }
        }
    }
    ::LocalFree(sd);
    return ok;
}

std::string read_text_file(const std::filesystem::path& path) {
    std::ifstream in(path, std::ios::binary);
    return {std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>()};
}

}  // namespace

TEST_CASE("initialize acquires lock, pushes LAN table, generates token and writes 11-key endpoint") {
    Fixture f;
    REQUIRE(f.init());
    CHECK(f.lock->acquires == 1);
    CHECK(f.pipe->table_pushes == 1);
    CHECK(f.core->token() == std::string(43, 'A'));
    REQUIRE_FALSE(f.core->token().empty());

    nlohmann::json ep;
    {
        std::ifstream in(f.paths.endpoint_file, std::ios::binary);
        REQUIRE(in.is_open());
        ep = nlohmann::json::parse(in);
    }
    for (const char* key : {"schema", "version", "pid", "started_at", "host", "port",
                            "data_dir", "token_path", "exe_path", "autostart_registered", "autostart_error"}) {
        CHECK(ep.contains(key));
    }
    CHECK(ep["schema"] == 1);
    CHECK(ep["host"] == "127.0.0.1");
    CHECK(ep["autostart_registered"] == true);
    CHECK(ep["autostart_error"].is_null());
    f.core->set_http_port(54321);
    {
        std::ifstream in2(f.paths.endpoint_file, std::ios::binary);
        REQUIRE(in2.is_open());
        CHECK(nlohmann::json::parse(in2)["port"] == 54321);
    }
    f.core->close();
    CHECK(f.lock->releases == 1);
    CHECK_FALSE(std::filesystem::exists(f.paths.endpoint_file));
}

TEST_CASE("high schema in state.json rejects startup") {
    Fixture f;
    REQUIRE_FALSE(static_cast<bool>(atomic_write_text(f.dir.file("state.json"), R"({"schema":9})")));
    std::string error;
    CHECK_FALSE(f.core->initialize(error));
    CHECK(error.find("模式版本") != std::string::npos);
}

TEST_CASE("HTTP control plane enforces Bearer and exposes GTM plus new status keys") {
    Fixture f;
    REQUIRE(f.init());
    ControlServer server(*f.core, f.core->token(), "127.0.0.1", 0);
    std::string error;
    REQUIRE(server.start(error));
    f.core->set_http_port(server.port());

    httplib::Client client("127.0.0.1", server.port());
    auto unauth = client.Post("/subscribe", R"({"endpoint":"http://127.0.0.1:9999/notify","token":"t"})",
                              "application/json");
    REQUIRE(unauth);
    CHECK(unauth->status == 401);  // 401 出口已排空请求体, 不触发 WinError 10053
    CHECK(nlohmann::json::parse(unauth->body)["error"] == "invalid token");

    httplib::Headers headers{{"Authorization", "Bearer " + f.core->token()}};
    auto status = client.Get("/status", headers);
    REQUIRE(status);
    CHECK(status->status == 200);
    const auto body = nlohmann::json::parse(status->body);
    for (const char* key : {"ok", "day", "day_up_bytes", "day_down_bytes", "day_total_bytes",
                            "last_event_id", "subscriber_count", "lease_ttl_s", "heartbeat_interval_s",
                            "sample_interval", "http_host", "http_port", "paths", "config", "last_spike", "uptime_s",
                            "day_wan_up_bytes", "day_wan_down_bytes", "day_lan_up_bytes", "day_lan_down_bytes",
                            "wan_available", "wan_unavailable_reason", "gap_count", "gap_seconds", "collector"}) {
        CHECK(body.contains(key));
    }
    CHECK(body["http_port"] == server.port());
    CHECK(body["collector"]["installed"] == true);
    CHECK(body["collector"]["version"] == "0.1.0");
    CHECK(body["collector"]["protocol_version"] == kPipeProtocolVersion);
    CHECK(body["config"]["sample_interval"] == "5S");
    CHECK(body["config"]["flush_delta_bytes"] == "1MiB");

    auto unknown = client.Get("/nope", headers);
    REQUIRE(unknown);
    CHECK(unknown->status == 404);
    server.stop();
    f.core->close();
}

TEST_CASE("PUT /config aggregates errors and hot-reloads LAN table") {
    Fixture f;
    REQUIRE(f.init());
    auto bad = f.core->put_config(nlohmann::json::parse(
        R"({"config":{"sample_interval":"5X","http_host":"0.0.0.0","unknown_key":1}})"));
    CHECK(bad.status == 400);
    CHECK(bad.body["errors"].size() >= 3);

    auto good = f.core->put_config(nlohmann::json::parse(
        R"({"config":{"sample_interval":"10S","lan_prefixes":["10.0.0.0/8"],"flush_delta_bytes":"2MiB"}})"));
    CHECK(good.status == 200);
    CHECK(good.body["config"]["sample_interval"] == "10S");
    CHECK(f.core->config().sample_interval == 10.0);
    CHECK(f.core->config().flush_delta_bytes == 2ULL * 1024 * 1024);
    CHECK(f.pipe->table_pushes == 2);
    CHECK(f.pipe->last_table.lan_prefixes.size() == 1);
    f.core->close();
}

TEST_CASE("subscribe heartbeat unsubscribe and lease lazy prune") {
    Fixture f;
    REQUIRE(f.init());
    auto sub = f.core->subscribe(nlohmann::json::parse(
        R"({"endpoint":"http://127.0.0.1:9999/notify","token":"secret"})"));
    REQUIRE(sub.status == 200);
    const std::string id = sub.body["id"];
    CHECK(sub.body["lease_ttl_s"] == 180.0);
    CHECK(sub.body["heartbeat_interval_s"] == 60.0);
    CHECK(f.core->status().body["subscriber_count"] == 1);

    f.clock->wall += 100.0;
    CHECK(f.core->heartbeat({{"id", id}}).status == 200);
    f.clock->wall += 100.0;
    CHECK(f.core->status().body["subscriber_count"] == 1);  // 心跳续租
    f.clock->wall += 200.0;
    f.core->prune_leases();
    CHECK(f.core->status().body["subscriber_count"] == 0);

    CHECK(f.core->subscribe(nlohmann::json::parse(
        R"({"endpoint":"ftp://bad","token":"secret"})")).status == 400);
    CHECK(f.core->heartbeat({{"id", "missing"}}).status == 404);
    CHECK(f.core->unsubscribe({{"id", "missing"}}).status == 404);
    f.core->close();
}

TEST_CASE("POST /collector returns 202, runs out of band and verifies exe hash before elevation") {
    Fixture f;
    REQUIRE(f.init());
    auto accepted = f.core->collector_action({{"action", "install"}});
    CHECK(accepted.status == 202);
    CHECK(accepted.body["status"] == "accepted");
    for (int i = 0; i < 50 && f.core->status().body["collector"]["last_action_result"].get<std::string>().empty(); ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    const auto st = f.core->status().body["collector"];
    CHECK(st["last_action"] == "install");
    CHECK(st["last_action_result"] == "succeeded");

    f.collector->hash.clear();
    f.collector->action_ok = false;
    f.collector->action_error.clear();
    CHECK(f.core->collector_action({{"action", "upgrade"}}).status == 202);
    for (int i = 0; i < 50 && f.core->status().body["collector"]["last_action"].get<std::string>() != "upgrade"; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    const auto st2 = f.core->status().body["collector"];
    CHECK(st2["last_action_result"] == "failed");
    CHECK(st2["last_action_error"].get<std::string>().find("哈希") != std::string::npos);
    CHECK(f.core->collector_action({{"action", "bogus"}}).status == 400);
    f.core->close();
}

TEST_CASE("POST /import merges history and tops up current day once") {
    Fixture f;
    REQUIRE(f.init());
    auto res = f.core->import_rows(nlohmann::json::parse(R"({
        "rows":[
            {"date":"2026-12-25","up_bytes":1000,"down_bytes":2000},
            {"date":"2026-12-27","up_bytes":500,"down_bytes":600}
        ]})"));
    CHECK(res.status == 200);
    CHECK(res.body["added_days"] == 2);  // 历史日 + 当日行
    CHECK(res.body["today_topup_applied"] == true);
    CHECK(res.body["today_topup_up"] == 500);
    CHECK(f.core->status().body["day_wan_up_bytes"] == 500);
    CHECK(f.core->status().body["wan_available"] == true);
    CHECK(f.core->state().import_day_topup["2026-12-27"] == true);

    auto again = f.core->import_rows(nlohmann::json::parse(R"({
        "rows":[{"date":"2026-12-27","up_bytes":500,"down_bytes":600}]})"));
    CHECK(again.body["today_topup_applied"] == false);
    CHECK(f.core->status().body["day_wan_up_bytes"] == 500);
    f.core->close();
}

TEST_CASE("autostart writes config and patches endpoint pointer; over-limit command fails fast") {
    Fixture f;
    REQUIRE(f.init());
    f.core->set_http_port(12345);
    CHECK(f.core->autostart({{"action", "uninstall"}}).status == 200);
    CHECK_FALSE(f.core->config().autostart);
    {
        std::ifstream in(f.paths.endpoint_file, std::ios::binary);
        REQUIRE(in.is_open());
        CHECK(nlohmann::json::parse(in)["autostart_registered"] == false);
    }
    CHECK(f.core->autostart({{"action", "install"}}).status == 200);
    CHECK(f.core->config().autostart);
    {
        std::ifstream in2(f.paths.endpoint_file, std::ios::binary);
        REQUIRE(in2.is_open());
        CHECK(nlohmann::json::parse(in2)["autostart_registered"] == true);
    }

    f.registry->command_limit = 10;  // 模拟命令长度超限 fail-fast
    CHECK(f.core->autostart({{"action", "install"}}).status == 500);
    f.core->close();
}

TEST_CASE("sample loop writes TSV/state and emits 6+4+1 notify keys") {
    Fixture f;
    REQUIRE(f.init());
    CHECK(f.core->subscribe(nlohmann::json::parse(
        R"({"endpoint":"http://127.0.0.1:9999/notify","token":"secret"})")).status == 200);
    // 极小阈值确保首个采样即触发事件(catch_up 补发)。
    CHECK(f.core->put_config(nlohmann::json::parse(R"({"config":{"notify_threshold_bytes":"1B"}})")).status == 200);
    f.clock->advance(5.0);
    f.core->sample_once();  // 首帧建立基线
    for (int i = 0; i < 50 && f.pusher->events.empty(); ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    f.pusher->events.clear();
    f.clock->advance(5.0);
    f.nic->counters.counters["eth0"] = {1100, 2200};
    f.pipe->snapshot = gtm::test::make_snapshot("sess-1", 10, 20, 70, 140);
    const auto out = f.core->sample_once();
    CHECK(out.delta_total_up == 100);
    CHECK(out.delta_wan_up == 70);
    CHECK(out.delta_lan_up == 10);
    CHECK(f.core->status().body["day_wan_up_bytes"] == 70);

    for (int i = 0; i < 50 && f.pusher->events.empty(); ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    REQUIRE(f.pusher->events.size() == 1);
    const auto& event = f.pusher->events[0];
    for (const char* key : {"event_id", "day", "up_bytes", "down_bytes", "total_bytes", "ts",
                            "wan_up_bytes", "wan_down_bytes", "lan_up_bytes", "lan_down_bytes", "wan_available"}) {
        CHECK(event.contains(key));
    }
    CHECK(event["total_bytes"] == 300);
    CHECK(event["wan_up_bytes"] == 70);
    CHECK(event["lan_up_bytes"] == 10);
    CHECK(event["wan_available"] == true);

    std::ifstream tsv(f.dir.file("history_traffic.tsv"), std::ios::binary);
    REQUIRE(tsv.is_open());
    std::string text((std::istreambuf_iterator<char>(tsv)), std::istreambuf_iterator<char>());
    CHECK(text.find("# schema=1\n") == 0);
    CHECK(text.find("100\t200\t70\t140\t10\t20\t0\t0\t") != std::string::npos);
    CHECK(std::filesystem::exists(f.dir.file("state.json")));

    CHECK(f.core->shutdown().status == 200);
    CHECK(f.core->stop_requested());
    f.core->close();
}

TEST_CASE("initialize lock failure rejects startup without flushing or deleting another instance's endpoint") {
    Fixture f;
    REQUIRE_FALSE(static_cast<bool>(atomic_write_text(f.dir.file("state.json"), R"({"schema":1,"day":"2026-12-20"})")));
    REQUIRE_FALSE(static_cast<bool>(atomic_write_text(f.dir.file("history_traffic.tsv"),
                                                      "# schema=1\n" + std::string(kDaySeriesHeader) +
                                                          "\n2026-12-20\t11\t22\t-\t-\t-\t-\t0\t0\t\n")));
    REQUIRE_FALSE(static_cast<bool>(atomic_write_text(f.paths.endpoint_file, R"({"pid":12345})")));
    f.lock->ok = false;
    std::string error;
    CHECK_FALSE(f.core->initialize(error));
    CHECK(error.find("locked by another instance") != std::string::npos);
    CHECK(f.lock->acquires == 1);
    CHECK(f.lock->releases == 0);
    f.core->close();  // 析构也会调用 close: 不得删运行中实例的指针, 不得覆写磁盘
    CHECK(f.lock->releases == 0);
    std::ifstream in(f.paths.endpoint_file, std::ios::binary);
    REQUIRE(in.is_open());
    CHECK(nlohmann::json::parse(in)["pid"] == 12345);
    std::ifstream state(f.dir.file("state.json"), std::ios::binary);
    CHECK(std::string((std::istreambuf_iterator<char>(state)), std::istreambuf_iterator<char>()).find("2026-12-20") !=
          std::string::npos);
    std::ifstream tsv(f.dir.file("history_traffic.tsv"), std::ios::binary);
    CHECK(std::string((std::istreambuf_iterator<char>(tsv)), std::istreambuf_iterator<char>()).find("11\t22") !=
          std::string::npos);
}

TEST_CASE("initialize rejects malformed config.json and high schema TSV without overwriting state") {
    {
        Fixture f;
        REQUIRE_FALSE(static_cast<bool>(
            atomic_write_text(f.dir.file("config.json"), "{not-json")));
        std::string error;
        CHECK_FALSE(f.core->initialize(error));
        CHECK(error.find("config.json 解析失败") != std::string::npos);
        CHECK(f.lock->releases == 1);
        CHECK_FALSE(std::filesystem::exists(f.paths.endpoint_file));
        f.core->close();
    }
    {
        Fixture f;
        REQUIRE_FALSE(static_cast<bool>(
            atomic_write_text(f.dir.file("config.json"), R"({"unknown_key":1})")));
        std::string error;
        CHECK_FALSE(f.core->initialize(error));
        CHECK(error.find("config.json 校验失败") != std::string::npos);
        CHECK(f.lock->releases == 1);
        f.core->close();
    }
    {
        Fixture f;
        REQUIRE_FALSE(static_cast<bool>(atomic_write_text(f.dir.file("state.json"),
                                                          R"({"schema":1,"day":"2026-12-20"})")));
        REQUIRE_FALSE(static_cast<bool>(atomic_write_text(f.dir.file("history_traffic.tsv"),
                                                          "# schema=9\n" + std::string(kDaySeriesHeader) + "\n")));
        std::string error;
        CHECK_FALSE(f.core->initialize(error));
        CHECK(error.find("模式版本") != std::string::npos);
        CHECK(f.lock->releases == 1);
        CHECK_FALSE(std::filesystem::exists(f.paths.endpoint_file));
        std::ifstream state(f.dir.file("state.json"), std::ios::binary);
        CHECK(std::string((std::istreambuf_iterator<char>(state)), std::istreambuf_iterator<char>()).find("2026-12-20") !=
              std::string::npos);
        f.core->close();
    }
}

TEST_CASE("initialize reuses monitor.token on restart and records autostart registration failure") {
    Fixture f;
    REQUIRE(f.init());
    const std::string first_token = f.core->token();
    std::ifstream token_file(f.dir.file("monitor.token"), std::ios::binary);
    std::string persisted((std::istreambuf_iterator<char>(token_file)), std::istreambuf_iterator<char>());
    CHECK(persisted.find(first_token) == 0);
    f.core->close();

    f.lock->releases = 0;
    f.core = std::make_unique<OrchestratorCore>(f.paths, f.deps);
    REQUIRE(f.init());
    CHECK(f.core->token() == first_token);
    f.core->close();

    // 自启注册失败不阻断启动, 但必须在 endpoint.autostart_error 留痕。
    Fixture failing;
    failing.registry->write_fail = true;
    failing.registry->write_error = L"access denied";
    REQUIRE(failing.init());
    std::ifstream in(failing.paths.endpoint_file, std::ios::binary);
    REQUIRE(in.is_open());
    const auto ep = nlohmann::json::parse(in);
    CHECK(ep["autostart_registered"] == false);
    CHECK(ep["autostart_error"].get<std::string>().find("access denied") != std::string::npos);
    failing.core->close();
}

TEST_CASE("initialize removes HKCU Run when autostart=false and respects --autostart intent") {
    {
        Fixture f;
        REQUIRE_FALSE(static_cast<bool>(atomic_write_text(f.dir.file("config.json"), R"({"autostart":false})")));
        f.registry->command = L"stale command";
        REQUIRE(f.init());
        CHECK(f.registry->command.empty());
        CHECK(f.core->config().autostart == false);
        std::ifstream in(f.paths.endpoint_file, std::ios::binary);
        CHECK(nlohmann::json::parse(in)["autostart_registered"] == false);
        f.core->close();
    }
    {
        Fixture f;
        f.deps.autostart_intent = false;  // 自启项自身 run --data-dir 不带 --autostart
        f.core = std::make_unique<OrchestratorCore>(f.paths, f.deps);
        REQUIRE(f.init());
        CHECK(f.registry->command.empty());
        std::ifstream in(f.paths.endpoint_file, std::ios::binary);
        CHECK(nlohmann::json::parse(in)["autostart_registered"] == false);
        f.core->close();
    }
}

TEST_CASE("PUT /config hot-reloads on_link_as_lan and min prefix thresholds into pipe payload") {
    Fixture f;
    REQUIRE(f.init());
    CHECK(f.pipe->last_table.on_link_as_lan == true);
    CHECK(f.pipe->last_table.on_link_min_prefix_v4 == 8);
    CHECK(f.pipe->last_table.on_link_min_prefix_v6 == 16);
    CHECK(f.pipe->last_table.has_on_link_prefixes);
    CHECK(f.pipe->last_table.on_link_prefixes.size() == 1);

    auto res = f.core->put_config(nlohmann::json::parse(R"({"config":{
        "on_link_as_lan":false,"on_link_min_prefix_v4":24,"on_link_min_prefix_v6":64}})"));
    CHECK(res.status == 200);
    CHECK(f.pipe->last_table.on_link_as_lan == false);
    CHECK(f.pipe->last_table.on_link_min_prefix_v4 == 24);
    CHECK(f.pipe->last_table.on_link_min_prefix_v6 == 64);
    CHECK(f.pipe->last_table.has_on_link_prefixes);
    CHECK(f.pipe->last_table.on_link_prefixes.empty());  // on_link_as_lan=false 后不再下发直连前缀
    f.core->close();
}

TEST_CASE("control actions reject 400 malformed payloads") {
    Fixture f;
    REQUIRE(f.init());
    CHECK(f.core->put_config(nlohmann::json::object()).status == 400);
    CHECK(f.core->put_config({{"config", 123}}).status == 400);
    CHECK(f.core->subscribe(nlohmann::json::parse(
        R"({"endpoint":"http://127.0.0.1:9999/notify","token":""})")).status == 400);
    CHECK(f.core->subscribe(nlohmann::json::parse(
        R"({"endpoint":"http://127.0.0.1:abc/notify","token":"t"})")).status == 400);
    CHECK(f.core->heartbeat({{"id", ""}}).status == 400);
    CHECK(f.core->unsubscribe({{"id", ""}}).status == 400);
    CHECK(f.core->autostart({{"action", "bogus"}}).status == 400);
    CHECK(f.core->import_rows(nlohmann::json::object()).status == 400);
    CHECK(f.core->import_rows({{"rows", "not-array"}}).status == 400);
    CHECK(f.core->import_rows(nlohmann::json::parse(
        R"({"rows":[{"date":"2026-12-27","up_bytes":-1,"down_bytes":2}]})")).status == 400);
    CHECK(f.core->import_rows(nlohmann::json::parse(
        R"({"rows":[{"date":"2026-12-27","up_bytes":"1","down_bytes":2}]})")).status == 400);
    f.core->close();
}

TEST_CASE("HTTP control plane covers all routes, Bearer, malformed JSON, 413, bind failure and lease pruning") {
    Fixture f;
    REQUIRE(f.init());
    REQUIRE(f.core->put_config(nlohmann::json::parse(R"({"config":{"lease_ttl_s":"1S"}})")).status == 200);
    ControlServer server(*f.core, f.core->token(), "127.0.0.1", 0);
    std::string error;
    REQUIRE(server.start(error));
    f.core->set_http_port(server.port());
    httplib::Client client("127.0.0.1", server.port());
    const httplib::Headers headers{{"Authorization", "Bearer " + f.core->token()}};

    // 固定端口绑定失败 fail-fast
    ControlServer conflict(*f.core, f.core->token(), "127.0.0.1", server.port());
    CHECK_FALSE(conflict.start(error));
    CHECK(error.find("绑定失败") != std::string::npos);

    const auto http_status = [](const httplib::Result& result) { return result ? result->status : -1; };

    CHECK(http_status(client.Get("/status")) == 401);
    CHECK(http_status(client.Post("/config", "{}", "application/json")) == 401);

    // 全部路由逐一验证 Bearer 与响应码
    CHECK(http_status(client.Get("/status", headers)) == 200);
    CHECK(http_status(client.Put("/config", headers,
                                 R"({"config":{"sample_interval":"10S","lease_ttl_s":"1S"}})",
                                 "application/json")) == 200);
    CHECK(http_status(client.Post("/collector", headers, R"({"action":"install"})", "application/json")) == 202);
    CHECK(http_status(client.Post("/import", headers,
                      R"({"rows":[{"date":"2026-12-25","up_bytes":10,"down_bytes":20}]})", "application/json")) == 200);
    const auto sub = client.Post("/subscribe", headers,
                                 R"({"endpoint":"http://127.0.0.1:9999/notify","token":"t"})", "application/json");
    REQUIRE(sub);
    CHECK(sub->status == 200);
    const std::string id = nlohmann::json::parse(sub->body)["id"];
    CHECK(http_status(client.Post("/heartbeat", headers, R"({"id":")" + id + R"("})", "application/json")) == 200);
    CHECK(http_status(client.Post("/unsubscribe", headers, R"({"id":")" + id + R"("})", "application/json")) == 200);
    CHECK(http_status(client.Post("/autostart", headers, R"({"action":"uninstall"})", "application/json")) == 200);
    CHECK(http_status(client.Post("/autostart", headers, R"({"action":"install"})", "application/json")) == 200);
    CHECK(http_status(client.Post("/shutdown", headers, "{}", "application/json")) == 200);

    // 畸形/空 JSON 一律 400
    for (const std::string& body : {std::string("{"), std::string("")}) {
        CHECK(http_status(client.Put("/config", headers, body, "application/json")) == 400);
        CHECK(http_status(client.Post("/collector", headers, body, "application/json")) == 400);
        CHECK(http_status(client.Post("/import", headers, body, "application/json")) == 400);
        CHECK(http_status(client.Post("/subscribe", headers, body, "application/json")) == 400);
        CHECK(http_status(client.Post("/heartbeat", headers, body, "application/json")) == 400);
        CHECK(http_status(client.Post("/unsubscribe", headers, body, "application/json")) == 400);
        CHECK(http_status(client.Post("/autostart", headers, body, "application/json")) == 400);
    }

    // >1MiB 请求体 413
    const std::string huge = "{\"x\":\"" + std::string(1024 * 1024 + 32, 'a') + "\"}";
    CHECK(http_status(client.Post("/subscribe", headers, huge, "application/json")) == 413);

    // 鉴权成功后自动 prune_leases
    const auto fresh = client.Post("/subscribe", headers,
                                   R"({"endpoint":"http://127.0.0.1:9999/notify","token":"t"})", "application/json");
    REQUIRE(fresh);
    CHECK(nlohmann::json::parse(fresh->body)["lease_ttl_s"] == 1.0);
    f.clock->wall += 10.0;
    const auto status = client.Get("/status", headers);
    REQUIRE(status);
    CHECK(nlohmann::json::parse(status->body)["subscriber_count"] == 0);

    server.stop();
    f.core->close();
}

TEST_CASE("F36 autostart command quotes spaces, quotes and trailing backslashes and rejects over-limit length") {
    {
        Fixture f;
        const std::filesystem::path spaced = f.dir.path / "with space";
        REQUIRE(std::filesystem::create_directories(spaced));
        f.paths.exe_path = L"C:\\Program Files\\GTM \"Pro\"\\bin\\app\\";
        f.paths.data_dir = spaced.wstring() + L"\\";
        f.core = std::make_unique<OrchestratorCore>(f.paths, f.deps);
        REQUIRE(f.init());
        const std::wstring expected_command =
            L"\"C:\\Program Files\\GTM \\\"Pro\\\"\\bin\\app\\\\\" run --data-dir \"" +
            f.paths.data_dir + L"\\\"";
        CHECK(f.registry->command == expected_command);
        f.core->close();
    }
    {
        Fixture f;
        f.paths.exe_path = L"C:\\" + std::wstring(kAutostartCommandMax + 20, L'x');
        f.core = std::make_unique<OrchestratorCore>(f.paths, f.deps);
        REQUIRE(f.init());  // 超长自启命令不阻断启动, 但拒绝写注册表并记 WARN
        CHECK(f.registry->command.empty());
        CHECK(std::any_of(f.logger->lines.begin(), f.logger->lines.end(), [](const std::string& line) {
            return line.find("自启命令超过") != std::string::npos;
        }));
        const auto rejected = f.core->autostart({{"action", "install"}});
        CHECK(rejected.status == 500);
        CHECK(rejected.body["error"].get<std::string>().find("字符上限") != std::string::npos);
        CHECK(f.registry->command.empty());
        f.core->close();
    }
}

TEST_CASE("F37 initialize rejects short or non-URL-safe monitor.token and writes protected DACL") {
    for (const std::string& bad : {std::string("short"), std::string(42, 'A'),
                                   std::string(43, '+'), std::string(43, 'A') + "="}) {
        Fixture f;
        REQUIRE_FALSE(static_cast<bool>(atomic_write_text(f.dir.file("monitor.token"), bad + "\n")));
        std::string error;
        CHECK_FALSE(f.core->initialize(error));
        CHECK(error.find("monitor.token 格式非法") != std::string::npos);
        CHECK(f.lock->releases == 1);
        CHECK_FALSE(std::filesystem::exists(f.paths.endpoint_file));
        f.core->close();
    }
    Fixture f;
    REQUIRE(f.init());
    CHECK(has_private_token_dacl(f.dir.path / "monitor.token"));
    f.core->close();
}

TEST_CASE("F39 PUT /config returns 500 and rolls back config and config.json on write or autostart failure") {
    {
        Fixture f;
        REQUIRE_FALSE(static_cast<bool>(atomic_write_text(
            f.dir.file("config.json"), config_to_json(Config{}).dump(2, ' ', false) + "\n")));
        REQUIRE(f.init());
        const std::filesystem::path config_file = f.dir.path / "config.json";
        const std::string old_config = read_text_file(config_file);
        // config.json 设为只读: 原子替换失败, 内存与磁盘都不得漂移。
        REQUIRE(::SetFileAttributesW(config_file.c_str(), FILE_ATTRIBUTE_READONLY) != FALSE);
        const auto res = f.core->put_config(nlohmann::json::parse(R"({"config":{"sample_interval":"10S"}})"));
        CHECK(res.status == 500);
        CHECK(res.body["error"].get<std::string>().find("配置落盘失败") != std::string::npos);
        CHECK(f.core->config().sample_interval == 5.0);
        CHECK(read_text_file(config_file) == old_config);
        REQUIRE(::SetFileAttributesW(config_file.c_str(), FILE_ATTRIBUTE_NORMAL) != FALSE);
        f.core->close();
    }
    {
        Fixture f;
        REQUIRE_FALSE(static_cast<bool>(atomic_write_text(
            f.dir.file("config.json"), config_to_json(Config{}).dump(2, ' ', false) + "\n")));
        REQUIRE(f.init());
        const std::string old_config = read_text_file(f.dir.path / "config.json");
        const std::wstring old_command = f.registry->command;
        f.registry->write_fail = true;
        f.registry->write_error = L"access denied";
        const auto res = f.core->put_config(nlohmann::json::parse(R"({"config":{"sample_interval":"10S"}})"));
        CHECK(res.status == 500);
        CHECK(res.body["error"].get<std::string>().find("自启状态同步失败") != std::string::npos);
        CHECK(res.body["error"].get<std::string>().find("access denied") != std::string::npos);
        CHECK(f.core->config().sample_interval == 5.0);
        CHECK(read_text_file(f.dir.path / "config.json") == old_config);
        CHECK(f.registry->command == old_command);
        f.core->close();
    }
}
