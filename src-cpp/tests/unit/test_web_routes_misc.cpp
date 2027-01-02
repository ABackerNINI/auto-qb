#include "test_framework.hpp"
#include <httplib.h>
#include <atomic>
#include <cctype>
#include <chrono>
#include <condition_variable>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <stdexcept>
#include <string>
#include <thread>
#include <tuple>
#include <vector>
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/grouping/module.hpp"
#include "auto_qb/platform/http_client.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/webui/module.hpp"
#include "open_path_port.hpp"
#include "web_routes.hpp"

namespace {
using Json = auto_qb::contracts::WebJson;
using HttpResponse = auto_qb::contracts::HttpResponse;
namespace fs = std::filesystem;
const std::string kHash = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", kAbsent = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
const std::string kHash2 = "cccccccccccccccccccccccccccccccccccccccc", kHash3 = "dddddddddddddddddddddddddddddddddddddddd";
std::string jstr(const std::string& text, const std::string& hash = "") {
    return hash.empty() ? Json{{"text", text}}.dump() : Json{{"text", text}, {"hash", hash}}.dump(); }

struct EnvGuard {
    std::vector<std::pair<std::string, std::string>> saved; std::vector<std::string> added;
    void set(const char* k, const std::string& v) {
#ifdef _WIN32
        char* old = nullptr; size_t n = 0;
        if (_dupenv_s(&old, &n, k) == 0 && old) { saved.emplace_back(k, old); free(old); } else added.emplace_back(k);
        _putenv_s(k, v.c_str());
#else
        const char* old = std::getenv(k); if (old) saved.emplace_back(k, old); else added.emplace_back(k);
        setenv(k, v.c_str(), 1);
#endif
    }
    ~EnvGuard() { for (const auto& [k, v] : saved) {
#ifdef _WIN32
        _putenv_s(k.c_str(), v.c_str());
#else
        setenv(k.c_str(), v.c_str(), 1);
#endif
    } for (const auto& k : added) {
#ifdef _WIN32
        _putenv_s(k.c_str(), "");
#else
        unsetenv(k.c_str());
#endif
    } }
};

struct Stub {
    httplib::Server srv; std::thread th; int port = 0;
    std::atomic<int> shutdowns{0}, trackers_fail{0};
    std::atomic<bool> fail_info{false}, fail_shutdown{false}, fail_files{false};
    std::atomic<int> prefs_status{200};
    std::mutex mu; std::string info_json = R"([{"hash":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","id":"A","name":"A","size":2147483648,"save_path":"/tmp"}])";
    std::string trackers_json = R"([{"url":"http://newsite.example/announce","tier":0,"status":2}])";
    std::string prefs_json = R"({"resume_data_storage_type":"Legacy"})";
    std::string files_json = R"([{"name":"a.bin","size":100},{"name":"b.bin","size":200}])";
    std::string maindata_json = R"({"server_state":{"dl_info_speed":123,"up_info_speed":45,"dl_rate_limit":0,"up_rate_limit":0,"use_alt_speed_limits":false}})";
    std::map<std::string, std::string> trackers_by_id;
    Stub() {
        srv.Get("/api/v2/torrents/info", [this](const httplib::Request&, httplib::Response& r) {
            if (fail_info) { r.status = 500; return; }
            std::lock_guard<std::mutex> lk(mu); r.set_content(info_json, "application/json"); });
        srv.Get("/api/v2/torrents/trackers", [this](const httplib::Request& q, httplib::Response& r) {
            if (trackers_fail.load() > 0) { --trackers_fail; r.status = 500; return; }
            std::lock_guard<std::mutex> lk(mu);
            const auto it = trackers_by_id.find(q.get_param_value("hash"));
            r.set_content(it == trackers_by_id.end() ? trackers_json : it->second, "application/json"); });
        srv.Get("/api/v2/app/preferences", [this](const httplib::Request&, httplib::Response& r) {
            std::lock_guard<std::mutex> lk(mu); r.status = prefs_status.load(); r.set_content(prefs_json, "application/json"); });
        srv.Get("/api/v2/torrents/files", [this](const httplib::Request&, httplib::Response& r) {
            if (fail_files) { r.status = 500; return; }
            std::lock_guard<std::mutex> lk(mu); r.set_content(files_json, "application/json"); });
        srv.Post("/api/v2/sync/maindata", [this](const httplib::Request&, httplib::Response& r) {
            std::lock_guard<std::mutex> lk(mu); r.set_content(maindata_json, "application/json"); });
        srv.Post("/api/v2/app/shutdown", [this](const httplib::Request&, httplib::Response& r) { ++shutdowns; if (fail_shutdown) r.status = 500; });
        port = srv.bind_to_any_port("127.0.0.1"); th = std::thread([this] { srv.listen_after_bind(); }); srv.wait_until_ready(); }
    ~Stub() { srv.stop(); if (th.joinable()) th.join(); }
};

// open-path 接缝替身: 能力可拨; 记录入队项; 内存结果队列可被 drain。
struct TestOpenPathPort final : public auto_qb::app::OpenPathPort {
    std::atomic<bool> capable{false};
    std::atomic<bool> ok{true};
    std::mutex mu;
    std::vector<std::pair<std::string, bool>> submitted;
    std::vector<std::tuple<std::string, Json, std::string>> results;
    bool can_open_path() const override { return capable.load(); }
    Json enqueue_open(const std::string& path, bool select) override {
        const Json result = ok.load() ? Json{{"ok", true}} : Json{{"ok", false}, {"error", "boom"}};
        const std::string error = ok.load() ? std::string() : std::string("boom");
        { std::lock_guard<std::mutex> lk(mu);
          submitted.emplace_back(path, select);
          results.emplace_back("cmd-1", result, error); }
        return Json{{"queued", true}, {"cmd_id", "cmd-1"}, {"result", result}, {"error", error}};
    }
    void drain_open_results(const std::function<void(const std::string& id, const Json& res, const std::string& error)>& sink) override {
        std::lock_guard<std::mutex> lk(mu);
        for (auto& [id, res, err] : results) sink(id, res, err);
        results.clear();
    }
};

// LocalOpenPathPort 替身打开器: 记录入参, 可拨成功/失败, 不在单测里真弹窗。
struct FakeOpenOpener {
    std::mutex mu;
    std::vector<std::pair<std::string, bool>> calls;
    auto_qb::app::OpenPathAttempt result{true, ""};
    auto_qb::app::OpenPathAttempt operator()(const std::string& path, bool select) {
        std::lock_guard<std::mutex> lk(mu); calls.emplace_back(path, select); return result;
    }
};

void wait_port_idle(const auto_qb::app::LocalOpenPathPort& port) {
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
    while (port.pending_work_count() != 0 && std::chrono::steady_clock::now() < deadline) {
        std::this_thread::sleep_for(std::chrono::milliseconds(2));
    }
    CHECK_EQ(port.pending_work_count(), static_cast<std::size_t>(0));
}

// 可控阻塞替身: 验证请求线程不在 opener 内执行, 且并发入队不被阻塞。
struct GatedOpenOpener {
    std::mutex mu;
    std::condition_variable cv;
    bool entered = false;
    bool release = false;
    std::size_t entered_count = 0;
    std::vector<std::thread::id> worker_ids;
    std::vector<std::pair<std::string, bool>> calls;

    auto_qb::app::OpenPathAttempt operator()(const std::string& path, bool select) {
        std::unique_lock<std::mutex> lk(mu);
        ++entered_count;
        entered = true;
        worker_ids.push_back(std::this_thread::get_id());
        calls.emplace_back(path, select);
        cv.notify_all();
        cv.wait(lk, [this] { return release; });
        return {true, "", -1};
    }
    void wait_entered() {
        std::unique_lock<std::mutex> lk(mu);
        CHECK(cv.wait_for(lk, std::chrono::seconds(5), [this] { return entered; }));
    }
    void open_gate() {
        { std::lock_guard<std::mutex> lk(mu); release = true; }
        cv.notify_all();
    }
};

