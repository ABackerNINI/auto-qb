#include "test_framework.hpp"

#include <httplib.h>

#include <atomic>
#include <cmath>
#include <limits>
#include <map>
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
    std::atomic<int> server_state_mode{0};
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
    std::atomic<bool> force_info_500{false};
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
        if (server_state_mode.load() == 1) {
            res.set_content(
                R"({"rid":8,"full_update":false,"server_state":{"use_alt_speed_limits":true}})",
                "application/json");
            return;
        }
        if (server_state_mode.load() == 2) {
            res.set_content(R"({"rid":9,"full_update":false})", "application/json");
            return;
        }
        if (server_state_mode.load() == 3) {
            res.set_content(
                R"({"rid":10,"full_update":true,"server_state":{"connection_status":"firewalled","use_alt_speed_limits":false,"dht_nodes":99}})",
                "application/json");
            return;
        }
        if (server_state_mode.load() == 4) {
            res.set_content(R"({"rid":11,"full_update":false,"server_state":"not-an-object"})",
                            "application/json");
            return;
        }
        if (server_state_mode.load() == 5) {
            res.set_content("{not-json", "application/json");
            return;
        }
        res.set_content(
            R"({"rid":7,"full_update":true,"server_state":{"connection_status":"connected","use_alt_speed_limits":false,"dl_info_speed":1234},"torrents":{"aaa":{"name":"A","hash":"aaa","size":2048,"tags":"old","save_path":"/downloads","category":"","state":"uploading","tracker":"http://t"}}})",
            "application/json");
    });
    std::atomic<int> files_calls{0};
    std::atomic<int> trackers_calls{0};
    server.Get("/api/v2/torrents/files", [&](const httplib::Request& req, httplib::Response& res) {
        ++files_calls;
        captured_files_hash = req.get_param_value("hash");
        if (captured_files_hash == "aaa") {
            res.set_content(R"([{"index":0,"name":"file.bin","size":10}])", "application/json");
        } else {
            res.set_content("[]", "application/json");
        }
    });
    server.Get("/api/v2/torrents/trackers", [&](const httplib::Request& req, httplib::Response& res) {
        ++trackers_calls;
        captured_trackers_hash = req.get_param_value("hash");
        if (captured_trackers_hash == "aaa") {
            res.set_content(R"([{"url":"http://t/announce","tier":1}])", "application/json");
        } else {
            res.set_content("[]", "application/json");
        }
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
        if (force_info_500.load()) { res.status = 500; return; }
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
            case 7:
                res.set_content(
                    R"([{"hash":"aaa","upspeed":4321,"num_leechs":11,"num_incomplete":12,"last_activity":1700000101,"time_active":3601,"seen_complete":1700000102,"download_path":"/data/dl","creation_date":1700000001,"f_l_piece_prio":true,"max_ratio":1.5,"max_seeding_time":120,"max_inactive_seeding_time":60,"reannounce":5,"reannounce_in":180,"has_other_announce_error":true,"popularity":2.5,"downloaded_session":900,"uploaded_session":800}])",
                    "application/json");
                break;
            case 8:
                // 新字段全部缺键：应回落 DTO 默认值且不进 present_fields。
                res.set_content(R"([{"hash":"aaa"}])", "application/json");
                break;
            case 9:
                // 新字段错类型（字符串/布尔/数字反用）：应回落 DTO 默认值。
                res.set_content(
                    R"([{"hash":"aaa","upspeed":"fast","num_leechs":true,"last_activity":"x","download_path":123,"f_l_piece_prio":"yes","max_ratio":"x","popularity":false}])",
                    "application/json");
                break;
            case 10:
                // 增量 patch 只带一个新字段：其余新字段须保留 store 基线。
                res.set_content(R"([{"hash":"aaa","last_activity":1700000200}])", "application/json");
                break;
            case 11:
                // v2-only 种子: 无 hash/infohash_v1, 仅 infohash_v2。
                res.set_content(R"([{"infohash_v2":"v2only"}])", "application/json");
                break;
            default:
                res.set_content("[]", "application/json");
                break;
        }
    });
    // S2: qB WebUI API endpoints for the remaining 98-route contract.
    std::atomic<int> categories_mode{0};
    std::atomic<int> tags_mode{0};
    std::atomic<int> speed_mode_value{0};
    std::atomic<int> preferences_mode{0};
    std::atomic<bool> force_preferences_500{false};
    std::atomic<bool> force_write_500{false};
    std::atomic<int> force_new_read_401{0};
    std::atomic<int> force_new_write_401{0};
    std::atomic<int> new_write_calls{0};
    std::string last_write_path;
    std::map<std::string, std::string> last_form;
    std::mutex last_form_mutex;
    // One-shot 401/403 injection for post_write/get_with_reauth retry coverage.
    const auto reject_once = [](std::atomic<int>& mode, httplib::Response& res) {
        const int value = mode.exchange(0);
        if (value == 1 || value == 2) {
            res.status = value == 1 ? 401 : 403;
            return true;
        }
        return false;
    };
    auto capture_write = [&](const char* path) {
        return [&, path](const httplib::Request& req, httplib::Response& res) {
            ++new_write_calls;
            {
                std::lock_guard<std::mutex> lock(last_form_mutex);
                last_write_path = path;
                last_form.clear();
                for (const auto& kv : req.params) last_form[kv.first] = kv.second;
            }
            if (reject_once(force_new_write_401, res)) return;
            if (force_write_500.load()) res.status = 500;
        };
    };
    server.Get("/api/v2/torrents/categories", [&](const httplib::Request&, httplib::Response& res) {
        if (reject_once(force_new_read_401, res)) return;
        switch (categories_mode.load()) {
            case 1:
                res.set_content("{not-json", "application/json");
                return;
            case 2:
                res.set_content("[]", "application/json");
                return;
            case 3:
                res.set_content(
                    R"({"Movies":{"save_path":"/movies"},"Bad":"scalar","Also":[1,2],"TV":{"savePath":"/tv"}})",
                    "application/json");
                return;
            default:
                res.set_content(R"({"Movies":{"save_path":"/movies"},"TV":{"savePath":"/tv"}})",
                                "application/json");
                return;
        }
    });
    server.Get("/api/v2/torrents/tags", [&](const httplib::Request&, httplib::Response& res) {
        if (reject_once(force_new_read_401, res)) return;
        switch (tags_mode.load()) {
            case 1:
                res.set_content("{not-json", "application/json");
                return;
            case 2:
                res.set_content("{}", "application/json");
                return;
            case 3:
                res.set_content(R"(["x",42,"x","",null,"y"])","application/json");
                return;
            case 4:
                res.status = 500;
                res.set_content("", "application/json");
                return;
            default:
                res.set_content(R"(["Tag A","Tag B",""])","application/json");
                return;
        }
    });
    server.Get("/api/v2/transfer/speedLimitsMode", [&](const httplib::Request&, httplib::Response& res) {
        if (reject_once(force_new_read_401, res)) return;
        switch (speed_mode_value.load()) {
            case 1: res.set_content("1", "text/plain"); break;
            case 2: res.set_content("invalid", "text/plain"); break;
            case 3: res.status = 500; break;
            case 4: res.set_content("2", "text/plain"); break;
            case 5: res.set_content("1abc", "text/plain"); break;
            case 6: res.set_content("", "text/plain"); break;
            case 7: res.set_content(R"("1")", "application/json"); break;
            default: res.set_content("0", "text/plain"); break;
        }
    });
    server.Get("/api/v2/app/preferences", [&](const httplib::Request&, httplib::Response& res) {
        if (reject_once(force_new_read_401, res)) return;
        if (force_preferences_500.load()) {
            res.status = 500;
            return;
        }
        switch (preferences_mode.load()) {
            case 1: res.set_content(R"({"other":1})", "application/json"); break;
            case 2: res.set_content(R"({"alt_up_limit":-100,"alt_dl_limit":-2048})",
                                    "application/json"); break;
            case 3: res.set_content(R"({"alt_up_limit":"fast","alt_dl_limit":true})",
                                    "application/json"); break;
            case 4: res.set_content("{bad", "application/json"); break;
            case 5: res.set_content("[1,2]", "application/json"); break;
            case 6: res.set_content(R"({"alt_up_limit":1e30,"alt_dl_limit":1e308})",
                                    "application/json"); break;
            default:
                res.set_content(R"({"alt_up_limit":51200,"alt_dl_limit":102400})",
                                "application/json");
                break;
        }
    });
    for (const char* path : {
             "/api/v2/torrents/reannounce", "/api/v2/torrents/recheck",
             "/api/v2/torrents/setUploadLimit", "/api/v2/torrents/rename",
             "/api/v2/torrents/topPrio", "/api/v2/torrents/increasePrio",
             "/api/v2/torrents/decreasePrio", "/api/v2/torrents/bottomPrio",
             "/api/v2/torrents/setForceStart", "/api/v2/torrents/setAutoManagement",
             "/api/v2/torrents/addTrackers", "/api/v2/torrents/removeTrackers",
             "/api/v2/torrents/filePrio", "/api/v2/torrents/renameFile",
             "/api/v2/torrents/renameFolder", "/api/v2/torrents/setShareLimits",
             "/api/v2/transfer/toggleSpeedLimitsMode", "/api/v2/app/setPreferences",
             "/api/v2/app/shutdown"}) {
        server.Post(path, capture_write(path));
    }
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
    // r3-F20: direct SyncResult::server_state_json contract assertions.
    CHECK(!sync.server_state_json.empty());
    CHECK_EQ(auto_qb::contracts::WebJson::parse(sync.server_state_json)["dl_info_speed"],
             1234LL);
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

    // torrent_present: 按 hash 直查, 会话级事实; 查询失败返回 nullopt, 不假存在。
    torrents_info_mode = 1;
    CHECK_EQ(client.torrent_present("aaa"), std::optional<bool>(true));
    CHECK_EQ(client.torrent_present("zzz"), std::optional<bool>(false));
    // v2-only 种子: 命中须比对 infohash_v2, 不误判 false。
    torrents_info_mode = 11;
    CHECK_EQ(client.torrent_present("v2only"), std::optional<bool>(true));
    CHECK_EQ(client.torrent_present("aaa"), std::optional<bool>(false));
    torrents_info_mode = 0;
    CHECK_EQ(client.torrent_present("aaa"), std::optional<bool>(false));
    force_info_500 = true;
    CHECK(!client.torrent_present("aaa").has_value());
    force_info_500 = false;
    // 空串入参直接返回 nullopt, 不发查询。
    CHECK(!client.torrent_present("").has_value());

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

    // issue 1038 P1: qB sync 增量字段解析 + present_fields 键标记。
    torrents_info_mode = 7;
    const auto sync_fields = client.torrents_info();
    CHECK_EQ(sync_fields.size(), static_cast<std::size_t>(1));
    const auto& parsed_sync = sync_fields.front();
    CHECK_EQ(parsed_sync.upload_speed, std::int64_t{4321});
    CHECK_EQ(parsed_sync.num_leechs, 11);
    CHECK_EQ(parsed_sync.num_incomplete, 12);
    CHECK_EQ(parsed_sync.last_activity, std::int64_t{1700000101});
    CHECK_EQ(parsed_sync.time_active, std::int64_t{3601});
    CHECK_EQ(parsed_sync.seen_complete, std::int64_t{1700000102});
    CHECK_EQ(parsed_sync.download_path, std::string("/data/dl"));
    CHECK_EQ(parsed_sync.creation_date, std::int64_t{1700000001});
    CHECK(parsed_sync.f_l_piece_prio);
    CHECK_EQ(parsed_sync.max_ratio, 1.5);
    CHECK_EQ(parsed_sync.max_seeding_time, std::int64_t{120});
    CHECK_EQ(parsed_sync.max_inactive_seeding_time, std::int64_t{60});
    CHECK_EQ(parsed_sync.reannounce, std::int64_t{5});
    CHECK_EQ(parsed_sync.reannounce_in, std::int64_t{180});
    CHECK(parsed_sync.has_other_announce_error);
    CHECK_EQ(parsed_sync.popularity, 2.5);
    CHECK_EQ(parsed_sync.downloaded_session, std::int64_t{900});
    CHECK_EQ(parsed_sync.uploaded_session, std::int64_t{800});
    for (const char* key : {"upspeed", "num_leechs", "num_incomplete", "last_activity",
                            "time_active", "seen_complete", "download_path", "creation_date",
                            "f_l_piece_prio", "max_ratio", "max_seeding_time",
                            "max_inactive_seeding_time", "reannounce", "reannounce_in",
                            "has_other_announce_error", "popularity", "downloaded_session",
                            "uploaded_session"}) {
        CHECK(parsed_sync.present_fields.contains(key));
    }
    // 缺键/错类型回落 DTO 默认值，且不得进 present_fields。
    const auto check_new_field_defaults = [](const auto_qb::contracts::Torrent& t) {
        CHECK_EQ(t.upload_speed, std::int64_t{0});
        CHECK_EQ(t.num_leechs, 0);
        CHECK_EQ(t.num_incomplete, 0);
        CHECK_EQ(t.last_activity, std::int64_t{-1});
        CHECK_EQ(t.time_active, std::int64_t{0});
        CHECK_EQ(t.seen_complete, std::int64_t{-1});
        CHECK_EQ(t.download_path, std::string());
        CHECK_EQ(t.creation_date, std::int64_t{0});
        CHECK(!t.f_l_piece_prio);
        CHECK_EQ(t.max_ratio, -1.0);
        CHECK_EQ(t.max_seeding_time, std::int64_t{-1});
        CHECK_EQ(t.max_inactive_seeding_time, std::int64_t{-1});
        CHECK_EQ(t.reannounce, std::int64_t{0});
        CHECK_EQ(t.reannounce_in, std::int64_t{0});
        CHECK(!t.has_other_announce_error);
        CHECK_EQ(t.popularity, 0.0);
        CHECK_EQ(t.downloaded_session, std::int64_t{0});
        CHECK_EQ(t.uploaded_session, std::int64_t{0});
    };
    for (const int mode : {8, 9}) {
        torrents_info_mode = mode;
        const auto rows = client.torrents_info();
        CHECK_EQ(rows.size(), static_cast<std::size_t>(1));
        check_new_field_defaults(rows.front());
        for (const char* key : {"upspeed", "num_leechs", "num_incomplete", "last_activity",
                                "time_active", "seen_complete", "download_path", "creation_date",
                                "f_l_piece_prio", "max_ratio", "max_seeding_time",
                                "max_inactive_seeding_time", "reannounce", "reannounce_in",
                                "has_other_announce_error", "popularity", "downloaded_session",
                                "uploaded_session"}) {
            CHECK(!rows.front().present_fields.contains(key));
        }
    }
    // 增量 patch 只带一个新字段：其余新字段保留 store 基线。
    torrents_info_mode = 7;
    const auto full_rows = client.torrents_info();
    {
        auto_qb::contracts::SyncResult full;
        full.full_update = true;
        full.torrents["aaa"] = full_rows.front().clone();
        store.apply_sync(full);
    }
    torrents_info_mode = 10;
    const auto patch_rows = client.torrents_info();
    {
        auto_qb::contracts::SyncResult patch;
        patch.full_update = false;
        patch.torrents["aaa"] = patch_rows.front().clone();
        store.apply_sync(patch);
    }
    const auto merged_new_fields = store.snapshot()->at("aaa");
    CHECK(merged_new_fields != nullptr);
    CHECK_EQ(merged_new_fields->last_activity, std::int64_t{1700000200});
    CHECK_EQ(merged_new_fields->upload_speed, std::int64_t{4321});
    CHECK_EQ(merged_new_fields->num_leechs, 11);
    CHECK_EQ(merged_new_fields->download_path, std::string("/data/dl"));
    CHECK_EQ(merged_new_fields->max_ratio, 1.5);
    CHECK(merged_new_fields->f_l_piece_prio);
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

    // S2: server_state from sync/maindata (full + incremental key merge).
    CHECK_EQ(client.server_state()["connection_status"], std::string("connected"));
    CHECK_EQ(client.server_state()["dl_info_speed"], 1234LL);
    CHECK_EQ(client.server_state()["use_alt_speed_limits"], false);
    server_state_mode = 1;
    const auto incremental_state = client.sync_maindata(7, false);
    CHECK_EQ(auto_qb::contracts::WebJson::parse(incremental_state.server_state_json)
                 ["use_alt_speed_limits"],
             true);
    CHECK_EQ(client.server_state()["use_alt_speed_limits"], true);
    CHECK_EQ(client.server_state()["connection_status"], std::string("connected"));
    server_state_mode = 2;
    const auto no_state_sync = client.sync_maindata(8, false);
    CHECK(no_state_sync.server_state_json.empty());
    CHECK_EQ(client.server_state()["use_alt_speed_limits"], true);
    // r1-F4: full_update merges by key; non-object/malformed payloads keep old truth.
    server_state_mode = 3;
    const auto full_state = client.sync_maindata(9, true);
    CHECK_EQ(auto_qb::contracts::WebJson::parse(full_state.server_state_json)["dht_nodes"],
             99LL);
    CHECK_EQ(client.server_state()["connection_status"], std::string("firewalled"));
    CHECK_EQ(client.server_state()["use_alt_speed_limits"], false);
    CHECK_EQ(client.server_state()["dht_nodes"], 99LL);
    CHECK_EQ(client.server_state()["dl_info_speed"], 1234LL);
    server_state_mode = 4;
    const auto nonobject_state = client.sync_maindata(10, false);
    CHECK(nonobject_state.server_state_json.empty());
    CHECK_EQ(client.server_state()["connection_status"], std::string("firewalled"));
    CHECK_EQ(client.server_state()["dht_nodes"], 99LL);
    server_state_mode = 5;
    bool bad_server_sync_threw = false;
    try {
        (void)client.sync_maindata(10, false);
    } catch (const std::exception&) {
        bad_server_sync_threw = true;
    }
    CHECK(bad_server_sync_threw);
    CHECK_EQ(client.server_state()["connection_status"], std::string("firewalled"));
    server_state_mode = 0;

    // S2: live categories, speed mode and alt speed limits.
    const auto cats = client.categories();
    CHECK_EQ(cats.size(), static_cast<std::size_t>(2));
    CHECK_EQ(cats.at("Movies"), std::string("/movies"));
    CHECK_EQ(cats.at("TV"), std::string("/tv"));

    // r2-F17: categories malformed payloads and non-object values skipped.
    categories_mode = 1;
    bool cats_parse_failed = false;
    try {
        (void)client.categories();
    } catch (const std::exception& e) {
        // simdjson's lazy iterate may surface bad JSON as ParseFailure or
        // runtime_error at get_object(); both carry the locked contract text.
        cats_parse_failed = std::string(e.what()) == "qB categories invalid payload";
    }
    CHECK(cats_parse_failed);
    categories_mode = 2;
    bool cats_shape_threw = false;
    try {
        (void)client.categories();
    } catch (const std::runtime_error& e) {
        cats_shape_threw = std::string(e.what()) == "qB categories invalid payload";
    }
    CHECK(cats_shape_threw);
    categories_mode = 3;
    const auto cats_mixed = client.categories();
    CHECK_EQ(cats_mixed.size(), static_cast<std::size_t>(2));
    CHECK_EQ(cats_mixed.at("Movies"), std::string("/movies"));
    CHECK_EQ(cats_mixed.at("TV"), std::string("/tv"));
    categories_mode = 0;

    // B4: tags endpoint returns string array; empty tag dropped.
    const auto tags = client.tags();
    CHECK_EQ(tags.size(), static_cast<std::size_t>(2));
    CHECK_EQ(tags.at(0), std::string("Tag A"));
    CHECK_EQ(tags.at(1), std::string("Tag B"));
    tags_mode = 1;
    bool tags_parse_failed = false;
    try {
        (void)client.tags();
    } catch (const std::exception&) {
        tags_parse_failed = true;
    }
    CHECK(tags_parse_failed);
    tags_mode = 2;
    bool tags_shape_threw = false;
    try {
        (void)client.tags();
    } catch (const std::runtime_error&) {
        tags_shape_threw = true;
    }
    CHECK(tags_shape_threw);
    tags_mode = 3;
    // 混合类型: 数字/null/空串丢弃; 重复在解析层保留(去重属合并层)。
    const auto tags_mixed = client.tags();
    CHECK_EQ(tags_mixed.size(), static_cast<std::size_t>(3));
    CHECK(tags_mixed.at(0) == std::string("x"));
    CHECK(tags_mixed.at(1) == std::string("x"));
    CHECK(tags_mixed.at(2) == std::string("y"));
    tags_mode = 4;
    bool tags_http_failed = false;
    try {
        (void)client.tags();
    } catch (const std::runtime_error&) {
        tags_http_failed = true;
    }
    CHECK(tags_http_failed);
    tags_mode = 0;

    CHECK_EQ(client.speed_limits_mode().value_or(-1), 0);
    speed_mode_value = 1;
    CHECK_EQ(client.speed_limits_mode().value_or(-1), 1);
    speed_mode_value = 2;
    CHECK(!client.speed_limits_mode().has_value());
    speed_mode_value = 3;
    bool mode_threw = false;
    try {
        (void)client.speed_limits_mode();
    } catch (const auto_qb::contracts::HttpStatusError& error) {
        mode_threw = error.http_status() == 500;
    }
    CHECK(mode_threw);
    // r1-F7: strict mode parsing ("2"/"1abc"/empty) and alt limit normalization.
    for (const int mode : {4, 5, 6}) {
        speed_mode_value = mode;
        CHECK(!client.speed_limits_mode().has_value());
    }
    // r3-F22: quoted JSON-string speedLimitsMode response.
    speed_mode_value = 7;
    CHECK_EQ(client.speed_limits_mode().value_or(-1), 1);
    speed_mode_value = 0;
    const auto alt = client.alt_speed_limits();
    CHECK(alt.has_value());
    CHECK_EQ(alt->upload_kib, 50LL);
    CHECK_EQ(alt->download_kib, 100LL);
    for (const int mode : {1, 2, 3}) {
        preferences_mode = mode;
        const auto zero_alt = client.alt_speed_limits();
        CHECK(zero_alt.has_value());
        CHECK_EQ(zero_alt->upload_kib, 0LL);
        CHECK_EQ(zero_alt->download_kib, 0LL);
    }
    preferences_mode = 4;
    bool malformed_prefs_threw = false;
    try {
        (void)client.alt_speed_limits();
    } catch (const std::exception&) {
        malformed_prefs_threw = true;
    }
    CHECK(malformed_prefs_threw);
    preferences_mode = 5;
    bool nonobject_prefs_threw = false;
    try {
        (void)client.alt_speed_limits();
    } catch (const std::exception&) {
        nonobject_prefs_threw = true;
    }
    CHECK(nonobject_prefs_threw);
    // r3-F18: huge finite / non-finite alt limits clamp safely before int64 cast.
    preferences_mode = 6;
    const auto huge_alt = client.alt_speed_limits();
    CHECK(huge_alt.has_value());
    CHECK_EQ(huge_alt->upload_kib,
             std::numeric_limits<std::int64_t>::max() / 1024);
    CHECK_EQ(huge_alt->download_kib,
             std::numeric_limits<std::int64_t>::max() / 1024);
    preferences_mode = 0;
    force_preferences_500 = true;
    bool prefs_threw = false;
    try {
        (void)client.alt_speed_limits();
    } catch (const std::exception&) {
        prefs_threw = true;
    }
    CHECK(prefs_threw);
    force_preferences_500 = false;

    // S2: every new WebUI write method hits the exact qB path and form shape.
    const auto check_write = [&](const char* path,
                                 const std::map<std::string, std::string>& expected) {
        std::lock_guard<std::mutex> lock(last_form_mutex);
        CHECK_EQ(last_write_path, std::string(path));
        bool same = last_form.size() == expected.size();
        for (const auto& kv : expected) {
            const auto it = last_form.find(kv.first);
            if (it == last_form.end() || it->second != kv.second) same = false;
        }
        CHECK(same);
    };
    client.reannounce({"a", "b"});
    check_write("/api/v2/torrents/reannounce", {{"hashes", "a|b"}});
    client.recheck({"a"});
    check_write("/api/v2/torrents/recheck", {{"hashes", "a"}});
    client.set_upload_limit({"a", "b"}, 20480);
    check_write("/api/v2/torrents/setUploadLimit", {{"hashes", "a|b"}, {"limit", "20480"}});
    client.set_upload_limit({"a"}, -1);
    check_write("/api/v2/torrents/setUploadLimit", {{"hashes", "a"}, {"limit", "0"}});
    client.rename("a", "new name");
    check_write("/api/v2/torrents/rename", {{"hash", "a"}, {"name", "new name"}});
    for (const auto& [action, path] : std::vector<std::pair<std::string, std::string>>{
             {"top", "/api/v2/torrents/topPrio"},
             {"up", "/api/v2/torrents/increasePrio"},
             {"down", "/api/v2/torrents/decreasePrio"},
             {"bottom", "/api/v2/torrents/bottomPrio"}}) {
        client.queue({"a", "b"}, action);
        check_write(path.c_str(), {{"hashes", "a|b"}});
    }
    bool bad_queue_threw = false;
    try {
        client.queue({"a"}, "unknown");
    } catch (const std::invalid_argument&) {
        bad_queue_threw = true;
    }
    CHECK(bad_queue_threw);
    client.toggle_force_start({"a"}, true);
    check_write("/api/v2/torrents/setForceStart", {{"hashes", "a"}, {"value", "true"}});
    client.set_auto_tmm({"a"}, false);
    check_write("/api/v2/torrents/setAutoManagement", {{"hashes", "a"}, {"enable", "false"}});
    client.add_trackers("a", {"http://t/1", "http://t/2"});
    check_write("/api/v2/torrents/addTrackers",
                {{"hash", "a"}, {"urls", "http://t/1\nhttp://t/2"}});
    client.remove_trackers("a", {"http://t/1", "http://t/2"});
    check_write("/api/v2/torrents/removeTrackers",
                {{"hash", "a"}, {"urls", "http://t/1|http://t/2"}});
    client.file_priority("a", {0, 2}, 6);
    check_write("/api/v2/torrents/filePrio", {{"hash", "a"}, {"id", "0|2"}, {"priority", "6"}});
    client.rename_file("a", "old.bin", "new.bin");
    check_write("/api/v2/torrents/renameFile",
                {{"hash", "a"}, {"oldPath", "old.bin"}, {"newPath", "new.bin"}});
    client.rename_folder("a", "old", "new");
    check_write("/api/v2/torrents/renameFolder",
                {{"hash", "a"}, {"oldPath", "old"}, {"newPath", "new"}});
    client.set_share_limits({"a"}, -2.0, -1, 120);
    check_write("/api/v2/torrents/setShareLimits",
                {{"hashes", "a"},
                 {"ratioLimit", "-2.0"},
                 {"seedingTimeLimit", "-1"},
                 {"inactiveSeedingTimeLimit", "120"},
                 {"shareLimitsMode", "Default"},
                 {"shareLimitAction", "Default"}});
    client.set_share_limits({"a"}, 2.5, 30, -2, "MatchAny", "Stop");
    std::string ratio_limit;
    {
        std::lock_guard<std::mutex> lock(last_form_mutex);
        CHECK_EQ(last_write_path, std::string("/api/v2/torrents/setShareLimits"));
        ratio_limit = last_form.at("ratioLimit");
        CHECK_EQ(last_form.at("shareLimitsMode"), std::string("MatchAny"));
        CHECK_EQ(last_form.at("shareLimitAction"), std::string("Stop"));
    }
    CHECK(std::abs(std::stod(ratio_limit) - 2.5) < 0.001);
    client.toggle_alt_speed();
    check_write("/api/v2/transfer/toggleSpeedLimitsMode", {});
    // r3-F21: single-sided nullopt and negative clamp branches.
    client.set_alt_speed_limits(50, std::nullopt);
    check_write("/api/v2/app/setPreferences", {{"json", R"({"alt_up_limit":51200})"}});
    client.set_alt_speed_limits(std::nullopt, 60);
    check_write("/api/v2/app/setPreferences", {{"json", R"({"alt_dl_limit":61440})"}});
    client.set_alt_speed_limits(-1, -2);
    check_write("/api/v2/app/setPreferences", {{"json", R"({"alt_up_limit":0,"alt_dl_limit":0})"}});
    client.set_alt_speed_limits(100, 0);
    check_write("/api/v2/app/setPreferences", {{"json", R"({"alt_up_limit":102400,"alt_dl_limit":0})"}});
    client.app_shutdown();
    check_write("/api/v2/app/shutdown", {});
    force_write_500 = true;
    bool s2_write_threw = false;
    try {
        client.reannounce({"a"});
    } catch (const auto_qb::contracts::HttpStatusError& error) {
        s2_write_threw = error.http_status() == 500;
    }
    CHECK(s2_write_threw);
    force_write_500 = false;

    // S2: WriteActions bridges honor dry_run/noop/error semantics.
    CHECK_EQ(actions.reannounce_torrents({"aaa"}, true).detail, std::string("dry_run"));
    CHECK_EQ(actions.reannounce_torrents({}, false).detail, std::string("noop"));
    CHECK(actions.reannounce_torrents({"aaa"}, false).ok());
    // r2-F14: reannounce_torrents error receipt preserves HTTP failure detail.
    force_write_500 = true;
    const auto reannounce_error = actions.reannounce_torrents({"aaa"}, false);
    force_write_500 = false;
    CHECK(!reannounce_error.ok());
    CHECK_EQ(reannounce_error.status, std::string("error"));
    CHECK(reannounce_error.detail.find("HTTP 500") != std::string::npos);
    CHECK_EQ(actions.set_upload_limit({"aaa"}, 4096, true).detail, std::string("dry_run"));
    CHECK_EQ(actions.set_upload_limit({}, 4096, false).detail, std::string("noop"));
    CHECK(actions.set_upload_limit({"aaa"}, 4096, false).ok());
    CHECK_EQ(store.snapshot()->at("aaa")->up_limit, static_cast<std::int64_t>(4096));
    force_write_500 = true;
    const auto upload_limit_error = actions.set_upload_limit({"aaa"}, 8192, false);
    force_write_500 = false;
    CHECK(!upload_limit_error.ok());
    CHECK_EQ(upload_limit_error.status, std::string("error"));
    CHECK(upload_limit_error.detail.find("HTTP 500") != std::string::npos);
    CHECK_EQ(store.snapshot()->at("aaa")->up_limit, static_cast<std::int64_t>(4096));

    // r1-F8: negative limit normalization, unknown id and same-value snapshot identity.
    const auto snap_before_updates = store.snapshot();
    CHECK(actions.set_upload_limit({"aaa"}, -5, false).ok());
    check_write("/api/v2/torrents/setUploadLimit", {{"hashes", "aaa"}, {"limit", "0"}});
    CHECK_EQ(store.snapshot()->at("aaa")->up_limit, static_cast<std::int64_t>(0));
    const auto snap_after_negative = store.snapshot();
    CHECK(actions.set_upload_limit({"unknown-id"}, 1234, false).ok());
    CHECK(store.snapshot() == snap_after_negative);
    CHECK(actions.set_upload_limit({"aaa"}, 0, false).ok());
    CHECK(store.snapshot() == snap_after_negative);
    CHECK(snap_before_updates != snap_after_negative);

    // r1-F6: cache invalidation on tracker/file/rename/upload writes and empty-input no-ops.
    const int files_before = files_calls.load();
    const int trackers_before = trackers_calls.load();
    (void)client.torrents_files("aaa");
    (void)client.torrents_trackers("aaa");
    CHECK_EQ(files_calls.load(), files_before + 1);
    CHECK_EQ(trackers_calls.load(), trackers_before + 1);
    (void)client.torrents_files("aaa");
    (void)client.torrents_trackers("aaa");
    CHECK_EQ(files_calls.load(), files_before + 1);
    CHECK_EQ(trackers_calls.load(), trackers_before + 1);
    const auto check_cache_invalidation = [&](auto&& call) {
        const int f = files_calls.load();
        const int t = trackers_calls.load();
        call();
        (void)client.torrents_files("aaa");
        (void)client.torrents_trackers("aaa");
        CHECK_EQ(files_calls.load(), f + 1);
        CHECK_EQ(trackers_calls.load(), t + 1);
    };
    check_cache_invalidation([&] { client.set_upload_limit({"aaa"}, 1024); });
    check_cache_invalidation([&] { client.add_trackers("aaa", {"http://t/3"}); });
    check_cache_invalidation([&] { client.remove_trackers("aaa", {"http://t/3"}); });
    check_cache_invalidation([&] { client.file_priority("aaa", {0}, 6); });
    check_cache_invalidation([&] { client.rename_file("aaa", "o", "n"); });
    check_cache_invalidation([&] { client.rename_folder("aaa", "o", "n"); });
    const int writes_before_noop = new_write_calls.load();
    client.reannounce({});
    client.recheck({""});
    client.set_upload_limit({}, 1);
    client.rename("", "x");
    client.rename("a", "");
    client.toggle_force_start({}, true);
    client.set_auto_tmm({}, true);
    client.add_trackers("", {"u"});
    client.add_trackers("a", {});
    client.remove_trackers("", {"u"});
    client.remove_trackers("a", {});
    client.file_priority("a", {}, 1);
    client.file_priority("", {0}, 1);
    client.rename_file("a", "", "n");
    client.rename_folder("a", "o", "");
    client.set_share_limits({}, 1, 1, 1);
    client.set_alt_speed_limits(std::nullopt, std::nullopt);
    bool noop_queue_threw = false;
    try {
        client.queue({"a"}, "unknown");
    } catch (const std::invalid_argument&) {
        noop_queue_threw = true;
    }
    CHECK(noop_queue_threw);
    CHECK_EQ(new_write_calls.load(), writes_before_noop);

    // r1-F5: 401/403 one-shot reauth coverage on all new GET and POST endpoints.
    const auto check_reauth = [&](auto&& call) {
        const int logins = login_calls.load();
        force_new_read_401 = 1;
        call();
        CHECK_EQ(login_calls.load(), logins + 1);
        force_new_read_401 = 2;
        call();
        CHECK_EQ(login_calls.load(), logins + 2);
    };
    const auto check_write_reauth = [&](auto&& call) {
        const int logins = login_calls.load();
        force_new_write_401 = 1;
        call();
        CHECK_EQ(login_calls.load(), logins + 1);
        force_new_write_401 = 2;
        call();
        CHECK_EQ(login_calls.load(), logins + 2);
    };
    check_reauth([&] { CHECK_EQ(client.categories().size(), 2U); });
    check_reauth([&] { CHECK_EQ(client.speed_limits_mode().value_or(-1), 0); });
    check_reauth([&] { CHECK_EQ(client.alt_speed_limits()->download_kib, 100LL); });
    check_write_reauth([&] { client.reannounce({"a"}); });
    check_write_reauth([&] { client.recheck({"a"}); });
    check_write_reauth([&] { client.set_upload_limit({"a"}, 1); });
    check_write_reauth([&] { client.rename("a", "n"); });
    check_write_reauth([&] { client.queue({"a"}, "top"); });
    check_write_reauth([&] { client.toggle_force_start({"a"}, true); });
    check_write_reauth([&] { client.set_auto_tmm({"a"}, true); });
    check_write_reauth([&] { client.add_trackers("a", {"u"}); });
    check_write_reauth([&] { client.remove_trackers("a", {"u"}); });
    check_write_reauth([&] { client.file_priority("a", {0}, 1); });
    check_write_reauth([&] { client.rename_file("a", "o", "n"); });
    check_write_reauth([&] { client.rename_folder("a", "o", "n"); });
    check_write_reauth([&] { client.set_share_limits({"a"}, -2, -1, -1); });
    check_write_reauth([&] { client.toggle_alt_speed(); });
    check_write_reauth([&] { client.set_alt_speed_limits(1, 1); });
    check_write_reauth([&] { client.app_shutdown(); });

    server.stop();
    thread.join();
    return auto_qb::test::finish("qb_client");
}