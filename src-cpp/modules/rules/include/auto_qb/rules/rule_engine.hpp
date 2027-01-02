#pragma once

#include <chrono>
#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/expr.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/task_scheduler/task_queue.hpp"

namespace auto_qb::rules {

// 与 Python rules.base.VERDICT_* 对齐的稳定 trace 词表。
inline constexpr char kKNoMatch[] = "no_match";
inline constexpr char kKError[] = "error";
inline constexpr char kKDeduped[] = "deduped";
inline constexpr char kKNoOp[] = "no_op";
inline constexpr char kKPending[] = "pending";
inline constexpr char kKExecuted[] = "executed";
inline constexpr char kKRetry[] = "retry";

struct RuleExecRecord {
    double ts = 0.0;
    std::string date;  // local YYYY-MM-DD
    int hour = -1;     // local hour 0-23
};

struct RuleTraceCondition {
    std::string condition;
    bool matched = false;
    bool error = false;
    std::string message;
};

struct RuleTraceAction {
    int step = 0;
    std::string action;
    std::string status;       // ok / skipped / failed / pending
    std::string disposition;  // 失败处置：stop / continue / retry / none
    std::string message;
};

struct RuleTrace {
    double ts = 0.0;
    std::string date;
    std::string rule;
    std::string hash;
    std::string verdict;
    bool dry_run = false;
    bool retry = false;
    int retry_attempt = 0;
    double retry_delay = 0.0;
    std::string error;
    std::vector<RuleTraceCondition> conditions;
    std::vector<RuleTraceAction> actions;
};

// 规则引擎持久状态切片（exec_history / rule_traces / reannounce_ts / auto_categories）。
struct RuleState {
    std::map<std::string, RuleExecRecord> exec_history;
    std::map<std::string, std::vector<RuleTrace>> rule_traces;
    std::map<std::string, double> reannounce_ts;
    std::map<std::string, std::string> auto_categories;
};

class MemoryRuleStateSlice : public contracts::StateSlice<RuleState> {
public:
    RuleState get() const override { return state_; }
    void set(const RuleState& value) override { state_ = value; }
    const RuleState& peek() const { return state_; }

private:
    RuleState state_;
};

struct RulePorts {
    contracts::OpsPort* ops = nullptr;
    contracts::MaintenancePort* maintenance = nullptr;
    contracts::GroupingPort* grouping = nullptr;
    contracts::RelocatePort* relocate = nullptr;
    contracts::TransferPort* transfer = nullptr;
};

class RuleEngine : public contracts::StageVisitor {
public:
    using Clock = std::chrono::steady_clock;

    static contracts::ConfigClaim config_claim() {
        return {"rules", {"rules_config", "interval"}};
    }

    RuleEngine(std::shared_ptr<const contracts::ConfigView> config, contracts::TorrentReadModel& store,
               contracts::WriteActionsPort& writes);

    // 可选端口注入；未注入时标签/分类/启停等走 WriteActionsPort。
    void set_ports(RulePorts ports) { ports_ = ports; }

    // 状态切片绑定：绑定即载入；每次状态变更后同步回切片。
    void set_state_slice(contracts::StateSlice<RuleState>& slice);
    void commit_state();

    // 时钟：set_clock 兼容旧测试（steady_clock time_point 计为秒）；set_wall_clock 使用 epoch 秒。
    void set_clock(std::function<Clock::time_point()> clock);
    void set_wall_clock(std::function<double()> clock);
    [[nodiscard]] double now_seconds() const;

    // StageVisitor：完整触发闭环（新增/移除/状态变化/字段变化/interval/全量轮重建）。
    void on_full_round(const contracts::FullRound& stage) override;
    void on_transitions(const contracts::Transitions& stage) override;
    void on_events_removed(const contracts::EventsRemoved& stage) override;
    void on_new_torrents_observed(const contracts::NewTorrentsObserved& stage) override;
    void on_events_added(const contracts::EventsAdded& stage) override;
    void on_torrent_added(const contracts::TorrentAdded& stage) override;
    void on_removed_scan(const contracts::RemovedScan& stage) override;
    void on_post(const contracts::Post& stage) override;

    // 直接按触发器处理一个种子（供测试/事件复用）。
    int process_torrent(const std::string& hash, const std::string& trigger, bool dry_run = false);

