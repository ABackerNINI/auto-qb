#include "test_framework.hpp"

#include <filesystem>
#include <fstream>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>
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
    const auto base =
        std::filesystem::temp_directory_path() / "auto_qb_invariant_state";
    std::error_code ec;
    std::filesystem::remove_all(base, ec);
    std::filesystem::create_directories(base);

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

    std::filesystem::remove_all(base, ec);
}

void test_unsafe_shard_path_does_not_escape_state_dir() {
    const auto base =
        std::filesystem::temp_directory_path() / "auto_qb_invariant_path";
    std::error_code ec;
    std::filesystem::remove_all(base, ec);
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

    std::filesystem::remove_all(base, ec);
}

void test_runtime_exception_and_state_save_failure_keep_tick_semantics() {
    const auto base =
        std::filesystem::temp_directory_path() / "auto_qb_invariant_runtime";
    std::error_code ec;
    std::filesystem::remove_all(base, ec);
    std::filesystem::create_directories(base);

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

    std::filesystem::remove_all(base, ec);
}

void test_state_load_rejects_invalid_legacy_and_shard_contracts() {
    const auto root =
        std::filesystem::temp_directory_path() / "auto_qb_invariant_state_contracts";
    std::error_code ec;
    std::filesystem::remove_all(root, ec);
    std::filesystem::create_directories(root);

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

    std::filesystem::remove_all(root, ec);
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

}  // namespace

int main() {
    test_conservative_defaults();
    test_state_write_idempotence_and_corrupt_load_preserves_files();
    test_unsafe_shard_path_does_not_escape_state_dir();
    test_state_load_rejects_invalid_legacy_and_shard_contracts();
    test_write_actions_skip_empty_inputs_before_network_or_store();
    test_runtime_exception_and_state_save_failure_keep_tick_semantics();
    test_speed_merge_uses_strictest_positive_limit();
    return auto_qb::test::finish("invariants");
}
