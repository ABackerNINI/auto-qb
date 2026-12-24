#include "test_framework.hpp"

#include <atomic>
#include <filesystem>
#include <fstream>
#include <httplib.h>
#include <map>
#include <mutex>
#include <nlohmann/json.hpp>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/write_actions/write_actions.hpp"

namespace {

using Json = nlohmann::ordered_json;

std::string read_file(const std::filesystem::path& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) throw std::runtime_error("cannot read " + path.string());
    std::ostringstream buffer;
    buffer << in.rdbuf();
    return buffer.str();
}

struct RecordedRequest {
    std::string method;
    std::string path;
    std::string query;
    std::map<std::string, std::string> form;
};

std::string fixture_response(const std::filesystem::path& golden, const std::string& scenario) {
    static const std::map<std::string, std::string> kFiles = {
        {"add_tags", "sync_incremental_add_tags.json"},     {"set_category", "sync_incremental_set_category.json"},
        {"pause", "sync_incremental_pause.json"},           {"resume", "sync_incremental_resume.json"},
        {"delete", "sync_incremental_delete.json"},
    };
    const auto it = kFiles.find(scenario);
    if (it == kFiles.end()) throw std::runtime_error("unknown scenario " + scenario);
    const Json wrapper = Json::parse(read_file(golden / "qB" / it->second));
    return wrapper.at("response").dump();
}

}  // namespace

