#include "test_framework.hpp"

#include <filesystem>
#include <fstream>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "app.hpp"
#include "auto_qb/config_runtime/config.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/fuse/module.hpp"
#include "auto_qb/state_ledger/state.hpp"

namespace {

using auto_qb::contracts::DownloadFuseConfigView;
using auto_qb::contracts::GlobalSpeedWriteRequest;
using auto_qb::contracts::Snapshot;
using auto_qb::contracts::Torrent;
using auto_qb::contracts::TorrentId;
using auto_qb::contracts::TorrentReadModel;
using auto_qb::contracts::WriteActionsPort;
using auto_qb::contracts::WriteReceipt;
using auto_qb::fuse::FuseEntry;
using auto_qb::fuse::FuseModule;
using auto_qb::fuse::FuseResult;
using auto_qb::fuse::FuseState;
using auto_qb::fuse::FuseStateSlice;
using auto_qb::fuse::MemoryFuseStateSlice;
using auto_qb::fuse::kStatusArmed;
using auto_qb::fuse::kStatusReleased;
using auto_qb::fuse::kStatusTriggered;

struct FakeTorrents final : TorrentReadModel {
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

struct WriteCall {
    std::string action;
    std::vector<std::string> hashes;
    std::vector<std::string> tags;
    std::int64_t limit = 0;
    bool dry_run = false;
};

struct FakeWrites final : WriteActionsPort {
    std::vector<WriteCall> calls;
    std::set<std::string> fail_actions;
    bool fail_once = false;
    int fail_count = 0;

    WriteReceipt make(const std::string& action,
                      const std::vector<std::string>& hashes,
                      const std::vector<std::string>& tags,
                      std::int64_t limit,
                      bool dry_run) {
        calls.push_back({action, hashes, tags, limit, dry_run});
        const bool should_fail =
            fail_actions.contains(action) && (!fail_once || fail_count++ == 0);
        WriteReceipt receipt;
        receipt.action = action;
        if (should_fail) {
            receipt.status = "error";
            receipt.detail = "forced failure: " + action;
        } else {
            receipt.status = "ok";
            receipt.detail = dry_run ? "dry_run" : "ok";
        }
        return receipt;
    }

    WriteReceipt add_tags(const std::vector<TorrentId>& h,
                          const std::vector<std::string>& tags,
                          bool dry) override {
        return make("add_tags", h, tags, 0, dry);
    }
    WriteReceipt remove_tags(const std::vector<TorrentId>& h,
                             const std::vector<std::string>& tags,
                             bool dry) override {
        return make("remove_tags", h, tags, 0, dry);
    }
    WriteReceipt delete_tags(const std::vector<std::string>& tags, bool dry) override {
        return make("delete_tags", {}, tags, 0, dry);
    }
    WriteReceipt create_category(const std::string&, bool dry) override {
        return make("create_category", {}, {}, 0, dry);
    }
    WriteReceipt set_category(const std::vector<TorrentId>& h,
                              const std::string&,
                              bool dry) override {
        return make("set_category", h, {}, 0, dry);
    }
    WriteReceipt pause_torrents(const std::vector<TorrentId>& h, bool dry) override {
        return make("pause", h, {}, 0, dry);
    }
    WriteReceipt resume_torrents(const std::vector<TorrentId>& h, bool dry) override {
        return make("resume", h, {}, 0, dry);
    }
    WriteReceipt set_location(const std::vector<TorrentId>& h,
                              const std::string&,
                              bool dry) override {
        return make("set_location", h, {}, 0, dry);
    }
    WriteReceipt delete_torrents(const std::vector<TorrentId>& h, bool, bool dry) override {
        return make("delete_torrents", h, {}, 0, dry);
    }
    WriteReceipt set_download_limit(const std::vector<TorrentId>& h,
                                    int bytes,
                                    bool dry) override {
        return make("set_download_limit", h, {}, bytes, dry);
    }
    WriteReceipt set_global_speed_limits(const GlobalSpeedWriteRequest&, bool dry) override {
        return make("global_speed", {}, {}, 0, dry);
    }
};

struct CountingSlice final : FuseStateSlice {
    FuseState initial;
    FuseState saved;
    int get_calls = 0;
    int save_calls = 0;
    int fail_from = 0;
    std::string error = "forced state save failure";

    explicit CountingSlice(FuseState state = {}) : initial(std::move(state)) {}

    FuseState get() const override {
        ++const_cast<CountingSlice*>(this)->get_calls;
        return initial;
    }

    void set(const FuseState& value) override { saved = value; }

