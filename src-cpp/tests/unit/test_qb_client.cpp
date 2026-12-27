#include "test_framework.hpp"

#include <httplib.h>

#include <atomic>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/write_actions/write_actions.hpp"

int main() {
    httplib::Server server;
    std::atomic<int> version_calls{0};
    std::atomic<int> login_calls{0};
    std::atomic<int> sync_calls{0};
    std::atomic<int> add_calls{0};
    std::atomic<int> delete_calls{0};
    std::atomic<bool> force_401_once{false};
    std::atomic<bool> force_sync_403_once{false};
    std::atomic<bool> missing_sid{false};
    std::atomic<int> login_bypass_mode{0};
    std::atomic<bool> force_add_500{false};
    std::atomic<bool> malformed_sync{false};
    std::atomic<int> transfer_info_mode{0};
    std::atomic<int> upload_limit_calls{0};
    std::atomic<int> download_limit_calls{0};
    std::atomic<int> torrent_limit_calls{0};
    std::atomic<int> torrents_info_mode{0};
    std::atomic<bool> force_upload_limit_500{false};
    std::atomic<bool> force_download_limit_500{false};
    std::atomic<bool> force_torrent_limit_500{false};
    std::atomic<bool> write_endpoints_ok{false};
    std::atomic<int> export_calls{0};
    std::atomic<int> multipart_add_calls{0};
    std::atomic<int> super_seeding_calls{0};
    std::atomic<bool> force_export_500{false};
    std::atomic<bool> force_multipart_add_500{false};
    std::atomic<bool> force_multipart_fails_body{false};
    std::atomic<int> multipart_add_reject_status{0};
    std::atomic<bool> force_super_seeding_500{false};
    std::string captured_export_hash;
    std::string captured_multipart_file;
    std::string captured_multipart_save_path;
    std::string captured_multipart_category;
    std::string captured_multipart_ratio;
    std::string captured_multipart_skip;
    std::string captured_super_hash;
    std::string captured_super_value;
    std::string captured_upload_limit;
    std::string captured_download_limit;
    std::string captured_torrent_limit;
    std::string captured_torrent_hashes;
    std::string captured_hashes;
    std::string captured_tags;
    std::string captured_delete_hashes;
    std::string captured_delete_files;
    struct WriteLogEntry {
        std::string path;
        std::string hashes;
        std::string tags;
        std::string category;
    };
    std::mutex write_log_mutex;
    std::vector<WriteLogEntry> write_log;
    std::string last_add_hashes;
    std::string last_add_tags;
    std::string captured_auth;
    std::string captured_files_hash;
    std::string captured_trackers_hash;

    server.Post("/api/v2/auth/login", [&](const httplib::Request& req, httplib::Response& res) {
        ++login_calls;
        if (login_bypass_mode.load() == 1) {
            res.status = 204;
            return;
        }
        if (login_bypass_mode.load() == 2) {
            res.set_content("Ok.", "text/plain");
            return;
        }
        if (req.get_param_value("username") == "u" && req.get_param_value("password") == "p") {
            if (!missing_sid.load()) res.set_header("Set-Cookie", "SID=testcookie; path=/");
            res.set_content("Ok.", "text/plain");
        } else {
            res.status = 403;
        }
    });
    server.Get("/api/v2/app/webapiVersion", [&](const httplib::Request&, httplib::Response& res) {
        ++version_calls;
        res.set_content("\"2.11.4\"", "application/json");
    });
    server.Post("/api/v2/sync/maindata", [&](const httplib::Request& req, httplib::Response& res) {
        ++sync_calls;
        captured_auth = req.get_header_value("Authorization");
        if (force_sync_403_once.exchange(false)) {
            res.status = 403;
            return;
        }
        if (malformed_sync.load()) {
            res.set_content("{not-json", "application/json");
            return;
        }
        res.set_content(
            R"({"rid":7,"full_update":true,"torrents":{"aaa":{"name":"A","hash":"aaa","size":2048,"tags":"old","save_path":"/downloads","category":"","state":"uploading","tracker":"http://t"}}})",
            "application/json");
    });
    server.Get("/api/v2/torrents/files", [&](const httplib::Request& req, httplib::Response& res) {
        captured_files_hash = req.get_param_value("hash");
        res.set_content("[]", "application/json");
    });
    server.Get("/api/v2/torrents/trackers", [&](const httplib::Request& req, httplib::Response& res) {
        captured_trackers_hash = req.get_param_value("hash");
        res.set_content("[]", "application/json");
    });
    auto log_write = [&](const httplib::Request& req, const char* path) {
        std::lock_guard<std::mutex> lock(write_log_mutex);
        write_log.push_back({path, req.get_param_value("hashes"), req.get_param_value("tags"),
                             req.get_param_value("category")});
    };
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
        log_write(req, "/addTags");
        res.set_content("", "text/plain");
    });
    server.Post("/api/v2/torrents/removeTags", [&](const httplib::Request& req, httplib::Response& res) {
        if (!write_endpoints_ok.load()) {
            res.status = 404;
            return;
        }
        log_write(req, "/removeTags");
        res.set_content("", "text/plain");
    });
    server.Post("/api/v2/torrents/setCategory", [&](const httplib::Request& req, httplib::Response& res) {
        if (!write_endpoints_ok.load()) {
            res.status = 404;
            return;
        }
        log_write(req, "/setCategory");
        res.set_content("", "text/plain");
    });
    server.Post("/api/v2/torrents/stop", [&](const httplib::Request& req, httplib::Response& res) {
        if (!write_endpoints_ok.load()) {
            res.status = 404;
            return;
        }
        log_write(req, "/stop");
        res.set_content("", "text/plain");
    });
    server.Post("/api/v2/torrents/start", [&](const httplib::Request& req, httplib::Response& res) {
        if (!write_endpoints_ok.load()) {
            res.status = 404;
            return;
        }
        log_write(req, "/start");
        res.set_content("", "text/plain");
    });
    server.Post("/api/v2/torrents/delete", [&](const httplib::Request& req, httplib::Response& res) {
        ++delete_calls;
        captured_delete_hashes = req.get_param_value("hashes");
        captured_delete_files = req.get_param_value("deleteFiles");
        res.set_content("", "text/plain");
    });
    server.Get("/api/v2/torrents/export", [&](const httplib::Request& req, httplib::Response& res) {
        ++export_calls;
        captured_export_hash = req.get_param_value("hashes");
        if (force_export_500.load()) {
            res.status = 500;
            res.set_content("export failed", "text/plain");
            return;
        }
        res.set_content("TORRENT-BYTES", "application/x-bittorrent");
    });
    server.Post("/api/v2/torrents/add", [&](const httplib::Request& req, httplib::Response& res) {
        ++multipart_add_calls;
        const int reject_status = multipart_add_reject_status.exchange(0);
        if (reject_status != 0) {
            res.status = reject_status;
            res.set_content("authentication required", "text/plain");
            return;
        }
        if (force_multipart_add_500.load()) {
            res.status = 500;
            res.set_content("add failed", "text/plain");
            return;
        }
        if (force_multipart_fails_body.load()) {
            res.set_content("Fails.", "text/plain");
            return;
        }
        captured_multipart_file = req.form.get_file("torrents").content;
        captured_multipart_save_path = req.form.get_field("save_path");
        captured_multipart_category = req.form.get_field("category");
        captured_multipart_ratio = req.form.get_field("ratio_limit");
        captured_multipart_skip = req.form.get_field("is_skip_checking");
        res.set_content("Ok.", "text/plain");
    });
    server.Post("/api/v2/torrents/setSuperSeeding",
                [&](const httplib::Request& req, httplib::Response& res) {
                    ++super_seeding_calls;
                    captured_super_hash = req.get_param_value("hashes");
                    captured_super_value = req.get_param_value("value");
                    if (force_super_seeding_500.load()) {
                        res.status = 500;
                        res.set_content("super seeding failed", "text/plain");
                    }
                });
    server.Get("/api/v2/transfer/info", [&](const httplib::Request&, httplib::Response& res) {
        switch (transfer_info_mode.load()) {
            case 1:
                res.status = 500;
                return;
            case 2:
                res.set_content("{not-json", "application/json");
                return;
            case 3:
                res.set_content(R"({"dl_rate_limit":2048})", "application/json");
                return;
            case 4:
                res.set_content(R"({"up_rate_limit":"1024","dl_rate_limit":2048})",
                                "application/json");
                return;
            default:
                res.set_content(R"({"up_rate_limit":1024,"dl_rate_limit":2048})",
                                "application/json");
                return;
        }
    });
    server.Post("/api/v2/transfer/setUploadLimit",
                [&](const httplib::Request& req, httplib::Response& res) {
                    ++upload_limit_calls;
                    captured_upload_limit = req.get_param_value("limit");
                    if (force_upload_limit_500.load()) res.status = 500;
                });
    server.Post("/api/v2/transfer/setDownloadLimit",
                [&](const httplib::Request& req, httplib::Response& res) {
                    ++download_limit_calls;
                    captured_download_limit = req.get_param_value("limit");
                    if (force_download_limit_500.load()) res.status = 500;
                });
    server.Post("/api/v2/torrents/setDownloadLimit",
                [&](const httplib::Request& req, httplib::Response& res) {
                    ++torrent_limit_calls;
                    captured_torrent_hashes = req.get_param_value("hashes");
                    captured_torrent_limit = req.get_param_value("limit");
                    if (force_torrent_limit_500.load()) res.status = 500;
                });
    server.Get("/api/v2/torrents/info", [&](const httplib::Request&, httplib::Response& res) {
        switch (torrents_info_mode.load()) {
            case 1:
                res.set_content(R"([{"hash":"aaa","dlspeed":-5}])", "application/json");
                break;
            case 2:
                res.set_content(R"([{"hash":"aaa","dlspeed":"fast"}])", "application/json");
                break;
            case 3:
                res.set_content(R"([{"hash":"aaa"}])", "application/json");
                break;
            case 4:
                res.set_content(R"([{"hash":"aaa","dlspeed":777}])", "application/json");
                break;
            case 5:
                res.set_content(
                    R"([{"hash":"aaa","ratio_limit":2.5,"seeding_time_limit":120}])",
                    "application/json");
                break;
            case 6:
                res.set_content(
                    R"([{"hash":"aaa","seeding_time_limit":456}])",
                    "application/json");
                break;
            default:
                res.set_content("[]", "application/json");
                break;
        }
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

    // F1 regression: torrent id in query is percent-encoded; separators cannot alter parameters.
    const std::string special_id = "a&b=c/d e";
    (void)client.torrents_files(special_id);
    CHECK_EQ(captured_files_hash, special_id);
    (void)client.torrents_trackers(special_id);
    CHECK_EQ(captured_trackers_hash, special_id);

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
    CHECK_EQ(captured_delete_files, std::string("True"));
    CHECK_EQ(delete_calls.load(), 1);

    client.delete_torrents({"aaa"}, false);
    CHECK_EQ(captured_delete_hashes, std::string("aaa"));
    CHECK_EQ(captured_delete_files, std::string("False"));
    CHECK_EQ(delete_calls.load(), 2);

    // Export is a GET byte response; non-2xx retains its HTTP status.
    const auto exported = client.export_torrent("aaa");
    CHECK_EQ(exported.size(), static_cast<std::size_t>(13));
    CHECK(std::string(reinterpret_cast<const char*>(exported.data()), exported.size()) ==
          "TORRENT-BYTES");
    CHECK_EQ(captured_export_hash, std::string("aaa"));
    CHECK_EQ(export_calls.load(), 1);

    force_export_500 = true;
    bool export_status_thrown = false;
    try {
        (void)client.export_torrent("aaa");
    } catch (const auto_qb::contracts::HttpStatusError& error) {
        export_status_thrown = true;
        CHECK_EQ(error.http_status(), 500);
    }
    CHECK(export_status_thrown);
    force_export_500 = false;

    // Multipart torrent upload preserves binary bytes, form fields, and skip flag.
    const std::vector<std::uint8_t> torrent_bytes{0x01, 0x02, 0x03};
    std::map<std::string, std::string> add_fields{
        {"save_path", "/mnt/data"},
        {"category", "movies"},
        {"ratio_limit", "2.5"}};
    client.add_torrent_file(torrent_bytes, add_fields, true);
    CHECK_EQ(multipart_add_calls.load(), 1);
    CHECK_EQ(captured_multipart_file, std::string("\x01\x02\x03", 3));
    CHECK_EQ(captured_multipart_save_path, std::string("/mnt/data"));
    CHECK_EQ(captured_multipart_category, std::string("movies"));
    CHECK_EQ(captured_multipart_ratio, std::string("2.5"));
    CHECK_EQ(captured_multipart_skip, std::string("true"));

    force_multipart_add_500 = true;
    bool add_status_thrown = false;
    try {
        client.add_torrent_file(torrent_bytes, add_fields, false);
    } catch (const auto_qb::contracts::HttpStatusError& error) {
        add_status_thrown = true;
        CHECK_EQ(error.http_status(), 500);
    }
    CHECK(add_status_thrown);
    force_multipart_add_500 = false;

    // Multipart uploads use the same 401/403 invalidate-and-relogin retry path.
    const int login_calls_before_auth_retry = login_calls.load();
    multipart_add_reject_status = 401;
    client.add_torrent_file(torrent_bytes, add_fields, true);
    CHECK_EQ(multipart_add_calls.load(), 4);
    CHECK(login_calls.load() > login_calls_before_auth_retry);
    CHECK_EQ(captured_multipart_file, std::string("\x01\x02\x03", 3));
    CHECK_EQ(captured_multipart_skip, std::string("true"));

    const int login_calls_before_forbidden = login_calls.load();
    multipart_add_reject_status = 403;
    client.add_torrent_file(torrent_bytes, add_fields, false);
    CHECK_EQ(multipart_add_calls.load(), 6);
    CHECK(login_calls.load() > login_calls_before_forbidden);
    CHECK_EQ(captured_multipart_skip, std::string("false"));

    // qB can return HTTP 200 with a textual rejection.
    force_multipart_fails_body = true;
    bool fails_body_thrown = false;
    try {
        client.add_torrent_file(torrent_bytes, add_fields, true);
    } catch (const std::runtime_error& error) {
        fails_body_thrown = true;
        CHECK(std::string(error.what()).find("Fails.") != std::string::npos);
    }
    CHECK(fails_body_thrown);
    force_multipart_fails_body = false;

    // Super seeding is a structured POST write and HTTP failures retain status.
    client.set_super_seeding({"aaa", "bbb"}, true);
    CHECK_EQ(super_seeding_calls.load(), 1);
    CHECK_EQ(captured_super_hash, std::string("aaa|bbb"));
    CHECK_EQ(captured_super_value, std::string("true"));

    force_super_seeding_500 = true;
    bool super_status_thrown = false;
    try {
        client.set_super_seeding({"aaa"}, false);
    } catch (const auto_qb::contracts::HttpStatusError& error) {
        super_status_thrown = true;
        CHECK_EQ(error.http_status(), 500);
    }
    CHECK(super_status_thrown);
    force_super_seeding_500 = false;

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
    initial.torrents["aaa"] = std::move(t);
    auto_qb::contracts::Torrent t2;
    t2.id = "bbb";
    t2.hash_v1 = "bbb";
    initial.torrents["bbb"] = std::move(t2);
    store.apply_sync(initial);
    auto_qb::write_actions::WriteActions actions(client, store);
    const auto failed = actions.add_tags({"aaa"}, {"should-not-apply"}, false);
    CHECK(!failed.ok());
    CHECK(store.snapshot()->at("aaa")->tags.empty());
    force_add_500 = false;
    const auto ok = actions.add_tags({"aaa"}, {"applied"}, false);
    CHECK(ok.ok());
    CHECK(store.snapshot()->at("aaa")->tags.contains("applied"));

    // API key auth: no login call, Authorization: Bearer header, 403 retry without SID login.
    auto key_cfg = config;
    key_cfg.api_key = "sekret-key";
    key_cfg.username.clear();
    key_cfg.password.clear();
    const int logins_before_key = login_calls.load();
    auto_qb::qb_client::QbClient key_client(key_cfg);
    key_client.authenticate();
    CHECK_EQ(login_calls.load(), logins_before_key);
    const int syncs_before_key = sync_calls.load();
    force_sync_403_once = true;
    const auto key_sync = key_client.sync_maindata(0, true);
    CHECK_EQ(key_sync.rid, static_cast<std::int64_t>(7));
    CHECK_EQ(login_calls.load(), logins_before_key);
    CHECK_EQ(sync_calls.load(), syncs_before_key + 2);
    CHECK_EQ(captured_auth, std::string("Bearer sekret-key"));

    // Wrong credentials (HTTP 403 from login) and successful login body without SID are errors.
    auto bad_cfg = config;
    bad_cfg.username = "u";
    bad_cfg.password = "wrong";
    auto_qb::qb_client::QbClient bad_client(bad_cfg);
    bool bad_login_threw = false;
    try {
        bad_client.authenticate();
    } catch (const std::exception&) {
        bad_login_threw = true;
    }
    CHECK(bad_login_threw);
    missing_sid = true;
    auto_qb::qb_client::QbClient missing_sid_client(config);
    bool missing_sid_threw = false;
    try {
        missing_sid_client.authenticate();
    } catch (const std::exception&) {
        missing_sid_threw = true;
    }
    missing_sid = false;
    CHECK(missing_sid_threw);

    // Empty credentials only pass for qB's exact 204 empty local-bypass response.
    auto anon_cfg = config;
    anon_cfg.username.clear();
    anon_cfg.password.clear();
    login_bypass_mode = 1;
    auto_qb::qb_client::QbClient anon_client(anon_cfg);
    anon_client.authenticate();
    login_bypass_mode = 2;
    auto_qb::qb_client::QbClient anon_no_cookie_client(anon_cfg);
    bool anon_no_cookie_threw = false;
    try {
        anon_no_cookie_client.authenticate();
    } catch (const std::exception&) {
        anon_no_cookie_threw = true;
    }
    login_bypass_mode = 0;
    CHECK(anon_no_cookie_threw);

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

    // Global speed limits: byte conversion, zero/negative clamping, omitted direction,
    // required numeric response fields and HTTP/JSON failures.
    const auto limits = client.global_speed_limits();
    CHECK(limits.has_value());
    CHECK_EQ(limits->upload_bytes_per_second, std::int64_t(1024));
    CHECK_EQ(limits->download_bytes_per_second, std::int64_t(2048));

    client.set_global_speed_limits(1, std::nullopt);
    CHECK_EQ(upload_limit_calls.load(), 1);
    CHECK_EQ(download_limit_calls.load(), 0);
    CHECK_EQ(captured_upload_limit, std::string("1024"));

    upload_limit_calls = 0;
    download_limit_calls = 0;
    client.set_global_speed_limits(0, -5);
    CHECK_EQ(upload_limit_calls.load(), 1);
    CHECK_EQ(download_limit_calls.load(), 1);
    CHECK_EQ(captured_upload_limit, std::string("0"));
    CHECK_EQ(captured_download_limit, std::string("0"));

    upload_limit_calls = 0;
    download_limit_calls = 0;
    client.set_global_speed_limits(std::nullopt, 3);
    CHECK_EQ(upload_limit_calls.load(), 0);
    CHECK_EQ(download_limit_calls.load(), 1);
    CHECK_EQ(captured_download_limit, std::string("3072"));

    for (const int mode : {1, 2, 3, 4}) {
        transfer_info_mode = mode;
        bool info_threw = false;
        try {
            (void)client.global_speed_limits();
        } catch (const std::exception&) {
            info_threw = true;
        }
        CHECK(info_threw);
    }
    transfer_info_mode = 0;

    force_upload_limit_500 = true;
    bool write_threw = false;
    try {
        client.set_global_speed_limits(2, std::nullopt);
    } catch (const std::exception&) {
        write_threw = true;
    }
    CHECK(write_threw);
    force_upload_limit_500 = false;

    // Per-torrent limits go through the torrent endpoint, clamp negatives,
    // avoid writes on empty/dry-run calls, and do not mutate the local store
    // when qB rejects the request.
    torrent_limit_calls = 0;
    captured_torrent_hashes.clear();
    captured_torrent_limit.clear();
    const auto dry_torrent_limit = actions.set_download_limit({"aaa"}, 13312, true);
    CHECK(dry_torrent_limit.ok());
    CHECK_EQ(dry_torrent_limit.detail, std::string("dry_run"));
    CHECK_EQ(torrent_limit_calls.load(), 0);
    CHECK_EQ(store.snapshot()->at("aaa")->dl_limit, static_cast<std::int64_t>(0));

    const auto negative_limit = actions.set_download_limit({"aaa"}, -5, false);
    CHECK(negative_limit.ok());
    CHECK_EQ(captured_torrent_hashes, std::string("aaa"));
    CHECK_EQ(captured_torrent_limit, std::string("0"));
    CHECK_EQ(store.snapshot()->at("aaa")->dl_limit, static_cast<std::int64_t>(0));
    CHECK_EQ(torrent_limit_calls.load(), 1);

    force_torrent_limit_500 = true;
    const auto failed_torrent_limit = actions.set_download_limit({"aaa"}, 9999, false);
    CHECK(!failed_torrent_limit.ok());
    CHECK(!failed_torrent_limit.detail.empty());
    CHECK_EQ(store.snapshot()->at("aaa")->dl_limit, static_cast<std::int64_t>(0));
    CHECK_EQ(torrent_limit_calls.load(), 2);
    force_torrent_limit_500 = false;

    const auto applied_torrent_limit = actions.set_download_limit({"aaa"}, 13312, false);
    CHECK(applied_torrent_limit.ok());
    CHECK_EQ(captured_torrent_limit, std::string("13312"));
    CHECK_EQ(store.snapshot()->at("aaa")->dl_limit, static_cast<std::int64_t>(13312));
    CHECK_EQ(torrent_limit_calls.load(), 3);

    const auto empty_torrent_limit = actions.set_download_limit({}, 1, false);
    CHECK(empty_torrent_limit.ok());
    CHECK_EQ(empty_torrent_limit.detail, std::string("noop"));
    CHECK_EQ(torrent_limit_calls.load(), 3);

    // 批次 4：多 hash 合并写按调用序落到对应端点；dry_run 不产生写请求。
    {
        std::size_t log_before = 0;
        {
            std::lock_guard<std::mutex> lock(write_log_mutex);
            log_before = write_log.size();
        }
        const std::vector<std::string> batch_seeds{"aaa", "bbb"};
        write_endpoints_ok = true;
        CHECK(actions.add_tags(batch_seeds, {"batch-t"}, false).ok());
        CHECK(actions.remove_tags(batch_seeds, {"batch-rm"}, false).ok());
        CHECK(actions.set_category(batch_seeds, "batch-cat", false).ok());
        CHECK(actions.pause_torrents(batch_seeds, false).ok());
        CHECK(actions.resume_torrents(batch_seeds, false).ok());
        std::vector<WriteLogEntry> batch_log;
        {
            std::lock_guard<std::mutex> lock(write_log_mutex);
            batch_log.assign(write_log.begin() + static_cast<std::ptrdiff_t>(log_before),
                             write_log.end());
        }
        CHECK_EQ(batch_log.size(), static_cast<std::size_t>(5));
        CHECK_EQ(batch_log[0].path, std::string("/addTags"));
        CHECK_EQ(batch_log[0].hashes, std::string("aaa|bbb"));
        CHECK_EQ(batch_log[0].tags, std::string("batch-t"));
        CHECK_EQ(batch_log[1].path, std::string("/removeTags"));
        CHECK_EQ(batch_log[1].hashes, std::string("aaa|bbb"));
        CHECK_EQ(batch_log[1].tags, std::string("batch-rm"));
        CHECK_EQ(batch_log[2].path, std::string("/setCategory"));
        CHECK_EQ(batch_log[2].hashes, std::string("aaa|bbb"));
        CHECK_EQ(batch_log[2].category, std::string("batch-cat"));
        CHECK_EQ(batch_log[3].path, std::string("/stop"));
        CHECK_EQ(batch_log[3].hashes, std::string("aaa|bbb"));
        CHECK_EQ(batch_log[4].path, std::string("/start"));
        CHECK_EQ(batch_log[4].hashes, std::string("aaa|bbb"));

        CHECK(actions.add_tags(batch_seeds, {"dry-batch"}, true).ok());
        CHECK(actions.remove_tags(batch_seeds, {"dry-rm"}, true).ok());
        CHECK(actions.set_category(batch_seeds, "dry-cat", true).ok());
        CHECK(actions.pause_torrents(batch_seeds, true).ok());
        CHECK(actions.resume_torrents(batch_seeds, true).ok());
        std::size_t log_after = 0;
        {
            std::lock_guard<std::mutex> lock(write_log_mutex);
            log_after = write_log.size();
        }
        CHECK_EQ(log_after, log_before + 5);
        write_endpoints_ok = false;
    }

    // Every write action has an explicit dry-run receipt and must not reach qB.
    const auto before_dry_tags = store.snapshot()->at("aaa")->tags;
    const std::vector<std::string> one_hash{"aaa"};
    const std::vector<std::string> one_tag{"dry-tag"};
    struct DryCase {
        const char* action;
        auto_qb::contracts::WriteReceipt receipt;
    };
    std::vector<DryCase> dry_cases;
    dry_cases.push_back({"remove_tags", actions.remove_tags(one_hash, one_tag, true)});
    dry_cases.push_back({"delete_tags", actions.delete_tags(one_tag, true)});
    dry_cases.push_back({"create_category", actions.create_category("dry-cat", true)});
    dry_cases.push_back({"set_category", actions.set_category(one_hash, "dry-cat", true)});
    dry_cases.push_back({"pause", actions.pause_torrents(one_hash, true)});
    dry_cases.push_back({"resume", actions.resume_torrents(one_hash, true)});
    dry_cases.push_back({"set_location", actions.set_location(one_hash, "/dry/path", true)});
    dry_cases.push_back({"delete", actions.delete_torrents(one_hash, true, true)});
    auto_qb::contracts::GlobalSpeedWriteRequest speed_request;
    speed_request.upload_kib_per_second = 128;
    speed_request.download_kib_per_second = 256;
    dry_cases.push_back({"set_global_speed_limits",
                         actions.set_global_speed_limits(speed_request, true)});
    for (const auto& item : dry_cases) {
        CHECK(item.receipt.ok());
        CHECK_EQ(item.receipt.status, std::string("ok"));
        CHECK_EQ(item.receipt.detail, std::string("dry_run"));
        CHECK_EQ(item.receipt.action, std::string(item.action));
    }
    CHECK(store.snapshot()->at("aaa")->tags == before_dry_tags);

    // qB HTTP failures are converted to error receipts; local mutation hooks do
    // not run after a failed remote write.
    const auto failed_remove = actions.remove_tags(one_hash, {"remote-failed"}, false);
    CHECK(!failed_remove.ok());
    CHECK_EQ(failed_remove.status, std::string("error"));
    CHECK(!failed_remove.detail.empty());
    CHECK(store.snapshot()->at("aaa")->tags == before_dry_tags);

    const auto failed_category = actions.create_category("remote-failed-cat", false);
    CHECK(!failed_category.ok());
    CHECK(!failed_category.detail.empty());
    const auto failed_pause = actions.pause_torrents(one_hash, false);
    CHECK(!failed_pause.ok());
    CHECK(!failed_pause.detail.empty());
    const auto failed_location =
        actions.set_location(one_hash, "/remote-failed/path", false);
    CHECK(!failed_location.ok());
    CHECK(!failed_location.detail.empty());
    force_upload_limit_500 = true;
    const auto failed_global = actions.set_global_speed_limits(
        std::optional<int>{1}, std::nullopt, false);
    force_upload_limit_500 = false;
    CHECK(!failed_global.ok());
    CHECK(!failed_global.detail.empty());

    // dlspeed normalization and incremental snapshot merge semantics:
    // negative/non-numeric values become 0, an omitted key preserves baseline,
    // and an explicit zero/positive value overwrites it.
    const auto check_parsed_speed = [&](int mode, std::int64_t expected, bool present) {
        torrents_info_mode = mode;
        const auto parsed = client.torrents_info();
        CHECK_EQ(parsed.size(), static_cast<std::size_t>(1));
        CHECK_EQ(parsed.front().download_speed, expected);
        CHECK_EQ(parsed.front().present_fields.contains("dlspeed"), present);
    };
    check_parsed_speed(1, 0, true);
    check_parsed_speed(2, 0, true);
    check_parsed_speed(3, 0, false);
    check_parsed_speed(4, 777, true);
    torrents_info_mode = 0;

    auto apply_speed_delta = [&](std::int64_t speed, bool include_speed, bool include_state) {
        auto_qb::contracts::SyncResult delta;
        delta.full_update = false;
        auto_qb::contracts::Torrent patch;
        patch.id = "aaa";
        patch.hash_v1 = "aaa";
        patch.download_speed = speed;
        if (include_speed) patch.present_fields.insert("dlspeed");
        if (include_state) {
            patch.state = "uploading";
            patch.present_fields.insert("state");
        }
        delta.torrents["aaa"] = std::move(patch);
        store.apply_sync(delta);
    };
    apply_speed_delta(456, true, false);
    CHECK_EQ(store.snapshot()->at("aaa")->download_speed, static_cast<std::int64_t>(456));
    apply_speed_delta(0, false, true);
    CHECK_EQ(store.snapshot()->at("aaa")->download_speed, static_cast<std::int64_t>(456));
    apply_speed_delta(0, true, false);
    CHECK_EQ(store.snapshot()->at("aaa")->download_speed, static_cast<std::int64_t>(0));
    apply_speed_delta(789, true, false);
    CHECK_EQ(store.snapshot()->at("aaa")->download_speed, static_cast<std::int64_t>(789));

    // Numeric transfer limits parse from qB JSON and are merged only when present;
    // a later payload omitting ratio_limit must not overwrite the earlier value.
    torrents_info_mode = 5;
    const auto limited_torrents = client.torrents_info();
    CHECK_EQ(limited_torrents.size(), static_cast<std::size_t>(1));
    CHECK_EQ(limited_torrents.front().ratio_limit, 2.5);
    CHECK_EQ(limited_torrents.front().seeding_time_limit, static_cast<std::int64_t>(120));
    CHECK(limited_torrents.front().present_fields.contains("ratio_limit"));
    CHECK(limited_torrents.front().present_fields.contains("seeding_time_limit"));
    {
        auto_qb::contracts::SyncResult delta;
        delta.full_update = false;
        delta.torrents["aaa"] = limited_torrents.front().clone();
        store.apply_sync(delta);
    }
    const auto limited_store_torrent = store.snapshot()->at("aaa");
    CHECK(limited_store_torrent != nullptr);
    CHECK_EQ(limited_store_torrent->ratio_limit, 2.5);
    CHECK_EQ(limited_store_torrent->seeding_time_limit, static_cast<std::int64_t>(120));

    torrents_info_mode = 6;
    const auto seeding_only = client.torrents_info();
    CHECK_EQ(seeding_only.size(), static_cast<std::size_t>(1));
    CHECK_EQ(seeding_only.front().seeding_time_limit, static_cast<std::int64_t>(456));
    CHECK(!seeding_only.front().present_fields.contains("ratio_limit"));
    {
        auto_qb::contracts::SyncResult delta;
        delta.full_update = false;
        delta.torrents["aaa"] = seeding_only.front().clone();
        store.apply_sync(delta);
    }
    const auto merged_limits = store.snapshot()->at("aaa");
    CHECK(merged_limits != nullptr);
    CHECK_EQ(merged_limits->ratio_limit, 2.5);
    CHECK_EQ(merged_limits->seeding_time_limit, static_cast<std::int64_t>(456));
    torrents_info_mode = 0;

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