struct Fixture {
    auto_qb::test::ScopedTempDir temp{"auto-qb-web-routes-misc"};
    fs::path root = temp / "root", outside = temp / "outside", static_dir = temp / "static", data_dir = temp / "data";
    Stub stub;
    auto_qb::qb_client::QbClient qb;
    auto_qb::torrent_store::TorrentStore store;
    auto_qb::webui::WebuiModule web;
    auto_qb::app::WebCommandProcessor proc;
    auto_qb::app::WebRouteDeps deps;
    auto_qb::app::WebRouteDispatcher disp;
    Fixture()
        : qb(qb_cfg()), web(web_cfg(), read_model(), nullptr, web_opts(),
              [](const std::string& h, int p) { return std::make_unique<auto_qb::platform::HttpServer>(h, p); }),
          proc(cfg(), nullptr, &web, (temp / "config.yml").string(), (temp / "backups").string()), deps(build_deps()), disp(deps) {
        auto_qb::platform::HttpClient::clear_thread_cache();
        fs::create_directories(root / "sub"); fs::create_directories(outside / "escape_target");
        fs::create_directories(static_dir); fs::create_directories(temp / "state"); fs::create_directories(data_dir);
        std::ofstream(static_dir / "index.html") << "<html>misc</html>"; std::ofstream(root / "file.txt") << "x";
        std::error_code ec; fs::create_directory_symlink(outside, root / "escape_link", ec);
        add_torrent("A", kHash, root.string(), (root / "file.txt").string(), "A", true);
        proc.set_domain_command_handler([this](const auto_qb::contracts::WebCommand& c) {
            if (auto_qb::app::misc_command_names().count(c.type)) return auto_qb::app::execute_misc_command(c, deps);
            return auto_qb::app::execute_webui_domain_command(c, deps); });
        auto_qb::app::register_misc_routes(disp);
        if (!web.start(false).ok) throw std::runtime_error("WebUI start failed");
        deps.runtime_post = [this] { auto_qb::app::drain_web_commands(web, proc); }; disp.set_deps(deps); }
    ~Fixture() { web.stop(); auto_qb::platform::HttpClient::clear_thread_cache(); }
    void add_torrent(const std::string& id, const std::string& hash, const std::string& save,
                     const std::string& content, const std::string& name = "A", bool full = false) {
        auto_qb::contracts::SyncResult seed; seed.full_update = full;
        auto_qb::contracts::Torrent t; t.id = id; t.hash_v1 = hash; t.state = "pausedDL";
        t.size = 2147483648; t.save_path = save; t.content_path = content; t.name = name;
        seed.torrents[id] = std::move(t); store.apply_sync(seed); }
    auto_qb::contracts::QbConfigView qb_cfg() { auto_qb::contracts::QbConfigView c;
        c.base_url = "http://127.0.0.1:" + std::to_string(stub.port); c.api_key = "dummy_token"; return c; }
    std::shared_ptr<auto_qb::contracts::ConfigView> cfg() {
        auto c = std::make_shared<auto_qb::contracts::ConfigView>(); auto rt = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
        rt->data_dir = data_dir.string(); rt->state_file = (temp / "state" / "state.json").string();
        c->runtime = rt; c->relocate.enabled = true;
        auto_qb::contracts::TrackerConfigView known; known.name = "Known"; known.domains = {"known.example"};
        c->trackers.push_back(known); return c; }
    static auto_qb::contracts::WebConfigView web_cfg() { auto_qb::contracts::WebConfigView c;
        c.enabled = true; c.host = "127.0.0.1"; c.port = 0; c.skip_local_verify = true; return c; }
    static std::shared_ptr<auto_qb::contracts::WebReadModelPort> read_model() {
        auto m = std::make_shared<auto_qb::webui::StaticWebReadModel>(); m->set_state(Json{{"status", Json::object()}}); return m; }
    auto_qb::webui::WebRuntimeOptions web_opts() { auto_qb::webui::WebRuntimeOptions o; o.static_dir = static_dir.string(); return o; }
    auto_qb::app::WebRouteDeps build_deps() { auto_qb::app::WebRouteDeps d;
        d.qb = &qb; d.store = &store; d.web = &web; d.processor = &proc; d.config = cfg();
        d.live_config = std::make_shared<std::atomic<std::shared_ptr<const auto_qb::contracts::ConfigView>>>(d.config);
        d.monotonic_now = [] { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); };
        d.command_timeout = std::chrono::milliseconds(2000); return d; }
    HttpResponse send(const std::string& method, const std::string& path, const std::string& body = "") {
        auto_qb::contracts::HttpRequest r; r.method = method; r.body = body; const auto q = path.find('?');
        r.path = q == std::string::npos ? path : path.substr(0, q);
        if (q != std::string::npos) for (std::size_t i = q + 1; i <= path.size();) {
            const auto amp = path.find('&', i); const auto seg = path.substr(i, amp == std::string::npos ? std::string::npos : amp - i); const auto eq = seg.find('=');
            auto dec = [](std::string s) { std::string o; for (std::size_t k = 0; k < s.size(); ++k) {
                if (s[k] == '+') o.push_back(' ');
                else if (s[k] == '%' && k + 2 < s.size() && std::isxdigit(static_cast<unsigned char>(s[k + 1])) && std::isxdigit(static_cast<unsigned char>(s[k + 2]))) {
                    o.push_back(static_cast<char>(std::stoi(s.substr(k + 1, 2), nullptr, 16))); k += 2; }
                else o.push_back(s[k]); } return o; };
            if (eq != std::string::npos) r.query[dec(seg.substr(0, eq))] = dec(seg.substr(eq + 1));
            if (amp == std::string::npos) break; i = amp + 1; }
        return disp.handle(r); }
    Json eval(const std::string& text, const std::string& hash = "") { return Json::parse(send("POST", "/api/expr/eval", jstr(text, hash)).body); }
    void arm_window(const char* phase) { fs::create_directories(data_dir / "relocate");
        std::ofstream(data_dir / "relocate" / "job1.spec.json") << "{}";
        std::ofstream(data_dir / "relocate" / "job1.json") << std::string("{\"phase\":\"") + phase + "\"}"; }
    auto_qb::contracts::WebCommand cmd(const std::string& t, Json p = Json::object()) {
        auto_qb::contracts::WebCommand c; c.type = t; c.payload = std::move(p); return c; }
    static std::string mkdir_body(const std::string& name, const fs::path& p) { return Json{{"name", name}, {"path", p.string()}}.dump(); }
    std::string short_key(const std::string& id) { using auto_qb::grouping::GroupingModule;
        const auto snap = store.snapshot(); const auto t = snap->find(id);
        const std::string dir = GroupingModule::path_normalize(t->save_path), prefix = dir.empty() || dir.back() == '/' ? dir : dir + "/";
        std::set<std::string> rels; for (const auto& p : {t->content_path, t->root_path}) {
            const std::string np = GroupingModule::path_normalize(p);
            if (np.size() > prefix.size() && np.compare(0, prefix.size(), prefix) == 0) rels.insert(np.substr(prefix.size())); }
        if (!t->name.empty()) rels.insert(GroupingModule::path_normalize(t->name));
        return GroupingModule::group_short_key({dir, {rels.begin(), rels.end()}}); }
};

struct Case { std::string method, path, body; int status; std::string key, value; };

