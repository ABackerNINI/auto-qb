#include "test_framework.hpp"
#include <httplib.h>
#include <atomic>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/grouping/module.hpp"
#include "auto_qb/ops/module.hpp"
#include "auto_qb/platform/http_client.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/relocate/module.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/webui/module.hpp"
#include "auto_qb/write_actions/write_actions.hpp"
#include "skip_bulk_tracker.hpp"
#include "web_routes.hpp"

namespace {
using Json = auto_qb::contracts::WebJson;
using HttpResponse = auto_qb::contracts::HttpResponse;
using auto_qb::grouping::GroupingModule;
const std::string kGroupKey = GroupingModule::group_short_key({"/data/HA", {}});
const std::string kStaleKey = "00000000000000000000000000000000";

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

struct QbStub {
    httplib::Server server; std::thread thread; int port = 0;
    std::atomic<bool> fail_writes{false}; std::mutex mutex;
    std::map<std::string, std::map<std::string, std::string>> forms;
    std::string last_file; std::size_t count = 0;
    QbStub() {
        server.Post("/api/v2/sync/maindata", [](const httplib::Request&, httplib::Response& r) { r.set_content(R"({"rid":1,"full_update":false})", "application/json"); });
        server.Get("/api/v2/torrents/trackers", [](const httplib::Request&, httplib::Response& r) { r.set_content(R"([{"url":"http://t/announce","msg":"","tier":0,"status":2},{"url":"[DHT]","msg":"","tier":0,"status":2}])", "application/json"); });
        for (const char* p : {"/api/v2/torrents/addTrackers", "/api/v2/torrents/removeTrackers", "/api/v2/torrents/filePrio",
                              "/api/v2/torrents/renameFile", "/api/v2/torrents/renameFolder", "/api/v2/torrents/add",
                              "/api/v2/torrents/stop", "/api/v2/torrents/start", "/api/v2/torrents/reannounce",
                              "/api/v2/torrents/delete", "/api/v2/torrents/recheck", "/api/v2/torrents/setUploadLimit",
                              "/api/v2/torrents/setDownloadLimit", "/api/v2/torrents/setLocation", "/api/v2/torrents/addTags",
                              "/api/v2/torrents/removeTags", "/api/v2/torrents/setCategory"}) {
            server.Post(p, [this, p](const httplib::Request& req, httplib::Response& res) {
                std::lock_guard<std::mutex> l(mutex);
                forms[p].clear();
                for (const auto& [k, v] : req.params) forms[p][k] = v;
                for (const auto& [k, f] : req.form.fields) forms[p][k] = f.content;
                for (const auto& fd : req.form.get_files("torrents")) { forms[p]["__file_torrents"] = fd.content; last_file = fd.content; }
                ++count; if (fail_writes) res.status = 500;
            });
        }
        port = server.bind_to_any_port("127.0.0.1");
        if (port <= 0) throw std::runtime_error("qB stub bind failed");
        thread = std::thread([this] { server.listen_after_bind(); });
        server.wait_until_ready();
    }
    ~QbStub() { server.stop(); if (thread.joinable()) thread.join(); }
    std::map<std::string, std::string> form(const std::string& p) {
        std::lock_guard<std::mutex> l(mutex); return forms.count(p) ? forms.at(p) : std::map<std::string, std::string>{};
    }
};

auto_qb::contracts::Torrent rec(const char* id, const char* dir) {
    auto_qb::contracts::Torrent t; t.id = id; t.hash_v1 = id; t.state = "pausedDL"; t.save_path = dir; return t;
}

struct StubOpsPort : auto_qb::ops::OpsPort {
    std::set<std::string> fail_add;
    std::map<std::string, bool> exists;
    std::optional<std::string> export_torrent(const std::string&) override { return "data"; }
    std::optional<std::string> save_backup(const std::string&, const std::string&) override { return "/tmp/x.torrent"; }
    void remove_backup(const std::string&) override {}
    bool delete_torrent(const std::string& h) override { exists[h] = false; return true; }
    std::optional<bool> torrent_exists(const std::string& h) override {
        const auto it = exists.find(h);
        return it != exists.end() ? std::optional<bool>(it->second) : std::optional<bool>(true);
    }
    bool add_torrent(const std::string& h, const std::string&, const auto_qb::ops::SkipReaddOptions&) override {
        if (fail_add.count(h)) return false;
        exists[h] = true;
        return true;
    }
    bool add_tags(const std::string&, const std::vector<std::string>&) override { return true; }
    bool start_torrent(const std::string&) override { return true; }
};

struct Fixture {
    auto_qb::test::ScopedTempDir temp{"auto-qb-web-routes-torrent-bulk"};
    QbStub stub; std::filesystem::path static_dir;
    auto_qb::qb_client::QbClient qb; auto_qb::torrent_store::TorrentStore store;
    auto_qb::write_actions::WriteActions writes; auto_qb::grouping::GroupingModule grouping;
    StubOpsPort ops_port; auto_qb::ops::OpsModule ops;
    auto_qb::relocate::RelocateModule relocate;
    auto_qb::webui::WebuiModule web; auto_qb::app::WebCommandProcessor processor;
    auto_qb::app::SkipBulkTracker skip_tracker;
    auto_qb::app::WebRouteDeps deps; auto_qb::app::WebRouteDispatcher dispatcher;
    int bulk_dispatched = 0;
    Fixture()
        : static_dir(temp / "static"), qb(qb_cfg()), writes(qb, store), grouping(cfg(), store, writes, &qb),
          ops_port(), ops([this] { return cfg(); }, store, ops_port),
          relocate(rel_cfg(), store, writes, &qb, nullptr, nullptr, nullptr, &grouping),
          web(web_cfg(), read_model(), nullptr, web_opts(),
              [](const std::string& h, int p) { return std::make_unique<auto_qb::platform::HttpServer>(h, p); }),
          processor(cfg(), nullptr, &web, (temp / "config.yml").string(), (temp / "backups").string()),
          deps(build_deps()), dispatcher(deps) {
        auto_qb::platform::HttpClient::clear_thread_cache();
        std::filesystem::create_directories(static_dir);
        std::ofstream(static_dir / "index.html") << "<html>bulk</html>";
        auto_qb::contracts::SyncResult seed; seed.full_update = true;
        seed.torrents["HA"] = rec("HA", "/data/HA");
        seed.torrents["HB"] = rec("HB", "/data/HA");
        seed.torrents["HC"] = rec("HC", "/data/HC");
        auto hd = rec("HD", "/data/HD"); hd.state = "pausedUP"; hd.progress = 1.0;
        seed.torrents["HD"] = std::move(hd);
        auto hg = rec("HG", "/data/HG"); hg.state = "checkingDL"; hg.progress = 0.5;
        seed.torrents["HG"] = std::move(hg);
        // 批量标签/分类/限速/移动专用种子: 这些写动作经写动作层乐观落库, 不复用会被 delete 移除的 HC。
        seed.torrents["HT"] = rec("HT", "/data/HT");
        seed.torrents["HU"] = rec("HU", "/data/HU");
        seed.torrents["HL"] = rec("HL", "/data/HL");
        seed.torrents["HX"] = rec("HX", "/data/HX");
        // 终态失败归桶专用: add 阶段失败, 其余种子走成功终态。
        seed.torrents["HF"] = rec("HF", "/data/HF");
        // 删除专用种子: 走写动作端口后会被摘快照记录, 不复用于后续断言。
        seed.torrents["HDEL"] = rec("HDEL", "/data/HDEL");
        seed.torrents["HM"] = rec("HM", "/data/HM");
        seed.torrents["GA"] = rec("GA", "/data/GA");
        seed.torrents["GB"] = rec("GB", "/data/GA");
        seed.torrents["GC"] = rec("GC", "/data/GC");
        seed.torrents["GD"] = rec("GD", "/data/GC");
        store.apply_sync(seed);
        relocate.set_group_members_provider([](const std::string&) { return std::vector<std::string>{}; });
        processor.set_domain_command_handler([this](const auto_qb::contracts::WebCommand& c) {
            if (auto_qb::app::torrent_cmds_command_names().count(c.type)) return auto_qb::app::execute_torrent_cmds_command(c, deps);
            if (auto_qb::app::torrent_bulk_command_names().count(c.type)) {
                ++bulk_dispatched; return auto_qb::app::execute_torrent_bulk_command(c, deps);
            }
            return auto_qb::app::execute_webui_domain_command(c, deps);
        });
        processor.set_config_updated_callback([this](const std::shared_ptr<const auto_qb::contracts::ConfigView>& u) {
            if (deps.live_config) deps.live_config->store(u);
        });
        auto_qb::app::register_torrent_bulk_routes(dispatcher);
        web.set_extension_handler([this](const auto_qb::contracts::HttpRequest& r) { return dispatcher.handle(r); });
        if (!web.start(false).ok) throw std::runtime_error("WebUI start failed");
        deps.runtime_post = [this] { auto_qb::app::drain_web_commands(web, processor); };
        deps.skip_bulk_tracker = &skip_tracker;
        dispatcher.set_deps(deps);
    }
    ~Fixture() { web.stop(); auto_qb::platform::HttpClient::clear_thread_cache(); }
    auto_qb::contracts::QbConfigView qb_cfg() {
        auto_qb::contracts::QbConfigView c;
        c.base_url = "http://127.0.0.1:" + std::to_string(stub.port); c.api_key = "dummy_token"; return c;
    }
    static std::shared_ptr<const auto_qb::contracts::ConfigView> cfg() {
        auto c = std::make_shared<auto_qb::contracts::ConfigView>(); c->web.skip_check_menu = true; return c;
    }
    static std::shared_ptr<const auto_qb::contracts::ConfigView> rel_cfg() {
        auto c = std::make_shared<auto_qb::contracts::ConfigView>(); c->relocate.enabled = true; return c;
    }
    static auto_qb::contracts::WebConfigView web_cfg() {
        auto_qb::contracts::WebConfigView c; c.enabled = true; c.host = "127.0.0.1"; c.port = 0; c.skip_local_verify = true; return c;
    }
    static std::shared_ptr<auto_qb::contracts::WebReadModelPort> read_model() {
        auto m = std::make_shared<auto_qb::webui::StaticWebReadModel>(); m->set_state(Json{{"status", Json::object()}}); return m;
    }
    auto_qb::webui::WebRuntimeOptions web_opts() {
        auto_qb::webui::WebRuntimeOptions o; o.static_dir = static_dir.string(); return o;
    }
    auto_qb::app::WebRouteDeps build_deps() {
        auto_qb::app::WebRouteDeps d;
        d.qb = &qb; d.store = &store; d.writes = &writes; d.grouping = &grouping; d.ops = &ops;
        d.relocate = &relocate;
        d.web = &web; d.processor = &processor; d.config = cfg();
        d.live_config = std::make_shared<std::atomic<std::shared_ptr<const auto_qb::contracts::ConfigView>>>(d.config);
        d.monotonic_now = [] { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); };
        d.command_timeout = std::chrono::milliseconds(200); return d;
    }
    HttpResponse post(const std::string& path, const std::string& body = "") {
        httplib::Client c("127.0.0.1", web.port()); c.set_connection_timeout(1, 0); c.set_read_timeout(3, 0);
        auto r = c.Post(path, {}, body, "application/json");
        if (!r) throw std::runtime_error("HTTP POST failed: " + path);
        return {r->status, r->body};
    }
    HttpResponse dispatch(const std::string& path, const std::string& body = "") {
        auto_qb::contracts::HttpRequest r; r.method = "POST"; r.path = path; r.body = body; return dispatcher.handle(r);
    }
    auto_qb::contracts::WebCommand cmd(const char* t, Json p = Json::object()) {
        auto_qb::contracts::WebCommand c; c.type = t; c.payload = std::move(p); return c;
    }
};

struct Case { std::string path, body, qb_path, field, value; };

void test_valid_routes() {
    Fixture f;
    const std::string key_url = "/api/groups/" + kGroupKey;
    const std::string ga_key = GroupingModule::group_short_key({"/data/GA", {}});
    const std::string ga_url = "/api/groups/" + ga_key;
    const std::string gc_key = GroupingModule::group_short_key({"/data/GC", {}});
    const std::vector<Case> cases = {
        {"/api/torrents/HA/trackers/add", R"({"urls":["http://t/new"]})", "/api/v2/torrents/addTrackers", "urls", "http://t/new"},
        {"/api/torrents/HA/trackers/remove", R"({"url":"http://t/announce"})", "/api/v2/torrents/removeTrackers", "urls", "http://t/announce"},
        {"/api/torrents/HA/files/priority", R"({"indices":[0,"1"],"priority":6})", "/api/v2/torrents/filePrio", "id", "0|1"},
        {"/api/torrents/HC/rename-fs", R"({"old_path":"a.mkv","new_path":"b.mkv"})", "/api/v2/torrents/renameFile", "newPath", "b.mkv"},
        {"/api/torrents/HC/rename-fs", R"({"old_path":"d","new_path":"e","is_folder":true})", "/api/v2/torrents/renameFolder", "oldPath", "d"},
        {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"pause"})", "/api/v2/torrents/stop", "hashes", "HC"},
        {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"resume"})", "/api/v2/torrents/start", "hashes", "HC"},
        {"/api/torrents/bulk", R"({"hashes":["HDEL"],"action":"delete","delete_files":false})", "/api/v2/torrents/delete", "deleteFiles", "False"},
        {"/api/torrents/bulk", R"({"hashes":["HT"],"action":"add_tags","tags":[" T1 "]})", "/api/v2/torrents/addTags", "tags", "T1"},
        {"/api/torrents/bulk", R"({"hashes":["HT"],"action":"remove_tags","tags":["T1"]})", "/api/v2/torrents/removeTags", "tags", "T1"},
        {"/api/torrents/bulk", R"({"hashes":["HU"],"action":"set_category","category":"cat"})", "/api/v2/torrents/setCategory", "category", "cat"},
        {"/api/torrents/bulk", R"({"hashes":["HL"],"action":"limits","up_limit":100,"dl_limit":0})", "/api/v2/torrents/setUploadLimit", "limit", "100"},
        {"/api/torrents/bulk", R"({"hashes":["HX"],"action":"location","location":"/data/move"})", "/api/v2/torrents/setLocation", "location", "/data/move"},
        {"/api/torrents/add", R"({"urls":["magnet:?xt=urn:btih:AA"],"paused":true,"auto_tmm":false})", "/api/v2/torrents/add", "urls", "magnet:?xt=urn:btih:AA"},
        {"/api/torrents/add", R"({"urls":["http://t/a.torrent"]})", "/api/v2/torrents/add", "urls", "http://t/a.torrent"},
        {"/api/torrents/add", R"({"urls":["https://t/b.torrent"]})", "/api/v2/torrents/add", "urls", "https://t/b.torrent"},
        {key_url + "/pause", "", "/api/v2/torrents/stop", "hashes", "HA|HB"},
        {key_url + "/resume", "", "/api/v2/torrents/start", "hashes", "HA|HB"},
        {key_url + "/reannounce", "", "/api/v2/torrents/reannounce", "hashes", "HA|HB"},
        {ga_url + "/delete", R"({"delete_files":false})", "/api/v2/torrents/delete", "hashes", "GA|GB"},
        {"/api/groups/" + gc_key + "/delete", R"({"delete_files":true})", "/api/v2/torrents/delete", "deleteFiles", "True"},
    };
    bool last_delete_files = false;
    for (const auto& c : cases) {
        const auto r = f.post(c.path, c.body); CHECK_EQ(r.status, 200);
        if (r.body.empty()) continue;
        const auto j = Json::parse(r.body);
        CHECK_EQ(j.value("ok", false), true); CHECK(j.contains("cmd_id"));
        CHECK_EQ(f.stub.form(c.qb_path).at(c.field), std::string(c.value));
        if (c.path == "/api/groups/" + gc_key + "/delete" && c.body.find("true") != std::string::npos) last_delete_files = j.value("delete_files", false);
    }
    CHECK(last_delete_files);
    CHECK_EQ(f.stub.form("/api/v2/torrents/setDownloadLimit").at("limit"), "0");
    CHECK_EQ(f.stub.form("/api/v2/torrents/setLocation").at("location"), "/data/move");
    const auto recheck_resp = f.post("/api/torrents/bulk", R"({"hashes":["HC"],"action":"recheck"})");
    CHECK_EQ(recheck_resp.status, 200);
    CHECK_EQ(Json::parse(recheck_resp.body).at("truth").value("ok", -1), 1);
    CHECK_EQ(f.stub.form("/api/v2/torrents/recheck").at("hashes"), "HC");
    const auto skip_resp = f.post("/api/torrents/bulk", R"({"hashes":["HC"],"action":"skip_check"})");
    CHECK_EQ(skip_resp.status, 200);
    const auto skip_json = Json::parse(skip_resp.body);
    CHECK_EQ(skip_json.at("truth").value("submitted", -1), 1);
    CHECK_EQ(skip_json.at("truth").value("skipped", -1), 0);
    CHECK_EQ(skip_json.at("truth").value("failed", -1), 0);  // 提交时点无失败, 终态聚合不在本片
    CHECK(skip_json.at("truth").contains("bulk_id"));
    CHECK_EQ(skip_json.at("truth").value("submit_phase_only", false), true);
    const auto skip_done = f.post("/api/torrents/bulk", R"({"hashes":["HD"],"action":"skip_check"})");
    CHECK_EQ(skip_done.status, 400);
    const auto skip_done_json = Json::parse(skip_done.body);
    CHECK_EQ(skip_done_json.value("error_code", ""), std::string("bulk_skip_check_partial"));
    CHECK_EQ(skip_done_json.at("truth").value("skipped", -1), 0);
    CHECK_EQ(skip_done_json.at("truth").value("failed", -1), 1);
    CHECK_EQ(skip_done_json.at("truth").value("submitted", -1), 0);
    const auto miss_resp = f.post("/api/torrents/bulk", R"({"hashes":["NOPE"],"action":"recheck"})");
    const auto miss = Json::parse(miss_resp.body);
    CHECK_EQ(miss.at("truth").value("missing", -1), 1);
    const auto checking = Json::parse(f.post("/api/torrents/bulk", R"({"hashes":["HG"],"action":"recheck"})").body);
    CHECK_EQ(checking.at("truth").value("skipped", -1), 1);
    CHECK_EQ(checking.at("truth").value("ok", -1), 0);
    const auto add_file = f.post("/api/torrents/add", R"({"files_b64":["ZDhjYW5uZWxkYXRh"],"tags":["T1"]})");
    CHECK_EQ(add_file.status, 200); CHECK_EQ(f.stub.last_file, "d8canneldata");
    CHECK_EQ(f.stub.form("/api/v2/torrents/add").at("tags"), "T1");
    CHECK_EQ(f.stub.form("/api/v2/torrents/add").at("stopped"), "false");
    CHECK_EQ(f.post("/api/torrents/add", R"({"files_b64":["YQ==","YWI=","Y Q = ="]})").status, 200);
    const auto blanks = f.post("/api/torrents/add", R"({"urls":["","magnet:?xt=urn:btih:CC"],"tags":[""," ","T3"]})");
    CHECK_EQ(blanks.status, 200); CHECK_EQ(f.stub.form("/api/v2/torrents/add").at("tags"), "T3");
    CHECK_EQ(f.stub.form("/api/v2/torrents/add").at("urls"), "magnet:?xt=urn:btih:CC");
    const auto before_add = f.stub.count;
    const auto add_mix = f.post("/api/torrents/add", R"({"files_b64":["ZDhjYW5uZWxkYXRh"],"urls":["magnet:?xt=urn:btih:BB"],"save_path":"/data/new","category":"cat","tags":["T2"],"sequential":true,"first_last_piece_prio":true,"skip_checking":true})");
    CHECK_EQ(add_mix.status, 200); CHECK_EQ(f.stub.count - before_add, 2U);
    const auto af = f.stub.form("/api/v2/torrents/add");
    CHECK_EQ(af.at("savepath"), "/data/new"); CHECK_EQ(af.at("category"), "cat"); CHECK_EQ(af.at("tags"), "T2");
    CHECK_EQ(af.at("urls"), "magnet:?xt=urn:btih:BB"); CHECK_EQ(af.at("sequentialDownload"), "true");
    CHECK_EQ(af.at("firstLastPiecePrio"), "true"); CHECK_EQ(af.at("is_skip_checking"), "true");
    auto rel = std::make_shared<auto_qb::contracts::ConfigView>();
    rel->web.skip_check_menu = true; rel->relocate.enabled = true; f.deps.live_config->store(rel);
    const auto armed_loc = f.post("/api/torrents/bulk", R"({"hashes":["HC"],"action":"location","location":"/armed"})");
    CHECK_EQ(armed_loc.status, 400); CHECK_EQ(Json::parse(armed_loc.body).value("error_code", ""), std::string("incomplete"));
    const auto clear = f.post("/api/relocate/history/clear", R"({})");
    CHECK_EQ(clear.status, 200); CHECK_EQ(Json::parse(clear.body).value("cls", ""), std::string("confirm"));
    const auto cancel = f.post("/api/relocate/cancel", R"({"job_id":"J1"})");
    CHECK_EQ(cancel.status, 200); CHECK_EQ(Json::parse(cancel.body).at("truth").value("cls", ""), std::string("confirm"));
    const auto pre = f.post("/api/torrents/relocate/precheck", R"({"hashes":["HA","NOPE"],"location":"/new"})");
    CHECK_EQ(pre.status, 200);
    const auto prej = Json::parse(pre.body);
    CHECK_EQ(prej.at("truth").at("results").size(), 2U);
    CHECK_EQ(prej.at("truth").at("summary").at("blocked"), 2);
    Json gone_item;
    for (const auto& it : prej.at("truth").at("results")) {
        if (it.value("hash", "") == "NOPE") gone_item = it;
    }
    CHECK_EQ(gone_item.value("cls", ""), std::string("blocked"));
    CHECK_EQ(gone_item.at("reasons").at(0).value("gate", ""), std::string("gone"));
    const auto pre_add = f.post("/api/relocate/precheck-add", R"({"save_path":"/a","name":"n"})");
    CHECK_EQ(pre_add.status, 200); CHECK_EQ(Json::parse(pre_add.body).at("truth").value("cls", ""), std::string("ok"));
    CHECK_EQ(f.post("/api/relocate/cancel", R"({"job_id":"J1","confirm":true})").status, 404);
    const auto clear_done = f.post("/api/relocate/history/clear", R"({"confirm":true})");
    CHECK_EQ(clear_done.status, 200);
    const auto clrj = Json::parse(clear_done.body).at("truth");
    CHECK_EQ(clrj.value("cls", ""), std::string("cleared"));
    CHECK(clrj.contains("remaining"));
}

void test_relocate_cancel_terminal_guard() {
    Fixture f;
    auto rel = std::make_shared<auto_qb::contracts::ConfigView>();
    rel->relocate.enabled = true;
    f.deps.live_config->store(rel);
    auto_qb::relocate::RelocateState state;
    auto_qb::relocate::RelocateJob done;
    done.job_id = "done"; done.hashes = {"HA"}; done.mover = "HA";
    done.source = "/data/HA"; done.target = "/data/dst";
    done.phase = auto_qb::relocate::RelocateJobPhase::Completed; done.attempts = 1;
    auto_qb::relocate::RelocateJob failed;
    failed.job_id = "failed"; failed.hashes = {"HB"}; failed.mover = "HB";
    failed.source = "/data/HB"; failed.target = "/data/dst";
    failed.phase = auto_qb::relocate::RelocateJobPhase::Failed; failed.attempts = 1;
    state.jobs["done"] = done; state.jobs["failed"] = failed;
    f.relocate.apply_state(state);
    const auto r_done = auto_qb::app::execute_torrent_bulk_command(
        f.cmd("relocate_cancel", {{"job_id", "done"}, {"confirm", true}}), f.deps);
    CHECK_EQ(r_done.http_status, 400);
    CHECK_EQ(r_done.error_code, std::string("job_not_retryable"));
    const auto r_failed = auto_qb::app::execute_torrent_bulk_command(
        f.cmd("relocate_cancel", {{"job_id", "failed"}, {"confirm", true}}), f.deps);
    CHECK_EQ(r_failed.http_status, 400);
    CHECK_EQ(r_failed.error_code, std::string("job_not_retryable"));
}

void test_relocate_bulk_location_missing_targets() {
    Fixture f;
    auto rel = std::make_shared<auto_qb::contracts::ConfigView>();
    rel->relocate.enabled = true; f.deps.live_config->store(rel);
    // 缺失 hash 不静默过滤: 与其它 bulk 动作同契约回 400 missing_targets, truth 带出缺失数。
    const auto r = f.post("/api/torrents/bulk", R"({"hashes":["NOPE"],"action":"location","location":"/armed"})");
    CHECK_EQ(r.status, 400);
    const auto j = Json::parse(r.body);
    CHECK_EQ(j.value("error_code", ""), std::string("missing_targets"));
    CHECK_EQ(j.at("truth").at("missing").get<int>(), 1);
    CHECK_EQ(j.at("truth").at("missing_groups").get<int>(), 0);
}

void test_relocate_bulk_location_move_failed_502() {
    Fixture f;
    auto rel = std::make_shared<auto_qb::contracts::ConfigView>();
    rel->relocate.enabled = true; f.deps.live_config->store(rel);
    // 可注入失败的替身: qb 文件表报单文件, fs 报源目录/文件在, 搬移返回失败 -> move_failed。
    struct FakeQbRead : auto_qb::contracts::QbReadPort {
        auto_qb::contracts::SyncResult sync_maindata(std::int64_t, bool) override { return {}; }
        std::string webapi_version() override { return "2.11.4"; }
        std::vector<auto_qb::contracts::TorrentFile> torrents_files(const auto_qb::contracts::TorrentId&) override {
            return {{0, "Show/ep1.mkv", 100, 1.0, 0, false}};
        }
        std::vector<auto_qb::contracts::TrackerEntry> torrents_trackers(const auto_qb::contracts::TorrentId&) override { return {}; }
        std::vector<auto_qb::contracts::Torrent> torrents_info() override { return {}; }
    } fake_qb;
    struct FakeFs : auto_qb::relocate::RelocateFsPort {
        auto_qb::relocate::PathKind probe(const std::string& path) override {
            if (path.find("/data/dst") != std::string::npos) return auto_qb::relocate::PathKind::Missing;
            return path.find(".mkv") != std::string::npos ? auto_qb::relocate::PathKind::File
                                                           : auto_qb::relocate::PathKind::Directory;
        }
        std::vector<auto_qb::relocate::DirEntry> list(const std::string&) override { return {}; }
        std::optional<std::int64_t> free_space(const std::string&) override {
            return static_cast<std::int64_t>(1) << 30;
        }
        bool move_tree(const std::string&, const std::string&, std::string& error) override {
            error = "fs move failed";
            return false;
        }
        bool remove_empty_dirs(const std::string&) override { return true; }
    } fs;
    auto_qb::relocate::RelocateModule local_relocate(
        rel, f.store, f.writes, &fake_qb, &fs, nullptr, nullptr, &f.grouping);
    f.deps.relocate = &local_relocate;
    f.dispatcher.set_deps(f.deps);
    const auto r = f.post(
        "/api/torrents/bulk",
        R"({"hashes":["HD"],"action":"location","location":"/data/dst","confirm":true})");
    CHECK_EQ(r.status, 502);
    CHECK_EQ(Json::parse(r.body).value("error_code", ""), std::string("move_failed"));
}

void test_relocate_precheck_add_dir_scope_confirm() {
    Fixture f;
    auto rel = std::make_shared<auto_qb::contracts::ConfigView>();
    rel->relocate.enabled = true; f.deps.live_config->store(rel);
    auto_qb::relocate::RelocateState state;
    auto_qb::relocate::RelocateJob job;
    job.job_id = "J1"; job.hashes = {"HA"}; job.mover = "HA";
    job.source = "/scope"; job.target = "/dst";
    job.content_source = "/scope/Show"; job.content_target = "/dst/Show";
    job.form = "dir_alias";
    job.phase = auto_qb::relocate::RelocateJobPhase::Pending;
    state.jobs["J1"] = job;
    f.relocate.apply_state(state);
    // 目录别名作用域命中 -> confirm, actual_path 为 dst 侧镜像; 200 + truth.reasons。
    const auto r = f.post("/api/relocate/precheck-add", R"({"save_path":"/scope","name":"Show/sub"})");
    CHECK_EQ(r.status, 200);
    const auto truth = Json::parse(r.body).at("truth");
    CHECK_EQ(truth.value("cls", ""), std::string("confirm"));
    CHECK_EQ(truth.value("actual_path", ""), std::string("/dst/Show/sub"));
    CHECK_EQ(truth.at("reasons").at(0).value("gate", ""), std::string("alias_scope"));
}

void test_validation_and_gates() {
    Fixture f;
    auto rel = std::make_shared<auto_qb::contracts::ConfigView>();
    rel->web.skip_check_menu = true; rel->relocate.enabled = true;
    auto off = std::make_shared<auto_qb::contracts::ConfigView>();
    off->web.skip_check_menu = false; off->relocate.enabled = false;
    f.deps.live_config->store(rel);
    const std::vector<std::pair<std::string, std::string>> bad = {
        {"/api/torrents/HA/trackers/add", R"({"urls":"http://t"})"}, {"/api/torrents/HA/trackers/add", R"({"urls":[1]})"},
        {"/api/torrents/HA/trackers/add", R"({"urls":[]})"}, {"/api/torrents/HA/trackers/remove", R"({"url":123})"},
        {"/api/torrents/HA/files/priority", R"({"indices":"0","priority":1})"}, {"/api/torrents/HA/files/priority", R"({"indices":[-1],"priority":1})"},
        {"/api/torrents/HA/files/priority", R"({"indices":[0],"priority":2})"}, {"/api/torrents/HA/files/priority", R"({"indices":[0],"priority":9})"},
        {"/api/torrents/HA/files/priority", R"({"indices":[],"priority":1})"}, {"/api/torrents/HA/rename-fs", R"({"old_path":"","new_path":"b"})"},
        {"/api/torrents/HA/rename-fs", R"({"old_path":"a","new_path":"b","is_folder":"yes"})"}, {"/api/torrents/bulk", R"({"hashes":"HA","action":"pause"})"},
        {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"limits","up_limit":-1})"}, {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"limits"})"},
        {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"location"})"}, {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"pause","keys":"abc"})"},
        {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"pause","tags":"t"})"}, {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"unknown"})"},
        {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"add_tags"})"}, {"/api/torrents/bulk", R"([1,2])"},
        {"/api/torrents/bulk", "{broken"}, {"/api/torrents/add", R"({"files_b64":"abc"})"},
        {"/api/torrents/add", R"({"files_b64":["%%%"]})"}, {"/api/torrents/add", R"({"files_b64":["abc"]})"},
        {"/api/torrents/add", R"({})"}, {"/api/torrents/add", R"({"urls":["magnet:?x"],"paused":"yes"})"},
        {"/api/torrents/relocate/precheck", R"({"hashes":[],"location":"/x"})"}, {"/api/torrents/relocate/precheck", R"({"hashes":["HA"],"location":""})"},
        {"/api/relocate/precheck-add", R"({"save_path":"","name":"n"})"}, {"/api/relocate/cancel", R"({"job_id":""})"},
        {"/api/groups/ABCD/pause", ""},
        {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"pause","keys":null})"}, {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"pause","keys":[1,null]})"},
        {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"add_tags","tags":null})"}, {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"add_tags","tags":["a,b"]})"},
        {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"set_category","category":"c\nd"})"}, {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"location","location":"  "})"},
        {"/api/torrents/bulk", R"({"hashes":[1],"action":"pause"})"}, {"/api/torrents/add", R"({"urls":["magnet:?x\nhttp://evil"]})"},
        {"/api/torrents/add", R"({"urls":["ftp://x"]})"}, {"/api/torrents/add", R"({"urls":["magnet:?x"],"tags":["a,b"]})"},
        {"/api/torrents/add", R"({"urls":["magnet:?x"],"save_path":"/a\nb"})"}, {"/api/torrents/HA/trackers/add", R"({"urls":["u\nv"]})"},
        {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"pause","keys":[true]})"}, {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"pause","keys":[{}]})"},
        {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"limits","up_limit":true})"}, {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"limits","up_limit":"abc"})"},
        {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"limits","up_limit":1.5})"}, {"/api/torrents/bulk", R"({"hashes":["HC"],"action":"limits","dl_limit":99999999999999999999999})"},
        {"/api/torrents/add", R"({"files_b64":["=YQ="]})"}, {"/api/torrents/add", R"({"files_b64":["===="]})"},
        {"/api/torrents/add", R"({"files_b64":["YQ=A"]})"}, {"/api/torrents/add", R"({"urls":[""],"tags":[""," "],"save_path":"\u001f"})"},
    };
    for (const auto& [p, b] : bad) {
        const auto r = f.post(p, b);
        CHECK_EQ(r.status, 400);
        CHECK(Json::parse(r.body).contains("detail"));
    }
    for (const char* v : {R"({"hashes":["HC"],"action":"limits","up_limit":true})", R"({"hashes":["HC"],"action":"limits","up_limit":"abc"})",
                          R"({"hashes":["HC"],"action":"limits","up_limit":1.5})", R"({"hashes":["HC"],"action":"limits","dl_limit":99999999999999999999999})"})
        CHECK_EQ(Json::parse(f.post("/api/torrents/bulk", v).body).value("error_code", ""), std::string("invalid_number"));
    Json many = Json::array(); for (int i = 0; i < 51; ++i) many.push_back("AA==");
    CHECK_EQ(f.post("/api/torrents/add", Json{{"files_b64", many}}.dump()).status, 400);
    CHECK_EQ(f.post("/api/torrents/add", Json{{"files_b64", Json::array({std::string(15 * 1024 * 1024, 'A')})}}.dump()).status, 400);
    CHECK_EQ(f.post("/api/torrents/NOPE/trackers/add", R"({"urls":["u"]})").status, 404);
    CHECK_EQ(f.post("/api/groups/" + kStaleKey + "/pause", "").status, 404);
    CHECK_EQ(f.post("/api/groups/" + kStaleKey + "/delete", "").status, 404);
    CHECK_EQ(f.stub.count, 0U);
    // Partial-group gates: HA/HB share /data/HA (location gate applies with relocate off).
    const auto pg = Json::parse(f.post("/api/torrents/bulk", R"({"hashes":["HA"],"action":"delete","delete_files":true})").body);
    CHECK_EQ(pg.value("error_code", ""), std::string("partial_group"));
    CHECK(pg.value("detail", "").find("删除文件会破坏它们共享的文件(不可逆)") != std::string::npos);
    CHECK(pg.value("detail", "").find("未包含") != std::string::npos);
    CHECK_EQ(Json::parse(f.post("/api/torrents/HA/rename-fs", R"({"old_path":"a","new_path":"b"})").body).value("error_code", ""), std::string("partial_group"));
    CHECK_EQ(f.post("/api/torrents/bulk", R"({"hashes":["HA"],"action":"pause","keys":["ABCD"]})").status, 400);
    CHECK_EQ(f.post("/api/torrents/bulk", std::string(R"({"hashes":["HA"],"action":"pause","keys":[")") + kStaleKey + "\"]}").status, 404);
    CHECK_EQ(Json::parse(f.post("/api/torrents/bulk", std::string(R"({"hashes":["NOPE"],"action":"pause","keys":[")") + kGroupKey + "\"]}").body).value("error_code", ""), std::string("missing_targets"));
    CHECK_EQ(f.post("/api/torrents/bulk", R"({"hashes":["NOPE"],"action":"pause"})").status, 400);
    CHECK_EQ(f.post("/api/torrents/bulk", R"({"hashes":["HC","HC"],"action":"pause"})").status, 200);
    CHECK_EQ(f.stub.form("/api/v2/torrents/stop").at("hashes"), "HC");
    CHECK_EQ(f.post("/api/torrents/bulk", std::string(R"({"hashes":["HA","HB"],"action":"pause","keys":[")") + kGroupKey + "\"]}").status, 200);
    CHECK_EQ(f.stub.form("/api/v2/torrents/stop").at("hashes"), "HA|HB");
    const std::string gc_key = GroupingModule::group_short_key({"/data/GC", {}});
    const Json group_mix_del = {{"hashes", Json::array({"GC"})}, {"keys", Json::array({gc_key})}};
    Json del = group_mix_del; del["action"] = "delete"; del["delete_files"] = true;
    CHECK_EQ(f.post("/api/torrents/bulk", del.dump()).status, 200);
    CHECK_EQ(f.stub.form("/api/v2/torrents/delete").at("hashes"), "GC|GD");
    const auto mix = f.post("/api/torrents/bulk", R"({"hashes":["HC","NOPE"],"action":"pause"})");
    CHECK_EQ(mix.status, 400); const auto mj = Json::parse(mix.body);
    CHECK_EQ(mj.value("error_code", ""), std::string("missing_targets"));
    CHECK_EQ(mj.at("truth").value("deleted", -1), 1); CHECK_EQ(mj.at("truth").value("missing", -1), 1); CHECK_EQ(mj.at("truth").value("missing_groups", -1), 0);
    CHECK_EQ(f.stub.form("/api/v2/torrents/stop").at("hashes"), "HC");
    f.deps.live_config->store(off);
    CHECK_EQ(Json::parse(f.post("/api/torrents/bulk", R"({"hashes":["HA"],"action":"location","location":"/x"})").body).value("error_code", ""), std::string("partial_group"));
    CHECK_EQ(f.post("/api/torrents/bulk", R"({"hashes":["HA"],"action":"location","location":"/x","confirm":true})").status, 200);
    Json loc = Json{{"hashes", Json::array({"HA"})}, {"keys", Json::array({kGroupKey})}};
    loc["action"] = "location"; loc["location"] = "/x";
    CHECK_EQ(f.post("/api/torrents/bulk", loc.dump()).status, 200);
    CHECK_EQ(f.stub.form("/api/v2/torrents/setLocation").at("hashes"), "HA|HB");
    // 403 relocate gate (live hot reload) + 403 skip_check gate in bulk.
    for (const char* p : {"/api/torrents/relocate/precheck", "/api/relocate/precheck-add",
                          "/api/relocate/cancel", "/api/relocate/history/clear"}) {
        CHECK_EQ(f.post(p, R"({})").status, 403);
    }
    const auto skip = f.post("/api/torrents/bulk", R"({"hashes":["HC"],"action":"skip_check"})");
    CHECK_EQ(skip.status, 403); CHECK_EQ(Json::parse(skip.body).value("error_code", ""), std::string("skip_check_menu_disabled"));
    CHECK_EQ(f.processor.process(f.cmd("relocate_clear_history")).http_status, 403);
    f.deps.live_config->store(rel);
    // Whitelist, command errors, dependency/qB degradation.
    CHECK_EQ(f.processor.process(f.cmd("unknown_bulk_cmd")).http_status, 400);
    CHECK_EQ(f.processor.process(f.cmd("bulk_torrents", {{"action", "pause"}, {"hashes", Json::array({"HC"})}})).http_status, 200);
    CHECK_EQ(auto_qb::app::execute_torrent_bulk_command(f.cmd("unknown_bulk_cmd"), f.deps).http_status, 400);
    CHECK_EQ(auto_qb::app::execute_torrent_bulk_command(f.cmd("bulk_torrents", Json::array()), f.deps).http_status, 400);
    CHECK_EQ(auto_qb::app::execute_torrent_bulk_command(f.cmd("add_trackers", {{"hash", "NOPE"}}), f.deps).http_status, 404);
    const auto c_confirm = auto_qb::app::execute_torrent_bulk_command(f.cmd("relocate_clear_history", {{"confirm", false}}), f.deps);
    CHECK_EQ(c_confirm.http_status, 200); CHECK_EQ(c_confirm.result.at("truth").value("cls", ""), std::string("confirm"));
    const auto c_done = auto_qb::app::execute_torrent_bulk_command(f.cmd("relocate_clear_history", {{"confirm", true}}), f.deps);
    CHECK_EQ(c_done.http_status, 200); CHECK_EQ(c_done.result.at("truth").value("cls", ""), std::string("cleared"));
    Json many_files = Json::array(); for (int i = 0; i < 51; ++i) many_files.push_back("AA==");
    const std::vector<auto_qb::contracts::WebCommand> bad_add = {
        f.cmd("add_torrents", {{"files", "AA=="}}),
        f.cmd("add_torrents", {{"files", many_files}}),
        f.cmd("add_torrents", {{"files", Json::array({std::string(15 * 1024 * 1024, 'A')})}}),
        f.cmd("add_torrents", {{"files", Json::array({"%%%"})}}),
        f.cmd("add_torrents", {{"urls", Json::array({"ftp://x"})}}),
        f.cmd("add_torrents", {{"urls", Json::array({"magnet:?x"})}, {"tags", Json::array({"a,b"})}})};
    for (const auto& c : bad_add) CHECK_EQ(auto_qb::app::execute_torrent_bulk_command(c, f.deps).http_status, 400);
    auto no_qb = f.deps; no_qb.qb = nullptr;
    CHECK_EQ(auto_qb::app::execute_torrent_bulk_command(f.cmd("pause_group", {{"key", kGroupKey}}), no_qb).http_status, 503);
    CHECK_EQ(auto_qb::app::execute_torrent_bulk_command(
                 f.cmd("relocate_precheck", {{"hashes", Json::array({"HA"})}, {"location", "/x"}}), no_qb).http_status, 200);
    CHECK_EQ(auto_qb::app::execute_torrent_bulk_command(f.cmd("remove_tracker", {{"hash", "HA"}, {"url", "nope"}}), f.deps).http_status, 400);
    f.deps.live_config->store(rel);
    const auto& names = auto_qb::app::torrent_bulk_command_names();
    const int before = f.bulk_dispatched;
    for (const auto& name : names) CHECK(f.processor.process(f.cmd(name.c_str())).error_code != std::string("unsupported_command"));
    CHECK_EQ(f.bulk_dispatched - before, static_cast<int>(names.size()));
    f.stub.fail_writes = true;
    CHECK_EQ(f.post("/api/torrents/HA/trackers/add", R"({"urls":["u"]})").status, 502);
    // 批量停/起经写动作端口: receipt.error 不外抛, 路由按 502 qb_command_failed 收口, 不误报成功。
    const auto bp = f.post("/api/torrents/bulk", R"({"hashes":["HC"],"action":"pause"})");
    CHECK_EQ(bp.status, 502);
    CHECK_EQ(Json::parse(bp.body).value("error_code", ""), std::string("qb_command_failed"));
    // 装饰层标签动作同契约: receipt 非 ok 回 502, 不落库/不登记 own-write。
    const auto at = f.post("/api/torrents/bulk", R"({"hashes":["HT"],"action":"add_tags","tags":["T9"]})");
    CHECK_EQ(at.status, 502);
    CHECK_EQ(Json::parse(at.body).value("error_code", ""), std::string("qb_command_failed"));
    f.stub.fail_writes = false;
    f.deps.live_config->store(off);
    const auto grp_count = f.stub.count;
    f.deps.grouping = nullptr; f.dispatcher.set_deps(f.deps);
    const auto g503 = f.dispatch("/api/groups/" + kGroupKey + "/pause");
    CHECK_EQ(g503.status, 503); CHECK_EQ(Json::parse(g503.body).value("error_code", ""), std::string("grouping_unavailable"));
    const auto d503 = f.dispatch("/api/torrents/bulk", R"({"hashes":["HA"],"action":"delete","delete_files":true})");
    CHECK_EQ(d503.status, 503); CHECK_EQ(Json::parse(d503.body).value("error_code", ""), std::string("write_gate_unavailable"));
    const auto l503 = f.dispatch("/api/torrents/bulk", R"({"hashes":["HA"],"action":"location","location":"/x"})");
    CHECK_EQ(l503.status, 503); CHECK_EQ(Json::parse(l503.body).value("error_code", ""), std::string("write_gate_unavailable"));
    const auto r503 = f.dispatch("/api/torrents/HC/rename-fs", R"({"old_path":"a","new_path":"b"})");
    CHECK_EQ(r503.status, 503); CHECK_EQ(Json::parse(r503.body).value("error_code", ""), std::string("write_gate_unavailable"));
    CHECK_EQ(f.stub.count, grp_count);
    f.deps.web = nullptr; f.dispatcher.set_deps(f.deps);
    CHECK_EQ(Json::parse(f.dispatch("/api/torrents/bulk", R"({"hashes":["HC"],"action":"pause"})").body).value("code", ""), std::string("command_bridge_unavailable"));
}

