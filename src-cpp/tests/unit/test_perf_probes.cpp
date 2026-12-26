// In-repo performance probes (plan cpp-acceptance-perf batch 0).
//
// Seven probes, each selected with `--probe <name>` and registered as its own
// CTest case only in Release presets (not in coverage builds).  Timing probes
// print `probe=<name> measured_ms=<x> budget_ms=<b>`; the size probe prints
// `probe=record_snapshot_size allocs_per_seed=<x> bytes_per_seed=<y>
// budget_allocs=80 budget_bytes=5000`.  A failing probe exits non-zero after
// printing the measured value and the budget.
//
// Budgets are the starting budgets from the plan probe table; each
// optimisation batch tightens only its own probes.

#include "test_framework.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <map>
#include <memory>
#include <new>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include <httplib.h>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/web_ports.hpp"
#include "auto_qb/platform/http_server.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/rules/rule_engine.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/webui/module.hpp"
#include "auto_qb/webui/state_protocol.hpp"

namespace {

namespace contracts = auto_qb::contracts;
using auto_qb::contracts::WebJson;

constexpr int kSeeds = 5000;
using Clock = std::chrono::steady_clock;

double ms_since(Clock::time_point start) {
    return std::chrono::duration<double, std::milli>(Clock::now() - start).count();
}

// ---------------- global allocation counting (record_snapshot_size) ----------

std::atomic<bool> g_count_alloc{false};
std::atomic<std::uint64_t> g_alloc_count{0};
std::atomic<std::uint64_t> g_alloc_bytes{0};

}  // namespace

void* operator new(std::size_t size) {
    if (g_count_alloc.load(std::memory_order_relaxed)) {
        g_alloc_count.fetch_add(1, std::memory_order_relaxed);
        g_alloc_bytes.fetch_add(size, std::memory_order_relaxed);
    }
    void* p = std::malloc(size == 0 ? 1 : size);
    if (!p) throw std::bad_alloc();
    return p;
}

