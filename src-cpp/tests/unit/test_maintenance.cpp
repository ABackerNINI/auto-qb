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

    return auto_qb::test::finish("maintenance");
}