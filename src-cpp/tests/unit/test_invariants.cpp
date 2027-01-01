#include "test_framework.hpp"

#include <atomic>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/platform/fs.hpp"
#include "auto_qb/runtime/runtime.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/speed_policy/module.hpp"
#include "auto_qb/state_ledger/state.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/write_actions/write_actions.hpp"
#include "nlohmann/json.hpp"

namespace {

using auto_qb::contracts::ConfigView;
using auto_qb::contracts::RuntimeConfigView;
using auto_qb::contracts::SyncResult;
using auto_qb::contracts::Torrent;
using auto_qb::contracts::TrafficSnapshotView;
using auto_qb::speed_policy::SpeedCurvePointView;
using auto_qb::speed_policy::SpeedPeriodCurveView;
using auto_qb::speed_policy::SpeedPolicyConfigView;

class EmptyQb final : public auto_qb::contracts::QbReadPort {
public:
    SyncResult sync_maindata(std::int64_t rid, bool) override {
        SyncResult result;
        result.rid = rid + 1;
        result.full_update = true;
        ++calls;
        return result;
    }
    std::string webapi_version() override { return "5.2.3"; }
    std::vector<auto_qb::contracts::TorrentFile> torrents_files(
        const auto_qb::contracts::TorrentId&) override { return {}; }
    std::vector<auto_qb::contracts::TrackerEntry> torrents_trackers(
        const auto_qb::contracts::TorrentId&) override { return {}; }
    std::vector<auto_qb::contracts::Torrent> torrents_info() override { return {}; }

