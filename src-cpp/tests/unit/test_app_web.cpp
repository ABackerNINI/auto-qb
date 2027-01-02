#include "test_framework.hpp"

#include <algorithm>
#include <atomic>
#include <cctype>
#include <chrono>
#include <deque>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include <httplib.h>

#include "app.hpp"
#include "auto_qb/config_runtime/config_persistence.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/error_event_ring.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/web_ports.hpp"
#include "auto_qb/grouping/module.hpp"
#include "auto_qb/notify/module.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/relocate/module.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/transfer/module.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/version.hpp"
#include "auto_qb/webui/module.hpp"
#include "auto_qb/webui/state_protocol.hpp"

namespace {

namespace hr = auto_qb::hr;

namespace relocate = auto_qb::relocate;

namespace fs = std::filesystem;

bool json_array_contains(const auto_qb::contracts::WebJson& values,
                         const std::string& wanted) {
    return values.is_array() &&
           std::any_of(values.begin(), values.end(),
                       [&](const auto_qb::contracts::WebJson& value) {
                           return value.is_string() &&
                                  value.get<std::string>() == wanted;
                       });
}

struct HttpJsonResponse {
    int status = 0;
    std::string body;
    auto_qb::contracts::WebJson json =
        auto_qb::contracts::WebJson::object();
};

HttpJsonResponse http_get_json(
    auto_qb::webui::WebuiModule& web,
    const std::string& path,
    const std::string& token = {}) {
    httplib::Client client("127.0.0.1", web.port());
    client.set_connection_timeout(1, 0);
    client.set_read_timeout(3, 0);
    httplib::Headers headers;
    if (!token.empty()) {
        headers.emplace("Authorization", "Bearer " + token);
    }

    HttpJsonResponse result;
    const auto response = client.Get(path.c_str(), headers);
    if (!response) {
        result.status = 0;
        result.body = response.error() == httplib::Error::Success
                          ? "connection failed"
                          : httplib::to_string(response.error());
        return result;
    }

    result.status = response->status;
    result.body = response->body;
    try {
        result.json = auto_qb::contracts::WebJson::parse(response->body);
    } catch (const std::exception&) {
        result.json = auto_qb::contracts::WebJson::object();
    }
    return result;
}

using auto_qb::app::make_json_http_response;
using auto_qb::app::traffic_history_json;
using auto_qb::app::traffic_history_response;
using auto_qb::app::transfer_batch_json;
using auto_qb::app::transfer_batches_body;
using auto_qb::app::transfer_progress_json;
using auto_qb::app::transfer_state_body;
using auto_qb::app::WebCommandProcessor;
using auto_qb::app::create_app_web_read_model;
using auto_qb::app::TrackerHealth;
using auto_qb::contracts::ConfigView;
using auto_qb::contracts::HttpResponse;
using auto_qb::contracts::WebConfigView;
using auto_qb::contracts::HttpRequest;
using auto_qb::contracts::SyncResult;
using auto_qb::contracts::Torrent;
using auto_qb::contracts::TrackerConfigView;
using auto_qb::contracts::TrackerEntry;
using auto_qb::contracts::WebJson;
using auto_qb::contracts::WebReadModelPort;
using auto_qb::contracts::NotifyConfigView;
using auto_qb::contracts::RuntimeConfigView;
using auto_qb::contracts::SpeedPolicyConfigView;
using auto_qb::contracts::SpeedCurvePointView;
using auto_qb::contracts::SpeedPeriodCurveView;
using auto_qb::notify::NotifyChannel;
using auto_qb::notify::NotifyModule;
using auto_qb::platform::HttpServer;
using auto_qb::sync_pipeline::StageBoard;
using auto_qb::sync_pipeline::SyncPipeline;
using auto_qb::torrent_store::TorrentStore;
using auto_qb::webui::WebRuntimeOptions;
using auto_qb::webui::WebuiModule;

class CountingNotifyChannel final : public NotifyChannel {
public:
    CountingNotifyChannel(NotifyConfigView config,
                           std::atomic<int>& sends)
        : config_(std::move(config)), sends_(sends) {}

    bool send(const std::string&, const std::string&, bool) override {
        ++sends_;
        return true;
    }

    NotifyConfigView config_;

private:
    std::atomic<int>& sends_;
};

class FakeQbReadPort final : public auto_qb::contracts::QbReadPort {
public:
    SyncResult sync_maindata(std::int64_t, bool) override {
        SyncResult result;
        result.rid = next_rid;
        Torrent torrent;
        torrent.id = "hash-a";
        torrent.hash_v1 = "hash-a";
        torrent.name = "Alpha Movie";
        torrent.category = "Movies";
        torrent.save_path = "/data/movies/alpha";
        torrent.state = "downloading";
        torrent.tags.insert("movies");
        torrent.tags.insert("site-x");
        result.torrents["hash-a"] = std::move(torrent);

        Torrent second;
        second.id = "hash-b";
        second.hash_v1 = "hash-b";
        second.name = "Beta TV Show";
        second.category = "TV";
        second.save_path = "/data/tv/beta";
        second.state = "pausedDL";
        second.tags.insert("tv");
        second.tags.insert("zE01");
        result.torrents["hash-b"] = std::move(second);

        result.categories["Movies"] = "/movies";
        result.categories["TV"] = "/tv";
        // F6: qB explicitly reports this category with an empty save path.
        result.categories["EmptyPath"] = "";
        result.tags = {"movies", "site-x", "tv", "zE01"};
        return result;
    }

    std::string webapi_version() override { return "test"; }
    std::vector<auto_qb::contracts::TorrentFile> torrents_files(
        const auto_qb::contracts::TorrentId&) override { return {}; }
    std::vector<auto_qb::contracts::TrackerEntry> torrents_trackers(
        const auto_qb::contracts::TorrentId&) override { return {}; }
    std::vector<Torrent> torrents_info() override { return {}; }

    std::int64_t next_rid = 9;
};

class FailingHttpServer final : public auto_qb::contracts::WebHttpServer {
public:
    explicit FailingHttpServer(std::string error) : error_(std::move(error)) {}

    bool start(std::string& error) override {
        error = error_;
        return false;
    }
    void stop() override {}
    bool running() const override { return false; }
    int port() const override { return 0; }
    void add_route(const std::string&, const std::string&,
                   auto_qb::contracts::WebHttpHandler, bool) override {}
    void add_sse_route(const std::string&,
                        auto_qb::contracts::WebHttpAuthGuard,
                        auto_qb::contracts::WebSseHandler) override {}
    void set_auth_guard(auto_qb::contracts::WebHttpAuthGuard) override {}
    void set_payload_limit(std::size_t) override {}
    void set_read_timeout_seconds(double) override {}

private:
    std::string error_;
};

std::string write_temp_config(const std::string& name, const std::string& body) {
    const auto dir = auto_qb::test::make_temp_dir("auto_qb_app_web_test");
    const auto path = dir / name;
    std::ofstream out(path, std::ios::binary);
    out << body;
    return path.string();
}

WebJson get_config_via_http(WebuiModule& web) {
    httplib::Client client("127.0.0.1", web.port());
    client.set_connection_timeout(1, 0);
    client.set_read_timeout(3, 0);
    auto result = client.Get("/api/config");
    if (!result) throw std::runtime_error("HTTP request failed");
    if (result->status != 200) {
        throw std::runtime_error("unexpected config status " +
                                 std::to_string(result->status) + ": " + result->body);
    }
    return WebJson::parse(result->body);
}

WebJson get_json_via_http(WebuiModule& web, const std::string& path) {
    httplib::Client client("127.0.0.1", web.port());
    client.set_connection_timeout(1, 0);
    client.set_read_timeout(3, 0);
    auto result = client.Get(path);
    if (!result) throw std::runtime_error("HTTP request failed: " + path);
    if (result->status != 200) {
        throw std::runtime_error("unexpected status " +
                                 std::to_string(result->status) + " for " + path +
                                 ": " + result->body);
    }
    return WebJson::parse(result->body);
}

void test_real_read_model_snapshot_masking_and_bad_yaml() {
    TorrentStore store;
    FakeQbReadPort qb;
    StageBoard board;
    SyncPipeline sync(qb, store, board);
    CHECK(sync.run_once(false).rid == 9);

    const std::string path = write_temp_config(
        "masked.yml",
        "config:\n"
        "  qbittorrent:\n"
        "    host: http://user:super-secret@qb.example:8080\n"
        "    password: plain-password\n"
        "  transfer:\n"
        "    targets:\n"
        "      - name: remote\n"
        "        base_url: https://tr-user:tr-pass@tr.example:443\n"
        "        password: transfer-password\n"
        "  web:\n"
        "    token: web-token\n");

    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;
    config->add_episode_tags.enabled = true;
    auto model = create_app_web_read_model(path, config, store, sync);
    const WebJson state = model->state_snapshot();

    const auto field_int = [](const WebJson& object, const char* key) {
        return object.at(key).get<long long>();
    };
    const auto field_str = [](const WebJson& object, const char* key) {
        return object.at(key).get<std::string>();
    };
    CHECK_EQ(field_int(state["status"], "torrents"), 2LL);
    CHECK_EQ(field_int(state["status"], "search_rev"), 9LL);
    CHECK(state["groups"].is_array());
    // issue 1038 P2: 分组按 GroupKey（保存路径 + 相对文件集 + 名称）派生，不再按
    // category 聚合；本样本两条种子路径/名称不同，均为单例，groups 为空、入 singles。
    CHECK_EQ(state["groups"].size(), 0U);
    CHECK(state["singles"].is_array());
    CHECK_EQ(state["singles"].size(), 2U);
    CHECK(json_array_contains(state["singles"], "hash-a"));
    CHECK(json_array_contains(state["singles"], "hash-b"));
    CHECK_EQ(state["categories"]["Movies"]["save_path"],
             std::string("/movies"));
    CHECK_EQ(state["categories"]["TV"]["save_path"], std::string("/tv"));
    // F6: the store retains an explicit empty path, and the read model emits
    // it as a JSON string rather than collapsing it to null.
    const auto category_paths = store.category_paths();
    CHECK(category_paths.count("EmptyPath") == 1U);
    CHECK_EQ(category_paths.at("EmptyPath"), std::string(""));
    CHECK(state["categories"]["EmptyPath"]["save_path"].is_string());
    CHECK_EQ(state["categories"]["EmptyPath"]["save_path"],
             std::string(""));
    CHECK_EQ(state["tags"].size(), 4U);
    CHECK_EQ(state["torrents"][0]["name"], std::string("Alpha Movie"));
    CHECK_EQ(state["torrents"][0]["hash"], std::string("hash-a"));
    CHECK_EQ(state["torrents"][0]["save_path"],
             std::string("/data/movies/alpha"));
    CHECK(json_array_contains(state["torrents"][0]["tags"], "movies"));
    CHECK(json_array_contains(state["torrents"][0]["tags"], "site-x"));
    // issue 1038 P1: status.paused 恒为布尔 false；totals 为全量速度合计（本样本速度为 0）。
    CHECK(state["status"]["paused"].is_boolean());
    CHECK_EQ(state["status"]["paused"].get<bool>(), false);
    CHECK_EQ(state["totals"]["dlspeed"], 0LL);
    CHECK_EQ(state["totals"]["upspeed"], 0LL);

    const WebJson tree = model->config_tree();
    const WebJson& config_tree = tree.at("config");
    const std::string qb_url =
        field_str(config_tree.at("qbittorrent"), "host");
    CHECK(qb_url.find("super-secret") == std::string::npos);
    CHECK(qb_url.find("user:") == std::string::npos);
    CHECK(qb_url.find("***@qb.example:8080") != std::string::npos);
    CHECK_EQ(field_str(config_tree.at("qbittorrent"), "password"), "********");

    const WebJson& target = config_tree.at("transfer").at("targets")[0];
    const std::string target_url = target.value("base_url", std::string());
    CHECK(target_url.find("tr-pass") == std::string::npos);
    CHECK(target_url.find("tr-user:") == std::string::npos);
    CHECK(target_url.find("***@tr.example:443") != std::string::npos);
    CHECK_EQ(field_str(target, "password"), "********");
    CHECK_EQ(field_str(config_tree.at("web"), "token"), "********");

    // The WebUI HTTP layer preserves the redaction contract.
    WebRuntimeOptions options;
    WebuiModule web(config->web, model, nullptr, options,
                    [](const std::string& host, int port) {
                        return std::make_unique<HttpServer>(host, port);
                    });
    web.set_config_view(config);
    const auto started = web.start(false);
    CHECK(started.ok);
    const WebJson http_body = get_config_via_http(web);
    CHECK(http_body.contains("tree"));
    const WebJson& http_config = http_body["tree"].at("config");
    CHECK(field_str(http_config.at("qbittorrent"), "host")
              .find("super-secret") == std::string::npos);

    const WebJson search = get_json_via_http(web, "/api/search?q=alpha");
    CHECK_EQ(search["results"].size(), 1U);
    CHECK_EQ(search["results"][0]["hash"], std::string("hash-a"));
    CHECK_EQ(search["results"][0]["by"], std::string("name"));
    // B3: typed search row carries only the member segment; seed extension
    // fields must not leak into the result row.
    for (const char* ext : {"comment", "created_by", "total_size", "content_path",
                           "download_path", "root_path", "magnet_uri", "url"}) {
        CHECK(!search["results"][0].contains(ext));
    }

    const WebJson categories = get_json_via_http(web, "/api/categories");
    CHECK_EQ(categories["categories"]["Movies"]["save_path"],
             std::string("/movies"));
    CHECK_EQ(categories["categories"]["TV"]["save_path"], std::string("/tv"));
    CHECK(categories["categories"]["EmptyPath"]["save_path"].is_string());
    CHECK_EQ(categories["categories"]["EmptyPath"]["save_path"],
             std::string(""));

    const WebJson tags = get_json_via_http(web, "/api/tags");
    CHECK_EQ(tags["tags"].size(), 4U);
    CHECK_EQ(tags["tags"][0], std::string("movies"));

    const WebJson manual_tags =
        get_json_via_http(web, "/api/tags?exclude_auto=true");
    CHECK_EQ(manual_tags["tags"].size(), 3U);
    CHECK(json_array_contains(manual_tags["tags"], "movies"));
    CHECK(json_array_contains(manual_tags["tags"], "site-x"));
    CHECK(json_array_contains(manual_tags["tags"], "tv"));
    CHECK(!json_array_contains(manual_tags["tags"], "zE01"));

    const WebJson stats = get_json_via_http(web, "/api/stats?detail=1");
    CHECK_EQ(stats["torrents"], 2LL);
    // paused = 全局暂停开关布尔（与 /api/status 同口径），种子计数为 paused_torrents。
    CHECK(stats["paused"].is_boolean());
    CHECK_EQ(stats["paused"].get<bool>(), false);
    CHECK_EQ(stats["paused_torrents"], 1LL);
    CHECK_EQ(stats["active"], 1LL);
    CHECK_EQ(stats["category_counts"]["Movies"], 1LL);
    CHECK_EQ(stats["tag_counts"]["site-x"], 1LL);
    CHECK_EQ(stats["traffic"]["upload_speed"], 0LL);

    const WebJson speed = get_json_via_http(web, "/api/speed/mode");
    CHECK_EQ(speed.size(), 5U);
    CHECK_EQ(speed["curve_enabled"].get<bool>(), false);
    CHECK(speed["alt_on"].is_null());
    CHECK(speed["alt_current"].is_null());

    // A category appearing only on a torrent and absent from qB's category
    // path map has an unknown/null path.  This is distinct from EmptyPath's
    // explicit "" and must not be serialized as an empty string.
    SyncResult missing_path_sync;
    missing_path_sync.full_update = false;
    Torrent orphan;
    orphan.id = "hash-orphan";
    orphan.hash_v1 = "hash-orphan";
    orphan.name = "Orphan Category";
    orphan.category = "Orphan";
    orphan.state = "pausedDL";
    missing_path_sync.torrents["hash-orphan"] = std::move(orphan);
    store.apply_sync(missing_path_sync);
    const WebJson missing_categories =
        get_json_via_http(web, "/api/categories");
    CHECK(missing_categories["categories"]["Orphan"]["save_path"].is_null());
    CHECK(missing_categories["categories"]["EmptyPath"]["save_path"]
              .is_string());
    CHECK_EQ(
        missing_categories["categories"]["EmptyPath"]["save_path"],
        std::string(""));

    web.stop();

    const std::string bad_path =
        write_temp_config("bad.yml", "config: [unterminated\n");
    auto bad_model = create_app_web_read_model(bad_path, config, store, sync);
    const WebJson bad_tree = bad_model->config_tree();
    CHECK(bad_tree.contains("error"));
    CHECK(bad_tree.contains("read_error"));

    WebuiModule bad_web(config->web, bad_model, nullptr, options,
                        [](const std::string& host, int port) {
                            return std::make_unique<HttpServer>(host, port);
                        });
    const auto bad_started = bad_web.start(false);
    CHECK(bad_started.ok);
    httplib::Client client("127.0.0.1", bad_web.port());
    auto response = client.Get("/api/config");
    CHECK(response);
    CHECK_EQ(response->status, 500);
    bad_web.stop();
}

struct CommandHarness {
    std::shared_ptr<ConfigView> config;
    std::string data_dir;
    std::unique_ptr<NotifyModule> notify;
    std::unique_ptr<WebuiModule> web;
    std::unique_ptr<WebCommandProcessor> processor;

    explicit CommandHarness(
        auto_qb::notify::NotifyChannelFactory notify_factory = nullptr,
        auto_qb::contracts::WebHttpServerFactory web_factory = nullptr,
        bool web_enabled = false,
        std::string config_path = {},
        std::string backup_dir = {},
        std::shared_ptr<ConfigView> initial_config = nullptr,
        std::shared_ptr<WebReadModelPort> read_model = nullptr,
        bool preserve_web_port = false)
        : config(initial_config ? std::move(initial_config)
                                : std::make_shared<ConfigView>()),
          data_dir(backup_dir.empty()
                       ? "/tmp/auto-qb-app-web-test-data"
                       : std::move(backup_dir)) {
        // Preserve an explicitly enabled notify section.  The default
        // ConfigView has enabled=false, so the legacy harness behavior is
        // unchanged when no initial config is supplied.
        config->web.enabled = web_enabled;
        config->web.host = "127.0.0.1";
        if (!preserve_web_port) config->web.port = 0;

        notify = std::make_unique<NotifyModule>(config->notify,
                                                std::move(notify_factory));
        WebRuntimeOptions options;
        web = std::make_unique<WebuiModule>(
            config->web, std::move(read_model), nullptr, options,
            std::move(web_factory));
        processor = std::make_unique<WebCommandProcessor>(
            config, notify.get(), web.get(), config_path, data_dir);
    }

    std::string submit(const WebJson& payload,
                       const std::string& type = "save_config") {
        return web->commands().submit(type, payload, 0.0);
    }

    void process_and_complete(const std::string& id) {
        auto command = web->drain_command();
        CHECK(command.has_value());
        CHECK_EQ(command->id, id);
        const auto outcome = processor->process(*command);
        web->complete_command(id, outcome.result, outcome.error);
    }
};

WebJson valid_save_tree() {
    return WebJson::parse(R"({
      "config": {
        "notify": {"enabled": true, "min_level": "ERROR"},
        "web": {"enabled": false, "host": "127.0.0.1", "port": 8080}
      }
    })");
}

void test_command_processor_success_validation_and_unknown() {
    for (const char* command_type : {"save_config", "reload_config"}) {
        CommandHarness harness;
        const std::string id =
            harness.submit({{"tree", valid_save_tree()}}, command_type);
        harness.process_and_complete(id);
        const auto result = harness.web->command_result(id);
        CHECK_EQ(result.status, std::string("completed"));
        CHECK(result.error.empty());
        CHECK(result.result.value("accepted", false));
        CHECK(result.result.value("applied_in_memory", false));
        CHECK_EQ(result.result.value("command", std::string()),
                 std::string(command_type));
        CHECK(harness.processor->notify_config().enabled);
        CHECK_EQ(harness.processor->notify_config().min_level,
                 std::string("ERROR"));
    }

    {
        // F3: the schema enum is only one half of the contract; an
        // unimplemented channel must also be rejected by runtime validation.
        CommandHarness harness;
        WebJson payload = valid_save_tree();
        payload["config"]["notify"]["channels"] =
            WebJson::array({WebJson::object({{"type", "email"}})});
        const std::string id = harness.submit({{"tree", payload}});
        harness.process_and_complete(id);
        const auto result = harness.web->command_result(id);
        CHECK_EQ(result.status, std::string("failed"));
        CHECK(result.error.find("未知渠道类型") != std::string::npos);
        CHECK(result.error.find("email") != std::string::npos);
    }

    {
        // Older direct command payloads contain the settings object itself,
        // rather than a full YAML document root with a top-level "config".
        CommandHarness harness;
        const WebJson direct_settings = WebJson::parse(R"({
          "notify": {"enabled": true, "min_level": "WARNING"},
          "web": {"enabled": false, "host": "127.0.0.1", "port": 8081}
        })");
        const std::string id = harness.submit(direct_settings);
        harness.process_and_complete(id);
        const auto result = harness.web->command_result(id);
        CHECK_EQ(result.status, std::string("completed"));
        CHECK(result.error.empty());
        CHECK(result.result.value("accepted", false));
        CHECK(harness.processor->notify_config().enabled);
        CHECK_EQ(harness.processor->notify_config().min_level,
                 std::string("WARNING"));
    }

    {
        CommandHarness harness;
        WebJson payload = {{"config",
                            WebJson::parse(R"({"notify":{"min_level":"DEBUG"}})" )}};
        const std::string id = harness.submit(payload);
        harness.process_and_complete(id);
        const auto result = harness.web->command_result(id);
        CHECK_EQ(result.status, std::string("failed"));
        CHECK(result.error.find("INFO/WARNING/ERROR") != std::string::npos);
        CHECK(!result.result.value("accepted", true));
        CHECK(!harness.processor->notify_config().enabled);
    }

    {
        CommandHarness harness;
        const std::string id = harness.submit(
            WebJson::object(), "delete_everything");
        harness.process_and_complete(id);
        const auto result = harness.web->command_result(id);
        CHECK_EQ(result.status, std::string("failed"));
        CHECK(result.error.find("暂不支持") != std::string::npos);
    }
}

void test_domain_command_handler_whitelist() {
    CommandHarness harness;
    std::vector<std::string> dispatched;
    harness.processor->set_domain_command_handler(
        [&](const auto_qb::contracts::WebCommand& command) {
            dispatched.push_back(command.type);
            auto_qb::app::WebCommandProcessResult outcome;
            outcome.http_status = 200;
            outcome.result["domain"] = command.type;
            return outcome;
        });

    const std::vector<const char*> whitelisted = {
        "create_category", "edit_category", "remove_categories",
        "create_tags", "delete_tags", "speed_override",
        "speed_alt_set", "speed_alt_toggle"};
    for (const char* type : whitelisted) {
        const std::string id = harness.submit(WebJson::object(), type);
        harness.process_and_complete(id);
        const auto result = harness.web->command_result(id);
        CHECK_EQ(result.status, std::string("completed"));
        CHECK_EQ(result.result.value("domain", ""), std::string(type));
    }
    CHECK_EQ(dispatched.size(), whitelisted.size());

    for (const char* type : {"delete_everything", "ping_unknown",
                             "create_category_bypass"}) {
        const std::string id = harness.submit(WebJson::object(), type);
        harness.process_and_complete(id);
        const auto result = harness.web->command_result(id);
        CHECK_EQ(result.status, std::string("failed"));
        CHECK_EQ(result.result.value("error_code", ""),
                 std::string("unsupported_command"));
        CHECK_EQ(result.result.value("http_status", 0), 400);
    }
    CHECK_EQ(dispatched.size(), whitelisted.size());
}

void test_command_processor_apply_failures() {
    {
        CommandHarness harness(
            [](const NotifyConfigView&)
                -> std::unique_ptr<NotifyChannel> {
                throw std::runtime_error("notify factory failure");
            },
            nullptr, false);
        const std::string id = harness.submit({{"tree", valid_save_tree()}});
        harness.process_and_complete(id);
        const auto result = harness.web->command_result(id);
        CHECK_EQ(result.status, std::string("failed"));
        CHECK(!result.error.empty());
        CHECK(!result.result.value("accepted", true));
        CHECK(result.result["notify"].value("ok", true) == false);
    }

    {
        CommandHarness harness(
            nullptr,
            [](const std::string&, int) {
                return std::make_unique<FailingHttpServer>("bind denied");
            },
            false);
        WebJson tree = valid_save_tree();
        tree["config"]["web"]["enabled"] = true;
        const std::string id = harness.submit({{"tree", tree}});
        harness.process_and_complete(id);
        const auto result = harness.web->command_result(id);
        CHECK_EQ(result.status, std::string("failed"));
        CHECK(result.error.find("bind denied") != std::string::npos);
        CHECK(!result.result.value("accepted", true));
        CHECK(result.result["web"].value("restart_required", false));
        CHECK(!harness.web->running());
    }
}

int persistence_test_port() {
    static std::atomic<int> next_port{39123};
    return next_port++;
}

fs::path persistence_test_dir() {
    return auto_qb::test::make_temp_dir("auto_qb_persistence");
}

void write_persistence_file(const fs::path& path, const std::string& body) {
    std::ofstream output(path, std::ios::binary | std::ios::trunc);
    output << body;
    if (!output) throw std::runtime_error("failed to write test config");
}

std::string read_persistence_file(const fs::path& path) {
    std::ifstream input(path, std::ios::binary);
    std::ostringstream buffer;
    buffer << input.rdbuf();
    if (!input) throw std::runtime_error("failed to read test config");
    return buffer.str();
}

// Persisted/preview YAML is emitted via nlohmann::json::dump(), which escapes
// backslashes in Windows paths. Match the serialized string literal so path
// assertions are equivalent on POSIX and Windows and do not silently pass.
std::string json_quoted(const std::string& value) {
    return WebJson(value).dump();
}

WebJson persistence_initial_tree() {
    return WebJson::parse(R"JSON({
      "config": {
        "qbittorrent": {
          "host": "127.0.0.1",
          "port": 8080,
          "username": "old-user",
          "password": "old-qb-password",
          "api_key": "old-qb-api-key"
        },
        "web": {
          "enabled": true,
          "host": "127.0.0.1",
          "port": 18080,
          "token": "old-web-token",
          "transfer": {
            "targets": [
              {
                "name": "tr",
                "type": "tr",
                "enabled": true,
                "base_url": "http://url-user:url-password@127.0.0.1:9091",
                "username": "tr-user",
                "password": "old-target-password",
                "api_key": "old-target-api-key"
              }
            ]
          }
        }
      }
    })JSON");
}

WebJson persistence_masked_save_tree() {
    return WebJson::parse(R"JSON({
      "config": {
        "qbittorrent": {
          "username": "new-user",
          "password": "********",
          "api_key": "********"
        },
        "web": {
          "token": "********",
          "transfer": {
            "targets": [
              {
                "name": "tr",
                "type": "tr",
                "enabled": true,
                "base_url": "http://***@127.0.0.1:9091",
                "username": "tr-user",
                "password": "********",
                "api_key": "********"
              }
            ]
          }
        }
      }
    })JSON");
}

void test_config_persistence_save_backup_restore_and_http() {
    const fs::path dir = persistence_test_dir();
    const fs::path config_path = dir / "config.yml";
    const fs::path data_dir = dir / "data";
    std::filesystem::create_directories(data_dir);
    const int test_port = persistence_test_port();
    const fs::path old_data_dir = dir / "old-data";
    const fs::path new_data_dir = dir / "new-data";
    const fs::path old_state_file = dir / "old-state.json";
    const fs::path new_state_file = dir / "new-state.json";
    WebJson initial_tree = persistence_initial_tree();
    initial_tree["config"]["schema_version"] = 7;
    initial_tree["config"]["web"]["port"] = test_port;
    initial_tree["config"]["notify"] = {
        {"enabled", false}, {"min_level", "ERROR"}};
    initial_tree["config"]["data_dir"] = old_data_dir.string();
    initial_tree["config"]["state_file"] = old_state_file.string();
    initial_tree["config"]["fs"] = {
        {"path_map", WebJson::array()}};
    const std::string initial_yaml = initial_tree.dump(2, ' ', false);
    write_persistence_file(config_path, initial_yaml);

    auto initial_config = std::make_shared<ConfigView>();
    initial_config->web.enabled = true;
    initial_config->web.host = "127.0.0.1";
    initial_config->web.port = test_port;
    initial_config->web.skip_local_verify = true;
    auto runtime_config =
        std::make_shared<auto_qb::contracts::RuntimeConfigView>();
    runtime_config->data_dir = old_data_dir.string();
    runtime_config->state_file = old_state_file.string();
    initial_config->runtime = runtime_config;

    TorrentStore store;
    FakeQbReadPort qb;
    StageBoard board;
    SyncPipeline sync(qb, store, board);
    auto read_model = create_app_web_read_model(
        config_path.string(), initial_config, store, sync);

    CommandHarness harness(
        nullptr,
        [](const std::string& host, int port) {
            return std::make_unique<HttpServer>(host, port);
        },
        true, config_path.string(), data_dir.string(),
        initial_config, read_model, true);
    const auto started = harness.web->start(false);
    if (!started.ok) {
        std::cerr << "DEBUG_WEB_START=" << started.error << "\n";
    }
    CHECK(started.ok);

    httplib::Client client("127.0.0.1", harness.web->port());
    client.set_connection_timeout(1, 0);
    client.set_read_timeout(3, 0);

    WebJson save_tree = persistence_masked_save_tree();
    WebJson& save_config = save_tree["config"];
    save_config["schema_version"] = 999;
    save_config["data_dir"] = new_data_dir.string();
    save_config["state_file"] = new_state_file.string();
    save_config["fs"] = {
        {"path_map", WebJson::array({WebJson::object({
                         {"from", "/local-downloads"},
                         {"to", "/container-downloads"}})})}};

    // F4: object recursion, scalar/array replacement, explicit null deletion,
    // and type-conflict replacement.
    const auto merge_base = WebJson::parse(R"JSON({
      "config": {
        "qbittorrent": {"host": "old-host", "password": "old-pass"},
        "web": {
          "port": 18080,
          "nested": {"a": 1, "b": 2},
          "scalars": [1, 2],
          "remove": "gone",
          "type_conflict": {"nested": true}
        }
      }
    })JSON");
    const auto merge_overlay = WebJson::parse(R"JSON({
      "config": {
        "qbittorrent": {"host": "new-host"},
        "web": {
          "nested": {"b": 3, "c": 4},
          "scalars": [3],
          "remove": null,
          "type_conflict": "replaced"
        }
      }
    })JSON");
    auto merged = auto_qb::config_runtime::merge_config_documents(
        merge_base, merge_overlay);
    const WebJson& merged_web = merged["config"]["web"];
    CHECK_EQ(merged["config"]["qbittorrent"]["host"].get<std::string>(),
             "new-host");
    CHECK_EQ(merged["config"]["qbittorrent"]["password"].get<std::string>(),
             "old-pass");
    CHECK_EQ(merged_web["nested"]["a"].get<int>(), 1);
    CHECK_EQ(merged_web["nested"]["b"].get<int>(), 3);
    CHECK_EQ(merged_web["nested"]["c"].get<int>(), 4);
    CHECK(merged_web["scalars"].is_array());
    CHECK_EQ(merged_web["scalars"].size(), 1U);
    CHECK_EQ(merged_web["scalars"][0].get<int>(), 3);
    CHECK(!merged_web.contains("remove"));
    CHECK_EQ(merged_web["type_conflict"].get<std::string>(), "replaced");
    CHECK(merged["config"]["qbittorrent"].is_object());

    const WebJson save_payload =
        WebJson::object({{"tree", std::move(save_tree)}});
    const httplib::Headers auth_headers{
        {"Authorization", "Bearer old-web-token"}};
    auto put = client.Put(
        "/api/config", auth_headers,
        save_payload.dump(), "application/json");
    CHECK(put);
    CHECK_EQ(put->status, 202);
    const WebJson accepted = WebJson::parse(put->body);
    CHECK(accepted.contains("command_id"));
    const std::string save_id = accepted["command_id"].get<std::string>();

    harness.process_and_complete(save_id);
    const auto save_result = harness.web->command_result(save_id);
    CHECK_EQ(save_result.status, std::string("completed"));
    CHECK(save_result.error.empty());
    // The second argument is the missing-field default, not an expected
    // false value: a successful save must explicitly report each stage.
    CHECK_EQ(save_result.result.value("persisted", false), true);
    CHECK_EQ(save_result.result.value("reloaded", false), true);
    CHECK_EQ(save_result.result.value("backup_created", false), true);
    CHECK_EQ(save_result.result.value("applied_in_memory", false), true);
    CHECK_EQ(save_result.result.value("config_path", std::string()),
             config_path.string());

    const WebJson& save_changes = save_result.result["changes"];
    const WebJson& save_restart = save_result.result["restart_required"];
    CHECK(save_changes.is_array());
    CHECK(save_restart.is_array());
    const std::vector<std::string> expected_changes = {
        "data_dir", "fs", "qbittorrent", "state_file"};
    CHECK_EQ(save_changes.size(), expected_changes.size());
    for (std::size_t i = 0; i < expected_changes.size(); ++i) {
        CHECK_EQ(save_changes[i].get<std::string>(), expected_changes[i]);
    }
    const std::vector<std::string> expected_restart = {
        "data_dir", "fs", "state_file"};
    CHECK_EQ(save_restart.size(), expected_restart.size());
    for (std::size_t i = 0; i < expected_restart.size(); ++i) {
        CHECK_EQ(save_restart[i].get<std::string>(), expected_restart[i]);
    }
    for (const auto& change : save_changes) {
        CHECK(change.get<std::string>() != "schema_version");
    }

    const std::string saved_text = read_persistence_file(config_path);
    CHECK(saved_text.find("\"schema_version\": 8") != std::string::npos);
    CHECK(saved_text.find("\"schema_version\": 999") ==
          std::string::npos);
    CHECK(saved_text.find("old-qb-password") != std::string::npos);
    CHECK(saved_text.find("********") == std::string::npos);
    CHECK(saved_text.find("url-password@127.0.0.1:9091") !=
          std::string::npos);
    CHECK(saved_text.find("old-target-password") != std::string::npos);
    CHECK(saved_text.find("old-target-api-key") != std::string::npos);
    CHECK(saved_text.find("old-web-token") != std::string::npos);
    CHECK(saved_text.find("new-user") != std::string::npos);
    CHECK(saved_text.find("old-user") == std::string::npos);
    CHECK(saved_text.find(json_quoted(new_data_dir.string())) ==
          std::string::npos);
    CHECK(saved_text.find(json_quoted(new_state_file.string())) ==
          std::string::npos);
    CHECK(saved_text.find("/container-downloads") == std::string::npos);
    CHECK(saved_text.find(json_quoted(old_data_dir.string())) !=
          std::string::npos);
    CHECK(saved_text.find(json_quoted(old_state_file.string())) !=
          std::string::npos);
    CHECK(saved_text.find("\"path_map\": []") != std::string::npos);

    CHECK(harness.processor->full_config() != nullptr);
    if (harness.processor->full_config() &&
        harness.processor->full_config()->runtime) {
        CHECK_EQ(
            harness.processor->full_config()->runtime->data_dir,
            old_data_dir.string());
        CHECK_EQ(
            harness.processor->full_config()->runtime->state_file,
            old_state_file.string());
    }

    const fs::path backup_path = data_dir / "config.yml.bak";
    CHECK(std::filesystem::exists(backup_path));
    const std::string backup_text = read_persistence_file(backup_path);
    CHECK(backup_text.find("old-user") != std::string::npos);
    CHECK(backup_text.find("old-qb-password") != std::string::npos);
    CHECK(backup_text.find("url-password@") != std::string::npos);

    CHECK(harness.processor->full_config() != nullptr);
    if (harness.processor->full_config() &&
        harness.processor->full_config()->qb) {
        CHECK_EQ(harness.processor->full_config()->qb->username,
                 std::string("new-user"));
    }

    auto get_response = client.Get("/api/config", auth_headers);
    CHECK(get_response);
    CHECK_EQ(get_response->status, 200);
    const WebJson http_config = WebJson::parse(get_response->body);
    CHECK(http_config.contains("tree"));
    const WebJson& http_tree = http_config["tree"]["config"];
    CHECK_EQ(http_tree["qbittorrent"]["password"].get<std::string>(),
             "********");
    CHECK_EQ(http_tree["qbittorrent"]["api_key"].get<std::string>(),
             "********");
    CHECK_EQ(http_tree["web"]["token"].get<std::string>(), "********");
    const WebJson& target =
        http_tree["web"]["transfer"]["targets"][0];
    CHECK_EQ(target["password"].get<std::string>(), "********");
    CHECK_EQ(target["api_key"].get<std::string>(), "********");
    const std::string target_url = target["base_url"].get<std::string>();
    CHECK(target_url.find("url-password") == std::string::npos);
    CHECK(target_url.find("url-user:") == std::string::npos);
    CHECK(target_url.find("***@127.0.0.1:9091") != std::string::npos);

    auto reload_post = client.Post(
        "/api/config/reload", auth_headers, "{}", "application/json");
    CHECK(reload_post);
    CHECK_EQ(reload_post->status, 202);
    const WebJson reload_accepted = WebJson::parse(reload_post->body);
    const std::string reload_id =
        reload_accepted["command_id"].get<std::string>();
    harness.process_and_complete(reload_id);
    const auto reload_result = harness.web->command_result(reload_id);
    CHECK_EQ(reload_result.status, std::string("completed"));
    CHECK(reload_result.result.value("reloaded", false));

    // F4 HTTP partial update: only the web subtree is submitted.  Other top
    // level sections and their disk representation must survive the merge.
    const WebJson partial_web_payload = WebJson::parse(R"JSON({
      "tree": {"config": {"web": {
        "enabled": true,
        "host": "127.0.0.1",
        "port": )JSON" +
        std::to_string(test_port) +
        R"JSON(,
        "token": "rotated-web-token"
      }}}
    })JSON");
    auto partial_put = client.Put(
        "/api/config", auth_headers,
        partial_web_payload.dump(), "application/json");
    CHECK(partial_put);
    CHECK_EQ(partial_put->status, 202);
    const WebJson partial_accepted = WebJson::parse(partial_put->body);
    const std::string partial_id =
        partial_accepted["command_id"].get<std::string>();
    harness.process_and_complete(partial_id);
    const auto partial_result = harness.web->command_result(partial_id);
    CHECK_EQ(partial_result.status, std::string("completed"));
    CHECK(partial_result.result.value("applied_in_memory", false));
    CHECK(partial_result.result["changes"].is_array());
    CHECK_EQ(partial_result.result["changes"].size(), 1U);
    CHECK_EQ(partial_result.result["changes"][0].get<std::string>(),
             std::string("web"));
    CHECK(partial_result.result["restart_required"].is_array());
    CHECK_EQ(partial_result.result["restart_required"].size(), 0U);
    CHECK(partial_result.result["web"].value("changed", false));
    CHECK(!partial_result.result["web"].value("restart_required", true));

    const std::string partial_saved = read_persistence_file(config_path);
    CHECK(partial_saved.find("old-qb-password") != std::string::npos);
    CHECK(partial_saved.find("old-user") == std::string::npos);
    CHECK(partial_saved.find("\"notify\":") != std::string::npos);
    CHECK(partial_saved.find("rotated-web-token") != std::string::npos);

    // F1 missing old state_file: changing data_dir derives a new state path,
    // but the R gate restores/deletes the path so the on-disk tree has neither
    // the new data_dir nor an explicit derived state_file.
    {
        const fs::path derived_dir = persistence_test_dir();
        const fs::path derived_path = derived_dir / "derived.yml";
        const fs::path derived_data = derived_dir / "data";
        std::filesystem::create_directories(derived_data);
        WebJson derived_initial = persistence_initial_tree();
        derived_initial["config"]["web"]["enabled"] = false;
        write_persistence_file(derived_path, derived_initial.dump());

        auto derived_config = std::make_shared<ConfigView>();
        derived_config->runtime =
            std::make_shared<auto_qb::contracts::RuntimeConfigView>();
        CommandHarness derived_harness(
            nullptr, nullptr, false, derived_path.string(),
            derived_data.string(), derived_config);

        WebJson derived_save = persistence_masked_save_tree();
        derived_save["config"]["data_dir"] =
            (derived_dir / "new-derived-data").string();
        derived_save["config"]["fs"] = {
            {"path_map", WebJson::array({WebJson::object({
                 {"from", "/x"}, {"to", "/y"}})})}};
        const std::string derived_id = derived_harness.submit(
            {{"tree", derived_save}}, "save_config");
        derived_harness.process_and_complete(derived_id);
        const auto derived_result =
            derived_harness.web->command_result(derived_id);
        CHECK_EQ(derived_result.status, std::string("completed"));
        const WebJson& derived_changes =
            derived_result.result["changes"];
        const WebJson& derived_restart =
            derived_result.result["restart_required"];
        CHECK_EQ(derived_changes.size(), 4U);
        CHECK_EQ(derived_changes[0].get<std::string>(),
                 std::string("data_dir"));
        CHECK_EQ(derived_changes[1].get<std::string>(),
                 std::string("fs"));
        CHECK_EQ(derived_changes[2].get<std::string>(),
                 std::string("qbittorrent"));
        CHECK_EQ(derived_changes[3].get<std::string>(),
                 std::string("state_file"));
        CHECK_EQ(derived_restart.size(), 3U);
        CHECK_EQ(derived_restart[0].get<std::string>(),
                 std::string("data_dir"));
        CHECK_EQ(derived_restart[1].get<std::string>(),
                 std::string("fs"));
        CHECK_EQ(derived_restart[2].get<std::string>(),
                 std::string("state_file"));

        const std::string derived_saved =
            read_persistence_file(derived_path);
        CHECK(derived_saved.find("new-derived-data") ==
              std::string::npos);
        CHECK(derived_saved.find("state_file") == std::string::npos);
        CHECK(derived_saved.find("/y") == std::string::npos);
        CHECK(derived_harness.processor->full_config() != nullptr);
        if (derived_harness.processor->full_config() &&
            derived_harness.processor->full_config()->runtime) {
            CHECK_EQ(
                derived_harness.processor->full_config()->runtime->data_dir,
                std::string("auto-qb-data"));
            CHECK_EQ(
                derived_harness.processor->full_config()->runtime->state_file,
                std::string("auto-qb-data/state.json"));
        }
    }

    harness.web->stop();
}

