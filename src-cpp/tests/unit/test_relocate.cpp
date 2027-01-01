#include "test_framework.hpp"

#include <algorithm>
#include <filesystem>
#include <fstream>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

#include "auto_qb/relocate/module.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"

namespace {

using auto_qb::contracts::ConfigView;
using auto_qb::contracts::RelocateConfigView;
using auto_qb::contracts::RuleActionOutcome;
using auto_qb::contracts::RuleActionRequest;
using auto_qb::contracts::RuleActionStatus;
using auto_qb::contracts::Torrent;
using auto_qb::contracts::TorrentFile;
using auto_qb::contracts::TorrentId;
using auto_qb::contracts::WriteReceipt;
using auto_qb::relocate::DirEntry;
using auto_qb::relocate::LinkInfo;
using auto_qb::relocate::LocalRelocateFs;
using auto_qb::relocate::MemoryRelocateStateSlice;
using auto_qb::relocate::PathKind;
using auto_qb::relocate::RelocateForm;
using auto_qb::relocate::RelocateHistoryEntry;
using auto_qb::relocate::RelocateJob;
using auto_qb::relocate::RelocateJobPhase;
using auto_qb::relocate::RelocateModule;
using auto_qb::relocate::RelocatePlan;
using auto_qb::relocate::RelocateRequest;
using auto_qb::relocate::RelocateState;
using auto_qb::relocate::RelocateVerdict;
using auto_qb::relocate::parse_relocate_state;
using auto_qb::relocate::serialize_relocate_state;

class FakeQb : public auto_qb::contracts::QbReadPort {
public:
    auto_qb::contracts::SyncResult sync_maindata(std::int64_t, bool) override { return {}; }
    std::string webapi_version() override { return "2.11.4"; }
    std::vector<TorrentFile> torrents_files(const TorrentId& id) override {
        ++files_calls[id];
        if (throw_files.contains(id)) throw std::runtime_error("fake qb files failure");
        return files[id];
    }
    std::vector<auto_qb::contracts::TrackerEntry> torrents_trackers(const TorrentId&) override { return {}; }
    std::vector<Torrent> torrents_info() override { return {}; }
    std::map<TorrentId, std::vector<TorrentFile>> files;
    std::set<TorrentId> throw_files;
    std::map<TorrentId, int> files_calls;
};

class FakeFs : public auto_qb::relocate::RelocateFsPort {
public:
    PathKind probe(const std::string& path) override {
        const std::string key = RelocateModule::normalize_for_compare(path);
        auto it = kinds.find(key);
        return it == kinds.end() ? PathKind::Missing : it->second;
    }
    std::vector<DirEntry> list(const std::string& path) override {
        auto it = dirs.find(RelocateModule::normalize_for_compare(path));
        return it == dirs.end() ? std::vector<DirEntry>{} : it->second;
    }
    std::optional<std::int64_t> free_space(const std::string& path) override {
        const std::string key = RelocateModule::normalize_for_compare(path);
        if (auto it = free_by_path.find(key); it != free_by_path.end()) return it->second;
        return default_free;
    }
    LinkInfo link_info(const std::string& path) const override {
        const std::string key = RelocateModule::normalize_for_compare(path);
        auto it = links.find(key);
        return it == links.end() ? LinkInfo{} : it->second;
    }
    bool move_tree(const std::string& source, const std::string& target, std::string& error) override {
        move_calls.push_back({source, target});
        if (fail_move) {
            error = "fs move failed";
            return false;
        }
        return true;
    }
    bool remove_empty_dirs(const std::string& root) override {
        (void)root;
        ++remove_calls;
        return cleanup_ok;
    }
    bool create_dir_alias(const std::string& link, const std::string& target, std::string& error) override {
        dir_alias_calls.push_back({link, target});
        if (fail_create_dir) { error = "dir alias failed"; return false; }
        return true;
    }
    bool create_file_alias(const std::string& link, const std::string& target,
                          const std::string&, std::string& error) override {
        ++file_alias_n;
        file_alias_calls.push_back({link, target});
        if (fail_create_file && file_alias_n >= 2) { error = "file alias failed"; return false; }
        return true;
    }
    bool remove_link(const std::string& link, std::string& error) override {
        removed_links.push_back(link);
        if (fail_remove_link) { error = "remove_link denied"; return false; }
        return true;
    }
    void file(const std::string& path, std::int64_t = 0) { kinds[RelocateModule::normalize_for_compare(path)] = PathKind::File; }
    void dir(const std::string& path) { kinds[RelocateModule::normalize_for_compare(path)] = PathKind::Directory; }
    void kind(const std::string& path, PathKind k) { kinds[RelocateModule::normalize_for_compare(path)] = k; }
    void entries(const std::string& path, std::vector<DirEntry> value) {
        dirs[RelocateModule::normalize_for_compare(path)] = std::move(value);
    }
    void link(const std::string& path, LinkInfo info) {
        links[RelocateModule::normalize_for_compare(path)] = std::move(info);
    }

    std::map<std::string, PathKind> kinds;
    std::map<std::string, std::vector<DirEntry>> dirs;
    std::map<std::string, std::optional<std::int64_t>> free_by_path;
    std::map<std::string, LinkInfo> links;
    std::optional<std::int64_t> default_free = static_cast<std::int64_t>(1024LL * 1024 * 1024);
    std::vector<std::pair<std::string, std::string>> move_calls;
    std::vector<std::pair<std::string, std::string>> dir_alias_calls;
    std::vector<std::pair<std::string, std::string>> file_alias_calls;
    std::size_t file_alias_n = 0;
    std::vector<std::string> removed_links;
    std::size_t remove_calls = 0;
    bool fail_move = false;
    bool cleanup_ok = true;
    bool fail_create_dir = false;
    bool fail_create_file = false;
    bool fail_remove_link = false;
};

class FakeWrites : public auto_qb::contracts::WriteActionsPort {
public:
    struct SetLocationCall {
        std::vector<TorrentId> hashes;
        std::string location;
        bool dry_run = false;
    };
    WriteReceipt add_tags(const std::vector<TorrentId>&, const std::vector<std::string>&, bool dry_run) override {
        return WriteReceipt{"ok", "add_tags", dry_run ? "dry_run" : ""};
    }
    WriteReceipt remove_tags(const std::vector<TorrentId>&, const std::vector<std::string>&, bool dry_run) override {
        return WriteReceipt{"ok", "remove_tags", dry_run ? "dry_run" : ""};
    }
    WriteReceipt delete_tags(const std::vector<std::string>&, bool dry_run) override {
        return WriteReceipt{"ok", "delete_tags", dry_run ? "dry_run" : ""};
    }
    WriteReceipt create_category(const std::string&, bool dry_run) override {
        return WriteReceipt{"ok", "create_category", dry_run ? "dry_run" : ""};
    }
    WriteReceipt set_category(const std::vector<TorrentId>&, const std::string&, bool dry_run) override {
        return WriteReceipt{"ok", "set_category", dry_run ? "dry_run" : ""};
    }
    WriteReceipt pause_torrents(const std::vector<TorrentId>&, bool dry_run) override {
        return WriteReceipt{"ok", "pause", dry_run ? "dry_run" : ""};
    }
    WriteReceipt resume_torrents(const std::vector<TorrentId>&, bool dry_run) override {
        return WriteReceipt{"ok", "resume", dry_run ? "dry_run" : ""};
    }
    WriteReceipt set_location(const std::vector<TorrentId>& hashes, const std::string& location,
                              bool dry_run) override {
        location_calls.push_back({hashes, location, dry_run});
        if (dry_run) return WriteReceipt{"ok", "set_location", "dry_run"};
        if (fail_location) return WriteReceipt{"error", "set_location", "qb rejected setLocation"};
        return WriteReceipt{"ok", "set_location", ""};
    }
    WriteReceipt delete_torrents(const std::vector<TorrentId>&, bool, bool dry_run) override {
        return WriteReceipt{"ok", "delete", dry_run ? "dry_run" : ""};
    }
    std::vector<SetLocationCall> location_calls;
    bool fail_location = false;
};

class FakeTransfer : public auto_qb::contracts::TransferPort {
public:
    struct Call {
        std::string action;
        std::string src;
        std::string dst;
        std::vector<std::string> list;
        bool dry_run = false;
    };
    RuleActionOutcome run_action(const RuleActionRequest& request) override {
        if (request.action != "relocate_move" && request.action != "relocate_rollback") return {};
        Call c;
        c.action = request.action;
        c.src = request.params.count("src") ? request.params.at("src") : "";
        c.dst = request.params.count("dst") ? request.params.at("dst") : "";
        c.list = request.list;
        c.dry_run = request.dry_run;
        calls.push_back(c);
        if (request.action == "relocate_move") {
            if (fail_moves_remaining > 0) {
                --fail_moves_remaining;
                return RuleActionOutcome{RuleActionStatus::Failed, "transfer failed"}; 
            }
            return RuleActionOutcome{RuleActionStatus::Ok, "moved"};
        }
        if (fail_rollback) return RuleActionOutcome{RuleActionStatus::Failed, "rollback failed"};
        return RuleActionOutcome{RuleActionStatus::Ok, "rolled back"};
    }
    std::vector<Call> calls;
    int fail_moves_remaining = 0;
    bool fail_rollback = false;
};

class FakeOps : public auto_qb::contracts::OpsPort {
public:
    RuleActionOutcome run_action(const RuleActionRequest& request) override {
        calls.push_back(request.action);
        if (!supported) return {};
        if (fail) return RuleActionOutcome{RuleActionStatus::Failed, "cleanup failed"};
        return RuleActionOutcome{RuleActionStatus::Ok, "cleaned"};
    }
    std::vector<std::string> calls;
    bool supported = true;
    bool fail = false;
};

class FakeGrouping : public auto_qb::contracts::GroupingPort {
public:
    RuleActionOutcome run_action(const RuleActionRequest& request) override {
        calls.push_back({request.action, request.hash});
        return RuleActionOutcome{status, status == RuleActionStatus::Ok ? "regrouped" : "regroup failed"};
    }
    std::vector<std::pair<std::string, std::string>> calls;
    RuleActionStatus status = RuleActionStatus::Ok;
};

Torrent make_torrent(const std::string& hash, const std::string& save_path, double progress = 1.0) {
    Torrent t;
    t.id = hash;
    t.name = "Show";
    t.save_path = save_path;
    t.state = "uploading";
    t.progress = progress;
    return t;
}

std::shared_ptr<const ConfigView> make_config(const RelocateConfigView& relocate) {
    auto config = std::make_shared<ConfigView>();
    config->relocate = relocate;
    return config;
}

RelocateConfigView enabled_config() {
    RelocateConfigView cfg;
    cfg.enabled = true;
    return cfg;
}

std::vector<TorrentFile> files(std::initializer_list<std::pair<std::string, std::int64_t>> items) {
    std::vector<TorrentFile> out;
    int index = 0;
    for (const auto& [name, size] : items) {
        TorrentFile f;
        f.index = index++;
        f.name = name;
        f.size = size;
        out.push_back(f);
    }
    return out;
}

struct Harness {
    explicit Harness(const RelocateConfigView& cfg = enabled_config())
        : store(), qb(), fs(), writes(), transfer(), ops(), grouping(), config(make_config(cfg)) {}

