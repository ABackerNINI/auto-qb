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
#include <thread>
#include <vector>

#include "app.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/hr/bencode.hpp"
#include "auto_qb/platform/http_client.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/relocate/module.hpp"
#include "auto_qb/runtime/runtime.hpp"
#include "auto_qb/state_ledger/state.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/webui/module.hpp"
#include "auto_qb/write_actions/write_actions.hpp"
#include "web_routes.hpp"

namespace {

using Json = auto_qb::contracts::WebJson;
using auto_qb::contracts::HttpRequest;
using auto_qb::contracts::HttpResponse;

struct QbStub {
    httplib::Server server;
    std::thread thread;
    int port = 0;
    std::atomic<bool> fail_reads{false};
    std::atomic<bool> fail_writes{false};
    std::atomic<int> trackers_calls{0};
    std::atomic<int> files_calls{0};
    std::atomic<int> peers_calls{0};
    std::atomic<int> export_calls{0};
    std::mutex form_mutex;
    std::map<std::string, std::string> last_form;
    std::map<std::string, std::map<std::string, std::string>> forms_by_path;
    std::vector<std::string> write_paths;

    QbStub() {
        server.Get("/api/v2/torrents/trackers", [&](const httplib::Request&, httplib::Response& res) {
            ++trackers_calls;
            if (fail_reads) { res.status = 503; return; }
            res.set_content(
                R"([{"url":"https://pt.example/announce?passkey=sec","status":2},{"url":"[DHT]","status":0}])",
                "application/json");
        });
        server.Get("/api/v2/torrents/files", [&](const httplib::Request&, httplib::Response& res) {
            ++files_calls;
            if (fail_reads) { res.status = 503; return; }
            res.set_content(
                R"([{"index":0,"name":"a.mkv","size":10,"progress":1.0,"priority":1}])",
                "application/json");
        });
        server.Get("/api/v2/sync/torrentPeers", [&](const httplib::Request&, httplib::Response& res) {
            ++peers_calls;
            if (fail_reads) { res.status = 503; return; }
            res.set_content(
                R"({"rid":1,"full_update":true,"peers":{"1.2.3.4":{"client":"qB"}},"peers_removed":[]})",
                "application/json");
        });
        server.Get("/api/v2/torrents/export", [&](const httplib::Request&, httplib::Response& res) {
            ++export_calls;
            if (fail_reads) { res.status = 503; return; }
            res.set_content("TORRENT-DATA", "application/x-bittorrent");
        });
        server.Post("/api/v2/sync/maindata", [&](const httplib::Request&, httplib::Response& res) {
            res.set_content(R"({"rid":1,"full_update":false})", "application/json");
        });
        auto write = [&](const char* path) {
            server.Post(path, [&, path](const httplib::Request& req, httplib::Response& res) {
                {
                    std::lock_guard<std::mutex> lock(form_mutex);
                    last_form.clear();
                    for (const auto& [k, v] : req.params) last_form[k] = v;
                    forms_by_path[path] = last_form;
                    write_paths.emplace_back(path);
                }
                if (fail_writes) res.status = 500;
            });
        };
        for (const char* path : {
                 "/api/v2/torrents/createCategory",
                 "/api/v2/torrents/editCategory",
                 "/api/v2/torrents/removeCategories",
                 "/api/v2/torrents/createTags",
                 "/api/v2/torrents/deleteTags",
                 "/api/v2/transfer/setUploadLimit",
                 "/api/v2/transfer/setDownloadLimit",
                 "/api/v2/app/setPreferences",
                 "/api/v2/transfer/toggleSpeedLimitsMode"}) {
            write(path);
        }
        port = server.bind_to_any_port("127.0.0.1");
        if (port <= 0) throw std::runtime_error("qB stub bind failed");
        thread = std::thread([this] { server.listen_after_bind(); });
        server.wait_until_ready();
    }

    ~QbStub() {
        server.stop();
        if (thread.joinable()) thread.join();
    }

    std::map<std::string, std::string> form_snapshot() {
        std::lock_guard<std::mutex> lock(form_mutex);
        return last_form;
    }
    std::size_t write_count() {
        std::lock_guard<std::mutex> lock(form_mutex);
        return write_paths.size();
    }
    std::map<std::string, std::string> form_for(const std::string& path) {
        std::lock_guard<std::mutex> lock(form_mutex);
        const auto it = forms_by_path.find(path);
        return it == forms_by_path.end() ? std::map<std::string, std::string>{} : it->second;
    }
};

struct Fixture {
    auto_qb::test::ScopedTempDir temp{"auto-qb-web-routes-detail"};
    QbStub qb_stub;
    std::filesystem::path static_dir;
    auto_qb::qb_client::QbClient qb;
    auto_qb::torrent_store::TorrentStore store;
    auto_qb::sync_pipeline::StageBoard board;
    auto_qb::sync_pipeline::SyncPipeline sync;
    auto_qb::write_actions::WriteActions writes;
    auto_qb::webui::WebuiModule web;
    auto_qb::app::WebCommandProcessor processor;
    auto_qb::app::WebRouteDeps deps;
    auto_qb::app::WebRouteDispatcher dispatcher;

