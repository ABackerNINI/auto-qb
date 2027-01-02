#include "test_framework.hpp"

#include <httplib.h>

#include <atomic>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#include "app.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/state_ledger/state.hpp"
#include "auto_qb/fuse/module.hpp"
#include "auto_qb/grouping/module.hpp"
#include "auto_qb/hr/module.hpp"
#include "auto_qb/maintenance/module.hpp"
#include "auto_qb/notify/module.hpp"
#include "auto_qb/ops/module.hpp"
#include "auto_qb/relocate/module.hpp"
#include "auto_qb/tracker/module.hpp"
#include "auto_qb/traffic_monitor/module.hpp"
#include "auto_qb/transfer/module.hpp"
#include "auto_qb/webui/module.hpp"
#include "auto_qb/sync_pipeline/sync_pipeline.hpp"
#include "auto_qb/qb_client/qb_client.hpp"
#include "auto_qb/torrent_store/torrent_store.hpp"
#include "auto_qb/rules/rule_engine.hpp"
#include "rule_ports.hpp"

namespace {

// Recording visitor verifies StageBoard broadcast order and subscriber de-duplication.
// The 11 sync-pipeline domain modules expose optional stage hooks; this test is a
// construction/subscription/broadcast smoke test, not a behavioral acceptance test.
// speed_policy is a periodic task-line module with required traffic/write ports and
// is covered directly by test_speed_policy rather than by a dependency-free constructor.
class RecordingVisitor : public auto_qb::contracts::StageVisitor {
public:
    void on_full_round(const auto_qb::contracts::FullRound&) override { stages.push_back("FullRound"); }
    void on_transitions(const auto_qb::contracts::Transitions&) override { stages.push_back("Transitions"); }
    void on_events_removed(const auto_qb::contracts::EventsRemoved&) override { stages.push_back("EventsRemoved"); }
    void on_new_torrents_observed(const auto_qb::contracts::NewTorrentsObserved&) override {
        stages.push_back("NewTorrentsObserved");
    }
    void on_events_added(const auto_qb::contracts::EventsAdded&) override { stages.push_back("EventsAdded"); }
    void on_torrent_added(const auto_qb::contracts::TorrentAdded&) override { stages.push_back("TorrentAdded"); }
    void on_removed_scan(const auto_qb::contracts::RemovedScan&) override { stages.push_back("RemovedScan"); }
    void on_post(const auto_qb::contracts::Post&) override { stages.push_back("Post"); }
    std::vector<std::string> stages;
};

class CheckingTorrents final : public auto_qb::contracts::TorrentReadModel {
public:
    explicit CheckingTorrents(std::shared_ptr<const auto_qb::contracts::Torrent> tor)
        : tor_(std::move(tor)) {}
    std::shared_ptr<const auto_qb::contracts::Snapshot> snapshot() const override {
        return std::make_shared<const auto_qb::contracts::Snapshot>();
    }
    auto_qb::contracts::TorrentRef find(const auto_qb::contracts::TorrentId& id) const override {
        return tor_ && id == tor_->id ? tor_ : nullptr;
    }
private:
    std::shared_ptr<const auto_qb::contracts::Torrent> tor_;
};

// RuleCheckingOpsPort 决策链后端桩：可计数, 全默认成功, 记录 readd 选项。
class CountingOpsBackend final : public auto_qb::ops::OpsPort {
public:
    std::optional<std::string> export_torrent(const std::string& hash) override {
        ++counts.export_calls;
        return "data:" + hash;
    }
    std::optional<std::string> save_backup(const std::string& hash, const std::string&) override {
        ++counts.backup_calls;
        return "/backup/" + hash + ".torrent";
    }
    void remove_backup(const std::string&) override { ++counts.remove_backup_calls; }
    bool delete_torrent(const std::string& hash) override {
        ++counts.delete_calls;
        exists_[hash] = false;  // 状态机仿真: 删除后客户端里消失
        return true;
    }
    std::optional<bool> torrent_exists(const std::string& hash) override {
        ++counts.exists_calls;
        const auto it = exists_.find(hash);
        return it == exists_.end() ? std::optional<bool>(true) : std::optional<bool>(it->second);
    }
    bool add_torrent(const std::string& hash, const std::string&,
                     const auto_qb::ops::SkipReaddOptions& opts) override {
        ++counts.add_calls;
        exists_[hash] = true;  // 重加后客户端里重现
        last_readd = opts;
        return true;
    }
    bool add_tags(const std::string&, const std::vector<std::string>&) override {
        ++counts.add_tags_calls;
        return true;
    }
    bool start_torrent(const std::string&) override {
        ++counts.start_calls;
        return true;
    }
    struct {
        int export_calls = 0;
        int backup_calls = 0;
        int remove_backup_calls = 0;
        int delete_calls = 0;
        int exists_calls = 0;
        int add_calls = 0;
        int add_tags_calls = 0;
        int start_calls = 0;
    } counts;
    auto_qb::ops::SkipReaddOptions last_readd;
    std::map<std::string, bool> exists_;  // 状态机仿真: delete -> false, add -> true
};

// 本地 qb 桩：只记录 /torrents/recheck 提交次数与 hashes 表单(其余 404)。
class RecheckStub {
public:
    RecheckStub() {
        server_.Post("/api/v2/torrents/recheck", [&](const httplib::Request& req,
                                                     httplib::Response& res) {
            {
                std::lock_guard<std::mutex> lock(mu_);
                ++recheck_calls_;
                last_hashes_ = req.body;  // urlencoded 表单原文, 断言含 hash
            }
            res.set_content("", "application/json");
        });
        port_ = server_.bind_to_any_port("127.0.0.1");
        thread_ = std::thread([this] { server_.listen_after_bind(); });
        server_.wait_until_ready();
    }
    ~RecheckStub() {
        server_.stop();
        if (thread_.joinable()) thread_.join();
    }
    int port() const { return port_; }
    int recheck_calls() {
        std::lock_guard<std::mutex> lock(mu_);
        return recheck_calls_;
    }
    std::string last_hashes() {
        std::lock_guard<std::mutex> lock(mu_);
        return last_hashes_;
    }

private:
    httplib::Server server_;
    std::thread thread_;
    int port_ = 0;
    int recheck_calls_ = 0;
    std::string last_hashes_;
    std::mutex mu_;
};

class FuseAssemblyTorrents final : public auto_qb::contracts::TorrentReadModel {
public:
    std::shared_ptr<const auto_qb::contracts::Snapshot> snapshot() const override {
        return std::make_shared<const auto_qb::contracts::Snapshot>();
    }