    auto_qb::torrent_store::TorrentStore store;
    FakeQb qb;
    FakeFs fs;
    FakeWrites writes;
    FakeTransfer transfer;
    FakeOps ops;
    FakeGrouping grouping;
    std::shared_ptr<const ConfigView> config;
    MemoryRelocateStateSlice slice;

    void add_torrent(const Torrent& t) {
        auto_qb::contracts::SyncResult result;
        result.full_update = false;
        result.torrents[t.id] = t.clone();
        store.apply_sync(result);
    }

    RelocateModule make_module() {
        RelocateModule module(config, store, writes, &qb, &fs, &transfer, &ops, &grouping);
        module.set_state_slice(slice);
        return module;
    }
};

void setup_nested_source(FakeFs& fs, const std::string& source = "C:/src", const std::string& target = "C:/dst") {
    fs.dir(source);
    fs.dir(source + "/Show");
    fs.file(source + "/Show/ep1.mkv");
    fs.file(source + "/Show/ep2.mkv");
    (void)target;
}

// ---------- A. path normalization/probe primitives ----------
void test_path_helpers() {
    CHECK_EQ(RelocateModule::normalize_path(R"(C:\Media\Show\..\Show\\)"), std::string("C:/Media/Show"));
    CHECK_EQ(RelocateModule::normalize_path(R"(C:\Media\Show)", true), std::string("c:/media/show"));
    CHECK_EQ(RelocateModule::normalize_path(R"(\\Server\Share\Shows\)"), std::string("//Server/Share/Shows"));
    CHECK_EQ(RelocateModule::normalize_path(R"(\\Server\Share\Shows)", true), std::string("//server/share/shows"));
    CHECK(RelocateModule::is_unc_path("//server/share/show"));
    CHECK(RelocateModule::is_windows_style("C:/show"));
    CHECK(!RelocateModule::is_windows_style("/mnt/show"));
    CHECK_EQ(RelocateModule::volume_of("C:/Media"), std::string("c:"));
    CHECK_EQ(RelocateModule::volume_of("//Server/Share/foo"), std::string("//server/share"));
    CHECK(RelocateModule::same_volume("C:/a", "c:/b"));
    CHECK(!RelocateModule::same_volume("C:/a", "D:/b"));
    CHECK(!RelocateModule::same_volume("//s1/share/a", "//s2/share/a"));
    CHECK(RelocateModule::paths_equal(R"(C:\Shows\Foo)", "c:/shows/foo"));
    CHECK(RelocateModule::paths_equal(R"(\\Server\Share\Shows)", "//server/share/shows"));
    CHECK(!RelocateModule::paths_equal("/Data/Show", "/data/show"));
    CHECK(RelocateModule::within("C:/Shows", "C:/Shows/2024/ep.mkv"));
    CHECK(!RelocateModule::within("C:/Shows", "C:/ShowsArchive/ep.mkv"));
    CHECK_EQ(RelocateModule::content_root_rel({"Show/ep1.mkv", "Show/ep2.mkv"}), std::string("Show"));
    CHECK_EQ(RelocateModule::content_root_rel({"ep1.mkv", "ep2.mkv"}), std::string(""));
    CHECK_EQ(RelocateModule::content_root_rel({"Show/ep1.mkv", "Other/ep2.mkv"}), std::string(""));
    CHECK_EQ(RelocateModule::job_id_for("T1", "C:/src", "C:/dst"),
             RelocateModule::job_id_for("T1", "c:/SRC", "C:/dst/"));
}

// ---------- B. normal precheck + move/update/cleanup/regroup + idempotent repeat ----------
void test_normal_execute_and_idempotent() {
    Harness h;
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}, {"Show/ep2.mkv", 200}});
    setup_nested_source(h.fs);
    auto mod = h.make_module();

    RelocateRequest req;
    req.hashes = {"T1"};
    req.target = "C:/dst";
    const auto plan = mod.precheck(req);
    CHECK(plan.verdict == RelocateVerdict::Ok);
    CHECK(plan.form == RelocateForm::Direct);
    CHECK_EQ(plan.content_rel, std::string("Show"));
    CHECK_EQ(plan.content_source, std::string("C:/src/Show"));
    CHECK_EQ(plan.content_target, std::string("C:/dst/Show"));
    CHECK_EQ(plan.total_bytes, static_cast<std::int64_t>(300));
    CHECK(!plan.cross_drive);
    CHECK(plan.reasons.empty());
    CHECK(plan.notes.size() >= 2);

    const auto out = mod.execute(req);
    CHECK(out.ok);
    CHECK_EQ(out.status, std::string("ok"));
    CHECK_EQ(out.job_id, RelocateModule::job_id_for("T1", "C:/src", "C:/dst"));
    CHECK(out.cleanup_done);
    CHECK_EQ(out.regrouped_count, static_cast<std::size_t>(1));
    CHECK_EQ(h.transfer.calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(h.transfer.calls[0].action, std::string("relocate_move"));
    CHECK_EQ(h.transfer.calls[0].src, std::string("C:/src/Show"));
    CHECK_EQ(h.transfer.calls[0].dst, std::string("C:/dst/Show"));
    CHECK_EQ(h.writes.location_calls.size(), static_cast<std::size_t>(1));
    CHECK(h.writes.location_calls[0].hashes == std::vector<TorrentId>({"T1"}));
    CHECK_EQ(h.writes.location_calls[0].location, std::string("C:/dst"));
    CHECK(!h.writes.location_calls[0].dry_run);
    CHECK_EQ(h.ops.calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(h.ops.calls[0], std::string("relocate_cleanup_empty_dirs"));
    CHECK_EQ(h.grouping.calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(h.grouping.calls[0].first, std::string("regroup"));
    CHECK_EQ(h.grouping.calls[0].second, std::string("T1"));

    CHECK_EQ(mod.state().jobs.size(), static_cast<std::size_t>(1));
    const auto& job = mod.state().jobs.at(out.job_id);
    CHECK(job.phase == RelocateJobPhase::Completed);
    CHECK_EQ(job.attempts, 1);
    CHECK(job.save_path_updated);
    CHECK(job.cleanup_done);
    CHECK_EQ(mod.history().size(), static_cast<std::size_t>(1));
    CHECK_EQ(mod.history()[0].status, std::string("completed"));
    CHECK_EQ(h.slice.get().jobs.size(), static_cast<std::size_t>(1));

    // Repeat is deduplicated by completed job id: no extra ports or history.
    const auto again = mod.execute(req);
    CHECK(again.ok);
    CHECK_EQ(again.status, std::string("skipped"));
    CHECK_EQ(again.code, std::string("already_completed"));
    CHECK_EQ(h.transfer.calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(h.writes.location_calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(h.ops.calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(h.grouping.calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(mod.history().size(), static_cast<std::size_t>(1));
}

// ---------- C. target conflict/existence/type/overwrite/nested protections ----------
void test_target_protection() {
    Harness h;
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
    h.fs.dir("C:/src");
    h.fs.dir("C:/src/Show");
    h.fs.file("C:/src/Show/ep1.mkv");
    auto mod = h.make_module();
    RelocateRequest req;
    req.hashes = {"T1"};
    req.target = "C:/dst";

    // Non-empty target => hard conflict by default.
    h.fs.dir("C:/dst");
    h.fs.entries("C:/dst", {DirEntry{"Show", true, false, 0}});
    auto plan = mod.precheck(req);
    CHECK(plan.verdict == RelocateVerdict::Blocked);
    CHECK(plan.target_exists);
    CHECK(plan.target_conflict);
    CHECK_EQ(plan.reasons[0].gate, std::string("target_conflict"));
    auto out = mod.execute(req);
    CHECK(!out.ok);
    CHECK_EQ(out.code, std::string("target_conflict"));
    CHECK(h.transfer.calls.empty());
    CHECK(h.writes.location_calls.empty());
    CHECK(mod.state().jobs.empty());
    CHECK(mod.history().empty());

    // Overwrite request still hard-blocks (Python target_conflict semantics; move_tree never overwrites).
    req.overwrite = true;
    req.confirm = true;
    plan = mod.precheck(req);
    CHECK(plan.verdict == RelocateVerdict::Blocked);
    CHECK(plan.overwrite_requested);
    CHECK(!plan.overwrite_requires_confirm);
    CHECK_EQ(plan.reasons[0].gate, std::string("target_conflict"));
    out = mod.execute(req);
    CHECK(!out.ok);
    CHECK_EQ(out.code, std::string("target_conflict"));
    CHECK(h.transfer.calls.empty());
    CHECK(h.writes.location_calls.empty());
    CHECK(mod.state().jobs.empty());
    CHECK(mod.history().empty());
    req.overwrite = false;
    req.confirm = false;

    // Empty existing target directory is allowed.
    FakeFs empty_fs;
    empty_fs.dir("C:/src");
    empty_fs.dir("C:/src/Show");
    empty_fs.file("C:/src/Show/ep1.mkv");
    empty_fs.dir("C:/dst");
    empty_fs.entries("C:/dst", {});
    Harness h2;
    h2.add_torrent(make_torrent("T1", "C:/src"));
    h2.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
    h2.fs = empty_fs;
    auto mod2 = h2.make_module();
    RelocateRequest req2;
    req2.hashes = {"T1"};
    req2.target = "C:/dst";
    plan = mod2.precheck(req2);
    CHECK(plan.verdict == RelocateVerdict::Ok);
    CHECK(plan.target_exists);
    CHECK(!plan.target_conflict);
    CHECK(mod2.execute(req2).ok);

    // Target is a file => target_type.
    FakeFs file_fs;
    file_fs.dir("C:/src");
    file_fs.dir("C:/src/Show");
    file_fs.file("C:/src/Show/ep1.mkv");
    file_fs.file("C:/dst");
    Harness h3;
    h3.add_torrent(make_torrent("T1", "C:/src"));
    h3.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
    h3.fs = file_fs;
    auto mod3 = h3.make_module();
    plan = mod3.precheck(req2);
    CHECK(plan.verdict == RelocateVerdict::Blocked);
    CHECK_EQ(plan.reasons[0].gate, std::string("target_type"));

    // Nested target (inside source) => blocked.
    FakeFs nested_fs;
    nested_fs.dir("C:/src");
    nested_fs.dir("C:/src/Show");
    nested_fs.file("C:/src/Show/ep1.mkv");
    Harness h4;
    h4.add_torrent(make_torrent("T1", "C:/src"));
    h4.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
    h4.fs = nested_fs;
    auto mod4 = h4.make_module();
    RelocateRequest nested_req;
    nested_req.hashes = {"T1"};
    nested_req.target = "C:/src/New";
    plan = mod4.precheck(nested_req);
    CHECK(plan.verdict == RelocateVerdict::Blocked);
    CHECK_EQ(plan.reasons[0].gate, std::string("target_nested"));
    CHECK(h4.transfer.calls.empty());
}

// ---------- D. partial group + missing-file conservative prewarning ----------
void test_partial_group_and_missing() {
    Harness h;
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.add_torrent(make_torrent("T2", "C:/src"));
    h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
    h.qb.files["T2"] = files({{"Show/ep1.mkv", 100}});
    h.fs.dir("C:/src");
    h.fs.dir("C:/src/Show");
    h.fs.file("C:/src/Show/ep1.mkv");
    auto mod = h.make_module();
    mod.set_group_members_provider([](const std::string&) {
        return std::vector<std::string>{"T1", "T2"};
    });
    RelocateRequest req;
    req.hashes = {"T1"};
    req.target = "C:/dst";
    auto plan = mod.precheck(req);
    CHECK(plan.partial_group);
    CHECK(plan.verdict == RelocateVerdict::Confirm);
    CHECK(plan.needs_confirm);
    CHECK(plan.partial_missing_hashes == std::vector<std::string>({"T2"}));
    CHECK(plan.reasons[0].gate == "partial_group");
    auto out = mod.execute(req);
    CHECK(!out.ok);
    CHECK_EQ(out.code, std::string("partial_group"));
    CHECK(out.needs_confirm);
    CHECK(h.transfer.calls.empty());
    CHECK(h.writes.location_calls.empty());
    CHECK(mod.state().jobs.empty());
    req.confirm = true;
    out = mod.execute(req);
    CHECK(out.ok);
    CHECK_EQ(h.transfer.calls.size(), static_cast<std::size_t>(1));
    CHECK(h.writes.location_calls[0].hashes == std::vector<TorrentId>({"T1"}));

    // Missing source file blocks conservatively.
    Harness mh;
    mh.add_torrent(make_torrent("M1", "C:/src"));
    mh.qb.files["M1"] = files({{"Show/ep1.mkv", 100}, {"Show/ep2.mkv", 50}});
    mh.fs.dir("C:/src");
    mh.fs.dir("C:/src/Show");
    mh.fs.file("C:/src/Show/ep1.mkv");
    auto mmod = mh.make_module();
    RelocateRequest mreq;
    mreq.hashes = {"M1"};
    mreq.target = "C:/dst";
    plan = mmod.precheck(mreq);
    CHECK(plan.verdict == RelocateVerdict::Blocked);
    CHECK(plan.source_missing);
    CHECK(plan.missing_files == std::vector<std::string>({"Show/ep2.mkv"}));
    CHECK_EQ(plan.reasons[0].gate, std::string("source_missing"));
    out = mmod.execute(mreq);
    CHECK(!out.ok);
    CHECK_EQ(out.code, std::string("source_missing"));
    CHECK(mh.transfer.calls.empty());
    CHECK(mh.writes.location_calls.empty());

    // .!qB twin exists => qb_temp block.
    mh.fs.file("C:/src/Show/ep2.mkv.!qB");
    plan = mmod.precheck(mreq);
    CHECK(plan.qb_temp);
    CHECK(plan.verdict == RelocateVerdict::Blocked);
    auto has_qb_temp = false;
    for (const auto& r : plan.reasons) has_qb_temp = has_qb_temp || r.gate == "qb_temp";
    CHECK(has_qb_temp);

    // Unknown source probe => source_unknown block.
    mh.fs.kind("C:/src/Show/ep2.mkv.!qB", PathKind::Unknown);
    plan = mmod.precheck(mreq);
    CHECK(plan.source_unknown);
    CHECK(plan.verdict == RelocateVerdict::Blocked);
}

// ---------- E. cross-drive move + space protection ----------
void test_cross_drive_and_space() {
    Harness h;
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.qb.files["T1"] = files({{"Show/ep1.mkv", 400}});
    h.fs.dir("C:/src");
    h.fs.dir("C:/src/Show");
    h.fs.file("C:/src/Show/ep1.mkv");
    h.fs.default_free = 1000;
    auto mod = h.make_module();
    RelocateRequest req;
    req.hashes = {"T1"};
    req.target = "D:/dst";
    auto plan = mod.precheck(req);
    CHECK(plan.verdict == RelocateVerdict::Ok);
    CHECK(plan.cross_drive);
    CHECK(plan.space_ok);
    CHECK(plan.target_free.has_value());
    auto out = mod.execute(req);
    CHECK(out.ok);
    CHECK_EQ(h.transfer.calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(h.writes.location_calls[0].location, std::string("D:/dst"));

    // Cross-drive insufficient free space => blocked, zero ports.
    Harness h2;
    h2.add_torrent(make_torrent("T1", "C:/src"));
    h2.qb.files["T1"] = files({{"Show/ep1.mkv", 400}});
    h2.fs.dir("C:/src");
    h2.fs.dir("C:/src/Show");
    h2.fs.file("C:/src/Show/ep1.mkv");
    h2.fs.default_free = 100;
    auto mod2 = h2.make_module();
    plan = mod2.precheck(req);
    CHECK(plan.verdict == RelocateVerdict::Blocked);
    CHECK(!plan.space_ok);
    CHECK_EQ(plan.reasons[0].gate, std::string("space"));
    out = mod2.execute(req);
    CHECK(!out.ok);
    CHECK_EQ(out.code, std::string("space"));
    CHECK(h2.transfer.calls.empty());
    CHECK(h2.writes.location_calls.empty());

    // Cross-drive unknown free space => conservative block.
    h2.fs.default_free = std::nullopt;
    plan = mod2.precheck(req);
    CHECK(plan.verdict == RelocateVerdict::Blocked);
    CHECK_EQ(plan.reasons[0].gate, std::string("space"));
}

// ---------- F. move failure rollback + retry + set_location rollback + history ----------
void test_failure_rollback_and_retry() {
    Harness h;
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
    h.fs.dir("C:/src");
    h.fs.dir("C:/src/Show");
    h.fs.file("C:/src/Show/ep1.mkv");
    h.transfer.fail_moves_remaining = 1;
    auto mod = h.make_module();
    RelocateRequest req;
    req.hashes = {"T1"};
    req.target = "C:/dst";
    auto out = mod.execute(req);
    CHECK(!out.ok);
    CHECK_EQ(out.code, std::string("move_failed"));
    CHECK(out.rolled_back);
    CHECK_EQ(h.transfer.calls.size(), static_cast<std::size_t>(2));
    CHECK_EQ(h.transfer.calls[0].action, std::string("relocate_move"));
    CHECK_EQ(h.transfer.calls[1].action, std::string("relocate_rollback"));
    CHECK(h.writes.location_calls.empty());
    CHECK(h.ops.calls.empty());
    CHECK(h.grouping.calls.empty());
    const std::string job_id = out.job_id;
    CHECK(mod.state().jobs.at(job_id).phase == RelocateJobPhase::Failed);
    CHECK(mod.state().jobs.at(job_id).rolled_back);
    CHECK_EQ(mod.state().jobs.at(job_id).attempts, 1);
    CHECK_EQ(mod.history().size(), static_cast<std::size_t>(1));
    CHECK_EQ(mod.history()[0].status, std::string("rolled_back"));
    CHECK(mod.history()[0].rolled_back);

    // Retry succeeds with attempt=2 and appends completed history.
    out = mod.retry_job(job_id, false);
    CHECK(out.ok);
    CHECK_EQ(out.status, std::string("ok"));
    CHECK_EQ(static_cast<int>(mod.state().jobs.at(job_id).phase), static_cast<int>(RelocateJobPhase::Completed));
    CHECK_EQ(mod.state().jobs.at(job_id).attempts, 2);
    CHECK_EQ(h.transfer.calls.size(), static_cast<std::size_t>(3));
    CHECK_EQ(h.transfer.calls[2].action, std::string("relocate_move"));
    CHECK_EQ(h.writes.location_calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(h.ops.calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(h.grouping.calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(mod.history().size(), static_cast<std::size_t>(2));
    CHECK_EQ(mod.history()[1].status, std::string("completed"));
    CHECK_EQ(mod.history()[1].attempt, 2);
    CHECK_EQ(h.slice.get().history.size(), static_cast<std::size_t>(2));

    // set_location failure rolls physical move back; retry succeeds.
    Harness sh;
    sh.add_torrent(make_torrent("S1", "C:/src"));
    sh.qb.files["S1"] = files({{"Show/ep1.mkv", 100}});
    sh.fs.dir("C:/src");
    sh.fs.dir("C:/src/Show");
    sh.fs.file("C:/src/Show/ep1.mkv");
    sh.writes.fail_location = true;
    auto smod = sh.make_module();
    RelocateRequest sreq;
    sreq.hashes = {"S1"};
    sreq.target = "C:/dst";
    out = smod.execute(sreq);
    CHECK(!out.ok);
    CHECK_EQ(out.code, std::string("set_location_failed"));
    CHECK(out.rolled_back);
    CHECK_EQ(sh.transfer.calls.size(), static_cast<std::size_t>(2));
    CHECK_EQ(sh.transfer.calls[1].action, std::string("relocate_rollback"));
    CHECK(sh.ops.calls.empty());
    CHECK(sh.grouping.calls.empty());
    CHECK_EQ(smod.history().size(), static_cast<std::size_t>(1));
    CHECK_EQ(smod.history()[0].status, std::string("rolled_back"));
    sh.writes.fail_location = false;
    out = smod.retry_job(out.job_id, false);
    CHECK(out.ok);
    CHECK_EQ(sh.writes.location_calls.size(), static_cast<std::size_t>(2));
    CHECK_EQ(smod.history().size(), static_cast<std::size_t>(2));
    CHECK_EQ(smod.history()[1].status, std::string("completed"));

    // Rollback failure is reported honestly.
    Harness bh;
    bh.add_torrent(make_torrent("B1", "C:/src"));
    bh.qb.files["B1"] = files({{"Show/ep1.mkv", 100}});
    bh.fs.dir("C:/src");
    bh.fs.dir("C:/src/Show");
    bh.fs.file("C:/src/Show/ep1.mkv");
    bh.transfer.fail_moves_remaining = 1;
    bh.transfer.fail_rollback = true;
    auto bmod = bh.make_module();
    RelocateRequest breq;
    breq.hashes = {"B1"};
    breq.target = "C:/dst";
    out = bmod.execute(breq);
    CHECK(!out.ok);
    CHECK(!out.rolled_back);
    CHECK_EQ(bmod.history()[0].status, std::string("failed"));
    CHECK(!bmod.history()[0].rolled_back);
}

// ---------- G. dry-run zero write/state ----------
void test_dry_run_zero_write() {
    Harness h;
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
    h.fs.dir("C:/src");
    h.fs.dir("C:/src/Show");
    h.fs.file("C:/src/Show/ep1.mkv");
    auto mod = h.make_module();
    RelocateRequest req;
    req.hashes = {"T1"};
    req.target = "C:/dst";
    req.dry_run = true;
    const auto out = mod.execute(req);
    CHECK(out.ok);
    CHECK_EQ(out.status, std::string("dry_run"));
    CHECK_EQ(out.code, std::string("dry_run"));
    CHECK_EQ(out.plan.content_source, std::string("C:/src/Show"));
    CHECK(h.transfer.calls.empty());
    CHECK(h.writes.location_calls.empty());
    CHECK(h.ops.calls.empty());
    CHECK(h.grouping.calls.empty());
    CHECK(h.fs.move_calls.empty());
    CHECK(mod.state().jobs.empty());
    CHECK(mod.history().empty());
    CHECK(h.slice.get().jobs.empty());
    CHECK(h.slice.get().history.empty());
}

// ---------- H. state slice round-trip, dedup/active job, delete guard, history/cancel/port ----------
void test_state_slice_dedup_and_run_action() {
    Harness h;
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
    h.fs.dir("C:/src");
    h.fs.dir("C:/src/Show");
    h.fs.file("C:/src/Show/ep1.mkv");
    MemoryRelocateStateSlice slice;
    auto mod = h.make_module();
    mod.set_state_slice(slice);
    RelocateRequest req;
    req.hashes = {"T1"};
    req.target = "C:/dst";
    const auto out = mod.execute(req);
    CHECK(out.ok);
    CHECK_EQ(slice.get().jobs.size(), static_cast<std::size_t>(1));
    CHECK_EQ(slice.get().history.size(), static_cast<std::size_t>(1));

    // New module restores state from slice and dedups completed job.
    auto mod2 = h.make_module();
    mod2.set_state_slice(slice);
    CHECK_EQ(mod2.state().jobs.size(), static_cast<std::size_t>(1));
    const auto dup = mod2.execute(req);
    CHECK(dup.ok);
    CHECK_EQ(dup.status, std::string("skipped"));
    CHECK_EQ(dup.code, std::string("already_completed"));
    CHECK_EQ(h.transfer.calls.size(), static_cast<std::size_t>(1));

    // Active job blocks overlapping precheck and guards delete hashes.
    auto_qb::relocate::RelocateJob active;
    active.job_id = "jr-active";
    active.hashes = {"A", "B"};
    active.mover = "A";
    active.source = "E:/active-src";
    active.target = "E:/active-dst";
    active.phase = RelocateJobPhase::Moving;
    active.attempts = 1;
    slice.state_.jobs[active.job_id] = active;
    mod2.apply_state(slice.state_);

    auto_qb::contracts::SyncResult sync;
    sync.full_update = true;
    sync.torrents["A"] = make_torrent("A", "E:/active-src");
    h.store.apply_sync(sync);
    RelocateRequest active_req;
    active_req.hashes = {"A"};
    active_req.target = "E:/other";
    active_req.dry_run = true;
    const auto blocked_plan = mod2.precheck(active_req);
    CHECK(blocked_plan.verdict == RelocateVerdict::Blocked);
    auto unfinished = false;
    for (const auto& r : blocked_plan.reasons) unfinished = unfinished || r.gate == "unfinished";
    CHECK(unfinished);
    CHECK(mod2.expand_delete_hashes({"A"}) == std::vector<std::string>({"A", "B"}));
    CHECK(mod2.expand_delete_hashes({"C"}) == std::vector<std::string>({"C"}));

    // Cancel requires confirm; confirm cancels active job and records history.
    auto cancelled = mod2.cancel_job("jr-active", false);
    CHECK(!cancelled.ok);
    CHECK_EQ(cancelled.code, std::string("needs_confirm"));
    cancelled = mod2.cancel_job("jr-active", true);
    CHECK(cancelled.ok);
    CHECK(mod2.state().jobs.at("jr-active").phase == RelocateJobPhase::Cancelled);
    CHECK(mod2.active_jobs().empty());
    CHECK(mod2.history().back().status == "cancelled");

    // clear_history persists to slice without touching jobs.
    mod2.clear_history();
    CHECK(mod2.history().empty());
    CHECK(slice.state_.history.empty());
    CHECK_EQ(mod2.state().jobs.size(), static_cast<std::size_t>(2));

    // RelocatePort move_to: disabled => Unsupported; enabled => execute; dry_run => Ok zero state.
    Harness rh;
    rh.add_torrent(make_torrent("R1", "C:/src"));
    rh.qb.files["R1"] = files({{"Show/ep1.mkv", 100}});
    rh.fs.dir("C:/src");
    rh.fs.dir("C:/src/Show");
    rh.fs.file("C:/src/Show/ep1.mkv");
    auto disabled_cfg = enabled_config();
    disabled_cfg.enabled = false;
    Harness dh(disabled_cfg);
    dh.add_torrent(make_torrent("R1", "C:/src"));
    dh.qb.files["R1"] = files({{"Show/ep1.mkv", 100}});
    dh.fs = rh.fs;
    auto dmod = dh.make_module();
    RuleActionRequest rule_req;
    rule_req.action = "move_to";
    rule_req.hash = "R1";
    rule_req.scalar = "C:/dst";
    CHECK(dmod.run_action(rule_req).status == RuleActionStatus::Unsupported);
    CHECK(dh.writes.location_calls.empty());

    auto rmod = rh.make_module();
    rule_req.dry_run = true;
    auto rule_out = rmod.run_action(rule_req);
    CHECK(rule_out.status == RuleActionStatus::Ok);
    CHECK(rh.transfer.calls.empty());
    CHECK(rh.writes.location_calls.empty());
    CHECK(rmod.state().jobs.empty());
    rule_req.dry_run = false;
    rule_out = rmod.run_action(rule_req);
    CHECK(rule_out.status == RuleActionStatus::Ok);
    CHECK_EQ(rh.writes.location_calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(rh.writes.location_calls[0].location, std::string("C:/dst"));
}

// ---------- I. source metadata fallback / unknown sizes / form thresholds / idempotent / files_unknown ----------
void test_source_metadata_forms_idempotent_and_files_unknown() {
    // files provided without sizes => fill sizes from qB table.
    {
        Harness h;
        h.add_torrent(make_torrent("T1", "C:/src"));
        h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}, {"Show/ep2.mkv", 200}});
        setup_nested_source(h.fs);
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"T1"};
        req.target = "C:/dst";
        req.files = {"Show/ep1.mkv", "Show/ep2.mkv"};
        auto plan = mod.precheck(req);
        CHECK(plan.verdict == RelocateVerdict::Ok);
        CHECK_EQ(plan.file_count, static_cast<std::size_t>(2));
        CHECK_EQ(plan.file_sizes.at("Show/ep1.mkv"), static_cast<std::int64_t>(100));
        CHECK_EQ(plan.file_sizes.at("Show/ep2.mkv"), static_cast<std::int64_t>(200));
        CHECK_EQ(plan.total_bytes, static_cast<std::int64_t>(300));
        CHECK(!plan.size_unknown);
        CHECK(mod.execute(req).ok);
    }
    // Partial size map + backslash key: supplied normalized value wins, missing key from qB.
    {
        Harness h;
        h.add_torrent(make_torrent("T1", "C:/src"));
        h.qb.files["T1"] = files({{"Show/ep1.mkv", 999}, {"Show/ep2.mkv", 250}});
        setup_nested_source(h.fs);
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"T1"};
        req.target = "C:/dst";
        req.files = {"Show/ep1.mkv", "Show/ep2.mkv"};
        req.file_sizes = {{R"(Show\ep1.mkv)", 100}};
        auto plan = mod.precheck(req);
        CHECK(plan.verdict == RelocateVerdict::Ok);
        CHECK_EQ(plan.file_sizes.at("Show/ep1.mkv"), static_cast<std::int64_t>(100));
        CHECK_EQ(plan.file_sizes.at("Show/ep2.mkv"), static_cast<std::int64_t>(250));
        CHECK_EQ(plan.total_bytes, static_cast<std::int64_t>(350));
        CHECK(plan.unknown_size_files.empty());
    }
    // Mismatched size-map key set is rejected as files_unknown with zero ports.
    {
        Harness h;
        h.add_torrent(make_torrent("T1", "C:/src"));
        h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
        setup_nested_source(h.fs);
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"T1"};
        req.target = "C:/dst";
        req.files = {"Show/ep1.mkv"};
        req.file_sizes = {{"Show/ep1.mkv", 100}, {"Show/other.mkv", 50}};
        auto plan = mod.precheck(req);
        CHECK(plan.verdict == RelocateVerdict::Blocked);
        CHECK_EQ(plan.reasons[0].gate, std::string("files_unknown"));
        auto out = mod.execute(req);
        CHECK(!out.ok);
        CHECK_EQ(out.code, std::string("files_unknown"));
        CHECK(h.transfer.calls.empty());
        CHECK(h.writes.location_calls.empty());
        CHECK(mod.state().jobs.empty());
    }
    // Unknown sizes cannot pass cross-drive space check as 0; same-drive still allowed.
    {
        Harness h;
        h.add_torrent(make_torrent("U1", "C:/src"));
        setup_nested_source(h.fs);
        h.fs.default_free = 1000;
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"U1"};
        req.target = "D:/dst";
        req.files = {"Show/ep1.mkv"};
        auto plan = mod.precheck(req);
        CHECK(plan.size_unknown);
        CHECK(plan.unknown_size_files == std::vector<std::string>({"Show/ep1.mkv"}));
        CHECK(plan.verdict == RelocateVerdict::Blocked);
        CHECK(!plan.space_ok);
        CHECK_EQ(plan.reasons[0].gate, std::string("space"));
        auto out = mod.execute(req);
        CHECK(!out.ok);
        CHECK_EQ(out.code, std::string("space"));
        CHECK(h.transfer.calls.empty());
        CHECK(h.writes.location_calls.empty());
        req.target = "C:/dst";
        CHECK(mod.precheck(req).verdict == RelocateVerdict::Ok);
    }
    // DirAlias threshold branch (nested exclusive content root, multi-member).
    {
        auto cfg = enabled_config();
        cfg.alias_file_threshold = 2;
        cfg.hard_max_links = 10;
        Harness h(cfg);
        h.add_torrent(make_torrent("T1", "C:/src"));
        h.add_torrent(make_torrent("T2", "C:/src"));
        h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}, {"Show/ep2.mkv", 100}});
        setup_nested_source(h.fs);
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"T1", "T2"};
        req.target = "C:/dst";
        auto plan = mod.precheck(req);
        CHECK(plan.form == RelocateForm::DirAlias);
        CHECK(plan.verdict == RelocateVerdict::Confirm);
        CHECK(plan.needs_confirm);
        bool form_confirm = false;
        for (const auto& r : plan.reasons) form_confirm = form_confirm || r.gate == "form_confirm";
        CHECK(form_confirm);
        auto out = mod.execute(req);
        CHECK(!out.ok);
        CHECK_EQ(out.code, std::string("needs_confirm"));
        CHECK(h.transfer.calls.empty());
        CHECK(h.writes.location_calls.empty());
        CHECK(mod.state().jobs.empty());
    }
    // Hard max reject branch (flat content, file count > hard_max_links).
    {
        auto cfg = enabled_config();
        cfg.alias_file_threshold = 1;
        cfg.hard_max_links = 2;
        Harness h(cfg);
        h.add_torrent(make_torrent("T1", "C:/src"));
        h.add_torrent(make_torrent("T2", "C:/src"));
        h.qb.files["T1"] = files({{"ep1.mkv", 10}, {"ep2.mkv", 10}, {"ep3.mkv", 10}});
        h.fs.dir("C:/src");
        h.fs.file("C:/src/ep1.mkv");
        h.fs.file("C:/src/ep2.mkv");
        h.fs.file("C:/src/ep3.mkv");
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"T1", "T2"};
        req.target = "C:/dst";
        auto plan = mod.precheck(req);
        CHECK(plan.form == RelocateForm::Reject);
        CHECK(plan.verdict == RelocateVerdict::Blocked);
        bool form_limit = false;
        for (const auto& r : plan.reasons) form_limit = form_limit || r.gate == "form_limit";
        CHECK(form_limit);
        auto out = mod.execute(req);
        CHECK(!out.ok);
        CHECK_EQ(out.code, std::string("form_limit"));
        CHECK(h.transfer.calls.empty());
        CHECK(h.writes.location_calls.empty());
        CHECK(mod.state().jobs.empty());
    }
    // Same source/target is idempotent before job creation (already_at_target).
    {
        Harness h;
        h.add_torrent(make_torrent("T1", "C:/src"));
        h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
        setup_nested_source(h.fs);
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"T1"};
        req.target = "C:/src";
        auto plan = mod.precheck(req);
        CHECK(plan.already_at_target);
        CHECK(plan.verdict == RelocateVerdict::Ok);
        auto out = mod.execute(req);
        CHECK(out.ok);
        CHECK_EQ(out.status, std::string("skipped"));
        CHECK_EQ(out.code, std::string("already_at_target"));
        CHECK(h.transfer.calls.empty());
        CHECK(h.writes.location_calls.empty());
        CHECK(h.ops.calls.empty());
        CHECK(h.grouping.calls.empty());
        CHECK(h.fs.move_calls.empty());
        CHECK(mod.state().jobs.empty());
        CHECK(mod.history().empty());
        CHECK(h.slice.get().history.empty());
    }
    // qB file table exception and empty list => files_unknown with zero side effects.
    {
        Harness h;
        h.add_torrent(make_torrent("T1", "C:/src"));
        setup_nested_source(h.fs);
        h.qb.throw_files.insert("T1");
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"T1"};
        req.target = "C:/dst";
        auto plan = mod.precheck(req);
        CHECK(plan.verdict == RelocateVerdict::Blocked);
        CHECK_EQ(plan.reasons[0].gate, std::string("files_unknown"));
        auto out = mod.execute(req);
        CHECK(!out.ok);
        CHECK_EQ(out.code, std::string("files_unknown"));
        CHECK(h.transfer.calls.empty());
        CHECK(h.writes.location_calls.empty());
        CHECK(h.ops.calls.empty());
        CHECK(h.grouping.calls.empty());
        CHECK(mod.state().jobs.empty());
        CHECK(mod.history().empty());

        h.qb.throw_files.clear();
        h.qb.files["T1"] = {};
        plan = mod.precheck(req);
        CHECK(plan.verdict == RelocateVerdict::Blocked);
        CHECK_EQ(plan.reasons[0].gate, std::string("files_unknown"));
        out = mod.execute(req);
        CHECK(!out.ok);
        CHECK_EQ(out.code, std::string("files_unknown"));
        CHECK(h.transfer.calls.empty());
        CHECK(h.writes.location_calls.empty());
        CHECK(h.ops.calls.empty());
        CHECK(h.grouping.calls.empty());
        CHECK(mod.state().jobs.empty());
        CHECK(mod.history().empty());
    }
    // F12: files omitted, only normalized file_sizes keys (backslash/trailing separator).
    {
        Harness h;
        h.add_torrent(make_torrent("S1", "C:/src"));
        setup_nested_source(h.fs);
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"S1"};
        req.target = "C:/dst";
        req.file_sizes = {{R"(Show\ep1.mkv)", 100}, {R"(Show\ep2.mkv\)", 200}};
        auto plan = mod.precheck(req);
        CHECK(plan.verdict == RelocateVerdict::Ok);
        CHECK(plan.files == std::vector<std::string>({"Show/ep1.mkv", "Show/ep2.mkv"}));
        CHECK_EQ(plan.file_count, static_cast<std::size_t>(2));
        CHECK_EQ(plan.total_bytes, static_cast<std::int64_t>(300));
        CHECK_EQ(plan.file_sizes.at("Show/ep1.mkv"), static_cast<std::int64_t>(100));
        CHECK_EQ(plan.file_sizes.at("Show/ep2.mkv"), static_cast<std::int64_t>(200));
        auto out = mod.execute(req);
        CHECK(out.ok);
        CHECK_EQ(h.transfer.calls.size(), static_cast<std::size_t>(1));
        CHECK_EQ(h.transfer.calls[0].action, std::string("relocate_move"));
        CHECK_EQ(h.transfer.calls[0].src, std::string("C:/src/Show"));
        CHECK_EQ(h.transfer.calls[0].dst, std::string("C:/dst/Show"));
    }
    // F12: persisted Failed job with empty files + non-empty file_sizes restores via retry_job.
    {
        Harness h;
        h.add_torrent(make_torrent("F2", "C:/src"));
        setup_nested_source(h.fs);
        MemoryRelocateStateSlice slice;
        const std::string failed_id = RelocateModule::job_id_for("F2", "C:/src", "C:/dst");
        auto_qb::relocate::RelocateJob failed;
        failed.job_id = failed_id;
        failed.hashes = {"F2"};
        failed.mover = "F2";
        failed.source = "C:/src";
        failed.target = "C:/dst";
        failed.phase = RelocateJobPhase::Failed;
        failed.attempts = 1;
        failed.file_sizes = {{R"(Show\ep1.mkv)", 150}};
        failed.last_error = "move_failed";
        slice.state_.jobs[failed_id] = failed;
        auto mod = h.make_module();
        mod.set_state_slice(slice);
        auto out = mod.retry_job(failed_id, false);
        CHECK(out.ok);
        CHECK_EQ(out.status, std::string("ok"));
        const auto& job = mod.state().jobs.at(failed_id);
        CHECK(job.files == std::vector<std::string>({"Show/ep1.mkv"}));
        CHECK_EQ(job.file_sizes.at("Show/ep1.mkv"), static_cast<std::int64_t>(150));
        CHECK_EQ(job.attempts, 2);
        CHECK_EQ(h.transfer.calls.size(), static_cast<std::size_t>(1));
        CHECK_EQ(h.transfer.calls[0].action, std::string("relocate_move"));
        CHECK_EQ(h.transfer.calls[0].src, std::string("C:/src/Show"));
        CHECK_EQ(h.transfer.calls[0].dst, std::string("C:/dst/Show"));
        CHECK_EQ(h.writes.location_calls.size(), static_cast<std::size_t>(1));
        CHECK_EQ(mod.history().size(), static_cast<std::size_t>(1));
        CHECK_EQ(mod.history()[0].status, std::string("completed"));
    }
}