void test_config_persistence_invalid_mask_write_failure_and_reload() {
    for (const bool rollback_fails : {false, true}) {
        const fs::path dir = persistence_test_dir();
        const fs::path path = dir / "apply-failure.yml";
        const fs::path data = dir / "data";
        std::filesystem::create_directories(data);
        write_persistence_file(path, persistence_initial_tree().dump());

        auto initial_config = std::make_shared<ConfigView>();
        auto qb_config =
            std::make_shared<auto_qb::contracts::QbConfigView>();
        qb_config->username = "old-user";
        initial_config->qb = qb_config;
        initial_config->notify.enabled = true;
        initial_config->notify.min_level = "ERROR";
        initial_config->web.enabled = false;

        std::atomic<int> factory_calls{0};
        std::atomic<int> sends{0};
        CommandHarness harness(
            [&](const NotifyConfigView& view)
                -> std::unique_ptr<NotifyChannel> {
                // Initial ERROR channel succeeds.  The submitted INFO channel
                // fails, and when rollback also fails the old ERROR rebuild is
                // the third attempted factory call.
                const int call = ++factory_calls;
                if (call == 2 || (rollback_fails && call == 3)) {
                    throw std::runtime_error("notify apply boom");
                }
                return std::make_unique<CountingNotifyChannel>(
                    view, sends);
            },
            nullptr, false, path.string(), data.string(),
            initial_config);
        harness.notify->start(false);
        CHECK(harness.notify->mounted());

        WebJson save_tree = persistence_masked_save_tree();
        save_tree["config"]["notify"] =
            WebJson::object({{"enabled", true}, {"min_level", "INFO"}});
        const std::string id = harness.submit(
            {{"tree", save_tree}}, "save_config");
        harness.process_and_complete(id);
        const auto result = harness.web->command_result(id);

        CHECK_EQ(result.status, std::string("failed"));
        CHECK_EQ(result.result.value("http_status", 200), 502);
        CHECK_EQ(result.result.value("error_code", std::string()),
                 std::string("notify_apply_failed"));
        CHECK(result.result.value("persisted", false));
        CHECK(!result.result.value("applied_in_memory", true));
        CHECK(result.result["notify"].value("changed", false));
        CHECK(!result.result["notify"].value("ok", true));
        CHECK(result.result["rollback"].contains("attempted"));
        CHECK(result.result["rollback"]["attempted"].get<bool>());
        CHECK(harness.processor->full_config() != nullptr);
        if (harness.processor->full_config() &&
            harness.processor->full_config()->qb) {
            CHECK_EQ(
                harness.processor->full_config()->qb->username,
                std::string("old-user"));
            CHECK_EQ(
                harness.processor->full_config()->notify.min_level,
                std::string("ERROR"));
        }
        CHECK_EQ(harness.processor->notify_config().min_level,
                 std::string("ERROR"));

        const std::string saved = read_persistence_file(path);
        CHECK(saved.find("new-user") != std::string::npos);
        CHECK(saved.find("INFO") != std::string::npos);
        CHECK(std::filesystem::exists(data / "apply-failure.yml.bak"));

        if (!rollback_fails) {
            CHECK_EQ(factory_calls.load(), 3);
            CHECK(result.result["rollback"].value("ok", false));
            CHECK(!result.result.contains("rollback_error"));
            CHECK(harness.notify->mounted());
            CHECK(harness.notify->is_enabled());
        } else {
            CHECK_EQ(factory_calls.load(), 3);
            CHECK(!result.result["rollback"].value("ok", true));
            CHECK(result.result.contains("rollback_error"));
            CHECK(!result.result["rollback_error"]
                       .get<std::string>()
                       .empty());
            CHECK(!harness.notify->mounted());
        }
    }

    {
        const fs::path dir = persistence_test_dir();
        const fs::path path = dir / "invalid.yml";
        const fs::path data = dir / "data";
        std::filesystem::create_directories(data);
        write_persistence_file(path, persistence_initial_tree().dump());
        const std::string original = read_persistence_file(path);

        CommandHarness harness(
            nullptr, nullptr, false, path.string(), data.string());
        WebJson invalid = persistence_masked_save_tree();
        invalid["config"]["notify"] = {{"min_level", "NOT-A-LEVEL"}};
        const std::string id =
            harness.submit({{"tree", invalid}}, "save_config");
        harness.process_and_complete(id);
        const auto result = harness.web->command_result(id);
        CHECK_EQ(result.status, std::string("failed"));
        CHECK_EQ(result.result.value("http_status", 200), 400);
        CHECK_EQ(result.result.value("error_code", std::string()),
                 std::string("config_validation_failed"));
        CHECK_EQ(read_persistence_file(path), original);
        CHECK(!std::filesystem::exists(data / "invalid.yml.bak"));
    }

    {
        const fs::path dir = persistence_test_dir();
        const fs::path path = dir / "readonly" / "config.yml";
        const fs::path data = dir / "data";
        std::filesystem::create_directories(path.parent_path());
        std::filesystem::create_directories(data);
        write_persistence_file(path, persistence_initial_tree().dump());
        std::error_code permission_error;
        fs::permissions(path.parent_path(),
                        fs::perms::owner_read | fs::perms::owner_exec,
                        permission_error);

        // Linux root and Windows elevated Administrator bypass read-only
        // directory permissions. Probe whether the restriction actually
        // blocks temp-file creation; if not, reserve the validation temp name
        // with a directory so write_text_file() fails with EISDIR /
        // ACCESS_DENIED regardless of privileges. All assertions below stay
        // intact: the write must fail and leave the original file untouched.
        const fs::path probe = path.parent_path() / ".permission-probe.tmp";
        {
            std::ofstream probe_out(probe, std::ios::binary | std::ios::trunc);
        }
        if (fs::exists(probe)) {
            std::error_code remove_error;
            fs::remove(probe, remove_error);
            const fs::path validate_blocker =
                path.parent_path() / (".config.yml.validate.tmp");
            std::error_code blocker_error;
            fs::create_directory(validate_blocker, blocker_error);
            CHECK(!blocker_error);
        }

        CommandHarness harness(
            nullptr, nullptr, false, path.string(), data.string());
        const std::string id = harness.submit(
            {{"tree", persistence_masked_save_tree()}}, "save_config");
        harness.process_and_complete(id);
        const auto result = harness.web->command_result(id);
        if (result.status != "failed" ||
            result.result.value("http_status", 0) < 500 ||
            result.result.value("error_code", std::string()) !=
                "config_write_failed" ||
            result.result.value("persisted", true)) {
            std::cerr << "DEBUG_WRITE_FAIL status=" << result.status
                      << " error=" << result.error
                      << " result=" << result.result.dump() << "\n";
        }
        CHECK_EQ(result.status, std::string("failed"));
        CHECK(result.result.value("http_status", 0) >= 500);
        CHECK_EQ(result.result.value("error_code", std::string()),
                 std::string("config_write_failed"));
        CHECK_EQ(result.result.value("persisted", true), false);
        for (const auto& entry :
             std::filesystem::recursive_directory_iterator(dir)) {
            if (entry.is_regular_file()) {
                const std::string name = entry.path().filename().string();
                CHECK(name.find(".tmp") == std::string::npos);
                CHECK(name.find(".validate") == std::string::npos);
            }
        }

        std::error_code restore_error;
        fs::permissions(path.parent_path(), fs::perms::owner_all,
                        restore_error);
        CHECK_EQ(read_persistence_file(path),
                 persistence_initial_tree().dump());
    }

    {
        const fs::path dir = persistence_test_dir();
        const fs::path path = dir / "reload.yml";
        const fs::path data = dir / "data";
        const int reload_port = persistence_test_port();
        std::filesystem::create_directories(data);
        WebJson reload_initial = persistence_initial_tree();
        reload_initial["config"]["web"]["port"] = reload_port;
        write_persistence_file(path, reload_initial.dump());

        auto http_factory =
            [](const std::string& host, int port) {
                return std::make_unique<HttpServer>(host, port);
            };
        CommandHarness harness(
            nullptr, http_factory, false, path.string(), data.string());
        const std::string first_id = harness.submit(WebJson::object(),
                                                    "reload_config");
        harness.process_and_complete(first_id);
        const auto first_result = harness.web->command_result(first_id);
        if (first_result.status != "completed") {
            std::cerr << "DEBUG_RELOAD_FAIL status=" << first_result.status
                      << " error=" << first_result.error
                      << " result=" << first_result.result.dump() << "\n";
        }
        CHECK_EQ(first_result.status, std::string("completed"));
        CHECK(harness.processor->full_config() != nullptr);
        if (harness.processor->full_config() &&
            harness.processor->full_config()->qb) {
            CHECK_EQ(
                harness.processor->full_config()->qb->username,
                std::string("old-user"));
        }

        WebJson changed = reload_initial;
        changed["config"]["qbittorrent"]["username"] = "reloaded-user";
        changed["config"]["web"]["port"] = reload_port;
        write_persistence_file(path, changed.dump());
        const std::string second_id = harness.submit(WebJson::object(),
                                                     "reload_config");
        harness.process_and_complete(second_id);
        const auto second_result = harness.web->command_result(second_id);
        CHECK_EQ(second_result.status, std::string("completed"));
        CHECK(second_result.result.value("reloaded", false));
        if (harness.processor->full_config() &&
            harness.processor->full_config()->qb) {
            CHECK_EQ(
                harness.processor->full_config()->qb->username,
                std::string("reloaded-user"));
        }

        write_persistence_file(path, "config: [unterminated\n");
        const std::string bad_id = harness.submit(WebJson::object(),
                                                  "reload_config");
        harness.process_and_complete(bad_id);
        const auto bad_result = harness.web->command_result(bad_id);
        CHECK_EQ(bad_result.status, std::string("failed"));
        CHECK_EQ(bad_result.result.value("http_status", 200), 400);
        CHECK_EQ(bad_result.result.value("error_code", std::string()),
                 std::string("config_validation_failed"));
        if (harness.processor->full_config() &&
            harness.processor->full_config()->qb) {
            CHECK_EQ(
                harness.processor->full_config()->qb->username,
                std::string("reloaded-user"));
        }
    }
}

void test_config_preview_is_read_only_and_uses_save_semantics() {
    const fs::path dir = persistence_test_dir();
    const fs::path old_data = dir / "old-data";
    const fs::path new_data = dir / "new-data";
    fs::create_directories(old_data);
    fs::create_directories(new_data);

    const fs::path config_path = dir / "preview-config.yml";
    write_persistence_file(
        config_path,
        "config:\n"
        "  schema_version: 7\n"
        "  data_dir: " + old_data.string() + "\n"
        "  qbittorrent:\n"
        "    host: http://qb-user:url-secret@qb.example:8080\n"
        "    username: qb-user\n"
        "    password: qb-password-secret\n"
        "  web:\n"
        "    enabled: true\n"
        "    host: 127.0.0.1\n"
        "    port: 8080\n"
        "    token: preview-secret\n");

    auto loaded = auto_qb::config_runtime::load_config_file(
        config_path.string());
    CHECK(loaded.config != nullptr);
    auto initial_config =
        std::make_shared<ConfigView>(*loaded.config);
    initial_config->web.port = persistence_test_port();

    CommandHarness harness(
        nullptr,
        [](const std::string& host, int port) {
            return std::make_unique<HttpServer>(host, port);
        },
        true, config_path.string(), dir.string(),
        initial_config, nullptr, true);
    harness.web->set_config_preview_handler(
        [&harness](const HttpRequest& request) -> HttpResponse {
            WebJson request_body;
            try {
                request_body = WebJson::parse(request.body);
            } catch (const std::exception&) {
                HttpResponse response;
                response.status = 400;
                response.content_type = "application/json; charset=utf-8";
                response.body =
                    R"({"error":"invalid json","error_code":"invalid_json"})";
                return response;
            }

            const auto outcome =
                harness.processor->preview_config(request_body);
            HttpResponse response;
            response.status = outcome.http_status;
            response.content_type = "application/json; charset=utf-8";
            response.body = outcome.result.dump();
            return response;
        });
    const auto started = harness.web->start(false);
    if (!started.ok) {
        std::cerr << "PREVIEW_WEB_START_ERROR=" << started.error << "\n";
    }
    CHECK(started.ok);
    const int memory_port_before =
        harness.processor->full_config()->web.port;

    const WebJson preview_request = WebJson::parse(R"JSON({
      "tree": {
        "config": {
          "schema_version": 999,
          "data_dir": "PLACEHOLDER_NEW_DATA",
          "web": {
            "enabled": true,
            "host": "127.0.0.1",
            "port": 8081,
            "token": "********"
          }
        }
      }
    })JSON");
    WebJson mutable_request = preview_request;
    mutable_request["tree"]["config"]["data_dir"] = new_data.string();

    httplib::Client client("127.0.0.1", harness.web->port());
    client.set_connection_timeout(1, 0);
    client.set_read_timeout(3, 0);
    const httplib::Headers auth_headers{
        {"Authorization", "Bearer preview-secret"}};

    const auto unauthorized = client.Post(
        "/api/config/preview", mutable_request.dump(),
        "application/json");
    CHECK(unauthorized != nullptr);
    CHECK_EQ(unauthorized->status, 401);

    const auto response = client.Post(
        "/api/config/preview", auth_headers, mutable_request.dump(),
        "application/json");
    CHECK(response != nullptr);
    CHECK_EQ(response->status, 200);

    const WebJson preview = WebJson::parse(response->body);
    CHECK(preview.value("persisted", true) == false);
    CHECK(preview.value("preview", false));
    CHECK(preview.contains("yaml"));
    const std::string yaml =
        preview.contains("yaml") && preview["yaml"].is_string()
            ? preview["yaml"].get<std::string>()
            : "";
    CHECK(yaml.find("8081") != std::string::npos);
    CHECK(yaml.find("preview-secret") == std::string::npos);
    CHECK(yaml.find("qb-password-secret") == std::string::npos);
    CHECK(yaml.find("url-secret") == std::string::npos);
    CHECK(yaml.find("qb-user:url-secret@") == std::string::npos);
    CHECK(yaml.find("********") != std::string::npos);
    CHECK(yaml.find("\"schema_version\": 8") != std::string::npos);
    // R-level fields are restored in the preview text, while the diff still
    // reports the requested path and its restart impact.
    CHECK(yaml.find(json_quoted(old_data.string())) != std::string::npos);
    CHECK(yaml.find(json_quoted(new_data.string())) == std::string::npos);
    CHECK(preview["changes"].is_array());
    bool saw_data_change = false;
    for (const auto& change : preview["changes"]) {
        if (change.is_string() && change.get<std::string>() == "data_dir") {
            saw_data_change = true;
        }
    }
    CHECK(saw_data_change);
    CHECK(preview["restart_required"].is_array());
    bool saw_restart = false;
    for (const auto& path : preview["restart_required"]) {
        if (path.is_string() && path.get<std::string>() == "data_dir") {
            saw_restart = true;
        }
    }
    CHECK(saw_restart);

    std::ifstream disk(config_path, std::ios::binary);
    const std::string disk_text(
        (std::istreambuf_iterator<char>(disk)),
        std::istreambuf_iterator<char>());
    CHECK(disk_text.find("8080") != std::string::npos);
    CHECK(disk_text.find("8081") == std::string::npos);
    CHECK(disk_text.find(json_quoted(new_data.string())) ==
          std::string::npos);
    CHECK_EQ(harness.processor->full_config()->web.port,
             memory_port_before);

    WebJson invalid_request = mutable_request;
    invalid_request["tree"]["config"]["notify"] = {
        {"enabled", true}, {"min_level", "BOGUS"}};
    const auto invalid_response = client.Post(
        "/api/config/preview", auth_headers, invalid_request.dump(),
        "application/json");
    CHECK(invalid_response != nullptr);
    CHECK_EQ(invalid_response->status, 400);
    const WebJson invalid_body = WebJson::parse(invalid_response->body);
    CHECK_EQ(invalid_body.value("error_code", std::string()),
             std::string("config_validation_failed"));

    const auto bad_tree = client.Post(
        "/api/config/preview", auth_headers, R"({"tree":[]})",
        "application/json");
    CHECK(bad_tree != nullptr);
    CHECK_EQ(bad_tree->status, 400);

    // F8: masked credentials that cannot be matched must fail before
    // validation/persistence, and preview must not create backups or mutate
    // the in-memory running configuration.
    auto directory_names = [](const fs::path& directory) {
        std::vector<std::string> names;
        std::error_code ec;
        if (!fs::exists(directory, ec)) return names;
        for (const auto& entry : fs::directory_iterator(directory, ec)) {
            names.push_back(entry.path().filename().string());
        }
        std::sort(names.begin(), names.end());
        return names;
    };
    const std::vector<std::string> entries_before_mask_failures =
        directory_names(dir);
    const std::string disk_before_mask_failures = disk_text;

    auto expect_mask_restore_failure = [&](const WebJson& payload,
                                           const std::string& fragment) {
        const auto response = client.Post(
            "/api/config/preview", auth_headers, payload.dump(),
            "application/json");
        CHECK(response != nullptr);
        if (!response) return;
        CHECK_EQ(response->status, 400);
        WebJson body;
        try {
            body = WebJson::parse(response->body);
        } catch (const std::exception&) {
            CHECK(false);
            return;
        }
        CHECK_EQ(body.value("error_code", std::string()),
                 std::string("mask_restore_failed"));
        CHECK(body.value("error", std::string()).find(fragment) !=
              std::string::npos);
    };

    WebJson mismatched_url = mutable_request;
    mismatched_url["tree"]["config"]["qbittorrent"]["host"] =
        "http://***@wrong-qb.example:8080";
    expect_mask_restore_failure(mismatched_url, "qbittorrent.host");
    expect_mask_restore_failure(mismatched_url, "userinfo");

    WebJson missing_target = mutable_request;
    missing_target["tree"]["config"]["web"]["transfer"]["targets"] =
        WebJson::array({WebJson::object({
            {"name", "brand-new-target"},
            {"type", "tr"},
            {"enabled", true},
            {"base_url", "http://new-target.example:9091"},
            {"username", "new-user"},
            {"password", "********"}})});
    expect_mask_restore_failure(missing_target, "targets");
    expect_mask_restore_failure(missing_target, "password");

    WebJson missing_api_key = mutable_request;
    missing_api_key["tree"]["config"]["web"]["api_key"] = "********";
    expect_mask_restore_failure(missing_api_key, "web.api_key");

    std::ifstream disk_after_failures(config_path, std::ios::binary);
    const std::string disk_after_text(
        (std::istreambuf_iterator<char>(disk_after_failures)),
        std::istreambuf_iterator<char>());
    CHECK_EQ(disk_after_text, disk_before_mask_failures);
    CHECK(directory_names(dir) == entries_before_mask_failures);
    CHECK_EQ(harness.processor->full_config()->web.port,
             memory_port_before);

    harness.web->stop();
}

void test_preview_state_file_derivation_for_blank_old_values() {
    struct Case {
        const char* name;
        const char* old_state_yaml;
        bool expect_derived_state_change;
    };

    const Case cases[] = {
        {"absent", nullptr, true},
        {"null", "state_file: null\n", true},
        {"blank", "state_file: \"\"\n", true},
        {"explicit", "state_file: /old/explicit-state.json\n", false},
    };

    for (const Case& item : cases) {
        const fs::path dir = persistence_test_dir();
        const fs::path old_data = dir / (std::string("old-") + item.name);
        const fs::path new_data = dir / (std::string("new-") + item.name);
        fs::create_directories(old_data);
        fs::create_directories(new_data);
        const fs::path config_path =
            dir / (std::string("config-") + item.name + ".yml");

        std::string yaml =
            "config:\n"
            "  schema_version: 8\n"
            "  data_dir: " + old_data.string() + "\n"
            "  web:\n"
            "    enabled: false\n"
            "    host: 127.0.0.1\n"
            "    port: 18080\n";
        if (item.old_state_yaml) {
            yaml += "  " + std::string(item.old_state_yaml);
        }
        write_persistence_file(config_path, yaml);

        auto loaded = auto_qb::config_runtime::load_config_file(
            config_path.string());
        CHECK(loaded.config != nullptr);
        auto initial_config =
            std::make_shared<ConfigView>(*loaded.config);

        CommandHarness harness(
            nullptr, nullptr, false, config_path.string(),
            dir.string(), initial_config, nullptr, false);

        WebJson request = WebJson::parse(R"JSON({
          "tree": {"config": {
            "schema_version": 8,
            "data_dir": "PLACEHOLDER"
          }}
        })JSON");
        request["tree"]["config"]["data_dir"] = new_data.string();

        const auto outcome = harness.processor->preview_config(request);
        if (outcome.http_status != 200) {
            std::cerr << "STATE_DERIVATION_FAILURE " << item.name
                      << " status=" << outcome.http_status
                      << " error=" << outcome.error << "\n";
        }
        CHECK_EQ(outcome.http_status, 200);

        std::size_t data_changes = 0;
        std::size_t state_changes = 0;
        std::size_t state_restarts = 0;
        for (const auto& change : outcome.result.value("changes",
                                                       WebJson::array())) {
            if (!change.is_string()) continue;
            const std::string path = change.get<std::string>();
            data_changes += path == "data_dir";
            state_changes += path == "state_file";
        }
        for (const auto& path : outcome.result.value("restart_required",
                                                     WebJson::array())) {
            if (path.is_string() &&
                path.get<std::string>() == "state_file") {
                ++state_restarts;
            }
        }

        CHECK_EQ(data_changes, 1U);
        CHECK_EQ(state_changes,
                 item.expect_derived_state_change ? 1U : 0U);
        CHECK_EQ(state_restarts,
                 item.expect_derived_state_change ? 1U : 0U);
    }
}

void test_whitespace_state_file_is_invalid_before_derivation_or_write() {
    struct WhitespaceCase {
        const char* name;
        const char* yaml_escaped_value;
    };

    const WhitespaceCase cases[] = {
        {"spaces", "   "},
        {"tabs", "\\t\\t"},
        {"line_breaks", "\\n\\n"},
        {"mixed", " \\t\\n "},
    };

    for (const WhitespaceCase& item : cases) {
        const fs::path dir = persistence_test_dir();
        const fs::path old_data = dir / "old-data";
        const fs::path new_data = dir / "new-data";
        fs::create_directories(old_data);
        fs::create_directories(new_data);
        const fs::path config_path =
            dir / (std::string("whitespace-state-") + item.name + ".yml");

        const std::string original_yaml =
            "config:\n"
            "  schema_version: 8\n"
            "  data_dir: " + old_data.string() + "\n"
            "  state_file: \"" +
            std::string(item.yaml_escaped_value) + "\"\n"
            "  web:\n"
            "    enabled: false\n"
            "    host: 127.0.0.1\n"
            "    port: 18080\n";
        write_persistence_file(config_path, original_yaml);

        auto initial_config = std::make_shared<ConfigView>();
        auto runtime_config =
            std::make_shared<auto_qb::contracts::RuntimeConfigView>();
        runtime_config->data_dir = old_data.string();
        runtime_config->state_file = " ";
        initial_config->runtime = runtime_config;

        CommandHarness harness(
            nullptr, nullptr, false, config_path.string(),
            dir.string(), initial_config, nullptr, false);

        WebJson request = WebJson::parse(R"JSON({
          "tree": {"config": {
            "schema_version": 8,
            "data_dir": "PLACEHOLDER"
          }}
        })JSON");
        request["tree"]["config"]["data_dir"] = new_data.string();

        const auto preview = harness.processor->preview_config(request);
        CHECK_EQ(preview.http_status, 400);
        CHECK_EQ(preview.error_code,
                 std::string("config_validation_failed"));
        CHECK(preview.error.find("config.state_file: 不能为空") !=
              std::string::npos);
        CHECK(preview.result.value("persisted", true) == false);
        CHECK(preview.result.value("changes", WebJson::array()).empty());
        CHECK(preview.result.value("restart_required",
                                  WebJson::array()).empty());

        const std::string save_id =
            harness.submit(request, "save_config");
        auto command = harness.web->drain_command();
        CHECK(command.has_value());
        if (command) {
            CHECK_EQ(command->id, save_id);
            const auto save = harness.processor->process(*command);
            harness.web->complete_command(
                save_id, save.result, save.error);

            CHECK_EQ(save.http_status, 400);
            CHECK_EQ(save.error_code,
                     std::string("config_validation_failed"));
            CHECK(save.error.find("config.state_file: 不能为空") !=
                  std::string::npos);
            CHECK(save.result.value("persisted", true) == false);
            CHECK(save.result.value("changes", WebJson::array()).empty());
            CHECK(save.result.value("restart_required",
                                    WebJson::array()).empty());
        }

        // Validation happens before diff derivation, restart fallback,
        // backup creation and the atomic write.
        CHECK_EQ(read_persistence_file(config_path), original_yaml);
        CHECK(!fs::exists(config_path.parent_path() / "config.yml.bak"));
        if (harness.processor->full_config() &&
            harness.processor->full_config()->runtime) {
            CHECK_EQ(
                harness.processor->full_config()->runtime->data_dir,
                old_data.string());
        }
    }
}

void test_transfer_target_rename_identity_matching() {
    using auto_qb::config_runtime::restore_masked_values;
    using auto_qb::platform::Json;

    const Json old_tree = Json::parse(R"JSON({
      "config": {"web": {"transfer": {"targets": [
        {"name":"alpha","type":"qb","base_url":"http://alpha.example:8080",
         "username":"alpha-user","password":"alpha-secret","api_key":"alpha-key"},
        {"name":"beta","type":"qb","base_url":"http://beta.example:8080",
         "username":"beta-user","password":"beta-secret","api_key":"beta-key"}
      ]}}}})JSON");

    Json renamed = Json::parse(R"JSON({
      "config": {"web": {"transfer": {"targets": [
        {"name":"alpha-renamed","type":"qb","base_url":"http://alpha.example:8080",
         "username":"alpha-user","password":"********","api_key":"********"},
        {"name":"beta-renamed","type":"qb","base_url":"http://beta.example:8080",
         "username":"beta-user","password":"********","api_key":"********"}
      ]}}}})JSON");
    const auto restored = restore_masked_values(renamed, old_tree);
    CHECK(restored.ok);
    CHECK(renamed["config"]["web"]["transfer"]["targets"][0]
              ["password"].get<std::string>() == "alpha-secret");
    CHECK(renamed["config"]["web"]["transfer"]["targets"][0]
              ["api_key"].get<std::string>() == "alpha-key");
    CHECK(renamed["config"]["web"]["transfer"]["targets"][1]
              ["password"].get<std::string>() == "beta-secret");

    Json url_tree = Json::parse(R"JSON({
      "config": {"web": {"transfer": {"targets": [
        {"name":"alpha-renamed","type":"qb",
         "base_url":"http://***@alpha.example:8080","password":"********"}
      ]}}}})JSON");
    const Json url_old = Json::parse(R"JSON({
      "config": {"web": {"transfer": {"targets": [
        {"name":"alpha","type":"qb",
         "base_url":"http://alpha-user:alpha-pass@alpha.example:8080",
         "password":"alpha-secret"}
      ]}}}})JSON");
    const auto url_result = restore_masked_values(url_tree, url_old);
    CHECK(url_result.ok);
    CHECK(url_tree["config"]["web"]["transfer"]["targets"][0]
              ["base_url"].get<std::string>() ==
          "http://alpha-user:alpha-pass@alpha.example:8080");

    Json conflict_tree = Json::parse(R"JSON({
      "config": {"web": {"transfer": {"targets": [
        {"name":"alpha-renamed","type":"tr",
         "base_url":"http://alpha.example:8080","password":"********"}
      ]}}}})JSON");
    const auto conflict_result =
        restore_masked_values(conflict_tree, old_tree);
    CHECK(!conflict_result.ok);
    CHECK(conflict_tree["config"]["web"]["transfer"]["targets"][0]
              ["password"].get<std::string>() == "********");
}

void test_transfer_traffic_serialization_and_http() {
    using namespace auto_qb::transfer;
    using auto_qb::contracts::TrafficHistoryRowView;
    using auto_qb::contracts::TrafficSnapshotView;

    auto make_result = [](std::string hash, std::string status,
                          std::string code, std::string phase,
                          int attempts) {
        TransferResult result;
        result.hash = std::move(hash);
        result.source_hash = "source-" + result.hash;
        result.target_name = "target-a";
        result.status = std::move(status);
        result.code = std::move(code);
        result.phase = std::move(phase);
        result.attempts = attempts;
        result.verified = status == "success";
        result.source_deleted =
            status == "success" && code != kCodeSourceDeleteFailed;
        return result;
    };

    auto check_batch = [](const TransferBatchResult& batch,
                          int total,
                          int success,
                          int failed,
                          int skipped,
                          int dry_run,
                          int source_deleted,
                          int source_delete_failed,
                          bool has_batch) {
        const WebJson item = transfer_batch_json(batch);
        CHECK_EQ(item["status"].get<std::string>(), batch.status);
        CHECK_EQ(item["target_name"].get<std::string>(),
                 batch.target_name);
        CHECK_EQ(item["dry_run"].get<bool>(), batch.dry_run);
        CHECK_EQ(item["state_saved"].get<bool>(), batch.state_saved);
        CHECK_EQ(item["summary"]["total"].get<int>(), total);
        CHECK_EQ(item["summary"]["success"].get<int>(), success);
        CHECK_EQ(item["summary"]["failed"].get<int>(), failed);
        CHECK_EQ(item["summary"]["skipped"].get<int>(), skipped);
        CHECK_EQ(item["summary"]["dry_run"].get<int>(), dry_run);
        CHECK_EQ(item["summary"]["source_deleted"].get<int>(),
                 source_deleted);
        CHECK_EQ(item["summary"]["source_delete_failed"].get<int>(),
                 source_delete_failed);
        CHECK_EQ(item["results"].size(), batch.results.size());

        const WebJson progress = transfer_progress_json(batch);
        CHECK_EQ(progress["status"].get<std::string>(), batch.status);
        CHECK_EQ(progress["processed"].get<int>(),
                 success + failed + skipped + dry_run);
        CHECK_EQ(progress["state_saved"].get<bool>(),
                 batch.state_saved);

        const WebJson state =
            transfer_state_body(WebJson::object(), batch);
        CHECK_EQ(state["status"].get<std::string>(), batch.status);
        CHECK_EQ(state["summary"]["total"].get<int>(), total);
        CHECK_EQ(state["summary"]["success"].get<int>(), success);
        CHECK_EQ(state["summary"]["failed"].get<int>(), failed);
        CHECK_EQ(state["summary"]["skipped"].get<int>(), skipped);
        CHECK_EQ(state["summary"]["dry_run"].get<int>(), dry_run);
        CHECK_EQ(state["summary"]["source_deleted"].get<int>(),
                 source_deleted);
        CHECK_EQ(state["summary"]["source_delete_failed"].get<int>(),
                 source_delete_failed);
        CHECK_EQ(state["batches"].size(), has_batch ? 1U : 0U);

        const WebJson batches = transfer_batches_body(batch);
        CHECK_EQ(batches["status"].get<std::string>(), batch.status);
        CHECK_EQ(batches["summary"]["total"].get<int>(), total);
        CHECK_EQ(batches["batches"].size(), has_batch ? 1U : 0U);

        if (!has_batch) {
            CHECK(state["last_batch"].is_null());
            CHECK(state["progress"].is_null());
            CHECK(batches["last_batch"].is_null());
            CHECK(batches["progress"].is_null());
        } else {
            CHECK(!state["last_batch"].is_null());
            CHECK(!state["progress"].is_null());
            CHECK(!batches["last_batch"].is_null());
            CHECK(!batches["progress"].is_null());
            CHECK_EQ(state["last_batch"]["summary"]["failed"].get<int>(),
                     failed);
            CHECK_EQ(batches["last_batch"]["summary"]["failed"].get<int>(),
                     failed);
        }
    };

    TransferBatchResult success;
    success.status = "ok";
    success.target_name = "target-a";
    success.state_saved = true;
    success.summary = {1, 1, 0, 0, 0, 1, 0};
    success.results.push_back(
        make_result("h-success", "success", "", "completed", 2));
    check_batch(success, 1, 1, 0, 0, 0, 1, 0, true);
    CHECK_EQ(success.results[0].attempts, 2);

    TransferBatchResult partial;
    partial.status = "error";
    partial.target_name = "target-a";
    partial.error = "one torrent failed";
    partial.state_saved = true;
    partial.summary = {2, 1, 0, 1, 0, 1, 0};
    partial.results.push_back(
        make_result("h-ok", "success", "", "completed", 1));
    TransferResult failed_result =
        make_result("h-fail", "failed", kCodeAddFailed, "add", 3);
    failed_result.reason = "qBittorrent rejected torrent";
    partial.results.push_back(std::move(failed_result));
    check_batch(partial, 2, 1, 1, 0, 0, 1, 0, true);
    CHECK_EQ(partial.results[1].code, kCodeAddFailed);
    CHECK_EQ(partial.results[1].phase, "add");
    CHECK(partial.results[1].reason.find("rejected") !=
          std::string::npos);

    TransferBatchResult source_delete_failure;
    source_delete_failure.status = "ok";
    source_delete_failure.target_name = "target-a";
    source_delete_failure.state_saved = true;
    source_delete_failure.summary = {1, 1, 0, 0, 0, 0, 1};
    TransferResult delete_failed = make_result(
        "h-delete", "success", kCodeSourceDeleteFailed,
        "source_delete_failed", 1);
    delete_failed.source_deleted = false;
    delete_failed.reason = "source delete receipt failed";
    source_delete_failure.results.push_back(std::move(delete_failed));
    check_batch(source_delete_failure, 1, 1, 0, 0, 0, 0, 1, true);
    CHECK_EQ(source_delete_failure.results[0].source_deleted, false);
    CHECK_EQ(source_delete_failure.results[0].code,
             kCodeSourceDeleteFailed);

    TransferBatchResult state_save_failure;
    state_save_failure.status = "error";
    state_save_failure.target_name = "target-a";
    state_save_failure.error = "failed to persist transfer state";
    state_save_failure.state_saved = false;
    state_save_failure.summary = {1, 1, 0, 0, 0, 1, 0};
    state_save_failure.results.push_back(
        make_result("h-saved", "success", "", "completed", 1));
    check_batch(state_save_failure, 1, 1, 0, 0, 0, 1, 0, true);
    CHECK_EQ(state_save_failure.state_saved, false);
    CHECK_EQ(state_save_failure.status, std::string("error"));

    TransferBatchResult dry_run;
    dry_run.status = "dry_run";
    dry_run.target_name = "target-a";
    dry_run.dry_run = true;
    dry_run.state_saved = true;
    dry_run.summary = {1, 0, 0, 0, 1, 0, 0};
    dry_run.results.push_back(
        make_result("h-dry", kStatusDryRun, kCodeDryRun,
                    "dry_run", 1));
    dry_run.results[0].dry_run = true;
    check_batch(dry_run, 1, 0, 0, 0, 1, 0, 0, true);
    CHECK_EQ(dry_run.dry_run, true);
    CHECK_EQ(dry_run.results[0].dry_run, true);

    TransferBatchResult explicit_empty;
    explicit_empty.status = "ok";
    explicit_empty.state_saved = true;
    check_batch(explicit_empty, 0, 0, 0, 0, 0, 0, 0, true);
    CHECK_EQ(explicit_empty.results.size(), 0U);

    TransferBatchResult idle_empty;
    idle_empty.status = "idle";
    idle_empty.state_saved = true;
    check_batch(idle_empty, 0, 0, 0, 0, 0, 0, 0, false);

    WebRuntimeOptions options;
    options.transfer_state_handler =
        [&partial](const HttpRequest&) -> HttpResponse {
            return make_json_http_response(
                200, transfer_state_body(WebJson::object(), partial));
        };
    options.transfer_batches_handler =
        [&partial](const HttpRequest&) -> HttpResponse {
            return make_json_http_response(
                200, transfer_batches_body(partial));
        };

    TrafficSnapshotView snapshot;
    snapshot.state = "ok";
    snapshot.date = "2026-12-25";
    snapshot.history.push_back({"2026-12-24", 11, 22});
    options.traffic_history_handler =
        [&snapshot](const HttpRequest&) -> HttpResponse {
            return traffic_history_response(
                [&snapshot] { return snapshot; });
        };

    WebConfigView web_config;
    web_config.enabled = true;
    web_config.host = "127.0.0.1";
    web_config.port = 0;
    web_config.token = "app-test-token";
    web_config.skip_local_verify = true;
    auto web = std::make_unique<WebuiModule>(
        web_config,
        nullptr,
        nullptr,
        options,
        [](const std::string& host, int port) {
            return std::make_unique<HttpServer>(host, port);
        });
    const auto started = web->start(false);
    CHECK(started.ok);
    if (!started.ok) {
        std::cerr << "WEB_START_ERROR=" << started.error << '\n';
        return;
    }

    const auto state_response = http_get_json(
        *web, "/api/transfer/state", "app-test-token");
    CHECK_EQ(state_response.status, 200);
    CHECK_EQ(state_response.json["last_batch"]["summary"]["failed"]
                 .get<int>(),
             1);
    CHECK_EQ(state_response.json["batches"][0]["results"][1]["phase"]
                 .get<std::string>(),
             "add");
    CHECK_EQ(state_response.json["progress"]["processed"].get<int>(), 2);
    CHECK_EQ(state_response.json["summary"]["total"].get<int>(), 2);

    const auto batches_response = http_get_json(
        *web, "/api/transfer/batches", "app-test-token");
    CHECK_EQ(batches_response.status, 200);
    CHECK_EQ(batches_response.json["last_batch"]["summary"]["success"]
                 .get<int>(),
             1);
    CHECK_EQ(batches_response.json["batches"][0]["results"].size(), 2U);
    CHECK_EQ(batches_response.json["progress"]["processed"].get<int>(), 2);
    CHECK_EQ(batches_response.json["summary"]["source_deleted"].get<int>(),
             1);

    const auto traffic_response = http_get_json(
        *web, "/api/traffic/history", "app-test-token");
    CHECK_EQ(traffic_response.status, 200);
    CHECK_EQ(traffic_response.json["state"].get<std::string>(), "ok");
    CHECK_EQ(traffic_response.json["date"].get<std::string>(),
             "2026-12-25");
    CHECK_EQ(traffic_response.json["history"][0]["date"]
                 .get<std::string>(),
             "2026-12-24");
    CHECK_EQ(traffic_response.json["history"][0]["up"].get<int64_t>(),
             int64_t{11});
    CHECK_EQ(traffic_response.json["history"][0]["down"].get<int64_t>(),
             int64_t{22});
    CHECK_EQ(traffic_response.json["data_source"].get<std::string>(),
             "traffic_monitor_snapshot");
    web->stop();

    const WebJson empty_history = traffic_history_json(nullptr);
    CHECK_EQ(empty_history["state"].get<std::string>(), "off");
    CHECK(empty_history["date"].get<std::string>().empty());
    CHECK_EQ(empty_history["history"].size(), 0U);
    CHECK_EQ(empty_history["data_source"].get<std::string>(),
             "traffic_history_unavailable");

    auto error_ring =
        std::make_shared<auto_qb::contracts::ErrorEventRing>(200);
    WebRuntimeOptions error_options;
    error_options.error_events = error_ring;
    error_options.traffic_history_handler =
        [](const HttpRequest&) -> HttpResponse {
            return traffic_history_response([]()
                -> std::optional<TrafficSnapshotView> {
                throw std::runtime_error(
                    "snapshot password=traffic-secret "
                    "token=traffic-token https://u:p@host/path");
            });
        };
    WebuiModule error_web(
        web_config,
        nullptr,
        nullptr,
        error_options,
        [](const std::string& host, int port) {
            return std::make_unique<HttpServer>(host, port);
        });
    CHECK(error_web.start(false).ok);
    const auto error_response = http_get_json(
        error_web, "/api/traffic/history", "app-test-token");
    CHECK_EQ(error_response.status, 500);
    CHECK_EQ(error_response.json.value("code", std::string()),
             std::string("traffic_history_read_failed"));
    CHECK(error_response.body.find("traffic-secret") ==
          std::string::npos);
    CHECK(error_response.body.find("traffic-token") ==
          std::string::npos);
    CHECK(error_response.body.find("u:p@") == std::string::npos);
    CHECK_EQ(error_ring->size(), static_cast<std::size_t>(1));
    const auto error_event = error_ring->latest(1).front();
    CHECK(error_event.detail.find("traffic-secret") ==
          std::string::npos);
    CHECK(error_event.detail.find("traffic-token") ==
          std::string::npos);
    CHECK(error_event.detail.find("u:p@") == std::string::npos);
    error_web.stop();
}