    bool save(const FuseState& value, std::string* out_error = nullptr) override {
        ++save_calls;
        if (fail_from > 0 && save_calls >= fail_from) {
            if (out_error) *out_error = error;
            return false;
        }
        saved = value;
        initial = value;
        return true;
    }
};

Torrent make_torrent(std::string hash,
                     double progress = 1.0,
                     std::int64_t amount_left = 0,
                     std::string state = "uploading",
                     std::int64_t speed = 0,
                     std::int64_t limit = 0,
                     std::set<std::string> tags = {}) {
    Torrent t;
    t.id = std::move(hash);
    t.progress = progress;
    t.amount_left = amount_left;
    t.state = std::move(state);
    t.download_speed = speed;
    t.dl_limit = limit;
    t.tags = std::move(tags);
    return t;
}

DownloadFuseConfigView fuse_config(bool enabled = true,
                                   std::int64_t limit = 13LL * 1024,
                                   int ticks = 3,
                                   std::string tag = "zFusePaused") {
    DownloadFuseConfigView config;
    config.enabled = enabled;
    config.download_limit_bytes_per_second = limit;
    config.confirm_ticks = ticks;
    config.fuse_tag = std::move(tag);
    return config;
}

struct Harness {
    std::shared_ptr<auto_qb::contracts::ConfigView> config;
    std::unique_ptr<FakeTorrents> torrents;
    std::unique_ptr<FakeWrites> writes;
    std::unique_ptr<CountingSlice> slice;
    std::unique_ptr<FuseModule> module;
    double now = 100.0;

    explicit Harness(DownloadFuseConfigView fuse = fuse_config()) {
        config = std::make_shared<auto_qb::contracts::ConfigView>();
        config->download_fuse = std::move(fuse);
        torrents = std::make_unique<FakeTorrents>();
        writes = std::make_unique<FakeWrites>();
        slice = std::make_unique<CountingSlice>();
        module = std::make_unique<FuseModule>(config, *torrents, *writes);
        module->set_clock([this] { return now; });
        module->set_state_slice(*slice);
        module->start();
    }

    FuseResult tick(double advance = 1.0, bool dry = false) {
        now += advance;
        return module->run(now, dry);
    }

    void put(Torrent torrent) {
        const TorrentId id = torrent.id;
        torrents->values[id] = std::make_shared<const Torrent>(std::move(torrent));
    }

    void remove(const std::string& hash) { torrents->values.erase(hash); }

    FuseEntry entry(const std::string& hash) const {
        return module->state().entries.at(hash);
    }

    std::vector<WriteCall> actions(const std::string& action) const {
        std::vector<WriteCall> out;
        for (const auto& call : writes->calls) {
            if (call.action == action) out.push_back(call);
        }
        return out;
    }
};

void test_state_parse_serialize_and_compatibility() {
    FuseState state;
    FuseEntry entry;
    entry.hash = "ABC";
    entry.status = kStatusTriggered;
    entry.reason = "下载完成但仍有流量(确认拍数达标)";
    entry.fence_bytes = 13312;
    entry.original_limit_bytes = 2048;
    entry.armed_at = 1766.25;
    entry.confirm_count = 3;
    entry.rearm_count = 2;
    entry.was_incomplete = true;
    entry.tagged = true;
    state.entries["abc"] = entry;

    const std::string json = auto_qb::fuse::serialize_fuse_state(state);
    CHECK(json.find("\"rearm\": 2") != std::string::npos);
    CHECK(json.find("\"fence\": 13312") != std::string::npos);
    CHECK(json.find("\"orig_limit\": 2048") != std::string::npos);
    CHECK(json.find("\"tagged\": true") != std::string::npos);

    std::vector<std::string> errors;
    const FuseState parsed = auto_qb::fuse::parse_fuse_state(json, &errors);
    CHECK(errors.empty());
    CHECK_EQ(parsed.entries.size(), 1U);
    const FuseEntry& got = parsed.entries.at("abc");
    CHECK_EQ(got.hash, std::string("abc"));
    CHECK_EQ(got.status, kStatusTriggered);
    CHECK_EQ(got.reason, entry.reason);
    CHECK_EQ(got.fence_bytes, std::int64_t(13312));
    CHECK_EQ(got.original_limit_bytes, std::int64_t(2048));
    CHECK_EQ(got.armed_at, 1766.25);
    CHECK_EQ(got.confirm_count, 3);
    CHECK_EQ(got.rearm_count, 2);
    CHECK(got.was_incomplete);
    CHECK(got.tagged);

    std::vector<std::string> malformed_errors;
    const FuseState malformed =
        auto_qb::fuse::parse_fuse_state("{\"entries\":{\"x\":1}}", &malformed_errors);
    CHECK(!malformed_errors.empty());
    CHECK(malformed.entries.empty());

    const FuseState tolerant = auto_qb::fuse::parse_fuse_state(
        R"({"entries":{"abc":{"status":"armed","fence":"bad","unknown":true}}})");
    CHECK_EQ(tolerant.entries.size(), 1U);
    CHECK_EQ(tolerant.entries.at("abc").fence_bytes, std::int64_t(0));
    CHECK(tolerant.entries.at("abc").reason.empty());

    const FuseState legacy = auto_qb::fuse::parse_fuse_state(
        R"({"entries":{"abc":{"status":"triggered","fence_bytes":13312,
            "orig_limit_bytes":2048,"rear":2}}})");
    CHECK_EQ(legacy.entries.size(), 1U);
    const FuseEntry& legacy_entry = legacy.entries.at("abc");
    CHECK_EQ(legacy_entry.fence_bytes, std::int64_t(13312));
    CHECK_EQ(legacy_entry.original_limit_bytes, std::int64_t(2048));
    CHECK_EQ(legacy_entry.rearm_count, 2);
}