// ---------- J. membership/source-consistency gates ----------
void test_membership_gates() {
    auto expect_gate = [](const Torrent& torrent, const std::string& gate) {
        Harness h;
        h.add_torrent(torrent);
        h.qb.files[torrent.id] = files({{"Show/ep1.mkv", 100}});
        setup_nested_source(h.fs);
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {torrent.id};
        req.target = "C:/dst";
        auto plan = mod.precheck(req);
        CHECK(plan.verdict == RelocateVerdict::Blocked);
        bool found = false;
        for (const auto& r : plan.reasons) found = found || r.gate == gate;
        CHECK(found);
        auto out = mod.execute(req);
        CHECK(!out.ok);
        CHECK_EQ(out.code, gate);
        CHECK(h.transfer.calls.empty());
        CHECK(h.writes.location_calls.empty());
        CHECK(h.ops.calls.empty());
        CHECK(h.grouping.calls.empty());
        CHECK(mod.state().jobs.empty());
    };
    {
        auto t = make_torrent("T1", "C:/src");
        t.state = "moving";
        expect_gate(t, "moving");
    }
    {
        auto t = make_torrent("T1", "C:/src");
        t.auto_tmm = true;
        expect_gate(t, "auto_tmm");
    }
    {
        auto t = make_torrent("T1", "C:/src", 0.5);
        expect_gate(t, "incomplete");
    }
    // Missing hash => gone.
    {
        Harness h;
        h.qb.files["G1"] = files({{"Show/ep1.mkv", 100}});
        setup_nested_source(h.fs);
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"G1"};
        req.target = "C:/dst";
        auto plan = mod.precheck(req);
        CHECK(plan.verdict == RelocateVerdict::Blocked);
        CHECK_EQ(plan.reasons[0].gate, std::string("gone"));
        auto out = mod.execute(req);
        CHECK(!out.ok);
        CHECK_EQ(out.code, std::string("gone"));
        CHECK(h.transfer.calls.empty());
        CHECK(h.writes.location_calls.empty());
        CHECK(mod.state().jobs.empty());
    }
    // Different save paths among selected members => source_mismatch.
    {
        Harness h;
        h.add_torrent(make_torrent("T1", "C:/src"));
        h.add_torrent(make_torrent("T2", "C:/other"));
        h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
        setup_nested_source(h.fs);
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"T1", "T2"};
        req.target = "C:/dst";
        auto plan = mod.precheck(req);
        CHECK(plan.verdict == RelocateVerdict::Blocked);
        bool mismatch = false;
        for (const auto& r : plan.reasons) mismatch = mismatch || r.gate == "source_mismatch";
        CHECK(mismatch);
        auto out = mod.execute(req);
        CHECK(!out.ok);
        CHECK_EQ(out.code, std::string("source_mismatch"));
        CHECK(h.transfer.calls.empty());
        CHECK(h.writes.location_calls.empty());
        CHECK(mod.state().jobs.empty());
    }
}

