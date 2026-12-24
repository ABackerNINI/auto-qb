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
    auto_qb::contracts::WriteReceipt add_tags(const std::vector<std::string>& hashes,
                                              const std::vector<std::string>& tags, bool dry_run) override {
        records.push_back({"add_tags", hashes, tags, dry_run});
        return auto_qb::contracts::WriteReceipt{"ok", "add_tags", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt set_category(const std::vector<std::string>&, const std::string&,
                                                  bool dry_run) override {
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
        initial.torrents[id] = t;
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
        failing_initial.torrents[id] = t;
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
    return auto_qb::test::finish("maintenance");
}