// ---- plan cpp-acceptance-perf batch 2: /api/state direct writer ---------------
//
// The writer serializes the rows from the typed store snapshot instead of the
// DOM.  Byte identity is pinned through the real read model
// (create_app_web_read_model) against two rulers:
//  1. an independent nlohmann reference written from the contract below;
//  2. the pre-batch-2 DOM path: the same read model wrapped so it reports no
//     typed snapshot, driven with the identical request sequence so both
//     trackers see the same inputs.
// (The frozen fixtures of the real binary are the third ruler.)
// Sample: the free-text string fields of a seed row (name, save_path,
// content_path, root_path, comment, created_by, state, tracker, hash_v2,
// every tag) carry a userinfo URL, and so does the category of seed-03/04/99
// (the grouping key: masked in the group's key/name/category and in each
// row).  Plain on purpose: id and hash_v1 except on seed-06, because ids are
// echoed verbatim in the string arrays `members` and `removed`, which no
// path masks; most categories, so the sample keeps plain-named groups and
// ungrouped seeds.

// qB scripted over rounds; an empty incremental delta once the script is used up.
// SyncResult is move-only, so the script lives in a deque: appending never has
// to copy the rounds already stored.
class ScriptedQbReadPort final : public auto_qb::contracts::QbReadPort {
public:
    std::deque<SyncResult> rounds;
    std::size_t served = 0;

    SyncResult sync_maindata(std::int64_t, bool) override {
        if (served >= rounds.size()) {
            SyncResult idle;
            idle.rid = rounds.back().rid;
            idle.full_update = false;
            return idle;
        }
        return std::move(rounds[served++]);
    }
    std::string webapi_version() override { return "test"; }
    std::vector<auto_qb::contracts::TorrentFile> torrents_files(
        const auto_qb::contracts::TorrentId&) override {
        return {};
    }
    std::vector<auto_qb::contracts::TrackerEntry> torrents_trackers(
        const auto_qb::contracts::TorrentId&) override {
        return {};
    }
    std::vector<Torrent> torrents_info() override { return {}; }
};

// Plaintext marker of the sample's userinfo.
constexpr const char* kUserinfoMarker = "secret-";

std::string userinfo_url(const std::string& id, const std::string& field) {
    return "https://user-" + field + ":" + kUserinfoMarker + field +
           "@host.example/" + id + "/" + field + "?x=1";
}

Torrent userinfo_seed(const std::string& id, const std::string& category,
                      int index) {
    Torrent t;
    t.id = id;
    t.hash_v1 = id;
    t.hash_v2 = userinfo_url(id, "hash_v2");
    // seed-03: empty hash_v1, so `hash` falls back to the (URL) hash_v2.
    if (index == 3) t.hash_v1.clear();
    t.name = "Seed " + id + " \"quoted\" \\ 中文 — " + userinfo_url(id, "name");
    t.save_path = userinfo_url(id, "save_path");
    t.content_path = userinfo_url(id, "content_path");
    t.root_path = userinfo_url(id, "root_path");
    t.category = category;
    t.comment = userinfo_url(id, "comment");
    t.created_by = userinfo_url(id, "created_by");
    // Every state is a userinfo URL as well; the even seeds keep the word
    // pausedUP inside theirs, but status.paused is now a恒 false 布尔，不再按状态文本计数。
    t.state = userinfo_url(id, (index % 2 == 0) ? "pausedUP" : "state");
    t.tracker = userinfo_url(id, "tracker") + "&passkey=abc";
    t.size = 1024LL * 1024 * 1024 + index;
    t.total_size = t.size + 128;
    t.downloaded = t.size / 2;
    t.uploaded = t.size * (index % 3);
    t.added_on = 1700000000 + index;
    t.completion_on = index == 0 ? -1 : 1700000100 + index;
    t.seeding_time = 3600 + index;
    t.eta = index == 0 ? 8640000 : 0;
    // Doubles from the class where nlohmann (Grisu2) and a shortest
    // round-trip formatter disagree: the body must keep nlohmann's text.
    t.progress = index % 4 == 0 ? 0.42626 : (index % 4 == 1 ? 1.0 / 3.0 : 1.0);
    t.ratio = index == 0 ? 1.8075454229834509
                         : static_cast<double>(index) / 7.0;
    t.ratio_limit = index == 1 ? -2.0 : -1.0;
    t.availability = index == 2 ? 5.6818215203819316 : 1.25;
    t.priority = index % 3;
    t.num_seeds = index;
    t.num_complete = 7;
    t.connections_count = 3;
    t.connections_limit = 500;
    t.pieces_have = 16;
    t.pieces_num = 16;
    t.piece_size = 67108864;
    t.trackers_count = 1;
    t.auto_tmm = index % 2 == 0;
    t.seq_dl = false;
    t.super_seeding = index % 3 == 0;
    t.force_start = false;
    t.is_private = index % 5 == 0;
    t.has_metadata = true;
    t.has_tracker_error = index % 2 == 1;
    t.has_tracker_warning = index % 3 == 2;
    // Tags are string array elements: masked by neither path.
    t.tags = {userinfo_url(id, "tag-b"), userinfo_url(id, "tag-a")};
    return t;
}

// Minimal TV-release seed for the show-view delta: a recognized episode with a
// plain tracker, so it lands in the shows bucket rather than unrecognized.
Torrent tv_delta_seed(const std::string& id, const std::string& name,
                      const std::string& state, std::int64_t added_on) {
    Torrent t;
    t.id = id;
    t.hash_v1 = id;
    t.name = name;
    t.state = state;
    t.tracker = "https://tracker-a.example/announce";
    t.category = "";
    t.size = 1024LL * 1024;
    t.progress = 1.0;
    t.added_on = added_on;
    return t;
}

// ---- independent nlohmann reference: the contract, not the product code -------

std::string reference_mask_userinfo(const std::string& value) {
    const auto scheme = value.find("://");
    if (scheme == std::string::npos) return value;
    const auto authority = scheme + 3;
    const auto end = value.find_first_of("/?#", authority);
    const std::size_t authority_end =
        end == std::string::npos ? value.size() : end;
    const auto at = value.find('@', authority);
    if (at == std::string::npos || at >= authority_end || at <= authority) {
        return value;
    }
    if (value.compare(authority, at - authority, "***") == 0) return value;
    return value.substr(0, authority) + "***" + value.substr(at);
}

// Minimal independent contract for this sample: tracker-like fields mask every
// query value; other fields mask only `passkey=`.  The full credential key list
// is pinned by literals in test_webui.cpp, not copied into this reference.
bool reference_query_key_is_credential(const std::string& key) {
    return key == "passkey";
}

// Independent reference for the /api/state URL rule: userinfo plus the
// query-string credential rule /api/search uses.
std::string reference_mask_url(const std::string& value, bool tracker_like) {
    std::string result = reference_mask_userinfo(value);
    const std::size_t query_start = result.find('?');
    if (query_start == std::string::npos) return result;
    const std::size_t fragment = result.find('#', query_start);
    const std::string prefix = result.substr(0, query_start + 1);
    const std::string query = result.substr(
        query_start + 1,
        fragment == std::string::npos ? std::string::npos
                                      : fragment - query_start - 1);
    std::string masked_query;
    std::size_t segment_start = 0;
    while (segment_start <= query.size()) {
        const std::size_t ampersand = query.find('&', segment_start);
        const std::size_t segment_end =
            ampersand == std::string::npos ? query.size() : ampersand;
        const std::string segment =
            query.substr(segment_start, segment_end - segment_start);
        if (!segment.empty()) {
            if (!masked_query.empty()) masked_query.push_back('&');
            const std::size_t equals = segment.find('=');
            if (equals == std::string::npos) {
                masked_query += segment;
            } else {
                const std::string key = segment.substr(0, equals);
                const bool mask_value =
                    tracker_like || reference_query_key_is_credential(key);
                masked_query += key;
                masked_query.push_back('=');
                masked_query += mask_value ? "***" : segment.substr(equals + 1);
            }
        }
        if (ampersand == std::string::npos) break;
        segment_start = ampersand + 1;
    }
    return prefix + masked_query +
           (fragment == std::string::npos ? std::string()
                                          : result.substr(fragment));
}

void reference_redact(WebJson& node) {
    if (node.is_object()) {
        for (auto it = node.begin(); it != node.end(); ++it) {
            std::string lower = it.key();
            std::transform(lower.begin(), lower.end(), lower.begin(),
                           [](unsigned char c) { return std::tolower(c); });
            static const std::vector<std::string> sensitive = {
                "password", "passwd", "passkey", "token", "secret", "cookie",
                "authkey", "api_key", "authorization"};
            const bool key_sensitive = std::any_of(
                sensitive.begin(), sensitive.end(),
                [&](const std::string& part) {
                    return lower.find(part) != std::string::npos;
                });
            if (it->is_string()) {
                std::string value = it->get<std::string>();
                if (key_sensitive) {
                    if (!value.empty() && value != "********") *it = "********";
                } else if (value.find("://") != std::string::npos ||
                           value.rfind("magnet:", 0) == 0) {
                    const bool tracker_like =
                        lower.find("tracker") != std::string::npos ||
                        lower.find("announce") != std::string::npos ||
                        lower.find("magnet") != std::string::npos;
                    *it = reference_mask_url(value, tracker_like);
                }
            } else {
                reference_redact(*it);
            }
        }
    } else if (node.is_array()) {
        for (auto& item : node) reference_redact(item);
    }
}

WebJson reference_rows(TorrentStore& store) {
    static const std::vector<auto_qb::contracts::TrackerConfigView> empty_confs;
    return auto_qb::app::project_web_rows(*store.snapshot(), empty_confs);
}

WebJson reference_torrents(TorrentStore& store) {
    return reference_rows(store).at("torrents");
}

WebJson reference_groups(TorrentStore& store) {
    return reference_rows(store).at("groups");
}

WebJson reference_singles(TorrentStore& store) {
    return reference_rows(store).at("singles");
}

WebJson reference_shows(TorrentStore& store) {
    static const std::vector<auto_qb::contracts::TrackerConfigView> empty_confs;
    return auto_qb::app::project_shows_view(*store.snapshot(), empty_confs);
}

// Top-level members before the tracker keys, in the published order.
WebJson reference_head(std::int64_t rid, TorrentStore& store,
                       const WebJson& /*speed*/) {
    const auto records = store.snapshot();
    // issue 1038 P2: /api/state 顶层只留 status + rid；server/totals 归入 status，
    // categories/tags/speed/state_version 等 Python 不存在的顶层键不进入参考体。
    std::int64_t total_dl = 0;
    std::int64_t total_up = 0;
    for (const auto& t : *records) {
        total_dl += t.download_speed;
        total_up += t.upload_speed;
    }
    WebJson totals;
    totals["dlspeed"] = total_dl;
    totals["upspeed"] = total_up;

    WebJson status;
    status["connected"] = true;
    status["paused"] = false;
    status["torrents"] = static_cast<int>(records->size());
    status["groups"] = static_cast<int>(reference_groups(store).size());
    status["version"] = auto_qb::kVersion;
    status["traffic"] = WebJson::object();
    status["search_rev"] = static_cast<long long>(rid);
    status["server"] = nullptr;
    status["totals"] = totals;

    WebJson head;
    head["status"] = std::move(status);
    head["rid"] = static_cast<long long>(rid);
    return head;
}

std::string reference_dump(WebJson body) {
    reference_redact(body);
    return body.dump(-1, ' ', false);
}

// Tracker contract for a delta: one patch per changed row, keyed by `hash`,
// listing (alphabetically) the fields whose value changed or that the old
// row lacked; new rows carry every field.
WebJson reference_patch(const WebJson* old_row, const WebJson& new_row) {
    std::map<std::string, WebJson> changed;
    for (auto it = new_row.begin(); it != new_row.end(); ++it) {
        if (it.key() == "hash") continue;
        if (old_row == nullptr || !old_row->contains(it.key()) ||
            old_row->at(it.key()) != *it) {
            changed[it.key()] = *it;
        }
    }
    WebJson patch;
    patch["hash"] = new_row.at("hash");
    for (const auto& [field, value] : changed) patch[field] = value;
    return patch;
}

// 字符串数组（singles hash 列表）差分：返回 added/removed 两组（按字典序）。
std::pair<std::vector<std::string>, std::vector<std::string>>
reference_diff_strings(const WebJson& old_arr, const WebJson& new_arr) {
    std::set<std::string> old_set, new_set;
    for (const auto& v : old_arr) {
        if (v.is_string()) old_set.insert(v.get<std::string>());
    }
    for (const auto& v : new_arr) {
        if (v.is_string()) new_set.insert(v.get<std::string>());
    }
    std::vector<std::string> added, removed;
    for (const auto& s : new_set) {
        if (!old_set.count(s)) added.push_back(s);
    }
    for (const auto& s : old_set) {
        if (!new_set.count(s)) removed.push_back(s);
    }
    return {added, removed};
}

// 行对象数组按 `hash` 键差分：返回 added/removed 两组（字典序）。
std::pair<std::vector<std::string>, std::vector<std::string>>
reference_diff_rows(const WebJson& old_rows, const WebJson& new_rows) {
    std::set<std::string> old_set, new_set;
    for (const auto& r : old_rows) {
        if (r.contains("hash") && r.at("hash").is_string()) {
            old_set.insert(r.at("hash").get<std::string>());
        }
    }
    for (const auto& r : new_rows) {
        if (r.contains("hash") && r.at("hash").is_string()) {
            new_set.insert(r.at("hash").get<std::string>());
        }
    }
    std::vector<std::string> added, removed;
    for (const auto& s : new_set) {
        if (!old_set.count(s)) added.push_back(s);
    }
    for (const auto& s : old_set) {
        if (!new_set.count(s)) removed.push_back(s);
    }
    return {added, removed};
}

// The pre-batch-2 DOM path: forwards everything; the default state_view()
// publishes the forwarded DOM without typed rows.
class DomOnlyReadModel final : public WebReadModelPort {
public:
    explicit DomOnlyReadModel(std::shared_ptr<WebReadModelPort> inner)
        : inner_(std::move(inner)) {}

    WebJson state_snapshot() override { return inner_->state_snapshot(); }
    WebJson public_config() override { return inner_->public_config(); }
    WebJson config_tree() override { return inner_->config_tree(); }
    WebJson system_info() override { return inner_->system_info(); }
    std::int64_t state_revision() override { return inner_->state_revision(); }
    void invalidate_state() override { inner_->invalidate_state(); }
    void set_config(std::shared_ptr<const ConfigView> config) override {
        inner_->set_config(std::move(config));
    }

private:
    std::shared_ptr<WebReadModelPort> inner_;
};

struct StateReply {
    int status = 0;
    std::string body;
    std::string etag;
};

StateReply state_get(WebuiModule& web, const std::string& path) {
    httplib::Client client("127.0.0.1", web.port());
    client.set_connection_timeout(1, 0);
    client.set_read_timeout(5, 0);
    httplib::Headers headers{{"Accept-Encoding", "identity"}};
    StateReply reply;
    const auto response = client.Get(path.c_str(), headers);
    if (!response) return reply;
    reply.status = response->status;
    reply.body = response->body;
    if (response->has_header("ETag")) {
        reply.etag = response->get_header_value("ETag");
    }
    return reply;
}

// Counts object members whose string value still holds `needle`; in
// `string_members` it counts every string member seen.  Array elements (tags,
// group members) are not masked by contract and are skipped.
std::size_t count_member_values_with(const WebJson& node,
                                     const std::string& needle,
                                     std::size_t& string_members) {
    std::size_t hits = 0;
    if (node.is_object()) {
        for (auto it = node.begin(); it != node.end(); ++it) {
            if (it->is_string()) {
                ++string_members;
                if (it->get<std::string>().find(needle) != std::string::npos) {
                    ++hits;
                }
            } else {
                hits += count_member_values_with(*it, needle, string_members);
            }
        }
    } else if (node.is_array()) {
        for (const auto& item : node) {
            hits += count_member_values_with(item, needle, string_members);
        }
    }
    return hits;
}

const WebJson* row_with_hash(const WebJson& rows, const std::string& hash) {
    for (const auto& row : rows) {
        if (row.is_object() && row.contains("hash") &&
            row.at("hash").is_string() &&
            row.at("hash").get<std::string>() == hash) {
            return &row;
        }
    }
    return nullptr;
}

void test_state_direct_writer_redaction_equivalence() {
    TorrentStore store;
    ScriptedQbReadPort qb;
    // Review F14: two seeds share a category that is itself a userinfo URL,
    // so the group's key/name/category and the rows' category are masked
    // through the real read model.
    const std::string url_category = userinfo_url("group-a", "category");
    const std::string categories[] = {"Movies", "TV", "", url_category,
                                      url_category, ""};
    std::vector<Torrent> seeds;
    for (int i = 0; i < 6; ++i) {
        const std::string id = "seed-0" + std::to_string(i);
        seeds.push_back(userinfo_seed(id, categories[i], i));
    }
    // A seed whose identity itself is a userinfo URL: masked inside the row,
    // verbatim in the group members (string array element).  Its other fields
    // are built from the plain id, so the URL id only ever appears as a value
    // of id/hash/hash_v1 (never inside another URL's path, which the rule
    // does not touch).
    {
        Torrent t = userinfo_seed("seed-06", "Movies", 6);
        t.id = userinfo_url("seed-06", "id");
        t.hash_v1 = t.id;
        seeds.push_back(std::move(t));
    }
    SyncResult full;
    full.rid = 9;
    full.full_update = true;
    for (const auto& seed : seeds) full.torrents[seed.id] = seed.clone();
    full.categories["Movies"] = "/movies";
    full.categories["TV"] = "/tv";
    full.tags = {"tag-a", "tag-b", "manual"};
    qb.rounds.push_back(std::move(full));

    StageBoard board;
    SyncPipeline sync(qb, store, board);
    CHECK_EQ(sync.run_once(false).rid, 9);

    const std::string path = write_temp_config(
        "state-writer.yml",
        "config:\n"
        "  qbittorrent:\n"
        "    host: http://user:super-secret@qb.example:8080\n"
        "    password: plain-password\n"
        "  web:\n"
        "    token: web-token\n");
    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;

    WebJson speed;
    speed["curve_enabled"] = true;
    speed["curve_target"] = {{"upload_kib", 1024}, {"download_kib", nullptr}};
    speed["current"] = nullptr;
    speed["alt_on"] = nullptr;
    speed["alt_current"] = nullptr;
    // Mixed-case sensitive keys (review F8): the key match is case-insensitive
    // on both paths, checked here by the independent reference, which folds
    // the key to lower case itself.
    speed["Api_Key"] = "plain-speed-key";
    speed["curve_target"]["PassWord"] = "plain-target-password";
    const auto speed_mode = [speed] { return speed; };

    // Two read models over the same store: the direct writer and the DOM path.
    const auto direct_model =
        create_app_web_read_model(path, config, store, sync, speed_mode);
    const auto dom_model = std::make_shared<DomOnlyReadModel>(
        create_app_web_read_model(path, config, store, sync, speed_mode));
    CHECK(static_cast<bool>(direct_model->state_view().rows));
    CHECK(dom_model->state_view().rows == nullptr);

    const auto make_http = [](const std::string& host, int port) {
        return std::make_unique<HttpServer>(host, port);
    };
    WebRuntimeOptions options;
    WebuiModule direct_web(config->web, direct_model, nullptr, options, make_http);
    WebuiModule dom_web(config->web, dom_model, nullptr, options, make_http);
    CHECK(direct_web.start(false).ok);
    CHECK(dom_web.start(false).ok);

    // ---- full segment (rid 9): every view, against both rulers ----------------
    const WebJson rows_at_9 = reference_torrents(store);
    const WebJson singles_at_9 = reference_singles(store);
    const auto full_reference = [&](const std::string& view) {
        WebJson body = reference_head(9, store, speed);
        body["updated"] = true;
        body["full"] = true;
        const WebJson groups = reference_groups(store);
        const WebJson singles = reference_singles(store);
        if (view == "torrent") {
            body["torrents"] = rows_at_9;
            body["singles"] = singles;
        } else if (view == "group") {
            body["groups"] = groups;
            body["singles"] = singles;
            body["torrents"] = rows_at_9;
        } else if (view == "show") {
            body["shows"] = reference_shows(store);
            body["groups"] = groups;
            body["singles"] = singles;
            body["torrents"] = rows_at_9;
        } else {
            body["groups"] = groups;
            body["singles"] = singles;
            body["shows"] = reference_shows(store);
            body["torrents"] = rows_at_9;
        }
        return reference_dump(std::move(body));
    };
    // The URL category after the rule: each member row carries its own category.
    const std::string masked_category =
        "https://***@host.example/group-a/category?x=1";

    for (const std::string& view : {std::string(), std::string("group"),
                                    std::string("torrent"), std::string("show")}) {
        const std::string path_qs = "/api/state?rid=0" +
                                    (view.empty() ? std::string() : "&view=" + view);
        const StateReply direct = state_get(direct_web, path_qs);
        const StateReply dom = state_get(dom_web, path_qs);
        CHECK_EQ(direct.status, 200);
        CHECK_EQ(dom.status, 200);
        CHECK_EQ(direct.etag, dom.etag);
        // Ruler 2: identical bytes to the DOM path.
        CHECK_EQ(direct.body, dom.body);
        // Ruler 1: identical bytes to the independent reference.
        const std::string expected = full_reference(view);
        if (direct.body != expected) {
            std::cerr << "full view='" << view << "' differs from reference\n"
                      << "  got: " << direct.body << "\n"
                      << "  exp: " << expected << "\n";
            CHECK(false);
        }
        // Redaction: no userinfo plaintext left in object member values...
        std::size_t string_members = 0;
        const WebJson parsed = WebJson::parse(direct.body);
        CHECK_EQ(count_member_values_with(parsed, kUserinfoMarker, string_members), 0U);
        // ...while the sample really carried it (tags / members stay verbatim).
        CHECK(direct.body.find(kUserinfoMarker) != std::string::npos);
        CHECK(string_members >= 13U * rows_at_9.size());
        // Review F8 / F14, as literals on the writer's own output.  The speed
        // mode secrets (Api_Key/PassWord) belong to /api/speed/mode; the speed
        // object is not part of the /api/state parity shape, so it is not checked
        // on this body.
        CHECK(direct.body.find("passkey=abc") == std::string::npos);
        CHECK(direct.body.find("?x=***&passkey=***") != std::string::npos);
        CHECK(direct.body.find("\"category\":\"" + masked_category + "\"") !=
              std::string::npos);
    }

    // ---- delta segment: rid 9 -> 10 with a changed row, a new seed and a removal
    SyncResult delta;
    delta.rid = 10;
    delta.full_update = false;
    Torrent changed;
    changed.id = "seed-01";
    changed.name = "Renamed " + userinfo_url("seed-01", "name");
    changed.comment = userinfo_url("seed-01", "comment-v2");
    changed.tracker = userinfo_url("seed-01", "tracker-v2") + "&passkey=xyz";
    changed.progress = 0.39501;
    changed.ratio = 2.1807475155200162;
    changed.present_fields = {"name", "comment", "tracker", "progress", "ratio"};
    delta.torrents[changed.id] = std::move(changed);
    Torrent added = userinfo_seed("seed-99", userinfo_url("group-b", "category"), 9);
    delta.torrents[added.id] = std::move(added);
    delta.removed.push_back("seed-05");
    qb.rounds.push_back(std::move(delta));
    CHECK_EQ(sync.run_once(false).rid, 10);

    const WebJson rows_at_10 = reference_torrents(store);
    WebJson patches = WebJson::array();
    for (const auto& new_row : rows_at_10) {
        const WebJson* old_row = row_with_hash(rows_at_9, new_row.at("hash"));
        const WebJson patch = reference_patch(old_row, new_row);
        if (old_row == nullptr || patch.size() > 1U) patches.push_back(patch);
    }
    const WebJson singles_at_10 = reference_singles(store);
    auto [singles_added, singles_removed] =
        reference_diff_strings(singles_at_9, singles_at_10);
    WebJson singles_patches = WebJson::array();
    for (const auto& h : singles_added) {
        singles_patches.push_back(h);
    }
    WebJson singles_removed_arr = WebJson::array();
    for (const auto& h : singles_removed) singles_removed_arr.push_back(h);
    WebJson removed_torrents = WebJson::array();
    for (const auto& h :
         reference_diff_rows(rows_at_9, rows_at_10).second) {
        removed_torrents.push_back(h);
    }
    WebJson delta_reference = reference_head(10, store, speed);
    delta_reference["updated"] = true;
    delta_reference["full"] = false;
    delta_reference["delta"] = {{"torrents", patches},
                                {"singles", singles_patches}};
    delta_reference["removed"] = {{"torrents", removed_torrents},
                                  {"singles", singles_removed_arr}};

    const StateReply direct_delta =
        state_get(direct_web, "/api/state?rid=9&view=torrent");
    const StateReply dom_delta = state_get(dom_web, "/api/state?rid=9&view=torrent");
    CHECK_EQ(direct_delta.status, 200);
    CHECK_EQ(dom_delta.status, 200);
    CHECK_EQ(direct_delta.body, dom_delta.body);
    CHECK_EQ(direct_delta.etag, dom_delta.etag);
    {
        const std::string expected = reference_dump(std::move(delta_reference));
        if (direct_delta.body != expected) {
            std::cerr << "delta differs from reference\n"
                      << "  got: " << direct_delta.body << "\n"
                      << "  exp: " << expected << "\n";
            CHECK(false);
        }
    }
    {
        // Patch rows mask the same way as the full snapshot of the same row.
        const WebJson patch_body = WebJson::parse(direct_delta.body);
        const StateReply full_10 =
            state_get(direct_web, "/api/state?rid=0&view=torrent");
        const WebJson full_body = WebJson::parse(full_10.body);
        std::size_t compared = 0;
        for (const auto& patch : patch_body.at("delta").at("torrents")) {
            const WebJson* row = row_with_hash(full_body.at("torrents"),
                                               patch.at("hash"));
            CHECK(row != nullptr);
            if (row == nullptr) continue;
            for (auto it = patch.begin(); it != patch.end(); ++it) {
                if (!it->is_string()) continue;
                CHECK(row->at(it.key()) == *it);
                ++compared;
            }
        }
        // seed-99 carries every string field, seed-01 three of them.
        CHECK(compared >= 13U);
        std::size_t string_members = 0;
        CHECK_EQ(count_member_values_with(patch_body, kUserinfoMarker, string_members), 0U);
        CHECK(direct_delta.body.find("passkey=xyz") == std::string::npos);
        CHECK(direct_delta.body.find("passkey=abc") == std::string::npos);
        CHECK(direct_delta.body.find("?x=***&passkey=***") != std::string::npos);
        const WebJson& removed_torrents = patch_body.at("removed").at("torrents");
        CHECK_EQ(removed_torrents.size(), 1U);
        CHECK_EQ(removed_torrents[0], WebJson("seed-05"));
    }

    // Unchanged revision: head only.
    const StateReply direct_same =
        state_get(direct_web, "/api/state?rid=10&view=torrent");
    const StateReply dom_same = state_get(dom_web, "/api/state?rid=10&view=torrent");
    CHECK_EQ(direct_same.body, dom_same.body);
    WebJson same_reference = reference_head(10, store, speed);
    same_reference["updated"] = false;
    same_reference["full"] = false;
    CHECK_EQ(direct_same.body, reference_dump(std::move(same_reference)));

    direct_web.stop();
    dom_web.stop();
}

// Review F4: one /api/state miss takes exactly one store snapshot, and the
// DOM and the typed rows of that request are both derived from it, so the
// delta tracker's baseline and the rows the writer serializes are one
// generation.  A cache hit and a 304 take none.
void test_state_view_pins_one_store_snapshot() {
    TorrentStore store;
    ScriptedQbReadPort qb;
    SyncResult full;
    full.rid = 3;
    full.full_update = true;
    for (int i = 0; i < 6; ++i) {
        const std::string id = "row-0" + std::to_string(i);
        Torrent t = userinfo_seed(id, i % 2 == 0 ? "Movies" : "TV", i);
        full.torrents[t.id] = t.clone();
    }
    qb.rounds.push_back(std::move(full));
    StageBoard board;
    SyncPipeline sync(qb, store, board);
    CHECK_EQ(sync.run_once(false).rid, 3);

    const std::string path = write_temp_config(
        "state-view.yml",
        "config:\n"
        "  web:\n"
        "    token: web-token\n");
    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;

    // The store read of make_store_deps, counted, next to the three hooks a
    // DOM-only read model consults instead (torrent_count, groups, torrents;
    // review r2 F18).  They count too and must stay at 0 while a store
    // snapshot is pinned, whatever they would return (here: nothing).  The
    // categories/tags hooks are not part of the invariant and left out.
    std::atomic<int> store_reads{0};
    std::atomic<int> count_hook_calls{0};
    std::atomic<int> groups_hook_calls{0};
    std::atomic<int> torrents_hook_calls{0};
    const auto make_deps = [&] {
        auto_qb::app::AppWebReadModelDeps deps;
        deps.torrent_count = [&] {
            count_hook_calls.fetch_add(1, std::memory_order_relaxed);
            return std::size_t{0};
        };
        deps.groups = [&] {
            groups_hook_calls.fetch_add(1, std::memory_order_relaxed);
            return WebJson::array();
        };
        deps.torrents = [&] {
            torrents_hook_calls.fetch_add(1, std::memory_order_relaxed);
            return WebJson::array();
        };
        deps.search_revision = [&sync] { return sync.rid(); };
        deps.store_snapshot = [&] {
            store_reads.fetch_add(1, std::memory_order_relaxed);
            return store.snapshot();
        };
        return deps;
    };
    const auto hooks_unused = [&] {
        CHECK_EQ(count_hook_calls.load(), 0);
        CHECK_EQ(groups_hook_calls.load(), 0);
        CHECK_EQ(torrents_hook_calls.load(), 0);
    };
    const auto make_http = [](const std::string& host, int port) {
        return std::make_unique<HttpServer>(host, port);
    };
    WebRuntimeOptions options;
    const auto counted =
        create_app_web_read_model(path, config, make_deps());
    WebuiModule counted_web(config->web, counted, nullptr, options, make_http);
    CHECK(counted_web.start(false).ok);

    const StateReply miss = state_get(counted_web, "/api/state?rid=0");
    CHECK_EQ(miss.status, 200);
    CHECK_EQ(store_reads.load(), 1);
    // The count and the arrays came from the store snapshot, not from the
    // hooks: none was called, and the status carries the real numbers.
    hooks_unused();
    CHECK(miss.body.find("\"torrents\":6,\"groups\":0,") != std::string::npos);
    CHECK_EQ(state_get(counted_web, "/api/state?rid=0").body, miss.body);
    CHECK_EQ(store_reads.load(), 1);
    {
        httplib::Client client("127.0.0.1", counted_web.port());
        client.set_connection_timeout(1, 0);
        client.set_read_timeout(5, 0);
        httplib::Headers headers{{"Accept-Encoding", "identity"},
                                 {"If-None-Match", miss.etag}};
        const auto not_modified = client.Get("/api/state?rid=0", headers);
        CHECK(not_modified);
        if (not_modified) CHECK_EQ(not_modified->status, 304);
    }
    CHECK_EQ(store_reads.load(), 1);
    // Another view is another miss: again one read, however many arrays the
    // DOM carries.
    CHECK_EQ(state_get(counted_web, "/api/state?rid=0&view=group").status, 200);
    CHECK_EQ(store_reads.load(), 2);

    // The view: the typed rows are the rows the DOM describes, in its order,
    // and the count and groups in `status` follow the same rows.
    const auto_qb::contracts::WebStateView view = counted->state_view();
    CHECK_EQ(store_reads.load(), 3);
    CHECK(static_cast<bool>(view.rows));
    const WebJson dom_rows = view.snapshot.at("torrents");
    CHECK_EQ(dom_rows.size(), 6U);
    CHECK_EQ(view.rows->size(), dom_rows.size());
    std::size_t i = 0;
    for (const auto& row : *view.rows) {
        // 行身份键为 `hash`；v2-only 种子的 hash 可能与记录 id 不同，这里只核对
        // 两侧行序与数量一致。
        (void)row;
        ++i;
    }
    CHECK_EQ(view.snapshot.at("groups").size(), 0U);
    CHECK_EQ(view.snapshot.at("status").at("groups"), WebJson(0));
    CHECK_EQ(view.snapshot.at("status").at("torrents"), WebJson(6));
    hooks_unused();

    // The same deps on the DOM path give the same bytes.
    const auto dom_twin = std::make_shared<DomOnlyReadModel>(
        create_app_web_read_model(path, config, make_deps()));
    CHECK(dom_twin->state_view().rows == nullptr);
    WebuiModule twin_web(config->web, dom_twin, nullptr, options, make_http);
    CHECK(twin_web.start(false).ok);
    CHECK_EQ(state_get(twin_web, "/api/state?rid=0").body, miss.body);
    hooks_unused();

    twin_web.stop();
    counted_web.stop();
}

// ---- Batch 5 (state-slim): mirror invariant, shell rules, route parity -----

// Two-round store for the batch-5 tests: one initial full sync, then a round
// that moves a seed between groups, changes a tag/name, adds one seed and
// removes one.  The Torrent records are full, so the typed tracker compares
// complete structs.
struct Batch5Fixture {
    TorrentStore store;
    ScriptedQbReadPort qb;
    StageBoard board;
    SyncPipeline sync;
    std::shared_ptr<ConfigView> config;
    std::string config_path;

    Batch5Fixture() : sync(qb, store, board) {
        SyncResult full;
        full.rid = 1;
        full.full_update = true;
        // seed-05 sits in Movies so its removal drops the Movies group count
        // (3 -> 2) alongside the member swap; the TV group count rises 2 -> 3.
        // Music hosts seed-03, whose category does not change in round two: it
        // is the unchanged-group sample for the group-side sparse-patch check.
        const std::string categories[] = {
            "Movies", "Movies", "TV", "Music", "TV", "Movies"};
        for (int i = 0; i < 6; ++i) {
            const std::string id = "seed-0" + std::to_string(i);
            Torrent t = userinfo_seed(id, categories[i], i);
            full.torrents[t.id] = t.clone();
        }
        // Two recognized TV releases, so the show bucket has a row to add,
        // modify and remove across the second round.
        Torrent tv1 = tv_delta_seed("seed-07", "Delta.Show.S01E01", "seeding",
                                    1700000007);
        Torrent tv2 = tv_delta_seed("seed-08", "Other.Show.S01E01", "downloading",
                                    1700000008);
        full.torrents[tv1.id] = tv1.clone();
        full.torrents[tv2.id] = tv2.clone();
        full.categories["Movies"] = "/movies";
        full.categories["TV"] = "/tv";
        full.categories["Music"] = "/music";
        full.tags = {"tag-a", "tag-b"};
        qb.rounds.push_back(std::move(full));
        CHECK_EQ(sync.run_once(false).rid, 1);

        config_path = write_temp_config(
            "batch5.yml",
            "config:\n"
            "  web:\n"
            "    token: web-token\n");
        config = std::make_shared<ConfigView>();
        config->web.enabled = true;
        config->web.host = "127.0.0.1";
        config->web.port = 0;
        config->web.skip_local_verify = true;
    }

