#include "test_framework.hpp"

#include <algorithm>
#include <atomic>
#include <filesystem>
#include <fstream>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include <httplib.h>

#include "app.hpp"
#include "auto_qb/config_runtime/config_persistence.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/http_types.hpp"
#include "auto_qb/contracts/web_ports.hpp"
#include "auto_qb/notify/module.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/webui/module.hpp"

namespace {

namespace fs = std::filesystem;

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

int persistence_test_port() {
    static std::atomic<int> next_port{39123};
    return next_port++;
}

fs::path persistence_test_dir() {
    static std::atomic<unsigned> sequence{0};
    const auto dir =
        std::filesystem::temp_directory_path() /
        ("auto-qb-persistence-" +
         std::to_string(
             std::chrono::steady_clock::now().time_since_epoch().count()) +
         "-" + std::to_string(sequence.fetch_add(1)));
    std::filesystem::create_directories(dir);
    return dir;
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

    const std::string saved_text = read_persistence_file(config_path);
    CHECK(saved_text.find("old-qb-password") != std::string::npos);
    CHECK(saved_text.find("********") == std::string::npos);
    CHECK(saved_text.find("url-password@127.0.0.1:9091") !=
          std::string::npos);
    CHECK(saved_text.find("old-target-password") != std::string::npos);
    CHECK(saved_text.find("old-target-api-key") != std::string::npos);
    CHECK(saved_text.find("old-web-token") != std::string::npos);
    CHECK(saved_text.find("new-user") != std::string::npos);
    CHECK(saved_text.find("old-user") == std::string::npos);
    CHECK(saved_text.find(new_data_dir.string()) == std::string::npos);
    CHECK(saved_text.find(new_state_file.string()) == std::string::npos);
    CHECK(saved_text.find("/container-downloads") == std::string::npos);
    CHECK(saved_text.find(old_data_dir.string()) != std::string::npos);
    CHECK(saved_text.find(old_state_file.string()) != std::string::npos);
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

        CommandHarness harness(
            nullptr, nullptr, false, path.string(), data.string());
        const std::string id = harness.submit(
            {{"tree", persistence_masked_save_tree()}}, "save_config");
        harness.process_and_complete(id);
        const auto result = harness.web->command_result(id);
        if (result.status != "failed" ||
            result.result.value("http_status", 0) < 500) {
            std::cerr << "DEBUG_WRITE_FAIL status=" << result.status
                      << " error=" << result.error
                      << " result=" << result.result.dump() << "\n";
        }
        CHECK_EQ(result.status, std::string("failed"));
        CHECK(result.result.value("http_status", 0) >= 500);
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

}  // namespace

int main() {
    test_real_read_model_snapshot_masking_and_bad_yaml();
    test_command_processor_success_validation_and_unknown();
    test_command_processor_apply_failures();
    test_config_persistence_save_backup_restore_and_http();
    test_config_persistence_invalid_mask_write_failure_and_reload();
    test_transfer_target_rename_identity_matching();
    return auto_qb::test::finish("app-web");
}