void test_threshold_confirmation_and_trigger_actions() {
    Harness h;
    h.put(make_torrent("hash", 1.0, 0, "uploading", 4096, 0));

    FuseResult first = h.tick();
    CHECK_EQ(first.status, std::string("ok"));
    CHECK_EQ(first.armed, 1);
    CHECK_EQ(h.module->state().entries.size(), 1U);
    CHECK_EQ(h.entry("hash").status, kStatusArmed);
    CHECK_EQ(h.entry("hash").fence_bytes, std::int64_t(13312));
    CHECK_EQ(h.actions("set_download_limit").size(), 1U);
    CHECK_EQ(h.actions("set_download_limit").front().limit, std::int64_t(13312));
    CHECK_EQ(h.slice->save_calls, 1);

    h.put(make_torrent("hash", 1.0, 0, "uploading", 4096, 13312));
    h.tick();
    CHECK_EQ(h.entry("hash").confirm_count, 1);
    CHECK_EQ(h.actions("pause").size(), 0U);

    h.tick();
    CHECK_EQ(h.entry("hash").confirm_count, 2);
    CHECK_EQ(h.actions("pause").size(), 0U);

    FuseResult triggered = h.tick();
    CHECK_EQ(triggered.status, std::string("ok"));
    CHECK_EQ(h.entry("hash").status, kStatusTriggered);
    CHECK_EQ(h.entry("hash").confirm_count, 3);
    CHECK(h.entry("hash").tagged);
    CHECK_EQ(h.actions("pause").size(), 1U);
    CHECK_EQ(h.actions("add_tags").size(), 1U);
    const auto added_tags = h.actions("add_tags").front().tags;
    CHECK_EQ(added_tags.size(), 1U);
    CHECK_EQ(added_tags.front(), std::string("zFusePaused"));
    CHECK_EQ(h.slice->save_calls, 2);
}

void test_confirm_boundary_and_speed_reset() {
    {
        Harness h(fuse_config(true, 13312, 1));
        h.put(make_torrent("h", 1, 0, "uploading", 1024, 0));
        h.tick();
        h.put(make_torrent("h", 1, 0, "uploading", 1024, 13312));
        FuseResult r = h.tick();
        CHECK_EQ(r.status, std::string("ok"));
        CHECK_EQ(h.entry("h").status, kStatusTriggered);
    }

    {
        Harness h;
        h.put(make_torrent("h", 1, 0, "uploading", 1024, 0));
        h.tick();
        h.put(make_torrent("h", 1, 0, "uploading", 1024, 13312));
        h.tick();
        CHECK_EQ(h.entry("h").confirm_count, 1);

        h.put(make_torrent("h", 1, 0, "uploading", 0, 13312));
        h.tick();
        CHECK_EQ(h.entry("h").confirm_count, 0);

        h.put(make_torrent("h", 1, 0, "uploading", 1024, 13312));
        h.tick();
        CHECK_EQ(h.entry("h").confirm_count, 1);
        CHECK_EQ(h.entry("h").status, kStatusArmed);
    }
}

void test_external_limit_change_releases_and_self_heals() {
    Harness h;
    h.put(make_torrent("h", 1, 0, "uploading", 1024, 0));
    h.tick();
    h.put(make_torrent("h", 1, 0, "uploading", 1024, 13312));
    h.tick();
    CHECK_EQ(h.entry("h").status, kStatusArmed);

    h.put(make_torrent("h", 1, 0, "uploading", 1024, 2048));
    FuseResult released = h.tick();
    CHECK_EQ(released.status, std::string("ok"));
    CHECK_EQ(h.entry("h").status, kStatusReleased);
    CHECK_EQ(h.entry("h").rearm_count, 0);

    h.put(make_torrent("h", 0.5, 100, "downloading", 1024, 2048));
    h.tick();
    CHECK_EQ(h.entry("h").status, kStatusReleased);
    CHECK(h.entry("h").was_incomplete);

    // Python only rearms a released entry when the post-release completion has
    // zero download speed and the current limit is zero.
    h.put(make_torrent("h", 1.0, 0, "uploading", 0, 0));
    FuseResult healed = h.tick();
    CHECK_EQ(healed.status, std::string("ok"));
    CHECK_EQ(h.entry("h").status, kStatusArmed);
    CHECK_EQ(h.entry("h").fence_bytes, std::int64_t(13312));
    CHECK_EQ(h.actions("set_download_limit").size(), 2U);
}