void test_recheck_partial_and_ops_gate() {
    Fixture f;
    // recheck 失败分支: 500 → failed++ + fail_reasons + 400 bulk_recheck_partial。
    f.stub.fail_writes = true;
    const auto rc = f.post("/api/torrents/bulk", R"({"hashes":["HC"],"action":"recheck"})");
    CHECK_EQ(rc.status, 400);
    const auto rcj = Json::parse(rc.body);
    CHECK_EQ(rcj.value("error_code", ""), std::string("bulk_recheck_partial"));
    CHECK_EQ(rcj.at("truth").value("failed", -1), 1);
    CHECK_EQ(rcj.at("truth").at("fail_reasons").size(), 1U);
    f.stub.fail_writes = false;
    // 缺失 + 在途(checkingDL) 混合: 400 + error_code + fail_reasons 字段。
    const auto mix = f.post("/api/torrents/bulk", R"({"hashes":["HG","NOPE"],"action":"recheck"})");
    CHECK_EQ(mix.status, 400);
    const auto mj = Json::parse(mix.body);
    CHECK_EQ(mj.value("error_code", ""), std::string("bulk_recheck_partial"));
    CHECK_EQ(mj.at("truth").value("skipped", -1), 1);
    CHECK_EQ(mj.at("truth").value("missing", -1), 1);
    CHECK(mj.at("truth").contains("fail_reasons"));
    // ops 未接线 503: recheck 与 skip_check 两动作。
    auto no_ops = f.deps; no_ops.ops = nullptr;
    const auto gate_rc = auto_qb::app::execute_torrent_bulk_command(
        f.cmd("bulk_torrents", {{"action", "recheck"}, {"hashes", Json::array({"HC"})}}), no_ops);
    CHECK_EQ(gate_rc.http_status, 503);
    CHECK_EQ(gate_rc.error_code, std::string("ops_unavailable"));
    const auto gate_sk = auto_qb::app::execute_torrent_bulk_command(
        f.cmd("bulk_torrents", {{"action", "skip_check"}, {"hashes", Json::array({"HC"})}}), no_ops);
    CHECK_EQ(gate_sk.http_status, 503);
    CHECK_EQ(gate_sk.error_code, std::string("ops_unavailable"));
}