int main(int argc, char** argv) {
    CHECK(argc >= 2);
    const std::filesystem::path golden = argv[1];
    const std::string full_json = read_file(golden / "qB" / "sync_full.json");
    const std::string files_alpha = read_file(golden / "qB" / "files_alpha.json");
    const std::string files_beta = read_file(golden / "qB" / "files_beta.json");
    const std::string trackers_alpha = read_file(golden / "qB" / "trackers_alpha.json");
    const std::string trackers_beta = read_file(golden / "qB" / "trackers_beta.json");
    const Json write_expected = Json::parse(read_file(golden / "qB" / "write_sequence.json"));

    const std::string alpha = "824d4fa372456f7612990ece9a1dd7366eaf6795";
    const std::string beta = "0c2e7949e11b85bcafed1632a3600ceace31dbc3";
    const std::string gamma = "a39a2e6e637adc2becf1df11249c278736ec2ed8";

    httplib::Server server;
    std::mutex state_mutex;
    std::string scenario = "add_tags";
    std::vector<RecordedRequest> recorded;
    std::map<std::string, int> files_calls;
    std::map<std::string, int> trackers_calls;
    std::atomic<int> info_calls{0};
    std::atomic<int> set_location_status{200};

    server.Post("/api/v2/auth/login", [](const httplib::Request&, httplib::Response& res) {
        res.set_header("Set-Cookie", "SID=golden; Path=/");
        res.set_content("Ok.", "text/plain");
    });
    server.Post("/api/v2/sync/maindata", [&](const httplib::Request& req, httplib::Response& res) {
        const std::string rid = req.get_param_value("rid");
        if (rid == "0") {
            res.set_content(full_json, "application/json");
            return;
        }
        std::lock_guard<std::mutex> lock(state_mutex);
        res.set_content(fixture_response(golden, scenario), "application/json");
    });
    server.Get("/api/v2/torrents/files", [&](const httplib::Request& req, httplib::Response& res) {
        const std::string hash = req.get_param_value("hash");
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            ++files_calls[hash];
        }
        if (hash == alpha) {
            res.set_content(files_alpha, "application/json");
        } else if (hash == beta) {
            res.set_content(files_beta, "application/json");
        } else {
            res.set_content("[]", "application/json");
        }
    });
    server.Get("/api/v2/torrents/trackers", [&](const httplib::Request& req, httplib::Response& res) {
        const std::string hash = req.get_param_value("hash");
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            ++trackers_calls[hash];
        }
        if (hash == alpha) {
            res.set_content(trackers_alpha, "application/json");
        } else if (hash == beta) {
            res.set_content(trackers_beta, "application/json");
        } else {
            res.set_content("[]", "application/json");
        }
    });
    server.Get("/api/v2/torrents/info", [&](const httplib::Request&, httplib::Response& res) {
        ++info_calls;
        const Json full = Json::parse(full_json);
        Json arr = Json::array();
        for (auto it = full.at("torrents").begin(); it != full.at("torrents").end(); ++it) {
            Json item = it.value();
            item["hash"] = it.key();
            arr.push_back(std::move(item));
        }
        res.set_content(arr.dump(), "application/json");
    });
    auto record_post = [&](const std::string& path) {
        server.Post(path, [&, path](const httplib::Request& req, httplib::Response& res) {
            RecordedRequest entry;
            entry.method = "POST";
            entry.path = path;
            entry.query = req.get_param_value("query");
            for (const auto& [k, v] : req.params) entry.form[k] = v;
            {
                std::lock_guard<std::mutex> lock(state_mutex);
                recorded.push_back(std::move(entry));
            }
            res.set_content("", "text/plain");
        });
    };
    for (const std::string& path : {"/api/v2/torrents/addTags", "/api/v2/torrents/setCategory",
                                    "/api/v2/torrents/stop", "/api/v2/torrents/start", "/api/v2/torrents/delete"}) {
        record_post(path);
    }
    server.Post("/api/v2/torrents/setLocation", [&](const httplib::Request& req, httplib::Response& res) {
        RecordedRequest entry;
        entry.method = "POST";
        entry.path = "/api/v2/torrents/setLocation";
        entry.query = req.get_param_value("query");
        for (const auto& [k, v] : req.params) entry.form[k] = v;
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            recorded.push_back(std::move(entry));
        }
        res.status = set_location_status.load();
        res.set_content("", "text/plain");
    });

    const int port = server.bind_to_any_port("127.0.0.1");
    CHECK(port > 0);
    std::thread server_thread([&] { server.listen_after_bind(); });

    auto_qb::contracts::QbConfigView cfg;
    cfg.host = "127.0.0.1";
    cfg.port = port;
    cfg.base_url = "http://127.0.0.1:" + std::to_string(port);
    cfg.username = "u";
    cfg.password = "p";

    // 1. Sync full + incremental golden fixtures through the real QbClient parser/store merge.
    {
        auto_qb::qb_client::QbClient qb(cfg);
        qb.authenticate();
        const auto full = qb.sync_maindata(0, true);
        CHECK_EQ(full.rid, static_cast<std::int64_t>(1));
        CHECK(full.full_update);
        CHECK_EQ(full.torrents.size(), static_cast<std::size_t>(3));
        const auto& a = full.torrents.at(alpha);
        CHECK_EQ(a.name, std::string("cpp-golden-alpha.bin"));
        CHECK_EQ(a.size, static_cast<std::int64_t>(4096));
        CHECK_EQ(a.total_size, static_cast<std::int64_t>(4096));
        CHECK_EQ(a.state, std::string("stalledUP"));
        CHECK_EQ(a.tracker, std::string("http://127.0.0.1:1/announce"));
        CHECK(a.tags.contains("real-fake"));
        CHECK(!a.present_fields.empty());

        // files/trackers lazy cache + invalidation.
        const auto files = qb.torrents_files(alpha);
        CHECK_EQ(files.size(), static_cast<std::size_t>(1));
        CHECK_EQ(files.front().index, 0);
        CHECK_EQ(files.front().name, std::string("cpp-golden-alpha.bin"));
        CHECK_EQ(files.front().size, static_cast<std::int64_t>(4096));
        CHECK(files.front().is_seed);
        CHECK_EQ(files.front().priority, 1);
        const auto files_cached = qb.torrents_files(alpha);
        CHECK_EQ(files_cached.size(), static_cast<std::size_t>(1));
        CHECK_EQ(files_calls[alpha], 1);
        const auto beta_files = qb.torrents_files(beta);
        CHECK_EQ(beta_files.size(), static_cast<std::size_t>(2));
        CHECK_EQ(beta_files[0].name, std::string("cpp-golden-beta/data/payload.bin"));
        CHECK_EQ(beta_files[1].name, std::string("cpp-golden-beta/readme.txt"));
        const auto alpha_trackers = qb.torrents_trackers(alpha);
        CHECK_EQ(alpha_trackers.size(), static_cast<std::size_t>(4));
        CHECK_EQ(alpha_trackers.front().url, std::string("** [DHT] **"));
        CHECK_EQ(alpha_trackers.front().tier, -1);
        CHECK(alpha_trackers.back().url.find("127.0.0.1") != std::string::npos);
        CHECK_EQ(qb.torrents_trackers(alpha).size(), static_cast<std::size_t>(4));
        CHECK_EQ(trackers_calls[alpha], 1);
        qb.invalidate_torrent_cache(alpha);
        CHECK_EQ(qb.torrents_files(alpha).size(), static_cast<std::size_t>(1));
        CHECK_EQ(files_calls[alpha], 2);

        const auto info = qb.torrents_info();
        CHECK_EQ(info.size(), static_cast<std::size_t>(3));
        CHECK_EQ(info_calls.load(), 1);

        // 2. Incremental delta merge preserves untouched fields.
        struct ScenarioExpectation {
            std::string name;
            auto_qb::contracts::TorrentId changed;
            std::string field;
            std::string expected;
            std::string expected_name;
            std::int64_t expected_size;
        };
        const std::vector<ScenarioExpectation> scenarios = {
            {"add_tags", alpha, "tags", "golden-action", "cpp-golden-alpha.bin", 4096},
            {"set_category", beta, "category", "cpp-golden", "cpp-golden-beta", 9664},
            {"pause", alpha, "state", "stoppedUP", "cpp-golden-alpha.bin", 4096},
            {"resume", alpha, "state", "stalledUP", "cpp-golden-alpha.bin", 4096},
        };
        for (const auto& expectation : scenarios) {
            {
                std::lock_guard<std::mutex> lock(state_mutex);
                scenario = expectation.name;
            }
            const auto delta = qb.sync_maindata(1, false);
            CHECK_EQ(delta.rid, static_cast<std::int64_t>(2));
            CHECK(!delta.full_update);
            CHECK_EQ(delta.torrents.size(), static_cast<std::size_t>(1));
            const auto& patch = delta.torrents.at(expectation.changed);
            CHECK(!patch.present_fields.contains("name"));
            CHECK(patch.present_fields.contains(expectation.field));
            auto_qb::torrent_store::TorrentStore store;
            store.apply_sync(full);
            store.apply_sync(delta);
            const auto merged = store.find(expectation.changed);
            CHECK(merged.has_value());
            CHECK_EQ(merged->name, expectation.expected_name);
            CHECK_EQ(merged->size, expectation.expected_size);
            if (expectation.field == "tags") {
                CHECK(merged->tags.contains("golden-action"));
                CHECK(merged->tags.contains("real-fake"));
            } else if (expectation.field == "category") {
                CHECK_EQ(merged->category, expectation.expected);
            } else {
                CHECK_EQ(merged->state, expectation.expected);
            }
        }
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            scenario = "delete";
        }
        const auto deleted = qb.sync_maindata(1, false);
        CHECK_EQ(deleted.removed.size(), static_cast<std::size_t>(1));
        CHECK_EQ(deleted.removed.front(), gamma);
        CHECK_EQ(deleted.tracker_map.at("http://127.0.0.1:1/announce").size(), static_cast<std::size_t>(2));
        auto_qb::torrent_store::TorrentStore delete_store;
        delete_store.apply_sync(full);
        delete_store.apply_sync(deleted);
        CHECK(!delete_store.find(gamma).has_value());
        CHECK(delete_store.find(alpha).has_value());
        CHECK_EQ(delete_store.find(alpha)->name, std::string("cpp-golden-alpha.bin"));
    }

    // 3. WriteActions replay produces exactly the golden HTTP write sequence.
    {
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            recorded.clear();
        }
        auto_qb::qb_client::QbClient qb(cfg);
        qb.authenticate();
        auto_qb::torrent_store::TorrentStore store;
        auto board = std::make_unique<auto_qb::sync_pipeline::StageBoard>();
        auto_qb::sync_pipeline::SyncPipeline pipeline(qb, store, *board);
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            scenario = "set_category";
        }
        pipeline.run_once(false);  // full_update=true; details are fetched on demand, not eagerly
        CHECK_EQ(store.snapshot()->size(), static_cast<std::size_t>(3));
        CHECK_EQ(store.snapshot()->at(alpha).name, std::string("cpp-golden-alpha.bin"));
        CHECK_EQ(files_calls[alpha], 2);
        CHECK_EQ(files_calls[beta], 1);
        CHECK_EQ(trackers_calls[alpha], 1);
        CHECK_EQ(trackers_calls[beta], 0);

        auto_qb::write_actions::WriteActions actions(qb, store);
        CHECK(actions.add_tags({alpha}, {"golden-action"}, false).ok());
        CHECK(actions.set_category({beta}, "cpp-golden", false).ok());
        CHECK(actions.pause_torrents({alpha}, false).ok());
        CHECK(actions.resume_torrents({alpha}, false).ok());
        CHECK(actions.delete_torrents({gamma}, true, false).ok());

        std::vector<RecordedRequest> observed;
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            observed = recorded;
        }
        CHECK_EQ(observed.size(), write_expected.size());
        for (std::size_t i = 0; i < observed.size() && i < write_expected.size(); ++i) {
            const auto& expect = write_expected.at(i);
            CHECK_EQ(observed[i].method, expect.at("method").get<std::string>());
            CHECK_EQ(observed[i].path, expect.at("path").get<std::string>());
            CHECK_EQ(observed[i].query, expect.at("query").get<std::string>());
            std::map<std::string, std::string> expected_form;
            for (auto it = expect.at("form").begin(); it != expect.at("form").end(); ++it) {
                expected_form[it.key()] = it.value().get<std::string>();
            }
            CHECK(observed[i].form == expected_form);
        }
        CHECK_EQ(store.snapshot()->at(alpha).tags.contains("golden-action"), true);
        CHECK_EQ(store.snapshot()->at(beta).category, std::string("cpp-golden"));
        CHECK_EQ(store.snapshot()->at(alpha).name, std::string("cpp-golden-alpha.bin"));
        CHECK_EQ(store.snapshot()->at(alpha).state, std::string("stalledUP"));
        CHECK(!store.snapshot()->contains(gamma));

        // Dry-run must not issue HTTP writes or mutate the store.
        const int requests_before = qb.request_count();
        const std::size_t recorded_before = observed.size();
        CHECK_EQ(actions.add_tags({alpha}, {"dry-only"}, true).detail, std::string("dry_run"));
        CHECK_EQ(actions.set_category({alpha}, "dry-cat", true).detail, std::string("dry_run"));
        CHECK_EQ(actions.pause_torrents({alpha}, true).detail, std::string("dry_run"));
        CHECK_EQ(actions.resume_torrents({alpha}, true).detail, std::string("dry_run"));
        CHECK_EQ(actions.set_location({alpha}, "/dry", true).detail, std::string("dry_run"));
        CHECK_EQ(actions.delete_torrents({alpha}, true, true).detail, std::string("dry_run"));
        CHECK_EQ(qb.request_count(), requests_before);
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            CHECK_EQ(recorded.size(), recorded_before);
        }
        CHECK(!store.snapshot()->at(alpha).tags.contains("dry-only"));
        CHECK_EQ(store.snapshot()->at(beta).category, std::string("cpp-golden"));
        CHECK(store.snapshot()->contains(alpha));

        // set_location non-dry-run: POST path/form, empty location short-circuit, failure receipt
        // without local state mutation.
        const std::string original_save_path = store.snapshot()->at(alpha).save_path;
        const std::string original_beta_save_path = store.snapshot()->at(beta).save_path;
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            recorded.clear();
        }
        const int requests_before_loc = qb.request_count();
        const auto empty_loc = actions.set_location({alpha}, "", false);
        CHECK(empty_loc.ok());
        CHECK_EQ(empty_loc.detail, std::string("noop"));
        CHECK_EQ(qb.request_count(), requests_before_loc);
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            CHECK(recorded.empty());
        }
        const auto ok_loc = actions.set_location({alpha, beta}, "/new path/子", false);
        CHECK(ok_loc.ok());
        CHECK_EQ(ok_loc.action, std::string("set_location"));
        std::vector<RecordedRequest> loc_observed;
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            loc_observed = recorded;
            recorded.clear();
        }
        CHECK_EQ(loc_observed.size(), static_cast<std::size_t>(1));
        CHECK_EQ(loc_observed[0].method, std::string("POST"));
        CHECK_EQ(loc_observed[0].path, std::string("/api/v2/torrents/setLocation"));
        CHECK_EQ(loc_observed[0].form.at("hashes"), alpha + "|" + beta);
        CHECK_EQ(loc_observed[0].form.at("location"), std::string("/new path/子"));
        CHECK_EQ(store.snapshot()->at(alpha).save_path, original_save_path);
        CHECK_EQ(store.snapshot()->at(beta).save_path, original_beta_save_path);

        set_location_status = 500;
        const auto failed_loc = actions.set_location({alpha}, "/fail", false);
        set_location_status = 200;
        CHECK(!failed_loc.ok());
        CHECK_EQ(failed_loc.status, std::string("error"));
        CHECK_EQ(failed_loc.action, std::string("set_location"));
        CHECK(failed_loc.detail.find("500") != std::string::npos);
        {
            std::lock_guard<std::mutex> lock(state_mutex);
            CHECK_EQ(recorded.size(), static_cast<std::size_t>(1));
            recorded.clear();
        }
        CHECK_EQ(store.snapshot()->at(alpha).save_path, original_save_path);
        CHECK(store.snapshot()->contains(alpha));
        CHECK_EQ(store.snapshot()->size(), static_cast<std::size_t>(2));
    }

    server.stop();
    server_thread.join();
    return auto_qb::test::finish("golden_replay");
}