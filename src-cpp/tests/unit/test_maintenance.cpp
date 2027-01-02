#include "test_framework.hpp"

#include <map>
#include <memory>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/maintenance/module.hpp"
#include "auto_qb/maintenance/pump.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"

namespace {

class FakeQb : public auto_qb::contracts::QbReadPort {
public:
    auto_qb::contracts::SyncResult sync_maindata(std::int64_t, bool) override { return {}; }
    std::string webapi_version() override { return "2.11.4"; }
    std::vector<auto_qb::contracts::TorrentFile> torrents_files(
        const auto_qb::contracts::TorrentId& id) override {
        ++files_calls[id];
        if (failing.count(id) != 0) throw std::runtime_error("files endpoint failed");
        return files[id];
    }
    std::vector<auto_qb::contracts::TrackerEntry> torrents_trackers(
        const auto_qb::contracts::TorrentId&) override {
        return {};
    }
    std::vector<auto_qb::contracts::Torrent> torrents_info() override { return {}; }
    std::map<std::string, std::vector<auto_qb::contracts::TorrentFile>> files;
    std::map<std::string, int> files_calls;
    std::set<std::string> failing;
};

struct RecordedWrite {
    std::string action;
    std::vector<std::string> hashes;
    std::vector<std::string> tags;
    bool dry_run = false;
};

class FakeWrites : public auto_qb::contracts::WriteActionsPort {
public:
    explicit FakeWrites(auto_qb::contracts::TorrentMutations* store = nullptr) : store_(store) {}
    auto_qb::contracts::WriteReceipt add_tags(const std::vector<std::string>& hashes,
                                              const std::vector<std::string>& tags, bool dry_run) override {
        records.push_back({"add_tags", hashes, tags, dry_run});
        if (!dry_run && store_) store_->apply_add_tags(hashes, tags);
        return auto_qb::contracts::WriteReceipt{"ok", "add_tags", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt remove_tags(const std::vector<std::string>& hashes,
                                                 const std::vector<std::string>& tags, bool dry_run) override {
        records.push_back({"remove_tags", hashes, tags, dry_run});
        if (!dry_run && store_) store_->apply_remove_tags(hashes, tags);
        return auto_qb::contracts::WriteReceipt{"ok", "remove_tags", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt delete_tags(const std::vector<std::string>& tags, bool dry_run) override {
        records.push_back({"delete_tags", {}, tags, dry_run});
        if (!dry_run && store_) store_->apply_delete_tags(tags);
        return auto_qb::contracts::WriteReceipt{"ok", "delete_tags", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt create_category(const std::string& category, bool dry_run) override {
        records.push_back({"create_category", {}, {category}, dry_run});
        if (!dry_run && create_category_fail) {
            return auto_qb::contracts::WriteReceipt{"error", "create_category", "injected failure"};
        }
        if (!dry_run && store_) store_->apply_add_category(category);
        return auto_qb::contracts::WriteReceipt{"ok", "create_category", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt set_category(const std::vector<std::string>& hashes, const std::string& category,
                                                  bool dry_run) override {
        records.push_back({"set_category", hashes, {category}, dry_run});
        if (!dry_run && set_category_fail) {
            return auto_qb::contracts::WriteReceipt{"error", "set_category", "injected failure"};
        }
        if (!dry_run && store_) store_->apply_set_category(hashes, category);
        return auto_qb::contracts::WriteReceipt{"ok", "set_category", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt pause_torrents(const std::vector<std::string>&, bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "pause", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt resume_torrents(const std::vector<std::string>&, bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "resume", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt set_location(const std::vector<std::string>&, const std::string&,
                                                  bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "set_location", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt delete_torrents(const std::vector<std::string>&, bool, bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "delete", dry_run ? "dry_run" : ""};
    }
    std::vector<RecordedWrite> records;
    bool create_category_fail = false;
    bool set_category_fail = false;

private:
    auto_qb::contracts::TorrentMutations* store_ = nullptr;
};

auto_qb::contracts::TorrentFile file(const std::string& name) {
    auto_qb::contracts::TorrentFile f;
    f.name = name;
    return f;
}

}  // namespace

int main() {
    using namespace auto_qb::maintenance;
    using Names = std::vector<std::string>;

    // Episode marker detection parity with Python core.episodes.
    CHECK(name_has_episode_marker("Show.S01E01-E05.1080p"));
    CHECK(name_has_episode_marker("Show.EP05"));
    CHECK(name_has_episode_marker("Show.第3集"));
    CHECK(name_has_episode_marker("Show.第01-05集"));
    CHECK(!name_has_episode_marker("Show.BD.BOX.Vol.1"));
    CHECK(!name_has_episode_marker("Movie.2024.1080p"));
    CHECK(!name_has_episode_marker(""));

    CHECK(extract_episodes_from_names({"EP01.mkv", "EP02.mkv", "EP03.mkv", "EP04.mkv", "EP05.mkv"}) ==
          std::vector<int>({1, 2, 3, 4, 5}));
    CHECK(extract_episodes_from_names({"EP01.mkv", "EP02.mkv", "Show.S01E05.mkv"}) ==
          std::vector<int>({1, 2, 5}));
    CHECK(extract_episodes_from_names({"第3集.mkv", "第04-06集.mkv"}) == std::vector<int>({3, 4, 5, 6}));
    CHECK(extract_episodes_from_names({"Movie.2024.1080p.mkv", "sample.mkv"}).empty());
    // Only video files contribute episodes.
    CHECK(extract_episodes_from_names({"第1集.jpg", "第2集.png", "EP01.srt", "EP02.ass"}).empty());
    CHECK(extract_episodes_from_names({"EP01.mkv", "EP02.mkv", "EP03.ass", "EP04.jpg"}) ==
          std::vector<int>({1, 2}));
    CHECK(extract_episodes_from_names({"Show.S01E05.ass"}).empty());
    // Directory segments are ignored (posix/backslash/multi-level).
    CHECK(extract_episodes_from_names({"Season 1/EP01.mkv", "Season 1/EP02.mkv"}) == std::vector<int>({1, 2}));
    CHECK(extract_episodes_from_names({"第1季\\EP01.mkv", "第1季\\EP02.mkv"}) == std::vector<int>({1, 2}));
    CHECK(extract_episodes_from_names({"Show.S02/第1集.mkv"}) == std::vector<int>({1}));
    CHECK(extract_episodes_from_names({"Show EP05/EP01.mkv"}) == std::vector<int>({1}));
    CHECK(extract_episodes_from_names({"Show.S01E05/EP01.mkv"}) == std::vector<int>({1}));
    CHECK(extract_episodes_from_names({"Show.S01E05\\E01.mkv"}) == std::vector<int>({1}));
    CHECK(extract_episodes_from_names({"Show.S01E05/EP05/EP01.mkv"}) == std::vector<int>({1}));
    // Bare numbers disabled; empty names skipped.
    CHECK(extract_episodes_from_names({"xx.mp4"}).empty());
    CHECK(extract_episodes_from_names({"Show.01.mkv", "xx.mp4"}).empty());
    CHECK(extract_episodes_from_names({"Show.E05.1080p.mkv", "Show.E05.mkv"}) == std::vector<int>({5}));
    CHECK(extract_episodes_from_names({"Show.Name.05.1080p.mkv"}).empty());
    CHECK(extract_episodes_from_names({"", "EP01.mkv"}) == std::vector<int>({1}));
    CHECK(extract_episodes_from_names({"2022.05.11_14.51.23.jpg", "EP01.mkv", "EP02.mkv"}) == std::vector<int>({1, 2}));
    // Pattern priority.
    CHECK(extract_episodes_from_names({"Show.S01E05.EP03.E04.mkv"}) == std::vector<int>({5}));
    CHECK(extract_episodes_from_names({"Show.EP03.E04.mkv"}) == std::vector<int>({3}));
    CHECK(extract_episodes_from_names({"Show.第3集.E05.mkv"}) == std::vector<int>({3}));
    CHECK(extract_episodes_from_names({"Show.第3-5集.S01E02.mkv"}) == std::vector<int>({3, 4, 5}));
    // tvshows-side forms intentionally not recognized.
    CHECK(extract_episodes_from_names({"Show.1x05.mkv"}).empty());
    CHECK(extract_episodes_from_names({"Show.第五集.mkv"}).empty());
    CHECK(extract_episodes_from_names({"Show.第5话.mkv"}).empty());
    CHECK(extract_episodes_from_names({"Show.第5話.mkv"}).empty());
    CHECK(extract_episodes_from_names({"Show.S01E05-E06.mkv"}) == std::vector<int>({5}));

    CHECK(extract_episodes_from_files({file("EP01.mkv"), file("EP02.mkv")}) == std::vector<int>({1, 2}));

    const std::string single = "zE${episode_first}";
    const std::string multi = "zE${episode_first}-${episode_last}";
    CHECK_EQ(format_episode_tag({1, 2, 3, 4, 5}, single, multi), std::string("zE1-5"));
    CHECK_EQ(format_episode_tag({1, 2, 3, 5}, single, multi), std::string(""));
    CHECK_EQ(format_episode_tag({3}, single, multi), std::string("zE3"));
    CHECK_EQ(format_episode_tag({}, single, multi), std::string(""));
    CHECK_EQ(format_episode_tag({3}, "E${episode_first}", "E${episode_first}-${episode_last}"), std::string("E3"));
    CHECK_EQ(format_episode_tag({1, 2, 3, 4, 5}, "E${episode_first}", "E${episode_first}-${episode_last}"),
             std::string("E1-5"));
    CHECK_EQ(format_episode_tag({1, 5}, "single", "multi"), std::string(""));

    // Module integration: only TorrentAdded tags new torrents; contiguous only; idempotent.
    FakeQb qb;
    auto_qb::torrent_store::TorrentStore store;
    auto_qb::contracts::SyncResult initial;
    initial.full_update = true;
    for (const std::string& id : {"H1", "H2", "H3", "H4", "H5"}) {
        auto_qb::contracts::Torrent t;
        t.id = id;
        t.hash_v1 = id;
        t.name = id;
        if (id == "H4") t.tags.insert("zE1");
        initial.torrents[id] = std::move(t);
    }
    store.apply_sync(initial);
    qb.files["H1"] = {file("Show.S01E01.mkv")};
    qb.files["H2"] = {file("EP01.mkv"), file("EP02.mkv"), file("EP03.mkv"), file("EP04.mkv"), file("EP05.mkv")};
    qb.files["H3"] = {file("EP01.mkv"), file("EP02.mkv"), file("EP03.mkv"), file("EP05.mkv")};
    qb.files["H4"] = {file("EP01.mkv")};
    qb.files["H5"] = {file("Show.S01E05.ass"), file("2022.05.11_14.51.23.jpg")};

    auto config = std::make_shared<auto_qb::contracts::ConfigView>();
    FakeWrites writes;
    MaintenanceModule module([&] { return config; }, qb, store, writes);
    for (const std::string& id : {"H1", "H2", "H3", "H4", "H5"}) {
        module.on_torrent_added({id, false});
    }
    // Disabled by default (conservative default): no file fetch, no writes.
    CHECK(writes.records.empty());
    CHECK(qb.files_calls.empty());

    config->add_episode_tags.enabled = true;
    module.on_full_round({false});  // refresh does not tag
    CHECK(writes.records.empty());
    for (const std::string& id : {"H1", "H2", "H3", "H4", "H5"}) {
        module.on_torrent_added({id, false});
    }
    CHECK_EQ(writes.records.size(), static_cast<std::size_t>(2));
    CHECK_EQ(writes.records[0].hashes.front(), std::string("H1"));
    CHECK(writes.records[0].tags == std::vector<std::string>({"zE1"}));
    CHECK_EQ(writes.records[1].hashes.front(), std::string("H2"));
    CHECK(writes.records[1].tags == std::vector<std::string>({"zE1-5"}));
    CHECK_EQ(qb.files_calls.at("H1"), 1);
    // H3 non-contiguous and H5 no video marker skip; H4 duplicate tag is idempotent.
    module.on_torrent_added({"H2", true});  // dry-run forwards flag, no state mutation
    CHECK_EQ(writes.records.size(), static_cast<std::size_t>(3));
    CHECK(writes.records.back().dry_run);

    // Files fetch failure is isolated: skip this event, keep processing later torrents.
    FakeQb failing_qb;
    failing_qb.failing.insert("BAD");
    failing_qb.files["GOOD"] = {file("EP07.mkv")};
    auto_qb::torrent_store::TorrentStore failing_store;
    auto_qb::contracts::SyncResult failing_initial;
    failing_initial.full_update = true;
    for (const std::string& id : {"BAD", "GOOD"}) {
        auto_qb::contracts::Torrent t;
        t.id = id;
        t.hash_v1 = id;
        failing_initial.torrents[id] = std::move(t);
    }
    failing_store.apply_sync(failing_initial);
    FakeWrites failing_writes;
    MaintenanceModule failing_module([&] { return config; }, failing_qb, failing_store, failing_writes);
    bool threw = false;
    try {
        failing_module.on_torrent_added({"BAD", false});
        failing_module.on_torrent_added({"GOOD", false});
    } catch (...) {
        threw = true;
    }
    CHECK(!threw);
    CHECK_EQ(failing_qb.files_calls.at("BAD"), 1);
    CHECK_EQ(failing_writes.records.size(), static_cast<std::size_t>(1));
    CHECK(failing_writes.records[0].hashes == std::vector<std::string>({"GOOD"}));
    CHECK(failing_writes.records[0].tags == std::vector<std::string>({"zE7"}));

    // match_tag_patterns mirrors exact / regex: search / :ignore_case suffix semantics.
    CHECK(match_tag_patterns("siteTag", {"siteTag"}));
    CHECK(!match_tag_patterns("SITETAG", {"siteTag"}));
    CHECK(match_tag_patterns("SITETAG", {"siteTag:ignore_case"}));
    CHECK(match_tag_patterns("prefix-abc-01", {"regex:abc"}));
    CHECK(match_tag_patterns("prefix-ABC-01", {"regex:abc:ignore_case"}));
    CHECK(!match_tag_patterns("prefix-ABC-01", {"regex:abc"}));
    CHECK(!match_tag_patterns("anything", {"regex:[invalid"}));
    CHECK(!match_tag_patterns("anything", {""}));

    // Maintenance tracker tags/category pipeline with dry-run zero-write and idempotency.
    auto_qb::torrent_store::TorrentStore tag_store;
    auto_qb::contracts::SyncResult tag_sync;
    tag_sync.full_update = true;
    auto_qb::contracts::Torrent tag_torrent;
    tag_torrent.id = "T";
    tag_torrent.hash_v1 = "T";
    tag_torrent.tracker = "https://tracker.example.com/announce";
    tag_torrent.tags = {"old-1", "sitetag"};
    tag_sync.torrents["T"] = std::move(tag_torrent);
    auto_qb::contracts::Torrent tag_torrent2;
    tag_torrent2.id = "T2";
    tag_torrent2.hash_v1 = "T2";
    tag_torrent2.tracker = "https://tracker.example.com/announce";
    tag_sync.torrents["T2"] = std::move(tag_torrent2);
    tag_store.apply_sync(tag_sync);
    FakeQb tag_qb;
    FakeWrites tag_writes(&tag_store);
    auto tag_config = std::make_shared<auto_qb::contracts::ConfigView>();
    auto_qb::contracts::TrackerConfigView site;
    site.name = "site";
    site.domains = {"example.com"};
    site.tags = {"siteTag"};
    site.remove_tags = {"regex:^old"};
    site.remove_similar_tags = true;
    tag_config->trackers.push_back(site);
    MaintenanceModule tag_module([&] { return tag_config; }, tag_qb, tag_store, tag_writes);

    CHECK(tag_module.handle_maintenance("T", true));
    CHECK_EQ(tag_writes.records.size(), static_cast<std::size_t>(3));
    CHECK(tag_writes.records[0].action == "add_tags");
    CHECK(tag_writes.records[0].tags == std::vector<std::string>({"siteTag"}));
    CHECK(tag_writes.records[0].dry_run);
    CHECK(tag_writes.records[1].action == "remove_tags");
    CHECK(tag_writes.records[1].tags == std::vector<std::string>({"old-1"}));
    CHECK(tag_writes.records[2].action == "remove_tags");
    CHECK(tag_writes.records[2].tags == std::vector<std::string>({"sitetag"}));
    // Dry-run did not mutate the store.
    CHECK(tag_store.find("T")->tags == std::set<std::string>({"old-1", "sitetag"}));
    CHECK(tag_module.handle_maintenance("T", false));
    CHECK_EQ(tag_writes.records.size(), static_cast<std::size_t>(6));
    CHECK(!tag_writes.records[3].dry_run);
    const auto after_tags = tag_store.find("T")->tags;
    CHECK(after_tags == std::set<std::string>({"siteTag"}));
    // Second run is a full no-op (already added/removed).
    CHECK(!tag_module.handle_maintenance("T", false));
    CHECK_EQ(tag_writes.records.size(), static_cast<std::size_t>(6));

    // on_change mode only refreshes on force/external tag change.
    tag_config->maintenance_tag_mode = "on_change";
    CHECK(!tag_module.handle_maintenance("T2", false));
    CHECK_EQ(tag_writes.records.size(), static_cast<std::size_t>(6));
    tag_module.mark_external_tag_change("T2");
    CHECK(tag_module.handle_maintenance("T2", false));
    CHECK_EQ(tag_writes.records.size(), static_cast<std::size_t>(7));
    CHECK(tag_writes.records.back().action == "add_tags");

    // Category create/set, overwrite guard and auto_categories state cleanup.
    auto_qb::torrent_store::TorrentStore cat_store;
    auto_qb::contracts::SyncResult cat_sync;
    cat_sync.full_update = true;
    auto_qb::contracts::Torrent cat_torrent;
    cat_torrent.id = "C";
    cat_torrent.hash_v1 = "C";
    cat_sync.torrents["C"] = std::move(cat_torrent);
    cat_store.apply_sync(cat_sync);
    FakeWrites cat_writes(&cat_store);
    auto cat_config = std::make_shared<auto_qb::contracts::ConfigView>();
    MaintenanceModule cat_module([&] { return cat_config; }, tag_qb, cat_store, cat_writes);
    CHECK(cat_module.set_category("C", "Anime", false, true));
    CHECK_EQ(cat_writes.records.size(), static_cast<std::size_t>(2));
    CHECK(cat_writes.records[0].action == "create_category");
    CHECK(cat_writes.records[0].tags == std::vector<std::string>({"Anime"}));
    CHECK(cat_writes.records[0].dry_run);
    CHECK(cat_writes.records[1].action == "set_category");
    CHECK(cat_module.state().auto_categories.empty());
    CHECK(cat_store.find("C")->category.empty());
    CHECK(cat_module.set_category("C", "Anime", false, false));
    CHECK_EQ(cat_writes.records.size(), static_cast<std::size_t>(4));
    CHECK(!cat_writes.records[3].dry_run);
    CHECK_EQ(cat_module.state().auto_categories.at("C"), std::string("Anime"));
    CHECK_EQ(cat_store.find("C")->category, std::string("Anime"));
    CHECK(!cat_module.set_category("C", "Anime", false, false));  // same category -> no action
    CHECK_EQ(cat_writes.records.size(), static_cast<std::size_t>(4));
    // Manual category not owned by auto state is preserved unless overwrite=true.
    cat_store.apply_set_category({"C"}, "Manual");
    const auto before_guard = cat_writes.records.size();
    CHECK(cat_module.set_category("C", "Other", false, false));
    CHECK_EQ(cat_writes.records.size(), before_guard);
    CHECK_EQ(cat_store.find("C")->category, std::string("Manual"));
    CHECK(cat_module.set_category("C", "Other", true, false));
    CHECK_EQ(cat_store.find("C")->category, std::string("Other"));
    CHECK_EQ(cat_module.state().auto_categories.at("C"), std::string("Other"));
    // Removed scan prunes only known entries; repeat is idempotent and does not create keys.
    CHECK_EQ(cat_module.on_removed_scan({"C", "never-seen"}), static_cast<std::size_t>(1));
    CHECK(cat_module.state().auto_categories.empty());
    CHECK_EQ(cat_module.on_removed_scan({"C"}), static_cast<std::size_t>(0));
    CHECK(cat_module.state().auto_categories.empty());

    // F16: 建分类失败不继续设置；设置失败不更新归属且可重试；dry-run 不触发失败注入。
    {
        auto_qb::torrent_store::TorrentStore f16_store;
        auto_qb::contracts::SyncResult f16_sync;
        f16_sync.full_update = true;
        auto_qb::contracts::Torrent f16_torrent;
        f16_torrent.id = "N1";
        f16_torrent.hash_v1 = "N1";
        f16_sync.torrents["N1"] = std::move(f16_torrent);
        f16_store.apply_sync(f16_sync);
        FakeWrites f16_writes(&f16_store);
        auto f16_config = std::make_shared<auto_qb::contracts::ConfigView>();
        MaintenanceModule f16_module([&] { return f16_config; }, tag_qb, f16_store, f16_writes);
        f16_writes.create_category_fail = true;
        f16_writes.set_category_fail = true;
        CHECK(f16_module.set_category("N1", "DryCat", false, true));  // dry-run 不触发失败
        CHECK_EQ(f16_writes.records.size(), static_cast<std::size_t>(2));
        CHECK(f16_writes.records[0].action == "create_category" && f16_writes.records[0].dry_run);
        CHECK(f16_writes.records[1].action == "set_category" && f16_writes.records[1].dry_run);
        CHECK(f16_module.state().auto_categories.empty());
        CHECK(f16_store.find("N1")->category.empty());

        f16_writes.set_category_fail = false;
        std::size_t before = f16_writes.records.size();
        CHECK(!f16_module.set_category("N1", "Anime", false, false));  // 建分类失败
        CHECK_EQ(f16_writes.records.size(), before + 1);
        CHECK(f16_writes.records.back().action == "create_category");
        CHECK(f16_module.state().auto_categories.empty());
        CHECK(f16_store.find("N1")->category.empty());

        f16_writes.create_category_fail = false;
        f16_writes.set_category_fail = true;
        before = f16_writes.records.size();
        CHECK(!f16_module.set_category("N1", "Anime", false, false));  // 分类已建，设置失败
        CHECK_EQ(f16_writes.records.size(), before + 2);
        CHECK(f16_writes.records[before].action == "create_category");
        CHECK(f16_writes.records[before + 1].action == "set_category");
        CHECK(f16_module.state().auto_categories.empty());  // 不产生错误的去重/归属标记
        CHECK(f16_store.find("N1")->category.empty());
        CHECK(f16_store.all_categories().contains("Anime"));

        f16_writes.set_category_fail = false;
        CHECK(f16_module.set_category("N1", "Anime", false, false));  // 后续可重试成功
        CHECK_EQ(f16_store.find("N1")->category, std::string("Anime"));
        CHECK_EQ(f16_module.state().auto_categories.at("N1"), std::string("Anime"));
    }

    // Global tag cleanup tasks: delete_tags and delete_tags_if_has_no_torrents.
    auto_qb::torrent_store::TorrentStore global_store;
    auto_qb::contracts::SyncResult global_sync;
    global_sync.full_update = true;
    auto_qb::contracts::Torrent global_torrent;
    global_torrent.id = "G";
    global_torrent.hash_v1 = "G";
    global_torrent.tags = {"zDrop", "zKeep", "usedOld"};
    global_sync.torrents["G"] = std::move(global_torrent);
    global_sync.tags = {"zDrop", "zKeep", "orphanOld", "unusedOld"};
    global_store.apply_sync(global_sync);
    FakeWrites global_writes(&global_store);
    auto global_config = std::make_shared<auto_qb::contracts::ConfigView>();
    global_config->delete_tags = {"zDrop", "regex:^orphan"};
    global_config->delete_tags_if_has_no_torrents = {"regex:.*Old$"};
    MaintenanceModule global_module([&] { return global_config; }, tag_qb, global_store, global_writes);
    CHECK_EQ(global_module.handle_delete_tags(true), static_cast<std::size_t>(2));
    CHECK_EQ(global_writes.records.size(), static_cast<std::size_t>(1));
    CHECK(global_writes.records[0].action == "delete_tags");
    CHECK(global_writes.records[0].dry_run);
    CHECK(global_writes.records[0].tags == std::vector<std::string>({"orphanOld", "zDrop"}));
    CHECK(global_store.all_tags().contains("zDrop"));  // dry-run zero state mutation
    CHECK_EQ(global_module.handle_delete_tags(false), static_cast<std::size_t>(2));
    CHECK(!global_writes.records.back().dry_run);
    CHECK(!global_store.all_tags().contains("zDrop"));
    CHECK(!global_store.all_tags().contains("orphanOld"));
    CHECK(!global_store.find("G")->tags.contains("zDrop"));
    CHECK(global_store.find("G")->tags.contains("zKeep"));
    // F2: 删除成功后下一轮不再命中（标签定义集合同步清掉）。
    CHECK_EQ(global_module.handle_delete_tags(true), static_cast<std::size_t>(0));
    CHECK_EQ(global_module.handle_delete_tags(false), static_cast<std::size_t>(0));
    CHECK_EQ(global_module.handle_delete_tags_if_has_no_torrents(true), static_cast<std::size_t>(1));
    CHECK_EQ(global_writes.records.back().action, std::string("delete_tags"));
    CHECK(global_writes.records.back().dry_run);
    CHECK(global_writes.records.back().tags == std::vector<std::string>({"unusedOld"}));
    CHECK(global_store.all_tags().contains("unusedOld"));
    CHECK_EQ(global_module.handle_delete_tags_if_has_no_torrents(false), static_cast<std::size_t>(1));
    CHECK(!global_writes.records.back().dry_run);
    CHECK(global_writes.records.back().tags == std::vector<std::string>({"unusedOld"}));
    CHECK_EQ(global_module.handle_delete_tags_if_has_no_torrents(false), static_cast<std::size_t>(0));

    // B7: HR automatic tag/category write chain (mirrors maintenance_mod.add_hr_tag_or_category).
    {
        auto_qb::torrent_store::TorrentStore hr_store;
        auto_qb::contracts::SyncResult hr_sync;
        hr_sync.full_update = true;
        auto mk = [](const std::string& id, const std::set<std::string>& tags,
                     const std::string& category, std::int64_t seeding, double ratio) {
            auto_qb::contracts::Torrent t;
            t.id = id;
            t.hash_v1 = id;
            t.tracker = "https://tracker.example.com/announce";
            t.tags = tags;
            t.category = category;
            t.seeding_time = seeding;
            t.ratio = ratio;
            t.total_size = 1000;
            t.downloaded = 1000;
            return t;
        };
        hr_sync.torrents["HR1"] = mk("HR1", {}, "", 10, 0.0);
        hr_sync.torrents["HR2"] = mk("HR2", {"old-excl"}, "", 10, 0.0);
        hr_sync.torrents["HR3"] = mk("HR3", {}, "ManualExcl", 10, 0.0);
        hr_sync.torrents["HR4"] = mk("HR4", {}, "", 900, 0.0);  // exempt old seed
        hr_sync.torrents["HR5"] = mk("HR5", {}, "", 900, 0.0);  // exempt but passive HR hit
        hr_sync.torrents["HR6"] = mk("HR6", {}, "", 10, 2.0);   // satisfied
        hr_sync.torrents["HR7"] = mk("HR7", {}, "", 10, 0.0);  // non-satisfied
        hr_sync.torrents["HR8"] = mk("HR8", {"HR"}, "", 10, 0.0);  // idempotent tag
        hr_store.apply_sync(hr_sync);

        auto hr_config = std::make_shared<auto_qb::contracts::ConfigView>();
        auto_qb::contracts::TrackerConfigView hr_site;
        hr_site.name = "site";
        hr_site.domains = {"example.com"};
        hr_site.hr.present = true;
        hr_site.hr.required_seeding_time = 100;
        hr_site.hr.extra_seeding_time = 100;  // req_total = 200; 3x baseline = 600
        hr_site.hr.required_seeding_time_raw = "100S";
        hr_site.hr.exclude_tags = {"old-excl"};
        hr_site.hr.exclude_categories = {"ManualExcl"};
        hr_site.hr.add_tag = "HR";
        hr_site.hr.add_category = "HRCat";
        hr_site.hr.overwrite_category = false;
        hr_site.hr.add_tag_for_satisfied = "HR-Done";
        hr_site.hr.add_category_for_satisfied = "HRCatDone";
        hr_site.hr.overwrite_category_for_satisfied = true;
        hr_config->trackers.push_back(hr_site);

        FakeQb hr_qb;
        FakeWrites hr_writes(&hr_store);
        MaintenanceModule hr_module([&] { return hr_config; }, hr_qb, hr_store, hr_writes);

        // Default: no verdict provider -> chain conservatively skips.
        CHECK(!hr_module.handle_maintenance("HR1", false));
        CHECK(hr_writes.records.empty());

        auto verdict = [&](bool satisfied, bool released, bool is_hr) {
            hr_module.set_hr_verdict_provider(
                [satisfied, released, is_hr](const auto&) -> std::optional<HrWriteVerdict> {
                    HrWriteVerdict v;
                    v.satisfied = satisfied;
                    v.has_judgement = released || is_hr;
                    v.judged_released = released;
                    v.judged_is_hr = is_hr;
                    return v;
                });
        };

        // Provider returns nullopt -> skip.
        hr_module.set_hr_verdict_provider(
            [](const auto&) -> std::optional<HrWriteVerdict> { return std::nullopt; });
        CHECK(!hr_module.handle_maintenance("HR1", false));
        CHECK(hr_writes.records.empty());

        // Gate 2: excluded by tag / category -> skip, no withdrawal.
        verdict(false, false, false);
        CHECK(!hr_module.handle_maintenance("HR2", false));
        CHECK(!hr_module.handle_maintenance("HR3", false));
        CHECK(hr_writes.records.empty());

        // Gate 3: released/terminal record -> skip.
        verdict(false, true, false);
        CHECK(!hr_module.handle_maintenance("HR1", false));
        CHECK(hr_writes.records.empty());

        auto find_rec = [&](const std::string& act) -> const RecordedWrite* {
            for (const auto& r : hr_writes.records) {
                if (r.action == act) return &r;
            }
            return nullptr;
        };

        // Gate 4: exempt old seed past 3x baseline -> skip; passive HR hit bypasses.
        verdict(false, false, false);
        CHECK(!hr_module.handle_maintenance("HR4", false));
        CHECK(hr_writes.records.empty());
        verdict(false, false, true);
        CHECK(hr_module.handle_maintenance("HR5", false));
        const RecordedWrite* hr5_tag = find_rec("add_tags");
        CHECK(hr5_tag != nullptr);
        CHECK(hr5_tag->tags == std::vector<std::string>({"HR"}));

        // Satisfied branch: satisfied tag + category with satisfied overwrite flag.
        hr_writes.records.clear();
        verdict(true, false, false);
        CHECK(hr_module.handle_maintenance("HR6", false));
        const RecordedWrite* hr6_tag = find_rec("add_tags");
        const RecordedWrite* hr6_cat = find_rec("set_category");
        CHECK(hr6_tag != nullptr);
        CHECK(hr6_tag->tags == std::vector<std::string>({"HR-Done"}));
        CHECK(hr6_cat != nullptr);
        CHECK(hr6_cat->tags == std::vector<std::string>({"HRCatDone"}));

        // Non-satisfied branch: HR tag + HR category with local overwrite flag.
        hr_writes.records.clear();
        verdict(false, false, false);
        CHECK(hr_module.handle_maintenance("HR7", false));
        const RecordedWrite* hr7_tag = find_rec("add_tags");
        const RecordedWrite* hr7_cat = find_rec("set_category");
        CHECK(hr7_tag != nullptr);
        CHECK(hr7_tag->tags == std::vector<std::string>({"HR"}));
        CHECK(hr7_cat != nullptr);
        CHECK(hr7_cat->tags == std::vector<std::string>({"HRCat"}));

        // Idempotent: tag already present -> no duplicate add_tags write.
        hr_writes.records.clear();
        verdict(false, false, false);
        CHECK(hr_module.handle_maintenance("HR8", false));
        CHECK(find_rec("add_tags") == nullptr);  // HR tag already in torrent
        CHECK(find_rec("set_category") != nullptr);

        // Dry-run forwards to writes and mutates no store state.
        hr_writes.records.clear();
        verdict(true, false, false);
        CHECK(hr_module.handle_maintenance("HR1", true));
        CHECK(!hr_writes.records.empty());
        CHECK(hr_writes.records.back().dry_run);
        CHECK(hr_store.find("HR1")->tags.empty());
        CHECK(hr_store.find("HR1")->category.empty());

        // Write failure path: category write receipt error -> no auto-category state
        // is recorded (mirrors existing F16 semantics), tag side still deduped.
        auto_qb::contracts::Torrent fail_t;
        fail_t.id = "HR9";
        fail_t.hash_v1 = "HR9";
        fail_t.tracker = "https://tracker.example.com/announce";
        fail_t.seeding_time = 10;
        auto_qb::contracts::SyncResult fail_sync;
        fail_sync.full_update = true;
        fail_sync.torrents["HR9"] = std::move(fail_t);
        auto_qb::torrent_store::TorrentStore fail_store;
        fail_store.apply_sync(fail_sync);
        FakeWrites fail_writes(&fail_store);
        fail_writes.set_category_fail = true;
        MaintenanceModule fail_module([&] { return hr_config; }, hr_qb, fail_store, fail_writes);
        fail_module.set_hr_verdict_provider(
            [](const auto&) -> std::optional<HrWriteVerdict> {
                HrWriteVerdict v;
                return v;
            });
        (void)fail_module.handle_maintenance("HR9", false);
        CHECK(!fail_writes.records.empty());
        CHECK(fail_writes.records.back().action == "set_category");
        CHECK(fail_module.state().auto_categories.empty());
        CHECK(fail_store.find("HR9")->category.empty());

        // Gate 1: tracker matched but no HR rule -> no writes, provider ignored.
        auto_qb::contracts::TrackerConfigView nohr_site = hr_site;
        nohr_site.hr.present = false;
        nohr_site.hr.add_tag = "";
        nohr_site.hr.add_category = "";
        nohr_site.hr.add_tag_for_satisfied = "";
        nohr_site.hr.add_category_for_satisfied = "";
        auto nohr_config = std::make_shared<auto_qb::contracts::ConfigView>();
        nohr_config->trackers.push_back(nohr_site);
        MaintenanceModule nohr_module([&] { return nohr_config; }, hr_qb, hr_store, hr_writes);
        verdict(true, false, false);
        CHECK(!nohr_module.handle_maintenance("HR6", false));
    }

    // ---- B6 maintenance pump: throttle / budget / counters / dry-run zero-write ----
    {
        auto pump_cfg = std::make_shared<auto_qb::contracts::ConfigView>();
        auto pump_rt = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
        pump_rt->interval = 60.0;
        pump_rt->max_tasks_per_tick = 20;
        pump_cfg->runtime = pump_rt;

        auto_qb::torrent_store::TorrentStore pump_store;
        auto_qb::contracts::SyncResult p_sync;
        p_sync.full_update = true;
        for (const std::string& id : {"P1", "P2", "P3", "P4", "P5"}) {
            auto_qb::contracts::Torrent t;
            t.id = id;
            t.hash_v1 = id;
            t.name = id;
            p_sync.torrents[id] = std::move(t);
        }
        pump_store.apply_sync(p_sync);

        FakeQb pump_qb;
        FakeWrites pump_writes;
        MaintenanceModule pump_module([&] { return pump_cfg; }, pump_qb, pump_store, pump_writes);

        double clock = 1000.0;
        MaintenancePump pump([&] { return pump_cfg; }, pump_store, pump_module,
                             [&clock] { return clock; });

        // First tick is due (never ran): no tracker rule -> every row gated/skipped, zero writes.
        pump.tick(false);
        CHECK(pump.status().last_reason == "ok");
        CHECK(pump.status().evaluated == 5u);
        CHECK(pump.status().acted == 0u);
        CHECK(pump.status().skipped == 5u);
        CHECK(pump_writes.records.empty());

        // Inside interval: not triggered; counters reflect an empty pass.
        clock += 10.0;
        pump.tick(false);
        CHECK(pump.status().last_reason == "interval_not_elapsed");
        CHECK(pump.status().evaluated == 0u);

        // Past interval: due again, full pass.
        clock += 60.0;
        pump.tick(false);
        CHECK(pump.status().last_reason == "ok");
        CHECK(pump.status().evaluated == 5u);

        // trigger_once bypasses throttle.
        pump.trigger_once(false);
        CHECK(pump.status().last_reason == "ok");
        CHECK(pump.status().evaluated == 5u);
    }

    // Budget: per-tick cap walks the cursor across passes and wraps around.
    {
        auto b_cfg = std::make_shared<auto_qb::contracts::ConfigView>();
        auto b_rt = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
        b_rt->interval = 60.0;
        b_rt->max_tasks_per_tick = 2;
        b_cfg->runtime = b_rt;

        auto_qb::torrent_store::TorrentStore b_store;
        auto_qb::contracts::SyncResult b_sync;
        b_sync.full_update = true;
        for (const std::string& id : {"B1", "B2", "B3", "B4", "B5"}) {
            auto_qb::contracts::Torrent t;
            t.id = id;
            t.hash_v1 = id;
            t.name = id;
            b_sync.torrents[id] = std::move(t);
        }
        b_store.apply_sync(b_sync);

        FakeQb b_qb;
        FakeWrites b_writes;
        MaintenanceModule b_module([&] { return b_cfg; }, b_qb, b_store, b_writes);
        MaintenancePump b_pump([&] { return b_cfg; }, b_store, b_module, [] { return 0.0; });

        b_pump.tick(false);
        CHECK(b_pump.status().evaluated == 2u);
        b_pump.trigger_once(false);
        CHECK(b_pump.status().evaluated == 2u);
        b_pump.trigger_once(false);
        CHECK(b_pump.status().evaluated == 1u);
        b_pump.trigger_once(false);  // cursor wrapped
        CHECK(b_pump.status().evaluated == 2u);
    }

    // Empty snapshot: honest no_snapshot pass, no writes.
    {
        auto e_cfg = std::make_shared<auto_qb::contracts::ConfigView>();
        e_cfg->runtime = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
        auto_qb::torrent_store::TorrentStore e_empty;
        FakeQb e_qb;
        FakeWrites e_writes;
        MaintenanceModule e_module([&] { return e_cfg; }, e_qb, e_empty, e_writes);
        MaintenancePump e_pump([&] { return e_cfg; }, e_empty, e_module, [] { return 0.0; });
        e_pump.tick(false);
        CHECK(e_pump.status().last_reason == "no_snapshot");
        CHECK(e_pump.status().evaluated == 0u);
        CHECK(e_writes.records.empty());
    }

    // Global cleanup: delete_tags / delete_tags_if_has_no_torrents fire once per due round,
    // dry-run forwards and writes no store state; counters record tasks and matched tags.
    {
        auto g_cfg = std::make_shared<auto_qb::contracts::ConfigView>();
        auto g_rt = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
        g_rt->interval = 60.0;
        g_rt->max_tasks_per_tick = 20;
        g_cfg->runtime = g_rt;
        g_cfg->delete_tags = {"OldA"};
        g_cfg->delete_tags_if_has_no_torrents = {"GhostTag"};

        auto_qb::torrent_store::TorrentStore g_store;
        auto_qb::contracts::SyncResult g_sync;
        g_sync.full_update = true;
        auto_qb::contracts::Torrent g1;
        g1.id = "G1";
        g1.hash_v1 = "G1";
        g1.name = "G1";
        g1.tags = {"OldA", "Keep"};
        auto_qb::contracts::Torrent g2;
        g2.id = "G2";
        g2.hash_v1 = "G2";
        g2.name = "G2";
        g2.tags = {"OldB"};
        g_sync.torrents["G1"] = std::move(g1);
        g_sync.torrents["G2"] = std::move(g2);
        g_store.apply_sync(g_sync);

        FakeQb g_qb;
        FakeWrites g_writes(&g_store);
        MaintenanceModule g_module([&] { return g_cfg; }, g_qb, g_store, g_writes);
        MaintenancePump g_pump([&] { return g_cfg; }, g_store, g_module, [] { return 0.0; });

        // Dry-run first: handler counted, record marked dry_run, store tags intact.
        g_pump.tick(true);
        CHECK(g_pump.status().global_tasks == 2u);
        CHECK(g_pump.status().cleaned == 1u);  // OldA matched; GhostTag unmatched
        CHECK(!g_writes.records.empty());
        CHECK(g_writes.records.back().dry_run);
        CHECK(g_store.find("G1")->tags.contains("OldA"));

        // Real run: non-dry record, OldA removed from store.
        g_writes.records.clear();
        g_pump.trigger_once(false);
        CHECK(g_pump.status().global_tasks == 2u);
        CHECK(g_writes.records.back().action == "delete_tags");
        CHECK(!g_writes.records.back().dry_run);
        CHECK(!g_store.find("G1")->tags.contains("OldA"));
    }

    // Budget clamp: negative / zero / over-cap values fall back to the default 20.
    {
        for (const int raw_budget : {-1, 0, 999}) {
            auto c_cfg = std::make_shared<auto_qb::contracts::ConfigView>();
            auto c_rt = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
            c_rt->interval = 60.0;
            c_rt->max_tasks_per_tick = raw_budget;
            c_cfg->runtime = c_rt;

            auto_qb::torrent_store::TorrentStore c_store;
            auto_qb::contracts::SyncResult c_sync;
            c_sync.full_update = true;
            for (int i = 1; i <= 22; ++i) {
                auto_qb::contracts::Torrent t;
                t.id = "C" + std::to_string(i);
                t.hash_v1 = t.id;
                t.name = t.id;
                c_sync.torrents[t.id] = std::move(t);
            }
            c_store.apply_sync(c_sync);

            FakeQb c_qb;
            FakeWrites c_writes;
            MaintenanceModule c_module([&] { return c_cfg; }, c_qb, c_store, c_writes);
            MaintenancePump c_pump([&] { return c_cfg; }, c_store, c_module, [] { return 0.0; });
            c_pump.tick(false);
            CHECK(c_pump.status().evaluated == 20u);
        }
    }

    // Cursor locates by seed id: replacing the snapshot (rows deleted/added) relocates the
    // cursor instead of drifting by row index.
    {
        auto r_cfg = std::make_shared<auto_qb::contracts::ConfigView>();
        auto r_rt = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
        r_rt->interval = 60.0;
        r_rt->max_tasks_per_tick = 2;
        r_cfg->runtime = r_rt;

        auto_qb::torrent_store::TorrentStore r_store;
        auto fill = [&](const std::vector<std::string>& ids) {
            auto_qb::contracts::SyncResult sync;
            sync.full_update = true;
            for (const auto& id : ids) {
                auto_qb::contracts::Torrent t;
                t.id = id;
                t.hash_v1 = id;
                t.name = id;
                sync.torrents[id] = std::move(t);
            }
            r_store.apply_sync(sync);
        };
        fill({"R1", "R2", "R3", "R4", "R5"});

        FakeQb r_qb;
        FakeWrites r_writes;
        MaintenanceModule r_module([&] { return r_cfg; }, r_qb, r_store, r_writes);
        MaintenancePump r_pump([&] { return r_cfg; }, r_store, r_module, [] { return 0.0; });

        r_pump.tick(false);
        CHECK(r_pump.status().evaluated == 2u);

        // Replace the whole snapshot: old cursor id R3 is gone; relocate to begin, no crash.
        fill({"N1", "N2", "N3"});
        r_pump.trigger_once(false);
        CHECK(r_pump.status().last_reason == "ok");
        CHECK(r_pump.status().evaluated == 2u);
    }

    // queue_rebuilt 相位: 模块回调计数 + 经 hook 通知泵重置节流/游标(全局清理按新配置重入队);
    // 事件本身零写; dry-run 门禁仍在各写动作链内。
    {
        auto q_cfg = std::make_shared<auto_qb::contracts::ConfigView>();
        auto q_rt = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
        q_rt->interval = 60.0;
        q_rt->max_tasks_per_tick = 20;
        q_cfg->runtime = q_rt;
        q_cfg->delete_tags = {"OldA"};

        auto_qb::torrent_store::TorrentStore q_store;
        auto_qb::contracts::SyncResult q_sync;
        q_sync.full_update = true;
        auto_qb::contracts::Torrent q1;
        q1.id = "Q1";
        q1.hash_v1 = "Q1";
        q1.name = "Q1";
        q1.tags = {"OldA"};
        q_sync.torrents["Q1"] = std::move(q1);
        q_store.apply_sync(q_sync);

        FakeQb q_qb;
        FakeWrites q_writes(&q_store);
        MaintenanceModule q_module([&] { return q_cfg; }, q_qb, q_store, q_writes);
        double q_clock = 1000.0;
        MaintenancePump q_pump([&] { return q_cfg; }, q_store, q_module,
                               [&q_clock] { return q_clock; });
        q_module.set_rebuild_hook([&q_pump] { q_pump.note_queue_rebuilt(); });

        auto_qb::sync_pipeline::StageBoard q_board;
        q_board.subscribe(q_module);

        // 首拍到到期跑一轮; interval 内再 tick 被节流挡住。
        q_pump.tick(false);
        CHECK(q_pump.status().last_reason == "ok");
        q_clock += 10.0;
        q_pump.tick(false);
        CHECK(q_pump.status().last_reason == "interval_not_elapsed");

        // queue_rebuilt: 模块计数 +1, hook 重置泵节流/游标; 事件本身零写动作。
        q_writes.records.clear();
        q_board.emit_queue_rebuilt();
        CHECK_EQ(q_module.queue_rebuilt_count(), static_cast<std::size_t>(1));
        CHECK_EQ(q_pump.status().rebuilt, static_cast<std::size_t>(1));
        CHECK(q_writes.records.empty());

        // 节流解除: 下一拍到期重跑一轮(游标回起点), 不被 interval 挡住。
        q_clock += 10.0;
        q_pump.tick(false);
        CHECK(q_pump.status().last_reason == "ok");

        // dry-run tick: 重入队/事件本身零写, 门禁在各写动作链内。
        q_writes.records.clear();
        q_pump.tick(true);
        CHECK(q_writes.records.empty());
    }

    // rebuild_hook_ 未设: emit 不崩, 模块计数照常 +1, 不触达任何泵。
    {
        auto h_cfg = std::make_shared<auto_qb::contracts::ConfigView>();
        auto h_rt = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
        h_rt->interval = 60.0;
        h_cfg->runtime = h_rt;
        auto_qb::torrent_store::TorrentStore h_store;
        FakeQb h_qb;
        FakeWrites h_writes(&h_store);
        MaintenanceModule h_module([&] { return h_cfg; }, h_qb, h_store, h_writes);        auto_qb::sync_pipeline::StageBoard h_board;
        h_board.subscribe(h_module);
        h_board.emit_queue_rebuilt();  // 无 hook: 不得空指针崩
        CHECK_EQ(h_module.queue_rebuilt_count(), static_cast<std::size_t>(1));
        CHECK(h_writes.records.empty());
    }

    return auto_qb::test::finish("maintenance");
}