// ---------- K. cleanup port failure/fallback and regroup best-effort failure ----------
void test_cleanup_and_regroup_failure_paths() {
    // Ops cleanup returns Failed => migration still completes, cleanup_done=false.
    {
        Harness h;
        h.add_torrent(make_torrent("T1", "C:/src"));
        h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
        setup_nested_source(h.fs);
        h.ops.fail = true;
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"T1"};
        req.target = "C:/dst";
        auto out = mod.execute(req);
        CHECK(out.ok);
        CHECK(!out.cleanup_done);
        CHECK(out.message.find("未清理") != std::string::npos);
        CHECK_EQ(h.ops.calls.size(), static_cast<std::size_t>(1));
        CHECK_EQ(h.fs.remove_calls, static_cast<std::size_t>(0));
        CHECK(!mod.state().jobs.at(out.job_id).cleanup_done);
        CHECK_EQ(mod.history().size(), static_cast<std::size_t>(1));
        CHECK(!mod.history()[0].cleanup_done);
        CHECK_EQ(h.transfer.calls.size(), static_cast<std::size_t>(1));
        CHECK_EQ(h.writes.location_calls.size(), static_cast<std::size_t>(1));
    }
    // Ops Unsupported => fallback to local FS cleanup; result drives cleanup_done.
    for (bool ok : {true, false}) {
        Harness h;
        h.add_torrent(make_torrent("T1", "C:/src"));
        h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
        setup_nested_source(h.fs);
        h.ops.supported = false;
        h.fs.cleanup_ok = ok;
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"T1"};
        req.target = "C:/dst";
        auto out = mod.execute(req);
        CHECK(out.ok);
        CHECK_EQ(out.cleanup_done, ok);
        CHECK_EQ(h.ops.calls.size(), static_cast<std::size_t>(1));
        CHECK_EQ(h.fs.remove_calls, static_cast<std::size_t>(1));
        CHECK_EQ(mod.state().jobs.at(out.job_id).cleanup_done, ok);
        CHECK_EQ(mod.history()[0].cleanup_done, ok);
    }
    // Regroup port Failed/Unsupported => best-effort zero regrouped, migration still completed.
    for (RuleActionStatus status : {RuleActionStatus::Failed, RuleActionStatus::Unsupported}) {
        Harness h;
        h.add_torrent(make_torrent("T1", "C:/src"));
        h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
        setup_nested_source(h.fs);
        h.grouping.status = status;
        auto mod = h.make_module();
        RelocateRequest req;
        req.hashes = {"T1"};
        req.target = "C:/dst";
        auto out = mod.execute(req);
        CHECK(out.ok);
        CHECK_EQ(out.status, std::string("ok"));
        CHECK_EQ(out.regrouped_count, static_cast<std::size_t>(0));
        CHECK(!out.regrouped);
        CHECK(!mod.state().jobs.at(out.job_id).regrouped);
        CHECK_EQ(mod.history()[0].status, std::string("completed"));
        CHECK_EQ(h.transfer.calls.size(), static_cast<std::size_t>(1));
        CHECK_EQ(h.writes.location_calls.size(), static_cast<std::size_t>(1));
        CHECK_EQ(h.ops.calls.size(), static_cast<std::size_t>(1));
        CHECK_EQ(h.grouping.calls.size(), static_cast<std::size_t>(1));
    }
}