void test_matrix() {
    Fixture f;
    const std::vector<Case> cases = {
        {"GET", "/api/relocate/chain", "", 422, "error_code", "invalid_hash"},
        {"GET", "/api/relocate/chain?hash=" + kAbsent, "", 404, "error_code", "torrent_not_found"},
        {"POST", "/api/relocate/finalize-now", "[]", 400, "error_code", "invalid_json"},
        {"POST", "/api/relocate/finalize-now", R"({"confirm":true})", 400, "error_code", "invalid_payload"},
        {"POST", "/api/relocate/finalize-now", R"({"confirm":false,"job_id":"job1"})", 200, "cls", "confirm"},
        {"POST", "/api/relocate/finalize-now", R"({"confirm":true,"job_id":"job1"})", 200, "cls", "blocked"},
        {"POST", "/api/relocate/bt_backup_probe", "", 200, "online", ""}, {"GET", "/api/paths", "", 200, "paths", ""},
        {"GET", "/api/fs/dirs", "", 200, "roots", ""}, {"GET", "/api/fs/dirs?path=" + f.root.string(), "", 200, "dirs", ""},
        {"GET", "/api/fs/dirs?path=" + f.outside.string(), "", 403, "error_code", "path_outside_roots"},
        {"GET", "/api/fs/dirs?path=" + (f.root / ".." / ".." / "outside").string(), "", 403, "error_code", "path_outside_roots"},
        {"GET", "/api/fs/dirs?path=" + (f.root / "escape_link").string(), "", 403, "error_code", "path_outside_roots"},
        {"GET", "/api/fs/dirs?path=" + (f.root / "missing").string(), "", 404, "error_code", "dir_not_found"},
        {"POST", "/api/fs/mkdir", "[]", 400, "error_code", "invalid_json"},
        {"POST", "/api/fs/mkdir", Fixture::mkdir_body("../evil", f.root), 400, "error_code", "invalid_folder_name"},
        {"POST", "/api/fs/mkdir", Fixture::mkdir_body("ok", f.outside), 403, "error_code", "path_outside_roots"},
        {"POST", "/api/fs/mkdir", Fixture::mkdir_body("ok", f.root / "missing"), 404, "error_code", "dir_not_found"},
        {"POST", "/api/fs/mkdir", Fixture::mkdir_body("file.txt", f.root), 409, "error_code", "file_exists"},
        {"POST", "/api/fs/mkdir", Fixture::mkdir_body("newdir", f.root), 200, "existed", ""},
        {"POST", "/api/open-path", "[]", 400, "error_code", "invalid_json"},
        {"POST", "/api/open-path", R"({"kind":"bad"})", 400, "error_code", "invalid_kind"},
        {"POST", "/api/open-path", R"({"kind":"group","key":"bad!"})", 400, "error_code", "invalid_group_key"},
        {"POST", "/api/open-path", R"({"kind":"group","key":"11111111111111111111111111111111"})", 404, "error_code", "group_not_found"},
        {"POST", "/api/open-path", R"({"kind":"torrent","hash":")" + kAbsent + "\"}", 404, "error_code", "torrent_not_found"},
        {"POST", "/api/open-path", R"({"kind":"torrent","hash":")" + kHash + "\"}", 501, "error_code", "open_path_unsupported"},
        {"POST", "/api/open-path", Json{{"kind", "group"}, {"key", f.short_key("A")}}.dump(), 501, "error_code", "open_path_unsupported"},
        {"GET", "/api/keys", "", 200, "template", "aqb-default"}, {"PUT", "/api/keys", "[]", 422, "error_code", "invalid_keys_doc"},
        {"PUT", "/api/keys", R"({"schema_version":1,"template":"t","overrides":{"k":"bad key"}})", 422, "error_code", "invalid_keys_doc"},
        {"GET", "/api/sites/missing", "", 200, "sites", ""}, {"POST", "/api/expr/eval", "[]", 400, "error_code", "invalid_json"},
        {"POST", "/api/expr/eval", R"({"text":123})", 200, "ok", ""},
        {"POST", "/api/expr/eval", R"({"text":"tor.size > 1GiB","hash":[]})", 200, "ok", ""},
        {"POST", "/api/expr/eval", jstr(""), 200, "ok", ""},
        {"POST", "/api/expr/eval", jstr("tor.size > 1GiB"), 200, "used", ""},
        {"POST", "/api/expr/eval", jstr("tor.size > 1GiB and tor.ratio > 1"), 200, "ok", ""}};
    for (const auto& c : cases) { const HttpResponse r = f.send(c.method, c.path, c.body);
        CHECK_EQ(r.status, c.status); const Json j = Json::parse(r.body);
        if (!c.key.empty() && !c.value.empty()) CHECK_EQ(j.value(c.key, std::string()), c.value); }
    CHECK_EQ(Json::parse(f.send("POST", "/api/expr/eval", R"({"text":123})").body).value("ok", true), false);
    CHECK_EQ(Json::parse(f.send("POST", "/api/expr/eval", R"({"text":"tor.size > 1GiB","hash":[]})").body).value("ok", true), false);
    CHECK_EQ(f.eval("tor.name > 1", kHash).value("ok", true), false);
    CHECK_EQ(Json::parse(f.send("GET", "/api/relocate/chain?hash=" + kHash).body).value("cached", false), false);
    CHECK_EQ(Json::parse(f.send("GET", "/api/relocate/chain?hash=" + kHash).body).value("cached", false), true);
    CHECK_EQ(Json::parse(f.send("GET", "/api/relocate/chain?hash=" + kHash + "&refresh=1").body).value("cached", true), false);
    const auto dirs = Json::parse(f.send("GET", "/api/fs/dirs?path=" + f.root.string()).body).at("dirs");
    CHECK_EQ(dirs.size(), 2u); CHECK_EQ(dirs[0].at("name"), std::string("newdir")); CHECK_EQ(dirs[1].at("name"), std::string("sub"));
    CHECK_EQ(fs::is_directory(f.root / "newdir"), true);
    const auto keys = R"({"schema_version":1,"template":"custom","overrides":{"save":"Ctrl+S"}})";
    CHECK_EQ(f.send("PUT", "/api/keys", keys).status, 200); CHECK_EQ(f.send("PUT", "/api/keys", keys).status, 200);
    CHECK_EQ(Json::parse(f.send("GET", "/api/keys").body).value("template", std::string()), std::string("custom"));
    CHECK_EQ(fs::exists(f.temp / "state" / "webui-keys.json.bak"), true);
    CHECK_EQ(fs::create_directory(f.temp / "state" / "webui-keys.json.tmp"), true);
    const auto failed = f.send("PUT", "/api/keys", R"({"schema_version":1,"template":"other","overrides":{}})");
    CHECK_EQ(failed.status, 500); CHECK_EQ(Json::parse(failed.body).value("error_code", std::string()), std::string("keys_write_failed"));
    CHECK_EQ(Json::parse(f.send("GET", "/api/keys").body).value("template", std::string()), std::string("custom"));
    fs::remove_all(f.temp / "state" / "webui-keys.json.tmp");
    std::ofstream(f.temp / "state" / "webui-keys.json") << "{corrupt";
    CHECK_EQ(Json::parse(f.send("GET", "/api/keys").body).value("template", std::string()), std::string("custom"));
    const auto sites = Json::parse(f.send("GET", "/api/sites/missing").body);
    CHECK_EQ(sites.at("sites")[0].at("domain"), std::string("newsite.example"));
    CHECK_EQ(sites.at("sites")[0].at("entry").at("upload_speed_limit"), std::string("0KiB/s"));
    const auto ev = f.eval("tor.size > 1GiB", kHash);
    CHECK_EQ(ev.value("ok", false), true); CHECK_EQ(ev.value("value", false), true);
    CHECK_EQ(ev.at("trace").size(), 1u); CHECK_EQ(ev.at("trace")[0].at("name"), std::string("tor.size"));
    CHECK_EQ(f.eval("tor.size > 1GiB", kAbsent).value("ok", true), false);
    CHECK_EQ(auto_qb::app::execute_misc_command(f.cmd("unknown_cmd"), f.deps).http_status, 400);
    CHECK_EQ(auto_qb::app::execute_misc_command(f.cmd("open_path", {{"kind", "torrent"}, {"hash", kHash}}), f.deps).error_code, std::string("open_path_unsupported"));
    CHECK_EQ(auto_qb::app::misc_command_names().count("fs_mkdir"), 1u);
}