    Fixture()
        : static_dir(temp / "static"),
          qb(make_qb_config()),
          sync(qb, store, board),
          writes(qb, store),
          web(make_web_config(), make_read_model(), nullptr, make_web_options(),
              [](const std::string& host, int port) {
                  return std::make_unique<auto_qb::platform::HttpServer>(host, port);
              }),
          processor(std::make_shared<auto_qb::contracts::ConfigView>(),
                    nullptr, &web),
          deps(build_deps()),
          dispatcher(deps) {
        auto_qb::platform::HttpClient::clear_thread_cache();
        std::filesystem::create_directories(static_dir / "atlas");
        std::filesystem::create_directories(static_dir / "prism" / "assets");
        write_file(static_dir / "atlas" / "index.html", "<html>atlas __AQB_V__</html>");
        write_file(static_dir / "prism" / "index.html", "<html>prism __AQB_V__</html>");
        write_file(static_dir / "prism" / "assets" / "app.js", "console.log('prism');");

        auto_qb::contracts::Torrent record;
        record.id = "HA";
        record.hash_v1 = "HA";
        record.name = "My Show";
        record.num_seeds = 3;
        auto_qb::contracts::SyncResult seed;
        seed.full_update = true;
        seed.torrents["HA"] = std::move(record);
        store.apply_sync(seed);

        processor.set_domain_command_handler(
            [this](const auto_qb::contracts::WebCommand& command) {
                return auto_qb::app::execute_webui_domain_command(command, deps);
            });
        auto_qb::app::register_torrent_detail_routes(dispatcher);
        web.set_extension_handler(
            [this](const HttpRequest& request) { return dispatcher.handle(request); });
        const auto started = web.start(false);
        if (!started.ok) throw std::runtime_error("WebUI start failed: " + started.error);
        deps.runtime_post = [this] {
            auto_qb::app::drain_web_commands(web, processor);
        };
        dispatcher.set_deps(deps);
    }

    ~Fixture() {
        web.stop();
        auto_qb::platform::HttpClient::clear_thread_cache();
    }

    static void write_file(const std::filesystem::path& path, const std::string& body) {
        std::ofstream out(path, std::ios::binary | std::ios::trunc);
        out << body;
    }

    auto_qb::contracts::QbConfigView make_qb_config() {
        auto_qb::contracts::QbConfigView config;
        config.base_url = "http://127.0.0.1:" + std::to_string(qb_stub.port);
        config.api_key = "test-key";
        return config;
    }

    static auto_qb::contracts::WebConfigView make_web_config() {
        auto_qb::contracts::WebConfigView config;
        config.enabled = true;
        config.host = "127.0.0.1";
        config.port = 0;
        config.token = "secret-token";
        config.skip_local_verify = true;
        return config;
    }

    static std::shared_ptr<auto_qb::contracts::WebReadModelPort> make_read_model() {
        auto model = std::make_shared<auto_qb::webui::StaticWebReadModel>();
        model->set_state(Json{{"status", Json::object()}});
        return model;
    }

    auto_qb::webui::WebRuntimeOptions make_web_options() {
        auto_qb::webui::WebRuntimeOptions options;
        options.static_dir = static_dir.string();
        options.max_stream_lifetime_seconds = 0.2;
        return options;
    }

    auto_qb::app::WebRouteDeps build_deps() {
        auto_qb::app::WebRouteDeps built;
        built.qb = &qb;
        built.store = &store;
        built.sync = &sync;
        built.writes = &writes;
        built.web = &web;
        built.processor = &processor;
        built.config = std::make_shared<auto_qb::contracts::ConfigView>();
        built.monotonic_now = [] {
            return std::chrono::duration<double>(
                       std::chrono::steady_clock::now().time_since_epoch())
                .count();
        };
        built.command_timeout = std::chrono::milliseconds(120);
        return built;
    }

