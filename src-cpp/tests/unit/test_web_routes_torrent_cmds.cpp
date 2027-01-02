#include "test_framework.hpp"
#include <httplib.h>
#include <atomic>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <vector>
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/grouping/module.hpp"
#include "auto_qb/ops/module.hpp"
#include "auto_qb/platform/http_client.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/webui/module.hpp"
#include "auto_qb/write_actions/write_actions.hpp"
#include "web_routes.hpp"

namespace {
using Json = auto_qb::contracts::WebJson;

// 写动作端口记录桩: 只记删除调用, 不触达 qB; 可注入回执失败。
struct RecordingWrites : auto_qb::contracts::WriteActionsPort {
    struct DeleteCall { std::vector<std::string> hashes; bool delete_files; };
    std::vector<DeleteCall> deletes;
    bool fail = false;
    auto_qb::torrent_store::TorrentStore* store = nullptr;
    auto_qb::contracts::WriteReceipt add_tags(const std::vector<std::string>&, const std::vector<std::string>&, bool) override { return {"ok", "add_tags", ""}; }
    auto_qb::contracts::WriteReceipt remove_tags(const std::vector<std::string>&, const std::vector<std::string>&, bool) override { return {"ok", "remove_tags", ""}; }
    auto_qb::contracts::WriteReceipt delete_tags(const std::vector<std::string>&, bool) override { return {"ok", "delete_tags", ""}; }
    auto_qb::contracts::WriteReceipt create_category(const std::string&, bool) override { return {"ok", "create_category", ""}; }
    auto_qb::contracts::WriteReceipt set_category(const std::vector<std::string>&, const std::string&, bool) override { return {"ok", "set_category", ""}; }
    auto_qb::contracts::WriteReceipt pause_torrents(const std::vector<std::string>&, bool) override { return {"ok", "pause", ""}; }
    auto_qb::contracts::WriteReceipt resume_torrents(const std::vector<std::string>&, bool) override { return {"ok", "resume", ""}; }
    auto_qb::contracts::WriteReceipt set_location(const std::vector<std::string>&, const std::string&, bool) override { return {"ok", "set_location", ""}; }
    auto_qb::contracts::WriteReceipt delete_torrents(const std::vector<std::string>& h, bool df, bool) override {
        deletes.push_back({h, df});
        if (fail) return {"error", "delete", "boom"};
        if (store) store->apply_remove(h);
        return {"ok", "delete", ""};
    }
};
using HttpResponse = auto_qb::contracts::HttpResponse;

constexpr const char* kQbWrites[] = {
    "/api/v2/torrents/stop", "/api/v2/torrents/start", "/api/v2/torrents/reannounce",
    "/api/v2/torrents/delete", "/api/v2/torrents/recheck", "/api/v2/torrents/setSuperSeeding",
    "/api/v2/torrents/setForceStart", "/api/v2/torrents/setUploadLimit",
    "/api/v2/torrents/setDownloadLimit", "/api/v2/torrents/setShareLimits",
    "/api/v2/torrents/setLocation", "/api/v2/torrents/rename", "/api/v2/torrents/topPrio",
    "/api/v2/torrents/increasePrio", "/api/v2/torrents/decreasePrio",
    "/api/v2/torrents/bottomPrio", "/api/v2/torrents/setAutoManagement"};

struct PrecheckOnlyOpsPort : auto_qb::ops::OpsPort {
    std::optional<std::string> export_torrent(const std::string&) override { return {}; }
    std::optional<std::string> save_backup(const std::string&, const std::string&) override { return {}; }
    void remove_backup(const std::string&) override {}
    bool delete_torrent(const std::string&) override { return false; }
    std::optional<bool> torrent_exists(const std::string&) override { return {}; }
    bool add_torrent(const std::string&, const std::string&, const auto_qb::ops::SkipReaddOptions&) override { return false; }
    bool add_tags(const std::string&, const std::vector<std::string>&) override { return false; }
    bool start_torrent(const std::string&) override { return false; }
};

struct QbStub {
    httplib::Server server;
    std::thread thread;
    int port = 0;
    std::atomic<bool> fail_writes{false};
    std::mutex mutex;
    std::map<std::string, std::map<std::string, std::string>> forms;
    std::size_t count = 0;