void test_expr_branches() {
    Fixture f;
    CHECK_EQ(f.eval(R"(tor.name ~ "regex:^a$:ignore_case")", kHash).value("value", false), true);
    CHECK_EQ(f.eval(R"(tor.name ~ "A")", kHash).value("value", false), true);
    CHECK_EQ(f.eval(R"(tor.name ~ "a")", kHash).value("value", true), false);
    CHECK_EQ(f.eval(R"(tor.name ~ "regex:[")", kHash).value("ok", false), true);
    CHECK_EQ(f.eval(R"("A" in ["A","B"])", kHash).value("value", false), true);
    CHECK_EQ(f.eval("abs(-1) > 0", kHash).value("value", false), true);
    CHECK_EQ(f.eval("(min(1,2) == 1) and (max(1,2) == 2)", kHash).value("value", false), true);
    CHECK_EQ(f.eval("days(1) == 86400", kHash).value("value", false), true);
    CHECK_EQ(f.eval("(hours(2) == 7200) and (len(tor.tags) == 0)", kHash).value("value", false), true);
    const std::string rp = Json(f.root.string()).dump();
    CHECK_EQ(f.eval("exists(" + rp + ")", kHash).value("value", false), true);
    CHECK_EQ(f.eval("freespace(" + rp + ") >= 0", kHash).value("value", false), true);
    CHECK_EQ(f.eval("(disk_total(" + rp + ") > 0) and (disk_used(" + rp + ") >= 0)", kHash).value("value", false), true);
    CHECK_EQ(f.eval("exists(" + Json(f.outside.string()).dump() + ")", kHash).value("ok", true), false);
    CHECK_EQ(f.eval("false and ((1/0) > 1)", kHash).value("value", true), false);
    CHECK_EQ(f.eval("true or ((1/0) > 1)", kHash).value("value", false), true);
    CHECK_EQ(f.eval("1/0 > 1", kHash).value("ok", true), false);
    CHECK_EQ(f.eval("unknown.size > 1", kHash).value("ok", true), false);
    CHECK_EQ(f.eval("tor.size > 10GB", kHash).value("ok", true), false);
    CHECK_EQ(f.eval("sys.time_of_day > 22:30", kHash).value("ok", false), true);
    CHECK_EQ(f.eval("tor.idle > 1", kHash).value("ok", true), false);
    CHECK_EQ(f.eval(std::string(66, '(') + "true" + std::string(66, ')'), kHash).value("ok", true), false);
    const auto tr = f.eval("exists(" + rp + ") and (tor.size > 1GiB)", kHash);
    CHECK_EQ(tr.at("trace").size(), 2u); CHECK_EQ(tr.at("trace")[0].at("kind"), std::string("call"));
    CHECK_EQ(tr.at("trace")[1].at("name"), std::string("tor.size"));
    CHECK_EQ(f.eval(R"(tor.name ~ "regex:(a+)+b")", kHash).value("ok", true), false);
    CHECK_EQ(f.eval(R"(tor.name ~ "regex:a{2,3}+")", kHash).value("ok", true), false);
    CHECK_EQ(f.eval(R"(tor.name ~ "regex:^\\D$:ignore_case")", kHash).value("value", false), true);
    CHECK_EQ(f.eval("file_count() == 2", kHash).value("value", false), true);
    f.stub.fail_files = true;
    CHECK_EQ(f.eval("file_count() > 0", kHash).value("ok", true), false);
    f.stub.fail_files = false;
    { std::lock_guard<std::mutex> lk(f.stub.mu); f.stub.files_json = "{}"; }
    CHECK_EQ(f.eval("file_count() > 0", kHash).value("ok", true), false);
    CHECK_EQ(f.eval(R"(["A","A"] == ["A"])", kHash).value("value", false), true);
    CHECK_EQ(f.eval(R"(["A","B"] != ["B","A"])", kHash).value("value", true), false);
    CHECK_EQ(f.eval("sys.dl_speed > 0", kHash).value("ok", true), false);
    f.qb.sync_maindata(0, true);
    CHECK_EQ(f.eval("sys.dl_speed == 123", kHash).value("value", false), true);
    CHECK_EQ(f.eval("sys.up_speed == 45", kHash).value("value", false), true);
    CHECK_EQ(f.eval("(sys.dl_limit == 0) and (sys.up_limit == 0)", kHash).value("value", false), true);
    CHECK_EQ(f.eval("sys.alt_speed_on == false", kHash).value("value", false), true);
    CHECK_EQ(f.eval("sys.torrent_count > 0", kHash).value("value", false), true);
    CHECK_EQ(f.eval("sys.dl_speed > 1", kHash).at("trace")[0].at("name"), std::string("sys.dl_speed"));
    CHECK_EQ(f.eval("(tor.is_paused == true) and (tor.tags_count == 0)", kHash).value("value", false), true);
    CHECK_EQ(f.eval("(tor.progress_pct == 0) and (tor.name == \"A\")", kHash).value("value", false), true);
    CHECK_EQ(f.eval("(tracker.name == \"Unknown\") and (tracker.groups == [])", kHash).value("value", false), true);
    CHECK_EQ(f.eval("round(1.6) == 2", kHash).value("value", false), true);
    const auto rep = f.eval("(freespace(" + rp + ") >= 0) and (freespace(" + rp + ") >= 0)", kHash);
    CHECK_EQ(rep.at("trace").size(), 2u);
    CHECK_EQ(rep.at("trace")[0].at("value"), rep.at("trace")[1].at("value"));
}

void test_chain_symlinks() {
    Fixture f; std::error_code ec;
    fs::create_directory_symlink(f.root / "sub", f.root / "link1", ec);
    fs::create_directory_symlink("link1", f.root / "link0", ec);
    fs::create_directory_symlink("loop_b", f.root / "loop_a", ec);
    fs::create_directory_symlink("loop_a", f.root / "loop_b", ec);
    fs::create_directory_symlink("../../outside", f.root / "sub" / "rel_escape", ec);
    for (int i = 0; i < 10; ++i) fs::create_directory_symlink("l" + std::to_string(i + 1), f.root / ("l" + std::to_string(i)), ec);
    fs::create_directory_symlink("sub", f.root / "l10", ec);
    f.add_torrent("B", kHash2, (f.root / "anchor_b").string(), (f.root / "link0").string(), "B");
    f.add_torrent("C", kHash3, (f.root / "anchor_c").string(), (f.root / "loop_a").string(), "C");
    
    const auto ok = Json::parse(f.send("GET", "/api/relocate/chain?hash=" + kHash2).body);
    
    CHECK_EQ(ok.at("nodes").size(), 3u); CHECK_EQ(ok.at("nodes")[2].at("status"), std::string("ok"));
    
    const auto kEsc = "1111111111111111111111111111111111111111";
    f.add_torrent("F", kEsc, (f.root / "anchor_f").string(), (f.root / "escape_link").string(), "F");
    
    const auto out = Json::parse(f.send("GET", "/api/relocate/chain?hash=" + std::string(kEsc) + "&refresh=1").body);
    
    CHECK_EQ(out.at("nodes").back().at("status"), std::string("outside_scope"));
    
    const auto kRel = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee";
    f.add_torrent("D", kRel, (f.root / "anchor_d").string(), (f.root / "sub" / "rel_escape").string(), "D");
    
    const auto rel = Json::parse(f.send("GET", "/api/relocate/chain?hash=" + std::string(kRel) + "&refresh=1").body);
    
    CHECK_EQ(rel.at("nodes").back().at("status"), std::string("outside_scope"));
    
    const auto cyc = Json::parse(f.send("GET", "/api/relocate/chain?hash=" + kHash3).body);
    
    CHECK_EQ(cyc.at("nodes").back().at("status"), std::string("cycle"));
    
    const auto kLim = "ffffffffffffffffffffffffffffffffffffffff";
    f.add_torrent("E", kLim, (f.root / "anchor_e").string(), (f.root / "l0").string(), "E");
    
    const auto lim = Json::parse(f.send("GET", "/api/relocate/chain?hash=" + std::string(kLim)).body);
    
    CHECK_EQ(lim.at("nodes").back().at("status"), std::string("limit"));
    f.arm_window("armed");
    
    CHECK_EQ(Json::parse(f.send("GET", "/api/relocate/chain?hash=" + kHash + "&refresh=1").body).at("finalize").at("phase"), std::string("armed"));
    { const fs::path rd = f.data_dir / "relocate";
      std::ofstream(rd / "job1.spec.json") << Json{{"bt_backup", "/tmp/BT_backup"}, {"members", Json::array({{{"hash_v1", kHash}}, {{"hash_v1", kHash2}}})}}.dump();
      std::ofstream(rd / "job1.json") << Json{{"job_id", "job1"}, {"phase", "armed"}, {"reason", "verify_failed"}, {"last_error", "核验未过: save_path 未到目标"},
          {"rewrites", {{kHash, {{"status", "rewritten"}}}}}}.dump();
      std::ofstream(rd / "daemon.127_0_0_1_8080.json") << Json{{"pid", static_cast<int>(auto_qb::test::current_process_id())}, {"ts", 1.0}}.dump(); }
    const auto face = Json::parse(f.send("GET", "/api/relocate/chain?hash=" + kHash + "&refresh=1").body).at("finalize");
    CHECK_EQ(face.at("verify_failed"), true); CHECK_EQ(face.at("pending"), 1); CHECK_EQ(face.at("daemon_stale"), true);
    CHECK_EQ(face.at("note"), std::string("核验未过: save_path 未到目标"));
    { std::ofstream(f.data_dir / "relocate" / "job1.json") << Json{{"job_id", "job1"}, {"phase", "rewritten"}, {"reason", "chain_deps"}, {"last_error", "旧根仍有依赖"}}.dump(); }
    const auto face2 = Json::parse(f.send("GET", "/api/relocate/chain?hash=" + kHash + "&refresh=1").body).at("finalize");
    CHECK_EQ(face2.at("chain_deps"), true); CHECK_EQ(face2.at("note"), std::string("旧根仍有依赖"));
    { std::ofstream(f.data_dir / "relocate" / "job1.json") << Json{{"job_id", "job1"}, {"phase", "rewritten"}, {"reason", "members_gone"}, {"last_error", "成员已删除"}}.dump(); }
    CHECK_EQ(Json::parse(f.send("GET", "/api/relocate/chain?hash=" + kHash + "&refresh=1").body).at("finalize").at("members_gone"), true);
    { std::ofstream(f.data_dir / "relocate" / "job1.json") << Json{{"job_id", "job1"}, {"phase", "armed"}, {"reason", ""}}.dump(); }
    const auto face3 = Json::parse(f.send("GET", "/api/relocate/chain?hash=" + kHash + "&refresh=1").body).at("finalize");
    CHECK_EQ(face3.at("pending"), 2); CHECK_EQ(face3.at("verify_failed"), false); CHECK_EQ(face3.at("note"), std::string());
}

void test_probe_verdicts() {
    EnvGuard env; Fixture f; 
    const fs::path cfg_root = f.temp / "cfg", data_root = f.temp / "local";
#ifdef _WIN32
    env.set("LOCALAPPDATA", data_root.string()); env.set("APPDATA", cfg_root.string());
#else
    env.set("XDG_DATA_HOME", data_root.string()); env.set("XDG_CONFIG_HOME", cfg_root.string());
#endif
    fs::create_directories(cfg_root / "qBittorrent");
    const fs::path bb = data_root / "qBittorrent" / "BT_backup";
    fs::create_directories(bb);
    auto probe = [&] { return Json::parse(f.send("POST", "/api/relocate/bt_backup_probe").body); };
    CHECK_EQ(probe().value("verdict", std::string()), std::string("miss"));
    std::ofstream(bb / (kHash + ".fastresume")) << "x";
    std::ofstream(bb / (kHash2 + ".fastresume")) << "x";
    { std::lock_guard<std::mutex> lk(f.stub.mu);
      f.stub.info_json = R"([{"hash":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","id":"A"},{"hash":"cccccccccccccccccccccccccccccccccccccccc","id":"B"}])"; }
    const auto hit = probe();
    CHECK_EQ(hit.value("verdict", std::string()), std::string("hit"));
    CHECK_EQ(hit.at("candidates")[0].at("qualified"), true);
    CHECK_EQ(hit.at("candidates")[0].at("matched_ids").size(), 2u);
    CHECK_EQ(hit.value("reason", std::string()).find("交集 2 个 TorrentID") != std::string::npos, true);
    { std::lock_guard<std::mutex> lk(f.stub.mu); f.stub.prefs_json = R"({"resume_data_storage_type":1})"; }
    CHECK_EQ(probe().value("verdict", std::string()), std::string("unusable-sqlite"));
    { std::lock_guard<std::mutex> lk(f.stub.mu); f.stub.prefs_json = R"({"resume_data_storage_type":"Legacy"})"; }
    auto cfg = f.cfg(); cfg->relocate.bt_backup = "/manual/BT_backup"; f.deps.live_config->store(cfg); f.disp.set_deps(f.deps);
    CHECK_EQ(probe().value("verdict", std::string()), std::string("manual-set"));
    auto cfg2 = f.cfg(); f.deps.live_config->store(cfg2); f.disp.set_deps(f.deps);
    fs::create_directories(cfg_root / "qBittorrent_alpha");
    const fs::path bb2 = data_root / "qBittorrent_alpha" / "BT_backup";
    fs::create_directories(bb2); std::ofstream(bb2 / "queue") << "x";
    { std::lock_guard<std::mutex> lk(f.stub.mu); f.stub.info_json = R"([{"hash":"dddddddddddddddddddddddddddddddddddddddd","id":"C"}])"; }
    CHECK_EQ(probe().value("verdict", std::string()), std::string("ambiguous"));
    std::ofstream(bb2 / (kHash + ".fastresume")) << "x"; std::ofstream(bb2 / (kHash2 + ".fastresume")) << "x";
    { std::lock_guard<std::mutex> lk(f.stub.mu);
      f.stub.info_json = R"([{"hash":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","id":"A"},{"hash":"cccccccccccccccccccccccccccccccccccccccc","id":"B"}])"; }
    CHECK_EQ(probe().value("verdict", std::string()), std::string("ambiguous"));
    CHECK_EQ(probe().value("reason", std::string()).find("2 个 hash 命中") != std::string::npos, true);
    fs::remove_all(bb2);
    { std::lock_guard<std::mutex> lk(f.stub.mu); f.stub.info_json = R"([{"hash":"dddddddddddddddddddddddddddddddddddddddd","id":"C"}])"; }
    CHECK_EQ(probe().value("verdict", std::string()), std::string("hit"));
    CHECK_EQ(probe().value("reason", std::string()).find("hash 交集为 0") != std::string::npos, true);
    { std::lock_guard<std::mutex> lk(f.stub.mu); f.stub.prefs_json = "{}"; }
    CHECK_EQ(probe().value("verdict", std::string()), std::string("hit"));
    CHECK_EQ(Json(probe().at("notes")).dump().find("缺少 resume_data_storage_type") != std::string::npos, true);
    { std::lock_guard<std::mutex> lk(f.stub.mu); f.stub.prefs_json = R"({"resume_data_storage_type":"UnknownBackend"})"; }
    CHECK_EQ(Json(probe().at("notes")).dump().find("非 Legacy 已知值") != std::string::npos, true);
    { std::lock_guard<std::mutex> lk(f.stub.mu); f.stub.prefs_json = "{bad"; }
    CHECK_EQ(Json(probe().at("notes")).dump().find("偏好不可读") != std::string::npos, true);
    f.stub.prefs_status = 500;
    { std::lock_guard<std::mutex> lk(f.stub.mu); f.stub.prefs_json = R"({"resume_data_storage_type":"Legacy"})"; }
    CHECK_EQ(Json(probe().at("notes")).dump().find("偏好不可读") != std::string::npos, true);
}