    auto_qb::contracts::TorrentRef find(
        const auto_qb::contracts::TorrentId&) const override {
        return nullptr;
    }
};

class FuseAssemblyWrites final : public auto_qb::contracts::WriteActionsPort {
public:
    auto_qb::contracts::WriteReceipt ok() {
        auto_qb::contracts::WriteReceipt receipt;
        receipt.status = "ok";
        return receipt;
    }

    auto_qb::contracts::WriteReceipt add_tags(
        const std::vector<auto_qb::contracts::TorrentId>&,
        const std::vector<std::string>&, bool) override { return ok(); }
    auto_qb::contracts::WriteReceipt remove_tags(
        const std::vector<auto_qb::contracts::TorrentId>&,
        const std::vector<std::string>&, bool) override { return ok(); }
    auto_qb::contracts::WriteReceipt delete_tags(const std::vector<std::string>&, bool) override {
        return ok();
    }
    auto_qb::contracts::WriteReceipt create_category(const std::string&, bool) override {
        return ok();
    }
    auto_qb::contracts::WriteReceipt set_category(
        const std::vector<auto_qb::contracts::TorrentId>&, const std::string&, bool) override {
        return ok();
    }
    auto_qb::contracts::WriteReceipt pause_torrents(
        const std::vector<auto_qb::contracts::TorrentId>&, bool) override { return ok(); }
    auto_qb::contracts::WriteReceipt resume_torrents(
        const std::vector<auto_qb::contracts::TorrentId>&, bool) override { return ok(); }
    auto_qb::contracts::WriteReceipt set_location(
        const std::vector<auto_qb::contracts::TorrentId>&, const std::string&, bool) override {
        return ok();
    }
    auto_qb::contracts::WriteReceipt delete_torrents(
        const std::vector<auto_qb::contracts::TorrentId>&, bool, bool) override { return ok(); }
    auto_qb::contracts::WriteReceipt set_download_limit(
        const std::vector<auto_qb::contracts::TorrentId>&, int, bool) override { return ok(); }
    auto_qb::contracts::WriteReceipt set_global_speed_limits(
        const auto_qb::contracts::GlobalSpeedWriteRequest&, bool) override { return ok(); }
};

}  // namespace