void test_skip_bulk_terminal_feedback() {
    Fixture f;
    f.ops_port.fail_add.insert("HF");
    const auto r = f.post("/api/torrents/bulk", R"({"hashes":["HC","HF"],"action":"skip_check"})");
    CHECK_EQ(r.status, 200);
    const auto j = Json::parse(r.body);
    const std::string cmd_id = j.at("cmd_id").get<std::string>();
    CHECK_EQ(j.at("truth").value("submitted", -1), 2);
    CHECK_EQ(j.at("truth").value("skipped", -1), 0);
    CHECK_EQ(j.at("truth").value("failed", -1), 0);
    // 推进相位机至终态: HC 成功, HF 在 add 阶段失败。
    for (int i = 0; i < 40; ++i) f.ops.advance_due(50, 20);
    // 主循环钩子: 轮询批量聚合, 落定后回写命令注册表并回收映射。
    f.skip_tracker.poll_and_complete(f.ops, [&](const std::string& id, const Json& receipt, const std::string& err) {
        f.web.commands().complete(id, receipt, err);
    });
    const auto res = f.web.commands().result_for(cmd_id);
    // 部分失败: 注册表终态 failed, 回执 502 + error_code, 口径与既有失败回执一致。
    CHECK_EQ(res.status, std::string("failed"));
    CHECK_EQ(res.result.value("http_status", 0), 502);
    CHECK_EQ(res.result.value("error_code", ""), std::string("skip_partial_failed"));
    CHECK_EQ(res.result.value("ok", true), false);
    const auto truth = res.result.at("truth");
    const auto summary = truth.at("summary");
    CHECK_EQ(summary.value("ok", -1), 1);
    CHECK_EQ(summary.value("failed", -1), 1);
    CHECK_EQ(truth.at("results").size(), 2U);
    // 映射已回收: 再轮询不再产生回执。
    bool sink_called = false;
    f.skip_tracker.poll_and_complete(f.ops, [&](const std::string&, const Json&, const std::string&) { sink_called = true; });
    CHECK(!sink_called);

    // 全成功批量: 终态 200 / completed / ok=true, 不带 error_code。
    Fixture f2;
    const auto r2 = f2.post("/api/torrents/bulk", R"({"hashes":["HC"],"action":"skip_check"})");
    CHECK_EQ(r2.status, 200);
    const auto j2 = Json::parse(r2.body);
    const std::string cmd_id2 = j2.at("cmd_id").get<std::string>();
    for (int i = 0; i < 40; ++i) f2.ops.advance_due(50, 20);
    f2.skip_tracker.poll_and_complete(f2.ops, [&](const std::string& id, const Json& receipt, const std::string& err) {
        f2.web.commands().complete(id, receipt, err);
    });
    const auto res2 = f2.web.commands().result_for(cmd_id2);
    CHECK_EQ(res2.status, std::string("completed"));
    CHECK_EQ(res2.result.value("http_status", 0), 200);
    CHECK_EQ(res2.result.value("ok", false), true);
    CHECK(!res2.result.contains("error_code"));
    CHECK_EQ(res2.result.at("truth").at("summary").value("failed", -1), 0);
}