// ---------- L. RelocatePort run_action parameter mapping ----------
void test_run_action_parameter_mapping() {
    Harness h;
    h.add_torrent(make_torrent("R1", "C:/src"));
    h.qb.files["R1"] = files({{"Show/ep1.mkv", 100}});
    setup_nested_source(h.fs);
    auto mod = h.make_module();

    RuleActionRequest req;
    req.action = "move_to";
    req.scalar = "C:/dst";
    auto out = mod.run_action(req);
    CHECK(out.status == RuleActionStatus::Failed);
    CHECK(h.writes.location_calls.empty());

    req.hash = "R1";
    req.params["target"] = "C:/dst2";
    req.params["save_path"] = "c:/SRC";
    req.params["overwrite"] = "true";
    req.params["confirm"] = "false";
    req.params["relocate_armed"] = "false";
    req.dry_run = true;
    out = mod.run_action(req);
    CHECK(out.status == RuleActionStatus::Ok);
    CHECK(out.message.find("target=C:/dst2") != std::string::npos);
    CHECK(out.message.find("source=C:/SRC") != std::string::npos);
    CHECK(out.message.find("overwrite=1") != std::string::npos);
    CHECK(h.writes.location_calls.empty());
    CHECK(mod.state().jobs.empty());

    req.dry_run = false;
    req.params["overwrite"] = "false";
    out = mod.run_action(req);
    CHECK(out.status == RuleActionStatus::Ok);
    CHECK_EQ(h.writes.location_calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(h.writes.location_calls[0].location, std::string("C:/dst2"));
    CHECK_EQ(mod.state().jobs.size(), static_cast<std::size_t>(1));
    CHECK_EQ(mod.state().jobs.begin()->second.source, std::string("C:/SRC"));

    // confirm / relocate_armed string bool mapping with OR semantics on partial-group confirm.
    auto partial_status = [](bool has_confirm, const std::string& confirm, bool has_armed,
                             const std::string& armed) {
        Harness ph;
        ph.add_torrent(make_torrent("P1", "C:/src"));
        ph.add_torrent(make_torrent("P2", "C:/src"));
        ph.qb.files["P1"] = files({{"Show/ep1.mkv", 100}});
        setup_nested_source(ph.fs);
        auto pmod = ph.make_module();
        pmod.set_group_members_provider([](const std::string&) {
            return std::vector<std::string>{"P1", "P2"};
        });
        RuleActionRequest preq;
        preq.action = "move_to";
        preq.hash = "P1";
        preq.scalar = "C:/dst";
        if (has_confirm) preq.params["confirm"] = confirm;
        if (has_armed) preq.params["relocate_armed"] = armed;
        auto pout = pmod.run_action(preq);
        return pout.status;
    };
    CHECK(partial_status(false, "", false, "") == RuleActionStatus::Failed);
    CHECK(partial_status(true, "false", true, "false") == RuleActionStatus::Failed);
    CHECK(partial_status(true, "true", true, "false") == RuleActionStatus::Ok);
    CHECK(partial_status(true, "false", true, "true") == RuleActionStatus::Ok);
    CHECK(partial_status(true, "1", true, "false") == RuleActionStatus::Ok);
    CHECK(partial_status(true, "false", true, "yes") == RuleActionStatus::Ok);
}

// ---------- M. retry/cancel guard codes and persisted-state restoration ----------
void test_retry_cancel_guards() {
    Harness h;
    MemoryRelocateStateSlice slice;
    auto make_job = [](const std::string& id, RelocateJobPhase phase) {
        auto_qb::relocate::RelocateJob job;
        job.job_id = id;
        job.hashes = {id};
        job.mover = id;
        job.source = "C:/src";
        job.target = "C:/dst";
        job.phase = phase;
        job.attempts = 1;
        return job;
    };
    slice.state_.jobs["done"] = make_job("done", RelocateJobPhase::Completed);
    slice.state_.jobs["pend"] = make_job("pend", RelocateJobPhase::Pending);
    slice.state_.jobs["mov"] = make_job("mov", RelocateJobPhase::Moving);
    slice.state_.jobs["canc"] = make_job("canc", RelocateJobPhase::Cancelled);
    auto mod = h.make_module();
    mod.set_state_slice(slice);

    auto o = mod.retry_job("no-such", false);
    CHECK(!o.ok);
    CHECK_EQ(o.code, std::string("job_not_found"));
    o = mod.cancel_job("no-such", true);
    CHECK(!o.ok);
    CHECK_EQ(o.code, std::string("job_not_found"));
    o = mod.retry_job("done", false);
    CHECK(!o.ok);
    CHECK_EQ(o.code, std::string("job_not_retryable"));
    o = mod.cancel_job("done", true);
    CHECK(!o.ok);
    CHECK_EQ(o.code, std::string("job_not_retryable"));
    o = mod.retry_job("pend", false);
    CHECK(!o.ok);
    CHECK_EQ(o.code, std::string("job_active"));
    o = mod.retry_job("mov", false);
    CHECK(!o.ok);
    CHECK_EQ(o.code, std::string("job_active"));
    o = mod.cancel_job("canc", true);
    CHECK(o.ok);
    CHECK_EQ(o.status, std::string("skipped"));
    CHECK_EQ(o.code, std::string("already_cancelled"));
    CHECK(h.transfer.calls.empty());
    CHECK(h.writes.location_calls.empty());
    CHECK(mod.history().empty());
    CHECK_EQ(slice.get().history.size(), static_cast<std::size_t>(0));
    CHECK(mod.state().jobs.at("canc").phase == RelocateJobPhase::Cancelled);

    // Persisted Failed job restored from slice is retryable.
    Harness hf;
    hf.add_torrent(make_torrent("F1", "C:/src"));
    hf.qb.files["F1"] = files({{"Show/ep1.mkv", 100}});
    setup_nested_source(hf.fs);
    MemoryRelocateStateSlice fslice;
    const std::string failed_id = RelocateModule::job_id_for("F1", "C:/src", "C:/dst");
    auto failed = make_job(failed_id, RelocateJobPhase::Failed);
    failed.hashes = {"F1"};
    failed.mover = "F1";
    failed.files = {"Show/ep1.mkv"};
    failed.file_sizes = {{"Show/ep1.mkv", 100}};
    failed.last_error = "move_failed";
    fslice.state_.jobs[failed_id] = failed;
    auto fmod = hf.make_module();
    fmod.set_state_slice(fslice);
    o = fmod.retry_job(failed_id, false);
    CHECK(o.ok);
    CHECK_EQ(o.status, std::string("ok"));
    CHECK_EQ(fmod.state().jobs.at(failed_id).attempts, 2);
    CHECK_EQ(hf.transfer.calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(hf.writes.location_calls.size(), static_cast<std::size_t>(1));
    CHECK_EQ(fmod.history().size(), static_cast<std::size_t>(1));
    CHECK_EQ(fmod.history()[0].status, std::string("completed"));
    CHECK_EQ(fslice.get().history.size(), static_cast<std::size_t>(1));
}

void test_local_fs_names_and_early_guards() {
    const auto_qb::test::ScopedTempDir base("auto_qb_relocate_fs_coverage");
    std::error_code ec;

    auto path = [&](const std::string& name) {
        return (base / name).string();
    };

    LocalRelocateFs fs;
    CHECK(fs.probe("") == PathKind::Unknown);
    CHECK(fs.probe(path("missing")) == PathKind::Missing);

    std::filesystem::create_directories(base / "dir", ec);
    std::ofstream file(base / "dir" / "ep.mkv", std::ios::binary);
    file << "abc";
    file.close();
    CHECK(fs.probe(path("dir")) == PathKind::Directory);
    CHECK(fs.probe(path("dir/ep.mkv")) == PathKind::File);

    std::error_code link_ec;
    std::filesystem::create_symlink(base / "dir" / "ep.mkv", base / "link.mkv", link_ec);
    if (!link_ec) {
        CHECK(fs.probe(path("link.mkv")) == PathKind::File);
        const auto entries = fs.list(path("dir"));
        bool found_file = false;
        for (const auto& entry : entries) {
            if (entry.name == "ep.mkv") {
                found_file = true;
                CHECK(!entry.is_dir);
                CHECK(!entry.is_symlink);
                CHECK_EQ(entry.size, static_cast<std::int64_t>(3));
            }
        }
        CHECK(found_file);

        const auto link_entries = fs.list(path("."));
        bool found_link = false;
        for (const auto& entry : link_entries) {
            if (entry.name == "link.mkv") {
                found_link = true;
                CHECK(entry.is_symlink);
            }
        }
        CHECK(found_link);
    }

    CHECK(!fs.free_space("").has_value());
    CHECK(fs.free_space(path("dir")).has_value());

    std::string error;
    CHECK(!fs.move_tree(path("missing-source"), path("moved-missing"), error));
    CHECK(error.find("源路径不存在") != std::string::npos);

    std::filesystem::create_directories(base / "existing-source", ec);
    std::filesystem::create_directories(base / "existing-target", ec);
    CHECK(!fs.move_tree(path("existing-source"), path("existing-target"), error));
    CHECK(error.find("目标路径已存在") != std::string::npos);

    std::ofstream blocker(base / "blocker", std::ios::binary);
    blocker << "x";
    blocker.close();
    CHECK(!fs.move_tree(path("existing-source"), path("blocker" "/child" "/moved"), error));
    CHECK(error.find("创建目标父目录失败") != std::string::npos);

    std::filesystem::create_directories(base / "move-source" / "show", ec);
    std::ofstream moved_file(base / "move-source" / "show" / "a.txt");
    moved_file << "data";
    moved_file.close();
    CHECK(fs.move_tree(path("move-source"), path("moved-tree"), error));
    CHECK(std::filesystem::exists(base / "moved-tree" / "show" / "a.txt"));

    std::filesystem::create_directories(base / "cleanup" / "empty-child", ec);
    std::ofstream keep(base / "cleanup" / "keep.txt");
    keep << "x";
    keep.close();
    CHECK(fs.remove_empty_dirs(path("cleanup")));
    CHECK(!std::filesystem::exists(base / "cleanup" / "empty-child"));
    CHECK(std::filesystem::exists(base / "cleanup" / "keep.txt"));
    CHECK(fs.remove_empty_dirs(path("cleanup/keep.txt")));

    CHECK_EQ(RelocateModule::normalize_path("../relative/../child"), std::string("../child"));
    CHECK_EQ(RelocateModule::volume_of("/mnt/downloads"), std::string("/"));

    {
        Harness disabled(RelocateConfigView{});
        auto module = disabled.make_module();
        RelocateRequest request;
        const auto plan = module.precheck(request);
        CHECK(plan.verdict == RelocateVerdict::Blocked);
        CHECK(!plan.reasons.empty());
        const auto outcome = module.execute(request);
        CHECK(!outcome.ok);
        CHECK_EQ(outcome.code, std::string("relocate_disabled"));
    }

    {
        Harness h;
        auto module = h.make_module();
        RelocateRequest empty_hashes;
        empty_hashes.target = "C:/dst";
        const auto empty_plan = module.precheck(empty_hashes);
        CHECK(empty_plan.verdict == RelocateVerdict::Blocked);
        CHECK_EQ(empty_plan.reasons.front().gate, std::string("empty_hashes"));

        RelocateRequest empty_target;
        empty_target.hashes = {"T1"};
        const auto target_plan = module.precheck(empty_target);
        CHECK(target_plan.verdict == RelocateVerdict::Blocked);
        CHECK_EQ(target_plan.reasons.front().gate, std::string("invalid_target"));
    }
}

// ---------- State ledger 持久化: 序列化往返 / 损坏容错 / 切片重启恢复 ----------
void test_relocate_state_serialize_roundtrip() {
    RelocateState in;
    RelocateJob job;
    job.job_id = "job1";
    job.hashes = {"T1", "T2"};
    job.mover = "T1";
    job.source = "C:/src";
    job.target = "C:/dst";
    job.content_source = "Show";
    job.content_target = "Show";
    job.form = "direct";
    job.files = {"Show/ep1.mkv"};
    job.file_sizes = {{"Show/ep1.mkv", 100}};
    job.overwrite = true;
    job.phase = RelocateJobPhase::Moving;
    job.attempts = 2;
    job.rolled_back = true;
    job.save_path_updated = true;
    job.cleanup_done = true;
    job.regrouped = true;
    job.alias_paths = {"C:/src/Show", "C:/src/ep1.mkv"};
    job.last_error = "ep1 missing";
    job.created_at = 100.5;
    job.updated_at = 101.5;
    in.jobs["job1"] = std::move(job);
    RelocateHistoryEntry hist;
    hist.job_id = "job1";
    hist.hashes = {"T1"};
    hist.source = "C:/src";
    hist.target = "C:/dst";
    hist.form = "direct";
    hist.attempt = 1;
    hist.status = "completed";
    hist.save_path_updated = true;
    hist.cleanup_done = true;
    hist.created_at = 100.0;
    hist.finished_at = 102.0;
    in.history.push_back(std::move(hist));

    const auto out = parse_relocate_state(serialize_relocate_state(in));
    CHECK(in == out);
    CHECK_EQ(out.jobs.at("job1").alias_paths.size(), static_cast<std::size_t>(2));
    CHECK_EQ(out.jobs.at("job1").alias_paths.at(1), std::string("C:/src/ep1.mkv"));
}

void test_relocate_state_parse_broken_json() {
    CHECK(parse_relocate_state("{not json").jobs.empty());
    CHECK(parse_relocate_state("[]").jobs.empty());
    CHECK(parse_relocate_state("").jobs.empty());
    const auto ok = parse_relocate_state(
        R"({"jobs":{"j1":{"phase":"failed","hashes":["T1"]}},"history":[{"status":"failed"}]})");
    CHECK_EQ(ok.jobs.size(), static_cast<std::size_t>(1));
    CHECK_EQ(ok.history.size(), static_cast<std::size_t>(1));
}

void test_relocate_state_parse_wrong_type_tolerant() {
    // 字段值类型错乱(手改/旧版 ledger): 逐型守卫回落默认, 不抛 type_error 冒泡到启动恢复。
    const auto out = parse_relocate_state(
        R"({"jobs":{"j1":{
            "job_id": 123, "mover": ["T1"], "source": 42, "target": null,
            "content_source": {"a": 1}, "content_target": ["x"], "form": 7,
            "files": "not-array", "file_sizes": [1], "overwrite": "yes",
            "phase": 5, "attempts": "2", "rolled_back": "yes", "save_path_updated": 1,
            "cleanup_done": "nope", "regrouped": 3, "last_error": ["x"],
            "created_at": "100.5", "updated_at": [1]
        }},"history":[{"attempt":"1","rolled_back":"x","created_at":null}]})");
    CHECK_EQ(out.jobs.size(), static_cast<std::size_t>(1));
    const auto& j = out.jobs.at("j1");
    CHECK_EQ(j.attempts, 0);
    CHECK(!j.rolled_back);
    CHECK(!j.regrouped);
    CHECK_EQ(j.created_at, 0.0);
    CHECK_EQ(j.updated_at, 0.0);
    CHECK_EQ(out.history.size(), static_cast<std::size_t>(1));
    CHECK(!out.history.at(0).rolled_back);
}

