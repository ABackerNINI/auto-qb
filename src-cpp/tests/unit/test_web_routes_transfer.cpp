#include "test_framework.hpp"

#include <atomic>
#include <chrono>
#include <filesystem>
#include <functional>
#include <memory>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "app.hpp"
#include "web_routes.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/types.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/transfer/module.hpp"
#include "auto_qb/webui/module.hpp"
#include "auto_qb/webui/traffic_stream_hub.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"

namespace {

using Json = auto_qb::contracts::WebJson;
using HttpResponse = auto_qb::contracts::HttpResponse;
using namespace auto_qb::transfer;

// ---- Fakes (mirrors test_transfer.cpp, trimmed to the Web route surface) ----

struct FakeTorrentStore final : auto_qb::torrent_store::TorrentStore {
    std::map<auto_qb::contracts::TorrentId, auto_qb::contracts::TorrentRef> values;

    std::shared_ptr<const auto_qb::contracts::Snapshot> snapshot() const override {
        std::vector<auto_qb::contracts::TorrentRef> rows;
        rows.reserve(values.size());
        for (const auto& [id, ref] : values) rows.push_back(ref);
        return std::make_shared<auto_qb::contracts::Snapshot>(std::move(rows));
    }
    auto_qb::contracts::TorrentRef find(const auto_qb::contracts::TorrentId& id) const override {
        const auto it = values.find(id);
        return it == values.end() ? nullptr : it->second;
    }
};

struct FakeSourceQb final : auto_qb::contracts::QbReadPort {
    std::vector<std::uint8_t> bytes{1, 2, 3, 4};
    auto_qb::contracts::SyncResult sync_maindata(std::int64_t, bool) override { return {}; }
    std::string webapi_version() override { return "fake-qb"; }
    std::vector<auto_qb::contracts::TorrentFile> torrents_files(
        const auto_qb::contracts::TorrentId&) override { return {}; }
    std::vector<auto_qb::contracts::TrackerEntry> torrents_trackers(
        const auto_qb::contracts::TorrentId&) override { return {}; }
    std::vector<auto_qb::contracts::Torrent> torrents_info() override { return {}; }
    std::vector<std::uint8_t> export_torrent(
        const auto_qb::contracts::TorrentId&) override { return bytes; }
};

struct FakeWrites final : auto_qb::contracts::WriteActionsPort {
    auto_qb::contracts::WriteReceipt ok(const std::string& action) {
        auto_qb::contracts::WriteReceipt receipt;
        receipt.status = "ok";
        receipt.action = action;
        receipt.detail = "ok";
        return receipt;
    }
    auto_qb::contracts::WriteReceipt add_tags(const std::vector<auto_qb::contracts::TorrentId>&,
        const std::vector<std::string>&, bool) override { return ok("add_tags"); }
    auto_qb::contracts::WriteReceipt remove_tags(const std::vector<auto_qb::contracts::TorrentId>&,
        const std::vector<std::string>&, bool) override { return ok("remove_tags"); }
    auto_qb::contracts::WriteReceipt delete_tags(const std::vector<std::string>&, bool) override {
        return ok("delete_tags");
    }
    auto_qb::contracts::WriteReceipt create_category(const std::string&, bool) override {
        return ok("create_category");
    }
    auto_qb::contracts::WriteReceipt set_category(const std::vector<auto_qb::contracts::TorrentId>&,
        const std::string&, bool) override { return ok("set_category"); }
    auto_qb::contracts::WriteReceipt pause_torrents(const std::vector<auto_qb::contracts::TorrentId>&,
        bool) override { return ok("pause"); }
    auto_qb::contracts::WriteReceipt resume_torrents(const std::vector<auto_qb::contracts::TorrentId>&,
        bool) override { return ok("resume"); }
    auto_qb::contracts::WriteReceipt set_location(const std::vector<auto_qb::contracts::TorrentId>&,
        const std::string&, bool) override { return ok("set_location"); }
    auto_qb::contracts::WriteReceipt delete_torrents(const std::vector<auto_qb::contracts::TorrentId>&,
        bool, bool) override { return ok("delete_torrents"); }
    auto_qb::contracts::WriteReceipt set_download_limit(
        const std::vector<auto_qb::contracts::TorrentId>&, int, bool) override { return ok("limit"); }
    auto_qb::contracts::WriteReceipt set_global_speed_limits(
        const auto_qb::contracts::GlobalSpeedWriteRequest&, bool) override { return ok("global"); }
};

struct FakeStateSlice final : TransferStateSlice {
    TransferState get() const override { return state; }
    void set(const TransferState& value) override { state = value; }
    bool save_fail = false;
    bool save(const TransferState& value, std::string* error) override {
        if (save_fail) {
            if (error) *error = "disk full";
            return false;
        }
        set(value);
        if (error) error->clear();
        return true;
    }
    TransferState state;
};

struct FakeTarget final : TransferDownloaderPort {
    std::string connect_error;
    bool throw_adapter_error = false;
    std::optional<TransferTargetTorrent> found;
    std::vector<TransferAddRequest> requests;
    std::string type() const override { return "qb"; }
    std::vector<std::string> capabilities() const override { return field_keys(); }
    std::string test_connection() override {
        if (throw_adapter_error) throw TransferAdapterError("boom: secret dsn");
        if (!connect_error.empty()) throw std::runtime_error(connect_error);
        return "fake target";
    }
    TransferAddResult add_torrent(const TransferAddRequest& request) override {
        requests.push_back(request);
        return TransferAddResult::added("accepted", "h");
    }
    bool supports_verify() const override { return true; }
    std::optional<TransferTargetTorrent> find_torrent(const std::string& hash) override {
        if (found && found->hash.empty()) found->hash = hash;
        return found;
    }
    bool pause_torrent(const std::string&) override { return true; }
};

auto_qb::contracts::Torrent make_torrent(const std::string& hash, std::int64_t dl_speed) {
    auto_qb::contracts::Torrent torrent;
    torrent.id = hash;
    torrent.hash_v1 = hash;
    torrent.state = "uploading";
    torrent.progress = 1.0;
    torrent.save_path = "C:\\data\\movie";
    torrent.download_speed = dl_speed;
    return torrent;
}

// Recording SSE connection for the traffic stream handler tests.
struct FakeSse final : auto_qb::contracts::WebSseConnection {
    std::vector<std::pair<std::string, std::string>> events;
    std::vector<std::string> comments;
    std::vector<bool> wait_results;
    std::size_t wait_calls = 0;
    bool closed = false;

