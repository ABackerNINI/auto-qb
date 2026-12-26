#include "test_framework.hpp"

#include <algorithm>
#include <atomic>
#include <cctype>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <thread>
#include <vector>

#include <httplib.h>

#include "app.hpp"
#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/types.hpp"
#include "auto_qb/transfer/module.hpp"

namespace {

using auto_qb::contracts::GlobalSpeedWriteRequest;
using auto_qb::contracts::QbReadPort;
using auto_qb::contracts::Snapshot;
using auto_qb::contracts::Torrent;
using auto_qb::contracts::TorrentFile;
using auto_qb::contracts::TorrentId;
using auto_qb::contracts::HttpStatusError;
using auto_qb::contracts::TorrentReadModel;
using auto_qb::contracts::TrackerEntry;
using auto_qb::contracts::WriteActionsPort;
using auto_qb::contracts::WriteReceipt;
using auto_qb::transfer::TransferAddRequest;
using auto_qb::transfer::TransferAddResult;
using auto_qb::transfer::TransferAddStatus;
using auto_qb::transfer::TransferBatchResult;
using auto_qb::transfer::TransferCandidate;
using auto_qb::transfer::TransferConfigView;
using auto_qb::transfer::TransferDownloaderPort;
using auto_qb::transfer::TransferModule;
using auto_qb::transfer::TransferPathMapView;
using auto_qb::transfer::TransferRecord;
using auto_qb::transfer::TransferResult;
using auto_qb::transfer::TransferState;
using auto_qb::transfer::TransferStateSlice;
using auto_qb::transfer::TransferTargetTorrent;
using auto_qb::transfer::TransferTargetView;
using namespace auto_qb::transfer;

struct FakeTorrentStore final : TorrentReadModel {
    std::map<TorrentId, auto_qb::contracts::TorrentRef> values;

    std::shared_ptr<const Snapshot> snapshot() const override {
        std::vector<auto_qb::contracts::TorrentRef> rows;
        rows.reserve(values.size());
        for (const auto& [id, ref] : values) rows.push_back(ref);
        return std::make_shared<Snapshot>(std::move(rows));
    }

    auto_qb::contracts::TorrentRef find(const TorrentId& id) const override {
        const auto it = values.find(id);
        return it == values.end() ? nullptr : it->second;
    }
};

struct FakeSourceQb final : QbReadPort {
    std::vector<std::uint8_t> bytes{1, 2, 3, 4};
    bool throw_on_export = false;
    int export_http_status = 0;
    int export_calls = 0;
    std::string exported_hash;

    auto_qb::contracts::SyncResult sync_maindata(std::int64_t, bool) override {
        return {};
    }
    std::string webapi_version() override { return "fake-qb"; }
    std::vector<TorrentFile> torrents_files(const TorrentId&) override { return {}; }
    std::vector<TrackerEntry> torrents_trackers(const TorrentId&) override { return {}; }
    std::vector<Torrent> torrents_info() override { return {}; }

    std::vector<std::uint8_t> export_torrent(const TorrentId& id) override {
        ++export_calls;
        exported_hash = id;
        if (throw_on_export) {
            if (export_http_status != 0) {
                throw HttpStatusError(export_http_status, "export HTTP failure");
            }
            throw std::runtime_error("export boom");
        }
        return bytes;
    }
};

struct DeleteCall {
    std::vector<std::string> hashes;
    bool delete_files = true;
    bool dry_run = false;
};

struct FakeWrites final : WriteActionsPort {
    std::vector<DeleteCall> deletes;
    bool delete_fails = false;
    int delete_failures = 0;

    WriteReceipt make_ok(const std::string& action) {
        WriteReceipt receipt;
        receipt.status = "ok";
        receipt.action = action;
        receipt.detail = "ok";
        return receipt;
    }

    WriteReceipt add_tags(const std::vector<TorrentId>&,
                          const std::vector<std::string>&, bool) override {
        return make_ok("add_tags");
    }
    WriteReceipt remove_tags(const std::vector<TorrentId>&,
                             const std::vector<std::string>&, bool) override {
        return make_ok("remove_tags");
    }
    WriteReceipt delete_tags(const std::vector<std::string>&, bool) override {
        return make_ok("delete_tags");
    }
    WriteReceipt create_category(const std::string&, bool) override {
        return make_ok("create_category");
    }
    WriteReceipt set_category(const std::vector<TorrentId>&, const std::string&, bool) override {
        return make_ok("set_category");
    }
    WriteReceipt pause_torrents(const std::vector<TorrentId>&, bool) override {
        return make_ok("pause");
    }
    WriteReceipt resume_torrents(const std::vector<TorrentId>&, bool) override {
        return make_ok("resume");
    }
    WriteReceipt set_location(const std::vector<TorrentId>&, const std::string&, bool) override {
        return make_ok("set_location");
    }
    WriteReceipt delete_torrents(const std::vector<TorrentId>& hashes,
                                 bool delete_files, bool dry_run) override {
        deletes.push_back({hashes, delete_files, dry_run});
        WriteReceipt receipt;
        receipt.action = "delete_torrents";
        const bool fail = delete_fails && delete_failures++ == 0;
        if (fail) {
            receipt.status = "error";
            receipt.detail = "forced delete failure";
        } else {
            receipt.status = "ok";
            receipt.detail = dry_run ? "dry_run" : "deleted metadata only";
        }
        return receipt;
    }
    WriteReceipt set_download_limit(const std::vector<TorrentId>&, int, bool) override {
        return make_ok("set_download_limit");
    }
    WriteReceipt set_global_speed_limits(const GlobalSpeedWriteRequest&, bool) override {
        return make_ok("global_speed");
    }
};

struct FakeStateSlice final : TransferStateSlice {
    TransferState initial;
    TransferState saved;
    TransferState last_set;
    mutable int get_calls = 0;
    int set_calls = 0;
    int save_calls = 0;
    int fail_from = 0;
    std::string error = "forced state save failure";