void test_relocate_state_slice_restart_restore() {
    Harness h;
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}});
    h.fs.dir("C:/src");
    h.fs.dir("C:/src/Show");
    h.fs.file("C:/src/Show/ep1.mkv");
    auto mod = h.make_module();
    RelocateRequest req;
    req.hashes = {"T1"};
    req.target = "C:/dst";
    CHECK(mod.execute(req).ok);
    CHECK_EQ(h.slice.get().jobs.size(), static_cast<std::size_t>(1));
    CHECK_EQ(h.slice.get().history.size(), static_cast<std::size_t>(1));

    // 重启: 新模块从同一切片读回, jobs/history 不丢。
    auto mod2 = h.make_module();
    CHECK_EQ(mod2.state().jobs.size(), static_cast<std::size_t>(1));
    CHECK_EQ(mod2.state().history.size(), static_cast<std::size_t>(1));
}

// ---------- precheck-add(添加落点预检) ----------

RelocateJob active_add_job(const std::string& id, const std::string& source,
                           const std::string& content_source, const std::string& content_target,
                           const std::string& form) {
    RelocateJob j;
    j.job_id = id;
    j.hashes = {"T1"};
    j.mover = "T1";
    j.source = source;
    j.target = content_target;
    j.content_source = content_source;
    j.content_target = content_target;
    j.form = form;
    j.phase = RelocateJobPhase::Pending;
    j.attempts = 1;
    return j;
}