void test_zero_limit_retries_then_yields_to_external_clear() {
    Harness h;
    h.put(make_torrent("h", 1, 0, "uploading", 0, 0));

    for (int i = 0; i < 3; ++i) {
        FuseResult r = h.tick();
        CHECK_EQ(r.status, std::string("ok"));
        CHECK_EQ(h.entry("h").status, kStatusArmed);
    }
    CHECK_EQ(h.actions("set_download_limit").size(), 3U);
    CHECK_EQ(h.entry("h").rearm_count, 2);

    FuseResult yielded = h.tick();
    CHECK_EQ(yielded.status, std::string("ok"));
    CHECK_EQ(h.entry("h").status, kStatusReleased);
    CHECK_EQ(h.entry("h").rearm_count, 3);
    CHECK_EQ(h.actions("set_download_limit").size(), 3U);
}

void test_explicit_release_restores_limit_and_removes_tag_once() {
    Harness h;
    h.put(make_torrent("h", 1, 0, "uploading", 1024, 0));
    h.tick();
    h.put(make_torrent("h", 1, 0, "uploading", 1024, 13312));
    h.tick();
    h.tick();
    h.tick();
    CHECK_EQ(h.entry("h").status, kStatusTriggered);

    h.put(make_torrent("h", 1, 0, "pausedUP", 0, 13312, {"zFusePaused"}));
    FuseResult release = h.module->release({"H"});
    CHECK_EQ(release.status, std::string("ok"));
    CHECK_EQ(release.released, 1);
    CHECK_EQ(release.restored, 1);
    CHECK_EQ(h.entry("h").status, kStatusReleased);
    CHECK(!h.entry("h").tagged);

    auto limits = h.actions("set_download_limit");
    CHECK_EQ(limits.back().limit, std::int64_t(0));
    auto tags = h.actions("remove_tags");
    CHECK_EQ(tags.size(), 1U);
    CHECK_EQ(tags.back().tags.size(), 1U);
    CHECK_EQ(tags.back().tags.front(), std::string("zFusePaused"));
    CHECK_EQ(h.slice->save_calls, 3);

    FuseResult second = h.module->release({"h"});
    CHECK_EQ(second.status, std::string("idle"));
    CHECK_EQ(second.writes.size(), 0U);
    CHECK_EQ(h.slice->save_calls, 3);
}

void test_release_skips_cas_mismatch_and_external_tag() {
    Harness h;
    FuseState seeded;
    FuseEntry entry;
    entry.hash = "h";
    entry.status = kStatusTriggered;
    entry.fence_bytes = 13312;
    entry.original_limit_bytes = 4096;
    entry.tagged = true;
    seeded.entries["h"] = entry;
    h.slice->initial = seeded;
    h.slice->saved = seeded;
    h.module->set_state_slice(*h.slice);

    h.put(make_torrent("h", 1, 0, "pausedUP", 0, 2048, {"other"}));
    FuseResult r = h.module->release();
    CHECK_EQ(r.status, std::string("ok"));
    CHECK_EQ(r.restored, 0);
    CHECK_EQ(r.writes.size(), 0U);
    CHECK_EQ(h.entry("h").status, kStatusReleased);
    CHECK_EQ(h.slice->save_calls, 1);
}

void test_manual_release_stage_failures_and_retry() {
    auto seed_triggered = [](Harness& h) {
        FuseState seeded;
        FuseEntry entry;
        entry.hash = "h";
        entry.status = kStatusTriggered;
        entry.fence_bytes = 13312;
        entry.original_limit_bytes = 4096;
        entry.tagged = true;
        seeded.entries["h"] = entry;
        h.slice->initial = seeded;
        h.slice->saved = seeded;
        h.module->set_state_slice(*h.slice);
        h.put(make_torrent("h", 1, 0, "pausedUP", 0, 13312, {"zFusePaused"}));
    };

    {
        Harness h;
        seed_triggered(h);
        h.writes->fail_actions.insert("set_download_limit");

        FuseResult failed = h.module->release({"h"});
        CHECK_EQ(failed.status, std::string("error"));
        CHECK_EQ(failed.failed, 1);
        CHECK_EQ(failed.state_saved, false);
        CHECK_EQ(failed.writes.size(), 1U);
        CHECK_EQ(failed.writes.front().action, std::string("set_download_limit"));
        CHECK_EQ(failed.writes.front().receipt_status, std::string("error"));
        CHECK_EQ(h.entry("h").status, kStatusTriggered);
        CHECK_EQ(h.slice->save_calls, 0);
        CHECK(h.actions("remove_tags").empty());

        h.writes->fail_actions.clear();
        FuseResult retry = h.module->release({"h"});
        CHECK_EQ(retry.status, std::string("ok"));
        CHECK_EQ(retry.failed, 0);
        CHECK_EQ(retry.writes.size(), 2U);
        CHECK_EQ(retry.writes[0].receipt_status, std::string("ok"));
        CHECK_EQ(retry.writes[1].receipt_status, std::string("ok"));
        CHECK_EQ(h.entry("h").status, kStatusReleased);
        CHECK_EQ(h.slice->save_calls, 1);
        CHECK_EQ(h.slice->saved.entries.at("h").status, kStatusReleased);
    }

    {
        Harness h;
        seed_triggered(h);
        h.writes->fail_actions.insert("remove_tags");

        FuseResult failed = h.module->release({"h"});
        CHECK_EQ(failed.status, std::string("error"));
        CHECK_EQ(failed.failed, 1);
        CHECK_EQ(failed.state_saved, false);
        CHECK_EQ(failed.writes.size(), 2U);
        CHECK_EQ(failed.writes[0].action, std::string("set_download_limit"));
        CHECK_EQ(failed.writes[0].receipt_status, std::string("ok"));
        CHECK_EQ(failed.writes[0].limit_bytes, std::int64_t(4096));
        CHECK_EQ(failed.writes[1].action, std::string("remove_tags"));
        CHECK_EQ(failed.writes[1].receipt_status, std::string("error"));
        CHECK_EQ(h.entry("h").status, kStatusTriggered);
        CHECK(h.entry("h").tagged);
        CHECK_EQ(h.slice->save_calls, 0);
        CHECK_EQ(h.actions("set_download_limit").size(), 1U);
        CHECK_EQ(h.actions("remove_tags").size(), 1U);

        h.writes->fail_actions.clear();
        FuseResult retry = h.module->release({"h"});
        CHECK_EQ(retry.status, std::string("ok"));
        CHECK_EQ(retry.writes.size(), 2U);
        CHECK_EQ(retry.writes[0].receipt_status, std::string("ok"));
        CHECK_EQ(retry.writes[1].receipt_status, std::string("ok"));
        CHECK_EQ(h.entry("h").status, kStatusReleased);
        CHECK(!h.entry("h").tagged);
        CHECK_EQ(h.slice->save_calls, 1);
        CHECK_EQ(h.actions("set_download_limit").size(), 2U);
        CHECK_EQ(h.actions("remove_tags").size(), 2U);
    }
}

