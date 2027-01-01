#include "test_framework.hpp"

#include <chrono>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <set>
#include <sstream>
#include <string>
#include <vector>

#include <nlohmann/json.hpp>

#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/rules/rule_engine.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/write_actions/write_actions.hpp"

namespace {

using auto_qb::contracts::ConfigView;
using auto_qb::contracts::RuleActionRequest;
using auto_qb::contracts::RuleActionStatus;
using auto_qb::contracts::RuleActionView;
using auto_qb::contracts::RuleConditionView;
using auto_qb::contracts::RuleView;
using auto_qb::contracts::Torrent;
using auto_qb::contracts::TrackerConfigView;
using auto_qb::contracts::WriteReceipt;

struct WriteCall {
    std::string action;
    std::vector<std::string> hashes;
    std::vector<std::string> args;
    std::string text;
    int value = 0;
    bool dry_run = false;
};

class FakeWrites : public auto_qb::contracts::WriteActionsPort {
public:
    explicit FakeWrites(auto_qb::contracts::TorrentMutations& store) : store_(store) {}

    WriteReceipt add_tags(const std::vector<std::string>& hashes, const std::vector<std::string>& tags,
                          bool dry_run) override {
        calls.push_back({"add_tags", hashes, tags, "", 0, dry_run});
        if (fail_all || any_failed_tag(tags)) return {"error", "add_tags", "boom"};
        if (!dry_run) store_.apply_add_tags(hashes, tags);
        return {"ok", "add_tags", dry_run ? "dry_run" : ""};
    }
    WriteReceipt remove_tags(const std::vector<std::string>& hashes, const std::vector<std::string>& tags,
                             bool dry_run) override {
        calls.push_back({"remove_tags", hashes, tags, "", 0, dry_run});
        if (fail_all) return {"error", "remove_tags", "boom"};
        if (!dry_run) store_.apply_remove_tags(hashes, tags);
        return {"ok", "remove_tags", dry_run ? "dry_run" : ""};
    }
    WriteReceipt delete_tags(const std::vector<std::string>& tags, bool dry_run) override {
        calls.push_back({"delete_tags", {}, tags, "", 0, dry_run});
        return {"ok", "delete_tags", dry_run ? "dry_run" : ""};
    }
    WriteReceipt create_category(const std::string& category, bool dry_run) override {
        calls.push_back({"create_category", {}, {}, category, 0, dry_run});
        if (fail_all) return {"error", "create_category", "boom"};
        if (!dry_run) store_.apply_add_category(category);
        return {"ok", "create_category", dry_run ? "dry_run" : ""};
    }
    WriteReceipt set_category(const std::vector<std::string>& hashes, const std::string& category,
                              bool dry_run) override {
        calls.push_back({"set_category", hashes, {}, category, 0, dry_run});
        if (fail_all) return {"error", "set_category", "boom"};
        if (!dry_run) store_.apply_set_category(hashes, category);
        return {"ok", "set_category", dry_run ? "dry_run" : ""};
    }
    WriteReceipt pause_torrents(const std::vector<std::string>& hashes, bool dry_run) override {
        calls.push_back({"pause", hashes, {}, "", 0, dry_run});
        if (fail_all) return {"error", "pause", "boom"};
        return {"ok", "pause", dry_run ? "dry_run" : ""};
    }
    WriteReceipt resume_torrents(const std::vector<std::string>& hashes, bool dry_run) override {
        calls.push_back({"resume", hashes, {}, "", 0, dry_run});
        if (fail_all) return {"error", "resume", "boom"};
        return {"ok", "resume", dry_run ? "dry_run" : ""};
    }
    WriteReceipt set_location(const std::vector<std::string>& hashes, const std::string& location,
                              bool dry_run) override {
        calls.push_back({"set_location", hashes, {}, location, 0, dry_run});
        if (fail_all) return {"error", "set_location", "boom"};
        return {"ok", "set_location", dry_run ? "dry_run" : ""};
    }
    WriteReceipt delete_torrents(const std::vector<std::string>& hashes, bool, bool dry_run) override {
        calls.push_back({"delete", hashes, {}, "", 0, dry_run});
        return {"ok", "delete", ""};
    }
    WriteReceipt reannounce_torrents(const std::vector<std::string>& hashes, bool dry_run) override {
        calls.push_back({"reannounce", hashes, {}, "", 0, dry_run});
        if (fail_all) return {"error", "reannounce", "boom"};
        return {"ok", "reannounce", dry_run ? "dry_run" : ""};
    }
    WriteReceipt set_upload_limit(const std::vector<std::string>& hashes, int bytes_per_second,
                                  bool dry_run) override {
        calls.push_back({"set_upload_limit", hashes, {}, "", bytes_per_second, dry_run});
        if (fail_all) return {"error", "set_upload_limit", "boom"};
        return {"ok", "set_upload_limit", dry_run ? "dry_run" : ""};
    }
    WriteReceipt set_download_limit(const std::vector<std::string>& hashes, int bytes_per_second,
                                    bool dry_run) override {
        calls.push_back({"set_download_limit", hashes, {}, "", bytes_per_second, dry_run});
        if (fail_all) return {"error", "set_download_limit", "boom"};
        return {"ok", "set_download_limit", dry_run ? "dry_run" : ""};
    }

    int count(const std::string& action) const {
        int n = 0;
        for (const auto& call : calls) {
            if (call.action == action) ++n;
        }
        return n;
    }
    const WriteCall* last(const std::string& action) const {
        for (auto it = calls.rbegin(); it != calls.rend(); ++it) {
            if (it->action == action) return &(*it);
        }
        return nullptr;
    }

    std::vector<WriteCall> calls;
    bool fail_all = false;
    std::set<std::string> fail_tags;

private:
    bool any_failed_tag(const std::vector<std::string>& tags) const {
        for (const auto& tag : tags) {
            if (fail_tags.contains(tag)) return true;
        }
        return false;
    }
    auto_qb::contracts::TorrentMutations& store_;
};

class FakeOps : public auto_qb::contracts::OpsPort {
public:
    auto_qb::contracts::RuleActionOutcome run_action(const RuleActionRequest& request) override {
        requests.push_back(request);
        if (unsupported) return {};
        if (fail) return {RuleActionStatus::Failed, "ops failed"};
        return {RuleActionStatus::Ok, "ops ok"};
    }
    std::vector<RuleActionRequest> requests;
    bool fail = false;
    bool unsupported = false;
};

class FakeMaintenance : public auto_qb::contracts::MaintenancePort {
public:
    auto_qb::contracts::RuleActionOutcome run_action(const RuleActionRequest& request) override {
        requests.push_back(request);
        if (!supported) return {};
        return {RuleActionStatus::Ok, "maintenance ok"};
    }
    std::vector<RuleActionRequest> requests;
    bool supported = true;
};

class FakeRelocate : public auto_qb::contracts::RelocatePort {
public:
    auto_qb::contracts::RuleActionOutcome run_action(const RuleActionRequest& request) override {
        requests.push_back(request);
        return {RuleActionStatus::Ok, "relocated"};
    }
    std::vector<RuleActionRequest> requests;
};

class FakeGrouping : public auto_qb::contracts::GroupingPort {
public:
    auto_qb::contracts::RuleActionOutcome run_action(const RuleActionRequest& request) override {
        requests.push_back(request);
        return {};  // unsupported -> next port
    }
    std::vector<RuleActionRequest> requests;
};

class FakeTransfer : public auto_qb::contracts::TransferPort {
public:
    auto_qb::contracts::RuleActionOutcome run_action(const RuleActionRequest& request) override {
        requests.push_back(request);
        if (request.action != "transfer_job") return {};
        return {RuleActionStatus::Ok, "transferred"};
    }
    std::vector<RuleActionRequest> requests;
};

RuleView rule_with_tag(const std::string& name, const std::string& trigger, const std::string& tag) {
    RuleView rule;
    rule.group = "g";
    rule.name = name;
    rule.trigger = trigger;
    RuleActionView action;
    action.type = "add_tags";
    action.tags = {tag};
    rule.actions.push_back(action);
    return rule;
}

RuleConditionView leaf(const std::string& kind, const std::string& scalar = "", std::vector<std::string> list = {}) {
    RuleConditionView view;
    view.kind = kind;
    view.scalar = scalar;
    view.list = std::move(list);
    return view;
}

Torrent make_torrent(const std::string& id) {
    Torrent t;
    t.id = id;
    t.name = id;
    t.size = 2048;
    t.save_path = "D:\\Download\\Movie";
    t.content_path = "D:\\Download\\Movie\\file.mkv";
    t.category = "电影";
    t.tags = {"keep", "old"};
    t.state = "uploading";
    t.tracker = "https://site.example/announce";
    t.seeding_time = 3600;
    t.ratio = 1.6;
    return t;
}

std::shared_ptr<ConfigView> config_with(std::vector<RuleView> rules) {
    auto cfg = std::make_shared<ConfigView>();
    cfg->rules = std::move(rules);
    return cfg;
}

const auto_qb::rules::RuleTrace* last_trace(const auto_qb::rules::RuleEngine& engine, const std::string& rule_key,
                                            const std::string& hash) {
    const auto it = engine.state().rule_traces.find(rule_key + ":" + hash);
    if (it == engine.state().rule_traces.end() || it->second.empty()) return nullptr;
    return &it->second.back();
}

void sync_store(auto_qb::torrent_store::TorrentStore& store,
                std::initializer_list<std::pair<std::string, Torrent>> torrents) {
    auto_qb::contracts::SyncResult result;
    result.full_update = true;
    for (const auto& entry : torrents) result.torrents[entry.first] = entry.second.clone();
    store.apply_sync(result);
}

}  // namespace