void test_sites_grouping() {
    Fixture f;
    { std::lock_guard<std::mutex> lk(f.stub.mu);
      f.stub.info_json = R"([{"hash":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","id":"A"},{"hash":"cccccccccccccccccccccccccccccccccccccccc","id":"B"},{"hash":"dddddddddddddddddddddddddddddddddddddddd","id":"C"}])";
      f.stub.trackers_by_id[kHash] = R"([{"url":"http://shared.newsite.example/announce"},{"url":"http://known.example/announce"}])";
      f.stub.trackers_by_id[kHash2] = R"([{"url":"http://shared.newsite.example/announce"},{"url":"http://other.missing.example/announce"}])";
      f.stub.trackers_by_id[kHash3] = R"([{"url":"http://third.missing.example/announce"}])"; }
    auto cfg = f.cfg(); auto_qb::contracts::TrackerConfigView dup; dup.name = "shared_newsite_example";
    cfg->trackers.push_back(dup); f.deps.live_config->store(cfg); f.disp.set_deps(f.deps);
    const auto ok = Json::parse(f.send("GET", "/api/sites/missing").body);
    CHECK_EQ(ok.at("sites").size(), 3u); CHECK_EQ(ok.at("groups").size(), 2u);
    for (const auto& s : ok.at("sites")) if (s.at("domain") == std::string("shared.newsite.example"))
        CHECK_EQ(s.at("name"), std::string("shared_newsite_example_1"));
    for (const auto& g : ok.at("groups")) if (g.at("domains").size() == 2u)
        CHECK_EQ(g.at("domains")[1], std::string("shared.newsite.example"));
    f.stub.trackers_fail = 1;
    CHECK_EQ(f.send("GET", "/api/sites/missing").status, 200);
    f.stub.trackers_fail = 2;
    CHECK_EQ(Json::parse(f.send("GET", "/api/sites/missing").body).value("error_code", std::string()), std::string("tracker_scan_batch_failed"));
}

void test_gates_and_finalize() {
    Fixture f; f.arm_window("armed");
    const auto chain = Json::parse(f.send("GET", "/api/relocate/chain?hash=" + kHash).body);
    CHECK_EQ(chain.at("finalize").at("phase"), std::string("armed"));
    const auto ok = Json::parse(f.send("POST", "/api/relocate/finalize-now", R"({"confirm":true,"job_id":"job1"})").body);
    CHECK_EQ(ok.value("cls", std::string()), std::string("ok")); CHECK_EQ(f.stub.shutdowns.load(), 1);
    f.stub.fail_shutdown = true;
    CHECK_EQ(Json::parse(f.send("POST", "/api/relocate/finalize-now", R"({"confirm":true,"job_id":"job1"})").body).value("cls", std::string()), std::string("degraded"));
    f.stub.fail_info = true; CHECK_EQ(f.send("GET", "/api/sites/missing").status, 502);
    const auto probe = f.send("POST", "/api/relocate/bt_backup_probe");
    CHECK_EQ(probe.status, 200); CHECK_EQ(Json::parse(probe.body).value("online", true), false);
    auto cfg = f.cfg(); cfg->relocate.enabled = false; f.deps.live_config->store(cfg); f.disp.set_deps(f.deps);
    CHECK_EQ(f.send("GET", "/api/relocate/chain?hash=" + kHash).status, 403);
    CHECK_EQ(f.send("POST", "/api/relocate/finalize-now", R"({"confirm":false})").status, 403);
    CHECK_EQ(f.send("POST", "/api/relocate/bt_backup_probe").status, 200);
    CHECK_EQ(auto_qb::app::execute_misc_command(f.cmd("relocate_finalize_now", {{"confirm", true}}), f.deps).error_code, std::string("relocate_disabled"));
}
std::string urlenc(const std::string& s) { static const char* hx = "0123456789ABCDEF"; std::string o;
    for (unsigned char c : s) if (std::isalnum(c) || c == '-' || c == '_' || c == '.' || c == '~' || c == '/') o.push_back(static_cast<char>(c));
    else { o.push_back('%'); o.push_back(hx[c >> 4]); o.push_back(hx[c & 15]); } return o; }

void test_r2_regressions() {
    Fixture f;
    CHECK_EQ(f.proc.process(f.cmd("fs_mkdir", {{"path", (f.root / "sub" / "..").string()}, {"name", "via_proc"}})).error_code.empty(), true);
    CHECK_EQ(fs::is_directory(f.root / "via_proc"), true);
    CHECK_EQ(auto_qb::app::execute_misc_command(f.cmd("fs_mkdir", {{"path", (f.root / "escape_link").string()}, {"name", "bad"}}), f.deps).error_code, std::string("path_outside_roots"));
    CHECK_EQ(f.proc.process(f.cmd("put_keys", {{"schema_version", 1}, {"template", "via"}, {"overrides", Json::object()}})).error_code.empty(), true);
    CHECK_EQ(f.proc.process(f.cmd("open_path", {{"kind", "torrent"}, {"hash", kHash}})).error_code, std::string("open_path_unsupported"));
    f.arm_window("armed");
    CHECK_EQ(f.proc.process(f.cmd("relocate_finalize_now", {{"confirm", false}, {"job_id", "job1"}})).result.value("cls", std::string()), std::string("confirm"));
    CHECK_EQ(f.proc.process(f.cmd("unknown_cmd")).error_code, std::string("unsupported_command"));
    CHECK_EQ(auto_qb::app::execute_misc_command(f.cmd("fs_mkdir"), f.deps).error_code, std::string("invalid_payload"));
    CHECK_EQ(auto_qb::app::execute_misc_command(f.cmd("fs_mkdir", {{"path", f.root.string()}, {"name", "../x"}}), f.deps).error_code, std::string("invalid_folder_name"));
    CHECK_EQ(auto_qb::app::execute_misc_command(f.cmd("fs_mkdir", {{"path", f.outside.string()}, {"name", "x"}}), f.deps).error_code, std::string("path_outside_roots"));
    CHECK_EQ(auto_qb::app::execute_misc_command(f.cmd("put_keys", Json::array()), f.deps).error_code, std::string("invalid_payload"));
    CHECK_EQ(auto_qb::app::execute_misc_command(f.cmd("put_keys", {{"schema_version", 2}}), f.deps).error_code, std::string("invalid_keys_doc"));
    CHECK_EQ(f.send("POST", "/api/open-path", R"({"kind":"torrent"})").status, 400);
    f.add_torrent("X", kAbsent, (f.root / "gone_dir").string(), (f.root / "gone.txt").string(), "X");
    CHECK_EQ(Json::parse(f.send("POST", "/api/open-path", R"({"kind":"torrent","hash":")" + kAbsent + "\"}").body).value("error_code", std::string()), std::string("open_target_not_found"));
    f.add_torrent("Y", kHash3, f.root.string(), (f.root / "escape_link" / "escape_target").string(), "Y");
    CHECK_EQ(Json::parse(f.send("POST", "/api/open-path", R"({"kind":"torrent","hash":")" + kHash3 + "\"}").body).value("error_code", std::string()), std::string("path_outside_roots"));
    { auto_qb::contracts::SyncResult s; auto_qb::contracts::Torrent t;
      t.id = "B"; t.hash_v1 = kHash2; t.state = "pausedDL"; t.save_path = f.root.string();
      t.root_path = (f.root / "file.txt").string(); t.name = "A"; s.torrents["B"] = std::move(t); f.store.apply_sync(s); }
    CHECK_EQ(Json::parse(f.send("POST", "/api/open-path", Json{{"kind", "group"}, {"key", f.short_key("A")}}.dump()).body).value("error_code", std::string()), std::string("open_path_unsupported"));
    const fs::path uni = f.root / "sub with space 中文"; fs::create_directories(uni);
    CHECK_EQ(f.send("GET", "/api/fs/dirs?path=" + urlenc(uni.string())).status, 200);
    CHECK_EQ(f.send("GET", "/api/fs/dirs?path=" + urlenc(f.outside.string())).status, 403);
    fs::remove(f.temp / "state" / "webui-keys.json.bak");
    CHECK_EQ(fs::create_directory(f.temp / "state" / "webui-keys.json.bak"), true);
    const auto bakfail = f.send("PUT", "/api/keys", R"({"schema_version":1,"template":"new","overrides":{}})");
    CHECK_EQ(bakfail.status, 500);
    CHECK_EQ(Json::parse(bakfail.body).value("error_code", std::string()), std::string("keys_write_failed"));
    CHECK_EQ(Json::parse(f.send("GET", "/api/keys").body).value("template", std::string()), std::string("via"));
}

