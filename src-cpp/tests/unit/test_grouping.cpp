#include "test_framework.hpp"

#include <algorithm>
#include <atomic>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include "auto_qb/grouping/module.hpp"
#include "auto_qb/platform/fs.hpp"
#include "auto_qb/state_ledger/state.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"

namespace {

using auto_qb::contracts::ConfigView;
using auto_qb::contracts::GroupingConfigView;
using auto_qb::contracts::Torrent;
using auto_qb::contracts::TorrentFile;
using auto_qb::contracts::TorrentId;
using auto_qb::contracts::WriteReceipt;
using auto_qb::grouping::BulkGroupRequest;
using auto_qb::grouping::GroupKey;
using auto_qb::grouping::GroupingModule;
using auto_qb::grouping::MemoryGroupingStateSlice;
using auto_qb::grouping::MissingScanStatus;
using auto_qb::grouping::PathState;
using auto_qb::sync_pipeline::StageBoard;
class FakeQb : public auto_qb::contracts::QbReadPort {
public:
    auto_qb::contracts::SyncResult sync_maindata(std::int64_t, bool) override { return {}; }
    std::string webapi_version() override { return "2.11.4"; }
    std::vector<TorrentFile> torrents_files(const TorrentId& id) override {
        ++files_calls[id];
        if (failing.contains(id)) throw std::runtime_error("files endpoint failed");
        return files[id];
    }
    std::vector<auto_qb::contracts::TrackerEntry> torrents_trackers(const TorrentId&) override { return {}; }
    std::vector<Torrent> torrents_info() override { return {}; }
    std::map<std::string, std::vector<TorrentFile>> files;
    std::map<std::string, int> files_calls;
    std::set<std::string> failing;
};

struct RecordedWrite {
    std::string action;
    std::vector<TorrentId> hashes;
    std::vector<std::string> tags;
    std::string text;
    bool dry_run = false;
    bool delete_files = false;
};

class FakeWrites : public auto_qb::contracts::WriteActionsPort {
public:
    explicit FakeWrites(auto_qb::contracts::TorrentMutations* store = nullptr) : store_(store) {}
    WriteReceipt add_tags(const std::vector<TorrentId>& hashes, const std::vector<std::string>& tags,
                          bool dry_run) override {
        records.push_back({"add_tags", hashes, tags, "", dry_run, false});
        if (auto f = failure("add_tags"); f.has_value() && !dry_run) return *f;
        if (!dry_run && store_) store_->apply_add_tags(hashes, tags);
        return WriteReceipt{"ok", "add_tags", dry_run ? "dry_run" : ""};
    }
    WriteReceipt remove_tags(const std::vector<TorrentId>& hashes, const std::vector<std::string>& tags,
                             bool dry_run) override {
        records.push_back({"remove_tags", hashes, tags, "", dry_run, false});
        if (auto f = failure("remove_tags"); f.has_value() && !dry_run) return *f;
        if (!dry_run && store_) store_->apply_remove_tags(hashes, tags);
        return WriteReceipt{"ok", "remove_tags", dry_run ? "dry_run" : ""};
    }
    WriteReceipt delete_tags(const std::vector<std::string>& tags, bool dry_run) override {
        records.push_back({"delete_tags", {}, tags, "", dry_run, false});
        if (auto f = failure("delete_tags"); f.has_value() && !dry_run) return *f;
        if (!dry_run && store_) store_->apply_delete_tags(tags);
        return WriteReceipt{"ok", "delete_tags", dry_run ? "dry_run" : ""};
    }
    WriteReceipt create_category(const std::string& category, bool dry_run) override {
        records.push_back({"create_category", {}, {}, category, dry_run, false});
        if (auto f = failure("create_category"); f.has_value() && !dry_run) return *f;
        return WriteReceipt{"ok", "create_category", dry_run ? "dry_run" : ""};
    }
    WriteReceipt set_category(const std::vector<TorrentId>& hashes, const std::string& category,
                              bool dry_run) override {
        records.push_back({"set_category", hashes, {}, category, dry_run, false});
        if (auto f = failure("set_category"); f.has_value() && !dry_run) return *f;
        if (!dry_run && store_) store_->apply_set_category(hashes, category);
        return WriteReceipt{"ok", "set_category", dry_run ? "dry_run" : ""};
    }
    WriteReceipt pause_torrents(const std::vector<TorrentId>& hashes, bool dry_run) override {
        records.push_back({"pause", hashes, {}, "", dry_run, false});
        if (auto f = failure("pause"); f.has_value() && !dry_run) return *f;
        return WriteReceipt{"ok", "pause", dry_run ? "dry_run" : ""};
    }
    WriteReceipt resume_torrents(const std::vector<TorrentId>& hashes, bool dry_run) override {
        records.push_back({"resume", hashes, {}, "", dry_run, false});
        if (auto f = failure("resume"); f.has_value() && !dry_run) return *f;
        return WriteReceipt{"ok", "resume", dry_run ? "dry_run" : ""};
    }
    WriteReceipt set_location(const std::vector<TorrentId>& hashes, const std::string& location,
                              bool dry_run) override {
        records.push_back({"set_location", hashes, {}, location, dry_run, false});
        if (auto f = failure("set_location"); f.has_value() && !dry_run) return *f;
        return WriteReceipt{"ok", "set_location", dry_run ? "dry_run" : ""};
    }
    WriteReceipt delete_torrents(const std::vector<TorrentId>& hashes, bool delete_files, bool dry_run) override {
        records.push_back({"delete", hashes, {}, "", dry_run, delete_files});
        if (auto f = failure("delete"); f.has_value() && !dry_run) return *f;
        if (!dry_run && store_) store_->apply_remove(hashes);
        return WriteReceipt{"ok", "delete", dry_run ? "dry_run" : ""};
    }
    std::size_t actual_writes() const {
        return static_cast<std::size_t>(
            std::count_if(records.begin(), records.end(), [](const RecordedWrite& r) { return !r.dry_run; }));
    }
    std::size_t count(const std::string& action, bool only_actual = false) const {
        return static_cast<std::size_t>(std::count_if(records.begin(), records.end(),
                                                      [&](const RecordedWrite& r) {
                                                          return r.action == action &&
                                                                 (!only_actual || !r.dry_run);
                                                      }));
    }
    std::vector<RecordedWrite> records;
    std::map<std::string, WriteReceipt> failures;

private:
    std::optional<WriteReceipt> failure(const std::string& action) const {
        auto it = failures.find(action);
        if (it == failures.end()) return std::nullopt;
        return it->second;
    }
    auto_qb::contracts::TorrentMutations* store_ = nullptr;
};

class FakeMaintenance : public auto_qb::contracts::MaintenancePort {
public:
    explicit FakeMaintenance(auto_qb::contracts::TorrentMutations* store = nullptr) : store_(store) {}
    auto_qb::contracts::RuleActionOutcome run_action(const auto_qb::contracts::RuleActionRequest& request) override {
        requests.push_back(request);
        if (outcome.status == auto_qb::contracts::RuleActionStatus::Ok && store_ && request.action == "add_tags") {
            auto tag_it = request.params.find("tag");
            if (tag_it != request.params.end()) store_->apply_add_tags(request.list, {tag_it->second});
        }
        return outcome;
    }
    auto_qb::contracts::RuleActionOutcome outcome;
    std::vector<auto_qb::contracts::RuleActionRequest> requests;

private:
    auto_qb::contracts::TorrentMutations* store_ = nullptr;
};

Torrent make_torrent(const std::string& id, const std::string& save_path, const std::string& state = "stalledUP",
                     std::int64_t amount_left = 0, const std::string& name = "") {
    Torrent t;
    t.id = id;
    t.name = name.empty() ? id : name;
    t.save_path = save_path;
    t.state = state;
    t.amount_left = amount_left;
    return t;
}

void sync_torrents(auto_qb::torrent_store::TorrentStore& store, std::initializer_list<Torrent> torrents) {
    auto_qb::contracts::SyncResult result;
    result.full_update = true;
    for (const auto& t : torrents) result.torrents[t.id] = t.clone();
    store.apply_sync(result);
}

std::shared_ptr<ConfigView> config_with(GroupingConfigView grouping = {}) {
    auto cfg = std::make_shared<ConfigView>();
    cfg->grouping = std::move(grouping);
    return cfg;
}

std::vector<TorrentFile> fmap(std::initializer_list<std::pair<const char*, std::int64_t>> items) {
    std::vector<TorrentFile> out;
    int idx = 0;
    for (const auto& [name, size] : items) out.push_back(TorrentFile{idx++, name, size, 1.0, 1, true});
    return out;
}

std::map<std::string, std::int64_t> files_map(std::initializer_list<std::pair<const char*, std::int64_t>> items) {
    std::map<std::string, std::int64_t> out;
    for (const auto& [name, size] : items) out[name] = size;
    return out;
}

void write_file(const std::filesystem::path& path, std::size_t bytes) {
    std::ofstream out(path, std::ios::binary);
    std::string data(bytes, 'x');
    out.write(data.data(), static_cast<std::streamsize>(data.size()));
}

}  // namespace