int main(int argc, char** argv) {
    using auto_qb::rules::MemoryRuleStateSlice;
    using auto_qb::rules::RuleEngine;

    // ---------- A. Pure parser matrix ----------
    CHECK(RuleEngine::matches_size("", 0));
    CHECK(RuleEngine::matches_size(">=0", 0));
    CHECK(RuleEngine::matches_size(">=1KiB", 1024));
    CHECK(!RuleEngine::matches_size(">=1KiB", 1023));
    CHECK(RuleEngine::matches_size("<=1.5KiB", 1536));
    CHECK(RuleEngine::matches_size("==1MiB", 1024 * 1024));
    CHECK(RuleEngine::matches_size("!=1KiB", 1025));
    CHECK(!RuleEngine::matches_size(">=1KiBfoo", 2048));
    CHECK(!RuleEngine::matches_size(">=1..5KiB", 2048));
    CHECK(!RuleEngine::matches_size("1KiB", 2048));
    CHECK(!RuleEngine::matches_size(">=", 2048));
    CHECK(!RuleEngine::matches_size(">=abc", 2048));
    CHECK_EQ(RuleEngine::parse_time_seconds("30S"), 30.0);
    CHECK_EQ(RuleEngine::parse_time_seconds("1M"), 60.0);
    CHECK_EQ(RuleEngine::parse_time_seconds("1H"), 3600.0);
    CHECK_EQ(RuleEngine::parse_time_seconds("1D2H"), 86400.0 + 7200.0);
    CHECK_EQ(RuleEngine::parse_time_seconds("bogus"), -1.0);
    CHECK_EQ(RuleEngine::parse_size_bytes("2MiB"), 2.0 * 1024 * 1024);
    CHECK_EQ(RuleEngine::parse_speed_bytes("3MiB/s"), 3.0 * 1024 * 1024);
    CHECK_EQ(RuleEngine::parse_speed_bytes("10KB/s"), 10.0 * 1024);
    CHECK(RuleEngine::is_manual_speed_limit(3 * 1024));
    CHECK(!RuleEngine::is_manual_speed_limit(2 * 1024));
    CHECK(!RuleEngine::is_manual_speed_limit(0));
    CHECK(RuleEngine::match_pattern("SiteA", "sitea:ignore_case"));
    CHECK(!RuleEngine::match_pattern("SiteA", "sitea"));
    CHECK(RuleEngine::match_pattern("abc123", "regex:123"));
    CHECK(RuleEngine::match_pattern("D:\\Download\\Movie", "regex:Download", true));
    CHECK_EQ(RuleEngine::path_normalize("D:\\\\Download//Movie"), std::string("D:/Download/Movie"));
    CHECK_EQ(RuleEngine::path_normalize("//NAS//share/dl"), std::string("//NAS/share/dl"));
    CHECK(RuleEngine::matches_state("downloading", {"is_downloading"}));
    CHECK(RuleEngine::matches_state("pausedUP", {"is_stopped&is_complete"}));
    CHECK(!RuleEngine::matches_state("uploading", {"is_stopped"}));
    CHECK(RuleEngine::matches_state("missingFiles", {"is_errored"}));

    // ---------- B. Condition match matrix ----------
    {
        auto cfg = std::make_shared<ConfigView>();
        auto add_rule = [&](const std::string& name, RuleConditionView cond, const std::string& tag) {
            RuleView rule = rule_with_tag(name, "on_torrent_added", tag);
            rule.conditions = std::move(cond);
            rule.has_conditions = true;
            cfg->rules.push_back(rule);
        };
        add_rule("c_path", leaf("path", "", {"regex:Download"}), "c-path");
        add_rule("c_path_ic", leaf("path", "", {"regex:download:ignore_case"}), "c-path-ic");
        add_rule("c_size", leaf("size", ">=2KiB"), "c-size");
        add_rule("c_tags", leaf("tags", "", {"keep,old"}), "c-tags");
        add_rule("c_tags_miss", leaf("tags", "", {"missing"}), "c-tags-miss");
        add_rule("c_cat", leaf("category", "", {"电影"}), "c-cat");
        add_rule("c_state", leaf("state", "", {"is_uploading"}), "c-state");
        add_rule("c_state_false", leaf("state", "", {"is_stopped"}), "c-state-false");
        add_rule("c_seedtime", leaf("seedtime", ">=30M"), "c-seedtime");
        add_rule("c_ratio", leaf("upload_ratio", ">1.5"), "c-ratio");
        RuleConditionView dt = leaf("date_time");
        dt.fields["day_of_month"] = "1-31";
        dt.fields["day_of_week"] = "1-7";
        dt.fields["time"] = "00:00-23:59";
        add_rule("c_datetime", dt, "c-datetime");
        RuleConditionView any = leaf("any");
        any.children.push_back(leaf("category", "", {"不存在"}));
        any.children.push_back(leaf("size", ">=1KiB"));
        add_rule("c_any", any, "c-any");
        RuleConditionView neg = leaf("not");
        neg.children.push_back(leaf("category", "", {"不存在"}));
        add_rule("c_not", neg, "c-not");
        RuleConditionView all = leaf("all");
        all.children.push_back(leaf("size", ">=1KiB"));
        all.children.push_back(leaf("tags", "", {"keep"}));
        add_rule("c_all", all, "c-all");
        add_rule("c_false", leaf("size", ">=10MiB"), "c-false");

        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        double wall = 1700000000.0;
        engine.set_wall_clock([&] { return wall; });
        engine.on_torrent_added({"aaa", false});
        const auto tags = store.snapshot()->at("aaa")->tags;
        for (const auto& expected : {"c-path", "c-path-ic", "c-size", "c-tags", "c-cat", "c-state", "c-seedtime",
                                     "c-ratio", "c-datetime", "c-any", "c-not", "c-all"}) {
            CHECK(tags.contains(expected));
        }
        CHECK(!tags.contains("c-tags-miss"));
        CHECK(!tags.contains("c-state-false"));
        CHECK(!tags.contains("c-false"));
        CHECK_EQ(writes.count("add_tags"), 12);
        CHECK_EQ(engine.applied_actions(), 12);
        const auto* trace = last_trace(engine, "g.c_all", "aaa");
        CHECK(trace != nullptr);
        if (trace) {
            CHECK_EQ(trace->verdict, std::string("executed"));
            CHECK_EQ(trace->conditions.size(), static_cast<std::size_t>(2));
        }
    }

    // ---------- C. Tracker binding: trackers/tracker_group conditions ----------
    {
        auto cfg = std::make_shared<ConfigView>();
        TrackerConfigView tracker;
        tracker.name = "siteA";
        tracker.domains = {"site.example"};
        tracker.groups = {"grp1"};
        tracker.rules = {"@site_rules"};
        cfg->trackers.push_back(tracker);
        RuleView r1 = rule_with_tag("r_tracker", "on_torrent_added", "siteA-tag");
        r1.group = "site_rules";
        r1.conditions = leaf("trackers", "", {"siteA"});
        r1.has_conditions = true;
        cfg->rules.push_back(r1);
        RuleView r2 = rule_with_tag("r_group", "on_torrent_added", "grp-tag");
        r2.group = "site_rules";
        r2.conditions = leaf("tracker_group", "", {"grp1"});
        r2.has_conditions = true;
        cfg->rules.push_back(r2);

        auto_qb::torrent_store::TorrentStore store;
        auto site = make_torrent("site");
        auto other = make_torrent("other");
        other.tracker = "https://other.example/announce";
        sync_store(store, {{"site", site.clone()}, {"other", other.clone()}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_torrent_added({"site", false});
        CHECK(store.snapshot()->at("site")->tags.contains("siteA-tag"));
        CHECK(store.snapshot()->at("site")->tags.contains("grp-tag"));
        const int calls_after_site = writes.count("add_tags");
        engine.on_torrent_added({"other", false});
        CHECK_EQ(writes.count("add_tags"), calls_after_site);
        CHECK(!store.snapshot()->at("other")->tags.contains("siteA-tag"));
        CHECK(!store.snapshot()->at("other")->tags.contains("grp-tag"));
    }

    // ---------- D. Action matrix via WriteActions/Ops/Maintenance/Relocate/Transfer ports ----------
    {
        auto cfg = std::make_shared<ConfigView>();
        RuleView r_add = rule_with_tag("a_add", "on_torrent_added", "");
        r_add.actions.clear();
        RuleActionView add_action;
        add_action.type = "add_tags";
        add_action.tags = {"newtag", "keep"};
        r_add.actions.push_back(add_action);
        cfg->rules.push_back(r_add);

        RuleView r_remove = rule_with_tag("a_remove", "on_torrent_added", "");
        r_remove.actions.clear();
        RuleActionView rem_action;
        rem_action.type = "remove_tags";
        rem_action.patterns = {"old"};
        r_remove.actions.push_back(rem_action);
        cfg->rules.push_back(r_remove);

        RuleView r_addcat = rule_with_tag("a_addcat", "on_torrent_added", "");
        r_addcat.actions.clear();
        RuleActionView addcat;
        addcat.type = "add_category";
        addcat.scalar = "动画";
        addcat.params["overwrite"] = "true";
        r_addcat.actions.push_back(addcat);
        cfg->rules.push_back(r_addcat);

        RuleView r_remcat = rule_with_tag("a_remcat", "on_torrent_added", "");
        r_remcat.conditions = leaf("category", "", {"动画"});
        r_remcat.has_conditions = true;
        r_remcat.actions.clear();
        RuleActionView remcat;
        remcat.type = "remove_category";
        r_remcat.actions.push_back(remcat);
        cfg->rules.push_back(r_remcat);

        RuleView r_move = rule_with_tag("a_move", "on_torrent_added", "");
        r_move.actions.clear();
        RuleActionView move;
        move.type = "move_to";
        move.scalar = "/new/path";
        r_move.actions.push_back(move);
        cfg->rules.push_back(r_move);

        RuleView r_print = rule_with_tag("a_print", "on_torrent_added", "");
        r_print.actions.clear();
        RuleActionView print;
        print.type = "print_torrent_details";
        r_print.actions.push_back(print);
        cfg->rules.push_back(r_print);

        RuleView r_reannounce = rule_with_tag("a_reannounce", "on_torrent_added", "");
        r_reannounce.actions.clear();
        RuleActionView reannounce;
        reannounce.type = "reannounce";
        r_reannounce.actions.push_back(reannounce);
        cfg->rules.push_back(r_reannounce);

        RuleView r_limits = rule_with_tag("a_limits", "on_torrent_added", "");
        r_limits.actions.clear();
        RuleActionView up;
        up.type = "upload_speed_limit";
        up.scalar = "2MiB/s";
        RuleActionView down;
        down.type = "download_speed_limit";
        down.scalar = "1MiB/s";
        r_limits.actions.push_back(up);
        r_limits.actions.push_back(down);
        cfg->rules.push_back(r_limits);

        RuleView r_check = rule_with_tag("a_checking", "on_torrent_added", "");
        r_check.actions.clear();
        RuleActionView checking;
        checking.type = "checking";
        checking.params["basic_check"] = "true";
        r_check.actions.push_back(checking);
        cfg->rules.push_back(r_check);

        RuleView r_transfer = rule_with_tag("a_transfer", "on_torrent_added", "");
        r_transfer.actions.clear();
        RuleActionView transfer;
        transfer.type = "transfer_job";
        r_transfer.actions.push_back(transfer);
        cfg->rules.push_back(r_transfer);

        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        FakeOps ops;
        FakeMaintenance maintenance;
        maintenance.supported = false;
        FakeRelocate relocate;
        FakeGrouping grouping;
        FakeTransfer transfer_port;
        RuleEngine engine(cfg, store, writes);
        auto_qb::rules::RulePorts ports;
        ports.ops = &ops;
        ports.maintenance = &maintenance;
        ports.relocate = &relocate;
        ports.grouping = &grouping;
        ports.transfer = &transfer_port;
        engine.set_ports(ports);
        double wall = 1000.0;
        engine.set_wall_clock([&] { return wall; });
        engine.on_torrent_added({"aaa", false});

        CHECK_EQ(writes.count("add_tags"), 1);
        if (const auto* call = writes.last("add_tags")) {
            CHECK(call->args == std::vector<std::string>({"newtag"}));
        }
        CHECK_EQ(writes.count("remove_tags"), 1);
        if (const auto* call = writes.last("remove_tags")) {
            CHECK(call->args == std::vector<std::string>({"old"}));
        }
        CHECK_EQ(writes.count("create_category"), 1);
        CHECK_EQ(writes.count("set_category"), 2);  // add_category + remove_category
        CHECK_EQ(store.snapshot()->at("aaa")->category, std::string(""));
        CHECK(!engine.state().auto_categories.contains("aaa"));
        CHECK_EQ(writes.count("set_location"), 0);
        CHECK_EQ(relocate.requests.size(), static_cast<std::size_t>(1));
        if (!relocate.requests.empty()) CHECK_EQ(relocate.requests[0].action, std::string("move_to"));
        CHECK_EQ(writes.count("reannounce"), 1);
        CHECK(engine.state().reannounce_ts.contains("aaa"));
        CHECK_EQ(writes.count("set_upload_limit"), 1);
        CHECK_EQ(writes.count("set_download_limit"), 1);
        if (const auto* call = writes.last("set_upload_limit")) CHECK_EQ(call->value, 2 * 1024 * 1024);
        if (const auto* call = writes.last("set_download_limit")) CHECK_EQ(call->value, 1024 * 1024);
        CHECK_EQ(ops.requests.size(), static_cast<std::size_t>(1));
        if (!ops.requests.empty()) CHECK_EQ(ops.requests[0].action, std::string("checking"));
        CHECK_EQ(grouping.requests.size(), static_cast<std::size_t>(1));
        CHECK_EQ(transfer_port.requests.size(), static_cast<std::size_t>(1));
        CHECK_EQ(engine.applied_actions(), 10);
        // 第二次同 tick 再触发：reannounce 冷却阻止二次写入。
        engine.on_torrent_added({"aaa", false});
        CHECK_EQ(writes.count("reannounce"), 1);
        const auto* print_trace = last_trace(engine, "g.a_print", "aaa");
        CHECK(print_trace != nullptr);
        if (print_trace) CHECK_EQ(print_trace->verdict, std::string("executed"));
    }

    // MaintenancePort routing for add_tags/remove_tags/add_category.
    {
        auto cfg = config_with({rule_with_tag("m_tag", "on_torrent_added", "maint-tag")});
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        FakeMaintenance maintenance;
        RuleEngine engine(cfg, store, writes);
        auto_qb::rules::RulePorts ports;
        ports.maintenance = &maintenance;
        engine.set_ports(ports);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_torrent_added({"aaa", false});
        CHECK_EQ(maintenance.requests.size(), static_cast<std::size_t>(1));
        if (!maintenance.requests.empty()) {
            CHECK_EQ(maintenance.requests[0].action, std::string("add_tags"));
            CHECK(maintenance.requests[0].list == std::vector<std::string>({"maint-tag"}));
        }
        CHECK_EQ(writes.count("add_tags"), 0);
        CHECK_EQ(engine.applied_actions(), 1);
    }

    // start/stop + manual speed guard.
    {
        auto cfg = config_with({});
        RuleView r_start_stop = rule_with_tag("r_start_stop", "on_torrent_added", "");
        r_start_stop.actions.clear();
        RuleActionView start_action;
        start_action.type = "start";
        RuleActionView stop_action;
        stop_action.type = "stop";
        r_start_stop.actions.push_back(start_action);
        r_start_stop.actions.push_back(stop_action);
        cfg->rules.push_back(r_start_stop);

        RuleView r_limit = rule_with_tag("r_limit_guard", "on_torrent_added", "");
        r_limit.actions.clear();
        RuleActionView limit;
        limit.type = "upload_speed_limit";
        limit.scalar = "2MiB/s";
        r_limit.actions.push_back(limit);
        cfg->rules.push_back(r_limit);

        auto_qb::torrent_store::TorrentStore store;
        auto stopped = make_torrent("bbb");
        stopped.state = "pausedUP";
        stopped.up_limit = 3 * 1024;  // 奇数 KiB/s 手动限速
        sync_store(store, {{"bbb", stopped.clone()}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_torrent_added({"bbb", false});
        CHECK_EQ(writes.count("resume"), 1);
        CHECK_EQ(writes.count("pause"), 1);
        CHECK_EQ(writes.count("set_upload_limit"), 0);  // 手动限速保护跳过
        const auto* guard_trace = last_trace(engine, "g.r_limit_guard", "bbb");
        CHECK(guard_trace != nullptr);
        if (guard_trace) {
            CHECK_EQ(guard_trace->verdict, std::string("no_op"));
            CHECK_EQ(guard_trace->actions.size(), static_cast<std::size_t>(1));
            if (!guard_trace->actions.empty()) CHECK_EQ(guard_trace->actions[0].status, std::string("skipped"));
        }
    }

    // ---------- E. Dry-run zero write ----------
    {
        auto cfg = config_with({rule_with_tag("dry", "on_torrent_added", "dry-tag")});
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_torrent_added({"aaa", true});
        CHECK_EQ(engine.applied_actions(), 0);
        CHECK(!store.snapshot()->at("aaa")->tags.contains("dry-tag"));
        CHECK(engine.state().exec_history.empty());
        CHECK_EQ(writes.count("add_tags"), 1);
        if (const auto* call = writes.last("add_tags")) CHECK(call->dry_run);
        const auto* trace = last_trace(engine, "g.dry", "aaa");
        CHECK(trace != nullptr);
        if (trace) {
            CHECK(trace->dry_run);
            CHECK_EQ(trace->verdict, std::string("executed"));
        }

        // Real WriteActions dry-run: zero HTTP requests / zero store mutation.
        auto_qb::contracts::QbConfigView qb_config;
        qb_config.host = "127.0.0.1";
        qb_config.port = 1;
        qb_config.base_url = "http://127.0.0.1:1";
        qb_config.api_key = "counting-key";
        auto_qb::qb_client::QbClient counting_qb(qb_config);
        auto_qb::torrent_store::TorrentStore dry_store;
        sync_store(dry_store, {{"aaa", make_torrent("aaa")}});
        auto_qb::write_actions::WriteActions real_writes(counting_qb, dry_store);
        RuleEngine dry_engine(cfg, dry_store, real_writes);
        dry_engine.on_torrent_added({"aaa", true});
        CHECK_EQ(dry_engine.applied_actions(), 0);
        CHECK_EQ(counting_qb.request_count(), 0);
        CHECK(!dry_store.snapshot()->at("aaa")->tags.contains("dry-tag"));
    }

    // ---------- F. Dedup / cooldown / execute_once / state slice ----------
    {
        auto cfg = config_with({});
        RuleView once = rule_with_tag("once_rule", "on_torrent_added", "once-tag");
        once.execute_once = "once";
        cfg->rules.push_back(once);
        RuleView per_state = rule_with_tag("per_state_rule", "on_torrent_added", "state-tag");
        per_state.execute_once = "per_state";
        cfg->rules.push_back(per_state);
        RuleView cooldown = rule_with_tag("cooldown_rule", "on_torrent_added", "cool-tag");
        cooldown.cooldown = 10.0;
        cfg->rules.push_back(cooldown);
        RuleView hourly = rule_with_tag("hourly_rule", "on_torrent_added", "hourly-tag");
        hourly.execute_once = "hourly";
        cfg->rules.push_back(hourly);
        RuleView daily = rule_with_tag("daily_rule", "on_torrent_added", "daily-tag");
        daily.execute_once = "daily";
        cfg->rules.push_back(daily);

        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}, {"bbb", make_torrent("bbb")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        double wall = 1700000000.0;
        engine.set_wall_clock([&] { return wall; });
        engine.on_torrent_added({"aaa", false});
        CHECK_EQ(writes.count("add_tags"), 5);
        CHECK_EQ(engine.applied_actions(), 5);
        for (const auto& key : {"g.once_rule:aaa", "g.per_state_rule:aaa", "g.cooldown_rule:aaa",
                                "g.hourly_rule:aaa", "g.daily_rule:aaa"}) {
            CHECK(engine.state().exec_history.contains(key));
        }
        // 同 tick 重复事件：全部去重。
        engine.on_torrent_added({"aaa", false});
        CHECK_EQ(writes.count("add_tags"), 5);
        for (const auto& rule : {"g.once_rule", "g.per_state_rule", "g.cooldown_rule", "g.hourly_rule",
                                 "g.daily_rule"}) {
            const auto* trace = last_trace(engine, rule, "aaa");
            CHECK(trace != nullptr);
            if (trace) CHECK_EQ(trace->verdict, std::string("deduped"));
        }
        // cooldown 到期：条件重新求值（标签已存在 -> no_op），once/per_state/hourly/daily 仍去重。
        wall += 11.0;
        engine.on_torrent_added({"aaa", false});
        CHECK_EQ(writes.count("add_tags"), 5);
        const auto* cool_trace = last_trace(engine, "g.cooldown_rule", "aaa");
        CHECK(cool_trace != nullptr);
        if (cool_trace) CHECK_EQ(cool_trace->verdict, std::string("no_op"));
        const auto* hourly_trace = last_trace(engine, "g.hourly_rule", "aaa");
        if (hourly_trace) CHECK_EQ(hourly_trace->verdict, std::string("deduped"));
        // 下一小时：hourly 重新放行；daily 同日仍去重。
        wall += 3600.0;
        engine.on_torrent_added({"aaa", false});
        const auto* hourly_next = last_trace(engine, "g.hourly_rule", "aaa");
        CHECK(hourly_next != nullptr);
        if (hourly_next) CHECK(hourly_next->verdict != std::string("deduped"));
        const auto* daily_same_day = last_trace(engine, "g.daily_rule", "aaa");
        CHECK(daily_same_day != nullptr);
        if (daily_same_day) CHECK_EQ(daily_same_day->verdict, std::string("deduped"));
        // 次日：daily 放行。
        wall += 86400.0;
        engine.on_torrent_added({"aaa", false});
        const auto* daily_next = last_trace(engine, "g.daily_rule", "aaa");
        CHECK(daily_next != nullptr);
        if (daily_next) CHECK(daily_next->verdict != std::string("deduped"));
        // once 按 rule:hash 维度：新种子 bbb 可再执行一次。
        engine.on_torrent_added({"bbb", false});
        CHECK(store.snapshot()->at("bbb")->tags.contains("once-tag"));
        CHECK(engine.state().exec_history.contains("g.once_rule:bbb"));
    }
    {
        // 状态切片持久化：绑定 -> 执行 -> 新引擎从同一 slice 载入后仍去重。
        auto cfg = config_with({});
        RuleView once = rule_with_tag("slice_once", "on_torrent_added", "slice-tag");
        once.execute_once = "once";
        cfg->rules.push_back(once);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        MemoryRuleStateSlice slice;
        RuleEngine engine(cfg, store, writes);
        engine.set_state_slice(slice);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_torrent_added({"aaa", false});
        CHECK(slice.peek().exec_history.contains("g.slice_once:aaa"));
        CHECK_EQ(slice.peek().rule_traces.size(), static_cast<std::size_t>(1));
        RuleEngine engine2(cfg, store, writes);
        engine2.set_state_slice(slice);
        engine2.set_wall_clock([] { return 1001.0; });
        const int before = writes.count("add_tags");
        engine2.on_torrent_added({"aaa", false});
        CHECK_EQ(writes.count("add_tags"), before);
        const auto* trace = last_trace(engine2, "g.slice_once", "aaa");
        CHECK(trace != nullptr);
        if (trace) CHECK_EQ(trace->verdict, std::string("deduped"));
    }

    // ---------- G. Retry/backoff and on_error policies ----------
    {
        auto cfg = config_with({});
        RuleView retry_rule = rule_with_tag("retry_rule", "on_torrent_added", "");
        retry_rule.actions.clear();
        RuleActionView a1;
        a1.type = "add_tags";
        a1.tags = {"A"};
        RuleActionView a2;
        a2.type = "add_tags";
        a2.tags = {"B"};
        a2.policy = "retry";
        a2.retries = 2;
        a2.backoff = 30.0;
        retry_rule.actions.push_back(a1);
        retry_rule.actions.push_back(a2);
        cfg->rules.push_back(retry_rule);

        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        writes.fail_tags = {"B"};
        RuleEngine engine(cfg, store, writes);
        double wall = 1000.0;
        engine.set_wall_clock([&] { return wall; });
        engine.on_torrent_added({"aaa", false});
        CHECK(store.snapshot()->at("aaa")->tags.contains("A"));
        CHECK(!store.snapshot()->at("aaa")->tags.contains("B"));
        CHECK_EQ(writes.count("add_tags"), 2);
        CHECK_EQ(engine.applied_actions(), 1);
        CHECK_EQ(engine.retry_count(), static_cast<std::size_t>(1));
        const auto* retry_trace = last_trace(engine, "g.retry_rule", "aaa");
        CHECK(retry_trace != nullptr);
        if (retry_trace) {
            CHECK_EQ(retry_trace->verdict, std::string("retry"));
            CHECK(retry_trace->retry);
            CHECK_EQ(retry_trace->retry_attempt, 1);
            CHECK_EQ(retry_trace->retry_delay, 30.0);
        }
        // 退避期内不执行、不增长 trace。
        const std::size_t traces_before = engine.state().rule_traces["g.retry_rule:aaa"].size();
        wall = 1010.0;
        engine.on_torrent_added({"aaa", false});
        CHECK_EQ(writes.count("add_tags"), 2);
        CHECK_EQ(engine.state().rule_traces["g.retry_rule:aaa"].size(), traces_before);
        // 到点后从失败步骤续跑（不再重跑 A）。
        writes.fail_tags.clear();
        wall = 1030.0;
        engine.on_torrent_added({"aaa", false});
        CHECK(store.snapshot()->at("aaa")->tags.contains("B"));
        CHECK_EQ(writes.count("add_tags"), 3);
        CHECK_EQ(engine.applied_actions(), 2);
        CHECK_EQ(engine.retry_count(), static_cast<std::size_t>(0));
        const auto* resumed_trace = last_trace(engine, "g.retry_rule", "aaa");
        CHECK(resumed_trace != nullptr);
        if (resumed_trace) {
            CHECK(resumed_trace->retry);
            CHECK_EQ(resumed_trace->verdict, std::string("executed"));
        }
    }
    {
        // retry 次数耗尽：失败停止，不记录 execution。
        auto cfg = config_with({});
        RuleView exhaust = rule_with_tag("exhaust", "on_torrent_added", "");
        exhaust.actions.clear();
        RuleActionView fail_action;
        fail_action.type = "add_tags";
        fail_action.tags = {"never"};
        fail_action.policy = "retry";
        fail_action.retries = 1;
        fail_action.backoff = 5.0;
        exhaust.actions.push_back(fail_action);
        cfg->rules.push_back(exhaust);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        writes.fail_tags = {"never"};
        RuleEngine engine(cfg, store, writes);
        double wall = 2000.0;
        engine.set_wall_clock([&] { return wall; });
        engine.on_torrent_added({"aaa", false});
        CHECK_EQ(engine.retry_count(), static_cast<std::size_t>(1));
        CHECK_EQ(writes.count("add_tags"), 1);
        wall = 2005.0;
        engine.on_torrent_added({"aaa", false});
        CHECK_EQ(engine.retry_count(), static_cast<std::size_t>(0));
        CHECK_EQ(writes.count("add_tags"), 2);
        const auto* trace = last_trace(engine, "g.exhaust", "aaa");
        CHECK(trace != nullptr);
        if (trace) CHECK_EQ(trace->verdict, std::string("error"));
        CHECK(!engine.state().exec_history.contains("g.exhaust:aaa"));
    }
    {
        // on_error continue：失败后继续执行后续动作。
        auto cfg = config_with({});
        RuleView cont = rule_with_tag("cont", "on_torrent_added", "");
        cont.actions.clear();
        RuleActionView fail_action;
        fail_action.type = "add_tags";
        fail_action.tags = {"FAIL"};
        fail_action.policy = "continue";
        RuleActionView ok_action;
        ok_action.type = "add_tags";
        ok_action.tags = {"C"};
        cont.actions.push_back(fail_action);
        cont.actions.push_back(ok_action);
        cfg->rules.push_back(cont);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        writes.fail_tags = {"FAIL"};
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 3000.0; });
        engine.on_torrent_added({"aaa", false});
        CHECK(store.snapshot()->at("aaa")->tags.contains("C"));
        CHECK_EQ(writes.count("add_tags"), 2);
        CHECK_EQ(engine.applied_actions(), 1);
        const auto* trace = last_trace(engine, "g.cont", "aaa");
        CHECK(trace != nullptr);
        if (trace) {
            CHECK_EQ(trace->verdict, std::string("executed"));
            CHECK_EQ(trace->actions.size(), static_cast<std::size_t>(2));
            if (trace->actions.size() == 2) CHECK_EQ(trace->actions[0].disposition, std::string("continue"));
        }
    }
    {
        // 默认 stop：首动作失败即短路后续动作。
        auto cfg = config_with({});
        RuleView stop_rule = rule_with_tag("stop_first", "on_torrent_added", "");
        stop_rule.actions.clear();
        RuleActionView fail_action;
        fail_action.type = "add_tags";
        fail_action.tags = {"FAIL"};
        RuleActionView later;
        later.type = "add_tags";
        later.tags = {"D"};
        stop_rule.actions.push_back(fail_action);
        stop_rule.actions.push_back(later);
        cfg->rules.push_back(stop_rule);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        writes.fail_tags = {"FAIL"};
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 4000.0; });
        engine.on_torrent_added({"aaa", false});
        CHECK_EQ(writes.count("add_tags"), 1);
        CHECK_EQ(engine.applied_actions(), 0);
        CHECK(!store.snapshot()->at("aaa")->tags.contains("D"));
        const auto* trace = last_trace(engine, "g.stop_first", "aaa");
        CHECK(trace != nullptr);
        if (trace) {
            CHECK_EQ(trace->verdict, std::string("error"));
            CHECK_EQ(trace->actions.size(), static_cast<std::size_t>(1));
        }
    }

    // ---------- H. Trigger closed loop: added/state/field/deleted/interval + L1/L2 rebuild ----------
    {
        auto cfg = std::make_shared<ConfigView>();
        cfg->rules.push_back(rule_with_tag("t_add", "on_torrent_added", "added"));
        RuleView t_state = rule_with_tag("t_state", "on_torrent_state_enum_changed", "stopped");
        t_state.conditions = leaf("state", "", {"is_stopped"});
        t_state.has_conditions = true;
        cfg->rules.push_back(t_state);
        RuleView t_field = rule_with_tag("t_field", "on_torrent_field_changed", "cat-changed");
        t_field.watch_fields = {"category"};
        cfg->rules.push_back(t_field);
        cfg->rules.push_back(rule_with_tag("t_del", "on_torrent_deleted", "deleted"));
        RuleView t_interval = rule_with_tag("t_interval", "interval", "tick");
        t_interval.interval = 5.0;
        cfg->rules.push_back(t_interval);

        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        double wall = 5000.0;
        engine.set_wall_clock([&] { return wall; });
        engine.on_torrent_added({"aaa", false});
        CHECK(store.snapshot()->at("aaa")->tags.contains("added"));
        CHECK_EQ(writes.count("add_tags"), 1);
        // 第一轮 post：interval 任务补登；任务线泵出到期任务，interval 立即触发。
        engine.on_post({});
        engine.run_interval_tasks(false);
        CHECK(store.snapshot()->at("aaa")->tags.contains("tick"));
        CHECK_EQ(writes.count("add_tags"), 2);
        const auto& interval_traces = engine.state().rule_traces["g.t_interval:aaa"];
        CHECK_EQ(interval_traces.size(), static_cast<std::size_t>(1));
        // 同一时刻第二轮：interval 未到期，不触发。
        engine.on_post({});
        engine.run_interval_tasks(false);
        CHECK_EQ(engine.state().rule_traces["g.t_interval:aaa"].size(), static_cast<std::size_t>(1));

        // 状态变化 -> on_transitions 触发 state_enum_changed。
        auto_qb::contracts::Torrent current = store.find("aaa")->clone();
        current.state = "pausedUP";
        sync_store(store, {{"aaa", current.clone()}});
        auto_qb::contracts::Transitions state_changed;
        state_changed.ids = {"aaa"};
        engine.on_transitions(state_changed);
        CHECK(store.snapshot()->at("aaa")->tags.contains("stopped"));
        CHECK_EQ(writes.count("add_tags"), 3);
        engine.on_transitions(state_changed);
        CHECK_EQ(writes.count("add_tags"), 3);

        // 字段变化（category）-> on_post 触发 field_changed（watch_fields 命中）。
        current = store.find("aaa")->clone();
        current.category = "动画";
        sync_store(store, {{"aaa", current.clone()}});
        engine.on_post({});
        CHECK(store.snapshot()->at("aaa")->tags.contains("cat-changed"));
        CHECK_EQ(writes.count("add_tags"), 4);
        // 自写标签（cat-changed）不应触发下一轮字段变化。
        engine.on_post({});
        CHECK_EQ(writes.count("add_tags"), 4);
        // 未被 watch_fields 监视的 tags 变化不触发字段规则。
        store.apply_add_tags({"aaa"}, {"external-tag"});
        engine.on_post({});
        CHECK_EQ(writes.count("add_tags"), 4);

        // interval 到期：再次运行（标签已存在 -> no_op），trace 增加一条。
        wall = 5005.0;
        engine.on_post({});
        engine.run_interval_tasks(false);
        CHECK_EQ(engine.state().rule_traces["g.t_interval:aaa"].size(), static_cast<std::size_t>(2));
        CHECK_EQ(writes.count("add_tags"), 4);

        // 删除：store 清空后 on_events_removed 使用缓存快照触发 on_torrent_deleted。
        auto_qb::contracts::SyncResult cleared;
        cleared.full_update = true;
        store.apply_sync(cleared);
        auto_qb::contracts::EventsRemoved removed;
        removed.names = {"aaa"};
        engine.on_events_removed(removed);
        CHECK_EQ(writes.count("add_tags"), 5);
        if (const auto* call = writes.last("add_tags")) {
            CHECK(call->args == std::vector<std::string>({"deleted"}));
        }
        const auto* del_trace = last_trace(engine, "g.t_del", "aaa");
        CHECK(del_trace != nullptr);
        if (del_trace) CHECK_EQ(del_trace->verdict, std::string("executed"));
    }
    {
        // known_torrents_ holds the shared handle refreshed by on_post: the
        // on_torrent_deleted condition sees the latest category, and once the
        // store is cleared process_rule falls back to that cached record.
        auto cfg = std::make_shared<ConfigView>();
        RuleView gone_movie = rule_with_tag("gone_movie", "on_torrent_deleted", "deleted-movie");
        gone_movie.conditions = leaf("category", "", {"电影"});
        gone_movie.has_conditions = true;
        cfg->rules.push_back(gone_movie);
        RuleView gone_anime = rule_with_tag("gone_anime", "on_torrent_deleted", "deleted-anime");
        gone_anime.conditions = leaf("category", "", {"动画"});
        gone_anime.has_conditions = true;
        cfg->rules.push_back(gone_anime);

        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 7000.0; });
        engine.on_post({});  // baseline: cached handle carries category 电影

        // Refresh through on_post: category becomes 动画 and the cached shared
        // handle is replaced with the refreshed record.
        auto_qb::contracts::Torrent current = store.find("aaa")->clone();
        current.category = "动画";
        sync_store(store, {{"aaa", current.clone()}});
        engine.on_post({});

        // Store cleared first: inside process_rule store_.find("aaa") is null,
        // so on_events_removed must evaluate against the cached shared record.
        auto_qb::contracts::SyncResult cleared;
        cleared.full_update = true;
        store.apply_sync(cleared);
        CHECK(store.find("aaa") == nullptr);
        auto_qb::contracts::EventsRemoved removed;
        removed.names = {"aaa"};
        engine.on_events_removed(removed);

        // Only the rule matching the refreshed category fires: a stale cached
        // copy (电影) would have fired gone_movie instead.
        CHECK_EQ(writes.count("add_tags"), 1);
        if (const auto* call = writes.last("add_tags")) {
            CHECK(call->args == std::vector<std::string>({"deleted-anime"}));
        }
        const auto* anime_trace = last_trace(engine, "g.gone_anime", "aaa");
        CHECK(anime_trace != nullptr);
        if (anime_trace) CHECK_EQ(anime_trace->verdict, std::string("executed"));
        const auto* movie_trace = last_trace(engine, "g.gone_movie", "aaa");
        CHECK(movie_trace != nullptr);
        if (movie_trace) CHECK_EQ(movie_trace->verdict, std::string("no_match"));
    }
    {
        // L1/L2：非结构变更不重建；规则变化触发 L2 重建（清调度/重试，保留状态），下一全量轮补建。
        auto make_cfg = [](double interval) {
            auto cfg = std::make_shared<ConfigView>();
            RuleView interval_rule = rule_with_tag("rebuild_interval", "interval", "tick");
            interval_rule.interval = interval;
            cfg->rules.push_back(interval_rule);
            RuleView once = rule_with_tag("rebuild_once", "on_torrent_added", "once");
            once.execute_once = "once";
            cfg->rules.push_back(once);
            return cfg;
        };
        auto cfg1 = make_cfg(10.0);
        auto cfg_l1 = make_cfg(10.0);
        auto cfg_l2 = make_cfg(5.0);
        CHECK(!RuleEngine::rebuild_needed(*cfg1, *cfg_l1));
        CHECK(RuleEngine::rebuild_needed(*cfg1, *cfg_l2));

        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg1, store, writes);
        double wall = 6000.0;
        engine.set_wall_clock([&] { return wall; });
        engine.on_full_round({false});
        engine.on_post({});
        engine.on_torrent_added({"aaa", false});
        engine.run_interval_tasks(false);
        CHECK(engine.state().exec_history.contains("g.rebuild_once:aaa"));
        CHECK_EQ(engine.state().rule_traces["g.rebuild_interval:aaa"].size(), static_cast<std::size_t>(1));
        CHECK(!engine.interval_due().empty());
        CHECK(!engine.apply_config(cfg_l1));
        CHECK(!engine.interval_due().empty());
        CHECK(engine.apply_config(cfg_l2));
        CHECK(engine.interval_due().empty());
        CHECK(engine.state().exec_history.contains("g.rebuild_once:aaa"));
        engine.on_full_round({false});
        engine.on_post({});
        engine.run_interval_tasks(false);
        CHECK_EQ(engine.state().rule_traces["g.rebuild_interval:aaa"].size(), static_cast<std::size_t>(2));
    }

    // ---------- I. Parser defaults / state whitelist / regex cache bounds ----------
    {
        CHECK(RuleEngine::matches_size("2048", 2048));       // 缺算子默认 ==
        CHECK(!RuleEngine::matches_size("2048", 2049));
        CHECK(RuleEngine::matches_size("=2048B", 2048));     // 单 '=' 归一化为 ==
        CHECK(RuleEngine::matches_size("== 2KiB", 2048));
        CHECK(RuleEngine::matches_size(">= 2 KiB", 2048));
        CHECK(!RuleEngine::matches_size(">= 999999999999TB", 2048));
        CHECK(RuleEngine::matches_size(">=1MiB", 1024 * 1024));
        CHECK(!RuleEngine::matches_size(">=", 1));           // 空右值非法

        CHECK(RuleEngine::matches_state("uploading", {"is_uploading"}));
        CHECK(RuleEngine::matches_state("pausedUP", {"is_stopped&is_complete"}));
        CHECK(!RuleEngine::matches_state("uploading", {""}));
        CHECK(!RuleEngine::matches_state("uploading", {"&"}));
        CHECK(!RuleEngine::matches_state("uploading", {"is_downloading&"}));
        CHECK(!RuleEngine::matches_state("uploading", {"is_unknown_attr"}));
        CHECK(!RuleEngine::matches_state("uploading", {}));

        CHECK(RuleEngine::match_pattern("ABC", "regex:abc:ignore_case"));
        // Python re 常见写法兼容：内联 (?i)、命名组/反向引用、\A/\Z。
        CHECK(RuleEngine::match_pattern("ABC", "regex:(?i)abc"));
        CHECK(RuleEngine::match_pattern("xxabc", "regex:(?P<word>abc)"));
        CHECK(RuleEngine::match_pattern("ab-ab", "regex:(?P<w>ab)-(?P=w)"));
        CHECK(!RuleEngine::match_pattern("ab-xy", "regex:(?P<w>ab)-(?P=w)"));
        CHECK(RuleEngine::match_pattern("abc", "regex:\\Aabc\\Z"));
        CHECK(!RuleEngine::match_pattern("xabc", "regex:\\Aabc\\Z"));
        CHECK(!RuleEngine::match_pattern("abc", "regex:["));
        const std::string huge(20000, 'a');
        CHECK(!RuleEngine::match_pattern(huge, "regex:a"));  // 超长外部字段直接判未命中
    }

    // ---------- J. F1 state runtime error + F3/F7 add_category default/skip/owned ----------
    {
        auto cfg = config_with({});
        RuleView bad_state = rule_with_tag("bad_state", "on_torrent_added", "should-not");
        bad_state.conditions = leaf("state", "", {"is_downloading&"});
        bad_state.has_conditions = true;
        cfg->rules.push_back(bad_state);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_torrent_added({"aaa", false});
        CHECK_EQ(writes.count("add_tags"), 0);
        const auto* tr = last_trace(engine, "g.bad_state", "aaa");
        CHECK(tr != nullptr);
        if (tr) {
            CHECK_EQ(tr->verdict, std::string("error"));
            CHECK(!tr->conditions.empty());
            if (!tr->conditions.empty()) CHECK(tr->conditions[0].error);
        }
    }
    {
        auto make_existing = []() {
            auto t = make_torrent("aaa");
            t.category = "电影";
            return t;
        };
        auto cfg = std::make_shared<ConfigView>();
        auto addcat_rule = [&](const std::string& name, const std::string& target, const std::string& overwrite,
                               bool set_overwrite = true) {
            RuleView r = rule_with_tag(name, "on_torrent_added", "");
            r.actions.clear();
            RuleActionView a;
            a.type = "add_category";
            a.scalar = target;
            if (set_overwrite) a.params["overwrite"] = overwrite;
            r.actions.push_back(a);
            return r;
        };
        cfg->rules.push_back(addcat_rule("cat_off", "动画", "off"));
        cfg->rules.push_back(addcat_rule("cat_n", "动画", "n"));
        cfg->rules.push_back(addcat_rule("cat_f", "动画", "f"));
        cfg->rules.push_back(addcat_rule("cat_false", "动画", "false"));
        cfg->rules.push_back(addcat_rule("cat_0", "动画", "0"));
        cfg->rules.push_back(addcat_rule("cat_no", "动画", "no"));
        cfg->rules.push_back(addcat_rule("cat_true", "动画", "TRUE"));
        cfg->rules.push_back(addcat_rule("cat_auto_owned", "电视剧", "", false));
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_existing()}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_torrent_added({"aaa", false});
        // off/n/f/缺省均不覆盖手动分类；显式 TRUE 覆盖；随后自动分类可被后续规则改到新分类。
        CHECK_EQ(store.snapshot()->at("aaa")->category, std::string("电视剧"));
        CHECK_EQ(writes.count("set_category"), 2);
        CHECK_EQ(writes.count("create_category"), 2);
        CHECK(engine.state().auto_categories.contains("aaa"));
        CHECK_EQ(engine.state().auto_categories.at("aaa"), std::string("电视剧"));
        for (const auto& skipped_name : {"g.cat_off", "g.cat_n", "g.cat_f", "g.cat_false", "g.cat_0", "g.cat_no"}) {
            const auto* skipped = last_trace(engine, skipped_name, "aaa");
            CHECK(skipped != nullptr);
            if (skipped) {
                CHECK_EQ(skipped->verdict, std::string("no_op"));
                CHECK_EQ(skipped->actions.size(), static_cast<std::size_t>(1));
                if (!skipped->actions.empty()) CHECK_EQ(skipped->actions[0].status, std::string("skipped"));
            }
        }

        // dry-run 覆盖分类：写调用带 dry_run，分类不变，自动分类状态不落盘。
        auto dry_cfg = std::make_shared<ConfigView>();
        dry_cfg->rules.push_back(addcat_rule("cat_dry", "纪录", "true"));
        auto_qb::torrent_store::TorrentStore dry_store;
        sync_store(dry_store, {{"aaa", make_existing()}});
        FakeWrites dry_writes(dry_store);
        RuleEngine dry_engine(dry_cfg, dry_store, dry_writes);
        dry_engine.set_wall_clock([] { return 1000.0; });
        dry_engine.on_torrent_added({"aaa", true});
        CHECK_EQ(dry_store.snapshot()->at("aaa")->category, std::string("电影"));
        CHECK(!dry_engine.state().auto_categories.contains("aaa"));
        CHECK(dry_writes.last("set_category") != nullptr && dry_writes.last("set_category")->dry_run);
    }

    // ---------- K. F8 date_time invalid ranges / empty / point / cross-midnight ----------
    {
        std::tm tm_point{};
        tm_point.tm_year = 126;
        tm_point.tm_mon = 0;
        tm_point.tm_mday = 15;
        tm_point.tm_hour = 23;
        tm_point.tm_min = 59;
        tm_point.tm_sec = 0;
        tm_point.tm_isdst = -1;
        const double wall = static_cast<double>(std::mktime(&tm_point));
        auto dt_rule = [&](const std::string& name, const std::string& field, const std::string& value) {
            RuleView r = rule_with_tag(name, "on_torrent_added", name + "-hit");
            r.conditions = leaf("date_time");
            r.conditions.fields[field] = value;
            r.has_conditions = true;
            return r;
        };
        auto cfg = std::make_shared<ConfigView>();
        cfg->rules.push_back(dt_rule("dt_point", "time", "23:59"));
        cfg->rules.push_back(dt_rule("dt_point_miss", "time", "23:58"));
        cfg->rules.push_back(dt_rule("dt_cross", "time", "23:00-01:00"));
        cfg->rules.push_back(dt_rule("dt_out", "time", "22:00-23:00"));
        cfg->rules.push_back(dt_rule("dt_empty_time", "time", ""));
        cfg->rules.push_back(dt_rule("dt_dom", "day_of_month", "15-15"));
        cfg->rules.push_back(dt_rule("dt_dom_miss", "day_of_month", "1-10"));
        cfg->rules.push_back(dt_rule("dt_bad_dom", "day_of_month", "1-40"));
        cfg->rules.push_back(dt_rule("dt_bad_dow", "day_of_week", "0-7"));
        cfg->rules.push_back(dt_rule("dt_bad_time", "time", "25:00"));
        cfg->rules.push_back(dt_rule("dt_bad_minute", "time", "23:60"));
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([&] { return wall; });
        engine.on_torrent_added({"aaa", false});
        const auto& tags = store.snapshot()->at("aaa")->tags;
        for (const auto& hit : {"dt_point-hit", "dt_cross-hit", "dt_empty_time-hit", "dt_dom-hit"}) CHECK(tags.contains(hit));
        for (const auto& miss : {"dt_point_miss-hit", "dt_out-hit", "dt_dom_miss-hit", "dt_bad_dom-hit", "dt_bad_dow-hit",
                                 "dt_bad_time-hit", "dt_bad_minute-hit"})
            CHECK(!tags.contains(miss));
        CHECK_EQ(writes.count("add_tags"), 4);
        for (const auto& bad : {"g.dt_bad_dom", "g.dt_bad_dow", "g.dt_bad_time", "g.dt_bad_minute"}) {
            const auto* tr = last_trace(engine, bad, "aaa");
            CHECK(tr != nullptr);
            if (tr) {
                CHECK_EQ(tr->verdict, std::string("error"));
                CHECK(!tr->conditions.empty());
                if (!tr->conditions.empty()) CHECK(tr->conditions[0].error);
            }
        }

        // 00:00 起点边界同样可命中。
        std::tm tm_zero{};
        tm_zero.tm_year = 126;
        tm_zero.tm_mon = 0;
        tm_zero.tm_mday = 15;
        tm_zero.tm_hour = 0;
        tm_zero.tm_min = 0;
        tm_zero.tm_sec = 0;
        tm_zero.tm_isdst = -1;
        const double wall_zero = static_cast<double>(std::mktime(&tm_zero));
        auto zero_cfg = std::make_shared<ConfigView>();
        zero_cfg->rules.push_back(dt_rule("dt_zero", "time", "00:00"));
        auto_qb::torrent_store::TorrentStore zero_store;
        sync_store(zero_store, {{"aaa", make_torrent("aaa")}});
        FakeWrites zero_writes(zero_store);
        RuleEngine zero_engine(zero_cfg, zero_store, zero_writes);
        zero_engine.set_wall_clock([&] { return wall_zero; });
        zero_engine.on_torrent_added({"aaa", false});
        CHECK(zero_store.snapshot()->at("aaa")->tags.contains("dt_zero-hit"));
        CHECK_EQ(zero_writes.count("add_tags"), 1);
    }

    // ---------- L. F9 freespace thresholds / missing path / invalid amount ----------
    {
        const auto_qb::test::ScopedTempDir base("auto_qb_rules_freespace_test");
        auto fs_rule = [&](const std::string& name, const std::string& path, const std::string& amount) {
            RuleView r = rule_with_tag(name, "on_torrent_added", name + "-hit");
            r.conditions = leaf("freespace");
            r.conditions.fields["path"] = path;
            r.conditions.fields["amount"] = amount;
            r.has_conditions = true;
            return r;
        };
        auto cfg = std::make_shared<ConfigView>();
        cfg->rules.push_back(fs_rule("fs_ge", base.string(), ">=0B"));
        cfg->rules.push_back(fs_rule("fs_gt", base.string(), ">=999999999999TB"));
        cfg->rules.push_back(fs_rule("fs_missing", (base / "missing-dir").string(), ">=0B"));
        cfg->rules.push_back(fs_rule("fs_bad_amount", base.string(), "abc"));
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_torrent_added({"aaa", false});
        CHECK(store.snapshot()->at("aaa")->tags.contains("fs_ge-hit"));
        CHECK(!store.snapshot()->at("aaa")->tags.contains("fs_gt-hit"));
        CHECK(!store.snapshot()->at("aaa")->tags.contains("fs_missing-hit"));
        CHECK(!store.snapshot()->at("aaa")->tags.contains("fs_bad_amount-hit"));
        CHECK_EQ(writes.count("add_tags"), 1);
        for (const auto& bad : {"g.fs_missing", "g.fs_bad_amount"}) {
            const auto* tr = last_trace(engine, bad, "aaa");
            CHECK(tr != nullptr);
            if (tr) {
                CHECK_EQ(tr->verdict, std::string("error"));
                CHECK(!tr->conditions.empty());
                if (!tr->conditions.empty()) CHECK(tr->conditions[0].error);
            }
        }
    }

    // ---------- M. F10 hr condition modes / invalid mode / tracker missing ----------
    {
        auto cfg = std::make_shared<ConfigView>();
        TrackerConfigView tracker;
        tracker.name = "siteA";
        tracker.domains = {"site.example"};
        tracker.rules = {"@site_rules"};
        cfg->trackers.push_back(tracker);
        auto hr_rule = [&](const std::string& name, const std::string& mode) {
            RuleView r = rule_with_tag(name, "on_torrent_added", name + "-hit");
            r.group = "site_rules";
            r.conditions = leaf("hr", mode);
            r.has_conditions = true;
            return r;
        };
        cfg->rules.push_back(hr_rule("hr_met", "condition-met"));
        cfg->rules.push_back(hr_rule("hr_not", "condition-not-met"));
        cfg->rules.push_back(hr_rule("hr_sat", "satisfied"));
        cfg->rules.push_back(hr_rule("hr_bad", "bogus"));
        auto site = make_torrent("site");
        auto unknown = make_torrent("unknown");
        unknown.tracker = "https://unknown.example/announce";
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"site", site.clone()}, {"unknown", unknown.clone()}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_torrent_added({"site", false});
        engine.on_torrent_added({"unknown", false});
        const auto& site_tags = store.snapshot()->at("site")->tags;
        CHECK(!site_tags.contains("hr_met-hit"));
        CHECK(site_tags.contains("hr_not-hit"));
        CHECK(site_tags.contains("hr_sat-hit"));
        CHECK(!site_tags.contains("hr_bad-hit"));
        const auto& unk_tags = store.snapshot()->at("unknown")->tags;
        CHECK(!unk_tags.contains("hr_met-hit"));
        CHECK(unk_tags.contains("hr_not-hit"));
        CHECK(!unk_tags.contains("hr_sat-hit"));
        for (const auto& hash : {"site", "unknown"}) {
            const auto* bad = last_trace(engine, "site_rules.hr_bad", hash);
            CHECK(bad != nullptr);
            if (bad) {
                CHECK_EQ(bad->verdict, std::string("error"));
                CHECK(!bad->conditions.empty());
                if (!bad->conditions.empty()) CHECK(bad->conditions[0].error);
            }
        }
    }

    // ---------- M2. hr 条件使用 TrackerConfigView.hr 站点配置(对齐 Python HrCondition) ----------
    {
        auto cfg = std::make_shared<ConfigView>();
        TrackerConfigView tracker;
        tracker.name = "siteA";
        tracker.domains = {"site.example"};
        tracker.rules = {"@site_rules"};
        tracker.hr.present = true;
        tracker.hr.required_seeding_time = 7200;
        tracker.hr.required_share_ratio = 1.2;
        tracker.hr.exclude_tags = {"excluded"};
        tracker.hr.exclude_categories = {"excludeCat"};
        cfg->trackers.push_back(tracker);
        auto hr_rule = [&](const std::string& name, const std::string& mode) {
            RuleView r = rule_with_tag(name, "on_torrent_added", name + "-hit");
            r.group = "site_rules";
            r.conditions = leaf("hr", mode);
            r.has_conditions = true;
            return r;
        };
        cfg->rules.push_back(hr_rule("hr_met", "condition-met"));
        cfg->rules.push_back(hr_rule("hr_not", "condition-not-met"));
        cfg->rules.push_back(hr_rule("hr_sat", "satisfied"));
        auto pending = make_torrent("pending");
        pending.seeding_time = 3600;
        pending.ratio = 0.5;
        auto done = make_torrent("done");
        done.seeding_time = 7200;
        done.ratio = 0.5;
        auto excluded = make_torrent("excluded");
        excluded.seeding_time = 3600;
        excluded.ratio = 0.5;
        excluded.tags.insert("excluded");
        auto cat_excluded = make_torrent("cat_excluded");
        cat_excluded.seeding_time = 3600;
        cat_excluded.ratio = 0.5;
        cat_excluded.category = "excludeCat";
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"pending", pending.clone()},
                           {"done", done.clone()},
                           {"excluded", excluded.clone()},
                           {"cat_excluded", cat_excluded.clone()}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        for (const auto* hash : {"pending", "done", "excluded", "cat_excluded"}) {
            engine.on_torrent_added({hash, false});
        }
        // 未达标: 需管束(condition-met), 未满足(satisfied=false)
        CHECK(store.snapshot()->at("pending")->tags.contains("hr_met-hit"));
        CHECK(!store.snapshot()->at("pending")->tags.contains("hr_not-hit"));
        CHECK(!store.snapshot()->at("pending")->tags.contains("hr_sat-hit"));
        // 已达标(做种时长达标): 不管束, 已满足
        CHECK(!store.snapshot()->at("done")->tags.contains("hr_met-hit"));
        CHECK(store.snapshot()->at("done")->tags.contains("hr_not-hit"));
        CHECK(store.snapshot()->at("done")->tags.contains("hr_sat-hit"));
        // 排除表命中(标签 / 分类): _hr_guard 短路 => hr_managed=false, satisfied=false
        for (const auto* hash : {"excluded", "cat_excluded"}) {
            CHECK(!store.snapshot()->at(hash)->tags.contains("hr_met-hit"));
            CHECK(store.snapshot()->at(hash)->tags.contains("hr_not-hit"));
            CHECK(!store.snapshot()->at(hash)->tags.contains("hr_sat-hit"));
        }
        // dlsize 条件 + 分享率达标路径（浮点 condition_value 不截断）
        auto cfg2 = std::make_shared<ConfigView>(*cfg);
        cfg2->trackers.front().hr.condition_type = "dlsize";
        cfg2->trackers.front().hr.condition_value = 100.5;
        cfg2->trackers.front().hr.required_share_ratio = 2.0;
        auto small_dl = make_torrent("small_dl");
        small_dl.downloaded = 100;
        small_dl.seeding_time = 100;
        small_dl.ratio = 0.1;
        auto ratio_ok = make_torrent("ratio_ok");
        ratio_ok.downloaded = 100;
        ratio_ok.seeding_time = 100;
        ratio_ok.ratio = 2.0;
        auto_qb::torrent_store::TorrentStore store2;
        sync_store(store2, {{"small_dl", small_dl.clone()}, {"ratio_ok", ratio_ok.clone()}});
        FakeWrites writes2(store2);
        RuleEngine engine2(cfg2, store2, writes2);
        engine2.set_wall_clock([] { return 1000.0; });
        for (const auto* hash : {"small_dl", "ratio_ok"}) engine2.on_torrent_added({hash, false});
        CHECK(store2.snapshot()->at("small_dl")->tags.contains("hr_met-hit"));
        CHECK(!store2.snapshot()->at("small_dl")->tags.contains("hr_sat-hit"));
        CHECK(!store2.snapshot()->at("ratio_ok")->tags.contains("hr_met-hit"));
        CHECK(store2.snapshot()->at("ratio_ok")->tags.contains("hr_sat-hit"));
    }

    // ---------- N. F11 checking action via OpsPort: missing/Unsupported/Failed/Ok ----------
    {
        for (int mode = 0; mode < 4; ++mode) {
            auto cfg = config_with({});
            RuleView r = rule_with_tag("check_rule", "on_torrent_added", "");
            r.actions.clear();
            RuleActionView a;
            a.type = "checking";
            a.params["basic_check"] = "true";
            r.actions.push_back(a);
            cfg->rules.push_back(r);
            auto_qb::torrent_store::TorrentStore store;
            sync_store(store, {{"aaa", make_torrent("aaa")}});
            FakeWrites writes(store);
            FakeOps ops;
            ops.unsupported = (mode == 1);
            ops.fail = (mode == 2);
            RuleEngine engine(cfg, store, writes);
            if (mode != 0) {
                auto_qb::rules::RulePorts ports;
                ports.ops = &ops;
                engine.set_ports(ports);
            }
            engine.set_wall_clock([] { return 1000.0; });
            engine.on_torrent_added({"aaa", false});
            const auto* tr = last_trace(engine, "g.check_rule", "aaa");
            CHECK(tr != nullptr);
            if (tr) {
                CHECK_EQ(tr->actions.size(), static_cast<std::size_t>(1));
                if (mode == 3) {
                    CHECK_EQ(tr->verdict, std::string("executed"));
                    if (!tr->actions.empty()) CHECK_EQ(tr->actions[0].status, std::string("ok"));
                } else {
                    CHECK_EQ(tr->verdict, std::string("error"));
                    if (!tr->actions.empty()) CHECK_EQ(tr->actions[0].status, std::string("failed"));
                }
            }
            CHECK_EQ(ops.requests.size(), mode == 0 ? static_cast<std::size_t>(0) : static_cast<std::size_t>(1));
            CHECK_EQ(engine.applied_actions(), mode == 3 ? 1 : 0);
            CHECK_EQ(writes.count("add_tags"), 0);
        }
    }

    // 批次 3：interval 任务队列预算（max_tasks_per_tick）；无 runtime 时预算缺省取 20。
    {
        auto cfg = std::make_shared<ConfigView>();
        auto runtime = std::make_shared<auto_qb::contracts::RuntimeConfigView>();
        runtime->max_tasks_per_tick = 1;
        cfg->runtime = runtime;
        RuleView iv = rule_with_tag("iv_budget", "interval", "tick");
        iv.interval = 60.0;
        cfg->rules.push_back(iv);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"h1", make_torrent("h1")}, {"h2", make_torrent("h2")}, {"h3", make_torrent("h3")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false), 1);  // 预算 1：本轮只执行 1 个
        CHECK_EQ(engine.run_interval_tasks(false), 1);  // 其余到期任务下一 tick 继续
        CHECK_EQ(engine.run_interval_tasks(false), 1);
        int traces = 0;
        for (const auto& entry : engine.state().rule_traces) traces += static_cast<int>(entry.second.size());
        CHECK_EQ(traces, 3);

        // 夹具自建 ConfigView（无 runtime）：预算缺省取 20；注册 21 个到期 interval 任务，
        // 单 tick 泵出恰为缺省 20，下一 tick 继续泵出剩余 1 个。
        auto plain = std::make_shared<ConfigView>();
        RuleView iv2 = rule_with_tag("iv_plain", "interval", "tick2");
        iv2.interval = 60.0;
        plain->rules.push_back(iv2);
        auto_qb::torrent_store::TorrentStore plain_store;
        auto_qb::contracts::SyncResult plain_result;
        plain_result.full_update = true;
        for (int i = 1; i <= 21; ++i) {
            const std::string id = "p" + std::to_string(i);
            plain_result.torrents[id] = make_torrent(id).clone();
        }
        plain_store.apply_sync(plain_result);
        FakeWrites plain_writes(plain_store);
        RuleEngine plain_engine(plain, plain_store, plain_writes);
        plain_engine.set_wall_clock([] { return 1000.0; });
        plain_engine.on_post({});
        CHECK_EQ(plain_engine.run_interval_tasks(false), 20);
        CHECK_EQ(plain_engine.run_interval_tasks(false), 1);
    }

    // 批次 3：interval 任务对应种子被直接摘除（绕过事件清理）后，任务消亡且 interval_due 条目清理。
    {
        auto cfg = std::make_shared<ConfigView>();
        RuleView iv = rule_with_tag("iv_gone", "interval", "gone-tag");
        iv.interval = 60.0;
        cfg->rules.push_back(iv);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"gone", make_torrent("gone")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        double wall = 2000.0;
        engine.set_wall_clock([&] { return wall; });
        engine.on_post({});
        engine.run_interval_tasks(false);
        const std::string due_key = "g.iv_gone|gone";
        CHECK(engine.interval_due().count(due_key) == 1);
        // 直接从 store 摘除种子（不经过 on_events_removed/cleanup_hash），到点再泵任务线。
        store.apply_remove({"gone"});
        wall = 2060.0;
        CHECK_EQ(engine.run_interval_tasks(false), 1);  // 任务被泵出后消亡
        CHECK(engine.interval_due().count(due_key) == 0);
        // 消亡后再泵：队列已空，不再执行。
        CHECK_EQ(engine.run_interval_tasks(false), 0);
    }

    // 批次 3：interval 任务线把 retries_ 映射到任务退避/断点；退避期内不续跑，到点后从失败步骤续跑。
    {
        auto cfg = std::make_shared<ConfigView>();
        RuleView retry_rule = rule_with_tag("iv_retry", "interval", "");
        retry_rule.actions.clear();
        RuleActionView a1;
        a1.type = "add_tags";
        a1.tags = {"A"};
        RuleActionView a2;
        a2.type = "add_tags";
        a2.tags = {"B"};
        a2.policy = "retry";
        a2.retries = 2;
        a2.backoff = 30.0;
        retry_rule.actions.push_back(a1);
        retry_rule.actions.push_back(a2);
        cfg->rules.push_back(retry_rule);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        writes.fail_tags = {"B"};
        RuleEngine engine(cfg, store, writes);
        double wall = 3000.0;
        engine.set_wall_clock([&] { return wall; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false), 1);  // 首轮：A 成功、B 失败入重试
        CHECK_EQ(engine.retry_count(), static_cast<std::size_t>(1));
        CHECK_EQ(writes.count("add_tags"), 2);
        // 退避期内：任务未到点，队列不泵出、不新增写、重试挂起保留。
        wall = 3010.0;
        CHECK_EQ(engine.run_interval_tasks(false), 0);
        CHECK_EQ(engine.retry_count(), static_cast<std::size_t>(1));
        CHECK_EQ(writes.count("add_tags"), 2);
        // 到点后：从失败步骤 B 续跑（断点保留，不再重跑 A），重试清除。
        writes.fail_tags.clear();
        wall = 3030.0;
        CHECK_EQ(engine.run_interval_tasks(false), 1);
        CHECK_EQ(engine.retry_count(), static_cast<std::size_t>(0));
        CHECK_EQ(writes.count("add_tags"), 3);
        CHECK(store.snapshot()->at("aaa")->tags.contains("B"));
    }

    // 批次 3：interval 任务经 on_events_removed 摘除种子后，cleanup_hash 连堆内任务一并清理，队列消亡。
    {
        auto cfg = std::make_shared<ConfigView>();
        RuleView iv = rule_with_tag("iv_removed", "interval", "rm-tag");
        iv.interval = 60.0;
        cfg->rules.push_back(iv);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"rm", make_torrent("rm")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 4000.0; });
        engine.on_post({});
        engine.run_interval_tasks(false);
        const std::string due_key = "g.iv_removed|rm";
        CHECK(engine.interval_due().count(due_key) == 1);
        // 事件移除：cleanup_hash 同时清 registry/interval_due/堆内任务。
        auto_qb::contracts::EventsRemoved removed;
        removed.names = {"rm"};
        engine.on_events_removed(removed);
        CHECK(engine.interval_due().count(due_key) == 0);
        CHECK_EQ(engine.run_interval_tasks(false), 0);
    }

    // 批次 3：interval 任务登记后规则被禁用，任务走消亡分支、interval_due 清理，后续 tick 不再执行。
    {
        auto cfg = std::make_shared<ConfigView>();
        RuleView iv = rule_with_tag("iv_disabled", "interval", "dis-tag");
        iv.interval = 60.0;
        cfg->rules.push_back(iv);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"dis", make_torrent("dis")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        double wall = 5000.0;
        engine.set_wall_clock([&] { return wall; });
        engine.on_post({});
        engine.run_interval_tasks(false);
        const std::string due_key = "g.iv_disabled|dis";
        CHECK(engine.interval_due().count(due_key) == 1);
        // 禁用规则（经原可变配置别名；引擎持 const 视图）。
        cfg->rules.front().enabled = false;
        wall = 5060.0;
        CHECK_EQ(engine.run_interval_tasks(false), 1);  // 泵出后走消亡分支
        CHECK(engine.interval_due().count(due_key) == 0);
        CHECK_EQ(engine.run_interval_tasks(false), 0);
    }

    // 批次 3 回归：tracker 绑定变化后，sync_interval_registry 仅清 registry，遗留堆内任务
    // 执行前发现规则已非该种子候选规则，须消亡且不再触发写入或重入队。
    {
        auto cfg = std::make_shared<ConfigView>();
        TrackerConfigView tc;
        tc.name = "site";
        tc.domains = {"site.example"};
        tc.rules = {"@g.iv_bind"};
        cfg->trackers.push_back(tc);
        RuleView iv = rule_with_tag("iv_bind", "interval", "B-tag");
        iv.interval = 60.0;
        cfg->rules.push_back(iv);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"bind", make_torrent("bind")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        double wall = 6000.0;
        engine.set_wall_clock([&] { return wall; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false), 1);
        CHECK_EQ(writes.count("add_tags"), 1);
        const std::string due_key = "g.iv_bind|bind";
        CHECK(engine.interval_due().count(due_key) == 1);
        // 经原可变配置别名改绑定（不触发 L2 重建，保留堆内遗留任务）。
        cfg->trackers.front().rules = {"@g.other"};
        wall = 6060.0;
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false), 1);  // 泵出后走消亡分支
        CHECK_EQ(writes.count("add_tags"), 1);          // 越界规则不再触发写入
        CHECK(engine.interval_due().count(due_key) == 0);
        CHECK_EQ(engine.run_interval_tasks(false), 0);  // 任务未自我重入队
        wall = 6120.0;
        CHECK_EQ(engine.run_interval_tasks(false), 0);
        CHECK_EQ(writes.count("add_tags"), 1);
    }

    // Direct parser/helper branches and L2 tracker-binding comparison.
    CHECK(RuleEngine::matches_assignment(">=1GiB", 2LL * 1024 * 1024 * 1024));
    CHECK(!RuleEngine::matches_assignment(">=1GiB", 1024LL * 1024 * 1024 - 1));
    CHECK(RuleEngine::match_patterns("/Show/ep.mkv", {"/Show/ep.mkv"}, true));
    CHECK(!RuleEngine::match_patterns("/Show/ep.mkv", {"", "/Other/ep.mkv"}, true));
    CHECK(RuleEngine::is_manual_speed_limit(1024));
    CHECK(!RuleEngine::is_manual_speed_limit(2048));
    CHECK(!RuleEngine::is_manual_speed_limit(0));
    CHECK(RuleEngine::matches_state("downloading", {"is_downloading"}));
    CHECK(!RuleEngine::matches_state("downloading", {"is_paused"}));

    {
        auto old_tracker_config = std::make_shared<ConfigView>();
        TrackerConfigView old_tracker;
        old_tracker.name = "site";
        old_tracker.domains = {"old.example"};
        old_tracker.groups = {"g1"};
        old_tracker.rules = {"@g.r"};
        old_tracker_config->trackers.push_back(old_tracker);

        auto same_tracker_config = std::make_shared<ConfigView>(*old_tracker_config);
        CHECK(!RuleEngine::rebuild_needed(*old_tracker_config, *same_tracker_config));

        auto changed_domain = std::make_shared<ConfigView>(*old_tracker_config);
        changed_domain->trackers.front().domains = {"new.example"};
        CHECK(RuleEngine::rebuild_needed(*old_tracker_config, *changed_domain));

        auto changed_groups = std::make_shared<ConfigView>(*old_tracker_config);
        changed_groups->trackers.front().groups = {"g2"};
        CHECK(RuleEngine::rebuild_needed(*old_tracker_config, *changed_groups));

        auto changed_rules = std::make_shared<ConfigView>(*old_tracker_config);
        changed_rules->trackers.front().rules = {"@g.other"};
        CHECK(RuleEngine::rebuild_needed(*old_tracker_config, *changed_rules));
    }

    // ---------- 批次 4：interval 泵内跨种子批量写 ----------
    {
        // T1：同标签集跨种子合并；超过 200 hash 按 200 分片。
        auto cfg = std::make_shared<ConfigView>();
        RuleView iv = rule_with_tag("b_merge", "interval", "X");
        iv.interval = 60.0;
        cfg->rules.push_back(iv);
        auto_qb::torrent_store::TorrentStore store;
        auto_qb::contracts::SyncResult result;
        result.full_update = true;
        for (int i = 0; i < 201; ++i) {
            const std::string id = "m" + std::to_string(i);
            result.torrents[id] = make_torrent(id).clone();
        }
        store.apply_sync(result);
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 300), 201);
        CHECK_EQ(writes.count("add_tags"), 2);
        std::vector<const WriteCall*> add_calls;
        for (const auto& call : writes.calls) {
            if (call.action == "add_tags") add_calls.push_back(&call);
        }
        CHECK_EQ(add_calls.size(), static_cast<std::size_t>(2));
        CHECK_EQ(add_calls[0]->hashes.size(), static_cast<std::size_t>(200));
        CHECK_EQ(add_calls[1]->hashes.size(), static_cast<std::size_t>(1));
        // 快照按 id 词法序入队，队列同 next_run 按入队序号 FIFO：按入队顺序钉住两片拼接的
        // 精确序列（前 200 个为第一批，最后 1 个为第二批），乱序或逆序拼接均判红。
        std::set<std::string> ordered_ids;
        for (int i = 0; i < 201; ++i) ordered_ids.insert("m" + std::to_string(i));
        const std::vector<std::string> expected(ordered_ids.begin(), ordered_ids.end());
        std::vector<std::string> concatenated = add_calls[0]->hashes;
        concatenated.insert(concatenated.end(), add_calls[1]->hashes.begin(), add_calls[1]->hashes.end());
        CHECK(concatenated == expected);
        for (std::size_t i = 0; i < add_calls[0]->hashes.size() && i < expected.size(); ++i) {
            CHECK_EQ(add_calls[0]->hashes[i], expected[i]);
        }
        if (!add_calls[1]->hashes.empty()) CHECK_EQ(add_calls[1]->hashes[0], expected.back());
        for (int i = 0; i < 201; ++i) {
            const std::string id = "m" + std::to_string(i);
            CHECK(store.snapshot()->at(id)->tags.contains("X"));
        }
    }
    {
        // T2a：标签集不同的 add_tags 互不合并（X 与 Y 不会出现在同一批）。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rx = rule_with_tag("b_x", "interval", "X");
        rx.interval = 60.0;
        RuleView ry = rule_with_tag("b_y", "interval", "Y");
        ry.interval = 60.0;
        cfg->rules = {rx, ry};
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"a", make_torrent("a")}, {"b", make_torrent("b")}, {"c", make_torrent("c")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 300), 6);
        std::set<std::string> x_hashes, y_hashes;
        for (const auto& call : writes.calls) {
            if (call.action != "add_tags") continue;
            CHECK(call.args == std::vector<std::string>({"X"}) || call.args == std::vector<std::string>({"Y"}));
            for (const auto& h : call.hashes) {
                if (call.args == std::vector<std::string>({"X"})) x_hashes.insert(h);
                else y_hashes.insert(h);
            }
        }
        CHECK_EQ(x_hashes.size(), static_cast<std::size_t>(3));
        CHECK_EQ(y_hashes.size(), static_cast<std::size_t>(3));
    }
    {
        // T2b：同目标分类的 set_category 跨种子合并为一批。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rc;
        rc.group = "g";
        rc.name = "b_cat";
        rc.trigger = "interval";
        rc.interval = 60.0;
        RuleActionView cat;
        cat.type = "add_category";
        cat.scalar = "动画";
        cat.params["overwrite"] = "true";
        rc.actions.push_back(cat);
        cfg->rules.push_back(rc);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"a", make_torrent("a")}, {"b", make_torrent("b")}, {"c", make_torrent("c")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 300), 3);
        CHECK_EQ(writes.count("set_category"), 1);
        const WriteCall* cat_call = writes.last("set_category");
        CHECK(cat_call != nullptr);
        if (cat_call) CHECK_EQ(cat_call->hashes.size(), static_cast<std::size_t>(3));
        CHECK(store.snapshot()->at("a")->category == "动画");
    }
    {
        // T3：多种子——add_tags 批先累积 A、B；第二个动作触及待处理批次种子时前批全量冲刷。
        auto cfg = std::make_shared<ConfigView>();
        RuleView ro;
        ro.group = "g";
        ro.name = "b_order";
        ro.trigger = "interval";
        ro.interval = 60.0;
        RuleActionView a1;
        a1.type = "add_tags";
        a1.tags = {"X"};
        RuleActionView a2;
        a2.type = "add_category";
        a2.scalar = "动画";
        a2.params["overwrite"] = "true";
        ro.actions = {a1, a2};
        cfg->rules.push_back(ro);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"o1", make_torrent("o1")}, {"o2", make_torrent("o2")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 300), 2);
        // 引擎按种子串行执行整条动作链：同种子第二个动作入队时先全量冲刷前批（首轮附带
        // create_category），每次冲突冲刷恰为 1 个请求、每个请求恰含 1 个种子，且逐种子
        // add_tags 必先于 set_category。按 writes.calls 顺序钉住完整动作序列与批次边界：
        // create_category → add_tags(o1) → set_category(o1) → add_tags(o2) → set_category(o2)。
        CHECK_EQ(writes.calls.size(), static_cast<std::size_t>(5));
        const std::vector<std::string> expected_actions = {
            "create_category", "add_tags", "set_category", "add_tags", "set_category"};
        const std::vector<std::vector<std::string>> expected_hashes = {
            {}, {"o1"}, {"o1"}, {"o2"}, {"o2"}};
        for (std::size_t i = 0; i < expected_actions.size() && i < writes.calls.size(); ++i) {
            const auto& c = writes.calls[i];
            CHECK_EQ(c.action, expected_actions[i]);
            CHECK(c.hashes == expected_hashes[i]);
            if (c.action == "add_tags") CHECK(c.args == std::vector<std::string>({"X"}));
            if (c.action == "set_category") CHECK_EQ(c.text, std::string("动画"));
        }
        CHECK(store.snapshot()->at("o1")->tags.contains("X"));
        CHECK(store.snapshot()->at("o1")->category == "动画");
        CHECK(store.snapshot()->at("o2")->tags.contains("X"));
        CHECK(store.snapshot()->at("o2")->category == "动画");
    }
    {
        // T4：整批视为失败——不写 exec_history、不套用本地状态、trace 按 on_error=stop 记失败。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rf = rule_with_tag("b_fail", "interval", "X");
        rf.interval = 60.0;
        cfg->rules.push_back(rf);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"f1", make_torrent("f1")}, {"f2", make_torrent("f2")}, {"f3", make_torrent("f3")}});
        FakeWrites writes(store);
        writes.fail_all = true;
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 300), 3);
        CHECK_EQ(writes.count("add_tags"), 1);  // 三个种子合并为一次请求
        for (const auto& id : {"f1", "f2", "f3"}) {
            CHECK(!store.snapshot()->at(id)->tags.contains("X"));
        }
        CHECK(engine.state().exec_history.empty());
        CHECK_EQ(engine.applied_actions(), 0);
        for (const auto& id : {"f1", "f2", "f3"}) {
            const auto* trace = last_trace(engine, "g.b_fail", id);
            CHECK(trace != nullptr);
            if (trace) {
                CHECK_EQ(trace->verdict, std::string("error"));
                CHECK_EQ(trace->actions.size(), static_cast<std::size_t>(1));
                CHECK_EQ(trace->actions[0].status, std::string("failed"));
                CHECK_EQ(trace->actions[0].disposition, std::string("stop"));
            }
        }
    }
    {
        // T5：批次失败按 on_error=retry 挂起退避；退避期内不续跑。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rr;
        rr.group = "g";
        rr.name = "b_retry";
        rr.trigger = "interval";
        rr.interval = 60.0;
        RuleActionView a1;
        a1.type = "add_tags";
        a1.tags = {"A"};
        RuleActionView a2;
        a2.type = "add_tags";
        a2.tags = {"B"};
        a2.policy = "retry";
        a2.retries = 2;
        a2.backoff = 30.0;
        rr.actions = {a1, a2};
        cfg->rules.push_back(rr);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"r1", make_torrent("r1")}});
        FakeWrites writes(store);
        writes.fail_tags = {"B"};
        RuleEngine engine(cfg, store, writes);
        double wall = 3000.0;
        engine.set_wall_clock([&] { return wall; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false), 1);
        CHECK_EQ(writes.count("add_tags"), 2);  // A 一批、B 一批
        CHECK_EQ(engine.retry_count(), static_cast<std::size_t>(1));
        CHECK(engine.state().exec_history.empty());
        CHECK(!store.snapshot()->at("r1")->tags.contains("B"));
        const auto* trace = last_trace(engine, "g.b_retry", "r1");
        CHECK(trace != nullptr);
        if (trace) {
            CHECK_EQ(trace->actions.size(), static_cast<std::size_t>(2));
            CHECK_EQ(trace->actions[1].status, std::string("failed"));
            CHECK_EQ(trace->actions[1].disposition, std::string("retry"));
        }
        wall = 3010.0;
        CHECK_EQ(engine.run_interval_tasks(false), 0);
        CHECK_EQ(engine.retry_count(), static_cast<std::size_t>(1));
    }
    {
        // T5b：多种子同批 retry 失败——逐 hash 登记退避、trace.retry 置位、disposition=retry、
        // verdict=retry；退避期内各任务均不续跑。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rr;
        rr.group = "g";
        rr.name = "b_retry_multi";
        rr.trigger = "interval";
        rr.interval = 60.0;
        RuleActionView rb;
        rb.type = "add_tags";
        rb.tags = {"B"};
        rb.policy = "retry";
        rb.retries = 2;
        rb.backoff = 30.0;
        rr.actions.push_back(rb);
        cfg->rules.push_back(rr);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"rA", make_torrent("rA")}, {"rB", make_torrent("rB")}});
        FakeWrites writes(store);
        writes.fail_tags = {"B"};
        RuleEngine engine(cfg, store, writes);
        double wall = 3000.0;
        engine.set_wall_clock([&] { return wall; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false), 2);
        CHECK_EQ(writes.count("add_tags"), 1);
        CHECK_EQ(engine.retry_count(), static_cast<std::size_t>(2));
        for (const auto& id : {"rA", "rB"}) {
            CHECK(engine.has_pending_retry("g.b_retry_multi", id));
            const auto* trace = last_trace(engine, "g.b_retry_multi", id);
            CHECK(trace != nullptr);
            if (trace) {
                CHECK_EQ(trace->verdict, std::string("retry"));
                CHECK(trace->retry);
                CHECK_EQ(trace->retry_attempt, 1);
                CHECK_EQ(trace->actions.size(), static_cast<std::size_t>(1));
                CHECK_EQ(trace->actions[0].status, std::string("failed"));
                CHECK_EQ(trace->actions[0].disposition, std::string("retry"));
            }
        }
        CHECK(engine.state().exec_history.empty());
        wall = 3010.0;
        CHECK_EQ(engine.run_interval_tasks(false), 0);  // 退避期内均不续跑
        CHECK_EQ(engine.retry_count(), static_cast<std::size_t>(2));
    }
    {
        // T6：dry_run 不发写请求（端口 dry_run 回执），store 与本地状态不变，trace 形状一致。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rd = rule_with_tag("b_dry", "interval", "X");
        rd.interval = 60.0;
        cfg->rules.push_back(rd);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"d1", make_torrent("d1")}, {"d2", make_torrent("d2")}, {"d3", make_torrent("d3")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(true, 300), 3);
        CHECK_EQ(writes.count("add_tags"), 1);
        for (const auto& call : writes.calls) CHECK(call.dry_run);
        for (const auto& id : {"d1", "d2", "d3"}) {
            CHECK(!store.snapshot()->at(id)->tags.contains("X"));
        }
        CHECK_EQ(engine.applied_actions(), 0);
        const auto* trace = last_trace(engine, "g.b_dry", "d1");
        CHECK(trace != nullptr);
        if (trace) {
            CHECK(trace->dry_run);
            CHECK_EQ(trace->verdict, std::string("executed"));
            CHECK_EQ(trace->actions.size(), static_cast<std::size_t>(1));
            CHECK_EQ(trace->actions[0].status, std::string("ok"));
        }
    }
    {
        // T7：事件规则仍逐种子直写，不并入 interval 批次。
        auto cfg = std::make_shared<ConfigView>();
        RuleView iv = rule_with_tag("b_pump", "interval", "X");
        iv.interval = 60.0;
        RuleView evt = rule_with_tag("b_evt", "on_torrent_added", "Y");
        cfg->rules = {iv, evt};
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"e1", make_torrent("e1")}, {"e2", make_torrent("e2")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        engine.run_interval_tasks(false, 300);
        // 事件触发：新种子的 Y 标签写为单 hash 请求。
        auto_qb::contracts::Torrent added = make_torrent("e3");
        auto_qb::contracts::SyncResult add_result;
        add_result.full_update = true;
        add_result.torrents["e3"] = added.clone();
        store.apply_sync(add_result);
        engine.on_torrent_added({"e3", false});
        const WriteCall* y_call = writes.last("add_tags");
        CHECK(y_call != nullptr);
        if (y_call) {
            CHECK(y_call->args == std::vector<std::string>({"Y"}));
            CHECK_EQ(y_call->hashes.size(), static_cast<std::size_t>(1));
            CHECK_EQ(y_call->hashes.front(), std::string("e3"));
        }
    }
    {
        // T8：remove_tags 跨种子合并为一批，成功后本地标签套用。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rr;
        rr.group = "g";
        rr.name = "b_rmtag";
        rr.trigger = "interval";
        rr.interval = 60.0;
        RuleActionView rm;
        rm.type = "remove_tags";
        rm.patterns = {"old"};
        rr.actions.push_back(rm);
        cfg->rules.push_back(rr);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"u1", make_torrent("u1")}, {"u2", make_torrent("u2")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 300), 2);
        CHECK_EQ(writes.count("remove_tags"), 1);
        const WriteCall* rm_call = writes.last("remove_tags");
        CHECK(rm_call != nullptr);
        if (rm_call) CHECK_EQ(rm_call->hashes.size(), static_cast<std::size_t>(2));
        CHECK(store.snapshot()->at("u1")->tags.contains("keep"));
        CHECK(!store.snapshot()->at("u1")->tags.contains("old"));
        CHECK(store.snapshot()->at("u2")->tags.contains("keep"));
        CHECK(!store.snapshot()->at("u2")->tags.contains("old"));
    }
    {
        // T9：pause / resume 跨种子合并为一批（本地状态不进 store，只断言请求落位）。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rp;
        rp.group = "g";
        rp.name = "b_pause";
        rp.trigger = "interval";
        rp.interval = 60.0;
        RuleActionView stop;
        stop.type = "stop";
        rp.actions.push_back(stop);
        RuleView rs;
        rs.group = "g";
        rs.name = "b_resume";
        rs.trigger = "interval";
        rs.interval = 60.0;
        RuleActionView start;
        start.type = "start";
        rs.actions.push_back(start);
        cfg->rules = {rp, rs};
        auto_qb::torrent_store::TorrentStore store;
        auto_qb::contracts::Torrent q1 = make_torrent("q1");
        auto_qb::contracts::Torrent q2 = make_torrent("q2");
        q1.state = "stoppedUP";
        q2.state = "stoppedUP";
        sync_store(store, {{"p1", make_torrent("p1")}, {"p2", make_torrent("p2")},
                           {"q1", std::move(q1)}, {"q2", std::move(q2)}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 300), 8);
        CHECK_EQ(writes.count("pause"), 1);
        CHECK_EQ(writes.count("resume"), 1);
        const WriteCall* pause_call = writes.last("pause");
        const WriteCall* resume_call = writes.last("resume");
        CHECK(pause_call != nullptr && pause_call->hashes.size() == static_cast<std::size_t>(2));
        CHECK(resume_call != nullptr && resume_call->hashes.size() == static_cast<std::size_t>(2));
        if (pause_call) {
            std::set<std::string> pause_set(pause_call->hashes.begin(), pause_call->hashes.end());
            CHECK(pause_set.count("p1") == 1 && pause_set.count("p2") == 1);
        }
        if (resume_call) {
            std::set<std::string> resume_set(resume_call->hashes.begin(), resume_call->hashes.end());
            CHECK(resume_set.count("q1") == 1 && resume_set.count("q2") == 1);
        }
    }
    {
        // T10：remove_category（清空分类）跨种子合并为一批，成功后本地分类套用。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rc;
        rc.group = "g";
        rc.name = "b_rmcat";
        rc.trigger = "interval";
        rc.interval = 60.0;
        RuleActionView rmcat;
        rmcat.type = "remove_category";
        rc.actions.push_back(rmcat);
        cfg->rules.push_back(rc);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"c1", make_torrent("c1")}, {"c2", make_torrent("c2")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 300), 2);
        CHECK_EQ(writes.count("set_category"), 1);
        const WriteCall* cat_call = writes.last("set_category");
        CHECK(cat_call != nullptr);
        if (cat_call) CHECK_EQ(cat_call->hashes.size(), static_cast<std::size_t>(2));
        CHECK(store.snapshot()->at("c1")->category.empty());
        CHECK(store.snapshot()->at("c2")->category.empty());
    }
    {
        // T11：其余四动作批量失败补偿——本地状态不变、exec_history 无记录、trace 按 stop 改写。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rf;
        rf.group = "g";
        rf.name = "b_fail_rmtag";
        rf.trigger = "interval";
        rf.interval = 60.0;
        RuleActionView rm;
        rm.type = "remove_tags";
        rm.patterns = {"old"};
        rf.actions.push_back(rm);
        cfg->rules.push_back(rf);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"w1", make_torrent("w1")}, {"w2", make_torrent("w2")}});
        FakeWrites writes(store);
        writes.fail_all = true;
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 300), 2);
        CHECK_EQ(writes.count("remove_tags"), 1);
        CHECK(store.snapshot()->at("w1")->tags.contains("old"));
        CHECK(store.snapshot()->at("w2")->tags.contains("old"));
        CHECK(engine.state().exec_history.empty());
        CHECK_EQ(engine.applied_actions(), 0);
        for (const auto& id : {"w1", "w2"}) {
            const auto* trace = last_trace(engine, "g.b_fail_rmtag", id);
            CHECK(trace != nullptr);
            if (trace) {
                CHECK_EQ(trace->verdict, std::string("error"));
                CHECK_EQ(trace->actions[0].status, std::string("failed"));
                CHECK_EQ(trace->actions[0].disposition, std::string("stop"));
            }
        }
    }
    {
        // T12：pause 批量失败补偿（store 无状态可回滚，断言 exec_history/trace）。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rf;
        rf.group = "g";
        rf.name = "b_fail_pause";
        rf.trigger = "interval";
        rf.interval = 60.0;
        RuleActionView stop;
        stop.type = "stop";
        rf.actions.push_back(stop);
        cfg->rules.push_back(rf);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"p1", make_torrent("p1")}, {"p2", make_torrent("p2")}});
        FakeWrites writes(store);
        writes.fail_all = true;
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 300), 2);
        CHECK_EQ(writes.count("pause"), 1);
        CHECK(engine.state().exec_history.empty());
        CHECK_EQ(engine.applied_actions(), 0);
        for (const auto& id : {"p1", "p2"}) {
            const auto* trace = last_trace(engine, "g.b_fail_pause", id);
            CHECK(trace != nullptr);
            if (trace) {
                CHECK_EQ(trace->verdict, std::string("error"));
                CHECK_EQ(trace->actions[0].status, std::string("failed"));
                CHECK_EQ(trace->actions[0].disposition, std::string("stop"));
            }
        }
    }
    {
        // T12b：resume 批量失败补偿（store 无状态可回滚，断言 exec_history/trace）。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rf;
        rf.group = "g";
        rf.name = "b_fail_resume";
        rf.trigger = "interval";
        rf.interval = 60.0;
        RuleActionView start;
        start.type = "start";
        rf.actions.push_back(start);
        cfg->rules.push_back(rf);
        auto_qb::torrent_store::TorrentStore store;
        auto_qb::contracts::Torrent q1 = make_torrent("q1");
        auto_qb::contracts::Torrent q2 = make_torrent("q2");
        q1.state = "stoppedUP";
        q2.state = "stoppedUP";
        sync_store(store, {{"q1", std::move(q1)}, {"q2", std::move(q2)}});
        FakeWrites writes(store);
        writes.fail_all = true;
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 300), 2);
        CHECK_EQ(writes.count("resume"), 1);
        CHECK(engine.state().exec_history.empty());
        CHECK_EQ(engine.applied_actions(), 0);
        for (const auto& id : {"q1", "q2"}) {
            const auto* trace = last_trace(engine, "g.b_fail_resume", id);
            CHECK(trace != nullptr);
            if (trace) {
                CHECK_EQ(trace->verdict, std::string("error"));
                CHECK_EQ(trace->actions[0].status, std::string("failed"));
                CHECK_EQ(trace->actions[0].disposition, std::string("stop"));
            }
        }
    }
    {
        // T12c：set_category 批量失败补偿——旧分类不被覆盖、exec_history 无记录、trace 改写。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rf;
        rf.group = "g";
        rf.name = "b_fail_cat";
        rf.trigger = "interval";
        rf.interval = 60.0;
        RuleActionView cat;
        cat.type = "add_category";
        cat.scalar = "动画";
        cat.params["overwrite"] = "true";
        rf.actions.push_back(cat);
        cfg->rules.push_back(rf);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"c1", make_torrent("c1")}, {"c2", make_torrent("c2")}});
        store.apply_add_category("动画");  // 跳过 create_category 前置，直接走 set_category 批量分支
        FakeWrites writes(store);
        writes.fail_all = true;
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 300), 2);
        CHECK_EQ(writes.count("set_category"), 1);
        CHECK(store.snapshot()->at("c1")->category == "电影");
        CHECK(store.snapshot()->at("c2")->category == "电影");
        CHECK(engine.state().exec_history.empty());
        CHECK_EQ(engine.applied_actions(), 0);
        for (const auto& id : {"c1", "c2"}) {
            const auto* trace = last_trace(engine, "g.b_fail_cat", id);
            CHECK(trace != nullptr);
            if (trace) {
                CHECK_EQ(trace->verdict, std::string("error"));
                CHECK_EQ(trace->actions[0].status, std::string("failed"));
                CHECK_EQ(trace->actions[0].disposition, std::string("stop"));
            }
        }
    }
    {
        // T12d：批量失败补偿回填旧值——预置旧 exec_history 记录与旧 auto_categories，
        // 失败后旧执行记录按备份值恢复（不被擦除），旧自动分类回填，而非覆盖/清空。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rf;
        rf.group = "g";
        rf.name = "b_rollback";
        rf.trigger = "interval";
        rf.interval = 60.0;
        RuleActionView cat;
        cat.type = "add_category";
        cat.scalar = "动画";
        cat.params["overwrite"] = "true";
        rf.actions.push_back(cat);
        cfg->rules.push_back(rf);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"v1", make_torrent("v1")}});
        store.apply_add_category("动画");  // 跳过 create_category 前置
        FakeWrites writes(store);
        writes.fail_all = true;
        RuleEngine engine(cfg, store, writes);
        // 预置旧执行记录与旧自动分类（模拟上一轮已成功执行过该规则）。
        auto_qb::rules::RuleExecRecord prior;
        prior.ts = 111.0;
        prior.date = "2026-01-01";
        prior.hour = 9;
        engine.state().exec_history["g.b_rollback:v1"] = prior;
        engine.state().auto_categories["v1"] = "旧分类";
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 300), 1);
        CHECK_EQ(writes.count("set_category"), 1);
        // 旧执行记录回填：键仍在，ts/date/hour 均为备份值。
        const auto eit = engine.state().exec_history.find("g.b_rollback:v1");
        CHECK(eit != engine.state().exec_history.end());
        if (eit != engine.state().exec_history.end()) {
            CHECK_EQ(eit->second.ts, 111.0);
            CHECK_EQ(eit->second.date, std::string("2026-01-01"));
            CHECK_EQ(eit->second.hour, 9);
        }
        // 旧自动分类回填：未被覆盖为“动画”，也未被清空。
        const auto ait = engine.state().auto_categories.find("v1");
        CHECK(ait != engine.state().auto_categories.end());
        if (ait != engine.state().auto_categories.end()) {
            CHECK_EQ(ait->second, std::string("旧分类"));
        }
        CHECK_EQ(engine.applied_actions(), 0);
    }
    {
        // T13：retry 策略动作随批成功——重试条目不残留、trace.retry 未置位、exec_history 落一条。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rr;
        rr.group = "g";
        rr.name = "b_retry_ok";
        rr.trigger = "interval";
        rr.interval = 60.0;
        RuleActionView rb;
        rb.type = "add_tags";
        rb.tags = {"B"};
        rb.policy = "retry";
        rb.retries = 2;
        rb.backoff = 30.0;
        rr.actions.push_back(rb);
        cfg->rules.push_back(rr);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"k1", make_torrent("k1")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false), 1);
        CHECK_EQ(engine.retry_count(), static_cast<std::size_t>(0));
        const auto* trace = last_trace(engine, "g.b_retry_ok", "k1");
        CHECK(trace != nullptr);
        if (trace) {
            CHECK(!trace->retry);
            CHECK_EQ(trace->verdict, std::string("executed"));
        }
        CHECK_EQ(engine.state().exec_history.size(), static_cast<std::size_t>(1));
    }
    {
        // T14：dry_run 与非 dry_run 同规则同种子 trace 形状同构（动作步数/step/动作名一致）。
        auto make_cfg = [] {
            auto cfg = std::make_shared<ConfigView>();
            RuleView rd = rule_with_tag("b_shape", "interval", "X");
            rd.interval = 60.0;
            cfg->rules.push_back(rd);
            return cfg;
        };
        auto_qb::torrent_store::TorrentStore dry_store;
        sync_store(dry_store, {{"s1", make_torrent("s1")}});
        FakeWrites dry_writes(dry_store);
        RuleEngine dry_engine(make_cfg(), dry_store, dry_writes);
        dry_engine.set_wall_clock([] { return 1000.0; });
        dry_engine.on_post({});
        dry_engine.run_interval_tasks(true, 300);

        auto_qb::torrent_store::TorrentStore live_store;
        sync_store(live_store, {{"s1", make_torrent("s1")}});
        FakeWrites live_writes(live_store);
        RuleEngine live_engine(make_cfg(), live_store, live_writes);
        live_engine.set_wall_clock([] { return 1000.0; });
        live_engine.on_post({});
        live_engine.run_interval_tasks(false, 300);

        const auto* dry_trace = last_trace(dry_engine, "g.b_shape", "s1");
        const auto* live_trace = last_trace(live_engine, "g.b_shape", "s1");
        CHECK(dry_trace != nullptr && live_trace != nullptr);
        if (dry_trace && live_trace) {
            CHECK(dry_trace->dry_run);
            CHECK(!live_trace->dry_run);
            CHECK_EQ(dry_trace->actions.size(), live_trace->actions.size());
            CHECK_EQ(dry_trace->actions.size(), static_cast<std::size_t>(1));
            CHECK_EQ(dry_trace->actions[0].step, live_trace->actions[0].step);
            CHECK_EQ(dry_trace->actions[0].action, live_trace->actions[0].action);
            CHECK_EQ(dry_trace->verdict, live_trace->verdict);
        }
        CHECK(dry_writes.count("add_tags") == live_writes.count("add_tags"));
    }
    {
        // T15：dry_run 批量覆盖 remove_tags / set_category / pause / resume——dry 回执不写 store、
        // 不计数 applied_actions，trace 形状正常。
        auto cfg = std::make_shared<ConfigView>();
        RuleView rm;
        rm.group = "g";
        rm.name = "b_dry_rm";
        rm.trigger = "interval";
        rm.interval = 60.0;
        RuleActionView rm_a;
        rm_a.type = "remove_tags";
        rm_a.patterns = {"old"};
        rm.actions.push_back(rm_a);
        RuleView cat;
        cat.group = "g";
        cat.name = "b_dry_cat";
        cat.trigger = "interval";
        cat.interval = 60.0;
        RuleActionView cat_a;
        cat_a.type = "add_category";
        cat_a.scalar = "动画";
        cat_a.params["overwrite"] = "true";
        cat.actions.push_back(cat_a);
        RuleView stop;
        stop.group = "g";
        stop.name = "b_dry_stop";
        stop.trigger = "interval";
        stop.interval = 60.0;
        RuleActionView stop_a;
        stop_a.type = "stop";
        stop.actions.push_back(stop_a);
        RuleView start;
        start.group = "g";
        start.name = "b_dry_start";
        start.trigger = "interval";
        start.interval = 60.0;
        RuleActionView start_a;
        start_a.type = "start";
        start.actions.push_back(start_a);
        cfg->rules = {rm, cat, stop, start};
        auto_qb::torrent_store::TorrentStore store;
        auto_qb::contracts::Torrent v1 = make_torrent("v1");
        auto_qb::contracts::Torrent v2 = make_torrent("v2");
        v1.state = "stoppedUP";
        v2.state = "stoppedUP";
        sync_store(store, {{"u1", make_torrent("u1")}, {"u2", make_torrent("u2")},
                           {"v1", std::move(v1)}, {"v2", std::move(v2)}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(true, 300), 16);  // 4 种子 × 4 规则
        CHECK(writes.count("remove_tags") >= 1);
        CHECK(writes.count("set_category") >= 1);
        CHECK(writes.count("pause") >= 1);
        CHECK(writes.count("resume") >= 1);
        for (const auto& call : writes.calls) CHECK(call.dry_run);
        // dry 不套用本地状态：标签/分类保留，applied_actions 不计数。
        CHECK(store.snapshot()->at("u1")->tags.contains("old"));
        CHECK(store.snapshot()->at("u2")->tags.contains("old"));
        CHECK(store.snapshot()->at("u1")->category == "电影");
        CHECK(store.snapshot()->at("u2")->category == "电影");
        CHECK_EQ(engine.applied_actions(), 0);
        for (const auto& id : {"u1", "u2"}) {
            const auto* t_rm = last_trace(engine, "g.b_dry_rm", id);
            const auto* t_cat = last_trace(engine, "g.b_dry_cat", id);
            CHECK(t_rm != nullptr && t_cat != nullptr);
            if (t_rm) CHECK(t_rm->dry_run);
            if (t_cat) CHECK(t_cat->dry_run);
        }
        for (const auto& id : {"v1", "v2"}) {
            const auto* t_start = last_trace(engine, "g.b_dry_start", id);
            CHECK(t_start != nullptr);
            if (t_start) CHECK(t_start->dry_run);
        }
    }
    {
        // T16：drop_batch_for_hash 重建开放批须按 kBatchMaxHashes=200 切片。
        // 在首次批量写回执内触发 on_removed_scan → cleanup_hash → drop_batch_for_hash，
        // 检查重建后待冲刷的同键多满片不会合并成 >200 hash 的单次写请求。
        class HookWrites : public FakeWrites {
        public:
            explicit HookWrites(auto_qb::contracts::TorrentMutations& store) : FakeWrites(store) {}
            WriteReceipt add_tags(const std::vector<std::string>& hashes,
                                  const std::vector<std::string>& tags, bool dry_run) override {
                const auto receipt = FakeWrites::add_tags(hashes, tags, dry_run);
                if (armed) {
                    armed = false;
                    engine->on_removed_scan(auto_qb::contracts::RemovedScan{{"d0"}});
                }
                return receipt;
            }
            auto_qb::rules::RuleEngine* engine = nullptr;
            bool armed = true;
        };
        auto cfg = std::make_shared<ConfigView>();
        RuleView iv = rule_with_tag("b_rebuild", "interval", "Z");
        iv.interval = 60.0;
        cfg->rules.push_back(iv);
        auto_qb::torrent_store::TorrentStore store;
        auto_qb::contracts::SyncResult result;
        result.full_update = true;
        for (int i = 0; i < 401; ++i) {
            const std::string id = "d" + std::to_string(i);
            result.torrents[id] = make_torrent(id).clone();
        }
        store.apply_sync(result);
        HookWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        writes.engine = &engine;
        engine.set_wall_clock([] { return 1000.0; });
        engine.on_post({});
        CHECK_EQ(engine.run_interval_tasks(false, 500), 401);
        const std::size_t first_phase = writes.calls.size();
        CHECK_EQ(first_phase, static_cast<std::size_t>(3));  // 200 + 200 + 1
        CHECK_EQ(engine.run_interval_tasks(false, 500), 0);
        CHECK_EQ(writes.calls.size(), first_phase + 2);  // 重建的 400 → 200 + 200
        std::size_t rebuilt_total = 0;
        for (std::size_t i = 0; i < writes.calls.size(); ++i) {
            CHECK(writes.calls[i].hashes.size() <= static_cast<std::size_t>(200));
            if (i < first_phase) continue;
            CHECK_EQ(writes.calls[i].hashes.size(), static_cast<std::size_t>(200));
            for (const auto& h : writes.calls[i].hashes) {
                CHECK(h != "d0");
                ++rebuilt_total;
            }
        }
        CHECK_EQ(rebuilt_total, static_cast<std::size_t>(400));
    }

    // ---------- expr 路径函数经 fs.path_map 映射（miss 判不可判定, 不降级假值） ----------
    {
        const auto tmp_root = auto_qb::test::make_temp_dir("auto_qb_expr_path_guard").generic_string();
        std::filesystem::create_directories(tmp_root + "/Movie");

        // Local(空映射): 存在路径恒可探测
        {
            auto cfg = config_with({});
            RuleView r = rule_with_tag("expr_local", "on_torrent_added", "expr_local-hit");
            r.conditions = leaf("expr", "exists(\"" + tmp_root + "\")");
            r.has_conditions = true;
            cfg->rules.push_back(r);
            auto_qb::torrent_store::TorrentStore store;
            sync_store(store, {{"aaa", make_torrent("aaa")}});
            FakeWrites writes(store);
            RuleEngine engine(cfg, store, writes);
            engine.set_wall_clock([] { return 1700000500.0; });
            engine.on_torrent_added({"aaa", false});
            CHECK(store.snapshot()->at("aaa")->tags.contains("expr_local-hit"));
            const auto* tr = last_trace(engine, "g.expr_local", "aaa");
            CHECK(tr != nullptr && !tr->conditions.empty() && !tr->conditions[0].error);
        }

        // Mapped 命中: 逻辑前缀(大小写不敏感, D:\\ 折叠成 D:/)译成挂载根
        {
            auto cfg = config_with({});
            cfg->fs.path_map.push_back({"D:/Download", tmp_root});
            RuleView hit = rule_with_tag("expr_mapped_hit", "on_torrent_added", "expr_mapped_hit-hit");
            hit.conditions = leaf("expr", "exists(tor.save_path)");  // -> <tmp>/Movie 存在
            hit.has_conditions = true;
            RuleView miss_dir = rule_with_tag("expr_mapped_absent", "on_torrent_added", "expr_mapped_absent-hit");
            miss_dir.conditions = leaf("expr", "exists(\"D:/Download/Missing\")");  // -> 挂载根下不存在
            miss_dir.has_conditions = true;
            RuleView miss_map = rule_with_tag("expr_mapped_escape", "on_torrent_added", "expr_mapped_escape-hit");
            miss_map.conditions = leaf("expr", "exists(\"E:/Elsewhere/x\")");  // 映射 miss
            miss_map.has_conditions = true;
            RuleView disk_miss = rule_with_tag("expr_disk_miss", "on_torrent_added", "expr_disk_miss-hit");
            disk_miss.conditions = leaf("expr", "freespace(\"E:/Elsewhere\") > 0");  // 取值 miss -> 报错
            disk_miss.has_conditions = true;
            cfg->rules.push_back(hit);
            cfg->rules.push_back(miss_dir);
            cfg->rules.push_back(miss_map);
            cfg->rules.push_back(disk_miss);
            auto_qb::torrent_store::TorrentStore store;
            sync_store(store, {{"aaa", make_torrent("aaa")}});
            FakeWrites writes(store);
            RuleEngine engine(cfg, store, writes);
            engine.set_wall_clock([] { return 1700000500.0; });
            engine.on_torrent_added({"aaa", false});
            CHECK(store.snapshot()->at("aaa")->tags.contains("expr_mapped_hit-hit"));
            // 命中映射但目录不存在: 判 false, 不是错误
            CHECK(!store.snapshot()->at("aaa")->tags.contains("expr_mapped_absent-hit"));
            const auto* absent = last_trace(engine, "g.expr_mapped_absent", "aaa");
            CHECK(absent != nullptr && !absent->conditions.empty() && !absent->conditions[0].error);
            // 映射 miss: 存在性与取值都显式报「不可判定」, 不静默假值
            CHECK(!store.snapshot()->at("aaa")->tags.contains("expr_mapped_escape-hit"));
            const auto* escape = last_trace(engine, "g.expr_mapped_escape", "aaa");
            CHECK(escape != nullptr && !escape->conditions.empty() && escape->conditions[0].error);
            CHECK(!store.snapshot()->at("aaa")->tags.contains("expr_disk_miss-hit"));
            const auto* disk = last_trace(engine, "g.expr_disk_miss", "aaa");
            CHECK(disk != nullptr && !disk->conditions.empty() && disk->conditions[0].error);
        }

        std::filesystem::remove_all(tmp_root);
    }

    // ---------- expr len() 非法参数: 数值/布尔不可计长, 报显式求值错误(F12 回归防护) ----------
    {
        auto cfg = config_with({});
        RuleView r = rule_with_tag("expr_len_err", "on_torrent_added", "expr_len_err-hit");
        r.conditions = leaf("expr", "len(1) == 0");
        r.has_conditions = true;
        cfg->rules.push_back(r);
        auto_qb::torrent_store::TorrentStore store;
        sync_store(store, {{"aaa", make_torrent("aaa")}});
        FakeWrites writes(store);
        RuleEngine engine(cfg, store, writes);
        engine.set_wall_clock([] { return 1700000500.0; });
        engine.on_torrent_added({"aaa", false});
        CHECK(!store.snapshot()->at("aaa")->tags.contains("expr_len_err-hit"));
        const auto* tr = last_trace(engine, "g.expr_len_err", "aaa");
        CHECK(tr != nullptr && !tr->conditions.empty() && tr->conditions[0].error);
    }

    // ---------- expr 条件 Python 对拍夹具（与 tests/unit/test_expr_parity_fixture.py 共用） ----------
    if (argc <= 1) {
        // 缺夹具参数即失败(CMake 注册恒传参): 不带参数直跑不得静默跳过全部对拍用例。
        CHECK(false);
        return auto_qb::test::finish("rules");
    }
    const auto fixture = nlohmann::json::parse(std::ifstream(argv[1]));
    auto make_fixture_torrent = [](const nlohmann::json& raw) {
        Torrent tor;
        tor.id = raw.at("hash").get<std::string>();
        tor.name = raw.at("name").get<std::string>();
        tor.size = raw.at("size").get<std::int64_t>();
        tor.total_size = raw.at("total_size").get<std::int64_t>();
        tor.category = raw.at("category").get<std::string>();
        tor.state = raw.at("state").get<std::string>();
        tor.tracker = raw.at("tracker").get<std::string>();
        tor.downloaded = raw.at("downloaded").get<std::int64_t>();
        tor.uploaded = raw.at("uploaded").get<std::int64_t>();
        tor.download_speed = raw.at("dlspeed").get<std::int64_t>();
        tor.upload_speed = raw.at("upspeed").get<std::int64_t>();
        tor.seeding_time = raw.at("seeding_time").get<std::int64_t>();
        tor.ratio = raw.at("ratio").get<double>();
        tor.progress = raw.at("progress").get<double>();
        tor.added_on = raw.at("added_on").get<std::int64_t>();
        tor.last_activity = raw.at("last_activity").get<std::int64_t>();
        tor.num_seeds = raw.at("num_seeds").get<int>();
        std::stringstream ss(raw.at("tags").get<std::string>());
        std::string tag;
        while (std::getline(ss, tag, ',')) {
            const auto begin = tag.find_first_not_of(" \t");
            const auto end = tag.find_last_not_of(" \t");
            if (begin != std::string::npos) tor.tags.insert(tag.substr(begin, end - begin + 1));
        }
        return tor;
    };
    auto cfg = std::make_shared<ConfigView>();
    TrackerConfigView tracker;
    const auto& t = fixture.at("tracker");
    const auto& hr = t.at("hr");
    tracker.name = t.at("name").get<std::string>();
    tracker.domains = t.at("domains").get<std::vector<std::string>>();
    tracker.groups = t.at("groups").get<std::vector<std::string>>();
    tracker.hr.present = true;
    tracker.hr.required_seeding_time = hr.at("required_seeding_time").get<std::int64_t>();
    tracker.hr.required_share_ratio = hr.at("required_share_ratio").get<double>();
    tracker.hr.condition_type = hr.at("condition").at(0).get<std::string>();
    tracker.hr.condition_value = hr.at("condition").at(1).get<double>();
    if (hr.contains("exclude_tags")) {
        tracker.hr.exclude_tags = hr.at("exclude_tags").get<std::vector<std::string>>();
    }
    if (hr.contains("exclude_categories")) {
        tracker.hr.exclude_categories = hr.at("exclude_categories").get<std::vector<std::string>>();
    }
    cfg->trackers.push_back(tracker);

    // 逐条用独立 store 执行，避免前面规则写入的标签污染 tor.tags / tor.tags_count
    //（与 Python 侧每条用例构造独立 TorrentRecord 的口径一致）。
    auto run_parity_cases = [&](const Torrent& base, const nlohmann::json& cases,
                                const std::string& prefix) {
        CHECK(!cases.empty());
        for (std::size_t i = 0; i < cases.size(); ++i) {
            auto case_cfg = std::make_shared<ConfigView>(*cfg);
            const std::string tag = prefix + "_hit_" + std::to_string(i);
            const std::string rule_name = prefix + "_" + std::to_string(i);
            RuleView r = rule_with_tag(rule_name, "on_torrent_added", tag);
            r.conditions = leaf("expr", cases[i].at("expr").get<std::string>());
            r.has_conditions = true;
            case_cfg->rules.push_back(r);
            auto_qb::torrent_store::TorrentStore store;
            sync_store(store, {{"aaa", base.clone()}});
            FakeWrites writes(store);
            RuleEngine engine(case_cfg, store, writes);
            engine.set_wall_clock([] { return 1700000500.0; });
            engine.on_torrent_added({"aaa", false});
            const std::string expr = cases[i].at("expr").get<std::string>();
            const bool expected = cases[i].at("expected").get<bool>();
            const bool actual = store.snapshot()->at("aaa")->tags.contains(tag);
            if (actual != expected) {
                std::cerr << "expr parity mismatch [" << expr << "]: actual=" << actual
                          << " expected=" << expected << "\n";
            }
            CHECK_EQ(actual, expected);
            const auto* tr = last_trace(engine, "g." + rule_name, "aaa");
            CHECK(tr != nullptr);
            if (tr) {
                CHECK(!tr->conditions.empty());
                if (!tr->conditions.empty() && tr->conditions[0].error) {
                    std::cerr << "expr parity error [" << expr << "]: " << tr->conditions[0].message << "\n";
                }
                if (!tr->conditions.empty()) CHECK(!tr->conditions[0].error);
            }
        }
    };
    run_parity_cases(make_fixture_torrent(fixture.at("torrent")), fixture.at("cases"), "expr");
    if (fixture.contains("excluded_torrent") && fixture.contains("excluded_cases")) {
        run_parity_cases(make_fixture_torrent(fixture.at("excluded_torrent")),
                         fixture.at("excluded_cases"), "expr_excl");
    }

    return auto_qb::test::finish("rules");
}