void* operator new[](std::size_t size) { return ::operator new(size); }
void operator delete(void* p) noexcept { std::free(p); }
void operator delete[](void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
void operator delete[](void* p, std::size_t) noexcept { std::free(p); }

namespace {

// ---------------- synthetic 5000-seed dataset --------------------------------

std::vector<contracts::Torrent> make_seeds(int count, bool with_present_fields) {
    static const char* kPresentKeys[] = {
        "name", "hash", "infohash_v1", "infohash_v2", "save_path", "content_path",
        "root_path", "category", "comment", "created_by", "tags", "state", "tracker",
        "size", "total_size", "total_wasted", "amount_left", "downloaded", "uploaded",
        "dlspeed", "dl_limit", "up_limit", "added_on", "completion_on", "seeding_time",
        "seeding_time_limit", "eta", "progress", "ratio", "ratio_limit", "availability",
        "priority", "num_seeds", "num_complete", "connections_count", "connections_limit",
        "pieces_have", "pieces_num", "piece_size", "trackers_count", "auto_tmm",
        "seq_dl", "super_seeding", "force_start", "private", "has_metadata",
        "has_tracker_error", "has_tracker_warning"};
    std::vector<contracts::Torrent> seeds;
    seeds.reserve(static_cast<std::size_t>(count));
    for (int i = 0; i < count; ++i) {
        contracts::Torrent t;
        t.id = "seed-" + std::to_string(i);
        t.hash_v1 = t.id;
        t.name = "Synthetic Torrent " + std::to_string(i);
        t.save_path = "/downloads/movies";
        t.content_path = "/downloads/movies/" + t.id;
        t.root_path = "/downloads/movies/" + t.id;
        t.category = (i % 5 == 0) ? "movies" : ((i % 7 == 0) ? "tv" : "");
        t.comment = "";
        t.created_by = "perf-probe";
        t.state = (i % 3 == 0) ? "uploading" : "pausedUP";
        t.tracker = "https://tracker.example/announce";
        t.size = 1024 * 1024 + i;
        t.total_size = t.size;
        t.total_wasted = 0;
        t.amount_left = 0;
        t.downloaded = t.size;
        t.uploaded = t.size * static_cast<std::int64_t>(i % 4);
        t.download_speed = 0;
        t.dl_limit = 0;
        t.up_limit = 0;
        t.added_on = 1700000000 + i;
        t.completion_on = 1700000100 + i;
        t.seeding_time = 3600 + i;
        t.seeding_time_limit = -1;
        t.eta = 0;
        t.progress = 1.0;
        t.ratio = 1.5;
        t.ratio_limit = -1.0;
        t.availability = 1.0;
        t.priority = 1;
        t.num_seeds = 3;
        t.num_complete = 7;
        t.connections_count = 5;
        t.connections_limit = 100;
        t.pieces_have = 10;
        t.pieces_num = 10;
        t.piece_size = 1024 * 1024;
        t.trackers_count = 1;
        t.auto_tmm = false;
        t.seq_dl = false;
        t.super_seeding = false;
        t.force_start = false;
        t.is_private = false;
        t.has_metadata = true;
        t.has_tracker_error = false;
        t.has_tracker_warning = false;
        t.tags = {"tag-" + std::to_string(i % 10)};
        if (with_present_fields) {
            for (const char* key : kPresentKeys) t.present_fields.insert(key);
        }
        seeds.push_back(std::move(t));
    }
    return seeds;
}

contracts::SyncResult full_sync(const std::vector<contracts::Torrent>& seeds, std::int64_t rid) {
    contracts::SyncResult result;
    result.rid = rid;
    result.full_update = true;
    for (const auto& seed : seeds) result.torrents[seed.id] = seed.clone();
    return result;
}

// Minimal WriteActionsPort for the rule probes: writes land in the store like
// the product's WriteActions would after a successful qB call.
class LocalWrites final : public contracts::WriteActionsPort {
public:
    explicit LocalWrites(contracts::TorrentMutations& store) : store_(store) {}

    contracts::WriteReceipt add_tags(const std::vector<std::string>& hashes,
                                     const std::vector<std::string>& tags,
                                     bool dry_run) override {
        if (!dry_run) store_.apply_add_tags(hashes, tags);
        return {"ok", "add_tags", ""};
    }
    contracts::WriteReceipt remove_tags(const std::vector<std::string>& hashes,
                                        const std::vector<std::string>& tags,
                                        bool dry_run) override {
        if (!dry_run) store_.apply_remove_tags(hashes, tags);
        return {"ok", "remove_tags", ""};
    }
    contracts::WriteReceipt delete_tags(const std::vector<std::string>& tags, bool dry_run) override {
        if (!dry_run) store_.apply_delete_tags(tags);
        return {"ok", "delete_tags", ""};
    }
    contracts::WriteReceipt create_category(const std::string& category, bool dry_run) override {
        if (!dry_run) store_.apply_add_category(category);
        return {"ok", "create_category", ""};
    }
    contracts::WriteReceipt set_category(const std::vector<std::string>& hashes,
                                         const std::string& category,
                                         bool dry_run) override {
        if (!dry_run) store_.apply_set_category(hashes, category);
        return {"ok", "set_category", ""};
    }
    contracts::WriteReceipt pause_torrents(const std::vector<std::string>&, bool) override {
        return {"ok", "pause", ""};
    }
    contracts::WriteReceipt resume_torrents(const std::vector<std::string>&, bool) override {
        return {"ok", "resume", ""};
    }
    contracts::WriteReceipt set_location(const std::vector<std::string>&,
                                         const std::string&, bool) override {
        return {"ok", "set_location", ""};
    }
    contracts::WriteReceipt delete_torrents(const std::vector<std::string>&, bool, bool) override {
        return {"ok", "delete", ""};
    }
    contracts::WriteReceipt set_download_limit(const std::vector<std::string>& hashes,
                                               int bytes_per_second, bool dry_run) override {
        if (!dry_run) store_.apply_set_download_limit(hashes, bytes_per_second);
        return {"ok", "set_download_limit", ""};
    }

private:
    contracts::TorrentMutations& store_;
};

// ---------------- state body helpers (probes 5 and 6) -----------------------

WebJson torrent_row_json(const contracts::Torrent& t) {
    WebJson item = WebJson::object();
    item["id"] = t.id;
    item["hash"] = t.hash_v1.empty() ? t.hash_v2 : t.hash_v1;
    item["hash_v1"] = t.hash_v1;
    item["hash_v2"] = t.hash_v2;
    item["name"] = t.name;
    item["save_path"] = t.save_path;
    item["content_path"] = t.content_path;
    item["root_path"] = t.root_path;
    item["category"] = t.category;
    item["comment"] = t.comment;
    item["created_by"] = t.created_by;
    item["state"] = t.state;
    item["tracker"] = t.tracker;
    item["size"] = t.size;
    item["total_size"] = t.total_size;
    item["total_wasted"] = t.total_wasted;
    item["amount_left"] = t.amount_left;
    item["downloaded"] = t.downloaded;
    item["uploaded"] = t.uploaded;
    item["download_speed"] = t.download_speed;
    item["dl_limit"] = t.dl_limit;
    item["up_limit"] = t.up_limit;
    item["added_on"] = t.added_on;
    item["completion_on"] = t.completion_on;
    item["seeding_time"] = t.seeding_time;
    item["eta"] = t.eta;
    item["progress"] = t.progress;
    item["ratio"] = t.ratio;
    item["ratio_limit"] = t.ratio_limit;
    item["seeding_time_limit"] = t.seeding_time_limit;
    item["availability"] = t.availability;
    item["priority"] = t.priority;
    item["num_seeds"] = t.num_seeds;
    item["num_complete"] = t.num_complete;
    item["connections_count"] = t.connections_count;
    item["connections_limit"] = t.connections_limit;
    item["pieces_have"] = t.pieces_have;
    item["pieces_num"] = t.pieces_num;
    item["piece_size"] = t.piece_size;
    item["trackers_count"] = t.trackers_count;
    item["auto_tmm"] = t.auto_tmm;
    item["seq_dl"] = t.seq_dl;
    item["super_seeding"] = t.super_seeding;
    item["force_start"] = t.force_start;
    item["private"] = t.is_private;
    item["has_metadata"] = t.has_metadata;
    item["has_tracker_error"] = t.has_tracker_error;
    item["has_tracker_warning"] = t.has_tracker_warning;
    WebJson tags = WebJson::array();
    for (const std::string& tag : t.tags) tags.push_back(tag);
    item["tags"] = std::move(tags);
    return item;
}

WebJson make_state_snapshot(const std::vector<contracts::Torrent>& seeds, std::int64_t revision) {
    WebJson groups = WebJson::array();
    std::map<std::string, std::vector<std::string>> members;
    for (const auto& t : seeds) {
        if (!t.category.empty()) members[t.category].push_back(t.id);
    }
    for (const auto& [name, ids] : members) {
        WebJson item = WebJson::object();
        item["key"] = name;
        item["name"] = name;
        item["category"] = name;
        item["count"] = static_cast<int>(ids.size());
        item["members"] = WebJson(ids);
        item["torrents"] = static_cast<int>(ids.size());
        groups.push_back(std::move(item));
    }

    WebJson torrents = WebJson::array();
    long long paused_count = 0;
    for (const auto& t : seeds) {
        torrents.push_back(torrent_row_json(t));
        std::string state = t.state;
        std::transform(state.begin(), state.end(), state.begin(),
                       [](unsigned char ch) { return static_cast<char>(std::tolower(ch)); });
        if (state.find("pause") != std::string::npos) ++paused_count;
    }

    WebJson categories = WebJson::object();
    for (const auto& [name, ids] : members) {
        (void)ids;
        categories[name] = {{"save_path", "/downloads"}};
    }
    WebJson tags = WebJson::array();
    for (int i = 0; i < 10; ++i) tags.push_back("tag-" + std::to_string(i));

    WebJson status = WebJson::object();
    status["connected"] = true;
    status["paused"] = paused_count;
    status["torrents"] = static_cast<int>(seeds.size());
    status["groups"] = static_cast<int>(groups.size());
    status["version"] = "0.2.0";
    status["traffic"] = WebJson::object();
    status["search_rev"] = revision;

    WebJson snapshot = WebJson::object();
    snapshot["status"] = std::move(status);
    snapshot["groups"] = std::move(groups);
    snapshot["torrents"] = std::move(torrents);
    snapshot["categories"] = std::move(categories);
    snapshot["tags"] = std::move(tags);
    snapshot["speed"] = nullptr;
    snapshot["server"] = nullptr;
    snapshot["totals"] = WebJson::object();
    snapshot["rid"] = revision;
    snapshot["state_version"] = revision;
    return snapshot;
}

// Mirrors the post-tracker tail of WebuiModule::handle_state for a full view:
// status rebuild, domain merge, recursive redaction and dump (no delta tracker).
std::string build_state_body(const WebJson& snapshot) {
    WebJson status = auto_qb::webui::build_state_status(snapshot, "0.2.0");
    WebJson response = snapshot;
    response["status"] = std::move(status);
    for (const char* key : {"groups", "torrents", "singles", "shows"}) response.erase(key);
    response["groups"] = snapshot.at("groups");
    response["singles"] = WebJson::array();
    response["torrents"] = snapshot.at("torrents");
    WebJson shows = WebJson::object();
    shows["list"] = WebJson::array();
    shows["unrecognized"] = WebJson::array();
    response["shows"] = std::move(shows);
    auto_qb::webui::redact_state_secrets(response);
    return response.dump(-1, ' ', false);
}

class PerfStateModel final : public contracts::WebReadModelPort {
public:
    PerfStateModel(WebJson snapshot, std::int64_t revision)
        : snapshot_(std::move(snapshot)), revision_(revision) {}

    WebJson state_snapshot() override { return snapshot_; }
    WebJson public_config() override { return WebJson::object(); }
    WebJson config_tree() override { return WebJson::object(); }
    WebJson system_info() override { return WebJson::object(); }
    std::int64_t state_revision() override { return revision_; }

private:
    WebJson snapshot_;
    std::int64_t revision_;
};

// ---------------- probe result helpers ---------------------------------------

int report_timing(const char* name, double measured_ms, double budget_ms) {
    const bool ok = measured_ms <= budget_ms;
    std::cout << "probe=" << name << " measured_ms=" << measured_ms
              << " budget_ms=" << budget_ms << " ok=" << (ok ? 1 : 0) << "\n";
    return ok ? 0 : 1;
}

// ---------------- the seven probes -------------------------------------------

int probe_snapshot_publish() {
    const auto seeds = make_seeds(kSeeds, true);
    auto_qb::torrent_store::TorrentStore store;
    store.apply_sync(full_sync(seeds, 1));

    contracts::SyncResult delta;
    delta.rid = 2;
    delta.full_update = false;
    contracts::Torrent patch;
    patch.id = seeds[0].id;
    patch.name = "Synthetic Torrent renamed";
    patch.present_fields = {"name"};
    delta.torrents[patch.id] = std::move(patch);

    double worst = 0.0;
    auto measure = [&](const char* label, auto&& fn) {
        const auto start = Clock::now();
        fn();
        const double ms = ms_since(start);
        std::cout << "  " << label << "=" << ms << "ms\n";
        worst = std::max(worst, ms);
    };
    measure("apply_sync_incremental", [&] { store.apply_sync(delta); });
    measure("apply_add_tags", [&] { store.apply_add_tags({seeds[1].id}, {"perf-probe"}); });
    measure("apply_remove_tags", [&] { store.apply_remove_tags({seeds[1].id}, {"perf-probe"}); });
    measure("apply_set_category", [&] { store.apply_set_category({seeds[2].id}, "perf-cat"); });
    measure("apply_set_download_limit", [&] { store.apply_set_download_limit({seeds[3].id}, 123456); });
    measure("apply_add_category", [&] { store.apply_add_category("perf-cat-2"); });
    // tag-0 is still carried by ~500 seeds here, so delete_tags exercises the
    // clone + publish path instead of a record-less no-op scan.
    measure("apply_delete_tags", [&] { store.apply_delete_tags({"tag-0"}); });
    measure("apply_remove", [&] { store.apply_remove({seeds[4].id}); });
    // Batch 1 tightened budget (plan probe table): measured ~0.5 ms after A2/A4.
    return report_timing("snapshot_publish", worst, 5.0);
}

int probe_rule_pump_idle() {
    const auto seeds = make_seeds(kSeeds, true);
    auto_qb::torrent_store::TorrentStore store;
    store.apply_sync(full_sync(seeds, 1));
    auto cfg = std::make_shared<contracts::ConfigView>();
    LocalWrites writes(store);
    auto_qb::rules::RuleEngine engine(cfg, store, writes);
    engine.set_wall_clock([] { return 1000000.0; });
    engine.on_post({});  // warm-up: baseline known_torrents_ populated, no due tasks
    const auto start = Clock::now();
    engine.on_post({});
    const double ms = ms_since(start);
    // Batch 1 budget = 10x the measured expectation (~4.5 ms).
    return report_timing("rule_pump_idle", ms, 50.0);
}

int probe_rule_single_task() {
    const auto seeds = make_seeds(kSeeds, true);
    auto_qb::torrent_store::TorrentStore store;
    store.apply_sync(full_sync(seeds, 1));
    auto cfg = std::make_shared<contracts::ConfigView>();
    contracts::RuleView rule;
    rule.group = "perf";
    rule.name = "tag-new";
    rule.trigger = "on_torrent_added";
    contracts::RuleActionView action;
    action.type = "add_tags";
    action.tags = {"perf-tag"};
    rule.actions.push_back(action);
    cfg->rules.push_back(rule);
    LocalWrites writes(store);
    auto_qb::rules::RuleEngine engine(cfg, store, writes);
    engine.set_wall_clock([] { return 1000000.0; });
    const auto start = Clock::now();
    engine.on_torrent_added({seeds[0].id, false});
    const double ms = ms_since(start);
    // Batch 1 tightened budget (plan probe table): batch 4 re-checks it.
    return report_timing("rule_single_task", ms, 10.0);
}

int probe_record_snapshot_size() {
    // Post-A1 full sync payload: parse_torrent no longer builds present_fields.
    const auto seeds = make_seeds(kSeeds, false);
    contracts::SyncResult result = full_sync(seeds, 1);
    auto_qb::torrent_store::TorrentStore store;
    g_alloc_count.store(0, std::memory_order_relaxed);
    g_alloc_bytes.store(0, std::memory_order_relaxed);
    g_count_alloc.store(true, std::memory_order_relaxed);
    store.apply_sync(result);
    g_count_alloc.store(false, std::memory_order_relaxed);
    const double allocs_per_seed =
        static_cast<double>(g_alloc_count.load(std::memory_order_relaxed)) / kSeeds;
    const double bytes_per_seed =
        static_cast<double>(g_alloc_bytes.load(std::memory_order_relaxed)) / kSeeds;
    // Batch 1 tightened budget: measured 11 allocs / 1136 B per seed
    // (MSVC std::set head nodes add 2x64 B per Torrent construction/move).
    constexpr double kBudgetAllocs = 16.0;
    constexpr double kBudgetBytes = 1360.0;
    const bool ok = allocs_per_seed <= kBudgetAllocs && bytes_per_seed <= kBudgetBytes;
    std::cout << "probe=record_snapshot_size allocs_per_seed=" << allocs_per_seed
              << " bytes_per_seed=" << bytes_per_seed
              << " budget_allocs=" << kBudgetAllocs << " budget_bytes=" << kBudgetBytes
              << " ok=" << (ok ? 1 : 0) << "\n";
    return ok ? 0 : 1;
}

int probe_state_body_serialize() {
    const auto seeds = make_seeds(kSeeds, false);
    // Small warm-up pass so allocator state does not dominate the measurement.
    {
        const auto warm = make_seeds(50, false);
        (void)build_state_body(make_state_snapshot(warm, 1));
    }
    const auto start = Clock::now();
    const WebJson snapshot = make_state_snapshot(seeds, 7);
    const double build_ms = ms_since(start);
    const std::string body = build_state_body(snapshot);
    const double ms = ms_since(start);
    std::cout << "  body_bytes=" << body.size() << " build_rows_ms=" << build_ms
              << " assemble_dump_ms=" << (ms - build_ms) << "\n";
    // Starting budget 700 ms: the plan table's 400 ms assumed the 91.28 ms
    // micro-benchmark; on this machine the probe measures ~226 ms (row build
    // 142 + assemble/redact/dump 84), so the ">= 3x current measurement"
    // starting-budget rule gives >= 678 ms.
    return report_timing("state_body_serialize", ms, 700.0);
}

int probe_state_miss_e2e() {
    const auto seeds = make_seeds(kSeeds, false);
    auto model = std::make_shared<PerfStateModel>(make_state_snapshot(seeds, 7), 7);
    contracts::WebConfigView config;
    config.enabled = true;
    config.host = "127.0.0.1";
    config.port = 0;
    config.token = "perf-probe-token";
    config.skip_local_verify = false;
    auto_qb::webui::WebRuntimeOptions options;
    auto_qb::webui::WebuiModule module(
        config, model, nullptr, options,
        [](const std::string& host, int bound_port) {
            return std::make_unique<auto_qb::platform::HttpServer>(host, bound_port);
        });
    const auto started = module.start(false);
    if (!started.ok) {
        std::cerr << "webui start failed: " << started.error << "\n";
        return 1;
    }
    double measured_ms = -1.0;
    double wall_ms = 0.0;
    {
        httplib::Client client("127.0.0.1", module.port());
        client.set_connection_timeout(2, 0);
        client.set_read_timeout(30, 0);
        httplib::Headers headers{{"Authorization", "Bearer perf-probe-token"}};
        const auto wall_start = Clock::now();
        const auto res = client.Get("/api/state?rid=-1", headers);
        wall_ms = ms_since(wall_start);
        if (!res || res->status != 200) {
            std::cerr << "state request failed: " << (res ? res->status : -1) << "\n";
            module.stop();
            return 1;
        }
        const std::string timing = res->get_header_value("Server-Timing");
        const auto dur_pos = timing.find("dur=");
        if (dur_pos == std::string::npos) {
            std::cerr << "missing Server-Timing dur: '" << timing << "'\n";
            module.stop();
            return 1;
        }
        measured_ms = std::stod(timing.substr(dur_pos + 4));
        // Guard against a regressed/zeroed Server-Timing header: the reported
        // server-side generation time must be positive and cannot exceed the
        // wall-clock round trip of the request.
        if (!(measured_ms > 0.0) || measured_ms > wall_ms + 1.0) {
            std::cerr << "implausible Server-Timing dur=" << measured_ms
                      << "ms (wall=" << wall_ms << "ms)\n";
            module.stop();
            return 1;
        }
    }
    module.stop();
    std::cout << "  wall_ms=" << wall_ms << "\n";
    return report_timing("state_miss_e2e", measured_ms, 1500.0);
}

int probe_full_sync_parse_extract() {
    constexpr int kCount = 5000;
    std::string payload;
    payload.reserve(8 * 1024 * 1024);
    payload += "{\"rid\":1,\"full_update\":true,\"torrents\":{";
    for (int i = 0; i < kCount; ++i) {
        if (i > 0) payload += ",";
        const std::string id = "seed-" + std::to_string(i);
        const std::string name = "Synthetic Torrent With A Long Display Name " + std::to_string(i) +
                                 " 2160p HDR HEVC DTS-HD MA 7.1";
        payload += "\"" + id + "\":{";
        payload += "\"name\":\"" + name + "\",";
        payload += "\"hash\":\"" + id + "\",";
        payload += "\"infohash_v1\":\"" + id + "\",";
        payload += "\"infohash_v2\":\"\",";
        payload += "\"save_path\":\"/downloads/movies/2026/collection/season-" + std::to_string(i % 12) + "\",";
        payload += "\"content_path\":\"/downloads/movies/2026/collection/" + id + "/video.mkv\",";
        payload += "\"root_path\":\"/downloads/movies/2026/collection/" + id + "\",";
        payload += "\"category\":\"" + std::string(i % 5 == 0 ? "movies" : (i % 7 == 0 ? "tv" : "")) + "\",";
        payload += "\"comment\":\"\",";
        payload += "\"created_by\":\"perf-probe 0.2.0\",";
        payload += "\"tags\":\"" + std::string("tag-") + std::to_string(i % 10) + ",tracked\",";
        payload += "\"state\":\"" + std::string(i % 3 == 0 ? "uploading" : "pausedUP") + "\",";
        payload += "\"tracker\":\"https://tracker.example/announce?passkey=00000000000000000000000000000000\",";
        payload += "\"size\":" + std::to_string(1024LL * 1024 * 1024 + i) + ",";
        payload += "\"total_size\":" + std::to_string(1024LL * 1024 * 1024 + i + 128) + ",";
        payload += "\"total_wasted\":0,\"amount_left\":0,";
        payload += "\"downloaded\":" + std::to_string(1024LL * 1024 * 1024 + i) + ",";
        payload += "\"uploaded\":" + std::to_string(1024LL * 1000 * (i % 4)) + ",";
        payload += "\"dlspeed\":0,\"dl_limit\":0,\"up_limit\":0,";
        payload += "\"added_on\":" + std::to_string(1700000000 + i) + ",";
        payload += "\"completion_on\":" + std::to_string(1700000100 + i) + ",";
        payload += "\"seeding_time\":" + std::to_string(3600 + i) + ",";
        payload += "\"seeding_time_limit\":-1,\"eta\":0,";
        payload += "\"progress\":1.0,\"ratio\":1.5,\"ratio_limit\":-1.0,\"availability\":1.0,";
        payload += "\"priority\":1,\"num_seeds\":3,\"num_complete\":7,";
        payload += "\"connections_count\":5,\"connections_limit\":100,";
        payload += "\"pieces_have\":10,\"pieces_num\":10,\"piece_size\":1048576,\"trackers_count\":1,";
        payload += "\"auto_tmm\":false,\"seq_dl\":false,\"super_seeding\":false,\"force_start\":false,";
        payload += "\"private\":false,\"has_metadata\":true,\"has_tracker_error\":false,\"has_tracker_warning\":false";
        payload += "}";
    }
    payload += "},\"categories\":{\"movies\":{\"savePath\":\"/downloads/movies\"},\"tv\":{\"savePath\":\"/downloads/tv\"}},\"tags\":[\"tag-0\",\"tag-1\"]}";

    httplib::Server server;
    server.Post("/api/v2/sync/maindata", [&](const httplib::Request&, httplib::Response& res) {
        res.set_content(payload, "application/json");
    });
    const int port = server.bind_to_any_port("127.0.0.1");
    if (port <= 0) {
        std::cerr << "fake qB bind failed\n";
        return 1;
    }
    std::thread thread([&] { server.listen_after_bind(); });

    contracts::QbConfigView config;
    config.host = "127.0.0.1";
    config.port = port;
    config.base_url = "http://127.0.0.1:" + std::to_string(port);
    config.api_key = "perf-probe-key";
    auto_qb::qb_client::QbClient client(config);

    // Warm-up request on a tiny payload is not possible on this fixed server;
    // keep the measured call as the single full-sync round trip.
    const auto start = Clock::now();
    const contracts::SyncResult sync = client.sync_maindata(0, true);
    const double ms = ms_since(start);
    server.stop();
    thread.join();
    std::cout << "  payload_bytes=" << payload.size() << " torrents=" << sync.torrents.size() << "\n";
    if (sync.torrents.size() != static_cast<std::size_t>(kCount)) {
        std::cerr << "unexpected parsed torrent count\n";
        return 1;
    }
    return report_timing("full_sync_parse_extract", ms, 1500.0);
}

}  // namespace

int main(int argc, char** argv) {
    std::string probe;
    for (int i = 1; i + 1 < argc; ++i) {
        if (std::string(argv[i]) == "--probe") probe = argv[i + 1];
    }
    if (probe == "snapshot_publish") return probe_snapshot_publish();
    if (probe == "rule_pump_idle") return probe_rule_pump_idle();
    if (probe == "rule_single_task") return probe_rule_single_task();
    if (probe == "record_snapshot_size") return probe_record_snapshot_size();
    if (probe == "state_body_serialize") return probe_state_body_serialize();
    if (probe == "state_miss_e2e") return probe_state_miss_e2e();
    if (probe == "full_sync_parse_extract") return probe_full_sync_parse_extract();
    std::cerr << "usage: test_perf_probes --probe <name>\n";
    return 2;
}