    explicit FakeStateSlice(TransferState state = {}) : initial(std::move(state)) {}

    TransferState get() const override {
        ++get_calls;
        return initial;
    }
    void set(const TransferState& value) override {
        ++set_calls;
        last_set = value;
    }
    bool save(const TransferState& value, std::string* out_error = nullptr) override {
        ++save_calls;
        last_set = value;
        if (fail_from > 0 && save_calls >= fail_from) {
            if (out_error) *out_error = error;
            return false;
        }
        initial = value;
        saved = value;
        return true;
    }
};

struct FakeTarget final : TransferDownloaderPort {
    std::string kind = "qb";
    std::string connect_error;
    bool supports_verify_value = true;
    bool pause_ok = true;
    bool find_throws = false;
    std::optional<TransferTargetTorrent> found;
    TransferAddResult add_result = TransferAddResult::added("accepted", "h");
    std::exception_ptr add_exception;

    std::vector<TransferAddRequest> requests;
    std::vector<std::string> pause_calls;
    int connection_calls = 0;
    int find_calls = 0;

    std::string type() const override { return kind; }
    std::vector<std::string> capabilities() const override {
        return field_keys();
    }
    std::string test_connection() override {
        ++connection_calls;
        if (!connect_error.empty()) throw std::runtime_error(connect_error);
        return "fake target";
    }
    TransferAddResult add_torrent(const TransferAddRequest& request) override {
        requests.push_back(request);
        if (add_exception) std::rethrow_exception(add_exception);
        return add_result;
    }
    bool supports_verify() const override { return supports_verify_value; }
    std::optional<TransferTargetTorrent> find_torrent(const std::string& hash) override {
        ++find_calls;
        if (find_throws) throw std::runtime_error("target query boom");
        if (found && found->hash.empty()) found->hash = hash;
        return found;
    }
    bool pause_torrent(const std::string& hash) override {
        pause_calls.push_back(hash);
        return pause_ok;
    }
};

Torrent make_torrent(std::string hash = "h",
                      std::string state = "uploading",
                      double progress = 1.0,
                      std::string save_path = "C:\\data\\movie") {
    Torrent torrent;
    torrent.id = hash;
    torrent.hash_v1 = hash;
    torrent.state = std::move(state);
    torrent.progress = progress;
    torrent.save_path = std::move(save_path);
    torrent.category = "movies";
    torrent.tags = {"alpha", " beta ", "alpha"};
    torrent.ratio_limit = 2.5;
    torrent.seeding_time_limit = 120;
    torrent.up_limit = 1024;
    torrent.dl_limit = 2048;
    torrent.super_seeding = true;
    return torrent;
}

TransferTargetView make_target(bool enabled = true,
                               std::string type = "qb",
                               std::string after_state = "keep") {
    TransferTargetView target;
    target.name = "dst";
    target.type = std::move(type);
    target.base_url = "http://target.example:8080";
    target.username = "u";
    target.password = "p";
    target.enabled = enabled;
    target.skip_check = true;
    target.after_state = std::move(after_state);
    target.fields = default_fields();
    target.path_map.push_back({"C:\\data", "/mnt/data"});
    return target;
}

struct Harness {
    std::shared_ptr<auto_qb::contracts::ConfigView> config;
    std::unique_ptr<FakeTorrentStore> torrents;
    std::unique_ptr<FakeSourceQb> source_qb;
    std::unique_ptr<FakeWrites> writes;
    std::unique_ptr<FakeStateSlice> state_slice;
    std::shared_ptr<FakeTarget> target_holder;
    FakeTarget* target = nullptr;
    int factory_calls = 0;
    std::unique_ptr<TransferModule> module;

    explicit Harness(
        TransferTargetView target_view = make_target(),
        TransferTargetFactory external_factory = {}) {
        config = std::make_shared<auto_qb::contracts::ConfigView>();
        config->web.transfer.targets.push_back(std::move(target_view));
        torrents = std::make_unique<FakeTorrentStore>();
        source_qb = std::make_unique<FakeSourceQb>();
        writes = std::make_unique<FakeWrites>();
        state_slice = std::make_unique<FakeStateSlice>();

        target_holder = std::make_shared<FakeTarget>();
        target = target_holder.get();
        TransferTargetFactory factory;
        if (external_factory) {
            factory = std::move(external_factory);
        } else {
            factory = [this](const TransferTargetView&) -> std::shared_ptr<TransferDownloaderPort> {
                ++factory_calls;
                return target_holder;
            };
        }
        module = std::make_unique<TransferModule>(
            config, *torrents, *source_qb, *writes, std::move(factory));
        module->set_clock([] { return 100.0; });
        module->set_sleeper([](double) {});
        module->set_verify_timing(0.01, 0.01);
        module->set_state_slice(*state_slice);
    }

    void put(Torrent torrent) {
        const TorrentId id = torrent.id;
        torrents->values[id] = std::make_shared<const Torrent>(std::move(torrent));
    }

    TransferBatchResult run(const std::vector<std::string>& hashes = {"h"},
                            bool keep_source = false,
                            bool dry_run = false) {
        return module->run_batch("dst", hashes, keep_source, dry_run, 100.0);
    }

    TransferResult only_result(const TransferBatchResult& batch) const {
        if (batch.results.size() != 1) return {};
        return batch.results.front();
    }
};

bool has_error(const std::vector<std::string>& errors, const std::string& needle) {
    for (const auto& error : errors) {
        if (error.find(needle) != std::string::npos) return true;
    }
    return false;
}

}  // namespace