    HttpResponse call(const std::string& method,
                      const std::string& path,
                      const std::string& body = "",
                      const httplib::Headers& headers = {}) {
        httplib::Client client("127.0.0.1", web.port());
        client.set_connection_timeout(1, 0);
        client.set_read_timeout(3, 0);
        client.set_compress(false);
        httplib::Result result;
        if (method == "GET") result = client.Get(path, headers);
        else if (method == "HEAD") result = client.Head(path, headers);
        else if (method == "POST") result = client.Post(path, headers, body, "application/json");
        if (!result) throw std::runtime_error("HTTP request failed: " + method + " " + path);
        HttpResponse out;
        out.status = result->status;
        out.body = result->body;
        for (const auto& [key, value] : result->headers) out.headers[key] = value;
        return out;
    }
};

std::string header(const std::map<std::string, std::string>& headers,
                   const std::string& key) {
    const auto it = headers.find(key);
    return it == headers.end() ? std::string() : it->second;
}

void test_dispatcher_501_fallback() {
    Fixture fixture;
    auto_qb::app::WebRouteDispatcher empty(fixture.deps);
    HttpRequest request;
    request.method = "GET";
    request.path = "/api/not-mapped";
    const auto response = empty.handle(request);
    CHECK_EQ(response.status, 501);
    const auto body = Json::parse(response.body);
    CHECK_EQ(body.value("code", ""), std::string("write_route_not_implemented"));
    CHECK_EQ(body.value("supported", true), false);
    CHECK_EQ(body.value("enqueued", true), false);
    CHECK_EQ(body.value("command", ""), std::string("GET /api/not-mapped"));
}

void test_torrent_detail_reads() {
    Fixture fixture;

    const auto detail = fixture.call("GET", "/api/torrents/HA");
    CHECK_EQ(detail.status, 200);
    const auto torrent = Json::parse(detail.body).at("torrent");
    CHECK_EQ(torrent.value("hash", ""), std::string("HA"));
    CHECK_EQ(torrent.value("name", ""), std::string("My Show"));
    CHECK_EQ(torrent.value("num_seeds", 0), 3);
    CHECK_EQ(torrent.value("site", ""), std::string("Unknown"));
    CHECK_EQ(torrent.value("infohash_v1", ""), std::string("HA"));
    CHECK(torrent.contains("hr_triggered"));
    CHECK(torrent.contains("relocate"));

    const auto trackers = fixture.call("GET", "/api/torrents/HA/trackers");
    CHECK_EQ(trackers.status, 200);
    const auto tracker_rows = Json::parse(trackers.body);
    CHECK_EQ(tracker_rows.size(), 2U);
    // Python hashlib.sha256(b"sec").hexdigest()[:16], pinned against C++ mask.
    CHECK_EQ(tracker_rows[0].at("url").get<std::string>(),
             std::string("https://pt.example/announce?passkey=add93534eeb46380"));
    CHECK_EQ(tracker_rows[1].at("url").get<std::string>(), std::string("[DHT]"));

    const auto files = fixture.call("GET", "/api/torrents/HA/files");
    CHECK_EQ(files.status, 200);
    CHECK_EQ(Json::parse(files.body)[0].value("name", ""), std::string("a.mkv"));

    const auto peers = fixture.call("GET", "/api/torrents/HA/peers");
    CHECK_EQ(peers.status, 200);
    CHECK_EQ(Json::parse(peers.body).value("full_update", false), true);

    const auto exported = fixture.call("GET", "/api/torrents/HA/export");
    CHECK_EQ(exported.status, 200);
    CHECK_EQ(exported.body, std::string("TORRENT-DATA"));
    CHECK_EQ(header(exported.headers, "Content-Type"),
             std::string("application/x-bittorrent"));
    const auto disposition = header(exported.headers, "Content-Disposition");
    CHECK(disposition.find("attachment; filename=\"My Show.torrent\"") != std::string::npos);
    CHECK(disposition.find("filename*=UTF-8''My%20Show.torrent") != std::string::npos);

    // Empty / unknown hash -> 404 (before qB check).
    for (const char* path : {"/api/torrents/NOPE", "/api/torrents/NOPE/trackers",
                             "/api/torrents/NOPE/files", "/api/torrents/NOPE/peers",
                             "/api/torrents/NOPE/export"}) {
        const auto missing = fixture.call("GET", path);
        CHECK_EQ(missing.status, 404);
        CHECK_EQ(Json::parse(missing.body).value("detail", ""), std::string("种子不存在"));
    }

    // Short TTL cache: second read within the window hits cache, not qB.
    const int trackers_before = fixture.qb_stub.trackers_calls.load();
    CHECK_EQ(fixture.call("GET", "/api/torrents/HA/trackers").status, 200);
    CHECK_EQ(fixture.qb_stub.trackers_calls.load(), trackers_before);

    // qB failure after cache invalidation -> 503 (no fabricated cached values).
    fixture.deps.cache->invalidate();
    fixture.qb_stub.fail_reads = true;
    for (const char* path : {"/api/torrents/HA/trackers", "/api/torrents/HA/files",
                             "/api/torrents/HA/peers", "/api/torrents/HA/export"}) {
        const auto unavailable = fixture.call("GET", path);
        CHECK_EQ(unavailable.status, 503);
        CHECK_EQ(Json::parse(unavailable.body).value("detail", ""), std::string("qB 未连接"));
    }
}

// R6b: 详情段 relocate 与列表成员视图同一投影口径: foreign B 条目出 foreign_member 片段;
// 闸逐拍实时(live_config 热切换), 闸关回落 null。
void test_torrent_detail_relocate_projection() {
    Fixture fixture;
    auto_qb::relocate::RelocateModule module;
    auto_qb::relocate::RelocateState st;
    auto_qb::relocate::ForeignNotifiedEntry entry;
    entry.root = "C:/old";
    entry.kind = "B";
    entry.job_id = "jB";
    entry.phase = "moving";
    entry.location = "C:/old";
    entry.first_seen = 12.5;
    st.foreign_notified["HA"] = entry;
    module.apply_state(st);

    fixture.deps.relocate = &module;
    fixture.deps.live_config = std::make_shared<
        std::atomic<std::shared_ptr<const auto_qb::contracts::ConfigView>>>(
        fixture.deps.config);
    fixture.dispatcher.set_deps(fixture.deps);

    // 闸开(live_config 热值): 详情段出 foreign 片段。
    auto on = std::const_pointer_cast<auto_qb::contracts::ConfigView>(
        fixture.deps.config);
    on->relocate.enabled = true;
    fixture.deps.live_config->store(on);

    const auto detail = fixture.call("GET", "/api/torrents/HA");
    CHECK_EQ(detail.status, 200);
    const auto torrent = Json::parse(detail.body).at("torrent");
    const auto rel = torrent.at("relocate");
    CHECK(rel.is_object());
    CHECK_EQ(rel.at("state").get<std::string>(), "foreign");
    CHECK_EQ(rel.at("kind").get<std::string>(), "B");
    CHECK_EQ(rel.at("src").get<std::string>(), "C:/old");
    CHECK_EQ(rel.at("dst").get<std::string>(), "C:/old");
    CHECK_EQ(rel.at("first_seen").get<double>(), 12.5);
    CHECK(!rel.at("expired").get<bool>());

    // 闸关(live_config 换值, 不重建 dispatcher): foreign 回落 null。
    auto off = std::const_pointer_cast<auto_qb::contracts::ConfigView>(
        fixture.deps.config);
    off->relocate.enabled = false;
    fixture.deps.live_config->store(off);
    const auto gated = fixture.call("GET", "/api/torrents/HA");
    CHECK(Json::parse(gated.body).at("torrent").at("relocate").is_null());
}

void test_content_disposition_and_mask_helpers() {
    CHECK_EQ(auto_qb::app::content_disposition("我的种子/第一季", "HB", "torrent"),
             std::string("attachment; filename=\"HB.torrent\"; "
                         "filename*=UTF-8''%E6%88%91%E7%9A%84%E7%A7%8D%E5%AD%90_"
                         "%E7%AC%AC%E4%B8%80%E5%AD%A3.torrent"));
    CHECK_EQ(auto_qb::app::content_disposition("Show\"S01", "HA", "torrent"),
             std::string("attachment; filename=\"ShowS01.torrent\"; "
                         "filename*=UTF-8''ShowS01.torrent"));
    CHECK_EQ(auto_qb::app::mask_tracker_url("** [DHT]"), std::string("** [DHT]"));
    CHECK_EQ(auto_qb::app::mask_tracker_url("udp://u:p@pt.example:1337/announce?passkey=sec"),
             std::string("udp://pt.example:1337/announce?passkey=" +
                         auto_qb::hr::sha256_hex("sec").substr(0, 16)));
    CHECK_EQ(auto_qb::app::mask_tracker_url("   "), std::string("<invalid-url>"));
}

void test_torrent_detail_write_validation() {
    Fixture fixture;
    const std::vector<std::pair<const char*, const char*>> bad_cases = {
        {"/api/categories", R"({"name":"  "})"},
        {"/api/categories/edit", R"({})"},
        {"/api/categories/remove", R"({"names":[]})"},
        {"/api/tags", R"({"tags":[]})"},
        {"/api/tags/remove", R"({"tags":["  "]})"},
        {"/api/speed/override", R"({"upload_kib":"abc"})"},
        {"/api/speed/alt", R"({"download_kib":"abc"})"},
        {"/api/speed/override", R"({"upload_kib":-1})"},
        {"/api/speed/alt", R"({"download_kib":-5})"},
        {"/api/categories", R"({broken-json)"},
        {"/api/categories", R"([1,2])"},
    };
    for (const auto& [path, body] : bad_cases) {
        const auto response = fixture.call("POST", path, body);
        CHECK_EQ(response.status, 400);
        CHECK(Json::parse(response.body).contains("detail"));
    }
    // Valid empty body defaults for speed routes; category/tags still 400.
    CHECK_EQ(fixture.call("POST", "/api/categories", "").status, 400);
    CHECK_EQ(fixture.call("POST", "/api/tags", "").status, 400);
    CHECK_EQ(fixture.call("POST", "/api/speed/override", "").status, 200);
    CHECK_EQ(fixture.call("POST", "/api/speed/alt", "").status, 200);
    // 0/0 override sends both upload and download endpoints; alt sends one
    // setPreferences call -> 3 qB writes total.
    CHECK_EQ(fixture.qb_stub.write_count(), 3U);
}

void test_sync_bridge_write_truth_and_degradation() {
    Fixture fixture;

    const auto created = fixture.call(
        "POST", "/api/categories", R"({"name":" Movies ","save_path":"/data/movies"})");
    CHECK_EQ(created.status, 200);
    const auto created_body = Json::parse(created.body);
    CHECK_EQ(created_body.value("ok", false), true);
    CHECK_EQ(created_body.value("queued", false), true);
    CHECK(created_body.contains("cmd_id"));
    CHECK_EQ(created_body.value("created", ""), std::string("Movies"));
    CHECK_EQ(fixture.qb_stub.form_snapshot().at("category"), std::string("Movies"));
    CHECK_EQ(fixture.qb_stub.form_snapshot().at("save_path"), std::string("/data/movies"));
    CHECK(fixture.store.all_categories().count("Movies") == 1);

    CHECK_EQ(fixture.call("POST", "/api/categories/edit",
                          R"({"name":"Movies","save_path":"/data/m2"})").status, 200);
    CHECK_EQ(fixture.qb_stub.form_snapshot().at("save_path"), std::string("/data/m2"));
    CHECK_EQ(fixture.store.category_paths().at("Movies"), std::string("/data/m2"));

    CHECK_EQ(fixture.call("POST", "/api/categories/remove",
                          R"({"names":["Movies"]})").status, 200);
    CHECK_EQ(fixture.qb_stub.form_snapshot().at("categories"), std::string("Movies"));
    CHECK_EQ(fixture.store.all_categories().count("Movies"), 0U);

    const auto tags = fixture.call("POST", "/api/tags", R"({"tags":[" tag1 ","tag2"]})");
    CHECK_EQ(tags.status, 200);
    CHECK_EQ(Json::parse(tags.body).at("created").size(), 2U);
    CHECK_EQ(fixture.qb_stub.form_snapshot().at("tags"), std::string("tag1,tag2"));
    CHECK_EQ(fixture.store.all_tags().count("tag1"), 1U);

    CHECK_EQ(fixture.call("POST", "/api/tags/remove", R"({"tags":["tag1"]})").status, 200);
    CHECK_EQ(fixture.qb_stub.form_snapshot().at("tags"), std::string("tag1"));
    CHECK_EQ(fixture.store.all_tags().count("tag1"), 0U);

    const auto override_resp = fixture.call("POST", "/api/speed/override",
                                            R"({"upload_kib":"512","download_kib":1024})");
    CHECK_EQ(override_resp.status, 200);
    CHECK_EQ(Json::parse(override_resp.body).value("upload_kib", 0), 512);
    CHECK_EQ(fixture.qb_stub.form_for("/api/v2/transfer/setUploadLimit").at("limit"),
             std::string("524288"));
    CHECK_EQ(fixture.qb_stub.form_for("/api/v2/transfer/setDownloadLimit").at("limit"),
             std::string("1048576"));

    CHECK_EQ(fixture.call("POST", "/api/speed/alt",
                          R"({"upload_kib":256,"download_kib":0})").status, 200);
    CHECK_EQ(fixture.qb_stub.form_for("/api/v2/app/setPreferences").at("json"),
             std::string(R"({"alt_up_limit":262144,"alt_dl_limit":0})"));

    CHECK_EQ(fixture.call("POST", "/api/speed/alt/toggle", R"({})").status, 200);
    CHECK_EQ(Json::parse(fixture.call("POST", "/api/speed/alt/toggle", R"({})").body)
                 .value("toggled", false), true);

    // qB write failure -> honest 502 (no fake success / no 501 or 202).
    fixture.qb_stub.fail_writes = true;
    const auto failed = fixture.call("POST", "/api/categories", R"({"name":"Broken"})");
    CHECK_EQ(failed.status, 502);
    const auto failed_body = Json::parse(failed.body);
    CHECK_EQ(failed_body.value("ok", true), false);
    CHECK_EQ(failed_body.value("error_code", ""), std::string("qb_command_failed"));
    CHECK(failed_body.contains("detail"));
    CHECK_EQ(fixture.store.all_categories().count("Broken"), 0U);

    // Timeout: runtime_post does not drain -> 504, receipt stays queued.
    fixture.qb_stub.fail_writes = false;
    auto_qb::app::WebRouteDeps stalled = fixture.deps;
    stalled.runtime_post = [] {};
    stalled.command_timeout = std::chrono::milliseconds(60);
    const auto timeout = auto_qb::app::dispatch_web_write(
        stalled, "speed_alt_toggle", Json::object());
    CHECK_EQ(timeout.status, 504);
    CHECK_EQ(Json::parse(timeout.body).value("code", ""), std::string("command_timeout"));

    // Missing bridge -> 503, no command submitted.
    auto_qb::app::WebRouteDeps unbridged = fixture.deps;
    unbridged.runtime_post = nullptr;
    const auto before = fixture.qb_stub.write_count();
    const auto unavailable = auto_qb::app::dispatch_web_write(
        unbridged, "speed_alt_toggle", Json::object());
    CHECK_EQ(unavailable.status, 503);
    CHECK_EQ(Json::parse(unavailable.body).value("code", ""),
             std::string("command_bridge_unavailable"));
    CHECK_EQ(fixture.qb_stub.write_count(), before);
}

void test_static_redirects_parity() {
    Fixture fixture;
    const auto root = fixture.call("GET", "/");
    CHECK_EQ(root.status, 307);
    CHECK_EQ(header(root.headers, "Location"), std::string("/atlas/"));

    const auto remembered = fixture.call("GET", "/", "", {{"Cookie", "autoqb_ui=prism"}});
    CHECK_EQ(remembered.status, 307);
    CHECK_EQ(header(remembered.headers, "Location"), std::string("/prism/"));

    const auto invalid_cookie =
        fixture.call("GET", "/", "", {{"Cookie", "autoqb_ui=../evil"}});
    CHECK_EQ(invalid_cookie.status, 307);
    CHECK_EQ(header(invalid_cookie.headers, "Location"), std::string("/atlas/"));

    const auto newui = fixture.call("GET", "/newui");
    CHECK_EQ(newui.status, 307);
    CHECK_EQ(header(newui.headers, "Location"), std::string("/prism/"));

    const auto newui_rest = fixture.call("GET", "/newui/assets/app.js");
    CHECK_EQ(newui_rest.status, 307);
    CHECK_EQ(header(newui_rest.headers, "Location"), std::string("/prism/assets/app.js"));

    const auto head_root = fixture.call("HEAD", "/");
    CHECK_EQ(head_root.status, 307);
    CHECK_EQ(header(head_root.headers, "Location"), std::string("/atlas/"));
    CHECK(head_root.body.empty());

    const auto atlas = fixture.call("GET", "/atlas/");
    CHECK_EQ(atlas.status, 200);
    CHECK(atlas.body.find("__AQB_V__") == std::string::npos);
    CHECK_EQ(header(atlas.headers, "Cache-Control"), std::string("no-cache"));
}

void test_runtime_post_bridge_wakes_real_loop() {
    Fixture fixture;
    auto config = std::make_shared<auto_qb::contracts::ConfigView>();
    auto runtime_config = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
    runtime_config->main_tick = 0.01;
    runtime_config->sync_interval = 3600.0;
    runtime_config->state_save_interval = 0.0;
    config->runtime = runtime_config;
    auto_qb::state_ledger::StateLedger state(fixture.temp / "loop-state.json");
    auto_qb::runtime::Runtime runtime(config, fixture.sync, state);

    std::atomic<bool> ready{false};
    std::atomic<bool> wrong_thread{false};
    std::atomic<int> domain_calls{0};
    std::thread::id loop_thread;
    fixture.processor.set_domain_command_handler(
        [&](const auto_qb::contracts::WebCommand& command) {
            ++domain_calls;
            if (std::this_thread::get_id() != loop_thread) wrong_thread.store(true);
            return auto_qb::app::execute_webui_domain_command(command, fixture.deps);
        });
    std::thread runner([&] {
        runtime.post([&] {
            loop_thread = std::this_thread::get_id();
            ready.store(true);
        });
        runtime.run(-1, false);
    });
    for (int i = 0; i < 200 && !ready.load(); ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    if (!ready.load()) runtime.stop();

    fixture.deps.runtime_post = [&] {
        runtime.post([&] {
            auto_qb::app::drain_web_commands(fixture.web, fixture.processor);
        });
    };
    fixture.dispatcher.set_deps(fixture.deps);

    const auto created = fixture.call(
        "POST", "/api/categories", R"({"name":"FromLoop"})");
    CHECK_EQ(created.status, 200);
    CHECK_EQ(Json::parse(created.body).value("created", ""), std::string("FromLoop"));
    CHECK_EQ(fixture.qb_stub.form_for("/api/v2/torrents/createCategory").at("category"),
             std::string("FromLoop"));
    CHECK_EQ(domain_calls.load(), 1);
    CHECK(!wrong_thread.load());
    runtime.stop();
    runner.join();
}

void test_write_cache_invalidation_semantics() {
    Fixture fixture;
    CHECK_EQ(fixture.call("GET", "/api/torrents/HA/trackers").status, 200);
    int calls = fixture.qb_stub.trackers_calls.load();
    CHECK_EQ(fixture.call("GET", "/api/torrents/HA/trackers").status, 200);
    CHECK_EQ(fixture.qb_stub.trackers_calls.load(), calls);

    // Successful write invalidates the cached GET responses.
    CHECK_EQ(fixture.call("POST", "/api/categories",
                          R"({"name":"Invalidates"})").status, 200);
    CHECK_EQ(fixture.call("GET", "/api/torrents/HA/trackers").status, 200);
    CHECK_EQ(fixture.qb_stub.trackers_calls.load(), calls + 1);

    // Failed write keeps the cache.
    calls = fixture.qb_stub.trackers_calls.load();
    fixture.qb_stub.fail_writes = true;
    CHECK_EQ(fixture.call("POST", "/api/categories",
                          R"({"name":"Broken"})").status, 502);
    CHECK_EQ(fixture.call("GET", "/api/torrents/HA/trackers").status, 200);
    CHECK_EQ(fixture.qb_stub.trackers_calls.load(), calls);
    fixture.qb_stub.fail_writes = false;

    // Timed-out write keeps the cache as well.
    fixture.deps.cache->invalidate();
    CHECK_EQ(fixture.call("GET", "/api/torrents/HA/trackers").status, 200);
    calls = fixture.qb_stub.trackers_calls.load();
    auto_qb::app::WebRouteDeps stalled = fixture.deps;
    stalled.runtime_post = [] {};
    stalled.command_timeout = std::chrono::milliseconds(40);
    CHECK_EQ(auto_qb::app::dispatch_web_write(
                 stalled, "speed_alt_toggle", Json::object()).status, 504);
    CHECK_EQ(fixture.call("GET", "/api/torrents/HA/trackers").status, 200);
    CHECK_EQ(fixture.qb_stub.trackers_calls.load(), calls);
}

void test_dispatcher_direct_get_and_empty_params() {
    Fixture fixture;
    HttpRequest request;
    request.method = "GET";
    request.path = "/api/torrents/HA";
    CHECK(request.path_params.empty());
    const auto response = fixture.dispatcher.handle(request);
    CHECK_EQ(response.status, 200);
    CHECK_EQ(Json::parse(response.body).at("torrent").value("hash", ""),
             std::string("HA"));

    request.path = "/api/torrents/";
    CHECK_EQ(fixture.dispatcher.handle(request).status, 501);

    auto_qb::app::WebRouteDispatcher literal(fixture.deps);
    literal.add("GET", "/api/torrents/HA",
                [](const HttpRequest& req, const auto_qb::app::WebRouteDeps&) {
                    if (req.path_params.empty()) {
                        return auto_qb::app::route_error_response(
                            400, "缺少种子哈希参数", "missing_hash");
                    }
                    return auto_qb::app::route_error_response(404, "unexpected");
                });
    CHECK_EQ(literal.handle(request).status, 501);
    request.path = "/api/torrents/HA";
    CHECK_EQ(literal.handle(request).status, 400);
}

void test_multi_category_and_tag_separator_contract() {
    Fixture fixture;
    CHECK_EQ(fixture.call("POST", "/api/categories/remove",
                          R"({"names":["C1"," C2 "]})").status, 200);
    CHECK_EQ(fixture.qb_stub.form_for("/api/v2/torrents/removeCategories").at("categories"),
             std::string("C1\nC2"));
    CHECK_EQ(fixture.store.all_categories().count("C1"), 0U);
    CHECK_EQ(fixture.store.all_categories().count("C2"), 0U);

    CHECK_EQ(fixture.call("POST", "/api/tags",
                          R"({"tags":[" t1 ","t2","t3"]})").status, 200);
    CHECK_EQ(fixture.qb_stub.form_for("/api/v2/torrents/createTags").at("tags"),
             std::string("t1,t2,t3"));
    for (const char* tag : {"t1", "t2", "t3"}) {
        CHECK_EQ(fixture.store.all_tags().count(tag), 1U);
    }

    CHECK_EQ(fixture.call("POST", "/api/tags/remove",
                          R"({"tags":["t1","t2"]})").status, 200);
    CHECK_EQ(fixture.qb_stub.form_for("/api/v2/torrents/deleteTags").at("tags"),
             std::string("t1,t2"));
    CHECK_EQ(fixture.store.all_tags().count("t1"), 0U);
    CHECK_EQ(fixture.store.all_tags().count("t2"), 0U);
    CHECK_EQ(fixture.store.all_tags().count("t3"), 1U);

    const auto before = fixture.qb_stub.write_count();
    for (const auto& [path, body] : {
             std::pair<const char*, const char*>{
                 "/api/categories/remove", R"({"names":["C1\nC3"]})"},
             std::pair<const char*, const char*>{
                 "/api/tags", R"({"tags":["t1,t2"]})"},
             std::pair<const char*, const char*>{
                 "/api/categories", R"({"name":"Bad\nName"})"}}) {
        CHECK_EQ(fixture.call("POST", path, body).status, 400);
    }
    CHECK_EQ(fixture.qb_stub.write_count(), before);
}

void test_domain_command_and_bridge_negative_cases() {
    Fixture fixture;
    auto_qb::contracts::WebCommand command;
    command.type = "create_category";
    command.payload = {{"name", "N1"}};

    auto_qb::app::WebRouteDeps no_qb = fixture.deps;
    no_qb.qb = nullptr;
    const auto missing_qb = auto_qb::app::execute_webui_domain_command(command, no_qb);
    CHECK_EQ(missing_qb.http_status, 503);
    CHECK_EQ(missing_qb.error_code, std::string("qb_unavailable"));

    auto_qb::app::WebRouteDeps no_store = fixture.deps;
    no_store.store = nullptr;
    const auto missing_store = auto_qb::app::execute_webui_domain_command(command, no_store);
    CHECK_EQ(missing_store.http_status, 503);
    CHECK_EQ(missing_store.error_code, std::string("qb_unavailable"));

    auto_qb::contracts::WebCommand unknown;
    unknown.type = "totally_unknown";
    unknown.payload = Json::object();
    const auto unsupported = auto_qb::app::execute_webui_domain_command(unknown, fixture.deps);
    CHECK_EQ(unsupported.http_status, 400);
    CHECK_EQ(unsupported.error_code, std::string("unsupported_command"));

    // Non-object payloads and non-string fields are 400, never 502 (F20).
    const auto before_invalid = fixture.qb_stub.write_count();
    auto_qb::contracts::WebCommand malformed;
    malformed.type = "create_category";
    malformed.payload = Json::array({1, 2});
    auto invalid = auto_qb::app::execute_webui_domain_command(malformed, fixture.deps);
    CHECK_EQ(invalid.http_status, 400);
    CHECK_EQ(invalid.error_code, std::string("invalid_payload"));
    malformed.payload = {{"name", Json::object()}};
    invalid = auto_qb::app::execute_webui_domain_command(malformed, fixture.deps);
    CHECK_EQ(invalid.http_status, 400);
    CHECK_EQ(invalid.error_code, std::string("invalid_payload"));
    malformed.payload = {{"name", "ok"}, {"save_path", 42}};
    invalid = auto_qb::app::execute_webui_domain_command(malformed, fixture.deps);
    CHECK_EQ(invalid.http_status, 400);
    CHECK_EQ(invalid.error_code, std::string("invalid_payload"));

    // Missing speed fields must not silently become 0/0 (unlimited) (F21).
    auto_qb::contracts::WebCommand speed;
    speed.type = "speed_override";
    speed.payload = Json::object();
    invalid = auto_qb::app::execute_webui_domain_command(speed, fixture.deps);
    CHECK_EQ(invalid.http_status, 400);
    CHECK_EQ(invalid.error_code, std::string("missing_speed_limit"));
    CHECK_EQ(fixture.qb_stub.write_count(), before_invalid);
    speed.payload = {{"upload_kib", 0}, {"download_kib", 0}};
    const auto explicit_zero =
        auto_qb::app::execute_webui_domain_command(speed, fixture.deps);
    CHECK_EQ(explicit_zero.http_status, 200);

    auto_qb::app::WebRouteDeps throwing = fixture.deps;
    throwing.runtime_post = [] { throw std::runtime_error("loop unavailable"); };
    throwing.command_timeout = std::chrono::milliseconds(40);
    const auto before = fixture.qb_stub.write_count();
    const auto response = auto_qb::app::dispatch_web_write(
        throwing, "create_category", {{"name", "Ghost"}});
    CHECK_EQ(response.status, 503);
    CHECK_EQ(Json::parse(response.body).value("code", ""),
             std::string("command_bridge_unavailable"));
    auto_qb::app::drain_web_commands(fixture.web, fixture.processor);
    CHECK_EQ(fixture.qb_stub.write_count(), before);
}

// B4: 分类/标签定义写命令成功后必须触发定义缓存失效(对齐 Python invalidate_categories/tags)。
void test_definition_writes_invalidate_definition_cache() {
    Fixture fixture;
    std::atomic<int> invalidations{0};
    fixture.deps.invalidate_definition_caches = [&] { ++invalidations; };

    auto run = [&](const char* type, const Json& payload) {
        auto_qb::contracts::WebCommand cmd;
        cmd.type = type;
        cmd.payload = payload;
        return auto_qb::app::execute_webui_domain_command(cmd, fixture.deps);
    };

    CHECK_EQ(run("create_category", {{"name", "N1"}, {"save_path", "/d"}}).http_status, 200);
    CHECK_EQ(invalidations.load(), 1);
    CHECK_EQ(run("edit_category", {{"name", "N1"}, {"save_path", "/d2"}}).http_status, 200);
    CHECK_EQ(invalidations.load(), 2);
    CHECK_EQ(run("remove_categories", {{"names", Json::array({"N1"})}}).http_status, 200);
    CHECK_EQ(invalidations.load(), 3);
    CHECK_EQ(run("create_tags", {{"tags", Json::array({"x1"})}}).http_status, 200);
    CHECK_EQ(invalidations.load(), 4);
    CHECK_EQ(run("delete_tags", {{"tags", Json::array({"x1"})}}).http_status, 200);
    CHECK_EQ(invalidations.load(), 5);

    // 校验失败(400)在写链路之前返回, 不触发定义缓存失效。
    CHECK_EQ(run("create_category", {{"name", ""}, {"save_path", "/d"}}).http_status, 400);
    CHECK_EQ(run("create_tags", {{"tags", Json::array()}}).http_status, 400);
    CHECK_EQ(run("delete_tags", {{"tags", Json::array()}}).http_status, 400);
    CHECK_EQ(invalidations.load(), 5);
}

void test_torrent_to_web_json_contract() {
    struct Case {
        std::string hash_v1;
        std::string hash_v2;
        std::string expected_hash;
    };
    const std::vector<Case> cases = {
        {"V1", "", "V1"}, {"", "V2", "V2"}, {"V1", "V2", "V1"}};
    for (const auto& item : cases) {
        auto_qb::contracts::Torrent torrent;
        torrent.id = "id-1";
        torrent.hash_v1 = item.hash_v1;
        torrent.hash_v2 = item.hash_v2;
        torrent.name = "Show";
        torrent.tags = {"tagA", "tagB"};
        torrent.auto_tmm = true;
        torrent.seq_dl = false;
        torrent.super_seeding = true;
        torrent.force_start = false;
        torrent.is_private = true;
        torrent.has_metadata = false;
        torrent.has_tracker_error = true;
        torrent.has_tracker_warning = false;
        torrent.num_seeds = 7;
        torrent.progress = 0.75;
        const Json row = auto_qb::app::torrent_to_web_json(torrent);
        CHECK_EQ(row.value("hash", ""), item.expected_hash);
        CHECK_EQ(row.value("infohash_v1", ""), item.hash_v1);
        CHECK_EQ(row.value("infohash_v2", ""), item.hash_v2);
        CHECK(!row.contains("id"));
        CHECK_EQ(row.value("name", ""), std::string("Show"));
        CHECK_EQ(row.value("num_seeds", 0), 7);
        CHECK_EQ(row.value("progress", 0.0), 0.75);
        CHECK_EQ(row.at("tags").size(), 2U);
        CHECK_EQ(row.at("tags")[0].get<std::string>(), std::string("tagA"));
        CHECK_EQ(row.at("tags")[1].get<std::string>(), std::string("tagB"));
        CHECK_EQ(row.value("auto_tmm", false), true);
        CHECK_EQ(row.value("seq_dl", true), false);
        CHECK_EQ(row.value("super_seeding", false), true);
        CHECK_EQ(row.value("force_start", true), false);
        CHECK_EQ(row.value("private", false), true);
        CHECK_EQ(row.value("has_metadata", true), false);
        CHECK_EQ(row.value("has_tracker_error", false), true);
        CHECK_EQ(row.value("has_tracker_warning", true), false);
    }
}

void test_cache_capacity_eviction_and_dispatcher_exception_sanitization() {
    Fixture fixture;
    CHECK_EQ(fixture.call("GET", "/api/torrents/HA/trackers").status, 200);
    const int before = fixture.qb_stub.trackers_calls.load();
    for (int i = 0; i < 130; ++i) {
        fixture.deps.cache->put("filler-" + std::to_string(i), Json(i));
    }
    CHECK_EQ(fixture.call("GET", "/api/torrents/HA/trackers").status, 200);
    CHECK_EQ(fixture.qb_stub.trackers_calls.load(), before + 1);

    auto_qb::app::WebRouteDispatcher guarded(fixture.deps);
    guarded.add("GET", "/api/secret",
                [](const HttpRequest&, const auto_qb::app::WebRouteDeps&)
                    -> HttpResponse {
                    throw std::runtime_error(
                        "qB failed: passkey=supersecretvalue123456");
                });
    HttpRequest request;
    request.method = "GET";
    request.path = "/api/secret";
    const auto response = guarded.handle(request);
    CHECK_EQ(response.status, 500);
    const auto body = Json::parse(response.body);
    CHECK_EQ(body.value("code", ""), std::string("internal_error"));
    CHECK(body.at("detail").get<std::string>().find("supersecretvalue123456") ==
          std::string::npos);
    CHECK(body.at("detail").get<std::string>().find("passkey=***") !=
          std::string::npos);
}

void test_inflight_timeout_reports_uncertain_and_invalidates_cache() {
    Fixture fixture;
    CHECK_EQ(fixture.call("GET", "/api/torrents/HA/trackers").status, 200);
    const int before = fixture.qb_stub.trackers_calls.load();

    std::optional<auto_qb::contracts::WebCommand> taken;
    auto_qb::app::WebRouteDeps inflight = fixture.deps;
    inflight.command_timeout = std::chrono::milliseconds(40);
    inflight.runtime_post = [&] { taken = fixture.web.commands().take_pending(); };
    const auto response = auto_qb::app::dispatch_web_write(
        inflight, "create_category", {{"name", "InFlight"}});
    CHECK_EQ(response.status, 503);
    CHECK_EQ(Json::parse(response.body).value("code", ""),
             std::string("command_write_uncertain"));
    CHECK(taken.has_value());

    // Defensive invalidation means cached reads never mask the in-flight write.
    CHECK_EQ(fixture.call("GET", "/api/torrents/HA/trackers").status, 200);
    CHECK_EQ(fixture.qb_stub.trackers_calls.load(), before + 1);
    fixture.web.commands().complete(taken->id, {{"created", "InFlight"}}, "");
}

}  // namespace

int main() {
    test_dispatcher_501_fallback();
    test_torrent_detail_reads();
    test_torrent_detail_relocate_projection();
    test_content_disposition_and_mask_helpers();
    test_torrent_detail_write_validation();
    test_sync_bridge_write_truth_and_degradation();
    test_static_redirects_parity();
    test_runtime_post_bridge_wakes_real_loop();
    test_write_cache_invalidation_semantics();
    test_dispatcher_direct_get_and_empty_params();
    test_multi_category_and_tag_separator_contract();
    test_domain_command_and_bridge_negative_cases();
    test_definition_writes_invalidate_definition_cache();
    test_torrent_to_web_json_contract();
    test_cache_capacity_eviction_and_dispatcher_exception_sanitization();
    test_inflight_timeout_reports_uncertain_and_invalidates_cache();
    return auto_qb::test::failures() == 0 ? 0 : 1;
}