bool contains_hash(const std::vector<std::string>& v, const std::string& h) {
    return std::find(v.begin(), v.end(), h) != v.end();
}

// 删除走写动作端口: 记录 hashes/delete_files, 不直连 qB; 回执失败 -> 502。
void test_delete_routed_through_writes() {
    Fixture f;
    RecordingWrites rw;
    rw.store = &f.store;
    f.deps.writes = &rw;

    const auto res = f.post("/api/torrents/bulk",
                            R"({"hashes":["HDEL"],"action":"delete","delete_files":false})");
    CHECK_EQ(res.status, 200);
    CHECK_EQ(rw.deletes.size(), 1U);
    CHECK(rw.deletes[0].hashes == std::vector<std::string>{"HDEL"});
    CHECK_EQ(rw.deletes[0].delete_files, false);
    // 路由未直连 qB 删除口, store 已摘除命中记录。
    CHECK(!f.stub.form("/api/v2/torrents/delete").count("hashes"));
    CHECK(!f.store.snapshot()->find("HDEL"));

    // 回执失败 -> 502。
    rw.fail = true;
    const auto res2 = f.post("/api/torrents/bulk",
                             R"({"hashes":["HM"],"action":"delete","delete_files":true})");
    CHECK_EQ(res2.status, 502);
    CHECK_EQ(Json::parse(res2.body).value("error_code", ""), std::string("qb_command_failed"));
}

