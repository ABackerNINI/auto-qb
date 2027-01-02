#pragma once

#include <cstdint>
#include <deque>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "auto_qb/contracts/config_claims.hpp"
#include "auto_qb/contracts/config_views.hpp"
#include "auto_qb/contracts/ports.hpp"
#include "auto_qb/contracts/stages.hpp"
#include "auto_qb/contracts/types.hpp"

namespace auto_qb::relocate {

namespace fr { class FastresumeFsPort; }

enum class PathKind { Missing, File, Directory, Unknown };

struct DirEntry {
    std::string name;
    bool is_dir = false;
    bool is_symlink = false;
    std::int64_t size = 0;
};

// Live link facts for a path (symlink / junction / hardlink alias detection).
// Recognition scope: Windows = symlink + junction (reparse-point tag); POSIX = symlink +
// same-volume hardlink (st_nlink >= 2, directory hardlinks are impossible). Target is the
// resolved logical path; empty for hardlink / unreadable target.
struct LinkInfo {
    bool is_link = false;
    // symlink / junction / hardlink; empty when not a link.
    std::string kind;
    // Resolved link target (normalized logical path); empty for hardlink/non-link.
    std::string target;
};

// Narrow filesystem facts/operations used by relocate. Implementations own real-IO
// concerns; tests inject a fake to model local/UNC/case/cross-drive paths and failures.
class RelocateFsPort {
public:
    virtual ~RelocateFsPort() = default;
    virtual PathKind probe(const std::string& path) = 0;
    virtual std::vector<DirEntry> list(const std::string& path) = 0;
    virtual std::optional<std::int64_t> free_space(const std::string& path) = 0;
    // Live link inspection; default reports "not a link" so legacy fakes stay source-compatible.
    virtual LinkInfo link_info(const std::string& path) const { (void)path; return {}; }
    // Build primitives. Defaults report unsupported so legacy fakes stay source-compatible.
    virtual bool create_dir_alias(const std::string& link, const std::string& target, std::string& error) {
        (void)link; (void)target; error = "fs 不支持建目录别名"; return false;
    }
    virtual bool create_file_alias(const std::string& link, const std::string& target,
                                   const std::string& kind, std::string& error) {
        (void)link; (void)target; (void)kind; error = "fs 不支持建文件别名"; return false;
    }
    virtual bool remove_link(const std::string& link, std::string& error) {
        (void)link; error = "fs 不支持删链接"; return false;
    }
    // Move a file or directory tree. Must not silently overwrite an existing destination.
    virtual bool move_tree(const std::string& source, const std::string& target, std::string& error) = 0;
    // Remove empty directories strictly below root; root itself is preserved.
    virtual bool remove_empty_dirs(const std::string& root) = 0;
    // Recursive byte size of a directory tree; nullopt when the port cannot sample
    // (legacy fakes / IO failure). finalize 停滞判定只在可采样时启用。
    virtual std::optional<std::int64_t> dir_size(const std::string& path) const {
        (void)path;
        return std::nullopt;
    }
};

// Local std::filesystem implementation. Suitable for same-host local/UNC paths.
class LocalRelocateFs : public RelocateFsPort {
public:
    PathKind probe(const std::string& path) override;
    std::vector<DirEntry> list(const std::string& path) override;
    std::optional<std::int64_t> free_space(const std::string& path) override;
    LinkInfo link_info(const std::string& path) const override;
    bool create_dir_alias(const std::string& link, const std::string& target, std::string& error) override;
    bool create_file_alias(const std::string& link, const std::string& target,
                           const std::string& kind, std::string& error) override;
    bool remove_link(const std::string& link, std::string& error) override;
    bool move_tree(const std::string& source, const std::string& target, std::string& error) override;
    bool remove_empty_dirs(const std::string& root) override;
    std::optional<std::int64_t> dir_size(const std::string& path) const override;
};

enum class RelocateForm { Direct, FileLinks, DirAlias, Reject };
enum class RelocateVerdict { Ok, Confirm, Blocked };

struct RelocateReason {
    std::string gate;
    RelocateVerdict cls = RelocateVerdict::Blocked;
    std::string text;
};

// Read-only precheck input. `files`/`file_sizes` may be omitted: the module then asks
// QbReadPort for the representative member's file table and sizes.
struct RelocateRequest {
    std::vector<std::string> hashes;
    std::string target;
    std::string save_path;  // optional override; otherwise taken from the representative torrent
    std::vector<std::string> files;
    std::map<std::string, std::int64_t> file_sizes;
    bool confirm = false;
    bool overwrite = false;
    bool force_rerun = false;
    bool dry_run = false;
};

struct RelocatePlan {
    std::vector<std::string> hashes;
    std::vector<std::string> group_members;
    std::string mover;
    std::string source;
    std::string target;
    std::string content_source;
    std::string content_target;
    std::string content_rel;
    std::vector<std::string> files;
    std::map<std::string, std::int64_t> file_sizes;
    std::int64_t total_bytes = 0;
    std::size_t member_count = 0;
    std::size_t file_count = 0;
    RelocateForm form = RelocateForm::Direct;
    RelocateVerdict verdict = RelocateVerdict::Ok;
    bool needs_confirm = false;
    bool partial_group = false;
    bool target_exists = false;
    bool target_conflict = false;
    bool source_missing = false;
    bool source_unknown = false;
    bool qb_temp = false;
    bool cross_drive = false;
    bool space_ok = true;
    bool already_at_target = false;
    bool overwrite_requested = false;
    bool overwrite_requires_confirm = false;
    bool size_unknown = false;
    std::int64_t needed_bytes = 0;
    std::optional<std::int64_t> target_free;
    std::vector<std::string> missing_files;
    std::vector<std::string> unknown_files;
    std::vector<std::string> unknown_size_files;
    std::vector<std::string> partial_missing_hashes;
    std::vector<RelocateReason> reasons;
    std::vector<std::string> notes;
};

enum class RelocateJobPhase { Pending, Moving, Completed, Failed, Cancelled };

struct RelocateJob {
    std::string job_id;
    std::vector<std::string> hashes;
    std::string mover;
    std::string source;
    std::string target;
    std::string content_source;
    std::string content_target;
    std::string form;
    std::vector<std::string> files;
    std::map<std::string, std::int64_t> file_sizes;
    bool overwrite = false;
    RelocateJobPhase phase = RelocateJobPhase::Pending;
    int attempts = 0;
    bool rolled_back = false;
    bool save_path_updated = false;
    bool cleanup_done = false;
    bool regrouped = false;
    std::vector<std::string> alias_paths;
    // fastresume 收尾回执摘要(written/already/not_found/error 计数或最近错误); 纯记账, 不影响搬移成败。
    std::string fastresume;
    std::string last_error;
    double created_at = 0.0;
    double updated_at = 0.0;

