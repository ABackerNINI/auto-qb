#include "test_framework.hpp"
#include <httplib.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <ctime>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <memory>
#include <mutex>
#include <regex>
#include <set>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#if defined(_WIN32)
#include <winsock2.h>
#include <ws2tcpip.h>
#else
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>
#endif

#include "app.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/hr/model.hpp"
#include "auto_qb/hr/module.hpp"
#include "auto_qb/hr/runtime.hpp"
#include "auto_qb/hr/store.hpp"
#include "auto_qb/platform/fs.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/platform/yaml.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/webui/module.hpp"
#include "web_routes.hpp"

namespace {
using Json = auto_qb::contracts::WebJson;
using HttpResponse = auto_qb::contracts::HttpResponse;
namespace fs = std::filesystem;
namespace app = auto_qb::app;

const std::string kHash = "ABCDEF0123456789ABCDEF0123456789ABCDEF01";
const std::string kHash2 = "0123456789ABCDEF0123456789ABCDEF01234567";

const std::set<std::string> kSiteStatusKeys = {
    "site", "enabled", "listing", "now", "channel_state", "channel_text", "revision",
    "file_path", "read_error", "fetched_at", "healthy_ts", "expires_at", "next_wave_at",
    "refresh_interval", "idle_mode", "stale", "fresh_text", "lanes", "lanes_text",
    "releases_enabled", "zero_rows", "empty_confirmed", "count_attested_empty",
    "retention_text", "notes", "writer_instance", "writer_heartbeat", "index_total",
    "index_active", "lane_counts", "pending_infohash", "backfill_ratio", "managed",
    "keys", "downloaded", "fails", "verified", "observing", "quota", "allow_window", "blocking"};
const std::set<std::string> kEntryRowKeys = {
    "tid", "dl_id", "name", "lane", "lane_text", "uploaded_bytes", "downloaded_bytes",
    "ratio", "need_seed_seconds", "need_seed_text", "infohash_v1", "infohash_v2",
    "verified_ts", "verified_source", "verified_source_text", "done_iso", "active",
    "missing_streak", "first_seen", "last_seen", "local_present"};
const std::set<std::string> kHistoryRowKeys = {
    "ts", "ts_text", "site", "kind", "kind_text", "trigger", "trigger_text", "action",
    "result_text", "result_tone", "reason", "reason_kind", "pages", "rows", "torrents_ok",
    "torrents_fail", "verified", "elapsed_s", "elapsed_text", "lanes", "notes", "by"};

std::set<std::string> key_set(const Json& obj) {
    std::set<std::string> keys;
    for (auto it = obj.begin(); it != obj.end(); ++it) keys.insert(it.key());
    return keys; }

struct Fixture {
    auto_qb::test::ScopedTempDir temp{"auto-qb-web-routes-hr-backup"};
    fs::path data = temp / "data", state_dir = temp / "state", config_path = temp / "config.yml";
    auto_qb::torrent_store::TorrentStore store;
    auto_qb::webui::WebuiModule web;
    app::WebCommandProcessor proc;
    auto_qb::hr::HrModule hr;
    app::WebRouteDeps deps;
    app::WebRouteDispatcher disp;
    int config_updates = 0;

    Fixture()
        : web(web_cfg(), read_model(), nullptr, web_opts(),
              [](const std::string& h, int p) { return std::make_unique<auto_qb::platform::HttpServer>(h, p); }),
          proc(cfg(), nullptr, &web, config_path.string(), data.string()),
          hr([this] { return cfg(); }, data.string(), [] { return 1000.0; }),
          deps(build_deps()), disp(deps) {
        fs::create_directories(data);
        fs::create_directories(state_dir);
        std::ofstream(config_path) << config_text();
        proc.set_domain_command_handler([this](const auto_qb::contracts::WebCommand& c) {
            if (app::hr_backup_command_names().count(c.type))
                return app::execute_hr_backup_command(c, deps);
            return app::execute_webui_domain_command(c, deps); });
        proc.set_config_updated_callback([this](const std::shared_ptr<const auto_qb::contracts::ConfigView>& updated) {
            ++config_updates;
            deps.live_config->store(updated);
            web.set_config_view(updated);
            web.invalidate_read_model(); });
        app::register_hr_backup_routes(disp);
        if (!web.start(false).ok) throw std::runtime_error("WebUI start failed");
        deps.runtime_post = [this] { app::drain_web_commands(web, proc); };
        disp.set_deps(deps);
    }
    ~Fixture() { web.stop(); }

