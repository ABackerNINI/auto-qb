#include "test_framework.hpp"

#include <httplib.h>

#include <atomic>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/write_actions/write_actions.hpp"

int main() {
    httplib::Server server;
    std::atomic<int> version_calls{0};
    std::atomic<int> login_calls{0};
    std::atomic<int> add_calls{0};
    std::atomic<int> delete_calls{0};
    std::atomic<bool> force_401_once{false};
    std::atomic<bool> force_add_500{false};
    std::atomic<bool> malformed_sync{false};
    std::string captured_hashes;
    std::string captured_tags;
    std::string captured_delete_hashes;
    std::string captured_delete_files;
    std::string last_add_hashes;
    std::string last_add_tags;

    server.Post("/api/v2/auth/login", [&](const httplib::Request& req, httplib::Response& res) {
        ++login_calls;
        res.set_header("Set-Cookie", "SID=testcookie; path=/");
        if (req.get_param_value("username") == "u" && req.get_param_value("password") == "p") {
            res.set_content("Ok.", "text/plain");
        } else {
            res.status = 403;
        }
    });
    server.Get("/api/v2/app/webapiVersion", [&](const httplib::Request&, httplib::Response& res) {
        ++version_calls;
        res.set_content("\"2.11.4\"", "application/json");
    });
    server.Get("/api/v2/sync/maindata", [&](const httplib::Request&, httplib::Response& res) {
        if (malformed_sync.load()) {
            res.set_content("{not-json", "application/json");
            return;
        }
        res.set_content(
            R"({"rid":7,"full_update":true,"torrents":{"aaa":{"name":"A","hash":"aaa","size":2048,"tags":"old","save_path":"/downloads","category":"","state":"uploading","tracker":"http://t"}}})",
            "application/json");
    });
    server.Post("/api/v2/torrents/addTags", [&](const httplib::Request& req, httplib::Response& res) {
        ++add_calls;
        if (force_401_once.exchange(false)) {
            res.status = 401;
            return;
        }
        if (force_add_500.load()) {
            res.status = 500;
            return;
        }
        last_add_hashes = req.get_param_value("hashes");
        last_add_tags = req.get_param_value("tags");
        captured_hashes = last_add_hashes;
        captured_tags = last_add_tags;
        res.set_content("", "text/plain");
    });
    server.Post("/api/v2/torrents/delete", [&](const httplib::Request& req, httplib::Response& res) {
        ++delete_calls;
        captured_delete_hashes = req.get_param_value("hashes");
        captured_delete_files = req.get_param_value("deleteFiles");
        res.set_content("", "text/plain");
    });
    const int port = server.bind_to_any_port("127.0.0.1");
    CHECK(port > 0);
    std::thread thread([&] { server.listen_after_bind(); });

    auto_qb::contracts::QbConfigView config;
    config.host = "127.0.0.1";
    config.port = port;
    config.base_url = "http://127.0.0.1:" + std::to_string(port);
    config.username = "u";
    config.password = "p";
    auto_qb::qb_client::QbClient client(config);
    client.authenticate();
    CHECK_EQ(client.webapi_version(), std::string("2.11.4"));
    CHECK_EQ(client.webapi_version(), std::string("2.11.4"));
    CHECK_EQ(client.version_request_count(), 1);
    const auto sync = client.sync_maindata(0, true);
    CHECK_EQ(sync.rid, static_cast<std::int64_t>(7));
    CHECK_EQ(sync.torrents.size(), static_cast<std::size_t>(1));
    CHECK_EQ(sync.torrents.at("aaa").size, static_cast<std::int64_t>(2048));
    CHECK(sync.torrents.at("aaa").tags.contains("old"));

    // Empty hash/tag inputs are skipped without issuing a request.
    client.add_tags({}, {"tag"});
    client.add_tags({"aaa"}, {});
    client.add_tags({""}, {"tag"});
    CHECK_EQ(add_calls.load(), 0);
    client.delete_torrents({}, true);
    CHECK_EQ(delete_calls.load(), 0);

    client.add_tags({"aaa", "", "bbb"}, {"cpp-baseline-rule", ""});
    CHECK_EQ(captured_hashes, std::string("aaa|bbb"));
    CHECK_EQ(captured_tags, std::string("cpp-baseline-rule"));
    CHECK_EQ(add_calls.load(), 1);

    // >200 hashes split into batches; 201 => 2 requests.
    std::vector<std::string> many;
    for (int i = 0; i < 201; ++i) many.push_back("h" + std::to_string(i));
    client.add_tags(many, {"batch-tag"});
    CHECK_EQ(add_calls.load(), 3);
    CHECK_EQ(last_add_hashes, std::string("h200"));

    // 401 clears cached version/auth, re-authenticates once, and retries.
    const int logins_before = login_calls.load();
    client.webapi_version();
    force_401_once = true;
    client.add_tags({"aaa"}, {"retry-tag"});
    CHECK_EQ(login_calls.load(), logins_before + 1);
    CHECK_EQ(captured_tags, std::string("retry-tag"));
    CHECK_EQ(client.version_request_count(), 1);  // cached invalidation means next call refreshes
    client.webapi_version();
    CHECK_EQ(client.version_request_count(), 2);

    // deleteFiles form encoding.
    client.delete_torrents({"aaa", "bbb"}, true);
    CHECK_EQ(captured_delete_hashes, std::string("aaa|bbb"));
    CHECK_EQ(captured_delete_files, std::string("true"));
    CHECK_EQ(delete_calls.load(), 1);

    // HTTP 500 -> exception and WriteActions error receipt without mutating the store.
    force_add_500 = true;
    bool add_threw = false;
    try {
        client.add_tags({"aaa"}, {"x"});
    } catch (const std::exception&) {
        add_threw = true;
    }
    CHECK(add_threw);
    auto_qb::torrent_store::TorrentStore store;
    auto_qb::contracts::SyncResult initial;
    initial.full_update = true;
    auto_qb::contracts::Torrent t;
    t.id = "aaa";
    t.hash_v1 = "aaa";
    initial.torrents["aaa"] = t;
    auto_qb::contracts::Torrent t2;
    t2.id = "bbb";
    t2.hash_v1 = "bbb";
    initial.torrents["bbb"] = t2;
    store.apply_sync(initial);
    auto_qb::write_actions::WriteActions actions(client, store);
    const auto failed = actions.add_tags({"aaa"}, {"should-not-apply"}, false);
    CHECK(!failed.ok());
    CHECK(store.snapshot()->at("aaa").tags.empty());
    force_add_500 = false;
    const auto ok = actions.add_tags({"aaa"}, {"applied"}, false);
    CHECK(ok.ok());
    CHECK(store.snapshot()->at("aaa").tags.contains("applied"));

    // Malformed sync JSON must throw, not silently return empty.
    malformed_sync = true;
    bool malformed_threw = false;
    try {
        client.sync_maindata(7, false);
    } catch (const std::exception&) {
        malformed_threw = true;
    }
    CHECK(malformed_threw);
    malformed_sync = false;

    // Network failure (connection refused) must throw.
    auto_qb::contracts::QbConfigView dead;
    dead.host = "127.0.0.1";
    dead.port = 1;
    dead.base_url = "http://127.0.0.1:1";
    dead.username = "u";
    dead.password = "p";
    auto_qb::qb_client::QbClient dead_client(dead);
    bool network_threw = false;
    try {
        dead_client.authenticate();
    } catch (const std::exception&) {
        network_threw = true;
    }
    CHECK(network_threw);

    server.stop();
    thread.join();
    return auto_qb::test::finish("qb_client");
}