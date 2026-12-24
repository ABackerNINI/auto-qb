#include "test_framework.hpp"

#include <chrono>
#include <memory>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/rules/rule_engine.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/write_actions/write_actions.hpp"

namespace {

class FakeWrites : public auto_qb::contracts::WriteActionsPort {
public:
    explicit FakeWrites(auto_qb::contracts::TorrentMutations& store) : store_(store) {}
    auto_qb::contracts::WriteReceipt add_tags(const std::vector<auto_qb::contracts::TorrentId>& hashes,
                                              const std::vector<std::string>& tags, bool dry_run) override {
        ++calls;
        last_tags = tags;
        if (fail) return auto_qb::contracts::WriteReceipt{"error", "add_tags", "boom"};
        if (!dry_run) store_.apply_add_tags(hashes, tags);
        return auto_qb::contracts::WriteReceipt{"ok", "add_tags", ""};
    }
    auto_qb::contracts::WriteReceipt remove_tags(const std::vector<auto_qb::contracts::TorrentId>&,
                                                const std::vector<std::string>&, bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "remove_tags", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt delete_tags(const std::vector<std::string>&, bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "delete_tags", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt create_category(const std::string&, bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "create_category", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt set_category(const std::vector<auto_qb::contracts::TorrentId>&, const std::string&,
                                                  bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "set_category", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt pause_torrents(const std::vector<auto_qb::contracts::TorrentId>&,
                                                    bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "pause", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt resume_torrents(const std::vector<auto_qb::contracts::TorrentId>&,
                                                     bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "resume", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt set_location(const std::vector<auto_qb::contracts::TorrentId>&, const std::string&,
                                                  bool dry_run) override {
        return auto_qb::contracts::WriteReceipt{"ok", "set_location", dry_run ? "dry_run" : ""};
    }
    auto_qb::contracts::WriteReceipt delete_torrents(const std::vector<auto_qb::contracts::TorrentId>&,
                                                    bool, bool) override {
        return auto_qb::contracts::WriteReceipt{"ok", "delete", ""};
    }
    int calls = 0;
    bool fail = false;
    std::vector<std::string> last_tags;

private:
    auto_qb::contracts::TorrentMutations& store_;
};

auto_qb::contracts::RuleView make_rule(const std::string& name, const std::string& trigger = "on_torrent_added",
                                       const std::string& condition = "", const std::vector<std::string>& tags = {"t"}) {
    auto_qb::contracts::RuleView rule;
    rule.group = "g";
    rule.name = name;
    rule.trigger = trigger;
    rule.size_condition = condition;
    rule.actions.push_back({"add_tags", tags});
    return rule;
}

auto_qb::contracts::Torrent make_torrent(const std::string& id, std::int64_t size) {
    auto_qb::contracts::Torrent t;
    t.id = id;
    t.name = id;
    t.size = size;
    return t;
}

}  // namespace

int main() {
    using auto_qb::rules::RuleEngine;
    // Pure parser matrix: empty condition matches, malformed/trailing units reject, numeric units work.
    CHECK(RuleEngine::matches_size("", 0));
    CHECK(RuleEngine::matches_size(">=0", 0));
    CHECK(RuleEngine::matches_size(">=1KiB", 1024));
    CHECK(!RuleEngine::matches_size(">=1KiB", 1023));
    CHECK(RuleEngine::matches_size("<=1.5KiB", 1536));
    CHECK(RuleEngine::matches_size("==1MiB", 1024 * 1024));
    CHECK(RuleEngine::matches_size("<=1KiB", 1024));
    CHECK(RuleEngine::matches_size(">1GiB", 1024LL * 1024 * 1024 + 1));
    CHECK(!RuleEngine::matches_size(">1GiB", 1024LL * 1024 * 1024));
    CHECK(RuleEngine::matches_size("<1KiB", 1023));
    CHECK(!RuleEngine::matches_size("<1KiB", 1024));
    CHECK(RuleEngine::matches_size("!=1KiB", 1025));
    CHECK(!RuleEngine::matches_size("!=1KiB", 1024));
    CHECK(!RuleEngine::matches_size(">=1KiBfoo", 2048));
    CHECK(!RuleEngine::matches_size(">=1..5KiB", 2048));
    CHECK(!RuleEngine::matches_size("1KiB", 2048));
    CHECK(!RuleEngine::matches_size(">=", 2048));
    CHECK(!RuleEngine::matches_size(">=abc", 2048));
    CHECK(!RuleEngine::matches_size(">=1KiB", 0));
    CHECK(!RuleEngine::matches_assignment(">= 2 MiB", 1024 * 1024));

    auto config = std::make_shared<auto_qb::contracts::ConfigView>();
    config->rules.push_back(make_rule("interval_only", "interval", "", {"interval-tag"}));
    config->rules.push_back(make_rule("empty_cond", "on_torrent_added", "", {"empty-tag"}));
    config->rules.push_back(make_rule("bad_cond", "on_torrent_added", ">=1KiBfoo", {"bad-tag"}));
    config->rules.push_back(make_rule("non_tag_action", "on_torrent_added", "", {"never-tag"}));
    config->rules.back().actions[0].type = "move_files";
    auto once = make_rule("once_rule", "on_torrent_added", "", {"once-tag"});
    once.execute_once = "once";
    config->rules.push_back(once);
    auto per_state = make_rule("per_state_rule", "on_torrent_added", "", {"state-tag"});
    per_state.execute_once = "per_state";
    config->rules.push_back(per_state);
    auto cooldown = make_rule("cooldown_rule", "on_torrent_added", "", {"cool-tag"});
    cooldown.cooldown = 10.0;
    config->rules.push_back(cooldown);

    auto_qb::torrent_store::TorrentStore store;
    auto_qb::contracts::SyncResult initial;
    initial.full_update = true;
    initial.torrents["aaa"] = make_torrent("aaa", 2048);
    initial.torrents["bbb"] = make_torrent("bbb", 2048);
    store.apply_sync(initial);
    FakeWrites writes(store);
    RuleEngine engine(config, store, writes);
    auto now = RuleEngine::Clock::time_point{};
    engine.set_clock([&] { return now; });

    // interval trigger must not run from TorrentAdded; empty condition and valid rules do.
    engine.on_torrent_added({"aaa", false});
    CHECK_EQ(writes.calls, 4);  // empty + once + per_state + cooldown (interval/bad_cond/non_tag skipped)
    CHECK_EQ(engine.applied_actions(), 4);
    CHECK(store.snapshot()->at("aaa").tags.contains("empty-tag"));
    CHECK(store.snapshot()->at("aaa").tags.contains("once-tag"));
    CHECK(store.snapshot()->at("aaa").tags.contains("state-tag"));
    CHECK(store.snapshot()->at("aaa").tags.contains("cool-tag"));
    CHECK(!store.snapshot()->at("aaa").tags.contains("interval-tag"));
    CHECK(!store.snapshot()->at("aaa").tags.contains("bad-tag"));

    // Second event for a new torrent: once is suppressed; per_state runs once per id; cooldown still blocks.
    now += std::chrono::seconds(1);
    engine.on_torrent_added({"bbb", false});
    CHECK_EQ(writes.calls, 6);  // empty_cond + per_state_rule|bbb
    CHECK(store.snapshot()->at("bbb").tags.contains("empty-tag"));
    CHECK(store.snapshot()->at("bbb").tags.contains("state-tag"));
    CHECK(!store.snapshot()->at("bbb").tags.contains("once-tag"));
    CHECK(!store.snapshot()->at("bbb").tags.contains("cool-tag"));

    // After cooldown expires, rule runs again; once/per_state remain suppressed for bbb.
    now += std::chrono::seconds(10);
    engine.on_torrent_added({"bbb", false});
    // empty-tag already present on bbb => skipped; per_state|bbb already executed; cooldown fires now.
    CHECK_EQ(writes.calls, 7);
    CHECK_EQ(engine.applied_actions(), 7);
    CHECK(store.snapshot()->at("bbb").tags.contains("cool-tag"));

    // Failed action must not update tags, not count, and short-circuits later actions on the same rule.
    auto fail_config = std::make_shared<auto_qb::contracts::ConfigView>();
    auto multi = make_rule("multi", "on_torrent_added", "", {"first"});
    multi.actions.push_back({"add_tags", {"second"}});
    fail_config->rules.push_back(multi);
    auto_qb::torrent_store::TorrentStore fail_store;
    fail_store.apply_sync(initial);
    FakeWrites fail_writes(fail_store);
    fail_writes.fail = true;
    RuleEngine fail_engine(fail_config, fail_store, fail_writes);
    fail_engine.on_torrent_added({"aaa", false});
    CHECK_EQ(fail_writes.calls, 1);
    CHECK_EQ(fail_engine.applied_actions(), 0);
    CHECK(fail_store.snapshot()->at("aaa").tags.empty());
    CHECK(fail_writes.last_tags == std::vector<std::string>{"first"});

    // Real WriteActions dry-run: ok/dry_run receipt, zero HTTP requests, store unchanged.
    auto_qb::contracts::QbConfigView qb_config;
    qb_config.host = "127.0.0.1";
    qb_config.port = 1;
    qb_config.base_url = "http://127.0.0.1:1";
    qb_config.api_key = "counting-key";
    auto_qb::qb_client::QbClient counting_qb(qb_config);
    auto_qb::torrent_store::TorrentStore dry_store;
    dry_store.apply_sync(initial);
    auto_qb::write_actions::WriteActions real_writes(counting_qb, dry_store);
    const auto dry_receipt = real_writes.add_tags({"aaa"}, {"dry-tag"}, true);
    CHECK_EQ(dry_receipt.status, std::string("ok"));
    CHECK_EQ(dry_receipt.detail, std::string("dry_run"));
    CHECK_EQ(counting_qb.request_count(), 0);
    CHECK(dry_store.snapshot()->at("aaa").tags.empty());
    const auto dry_delete = real_writes.delete_torrents({"aaa"}, true, true);
    CHECK_EQ(dry_delete.status, std::string("ok"));
    CHECK_EQ(dry_delete.detail, std::string("dry_run"));
    CHECK_EQ(counting_qb.request_count(), 0);

    auto dry_config = std::make_shared<auto_qb::contracts::ConfigView>();
    dry_config->rules.push_back(make_rule("dry_rule", "on_torrent_added", "", {"dry-tag"}));
    RuleEngine dry_engine(dry_config, dry_store, real_writes);
    dry_engine.on_torrent_added({"aaa", true});
    CHECK_EQ(dry_engine.applied_actions(), 0);
    CHECK(dry_store.snapshot()->at("aaa").tags.empty());
    CHECK_EQ(counting_qb.request_count(), 0);
    return auto_qb::test::finish("rules");
}