void test_open_path_seam() {
    Fixture f;
    TestOpenPathPort port;
    f.deps.open_path = &port; f.disp.set_deps(f.deps);
    // 能力 false: 即时 501, 文案对齐 Python file_access.py:357, 不投递命令。
    const auto off = f.send("POST", "/api/open-path", R"({"kind":"torrent","hash":")" + kHash + "\"}");
    CHECK_EQ(off.status, 501);
    CHECK_EQ(Json::parse(off.body).value("error_code", ""), std::string("open_path_unsupported"));
    // 能力 true: 路由层由快照派生路径后入队 {queued, cmd_id}, 请求线程不同步等 Shell。
    port.capable.store(true);
    const auto on = f.send("POST", "/api/open-path", R"({"kind":"torrent","hash":")" + kHash + "\"}");
    CHECK_EQ(on.status, 200);
    const auto oj = Json::parse(on.body);
    CHECK_EQ(oj.value("queued", false), true);
    CHECK_EQ(oj.value("cmd_id", ""), std::string("cmd-1"));
    { std::lock_guard<std::mutex> lk(port.mu);
      CHECK_EQ(port.submitted.size(), 1U);
      CHECK_EQ(port.submitted[0].first, (f.root / "file.txt").generic_string());
      CHECK_EQ(port.submitted[0].second, true); }
    // 延迟回执经结果队列 drain 交给 sink(单写者口径在 S3b/S4 主循环落地)。
    Json drained; std::string drained_id; std::string drained_err;
    port.drain_open_results([&](const std::string& id, const Json& res, const std::string& err) {
        drained_id = id; drained = res; drained_err = err; });
    CHECK_EQ(drained_id, std::string("cmd-1"));
    CHECK_EQ(drained.value("ok", false), true);
    CHECK_EQ(drained_err, std::string());
    CHECK_EQ(f.web.commands().result_for("cmd-1").status, std::string("completed"));
}

void test_local_open_port() {
    Fixture f;
    FakeOpenOpener opener;
    auto_qb::app::LocalOpenPathPort port(
        std::optional<bool>(true), [&](const std::string& p, bool s) { return opener(p, s); });
    CHECK_EQ(port.can_open_path(), true);
    // 已存在文件 + select: 受理只回 queued/cmd_id, worker 异步执行后成功回执 truth 携 opened/select。
    const auto receipt = port.enqueue_open((f.root / "file.txt").string(), true);
    CHECK_EQ(receipt.value("queued", false), true);
    CHECK(!receipt.contains("result"));
    const std::string cmd_id = receipt.value("cmd_id", "");
    CHECK(!cmd_id.empty());
    wait_port_idle(port);
    { std::lock_guard<std::mutex> lk(opener.mu);
      CHECK_EQ(opener.calls.size(), 1U);
      CHECK_EQ(opener.calls[0].first, (f.root / "file.txt").string());
      CHECK_EQ(opener.calls[0].second, true); }
    Json drained; std::string drained_id; std::string drained_err;
    port.drain_open_results([&](const std::string& id, const Json& res, const std::string& err) {
        drained_id = id; drained = res; drained_err = err; });
    CHECK_EQ(drained_id, cmd_id);
    CHECK_EQ(drained.value("ok", false), true);
    CHECK_EQ(drained_err, std::string());
    CHECK_EQ(drained.at("truth").at("opened"), (f.root / "file.txt").string());
    CHECK_EQ(drained.at("truth").at("select"), true);
    // 不存在路径: 失败回执, 替身不被调用(路由层 404 之外的端口防御)。
    const auto missing = port.enqueue_open((f.root / "nope.txt").string(), false);
    wait_port_idle(port);
    Json d2; std::string id2, e2;
    port.drain_open_results([&](const std::string& id, const Json& res, const std::string& err) { id2 = id; d2 = res; e2 = err; });
    CHECK_EQ(missing.value("cmd_id", ""), id2);
    CHECK_EQ(d2.value("ok", true), false);
    CHECK(!d2.value("error", "").empty());
    CHECK(!e2.empty());
    { std::lock_guard<std::mutex> lk(opener.mu); CHECK_EQ(opener.calls.size(), 1U); }
    // 打开器失败: 错误原样进回执。
    opener.result = {false, "boom"};
    const auto failed = port.enqueue_open(f.root.string(), false);
    wait_port_idle(port);
    Json d3; std::string id3, e3;
    port.drain_open_results([&](const std::string& id, const Json& res, const std::string& err) { id3 = id; d3 = res; e3 = err; });
    CHECK_EQ(failed.value("cmd_id", ""), id3);
    CHECK_EQ(d3.value("ok", true), false);
    CHECK_EQ(d3.value("error", ""), std::string("boom"));
    CHECK_EQ(e3, std::string("boom"));
    // 显式能力 false(once/无头构建)。
    auto_qb::app::LocalOpenPathPort off(std::optional<bool>(false));
    CHECK_EQ(off.can_open_path(), false);
}

void test_open_path_command_channel() {
    Fixture f;
    FakeOpenOpener opener;
    auto_qb::app::LocalOpenPathPort port(
        std::optional<bool>(true), [&](const std::string& p, bool s) { return opener(p, s); });
    f.deps.open_path = &port;
    // 能力 true: 命令层解析 {path, select} 后入队, 受理即回 queued/cmd_id; worker 异步执行。
    const auto out = auto_qb::app::execute_misc_command(
        f.cmd("open_path", {{"path", f.root.string()}, {"select", false}}), f.deps);
    CHECK_EQ(out.error_code.empty(), true);
    CHECK_EQ(out.result.value("queued", false), true);
    CHECK(!out.result.value("cmd_id", "").empty());
    wait_port_idle(port);
    { std::lock_guard<std::mutex> lk(opener.mu);
      CHECK_EQ(opener.calls.size(), 1U);
      CHECK_EQ(opener.calls[0].second, false); }
    Json drained_ok; std::string drained_id;
    port.drain_open_results([&](const std::string& id, const Json& res, const std::string&) {
        drained_id = id; drained_ok = res; });
    CHECK_EQ(drained_id, out.result.value("cmd_id", ""));
    CHECK_EQ(drained_ok.value("ok", false), true);
    // 缺 path: 400 invalid_payload。
    const auto bad = auto_qb::app::execute_misc_command(f.cmd("open_path", Json{{"select", true}}), f.deps);
    CHECK_EQ(bad.error_code, std::string("invalid_payload"));
    // 打开器失败(异步): 入队受理成功, 失败终态由 drain 如实投递, 不伪造 ok。
    opener.result = {false, "boom"};
    const auto failed = auto_qb::app::execute_misc_command(
        f.cmd("open_path", {{"path", f.root.string()}, {"select", false}}), f.deps);
    CHECK_EQ(failed.error_code.empty(), true);
    wait_port_idle(port);
    Json drained_fail; std::string fail_err;
    port.drain_open_results([&](const std::string&, const Json& res, const std::string& err) {
        drained_fail = res; fail_err = err; });
    CHECK_EQ(drained_fail.value("ok", true), false);
    CHECK_EQ(drained_fail.value("error", ""), std::string("boom"));
    CHECK_EQ(fail_err, std::string("boom"));
    // 同步替身端口返回失败 result 时: 如实回 open_path_failed/502, 不伪造 ok。
    TestOpenPathPort sync_port;
    sync_port.capable.store(true);
    sync_port.ok.store(false);
    f.deps.open_path = &sync_port;
    const auto sync_failed = auto_qb::app::execute_misc_command(
        f.cmd("open_path", {{"path", f.root.string()}, {"select", false}}), f.deps);
    CHECK_EQ(sync_failed.http_status, 502);
    CHECK_EQ(sync_failed.error_code, std::string("open_path_failed"));
    CHECK(!sync_failed.error.empty());
    // 无端口(能力 false): 即时 501, 不入队。
    f.deps.open_path = nullptr;
    const auto off = auto_qb::app::execute_misc_command(
        f.cmd("open_path", {{"path", f.root.string()}}), f.deps);
    CHECK_EQ(off.error_code, std::string("open_path_unsupported"));
}
// 端到端: 直连路由返回 queued/cmd_id; worker 落终态后主循环 drain 把同一 cmd_id
// 投影进命令注册表, /api/cmd/{id} 查得 completed/failed, 不挂 pending 等轮询超时。
void test_open_path_registry_projection() {
    Fixture f;
    FakeOpenOpener opener;
    auto_qb::app::LocalOpenPathPort port(
        std::optional<bool>(true), [&](const std::string& p, bool s) { return opener(p, s); });
    f.deps.open_path = &port; f.disp.set_deps(f.deps);
    auto drain_to_registry = [&] {
        port.drain_open_results([&](const std::string& id, const Json& res, const std::string& err) {
            f.web.commands().complete(id, res, err);
        });
    };
    // 成功: 终态经 drain 后注册表 completed, 携 truth.opened/select。
    const auto on = f.send("POST", "/api/open-path", R"({"kind":"torrent","hash":")" + kHash + "\"}");
    CHECK_EQ(on.status, 200);
    const std::string id = Json::parse(on.body).value("cmd_id", "");
    CHECK(!id.empty());
    wait_port_idle(port);
    drain_to_registry();
    const auto rec = f.web.commands().result_for(id);
    CHECK_EQ(rec.status, std::string("completed"));
    CHECK_EQ(rec.result.at("truth").at("opened"), (f.root / "file.txt").generic_string());
    CHECK_EQ(rec.result.at("truth").at("select"), true);
    // 失败: 注册表内 failed, error 透传, 不记成 completed。
    opener.result = {false, "boom"};
    const auto on2 = f.send("POST", "/api/open-path", R"({"kind":"torrent","hash":")" + kHash + "\"}");
    CHECK_EQ(on2.status, 200);
    const std::string id2 = Json::parse(on2.body).value("cmd_id", "");
    CHECK(!id2.empty());
    wait_port_idle(port);
    drain_to_registry();
    const auto rec2 = f.web.commands().result_for(id2);
    CHECK_EQ(rec2.status, std::string("failed"));
    CHECK_EQ(rec2.result.value("error", ""), std::string("boom"));
    CHECK_EQ(rec2.error, std::string("boom"));
}
// 退出码记录: 成功 spawn 回执仍 ok=true; 非零退出码只记内部 exit_code, 不进 web JSON
// (对齐 Python subprocess.run(check=False), 不按非零判失败; 未回收记 -1)。
void test_open_path_exit_codes() {
    Fixture f;
    FakeOpenOpener opener;
    auto_qb::app::LocalOpenPathPort port(
        std::optional<bool>(true), [&](const std::string& p, bool s) { return opener(p, s); });

    auto drain_one = [&] {
        Json out;
        port.drain_open_results([&](const std::string&, const Json& res, const std::string&) { out = res; });
        return out;
    };

    opener.result = {true, "", 0};
    const auto r0 = port.enqueue_open((f.root / "file.txt").string(), true);
    wait_port_idle(port);
    CHECK_EQ(port.exit_code_for(r0.value("cmd_id", "")), 0);
    CHECK_EQ(drain_one().value("ok", false), true);

    opener.result = {true, "", 7};  // 非零退出码: 仍记成功, 退出码内部记录
    const auto r7 = port.enqueue_open((f.root / "file.txt").string(), false);
    wait_port_idle(port);
    CHECK_EQ(port.exit_code_for(r7.value("cmd_id", "")), 7);
    CHECK_EQ(drain_one().value("ok", false), true);

    opener.result = {true, "", -1};  // 未回收/未知
    const auto rn = port.enqueue_open(f.root.string(), false);
    wait_port_idle(port);
    CHECK_EQ(port.exit_code_for(rn.value("cmd_id", "")), -1);
    drain_one();

    opener.result = {false, "boom", -1};
    const auto rf = port.enqueue_open(f.root.string(), false);
    wait_port_idle(port);
    CHECK_EQ(port.exit_code_for(rf.value("cmd_id", "")), -1);
    CHECK_EQ(drain_one().value("ok", true), false);
}