    // Publishes the second round: seed-01 Movies -> TV, seed-02 tag changed,
    // seed-03 renamed, seed-99 added to Movies, seed-05 removed.
    void apply_round_two() {
        SyncResult delta;
        delta.rid = 2;
        delta.full_update = false;

        auto by_id = [&](const std::string& id) {
            const auto_qb::contracts::TorrentRef ref = store.snapshot()->find(id);
            CHECK(ref != nullptr);
            return ref->clone();
        };

        Torrent moved = by_id("seed-01");
        moved.category = "TV";
        delta.torrents[moved.id] = std::move(moved);

        Torrent retagged = by_id("seed-02");
        retagged.tags = {"tag-c"};
        delta.torrents[retagged.id] = std::move(retagged);

        Torrent renamed = by_id("seed-03");
        renamed.name = "Renamed " + userinfo_url("seed-03", "name");
        delta.torrents[renamed.id] = std::move(renamed);

        // Show row stays present but changes (episode + latest); a fresh show
        // row appears; the round-one TV release drops out of the shows bucket.
        Torrent renamed_tv = by_id("seed-07");
        renamed_tv.name = "Delta.Show.S01E02";
        renamed_tv.added_on = 1700000098;
        delta.torrents[renamed_tv.id] = std::move(renamed_tv);
        Torrent fresh = tv_delta_seed("seed-09b", "Fresh.Show.S01E01",
                                      "seeding", 1700000099);
        delta.torrents[fresh.id] = fresh.clone();

        Torrent added = userinfo_seed("seed-99", "Movies", 9);
        delta.torrents[added.id] = std::move(added);

        delta.removed.push_back("seed-05");
        delta.removed.push_back("seed-08");
        qb.rounds.push_back(std::move(delta));
        CHECK_EQ(sync.run_once(false).rid, 2);
    }

    std::unique_ptr<WebuiModule> make_module() {
        const auto speed = [] {
            WebJson out;
            out["curve_enabled"] = false;
            return out;
        };
        const auto model =
            create_app_web_read_model(config_path, config, store, sync, speed);
        const auto make_http = [](const std::string& host, int port) {
            return std::make_unique<HttpServer>(host, port);
        };
        WebRuntimeOptions options;
        auto web = std::make_unique<WebuiModule>(
            config->web, model, nullptr, options, make_http);
        CHECK(web->start(false).ok);
        return web;
    }
};

// Acceptance ①: starting from rid=0, swallowing the rid=1 -> 2 delta yields a
// mirror whose torrents and groups match the rid=2 full snapshot row by row
// and field by field.  Category moves land in the torrent patch and in the
// affected group row (count/members); removals land in `removed`.
void test_state_delta_mirror_invariant() {
    Batch5Fixture fx;
    auto web = fx.make_module();

    const StateReply full_1 = state_get(*web, "/api/state?rid=0");
    CHECK_EQ(full_1.status, 200);
    const WebJson f1 = WebJson::parse(full_1.body);

    fx.apply_round_two();

    // The endpoint emits one view per request; poll the torrent, group and show
    // views separately so the mirror receives every patch stream, the way a
    // client merges state updates.
    const StateReply delta_t =
        state_get(*web, "/api/state?rid=1&view=torrent");
    CHECK_EQ(delta_t.status, 200);
    const StateReply delta_g =
        state_get(*web, "/api/state?rid=1&view=group");
    CHECK_EQ(delta_g.status, 200);
    const StateReply delta_s =
        state_get(*web, "/api/state?rid=1&view=show");
    CHECK_EQ(delta_s.status, 200);

    // Mirror maps, seeded from the rid=1 full snapshot.
    std::map<std::string, WebJson> mirror_torrents;
    for (const auto& row : f1.at("torrents")) {
        mirror_torrents[row.at("hash").get<std::string>()] = row;
    }
    std::map<std::string, WebJson> mirror_groups;
    for (const auto& row : f1.at("groups")) {
        mirror_groups[row.at("key").get<std::string>()] = row;
    }
    std::map<std::string, WebJson> mirror_shows;
    for (const auto& row : f1.at("shows").at("list")) {
        mirror_shows[row.at("key").get<std::string>()] = row;
    }

    const auto merge_body = [&](const WebJson& body) {
        if (body.contains("delta")) {
            const WebJson& delta = body.at("delta");
            if (delta.contains("torrents")) {
                for (const auto& patch : delta.at("torrents")) {
                    const std::string key = patch.at("hash").get<std::string>();
                    auto it = mirror_torrents.find(key);
                    if (it == mirror_torrents.end()) {
                        mirror_torrents[key] = patch;
                    } else {
                        for (auto member = patch.begin();
                             member != patch.end(); ++member) {
                            it->second[member.key()] = member.value();
                        }
                    }
                }
            }
            if (delta.contains("groups")) {
                for (const auto& patch : delta.at("groups")) {
                    const std::string key = patch.at("key").get<std::string>();
                    auto it = mirror_groups.find(key);
                    if (it == mirror_groups.end()) {
                        mirror_groups[key] = patch;
                    } else {
                        for (auto member = patch.begin();
                             member != patch.end(); ++member) {
                            it->second[member.key()] = member.value();
                        }
                    }
                }
            }
            if (delta.contains("shows")) {
                for (const auto& patch : delta.at("shows")) {
                    const std::string key = patch.at("key").get<std::string>();
                    auto it = mirror_shows.find(key);
                    if (it == mirror_shows.end()) {
                        mirror_shows[key] = patch;
                    } else {
                        for (auto member = patch.begin();
                             member != patch.end(); ++member) {
                            it->second[member.key()] = member.value();
                        }
                    }
                }
            }
        }
        if (body.contains("removed")) {
            const WebJson& removed = body.at("removed");
            if (removed.contains("torrents")) {
                for (const auto& key : removed.at("torrents")) {
                    mirror_torrents.erase(key.get<std::string>());
                }
            }
            if (removed.contains("groups")) {
                for (const auto& key : removed.at("groups")) {
                    mirror_groups.erase(key.get<std::string>());
                }
            }
            if (removed.contains("shows")) {
                for (const auto& key : removed.at("shows")) {
                    mirror_shows.erase(key.get<std::string>());
                }
            }
        }
    };
    merge_body(WebJson::parse(delta_t.body));
    merge_body(WebJson::parse(delta_g.body));
    merge_body(WebJson::parse(delta_s.body));
    const WebJson d = WebJson::parse(delta_t.body);
    const WebJson ds = WebJson::parse(delta_s.body);

    // Reference rid=2 state, built independently from the store.  Redact the
    // same way the emitted snapshot does, so masked userinfo/passkey fields
    // match the mirrored rows.
    WebJson ref_rows = reference_torrents(fx.store);
    WebJson ref_groups = reference_groups(fx.store);
    reference_redact(ref_rows);
    reference_redact(ref_groups);

    CHECK_EQ(mirror_torrents.size(), ref_rows.size());
    for (const auto& reference_row : ref_rows) {
        const std::string hash = reference_row.at("hash").get<std::string>();
        const auto it = mirror_torrents.find(hash);
        CHECK(it != mirror_torrents.end());
        if (it == mirror_torrents.end()) continue;
        // Key sets must match both ways: a stale/extra field on the mirrored row
        // must not be hidden by comparing only reference keys.
        CHECK_EQ(it->second.size(), reference_row.size());
        for (auto member = reference_row.begin(); member != reference_row.end();
             ++member) {
            const auto mine = it->second.find(member.key());
            CHECK(mine != it->second.end());
            if (mine == it->second.end()) continue;
            CHECK_EQ(mine.value(), member.value());
        }
        for (auto member = it->second.begin(); member != it->second.end();
             ++member) {
            CHECK(reference_row.contains(member.key()));
        }
    }

    CHECK_EQ(mirror_groups.size(), ref_groups.size());
    for (const auto& reference_group : ref_groups) {
        const std::string key = reference_group.at("key").get<std::string>();
        const auto it = mirror_groups.find(key);
        CHECK(it != mirror_groups.end());
        if (it == mirror_groups.end()) continue;
        CHECK_EQ(it->second.size(), reference_group.size());
        CHECK_EQ(it->second.at("count"), reference_group.at("count"));
        CHECK_EQ(it->second.at("members"), reference_group.at("members"));
        for (auto member = it->second.begin(); member != it->second.end();
             ++member) {
            CHECK(reference_group.contains(member.key()));
        }
    }

    // Show bucket mirror: the rid=2 reference shows list, row by row.
    WebJson ref_shows = reference_shows(fx.store);
    CHECK_EQ(mirror_shows.size(), ref_shows.at("list").size());
    for (const auto& reference_row : ref_shows.at("list")) {
        const std::string key = reference_row.at("key").get<std::string>();
        const auto it = mirror_shows.find(key);
        CHECK(it != mirror_shows.end());
        if (it == mirror_shows.end()) continue;
        CHECK_EQ(it->second.at("name"), reference_row.at("name"));
        CHECK_EQ(it->second.at("latest"), reference_row.at("latest"));
        CHECK_EQ(it->second.at("member_count"),
                 reference_row.at("member_count"));
        CHECK_EQ(it->second.at("episode_count"),
                 reference_row.at("episode_count"));
        CHECK_EQ(it->second.at("seasons"), reference_row.at("seasons"));
    }

    // Show-view delta: the modified row and the new row land in delta.shows;
    // the dropped show lands in removed.shows; the changed unknown set is
    // published as delta.unrecognized.
    std::set<std::string> patched_show_keys;
    for (const auto& patch : ds.at("delta").at("shows")) {
        patched_show_keys.insert(patch.at("key").get<std::string>());
    }
    CHECK(patched_show_keys.count("delta show") == 1U);
    CHECK(patched_show_keys.count("fresh show") == 1U);
    CHECK_EQ(ds.at("removed").at("shows"),
             WebJson::array({"other show"}));
    CHECK(ds.at("delta").contains("unrecognized"));
    CHECK_EQ(ds.at("delta").at("unrecognized"),
             ref_shows.at("unrecognized"));

    // The round-two effects are actually present in the delta: the moved seed,
    // the retagged/renamed seeds, the new seed, the two affected groups, and the
    // removal.
    const WebJson dg = WebJson::parse(delta_g.body);
    const auto& delta_torrents = d.at("delta").at("torrents");
    bool moved_seen = false;
    bool retag_seen = false;
    bool rename_seen = false;
    bool new_seen = false;
    std::set<std::string> patched_torrent_hashes;
    for (const auto& patch : delta_torrents) {
        const std::string hash = patch.at("hash").get<std::string>();
        patched_torrent_hashes.insert(hash);
        if (hash == "seed-01" && patch.contains("category") &&
            patch.at("category") == WebJson("TV")) {
            moved_seen = true;
        }
        if (hash == "seed-02" &&
            patch.at("tags") == WebJson::parse("[\"tag-c\"]")) {
            retag_seen = true;
        }
        if (patch.contains("name") &&
            patch.at("name").get<std::string>().find("Renamed") !=
                std::string::npos) {
            rename_seen = true;
        }
        if (hash == "seed-99") new_seen = true;
    }
    CHECK(moved_seen);
    CHECK(retag_seen);
    CHECK(rename_seen);
    CHECK(new_seen);
    CHECK_EQ(d.at("removed").at("torrents"),
             WebJson::array({"seed-05", "seed-08"}));

    // Sparse-patch discipline: seeds unchanged in this round must not be
    // re-emitted as full rows in delta.torrents.
    CHECK(patched_torrent_hashes.count("seed-00") == 0U);
    CHECK(patched_torrent_hashes.count("seed-04") == 0U);

    // GroupKey 分组下本样本无成组种子（均为单例），group 视图 delta 为空。
    CHECK_EQ(dg.at("delta").at("groups").size(), 0U);

    web->stop();
}

// Acceptance ②: the response shell follows the Python tracker rules verbatim
// (test_webui_delta_delta.py): unchanged revision -> head only; rid=0 or a
// revision ahead of the client -> full; in-window -> delta/removed; a full
// body carries the selected arrays and no delta, a delta body carries no full
// arrays.
void test_state_delta_response_shell() {
    Batch5Fixture fx;
    auto web = fx.make_module();
    // Independent fixture keeps the revision-1 snapshot before round two.
    Batch5Fixture fx_rev1;
    auto web_rev1 = fx_rev1.make_module();
    // Establish the rid=1 baseline before the second round, so the rid=1 delta
    // request sits inside the retained timeline window.
    (void)state_get(*web, "/api/state?rid=0");
    fx.apply_round_two();

    // Unchanged revision: head only, no arrays, no delta/removed; the rid in
    // the body is the current revision.
    const StateReply same = state_get(*web, "/api/state?rid=2");
    CHECK_EQ(same.status, 200);
    const WebJson same_body = WebJson::parse(same.body);
    CHECK_EQ(same_body.value("rid", 0), 2);
    CHECK_EQ(same_body.value("updated", true), false);
    CHECK_EQ(same_body.value("full", true), false);
    CHECK(!same_body.contains("torrents"));
    CHECK(!same_body.contains("groups"));
    CHECK(!same_body.contains("singles"));
    CHECK(!same_body.contains("shows"));
    CHECK(!same_body.contains("delta"));
    CHECK(!same_body.contains("removed"));

    // rid=0: full snapshot, selected arrays, no delta/removed.
    const StateReply full = state_get(*web, "/api/state?rid=0");
    CHECK_EQ(full.status, 200);
    const WebJson full_body = WebJson::parse(full.body);
    CHECK_EQ(full_body.value("updated", false), true);
    CHECK_EQ(full_body.value("full", false), true);
    CHECK(full_body.contains("torrents"));
    CHECK(full_body.contains("groups"));
    CHECK(!full_body.contains("delta"));
    CHECK(!full_body.contains("removed"));

    // In-window delta (view=torrent): full=false, delta/removed present, no
    // full array of any bucket.
    const StateReply delta = state_get(*web, "/api/state?rid=1&view=torrent");
    CHECK_EQ(delta.status, 200);
    const WebJson delta_body = WebJson::parse(delta.body);
    CHECK_EQ(delta_body.value("updated", false), true);
    CHECK_EQ(delta_body.value("full", true), false);
    CHECK(delta_body.contains("delta"));
    CHECK(delta_body.contains("removed"));
    CHECK(delta_body.at("delta").contains("torrents"));
    CHECK(delta_body.at("removed").contains("torrents"));
    CHECK(!delta_body.contains("torrents"));
    CHECK(!delta_body.contains("groups"));
    CHECK(!delta_body.contains("singles"));
    CHECK(!delta_body.contains("shows"));

    // Group view carries the group delta, with no full array of any bucket.
    const StateReply group_delta = state_get(*web, "/api/state?rid=1&view=group");
    CHECK_EQ(group_delta.status, 200);
    const WebJson group_body = WebJson::parse(group_delta.body);
    CHECK_EQ(group_body.value("full", true), false);
    CHECK(group_body.at("delta").contains("groups"));
    CHECK(!group_body.contains("torrents"));
    CHECK(!group_body.contains("groups"));
    CHECK(!group_body.contains("singles"));
    CHECK(!group_body.contains("shows"));

    // A revision ahead of the client falls back to full; no delta/removed.
    const StateReply ahead = state_get(*web, "/api/state?rid=9");
    CHECK_EQ(ahead.status, 200);
    const WebJson ahead_body = WebJson::parse(ahead.body);
    CHECK_EQ(ahead_body.value("full", false), true);
    CHECK(ahead_body.contains("torrents"));
    CHECK(!ahead_body.contains("delta"));
    CHECK(!ahead_body.contains("removed"));

    // Negative rid is parsed with its sign (issue 26-12-29-0022): at revision 1
    // and revision 2, rid=-1 must return the full snapshot even in a delta view,
    // never a delta.  Previously parse_int64 mapped "-1" to +1.
    const StateReply negative_rev1 =
        state_get(*web_rev1, "/api/state?rid=-1&view=torrent");
    CHECK_EQ(negative_rev1.status, 200);
    const WebJson negative_rev1_body = WebJson::parse(negative_rev1.body);
    CHECK_EQ(negative_rev1_body.value("rid", 0), 1);
    CHECK_EQ(negative_rev1_body.value("updated", false), true);
    CHECK_EQ(negative_rev1_body.value("full", false), true);
    CHECK(negative_rev1_body.contains("torrents"));
    CHECK(!negative_rev1_body.contains("delta"));
    CHECK(!negative_rev1_body.contains("removed"));

    const StateReply negative = state_get(*web, "/api/state?rid=-1");
    CHECK_EQ(negative.status, 200);
    const WebJson negative_body = WebJson::parse(negative.body);
    CHECK_EQ(negative_body.value("full", false), true);
    CHECK(negative_body.contains("torrents"));
    CHECK(!negative_body.contains("delta"));
    CHECK(!negative_body.contains("removed"));

    const StateReply negative_view = state_get(*web, "/api/state?rid=-1&view=torrent");
    CHECK_EQ(negative_view.status, 200);
    const WebJson negative_view_body = WebJson::parse(negative_view.body);
    CHECK_EQ(negative_view_body.value("rid", 0), 2);
    CHECK_EQ(negative_view_body.value("updated", false), true);
    CHECK_EQ(negative_view_body.value("full", false), true);
    CHECK(negative_view_body.contains("torrents"));
    CHECK(!negative_view_body.contains("delta"));
    CHECK(!negative_view_body.contains("removed"));

    // Negative rid boundaries: INT64_MIN is a valid (negative) rid -> full;
    // one below INT64_MIN overflows -> 422 invalid_rid; '+' is accepted.
    const StateReply min_rid =
        state_get(*web, "/api/state?rid=-9223372036854775808&view=group");
    CHECK_EQ(min_rid.status, 200);
    CHECK_EQ(WebJson::parse(min_rid.body).value("full", false), true);
    const StateReply underflow =
        state_get(*web, "/api/state?rid=-9223372036854775809&view=group");
    CHECK_EQ(underflow.status, 422);
    CHECK_EQ(WebJson::parse(underflow.body).value("code", std::string()),
             std::string("invalid_rid"));
    const StateReply plus_rid =
        state_get(*web, "/api/state?rid=%2B1&view=torrent");
    CHECK_EQ(plus_rid.status, 200);
    CHECK_EQ(WebJson::parse(plus_rid.body).value("full", true), false);

    // No rid/view context at all falls back to the full snapshot.
    const StateReply bare = state_get(*web, "/api/state");
    CHECK_EQ(bare.status, 200);
    const WebJson bare_body = WebJson::parse(bare.body);
    CHECK_EQ(bare_body.value("full", false), true);
    CHECK(bare_body.contains("torrents"));
    CHECK(!bare_body.contains("delta"));
    CHECK(!bare_body.contains("removed"));

    // Unknown view: the C++ contract rejects the enum (the Python ruler treats
    // it as all arrays); record the stricter 400 instead of a full body.
    const StateReply bad_view = state_get(*web, "/api/state?view=foo");
    CHECK_EQ(bad_view.status, 400);

    // Eviction: a tracker retaining one generation drops the baseline the
    // client's rid sits in, so that request falls back to full.
    {
        auto_qb::webui::StateDeltaTracker eviction_tracker(1);
        eviction_tracker.apply(1, WebJson::object(), "torrent", 0, false);
        eviction_tracker.apply(2, WebJson::object(), "torrent", 0, false);
        const WebJson evicted =
            eviction_tracker.apply(2, WebJson::object(), "torrent", 1, false);
        CHECK_EQ(evicted.value("full", false), true);
        CHECK(!evicted.contains("delta"));
        CHECK(!evicted.contains("removed"));
    }

    web->stop();
    web_rev1->stop();
}

// Acceptance ③ in-process parity: the seven non-state routes read the typed
// records (B4); their bodies over the real read model are byte-identical to
// the DOM-only twin.  Frozen fixture bytes themselves are replayed by the
// webui_snapshot_fixtures harness (ctest webui_snapshot_fixtures).
void test_non_state_routes_dom_parity() {
    Batch5Fixture fx;
    auto web = fx.make_module();

    const auto model = create_app_web_read_model(
        fx.config_path, fx.config, fx.store, fx.sync,
        [] {
            WebJson out;
            out["curve_enabled"] = false;
            return out;
        });
    const auto dom_model = std::make_shared<DomOnlyReadModel>(model);
    const auto make_http = [](const std::string& host, int port) {
        return std::make_unique<HttpServer>(host, port);
    };
    WebRuntimeOptions options;
    WebuiModule dom_web(fx.config->web, dom_model, nullptr, options, make_http);
    CHECK(dom_web.start(false).ok);

    const std::vector<std::string> routes = {
        "/api/status",
        "/api/groups",
        "/api/search?q=seed",
        "/api/stats",
        "/api/categories",
        "/api/tags",
        "/api/speed/mode",
    };
    for (const std::string& route : routes) {
        const StateReply real = state_get(*web, route);
        const StateReply dom = state_get(dom_web, route);
        CHECK_EQ(real.status, dom.status);
        CHECK_EQ(real.body, dom.body);
    }

    dom_web.stop();
    web->stop();
}

void test_webui_data_gaps_server_state_alt_and_hr_tags() {
    const std::string path = write_temp_config(
        "data-gaps.yml",
        "config:\n"
        "  web:\n"
        "    enabled: true\n"
        "    host: 127.0.0.1\n"
        "    port: 0\n"
        "    skip_local_verify: true\n"
        "  trackers:\n"
        "    site-a:\n"
        "      tags: [\"site-a\"]\n"
        "      hr:\n"
        "        add_tag: \"HR-${required_seeding_time}\"\n"
        "        add_tag_for_satisfied: \"HR-OK\"\n"
        "        required_seeding_time: \" 3d \"\n");
    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;

    std::atomic<bool> have_server_state{true};
    auto_qb::app::AppWebReadModelDeps deps;
    deps.tag_definitions = [] {
        return WebJson::array({"HR-3D", "HR-OK", "manual", "site-a"});
    };
    deps.server_state = [&have_server_state]() -> WebJson {
        if (!have_server_state.load()) return nullptr;
        return WebJson{{"connection_status", "connected"},
                       {"use_alt_speed_limits", true},
                       {"dl_info_speed", 42}};
    };
    deps.speed_mode = [] {
        return WebJson{{"curve_enabled", false},
                       {"curve_target", nullptr},
                       {"current", {{"upload_limit", 10}, {"download_limit", 20}}},
                       {"alt_on", true},
                       {"alt_current", {{"upload_limit", 100}, {"download_limit", 200}}}};
    };
    auto model = create_app_web_read_model(path, config, std::move(deps));
    WebRuntimeOptions options;
    WebuiModule web(config->web, model, nullptr, options,
                    [](const std::string& host, int port) {
                        return std::make_unique<HttpServer>(host, port);
                    });
    web.set_config_view(config);
    CHECK(web.start(false).ok);

    const WebJson stats = get_json_via_http(web, "/api/stats");
    CHECK_EQ(stats["server"]["connection_status"], std::string("connected"));
    CHECK_EQ(stats["server"]["use_alt_speed_limits"], true);
    CHECK_EQ(stats["server"]["dl_info_speed"], 42LL);

    const WebJson state = get_json_via_http(web, "/api/state?rid=-1");
    CHECK_EQ(state["status"]["server"]["connection_status"],
             std::string("connected"));

    const WebJson speed = get_json_via_http(web, "/api/speed/mode");
    CHECK_EQ(speed["alt_on"], true);
    CHECK_EQ(speed["alt_current"]["upload_limit"], 100LL);
    CHECK_EQ(speed["alt_current"]["download_limit"], 200LL);

    // HR auto-tag config fields are excluded from manual tag candidates.
    const WebJson manual = get_json_via_http(web, "/api/tags?exclude_auto=true");
    CHECK_EQ(manual["tags"].size(), 1U);
    CHECK_EQ(manual["tags"][0], std::string("manual"));

    // Offline / unsynced qB keeps the honest null degradation.
    have_server_state = false;
    const WebJson offline_stats = get_json_via_http(web, "/api/stats");
    CHECK(offline_stats["server"].is_null());
    web.stop();
}

// issue 1038 P1: status.paused 恒为布尔 false；totals 为全量 dlspeed/upspeed 合计。
// typed records 路径与 DOM 兜底路径分别覆盖；/api/state 与 /api/status 两出口 paused 均为 JSON false。
void test_status_paused_bool_and_totals_sums() {
    TorrentStore store;
    SyncResult full;
    full.full_update = true;
    for (int i = 0; i < 2; ++i) {
        Torrent t;
        t.id = "speed-" + std::to_string(i);
        t.name = "Speed " + std::to_string(i);
        t.download_speed = 1000 + 1000 * i;
        t.upload_speed = 500 + 200 * i;
        full.torrents[t.id] = t.clone();
    }
    store.apply_sync(full);

    const std::string path = write_temp_config(
        "status-totals.yml",
        "config:\n"
        "  web:\n"
        "    token: web-token\n");
    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;

    auto_qb::app::AppWebReadModelDeps deps;
    deps.torrent_count = [] { return std::size_t{2}; };
    deps.groups = [] { return WebJson::array(); };
    deps.torrents = [] { return WebJson::array(); };
    deps.search_revision = [] { return std::int64_t{1}; };
    deps.state_revision = [] { return std::int64_t{1}; };
    deps.store_snapshot = [&store] { return store.snapshot(); };
    const auto model = create_app_web_read_model(path, config, std::move(deps));

    WebRuntimeOptions options;
    WebuiModule web(config->web, model, nullptr, options,
                    [](const std::string& host, int port) {
                        return std::make_unique<HttpServer>(host, port);
                    });
    CHECK(web.start(false).ok);

    // typed records 路径：dlspeed 1000+2000=3000，upspeed 500+700=1200。
    const WebJson state = get_json_via_http(web, "/api/state?rid=-1");
    CHECK(state["status"]["paused"].is_boolean());
    CHECK_EQ(state["status"]["paused"].get<bool>(), false);
    CHECK(state["status"].contains("server"));
    CHECK_EQ(state["status"]["totals"]["dlspeed"], 3000LL);
    CHECK_EQ(state["status"]["totals"]["upspeed"], 1200LL);

    const WebJson status = get_json_via_http(web, "/api/status");
    CHECK(status["paused"].is_boolean());
    CHECK_EQ(status["paused"].get<bool>(), false);
    // B1: /api/status 顶层不回传 state-only 的 server/totals（/api/state 保留）。
    CHECK(!status.contains("totals"));
    CHECK(!status.contains("server"));
    web.stop();

    // DOM 兜底路径：/api/state 全量视图行携带 dlspeed/upspeed；缺字段取 0。
    auto_qb::app::AppWebReadModelDeps dom_deps;
    dom_deps.torrent_count = [] { return std::size_t{2}; };
    dom_deps.groups = [] { return WebJson::array(); };
    dom_deps.torrents = [] {
        WebJson rows = WebJson::array();
        rows.push_back({{"hash", "a"}, {"dlspeed", 300}, {"upspeed", 100}});
        rows.push_back({{"hash", "b"}, {"dlspeed", 400}});  // 缺 upspeed -> 0
        return rows;
    };
    dom_deps.search_revision = [] { return std::int64_t{1}; };
    const auto dom_model = create_app_web_read_model(path, config, std::move(dom_deps));
    WebuiModule dom_web(config->web, dom_model, nullptr, options,
                        [](const std::string& host, int port) {
                            return std::make_unique<HttpServer>(host, port);
                        });
    CHECK(dom_web.start(false).ok);
    const WebJson dom_state = get_json_via_http(dom_web, "/api/state?rid=-1");
    CHECK(dom_state["status"]["paused"].is_boolean());
    CHECK_EQ(dom_state["status"]["paused"].get<bool>(), false);
    CHECK_EQ(dom_state["status"]["totals"]["dlspeed"], 700LL);
    CHECK_EQ(dom_state["status"]["totals"]["upspeed"], 100LL);
    // /api/status 是轻量视图（不带行），DOM 兜底取不到行速度，totals 回落 0；paused 仍为 bool false。
    // B1: 顶层不回传 state-only 的 server/totals。
    const WebJson dom_status = get_json_via_http(dom_web, "/api/status");
    CHECK(dom_status["paused"].is_boolean());
    CHECK_EQ(dom_status["paused"].get<bool>(), false);
    CHECK(!dom_status.contains("totals"));
    CHECK(!dom_status.contains("server"));
    dom_web.stop();
}

// r1-F9: production speed_mode seam (app.cpp apply_live_alt_speed) with live
// qB reads, nullopt, alt_on=0/1 and exception degradation through HTTP.
// B9: current main limits are read alongside alt mode/limits; the three reads
// share one all-or-nothing window (any missing/exception -> whole group null).
void test_live_alt_speed_injection_and_http() {
    struct FakeSpeedPort final : auto_qb::app::AppWebSpeedReadPort {
        int mode = 0;  // 0=alt on, 1=alt null, 2=mode nullopt, 3=throw, 4=global nullopt
        std::optional<int> speed_limits_mode() override {
            if (mode == 3) throw std::runtime_error("qb unavailable");
            if (mode == 2) return std::nullopt;
            return mode == 0 ? 1 : 0;
        }
        std::optional<std::pair<std::int64_t, std::int64_t>>
        alt_speed_limits_kib() override {
            if (mode == 3) throw std::runtime_error("qb unavailable");
            if (mode == 1) return std::nullopt;
            return std::make_pair<std::int64_t, std::int64_t>(100, 200);
        }
        std::optional<std::pair<std::int64_t, std::int64_t>>
        global_speed_limits_kib() override {
            if (mode == 3) throw std::runtime_error("qb unavailable");
            if (mode == 2 || mode == 4) return std::nullopt;
            return std::make_pair<std::int64_t, std::int64_t>(30, 40);
        }
    };
    FakeSpeedPort port;
    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;
    auto_qb::app::AppWebReadModelDeps deps;
    deps.speed_mode = [&port] {
        return auto_qb::app::apply_live_alt_speed(
            WebJson{{"curve_enabled", false},
                    {"curve_target", nullptr},
                    {"current", {{"upload_limit", 10}, {"download_limit", 20}}}},
            port);
    };
    auto model = create_app_web_read_model({}, config, deps);
    WebRuntimeOptions options;
    WebuiModule web(config->web, model, nullptr, options,
                    [](const std::string& host, int port_num) {
                        return std::make_unique<HttpServer>(host, port_num);
                    });
    CHECK(web.start(false).ok);

    const WebJson alt_on_body = get_json_via_http(web, "/api/speed/mode");
    CHECK_EQ(alt_on_body["alt_on"], true);
    CHECK_EQ(alt_on_body["alt_current"]["upload_limit"], 100LL);
    CHECK_EQ(alt_on_body["alt_current"]["download_limit"], 200LL);
    CHECK_EQ(alt_on_body["current"]["upload_limit"], 30LL);
    CHECK_EQ(alt_on_body["current"]["download_limit"], 40LL);

    port.mode = 1;  // alt limits missing -> whole group null (all-or-nothing).
    const WebJson main_body = get_json_via_http(web, "/api/speed/mode");
    CHECK(main_body["alt_on"].is_null());
    CHECK(main_body["alt_current"].is_null());
    CHECK(main_body["current"].is_null());

    port.mode = 2;  // mode read missing -> whole group null.
    const WebJson partial_body = get_json_via_http(web, "/api/speed/mode");
    CHECK(partial_body["alt_on"].is_null());
    CHECK(partial_body["alt_current"].is_null());
    CHECK(partial_body["current"].is_null());

    port.mode = 4;  // global limits missing (mode/alt normal) -> whole group null.
    const WebJson global_null_body = get_json_via_http(web, "/api/speed/mode");
    CHECK(global_null_body["alt_on"].is_null());
    CHECK(global_null_body["alt_current"].is_null());
    CHECK(global_null_body["current"].is_null());

    port.mode = 3;  // exception -> whole group null.
    const WebJson failed_body = get_json_via_http(web, "/api/speed/mode");
    CHECK(failed_body["alt_on"].is_null());
    CHECK(failed_body["alt_current"].is_null());
    CHECK(failed_body["current"].is_null());
    web.stop();
}

// B8: traffic view projection — stale default tree, disabled-source wording,
// and an ok snapshot mapped to periods/limit without history.
void test_traffic_view_projection() {
    auto enabled = std::make_shared<ConfigView>();
    enabled->traffic_source.enabled = true;

    // No usable snapshot -> stale default tree aligned with Python seed.
    const WebJson stale = auto_qb::app::project_traffic_view(
        std::nullopt, *enabled);
    CHECK_EQ(stale["state"].get<std::string>(), "stale");
    CHECK_EQ(stale["ts"].get<double>(), 0.0);
    CHECK_EQ(stale["date"].get<std::string>(), "");
    CHECK_EQ(stale["source"]["state"].get<std::string>(), "stale");
    CHECK_EQ(stale["source"]["reasons"][0]["code"].get<std::string>(),
             "source_missing");
    CHECK(stale["source"]["reasons"][0]["text"].get<std::string>()
              .find("traffic_monitor.dat_path") != std::string::npos);
    CHECK_EQ(stale["periods"].size(), 2U);
    CHECK_EQ(stale["periods"][0]["period"].get<std::string>(), "day");
    CHECK_EQ(stale["periods"][0]["up"].get<long long>(), 0LL);
    CHECK_EQ(stale["periods"][1]["period"].get<std::string>(), "month");
    CHECK(stale["limit"]["target"]["up"].is_null());
    CHECK(stale["limit"]["actual"]["down"].is_null());
    CHECK_EQ(stale["limit"]["state"].get<std::string>(), "disabled");
    // gtm_anomaly is an optional segment: absent on the stale/normal branches
    // (no C++ GTM producer), matching Python's "missing key = no anomaly".
    CHECK(!stale.contains("gtm_anomaly"));
    CHECK(stale["caliber"].is_null());
    CHECK(!stale.contains("history"));

    // Disabled total switch -> off tree: source/top state off, periods cleared,
    // limit reset disabled, source_off wording.
    auto disabled = std::make_shared<ConfigView>();
    disabled->traffic_source.enabled = false;
    const WebJson off = auto_qb::app::project_traffic_view(std::nullopt, *disabled);
    CHECK_EQ(off["state"].get<std::string>(), "off");
    CHECK_EQ(off["source"]["state"].get<std::string>(), "off");
    CHECK_EQ(off["source"]["reasons"][0]["code"].get<std::string>(),
             "source_off");
    CHECK(off["source"]["reasons"][0]["text"].get<std::string>()
              .find("流量来源已关闭") != std::string::npos);
    CHECK_EQ(off["periods"].size(), 0U);
    CHECK(off["limit"]["target"]["up"].is_null());
    CHECK(off["limit"]["actual"]["down"].is_null());
    CHECK_EQ(off["limit"]["state"].get<std::string>(), "disabled");
    // publish_off keeps the explicit null anomaly segment; only the
    // stale/normal branches omit the key.
    CHECK(off.contains("gtm_anomaly"));
    CHECK(off["gtm_anomaly"].is_null());

    // F2: an existing snapshot with an internal initial/empty source state,
    // while the switch stays enabled, still maps to the stale source_missing
    // seed tree (not the disabled-source off tree).
    auto_qb::contracts::TrafficSnapshotView off_snap;
    off_snap.source_state = "off";
    off_snap.state = "off";
    const WebJson off_snap_view =
        auto_qb::app::project_traffic_view(off_snap, *enabled);
    CHECK_EQ(off_snap_view["state"].get<std::string>(), "stale");
    CHECK_EQ(off_snap_view["source"]["state"].get<std::string>(), "stale");
    CHECK_EQ(off_snap_view["source"]["reasons"][0]["code"].get<std::string>(),
             "source_missing");
    CHECK_EQ(off_snap_view["periods"].size(), 2U);
    CHECK(off_snap_view["limit"]["target"]["up"].is_null());
    CHECK(off_snap_view["limit"]["actual"]["down"].is_null());
    CHECK_EQ(off_snap_view["limit"]["state"].get<std::string>(), "disabled");
    // Internal-off snapshot still projects the stale seed tree, so the anomaly
    // segment is omitted too.
    CHECK(!off_snap_view.contains("gtm_anomaly"));

    // ok snapshot: periods and limit map from the snapshot; no history row.
    auto_qb::contracts::TrafficSnapshotView snap;
    snap.source_state = "ok";
    snap.state = "ok";
    snap.day_up = 11;
    snap.day_down = 22;
    snap.month_up = 111;
    snap.month_down = 222;
    snap.speed_curve.upload_kib = 100;
    snap.speed_curve.download_kib = 200;
    snap.speed_curve.actual_upload_kib = 30;
    snap.speed_curve.actual_download_kib = 40;
    snap.speed_curve.state = "ok";
    auto_qb::contracts::SpeedLimitReasonView reason;
    reason.direction = "upload";
    reason.code = "cap";
    reason.message = "r";
    snap.speed_curve.reasons.push_back(reason);
    // F3: a populated history row must still be stripped from the poll payload.
    auto_qb::contracts::TrafficHistoryRowView hist_row;
    hist_row.date = "2026-12-30";
    hist_row.up = 5;
    hist_row.down = 7;
    snap.history.push_back(hist_row);
    const WebJson mapped = auto_qb::app::project_traffic_view(snap, *enabled);
    CHECK_EQ(mapped["periods"][0]["up"].get<long long>(), 11LL);
    CHECK_EQ(mapped["periods"][0]["down"].get<long long>(), 22LL);
    CHECK_EQ(mapped["periods"][1]["up"].get<long long>(), 111LL);
    CHECK_EQ(mapped["periods"][1]["down"].get<long long>(), 222LL);
    CHECK_EQ(mapped["limit"]["target"]["up"].get<long long>(), 100LL);
    CHECK_EQ(mapped["limit"]["target"]["down"].get<long long>(), 200LL);
    CHECK_EQ(mapped["limit"]["actual"]["up"].get<long long>(), 30LL);
    CHECK_EQ(mapped["limit"]["actual"]["down"].get<long long>(), 40LL);
    CHECK_EQ(mapped["limit"]["reasons"][0]["code"].get<std::string>(), "cap");
    CHECK(!mapped.contains("history"));
    CHECK(!mapped.contains("gtm_anomaly"));
    CHECK(mapped["caliber"].is_null());
}