    // 任务线（main_tick）入口：驱动 interval 规则任务队列，按 max_tasks_per_tick 预算弹出到期任务。
    // max_tasks 为空时读配置（runtime 缺省用默认 20）；返回实际执行的 interval 规则任务数。
    int run_interval_tasks(bool dry_run, std::optional<int> max_tasks = std::nullopt);

    // L1（仅换配置对象，不重建运行态）与 L2（rules/tracker 绑定变化 → 全量重建所需逻辑）。
    [[nodiscard]] static bool rebuild_needed(const contracts::ConfigView& old_cfg,
                                             const contracts::ConfigView& new_cfg);
    bool apply_config(std::shared_ptr<const contracts::ConfigView> new_config);
    void rebuild_runtime();

    [[nodiscard]] const RuleState& state() const { return state_; }
    [[nodiscard]] RuleState& state() { return state_; }
    [[nodiscard]] int applied_actions() const { return applied_actions_; }
    [[nodiscard]] const std::map<std::string, double>& interval_due() const { return interval_due_; }
    [[nodiscard]] std::size_t retry_count() const { return retries_.size(); }
    [[nodiscard]] bool has_pending_retry(const std::string& rule_key, const std::string& hash) const {
        return retries_.count(rule_key + "|" + hash) == 1;
    }

    // Pure parsers exposed for table-driven tests.
    static bool matches_size(const std::string& condition, std::int64_t size);
    static bool matches_assignment(const std::string& expression, std::int64_t size);
    static double parse_time_seconds(const std::string& raw);
    static double parse_size_bytes(const std::string& raw);
    static double parse_speed_bytes(const std::string& raw);
    static bool is_manual_speed_limit(int value_bytes);
    static bool match_pattern(const std::string& value, const std::string& pattern, bool path_mode = false);
    static bool match_patterns(const std::string& value, const std::vector<std::string>& patterns,
                               bool path_mode = false);
    static bool matches_state(const std::string& state, const std::vector<std::string>& groups);
    static std::string path_normalize(const std::string& path);

private:
    struct PendingRetry {
        int next_step = 0;
        int attempt = 0;
        double due = 0.0;
        bool prior_ok = false;
    };

    [[nodiscard]] std::vector<std::string> candidate_rules_for(const contracts::Torrent& torrent) const;
    [[nodiscard]] bool condition_matches(const contracts::RuleConditionView& node, const contracts::Torrent& torrent,
                                         RuleTrace* trace) const;
    [[nodiscard]] bool conditions_match(const contracts::RuleView& rule, const contracts::Torrent& torrent,
                                        RuleTrace* trace) const;
    [[nodiscard]] bool rule_applicable(const contracts::RuleView& rule, const contracts::Torrent& torrent) const;
    [[nodiscard]] bool dedup_blocked(const contracts::RuleView& rule, const std::string& hash, double now,
                                     RuleTrace* trace) const;
    void record_execution(const contracts::RuleView& rule, const std::string& hash, double now);
    void push_trace(const std::string& rule_key, const std::string& hash, RuleTrace trace);
    void process_rule(const contracts::RuleView& rule, const std::string& hash, const contracts::Torrent& torrent,
                      bool dry_run);
    bool run_action_chain(const contracts::RuleView& rule, contracts::Torrent torrent, const std::string& hash,
                          bool dry_run, double now, int start_step, int attempt, bool resumed, RuleTrace& trace);
    [[nodiscard]] contracts::RuleActionOutcome execute_action(const contracts::RuleView& rule,
                                                              const contracts::RuleActionView& action,
                                                              contracts::Torrent& torrent, const std::string& hash,
                                                              bool dry_run, double now, int step, int attempt,
                                                              bool prior_ok_action);
    void baseline_torrent(const std::string& hash, contracts::TorrentRef torrent);
    void cleanup_hash(const std::string& hash);
    [[nodiscard]] bool interval_due_for(const contracts::RuleView& rule, const std::string& hash, double now) const;
    void schedule_interval(const std::string& rule_key, const std::string& hash, double due);
    [[nodiscard]] std::optional<contracts::TrackerConfigView> match_tracker(const std::string& tracker_url) const;
    [[nodiscard]] bool date_time_match(const contracts::RuleConditionView& node, double now, std::string& error) const;
    bool resolve_expr_name(const std::string& name, const contracts::Torrent& torrent,
                           contracts::expr::ExprValue& out, std::string& error) const;
    bool resolve_expr_call(const std::string& name, const std::vector<contracts::expr::ExprValue>& args,
                           contracts::expr::ExprValue& out, std::string& error) const;
    [[nodiscard]] const contracts::RuleView* resolve_rule(const std::string& rule_key) const;
    // 按当前快照把 interval 规则任务补登进队列（已存在的不重置排期）。
    void sync_interval_registry(const contracts::Snapshot& snapshot, double now);
    // 队列 handler：执行单条 interval 规则任务，回填重试/断点状态；返回 true=周期继续。
    bool execute_interval_task(task_scheduler::Task& task, bool dry_run);