    int calls = 0;
};

std::shared_ptr<ConfigView> runtime_config() {
    auto config = std::make_shared<ConfigView>();
    auto runtime = std::make_shared<RuntimeConfigView>();
    runtime->sync_interval = 1.0;
    runtime->state_save_interval = 120.0;
    runtime->main_tick = 1.0;
    config->runtime = runtime;
    return config;
}

void write_text(const std::filesystem::path& path, const std::string& text) {
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    out << text;
}

void test_conservative_defaults() {
    const auto config_owner = runtime_config();
    const ConfigView& config = *config_owner;

    // 高风险/会产生外部副作用或绕过校验的能力默认关闭；删除标签集合为空。
    CHECK(!config.dry_run_configured);
    CHECK(!config.web.enabled);
    CHECK(!config.notify.enabled);
    CHECK(!config.relocate.enabled);
    CHECK(!config.hr_check.enabled);
    CHECK(!config.download_fuse.enabled);
    CHECK(config.traffic_source.enabled);
    CHECK(!config.traffic_source.provider.empty());
    CHECK(!config.grouping.cross_group_conflict_check);
    CHECK(!config.web.skip_local_verify);
    CHECK(config.delete_tags.empty());
    CHECK(config.delete_tags_if_has_no_torrents.empty());
    CHECK_EQ(config.runtime->state_save_interval, 120.0);
}

void test_state_write_idempotence_and_corrupt_load_preserves_files() {
    const auto_qb::test::ScopedTempDir base("auto_qb_invariant_state");

    const auto state_file = base / "state.json";
    const auto shard_dir = std::filesystem::path(state_file.string() + ".d");
    {
        auto_qb::state_ledger::StateLedger ledger(state_file);
        ledger.data()["exec_history"] = nlohmann::json::array({"a"});
        ledger.data()["speed_limit_curve"] = nlohmann::json::object();
        ledger.data()["relocate"] = nlohmann::json::object();
        ledger.save();
    }

    const auto manifest_path = shard_dir / "manifest.json";
    const auto rules_path = shard_dir / "rules.v2.json";
    const std::string manifest_before = auto_qb::platform::read_text_file(manifest_path);
    const std::string rules_before = auto_qb::platform::read_text_file(rules_path);

    {
        auto_qb::state_ledger::StateLedger ledger(state_file);
        CHECK(ledger.load());
        ledger.save();
    }
    CHECK_EQ(auto_qb::platform::read_text_file(manifest_path), manifest_before);
    CHECK_EQ(auto_qb::platform::read_text_file(rules_path), rules_before);

    write_text(manifest_path, "{broken-json");
    {
        auto_qb::state_ledger::StateLedger corrupted(state_file);
        std::string error;
        CHECK(!corrupted.load(&error));
        CHECK(!error.empty());
    }

    // Failed load must not repair/overwrite the manifest or shards.
    CHECK_EQ(auto_qb::platform::read_text_file(manifest_path), std::string("{broken-json"));
    CHECK_EQ(auto_qb::platform::read_text_file(rules_path), rules_before);
}

void test_unsafe_shard_path_does_not_escape_state_dir() {
    const auto_qb::test::ScopedTempDir base("auto_qb_invariant_path");
    const auto shard_dir = base / "state.json.d";
    std::filesystem::create_directories(shard_dir);
    write_text(shard_dir / "manifest.json",
               R"({"schema_version":5,"shards":{"evil":{"file":"../../evil.json"}}})");
    write_text(shard_dir / "rules.v2.json", "{}");
    write_text(shard_dir / "misc.v2.json", "{}");
    write_text(shard_dir / "relocate.v2.json", "{}");
    write_text(shard_dir / "torrents.v2.json", "{}");
    write_text(shard_dir / "curve.v2.json", "{}");

    auto_qb::state_ledger::StateLedger ledger(base / "state.json");
    std::string error;
    CHECK(!ledger.load(&error));
    CHECK(error.find("invalid shard") != std::string::npos);
    CHECK(!std::filesystem::exists(base / "evil.json"));
}

void test_runtime_exception_and_state_save_failure_keep_tick_semantics() {
    const auto_qb::test::ScopedTempDir base("auto_qb_invariant_runtime");

    // A regular file at the parent of state.json.d makes atomic shard writes
    // fail.  The original task exception must still propagate and the tick is
    // counted exactly once.
    write_text(base / "blocker", "not-a-directory");
    const auto state_file = base / "blocker" / "state.json";

    EmptyQb qb;
    auto_qb::torrent_store::TorrentStore store;
    auto_qb::sync_pipeline::StageBoard board;
    auto_qb::sync_pipeline::SyncPipeline pipeline(qb, store, board);
    auto_qb::state_ledger::StateLedger state(state_file);
    auto_qb::runtime::Runtime runtime(runtime_config(), pipeline, state);
    runtime.hooks().task_line = [] { throw std::runtime_error("injected task failure"); };

    bool propagated = false;
    try {
        runtime.run_once(false);
    } catch (const std::runtime_error& error) {
        propagated = std::string(error.what()) == "injected task failure";
    }
    CHECK(propagated);
    CHECK_EQ(runtime.ticks(), 1);
    CHECK_EQ(qb.calls, 1);
}

void test_state_load_rejects_invalid_legacy_and_shard_contracts() {
    const auto_qb::test::ScopedTempDir root("auto_qb_invariant_state_contracts");

    struct Case {
        std::string name;
        std::string legacy_state;
        bool create_shard_dir = false;
        nlohmann::json manifest;
        std::vector<std::pair<std::string, std::string>> shard_files;
        std::string expected_error;
    };

    const nlohmann::json valid_manifest = {
        {"schema_version", 5},
        {"shards", {{"rules", {{"file", "rules.v2.json"}}}}},
    };
    std::vector<Case> cases = {
        {"legacy_not_object", "[]", false, {}, {}, "not an object"},
        {"legacy_bad_schema", R"({"schema_version":0})", false, {}, {},
         "schema_version invalid"},
        {"manifest_not_object", "", true, nlohmann::json::array(), {},
         "manifest invalid"},
        {"manifest_schema_type", "", true,
         {{"schema_version", "5"}, {"shards", nlohmann::json::object()}}, {},
         "schema_version"},
        {"manifest_schema_zero", "", true,
         {{"schema_version", 0}, {"shards", nlohmann::json::object()}}, {},
         "schema_version"},
        {"manifest_missing_shards", "", true,
         {{"schema_version", 5}}, {}, "missing shards"},
        {"manifest_bad_shard_entry", "", true,
         {{"schema_version", 5}, {"shards", {{"rules", nlohmann::json::array()}}}},
         {}, "shard entry"},
        {"missing_shard_file", "", true, valid_manifest, {}, "shard missing"},
        {"shard_not_object", "", true, valid_manifest,
         {{"rules.v2.json", "[]"}}, "shard is not an object"},
    };

    for (const Case& item : cases) {
        const auto base = root / item.name;
        std::filesystem::create_directories(base);
        const auto state_file = base / "state.json";
        const auto shard_dir = base / "state.json.d";
        if (!item.legacy_state.empty()) write_text(state_file, item.legacy_state);
        if (item.create_shard_dir) {
            std::filesystem::create_directories(shard_dir);
            write_text(shard_dir / "manifest.json", item.manifest.dump());
            for (const auto& [name, content] : item.shard_files)
                write_text(shard_dir / name, content);
        }

        auto_qb::state_ledger::StateLedger ledger(state_file);
        std::string error;
        CHECK(!ledger.load(&error));
        CHECK(error.find(item.expected_error) != std::string::npos);
        CHECK(!std::filesystem::exists(shard_dir / "rules.v2.json") ||
              item.name == "shard_not_object");
    }
}

void test_write_actions_skip_empty_inputs_before_network_or_store() {
    auto_qb::qb_client::QbClient qb({});
    auto_qb::torrent_store::TorrentStore store;
    auto_qb::write_actions::WriteActions actions(qb, store);
    const std::vector<std::string> no_hashes;
    const std::vector<std::string> no_tags;
    const std::vector<std::string> hash = {"abc"};
    const std::vector<std::string> tag = {"x"};

    const auto assert_noop = [](const auto& receipt, const std::string& action) {
        CHECK_EQ(receipt.action, action);
        CHECK_EQ(receipt.status, std::string("ok"));
        CHECK_EQ(receipt.detail, std::string("noop"));
    };

    assert_noop(actions.add_tags(no_hashes, tag, false), "add_tags");
    assert_noop(actions.add_tags(hash, no_tags, false), "add_tags");
    assert_noop(actions.remove_tags(no_hashes, tag, false), "remove_tags");
    assert_noop(actions.remove_tags(hash, no_tags, false), "remove_tags");
    assert_noop(actions.delete_tags(no_tags, false), "delete_tags");
    assert_noop(actions.create_category("", false), "create_category");
    assert_noop(actions.set_category(no_hashes, "cat", false), "set_category");
    assert_noop(actions.pause_torrents(no_hashes, false), "pause");
    assert_noop(actions.resume_torrents(no_hashes, false), "resume");
    assert_noop(actions.set_location(no_hashes, "/tmp", false), "set_location");
    assert_noop(actions.set_location(hash, "", false), "set_location");
    assert_noop(actions.set_download_limit(no_hashes, 1024, false),
                "set_download_limit");
    assert_noop(actions.delete_torrents(no_hashes, true, false), "delete");

    const auto global = actions.set_global_speed_limits(
        std::nullopt, std::nullopt, false);
    assert_noop(global, "set_global_speed_limits");
    const auto global_overload = actions.set_global_speed_limits(
        std::optional<int>{}, std::optional<int>{}, false);
    assert_noop(global_overload, "set_global_speed_limits");
}

void test_speed_merge_uses_strictest_positive_limit() {
    SpeedPolicyConfigView config;
    config.enabled = true;
    SpeedPeriodCurveView first;
    first.period = "day";
    first.upload_points.emplace();
    first.upload_points->push_back({1, 2 * 1024 * 1024});
    SpeedPeriodCurveView second;
    second.period = "7D";
    second.upload_points.emplace();
    second.upload_points->push_back({1, 1024 * 1024});
    config.curves = {first, second};

    TrafficSnapshotView snapshot;
    snapshot.date = "2026-01-01";
    snapshot.day_up = 10;
    snapshot.day_down = 10;

    const auto result = auto_qb::speed_policy::evaluate_speed_curve(
        config, snapshot, snapshot.date, nullptr, false);
    CHECK(result.upload_target_kib.has_value());
    CHECK_EQ(*result.upload_target_kib, 1024);
    CHECK(!result.dry_run);
}

// ---------- Batch 1 (A1/A2/A3): shared-record snapshot invariants ----------

auto_qb::contracts::Torrent make_store_torrent(const std::string& id, const std::string& name) {
    auto_qb::contracts::Torrent t;
    t.id = id;
    t.hash_v1 = id;
    t.name = name;
    t.category = "cat-" + id;
    t.state = "uploading";
    t.tags = {"base-" + id};
    t.size = 1024;
    t.present_fields = {"name", "state", "tags"};
    return t;
}

bool same_record(const auto_qb::contracts::Torrent& a, const auto_qb::contracts::Torrent& b) {
    return a.id == b.id && a.name == b.name && a.hash_v1 == b.hash_v1 && a.hash_v2 == b.hash_v2 &&
           a.save_path == b.save_path && a.content_path == b.content_path && a.root_path == b.root_path &&
           a.category == b.category && a.comment == b.comment && a.created_by == b.created_by &&
           a.tags == b.tags && a.state == b.state && a.tracker == b.tracker && a.size == b.size &&
           a.total_size == b.total_size && a.total_wasted == b.total_wasted && a.amount_left == b.amount_left &&
           a.downloaded == b.downloaded && a.uploaded == b.uploaded && a.download_speed == b.download_speed &&
           a.dl_limit == b.dl_limit && a.up_limit == b.up_limit && a.added_on == b.added_on &&
           a.completion_on == b.completion_on && a.seeding_time == b.seeding_time && a.eta == b.eta &&
           a.progress == b.progress && a.ratio == b.ratio && a.ratio_limit == b.ratio_limit &&
           a.seeding_time_limit == b.seeding_time_limit && a.availability == b.availability &&
           a.priority == b.priority && a.num_seeds == b.num_seeds && a.num_complete == b.num_complete &&
           a.connections_count == b.connections_count && a.connections_limit == b.connections_limit &&
           a.pieces_have == b.pieces_have && a.pieces_num == b.pieces_num && a.piece_size == b.piece_size &&
           a.trackers_count == b.trackers_count && a.auto_tmm == b.auto_tmm && a.seq_dl == b.seq_dl &&
           a.super_seeding == b.super_seeding && a.force_start == b.force_start && a.is_private == b.is_private &&
           a.has_metadata == b.has_metadata && a.has_tracker_error == b.has_tracker_error &&
           a.has_tracker_warning == b.has_tracker_warning &&
           a.upload_speed == b.upload_speed && a.num_leechs == b.num_leechs &&
           a.num_incomplete == b.num_incomplete && a.last_activity == b.last_activity &&
           a.time_active == b.time_active && a.seen_complete == b.seen_complete &&
           a.download_path == b.download_path && a.creation_date == b.creation_date &&
           a.f_l_piece_prio == b.f_l_piece_prio && a.max_ratio == b.max_ratio &&
           a.max_seeding_time == b.max_seeding_time &&
           a.max_inactive_seeding_time == b.max_inactive_seeding_time &&
           a.inactive_seeding_time_limit == b.inactive_seeding_time_limit &&
           a.share_limit_action == b.share_limit_action &&
           a.share_limits_mode == b.share_limits_mode &&
           a.reannounce == b.reannounce && a.reannounce_in == b.reannounce_in &&
           a.has_other_announce_error == b.has_other_announce_error &&
           a.popularity == b.popularity && a.downloaded_session == b.downloaded_session &&
           a.uploaded_session == b.uploaded_session && a.present_fields == b.present_fields;
}

// Every field carries a non-default sentinel value distinct from its default,
// so a field missed by clone() shows up as a default value in same_record.
auto_qb::contracts::Torrent make_sentinel_torrent() {
    auto_qb::contracts::Torrent t;
    t.id = "sentinel-id";
    t.name = "sentinel-name";
    t.hash_v1 = "sentinel-hash-v1";
    t.hash_v2 = "sentinel-hash-v2";
    t.save_path = "sentinel-save-path";
    t.content_path = "sentinel-content-path";
    t.root_path = "sentinel-root-path";
    t.category = "sentinel-category";
    t.comment = "sentinel-comment";
    t.created_by = "sentinel-created-by";
    t.tags = {"sentinel-tag-1", "sentinel-tag-2"};
    t.state = "sentinel-state";
    t.tracker = "sentinel-tracker";
    t.size = 101;
    t.total_size = 102;
    t.total_wasted = 103;
    t.amount_left = 104;
    t.downloaded = 105;
    t.uploaded = 106;
    t.download_speed = 107;
    t.dl_limit = 108;
    t.up_limit = 109;
    t.added_on = 110;
    t.completion_on = 111;
    t.seeding_time = 112;
    t.eta = 113;
    t.progress = 0.25;
    t.ratio = 1.5;
    t.ratio_limit = 2.5;
    t.seeding_time_limit = 114;
    t.availability = 3.5;
    t.priority = 7;
    t.num_seeds = 11;
    t.num_complete = 12;
    t.connections_count = 13;
    t.connections_limit = 14;
    t.pieces_have = 15;
    t.pieces_num = 16;
    t.piece_size = 17;
    t.trackers_count = 18;
    t.auto_tmm = true;
    t.seq_dl = true;
    t.super_seeding = true;
    t.force_start = true;
    t.is_private = true;
    t.has_metadata = true;
    t.has_tracker_error = true;
    t.has_tracker_warning = true;
    t.upload_speed = 107;
    t.num_leechs = 19;
    t.num_incomplete = 20;
    t.last_activity = 201;
    t.time_active = 202;
    t.seen_complete = 203;
    t.download_path = "sentinel-download-path";
    t.creation_date = 204;
    t.f_l_piece_prio = true;
    t.max_ratio = 3.5;
    t.max_seeding_time = 205;
    t.max_inactive_seeding_time = 206;
    t.inactive_seeding_time_limit = 211;
    t.share_limit_action = "Stop";
    t.share_limits_mode = "MatchAny";
    t.reannounce = 207;
    t.reannounce_in = 208;
    t.has_other_announce_error = true;
    t.popularity = 4.5;
    t.downloaded_session = 209;
    t.uploaded_session = 210;
    t.present_fields = {"name", "state"};
    return t;
}

void test_torrent_clone_copies_every_field() {
    using auto_qb::contracts::Torrent;
    const Torrent original = make_sentinel_torrent();
    const Torrent fallback;
    // Field-count guard: adding or removing a Torrent data member breaks this
    // structured binding at compile time, so the sentinel checks below cannot
    // silently fall behind the struct.
    const auto& [id, name, hash_v1, hash_v2, save_path, content_path, root_path, category, comment, created_by,
                 tags, state, tracker, size, total_size, total_wasted, amount_left, downloaded, uploaded,
                 download_speed, dl_limit, up_limit, added_on, completion_on, seeding_time, eta, progress,
                 ratio, ratio_limit, seeding_time_limit, availability, priority, num_seeds, num_complete,
                 connections_count, connections_limit, pieces_have, pieces_num, piece_size, trackers_count,
                 auto_tmm, seq_dl, super_seeding, force_start, is_private, has_metadata, has_tracker_error,
                 has_tracker_warning, upload_speed, num_leechs, num_incomplete, last_activity, time_active,
                 seen_complete, download_path, creation_date, f_l_piece_prio, max_ratio, max_seeding_time,
                 max_inactive_seeding_time, reannounce, reannounce_in, has_other_announce_error, popularity,
                 downloaded_session, uploaded_session, inactive_seeding_time_limit, share_limit_action,
                 share_limits_mode, present_fields] = original;
    CHECK(id != fallback.id);
    CHECK(name != fallback.name);
    CHECK(hash_v1 != fallback.hash_v1);
    CHECK(hash_v2 != fallback.hash_v2);
    CHECK(save_path != fallback.save_path);
    CHECK(content_path != fallback.content_path);
    CHECK(root_path != fallback.root_path);
    CHECK(category != fallback.category);
    CHECK(comment != fallback.comment);
    CHECK(created_by != fallback.created_by);
    CHECK(tags != fallback.tags);
    CHECK(state != fallback.state);
    CHECK(tracker != fallback.tracker);
    CHECK(size != fallback.size);
    CHECK(total_size != fallback.total_size);
    CHECK(total_wasted != fallback.total_wasted);
    CHECK(amount_left != fallback.amount_left);
    CHECK(downloaded != fallback.downloaded);
    CHECK(uploaded != fallback.uploaded);
    CHECK(download_speed != fallback.download_speed);
    CHECK(dl_limit != fallback.dl_limit);
    CHECK(up_limit != fallback.up_limit);
    CHECK(added_on != fallback.added_on);
    CHECK(completion_on != fallback.completion_on);
    CHECK(seeding_time != fallback.seeding_time);
    CHECK(eta != fallback.eta);
    CHECK(progress != fallback.progress);
    CHECK(ratio != fallback.ratio);
    CHECK(ratio_limit != fallback.ratio_limit);
    CHECK(seeding_time_limit != fallback.seeding_time_limit);
    CHECK(availability != fallback.availability);
    CHECK(priority != fallback.priority);
    CHECK(num_seeds != fallback.num_seeds);
    CHECK(num_complete != fallback.num_complete);
    CHECK(connections_count != fallback.connections_count);
    CHECK(connections_limit != fallback.connections_limit);
    CHECK(pieces_have != fallback.pieces_have);
    CHECK(pieces_num != fallback.pieces_num);
    CHECK(piece_size != fallback.piece_size);
    CHECK(trackers_count != fallback.trackers_count);
    CHECK(auto_tmm != fallback.auto_tmm);
    CHECK(seq_dl != fallback.seq_dl);
    CHECK(super_seeding != fallback.super_seeding);
    CHECK(force_start != fallback.force_start);
    CHECK(is_private != fallback.is_private);
    CHECK(has_metadata != fallback.has_metadata);
    CHECK(has_tracker_error != fallback.has_tracker_error);
    CHECK(has_tracker_warning != fallback.has_tracker_warning);
    CHECK(upload_speed != fallback.upload_speed);
    CHECK(num_leechs != fallback.num_leechs);
    CHECK(num_incomplete != fallback.num_incomplete);
    CHECK(last_activity != fallback.last_activity);
    CHECK(time_active != fallback.time_active);
    CHECK(seen_complete != fallback.seen_complete);
    CHECK(download_path != fallback.download_path);
    CHECK(creation_date != fallback.creation_date);
    CHECK(f_l_piece_prio != fallback.f_l_piece_prio);
    CHECK(max_ratio != fallback.max_ratio);
    CHECK(max_seeding_time != fallback.max_seeding_time);
    CHECK(max_inactive_seeding_time != fallback.max_inactive_seeding_time);
    CHECK(reannounce != fallback.reannounce);
    CHECK(reannounce_in != fallback.reannounce_in);
    CHECK(has_other_announce_error != fallback.has_other_announce_error);
    CHECK(popularity != fallback.popularity);
    CHECK(downloaded_session != fallback.downloaded_session);
    CHECK(uploaded_session != fallback.uploaded_session);
    CHECK(inactive_seeding_time_limit != fallback.inactive_seeding_time_limit);
    CHECK(share_limit_action != fallback.share_limit_action);
    CHECK(share_limits_mode != fallback.share_limits_mode);
    CHECK(present_fields != fallback.present_fields);

    Torrent copy = original.clone();
    CHECK(same_record(original, copy));
    CHECK_EQ(copy.name, std::string("sentinel-name"));
    CHECK_EQ(copy.progress, 0.25);
    CHECK_EQ(copy.seeding_time_limit, std::int64_t{114});
    CHECK(copy.has_tracker_warning);
    CHECK(copy.tags == original.tags);
    CHECK(copy.present_fields == original.present_fields);
    // The clone owns its containers: mutating it leaves the source untouched.
    copy.tags.insert("mutated");
    copy.present_fields.insert("mutated");
    CHECK(!original.tags.contains("mutated"));
    CHECK(!original.present_fields.contains("mutated"));
}

void test_store_noop_writes_do_not_publish() {
    using auto_qb::contracts::SyncResult;
    auto_qb::torrent_store::TorrentStore store;
    SyncResult full;
    full.full_update = true;
    full.torrents["a"] = make_store_torrent("a", "orig-a");
    full.torrents["b"] = make_store_torrent("b", "orig-b");
    full.categories["cat-a"] = "/srv/a";
    full.tags = {"base-a", "base-b", "orphan-tag"};
    store.apply_sync(full);

    const auto before = store.snapshot();
    const auto ref_a = before->find("a");
    const auto ref_b = before->find("b");

    // add_tags: the tag already sits on the only matched record.
    store.apply_add_tags({"a"}, {"base-a"});
    CHECK(store.snapshot() == before);
    // remove_tags: tag absent from the matched record.
    store.apply_remove_tags({"a"}, {"never-there"});
    CHECK(store.snapshot() == before);
    // set_category: same category.
    store.apply_set_category({"a"}, "cat-a");
    CHECK(store.snapshot() == before);
    // set_download_limit: same (default zero) limit.
    store.apply_set_download_limit({"a"}, 0);
    CHECK(store.snapshot() == before);
    // Unknown ids never clone or publish.
    store.apply_add_tags({"missing"}, {"x"});
    store.apply_remove_tags({"missing"}, {"base-a"});
    store.apply_set_category({"missing"}, "elsewhere");
    store.apply_set_download_limit({"missing"}, 4096);
    store.apply_remove({"missing"});
    CHECK(store.snapshot() == before);
    // delete_tags: no record carries the tag; only the projection drops it.
    store.apply_delete_tags({"orphan-tag"});
    CHECK(store.snapshot() == before);
    CHECK(!store.all_tags().contains("orphan-tag"));
    CHECK(store.all_tags().contains("base-a"));
    // delete_tags: blank-only input is an early return.
    store.apply_delete_tags({"", ""});
    CHECK(store.snapshot() == before);
    // An incremental sync with an empty delta publishes nothing.
    SyncResult empty_delta;
    empty_delta.full_update = false;
    store.apply_sync(empty_delta);
    CHECK(store.snapshot() == before);
    // No record handle changed through any of the no-op writes.
    CHECK(store.snapshot()->find("a") == ref_a);
    CHECK(store.snapshot()->find("b") == ref_b);
    CHECK(store.snapshot()->at("a") == ref_a);
}

// r2-F15: direct store-level coverage for apply_set_upload_limit, mirroring
// apply_set_download_limit (multi-id, negative clamp, unknown id, snapshot identity).
void test_store_apply_set_upload_limit() {
    using auto_qb::contracts::SyncResult;
    auto_qb::torrent_store::TorrentStore store;
    SyncResult full;
    full.full_update = true;
    for (const std::string id : {"a", "b", "c"}) {
        full.torrents[id] = make_store_torrent(id, "orig-" + id);
    }
    store.apply_sync(full);

    const auto before = store.snapshot();
    store.apply_set_upload_limit({"a", "c"}, 2048);
    const auto after_multi = store.snapshot();
    CHECK(after_multi.get() != before.get());
    CHECK(after_multi->find("a") != before->find("a"));
    CHECK(after_multi->find("b") == before->find("b"));
    CHECK(after_multi->find("c") != before->find("c"));
    CHECK_EQ(after_multi->at("a")->up_limit, std::int64_t{2048});
    CHECK_EQ(after_multi->at("b")->up_limit, std::int64_t{0});
    CHECK_EQ(after_multi->at("c")->up_limit, std::int64_t{2048});

    store.apply_set_upload_limit({"a"}, -7);
    const auto after_negative = store.snapshot();
    CHECK(after_negative.get() != after_multi.get());
    CHECK_EQ(after_negative->at("a")->up_limit, std::int64_t{0});
    CHECK(after_negative->find("b") == before->find("b"));

    store.apply_set_upload_limit({"unknown"}, 4096);
    CHECK(store.snapshot() == after_negative);
    store.apply_set_upload_limit({"a"}, 0);
    CHECK(store.snapshot() == after_negative);
    store.apply_set_upload_limit({"c"}, 2048);
    CHECK(store.snapshot() == after_negative);
}

void test_store_snapshot_copy_on_write_invariants() {
    using auto_qb::contracts::SyncResult;
    auto_qb::torrent_store::TorrentStore store;
    SyncResult full;
    full.full_update = true;
    for (const std::string id : {"a", "b", "c"}) {
        full.torrents[id] = make_store_torrent(id, "orig-" + id);
    }
    store.apply_sync(full);

    const auto base = store.snapshot();
    CHECK_EQ(base->size(), static_cast<std::size_t>(3));
    const auto frozen_a = base->at("a")->clone();
    const auto frozen_b = base->at("b")->clone();
    const auto frozen_c = base->at("c")->clone();
    const auto ref_a = base->find("a");
    const auto ref_b = base->find("b");
    const auto ref_c = base->find("c");
    auto check_base_untouched = [&]() {
        CHECK_EQ(base->size(), static_cast<std::size_t>(3));
        CHECK(base->find("a") == ref_a);
        CHECK(base->find("b") == ref_b);
        CHECK(base->find("c") == ref_c);
        CHECK(same_record(*base->at("a"), frozen_a));
        CHECK(same_record(*base->at("b"), frozen_b));
        CHECK(same_record(*base->at("c"), frozen_c));
    };

    // 1. Incremental sync merges a partial patch into a single record.
    {
        SyncResult patch;
        patch.full_update = false;
        auto_qb::contracts::Torrent p;
        p.id = "a";
        p.name = "renamed-a";
        p.present_fields = {"name"};
        patch.torrents["a"] = std::move(p);
        store.apply_sync(patch);

        check_base_untouched();
        const auto next = store.snapshot();
        CHECK(next.get() != base.get());
        CHECK(next->find("b") == ref_b);
        CHECK(next->find("c") == ref_c);
        CHECK(next->find("a") != ref_a);
        CHECK_EQ(next->find("a")->name, std::string("renamed-a"));
        CHECK_EQ(next->find("a")->size, std::int64_t{1024});
        CHECK(next->find("a")->tags.contains("base-a"));
        CHECK_EQ(next->find("b")->name, std::string("orig-b"));
    }

    // 2. apply_add_tags clones only the touched record.
    {
        const auto before = store.snapshot();
        store.apply_add_tags({"b"}, {"fresh-tag"});
        const auto next = store.snapshot();
        CHECK(next.get() != before.get());
        CHECK(next->find("a") == before->find("a"));
        CHECK(next->find("c") == before->find("c"));
        CHECK(next->find("b") != before->find("b"));
        CHECK(next->find("b")->tags.contains("fresh-tag"));
        CHECK(next->find("b")->tags.contains("base-b"));
        CHECK_EQ(next->find("b")->name, std::string("orig-b"));
        check_base_untouched();
    }

    // 3. apply_remove_tags likewise.
    {
        const auto before = store.snapshot();
        store.apply_remove_tags({"b"}, {"fresh-tag"});
        const auto next = store.snapshot();
        CHECK(next.get() != before.get());
        CHECK(next->find("a") == before->find("a"));
        CHECK(next->find("c") == before->find("c"));
        CHECK(next->find("b") != before->find("b"));
        CHECK(!next->find("b")->tags.contains("fresh-tag"));
        CHECK(next->find("b")->tags.contains("base-b"));
        check_base_untouched();
    }

    // 4. apply_set_category.
    {
        const auto before = store.snapshot();
        store.apply_set_category({"c"}, "newcat");
        const auto next = store.snapshot();
        CHECK(next.get() != before.get());
        CHECK(next->find("a") == before->find("a"));
        CHECK(next->find("b") == before->find("b"));
        CHECK(next->find("c") != before->find("c"));
        CHECK_EQ(next->find("c")->category, std::string("newcat"));
        CHECK_EQ(next->find("c")->name, std::string("orig-c"));
        check_base_untouched();
    }

    // 5. apply_set_download_limit.
    {
        const auto before = store.snapshot();
        store.apply_set_download_limit({"a"}, 123456);
        const auto next = store.snapshot();
        CHECK(next.get() != before.get());
        CHECK(next->find("b") == before->find("b"));
        CHECK(next->find("c") == before->find("c"));
        CHECK(next->find("a") != before->find("a"));
        CHECK_EQ(next->find("a")->dl_limit, std::int64_t{123456});
        check_base_untouched();
    }

    // 6. apply_add_category only touches the category definition set.
    {
        const auto before = store.snapshot();
        store.apply_add_category("brand-new");
        CHECK(store.snapshot() == before);
        check_base_untouched();
    }

    // 7. apply_delete_tags clones every record that still carries the tag.
    {
        const auto before = store.snapshot();
        store.apply_delete_tags({"base-a"});
        const auto next = store.snapshot();
        CHECK(next.get() != before.get());
        CHECK(next->find("b") == before->find("b"));
        CHECK(next->find("c") == before->find("c"));
        CHECK(next->find("a") != before->find("a"));
        CHECK(!next->find("a")->tags.contains("base-a"));
        CHECK(!store.all_tags().contains("base-a"));
        check_base_untouched();
    }

    // 8. apply_remove drops the row and keeps the other handles.
    {
        const auto before = store.snapshot();
        store.apply_remove({"c"});
        const auto next = store.snapshot();
        CHECK(next.get() != before.get());
        CHECK_EQ(next->size(), static_cast<std::size_t>(2));
        CHECK(next->find("c") == nullptr);
        CHECK(next->find("a") == before->find("a"));
        CHECK(next->find("b") == before->find("b"));
        check_base_untouched();
    }

    // 9. Incremental sync for a brand-new seed appends a row (other handles kept)
    //    and the stored record never keeps the patch key set (A1).
    {
        const auto before = store.snapshot();
        SyncResult added;
        added.full_update = false;
        added.torrents["d"] = make_store_torrent("d", "fresh-d");
        store.apply_sync(added);
        const auto next = store.snapshot();
        CHECK(next.get() != before.get());
        CHECK_EQ(next->size(), static_cast<std::size_t>(3));
        CHECK(next->find("a") == before->find("a"));
        CHECK(next->find("b") == before->find("b"));
        CHECK(next->find("d") != nullptr);
        CHECK_EQ(next->find("d")->name, std::string("fresh-d"));
        CHECK(next->find("d")->present_fields.empty());
        for (const auto& t : *next) CHECK(t.present_fields.empty());
        check_base_untouched();
    }

    // 10. A full sync rebuilds the snapshot from scratch.
    {
        SyncResult refreshed;
        refreshed.full_update = true;
        refreshed.torrents["a"] = make_store_torrent("a", "full-a");
        refreshed.torrents["d"] = make_store_torrent("d", "full-d");
        store.apply_sync(refreshed);
        const auto next = store.snapshot();
        CHECK_EQ(next->size(), static_cast<std::size_t>(2));
        CHECK(next->find("b") == nullptr);
        CHECK_EQ(next->find("a")->name, std::string("full-a"));
        CHECK_EQ(next->find("d")->name, std::string("full-d"));
        for (const auto& t : *next) CHECK(t.present_fields.empty());
        check_base_untouched();
    }
}

void test_store_ingest_clears_present_fields_and_keeps_merge() {
    using auto_qb::contracts::SyncResult;
    auto_qb::torrent_store::TorrentStore store;

    // Full sync ingest: the key set is cleared before the shared record is built.
    SyncResult full;
    full.full_update = true;
    full.torrents["h1"] = make_store_torrent("h1", "full-name");
    store.apply_sync(full);
    const auto first = store.find("h1");
    CHECK(first != nullptr);
    CHECK(first->present_fields.empty());
    CHECK_EQ(first->name, std::string("full-name"));
    CHECK(first->tags.contains("base-h1"));
    CHECK_EQ(first->size, std::int64_t{1024});

    // Incremental new-seed path: a patch that still carried a key set is stored clean.
    SyncResult added;
    added.full_update = false;
    added.torrents["h2"] = make_store_torrent("h2", "fresh-name");
    store.apply_sync(added);
    const auto added_ref = store.find("h2");
    CHECK(added_ref != nullptr);
    CHECK(added_ref->present_fields.empty());
    CHECK_EQ(added_ref->name, std::string("fresh-name"));

    // A later partial patch merges into the baseline instead of replacing it.
    SyncResult partial;
    partial.full_update = false;
    auto_qb::contracts::Torrent p;
    p.id = "h1";
    p.state = "pausedUP";
    p.present_fields = {"state"};
    partial.torrents["h1"] = std::move(p);
    store.apply_sync(partial);
    const auto merged = store.find("h1");
    CHECK(merged != nullptr);
    CHECK(merged->present_fields.empty());
    CHECK_EQ(merged->state, std::string("pausedUP"));
    CHECK_EQ(merged->name, std::string("full-name"));
    CHECK(merged->tags.contains("base-h1"));
    CHECK_EQ(merged->size, std::int64_t{1024});

    // An incremental payload with an empty present_fields set is a complete
    // record (historical convention): it replaces the stored row wholesale
    // instead of merging, and untouched rows keep their shared handle.
    const auto before_replace = store.snapshot();
    SyncResult replace;
    replace.full_update = false;
    auto_qb::contracts::Torrent complete;
    complete.id = "h1";
    complete.name = "replaced-name";
    complete.state = "downloading";
    complete.size = 2048;
    complete.tags = {"only-new"};
    replace.torrents["h1"] = std::move(complete);
    store.apply_sync(replace);
    const auto replaced_snapshot = store.snapshot();
    CHECK(replaced_snapshot.get() != before_replace.get());
    CHECK(replaced_snapshot->find("h2") == before_replace->find("h2"));
    const auto replaced = replaced_snapshot->find("h1");
    CHECK(replaced != nullptr);
    CHECK(replaced != before_replace->find("h1"));
    CHECK(replaced->present_fields.empty());
    CHECK_EQ(replaced->name, std::string("replaced-name"));
    CHECK_EQ(replaced->state, std::string("downloading"));
    CHECK_EQ(replaced->size, std::int64_t{2048});
    CHECK(replaced->tags.contains("only-new"));
    // Baseline-only fields from the earlier merges are gone, proving replace
    // rather than merge (a merge would have kept hash_v1/category/base-h1).
    CHECK(!replaced->tags.contains("base-h1"));
    CHECK(replaced->hash_v1.empty());
    CHECK(replaced->category.empty());
    CHECK_EQ(before_replace->find("h1")->name, std::string("full-name"));
    CHECK_EQ(before_replace->find("h1")->size, std::int64_t{1024});
}

// issue 1038 P1: 新增 qB sync 字段走增量合并；patch 未携带的字段保留基线。
void test_store_merges_new_sync_fields() {
    using auto_qb::contracts::SyncResult;
    auto_qb::torrent_store::TorrentStore store;

    SyncResult full;
    full.full_update = true;
    full.torrents["h1"] = make_store_torrent("h1", "base-name");
    store.apply_sync(full);
    CHECK(store.find("h1") != nullptr);

    SyncResult partial;
    partial.full_update = false;
    Torrent patch;
    patch.id = "h1";
    patch.upload_speed = 4321;
    patch.num_leechs = 11;
    patch.num_incomplete = 12;
    patch.last_activity = 1700000101;
    patch.time_active = 3601;
    patch.seen_complete = 1700000102;
    patch.download_path = "/data/dl";
    patch.creation_date = 1700000001;
    patch.f_l_piece_prio = true;
    patch.max_ratio = 1.5;
    patch.max_seeding_time = 120;
    patch.max_inactive_seeding_time = 60;
    patch.reannounce = 5;
    patch.reannounce_in = 180;
    patch.has_other_announce_error = true;
    patch.popularity = 2.5;
    patch.downloaded_session = 900;
    patch.uploaded_session = 800;
    patch.present_fields = {"upspeed", "num_leechs", "num_incomplete", "last_activity",
                            "time_active", "seen_complete", "download_path", "creation_date",
                            "f_l_piece_prio", "max_ratio", "max_seeding_time",
                            "max_inactive_seeding_time", "reannounce", "reannounce_in",
                            "has_other_announce_error", "popularity", "downloaded_session",
                            "uploaded_session"};
    partial.torrents["h1"] = std::move(patch);
    store.apply_sync(partial);

    const auto merged = store.find("h1");
    CHECK(merged != nullptr);
    CHECK(merged->present_fields.empty());
    CHECK_EQ(merged->upload_speed, std::int64_t{4321});
    CHECK_EQ(merged->num_leechs, 11);
    CHECK_EQ(merged->num_incomplete, 12);
    CHECK_EQ(merged->last_activity, std::int64_t{1700000101});
    CHECK_EQ(merged->time_active, std::int64_t{3601});
    CHECK_EQ(merged->seen_complete, std::int64_t{1700000102});
    CHECK_EQ(merged->download_path, std::string("/data/dl"));
    CHECK_EQ(merged->creation_date, std::int64_t{1700000001});
    CHECK(merged->f_l_piece_prio);
    CHECK_EQ(merged->max_ratio, 1.5);
    CHECK_EQ(merged->max_seeding_time, std::int64_t{120});
    CHECK_EQ(merged->max_inactive_seeding_time, std::int64_t{60});
    CHECK_EQ(merged->reannounce, std::int64_t{5});
    CHECK_EQ(merged->reannounce_in, std::int64_t{180});
    CHECK(merged->has_other_announce_error);
    CHECK_EQ(merged->popularity, 2.5);
    CHECK_EQ(merged->downloaded_session, std::int64_t{900});
    CHECK_EQ(merged->uploaded_session, std::int64_t{800});
}

void test_store_snapshot_cross_thread_read_during_write() {
    using auto_qb::contracts::SyncResult;
    auto_qb::torrent_store::TorrentStore store;
    SyncResult full;
    full.full_update = true;
    for (int i = 0; i < 100; ++i) {
        const std::string id = "k" + std::to_string(i);
        full.torrents[id] = make_store_torrent(id, "orig-" + id);
    }
    store.apply_sync(full);

    const auto base = store.snapshot();
    std::atomic<bool> stop{false};
    std::atomic<int> reads{0};
    std::atomic<bool> dirty{false};
    std::thread reader([&] {
        while (!stop.load(std::memory_order_relaxed)) {
            std::string previous;
            std::size_t count = 0;
            for (const auto& t : *base) {
                // The published snapshot is immutable and id-sorted.
                if (!previous.empty() && !(previous < t.id)) dirty.store(true);
                previous = t.id;
                if (t.name != "orig-" + t.id || !t.tags.contains("base-" + t.id)) dirty.store(true);
                ++count;
            }
            if (count != base->size()) dirty.store(true);

            // The currently published snapshot must be self-consistent too:
            // id-sorted, complete, valid field values, and find()/at() agree
            // with iteration.
            const auto live = store.snapshot();
            if (!live || live->size() != 100) {
                dirty.store(true);
            } else {
                std::string last;
                std::size_t seen = 0;
                std::string first_id;
                for (auto it = live->begin(); it != live->end(); ++it) {
                    const auto_qb::contracts::Torrent& t = *it;
                    if (!last.empty() && !(last < t.id)) dirty.store(true);
                    last = t.id;
                    if (t.name != "orig-" + t.id && t.name.rfind("changed-", 0) != 0) dirty.store(true);
                    if (!t.tags.contains("base-" + t.id)) dirty.store(true);
                    if (seen == 0) first_id = t.id;
                    const auto found = live->find(t.id);
                    if (!found || found != it.ref()) dirty.store(true);
                    ++seen;
                }
                if (seen != live->size()) dirty.store(true);
                if (first_id.empty()) {
                    dirty.store(true);
                } else {
                    const auto via_at = live->at(first_id);
                    if (!via_at || via_at->id != first_id) dirty.store(true);
                }
            }
            reads.fetch_add(1, std::memory_order_relaxed);
        }
    });

    // Start handshake: do not write until the reader has completed one full round. Without
    // it, a heavily loaded machine can leave the new thread unscheduled until all 300 write
    // rounds are over, and the final "reads > 0" assertion would then fail on thread timing
    // rather than on the store. The wait is bounded; a timeout is reported, never skipped.
    const auto start_deadline = std::chrono::steady_clock::now() + std::chrono::seconds(30);
    while (reads.load(std::memory_order_relaxed) < 1 && std::chrono::steady_clock::now() < start_deadline) {
        std::this_thread::yield();
    }
    if (reads.load(std::memory_order_relaxed) == 0) {
        std::cerr << "[invariants] cross-thread reader got no CPU within 30s before the write loop\n";
    }
    CHECK(reads.load(std::memory_order_relaxed) > 0);

    for (int round = 0; round < 300; ++round) {
        const std::string id = "k" + std::to_string(round % 100);
        SyncResult patch;
        patch.full_update = false;
        auto_qb::contracts::Torrent p;
        p.id = id;
        p.name = "changed-" + std::to_string(round);
        p.present_fields = {"name"};
        patch.torrents[id] = std::move(p);
        store.apply_sync(patch);
        store.apply_add_tags({id}, {"tag-" + std::to_string(round)});
    }
    stop.store(true);
    reader.join();

    CHECK(!dirty.load());
    CHECK(reads.load() > 0);
    CHECK_EQ(base->size(), static_cast<std::size_t>(100));
    CHECK_EQ(base->at("k0")->name, std::string("orig-k0"));
    CHECK_EQ(store.snapshot()->at("k99")->name, std::string("changed-299"));
}

}  // namespace