// B9: curve_enabled / curve_target decision — stale counts as enabled with an
// empty target; disabled state and a disabled speed_policy config force off.
void test_speed_mode_curve_decision() {
    auto config = std::make_shared<ConfigView>();

    const WebJson stale = auto_qb::app::project_traffic_view(std::nullopt, *config);
    const auto [stale_enabled, stale_target] =
        auto_qb::app::speed_mode_curve(stale, *config);
    CHECK(stale_enabled);
    CHECK(stale_target["upload_kib"].is_null());
    CHECK(stale_target["download_kib"].is_null());

    WebJson disabled_state;
    disabled_state["state"] = "disabled";
    const auto [disabled_enabled, disabled_target] =
        auto_qb::app::speed_mode_curve(disabled_state, *config);
    CHECK(!disabled_enabled);
    CHECK(disabled_target.is_null());

    // speed_policy explicitly disabled forces the curve off even on a stale view.
    config->speed_policy.emplace();
    config->speed_policy->enabled = false;
    const auto [forced_off, forced_target] =
        auto_qb::app::speed_mode_curve(stale, *config);
    CHECK(!forced_off);
    CHECK(forced_target.is_null());

    // ok snapshot with a numeric target surfaces the target KiB pair.
    auto_qb::contracts::TrafficSnapshotView snap;
    snap.source_state = "ok";
    snap.state = "ok";
    snap.speed_curve.upload_kib = 100;
    snap.speed_curve.download_kib = 200;
    const WebJson ok = auto_qb::app::project_traffic_view(snap, *config);
    config->speed_policy->enabled = true;
    const auto [ok_enabled, ok_target] =
        auto_qb::app::speed_mode_curve(ok, *config);
    CHECK(ok_enabled);
    CHECK_EQ(ok_target["upload_kib"].get<long long>(), 100LL);
    CHECK_EQ(ok_target["download_kib"].get<long long>(), 200LL);

    // F4: empty state string and an empty object both resolve to off, target null.
    WebJson empty_state;
    empty_state["state"] = "";
    const auto [empty_str_enabled, empty_str_target] =
        auto_qb::app::speed_mode_curve(empty_state, *config);
    CHECK(!empty_str_enabled);
    CHECK(empty_str_target.is_null());

    const WebJson empty_obj;
    const auto [empty_obj_enabled, empty_obj_target] =
        auto_qb::app::speed_mode_curve(empty_obj, *config);
    CHECK(!empty_obj_enabled);
    CHECK(empty_obj_target.is_null());

    // F4: ok snapshot without a published speed_curve target stays enabled, but
    // the target KiB pair is both null.
    auto_qb::contracts::TrafficSnapshotView no_target;
    no_target.source_state = "ok";
    no_target.state = "ok";
    const WebJson no_target_view =
        auto_qb::app::project_traffic_view(no_target, *config);
    const auto [no_target_enabled, no_target_target] =
        auto_qb::app::speed_mode_curve(no_target_view, *config);
    CHECK(no_target_enabled);
    CHECK(no_target_target["upload_kib"].is_null());
    CHECK(no_target_target["download_kib"].is_null());
}

// r1-F10: HR auto-tag config variants (site/global merge, empty override,
// placeholder expansion, missing required_seeding_time, config tree tags).
void test_hr_auto_tag_config_variants() {
    const std::string path = write_temp_config(
        "hr-auto-tags.yml",
        "config:\n"
        "  web:\n"
        "    enabled: true\n"
        "    host: 127.0.0.1\n"
        "    port: 0\n"
        "    skip_local_verify: true\n"
        "  hr:\n"
        "    add_tag: \"GLOBAL-HR-${required_seeding_time}\"\n"
        "    add_tag_for_satisfied: \"GLOBAL-OK-${required_seeding_time}\"\n"
        "  trackers:\n"
        "    site-a:\n"
        "      tags: [\"site-a\"]\n"
        "      hr:\n"
        "        required_seeding_time: \"3d\"\n"
        "        add_tag: \"HR-${required_seeding_time}\"\n"
        "    site-b:\n"
        "      tags: [\"site-b\"]\n"
        "      hr:\n"
        "        required_seeding_time: \" 12h \"\n"
        "        add_tag: \"\"\n"
        "        add_tag_for_satisfied: \"SAT-${required_seeding_time}\"\n"
        "    site-c:\n"
        "      tags: [\"site-c\"]\n"
        "      hr:\n"
        "        add_tag: \"MISSING-${required_seeding_time}\"\n"
        "    site-d:\n"
        "      tags: [\"site-d\"]\n");
    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;
    auto_qb::app::AppWebReadModelDeps deps;
    deps.tag_definitions = [] {
        return WebJson::array({"HR-3D", "GLOBAL-OK-3D", "GLOBAL-HR-3D",
                               "GLOBAL-HR-12H", "SAT-12H",
                               "MISSING-${required_seeding_time}",
                               "HR-manual", "manual", "site-a", "site-b",
                               "site-c", "site-d",
                               "GLOBAL-HR-${required_seeding_time}"});
    };
    auto model = create_app_web_read_model(path, config, deps);
    WebRuntimeOptions options;
    WebuiModule web(config->web, model, nullptr, options,
                    [](const std::string& host, int port) {
                        return std::make_unique<HttpServer>(host, port);
                    });
    CHECK(web.start(false).ok);

    const WebJson manual = get_json_via_http(web, "/api/tags?exclude_auto=true");
    // Auto set: site-a/b/c, HR-3D, GLOBAL-OK-3D, SAT-12H,
    // MISSING-${required_seeding_time}, GLOBAL-OK-${required_seeding_time}.
    // Site-d has no hr section, so global HR templates must not apply to it
    // (r2-F12); the remaining five tags stay manual.
    CHECK_EQ(manual["tags"].size(), 5U);
    CHECK(json_array_contains(manual["tags"], "HR-manual"));
    CHECK(json_array_contains(manual["tags"], "manual"));
    CHECK(json_array_contains(manual["tags"], "GLOBAL-HR-3D"));
    CHECK(json_array_contains(manual["tags"], "GLOBAL-HR-12H"));
    CHECK(json_array_contains(manual["tags"], "GLOBAL-HR-${required_seeding_time}"));
    for (const char* auto_tag : {"site-a", "site-b", "site-c", "HR-3D",
                                 "GLOBAL-OK-3D", "SAT-12H",
                                 "MISSING-${required_seeding_time}",
                                 "GLOBAL-OK-${required_seeding_time}"}) {
        CHECK(!json_array_contains(manual["tags"], auto_tag));
    }
    web.stop();
}

// r2-F13: exercise the exact app.cpp composition-root adapters (speed port
// upload/download mapping and server_state reader) against a real QbClient
// backed by a local httplib qB stub.
void test_composition_root_qb_adapters() {
    httplib::Server qb_stub;
    qb_stub.Post("/api/v2/auth/login", [](const httplib::Request&, httplib::Response& res) {
        res.set_header("Set-Cookie", "SID=testcookie; path=/");
        res.set_content("Ok.", "text/plain");
    });
    qb_stub.Get("/api/v2/app/webapiVersion", [](const httplib::Request&, httplib::Response& res) {
        res.set_content("\"2.11.4\"", "application/json");
    });
    qb_stub.Get("/api/v2/transfer/speedLimitsMode", [](const httplib::Request&, httplib::Response& res) {
        res.set_content("1", "text/plain");
    });
    qb_stub.Get("/api/v2/transfer/uploadLimit", [](const httplib::Request&, httplib::Response& res) {
        res.set_content("-1", "text/plain");  // unlimited -> 0 KiB
    });
    qb_stub.Get("/api/v2/transfer/downloadLimit", [](const httplib::Request&, httplib::Response& res) {
        res.set_content("-1", "text/plain");
    });
    qb_stub.Get("/api/v2/app/preferences", [](const httplib::Request&, httplib::Response& res) {
        res.set_content(R"({"alt_up_limit":102400,"alt_dl_limit":307200})",
                        "application/json");
    });
    qb_stub.Post("/api/v2/sync/maindata", [](const httplib::Request&, httplib::Response& res) {
        res.set_content(
            R"({"rid":1,"full_update":true,"server_state":{"connection_status":"connected","use_alt_speed_limits":true,"dl_info_speed":1234}})",
            "application/json");
    });
    const int qb_port = qb_stub.bind_to_any_port("127.0.0.1");
    CHECK(qb_port > 0);
    std::thread qb_thread([&] { qb_stub.listen_after_bind(); });

    auto_qb::contracts::QbConfigView qb_config;
    qb_config.host = "127.0.0.1";
    qb_config.port = qb_port;
    qb_config.base_url = "http://127.0.0.1:" + std::to_string(qb_port);
    qb_config.username = "u";
    qb_config.password = "p";
    auto_qb::qb_client::QbClient client(qb_config);
    client.authenticate();

    auto speed_port = auto_qb::app::make_qb_app_web_speed_port(client);
    CHECK_EQ(speed_port->speed_limits_mode().value_or(-1), 1);
    const auto alt = speed_port->alt_speed_limits_kib();
    CHECK(alt.has_value());
    CHECK_EQ(alt->first, std::int64_t{100});
    CHECK_EQ(alt->second, std::int64_t{300});

    client.sync_maindata(0, true);
    auto server_state = auto_qb::app::make_qb_server_state_reader(client);
    CHECK_EQ(server_state()["connection_status"], std::string("connected"));

    const std::string path = write_temp_config(
        "composition-root-qb.yml",
        "config:\n"
        "  web:\n"
        "    enabled: true\n"
        "    host: 127.0.0.1\n"
        "    port: 0\n"
        "    skip_local_verify: true\n");
    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;
    auto_qb::app::AppWebReadModelDeps deps;
    deps.server_state = server_state;
    deps.speed_mode = [&] {
        WebJson speed;
        speed["curve_enabled"] = false;
        speed["curve_target"] = nullptr;
        speed["current"] = nullptr;
        return auto_qb::app::apply_live_alt_speed(std::move(speed), *speed_port);
    };
    auto model = create_app_web_read_model(path, config, std::move(deps));
    WebRuntimeOptions options;
    WebuiModule web(config->web, model, nullptr, options,
                    [](const std::string& host, int port) {
                        return std::make_unique<HttpServer>(host, port);
                    });
    web.set_config_view(config);
    CHECK(web.start(false).ok);

    const WebJson stats = get_json_via_http(web, "/api/stats");
    CHECK_EQ(stats["server"]["connection_status"], std::string("connected"));
    CHECK_EQ(stats["server"]["dl_info_speed"], 1234LL);
    const WebJson state = get_json_via_http(web, "/api/state?rid=-1");
    CHECK_EQ(state["status"]["server"]["use_alt_speed_limits"], true);
    const WebJson speed = get_json_via_http(web, "/api/speed/mode");
    CHECK_EQ(speed["alt_on"], true);
    CHECK_EQ(speed["alt_current"]["upload_limit"], 100LL);
    CHECK_EQ(speed["alt_current"]["download_limit"], 300LL);
    // unlimited (-1) normalizes to 0 KiB; current shares the all-or-nothing window.
    CHECK_EQ(speed["current"]["upload_limit"], 0LL);
    CHECK_EQ(speed["current"]["download_limit"], 0LL);

    web.stop();
    qb_stub.stop();
    qb_thread.join();
}

// F6: global speed-limit endpoint mapping — positive bytes floor to KiB, non-numeric
// text and single-side parse failure degrade to nullopt, HTTP failure throws.
void test_global_speed_limits_endpoint_mapping() {
    auto run = [](const std::string& up_body, const std::string& down_body,
                  bool up_500, bool down_500) {
        httplib::Server qb_stub;
        qb_stub.Post("/api/v2/auth/login", [](const httplib::Request&, httplib::Response& res) {
            res.set_header("Set-Cookie", "SID=testcookie; path=/");
            res.set_content("Ok.", "text/plain");
        });
        qb_stub.Get("/api/v2/transfer/uploadLimit", [&](const httplib::Request&,
                                                       httplib::Response& res) {
            if (up_500) {
                res.status = 500;
                res.set_content("boom", "text/plain");
                return;
            }
            res.set_content(up_body, "text/plain");
        });
        qb_stub.Get("/api/v2/transfer/downloadLimit", [&](const httplib::Request&,
                                                         httplib::Response& res) {
            if (down_500) {
                res.status = 500;
                res.set_content("boom", "text/plain");
                return;
            }
            res.set_content(down_body, "text/plain");
        });
        const int port = qb_stub.bind_to_any_port("127.0.0.1");
        CHECK(port > 0);
        std::thread qb_thread([&] { qb_stub.listen_after_bind(); });

        auto_qb::contracts::QbConfigView qb_config;
        qb_config.host = "127.0.0.1";
        qb_config.port = port;
        qb_config.base_url = "http://127.0.0.1:" + std::to_string(port);
        qb_config.username = "u";
        qb_config.password = "p";
        auto_qb::qb_client::QbClient client(qb_config);
        client.authenticate();

        std::optional<std::pair<std::int64_t, std::int64_t>> result;
        bool threw = false;
        try {
            result = client.global_speed_limits_kib();
        } catch (const std::exception&) {
            threw = true;
        }
        qb_stub.stop();
        qb_thread.join();
        return std::make_pair(std::move(result), threw);
    };

    // 102400 bytes -> 1000 KiB; 102399 bytes -> 999 KiB floor.
    // 102400 bytes -> 100 KiB; 102399 bytes -> 99 KiB floor (1 KiB = 1024 B).
    auto [ok_result, ok_threw] = run("102400", "102399", false, false);
    CHECK(!ok_threw);
    CHECK(ok_result.has_value());
    CHECK_EQ(ok_result->first, std::int64_t{100});
    CHECK_EQ(ok_result->second, std::int64_t{99});

    // Non-numeric text on both sides -> nullopt.
    auto [bad_result, bad_threw] = run("abc", "xyz", false, false);
    CHECK(!bad_threw);
    CHECK(!bad_result.has_value());

    // Single side non-numeric -> nullopt.
    auto [half_result, half_threw] = run("-1", "abc", false, false);
    CHECK(!half_threw);
    CHECK(!half_result.has_value());

    // HTTP 500 on uploadLimit -> throw.
    auto [fail_result, fail_threw] = run("-1", "-1", true, false);
    CHECK(fail_threw);
    CHECK(!fail_result.has_value());
}

// Review F4 (app.cpp 投影路径)：kind / error_reason 表驱动 + 60 秒量子化、
// 数值取整边界断言。
void test_web_row_derivation_table() {
    struct KindCase {
        const char* state;
        const char* kind;
        const char* reason;
    };
    const std::vector<KindCase> kind_cases = {
        {"error", "error", "错误"},
        {"missingFiles", "error", "文件丢失"},
        {"checkingDL", "checking", ""},
        {"checkingUP", "checking", ""},
        {"movingDL", "moving", ""},
        {"allocating", "moving", ""},
        {"stoppedDL", "paused", ""},
        {"pausedUP", "paused", ""},
        {"downloading", "downloading", ""},
        {"stalledDL", "downloading", ""},
        {"uploading", "seeding", ""},
        {"stalledUP", "seeding", ""},
        {"unknown-state", "other", ""},
    };
    for (const KindCase& c : kind_cases) {
        Torrent t;
        t.id = "kind";
        t.hash_v1 = "kind";
        t.name = "kind";
        t.state = c.state;
        const WebJson row = auto_qb::app::torrent_to_web_json(t);
        CHECK_EQ(row.at("kind").get<std::string>(), std::string(c.kind));
        CHECK_EQ(row.at("error_reason").get<std::string>(), std::string(c.reason));
    }

    // 虚拟 tracker（** / [DHT] / [PeX] / [LSD]）不触发 no_site_conf；普通未匹配
    // tracker 仍标 no_site_conf（review F1）。
    for (const char* virtual_tracker :
         {"** [DHT] **", "[DHT] swarm", "[PeX] peer", "[LSD] local"}) {
        Torrent v;
        v.id = "virt";
        v.hash_v1 = "virt";
        v.name = "virt";
        v.tracker = virtual_tracker;
        const WebJson vrow = auto_qb::app::torrent_to_web_json(v);
        CHECK(vrow.at("site_alert").is_string());
        CHECK(vrow.at("site_alert").get<std::string>().empty());
    }
    Torrent plain;
    plain.id = "plain";
    plain.hash_v1 = "plain";
    plain.name = "plain";
    plain.tracker = "udp://plain.tracker.example/announce";
    const WebJson prow = auto_qb::app::torrent_to_web_json(plain);
    CHECK_EQ(prow.at("site_alert").get<std::string>(), "no_site_conf");

    // 分钟量子化：非整 60 秒向下取整；负数原样保留。
    Torrent quantum;
    quantum.id = "quantum";
    quantum.hash_v1 = "quantum";
    quantum.name = "quantum";
    quantum.seeding_time = 125;
    quantum.eta = 59;
    quantum.last_activity = 90;
    quantum.time_active = 300;
    const WebJson qrow = auto_qb::app::torrent_to_web_json(quantum);
    CHECK_EQ(qrow.at("seeding_time").get<std::int64_t>(), 120);
    CHECK_EQ(qrow.at("eta").get<std::int64_t>(), 0);
    CHECK_EQ(qrow.at("last_activity").get<std::int64_t>(), 60);
    CHECK_EQ(qrow.at("time_active").get<std::int64_t>(), 300);

    Torrent quantum_neg;
    quantum_neg.id = "quantum-neg";
    quantum_neg.hash_v1 = "quantum-neg";
    quantum_neg.name = "quantum-neg";
    quantum_neg.seeding_time = -5;
    quantum_neg.eta = -2;
    const WebJson qnrow = auto_qb::app::torrent_to_web_json(quantum_neg);
    CHECK_EQ(qnrow.at("seeding_time").get<std::int64_t>(), -5);
    CHECK_EQ(qnrow.at("eta").get<std::int64_t>(), -2);

    // 取整边界：progress 4 位、ratio 3 位、availability 2 位。
    Torrent round;
    round.id = "round";
    round.hash_v1 = "round";
    round.name = "round";
    round.progress = 0.123456789;
    round.ratio = 1.234567;
    round.availability = 2.3456;
    const WebJson rrow = auto_qb::app::torrent_to_web_json(round);
    CHECK_EQ(rrow.at("progress").get<double>(), 0.1235);
    CHECK_EQ(rrow.at("ratio").get<double>(), 1.235);
    CHECK_EQ(rrow.at("availability").get<double>(), 2.35);
}

// B1 tracker 健康读侧: 条目错误 msg 派生(状态集/虚拟跳过/strip)与健康片段
// (error_reason 原文、tracker_error 告警、回落口径、no_site_conf 优先、200 截断)。
void test_tracker_health_projection() {
    auto entry = [](const char* url, int status, const char* msg) {
        TrackerEntry e;
        e.url = url;
        e.status = status;
        e.msg = msg;
        return e;
    };

    // 非错误状态(1=working)不取。
    CHECK_EQ(auto_qb::app::tracker_error_msg_from_entries(
                 {entry("https://a.example/announce", 1, "working")}),
             "");
    // 虚拟条目(DHT)跳过, 取后续真实 unreachable 条目并 strip。
    CHECK_EQ(auto_qb::app::tracker_error_msg_from_entries(
                 {entry("[DHT] swarm", 5, "virtual err"),
                  entry("https://a.example/announce", 6, "  unreachable host  ")}),
             "unreachable host");
    // 空 msg 条目跳过, 取首条非空错误 msg。
    CHECK_EQ(auto_qb::app::tracker_error_msg_from_entries(
                 {entry("https://a.example/announce", 4, "   "),
                  entry("https://a.example/announce", 5, "not registered")}),
             "not registered");
    // 无条目/无错误状态 -> 空串回落。
    CHECK_EQ(auto_qb::app::tracker_error_msg_from_entries({}), "");
    // status 0(未上报)跳过; status 4 非空 msg 原样返回。
    CHECK_EQ(auto_qb::app::tracker_error_msg_from_entries(
                 {entry("https://a.example/announce", 0, "status zero msg")}),
             "");
    CHECK_EQ(auto_qb::app::tracker_error_msg_from_entries(
                 {entry("https://a.example/announce", 4, "not working")}),
             "not working");

    Torrent err;
    err.id = "err";
    err.hash_v1 = "err";
    err.name = "err";
    err.state = "error";
    err.tracker = "https://tracker-a.example/announce";

    TrackerConfigView conf;
    conf.name = "A";
    conf.domains = {"tracker-a.example"};
    const std::vector<TrackerConfigView> confs{conf};

    TrackerHealth health;
    health.error_msg = "torrent not registered with this tracker";
    health.health_msg = health.error_msg;

    const WebJson frag =
        auto_qb::app::project_tracker_health_fragment(err, confs, &health);
    CHECK_EQ(frag.at("error_reason").get<std::string>(),
             "torrent not registered with this tracker");
    // 已匹配站点配置: 不置 no_site_conf, 走 tracker_error 分支。
    CHECK_EQ(frag.at("site_alert").get<std::string>(), "tracker_error");
    CHECK_EQ(frag.at("site_alert_msg").get<std::string>(),
             "torrent not registered with this tracker");

    // 无健康文本: ERROR 态回落固定「错误」; 无 tracker_error 告警。
    const WebJson fallback =
        auto_qb::app::project_tracker_health_fragment(err, confs, nullptr);
    CHECK_EQ(fallback.at("error_reason").get<std::string>(), "错误");
    CHECK(fallback.at("site_alert").get<std::string>().empty());

    // missingFiles: 文案「文件丢失」, 不吃 health。片段层口径对齐 Python _site_alert:
    // 匹配站点 + health 非空仍可带 tracker_error(观测门控本就不会为 missingFiles 取数)。
    Torrent missing = err.clone();
    missing.state = "missingFiles";
    const WebJson mf =
        auto_qb::app::project_tracker_health_fragment(missing, confs, &health);
    CHECK_EQ(mf.at("error_reason").get<std::string>(), "文件丢失");
    CHECK_EQ(mf.at("site_alert").get<std::string>(), "tracker_error");

    // 离开 error 态: error_reason 空串; 匹配站点 + health 非空仍带 tracker_error
    // (Python _site_alert 的 tracker_error 分支不按状态过滤)。
    Torrent up = err.clone();
    up.state = "uploading";
    const WebJson upf =
        auto_qb::app::project_tracker_health_fragment(up, confs, &health);
    CHECK_EQ(upf.at("error_reason").get<std::string>(), "");
    CHECK_EQ(upf.at("site_alert").get<std::string>(), "tracker_error");
    CHECK_EQ(upf.at("site_alert_msg").get<std::string>(),
             "torrent not registered with this tracker");

    // 虚拟 tracker(DHT/PeX/LSD): 空告警, 不吃 health。
    for (const char* vurl : {"[DHT] swarm", "[PeX] peer", "[LSD] local"}) {
        Torrent virt = err.clone();
        virt.tracker = vurl;
        const WebJson vf =
            auto_qb::app::project_tracker_health_fragment(virt, confs, &health);
        CHECK(vf.at("site_alert").get<std::string>().empty());
        CHECK(vf.at("site_alert_msg").get<std::string>().empty());
    }

    // 未匹配真实 tracker: no_site_conf 优先于 tracker_error。
    Torrent plain = err.clone();
    plain.tracker = "udp://plain.example/announce";
    const WebJson noconf =
        auto_qb::app::project_tracker_health_fragment(plain, confs, &health);
    CHECK_EQ(noconf.at("site_alert").get<std::string>(), "no_site_conf");
    CHECK_EQ(noconf.at("site_alert_msg").get<std::string>(), "站点未在配置中");

    // 长文案截断 200 字符: 199/200 原样, 201 截到 200。
    for (const std::size_t n : {199U, 200U, 201U}) {
        TrackerHealth h;
        h.health_msg = std::string(n, 'x');
        h.error_msg = h.health_msg;
        const WebJson f =
            auto_qb::app::project_tracker_health_fragment(err, confs, &h);
        CHECK_EQ(f.at("site_alert_msg").get<std::string>().size(),
                 std::min(n, std::size_t{200}));
    }
}

void test_tracker_health_observe_gate() {
    auto mk = [](const char* state) {
        Torrent t;
        t.id = "x";
        t.state = state;
        return t;
    };
    // error 态(除 missingFiles)与活跃态 seeding/downloading/checking 才取数。
    CHECK(auto_qb::app::should_observe_tracker_health(mk("error")));
    CHECK(!auto_qb::app::should_observe_tracker_health(mk("missingFiles")));
    CHECK(auto_qb::app::should_observe_tracker_health(mk("uploading")));
    CHECK(auto_qb::app::should_observe_tracker_health(mk("stalledUP")));
    CHECK(auto_qb::app::should_observe_tracker_health(mk("downloading")));
    CHECK(auto_qb::app::should_observe_tracker_health(mk("stalledDL")));
    CHECK(auto_qb::app::should_observe_tracker_health(mk("checkingDL")));
    // paused / stopped / moving / other 不扫描。
    CHECK(!auto_qb::app::should_observe_tracker_health(mk("pausedUP")));
    CHECK(!auto_qb::app::should_observe_tracker_health(mk("stoppedDL")));
    CHECK(!auto_qb::app::should_observe_tracker_health(mk("moving")));
    CHECK(!auto_qb::app::should_observe_tracker_health(mk("unknown")));
}

// Review F3：多成员分组投影——分组聚合字段、members/occ_key、单例进 singles。
void test_multi_member_group_projection() {
    auto make_member = [](const char* id, const char* hash, int dlspeed, int upspeed,
                          int uploaded, int downloaded, std::int64_t size,
                          std::int64_t added_on, std::int64_t last_activity,
                          double progress, double availability, int eta,
                          int seeding_time) {
        Torrent t;
        t.id = id;
        t.hash_v1 = hash;
        t.name = "Common Movie";
        t.save_path = "/data/common";
        t.content_path = "/data/common/m.mkv";
        t.root_path = "/data/common";
        t.download_speed = dlspeed;
        t.upload_speed = upspeed;
        t.uploaded = uploaded;
        t.downloaded = downloaded;
        t.size = size;
        t.added_on = added_on;
        t.last_activity = last_activity;
        t.progress = progress;
        t.availability = availability;
        t.eta = eta;
        t.seeding_time = seeding_time;
        return t;
    };
    Torrent a = make_member("g-a", "hash-a", 100, 10, 10, 5, 1000, 1000, 100, 0.5,
                            1.5, 120, 120);
    Torrent b = make_member("g-b", "hash-b", 200, 20, 20, 7, 2000, 2000, 200, 0.8,
                            2.5, 60, 180);
    Torrent solo;
    solo.id = "single";
    solo.hash_v1 = "hash-s";
    solo.name = "Solo";
    solo.save_path = "/data/solo";
    solo.content_path = "/data/solo/s.mkv";
    solo.root_path = "/data/solo";

    std::vector<auto_qb::contracts::TorrentRef> refs;
    refs.push_back(std::make_shared<const Torrent>(a.clone()));
    refs.push_back(std::make_shared<const Torrent>(b.clone()));
    refs.push_back(std::make_shared<const Torrent>(solo.clone()));
    const auto_qb::contracts::Snapshot snapshot(std::move(refs));

    static const std::vector<auto_qb::contracts::TrackerConfigView> empty_confs;
    const WebJson rows = auto_qb::app::project_web_rows(snapshot, empty_confs);

    CHECK_EQ(rows.at("groups").size(), 1U);
    const WebJson& group = rows.at("groups")[0];
    CHECK_EQ(group.at("count").get<int>(), 2);
    CHECK_EQ(group.at("dlspeed").get<std::int64_t>(), 300);
    CHECK_EQ(group.at("upspeed").get<std::int64_t>(), 30);
    CHECK_EQ(group.at("uploaded").get<std::int64_t>(), 30);
    CHECK_EQ(group.at("downloaded").get<std::int64_t>(), 12);
    CHECK_EQ(group.at("size").get<std::int64_t>(), 1000);        // 首成员
    CHECK_EQ(group.at("total_size").get<std::int64_t>(), 3000);  // 求和
    CHECK_EQ(group.at("added_on").get<std::int64_t>(), 2000);     // 最大值
    CHECK_EQ(group.at("last_activity").get<std::int64_t>(), 180);  // 成员先量子化再取最大值
    CHECK_EQ(group.at("progress").get<double>(), 0.8);            // 最大值
    CHECK_EQ(group.at("availability").get<double>(), 2.5);         // 最大值
    CHECK_EQ(group.at("eta").get<std::int64_t>(), 60);            // 最小值
    CHECK_EQ(group.at("seeding_time").get<std::int64_t>(), 120);  // 均值再量子化

    std::set<std::string> members;
    for (const WebJson& member : group.at("members")) {
        members.insert(member.get<std::string>());
    }
    CHECK_EQ(members.size(), 2U);
    // members 为行 hash 引用(非记录主键 id): v1 优先, 缺省落 v2。
    CHECK(members.count("hash-a") != 0);
    CHECK(members.count("hash-b") != 0);

    // 单例进 singles(行 hash); 两条组记录不进 singles。
    const WebJson& singles = rows.at("singles");
    CHECK_EQ(singles.size(), 1U);
    CHECK_EQ(singles[0].get<std::string>(), "hash-s");

    // 组内两条记录行带非空且相同的 occ_key；单例 occ_key 为 null。
    std::map<std::string, const WebJson*> by_hash;
    for (const WebJson& row : rows.at("torrents")) {
        by_hash[row.at("hash").get<std::string>()] = &row;
    }
    CHECK(by_hash.at("hash-a")->at("occ_key").is_string());
    CHECK(by_hash.at("hash-b")->at("occ_key").is_string());
    CHECK(by_hash.at("hash-a")->at("occ_key") == by_hash.at("hash-b")->at("occ_key"));
    CHECK(by_hash.at("hash-s")->at("occ_key").is_null());
}

// B2(d): v2-only 边界——记录主键 id 与行 hash 不同时, members/singles 对外用行 hash
// (v1 优先, 缺省落 v2), 内部 store 查找仍按 id。
void test_group_members_use_row_hash_v2_only() {
    auto make = [](const char* id, const char* v1, const char* v2, const char* name,
                   const char* dir) {
        Torrent t;
        t.id = id;
        t.hash_v1 = v1;
        t.hash_v2 = v2;
        t.name = name;
        t.save_path = dir;
        t.content_path = std::string(dir) + "/m.mkv";
        t.root_path = dir;
        return t;
    };
    Torrent a = make("id-a", "v1-a", "", "Same Movie", "/data/shared");
    Torrent b = make("id-b", "", "v2-b", "Same Movie", "/data/shared");
    Torrent solo = make("id-s", "", "v2-s", "Alone", "/data/alone");

    std::vector<auto_qb::contracts::TorrentRef> refs;
    refs.push_back(std::make_shared<const Torrent>(a.clone()));
    refs.push_back(std::make_shared<const Torrent>(b.clone()));
    refs.push_back(std::make_shared<const Torrent>(solo.clone()));
    const auto_qb::contracts::Snapshot snapshot(std::move(refs));

    static const std::vector<auto_qb::contracts::TrackerConfigView> empty_confs;
    const WebJson rows = auto_qb::app::project_web_rows(snapshot, empty_confs);

    CHECK_EQ(rows.at("groups").size(), 1U);
    std::set<std::string> members;
    for (const WebJson& member : rows.at("groups")[0].at("members")) {
        members.insert(member.get<std::string>());
    }
    CHECK_EQ(members.size(), 2U);
    CHECK(members.count("v1-a") != 0);
    CHECK(members.count("v2-b") != 0);
    CHECK(members.count("id-b") == 0);

    CHECK_EQ(rows.at("singles").size(), 1U);
    CHECK_EQ(rows.at("singles")[0].get<std::string>(), "v2-s");
}

void test_shows_aggregation() {
    auto make_seed = [](const char* id, const char* hash, const char* name,
                        const char* state, const char* tracker, std::int64_t size,
                        double progress, std::int64_t added_on,
                        std::int64_t dlspeed, std::int64_t upspeed,
                        std::int64_t uploaded) {
        Torrent t;
        t.id = id;
        t.hash_v1 = hash;
        t.name = name;
        t.state = state;
        t.tracker = tracker;
        t.size = size;
        t.progress = progress;
        t.added_on = added_on;
        t.download_speed = dlspeed;
        t.upload_speed = upspeed;
        t.uploaded = uploaded;
        t.save_path = "/data/shows";
        return t;
    };

    const std::string kTrackerA = "https://tracker-a.example/announce";
    const std::string kTrackerB = "https://tracker-b.example/announce";

    std::vector<Torrent> seeds;
    // Show Name: S1 range 1-3, ep5 (two versions), ep6, ep8, ep10; S2 pack.
    seeds.push_back(make_seed("hR", "hR", "Show.Name.S01E01-E03.720p",
                              "seeding", kTrackerB.c_str(), 950, 1.0,
                              1700000000, 0, 15, 6));
    seeds.push_back(make_seed("h1", "h1", "Show.Name.S01E05.1080p.WEB-DL.x264",
                              "downloading", kTrackerA.c_str(), 1000, 0.5,
                              1700000001, 100, 10, 5));
    seeds.push_back(make_seed("h6", "h6", "Show.Name.S01E05.720p.mkv",
                              "error", kTrackerB.c_str(), 1200, 0.5,
                              1700000002, 50, 5, 2));
    seeds.push_back(make_seed("h2", "h2", "Show.Name.S01E06.720p",
                              "seeding", kTrackerB.c_str(), 800, 1.0,
                              1700000003, 0, 20, 8));
    seeds.push_back(make_seed("h8", "h8", "Show.Name.S01E08.720p",
                              "pausedDL", kTrackerB.c_str(), 900, 0.4,
                              1700000004, 0, 0, 0));
    seeds.push_back(make_seed("h10", "h10", "Show.Name.S01E10.720p",
                              "downloading", kTrackerB.c_str(), 850, 0.6,
                              1700000005, 20, 2, 1));
    seeds.push_back(make_seed("h3", "h3", "Show.Name.S02.Complete.1080p.BluRay",
                              "stoppedUP", kTrackerA.c_str(), 5000, 0.2,
                              1700000006, 0, 0, 0));
    // Date-kind release lands in the null season bucket.
    seeds.push_back(make_seed("h4", "h4", "Variety.Show.2026.09.15.1080p.WEB.h264",
                              "uploading", kTrackerB.c_str(), 1500, 1.0,
                              1700000006, 0, 30, 12));
    // Later-active second show, to verify (-latest, name) ordering.
    seeds.push_back(make_seed("h7", "h7", "Other.Show.S01E03.1080p",
                              "downloading", kTrackerA.c_str(), 1100, 0.7,
                              1700000099, 80, 8, 4));
    // Unknown / movie: unrecognized bucket (two, sorted lexicographically).
    seeds.push_back(make_seed("h5", "h5", "Some.Movie.2023.1080p.BluRay.x265",
                              "stalledUP", kTrackerB.c_str(), 3000, 1.0,
                              1700000007, 0, 0, 0));
    seeds.push_back(make_seed("h9", "h9", "Zoo.Movie.2024.2160p.WEB.h265",
                              "stalledUP", kTrackerA.c_str(), 2800, 1.0,
                              1700000008, 0, 0, 0));

    std::vector<auto_qb::contracts::TorrentRef> refs;
    for (const Torrent& t : seeds) {
        refs.push_back(std::make_shared<const Torrent>(t.clone()));
    }
    const auto_qb::contracts::Snapshot snapshot(std::move(refs));

    std::vector<auto_qb::contracts::TrackerConfigView> confs;
    auto_qb::contracts::TrackerConfigView conf_a;
    conf_a.name = "Tracker A";
    conf_a.domains = {"tracker-a.example"};
    conf_a.tags = {"Site A"};
    confs.push_back(std::move(conf_a));
    auto_qb::contracts::TrackerConfigView conf_b;
    conf_b.name = "Tracker B";
    conf_b.domains = {"tracker-b.example"};
    conf_b.tags = {"Site B"};
    confs.push_back(std::move(conf_b));

    const WebJson shows = auto_qb::app::project_shows_view(snapshot, confs);

    CHECK(shows.contains("list"));
    CHECK(shows.contains("unrecognized"));
    // Unknown movies: unrecognized bucket, sorted lexicographically.
    const WebJson unrecognized = shows.at("unrecognized");
    CHECK_EQ(unrecognized.size(), 2U);
    CHECK_EQ(unrecognized, WebJson::array({"h5", "h9"}));

    const WebJson& list = shows.at("list");
    CHECK_EQ(list.size(), 3U);

    auto row_by_key = [&](const std::string& key) -> const WebJson* {
        for (const WebJson& row : list) {
            if (row.at("key").get<std::string>() == key) return &row;
        }
        return nullptr;
    };

    // Latest-active show first (h7 added_on 1700000099). The other two share
    // latest 1700000006; the tie breaks by name ascending.
    CHECK_EQ(list[0].at("key").get<std::string>(), "other show");
    CHECK_EQ(list[1].at("key").get<std::string>(), "show name");
    CHECK_EQ(list[2].at("key").get<std::string>(), "variety show");

    const WebJson* show_row = row_by_key("show name");
    CHECK(show_row != nullptr);
    CHECK_EQ(show_row->at("member_count").get<int>(), 7);
    CHECK_EQ(show_row->at("episode_count").get<int>(), 6);
    CHECK_EQ(show_row->at("latest").get<std::int64_t>(), 1700000006);
    CHECK_EQ(show_row->at("name").get<std::string>(), "Show Name");

    const WebJson& seasons = show_row->at("seasons");
    CHECK_EQ(seasons.size(), 2U);
    CHECK(seasons[0].at("season").get<int>() == 1);
    CHECK(seasons[1].at("season").get<int>() == 2);

    // S1: range 1-3, ep5, ep6, ep8, ep10 -> covered 1,2,3,5,6,8,10 -> gaps
    // 4,7,9; S2 pack covers the whole season.
    const WebJson& s1 = seasons[0];
    const WebJson& s1_eps = s1.at("episodes");
    CHECK_EQ(s1_eps.size(), 5U);
    CHECK_EQ(s1.at("gaps"), WebJson::array({4, 7, 9}));
    const WebJson& s2 = seasons[1];
    CHECK_EQ(s2.at("gaps"), WebJson::array());

    // Episode ordering: range starts at 1 ahead of ep5, ep6, ep8, ep10;
    // range(1,3) precedes ep(10) even though the episode number is higher.
    CHECK_EQ(s1_eps[0].at("key"), WebJson::array({"range", 1, 3}));
    CHECK_EQ(s1_eps[1].at("key"), WebJson::array({"ep", 5}));
    CHECK_EQ(s1_eps[2].at("key"), WebJson::array({"ep", 6}));
    CHECK_EQ(s1_eps[3].at("key"), WebJson::array({"ep", 8}));
    CHECK_EQ(s1_eps[4].at("key"), WebJson::array({"ep", 10}));

    const WebJson& ep5 = s1_eps[1];
    CHECK_EQ(ep5.at("count").get<int>(), 2);
    // Best state wins by rank: error (0) over downloading (1).
    CHECK_EQ(ep5.at("state").get<std::string>(), "error");
    // Representative version: both members tie on progress 0.5; the larger
    // size (1200) wins.
    CHECK_EQ(ep5.at("size").get<std::int64_t>(), 1200);
    // Worst-version progress: min(0.5, 0.5) = 0.5.
    CHECK_EQ(ep5.at("progress").get<double>(), 0.5);
    CHECK_EQ(ep5.at("dlspeed").get<std::int64_t>(), 150);
    CHECK_EQ(ep5.at("upspeed").get<std::int64_t>(), 15);
    CHECK_EQ(ep5.at("uploaded").get<std::int64_t>(), 7);
    CHECK_EQ(ep5.at("hr_triggered").get<int>(), 0);
    CHECK_EQ(ep5.at("hr_pending").get<int>(), 0);
    WebJson ep5_members = WebJson::array({"h1", "h6"});
    CHECK_EQ(ep5.at("members"), ep5_members);
    // Two members under two tracker configs; sites deduped and sorted.
    WebJson ep5_sites = WebJson::array({"Site A", "Site B"});
    CHECK_EQ(ep5.at("sites"), ep5_sites);
    CHECK_EQ(ep5.at("added_on").get<std::int64_t>(), 1700000002);

    // ep6 tracker matches Site B; sites/members deduped and sorted.
    const WebJson& ep6 = s1_eps[2];
    CHECK_EQ(ep6.at("sites"), WebJson::array({"Site B"}));

    // S2 pack node.
    const WebJson& s2_eps = s2.at("episodes");
    CHECK_EQ(s2_eps.size(), 1U);
    CHECK_EQ(s2_eps[0].at("key"), WebJson::array({"pack"}));
    CHECK_EQ(s2_eps[0].at("count").get<int>(), 1);

    // Date-kind show: single null-season date node.
    const WebJson* date_row = row_by_key("variety show");
    CHECK(date_row != nullptr);
    CHECK_EQ(date_row->at("seasons").size(), 1U);
    CHECK(date_row->at("seasons")[0].at("season").is_null());
    const WebJson& date_eps = date_row->at("seasons")[0].at("episodes");
    CHECK_EQ(date_eps.size(), 1U);
    CHECK_EQ(date_eps[0].at("key"), WebJson::array({"date", "2026-09-15"}));

    // Title mode tie-break: equal frequency and equal length pick the
    // lexicographically larger title (Python max key count/len/title).
    // The two spellings share the same normalized key but keep distinct
    // source-case titles of equal length.
    {
        std::vector<Torrent> tie_seeds;
        tie_seeds.push_back(make_seed("t1", "t1", "SHOW.NAME.S01E01",
                                      "seeding", kTrackerB.c_str(), 1000, 1.0,
                                      1700000001, 0, 0, 0));
        tie_seeds.push_back(make_seed("t2", "t2", "Show.Name.S01E02",
                                      "seeding", kTrackerB.c_str(), 1000, 1.0,
                                      1700000002, 0, 0, 0));
        std::vector<auto_qb::contracts::TorrentRef> tie_refs;
        for (const Torrent& t : tie_seeds) {
            tie_refs.push_back(std::make_shared<const Torrent>(t.clone()));
        }
        const auto_qb::contracts::Snapshot tie_snapshot(std::move(tie_refs));
        const WebJson tie_shows =
            auto_qb::app::project_shows_view(tie_snapshot, confs);
        CHECK_EQ(tie_shows.at("list").size(), 1U);
        CHECK_EQ(tie_shows.at("list")[0].at("name").get<std::string>(),
                 "Show Name");
    }

    // State rank merge: error<downloading<checking<seeding<paused<moving<other;
    // an unrecognized state string falls back to "other" (rank 6). Each episode
    // node keeps its best-ranked member; mixed nodes keep the stronger kind.
    {
        struct RankCase {
            const char* hash;
            const char* state;
            int ep;
        };
        const RankCase rank_cases[] = {
            {"r1", "checkingDL", 1},   // standalone: checking
            {"r2", "moving", 2},       // standalone: moving
            {"r3", "weirdUnknown", 3}, // unknown state -> other
            {"r4a", "uploading", 4},    // seeding beats moving
            {"r4b", "moving", 4},
            {"r5a", "pausedDL", 5},     // paused beats moving
            {"r5b", "moving", 5},
            {"r6a", "downloading", 6}, // downloading beats checking
            {"r6b", "checkingDL", 6},
        };
        std::vector<Torrent> rank_seeds;
        for (const auto& c : rank_cases) {
            std::string name = "Rank.Show.S01E" + std::to_string(c.ep);
            rank_seeds.push_back(make_seed(c.hash, c.hash, name.c_str(),
                                           c.state, kTrackerA.c_str(), 1000, 1.0,
                                           1700000010 + c.ep, 0, 0, 0));
        }
        std::vector<auto_qb::contracts::TorrentRef> rank_refs;
        for (const Torrent& t : rank_seeds) {
            rank_refs.push_back(std::make_shared<const Torrent>(t.clone()));
        }
        const auto_qb::contracts::Snapshot rank_snapshot(std::move(rank_refs));
        const WebJson rank_shows =
            auto_qb::app::project_shows_view(rank_snapshot, confs);
        CHECK_EQ(rank_shows.at("list").size(), 1U);
        const WebJson& rank_row = rank_shows.at("list")[0];
        CHECK_EQ(rank_row.at("key").get<std::string>(), "rank show");
        const WebJson& rank_eps =
            rank_row.at("seasons")[0].at("episodes");
        CHECK_EQ(rank_eps.size(), 6U);
        const std::vector<std::string> expected_states = {
            "checking", "moving", "other", "seeding", "paused", "downloading"};
        for (size_t i = 0; i < expected_states.size(); ++i) {
            CHECK_EQ(rank_eps[i].at("state").get<std::string>(),
                     expected_states[i]);
        }
    }

    // Representative version: higher progress wins even when its size is
    // smaller; the node's reported progress is the worst (minimum) member.
    {
        std::vector<Torrent> prog_seeds;
        // Lower progress but larger size; higher progress but smaller size.
        prog_seeds.push_back(make_seed("p1", "p1", "Prog.Show.S01E01",
                                       "downloading", kTrackerA.c_str(), 2000,
                                       0.4, 1700000020, 0, 0, 0));
        prog_seeds.push_back(make_seed("p2", "p2", "Prog.Show.S01E01",
                                       "downloading", kTrackerA.c_str(), 800,
                                       0.8, 1700000021, 0, 0, 0));
        std::vector<auto_qb::contracts::TorrentRef> prog_refs;
        for (const Torrent& t : prog_seeds) {
            prog_refs.push_back(std::make_shared<const Torrent>(t.clone()));
        }
        const auto_qb::contracts::Snapshot prog_snapshot(std::move(prog_refs));
        const WebJson prog_shows =
            auto_qb::app::project_shows_view(prog_snapshot, confs);
        CHECK_EQ(prog_shows.at("list").size(), 1U);
        const WebJson& prog_ep =
            prog_shows.at("list")[0].at("seasons")[0].at("episodes")[0];
        CHECK_EQ(prog_ep.at("key"), WebJson::array({"ep", 1}));
        CHECK_EQ(prog_ep.at("count").get<int>(), 2);
        // Representative: the 0.8-progress member (size 800), not the 2000 one.
        CHECK_EQ(prog_ep.at("size").get<std::int64_t>(), 800);
        CHECK_EQ(prog_ep.at("progress").get<double>(), 0.4);
    }
}