// 缺失种子不进删除集(400 missing_targets 路径仍只删命中记录)。
void test_delete_missing_excluded() {
    Fixture f;
    RecordingWrites rw;
    rw.store = &f.store;
    f.deps.writes = &rw;
    const auto res = f.post("/api/torrents/bulk",
                            R"({"hashes":["HDEL","NOPE"],"action":"delete","delete_files":false})");
    CHECK_EQ(res.status, 400);
    CHECK_EQ(rw.deletes.size(), 1U);
    CHECK(rw.deletes[0].hashes == std::vector<std::string>{"HDEL"});
    const auto j = Json::parse(res.body);
    CHECK_EQ(j.at("truth").at("deleted"), 1);
    CHECK_EQ(j.at("truth").at("missing"), 1);
    CHECK_EQ(j.at("truth").at("missing_groups"), 0);
}

// df=true: 命中活动 job 时仅追加在册 mover, 同 job 其它成员不入集。
void test_delete_anchor_appends_mover_only() {
    Fixture f;
    RecordingWrites rw;
    rw.store = &f.store;
    f.deps.writes = &rw;
    auto rel = std::make_shared<auto_qb::contracts::ConfigView>();
    rel->relocate.enabled = true;
    f.deps.live_config->store(rel);
    auto_qb::contracts::SyncResult extra;
    extra.full_update = false;
    extra.torrents["HJ"] = rec("HJ", "/data/HJ");
    f.store.apply_sync(extra);

    auto_qb::relocate::RelocateState state;
    auto_qb::relocate::RelocateJob job;
    job.job_id = "j1";
    job.hashes = {"HDEL", "HM", "HJ"};
    job.mover = "HM";
    job.source = "/data/HM";
    job.target = "/data/dst";
    job.phase = auto_qb::relocate::RelocateJobPhase::Pending;
    job.attempts = 0;
    state.jobs["j1"] = job;
    f.relocate.apply_state(state);

    const auto res = f.post("/api/torrents/bulk",
                            R"({"hashes":["HDEL"],"action":"delete","delete_files":true})");
    CHECK_EQ(res.status, 200);
    CHECK_EQ(rw.deletes.size(), 1U);
    CHECK(contains_hash(rw.deletes[0].hashes, "HDEL"));
    CHECK(contains_hash(rw.deletes[0].hashes, "HM"));       // 在册 mover 追加
    CHECK(!contains_hash(rw.deletes[0].hashes, "HJ"));      // 同 job 其它成员不入集
}