int main() {
    // State gate matrix.
    CHECK(gate_verdict("missingFiles").code == kCodeMissingFiles);
    CHECK(gate_verdict("downloading").blocked);
    CHECK(gate_verdict("stalledDL").code == kCodeBlockedState);
    CHECK(gate_verdict("queuedDL").blocked);
    CHECK(gate_verdict("checkingDL").blocked);
    CHECK(gate_verdict("allocating").blocked);
    CHECK(gate_verdict("forcedDL").blocked);
    CHECK(gate_verdict("").code == kCodeBlockedState);
    CHECK(gate_verdict("weirdState").code == kCodeBlockedState);
    for (const char* allowed : {"uploading", "stalledUP", "pausedUP", "stoppedUP",
                                "queuedUP", "forcedUP", "checkingUP", "pausedDL",
                                "stoppedDL", "error"}) {
        CHECK(!gate_verdict(allowed).blocked);
    }

    // Path mapping: first match, separator normalization, original-slice suffix.
    TransferPathMapView rule{"C:\\data", "/mnt/data"};
    CHECK(map_save_path("C:\\data\\movies\\a.mkv", {rule}) ==
          "/mnt/data\\movies\\a.mkv");
    TransferPathMapView forward{"C:/data", "/mnt/data"};
    CHECK(map_save_path("C:\\data\\movies\\a.mkv", {forward}) ==
          "/mnt/data\\movies\\a.mkv");
    CHECK(map_save_path("D:\\other", {rule}) == "D:\\other");
    CHECK(map_save_path("C:\\data\\x", {}) == "C:\\data\\x");
    // Python parity: mapping is an ordered raw string prefix, not a path
    // segment-aware directory match.
    CHECK(map_save_path("C:\\data2\\movie\\x", {rule}) ==
          "/mnt/data2\\movie\\x");
    TransferPathMapView first{"C:\\data", "/first"};
    TransferPathMapView second{"C:\\data\\movies", "/second"};
    CHECK(map_save_path("C:\\data\\movies\\a", {first, second}) ==
          "/first\\movies\\a");

    // Skip-check progress boundary.
    CHECK(decide_skip_check(1.0, true).first);
    CHECK(decide_skip_check(0.9999999999, true).first);
    CHECK(!decide_skip_check(0.999999998, true).first);
    CHECK(!decide_skip_check(0.5, true).first);
    CHECK(!decide_skip_check(0.5, false).first);
    CHECK(decide_skip_check(0.5, true).second.find("自动改为校验添加") !=
          std::string::npos);

    // Field mapping: forced save path, tag normalization, numeric and special keys.
    {
        Harness harness;
        Torrent torrent = make_torrent();
        harness.config->web.transfer.targets.front().fields["super_seeding"] = true;
        auto fields = TransferModule::build_fields(
            torrent, harness.config->web.transfer.targets.front(),
            "/mnt/data/movie", true);
        CHECK_EQ(fields["save_path"], std::string("/mnt/data/movie"));
        CHECK_EQ(fields["category"], std::string("movies"));
        // Torrent tags are a set; the leading whitespace is trimmed before join.
        CHECK_EQ(fields["tags"], std::string("beta,alpha"));
        CHECK_EQ(fields["share_ratio_limit"], std::string("2.5"));
        CHECK_EQ(fields["seeding_time_limit"], std::string("120"));
        CHECK_EQ(fields["up_limit"], std::string("1024"));
        CHECK_EQ(fields["down_limit"], std::string("2048"));
        CHECK_EQ(fields["super_seeding"], std::string("true"));
        CHECK(fields.find("is_skip_checking") == fields.end());

        TransferTargetView unknown_fields =
            harness.config->web.transfer.targets.front();
        unknown_fields.fields["bogus"] = true;
        const auto filtered_fields = TransferModule::build_fields(
            torrent, unknown_fields, "/mnt/data/movie", true);
        CHECK(filtered_fields.find("bogus") == filtered_fields.end());

        auto disabled = make_target();
        disabled.fields["super_seeding"] = false;
        disabled.fields["category"] = false;
        disabled.fields["save_path"] = false;  // invalid in parser, but domain forces it.
        auto limited = TransferModule::build_fields(torrent, disabled, "/x", true);
        CHECK(limited.count("save_path") == 1);
        CHECK(limited.count("category") == 0);
        CHECK(limited.count("super_seeding") == 0);

        Torrent empty_values = make_torrent();
        empty_values.category.clear();
        empty_values.tags.clear();
        empty_values.ratio_limit = -1.0;
        empty_values.seeding_time_limit = -1;
        auto empty_fields = TransferModule::build_fields(
            empty_values, harness.config->web.transfer.targets.front(), "/x", true);
        CHECK(empty_fields.count("category") == 0);
        CHECK(empty_fields.count("tags") == 0);
        CHECK_EQ(empty_fields["share_ratio_limit"], std::string("-1"));
        CHECK_EQ(empty_fields["seeding_time_limit"], std::string("-1"));
    }

    // Candidate discovery and explicit hash deduplication.
    {
        Harness harness;
        harness.put(make_torrent("h1"));
        harness.put(make_torrent("h2", "downloading", 0.2));
        const auto candidates = harness.module->discover_candidates({" h1 ", "h2", "missing"});
        CHECK_EQ(candidates.size(), 3U);
        CHECK(candidates[0].found && candidates[0].eligible);
        CHECK(candidates[1].found && !candidates[1].eligible);
        CHECK(candidates[1].code == kCodeBlockedState);
        CHECK(!candidates[2].found);
        CHECK(candidates[2].code == kCodeSourceReadFailed);

        const auto deduplicated = harness.module->discover_candidates({"h1", " h1 "});
        CHECK_EQ(deduplicated.size(), 1U);

        const auto all = harness.module->discover_candidates({});
        CHECK_EQ(all.size(), 2U);
    }

    // Successful full path: export, add, verify, metadata-only source deletion.
    {
        Harness harness;
        harness.put(make_torrent());
        harness.target->found = TransferTargetTorrent{"h", "uploading"};
        const auto batch = harness.run();
        CHECK_EQ(batch.status, std::string("ok"));
        CHECK_EQ(batch.summary.success, 1);
        CHECK_EQ(harness.source_qb->export_calls, 1);
        CHECK_EQ(harness.target->requests.size(), 1U);
        CHECK_EQ(harness.target->requests.front().skip_check, true);
        CHECK_EQ(harness.target->requests.front().probe_hash, std::string("h"));
        CHECK_EQ(harness.writes->deletes.size(), 1U);
        CHECK_EQ(harness.writes->deletes.front().delete_files, false);
        CHECK_EQ(harness.writes->deletes.front().dry_run, false);
        const auto result = harness.only_result(batch);
        CHECK_EQ(result.status, kStatusSuccess);
        CHECK(result.verified);
        CHECK(result.source_deleted);
        CHECK(!result.delete_source_files);
        CHECK(result.state_saved);
        CHECK_EQ(harness.state_slice->saved.results["h"].phase,
                 std::string("completed"));
    }

    // Blocked source is skipped before export and source deletion.
    {
        Harness harness;
        harness.put(make_torrent("h", "missingFiles", 0.0));
        const auto batch = harness.run();
        CHECK_EQ(batch.summary.skipped, 1);
        CHECK_EQ(harness.source_qb->export_calls, 0);
        CHECK(harness.writes->deletes.empty());
        CHECK_EQ(harness.state_slice->saved.results["h"].code, kCodeMissingFiles);
    }

    // Missing source and export failure produce failed terminal records.
    {
        Harness harness;
        const auto missing_batch = harness.run({"nope"});
        CHECK_EQ(missing_batch.summary.failed, 1);
        CHECK_EQ(harness.only_result(missing_batch).code, kCodeSourceReadFailed);

        harness.put(make_torrent("h"));
        harness.source_qb->throw_on_export = true;
        harness.source_qb->export_http_status = 500;
        const auto export_batch = harness.run();
        CHECK_EQ(export_batch.summary.failed, 1);
        const TransferResult& export_result = harness.only_result(export_batch);
        CHECK_EQ(export_result.code, kCodeExportFailed);
        CHECK_EQ(export_result.http_status, 500);
        CHECK(harness.writes->deletes.empty());
    }

    // Dry run has zero target writes, source writes, and persisted state.
    {
        Harness harness;
        harness.put(make_torrent());
        const auto batch = harness.run({"h"}, false, true);
        CHECK_EQ(batch.status, std::string("dry_run"));
        CHECK_EQ(batch.summary.dry_run, 1);
        CHECK_EQ(harness.factory_calls, 0);  // target adapter is not constructed.
        CHECK(harness.writes->deletes.empty());
        CHECK_EQ(harness.state_slice->save_calls, 0);
        CHECK(harness.module->state().results.empty());
        const auto result = harness.only_result(batch);
        CHECK_EQ(result.status, kStatusDryRun);
        CHECK(!result.state_saved);
        CHECK(result.dry_run);
    }

    // Duplicate target add is an idempotent skip and does not delete source.
    {
        Harness harness;
        harness.put(make_torrent());
        harness.target->add_result = TransferAddResult::skipped("already exists", "h");
        const auto first = harness.run();
        CHECK_EQ(first.summary.skipped, 1);
        CHECK_EQ(harness.writes->deletes.size(), 0U);
        CHECK_EQ(harness.state_slice->saved.results["h"].code, kCodeDuplicate);

        const auto second = harness.run();
        CHECK_EQ(second.summary.skipped, 1);
        CHECK_EQ(harness.target->requests.size(), 2U);  // read-only export/reprobe is safe.
        CHECK_EQ(harness.writes->deletes.size(), 0U);
        CHECK_EQ(harness.state_slice->saved.results["h"].attempts, 2);
    }

    // Auth and add failures do not delete source or advance to deletion phase.
    {
        Harness harness;
        harness.put(make_torrent());
        harness.target->add_result = TransferAddResult::failed("login failed / 401");
        const auto batch = harness.run();
        const auto result = harness.only_result(batch);
        CHECK_EQ(result.status, kStatusFailed);
        CHECK_EQ(result.code, kCodeAuthFailed);
        CHECK_EQ(result.phase, std::string("add_failed"));
        CHECK(harness.writes->deletes.empty());

        Harness add_failure;
        add_failure.put(make_torrent());
        add_failure.target->add_result = TransferAddResult::failed("qB Fails.");
        const auto add_batch = add_failure.run();
        CHECK_EQ(add_failure.only_result(add_batch).code, kCodeAddFailed);
        CHECK(add_failure.writes->deletes.empty());

        Harness http_500;
        http_500.put(make_torrent());
        http_500.target->add_result =
            TransferAddResult::failed("qB add torrent failed: HTTP 500", "", {}, 500);
        const auto http_500_batch = http_500.run();
        const TransferResult& http_500_result = http_500.only_result(http_500_batch);
        CHECK_EQ(http_500_result.code, kCodeAddFailed);
        CHECK_EQ(http_500_result.http_status, 500);

        Harness http_403;
        http_403.put(make_torrent());
        http_403.target->add_result =
            TransferAddResult::failed("qB add torrent failed: HTTP 403", "", {}, 403);
        const auto http_403_batch = http_403.run();
        CHECK_EQ(http_403.only_result(http_403_batch).code, kCodeAuthFailed);
    }

    // Target verification failure conservatively keeps source.
    {
        Harness timeout;
        timeout.put(make_torrent());
        timeout.target->found.reset();
        const auto batch = timeout.run();
        CHECK_EQ(timeout.only_result(batch).code, kCodeVerifyTimeout);
        CHECK(timeout.writes->deletes.empty());
        CHECK_EQ(timeout.state_slice->saved.results["h"].phase,
                 std::string("verify_timeout"));

        Harness unsupported;
        unsupported.put(make_torrent());
        unsupported.target->supports_verify_value = false;
        const auto unsupported_batch = unsupported.run();
        CHECK_EQ(unsupported.only_result(unsupported_batch).code,
                 kCodeVerifyUnsupported);
        CHECK(unsupported.writes->deletes.empty());

        Harness bad_state;
        bad_state.put(make_torrent());
        bad_state.target->found = TransferTargetTorrent{"h", "error"};
        const auto bad_batch = bad_state.run();
        CHECK_EQ(bad_state.only_result(bad_batch).code, kCodeTargetError);
        CHECK(bad_state.writes->deletes.empty());

        Harness query_error;
        query_error.put(make_torrent());
        query_error.target->find_throws = true;
        const auto query_batch = query_error.run();
        CHECK_EQ(query_error.only_result(query_batch).code, kCodeTargetError);
    }

    // Pause failure is non-fatal after verified add.
    {
        Harness harness(make_target(true, "qb", "paused"));
        harness.put(make_torrent());
        harness.target->found = TransferTargetTorrent{"h", "uploading"};
        harness.target->pause_ok = false;
        const auto result = harness.only_result(harness.run());
        CHECK_EQ(result.status, kStatusSuccess);
        CHECK(!result.target_paused);
        CHECK(!result.notes.empty());
        CHECK(harness.writes->deletes.size() == 1U);
    }

    // Keep source suppresses metadata deletion.
    {
        Harness harness;
        harness.put(make_torrent());
        harness.target->found = TransferTargetTorrent{"h", "uploading"};
        const auto result = harness.only_result(harness.run({"h"}, true));
        CHECK_EQ(result.status, kStatusSuccess);
        CHECK(result.keep_source);
        CHECK(!result.source_deleted);
        CHECK(!result.delete_source_files);
        CHECK(harness.writes->deletes.empty());
    }

    // Source deletion failure remains a successful transfer with explicit code.
    {
        Harness harness;
        harness.put(make_torrent());
        harness.target->found = TransferTargetTorrent{"h", "uploading"};
        harness.writes->delete_fails = true;
        const auto batch = harness.run();
        CHECK_EQ(batch.status, std::string("ok"));
        CHECK_EQ(batch.summary.success, 1);
        CHECK_EQ(batch.summary.source_delete_failed, 1);
        const auto result = harness.only_result(batch);
        CHECK_EQ(result.code, kCodeSourceDeleteFailed);
        CHECK(!result.source_deleted);
        CHECK_EQ(result.phase, std::string("source_delete_failed"));
        CHECK_EQ(harness.writes->deletes.size(), 1U);
        CHECK(!harness.writes->deletes.front().delete_files);
        CHECK(!harness.writes->deletes.front().dry_run);
        CHECK(!result.delete_source_files);
    }

    // Explicit retry only retries failed records and increments attempts.
    {
        Harness harness;
        harness.put(make_torrent());
        harness.target->add_result = TransferAddResult::failed("temporary failure");
        const auto first = harness.run();
        CHECK_EQ(first.summary.failed, 1);
        CHECK_EQ(harness.state_slice->saved.results["h"].attempts, 1);

        harness.target->add_result = TransferAddResult::added("accepted", "h");
        harness.target->found = TransferTargetTorrent{"h", "uploading"};
        const auto retried = harness.module->retry_failed("dst", {}, false, false, 101.0);
        CHECK_EQ(retried.summary.success, 1);
        CHECK_EQ(harness.state_slice->saved.results["h"].attempts, 2);
        CHECK_EQ(harness.state_slice->saved.results["h"].status, kStatusSuccess);

        const auto second_retry = harness.module->retry_failed("dst", {}, false, false, 102.0);
        CHECK_EQ(second_retry.summary.total, 0);
    }

    // Retry preserves normalized original hash and keep/dry-run arguments.
    {
        Harness keep_retry;
        keep_retry.put(make_torrent());
        keep_retry.target->add_result = TransferAddResult::failed("temporary failure");
        keep_retry.run({"h"});
        keep_retry.target->add_result = TransferAddResult::added("accepted", "h");
        keep_retry.target->found = TransferTargetTorrent{"h", "uploading"};

        const auto kept = keep_retry.module->retry_failed(
            "dst", {" h "}, true, false, 103.0);
        const TransferResult& kept_result = keep_retry.only_result(kept);
        CHECK_EQ(kept.summary.success, 1);
        CHECK_EQ(keep_retry.source_qb->exported_hash, std::string("h"));
        CHECK_EQ(keep_retry.target->requests.back().probe_hash, std::string("h"));
        CHECK(kept_result.keep_source);
        CHECK(!kept_result.source_deleted);
        CHECK(keep_retry.writes->deletes.empty());
        CHECK_EQ(keep_retry.state_slice->saved.results.at("h").keep_source, true);

        Harness dry_retry;
        dry_retry.put(make_torrent());
        dry_retry.target->add_result = TransferAddResult::failed("temporary failure");
        dry_retry.run({"h"});
        const int factories_before_dry = dry_retry.factory_calls;
        const int saves_before_dry = dry_retry.state_slice->save_calls;
        const auto dry = dry_retry.module->retry_failed(
            "dst", {"h"}, false, true, 104.0);
        CHECK_EQ(dry.status, std::string("dry_run"));
        CHECK_EQ(dry.summary.dry_run, 1);
        CHECK(dry.results.front().dry_run);
        CHECK_EQ(dry_retry.factory_calls, factories_before_dry);
        CHECK(dry_retry.writes->deletes.empty());
        CHECK_EQ(dry_retry.state_slice->save_calls, saves_before_dry);
        CHECK_EQ(dry_retry.state_slice->saved.results.at("h").status,
                 kStatusFailed);
        CHECK_EQ(dry_retry.state_slice->saved.results.at("h").attempts, 1);
    }

    // F13/F15: parser normalization must affect persisted names, retries, mapping.
    {
        const std::string config_json = R"({
          "targets": [{
            "name": "  dst  ",
            "enabled": true,
            "base_url": "  http://target.example:8080  ",
            "path_map": [{"from": "  C:\\data  ", "to": "  /mnt/data  "}]
          }]
        })";
        const auto parsed = auto_qb::config_runtime::parse_transfer_config(
            auto_qb::platform::Json::parse(config_json));
        CHECK_EQ(parsed.targets.size(), 1U);
        CHECK(parsed.targets.front().enabled);
        CHECK_EQ(parsed.targets.front().name, std::string("dst"));
        CHECK_EQ(parsed.targets.front().base_url,
                 std::string("http://target.example:8080"));
        CHECK_EQ(parsed.targets.front().path_map.size(), 1U);
        CHECK_EQ(parsed.targets.front().path_map.front().from,
                 std::string("C:\\data"));
        CHECK_EQ(parsed.targets.front().path_map.front().to,
                 std::string("/mnt/data"));

        Harness mapped(parsed.targets.front());
        const auto applied = mapped.module->apply_config(mapped.config);
        CHECK(applied.ok);
        CHECK(applied.errors.empty());
        mapped.put(make_torrent("h"));
        mapped.target->found = TransferTargetTorrent{"h", "uploading"};
        const auto batch = mapped.run();
        CHECK_EQ(batch.summary.success, 1);
        CHECK_EQ(mapped.target->requests.size(), 1U);
        if (mapped.target->requests.size() == 1U) {
            CHECK_EQ(mapped.target->requests.front().fields.at("save_path"),
                     std::string("/mnt/data\\movie"));
        }
        CHECK_EQ(mapped.state_slice->saved.results.at("h").target_name,
                 std::string("dst"));

        Harness retry_target(parsed.targets.front());
        retry_target.put(make_torrent("h"));
        retry_target.target->add_result = TransferAddResult::failed("temporary");
        retry_target.run();
        CHECK_EQ(retry_target.state_slice->saved.results.at("h").target_name,
                 std::string("dst"));
        retry_target.target->add_result = TransferAddResult::added("accepted", "h");
        retry_target.target->found = TransferTargetTorrent{"h", "uploading"};
        const auto retried = retry_target.module->retry_failed(
            "dst", {}, false, false, 105.0);
        CHECK_EQ(retried.summary.success, 1);
        CHECK_EQ(retry_target.state_slice->saved.results.at("h").attempts, 2);
    }

    // F18: retry isolation across targets and non-failed explicit hashes.
    {
        Harness harness;
        harness.put(make_torrent("h1"));
        harness.target->found = TransferTargetTorrent{"h1", "uploading"};

        auto make_record = [](std::string hash, std::string target,
                             std::string status, int attempts) {
            TransferRecord record;
            record.hash = hash;
            record.source_hash = hash;
            record.target_name = std::move(target);
            record.status = std::move(status);
            record.phase = "add_failed";
            record.attempts = attempts;
            return record;
        };
        harness.state_slice->initial.results["h1"] =
            make_record("h1", "dst", kStatusFailed, 1);
        harness.state_slice->initial.results["h2"] =
            make_record("h2", "dst", kStatusSuccess, 1);
        harness.state_slice->initial.results["h3"] =
            make_record("h3", "dst", kStatusSkipped, 1);
        harness.state_slice->initial.results["h4"] =
            make_record("h4", "other", kStatusFailed, 1);

        const auto retried = harness.module->retry_failed(
            "dst", {}, false, false, 106.0);
        CHECK_EQ(retried.summary.total, 1);
        CHECK_EQ(retried.summary.success, 1);
        CHECK_EQ(harness.source_qb->export_calls, 1);
        CHECK_EQ(harness.target->requests.size(), 1U);
        CHECK_EQ(harness.state_slice->saved.results.at("h1").status,
                 kStatusSuccess);
        CHECK_EQ(harness.state_slice->saved.results.at("h1").attempts, 2);
        CHECK_EQ(harness.state_slice->saved.results.at("h2").attempts, 1);
        CHECK_EQ(harness.state_slice->saved.results.at("h3").attempts, 1);
        CHECK_EQ(harness.state_slice->saved.results.at("h4").status,
                 kStatusFailed);
        CHECK_EQ(harness.state_slice->saved.results.at("h4").attempts, 1);

        const auto non_failed = harness.module->retry_failed(
            "dst", {"h2", "h3"}, false, false, 107.0);
        CHECK_EQ(non_failed.summary.total, 0);
        CHECK_EQ(harness.source_qb->export_calls, 1);
        CHECK_EQ(harness.target->requests.size(), 1U);

        const auto other_target = harness.module->retry_failed(
            "dst", {"h4"}, false, false, 108.0);
        CHECK_EQ(other_target.summary.total, 0);
        CHECK_EQ(harness.source_qb->export_calls, 1);
        CHECK_EQ(harness.target->requests.size(), 1U);
        CHECK_EQ(harness.state_slice->saved.results.at("h4").attempts, 1);
        CHECK_EQ(harness.writes->deletes.size(), 1U);
        CHECK(!harness.writes->deletes.front().delete_files);
    }

    // F14: a trimmed base URL is what reaches the real qB HTTP client.
    {
        httplib::Server server;
        std::atomic<int> version_calls{0};
        server.Post("/api/v2/auth/login", [](const httplib::Request& req,
                                            httplib::Response& res) {
            if (req.get_param_value("username") == "u" &&
                req.get_param_value("password") == "p") {
                res.set_header("Set-Cookie", "SID=test; path=/");
                res.set_content("Ok.", "text/plain");
            } else {
                res.status = 403;
            }
        });
        server.Get("/api/v2/app/webapiVersion",
                   [&](const httplib::Request&, httplib::Response& res) {
                       ++version_calls;
                       res.set_content("\"4.6.4\"", "application/json");
                   });
        const int port = server.bind_to_any_port("127.0.0.1");
        CHECK(port > 0);
        std::thread thread([&] { server.listen_after_bind(); });

        const std::string config_text =
            R"({"targets":[{"name":"dst","username":"u","password":"p","base_url":" http://127.0.0.1:)" +
            std::to_string(port) + R"(  "}]})";
        const auto parsed = auto_qb::config_runtime::parse_transfer_config(
            auto_qb::platform::Json::parse(config_text));
        CHECK_EQ(parsed.targets.front().base_url,
                 "http://127.0.0.1:" + std::to_string(port));
        const auto adapter = auto_qb::app::make_qb_transfer_target_adapter(
            parsed.targets.front());
        CHECK(adapter->test_connection().find("4.6.4") != std::string::npos);
        CHECK_EQ(version_calls.load(), 1);

        server.stop();
        thread.join();
    }

    // F12/F16: HTTP 409 is probed and can become an idempotent duplicate skip.
    {
        httplib::Server server;
        std::atomic<int> add_calls{0};
        std::atomic<int> info_calls{0};
        server.Post("/api/v2/auth/login", [](const httplib::Request& req,
                                            httplib::Response& res) {
            if (req.get_param_value("username") == "u" &&
                req.get_param_value("password") == "p") {
                res.set_header("Set-Cookie", "SID=dup; path=/");
                res.set_content("Ok.", "text/plain");
            } else {
                res.status = 403;
            }
        });
        server.Get("/api/v2/app/webapiVersion",
                   [](const httplib::Request&, httplib::Response& res) {
                       res.set_content("\"4.6.4\"", "application/json");
                   });
        server.Post("/api/v2/torrents/add",
                    [&](const httplib::Request&, httplib::Response& res) {
                        ++add_calls;
                        res.status = 409;
                        res.set_content("", "text/plain");
                    });
        server.Get("/api/v2/torrents/info",
                   [&](const httplib::Request& req, httplib::Response& res) {
                       const int call_number = ++info_calls;
                       const std::string requested =
                           req.get_param_value("hashes");
                       const bool asks_for_existing =
                           requested.find("h1") != std::string::npos;
                       if (asks_for_existing || call_number == 1) {
                           res.set_content(
                               R"([{"hash":"h1","name":"existing","state":"uploading","progress":1.0}])",
                               "application/json");
                       } else {
                           res.set_content("[]", "application/json");
                       }
                   });
        const int port = server.bind_to_any_port("127.0.0.1");
        CHECK(port > 0);
        std::thread thread([&] { server.listen_after_bind(); });

        TransferTargetView target = make_target();
        target.base_url = "http://127.0.0.1:" + std::to_string(port);
        Harness harness(
            target,
            [](const TransferTargetView& view) {
                return auto_qb::app::make_qb_transfer_target_adapter(view);
            });
        harness.put(make_torrent("h1"));
        const auto duplicate_batch = harness.run({"h1"});
        const TransferResult duplicate = harness.only_result(duplicate_batch);
        CHECK_EQ(duplicate.status, kStatusSkipped);
        CHECK_EQ(duplicate.code, kCodeDuplicate);
        CHECK_EQ(duplicate.http_status, 409);
        CHECK(harness.writes->deletes.empty());
        CHECK(harness.state_slice->saved.results.at("h1").status ==
              kStatusSkipped);

        harness.put(make_torrent("h2"));
        const auto missing_batch = harness.run({"h2"});
        const TransferResult missing = harness.only_result(missing_batch);
        CHECK_EQ(missing.status, kStatusFailed);
        CHECK_EQ(missing.code, kCodeAddFailed);
        CHECK_EQ(missing.http_status, 409);
        CHECK(harness.writes->deletes.empty());
        CHECK_EQ(harness.state_slice->saved.results.at("h2").status,
                 kStatusFailed);
        CHECK(add_calls.load() >= 2);
        CHECK(info_calls.load() >= 2);

        server.stop();
        thread.join();
    }

    // State save failure rolls back both C++ and slice projections.
    {
        Harness harness;
        harness.put(make_torrent());
        harness.target->found = TransferTargetTorrent{"h", "uploading"};
        harness.state_slice->fail_from = 1;
        const auto batch = harness.run();
        CHECK(!batch.state_saved);
        CHECK_EQ(batch.status, std::string("error"));
        CHECK(!batch.error.empty());
        CHECK(harness.module->state().results.empty());
        CHECK(harness.state_slice->saved.results.empty());
        CHECK(harness.state_slice->last_set.results.empty());
    }

    // State JSON compatibility: English and Chinese fields, missing reason.
    {
        const std::string json = R"({
          "version": 1,
          "updated_at": 42.5,
          "records": {
            "oldhash": {
              "来源哈希": "source-hash",
              "目标": "dst",
              "状态": "failed",
              "原因": "中文原因",
              "phase": "add_failed",
              "attempts": 3,
              "updated_at": 77.5,
              "keep_source": true,
              "source_deleted": true,
              "delete_source_files": true,
              "skip_check": true,
              "verified": true,
              "target_paused": true,
              "dry_run": true
            }
          }
        })";
        std::vector<std::string> errors;
        const TransferState parsed = parse_transfer_state(json, &errors);
        CHECK(errors.empty());
        CHECK_EQ(parsed.updated_at, 42.5);
        CHECK_EQ(parsed.results.size(), 1U);
        const TransferRecord& record = parsed.results.at("oldhash");
        CHECK_EQ(record.hash, std::string("oldhash"));
        CHECK_EQ(record.source_hash, std::string("source-hash"));
        CHECK_EQ(record.target_name, std::string("dst"));
        CHECK_EQ(record.status, kStatusFailed);
        CHECK_EQ(record.reason, std::string("中文原因"));
        CHECK_EQ(record.phase, std::string("add_failed"));
        CHECK_EQ(record.attempts, 3);
        CHECK_EQ(record.updated_at, 77.5);
        CHECK(record.keep_source);
        CHECK(record.source_deleted);
        // Legacy delete_files=true cannot weaken source-data protection.
        CHECK(!record.delete_source_files);
        CHECK(record.skip_check);
        CHECK(record.verified);
        CHECK(record.target_paused);
        CHECK(record.dry_run);

        const std::string serialized = serialize_transfer_state(parsed);
        const TransferState roundtrip = parse_transfer_state(serialized);
        CHECK(roundtrip == parsed);

        const TransferState entries = parse_transfer_state(
            R"({"entries":{"x":{"status":"skipped","code":"duplicate"}}})");
        CHECK_EQ(entries.results.size(), 1U);
        CHECK_EQ(entries.results.at("x").code, kCodeDuplicate);

        std::vector<std::string> bad_errors;
        parse_transfer_state("{not json", &bad_errors);
        CHECK(!bad_errors.empty());
    }

    // Runtime config hot apply rejects invalid replacement and keeps old slice.
    {
        Harness harness;
        auto invalid = std::make_shared<auto_qb::contracts::ConfigView>();
        invalid->web.transfer.targets.push_back(make_target());
        invalid->web.transfer.targets.push_back(make_target());  // duplicate name
        TransferConfigApplyResult apply = harness.module->apply_config(invalid);
        CHECK(!apply.ok);
        CHECK(!apply.errors.empty());
        CHECK_EQ(harness.module->config().targets.size(), 1U);

        auto valid = std::make_shared<auto_qb::contracts::ConfigView>();
        TransferTargetView renamed = make_target();
        renamed.name = "other";
        valid->web.transfer.targets.push_back(renamed);
        CHECK(harness.module->apply_config(valid).ok);
        CHECK_EQ(harness.module->config().targets.front().name, std::string("other"));

        std::string resolve_error;
        CHECK(!harness.module->resolve_target("missing", true, &resolve_error).has_value());
        CHECK(!resolve_error.empty());
        auto disabled = make_target(true);
        disabled.name = "disabled";
        disabled.enabled = false;
        auto cfg = std::make_shared<auto_qb::contracts::ConfigView>();
        cfg->web.transfer.targets.push_back(disabled);
        harness.module->apply_config(cfg);
        CHECK(!harness.module->resolve_target("disabled", true).has_value());
        CHECK(harness.module->resolve_target("disabled", false).has_value());
    }

    // Config validation matrix.
    auto validate = [](const std::string& config_json) {
        return auto_qb::config_runtime::validate_config(
            auto_qb::platform::Json::parse(config_json));
    };
    const std::string valid = R"({
      "config": {"web": {"enabled": true, "transfer": {"targets": [{
        "name": "dst", "type": "qb", "base_url": "http://127.0.0.1:8080",
        "enabled": true, "after_state": "paused", "skip_check": false,
        "fields": {"save_path": true, "tags": false, "super_seeding": true},
        "path_map": [{"from": "C:\\data", "to": "/data"}]
      }]}}}
    })";
    CHECK(validate(valid).empty());

    const std::string tr_valid = R"({
      "config": {"web": {"transfer": {"targets": [{
        "name": "tr", "type": "tr", "base_url": "http://127.0.0.1:9091",
        "enabled": false
      }]}}}
    })";
    CHECK(validate(tr_valid).empty());

    CHECK(has_error(validate(R"({"config":{"web":{"transfer":[]}}})"),
                    "config.web.transfer"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":{}}}}})"),
                    "config.web.transfer.targets"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[{"name":""}]}}}})"),
                    ".name"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x"},{"name":"x"}]}}}})"), "重名"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x","type":"deluge"}]}}}})"), ".type"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x","type":123}]}}}})"), "取值非法: '123'"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x","after_state":true}]}}}})"), "取值非法: 'True'"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x","enabled":true,"base_url":""}]}}}})"), "启用时必须配置"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x","base_url":"ftp://x"}]}}}})"), "http(s) URL"));
    {
        const std::string url_with_at = R"({"config":{"web":{"transfer":{"targets":[
          {"name":"x","base_url":"ftp://user:secret@host/path@seg?a=@b"}]}}}})";
        const auto url_errors = validate(url_with_at);
        CHECK(has_error(url_errors, "host/path@seg?a=@b"));
        CHECK(!has_error(url_errors, "secret"));
    }
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x","after_state":"delete"}]}}}})"), ".after_state"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x","fields":{"bogus":true}}]}}}})"), "未知键"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x","fields":{"tags":"yes"}}]}}}})"), "tags"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x","fields":{"save_path":false}}]}}}})"), "保存路径"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x","path_map":[{"from":"C:\\a"}]}]}}}})"), ".to"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x","path_map":[{"from":"","to":"/x"}]}]}}}})"), ".from"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x","path_map":"nope"}]}}}})"), "必须是列表"));
    CHECK(has_error(validate(R"({"config":{"web":{"transfer":{"targets":[
      {"name":"x","path_map":[{"from":1,"to":"/x"}]}]}}}})"), "必须是字符串"));
    CHECK(has_error(validate(R"({"config":{"web":{"bogus":1}}})"),
                    "config.web: 未知键"));

    return auto_qb::test::failures();
}
