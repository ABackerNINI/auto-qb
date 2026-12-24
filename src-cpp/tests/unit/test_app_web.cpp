#include "test_framework.hpp"

#include <filesystem>
#include <fstream>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include <httplib.h>

#include "app.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/contracts/web_ports.hpp"
#include "auto_qb/notify/module.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/webui/module.hpp"

namespace {

using auto_qb::app::WebCommandProcessor;
using auto_qb::app::create_app_web_read_model;
using auto_qb::contracts::ConfigView;
using auto_qb::contracts::HttpResponse;
using auto_qb::contracts::SyncResult;
using auto_qb::contracts::Torrent;
using auto_qb::contracts::WebJson;
using auto_qb::contracts::WebReadModelPort;
using auto_qb::contracts::NotifyConfigView;
using auto_qb::notify::NotifyChannel;
using auto_qb::notify::NotifyModule;
using auto_qb::platform::HttpServer;
using auto_qb::sync_pipeline::StageBoard;
using auto_qb::sync_pipeline::SyncPipeline;
using auto_qb::torrent_store::TorrentStore;
using auto_qb::webui::WebRuntimeOptions;
using auto_qb::webui::WebuiModule;

class FakeQbReadPort final : public auto_qb::contracts::QbReadPort {
public:
    SyncResult sync_maindata(std::int64_t, bool) override {
        SyncResult result;
        result.rid = next_rid;
        Torrent torrent;
        torrent.id = "hash-a";
        torrent.category = "Movies";
        result.torrents["hash-a"] = torrent;

        Torrent second;
        second.id = "hash-b";
        second.category = "TV";
        result.torrents["hash-b"] = second;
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
    const auto dir = std::filesystem::temp_directory_path() / "auto_qb_app_web_test";
    std::filesystem::create_directories(dir);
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
    CHECK_EQ(state["groups"].size(), 2U);
    bool saw_movies = false;
    bool saw_tv = false;
    for (const auto& group : state["groups"]) {
        const std::string name = field_str(group, "name");
        saw_movies |= name == "Movies" && field_int(group, "count") == 1;
        saw_tv |= name == "TV" && field_int(group, "torrents") == 1;
    }
    CHECK(saw_movies);
    CHECK(saw_tv);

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
    const auto started = web.start(false);
    CHECK(started.ok);
    const WebJson http_body = get_config_via_http(web);
    CHECK(http_body.contains("tree"));
    const WebJson& http_config = http_body["tree"].at("config");
    CHECK(field_str(http_config.at("qbittorrent"), "host")
              .find("super-secret") == std::string::npos);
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
    std::shared_ptr<ConfigView> config = std::make_shared<ConfigView>();
    std::unique_ptr<NotifyModule> notify;
    std::unique_ptr<WebuiModule> web;
    std::unique_ptr<WebCommandProcessor> processor;

    explicit CommandHarness(
        auto_qb::notify::NotifyChannelFactory notify_factory = nullptr,
        auto_qb::contracts::WebHttpServerFactory web_factory = nullptr,
        bool web_enabled = false) {
        config->notify.enabled = false;
        config->web.enabled = web_enabled;
        config->web.host = "127.0.0.1";
        config->web.port = 0;

        notify = std::make_unique<NotifyModule>(config->notify,
                                                std::move(notify_factory));
        WebRuntimeOptions options;
        web = std::make_unique<WebuiModule>(
            config->web, nullptr, nullptr, options,
            std::move(web_factory));
        processor = std::make_unique<WebCommandProcessor>(
            config, notify.get(), web.get());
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

}  // namespace

int main() {
    test_real_read_model_snapshot_masking_and_bad_yaml();
    test_command_processor_success_validation_and_unknown();
    test_command_processor_apply_failures();
    return auto_qb::test::finish("app-web");
}