    bool write_event(const std::string& event, const std::string& data) override {
        events.emplace_back(event, data);
        return true;
    }
    bool write_comment(const std::string& comment) override {
        comments.push_back(comment);
        return true;
    }
    bool wait_for_event(double) override {
        if (wait_calls < wait_results.size()) return wait_results[wait_calls++];
        closed = true;
        return false;
    }
    bool closing() const override { return closed; }
};

// Recording SSE connection with a hook fired on the first wait_for_event call,
// so a hub frame can be published after the handler has subscribed.
struct HookedSse final : auto_qb::contracts::WebSseConnection {
    std::vector<std::pair<std::string, std::string>> events;
    std::vector<std::string> comments;
    std::vector<bool> wait_results;
    std::size_t wait_calls = 0;
    std::size_t write_count = 0;
    bool closed = false;
    std::function<void()> on_first_wait;
    // When > 0, write_event throws std::runtime_error after this many accepted
    // writes (to exercise the handler's catch(...) disconnect path).
    int throw_after_writes = 0;

    bool write_event(const std::string& event, const std::string& data) override {
        ++write_count;
        if (throw_after_writes > 0 && write_count > throw_after_writes) {
            throw std::runtime_error("boom");
        }
        events.emplace_back(event, data);
        return true;
    }
    bool write_comment(const std::string& comment) override {
        comments.push_back(comment);
        return true;
    }
    bool wait_for_event(double) override {
        if (wait_calls == 0 && on_first_wait) on_first_wait();
        if (wait_calls < wait_results.size()) return wait_results[wait_calls++];
        closed = true;
        return false;
    }
    bool closing() const override { return closed; }
};

struct Fixture {
    auto_qb::test::ScopedTempDir temp{"auto-qb-web-routes-transfer"};
    std::shared_ptr<auto_qb::contracts::ConfigView> cfg;
    auto_qb::webui::WebuiModule web;
    auto_qb::app::WebCommandProcessor proc;
    std::unique_ptr<FakeTorrentStore> store;
    std::unique_ptr<FakeSourceQb> source_qb;
    std::unique_ptr<FakeWrites> writes;
    std::unique_ptr<FakeStateSlice> state_slice;
    std::shared_ptr<FakeTarget> target_holder;
    bool factory_return_null = false;
    std::unique_ptr<TransferModule> transfer;
    auto_qb::app::WebRouteDeps deps;
    auto_qb::app::WebRouteDispatcher disp;

