#pragma once

#include <chrono>
#include <functional>
#include <map>
#include <mutex>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/contracts/types.hpp"

namespace auto_qb::ops {

inline constexpr const char* kGateBlocked = "blocked";
inline constexpr const char* kGateForce = "force";
inline constexpr const char* kGateOk = "ok";
inline constexpr const char* kSkipGoneMsg = "种子已被移除(可能被用户删除), 放弃跳检";
inline constexpr const char* kSkipBusyMsg = "该种子的跳检已在执行中";

enum class SkipPhase {
    Preparing,
    Deleting,
    Gone,
    Adding,
    Appeared,
    Finishing,
    Done,
    Failed,
};

const char* skip_phase_name(SkipPhase phase);

struct GateVerdict {
    std::string gate;
    std::string cls;
    std::string text;
};

struct SkipPrecheck {
    std::string hash;
    std::string name;
    std::string cls = kGateOk;
    std::vector<GateVerdict> reasons;
};

struct SkipReaddOptions {
    std::string save_path;
    std::string category;  // empty -> null/omitted
    std::vector<std::string> tags;
    std::int64_t up_limit = 0;
    std::int64_t dl_limit = 0;
    bool seq_dl = false;
    bool first_last_piece_priority = false;
    std::string content_layout;
    bool is_skip_checking = true;
    bool is_stopped = true;
    bool auto_start = false;
    // 分享限制回传(对齐 Python ops_common.skip_readd_kwargs); -2/空 = 跟随全局, 适配器不发该字段。
    double ratio_limit = -1.0;
    std::int64_t seeding_time_limit = -1;
    std::int64_t inactive_seeding_time_limit = -2;
    std::string share_limit_action;   // empty -> 省略; 源面来自 Torrent.share_limit_action
    std::string share_limits_mode;    // empty -> 省略; 源面来自 Torrent.share_limits_mode(Optional None)
};

struct SkipCheckRequest {
    std::string source = "rule";
    bool auto_start = false;
    bool has_reference = true;
    bool force = false;
    bool dry_run = false;
};

struct SkipOutcome {
    bool ok = false;
    bool skipped = false;
    bool dry_run = false;
    std::string phase;
    std::string cls;
    std::string result;
    std::string error;
    std::string warning;
    std::string backup;
    std::vector<GateVerdict> reasons;
};

struct RecheckFailRecord {
    std::string date;
    int count = 0;

    bool operator==(const RecheckFailRecord&) const = default;
};

// Schema5 keys owned by ops: skip_check_day / skip_check_backup / recheck_fails /
// recheck_cooldowns. Shapes mirror Python state.json.
struct OpsState {
    std::map<std::string, std::string> skip_check_day;
    std::map<std::string, std::string> skip_check_backup;  // hash -> backup file path
    std::map<std::string, RecheckFailRecord> recheck_fails;
    std::map<std::string, double> recheck_cooldowns;

    bool operator==(const OpsState&) const = default;
};

// 状态切片(对齐 transfer/fuse 样板): get 读回, set 写回; ledger 后端可覆写 save 做原子落盘。
class OpsStateSlice : public contracts::StateSlice<OpsState> {
public:
    OpsState get() const override = 0;
    void set(const OpsState& value) override = 0;

    virtual bool save(const OpsState& value, std::string* error = nullptr) {
        set(value);
        if (error) error->clear();
        return true;
    }
};

class MemoryOpsStateSlice final : public OpsStateSlice {
public:
    OpsState get() const override { return state_; }
    void set(const OpsState& value) override { state_ = value; }
    bool save(const OpsState& value, std::string* error = nullptr) override {
        state_ = value;
        if (error) error->clear();
        return true;
    }

private:
    OpsState state_;
};

std::string serialize_ops_state(const OpsState& state);
OpsState parse_ops_state(const std::string& json_text);

struct SkipJob {
    std::string hash;
    std::string source = "rule";
    bool auto_start = false;
    bool has_reference = true;
    SkipPhase phase = SkipPhase::Preparing;
    int attempts = 0;
    double next_run = 0.0;
    double started_at = 0.0;
    std::string data;
    std::string backup;
    std::string error;
    std::string warning;
    std::string result;
    bool settled = false;
    SkipReaddOptions readd;
    std::set<std::string> known_tags;
};

struct RecheckPermission {
    bool allowed = true;
    std::string reason;
};

// recheck 提交门禁判定结果: 在途去重 / 快照 checking 互斥 / 规则源冷却失败闸。
enum class RecheckDecision { Allowed, SkippedInFlight, SkippedChecking, Blocked };

struct RecheckRequest {
    RecheckDecision decision = RecheckDecision::Allowed;
    std::string reason;
};

// qB side effects used by the skip-check phase machine. Every method is invoked at
// most once per phase step; dry-run/precheck never call this port at all.
class OpsPort {
public:
    virtual ~OpsPort() = default;
    virtual std::optional<std::string> export_torrent(const std::string& hash) = 0;
    virtual std::optional<std::string> save_backup(const std::string& hash, const std::string& data) = 0;
    virtual void remove_backup(const std::string& path) = 0;
    virtual bool delete_torrent(const std::string& hash) = 0;
    virtual std::optional<bool> torrent_exists(const std::string& hash) = 0;
    virtual bool add_torrent(const std::string& hash, const std::string& data,
                             const SkipReaddOptions& options) = 0;
    virtual bool add_tags(const std::string& hash, const std::vector<std::string>& tags) = 0;
    virtual bool start_torrent(const std::string& hash) = 0;
};

class OpsModule : public contracts::StageVisitor {
public:
    OpsModule() = default;
    OpsModule(std::function<std::shared_ptr<const contracts::ConfigView>()> config,
              contracts::TorrentReadModel& torrents, OpsPort& ops);