int main() {
    const auto_qb::test::ScopedTempDir temp_root("auto_qb_test_grouping");

    // ---------- A. Key normalization, membership, size mismatch ----------
    {
        auto cfg = config_with();
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes(&store);
        FakeQb qb;
        sync_torrents(store, {make_torrent("H1", R"(R:\Downloads\Show)", "stalledUP", 0, "Show"),
                              make_torrent("H2", "R:/Downloads//Show", "stalledUP", 0, "Show"),
                              make_torrent("H3", "R:/Downloads/Show", "stalledUP", 0, "Show Extra")});
        qb.files["H1"] = fmap({{"ep01.mkv", 100}});
        qb.files["H2"] = fmap({{"ep01.mkv", 100}});
        qb.files["H3"] = fmap({{"ep02.mkv", 100}});
        GroupingModule mod(cfg, store, writes, &qb);
        mod.on_torrent_added({"H1", false});
        mod.on_torrent_added({"H2", false});
        mod.on_torrent_added({"H3", false});
        const GroupKey k1 = GroupingModule::group_key_of(R"(R:\Downloads\Show)", files_map({{"ep01.mkv", 100}}));
        CHECK_EQ(k1.save_path, std::string("R:/Downloads/Show"));
        CHECK_EQ(k1.files.size(), static_cast<std::size_t>(1));
        CHECK_EQ(GroupingModule::group_short_key(k1).size(), static_cast<std::size_t>(32));
        // Python group_key_fingerprint 同口径：blake2b-128(json.dumps(list(key))).
        CHECK_EQ(GroupingModule::group_short_key(k1), std::string("db2e8151d811607c1468121b78461caa"));
        CHECK_EQ(mod.groups().size(), static_cast<std::size_t>(2));
        CHECK(mod.key_of_member("H1") && *mod.key_of_member("H1") == k1);
        CHECK(mod.key_of_member("H2") && *mod.key_of_member("H2") == k1);
        auto view = mod.view();
        CHECK_EQ(view.stats.groups, static_cast<std::size_t>(2));
        CHECK_EQ(view.stats.members, static_cast<std::size_t>(3));
        CHECK_EQ(view.stats.assignments, static_cast<std::size_t>(3));
        CHECK_EQ(writes.actual_writes(), static_cast<std::size_t>(0));

        // Same key but differing cached size -> pause whole group.
        qb.files["H4"] = fmap({{"ep01.mkv", 200}});
        auto_qb::contracts::SyncResult h4_sync;
        h4_sync.torrents["H4"] = make_torrent("H4", "R:/Downloads/Show");
        store.apply_sync(h4_sync);
        mod.on_torrent_added({"H4", false});
        CHECK_EQ(mod.view().stats.size_mismatch_pauses, static_cast<std::size_t>(1));
        const auto pause_calls = writes.count("pause", true);
        CHECK_EQ(pause_calls, static_cast<std::size_t>(1));
        CHECK_EQ(writes.records.back().hashes.size(), static_cast<std::size_t>(3));
    }

    // ---------- A2. Board 相位驱动: 模块索引与真实 file_map 一致 ----------
    {
        auto cfg = config_with();
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes(&store);
        FakeQb qb;
        // 同目录同清单 → 并组; 同目录不同文件清单 → 不并组。
        sync_torrents(store, {
            make_torrent("A1", "R:/DL/Set", "stalledUP", 0, "Set"),
            make_torrent("A2", "R:/DL/Set", "stalledUP", 0, "Set"),
            make_torrent("B1", "R:/DL/Set", "stalledUP", 0, "Set"),
            make_torrent("B2", "R:/DL/Set", "stalledUP", 0, "Set")});
        qb.files["A1"] = fmap({{"a/ep01.mkv", 100}, {"a/ep02.mkv", 100}});
        qb.files["A2"] = fmap({{"a/ep01.mkv", 100}, {"a/ep02.mkv", 100}});
        qb.files["B1"] = fmap({{"b/ep01.mkv", 200}});
        qb.files["B2"] = fmap({{"b/ep01.mkv", 200}});

        StageBoard board;
        GroupingModule mod(cfg, store, writes, &qb);
        board.subscribe(mod);
        board.emit_transitions({"A1", "A2", "B1", "B2"});
        for (const auto& id : {"A1", "A2", "B1", "B2"}) board.emit_torrent_added(id, false);
        board.emit_post();

        const auto ka = mod.key_of_member("A1");
        const auto ka2 = mod.key_of_member("A2");
        const auto kb = mod.key_of_member("B1");
        const auto kb2 = mod.key_of_member("B2");
        CHECK(ka && ka2 && kb && kb2);
        CHECK(*ka == *ka2);
        CHECK(*kb == *kb2);
        CHECK(*ka != *kb);
        const std::set<TorrentId> expect_a{"A1", "A2"};
        const std::set<TorrentId> expect_b{"B1", "B2"};
        const auto amem = mod.members_of_key(*ka);
        const std::set<TorrentId> amem_set(amem.begin(), amem.end());
        CHECK(amem_set == expect_a);
        const auto bmem = mod.members_of_key(*kb);
        const std::set<TorrentId> bmem_set(bmem.begin(), bmem.end());
        CHECK(bmem_set == expect_b);
    }

    // ---------- B. Explicit group/leave override and GroupingPort dispatch ----------
    {
        auto cfg = config_with();
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes(&store);
        FakeQb qb;
        sync_torrents(store, {make_torrent("H1", "A:/auto/Show"), make_torrent("H2", "A:/other/Show")});
        qb.files["H1"] = fmap({{"ep01.mkv", 100}});
        qb.files["H2"] = fmap({{"ep01.mkv", 100}});
        GroupingModule mod(cfg, store, writes, &qb);
        mod.on_torrent_added({"H1", false});
        auto before = mod.key_of_member("H1");
        CHECK(before.has_value());

        GroupKey manual{{"Z:/Manual/Show"}, {"manual.mkv"}};
        CHECK(mod.explicit_group("H1", manual, files_map({{"manual.mkv", 10}})));
        CHECK(mod.key_of_member("H1") && *mod.key_of_member("H1") == manual);
        CHECK(!mod.groups().contains(*before));  // old group dissolved
        CHECK(mod.view().groups[0].explicit_only);
        CHECK_EQ(mod.view().stats.explicit_groups, static_cast<std::size_t>(1));
        const auto assignments_before = mod.view().stats.assignments;
        CHECK(mod.assign_torrent("H1", files_map({{"ep01.mkv", 100}}), false));
        CHECK(mod.key_of_member("H1") && *mod.key_of_member("H1") == manual);
        CHECK_EQ(mod.view().stats.assignments, assignments_before);

        auto_qb::contracts::RuleActionRequest leave;
        leave.action = "ungroup";
        leave.hash = "H1";
        const auto leave_outcome = mod.run_action(leave);
        CHECK(leave_outcome.status == auto_qb::contracts::RuleActionStatus::Ok);
        CHECK(!mod.key_of_member("H1").has_value());
        CHECK(mod.groups().empty());
        CHECK_EQ(mod.view().stats.explicit_leaves, static_cast<std::size_t>(1));

        auto_qb::contracts::RuleActionRequest leave_again;
        leave_again.action = "leave_group";
        leave_again.hash = "H1";
        CHECK(mod.run_action(leave_again).status == auto_qb::contracts::RuleActionStatus::Skipped);

        auto_qb::contracts::RuleActionRequest explicit_req;
        explicit_req.action = "group";
        explicit_req.hash = "H2";
        explicit_req.params["save_path"] = "M:/Explicit/Set";
        explicit_req.list = {"x.mkv"};
        const auto explicit_outcome = mod.run_action(explicit_req);
        CHECK(explicit_outcome.status == auto_qb::contracts::RuleActionStatus::Ok);
        CHECK(mod.key_of_member("H2").has_value());
        CHECK_EQ(mod.key_of_member("H2")->save_path, std::string("M:/Explicit/Set"));

        auto_qb::contracts::RuleActionRequest unknown;
        unknown.action = "no_such_grouping_action";
        unknown.hash = "H2";
        CHECK(mod.run_action(unknown).status == auto_qb::contracts::RuleActionStatus::Unsupported);
    }

    // ---------- C. Expansion, partial-group gate, bulk dispatch, dry-run zero write ----------
    {
        auto cfg = config_with();
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes;
        FakeQb qb;
        sync_torrents(store, {
            make_torrent("A1", "D:/A", "stalledUP", 0, "Show A"),
            make_torrent("A2", "D:/A", "stalledUP", 0, "Show A"),
            make_torrent("B1", "D:/B", "stalledUP", 0, "Show B"),
            make_torrent("B2", "D:/B", "stalledUP", 0, "Show B"),
        });
        qb.files["A1"] = fmap({{"a.mkv", 10}});
        qb.files["A2"] = fmap({{"a.mkv", 10}});
        qb.files["B1"] = fmap({{"b.mkv", 20}});
        qb.files["B2"] = fmap({{"b.mkv", 20}});
        GroupingModule mod(cfg, store, writes, &qb);
        mod.on_torrent_added({"A1", false});
        mod.on_torrent_added({"A2", false});
        mod.on_torrent_added({"B1", false});
        mod.on_torrent_added({"B2", false});
        const GroupKey key_a = *mod.key_of_member("A1");
        const GroupKey key_b = *mod.key_of_member("B1");

        const auto exp = mod.expand_group_keys({key_a}, {"A1", "MISSING_HASH"});
        CHECK_EQ(exp.hashes.size(), static_cast<std::size_t>(2));
        CHECK_EQ(exp.missing_hashes, static_cast<std::size_t>(1));
        const auto exp_missing = mod.expand_group_keys({GroupKey{"N:/none", {"none.mkv"}}}, {});
        CHECK_EQ(exp_missing.missing_groups.size(), static_cast<std::size_t>(1));

        const auto partials = mod.partial_groups_of({"A1"});
        CHECK_EQ(partials.size(), static_cast<std::size_t>(1));
        if (!partials.empty()) {
            CHECK_EQ(partials[0].name, std::string("Show A"));
            CHECK_EQ(partials[0].gap, static_cast<std::size_t>(1));
        }
        CHECK(mod.partial_groups_of({"A1", "A2", "B1"}).size() == 1);
        CHECK(mod.partial_groups_of({"A1", "A2", "B1", "B2"}).empty());

        // delete_files without whole group -> conservative hard reject, zero write.
        BulkGroupRequest del_partial;
        del_partial.action = BulkGroupRequest::Action::Delete;
        del_partial.delete_files = true;
        del_partial.hashes = {"A1"};
        const auto del_reject = mod.execute_bulk(del_partial);
        CHECK(!del_reject.ok);
        CHECK_EQ(del_reject.status, std::string("rejected"));
        CHECK_EQ(del_reject.code, std::string("partial_group"));
        CHECK(del_reject.message.find("辅种组「Show A」还有 1 个成员未包含") != std::string::npos);
        CHECK(del_reject.message.find("删除文件会破坏它们共享的文件(不可逆)") != std::string::npos);
        CHECK(del_reject.message.find("请改选整组后重试") != std::string::npos);
        CHECK_EQ(writes.actual_writes(), static_cast<std::size_t>(0));
        CHECK_EQ(mod.view().stats.bulk_rejected, static_cast<std::size_t>(1));

        // torrent-only delete does not require whole group.
        BulkGroupRequest del_only = del_partial;
        del_only.delete_files = false;
        const auto del_ok = mod.execute_bulk(del_only);
        CHECK(del_ok.ok);
        CHECK_EQ(writes.count("delete", true), static_cast<std::size_t>(1));
        CHECK_EQ(writes.records.back().hashes.size(), static_cast<std::size_t>(1));

        // location: partial without confirm rejected, confirm allows; gate is independent of qB write.
        BulkGroupRequest loc_partial;
        loc_partial.action = BulkGroupRequest::Action::SetLocation;
        loc_partial.hashes = {"A1"};
        loc_partial.location = "E:/Moved";
        const auto loc_reject = mod.execute_bulk(loc_partial);
        CHECK(!loc_reject.ok);
        CHECK_EQ(loc_reject.code, std::string("partial_group"));
        CHECK(loc_reject.message.find("移动位置会破坏它们共享的文件路径") != std::string::npos);
        CHECK_EQ(writes.count("set_location", true), static_cast<std::size_t>(0));
        // Independent second authorization: relocate_armed=true alone also allows.
        loc_partial.relocate_armed = true;
        const auto loc_armed = mod.execute_bulk(loc_partial);
        CHECK(loc_armed.ok);
        CHECK(loc_armed.status == "ok");
        CHECK_EQ(writes.count("set_location", true), static_cast<std::size_t>(1));
        // confirm=true alone also allows (OR, not AND).
        loc_partial.relocate_armed = false;
        loc_partial.confirm = true;
        const auto loc_ok = mod.execute_bulk(loc_partial);
        CHECK(loc_ok.ok);
        CHECK_EQ(writes.count("set_location", true), static_cast<std::size_t>(2));

        // Whole group expansion + dedup explicit hash -> exactly two hashes in write port.
        BulkGroupRequest pause_group;
        pause_group.action = BulkGroupRequest::Action::Pause;
        pause_group.group_keys = {key_a};
        pause_group.hashes = {"A1", "A1"};
        const auto pause_ok = mod.execute_bulk(pause_group);
        CHECK(pause_ok.ok);
        CHECK_EQ(pause_ok.expanded_hashes.size(), static_cast<std::size_t>(2));
        CHECK_EQ(writes.count("pause", true), static_cast<std::size_t>(1));
        CHECK(writes.records.back().hashes == std::vector<TorrentId>({"A1", "A2"}));

        // Other bulk actions dispatch through dedicated WriteActions methods.
        BulkGroupRequest tag_req;
        tag_req.action = BulkGroupRequest::Action::AddTags;
        tag_req.group_keys = {key_b};
        tag_req.tags = {"bulk"};
        CHECK(mod.execute_bulk(tag_req).ok);
        CHECK_EQ(writes.count("add_tags", true), static_cast<std::size_t>(1));
        BulkGroupRequest cat_req;
        cat_req.action = BulkGroupRequest::Action::SetCategory;
        cat_req.group_keys = {key_b};
        cat_req.category = "Anime";
        CHECK(mod.execute_bulk(cat_req).ok);
        CHECK_EQ(writes.count("set_category", true), static_cast<std::size_t>(1));

        // dry-run: port receives dry_run=true and performs zero actual writes.
        const auto writes_before = writes.actual_writes();
        const auto tags_before = store.snapshot()->at("A1")->tags;
        const auto category_before = store.snapshot()->at("A1")->category;
        BulkGroupRequest dry_req;
        dry_req.action = BulkGroupRequest::Action::Resume;
        dry_req.group_keys = {key_a};
        dry_req.dry_run = true;
        const auto dry_result = mod.execute_bulk(dry_req);
        CHECK(dry_result.ok);
        CHECK_EQ(writes.actual_writes(), writes_before);
        CHECK(!writes.records.empty() && writes.records.back().dry_run);
        CHECK(store.snapshot()->at("A1")->tags == tags_before);
        CHECK_EQ(store.snapshot()->at("A1")->category, category_before);
        CHECK_EQ(mod.view().stats.bulk_dry_runs, static_cast<std::size_t>(1));
        CHECK_EQ(mod.view().recent_actions.size(), static_cast<std::size_t>(9));
    }

    // ---------- D. Missing-file conservative gate: healthy/missing/undetermined/dry-run ----------
    const auto healthy_dir = temp_root / "healthy";
    const auto missing_dir = temp_root / "missing";
    const auto mismatch_dir = temp_root / "mismatch";
    std::filesystem::create_directories(healthy_dir);
    std::filesystem::create_directories(missing_dir);
    std::filesystem::create_directories(mismatch_dir);
    write_file(healthy_dir / "video.mkv", 10);
    write_file(mismatch_dir / "video.mkv", 11);
    {
        auto cfg = config_with();
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes(&store);
        FakeQb qb;
        sync_torrents(store, {make_torrent("H1", healthy_dir.string()), make_torrent("H2", healthy_dir.string()),
                              make_torrent("M1", missing_dir.string()), make_torrent("M2", missing_dir.string()),
                              make_torrent("S1", mismatch_dir.string()), make_torrent("S2", mismatch_dir.string())});
        qb.files["H1"] = fmap({{"video.mkv", 10}});
        qb.files["H2"] = fmap({{"video.mkv", 10}});
        qb.files["M1"] = fmap({{"video.mkv", 10}});
        qb.files["M2"] = fmap({{"video.mkv", 10}});
        qb.files["S1"] = fmap({{"video.mkv", 10}});
        qb.files["S2"] = fmap({{"video.mkv", 10}});
        GroupingModule mod(cfg, store, writes, &qb);
        for (const auto& id : {"H1", "H2", "M1", "M2", "S1", "S2"}) mod.on_torrent_added({id, false});
        const GroupKey healthy_key = *mod.key_of_member("H1");
        const GroupKey missing_key = *mod.key_of_member("M1");
        const GroupKey mismatch_key = *mod.key_of_member("S1");

        mod.begin_round();
        const auto healthy = mod.scan_group_missing(healthy_key, false);
        CHECK(healthy.status == MissingScanStatus::Healthy);
        CHECK(!healthy.missing);
        CHECK_EQ(writes.actual_writes(), static_cast<std::size_t>(0));
        // Same round second trigger -> deduplicated.
        CHECK(mod.scan_group_missing(healthy_key, false).status == MissingScanStatus::Deduplicated);

        mod.begin_round();
        const auto missing = mod.scan_group_missing(missing_key, false);
        CHECK(missing.status == MissingScanStatus::MissingActioned);
        CHECK(missing.missing);
        CHECK_EQ(writes.count("pause", true), static_cast<std::size_t>(1));
        CHECK_EQ(writes.count("add_tags", true), static_cast<std::size_t>(1));
        CHECK(writes.records.back().tags == std::vector<std::string>({"MISSING"}));
        CHECK(store.snapshot()->at("M1")->tags.contains("MISSING"));
        CHECK_EQ(mod.view().stats.missing_pauses, static_cast<std::size_t>(1));

        mod.begin_round();
        const auto mismatch = mod.scan_group_missing(mismatch_key, false);
        CHECK(mismatch.status == MissingScanStatus::MissingActioned);
        CHECK(mismatch.size_mismatch);
        CHECK_EQ(store.snapshot()->at("S1")->tags.contains("MISSING"), true);

        // Undetermined probe -> conservative skip: no pause/tag, no transitional state.
        mod.begin_round();
        mod.set_path_probe([](const std::string&) { return PathState::Undetermined; });
        const auto writes_before_undetermined = writes.actual_writes();
        const auto undetermined = mod.scan_group_missing(healthy_key, false);
        CHECK(undetermined.status == MissingScanStatus::Undetermined);
        CHECK_EQ(writes.actual_writes(), writes_before_undetermined);
        mod.set_path_probe({});

        // Dry-run on another missing group: reports missing, zero write and zero state mutation.
        MemoryGroupingStateSlice slice;
        GroupingModule dry_mod(cfg, store, writes, &qb);
        dry_mod.set_state_slice(slice);
        dry_mod.explicit_group("M1", missing_key, files_map({{"video.mkv", 10}}));
        dry_mod.explicit_group("M2", missing_key, files_map({{"video.mkv", 10}}));
        dry_mod.begin_round();
        const auto writes_before = writes.actual_writes();
        const auto dry_missing = dry_mod.scan_group_missing(missing_key, true);
        CHECK(dry_missing.status == MissingScanStatus::MissingActioned);
        CHECK(dry_missing.missing);
        CHECK_EQ(writes.actual_writes(), writes_before);
        CHECK(slice.peek().transitional_missing_skips.empty());

        // No representative (downloading-only group) does not consume the round dedup slot.
        auto cfg_no_rep = config_with();
        auto_qb::torrent_store::TorrentStore store2;
        FakeWrites writes2;
        sync_torrents(store2, {make_torrent("D1", missing_dir.string(), "downloading", 100),
                               make_torrent("D2", missing_dir.string(), "downloading", 100)});
        FakeQb qb2;
        qb2.files["D1"] = fmap({{"video.mkv", 10}});
        qb2.files["D2"] = fmap({{"video.mkv", 10}});
        GroupingModule no_rep(cfg_no_rep, store2, writes2, &qb2);
        no_rep.on_torrent_added({"D1", false});
        no_rep.on_torrent_added({"D2", false});
        const GroupKey dl_key = *no_rep.key_of_member("D1");
        no_rep.begin_round();
        CHECK(no_rep.scan_group_missing(dl_key, false).status == MissingScanStatus::NoRepresentative);
        sync_torrents(store2, {make_torrent("D1", missing_dir.string(), "stalledUP", 0),
                               make_torrent("D2", missing_dir.string(), "downloading", 100)});
        CHECK(no_rep.scan_group_missing(dl_key, false).status == MissingScanStatus::MissingActioned);

        // check_missing_files=false disables scan entirely.
        GroupingConfigView off;
        off.check_missing_files = false;
        auto cfg_off = config_with(off);
        auto_qb::torrent_store::TorrentStore store3;
        FakeWrites writes3;
        sync_torrents(store3, {make_torrent("O1", missing_dir.string()), make_torrent("O2", missing_dir.string())});
        GroupingModule off_mod(cfg_off, store3, writes3, &qb);
        off_mod.explicit_group("O1", missing_key, files_map({{"video.mkv", 10}}));
        off_mod.explicit_group("O2", missing_key, files_map({{"video.mkv", 10}}));
        off_mod.begin_round();
        CHECK(off_mod.scan_group_missing(missing_key, false).status == MissingScanStatus::Disabled);
        CHECK_EQ(writes3.actual_writes(), static_cast<std::size_t>(0));
    }

    // ---------- E. Transitional skip limit + persisted state round-trip ----------
    const auto transitional_dir = temp_root / "transitional";
    std::filesystem::create_directories(transitional_dir);
    write_file(transitional_dir / "video.mkv.!qB", 10);
    {
        auto cfg = config_with();
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes(&store);
        FakeQb qb;
        sync_torrents(store, {make_torrent("T1", transitional_dir.string()),
                              make_torrent("T2", transitional_dir.string())});
        qb.files["T1"] = fmap({{"video.mkv", 10}});
        qb.files["T2"] = fmap({{"video.mkv", 10}});
        MemoryGroupingStateSlice slice;
        GroupingModule mod(cfg, store, writes, &qb);
        mod.set_state_slice(slice);
        mod.on_torrent_added({"T1", false});
        mod.on_torrent_added({"T2", false});
        const GroupKey key = *mod.key_of_member("T1");
        const std::string short_key = GroupingModule::group_short_key(key);

        mod.begin_round();
        const auto first = mod.scan_group_missing(key, false);
        CHECK(first.status == MissingScanStatus::TransitionalDeferred);
        CHECK_EQ(first.skip_count, 1);
        CHECK_EQ(writes.actual_writes(), static_cast<std::size_t>(0));
        CHECK_EQ(slice.peek().transitional_missing_skips.at(short_key), 1);
        CHECK_EQ(mod.view().stats.transitional_deferred, static_cast<std::size_t>(1));

        mod.begin_round();
        const auto second = mod.scan_group_missing(key, false);
        CHECK(second.status == MissingScanStatus::TransitionalDeferred);
        CHECK_EQ(second.skip_count, 2);
        CHECK_EQ(slice.peek().transitional_missing_skips.at(short_key), 2);

        // New module restores consecutive count from the same state slice.
        GroupingModule restored(cfg, store, writes, &qb);
        restored.set_state_slice(slice);
        restored.explicit_group("T1", key, files_map({{"video.mkv", 10}}));
        restored.explicit_group("T2", key, files_map({{"video.mkv", 10}}));
        restored.begin_round();
        const auto third = restored.scan_group_missing(key, false);
        CHECK(third.status == MissingScanStatus::MissingActioned);
        CHECK(third.missing);
        CHECK(third.transitional);
        CHECK_EQ(third.skip_count, 3);
        CHECK_EQ(writes.count("pause", true), static_cast<std::size_t>(1));
        CHECK_EQ(writes.count("add_tags", true), static_cast<std::size_t>(1));
        CHECK_EQ(slice.peek().transitional_missing_skips.at(short_key), 3);

        // state ledger shard round-trip of the same key map (misc shard).
        const auto ledger_dir = temp_root / "ledger";
        std::filesystem::create_directories(ledger_dir);
        const auto state_file = ledger_dir / "state.json";
        {
            auto_qb::state_ledger::StateLedger ledger(state_file);
            CHECK(ledger.load());
            auto_qb::platform::Json skips = auto_qb::platform::Json::object();
            for (const auto& [k, v] : slice.peek().transitional_missing_skips) skips[k] = v;
            ledger.data()["transitional_missing_skips"] = skips;
            ledger.save();
        }
        {
            auto_qb::state_ledger::StateLedger reloaded(state_file);
            std::string error;
            CHECK(reloaded.load(&error));
            CHECK(reloaded.data().contains("transitional_missing_skips"));
            CHECK_EQ(reloaded.data()["transitional_missing_skips"][short_key].get<int>(), 3);
        }
    }

    // ---------- F. Transitional count reset on healthy scan / dissolve ----------
    {
        auto cfg = config_with();
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes(&store);
        FakeQb qb;
        sync_torrents(store, {make_torrent("T1", transitional_dir.string()),
                              make_torrent("T2", transitional_dir.string())});
        qb.files["T1"] = fmap({{"video.mkv", 10}});
        qb.files["T2"] = fmap({{"video.mkv", 10}});
        MemoryGroupingStateSlice slice;
        GroupingModule mod(cfg, store, writes, &qb);
        mod.set_state_slice(slice);
        mod.on_torrent_added({"T1", false});
        mod.on_torrent_added({"T2", false});
        const GroupKey key = *mod.key_of_member("T1");
        const std::string short_key = GroupingModule::group_short_key(key);
        mod.begin_round();
        CHECK(mod.scan_group_missing(key, false).status == MissingScanStatus::TransitionalDeferred);
        CHECK_EQ(slice.peek().transitional_missing_skips.at(short_key), 1);
        // Dissolving the group clears the skip count so same-content re-add starts from zero.
        CHECK(mod.explicit_leave("T1", false));
        CHECK(mod.explicit_leave("T2", false));
        CHECK(!slice.peek().transitional_missing_skips.contains(short_key));
        mod.explicit_group("T1", key, files_map({{"video.mkv", 10}}));
        mod.explicit_group("T2", key, files_map({{"video.mkv", 10}}));
        mod.begin_round();
        const auto restarted = mod.scan_group_missing(key, false);
        CHECK(restarted.status == MissingScanStatus::TransitionalDeferred);
        CHECK_EQ(restarted.skip_count, 1);
    }

    // ---------- G. State transitions and phase hooks ----------
    {
        auto cfg = config_with();
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes(&store);
        FakeQb qb;
        const auto trans_dir = temp_root / "trans";
        std::filesystem::create_directories(trans_dir);
        write_file(trans_dir / "video.mkv", 10);
        sync_torrents(store, {make_torrent("U1", trans_dir.string(), "uploading", 0),
                              make_torrent("U2", trans_dir.string(), "uploading", 0)});
        qb.files["U1"] = fmap({{"video.mkv", 10}});
        qb.files["U2"] = fmap({{"video.mkv", 10}});
        GroupingModule mod(cfg, store, writes, &qb);
        mod.on_torrent_added({"U1", false});
        mod.on_torrent_added({"U2", false});
        mod.on_post({});  // baseline state snapshot = uploading
        std::filesystem::remove(trans_dir / "video.mkv");
        sync_torrents(store, {make_torrent("U1", trans_dir.string(), "pausedUP", 0),
                              make_torrent("U2", trans_dir.string(), "uploading", 0)});
        auto_qb::contracts::Transitions transition;
        transition.ids = {"U1"};
        mod.on_transitions(transition);
        CHECK_EQ(writes.count("pause", true), static_cast<std::size_t>(1));
        CHECK_EQ(writes.count("add_tags", true), static_cast<std::size_t>(1));
        CHECK(store.snapshot()->at("U1")->tags.contains("MISSING"));

        // Downloading -> missingFiles transition also triggers; persistent errored does not retrigger.
        auto_qb::torrent_store::TorrentStore store2;
        FakeWrites writes2;
        sync_torrents(store2, {make_torrent("E1", trans_dir.string(), "downloading", 0),
                               make_torrent("E2", trans_dir.string(), "downloading", 0)});
        GroupingModule mod2(cfg, store2, writes2, &qb);
        mod2.explicit_group("E1", *mod.key_of_member("U1"), files_map({{"video.mkv", 10}}));
        mod2.explicit_group("E2", *mod.key_of_member("U1"), files_map({{"video.mkv", 10}}));
        sync_torrents(store2, {make_torrent("E1", trans_dir.string(), "missingFiles", 0),
                               make_torrent("E2", trans_dir.string(), "downloading", 0)});
        mod2.handle_state_transition("E1", "downloading", "missingFiles", false);
        CHECK_EQ(writes2.count("pause", true), static_cast<std::size_t>(1));
        writes2.records.clear();
        mod2.handle_state_transition("E1", "missingFiles", "missingFiles", false);
        CHECK_EQ(writes2.count("pause", true), static_cast<std::size_t>(0));
    }

    // ---------- H. Conflict scans + visible stats view ----------
    {
        auto cfg = config_with();
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes;
        FakeQb qb;
        sync_torrents(store, {
            make_torrent("D1", "D:/grp", "downloading", 100),
            make_torrent("D2", "D:/grp", "downloading", 100),
            make_torrent("X1", "D:/x", "stalledUP", 0),
            make_torrent("X2", "D:/x", "stalledUP", 0),
        });
        GroupingModule mod(cfg, store, writes, &qb);
        const GroupKey gdl = GroupingModule::group_key_of("D:/grp", files_map({{"a.mkv", 10}}));
        const GroupKey gx = GroupingModule::group_key_of("D:/x", files_map({{"b.mkv", 10}}));
        mod.explicit_group("D1", gdl, files_map({{"a.mkv", 10}}));
        mod.explicit_group("D2", gdl, files_map({{"a.mkv", 10}}));
        mod.check_download_conflicts(false);
        CHECK_EQ(mod.view().stats.download_conflicts, static_cast<std::size_t>(1));
        CHECK_EQ(writes.count("pause", true), static_cast<std::size_t>(1));
        CHECK(writes.records.back().hashes == std::vector<TorrentId>({"D1", "D2"}));
        mod.check_download_conflicts(false);  // warned dedup: no duplicate pause
        CHECK_EQ(writes.count("pause", true), static_cast<std::size_t>(1));

        // mixed conflict (one complete + one downloading)
        auto_qb::torrent_store::TorrentStore mixed_store;
        FakeWrites mixed_writes;
        sync_torrents(mixed_store, {make_torrent("C1", "D:/c", "stalledUP", 0),
                                    make_torrent("C2", "D:/c", "downloading", 50)});
        GroupingModule mixed_mod(cfg, mixed_store, mixed_writes, &qb);
        const GroupKey gc = GroupingModule::group_key_of("D:/c", files_map({{"c.mkv", 10}}));
        mixed_mod.explicit_group("C1", gc, files_map({{"c.mkv", 10}}));
        mixed_mod.explicit_group("C2", gc, files_map({{"c.mkv", 10}}));
        mixed_mod.check_download_conflicts(false);
        CHECK_EQ(mixed_mod.view().stats.download_conflicts, static_cast<std::size_t>(1));
        CHECK_EQ(mixed_writes.count("pause", true), static_cast<std::size_t>(1));

        // cross-group overlap: same physical file, different group keys -> pause only downloading side.
        GroupingConfigView cross_cfg;
        cross_cfg.cross_group_conflict_check = true;
        auto cfg_cross = config_with(cross_cfg);
        auto_qb::torrent_store::TorrentStore cross_store;
        FakeWrites cross_writes;
        sync_torrents(cross_store, {make_torrent("P1", "D:/share", "stalledUP", 0),
                                    make_torrent("P2", "D:/share", "stalledUP", 0),
                                    make_torrent("Q1", "D:/share", "downloading", 10),
                                    make_torrent("Q2", "D:/share", "downloading", 10)});
        GroupingModule cross_mod(cfg_cross, cross_store, cross_writes, &qb);
        const GroupKey gp = GroupingModule::group_key_of("D:/share", files_map({{"common.mkv", 10}, {"p.mkv", 10}}));
        const GroupKey gq = GroupingModule::group_key_of("D:/share", files_map({{"common.mkv", 10}, {"q.mkv", 10}}));
        cross_mod.explicit_group("P1", gp, files_map({{"common.mkv", 10}, {"p.mkv", 10}}));
        cross_mod.explicit_group("P2", gp, files_map({{"common.mkv", 10}, {"p.mkv", 10}}));
        cross_mod.explicit_group("Q1", gq, files_map({{"common.mkv", 10}, {"q.mkv", 10}}));
        cross_mod.explicit_group("Q2", gq, files_map({{"common.mkv", 10}, {"q.mkv", 10}}));
        cross_mod.check_cross_group_conflicts(false);
        CHECK_EQ(cross_mod.view().stats.cross_group_conflicts, static_cast<std::size_t>(1));
        CHECK_EQ(cross_writes.count("pause", true), static_cast<std::size_t>(1));
        CHECK(cross_writes.records.back().hashes == std::vector<TorrentId>({"Q1", "Q2"}));

        // cross-group off by default: zero detection.
        GroupingModule cross_off(cfg, cross_store, cross_writes, &qb);
        cross_off.explicit_group("P1", gp, files_map({{"common.mkv", 10}, {"p.mkv", 10}}));
        cross_off.explicit_group("Q1", gq, files_map({{"common.mkv", 10}, {"q.mkv", 10}}));
        cross_off.check_cross_group_conflicts(false);
        CHECK_EQ(cross_off.view().stats.cross_group_conflicts, static_cast<std::size_t>(0));
    }

    // ---------- I. Pending assignment compensation & save_path re-group ----------
    {
        auto cfg = config_with();
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes;
        FakeQb qb;
        sync_torrents(store, {make_torrent("R1", "D:/r")});
        qb.files["R1"] = fmap({{"r.mkv", 10}});
        qb.failing.insert("R1");
        GroupingModule mod(cfg, store, writes, &qb);
        mod.on_torrent_added({"R1", false});
        CHECK(mod.groups().empty());
        qb.failing.erase("R1");
        mod.on_post({});
        CHECK(mod.key_of_member("R1").has_value());

        sync_torrents(store, {make_torrent("R1", "D:/moved")});
        mod.on_post({});
        CHECK_EQ(mod.key_of_member("R1")->save_path, std::string("D:/moved"));
    }

    // ---------- J. Explicit action validation, filename normalization, real file sizes ----------
    {
        const auto explicit_dir = temp_root / "explicit";
        std::filesystem::create_directories(explicit_dir / "ep");
        write_file(explicit_dir / "ep" / "a.mkv", 100);
        auto cfg = config_with();
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes;
        FakeQb qb;
        sync_torrents(store, {make_torrent("G1", explicit_dir.string()),
                              make_torrent("G2", "D:/g2")});
        qb.files["G1"] = fmap({{"ep/a.mkv", 100}, {"extra.mkv", 999}});
        GroupingModule mod(cfg, store, writes, &qb);

        // F1: explicit action fetches real sizes from qB and filters to requested files.
        auto_qb::contracts::RuleActionRequest req1;
        req1.action = "group";
        req1.hash = "G1";
        req1.params["save_path"] = explicit_dir.string();
        req1.list = {R"(ep\a.mkv)"};
        const auto out1 = mod.run_action(req1);
        CHECK(out1.status == auto_qb::contracts::RuleActionStatus::Ok);
        CHECK(mod.key_of_member("G1").has_value());
        CHECK(mod.key_of_member("G1")->files == std::vector<std::string>({"ep/a.mkv"}));
        mod.begin_round();
        const auto known_scan = mod.scan_group_missing(*mod.key_of_member("G1"), false);
        CHECK(known_scan.status == MissingScanStatus::Healthy);
        CHECK(!known_scan.missing);
        CHECK_EQ(writes.actual_writes(), static_cast<std::size_t>(0));

        // F2: explicit filenames are path-normalized and deduplicated like auto grouping.
        auto_qb::contracts::RuleActionRequest req2;
        req2.action = "explicit_group";
        req2.hash = "G2";
        req2.params["save_path"] = R"(M:\Explicit\\Set)";
        req2.list = {R"(ep\a.mkv)", "ep/a.mkv", "ep//b.mkv", "ep/b.mkv"};
        const auto out2 = mod.run_action(req2);
        CHECK(out2.status == auto_qb::contracts::RuleActionStatus::Ok);
        CHECK(mod.key_of_member("G2").has_value());
        if (mod.key_of_member("G2")) {
            CHECK_EQ(mod.key_of_member("G2")->save_path, std::string("M:/Explicit/Set"));
            CHECK(mod.key_of_member("G2")->files == std::vector<std::string>({"ep/a.mkv", "ep/b.mkv"}));
        }

        // F1 unknown-size side: qB failure leaves sizes unknown and skips size comparison.
        auto_qb::torrent_store::TorrentStore unknown_store;
        FakeWrites unknown_writes;
        FakeQb unknown_qb;
        sync_torrents(unknown_store, {make_torrent("G3", explicit_dir.string())});
        unknown_qb.failing.insert("G3");
        GroupingModule unknown_mod(cfg, unknown_store, unknown_writes, &unknown_qb);
        auto_qb::contracts::RuleActionRequest unknown_req;
        unknown_req.action = "group";
        unknown_req.hash = "G3";
        unknown_req.params["save_path"] = explicit_dir.string();
        unknown_req.list = {"ep/a.mkv"};
        CHECK(unknown_mod.run_action(unknown_req).status == auto_qb::contracts::RuleActionStatus::Ok);
        unknown_mod.begin_round();
        const auto unknown_scan = unknown_mod.scan_group_missing(*unknown_mod.key_of_member("G3"), false);
        CHECK(unknown_scan.status == MissingScanStatus::Healthy);
        CHECK(!unknown_scan.size_mismatch);
        CHECK_EQ(unknown_writes.actual_writes(), static_cast<std::size_t>(0));

        // F7: invalid explicit request branches return Skipped with distinct messages and no side effects.
        auto_qb::torrent_store::TorrentStore invalid_store;
        FakeWrites invalid_writes;
        FakeQb invalid_qb;
        sync_torrents(invalid_store, {make_torrent("G4", "D:/g4")});
        GroupingModule invalid_mod(cfg, invalid_store, invalid_writes, &invalid_qb);
        const auto baseline_stats = invalid_mod.view().stats;

        auto_qb::contracts::RuleActionRequest no_path;
        no_path.action = "group";
        no_path.hash = "G4";
        no_path.list = {"x.mkv"};
        const auto no_path_out = invalid_mod.run_action(no_path);
        CHECK(no_path_out.status == auto_qb::contracts::RuleActionStatus::Skipped);
        CHECK_EQ(no_path_out.message, std::string("显式分组缺少 save_path"));

        auto_qb::contracts::RuleActionRequest empty_list;
        empty_list.action = "group";
        empty_list.hash = "G4";
        empty_list.params["save_path"] = "D:/g4";
        const auto empty_list_out = invalid_mod.run_action(empty_list);
        CHECK(empty_list_out.status == auto_qb::contracts::RuleActionStatus::Skipped);
        CHECK_EQ(empty_list_out.message, std::string("显式分组缺少文件列表"));

        auto_qb::contracts::RuleActionRequest empty_hash;
        empty_hash.action = "group";
        empty_hash.params["save_path"] = "D:/g4";
        empty_hash.list = {"x.mkv"};
        const auto empty_hash_out = invalid_mod.run_action(empty_hash);
        CHECK(empty_hash_out.status == auto_qb::contracts::RuleActionStatus::Skipped);
        CHECK_EQ(empty_hash_out.message, std::string("显式分组缺少 hash"));

        CHECK(invalid_mod.groups().empty());
        CHECK_EQ(invalid_mod.view().stats.explicit_groups, baseline_stats.explicit_groups);
        CHECK_EQ(invalid_mod.view().stats.assignments, baseline_stats.assignments);
        CHECK_EQ(invalid_writes.actual_writes(), static_cast<std::size_t>(0));
    }

    // ---------- K. Non-default missing_tag + MaintenancePort Ok/Unsupported/Failed semantics ----------
    {
        GroupingConfigView lost_cfg;
        lost_cfg.missing_tag = "LOST";
        auto cfg_lost = config_with(lost_cfg);
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes(&store);
        FakeQb qb;
        sync_torrents(store, {make_torrent("L1", missing_dir.string()),
                              make_torrent("L2", missing_dir.string())});
        qb.files["L1"] = fmap({{"video.mkv", 10}});
        qb.files["L2"] = fmap({{"video.mkv", 10}});
        GroupingModule mod(cfg_lost, store, writes, &qb);
        mod.on_torrent_added({"L1", false});
        mod.on_torrent_added({"L2", false});
        const GroupKey lost_key = *mod.key_of_member("L1");
        mod.begin_round();
        const auto lost_scan = mod.scan_group_missing(lost_key, false);
        CHECK(lost_scan.status == MissingScanStatus::MissingActioned);
        CHECK(lost_scan.missing);
        CHECK_EQ(writes.count("pause", true), static_cast<std::size_t>(1));
        CHECK_EQ(writes.count("add_tags", true), static_cast<std::size_t>(1));
        CHECK(writes.records.back().tags == std::vector<std::string>({"LOST"}));
        CHECK(store.snapshot()->at("L1")->tags.contains("LOST"));
        CHECK(!store.snapshot()->at("L1")->tags.contains("MISSING"));

        // Conflict exclusion uses configured missing_tag (LOST), not hard-coded MISSING.
        auto_qb::torrent_store::TorrentStore conflict_store;
        FakeWrites conflict_writes;
        auto complete_tagged = make_torrent("C1", "C:/c", "stalledUP", 0);
        complete_tagged.tags.insert("LOST");
        sync_torrents(conflict_store, {complete_tagged.clone(), make_torrent("C2", "C:/c", "downloading", 100)});
        GroupingModule conflict_mod(cfg_lost, conflict_store, conflict_writes, &qb);
        const GroupKey conflict_key = GroupingModule::group_key_of("C:/c", files_map({{"video.mkv", 10}}));
        conflict_mod.explicit_group("C1", conflict_key, files_map({{"video.mkv", 10}}));
        conflict_mod.explicit_group("C2", conflict_key, files_map({{"video.mkv", 10}}));
        conflict_mod.check_download_conflicts(false);
        CHECK_EQ(conflict_mod.view().stats.download_conflicts, static_cast<std::size_t>(0));
        CHECK_EQ(conflict_writes.actual_writes(), static_cast<std::size_t>(0));

        auto run_maint_case = [&](auto_qb::contracts::RuleActionStatus status, std::size_t direct_tags,
                                  bool expect_store_tag) {
            auto_qb::torrent_store::TorrentStore s;
            FakeWrites w(&s);
            FakeQb q;
            sync_torrents(s, {make_torrent("M1", missing_dir.string()),
                              make_torrent("M2", missing_dir.string())});
            q.files["M1"] = fmap({{"video.mkv", 10}});
            q.files["M2"] = fmap({{"video.mkv", 10}});
            FakeMaintenance maint(status == auto_qb::contracts::RuleActionStatus::Ok ? &s : nullptr);
            maint.outcome.status = status;
            maint.outcome.message = "maintenance boom";
            GroupingModule m(cfg_lost, s, w, &q, &maint);
            m.on_torrent_added({"M1", false});
            m.on_torrent_added({"M2", false});
            const GroupKey key = *m.key_of_member("M1");
            m.begin_round();
            const auto scan = m.scan_group_missing(key, false);
            CHECK(scan.status == MissingScanStatus::MissingActioned);
            CHECK_EQ(maint.requests.size(), static_cast<std::size_t>(1));
            if (!maint.requests.empty()) {
                const auto& request = maint.requests.front();
                CHECK_EQ(request.action, std::string("add_tags"));
                CHECK_EQ(request.params.at("tag"), std::string("LOST"));
                CHECK(request.list == std::vector<TorrentId>({"M1", "M2"}));
            }
            CHECK_EQ(w.count("pause", true), static_cast<std::size_t>(1));
            CHECK_EQ(w.count("add_tags", true), direct_tags);
            CHECK_EQ(s.snapshot()->at("M1")->tags.contains("LOST"), expect_store_tag);
        };
        // Supported + Ok: maintenance owns tagging, no direct duplicate write.
        run_maint_case(auto_qb::contracts::RuleActionStatus::Ok, 0, true);
        // Unsupported: fall back to direct WriteActions add_tags.
        run_maint_case(auto_qb::contracts::RuleActionStatus::Unsupported, 1, true);
        // Supported + Failed: no duplicate direct fallback after maintenance attempted.
        run_maint_case(auto_qb::contracts::RuleActionStatus::Failed, 0, false);
    }

    // ---------- L. Bulk action qB failure receipt passthrough ----------
    {
        auto cfg = config_with();
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes(&store);
        FakeQb qb;
        sync_torrents(store, {make_torrent("F1", "D:/f"), make_torrent("F2", "D:/f")});
        qb.files["F1"] = fmap({{"f.mkv", 10}});
        qb.files["F2"] = fmap({{"f.mkv", 10}});
        GroupingModule mod(cfg, store, writes, &qb);
        mod.on_torrent_added({"F1", false});
        mod.on_torrent_added({"F2", false});
        const GroupKey key = *mod.key_of_member("F1");
        writes.failures["add_tags"] = WriteReceipt{"failed", "add_tags", "qb timeout"};
        const auto bulk_before = mod.view().stats.bulk_actions;

        BulkGroupRequest req;
        req.action = BulkGroupRequest::Action::AddTags;
        req.group_keys = {key};
        req.tags = {"bulk"};
        const auto result = mod.execute_bulk(req);
        CHECK(!result.ok);
        CHECK_EQ(result.status, std::string("error"));
        CHECK_EQ(result.code, std::string("failed"));
        CHECK_EQ(result.message, std::string("qb timeout"));
        CHECK_EQ(mod.view().stats.bulk_actions, bulk_before);
        const auto failed_view = mod.view();
        CHECK(!failed_view.recent_actions.empty());
        const auto& recent = failed_view.recent_actions.back();
        CHECK_EQ(recent.action, std::string("add_tags"));
        CHECK_EQ(recent.status, std::string("error"));
        CHECK_EQ(recent.code, std::string("failed"));
        CHECK_EQ(recent.message, std::string("qb timeout"));
        CHECK_EQ(recent.expanded_count, static_cast<std::size_t>(2));
        CHECK(!store.snapshot()->at("F1")->tags.contains("bulk"));
        CHECK_EQ(writes.count("add_tags", true), static_cast<std::size_t>(1));
    }

    // ---------- M. grouping.enabled=false short-circuits every runtime entry ----------
    {
        GroupingConfigView disabled_cfg;
        disabled_cfg.enabled = false;
        disabled_cfg.check_missing_files = true;
        disabled_cfg.cross_group_conflict_check = true;
        auto cfg = config_with(disabled_cfg);

        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes;
        FakeQb qb;
        sync_torrents(store, {make_torrent("N1", "D:/n"), make_torrent("N2", "D:/n")});
        qb.files["N1"] = fmap({{"n.mkv", 10}});
        qb.files["N2"] = fmap({{"n.mkv", 10}});
        GroupingModule mod(cfg, store, writes, &qb);
        mod.on_torrent_added({"N1", false});
        mod.on_torrent_added({"N2", false});
        CHECK(mod.groups().empty());
        CHECK_EQ(mod.view().stats.assignments, static_cast<std::size_t>(0));
        CHECK(qb.files_calls.empty());

        auto_qb::contracts::Transitions transitions;
        transitions.ids = {"N1"};
        mod.on_transitions(transitions);
        mod.on_post({});
        auto_qb::contracts::RemovedScan removed;
        removed.ids = {"N1"};
        mod.on_removed_scan(removed);
        CHECK(mod.groups().empty());
        CHECK_EQ(writes.actual_writes(), static_cast<std::size_t>(0));

        auto_qb::contracts::RuleActionRequest group_req;
        group_req.action = "group";
        group_req.hash = "N1";
        group_req.params["save_path"] = "D:/n";
        group_req.list = {"n.mkv"};
        const auto group_out = mod.run_action(group_req);
        CHECK(group_out.status == auto_qb::contracts::RuleActionStatus::Skipped);
        CHECK_EQ(group_out.message, std::string("分组模块未启用"));
        auto_qb::contracts::RuleActionRequest regroup_req;
        regroup_req.action = "regroup";
        regroup_req.hash = "N1";
        CHECK(mod.run_action(regroup_req).status == auto_qb::contracts::RuleActionStatus::Skipped);
        auto_qb::contracts::RuleActionRequest ungroup_req;
        ungroup_req.action = "ungroup";
        ungroup_req.hash = "N1";
        CHECK(mod.run_action(ungroup_req).status == auto_qb::contracts::RuleActionStatus::Skipped);
        CHECK(mod.groups().empty());
        CHECK_EQ(mod.view().stats.explicit_groups, static_cast<std::size_t>(0));
        CHECK_EQ(mod.view().stats.explicit_leaves, static_cast<std::size_t>(0));
        CHECK_EQ(writes.actual_writes(), static_cast<std::size_t>(0));

        // Missing scan disabled.
        auto_qb::torrent_store::TorrentStore scan_store;
        FakeWrites scan_writes;
        FakeQb scan_qb;
        sync_torrents(scan_store, {make_torrent("O1", missing_dir.string()),
                                   make_torrent("O2", missing_dir.string())});
        scan_qb.files["O1"] = fmap({{"video.mkv", 10}});
        scan_qb.files["O2"] = fmap({{"video.mkv", 10}});
        GroupingModule scan_mod(cfg, scan_store, scan_writes, &scan_qb);
        const GroupKey missing_key = GroupingModule::group_key_of(missing_dir.string(), files_map({{"video.mkv", 10}}));
        scan_mod.explicit_group("O1", missing_key, files_map({{"video.mkv", 10}}));
        scan_mod.explicit_group("O2", missing_key, files_map({{"video.mkv", 10}}));
        scan_mod.begin_round();
        const auto disabled_scan = scan_mod.scan_group_missing(missing_key, false);
        CHECK(disabled_scan.status == MissingScanStatus::Disabled);
        CHECK(!disabled_scan.missing);
        CHECK_EQ(scan_mod.view().stats.missing_scans, static_cast<std::size_t>(0));
        CHECK_EQ(scan_writes.actual_writes(), static_cast<std::size_t>(0));

        // Conflict scans disabled (download + cross-group).
        auto_qb::torrent_store::TorrentStore conflict_store;
        FakeWrites conflict_writes;
        sync_torrents(conflict_store, {make_torrent("P1", "D:/share", "downloading", 100),
                                       make_torrent("P2", "D:/share", "stalledUP", 0),
                                       make_torrent("Q1", "D:/share", "downloading", 100),
                                       make_torrent("Q2", "D:/share", "stalledUP", 0)});
        GroupingModule conflict_mod(cfg, conflict_store, conflict_writes, &qb);
        const GroupKey gp = GroupingModule::group_key_of("D:/share", files_map({{"a.mkv", 10}}));
        const GroupKey gq = GroupingModule::group_key_of("D:/share", files_map({{"a.mkv", 10}, {"b.mkv", 10}}));
        conflict_mod.explicit_group("P1", gp, files_map({{"a.mkv", 10}}));
        conflict_mod.explicit_group("P2", gp, files_map({{"a.mkv", 10}}));
        conflict_mod.explicit_group("Q1", gq, files_map({{"a.mkv", 10}, {"b.mkv", 10}}));
        conflict_mod.explicit_group("Q2", gq, files_map({{"a.mkv", 10}, {"b.mkv", 10}}));
        conflict_mod.on_post({});
        conflict_mod.check_download_conflicts(false);
        conflict_mod.check_cross_group_conflicts(false);
        CHECK_EQ(conflict_mod.view().stats.download_conflicts, static_cast<std::size_t>(0));
        CHECK_EQ(conflict_mod.view().stats.cross_group_conflicts, static_cast<std::size_t>(0));
        CHECK_EQ(conflict_writes.actual_writes(), static_cast<std::size_t>(0));

        // on_post disabled: save_path change does not re-group or update snapshots.
        auto_qb::torrent_store::TorrentStore save_store;
        FakeWrites save_writes;
        sync_torrents(save_store, {make_torrent("R1", "D:/old")});
        GroupingModule save_mod(cfg, save_store, save_writes, &qb);
        const GroupKey old_key = GroupingModule::group_key_of("D:/old", files_map({{"r.mkv", 10}}));
        save_mod.explicit_group("R1", old_key, files_map({{"r.mkv", 10}}));
        sync_torrents(save_store, {make_torrent("R1", "D:/new")});
        save_mod.on_post({});
        CHECK(save_mod.key_of_member("R1").has_value());
        if (save_mod.key_of_member("R1")) CHECK_EQ(save_mod.key_of_member("R1")->save_path, std::string("D:/old"));
        CHECK_EQ(save_writes.actual_writes(), static_cast<std::size_t>(0));
    }

    // ---------- Z. 并发读写 smoke: 不可变索引快照读后/写后发布不撕裂 ----------
    {
        auto cfg = config_with();
        auto_qb::torrent_store::TorrentStore store;
        FakeWrites writes;
        sync_torrents(store, {make_torrent("W1", "D:/w1"), make_torrent("W2", "D:/w1"),
                              make_torrent("W3", "D:/w2"), make_torrent("W4", "D:/w2"),
                              make_torrent("W5", "D:/w3"), make_torrent("W6", "D:/w3")});
        GroupingModule mod(cfg, store, writes, nullptr);

        std::atomic<bool> stop{false};
        auto reader = [&]() {
            while (!stop.load(std::memory_order_relaxed)) {
                for (const auto& h : {"W1", "W2", "W3", "W4", "W5", "W6"}) {
                    const auto key = mod.key_of_member(h);
                    if (key) {
                        const auto members = mod.members_of_key(*key);
                        for (const auto& m : members) (void)mod.key_of_member(m);
                    }
                }
                (void)mod.groups();
                (void)mod.expand_group_keys({}, {});
                (void)mod.partial_groups_of({"W1", "W3"});
                (void)mod.view();
            }
        };
        std::vector<std::thread> readers;
        for (int i = 0; i < 3; ++i) readers.emplace_back(reader);

        for (int i = 0; i < 600; ++i) {
            const auto hash = "W" + std::to_string((i % 6) + 1);
            if (i % 3 == 2) {
                mod.explicit_leave(hash, false);
            } else if (i % 3 == 1) {
                mod.assign_torrent(hash, files_map({{"f.mkv", 10}}), false);
            } else {
                GroupKey k{std::string("D:/g") + std::to_string(i % 3), {"f.mkv"}};
                mod.explicit_group(hash, k, files_map({{"f.mkv", 10}}), false);
            }
            if (i % 7 == 0) {
                mod.on_removed_scan(auto_qb::contracts::RemovedScan{std::vector<TorrentId>{hash}});
            }
        }
        stop.store(true);
        for (auto& t : readers) t.join();

        // 终态一致性: 快照成员表反查必须回到同键; groups() 与 member_to_key_ 对齐。
        const auto final_groups = mod.groups();
        for (const auto& [key, members] : final_groups) {
            for (const auto& m : members) {
                const auto back = mod.key_of_member(m);
                CHECK(back.has_value());
                if (back) CHECK(*back == key);
            }
        }
    }

    return auto_qb::test::finish("grouping");
}