// df=false: 守卫不展开, targets 保持原请求集。
void test_delete_no_anchor_when_keep_files() {
    Fixture f;
    RecordingWrites rw;
    rw.store = &f.store;
    f.deps.writes = &rw;
    auto rel = std::make_shared<auto_qb::contracts::ConfigView>();
    rel->relocate.enabled = true;
    f.deps.live_config->store(rel);

    auto_qb::relocate::RelocateState state;
    auto_qb::relocate::RelocateJob job;
    job.job_id = "j1";
    job.hashes = {"HDEL", "HM"};
    job.mover = "HM";
    job.source = "/data/HM";
    job.target = "/data/dst";
    job.phase = auto_qb::relocate::RelocateJobPhase::Pending;
    job.attempts = 0;
    state.jobs["j1"] = job;
    f.relocate.apply_state(state);

    const auto res = f.post("/api/torrents/bulk",
                            R"({"hashes":["HDEL"],"action":"delete","delete_files":false})");
    CHECK_EQ(res.status, 200);
    CHECK_EQ(rw.deletes.size(), 1U);
    CHECK(rw.deletes[0].hashes == std::vector<std::string>{"HDEL"});
    CHECK(!contains_hash(rw.deletes[0].hashes, "HM"));
}

// mover 已不在册(被摘)时不下发。
void test_delete_anchor_skips_mover_not_in_store() {
    Fixture f;
    RecordingWrites rw;
    rw.store = &f.store;
    f.deps.writes = &rw;
    auto rel = std::make_shared<auto_qb::contracts::ConfigView>();
    rel->relocate.enabled = true;
    f.deps.live_config->store(rel);

    auto_qb::relocate::RelocateState state;
    auto_qb::relocate::RelocateJob job;
    job.job_id = "j1";
    job.hashes = {"HDEL"};
    job.mover = "MISSING";
    job.source = "/data/HDEL";
    job.target = "/data/dst";
    job.phase = auto_qb::relocate::RelocateJobPhase::Pending;
    job.attempts = 0;
    state.jobs["j1"] = job;
    f.relocate.apply_state(state);

    const auto res = f.post("/api/torrents/bulk",
                            R"({"hashes":["HDEL"],"action":"delete","delete_files":true})");
    CHECK_EQ(res.status, 200);
    CHECK_EQ(rw.deletes.size(), 1U);
    CHECK(rw.deletes[0].hashes == std::vector<std::string>{"HDEL"});
}