void test_precheck_add_blocked_param() {
    Harness h;
    auto mod = h.make_module();
    const auto r = mod.precheck_add("", "");
    CHECK_EQ(r.cls, "blocked");
    CHECK_EQ(r.reasons.at(0).gate, std::string("param"));
}

void test_precheck_add_ok_clean() {
    Harness h;
    auto mod = h.make_module();
    const auto r = mod.precheck_add("/data", "Show");
    CHECK_EQ(r.cls, "ok");
    CHECK(!r.actual_path.has_value());
    CHECK(!r.volume_free.has_value());
    CHECK(r.reasons.empty());
    CHECK_EQ(r.requested_path, std::string("/data/Show"));
}

void test_precheck_add_dir_scope_confirm() {
    Harness h;
    RelocateState state;
    state.jobs["jr-1"] = active_add_job("jr-1", "/scope", "/scope/Show", "/dst/Show", "dir_alias");
    auto mod = h.make_module();
    mod.apply_state(state);
    h.fs.free_by_path[RelocateModule::normalize_for_compare("/dst/Show")] =
        static_cast<std::int64_t>(2LL << 30);
    const auto r = mod.precheck_add("/scope", "Show/sub");
    CHECK_EQ(r.cls, "confirm");
    CHECK(r.actual_path.has_value());
    CHECK_EQ(*r.actual_path, std::string("/dst/Show/sub"));
    CHECK(r.volume_free.has_value());
    CHECK_EQ(*r.volume_free, static_cast<std::int64_t>(2LL << 30));
    CHECK_EQ(r.reasons.at(0).gate, std::string("alias_scope"));
}

void test_precheck_add_third_party_link() {
    Harness h;
    auto mod = h.make_module();
    LinkInfo link;
    link.is_link = true;
    link.kind = "symlink";
    link.target = "/real/dst";
    h.fs.link("/data/Show", link);
    const auto r = mod.precheck_add("/data", "Show");
    CHECK_EQ(r.cls, "confirm");
    CHECK(r.actual_path.has_value());
    CHECK_EQ(*r.actual_path, std::string("/real/dst"));
    CHECK_EQ(r.reasons.at(0).gate, std::string("alias_path"));
}

void test_precheck_add_file_scope_non_link_ok() {
    Harness h;
    RelocateState state;
    state.jobs["jr-2"] = active_add_job("jr-2", "/scope", "/scope/Show", "/dst/Show", "file_links");
    auto mod = h.make_module();
    mod.apply_state(state);
    const auto r = mod.precheck_add("/scope", "Show/ep1.mkv");
    CHECK_EQ(r.cls, "ok");
    CHECK(!r.actual_path.has_value());
    CHECK(!r.volume_free.has_value());
    CHECK(!r.notes.empty());
}

