#include "test_framework.hpp"

#include <httplib.h>

#include <atomic>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <set>
#include <string>
#include <thread>
#include <vector>

#include "app.hpp"
#include "auto_qb/platform/fs.hpp"

int main() {
    httplib::Server server;
    std::atomic<int> add_tag_calls{0};
    std::atomic<int> delete_calls{0};
    std::atomic<int> sync_calls{0};
    std::set<std::string> captured_tags;
    server.Post("/api/v2/auth/login", [](const httplib::Request&, httplib::Response& res) {
        res.set_header("Set-Cookie", "SID=smoke; path=/");
        res.set_content("Ok.", "text/plain");
    });
    server.Get("/api/v2/app/webapiVersion", [](const httplib::Request&, httplib::Response& res) {
        res.set_content("\"2.11.4\"", "application/json");
    });
    server.Post("/api/v2/sync/maindata", [&](const httplib::Request&, httplib::Response& res) {
        ++sync_calls;
        res.set_content(
            R"({"rid":3,"full_update":true,"torrents":{"abc":{"name":"Smoke","hash":"abc","size":4096,"tags":"","save_path":"/dl","category":"","state":"uploading","tracker":"http://t"}}})",
            "application/json");
    });
    server.Post("/api/v2/torrents/addTags", [&](const httplib::Request& req, httplib::Response& res) {
        ++add_tag_calls;
        captured_tags.insert(req.get_param_value("hashes") + "::" + req.get_param_value("tags"));
        res.set_content("", "text/plain");
    });
    server.Post("/api/v2/torrents/delete", [&](const httplib::Request&, httplib::Response& res) {
        ++delete_calls;
        res.set_content("", "text/plain");
    });
    const int port = server.bind_to_any_port("127.0.0.1");
    CHECK(port > 0);
    std::thread thread([&] { server.listen_after_bind(); });

    const auto root = std::filesystem::temp_directory_path() / "auto_qb_cli_smoke";
    std::error_code ec;
    std::filesystem::remove_all(root, ec);
    std::filesystem::create_directories(root);
    const auto config_path = root / "config.yml";
    const auto state_path = root / "state.json";
    {
        std::ofstream out(config_path, std::ios::binary);
        out << "config:\n"
            << "  main_tick: 2S\n"
            << "  sync_interval: 2S\n"
            << "  state_save_interval: 30S\n"
            << "  max_tasks_per_tick: 20\n"
            << "  state_file: " << state_path.generic_string() << "\n"
            << "  qbittorrent:\n"
            << "    host: 127.0.0.1\n"
            << "    port: " << port << "\n"
            << "    username: u\n"
            << "    password: p\n"
            << "  smoke_rules:\n"
            << "    tag_all:\n"
            << "      trigger: on_torrent_added\n"
            << "      conditions:\n"
            << "        - size: \">=1KiB\"\n"
            << "      actions:\n"
            << "        - add_tags:\n"
            << "            - cpp-baseline-rule\n";
    }

    std::vector<std::string> args = {"auto-qb", config_path.string(), "--once"};
    std::vector<char*> argv;
    argv.reserve(args.size());
    for (auto& arg : args) argv.push_back(arg.data());
    const int rc = auto_qb::app::run_app(static_cast<int>(argv.size()), argv.data());
    CHECK_EQ(rc, 0);
    CHECK_EQ(add_tag_calls.load(), 1);
    CHECK(captured_tags.contains("abc::cpp-baseline-rule"));
    CHECK(auto_qb::platform::file_exists(state_path.string() + ".d/manifest.json"));

    // --version exits without requiring a config file.
    std::string version_out;
    std::vector<std::string> version_args = {"auto-qb", "--version"};
    std::vector<char*> version_argv;
    for (auto& arg : version_args) version_argv.push_back(arg.data());
    CHECK_EQ(auto_qb::app::run_app(static_cast<int>(version_argv.size()), version_argv.data()), 0);

    auto run_args = [](const std::vector<std::string>& args) {
        std::vector<char*> av;
        av.reserve(args.size());
        for (const auto& a : args) av.push_back(const_cast<char*>(a.c_str()));
        return auto_qb::app::run_app(static_cast<int>(av.size()), av.data());
    };
    const int tags_before_disabled = add_tag_calls.load();

    // F12: CLI --dry-run must still sync but issue zero write requests and leave no write side effects.
    const int sync_before_dry = sync_calls.load();
    const int adds_before_dry = add_tag_calls.load();
    const int deletes_before_dry = delete_calls.load();
    const auto dry_cfg = root / "dry.yml";
    const auto dry_state = root / "dry-state.json";
    {
        std::ofstream out(dry_cfg, std::ios::binary);
        out << "config:\n"
            << "  main_tick: 2S\n"
            << "  sync_interval: 2S\n"
            << "  state_save_interval: 30S\n"
            << "  state_file: " << dry_state.generic_string() << "\n"
            << "  qbittorrent:\n"
            << "    host: 127.0.0.1\n"
            << "    port: " << port << "\n"
            << "    username: u\n"
            << "    password: p\n"
            << "  smoke_rules:\n"
            << "    tag_all_dry:\n"
            << "      trigger: on_torrent_added\n"
            << "      actions:\n"
            << "        - add_tags:\n"
            << "            - cpp-baseline-rule\n";
    }
    CHECK_EQ(run_args({"auto-qb", dry_cfg.string(), "--dry-run", "--once"}), 0);
    CHECK(sync_calls.load() > sync_before_dry);
    CHECK_EQ(add_tag_calls.load(), adds_before_dry);
    CHECK_EQ(delete_calls.load(), deletes_before_dry);
    CHECK(auto_qb::platform::file_exists(dry_state.string() + ".d/manifest.json"));
    bool dry_state_has_tag = false;
    if (std::filesystem::exists(dry_state.string() + ".d")) {
        for (const auto& entry : std::filesystem::recursive_directory_iterator(dry_state.string() + ".d")) {
            if (!entry.is_regular_file()) continue;
            std::ifstream in(entry.path(), std::ios::binary);
            const std::string content((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
            if (content.find("cpp-baseline-rule") != std::string::npos) dry_state_has_tag = true;
        }
    }
    CHECK(!dry_state_has_tag);

    // Disabled rule must produce no write requests, and second run_app in-process must not
    // fail on duplicate spdlog logger initialization.
    const auto disabled_cfg = root / "disabled.yml";
    const auto disabled_state = root / "disabled-state.json";
    {
        std::ofstream out(disabled_cfg, std::ios::binary);
        out << "config:\n"
            << "  state_file: " << disabled_state.generic_string() << "\n"
            << "  qbittorrent:\n"
            << "    host: 127.0.0.1\n"
            << "    port: " << port << "\n"
            << "    username: u\n"
            << "    password: p\n"
            << "  smoke_rules:\n"
            << "    off_rule:\n"
            << "      enabled: false\n"
            << "      trigger: on_torrent_added\n"
            << "      actions:\n"
            << "        - add_tags:\n"
            << "            - should-not-write\n";
    }
    CHECK_EQ(run_args({"auto-qb", disabled_cfg.string(), "--once"}), 0);
    CHECK_EQ(add_tag_calls.load(), tags_before_disabled);

    // CLI parse failures, missing config, malformed YAML, validation failures and unreadable state
    // all return non-zero without throwing out of run_app.
    CHECK(run_args({"auto-qb", config_path.string(), "--no-such-flag"}) != 0);
    CHECK(run_args({"auto-qb", (root / "does-not-exist.yml").string(), "--once"}) != 0);
    const auto malformed = root / "malformed.yml";
    {
        std::ofstream out(malformed, std::ios::binary);
        out << "config: [broken\n";
    }
    CHECK(run_args({"auto-qb", malformed.string(), "--once"}) != 0);
    const auto invalid_cfg = root / "invalid.yml";
    const auto invalid_state = root / "invalid-state.json";
    {
        std::ofstream out(invalid_cfg, std::ios::binary);
        out << "config:\n"
            << "  state_file: " << invalid_state.generic_string() << "\n"
            << "  main_tick: 0.1S\n"
            << "  max_tasks_per_tick: 0\n"
            << "  qbittorrent:\n"
            << "    host: 127.0.0.1\n"
            << "    port: " << port << "\n"
            << "    username: u\n"
            << "    password: p\n";
    }
    CHECK(run_args({"auto-qb", invalid_cfg.string(), "--once"}) != 0);

    const auto broken_state_cfg = root / "broken-state.yml";
    const auto broken_state = root / "broken-state.json";
    std::filesystem::create_directories(broken_state.string() + ".d");
    {
        std::ofstream out(broken_state.string() + ".d/manifest.json", std::ios::binary);
        out << "{broken";
    }
    {
        std::ofstream out(broken_state_cfg, std::ios::binary);
        out << "config:\n"
            << "  state_file: " << broken_state.generic_string() << "\n"
            << "  qbittorrent:\n"
            << "    host: 127.0.0.1\n"
            << "    port: " << port << "\n"
            << "    username: u\n"
            << "    password: p\n";
    }
    CHECK(run_args({"auto-qb", broken_state_cfg.string(), "--once"}) != 0);

    server.stop();
    thread.join();
    std::filesystem::remove_all(root, ec);
    return auto_qb::test::finish("cli_smoke");
}