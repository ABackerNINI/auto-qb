#include "test_framework.hpp"

#include <cmath>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/ops/module.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"

namespace {

struct OpsCounts {
    int export_calls = 0;
    int backup_calls = 0;
    int remove_backup_calls = 0;
    int delete_calls = 0;
    int exists_calls = 0;
    int add_calls = 0;
    int add_tags_calls = 0;
    int start_calls = 0;
};

class FakeOps : public auto_qb::ops::OpsPort {
public:
    std::optional<std::string> export_torrent(const std::string& hash) override {
        ++counts.export_calls;
        if (fail_export) return std::nullopt;
        return "data:" + hash;
    }
    std::optional<std::string> save_backup(const std::string& hash, const std::string&) override {
        ++counts.backup_calls;
        if (fail_backup) return std::nullopt;
        return "/backup/" + hash + ".torrent";
    }
    void remove_backup(const std::string& path) override {
        ++counts.remove_backup_calls;
        removed_backups.insert(path);
    }
    bool delete_torrent(const std::string& hash) override {
        ++counts.delete_calls;
        if (fail_delete) return false;
        exists[hash] = false;
        return true;
    }
    std::optional<bool> torrent_exists(const std::string& hash) override {
        ++counts.exists_calls;
        if (throw_exists) throw std::runtime_error("exists failed");
        if (throw_exists_after_calls >= 0 && counts.exists_calls > throw_exists_after_calls) {
            throw std::runtime_error("exists failed after");
        }
        if (exists_throws_left > 0) {
            --exists_throws_left;
            throw std::runtime_error("exists transient");
        }
        if (force_exists.has_value()) return force_exists;
        const auto it = exists.find(hash);
        if (it != exists.end()) return it->second;
        return true;
    }
    bool add_torrent(const std::string& hash, const std::string&, const auto_qb::ops::SkipReaddOptions& opts) override {
        ++counts.add_calls;
        last_readd = opts;
        if (fail_hashes.count(hash)) return false;
        if (fail_add) return false;
        exists[hash] = true;
        return true;
    }
    bool add_tags(const std::string& hash, const std::vector<std::string>& tags) override {
        ++counts.add_tags_calls;
        for (const auto& t : tags) added_tags[hash].insert(t);
        if (throw_add_tags) throw std::runtime_error("add_tags failed");
        if (fail_add_tags) return false;
        return true;
    }
    bool start_torrent(const std::string&) override {
        ++counts.start_calls;
        if (fail_start) return false;
        return true;
    }

    OpsCounts counts;
    bool fail_export = false;
    bool fail_backup = false;
    bool fail_delete = false;
    bool fail_add = false;
    bool fail_add_tags = false;
    bool throw_add_tags = false;
    bool fail_start = false;
    bool throw_exists = false;
    int throw_exists_after_calls = -1;
    int exists_throws_left = 0;
    std::optional<bool> force_exists;
    std::map<std::string, bool> exists;
    std::set<std::string> fail_hashes;
    std::map<std::string, std::set<std::string>> added_tags;
    std::set<std::string> removed_backups;
    auto_qb::ops::SkipReaddOptions last_readd;
};

void add_torrent(auto_qb::torrent_store::TorrentStore& store, const std::string& id, const std::string& state,
                 double progress, std::set<std::string> tags = {}, std::string category = {},
                 double ratio_limit = -1.0, std::int64_t seeding = -1, std::int64_t inactive = -1) {
    auto_qb::contracts::SyncResult result;
    result.full_update = false;  // accumulate torrents across helper calls
    auto_qb::contracts::Torrent t;
    t.id = id;
    t.hash_v1 = id;
    t.name = "Show";
    t.save_path = "/dl";
    t.content_path = "/dl/Show";
    t.state = state;
    t.progress = progress;
    t.ratio_limit = ratio_limit;
    t.seeding_time_limit = seeding;
    t.inactive_seeding_time_limit = inactive;
    t.tags = std::move(tags);
    t.category = std::move(category);
    result.torrents[id] = t.clone();
    store.apply_sync(result);
}

}  // namespace