void test_store_apply_remove_categories_clears_records_and_paths() {
    using auto_qb::contracts::SyncResult;
    auto_qb::torrent_store::TorrentStore store;
    SyncResult full;
    full.full_update = true;
    for (const std::string id : {"a", "b", "c"}) {
        full.torrents[id] = make_store_torrent(id, "orig-" + id);
    }
    store.apply_sync(full);
    store.apply_set_category({"a", "b"}, "catA");
    store.apply_set_category({"c"}, "catB");
    store.apply_set_category_path("catA", "/data/catA");
    store.apply_set_category_path("catB", "/data/catB");

    const auto before = store.snapshot();
    const auto ref_c = before->find("c");
    store.apply_remove_categories({"catA"});
    const auto next = store.snapshot();

    CHECK(next.get() != before.get());
    CHECK(store.all_categories().count("catA") == 0U);
    CHECK(store.all_categories().count("catB") == 1U);
    CHECK(store.category_paths().count("catA") == 0U);
    CHECK_EQ(store.category_paths().at("catB"), std::string("/data/catB"));
    CHECK(next->find("a") != before->find("a"));
    CHECK(next->find("b") != before->find("b"));
    CHECK(next->find("c") == ref_c);
    CHECK_EQ(next->find("a")->category, std::string());
    CHECK_EQ(next->find("b")->category, std::string());
    CHECK_EQ(next->find("c")->category, std::string("catB"));
    CHECK_EQ(before->find("a")->category, std::string("catA"));
    CHECK_EQ(before->find("b")->category, std::string("catA"));
}

int main() {
    test_conservative_defaults();
    test_state_write_idempotence_and_corrupt_load_preserves_files();
    test_unsafe_shard_path_does_not_escape_state_dir();
    test_state_load_rejects_invalid_legacy_and_shard_contracts();
    test_write_actions_skip_empty_inputs_before_network_or_store();
    test_runtime_exception_and_state_save_failure_keep_tick_semantics();
    test_speed_merge_uses_strictest_positive_limit();
    test_torrent_clone_copies_every_field();
    test_store_noop_writes_do_not_publish();
    test_store_apply_set_upload_limit();
    test_store_snapshot_copy_on_write_invariants();
    test_store_apply_remove_categories_clears_records_and_paths();
    test_store_ingest_clears_present_fields_and_keeps_merge();
    test_store_merges_new_sync_fields();
    test_store_snapshot_cross_thread_read_during_write();
    return auto_qb::test::finish("invariants");
}