    bool operator==(const RelocateJob&) const = default;
};

struct RelocateHistoryEntry {
    std::string job_id;
    std::vector<std::string> hashes;
    std::string source;
    std::string target;
    std::string form;
    int attempt = 0;
    std::string status;  // completed / rolled_back / failed / cancelled
    bool rolled_back = false;
    bool save_path_updated = false;
    bool cleanup_done = false;
    std::string error;
    double created_at = 0.0;
    double finished_at = 0.0;

    bool operator==(const RelocateHistoryEntry&) const = default;
};

// Foreign 外部种子 notified 账条目(对齐 Python relocate_foreign.state["relocate.foreign.notified"]
// 条目形状): root=来源旧根归一形; kind=A/B/mismatch; job_id/phase/location=命中 job 事实;
// first_seen=首见挂钟时刻。本片只探测/记账/序列化, 场景 A 纳入与 B 告警呈现后置。
struct ForeignNotifiedEntry {
    std::string root;
    std::string kind;
    std::string job_id;
    std::string phase;
    std::string location;
    double first_seen = 0.0;

    bool operator==(const ForeignNotifiedEntry&) const = default;
};

// Foreign 分类命中事实(纯路径判定, 零 qB 请求; 对齐 Python ForeignHit)。
struct ForeignHit {
    const RelocateJob* job = nullptr;
    std::string kind;  // A / B
    std::string old_root;
};

struct RelocateState {
    std::map<std::string, RelocateJob> jobs;
    std::vector<RelocateHistoryEntry> history;
    // hash -> notified 账(旧根外部种子探测结果); 旧档缺段 -> 空 map, 反序列化兼容。
    std::map<std::string, ForeignNotifiedEntry> foreign_notified;