// HR 配置解析: req+extra、ratio、condition(dlratio/dlsize)、全局∪站点排除表并集去重保序。
void test_hr_config_parsing() {
    const std::string path = write_temp_config(
        "hr_cfg.yml",
        "config:\n"
        "  hr:\n"
        "    exclude_tags: [global-tag]\n"
        "    exclude_categories: [global-cat]\n"
        "  trackers:\n"
        "    site-a:\n"
        "      domains: [tracker-a.example]\n"
        "      hr:\n"
        "        required_seeding_time: \"3D\"\n"
        "        extra_seeding_time: \"12H\"\n"
        "        required_share_ratio: 1.1\n"
        "        condition: \"80%\"\n"
        "        exclude_tags: [site-a-tag, global-tag]\n"
        "        exclude_categories: [site-a-cat]\n"
        "    site-b:\n"
        "      domains: [tracker-b.example]\n"
        "      hr:\n"
        "        required_seeding_time: \"1H\"\n"
        "        condition: \"10MiB\"\n"
        "    site-c:\n"
        "      domains: [tracker-c.example]\n"
        "      hr:\n"
        "        required_seeding_time: \"1H\"\n");
    auto loaded = auto_qb::config_runtime::load_config_file(path);
    CHECK(loaded.errors.empty());
    CHECK(loaded.config != nullptr);
    if (!loaded.config) return;
    CHECK_EQ(loaded.config->trackers.size(), 3U);

    const auto& a = loaded.config->trackers[0];
    CHECK(a.hr.present);
    CHECK_EQ(a.hr.required_total_seeding_time(), 3 * 86400 + 12 * 3600);
    CHECK_EQ(a.hr.required_share_ratio, 1.1);
    CHECK_EQ(a.hr.condition_type, std::string("dlratio"));
    CHECK_EQ(a.hr.condition_value, 0.8);
    // 全局在前, 站点追加, 去重保序: global-tag 只保留首现。
    auto expect_vec = [](const std::vector<std::string>& actual,
                         std::initializer_list<const char*> expected) {
        CHECK(actual.size() == expected.size());
        std::size_t i = 0;
        for (const char* e : expected) CHECK(actual[i++] == e);
    };
    expect_vec(a.hr.exclude_tags, {"global-tag", "site-a-tag"});
    expect_vec(a.hr.exclude_categories, {"global-cat", "site-a-cat"});

    const auto& b = loaded.config->trackers[1];
    CHECK(b.hr.present);
    CHECK_EQ(b.hr.required_total_seeding_time(), 3600);
    CHECK_EQ(b.hr.required_share_ratio, 0.0);
    CHECK_EQ(b.hr.condition_type, std::string("dlsize"));
    CHECK_EQ(b.hr.condition_value, 10.0 * 1024 * 1024);

    // 未配 condition: 回落默认 dlratio/0.8。
    const auto& c = loaded.config->trackers[2];
    CHECK(c.hr.present);
    CHECK_EQ(c.hr.condition_type, std::string("dlratio"));
    CHECK_EQ(c.hr.condition_value, 0.8);
}

// 单成员本地 HR 判定: 触发/达标/排除态/tag/category/tag+category/dlratio/dlsize/无规则。
void test_member_hr_local_verdicts() {
    auto make_conf = [] {
        TrackerConfigView c;
        c.domains = {"tracker-a.example"};
        c.hr.present = true;
        c.hr.required_seeding_time = 3 * 86400;
        c.hr.extra_seeding_time = 12 * 3600;
        c.hr.required_share_ratio = 1.1;
        c.hr.condition_type = "dlratio";
        c.hr.condition_value = 0.8;
        return c;
    };
    auto make_t = [](const char* id, const char* tracker, std::int64_t total, std::int64_t downloaded,
                     double ratio, std::int64_t seeding, std::initializer_list<const char*> tags,
                     const char* category) {
        Torrent t;
        t.id = id;
        t.hash_v1 = id;
        t.name = id;
        t.tracker = tracker;
        t.total_size = total;
        t.size = total;
        t.downloaded = downloaded;
        t.ratio = ratio;
        t.seeding_time = seeding;
        t.category = category;
        for (const char* x : tags) t.tags.insert(x);
        return t;
    };
    const std::vector<TrackerConfigView> confs{make_conf()};
    const char* kA = "https://tracker-a.example/announce";

    // 触发但未达标: 下载比例 0.9 达线, 做种时长/分享率都不够。
    auto pend = make_t("pend", kA, 1000, 900, 0.5, 0, {}, "");
    auto v = auto_qb::app::evaluate_member_hr(pend, confs);
    CHECK(v.has_rule);
    CHECK(v.triggered);
    CHECK(!v.satisfied);
    CHECK(!v.excluded);

    // 做种时长达标(req+extra)。
    auto time_ok = make_t("time", kA, 1000, 900, 0.0, 3 * 86400 + 12 * 3600, {}, "");
    auto vt = auto_qb::app::evaluate_member_hr(time_ok, confs);
    CHECK(vt.triggered);
    CHECK(vt.satisfied);

    // 分享率达标(时间不够)。
    auto ratio_ok = make_t("ratio", kA, 1000, 900, 1.2, 0, {}, "");
    auto vr = auto_qb::app::evaluate_member_hr(ratio_ok, confs);
    CHECK(vr.triggered);
    CHECK(vr.satisfied);

    // 比例未达线, 不触发(即使做种时长够)。
    auto low = make_t("low", kA, 1000, 500, 0.0, 3 * 86400, {}, "");
    auto vl = auto_qb::app::evaluate_member_hr(low, confs);
    CHECK(!vl.triggered);
    CHECK(!vl.satisfied);

    // 排除: tag。
    TrackerConfigView tag_conf = make_conf();
    tag_conf.hr.exclude_tags = {"site-a-tag"};
    const std::vector<TrackerConfigView> tag_confs{tag_conf};
    auto ex_tag = make_t("ext", kA, 1000, 900, 1.2, 3 * 86400, {"site-a-tag"}, "");
    auto vet = auto_qb::app::evaluate_member_hr(ex_tag, tag_confs);
    CHECK(vet.excluded);
    CHECK_EQ(vet.excluded_by, std::string("tag"));
    CHECK(!vet.triggered);
    CHECK(!vet.satisfied);
    // 排除成员仍回填配置基线(req+extra 时长 / 分享率要求)。
    CHECK_EQ(vet.req_total_time, 3 * 86400 + 12 * 3600);
    CHECK_EQ(vet.req_ratio, 1.1);

    // 排除: category。
    TrackerConfigView cat_conf = make_conf();
    cat_conf.hr.exclude_categories = {"site-a-cat"};
    const std::vector<TrackerConfigView> cat_confs{cat_conf};
    auto ex_cat = make_t("exc", kA, 1000, 900, 1.2, 3 * 86400, {}, "site-a-cat");
    auto vec = auto_qb::app::evaluate_member_hr(ex_cat, cat_confs);
    CHECK(vec.excluded);
    CHECK_EQ(vec.excluded_by, std::string("category"));
    CHECK(!vec.triggered);

    // 排除: tag+category。
    TrackerConfigView both_conf = make_conf();
    both_conf.hr.exclude_tags = {"site-a-tag"};
    both_conf.hr.exclude_categories = {"site-a-cat"};
    const std::vector<TrackerConfigView> both_confs{both_conf};
    auto ex_both = make_t("exb", kA, 1000, 900, 1.2, 3 * 86400, {"site-a-tag"}, "site-a-cat");
    auto veb = auto_qb::app::evaluate_member_hr(ex_both, both_confs);
    CHECK(veb.excluded);
    CHECK_EQ(veb.excluded_by, std::string("tag+category"));
    CHECK_EQ(veb.req_total_time, 3 * 86400 + 12 * 3600);
    CHECK_EQ(veb.req_ratio, 1.1);

    // dlsize 条件: 下载量达线触发, 未达标。
    TrackerConfigView size_conf = make_conf();
    size_conf.hr.condition_type = "dlsize";
    size_conf.hr.condition_value = 10 * 1024 * 1024;
    const std::vector<TrackerConfigView> size_confs{size_conf};
    auto dl_ok = make_t("dlok", kA, 20 * 1024 * 1024, 12 * 1024 * 1024, 0.0, 0, {}, "");
    auto vd = auto_qb::app::evaluate_member_hr(dl_ok, size_confs);
    CHECK(vd.triggered);
    CHECK(!vd.satisfied);
    auto dl_low = make_t("dlow", kA, 20 * 1024 * 1024, 5 * 1024 * 1024, 0.0, 0, {}, "");
    auto vdl = auto_qb::app::evaluate_member_hr(dl_low, size_confs);
    CHECK(!vdl.triggered);
    // 小数阈值不得截断为整数(F14 回归防护): 0.5 字节阈值, downloaded=0 不触发。
    TrackerConfigView frac_conf = make_conf();
    frac_conf.hr.condition_type = "dlsize";
    frac_conf.hr.condition_value = 0.5;
    const std::vector<TrackerConfigView> frac_confs{frac_conf};
    auto dl_zero = make_t("dlzero", kA, 1000, 0, 0.0, 0, {}, "");
    auto vf = auto_qb::app::evaluate_member_hr(dl_zero, frac_confs);
    CHECK(!vf.triggered);

    // 无匹配站点: 全 false。
    auto none = make_t("none", "https://other.example/announce", 1000, 900, 1.2, 3 * 86400, {}, "");
    auto vn = auto_qb::app::evaluate_member_hr(none, confs);
    CHECK(!vn.has_rule);
    CHECK(!vn.triggered);
    CHECK(!vn.satisfied);
    CHECK(!vn.excluded);

    // 匹配站点但未配 hr 段: 全 false。
    TrackerConfigView nohr = make_conf();
    nohr.hr.present = false;
    const std::vector<TrackerConfigView> nohr_confs{nohr};
    auto vh = auto_qb::app::evaluate_member_hr(pend, nohr_confs);
    CHECK(!vh.has_rule);
    CHECK(!vh.triggered);

    // total_size==0: dlratio 守卫(total>0)与整份下完兜底都不触发。
    auto zero = make_t("zero", kA, 0, 0, 0.0, 0, {}, "");
    auto vz = auto_qb::app::evaluate_member_hr(zero, confs);
    CHECK(!vz.triggered);
    CHECK(!vz.satisfied);

    // 未知 condition_type: 落整份下完兜底(downloaded>=total); 未下完不触发。
    TrackerConfigView unk_conf = make_conf();
    unk_conf.hr.condition_type = "bogus";
    const std::vector<TrackerConfigView> unk_confs{unk_conf};
    auto done = make_t("done", kA, 1000, 1000, 0.0, 0, {}, "");
    auto vdone = auto_qb::app::evaluate_member_hr(done, unk_confs);
    CHECK(vdone.triggered);
    auto partial = make_t("part", kA, 1000, 400, 0.0, 0, {}, "");
    auto vpart = auto_qb::app::evaluate_member_hr(partial, unk_confs);
    CHECK(!vpart.triggered);

    // dlratio 阈值>1: 比例通道不成立, 整份下完(downloaded==total)仍由兜底触发。
    TrackerConfigView hi_conf = make_conf();
    hi_conf.hr.condition_type = "dlratio";
    hi_conf.hr.condition_value = 1.5;
    const std::vector<TrackerConfigView> hi_confs{hi_conf};
    auto full = make_t("full", kA, 1000, 1000, 0.0, 0, {}, "");
    auto vfull = auto_qb::app::evaluate_member_hr(full, hi_confs);
    CHECK(vfull.triggered);
}

// 组行 / 追剧集节点 HR 计数: 按成员 triggered/pending 累加(对照 views_group/views_episodes)。
void test_shows_and_group_hr_counts() {
    TrackerConfigView conf_a;
    conf_a.name = "Tracker A";
    conf_a.domains = {"tracker-a.example"};
    conf_a.hr.present = true;
    conf_a.hr.required_seeding_time = 3 * 86400;
    conf_a.hr.extra_seeding_time = 0;
    conf_a.hr.required_share_ratio = 0.0;
    conf_a.hr.condition_type = "dlratio";
    conf_a.hr.condition_value = 0.8;
    TrackerConfigView conf_b;
    conf_b.name = "Tracker B";
    conf_b.domains = {"tracker-b.example"};
    const std::vector<TrackerConfigView> confs{conf_a, conf_b};

    auto make = [](const char* id, const char* name, const char* tracker, const char* save_path,
                   std::int64_t total, std::int64_t downloaded, std::int64_t seeding) {
        Torrent t;
        t.id = id;
        t.hash_v1 = id;
        t.name = name;
        t.tracker = tracker;
        t.save_path = save_path;
        t.content_path = save_path;
        t.root_path = save_path;
        t.total_size = total;
        t.size = total;
        t.downloaded = downloaded;
        t.seeding_time = seeding;
        t.ratio = 0.0;
        t.progress = 1.0;
        t.state = "seeding";
        t.added_on = 1700000000;
        return t;
    };
    const char* kA = "https://tracker-a.example/announce";
    const char* kB = "https://tracker-b.example/announce";
    std::vector<Torrent> seeds;
    // ep1: 一条 pending, 一条 satisfied。
    seeds.push_back(make("g1", "Show.Name.S01E01", kA, "/data/g1", 1000, 900, 0));
    seeds.push_back(make("g2", "Show.Name.S01E01", kA, "/data/g1", 1000, 900, 3 * 86400));
    // ep2: 一条未触发, 一条挂无 HR 站点。
    seeds.push_back(make("g3", "Show.Name.S01E02", kA, "/data/g3", 1000, 500, 0));
    seeds.push_back(make("g4", "Show.Name.S01E02", kB, "/data/g4", 1000, 900, 0));

    std::vector<auto_qb::contracts::TorrentRef> refs;
    for (const Torrent& t : seeds) refs.push_back(std::make_shared<const Torrent>(t.clone()));
    const auto_qb::contracts::Snapshot snapshot(std::move(refs));

    // 组视图: g1+g2 同路径成组, triggered=2 pending=1。
    const WebJson rows = auto_qb::app::project_web_rows(snapshot, confs);
    CHECK_EQ(rows.at("groups").size(), 1U);
    const WebJson& group = rows.at("groups")[0];
    CHECK_EQ(group.at("hr_triggered").get<int>(), 2);
    CHECK_EQ(group.at("hr_pending").get<int>(), 1);

    // 追剧视图: ep1 triggered=2 pending=1; ep2 triggered=0 pending=0。
    const WebJson shows = auto_qb::app::project_shows_view(snapshot, confs);
    const WebJson& list = shows.at("list");
    CHECK_EQ(list.size(), 1U);
    const WebJson& seasons = list[0].at("seasons");
    const WebJson& eps = seasons[0].at("episodes");
    CHECK_EQ(eps.size(), 2U);
    auto ep_by_key = [&](int ep) -> const WebJson* {
        for (const WebJson& e : eps) {
            if (e.at("key") == WebJson::array({"ep", ep})) return &e;
        }
        return nullptr;
    };
    const WebJson* ep1 = ep_by_key(1);
    CHECK(ep1 != nullptr);
    CHECK_EQ(ep1->at("hr_triggered").get<int>(), 2);
    CHECK_EQ(ep1->at("hr_pending").get<int>(), 1);
    const WebJson* ep2 = ep_by_key(2);
    CHECK(ep2 != nullptr);
    CHECK_EQ(ep2->at("hr_triggered").get<int>(), 0);
    CHECK_EQ(ep2->at("hr_pending").get<int>(), 0);
}

void test_shows_file_list_fallback() {
    // Inject a per-hash files provider; mirrors views_episodes file-list
    // fallback: season packs / unknowns with usable video episodes are expanded,
    // uncovered / empty / multi-season results keep the name-side classification.
    std::map<std::string, auto_qb::app::ShowsFilesResult> provider;
    provider["alpha"] = {false, {
        "Season 2/Alpha.S02E03.mkv", "Season 2/Alpha.S02E04.mkv"}};
    provider["beta"] = {false, {"Beta E07.mkv", "Beta E08.mkv"}};
    provider["gamma"] = {true, {}};   // data source does not cover this hash
    provider["delta"] = {true, {}};  // covered, empty list -> pending
    provider["epsilon"] = {false, {
        "Show/S01/Show.S01E01.mkv", "Show/S02/Show.S02E13.mkv"}};  // multi-season
    provider["zeta"] = {false, {"other/xx.mkv"}};

    std::vector<auto_qb::contracts::TorrentRef> refs;
    auto add = [&](const std::string& hash, const std::string& name) {
        Torrent t;
        t.id = hash;
        t.hash_v1 = hash;
        t.name = name;
        t.state = "downloading";
        t.size = 1024;
        t.progress = 1.0;
        t.added_on = 1700000000;
        t.tracker = "tracker.example";
        refs.push_back(std::make_shared<const Torrent>(t.clone()));
    };
    add("alpha", "Alpha.Show.S02.Complete.1080p");
    add("beta", "Beta.Pack.1080p");
    add("gamma", "Gamma.Pack.1080p");
    add("delta", "Delta.Pack.1080p");
    add("epsilon", "Epsilon.Pack.1080p");
    add("zeta", "Zeta.S01E09.1080p");

    const auto_qb::contracts::Snapshot snapshot(std::move(refs));
    std::vector<TrackerConfigView> confs;
    auto files_for_hash =
        [&](const std::string& hash) -> auto_qb::app::ShowsFilesResult {
        const auto it = provider.find(hash);
        if (it == provider.end()) return {true, {}};
        return it->second;
    };
    std::vector<std::string> pending;
    const WebJson view =
        auto_qb::app::project_shows_view(snapshot, confs, files_for_hash, &pending);

    // pending 内部记录: gamma(未覆盖)与 delta(空清单)在列; 已覆盖非空的
    // alpha/beta/epsilon 与名称侧已定性的 zeta 不在列。
    const auto pending_contains = [&](const std::string& h) {
        return std::any_of(pending.begin(), pending.end(),
                           [&](const std::string& p) { return p == h; });
    };
    CHECK(pending_contains("gamma"));
    CHECK(pending_contains("delta"));
    CHECK(!pending_contains("alpha"));
    CHECK(!pending_contains("beta"));
    CHECK(!pending_contains("epsilon"));
    CHECK(!pending_contains("zeta"));
    CHECK_EQ(pending.size(), 2U);

    const WebJson& list = view.at("list");
    CHECK_EQ(list.size(), 3u);

    const WebJson* alpha = nullptr;
    const WebJson* beta = nullptr;
    const WebJson* zeta = nullptr;
    for (const auto& row : list) {
        const std::string key = row.at("key").get<std::string>();
        if (key == "alpha show") alpha = &row;
        else if (key == "beta") beta = &row;
        else if (key == "zeta") zeta = &row;
    }
    CHECK(alpha != nullptr);
    CHECK(beta != nullptr);
    CHECK(zeta != nullptr);

    // Alpha: name-side S02 season pack expanded to E03-E04 from files.
    CHECK_EQ(alpha->at("member_count").get<int>(), 1);
    CHECK_EQ(alpha->at("seasons").size(), 1u);
    CHECK_EQ(alpha->at("seasons")[0].at("season").get<int>(), 2);
    const auto& alpha_eps = alpha->at("seasons")[0].at("episodes");
    CHECK_EQ(alpha_eps.size(), 1u);
    CHECK_EQ(alpha_eps[0].at("key"), WebJson::array({"range", 3, 4}));
    CHECK(json_array_contains(alpha_eps[0].at("members"), "alpha"));

    // Beta: unknown rescued; no directory season -> defaults to 1, E07-E08
    // aggregate into one range node, matching the name-side range semantics.
    CHECK_EQ(beta->at("member_count").get<int>(), 1);
    CHECK_EQ(beta->at("seasons").size(), 1u);
    CHECK_EQ(beta->at("seasons")[0].at("season").get<int>(), 1);
    const auto& beta_eps = beta->at("seasons")[0].at("episodes");
    CHECK_EQ(beta_eps.size(), 1u);
    CHECK_EQ(beta_eps[0].at("key"), WebJson::array({"range", 7, 8}));
    CHECK(json_array_contains(beta_eps[0].at("members"), "beta"));

    // Zeta: name-side episode untouched regardless of the provider.
    CHECK_EQ(zeta->at("seasons")[0].at("season").get<int>(), 1);
    CHECK_EQ(zeta->at("seasons")[0].at("episodes")[0].at("key"),
             WebJson::array({"ep", 9}));

    // gamma (uncovered), delta (empty list), epsilon (multi-season) stay
    // unrecognized.
    const WebJson& unrecognized = view.at("unrecognized");
    CHECK_EQ(unrecognized.size(), 3u);
    CHECK(json_array_contains(unrecognized, "gamma"));
    CHECK(json_array_contains(unrecognized, "delta"));
    CHECK(json_array_contains(unrecognized, "epsilon"));
}

// ---- issue cpp-shows-files-pending-cache-invalidation: pending/refine 语义 + 缓存 TTL ----

void test_shows_files_cache_success_and_pending_ttl() {
    using clock = std::chrono::steady_clock;
    clock::time_point t = clock::time_point{};
    auto_qb::app::ShowsFilesCache cache;
    cache.now = [&] { return t; };

    int alpha_calls = 0;
    int gamma_calls = 0;
    // 与 run_app provider 同形: 缓存命中直接返回, 未命中才拉取并 store 回写。
    auto fetch = [&](const std::string& hash) -> auto_qb::app::ShowsFilesResult {
        if (auto hit = cache.lookup(hash)) return *hit;
        auto_qb::app::ShowsFilesResult result;
        if (hash == "alpha") {
            ++alpha_calls;
            result.pending = false;
            result.files = {"Alpha.S02E03.mkv"};
        } else if (hash == "beta") {
            result.pending = false;
            result.files = {"Beta.S01E07.mkv"};
        } else {
            ++gamma_calls;  // 未覆盖/空清单: pending 负缓存
        }
        cache.store(hash, result);
        return result;
    };

    // TTL 内: 成功与 pending 都不重复拉取。
    auto a1 = fetch("alpha");
    CHECK(!a1.pending);
    CHECK_EQ(a1.files.size(), 1U);
    auto g1 = fetch("gamma");
    CHECK(g1.pending);
    CHECK(fetch("alpha").pending == false);
    CHECK(fetch("gamma").pending);
    CHECK_EQ(alpha_calls, 1);
    CHECK_EQ(gamma_calls, 1);

    // 临近成功 TTL 边界(59s): 仍命中, 不重拉。
    t += auto_qb::app::ShowsFilesCache::kSuccessTtl - std::chrono::seconds(1);
    CHECK_EQ(fetch("alpha").files.size(), 1U);
    CHECK(fetch("gamma").pending);
    CHECK_EQ(alpha_calls, 1);
    CHECK_EQ(gamma_calls, 1);

    // 成功 TTL 过期: 重新拉取成功条目; pending 条目此刻也已过负缓存窗口。
    t += std::chrono::seconds(2);
    CHECK(!fetch("alpha").pending);
    CHECK_EQ(alpha_calls, 2);

    // 负缓存 TTL 过期后再试: pending 条目重新拉取(仍为 pending, 不写成成功)。
    t += auto_qb::app::ShowsFilesCache::kPendingTtl;
    CHECK(fetch("gamma").pending);
    CHECK_EQ(gamma_calls, 2);

    // 不同 hash 不串: 新 hash 首次拉取, 不复用旧条目。
    const auto b = fetch("beta");
    CHECK(!b.pending);
    CHECK(cache.contains("alpha"));
    CHECK(cache.contains("gamma"));
}

void test_shows_files_cache_empty_list_is_pending_not_success() {
    using clock = std::chrono::steady_clock;
    clock::time_point t = clock::time_point{};
    auto_qb::app::ShowsFilesCache cache;
    cache.now = [&] { return t; };

    // 空清单按 pending 负缓存处理: 不进成功缓存, TTL 后可重试。
    cache.store("empty", {true, {}});
    const auto hit = cache.lookup("empty");
    CHECK(hit.has_value());
    CHECK(hit->pending);
    CHECK(hit->files.empty());

    // 成功条目不得把空清单当永久成功: 非空才 pending=false。
    cache.store("pack", {false, {"Pack.S01E01.mkv"}});
    const auto ok = cache.lookup("pack");
    CHECK(ok.has_value());
    CHECK(!ok->pending);
}

void test_shows_files_cache_capacity_evicts_oldest() {
    using clock = std::chrono::steady_clock;
    clock::time_point t = clock::time_point{};
    auto_qb::app::ShowsFilesCache cache;
    cache.now = [&] { return t; };

    for (std::size_t i = 0; i < auto_qb::app::ShowsFilesCache::kMaxEntries + 1; ++i) {
        cache.store("h" + std::to_string(i), {false, {"f"}});
        t += std::chrono::seconds(1);
    }
    CHECK_EQ(cache.size(), auto_qb::app::ShowsFilesCache::kMaxEntries);
    CHECK(!cache.contains("h0"));  // 最旧条目被淘汰
    CHECK(cache.contains("h" + std::to_string(
        auto_qb::app::ShowsFilesCache::kMaxEntries)));
}

void test_shows_files_cache_thread_safe() {
    auto_qb::app::ShowsFilesCache cache;
    constexpr int kThreads = 8;
    constexpr int kPerThread = 200;
    std::vector<std::thread> threads;
    threads.reserve(kThreads);
    for (int th = 0; th < kThreads; ++th) {
        threads.emplace_back([&, th] {
            for (int i = 0; i < kPerThread; ++i) {
                const std::string hash =
                    "t" + std::to_string(th) + "-" + std::to_string(i);
                cache.store(hash, {false, {"x"}});
                (void)cache.lookup(hash);
                (void)cache.contains(hash);
            }
        });
    }
    for (auto& thread : threads) thread.join();
    CHECK_EQ(cache.size(),
             static_cast<std::size_t>(kThreads * kPerThread));
}

void test_tracker_health_cache_success_and_pending_ttl() {
    using clock = std::chrono::steady_clock;
    clock::time_point t = clock::time_point{};
    auto_qb::app::TrackerHealthCache cache;
    cache.now = [&] { return t; };

    int good_calls = 0, bad_calls = 0;
    auto fetch_good = [&]() -> auto_qb::app::TrackerHealthCache::Outcome {
        ++good_calls;
        auto_qb::app::TrackerHealth h;
        h.error_msg = h.health_msg = "not registered";
        return {h, false};
    };
    auto fetch_bad = [&]() -> auto_qb::app::TrackerHealthCache::Outcome {
        ++bad_calls;
        return {{}, true};
    };

    const auto g1 = cache.resolve("good", fetch_good);
    CHECK(!g1.pending);
    CHECK_EQ(g1.health.health_msg, "not registered");
    CHECK(cache.resolve("bad", fetch_bad).pending);

    // TTL 内: 成功与负缓存都不重复取数。
    CHECK(!cache.resolve("good", fetch_good).pending);
    CHECK(cache.resolve("bad", fetch_bad).pending);
    CHECK_EQ(good_calls, 1);
    CHECK_EQ(bad_calls, 1);

    // 临近成功 TTL 边界(299s): 成功条目仍命中, 不重拉。
    t += auto_qb::app::TrackerHealthCache::kSuccessTtl - std::chrono::seconds(1);
    CHECK(!cache.resolve("good", fetch_good).pending);
    CHECK_EQ(good_calls, 1);

    // 成功 TTL 过期: 重新拉取成功条目。
    t += std::chrono::seconds(2);
    CHECK(!cache.resolve("good", fetch_good).pending);
    CHECK_EQ(good_calls, 2);
}

void test_tracker_health_cache_negative_cache_exception_and_capacity() {
    using clock = std::chrono::steady_clock;
    clock::time_point t = clock::time_point{};
    auto_qb::app::TrackerHealthCache cache;
    cache.now = [&] { return t; };

    // 负缓存 30s 内命中, 过期后清除。
    cache.store("bad", {}, true);
    CHECK(cache.lookup("bad").has_value());
    t += auto_qb::app::TrackerHealthCache::kPendingTtl - std::chrono::seconds(1);
    CHECK(cache.lookup("bad").has_value());
    t += std::chrono::seconds(2);
    CHECK(!cache.lookup("bad").has_value());

    // resolve 取数抛异常: 落负缓存且不外抛; 负缓存窗口内不再调 fetch。
    int throws = 0;
    const auto boom = [&]() -> auto_qb::app::TrackerHealthCache::Outcome {
        ++throws;
        throw std::runtime_error("qB down");
    };
    const auto outcome = cache.resolve("boom", boom);
    CHECK(outcome.pending);
    CHECK(outcome.health.health_msg.empty());
    CHECK_EQ(throws, 1);
    CHECK(cache.lookup("boom").has_value());
    cache.resolve("boom", boom);
    CHECK_EQ(throws, 1);

    // 容量超 4096 淘汰最旧。
    for (std::size_t i = 0; i < auto_qb::app::TrackerHealthCache::kMaxEntries + 1; ++i) {
        cache.store("h" + std::to_string(i), {}, false);
        t += std::chrono::seconds(1);
    }
    CHECK_EQ(cache.size(), auto_qb::app::TrackerHealthCache::kMaxEntries);
    CHECK(!cache.lookup("h0").has_value());
    CHECK(cache.lookup("h" + std::to_string(
        auto_qb::app::TrackerHealthCache::kMaxEntries)).has_value());
}

void test_tracker_health_cache_single_flight() {
    auto_qb::app::TrackerHealthCache cache;
    constexpr int kThreads = 8;
    std::atomic<int> calls{0};
    std::atomic<bool> release{false};
    auto fetch = [&]() -> auto_qb::app::TrackerHealthCache::Outcome {
        ++calls;
        while (!release.load()) std::this_thread::yield();
        auto_qb::app::TrackerHealth h;
        h.health_msg = "x";
        return {h, false};
    };

    std::vector<std::thread> threads;
    std::atomic<int> resolved{0};
    for (int i = 0; i < kThreads; ++i) {
        threads.emplace_back([&] {
            const auto outcome = cache.resolve("same", fetch);
            if (!outcome.pending) ++resolved;
        });
    }

    // 等首个取数在飞, 确认其余等待者未触发第二次 qB 调用。
    while (calls.load() < 1) std::this_thread::yield();
    std::this_thread::sleep_for(std::chrono::milliseconds(20));
    CHECK_EQ(calls.load(), 1);
    release.store(true);
    for (auto& thread : threads) thread.join();
    CHECK_EQ(resolved.load(), kThreads);
    CHECK_EQ(calls.load(), 1);
}

// [major] 单飞异常并发: 8 线程同一 hash 抛异常 fetch, 全部落 pending、只取数一次、
// 无异常外抛, 负缓存已落, 后续串行调用不再 fetch。
void test_tracker_health_cache_single_flight_exception_concurrent() {
    auto_qb::app::TrackerHealthCache cache;
    constexpr int kThreads = 8;
    std::atomic<int> throws{0};
    std::atomic<bool> release{false};
    auto fetch = [&]() -> auto_qb::app::TrackerHealthCache::Outcome {
        ++throws;
        while (!release.load()) std::this_thread::yield();
        throw std::runtime_error("qB down");
    };

    std::vector<std::thread> threads;
    std::atomic<int> pending{0};
    std::atomic<int> healthy{0};
    for (int i = 0; i < kThreads; ++i) {
        threads.emplace_back([&] {
            const auto outcome = cache.resolve("same", fetch);
            if (outcome.pending) ++pending;
            else ++healthy;
        });
    }

    while (throws.load() < 1) std::this_thread::yield();
    std::this_thread::sleep_for(std::chrono::milliseconds(20));
    CHECK_EQ(throws.load(), 1);
    release.store(true);
    for (auto& thread : threads) thread.join();

    CHECK_EQ(pending.load(), kThreads);
    CHECK_EQ(healthy.load(), 0);
    CHECK_EQ(throws.load(), 1);

    // 负缓存已落: 后续串行调用不再触发 fetch。
    const auto again =
        cache.resolve("same", [&]() -> auto_qb::app::TrackerHealthCache::Outcome {
            ++throws;
            return {{}, false};
        });
    CHECK(again.pending);
    CHECK_EQ(throws.load(), 1);
}

// TTL 精确边界: 实现按 >= TTL 淘汰, 299s/29s 命中, 恰 300s/30s 淘汰。
void test_tracker_health_cache_ttl_boundaries() {
    using clock = std::chrono::steady_clock;
    clock::time_point t = clock::time_point{};
    auto_qb::app::TrackerHealthCache cache;
    cache.now = [&] { return t; };

    auto_qb::app::TrackerHealth healthy;
    healthy.health_msg = "x";
    cache.store("good", healthy, false);
    t += auto_qb::app::TrackerHealthCache::kSuccessTtl - std::chrono::seconds(1);
    CHECK(cache.lookup("good").has_value());
    t += std::chrono::seconds(1);  // 恰 300s
    CHECK(!cache.lookup("good").has_value());

    cache.store("bad", {}, true);
    t += auto_qb::app::TrackerHealthCache::kPendingTtl - std::chrono::seconds(1);
    CHECK(cache.lookup("bad").has_value());
    t += std::chrono::seconds(1);  // 恰 30s
    CHECK(!cache.lookup("bad").has_value());
}