void test_precheck_add_file_scope_link_confirm() {
    Harness h;
    RelocateState state;
    state.jobs["jr-3"] = active_add_job("jr-3", "/scope", "/scope/Show", "/dst/Show", "file_links");
    auto mod = h.make_module();
    mod.apply_state(state);
    LinkInfo link;
    link.is_link = true;
    link.kind = "symlink";
    link.target = "/dst/Show/ep1.mkv";
    h.fs.link("/scope/Show/ep1.mkv", link);
    const auto r = mod.precheck_add("/scope", "Show/ep1.mkv");
    CHECK_EQ(r.cls, "confirm");
    CHECK(r.actual_path.has_value());
    CHECK_EQ(*r.actual_path, std::string("/dst/Show/ep1.mkv"));
    CHECK_EQ(r.reasons.at(0).gate, std::string("alias_file"));
}

// ---------- 别名建链 / 失败回滚 ----------

void test_alias_links_file_links_success() {
    Harness h;
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.add_torrent(make_torrent("T2", "C:/src"));
    h.qb.files["T1"] = files({{"ep1.mkv", 100}, {"ep2.mkv", 100}});
    h.fs.dir("C:/src");
    h.fs.file("C:/src/ep1.mkv");
    h.fs.file("C:/src/ep2.mkv");
    auto mod = h.make_module();
    RelocateRequest req;
    req.hashes = {"T1", "T2"};
    req.target = "C:/dst";
    req.confirm = true;
    const auto out = mod.execute(req);
    CHECK(out.ok);
    CHECK_EQ(h.fs.file_alias_calls.size(), 2U);
    CHECK_EQ(h.fs.file_alias_calls.at(0).first, std::string("C:/src/ep1.mkv"));
    CHECK_EQ(h.fs.file_alias_calls.at(0).second, std::string("C:/dst/ep1.mkv"));
    CHECK_EQ(mod.state().jobs.at(out.job_id).alias_paths.size(), 2U);
}

void test_alias_links_dir_alias_success() {
    auto cfg = enabled_config();
    cfg.alias_file_threshold = 1;
    Harness h(cfg);
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.add_torrent(make_torrent("T2", "C:/src"));
    h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}, {"Show/ep2.mkv", 100}});
    setup_nested_source(h.fs);
    auto mod = h.make_module();
    RelocateRequest req;
    req.hashes = {"T1", "T2"};
    req.target = "C:/dst";
    req.confirm = true;
    const auto out = mod.execute(req);
    CHECK(out.ok);
    CHECK_EQ(h.fs.dir_alias_calls.size(), 1U);
    CHECK_EQ(h.fs.dir_alias_calls.at(0).first, std::string("C:/src/Show"));
    CHECK_EQ(h.fs.dir_alias_calls.at(0).second, std::string("C:/dst/Show"));
}

void test_alias_link_failure_rollback() {
    Harness h;
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.add_torrent(make_torrent("T2", "C:/src"));
    h.qb.files["T1"] = files({{"ep1.mkv", 100}, {"ep2.mkv", 100}});
    h.fs.dir("C:/src");
    h.fs.file("C:/src/ep1.mkv");
    h.fs.file("C:/src/ep2.mkv");
    h.fs.fail_create_file = true;
    auto mod = h.make_module();
    RelocateRequest req;
    req.hashes = {"T1", "T2"};
    req.target = "C:/dst";
    req.confirm = true;
    const auto out = mod.execute(req);
    CHECK(!out.ok);
    CHECK_EQ(out.code, std::string("link_failed"));
    // 第一条已建链接被回滚删除; 第二条建链失败; 不下发 setLocation。
    CHECK_EQ(h.fs.removed_links.size(), 1U);
    CHECK(h.writes.location_calls.empty());
}

void test_set_location_failure_clears_alias_paths() {
    Harness h;
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.add_torrent(make_torrent("T2", "C:/src"));
    h.qb.files["T1"] = files({{"ep1.mkv", 100}, {"ep2.mkv", 100}});
    h.fs.dir("C:/src");
    h.fs.file("C:/src/ep1.mkv");
    h.fs.file("C:/src/ep2.mkv");
    h.writes.fail_location = true;
    auto mod = h.make_module();
    RelocateRequest req;
    req.hashes = {"T1", "T2"};
    req.target = "C:/dst";
    req.confirm = true;
    const auto out = mod.execute(req);
    CHECK(!out.ok);
    CHECK_EQ(out.code, std::string("set_location_failed"));
    const auto& job = mod.state().jobs.at(out.job_id);
    CHECK(job.alias_paths.empty());
    CHECK(!h.fs.removed_links.empty());
}

void test_orphan_dir_alias_recorded_in_alias_paths() {
    auto cfg = enabled_config();
    cfg.alias_file_threshold = 1;
    Harness h(cfg);
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.add_torrent(make_torrent("T2", "C:/src"));
    h.qb.files["T1"] = files({{"Show/ep1.mkv", 100}, {"Show/ep2.mkv", 100}});
    setup_nested_source(h.fs);
    // 盘上孤儿别名已指向目标: 不应重建, 但要入账。
    LinkInfo orphan;
    orphan.is_link = true;
    orphan.kind = "symlink";
    orphan.target = "C:/dst/Show";
    h.fs.link("C:/src/Show", orphan);
    auto mod = h.make_module();
    RelocateRequest req;
    req.hashes = {"T1", "T2"};
    req.target = "C:/dst";
    req.confirm = true;
    const auto out = mod.execute(req);
    CHECK(out.ok);
    CHECK(h.fs.dir_alias_calls.empty());
    const auto& job = mod.state().jobs.at(out.job_id);
    CHECK_EQ(job.alias_paths.size(), 1U);
    CHECK_EQ(job.alias_paths.at(0), std::string("C:/src/Show"));
}

void test_orphan_file_alias_recorded_in_alias_paths() {
    Harness h;
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.add_torrent(make_torrent("T2", "C:/src"));
    h.qb.files["T1"] = files({{"ep1.mkv", 100}, {"ep2.mkv", 100}});
    h.fs.dir("C:/src");
    h.fs.file("C:/src/ep1.mkv");
    h.fs.file("C:/src/ep2.mkv");
    LinkInfo orphan;
    orphan.is_link = true;
    orphan.kind = "symlink";
    orphan.target = "C:/dst/ep1.mkv";
    h.fs.link("C:/src/ep1.mkv", orphan);
    auto mod = h.make_module();
    RelocateRequest req;
    req.hashes = {"T1", "T2"};
    req.target = "C:/dst";
    req.confirm = true;
    const auto out = mod.execute(req);
    CHECK(out.ok);
    // 孤儿别名不重建, 只新建 ep2; 两条别名都入账。
    CHECK_EQ(h.fs.file_alias_calls.size(), 1U);
    CHECK_EQ(h.fs.file_alias_calls.at(0).first, std::string("C:/src/ep2.mkv"));
    const auto& job = mod.state().jobs.at(out.job_id);
    CHECK_EQ(job.alias_paths.size(), 2U);
    CHECK(std::find(job.alias_paths.begin(), job.alias_paths.end(),
                    std::string("C:/src/ep1.mkv")) != job.alias_paths.end());
}

void test_rollback_link_failure_recorded_in_error() {
    Harness h;
    h.add_torrent(make_torrent("T1", "C:/src"));
    h.add_torrent(make_torrent("T2", "C:/src"));
    h.qb.files["T1"] = files({{"ep1.mkv", 100}, {"ep2.mkv", 100}});
    h.fs.dir("C:/src");
    h.fs.file("C:/src/ep1.mkv");
    h.fs.file("C:/src/ep2.mkv");
    h.fs.fail_create_file = true;
    h.fs.fail_remove_link = true;
    auto mod = h.make_module();
    RelocateRequest req;
    req.hashes = {"T1", "T2"};
    req.target = "C:/dst";
    req.confirm = true;
    const auto out = mod.execute(req);
    CHECK(!out.ok);
    CHECK_EQ(out.code, std::string("link_failed"));
    CHECK(out.message.find("回滚删链") != std::string::npos);
}

void test_local_fs_junction_create_and_remove() {
    LocalRelocateFs fs;
    namespace fs_std = std::filesystem;
    const auto tmp = fs_std::temp_directory_path() / "qb_relocate_junction_test";
    std::error_code ec;
    fs_std::remove_all(tmp, ec);
    const auto target_dir = tmp / "target" / "Show";
    const auto link_dir = tmp / "src" / "Show";
    fs_std::create_directories(target_dir, ec);
    CHECK(!ec);
    {
        std::ofstream marker(target_dir / "ep1.mkv");
        marker << "x";
    }
    std::string error;
    CHECK(fs.create_dir_alias(link_dir.string(), target_dir.string(), error));
    const auto info = fs.link_info(link_dir.string());
    CHECK(info.is_link);
#ifdef _WIN32
    CHECK_EQ(info.kind, std::string("junction"));
#endif
    // 穿透: 经别名路径枚举到目标侧内容; 删链接后目标目录完好。
    const auto entries = fs.list(link_dir.string());
    bool found_marker = false;
    for (const auto& e : entries) {
        if (e.name == "ep1.mkv") found_marker = true;
    }
    CHECK(found_marker);
    CHECK(fs.probe(target_dir.string()) == PathKind::Directory);
    CHECK(fs.remove_link(link_dir.string(), error));
    CHECK(!fs_std::exists(link_dir, ec));
    CHECK(fs_std::exists(target_dir, ec));
    fs_std::remove_all(tmp, ec);  // 清理临时目录, 不留残留。
}

}  // namespace

int main() {
    test_path_helpers();
    test_local_fs_names_and_early_guards();
    test_normal_execute_and_idempotent();
    test_target_protection();
    test_partial_group_and_missing();
    test_cross_drive_and_space();
    test_failure_rollback_and_retry();
    test_dry_run_zero_write();
    test_state_slice_dedup_and_run_action();
    test_source_metadata_forms_idempotent_and_files_unknown();
    test_membership_gates();
    test_cleanup_and_regroup_failure_paths();
    test_run_action_parameter_mapping();
    test_retry_cancel_guards();
    test_relocate_state_serialize_roundtrip();
    test_relocate_state_parse_broken_json();
    test_relocate_state_parse_wrong_type_tolerant();
    test_relocate_state_slice_restart_restore();
    test_precheck_add_blocked_param();
    test_precheck_add_ok_clean();
    test_precheck_add_dir_scope_confirm();
    test_precheck_add_third_party_link();
    test_precheck_add_file_scope_non_link_ok();
    test_precheck_add_file_scope_link_confirm();
    test_alias_links_file_links_success();
    test_alias_links_dir_alias_success();
    test_alias_link_failure_rollback();
    test_set_location_failure_clears_alias_paths();
    test_orphan_dir_alias_recorded_in_alias_paths();
    test_orphan_file_alias_recorded_in_alias_paths();
    test_rollback_link_failure_recorded_in_error();
    test_local_fs_junction_create_and_remove();
    return auto_qb::test::finish("relocate");
}