// 隔离线程 + 队列: 请求线程只入队; opener 阻塞期间多线程并发入队立即返回,
// 所有 spawn 在同一条 worker 线程串行执行, 终态经 drain 逐条恰好交付一次。
void test_open_path_worker_isolation_and_concurrency() {
    Fixture f;
    GatedOpenOpener opener;
    auto_qb::app::LocalOpenPathPort port(
        std::optional<bool>(true), [&](const std::string& p, bool s) { return opener(p, s); });
    const auto caller_id = std::this_thread::get_id();

    // 第一条入队: worker 进 opener 后被门闩挡住, 此时入队早已返回。
    const auto first = port.enqueue_open((f.root / "file.txt").string(), true);
    CHECK_EQ(first.value("queued", false), true);
    opener.wait_entered();

    constexpr int kThreads = 6;
    constexpr int kPerThread = 4;
    std::vector<std::vector<std::string>> ids(kThreads);
    std::vector<std::thread> callers;
    for (int t = 0; t < kThreads; ++t) {
        callers.emplace_back([&, t] {
            for (int i = 0; i < kPerThread; ++i) {
                const auto r = port.enqueue_open(f.root.string(), false);
                CHECK_EQ(r.value("queued", false), true);
                ids[t].push_back(r.value("cmd_id", ""));
            }
        });
    }
    for (auto& th : callers) th.join();
    // 门闩仍关闭: 队列已收满全部请求, 请求线程零阻塞且未触发 spawn。
    { std::lock_guard<std::mutex> lk(opener.mu);
      CHECK_EQ(opener.entered_count, 1U);
      CHECK(opener.worker_ids[0] != caller_id); }
    CHECK_EQ(port.pending_work_count(), static_cast<std::size_t>(1 + kThreads * kPerThread));

    opener.open_gate();
    wait_port_idle(port);
    { std::lock_guard<std::mutex> lk(opener.mu);
      CHECK_EQ(opener.entered_count, static_cast<std::size_t>(1 + kThreads * kPerThread));
      CHECK_EQ(opener.calls.size(), opener.entered_count);
      for (const auto wid : opener.worker_ids) {
          CHECK(wid != caller_id);
          CHECK(wid == opener.worker_ids[0]);  // 单 worker 串行(COM STA 同线程)
      } }

    std::set<std::string> seen;
    int drained = 0;
    port.drain_open_results([&](const std::string& id, const Json& res, const std::string& err) {
        CHECK(seen.insert(id).second);  // 每条终态恰好一次
        CHECK_EQ(res.value("ok", false), true);
        CHECK_EQ(err, std::string());
        ++drained;
    });
    CHECK_EQ(drained, 1 + kThreads * kPerThread);
    CHECK(seen.count(first.value("cmd_id", "")) == 1U);
    for (const auto& row : ids) for (const auto& id : row) CHECK(seen.count(id) == 1U);
    // 二次 drain 为空(终态不重复投递)。
    int again = 0;
    port.drain_open_results([&](const std::string&, const Json&, const std::string&) { ++again; });
    CHECK_EQ(again, 0);
}

// 异常路径: worker 捕获 opener 的 std::exception / 非 std 异常后落失败终态且继续存活。
// 停机竞态: enqueue_open 回 queued:false 时, 路由与命令通道都如实回 503
// open_path_unavailable, 不伪造 queued:true 让 /api/cmd/{id} 挂 pending 超时。
struct RejectingOpenPathPort final : public auto_qb::app::OpenPathPort {
    bool can_open_path() const override { return true; }
    Json enqueue_open(const std::string&, bool) override {
        return Json{{"queued", false}, {"cmd_id", "cmd-rejected"}, {"error", "打开器已停止, 无法入队"}};
    }
    void drain_open_results(const std::function<void(const std::string&, const Json&, const std::string&)>&) override {}
};

void test_open_path_reject_receipt() {
    Fixture f;
    RejectingOpenPathPort rejecting;
    f.deps.open_path = &rejecting;
    f.disp.set_deps(f.deps);
    const auto route = f.send("POST", "/api/open-path", R"({"kind":"torrent","hash":")" + kHash + "\"}");
    CHECK_EQ(route.status, 503);
    CHECK_EQ(Json::parse(route.body).value("error_code", ""), std::string("open_path_unavailable"));
    const auto cmd = auto_qb::app::execute_misc_command(
        f.cmd("open_path", {{"path", f.root.string()}, {"select", false}}), f.deps);
    CHECK_EQ(cmd.http_status, 503);
    CHECK_EQ(cmd.error_code, std::string("open_path_unavailable"));
    CHECK_EQ(f.web.commands().result_for("cmd-rejected").status, std::string("pending"));  // 未伪造终态

    FakeOpenOpener opener;
    auto_qb::app::LocalOpenPathPort stopped(std::optional<bool>(true),
        [&](const std::string& p, bool s) { return opener(p, s); });
    stopped.stop();
    CHECK_EQ(stopped.can_open_path(), false);
    f.deps.open_path = &stopped;
    f.disp.set_deps(f.deps);
    const auto off = f.send("POST", "/api/open-path", R"({"kind":"torrent","hash":")" + kHash + "\"}");
    CHECK_EQ(off.status, 501);
    CHECK_EQ(Json::parse(off.body).value("error_code", ""), std::string("open_path_unsupported"));
}

void test_open_path_worker_exception_handling() {
    Fixture f;
    std::atomic<int> calls{0};
    auto_qb::app::LocalOpenPathPort port(
        std::optional<bool>(true), [&](const std::string&, bool) -> auto_qb::app::OpenPathAttempt {
            const int n = ++calls;
            if (n == 1) throw std::runtime_error("std-boom");
            if (n == 2) throw 42;
            return {true, "", -1};
        });
    std::set<std::string> accepted;
    for (int i = 0; i < 3; ++i) {
        const auto r = port.enqueue_open((f.root / "file.txt").string(), false);
        CHECK_EQ(r.value("queued", false), true);
        accepted.insert(r.value("cmd_id", ""));
    }
    wait_port_idle(port);
    std::map<std::string, std::string> errors;
    port.drain_open_results([&](const std::string& id, const Json& res, const std::string& err) {
        CHECK_EQ(accepted.count(id), 1U);
        errors[id] = res.value("error", "");
        CHECK_EQ(err, res.value("error", ""));
    });
    CHECK_EQ(errors.size(), static_cast<std::size_t>(3));
    const auto it = accepted.begin();
    CHECK(errors[*std::next(it, 0)].find("std-boom") != std::string::npos);
    CHECK(errors[*std::next(it, 1)].find("未知异常") != std::string::npos);
    CHECK(errors[*std::next(it, 2)].empty());  // worker 存活, 后续请求成功
}