void test_dry_run_has_zero_side_effects() {
    Harness h;
    h.module->set_dry_run(true);
    h.put(make_torrent("h", 1, 0, "uploading", 1024, 0));
    FuseResult r = h.tick();
    CHECK_EQ(r.status, std::string("dry_run"));
    CHECK(r.dry_run);
    CHECK_EQ(r.writes.size(), 0U);
    CHECK(h.module->state().entries.empty());
    CHECK_EQ(h.slice->save_calls, 0);

    FuseState seeded;
    FuseEntry entry;
    entry.hash = "h";
    entry.status = kStatusTriggered;
    entry.fence_bytes = 13312;
    seeded.entries["h"] = entry;
    h.slice->initial = seeded;
    h.module->set_state_slice(*h.slice);
    h.put(make_torrent("h", 1, 0, "pausedUP", 0, 13312, {"zFusePaused"}));
    FuseResult release = h.module->release({"h"}, true);
    CHECK_EQ(release.status, std::string("dry_run"));
    CHECK_EQ(release.writes.size(), 0U);
    CHECK_EQ(h.module->state().entries.at("h").status, kStatusTriggered);
    CHECK_EQ(h.slice->save_calls, 0);
}

void test_write_failure_and_state_save_failure_rollback() {
    {
        Harness h;
        h.writes->fail_actions.insert("pause");
        h.put(make_torrent("h", 1, 0, "uploading", 1024, 0));
        h.tick();
        h.put(make_torrent("h", 1, 0, "uploading", 1024, 13312));
        h.tick();
        h.tick();
        FuseResult failed = h.tick();
        CHECK_EQ(failed.status, std::string("error"));
        CHECK(!failed.error.empty());
        CHECK_EQ(h.entry("h").status, kStatusArmed);
        CHECK_EQ(h.entry("h").confirm_count, 2);
        CHECK(h.actions("add_tags").empty());
        CHECK_EQ(h.slice->save_calls, 1);
    }

    {
        Harness h;
        h.slice->fail_from = 1;
        h.put(make_torrent("h", 1, 0, "uploading", 1024, 0));
        FuseResult failed = h.tick();
        CHECK_EQ(failed.status, std::string("error"));
        CHECK(!failed.state_saved);
        CHECK_EQ(failed.writes.size(), 1U);
        CHECK(h.module->state().entries.empty());
        CHECK_EQ(h.slice->save_calls, 1);
    }
}

void test_idempotent_trigger_and_missing_torrent_prune() {
    Harness h;
    h.put(make_torrent("h", 1, 0, "uploading", 1024, 0));
    h.tick();
    h.put(make_torrent("h", 1, 0, "uploading", 1024, 13312));
    for (int i = 0; i < 3; ++i) h.tick();
    CHECK_EQ(h.entry("h").status, kStatusTriggered);
    const int calls_before = static_cast<int>(h.writes->calls.size());
    const int saves_before = h.slice->save_calls;

    h.put(make_torrent("h", 1, 0, "pausedUP", 0, 13312, {"zFusePaused"}));
    FuseResult repeat = h.tick();
    CHECK_EQ(repeat.status, std::string("ok"));
    CHECK_EQ(repeat.writes.size(), 0U);
    CHECK_EQ(h.writes->calls.size(), static_cast<std::size_t>(calls_before));
    CHECK_EQ(h.slice->save_calls, saves_before);

    h.remove("h");
    FuseResult pruned = h.tick();
    CHECK_EQ(pruned.status, std::string("ok"));
    CHECK(h.module->state().entries.empty());
    CHECK_EQ(h.slice->save_calls, saves_before + 1);
}