    QbStub() {
        server.Post("/api/v2/sync/maindata", [](const httplib::Request&, httplib::Response& res) {
            res.set_content(R"({"rid":1,"full_update":false})", "application/json");
        });
        for (const char* path : kQbWrites) {
            server.Post(path, [this, path](const httplib::Request& req, httplib::Response& res) {
                std::lock_guard<std::mutex> lock(mutex);
                forms[path].clear();
                for (const auto& [k, v] : req.params) forms[path][k] = v;
                ++count;
                if (fail_writes) res.status = 500;
            });
        }
        port = server.bind_to_any_port("127.0.0.1");
        if (port <= 0) throw std::runtime_error("qB stub bind failed");
        thread = std::thread([this] { server.listen_after_bind(); });
        server.wait_until_ready();
    }
    ~QbStub() { server.stop(); if (thread.joinable()) thread.join(); }
    std::map<std::string, std::string> form(const std::string& path) {
        std::lock_guard<std::mutex> lock(mutex);
        const auto it = forms.find(path);
        return it == forms.end() ? std::map<std::string, std::string>{} : it->second;
    }
    std::size_t write_count() { std::lock_guard<std::mutex> lock(mutex); return count; }
};

auto_qb::contracts::Torrent make_rec(const char* id, const char* state,
                                     double progress, const char* save_path,
                                     const char* name = "") {
    auto_qb::contracts::Torrent r;
    r.id = id; r.hash_v1 = id; r.state = state; r.progress = progress;
    r.save_path = save_path; r.name = name;
    if (name && *name) r.content_path = std::string(save_path) + "/" + name;
    return r;
}

struct Fixture {
    auto_qb::test::ScopedTempDir temp{"auto-qb-web-routes-torrent-cmds"};
    QbStub qb_stub;
    std::filesystem::path static_dir;
    auto_qb::qb_client::QbClient qb;
    auto_qb::torrent_store::TorrentStore store;
    auto_qb::write_actions::WriteActions writes;
    auto_qb::grouping::GroupingModule grouping;
    PrecheckOnlyOpsPort ops_port;
    auto_qb::ops::OpsModule ops;
    auto_qb::webui::WebuiModule web;
    auto_qb::app::WebCommandProcessor processor;
    auto_qb::app::WebRouteDeps deps;
    auto_qb::app::WebRouteDispatcher dispatcher;

    Fixture()
        : static_dir(temp / "static"), qb(make_qb_config()), writes(qb, store),
          grouping(make_config(), store, writes, &qb),
          ops([this] { return make_config(); }, store, ops_port),
          web(make_web_config(), make_read_model(), nullptr, make_web_options(),
              [](const std::string& host, int port) {
                  return std::make_unique<auto_qb::platform::HttpServer>(host, port);
              }),
          processor(make_config(), nullptr, &web, (temp / "config.yml").string(),
                    (temp / "backups").string()),
          deps(build_deps()), dispatcher(deps) {
        auto_qb::platform::HttpClient::clear_thread_cache();
        std::filesystem::create_directories(static_dir / "atlas");
        std::filesystem::create_directories(static_dir / "prism" / "assets");
        for (const auto& [rel, text] : std::vector<std::pair<const char*, const char*>>{
                 {"atlas/index.html", "<html>atlas</html>"},
                 {"prism/index.html", "<html>prism</html>"},
                 {"prism/assets/app.js", "console.log(1);"}}) {
            std::ofstream(static_dir / rel, std::ios::binary | std::ios::trunc) << text;
        }
        auto_qb::contracts::SyncResult seed;
        seed.full_update = true;
        seed.torrents["HA"] = make_rec("HA", "pausedDL", 0.0, "/data/HA");
        seed.torrents["HC"] = make_rec("HC", "pausedUP", 1.0, "/data/HC");
        seed.torrents["HF"] = make_rec("HF", "pausedDL", 0.0, "/data/HF");
        seed.torrents["HD"] = make_rec("HD", "pausedDL", 0.0, "/data/HD");
        seed.torrents["HE"] = make_rec("HE", "pausedDL", 0.0, "/data/HE");
        store.apply_sync(seed);
        ops.set_group_providers(
            [this](const std::string& hash) {
                const auto snap = store.snapshot();
                for (const auto& m : auto_qb::app::snapshot_group_members(*snap, hash)) {
                    const auto rec = snap->find(m);
                    if (rec && auto_qb::app::is_active_download_state(rec->state)) return true;
                }
                return false;
            },
            [this](const std::string& hash) {
                return auto_qb::app::snapshot_group_members(*store.snapshot(), hash);
            },
            [this](const std::string& lhs, const std::string& rhs) {
                return auto_qb::app::same_group_mapping(*store.snapshot(), lhs, rhs);
            });
        processor.set_domain_command_handler([this](const auto_qb::contracts::WebCommand& cmd) {
            if (auto_qb::app::torrent_cmds_command_names().count(cmd.type))
                return auto_qb::app::execute_torrent_cmds_command(cmd, deps);
            return auto_qb::app::execute_webui_domain_command(cmd, deps);
        });
        processor.set_config_updated_callback(
            [this](const std::shared_ptr<const auto_qb::contracts::ConfigView>& updated) {
                if (deps.live_config) deps.live_config->store(updated);
            });
        auto_qb::app::register_torrent_detail_routes(dispatcher);
        auto_qb::app::register_torrent_cmds_routes(dispatcher);
        web.set_extension_handler([this](const auto_qb::contracts::HttpRequest& req) {
            return dispatcher.handle(req);
        });
        const auto started = web.start(false);
        if (!started.ok) throw std::runtime_error("WebUI start failed: " + started.error);
        deps.runtime_post = [this] { auto_qb::app::drain_web_commands(web, processor); };
        dispatcher.set_deps(deps);
    }
    ~Fixture() { web.stop(); auto_qb::platform::HttpClient::clear_thread_cache(); }