// 组键/成员解析以模块索引为事实源; 模块缺位回落快照近似键不崩。
void test_group_index_is_module_source() {
    Fixture f;
    const auto snap = f.store.snapshot();
    // 把 HA 与 HC 登记到同一模块键; 快照近似分组按路径: HA/HB 同 /data/HA, HC 单独 /data/HC。
    auto_qb::grouping::GroupKey mk;
    mk.save_path = "/data/HA";
    mk.files = {"same.mkv"};
    f.grouping.explicit_group("HA", mk, {{"same.mkv", 1}}, false);
    f.grouping.explicit_group("HC", mk, {{"same.mkv", 1}}, false);

    const auto members_mod = auto_qb::app::snapshot_group_members(*snap, "HA", &f.grouping);
    const std::set<std::string> mod_set(members_mod.begin(), members_mod.end());
    const std::set<std::string> expect_mod{"HA", "HC"};
    CHECK(mod_set == expect_mod);
    CHECK(auto_qb::app::same_group_mapping(*snap, "HA", "HC", &f.grouping));
    CHECK(!auto_qb::app::same_group_mapping(*snap, "HA", "HB", &f.grouping));

    // 模块缺位回退快照近似: 按路径近似, 不崩。
    const auto members_fb = auto_qb::app::snapshot_group_members(*snap, "HA", nullptr);
    const std::set<std::string> fb_set(members_fb.begin(), members_fb.end());
    const std::set<std::string> expect_fb{"HA", "HB"};
    CHECK(fb_set == expect_fb);
    CHECK(auto_qb::app::same_group_mapping(*snap, "HA", "HB", nullptr));
}

}  // namespace

int main() {
    test_valid_routes();
    test_validation_and_gates();
    test_relocate_cancel_terminal_guard();
    test_relocate_bulk_location_missing_targets();
    test_relocate_bulk_location_move_failed_502();
    test_relocate_precheck_add_dir_scope_confirm();
    test_recheck_partial_and_ops_gate();
    test_skip_bulk_terminal_feedback();
    test_delete_routed_through_writes();
    test_delete_missing_excluded();
    test_delete_anchor_appends_mover_only();
    test_delete_no_anchor_when_keep_files();
    test_delete_anchor_skips_mover_not_in_store();
    test_group_index_is_module_source();
    return auto_qb::test::finish("web_routes_torrent_bulk");
}