int main() {
    using namespace auto_qb::ops;

    // Conservative default: constructing and prechecking performs no writes and no state changes.
    auto_qb::torrent_store::TorrentStore store;
    add_torrent(store, "OK", "stoppedUP", 0.0, {"keep"});
    FakeOps ops;
    auto config = std::make_shared<auto_qb::contracts::ConfigView>();
    OpsModule module([&] { return config; }, store, ops);
    double fake_now = 1000.0;
    std::string fake_date = "2026-12-24";
    module.set_clock([&] { return fake_now; });
    module.set_date_provider([&] { return fake_date; });
    module.set_sleep([&](double seconds) { fake_now += seconds; });
    bool group_downloading = false;
    std::vector<std::string> group_members;
    bool same_mapping = true;
    module.set_group_providers([&](const std::string&) { return group_downloading; },
                               [&](const std::string&) { return group_members; },
                               [&](const std::string&, const std::string&) { return same_mapping; });
    std::optional<std::string> filelist_error;

    CHECK_EQ(module.advance_due(), static_cast<std::size_t>(0));
    CHECK_EQ(ops.counts.export_calls + ops.counts.backup_calls + ops.counts.delete_calls + ops.counts.add_calls,
             0);
    const auto pre = module.skip_check_precheck("OK");
    CHECK(pre.cls == kGateOk);
    CHECK(pre.reasons.empty());
    CHECK_EQ(ops.counts.export_calls + ops.counts.backup_calls + ops.counts.delete_calls + ops.counts.add_calls,
             0);
    CHECK(module.state().skip_check_day.empty());
    CHECK(module.state().skip_check_backup.empty());

    // Dry-run is pure precheck: zero writes, zero state mutation.
    SkipCheckRequest dry;
    dry.dry_run = true;
    const auto dry_outcome = module.skip_check("OK", dry);
    CHECK(dry_outcome.dry_run);
    CHECK(dry_outcome.ok);
    CHECK_EQ(ops.counts.export_calls + ops.counts.delete_calls + ops.counts.add_calls, 0);
    CHECK(module.state().skip_check_day.empty());

    // Gate matrix (all zero-write).
    add_torrent(store, "DONE", "seeding", 1.0);
    CHECK(module.skip_check_precheck("DONE").cls == kGateBlocked);
    CHECK(module.skip_check_precheck("DONE").reasons.front().gate == "G3");
    CHECK(!module.skip_check("DONE").ok);
    CHECK_EQ(ops.counts.delete_calls, 0);

    add_torrent(store, "ACTIVE", "downloading", 0.4);
    const auto active_pre = module.skip_check_precheck("ACTIVE");
    CHECK(active_pre.cls == kGateBlocked);
    CHECK(active_pre.reasons.front().gate == "G4");
    CHECK(!module.skip_check("ACTIVE").ok);
    CHECK_EQ(ops.counts.delete_calls, 0);

    add_torrent(store, "PART", "pausedDL", 0.5);
    const auto part_pre = module.skip_check_precheck("PART");
    CHECK(part_pre.cls == kGateBlocked);
    CHECK(part_pre.reasons.front().gate == "partial");

    add_torrent(store, "CHK", "checkingUP", 1.0);
    const auto chk_pre = module.skip_check_precheck("CHK");
    CHECK(chk_pre.cls == kGateForce);
    CHECK(chk_pre.reasons.front().gate == "G5");
    CHECK(!module.skip_check("CHK").ok);  // force required
    CHECK_EQ(ops.counts.delete_calls, 0);

    group_downloading = true;
    add_torrent(store, "GRPDL", "stoppedUP", 0.0);
    CHECK(module.skip_check_precheck("GRPDL").cls == kGateBlocked);
    CHECK(module.skip_check_precheck("GRPDL").reasons.front().gate == "G6");
    group_downloading = false;

    add_torrent(store, "GRPCHK", "stoppedUP", 0.0);
    add_torrent(store, "OTHER", "checkingDL", 0.0);
    group_members = {"GRPCHK", "OTHER"};
    const auto g7_pre = module.skip_check_precheck("GRPCHK");
    CHECK(g7_pre.cls == kGateForce);
    CHECK(g7_pre.reasons.front().gate == "G7");
    group_members.clear();

    add_torrent(store, "GRPFAIL", "stoppedUP", 0.0);
    add_torrent(store, "FAILED", "stoppedUP", 0.5);
    module.bump_recheck_fail("FAILED");
    group_members = {"GRPFAIL", "FAILED"};
    const auto g8_pre = module.skip_check_precheck("GRPFAIL");
    CHECK(g8_pre.cls == kGateBlocked);
    CHECK(g8_pre.reasons.front().gate == "G8");
    group_members.clear();

    add_torrent(store, "SELFFAIL", "stoppedUP", 0.0);
    module.bump_recheck_fail("SELFFAIL");
    const auto g9_pre = module.skip_check_precheck("SELFFAIL");
    CHECK(g9_pre.cls == kGateForce);
    CHECK(g9_pre.reasons.front().gate == "G9");

    filelist_error = "路径不可判定: /x";
    add_torrent(store, "FILE", "stoppedUP", 0.0);
    module.set_filelist_checker([&](const auto_qb::contracts::Torrent&) { return filelist_error; });
    const auto file_pre = module.skip_check_precheck("FILE");
    CHECK(file_pre.cls == kGateBlocked);
    CHECK(file_pre.reasons.front().gate == "filelist");
    CHECK(file_pre.reasons.front().text.find("fs.path_map") != std::string::npos);
    module.set_filelist_checker({});
    filelist_error.reset();

    // Dedup same-day, busy and write-pending/relocating guards are zero-write.
    auto state = module.state();
    state.skip_check_day["DEDUP"] = fake_date;
    module.set_state(state);
    add_torrent(store, "DEDUP", "stoppedUP", 0.0);
    const auto dedup_out = module.skip_check("DEDUP");
    CHECK(dedup_out.skipped);
    CHECK(dedup_out.result.find("跨规则去重") != std::string::npos);
    CHECK_EQ(ops.counts.delete_calls + ops.counts.add_calls, 0);
    state = module.state();
    state.skip_check_day.clear();
    module.set_state(state);

    module.set_protection_providers([](const std::string&) { return true; }, [](const std::string&) { return false; });
    CHECK(module.skip_check("OK").skipped);
    module.set_protection_providers([](const std::string&) { return false; }, [](const std::string&) { return true; });
    CHECK(module.skip_check("OK").skipped);
    module.set_protection_providers({}, {});
    CHECK_EQ(ops.counts.delete_calls, 0);

    // Full phase machine through submit + advance_due: at most one write and one existence read per step.
    add_torrent(store, "FLOW", "stoppedUP", 0.0, {"keep"}, "Cat", 1.5, 120, 60);
    const auto pending = module.submit_skip("FLOW", SkipCheckRequest{"web", true, true, false, false});
    CHECK(pending.ok);
    CHECK(pending.phase == "preparing");
    CHECK_EQ(ops.counts.export_calls, 0);
    auto before = ops.counts;
    CHECK_EQ(module.advance_due(50, 1), static_cast<std::size_t>(1));  // preparing: export + backup
    CHECK_EQ(ops.counts.export_calls, before.export_calls + 1);
    CHECK_EQ(ops.counts.backup_calls, before.backup_calls + 1);
    CHECK_EQ(ops.counts.delete_calls, before.delete_calls);
    CHECK(module.state().skip_check_backup.at("FLOW") == "/backup/FLOW.torrent");
    before = ops.counts;
    CHECK_EQ(module.advance_due(50, 1), static_cast<std::size_t>(1));  // deleting: delete write
    CHECK_EQ(ops.counts.delete_calls, before.delete_calls + 1);
    CHECK_EQ(ops.counts.exists_calls, before.exists_calls);
    before = ops.counts;
    CHECK_EQ(module.advance_due(50, 1), static_cast<std::size_t>(1));  // gone: exists read
    CHECK_EQ(ops.counts.exists_calls, before.exists_calls + 1);
    CHECK_EQ(ops.counts.add_calls, before.add_calls);
    before = ops.counts;
    CHECK_EQ(module.advance_due(50, 1), static_cast<std::size_t>(1));  // adding: add write
    CHECK_EQ(ops.counts.add_calls, before.add_calls + 1);
    CHECK_EQ(ops.counts.exists_calls, before.exists_calls);
    CHECK(ops.last_readd.is_skip_checking);
    CHECK(ops.last_readd.is_stopped);
    CHECK(ops.last_readd.save_path == "/dl");
    CHECK(ops.last_readd.category == "Cat");
    CHECK(ops.last_readd.tags == std::vector<std::string>({"keep"}));
    CHECK(ops.last_readd.content_layout == "Original");
    CHECK_EQ(ops.last_readd.ratio_limit, 1.5);
    CHECK_EQ(ops.last_readd.seeding_time_limit, 120);
    CHECK_EQ(ops.last_readd.inactive_seeding_time_limit, 60);
    before = ops.counts;
    CHECK_EQ(module.advance_due(50, 1), static_cast<std::size_t>(1));  // appeared: exists read
    CHECK_EQ(ops.counts.exists_calls, before.exists_calls + 1);
    CHECK(!module.result_for("FLOW").has_value());
    before = ops.counts;
    CHECK_EQ(module.advance_due(50, 1), static_cast<std::size_t>(1));  // finishing
    CHECK_EQ(ops.counts.add_tags_calls, before.add_tags_calls + 1);
    CHECK(ops.added_tags["FLOW"].contains("zSkipChecked"));
    CHECK_EQ(ops.counts.start_calls, before.start_calls + 1);
    CHECK_EQ(ops.counts.remove_backup_calls, before.remove_backup_calls + 1);
    CHECK(module.result_for("FLOW").has_value());
    CHECK(module.result_for("FLOW")->ok);
    CHECK(module.result_for("FLOW")->phase == "done");
    CHECK(module.result_for("FLOW")->result == "skip-checking 跳检完成并自动开始");
    CHECK(module.state().skip_check_day.at("FLOW") == fake_date);
    CHECK(!module.state().skip_check_backup.contains("FLOW"));
    CHECK_EQ(module.advance_due(), static_cast<std::size_t>(0));

    // Forced G5 completes synchronously; second same-day attempt is dedup blocked.
    const auto chk_out = module.skip_check("CHK", SkipCheckRequest{"rule", false, true, true, false});
    CHECK(chk_out.ok);
    CHECK(chk_out.phase == "done");
    const auto chk_again = module.skip_check("CHK");
    CHECK(chk_again.skipped);
    CHECK(chk_again.result.find("跨规则去重") != std::string::npos);

    // Failure paths: backup failure never deletes; delete failure clears backup; GONE failure keeps backup.
    add_torrent(store, "BF", "stoppedUP", 0.0);
    FakeOps backup_ops;
    backup_ops.fail_backup = true;
    OpsModule backup_module([&] { return config; }, store, backup_ops);
    const auto bf_out = backup_module.skip_check("BF");
    CHECK(!bf_out.ok);
    CHECK(bf_out.error.find("备份 .torrent 失败") != std::string::npos);
    CHECK_EQ(backup_ops.counts.delete_calls, 0);
    CHECK(!backup_module.state().skip_check_backup.contains("BF"));

    add_torrent(store, "DF", "stoppedUP", 0.0);
    FakeOps delete_ops;
    delete_ops.fail_delete = true;
    OpsModule delete_module([&] { return config; }, store, delete_ops);
    const auto df_out = delete_module.skip_check("DF");
    CHECK(!df_out.ok);
    CHECK(df_out.error.find("删除种子失败") != std::string::npos);
    CHECK(delete_ops.counts.delete_calls == 1);
    CHECK(delete_ops.counts.remove_backup_calls >= 1);  // live + non-GONE clears backup
    CHECK(!delete_module.state().skip_check_backup.contains("DF"));

    add_torrent(store, "GONEFAIL", "stoppedUP", 0.0);
    FakeOps gone_ops;
    gone_ops.force_exists = true;  // delete never appears to land
    OpsModule gone_module([&] { return config; }, store, gone_ops);
    double gone_now = 2000.0;
    gone_module.set_clock([&] { return gone_now; });
    gone_module.set_date_provider([&] { return fake_date; });
    gone_module.set_sleep([&](double s) { gone_now += s; });
    const auto gf_out = gone_module.skip_check("GONEFAIL");
    CHECK(!gf_out.ok);
    CHECK(gf_out.error.find("删除可能仍会异步落地") != std::string::npos);
    CHECK(gone_module.state().skip_check_backup.at("GONEFAIL") == "/backup/GONEFAIL.torrent");
    CHECK_EQ(gone_ops.counts.delete_calls, 6);  // initial delete + five idempotent retry deletes

    add_torrent(store, "ADDFAIL", "stoppedUP", 0.0);
    FakeOps add_ops;
    add_ops.fail_add = true;
    OpsModule add_module([&] { return config; }, store, add_ops);
    const auto af_out = add_module.skip_check("ADDFAIL");
    CHECK(!af_out.ok);
    CHECK(af_out.error.find("重加种子失败") != std::string::npos);
    CHECK(add_module.state().skip_check_backup.contains("ADDFAIL"));  // non-live keeps backup
    CHECK_EQ(add_ops.counts.add_calls, 1);

    // F13: add_tags 失败/抛异常不改变跳检成功结论，不重复删除/加种，日期与备份按现行语义更新。
    for (int variant = 0; variant < 2; ++variant) {
        const std::string hash = variant == 0 ? "TAGFAIL" : "TAGTHROW";
        add_torrent(store, hash, "stoppedUP", 0.0);
        FakeOps tag_ops;
        if (variant == 0) tag_ops.fail_add_tags = true;
        else tag_ops.throw_add_tags = true;
        OpsModule tag_module([&] { return config; }, store, tag_ops);
        double tag_now = 3000.0;
        tag_module.set_clock([&] { return tag_now; });
        tag_module.set_date_provider([&] { return fake_date; });
        tag_module.set_sleep([&](double s) { tag_now += s; });
        const auto tag_out = tag_module.skip_check(hash, SkipCheckRequest{"web", true, true, false, false});
        CHECK(tag_out.ok);
        CHECK_EQ(tag_out.phase, std::string("done"));
        CHECK(tag_out.result.find("自动开始") != std::string::npos);
        CHECK_EQ(tag_ops.counts.add_tags_calls, 1);
        CHECK_EQ(tag_ops.counts.start_calls, 1);
        CHECK_EQ(tag_ops.counts.delete_calls, 1);
        CHECK_EQ(tag_ops.counts.add_calls, 1);
        CHECK_EQ(tag_ops.counts.remove_backup_calls, 1);
        CHECK(tag_ops.added_tags[hash].contains("zSkipChecked"));
        CHECK_EQ(tag_module.state().skip_check_day.at(hash), fake_date);
        CHECK(!tag_module.state().skip_check_backup.contains(hash));
        CHECK(tag_out.backup.empty());
        CHECK(tag_module.result_for(hash).has_value());
    }

    // F14: 自动开始失败 → 失败终态；备份清理，skip 日期不标记完成。
    {
        add_torrent(store, "STARTFAIL", "stoppedUP", 0.0);
        FakeOps start_ops;
        start_ops.fail_start = true;
        OpsModule start_module([&] { return config; }, store, start_ops);
        double start_now = 3100.0;
        start_module.set_clock([&] { return start_now; });
        start_module.set_date_provider([&] { return fake_date; });
        start_module.set_sleep([&](double s) { start_now += s; });
        const auto out = start_module.skip_check("STARTFAIL", SkipCheckRequest{"web", true, true, false, false});
        CHECK(!out.ok);
        CHECK_EQ(out.phase, std::string("failed"));
        CHECK(out.error.find("自动开始失败") != std::string::npos);
        CHECK(out.backup.empty());
        CHECK(!start_module.state().skip_check_day.contains("STARTFAIL"));
        CHECK(!start_module.state().skip_check_backup.contains("STARTFAIL"));
        CHECK_EQ(start_ops.counts.start_calls, 1);
        CHECK_EQ(start_ops.counts.add_tags_calls, 1);
        CHECK_EQ(start_ops.counts.delete_calls, 1);
        CHECK_EQ(start_ops.counts.add_calls, 1);
        CHECK_EQ(start_ops.counts.remove_backup_calls, 1);
    }

    // F15: torrent_exists 在删除/重加阶段持续抛错重试到上限；异常后恢复可继续完成。
    {
        add_torrent(store, "GONETHR", "stoppedUP", 0.0);
        FakeOps gone_throw_ops;
        gone_throw_ops.throw_exists = true;
        OpsModule gone_throw_module([&] { return config; }, store, gone_throw_ops);
        double gnow = 3200.0;
        gone_throw_module.set_clock([&] { return gnow; });
        gone_throw_module.set_date_provider([&] { return fake_date; });
        gone_throw_module.set_sleep([&](double s) { gnow += s; });
        const auto out = gone_throw_module.skip_check("GONETHR");
        CHECK(!out.ok);
        CHECK_EQ(out.phase, std::string("failed"));
        CHECK(out.error.find("查询删除状态失败") != std::string::npos);
        CHECK_EQ(gone_throw_ops.counts.exists_calls, 7);  // 6 次重试 + fail_job 诊断读
        CHECK_EQ(gone_throw_ops.counts.delete_calls, 1);
        CHECK_EQ(gone_throw_ops.counts.add_calls, 0);
        CHECK_EQ(gone_throw_ops.counts.remove_backup_calls, 0);
        CHECK(gone_throw_module.state().skip_check_backup.contains("GONETHR"));
        CHECK(!gone_throw_module.state().skip_check_day.contains("GONETHR"));
        CHECK(gone_throw_module.result_for("GONETHR").has_value());
        CHECK_EQ(gone_throw_module.result_for("GONETHR")->phase, std::string("failed"));
    }
    {
        add_torrent(store, "APPEARTH", "stoppedUP", 0.0);
        FakeOps appear_ops;
        appear_ops.throw_exists_after_calls = 1;  // Gone 首次查询成功后，Appeared 起持续抛错
        OpsModule appear_module([&] { return config; }, store, appear_ops);
        double anow = 3300.0;
        appear_module.set_clock([&] { return anow; });
        appear_module.set_date_provider([&] { return fake_date; });
        appear_module.set_sleep([&](double s) { anow += s; });
        const auto out = appear_module.skip_check("APPEARTH");
        CHECK(!out.ok);
        CHECK_EQ(out.phase, std::string("failed"));
        CHECK(out.error.find("查询重加状态失败") != std::string::npos);
        CHECK_EQ(appear_ops.counts.exists_calls, 8);  // Gone 1 + Appeared 6 次重试 + 1 次诊断读
        CHECK_EQ(appear_ops.counts.delete_calls, 1);
        CHECK_EQ(appear_ops.counts.add_calls, 1);
        CHECK_EQ(appear_ops.counts.remove_backup_calls, 0);
        CHECK(appear_module.state().skip_check_backup.contains("APPEARTH"));
        CHECK(!appear_module.state().skip_check_day.contains("APPEARTH"));
        CHECK_EQ(appear_module.result_for("APPEARTH")->phase, std::string("failed"));
    }
    {
        add_torrent(store, "GONEREC", "stoppedUP", 0.0);
        FakeOps rec_ops;
        rec_ops.exists_throws_left = 2;  // Gone 两次异常后恢复
        OpsModule rec_module([&] { return config; }, store, rec_ops);
        double rnow = 3400.0;
        rec_module.set_clock([&] { return rnow; });
        rec_module.set_date_provider([&] { return fake_date; });
        rec_module.set_sleep([&](double s) { rnow += s; });
        const auto out = rec_module.skip_check("GONEREC");
        CHECK(out.ok);
        CHECK_EQ(out.phase, std::string("done"));
        CHECK_EQ(rec_ops.counts.exists_calls, 4);  // Gone 3 次（2 抛错 + 1 成功）+ Appeared 1 次
        CHECK_EQ(rec_ops.counts.delete_calls, 1);
        CHECK_EQ(rec_ops.counts.add_calls, 1);
        CHECK_EQ(rec_ops.counts.remove_backup_calls, 1);
        CHECK(!rec_module.state().skip_check_backup.contains("GONEREC"));
        CHECK_EQ(rec_module.state().skip_check_day.at("GONEREC"), fake_date);
    }

    // F7: 重复提交清掉旧结果，result_for 只反映当前轮或不存在。
    {
        add_torrent(store, "REPEAT", "stoppedUP", 0.0);
        FakeOps repeat_ops;
        OpsModule repeat_module([&] { return config; }, store, repeat_ops);
        double rep_now = 3500.0;
        repeat_module.set_clock([&] { return rep_now; });
        repeat_module.set_date_provider([&] { return fake_date; });
        repeat_module.set_sleep([&](double s) { rep_now += s; });
        const auto first = repeat_module.skip_check("REPEAT");
        CHECK(first.ok);
        CHECK(repeat_module.result_for("REPEAT").has_value());
        auto rstate = repeat_module.state();
        rstate.skip_check_day.erase("REPEAT");
        repeat_module.set_state(rstate);
        const auto second = repeat_module.submit_skip("REPEAT", SkipCheckRequest{"web", false, true, false, false});
        CHECK(second.ok);
        CHECK_EQ(second.phase, std::string("preparing"));
        CHECK(!repeat_module.result_for("REPEAT").has_value());
    }

    // Recheck protection state: daily counter, cooldown window and rule-only policy.
    CHECK_EQ(module.recheck_fail_count("R"), 0);
    CHECK_EQ(module.bump_recheck_fail("R"), 1);
    CHECK_EQ(module.bump_recheck_fail("R"), 2);
    CHECK_EQ(module.bump_recheck_fail("R"), 3);
    CHECK(module.self_recheck_failed_today("R"));
    auto allowed = module.check_recheck_allowed("rule", "R", 300.0, fake_now);
    CHECK(!allowed.allowed);
    CHECK(allowed.reason.find("上限") != std::string::npos);
    CHECK(module.check_recheck_allowed("web", "R", 300.0, fake_now).allowed);  // non-rule bypass

    module.record_recheck_cooldown("C", fake_now);
    CHECK(std::fabs(module.recheck_cooldown_remaining("C", 300.0, fake_now + 100.0) - 200.0) < 1e-9);
    allowed = module.check_recheck_allowed("rule", "C", 300.0, fake_now + 100.0);
    CHECK(!allowed.allowed);
    CHECK(allowed.reason.find("冷却中") != std::string::npos);
    CHECK(module.check_recheck_allowed("rule", "C", 300.0, fake_now + 300.0).allowed);
    module.record_recheck_cooldown("C", fake_now + 250.0);  // overwrite anchors latest failure
    CHECK(std::fabs(module.recheck_cooldown_remaining("C", 300.0, fake_now + 300.0) - 250.0) < 1e-9);
    module.clear_recheck_cooldown("C");
    CHECK(std::fabs(module.recheck_cooldown_remaining("C", 300.0, fake_now + 300.0)) < 1e-9);
    module.clear_recheck_cooldown("C");  // idempotent, never creates keys
    CHECK(!module.state().recheck_cooldowns.contains("C"));

    // recheck 提交门禁: 在途去重 / 快照 checking 互斥 / 规则源失败上限闸(web 源豁免)。
    add_torrent(store, "CHK2", "checkingDL", 0.0);
    add_torrent(store, "NORM", "stoppedUP", 0.0);
    const auto first_go = module.request_recheck("web", "NORM", 300.0);
    CHECK(first_go.decision == RecheckDecision::Allowed);
    CHECK(module.recheck_in_flight("NORM"));
    const auto dup = module.request_recheck("web", "NORM", 300.0);
    CHECK(dup.decision == RecheckDecision::SkippedInFlight);
    module.release_recheck("NORM");
    CHECK(!module.recheck_in_flight("NORM"));
    CHECK(module.request_recheck("web", "NORM", 300.0).decision == RecheckDecision::Allowed);
    module.release_recheck("NORM");
    CHECK(module.request_recheck("web", "CHK2", 300.0).decision == RecheckDecision::SkippedChecking);
    add_torrent(store, "RESUME", "checkingResumeData", 0.0);
    CHECK(module.request_recheck("web", "RESUME", 300.0).decision == RecheckDecision::SkippedChecking);
    module.bump_recheck_fail("BLOCK"); module.bump_recheck_fail("BLOCK"); module.bump_recheck_fail("BLOCK");
    CHECK(module.request_recheck("rule", "BLOCK", 300.0).decision == RecheckDecision::Blocked);
    CHECK(module.request_recheck("web", "BLOCK", 300.0).decision == RecheckDecision::Allowed);
    module.release_recheck("BLOCK");

    // OpsState 序列化/解析往返 + 切片重启恢复(对齐 transfer/fuse 持久化样板)。
    OpsState seed;
    seed.skip_check_day["H1"] = "2026-12-24";
    seed.skip_check_backup["H1"] = "/data/b.torrent";
    seed.recheck_fails["H2"] = {"2026-12-24", 2};
    seed.recheck_cooldowns["H3"] = 1000.0;
    CHECK(parse_ops_state(serialize_ops_state(seed)) == seed);
    CHECK(parse_ops_state("{broken").skip_check_day.empty());  // 损坏 JSON 容错回退空态
    MemoryOpsStateSlice mem;
    mem.set(seed);
    OpsModule restored([&] { return config; }, store, ops);
    restored.set_state_slice(mem);  // 从切片读回上次落盘状态
    CHECK(restored.state() == seed);

    fake_date = "2026-12-25";
    CHECK_EQ(module.recheck_fail_count("R"), 0);  // natural-day reset
    CHECK(module.check_recheck_allowed("rule", "R", 300.0, fake_now).allowed);

    // B2b: 终态回调 + 批量跳检聚合: 终态到达归桶 ok/failed, 全部落定 settled=true。
    {
        auto_qb::torrent_store::TorrentStore bstore;
        add_torrent(bstore, "BOK1", "stoppedUP", 0.0);
        add_torrent(bstore, "BFAIL", "stoppedUP", 0.0);
        FakeOps bops;
        bops.fail_hashes.insert("BFAIL");
        OpsModule bmodule([&] { return config; }, bstore, bops);
        double b_now = 5000.0;
        bmodule.set_clock([&] { return b_now; });
        bmodule.set_date_provider([&] { return fake_date; });
        bmodule.set_sleep([&](double s) { b_now += s; });

        CHECK(bmodule.submit_skip("BOK1", SkipCheckRequest{"web", true, true, false, false}).ok);
        CHECK(bmodule.submit_skip("BFAIL", SkipCheckRequest{"web", true, true, false, false}).ok);
        const std::string bulk_id = bmodule.register_skip_bulk({"BOK1", "BFAIL"});
        CHECK(!bulk_id.empty());
        const auto early = bmodule.skip_bulk(bulk_id);
        CHECK(early.has_value() && !early->settled && early->pending == 2u);

        for (int i = 0; i < 20; ++i) {
            bmodule.advance_due(50, 20);
            if (bmodule.result_for("BOK1").has_value() && bmodule.result_for("BFAIL").has_value()) break;
        }
        const auto summary = bmodule.skip_bulk(bulk_id);
        CHECK(summary.has_value() && summary->settled);
        CHECK_EQ(summary->ok, 1u);
        CHECK_EQ(summary->failed, 1u);
        CHECK_EQ(summary->pending, 0u);
    }

    return auto_qb::test::finish("ops");
}