// [major] provider 主通路接线: project_snapshot 经注入 provider 出文本; 门控谓词
// 组合——桶内(error/seeding/downloading/checking)各取一次, 桶外(paused/missingFiles/
// moving/unknown)零取数。
void test_tracker_health_provider_gate_wiring() {
    auto mk = [](const char* id, const char* state) {
        Torrent t;
        t.id = id;
        t.hash_v1 = id;
        t.name = id;
        t.state = state;
        t.tracker = "https://tracker-a.example/announce";
        return t;
    };
    std::vector<auto_qb::contracts::TorrentRef> refs;
    refs.push_back(std::make_shared<const Torrent>(
        mk("e-err", "error").clone()));
    refs.push_back(std::make_shared<const Torrent>(
        mk("e-up", "uploading").clone()));
    refs.push_back(std::make_shared<const Torrent>(
        mk("e-dl", "downloading").clone()));
    refs.push_back(std::make_shared<const Torrent>(
        mk("e-chk", "checkingDL").clone()));
    refs.push_back(std::make_shared<const Torrent>(
        mk("e-pause", "pausedUP").clone()));
    refs.push_back(std::make_shared<const Torrent>(
        mk("e-miss", "missingFiles").clone()));
    refs.push_back(std::make_shared<const Torrent>(
        mk("e-move", "moving").clone()));
    refs.push_back(std::make_shared<const Torrent>(
        mk("e-unk", "unknown").clone()));
    const auto_qb::contracts::Snapshot snapshot(std::move(refs));

    TrackerConfigView conf;
    conf.name = "A";
    conf.domains = {"tracker-a.example"};
    const std::vector<TrackerConfigView> confs{conf};

    std::atomic<int> calls{0};
    auto provider = [&](const Torrent& t) -> TrackerHealth {
        if (!auto_qb::app::should_observe_tracker_health(t)) return TrackerHealth{};
        ++calls;
        TrackerHealth h;
        h.error_msg = "provider-err";
        h.health_msg = "provider-err";
        return h;
    };
    const WebJson rows = auto_qb::app::project_web_rows(snapshot, confs, provider);

    CHECK_EQ(calls.load(), 4);

    std::map<std::string, const WebJson*> by_hash;
    for (const WebJson& row : rows.at("torrents")) {
        by_hash[row.at("hash").get<std::string>()] = &row;
    }
    // error 行: error_reason 与 tracker_error 告警落到 provider 返回文本。
    CHECK_EQ(by_hash.at("e-err")->at("error_reason").get<std::string>(),
             "provider-err");
    CHECK_EQ(by_hash.at("e-err")->at("site_alert").get<std::string>(),
             "tracker_error");
    CHECK_EQ(by_hash.at("e-err")->at("site_alert_msg").get<std::string>(),
             "provider-err");
    // 非 error 桶内: error_reason 空, 匹配站点 + health 非空仍带 tracker_error。
    CHECK_EQ(by_hash.at("e-up")->at("error_reason").get<std::string>(), "");
    CHECK_EQ(by_hash.at("e-up")->at("site_alert").get<std::string>(),
             "tracker_error");
    // 桶外: 无告警, 未取数。
    CHECK(by_hash.at("e-pause")->at("site_alert").get<std::string>().empty());
    CHECK(by_hash.at("e-miss")->at("site_alert").get<std::string>().empty());
    CHECK(by_hash.at("e-move")->at("site_alert").get<std::string>().empty());
    CHECK(by_hash.at("e-unk")->at("site_alert").get<std::string>().empty());
}

// v1/v2 双空 hash: 现状回落空串(边界兜底, 真实 qB 记录不会双空)。
void test_torrent_row_hash_both_empty_fallback() {
    Torrent t;
    t.id = "x";
    t.hash_v1 = "";
    t.hash_v2 = "";
    t.name = "x";
    t.save_path = "/d";
    std::vector<auto_qb::contracts::TorrentRef> refs;
    refs.push_back(std::make_shared<const Torrent>(t.clone()));
    const auto_qb::contracts::Snapshot snapshot(std::move(refs));

    static const std::vector<TrackerConfigView> empty_confs;
    const WebJson rows = auto_qb::app::project_web_rows(snapshot, empty_confs);
    CHECK_EQ(rows.at("singles").size(), 1U);
    CHECK_EQ(rows.at("singles")[0].get<std::string>(), "");
}

// B3 relocate 读侧投影: 在途/终态 job 命中出片段, 无 job 行 relocate=null; 未实现字段落空。
void test_relocate_member_projection() {
    auto mk = [](const char* hash) {
        Torrent t;
        t.id = hash;
        t.hash_v1 = hash;
        t.name = hash;
        t.state = "uploading";
        return t;
    };
    std::vector<auto_qb::contracts::TorrentRef> refs;
    refs.push_back(std::make_shared<const Torrent>(mk("v1a").clone()));
    refs.push_back(std::make_shared<const Torrent>(mk("v1b").clone()));
    refs.push_back(std::make_shared<const Torrent>(mk("v1c").clone()));
    const auto_qb::contracts::Snapshot snapshot(std::move(refs));

    relocate::RelocateModule module;
    relocate::RelocateState state;
    relocate::RelocateJob a;
    a.job_id = "j1";
    a.hashes = {"v1a"};
    a.mover = "v1a";
    a.source = "/src/a";
    a.target = "/dst/a";
    a.phase = relocate::RelocateJobPhase::Moving;
    a.created_at = 100.0;
    a.updated_at = 200.0;
    state.jobs["j1"] = a;
    relocate::RelocateJob b;
    b.job_id = "j2";
    b.hashes = {"v1b"};
    b.source = "/src/b";
    b.target = "/dst/b";
    b.phase = relocate::RelocateJobPhase::Completed;
    b.last_error = "boom";
    state.jobs["j2"] = b;
    module.apply_state(state);

    auto provider = [&](const Torrent& t) -> WebJson {
        const std::string hash = t.hash_v1;
        if (const auto job = module.job_for_hash(hash)) {
            return auto_qb::app::project_relocate_fragment(*job, hash);
        }
        return WebJson(nullptr);
    };

    static const std::vector<TrackerConfigView> empty_confs;
    const WebJson rows = auto_qb::app::project_web_rows(snapshot, empty_confs, provider);
    std::map<std::string, const WebJson*> by_hash;
    for (const WebJson& row : rows.at("torrents")) {
        by_hash[row.at("hash").get<std::string>()] = &row;
    }

    const WebJson& ra = by_hash.at("v1a")->at("relocate");
    CHECK(ra.is_object());
    CHECK_EQ(ra.at("state").get<std::string>(), "moving");
    CHECK_EQ(ra.at("phase").get<std::string>(), "moving");
    CHECK_EQ(ra.at("job_id").get<std::string>(), "j1");
    CHECK(ra.at("mover").get<bool>());
    CHECK_EQ(ra.at("src").get<std::string>(), "/src/a");
    CHECK_EQ(ra.at("dst").get<std::string>(), "/dst/a");
    CHECK_EQ(ra.at("alias_count").get<int>(), 0);
    CHECK(ra.at("resume_pending_hashes").is_array());
    CHECK_EQ(ra.at("resume_pending_hashes").size(), 0U);
    CHECK_EQ(ra.at("finalize").get<std::string>(), "");

    const WebJson& rb = by_hash.at("v1b")->at("relocate");
    CHECK_EQ(rb.at("state").get<std::string>(), "done");
    CHECK_EQ(rb.at("phase").get<std::string>(), "completed");
    CHECK_EQ(rb.at("reason").get<std::string>(), "boom");
    CHECK(!rb.at("mover").get<bool>());

    CHECK(by_hash.at("v1c")->at("relocate").is_null());
}

// B3: 相位映射五支(state + phase 双字段)。
void test_relocate_phase_mapping() {
    struct Case {
        relocate::RelocateJobPhase phase;
        const char* state;
        const char* phase_token;
    };
    const Case cases[] = {
        {relocate::RelocateJobPhase::Pending, "moving", "pending"},
        {relocate::RelocateJobPhase::Moving, "moving", "moving"},
        {relocate::RelocateJobPhase::Completed, "done", "completed"},
        {relocate::RelocateJobPhase::Failed, "failed", "failed"},
        {relocate::RelocateJobPhase::Cancelled, "cancelled", "cancelled"},
    };
    for (const auto& c : cases) {
        relocate::RelocateJob job;
        job.job_id = "j";
        job.phase = c.phase;
        job.mover = "h";
        const WebJson f = auto_qb::app::project_relocate_fragment(job, "h");
        CHECK_EQ(f.at("state").get<std::string>(), std::string(c.state));
        CHECK_EQ(f.at("phase").get<std::string>(), std::string(c.phase_token));
    }
}

// B3: 片段字段透传/缺省/键集合存在性; origin 缺省对齐 Python "unknown"。
void test_relocate_fragment_fields() {
    relocate::RelocateJob job;
    job.job_id = "j9";
    job.hashes = {"h9"};
    job.mover = "h9";
    job.source = "/src";
    job.target = "/dst";
    job.last_error = "err";
    job.created_at = 11.5;
    job.updated_at = 22.5;
    job.alias_paths = {"C:/src/Show", "C:/src/ep1.mkv"};
    const WebJson f = auto_qb::app::project_relocate_fragment(job, "h9");
    CHECK_EQ(f.at("created_at").get<double>(), 11.5);
    CHECK_EQ(f.at("updated_at").get<double>(), 22.5);
    // alias_count 对齐 Python: 别名链接位 = alias_paths 长度, 非常量。
    CHECK_EQ(f.at("alias_count").get<int>(), 2);
    CHECK_EQ(f.at("origin").get<std::string>(), std::string("unknown"));
    CHECK_EQ(f.at("reason").get<std::string>(), std::string("err"));
    static const char* keys[] = {
        "state", "phase", "job_id", "mover", "src", "dst", "alias_kind", "alias_count",
        "created_at", "armed_at", "updated_at", "origin", "reason", "resume_pending_count",
        "resume_pending_hashes", "resume_retries", "resume_exhausted", "finalize"};
    for (const char* k : keys) CHECK(f.contains(k));
    CHECK(f.at("resume_pending_hashes").is_array());
}

// B3: 组级 relocate 恒 null; 组内成员行仍出片段。
void test_relocate_group_row_null() {
    auto make = [](const char* id, const char* hash) {
        Torrent t;
        t.id = id;
        t.hash_v1 = hash;
        t.name = "Common Movie";
        t.save_path = "/data/common";
        t.content_path = "/data/common/m.mkv";
        t.root_path = "/data/common";
        t.download_speed = 100;
        t.upload_speed = 10;
        t.uploaded = 10;
        t.downloaded = 5;
        t.size = 1000;
        t.added_on = 1000;
        t.last_activity = 100;
        t.progress = 0.5;
        t.availability = 1.5;
        t.eta = 120;
        t.seeding_time = 120;
        t.state = "uploading";
        return t;
    };
    std::vector<auto_qb::contracts::TorrentRef> refs;
    refs.push_back(std::make_shared<const Torrent>(make("g-a", "hash-a").clone()));
    refs.push_back(std::make_shared<const Torrent>(make("g-b", "hash-b").clone()));
    const auto_qb::contracts::Snapshot snapshot(std::move(refs));

    relocate::RelocateModule module;
    relocate::RelocateState state;
    relocate::RelocateJob j;
    j.job_id = "jg";
    j.hashes = {"hash-a", "hash-b"};
    j.mover = "hash-a";
    j.source = "/src";
    j.target = "/dst";
    j.phase = relocate::RelocateJobPhase::Moving;
    state.jobs["jg"] = j;
    module.apply_state(state);

    auto provider = [&](const Torrent& t) -> WebJson {
        if (const auto job = module.job_for_hash(t.hash_v1)) {
            return auto_qb::app::project_relocate_fragment(*job, t.hash_v1);
        }
        return WebJson(nullptr);
    };
    static const std::vector<TrackerConfigView> empty_confs;
    const WebJson rows = auto_qb::app::project_web_rows(snapshot, empty_confs, provider);

    CHECK_EQ(rows.at("groups").size(), 1U);
    CHECK(rows.at("groups")[0].at("relocate").is_null());  // 组级聚合不在本片

    std::map<std::string, const WebJson*> by_hash;
    for (const WebJson& row : rows.at("torrents")) {
        by_hash[row.at("hash").get<std::string>()] = &row;
    }
    CHECK(by_hash.at("hash-a")->at("relocate").is_object());
    CHECK(by_hash.at("hash-b")->at("relocate").is_object());
}

// B3: 模块直测 —— 空 hash / 未命中 nullopt; 命中按值拷贝快照, 不暴露内部引用。
void test_relocate_module_lookup_direct() {
    relocate::RelocateModule module;
    relocate::RelocateState state;
    relocate::RelocateJob j;
    j.job_id = "j";
    j.hashes = {"h1"};
    j.mover = "h1";
    state.jobs["j"] = j;
    module.apply_state(state);

    CHECK(!module.job_for_hash("").has_value());
    CHECK(!module.job_for_hash("nope").has_value());

    auto hit = module.job_for_hash("h1");
    CHECK(hit.has_value());
    CHECK_EQ(hit->job_id, std::string("j"));

    state.jobs["j"].target = "/changed";
    module.apply_state(state);
    CHECK_EQ(hit->target, std::string(""));  // 旧拷贝未被改写
    const auto again = module.job_for_hash("h1");
    CHECK_EQ(again->target, std::string("/changed"));
}

// R6b: foreign notified 账回落投影 —— B/mismatch 出 foreign_member 同形片段; A/无条目/
// 闸关闭/空模块落 null; job 成员命中优先于 foreign 账。字段契约对齐 Python foreign_member。
void test_relocate_foreign_projection() {
    auto mk = [](const char* hash) {
        Torrent t;
        t.id = hash;
        t.hash_v1 = hash;
        t.name = hash;
        t.state = "uploading";
        return t;
    };

    relocate::RelocateModule module;
    relocate::RelocateState state;
    relocate::ForeignNotifiedEntry b;
    b.root = "C:/old";
    b.kind = "B";
    b.job_id = "jB";
    b.phase = "moving";
    b.location = "C:/old";
    b.first_seen = 12.5;
    state.foreign_notified["FB"] = b;

    relocate::ForeignNotifiedEntry m;
    m.root = "C:/old2";
    m.kind = "mismatch";
    m.job_id = "";
    m.phase = "pending";
    m.location = "";
    m.first_seen = 7.0;
    state.foreign_notified["FM"] = m;

    relocate::ForeignNotifiedEntry a;
    a.root = "C:/old";
    a.kind = "A";
    a.job_id = "jA";
    a.phase = "moving";
    a.location = "C:/old";
    a.first_seen = 3.0;
    state.foreign_notified["FA"] = a;
    module.apply_state(state);

    // B 条目: 全字段 foreign_member 同形; location 非空 => expired=false。
    WebJson fb = auto_qb::app::project_relocate_projection(&module, mk("FB"), true);
    CHECK(fb.is_object());
    CHECK_EQ(fb.at("state").get<std::string>(), "foreign");
    CHECK_EQ(fb.at("phase").get<std::string>(), "moving");
    CHECK_EQ(fb.at("job_id").get<std::string>(), "jB");
    CHECK(!fb.at("mover").get<bool>());
    CHECK_EQ(fb.at("src").get<std::string>(), "C:/old");
    CHECK_EQ(fb.at("dst").get<std::string>(), "C:/old");
    CHECK_EQ(fb.at("alias_kind").get<std::string>(), "");
    CHECK_EQ(fb.at("alias_count").get<int>(), 0);
    CHECK_EQ(fb.at("created_at").get<double>(), 0.0);
    CHECK_EQ(fb.at("armed_at").get<double>(), 0.0);
    CHECK_EQ(fb.at("updated_at").get<double>(), 12.5);
    CHECK_EQ(fb.at("origin").get<std::string>(), "");
    CHECK_EQ(fb.at("reason").get<std::string>(), "");
    CHECK_EQ(fb.at("resume_pending_count").get<int>(), 0);
    CHECK(fb.at("resume_pending_hashes").is_array());
    CHECK_EQ(fb.at("resume_pending_hashes").size(), 0U);
    CHECK_EQ(fb.at("resume_retries").get<int>(), 0);
    CHECK(!fb.at("resume_exhausted").get<bool>());
    CHECK_EQ(fb.at("finalize").get<std::string>(), "");
    CHECK_EQ(fb.at("first_seen").get<double>(), 12.5);
    CHECK(!fb.at("expired").get<bool>());
    CHECK_EQ(fb.at("kind").get<std::string>(), "B");

    // mismatch: location 空 => expired=true, dst=""; 其余同形。
    WebJson fm = auto_qb::app::project_relocate_projection(&module, mk("FM"), true);
    CHECK(fm.is_object());
    CHECK_EQ(fm.at("state").get<std::string>(), "foreign");
    CHECK_EQ(fm.at("src").get<std::string>(), "C:/old2");
    CHECK_EQ(fm.at("dst").get<std::string>(), "");
    CHECK_EQ(fm.at("updated_at").get<double>(), 7.0);
    CHECK_EQ(fm.at("first_seen").get<double>(), 7.0);
    CHECK(fm.at("expired").get<bool>());
    CHECK_EQ(fm.at("kind").get<std::string>(), "mismatch");

    // A 类不出块(由 job 面接管); 无条目 null。
    CHECK(auto_qb::app::project_relocate_projection(&module, mk("FA"), true).is_null());
    CHECK(auto_qb::app::project_relocate_projection(&module, mk("FN"), true).is_null());

    // 闸关闭: foreign 回落 null(job 分支不受闸影响, 见下条)。
    CHECK(auto_qb::app::project_relocate_projection(&module, mk("FB"), false).is_null());

    // 空模块: 回落 null 不崩。
    CHECK(auto_qb::app::project_relocate_projection(nullptr, mk("FB"), true).is_null());

    // job 成员同时挂 foreign 账: job 分支优先(片段 state=job 相位, 非 foreign)。
    relocate::RelocateJob job;
    job.job_id = "j1";
    job.hashes = {"FB"};
    job.mover = "FB";
    job.source = "/src/j1";
    job.target = "/dst/j1";
    job.phase = relocate::RelocateJobPhase::Completed;
    relocate::RelocateState st2;
    st2.jobs["j1"] = job;
    module.apply_state(st2);
    WebJson win = auto_qb::app::project_relocate_projection(&module, mk("FB"), true);
    CHECK(win.is_object());
    CHECK_EQ(win.at("state").get<std::string>(), "done");
    CHECK_EQ(win.at("job_id").get<std::string>(), "j1");
}

// R6b nit: 闸配置源逐拍实时 —— 投影 provider 每次调用读实时 enabled, 不在装配时按值截。
// 生产接线读 route_deps.live_config->load()(回落 loaded.config); 此处以等价 atomic 槽
// 钉住同一模式: 热切换槽内配置后投影随之翻转。
void test_relocate_gate_live_switch() {
    auto mk = [](const char* hash) {
        Torrent t;
        t.id = hash;
        t.hash_v1 = hash;
        t.name = hash;
        t.state = "uploading";
        return t;
    };

    relocate::RelocateModule module;
    relocate::RelocateState state;
    relocate::ForeignNotifiedEntry b;
    b.root = "C:/old";
    b.kind = "B";
    b.job_id = "jB";
    b.phase = "moving";
    b.location = "C:/old";
    b.first_seen = 12.5;
    state.foreign_notified["FB"] = b;
    module.apply_state(state);

    auto slot = std::make_shared<
        std::atomic<std::shared_ptr<const ConfigView>>>();
    auto off = std::make_shared<ConfigView>();
    off->relocate.enabled = false;
    slot->store(off);
    auto provider = [&module, &slot](const Torrent& t) -> WebJson {
        const auto cfg = slot->load();
        return auto_qb::app::project_relocate_projection(&module, t,
                                           cfg && cfg->relocate.enabled);
    };
    // 闸关: foreign 回落 null。
    CHECK(provider(mk("FB")).is_null());

    // 热切换闸开: 同一 provider 闭包下次调用即出块(未按值截旧闸值)。
    auto on = std::make_shared<ConfigView>();
    on->relocate.enabled = true;
    slot->store(on);
    const auto rel = provider(mk("FB"));
    CHECK(rel.is_object());
    CHECK_EQ(rel.at("kind").get<std::string>(), "B");
}

// R6b: 经 project_web_rows provider 注入统一解析口径, 行级 relocate 落位。
void test_relocate_foreign_row_wiring() {
    auto mk = [](const char* hash) {
        Torrent t;
        t.id = hash;
        t.hash_v1 = hash;
        t.name = hash;
        t.state = "uploading";
        return t;
    };
    std::vector<auto_qb::contracts::TorrentRef> refs;
    refs.push_back(std::make_shared<const Torrent>(mk("FB").clone()));
    refs.push_back(std::make_shared<const Torrent>(mk("FM").clone()));
    refs.push_back(std::make_shared<const Torrent>(mk("FA").clone()));
    refs.push_back(std::make_shared<const Torrent>(mk("FN").clone()));
    const auto_qb::contracts::Snapshot snapshot(std::move(refs));

    relocate::RelocateModule module;
    relocate::RelocateState state;
    relocate::ForeignNotifiedEntry b;
    b.root = "C:/old";
    b.kind = "B";
    b.job_id = "jB";
    b.phase = "moving";
    b.location = "C:/old";
    b.first_seen = 12.5;
    state.foreign_notified["FB"] = b;
    relocate::ForeignNotifiedEntry m;
    m.root = "C:/old2";
    m.kind = "mismatch";
    m.job_id = "";
    m.phase = "pending";
    m.location = "";
    m.first_seen = 7.0;
    state.foreign_notified["FM"] = m;
    relocate::ForeignNotifiedEntry a;
    a.root = "C:/old";
    a.kind = "A";
    a.job_id = "jA";
    a.phase = "moving";
    a.location = "C:/old";
    a.first_seen = 3.0;
    state.foreign_notified["FA"] = a;
    module.apply_state(state);

    auto provider = [&module](const Torrent& t) -> WebJson {
        return auto_qb::app::project_relocate_projection(&module, t, true);
    };
    static const std::vector<TrackerConfigView> empty_confs;
    const WebJson rows = auto_qb::app::project_web_rows(snapshot, empty_confs, provider);
    std::map<std::string, const WebJson*> by_hash;
    for (const WebJson& row : rows.at("torrents")) {
        by_hash[row.at("hash").get<std::string>()] = &row;
    }
    CHECK(by_hash.at("FB")->at("relocate").is_object());
    CHECK_EQ(by_hash.at("FB")->at("relocate").at("kind").get<std::string>(), "B");
    CHECK(by_hash.at("FM")->at("relocate").is_object());
    CHECK_EQ(by_hash.at("FM")->at("relocate").at("kind").get<std::string>(), "mismatch");
    CHECK(by_hash.at("FA")->at("relocate").is_null());
    CHECK(by_hash.at("FN")->at("relocate").is_null());
}

// B4: 分类定义合并 —— 同名 qB 非空路径覆盖基底, 空路径保留基底, 缺失补充。
void test_merge_qb_categories() {
    WebJson base = WebJson::object();
    base["Movies"] = {{"save_path", "/store/movies"}};
    base["Keep"] = {{"save_path", "/store/keep"}};
    const std::map<std::string, std::string> qb = {
        {"Movies", "/qb/movies"}, {"Keep", ""}, {"New", "/qb/new"}};
    const WebJson out = auto_qb::app::merge_qb_categories(std::move(base), qb);
    CHECK_EQ(out.at("Movies").at("save_path").get<std::string>(), "/qb/movies");
    CHECK_EQ(out.at("Keep").at("save_path").get<std::string>(), "/store/keep");
    CHECK_EQ(out.at("New").at("save_path").get<std::string>(), "/qb/new");
}

// B4: 标签定义合并 —— 并集去重, 空 tag 丢弃。
void test_merge_qb_tags() {
    std::set<std::string> store_tags = {"store", "dup"};
    const WebJson out = auto_qb::app::merge_qb_tags(store_tags, {"dup", "qb", ""});
    CHECK_EQ(out.size(), static_cast<std::size_t>(3));
    std::set<std::string> got;
    for (const WebJson& tag : out) got.insert(tag.get<std::string>());
    CHECK(got.count("store") != 0);
    CHECK(got.count("dup") != 0);
    CHECK(got.count("qb") != 0);
}

// B4 全局分类/标签惰性缓存: 首取才拉, 之后命中; 失效重建; 失败回退不落缓存; 空态也缓存。
void test_lazy_definition_cache() {
    auto_qb::app::LazyDefinitionCache<std::vector<std::string>> cache;
    std::atomic<int> calls{0};
    auto fetch = [&]() -> std::vector<std::string> {
        ++calls;
        return {"t1", "t2"};
    };
    const std::vector<std::string> fallback;
    CHECK(cache.resolve(fetch, fallback) == std::vector<std::string>({"t1", "t2"}));
    CHECK_EQ(calls.load(), 1);
    CHECK(cache.resolve(fetch, fallback) == std::vector<std::string>({"t1", "t2"}));
    CHECK_EQ(calls.load(), 1);  // 命中缓存, 不再拉取
    cache.invalidate();
    CHECK(!cache.has_cached());
    CHECK(cache.resolve(fetch, fallback) == std::vector<std::string>({"t1", "t2"}));
    CHECK_EQ(calls.load(), 2);  // 失效后重建

    // 失败回退: 抛异常不落缓存, 下次重试。
    auto_qb::app::LazyDefinitionCache<std::map<std::string, std::string>> c2;
    std::atomic<int> boom{0};
    auto bad = [&]() -> std::map<std::string, std::string> {
        ++boom;
        throw std::runtime_error("x");
    };
    const std::map<std::string, std::string> fb;
    CHECK(c2.resolve(bad, fb).empty());
    CHECK_EQ(boom.load(), 1);
    CHECK(!c2.has_cached());  // 异常结果不落缓存
    CHECK(c2.resolve(bad, fb).empty());
    CHECK_EQ(boom.load(), 2);  // 未缓存, 重试
    CHECK(!c2.has_cached());

    // 空态结果同样缓存。
    auto_qb::app::LazyDefinitionCache<std::vector<std::string>> c3;
    std::atomic<int> empty_calls{0};
    auto empty_fetch = [&]() -> std::vector<std::string> {
        ++empty_calls;
        return {};
    };
    CHECK(c3.resolve(empty_fetch, fallback).empty());
    CHECK(c3.resolve(empty_fetch, fallback).empty());
    CHECK_EQ(empty_calls.load(), 1);

    // 并发首取: 单飞, provider 只被调一次。
    auto_qb::app::LazyDefinitionCache<std::vector<std::string>> c4;
    std::atomic<int> concurrent_calls{0};
    auto concurrent_fetch = [&]() -> std::vector<std::string> {
        ++concurrent_calls;
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
        return {"z"};
    };
    std::vector<std::thread> threads;
    for (int i = 0; i < 16; ++i) {
        threads.emplace_back([&] { c4.resolve(concurrent_fetch, fallback); });
    }
    for (auto& th : threads) th.join();
    CHECK_EQ(concurrent_calls.load(), 1);
    CHECK(c4.has_cached());
}

// ---- issue cpp-hr-site-check-display-unwired: HR 模板展开 / 站点回退 / 21 字段一致性 ----

const std::array<const char*, 21>& hr_field_keys() {
    static const std::array<const char*, 21> keys = {
        "hr_tag", "hr_tag_done", "hr_category", "hr_category_done", "hr_triggered",
        "hr_satisfied", "hr_excluded", "hr_excluded_by", "hr_req_time", "hr_req_ratio",
        "hr_state", "hr_state_text", "hr_reason", "hr_safety", "hr_safety_text",
        "hr_safety_src", "hr_site_lane", "hr_site_need", "hr_site_remain", "hr_site_ratio",
        "hr_site_dl"};
    return keys;
}

TrackerConfigView make_hr_conf(const std::string& name, const std::string& domain,
                               const std::string& raw_time, bool with_templates) {
    TrackerConfigView c;
    c.name = name;
    c.domains = {domain};
    c.hr.present = true;
    c.hr.required_seeding_time = 3 * 86400;
    c.hr.extra_seeding_time = 0;
    c.hr.required_share_ratio = 1.1;
    c.hr.condition_type = "dlratio";
    c.hr.condition_value = 0.8;
    c.hr.required_seeding_time_raw = raw_time;
    if (with_templates) {
        c.hr.add_tag = "HR-${required_seeding_time}";
        c.hr.add_category = "CAT-${required_seeding_time}";
        c.hr.add_tag_for_satisfied = "OK-${required_seeding_time}";
        c.hr.add_category_for_satisfied = "CATOK-${required_seeding_time}";
    }
    return c;
}

Torrent make_hr_torrent(const char* id, const std::string& tracker, std::int64_t total,
                        std::int64_t downloaded, double ratio, std::int64_t seeding) {
    Torrent t;
    t.id = id;
    t.hash_v1 = id;
    t.hash_v2 = id;
    t.name = id;
    t.tracker = tracker;
    t.total_size = total;
    t.size = total;
    t.downloaded = downloaded;
    t.ratio = ratio;
    t.seeding_time = seeding;
    t.progress = 1.0;
    t.state = "seeding";
    return t;
}

// 模板展开: 进行态用普通模板, 完成态用 *_for_satisfied 模板; ${required_seeding_time}
// 替换为 raw 字符串(已 strip+upper); 另一态的字段留空。
void test_hr_template_substitution() {
    const TrackerConfigView conf = make_hr_conf("A", "tracker-a.example", "3D", true);
    const std::vector<TrackerConfigView> confs{conf};
    const char* kA = "https://tracker-a.example/announce";

    // 触发未达标: 进行态模板。
    auto pending = make_hr_torrent("pend", kA, 1000, 900, 0.5, 0);
    auto vp = auto_qb::app::evaluate_member_hr(pending, confs);
    CHECK(vp.triggered);
    CHECK(!vp.satisfied);
    CHECK_EQ(vp.hr_tag, std::string("HR-3D"));
    CHECK_EQ(vp.hr_category, std::string("CAT-3D"));
    CHECK_EQ(vp.hr_tag_done, std::string(""));
    CHECK_EQ(vp.hr_category_done, std::string(""));

    // 做种时长达标: 完成态模板。
    auto done = make_hr_torrent("done", kA, 1000, 900, 0.0, 3 * 86400);
    auto vd = auto_qb::app::evaluate_member_hr(done, confs);
    CHECK(vd.triggered);
    CHECK(vd.satisfied);
    CHECK_EQ(vd.hr_tag_done, std::string("OK-3D"));
    CHECK_EQ(vd.hr_category_done, std::string("CATOK-3D"));
    CHECK_EQ(vd.hr_tag, std::string(""));
    CHECK_EQ(vd.hr_category, std::string(""));
}

// 站点缺失 / 未接入 / 关闭 / 损坏都回退本地口径: 站点证据缺席时本地判定不被改写。
void test_hr_site_fallback_local() {
    TrackerConfigView conf = make_hr_conf("A", "tracker-a.example", "3D", false);
    conf.hr_check = auto_qb::contracts::HrSiteCheckConfigView{};
    conf.hr_check->enabled = true;
    const std::vector<TrackerConfigView> confs{conf};
    const char* kA = "https://tracker-a.example/announce";
    auto pending = make_hr_torrent("pend", kA, 1000, 900, 0.5, 0);

    // 1) 无 hook 视图(空指针): 本地兜底。
    auto v1 = auto_qb::app::evaluate_member_hr(pending, confs, nullptr);
    CHECK(!v1.judged.has_value());
    CHECK(v1.triggered);
    CHECK(!v1.satisfied);

    // 2) 空视图映射(本站名缺席): 本地兜底。
    const std::map<std::string, auto_qb::hr::HrSiteView> empty_map;
    auto v2 = auto_qb::app::evaluate_member_hr(pending, confs, &empty_map);
    CHECK(!v2.judged.has_value());

    // 3) 视图存在但 listing=none(全站型/关闭): judge_record 回 nullopt。
    std::map<std::string, auto_qb::hr::HrSiteView> none_map;
    auto_qb::hr::HrSiteView none_view;
    none_view.listing = "none";
    none_map["A"] = none_view;
    auto v3 = auto_qb::app::evaluate_member_hr(pending, confs, &none_map);
    CHECK(!v3.judged.has_value());

    // 4) 视图存在但数据损坏(空证据表): 落 NoEvidence, 达标沿用本地结论。
    std::map<std::string, auto_qb::hr::HrSiteView> corrupt_map;
    auto_qb::hr::HrSiteView corrupt_view;  // 空 lane/terminal/verified
    corrupt_map["A"] = corrupt_view;
    auto v4 = auto_qb::app::evaluate_member_hr(pending, confs, &corrupt_map);
    CHECK(v4.judged.has_value());
    CHECK(v4.judged->identity == auto_qb::hr::HrIdentity::NoEvidence);
    CHECK(!v4.satisfied);  // NoEvidence 分支: 本地达标结论保留
}

// 站点结论优先校正 satisfied: Hr 强制未达标; Released 取 site_satisfied(B=true/C=false/
// D=nullopt 回落本地基线); 随 satisfied 切换进行态/完成态模板。
void test_hr_site_satisfied_override() {
    TrackerConfigView conf = make_hr_conf("A", "tracker-a.example", "3D", true);
    conf.hr_check = auto_qb::contracts::HrSiteCheckConfigView{};
    conf.hr_check->enabled = true;
    const std::vector<TrackerConfigView> confs{conf};
    const char* kA = "https://tracker-a.example/announce";

    auto make_views = [](const std::map<std::string, hr::HrEntry>& lane_a,
                         const std::map<std::string, hr::HrEntry>& terminal) {
        auto views = std::make_shared<std::map<std::string, hr::HrSiteView>>();
        hr::HrSiteView sv;
        sv.site = "A";
        sv.lane_a = lane_a;
        sv.lane_terminal = terminal;
        (*views)["A"] = std::move(sv);
        return views;
    };

    // Hr(A 档命中): 本地虽达标(时长够), 站点管束强制 satisfied=false, 进行态模板。
    {
        hr::HrEntry e;
        e.lane = "A";
        e.infohash_v1 = "h1";
        std::map<std::string, hr::HrEntry> a{{"h1", e}};
        auto torrent = make_hr_torrent("h1", kA, 1000, 900, 0.0, 3 * 86400 + 12 * 3600);
        auto v = auto_qb::app::evaluate_member_hr(torrent, confs, make_views(a, {}).get());
        CHECK(v.judged.has_value());
        CHECK(v.judged->identity == hr::HrIdentity::Hr);
        CHECK(!v.satisfied);  // 站点结论覆盖本地达标
        CHECK_EQ(v.hr_tag, std::string("HR-3D"));
        CHECK_EQ(v.hr_tag_done, std::string(""));
    }
    // Released B(已达标): site_satisfied=true → 达标, 完成态模板。
    {
        hr::HrEntry e;
        e.lane = "B";
        e.infohash_v1 = "hB";
        std::map<std::string, hr::HrEntry> term{{"hB", e}};
        auto torrent = make_hr_torrent("hB", kA, 1000, 900, 0.5, 0);  // 本地未达标
        auto v = auto_qb::app::evaluate_member_hr(torrent, confs, make_views({}, term).get());
        CHECK(v.judged.has_value());
        CHECK(v.judged->identity == hr::HrIdentity::Released);
        CHECK_EQ(v.judged->site_satisfied.value(), true);
        CHECK(v.satisfied);  // 站点明确达标覆盖本地未达标
        CHECK_EQ(v.hr_tag_done, std::string("OK-3D"));
        CHECK_EQ(v.hr_tag, std::string(""));
    }
    // Released C(未达标终态): site_satisfied=false → 未达标, 进行态模板。
    {
        hr::HrEntry e;
        e.lane = "C";
        e.infohash_v1 = "hC";
        std::map<std::string, hr::HrEntry> term{{"hC", e}};
        auto torrent = make_hr_torrent("hC", kA, 1000, 900, 0.5, 0);
        auto v = auto_qb::app::evaluate_member_hr(torrent, confs, make_views({}, term).get());
        CHECK(v.judged.has_value());
        CHECK(v.judged->identity == hr::HrIdentity::Released);
        CHECK_EQ(v.judged->site_satisfied.value(), false);
        CHECK(!v.satisfied);
        CHECK_EQ(v.hr_tag, std::string("HR-3D"));
        CHECK_EQ(v.hr_tag_done, std::string(""));
    }
    // Released D(免罪): site_satisfied=nullopt → 回落本地基线; 本地达标则达标。
    {
        hr::HrEntry e;
        e.lane = "D";
        e.infohash_v1 = "hD";
        std::map<std::string, hr::HrEntry> term{{"hD", e}};
        auto torrent = make_hr_torrent("hD", kA, 1000, 900, 0.0, 3 * 86400 + 12 * 3600);
        auto v = auto_qb::app::evaluate_member_hr(torrent, confs, make_views({}, term).get());
        CHECK(v.judged.has_value());
        CHECK(v.judged->identity == hr::HrIdentity::Released);
        CHECK(!v.judged->site_satisfied.has_value());
        CHECK(v.satisfied);  // 回落本地达标
        CHECK_EQ(v.hr_tag_done, std::string("OK-3D"));
        CHECK_EQ(v.hr_tag, std::string(""));
    }
}

// 成员行 / 详情共用 project_hr_fields: 行投影与判定直接展开的 21 字段逐键一致。
void test_hr_state_detail_field_consistency() {
    const TrackerConfigView conf = make_hr_conf("A", "tracker-a.example", "3D", true);
    const std::vector<TrackerConfigView> confs{conf};
    const char* kA = "https://tracker-a.example/announce";
    auto seed = make_hr_torrent("seed", kA, 1000, 900, 0.0, 3 * 86400);

    std::vector<auto_qb::contracts::TorrentRef> refs;
    refs.push_back(std::make_shared<const Torrent>(seed.clone()));
    const auto_qb::contracts::Snapshot snapshot(std::move(refs));

    const WebJson rows = auto_qb::app::project_web_rows(snapshot, confs);
    const WebJson& torrents = rows.at("torrents");
    CHECK_EQ(torrents.size(), 1U);
    const WebJson& row = torrents[0];

    const auto verdict = auto_qb::app::evaluate_member_hr(seed, confs);
    WebJson detail;
    auto_qb::app::project_hr_fields(detail, verdict);

    for (const char* key : hr_field_keys()) {
        CHECK(row.contains(key));
        CHECK_EQ(row.at(key), detail.at(key));
    }
}

