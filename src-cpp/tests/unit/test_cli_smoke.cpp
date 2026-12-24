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
#include "auto_qb/speed_policy/module.hpp"
#include "auto_qb/state_ledger/state.hpp"

namespace {

void test_speed_curve_ledger_adapter() {
    const auto root =
        std::filesystem::temp_directory_path() / "auto_qb_speed_curve_ledger_smoke";
    std::error_code ec;
    std::filesystem::remove_all(root, ec);
    std::filesystem::create_directories(root);
    const auto state_file = root / "speed-state.json";
    const auto curve_file = state_file.string() + ".d/curve.v2.json";

    {
        auto ledger = std::make_unique<auto_qb::state_ledger::StateLedger>(state_file);
        std::string load_error;
        CHECK(ledger->load(&load_error));
        auto slice = auto_qb::app::make_speed_curve_slice(*ledger);

        auto_qb::speed_policy::SpeedCurveState state;
        state.days["2026-01-01"] = {123, 456, true};
        std::string save_error;
        CHECK(slice->save(state, &save_error));
        CHECK(save_error.empty());
        ledger->save();

        CHECK(std::filesystem::exists(curve_file));
        std::ifstream disk(curve_file, std::ios::binary);
        const std::string disk_json((std::istreambuf_iterator<char>(disk)),
                                    std::istreambuf_iterator<char>());
        CHECK(disk_json.find("\"upload_kib\": 123") != std::string::npos);
        CHECK(disk_json.find("\"download_kib\": 456") != std::string::npos);
        CHECK(disk_json.find("\"dry_run\": true") != std::string::npos);

        const auto& persisted = ledger->data();
        CHECK(persisted.contains("speed_limit_curve"));
        CHECK(persisted.at("speed_limit_curve").contains("2026-01-01"));
        CHECK_EQ(persisted.at("speed_limit_curve").at("2026-01-01").at("upload_kib").get<int>(),
                 123);

        // Wrong top-level shape is an empty state, not an exception.
        ledger->data()["speed_limit_curve"] = "not-an-object";
        CHECK(slice->get().days.empty());

        // A non-object date entry is skipped, while a bad integer only nulls that field.
        auto& curve = ledger->data()["speed_limit_curve"];
        curve = nlohmann::ordered_json::object();
        curve["2026-01-01"] = nlohmann::ordered_json::object();
        curve["2026-01-01"]["upload_kib"] = 123;
        curve["2026-01-01"]["download_kib"] = 456;
        curve["2026-01-02"] = nlohmann::ordered_json::object();
        curve["2026-01-02"]["upload_kib"] = "invalid";
        curve["2026-01-02"]["download_kib"] = 789;
        curve["2026-01-03"] = "not-an-object";

        const auto tolerant = slice->get();
        CHECK_EQ(tolerant.days.size(), std::size_t(2));
        CHECK(tolerant.days.at("2026-01-01").upload_kib.has_value());
        CHECK_EQ(tolerant.days.at("2026-01-01").upload_kib.value(), 123);
        CHECK(!tolerant.days.at("2026-01-02").upload_kib.has_value());
        CHECK_EQ(tolerant.days.at("2026-01-02").download_kib.value(), 789);
        CHECK(tolerant.days.find("2026-01-03") == tolerant.days.end());
    }

    {
        auto reloaded = std::make_unique<auto_qb::state_ledger::StateLedger>(state_file);
        std::string error;
        CHECK(reloaded->load(&error));
        auto slice = auto_qb::app::make_speed_curve_slice(*reloaded);
        const auto restored = slice->get();
        CHECK_EQ(restored.days.size(), std::size_t(1));
        CHECK_EQ(restored.days.at("2026-01-01").upload_kib.value(), 123);
        CHECK_EQ(restored.days.at("2026-01-01").download_kib.value(), 456);
        CHECK(restored.days.at("2026-01-01").dry_run);
    }

    {
        std::vector<std::string> errors;
        const auto malformed =
            auto_qb::speed_policy::parse_speed_curve_state("{broken", &errors);
        CHECK(!errors.empty());
        CHECK(malformed.days.empty());
    }

    std::filesystem::remove_all(root, ec);
}

}  // namespace

int main() {
    test_speed_curve_ledger_adapter();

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