    Fixture()
        : cfg(make_cfg()),
          web(web_cfg(), read_model(), nullptr, web_opts(temp.string()),
              [](const std::string& h, int p) {
                  return std::make_unique<auto_qb::platform::HttpServer>(h, p);
              }),
          proc(cfg, nullptr, &web, (temp / "config.yml").string(), temp.string()),
          store(std::make_unique<FakeTorrentStore>()),
          source_qb(std::make_unique<FakeSourceQb>()),
          writes(std::make_unique<FakeWrites>()),
          state_slice(std::make_unique<FakeStateSlice>()),
          target_holder(std::make_shared<FakeTarget>()),
          transfer(build_transfer()),
          deps(build_deps()),
          disp(deps) {
        auto_qb::app::wire_web_extension_routes(proc, disp, deps);
        if (!web.start(false).ok) throw std::runtime_error("WebUI start failed");
        deps.runtime_post = [this] { auto_qb::app::drain_web_commands(web, proc); };
        disp.set_deps(deps);
    }

    static std::shared_ptr<auto_qb::contracts::ConfigView> make_cfg() {
        auto c = std::make_shared<auto_qb::contracts::ConfigView>();
        auto enabled = auto_qb::contracts::TransferTargetView{};
        enabled.name = "dst";
        enabled.enabled = true;
        enabled.type = "qb";
        auto disabled = auto_qb::contracts::TransferTargetView{};
        disabled.name = "off";
        disabled.enabled = false;
        c->web.transfer.targets.push_back(std::move(enabled));
        c->web.transfer.targets.push_back(std::move(disabled));
        return c;
    }
    static auto_qb::contracts::WebConfigView web_cfg() {
        auto_qb::contracts::WebConfigView c;
        c.enabled = true;
        c.host = "127.0.0.1";
        c.port = 0;
        c.skip_local_verify = true;
        return c;
    }
    static std::shared_ptr<auto_qb::webui::StaticWebReadModel> read_model() {
        auto m = std::make_shared<auto_qb::webui::StaticWebReadModel>();
        m->set_state(Json{{"status", Json::object()}});
        return m;
    }
    static auto_qb::webui::WebRuntimeOptions web_opts(const std::string& dir) {
        auto_qb::webui::WebRuntimeOptions o;
        o.static_dir = dir;
        return o;
    }

    std::unique_ptr<TransferModule> build_transfer() {
        auto factory = [this](const TransferTargetView&) -> std::shared_ptr<TransferDownloaderPort> {
            if (factory_return_null) return nullptr;
            return target_holder;
        };
        auto module = std::make_unique<TransferModule>(
            cfg, *store, *source_qb, *writes, std::move(factory));
        module->set_clock([] { return 100.0; });
        module->set_sleeper([](double) {});
        module->set_verify_timing(0.01, 0.01);
        module->set_state_slice(*state_slice);
        return module;
    }

    auto_qb::app::WebRouteDeps build_deps() {
        auto_qb::app::WebRouteDeps d;
        d.web = &web;
        d.processor = &proc;
        d.config = cfg;
        d.transfer = transfer.get();
        d.store = store.get();
        d.backup_dir = temp.string();
        d.live_config = std::make_shared<std::atomic<std::shared_ptr<const auto_qb::contracts::ConfigView>>>(cfg);
        d.monotonic_now = [] {
            return std::chrono::duration<double>(
                std::chrono::steady_clock::now().time_since_epoch()).count();
        };
        d.command_timeout = std::chrono::milliseconds(2000);
        return d;
    }

    HttpResponse send(const std::string& method, const std::string& path,
                     const std::string& body = "") {
        auto_qb::contracts::HttpRequest r;
        r.method = method;
        r.path = path;
        r.body = body;
        return disp.handle(r);
    }
    // Rebuild the transfer module after a fake flag is toggled, and re-point
    // the route deps at the fresh instance.
    void rebuild_transfer() {
        transfer = build_transfer();
        deps.transfer = transfer.get();
    }
    static Json body(const HttpResponse& r) { return Json::parse(r.body); }
};

}  // namespace