    bool operator==(const RelocateState&) const = default;
};

// ledger 切片持久化键(与 ops_state/transfer 同族; 分片归 relocate 片)。
inline constexpr const char* kStateKey = "relocate_state";

// 状态切片(对齐 transfer/ops 样板): get 读回, set 写回; ledger 后端可覆写 save 做原子落盘。
class RelocateStateSlice : public contracts::StateSlice<RelocateState> {
public:
    RelocateState get() const override = 0;
    void set(const RelocateState& value) override = 0;

    virtual bool save(const RelocateState& value, std::string* error = nullptr) {
        set(value);
        if (error) error->clear();
        return true;
    }
};

// 旧名兼容: 现切片接口沿用 RelocateStateSlice 约定。
using RelocateStatePort = RelocateStateSlice;

class MemoryRelocateStateSlice final : public RelocateStateSlice {
public:
    RelocateState get() const override { return state_; }
    void set(const RelocateState& state) override { state_ = state; }
    bool save(const RelocateState& value, std::string* error = nullptr) override {
        state_ = value;
        if (error) error->clear();
        return true;
    }
    RelocateState state_;
};

std::string serialize_relocate_state(const RelocateState& state);
RelocateState parse_relocate_state(const std::string& json_text);

struct RelocateOutcome {
    bool ok = false;
    std::string status = "error";  // ok / dry_run / skipped / error
    std::string code;
    std::string message;
    std::string job_id;
    bool needs_confirm = false;
    bool rolled_back = false;
    bool cleanup_done = false;
    bool regrouped = false;
    std::size_t regrouped_count = 0;
    RelocatePlan plan;
};

// Read-only add-dialog precheck result (§3.6.1), aligned to Python
// `precheck_add` receipt: {cls, requested_path, actual_path, volume_free, reasons, notes}.
struct PrecheckAddReason {
    std::string gate;
    std::string cls;
    std::string text;
};

struct PrecheckAddResult {
    std::string save_path;
    std::string name;
    std::string requested_path;
    std::optional<std::string> actual_path;
    std::optional<std::int64_t> volume_free;
    std::string cls = "ok";  // ok / confirm / blocked
    std::vector<PrecheckAddReason> reasons;
    std::vector<std::string> notes;
};

using GroupMembersProvider = std::function<std::vector<std::string>(const std::string& hash)>;

// C++ relocate boundary: precheck/build-plan and execute/cancel/history go through narrow
// ports. Physical moves prefer TransferPort (`relocate_move` / `relocate_rollback`) and fall
// back to RelocateFsPort; qB save-path updates go through WriteActionsPort::set_location;
// empty-dir cleanup prefers OpsPort (`relocate_cleanup_empty_dirs`) then RelocateFsPort;
// post-move regrouping goes through GroupingPort (`regroup`).
//
// Remaining/not in this slice: hardlink/same-volume alias and junction retarget,
// fastresume rewriting, foreign old-path torrent detection, and qB move stall
// watcher/finalize phases. Symbolic alias build/rollback is wired into execute.
class RelocateModule : public contracts::StageVisitor,
                       public contracts::RelocatePort,
                       public contracts::RelocateDeleteGuard {
public:
    RelocateModule();
    RelocateModule(std::shared_ptr<const contracts::ConfigView> config,
                   contracts::TorrentReadModel& torrents,
                   contracts::WriteActionsPort& writes,
                   contracts::QbReadPort* qb = nullptr,
                   RelocateFsPort* fs = nullptr,
                   contracts::TransferPort* transfer = nullptr,
                   contracts::OpsPort* ops = nullptr,
                   contracts::GroupingPort* grouping = nullptr);

    static const char* module_name();
    static contracts::ConfigClaim config_claim() {
        return {module_name(), {"relocate"}};
    }

    // ---- Pure path helpers (single normalization policy) ----
    static std::string normalize_path(const std::string& path, bool fold_case = false);
    static std::string normalize_for_compare(const std::string& path);
    static bool is_windows_style(const std::string& normalized);
    static bool is_unc_path(const std::string& normalized);
    static std::string volume_of(const std::string& path);
    static bool same_volume(const std::string& a, const std::string& b);
    static bool paths_equal(const std::string& a, const std::string& b);
    static bool within(const std::string& scope, const std::string& path);
    static std::string content_root_rel(const std::vector<std::string>& files);
    static std::string job_id_for(const std::string& mover, const std::string& source, const std::string& target);
    static std::string form_name(RelocateForm form);
    // Plan form -> alias kind ("dir" / "file" / "direct"), aligned to Python alias_kind.
    static std::string alias_kind_of_form(const std::string& form);

    // ---- Wiring / state slice ----
    void set_clock(std::function<double()> clock);
    void set_state_slice(RelocateStatePort& slice);
    void set_group_members_provider(GroupMembersProvider provider);
    // dry-run 闸: 收尾泵不写终态/不删链接/不落账, 与其它模块 tick(dry_run) 同口径。
    void set_dry_run(bool dry_run) { dry_run_ = dry_run; }
    // 测试接缝: 注入 fastresume FS 端口; 空 = 生产 LocalFastresumeFs(std::filesystem)。
    void set_fastresume_fs(fr::FastresumeFsPort* fs) { fr_fs_ = fs; }
    const RelocateState& state() const { return state_; }
    void apply_state(const RelocateState& state);

    // ---- Read-only precheck + execution ----
    RelocatePlan precheck(const RelocateRequest& request) const;
    // Add-dialog landing precheck (read-only): scope/link/volume facts, no state writes.
    PrecheckAddResult precheck_add(const std::string& save_path, const std::string& name) const;
    RelocateOutcome execute(const RelocateRequest& request);
    RelocateOutcome retry_job(const std::string& job_id, bool confirm = false);
    RelocateOutcome cancel_job(const std::string& job_id, bool confirm = false);
    void clear_history();
    std::vector<RelocateHistoryEntry> history(std::size_t limit = 0) const;
    std::vector<RelocateJob> active_jobs() const;
    // 主循环 task_line 每拍调用: 把卡在 Pending/Moving 超过 move_stall_timeout 的在途 job 推进到
    // Failed 终态(停滞收尾), 落 state_ + history 切片; 未超时保持在途。返回本次终态推进数。
    std::size_t finalize_pending();
    // 只读: 按成员 hash 查在途/终态 job(命中 hashes 列表), 供 Web 读模型投影; 不改写链。
    // 返回值按值拷贝快照(与 active_jobs()/history() 同约定), 不暴露内部 state_ 引用。
    std::optional<RelocateJob> job_for_hash(const std::string& hash) const;

    // ---- Foreign 外部种子探测(本片只探测/记账/序列化; 场景 A 纳入 / B 告警呈现后置) ----
    // 主循环每拍调用: 配置闸 relocate.foreign_torrent 关 / dry_run / 未接读模型 => 零动作零账。
    // 全量兜底扫只在时机位触发(激活首轮 / job arm 进窗; 翻闸由激活边沿覆盖, qB 重连在 C++ 无
    // 事件源后置); 候选入内存 FIFO 池, 每拍预算 10 次文件表比对, 记录级惰性文件表缓存。
    // 命中归一后恰等 job 旧根: 活跃 job => A, done 终态边(Completed + target 非空 + 建链) => B,
    // 清单不一致 => mismatch; 成员并集 / 已在账幂等跳过; B 留到种子消失, A/mismatch job 不在账
    // 或终态边沿摘账。返回本次新入账条数。
    std::size_t scan_foreign();
    // 只读视图: 整表按值拷贝(对齐 Python foreign_notified_view, 内容不变不换代语义)。
    std::vector<ForeignNotifiedEntry> foreign_notified_view() const;
    std::optional<ForeignNotifiedEntry> foreign_entry(const std::string& hash) const;

    // RelocatePort: rules `move_to` dispatch (Unsupported when relocate is disabled so
    // the rule engine retains its legacy WriteActions fallback).
    contracts::RuleActionOutcome run_action(const contracts::RuleActionRequest& request) override;

    // RelocateDeleteGuard: 命中活动迁移 job 成员时, 仅在 delete_files=true 且 mover 仍在册时追加该
    // job 的 mover hash(对齐 Python torrents_delete anchor 补删); 其它 job 成员不随删除集下发。
    std::vector<std::string> expand_delete_hashes(const std::vector<std::string>& requested,
                                                  bool delete_files) override;

private:
    const contracts::RelocateConfigView& config() const;
    double now() const;
    void commit_state();
    RelocatePlan build_plan(const RelocateRequest& request, bool& files_ok) const;
    bool source_files(const RelocateRequest& request, const contracts::Torrent& rep,
                      std::vector<std::string>& files, std::map<std::string, std::int64_t>& sizes,
                      std::vector<std::string>& unknown_sizes) const;
    bool probe_path(const std::string& path) const { return probe_kind(path) != PathKind::Missing; }
    PathKind probe_kind(const std::string& path) const;
    std::vector<DirEntry> list_dir(const std::string& path) const;
    std::optional<std::int64_t> free_space_of(const std::string& path) const;
    bool transfer_move(const RelocatePlan& plan, const std::string& job_id, bool rollback,
                       bool dry_run, std::string& error) const;
    bool build_alias_links(const RelocatePlan& plan, std::vector<std::string>& built, std::string& error);
    void rollback_links(const std::vector<std::string>& built, std::string& rollback_error);
    bool cleanup_empty_dirs(const RelocatePlan& plan);
    std::size_t regroup_members(const std::vector<std::string>& hashes);
    bool active_job_conflict(const RelocatePlan& plan) const;
    // 收尾链 setLocation 成功后按成员 v1/v2 改写 .fastresume; 失败只记 job 账, 不使搬移失败。
    void retarget_fastresume(const RelocatePlan& plan, RelocateJob& job);
    // dst 目录体积采样; 端口不可采样返回 nullopt。
    std::optional<std::int64_t> sample_dst_size(const std::string& path) const;
    static std::string phase_name(RelocateJobPhase phase);
    static std::string verdict_name(RelocateVerdict verdict);
    // 闸门身份锚(对齐 Python linked_job_of): job 是否建过链(file/dir 别名形态或 alias_paths
    // 非空); 从未建链的 direct job 旧根不入 foreign 探测闸。
    static bool job_linked(const RelocateJob& job);
    void append_history(RelocateHistoryEntry entry);
    // 候选分类(纯路径, 零 qB 请求): 活跃 job 旧根等值命中 => A; done 终态边(Completed + target
    // 非空 + 建链)等值命中 => B; Failed/Cancelled 不产边; 未命中返回 nullopt(对齐 Python
    // _foreign_classify)。
    std::optional<ForeignHit> classify_foreign(const contracts::Torrent& torrent) const;
    // 全部 job 已知成员 hash 并集(对齐 Python known_member_hashes_of; C++ job 无 resume_hashes /
    // plan.extra_members / deferred 派生面, 偏差见切片说明)。
    std::set<std::string> known_member_hashes() const;
    // Foreign 清单比对: 返回 true=一致, false=不一致, nullopt=不可判定(qb 未接 / 账面或
    // 种子文件表读空而另一侧非空), 调用方不记账(对齐 Python _foreign_files_match)。
    std::optional<bool> foreign_files_match(const RelocateJob& job, const contracts::Torrent& torrent) const;

    std::shared_ptr<const contracts::ConfigView> config_;
    contracts::TorrentReadModel* torrents_ = nullptr;
    contracts::WriteActionsPort* writes_ = nullptr;
    contracts::QbReadPort* qb_ = nullptr;
    RelocateFsPort* fs_ = nullptr;
    contracts::TransferPort* transfer_ = nullptr;
    contracts::OpsPort* ops_ = nullptr;
    contracts::GroupingPort* grouping_ = nullptr;
    std::unique_ptr<LocalRelocateFs> owned_fs_;
    RelocateStatePort* slice_ = nullptr;
    std::function<double()> clock_;
    GroupMembersProvider group_members_;
    fr::FastresumeFsPort* fr_fs_ = nullptr;
    bool dry_run_ = false;

    // 停滞判定的两次体积采样记录(内存态, 不落盘): job_id -> (采样时刻, dst 字节数)。
    std::map<std::string, std::pair<double, std::int64_t>> size_samples_;
    // Foreign 探测面内存态(不落盘; 对齐 Python _foreign_* 时机观测位/候选池/记录级缓存)。
    bool foreign_seen_active_ = false;
    bool foreign_need_first_scan_ = false;
    std::set<std::string> foreign_window_;
    std::deque<std::string> foreign_pending_;
    mutable std::map<std::string, std::map<std::string, std::int64_t>> foreign_file_cache_;
    // 每拍文件表比对预算(对齐 Python _FOREIGN_TICK_BUDGET=10; 一次比对 = 一次 qB files API 拉取)。
    static constexpr std::size_t kForeignTickBudget = 10;
    // 候选池内存上限(对齐 Python _FOREIGN_PENDING_MAX=1000): 超限丢最老(FIFO 队首), 极端突发
    // 接受漏消费边界, 下次时机全量扫自愈。
    static constexpr std::size_t kForeignPendingMax = 1000;
    RelocateState state_;
};

}  // namespace auto_qb::relocate