    // 批次 4：interval 泵内跨种子批量写。批量只覆盖 add_tags / remove_tags /
    // set_category（add_category、remove_category）/ pause / resume 五个动作，且只在
    // run_interval_tasks 泵内生效；事件规则与其他调用方仍逐种子直写。
    struct BatchIntent {
        std::string hash;
        std::string port_action;  // add_tags / remove_tags / set_category / pause / resume
        std::vector<std::string> tags;
        std::string category;
        // 覆盖前已有的自动分类（add_category / remove_category 失败时回填旧值）。
        bool apply_auto_category = false;
        bool had_prior_auto = false;
        std::string prior_auto_category;
        // 失败路由上下文（对齐 run_action_chain 的 on_error 处置）。
        const contracts::RuleView* rule = nullptr;
        std::string rule_key;
        int step = 0;
        std::string policy;
        int retries = 0;
        int attempt = 0;
        double backoff = 0.0;
        bool prior_ok = false;  // 链上前序已成功（重试续跑基线，对齐 run_action_chain）
        // exec_history 回滚：本 run 是否覆盖了旧记录、覆盖前备份与本次时间戳。
        bool exec_recorded = false;
        double exec_ts = 0.0;
        bool had_prior_exec = false;
        RuleExecRecord prior_exec{};
    };
    struct OpenBatch {
        std::string key;
        std::string port_action;
        std::vector<std::string> tags;
        std::string category;
        std::vector<std::string> hashes;
        std::vector<std::size_t> intent_ids;
    };
    void batch_enqueue(BatchIntent intent);
    void flush_batches();
    void compensate_intent(const BatchIntent& intent, const std::string& reason);
    static std::string batch_key_of(const BatchIntent& intent);
    void drop_batch_for_hash(const std::string& hash);

    std::shared_ptr<const contracts::ConfigView> config_;
    // expr 条件文本 -> 编译后的 AST（懒编译缓存，避免 interval 规则每次求值重解析）。
    mutable std::map<std::string, contracts::expr::ExprProgram> expr_programs_;
    contracts::TorrentReadModel& store_;
    contracts::WriteActionsPort& writes_;
    RulePorts ports_;
    contracts::StateSlice<RuleState>* state_slice_ = nullptr;
    RuleState state_;
    std::function<Clock::time_point()> compat_clock_;
    std::function<double()> wall_clock_;

    // A4: the rule pump keeps shared handles into the published snapshot
    // instead of a second private copy of every record.
    std::map<std::string, contracts::TorrentRef> known_torrents_;
    std::map<std::string, std::string> baseline_state_;
    std::map<std::string, std::set<std::string>> baseline_tags_;
    std::map<std::string, std::string> baseline_category_;
    std::map<std::string, double> interval_due_;
    std::map<std::string, PendingRetry> retries_;
    // interval 规则任务队列（批次 3：对齐 Python TaskQueue）。interval_task_registry_ 记录
    // 队列内现存任务身份（rule_key|hash），补登时避免重复入队并重置已有任务排期。
    task_scheduler::TaskQueue interval_queue_;
    std::map<std::string, bool> interval_task_registry_;
    // 批次 4：待冲刷批量写意图与开放批。batch_mode_ 仅在 run_interval_tasks 泵内置位。
    bool batch_mode_ = false;
    bool batch_dry_run_ = false;
    std::vector<BatchIntent> batch_intents_;
    std::vector<std::unique_ptr<OpenBatch>> open_batches_;
    std::set<std::string> batch_hashes_;
    bool rebuild_pending_ = false;
    bool bootstrap_pending_ = true;
    int applied_actions_ = 0;
};

}  // namespace auto_qb::rules