void test_transfer_test_validation() {
    Fixture f;
    // test: missing / non-string / empty / unknown target.
    CHECK_EQ(f.send("POST", "/api/transfer/test", "{}").status, 400);
    CHECK_EQ(f.send("POST", "/api/transfer/test", R"({"target_id":123})").status, 400);
    CHECK_EQ(f.send("POST", "/api/transfer/test", R"({"target_id":"  "})").status, 400);
    CHECK_EQ(f.send("POST", "/api/transfer/test", R"({"target_id":"nope"})").status, 400);

    // run: body must be an object, target_id present, hashes a non-empty string array.
    CHECK_EQ(f.send("POST", "/api/transfer/run", "[]").status, 422);
    CHECK_EQ(f.send("POST", "/api/transfer/run", "{bad").status, 400);
    CHECK_EQ(f.send("POST", "/api/transfer/run", "{}").status, 400);
    CHECK_EQ(f.send("POST", "/api/transfer/run", R"({"target_id":"dst"})").status, 400);
    CHECK_EQ(f.send("POST", "/api/transfer/run", R"({"target_id":"dst","hashes":"h"})").status, 400);
    CHECK_EQ(f.send("POST", "/api/transfer/run", R"({"target_id":"dst","hashes":[]})").status, 400);
    CHECK_EQ(f.send("POST", "/api/transfer/run",
                    R"({"target_id":"dst","hashes":[123]})").status, 400);
    // F7: keep_source present but non-boolean -> 400 invalid_payload.
    CHECK_EQ(f.send("POST", "/api/transfer/run",
                    R"({"target_id":"dst","hashes":["h"],"keep_source":"yes"})").status, 400);
    CHECK_EQ(f.body(f.send("POST", "/api/transfer/run",
                    R"({"target_id":"dst","hashes":["h"],"keep_source":[1]})")).value("code",
                    std::string()), std::string("invalid_payload"));
    // Unknown target and disabled target both rejected by the route layer.
    CHECK_EQ(f.send("POST", "/api/transfer/run",
                    R"({"target_id":"nope","hashes":["h"]})").status, 400);
    CHECK_EQ(f.send("POST", "/api/transfer/run",
                    R"({"target_id":"off","hashes":["h"]})").status, 400);
}

void test_transfer_test_probe() {
    Fixture f;
    const auto r = f.send("POST", "/api/transfer/test", R"({"target_id":"dst"})");
    CHECK_EQ(r.status, 200);
    const auto j = f.body(r);
    CHECK_EQ(j.value("ok", false), true);
    CHECK_EQ(j.value("info", std::string()), std::string("fake target"));
    CHECK_EQ(j.value("target", std::string()), std::string("dst"));

    // A failing probe degrades to an honest 400 rather than a fabricated 200.
    f.target_holder->connect_error = "auth failed";
    const auto bad = f.send("POST", "/api/transfer/test", R"({"target_id":"dst"})");
    CHECK_EQ(bad.status, 400);
    CHECK_EQ(f.body(bad).value("ok", false), false);
}

void test_transfer_test_allows_disabled_target() {
    // F8: the test probe only requires the target to exist; a disabled target
    // is still probed and released (require_enabled=false mirrors Python).
    Fixture f;
    const auto r = f.send("POST", "/api/transfer/test", R"({"target_id":"off"})");
    CHECK_EQ(r.status, 200);
    const auto j = f.body(r);
    CHECK_EQ(j.value("ok", false), true);
    CHECK_EQ(j.value("info", std::string()), std::string("fake target"));
    CHECK_EQ(j.value("target", std::string()), std::string("off"));
}

void test_transfer_probe_adapter_create_failure() {
    // F9a: factory returns no adapter -> normalized 400, no internal detail.
    Fixture f;
    f.factory_return_null = true;
    f.rebuild_transfer();
    const auto r = f.send("POST", "/api/transfer/test", R"({"target_id":"dst"})");
    CHECK_EQ(r.status, 400);
    const auto j = f.body(r);
    CHECK_EQ(j.value("ok", false), false);
    const auto detail = j.value("detail", std::string());
    CHECK(detail.find("secret") == std::string::npos);
    CHECK(detail.find("nullptr") == std::string::npos);
}

void test_transfer_probe_adapter_error_normalized() {
    // F9b: adapter throws TransferAdapterError -> raw message stays off the
    // HTTP body; the response carries a normalized reason.
    Fixture f;
    f.target_holder->throw_adapter_error = true;
    const auto r = f.send("POST", "/api/transfer/test", R"({"target_id":"dst"})");
    CHECK_EQ(r.status, 400);
    const auto j = f.body(r);
    CHECK_EQ(j.value("ok", false), false);
    const auto detail = j.value("detail", std::string());
    CHECK(detail.find("boom") == std::string::npos);
    CHECK(detail.find("dsn") == std::string::npos);
}