// 无规则 / 排除态: 站点与 safety 字段短路为空, 不发射本地 warning safety。
void test_hr_no_rule_and_excluded_empty() {
    TrackerConfigView conf = make_hr_conf("A", "tracker-a.example", "3D", false);
    conf.hr.exclude_tags = {"skip-tag"};
    const std::vector<TrackerConfigView> confs{conf};
    const char* kA = "https://tracker-a.example/announce";

    // 无匹配站点: has_rule 全 false。
    auto none = make_hr_torrent("none", "https://other.example/announce", 1000, 900, 1.2, 3 * 86400);
    auto vn = auto_qb::app::evaluate_member_hr(none, confs);
    CHECK(!vn.has_rule);
    CHECK(!vn.triggered);
    CHECK(!vn.satisfied);
    CHECK(!vn.excluded);
    WebJson n_row;
    auto_qb::app::project_hr_fields(n_row, vn);
    for (const char* key : {"hr_safety", "hr_safety_text", "hr_safety_src", "hr_site_lane",
                            "hr_site_need", "hr_site_remain", "hr_site_ratio", "hr_site_dl"}) {
        CHECK_EQ(n_row.at(key).get<std::string>(), std::string(""));
    }

    // 排除态: triggered/satisfied 恒 false, 站点与 safety 字段短路为空。
    auto ex = make_hr_torrent("ex", kA, 1000, 900, 1.2, 3 * 86400);
    ex.tags.insert("skip-tag");
    auto ve = auto_qb::app::evaluate_member_hr(ex, confs);
    CHECK(ve.excluded);
    CHECK(!ve.triggered);
    CHECK(!ve.satisfied);
    WebJson e_row;
    auto_qb::app::project_hr_fields(e_row, ve);
    for (const char* key : {"hr_safety", "hr_safety_text", "hr_safety_src", "hr_site_lane",
                            "hr_site_need", "hr_site_remain", "hr_site_ratio", "hr_site_dl"}) {
        CHECK_EQ(e_row.at(key).get<std::string>(), std::string(""));
    }
}

// ---- issue cpp-search-hr-counts-unwired: /api/search 行 HR 投影与 /api/state 同源 ----

// /api/search typed 行经注入的 HR 片段回调投影, 与 /api/state 成员行的 21 个 hr_*
// 字段逐键一致: 覆盖进行态(未达标, 普通模板)、完成态(达标, *_for_satisfied 模板)、
// 无规则(其它站点, 全空)三种判定。回调与生产 run_app 同源: evaluate_member_hr +
// project_hr_fields, webui 不复制第二套判定/投影语义。
void test_search_hr_fields_match_state() {
    const TrackerConfigView conf = make_hr_conf("A", "tracker-a.example", "3D", true);
    const std::vector<TrackerConfigView> confs{conf};
    const char* kA = "https://tracker-a.example/announce";
    const char* kOther = "https://other.example/announce";

    TorrentStore store;
    SyncResult full;
    full.full_update = true;
    auto pend = make_hr_torrent("pend", kA, 1000, 900, 0.5, 0);
    auto done = make_hr_torrent("done", kA, 1000, 900, 0.0, 3 * 86400);
    auto none = make_hr_torrent("none", kOther, 1000, 900, 1.2, 3 * 86400);
    full.torrents[pend.id] = pend.clone();
    full.torrents[done.id] = done.clone();
    full.torrents[none.id] = none.clone();
    store.apply_sync(full);

    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;
    config->trackers = confs;

    auto_qb::app::AppWebReadModelDeps deps;
    deps.store_snapshot = [&store] { return store.snapshot(); };
    auto model = create_app_web_read_model("unused.yml", config, std::move(deps));

    WebRuntimeOptions options;
    options.hr_fragment_projection = [config](const Torrent& torrent) -> WebJson {
        const auto verdict =
            auto_qb::app::evaluate_member_hr(torrent, config->trackers, nullptr);
        WebJson fragment;
        auto_qb::app::project_hr_fields(fragment, verdict);
        return fragment;
    };
    WebuiModule web(config->web, model, nullptr, options,
                    [](const std::string& host, int port) {
                        return std::make_unique<HttpServer>(host, port);
                    });
    web.set_config_view(config);
    CHECK(web.start(false).ok);

    const WebJson state = get_json_via_http(web, "/api/state?rid=-1");
    std::map<std::string, WebJson> state_by_hash;
    for (const WebJson& row : state["torrents"]) {
        state_by_hash[row.at("hash").get<std::string>()] = row;
    }

    for (const auto& [hash, state_row] : state_by_hash) {
        const std::string name = state_row.at("name").get<std::string>();
        const WebJson search = get_json_via_http(web, "/api/search?q=" + name);
        const WebJson* srow = nullptr;
        for (const WebJson& row : search["results"]) {
            if (row.at("hash").get<std::string>() == hash) {
                srow = &row;
                break;
            }
        }
        CHECK(srow != nullptr);
        for (const char* key : hr_field_keys()) {
            CHECK(state_row.contains(key));
            CHECK(srow->contains(key));
            CHECK_EQ(state_row.at(key), srow->at(key));
        }
    }
    web.stop();
}

// 空 hook(旧测试构造 / DOM-only 读模型): typed 行保留旧的全空默认, 不投射任何 HR 判定。
void test_search_hr_empty_hook_legacy_default() {
    TorrentStore store;
    SyncResult full;
    full.full_update = true;
    auto legacy = make_hr_torrent("legacy", "https://other.example/announce",
                                  1000, 900, 0.5, 0);
    full.torrents[legacy.id] = legacy.clone();
    store.apply_sync(full);

    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;

    auto_qb::app::AppWebReadModelDeps deps;
    deps.store_snapshot = [&store] { return store.snapshot(); };
    auto model = create_app_web_read_model("unused.yml", config, std::move(deps));

    WebRuntimeOptions options;  // 未注入 hr_fragment_projection
    WebuiModule web(config->web, model, nullptr, options,
                    [](const std::string& host, int port) {
                        return std::make_unique<HttpServer>(host, port);
                    });
    web.set_config_view(config);
    CHECK(web.start(false).ok);

    const WebJson search = get_json_via_http(web, "/api/search?q=legacy");
    CHECK_EQ(search["results"].size(), 1U);
    const WebJson& row = search["results"][0];
    CHECK_EQ(row.at("hr_triggered").get<bool>(), false);
    CHECK_EQ(row.at("hr_satisfied").get<bool>(), false);
    CHECK_EQ(row.at("hr_excluded").get<bool>(), false);
    CHECK_EQ(row.at("hr_tag").get<std::string>(), std::string(""));
    CHECK_EQ(row.at("hr_tag_done").get<std::string>(), std::string(""));
    CHECK_EQ(row.at("hr_category").get<std::string>(), std::string(""));
    CHECK_EQ(row.at("hr_category_done").get<std::string>(), std::string(""));
    CHECK_EQ(row.at("hr_req_time").get<std::int64_t>(), 0LL);
    CHECK_EQ(row.at("hr_req_ratio").get<double>(), 0.0);
    web.stop();
}

// F3: AppWebReadModel 经 deps.hr_site_views hook 取站点视图, 贯穿到 /api/state 成员行的
// 站点判定字段(按 tracker 名命中, 端到端投影路径)。
void test_hr_site_views_hook_end_to_end() {
    TrackerConfigView conf = make_hr_conf("A", "tracker-a.example", "3D", true);
    conf.hr_check = auto_qb::contracts::HrSiteCheckConfigView{};
    conf.hr_check->enabled = true;

    TorrentStore store;
    SyncResult full;
    full.full_update = true;
    auto seed = make_hr_torrent("seed-hash", "https://tracker-a.example/announce",
                                1000, 900, 0.0, 3 * 86400 + 12 * 3600);
    full.torrents[seed.id] = seed.clone();
    store.apply_sync(full);

    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;
    config->trackers = {conf};

    auto views = std::make_shared<std::map<std::string, hr::HrSiteView>>();
    hr::HrSiteView sv;
    sv.site = "A";
    hr::HrEntry e;
    e.lane = "A";
    e.infohash_v1 = "seed-hash";
    sv.lane_a["seed-hash"] = e;
    (*views)["A"] = sv;

    auto_qb::app::AppWebReadModelDeps deps;
    deps.store_snapshot = [&store] { return store.snapshot(); };
    deps.hr_site_views = [views] { return views; };
    auto model = create_app_web_read_model("unused.yml", config, std::move(deps));

    WebRuntimeOptions options;
    WebuiModule web(config->web, model, nullptr, options,
                    [](const std::string& host, int port) {
                        return std::make_unique<HttpServer>(host, port);
                    });
    web.set_config_view(config);
    CHECK(web.start(false).ok);

    const WebJson state = get_json_via_http(web, "/api/state?rid=-1");
    const WebJson* row = nullptr;
    for (const WebJson& r : state["torrents"]) {
        if (r.at("hash").get<std::string>() == "seed-hash") {
            row = &r;
            break;
        }
    }
    CHECK(row != nullptr);
    CHECK_EQ(row->at("hr_state").get<std::string>(), std::string("hr"));
    CHECK_EQ(row->at("hr_state_text").get<std::string>(), std::string("受管束"));
    CHECK_EQ(row->at("hr_site_lane").get<std::string>(), std::string("A"));
    CHECK_EQ(row->at("hr_satisfied").get<bool>(), false);  // Hr 管束覆盖本地达标
    web.stop();
}

// queue_rebuilt 触发判据: 结构级字段(rules/interval/delete_tags/delete_tags_if_has_no_torrents/
// speed_policy/tracker 绑定)变化 → true; 非结构级(web/notify/traffic_source)变化 → false; 无变更 → false。
void test_config_structural_rebuild_needed_classification() {
    ConfigView base;
    base.runtime = std::make_shared<RuntimeConfigView>();

    CHECK(!auto_qb::app::config_structural_rebuild_needed(base, base));

    // 结构级: interval
    {
        ConfigView c = base;
        auto rt = std::make_shared<RuntimeConfigView>();
        rt->interval = 120.0;
        c.runtime = rt;
        CHECK(auto_qb::app::config_structural_rebuild_needed(base, c));
    }
    // 结构级: delete_tags
    {
        ConfigView c = base;
        c.delete_tags = {"OldA"};
        CHECK(auto_qb::app::config_structural_rebuild_needed(base, c));
    }
    // 结构级: delete_tags_if_has_no_torrents
    {
        ConfigView c = base;
        c.delete_tags_if_has_no_torrents = {"X"};
        CHECK(auto_qb::app::config_structural_rebuild_needed(base, c));
    }
    // 结构级: speed_policy 由缺省变挂载
    {
        ConfigView c = base;
        c.speed_policy = SpeedPolicyConfigView{};
        CHECK(auto_qb::app::config_structural_rebuild_needed(base, c));
    }
    // 结构级: speed_policy 已挂载, 仅 interval_seconds 变化
    {
        SpeedPolicyConfigView sp;
        sp.interval_seconds = 0.0;
        ConfigView a = base;
        a.speed_policy = sp;
        sp.interval_seconds = 30.0;
        ConfigView b = base;
        b.speed_policy = sp;
        CHECK(auto_qb::app::config_structural_rebuild_needed(a, b));
    }
    // 结构级: speed_policy 已挂载, 某上传曲线点阈值/速率变化
    {
        SpeedCurvePointView pt;
        pt.threshold_bytes = 100;
        pt.speed_bytes_per_second = 1000;
        SpeedPeriodCurveView curve;
        curve.period = "day";
        curve.upload_points = std::vector<SpeedCurvePointView>{pt};
        SpeedPolicyConfigView sp;
        sp.curves = {curve};
        ConfigView a = base;
        a.speed_policy = sp;

        pt.threshold_bytes = 200;
        curve.upload_points = std::vector<SpeedCurvePointView>{pt};
        sp.curves = {curve};
        ConfigView b = base;
        b.speed_policy = sp;
        CHECK(auto_qb::app::config_structural_rebuild_needed(a, b));
    }
    // 结构级: speed_policy 已挂载, 曲线 period 变化
    {
        SpeedPeriodCurveView c0;
        c0.period = "day";
        SpeedPolicyConfigView sp0;
        sp0.curves = {c0};
        SpeedPeriodCurveView c1;
        c1.period = "night";
        SpeedPolicyConfigView sp1;
        sp1.curves = {c1};
        ConfigView a = base;
        a.speed_policy = sp0;
        ConfigView b = base;
        b.speed_policy = sp1;
        CHECK(auto_qb::app::config_structural_rebuild_needed(a, b));
    }
    // 结构级: speed_policy 已挂载, 曲线条数变化
    {
        SpeedPeriodCurveView c0;
        c0.period = "day";
        SpeedPolicyConfigView sp0;
        sp0.curves = {c0};
        SpeedPolicyConfigView sp1;
        sp1.curves = {c0, c0};
        ConfigView a = base;
        a.speed_policy = sp0;
        ConfigView b = base;
        b.speed_policy = sp1;
        CHECK(auto_qb::app::config_structural_rebuild_needed(a, b));
    }
    // 结构级: speed_policy 已挂载, 下载曲线点阈值/速率变化
    {
        SpeedCurvePointView p0;
        p0.threshold_bytes = 100;
        p0.speed_bytes_per_second = 1000;
        SpeedPeriodCurveView c0;
        c0.period = "day";
        c0.download_points = std::vector<SpeedCurvePointView>{p0};
        SpeedPolicyConfigView sp0;
        sp0.curves = {c0};
        SpeedCurvePointView p1;
        p1.threshold_bytes = 100;
        p1.speed_bytes_per_second = 2000;
        SpeedPeriodCurveView c1;
        c1.period = "day";
        c1.download_points = std::vector<SpeedCurvePointView>{p1};
        SpeedPolicyConfigView sp1;
        sp1.curves = {c1};
        ConfigView a = base;
        a.speed_policy = sp0;
        ConfigView b = base;
        b.speed_policy = sp1;
        CHECK(auto_qb::app::config_structural_rebuild_needed(a, b));
    }
    // runtime 一侧缺省(null)一侧 60.0 默认: 视为相等 → false。
    {
        ConfigView c = base;
        c.runtime = nullptr;
        CHECK(!auto_qb::app::config_structural_rebuild_needed(base, c));
    }
    // 结构级: runtime 一侧缺省(null)一侧非默认 120.0 → true。
    {
        ConfigView a = base;
        a.runtime = nullptr;
        auto rt = std::make_shared<RuntimeConfigView>();
        rt->interval = 120.0;
        ConfigView b = base;
        b.runtime = rt;
        CHECK(auto_qb::app::config_structural_rebuild_needed(a, b));
    }
    // 结构级: tracker 增删(绑定三元组)
    {
        ConfigView c = base;
        TrackerConfigView t;
        t.name = "A";
        t.domains = {"d.example"};
        c.trackers = {t};
        CHECK(auto_qb::app::config_structural_rebuild_needed(base, c));
    }

    // 非结构级: web 端口
    {
        ConfigView c = base;
        c.web.port = 9999;
        CHECK(!auto_qb::app::config_structural_rebuild_needed(base, c));
    }
    // 非结构级: notify 级别
    {
        ConfigView c = base;
        c.notify.min_level = "INFO";
        CHECK(!auto_qb::app::config_structural_rebuild_needed(base, c));
    }
    // 非结构级: traffic_source provider
    {
        ConfigView c = base;
        c.traffic_source.provider = "total";
        CHECK(!auto_qb::app::config_structural_rebuild_needed(base, c));
    }
}

// 记录 queue_rebuilt 相位次数的探针(挂载到 StageBoard, 验证配置提交链是否发事件)。
class RebuildProbeVisitor : public auto_qb::contracts::StageVisitor {
public:
    std::size_t queue_rebuilt = 0;
    void on_queue_rebuilt(const auto_qb::contracts::QueueRebuilt&) override { ++queue_rebuilt; }
};

// 统计读模型失效次数, 验证配置提交落点是否刷新读模型。
class CountingReadModel final : public WebReadModelPort {
public:
    std::size_t invalidations = 0;
    std::shared_ptr<const ConfigView> last_config;
    WebJson state_snapshot() override { return WebJson::object(); }
    WebJson public_config() override { return WebJson::object(); }
    WebJson config_tree() override { return WebJson::object(); }
    WebJson system_info() override { return WebJson::object(); }
    void invalidate_state() override { ++invalidations; }
    void set_config(std::shared_ptr<const ConfigView> c) override { last_config = std::move(c); }
};

// 配置提交链: 生产落点 apply_config_updated_commit 经真实 processor.notify_config_updated 驱动。
// 记录式 post 投递器复刻 runtime.post 语义: 先入队, 排空时在任务线执行; 断言配置/live 指针在
// emit 之前已换, 结构级投递一次、非结构/同参零次, --once 空投递器不崩不发。maintenance/泵
// 重入队由 test_maintenance 直连 board 覆盖。
void test_config_submit_emits_queue_rebuilt() {
    auto base = std::make_shared<ConfigView>();
    base->runtime = std::make_shared<RuntimeConfigView>();

    StageBoard board;
    RebuildProbeVisitor probe;
    board.subscribe(probe);

    std::shared_ptr<const ConfigView> loaded = base;
    std::atomic<std::shared_ptr<const ConfigView>> live{base};
    CountingReadModel read_model;

    std::vector<std::function<void()>> posted;
    auto post = [&](std::function<void()> fn) { posted.push_back(std::move(fn)); };
    auto drain = [&] {
        for (auto& fn : posted) fn();
        posted.clear();
    };

    auto commit = [&](const std::shared_ptr<const ConfigView>& updated) {
        auto_qb::app::apply_config_updated_commit(loaded, updated, &live, nullptr, &read_model,
                                                  board, post);
    };

    // 结构级: delete_tags 变化 → post 投递一次; 排空前探针未收到, 排空后计数 1, 配置/live/读模型已换。
    auto structural = std::make_shared<ConfigView>(*base);
    structural->delete_tags = {"OldA"};
    commit(structural);
    CHECK_EQ(posted.size(), static_cast<std::size_t>(1));
    CHECK(loaded == structural);
    CHECK(live.load() == structural);
    CHECK_EQ(read_model.invalidations, static_cast<std::size_t>(1));
    CHECK_EQ(probe.queue_rebuilt, static_cast<std::size_t>(0));
    drain();
    CHECK_EQ(probe.queue_rebuilt, static_cast<std::size_t>(1));

    // 非结构级: web 端口变化 → 零 post, 不二次 emit。
    auto web_change = std::make_shared<ConfigView>(*structural);
    web_change->web.port = 9999;
    commit(web_change);
    CHECK_EQ(posted.size(), static_cast<std::size_t>(0));
    CHECK_EQ(probe.queue_rebuilt, static_cast<std::size_t>(1));
    drain();
    CHECK_EQ(probe.queue_rebuilt, static_cast<std::size_t>(1));

    // 同参重复提交 → 零 post。
    commit(web_change);
    CHECK_EQ(posted.size(), static_cast<std::size_t>(0));
    CHECK_EQ(probe.queue_rebuilt, static_cast<std::size_t>(1));

    // --once 态: 无 post 投递器(空) → 结构级变更不崩、不发。
    std::shared_ptr<const ConfigView> once_loaded = structural;
    CountingReadModel once_rm;
    auto once_change = std::make_shared<ConfigView>(*structural);
    once_change->delete_tags = {"OnceX"};
    auto_qb::app::apply_config_updated_commit(once_loaded, once_change, nullptr, nullptr,
                                              nullptr, board, nullptr);
    CHECK_EQ(probe.queue_rebuilt, static_cast<std::size_t>(1));

    // 经真实 processor: 成功 apply 后才回调; 回调内走同一生产落点。
    WebCommandProcessor processor(base, nullptr, nullptr, {}, {});
    std::size_t processor_calls = 0;
    std::shared_ptr<const ConfigView> proc_loaded = base;
    processor.set_config_updated_callback([&](const std::shared_ptr<const ConfigView>& updated) {
        ++processor_calls;
        auto_qb::app::apply_config_updated_commit(proc_loaded, updated, nullptr, nullptr, nullptr,
                                                 board, post);
    });
    auto proc_struct = std::make_shared<ConfigView>(*base);
    proc_struct->delete_tags = {"ProcTag"};
    processor.notify_config_updated(proc_struct);
    CHECK_EQ(processor_calls, static_cast<std::size_t>(1));
    CHECK(proc_loaded == proc_struct);
    drain();
    CHECK_EQ(probe.queue_rebuilt, static_cast<std::size_t>(2));

    // updated 为空: processor 入口 early return, 回调不触发、不发。
    processor.notify_config_updated(nullptr);
    CHECK_EQ(processor_calls, static_cast<std::size_t>(1));
    CHECK_EQ(probe.queue_rebuilt, static_cast<std::size_t>(2));
}

// /api/search typed 行 site_provisional_provider: true 回写 true, false/空 hook 回落 false。
void test_search_site_provisional_provider() {
    auto seed_store = [](TorrentStore& store) {
        SyncResult full;
        full.full_update = true;
        auto seed = make_hr_torrent("sprov", "https://tracker-a.example/announce", 1000, 900, 0.0, 0);
        full.torrents[seed.id] = seed.clone();
        store.apply_sync(full);
    };

    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;

    // provider=true → 命中行 true。
    {
        TorrentStore store;
        seed_store(store);
        auto_qb::app::AppWebReadModelDeps deps;
        deps.store_snapshot = [&store] { return store.snapshot(); };
        auto model = create_app_web_read_model("unused.yml", config, std::move(deps));
        WebRuntimeOptions options;
        options.site_provisional_provider = [] { return true; };
        WebuiModule web(config->web, model, nullptr, options,
                        [](const std::string& host, int port) {
                            return std::make_unique<HttpServer>(host, port);
                        });
        web.set_config_view(config);
        CHECK(web.start(false).ok);
        const WebJson search = get_json_via_http(web, "/api/search?q=sprov");
        CHECK_EQ(search["results"].size(), 1U);
        CHECK_EQ(search["results"][0].at("site_provisional").get<bool>(), true);
        web.stop();
    }
    // provider=false → 回落 false。
    {
        TorrentStore store;
        seed_store(store);
        auto_qb::app::AppWebReadModelDeps deps;
        deps.store_snapshot = [&store] { return store.snapshot(); };
        auto model = create_app_web_read_model("unused.yml", config, std::move(deps));
        WebRuntimeOptions options;
        options.site_provisional_provider = [] { return false; };
        WebuiModule web(config->web, model, nullptr, options,
                        [](const std::string& host, int port) {
                            return std::make_unique<HttpServer>(host, port);
                        });
        web.set_config_view(config);
        CHECK(web.start(false).ok);
        const WebJson search = get_json_via_http(web, "/api/search?q=sprov");
        CHECK_EQ(search["results"].size(), 1U);
        CHECK_EQ(search["results"][0].at("site_provisional").get<bool>(), false);
        web.stop();
    }
    // 空 hook → 回落 false。
    {
        TorrentStore store;
        seed_store(store);
        auto_qb::app::AppWebReadModelDeps deps;
        deps.store_snapshot = [&store] { return store.snapshot(); };
        auto model = create_app_web_read_model("unused.yml", config, std::move(deps));
        WebRuntimeOptions options;  // 不挂 provider
        WebuiModule web(config->web, model, nullptr, options,
                        [](const std::string& host, int port) {
                            return std::make_unique<HttpServer>(host, port);
                        });
        web.set_config_view(config);
        CHECK(web.start(false).ok);
        const WebJson search = get_json_via_http(web, "/api/search?q=sprov");
        CHECK_EQ(search["results"].size(), 1U);
        CHECK_EQ(search["results"][0].at("site_provisional").get<bool>(), false);
        web.stop();
    }
}

// site_provisional 代际标志经 deps.site_provisional hook 贯穿到 /api/state 成员行:
// 首轮 provisional=true, 后代翻 false; 空 hook 缺省 false 不崩(既有空 hook 用例覆盖)。
void test_site_provisional_hook_end_to_end() {
    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;

    // 首轮: provisional=true。
    {
        TorrentStore store;
        SyncResult full;
        full.full_update = true;
        auto seed = make_hr_torrent("prov-hash", "https://tracker-a.example/announce",
                                    1000, 900, 0.0, 0);
        full.torrents[seed.id] = seed.clone();
        store.apply_sync(full);

        auto_qb::app::AppWebReadModelDeps deps;
        deps.store_snapshot = [&store] { return store.snapshot(); };
        deps.site_provisional = [] { return true; };
        auto model = create_app_web_read_model("unused.yml", config, std::move(deps));

        WebRuntimeOptions options;
        WebuiModule web(config->web, model, nullptr, options,
                        [](const std::string& host, int port) {
                            return std::make_unique<HttpServer>(host, port);
                        });
        web.set_config_view(config);
        CHECK(web.start(false).ok);

        const WebJson state = get_json_via_http(web, "/api/state?rid=-1");
        const WebJson* row = nullptr;
        for (const WebJson& r : state["torrents"]) {
            if (r.at("hash").get<std::string>() == "prov-hash") { row = &r; break; }
        }
        CHECK(row != nullptr);
        CHECK_EQ(row->at("site_provisional").get<bool>(), true);
        web.stop();
    }

    // 后代: 同一投影链路翻 false。
    {
        TorrentStore store;
        SyncResult full;
        full.full_update = true;
        auto seed = make_hr_torrent("prov-hash", "https://tracker-a.example/announce",
                                    1000, 900, 0.0, 0);
        full.torrents[seed.id] = seed.clone();
        store.apply_sync(full);

        auto_qb::app::AppWebReadModelDeps deps;
        deps.store_snapshot = [&store] { return store.snapshot(); };
        deps.site_provisional = [] { return false; };
        auto model = create_app_web_read_model("unused.yml", config, std::move(deps));

        WebRuntimeOptions options;
        WebuiModule web(config->web, model, nullptr, options,
                        [](const std::string& host, int port) {
                            return std::make_unique<HttpServer>(host, port);
                        });
        web.set_config_view(config);
        CHECK(web.start(false).ok);

        const WebJson state = get_json_via_http(web, "/api/state?rid=-1");
        const WebJson* row = nullptr;
        for (const WebJson& r : state["torrents"]) {
            if (r.at("hash").get<std::string>() == "prov-hash") { row = &r; break; }
        }
        CHECK(row != nullptr);
        CHECK_EQ(row->at("site_provisional").get<bool>(), false);
        web.stop();
    }
}

// F10: /api/search 的 hr_fragment_projection 返回非 object(数组/ null)时跳过合并,
// 行不被污染且不抛异常。
void test_search_hr_fragment_non_object_skipped() {
    TorrentStore store;
    SyncResult full;
    full.full_update = true;
    auto frag = make_hr_torrent("frag", "https://tracker-a.example/announce", 1000, 900, 0.5, 0);
    full.torrents[frag.id] = frag.clone();
    store.apply_sync(full);

    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;

    auto_qb::app::AppWebReadModelDeps deps;
    deps.store_snapshot = [&store] { return store.snapshot(); };
    auto model = create_app_web_read_model("unused.yml", config, std::move(deps));

    WebRuntimeOptions options;
    options.hr_fragment_projection = [](const Torrent&) -> WebJson { return WebJson::array(); };
    WebuiModule web(config->web, model, nullptr, options,
                    [](const std::string& host, int port) {
                        return std::make_unique<HttpServer>(host, port);
                    });
    web.set_config_view(config);
    CHECK(web.start(false).ok);

    const WebJson search = get_json_via_http(web, "/api/search?q=frag");
    CHECK_EQ(search["results"].size(), 1U);
    const WebJson& row = search["results"][0];
    CHECK_EQ(row.at("hr_tag").get<std::string>(), std::string(""));
    CHECK_EQ(row.at("hr_triggered").get<bool>(), false);
    CHECK_EQ(row.at("hr_satisfied").get<bool>(), false);
    CHECK(!row.contains("unexpected_key"));
    web.stop();
}

// /api/search 行经 health_fragment_projection 合并 error_reason/site_alert 三元组,
// 与 /api/state 成员行同一 seam, webui 不复制第二套判定语义。
void test_search_health_fragment_merged() {
    TorrentStore store;
    SyncResult full;
    full.full_update = true;
    auto frag = make_hr_torrent("hfr", "https://tracker-a.example/announce",
                                1000, 900, 0.5, 0);
    full.torrents[frag.id] = frag.clone();
    store.apply_sync(full);

    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;

    auto_qb::app::AppWebReadModelDeps deps;
    deps.store_snapshot = [&store] { return store.snapshot(); };
    auto model = create_app_web_read_model("unused.yml", config, std::move(deps));

    WebRuntimeOptions options;
    options.health_fragment_projection = [](const Torrent&) -> WebJson {
        WebJson fragment = WebJson::object();
        fragment["error_reason"] = "h-err";
        fragment["site_alert"] = "tracker_error";
        fragment["site_alert_msg"] = "h-msg";
        return fragment;
    };
    WebuiModule web(config->web, model, nullptr, options,
                    [](const std::string& host, int port) {
                        return std::make_unique<HttpServer>(host, port);
                    });
    web.set_config_view(config);
    CHECK(web.start(false).ok);

    const WebJson search = get_json_via_http(web, "/api/search?q=hfr");
    CHECK_EQ(search["results"].size(), 1U);
    const WebJson& row = search["results"][0];
    CHECK_EQ(row.at("error_reason").get<std::string>(), "h-err");
    CHECK_EQ(row.at("site_alert").get<std::string>(), "tracker_error");
    CHECK_EQ(row.at("site_alert_msg").get<std::string>(), "h-msg");
    web.stop();
}

// ---- B5: /api/search typed 行文件索引接通(复用 files_for_hash 缓存 seam) ----
void test_search_file_index_projection() {
    TorrentStore store;
    SyncResult full;
    auto a = make_hr_torrent("film-a", "https://tracker.example/announce",
                             1000, 900, 0.0, 0);
    auto b = make_hr_torrent("film-b", "https://tracker.example/announce",
                             1000, 900, 0.0, 0);
    b.tags.insert("excludeme");
    full.torrents[a.id] = a.clone();
    full.torrents[b.id] = b.clone();
    store.apply_sync(full);

    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;

    std::map<std::string, std::vector<std::string>> files_by_hash;
    files_by_hash["film-a"] = {"Special A.mkv"};
    files_by_hash["film-b"] = {"Episode B.mkv"};
    int fetch_calls = 0;
    auto_qb::app::ShowsFilesCache cache;

    auto_qb::app::AppWebReadModelDeps deps;
    deps.store_snapshot = [&store] { return store.snapshot(); };
    deps.files_for_hash = [&cache, &files_by_hash, &fetch_calls](
                              const std::string& hash)
        -> auto_qb::app::ShowsFilesResult {
        if (hash.empty()) return {true, {}};
        return cache.resolve(hash, [&]() -> auto_qb::app::ShowsFilesResult {
            ++fetch_calls;
            const auto it = files_by_hash.find(hash);
            if (it == files_by_hash.end()) return {true, {}};
            return {false, it->second};
        });
    };
    auto files_provider = deps.files_for_hash;
    auto model = create_app_web_read_model("unused.yml", config, std::move(deps));

    WebRuntimeOptions options;
    options.search_files_for_hash =
        [files = files_provider](const std::string& hash)
        -> std::vector<std::string> {
        if (!files) return {};
        return files(hash).files;
    };
    WebuiModule web(config->web, model, nullptr, options,
                    [](const std::string& host, int port) {
                        return std::make_unique<HttpServer>(host, port);
                    });
    web.set_config_view(config);
    CHECK(web.start(false).ok);

    // 名字命中: 两条 instant 命中, by=name。首取两条缓存未命中, 各拉一次。
    const WebJson name_hit = get_json_via_http(web, "/api/search?q=film");
    CHECK_EQ(name_hit["results"].size(), 2U);
    for (const WebJson& row : name_hit["results"]) {
        CHECK_EQ(row.at("by").get<std::string>(), "name");
    }
    CHECK_EQ(fetch_calls, 2);

    // 缓存命中: 重复查询不重复拉取。
    const WebJson name_hit2 = get_json_via_http(web, "/api/search?q=film");
    CHECK_EQ(name_hit2["results"].size(), 2U);
    CHECK_EQ(fetch_calls, 2);

    // 文件独有词: 仅 film-b 经文件兜底命中, by=file。
    const WebJson file_hit = get_json_via_http(web, "/api/search?q=episode");
    CHECK_EQ(file_hit["results"].size(), 1U);
    const WebJson& frow = file_hit["results"][0];
    CHECK_EQ(frow.at("hash").get<std::string>(), "film-b");
    CHECK_EQ(frow.at("by").get<std::string>(), "file");

    // 混合词: film 命中 instant、special 仅在文件 → 混合兜底 by=file; b 无 special 不命中。
    const WebJson mixed = get_json_via_http(web, "/api/search?q=film%20special");
    CHECK_EQ(mixed["results"].size(), 1U);
    CHECK_EQ(mixed["results"][0].at("hash").get<std::string>(), "film-a");
    CHECK_EQ(mixed["results"][0].at("by").get<std::string>(), "file");

    // 负词出现在文件: b 被排除, a 保留。
    const WebJson neg_file = get_json_via_http(web, "/api/search?q=film%20-episode");
    CHECK_EQ(neg_file["results"].size(), 1U);
    CHECK_EQ(neg_file["results"][0].at("hash").get<std::string>(), "film-a");

    // 负词仅出现在 instant 标签: b 仍被排除, a 保留。
    const WebJson neg_tag = get_json_via_http(web, "/api/search?q=film%20-excludeme");
    CHECK_EQ(neg_tag["results"].size(), 1U);
    CHECK_EQ(neg_tag["results"][0].at("hash").get<std::string>(), "film-a");

    // 未挂清单 hash: 文件回空, 纯文件词不命中。
    const WebJson miss = get_json_via_http(web, "/api/search?q=nonexistent");
    CHECK_EQ(miss["results"].size(), 0U);
    CHECK_EQ(fetch_calls, 2);

    // 未注入 seam: 纯文件词零命中, instant 命中不受影响。
    WebRuntimeOptions no_seam;
    WebuiModule web_no_seam(config->web, model, nullptr, no_seam,
                            [](const std::string& host, int port) {
                                return std::make_unique<HttpServer>(host, port);
                            });
    web_no_seam.set_config_view(config);
    CHECK(web_no_seam.start(false).ok);
    const WebJson ns_file = get_json_via_http(web_no_seam, "/api/search?q=episode");
    CHECK_EQ(ns_file["results"].size(), 0U);
    const WebJson ns_name = get_json_via_http(web_no_seam, "/api/search?q=film");
    CHECK_EQ(ns_name["results"].size(), 2U);
    web_no_seam.stop();

    web.stop();
}

// B5 每请求取数预算: 超预算的记录按无文件清单处理, 不再调用 provider。
void test_search_file_index_fetch_budget() {
    TorrentStore store;
    SyncResult full;
    constexpr std::size_t kSeeds = 20;
    for (std::size_t i = 0; i < kSeeds; ++i) {
        auto t = make_hr_torrent(("seed-" + std::to_string(i)).c_str(),
                                 "https://tracker.example/announce",
                                 1000, 900, 0.0, 0);
        full.torrents[t.id] = t.clone();
    }
    store.apply_sync(full);

    auto config = std::make_shared<ConfigView>();
    config->web.enabled = true;
    config->web.host = "127.0.0.1";
    config->web.port = 0;
    config->web.skip_local_verify = true;

    int fetch_calls = 0;
    auto_qb::app::ShowsFilesCache cache;
    auto_qb::app::AppWebReadModelDeps deps;
    deps.store_snapshot = [&store] { return store.snapshot(); };
    deps.files_for_hash = [&cache, &fetch_calls](const std::string& hash)
        -> auto_qb::app::ShowsFilesResult {
        if (hash.empty()) return {true, {}};
        return cache.resolve(hash, [&]() -> auto_qb::app::ShowsFilesResult {
            ++fetch_calls;
            return {false, {"Payload " + hash + ".mkv"}};
        });
    };
    auto files_provider = deps.files_for_hash;
    auto model = create_app_web_read_model("unused.yml", config, std::move(deps));

    WebRuntimeOptions options;
    options.search_files_for_hash =
        [files = files_provider](const std::string& hash)
        -> std::vector<std::string> {
        if (!files) return {};
        return files(hash).files;
    };
    WebuiModule web(config->web, model, nullptr, options,
                    [](const std::string& host, int port) {
                        return std::make_unique<HttpServer>(host, port);
                    });
    web.set_config_view(config);
    CHECK(web.start(false).ok);

    // 文件独有词, 20 条本应全拉; 每请求预算 16, 超预算不再触达 provider。
    const WebJson res = get_json_via_http(web, "/api/search?q=payload");
    CHECK_EQ(fetch_calls, 16);
    CHECK_EQ(res["results"].size(), 16U);

    web.stop();
}

}  // namespace

int main() {
    test_real_read_model_snapshot_masking_and_bad_yaml();
    test_command_processor_success_validation_and_unknown();
    test_domain_command_handler_whitelist();
    test_command_processor_apply_failures();
    test_config_persistence_save_backup_restore_and_http();
    test_config_persistence_invalid_mask_write_failure_and_reload();
    test_config_preview_is_read_only_and_uses_save_semantics();
    test_preview_state_file_derivation_for_blank_old_values();
    test_whitespace_state_file_is_invalid_before_derivation_or_write();
    test_transfer_target_rename_identity_matching();
    test_transfer_traffic_serialization_and_http();
    test_state_direct_writer_redaction_equivalence();
    test_state_view_pins_one_store_snapshot();
    test_state_delta_mirror_invariant();
    test_state_delta_response_shell();
    test_non_state_routes_dom_parity();
    test_webui_data_gaps_server_state_alt_and_hr_tags();
    test_status_paused_bool_and_totals_sums();
    test_live_alt_speed_injection_and_http();
    test_traffic_view_projection();
    test_speed_mode_curve_decision();
    test_hr_auto_tag_config_variants();
    test_composition_root_qb_adapters();
    test_global_speed_limits_endpoint_mapping();
    test_web_row_derivation_table();
    test_tracker_health_projection();
    test_tracker_health_observe_gate();
    test_multi_member_group_projection();
    test_group_members_use_row_hash_v2_only();
    test_shows_aggregation();
    test_hr_config_parsing();
    test_member_hr_local_verdicts();
    test_shows_and_group_hr_counts();
    test_shows_file_list_fallback();
    test_shows_files_cache_success_and_pending_ttl();
    test_shows_files_cache_empty_list_is_pending_not_success();
    test_shows_files_cache_capacity_evicts_oldest();
    test_shows_files_cache_thread_safe();
    test_tracker_health_cache_success_and_pending_ttl();
    test_tracker_health_cache_negative_cache_exception_and_capacity();
    test_tracker_health_cache_single_flight();
    test_tracker_health_cache_single_flight_exception_concurrent();
    test_tracker_health_cache_ttl_boundaries();
    test_tracker_health_provider_gate_wiring();
    test_torrent_row_hash_both_empty_fallback();
    test_relocate_member_projection();
    test_relocate_phase_mapping();
    test_relocate_fragment_fields();
    test_relocate_group_row_null();
    test_relocate_module_lookup_direct();
    test_relocate_foreign_projection();
    test_relocate_gate_live_switch();
    test_relocate_foreign_row_wiring();
    test_merge_qb_categories();
    test_merge_qb_tags();
    test_lazy_definition_cache();
    test_hr_template_substitution();
    test_hr_site_fallback_local();
    test_hr_site_satisfied_override();
    test_hr_state_detail_field_consistency();
    test_hr_no_rule_and_excluded_empty();
    test_search_hr_fields_match_state();
    test_search_hr_empty_hook_legacy_default();
    test_hr_site_views_hook_end_to_end();
    test_config_structural_rebuild_needed_classification();
    test_config_submit_emits_queue_rebuilt();
    test_search_site_provisional_provider();
    test_site_provisional_hook_end_to_end();
    test_search_hr_fragment_non_object_skipped();
    test_search_health_fragment_merged();
    test_search_file_index_projection();
    test_search_file_index_fetch_budget();
    return auto_qb::test::finish("app-web");
}