    static const char* module_name();
    static contracts::ConfigClaim config_claim() {
        return {module_name(), {"skip_checking_tag"}};
    }

    void set_clock(std::function<double()> clock);
    void set_date_provider(std::function<std::string()> date_provider);
    void set_sleep(std::function<void(double)> sleep);
    void set_group_providers(std::function<bool(const std::string&)> has_downloading,
                             std::function<std::vector<std::string>(const std::string&)> members,
                             std::function<bool(const std::string&, const std::string&)> same_mapping);
    void set_filelist_checker(std::function<std::optional<std::string>(const contracts::Torrent&)> checker);
    void set_protection_providers(std::function<bool(const std::string&)> write_pending,
                                  std::function<bool(const std::string&)> relocating);

    // 批量跳检终态聚合: 登记一批已提交 hash, 各 job 终态到达后自动归桶; 全部落定 settled=true。
    // 终态只分 ok / failed 两桶: 相位机不存在 skipped 终态(门禁拒绝在提交时点同步归类, 不建 job)。
    struct SkipBulkSummary {
        std::size_t ok = 0;
        std::size_t failed = 0;
        std::size_t pending = 0;
        bool settled = false;
        std::map<std::string, SkipOutcome> results;
        std::chrono::steady_clock::time_point created_at =
            std::chrono::steady_clock::now();
    };
    std::string register_skip_bulk(std::vector<std::string> hashes);
    // 批量聚合快照(值拷贝): HTTP/主循环跨线程读取, 不返回内部指针。
    [[nodiscard]] std::optional<SkipBulkSummary> skip_bulk(const std::string& id) const;
    // 淘汰超过 TTL 的已落定批量(主循环周期调用, 防长驻)。
    void prune_bulks();

    // Read-only gates (zero state mutation, zero qB writes).
    std::vector<GateVerdict> skip_gates_detail(const std::string& hash, const contracts::Torrent& torrent);
    SkipPrecheck skip_check_precheck(const std::string& hash);
    bool skip_checked_today(const std::string& hash) const;

    // Explicit execution entry. dry_run=true is a pure precheck; default never runs
    // unless skip_check/submit is called.
    SkipOutcome skip_check(const std::string& hash, const SkipCheckRequest& request = {});
    SkipOutcome submit_skip(const std::string& hash, const SkipCheckRequest& request = {});
    std::size_t advance_due(double budget_ms = 50.0, std::size_t budget_calls = 20);

    // Rule-source recheck protection state (failure count and cooldown window).
    int recheck_fail_count(const std::string& hash) const;
    int bump_recheck_fail(const std::string& hash);
    bool self_recheck_failed_today(const std::string& hash) const;
    double recheck_cooldown_remaining(const std::string& hash, double window, double now) const;
    void record_recheck_cooldown(const std::string& hash, double now);
    void clear_recheck_cooldown(const std::string& hash);
    RecheckPermission check_recheck_allowed(const std::string& source, const std::string& hash,
                                            double cooldown_window, double now, int max_daily_fails = 3) const;

    // recheck 提交门禁(对齐 Python task_queue.active_check_hashes + 快照 checking + 规则源冷却/失败闸):
    // Allowed 时把 hash 记入运行时在途集合, 调用方在 qB 调用落定后必须 release_recheck() 释放。
    // web 源豁免冷却/失败上限; 在途与快照 checking 对所有源生效。
    RecheckRequest request_recheck(const std::string& source, const std::string& hash,
                                   double cooldown_window, int max_daily_fails = 3);
    void release_recheck(const std::string& hash);
    bool recheck_in_flight(const std::string& hash) const;

    [[nodiscard]] const OpsState& state() const { return state_; }
    void set_state(OpsState state) { state_ = std::move(state); }
    void set_state_slice(OpsStateSlice& state_slice);
    [[nodiscard]] const std::map<std::string, SkipOutcome>& results() const { return results_; }
    [[nodiscard]] std::optional<SkipOutcome> result_for(const std::string& hash) const;

private:
    double now() const;
    std::string today() const;
    void step_job(const std::string& hash, double now_seconds);
    void retry_job(SkipJob& job, const std::string& message, double now_seconds);
    void fail_job(SkipJob& job, const std::string& message);
    void settle_job(SkipJob job);
    void clear_backup(const std::string& hash);
    SkipReaddOptions build_readd_options(const contracts::Torrent& torrent) const;
    SkipOutcome blocked_outcome(const std::vector<GateVerdict>& verdicts, bool force, bool dry_run) const;
    void persist_state_();
    void prune_bulks_locked();

    std::function<std::shared_ptr<const contracts::ConfigView>()> config_;
    contracts::TorrentReadModel* torrents_ = nullptr;
    OpsPort* ops_ = nullptr;

    std::function<double()> clock_;
    std::function<std::string()> date_provider_;
    std::function<void(double)> sleep_;
    std::function<bool(const std::string&)> has_downloading_;
    std::function<std::vector<std::string>(const std::string&)> members_;
    std::function<bool(const std::string&, const std::string&)> same_mapping_;
    std::function<std::optional<std::string>(const contracts::Torrent&)> filelist_checker_;
    std::function<bool(const std::string&)> write_pending_;
    std::function<bool(const std::string&)> relocating_;

    OpsState state_;
    OpsStateSlice* state_slice_ = nullptr;
    std::map<std::string, SkipJob> jobs_;
    std::map<std::string, SkipOutcome> results_;
    std::set<std::string> active_rechecks_;

    mutable std::mutex bulk_mutex_;
    std::map<std::string, SkipBulkSummary> bulks_;
    std::map<std::string, std::string> bulk_by_hash_;
    std::uint64_t next_bulk_id_ = 1;
};

}  // namespace auto_qb::ops