void test_transfer_run_batch_error_502() {
    // F6: state slice save fails -> batch status "error" maps to 502.
    Fixture f;
    f.store->values["h"] = std::make_shared<const auto_qb::contracts::Torrent>(
        make_torrent("h", 128));
    f.target_holder->found = TransferTargetTorrent{"h", "uploading"};
    f.state_slice->save_fail = true;
    const auto r = f.send("POST", "/api/transfer/run",
                          R"({"target_id":"dst","hashes":["h"],"keep_source":false})");
    CHECK_EQ(r.status, 502);
    CHECK_EQ(f.body(r).value("code", std::string()), std::string("transfer_batch_failed"));
}

void test_transfer_run_failure_reason_normalized() {
    // F13: a connect failure whose adapter message carries a secret must not
    // leak that text into the HTTP result; the reason is a normalized category.
    Fixture f;
    f.store->values["h"] = std::make_shared<const auto_qb::contracts::Torrent>(
        make_torrent("h", 128));
    f.target_holder->connect_error = "boom: secret dsn";
    const auto r = f.send("POST", "/api/transfer/run",
                          R"({"target_id":"dst","hashes":["h"],"keep_source":false})");
    CHECK_EQ(r.status, 200);
    const auto j = f.body(r);
    CHECK_EQ(j.at("summary").value("failed", 0), 1);
    CHECK(r.body.find("boom") == std::string::npos);
    CHECK(r.body.find("secret") == std::string::npos);
    const auto result0 = j.at("results")[0];
    CHECK_EQ(result0.value("status", std::string()), std::string("failed"));
    CHECK_EQ(result0.value("reason", std::string()),
             std::string("目标连接失败, 请检查目标地址"));
}

void test_transfer_run_success() {
    Fixture f;
    f.store->values["h"] = std::make_shared<const auto_qb::contracts::Torrent>(
        make_torrent("h", 128));
    f.target_holder->found = TransferTargetTorrent{"h", "uploading"};

    const auto r = f.send("POST", "/api/transfer/run",
                          R"({"target_id":"dst","hashes":[" h "],"keep_source":false})");
    CHECK_EQ(r.status, 200);
    const auto j = f.body(r);
    CHECK_EQ(j.value("ok", false), true);
    CHECK_EQ(j.value("status", std::string()), std::string("ok"));
    CHECK_EQ(j.at("summary").value("success", 0), 1);
    CHECK_EQ(j.at("results").size(), static_cast<std::size_t>(1));
    CHECK_EQ(j.at("results")[0].value("hash", std::string()), std::string("h"));
}

void test_transfer_command_whitelist() {
    Fixture f;
    auto make = [](const std::string& type, Json payload) {
        auto_qb::contracts::WebCommand c;
        c.type = type;
        c.payload = std::move(payload);
        return c;
    };
    for (const auto& name : auto_qb::app::transfer_command_names()) {
        CHECK(auto_qb::app::transfer_command_names().count(name) == 1);
        CHECK(f.proc.process(make(name, Json::object())).error_code != "unsupported_command");
    }
    const auto evil = f.proc.process(make("transfer_evil", Json::object()));
    CHECK_EQ(evil.http_status, 400);
    CHECK_EQ(evil.error_code, std::string("unsupported_command"));
}

void test_transfer_unavailable_degrades() {
    Fixture f;
    f.deps.transfer = nullptr;
    f.disp.set_deps(f.deps);
    const auto r = f.send("POST", "/api/transfer/test", R"({"target_id":"dst"})");
    CHECK_EQ(r.status, 501);
    CHECK_EQ(f.body(r).value("code", std::string()), std::string("transfer_unavailable"));
}