int main() {
    auto_qb::tracker::TrackerModule tracker;
    auto_qb::maintenance::MaintenanceModule maintenance;
    auto_qb::ops::OpsModule ops;
    auto_qb::grouping::GroupingModule grouping;
    auto_qb::hr::HrModule hr;
    auto_qb::relocate::RelocateModule relocate;
    auto_qb::traffic_monitor::TrafficMonitorModule traffic_monitor;
    auto fuse_config = std::make_shared<auto_qb::contracts::ConfigView>();
    FuseAssemblyTorrents fuse_torrents;
    FuseAssemblyWrites fuse_writes;
    auto_qb::fuse::FuseModule fuse(fuse_config, fuse_torrents, fuse_writes);
    auto_qb::transfer::TransferModule transfer;
    auto_qb::webui::WebuiModule webui;
    auto_qb::notify::NotifyModule notify;

    const std::set<std::string> names = {
        tracker.module_name(),     maintenance.module_name(), ops.module_name(),       grouping.module_name(),
        hr.module_name(),          relocate.module_name(),    traffic_monitor.module_name(),
        fuse.module_name(),        transfer.module_name(),    webui.module_name(),    notify.module_name(),
    };
    CHECK_EQ(names.size(), static_cast<std::size_t>(11));

    // 造段认领生产聚合: 与 Python /api/config/schema levels.claimed_sections 同键集(20 段),
    // 同段多模块按装配序追加为数组; C++ 模块边界命名(platform/speed_policy/traffic_monitor)。
    {
        const auto claimed = auto_qb::app::production_claimed_config_sections();
        CHECK(claimed.is_object());
        CHECK_EQ(claimed.size(), static_cast<std::size_t>(20));
        const std::vector<std::string> claim_keys = {
            "logging", "notify", "web", "hr_check", "trackers", "traffic_source",
            "global_speed_limit_curve", "delete_tags", "delete_tags_if_has_no_torrents",
            "add_episode_tags", "maintenance_tag_mode", "remove_similar_tags", "hr",
            "grouping", "skip_checking_tag", "rules_config", "interval", "qb_traffic",
            "relocate", "download_fuse"};
        for (const auto& key : claim_keys) CHECK(claimed.contains(key));
        CHECK_EQ(claimed.at("trackers").size(), static_cast<std::size_t>(2));
        CHECK_EQ(claimed.at("trackers")[0].get<std::string>(), "hr");
        CHECK_EQ(claimed.at("trackers")[1].get<std::string>(), "tracker");
        CHECK_EQ(claimed.at("traffic_source").size(), static_cast<std::size_t>(2));
        CHECK_EQ(claimed.at("traffic_source")[0].get<std::string>(), "traffic_monitor");
        CHECK_EQ(claimed.at("traffic_source")[1].get<std::string>(), "speed_policy");
        CHECK_EQ(claimed.at("web")[0].get<std::string>(), "webui");
        CHECK_EQ(claimed.at("logging")[0].get<std::string>(), "platform");
        CHECK_EQ(claimed.at("global_speed_limit_curve")[0].get<std::string>(), "speed_policy");
        CHECK_EQ(claimed.at("qb_traffic")[0].get<std::string>(), "traffic_monitor");
        CHECK_EQ(claimed.at("interval")[0].get<std::string>(), "rules");
        CHECK_EQ(claimed.at("download_fuse")[0].get<std::string>(), "fuse");
    }

    // Construction and subscription smoke: all sync-stage modules construct, have unique names,
    // and can be wired onto the same stage board without interference.
    auto_qb::sync_pipeline::StageBoard board;
    RecordingVisitor recorder;
    board.subscribe(recorder);
    board.subscribe(recorder);  // duplicate subscription must be ignored
    board.subscribe(tracker);
    board.subscribe(maintenance);
    board.subscribe(ops);
    board.subscribe(grouping);
    board.subscribe(hr);
    board.subscribe(relocate);
    board.subscribe(traffic_monitor);
    board.subscribe(fuse);
    board.subscribe(transfer);
    board.subscribe(webui);
    board.subscribe(notify);
    board.emit_full_round(false);
    board.emit_transitions({"a"});
    board.emit_events_removed({"r"});
    board.emit_new_torrents_observed({"a"});
    board.emit_events_added({"r"});
    board.emit_torrent_added("a", false);
    board.emit_removed_scan({"r"});
    board.emit_post();
    const std::vector<std::string> expected = {"FullRound",       "Transitions",    "EventsRemoved",
                                               "NewTorrentsObserved", "EventsAdded", "TorrentAdded",
                                               "RemovedScan",     "Post"};
    CHECK(recorder.stages == expected);

    // LedgerTransferStateSlice rollback: first save has no old key, and a later
    // failed atomic write restores the previous transfer projection while other
    // ledger keys remain untouched.
    {
        namespace fs = std::filesystem;
        const auto_qb::test::ScopedTempDir root("auto-qb-transfer-ledger-rollback");
        std::error_code ec;

        {
            const fs::path blocker = root / "state-file-is-not-dir";
            std::ofstream out(blocker, std::ios::binary);
            out << "blocker";
            out.close();

            auto ledger = std::make_unique<auto_qb::state_ledger::StateLedger>(
                blocker / "state.json");
            auto slice = auto_qb::app::make_transfer_state_slice(*ledger);
            auto_qb::transfer::TransferState state;
            state.updated_at = 1.0;
            auto_qb::transfer::TransferRecord record;
            record.hash = "first";
            record.status = "success";
            state.results["first"] = record;

            std::string error;
            CHECK(!slice->save(state, &error));
            CHECK(!error.empty());
            CHECK(!ledger->data().contains(auto_qb::transfer::kStateKey));
            CHECK(slice->get().results.empty());
        }

        {
            const fs::path state_path = root / "good" / "state.json";
            fs::create_directories(state_path.parent_path(), ec);
            auto ledger = std::make_unique<auto_qb::state_ledger::StateLedger>(state_path);
            CHECK(ledger->load());

            auto slice = auto_qb::app::make_transfer_state_slice(*ledger);
            auto_qb::transfer::TransferState old_state;
            old_state.updated_at = 11.0;
            auto_qb::transfer::TransferRecord old_record;
            old_record.hash = "old-hash";
            old_record.status = "success";
            old_state.results["old-hash"] = old_record;
            std::string error;
            CHECK(slice->save(old_state, &error));
            CHECK(error.empty());

            ledger->data()["other"] = auto_qb::state_ledger::Json{{"enabled", true}};

            // Turn the existing misc shard into a directory so atomic replacement
            // fails after the in-memory transfer projection was overwritten.
            const fs::path misc_shard = ledger->shard_dir() / "misc.v2.json";
            fs::remove(misc_shard, ec);
            fs::create_directories(misc_shard, ec);
            CHECK(fs::is_directory(misc_shard));

            auto_qb::transfer::TransferState new_state;
            new_state.updated_at = 22.0;
            auto_qb::transfer::TransferRecord new_record;
            new_record.hash = "new-hash";
            new_record.status = "failed";
            new_state.results["new-hash"] = new_record;

            CHECK(!slice->save(new_state, &error));
            CHECK(!error.empty());
            CHECK(ledger->data().contains(auto_qb::transfer::kStateKey));

            const auto rolled_back = slice->get();
            CHECK_EQ(rolled_back.updated_at, 11.0);
            CHECK_EQ(rolled_back.results.size(), 1U);
            CHECK_EQ(rolled_back.results.at("old-hash").hash,
                     std::string("old-hash"));
            CHECK(rolled_back.results.find("new-hash") ==
                  rolled_back.results.end());
            CHECK(ledger->data().contains("other"));
            CHECK(ledger->data()["other"]["enabled"].get<bool>());
        }

    }

    // 生产装配断言：RuleEngine 的 Ops/Grouping/Relocate 端口在组合根接线，
    // checking 不再因 OpsPort 未接入而恒 Failed（issue cpp-rules-engine-ports-unwired）。
    {
        struct TagPort final : auto_qb::contracts::OpsPort {
            std::string seen;
            auto_qb::contracts::RuleActionOutcome run_action(
                const auto_qb::contracts::RuleActionRequest& req) override {
                seen = req.action;
                return {auto_qb::contracts::RuleActionStatus::Ok, "ops"};
            }
        };
        struct TagGrouping final : auto_qb::contracts::GroupingPort {
            std::string seen;
            auto_qb::contracts::RuleActionOutcome run_action(
                const auto_qb::contracts::RuleActionRequest& req) override {
                seen = req.action;
                return {auto_qb::contracts::RuleActionStatus::Ok, "grouping"};
            }
        };
        struct TagRelocate final : auto_qb::contracts::RelocatePort {
            std::string seen;
            auto_qb::contracts::RuleActionOutcome run_action(
                const auto_qb::contracts::RuleActionRequest& req) override {
                seen = req.action;
                return {auto_qb::contracts::RuleActionStatus::Ok, "relocate"};
            }
        };
        TagPort tag_ops;
        TagGrouping tag_grouping;
        TagRelocate tag_relocate;
        const auto ports =
            auto_qb::app::make_production_rule_ports(tag_ops, tag_grouping, tag_relocate);
        CHECK(ports.ops != nullptr);
        CHECK(ports.grouping != nullptr);
        CHECK(ports.relocate != nullptr);
        CHECK(ports.maintenance == nullptr);  // 保留 interval 批量写路径
        CHECK(ports.transfer == nullptr);     // TransferModule 无规则动作面

        auto_qb::contracts::RuleActionRequest req;
        req.action = "checking";
        req.hash = "aaa";
        CHECK_EQ(ports.ops->run_action(req).message, std::string("ops"));
        CHECK_EQ(tag_ops.seen, std::string("checking"));
        req.action = "move_to";
        CHECK_EQ(ports.relocate->run_action(req).message, std::string("relocate"));
        CHECK_EQ(tag_relocate.seen, std::string("move_to"));
        req.action = "group";
        CHECK_EQ(ports.grouping->run_action(req).message, std::string("grouping"));
        CHECK_EQ(tag_grouping.seen, std::string("group"));

        // RuleCheckingOpsPort 的真实分派：dry_run/未知动作/缺失种子，零网络访问。
        auto_qb::qb_client::QbClient qb(auto_qb::contracts::QbConfigView{});
        FuseAssemblyTorrents store;
        auto_qb::ops::OpsModule real_ops;
        auto_qb::app::RuleCheckingOpsPort rule_ops(qb, real_ops, store);
        req.action = "checking";
        req.dry_run = true;
        CHECK(rule_ops.run_action(req).status == auto_qb::contracts::RuleActionStatus::Ok);
        req.dry_run = false;
        CHECK(rule_ops.run_action(req).status == auto_qb::contracts::RuleActionStatus::Skipped);
        req.action = "bogus";
        CHECK(rule_ops.run_action(req).status == auto_qb::contracts::RuleActionStatus::Unsupported);

        // 真实决策链分支：状态闸门 / 去重 / 分段 enabled / mode / 冷却 / 今日失败上限。
        auto candidate = std::make_shared<auto_qb::contracts::Torrent>();
        candidate->id = "cand";
        candidate->state = "pausedDL";
        candidate->progress = 0.5;
        CheckingTorrents checking_store(candidate);
        auto_qb::ops::OpsModule checking_ops;
        checking_ops.set_date_provider([] { return "2026-01-01"; });
        auto_qb::app::RuleCheckingOpsPort checking_port(qb, checking_ops, checking_store);
        req.action = "checking";
        req.hash = "cand";
        req.dry_run = false;
        req.params.clear();
        // 无分段配置 -> without_reference 段未启用
        CHECK(checking_port.run_action(req).status == auto_qb::contracts::RuleActionStatus::Skipped);
        req.params["has_reference"] = "true";
        req.params["with_reference.enabled"] = "true";
        req.params["with_reference.mode"] = "bogus";
        CHECK(checking_port.run_action(req).status == auto_qb::contracts::RuleActionStatus::Failed);
        req.params["with_reference.mode"] = "full-checking";
        // 今日失败 3 次 -> 全检额度耗尽，不会发 qb.recheck（零网络访问）
        auto_qb::ops::OpsState ops_state;
        ops_state.recheck_fails["cand"] = {"2026-01-01", 3};
        checking_ops.set_state(ops_state);
        CHECK(checking_port.run_action(req).status == auto_qb::contracts::RuleActionStatus::Skipped);
        // 跨规则同日去重排最前
        ops_state.recheck_fails.clear();
        ops_state.skip_check_day["cand"] = "2026-01-01";
        checking_ops.set_state(ops_state);
        CHECK(checking_port.run_action(req).status == auto_qb::contracts::RuleActionStatus::Skipped);
        ops_state.skip_check_day.clear();
        checking_ops.set_state(ops_state);
        // skip-checking 分支的 mode-scoped 闸门: 今日校验失败 -> 不再跳检(full-checking 不受此闸约束)
        req.params.clear();
        req.params["without_reference.enabled"] = "true";
        req.params["without_reference.mode"] = "skip-checking";
        ops_state.recheck_fails["cand"] = {"2026-01-01", 1};
        checking_ops.set_state(ops_state);
        CHECK(checking_port.run_action(req).status == auto_qb::contracts::RuleActionStatus::Skipped);
        // 决策链 0.5 失败冷却窗口: 窗口内不重复校验(checking_ops 真实时钟与端口 system_clock 对齐)
        ops_state.recheck_fails.clear();
        ops_state.recheck_cooldowns["cand"] =
            std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch())
                .count();
        checking_ops.set_state(ops_state);
        CHECK(checking_port.run_action(req).status == auto_qb::contracts::RuleActionStatus::Skipped);
        ops_state.recheck_cooldowns.clear();
        checking_ops.set_state(ops_state);
        // 非暂停未完成闸门
        auto active = std::make_shared<auto_qb::contracts::Torrent>();
        active->id = "cand";
        active->state = "uploading";
        active->progress = 0.5;
        CheckingTorrents active_store(active);
        auto_qb::app::RuleCheckingOpsPort active_port(qb, checking_ops, active_store);
        CHECK(active_port.run_action(req).status == auto_qb::contracts::RuleActionStatus::Skipped);

        // skip-checking 正向: 段配置 -> SkipCheckRequest 传递 -> 状态机完成 -> 去重写入。
        auto_qb::torrent_store::TorrentStore rule_store;
        {
            auto_qb::contracts::SyncResult result;
            result.full_update = false;
            auto_qb::contracts::Torrent t;
            t.id = "cand";
            t.hash_v1 = "cand";
            t.name = "cand";
            t.save_path = "/dl";
            t.content_path = "/dl/cand";
            t.state = "pausedDL";
            t.progress = 0.0;  // 部分下载禁止跳检, 全新未校验种子(progress=0)是跳检正例
            result.torrents["cand"] = t.clone();
            rule_store.apply_sync(result);
        }
        CountingOpsBackend backend;
        auto wired_cfg = std::make_shared<auto_qb::contracts::ConfigView>();
        auto_qb::ops::OpsModule wired_ops([&] { return wired_cfg; }, rule_store, backend);
        double fake_now = 1000.0;
        wired_ops.set_clock([&] { return fake_now; });
        wired_ops.set_date_provider([] { return "2026-01-01"; });
        wired_ops.set_sleep([&](double seconds) { fake_now += seconds; });
        wired_ops.set_group_providers([](const std::string&) { return false; },
                                      [](const std::string&) { return std::vector<std::string>{}; },
                                      [](const std::string&, const std::string&) { return true; });
        wired_ops.set_protection_providers([](const std::string&) { return false; },
                                           [](const std::string&) { return false; });
        wired_ops.set_filelist_checker({});
        auto_qb::app::RuleCheckingOpsPort wired_port(qb, wired_ops, checking_store);
        req.params.clear();
        req.params["without_reference.enabled"] = "true";
        req.params["without_reference.mode"] = "skip-checking";
        const auto skip_out = wired_port.run_action(req);
        CHECK(skip_out.status == auto_qb::contracts::RuleActionStatus::Ok);
        // 跳检状态机真实走完: export(备份) -> delete -> add, 并写入当日去重。
        CHECK_EQ(backend.counts.export_calls, 1);
        CHECK_EQ(backend.counts.delete_calls, 1);
        CHECK_EQ(backend.counts.add_calls, 1);
        CHECK(wired_ops.state().skip_check_day.count("cand") == 1);
        // rule 源无参考 -> 高风险告警透传进结果 message。
        CHECK(skip_out.message.find("高风险") != std::string::npos);
        // has_reference=true -> 无高风险告警; 段 auto_start=true -> start_torrent 恰一次。
        req.params["has_reference"] = "true";
        req.params["with_reference.enabled"] = "true";
        req.params["with_reference.mode"] = "skip-checking";
        req.params["with_reference.auto_start"] = "true";
        wired_ops.set_state(auto_qb::ops::OpsState{});
        const auto skip_out2 = wired_port.run_action(req);
        CHECK(skip_out2.status == auto_qb::contracts::RuleActionStatus::Ok);
        CHECK(skip_out2.message.find("高风险") == std::string::npos);
        CHECK_EQ(backend.counts.start_calls, 1);
        CHECK(backend.last_readd.auto_start);

        // full-checking 正向: 决策链 0.5 放行 -> qb.recheck 恰好提交一次。
        RecheckStub stub;
        auto_qb::contracts::QbConfigView stub_cfg;
        stub_cfg.base_url = "http://127.0.0.1:" + std::to_string(stub.port());
        stub_cfg.port = stub.port();
        stub_cfg.api_key = "k";  // 跳过登录, 本地 stub 占位
        auto_qb::qb_client::QbClient stub_qb(stub_cfg);
        wired_ops.set_state(auto_qb::ops::OpsState{});
        auto_qb::app::RuleCheckingOpsPort full_port(stub_qb, wired_ops, checking_store);
        req.params.clear();
        req.params["without_reference.enabled"] = "true";
        req.params["without_reference.mode"] = "full-checking";
        CHECK(full_port.run_action(req).status == auto_qb::contracts::RuleActionStatus::Ok);
        CHECK_EQ(stub.recheck_calls(), 1);
        CHECK(stub.last_hashes().find("cand") != std::string::npos);

        // 组合根接线静态守卫：app.cpp 必须调用 rule_engine.set_ports(...)，否则「未接线」回归。
        const auto app_cpp = std::filesystem::path(__FILE__)
                                 .parent_path()
                                 .parent_path()
                                 .parent_path() /
                             "apps" / "auto_qb" / "app.cpp";
        std::ifstream in(app_cpp);
        CHECK(in.is_open());
        std::stringstream buf;
        buf << in.rdbuf();
        CHECK(buf.str().find("rule_engine.set_ports(") != std::string::npos);
        // 组合根接线静态守卫：/api/config/schema 的段认领表必须来自生产聚合而非留空。
        CHECK(buf.str().find(
                  "web_options.claimed_config_sections = production_claimed_config_sections()") !=
              std::string::npos);
    }

    return auto_qb::test::finish("assembly");
}