void test_pending_pause_is_suppressed_until_ttl_or_snapshot() {
    Harness h;
    h.put(make_torrent("h", 1.0, 0, "uploading", 1024, 0));
    h.tick();
    h.put(make_torrent("h", 1.0, 0, "uploading", 1024, 13312));
    h.tick();
    h.tick();
    FuseResult triggered = h.tick();
    CHECK_EQ(triggered.status, std::string("ok"));
    CHECK_EQ(h.entry("h").status, kStatusTriggered);
    CHECK_EQ(h.actions("pause").size(), 1U);

    for (int i = 0; i < 9; ++i) {
        h.tick();
    }
    CHECK_EQ(h.actions("pause").size(), 1U);

    // The tenth post-trigger tick is at the 10s bounded TTL boundary.
    h.tick();
    CHECK_EQ(h.actions("pause").size(), 2U);

    h.put(make_torrent("h", 1.0, 0, "pausedUP", 0, 13312, {"zFusePaused"}));
    h.tick();
    const int pauses_after_snapshot = static_cast<int>(h.actions("pause").size());
    h.tick();
    CHECK_EQ(h.actions("pause").size(), static_cast<std::size_t>(pauses_after_snapshot));
}

void test_disabled_stopped_and_external_tag_removal() {
    {
        Harness h(fuse_config(false));
        h.put(make_torrent("h", 1, 0, "uploading", 1024, 0));
        FuseResult r = h.tick();
        CHECK_EQ(r.status, std::string("disabled"));
        CHECK_EQ(r.writes.size(), 0U);
        CHECK(h.module->state().entries.empty());
        CHECK_EQ(h.slice->save_calls, 0);
    }

    {
        Harness h;
        h.module->stop();
        h.put(make_torrent("h", 1, 0, "uploading", 1024, 0));
        FuseResult r = h.tick();
        CHECK_EQ(r.status, std::string("stopped"));
        CHECK_EQ(r.writes.size(), 0U);
    }

    {
        Harness h;
        FuseState seeded;
        FuseEntry entry;
        entry.hash = "h";
        entry.status = kStatusTriggered;
        entry.fence_bytes = 13312;
        entry.tagged = true;
        seeded.entries["h"] = entry;
        h.slice->initial = seeded;
        h.module->set_state_slice(*h.slice);
        h.put(make_torrent("h", 1, 0, "uploading", 1024, 13312, {}));
        h.tick();
        CHECK_EQ(h.entry("h").status, kStatusTriggered);
        CHECK(!h.entry("h").tagged);
        CHECK(h.actions("add_tags").empty());
        CHECK_EQ(h.actions("pause").size(), 1U);
    }
}