void test_sse_scope_guard() {
    Fixture f;
    auto guard = auto_qb::app::make_traffic_stream_scope_guard(f.deps);

    auto request = [](const std::string& scope) {
        auto_qb::contracts::HttpRequest r;
        r.method = "GET";
        r.path = "/api/traffic/qb/stream";
        r.query["scope"] = scope;
        return r;
    };

    // global is always valid.
    CHECK(!guard(request("global")).has_value());
    // Valid 40-hex torrent hash.
    CHECK(!guard(request("torrent:" + std::string(40, 'a'))).has_value());
    // Bad hash shape -> 400.
    const auto bad_hash = guard(request("torrent:zz"));
    CHECK(bad_hash.has_value() && bad_hash->status == 400);
    // Valid 32-hex group key cannot be resolved in the web layer -> 404.
    const auto group = guard(request("group:" + std::string(32, 'b')));
    CHECK(group.has_value() && group->status == 404);
    // Unknown shape -> 400.
    const auto garbage = guard(request("nope"));
    CHECK(garbage.has_value() && garbage->status == 400);
}

void test_sse_handler_frames() {
    Fixture f;
    f.store->values["h"] = std::make_shared<const auto_qb::contracts::Torrent>(
        make_torrent("h", 128));
    auto handler = auto_qb::app::make_traffic_stream_sse_handler(f.deps);

    auto request = [](const std::string& scope) {
        auto_qb::contracts::HttpRequest r;
        r.method = "GET";
        r.path = "/api/traffic/qb/stream";
        r.query["scope"] = scope;
        return r;
    };

    // First tick yields a real traffic point; second wait reports disconnect.
    {
        FakeSse stream;
        stream.wait_results = {true, false};
        handler(request("global"), stream);
        CHECK_EQ(stream.events.size(), static_cast<std::size_t>(2));
        CHECK_EQ(stream.events[0].first, std::string("hello"));
        const Json hello = Json::parse(stream.events[0].second);
        CHECK_EQ(hello.value("ok", false), true);
        CHECK_EQ(hello.value("scope", std::string()), std::string("global"));
        CHECK_EQ(stream.events[1].first, std::string("traffic"));
        const Json traffic = Json::parse(stream.events[1].second);
        CHECK_EQ(traffic.value("seq", 0LL), 1);
        CHECK_EQ(traffic.value("scope", std::string()), std::string("global"));
        const Json point = traffic.at("points")[0];
        CHECK_EQ(point.value("dl", 0LL), 128);
        CHECK(point.at("up").is_null());
    }

    // A scope that matches no torrent emits a keepalive comment instead of a
    // fabricated data point.
    {
        FakeSse stream;
        stream.wait_results = {true, false};
        handler(request("torrent:" + std::string(40, 'c')), stream);
        CHECK_EQ(stream.events.size(), static_cast<std::size_t>(1));
        CHECK_EQ(stream.events[0].first, std::string("hello"));
        CHECK_EQ(stream.comments.size(), static_cast<std::size_t>(1));
        CHECK_EQ(stream.comments[0], std::string("keepalive"));
    }
}

// F3: the SSE handler must read the deps at request time, not capture an empty
// copy.  Reproduce the production ordering: construct the handler against an
// empty deps, populate the store afterwards, then expect a real traffic frame.
void test_sse_handler_reads_deps_after_construction() {
    Fixture f;
    f.store->values["h"] = std::make_shared<const auto_qb::contracts::Torrent>(
        make_torrent("h", 128));

    auto_qb::app::WebRouteDeps empty;
    auto handler = auto_qb::app::make_traffic_stream_sse_handler(empty);
    empty.store = f.store.get();  // populate after construction

    auto_qb::contracts::HttpRequest req;
    req.method = "GET";
    req.path = "/api/traffic/qb/stream";
    req.query["scope"] = "global";

    FakeSse stream;
    stream.wait_results = {true, false};
    handler(req, stream);
    CHECK_EQ(stream.events.size(), static_cast<std::size_t>(2));
    CHECK_EQ(stream.events[1].first, std::string("traffic"));
    const Json traffic = Json::parse(stream.events[1].second);
    const Json point = traffic.at("points")[0];
    CHECK_EQ(point.value("dl", 0LL), 128);
}