    std::string config_text() const {
        return "config:\n  schema_version: 8\n  main_tick: 2S\n  sync_interval: 2S\n  state_save_interval: 30S\n"
               "  max_tasks_per_tick: 20\n  data_dir: " + data.string() + "\n  state_file: " +
               (state_dir / "state.json").string() + "\n  qbittorrent:\n    host: 127.0.0.1\n    port: 56590\n"
               "    username: admin\n    password: secret_pw_123\n    api_key: secret_key_456\n"
               "  trackers:\n    bt:\n      domains: [pt.btschool.club]\n      hr:\n        required_seeding_time: 3D\n"
               "  hr_check:\n    enabled: true\n    min_interval: 90S\n    reuse_window: 7200S\n"
               "    channel:\n      enabled: false\n      host: 127.0.0.1\n      port: 18788\n"
               "    sites:\n      btschool:\n        enabled: true\n";
    }
    std::shared_ptr<auto_qb::contracts::ConfigView> cfg() const {
        auto c = std::make_shared<auto_qb::contracts::ConfigView>();
        auto rt = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
        rt->data_dir = data.string();
        rt->state_file = (state_dir / "state.json").string();
        c->runtime = rt;
        c->hr_check.enabled = true;
        c->hr_check.min_interval = 90.0;
        c->hr_check.channel.port = 18788;
        auto_qb::contracts::HrSiteCheckConfigView a;
        a.enabled = true;
        a.listing = "list";
        c->hr_check.sites["SiteA"] = a;
        auto_qb::contracts::HrSiteCheckConfigView b;
        b.enabled = false;
        c->hr_check.sites["SiteB"] = b;
        return c;
    }
    static auto_qb::contracts::WebConfigView web_cfg() {
        auto_qb::contracts::WebConfigView c;
        c.enabled = true; c.host = "127.0.0.1"; c.port = 0; c.skip_local_verify = true;
        return c;
    }
    static std::shared_ptr<auto_qb::contracts::WebReadModelPort> read_model() {
        auto m = std::make_shared<auto_qb::webui::StaticWebReadModel>();
        m->set_state(Json{{"status", Json::object()}});
        return m;
    }
    auto_qb::webui::WebRuntimeOptions web_opts() const {
        auto_qb::webui::WebRuntimeOptions o; o.static_dir = (temp / "static").string(); return o;
    }
    app::WebRouteDeps build_deps() {
        app::WebRouteDeps d;
        d.store = &store; d.web = &web; d.hr = &hr; d.processor = &proc;
        d.config = cfg(); d.config_path = config_path.string(); d.backup_dir = data.string();
        d.live_config = std::make_shared<std::atomic<std::shared_ptr<const auto_qb::contracts::ConfigView>>>(d.config);
        d.command_timeout = std::chrono::milliseconds(2000);
        return d;
    }
    HttpResponse send(const std::string& method, const std::string& path, const std::string& body = "") {
        auto_qb::contracts::HttpRequest r;
        r.method = method; r.body = body;
        const auto q = path.find('?');
        r.path = q == std::string::npos ? path : path.substr(0, q);
        if (q != std::string::npos) {
            for (std::size_t i = q + 1; i <= path.size();) {
                const auto amp = path.find('&', i);
                const auto seg = path.substr(i, amp == std::string::npos ? std::string::npos : amp - i);
                const auto eq = seg.find('=');
                if (eq != std::string::npos) r.query[seg.substr(0, eq)] = seg.substr(eq + 1);
                if (amp == std::string::npos) break;
                i = amp + 1;
            }
        }
        return disp.handle(r);
    }
    Json body(const HttpResponse& r) const { return Json::parse(r.body); }
    std::string config_on_disk() const {
        std::ifstream in(config_path);
        return std::string(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
    }
    fs::path keys_file() const { return state_dir / "webui-keys.json"; }
    void set_hr_enabled(bool enabled) {
        auto c = std::make_shared<auto_qb::contracts::ConfigView>(*cfg());
        c->hr_check.enabled = enabled;
        deps.config = c;
        deps.live_config->store(c);
        disp.set_deps(deps);
    }
    void set_channel_enabled(bool enabled) {
        auto c = std::make_shared<auto_qb::contracts::ConfigView>(*cfg());
        c->hr_check.channel.enabled = enabled;
        deps.config = c;
        deps.live_config->store(c);
        disp.set_deps(deps);
    }
    void set_site_enabled(const std::string& site, bool enabled) {
        auto c = std::make_shared<auto_qb::contracts::ConfigView>(*cfg());
        c->hr_check.sites[site].enabled = enabled;
        deps.config = c;
        deps.live_config->store(c);
        disp.set_deps(deps);
    }
    void seed_hr_site(const std::string& site, const auto_qb::hr::HrSiteData& data_to_write) {
        auto_qb::hr::HrSiteData d = data_to_write;
        auto_qb::hr::HrSiteStore(data.string(), site).write(d, 1000.0);
    }
};

struct Case { std::string method, path, body; int status; std::string error_code; };

void test_hr_confirm_empty_and_refresh() {
    Fixture f;
    const std::vector<Case> cases = {
        {"POST", "/api/hr/confirm-empty", "[]", 400, "invalid_json"},
        {"POST", "/api/hr/confirm-empty", "{}", 400, "missing_site"},
        {"POST", "/api/hr/confirm-empty", R"({"site":123})", 400, "invalid_site"},
        {"POST", "/api/hr/confirm-empty", R"({"site":""})", 400, "missing_site"},
        {"POST", "/api/hr/confirm-empty", R"({"site":"SiteB"})", 400, "hr_site_disabled"},
        {"POST", "/api/hr/confirm-empty", R"({"site":"../etc"})", 400, "hr_site_disabled"},
        {"POST", "/api/hr/confirm-empty", R"({"site":"SiteA"})", 200, ""},
        {"POST", "/api/hr/refresh", "[]", 400, "invalid_json"},
        {"POST", "/api/hr/refresh", R"({"site":true})", 400, "invalid_site"},
        {"POST", "/api/hr/refresh", R"({"site":".."})", 400, "hr_site_disabled"},
        {"POST", "/api/hr/refresh", R"({"site":"SiteB"})", 400, "hr_site_disabled"},
        {"POST", "/api/hr/refresh", R"({"site":"SiteA"})", 200, ""},
        {"POST", "/api/hr/refresh", "{}", 200, ""},
    };
    for (const auto& c : cases) {
        const auto r = f.send(c.method, c.path, c.body);
        CHECK_EQ(r.status, c.status);
        if (!c.error_code.empty()) CHECK_EQ(f.body(r).value("error_code", std::string()), c.error_code);
    }
    const auto ok = f.body(f.send("POST", "/api/hr/confirm-empty", R"({"site":"SiteA"})"));
    CHECK_EQ(ok.value("ok", false), true);
    CHECK_EQ(ok.value("site", std::string()), std::string("SiteA"));
    CHECK(fs::exists(f.hr.hr_data_dir() / "SiteA.json"));
    const auto refresh = f.body(f.send("POST", "/api/hr/refresh", R"({"site":"SiteA"})"));
    CHECK_EQ(refresh.value("ok", false), true);
    CHECK_EQ(refresh.at("requested").size(), static_cast<std::size_t>(1));
    CHECK(f.hr.force_requested("SiteA"));
    const auto all = f.body(f.send("POST", "/api/hr/refresh", "{}"));
    CHECK_EQ(all.at("requested").size(), static_cast<std::size_t>(1));
    CHECK_EQ(all.value("note", std::string()), std::string(""));
}

void test_hr_guards_and_status() {
    Fixture f;
    f.set_hr_enabled(false);
    auto disabled = f.body(f.send("GET", "/api/hr/status"));
    CHECK_EQ(disabled.value("enabled", true), false);
    CHECK_EQ(disabled.value("note", std::string()), std::string("HR 在线核实未启用(config.hr_check.enabled=false)"));
    CHECK_EQ(disabled.at("channel").size(), static_cast<std::size_t>(0));
    CHECK_EQ(f.send("POST", "/api/hr/confirm-empty", R"({"site":"SiteA"})").status, 400);
    CHECK_EQ(f.send("GET", "/api/hr/history").status, 400);
    CHECK_EQ(f.send("GET", "/api/hr/sites/SiteA/entries").status, 400);
    CHECK_EQ(f.send("POST", "/api/hr/refresh", "{}").status, 400);
    f.set_hr_enabled(true);
    f.deps.hr = nullptr;
    f.disp.set_deps(f.deps);
    CHECK_EQ(f.body(f.send("GET", "/api/hr/status")).value("note", std::string()), std::string("取数线程未启动"));
    CHECK_EQ(f.send("POST", "/api/hr/refresh", R"({"site":"SiteA"})").status, 409);
    // F16: confirm-empty also honours the 409 runtime guard.
    const auto no_runtime = f.send("POST", "/api/hr/confirm-empty", R"({"site":"SiteA"})");
    CHECK_EQ(no_runtime.status, 409);
    CHECK_EQ(f.body(no_runtime).value("error_code", std::string()), std::string("hr_runtime_unavailable"));
    CHECK_EQ(f.send("GET", "/api/hr/sites/SiteA/entries").status, 409);
    CHECK_EQ(f.send("GET", "/api/hr/history").status, 409);
    CHECK_EQ(f.body(f.send("GET", "/api/hr/status")).value("enabled", true), false);
    f.deps.hr = &f.hr;
    f.disp.set_deps(f.deps);
    const auto st = f.body(f.send("GET", "/api/hr/status"));
    CHECK_EQ(st.value("enabled", false), true);
    CHECK_EQ(st.value("fetch_enabled", false), true);
    CHECK_EQ(st.value("worker_running", false), true);
    CHECK_EQ(st.at("sites").size(), static_cast<std::size_t>(1));  // Python service.enabled_sites()
    CHECK(key_set(st.at("sites")[0]) == kSiteStatusKeys);         // F7: full SiteStatus.to_dict()
    CHECK_EQ(st.at("sites")[0].value("site", std::string()), std::string("SiteA"));
    CHECK_EQ(st.at("sites")[0].value("channel_text", std::string()), std::string("未启用"));
    CHECK_EQ(st.at("channel").value("port", 0), 18788);
    CHECK(st.value("now", 0.0) > 0.0);
    CHECK(!st.value("sites_dir", std::string()).empty());
}

std::string today_str() {
    const std::time_t t = std::time(nullptr); struct tm tm{};
#ifdef _WIN32
    localtime_s(&tm, &t);
#else
    localtime_r(&t, &tm);
#endif
    char b[32]{}; std::strftime(b, sizeof(b), "%Y-%m-%d", &tm); return b; }

void test_hr_status_derived_text_and_corrupt() {
    // F29/F25: seeded SiteData drives all derived text/quota/blocking/channel fields.
    Fixture f;
    f.set_channel_enabled(true);
    auto c = std::make_shared<auto_qb::contracts::ConfigView>(*f.cfg());
    c->hr_check.channel.enabled = true;
    c->hr_check.max_requests_per_day = 10;
    c->hr_check.min_interval = 90;
    c->hr_check.sites["SiteA"].refresh_interval = 300;
    c->hr_check.sites["SiteA"].idle_refresh_interval = 600;
    c->hr_check.allow_window = "02:00-06:00";
    f.deps.config = c; f.deps.live_config->store(c); f.disp.set_deps(f.deps);
    const double now = std::chrono::duration<double>(
        std::chrono::system_clock::now().time_since_epoch()).count();
    auto_qb::hr::HrSiteData data;
    data.revision = 7; data.fetched_at = now - 30; data.expires_at = now - 10;
    data.writer_instance = "inst-A"; data.writer_heartbeat = now;
    data.retry_after_until = now + 600;
    data.rate.day_window = today_str(); data.rate.day_count = 3; data.rate.last_fetch_ts = now - 120;
    data.wave.healthy_ts = now - 60; data.wave.idle_mode = true; data.wave.retention_ratio = 0.75;
    data.wave.retention_ok = true; data.wave.prev_a_tids = {{101, "x"}, {102, "y"}, {103, "z"}, {104, "w"}};
    data.wave.notes = "wave-note";
    auto_qb::hr::HrLaneState la;
    la.lane = "A"; la.status = "ok"; la.pages = 2; la.rows = 10; la.full_depth = true;
    la.count_claim = 10; la.count_match = true; la.detail = "ok"; la.wave_ts = now - 90;
    data.wave.lanes["A"] = la;
    auto_qb::hr::HrLaneState lb;
    lb.lane = "B"; lb.status = "failed"; lb.pages = 1; lb.rows = 0; lb.wave_ts = now - 90;
    data.wave.lanes["B"] = lb;
    auto_qb::hr::HrEntry ea; ea.tid = 101; ea.lane = "A"; ea.infohash_v1 = kHash; ea.active = true;
    data.index[101] = ea;
    auto_qb::hr::HrEntry ep; ep.tid = 102; ep.lane = "A"; ep.active = true;
    data.index[102] = ep;
    auto_qb::hr::HrEntry ei; ei.tid = 103; ei.lane = "B"; ei.active = false;
    data.index[103] = ei;
    auto_qb::hr::HrDownloaded dw; dw.tid = 101; data.downloaded[101] = dw;
    auto_qb::hr::HrDlFail fl; fl.tid = 102; data.fails[102] = fl;
    auto_qb::hr::HrVerified vf; vf.infohash = kHash; data.verified[kHash] = vf;
    f.seed_hr_site("SiteA", data);
    const auto site0 = f.body(f.send("GET", "/api/hr/status")).at("sites")[0];
    CHECK(key_set(site0) == kSiteStatusKeys);
    CHECK_EQ(site0.value("channel_state", std::string()), std::string("ok"));
    CHECK_EQ(site0.value("channel_text", std::string()), std::string("正常"));
    CHECK(site0.value("lanes_text", std::string()).find("A:[x]2页10行(全深度)") != std::string::npos);
    CHECK(site0.value("lanes_text", std::string()).find("B:x1页0行") != std::string::npos);
    CHECK(site0.at("lanes")[0].value("text", std::string()).find("考察中 有效: 2 页 / 10 行(全深度) / 声明 10 行") != std::string::npos);
    CHECK(site0.at("quota").value("text", std::string()).find("今天 3/10(零点重置) · 还能取 7 次") != std::string::npos);
    CHECK(site0.value("retention_text", std::string()).find("上波 A 档 4 行, 本波留存率 75%, 正常") != std::string::npos);
    CHECK(site0.value("fresh_text", std::string()).find("(已过)") != std::string::npos);
    CHECK(site0.value("fresh_text", std::string()).find("(稳态降频)") != std::string::npos);
    CHECK_EQ(site0.value("blocking", std::string()), std::string("数据已过复用窗(可点『立即拉取』提前)"));
    CHECK_EQ(site0.value("allow_window", std::string()), std::string("02:00-06:00"));
    CHECK_EQ(site0.value("backfill_ratio", 0.0), 0.5);
    CHECK_EQ(site0.value("stale", false), true);
    CHECK_EQ(site0.value("idle_mode", false), true);
    CHECK_EQ(site0.value("pending_infohash", 0), 1);
    CHECK_EQ(site0.value("notes", std::string()), std::string("wave-note"));
    CHECK_EQ(site0.at("quota").value("min_interval", 0.0), 90.0);
    CHECK_EQ(site0.value("refresh_interval", 0.0), 600.0);
    // Channel error trace newer than healthy wave overrides ok; disabling channel wins.
    data.revision = 8; data.wave.healthy_ts = now - 7200;
    data.channel_last_error = Json{{"kind", "no-permission"}, {"ts", now - 5}};
    f.seed_hr_site("SiteA", data);
    const auto site1 = f.body(f.send("GET", "/api/hr/status")).at("sites")[0];
    CHECK_EQ(site1.value("channel_state", std::string()), std::string("no-permission"));
    CHECK_EQ(site1.value("channel_text", std::string()), std::string("扩展未授权该站点(去扩展选项页授权)"));
    f.set_channel_enabled(false);
    const auto site2 = f.body(f.send("GET", "/api/hr/status")).at("sites")[0];
    CHECK_EQ(site2.value("channel_state", std::string()), std::string("disabled"));
    CHECK_EQ(site2.value("channel_text", std::string()), std::string("未启用"));
    { std::ofstream(f.data / "hr" / "SiteA.json") << "{broken"; }
    const auto site3 = f.body(f.send("GET", "/api/hr/status")).at("sites")[0];
    CHECK(!site3.value("read_error", std::string()).empty());
}

void test_hr_entries_and_history() {
    Fixture f;
    CHECK_EQ(f.send("GET", "/api/hr/sites/SiteB/entries").status, 404);
    CHECK_EQ(f.send("GET", "/api/hr/sites/..%2Fetc/entries").status, 404);
    CHECK_EQ(f.send("GET", "/api/hr/history?site=Nope").status, 404);
    CHECK_EQ(f.body(f.send("GET", "/api/hr/history?site=..")).value("error_code", std::string()),
             std::string("hr_site_not_found"));
    CHECK_EQ(f.body(f.send("GET", "/api/hr/history?limit=abc")).value("error_code", std::string()),
             std::string("invalid_limit"));
    auto_qb::hr::HrSiteData data;
    auto_qb::hr::HrEntry e1;
    e1.tid = 101; e1.name = "seed-a"; e1.lane = "A"; e1.infohash_v1 = kHash;
    e1.downloaded_bytes = 100; e1.need_seed_seconds = 3661;
    data.index[101] = e1;
    auto_qb::hr::HrEntry e2;  // F17: v2-only infohash joined against local seed hash_v2
    e2.tid = 102; e2.name = "seed-b"; e2.lane = "A"; e2.infohash_v2 = kHash2;
    e2.downloaded_bytes = 500;
    data.index[102] = e2;
    auto_qb::hr::HrEntry e3;  // F17: no local match
    e3.tid = 103; e3.name = "seed-c"; e3.lane = "B";
    data.index[103] = e3;
    auto_qb::hr::HrVerified ver;
    ver.infohash = kHash2; ver.verified_ts = 900.0; ver.source = "satisfied";
    data.verified[kHash2] = ver;
    auto_qb::hr::HrHistoryEvent ev1; ev1.ts = 100.0; ev1.kind = "wave"; ev1.action = "error";
    auto_qb::hr::HrHistoryEvent ev2; ev2.ts = 200.0; ev2.kind = "wave"; ev2.action = "refreshed";
    ev2.elapsed_s = 125.0; ev2.torrents_ok = 3; ev2.torrents_fail = 1; ev2.verified = 2;
    ev2.lanes = {Json{{"lane", "A"}, {"status", "ok"}, {"pages", 1}, {"rows", 2}, {"detail", "ok"}}};
    ev2.notes = {"n1"};
    data.history = {ev1, ev2};
    f.seed_hr_site("SiteA", data);
    auto_qb::contracts::SyncResult seed;
    auto_qb::contracts::Torrent t1;
    t1.id = "A"; t1.hash_v1 = kHash; t1.state = "uploading";
    seed.torrents["A"] = std::move(t1);
    auto_qb::contracts::Torrent t2;
    t2.id = "B"; t2.hash_v2 = kHash2; t2.state = "uploading";
    seed.torrents["B"] = std::move(t2);
    f.store.apply_sync(seed);
    const auto entries = f.body(f.send("GET", "/api/hr/sites/SiteA/entries"));
    CHECK_EQ(entries.value("site", std::string()), std::string("SiteA"));
    CHECK_EQ(entries.value("read_error", std::string()), std::string(""));
    CHECK_EQ(entries.at("entries").size(), static_cast<std::size_t>(3));
    // F6: sorted by (lane, -downloaded_bytes), full key contract.
    CHECK(key_set(entries.at("entries")[0]) == kEntryRowKeys);
    CHECK_EQ(entries.at("entries")[0].value("tid", 0), 102);
    CHECK_EQ(entries.at("entries")[0].value("local_present", false), true);
    CHECK_EQ(entries.at("entries")[0].value("verified_source_text", std::string()), std::string("已达标"));
    CHECK_EQ(entries.at("entries")[0].value("verified_ts", 0.0), 900.0);
    CHECK_EQ(entries.at("entries")[1].value("tid", 0), 101);
    CHECK_EQ(entries.at("entries")[1].value("local_present", false), true);
    CHECK_EQ(entries.at("entries")[1].value("need_seed_text", std::string()), std::string("01:01:01"));
    CHECK_EQ(entries.at("entries")[1].value("verified_source_text", std::string()), std::string("未核实"));
    CHECK_EQ(entries.at("entries")[2].value("tid", 0), 103);
    CHECK_EQ(entries.at("entries")[2].value("local_present", false), false);
    const auto hist = f.body(f.send("GET", "/api/hr/history?limit=1&site=SiteA"));
    CHECK_EQ(hist.value("enabled", false), true);
    CHECK_EQ(hist.at("rows").size(), static_cast<std::size_t>(1));
    const auto& row = hist.at("rows")[0];
    CHECK(key_set(row) == kHistoryRowKeys);  // F5: 22-key contract
    CHECK_EQ(row.value("ts", 0.0), 200.0);
    CHECK_EQ(row.value("site", std::string()), std::string("SiteA"));
    CHECK(std::regex_match(row.value("ts_text", std::string()), std::regex(R"(\d{2}-\d{2} \d{2}:\d{2}:\d{2})")));
    CHECK_EQ(row.value("result_text", std::string()), std::string("完成"));
    CHECK_EQ(row.value("result_tone", std::string()), std::string("ok"));
    CHECK_EQ(row.value("elapsed_text", std::string()), std::string("2m5s"));
    CHECK_EQ(row.value("torrents_ok", 0), 3);
    CHECK_EQ(row.at("lanes").size(), static_cast<std::size_t>(1));
    CHECK_EQ(row.at("lanes")[0].value("lane_text", std::string()), std::string("考察中"));
    CHECK_EQ(f.body(f.send("GET", "/api/hr/history?limit=0&site=SiteA")).at("rows").size(),
             static_cast<std::size_t>(1));
    CHECK_EQ(f.body(f.send("GET", "/api/hr/history?limit=99999&site=SiteA")).at("rows").size(),
             static_cast<std::size_t>(2));
    { std::ofstream(f.data / "hr" / "SiteA.json") << "{broken"; }
    const auto broken = f.body(f.send("GET", "/api/hr/history?site=SiteA"));
    CHECK_EQ(broken.at("rows").size(), static_cast<std::size_t>(0));
    CHECK(broken.at("read_errors").contains("SiteA"));
    CHECK(!f.body(f.send("GET", "/api/hr/sites/SiteA/entries")).value("read_error", std::string()).empty());
}

void test_hr_history_cross_site_and_cap() {
    Fixture f;
    f.set_site_enabled("SiteB", true);
    auto_qb::hr::HrSiteData a, b;
    auto_qb::hr::HrHistoryEvent e;
    e.kind = "wave"; e.action = "refreshed";
    e.ts = 100.0; a.history.push_back(e);
    e.ts = 300.0; a.history.push_back(e);
    e.ts = 200.0; b.history.push_back(e);
    e.ts = 400.0; b.history.push_back(e);
    f.seed_hr_site("SiteA", a);
    f.seed_hr_site("SiteB", b);
    const auto merged = f.body(f.send("GET", "/api/hr/history"));
    CHECK_EQ(merged.at("rows").size(), static_cast<std::size_t>(4));
    const std::vector<double> ts = {400.0, 300.0, 200.0, 100.0};
    const std::vector<std::string> sites = {"SiteB", "SiteA", "SiteB", "SiteA"};
    for (std::size_t i = 0; i < ts.size(); ++i) {
        CHECK_EQ(merged.at("rows")[i].value("ts", 0.0), ts[i]);
        CHECK_EQ(merged.at("rows")[i].value("site", std::string()), sites[i]); }
    // F18: HISTORY_CAP (2000) clamps even when limit exceeds it.
    Fixture big_f;
    auto_qb::hr::HrSiteData big;
    for (int i = 0; i < 2001; ++i) { e.ts = 500.0 + i; big.history.push_back(e); }
    big_f.seed_hr_site("SiteA", big);
    const auto capped = big_f.body(big_f.send("GET", "/api/hr/history?limit=99999"));
    CHECK_EQ(capped.at("rows").size(), static_cast<std::size_t>(2000));
    CHECK_EQ(capped.at("rows")[0].value("ts", 0.0), 2500.0);
    CHECK(capped.at("rows")[0].value("ts", 0.0) >= capped.at("rows")[1999].value("ts", 0.0));
}

void test_backup_export() {
    Fixture f;
    const auto r = f.send("GET", "/api/backup/export");
    CHECK_EQ(r.status, 200);
    CHECK_EQ(r.content_type, std::string("application/json"));
    const auto cd = r.headers.at("Content-Disposition");
    CHECK(cd.rfind("attachment; filename=\"auto-qb-backup-", 0) == 0);
    CHECK(cd.find("filename*=UTF-8''auto-qb-backup-") != std::string::npos);
    CHECK(cd.find(".json") != std::string::npos);
    CHECK(cd.find('\r') == std::string::npos && cd.find('\n') == std::string::npos);
    const auto b = f.body(r);
    CHECK_EQ(b.value("format", std::string()), std::string("auto-qb-config-bundle"));
    CHECK_EQ(b.value("bundle_version", 0), 1);
    CHECK(!b.value("created_at", std::string()).empty());
    CHECK(!b.value("app_version", std::string()).empty());
    CHECK_EQ(b.value("gtm", Json("x")), Json(nullptr));
    CHECK_EQ(b.at("webui_keys"),
             Json({{"schema_version", 1}, {"template", "aqb-default"}, {"overrides", Json::object()}}));
    const std::string yaml = b.value("config_yaml", std::string());
    CHECK(yaml.find("********") != std::string::npos);
    CHECK(yaml.find("secret_pw_123") == std::string::npos);
    CHECK(yaml.find("secret_key_456") == std::string::npos);
}

void test_backup_export_masking_and_errors() {
    Fixture f;
    const std::string secret_url = "https://alice:s3cr3tPw@example.org:8080/api?token=tok1234567890abcdef&keep=1";
    const std::string secret_path = "https://hooks.example/svc/abcd1234efgh5678";
    std::ofstream(f.config_path) << f.config_text()
        << "  webhook: " << secret_path << "\n  apikey: topsecret_apikey_value\n"
        << "  notify_url: " << secret_url << "\n";
    const auto exported = f.body(f.send("GET", "/api/backup/export"));
    const std::string yaml = exported.at("config_yaml").get<std::string>();
    // F2: userinfo, query token, path token and uncovered sensitive keys all redacted.
    CHECK(yaml.find("s3cr3tPw") == std::string::npos);
    CHECK(yaml.find("tok1234567890abcdef") == std::string::npos);
    CHECK(yaml.find("abcd1234efgh5678") == std::string::npos);
    CHECK(yaml.find("topsecret_apikey_value") == std::string::npos);
    CHECK(yaml.find("***@example.org") != std::string::npos);
    CHECK(yaml.find("token=***") != std::string::npos);
    CHECK(yaml.find("keep=1") != std::string::npos);
    // Masked bundle still roundtrips on this machine (restore masked URL parts).
    // Same-machine roundtrip through a schema-known URL field (masked userinfo/query/path restored).
    { std::ofstream(f.config_path) << f.config_text()
        << "  web:\n    enabled: true\n    port: 8080\n    token: web_tok_secret\n"
        << "    transfer:\n      targets:\n        - name: t1\n          type: qb\n"
        << "          base_url: \"" << secret_url << "\"\n"; }
    const auto round_yaml = f.body(f.send("GET", "/api/backup/export")).at("config_yaml").get<std::string>();
    CHECK(round_yaml.find("s3cr3tPw") == std::string::npos);
    CHECK(round_yaml.find("tok1234567890abcdef") == std::string::npos);
    CHECK(round_yaml.find("***@example.org") != std::string::npos);
    CHECK(round_yaml.find("token=***") != std::string::npos);
    const auto imported = f.send("POST", "/api/backup/import",
                                 Json{{"sections", Json{{"config_yaml", round_yaml}}}}.dump());
    CHECK_EQ(imported.status, 200);
    CHECK(f.config_on_disk().find("s3cr3tPw@example.org") != std::string::npos);
    CHECK(f.config_on_disk().find("token=tok1234567890abcdef") != std::string::npos);
    CHECK(f.config_on_disk().find("web_tok_secret") != std::string::npos);
    // F14: corrupt config returns 500/config_mask_failed; empty path returns empty string.
    { std::ofstream(f.config_path) << "config: [broken\n"; }
    const auto broken = f.send("GET", "/api/backup/export");
    CHECK_EQ(broken.status, 500);
    CHECK_EQ(f.body(broken).value("error_code", std::string()), std::string("config_mask_failed"));
    f.deps.config_path.clear();
    f.disp.set_deps(f.deps);
    const auto empty = f.send("GET", "/api/backup/export");
    CHECK_EQ(empty.status, 200);
    CHECK_EQ(f.body(empty).value("config_yaml", std::string()), std::string(""));
}

void test_backup_import_matrix() {
    Fixture f;
    const auto exported = f.body(f.send("GET", "/api/backup/export"));
    const std::string yaml = exported.at("config_yaml").get<std::string>();
    const std::string original = f.config_on_disk();
    const std::vector<Case> cases = {
        {"POST", "/api/backup/import", "[]", 400, "invalid_json"},
        {"POST", "/api/backup/import", R"({"bundle_version":"1","sections":{"gtm":{}}})", 400, "invalid_bundle_version"},
        {"POST", "/api/backup/import", R"({"bundle_version":2,"sections":{"gtm":{}}})", 422, "bundle_version_too_new"},
        {"POST", "/api/backup/import", R"({})", 400, "invalid_sections"},
        {"POST", "/api/backup/import", R"({"sections":{}})", 400, "invalid_sections"},
        {"POST", "/api/backup/import", R"({"sections":{"unknown":1}})", 400, "invalid_sections"},
        {"POST", "/api/backup/import", R"({"sections":{"config_yaml":123}})", 422, "backup_import_validation_failed"},
        {"POST", "/api/backup/import", R"({"sections":{"config_yaml":"- a\n- b\n"}})", 422, "backup_import_validation_failed"},
        {"POST", "/api/backup/import", R"({"sections":{"config_yaml":"config: {}\n"}})", 422, "backup_import_validation_failed"},
        {"POST", "/api/backup/import", R"({"sections":{"config_yaml":"config:\n  schema_version: 9\n"}})", 422, "backup_import_validation_failed"},
        {"POST", "/api/backup/import", R"({"sections":{"config_yaml":"[broken:","webui_keys":{"schema_version":2}}})", 500, "bundle_yaml_parse_failed"},
        {"POST", "/api/backup/import", R"({"sections":{"config_yaml":"config:\n  password: \"********\"\n","webui_keys":{"schema_version":2}}})", 422, "backup_import_validation_failed"},
    };
    for (const auto& c : cases) {
        const auto r = f.send(c.method, c.path, c.body);
        CHECK_EQ(r.status, c.status);
        CHECK_EQ(f.body(r).value("error_code", std::string()), c.error_code);
        CHECK_EQ(f.config_on_disk(), original);
    }
    // Unresolvable mask sentinel aggregated 422, disk untouched.
    const std::string alien = "config:\n  schema_version: 8\n  web:\n    token: \"********\"\n";
    const auto bad_mask = f.send("POST", "/api/backup/import",
                                 Json{{"sections", Json{{"config_yaml", alien}}}}.dump());
    CHECK_EQ(bad_mask.status, 422);
    CHECK_EQ(f.body(bad_mask).value("error_code", std::string()), "mask_restore_failed");
    CHECK(f.body(bad_mask).value("detail", std::string()).find("config.web.token") != std::string::npos);
    CHECK_EQ(f.config_on_disk(), original);
    // Same-machine roundtrip: restore real secrets, .bak created, no sentinel written.
    const auto good = f.send("POST", "/api/backup/import",
                             Json{{"sections", Json{{"config_yaml", yaml}}}}.dump());
    CHECK_EQ(good.status, 200);
    const auto applied = f.body(good).at("applied");
    CHECK_EQ(applied.size(), static_cast<std::size_t>(1));
    CHECK_EQ(applied[0], Json("config_yaml"));
    CHECK(f.config_on_disk().find("secret_pw_123") != std::string::npos);
    CHECK(f.config_on_disk().find("********") == std::string::npos);
    CHECK(fs::exists(f.data / "config.yml.bak"));
    // Empty config_yaml skipped, keys-only + unknown section + gtm skipped.
    const Json keys = {{"schema_version", 1}, {"template", "aqb-default"},
                       {"overrides", Json::object()}};
    const auto partial = f.send("POST", "/api/backup/import",
                                Json{{"sections", Json{{"config_yaml", ""}, {"webui_keys", keys},
                                                       {"gtm", nullptr}, {"future", 1}}}}.dump());
    CHECK_EQ(partial.status, 200);
    const auto pb = f.body(partial);
    CHECK_EQ(pb.at("applied").size(), static_cast<std::size_t>(1));
    CHECK_EQ(pb.at("applied")[0], Json("webui_keys"));
    CHECK_EQ(pb.at("skipped").size(), static_cast<std::size_t>(2));
    CHECK(!pb.at("warnings").empty());
}

void test_backup_import_hot_reload_and_readonly() {
    Fixture f;
    const std::string original = f.config_on_disk();
    // F3: successful import hot-applies reloaded ConfigView (live_config + config_updated_ callback).
    const std::string changed =
        "config:\n  schema_version: 8\n  main_tick: 5S\n  sync_interval: 2S\n  state_save_interval: 30S\n"
        "  max_tasks_per_tick: 20\n  qbittorrent:\n    host: 127.0.0.1\n    port: 56590\n"
        "    username: admin\n    password: secret_pw_123\n    api_key: secret_key_456\n"
        "  web:\n    enabled: true\n    port: 18080\n"
        "  trackers:\n    bt:\n      domains: [pt.btschool.club]\n      hr:\n        required_seeding_time: 3D\n"
        "  hr_check:\n    enabled: true\n    min_interval: 90S\n    reuse_window: 7200S\n"
        "    channel:\n      enabled: false\n      port: 18788\n"
        "    sites:\n      btschool:\n        enabled: true\n";
    const auto ok = f.send("POST", "/api/backup/import",
                           Json{{"sections", Json{{"config_yaml", changed}}}}.dump());
    CHECK_EQ(ok.status, 200);
    CHECK_EQ(f.config_updates, 1);
    CHECK_EQ(f.deps.live_config->load()->web.port, 18080);
    CHECK_EQ(f.deps.live_config->load()->runtime->data_dir, f.data.string());
    CHECK_EQ(f.deps.live_config->load()->runtime->state_file, (f.state_dir / "state.json").string());
    // F30: processor's full/web/notify views stay in sync; nullptr is a no-op.
    CHECK_EQ(f.proc.full_config()->web.port, 18080);
    CHECK_EQ(f.proc.web_config().port, 18080);
    CHECK_EQ(f.proc.notify_config().enabled, f.proc.full_config()->notify.enabled);
    const int before_null = f.config_updates;
    f.proc.notify_config_updated(nullptr);
    CHECK_EQ(f.config_updates, before_null);
    // F9: foreign readonly sections overwritten -> forced back to local values.
    const std::string alien_ro = changed + "  state_file: /elsewhere/state.json\n  fs: {bad: true}\n";
    const auto ro = f.send("POST", "/api/backup/import",
                           Json{{"sections", Json{{"config_yaml", alien_ro}}}}.dump());
    CHECK_EQ(ro.status, 200);
    const Json disk = auto_qb::platform::parse_yaml_file(f.config_path.string());
    CHECK_EQ(disk.at("config").at("data_dir"), Json(f.data.string()));
    CHECK_EQ(disk.at("config").at("state_file"), Json((f.state_dir / "state.json").string()));
    CHECK(!disk.at("config").contains("fs"));
    // F9: missing readonly sections -> cleaned up (no stale keys).
    const auto cleaned = f.send("POST", "/api/backup/import",
                                Json{{"sections", Json{{"config_yaml", changed}}}}.dump());
    CHECK_EQ(cleaned.status, 200);
    const Json disk2 = auto_qb::platform::parse_yaml_file(f.config_path.string());
    CHECK_EQ(disk2.at("config").at("data_dir"), Json(f.data.string()));
    CHECK_EQ(disk2.at("config").at("state_file"), Json((f.state_dir / "state.json").string()));
    CHECK(!disk2.at("config").contains("fs"));
    f.config_updates = 0;
    const auto restore = f.send("POST", "/api/backup/import",
                                Json{{"sections", Json{{"config_yaml", original}}}}.dump());
    CHECK_EQ(restore.status, 200);
}

void test_backup_import_keys_guards_and_rollback() {
    Fixture f;
    const std::string original = f.config_on_disk();
    { std::ofstream(f.data / "config.yml.bak") << "pre-import-bak"; }
    const Json valid_keys = {{"schema_version", 1}, {"template", "aqb-default"},
                             {"overrides", Json{{"Ctrl+Alt+X", "X"}}}};
    // F11: pre-existing keys file gets a truthful .bak.
    const std::string old_keys = "{\"schema_version\":1,\"template\":\"old\",\"overrides\":{}}";
    { std::ofstream(f.keys_file(), std::ios::binary) << old_keys; }
    const auto keys_ok = f.send("POST", "/api/backup/import",
                                Json{{"sections", Json{{"webui_keys", valid_keys}}}}.dump());
    CHECK_EQ(keys_ok.status, 200);
    CHECK_EQ(f.body(keys_ok).at("applied")[0], Json("webui_keys"));
    CHECK_EQ(auto_qb::platform::read_text_file((f.keys_file().string() + ".bak")), old_keys);
    CHECK_EQ(auto_qb::platform::parse_yaml_file(f.keys_file().string()).at("template"),
             Json("aqb-default"));
    // F12: invalid shortcut override regex rejects with 422, no disk change.
    for (const char* bad : {"ctrl+a", "A;B", "A\nB", "A B"}) {
        const Json bad_keys = {{"schema_version", 1}, {"template", "aqb-default"},
                               {"overrides", Json{{"Toggle", bad}}}};
        const auto before = auto_qb::platform::read_text_file(f.keys_file().string());
        const auto r = f.send("POST", "/api/backup/import",
                              Json{{"sections", Json{{"webui_keys", bad_keys}}}}.dump());
        CHECK_EQ(r.status, 422);
        CHECK_EQ(f.body(r).value("error_code", std::string()), std::string("backup_import_validation_failed"));
        CHECK_EQ(auto_qb::platform::read_text_file(f.keys_file().string()), before); }
    // F13: residual URL credential sentinel in an array triggers residual_sentinel 422.
    const std::string residual = "config:\n  schema_version: 8\n  extra_list: [\"user:***@host\"]\n";
    const auto res = f.send("POST", "/api/backup/import",
                            Json{{"sections", Json{{"config_yaml", residual}}}}.dump());
    CHECK_EQ(res.status, 422);
    CHECK_EQ(f.body(res).value("error_code", std::string()), std::string("residual_sentinel"));
    CHECK(f.body(res).value("detail", std::string()).find("extra_list[0]") != std::string::npos);
    CHECK_EQ(f.config_on_disk(), original);
    // F15: >1000000 chars rejected before parsing.
    const auto huge = f.send("POST", "/api/backup/import",
                             Json{{"sections", Json{{"config_yaml", std::string(1000001, 'a')}}}}.dump());
    CHECK_EQ(huge.status, 422);
    CHECK_EQ(f.body(huge).value("error_code", std::string()), std::string("backup_import_validation_failed"));
    CHECK(f.body(huge).value("detail", std::string()).find("1000000") != std::string::npos);
    CHECK_EQ(f.config_on_disk(), original);
    // F1/F8/F10: keys write failure rolls back config.yml and config.yml.bak completely.
    const auto exported = f.body(f.send("GET", "/api/backup/export"));
    const fs::path blocker = f.temp / "blocked_dir";
    { std::ofstream(blocker) << "file-not-dir"; }
    auto rt = std::make_shared<auto_qb::contracts::RuntimeConfigView>(*f.cfg()->runtime);
    rt->state_file = (blocker / "state.json").string();
    auto c = std::make_shared<auto_qb::contracts::ConfigView>(*f.cfg());
    c->runtime = std::move(rt);
    f.deps.config = c;
    f.deps.live_config->store(c);
    f.disp.set_deps(f.deps);
    const auto failed = f.send("POST", "/api/backup/import",
                               Json{{"sections", Json{{"config_yaml", exported.at("config_yaml")},
                                                      {"webui_keys", valid_keys}}}}.dump());
    CHECK_EQ(failed.status, 500);
    CHECK_EQ(f.body(failed).value("error_code", std::string()), std::string("keys_write_failed"));
    CHECK_EQ(f.config_on_disk(), original);
    CHECK_EQ(auto_qb::platform::read_text_file((f.data / "config.yml.bak").string()),
             std::string("pre-import-bak"));
    CHECK_EQ(f.config_updates, 0);
    // F8: no pre-existing config.yml -> keys failure must delete newly written config.yml.
    fs::remove(f.config_path);
    const std::string fresh_config =
        "config:\n  schema_version: 8\n  qbittorrent:\n    host: 127.0.0.1\n    port: 56590\n"
        "    username: admin\n    password: fresh_pw\n";
    const auto failed2 = f.send("POST", "/api/backup/import",
                                Json{{"sections", Json{{"config_yaml", fresh_config},
                                                       {"webui_keys", valid_keys}}}}.dump());
    CHECK_EQ(failed2.status, 500);
    CHECK_EQ(f.body(failed2).value("error_code", std::string()), std::string("keys_write_failed"));
    CHECK(!fs::exists(f.config_path));
}

void test_hr_write_failures_and_import_execution_errors() {
    // F31: refresh with zero enabled sites and confirm-empty under a fresh site lock -> 409.
    {
        Fixture f;
        f.set_site_enabled("SiteA", false);
        const auto no_sites = f.send("POST", "/api/hr/refresh", "{}");
        CHECK_EQ(no_sites.status, 409);
        CHECK_EQ(f.body(no_sites).value("error_code", std::string()), std::string("hr_runtime_unavailable"));
    }
    {
        Fixture f;
        fs::create_directories(f.data / "hr" / "SiteA.lock");
        const double now = std::chrono::duration<double>(
            std::chrono::system_clock::now().time_since_epoch()).count();
        { std::ofstream(f.data / "hr" / "SiteA.lock" / "owner.json")
            << Json{{"pid", 1}, {"instance", "other"}, {"ts", now}}.dump(); }
        const auto locked = f.send("POST", "/api/hr/confirm-empty", R"({"site":"SiteA"})");
        CHECK_EQ(locked.status, 409);
        CHECK_EQ(f.body(locked).value("error_code", std::string()), std::string("hr_confirm_empty_failed"));
    }
    // F32: execution-stage local parse / validation / config write failure branches.
    Fixture f;
    const std::string original = f.config_on_disk();
    const std::string fresh_cfg =
        "config:\n  schema_version: 8\n  main_tick: 2S\n  qbittorrent:\n    host: 127.0.0.1\n"
        "    port: 56590\n    username: admin\n    password: fresh_pw\n";
    const auto post_cfg = [&](const std::string& yaml) {
        return f.send("POST", "/api/backup/import",
                      Json{{"sections", Json{{"config_yaml", yaml}}}}.dump()); };
    { std::ofstream(f.config_path) << "config: [broken\n"; }
    const auto local_broken = post_cfg(fresh_cfg);
    CHECK_EQ(local_broken.status, 500);
    CHECK_EQ(f.body(local_broken).value("error_code", std::string()), std::string("local_config_parse_failed"));
    CHECK_EQ(f.config_on_disk(), std::string("config: [broken\n"));
    { std::ofstream(f.config_path) << original; }
    const auto invalid_cfg = post_cfg("config:\n  schema_version: 8\n  main_tick: 0.01S\n");
    CHECK_EQ(invalid_cfg.status, 422);
    CHECK_EQ(f.body(invalid_cfg).value("error_code", std::string()), std::string("config_validation_failed"));
    CHECK_EQ(f.config_on_disk(), original);
    const fs::path blocker = f.temp / "blocked_dir";
    { std::ofstream(blocker) << "file-not-dir"; }
    f.deps.backup_dir = blocker.string(); f.disp.set_deps(f.deps);
    const auto write_fail = post_cfg(fresh_cfg);
    CHECK_EQ(write_fail.status, 500);
    CHECK_EQ(f.body(write_fail).value("error_code", std::string()), std::string("config_write_failed"));
    CHECK_EQ(f.config_on_disk(), original);
}

void test_command_whitelist_and_degradation() {
    Fixture f;
    const auto cmd = [](const std::string& t, Json p = Json::object()) {
        auto_qb::contracts::WebCommand c; c.type = t; c.payload = std::move(p); return c;
    };
    CHECK_EQ(app::hr_backup_command_names().size(), static_cast<std::size_t>(3));
    CHECK_EQ(f.proc.process(cmd("bogus_hr_command")).http_status, 400);
    CHECK_EQ(f.proc.process(cmd("hr_confirm_empty", Json{{"site", "SiteA"}})).http_status, 200);
    CHECK_EQ(f.proc.process(cmd("hr_refresh", Json{{"site", "SiteA"}})).http_status, 200);
    const auto bad = app::execute_hr_backup_command(cmd("unknown", Json::object()), f.deps);
    CHECK_EQ(bad.http_status, 400);
    CHECK_EQ(bad.error_code, std::string("unsupported_command"));
    const auto bad_payload = app::execute_hr_backup_command(cmd("backup_import", Json::array()), f.deps);
    CHECK_EQ(bad_payload.http_status, 400);
    CHECK_EQ(bad_payload.error_code, std::string("invalid_payload"));
    // F4/F16: command path aggregates 422 errors and passes through fatal error_code; site errors mapped.
    const auto invalid = app::execute_hr_backup_command(
        cmd("backup_import", Json{{"sections", Json{{"config_yaml", 123}}}}), f.deps);
    CHECK_EQ(invalid.http_status, 422);
    CHECK_EQ(invalid.error_code, std::string("backup_import_validation_failed"));
    const auto fatal = app::execute_hr_backup_command(
        cmd("backup_import", Json{{"sections", Json{{"config_yaml", "[broken:"}}}}), f.deps);
    CHECK_EQ(fatal.http_status, 500);
    CHECK_EQ(fatal.error_code, std::string("bundle_yaml_parse_failed"));
    const auto missing_site = app::execute_hr_backup_command(cmd("hr_confirm_empty", Json::object()), f.deps);
    CHECK_EQ(missing_site.http_status, 400);
    CHECK_EQ(missing_site.error_code, std::string("invalid_site"));
    const auto disabled_site = app::execute_hr_backup_command(
        cmd("hr_confirm_empty", Json{{"site", "SiteB"}}), f.deps);
    CHECK_EQ(disabled_site.http_status, 400);
    CHECK_EQ(disabled_site.error_code, std::string("hr_site_disabled"));
    // Bridge unavailable -> honest 503, no fabricated success.
    f.deps.runtime_post = nullptr;
    f.disp.set_deps(f.deps);
    const auto no_bridge = f.send("POST", "/api/hr/confirm-empty", R"({"site":"SiteA"})");
    CHECK_EQ(no_bridge.status, 503);
    CHECK_EQ(f.body(no_bridge).value("error_code", std::string()), std::string("command_bridge_unavailable"));
}

// F12: 详情路由 handle_torrent_detail 经 deps.hr 注入带站点 fixture 的 HrModule, 详情载荷
// torrent 的 hr_state/hr_state_text/hr_site_lane 来自站点判定(与成员行同一判定/投影口径)。
void test_torrent_detail_site_judgment() {
    Fixture f;
    app::register_torrent_detail_routes(f.disp);

    auto conf = std::make_shared<auto_qb::contracts::ConfigView>(*f.cfg());
    auto_qb::contracts::TrackerConfigView tracker;
    tracker.name = "SiteA";
    tracker.domains = {"pt.btschool.club"};
    tracker.hr.present = true;
    tracker.hr.required_seeding_time = 3 * 86400;
    tracker.hr_check = auto_qb::contracts::HrSiteCheckConfigView{};
    tracker.hr_check->enabled = true;
    tracker.hr_check->listing = "list";
    conf->trackers.push_back(std::move(tracker));

    // 站点 fixture: A 档命中种子 v1 hash。
    auto_qb::hr::HrSiteData data;
    auto_qb::hr::HrEntry e;
    e.tid = 101;
    e.lane = "A";
    e.infohash_v1 = kHash;
    e.active = true;
    data.index[101] = e;
    f.seed_hr_site("SiteA", data);

    // 本地 HrModule 用同一配置 provider, 保证 site_views() 装配出 SiteA 视图。
    auto_qb::hr::HrModule local_hr([conf]() { return conf; }, f.data.string(),
                                  []() { return 1000.0; });
    f.deps.hr = &local_hr;
    f.deps.config = conf;
    f.deps.live_config->store(conf);
    f.disp.set_deps(f.deps);

    auto_qb::contracts::SyncResult seed;
    auto_qb::contracts::Torrent t;
    t.id = kHash;
    t.hash_v1 = kHash;
    t.state = "uploading";
    t.tracker = "https://pt.btschool.club/announce";
    t.size = 1000;
    t.downloaded = 900;
    t.ratio = 0.5;
    t.seeding_time = 0;
    seed.torrents[kHash] = std::move(t);
    f.store.apply_sync(seed);

    const auto detail = f.body(f.send("GET", "/api/torrents/" + kHash));
    const Json& torrent = detail.at("torrent");
    CHECK_EQ(torrent.value("hr_state", std::string()), std::string("hr"));
    CHECK_EQ(torrent.value("hr_state_text", std::string()), std::string("受管束"));
    CHECK_EQ(torrent.value("hr_site_lane", std::string()), std::string("A"));
}

int reserve_free_port() {
#if defined(_WIN32)
    WSADATA data; WSAStartup(MAKEWORD(2, 2), &data);
#endif
#ifdef _WIN32
    const SOCKET fd = socket(AF_INET, SOCK_STREAM, 0);
#else
    const int fd = socket(AF_INET, SOCK_STREAM, 0);
#endif
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    address.sin_port = 0;
    bind(fd, reinterpret_cast<sockaddr*>(&address), sizeof(address));
    socklen_t len = sizeof(address);
    getsockname(fd, reinterpret_cast<sockaddr*>(&address), &len);
    const int port = ntohs(address.sin_port);
#if defined(_WIN32)
    closesocket(fd);
#else
    close(fd);
#endif
    return port;
}

void test_run_app_wiring_smoke() {
    // F19: verify run_app's real composition root (deps injection, dispatcher, command whitelist).
    httplib::Server qb_stub;
    std::mutex mu;
    std::condition_variable cv;
    bool release = false;
    qb_stub.Post("/api/v2/auth/login", [](const httplib::Request&, httplib::Response& res) {
        res.set_header("Set-Cookie", "SID=smoke; path=/");
        res.set_content("Ok.", "text/plain"); });
    qb_stub.Get("/api/v2/app/webapiVersion", [](const httplib::Request&, httplib::Response& res) {
        res.set_content("\"2.11.4\"", "application/json"); });
    qb_stub.Post("/api/v2/sync/maindata", [&](const httplib::Request&, httplib::Response& res) {
        std::unique_lock<std::mutex> lock(mu);
        cv.wait_for(lock, std::chrono::seconds(15), [&] { return release; });
        res.set_content(R"({"rid":1,"full_update":true,"torrents":{}})", "application/json"); });
    const int qb_port = qb_stub.bind_to_any_port("127.0.0.1");
    CHECK(qb_port > 0);
    std::thread qb_thread([&] { qb_stub.listen_after_bind(); });

    const int web_port = reserve_free_port();
    CHECK(web_port > 0);
    const auto_qb::test::ScopedTempDir root("auto-qb-hr-backup-app-smoke");
    const auto config_path = root / "config.yml";
    const auto data_dir = root / "data";
    const auto state_file = root / "state.json";
    fs::create_directories(data_dir);
    {
        std::ofstream out(config_path);
        out << "config:\n  main_tick: 2S\n  sync_interval: 2S\n  state_save_interval: 30S\n"
            << "  max_tasks_per_tick: 20\n  data_dir: " << data_dir.string()
            << "\n  state_file: " << state_file.string()
            << "\n  qbittorrent:\n    host: 127.0.0.1\n    port: " << qb_port
            << "\n    username: u\n    password: p\n"
            << "  web:\n    enabled: true\n    host: 127.0.0.1\n    port: " << web_port
            << "\n    token: smoke_tok\n    skip_local_verify: true\n"
            << "  trackers:\n    bt:\n      domains: [pt.btschool.club]\n      hr:\n        required_seeding_time: 3D\n"
            << "  hr_check:\n    enabled: true\n    min_interval: 90S\n    reuse_window: 7200S\n"
            << "    sites:\n      btschool:\n        enabled: true\n";
    }
    std::vector<std::string> args = {"auto-qb", config_path.string(), "--once"};
    std::vector<char*> argv;
    for (auto& a : args) argv.push_back(a.data());
    int rc = -1;
    std::thread app_thread([&] { rc = app::run_app(static_cast<int>(argv.size()), argv.data()); });

    const std::map<std::string, std::string> headers{{"Authorization", "Bearer smoke_tok"}};
    httplib::Client raw("127.0.0.1", web_port);
    const httplib::Headers raw_headers(headers.begin(), headers.end());
    httplib::Result status;
    for (int i = 0; i < 100 && (!status || status->status != 200); ++i) {
        status = raw.Get("/api/hr/status", raw_headers);
        if (!status || status->status != 200) std::this_thread::sleep_for(std::chrono::milliseconds(20)); }
    CHECK(status);
    if (status) {
        CHECK_EQ(status->status, 200);
        const auto status_json = Json::parse(status->body);
        CHECK_EQ(status_json.value("enabled", false), true);
        CHECK_EQ(status_json.at("sites").size(), static_cast<std::size_t>(1)); }
    const auto backup = raw.Get("/api/backup/export", raw_headers);
    CHECK(backup);
    if (backup) {
        CHECK_EQ(backup->status, 200);
        CHECK_EQ(Json::parse(backup->body).value("format", std::string()), std::string("auto-qb-config-bundle")); }
    // --once mode has no command bridge: 503 proves route + whitelist wiring (not 400 unsupported).
    const auto confirm = raw.Post("/api/hr/confirm-empty", raw_headers, R"({"site":"btschool"})", "application/json");
    CHECK(confirm);
    if (confirm) {
        CHECK_EQ(confirm->status, 503);
        CHECK_EQ(Json::parse(confirm->body).value("error_code", std::string()),
                 std::string("command_bridge_unavailable")); }
    const auto imp = raw.Post("/api/backup/import", raw_headers, "{}", "application/json");
    CHECK(imp);
    CHECK_EQ(imp->status, 400);
    CHECK_EQ(Json::parse(imp->body).value("error_code", std::string()), std::string("invalid_sections"));

    { std::lock_guard<std::mutex> lock(mu); release = true; }
    cv.notify_all();
    app_thread.join();
    CHECK_EQ(rc, 0);

    // F33: real command bridge through run_app (--ticks) completes export -> import and hot-applies.
    const int web_port2 = reserve_free_port();
    CHECK(web_port2 > 0);
    const auto_qb::test::ScopedTempDir root2("auto-qb-hr-backup-app-import");
    const auto config2 = root2 / "config.yml";
    const auto data2 = root2 / "data", state2 = root2 / "state.json";
    fs::create_directories(data2);
    {
        std::ofstream out(config2);
        out << "config:\n  main_tick: 0.5S\n  sync_interval: 2S\n  state_save_interval: 30S\n"
            << "  max_tasks_per_tick: 20\n  data_dir: " << data2.string()
            << "\n  state_file: " << state2.string()
            << "\n  qbittorrent:\n    host: 127.0.0.1\n    port: " << qb_port
            << "\n    username: u\n    password: p\n"
            << "  web:\n    enabled: true\n    host: 127.0.0.1\n    port: " << web_port2
            << "\n    token: smoke_tok\n    skip_local_verify: true\n"
            << "  trackers:\n    bt:\n      domains: [pt.btschool.club]\n      hr:\n        required_seeding_time: 3D\n"
            << "  hr_check:\n    enabled: true\n    min_interval: 90S\n    reuse_window: 7200S\n"
            << "    sites:\n      btschool:\n        enabled: true\n";
    }
    std::vector<std::string> args2 = {"auto-qb", config2.string(), "--ticks", "20"};
    std::vector<char*> argv2;
    for (auto& a : args2) argv2.push_back(a.data());
    int rc2 = -1;
    std::thread app_thread2([&] { rc2 = app::run_app(static_cast<int>(argv2.size()), argv2.data()); });
    httplib::Client raw2("127.0.0.1", web_port2);
    httplib::Result ready2;
    for (int i = 0; i < 100 && (!ready2 || ready2->status != 200); ++i) {
        ready2 = raw2.Get("/api/hr/status", raw_headers);
        if (!ready2 || ready2->status != 200) std::this_thread::sleep_for(std::chrono::milliseconds(20)); }
    CHECK(ready2);
    if (ready2) {
        CHECK_EQ(ready2->status, 200);
        const auto exported2 = raw2.Get("/api/backup/export", raw_headers);
        CHECK(exported2);
        if (exported2) {
            CHECK_EQ(exported2->status, 200);
            const auto initial2 = Json::parse(ready2->body);
            CHECK_EQ(initial2.value("worker_running", false), true);
            CHECK_EQ(initial2.value("fetch_enabled", true), false);
            CHECK_EQ(initial2.at("channel").value("token_source", std::string()), std::string("none"));
            CHECK_EQ(initial2.value("rounds", -1), 0);
            const auto bundle = Json::parse(exported2->body);
            const std::string raw_yaml = bundle.at("config_yaml").get<std::string>();
            const auto pos = raw_yaml.find("\"90S\"");
            CHECK(pos != std::string::npos);
            // 导入同时启用 HR 取数通道：/api/hr/status 的 fetch_enabled / channel 反映必须
            // 经过 app.cpp 配置回调里的 hr_runtime.apply()，删除该调用应使下面的断言变红。
            int hr_port = reserve_free_port();
            int hr_disc_port = reserve_free_port();
            for (int i = 0; i < 5 && (hr_port <= 0 || hr_disc_port <= 0 || hr_port == hr_disc_port); ++i) {
                hr_port = reserve_free_port();
                hr_disc_port = reserve_free_port();
            }
            CHECK(hr_port > 0 && hr_disc_port > 0 && hr_port != hr_disc_port);
            Json tree = Json::parse(raw_yaml);
            Json& hr_cfg = tree.at("config").at("hr_check");
            hr_cfg["min_interval"] = "77S";
            hr_cfg["channel"] = Json{{"enabled", true}, {"host", "127.0.0.1"},
                                     {"port", hr_port}, {"discovery_port", hr_disc_port},
                                     {"pairing", "off"}, {"token", "smoke_hr_token"}};
            const std::string edited = tree.dump();
            const auto imported2 = raw2.Post("/api/backup/import", raw_headers,
                Json{{"sections", Json{{"config_yaml", edited}}}}.dump(), "application/json");
            CHECK(imported2);
            if (imported2) {
                CHECK_EQ(imported2->status, 200);
                CHECK_EQ(Json::parse(imported2->body).at("applied")[0], Json("config_yaml")); }
            const auto status2 = raw2.Get("/api/hr/status", raw_headers);
            CHECK(status2);
            if (status2) {
                CHECK_EQ(status2->status, 200);
                const auto st = Json::parse(status2->body);
                CHECK_EQ(st.at("sites")[0].at("quota").value("min_interval", 0.0), 77.0);
                CHECK_EQ(st.value("worker_running", false), true);
                CHECK_EQ(st.value("fetch_enabled", false), true);
                const auto& ch = st.at("channel");
                CHECK_EQ(ch.value("enabled", false), true);
                CHECK_EQ(ch.value("listening", false), true);
                CHECK_EQ(ch.value("token_source", std::string()), std::string("config"));
                CHECK_EQ(ch.value("port", 0), hr_port);
                CHECK(st.contains("rounds")); }
            const auto export3 = raw2.Get("/api/backup/export", raw_headers);
            CHECK(export3);
            if (export3) CHECK(export3->body.find("77S") != std::string::npos);
        }
    }
    app_thread2.join();
    CHECK_EQ(rc2, 0);
    qb_stub.stop();
    qb_thread.join();
}

// 运行时接线后的 /api/hr/status 与 hr_refresh 走 HrRuntime，不再只测只读回退。
void test_hr_runtime_backed_status_and_refresh() {
    Fixture f;
    const auto cmd = [](const std::string& t, Json p = Json::object()) {
        auto_qb::contracts::WebCommand c; c.type = t; c.payload = std::move(p); return c;
    };
    auto cfg = f.cfg();
    auto live = std::make_shared<std::atomic<std::shared_ptr<const auto_qb::contracts::ConfigView>>>(cfg);
    auto_qb::hr::HrRuntime runtime([live]() { return live->load(); }, f.data.string());
    std::string error;
    CHECK(runtime.start(error));
    CHECK(runtime.running());
    f.deps.hr_runtime = &runtime;
    f.disp.set_deps(f.deps);

    const auto st = f.body(f.send("GET", "/api/hr/status"));
    CHECK_EQ(st.at("worker_running"), true);
    CHECK_EQ(st.at("fetch_enabled"), false);
    CHECK_EQ(st.at("rounds"), 0);
    CHECK(st.at("channel").contains("silent_for"));
    CHECK_EQ(st.at("channel").at("token_source"), std::string("none"));

    const auto refresh = f.proc.process(cmd("hr_refresh", Json{{"site", "SiteA"}}));
    CHECK_EQ(refresh.http_status, 200);
    CHECK_EQ(refresh.result.at("ok"), true);
    CHECK_EQ(refresh.result.at("requested").size(), 1U);
    CHECK_EQ(refresh.result.at("requested")[0], std::string("SiteA"));

    // 站点文件由运行时独占写，路由只读；等待取数线程消费 force 旗标后状态反映一轮结果。
    for (int i = 0; i < 100 && f.body(f.send("GET", "/api/hr/status")).at("rounds").get<int>() < 1; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    const auto st2 = f.body(f.send("GET", "/api/hr/status"));
    CHECK(st2.at("rounds").get<int>() >= 1);
    CHECK_EQ(st2.at("last_results").size(), 1U);
    CHECK_EQ(st2.at("last_results")[0].at("action"), std::string("no-channel"));

    // 配置侧 HR 关闭时运行时受理为空 → 409 无可取数站点。
    auto disabled = std::make_shared<auto_qb::contracts::ConfigView>(*cfg);
    disabled->hr_check.enabled = false;
    live->store(disabled);
    const auto none = f.proc.process(cmd("hr_refresh", Json{{"site", "SiteA"}}));
    CHECK_EQ(none.http_status, 409);
    CHECK_EQ(none.error_code, std::string("hr_runtime_unavailable"));
    live->store(cfg);

    // 配置热更新启用取数通道：runtime.apply 重启后 /api/hr/status 立即反映新配置，
    // rounds 在新配置下继续推进；关闭通道再 apply 回到只读共享。
    int hr_port = reserve_free_port();
    CHECK(hr_port > 0);
    auto enabled = std::make_shared<auto_qb::contracts::ConfigView>(*cfg);
    enabled->hr_check.channel.enabled = true;
    enabled->hr_check.channel.host = "127.0.0.1";
    enabled->hr_check.channel.port = hr_port;
    enabled->hr_check.channel.discovery_port = 0;
    enabled->hr_check.channel.pairing = "off";
    enabled->hr_check.channel.token = "smoke_cfg_token";
    enabled->hr_check.channel.request_timeout = 0.2;
    live->store(enabled);
    if (f.deps.live_config) f.deps.live_config->store(enabled);
    std::string apply_error;
    CHECK(runtime.apply(apply_error));
    auto st3 = f.body(f.send("GET", "/api/hr/status"));
    // 取端口到 runtime.apply() 绑定之间有窗口，端口被抢时 listening 起不来，重取端口再 apply 一次。
    for (int retry = 0; retry < 2 && !st3.at("channel").value("listening", false); ++retry) {
        hr_port = reserve_free_port();
        enabled->hr_check.channel.port = hr_port;
        live->store(enabled);
        if (f.deps.live_config) f.deps.live_config->store(enabled);
        CHECK(runtime.apply(apply_error));
        st3 = f.body(f.send("GET", "/api/hr/status"));
    }
    CHECK_EQ(st3.at("worker_running"), true);
    CHECK_EQ(st3.at("fetch_enabled"), true);
    CHECK_EQ(st3.at("channel").at("enabled"), true);
    CHECK_EQ(st3.at("channel").at("listening"), true);
    CHECK_EQ(st3.at("channel").at("token_source"), std::string("config"));
    CHECK_EQ(st3.at("channel").at("port").get<int>(), hr_port);
    const int rounds_before = st3.at("rounds").get<int>();
    CHECK(rounds_before >= 1);
    const auto refresh2 = f.proc.process(cmd("hr_refresh", Json{{"site", "SiteA"}}));
    CHECK_EQ(refresh2.http_status, 200);
    CHECK_EQ(refresh2.result.at("requested").size(), 1U);
    for (int i = 0; i < 300 && f.body(f.send("GET", "/api/hr/status")).at("rounds").get<int>() <= rounds_before; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    const auto st4 = f.body(f.send("GET", "/api/hr/status"));
    CHECK(st4.at("rounds").get<int>() > rounds_before);

    auto channel_off = std::make_shared<auto_qb::contracts::ConfigView>(*enabled);
    channel_off->hr_check.channel.enabled = false;
    live->store(channel_off);
    if (f.deps.live_config) f.deps.live_config->store(channel_off);
    CHECK(runtime.apply(apply_error));
    const auto st5 = f.body(f.send("GET", "/api/hr/status"));
    CHECK_EQ(st5.at("worker_running"), true);
    CHECK_EQ(st5.at("fetch_enabled"), false);
    CHECK_EQ(st5.at("channel").at("token_source"), std::string("none"));
    CHECK_EQ(st5.at("rounds").get<int>(), st4.at("rounds").get<int>());

    runtime.stop();
    const auto stopped = f.proc.process(cmd("hr_refresh", Json::object()));
    CHECK_EQ(stopped.http_status, 409);
    CHECK_EQ(stopped.error_code, std::string("hr_runtime_unavailable"));
}

}  // namespace

int main() {
    test_hr_confirm_empty_and_refresh();
    test_hr_guards_and_status();
    test_hr_status_derived_text_and_corrupt();
    test_hr_entries_and_history();
    test_hr_history_cross_site_and_cap();
    test_backup_export();
    test_backup_export_masking_and_errors();
    test_backup_import_matrix();
    test_backup_import_hot_reload_and_readonly();
    test_backup_import_keys_guards_and_rollback();
    test_hr_write_failures_and_import_execution_errors();
    test_command_whitelist_and_degradation();
    test_torrent_detail_site_judgment();
    test_hr_runtime_backed_status_and_refresh();
    test_run_app_wiring_smoke();
    return auto_qb::test::finish("web_routes_hr_backup");
}