void test_config_validation_and_hot_reload_rollback() {
    DownloadFuseConfigView valid = fuse_config(true, 13312, 3, "zTag");
    CHECK(auto_qb::fuse::validate_fuse_config(valid).ok);

    DownloadFuseConfigView even = fuse_config(true, 14 * 1024, 3);
    auto even_result = auto_qb::fuse::validate_fuse_config(even);
    CHECK(!even_result.ok);
    CHECK(!even_result.errors.empty());

    DownloadFuseConfigView bad_ticks = fuse_config(true, 13312, 0);
    CHECK(!auto_qb::fuse::validate_fuse_config(bad_ticks).ok);

    DownloadFuseConfigView bad_tag = fuse_config(true, 13312, 3, "a,b");
    CHECK(!auto_qb::fuse::validate_fuse_config(bad_tag).ok);

    DownloadFuseConfigView disabled_invalid = fuse_config(false, 0, 21, " ");
    CHECK(!auto_qb::fuse::validate_fuse_config(disabled_invalid).ok);

    Harness h;
    const std::string old_tag = h.module->config().fuse_tag;
    DownloadFuseConfigView invalid = fuse_config(true, 14 * 1024, 0, "bad,tag");
    auto config = std::make_shared<auto_qb::contracts::ConfigView>();
    config->download_fuse = invalid;
    auto rejected = h.module->apply_config(config);
    CHECK(!rejected.ok);
    CHECK_EQ(h.module->config().fuse_tag, old_tag);
    CHECK_EQ(h.module->config().confirm_ticks, 3);

    DownloadFuseConfigView next = fuse_config(true, 15 * 1024, 1, "zNew");
    auto next_config = std::make_shared<auto_qb::contracts::ConfigView>();
    next_config->download_fuse = next;
    auto accepted = h.module->apply_config(next_config);
    CHECK(accepted.ok);
    CHECK_EQ(h.module->config().fuse_tag, std::string("zNew"));
    CHECK_EQ(h.module->config().confirm_ticks, 1);
    CHECK_EQ(h.module->config().download_limit_bytes_per_second,
             std::int64_t(15 * 1024));

    // Accepted hot reload must affect the running state machine and writes.
    h.put(make_torrent("hot", 1, 0, "uploading", 1024, 0));
    h.tick();
    auto arm_writes = h.actions("set_download_limit");
    CHECK_EQ(arm_writes.size(), 1U);
    CHECK_EQ(arm_writes.back().limit, std::int64_t(15 * 1024));

    h.put(make_torrent("hot", 1, 0, "uploading", 1024, 15 * 1024));
    h.tick();
    CHECK_EQ(h.entry("hot").status, kStatusTriggered);
    CHECK_EQ(h.actions("pause").size(), 1U);
    const auto new_tags = h.actions("add_tags");
    CHECK_EQ(new_tags.size(), 1U);
    CHECK_EQ(new_tags.back().tags.size(), 1U);
    CHECK_EQ(new_tags.back().tags.front(), std::string("zNew"));

    h.put(make_torrent("hot", 1, 0, "pausedUP", 0, 15 * 1024, {"zNew"}));
    FuseResult release = h.module->release({"hot"});
    CHECK_EQ(release.status, std::string("ok"));
    CHECK_EQ(h.entry("hot").status, kStatusReleased);
    CHECK_EQ(h.actions("remove_tags").back().tags.front(), std::string("zNew"));

    // A later invalid update is rejected without changing the last accepted
    // fence, confirmation count, or tag; a new torrent still uses that config.
    DownloadFuseConfigView invalid_after_accept = fuse_config(true, 14 * 1024, 0, "bad,tag");
    auto invalid_config = std::make_shared<auto_qb::contracts::ConfigView>();
    invalid_config->download_fuse = invalid_after_accept;
    CHECK(!h.module->apply_config(invalid_config).ok);
    CHECK_EQ(h.module->config().fuse_tag, std::string("zNew"));
    CHECK_EQ(h.module->config().confirm_ticks, 1);
    CHECK_EQ(h.module->config().download_limit_bytes_per_second,
             std::int64_t(15 * 1024));

    h.put(make_torrent("hot2", 1, 0, "uploading", 1024, 0));
    h.tick();
    CHECK_EQ(h.actions("set_download_limit").back().limit,
             std::int64_t(15 * 1024));
    h.put(make_torrent("hot2", 1, 0, "uploading", 1024, 15 * 1024));
    h.tick();
    CHECK_EQ(h.entry("hot2").status, kStatusTriggered);
    CHECK_EQ(h.actions("add_tags").back().tags.front(), std::string("zNew"));
}

void test_config_yaml_parse() {
    const auto dir = std::filesystem::temp_directory_path() / "auto_qb_fuse_config_parse";
    std::error_code ec;
    std::filesystem::remove_all(dir, ec);
    std::filesystem::create_directories(dir);
    const auto path = dir / "config.yml";
    {
        std::ofstream out(path);
        out << "config:\n"
               "  qbittorrent:\n"
               "    host: 127.0.0.1\n"
               "    port: 8080\n"
               "  download_fuse:\n"
               "    enabled: true\n"
               "    download_limit: 15KiB/s\n"
               "    confirm_ticks: 4\n"
               "    fuse_tag: zUnitTag\n";
    }

    auto result = auto_qb::config_runtime::load_config_file(path.string());
    CHECK(result.errors.empty());
    CHECK(result.config != nullptr);
    if (result.config) {
        CHECK(result.config->download_fuse.enabled);
        CHECK_EQ(result.config->download_fuse.download_limit_bytes_per_second,
                 std::int64_t(15 * 1024));
        CHECK_EQ(result.config->download_fuse.confirm_ticks, 4);
        CHECK_EQ(result.config->download_fuse.fuse_tag, std::string("zUnitTag"));
    }
}

