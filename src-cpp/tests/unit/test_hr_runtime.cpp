#include "test_framework.hpp"

#include <atomic>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <memory>
#include <string>
#include <thread>
#include <vector>

#include <httplib.h>

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/hr/adapters.hpp"
#include "auto_qb/hr/channel.hpp"
#include "auto_qb/hr/model.hpp"
#include "auto_qb/hr/runtime.hpp"
#include "auto_qb/hr/store.hpp"
#include "auto_qb/platform/fs.hpp"

namespace {

using namespace auto_qb::hr;
namespace contracts = auto_qb::contracts;
namespace platform = auto_qb::platform;
using Json = platform::Json;

double wall_epoch_for_test();

struct TempDir {
    std::filesystem::path path;
    explicit TempDir(const std::string& label)
        : path(auto_qb::test::make_temp_dir("auto_qb_hr_rt_" + label)) {}
    ~TempDir() { std::error_code ec; std::filesystem::remove_all(path, ec); }
};

std::string make_page(const std::vector<std::pair<int, std::string>>& rows) {
    std::string html = "<html><body><table><tr><td class=\"embedded\"><table><tr>"
                       "<td>HR编号</td><td>种子名称</td><td>上传量</td><td>下载量</td><td>分享率</td>"
                       "<td>还需做种时间</td><td>完成时间</td><td>剩余达标时间</td><td>20000魔力值免罪</td></tr>";
    for (const auto& [tid, done] : rows) {
        html += "<tr><td>" + std::to_string(tid) + "</td><td>NAME-" + std::to_string(tid) +
                "</td><td>0.00 KB</td><td>27.34 GB</td><td>0.000</td><td>2:42:17</td><td>" + done +
                "</td><td>1:00:00</td></tr>";
    }
    html += "</table></td></tr></table><font><b>下一页</b></font></body></html>";
    return html;
}

std::shared_ptr<const contracts::ConfigView> make_config(const std::string& data_dir, bool channel_enabled) {
    contracts::ConfigView cfg;
    auto runtime = std::make_shared<contracts::RuntimeConfigView>();
    runtime->data_dir = data_dir;
    cfg.runtime = runtime;
    cfg.hr_check.enabled = true;
    cfg.hr_check.min_interval = 0.0;
    cfg.hr_check.max_requests_per_day = 240;
    cfg.hr_check.max_pages_per_wave = 30;
    cfg.hr_check.reuse_window = 7200.0;
    cfg.hr_check.channel.enabled = channel_enabled;
    cfg.hr_check.channel.host = "127.0.0.1";
    cfg.hr_check.channel.port = 0;
    cfg.hr_check.channel.discovery_port = 0;
    cfg.hr_check.channel.request_timeout = 10.0;
    contracts::HrSiteCheckConfigView site;
    site.enabled = true;
    site.tracker = "btschool";
    site.adapter = "btschool";
    site.hr_page_url = "https://pt.example/myhr.php";
    site.download_path = "/download.php?id={id}";
    site.page_param = "page";
    site.listing = "list";
    site.refresh_interval = 43200.0;
    site.idle_refresh_interval = 86400.0;
    cfg.hr_check.sites["btschool"] = site;
    return std::make_shared<const contracts::ConfigView>(std::move(cfg));
}

void test_task_queue_and_url_policy() {
    HrTaskQueue queue;
    auto t1 = queue.put("btschool", "page", "https://pt.example/myhr.php?hrtype=A&page=1", "A");
    auto t1_dup = queue.put("btschool", "page", "https://pt.example/myhr.php?hrtype=A&page=1", "A");
    CHECK_EQ(t1.id, t1_dup.id);
    CHECK_EQ(queue.pending(), 1);
    // 未派发前回传被拒
    HrChannelResult early;
    early.task_id = t1.id;
    early.ok = true;
    early.body = "x";
    CHECK(!queue.submit(early));
    CHECK_EQ(queue.take_batch().size(), static_cast<std::size_t>(1));
    // 域名不符的回传被拒
    HrChannelResult wrong_host;
    wrong_host.task_id = t1.id;
    wrong_host.url = "https://evil.example/myhr.php";
    wrong_host.ok = true;
    wrong_host.body = "x";
    CHECK(!queue.submit(wrong_host));
    HrChannelResult ok;
    ok.task_id = t1.id;
    ok.ok = true;
    ok.body = "<html>ok</html>";
    CHECK(queue.submit(ok));
    const auto got = queue.wait(t1.id, 1.0);
    CHECK(got.has_value());
    CHECK_EQ(got->body, std::string("<html>ok</html>"));

    queue.cancel_all("stop");
    CHECK_EQ(queue.cancel_reason(), std::string("stop"));
    auto t2 = queue.put("btschool", "page", "https://pt.example/myhr.php?hrtype=B&page=1", "B");
    CHECK(!queue.wait(t2.id, 0.05).has_value());
    queue.resume();
    CHECK(queue.cancel_reason().empty());

    contracts::HrSiteCheckConfigView site;
    site.enabled = true;
    site.listing = "list";
    site.hr_page_url = "https://pt.example/myhr.php";
    site.download_path = "/download.php?id={id}";
    HrUrlPolicy policy({{"btschool", site}});
    CHECK_EQ(policy.site_of("https://pt.example/myhr.php?hrtype=A&page=1"), std::string("btschool"));
    CHECK(policy.allows("btschool", "https://pt.example/myhr.php?hrtype=A&page=1"));
    CHECK(policy.allows("btschool", "https://pt.example/download.php?id=123"));
    CHECK(!policy.allows("btschool", "https://pt.example/other.php"));
    CHECK(!policy.allows("btschool", "https://evil.example/myhr.php"));
    CHECK(!policy.allows("btschool", "file:///etc/passwd"));
    bool threw = false;
    try { policy.require("https://evil.example/myhr.php"); } catch (const std::exception&) { threw = true; }
    CHECK(threw);
}

void test_channel_server_and_discovery() {
    TempDir tmp("channel");
    HrTaskQueue queue;
    HrChannelServer::Options opt;
    opt.host = "127.0.0.1";
    opt.port = 0;
    opt.token = "test-token";
    opt.data_dir = tmp.path.string();
    opt.sites_fn = []() { return std::vector<std::pair<std::string, std::string>>{{"btschool", "https://pt.example"}}; };
    opt.force_fn = [](const std::vector<std::string>&) { return std::vector<std::string>{"btschool"}; };
    HrChannelServer server(queue, opt);
    std::string error;
    CHECK(server.start(error));
    CHECK(server.running());
    CHECK(server.port() > 0);
    const auto url = "https://pt.example/myhr.php?hrtype=A&page=1";
    const auto task = queue.put("btschool", "page", url, "A");

    // 非扩展 origin 拒 403；无 token 拒 401；OPTIONS 预检 204
    CHECK_EQ(server.route("GET", kApiTasks, {{"Origin", "https://evil.example"}, {"X-Hr-Token", "test-token"}}, "").status, 403);
    CHECK_EQ(server.route("GET", kApiTasks, {}, "").status, 401);
    CHECK_EQ(server.route("OPTIONS", kApiTasks, {{"Origin", "chrome-extension://abcdefghijklmnopabcdefghijklmnop"}}, "").status, 204);
    // 合法扩展 origin 的 401 回显 CORS，非法 origin 的 403 不回显。
    const auto unauth = server.route("GET", kApiTasks,
                                     {{"Origin", "chrome-extension://abcdefghijklmnopabcdefghijklmnop"}}, "");
    CHECK_EQ(unauth.status, 401);
    CHECK_EQ(unauth.headers.at("Access-Control-Allow-Origin"),
             std::string("chrome-extension://abcdefghijklmnopabcdefghijklmnop"));
    const auto evil403 = server.route("GET", kApiTasks, {{"Origin", "https://evil.example"}}, "");
    CHECK_EQ(evil403.status, 403);
    CHECK(evil403.headers.find("Access-Control-Allow-Origin") == evil403.headers.end());

    const std::map<std::string, std::string> auth{{"X-Hr-Token", "test-token"}};
    const auto tasks_resp = server.route("GET", kApiTasks, auth, "");
    CHECK_EQ(tasks_resp.status, 200);
    const auto tasks_json = Json::parse(tasks_resp.body);
    CHECK_EQ(tasks_json.at("tasks").size(), static_cast<std::size_t>(1));
    CHECK_EQ(tasks_json.at("tasks")[0].at("id"), task.id);
    CHECK_EQ(tasks_json.at("next_poll_s"), 60.0);

    const auto sites_resp = server.route("GET", kApiSites, auth, "");
    CHECK_EQ(Json::parse(sites_resp.body).at("sites")[0].at("origin"), std::string("https://pt.example"));

    const std::string result_body = Json({{"id", task.id}, {"ok", true}, {"status", 200},
                                           {"text", "<html>hello</html>"}}).dump();
    const auto result_resp = server.route("POST", kApiResult, auth, result_body);
    CHECK_EQ(result_resp.status, 200);
    CHECK_EQ(Json::parse(result_resp.body).at("accepted"), 1);
    const auto fetched = queue.wait(task.id, 1.0);
    CHECK(fetched.has_value());
    CHECK_EQ(fetched->body, std::string("<html>hello</html>"));

    const auto refresh_resp = server.route("POST", kApiRefresh, auth, "");
    CHECK_EQ(refresh_resp.status, 200);
    CHECK_EQ(Json::parse(refresh_resp.body).at("requested")[0], std::string("btschool"));
    CHECK(server.status().rejected_contacts == 4);
    server.stop();
    CHECK(!server.running());

    // 发现端点配对码与实例注册表
    const std::string secret = resolve_hr_pairing_secret(tmp.path.string());
    HrDiscoveryServer::Options dopt;
    dopt.host = "127.0.0.1";
    dopt.port = 0;
    dopt.pairing = "on";
    dopt.pairing_secret = secret;
    dopt.data_dir = tmp.path.string();
    dopt.registry_dir = (tmp.path / "registry").string();
    dopt.instance_id = hr_registry_entry_id(tmp.path.string());
    dopt.instance_name = "dev";
    dopt.endpoint = "http://127.0.0.1:19000";
    dopt.token = "test-token";
    HrDiscoveryServer discovery(dopt);
    CHECK(discovery.start(error));
    CHECK(discovery.running());
    CHECK_EQ(discovery.route("GET", kApiDiscover, {}, "").status, 401);
    CHECK_EQ(discovery.route("GET", kApiDiscover, {{"X-Hr-Pairing", "000000"}}, "").status, 401);
    const auto disc_resp = discovery.route("GET", kApiDiscover,
                                           {{"X-Hr-Pairing", pairing_display_code(secret)}}, "");
    CHECK_EQ(disc_resp.status, 200);
    const auto instances = Json::parse(disc_resp.body).at("instances");
    CHECK_EQ(instances.size(), static_cast<std::size_t>(1));
    CHECK_EQ(instances[0].at("token"), std::string("test-token"));
    CHECK_EQ(discovery.route("GET", kApiDiscover, {{"X-Hr-Pairing", pairing_credential(secret)}}, "").status, 200);
    discovery.stop();
    CHECK(!discovery.running());
}

// 模拟浏览器扩展：从数据端点领任务、回填 HR 页面 HTML（零 cookie，只经本地通道）。
std::atomic<int> g_extension_results_ok{0};
std::atomic<int> g_extension_results_failed{0};

void serve_extension(const std::string& token, int port, std::atomic<bool>& done) {
    httplib::Client client("127.0.0.1", port);
    client.set_connection_timeout(2, 0);
    client.set_read_timeout(2, 0);
    httplib::Headers headers{{"X-Hr-Token", token}};
    while (!done.load()) {
        const auto res = client.Get(kApiTasks, headers);
        if (!res || res->status != 200) {
            std::this_thread::sleep_for(std::chrono::milliseconds(20));
            continue;
        }
        Json payload = Json::parse(res->body);
        const auto& tasks = payload.at("tasks");
        if (tasks.empty()) {
            std::this_thread::sleep_for(std::chrono::milliseconds(20));
            continue;
        }
        Json results = Json::array();
        for (const auto& task : tasks) {
            const std::string scope = task.value("scope", std::string("A"));
            const std::string html = make_page(scope == "A" ? std::vector<std::pair<int, std::string>>{{101, "2026-09-22 04:00:00"}}
                                                            : std::vector<std::pair<int, std::string>>{{201, "2026-09-22 03:00:00"}});
            results.push_back({{"id", task.at("id")}, {"ok", true}, {"status", 200}, {"text", html}});
        }
        const auto posted = client.Post(kApiResult, headers, Json({{"results", results}}).dump(), "application/json");
        if (posted && posted->status == 200) g_extension_results_ok.fetch_add(1);
        else g_extension_results_failed.fetch_add(1);
    }
}

void test_runtime_production_wave() {
    TempDir tmp("runtime");
    const auto cfg = make_config(tmp.path.string(), true);
    auto provider = [cfg]() { return cfg; };
    HrRuntime runtime(provider, tmp.path.string());
    std::string error;
    CHECK(runtime.start(error));
    CHECK(runtime.running());
    CHECK(runtime.status().fetch_enabled);
    CHECK(runtime.status().channel.listening);
    CHECK(runtime.status().channel.port > 0);

    const int port = runtime.status().channel.port;
    const std::string token = resolve_hr_token("", tmp.path.string());
    std::atomic<bool> done{false};
    std::thread ext([&] { serve_extension(token, port, done); });

    const auto reports = runtime.run_once(true);
    done.store(true);
    ext.join();

    CHECK_EQ(reports.size(), static_cast<std::size_t>(1));
    CHECK_EQ(reports[0].site, std::string("btschool"));
    CHECK_EQ(reports[0].action, std::string("refreshed"));
    CHECK_EQ(reports[0].pages, 3);
    CHECK_EQ(reports[0].entries, 2);  // A 档 101 与 B/C 档 201（同 tid 去重）
    CHECK(g_extension_results_failed.load() == 0);
    CHECK(g_extension_results_ok.load() >= 1);
    CHECK(runtime.status().channel.last_contact_ts > 0.0);

    HrReadResult read = HrSiteStore(tmp.path.string(), "btschool").read();
    CHECK(read.found && !read.corrupt);
    CHECK_EQ(read.data.index.size(), static_cast<std::size_t>(2));
    CHECK_EQ(read.data.history.size(), static_cast<std::size_t>(1));
    CHECK_EQ(read.data.history[0].kind, std::string("wave"));
    CHECK_EQ(read.data.history[0].trigger, std::string("manual"));
    CHECK_EQ(read.data.rate.day_count, 3);
    CHECK(read.data.wave.healthy_ts > 0.0);

    // 立即拉取：request_refresh 置 force 旗标并唤醒取数线程自己跑下一轮。
    const auto requested = runtime.request_refresh({"btschool"});
    CHECK_EQ(requested.size(), static_cast<std::size_t>(1));
    std::atomic<bool> done2{false};
    std::thread ext2([&] { serve_extension(token, port, done2); });
    const int round0 = runtime.status().rounds;
    bool forced_done = false;
    for (int i = 0; i < 250; ++i) {
        const auto st = runtime.status();
        if (st.rounds > round0 && !st.last_results.empty() && st.last_results[0].force) {
            forced_done = true;
            break;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    done2.store(true);
    ext2.join();
    CHECK(forced_done);
    CHECK_EQ(runtime.status().last_results[0].action, std::string("refreshed"));
    CHECK_EQ(HrSiteStore(tmp.path.string(), "btschool").read().data.history.size(), static_cast<std::size_t>(2));
    const auto status_json = runtime.status().to_json();
    CHECK(status_json.contains("rounds"));
    CHECK(status_json.contains("last_results"));
    CHECK(status_json.at("last_run_ts") > 0.0);
    CHECK(status_json.contains("poll_interval"));
    CHECK(status_json.contains("note"));
    CHECK(status_json.at("channel").contains("silent_for"));
    CHECK_EQ(status_json.at("channel").at("token_source"), std::string("file"));
    CHECK(status_json.at("channel").contains("pending"));
    CHECK(status_json.at("channel").contains("extensions_seen"));
    CHECK(status_json.at("channel").contains("rejected_contacts"));
    CHECK(status_json.at("channel").contains("last_rejected_ts"));

    runtime.stop();
    CHECK(!runtime.running());
    CHECK(!runtime.status().channel.listening);
}

void test_runtime_disabled_channel_readonly() {
    TempDir tmp("readonly");
    const auto cfg = make_config(tmp.path.string(), false);
    auto provider = [cfg]() { return cfg; };
    HrRuntime runtime(provider, tmp.path.string());
    std::string error;
    CHECK(runtime.start(error));
    CHECK(runtime.running());
    CHECK(!runtime.status().fetch_enabled);
    const auto reports = runtime.run_once(true);
    CHECK_EQ(reports.size(), static_cast<std::size_t>(1));
    CHECK_EQ(reports[0].action, std::string("no-channel"));
    runtime.stop();
}

// 波内每次请求都过预算闸：日额 / Retry-After / min_interval / allow_window。
void test_rate_limit_gates() {
    TempDir tmp("ratelimit");
    auto fake_now = std::make_shared<double>(1800000000.0);
    auto cfg = std::const_pointer_cast<const contracts::ConfigView>(make_config(tmp.path.string(), true));
    auto mutable_cfg = std::make_shared<contracts::ConfigView>(*cfg);
    mutable_cfg->hr_check.min_interval = 0.0;
    mutable_cfg->hr_check.max_requests_per_day = 3;
    const auto final_cfg = std::shared_ptr<const contracts::ConfigView>(mutable_cfg);
    auto provider = [final_cfg]() { return final_cfg; };
    HrRuntime runtime(provider, tmp.path.string(), [fake_now]() { return *fake_now; });
    std::string error;
    CHECK(runtime.start(error));
    CHECK(runtime.running());
    const int port = runtime.status().channel.port;
    const std::string token = resolve_hr_token("", tmp.path.string());

    std::atomic<bool> done{false};
    std::thread ext([&] { serve_extension(token, port, done); });
    const auto reports = runtime.run_once(true);
    CHECK_EQ(reports[0].action, std::string("refreshed"));
    CHECK_EQ(reports[0].pages, 3);
    HrSiteStore store(tmp.path.string(), "btschool");
    HrSiteData data = store.read().data;
    CHECK_EQ(data.rate.day_count, 3);
    CHECK(data.rate.last_fetch_ts > 0.0);

    // 日额用尽即等待，即使 force 也不越过账号安全线。
    *fake_now += 10.0;
    const auto quota = runtime.run_once(true);
    CHECK_EQ(quota[0].action, std::string("waiting"));
    CHECK(quota[0].reason.find("日配额已用尽") != std::string::npos);
    done.store(true);
    ext.join();

    runtime.stop();

    // Retry-After / min_interval / allow_window 逐项验证（注入时钟 + 可热更新配置）。
    auto live = std::make_shared<std::atomic<std::shared_ptr<const contracts::ConfigView>>>(
        [&]() {
            auto c = std::make_shared<contracts::ConfigView>(*mutable_cfg);
            c->hr_check.min_interval = 90.0;
            c->hr_check.max_requests_per_day = 240;
            return std::shared_ptr<const contracts::ConfigView>(c);
        }());
    HrRuntime gated([live]() { return live->load(); }, tmp.path.string(),
                    [fake_now]() { return *fake_now; });
    CHECK(gated.start(error));
    auto seed = [&](const std::function<void(HrSiteData&)>& mutate) {
        HrSiteData d = store.read().data;
        d.rate.day_window = "";
        d.rate.day_count = 0;
        d.wave.healthy_ts = 0.0;
        d.expires_at = 0.0;
        mutate(d);
        store.write(d, *fake_now, "seed");
    };
    seed([&](HrSiteData& d) { d.retry_after_until = *fake_now + 100.0; });
    auto r = gated.run_once(true);
    CHECK_EQ(r[0].action, std::string("waiting"));
    CHECK(r[0].reason.find("Retry-After") != std::string::npos);

    seed([&](HrSiteData& d) { d.rate.last_fetch_ts = *fake_now - 10.0; });
    r = gated.run_once(true);
    CHECK_EQ(r[0].action, std::string("waiting"));
    CHECK(r[0].reason.find("间隔") != std::string::npos);

    const std::time_t t = static_cast<std::time_t>(*fake_now);
    std::tm local{};
#ifdef _WIN32
    localtime_s(&local, &t);
#else
    localtime_r(&t, &local);
#endif
    const int cur = local.tm_hour * 60 + local.tm_min;
    const std::string window = cur < 12 * 60 ? "12:00-13:00" : "00:00-01:00";
    auto window_cfg = std::make_shared<contracts::ConfigView>(*live->load());
    window_cfg->hr_check.allow_window = window;
    window_cfg->hr_check.min_interval = 0.0;
    live->store(window_cfg);
    CHECK(gated.apply(error));
    r = gated.run_once(true);
    CHECK_EQ(r[0].action, std::string("waiting"));
    CHECK(r[0].reason.find("不在允许取数时段") != std::string::npos);
    gated.stop();
}

// 扩展各类回传形态：login-page 让位、通道配额/权限/网络故障、二进制 body_b64、预算截断。
void test_fetcher_result_kinds_and_budget() {
    TempDir tmp("kinds");
    HrTaskQueue queue;
    contracts::HrSiteCheckConfigView site;
    site.enabled = true;
    site.listing = "list";
    site.hr_page_url = "https://pt.example/myhr.php";
    site.download_path = "/download.php?id={id}";
    HrUrlPolicy policy({{"btschool", site}});
    HrChannelFetcher fetcher(queue, policy, 1.0, [] { return true; }, [] { return true; });
    const std::string url = "https://pt.example/myhr.php?hrtype=A&page=1";

    auto submit_one = [&](const HrChannelResult& result) {
        const auto tasks = queue.take_batch();
        CHECK_EQ(tasks.size(), static_cast<std::size_t>(1));
        HrChannelResult r = result;
        r.task_id = tasks[0].id;
        CHECK(queue.submit(r));
    };
    queue.put("btschool", "page", url, "A");
    std::thread t1([&] {
        HrChannelResult r; r.kind = "login-page";
        submit_one(r);
    });
    auto login_resp = fetcher.fetch_text(url);
    t1.join();
    CHECK(login_resp.login_expired);
    CHECK(!login_resp.ok);

    for (const char* kind : {"ext-quota", "no-permission", "network"}) {
        queue.put("btschool", "page", url, "A");
        std::thread t([&, kind] {
            HrChannelResult r; r.kind = kind;
            submit_one(r);
        });
        auto resp = fetcher.fetch_text(url);
        t.join();
        CHECK(resp.channel_unavailable);
        CHECK(!resp.ok);
    }
    const std::string dl_url = "https://pt.example/download.php?id=123";
    queue.put("btschool", "torrent", dl_url, "", 123);
    std::thread t2([&] {
        HrChannelResult r; r.ok = true; r.status = 200;
        r.body = std::string("d8:announce", 11);
        submit_one(r);
    });
    std::string bytes;
    auto bin_resp = fetcher.fetch_bytes(dl_url, bytes);
    t2.join();
    CHECK(bin_resp.ok);
    CHECK_EQ(bytes, std::string("d8:announce", 11));

    fetcher.set_on_request([] { return false; });
    auto denied = fetcher.fetch_text(url);
    CHECK(denied.budget_limited);
    CHECK(!denied.ok);
    CHECK_EQ(queue.pending(), 0);
}

// 端点 /api/hr/result 错类型字段、缺 id、非法 base64 与超限体不得打断端点。
void test_result_endpoint_validation() {
    TempDir tmp("validation");
    HrTaskQueue queue;
    HrChannelServer::Options opt;
    opt.token = "tok";
    opt.data_dir = tmp.path.string();
    opt.config_token = true;
    opt.sites_fn = []() { return std::vector<std::pair<std::string, std::string>>{{"btschool", "https://pt.example"}}; };
    HrChannelServer server(queue, opt);
    std::string error;
    CHECK(server.start(error));
    const std::map<std::string, std::string> auth{{"X-Hr-Token", "tok"}};
    auto task = queue.put("btschool", "page", "https://pt.example/myhr.php?hrtype=A&page=1", "A");
    CHECK_EQ(Json::parse(server.route("GET", kApiTasks, auth, "").body).at("tasks").size(),
             static_cast<std::size_t>(1));
    Json bad_items = Json::array();
    bad_items.push_back({{"id", task.id}, {"ok", "true"}});
    bad_items.push_back({{"id", task.id}, {"status", "200"}});
    const auto bad_type = server.route("POST", kApiResult, auth,
        Json({{"results", std::move(bad_items)}}).dump());
    CHECK_EQ(bad_type.status, 400);
    CHECK_EQ(Json::parse(bad_type.body).at("rejected"), 2);
    const auto bad_b64 = server.route("POST", kApiResult, auth,
        Json({{"id", task.id}, {"ok", true}, {"body_b64", "!!!"}}).dump());
    CHECK_EQ(bad_b64.status, 400);
    const auto too_large = server.route("POST", kApiResult, auth,
        std::string(kMaxBodyBytes + 1, 'x'));
    CHECK_EQ(too_large.status, 413);
    const auto ok = server.route("POST", kApiResult, auth,
        Json({{"id", task.id}, {"ok", true}, {"body_b64", encode_base64("<html>ok</html>")}}).dump());
    CHECK_EQ(ok.status, 200);
    // 畸形 JSON / results 非数组 / 缺 id 各自 400/计数。
    CHECK_EQ(server.route("POST", kApiResult, auth, "{not json").status, 400);
    CHECK_EQ(server.route("POST", kApiResult, auth, Json({{"results", 42}}).dump()).status, 400);
    const auto missing_id = server.route("POST", kApiResult, auth,
        Json({{"results", Json::array({Json({{"ok", true}})})}}).dump());
    CHECK_EQ(missing_id.status, 400);
    CHECK_EQ(Json::parse(missing_id.body).at("rejected"), 1);
    const auto got = queue.wait(task.id, 1.0);
    CHECK(got.has_value());
    CHECK_EQ(got->body, std::string("<html>ok</html>"));
    CHECK_EQ(server.status().token_source, std::string("config"));
    CHECK(server.status().to_json().contains("silent_for"));
    server.stop();
}

// 停止时若取数线程正阻塞等待扩展回传，cancel_all 必须及时唤醒并退出。
void test_stop_during_blocked_wave() {
    TempDir tmp("stop");
    auto cfg = std::const_pointer_cast<const contracts::ConfigView>(make_config(tmp.path.string(), true));
    auto mutable_cfg = std::make_shared<contracts::ConfigView>(*cfg);
    mutable_cfg->hr_check.channel.request_timeout = 120.0;
    const std::shared_ptr<const contracts::ConfigView> final_cfg = mutable_cfg;
    HrRuntime runtime([final_cfg]() { return final_cfg; }, tmp.path.string());
    std::string error;
    CHECK(runtime.start(error));
    CHECK_EQ(runtime.request_refresh({"btschool"}).size(), static_cast<std::size_t>(1));
    for (int i = 0; i < 100 && runtime.status().channel.pending == 0; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    CHECK(runtime.status().channel.pending > 0);
    const auto started = std::chrono::steady_clock::now();
    runtime.stop();
    const auto elapsed = std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count();
    CHECK(elapsed < 5.0);
    CHECK(!runtime.running());
    CHECK(!runtime.status().channel.listening);
}

// 发现注册表 TTL / 坏条目 / 配对模式，以及 extension_id 钉死。
void test_discovery_ttl_and_origin_pin() {
    TempDir tmp("disc");
    CHECK(pairing_needed("on", "127.0.0.1"));
    CHECK(!pairing_needed("off", "0.0.0.0"));
    CHECK(pairing_needed("auto", "0.0.0.0"));
    CHECK(!pairing_needed("auto", "127.0.0.1"));
    CHECK(origin_allowed("chrome-extension://abcdefghijklmnopabcdefghijklmnop",
                         "abcdefghijklmnopabcdefghijklmnop"));
    CHECK(!origin_allowed("chrome-extension://zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz",
                          "abcdefghijklmnopabcdefghijklmnop"));

    const std::string secret = resolve_hr_pairing_secret(tmp.path.string());
    const std::string reg = (tmp.path / "registry").string();
    platform::ensure_directory(reg);
    const double now = wall_epoch_for_test();
    platform::atomic_write_file((tmp.path / "registry" / "expired.json").string(),
        Json::array({{{"id", "expired"}, {"endpoint", "http://127.0.0.1:1"}, {"token", "t"}, {"ts", now - 500.0}}}).dump());
    platform::atomic_write_file((tmp.path / "registry" / "broken.json").string(), "{not json");
    platform::atomic_write_file((tmp.path / "registry" / "notoken.json").string(),
        Json::array({{{"id", "notoken"}, {"endpoint", "http://127.0.0.1:2"}, {"ts", now}}}).dump());
    platform::atomic_write_file((tmp.path / "registry" / "live.json").string(),
        Json::array({{{"id", "live"}, {"endpoint", "http://127.0.0.1:3"}, {"token", "live-token"}, {"ts", now}},
                     {{"id", "bad-type"}, {"endpoint", "http://127.0.0.1:4"}, {"token", 123}, {"ts", now}}}).dump());
    HrDiscoveryServer::Options dopt;
    dopt.host = "127.0.0.1";
    dopt.port = 0;
    dopt.pairing = "on";
    dopt.pairing_secret = secret;
    dopt.registry_dir = reg;
    dopt.instance_id = hr_registry_entry_id(tmp.path.string());
    dopt.instance_name = "self";
    dopt.endpoint = "http://127.0.0.1:19000";
    dopt.token = "self-token";
    HrDiscoveryServer disc(dopt);
    std::string error;
    CHECK(disc.start(error));
    const auto resp = disc.route("GET", kApiDiscover, {{"X-Hr-Pairing", pairing_credential(secret)}}, "");
    CHECK_EQ(resp.status, 200);
    const auto instances = Json::parse(resp.body).at("instances");
    CHECK_EQ(instances.size(), static_cast<std::size_t>(2));
    bool saw_live = false, saw_self = false;
    for (const auto& item : instances) {
        if (item.at("id") == "live") saw_live = true;
        if (item.at("id") == dopt.instance_id) saw_self = true;
    }
    CHECK(saw_live);
    CHECK(saw_self);
    CHECK_EQ(disc.route("GET", kApiDiscover,
                        {{"X-Hr-Pairing", pairing_display_code(secret)},
                         {"Origin", "https://evil.example"}}, "").status, 403);
    disc.stop();

    // off/auto 免配对直返 200；发现端点同样钉死 extension_id。
    {
        HrDiscoveryServer::Options off_opt = dopt;
        off_opt.pairing = "off";
        HrDiscoveryServer off_disc(off_opt);
        CHECK(off_disc.start(error));
        CHECK_EQ(off_disc.route("GET", kApiDiscover, {}, "").status, 200);
        off_disc.stop();

        HrDiscoveryServer::Options auto_opt = dopt;
        auto_opt.pairing = "auto";
        auto_opt.host = "127.0.0.1";
        HrDiscoveryServer auto_disc(auto_opt);
        CHECK(auto_disc.start(error));
        CHECK_EQ(auto_disc.route("GET", kApiDiscover, {}, "").status, 200);
        CHECK_EQ(auto_disc.route("GET", kApiDiscover,
                                 {{"Origin", "chrome-extension://zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz"}}, "").status, 403);
        auto_disc.stop();

        HrDiscoveryServer::Options pinned = dopt;
        pinned.extension_id = "abcdefghijklmnopabcdefghijklmnop";
        HrDiscoveryServer pinned_disc(pinned);
        CHECK(pinned_disc.start(error));
        CHECK_EQ(pinned_disc.route("GET", kApiDiscover,
                                   {{"X-Hr-Pairing", pairing_display_code(secret)},
                                    {"Origin", "chrome-extension://zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz"}}, "").status, 403);
        CHECK_EQ(pinned_disc.route("GET", kApiDiscover,
                                   {{"X-Hr-Pairing", pairing_display_code(secret)},
                                    {"Origin", "chrome-extension://abcdefghijklmnopabcdefghijklmnop"}}, "").status, 200);
        pinned_disc.stop();

        // 每来源 60s 窗口限速：第 6 次失败起 pairing_rate_limited，成功后解除。
        HrDiscoveryServer::Options flood_opt = dopt;
        HrDiscoveryServer flood_disc(flood_opt);
        CHECK(flood_disc.start(error));
        for (int i = 0; i < 5; ++i) {
            CHECK_EQ(flood_disc.route("GET", kApiDiscover, {{"X-Hr-Pairing", "000000"}}, "").status, 401);
        }
        const auto limited = flood_disc.route("GET", kApiDiscover, {{"X-Hr-Pairing", "000000"}}, "");
        CHECK_EQ(limited.status, 401);
        CHECK_EQ(Json::parse(limited.body).at("error"), std::string("pairing_rate_limited"));
        CHECK_EQ(flood_disc.route("GET", kApiDiscover, {{"X-Hr-Pairing", pairing_display_code(secret)}}, "").status,
                 401);
        flood_disc.stop();
    }

    HrTaskQueue queue;
    HrChannelServer::Options ch;
    ch.token = "tok";
    ch.extension_id = "abcdefghijklmnopabcdefghijklmnop";
    HrChannelServer server(queue, ch);
    CHECK(server.route("GET", kApiTasks,
                       {{"X-Hr-Token", "tok"}, {"Origin", "chrome-extension://zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz"}},
                       "").status == 403);
    const auto good = server.route("GET", kApiTasks,
                       {{"X-Hr-Token", "tok"}, {"Origin", "chrome-extension://abcdefghijklmnopabcdefghijklmnop"}},
                       "");
    CHECK_EQ(good.status, 200);
    CHECK_EQ(good.headers.at("Access-Control-Allow-Origin"),
             std::string("chrome-extension://abcdefghijklmnopabcdefghijklmnop"));
}

// 配置安全护栏与热更新后重建白名单、端点。
void test_config_guard_and_hot_reload() {
    TempDir tmp("hotreload");
    auto make_cfg = [&](const std::string& host, const std::string& pairing,
                        const std::string& token, const std::string& ext_id, bool channel_enabled) {
        auto cfg = std::make_shared<contracts::ConfigView>(*make_config(tmp.path.string(), channel_enabled));
        cfg->hr_check.channel.host = host;
        cfg->hr_check.channel.pairing = pairing;
        cfg->hr_check.channel.token = token;
        cfg->hr_check.channel.extension_id = ext_id;
        return std::shared_ptr<const contracts::ConfigView>(cfg);
    };
    std::string error;
    {
        const auto unsafe = make_cfg("0.0.0.0", "off", "", "", true);
        HrRuntime rt([unsafe]() { return unsafe; }, tmp.path.string());
        CHECK(!rt.start(error));
        CHECK(!error.empty());
    }
    {
        const auto bad_token = make_cfg("127.0.0.1", "auto", "bad token", "", true);
        HrRuntime rt([bad_token]() { return bad_token; }, tmp.path.string());
        CHECK(!rt.start(error));
    }
    {
        const auto bad_ext = make_cfg("127.0.0.1", "auto", "", "BAD-ID", true);
        HrRuntime rt([bad_ext]() { return bad_ext; }, tmp.path.string());
        CHECK(!rt.start(error));
    }

    auto live_cfg = std::make_shared<std::atomic<std::shared_ptr<const contracts::ConfigView>>>(
        make_cfg("127.0.0.1", "auto", "", "", true));
    HrRuntime rt([live_cfg]() { return live_cfg->load(); }, tmp.path.string());
    CHECK(rt.start(error));
    const std::string old_token = resolve_hr_token("", tmp.path.string());
    CHECK_EQ(rt.status().channel.token_source, std::string("file"));

    auto updated = std::make_shared<contracts::ConfigView>(*live_cfg->load());
    updated->hr_check.channel.token = "cfg-token-123";
    updated->hr_check.channel.extension_id = "abcdefghijklmnopabcdefghijklmnop";
    contracts::HrSiteCheckConfigView extra = updated->hr_check.sites.at("btschool");
    extra.hr_page_url = "https://pt2.example/myhr.php";
    updated->hr_check.sites["btschool2"] = extra;
    live_cfg->store(updated);
    CHECK(rt.apply(error));
    CHECK(rt.running());
    CHECK_EQ(rt.status().channel.token_source, std::string("config"));
    CHECK_EQ(rt.request_refresh({"btschool2"}).size(), static_cast<std::size_t>(1));

    httplib::Client client("127.0.0.1", rt.status().channel.port);
    const auto rejected = client.Get(kApiSites, httplib::Headers{{"X-Hr-Token", old_token}});
    CHECK(rejected && rejected->status == 401);
    const auto accepted = client.Get(kApiSites, httplib::Headers{{"X-Hr-Token", "cfg-token-123"}});
    CHECK(accepted && accepted->status == 200);
    CHECK_EQ(Json::parse(accepted->body).at("sites").size(), static_cast<std::size_t>(2));
    rt.stop();
}

// 任务队列 TTL 与批次上限（可注入时钟）。
void test_queue_ttl_and_batch_cap() {
    auto now = std::make_shared<double>(1000.0);
    HrTaskQueue queue([now]() { return *now; });
    for (int i = 0; i < kMaxBatch + 5; ++i) {
        queue.put("btschool", "page",
                  "https://pt.example/myhr.php?hrtype=A&page=" + std::to_string(i + 1), "A");
    }
    const auto batch = queue.take_batch();
    CHECK_EQ(batch.size(), static_cast<std::size_t>(kMaxBatch));
    CHECK_EQ(queue.pending(), kMaxBatch + 5);
    *now += kTaskTtlSeconds + 1.0;
    CHECK_EQ(queue.pending(), 0);

    // wait 超时主动退役任务, 随后 submit 被拒；已领取结果超 TTL 后不再返回。
    auto now2 = std::make_shared<double>(1000.0);
    HrTaskQueue q2([now2]() { return *now2; });
    auto t = q2.put("btschool", "page", "https://pt.example/myhr.php?hrtype=A&page=99", "A");
    CHECK(!q2.wait(t.id, 0.05).has_value());
    HrChannelResult late;
    late.task_id = t.id;
    late.ok = true;
    late.body = "x";
    CHECK(!q2.submit(late));
    auto t2 = q2.put("btschool", "page", "https://pt.example/myhr.php?hrtype=A&page=100", "A");
    CHECK_EQ(q2.take_batch().size(), static_cast<std::size_t>(1));
    HrChannelResult done;
    done.task_id = t2.id;
    done.ok = true;
    done.body = "y";
    CHECK(q2.submit(done));
    *now2 += kTaskTtlSeconds + 1.0;
    CHECK_EQ(q2.pending(), 0);  // 触发 expire_locked 清理过期结果
    CHECK(!q2.wait(t2.id, 0.1).has_value());
}

// 波级让位语义：login_expired / 内容登录页 / 停机 都不推档位失败、不覆盖既有波证据；
// 波内预算截断按「预算受限(截断)」结算且不推进 fail_streak。
struct StubFetcher final : HrFetcherPort {
    std::vector<HrFetchResponse> responses;
    std::size_t idx = 0;
    HrFetchResponse fetch_text(const std::string&) override {
        if (idx < responses.size()) return responses[idx++];
        HrFetchResponse empty;
        return empty;
    }
};

void seed_wave_evidence(HrSiteData& data) {
    data.fetched_at = 111.0;
    data.wave.healthy_ts = 123.0;
    data.wave.lanes["A"].lane = "A";
    data.wave.lanes["A"].fail_streak = 1;
    data.wave.lanes["A"].pages = 2;
    data.wave.lanes["A"].status = "ok";
    HrHistoryEvent ev;
    ev.ts = 111.0;
    ev.kind = "wave";
    ev.action = "refreshed";
    data.history.push_back(ev);
}

void test_wave_login_and_stopped_yield() {
    TempDir tmp("wave_yield");
    HrAdapterConfig ac;
    ac.site = "btschool";
    ac.hr_page_url = "https://pt.example/myhr.php";
    ac.download_path = "/download.php?id={id}";
    ac.page_param = "page";
    const auto adapter = build_adapter("btschool", ac);
    CHECK(adapter != nullptr);
    const std::string login_html =
        "<html><body><form action=\"takelogin.php\"><input name=\"password\"></form></body></html>";

    for (int variant = 0; variant < 3; ++variant) {
        HrSiteData data;
        seed_wave_evidence(data);
        StubFetcher fetcher;
        HrFetchResponse r;
        if (variant == 0) {
            r.login_expired = true;
            r.error = "扩展取到登录页而非内容(登录态失效, 需人工处理): u";
        } else if (variant == 1) {
            r.ok = true;
            r.text = login_html;
        } else {
            r.stopped = true;
            r.error = "取数通道已停止(HR 取数线程正在停止), 本轮放弃: u";
        }
        fetcher.responses.push_back(r);
        HrWaveRunner runner(*adapter, fetcher, HrWaveConfig{}, [] { return 500.0; });
        const auto result = runner.run_wave(data, {"A", "B", "C"}, true);
        CHECK_EQ(result.action, variant == 2 ? std::string("waiting") : std::string("error"));
        CHECK_EQ(data.fetched_at, 111.0);           // 波证据未被覆盖
        CHECK_EQ(data.wave.healthy_ts, 123.0);
        CHECK_EQ(data.wave.lanes.at("A").fail_streak, 1);  // 未推进失败计数
        CHECK_EQ(data.history.size(), static_cast<std::size_t>(1));  // 未追加历史
        CHECK_EQ(data.rate.last_fetch_ts, 0.0);
        if (variant != 2) CHECK(result.alerted);
    }
}

void test_wave_budget_truncation() {
    TempDir tmp("wave_budget");
    HrAdapterConfig ac;
    ac.site = "btschool";
    ac.hr_page_url = "https://pt.example/myhr.php";
    ac.download_path = "/download.php?id={id}";
    ac.page_param = "page";
    const auto adapter = build_adapter("btschool", ac);
    HrSiteData data;
    seed_wave_evidence(data);
    StubFetcher fetcher;
    HrFetchResponse page;
    page.ok = true;
    page.text = make_page({{101, "2026-09-22 04:00:00"}});
    fetcher.responses.push_back(page);
    HrFetchResponse denied;
    denied.budget_limited = true;
    denied.error = "本波请求预算已用尽(间隔/日额/Retry-After/时间窗), 不派发: u";
    fetcher.responses.push_back(denied);
    HrWaveRunner runner(*adapter, fetcher, HrWaveConfig{}, [] { return 600.0; });
    const auto result = runner.run_wave(data, {"A", "B", "C"}, true);
    CHECK_EQ(result.action, std::string("waiting"));
    CHECK_EQ(result.pages_fetched, 1);
    CHECK_EQ(data.wave.lanes.at("A").fail_streak, 1);   // A 档已有页, 截断不推失败
    CHECK_EQ(data.wave.lanes.at("B").fail_streak, 0);
    CHECK_EQ(data.wave.lanes.at("B").status, std::string("failed"));
    CHECK_EQ(data.wave.lanes.at("B").detail, std::string("预算受限"));
    CHECK(data.wave.notes.find("预算受限") != std::string::npos);
    CHECK_EQ(data.history.size(), static_cast<std::size_t>(2));
    CHECK_EQ(data.history.back().action, std::string("waiting"));
}

void test_fetcher_timeout_empty_and_retry_after() {
    TempDir tmp("fetcher_misc");
    HrTaskQueue queue;
    contracts::HrSiteCheckConfigView site;
    site.enabled = true;
    site.listing = "list";
    site.hr_page_url = "https://pt.example/myhr.php";
    site.download_path = "/download.php?id={id}";
    HrUrlPolicy policy({{"btschool", site}});
    HrChannelFetcher fetcher(queue, policy, 0.05, [] { return true; }, [] { return true; });
    const std::string url = "https://pt.example/myhr.php?hrtype=A&page=1";
    // 等待超时 → channel_unavailable
    queue.put("btschool", "page", url, "A");
    auto timeout_resp = fetcher.fetch_text(url);
    CHECK(timeout_resp.channel_unavailable);
    CHECK(timeout_resp.error.find("超时") != std::string::npos);
    // 空内容回传被拒
    queue.put("btschool", "page", url, "A");
    std::thread t1([&] {
        const auto tasks = queue.take_batch();
        HrChannelResult r;
        r.task_id = tasks[0].id;
        r.ok = true;
        r.body = "";
        CHECK(queue.submit(r));
    });
    auto empty_resp = fetcher.fetch_text(url);
    t1.join();
    CHECK(!empty_resp.ok);
    CHECK(empty_resp.error.find("为空") != std::string::npos);
    // 非 2xx 状态回传失败
    queue.put("btschool", "page", url, "A");
    std::thread t2([&] {
        const auto tasks = queue.take_batch();
        HrChannelResult r;
        r.task_id = tasks[0].id;
        r.status = 503;
        r.error = "HTTP 503";
        CHECK(queue.submit(r));
    });
    auto err_resp = fetcher.fetch_text(url);
    t2.join();
    CHECK(!err_resp.ok);
    CHECK(err_resp.error.find("503") != std::string::npos);

    // retry_after 传播到 wave 级等待分支
    HrAdapterConfig ac = [&] {
        HrAdapterConfig c;
        c.site = "btschool";
        c.hr_page_url = site.hr_page_url;
        c.download_path = site.download_path;
        c.page_param = site.page_param;
        return c;
    }();
    const auto adapter = build_adapter("btschool", ac);
    HrSiteData data;
    StubFetcher stub;
    HrFetchResponse retry;
    retry.retry_after = 120.0;
    stub.responses.push_back(retry);
    HrWaveRunner runner(*adapter, stub, HrWaveConfig{}, [] { return 700.0; });
    const auto result = runner.run_wave(data, {"A", "B", "C"}, true);
    CHECK_EQ(result.action, std::string("waiting"));
    CHECK_EQ(data.retry_after_until, 820.0);  // now(700) + min(120, 86400)
}

void test_runtime_discovery_and_start_failfast() {
    TempDir tmp("discovery_rt");
    const char* prev = std::getenv(
#ifdef _WIN32
        "LOCALAPPDATA"
#else
        "XDG_DATA_HOME"
#endif
    );
    const std::string saved = prev ? prev : "";
#ifdef _WIN32
    _putenv_s("LOCALAPPDATA", tmp.path.string().c_str());
#else
    ::setenv("XDG_DATA_HOME", tmp.path.string().c_str(), 1);
#endif
    struct EnvGuard {
        std::string saved;
        ~EnvGuard() {
#ifdef _WIN32
            _putenv_s("LOCALAPPDATA", saved.c_str());
#else
            if (saved.empty()) ::unsetenv("XDG_DATA_HOME");
            else ::setenv("XDG_DATA_HOME", saved.c_str(), 1);
#endif
        }
    } guard{saved};

    std::string error;
    // 预占首个发现候选端口，断言候选顺延与真实 HTTP 发现响应。
    httplib::Server disc_blocker;
    CHECK(disc_blocker.bind_to_port("127.0.0.1", 19945));
    std::thread disc_th([&] { disc_blocker.listen_after_bind(); });
    disc_blocker.wait_until_ready();
    auto cfg = std::make_shared<contracts::ConfigView>(*make_config(tmp.path.string(), true));
    cfg->hr_check.channel.discovery_port = 19945;
    const std::shared_ptr<const contracts::ConfigView> final_cfg = cfg;
    HrRuntime rt([final_cfg]() { return final_cfg; }, tmp.path.string());
    CHECK(rt.start(error));
    const auto reg = (tmp.path / "auto-qb-hr" /
                      (hr_registry_entry_id(tmp.path.string()) + ".json")).string();
    CHECK(platform::file_exists(reg));
    const auto doc = Json::parse(platform::read_text_file(reg));
    CHECK_EQ(doc.at(0).at("token"), resolve_hr_token("", tmp.path.string()));
    CHECK_EQ(doc.at(0).at("endpoint"), std::string("http://127.0.0.1:19946"));
    httplib::Client disc_client("127.0.0.1", 19946);
    const auto disc_resp = disc_client.Get(kApiDiscover);
    CHECK(disc_resp && disc_resp->status == 200);
    const auto instances = Json::parse(disc_resp->body).at("instances");
    CHECK_EQ(instances.size(), static_cast<std::size_t>(1));
    CHECK_EQ(instances[0].at("id"), hr_registry_entry_id(tmp.path.string()));
    rt.stop();
    disc_blocker.stop();
    disc_th.join();

    // 数据端点端口被占时 fail-fast，不静默降级为无通道只读。
    httplib::Server blocker;
    CHECK(blocker.bind_to_port("127.0.0.1", 19960));
    std::thread th([&] { blocker.listen_after_bind(); });
    blocker.wait_until_ready();
    auto occupied = std::make_shared<contracts::ConfigView>(*make_config(tmp.path.string(), true));
    occupied->hr_check.channel.port = 19960;
    occupied->hr_check.channel.discovery_port = 0;
    const std::shared_ptr<const contracts::ConfigView> occ_final = occupied;
    HrRuntime rt2([occ_final]() { return occ_final; }, tmp.path.string());
    CHECK(!rt2.start(error));
    CHECK(!error.empty());
    CHECK(!rt2.running());
    blocker.stop();
    th.join();
}

double wall_epoch_for_test() {
    return static_cast<double>(std::chrono::duration_cast<std::chrono::seconds>(
        std::chrono::system_clock::now().time_since_epoch()).count());
}

}  // namespace

int main() {
    test_task_queue_and_url_policy();
    test_channel_server_and_discovery();
    test_runtime_production_wave();
    test_runtime_disabled_channel_readonly();
    test_rate_limit_gates();
    test_fetcher_result_kinds_and_budget();
    test_result_endpoint_validation();
    test_stop_during_blocked_wave();
    test_discovery_ttl_and_origin_pin();
    test_config_guard_and_hot_reload();
    test_queue_ttl_and_batch_cap();
    test_runtime_discovery_and_start_failfast();
    test_wave_login_and_stopped_yield();
    test_wave_budget_truncation();
    test_fetcher_timeout_empty_and_retry_after();
    std::cout << "hr_runtime: ALL PASS\n";
    return 0;
}