// Round3 E1: the SSE handler subscribes the real hub for the connection
// lifetime; hub frames reach the per-connection queue, and unsubscribe clears
// the registry when the handler returns. Two connections to the same scope
// each keep their own full copy (no stealing between queues).
void test_sse_handler_hub_fanout_and_cleanup() {
    Fixture f;
    auto hub = f.web.traffic_hub();
    CHECK(hub != nullptr);

    auto make_request = [](const std::string& scope) {
        auto_qb::contracts::HttpRequest r;
        r.method = "GET";
        r.path = "/api/traffic/qb/stream";
        r.query["scope"] = scope;
        return r;
    };

    // One connection: the hub frame travels through the real handler queue.
    {
        HookedSse stream;
        stream.wait_results = {true, false};
        stream.on_first_wait = [&] {
            Json point = Json::object({{"t", 1.0}, {"dl", 2000}, {"up", 1000}});
            hub->publish(Json::object({{"global", Json::array({point})}}));
        };
        auto handler = auto_qb::app::make_traffic_stream_sse_handler(f.deps);
        handler(make_request("global"), stream);

        CHECK_EQ(stream.events.size(), std::size_t(2));
        CHECK_EQ(stream.events[1].first, std::string("traffic"));
        const Json traffic = Json::parse(stream.events[1].second);
        CHECK_EQ(traffic.at("scope").get<std::string>(), std::string("global"));
        CHECK(traffic.contains("seq"));
        const Json point = traffic.at("points")[0];
        CHECK_EQ(point.at("dl").get<int>(), 2000);
        CHECK_EQ(point.at("up").get<int>(), 1000);

        CHECK_EQ(hub->scope_subs("global"), std::size_t(0));
        CHECK_EQ(hub->total_subs(), std::size_t(0));
    }

    // Two connections to the same scope: each queue receives its own copy.
    {
        HookedSse a, b;
        a.wait_results = {true, false};
        b.wait_results = {true, false};
        auto publish = [&] {
            Json point = Json::object({{"t", 1.0}, {"dl", 2000}, {"up", 1000}});
            hub->publish(Json::object({{"global", Json::array({point})}}));
        };
        a.on_first_wait = publish;
        b.on_first_wait = publish;
        auto handler = auto_qb::app::make_traffic_stream_sse_handler(f.deps);
        std::thread ta([&] { handler(make_request("global"), a); });
        std::thread tb([&] { handler(make_request("global"), b); });
        ta.join();
        tb.join();

        CHECK_EQ(a.events.size(), std::size_t(2));
        CHECK_EQ(b.events.size(), std::size_t(2));
        CHECK_EQ(a.events[1].first, std::string("traffic"));
        CHECK_EQ(b.events[1].first, std::string("traffic"));
        CHECK_EQ(Json::parse(a.events[1].second).at("scope").get<std::string>(),
                 std::string("global"));
        CHECK_EQ(Json::parse(b.events[1].second).at("scope").get<std::string>(),
                 std::string("global"));

        CHECK_EQ(hub->scope_subs("global"), std::size_t(0));
        CHECK_EQ(hub->total_subs(), std::size_t(0));
    }
}

// Round3 E1 r2: a write_event failure mid-stream is swallowed by the handler's
// catch(...); the exception must not propagate to the route layer, and the
// subscription is still released on return.
void test_sse_handler_write_error_is_swallowed() {
    Fixture f;
    auto hub = f.web.traffic_hub();
    CHECK(hub != nullptr);

    auto_qb::contracts::HttpRequest req;
    req.method = "GET";
    req.path = "/api/traffic/qb/stream";
    req.query["scope"] = "global";

    HookedSse stream;
    stream.wait_results = {true, false};
    stream.throw_after_writes = 1;  // hello accepted; traffic write throws.
    stream.on_first_wait = [&] {
        Json point = Json::object({{"t", 1.0}, {"dl", 2000}, {"up", 100}});
        hub->publish(Json::object({{"global", Json::array({point})}}));
    };

    auto handler = auto_qb::app::make_traffic_stream_sse_handler(f.deps);
    // Must return without rethrowing the runtime_error.
    handler(req, stream);

    CHECK_EQ(hub->scope_subs("global"), std::size_t(0));
    CHECK_EQ(hub->total_subs(), std::size_t(0));
}

int main() {
    test_transfer_test_validation();
    test_transfer_test_probe();
    test_transfer_test_allows_disabled_target();
    test_transfer_probe_adapter_create_failure();
    test_transfer_probe_adapter_error_normalized();
    test_transfer_run_batch_error_502();
    test_transfer_run_failure_reason_normalized();
    test_transfer_run_success();
    test_transfer_command_whitelist();
    test_transfer_unavailable_degrades();
    test_sse_scope_guard();
    test_sse_handler_frames();
    test_sse_handler_reads_deps_after_construction();
    test_sse_handler_hub_fanout_and_cleanup();
    test_sse_handler_write_error_is_swallowed();
    return auto_qb::test::finish("web_routes_transfer");
}