void test_ledger_state_slice_roundtrip() {
    const auto dir = std::filesystem::temp_directory_path() / "auto_qb_fuse_ledger";
    std::error_code ec;
    std::filesystem::remove_all(dir, ec);
    std::filesystem::create_directories(dir);
    const auto state_file = dir / "state.json";

    {
        auto_qb::state_ledger::StateLedger ledger(state_file);
        std::string load_error;
        CHECK(ledger.load(&load_error));
        auto slice = auto_qb::app::make_fuse_state_slice(ledger);
        FuseState state;
        FuseEntry entry;
        entry.hash = "abc";
        entry.status = kStatusTriggered;
        entry.fence_bytes = 13312;
        entry.original_limit_bytes = 2048;
        entry.confirm_count = 3;
        entry.rearm_count = 1;
        entry.reason = "持久化前的旧原因";
        entry.tagged = true;
        state.entries["abc"] = entry;
        std::string save_error;
        CHECK(slice->save(state, &save_error));
        ledger.save();
        CHECK(ledger.data().contains("download_fuse"));
        CHECK(ledger.data()["download_fuse"]["entries"]["abc"]["rearm"] == 1);
        CHECK(ledger.data()["download_fuse"]["entries"]["abc"]["fence"] == 13312);
        CHECK(ledger.data()["download_fuse"]["entries"]["abc"]["orig_limit"] == 2048);
    }

    auto_qb::state_ledger::StateLedger reopened(state_file);
    std::string load_error;
    CHECK(reopened.load(&load_error));
    auto slice = auto_qb::app::make_fuse_state_slice(reopened);
    const FuseState loaded = slice->get();
    CHECK_EQ(loaded.entries.size(), 1U);
    const FuseEntry& entry = loaded.entries.at("abc");
    CHECK_EQ(entry.status, kStatusTriggered);
    CHECK_EQ(entry.fence_bytes, std::int64_t(13312));
    CHECK_EQ(entry.original_limit_bytes, std::int64_t(2048));
    CHECK_EQ(entry.confirm_count, 3);
    CHECK_EQ(entry.rearm_count, 1);
    CHECK_EQ(entry.reason, std::string("持久化前的旧原因"));
    CHECK(entry.tagged);

    // A failed shard write must roll back the in-memory ledger key and leave
    // the previous durable misc shard recoverable.
    {
        const auto shard_dir = dir / "state.json.d";
        const auto misc_shard = shard_dir / "misc.v2.json";
        const auto backup_shard = dir / "misc.backup.json";
        std::error_code ec;
        CHECK(std::filesystem::exists(misc_shard));
        std::filesystem::copy_file(misc_shard, backup_shard, ec);
        CHECK(!ec);
        std::filesystem::remove(misc_shard, ec);
        CHECK(!ec);
        std::filesystem::create_directory(misc_shard, ec);
        CHECK(!ec);

        FuseState candidate = loaded;
        candidate.entries.at("abc").reason = "失败的新原因";
        std::string save_error;
        CHECK(!slice->save(candidate, &save_error));
        CHECK(!save_error.empty());
        CHECK(reopened.data().contains("download_fuse"));
        CHECK_EQ(reopened.data()["download_fuse"]["entries"]["abc"]["reason"].get<std::string>(),
                 std::string("持久化前的旧原因"));

        std::filesystem::remove_all(misc_shard, ec);
        CHECK(!ec);
        std::filesystem::copy_file(backup_shard, misc_shard, ec);
        CHECK(!ec);

        auto_qb::state_ledger::StateLedger durable(state_file);
        std::string durable_error;
        CHECK(durable.load(&durable_error));
        CHECK_EQ(durable.data()["download_fuse"]["entries"]["abc"]["reason"].get<std::string>(),
                 std::string("持久化前的旧原因"));
    }

    // When there was no previous download_fuse key, a failed first save must
    // remove the partially inserted in-memory key instead of leaving it.
    {
        const auto fresh_dir =
            std::filesystem::temp_directory_path() / "auto_qb_fuse_ledger_fresh";
        std::error_code ec;
        std::filesystem::remove_all(fresh_dir, ec);
        std::filesystem::create_directories(fresh_dir);
        const auto fresh_file = fresh_dir / "state.json";
        auto_qb::state_ledger::StateLedger fresh_ledger(fresh_file);
        std::string load_error;
        CHECK(fresh_ledger.load(&load_error));
        auto fresh_slice = auto_qb::app::make_fuse_state_slice(fresh_ledger);

        const auto shard_dir = fresh_dir / "state.json.d";
        const auto misc_shard = shard_dir / "misc.v2.json";
        std::filesystem::create_directories(shard_dir, ec);
        CHECK(!ec);
        std::filesystem::create_directory(misc_shard, ec);
        CHECK(!ec);

        FuseState candidate;
        FuseEntry fresh_entry;
        fresh_entry.hash = "new";
        fresh_entry.status = kStatusTriggered;
        candidate.entries["new"] = fresh_entry;
        std::string save_error;
        CHECK(!fresh_slice->save(candidate, &save_error));
        CHECK(!save_error.empty());
        CHECK(!fresh_ledger.data().contains("download_fuse"));
        CHECK(std::filesystem::is_directory(misc_shard));
    }
}

}  // namespace

int main() {
    test_state_parse_serialize_and_compatibility();
    test_threshold_confirmation_and_trigger_actions();
    test_confirm_boundary_and_speed_reset();
    test_external_limit_change_releases_and_self_heals();
    test_zero_limit_retries_then_yields_to_external_clear();
    test_explicit_release_restores_limit_and_removes_tag_once();
    test_release_skips_cas_mismatch_and_external_tag();
    test_manual_release_stage_failures_and_retry();
    test_dry_run_has_zero_side_effects();
    test_write_failure_and_state_save_failure_rollback();
    test_idempotent_trigger_and_missing_torrent_prune();
    test_pending_pause_is_suppressed_until_ttl_or_snapshot();
    test_disabled_stopped_and_external_tag_removal();
    test_config_validation_and_hot_reload_rollback();
    test_config_yaml_parse();
    test_ledger_state_slice_roundtrip();
    return auto_qb::test::finish("fuse");
}