// 并发 drain: worker 持续落终态与主线程 drain 交错时, cmd_id 集合不重不漏、不死锁。
void test_open_path_concurrent_drain() {
    Fixture f;
    FakeOpenOpener opener;
    auto_qb::app::LocalOpenPathPort port(
        std::optional<bool>(true), [&](const std::string& p, bool s) { return opener(p, s); });
    constexpr int kTotal = 60;
    std::set<std::string> accepted;
    std::mutex mu;
    std::thread producer([&] {
        for (int i = 0; i < kTotal; ++i) {
            const auto r = port.enqueue_open((f.root / "file.txt").string(), false);
            CHECK_EQ(r.value("queued", false), true);
            std::lock_guard<std::mutex> lk(mu);
            accepted.insert(r.value("cmd_id", ""));
        }
    });
    std::set<std::string> drained;
    std::atomic<bool> stop_drain{false};
    std::thread drainer([&] {
        while (!stop_drain.load() || port.pending_work_count() != 0) {
            port.drain_open_results([&](const std::string& id, const Json&, const std::string&) {
                std::lock_guard<std::mutex> lk(mu);
                CHECK(drained.insert(id).second);
            });
            std::this_thread::yield();
        }
    });
    producer.join();
    wait_port_idle(port);
    stop_drain.store(true);
    drainer.join();
    port.drain_open_results([&](const std::string& id, const Json&, const std::string&) {
        std::lock_guard<std::mutex> lk(mu);
        CHECK(drained.insert(id).second);
    });
    CHECK_EQ(drained.size(), static_cast<std::size_t>(kTotal));
    CHECK(drained == accepted);
}

// 退出纪律: 在途 + 排队积压 + stop/enqueue 并发交错时, 每个 queued:true 都有唯一终态;
// 排队项不在关机阶段弹出新窗口; stop 幂等; can_open_path 停机即 false; 析构 join 不挂起。
void test_open_path_worker_shutdown() {
    Fixture f;
    GatedOpenOpener opener;
    auto_qb::app::LocalOpenPathPort port(
        std::optional<bool>(true), [&](const std::string& p, bool s) { return opener(p, s); });
    CHECK_EQ(port.can_open_path(), true);
    const auto first = port.enqueue_open((f.root / "file.txt").string(), true);
    opener.wait_entered();
    constexpr int kBacklog = 8;
    std::set<std::string> accepted{first.value("cmd_id", "")};
    std::set<std::string> rejected;
    std::mutex mu;
    std::vector<std::thread> racers;
    for (int t = 0; t < 4; ++t) {
        racers.emplace_back([&, t] {
            for (int i = 0; i < kBacklog; ++i) {
                const auto r = port.enqueue_open(f.root.string(), false);
                std::lock_guard<std::mutex> lk(mu);
                if (r.value("queued", false)) accepted.insert(r.value("cmd_id", ""));
                else { CHECK(!r.value("error", "").empty()); rejected.insert(r.value("cmd_id", "")); }
                if (t == 0 && i == 2) port.stop();  // 与入队交错
            }
        });
    }
    std::thread releaser([&] {
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
        opener.open_gate();
    });
    for (auto& th : racers) th.join();
    port.stop();  // 幂等, 等当前 spawn 收尾
    releaser.join();
    CHECK_EQ(port.can_open_path(), false);
    CHECK_EQ(port.pending_work_count(), static_cast<std::size_t>(0));
    { std::lock_guard<std::mutex> lk(opener.mu);
      CHECK_EQ(opener.entered_count, 1U); }  // 排队项未触发新 spawn

    std::set<std::string> drained;
    int stopped_queue_failures = 0;
    port.drain_open_results([&](const std::string& id, const Json& res, const std::string& err) {
        CHECK(drained.insert(id).second);
        CHECK_EQ(err, res.value("error", ""));
        if (res.value("ok", false)) CHECK_EQ(id, first.value("cmd_id", ""));
        else {
            CHECK(res.value("error", "").find("已停止") != std::string::npos);
            ++stopped_queue_failures;
        }
    });
    CHECK(drained == accepted);  // 所有 queued:true 恰好一次终态, 无悬挂
    CHECK_EQ(stopped_queue_failures, static_cast<std::size_t>(accepted.size() - 1));
    const auto rejected_after = port.enqueue_open(f.root.string(), false);
    CHECK_EQ(rejected_after.value("queued", true), false);

    // 直接析构路径(不显式 stop): 门闩放行后 join 正常返回, 排队项不挂起。
    GatedOpenOpener dtor_opener;
    {
        auto_qb::app::LocalOpenPathPort scoped(
            std::optional<bool>(true),
            [&](const std::string& p, bool s) { return dtor_opener(p, s); });
        scoped.enqueue_open((f.root / "file.txt").string(), true);
        dtor_opener.wait_entered();
        for (int i = 0; i < 4; ++i) scoped.enqueue_open(f.root.string(), false);
        dtor_opener.open_gate();
    }
    CHECK_EQ(dtor_opener.entered_count, 1U);
}

#ifndef _WIN32
void test_open_path_posix_args_and_reap() {
    // Linux 分支(CI 容器): select 退化为父目录; 非 select 打开原路径。
    const auto sel = auto_qb::app::open_path_posix_args("/dl/Show/file.mkv", true);
    CHECK_EQ(sel.size(), static_cast<std::size_t>(1));
    CHECK_EQ(sel[0], std::string("/dl/Show"));
    const auto plain = auto_qb::app::open_path_posix_args("/dl/Show", false);
    CHECK_EQ(plain.size(), static_cast<std::size_t>(1));
    CHECK_EQ(plain[0], std::string("/dl/Show"));

    // waitpid 状态解码: 正常退出 0 / 非零 7; 被信号终止记 -1。
    CHECK_EQ(auto_qb::app::open_path_posix_exit_code(0 << 8), 0);
    CHECK_EQ(auto_qb::app::open_path_posix_exit_code(7 << 8), 7);
    CHECK_EQ(auto_qb::app::open_path_posix_exit_code(9), -1);  // killed by signal 9
}

// 回收表不留痕: 子进程 reap 后 pid→cmd 映射与待回收集合一并清, 多轮回收不堆积。
void test_open_path_reap_cleanup() {
    Fixture f;
    FakeOpenOpener opener;
    auto_qb::app::LocalOpenPathPort port(
        std::optional<bool>(true), [&](const std::string& p, bool s) { return opener(p, s); });
    // 伪造未回收子进程 pid(不真 fork): 入队后计入待回收表。
    opener.result = {true, "", -1, 999999};
    const auto r = port.enqueue_open((f.root / "file.txt").string(), true);
    wait_port_idle(port);
    CHECK_EQ(port.pending_children_count(), static_cast<std::size_t>(1));
    // drain 触发 reap: 假 pid waitpid 返回 -1 → 回收清痕; 终态投递后残留映射一并清。
    port.drain_open_results(
        [](const std::string&, const auto&, const std::string&) {});
    CHECK_EQ(port.pending_children_count(), static_cast<std::size_t>(0));
    CHECK_EQ(port.exit_code_for(r.value("cmd_id", "")), -1);
}
#else
void test_open_path_win_select_args() {
    // 正斜杠归一为反斜杠; \\\\?\\ 前缀剥除(PIDL 路线互斥)。
    const std::wstring target = auto_qb::app::open_path_pidl_target(L"D:/Downloads/Show/a b/文件.mkv");
    CHECK(target == L"D:\\Downloads\\Show\\a b\\文件.mkv");
    const std::wstring prefixed = auto_qb::app::open_path_pidl_target(L"\\\\?\\D:\\Downloads\\x");
    CHECK(prefixed == L"D:\\Downloads\\x");
    // explorer /select 参数拼装; 宽字符/空格/中文原样保留(ShellExecuteW 负责引号)。
    const std::wstring param = auto_qb::app::open_path_explorer_select_param(L"D:\\Downloads\\Show\\a b\\文件.mkv");
    CHECK(param == L"/select,D:\\Downloads\\Show\\a b\\文件.mkv");

    // 超长路径兜底上溯: 短路径原样; \\\\?\\ 前缀剥除; ≥260 逐级取祖先直到 <260。
    const std::wstring shortCand = auto_qb::app::open_path_win_fallback_candidate(L"C:\\Projects\\videos\\show.mp4");
    CHECK(shortCand == L"C:\\Projects\\videos\\show.mp4");
    const std::wstring stripCand = auto_qb::app::open_path_win_fallback_candidate(L"\\\\?\\C:\\Downloads\\x");
    CHECK(stripCand == L"C:\\Downloads\\x");
    std::wstring longPath = L"D:\\";
    for (int i = 0; i < 12; ++i) longPath += L"abcdefghijklmnopqrstuvwxyz0123456789\\";
    longPath += L"file.mkv";
    const std::wstring longCand = auto_qb::app::open_path_win_fallback_candidate(longPath);
    CHECK(longCand.size() < 260);
    CHECK(longCand != longPath);
    CHECK(longCand.find(L"file.mkv") == std::wstring::npos);  // 末段已上溯掉
}
#endif
}  // namespace

int main() {
    test_matrix(); test_expr_branches(); test_chain_symlinks();
    test_probe_verdicts(); test_sites_grouping(); test_gates_and_finalize(); test_r2_regressions();
    test_open_path_seam();
    test_local_open_port();
    test_open_path_command_channel();
    test_open_path_registry_projection();
    test_open_path_exit_codes();
    test_open_path_reject_receipt();
    test_open_path_worker_isolation_and_concurrency();
    test_open_path_worker_exception_handling();
    test_open_path_concurrent_drain();
    test_open_path_worker_shutdown();
#ifndef _WIN32
    test_open_path_posix_args_and_reap();
    test_open_path_reap_cleanup();
#else
    test_open_path_win_select_args();
#endif
    return auto_qb::test::finish("web_routes_misc");
}