    auto_qb::contracts::QbConfigView make_qb_config() {
        auto_qb::contracts::QbConfigView c;
        c.base_url = "http://127.0.0.1:" + std::to_string(qb_stub.port);
        c.api_key = "dummy_token";  // non-credential local stub placeholder
        return c;
    }
    static std::shared_ptr<const auto_qb::contracts::ConfigView> make_config() {
        auto c = std::make_shared<auto_qb::contracts::ConfigView>();
        c->web.skip_check_menu = true;
        return c;
    }
    static auto_qb::contracts::WebConfigView make_web_config() {
        auto_qb::contracts::WebConfigView c;
        c.enabled = true; c.host = "127.0.0.1"; c.port = 0; c.skip_local_verify = true;
        return c;
    }
    static std::shared_ptr<auto_qb::contracts::WebReadModelPort> make_read_model() {
        auto model = std::make_shared<auto_qb::webui::StaticWebReadModel>();
        model->set_state(Json{{"status", Json::object()}});
        return model;
    }
    auto_qb::webui::WebRuntimeOptions make_web_options() {
        auto_qb::webui::WebRuntimeOptions o; o.static_dir = static_dir.string(); return o;
    }
    auto_qb::app::WebRouteDeps build_deps() {
        auto_qb::app::WebRouteDeps d;
        d.qb = &qb; d.store = &store; d.writes = &writes; d.grouping = &grouping;
        d.ops = &ops; d.web = &web; d.processor = &processor; d.config = make_config();
        d.live_config = std::make_shared<
            std::atomic<std::shared_ptr<const auto_qb::contracts::ConfigView>>>(d.config);
        d.monotonic_now = [] {
            return std::chrono::duration<double>(
                       std::chrono::steady_clock::now().time_since_epoch()).count();
        };
        d.command_timeout = std::chrono::milliseconds(120);
        return d;
    }
    HttpResponse post(const std::string& path, const std::string& body = "") {
        httplib::Client client("127.0.0.1", web.port());
        client.set_connection_timeout(1, 0); client.set_read_timeout(3, 0);
        auto res = client.Post(path, {}, body, "application/json");
        if (!res) throw std::runtime_error("HTTP POST failed: " + path);
        return HttpResponse{res->status, res->body};
    }
    HttpResponse get(const std::string& path) {
        httplib::Client client("127.0.0.1", web.port());
        client.set_connection_timeout(1, 0); client.set_read_timeout(3, 0);
        auto res = client.Get(path);
        if (!res) throw std::runtime_error("HTTP GET failed: " + path);
        return HttpResponse{res->status, res->body};
    }
    HttpResponse dispatch(const std::string& path, const std::string& body = "") {
        auto_qb::contracts::HttpRequest req;
        req.method = "POST"; req.path = path; req.body = body;
        return dispatcher.handle(req);
    }
};

struct ValidCase {
    const char* path; const char* body; const char* qb_path;
    const char* field; const char* value;
};

void test_valid_routes_write_truth() {
    Fixture f;
    const std::vector<ValidCase> cases = {
        {"/api/torrents/HA/pause", "", "/api/v2/torrents/stop", "hashes", "HA"},
        {"/api/torrents/HA/resume", "", "/api/v2/torrents/start", "hashes", "HA"},
        {"/api/torrents/HA/reannounce", "", "/api/v2/torrents/reannounce", "hashes", "HA"},
        {"/api/torrents/HD/delete", R"({"delete_files":true})", "/api/v2/torrents/delete", "deleteFiles", "True"},
        {"/api/torrents/HA/recheck", "", "/api/v2/torrents/recheck", "hashes", "HA"},
        {"/api/torrents/HA/super-seeding", R"({"enable":true})", "/api/v2/torrents/setSuperSeeding", "value", "true"},
        {"/api/torrents/HA/super-seeding", R"({"enable":false})", "/api/v2/torrents/setSuperSeeding", "value", "false"},
        {"/api/torrents/HA/force-start", R"({"enable":true})", "/api/v2/torrents/setForceStart", "value", "true"},
        {"/api/torrents/HA/force-start", R"({"enable":false})", "/api/v2/torrents/setForceStart", "value", "false"},
        {"/api/torrents/HA/limits", R"({"up_limit":"1024","dl_limit":2048})", "/api/v2/torrents/setUploadLimit", "limit", "1024"},
        {"/api/torrents/HA/share-limits", R"({"ratio_limit":2.5})", "/api/v2/torrents/setShareLimits", "ratioLimit", "2.5"},
        {"/api/torrents/HA/share-limits", R"({"seeding_time_limit":120})", "/api/v2/torrents/setShareLimits", "seedingTimeLimit", "120"},
        {"/api/torrents/HA/share-limits", R"({"inactive_seeding_time_limit":60})", "/api/v2/torrents/setShareLimits", "inactiveSeedingTimeLimit", "60"},
        {"/api/torrents/HA/location", R"({"location":"/data/new","confirm":true})", "/api/v2/torrents/setLocation", "location", "/data/new"},
        {"/api/torrents/HA/rename", R"({"name":"New Name"})", "/api/v2/torrents/rename", "name", "New Name"},
        {"/api/torrents/HA/queue", R"({"action":"top"})", "/api/v2/torrents/topPrio", "hashes", "HA"},
        {"/api/torrents/HA/queue", R"({"action":"up"})", "/api/v2/torrents/increasePrio", "hashes", "HA"},
        {"/api/torrents/HA/queue", R"({"action":"down"})", "/api/v2/torrents/decreasePrio", "hashes", "HA"},
        {"/api/torrents/HA/queue", R"({"action":"bottom"})", "/api/v2/torrents/bottomPrio", "hashes", "HA"},
        {"/api/torrents/HA/auto-tmm", R"({"enable":true})", "/api/v2/torrents/setAutoManagement", "enable", "true"},
        {"/api/torrents/HA/auto-tmm", R"({"enable":false})", "/api/v2/torrents/setAutoManagement", "enable", "false"},
    };
    for (const auto& c : cases) {
        const auto res = f.post(c.path, c.body);
        CHECK_EQ(res.status, 200);
        const auto json = Json::parse(res.body);
        CHECK_EQ(json.value("ok", false), true);
        CHECK_EQ(json.value("queued", false), true);
        CHECK(json.contains("cmd_id"));
        CHECK_EQ(f.qb_stub.form(c.qb_path).at(c.field), std::string(c.value));
    }
    CHECK_EQ(f.qb_stub.form("/api/v2/torrents/setDownloadLimit").at("limit"), "2048");
    const auto sent = f.post("/api/torrents/HA/share-limits",
                             R"({"ratio_limit":-1,"seeding_time_limit":-2,"inactive_seeding_time_limit":-1})");
    CHECK_EQ(sent.status, 200);
    CHECK_EQ(f.qb_stub.form("/api/v2/torrents/setShareLimits").at("ratioLimit"), "-1.0");
    CHECK_EQ(f.qb_stub.form("/api/v2/torrents/setShareLimits").at("seedingTimeLimit"), "-2");
    CHECK_EQ(f.qb_stub.form("/api/v2/torrents/setShareLimits").at("inactiveSeedingTimeLimit"), "-1");
    const auto str_ratio = f.post("/api/torrents/HA/share-limits", R"({"ratio_limit":"2.5"})");
    CHECK_EQ(str_ratio.status, 200);
    CHECK_EQ(f.qb_stub.form("/api/v2/torrents/setShareLimits").at("ratioLimit"), "2.5");
    const auto del = Json::parse(f.post("/api/torrents/HE/delete", R"({"delete_files":false})").body);
    CHECK_EQ(del.value("delete_files", true), false);
    f.ops.bump_recheck_fail("HF");  // G9 force verdict
    const auto pre = f.post("/api/torrents/skip-check/precheck",
                            R"({"hashes":["HA","HA","HF","HC","NOPE"]})");
    CHECK_EQ(pre.status, 200);
    const auto pre_json = Json::parse(pre.body);
    CHECK_EQ(pre_json.value("ok", false), true);
    CHECK_EQ(pre_json.value("queued", false), true);
    CHECK(pre_json.contains("cmd_id"));  // F5: cmd_id + waitCmd channel
    const auto truth = pre_json.at("truth");
    CHECK_EQ(truth.at("results").size(), 4U);
    CHECK_EQ(truth.at("summary").at("ok"), 1);
    CHECK_EQ(truth.at("summary").at("force"), 1);
    CHECK_EQ(truth.at("summary").at("blocked"), 2);
    const auto skip = f.post("/api/torrents/HA/skip-check", R"({"force":true})");
    CHECK_EQ(skip.status, 200);
    const auto skip_json = Json::parse(skip.body);
    CHECK_EQ(skip_json.at("truth").value("queued", false), true);
    CHECK_EQ(skip_json.at("truth").value("phase", ""), std::string("preparing"));
    const auto skip_done = f.post("/api/torrents/HC/skip-check", R"({"force":true})");
    CHECK_EQ(skip_done.status, 400);
    const auto skip_done_json = Json::parse(skip_done.body);
    CHECK_EQ(skip_done_json.value("error_code", ""), std::string("skip_check_refused"));
    CHECK(skip_done_json.at("truth").contains("reasons"));
    const auto& r0 = skip_done_json.at("truth").at("reasons").at(0);
    CHECK(!r0.value("gate", "").empty());
    CHECK(!r0.value("cls", "").empty());
    CHECK(!r0.value("text", "").empty());
    // 同一 hash 二次提交命中在途 → skip_check_skipped。
    const auto again = f.post("/api/torrents/HA/skip-check", R"({"force":true})");
    CHECK_EQ(again.status, 400);
    CHECK_EQ(Json::parse(again.body).value("error_code", ""), std::string("skip_check_skipped"));
    const auto force_skip = f.post("/api/torrents/HF/skip-check", R"({"force":true})");
    CHECK_EQ(force_skip.status, 200);
    CHECK_EQ(Json::parse(force_skip.body).at("truth").value("queued", false), true);
}

void test_validation_matrix() {
    Fixture f;
    const std::vector<std::pair<const char*, const char*>> bad = {
        {"/api/torrents/HA/limits", R"({"up_limit":-1})"},
        {"/api/torrents/HA/limits", R"({"dl_limit":-5})"},
        {"/api/torrents/HA/limits", R"({"up_limit":"abc"})"},
        {"/api/torrents/HA/limits", R"({"up_limit":true})"},
        {"/api/torrents/HA/share-limits", R"({"ratio_limit":"bad"})"},
        {"/api/torrents/HA/share-limits", R"({"ratio_limit":"2.5abc"})"},
        {"/api/torrents/HA/share-limits", R"({"ratio_limit":"nan"})"},
        {"/api/torrents/HA/share-limits", R"({"ratio_limit":"inf"})"},
        {"/api/torrents/HA/share-limits", R"({"seeding_time_limit":"2.5abc"})"},
        {"/api/torrents/HA/share-limits", R"({"seeding_time_limit":[]})"},
        {"/api/torrents/HA/limits", R"({"up_limit":"20abc"})"},
        {"/api/torrents/HA/limits", R"({"up_limit":"99999999999999999999"})"},
        {"/api/torrents/HA/super-seeding", R"({"enable":"yes"})"},
        {"/api/torrents/HA/force-start", R"({"enable":1})"},
        {"/api/torrents/HA/auto-tmm", R"({"enable":{}})"},
        {"/api/torrents/HA/delete", R"({"delete_files":"no"})"},
        {"/api/torrents/HA/skip-check", R"({"force":"no"})"},
        {"/api/torrents/HA/location", R"({"location":123})"},
        {"/api/torrents/HA/rename", R"({"name":123})"},
        {"/api/torrents/HA/queue", R"({"action":"sideways"})"},
        {"/api/torrents/HA/limits", R"([1,2])"},
        {"/api/torrents/HA/limits", "{broken"},
        {"/api/torrents/skip-check/precheck", R"({"hashes":"HA"})"},
        {"/api/torrents/skip-check/precheck", R"({"hashes":[]})"},
        {"/api/torrents/skip-check/precheck", R"([1])"},
    };
    for (const auto& [path, body] : bad) {
        const auto res = f.post(path, body);
        CHECK_EQ(res.status, 400);
        CHECK(Json::parse(res.body).contains("detail"));
    }
    const auto trailing = f.post("/api/torrents/HA/share-limits", R"({"ratio_limit":"2.5abc"})");
    CHECK_EQ(Json::parse(trailing.body).value("error_code", ""), std::string("invalid_number"));
    Json too_many = {{"hashes", Json::array()}};
    for (int i = 0; i < 201; ++i) too_many["hashes"].push_back("HA" + std::to_string(i));
    const auto capped = f.post("/api/torrents/skip-check/precheck", too_many.dump());
    CHECK_EQ(capped.status, 400);
    CHECK_EQ(Json::parse(capped.body).value("error_code", ""), std::string("too_many_hashes"));
    CHECK_EQ(f.qb_stub.write_count(), 0U);
    CHECK_EQ(f.post("/api/torrents/NOPE/pause").status, 404);
    auto cfg = std::make_shared<auto_qb::contracts::ConfigView>();
    f.deps.live_config->store(cfg);  // F7: hot reload, skip_check_menu default false
    f.dispatcher.set_deps(f.deps);
    for (const char* path : {"/api/torrents/HA/skip-check", "/api/torrents/skip-check/precheck"}) {
        const auto res = f.post(path, R"({"hashes":["HA"]})");
        CHECK_EQ(res.status, 403);
        CHECK(Json::parse(res.body).value("detail", "").find("web.skip_check_menu") != std::string::npos);
    }
    auto no_qb = f.deps; no_qb.qb = nullptr;
    auto_qb::contracts::WebCommand cmd;
    cmd.type = "pause_torrent"; cmd.payload = {{"hash", "HA"}};
    CHECK_EQ(auto_qb::app::execute_torrent_cmds_command(cmd, no_qb).http_status, 503);
    cmd.payload = Json::array();
    CHECK_EQ(auto_qb::app::execute_torrent_cmds_command(cmd, f.deps).http_status, 400);
    cmd.payload = {{"hash", "NOPE"}};
    CHECK_EQ(auto_qb::app::execute_torrent_cmds_command(cmd, f.deps).http_status, 404);
    CHECK_EQ(f.qb_stub.write_count(), 0U);
}

void test_bridge_degradation_and_timeout() {
    Fixture f;
    f.qb_stub.fail_writes = true;
    const auto failed = f.post("/api/torrents/HA/pause");
    CHECK_EQ(failed.status, 502);
    CHECK_EQ(Json::parse(failed.body).value("error_code", ""), std::string("qb_command_failed"));
    f.qb_stub.fail_writes = false;
    f.deps.web = nullptr;
    f.dispatcher.set_deps(f.deps);
    const auto unavailable = f.dispatch("/api/torrents/HA/resume");
    CHECK_EQ(unavailable.status, 503);
    CHECK_EQ(Json::parse(unavailable.body).value("code", ""), std::string("command_bridge_unavailable"));
    f.deps.web = &f.web;
    f.deps.runtime_post = [] {};
    f.deps.command_timeout = std::chrono::milliseconds(2);
    f.dispatcher.set_deps(f.deps);
    const auto timed_out = f.dispatch("/api/torrents/HA/recheck");
    CHECK_EQ(timed_out.status, 504);
    CHECK_EQ(Json::parse(timed_out.body).value("code", ""), std::string("command_timeout"));
    f.deps.runtime_post = [&f] { auto_qb::app::drain_web_commands(f.web, f.processor); };
    f.dispatcher.set_deps(f.deps);
    CHECK_EQ(f.qb_stub.form("/api/v2/torrents/recheck").count("hashes"), 0U);
}

auto_qb::contracts::WebCommand make_cmd(const char* type, Json payload = Json::object()) {
    auto_qb::contracts::WebCommand c;
    c.type = type; c.payload = std::move(payload);
    return c;
}

void test_delete_gate_and_dependency_degradation() {
    Fixture f;
    auto_qb::contracts::SyncResult part;
    part.torrents["HB"] = make_rec("HB", "pausedDL", 0.0, "/data/HA");
    f.store.apply_sync(part);
    const auto partial = f.post("/api/torrents/HA/delete", R"({"delete_files":true})");
    CHECK_EQ(partial.status, 400);
    CHECK_EQ(Json::parse(partial.body).value("error_code", ""), std::string("partial_group"));
    const auto cmd = make_cmd("delete_torrent", {{"hash", "HA"}, {"delete_files", true}});
    const auto cmd_reject = auto_qb::app::execute_torrent_cmds_command(cmd, f.deps);
    CHECK_EQ(cmd_reject.http_status, 400);
    CHECK_EQ(cmd_reject.error_code, std::string("partial_group"));
    CHECK_EQ(f.qb_stub.write_count(), 0U);
    f.deps.grouping = nullptr;
    f.dispatcher.set_deps(f.deps);
    const auto no_gate = f.post("/api/torrents/HA/delete", R"({"delete_files":true})");
    CHECK_EQ(no_gate.status, 503);
    CHECK_EQ(Json::parse(no_gate.body).value("error_code", ""), std::string("write_gate_unavailable"));
    CHECK_EQ(auto_qb::app::execute_torrent_cmds_command(cmd, f.deps).http_status, 503);
    CHECK_EQ(f.qb_stub.write_count(), 0U);
    f.deps.grouping = &f.grouping;
    f.deps.ops = nullptr;
    f.dispatcher.set_deps(f.deps);
    const auto no_ops = f.post("/api/torrents/skip-check/precheck", R"({"hashes":["HA"]})");
    CHECK_EQ(no_ops.status, 503);
    CHECK_EQ(Json::parse(no_ops.body).value("error_code", ""), std::string("ops_unavailable"));
    const auto no_ops_skip = f.post("/api/torrents/HA/skip-check", R"({"force":true})");
    CHECK_EQ(no_ops_skip.status, 503);
    CHECK_EQ(Json::parse(no_ops_skip.body).value("error_code", ""), std::string("ops_unavailable"));
    f.deps.ops = &f.ops;
    f.deps.store = nullptr;
    f.dispatcher.set_deps(f.deps);
    const auto no_store = f.post("/api/torrents/HA/pause");
    CHECK_EQ(no_store.status, 503);
    CHECK_EQ(Json::parse(no_store.body).value("error_code", ""), std::string("qb_unavailable"));
    CHECK_EQ(f.qb_stub.write_count(), 0U);
}

void test_whitelist_live_config_and_relocate() {
    Fixture f;
    const auto allowed = f.processor.process(make_cmd("pause_torrent", {{"hash", "HA"}}));
    CHECK_EQ(allowed.http_status, 200);
    CHECK_EQ(f.qb_stub.form("/api/v2/torrents/stop").at("hashes"), "HA");
    const auto unknown = f.processor.process(make_cmd("totally_unknown_cmd"));
    CHECK_EQ(unknown.http_status, 400);
    CHECK_EQ(unknown.error_code, std::string("unsupported_command"));
    const auto queued = f.post("/api/commands", R"({"type":"totally_unknown_cmd"})");
    CHECK_EQ(queued.status, 202);
    auto_qb::app::drain_web_commands(f.web, f.processor);
    const auto receipt = f.get("/api/cmd/" + Json::parse(queued.body).at("command_id").get<std::string>());
    CHECK_EQ(receipt.status, 400);
    CHECK_EQ(Json::parse(receipt.body).value("code", ""), std::string("unsupported_command"));  // F18
    CHECK_EQ(f.qb_stub.write_count(), 1U);
    auto off = std::make_shared<auto_qb::contracts::ConfigView>();
    off->web.skip_check_menu = false;
    f.deps.live_config->store(off);
    CHECK_EQ(f.post("/api/torrents/HA/skip-check", R"({"force":true})").status, 403);
    CHECK_EQ(f.post("/api/torrents/skip-check/precheck", R"({"hashes":["HA"]})").status, 403);
    CHECK_EQ(f.processor.process(make_cmd("skip_check_torrent", {{"hash", "HA"}})).http_status, 403);
    CHECK_EQ(f.processor.process(
                 make_cmd("skip_check_precheck", {{"hashes", Json::array({"HA"})}})).http_status, 403);
    f.deps.live_config->store(f.deps.config);
    CHECK_EQ(f.post("/api/torrents/skip-check/precheck", R"({"hashes":["HA"]})").status, 200);
    auto rel = std::make_shared<auto_qb::contracts::ConfigView>();
    rel->web.skip_check_menu = true;
    rel->relocate.enabled = true;
    f.deps.live_config->store(rel);
    const auto loc = f.post("/api/torrents/HA/location", R"({"location":"/data/new"})");
    CHECK_EQ(loc.status, 503);
    CHECK_EQ(Json::parse(loc.body).value("error_code", ""), std::string("relocate_unavailable"));
    CHECK_EQ(f.processor.process(
                 make_cmd("set_torrent_location", {{"hash", "HA"}, {"location", "/data/new"}})).http_status, 503);
    CHECK_EQ(f.qb_stub.form("/api/v2/torrents/setLocation").count("location"), 0U);
}

void test_group_gates_and_route_coexistence() {
    Fixture f;
    const auto detail = f.get("/api/torrents/HA");  // F22
    CHECK_EQ(detail.status, 200);
    CHECK(Json::parse(detail.body).contains("torrent"));
    CHECK_EQ(f.post("/api/torrents/HA/pause").status, 200);
    auto_qb::contracts::SyncResult grp;
    grp.torrents["GD"] = make_rec("GD", "forcedDL", 0.3, "/data/HA");
    f.store.apply_sync(grp);
    const auto pre = Json::parse(f.post("/api/torrents/skip-check/precheck",
                                        R"({"hashes":["HA"]})").body);  // F21 G6
    CHECK_EQ(pre.at("truth").at("summary").at("blocked"), 1);
    bool g6 = false;
    for (const auto& r : pre.at("truth").at("results").at(0).at("reasons"))
        if (r.value("gate", "") == std::string("G6")) g6 = true;
    CHECK(g6);
    const auto web = Json{{"enabled", true}, {"host", "127.0.0.1"},
                          {"port", f.web.port()}, {"skip_local_verify", true}};
    Json off = web; off["skip_check_menu"] = false;
    CHECK_EQ(f.processor.process(make_cmd("save_config", {{"config", {{"web", off}}}})).http_status, 200);  // F24
    CHECK_EQ(f.deps.live_config->load()->web.skip_check_menu, false);
    CHECK_EQ(f.post("/api/torrents/HA/skip-check", R"({"force":true})").status, 403);
    Json on = web; on["skip_check_menu"] = true;
    CHECK_EQ(f.processor.process(make_cmd(
                 "save_config", {{"config", {{"web", on}, {"relocate", {{"enabled", true}}}}}})).http_status, 200);
    CHECK_EQ(f.deps.live_config->load()->relocate.enabled, true);
    const auto loc = f.post("/api/torrents/HA/location", R"({"location":"/data/new"})");
    CHECK_EQ(loc.status, 503);
    CHECK_EQ(Json::parse(loc.body).value("error_code", ""), std::string("relocate_unavailable"));
}

void test_single_delete_routed_through_writes() {
    Fixture f;
    RecordingWrites rw;
    rw.store = &f.store;
    f.deps.writes = &rw;
    f.dispatcher.set_deps(f.deps);

    const auto res = f.post("/api/torrents/HD/delete", R"({"delete_files":false})");
    CHECK_EQ(res.status, 200);
    CHECK_EQ(rw.deletes.size(), 1U);
    CHECK(rw.deletes[0].hashes == std::vector<std::string>{"HD"});
    CHECK_EQ(rw.deletes[0].delete_files, false);
    CHECK(!f.store.snapshot()->find("HD"));

    // 回执失败 -> 502。
    rw.fail = true;
    const auto res2 = f.post("/api/torrents/HE/delete", R"({"delete_files":true})");
    CHECK_EQ(res2.status, 502);
    CHECK_EQ(Json::parse(res2.body).value("error_code", ""), std::string("qb_command_failed"));
}

void test_pure_group_helpers() {
    for (const char* s : {"downloading", "metaDL", "forcedMetaDL", "stalledDL", "queuedDL", "forcedDL"})
        CHECK(auto_qb::app::is_active_download_state(s));
    for (const char* s : {"pausedDL", "stoppedDL", "checkingDL", "uploading", "pausedUP", "error", "", "DL"})
        CHECK(!auto_qb::app::is_active_download_state(s));
    Fixture f;
    auto_qb::contracts::SyncResult part;
    part.torrents["HB"] = make_rec("HB", "forcedDL", 0.2, "\\data\\HA");  // F23 backslash
    part.torrents["HS"] = make_rec("HS", "pausedDL", 0.0, "/data//HA");   // F20 redundant slash
    part.torrents["HD"] = make_rec("HD", "pausedDL", 0.0, "/data/HA", "X.mkv");  // F19 file set
    part.torrents["HE"] = make_rec("HE", "pausedDL", 0.0, "/DATA/HA");    // F23 case variant
    f.store.apply_sync(part);
    const auto snap = f.store.snapshot();
    CHECK_EQ(auto_qb::app::snapshot_group_members(*snap, "HA").size(), 3U);
    CHECK_EQ(auto_qb::app::snapshot_group_members(*snap, "HC").size(), 1U);
    CHECK(auto_qb::app::snapshot_group_members(*snap, "NOPE").empty());
    CHECK_EQ(f.post("/api/torrents/HA/delete", R"({"delete_files":true})").status, 400);
    CHECK_EQ(f.post("/api/torrents/HS/delete", R"({"delete_files":true})").status, 400);
    CHECK_EQ(f.post("/api/torrents/HD/delete", R"({"delete_files":true})").status, 200);
    CHECK_EQ(f.post("/api/torrents/HE/delete", R"({"delete_files":true})").status, 200);
}

}  // namespace

int main() {
    test_valid_routes_write_truth();
    test_validation_matrix();
    test_bridge_degradation_and_timeout();
    test_delete_gate_and_dependency_degradation();
    test_whitelist_live_config_and_relocate();
    test_group_gates_and_route_coexistence();
    test_single_delete_routed_through_writes();
    test_pure_group_helpers();
    return auto_qb::test::finish("web_routes_torrent_cmds");
}
